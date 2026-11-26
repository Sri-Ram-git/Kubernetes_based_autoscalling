"""Regression tests for the memory-metric, request-rate and rollout-verification fixes."""
from types import SimpleNamespace

from controller.kubernetes_executor import KubernetesExecutor
from controller.telemetry import build_metric_queries


def test_memory_query_uses_deployment_limit_for_every_live_pod():
    q = build_metric_queries("ns", "app", pod_cpu_request_cores=0.1,
                             pod_memory_limit_bytes=256 * 1024 ** 2)["memory_utilization_percent"]
    # Numerator and denominator count the same pods; no per-pod limit series is needed.
    assert "container_spec_memory_limit_bytes" not in q
    assert "count(max by (pod) (container_memory_working_set_bytes" in q
    assert "268435456" in q
    assert " or " not in q


def test_memory_query_fallback_matches_usage_and_limit_per_pod():
    q = build_metric_queries("ns", "app", pod_cpu_request_cores=0.1)["memory_utilization_percent"]
    assert "/ on(pod)" in q and "container_spec_memory_limit_bytes" in q
    assert " or " not in q


def test_rps_query_excludes_probe_traffic_without_fallback_values():
    q = build_metric_queries("ns", "app", pod_cpu_request_cores=0.1)["http_requests_per_second"]
    assert 'endpoint=~"/healthz|/readyz|/metrics"' in q
    assert " or " not in q and "vector(0)" not in q


def test_memory_quantity_parsing():
    p = KubernetesExecutor._parse_memory_quantity
    assert p("256Mi") == 256 * 1024 ** 2
    assert p("1Gi") == 1024 ** 3
    assert p("500M") == 500e6
    assert p("1048576") == 1048576.0
    assert p("bogus") is None


def _executor():
    ex = KubernetesExecutor.__new__(KubernetesExecutor)
    ex.deployment_name = "app"
    ex.verification_timeout_seconds = 15.0
    ex.rollout_verification_deadline_seconds = 120.0
    ex.verification_log = []
    ex.pending_target_replicas = 5
    ex.pending_action = "SCALE_OUT"
    ex.pending_initial_replicas = 3
    ex._pending_started = 1000.0
    ex.pending_deadline = 1000.0 + 120.0
    return ex


def test_rollout_stays_pending_after_sync_window_and_then_verifies():
    ex = _executor()
    slow = SimpleNamespace(connected=True, desired_replicas=5, ready_replicas=3)
    # 30 s after the patch: past the 15 s synchronous poll, but still within the rollout deadline.
    pending, reason = ex.check_pending_verification(slow, now=1030.0)
    assert pending is True and "pending" in reason.lower()
    done = SimpleNamespace(connected=True, desired_replicas=5, ready_replicas=5)
    pending, reason = ex.check_pending_verification(done, now=1045.0)
    assert pending is False and reason is None
    assert ex.verification_log[-1]["outcome"] == "VERIFIED"
    assert ex.verification_log[-1]["target_replicas"] == 5
    assert ex.pending_target_replicas is None


def test_rollout_timeout_is_recorded_not_reported_as_success():
    ex = _executor()
    stuck = SimpleNamespace(connected=True, desired_replicas=5, ready_replicas=3)
    pending, reason = ex.check_pending_verification(stuck, now=1121.0)
    assert pending is False and reason == "VerificationTimeout"
    assert ex.verification_log[-1]["outcome"] == "TIMEOUT"
