"""
PRAH Decision Controller (Priority-based Rule Arbitration with Hysteresis).
Project ID: 357 | Alliance University, Bengaluru

Implements the deterministic rule-based scaling decision pipeline:
1. Validates telemetry status and executes safe fallback when telemetry is missing/stale.
2. Collects competing proposals from policy engine.
3. Priority-based arbitration with explicit tie-breaking.
4. Hysteresis band and direction-flapping suppression.
5. Cooldown period enforcement.
6. Structured decision output with full human-readable audit trail.
"""

import logging
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from controller.policy_engine import PolicyEngine, PolicyEvaluationResult
from controller.telemetry import MetricSample, MetricStatus

logger = logging.getLogger("autoscaler.prah_controller")


@dataclass
class Proposal:
    policy_id: str
    policy_name: str
    priority: int
    action: str  # "SCALE_OUT", "SCALE_IN", "HOLD"
    replica_delta: int
    reason: str
    metric_name: str
    observed_value: Optional[float]
    threshold: float
    cooldown_seconds: float

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class Decision:
    action: str  # "SCALE_OUT", "SCALE_IN", "HOLD"
    current_replicas: int
    proposed_replica_delta: int
    target_replicas: int
    selected_policy_id: Optional[str]
    selected_policy_name: Optional[str]
    priority: int
    explanation: str
    cooldown_active: bool
    cooldown_remaining_seconds: float
    competing_proposals: List[Dict[str, Any]]
    telemetry_summary: Dict[str, Any]
    timestamp: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    evaluated_policies: List[Dict[str, Any]] = field(default_factory=list)
    rejected_policies: List[Dict[str, Any]] = field(default_factory=list)
    telemetry_validity: str = "VALID"

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


class DecisionController:
    """
    PRAH (Priority-based Rule Arbitration with Hysteresis) Controller.
    Coordinates rule evaluation, arbitration, hysteresis, and cooldowns.
    """

    def __init__(
        self,
        policy_engine: PolicyEngine,
        default_cooldown_seconds: float = 60.0,
        hysteresis_band_percent: float = 5.0,
        min_direction_flip_delay_seconds: float = 30.0,
        require_scale_in_consensus: bool = True,
        scale_up_cooldown_seconds: Optional[float] = None,
        scale_down_cooldown_seconds: Optional[float] = None,
    ):
        self.policy_engine = policy_engine
        self.default_cooldown_seconds = default_cooldown_seconds
        self.hysteresis_band_percent = hysteresis_band_percent
        self.min_direction_flip_delay_seconds = min_direction_flip_delay_seconds
        self.require_scale_in_consensus = require_scale_in_consensus
        self.scale_up_cooldown_seconds = scale_up_cooldown_seconds
        self.scale_down_cooldown_seconds = scale_down_cooldown_seconds

        # State tracking for cooldown and hysteresis
        self.last_action_timestamp: Optional[float] = None
        self.last_action_direction: Optional[str] = None  # "SCALE_OUT", "SCALE_IN", None
        self.last_action_policy: Optional[str] = None
        self.active_cooldown_seconds: float = default_cooldown_seconds

        # Direction-specific cooldown tracking
        self.last_scale_out_timestamp: Optional[float] = None
        self.last_scale_out_policy: Optional[str] = None
        self.last_scale_out_cooldown: float = default_cooldown_seconds

        self.last_scale_in_timestamp: Optional[float] = None
        self.last_scale_in_policy: Optional[str] = None
        self.last_scale_in_cooldown: float = default_cooldown_seconds
        self.decision_logger: Optional[Any] = None

    def sync_with_logger(self, decision_logger: Any) -> None:
        """
        Synchronizes cooldown and hysteresis state with the decision audit log.
        Prevents conflicting cooldown or state divergence when multiple processes
        (e.g. standalone controller and web dashboard) share the workload.
        """
        if not decision_logger:
            return
        try:
            records = decision_logger.get_recent_decisions(limit=30)
            for rec in records:
                status = rec.get("status")
                action = rec.get("proposed_action") or rec.get("action")
                delta = rec.get("replica_delta")
                if delta is None:
                    req_rep = rec.get("requested_replicas")
                    prev_rep = rec.get("previous_replicas")
                    if req_rep is not None and prev_rep is not None:
                        delta = req_rep - prev_rep
                    else:
                        d = rec.get("decision") or {}
                        delta = d.get("proposed_replica_delta", 0)

                if status in ("EXECUTED", "VERIFIED") and action in ("SCALE_OUT", "SCALE_IN") and delta != 0:
                    ts_str = rec.get("timestamp")
                    if ts_str:
                        try:
                            dt = datetime.fromisoformat(ts_str.replace("Z", "+00:00"))
                            rec_time = dt.timestamp()
                            cooldown_sec = rec.get("cooldown_seconds") or self.default_cooldown_seconds
                            policy_id = rec.get("policy_id")

                            if self.last_action_timestamp is None or rec_time > self.last_action_timestamp:
                                self.last_action_timestamp = rec_time
                                self.last_action_direction = action
                                self.last_action_policy = policy_id
                                self.active_cooldown_seconds = cooldown_sec

                            if action == "SCALE_OUT":
                                if self.last_scale_out_timestamp is None or rec_time > self.last_scale_out_timestamp:
                                    self.last_scale_out_timestamp = rec_time
                                    self.last_scale_out_policy = policy_id
                                    self.last_scale_out_cooldown = cooldown_sec
                            elif action == "SCALE_IN":
                                if self.last_scale_in_timestamp is None or rec_time > self.last_scale_in_timestamp:
                                    self.last_scale_in_timestamp = rec_time
                                    self.last_scale_in_policy = policy_id
                                    self.last_scale_in_cooldown = cooldown_sec
                            break
                        except Exception:
                            continue
        except Exception as e:
            logger.debug("Cooldown sync with decision logger skipped: %s", e)

    def reset_cooldown(self) -> None:
        """Manually reset the cooldown timer (useful for testing or administrative override)."""
        self.last_action_timestamp = None
        self.last_action_direction = None
        self.last_action_policy = None
        self.last_scale_out_timestamp = None
        self.last_scale_out_policy = None
        self.last_scale_in_timestamp = None
        self.last_scale_in_policy = None

    def calculate_hysteresis_bound(self, threshold: float, action: str) -> float:
        """
        Calculates the effective metric threshold boundary incorporating the configured hysteresis deadband.
        For SCALE_OUT: threshold * (1 + hysteresis_band_percent / 100)
        For SCALE_IN: threshold * (1 - hysteresis_band_percent / 100)
        """
        band_frac = self.hysteresis_band_percent / 100.0
        if action == "SCALE_OUT":
            return threshold * (1.0 + band_frac)
        elif action == "SCALE_IN":
            return threshold * (1.0 - band_frac)
        return threshold

    def is_within_hysteresis_deadband(
        self, action: str, threshold: float, observed_value: Optional[float]
    ) -> Tuple[bool, float]:
        """
        Evaluates whether an observed metric value falls within the hysteresis deadband
        when attempting a directional reversal:
        - For SCALE_IN after SCALE_OUT: suppresses scale-in if observed_value >= threshold * (1 - band/100).
        - For SCALE_OUT after SCALE_IN: suppresses scale-out if observed_value <= threshold * (1 + band/100).
        Returns (is_in_deadband, deadband_boundary).
        """
        if observed_value is None or self.hysteresis_band_percent <= 0.0:
            return False, threshold

        deadband_limit = self.calculate_hysteresis_bound(threshold, action)
        if action == "SCALE_IN":
            # Must drop strictly below deadband_limit to escape hysteresis
            in_deadband = observed_value >= deadband_limit
            return in_deadband, deadband_limit
        elif action == "SCALE_OUT":
            # Must rise strictly above deadband_limit to escape hysteresis
            in_deadband = observed_value <= deadband_limit
            return in_deadband, deadband_limit

        return False, threshold

    def record_action_executed(self, action: str, policy_id: Optional[str], cooldown_seconds: float, now: Optional[float] = None) -> None:
        """Called when an action is executed to update cooldown and hysteresis state."""
        if action in ("SCALE_OUT", "SCALE_IN"):
            current_time = now if now is not None else time.time()
            self.last_action_timestamp = current_time
            self.last_action_direction = action
            self.last_action_policy = policy_id
            self.active_cooldown_seconds = cooldown_seconds
            if action == "SCALE_OUT":
                self.last_scale_out_timestamp = current_time
                self.last_scale_out_policy = policy_id
                self.last_scale_out_cooldown = cooldown_seconds
            elif action == "SCALE_IN":
                self.last_scale_in_timestamp = current_time
                self.last_scale_in_policy = policy_id
                self.last_scale_in_cooldown = cooldown_seconds
            logger.info("Recorded scaling execution: %s (cooldown: %.1fs)", action, cooldown_seconds)

    def compute_decision(
        self,
        metrics: Dict[str, MetricSample],
        current_replicas: int,
        now: Optional[float] = None,
        workload: Optional[Any] = None,
    ) -> Decision:
        """
        Executes the PRAH decision cycle:
        Returns a final Decision instance.
        """
        current_time = now if now is not None else time.time()

        # Step 0: Workload State Validation (Fail-Safe)
        # If workload is provided and disconnected, suspend scaling to avoid acting on fabricated state.
        if workload is not None and hasattr(workload, "connected") and not workload.connected:
            explanation = (
                f"Kubernetes API Disconnected: Workload state for '{getattr(workload, 'name', 'workload')}' "
                "is unavailable or disconnected. Scaling suspended to maintain cluster stability."
            )
            return Decision(
                action="HOLD",
                current_replicas=current_replicas,
                proposed_replica_delta=0,
                target_replicas=current_replicas,
                selected_policy_id="FALLBACK_K8S_DISCONNECTED",
                selected_policy_name="Kubernetes API Disconnected Fallback",
                priority=999,
                explanation=explanation,
                cooldown_active=False,
                cooldown_remaining_seconds=0.0,
                competing_proposals=[],
                telemetry_summary={},
                timestamp=datetime.now(timezone.utc).isoformat(),
                evaluated_policies=[],
                rejected_policies=[],
                telemetry_validity="UNAVAILABLE",
            )

        # Step 1: Policy Evaluation across all configured rules
        evaluation_results: List[PolicyEvaluationResult] = self.policy_engine.evaluate(
            metrics=metrics,
            workload=workload,
            now=current_time,
        )

        # Evaluated policies trace and initial rejections map
        evaluated_policies: List[Dict[str, Any]] = []
        policy_rejections: Dict[str, Dict[str, Any]] = {}

        for res in evaluation_results:
            evaluated_policies.append({
                "policy_id": res.policy_id,
                "policy_name": res.policy_name,
                "priority": res.priority,
                "action": res.action,
                "replica_delta": res.replica_delta,
                "metric": res.metric_name,
                "operator": res.operator_str,
                "threshold": res.threshold,
                "observed_value": res.observed_value,
                "matched": res.matched,
                "evaluable": res.evaluable,
                "duration_met": res.duration_met,
                "reason": res.reason,
            })
            if not res.evaluable:
                policy_rejections[res.policy_id] = {
                    "policy_id": res.policy_id,
                    "policy_name": res.policy_name,
                    "priority": res.priority,
                    "action": res.action,
                    "rejection_reason_code": "TELEMETRY_DEGRADED",
                    "rejection_reason": res.reason,
                }
            elif not res.matched:
                code = "DURATION_NOT_MET" if ("Condition breached" in res.reason or "sustained" in res.reason) else "CONDITION_NOT_MET"
                policy_rejections[res.policy_id] = {
                    "policy_id": res.policy_id,
                    "policy_name": res.policy_name,
                    "priority": res.priority,
                    "action": res.action,
                    "rejection_reason_code": code,
                    "rejection_reason": res.reason,
                }

        # Telemetry summary for transparency (all metrics, informational)
        telemetry_summary: Dict[str, Any] = {}
        for name, sample in metrics.items():
            freshness_sec = round(sample.freshness_seconds, 1) if sample.freshness_seconds is not None else (
                round(current_time - sample.timestamp, 1) if sample.timestamp else None
            )
            telemetry_summary[name] = {
                "value": sample.value,
                "status": sample.status.value,
                "source": sample.source,
                "age_seconds": freshness_sec,
                "freshness_seconds": freshness_sec,
                "unit": sample.unit,
                "is_usable": sample.is_usable(),
            }

        # Step 2: Per-policy telemetry validity.
        # Only metrics referenced by enabled policies matter.
        # Missing or degraded metrics must only affect policies that actually depend on them.
        degraded_all: List[str] = []
        degraded_scale_in: List[str] = []
        evaluable_results = [res for res in evaluation_results if res.evaluable]

        for res in evaluation_results:
            if not res.evaluable:
                sample = metrics.get(res.metric_name)
                status = sample.status.value if sample is not None else "MISSING"
                label = f"{res.metric_name} ({status})"
                if label not in degraded_all:
                    degraded_all.append(label)
                rule = self.policy_engine.get_policy(res.policy_id) if hasattr(self.policy_engine, "get_policy") else None
                rule_action = rule.action if rule else res.action
                if rule_action == "SCALE_IN" and label not in degraded_scale_in:
                    degraded_scale_in.append(label)

        telemetry_validity = "DEGRADED" if degraded_all else "VALID"

        # Fail-safe check: If ALL referenced metrics across enabled policies are degraded,
        # the controller has zero visibility and must trigger safety fallback HOLD.
        if evaluation_results and not evaluable_results:
            explanation = (
                f"PRAH Fallback Triggered: Telemetry safety check failed for {', '.join(degraded_all)}. "
                "Holding replica count to prevent unsafe scaling during complete telemetry degradation."
            )
            return Decision(
                action="HOLD",
                current_replicas=current_replicas,
                proposed_replica_delta=0,
                target_replicas=current_replicas,
                selected_policy_id="FALLBACK_TELEMETRY_INVALID",
                selected_policy_name="Telemetry Safety Fallback",
                priority=999,
                explanation=explanation,
                cooldown_active=False,
                cooldown_remaining_seconds=0.0,
                competing_proposals=[],
                telemetry_summary=telemetry_summary,
                timestamp=datetime.now(timezone.utc).isoformat(),
                evaluated_policies=evaluated_policies,
                rejected_policies=list(policy_rejections.values()),
                telemetry_validity="UNAVAILABLE" if all(s.status == MetricStatus.MISSING for s in metrics.values()) else "DEGRADED",
            )

        # Step 3: Collect Competing Proposals
        matched_proposals: List[Proposal] = []
        for res in evaluation_results:
            if res.matched and res.action != "HOLD":
                matched_proposals.append(
                    Proposal(
                        policy_id=res.policy_id,
                        policy_name=res.policy_name,
                        priority=res.priority,
                        action=res.action,
                        replica_delta=res.replica_delta,
                        reason=res.reason,
                        metric_name=res.metric_name,
                        observed_value=res.observed_value,
                        threshold=res.threshold,
                        cooldown_seconds=res.cooldown_seconds,
                    )
                )

        veto_note = ""
        scale_in_proposals = [p for p in matched_proposals if p.action == "SCALE_IN"]
        if scale_in_proposals:
            # Degraded metrics only block scale-in if they are referenced by enabled SCALE_IN policies.
            # Degraded metrics for scale-out policies (e.g. RPS) do not veto scale-in when scale-in metrics agree.
            if degraded_scale_in:
                matched_proposals = [p for p in matched_proposals if p.action != "SCALE_IN"]
                veto_note = f"Scale-in blocked: degraded telemetry for scale-in metrics: {', '.join(degraded_scale_in)}."
                for p in scale_in_proposals:
                    policy_rejections[p.policy_id] = {
                        "policy_id": p.policy_id,
                        "policy_name": p.policy_name,
                        "priority": p.priority,
                        "action": p.action,
                        "rejection_reason_code": "SCALE_IN_VETO",
                        "rejection_reason": veto_note,
                    }
            elif self.require_scale_in_consensus:
                matched_ids = {p.policy_id for p in scale_in_proposals}
                dissent = [
                    r.id for r in self.policy_engine.rules
                    if r.enabled and r.action == "SCALE_IN" and r.id not in matched_ids
                ]
                if dissent:
                    matched_proposals = [p for p in matched_proposals if p.action != "SCALE_IN"]
                    veto_note = (
                        "Scale-in consensus not reached: enabled scale-in policies not satisfied: "
                        f"{', '.join(dissent)}."
                    )
                    for p in scale_in_proposals:
                        policy_rejections[p.policy_id] = {
                            "policy_id": p.policy_id,
                            "policy_name": p.policy_name,
                            "priority": p.priority,
                            "action": p.action,
                            "rejection_reason_code": "SCALE_IN_CONSENSUS_VETO",
                            "rejection_reason": veto_note,
                        }

        # If no policies matched -> HOLD
        if not matched_proposals:
            is_fallback = bool(degraded_scale_in and veto_note)
            selected_policy_id = "FALLBACK_TELEMETRY_INVALID" if is_fallback else None
            note = veto_note
            if not note:
                note = "No policy thresholds breached. Workload operating within nominal parameters; holding current replicas."
                if degraded_all:
                    note += f" (Degraded metrics skipped: {', '.join(degraded_all)})"
            return Decision(
                action="HOLD",
                current_replicas=current_replicas,
                proposed_replica_delta=0,
                target_replicas=current_replicas,
                selected_policy_id=selected_policy_id,
                selected_policy_name="Telemetry Safety Fallback" if selected_policy_id else None,
                priority=999 if selected_policy_id else 0,
                explanation=note,
                cooldown_active=False,
                cooldown_remaining_seconds=0.0,
                competing_proposals=[],
                telemetry_summary=telemetry_summary,
                timestamp=datetime.now(timezone.utc).isoformat(),
                evaluated_policies=evaluated_policies,
                rejected_policies=list(policy_rejections.values()),
                telemetry_validity=telemetry_validity,
            )

        # Step 4: Priority-Based Arbitration (PRAH)
        # Sort candidates by priority descending, breaking ties deterministically by policy_id
        sorted_proposals = sorted(matched_proposals, key=lambda p: (-p.priority, p.policy_id))
        top_priority = sorted_proposals[0].priority
        top_candidates = [p for p in sorted_proposals if p.priority == top_priority]

        chosen_proposal: Proposal
        arbitration_note = ""

        # Availability First: If ANY scale-out condition is breached, scale-out overrides scale-in
        all_scale_out = [p for p in matched_proposals if p.action == "SCALE_OUT"]
        if all_scale_out and all(p.action == "SCALE_IN" for p in top_candidates):
            all_scale_out.sort(key=lambda p: (-p.priority, -p.replica_delta, p.policy_id))
            chosen_proposal = all_scale_out[0]
            arbitration_note = (
                f"Tie-breaking: SCALE_OUT policy '{chosen_proposal.policy_name}' (priority={chosen_proposal.priority}) "
                f"chosen over higher-priority SCALE_IN policies for service availability."
            )
        elif len(top_candidates) == 1:
            chosen_proposal = top_candidates[0]
            arbitration_note = f"Single highest priority policy selected (priority={top_priority})."
        else:
            # Conflict resolution among equal highest-priority policies
            scale_out_candidates = [p for p in top_candidates if p.action == "SCALE_OUT"]
            scale_in_candidates = [p for p in top_candidates if p.action == "SCALE_IN"]

            if scale_out_candidates and scale_in_candidates:
                # Direct conflict between scale-out and scale-in at equal priority
                # Tie-breaking rule: Scale-Out wins to preserve availability & SLAs
                # Pick the scale-out with largest delta, breaking ties by policy_id
                scale_out_candidates.sort(key=lambda p: (-p.replica_delta, p.policy_id))
                chosen_proposal = scale_out_candidates[0]
                arbitration_note = (
                    f"Tie-breaking: Equal priority conflict between {len(scale_out_candidates)} SCALE_OUT "
                    f"and {len(scale_in_candidates)} SCALE_IN policies. SCALE_OUT chosen for service availability."
                )
            elif scale_out_candidates:
                # All top candidates are scale-out -> pick largest delta, breaking ties by policy_id
                scale_out_candidates.sort(key=lambda p: (-p.replica_delta, p.policy_id))
                chosen_proposal = scale_out_candidates[0]
                arbitration_note = (
                    f"Arbitration: Multiple SCALE_OUT candidates at priority {top_priority}; "
                    f"selected largest delta (+{chosen_proposal.replica_delta})."
                )
            else:
                # All top candidates are scale-in -> pick most conservative delta (closest to 0), breaking ties by policy_id
                scale_in_candidates.sort(key=lambda p: (-p.replica_delta, p.policy_id))
                chosen_proposal = scale_in_candidates[0]
                arbitration_note = (
                    f"Arbitration: Multiple SCALE_IN candidates at priority {top_priority}; "
                    f"selected conservative delta ({chosen_proposal.replica_delta})."
                )

        # Record arbitration rejections for unselected competing proposals
        for p in matched_proposals:
            if p.policy_id != chosen_proposal.policy_id:
                if p.priority < chosen_proposal.priority:
                    code = "LOWER_PRIORITY"
                    rej_msg = (
                        f"Policy '{p.policy_name}' (priority={p.priority}) not selected; "
                        f"policy '{chosen_proposal.policy_name}' had higher priority ({chosen_proposal.priority})."
                    )
                else:
                    code = "ARBITRATION_TIE_BREAKER"
                    rej_msg = (
                        f"Policy '{p.policy_name}' (priority={p.priority}) not selected in arbitration; "
                        f"{arbitration_note or 'arbitration favored selected candidate.'}"
                    )
                policy_rejections[p.policy_id] = {
                    "policy_id": p.policy_id,
                    "policy_name": p.policy_name,
                    "priority": p.priority,
                    "action": p.action,
                    "rejection_reason_code": code,
                    "rejection_reason": rej_msg,
                }

        # Step 4b: Projected Utilization Check (Anti-Thrashing Safety Guard)
        # For approved SCALE_IN proposals, deterministically project metric load on the reduced replica count.
        # If scaling down would immediately cause any enabled scale-out rule to trigger, hold.
        if chosen_proposal.action == "SCALE_IN":
            projected_target = current_replicas + chosen_proposal.replica_delta
            if projected_target > 0:
                ratio = current_replicas / projected_target
                thrash_triggers = []
                for out_rule in self.policy_engine.rules:
                    if out_rule.enabled and out_rule.action == "SCALE_OUT":
                        s = metrics.get(out_rule.metric)
                        if s is not None and s.value is not None:
                            projected_val = float(s.value) * ratio
                            if out_rule.evaluate_condition(projected_val):
                                thrash_triggers.append(
                                    f"{out_rule.metric} ({projected_val:.1f}% >= threshold {out_rule.threshold:.1f}% for '{out_rule.name}')"
                                )
                if thrash_triggers:
                    explanation = (
                        f"PRAH Anti-Thrashing Protection: Scale-in to {projected_target} replica(s) held: projected load would immediately "
                        f"breach scale-out threshold: {'; '.join(thrash_triggers)}."
                    )
                    policy_rejections[chosen_proposal.policy_id] = {
                        "policy_id": chosen_proposal.policy_id,
                        "policy_name": chosen_proposal.policy_name,
                        "priority": chosen_proposal.priority,
                        "action": chosen_proposal.action,
                        "rejection_reason_code": "ANTI_THRASHING_VETO",
                        "rejection_reason": explanation,
                    }
                    return Decision(
                        action="HOLD",
                        current_replicas=current_replicas,
                        proposed_replica_delta=0,
                        target_replicas=current_replicas,
                        selected_policy_id=chosen_proposal.policy_id,
                        selected_policy_name=chosen_proposal.policy_name,
                        priority=chosen_proposal.priority,
                        explanation=explanation,
                        cooldown_active=False,
                        cooldown_remaining_seconds=0.0,
                        competing_proposals=[p.to_dict() for p in matched_proposals],
                        telemetry_summary=telemetry_summary,
                        timestamp=datetime.now(timezone.utc).isoformat(),
                        evaluated_policies=evaluated_policies,
                        rejected_policies=list(policy_rejections.values()),
                        telemetry_validity=telemetry_validity,
                    )

        # Step 5: Hysteresis Check (Anti-Flapping)
        # If the action flips direction after an opposite action, enforce both temporal delay
        # and the 5% metric hysteresis deadband
        if self.last_action_direction:
            is_direction_flip = (
                (self.last_action_direction == "SCALE_OUT" and chosen_proposal.action == "SCALE_IN")
                or (self.last_action_direction == "SCALE_IN" and chosen_proposal.action == "SCALE_OUT")
            )
            if is_direction_flip:
                # 5a. Temporal delay check
                if self.last_action_timestamp:
                    time_since_last_action = current_time - self.last_action_timestamp
                    if time_since_last_action < self.min_direction_flip_delay_seconds:
                        remaining_delay = self.min_direction_flip_delay_seconds - time_since_last_action
                        explanation = (
                            f"PRAH Hysteresis Protection: Opposing action '{chosen_proposal.action}' requested "
                            f"only {time_since_last_action:.1f}s after previous '{self.last_action_direction}'. "
                            f"Anti-flapping delay active ({remaining_delay:.1f}s remaining). Action converted to HOLD."
                        )
                        policy_rejections[chosen_proposal.policy_id] = {
                            "policy_id": chosen_proposal.policy_id,
                            "policy_name": chosen_proposal.policy_name,
                            "priority": chosen_proposal.priority,
                            "action": chosen_proposal.action,
                            "rejection_reason_code": "HYSTERESIS_FLAP_DELAY",
                            "rejection_reason": explanation,
                        }
                        return Decision(
                            action="HOLD",
                            current_replicas=current_replicas,
                            proposed_replica_delta=0,
                            target_replicas=current_replicas,
                            selected_policy_id=chosen_proposal.policy_id,
                            selected_policy_name=chosen_proposal.policy_name,
                            priority=chosen_proposal.priority,
                            explanation=explanation,
                            cooldown_active=True,
                            cooldown_remaining_seconds=remaining_delay,
                            competing_proposals=[p.to_dict() for p in matched_proposals],
                            telemetry_summary=telemetry_summary,
                            timestamp=datetime.now(timezone.utc).isoformat(),
                            evaluated_policies=evaluated_policies,
                            rejected_policies=list(policy_rejections.values()),
                            telemetry_validity=telemetry_validity,
                        )

                # 5b. Metric-based 5% hysteresis deadband check
                in_deadband, boundary = self.is_within_hysteresis_deadband(
                    action=chosen_proposal.action,
                    threshold=chosen_proposal.threshold,
                    observed_value=chosen_proposal.observed_value,
                )
                if in_deadband:
                    req_op = "<" if chosen_proposal.action == "SCALE_IN" else ">"
                    val_str = f"{chosen_proposal.observed_value:.2f}" if chosen_proposal.observed_value is not None else "N/A"
                    explanation = (
                        f"PRAH Hysteresis Protection: Opposing action '{chosen_proposal.action}' for metric "
                        f"'{chosen_proposal.metric_name}' ({val_str}) is within the {self.hysteresis_band_percent:.1f}% "
                        f"hysteresis deadband (threshold: {chosen_proposal.threshold:.2f}, required: {req_op} {boundary:.2f}). "
                        f"Action converted to HOLD to prevent rapid reversal."
                    )
                    policy_rejections[chosen_proposal.policy_id] = {
                        "policy_id": chosen_proposal.policy_id,
                        "policy_name": chosen_proposal.policy_name,
                        "priority": chosen_proposal.priority,
                        "action": chosen_proposal.action,
                        "rejection_reason_code": "HYSTERESIS_DEADBAND",
                        "rejection_reason": explanation,
                    }
                    return Decision(
                        action="HOLD",
                        current_replicas=current_replicas,
                        proposed_replica_delta=0,
                        target_replicas=current_replicas,
                        selected_policy_id=chosen_proposal.policy_id,
                        selected_policy_name=chosen_proposal.policy_name,
                        priority=chosen_proposal.priority,
                        explanation=explanation,
                        cooldown_active=False,
                        cooldown_remaining_seconds=0.0,
                        competing_proposals=[p.to_dict() for p in matched_proposals],
                        telemetry_summary=telemetry_summary,
                        timestamp=datetime.now(timezone.utc).isoformat(),
                        evaluated_policies=evaluated_policies,
                        rejected_policies=list(policy_rejections.values()),
                        telemetry_validity=telemetry_validity,
                    )

        # Step 6: Cooldown Check (Distinguishing Scale-Up and Scale-Down)
        if chosen_proposal.action == "SCALE_OUT":
            cooldown_duration = (
                chosen_proposal.cooldown_seconds
                or self.scale_up_cooldown_seconds
                or self.active_cooldown_seconds
            )
            # Check scale-out cooldown
            last_ts = self.last_scale_out_timestamp
            if last_ts is None and self.last_action_direction == "SCALE_OUT":
                last_ts = self.last_action_timestamp

            if last_ts is not None:
                elapsed_cooldown = current_time - last_ts
                if elapsed_cooldown < cooldown_duration:
                    remaining_cooldown = cooldown_duration - elapsed_cooldown
                    explanation = (
                        f"PRAH Cooldown Active: Policy '{chosen_proposal.policy_name}' triggered {chosen_proposal.action}, "
                        f"but cooldown is active ({remaining_cooldown:.1f}s remaining of {cooldown_duration:.1f}s). Action held."
                    )
                    policy_rejections[chosen_proposal.policy_id] = {
                        "policy_id": chosen_proposal.policy_id,
                        "policy_name": chosen_proposal.policy_name,
                        "priority": chosen_proposal.priority,
                        "action": chosen_proposal.action,
                        "rejection_reason_code": "COOLDOWN_ACTIVE",
                        "rejection_reason": explanation,
                    }
                    return Decision(
                        action="HOLD",
                        current_replicas=current_replicas,
                        proposed_replica_delta=0,
                        target_replicas=current_replicas,
                        selected_policy_id=chosen_proposal.policy_id,
                        selected_policy_name=chosen_proposal.policy_name,
                        priority=chosen_proposal.priority,
                        explanation=explanation,
                        cooldown_active=True,
                        cooldown_remaining_seconds=remaining_cooldown,
                        competing_proposals=[p.to_dict() for p in matched_proposals],
                        telemetry_summary=telemetry_summary,
                        timestamp=datetime.now(timezone.utc).isoformat(),
                        evaluated_policies=evaluated_policies,
                        rejected_policies=list(policy_rejections.values()),
                        telemetry_validity=telemetry_validity,
                    )
        elif chosen_proposal.action == "SCALE_IN":
            cooldown_duration = (
                chosen_proposal.cooldown_seconds
                or self.scale_down_cooldown_seconds
                or self.active_cooldown_seconds
            )
            # Check scale-in cooldown
            last_in_ts = self.last_scale_in_timestamp
            if last_in_ts is None and self.last_action_direction == "SCALE_IN":
                last_in_ts = self.last_action_timestamp

            if last_in_ts is not None:
                elapsed_cooldown = current_time - last_in_ts
                if elapsed_cooldown < cooldown_duration:
                    remaining_cooldown = cooldown_duration - elapsed_cooldown
                    explanation = (
                        f"PRAH Cooldown Active: Policy '{chosen_proposal.policy_name}' triggered {chosen_proposal.action}, "
                        f"but cooldown is active ({remaining_cooldown:.1f}s remaining of {cooldown_duration:.1f}s). Action held."
                    )
                    policy_rejections[chosen_proposal.policy_id] = {
                        "policy_id": chosen_proposal.policy_id,
                        "policy_name": chosen_proposal.policy_name,
                        "priority": chosen_proposal.priority,
                        "action": chosen_proposal.action,
                        "rejection_reason_code": "COOLDOWN_ACTIVE",
                        "rejection_reason": explanation,
                    }
                    return Decision(
                        action="HOLD",
                        current_replicas=current_replicas,
                        proposed_replica_delta=0,
                        target_replicas=current_replicas,
                        selected_policy_id=chosen_proposal.policy_id,
                        selected_policy_name=chosen_proposal.policy_name,
                        priority=chosen_proposal.priority,
                        explanation=explanation,
                        cooldown_active=True,
                        cooldown_remaining_seconds=remaining_cooldown,
                        competing_proposals=[p.to_dict() for p in matched_proposals],
                        telemetry_summary=telemetry_summary,
                        timestamp=datetime.now(timezone.utc).isoformat(),
                        evaluated_policies=evaluated_policies,
                        rejected_policies=list(policy_rejections.values()),
                        telemetry_validity=telemetry_validity,
                    )
            # Check scale-down stabilization window after scale-out
            last_out_ts = self.last_scale_out_timestamp
            if last_out_ts is None and self.last_action_direction == "SCALE_OUT":
                last_out_ts = self.last_action_timestamp

            if last_out_ts is not None:
                stabilization_window = (
                    self.scale_down_cooldown_seconds
                    or self.last_scale_out_cooldown
                    or cooldown_duration
                )
                elapsed_since_out = current_time - last_out_ts
                if elapsed_since_out < stabilization_window:
                    remaining_stabilization = stabilization_window - elapsed_since_out
                    explanation = (
                        f"PRAH Scale-In Stabilization Active: Policy '{chosen_proposal.policy_name}' triggered {chosen_proposal.action}, "
                        f"but post-scale-out stabilization window is active ({remaining_stabilization:.1f}s remaining of {stabilization_window:.1f}s). "
                        "Action held to prevent rapid scaling oscillation."
                    )
                    policy_rejections[chosen_proposal.policy_id] = {
                        "policy_id": chosen_proposal.policy_id,
                        "policy_name": chosen_proposal.policy_name,
                        "priority": chosen_proposal.priority,
                        "action": chosen_proposal.action,
                        "rejection_reason_code": "COOLDOWN_ACTIVE",
                        "rejection_reason": explanation,
                    }
                    return Decision(
                        action="HOLD",
                        current_replicas=current_replicas,
                        proposed_replica_delta=0,
                        target_replicas=current_replicas,
                        selected_policy_id=chosen_proposal.policy_id,
                        selected_policy_name=chosen_proposal.policy_name,
                        priority=chosen_proposal.priority,
                        explanation=explanation,
                        cooldown_active=True,
                        cooldown_remaining_seconds=remaining_stabilization,
                        competing_proposals=[p.to_dict() for p in matched_proposals],
                        telemetry_summary=telemetry_summary,
                        timestamp=datetime.now(timezone.utc).isoformat(),
                        evaluated_policies=evaluated_policies,
                        rejected_policies=list(policy_rejections.values()),
                        telemetry_validity=telemetry_validity,
                    )
            # Fallback if only generic last_action_timestamp is set
            if last_in_ts is None and last_out_ts is None and self.last_action_timestamp is not None:
                elapsed_cooldown = current_time - self.last_action_timestamp
                if elapsed_cooldown < cooldown_duration:
                    remaining_cooldown = cooldown_duration - elapsed_cooldown
                    explanation = (
                        f"PRAH Cooldown Active: Policy '{chosen_proposal.policy_name}' triggered {chosen_proposal.action}, "
                        f"but cooldown is active ({remaining_cooldown:.1f}s remaining of {cooldown_duration:.1f}s). Action held."
                    )
                    policy_rejections[chosen_proposal.policy_id] = {
                        "policy_id": chosen_proposal.policy_id,
                        "policy_name": chosen_proposal.policy_name,
                        "priority": chosen_proposal.priority,
                        "action": chosen_proposal.action,
                        "rejection_reason_code": "COOLDOWN_ACTIVE",
                        "rejection_reason": explanation,
                    }
                    return Decision(
                        action="HOLD",
                        current_replicas=current_replicas,
                        proposed_replica_delta=0,
                        target_replicas=current_replicas,
                        selected_policy_id=chosen_proposal.policy_id,
                        selected_policy_name=chosen_proposal.policy_name,
                        priority=chosen_proposal.priority,
                        explanation=explanation,
                        cooldown_active=True,
                        cooldown_remaining_seconds=remaining_cooldown,
                        competing_proposals=[p.to_dict() for p in matched_proposals],
                        telemetry_summary=telemetry_summary,
                        timestamp=datetime.now(timezone.utc).isoformat(),
                        evaluated_policies=evaluated_policies,
                        rejected_policies=list(policy_rejections.values()),
                        telemetry_validity=telemetry_validity,
                    )

        # Step 7: Approved Decision Construction
        target_replicas = current_replicas + chosen_proposal.replica_delta
        explanation = (
            f"PRAH Approved Action: {chosen_proposal.action} by {chosen_proposal.replica_delta:+d} replica(s) "
            f"via policy '{chosen_proposal.policy_name}' (priority={chosen_proposal.priority}). "
            f"Reason: {chosen_proposal.reason}. {arbitration_note}"
        )

        return Decision(
            action=chosen_proposal.action,
            current_replicas=current_replicas,
            proposed_replica_delta=chosen_proposal.replica_delta,
            target_replicas=target_replicas,
            selected_policy_id=chosen_proposal.policy_id,
            selected_policy_name=chosen_proposal.policy_name,
            priority=chosen_proposal.priority,
            explanation=explanation,
            cooldown_active=False,
            cooldown_remaining_seconds=0.0,
            competing_proposals=[p.to_dict() for p in matched_proposals],
            telemetry_summary=telemetry_summary,
            timestamp=datetime.now(timezone.utc).isoformat(),
            evaluated_policies=evaluated_policies,
            rejected_policies=[v for k, v in policy_rejections.items() if k != chosen_proposal.policy_id],
            telemetry_validity=telemetry_validity,
        )
