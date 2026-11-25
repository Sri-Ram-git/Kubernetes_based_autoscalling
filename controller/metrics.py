"""
Controller Observability Metrics Module for KubePilot (Project 357).
Alliance University, Bengaluru.

Provides lightweight, Prometheus-compatible in-memory metrics for:
1. Controller cycle duration.
2. Scaling decision counts by action.
3. Decisions by policy.
4. Guardrail rejections.
5. Metric validity status.
6. Pending scaling action status.
7. Scaling execution and verification outcomes.
8. Cooldown state where safely exposable.

Guarantees:
- Standard Prometheus text exposition format (text/plain; version=0.0.4).
- Strictly low-cardinality, bounded labels (no dynamic hashes, no IPs, no secrets).
- Thread-safe and non-blocking.
- Does not alter scaling behavior or decision outcomes.
"""

from collections import Counter
import threading
import time
from typing import Any, Dict, List, Optional, Tuple


# Known low-cardinality label sets
KNOWN_ACTIONS = ("SCALE_OUT", "SCALE_IN", "HOLD")
KNOWN_OUTCOMES = ("SUCCESS", "TIMEOUT", "FAILED", "DRY_RUN")
KNOWN_DIRECTIONS = ("SCALE_OUT", "SCALE_IN")
KNOWN_STATUSES = ("VALID", "STALE", "MISSING", "INVALID", "ERROR", "UNAVAILABLE")
KNOWN_REJECTION_TYPES = (
    "MIN_REPLICAS",
    "MAX_REPLICAS",
    "REDUNDANT",
    "CAPACITY",
    "OWNERSHIP",
    "PENDING_VERIFICATION",
    "OTHER",
)


def categorize_guardrail_rejection(reason: Optional[str]) -> str:
    """Categorizes a guardrail rejection reason into a low-cardinality category."""
    if not reason:
        return "OTHER"
    r_lower = reason.lower()
    if "min_replicas" in r_lower or "minimum replica" in r_lower:
        return "MIN_REPLICAS"
    if "max_replicas" in r_lower or "maximum replica" in r_lower:
        return "MAX_REPLICAS"
    if "redundant" in r_lower:
        return "REDUNDANT"
    if "capacity" in r_lower:
        return "CAPACITY"
    if "hpa" in r_lower or "competing" in r_lower:
        return "OWNERSHIP"
    if "pending verification" in r_lower:
        return "PENDING_VERIFICATION"
    return "OTHER"


class ControllerMetrics:
    """Collects and formats operational telemetry for KubePilot controller cycles."""

    def __init__(self):
        self._lock = threading.Lock()

        # 1. Cycle duration & total cycles
        self.last_cycle_duration_seconds: float = 0.0
        self.total_cycles_count: int = 0

        # 2. Decisions by action: {action: count}
        self.decisions_by_action: Dict[str, int] = {act: 0 for act in KNOWN_ACTIONS}

        # 3. Decisions by policy: {(policy_id, action): count}
        self.decisions_by_policy: Dict[Tuple[str, str], int] = Counter()

        # 4. Guardrail rejections: {reason_type: count}
        self.guardrail_rejections: Dict[str, int] = {rt: 0 for rt in KNOWN_REJECTION_TYPES}

        # 5. Metric validity status: {(metric_name, status): 0 or 1}
        self.metric_status_gauges: Dict[Tuple[str, str], int] = {}

        # 6. Pending scaling action status
        self.pending_scaling_active: int = 0

        # 7. Scaling executions: {(action, outcome): count}
        self.scaling_executions: Dict[Tuple[str, str], int] = Counter()

        # 8. Cooldown state: {direction: (is_active, remaining_seconds)}
        self.cooldown_state: Dict[str, Tuple[int, float]] = {
            "SCALE_OUT": (0, 0.0),
            "SCALE_IN": (0, 0.0),
        }

    def record_cycle(
        self,
        duration_seconds: float,
        decision: Any,
        guardrail: Any,
        execution: Any,
        metrics: Dict[str, Any],
        executor: Any,
        decision_controller: Any,
        now: Optional[float] = None,
    ) -> None:
        """Records telemetry observed during an evaluation cycle."""
        current_time = now if now is not None else time.time()

        with self._lock:
            # 1. Cycle duration & count
            self.last_cycle_duration_seconds = max(0.0, float(duration_seconds))
            self.total_cycles_count += 1

            # 2. Decision by action
            act = getattr(decision, "action", "HOLD")
            if act in self.decisions_by_action:
                self.decisions_by_action[act] += 1
            else:
                self.decisions_by_action[act] = 1

            # 3. Decision by policy
            pol_id = getattr(decision, "selected_policy_id", None) or "none"
            pol_key = (str(pol_id), str(act))
            self.decisions_by_policy[pol_key] += 1

            # 4. Guardrail rejections
            g_action = getattr(guardrail, "action", "HOLD")
            g_approved = getattr(guardrail, "approved", True)
            if not g_approved or g_action in ("REJECTED",):
                rej_reason = getattr(guardrail, "rejection_reason", "")
                cat = categorize_guardrail_rejection(rej_reason)
                self.guardrail_rejections[cat] += 1

            # 5. Metric validity status
            for m_name, sample in metrics.items():
                status_obj = getattr(sample, "status", None)
                active_status = status_obj.value if hasattr(status_obj, "value") else str(status_obj or "UNKNOWN")
                for s_choice in KNOWN_STATUSES:
                    self.metric_status_gauges[(m_name, s_choice)] = 1 if s_choice == active_status else 0

            # 6. Pending scaling action status
            is_pending = 0
            if hasattr(executor, "check_pending_verification"):
                try:
                    res = executor.check_pending_verification()
                    if isinstance(res, tuple) and len(res) >= 1:
                        is_pending = 1 if bool(res[0]) is True else 0
                    elif isinstance(res, bool):
                        is_pending = 1 if res else 0
                    else:
                        ptr = getattr(executor, "pending_target_replicas", None)
                        is_pending = 1 if isinstance(ptr, int) else 0
                except Exception:
                    ptr = getattr(executor, "pending_target_replicas", None)
                    is_pending = 1 if isinstance(ptr, int) else 0
            else:
                ptr = getattr(executor, "pending_target_replicas", None)
                is_pending = 1 if isinstance(ptr, int) else 0
            self.pending_scaling_active = is_pending

            # 7. Scaling executions and verification outcomes
            if g_action == "EXECUTE" and act in ("SCALE_OUT", "SCALE_IN"):
                is_dry = bool(getattr(guardrail, "is_dry_run", False) or getattr(execution, "dry_run", False))
                exec_success = bool(getattr(execution, "success", False))
                exec_error = getattr(execution, "error", None) or ""
                exec_msg = getattr(execution, "message", None) or ""

                if is_dry:
                    outcome = "DRY_RUN"
                elif exec_success:
                    outcome = "SUCCESS"
                elif "verificationtimeout" in str(exec_error).lower() or "timed out" in str(exec_msg).lower():
                    outcome = "TIMEOUT"
                else:
                    outcome = "FAILED"

                self.scaling_executions[(act, outcome)] += 1

            # 8. Cooldown state
            # Check scale-out cooldown
            scale_out_cooldown_active = 0
            scale_out_rem = 0.0
            last_out_ts = getattr(decision_controller, "last_scale_out_timestamp", None)
            if not isinstance(last_out_ts, (int, float)):
                last_out_ts = None
            raw_out_dur = (
                getattr(decision_controller, "scale_up_cooldown_seconds", None)
                or getattr(decision_controller, "last_scale_out_cooldown", None)
                or getattr(decision_controller, "default_cooldown_seconds", 60.0)
            )
            out_cooldown_dur = float(raw_out_dur) if isinstance(raw_out_dur, (int, float)) else 60.0
            if last_out_ts is not None:
                elapsed_out = current_time - last_out_ts
                if elapsed_out < out_cooldown_dur:
                    scale_out_cooldown_active = 1
                    scale_out_rem = round(out_cooldown_dur - elapsed_out, 1)

            # Check scale-in cooldown & stabilization
            scale_in_cooldown_active = 0
            scale_in_rem = 0.0
            last_in_ts = getattr(decision_controller, "last_scale_in_timestamp", None)
            if not isinstance(last_in_ts, (int, float)):
                last_in_ts = None
            raw_in_dur = (
                getattr(decision_controller, "scale_down_cooldown_seconds", None)
                or getattr(decision_controller, "last_scale_in_cooldown", None)
                or getattr(decision_controller, "default_cooldown_seconds", 60.0)
            )
            in_cooldown_dur = float(raw_in_dur) if isinstance(raw_in_dur, (int, float)) else 60.0
            if last_in_ts is not None:
                elapsed_in = current_time - last_in_ts
                if elapsed_in < in_cooldown_dur:
                    scale_in_cooldown_active = 1
                    scale_in_rem = round(in_cooldown_dur - elapsed_in, 1)

            # Check post-scale-out stabilization window
            if last_out_ts is not None and not scale_in_cooldown_active:
                elapsed_since_out = current_time - last_out_ts
                if elapsed_since_out < in_cooldown_dur:
                    scale_in_cooldown_active = 1
                    scale_in_rem = round(in_cooldown_dur - elapsed_since_out, 1)

            self.cooldown_state["SCALE_OUT"] = (scale_out_cooldown_active, max(0.0, scale_out_rem))
            self.cooldown_state["SCALE_IN"] = (scale_in_cooldown_active, max(0.0, scale_in_rem))

    def generate_prometheus_exposition(self) -> str:
        """
        Formats all collected metrics into standard Prometheus text exposition format (v0.0.4).
        """
        lines: List[str] = []

        with self._lock:
            # 1. Controller cycle duration and total count
            lines.append("# HELP kubepilot_controller_cycle_duration_seconds Duration of the last evaluation cycle in seconds.")
            lines.append("# TYPE kubepilot_controller_cycle_duration_seconds gauge")
            lines.append(f"kubepilot_controller_cycle_duration_seconds {self.last_cycle_duration_seconds:.4f}")

            lines.append("# HELP kubepilot_controller_cycles_total Total number of evaluation cycles executed.")
            lines.append("# TYPE kubepilot_controller_cycles_total counter")
            lines.append(f"kubepilot_controller_cycles_total {self.total_cycles_count}")

            # 2. Scaling decisions by action
            lines.append("# HELP kubepilot_scaling_decisions_total Total scaling decisions computed by action.")
            lines.append("# TYPE kubepilot_scaling_decisions_total counter")
            for action in sorted(self.decisions_by_action.keys()):
                lines.append(f'kubepilot_scaling_decisions_total{{action="{action}"}} {self.decisions_by_action[action]}')

            # 3. Decisions by policy
            lines.append("# HELP kubepilot_policy_decisions_total Total decisions selected by policy and action.")
            lines.append("# TYPE kubepilot_policy_decisions_total counter")
            if self.decisions_by_policy:
                for (pol_id, act), count in sorted(self.decisions_by_policy.items()):
                    lines.append(f'kubepilot_policy_decisions_total{{policy_id="{pol_id}",action="{act}"}} {count}')
            else:
                lines.append('kubepilot_policy_decisions_total{policy_id="none",action="HOLD"} 0')

            # 4. Guardrail rejections
            lines.append("# HELP kubepilot_guardrail_rejections_total Total scaling actions rejected or held by guardrails.")
            lines.append("# TYPE kubepilot_guardrail_rejections_total counter")
            for reason_type in sorted(self.guardrail_rejections.keys()):
                lines.append(f'kubepilot_guardrail_rejections_total{{reason_type="{reason_type}"}} {self.guardrail_rejections[reason_type]}')

            # 5. Metric validity status
            lines.append("# HELP kubepilot_telemetry_metric_status Gauge indicating active validity status (1 for active, 0 otherwise).")
            lines.append("# TYPE kubepilot_telemetry_metric_status gauge")
            if self.metric_status_gauges:
                for (metric_name, status), val in sorted(self.metric_status_gauges.items()):
                    lines.append(f'kubepilot_telemetry_metric_status{{metric="{metric_name}",status="{status}"}} {val}')

            # 6. Pending scaling action status
            lines.append("# HELP kubepilot_scaling_pending_verification 1 if a scaling rollout is currently pending verification, 0 otherwise.")
            lines.append("# TYPE kubepilot_scaling_pending_verification gauge")
            lines.append(f"kubepilot_scaling_pending_verification {self.pending_scaling_active}")

            # 7. Scaling execution and verification outcomes
            lines.append("# HELP kubepilot_scaling_executions_total Total scaling execution outcomes by action and result.")
            lines.append("# TYPE kubepilot_scaling_executions_total counter")
            for act in KNOWN_ACTIONS:
                if act == "HOLD":
                    continue
                for outcome in KNOWN_OUTCOMES:
                    count = self.scaling_executions.get((act, outcome), 0)
                    lines.append(f'kubepilot_scaling_executions_total{{action="{act}",outcome="{outcome}"}} {count}')

            # 8. Cooldown state
            lines.append("# HELP kubepilot_cooldown_active 1 if cooldown or stabilization window is active, 0 otherwise.")
            lines.append("# TYPE kubepilot_cooldown_active gauge")
            for direction in KNOWN_DIRECTIONS:
                active_val = self.cooldown_state[direction][0]
                lines.append(f'kubepilot_cooldown_active{{direction="{direction}"}} {active_val}')

            lines.append("# HELP kubepilot_cooldown_remaining_seconds Remaining cooldown or stabilization window in seconds.")
            lines.append("# TYPE kubepilot_cooldown_remaining_seconds gauge")
            for direction in KNOWN_DIRECTIONS:
                rem_val = self.cooldown_state[direction][1]
                lines.append(f'kubepilot_cooldown_remaining_seconds{{direction="{direction}"}} {rem_val:.1f}')

        return "\n".join(lines) + "\n"

    def to_dict(self) -> Dict[str, Any]:
        """Returns structured JSON summary of metrics."""
        with self._lock:
            return {
                "cycle_duration_seconds": self.last_cycle_duration_seconds,
                "total_cycles_count": self.total_cycles_count,
                "decisions_by_action": dict(self.decisions_by_action),
                "decisions_by_policy": {f"{k[0]}:{k[1]}": v for k, v in self.decisions_by_policy.items()},
                "guardrail_rejections": dict(self.guardrail_rejections),
                "metric_status": {f"{k[0]}:{k[1]}": v for k, v in self.metric_status_gauges.items() if v == 1},
                "pending_scaling_verification": bool(self.pending_scaling_active),
                "scaling_executions": {f"{k[0]}:{k[1]}": v for k, v in self.scaling_executions.items()},
                "cooldown": {
                    direction: {
                        "active": bool(self.cooldown_state[direction][0]),
                        "remaining_seconds": self.cooldown_state[direction][1],
                    }
                    for direction in KNOWN_DIRECTIONS
                },
            }
