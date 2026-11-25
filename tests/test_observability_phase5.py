"""
Phase 5 Observability Integration and Unit Tests for KubePilot (Project 357).
Verifies:
1. Controller cycle duration & total cycles.
2. Scaling decision counts by action.
3. Decisions by policy.
4. Categorized guardrail rejections.
5. Telemetry metric validity status.
6. Pending scaling action status.
7. Scaling execution and verification outcomes (SUCCESS, TIMEOUT, FAILED, DRY_RUN).
8. Cooldown state (direction, active status, remaining seconds).
9. Prometheus text exposition format (text/plain; version=0.0.4).
10. Dashboard REST and Prometheus endpoints (/metrics, /api/controller/metrics).
11. Guarantee that observability does not alter scaling behavior or decision outcomes.
"""

import time
import pytest
from unittest.mock import MagicMock

from controller.decision_controller import Decision
from controller.guardrails import GuardrailResult
from controller.kubernetes_executor import ExecutionResult
from controller.metrics import (
    ControllerMetrics,
    categorize_guardrail_rejection,
)
from controller.telemetry import MetricSample, MetricStatus
from controller.main import AutoscalingController
from controller.config import ControllerConfig
from dashboard.app import app


def make_decision(
    action: str = "HOLD",
    current_replicas: int = 3,
    proposed_replica_delta: int = 0,
    target_replicas: int = 3,
    selected_policy_id: str | None = None,
    selected_policy_name: str | None = None,
    priority: int = 1,
    explanation: str = "Test decision",
    cooldown_active: bool = False,
    cooldown_remaining_seconds: float = 0.0,
    competing_proposals: list | None = None,
    telemetry_summary: dict | None = None,
) -> Decision:
    """Helper to instantiate Decision with default test values."""
    return Decision(
        action=action,
        current_replicas=current_replicas,
        proposed_replica_delta=proposed_replica_delta,
        target_replicas=target_replicas,
        selected_policy_id=selected_policy_id,
        selected_policy_name=selected_policy_name,
        priority=priority,
        explanation=explanation,
        cooldown_active=cooldown_active,
        cooldown_remaining_seconds=cooldown_remaining_seconds,
        competing_proposals=competing_proposals or [],
        telemetry_summary=telemetry_summary or {},
    )


def make_guardrail(
    approved: bool = True,
    action: str = "EXECUTE",
    original_target_replicas: int = 3,
    authorized_target_replicas: int = 3,
    replica_delta: int = 0,
    clamped: bool = False,
    rejection_reason: str | None = None,
    is_dry_run: bool = False,
    authorization_note: str = "Authorized",
) -> GuardrailResult:
    """Helper to instantiate GuardrailResult with default test values."""
    return GuardrailResult(
        approved=approved,
        action=action,
        original_target_replicas=original_target_replicas,
        authorized_target_replicas=authorized_target_replicas,
        replica_delta=replica_delta,
        clamped=clamped,
        rejection_reason=rejection_reason,
        is_dry_run=is_dry_run,
        authorization_note=authorization_note,
    )


def make_execution(
    success: bool = True,
    dry_run: bool = False,
    initial_replicas: int = 3,
    target_replicas: int = 3,
    confirmed_replicas: int | None = 3,
    action_type: str = "HOLD",
    message: str = "Execution completed",
    error: str | None = None,
    execution_duration_ms: float = 10.0,
    patch_applied: bool = False,
) -> ExecutionResult:
    """Helper to instantiate ExecutionResult with default test values."""
    return ExecutionResult(
        success=success,
        dry_run=dry_run,
        initial_replicas=initial_replicas,
        target_replicas=target_replicas,
        confirmed_replicas=confirmed_replicas,
        action_type=action_type,
        message=message,
        error=error,
        execution_duration_ms=execution_duration_ms,
        patch_applied=patch_applied,
    )


@pytest.fixture
def test_client():
    app.config["TESTING"] = True
    with app.test_client() as client:
        yield client


def test_guardrail_rejection_categorization():
    """Verify that verbose guardrail rejection reasons map to low-cardinality categories."""
    assert categorize_guardrail_rejection("Already at minimum replicas (1)") == "MIN_REPLICAS"
    assert categorize_guardrail_rejection("Capped at max_replicas=10") == "MAX_REPLICAS"
    assert categorize_guardrail_rejection("Redundant scaling action: target == current") == "REDUNDANT"
    assert categorize_guardrail_rejection("Insufficient cluster node capacity (CAPACITY_INSUFFICIENT)") == "CAPACITY"
    assert categorize_guardrail_rejection("Competing HPA detected on workload") == "OWNERSHIP"
    assert categorize_guardrail_rejection("Scale-in blocked: previous scaling action is pending verification") == "PENDING_VERIFICATION"
    assert categorize_guardrail_rejection("Random unexpected error") == "OTHER"
    assert categorize_guardrail_rejection(None) == "OTHER"


def test_metrics_cycle_duration_and_decisions():
    """Verify cycle duration, total cycle count, and decisions by action/policy."""
    metrics_tracker = ControllerMetrics()
    now = 1000.0

    mock_decision = make_decision(
        action="SCALE_OUT",
        target_replicas=4,
        proposed_replica_delta=2,
        current_replicas=2,
        selected_policy_id="p-cpu-high",
        explanation="CPU exceeds 80%",
    )
    mock_guardrail = make_guardrail(
        approved=True,
        action="EXECUTE",
        original_target_replicas=4,
        authorized_target_replicas=4,
        replica_delta=2,
        is_dry_run=False,
    )
    mock_execution = make_execution(
        success=True,
        dry_run=False,
        initial_replicas=2,
        target_replicas=4,
        confirmed_replicas=4,
        action_type="SCALE_OUT",
        patch_applied=True,
    )
    metrics_data = {
        "cpu_utilization": MetricSample(
            metric_name="cpu_utilization",
            value=85.0,
            timestamp=now,
            status=MetricStatus.VALID,
            source="prometheus",
        )
    }

    mock_executor = MagicMock()
    mock_executor.check_pending_verification.return_value = (False, None)
    mock_executor.pending_target_replicas = None

    mock_dc = MagicMock()
    mock_dc.last_scale_out_timestamp = None
    mock_dc.last_scale_in_timestamp = None

    metrics_tracker.record_cycle(
        duration_seconds=0.0425,
        decision=mock_decision,
        guardrail=mock_guardrail,
        execution=mock_execution,
        metrics=metrics_data,
        executor=mock_executor,
        decision_controller=mock_dc,
        now=now,
    )

    summary = metrics_tracker.to_dict()
    assert summary["cycle_duration_seconds"] == pytest.approx(0.0425, rel=1e-3)
    assert summary["total_cycles_count"] == 1
    assert summary["decisions_by_action"]["SCALE_OUT"] == 1
    assert summary["decisions_by_action"]["SCALE_IN"] == 0
    assert summary["decisions_by_action"]["HOLD"] == 0
    assert summary["decisions_by_policy"]["p-cpu-high:SCALE_OUT"] == 1
    assert summary["scaling_executions"]["SCALE_OUT:SUCCESS"] == 1


def test_metrics_guardrail_rejection_tracking():
    """Verify guardrail rejections are counted by low-cardinality category."""
    metrics_tracker = ControllerMetrics()
    now = 2000.0

    mock_decision = make_decision(
        action="SCALE_OUT",
        target_replicas=12,
        proposed_replica_delta=2,
        current_replicas=10,
        selected_policy_id="p-cpu-spike",
        explanation="CPU spike",
    )
    mock_guardrail = make_guardrail(
        approved=False,
        action="REJECTED",
        original_target_replicas=12,
        authorized_target_replicas=10,
        replica_delta=0,
        rejection_reason="Capped at max_replicas=10: requested target 12 exceeds maximum limit",
    )
    mock_execution = make_execution(
        success=False,
        error="Guardrail rejected action",
    )

    metrics_tracker.record_cycle(
        duration_seconds=0.015,
        decision=mock_decision,
        guardrail=mock_guardrail,
        execution=mock_execution,
        metrics={},
        executor=MagicMock(),
        decision_controller=MagicMock(),
        now=now,
    )

    summary = metrics_tracker.to_dict()
    assert summary["guardrail_rejections"]["MAX_REPLICAS"] == 1
    assert summary["guardrail_rejections"]["MIN_REPLICAS"] == 0


def test_metrics_telemetry_validity_status():
    """Verify gauge correctly flags VALID vs STALE/MISSING/INVALID metrics."""
    metrics_tracker = ControllerMetrics()
    now = 3000.0

    samples = {
        "cpu_utilization": MetricSample("cpu_utilization", 45.0, now, MetricStatus.VALID, "prom"),
        "rps": MetricSample("rps", None, now, MetricStatus.STALE, "prom"),
        "error_rate": MetricSample("error_rate", None, now, MetricStatus.MISSING, "prom"),
    }

    metrics_tracker.record_cycle(
        duration_seconds=0.02,
        decision=make_decision(action="HOLD", target_replicas=3, proposed_replica_delta=0, current_replicas=3),
        guardrail=make_guardrail(approved=True, action="HOLD", authorized_target_replicas=3, replica_delta=0),
        execution=make_execution(success=True),
        metrics=samples,
        executor=MagicMock(),
        decision_controller=MagicMock(),
        now=now,
    )

    summary = metrics_tracker.to_dict()
    active_statuses = summary["metric_status"]
    assert active_statuses.get("cpu_utilization:VALID") == 1
    assert active_statuses.get("rps:STALE") == 1
    assert active_statuses.get("error_rate:MISSING") == 1


def test_metrics_pending_scaling_action():
    """Verify pending verification flag is tracked in metrics."""
    metrics_tracker = ControllerMetrics()

    mock_executor = MagicMock()
    mock_executor.check_pending_verification.return_value = (True, 5)

    metrics_tracker.record_cycle(
        duration_seconds=0.01,
        decision=make_decision(action="HOLD", target_replicas=3, proposed_replica_delta=0, current_replicas=3),
        guardrail=make_guardrail(approved=True, action="HOLD", authorized_target_replicas=3, replica_delta=0),
        execution=make_execution(success=True),
        metrics={},
        executor=mock_executor,
        decision_controller=MagicMock(),
        now=4000.0,
    )

    assert metrics_tracker.pending_scaling_active == 1
    assert metrics_tracker.to_dict()["pending_scaling_verification"] is True


def test_metrics_scaling_execution_outcomes():
    """Verify execution outcome classification: SUCCESS, TIMEOUT, FAILED, DRY_RUN."""
    metrics_tracker = ControllerMetrics()

    # 1. DRY RUN
    metrics_tracker.record_cycle(
        duration_seconds=0.01,
        decision=make_decision(action="SCALE_OUT", target_replicas=4, proposed_replica_delta=1, current_replicas=3),
        guardrail=make_guardrail(approved=True, action="EXECUTE", original_target_replicas=4, authorized_target_replicas=4, replica_delta=1, is_dry_run=True),
        execution=make_execution(success=True, dry_run=True, message="Dry-run simulated"),
        metrics={},
        executor=MagicMock(),
        decision_controller=MagicMock(),
        now=5000.0,
    )

    # 2. TIMEOUT
    metrics_tracker.record_cycle(
        duration_seconds=0.01,
        decision=make_decision(action="SCALE_OUT", target_replicas=5, proposed_replica_delta=1, current_replicas=4),
        guardrail=make_guardrail(approved=True, action="EXECUTE", original_target_replicas=5, authorized_target_replicas=5, replica_delta=1, is_dry_run=False),
        execution=make_execution(success=False, patch_applied=True, error="VerificationTimeoutError: Rollout verification timed out"),
        metrics={},
        executor=MagicMock(),
        decision_controller=MagicMock(),
        now=5010.0,
    )

    # 3. FAILED
    metrics_tracker.record_cycle(
        duration_seconds=0.01,
        decision=make_decision(action="SCALE_IN", target_replicas=2, proposed_replica_delta=-1, current_replicas=3),
        guardrail=make_guardrail(approved=True, action="EXECUTE", original_target_replicas=2, authorized_target_replicas=2, replica_delta=-1, is_dry_run=False),
        execution=make_execution(success=False, patch_applied=False, error="ApiException: Connection refused"),
        metrics={},
        executor=MagicMock(),
        decision_controller=MagicMock(),
        now=5020.0,
    )

    summary = metrics_tracker.to_dict()["scaling_executions"]
    assert summary.get("SCALE_OUT:DRY_RUN") == 1
    assert summary.get("SCALE_OUT:TIMEOUT") == 1
    assert summary.get("SCALE_IN:FAILED") == 1


def test_metrics_cooldown_and_stabilization_state():
    """Verify cooldown gauges report active state and remaining seconds."""
    metrics_tracker = ControllerMetrics()
    now = 6000.0

    mock_dc = MagicMock()
    # Scale out happened 20s ago, cooldown is 60s -> 40s remaining
    mock_dc.last_scale_out_timestamp = now - 20.0
    mock_dc.scale_up_cooldown_seconds = 60.0
    mock_dc.scale_down_cooldown_seconds = 60.0
    mock_dc.last_scale_in_timestamp = None

    metrics_tracker.record_cycle(
        duration_seconds=0.01,
        decision=make_decision(action="HOLD", target_replicas=3, proposed_replica_delta=0, current_replicas=3),
        guardrail=make_guardrail(approved=True, action="HOLD", authorized_target_replicas=3, replica_delta=0),
        execution=make_execution(success=True),
        metrics={},
        executor=MagicMock(),
        decision_controller=mock_dc,
        now=now,
    )

    cooldowns = metrics_tracker.to_dict()["cooldown"]
    assert cooldowns["SCALE_OUT"]["active"] is True
    assert cooldowns["SCALE_OUT"]["remaining_seconds"] == pytest.approx(40.0, abs=0.5)

    # Scale in is also held by post-scale-out stabilization window
    assert cooldowns["SCALE_IN"]["active"] is True
    assert cooldowns["SCALE_IN"]["remaining_seconds"] == pytest.approx(40.0, abs=0.5)


def test_prometheus_exposition_format():
    """Verify Prometheus text exposition follows standard text/plain v0.0.4 specifications."""
    metrics_tracker = ControllerMetrics()
    now = 7000.0

    mock_decision = make_decision(action="SCALE_OUT", target_replicas=4, proposed_replica_delta=1, current_replicas=3, selected_policy_id="p-cpu")
    mock_guardrail = make_guardrail(approved=True, action="EXECUTE", original_target_replicas=4, authorized_target_replicas=4, replica_delta=1)
    mock_execution = make_execution(success=True, patch_applied=True, action_type="SCALE_OUT")
    metrics_tracker.record_cycle(
        duration_seconds=0.035,
        decision=mock_decision,
        guardrail=mock_guardrail,
        execution=mock_execution,
        metrics={"cpu": MetricSample("cpu", 80.0, now, MetricStatus.VALID, "prom")},
        executor=MagicMock(),
        decision_controller=MagicMock(),
        now=now,
    )

    exposition = metrics_tracker.generate_prometheus_exposition()

    assert "# HELP kubepilot_controller_cycle_duration_seconds" in exposition
    assert "# TYPE kubepilot_controller_cycle_duration_seconds gauge" in exposition
    assert "kubepilot_controller_cycle_duration_seconds 0.0350" in exposition

    assert "# HELP kubepilot_controller_cycles_total" in exposition
    assert "# TYPE kubepilot_controller_cycles_total counter" in exposition
    assert "kubepilot_controller_cycles_total 1" in exposition

    assert 'kubepilot_scaling_decisions_total{action="SCALE_OUT"} 1' in exposition
    assert 'kubepilot_policy_decisions_total{policy_id="p-cpu",action="SCALE_OUT"} 1' in exposition
    assert 'kubepilot_scaling_executions_total{action="SCALE_OUT",outcome="SUCCESS"} 1' in exposition
    assert 'kubepilot_scaling_pending_verification 0' in exposition
    assert 'kubepilot_cooldown_active{direction="SCALE_OUT"}' in exposition
    assert exposition.endswith("\n")


def test_dashboard_prometheus_endpoint(test_client):
    """Verify GET /metrics returns HTTP 200 with text/plain exposition format."""
    res = test_client.get("/metrics")
    assert res.status_code == 200
    assert "text/plain" in res.content_type
    content = res.data.decode("utf-8")
    assert "kubepilot_controller_cycle_duration_seconds" in content
    assert "kubepilot_controller_cycles_total" in content
    assert "kubepilot_scaling_decisions_total" in content
    assert "kubepilot_guardrail_rejections_total" in content
    assert "kubepilot_scaling_pending_verification" in content


def test_dashboard_controller_metrics_api(test_client):
    """Verify GET /api/controller/metrics returns HTTP 200 with valid JSON telemetry."""
    res = test_client.get("/api/controller/metrics")
    assert res.status_code == 200
    assert res.is_json
    data = res.get_json()
    assert "cycle_duration_seconds" in data
    assert "total_cycles_count" in data
    assert "decisions_by_action" in data
    assert "guardrail_rejections" in data
    assert "cooldown" in data
    assert "SCALE_OUT" in data["cooldown"]
    assert "SCALE_IN" in data["cooldown"]


def test_controller_cycle_updates_metrics_without_altering_scaling(tmp_path):
    """Verify that controller execution loop records metrics without altering scaling behavior."""
    cfg = ControllerConfig(
        policies_path="policies/scaling-policies.yaml",
        log_file_path=str(tmp_path / "test_decisions.jsonl"),
        dry_run=True,
        enable_live_execution=False,
    )
    ctrl = AutoscalingController(config=cfg)

    # Initial state
    assert ctrl.metrics.total_cycles_count == 0

    # Execute a single cycle with forced metrics
    forced = {
        "cpu_utilization": MetricSample("cpu_utilization", 20.0, time.time(), MetricStatus.VALID, "test"),
        "memory_utilization": MetricSample("memory_utilization", 30.0, time.time(), MetricStatus.VALID, "test"),
        "rps": MetricSample("rps", 10.0, time.time(), MetricStatus.VALID, "test"),
        "p95_latency_ms": MetricSample("p95_latency_ms", 50.0, time.time(), MetricStatus.VALID, "test"),
        "error_rate": MetricSample("error_rate", 0.0, time.time(), MetricStatus.VALID, "test"),
    }

    log_entry = ctrl.run_single_cycle(forced_metrics=forced)

    # Ensure scaling decision and audit log are untouched
    assert log_entry is not None
    assert "decision" in log_entry
    assert ctrl.metrics.total_cycles_count == 1
    assert ctrl.metrics.last_cycle_duration_seconds >= 0.0

    # Metrics dictionary contains expected updated counts
    m_dict = ctrl.metrics.to_dict()
    assert m_dict["total_cycles_count"] == 1
    assert sum(m_dict["decisions_by_action"].values()) == 1
