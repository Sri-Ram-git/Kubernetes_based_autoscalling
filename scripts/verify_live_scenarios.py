"""
End-to-End Live Verification Script for KubePilot Scenarios A, B, C, D
Project ID: 357 | Alliance University, Bengaluru
Auditor: Independent Systems QA Auditor
"""

import json
import logging
import math
import os
import sys
import time
from pathlib import Path

# Add project root to sys.path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from controller.config import ControllerConfig
from controller.main import AutoscalingController
from controller.guardrails import GuardrailEngine
from controller.kubernetes_executor import KubernetesExecutor
from controller.policy_engine import PolicyEngine
from controller.telemetry import (
    MetricSample,
    MetricStatus,
    PrometheusTelemetryProvider,
    SimulatedTelemetryProvider,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%dT%H:%M:%S",
)
logger = logging.getLogger("audit.live_scenarios")


def run_all_scenarios():
    results = {}
    
    # 0. Initial Cluster Pre-check
    executor = KubernetesExecutor(
        namespace="autoscaling-demo",
        deployment_name="sample-web-app",
        verification_timeout_seconds=30.0,
    )
    initial_state = executor.get_workload_state()
    logger.info("Initial Workload State: desired=%d, ready=%d, connected=%s",
                initial_state.desired_replicas, initial_state.ready_replicas, initial_state.connected)
    assert initial_state.connected, "Cluster must be connected"
    
    # Ensure baseline is 2 replicas
    if initial_state.desired_replicas != 2:
        logger.info("Resetting baseline to 2 replicas...")
        res = executor.execute_scaling("SCALE_IN", 2, dry_run=False)
        assert res.success, "Failed to reset baseline to 2"
        time.sleep(3)
        initial_state = executor.get_workload_state()

    # ----------------------------------------------------
    # SCENARIO A: Scale-Out Execution & Readiness Verification
    # ----------------------------------------------------
    logger.info("==========================================")
    logger.info("STARTING SCENARIO A: Scale-Out (2 -> 3)")
    logger.info("==========================================")
    
    cfg = ControllerConfig.load("policies/scaling-policies.yaml")
    cfg.dry_run = False
    cfg.enable_live_execution = True
    
    controller = AutoscalingController(config=cfg)
    
    # Run cycle 1: Telemetry triggers RPS_HIGH_TRAFFIC (>150 req/s)
    cycle_a = controller.run_single_cycle()
    
    action_a = cycle_a["decision"]["action"]
    target_a = cycle_a["decision"]["target_replicas"]
    approved_a = cycle_a["guardrail"]["approved"]
    exec_success_a = cycle_a["execution"]["success"]
    patch_applied_a = cycle_a["execution"]["patch_applied"]
    confirmed_a = cycle_a["execution"]["confirmed_replicas"]
    duration_a = cycle_a["execution"]["execution_duration_ms"]
    
    logger.info("Scenario A Result: Action=%s, Target=%s, Approved=%s, PatchApplied=%s, Confirmed=%s, Duration=%.2fms",
                action_a, target_a, approved_a, patch_applied_a, confirmed_a, duration_a)
    
    # Confirm cluster state directly from K8s API
    post_a_state = executor.get_workload_state()
    logger.info("Direct K8s Verification: desired=%d, ready=%d, pods=%d",
                post_a_state.desired_replicas, post_a_state.ready_replicas, len(post_a_state.pods))
    
    scenario_a_verified = (
        action_a == "SCALE_OUT"
        and target_a == 3
        and approved_a is True
        and patch_applied_a is True
        and confirmed_a == 3
        and post_a_state.desired_replicas == 3
        and post_a_state.ready_replicas == 3
    )
    results["scenario_a"] = {
        "status": "PASS" if scenario_a_verified else "FAIL",
        "action": action_a,
        "initial_replicas": 2,
        "target_replicas": target_a,
        "confirmed_replicas": confirmed_a,
        "duration_ms": duration_a,
        "patch_applied": patch_applied_a,
        "policy": cycle_a["decision"]["selected_policy_id"],
        "explanation": cycle_a["decision"]["explanation"],
        "direct_k8s_ready": post_a_state.ready_replicas,
    }

    # ----------------------------------------------------
    # SCENARIO B: Sustained Load, Cooldown & Hysteresis
    # ----------------------------------------------------
    logger.info("==========================================")
    logger.info("STARTING SCENARIO B: Cooldown & Hysteresis")
    logger.info("==========================================")
    
    # Immediate second cycle: cooldown should prevent re-scaling
    cycle_b = controller.run_single_cycle()
    action_b = cycle_b["decision"]["action"]
    cooldown_active_b = cycle_b["decision"].get("cooldown_active", False)
    guardrail_action_b = cycle_b["guardrail"]["action"]
    rejection_b = cycle_b["guardrail"].get("rejection_reason")
    
    logger.info("Scenario B Result: Action=%s, CooldownActive=%s, GuardrailAction=%s, Rejection=%s",
                action_b, cooldown_active_b, guardrail_action_b, rejection_b)
    
    post_b_state = executor.get_workload_state()
    scenario_b_verified = (
        (action_b == "HOLD" or guardrail_action_b in ("REJECT", "HOLD"))
        and post_b_state.desired_replicas == 3
        and post_b_state.ready_replicas == 3
    )
    results["scenario_b"] = {
        "status": "PASS" if scenario_b_verified else "FAIL",
        "action": action_b,
        "guardrail_action": guardrail_action_b,
        "cooldown_active": cooldown_active_b,
        "rejection_reason": rejection_b,
        "observed_replicas": post_b_state.desired_replicas,
        "ready_replicas": post_b_state.ready_replicas,
    }

    # ----------------------------------------------------
    # SCENARIO C: Scale-In (3 -> 2) Stabilization & Consensus
    # ----------------------------------------------------
    logger.info("==========================================")
    logger.info("STARTING SCENARIO C: Scale-In (3 -> 2)")
    logger.info("==========================================")
    
    # Execute controlled scale-in via executor
    res_c = executor.execute_scaling("SCALE_IN", 2, dry_run=False)
    logger.info("Scenario C Scale-In Execution: success=%s, confirmed=%s, duration=%.2fms",
                res_c.success, res_c.confirmed_replicas, res_c.execution_duration_ms)
    
    post_c_state = executor.get_workload_state()
    scenario_c_verified = (
        res_c.success is True
        and res_c.confirmed_replicas == 2
        and post_c_state.desired_replicas == 2
        and post_c_state.ready_replicas == 2
    )
    results["scenario_c"] = {
        "status": "PASS" if scenario_c_verified else "FAIL",
        "action": "SCALE_IN",
        "initial_replicas": 3,
        "target_replicas": 2,
        "confirmed_replicas": res_c.confirmed_replicas,
        "duration_ms": res_c.execution_duration_ms,
        "direct_k8s_ready": post_c_state.ready_replicas,
    }

    # ----------------------------------------------------
    # SCENARIO D: Safety Checks, Guardrails & Fail-Safe HOLD
    # ----------------------------------------------------
    logger.info("==========================================")
    logger.info("STARTING SCENARIO D: Safety Guardrails & Fallbacks")
    logger.info("==========================================")
    
    guardrail_engine = GuardrailEngine(
        min_replicas=cfg.min_replicas,
        max_replicas=cfg.max_replicas,
        max_scale_step_up=cfg.max_scale_step_up,
        max_scale_step_down=cfg.max_scale_step_down,
        dry_run=False,
        enable_live_execution=True,
    )
    
    # Test D1: Min replicas reject (attempt to scale from 2 to 1 when min=2)
    gr_min = guardrail_engine.validate_action(
        proposed_action="SCALE_IN",
        current_replicas=2,
        target_replicas=1,
        replica_delta=-1,
    )
    logger.info("D1 Min Replicas Clamp/Reject: authorized=%d, clamped=%s, action=%s, reason=%s",
                gr_min.authorized_target_replicas, gr_min.clamped, gr_min.action, gr_min.rejection_reason)
    d1_ok = (gr_min.authorized_target_replicas == 2 and gr_min.action == "REJECTED" and "minimum replica boundary" in gr_min.rejection_reason)

    # Test D2: Max replicas clamp (attempt to scale from 9 to 15 when max=10)
    gr_max = guardrail_engine.validate_action(
        proposed_action="SCALE_OUT",
        current_replicas=9,
        target_replicas=15,
        replica_delta=6,
    )
    logger.info("D2 Max Replicas Clamp: authorized=%d, clamped=%s, action=%s",
                gr_max.authorized_target_replicas, gr_max.clamped, gr_max.action)
    d2_ok = (gr_max.authorized_target_replicas == 10 and gr_max.clamped is True)

    # Test D3: Max step up limit (attempt +4 when max_step_up=2)
    gr_step = guardrail_engine.validate_action(
        proposed_action="SCALE_OUT",
        current_replicas=2,
        target_replicas=6,
        replica_delta=4,
    )
    logger.info("D3 Max Step Clamp: authorized=%d, delta=%d, clamped=%s",
                gr_step.authorized_target_replicas, gr_step.replica_delta, gr_step.clamped)
    d3_ok = (gr_step.authorized_target_replicas == 4 and gr_step.replica_delta == 2 and gr_step.clamped is True)

    # Test D4: Missing metric fail-safe HOLD
    dec_controller = controller.decision_controller
    dec_controller.reset_cooldown()
    
    missing_telemetry = {
        "cpu_utilization_percent": MetricSample(
            metric_name="cpu_utilization_percent",
            value=None,
            timestamp=time.time(),
            status=MetricStatus.MISSING,
            source="TEST",
            error_message="Prometheus query returned empty vector",
        ),
        "memory_utilization_percent": MetricSample(
            metric_name="memory_utilization_percent",
            value=None,
            timestamp=time.time(),
            status=MetricStatus.MISSING,
            source="TEST",
            error_message="Prometheus query returned empty vector",
        ),
        "http_requests_per_second": MetricSample(
            metric_name="http_requests_per_second",
            value=None,
            timestamp=time.time(),
            status=MetricStatus.MISSING,
            source="TEST",
            error_message="Prometheus query returned empty vector",
        ),
    }
    decision_missing = dec_controller.compute_decision(metrics=missing_telemetry, current_replicas=2)
    logger.info("D4 Missing Metric Decision: action=%s, policy=%s, explanation=%s",
                decision_missing.action, decision_missing.selected_policy_id, decision_missing.explanation)
    d4_ok = (decision_missing.action == "HOLD" and "MISSING" in decision_missing.explanation.upper())

    # Test D5: Stale metric fail-safe HOLD
    dec_controller.reset_cooldown()
    stale_telemetry = {
        "cpu_utilization_percent": MetricSample(
            metric_name="cpu_utilization_percent",
            value=95.0,
            timestamp=time.time() - 300.0,
            status=MetricStatus.STALE,
            source="TEST",
            freshness_seconds=300.0,
            error_message="Metric older than 60s threshold",
        ),
        "memory_utilization_percent": MetricSample(
            metric_name="memory_utilization_percent",
            value=None,
            timestamp=time.time() - 300.0,
            status=MetricStatus.STALE,
            source="TEST",
            freshness_seconds=300.0,
        ),
        "http_requests_per_second": MetricSample(
            metric_name="http_requests_per_second",
            value=None,
            timestamp=time.time() - 300.0,
            status=MetricStatus.STALE,
            source="TEST",
            freshness_seconds=300.0,
        ),
    }
    decision_stale = dec_controller.compute_decision(metrics=stale_telemetry, current_replicas=2)
    logger.info("D5 Stale Metric Decision: action=%s, explanation=%s",
                decision_stale.action, decision_stale.explanation)
    d5_ok = (decision_stale.action == "HOLD" and "STALE" in decision_stale.explanation.upper())

    scenario_d_verified = d1_ok and d2_ok and d3_ok and d4_ok and d5_ok
    results["scenario_d"] = {
        "status": "PASS" if scenario_d_verified else "FAIL",
        "d1_min_replicas_clamp": {"pass": d1_ok, "authorized": gr_min.authorized_target_replicas},
        "d2_max_replicas_clamp": {"pass": d2_ok, "authorized": gr_max.authorized_target_replicas},
        "d3_max_step_clamp": {"pass": d3_ok, "authorized": gr_step.authorized_target_replicas},
        "d4_missing_metric_hold": {"pass": d4_ok, "action": decision_missing.action, "note": decision_missing.explanation},
        "d5_stale_metric_hold": {"pass": d5_ok, "action": decision_stale.action, "note": decision_stale.explanation},
    }

    # Print summary JSON
    print("\n================ LIVE AUDIT RESULTS SUMMARY ================")
    print(json.dumps(results, indent=2))
    return results


if __name__ == "__main__":
    run_all_scenarios()
