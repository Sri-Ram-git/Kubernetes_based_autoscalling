"""
Tests for Phase 4: Policy Evaluation and Comparison Engine.
Verifies side-by-side policy evaluation against recorded telemetry,
metric calculation (deltas, trajectories, trigger frequency),
strict cluster isolation (assert zero live Kubernetes mutations),
and divergence detection between baseline and candidate policies.
"""

from pathlib import Path
import pytest
import yaml

from controller.replay_engine import ReplayEngine
from dashboard.app import app


@pytest.fixture
def replay_engine():
    return ReplayEngine(
        raw_datasets_dir="experimental_evaluation/raw",
        policies_path="policies/scaling-policies.yaml",
    )


@pytest.fixture
def baseline_yaml():
    with open("policies/scaling-policies.yaml", "r", encoding="utf-8") as f:
        return f.read()


@pytest.fixture
def aggressive_candidate_yaml(baseline_yaml):
    """Candidate policy with shorter 15s cooldowns, enabling faster responsive scaling out under load."""
    doc = yaml.safe_load(baseline_yaml)
    for p in doc.get("policies", []):
        if p.get("action") == "SCALE_OUT":
            p["cooldown_seconds"] = 15
    return yaml.dump(doc)


@pytest.fixture
def conservative_candidate_yaml(baseline_yaml):
    """Candidate policy that disables RPS policy and raises CPU threshold, triggering fewer scale-outs."""
    doc = yaml.safe_load(baseline_yaml)
    for p in doc.get("policies", []):
        if p.get("id") == "RPS_HIGH_TRAFFIC":
            p["enabled"] = False
        elif "cpu" in p.get("metric", "").lower():
            p["threshold"] = 99.0
    return yaml.dump(doc)


def test_equivalent_policy_behavior_detection(replay_engine, baseline_yaml):
    """Comparing baseline policies against identical YAML should yield zero differences and EQUIVALENT verdict."""
    res = replay_engine.compare_policies(
        session_id="phase6_spike_p1_KubePilot",
        candidate_policy_yaml=baseline_yaml,
        max_frames=60,
    )

    assert res["success"] is True
    assert res["summary_verdict"] == "EQUIVALENT_BEHAVIOR"
    assert res["deltas"]["differences_count"] == 0
    assert res["deltas"]["scale_out_delta"] == 0
    assert res["deltas"]["peak_replicas_delta"] == 0
    assert res["safety_verification"]["live_kubernetes_mutations"] == 0


def test_divergent_aggressive_policy_detection(replay_engine, aggressive_candidate_yaml):
    """Aggressive policy with lower thresholds should trigger more scale-outs than baseline."""
    res = replay_engine.compare_policies(
        session_id="phase6_spike_p1_KubePilot",
        candidate_policy_yaml=aggressive_candidate_yaml,
        max_frames=80,
    )

    assert res["success"] is True
    assert res["summary_verdict"] == "MORE_RESPONSIVE_SCALE_OUT"
    assert res["deltas"]["scale_out_delta"] > 0
    assert res["deltas"]["differences_count"] > 0

    # Ensure differences contain explanatory rationale
    diff = res["differences"][0]
    assert "frame_index" in diff
    assert "difference_explanation" in diff


def test_divergent_conservative_policy_detection(replay_engine, conservative_candidate_yaml):
    """Conservative policy should trigger fewer scale-outs than baseline across evaluation window."""
    res = replay_engine.compare_policies(
        session_id="phase6_spike_p1_KubePilot",
        candidate_policy_yaml=conservative_candidate_yaml,
        max_frames=100,
    )

    assert res["success"] is True
    assert res["summary_verdict"] == "MORE_CONSERVATIVE"
    assert res["candidate_metrics"]["scale_out_count"] < res["baseline_metrics"]["scale_out_count"]


def test_strict_isolation_zero_kubernetes_mutations(replay_engine, aggressive_candidate_yaml, monkeypatch):
    """
    CRITICAL ISOLATION GATE:
    Verify that policy comparison NEVER calls KubernetesExecutor or mutates cluster.
    """
    import controller.kubernetes_executor as k8s_mod

    def forbidden_mutation(*args, **kwargs):
        raise RuntimeError("FATAL: Live cluster mutation called during policy comparison evaluation!")

    monkeypatch.setattr(k8s_mod.KubernetesExecutor, "execute_scaling", forbidden_mutation)

    res = replay_engine.compare_policies(
        session_id="phase6_spike_p1_KubePilot",
        candidate_policy_yaml=aggressive_candidate_yaml,
        max_frames=50,
    )

    assert res["safety_verification"]["live_kubernetes_mutations"] == 0
    assert res["safety_verification"]["cluster_isolation_intact"] is True


def test_invalid_candidate_yaml_handling(replay_engine):
    """Verify validation errors are cleanly reported when invalid candidate YAML is provided."""
    # Invalid YAML syntax
    with pytest.raises(ValueError, match="Invalid candidate policy configuration"):
        replay_engine.compare_policies(
            session_id="phase6_spike_p1_KubePilot",
            candidate_policy_yaml=":::bad yaml!:::",
        )

    # Empty candidate YAML
    with pytest.raises(ValueError, match="must not be empty"):
        replay_engine.compare_policies(
            session_id="phase6_spike_p1_KubePilot",
            candidate_policy_yaml="",
        )


def test_api_replay_compare_endpoint(aggressive_candidate_yaml):
    """Verify POST /api/replay/compare REST endpoint execution."""
    app.config["TESTING"] = True
    with app.test_client() as client:
        res = client.post("/api/replay/compare", json={
            "session_id": "phase6_spike_p1_KubePilot",
            "candidate_policies_yaml": aggressive_candidate_yaml,
            "max_frames": 40,
        })
        assert res.status_code == 200
        data = res.get_json()
        assert data["success"] is True
        assert "deltas" in data
        assert "baseline_metrics" in data
        assert "candidate_metrics" in data
        assert "trajectories" in data


def test_phase4_gate_side_by_side_policy_differences(replay_engine, aggressive_candidate_yaml):
    """
    Phase 4 Gate:
    Demonstrate a side-by-side policy comparison against recorded telemetry showing
    measurable differences in decisions, scaling actions or replica counts.
    """
    res = replay_engine.compare_policies(
        session_id="phase6_spike_p1_KubePilot",
        candidate_policy_yaml=aggressive_candidate_yaml,
        max_frames=100,
    )

    assert res["success"] is True
    # Measurable differences in decisions
    assert res["deltas"]["differences_count"] > 0
    # Measurable difference in scale out count
    assert res["deltas"]["scale_out_delta"] != 0
    # Measurable trajectory data
    assert len(res["trajectories"]["baseline"]) == 100
    assert len(res["trajectories"]["candidate"]) == 100
    # Absolute zero cluster harm
    assert res["safety_verification"]["live_kubernetes_mutations"] == 0
