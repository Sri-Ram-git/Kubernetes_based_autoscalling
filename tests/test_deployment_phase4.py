"""
Phase 4 Regression Tests: Deployment wiring, Kubernetes failure handling,
RBAC scoping, decision logging persistence, and dashboard security.
"""

import json
import os
import tempfile
import time
from pathlib import Path
from unittest.mock import MagicMock

import pytest
import yaml

from controller.capacity_validator import CapacityOutcome, CapacityValidationResult
from controller.decision_controller import DecisionController
from controller.decision_logger import DecisionLogger
from controller.guardrails import GuardrailEngine
from controller.policy_engine import PolicyEngine
from controller.strategy_coordinator import StrategyCoordinator
from dashboard.app import app


# ==============================================================================
# Area 1: PVC Deployment Wiring
# ==============================================================================

def test_makefile_contains_pvc_dependency():
    """Verifies that the Makefile includes k8s/policies-pvc.yaml before controller deployment."""
    makefile_path = Path("Makefile")
    assert makefile_path.exists(), "Makefile must exist at repository root"
    content = makefile_path.read_text(encoding="utf-8")

    assert "kubectl apply -f k8s/policies-pvc.yaml" in content, (
        "Makefile minikube-deploy must apply k8s/policies-pvc.yaml"
    )
    # Ensure PVC is applied before controller deployment
    pvc_idx = content.find("k8s/policies-pvc.yaml")
    ctrl_idx = content.find("k8s/controller-deployment.yaml")
    assert pvc_idx < ctrl_idx, "k8s/policies-pvc.yaml must be applied before k8s/controller-deployment.yaml"


# ==============================================================================
# Area 2: RBAC Least-Privilege Scoping
# ==============================================================================

def test_rbac_cluster_role_contains_node_and_pod_permissions():
    """
    Verifies that ClusterRole 'autoscaling-controller-node-reader' grants
    cluster-wide read access to nodes and pods for CapacityValidator.
    """
    rbac_path = Path("k8s/controller-rbac.yaml")
    assert rbac_path.exists()
    docs = list(yaml.safe_load_all(rbac_path.read_text(encoding="utf-8")))

    cluster_roles = [d for d in docs if d and d.get("kind") == "ClusterRole"]
    node_reader = next((cr for cr in cluster_roles if cr["metadata"]["name"] == "autoscaling-controller-node-reader"), None)
    assert node_reader is not None, "ClusterRole autoscaling-controller-node-reader must exist"

    rules = node_reader.get("rules", [])
    has_nodes = False
    has_pods = False
    for rule in rules:
        if "nodes" in rule.get("resources", []):
            assert "get" in rule.get("verbs", [])
            assert "list" in rule.get("verbs", [])
            has_nodes = True
        if "pods" in rule.get("resources", []):
            assert "get" in rule.get("verbs", [])
            assert "list" in rule.get("verbs", [])
            has_pods = True

    assert has_nodes, "ClusterRole must grant read access on nodes"
    assert has_pods, "ClusterRole must grant read access on pods for capacity request evaluation"


# ==============================================================================
# Area 3 & 4: Safety Checks Failing Safe on API Connectivity Errors
# ==============================================================================

def test_capacity_validation_fails_safe_on_unknown_outcome():
    """
    Verifies that when CapacityValidator returns CAPACITY_UNKNOWN (due to API failure/timeout),
    StrategyCoordinator REJECTS the scale-out action rather than failing open.
    """
    mock_executor = MagicMock()
    mock_executor._connected = True
    mock_executor.namespace = "autoscaling-demo"
    mock_executor.deployment_name = "sample-web-app"
    mock_executor._apps_v1_api = None

    guardrails = GuardrailEngine(
        min_replicas=1, max_replicas=10, max_scale_step_up=2, dry_run=False, enable_live_execution=True
    )

    mock_validator = MagicMock()
    mock_validator.validate_scale_out.return_value = CapacityValidationResult(
        outcome=CapacityOutcome.CAPACITY_UNKNOWN,
        is_sufficient=False,
        requested_replicas_delta=2,
        pod_cpu_m=100,
        pod_memory_bytes=134217728,
        total_additional_cpu_m=200,
        total_additional_memory_bytes=268435456,
        message="Kubernetes node query timed out; capacity unknown.",
    )

    coordinator = StrategyCoordinator(
        executor=mock_executor,
        guardrail_engine=guardrails,
        enforce_exclusive_ownership=False,
        capacity_validator=mock_validator,
    )

    guard_res, exec_res = coordinator.coordinate_and_execute(
        proposed_action="SCALE_OUT",
        current_replicas=2,
        target_replicas=4,
        replica_delta=2,
    )

    # Must fail safe: action rejected, no mutation delegated
    assert guard_res.approved is False
    assert guard_res.action == "REJECTED"
    assert "Scale-out blocked by capacity guardrail" in guard_res.rejection_reason
    assert "CAPACITY_UNKNOWN" in guard_res.rejection_reason
    assert exec_res.success is False
    assert exec_res.error == "CAPACITY_UNKNOWN"
    mock_executor.execute_scaling.assert_not_called()


# ==============================================================================
# Area 5: Cooldown and State Synchronization Between Processes
# ==============================================================================

def test_decision_controller_synchronizes_cooldown_from_logger():
    """
    Verifies that DecisionController updates its cooldown and direction timestamps
    from recent executed actions recorded in the shared decision audit log.
    """
    with tempfile.TemporaryDirectory() as tmpdir:
        log_file = os.path.join(tmpdir, "decisions.jsonl")
        logger_inst = DecisionLogger(log_file_path=log_file)

        # Log an executed scale-out action
        now_time = 5000.0
        logger_inst.log_cycle(
            decision={
                "action": "SCALE_OUT",
                "current_replicas": 2,
                "proposed_replica_delta": 2,
                "target_replicas": 4,
                "selected_policy_id": "CPU_HIGH_LOAD",
                "selected_policy_name": "High CPU Scale Out",
                "priority": 80,
                "explanation": "Scale out approved.",
                "cooldown_active": False,
                "cooldown_remaining_seconds": 0.0,
                "competing_proposals": [],
                "telemetry_summary": {},
            },
            guardrail_result={
                "approved": True,
                "action": "EXECUTE",
                "original_target_replicas": 4,
                "authorized_target_replicas": 4,
                "replica_delta": 2,
                "clamped": False,
                "rejection_reason": None,
                "is_dry_run": False,
                "authorization_note": "Approved.",
            },
            execution_result={
                "success": True,
                "dry_run": False,
                "initial_replicas": 2,
                "target_replicas": 4,
                "confirmed_replicas": 4,
                "action_type": "SCALE_OUT",
                "message": "Scale-out applied.",
                "error": None,
                "patch_applied": True,
            },
        )

        engine = PolicyEngine()
        ctrl = DecisionController(policy_engine=engine, default_cooldown_seconds=60.0)
        assert ctrl.last_action_timestamp is None

        # Synchronize with the logger
        ctrl.sync_with_logger(logger_inst)

        assert ctrl.last_action_direction == "SCALE_OUT"
        assert ctrl.last_action_policy == "CPU_HIGH_LOAD"
        assert ctrl.last_scale_out_timestamp is not None


# ==============================================================================
# Area 6: Decision Log File Reloading Across Processes
# ==============================================================================

def test_decision_logger_reloads_external_file_updates():
    """
    Verifies that DecisionLogger detects on-disk file updates and returns
    records written by an external process.
    """
    with tempfile.TemporaryDirectory() as tmpdir:
        log_file = os.path.join(tmpdir, "decisions.jsonl")
        logger_inst = DecisionLogger(log_file_path=log_file)

        initial_records = logger_inst.get_recent_decisions()
        assert len(initial_records) == 0

        # Simulate external controller process appending a record to the shared file
        external_record = {
            "id": "eval-external-1234",
            "evaluation_id": "eval-external-1234",
            "timestamp": "2026-11-23T12:00:00+00:00",
            "target_namespace": "autoscaling-demo",
            "target_deployment": "sample-web-app",
            "status": "EXECUTED",
            "action": "SCALE_OUT",
            "proposed_action": "SCALE_OUT",
            "replica_delta": 1,
            "previous_replicas": 2,
            "resulting_replicas": 3,
            "policy_id": "CPU_HIGH_LOAD",
            "explanation": "External scale out executed.",
        }

        time.sleep(0.01)  # Ensure distinct mtime
        with open(log_file, "a", encoding="utf-8") as f:
            f.write(json.dumps(external_record) + "\n")

        # Calling get_recent_decisions should now pick up the external record
        reloaded = logger_inst.get_recent_decisions(limit=10)
        assert len(reloaded) >= 1
        assert reloaded[0]["id"] == "eval-external-1234"
        assert reloaded[0]["policy_id"] == "CPU_HIGH_LOAD"


# ==============================================================================
# Area 7: Monitoring Configuration Hygiene
# ==============================================================================

def test_prometheus_local_config_no_hardcoded_pod_hash():
    """
    Verifies that monitoring/prometheus.yml does not contain a hardcoded
    specific pod instance hash label.
    """
    prom_yml_path = Path("monitoring/prometheus.yml")
    assert prom_yml_path.exists()
    content = prom_yml_path.read_text(encoding="utf-8")

    assert "sample-web-app-5858cfd795-x9z4p" not in content, (
        "monitoring/prometheus.yml must not contain hardcoded pod replica hash"
    )
    assert "sample-app:8080" in content, (
        "monitoring/prometheus.yml should target container DNS for compose/cluster deployment"
    )


# ==============================================================================
# Area 8: Protected Dashboard Endpoints
# ==============================================================================

def test_dashboard_mutating_endpoints_require_api_key_when_configured():
    """
    Verifies that when DASHBOARD_API_KEY is configured, mutating endpoints
    reject unauthenticated requests with 401 Unauthorized, and allow authenticated ones.
    """
    test_key = "secret-kubepilot-key-999"
    app.config["TESTING"] = True
    app.config["DASHBOARD_API_KEY"] = test_key
    app.config["DASHBOARD_READ_ONLY"] = False

    with app.test_client() as client:
        try:
            # 1. Unauthenticated scale attempt -> 401
            res_no_auth = client.post("/api/workloads/scale", json={"target_replicas": 3})
            assert res_no_auth.status_code == 401
            assert "Unauthorized" in res_no_auth.get_json()["error"]

            # 2. Unauthenticated evaluate attempt -> 401
            res_eval_no_auth = client.post("/api/evaluate")
            assert res_eval_no_auth.status_code == 401

            # 3. Authenticated request with wrong key -> 401
            res_wrong_key = client.post(
                "/api/evaluate",
                headers={"X-API-Key": "wrong-key"}
            )
            assert res_wrong_key.status_code == 401

            # 4. Authenticated evaluate request with valid X-API-Key -> 200
            res_valid_key = client.post(
                "/api/evaluate",
                headers={"X-API-Key": test_key}
            )
            assert res_valid_key.status_code == 200

            # 5. Authenticated evaluate request with valid Authorization Bearer -> 200
            res_bearer = client.post(
                "/api/evaluate",
                headers={"Authorization": f"Bearer {test_key}"}
            )
            assert res_bearer.status_code == 200

            # 6. Read-only endpoints remain accessible without API key
            res_status = client.get("/api/status")
            assert res_status.status_code == 200

            res_metrics = client.get("/api/metrics")
            assert res_metrics.status_code == 200

        finally:
            app.config["DASHBOARD_API_KEY"] = ""


def test_dashboard_endpoints_blocked_in_read_only_mode():
    """
    Verifies that when DASHBOARD_READ_ONLY is True, mutating endpoints
    are strictly rejected with 403 Forbidden.
    """
    app.config["TESTING"] = True
    app.config["DASHBOARD_READ_ONLY"] = True

    with app.test_client() as client:
        try:
            res_scale = client.post("/api/workloads/scale", json={"target_replicas": 3})
            assert res_scale.status_code == 403
            assert "read-only observer mode" in res_scale.get_json()["error"]

            res_eval = client.post("/api/evaluate")
            assert res_eval.status_code == 403

            res_cooldown = client.post("/api/controls/reset-cooldown")
            assert res_cooldown.status_code == 403

            # GET requests still succeed
            res_status = client.get("/api/status")
            assert res_status.status_code == 200

        finally:
            app.config["DASHBOARD_READ_ONLY"] = False
