"""
Dashboard API and Controller Metrics Verification Script
Project ID: 357 | Alliance University, Bengaluru
Auditor: Independent Systems QA Auditor
"""

import json
import logging
import time
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from dashboard.app import app

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("audit.dashboard")


def audit_dashboard_endpoints():
    client = app.test_client()
    results = {}

    endpoints = [
        ("GET", "/healthz", None),
        ("GET", "/readyz", None),
        ("GET", "/metrics", None),
        ("GET", "/api/controller/metrics", None),
        ("GET", "/api/status", None),
        ("GET", "/api/capacity", None),
        ("GET", "/api/metrics", None),
        ("GET", "/api/telemetry/targets", None),
        ("GET", "/api/policies", None),
        ("GET", "/api/decisions", None),
        ("GET", "/api/shadow", None),
        ("GET", "/overview", None),
        ("GET", "/telemetry", None),
        ("GET", "/policies", None),
        ("GET", "/workloads", None),
        ("GET", "/system-health", None),
    ]

    for method, path, body in endpoints:
        t0 = time.time()
        if method == "GET":
            resp = client.get(path)
        elif method == "POST":
            resp = client.post(path, json=body or {})
        dur_ms = (time.time() - t0) * 1000

        content_type = resp.headers.get("Content-Type", "")
        is_json = "application/json" in content_type
        data_preview = None
        if is_json:
            try:
                js = resp.get_json()
                data_preview = list(js.keys()) if isinstance(js, dict) else f"List[{len(js)}]"
            except Exception:
                data_preview = "JSON parse error"
        else:
            data_preview = f"{len(resp.data)} bytes (Text/HTML)"

        logger.info("%s %s -> HTTP %d (%.2fms) | %s", method, path, resp.status_code, dur_ms, data_preview)
        results[path] = {
            "status_code": resp.status_code,
            "duration_ms": dur_ms,
            "content_type": content_type,
            "preview": data_preview,
            "pass": resp.status_code == 200,
        }

    # Verify Prometheus exposition format
    metrics_resp = client.get("/metrics")
    text = metrics_resp.data.decode("utf-8")
    required_prom_metrics = [
        "kubepilot_controller_cycle_duration_seconds",
        "kubepilot_controller_cycles_total",
        "kubepilot_scaling_decisions_total",
        "kubepilot_guardrail_rejections_total",
        "kubepilot_telemetry_metric_status",
    ]
    prom_checks = {m: (m in text) for m in required_prom_metrics}
    logger.info("Prometheus exposition checks: %s", prom_checks)
    results["prom_exposition_checks"] = prom_checks

    print("\n================ DASHBOARD AUDIT RESULTS SUMMARY ================")
    print(json.dumps(results, indent=2))
    return results


if __name__ == "__main__":
    audit_dashboard_endpoints()
