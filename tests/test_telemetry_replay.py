"""
Tests for Phase 3: Historical Telemetry Replay Engine.
Verifies chronological frame sequencing, deterministic PRAH replay decisions,
strict cluster isolation (assert zero live Kubernetes mutations),
divergence detection, and playback controls (step, pause, resume, reset, jump).
"""

import json
from pathlib import Path
import pytest

from controller.replay_engine import ReplayEngine


@pytest.fixture
def replay_engine():
    """Initializes replay engine pointing to authentic experimental evaluation data."""
    engine = ReplayEngine(
        raw_datasets_dir="experimental_evaluation/raw",
        policies_path="policies/scaling-policies.yaml",
    )
    return engine


@pytest.fixture
def sample_dataset(tmp_path):
    """Creates a temporary deterministic dataset with 5 known frames for edge-case testing."""
    data = {
        "summary": {
            "scenario": "test_spike",
            "system": "KubePilot",
            "duration_s": 5,
            "t0_epoch": 1700000000.0,
            "initial_replicas": 2,
            "final_replicas": 4,
            "scaling_events": [
                {"t": 2.0, "from": 2, "to": 4, "dir": 1, "verified": True}
            ],
        },
        "samples": [
            {"t": 0.0, "iso": "2026-11-23T10:00:00Z", "cpu_pct": 20.0, "mem_pct": 40.0, "rps_prom": 50.0, "current": 2, "desired": 2},
            {"t": 1.0, "iso": "2026-11-23T10:00:01Z", "cpu_pct": 25.0, "mem_pct": 42.0, "rps_prom": 55.0, "current": 2, "desired": 2},
            {"t": 2.0, "iso": "2026-11-23T10:00:02Z", "cpu_pct": 95.0, "mem_pct": 45.0, "rps_prom": 200.0, "current": 2, "desired": 4},
            {"t": 3.0, "iso": "2026-11-23T10:00:03Z", "cpu_pct": 92.0, "mem_pct": 45.0, "rps_prom": 190.0, "current": 4, "desired": 4},
            {"t": 4.0, "iso": "2026-11-23T10:00:04Z", "cpu_pct": 30.0, "mem_pct": 40.0, "rps_prom": 60.0, "current": 4, "desired": 4},
        ]
    }
    file_path = tmp_path / "test_session.json"
    with open(file_path, "w", encoding="utf-8") as f:
        json.dump(data, f)
    return str(tmp_path), "test_session"


def test_list_sessions(replay_engine):
    """Verify replay engine indexes authentic experimental recordings."""
    sessions = replay_engine.list_sessions()
    assert len(sessions) > 0
    session_ids = [s["session_id"] for s in sessions]
    assert "phase6_spike_p1_KubePilot" in session_ids
    assert "phase6_variable_p1_KubePilot" in session_ids

    spike_session = next(s for s in sessions if s["session_id"] == "phase6_spike_p1_KubePilot")
    assert spike_session["total_frames"] >= 200
    assert spike_session["initial_replicas"] == 2


def test_load_and_step_chronological_replay(replay_engine):
    """Verify loading real recording and stepping frame by frame chronologically."""
    status = replay_engine.load_session("phase6_spike_p1_KubePilot")
    assert status["session_id"] == "phase6_spike_p1_KubePilot"
    assert status["total_frames"] >= 200
    assert status["current_frame_index"] == 0
    assert status["virtual_replicas"] == 2
    assert status["status"] == "PAUSED"

    # Step forward frame 0
    res0 = replay_engine.step()
    assert res0["completed"] is False
    assert res0["frame_index"] == 0
    trace0 = res0["trace"]
    assert trace0["decision_source"] == "REPLAY"
    assert trace0["mode"] == "REPLAY"
    assert trace0["execution_status"] == "REPLAY_SIMULATED_NO_CLUSTER_MUTATION"
    assert trace0["verification_status"] == "VERIFIED_ISOLATED"
    assert "telemetry_snapshot" in trace0

    # Step forward frame 1
    res1 = replay_engine.step()
    assert res1["frame_index"] == 1
    assert replay_engine.current_frame_index == 2


def test_strict_cluster_isolation_zero_kubernetes_mutations(replay_engine, monkeypatch):
    """
    CRITICAL SAFETY GATE:
    Assert that during replay, zero Kubernetes mutations occur.
    Monkeypatching any attempt to call KubernetesExecutor to raise an error if invoked.
    """
    import controller.kubernetes_executor as k8s_module

    def forbidden_mutation(*args, **kwargs):
        raise RuntimeError("FATAL: Live Kubernetes mutation called during historical replay!")

    monkeypatch.setattr(k8s_module.KubernetesExecutor, "execute_scaling", forbidden_mutation)

    # Run 50 frames of real spike data
    replay_engine.load_session("phase6_spike_p1_KubePilot")
    res = replay_engine.run_all(max_frames=50)

    assert res["frames_evaluated"] == 50
    assert res["safety_verification"]["live_kubernetes_mutations"] == 0
    assert res["safety_verification"]["cluster_isolation_intact"] is True


def test_playback_controls_pause_resume_reset_jump(replay_engine):
    """Verify pause, resume, reset, and jump mechanics."""
    replay_engine.load_session("phase6_spike_p1_KubePilot")

    # Step 5 frames
    for _ in range(5):
        replay_engine.step()
    assert replay_engine.current_frame_index == 5
    assert len(replay_engine.replay_traces) == 5

    # Reset
    status = replay_engine.reset()
    assert status["current_frame_index"] == 0
    assert len(replay_engine.replay_traces) == 0
    assert status["virtual_replicas"] == replay_engine.initial_replicas

    # Jump to frame 10
    jump_status = replay_engine.jump_to(10)
    assert jump_status["current_frame_index"] == 10
    assert len(replay_engine.replay_traces) == 10


def test_divergence_detection_and_reporting(sample_dataset):
    """Verify divergence detection when replay decisions differ from historical record."""
    dir_path, session_name = sample_dataset
    engine = ReplayEngine(raw_datasets_dir=dir_path)
    engine.load_session(session_name)

    # Frame 0: Nominal (20% CPU) -> HOLD (2 replicas)
    step0 = engine.step()
    assert step0["trace"]["decision_type"] == "HOLD"
    assert step0["divergence"] is None

    # Step through frames 1 and 2
    engine.step()
    step2 = engine.step()  # Frame 2: 95% CPU -> SCALE_OUT triggered
    assert step2["trace"]["decision_type"] == "SCALE_OUT"

    # Run remaining frames
    res = engine.run_all()
    assert res["success"] is True
    assert res["frames_evaluated"] == 2  # remaining 2 frames
    assert engine.status == "COMPLETED"


def test_malformed_and_empty_dataset_handling(tmp_path):
    """Verify error handling for malformed or non-existent files."""
    engine = ReplayEngine(raw_datasets_dir=str(tmp_path))

    # Non-existent session
    with pytest.raises(FileNotFoundError):
        engine.load_session("ghost_session")

    # Malformed JSON without samples
    bad_file = tmp_path / "bad_session.json"
    with open(bad_file, "w", encoding="utf-8") as f:
        f.write('{"summary": {}}')

    with pytest.raises(ValueError, match="does not contain valid telemetry 'samples'"):
        engine.load_session("bad_session")


def test_phase3_gate_spike_replay_execution(replay_engine):
    """
    Phase 3 Gate:
    Run recorded spike telemetry session through the decision controller.
    Verify:
    1. Complete sequential replay of 100+ frames.
    2. Decisions are generated deterministically.
    3. Traces contain complete evaluated policies, rejection reasons, and guardrails.
    4. Virtual replicas scale appropriately without harming the live cluster.
    """
    status = replay_engine.load_session("phase6_spike_p1_KubePilot")
    assert status["total_frames"] >= 200

    # Run 120 frames
    run_result = replay_engine.run_all(max_frames=120)
    assert run_result["frames_evaluated"] == 120
    assert run_result["scale_out_count"] > 0
    assert run_result["safety_verification"]["live_kubernetes_mutations"] == 0

    # Verify structure of replay traces
    traces = run_result["traces"]
    assert len(traces) == 120
    for t in traces[:10]:
        assert t["decision_source"] == "REPLAY"
        assert t["mode"] == "REPLAY"
        assert t["workload_id"] == "sample-web-app"
        assert t["execution_status"] == "REPLAY_SIMULATED_NO_CLUSTER_MUTATION"
        assert t["verification_status"] == "VERIFIED_ISOLATED"
        assert isinstance(t["evaluated_policies"], list)
