"""
Integration tests for Replay Dashboard endpoints and replay execution.
Verifies /replay page rendering, REST endpoints, playback controls, and cluster isolation.
"""

import pytest
from dashboard.app import app
import dashboard.app as dashboard_module


@pytest.fixture
def client():
    app.config["TESTING"] = True
    with app.test_client() as client:
        yield client


def test_replay_page_route(client):
    """Verify /replay page loads with session selector and control panels."""
    res = client.get("/replay")
    assert res.status_code == 200
    html = res.data.decode("utf-8")
    assert "replay-session-select" in html
    assert "btn-replay-step" in html
    assert "btn-replay-run" in html
    assert "replay-frame-slider" in html
    assert "replay-proposals-table" in html
    assert "replay-divergence-table" in html


def test_api_replay_sessions(client):
    """Verify GET /api/replay/sessions lists real experimental recordings."""
    res = client.get("/api/replay/sessions")
    assert res.status_code == 200
    data = res.get_json()
    assert data["success"] is True
    assert data["total"] > 0
    sessions = data["sessions"]
    ids = [s["session_id"] for s in sessions]
    assert "phase6_spike_p1_KubePilot" in ids


def test_api_replay_load_and_step(client):
    """Verify loading dataset and stepping through frames via REST API."""
    # Load session
    load_res = client.post("/api/replay/load", json={"session_id": "phase6_spike_p1_KubePilot"})
    assert load_res.status_code == 200
    status = load_res.get_json()["status"]
    assert status["session_id"] == "phase6_spike_p1_KubePilot"
    assert status["current_frame_index"] == 0

    # Step frame
    step_res = client.post("/api/replay/step")
    assert step_res.status_code == 200
    step_data = step_res.get_json()
    assert step_data["success"] is True
    assert step_data["frame_index"] == 0
    trace = step_data["trace"]
    assert trace["decision_source"] == "REPLAY"
    assert trace["mode"] == "REPLAY"
    assert trace["execution_status"] == "REPLAY_SIMULATED_NO_CLUSTER_MUTATION"
    assert trace["verification_status"] == "VERIFIED_ISOLATED"


def test_api_replay_run_and_reset(client):
    """Verify running continuous replay and resetting state via REST API."""
    client.post("/api/replay/load", json={"session_id": "phase6_spike_p1_KubePilot"})

    # Run 30 frames
    run_res = client.post("/api/replay/run", json={"max_frames": 30})
    assert run_res.status_code == 200
    run_data = run_res.get_json()
    assert run_data["success"] is True
    assert run_data["frames_evaluated"] == 30
    assert run_data["safety_verification"]["live_kubernetes_mutations"] == 0

    # Reset
    reset_res = client.post("/api/replay/reset")
    assert reset_res.status_code == 200
    reset_status = reset_res.get_json()["status"]
    assert reset_status["current_frame_index"] == 0
    assert reset_status["virtual_replicas"] == reset_status["initial_replicas"]
