"""
Test isolation for the whole suite.

Tests must never read or mutate a developer's real cluster, Prometheus, policy file
or audit log. Everything is redirected BEFORE any `controller`/`dashboard` module is
imported (ControllerConfig reads the environment at import time).

Set KUBEPILOT_LIVE_TESTS=1 to run against the real cluster configured in kubeconfig;
that opt-in allows tests which patch the target Deployment's replica count.
"""

import os
import shutil
import sys
import tempfile
from pathlib import Path
from unittest.mock import MagicMock

import pytest

# Out-of-scope features (historical replay, policy comparison, export, shadow mode) are not
# part of the documented Project 357 scope; their dashboard integration was removed.
collect_ignore = [
    "test_replay_dashboard_integration.py",
    "test_telemetry_replay.py",
    "test_decision_export.py",
    "test_policy_comparison.py",
    "test_shadow_mode_phase7.py",
]

LIVE_TESTS = os.getenv("KUBEPILOT_LIVE_TESTS", "").lower() in ("1", "true", "yes")

_ROOT = Path(__file__).resolve().parent.parent
_SANDBOX = Path(tempfile.mkdtemp(prefix="kubepilot-tests-"))
shutil.copy(_ROOT / "policies" / "scaling-policies.yaml", _SANDBOX / "scaling-policies.yaml")

os.environ["POLICIES_PATH"] = str(_SANDBOX / "scaling-policies.yaml")
os.environ["LOG_FILE_PATH"] = str(_SANDBOX / "decisions.jsonl")
os.environ["DRY_RUN"] = "true"
os.environ["ENABLE_LIVE_EXECUTION"] = "false"

if not LIVE_TESTS:
    # Unreachable endpoints: a valid kubeconfig pointing at a closed local port.
    _kubeconfig = _SANDBOX / "kubeconfig"
    _kubeconfig.write_text(
        "apiVersion: v1\n"
        "kind: Config\n"
        "current-context: isolated\n"
        "clusters: [{name: isolated, cluster: {server: 'http://127.0.0.1:1'}}]\n"
        "users: [{name: isolated, user: {}}]\n"
        "contexts: [{name: isolated, context: {cluster: isolated, user: isolated}}]\n",
        encoding="utf-8",
    )
    os.environ["KUBECONFIG"] = str(_kubeconfig)
    os.environ["KUBECONFIG_PATH"] = str(_kubeconfig)
    os.environ["PROMETHEUS_URL"] = "http://127.0.0.1:1"


@pytest.fixture
def capacity_ok(monkeypatch):
    """Makes the node capacity guardrail report headroom without querying a cluster."""
    from controller.capacity_validator import CapacityOutcome, CapacityValidator

    monkeypatch.setattr(
        CapacityValidator, "validate_scale_out",
        lambda self, *a, **k: MagicMock(
            is_sufficient=True, outcome=CapacityOutcome.CAPACITY_SUFFICIENT, message="ok",
            **{"to_dict.return_value": {"outcome": "CAPACITY_SUFFICIENT", "is_sufficient": True}},
        ),
    )


@pytest.fixture
def connected_workload(monkeypatch, capacity_ok):
    """Makes every KubernetesExecutor report a healthy 2-replica workload, offline."""
    from controller.kubernetes_executor import KubernetesExecutor, WorkloadState

    def fake_state(self):
        return WorkloadState(
            namespace=self.namespace, name=self.deployment_name,
            desired_replicas=2, current_replicas=2, ready_replicas=2,
            available_replicas=2, unavailable_replicas=0, connected=True,
            status_message="Test double: healthy workload", pods=[],
        )

    monkeypatch.setattr(KubernetesExecutor, "get_workload_state", fake_state)
    # An instance attribute left by an earlier monkeypatch would shadow the class patch.
    dashboard = sys.modules.get("dashboard.app")
    if dashboard:
        executor = dashboard.controller.executor
        monkeypatch.setattr(executor, "get_workload_state", lambda: fake_state(executor))
