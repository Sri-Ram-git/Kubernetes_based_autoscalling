"""
Shadow Mode and HPA Coexistence Live Verification Script
Project ID: 357 | Alliance University, Bengaluru
Auditor: Independent Systems QA Auditor
"""

import json
import logging
import subprocess
import time
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from controller.config import ControllerConfig
from controller.main import AutoscalingController
from controller.kubernetes_executor import KubernetesExecutor

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("audit.shadow_mode")


def run_shadow_audit():
    results = {}
    
    # 1. Apply baseline HPA to Minikube
    logger.info("Applying baseline HPA to autoscaling-demo...")
    apply_res = subprocess.run(
        ["kubectl", "apply", "-f", "k8s/baseline-hpa.yaml"],
        capture_output=True, text=True, check=True
    )
    logger.info("Kubectl apply output: %s", apply_res.stdout.strip())
    time.sleep(2)

    # 2. Verify HPA is running
    hpa_get = subprocess.run(
        ["kubectl", "get", "hpa", "sample-web-app", "-n", "autoscaling-demo", "-o", "json"],
        capture_output=True, text=True, check=True
    )
    hpa_data = json.loads(hpa_get.stdout)
    hpa_name = hpa_data["metadata"]["name"]
    logger.info("Verified active HPA in cluster: %s (target: %s)",
                hpa_name, hpa_data["spec"]["scaleTargetRef"]["name"])
    
    # 3. Test Active Mode Ownership Protection (Split-Brain Prevention)
    logger.info("Testing Standard Mode HPA Conflict Detection...")
    cfg_active = ControllerConfig.load("policies/scaling-policies.yaml")
    cfg_active.dry_run = False
    cfg_active.enable_live_execution = True
    cfg_active.shadow_mode = False
    
    ctrl_active = AutoscalingController(config=cfg_active)
    cycle_active = ctrl_active.run_single_cycle()
    
    guardrail_act = cycle_active["guardrail"]["action"]
    rejection = cycle_active["guardrail"].get("rejection_reason")
    logger.info("Standard Mode Conflict Guardrail: action=%s, reason=%s", guardrail_act, rejection)
    
    active_conflict_prevented = (
        guardrail_act in ("REJECTED", "HOLD")
        and rejection is not None
        and "HPA" in rejection
    )
    results["hpa_conflict_prevention"] = {
        "pass": active_conflict_prevented,
        "guardrail_action": guardrail_act,
        "rejection_reason": rejection,
    }

    # 4. Test Shadow Mode Passive Evaluation & Comparison
    logger.info("Testing Shadow Mode Passive Evaluation...")
    cfg_shadow = ControllerConfig.load("policies/scaling-policies.yaml")
    cfg_shadow.shadow_mode = True
    cfg_shadow.dry_run = True  # Shadow mode is always passive
    
    ctrl_shadow = AutoscalingController(config=cfg_shadow)
    cycle_shadow = ctrl_shadow.run_single_cycle()
    
    is_shadow = cycle_shadow.get("shadow_mode", False)
    shadow_comp = cycle_shadow.get("shadow_comparison") or {}
    logger.info("Shadow Mode Evaluation: is_shadow=%s, comparison=%s", is_shadow, shadow_comp)
    
    shadow_verified = (
        is_shadow is True
        and shadow_comp.get("hpa_detected") is True
        and shadow_comp.get("hpa_name") == "sample-web-app"
        and shadow_comp.get("kubepilot_action") == "SCALE_OUT"
    )
    results["shadow_mode_evaluation"] = {
        "pass": shadow_verified,
        "is_shadow": is_shadow,
        "hpa_detected": shadow_comp.get("hpa_detected"),
        "hpa_name": shadow_comp.get("hpa_name"),
        "kubepilot_action": shadow_comp.get("kubepilot_action"),
        "hpa_action": shadow_comp.get("hpa_action"),
        "outcome": shadow_comp.get("outcome"),
        "summary": shadow_comp.get("summary"),
    }

    # 5. Verify Zero Cluster Mutation
    executor = KubernetesExecutor(namespace="autoscaling-demo", deployment_name="sample-web-app")
    workload = executor.get_workload_state()
    logger.info("Workload Replicas after Shadow Evaluation: desired=%d, ready=%d",
                workload.desired_replicas, workload.ready_replicas)
    zero_mutations = (workload.desired_replicas == 2 and workload.ready_replicas == 2)
    results["zero_cluster_mutation"] = {
        "pass": zero_mutations,
        "desired_replicas": workload.desired_replicas,
        "ready_replicas": workload.ready_replicas,
    }

    # 6. Cleanup: Remove baseline HPA
    logger.info("Cleaning up baseline HPA...")
    del_res = subprocess.run(
        ["kubectl", "delete", "-f", "k8s/baseline-hpa.yaml"],
        capture_output=True, text=True, check=True
    )
    logger.info("Kubectl delete output: %s", del_res.stdout.strip())
    results["cleanup_hpa"] = {"pass": True, "output": del_res.stdout.strip()}

    print("\n================ SHADOW MODE AUDIT RESULTS ================")
    print(json.dumps(results, indent=2))
    return results


if __name__ == "__main__":
    run_shadow_audit()
