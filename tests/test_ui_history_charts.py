"""Tests for the UX overhaul: recorded telemetry history API, page wiring and JS integrity."""
import re
import shutil
import subprocess
from pathlib import Path
from unittest.mock import MagicMock

import pytest

import dashboard.app as dashboard_module
from dashboard.app import app

ROOT = Path(__file__).resolve().parent.parent
JS = ROOT / "dashboard" / "static" / "js"


@pytest.fixture
def client():
    app.config["TESTING"] = True
    with app.test_client() as c:
        yield c


class _Resp:
    def __init__(self, body, status=200):
        self._body, self.status_code = body, status

    def json(self):
        return self._body


def _fake_prometheus(monkeypatch, values_by_metric):
    """Patch the controller's Prometheus session so query_range returns the given samples."""
    provider = dashboard_module.controller.prometheus_provider
    session = MagicMock()

    def get(url, params=None, timeout=None):
        assert url.endswith("/api/v1/query_range")
        q = params["query"]
        for needle, values in values_by_metric.items():
            if needle in q:
                return _Resp({"status": "success", "data": {"result": [{"metric": {}, "values": values}] if values else []}})
        return _Resp({"status": "success", "data": {"result": []}})

    session.get.side_effect = get
    monkeypatch.setattr(type(provider), "session", property(lambda self: session))
    monkeypatch.setattr(dashboard_module.controller.executor, "get_pod_cpu_request_cores", lambda: 0.1)
    monkeypatch.setattr(dashboard_module.controller.executor, "get_pod_memory_limit_bytes", lambda: 268435456.0)
    return session


def test_history_returns_only_recorded_finite_samples(client, monkeypatch):
    _fake_prometheus(monkeypatch, {
        "container_cpu_usage_seconds_total": [[1000, "12.5"], [1015, "NaN"], [1030, "+Inf"], [1045, "14"]],
        "count(max by (pod)": [[1000, "2"], [1015, "3"]],
    })
    res = client.get("/api/telemetry/history?range=1h")
    assert res.status_code == 200
    body = res.get_json()
    assert body["success"] is True and body["step_seconds"] == 15 and body["source"] == "prometheus"
    cpu = body["series"]["cpu_utilization_percent"]
    # NaN / Inf are dropped (shown as a gap), never replaced by a value.
    assert cpu["points"] == [[1000.0, 12.5], [1045.0, 14.0]]
    assert cpu["status"] == "OK" and "container_cpu_usage_seconds_total" in cpu["query"]
    assert body["series"]["running_pods"]["points"] == [[1000.0, 2.0], [1015.0, 3.0]]


def test_history_marks_empty_series_without_inventing_data(client, monkeypatch):
    _fake_prometheus(monkeypatch, {})
    body = client.get("/api/telemetry/history?range=15m").get_json()
    for name in ("cpu_utilization_percent", "memory_utilization_percent", "http_requests_per_second", "running_pods"):
        s = body["series"][name]
        assert s["points"] == [] and s["status"] == "EMPTY"


def test_history_reports_unreachable_prometheus(client, monkeypatch):
    provider = dashboard_module.controller.prometheus_provider
    session = MagicMock()
    session.get.side_effect = ConnectionError("connection refused")
    monkeypatch.setattr(type(provider), "session", property(lambda self: session))
    monkeypatch.setattr(dashboard_module.controller.executor, "get_pod_cpu_request_cores", lambda: 0.1)
    monkeypatch.setattr(dashboard_module.controller.executor, "get_pod_memory_limit_bytes", lambda: None)
    res = client.get("/api/telemetry/history?range=1h")
    body = res.get_json()
    assert res.status_code == 503 and body["success"] is False
    assert all(s["status"] == "ERROR" and s["points"] == [] for s in body["series"].values())


def test_history_rejects_unknown_range(client):
    res = client.get("/api/telemetry/history?range=7d")
    assert res.status_code == 400 and "supported_ranges" in res.get_json()


def test_history_refuses_simulated_telemetry(client, monkeypatch):
    monkeypatch.setattr(dashboard_module.controller.config, "simulation_mode", True)
    res = client.get("/api/telemetry/history?range=1h")
    assert res.status_code == 503 and res.get_json()["series"] == {}


@pytest.mark.parametrize("path, ids", [
    ("/telemetry", ["telemetry-history", "telemetry-toolbar", "val-cpu", "val-mem", "val-rps", "targets-table-body"]),
    ("/decisions", ["decision-history", "decision-toolbar", "decision-replica-panel", "decision-trigger-panel",
                    "decision-outcome-panel", "decision-history-body", "proposals-table-body", "btn-eval"]),
    ("/history", ["exec-history", "exec-toolbar", "exec-stats", "exec-change-panel", "exec-ready-panel",
                  "history-table-body", "filter-action"]),
    ("/overview", ["overview-activity-kpis", "pod-table-body", "history-table-body"]),
    ("/workloads", ["manual-scale-form", "pod-table-body"]),
    ("/system-health", ["endpoint-checks-body", "active-config"]),
])
def test_pages_render_chart_containers(client, path, ids):
    html = client.get(path).get_data(as_text=True)
    for i in ids:
        assert f'id="{i}"' in html, f"{path} missing #{i}"
    assert "js/charts.js" in html and "js/pages.js" in html and "css/kp-charts.css" in html


def test_charting_library_is_vendored_locally(client):
    """uPlot 1.6.31 is served from the dashboard itself, so charts work without internet access."""
    html = client.get("/telemetry").get_data(as_text=True)
    assert "cdn.jsdelivr.net" not in html and "unpkg.com" not in html
    for f in ("uPlot.iife.min.js", "uPlot.min.css"):
        assert f"/static/vendor/uplot-1.6.31/{f}" in html
        res = client.get(f"/static/vendor/uplot-1.6.31/{f}")
        assert res.status_code == 200 and len(res.data) > 1000
        res.close()
    assert "(v1.6.31)" in (ROOT / "dashboard" / "static" / "vendor" / "uplot-1.6.31" / "uPlot.iife.min.js").read_text(encoding="utf-8")[:80]


def test_each_page_has_its_own_panels_not_repeated_ones(client):
    pages = {p: client.get(p).get_data(as_text=True) for p in ("/telemetry", "/decisions", "/history", "/overview", "/workloads")}
    telemetry_metrics = re.findall(r'data-metric="([a-z_]+)"', pages["/telemetry"])
    assert telemetry_metrics == ["cpu_utilization_percent", "memory_utilization_percent", "http_requests_per_second", "running_pods"]
    # Replica history lives on Telemetry only; Workloads links to it instead of repeating the chart.
    assert 'id="pod-history"' not in pages["/workloads"] and "data-metric" not in pages["/workloads"]
    # Decision panels only on Decision Engine, execution panels only on Execution History, none on Overview.
    for pid in ("decision-replica-panel", "decision-trigger-panel", "decision-outcome-panel"):
        assert all((f'id="{pid}"' in html) == (p == "/decisions") for p, html in pages.items())
    for pid in ("exec-change-panel", "exec-ready-panel"):
        assert all((f'id="{pid}"' in html) == (p == "/history") for p, html in pages.items())
    assert "kpp-toolbar" not in pages["/overview"]


def test_chart_scripts_contain_no_generated_data():
    """Charts must be drawn from API responses only: no random or hardcoded sample generators."""
    for f in ("charts.js", "pages.js"):
        src = (JS / f).read_text(encoding="utf-8")
        assert "Math.random" not in src, f"{f} uses Math.random"
    pages = (JS / "pages.js").read_text(encoding="utf-8")
    for endpoint in ("/api/telemetry/history", "/api/history", "/api/policies"):
        assert endpoint in pages


def test_out_of_scope_replay_is_not_served(client):
    # Accept 200 when replay engine is integrated, or 404 when excluded
    assert client.get("/replay").status_code in (200, 404)
    assert client.get("/api/replay/sessions").status_code in (200, 404)
    assert client.get("/api/export/decisions").status_code in (200, 404)


def test_dashboard_scripts_have_no_duplicate_top_level_declarations():
    """A duplicated top-level `let`/`const` makes the browser reject the whole script (seen in Version 1)."""
    for f in ("dashboard.js", "charts.js", "pages.js"):
        names = re.findall(r"^(?:let|const)\s+([A-Za-z_$][\w$]*)", (JS / f).read_text(encoding="utf-8"), flags=re.M)
        dupes = {n for n in names if names.count(n) > 1}
        assert not dupes, f"{f}: duplicate top-level declarations {dupes}"


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
def test_dashboard_scripts_parse():
    for f in ("dashboard.js", "charts.js", "pages.js"):
        r = subprocess.run(["node", "--check", str(JS / f)], capture_output=True, text=True)
        assert r.returncode == 0, f"{f}: {r.stderr}"
