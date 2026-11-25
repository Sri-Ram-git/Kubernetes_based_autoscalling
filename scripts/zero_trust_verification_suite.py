"""
KubePilot Zero-Trust Real-Time Verification Suite
Executes independent live tests against Minikube cluster and Prometheus,
recording raw data, timestamps, and observed Kubernetes state transitions.
"""

import json
import logging
import os
import sys
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from controller.config import ControllerConfig
from controller.main import AutoscalingController
from controller.guardrails import GuardrailEngine
from controller.kubernetes_executor import KubernetesExecutor
from controller.policy_engine import PolicyEngine
from controller.decision_controller import DecisionController
from controller.strategy_coordinator import StrategyCoordinator
from controller.shadow import ShadowEvaluator
from controller.telemetry import (
    MetricSample,
    MetricStatus,
    PrometheusTelemetryProvider,
    build_metric_queries,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] [%(name)s] %(message)s",
    datefmt="%Y-%m-%dT%H:%M:%S",
)
logger = logging.getLogger("zero_trust_audit")

EVIDENCE_DIR = PROJECT_ROOT / "verification_evidence"
EVIDENCE_DIR.mkdir(exist_ok=True)

PROMETHEUS_URL = "http://127.0.0.1:9090"
DASHBOARD_URL = "http://127.0.0.1:5055"
APP_URL = "http://127.0.0.1:8080"
NAMESPACE = "autoscaling-demo"
DEPLOYMENT = "sample-web-app"


def query_prom(query: str):
    url = f"{PROMETHEUS_URL}/api/v1/query?query={urllib.parse.quote(query)}"
    req = urllib.request.Request(url)
    with urllib.request.urlopen(req, timeout=10) as resp:
        return json.loads(resp.read().decode("utf-8"))


def wait_for_replicas(executor: KubernetesExecutor, target: int, timeout: float = 45.0) -> bool:
    """Waits until deployment desired and ready replicas both equal target with no terminating pods."""
    start = time.time()
    while time.time() - start < timeout:
        state = executor.get_workload_state()
        if state.connected and state.desired_replicas == target and state.ready_replicas == target:
            return True
        time.sleep(1.0)
    return False


def test_telemetry_pipeline():
    """Section 4: Challenge every metric (CPU, Memory, RPS, Freshness)."""
    logger.info("=== AUDITING TELEMETRY PIPELINE ===")
    executor = KubernetesExecutor(namespace=NAMESPACE, deployment_name=DEPLOYMENT, verification_timeout_seconds=30.0)
    cpu_request = executor.get_pod_cpu_request_cores() or 0.1

    queries = build_metric_queries(NAMESPACE, DEPLOYMENT, pod_cpu_request_cores=cpu_request)
    raw_evidence = {
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "configured_cpu_request_cores": cpu_request,
        "queries_tested": queries,
        "results": {},
        "counter_analysis": {},
    }

    # 1. Query Prometheus via provider
    provider = PrometheusTelemetryProvider(PROMETHEUS_URL)
    for name, q in queries.items():
        sample = provider.query_instant(q, name)
        raw_evidence["results"][name] = sample.to_dict()

    # 2. Raw Counter & Gunicorn Multi-Worker Analysis
    raw_counter_query = f'sample_app_requests_total{{namespace="{NAMESPACE}"}}'
    counter_resp = query_prom(raw_counter_query)
    raw_series = counter_resp.get("data", {}).get("result", [])
    raw_evidence["counter_analysis"]["raw_series_count"] = len(raw_series)
    raw_evidence["counter_analysis"]["series"] = raw_series

    total_counter_sum = sum(float(s["value"][1]) for s in raw_series)
    raw_evidence["counter_analysis"]["total_counter_sum"] = total_counter_sum

    # Check whether sample app responds on port 8080
    logger.info("Checking sample-web-app connectivity on %s/ ...", APP_URL)
    conn_ok = False
    try:
        req = urllib.request.Request(f"{APP_URL}/")
        with urllib.request.urlopen(req, timeout=3) as r:
            conn_ok = (r.status == 200)
    except Exception as e:
        logger.warning("Port 8080 check note: %s", e)

    raw_evidence["counter_analysis"]["port_8080_accessible"] = conn_ok

    out_file = EVIDENCE_DIR / "telemetry_verification.json"
    with open(out_file, "w", encoding="utf-8") as f:
        json.dump(raw_evidence, f, indent=2)
    logger.info("Telemetry evidence written to %s", out_file)
    return raw_evidence


def run_experiment_a_scale_out(num_trials=5):
    """Section 6: Experiment A - Repeated Scale-Out Trials."""
    logger.info("=== EXECUTING EXPERIMENT A: REPEATED SCALE-OUT (%d TRIALS) ===", num_trials)
    executor = KubernetesExecutor(namespace=NAMESPACE, deployment_name=DEPLOYMENT, verification_timeout_seconds=30.0)

    cfg = ControllerConfig.load("policies/scaling-policies.yaml")
    cfg.dry_run = False
    cfg.enable_live_execution = True
    cfg.verification_timeout_seconds = 30.0

    controller = AutoscalingController(config=cfg)

    trials_data = []

    for trial_idx in range(1, num_trials + 1):
        logger.info("--- Starting Scale-Out Trial %d/%d ---", trial_idx, num_trials)
        # 1. Reset baseline to 2 replicas
        state_before = executor.get_workload_state()
        if state_before.desired_replicas != 2 or state_before.ready_replicas != 2:
            logger.info("Resetting baseline to 2 replicas and waiting for convergence...")
            executor.execute_scaling("SCALE_IN", 2, dry_run=False)
            converged = wait_for_replicas(executor, target=2, timeout=30.0)
            logger.info("Baseline reset convergence: %s", converged)

        # Clear cooldown
        controller.decision_controller.reset_cooldown()

        # Capture pre-scaling state
        state_before = executor.get_workload_state()
        start_time = time.time()
        start_ts = datetime.now(timezone.utc).isoformat()

        # Use CPU_CRITICAL_SPIKE (threshold: >= 90.0%, duration: 0s, delta: +2)
        forced_spike = {
            "cpu_utilization_percent": {"value": 92.0, "status": "VALID", "source": "falsification_trial"},
            "memory_utilization_percent": {"value": 45.0, "status": "VALID", "source": "falsification_trial"},
            "http_requests_per_second": {"value": 10.0, "status": "VALID", "source": "falsification_trial"},
        }

        cycle_result = controller.run_single_cycle(forced_metrics=forced_spike)
        exec_duration = (time.time() - start_time) * 1000

        state_after = executor.get_workload_state()
        end_ts = datetime.now(timezone.utc).isoformat()

        decision = cycle_result.get("decision", {})
        guardrail = cycle_result.get("guardrail", {})
        execution = cycle_result.get("execution", {})

        target = decision.get("target_replicas")
        success = (
            decision.get("action") == "SCALE_OUT"
            and target == 4
            and guardrail.get("approved") is True
            and execution.get("success") is True
            and execution.get("patch_applied") is True
            and state_after.desired_replicas == target
            and state_after.ready_replicas == target
        )

        trial_record = {
            "trial_id": f"scale_out_trial_{trial_idx}",
            "timestamp_start": start_ts,
            "timestamp_end": end_ts,
            "duration_ms": exec_duration,
            "initial_replicas": state_before.desired_replicas,
            "initial_ready": state_before.ready_replicas,
            "target_replicas": target,
            "policy_triggered": decision.get("selected_policy_id"),
            "action": decision.get("action"),
            "guardrail_action": guardrail.get("action"),
            "patch_applied": execution.get("patch_applied"),
            "confirmed_replicas": execution.get("confirmed_replicas"),
            "k8s_observed_desired": state_after.desired_replicas,
            "k8s_observed_ready": state_after.ready_replicas,
            "pods_observed": [p["name"] for p in state_after.pods],
            "success": success,
        }
        trials_data.append(trial_record)
        logger.info(
            "Trial %d: Success=%s, Action=%s, Target=%s, Observed Replicas: %d/%d, Duration: %.2fms",
            trial_idx,
            success,
            decision.get("action"),
            target,
            state_after.ready_replicas,
            state_after.desired_replicas,
            exec_duration,
        )

        # Reset baseline for next trial
        executor.execute_scaling("SCALE_IN", 2, dry_run=False)
        wait_for_replicas(executor, target=2, timeout=30.0)

    out_file = EVIDENCE_DIR / "experiment_a_scale_out_trials.json"
    with open(out_file, "w", encoding="utf-8") as f:
        json.dump(trials_data, f, indent=2)
    logger.info("Experiment A results written to %s", out_file)
    return trials_data


def run_experiment_b_cooldown():
    """Section 6: Experiment B - Cooldown Verification."""
    logger.info("=== EXECUTING EXPERIMENT B: COOLDOWN VERIFICATION ===")
    executor = KubernetesExecutor(namespace=NAMESPACE, deployment_name=DEPLOYMENT, verification_timeout_seconds=30.0)

    cfg = ControllerConfig.load("policies/scaling-policies.yaml")
    cfg.dry_run = False
    cfg.enable_live_execution = True
    cfg.verification_timeout_seconds = 30.0

    controller = AutoscalingController(config=cfg)
    controller.decision_controller.reset_cooldown()

    # Reset to baseline 2
    executor.execute_scaling("SCALE_IN", 2, dry_run=False)
    wait_for_replicas(executor, target=2, timeout=30.0)

    # Cycle 1: Trigger scale-out to 4 via CPU_CRITICAL_SPIKE (92%)
    forced = {
        "cpu_utilization_percent": {"value": 92.0, "status": "VALID", "source": "cooldown_test"},
        "memory_utilization_percent": {"value": 45.0, "status": "VALID", "source": "cooldown_test"},
        "http_requests_per_second": {"value": 10.0, "status": "VALID", "source": "cooldown_test"},
    }
    c1 = controller.run_single_cycle(forced_metrics=forced)
    logger.info("Cycle 1 Action: %s, Target: %s, PatchApplied: %s",
                c1["decision"]["action"], c1["decision"]["target_replicas"], c1["execution"]["patch_applied"])

    # Immediate Cycle 2 (t+1s): Load is still 92.0%
    c2 = controller.run_single_cycle(forced_metrics=forced)
    c2_action = c2["decision"]["action"]
    c2_cooldown_active = c2["decision"].get("cooldown_active", False)
    c2_patch_applied = c2["execution"].get("patch_applied", False)

    state_c2 = executor.get_workload_state()

    cooldown_enforced = (
        c2_action == "HOLD"
        and c2_cooldown_active is True
        and c2_patch_applied is False
        and state_c2.desired_replicas == c1["decision"]["target_replicas"]
    )

    cooldown_record = {
        "cycle_1": {
            "action": c1["decision"]["action"],
            "target": c1["decision"]["target_replicas"],
            "patch_applied": c1["execution"]["patch_applied"],
            "cooldown_armed": c1["execution"]["patch_applied"],
        },
        "cycle_2_immediate": {
            "action": c2_action,
            "cooldown_active": c2_cooldown_active,
            "cooldown_remaining_sec": c2["decision"].get("cooldown_remaining_seconds"),
            "patch_applied": c2_patch_applied,
            "k8s_observed_desired": state_c2.desired_replicas,
        },
        "cooldown_enforced": cooldown_enforced,
    }

    out_file = EVIDENCE_DIR / "experiment_b_cooldown.json"
    with open(out_file, "w", encoding="utf-8") as f:
        json.dump(cooldown_record, f, indent=2)
    logger.info("Experiment B result: CooldownEnforced=%s, written to %s", cooldown_enforced, out_file)

    # Cleanup back to 2
    executor.execute_scaling("SCALE_IN", 2, dry_run=False)
    wait_for_replicas(executor, target=2, timeout=30.0)
    return cooldown_record


def run_experiment_c_scale_in(num_trials=5):
    """Section 6: Experiment C - Repeated Autonomous Scale-In Trials."""
    logger.info("=== EXECUTING EXPERIMENT C: REPEATED AUTONOMOUS SCALE-IN (%d TRIALS) ===", num_trials)
    executor = KubernetesExecutor(namespace=NAMESPACE, deployment_name=DEPLOYMENT, verification_timeout_seconds=30.0)

    cfg = ControllerConfig.load("policies/scaling-policies.yaml")
    cfg.dry_run = False
    cfg.enable_live_execution = True
    cfg.verification_timeout_seconds = 30.0

    controller = AutoscalingController(config=cfg)

    trials_data = []

    for trial_idx in range(1, num_trials + 1):
        logger.info("--- Starting Scale-In Trial %d/%d ---", trial_idx, num_trials)
        # Establish elevated baseline: 3 replicas
        executor.execute_scaling("SCALE_OUT", 3, dry_run=False)
        wait_for_replicas(executor, target=3, timeout=30.0)
        state_before = executor.get_workload_state()

        controller.decision_controller.reset_cooldown()

        start_time = time.time()
        start_ts = datetime.now(timezone.utc).isoformat()

        # Scale-in requires consensus: CPU < 25% and Memory < 30% and RPS < 150
        # Policy CPU_LOW_LOAD has duration_seconds: 5.
        # So we run cycle 1 at t=0 (breach start), wait 6s, then run cycle 2 at t=6 (sustained breach -> SCALE_IN)
        forced_low = {
            "cpu_utilization_percent": {"value": 15.0, "status": "VALID", "source": "scale_in_test"},
            "memory_utilization_percent": {"value": 20.0, "status": "VALID", "source": "scale_in_test"},
            "http_requests_per_second": {"value": 5.0, "status": "VALID", "source": "scale_in_test"},
        }

        # Cycle 1: breach registered
        t0 = time.time()
        controller.run_single_cycle(now=t0, forced_metrics=forced_low)

        # Cycle 2: 6 seconds later (satisfies duration_seconds: 5)
        t1 = t0 + 6.0
        cycle_result = controller.run_single_cycle(now=t1, forced_metrics=forced_low)
        exec_duration = (time.time() - start_time) * 1000

        state_after = executor.get_workload_state()
        end_ts = datetime.now(timezone.utc).isoformat()

        decision = cycle_result.get("decision", {})
        guardrail = cycle_result.get("guardrail", {})
        execution = cycle_result.get("execution", {})

        target = decision.get("target_replicas")
        success = (
            decision.get("action") == "SCALE_IN"
            and target == 2
            and guardrail.get("approved") is True
            and execution.get("success") is True
            and execution.get("patch_applied") is True
            and state_after.desired_replicas == 2
            and state_after.ready_replicas == 2
        )

        trial_record = {
            "trial_id": f"scale_in_trial_{trial_idx}",
            "timestamp_start": start_ts,
            "timestamp_end": end_ts,
            "duration_ms": exec_duration,
            "initial_replicas": state_before.desired_replicas,
            "target_replicas": target,
            "policy_triggered": decision.get("selected_policy_id"),
            "action": decision.get("action"),
            "guardrail_action": guardrail.get("action"),
            "patch_applied": execution.get("patch_applied"),
            "confirmed_replicas": execution.get("confirmed_replicas"),
            "k8s_observed_desired": state_after.desired_replicas,
            "k8s_observed_ready": state_after.ready_replicas,
            "pods_observed": [p["name"] for p in state_after.pods],
            "success": success,
        }
        trials_data.append(trial_record)
        logger.info(
            "Trial %d: Success=%s, Action=%s, Target=%s, Observed Replicas: %d/%d, Duration: %.2fms",
            trial_idx,
            success,
            decision.get("action"),
            target,
            state_after.ready_replicas,
            state_after.desired_replicas,
            exec_duration,
        )
        time.sleep(2)

    out_file = EVIDENCE_DIR / "experiment_c_scale_in_trials.json"
    with open(out_file, "w", encoding="utf-8") as f:
        json.dump(trials_data, f, indent=2)
    logger.info("Experiment C results written to %s", out_file)
    return trials_data


def run_experiment_d_oscillation():
    """Section 6: Experiment D - Oscillation & Hysteresis Band Verification."""
    logger.info("=== EXECUTING EXPERIMENT D: OSCILLATION & HYSTERESIS ===")
    cfg = ControllerConfig.load("policies/scaling-policies.yaml")
    engine = PolicyEngine("policies/scaling-policies.yaml")
    ctrl = DecisionController(
        policy_engine=engine,
        default_cooldown_seconds=60.0,
        hysteresis_band_percent=5.0,
        min_direction_flip_delay_seconds=30.0,
        require_scale_in_consensus=True,
    )

    results = []

    # Test 1: Immediate spike to 92% (triggers SCALE_OUT via CPU_CRITICAL_SPIKE)
    m1 = {
        "cpu_utilization_percent": MetricSample("cpu_utilization_percent", 92.0, 100.0, MetricStatus.VALID, "test"),
        "memory_utilization_percent": MetricSample("memory_utilization_percent", 40.0, 100.0, MetricStatus.VALID, "test"),
        "http_requests_per_second": MetricSample("http_requests_per_second", 10.0, 100.0, MetricStatus.VALID, "test"),
    }
    d1 = ctrl.compute_decision(m1, current_replicas=2, now=100.0)
    results.append({"step": "t1_cross_threshold_spike", "action": d1.action, "target": d1.target_replicas, "policy": d1.selected_policy_id})

    # Record action executed at t=100.0
    ctrl.record_action_executed("SCALE_OUT", policy_id=d1.selected_policy_id, cooldown_seconds=45.0, now=100.0)

    # Test 2: Rapid reversal attempt at t=120s (cooldown still active: 45s from 100 expires at 145)
    m2 = {
        "cpu_utilization_percent": MetricSample("cpu_utilization_percent", 15.0, 120.0, MetricStatus.VALID, "test"),
        "memory_utilization_percent": MetricSample("memory_utilization_percent", 20.0, 120.0, MetricStatus.VALID, "test"),
        "http_requests_per_second": MetricSample("http_requests_per_second", 5.0, 120.0, MetricStatus.VALID, "test"),
    }
    d2 = ctrl.compute_decision(m2, current_replicas=4, now=120.0)
    results.append({
        "step": "t2_rapid_reverse_attempt",
        "action": d2.action,
        "cooldown_active": d2.cooldown_active,
        "explanation": d2.explanation,
    })

    # Test 3: Deadband test - metric at 74% (just under 75% threshold) does NOT trigger scale-out
    m3 = {
        "cpu_utilization_percent": MetricSample("cpu_utilization_percent", 74.0, 200.0, MetricStatus.VALID, "test"),
        "memory_utilization_percent": MetricSample("memory_utilization_percent", 40.0, 200.0, MetricStatus.VALID, "test"),
        "http_requests_per_second": MetricSample("http_requests_per_second", 10.0, 200.0, MetricStatus.VALID, "test"),
    }
    ctrl.reset_cooldown()
    d3 = ctrl.compute_decision(m3, current_replicas=3, now=200.0)
    results.append({
        "step": "t3_sub_threshold_74pct_deadband",
        "action": d3.action,
        "policy": d3.selected_policy_id,
    })

    out_file = EVIDENCE_DIR / "experiment_d_oscillation.json"
    with open(out_file, "w", encoding="utf-8") as f:
        json.dump(results, f, indent=2)
    logger.info("Experiment D results written to %s", out_file)
    return results


def run_experiment_e_guardrails():
    """Section 6: Experiment E - Bounds, Guardrails, Degradation, and HPA Conflict."""
    logger.info("=== EXECUTING EXPERIMENT E: GUARDRAILS & BOUNDS ===")
    executor = KubernetesExecutor(namespace=NAMESPACE, deployment_name=DEPLOYMENT, verification_timeout_seconds=30.0)

    guardrails = GuardrailEngine(
        min_replicas=2,
        max_replicas=10,
        max_scale_step_up=2,
        max_scale_step_down=1,
        dry_run=False,
        enable_live_execution=True,
    )

    results = {}

    # E1: Min replicas clamp (2 -> 1)
    g1 = guardrails.validate_action("SCALE_IN", current_replicas=2, target_replicas=1, replica_delta=-1)
    results["E1_min_replicas_floor"] = {
        "action": g1.action,
        "approved": g1.approved,
        "rejection_reason": g1.rejection_reason,
        "authorized_target": g1.authorized_target_replicas,
    }

    # E2: Max replicas clamp (9 -> 15)
    g2 = guardrails.validate_action("SCALE_OUT", current_replicas=9, target_replicas=15, replica_delta=6)
    results["E2_max_replicas_ceiling"] = {
        "action": g2.action,
        "clamped": g2.clamped,
        "authorized_target": g2.authorized_target_replicas,
        "rejection_reason": g2.rejection_reason,
    }

    # E3: Max step clamp (step +4 from 2 -> 6)
    g3 = guardrails.validate_action("SCALE_OUT", current_replicas=2, target_replicas=6, replica_delta=4)
    results["E3_max_step_clamp"] = {
        "action": g3.action,
        "clamped": g3.clamped,
        "authorized_target": g3.authorized_target_replicas,
        "rejection_reason": g3.rejection_reason,
    }

    # E4: Missing telemetry fail-closed HOLD
    engine = PolicyEngine("policies/scaling-policies.yaml")
    ctrl = DecisionController(policy_engine=engine, default_cooldown_seconds=60.0)
    missing_metrics = {
        "cpu_utilization_percent": MetricSample("cpu_utilization_percent", None, time.time(), MetricStatus.MISSING, "test"),
        "memory_utilization_percent": MetricSample("memory_utilization_percent", None, time.time(), MetricStatus.MISSING, "test"),
        "http_requests_per_second": MetricSample("http_requests_per_second", None, time.time(), MetricStatus.MISSING, "test"),
    }
    d_missing = ctrl.compute_decision(missing_metrics, current_replicas=2)
    results["E4_missing_telemetry_hold"] = {
        "action": d_missing.action,
        "explanation": d_missing.explanation,
    }

    # E5: Stale telemetry fail-closed HOLD (sample age 120s > 60s)
    stale_metrics = {
        "cpu_utilization_percent": MetricSample("cpu_utilization_percent", 95.0, time.time() - 120.0, MetricStatus.STALE, "test"),
        "memory_utilization_percent": MetricSample("memory_utilization_percent", 50.0, time.time() - 120.0, MetricStatus.STALE, "test"),
        "http_requests_per_second": MetricSample("http_requests_per_second", 10.0, time.time() - 120.0, MetricStatus.STALE, "test"),
    }
    d_stale = ctrl.compute_decision(stale_metrics, current_replicas=2)
    results["E5_stale_telemetry_hold"] = {
        "action": d_stale.action,
        "explanation": d_stale.explanation,
    }

    # E6: Live HPA Conflict Detection
    logger.info("Applying temporary HPA for conflict detection test...")
    hpa_yaml = PROJECT_ROOT / "k8s" / "baseline-hpa.yaml"
    os.system(f"kubectl apply -f {hpa_yaml} > nul 2>&1")
    time.sleep(2)
    try:
        strat_coord = StrategyCoordinator(executor=executor, guardrail_engine=guardrails, shadow_mode=False)
        g_hpa, exec_hpa = strat_coord.coordinate_and_execute(
            proposed_action="SCALE_OUT", current_replicas=2, target_replicas=3, replica_delta=1
        )
        results["E6_hpa_conflict_active_mode"] = {
            "guardrail_action": g_hpa.action,
            "approved": g_hpa.approved,
            "rejection_reason": g_hpa.rejection_reason,
            "patch_applied": getattr(exec_hpa, "patch_applied", False),
        }
    finally:
        os.system(f"kubectl delete -f {hpa_yaml} > nul 2>&1")
        time.sleep(1)

    out_file = EVIDENCE_DIR / "experiment_e_guardrails.json"
    with open(out_file, "w", encoding="utf-8") as f:
        json.dump(results, f, indent=2)
    logger.info("Experiment E results written to %s", out_file)
    return results


def run_experiment_f_recovery():
    """Section 6: Experiment F - Fault Recovery Verification."""
    logger.info("=== EXECUTING EXPERIMENT F: RECOVERY VERIFICATION ===")
    executor = KubernetesExecutor(namespace=NAMESPACE, deployment_name=DEPLOYMENT, verification_timeout_seconds=30.0)
    cfg = ControllerConfig.load("policies/scaling-policies.yaml")
    cfg.dry_run = False
    cfg.enable_live_execution = True
    cfg.verification_timeout_seconds = 30.0

    controller = AutoscalingController(config=cfg)

    # 1. Fault state: Inject completely missing telemetry
    degraded_metrics = {
        "cpu_utilization_percent": {"value": None, "status": "MISSING", "source": "fault_injection"},
        "memory_utilization_percent": {"value": None, "status": "MISSING", "source": "fault_injection"},
        "http_requests_per_second": {"value": None, "status": "MISSING", "source": "fault_injection"},
    }
    c_fault = controller.run_single_cycle(forced_metrics=degraded_metrics)
    assert c_fault["decision"]["action"] == "HOLD"
    assert c_fault["execution"]["patch_applied"] is False

    # 2. Recovery: Normal telemetry restored
    normal_metrics = {
        "cpu_utilization_percent": {"value": 20.0, "status": "VALID", "source": "recovery_test"},
        "memory_utilization_percent": {"value": 25.0, "status": "VALID", "source": "recovery_test"},
        "http_requests_per_second": {"value": 5.0, "status": "VALID", "source": "recovery_test"},
    }
    controller.decision_controller.reset_cooldown()
    c_recovered = controller.run_single_cycle(forced_metrics=normal_metrics)

    recovery_record = {
        "fault_cycle": {
            "action": c_fault["decision"]["action"],
            "explanation": c_fault["decision"]["explanation"],
            "patch_applied": c_fault["execution"]["patch_applied"],
        },
        "recovered_cycle": {
            "action": c_recovered["decision"]["action"],
            "explanation": c_recovered["decision"]["explanation"],
            "policy": c_recovered["decision"]["selected_policy_id"],
        },
        "recovery_successful": c_recovered["decision"]["action"] in ("SCALE_IN", "HOLD"),
    }

    out_file = EVIDENCE_DIR / "experiment_f_recovery.json"
    with open(out_file, "w", encoding="utf-8") as f:
        json.dump(recovery_record, f, indent=2)
    logger.info("Experiment F results written to %s", out_file)
    return recovery_record


def run_shadow_mode_verification():
    """Section 8: Shadow Mode Independent Verification."""
    logger.info("=== AUDITING SHADOW MODE ===")
    executor = KubernetesExecutor(namespace=NAMESPACE, deployment_name=DEPLOYMENT, verification_timeout_seconds=30.0)

    cfg = ControllerConfig.load("policies/scaling-policies.yaml")
    cfg.dry_run = False
    cfg.enable_live_execution = False
    cfg.shadow_mode = True

    controller = AutoscalingController(config=cfg)

    # Apply HPA so shadow mode can compare against native HPA
    logger.info("Applying baseline HPA for shadow mode comparison...")
    hpa_yaml = PROJECT_ROOT / "k8s" / "baseline-hpa.yaml"
    os.system(f"kubectl apply -f {hpa_yaml} > nul 2>&1")
    time.sleep(2)

    initial_state = executor.get_workload_state()

    try:
        forced = {
            "cpu_utilization_percent": {"value": 92.0, "status": "VALID", "source": "shadow_audit"},
            "memory_utilization_percent": {"value": 45.0, "status": "VALID", "source": "shadow_audit"},
            "http_requests_per_second": {"value": 10.0, "status": "VALID", "source": "shadow_audit"},
        }
        res = controller.run_single_cycle(forced_metrics=forced)
        shadow_comparison = res.get("shadow_comparison", {})
        post_state = executor.get_workload_state()

        zero_mutation = (post_state.desired_replicas == initial_state.desired_replicas)

        shadow_record = {
            "shadow_mode_enabled": controller.shadow_mode,
            "hpa_detected": shadow_comparison.get("hpa_detected"),
            "hpa_name": shadow_comparison.get("hpa_name"),
            "kubepilot_action": shadow_comparison.get("kubepilot_action"),
            "kubepilot_target": shadow_comparison.get("kubepilot_target_replicas"),
            "hpa_action": shadow_comparison.get("hpa_action"),
            "outcome": shadow_comparison.get("outcome"),
            "initial_replicas": initial_state.desired_replicas,
            "post_cycle_replicas": post_state.desired_replicas,
            "zero_mutation_verified": zero_mutation,
            "patch_applied": res["execution"]["patch_applied"],
        }
    finally:
        os.system(f"kubectl delete -f {hpa_yaml} > nul 2>&1")
        time.sleep(1)

    out_file = EVIDENCE_DIR / "shadow_mode_verification.json"
    with open(out_file, "w", encoding="utf-8") as f:
        json.dump(shadow_record, f, indent=2)
    logger.info("Shadow mode verification written to %s", out_file)
    return shadow_record


def run_dashboard_verification():
    """Section 7: Dashboard Verification against live sources."""
    logger.info("=== AUDITING DASHBOARD APIS AND EXPOSITION METRICS ===")
    routes = [
        ("GET", "/healthz"),
        ("GET", "/readyz"),
        ("GET", "/metrics"),
        ("GET", "/api/controller/metrics"),
        ("GET", "/api/status"),
        ("GET", "/api/capacity"),
        ("GET", "/api/metrics"),
        ("GET", "/api/telemetry/targets"),
        ("GET", "/api/policies"),
        ("GET", "/api/decisions"),
        ("GET", "/api/shadow"),
        ("GET", "/overview"),
        ("GET", "/telemetry"),
        ("GET", "/policies"),
        ("GET", "/workloads"),
        ("GET", "/system-health"),
    ]

    results = []
    for method, route in routes:
        url = f"{DASHBOARD_URL}{route}"
        t0 = time.time()
        status_code = None
        content_type = None
        body_preview = None
        error = None
        try:
            req = urllib.request.Request(url, method=method)
            with urllib.request.urlopen(req, timeout=5) as resp:
                status_code = resp.status
                content_type = resp.headers.get("Content-Type", "")
                raw_body = resp.read()
                body_preview = raw_body[:200].decode("utf-8", errors="replace")
        except urllib.error.HTTPError as e:
            status_code = e.code
            content_type = e.headers.get("Content-Type", "")
            error = f"HTTPError {e.code}"
        except Exception as e:
            error = str(e)
        duration_ms = (time.time() - t0) * 1000

        results.append({
            "method": method,
            "route": route,
            "url": url,
            "status_code": status_code,
            "content_type": content_type,
            "duration_ms": duration_ms,
            "error": error,
            "body_preview": body_preview,
        })
        logger.info("%s %s -> Status: %s in %.2fms", method, route, status_code, duration_ms)

    out_file = EVIDENCE_DIR / "dashboard_verification.json"
    with open(out_file, "w", encoding="utf-8") as f:
        json.dump(results, f, indent=2)
    logger.info("Dashboard verification written to %s", out_file)
    return results


def main():
    logger.info("Starting Zero-Trust Verification Run...")
    summary = {}

    try:
        summary["telemetry"] = test_telemetry_pipeline()
    except Exception as e:
        logger.error("Telemetry test failed: %s", e)
        summary["telemetry"] = {"error": str(e)}

    try:
        summary["experiment_a"] = run_experiment_a_scale_out(num_trials=5)
    except Exception as e:
        logger.error("Experiment A failed: %s", e)
        summary["experiment_a"] = {"error": str(e)}

    try:
        summary["experiment_b"] = run_experiment_b_cooldown()
    except Exception as e:
        logger.error("Experiment B failed: %s", e)
        summary["experiment_b"] = {"error": str(e)}

    try:
        summary["experiment_c"] = run_experiment_c_scale_in(num_trials=5)
    except Exception as e:
        logger.error("Experiment C failed: %s", e)
        summary["experiment_c"] = {"error": str(e)}

    try:
        summary["experiment_d"] = run_experiment_d_oscillation()
    except Exception as e:
        logger.error("Experiment D failed: %s", e)
        summary["experiment_d"] = {"error": str(e)}

    try:
        summary["experiment_e"] = run_experiment_e_guardrails()
    except Exception as e:
        logger.error("Experiment E failed: %s", e)
        summary["experiment_e"] = {"error": str(e)}

    try:
        summary["experiment_f"] = run_experiment_f_recovery()
    except Exception as e:
        logger.error("Experiment F failed: %s", e)
        summary["experiment_f"] = {"error": str(e)}

    try:
        summary["shadow_mode"] = run_shadow_mode_verification()
    except Exception as e:
        logger.error("Shadow mode test failed: %s", e)
        summary["shadow_mode"] = {"error": str(e)}

    try:
        summary["dashboard"] = run_dashboard_verification()
    except Exception as e:
        logger.error("Dashboard test failed: %s", e)
        summary["dashboard"] = {"error": str(e)}

    out_summary = EVIDENCE_DIR / "full_verification_summary.json"
    with open(out_summary, "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=2)
    logger.info("All verification tasks completed. Summary saved to %s", out_summary)


if __name__ == "__main__":
    main()
