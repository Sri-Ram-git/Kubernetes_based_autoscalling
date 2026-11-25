"""
Export Engine for KubePilot Explainability and Audit Records.
Project ID: 357 | Alliance University, Bengaluru

Supports structured decision evidence export in both JSON and CSV formats:
1. Operational Decision Traces (from live or recorded controller audit logs).
2. Historical Telemetry Replay Sessions (playback timeline, frame metrics, decisions).
3. Side-by-Side Policy Comparison Results (divergence points, metrics deltas, trajectories).
"""

import csv
from datetime import datetime, timezone
import io
import json
from typing import Any, Dict, List, Optional, Tuple


class ExportEngine:
    """Provides RFC-compliant CSV and JSON serialization for explainability evidence."""

    @staticmethod
    def export_decisions(
        records: List[Dict[str, Any]],
        format: str = "json",
        workload: Optional[str] = None,
    ) -> Tuple[str, str, str]:
        """
        Exports decision traces as JSON or CSV.
        Returns: (content_string, mime_type, filename)
        """
        fmt = (format or "json").lower().strip()
        timestamp_slug = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        target_wl = workload or "autoscaling-demo/sample-web-app"

        if fmt == "json":
            payload = {
                "export_metadata": {
                    "export_type": "DECISION_TRACES",
                    "exported_at": datetime.now(timezone.utc).isoformat(),
                    "record_count": len(records),
                    "workload": target_wl,
                    "system": "KubePilot Explainability & Decision Trace Engine",
                },
                "decisions": records,
            }
            content = json.dumps(payload, indent=2, default=str)
            return content, "application/json", f"kubepilot_decisions_{timestamp_slug}.json"

        elif fmt == "csv":
            output = io.StringIO()
            headers = [
                "decision_id",
                "timestamp",
                "workload",
                "decision_type",
                "previous_replicas",
                "requested_replicas",
                "resulting_replicas",
                "selected_policy",
                "trigger_metric",
                "observed_value",
                "threshold",
                "guardrail_status",
                "guardrail_rejection_reason",
                "execution_status",
                "verification_status",
                "telemetry_validity",
                "explanation",
            ]
            writer = csv.DictWriter(output, fieldnames=headers, extrasaction="ignore")
            writer.writeheader()

            for rec in records:
                d = rec.get("decision") or {}
                g = rec.get("guardrail") or {}
                e = rec.get("execution") or {}

                # Extract metric trigger and values
                metric_name = rec.get("metric") or rec.get("triggering_metric") or ""
                obs_val = rec.get("observed_value")
                thresh_val = rec.get("threshold")

                # If missing at top level, check decision proposals
                if not metric_name and d.get("competing_proposals"):
                    for prop in d["competing_proposals"]:
                        if prop.get("policy_id") == rec.get("policy_id"):
                            metric_name = prop.get("metric_name", "")
                            obs_val = prop.get("observed_value")
                            thresh_val = prop.get("threshold")
                            break

                row = {
                    "decision_id": rec.get("id") or rec.get("decision_id") or rec.get("evaluation_id") or "",
                    "timestamp": rec.get("timestamp") or "",
                    "workload": f"{rec.get('target_namespace', '')}/{rec.get('target_deployment', '')}",
                    "decision_type": rec.get("proposed_action") or d.get("action") or rec.get("decision_type") or "HOLD",
                    "previous_replicas": rec.get("previous_replicas") if rec.get("previous_replicas") is not None else d.get("current_replicas", ""),
                    "requested_replicas": rec.get("requested_replicas") if rec.get("requested_replicas") is not None else d.get("target_replicas", ""),
                    "resulting_replicas": rec.get("resulting_replicas") if rec.get("resulting_replicas") is not None else rec.get("desired_replicas", ""),
                    "selected_policy": rec.get("policy_name") or rec.get("policy_id") or d.get("selected_policy_name") or "None",
                    "trigger_metric": metric_name,
                    "observed_value": obs_val if obs_val is not None else "",
                    "threshold": thresh_val if thresh_val is not None else "",
                    "guardrail_status": g.get("action") or rec.get("guardrail_status") or "PASSED",
                    "guardrail_rejection_reason": g.get("rejection_reason") or rec.get("guardrail_rejection_reason") or "",
                    "execution_status": rec.get("status") or rec.get("execution_status") or e.get("status") or "HOLD",
                    "verification_status": rec.get("verification_status") or "NOT_APPLICABLE",
                    "telemetry_validity": rec.get("telemetry_validity") or "VALID",
                    "explanation": rec.get("truthful_explanation") or rec.get("explanation") or d.get("explanation") or "",
                }
                writer.writerow(row)

            return output.getvalue(), "text/csv", f"kubepilot_decisions_{timestamp_slug}.csv"

        else:
            raise ValueError(f"Unsupported export format '{format}'. Supported formats: 'json', 'csv'.")

    @staticmethod
    def export_replay_session(
        session_id: str,
        frames: List[Dict[str, Any]],
        traces: List[Dict[str, Any]],
        format: str = "json",
        metadata: Optional[Dict[str, Any]] = None,
    ) -> Tuple[str, str, str]:
        """
        Exports a historical telemetry replay session as JSON or CSV.
        Returns: (content_string, mime_type, filename)
        """
        fmt = (format or "json").lower().strip()
        timestamp_slug = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")

        if fmt == "json":
            payload = {
                "export_metadata": {
                    "export_type": "HISTORICAL_REPLAY_SESSION",
                    "session_id": session_id,
                    "exported_at": datetime.now(timezone.utc).isoformat(),
                    "total_frames": len(frames),
                    "total_traces": len(traces),
                    **(metadata or {}),
                },
                "frames": frames,
                "traces": traces,
            }
            content = json.dumps(payload, indent=2, default=str)
            return content, "application/json", f"replay_{session_id}_{timestamp_slug}.json"

        elif fmt == "csv":
            output = io.StringIO()
            headers = [
                "frame_index",
                "t_seconds",
                "timestamp",
                "action",
                "resulting_replicas",
                "policy_name",
                "cpu_percent",
                "memory_percent",
                "http_rps",
                "cooldown_remaining_sec",
                "historical_action",
                "diverged",
                "explanation",
            ]
            writer = csv.DictWriter(output, fieldnames=headers, extrasaction="ignore")
            writer.writeheader()

            # Map traces by frame_index for quick lookup
            trace_map = {t.get("frame_index"): t for t in traces if "frame_index" in t}

            for idx, frame in enumerate(frames):
                tr = trace_map.get(idx, {})
                metrics = frame.get("metrics") or {}

                # Safely extract metrics
                cpu = ""
                mem = ""
                rps = ""
                if "cpu_utilization_percent" in metrics:
                    cpu = metrics["cpu_utilization_percent"].get("value", "")
                if "memory_utilization_percent" in metrics:
                    mem = metrics["memory_utilization_percent"].get("value", "")
                if "http_requests_per_second" in metrics:
                    rps = metrics["http_requests_per_second"].get("value", "")

                row = {
                    "frame_index": idx,
                    "t_seconds": frame.get("t", idx),
                    "timestamp": frame.get("timestamp", ""),
                    "action": tr.get("decision_type", "HOLD"),
                    "resulting_replicas": tr.get("resulting_replicas", frame.get("replicas", "")),
                    "policy_name": tr.get("policy_name", "Nominal"),
                    "cpu_percent": cpu,
                    "memory_percent": mem,
                    "http_rps": rps,
                    "cooldown_remaining_sec": tr.get("cooldown_remaining", 0.0),
                    "historical_action": frame.get("historical_action", ""),
                    "diverged": tr.get("diverged", False),
                    "explanation": tr.get("explanation", ""),
                }
                writer.writerow(row)

            return output.getvalue(), "text/csv", f"replay_{session_id}_{timestamp_slug}.csv"

        else:
            raise ValueError(f"Unsupported export format '{format}'. Supported formats: 'json', 'csv'.")

    @staticmethod
    def export_comparison(
        comparison_result: Dict[str, Any],
        format: str = "json",
    ) -> Tuple[str, str, str]:
        """
        Exports policy comparison side-by-side results as JSON or CSV.
        Returns: (content_string, mime_type, filename)
        """
        fmt = (format or "json").lower().strip()
        timestamp_slug = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        session_id = comparison_result.get("session_id", "comparison")

        if fmt == "json":
            payload = {
                "export_metadata": {
                    "export_type": "POLICY_EVALUATION_COMPARISON",
                    "session_id": session_id,
                    "exported_at": datetime.now(timezone.utc).isoformat(),
                    "summary_verdict": comparison_result.get("summary_verdict", ""),
                    "total_frames_compared": comparison_result.get("total_frames_compared", 0),
                    "differences_count": comparison_result.get("deltas", {}).get("differences_count", 0),
                },
                "comparison": comparison_result,
            }
            content = json.dumps(payload, indent=2, default=str)
            return content, "application/json", f"policy_comparison_{session_id}_{timestamp_slug}.json"

        elif fmt == "csv":
            output = io.StringIO()
            headers = [
                "frame_index",
                "t_seconds",
                "timestamp",
                "baseline_action",
                "candidate_action",
                "baseline_policy",
                "candidate_policy",
                "baseline_replicas",
                "candidate_replicas",
                "action_diverged",
                "replicas_diverged",
                "difference_explanation",
            ]
            writer = csv.DictWriter(output, fieldnames=headers, extrasaction="ignore")
            writer.writeheader()

            differences = comparison_result.get("differences", [])
            for diff in differences:
                row = {
                    "frame_index": diff.get("frame_index", ""),
                    "t_seconds": diff.get("t", ""),
                    "timestamp": diff.get("timestamp", ""),
                    "baseline_action": diff.get("baseline_action", ""),
                    "candidate_action": diff.get("candidate_action", ""),
                    "baseline_policy": diff.get("baseline_policy", ""),
                    "candidate_policy": diff.get("candidate_policy", ""),
                    "baseline_replicas": diff.get("baseline_replicas", ""),
                    "candidate_replicas": diff.get("candidate_replicas", ""),
                    "action_diverged": diff.get("action_diverged", False),
                    "replicas_diverged": diff.get("replicas_diverged", False),
                    "difference_explanation": diff.get("difference_explanation", ""),
                }
                writer.writerow(row)

            return output.getvalue(), "text/csv", f"policy_comparison_{session_id}_{timestamp_slug}.csv"

        else:
            raise ValueError(f"Unsupported export format '{format}'. Supported formats: 'json', 'csv'.")
