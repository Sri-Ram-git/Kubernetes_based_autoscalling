"""
Web Dashboard Server for Kubernetes Auto-Scaling Framework.
Project ID: 357 | Alliance University, Bengaluru

REST API-backed Dashboard providing live telemetry monitoring, PRAH decision inspection,
policy management, audit history, and operational safety controls.
"""

import copy
import json
import logging
import math
import os
from pathlib import Path
import re
import sys
import tempfile
import time
from functools import wraps
from typing import Any, Dict

# Ensure project root is in sys.path
project_root = str(Path(__file__).resolve().parent.parent)
if project_root not in sys.path:
    sys.path.insert(0, project_root)

from flask import Flask, Response, jsonify, render_template, request
import yaml

from controller.config import ControllerConfig
from controller.main import AutoscalingController
from controller.replay_engine import ReplayEngine
from controller.export_engine import ExportEngine
from controller.policy_engine import (
    PolicyEngine,
    PolicyValidationError,
    SUPPORTED_METRICS,
    SUPPORTED_OPERATORS,
    SUPPORTED_ACTIONS,
)
from controller.telemetry import MetricStatus, build_metric_queries

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] [%(name)s] %(message)s",
)
logger = logging.getLogger("autoscaler.dashboard")

BASE_DIR = Path(__file__).resolve().parent

app = Flask(
    __name__,
    template_folder=str(BASE_DIR / "templates"),
    static_folder=str(BASE_DIR / "static"),
    static_url_path="/static",
)
app.config["SECRET_KEY"] = os.getenv("SECRET_KEY", "autoscaling-dev-secret-key-357")
app.config["TEMPLATES_AUTO_RELOAD"] = True
app.config["SEND_FILE_MAX_AGE_DEFAULT"] = 0

# Global controller instance
controller_config = ControllerConfig.load()
controller = AutoscalingController(config=controller_config)
# Cycles run from this process are operator actions, distinct from the autonomous loop.
controller.controller_id = "kubepilot-dashboard"

# Isolated historical replay engine
replay_engine = ReplayEngine(project_root=project_root)





def require_dashboard_auth(f):
    """
    Lightweight authentication and mutation guard for dashboard endpoints.
    - Enforces DASHBOARD_READ_ONLY (rejects mutating requests with 403 Forbidden).
    - Enforces DASHBOARD_API_KEY if configured (requires X-API-Key or Authorization Bearer header).
    - Permissive when DASHBOARD_API_KEY is not set (preserves development & test compatibility).
    """
    @wraps(f)
    def decorated(*args, **kwargs):
        read_only = (
            os.getenv("DASHBOARD_READ_ONLY", "false").lower() in ("true", "1", "yes")
            or app.config.get("DASHBOARD_READ_ONLY", False)
        )
        if read_only:
            return jsonify({
                "error": "Dashboard is operating in read-only observer mode. Mutations are prohibited.",
                "status": 403,
            }), 403

        api_key = (os.getenv("DASHBOARD_API_KEY", "").strip() or app.config.get("DASHBOARD_API_KEY", "") or "").strip()
        if api_key:
            provided_key = request.headers.get("X-API-Key")
            if not provided_key:
                auth_header = request.headers.get("Authorization", "")
                if auth_header.startswith("Bearer "):
                    provided_key = auth_header[7:].strip()

            if not provided_key or provided_key != api_key:
                logger.warning("Unauthorized mutation attempt on %s from %s", request.path, request.remote_addr)
                return jsonify({
                    "error": "Unauthorized: valid API key required for mutating operations.",
                    "status": 401,
                }), 401

        return f(*args, **kwargs)
    return decorated


def _load_policy_document() -> Dict[str, Any]:
    """Read the active YAML document without exposing credentials or secrets."""
    with open(controller.config.policies_path, "r", encoding="utf-8") as handle:
        document = yaml.safe_load(handle) or {}
    if not isinstance(document, dict) or not isinstance(document.get("policies"), list):
        raise PolicyValidationError("Policy document must contain a 'policies' list")
    return document


def _persist_policy_document(document: Dict[str, Any]) -> None:
    """Validate first, then atomically persist and reload the active policy file."""
    candidate = PolicyEngine()
    candidate.validate_and_parse(copy.deepcopy(document))
    policy_path = Path(controller.config.policies_path)
    policy_path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=policy_path.parent,
                                     prefix=f".{policy_path.name}.", suffix=".tmp", delete=False) as handle:
        yaml.safe_dump(document, handle, sort_keys=False)
        temp_path = Path(handle.name)
    try:
        os.replace(temp_path, policy_path)
        controller.reload_policies()
        # Avoid duplicate mutating cycle when live execution is permitted;
        # the autonomous controller loop detects policy file updates and runs on its own schedule.
        if controller.config.dry_run or not controller.config.enable_live_execution:
            controller.run_single_cycle()
    except Exception:
        temp_path.unlink(missing_ok=True)
        raise


def _policy_input(data: Dict[str, Any], policy_id: str | None = None) -> Dict[str, Any]:
    """Normalize and strictly validate the policy payload while keeping the existing YAML schema."""
    if not isinstance(data, dict):
        raise PolicyValidationError("Policy payload must be a JSON object")
    if "enabled" in data and not isinstance(data["enabled"], bool):
        raise PolicyValidationError("Policy 'enabled' must be a boolean")
    required = ("name", "metric", "threshold", "action", "replica_delta", "priority")
    missing = [key for key in required if key not in data]
    op = data.get("operator") or data.get("operator_str")
    if not op:
        missing.append("operator")
    if missing:
        raise PolicyValidationError(f"Missing required policy fields: {', '.join(missing)}")

    p_id = str(policy_id or data.get("id") or "").strip()
    if not p_id:
        raise PolicyValidationError("Policy 'id' is required")
    if not re.match(r"^[A-Za-z0-9_-]+$", p_id):
        raise PolicyValidationError("Policy 'id' must contain only alphanumeric characters, underscores, and hyphens")

    name = str(data["name"]).strip()
    if not name:
        raise PolicyValidationError("Policy 'name' is required")

    metric = str(data["metric"]).strip()
    if metric not in SUPPORTED_METRICS:
        raise PolicyValidationError(f"Policy '{p_id}' references unsupported metric '{metric}'. Supported metrics: {sorted(list(SUPPORTED_METRICS))}")

    op_clean = str(op).strip()
    if op_clean not in SUPPORTED_OPERATORS:
        raise PolicyValidationError(f"Invalid operator '{op_clean}'. Supported operators: {sorted(list(SUPPORTED_OPERATORS.keys()))}")

    action = str(data["action"]).strip()
    if action not in SUPPORTED_ACTIONS:
        raise PolicyValidationError(f"Invalid action '{action}'. Supported actions: {sorted(list(SUPPORTED_ACTIONS))}")

    # Validate numeric threshold and ranges
    try:
        threshold_val = float(data["threshold"])
        if not math.isfinite(threshold_val) or threshold_val < 0.0:
            raise ValueError()
    except (ValueError, TypeError):
        raise PolicyValidationError("Threshold must be a non-negative finite numeric value")

    if "percent" in metric and (threshold_val < 0.0 or threshold_val > 100.0):
        raise PolicyValidationError("Percentage metric threshold must be between 0.0 and 100.0")

    try:
        priority_val = int(data["priority"])
        if priority_val <= 0:
            raise ValueError()
    except (ValueError, TypeError):
        raise PolicyValidationError("Priority must be a positive integer (> 0)")

    try:
        delta_val = int(data["replica_delta"])
    except (ValueError, TypeError):
        raise PolicyValidationError("replica_delta must be an integer")

    if action == "SCALE_OUT" and delta_val <= 0:
        raise PolicyValidationError(f"Policy '{p_id}': SCALE_OUT must have positive replica_delta (got {delta_val})")
    if action == "SCALE_IN" and delta_val >= 0:
        raise PolicyValidationError(f"Policy '{p_id}': SCALE_IN must have negative replica_delta (got {delta_val})")
    if action == "HOLD" and delta_val != 0:
        raise PolicyValidationError(f"Policy '{p_id}': HOLD must have replica_delta == 0 (got {delta_val})")

    try:
        duration_val = float(data.get("duration_seconds", 0))
        if duration_val < 0 or not math.isfinite(duration_val):
            raise ValueError()
    except (ValueError, TypeError):
        raise PolicyValidationError("duration_seconds must be a non-negative number")

    try:
        cooldown_val = float(data.get("cooldown_seconds", 60))
        if cooldown_val < 0 or not math.isfinite(cooldown_val):
            raise ValueError()
    except (ValueError, TypeError):
        raise PolicyValidationError("cooldown_seconds must be a non-negative number")

    return {
        "id": p_id,
        "name": name,
        "description": str(data.get("description", "")).strip(),
        "enabled": data.get("enabled", True),
        "priority": priority_val,
        "metric": metric,
        "operator": op_clean,
        "threshold": threshold_val,
        "duration_seconds": duration_val,
        "action": action,
        "replica_delta": delta_val,
        "cooldown_seconds": cooldown_val,
    }


def _latest_cycle() -> Dict[str, Any]:
    """Picks the newer of the autonomous controller cycle and this process's last cycle."""
    published = controller.read_published_state()
    local_time = controller.latest_cycle_time
    if published and (local_time is None or published["published_at"] >= local_time):
        return {
            "origin": "AUTONOMOUS_CONTROLLER",
            "controller_running": published["running"],
            "timestamp": published["timestamp"],
            "decision_id": published.get("decision_id"),
            "decision": published.get("decision"),
            "guardrail": published.get("guardrail"),
            "execution": published.get("execution"),
            "policy_evaluations": published.get("policy_evaluations", []),
        }

    decision = controller.latest_decision
    guardrail = controller.latest_guardrail
    execution = controller.latest_execution
    record = controller.latest_record or {}
    return {
        "origin": "DASHBOARD_EVALUATION" if decision else None,
        "controller_running": bool(published and published["running"]),
        "timestamp": record.get("last_evaluated_at") or record.get("timestamp"),
        "decision_id": record.get("decision_id"),
        "decision": decision.to_dict() if decision else None,
        "guardrail": guardrail.to_dict() if guardrail else None,
        "execution": execution.to_dict() if execution else None,
        "policy_evaluations": [e.to_dict() for e in controller.policy_engine.latest_evaluations],
    }


@app.route("/")
@app.route("/overview")
def overview_page():
    """Overview page for verified cluster and controller state."""
    return render_template("overview.html", current_page="overview", page_title="Cluster overview")


@app.route("/workloads")
def workloads_page():
    return render_template("workloads.html", current_page="workloads", page_title="Workloads")


@app.route("/telemetry")
def telemetry_page():
    return render_template("telemetry.html", current_page="telemetry", page_title="Telemetry")


@app.route("/policies")
def policies_page():
    return render_template("policies.html", current_page="policies", page_title="Scaling policies")


@app.route("/decisions")
def decisions_page():
    return render_template("decisions.html", current_page="decisions", page_title="Decision engine")


@app.route("/history")
def history_page():
    return render_template("history.html", current_page="history", page_title="Execution history")


@app.route("/replay")
def replay_page():
    """Historical telemetry replay and policy evaluation page."""
    return render_template("replay.html", current_page="replay", page_title="Historical Replay & Evaluation")


@app.route("/system-health")
def system_health_page():
    return render_template("system_health.html", current_page="system-health", page_title="System health")


@app.route("/product")
def product_page():
    """KubePilot product page: what it is, how it works, and how to operate the dashboard."""
    return render_template("product.html", current_page="product", page_title="Product")


@app.errorhandler(404)
def not_found(error):
    if request.path.startswith("/api/"):
        return jsonify({"error": "Not found"}), 404
    try:
        return render_template("404.html", current_page="", page_title="Page not found"), 404
    except Exception as e:
        logger.exception("Error rendering 404.html: %s", e)
        return "Page not found", 404


# ==============================================================================
# REST API Endpoints
# ==============================================================================

@app.route("/api/capacity", methods=["GET"])
def get_capacity():
    """Returns node allocatable capacity and scale-out scheduling assessment."""
    delta = request.args.get("delta", 1, type=int)
    validator = controller.executor.capacity_validator
    report = validator.validate_scale_out(delta=delta)
    return jsonify(report.to_dict())


@app.route("/api/status", methods=["GET"])
def get_status():
    """Returns overall framework and cluster connectivity status."""
    k8s_connected, k8s_msg = controller.executor.is_connected()
    prom_connected, prom_msg = controller.prometheus_provider.check_connection()
    prom_targets = controller.prometheus_provider.get_targets_status() if prom_connected else {
        "reachable": False, "total_targets": 0, "healthy_targets": 0, "targets": []
    }
    workload = controller.executor.get_workload_state()

    autonomous = controller.read_published_state()
    controller_summary = None
    if autonomous:
        controller_summary = {key: autonomous.get(key) for key in (
            "running", "age_seconds", "timestamp", "controller_id", "interval_seconds",
            "dry_run", "enable_live_execution", "shadow_mode", "target",
        )}

    return jsonify({
        "controller_running": bool(autonomous and autonomous["running"]),
        "controller": controller_summary,
        "staleness_threshold_seconds": controller.config.metric_staleness_seconds,
        "mode": "SHADOW_MODE (Passive Observation)" if controller.shadow_mode else ("DRY_RUN (Safe Preview)" if controller.config.dry_run else "LIVE EXECUTION (Cluster Mutation)"),
        "shadow_mode": controller.shadow_mode,
        "dry_run": controller.config.dry_run,
        "enable_live_execution": controller.config.enable_live_execution,
        "simulation_mode": controller.config.simulation_mode,
        "target": {
            "namespace": controller.config.target_namespace,
            "deployment": controller.config.target_deployment,
            "connected": workload.connected,
            "data_source": "KUBERNETES_API" if workload.connected else "SIMULATED_FALLBACK",
            "desired_replicas": workload.desired_replicas,
            "current_replicas": workload.current_replicas,
            "ready_replicas": workload.ready_replicas,
            "unavailable_replicas": workload.unavailable_replicas,
            "pods": workload.pods,
            "status_message": workload.status_message,
        },
        "connectivity": {
            "kubernetes": {
                "connected": k8s_connected,
                "message": k8s_msg,
            },
            "prometheus": {
                "connected": prom_connected,
                "message": prom_msg,
                "url": controller.config.prometheus_url,
                "total_targets": prom_targets.get("total_targets", 0),
                "healthy_targets": prom_targets.get("healthy_targets", 0),
                "targets": prom_targets.get("targets", []),
            },
        },
        "guardrails": {
            "min_replicas": controller.config.min_replicas,
            "max_replicas": controller.config.max_replicas,
            "max_scale_step_up": controller.config.max_scale_step_up,
            "max_scale_step_down": controller.config.max_scale_step_down,
            "cooldown_seconds": controller.config.cooldown_seconds,
        },
        "capacity": controller.executor.capacity_validator.validate_scale_out(delta=1).to_dict(),
    })


@app.route("/api/workloads", methods=["GET"])
def get_workloads():
    """Returns verified observed workload state directly from Kubernetes cluster API."""
    workload = controller.executor.get_workload_state()
    return jsonify(workload.to_dict())


@app.route("/api/workloads/scale", methods=["POST"])
@app.route("/api/workload/scale", methods=["POST"])
@app.route("/api/scale", methods=["POST"])
@require_dashboard_auth
def request_workload_scale():
    """Submit an explicitly confirmed workload scale request through guardrails."""
    try:
        data = request.get_json(silent=True) or {}
        if not isinstance(data, dict):
            return jsonify({"error": "Request body must be a JSON object"}), 400
        target = data.get("target_replicas")
        if target is None:
            target = data.get("replicas")
        if target is None:
            target = data.get("target")
        if isinstance(target, bool) or not isinstance(target, int):
            return jsonify({"error": "target_replicas must be an integer"}), 400
        if target < 1:
            return jsonify({"error": "target_replicas must be >= 1"}), 400

        connected, message = controller.executor.is_connected()
        if not connected:
            logger.warning("Manual scaling rejected: Kubernetes unavailable: %s", message)
            return jsonify({"error": f"Kubernetes is unavailable: {message}"}), 409

        workload = controller.executor.get_workload_state()
        if not workload.connected or workload.desired_replicas is None:
            logger.warning("Manual scaling rejected: workload verification failed: %s", workload.status_message)
            return jsonify({"error": f"Target workload could not be verified: {workload.status_message}"}), 409

        delta = target - workload.desired_replicas
        action = "SCALE_OUT" if delta > 0 else "SCALE_IN" if delta < 0 else "HOLD"
        with controller._cycle_lock:
            guardrail, execution = controller.strategy_coordinator.coordinate_and_execute(
                proposed_action=action,
                current_replicas=workload.desired_replicas,
                target_replicas=target,
                replica_delta=delta,
            )

        # Query Kubernetes again to verify actual state from cluster API
        controller.latest_workload_state = controller.executor.get_workload_state()
        controller.latest_guardrail = guardrail
        controller.latest_execution = execution
        success = execution.success and guardrail.action in ("EXECUTE", "HOLD")
        # Guardrails may clamp a large request to one permitted step.
        authorized = guardrail.authorized_target_replicas
        applied = bool(success and not execution.dry_run and execution.confirmed_replicas == authorized
                       and execution.initial_replicas != authorized)
        verified = bool(applied and controller.latest_workload_state.desired_replicas == authorized)

        record = controller.decision_logger.log_cycle(
            decision={
                "action": action,
                "current_replicas": workload.desired_replicas,
                "proposed_replica_delta": delta,
                "target_replicas": target,
                "selected_policy_id": "MANUAL_OPERATOR_REQUEST",
                "selected_policy_name": "Manual operator request",
                "priority": 0,
                "explanation": "Manual operator request submitted through guarded workload control.",
                "cooldown_active": False,
                "cooldown_remaining_seconds": 0.0,
                "competing_proposals": [],
                "telemetry_summary": {},
            },
            guardrail_result=guardrail.to_dict(),
            execution_result=execution.to_dict(),
            metrics={},
            error=execution.error or guardrail.rejection_reason,
            target_namespace=controller.config.target_namespace,
            target_deployment=controller.config.target_deployment,
            decision_source="MANUAL",
            controller_id=controller.controller_id,
        )
        logger.info("Manual scaling result: target=%s guardrail=%s success=%s applied=%s message=%s",
                    target, guardrail.action, success, applied, execution.message)
        return jsonify({
            "success": success,
            "applied": applied,
            "verified": verified,
            "requested_replicas": target,
            "authorized_replicas": authorized,
            "decision_id": record.get("decision_id"),
            "guardrail": guardrail.to_dict(),
            "execution": execution.to_dict(),
            "workload": controller.latest_workload_state.to_dict(),
        }), 200 if success else 409
    except Exception as exc:
        logger.exception("Manual scaling request failed")
        return jsonify({"error": f"Manual scaling request failed: {exc}"}), 500


@app.route("/healthz")
def healthz():
    """Liveness probe endpoint."""
    return jsonify({
        "status": "healthy",
        "service": "autoscaling-dashboard",
        "controller_running": bool((controller.read_published_state() or {}).get("running")),
    }), 200


@app.route("/readyz")
def readyz():
    """Readiness probe endpoint checking policy engine state."""
    policies_loaded = len(controller.policy_engine.rules) > 0
    if not policies_loaded:
        return jsonify({
            "status": "not_ready",
            "reason": "Policies not loaded",
        }), 503

    return jsonify({
        "status": "ready",
        "service": "autoscaling-dashboard",
        "policies_count": len(controller.policy_engine.rules),
    }), 200


@app.route("/api/metrics", methods=["GET"])
def get_metrics():
    """Returns currently collected and validated telemetry."""
    now = time.time()
    prom_connected, prom_msg = controller.prometheus_provider.check_connection()
    prom_targets = controller.prometheus_provider.get_targets_status() if prom_connected else {
        "reachable": False, "total_targets": 0, "healthy_targets": 0, "targets": []
    }

    # Fetch live telemetry when connected to Prometheus and not in simulation mode
    if not controller.config.simulation_mode:
        if prom_connected:
            metrics = controller.fetch_current_telemetry()
            controller.latest_telemetry = metrics
        else:
            metrics = controller.latest_telemetry or controller.fetch_current_telemetry()
    else:
        metrics = controller.latest_telemetry
        if not metrics:
            metrics = controller.fetch_current_telemetry()
            controller.latest_telemetry = metrics

    metrics_payload = {}
    for name, sample in metrics.items():
        metrics_payload[name] = sample.to_dict()

    return jsonify({
        "metrics": metrics_payload,
        "source": "SIMULATED" if controller.config.simulation_mode else "PROMETHEUS",
        "timestamp": now,
        "prometheus_connected": prom_connected,
        "prometheus_message": prom_msg,
        "prometheus_url": controller.config.prometheus_url,
        "targets_summary": prom_targets,
    })


@app.route("/metrics", methods=["GET"])
def prometheus_metrics():
    """Prometheus-compatible operational metrics endpoint for KubePilot."""
    exposition = controller.metrics.generate_prometheus_exposition()
    return Response(exposition, mimetype="text/plain; version=0.0.4; charset=utf-8")


@app.route("/api/controller/metrics", methods=["GET"])
def get_controller_metrics():
    """Returns KubePilot controller operational telemetry metrics in structured JSON."""
    return jsonify(controller.metrics.to_dict())


@app.route("/api/telemetry/refresh", methods=["POST"])
def refresh_telemetry():
    """Forces an immediate fresh query against Prometheus."""
    metrics = controller.fetch_current_telemetry()
    controller.latest_telemetry = metrics
    return jsonify({
        "success": True,
        "message": "Telemetry refreshed successfully from Prometheus.",
        "timestamp": time.time(),
        "metrics": {name: s.to_dict() for name, s in metrics.items()},
    })


# Range presets for the telemetry history charts: (window seconds, query step seconds).
# Steps keep each series at <= ~240 points; Prometheus evaluates every point, nothing is interpolated here.
TELEMETRY_HISTORY_RANGES = {
    "15m": (15 * 60, 5),
    "1h": (60 * 60, 15),
    "6h": (6 * 60 * 60, 90),
    "24h": (24 * 60 * 60, 360),
}
TELEMETRY_HISTORY_UNITS = {
    "cpu_utilization_percent": "%",
    "memory_utilization_percent": "%",
    "http_requests_per_second": "req/s",
    "running_pods": "pods",
}


def _history_queries() -> Dict[str, str]:
    """The exact PromQL the controller evaluates each cycle, plus a live-pod count for context."""
    cfg = controller.config
    cpu_request = controller.executor.get_pod_cpu_request_cores() or cfg.default_pod_cpu_request_cores
    mem_limit = controller.executor.get_pod_memory_limit_bytes()
    queries = build_metric_queries(cfg.target_namespace, cfg.target_deployment,
                                   pod_cpu_request_cores=cpu_request, pod_memory_limit_bytes=mem_limit)
    sel = f'namespace="{cfg.target_namespace}", pod=~"{cfg.target_deployment}-.*", container!="POD"'
    queries["running_pods"] = f"count(max by (pod) (container_memory_working_set_bytes{{{sel}}}))"
    return queries


@app.route("/api/telemetry/history", methods=["GET"])
def get_telemetry_history():
    """Recorded telemetry over time from Prometheus /api/v1/query_range.

    Returns only samples Prometheus actually holds: non-finite values are dropped, and intervals with
    no sample stay missing so the charts show them as gaps. Nothing is interpolated or filled in.
    """
    range_key = request.args.get("range", "1h")
    if range_key not in TELEMETRY_HISTORY_RANGES:
        return jsonify({"success": False, "error": f"Unsupported range '{range_key}'.",
                        "supported_ranges": list(TELEMETRY_HISTORY_RANGES)}), 400
    window, step = TELEMETRY_HISTORY_RANGES[range_key]
    end = time.time()
    start = end - window
    base = {"range": range_key, "start": start, "end": end, "step_seconds": step, "source": "prometheus"}

    if controller.config.simulation_mode:
        return jsonify({**base, "success": False, "series": {},
                        "error": "Simulation mode is active: no recorded telemetry history exists for simulated values."}), 503

    provider = controller.prometheus_provider
    try:
        queries = _history_queries()
    except Exception as e:  # e.g. cluster API unavailable while building queries
        return jsonify({**base, "success": False, "series": {}, "error": f"Could not build queries: {e}"}), 503

    series: Dict[str, Any] = {}
    reachable = False
    for name, query in queries.items():
        entry: Dict[str, Any] = {"unit": TELEMETRY_HISTORY_UNITS.get(name, ""), "query": query, "points": []}
        try:
            resp = provider.session.get(
                f"{provider.prometheus_url}/api/v1/query_range",
                params={"query": query, "start": f"{start:.3f}", "end": f"{end:.3f}", "step": step},
                timeout=8.0,
            )
            reachable = True
            body = resp.json()
            if resp.status_code != 200 or body.get("status") != "success":
                entry.update(status="ERROR", error=body.get("error") or f"HTTP {resp.status_code}")
            else:
                result = body.get("data", {}).get("result", [])
                points = []
                for r in result[:1]:
                    for ts, raw in r.get("values", []):
                        try:
                            v = float(raw)
                        except (TypeError, ValueError):
                            continue
                        if math.isfinite(v):
                            points.append([float(ts), v])
                entry["points"] = points
                entry["status"] = "OK" if points else "EMPTY"
                if not points:
                    entry["error"] = "Prometheus returned no samples for this window."
        except Exception as e:
            entry.update(status="ERROR", error=f"Prometheus query failed: {e}")
        series[name] = entry

    if not reachable:
        return jsonify({**base, "success": False, "series": series,
                        "error": f"Prometheus is unreachable at {provider.prometheus_url}."}), 503
    return jsonify({**base, "success": True, "series": series})


@app.route("/api/telemetry/targets", methods=["GET"])
def get_telemetry_targets():
    """Returns live scrape targets status directly from Prometheus /api/v1/targets."""
    targets_info = controller.prometheus_provider.get_targets_status()
    return jsonify(targets_info)


@app.route("/api/decisions", methods=["GET"])
def get_latest_decision():
    """
    Returns the most recent PRAH cycle: either the autonomous controller's published cycle
    or an evaluation run from this dashboard, whichever is newer. Read-only.
    """
    return jsonify(_latest_cycle())


@app.route("/api/decisions/<decision_id>", methods=["GET"])
def get_decision_by_id(decision_id: str):
    """Returns a specific structured decision trace by ID."""
    record = controller.decision_logger.get_decision_by_id(decision_id)
    if not record:
        return jsonify({"success": False, "error": f"Decision trace '{decision_id}' not found", "status": 404}), 404
    return jsonify({
        "success": True,
        "decision": record,
        "trace": record,
        **{k: v for k, v in record.items() if k != "decision"}
    })


@app.route("/api/history", methods=["GET"])
def get_history():
    """Returns recent structured audit records from the in-memory log buffer."""
    limit = request.args.get("limit", 50, type=int)
    records = controller.decision_logger.get_recent_decisions(limit=limit)
    return jsonify({
        "success": True,
        "total": len(records),
        "records": records,
    })


# ------------------------------------------------------------------------------
# Replay Engine API Endpoints
# ------------------------------------------------------------------------------

@app.route("/api/replay/sessions", methods=["GET"])
def get_replay_sessions():
    """Returns available historical telemetry datasets."""
    sessions = replay_engine.list_sessions()
    return jsonify({"success": True, "sessions": sessions, "total": len(sessions)})


@app.route("/api/replay/sessions/<session_id>", methods=["GET"])
def get_replay_session_detail(session_id: str):
    """Returns metadata for a specific historical session."""
    sessions = replay_engine.list_sessions()
    clean_id = session_id.replace(".json", "")
    session = next((s for s in sessions if s["session_id"] == clean_id), None)
    if not session:
        return jsonify({"success": False, "error": f"Session '{session_id}' not found"}), 404
    return jsonify({"success": True, "session": session})


@app.route("/api/replay/load", methods=["POST"])
def load_replay_session():
    """Loads a recording into the replay engine."""
    data = request.get_json(silent=True) or {}
    session_id = data.get("session_id")
    custom_policies = data.get("custom_policies_path")
    if not session_id:
        return jsonify({"success": False, "error": "Missing 'session_id' parameter"}), 400
    try:
        status = replay_engine.load_session(session_id=session_id, custom_policies_path=custom_policies)
        return jsonify({"success": True, "status": status})
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 400


@app.route("/api/replay/status", methods=["GET"])
def get_replay_status():
    """Returns the current replay playback state."""
    return jsonify({"success": True, "status": replay_engine.get_status()})


@app.route("/api/replay/step", methods=["POST"])
def step_replay():
    """Executes one discrete historical frame through the PRAH decision engine."""
    try:
        res = replay_engine.step()
        return jsonify({"success": True, **res})
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 400


@app.route("/api/replay/run", methods=["POST"])
def run_replay():
    """Runs continuous replay for N frames or entire dataset."""
    data = request.get_json(silent=True) or {}
    max_frames = data.get("max_frames")
    try:
        res = replay_engine.run_all(max_frames=int(max_frames) if max_frames else None)
        return jsonify({"success": True, **res})
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 400


@app.route("/api/replay/pause", methods=["POST"])
def pause_replay():
    return jsonify({"success": True, "status": replay_engine.pause()})


@app.route("/api/replay/resume", methods=["POST"])
def resume_replay():
    return jsonify({"success": True, "status": replay_engine.resume()})


@app.route("/api/replay/reset", methods=["POST"])
def reset_replay():
    return jsonify({"success": True, "status": replay_engine.reset()})


@app.route("/api/replay/jump", methods=["POST"])
def jump_replay():
    data = request.get_json(silent=True) or {}
    frame_index = data.get("frame_index")
    if frame_index is None:
        return jsonify({"success": False, "error": "Missing 'frame_index' parameter"}), 400
    try:
        status = replay_engine.jump_to(int(frame_index))
        return jsonify({"success": True, "status": status})
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 400


@app.route("/api/replay/compare", methods=["POST"])
def compare_policies_endpoint():
    """Evaluates alternative policy configuration against recorded telemetry and returns side-by-side comparison."""
    data = request.get_json(silent=True) or {}
    session_id = data.get("session_id")
    candidate_yaml = data.get("candidate_policies_yaml")
    baseline_yaml = data.get("baseline_policies_yaml")
    max_frames = data.get("max_frames")

    if not session_id:
        return jsonify({"success": False, "error": "Missing 'session_id' parameter"}), 400
    if not candidate_yaml:
        return jsonify({"success": False, "error": "Missing 'candidate_policies_yaml' parameter"}), 400

    try:
        comparison = replay_engine.compare_policies(
            session_id=session_id,
            candidate_policy_yaml=candidate_yaml,
            baseline_policy_yaml=baseline_yaml,
            max_frames=int(max_frames) if max_frames else None,
        )
        return jsonify(comparison)
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 400


# ------------------------------------------------------------------------------
# Export Engine API Endpoints
# ------------------------------------------------------------------------------

@app.route("/api/export/decisions", methods=["GET"])
def export_decisions_endpoint():
    """Exports structured decision traces in JSON or CSV format."""
    fmt = request.args.get("format", "json").lower()
    limit = int(request.args.get("limit", 200))
    workload = request.args.get("workload")

    records = controller.decision_logger.get_recent_decisions(limit=limit)
    if workload:
        records = [r for r in records if workload in f"{r.get('target_namespace','')}/{r.get('target_deployment','')}"]

    try:
        content, mimetype, filename = ExportEngine.export_decisions(records, format=fmt, workload=workload)
        return Response(
            content,
            mimetype=mimetype,
            headers={
                "Content-Disposition": f'attachment; filename="{filename}"',
                "Cache-Control": "no-cache",
            },
        )
    except ValueError as e:
        return jsonify({"success": False, "error": str(e)}), 400


@app.route("/api/export/replay/<session_id>", methods=["GET"])
def export_replay_session_endpoint(session_id: str):
    """Exports historical replay session in JSON or CSV format."""
    fmt = request.args.get("format", "json").lower()
    clean_id = session_id.replace(".json", "")

    try:
        # If currently loaded session matches, use it; otherwise load and run
        status = replay_engine.get_status()
        if status.get("session_id") != clean_id:
            replay_engine.load_session(session_id=clean_id)
            replay_engine.run_all()
        elif not replay_engine.replay_traces:
            replay_engine.run_all()

        frames = replay_engine.frames
        traces = list(replay_engine.replay_traces)
        metadata = {
            "workload": "autoscaling-demo/sample-web-app",
            "session_id": clean_id,
            "max_replicas": max([t.get("resulting_replicas", 2) for t in traces], default=2),
            "diverged_frames_count": len(replay_engine.divergences),
        }

        content, mimetype, filename = ExportEngine.export_replay_session(
            session_id=clean_id,
            frames=frames,
            traces=traces,
            format=fmt,
            metadata=metadata,
        )
        return Response(
            content,
            mimetype=mimetype,
            headers={
                "Content-Disposition": f'attachment; filename="{filename}"',
                "Cache-Control": "no-cache",
            },
        )
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 400


@app.route("/api/export/comparison", methods=["GET", "POST"])
def export_comparison_endpoint():
    """Exports side-by-side policy comparison result in JSON or CSV format."""
    if request.method == "POST":
        data = request.get_json(silent=True) or {}
        fmt = data.get("format", "json").lower()
        session_id = data.get("session_id")
        candidate_yaml = data.get("candidate_policies_yaml")
        baseline_yaml = data.get("baseline_policies_yaml")
        max_frames = data.get("max_frames")
    else:
        fmt = request.args.get("format", "json").lower()
        session_id = request.args.get("session_id")
        candidate_yaml = None
        baseline_yaml = None
        max_frames = None

    if not session_id:
        return jsonify({"success": False, "error": "Missing 'session_id' parameter"}), 400

    if not candidate_yaml:
        try:
            with open(controller.config.policies_path, "r", encoding="utf-8") as f:
                candidate_yaml = f.read()
        except Exception:
            candidate_yaml = ""

    try:
        comparison = replay_engine.compare_policies(
            session_id=session_id,
            candidate_policy_yaml=candidate_yaml,
            baseline_policy_yaml=baseline_yaml,
            max_frames=int(max_frames) if max_frames else None,
        )
        content, mimetype, filename = ExportEngine.export_comparison(comparison, format=fmt)
        return Response(
            content,
            mimetype=mimetype,
            headers={
                "Content-Disposition": f'attachment; filename="{filename}"',
                "Cache-Control": "no-cache",
            },
        )
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 400


@app.route("/api/policies", methods=["GET"])
def get_policies():
    """Returns the list of active scaling policies, latest rule evaluations, and configuration metadata."""
    policies = [r.to_dict() for r in controller.policy_engine.rules]
    evaluations = _latest_cycle()["policy_evaluations"]

    return jsonify({
        "policy_file": controller.config.policies_path,
        "target_workload": controller.policy_engine.target_workload,
        "guardrails": controller.policy_engine.guardrails_config,
        "fallback_behavior": controller.policy_engine.fallback_config,
        "conflict_resolution": controller.policy_engine.conflict_resolution_config,
        "policies": policies,
        "evaluations": evaluations,
    })


@app.route("/api/policies", methods=["POST"])
@require_dashboard_auth
def create_policy():
    """Create and validate a policy using the existing YAML persistence mechanism."""
    try:
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            return jsonify({"error": "Request body must be a valid JSON object"}), 400
        policy = _policy_input(data)
        document = _load_policy_document()
        if any(item.get("id") == policy["id"] for item in document.get("policies", [])):
            return jsonify({"error": f"Policy '{policy['id']}' already exists"}), 409
        document["policies"].append(policy)
        _persist_policy_document(document)
        saved = next((rule.to_dict() for rule in controller.policy_engine.rules if rule.id == policy["id"]), policy)
        return jsonify({"success": True, "policy": saved}), 201
    except PolicyValidationError as exc:
        return jsonify({"error": str(exc)}), 400
    except (OSError, yaml.YAMLError) as exc:
        logger.exception("Policy create failed")
        return jsonify({"error": f"Failed to persist policy: {exc}"}), 500
    except Exception as exc:
        logger.exception("Unexpected error in create_policy")
        return jsonify({"error": f"Internal server error: {exc}"}), 500


@app.route("/api/policies/<policy_id>", methods=["PUT"])
@require_dashboard_auth
def update_policy(policy_id: str):
    """Validate and replace one policy while preserving all other YAML configuration."""
    try:
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            return jsonify({"error": "Request body must be a valid JSON object"}), 400
        document = _load_policy_document()
        index = next((i for i, item in enumerate(document.get("policies", []))
                      if item.get("id") == policy_id), None)
        if index is None:
            return jsonify({"error": f"Policy '{policy_id}' not found"}), 404
        updated_policy = _policy_input(data, policy_id=policy_id)
        document["policies"][index] = updated_policy
        _persist_policy_document(document)
        saved = next((rule.to_dict() for rule in controller.policy_engine.rules if rule.id == policy_id), updated_policy)
        return jsonify({"success": True, "policy": saved}), 200
    except PolicyValidationError as exc:
        return jsonify({"error": str(exc)}), 400
    except (OSError, yaml.YAMLError) as exc:
        logger.exception("Policy update failed")
        return jsonify({"error": f"Failed to persist policy: {exc}"}), 500
    except Exception as exc:
        logger.exception("Unexpected error in update_policy")
        return jsonify({"error": f"Internal server error: {exc}"}), 500


@app.route("/api/policies/<policy_id>", methods=["DELETE"])
@require_dashboard_auth
def delete_policy(policy_id: str):
    """
    Deletes a policy by ID, validates the updated configuration,
    persists atomically to disk, and reloads the active policy engine.
    """
    try:
        document = _load_policy_document()
        policies = document.get("policies", [])
        index = next((i for i, item in enumerate(policies) if item.get("id") == policy_id), None)
        if index is None:
            return jsonify({"error": f"Policy '{policy_id}' not found"}), 404

        # Enforce minimum policy constraint: cannot delete the last remaining policy
        if len(policies) <= 1:
            return jsonify({"error": "Cannot delete the last remaining policy. At least one policy is required."}), 400

        deleted_policy = policies.pop(index)
        _persist_policy_document(document)

        logger.info("Successfully deleted policy '%s' (%s)", policy_id, deleted_policy.get("name"))
        return jsonify({
            "success": True,
            "policy_id": policy_id,
            "message": f"Policy '{policy_id}' deleted successfully.",
            "deleted_policy": deleted_policy,
        }), 200
    except PolicyValidationError as exc:
        return jsonify({"error": str(exc)}), 400
    except (OSError, yaml.YAMLError) as exc:
        logger.exception("Policy deletion persistence failed for '%s'", policy_id)
        return jsonify({"error": f"Failed to persist policy after deletion: {exc}"}), 500
    except Exception as exc:
        logger.exception("Unexpected error in delete_policy for '%s'", policy_id)
        return jsonify({"error": f"Internal server error: {exc}"}), 500


@app.route("/api/policies/<policy_id>/enabled", methods=["PATCH"])
@require_dashboard_auth
def set_policy_enabled(policy_id: str):
    """Enable or disable a policy and confirm the reloaded configuration."""
    try:
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            return jsonify({"error": "Request body must be a valid JSON object"}), 400
        if not isinstance(data.get("enabled"), bool):
            return jsonify({"error": "'enabled' must be a boolean"}), 400
        document = _load_policy_document()
        policy = next((item for item in document.get("policies", []) if item.get("id") == policy_id), None)
        if policy is None:
            return jsonify({"error": f"Policy '{policy_id}' not found"}), 404
        policy["enabled"] = data["enabled"]
        _persist_policy_document(document)
        saved = next((rule.to_dict() for rule in controller.policy_engine.rules if rule.id == policy_id), policy)
        return jsonify({"success": True, "policy": saved}), 200
    except PolicyValidationError as exc:
        return jsonify({"error": str(exc)}), 400
    except (OSError, yaml.YAMLError) as exc:
        logger.exception("Policy enablement update failed")
        return jsonify({"error": f"Failed to persist policy: {exc}"}), 500
    except Exception as exc:
        logger.exception("Unexpected error in set_policy_enabled")
        return jsonify({"error": f"Internal server error: {exc}"}), 500


@app.route("/api/policies/update-threshold", methods=["POST"])
@require_dashboard_auth
def update_policy_threshold():
    """Safely updates a policy threshold in memory and in the active YAML config."""
    data = request.get_json() or {}
    policy_id = data.get("id")
    new_threshold = data.get("threshold")

    if not policy_id or new_threshold is None:
        return jsonify({"error": "Missing 'id' or 'threshold'"}), 400

    try:
        new_threshold = float(new_threshold)
    except (ValueError, TypeError):
        return jsonify({"error": "Threshold must be numeric"}), 400

    if not math.isfinite(new_threshold):
        return jsonify({"error": "Threshold must be a finite number"}), 400

    try:
        yaml_data = _load_policy_document()
        target_policy = next((p for p in yaml_data["policies"] if p.get("id") == policy_id), None)
        if target_policy is None:
            return jsonify({"error": f"Policy '{policy_id}' not found"}), 404
        metric = str(target_policy.get("metric", ""))
        if metric.endswith("_percent") and (new_threshold < 0.0 or new_threshold > 100.0):
            return jsonify({"error": f"Percentage threshold for '{metric}' must be between 0 and 100"}), 400
        if new_threshold < 0.0:
            return jsonify({"error": "Threshold cannot be negative"}), 400
        for p in yaml_data["policies"]:
            if p.get("id") == policy_id:
                p["threshold"] = new_threshold
                break

        _persist_policy_document(yaml_data)

        logger.info("Updated threshold for policy %s to %f", policy_id, new_threshold)
        return jsonify({
            "success": True,
            "message": f"Updated {policy_id} threshold to {new_threshold}",
        })
    except (OSError, yaml.YAMLError, PolicyValidationError) as e:
        logger.error("Failed to persist updated policy: %s", e)
        return jsonify({"error": f"Failed to persist policy: {str(e)}"}), 500


@app.route("/api/evaluate", methods=["POST"])
@require_dashboard_auth
def trigger_evaluation():
    """Triggers an immediate single policy evaluation cycle."""
    try:
        record = controller.run_single_cycle()
        return jsonify({
            "success": True,
            "cycle_result": record,
        })
    except Exception as e:
        logger.exception("Manual evaluation failed: %s", e)
        return jsonify({"error": str(e)}), 500


@app.route("/api/controls/live-execution", methods=["POST"])
@require_dashboard_auth
def toggle_live_execution():
    """Toggles live cluster execution vs dry run mode."""
    data = request.get_json(silent=True) or {}
    enable = data.get("enable", False)
    if not isinstance(enable, bool):
        return jsonify({"success": False, "error": "'enable' must be a boolean"}), 400
    if enable and controller.config.simulation_mode:
        return jsonify({"success": False,
                        "error": "Clear simulation mode before enabling live execution."}), 409
    if enable:
        k8s_connected, k8s_msg = controller.executor.is_connected()
        prom_connected, prom_msg = controller.prometheus_provider.check_connection()
        if not k8s_connected or not prom_connected:
            return jsonify({
                "success": False,
                "error": "Live execution requires reachable Kubernetes and Prometheus integrations.",
                "connectivity": {
                    "kubernetes": {"connected": k8s_connected, "message": k8s_msg},
                    "prometheus": {"connected": prom_connected, "message": prom_msg},
                },
            }), 409
    controller.set_live_execution(enable)
    return jsonify({
        "success": True,
        "enable_live_execution": controller.config.enable_live_execution,
        "dry_run": controller.config.dry_run,
        "mode": "LIVE EXECUTION" if enable else "DRY RUN",
    })


@app.route("/api/controls/simulate-metric", methods=["POST"])
@require_dashboard_auth
def set_simulated_metric():
    """
    Sets simulated metric values for demonstration purposes.
    Always explicitly marked as SIMULATED.
    """
    data = request.get_json() or {}
    metric_name = data.get("metric_name")
    value = data.get("value")
    status_str = data.get("status", "SIMULATED")

    if not metric_name:
        return jsonify({"error": "metric_name is required"}), 400
    if controller.config.is_live_execution_permitted():
        return jsonify({"error": "Simulated metrics are not allowed while live execution is enabled."}), 409

    status = MetricStatus.SIMULATED
    if status_str == "MISSING":
        status = MetricStatus.MISSING
        value = None
    elif status_str == "STALE":
        status = MetricStatus.STALE

    if value is not None:
        try:
            value = float(value)
        except ValueError:
            return jsonify({"error": "value must be numeric"}), 400

    controller.simulated_provider.set_metric(metric_name, value, status=status)
    controller.config.simulation_mode = True

    logger.info("Simulated metric set: %s = %s (status: %s)", metric_name, value, status.value)
    return jsonify({
        "success": True,
        "metric_name": metric_name,
        "value": value,
        "status": status.value,
        "simulation_mode": True,
    })


@app.route("/api/controls/clear-simulation", methods=["POST"])
@require_dashboard_auth
def clear_simulation():
    """Resets simulation mode to return to live Prometheus telemetry."""
    controller.config.simulation_mode = False
    controller.latest_telemetry = {}
    logger.info("Simulation mode cleared; returned to live Prometheus telemetry.")
    return jsonify({
        "success": True,
        "message": "Returned to live Prometheus telemetry mode.",
        "simulation_mode": False,
    })


@app.route("/api/controls/reset-cooldown", methods=["POST"])
@require_dashboard_auth
def reset_cooldown():
    """Resets the cooldown timer to permit immediate scaling demonstration."""
    controller.decision_controller.reset_cooldown()
    return jsonify({
        "success": True,
        "message": "Cooldown timer reset successfully.",
    })


# ==============================================================================
# Automated Experimentation Endpoints (Project 357)
# ==============================================================================

@app.route("/api/experiments", methods=["GET"])
def get_experiments():
    """Lists available experiments, active execution state, and historical runs."""
    current = controller.experiment_manager.current_run
    return jsonify({
        "experiments": controller.experiment_manager.list_experiments(),
        "current_run": current.to_dict() if current else None,
        "history": controller.experiment_manager.get_run_history(),
    })


@app.route("/api/experiments/<experiment_id>/run", methods=["POST"])
@require_dashboard_auth
def run_experiment_endpoint(experiment_id: str):
    """Triggers execution of an automated experiment."""
    data = request.get_json(silent=True) or {}
    mode = data.get("mode", "both")
    ok, msg, run_id = controller.experiment_manager.start_experiment(experiment_id, mode=mode)
    status_code = 200 if ok else 409
    return jsonify({
        "success": ok,
        "message": msg,
        "run_id": run_id,
        "experiment_id": experiment_id,
    }), status_code


@app.route("/api/experiments/<experiment_id>/status", methods=["GET"])
def get_experiment_status_endpoint(experiment_id: str):
    """Returns real-time progress and live status of the active experiment."""
    current = controller.experiment_manager.current_run
    return jsonify({
        "current_run": current.to_dict() if current else None,
    })


@app.route("/api/experiments/runs/<run_id>", methods=["GET"])
def get_experiment_run_details(run_id: str):
    """Retrieves full time-series observations and comparative summary of a finished run."""
    details = controller.experiment_manager.get_run_details(run_id)
    if not details:
        return jsonify({"error": f"Experiment run '{run_id}' not found"}), 404
    return jsonify(details)


@app.route("/api/experiments/stop", methods=["POST"])
@require_dashboard_auth
def stop_experiment_endpoint():
    """Aborts the currently executing experiment safely."""
    ok, msg = controller.experiment_manager.stop_current_experiment()
    status_code = 200 if ok else 400
    return jsonify({
        "success": ok,
        "message": msg,
    }), status_code


@app.errorhandler(400)
@app.errorhandler(404)
@app.errorhandler(405)
@app.errorhandler(500)
def handle_api_errors(e):
    """Ensure all /api/ requests receive structured JSON errors instead of HTML pages."""
    if request.path.startswith("/api/"):
        status_code = getattr(e, "code", 500)
        description = getattr(e, "description", str(e))
        return jsonify({"error": description, "status": status_code}), status_code
    if getattr(e, "code", 500) == 404:
        return render_template("404.html", page_title="Not Found"), 404
    return e


if __name__ == "__main__":
    host = os.getenv("DASHBOARD_HOST", "0.0.0.0")
    port = int(os.getenv("DASHBOARD_PORT", 5055))
    logger.info("Starting Auto-Scaling Dashboard on http://%s:%d", host, port)
    app.run(host=host, port=port, debug=False, threaded=True)
