"""
Tests for Phase 1: Structured Decision Trace Engine.
Verifies complete, explainable decision traces with evaluated and rejected policies,
persistence, retrieval by ID, verification states, and guardrail audit.
"""

import json
import os
import tempfile
import time
from pathlib import Path
import pytest

from controller.config import ControllerConfig
from controller.decision_controller import Decision, DecisionController
from controller.decision_logger import DecisionLogger
from controller.guardrails import GuardrailEngine, GuardrailResult
from controller.kubernetes_executor import ExecutionResult, WorkloadState
from controller.main import AutoscalingController
from controller.policy_engine import PolicyEngine
from controller.telemetry import MetricSample, MetricStatus
from dashboard.app import app


def _create_test_engine():
    data = {
        "version": "1.0",
        "policies": [
            {
                "id": "CPU_SPIKE_HIGH",
                "name": "High CPU Spike Scale-Out",
                "enabled": True,
                "priority": 100,
                "metric": "cpu_utilization_percent",
                "operator": ">=",
                "threshold": 80.0,
                "duration_seconds": 0,
                "action": "SCALE_OUT",
                "replica_delta": 2,
                "cooldown_seconds": 45,
            },
            {
                "id": "CPU_MODERATE_OUT",
                "name": "Moderate CPU Scale-Out",
                "enabled": True,
                "priority": 70,
                "metric": "cpu_utilization_percent",
                "operator": ">",
                "threshold": 60.0,
                "duration_seconds": 0,
                "action": "SCALE_OUT",
                "replica_delta": 1,
                "cooldown_seconds": 60,
            },
            {
                "id": "CPU_LOW_IN",
                "name": "Low CPU Scale-In",
                "enabled": True,
                "priority": 40,
                "metric": "cpu_utilization_percent",
                "operator": "<",
                "threshold": 20.0,
                "duration_seconds": 0,
                "action": "SCALE_IN",
                "replica_delta": -1,
                "cooldown_seconds": 60,
            },
        ],
    }
    engine = PolicyEngine()
    engine.validate_and_parse(data)
    return engine


def test_structured_decision_trace_fields():
    """Verifies that Decision contains evaluated_policies and rejected_policies with structured codes."""
    engine = _create_test_engine()
    ctrl = DecisionController(policy_engine=engine)

    # CPU at 85% -> CPU_SPIKE_HIGH (prio 100) and CPU_MODERATE_OUT (prio 70) match.
    # CPU_LOW_IN (prio 40) does not match.
    metrics = {
        "cpu_utilization_percent": MetricSample(
            metric_name="cpu_utilization_percent",
            value=85.0,
            timestamp=time.time(),
            status=MetricStatus.VALID,
            source="test",
        )
    }

    decision = ctrl.compute_decision(metrics, current_replicas=2)

    assert decision.action == "SCALE_OUT"
    assert decision.selected_policy_id == "CPU_SPIKE_HIGH"
    assert len(decision.evaluated_policies) == 3

    # Check evaluated_policies content
    eval_ids = {p["policy_id"] for p in decision.evaluated_policies}
    assert eval_ids == {"CPU_SPIKE_HIGH", "CPU_MODERATE_OUT", "CPU_LOW_IN"}

    # Check rejected_policies content and reasons
    rejections = {r["policy_id"]: r for r in decision.rejected_policies}
    assert "CPU_MODERATE_OUT" in rejections
    assert rejections["CPU_MODERATE_OUT"]["rejection_reason_code"] == "LOWER_PRIORITY"
    assert "higher priority" in rejections["CPU_MODERATE_OUT"]["rejection_reason"]

    assert "CPU_LOW_IN" in rejections
    assert rejections["CPU_LOW_IN"]["rejection_reason_code"] == "CONDITION_NOT_MET"


def test_decision_logger_trace_persistence_and_normalization():
    """Verifies that DecisionLogger normalizes all trace fields and persists to JSONL."""
    with tempfile.TemporaryDirectory() as tmpdir:
        log_path = Path(tmpdir) / "test_decisions.jsonl"
        logger = DecisionLogger(log_file_path=str(log_path))

        decision_data = {
            "action": "SCALE_OUT",
            "current_replicas": 2,
            "proposed_replica_delta": 2,
            "target_replicas": 4,
            "selected_policy_id": "CPU_SPIKE_HIGH",
            "selected_policy_name": "High CPU Spike Scale-Out",
            "priority": 100,
            "explanation": "High CPU breach",
            "cooldown_active": False,
            "cooldown_remaining_seconds": 0.0,
            "competing_proposals": [],
            "telemetry_summary": {"cpu_utilization_percent": {"value": 85.0, "status": "VALID", "source": "test"}},
            "evaluated_policies": [{"policy_id": "CPU_SPIKE_HIGH", "matched": True}],
            "rejected_policies": [{"policy_id": "CPU_MODERATE_OUT", "rejection_reason_code": "LOWER_PRIORITY"}],
            "telemetry_validity": "VALID",
        }
        guardrail_data = {
            "approved": True,
            "action": "EXECUTE",
            "original_target_replicas": 4,
            "authorized_target_replicas": 4,
            "replica_delta": 2,
            "clamped": False,
            "rejection_reason": None,
            "is_dry_run": False,
            "authorization_note": "Authorized",
        }
        execution_data = {
            "success": True,
            "dry_run": False,
            "initial_replicas": 2,
            "target_replicas": 4,
            "confirmed_replicas": 4,
            "action_type": "SCALE_OUT",
            "message": "Scaled successfully",
            "error": None,
            "execution_duration_ms": 12.5,
            "patch_applied": True,
        }

        rec = logger.log_cycle(
            decision=decision_data,
            guardrail_result=guardrail_data,
            execution_result=execution_data,
            metrics={"cpu_utilization_percent": {"value": 85.0, "status": "VALID", "source": "test"}},
            decision_source="LIVE_CONTROLLER",
            controller_id="prah-controller-v1",
        )

        # Verify normalized trace fields
        assert rec["id"].startswith("eval-")
        assert rec["controller_id"] == "prah-controller-v1"
        assert rec["decision_source"] == "LIVE_CONTROLLER"
        assert rec["workload_id"] == "sample-web-app"
        assert rec["namespace"] == "autoscaling-demo"
        assert rec["verification_status"] == "VERIFIED"
        assert "4 ready replicas" in rec["verification_result"]
        assert rec["selected_policy"]["id"] == "CPU_SPIKE_HIGH"
        assert len(rec["evaluated_policies"]) == 1
        assert len(rec["rejected_policies"]) == 1
        assert rec["telemetry_validity"] == "VALID"

        # Verify file persistence
        assert log_path.exists()
        with open(log_path, "r", encoding="utf-8") as f:
            lines = [json.loads(line) for line in f.readlines()]
            assert len(lines) == 1
            assert lines[0]["id"] == rec["id"]
            assert lines[0]["verification_status"] == "VERIFIED"


def test_get_decision_by_id_retrieval():
    """Verifies that DecisionLogger.get_decision_by_id retrieves trace from memory and disk."""
    with tempfile.TemporaryDirectory() as tmpdir:
        log_path = Path(tmpdir) / "test_lookup.jsonl"
        logger = DecisionLogger(log_file_path=str(log_path))

        rec = logger.log_cycle(
            decision={
                "action": "HOLD",
                "current_replicas": 2,
                "proposed_replica_delta": 0,
                "target_replicas": 2,
                "selected_policy_id": None,
                "explanation": "Nominal",
            },
            evaluation_id="eval-custom-test-123",
        )

        # Retrieve from in-memory ring buffer
        found = logger.get_decision_by_id("eval-custom-test-123")
        assert found is not None
        assert found["id"] == "eval-custom-test-123"
        assert found["status"] == "HOLD"

        # Clear in-memory buffer to force reading from disk
        logger.clear()
        found_disk = logger.get_decision_by_id("eval-custom-test-123")
        assert found_disk is not None
        assert found_disk["id"] == "eval-custom-test-123"

        # Non-existent ID returns None
        assert logger.get_decision_by_id("eval-non-existent") is None


def test_dashboard_api_get_decision_by_id():
    """Verifies the REST API endpoint GET /api/decisions/<decision_id>."""
    client = app.test_client()

    # Trigger a real cycle so a decision is logged
    eval_resp = client.post("/api/evaluate")
    assert eval_resp.status_code == 200
    cycle_rec = eval_resp.get_json()["cycle_result"]
    dec_id = cycle_rec["id"]

    # Now query the decision by ID
    resp = client.get(f"/api/decisions/{dec_id}")
    assert resp.status_code == 200
    data = resp.get_json()

    assert data["id"] == dec_id
    assert "decision_source" in data
    assert "controller_id" in data
    assert "evaluated_policies" in data
    assert "rejected_policies" in data
    assert "verification_status" in data
    assert "verification_result" in data

    # Query 404 for non-existent decision
    resp_404 = client.get("/api/decisions/eval-unknown-999999")
    assert resp_404.status_code == 404


def test_cooldown_and_hysteresis_rejection_reasons():
    """Verifies that when a matching policy is held due to cooldown or hysteresis, it is properly recorded in rejections."""
    engine = _create_test_engine()
    ctrl = DecisionController(policy_engine=engine, default_cooldown_seconds=60.0)

    # Arm cooldown for SCALE_OUT
    ctrl.record_action_executed(action="SCALE_OUT", policy_id="CPU_SPIKE_HIGH", cooldown_seconds=60.0, now=100.0)

    # Next evaluation at t=120.0s (within 60s cooldown)
    metrics = {
        "cpu_utilization_percent": MetricSample(
            metric_name="cpu_utilization_percent",
            value=95.0,
            timestamp=120.0,
            status=MetricStatus.VALID,
            source="test",
        )
    }

    decision = ctrl.compute_decision(metrics, current_replicas=4, now=120.0)

    assert decision.action == "HOLD"
    assert decision.cooldown_active is True
    rejections = {r["policy_id"]: r for r in decision.rejected_policies}
    assert "CPU_SPIKE_HIGH" in rejections
    assert rejections["CPU_SPIKE_HIGH"]["rejection_reason_code"] == "COOLDOWN_ACTIVE"
    assert "cooldown is active" in rejections["CPU_SPIKE_HIGH"]["rejection_reason"]


@pytest.mark.usefixtures("connected_workload")
def test_phase1_gate_controller_activity_generates_persisted_traces():
    """
    Phase 1 Gate: Verify that actual controller activity generates persisted decision traces.
    Runs an AutoscalingController cycle and verifies trace generation and persistence.
    """
    with tempfile.TemporaryDirectory() as tmpdir:
        policies_yaml = Path(tmpdir) / "policies.yaml"
        policies_yaml.write_text("""
version: '1.0'
target_workload:
  namespace: autoscaling-demo
  kind: Deployment
  name: sample-web-app
guardrails:
  min_replicas: 1
  max_replicas: 10
  max_scale_step_up: 2
  max_scale_step_down: 1
  cooldown_seconds: 60
policies:
- id: TEST_SCALE_OUT
  name: Test Scale Out
  enabled: true
  priority: 100
  metric: cpu_utilization_percent
  operator: '>='
  threshold: 80.0
  duration_seconds: 0
  action: SCALE_OUT
  replica_delta: 2
  cooldown_seconds: 30
""", encoding="utf-8")

        log_path = Path(tmpdir) / "decisions.jsonl"
        cfg = ControllerConfig.load(str(policies_yaml))
        cfg.log_file_path = str(log_path)
        cfg.dry_run = True

        controller = AutoscalingController(config=cfg)

        # Run cycle with spike metrics against live cluster workload
        trace = controller.run_single_cycle(
            forced_metrics={"cpu_utilization_percent": 90.0},
            now=100.0,
        )

        assert trace is not None
        assert trace["id"].startswith("eval-")
        assert trace["proposed_action"] == "SCALE_OUT"
        assert trace["status"] == "DRY_RUN"
        assert trace["verification_status"] == "NOT_APPLICABLE"
        assert "Dry-run preview" in trace["verification_result"]
        assert trace["selected_policy"]["id"] == "TEST_SCALE_OUT"
        assert len(trace["evaluated_policies"]) == 1
        assert trace["evaluated_policies"][0]["matched"] is True

        # Verify disk persistence
        assert log_path.exists()
        persisted = controller.decision_logger.get_decision_by_id(trace["id"])
        assert persisted is not None
        assert persisted["id"] == trace["id"]
        assert persisted["selected_policy"]["id"] == "TEST_SCALE_OUT"
