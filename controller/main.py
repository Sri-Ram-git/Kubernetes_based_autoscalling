"""
Main Controller Lifecycle Coordinator.
Project ID: 357 | Alliance University, Bengaluru
Algorithm: PRAH (Priority-based Rule Arbitration with Hysteresis)

Coordinates telemetry, rule evaluation, PRAH decision-making, guardrails,
Kubernetes execution, and audit logging in an explainable, deterministic loop.
"""

import argparse
import json
import logging
import os
from pathlib import Path
import signal
import sys
import threading
import time
from datetime import datetime, timezone

# Ensure project root is in sys.path when invoked directly as a script
project_root = str(Path(__file__).resolve().parent.parent)
if project_root not in sys.path:
    sys.path.insert(0, project_root)

from typing import Any, Dict, Optional, Tuple

from controller.config import ControllerConfig
from controller.decision_controller import Decision, DecisionController
from controller.decision_logger import DecisionLogger
from controller.guardrails import GuardrailEngine, GuardrailResult
from controller.kubernetes_executor import ExecutionResult, KubernetesExecutor, WorkloadState
from controller.metrics import ControllerMetrics
from controller.policy_engine import PolicyEngine
from controller.shadow import ShadowEvaluator
from controller.strategy_coordinator import StrategyCoordinator
from controller.experiment_runner import ExperimentManager
from controller.telemetry import (
    MetricSample,
    MetricStatus,
    PrometheusTelemetryProvider,
    SimulatedTelemetryProvider,
    build_metric_queries,
)

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] [%(name)s] %(message)s",
    datefmt="%Y-%m-%dT%H:%M:%S",
)
logger = logging.getLogger("autoscaler.main")


class AutoscalingController:
    """Central orchestrator for the Kubernetes-Based Auto-Scaling Framework."""

    def __init__(self, config: Optional[ControllerConfig] = None):
        self.config = config or ControllerConfig.load()
        self._stop_event = threading.Event()
        self._cycle_lock = threading.Lock()

        # Initialize core components
        self.policy_engine = PolicyEngine(self.config.policies_path)
        self.decision_controller = DecisionController(
            policy_engine=self.policy_engine,
            default_cooldown_seconds=self.config.cooldown_seconds,
            hysteresis_band_percent=self.config.hysteresis_band_percent,
            min_direction_flip_delay_seconds=self.config.min_direction_flip_delay_seconds,
            require_scale_in_consensus=self.config.require_scale_in_consensus,
            scale_up_cooldown_seconds=self.config.scale_up_cooldown_seconds,
            scale_down_cooldown_seconds=self.config.scale_down_cooldown_seconds,
        )
        self.guardrail_engine = GuardrailEngine(
            min_replicas=self.config.min_replicas,
            max_replicas=self.config.max_replicas,
            max_scale_step_up=self.config.max_scale_step_up,
            max_scale_step_down=self.config.max_scale_step_down,
            dry_run=self.config.dry_run,
            enable_live_execution=self.config.enable_live_execution,
        )
        self.executor = KubernetesExecutor(
            namespace=self.config.target_namespace,
            deployment_name=self.config.target_deployment,
            kubeconfig_path=self.config.kubeconfig_path,
            verification_timeout_seconds=self.config.verification_timeout_seconds,
            rollout_verification_deadline_seconds=self.config.rollout_verification_deadline_seconds,
        )
        self.shadow_mode: bool = self.config.shadow_mode
        self.strategy_coordinator = StrategyCoordinator(
            executor=self.executor,
            guardrail_engine=self.guardrail_engine,
            shadow_mode=self.shadow_mode,
        )
        self.decision_logger = DecisionLogger(log_file_path=self.config.log_file_path)
        self.metrics = ControllerMetrics()

        # Shadow Mode Evaluator (keeps simulated cooldown & hysteresis strictly separate from live state)
        self.shadow_evaluator = ShadowEvaluator(
            policy_engine=self.policy_engine,
            guardrail_engine=self.guardrail_engine,
            strategy_coordinator=self.strategy_coordinator,
            default_cooldown_seconds=self.config.cooldown_seconds,
            hysteresis_band_percent=self.config.hysteresis_band_percent,
            min_direction_flip_delay_seconds=self.config.min_direction_flip_delay_seconds,
            require_scale_in_consensus=self.config.require_scale_in_consensus,
            scale_up_cooldown_seconds=self.config.scale_up_cooldown_seconds,
            scale_down_cooldown_seconds=self.config.scale_down_cooldown_seconds,
        )
        self.latest_shadow_comparison: Optional[Dict[str, Any]] = None

        # Telemetry provider setup
        self.prometheus_provider = PrometheusTelemetryProvider(
            prometheus_url=self.config.prometheus_url,
            staleness_threshold_seconds=self.config.metric_staleness_seconds,
        )
        self.simulated_provider = SimulatedTelemetryProvider()

        # Cache latest cycle snapshot for dashboard
        self.latest_telemetry: Dict[str, MetricSample] = {}
        self.latest_decision: Optional[Decision] = None
        self.latest_guardrail: Optional[GuardrailResult] = None
        self.latest_execution: Optional[ExecutionResult] = None
        self.latest_workload_state: Optional[WorkloadState] = None
        self.latest_record: Optional[Dict[str, Any]] = None
        self.latest_cycle_time: Optional[float] = None
        self.controller_id = "prah-controller-v1"
        self.experiment_manager = ExperimentManager(self)

        # Track policy file modification time for dynamic reloads
        self._last_policies_mtime: float = 0.0
        try:
            p_init = Path(self.config.policies_path)
            if p_init.exists():
                self._last_policies_mtime = p_init.stat().st_mtime
        except Exception:
            pass

    def set_live_execution(self, enabled: bool) -> None:
        """Enables or disables live execution safely."""
        self.config.enable_live_execution = enabled
        self.config.dry_run = not enabled
        if enabled:
            self.set_shadow_mode(False)
        self.guardrail_engine.set_live_execution(enabled)
        logger.warning(
            "OPERATIONAL MODE CHANGED: Live Execution = %s | Dry Run = %s",
            self.config.enable_live_execution,
            self.config.dry_run,
        )

    def set_shadow_mode(self, enabled: bool) -> None:
        """
        Enables or disables shadow mode safely.
        When shadow mode is enabled, KubePilot evaluates scaling policies in passive mode
        without executing scaling changes while Native HPA manages scaling.
        """
        self.shadow_mode = enabled
        self.config.shadow_mode = enabled
        self.strategy_coordinator.shadow_mode = enabled
        if enabled:
            self.set_live_execution(False)
            logger.info("SHADOW MODE ENABLED: KubePilot is now passively observing without mutating the cluster.")
        else:
            logger.info("SHADOW MODE DISABLED.")

    def reload_policies(self, path: Optional[str] = None) -> None:
        """Safely reload policies from disk and update target workload."""
        target_path = path or self.config.policies_path
        self.policy_engine.load_from_yaml(target_path)
        if self.policy_engine.target_workload:
            ns = self.policy_engine.target_workload.get("namespace")
            name = self.policy_engine.target_workload.get("name")
            if ns:
                self.config.target_namespace = ns
                self.executor.namespace = ns
            if name:
                self.config.target_deployment = name
                self.executor.deployment_name = name
        logger.info("Policies successfully reloaded from %s", target_path)

    def fetch_current_telemetry(self) -> Dict[str, MetricSample]:
        """Collects telemetry from Prometheus, falling back to simulated source if requested/offline."""
        cpu_request = self.executor.get_pod_cpu_request_cores()
        if cpu_request is None:
            cpu_request = self.config.default_pod_cpu_request_cores
            if not getattr(self, "_warned_cpu_request", False):
                logger.warning(
                    "Could not read CPU request from Deployment; using configured default %.3f cores",
                    cpu_request,
                )
                self._warned_cpu_request = True
        mem_limit = (self.executor.get_pod_memory_limit_bytes()
                     if hasattr(self.executor, "get_pod_memory_limit_bytes") else None)
        queries = build_metric_queries(
            self.config.target_namespace, self.config.target_deployment, pod_cpu_request_cores=cpu_request,
            pod_memory_limit_bytes=mem_limit,
        )
        metrics: Dict[str, MetricSample] = {}

        if self.config.simulation_mode:
            for metric_name, query in queries.items():
                metrics[metric_name] = self.simulated_provider.query_instant(query, metric_name)
            return metrics

        # Live query against Prometheus
        prom_ready, _ = self.prometheus_provider.check_connection()
        if not prom_ready:
            logger.debug("Prometheus connection unavailable at %s", self.config.prometheus_url)

        for metric_name, query in queries.items():
            sample = self.prometheus_provider.query_instant(query, metric_name)
            metrics[metric_name] = sample

        return metrics

    def run_single_cycle(self, now: Optional[float] = None, forced_metrics: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """
        Executes one full iteration of the auto-scaling pipeline.
        Thread-safe; can be called on schedule or triggered by dashboard.
        Supports optional forced_metrics injection for controlled live evaluation scenarios.
        """
        with self._cycle_lock:
            cycle_start_time = time.time()
            # Check for policy updates on disk (e.g. edited via dashboard or PVC)
            try:
                p_check = Path(self.config.policies_path)
                if p_check.exists():
                    current_mtime = p_check.stat().st_mtime
                    if current_mtime > self._last_policies_mtime:
                        if self._last_policies_mtime > 0.0:
                            logger.info("Policies file modified on disk (%s). Reloading active policies.", p_check)
                            self.reload_policies()
                        self._last_policies_mtime = current_mtime
            except Exception as e:
                logger.debug("Policy mtime check skipped: %s", e)

            # 1. Read current workload state from Kubernetes
            workload_state = self.executor.get_workload_state()
            self.latest_workload_state = workload_state
            current_replicas = workload_state.desired_replicas

            # Advance or resolve any pending rollout verification
            if hasattr(self.executor, "check_pending_verification"):
                try:
                    self.executor.check_pending_verification(workload_state, now=now)
                except Exception as e:
                    logger.debug("check_pending_verification failed: %s", e)

            if not workload_state.connected and not self.config.simulation_mode:
                logger.warning(
                    "Kubernetes API is disconnected. True workload state cannot be read; "
                    "suspending scaling to maintain cluster stability."
                )

            # 2. Collect & validate telemetry
            if forced_metrics is not None:
                metrics = {}
                cycle_time = now if now is not None else time.time()
                for m_name, m_val in forced_metrics.items():
                    if isinstance(m_val, MetricSample):
                        metrics[m_name] = m_val
                    elif isinstance(m_val, dict):
                        metrics[m_name] = MetricSample(
                            metric_name=m_name,
                            value=m_val.get("value"),
                            timestamp=cycle_time,
                            status=MetricStatus(m_val.get("status", "VALID")),
                            source=m_val.get("source", "forced"),
                        )
                    else:
                        metrics[m_name] = MetricSample(
                            metric_name=m_name,
                            value=float(m_val),
                            timestamp=cycle_time,
                            status=MetricStatus.VALID,
                            source="forced",
                        )
            else:
                metrics = self.fetch_current_telemetry()
            self.latest_telemetry = metrics

            if self.shadow_mode:
                # 3-5 (Shadow Mode): Evaluate policies via isolated shadow evaluator without cluster mutation
                hpa_state = self.strategy_coordinator.get_hpa_state()
                shadow_res = self.shadow_evaluator.evaluate_cycle(
                    metrics=metrics,
                    workload_state=workload_state,
                    hpa_state=hpa_state,
                    now=now,
                )
                self.latest_shadow_comparison = shadow_res
                decision = shadow_res["decision"]
                guardrail_res = shadow_res["guardrail"]
                exec_res = shadow_res["execution"]
                self.latest_decision = decision
                self.latest_guardrail = guardrail_res
                self.latest_execution = exec_res
            else:
                # 3. Compute decision via PRAH
                decision = self.decision_controller.compute_decision(
                    metrics=metrics,
                    current_replicas=current_replicas,
                    now=now,
                    workload=workload_state,
                )
                self.latest_decision = decision

                # 4. Operational Guardrails and Execution
                guardrail_res, exec_res = self.strategy_coordinator.coordinate_and_execute(
                    proposed_action=decision.action,
                    current_replicas=current_replicas,
                    target_replicas=decision.target_replicas,
                    replica_delta=decision.proposed_replica_delta,
                )
                self.latest_guardrail = guardrail_res
                self.latest_execution = exec_res

                # 5. If action was executed, update cooldown in decision controller
                # Arm cooldown whenever the replica patch was applied, including rollout
                # verification timeouts/failures; otherwise the next cycle re-scales immediately.
                # CRITICAL: Dry-run must NEVER arm cooldown because no cluster mutation occurred.
                patch_applied = bool(getattr(exec_res, "patch_applied", False))
                is_dry_run = getattr(guardrail_res, "is_dry_run", True) or getattr(exec_res, "dry_run", True)
                if guardrail_res.action == "EXECUTE" and patch_applied and not is_dry_run:
                    # Use policy-specific cooldown if defined, or directional config, or default
                    cooldown_sec = (
                        self.config.scale_up_cooldown_seconds if decision.action == "SCALE_OUT"
                        else self.config.scale_down_cooldown_seconds
                    ) or self.config.cooldown_seconds
                    if decision.selected_policy_id:
                        matched_rule = (
                            self.policy_engine.get_policy(decision.selected_policy_id)
                            if hasattr(self.policy_engine, "get_policy")
                            else next((r for r in getattr(self.policy_engine, "rules", []) if getattr(r, "id", None) == decision.selected_policy_id), None)
                        )
                        if matched_rule and getattr(matched_rule, "cooldown_seconds", None):
                            cooldown_sec = matched_rule.cooldown_seconds

                    self.decision_controller.record_action_executed(
                        action=decision.action,
                        policy_id=decision.selected_policy_id,
                        cooldown_seconds=cooldown_sec,
                        now=now,
                    )

            # 6. Structured audit logging
            metrics_summary = {}
            for name, s in metrics.items():
                freshness_sec = round(s.freshness_seconds, 1) if s.freshness_seconds is not None else (
                    round((now or time.time()) - s.timestamp, 1) if s.timestamp else None
                )
                metrics_summary[name] = {
                    "value": s.value,
                    "status": s.status.value,
                    "source": s.source,
                    "freshness_seconds": freshness_sec,
                    "age_seconds": freshness_sec,
                    "unit": s.unit,
                    "is_usable": s.is_usable(),
                }
            shadow_comp = getattr(self, "latest_shadow_comparison", None)
            comp_data = shadow_comp.get("comparison") if isinstance(shadow_comp, dict) else None
            dec_source = (
                "SHADOW" if self.shadow_mode
                else ("SIMULATED" if self.config.simulation_mode or any(getattr(s, "source", "") in ("forced", "simulated") for s in metrics.values())
                      else "LIVE_CONTROLLER")
            )
            log_record = self.decision_logger.log_cycle(
                decision=decision.to_dict(),
                guardrail_result=guardrail_res.to_dict(),
                execution_result=exec_res.to_dict(),
                metrics=metrics_summary,
                error=exec_res.error or guardrail_res.rejection_reason,
                target_namespace=self.config.target_namespace,
                target_deployment=self.config.target_deployment,
                shadow_mode=self.shadow_mode,
                shadow_comparison=comp_data,
                decision_source=dec_source,
                controller_id=self.controller_id,
            )
            self.latest_record = log_record
            self.latest_cycle_time = time.time()

            logger.info(
                "Cycle Completed | Action: %s (Δ: %+d -> %d) | DryRun: %s | Replicas: %d | Guardrail: %s",
                decision.action,
                guardrail_res.replica_delta,
                guardrail_res.authorized_target_replicas,
                guardrail_res.is_dry_run,
                workload_state.desired_replicas,
                guardrail_res.action,
            )

            # 7. Record operational telemetry metrics
            cycle_duration = max(0.0, time.time() - cycle_start_time)
            try:
                self.metrics.record_cycle(
                    duration_seconds=cycle_duration,
                    decision=decision,
                    guardrail=guardrail_res,
                    execution=exec_res,
                    metrics=metrics,
                    executor=self.executor,
                    decision_controller=self.decision_controller,
                    now=now,
                )
            except Exception as e:
                logger.debug("Metric recording encountered an error: %s", e)

            return log_record

    @property
    def state_path(self) -> Path:
        """Heartbeat/state file shared with the dashboard (lives beside the audit log)."""
        return Path(self.config.log_file_path).parent / "controller_state.json"

    def publish_state(self) -> None:
        """
        Atomically publishes the autonomous loop's latest cycle so that a dashboard running
        in another process or pod reports what this controller really did.
        """
        if self.latest_decision is None or self.latest_cycle_time is None:
            return
        state = {
            "published_at": self.latest_cycle_time,
            "timestamp": datetime.fromtimestamp(self.latest_cycle_time, timezone.utc).isoformat(),
            "controller_id": self.controller_id,
            "interval_seconds": self.config.evaluation_interval_seconds,
            "dry_run": self.config.dry_run,
            "enable_live_execution": self.config.enable_live_execution,
            "shadow_mode": self.shadow_mode,
            "simulation_mode": self.config.simulation_mode,
            "target": f"{self.config.target_namespace}/{self.config.target_deployment}",
            "decision_id": (self.latest_record or {}).get("decision_id"),
            "decision": self.latest_decision.to_dict(),
            "guardrail": self.latest_guardrail.to_dict() if self.latest_guardrail else None,
            "execution": self.latest_execution.to_dict() if self.latest_execution else None,
            "policy_evaluations": [e.to_dict() for e in self.policy_engine.latest_evaluations],
        }
        tmp = self.state_path.with_suffix(".json.tmp")
        try:
            tmp.write_text(json.dumps(state), encoding="utf-8")
            os.replace(tmp, self.state_path)
        except (OSError, TypeError, ValueError) as e:
            logger.warning("Could not publish controller state to %s: %s", self.state_path, e)

    def read_published_state(self) -> Optional[Dict[str, Any]]:
        """
        Returns the autonomous controller's last published state with its age and a
        liveness verdict, or None when no controller has ever published.
        """
        try:
            state = json.loads(self.state_path.read_text(encoding="utf-8"))
            age = max(0.0, time.time() - float(state["published_at"]))
        except (OSError, ValueError, KeyError, TypeError):
            return None
        # A live loop publishes every interval; allow for slow cycles and rollout verification.
        stale_after = float(state.get("interval_seconds") or 10.0) * 3 + 30.0
        state["age_seconds"] = round(age, 1)
        state["running"] = age <= stale_after
        return state

    def start_loop(self) -> None:
        """Starts the autonomous evaluation loop until stopped."""
        logger.info(
            "Starting PRAH Autoscaling Controller loop for %s/%s (Interval: %.1fs)",
            self.config.target_namespace,
            self.config.target_deployment,
            self.config.evaluation_interval_seconds,
        )
        self._stop_event.clear()

        while not self._stop_event.is_set():
            try:
                # Recover automatically after an API outage or cluster restart.
                if not self.executor._connected:
                    self.executor.is_connected()
                self.run_single_cycle()
                self.publish_state()
            except Exception as e:
                logger.exception("Unexpected error during controller cycle: %s", e)

            self._stop_event.wait(timeout=self.config.evaluation_interval_seconds)

        logger.info("Autoscaling Controller loop stopped gracefully.")

    def stop(self) -> None:
        """Signals controller loop to stop."""
        self._stop_event.set()


def main():
    parser = argparse.ArgumentParser(description="Kubernetes Auto-Scaling Framework Controller (Project 357)")
    parser.add_argument("--config", "-c", type=str, default=None, help="Path to scaling-policies.yaml")
    parser.add_argument("--dry-run", action="store_true", default=None, help="Force dry-run mode")
    parser.add_argument("--live", action="store_true", default=False, help="Enable live execution")
    parser.add_argument("--simulate", action="store_true", default=False, help="Use simulated metrics")
    parser.add_argument("--once", action="store_true", default=False, help="Run single evaluation cycle and exit")
    args = parser.parse_args()

    cfg = ControllerConfig.load(args.config)
    if args.dry_run is not None:
        cfg.dry_run = args.dry_run
    if args.live:
        cfg.enable_live_execution = True
        cfg.dry_run = False
    if args.simulate:
        cfg.simulation_mode = True
    if cfg.simulation_mode and cfg.is_live_execution_permitted():
        parser.error("Simulated telemetry must never drive live cluster mutations.")

    controller = AutoscalingController(config=cfg)

    # Clean signal handling
    def sig_handler(signum, frame):
        logger.info("Signal %s received. Initiating graceful shutdown...", signum)
        controller.stop()
        sys.exit(0)

    signal.signal(signal.SIGINT, sig_handler)
    signal.signal(signal.SIGTERM, sig_handler)

    if args.once:
        logger.info("Running single evaluation cycle...")
        result = controller.run_single_cycle()
        print("\n=== Single Cycle Evaluation Record ===")
        import json
        print(json.dumps(result, indent=2))
    else:
        controller.start_loop()


if __name__ == "__main__":
    main()
