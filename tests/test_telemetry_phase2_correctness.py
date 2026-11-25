"""
Regression tests for Phase 2: Telemetry and Prometheus Metric Correctness.
Verifies all 8 identified issues:
1. CPU queries eliminate cAdvisor container/pod cgroup double-counting using max by (pod).
2. CPU request validation (positive, finite).
3. RPS query calculates per-pod traffic via avg(sum by (pod) ...).
4. Memory query aggregates correctly with max by (pod).
5. No Prometheus fallback queries ('or') hiding metric source.
6. Metric staleness detection & clock skew handling.
7. Controller does not freeze scaling when an irrelevant or unused metric is missing.
8. Proper metric status handling: MISSING, STALE, INVALID (including negative values), ERROR, UNAVAILABLE.
"""

import math
import time
from unittest.mock import MagicMock, patch
import pytest

from controller.decision_controller import DecisionController
from controller.policy_engine import PolicyEngine
from controller.telemetry import (
    MetricSample,
    MetricStatus,
    PrometheusTelemetryProvider,
    build_metric_queries,
)


# ==============================================================================
# Issue 1, 4 & 5: PromQL Queries Correctness, Double-Counting, and Fallback chains
# ==============================================================================

def test_promql_cpu_query_prevents_double_counting():
    """Verifies that CPU query uses max by (pod) and does not contain silent 'or' fallbacks."""
    queries = build_metric_queries(
        namespace="autoscaling-demo",
        deployment="sample-web-app",
        pod_cpu_request_cores=0.1,
    )
    cpu_query = queries["cpu_utilization_percent"]

    # Must contain max by (pod) to eliminate pod-cgroup and container duplicate series
    assert "max by (pod)" in cpu_query
    assert "rate(container_cpu_usage_seconds_total" in cpu_query
    assert 'namespace="autoscaling-demo"' in cpu_query
    assert 'pod=~"sample-web-app-.*"' in cpu_query
    assert 'container!="POD"' in cpu_query
    assert "* 0.1)" in cpu_query

    # Must NOT contain ' or ' fallbacks that hide metric sources
    assert " or " not in cpu_query


def test_promql_memory_query_prevents_double_counting():
    """Verifies that Memory query aggregates container working set and limits with max by (pod)."""
    queries = build_metric_queries(
        namespace="autoscaling-demo",
        deployment="sample-web-app",
        pod_cpu_request_cores=0.2,
    )
    mem_query = queries["memory_utilization_percent"]

    assert "max by (pod)" in mem_query
    assert "container_memory_working_set_bytes" in mem_query
    assert "container_spec_memory_limit_bytes" in mem_query
    assert 'namespace="autoscaling-demo"' in mem_query
    assert " or " not in mem_query


def test_promql_rps_query_evaluates_per_pod_traffic():
    """Verifies that RPS query calculates per-pod average traffic, not raw namespace sum."""
    queries = build_metric_queries(
        namespace="autoscaling-demo",
        deployment="sample-web-app",
        pod_cpu_request_cores=0.1,
    )
    rps_query = queries["http_requests_per_second"]

    # Must calculate per-pod rate average across reporting pods
    assert "sum(rate(sample_app_requests_total" in rps_query
    assert "count(count by (pod) (rate(sample_app_requests_total" in rps_query
    assert 'namespace="autoscaling-demo"' in rps_query
    assert 'pod=~"sample-web-app-.*"' in rps_query
    assert " or " not in rps_query


# ==============================================================================
# Issue 2: CPU Request Validation
# ==============================================================================

def test_build_metric_queries_validates_pod_cpu_request_cores():
    """Verifies that pod_cpu_request_cores must be a strictly positive finite number."""
    with pytest.raises(ValueError, match="positive finite number"):
        build_metric_queries("ns", "dep", pod_cpu_request_cores=0.0)

    with pytest.raises(ValueError, match="positive finite number"):
        build_metric_queries("ns", "dep", pod_cpu_request_cores=-0.1)

    with pytest.raises(ValueError, match="positive finite number"):
        build_metric_queries("ns", "dep", pod_cpu_request_cores=float("nan"))

    with pytest.raises(ValueError, match="positive finite number"):
        build_metric_queries("ns", "dep", pod_cpu_request_cores=float("inf"))

    # Valid positive float succeeds
    queries = build_metric_queries("ns", "dep", pod_cpu_request_cores=0.25)
    assert "* 0.25)" in queries["cpu_utilization_percent"]


# ==============================================================================
# Issue 6 & 8: Metric Status, Negative Values, Staleness, and Clock Skew
# ==============================================================================

def test_negative_metric_values_rejected_as_invalid():
    """Verifies that physically impossible negative values are rejected as INVALID."""
    provider = PrometheusTelemetryProvider(prometheus_url="http://mock-prom:9090")

    mock_resp = MagicMock()
    mock_resp.status_code = 200

    for metric_name in ["cpu_utilization_percent", "memory_utilization_percent", "http_requests_per_second"]:
        mock_resp.json.return_value = {
            "status": "success",
            "data": {
                "resultType": "vector",
                "result": [{"metric": {}, "value": [1000.0, "-12.5"]}],
            },
        }
        with patch.object(provider.session, "get", return_value=mock_resp), patch("time.time", return_value=1010.0):
            sample = provider.query_instant("test_query", metric_name)
            assert sample.status == MetricStatus.INVALID
            assert sample.value is None
            assert sample.is_usable() is False
            assert "Negative metric value" in sample.error_message


def test_clock_skew_future_timestamps_handled_safely():
    """Verifies that clock skew (Prometheus evaluation timestamp slightly ahead of host) does not break freshness."""
    provider = PrometheusTelemetryProvider(prometheus_url="http://mock-prom:9090")

    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {
        "status": "success",
        "data": {
            "resultType": "vector",
            "result": [{"metric": {}, "value": [1005.0, "45.0"]}],
        },
    }

    # Host time is 1000.0, Prometheus evaluation time is 1005.0 (skew of +5s)
    with patch.object(provider.session, "get", return_value=mock_resp), patch("time.time", return_value=1000.0):
        sample = provider.query_instant("test_query", "cpu_utilization_percent")
        assert sample.status == MetricStatus.VALID
        assert sample.value == 45.0
        assert sample.freshness_seconds == 0.0
        assert sample.is_usable() is True


def test_staleness_threshold_enforcement():
    """Verifies that metrics exceeding staleness_threshold_seconds are marked STALE and not usable."""
    provider = PrometheusTelemetryProvider(
        prometheus_url="http://mock-prom:9090",
        staleness_threshold_seconds=60.0,
    )

    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {
        "status": "success",
        "data": {
            "resultType": "vector",
            "result": [{"metric": {}, "value": [1000.0, "50.0"]}],
        },
    }

    # Age is 75s (> 60s)
    with patch.object(provider.session, "get", return_value=mock_resp), patch("time.time", return_value=1075.0):
        sample = provider.query_instant("test_query", "cpu_utilization_percent")
        assert sample.status == MetricStatus.STALE
        assert sample.value == 50.0
        assert sample.is_usable() is False
        assert "Telemetry is stale by 75.0s" in sample.error_message


# ==============================================================================
# Issue 7: Controller Freezing & Selective Degraded Handling
# ==============================================================================

def build_multi_metric_policy_engine():
    """Builds a policy engine with CPU, Memory, and RPS policies."""
    data = {
        "version": "1.0",
        "policies": [
            {
                "id": "CPU_SPIKE",
                "name": "CPU Spike Scale-Out",
                "enabled": True,
                "priority": 100,
                "metric": "cpu_utilization_percent",
                "operator": ">=",
                "threshold": 90.0,
                "duration_seconds": 0,
                "action": "SCALE_OUT",
                "replica_delta": 2,
                "cooldown_seconds": 60,
            },
            {
                "id": "RPS_SCALE_OUT",
                "name": "RPS Traffic Scale-Out",
                "enabled": True,
                "priority": 70,
                "metric": "http_requests_per_second",
                "operator": ">",
                "threshold": 100.0,
                "duration_seconds": 0,
                "action": "SCALE_OUT",
                "replica_delta": 1,
                "cooldown_seconds": 60,
            },
            {
                "id": "CPU_LOW",
                "name": "Low CPU Scale-In",
                "enabled": True,
                "priority": 40,
                "metric": "cpu_utilization_percent",
                "operator": "<",
                "threshold": 25.0,
                "duration_seconds": 0,
                "action": "SCALE_IN",
                "replica_delta": -1,
                "cooldown_seconds": 60,
            },
            {
                "id": "MEM_LOW",
                "name": "Low Memory Scale-In",
                "enabled": True,
                "priority": 30,
                "metric": "memory_utilization_percent",
                "operator": "<",
                "threshold": 30.0,
                "duration_seconds": 0,
                "action": "SCALE_IN",
                "replica_delta": -1,
                "cooldown_seconds": 60,
            },
        ],
    }
    engine = PolicyEngine()
    engine.validate_and_parse(data)
    return engine


def test_missing_scale_out_metric_does_not_block_scale_in():
    """
    Verifies that a missing scale-out metric (e.g. RPS) does NOT freeze or veto scale-in
    when all scale-in metrics (CPU, Memory) are healthy, low, and satisfy consensus.
    """
    engine = build_multi_metric_policy_engine()
    ctrl = DecisionController(policy_engine=engine, default_cooldown_seconds=60.0)

    # CPU is 15%, Memory is 20% (both low -> agree on SCALE_IN)
    # RPS is MISSING
    metrics = {
        "cpu_utilization_percent": MetricSample(
            metric_name="cpu_utilization_percent",
            value=15.0,
            timestamp=100.0,
            status=MetricStatus.VALID,
            source="prometheus",
        ),
        "memory_utilization_percent": MetricSample(
            metric_name="memory_utilization_percent",
            value=20.0,
            timestamp=100.0,
            status=MetricStatus.VALID,
            source="prometheus",
        ),
        "http_requests_per_second": MetricSample(
            metric_name="http_requests_per_second",
            value=None,
            timestamp=100.0,
            status=MetricStatus.MISSING,
            source="prometheus",
            error_message="No matching series",
        ),
    }

    decision = ctrl.compute_decision(metrics, current_replicas=4, now=100.0)

    # Scale-in must proceed despite missing RPS!
    assert decision.action == "SCALE_IN"
    assert decision.proposed_replica_delta == -1
    assert decision.target_replicas == 3
    assert decision.selected_policy_id in ("CPU_LOW", "MEM_LOW")


def test_missing_scale_out_metric_does_not_block_scale_out_on_another_healthy_metric():
    """
    Verifies that a missing RPS metric does NOT prevent CPU spike scale-out.
    """
    engine = build_multi_metric_policy_engine()
    ctrl = DecisionController(policy_engine=engine, default_cooldown_seconds=60.0)

    # CPU is 95% (spike), RPS is MISSING
    metrics = {
        "cpu_utilization_percent": MetricSample(
            metric_name="cpu_utilization_percent",
            value=95.0,
            timestamp=100.0,
            status=MetricStatus.VALID,
            source="prometheus",
        ),
        "memory_utilization_percent": MetricSample(
            metric_name="memory_utilization_percent",
            value=50.0,
            timestamp=100.0,
            status=MetricStatus.VALID,
            source="prometheus",
        ),
        "http_requests_per_second": MetricSample(
            metric_name="http_requests_per_second",
            value=None,
            timestamp=100.0,
            status=MetricStatus.MISSING,
            source="prometheus",
        ),
    }

    decision = ctrl.compute_decision(metrics, current_replicas=2, now=100.0)

    assert decision.action == "SCALE_OUT"
    assert decision.proposed_replica_delta == 2
    assert decision.selected_policy_id == "CPU_SPIKE"


def test_nominal_metrics_do_not_trigger_emergency_fallback_when_unused_metric_is_missing():
    """
    Verifies that when workload operates nominally on healthy metrics,
    a missing irrelevant/scale-out metric does NOT trigger FALLBACK_TELEMETRY_INVALID.
    It should return nominal HOLD.
    """
    engine = build_multi_metric_policy_engine()
    ctrl = DecisionController(policy_engine=engine, default_cooldown_seconds=60.0)

    # Nominal: CPU 50%, Memory 50%. RPS is MISSING.
    metrics = {
        "cpu_utilization_percent": MetricSample(
            metric_name="cpu_utilization_percent",
            value=50.0,
            timestamp=100.0,
            status=MetricStatus.VALID,
            source="prometheus",
        ),
        "memory_utilization_percent": MetricSample(
            metric_name="memory_utilization_percent",
            value=50.0,
            timestamp=100.0,
            source="prometheus",
            status=MetricStatus.VALID,
        ),
        "http_requests_per_second": MetricSample(
            metric_name="http_requests_per_second",
            value=None,
            timestamp=100.0,
            status=MetricStatus.MISSING,
            source="prometheus",
            error_message="No data",
        ),
    }

    decision = ctrl.compute_decision(metrics, current_replicas=2, now=100.0)

    assert decision.action == "HOLD"
    assert decision.proposed_replica_delta == 0
    # Must NOT trigger emergency telemetry fallback
    assert decision.selected_policy_id != "FALLBACK_TELEMETRY_INVALID"
    assert decision.selected_policy_id is None
    assert "No policy thresholds breached" in decision.explanation
    assert "http_requests_per_second" in decision.explanation


def test_all_metrics_degraded_triggers_safe_fallback_hold():
    """
    Verifies that when ALL referenced metrics across enabled policies are degraded,
    the controller triggers safety fallback HOLD.
    """
    engine = build_multi_metric_policy_engine()
    ctrl = DecisionController(policy_engine=engine, default_cooldown_seconds=60.0)

    # All metrics missing/stale
    metrics = {
        "cpu_utilization_percent": MetricSample(
            metric_name="cpu_utilization_percent",
            value=None,
            timestamp=100.0,
            status=MetricStatus.MISSING,
            source="prometheus",
        ),
        "memory_utilization_percent": MetricSample(
            metric_name="memory_utilization_percent",
            value=None,
            timestamp=100.0,
            status=MetricStatus.STALE,
            source="prometheus",
        ),
        "http_requests_per_second": MetricSample(
            metric_name="http_requests_per_second",
            value=None,
            timestamp=100.0,
            status=MetricStatus.ERROR,
            source="prometheus",
        ),
    }

    decision = ctrl.compute_decision(metrics, current_replicas=3, now=100.0)

    assert decision.action == "HOLD"
    assert decision.selected_policy_id == "FALLBACK_TELEMETRY_INVALID"
    assert "Telemetry safety check failed" in decision.explanation


def test_degraded_scale_in_metric_blocks_scale_in_consensus():
    """
    Verifies that if a SCALE_IN policy's metric is degraded (e.g. Memory is MISSING),
    scale-in cannot confirm safety and is blocked.
    """
    engine = build_multi_metric_policy_engine()
    ctrl = DecisionController(policy_engine=engine, default_cooldown_seconds=60.0)

    # CPU is low (15%), but Memory is MISSING
    metrics = {
        "cpu_utilization_percent": MetricSample(
            metric_name="cpu_utilization_percent",
            value=15.0,
            timestamp=100.0,
            status=MetricStatus.VALID,
            source="prometheus",
        ),
        "memory_utilization_percent": MetricSample(
            metric_name="memory_utilization_percent",
            value=None,
            timestamp=100.0,
            status=MetricStatus.MISSING,
            source="prometheus",
        ),
        "http_requests_per_second": MetricSample(
            metric_name="http_requests_per_second",
            value=20.0,
            timestamp=100.0,
            status=MetricStatus.VALID,
            source="prometheus",
        ),
    }

    decision = ctrl.compute_decision(metrics, current_replicas=4, now=100.0)

    assert decision.action == "HOLD"
    assert decision.proposed_replica_delta == 0
    assert "Scale-in blocked: degraded telemetry for scale-in metrics" in decision.explanation
    assert "memory_utilization_percent" in decision.explanation
