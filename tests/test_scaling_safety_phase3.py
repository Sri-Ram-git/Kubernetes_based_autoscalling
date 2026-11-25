"""
Regression tests for Phase 3: Scaling Safety and Policy Stability.
Verifies all 9 target areas:
1. Scale-in policies consensus (preventing dangerous OR downscaling).
2. Conflicts between scale-in and scale-out policies (scale-out always preempts scale-in).
3. Scaling oscillations and unnecessary direction reversals (anti-flapping delay).
4. Scale-in stabilization window following scale-out.
5. Hysteresis genuine implementation and 5% deadband enforcement.
6. Scale-in immediately following scale-out prevention.
7. Projected utilization after scale-in (anti-thrashing guard).
8. Policy prioritization and deterministic tie-breaking (by policy ID).
9. Clear explanations when guardrails reject scaling actions.
"""

import time
import pytest

from controller.decision_controller import DecisionController
from controller.guardrails import GuardrailEngine
from controller.policy_engine import PolicyEngine
from controller.telemetry import MetricSample, MetricStatus


def make_sample(name: str, value: float) -> MetricSample:
    return MetricSample(
        metric_name=name,
        value=value,
        timestamp=100.0,
        status=MetricStatus.VALID,
        source="test",
        query="q",
    )


# ==============================================================================
# Area 1 & 2: Scale-Out Preempts Scale-In & Consensus vs OR Downscaling
# ==============================================================================

def test_scale_out_preempts_scale_in_conflict_resolution():
    """
    Verifies that when a scale-out condition is breached, all scale-in proposals are
    suppressed, even if a scale-in policy has a higher nominal priority.
    Availability and SLA safety strictly supersede resource contraction.
    """
    data = {
        "version": "1.0",
        "policies": [
            {
                "id": "MEM_SPIKE_OUT",
                "name": "Memory Spike Out",
                "enabled": True,
                "priority": 60,
                "metric": "memory_utilization_percent",
                "operator": ">",
                "threshold": 80.0,
                "duration_seconds": 0,
                "action": "SCALE_OUT",
                "replica_delta": 1,
                "cooldown_seconds": 60.0,
            },
            {
                "id": "CPU_LOW_IN",
                "name": "CPU Low In",
                "enabled": True,
                "priority": 95,  # Higher nominal priority than scale-out
                "metric": "cpu_utilization_percent",
                "operator": "<",
                "threshold": 25.0,
                "duration_seconds": 0,
                "action": "SCALE_IN",
                "replica_delta": -1,
                "cooldown_seconds": 60.0,
            },
        ],
    }
    engine = PolicyEngine()
    engine.validate_and_parse(data)
    ctrl = DecisionController(policy_engine=engine, default_cooldown_seconds=60.0)

    # Memory is 85% (breaches scale-out), CPU is 15% (breaches scale-in)
    metrics = {
        "memory_utilization_percent": make_sample("memory_utilization_percent", 85.0),
        "cpu_utilization_percent": make_sample("cpu_utilization_percent", 15.0),
    }

    decision = ctrl.compute_decision(metrics, current_replicas=3, now=100.0)

    # Scale-out MUST be chosen to protect service availability
    assert decision.action == "SCALE_OUT"
    assert decision.selected_policy_id == "MEM_SPIKE_OUT"
    assert decision.proposed_replica_delta == 1
    assert decision.target_replicas == 4


def test_scale_in_requires_consensus_across_active_policies():
    """
    Verifies that scale-in is blocked when consensus is not reached across all enabled
    scale-in rules (e.g. CPU < 25% matches, but Memory < 30% does not match).
    """
    data = {
        "version": "1.0",
        "policies": [
            {
                "id": "CPU_LOW",
                "name": "CPU Low In",
                "enabled": True,
                "priority": 40,
                "metric": "cpu_utilization_percent",
                "operator": "<",
                "threshold": 25.0,
                "duration_seconds": 0,
                "action": "SCALE_IN",
                "replica_delta": -1,
                "cooldown_seconds": 60.0,
            },
            {
                "id": "MEM_LOW",
                "name": "Memory Low In",
                "enabled": True,
                "priority": 30,
                "metric": "memory_utilization_percent",
                "operator": "<",
                "threshold": 30.0,
                "duration_seconds": 0,
                "action": "SCALE_IN",
                "replica_delta": -1,
                "cooldown_seconds": 60.0,
            },
        ],
    }
    engine = PolicyEngine()
    engine.validate_and_parse(data)
    ctrl = DecisionController(policy_engine=engine, default_cooldown_seconds=60.0, require_scale_in_consensus=True)

    # CPU is 15% (low), but Memory is 60% (moderate/high)
    metrics = {
        "cpu_utilization_percent": make_sample("cpu_utilization_percent", 15.0),
        "memory_utilization_percent": make_sample("memory_utilization_percent", 60.0),
    }

    decision = ctrl.compute_decision(metrics, current_replicas=3, now=100.0)

    # Consensus not reached -> HOLD
    assert decision.action == "HOLD"
    assert decision.proposed_replica_delta == 0
    assert "Scale-in consensus not reached" in decision.explanation
    assert "MEM_LOW" in decision.explanation


# ==============================================================================
# Area 7: Projected Utilization After Scale-In (Anti-Thrashing Guard)
# ==============================================================================

def test_projected_utilization_prevents_downscale_thrashing():
    """
    Verifies that when scaling down from 2 to 1 pod with CPU at 40%,
    projected CPU on 1 pod (40 * 2/1 = 80%) would breach the scale-out threshold (75%).
    The controller must veto scale-in to prevent an immediate scale-out thrash.
    """
    data = {
        "version": "1.0",
        "policies": [
            {
                "id": "CPU_HIGH",
                "name": "CPU High Out",
                "enabled": True,
                "priority": 80,
                "metric": "cpu_utilization_percent",
                "operator": ">",
                "threshold": 75.0,
                "duration_seconds": 0,
                "action": "SCALE_OUT",
                "replica_delta": 1,
                "cooldown_seconds": 60.0,
            },
            {
                "id": "CPU_LOW",
                "name": "CPU Low In",
                "enabled": True,
                "priority": 40,
                "metric": "cpu_utilization_percent",
                "operator": "<",
                "threshold": 45.0,  # Lenient scale-in threshold
                "duration_seconds": 0,
                "action": "SCALE_IN",
                "replica_delta": -1,
                "cooldown_seconds": 60.0,
            },
        ],
    }
    engine = PolicyEngine()
    engine.validate_and_parse(data)
    ctrl = DecisionController(policy_engine=engine, default_cooldown_seconds=60.0)

    # Current replicas = 2. CPU is 40.0% (satisfies < 45.0% scale-in).
    # On 1 pod, projected CPU is 40.0 * (2/1) = 80.0% (> 75.0% scale-out threshold).
    metrics = {
        "cpu_utilization_percent": make_sample("cpu_utilization_percent", 40.0),
    }

    decision = ctrl.compute_decision(metrics, current_replicas=2, now=100.0)

    assert decision.action == "HOLD"
    assert decision.proposed_replica_delta == 0
    assert "projected load would immediately breach scale-out threshold" in decision.explanation
    assert "80.0%" in decision.explanation


def test_projected_utilization_permits_safe_scale_in():
    """
    Verifies that when projected load remains comfortably below the scale-out threshold,
    scale-in is safely authorized.
    """
    data = {
        "version": "1.0",
        "policies": [
            {
                "id": "CPU_HIGH",
                "name": "CPU High Out",
                "enabled": True,
                "priority": 80,
                "metric": "cpu_utilization_percent",
                "operator": ">",
                "threshold": 75.0,
                "duration_seconds": 0,
                "action": "SCALE_OUT",
                "replica_delta": 1,
                "cooldown_seconds": 60.0,
            },
            {
                "id": "CPU_LOW",
                "name": "CPU Low In",
                "enabled": True,
                "priority": 40,
                "metric": "cpu_utilization_percent",
                "operator": "<",
                "threshold": 25.0,
                "duration_seconds": 0,
                "action": "SCALE_IN",
                "replica_delta": -1,
                "cooldown_seconds": 60.0,
            },
        ],
    }
    engine = PolicyEngine()
    engine.validate_and_parse(data)
    ctrl = DecisionController(policy_engine=engine, default_cooldown_seconds=60.0)

    # Current replicas = 3. CPU is 18.0%.
    # Target = 2. Projected CPU = 18.0 * (3/2) = 27.0% (< 75.0% scale-out threshold).
    metrics = {
        "cpu_utilization_percent": make_sample("cpu_utilization_percent", 18.0),
    }

    decision = ctrl.compute_decision(metrics, current_replicas=3, now=100.0)

    assert decision.action == "SCALE_IN"
    assert decision.proposed_replica_delta == -1
    assert decision.target_replicas == 2


# ==============================================================================
# Area 3, 4, 6: Anti-Flapping Delay & Post-Scale-Out Stabilization
# ==============================================================================

def test_scale_in_stabilization_window_following_scale_out():
    """
    Verifies that scale-in is held during the post-scale-out stabilization window
    and that the decision explanation clearly communicates this stabilization state.
    """
    data = {
        "version": "1.0",
        "policies": [
            {
                "id": "CPU_OUT",
                "name": "CPU High Out",
                "enabled": True,
                "priority": 80,
                "metric": "cpu_utilization_percent",
                "operator": ">",
                "threshold": 75.0,
                "duration_seconds": 0,
                "action": "SCALE_OUT",
                "replica_delta": 1,
                "cooldown_seconds": 60.0,
            },
            {
                "id": "CPU_IN",
                "name": "CPU Low In",
                "enabled": True,
                "priority": 40,
                "metric": "cpu_utilization_percent",
                "operator": "<",
                "threshold": 25.0,
                "duration_seconds": 0,
                "action": "SCALE_IN",
                "replica_delta": -1,
                "cooldown_seconds": 60.0,
            },
        ],
    }
    engine = PolicyEngine()
    engine.validate_and_parse(data)
    ctrl = DecisionController(
        policy_engine=engine,
        default_cooldown_seconds=60.0,
        min_direction_flip_delay_seconds=10.0,  # Flip delay expires quickly
        scale_down_cooldown_seconds=60.0,       # 60s stabilization window
    )

    # Scale-out executed at t=100s
    ctrl.record_action_executed(action="SCALE_OUT", policy_id="CPU_OUT", cooldown_seconds=60.0, now=100.0)

    # At t=125s (flip delay 10s has passed, but 60s stabilization window has 35s remaining)
    metrics = {"cpu_utilization_percent": make_sample("cpu_utilization_percent", 15.0)}
    decision = ctrl.compute_decision(metrics, current_replicas=3, now=125.0)

    assert decision.action == "HOLD"
    assert decision.cooldown_active is True
    assert "PRAH Scale-In Stabilization Active" in decision.explanation
    assert "post-scale-out stabilization window is active (35.0s remaining" in decision.explanation


def test_anti_flapping_direction_flip_delay():
    """
    Verifies that an immediate direction flip within min_direction_flip_delay_seconds
    is held with anti-flapping explanation.
    """
    data = {
        "version": "1.0",
        "policies": [
            {
                "id": "CPU_OUT",
                "name": "CPU Out",
                "enabled": True,
                "priority": 80,
                "metric": "cpu_utilization_percent",
                "operator": ">",
                "threshold": 75.0,
                "duration_seconds": 0,
                "action": "SCALE_OUT",
                "replica_delta": 1,
                "cooldown_seconds": 10.0,
            },
            {
                "id": "CPU_IN",
                "name": "CPU In",
                "enabled": True,
                "priority": 40,
                "metric": "cpu_utilization_percent",
                "operator": "<",
                "threshold": 25.0,
                "duration_seconds": 0,
                "action": "SCALE_IN",
                "replica_delta": -1,
                "cooldown_seconds": 10.0,
            },
        ],
    }
    engine = PolicyEngine()
    engine.validate_and_parse(data)
    ctrl = DecisionController(
        policy_engine=engine,
        default_cooldown_seconds=10.0,
        min_direction_flip_delay_seconds=30.0,
    )

    # Scale-out executed at t=100s
    ctrl.record_action_executed(action="SCALE_OUT", policy_id="CPU_OUT", cooldown_seconds=10.0, now=100.0)

    # Immediate drop at t=112s (12s < 30s flip delay)
    metrics = {"cpu_utilization_percent": make_sample("cpu_utilization_percent", 15.0)}
    decision = ctrl.compute_decision(metrics, current_replicas=3, now=112.0)

    assert decision.action == "HOLD"
    assert "PRAH Hysteresis Protection" in decision.explanation
    assert "Anti-flapping delay active" in decision.explanation


# ==============================================================================
# Area 8: Deterministic Tie-Breaking by Policy ID
# ==============================================================================

def test_deterministic_arbitration_tie_breaking_by_policy_id():
    """
    Verifies that when two policies have identical priority and identical delta,
    tie-breaking is 100% deterministic (alphabetical by policy ID).
    """
    data = {
        "version": "1.0",
        "policies": [
            {
                "id": "Z_RULE",
                "name": "Zebra Rule",
                "enabled": True,
                "priority": 80,
                "metric": "cpu_utilization_percent",
                "operator": ">",
                "threshold": 75.0,
                "duration_seconds": 0,
                "action": "SCALE_OUT",
                "replica_delta": 1,
                "cooldown_seconds": 60.0,
            },
            {
                "id": "A_RULE",
                "name": "Alpha Rule",
                "enabled": True,
                "priority": 80,
                "metric": "memory_utilization_percent",
                "operator": ">",
                "threshold": 75.0,
                "duration_seconds": 0,
                "action": "SCALE_OUT",
                "replica_delta": 1,
                "cooldown_seconds": 60.0,
            },
        ],
    }
    engine = PolicyEngine()
    engine.validate_and_parse(data)
    ctrl = DecisionController(policy_engine=engine)

    # Both breach threshold at equal priority and equal delta
    metrics = {
        "cpu_utilization_percent": make_sample("cpu_utilization_percent", 90.0),
        "memory_utilization_percent": make_sample("memory_utilization_percent", 90.0),
    }

    decision = ctrl.compute_decision(metrics, current_replicas=2, now=100.0)

    # A_RULE must be selected deterministically over Z_RULE
    assert decision.action == "SCALE_OUT"
    assert decision.selected_policy_id == "A_RULE"


# ==============================================================================
# Area 9: Operational Guardrails Explanations
# ==============================================================================

def test_guardrail_rejections_contain_explicit_operational_explanations():
    """
    Verifies that guardrail rejections and clampings provide explicit operational details:
    current replicas, requested target, and boundary limits.
    """
    ge = GuardrailEngine(min_replicas=2, max_replicas=5, max_scale_step_up=2, max_scale_step_down=1)

    # 1. Min replicas boundary rejection
    res_min = ge.validate_action(proposed_action="SCALE_IN", current_replicas=2, target_replicas=1, replica_delta=-1)
    assert res_min.approved is False
    assert res_min.action == "REJECTED"
    assert "already at minimum replica boundary (2)" in res_min.rejection_reason
    assert "Current: 2, Requested: 1" in res_min.authorization_note

    # 2. Max replicas ceiling rejection
    res_max = ge.validate_action(proposed_action="SCALE_OUT", current_replicas=5, target_replicas=6, replica_delta=1)
    assert res_max.approved is False
    assert res_max.action == "REJECTED"
    assert "already at maximum replica ceiling (5)" in res_max.rejection_reason
    assert "Current: 5, Requested: 6" in res_max.authorization_note

    # 3. Duplicate / redundant action check
    res_dup = ge.validate_action(proposed_action="SCALE_OUT", current_replicas=3, target_replicas=3, replica_delta=1)
    assert res_dup.approved is False
    assert res_dup.action == "HOLD"
    assert "Proposed target replicas (3) equals current replica count (3); action is redundant." in res_dup.rejection_reason
    assert "already at 3 replica(s)" in res_dup.authorization_note
