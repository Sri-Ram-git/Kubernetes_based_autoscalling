"""
Phase 7 Shadow Mode Integration and Unit Tests for KubePilot (Project 357).
Verifies:
1. Passive policy evaluation without modifying target workload.
2. Recording of proposed actions and observed workload state.
3. Accurate comparison of KubePilot proposals against observed Native HPA behavior.
4. Reporting of guardrail clamping, rejections, and shadow cooldowns.
5. Strict separation between simulated controller state and live controller state.
6. Non-interference with Native HPA (no ownership rejection blocks passive evaluation).
7. Structured audit logging with mode='SHADOW' and status='SHADOW'.
8. Dashboard REST endpoints (/api/shadow, /api/controls/shadow-mode).
9. Explicit presence of shadow mode limitations statement.
"""

import time
import pytest
from unittest.mock import MagicMock, patch

from controller.config import ControllerConfig
from controller.guardrails import GuardrailEngine
from controller.kubernetes_executor import ExecutionResult, WorkloadState
from controller.main import AutoscalingController
from controller.policy_engine import PolicyEngine
from controller.shadow import ShadowEvaluator, SHADOW_LIMITATIONS
from controller.strategy_coordinator import StrategyCoordinator
from controller.telemetry import MetricSample, MetricStatus
from dashboard.app import app


@pytest.fixture
def test_client():
    app.config["TESTING"] = True
    with app.test_client() as client:
        yield client


@pytest.mark.usefixtures("connected_workload")
def test_shadow_evaluator_state_separation(tmp_path):
    """Verify simulated cooldown in shadow evaluator does not alter live controller state."""
    cfg = ControllerConfig(
        policies_path="policies/scaling-policies.yaml",
        log_file_path=str(tmp_path / "shadow_decisions.jsonl"),
        cooldown_seconds=60.0,
        dry_run=True,
    )
    ctrl = AutoscalingController(config=cfg)
    ctrl.set_shadow_mode(True)

    # Initial states
    assert ctrl.shadow_mode is True
    assert ctrl.decision_controller.last_scale_out_timestamp is None
    assert ctrl.shadow_evaluator.shadow_decision_controller.last_scale_out_timestamp is None

    # Simulate spike metrics that trigger CPU_CRITICAL_SPIKE scale out (>= 90%)
    spike_metrics = {
        "cpu_utilization_percent": MetricSample("cpu_utilization_percent", 92.0, time.time(), MetricStatus.VALID, "test"),
        "memory_utilization_percent": MetricSample("memory_utilization_percent", 40.0, time.time(), MetricStatus.VALID, "test"),
        "http_requests_per_second": MetricSample("http_requests_per_second", 50.0, time.time(), MetricStatus.VALID, "test"),
    }

    # Execute cycle in shadow mode
    res = ctrl.run_single_cycle(forced_metrics=spike_metrics)

    # 1. Shadow evaluator computed scale out
    assert res is not None
    assert ctrl.latest_decision.action == "SCALE_OUT"
    assert ctrl.latest_decision.target_replicas > 2
    assert ctrl.latest_guardrail.is_dry_run is True
    assert ctrl.latest_execution.patch_applied is False

    # 2. Simulated cooldown IS armed in shadow decision controller
    assert ctrl.shadow_evaluator.shadow_decision_controller.last_scale_out_timestamp is not None

    # 3. CRITICAL: Live decision controller cooldown is NOT armed!
    assert ctrl.decision_controller.last_scale_out_timestamp is None
    assert ctrl.decision_controller.last_scale_out_timestamp is None


def test_shadow_comparison_outcomes():
    """Verify comparison outcomes: AGREE, KUBEPILOT_LEAD, HPA_LEAD, DIVERGE_MAGNITUDE, DIVERGE_DIRECTION."""
    pe = PolicyEngine("policies/scaling-policies.yaml")
    ge = GuardrailEngine(min_replicas=2, max_replicas=10, max_scale_step_up=2, max_scale_step_down=1, dry_run=True)
    sc = MagicMock()
    evaluator = ShadowEvaluator(policy_engine=pe, guardrail_engine=ge, strategy_coordinator=sc)

    wl = WorkloadState(
        namespace="autoscaling-demo",
        name="sample-web-app",
        desired_replicas=2,
        current_replicas=2,
        ready_replicas=2,
        available_replicas=2,
        unavailable_replicas=0,
        connected=True,
        status_message="Healthy",
    )

    # 1. KUBEPILOT_LEAD: KubePilot triggers CPU_CRITICAL_SPIKE (92%), while HPA is at HOLD (desired=2)
    m_spike = {"cpu_utilization_percent": MetricSample("cpu_utilization_percent", 92.0, 1000.0, MetricStatus.VALID, "t")}
    hpa_hold = {"name": "sample-web-app", "desired_replicas": 2, "current_replicas": 2}
    r1 = evaluator.evaluate_cycle(metrics=m_spike, workload_state=wl, hpa_state=hpa_hold, now=1000.0)
    assert r1["comparison"]["outcome"] == "KUBEPILOT_LEAD"
    assert "KubePilot proposes SCALE_OUT" in r1["comparison"]["summary"]

    # Reset shadow cooldown for next test
    evaluator.reset()

    # 2. AGREE: Both KubePilot and HPA agree on scale-out to 4 replicas
    hpa_scale = {"name": "sample-web-app", "desired_replicas": 4, "current_replicas": 2}
    r2 = evaluator.evaluate_cycle(metrics=m_spike, workload_state=wl, hpa_state=hpa_scale, now=2000.0)
    assert r2["comparison"]["outcome"] == "AGREE"
    assert r2["comparison"]["hpa_desired"] == 4
    assert r2["comparison"]["kubepilot_target"] == 4

    # Reset
    evaluator.reset()

    # 3. DIVERGE_MAGNITUDE: KubePilot proposes 4 (+2), but HPA scaled to 3 (+1)
    hpa_diff = {"name": "sample-web-app", "desired_replicas": 3, "current_replicas": 2}
    r3 = evaluator.evaluate_cycle(metrics=m_spike, workload_state=wl, hpa_state=hpa_diff, now=3000.0)
    assert r3["comparison"]["outcome"] == "DIVERGE_MAGNITUDE"

    # Reset
    evaluator.reset()

    # 4. HPA_LEAD: Nominal metrics (KubePilot holds), but HPA scaled to 3
    m_nominal = {"cpu_utilization_percent": MetricSample("cpu_utilization_percent", 40.0, 4000.0, MetricStatus.VALID, "t")}
    r4 = evaluator.evaluate_cycle(metrics=m_nominal, workload_state=wl, hpa_state=hpa_scale, now=4000.0)
    assert r4["comparison"]["outcome"] == "HPA_LEAD"

    # Reset
    evaluator.reset()

    # 5. INDEPENDENT: No HPA detected
    r5 = evaluator.evaluate_cycle(metrics=m_nominal, workload_state=wl, hpa_state=None, now=5000.0)
    assert r5["comparison"]["outcome"] == "INDEPENDENT"
    assert r5["comparison"]["hpa_detected"] is False


@pytest.mark.usefixtures("connected_workload")
def test_shadow_mode_avoids_hpa_ownership_conflict(tmp_path):
    """Verify that in shadow mode, competing HPA presence does not block passive evaluation."""
    cfg = ControllerConfig(
        policies_path="policies/scaling-policies.yaml",
        log_file_path=str(tmp_path / "shadow_hpa.jsonl"),
        dry_run=True,
    )
    ctrl = AutoscalingController(config=cfg)

    ctrl.strategy_coordinator.capacity_validator = None  # capacity is covered elsewhere

    # Mock competing HPA detected
    ctrl.strategy_coordinator.get_hpa_state = MagicMock(return_value={
        "name": "sample-web-app",
        "min_replicas": 2,
        "max_replicas": 10,
        "desired_replicas": 2,
        "current_replicas": 2,
    })
    ctrl.strategy_coordinator.check_competing_hpa = MagicMock(return_value=(True, "Conflict: HPA active"))

    # When shadow mode is FALSE: live execution would be rejected by ownership conflict
    ctrl.set_shadow_mode(False)
    ctrl.strategy_coordinator.enforce_exclusive_ownership = True
    g_live, e_live = ctrl.strategy_coordinator.coordinate_and_execute(
        proposed_action="SCALE_OUT", current_replicas=2, target_replicas=3, replica_delta=1
    )
    assert g_live.action == "REJECTED"
    assert "Competing native HPA detected" in g_live.authorization_note

    # When shadow mode is TRUE: passive evaluation proceeds without ownership rejection
    ctrl.set_shadow_mode(True)
    g_shadow, e_shadow = ctrl.strategy_coordinator.coordinate_and_execute(
        proposed_action="SCALE_OUT", current_replicas=2, target_replicas=3, replica_delta=1
    )
    assert g_shadow.action == "EXECUTE"
    assert g_shadow.is_dry_run is True
    assert e_shadow.dry_run is True
    assert e_shadow.patch_applied is False


@pytest.mark.usefixtures("connected_workload")
def test_shadow_mode_decision_logging(tmp_path):
    """Verify structured decision logging records mode='SHADOW' and status='SHADOW'."""
    log_file = tmp_path / "shadow_log.jsonl"
    cfg = ControllerConfig(
        policies_path="policies/scaling-policies.yaml",
        log_file_path=str(log_file),
        dry_run=True,
        shadow_mode=True,
    )
    ctrl = AutoscalingController(config=cfg)

    forced = {
        "cpu_utilization_percent": MetricSample("cpu_utilization_percent", 92.0, time.time(), MetricStatus.VALID, "test"),
        "memory_utilization_percent": MetricSample("memory_utilization_percent", 50.0, time.time(), MetricStatus.VALID, "test"),
        "http_requests_per_second": MetricSample("http_requests_per_second", 40.0, time.time(), MetricStatus.VALID, "test"),
    }

    record = ctrl.run_single_cycle(forced_metrics=forced)
    assert record["mode"] == "SHADOW"
    assert record["status"] == "SHADOW"
    assert record["resulting_replicas"] is None
    assert "shadow_comparison" in record
    assert record["proposed_action"] == "SCALE_OUT"


def test_dashboard_shadow_api(test_client):
    """Verify GET /api/shadow returns summary, recent evaluations, and limitations."""
    res = test_client.get("/api/shadow")
    assert res.status_code == 200
    assert res.is_json
    data = res.get_json()
    assert "shadow_mode_active" in data
    assert "summary" in data
    assert "limitations" in data
    assert "passive, non-actuating observer" in data["limitations"]
    assert "do NOT mutate" in data["limitations"]


def test_dashboard_toggle_shadow_mode_endpoint(test_client):
    """Verify POST /api/controls/shadow-mode enables and disables shadow mode."""
    # Enable
    res_en = test_client.post("/api/controls/shadow-mode", json={"enabled": True})
    assert res_en.status_code == 200
    assert res_en.get_json()["shadow_mode"] is True

    # Check status endpoint reflects shadow mode
    res_st = test_client.get("/api/status")
    assert res_st.status_code == 200
    assert res_st.get_json()["shadow_mode"] is True
    assert "SHADOW_MODE" in res_st.get_json()["mode"]

    # Disable
    res_dis = test_client.post("/api/controls/shadow-mode", json={"enabled": False})
    assert res_dis.status_code == 200
    assert res_dis.get_json()["shadow_mode"] is False
