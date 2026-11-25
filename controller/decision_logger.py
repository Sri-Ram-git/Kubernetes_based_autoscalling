"""
Structured Decision and Execution Audit Logger.
Project ID: 357 | Alliance University, Bengaluru

Strict requirement:
- Record timestamp, evaluation ID, target namespace/deployment, triggering policy,
  observed metric, proposed action, requested replicas, previous & resulting replicas,
  execution mode (DRY_RUN vs LIVE), status (PROPOSED, BLOCKED, DRY_RUN, EXECUTED, VERIFIED, FAILED),
  and truthful explanation.
- Never log secrets or credentials.
- Thread-safe JSON Lines structured persistence.
- Avoid duplicate records from dashboard refreshes or repeated nominal reads.
"""

import collections
import json
import logging
import os
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = logging.getLogger("autoscaler.decision_logger")


class DecisionLogger:
    """Thread-safe structured audit logger for scaling decisions and execution outcomes."""

    def __init__(self, log_file_path: str = "logs/decisions.jsonl", max_history_records: int = 200):
        self.log_file_path = log_file_path
        self.max_history_records = max_history_records
        self._lock = threading.Lock()
        self._history_buffer: collections.deque = collections.deque(maxlen=max_history_records)
        self._last_file_mtime: float = 0.0

        # Ensure directory exists
        log_dir = Path(log_file_path).parent
        log_dir.mkdir(parents=True, exist_ok=True)

        # Load existing records if available
        self._preload_recent_records()

    @staticmethod
    def _normalize_record(raw: Dict[str, Any], default_ns: str = "autoscaling-demo", default_dep: str = "sample-web-app") -> Dict[str, Any]:
        """Normalizes a raw decision record to ensure all required fields are present and truthful."""
        if not isinstance(raw, dict):
            return raw

        record = dict(raw)
        d = record.get("decision") or {}
        g = record.get("guardrail") or {}
        e = record.get("execution") or {}
        m = record.get("metrics") or {}
        err = record.get("error") or e.get("error") or (g.get("rejection_reason") if g.get("action") == "REJECTED" else None)

        # 1. ID & Evaluation ID
        record_id = record.get("id") or record.get("evaluation_id") or record.get("decision_id")
        if not record_id:
            record_id = f"eval-{uuid.uuid4().hex[:8]}"
        record["id"] = record_id
        record["evaluation_id"] = record_id
        record["decision_id"] = record_id

        # 2. Target workload & Controller identity
        ns = record.get("target_namespace") or d.get("target_namespace") or record.get("namespace") or default_ns
        dep = record.get("target_deployment") or d.get("target_deployment") or record.get("workload_id") or default_dep
        record.setdefault("target_namespace", ns)
        record.setdefault("namespace", ns)
        record.setdefault("target_deployment", dep)
        record.setdefault("workload_id", dep)
        record.setdefault("controller_id", record.get("controller_id") or "prah-controller-v1")

        # 3. Policy & Metric
        policy_id = d.get("selected_policy_id")
        policy_name = d.get("selected_policy_name")
        record.setdefault("policy_id", policy_id)
        record.setdefault("policy_name", policy_name)

        triggering_metric = None
        observed_val = None
        threshold_val = None
        proposals = d.get("competing_proposals") or []
        for p in proposals:
            if p.get("policy_id") == policy_id:
                triggering_metric = p.get("metric_name")
                observed_val = p.get("observed_value")
                threshold_val = p.get("threshold")
                break
        if not triggering_metric and m and isinstance(m, dict):
            for k, v in m.items():
                if isinstance(v, dict) and v.get("value") is not None:
                    triggering_metric = k
                    observed_val = v.get("value")
                    break

        record.setdefault("metric", triggering_metric)
        record.setdefault("observed_value", observed_val)
        record.setdefault("threshold", threshold_val)

        # 4. Action and Replicas
        proposed_action = d.get("action", "HOLD")
        current_rep = d.get("current_replicas", e.get("initial_replicas", 2))
        target_rep = g.get("authorized_target_replicas", d.get("target_replicas", current_rep))

        record.setdefault("proposed_action", proposed_action)
        record.setdefault("decision_type", proposed_action)
        record.setdefault("requested_replicas", target_rep)
        record.setdefault("requested_target_replicas", target_rep)
        record.setdefault("previous_replicas", current_rep)
        record.setdefault("replica_delta", target_rep - current_rep)

        # 5. Mode & Decision Source
        is_shadow = bool(record.get("shadow_mode") or d.get("shadow_mode") or g.get("is_shadow_mode") or e.get("shadow_mode"))
        is_dry = bool(g.get("is_dry_run") or e.get("dry_run", True))
        if is_shadow:
            mode = "SHADOW"
        else:
            mode = "DRY_RUN" if is_dry else "LIVE"
        record.setdefault("mode", mode)

        source = record.get("decision_source") or record.get("source")
        if not source:
            if is_shadow:
                source = "SHADOW"
            elif any(isinstance(v, dict) and v.get("source") == "simulated" for v in m.values()):
                source = "SIMULATED"
            else:
                source = "LIVE_CONTROLLER"
        record.setdefault("decision_source", source)

        if is_shadow:
            if record.get("shadow_comparison") is not None:
                pass
            elif "shadow_comparison" in d:
                record["shadow_comparison"] = d["shadow_comparison"]

        # 6. Status and Resulting Replicas
        cooldown_active = bool(d.get("cooldown_active"))
        guardrail_action = g.get("action", "HOLD")
        exec_success = bool(e.get("success", False))

        if is_shadow:
            status = "SHADOW"
            resulting_rep = None  # Shadow mode never modifies cluster
            hpa_info_str = f", HPA desired: {d.get('hpa_desired')}" if d.get('hpa_desired') is not None else ""
            explanation = f"[SHADOW] Proposed {proposed_action} from {current_rep} to {target_rep}{hpa_info_str}. Live workload unmutated."
        elif err or guardrail_action == "REJECTED":
            status = "BLOCKED" if (cooldown_active or guardrail_action == "REJECTED") else "FAILED"
            resulting_rep = current_rep
            explanation = err or g.get("rejection_reason") or "Action rejected"
        elif cooldown_active:
            status = "BLOCKED"
            resulting_rep = current_rep
            rem = d.get("cooldown_remaining_seconds", 0.0)
            explanation = f"Blocked by cooldown ({rem:.1f}s remaining)."
        elif is_dry:
            if proposed_action in ("SCALE_OUT", "SCALE_IN"):
                status = "DRY_RUN"
                resulting_rep = None  # Dry-run never modifies cluster
                explanation = f"[DRY-RUN] Proposed {proposed_action} from {current_rep} to {target_rep}. Cluster unmodified."
            else:
                status = "PROPOSED" if policy_id else "HOLD"
                resulting_rep = current_rep
                explanation = d.get("explanation") or "Nominal parameters; holding replicas."
        else:
            # LIVE mode
            if exec_success:
                if e.get("confirmed_replicas") == target_rep and proposed_action in ("SCALE_OUT", "SCALE_IN"):
                    status = "VERIFIED"
                    resulting_rep = target_rep
                    explanation = f"Scaled to {target_rep} replicas (verified by Kubernetes API)."
                elif proposed_action == "HOLD":
                    status = "HOLD"
                    resulting_rep = current_rep
                    explanation = d.get("explanation") or "Holding current replica count."
                else:
                    status = "EXECUTED"
                    resulting_rep = e.get("confirmed_replicas", target_rep)
                    explanation = e.get("message") or "Executed change."
            else:
                status = "FAILED"
                resulting_rep = current_rep
                explanation = e.get("message") or err or "Live scaling execution failed."

        record.setdefault("status", status)
        record.setdefault("resulting_replicas", resulting_rep)
        record.setdefault("explanation", explanation)
        record.setdefault("decision_explanation", explanation)

        # 7. Verification Status & Result
        verification_status = "NOT_APPLICABLE"
        verification_result = "Workload replicas unmutated."
        if is_shadow:
            verification_status = "NOT_APPLICABLE"
            verification_result = "Shadow mode passive observation; live cluster unmutated."
        elif is_dry:
            verification_status = "NOT_APPLICABLE"
            verification_result = "Dry-run preview; live cluster unmutated."
        elif proposed_action == "HOLD":
            verification_status = "NOT_APPLICABLE"
            verification_result = d.get("explanation") or "Nominal parameters; holding current replicas."
        elif status == "VERIFIED":
            verification_status = "VERIFIED"
            verification_result = f"Confirmed {resulting_rep} ready replicas via Kubernetes API."
        elif status == "EXECUTED":
            verification_status = "PENDING"
            verification_result = e.get("message") or "Scaling patch applied; awaiting pod readiness."
        elif status == "BLOCKED":
            verification_status = "NOT_APPLICABLE"
            verification_result = f"Action blocked: {explanation}"
        elif status == "FAILED":
            if e.get("error") == "VerificationTimeout":
                verification_status = "TIMED_OUT"
                verification_result = "Pod readiness verification timed out before convergence."
            else:
                verification_status = "FAILED"
                verification_result = e.get("message") or err or "Live scaling execution failed."

        record.setdefault("verification_status", verification_status)
        record.setdefault("verification_result", verification_result)
        record.setdefault("execution_status", status)
        record.setdefault("execution_result", e)
        record.setdefault("guardrail_evaluation", g)
        record.setdefault("guardrail_rejection_reason", g.get("rejection_reason"))

        # 8. Detailed Explainability Trace Fields
        telemetry_snap = record.get("telemetry_snapshot") or m
        record.setdefault("telemetry_snapshot", telemetry_snap)

        freshness_map = {}
        if isinstance(telemetry_snap, dict):
            for k_m, v_m in telemetry_snap.items():
                if isinstance(v_m, dict):
                    fresh = v_m.get("freshness_seconds") or v_m.get("age_seconds")
                    if fresh is not None:
                        freshness_map[k_m] = fresh
        record.setdefault("metric_freshness", freshness_map)

        validity = d.get("telemetry_validity")
        if not validity:
            has_degraded = any(
                isinstance(v, dict) and v.get("status") in ("STALE", "MISSING", "ERROR", "INVALID", "UNAVAILABLE")
                for v in telemetry_snap.values()
            )
            validity = "DEGRADED" if has_degraded else "VALID"
        record.setdefault("telemetry_validity", validity)

        eval_policies = d.get("evaluated_policies") or record.get("evaluated_policies") or []
        record.setdefault("evaluated_policies", eval_policies)

        rej_policies = d.get("rejected_policies") or record.get("rejected_policies") or []
        record.setdefault("rejected_policies", rej_policies)

        sel_policy = d.get("selected_policy") or record.get("selected_policy")
        if not sel_policy and policy_id and policy_id not in ("FALLBACK_TELEMETRY_INVALID", "FALLBACK_K8S_DISCONNECTED", "NOMINAL_HOLD"):
            sel_policy = {
                "id": policy_id,
                "name": policy_name or policy_id,
                "priority": d.get("priority", 0),
                "action": proposed_action,
                "replica_delta": d.get("proposed_replica_delta", record.get("replica_delta", 0)),
                "reason": d.get("explanation") or explanation,
            }
        record.setdefault("selected_policy", sel_policy)

        return record

    def _preload_recent_records(self) -> None:
        """Preloads recent entries from the JSONL log file into the in-memory ring buffer with normalization."""
        p = Path(self.log_file_path)
        if not p.exists():
            return

        try:
            mtime = p.stat().st_mtime
            with open(p, "r", encoding="utf-8") as f:
                lines = f.readlines()
                for line in lines[-self.max_history_records:]:
                    line = line.strip()
                    if line:
                        try:
                            raw = json.loads(line)
                            normalized = self._normalize_record(raw)
                            self._history_buffer.append(normalized)
                        except json.JSONDecodeError:
                            continue
            self._last_file_mtime = mtime
            logger.info("Preloaded %d normalized decision records from %s", len(self._history_buffer), self.log_file_path)
        except Exception as e:
            logger.warning("Could not preload decision logs: %s", e)

    def _reload_if_modified(self) -> None:
        """Reloads records if the file on disk has been updated by another process."""
        p = Path(self.log_file_path)
        if not p.exists():
            return
        try:
            mtime = p.stat().st_mtime
            if mtime > self._last_file_mtime:
                with self._lock:
                    if mtime > self._last_file_mtime:
                        with open(p, "r", encoding="utf-8") as f:
                            lines = f.readlines()
                        new_buffer = collections.deque(maxlen=self.max_history_records)
                        for line in lines[-self.max_history_records:]:
                            line = line.strip()
                            if line:
                                try:
                                    raw = json.loads(line)
                                    normalized = self._normalize_record(raw)
                                    new_buffer.append(normalized)
                                except json.JSONDecodeError:
                                    continue
                        self._history_buffer = new_buffer
                        self._last_file_mtime = mtime
        except Exception as e:
            logger.debug("Reload decision logs skipped: %s", e)

    def log_cycle(
        self,
        decision: Dict[str, Any],
        guardrail_result: Optional[Dict[str, Any]] = None,
        execution_result: Optional[Dict[str, Any]] = None,
        metrics: Optional[Dict[str, Any]] = None,
        error: Optional[str] = None,
        target_namespace: str = "autoscaling-demo",
        target_deployment: str = "sample-web-app",
        shadow_mode: bool = False,
        shadow_comparison: Optional[Dict[str, Any]] = None,
        decision_source: Optional[str] = None,
        controller_id: str = "prah-controller-v1",
        evaluation_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Constructs and records an atomic, structured audit record for an evaluation cycle.
        Filters repetitive consecutive nominal HOLD entries.
        """
        # Absorb records appended by other processes before adding our own.
        self._reload_if_modified()
        eval_id = evaluation_id or f"eval-{uuid.uuid4().hex[:8]}"
        now_iso = datetime.now(timezone.utc).isoformat()

        raw_record: Dict[str, Any] = {
            "id": eval_id,
            "evaluation_id": eval_id,
            "decision_id": eval_id,
            "timestamp": now_iso,
            "shadow_mode": shadow_mode,
            "shadow_comparison": shadow_comparison,
            "target_namespace": target_namespace,
            "target_deployment": target_deployment,
            "decision": decision,
            "guardrail": guardrail_result,
            "execution": execution_result,
            "metrics": metrics or {},
            "error": error,
            "decision_source": decision_source or ("SHADOW" if shadow_mode else None),
            "controller_id": controller_id,
        }

        record = self._normalize_record(raw_record, default_ns=target_namespace, default_dep=target_deployment)

        with self._lock:
            # Deduplication: do not append identical consecutive nominal HOLDs
            is_nominal_hold = (
                record.get("status") in ("HOLD", "PROPOSED")
                and record.get("proposed_action") == "HOLD"
                and not record.get("policy_id")
                and not decision.get("cooldown_active")
                and not error
            )

            if is_nominal_hold and len(self._history_buffer) > 0:
                last = self._history_buffer[-1]
                last_is_nominal = (
                    last.get("proposed_action") == "HOLD"
                    and not last.get("policy_id")
                    and last.get("previous_replicas") == record.get("previous_replicas")
                    and not last.get("error")
                    and (last.get("decision") or {}).get("explanation") == decision.get("explanation")
                    and last.get("decision_source") == record.get("decision_source")
                    and last.get("mode") == record.get("mode")
                )
                if last_is_nominal:
                    # Note the repeat evaluation without rewriting when the stored trace was observed.
                    last["last_evaluated_at"] = now_iso
                    return last

            # Append to in-memory deque
            self._history_buffer.append(record)

            # Persist to JSON Lines file
            try:
                with open(self.log_file_path, "a", encoding="utf-8") as f:
                    f.write(json.dumps(record) + "\n")
                try:
                    self._last_file_mtime = Path(self.log_file_path).stat().st_mtime
                except Exception:
                    pass
            except Exception as e:
                logger.error("Failed to append decision record to %s: %s", self.log_file_path, e)

        return record

    def get_recent_decisions(self, limit: int = 50) -> List[Dict[str, Any]]:
        """Returns the most recent decisions in reverse chronological order (newest first)."""
        self._reload_if_modified()
        with self._lock:
            items = list(self._history_buffer)
        items.reverse()
        return items[:limit]

    def get_decision_by_id(self, decision_id: str) -> Optional[Dict[str, Any]]:
        """
        Retrieves a single structured decision trace by unique ID.
        Checks in-memory ring buffer first, then searches persisted JSONL log file.
        """
        if not decision_id:
            return None

        self._reload_if_modified()
        # 1. Search in-memory ring buffer
        with self._lock:
            for rec in reversed(self._history_buffer):
                if (
                    rec.get("id") == decision_id
                    or rec.get("evaluation_id") == decision_id
                    or rec.get("decision_id") == decision_id
                ):
                    return dict(rec)

        # 2. Search log file from end to beginning
        p = Path(self.log_file_path)
        if not p.exists():
            return None

        try:
            with open(p, "r", encoding="utf-8") as f:
                lines = f.readlines()
                for line in reversed(lines):
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        raw = json.loads(line)
                        if (
                            raw.get("id") == decision_id
                            or raw.get("evaluation_id") == decision_id
                            or raw.get("decision_id") == decision_id
                        ):
                            return self._normalize_record(raw)
                    except json.JSONDecodeError:
                        continue
        except Exception as e:
            logger.warning("Error searching decision record %s in %s: %s", decision_id, self.log_file_path, e)

        return None

    def clear(self) -> None:
        """Clears in-memory buffer (primarily for test isolation)."""
        with self._lock:
            self._history_buffer.clear()
