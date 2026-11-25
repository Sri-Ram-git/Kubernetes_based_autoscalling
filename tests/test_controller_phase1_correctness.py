"""
Regression and correctness tests for KubePilot Phase 1 controller fixes.
Verifies:
1. Cooldown properly recorded when scaling patch is applied but verification fails/times out.
2. Dry-run never arms cooldown.
3. Disconnected Kubernetes API triggers safe fallback HOLD without scaling on fabricated state.
4. Non-blocking verification tracking and prevention of repeated scaling while previous action is pending.
5. Asymmetric / direction-specific cooldown distinguishing scale-up and scale-down behavior.
6. Genuine metric hysteresis deadband calculations and boundary enforcement.
7. Idempotent scaling behavior and verification state cleanup.
"""

import time
from unittest.mock import MagicMock, patch
import pytest

from controller.config import ControllerConfig
from controller.decision_controller import Decision, DecisionController
from controller.guardrails import GuardrailEngine, GuardrailResult
from controller.kubernetes_executor import ExecutionResult, KubernetesExecutor, WorkloadState
from controller.main import AutoscalingController
from controller.policy_engine import PolicyEngine
from controller.strategy_coordinator import StrategyCoordinator
from controller.telemetry import MetricSample, MetricStatus
from kubernetes.client.rest import ApiException


def _sample(name: str, value: float, status: MetricStatus = MetricStatus.VALID) -> MetricSample:
    return MetricSample(
        metric_name=name,
        value=value,
        timestamp=time.time(),
        status=status,
        source="test",
        query="query",
    )


def _build_test_engine():
    engine = PolicyEngine()
    engine.validate_and_parse({
        "version": "1.0",
        "policies": [
            {
                "id": "POLICY_SCALE_OUT",
                "name": "Scale-Out Policy",
                "enabled": True,
                "priority": 80,
                "metric": "cpu_utilization_percent",
                "operator": ">",
                "threshold": 75.0,
                "duration_seconds": 0,
                "action": "SCALE_OUT",
                "replica_delta": 2,
                "cooldown_seconds": 45.0,
            },
            {
                "id": "POLICY_SCALE_IN",
                "name": "Scale-In Policy",
                "enabled": True,
                "priority": 40,
                "metric": "cpu_utilization_percent",
                "operator": "<",
                "threshold": 25.0,
                "duration_seconds": 0,
                "action": "SCALE_IN",
                "replica_delta": -1,
                "cooldown_seconds": 90.0,
            },
        ],
    })
    return engine


# ==============================================================================
# Issue 1: Cooldown recorded on patch application even if verification fails
# ==============================================================================
@pytest.mark.usefixtures("capacity_ok")
def test_cooldown_recorded_when_patch_sent_but_api_exception_during_verification(request):
    """
    If patch_namespaced_deployment_scale succeeds, but verification loop encounters
    an ApiException, patch_applied must remain True and cooldown must be armed.
    """
    executor = KubernetesExecutor(namespace="test-ns", deployment_name="test-app", verification_timeout_seconds=0.5)
    executor._connected = True
    executor._apps_v1_api = MagicMock()

    # Initial deployment has 2 replicas
    dep_initial = MagicMock()
    dep_initial.spec.replicas = 2
    dep_initial.status.replicas = 2
    dep_initial.status.ready_replicas = 2
    dep_initial.status.available_replicas = 2

    # Patch succeeds
    executor._apps_v1_api.patch_namespaced_deployment_scale.return_value = MagicMock()

    # First call in get_workload_state returns initial state; subsequent read raises ApiException
    executor._apps_v1_api.read_namespaced_deployment.side_effect = [
        dep_initial,
        ApiException(status=503, reason="ServiceUnavailable"),
    ]

    res = executor.execute_scaling(action="SCALE_OUT", target_replicas=4, dry_run=False)

    # Verification failed with exception/disconnection, but patch was applied
    assert res.success is False
    assert res.patch_applied is True
    assert "ServiceUnavailable" in str(res.error) or "Cluster connection lost" in str(res.error)

    # Controller integration: verify cooldown is armed in decision_controller
    request.getfixturevalue("connected_workload")
    cfg = ControllerConfig.load("policies/scaling-policies.yaml")
    cfg.dry_run = False
    cfg.enable_live_execution = True
    controller = AutoscalingController(config=cfg)
    controller.strategy_coordinator.coordinate_and_execute = MagicMock(return_value=(
        GuardrailResult(True, "EXECUTE", 4, 4, 2, False, None, False, "Authorized"),
        res,
    ))

    controller.run_single_cycle(forced_metrics={"cpu_utilization_percent": 90.0})
    assert controller.decision_controller.last_scale_out_timestamp is not None
    assert controller.decision_controller.last_action_direction == "SCALE_OUT"


@pytest.mark.usefixtures("connected_workload")
def test_cooldown_recorded_when_verification_times_out():
    """
    When scaling patch is applied but pod rollout verification times out,
    cooldown must be armed to prevent runaway successive scale-outs.
    """
    cfg = ControllerConfig.load("policies/scaling-policies.yaml")
    cfg.dry_run = False
    cfg.enable_live_execution = True
    controller = AutoscalingController(config=cfg)

    timeout_exec_res = ExecutionResult(
        success=False,
        dry_run=False,
        initial_replicas=2,
        target_replicas=4,
        confirmed_replicas=2,
        action_type="SCALE_OUT",
        message="Scaling patch sent, but pod readiness verification timed out.",
        error="VerificationTimeout",
        patch_applied=True,
    )

    controller.strategy_coordinator.coordinate_and_execute = MagicMock(return_value=(
        GuardrailResult(True, "EXECUTE", 4, 4, 2, False, None, False, "Authorized"),
        timeout_exec_res,
    ))

    controller.run_single_cycle(forced_metrics={"cpu_utilization_percent": 95.0}, now=100.0)
    assert controller.decision_controller.last_scale_out_timestamp == 100.0
    assert controller.decision_controller.last_action_direction == "SCALE_OUT"

    # Next cycle within cooldown period must be HELD
    dec = controller.decision_controller.compute_decision(
        metrics={"cpu_utilization_percent": _sample("cpu_utilization_percent", 95.0)},
        current_replicas=4,
        now=120.0,
    )
    assert dec.action == "HOLD"
    assert dec.cooldown_active is True
    assert "cooldown is active" in dec.explanation


# ==============================================================================
# Issue 2: Dry-run never arms cooldown
# ==============================================================================
def test_dry_run_never_arms_cooldown():
    """
    Dry-run preview mode must NEVER arm cooldown or mutate timestamp state.
    """
    cfg = ControllerConfig.load("policies/scaling-policies.yaml")
    cfg.dry_run = True
    cfg.enable_live_execution = False
    controller = AutoscalingController(config=cfg)

    # Initial cooldown state is clean
    assert controller.decision_controller.last_action_timestamp is None
    assert controller.decision_controller.last_scale_out_timestamp is None

    # Run cycle with spike CPU
    log_rec = controller.run_single_cycle(
        forced_metrics={"cpu_utilization_percent": 95.0},
        now=100.0,
    )

    # Action was authorized in preview mode
    assert controller.latest_guardrail.is_dry_run is True
    assert controller.latest_execution.dry_run is True
    assert log_rec["guardrail"]["is_dry_run"] is True

    # Cooldown MUST NOT be armed
    assert controller.decision_controller.last_action_timestamp is None
    assert controller.decision_controller.last_scale_out_timestamp is None

    # Immediate subsequent cycle at t=101.0s should evaluate normally without cooldown hold
    dec2 = controller.decision_controller.compute_decision(
        metrics={"cpu_utilization_percent": _sample("cpu_utilization_percent", 95.0)},
        current_replicas=2,
        now=101.0,
    )
    assert dec2.action == "SCALE_OUT"
    assert dec2.cooldown_active is False


# ==============================================================================
# Issue 3: Disconnected Kubernetes API suspends scaling safely
# ==============================================================================
def test_disconnected_k8s_api_suspends_scaling():
    """
    When Kubernetes API is disconnected (and simulation_mode is False),
    controller must not scale using fabricated state. It must enter safe HOLD.
    """
    engine = _build_test_engine()
    ctrl = DecisionController(policy_engine=engine)

    # Workload state is disconnected
    offline_workload = WorkloadState(
        namespace="autoscaling-demo",
        name="sample-web-app",
        desired_replicas=2,
        current_replicas=2,
        ready_replicas=0,
        available_replicas=0,
        unavailable_replicas=2,
        connected=False,
        status_message="Cluster connection offline: connection refused",
        pods=[],
    )

    # Even with critical spike metrics, decision MUST be safe HOLD
    metrics = {"cpu_utilization_percent": _sample("cpu_utilization_percent", 98.0)}
    dec = ctrl.compute_decision(metrics=metrics, current_replicas=2, workload=offline_workload)

    assert dec.action == "HOLD"
    assert dec.proposed_replica_delta == 0
    assert dec.selected_policy_id == "FALLBACK_K8S_DISCONNECTED"
    assert "Kubernetes API Disconnected" in dec.explanation


# ==============================================================================
# Issue 4 & 7: Prevent repeated scaling actions while previous action is pending
# ==============================================================================
def test_prevent_repeated_scaling_while_action_is_pending_verification():
    """
    When a scaling patch was sent and rollout is still in progress (pending verification),
    subsequent scaling requests must be held to prevent runaway over-provisioning.
    """
    executor = KubernetesExecutor(namespace="test-ns", deployment_name="test-app")
    executor._connected = True
    executor.pending_target_replicas = 4
    executor.pending_deadline = time.time() + 60.0

    # Workload state: spec.replicas=4, but ready_replicas=2 (rollout unconverged)
    unconverged_workload = WorkloadState(
        namespace="test-ns",
        name="test-app",
        desired_replicas=4,
        current_replicas=4,
        ready_replicas=2,
        available_replicas=2,
        unavailable_replicas=2,
        connected=True,
        status_message="Rolling out",
        pods=[],
    )
    executor.get_workload_state = MagicMock(return_value=unconverged_workload)

    guardrails = GuardrailEngine(min_replicas=1, max_replicas=10, max_scale_step_up=2, dry_run=False, enable_live_execution=True)
    coord = StrategyCoordinator(executor=executor, guardrail_engine=guardrails, enforce_exclusive_ownership=False)

    # Attempt another SCALE_OUT to 6 while 4 is pending
    g_res, e_res = coord.coordinate_and_execute(
        proposed_action="SCALE_OUT",
        current_replicas=4,
        target_replicas=6,
        replica_delta=2,
    )

    assert g_res.action == "HOLD"
    assert g_res.approved is False
    assert "pending verification" in g_res.rejection_reason.lower()
    assert e_res.error == "PendingVerification"
    assert e_res.action_type == "HOLD"


def test_pending_verification_clears_when_rollout_converges():
    """
    When ready replicas catch up to target replicas, pending state clears automatically.
    """
    executor = KubernetesExecutor(namespace="test-ns", deployment_name="test-app")
    executor._connected = True
    executor.pending_target_replicas = 4
    executor.pending_deadline = time.time() + 60.0

    converged_workload = WorkloadState(
        namespace="test-ns",
        name="test-app",
        desired_replicas=4,
        current_replicas=4,
        ready_replicas=4,
        available_replicas=4,
        unavailable_replicas=0,
        connected=True,
        status_message="Healthy",
        pods=[],
    )

    is_pending, reason = executor.check_pending_verification(workload_state=converged_workload)
    assert is_pending is False
    assert executor.pending_target_replicas is None


# ==============================================================================
# Issue 5: Separate scale-up and scale-down cooldown behavior
# ==============================================================================
def test_separate_scale_up_and_scale_down_cooldowns():
    """
    Verifies that scale-up and scale-down track cooldowns independently:
    - Scale-in action does NOT block an urgent scale-out once direction-flip delay has elapsed.
    - Scale-out cooldown only restricts repeated scale-outs.
    """
    engine = _build_test_engine()
    ctrl = DecisionController(
        policy_engine=engine,
        default_cooldown_seconds=60.0,
        scale_up_cooldown_seconds=30.0,
        scale_down_cooldown_seconds=90.0,
        min_direction_flip_delay_seconds=15.0,
    )

    # Scale-in executed at t=100.0s (cooldown 90s)
    ctrl.record_action_executed(action="SCALE_IN", policy_id="POLICY_SCALE_IN", cooldown_seconds=90.0, now=100.0)
    assert ctrl.last_scale_in_timestamp == 100.0

    # At t=120.0s (20s later > 15s flip delay, but within 90s scale-in cooldown):
    # A critical spike demands SCALE_OUT
    spike_metrics = {"cpu_utilization_percent": _sample("cpu_utilization_percent", 90.0)}
    dec_out = ctrl.compute_decision(metrics=spike_metrics, current_replicas=2, now=120.0)

    # The urgent SCALE_OUT is NOT blocked by scale-in cooldown!
    assert dec_out.action == "SCALE_OUT"
    assert dec_out.proposed_replica_delta == 2

    # Execute the SCALE_OUT at t=120.0s (scale-out cooldown 30s)
    ctrl.record_action_executed(action="SCALE_OUT", policy_id="POLICY_SCALE_OUT", cooldown_seconds=30.0, now=120.0)

    # At t=135.0s (15s after scale-out, within 30s scale-out cooldown):
    # Another scale-out attempt is held by scale-out cooldown
    dec_out_held = ctrl.compute_decision(metrics=spike_metrics, current_replicas=4, now=135.0)
    assert dec_out_held.action == "HOLD"
    assert dec_out_held.cooldown_active is True

    # At t=170.0s (50s after scale-out > 45s policy cooldown):
    # Scale-out is permitted again
    dec_out_allowed = ctrl.compute_decision(metrics=spike_metrics, current_replicas=4, now=170.0)
    assert dec_out_allowed.action == "SCALE_OUT"


# ==============================================================================
# Issue 6: Genuine hysteresis deadband verification
# ==============================================================================
def test_genuine_hysteresis_deadband_reversal():
    """
    Verifies that the configured 5% metric hysteresis deadband suppresses borderline reversals:
    - Scale-in threshold: 25.0%. 5% deadband boundary is 23.75%.
    - Scale-out threshold: 75.0%. 5% deadband boundary is 78.75%.
    """
    engine = _build_test_engine()
    ctrl = DecisionController(
        policy_engine=engine,
        default_cooldown_seconds=10.0,
        min_direction_flip_delay_seconds=20.0,
        hysteresis_band_percent=5.0,
    )

    # Direction: SCALE_OUT at t=100.0s
    ctrl.record_action_executed(action="SCALE_OUT", policy_id="POLICY_SCALE_OUT", cooldown_seconds=10.0, now=100.0)

    # At t=150.0s (> 20s flip delay, > 10s cooldown):
    # CPU drops to 24.0% (< 25.0% threshold, but >= 23.75% deadband)
    metrics_borderline = {"cpu_utilization_percent": _sample("cpu_utilization_percent", 24.0)}
    dec_held = ctrl.compute_decision(metrics=metrics_borderline, current_replicas=4, now=150.0)
    assert dec_held.action == "HOLD"
    assert "within the 5.0% hysteresis deadband" in dec_held.explanation

    # CPU drops to 22.0% (< 23.75% deadband) -> escapes deadband
    metrics_clear = {"cpu_utilization_percent": _sample("cpu_utilization_percent", 22.0)}
    dec_in = ctrl.compute_decision(metrics=metrics_clear, current_replicas=4, now=150.0)
    assert dec_in.action == "SCALE_IN"
    assert dec_in.target_replicas == 3
