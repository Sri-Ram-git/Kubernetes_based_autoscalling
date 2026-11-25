"""
Scaling Strategy Coordinator.
Project ID: 357 | Alliance University, Bengaluru

Strict requirement:
- Clear controller ownership: direct Deployment replica control.
- Avoids simultaneous competing writes to the same replica field.
- Checks and guards against competing native HPA instances on the target workload.
"""

import logging
from typing import Any, Dict, Optional, Tuple

from controller.guardrails import GuardrailEngine, GuardrailResult
from controller.kubernetes_executor import ExecutionResult, KubernetesExecutor
from controller.capacity_validator import CapacityOutcome, CapacityValidator

logger = logging.getLogger("autoscaler.strategy_coordinator")

try:
    from kubernetes import client
    from kubernetes.client.rest import ApiException
    AUTOSCALING_API_AVAILABLE = True
except ImportError:
    AUTOSCALING_API_AVAILABLE = False


class StrategyCoordinator:
    """Coordinates scaling strategy execution and validates exclusive ownership."""

    def __init__(
        self,
        executor: KubernetesExecutor,
        guardrail_engine: GuardrailEngine,
        enforce_exclusive_ownership: bool = True,
        capacity_validator: Optional[CapacityValidator] = None,
        shadow_mode: bool = False,
    ):
        self.executor = executor
        self.guardrail_engine = guardrail_engine
        self.enforce_exclusive_ownership = enforce_exclusive_ownership
        self.capacity_validator = capacity_validator or getattr(executor, "capacity_validator", None)
        self.shadow_mode = shadow_mode
        self._autoscaling_v2_api = None
        self._ensure_autoscaling_api()

    def _ensure_autoscaling_api(self) -> bool:
        """Creates the HPA client once the executor is connected (also after late reconnects)."""
        if not AUTOSCALING_API_AVAILABLE or not self.executor._connected:
            return False
        if not self._autoscaling_v2_api and self.executor._apps_v1_api:
            try:
                self._autoscaling_v2_api = client.AutoscalingV2Api(self.executor._apps_v1_api.api_client)
            except Exception:
                self._autoscaling_v2_api = None
        return self._autoscaling_v2_api is not None

    def get_hpa_state(self, target_name: Optional[str] = None) -> Optional[Dict[str, Any]]:
        """
        Inspects the namespace for any native HorizontalPodAutoscaler targeting this deployment.
        Returns detailed HPA status dict or None if absent.
        """
        if not self._ensure_autoscaling_api():
            return None

        name_to_match = target_name or self.executor.deployment_name

        try:
            hpas = self._autoscaling_v2_api.list_namespaced_horizontal_pod_autoscaler(
                namespace=self.executor.namespace,
                _request_timeout=1.5,
            )
            for hpa in hpas.items:
                target_ref = hpa.spec.scale_target_ref
                if (
                    target_ref.kind == "Deployment"
                    and target_ref.name == name_to_match
                ):
                    last_scale_ts = None
                    if getattr(hpa.status, "last_scale_time", None):
                        try:
                            last_scale_ts = hpa.status.last_scale_time.timestamp()
                        except Exception:
                            last_scale_ts = str(hpa.status.last_scale_time)

                    return {
                        "name": hpa.metadata.name,
                        "min_replicas": hpa.spec.min_replicas,
                        "max_replicas": hpa.spec.max_replicas,
                        "desired_replicas": getattr(hpa.status, "desired_replicas", None),
                        "current_replicas": getattr(hpa.status, "current_replicas", None),
                        "last_scale_time": last_scale_ts,
                    }
            return None
        except Exception as e:
            logger.debug("HPA query skipped or failed: %s", e)
            return None

    def check_competing_hpa(self) -> Tuple[bool, Optional[str]]:
        """
        Inspects the namespace for any native HorizontalPodAutoscaler targeting this deployment.
        Returns (has_conflict, description).
        """
        if not self._ensure_autoscaling_api():
            return False, None

        try:
            hpas = self._autoscaling_v2_api.list_namespaced_horizontal_pod_autoscaler(
                namespace=self.executor.namespace,
                _request_timeout=1.5,
            )
            for hpa in hpas.items:
                target_ref = hpa.spec.scale_target_ref
                if (
                    target_ref.kind == "Deployment"
                    and target_ref.name == self.executor.deployment_name
                ):
                    return True, (
                        f"Conflict detected: Native HPA '{hpa.metadata.name}' is already targeting "
                        f"Deployment '{self.executor.deployment_name}'. Competing writes prohibited."
                    )
            return False, None
        except Exception as e:
            logger.warning("HPA ownership check failed: %s", e)
            if self.guardrail_engine.dry_run is False:
                # Fail closed: never mutate replicas when ownership cannot be verified.
                return True, f"Unable to verify HPA ownership; live scaling blocked ({str(e)[:120]})."
            return False, None

    def coordinate_and_execute(
        self,
        proposed_action: str,
        current_replicas: int,
        target_replicas: int,
        replica_delta: int,
    ) -> Tuple[GuardrailResult, ExecutionResult]:
        """
        Coordinates guardrail validation and delegates approved actions to Kubernetes executor.
        """
        # Step 1: Check competing ownership
        if self.shadow_mode:
            # Shadow mode passively observes the HPA without raising ownership conflicts or modifying cluster
            hpa_info = self.get_hpa_state()
            if hpa_info:
                logger.debug(
                    "Shadow Mode: Native HPA '%s' active (desired=%s, current=%s). Evaluating policies without mutation.",
                    hpa_info["name"], hpa_info["desired_replicas"], hpa_info["current_replicas"],
                )
        elif self.enforce_exclusive_ownership:
            has_conflict, conflict_msg = self.check_competing_hpa()
            if has_conflict:
                logger.error("Ownership conflict: %s", conflict_msg)
                guardrail_res = GuardrailResult(
                    approved=False,
                    action="REJECTED",
                    original_target_replicas=target_replicas,
                    authorized_target_replicas=current_replicas,
                    replica_delta=0,
                    clamped=False,
                    rejection_reason=conflict_msg,
                    is_dry_run=self.guardrail_engine.dry_run,
                    authorization_note="Action rejected: Competing native HPA detected.",
                )
                exec_res = ExecutionResult(
                    success=False,
                    dry_run=self.guardrail_engine.dry_run,
                    initial_replicas=current_replicas,
                    target_replicas=current_replicas,
                    confirmed_replicas=current_replicas,
                    action_type="HOLD",
                    message="Execution aborted due to competing autoscaler ownership conflict.",
                    error=conflict_msg,
                )
                return guardrail_res, exec_res

        # Step 1.5: Prevent repeated scaling actions while a previous action is pending verification
        if hasattr(self.executor, "check_pending_verification") and callable(self.executor.check_pending_verification):
            try:
                is_pending, pending_reason = self.executor.check_pending_verification()
                if is_pending is True and proposed_action in ("SCALE_OUT", "SCALE_IN"):
                    hold_msg = f"Action held: previous scaling action is pending verification ({pending_reason})."
                    guardrail_res = GuardrailResult(
                        approved=False,
                        action="HOLD",
                        original_target_replicas=target_replicas,
                        authorized_target_replicas=current_replicas,
                        replica_delta=0,
                        clamped=False,
                        rejection_reason=hold_msg,
                        is_dry_run=self.guardrail_engine.dry_run,
                        authorization_note=hold_msg,
                    )
                    exec_res = ExecutionResult(
                        success=False,
                        dry_run=self.guardrail_engine.dry_run,
                        initial_replicas=current_replicas,
                        target_replicas=current_replicas,
                        confirmed_replicas=current_replicas,
                        action_type="HOLD",
                        message=hold_msg,
                        error="PendingVerification",
                    )
                    return guardrail_res, exec_res
            except Exception as e:
                logger.debug("Pending verification check skipped: %s", e)

        # Step 2: Validate against operational guardrails
        guardrail_result = self.guardrail_engine.validate_action(
            proposed_action=proposed_action,
            current_replicas=current_replicas,
            target_replicas=target_replicas,
            replica_delta=replica_delta,
        )

        if not guardrail_result.approved or guardrail_result.action in ("HOLD", "REJECTED"):
            # Guardrails withheld or rejected execution
            exec_result = ExecutionResult(
                success=True if guardrail_result.action == "HOLD" else False,
                dry_run=guardrail_result.is_dry_run,
                initial_replicas=current_replicas,
                target_replicas=guardrail_result.authorized_target_replicas,
                confirmed_replicas=current_replicas,
                action_type=guardrail_result.action,
                message=guardrail_result.authorization_note,
                error=guardrail_result.rejection_reason,
            )
            return guardrail_result, exec_result

        # Step 2.5: Pre-scaling capacity validation for approved scale-out actions
        is_scale_out = (proposed_action == "SCALE_OUT" or guardrail_result.replica_delta > 0)
        if (
            is_scale_out
            and guardrail_result.approved
            and self.capacity_validator
            and self.executor._connected
        ):
            cap_res = self.capacity_validator.validate_scale_out(delta=guardrail_result.replica_delta)
            if not cap_res.is_sufficient:
                rejection_msg = f"Scale-out blocked by capacity guardrail: {cap_res.message} (Outcome: {cap_res.outcome.value})"
                logger.warning(rejection_msg)
                guardrail_res = GuardrailResult(
                    approved=False,
                    action="REJECTED",
                    original_target_replicas=target_replicas,
                    authorized_target_replicas=current_replicas,
                    replica_delta=0,
                    clamped=False,
                    rejection_reason=rejection_msg,
                    is_dry_run=guardrail_result.is_dry_run,
                    authorization_note=rejection_msg,
                )
                exec_res = ExecutionResult(
                    success=False,
                    dry_run=guardrail_result.is_dry_run,
                    initial_replicas=current_replicas,
                    target_replicas=current_replicas,
                    confirmed_replicas=current_replicas,
                    action_type="HOLD",
                    message=rejection_msg,
                    error=cap_res.outcome.value,
                )
                return guardrail_res, exec_res

        # Step 3: Route approved action to Kubernetes executor
        dry_run_flag = True if self.shadow_mode else guardrail_result.is_dry_run
        exec_result = self.executor.execute_scaling(
            action=proposed_action,
            target_replicas=guardrail_result.authorized_target_replicas,
            dry_run=dry_run_flag,
        )

        return guardrail_result, exec_result
