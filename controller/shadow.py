"""
KubePilot Shadow Mode Evaluator (Project 357).
Alliance University, Bengaluru.

Enables passive, non-intrusive evaluation of KubePilot scaling policies
in parallel with an active native Kubernetes HorizontalPodAutoscaler (HPA).

Core Guarantees:
1. Zero cluster mutations: KubePilot policies are evaluated without modifying workload replicas.
2. Full isolation: Simulated decision state and cooldowns are kept strictly separate from live state.
3. Transparent comparison: Evaluates KubePilot proposals against observed native HPA behavior.
4. Explainable audit: Records proposed actions, decision reasons, guardrail effects, and comparison outcomes.
5. Explicit limitations: Shadow mode does not control cluster capacity or prevent SLA violations.
"""

from collections import deque
from datetime import datetime, timezone
import logging
import time
from typing import Any, Dict, List, Optional, Tuple

from controller.decision_controller import Decision, DecisionController
from controller.guardrails import GuardrailEngine, GuardrailResult
from controller.kubernetes_executor import ExecutionResult, WorkloadState
from controller.policy_engine import PolicyEngine
from controller.strategy_coordinator import StrategyCoordinator

logger = logging.getLogger("autoscaler.shadow")


SHADOW_LIMITATIONS = (
    "Shadow mode operates strictly as a passive, non-actuating observer. "
    "Simulated scaling proposals do NOT mutate Kubernetes Deployment replicas, "
    "do NOT influence cluster capacity, and do NOT protect application availability. "
    "The active Native Kubernetes HPA maintains exclusive, authoritative scaling control."
)


class ShadowEvaluator:
    """
    Evaluates KubePilot policies in shadow mode against live telemetry and compares
    proposed decisions with observed Native HPA behavior without modifying the cluster.
    """

    def __init__(
        self,
        policy_engine: PolicyEngine,
        guardrail_engine: GuardrailEngine,
        strategy_coordinator: StrategyCoordinator,
        default_cooldown_seconds: float = 60.0,
        hysteresis_band_percent: float = 5.0,
        min_direction_flip_delay_seconds: float = 30.0,
        require_scale_in_consensus: bool = True,
        scale_up_cooldown_seconds: Optional[float] = None,
        scale_down_cooldown_seconds: Optional[float] = None,
        max_history_records: int = 100,
    ):
        self.policy_engine = policy_engine
        self.guardrail_engine = guardrail_engine
        self.strategy_coordinator = strategy_coordinator

        # CRITICAL: Separate shadow decision controller ensures simulated cooldown
        # and hysteresis state NEVER contaminate live controller execution state.
        self.shadow_decision_controller = DecisionController(
            policy_engine=self.policy_engine,
            default_cooldown_seconds=default_cooldown_seconds,
            hysteresis_band_percent=hysteresis_band_percent,
            min_direction_flip_delay_seconds=min_direction_flip_delay_seconds,
            require_scale_in_consensus=require_scale_in_consensus,
            scale_up_cooldown_seconds=scale_up_cooldown_seconds,
            scale_down_cooldown_seconds=scale_down_cooldown_seconds,
        )

        # In-memory evaluation history ring-buffer
        self.history: deque = deque(maxlen=max_history_records)
        self.total_cycles: int = 0
        self.agreement_count: int = 0
        self.divergence_count: int = 0
        self.latest_comparison: Optional[Dict[str, Any]] = None

    def evaluate_cycle(
        self,
        metrics: Dict[str, Any],
        workload_state: WorkloadState,
        hpa_state: Optional[Dict[str, Any]] = None,
        now: Optional[float] = None,
    ) -> Dict[str, Any]:
        """
        Executes one shadow evaluation cycle:
        1. Computes what KubePilot would propose using isolated shadow decision controller.
        2. Validates proposal against operational guardrails (dry-run).
        3. Arms isolated shadow cooldown if proposal was approved.
        4. Compares proposal against observed HPA state and workload behavior.
        5. Records structured shadow decision record.
        """
        current_time = now if now is not None else time.time()
        self.total_cycles += 1

        current_replicas = workload_state.desired_replicas

        # 1. Compute shadow decision via isolated decision controller
        decision = self.shadow_decision_controller.compute_decision(
            metrics=metrics,
            current_replicas=current_replicas,
            now=current_time,
            workload=workload_state,
        )

        # 2. Validate proposed action against operational guardrails
        guardrail_res = self.guardrail_engine.validate_action(
            proposed_action=decision.action,
            current_replicas=current_replicas,
            target_replicas=decision.target_replicas,
            replica_delta=decision.proposed_replica_delta,
        )
        # In shadow mode, execution is always dry-run
        guardrail_res.is_dry_run = True

        # 3. Simulate execution result (zero cluster mutation)
        exec_res = ExecutionResult(
            success=True if guardrail_res.approved else False,
            dry_run=True,
            initial_replicas=current_replicas,
            target_replicas=guardrail_res.authorized_target_replicas,
            confirmed_replicas=current_replicas,
            action_type=guardrail_res.action,
            message=(
                f"[SHADOW] Proposed {decision.action} to {guardrail_res.authorized_target_replicas} "
                f"replicas (Δ: {guardrail_res.replica_delta:+d}). Cluster unmodified."
            ),
            error=guardrail_res.rejection_reason,
            patch_applied=False,
        )

        # 4. If guardrail approved the action, arm the ISOLATED shadow cooldown
        if guardrail_res.action == "EXECUTE" and decision.action in ("SCALE_OUT", "SCALE_IN"):
            cooldown_sec = (
                self.shadow_decision_controller.scale_up_cooldown_seconds
                if decision.action == "SCALE_OUT"
                else self.shadow_decision_controller.scale_down_cooldown_seconds
            ) or self.shadow_decision_controller.default_cooldown_seconds

            self.shadow_decision_controller.record_action_executed(
                action=decision.action,
                policy_id=decision.selected_policy_id,
                cooldown_seconds=cooldown_sec,
                now=current_time,
            )

        # 5. Compare KubePilot proposal vs. observed Native HPA behavior
        comparison = self._compare_with_hpa(
            decision=decision,
            guardrail=guardrail_res,
            workload=workload_state,
            hpa=hpa_state,
        )

        if comparison["outcome"] == "AGREE":
            self.agreement_count += 1
        else:
            self.divergence_count += 1

        # 6. Formulate structured record
        shadow_record = {
            "cycle_id": self.total_cycles,
            "timestamp": datetime.fromtimestamp(current_time, tz=timezone.utc).isoformat(),
            "mode": "SHADOW",
            "executed": False,
            "workload": {
                "namespace": workload_state.namespace,
                "name": workload_state.name,
                "desired_replicas": workload_state.desired_replicas,
                "ready_replicas": workload_state.ready_replicas,
                "connected": workload_state.connected,
            },
            "hpa_observation": hpa_state or {"detected": False},
            "kubepilot_decision": {
                "action": decision.action,
                "proposed_target_replicas": decision.target_replicas,
                "authorized_target_replicas": guardrail_res.authorized_target_replicas,
                "replica_delta": guardrail_res.replica_delta,
                "selected_policy_id": decision.selected_policy_id,
                "selected_policy_name": decision.selected_policy_name,
                "explanation": decision.explanation,
                "cooldown_active": decision.cooldown_active,
                "cooldown_remaining_seconds": decision.cooldown_remaining_seconds,
            },
            "guardrail_evaluation": {
                "approved": guardrail_res.approved,
                "action": guardrail_res.action,
                "clamped": guardrail_res.clamped,
                "rejection_reason": guardrail_res.rejection_reason,
                "note": guardrail_res.authorization_note,
            },
            "comparison": comparison,
            "limitations": SHADOW_LIMITATIONS,
        }

        self.history.append(shadow_record)
        self.latest_comparison = shadow_record

        # Attach metadata to decision object for logger compatibility
        decision.shadow_mode = True
        decision.hpa_desired = hpa_state.get("desired_replicas") if hpa_state else None
        decision.shadow_comparison = comparison

        logger.info(
            "Shadow Cycle #%d | KubePilot: %s -> %d | HPA Desired: %s | Outcome: %s (%s)",
            self.total_cycles,
            decision.action,
            guardrail_res.authorized_target_replicas,
            hpa_state.get("desired_replicas") if hpa_state else "None",
            comparison["outcome"],
            comparison["summary"],
        )

        return {
            "decision": decision,
            "guardrail": guardrail_res,
            "execution": exec_res,
            "record": shadow_record,
            "comparison": comparison,
        }

    def _compare_with_hpa(
        self,
        decision: Decision,
        guardrail: GuardrailResult,
        workload: WorkloadState,
        hpa: Optional[Dict[str, Any]],
    ) -> Dict[str, Any]:
        """Compares KubePilot proposed decision against observed HPA state."""
        kp_target = guardrail.authorized_target_replicas
        kp_action = decision.action
        current_rep = workload.desired_replicas

        if not hpa or not hpa.get("name"):
            return {
                "outcome": "INDEPENDENT",
                "hpa_detected": False,
                "summary": "No native HPA detected on workload; KubePilot evaluated independently.",
                "divergence_reason": "No HPA present",
            }

        hpa_desired = hpa.get("desired_replicas")
        if hpa_desired is None:
            return {
                "outcome": "INDEPENDENT",
                "hpa_detected": True,
                "summary": f"Native HPA '{hpa.get('name')}' detected, but desired replicas not yet exposed.",
                "divergence_reason": "HPA status unpopulated",
            }

        # Infer HPA direction relative to current workload replicas
        if hpa_desired > current_rep:
            hpa_action = "SCALE_OUT"
        elif hpa_desired < current_rep:
            hpa_action = "SCALE_IN"
        else:
            hpa_action = "HOLD"

        # Categorize comparison
        if kp_target == hpa_desired and kp_action == hpa_action:
            outcome = "AGREE"
            summary = (
                f"Both KubePilot and HPA agree: action {kp_action} "
                f"targeting {kp_target} replicas."
            )
            divergence_reason = None
        elif kp_action == hpa_action and kp_action != "HOLD":
            outcome = "DIVERGE_MAGNITUDE"
            summary = (
                f"Both agree on direction ({kp_action}), but differ on magnitude: "
                f"KubePilot proposes {kp_target} vs HPA targets {hpa_desired}."
            )
            divergence_reason = "Different scaling step size or threshold formulation"
        elif kp_action == "SCALE_OUT" and hpa_action == "HOLD":
            outcome = "KUBEPILOT_LEAD"
            summary = (
                f"KubePilot proposes SCALE_OUT to {kp_target} while HPA remains at HOLD ({hpa_desired}). "
                f"KubePilot triggered policy '{decision.selected_policy_id}' earlier."
            )
            divergence_reason = "Telemetry source / threshold difference; KubePilot responded proactively"
        elif kp_action == "HOLD" and hpa_action == "SCALE_OUT":
            outcome = "HPA_LEAD"
            summary = (
                f"HPA scaled out to {hpa_desired} while KubePilot holds at {current_rep}. "
                f"KubePilot hold reason: {decision.explanation}."
            )
            divergence_reason = "HPA proportional ratio exceeded threshold before KubePilot policy"
        else:
            outcome = "DIVERGE_DIRECTION"
            summary = (
                f"Divergence in direction: KubePilot proposes {kp_action} (target: {kp_target}) "
                f"while HPA observed as {hpa_action} (target: {hpa_desired})."
            )
            divergence_reason = f"Directional conflict: KubePilot={kp_action} vs HPA={hpa_action}"

        return {
            "outcome": outcome,
            "hpa_detected": True,
            "hpa_name": hpa.get("name"),
            "hpa_desired": hpa_desired,
            "hpa_action": hpa_action,
            "kubepilot_action": kp_action,
            "kubepilot_target": kp_target,
            "summary": summary,
            "divergence_reason": divergence_reason,
        }

    def get_summary(self) -> Dict[str, Any]:
        """Returns aggregate shadow mode comparison summary statistics."""
        rate = (self.agreement_count / max(1, self.total_cycles)) * 100.0 if self.total_cycles > 0 else 0.0
        return {
            "total_cycles": self.total_cycles,
            "agreement_count": self.agreement_count,
            "divergence_count": self.divergence_count,
            "agreement_rate_pct": round(rate, 2),
            "latest_comparison": self.latest_comparison,
            "limitations": SHADOW_LIMITATIONS,
        }

    def get_history(self, limit: int = 20) -> List[Dict[str, Any]]:
        """Returns the most recent shadow comparison records."""
        items = list(self.history)
        return items[-limit:] if limit > 0 else items

    def reset(self) -> None:
        """Resets shadow evaluator statistics, history, and shadow cooldowns."""
        self.history.clear()
        self.total_cycles = 0
        self.agreement_count = 0
        self.divergence_count = 0
        self.latest_comparison = None
        self.shadow_decision_controller.reset_cooldown()
