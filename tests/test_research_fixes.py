"""Regression tests for research-audit fixes E1-E4 (cooldown on timeout, scale-in consensus,
per-policy telemetry validity, strict PromQL)."""
import pytest
import time
from unittest.mock import MagicMock

from controller.config import ControllerConfig
from controller.decision_controller import DecisionController
from controller.guardrails import GuardrailResult
from controller.kubernetes_executor import ExecutionResult, KubernetesExecutor
from controller.main import AutoscalingController
from controller.policy_engine import PolicyEngine
from controller.telemetry import MetricSample, MetricStatus, build_metric_queries


def _ms(name, value, status=MetricStatus.VALID):
    return MetricSample(metric_name=name, value=value, timestamp=time.time(), status=status, source="t", query="q")


def _rule(pid, metric, op, thr, action, delta, prio):
    return {"id": pid, "name": pid, "enabled": True, "priority": prio, "metric": metric, "operator": op,
            "threshold": thr, "duration_seconds": 0, "action": action, "replica_delta": delta, "cooldown_seconds": 60.0}


def _ctrl(rules):
    eng = PolicyEngine()
    eng.validate_and_parse({"version": "1.0", "policies": rules})
    return DecisionController(policy_engine=eng)


CPU, MEM = "cpu_utilization_percent", "memory_utilization_percent"
RULES = [
    _rule("OUT", CPU, ">", 75.0, "SCALE_OUT", 1, 80),
    _rule("IN_CPU", CPU, "<", 25.0, "SCALE_IN", -1, 40),
    _rule("IN_MEM", MEM, "<", 30.0, "SCALE_IN", -1, 30),
]


# ---- E1 -------------------------------------------------------------------
@pytest.mark.usefixtures("connected_workload")
def test_e1_cooldown_armed_when_verification_times_out():
    c = AutoscalingController(config=ControllerConfig.load("policies/scaling-policies.yaml"))
    c.strategy_coordinator.coordinate_and_execute = MagicMock(return_value=(
        GuardrailResult(True, "EXECUTE", 4, 4, 2, False, None, False, "ok"),
        ExecutionResult(False, False, 2, 4, 2, "SCALE_OUT", "timed out", error="VerificationTimeout", patch_applied=True),
    ))
    c.run_single_cycle(forced_metrics={CPU: 95.0, MEM: 10.0, "http_requests_per_second": 1.0})
    assert c.decision_controller.last_action_direction == "SCALE_OUT"
    assert c.decision_controller.last_action_timestamp is not None


def test_e1_cooldown_not_armed_when_patch_never_applied():
    c = AutoscalingController(config=ControllerConfig.load("policies/scaling-policies.yaml"))
    c.strategy_coordinator.coordinate_and_execute = MagicMock(return_value=(
        GuardrailResult(True, "EXECUTE", 4, 4, 2, False, None, False, "ok"),
        ExecutionResult(False, False, 2, 4, None, "SCALE_OUT", "api error", error="boom"),
    ))
    c.decision_controller.reset_cooldown()
    c.run_single_cycle(forced_metrics={CPU: 95.0, MEM: 10.0, "http_requests_per_second": 1.0})
    assert c.decision_controller.last_action_timestamp is None


# ---- E2 -------------------------------------------------------------------
def test_e2_scale_in_blocked_without_consensus():
    d = _ctrl(RULES).compute_decision({CPU: _ms(CPU, 60.0), MEM: _ms(MEM, 10.0)}, 5)
    assert d.action == "HOLD" and "consensus" in d.explanation.lower()


def test_e2_scale_in_allowed_with_consensus():
    d = _ctrl(RULES).compute_decision({CPU: _ms(CPU, 10.0), MEM: _ms(MEM, 10.0)}, 5)
    assert d.action == "SCALE_IN"


def test_e2_consensus_can_be_disabled():
    c = _ctrl(RULES)
    c.require_scale_in_consensus = False
    assert c.compute_decision({CPU: _ms(CPU, 60.0), MEM: _ms(MEM, 10.0)}, 5).action == "SCALE_IN"


# ---- E3 -------------------------------------------------------------------
def test_e3_unreferenced_bad_metric_does_not_hold():
    c = _ctrl([_rule("OUT", CPU, ">", 75.0, "SCALE_OUT", 1, 80)])
    m = {CPU: _ms(CPU, 90.0), "http_requests_per_second": _ms("http_requests_per_second", None, MetricStatus.MISSING)}
    assert c.compute_decision(m, 2).action == "SCALE_OUT"


def test_e3_degraded_memory_does_not_block_cpu_scale_out():
    m = {CPU: _ms(CPU, 90.0), MEM: _ms(MEM, None, MetricStatus.MISSING)}
    assert _ctrl(RULES).compute_decision(m, 2).action == "SCALE_OUT"


def test_e3_degraded_metric_blocks_scale_in():
    m = {CPU: _ms(CPU, 10.0), MEM: _ms(MEM, None, MetricStatus.MISSING)}
    d = _ctrl(RULES).compute_decision(m, 5)
    assert d.action == "HOLD" and d.selected_policy_id == "FALLBACK_TELEMETRY_INVALID"


# ---- E4 -------------------------------------------------------------------
def test_e4_queries_strict_and_per_pod():
    q = build_metric_queries("ns", "app", pod_cpu_request_cores=0.25)
    for k, v in q.items():
        assert " or " not in v, k
    assert 'container!="POD"' in q["cpu_utilization_percent"] and 'rate(container_cpu_usage_seconds_total' in q["cpu_utilization_percent"] and "* 0.25)" in q["cpu_utilization_percent"]
    assert "count(count by (pod)" in q["http_requests_per_second"]


def test_e4_parse_cpu_quantity():
    p = KubernetesExecutor._parse_cpu_quantity
    assert p("100m") == 0.1 and p("0.5") == 0.5 and p("2") == 2.0 and p("bogus") is None


def test_e4_cpu_request_read_from_deployment():
    ex = KubernetesExecutor.__new__(KubernetesExecutor)
    ex._connected, ex.namespace, ex.deployment_name = True, "ns", "app"
    cont = MagicMock(); cont.resources.requests = {"cpu": "250m"}
    ex._apps_v1_api = MagicMock()
    ex._apps_v1_api.read_namespaced_deployment.return_value.spec.template.spec.containers = [cont]
    assert ex.get_pod_cpu_request_cores() == 0.25
    ex._connected = False
    assert ex.get_pod_cpu_request_cores() is None
