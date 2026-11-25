"""
Dashboard <-> autonomous controller integration and operator-safety behaviour.
"""

import time

import dashboard.app as dashboard_module
from controller.config import ControllerConfig
from controller.main import AutoscalingController


def _controller_sharing_dashboard_log():
    cfg = ControllerConfig.load()
    cfg.log_file_path = dashboard_module.controller.config.log_file_path
    return AutoscalingController(config=cfg)


def test_dashboard_reports_the_autonomous_controller_cycle(connected_workload):
    client = dashboard_module.app.test_client()
    loop = _controller_sharing_dashboard_log()
    try:
        loop.run_single_cycle(forced_metrics={"cpu_utilization_percent": 95.0})
        loop.publish_state()

        status = client.get("/api/status").get_json()
        assert status["controller_running"] is True
        assert status["controller"]["controller_id"] == "prah-controller-v1"

        latest = client.get("/api/decisions").get_json()
        assert latest["origin"] == "AUTONOMOUS_CONTROLLER"
        assert latest["decision"]["action"] == "SCALE_OUT"

        # The published decision ID resolves to a stored trace the dashboard can inspect.
        trace = client.get(f"/api/decisions/{latest['decision_id']}")
        assert trace.status_code == 200
    finally:
        loop.state_path.unlink(missing_ok=True)


def test_stale_controller_state_is_not_reported_as_running(connected_workload):
    loop = _controller_sharing_dashboard_log()
    try:
        loop.run_single_cycle(forced_metrics={"cpu_utilization_percent": 40.0})
        loop.latest_cycle_time = time.time() - 3600
        loop.publish_state()
        status = dashboard_module.app.test_client().get("/api/status").get_json()
        assert status["controller_running"] is False
        assert status["controller"]["age_seconds"] > 3000
    finally:
        loop.state_path.unlink(missing_ok=True)


def test_reading_decisions_never_runs_a_cycle(monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError("GET must not execute a controller cycle")

    monkeypatch.setattr(dashboard_module.controller, "run_single_cycle", forbidden)
    monkeypatch.setattr(dashboard_module.controller, "latest_decision", None)
    assert dashboard_module.app.test_client().get("/api/decisions").status_code == 200


def test_simulation_and_live_execution_are_mutually_exclusive(monkeypatch):
    client = dashboard_module.app.test_client()
    config = dashboard_module.controller.config

    monkeypatch.setattr(config, "simulation_mode", True)
    res = client.post("/api/controls/live-execution", json={"enable": True})
    assert res.status_code == 409
    assert config.enable_live_execution is False

    monkeypatch.setattr(config, "dry_run", False)
    monkeypatch.setattr(config, "enable_live_execution", True)
    res = client.post("/api/controls/simulate-metric",
                      json={"metric_name": "cpu_utilization_percent", "value": 99})
    assert res.status_code == 409










