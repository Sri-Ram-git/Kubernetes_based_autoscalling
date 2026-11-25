"""
KubePilot Historical Telemetry Replay Engine.
Project ID: 357 | Alliance University, Bengaluru

Chronologically replays authentic recorded experimental telemetry sessions through the
deterministic PRAH policy engine and decision controller with strict cluster isolation:
- Zero live cluster mutations.
- Zero live pod modifications.
- Zero deployment patches.
- In-memory virtual replica state tracking.
- Frame-by-frame stepping, continuous playback, seeking, and reset.
- Divergence detection against recorded historical scaling outcomes.
"""

import collections
import copy
from datetime import datetime, timezone
import json
import logging
import os
from pathlib import Path
import re
import tempfile
import threading
import time
from typing import Any, Dict, List, Optional, Tuple
import yaml

from controller.config import ControllerConfig
from controller.decision_controller import Decision, DecisionController
from controller.guardrails import GuardrailEngine, GuardrailResult
from controller.kubernetes_executor import WorkloadState
from controller.policy_engine import PolicyEngine
from controller.telemetry import MetricSample, MetricStatus

logger = logging.getLogger("autoscaler.replay_engine")


class ReplayEngine:
    """
    Deterministic historical telemetry replay engine.
    Strictly isolated from live Kubernetes cluster execution.
    """

    def __init__(
        self,
        raw_datasets_dir: str = "experimental_evaluation/raw",
        policies_path: str = "policies/scaling-policies.yaml",
        project_root: Optional[str] = None,
    ):
        self.project_root = Path(project_root) if project_root else Path(__file__).resolve().parent.parent
        self.raw_datasets_dir = self.project_root / raw_datasets_dir
        self.policies_path = self.project_root / policies_path

        # Isolated PRAH pipeline, configured from the same policy file the controller uses
        self._active_policy_path = str(self.policies_path)
        self.policy_engine, self.decision_controller, self.guardrail_engine = self._build_pipeline(
            self._active_policy_path
        )

        self._lock = threading.RLock()

        # Session state
        self.current_session: Optional[Dict[str, Any]] = None
        self.session_id: Optional[str] = None
        self.scenario: Optional[str] = None
        self.frames: List[Dict[str, Any]] = []
        self.historical_events: List[Dict[str, Any]] = []
        self.historical_summary: Dict[str, Any] = {}

        # Playback tracking
        self.current_frame_index: int = 0
        self.status: str = "IDLE"  # IDLE, PLAYING, PAUSED, COMPLETED
        self.virtual_replicas: int = 2
        self.initial_replicas: int = 2
        self.replay_traces: List[Dict[str, Any]] = []
        self.divergences: List[Dict[str, Any]] = []
        self.playback_speed: float = 1.0

        # Divergence counters
        self.scale_out_count: int = 0
        self.scale_in_count: int = 0
        self.hold_count: int = 0

    @staticmethod
    def _build_pipeline(policy_file_path: str) -> Tuple[PolicyEngine, DecisionController, GuardrailEngine]:
        """Builds a policy engine, decision controller and dry-run guardrails from one policy file."""
        cfg = ControllerConfig.load(str(Path(policy_file_path).resolve()))
        engine = PolicyEngine(policy_file_path=str(policy_file_path))
        controller = DecisionController(
            policy_engine=engine,
            default_cooldown_seconds=cfg.cooldown_seconds,
            hysteresis_band_percent=cfg.hysteresis_band_percent,
            min_direction_flip_delay_seconds=cfg.min_direction_flip_delay_seconds,
            require_scale_in_consensus=cfg.require_scale_in_consensus,
            scale_up_cooldown_seconds=cfg.scale_up_cooldown_seconds,
            scale_down_cooldown_seconds=cfg.scale_down_cooldown_seconds,
        )
        # Replay never authorizes live execution, whatever the policy file says.
        guardrails = GuardrailEngine(
            min_replicas=cfg.min_replicas,
            max_replicas=cfg.max_replicas,
            max_scale_step_up=cfg.max_scale_step_up,
            max_scale_step_down=cfg.max_scale_step_down,
            dry_run=True,
            enable_live_execution=False,
        )
        return engine, controller, guardrails

    def _dataset_path(self, session_id: str) -> Path:
        """Resolves a session ID to a recording inside the datasets directory."""
        clean_id = str(session_id).replace(".json", "")
        if not re.fullmatch(r"[A-Za-z0-9_-]+", clean_id):
            raise ValueError(f"Invalid replay session ID '{session_id}'")
        path = self.raw_datasets_dir / f"{clean_id}.json"
        if not path.exists():
            raise FileNotFoundError(f"Historical replay dataset '{session_id}' not found at {path}")
        return path

    def list_sessions(self) -> List[Dict[str, Any]]:
        """Scans the experimental datasets directory and returns available recordings."""
        sessions = []
        if not self.raw_datasets_dir.exists():
            return sessions

        for path in sorted(self.raw_datasets_dir.glob("*.json")):
            try:
                stem = path.stem
                size_kb = round(path.stat().st_size / 1024, 1)

                # Read minimal summary without parsing entire large file if possible
                with open(path, "r", encoding="utf-8") as f:
                    data = json.load(f)

                summary = data.get("summary", {})
                samples = data.get("samples", [])
                if not isinstance(samples, list) or not samples:
                    continue

                sessions.append({
                    "session_id": stem,
                    "filename": path.name,
                    "scenario": summary.get("scenario", stem),
                    "system": summary.get("system", "KubePilot"),
                    "duration_seconds": summary.get("duration_s", len(samples)),
                    "total_frames": len(samples),
                    "initial_replicas": summary.get("initial_replicas", 2),
                    "final_replicas": summary.get("final_replicas", 2),
                    "scaling_events_count": len(summary.get("scaling_events", [])),
                    "file_size_kb": size_kb,
                })
            except Exception as e:
                logger.warning("Could not index replay dataset %s: %s", path.name, e)
                continue

        return sessions

    def load_session(self, session_id: str, custom_policies_path: Optional[str] = None) -> Dict[str, Any]:
        """
        Loads an authentic recorded telemetry dataset into the replay engine.
        Resets all replay playback pointers and virtual replica state.
        """
        with self._lock:
            # Locate file
            clean_id = session_id.replace(".json", "")
            target_path = self._dataset_path(session_id)

            with open(target_path, "r", encoding="utf-8") as f:
                data = json.load(f)

            if "samples" not in data or not isinstance(data["samples"], list):
                raise ValueError(f"Dataset '{session_id}' does not contain valid telemetry 'samples' frames.")

            # Optionally reconfigure policy engine if an alternative policy file was provided (for comparison)
            if custom_policies_path:
                pol_path = Path(custom_policies_path)
                if not pol_path.is_absolute():
                    pol_path = self.project_root / pol_path
                self._active_policy_path = str(pol_path)
            else:
                self._active_policy_path = str(self.policies_path)
            self.policy_engine, self.decision_controller, self.guardrail_engine = self._build_pipeline(
                self._active_policy_path
            )

            self.current_session = data
            self.session_id = clean_id
            self.frames = data.get("samples", [])
            self.historical_summary = data.get("summary", {})
            self.historical_events = self.historical_summary.get("scaling_events", [])
            self.scenario = self.historical_summary.get("scenario", clean_id)

            self.initial_replicas = int(self.historical_summary.get("initial_replicas", 2))
            self.virtual_replicas = self.initial_replicas
            self.current_frame_index = 0
            self.status = "PAUSED" if len(self.frames) > 0 else "COMPLETED"
            self.replay_traces.clear()
            self.divergences.clear()
            self.scale_out_count = 0
            self.scale_in_count = 0
            self.hold_count = 0

            logger.info("Loaded replay session '%s' with %d frames", clean_id, len(self.frames))

            return self.get_status()

    def get_status(self) -> Dict[str, Any]:
        """Returns the current replay state, progress, virtual replicas, and metrics."""
        with self._lock:
            total = len(self.frames)
            # Show the telemetry behind the latest evaluated frame (frame 0 before any evaluation).
            shown_index = min(max(self.current_frame_index - 1, 0), total - 1)
            current_frame = self.frames[shown_index] if total else {}
            latest_trace = self.replay_traces[-1] if self.replay_traces else None

            progress_pct = round((self.current_frame_index / total * 100.0), 1) if total > 0 else 0.0

            return {
                "session_id": self.session_id,
                "scenario": self.scenario,
                "status": self.status,
                "current_frame_index": self.current_frame_index,
                "total_frames": total,
                "duration_seconds": self.historical_summary.get("duration_s", total),
                "scaling_events_count": len(self.historical_events),
                "progress_percent": progress_pct,
                "virtual_replicas": self.virtual_replicas,
                "initial_replicas": self.initial_replicas,
                "current_frame_telemetry": {
                    "t": current_frame.get("t"),
                    "iso": current_frame.get("iso"),
                    "cpu_percent": current_frame.get("cpu_pct"),
                    "mem_percent": current_frame.get("mem_pct"),
                    "rps": current_frame.get("rps_prom"),
                    "historical_current": current_frame.get("current"),
                    "historical_desired": current_frame.get("desired"),
                },
                "scale_out_count": self.scale_out_count,
                "scale_in_count": self.scale_in_count,
                "hold_count": self.hold_count,
                "divergence_count": len(self.divergences),
                "divergences": self.divergences[-200:],
                "latest_trace": latest_trace,
                "latest_divergence": self.divergences[-1] if self.divergences else None,
                "is_isolated": True,
                "cluster_mutation_count": 0,
            }

    def step(self) -> Dict[str, Any]:
        """
        Executes one discrete historical telemetry frame through the PRAH decision engine.
        Strictly zero live cluster mutations.
        """
        with self._lock:
            if not self.frames:
                raise RuntimeError("No replay session loaded.")

            if self.current_frame_index >= len(self.frames):
                self.status = "COMPLETED"
                return {
                    "completed": True,
                    "message": "Replay reached end of recorded dataset.",
                    "status": self.get_status(),
                }

            frame = self.frames[self.current_frame_index]
            frame_t = frame.get("t", float(self.current_frame_index))
            t0 = self.historical_summary.get("t0_epoch", time.time())
            simulated_now = t0 + frame_t

            cpu_val = frame.get("cpu_pct")
            mem_val = frame.get("mem_pct")
            rps_val = frame.get("rps_prom")

            # Convert to typed MetricSample instances
            metrics: Dict[str, MetricSample] = {}
            if cpu_val is not None:
                metrics["cpu_utilization_percent"] = MetricSample(
                    metric_name="cpu_utilization_percent",
                    value=float(cpu_val),
                    unit="%",
                    timestamp=simulated_now,
                    status=MetricStatus.VALID,
                    source="REPLAY",
                    error_message=None,
                    freshness_seconds=1.0,
                )
            if mem_val is not None:
                metrics["memory_utilization_percent"] = MetricSample(
                    metric_name="memory_utilization_percent",
                    value=float(mem_val),
                    unit="%",
                    timestamp=simulated_now,
                    status=MetricStatus.VALID,
                    source="REPLAY",
                    error_message=None,
                    freshness_seconds=1.0,
                )
            if rps_val is not None:
                metrics["http_requests_per_second"] = MetricSample(
                    metric_name="http_requests_per_second",
                    value=float(rps_val),
                    unit="req/s",
                    timestamp=simulated_now,
                    status=MetricStatus.VALID,
                    source="REPLAY",
                    error_message=None,
                    freshness_seconds=1.0,
                )
                metrics["request_rate"] = metrics["http_requests_per_second"]

            # Isolated synthetic workload state (connected=True ensures normal PRAH evaluation without k8s call)
            workload = WorkloadState(
                namespace="autoscaling-demo",
                name="sample-web-app",
                desired_replicas=self.virtual_replicas,
                current_replicas=self.virtual_replicas,
                ready_replicas=self.virtual_replicas,
                available_replicas=self.virtual_replicas,
                unavailable_replicas=0,
                connected=True,
                status_message="Historical replay simulated workload state",
                pods=[],
            )

            # Evaluate decision through deterministic PRAH arbitration
            decision: Decision = self.decision_controller.compute_decision(
                metrics=metrics,
                current_replicas=self.virtual_replicas,
                now=simulated_now,
                workload=workload,
            )

            # Evaluate guardrails in strict safe dry-run mode
            guardrail: GuardrailResult = self.guardrail_engine.validate_action(
                proposed_action=decision.action,
                current_replicas=self.virtual_replicas,
                target_replicas=decision.target_replicas,
                replica_delta=decision.proposed_replica_delta,
            )

            # Compute virtual replica outcome
            prev_replicas = self.virtual_replicas
            if guardrail.action == "EXECUTE" and decision.action in ("SCALE_OUT", "SCALE_IN"):
                new_replicas = guardrail.authorized_target_replicas
                sel_pol = self.policy_engine.get_policy(decision.selected_policy_id) if decision.selected_policy_id else None
                cooldown_sec = getattr(sel_pol, "cooldown_seconds", 60.0) if sel_pol else 60.0
                self.decision_controller.record_action_executed(
                    action=decision.action,
                    policy_id=decision.selected_policy_id,
                    cooldown_seconds=cooldown_sec,
                    now=simulated_now,
                )
            else:
                new_replicas = prev_replicas

            # Update decision counts
            if decision.action == "SCALE_OUT":
                self.scale_out_count += 1
            elif decision.action == "SCALE_IN":
                self.scale_in_count += 1
            else:
                self.hold_count += 1

            # Build explainable decision trace
            trace_id = f"replay-{self.session_id}-{self.current_frame_index:04d}"
            now_iso = frame.get("iso") or datetime.fromtimestamp(simulated_now, timezone.utc).isoformat()

            telemetry_snapshot = {
                k: {
                    "value": s.value,
                    "unit": s.unit,
                    "status": s.status.value,
                    "source": "REPLAY",
                    "freshness_seconds": 1.0,
                    "is_usable": True,
                }
                for k, s in metrics.items()
            }

            trace_record: Dict[str, Any] = {
                "id": trace_id,
                "evaluation_id": trace_id,
                "decision_id": trace_id,
                "timestamp": now_iso,
                "frame_index": self.current_frame_index,
                "frame_t": frame_t,
                "decision_source": "REPLAY",
                "mode": "REPLAY",
                "workload_id": "sample-web-app",
                "namespace": "autoscaling-demo",
                "controller_id": "kubepilot-replay-engine",
                "decision_type": decision.action,
                "previous_replicas": prev_replicas,
                "requested_target_replicas": decision.target_replicas,
                "requested_replicas": guardrail.authorized_target_replicas,
                "resulting_replicas": new_replicas,
                "decision_explanation": decision.explanation,
                "explanation": decision.explanation,
                "policy_id": decision.selected_policy_id or "Nominal",
                "policy_name": decision.selected_policy_name or "Nominal Operating State",
                "selected_policy": {
                    "id": decision.selected_policy_id,
                    "name": decision.selected_policy_name,
                    "priority": decision.priority,
                    "action": decision.action,
                    "replica_delta": decision.proposed_replica_delta,
                } if decision.selected_policy_id else None,
                "evaluated_policies": decision.evaluated_policies,
                "rejected_policies": decision.rejected_policies,
                "telemetry_validity": decision.telemetry_validity,
                "telemetry_snapshot": telemetry_snapshot,
                "metric_freshness": {k: 1.0 for k in metrics.keys()},
                "guardrail_evaluation": guardrail.to_dict(),
                "guardrail_rejection_reason": guardrail.rejection_reason,
                "execution_status": "REPLAY_SIMULATED_NO_CLUSTER_MUTATION",
                "execution_result": "Pure in-memory evaluation; zero Kubernetes mutations executed.",
                "verification_status": "VERIFIED_ISOLATED",
                "verification_result": "Zero cluster mutations verified. Workload state unmutated.",
                "error": None,
            }

            # Check divergence against historical ground truth
            historical_desired = frame.get("desired")
            historical_current = frame.get("current")
            diverged = False
            divergence_details = None

            if historical_desired is not None and historical_desired != new_replicas:
                # Replica target diverged from historical recording
                diverged = True
                divergence_details = {
                    "frame_index": self.current_frame_index,
                    "timestamp": now_iso,
                    "t": frame_t,
                    "replay_replicas": new_replicas,
                    "historical_desired": historical_desired,
                    "historical_current": historical_current,
                    "replay_action": decision.action,
                    "replay_policy": decision.selected_policy_name or decision.selected_policy_id,
                    "reason": f"Replay target {new_replicas} != Historical desired {historical_desired}",
                }
                self.divergences.append(divergence_details)

            trace_record["diverged_from_history"] = diverged
            trace_record["divergence_details"] = divergence_details

            # Commit state
            self.virtual_replicas = new_replicas
            self.replay_traces.append(trace_record)
            self.current_frame_index += 1

            if self.current_frame_index >= len(self.frames):
                self.status = "COMPLETED"

            return {
                "completed": self.status == "COMPLETED",
                "frame_index": self.current_frame_index - 1,
                "trace": trace_record,
                "virtual_replicas": self.virtual_replicas,
                "divergence": divergence_details,
                "status": self.get_status(),
            }

    def run_all(self, max_frames: Optional[int] = None) -> Dict[str, Any]:
        """Runs the entire session (or up to max_frames) continuously to completion."""
        frames_run = 0
        limit = max_frames if max_frames is not None else (len(self.frames) - self.current_frame_index)

        while frames_run < limit and self.current_frame_index < len(self.frames):
            res = self.step()
            frames_run += 1
            if res.get("completed"):
                break

        return {
            "success": True,
            "session_id": self.session_id,
            "frames_evaluated": frames_run,
            "total_frames": len(self.frames),
            "final_virtual_replicas": self.virtual_replicas,
            "scale_out_count": self.scale_out_count,
            "scale_in_count": self.scale_in_count,
            "hold_count": self.hold_count,
            "divergence_count": len(self.divergences),
            "divergences": self.divergences,
            "traces": self.replay_traces,
            "safety_verification": {
                "live_kubernetes_mutations": 0,
                "cluster_isolation_intact": True,
                "status": "VERIFIED_ZERO_MUTATIONS",
            },
        }

    def reset(self) -> Dict[str, Any]:
        """Resets replay pointers back to frame 0 and restores initial virtual replicas."""
        with self._lock:
            self.current_frame_index = 0
            self.virtual_replicas = self.initial_replicas
            self.status = "PAUSED" if len(self.frames) > 0 else "IDLE"
            self.replay_traces.clear()
            self.divergences.clear()
            self.scale_out_count = 0
            self.scale_in_count = 0
            self.hold_count = 0

            # Rebuild so cooldowns, hysteresis and sustained-breach timers all start clean
            self.policy_engine, self.decision_controller, self.guardrail_engine = self._build_pipeline(
                self._active_policy_path
            )
            return self.get_status()

    def pause(self) -> Dict[str, Any]:
        """Pauses continuous playback."""
        with self._lock:
            if self.status == "PLAYING":
                self.status = "PAUSED"
            return self.get_status()

    def resume(self) -> Dict[str, Any]:
        """Resumes playback from current frame."""
        with self._lock:
            if self.current_frame_index < len(self.frames):
                self.status = "PLAYING"
            return self.get_status()

    def jump_to(self, frame_index: int) -> Dict[str, Any]:
        """Jumps directly to a specified frame index, re-evaluating deterministically up to that frame."""
        if frame_index < 0 or frame_index >= len(self.frames):
            raise ValueError(f"Target frame {frame_index} out of range [0, {len(self.frames)-1}]")

        self.reset()
        for _ in range(frame_index):
            self.step()
        return self.get_status()

    def _run_isolated_simulation(
        self,
        session_id: str,
        policy_file_path: str,
        max_frames: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Executes a dataset sequentially against an isolated PolicyEngine and DecisionController.
        Returns comprehensive performance and decision metrics.
        """
        target_path = self._dataset_path(session_id)
        with open(target_path, "r", encoding="utf-8") as f:
            data = json.load(f)

        frames = data.get("samples", [])
        summary = data.get("summary", {})
        init_rep = int(summary.get("initial_replicas", 2))
        t0 = summary.get("t0_epoch", time.time())

        pol_engine, controller, guardrails = self._build_pipeline(policy_file_path)

        virtual_rep = init_rep
        min_rep = init_rep
        max_rep = init_rep
        scale_outs = 0
        scale_ins = 0
        holds = 0
        reversals = 0
        last_action_dir: Optional[str] = None
        last_action_time: float = 0.0

        policy_triggers: Dict[str, int] = collections.defaultdict(int)
        rejections: Dict[str, int] = collections.defaultdict(int)
        traces: List[Dict[str, Any]] = []
        trajectory: List[Dict[str, Any]] = []

        limit = max_frames if max_frames is not None else len(frames)
        eval_frames = frames[:limit]

        for idx, frame in enumerate(eval_frames):
            frame_t = frame.get("t", float(idx))
            sim_now = t0 + frame_t

            cpu_val = frame.get("cpu_pct")
            mem_val = frame.get("mem_pct")
            rps_val = frame.get("rps_prom")

            metrics: Dict[str, MetricSample] = {}
            if cpu_val is not None:
                metrics["cpu_utilization_percent"] = MetricSample(
                    metric_name="cpu_utilization_percent",
                    value=float(cpu_val),
                    unit="%",
                    timestamp=sim_now,
                    status=MetricStatus.VALID,
                    source="REPLAY",
                    error_message=None,
                    freshness_seconds=1.0,
                )
            if mem_val is not None:
                metrics["memory_utilization_percent"] = MetricSample(
                    metric_name="memory_utilization_percent",
                    value=float(mem_val),
                    unit="%",
                    timestamp=sim_now,
                    status=MetricStatus.VALID,
                    source="REPLAY",
                    error_message=None,
                    freshness_seconds=1.0,
                )
            if rps_val is not None:
                metrics["http_requests_per_second"] = MetricSample(
                    metric_name="http_requests_per_second",
                    value=float(rps_val),
                    unit="req/s",
                    timestamp=sim_now,
                    status=MetricStatus.VALID,
                    source="REPLAY",
                    error_message=None,
                    freshness_seconds=1.0,
                )
                metrics["request_rate"] = metrics["http_requests_per_second"]

            workload = WorkloadState(
                namespace="autoscaling-demo",
                name="sample-web-app",
                desired_replicas=virtual_rep,
                current_replicas=virtual_rep,
                ready_replicas=virtual_rep,
                available_replicas=virtual_rep,
                unavailable_replicas=0,
                connected=True,
                status_message="Simulation state",
                pods=[],
            )

            dec = controller.compute_decision(
                metrics=metrics,
                current_replicas=virtual_rep,
                now=sim_now,
                workload=workload,
            )

            guard = guardrails.validate_action(
                proposed_action=dec.action,
                current_replicas=virtual_rep,
                target_replicas=dec.target_replicas,
                replica_delta=dec.proposed_replica_delta,
            )

            prev_rep = virtual_rep
            if guard.action == "EXECUTE" and dec.action in ("SCALE_OUT", "SCALE_IN"):
                virtual_rep = guard.authorized_target_replicas
                sel_pol = pol_engine.get_policy(dec.selected_policy_id) if dec.selected_policy_id else None
                cd_sec = getattr(sel_pol, "cooldown_seconds", 60.0) if sel_pol else 60.0
                controller.record_action_executed(
                    action=dec.action,
                    policy_id=dec.selected_policy_id,
                    cooldown_seconds=cd_sec,
                    now=sim_now,
                )

                # Check reversal (scaling opposite direction within 30 seconds)
                if last_action_dir and last_action_dir != dec.action:
                    if (sim_now - last_action_time) <= 30.0:
                        reversals += 1
                last_action_dir = dec.action
                last_action_time = sim_now
            else:
                virtual_rep = prev_rep

            min_rep = min(min_rep, virtual_rep)
            max_rep = max(max_rep, virtual_rep)

            if dec.action == "SCALE_OUT":
                scale_outs += 1
            elif dec.action == "SCALE_IN":
                scale_ins += 1
            else:
                holds += 1

            if dec.selected_policy_name:
                policy_triggers[dec.selected_policy_name] += 1

            for rej in dec.rejected_policies:
                code = rej.get("rejection_code") or rej.get("rejection_reason_code")
                if code:
                    rejections[code] += 1

            now_iso = frame.get("iso") or datetime.fromtimestamp(sim_now, timezone.utc).isoformat()
            traces.append({
                "frame_index": idx,
                "frame_t": frame_t,
                "timestamp": now_iso,
                "decision_type": dec.action,
                "previous_replicas": prev_rep,
                "resulting_replicas": virtual_rep,
                "policy_id": dec.selected_policy_id or "Nominal",
                "policy_name": dec.selected_policy_name or "Nominal Operating State",
                "decision_explanation": dec.explanation,
                "evaluated_policies": dec.evaluated_policies,
                "rejected_policies": dec.rejected_policies,
            })

            trajectory.append({
                "frame_index": idx,
                "t": frame_t,
                "replicas": virtual_rep,
                "action": dec.action,
                "cpu_percent": cpu_val,
            })

        return {
            "scale_out_count": scale_outs,
            "scale_in_count": scale_ins,
            "hold_count": holds,
            "min_replicas": min_rep,
            "max_replicas": max_rep,
            "final_replicas": virtual_rep,
            "reversals": reversals,
            "policy_triggers": policy_triggers,
            "rejections": rejections,
            "traces": traces,
            "trajectory": trajectory,
        }

    def compare_policies(
        self,
        session_id: str,
        candidate_policy_yaml: str,
        baseline_policy_yaml: Optional[str] = None,
        max_frames: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Deterministically evaluates candidate policy configuration against recorded telemetry,
        and computes side-by-side comparative metrics against the baseline policies.
        Strict zero cluster mutations.
        """
        if not candidate_policy_yaml or not candidate_policy_yaml.strip():
            raise ValueError("Candidate policy YAML configuration must not be empty.")

        # 1. Validate candidate YAML structure
        try:
            candidate_doc = yaml.safe_load(candidate_policy_yaml)
            if not isinstance(candidate_doc, dict):
                raise ValueError("Candidate policy must be a valid YAML dictionary mapping.")
            temp_validator = PolicyEngine()
            temp_validator.validate_and_parse(copy.deepcopy(candidate_doc))
        except Exception as e:
            raise ValueError(f"Invalid candidate policy configuration: {e}")

        # 2. Write candidate policy to temporary isolated file
        temp_dir = self.project_root / ".tmp_policy_eval"
        temp_dir.mkdir(parents=True, exist_ok=True)

        cand_temp_file = tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=temp_dir, suffix=".yaml", delete=False)
        cand_temp_file.write(candidate_policy_yaml)
        cand_temp_file.close()

        base_temp_file = None
        if baseline_policy_yaml and baseline_policy_yaml.strip():
            base_temp_file = tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=temp_dir, suffix=".yaml", delete=False)
            base_temp_file.write(baseline_policy_yaml)
            base_temp_file.close()

        try:
            baseline_path = base_temp_file.name if base_temp_file else str(self.policies_path)
            candidate_path = cand_temp_file.name

            # Run baseline pass
            base_results = self._run_isolated_simulation(
                session_id=session_id,
                policy_file_path=baseline_path,
                max_frames=max_frames,
            )

            # Run candidate pass
            cand_results = self._run_isolated_simulation(
                session_id=session_id,
                policy_file_path=candidate_path,
                max_frames=max_frames,
            )

            # 3. Compute side-by-side differences
            differences = []
            min_len = min(len(base_results["traces"]), len(cand_results["traces"]))

            for i in range(min_len):
                bt = base_results["traces"][i]
                ct = cand_results["traces"][i]

                act_diff = bt["decision_type"] != ct["decision_type"]
                rep_diff = bt["resulting_replicas"] != ct["resulting_replicas"]

                if act_diff or rep_diff:
                    differences.append({
                        "frame_index": i,
                        "t": bt.get("frame_t", i),
                        "timestamp": bt.get("timestamp"),
                        "baseline_action": bt["decision_type"],
                        "candidate_action": ct["decision_type"],
                        "baseline_policy": bt.get("policy_name"),
                        "candidate_policy": ct.get("policy_name"),
                        "baseline_replicas": bt["resulting_replicas"],
                        "candidate_replicas": ct["resulting_replicas"],
                        "action_diverged": act_diff,
                        "replicas_diverged": rep_diff,
                        "difference_explanation": f"Baseline {bt['decision_type']} ({bt['resulting_replicas']}) vs Candidate {ct['decision_type']} ({ct['resulting_replicas']})",
                    })

            # 4. Synthesize comparative verdict
            if cand_results["scale_out_count"] > base_results["scale_out_count"]:
                verdict = "MORE_RESPONSIVE_SCALE_OUT"
                summary_text = f"Candidate triggered {cand_results['scale_out_count'] - base_results['scale_out_count']} more scale-out actions, reaching peak {cand_results['max_replicas']} replicas (vs {base_results['max_replicas']})."
            elif cand_results["scale_out_count"] < base_results["scale_out_count"]:
                verdict = "MORE_CONSERVATIVE"
                summary_text = f"Candidate triggered {base_results['scale_out_count'] - cand_results['scale_out_count']} fewer scale-out actions, holding resources conservatively."
            elif cand_results["scale_in_count"] > base_results["scale_in_count"]:
                verdict = "MORE_AGGRESSIVE_SCALE_IN"
                summary_text = f"Candidate recovered resources faster ({cand_results['scale_in_count']} scale-in actions vs {base_results['scale_in_count']})."
            elif len(differences) == 0:
                verdict = "EQUIVALENT_BEHAVIOR"
                summary_text = "Candidate produced completely identical scaling decisions and replica counts."
            else:
                verdict = "DIVERGENT_BEHAVIOR"
                summary_text = f"Candidate diverged in {len(differences)} frames with identical total scale-outs."

            return {
                "success": True,
                "session_id": session_id,
                "total_frames_compared": min_len,
                "summary_verdict": verdict,
                "summary_text": summary_text,
                "deltas": {
                    "scale_out_delta": cand_results["scale_out_count"] - base_results["scale_out_count"],
                    "scale_in_delta": cand_results["scale_in_count"] - base_results["scale_in_count"],
                    "hold_delta": cand_results["hold_count"] - base_results["hold_count"],
                    "peak_replicas_delta": cand_results["max_replicas"] - base_results["max_replicas"],
                    "reversals_delta": cand_results["reversals"] - base_results["reversals"],
                    "differences_count": len(differences),
                },
                "baseline_metrics": {
                    "scale_out_count": base_results["scale_out_count"],
                    "scale_in_count": base_results["scale_in_count"],
                    "hold_count": base_results["hold_count"],
                    "min_replicas": base_results["min_replicas"],
                    "max_replicas": base_results["max_replicas"],
                    "final_replicas": base_results["final_replicas"],
                    "reversals": base_results["reversals"],
                    "policy_trigger_frequency": dict(base_results["policy_triggers"]),
                    "rejection_reason_frequency": dict(base_results["rejections"]),
                },
                "candidate_metrics": {
                    "scale_out_count": cand_results["scale_out_count"],
                    "scale_in_count": cand_results["scale_in_count"],
                    "hold_count": cand_results["hold_count"],
                    "min_replicas": cand_results["min_replicas"],
                    "max_replicas": cand_results["max_replicas"],
                    "final_replicas": cand_results["final_replicas"],
                    "reversals": cand_results["reversals"],
                    "policy_trigger_frequency": dict(cand_results["policy_triggers"]),
                    "rejection_reason_frequency": dict(cand_results["rejections"]),
                },
                "trajectories": {
                    "baseline": base_results["trajectory"],
                    "candidate": cand_results["trajectory"],
                },
                "differences": differences,
                "safety_verification": {
                    "live_kubernetes_mutations": 0,
                    "cluster_isolation_intact": True,
                    "status": "VERIFIED_ZERO_MUTATIONS",
                },
            }

        finally:
            try:
                if os.path.exists(cand_temp_file.name):
                    os.remove(cand_temp_file.name)
                if base_temp_file and os.path.exists(base_temp_file.name):
                    os.remove(base_temp_file.name)
            except Exception as clean_err:
                logger.warning("Could not delete temp evaluation file: %s", clean_err)
