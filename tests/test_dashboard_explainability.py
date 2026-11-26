"""
Tests for Phase 2: Explainability Dashboard integration.
Verifies the history timeline, decision trace lookup, filtering data structures,
and frontend API integration with the PRAH policy engine.
"""

import json
import pytest
from dashboard.app import app
import dashboard.app as dashboard_module
from controller.decision_logger import DecisionLogger


@pytest.fixture
def test_client(tmp_path):
    log_file = tmp_path / "test_decisions.jsonl"
    logger = DecisionLogger(log_file_path=str(log_file))

    # Seed 2 distinct decisions into log: SCALE_OUT, HOLD
    logger.log_cycle(
        evaluation_id="trace-scale-out-001",
        decision={
            "id": "trace-scale-out-001",
            "action": "SCALE_OUT",
            "selected_policy_id": "high-cpu-spike",
            "selected_policy_name": "High CPU Scale Out",
            "proposed_replica_delta": 2,
            "current_replicas": 2,
            "target_replicas": 4,
            "explanation": "CPU load 88.5% exceeds threshold 80%",
            "evaluated_policies": [
                {
                    "policy_id": "high-cpu-spike",
                    "policy_name": "High CPU Scale Out",
                    "priority": 1,
                    "action": "SCALE_OUT",
                    "replica_delta": 2,
                    "condition_operator": ">",
                    "condition_threshold": 80.0,
                    "observed_value": 88.5,
                    "matched": True,
                    "evaluable": True,
                    "rejection_code": None,
                    "rejection_reason": None,
                },
                {
                    "policy_id": "low-cpu-idle",
                    "policy_name": "Low CPU Scale In",
                    "priority": 5,
                    "action": "SCALE_IN",
                    "replica_delta": -1,
                    "condition_operator": "<",
                    "condition_threshold": 20.0,
                    "observed_value": 88.5,
                    "matched": False,
                    "evaluable": True,
                    "rejection_code": "CONDITION_NOT_MET",
                    "rejection_reason": "Observed 88.5 is not < 20.0",
                },
            ],
            "rejected_policies": [
                {
                    "policy_id": "low-cpu-idle",
                    "rejection_code": "CONDITION_NOT_MET",
                    "rejection_reason": "Observed 88.5 is not < 20.0",
                }
            ],
            "telemetry_validity": "VALID",
        },
        guardrail_result={
            "action": "EXECUTE",
            "authorized_target_replicas": 4,
            "authorized_replica_delta": 2,
            "clamped": False,
            "authorization_note": "Scale out within limits",
            "is_dry_run": True,
        },
        execution_result={
            "success": True,
            "confirmed_replicas": 4,
            "message": "Dry-run preview completed",
            "verified": True,
        },
        metrics={
            "cpu_utilization_percent": {"value": 88.5, "status": "VALID", "freshness_seconds": 1.2, "source": "prometheus", "is_usable": True},
            "memory_utilization_percent": {"value": 45.0, "status": "VALID", "freshness_seconds": 1.5, "source": "prometheus", "is_usable": True},
        },
        decision_source="LIVE_CONTROLLER",
        target_namespace="autoscaling-demo",
        target_deployment="sample-web-app",
        controller_id="kubepilot-controller",
    )

    logger.log_cycle(
        evaluation_id="trace-hold-002",
        decision={
            "id": "trace-hold-002",
            "action": "HOLD",
            "selected_policy_id": "NOMINAL_HOLD",
            "selected_policy_name": "Nominal Operating State",
            "proposed_replica_delta": 0,
            "current_replicas": 4,
            "target_replicas": 4,
            "explanation": "No policy conditions triggered; metrics within nominal thresholds",
            "evaluated_policies": [],
            "rejected_policies": [],
            "telemetry_validity": "VALID",
        },
        guardrail_result={
            "action": "HOLD",
            "authorized_target_replicas": 4,
            "authorized_replica_delta": 0,
            "clamped": False,
            "authorization_note": "Replicas held nominal",
            "is_dry_run": True,
        },
        execution_result={
            "success": True,
            "confirmed_replicas": 4,
            "message": "No scaling action required",
            "verified": True,
        },
        metrics={
            "cpu_utilization_percent": {"value": 45.0, "status": "VALID", "freshness_seconds": 0.8, "source": "prometheus", "is_usable": True},
        },
        decision_source="LIVE_CONTROLLER",
        target_namespace="autoscaling-demo",
        target_deployment="sample-web-app",
        controller_id="kubepilot-controller",
    )

    orig_logger = dashboard_module.controller.decision_logger
    dashboard_module.controller.decision_logger = logger
    app.config["TESTING"] = True

    try:
        with app.test_client() as client:
            yield client, logger
    finally:
        dashboard_module.controller.decision_logger = orig_logger


def test_history_page_rendering(test_client):
    """Verify history HTML renders the decision chart, filter strip, and modal elements."""
    client, _ = test_client
    res = client.get("/history")
    assert res.status_code == 200
    html = res.data.decode("utf-8")
    assert "exec-change-panel" in html and "exec-ready-panel" in html  # scaling-execution panels (Grafana-style redesign)
    assert "filter-action" in html
    assert "filter-status" in html
    assert "filter-source" in html
    assert "filter-search" in html
    assert "history-table" in html
    assert "decision-trace-modal" in html


def test_decisions_page_rendering(test_client):
    """Verify decisions page renders proposals table and explainability inspector trigger."""
    client, _ = test_client
    res = client.get("/decisions")
    assert res.status_code == 200
    html = res.data.decode("utf-8")
    assert "proposals-table" in html
    assert "btn-inspect-latest-decision" in html
    assert "decision-trace-modal" in html


def test_api_history_returns_structured_traces(test_client):
    """Verify GET /api/history returns structured traces with evaluated policies."""
    client, _ = test_client
    res = client.get("/api/history?limit=10")
    assert res.status_code == 200
    data = res.get_json()
    assert data["success"] is True
    records = data["records"]
    assert len(records) == 2

    # Latest record should be trace-hold-002
    r0 = records[0]
    assert r0["decision_id"] == "trace-hold-002"
    assert r0["decision_type"] == "HOLD"
    assert r0["decision_source"] == "LIVE_CONTROLLER"

    # Previous record should be trace-scale-out-001
    r1 = records[1]
    assert r1["decision_id"] == "trace-scale-out-001"
    assert r1["decision_type"] == "SCALE_OUT"
    assert len(r1["evaluated_policies"]) == 2
    assert r1["evaluated_policies"][1]["rejection_code"] == "CONDITION_NOT_MET"
    assert r1["telemetry_validity"] == "VALID"
    assert r1["guardrail_evaluation"]["action"] == "EXECUTE"


def test_api_decision_by_id_endpoint(test_client):
    """Verify GET /api/decisions/<decision_id> returns full trace details or 404."""
    client, _ = test_client

    # Valid ID lookup
    res = client.get("/api/decisions/trace-scale-out-001")
    assert res.status_code == 200
    data = res.get_json()
    assert data["success"] is True
    trace = data["decision"]
    assert trace["decision_id"] == "trace-scale-out-001"
    assert trace["workload_id"] == "sample-web-app"
    assert trace["namespace"] == "autoscaling-demo"
    assert trace["requested_target_replicas"] == 4
    assert trace["telemetry_snapshot"]["cpu_utilization_percent"]["value"] == 88.5
    assert len(trace["evaluated_policies"]) == 2

    # Invalid ID lookup
    res_404 = client.get("/api/decisions/non-existent-uuid")
    assert res_404.status_code == 404
    data_404 = res_404.get_json()
    assert data_404["success"] is False
    assert "not found" in data_404["error"].lower()


def test_phase2_gate_timeline_and_inspector_integration(test_client):
    """
    Phase 2 Gate:
    Verify that decisions logged from real controller operations can be retrieved,
    contain full evaluation and rejection contexts, and support timeline inspection.
    """
    client, logger = test_client

    # Log a rejected decision (e.g., COOLDOWN_ACTIVE)
    logger.log_cycle(
        evaluation_id="trace-cooldown-blocked",
        decision={
            "id": "trace-cooldown-blocked",
            "action": "HOLD",
            "selected_policy_id": None,
            "proposed_replica_delta": 0,
            "current_replicas": 4,
            "target_replicas": 4,
            "cooldown_active": True,
            "cooldown_remaining_seconds": 42.5,
            "explanation": "Scaling locked: cooldown period active (42.5s remaining)",
            "evaluated_policies": [
                {
                    "policy_id": "high-cpu-spike",
                    "policy_name": "High CPU Scale Out",
                    "priority": 1,
                    "action": "SCALE_OUT",
                    "rejection_code": "COOLDOWN_ACTIVE",
                    "rejection_reason": "Cooldown period active (42.5s remaining)",
                }
            ],
            "rejected_policies": [
                {
                    "policy_id": "high-cpu-spike",
                    "rejection_code": "COOLDOWN_ACTIVE",
                    "rejection_reason": "Cooldown period active (42.5s remaining)",
                }
            ],
            "telemetry_validity": "VALID",
        },
        guardrail_result={"action": "HOLD", "rejection_reason": "Cooldown active"},
        decision_source="LIVE_CONTROLLER",
        target_namespace="autoscaling-demo",
        target_deployment="sample-web-app",
    )

    # Query back
    res = client.get("/api/decisions/trace-cooldown-blocked")
    assert res.status_code == 200
    trace = res.get_json()["decision"]
    assert trace["decision_id"] == "trace-cooldown-blocked"
    assert trace["evaluated_policies"][0]["rejection_code"] == "COOLDOWN_ACTIVE"
    assert "cooldown" in trace["decision_explanation"].lower()
    assert "remaining" in trace["decision_explanation"].lower()
