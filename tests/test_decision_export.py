"""
Tests for Phase 5: Exportable Decision Evidence (JSON & CSV).
Verifies:
- JSON export of structured decision traces, evaluated metrics, rejection rationales.
- CSV tabular export of decisions with accurate columns, headers, and values.
- Historical replay session export in both JSON and CSV formats.
- Policy comparison export in both JSON and CSV formats.
- Flask API export endpoints (/api/export/decisions, /api/export/replay, /api/export/comparison).
- Proper MIME types, Content-Disposition headers, and empty dataset handling.
"""

import csv
import io
import json
import pytest

from controller.export_engine import ExportEngine
from dashboard.app import app


@pytest.fixture
def sample_decision_records():
    return [
        {
            "id": "eval-test-001",
            "decision_id": "eval-test-001",
            "evaluation_id": "eval-test-001",
            "timestamp": "2026-11-23T10:00:00.000Z",
            "target_namespace": "autoscaling-demo",
            "target_deployment": "sample-web-app",
            "proposed_action": "SCALE_OUT",
            "previous_replicas": 2,
            "requested_replicas": 4,
            "resulting_replicas": 4,
            "policy_id": "CPU_CRITICAL_SPIKE",
            "policy_name": "Critical CPU Spike Scale-Out",
            "metric": "cpu_utilization_percent",
            "observed_value": 92.5,
            "threshold": 90.0,
            "status": "VERIFIED",
            "verification_status": "VERIFIED",
            "telemetry_validity": "VALID",
            "explanation": "CPU utilization (92.5%) exceeded critical threshold (90.0%).",
            "decision": {
                "action": "SCALE_OUT",
                "current_replicas": 2,
                "target_replicas": 4,
            },
            "guardrail": {
                "action": "EXECUTE",
                "rejection_reason": None,
            },
            "execution": {
                "status": "VERIFIED",
                "success": True,
            },
        },
        {
            "id": "eval-test-002",
            "decision_id": "eval-test-002",
            "evaluation_id": "eval-test-002",
            "timestamp": "2026-11-23T10:01:00.000Z",
            "target_namespace": "autoscaling-demo",
            "target_deployment": "sample-web-app",
            "proposed_action": "HOLD",
            "previous_replicas": 4,
            "requested_replicas": 4,
            "resulting_replicas": 4,
            "policy_id": None,
            "policy_name": "Nominal Operating State",
            "metric": None,
            "observed_value": None,
            "threshold": None,
            "status": "HOLD",
            "verification_status": "NOT_APPLICABLE",
            "telemetry_validity": "VALID",
            "explanation": "All metrics within nominal boundaries.",
            "decision": {
                "action": "HOLD",
                "current_replicas": 4,
                "target_replicas": 4,
            },
            "guardrail": {
                "action": "HOLD",
                "rejection_reason": None,
            },
            "execution": {
                "status": "HOLD",
                "success": True,
            },
        },
    ]


def test_export_decisions_json(sample_decision_records):
    content, mime, filename = ExportEngine.export_decisions(sample_decision_records, format="json")
    assert mime == "application/json"
    assert filename.startswith("kubepilot_decisions_")
    assert filename.endswith(".json")

    data = json.loads(content)
    assert data["export_metadata"]["export_type"] == "DECISION_TRACES"
    assert data["export_metadata"]["record_count"] == 2
    assert len(data["decisions"]) == 2
    assert data["decisions"][0]["id"] == "eval-test-001"
    assert data["decisions"][0]["policy_name"] == "Critical CPU Spike Scale-Out"


def test_export_decisions_csv(sample_decision_records):
    content, mime, filename = ExportEngine.export_decisions(sample_decision_records, format="csv")
    assert mime == "text/csv"
    assert filename.startswith("kubepilot_decisions_")
    assert filename.endswith(".csv")

    reader = csv.DictReader(io.StringIO(content))
    rows = list(reader)
    assert len(rows) == 2

    r0 = rows[0]
    assert r0["decision_id"] == "eval-test-001"
    assert r0["decision_type"] == "SCALE_OUT"
    assert r0["previous_replicas"] == "2"
    assert r0["requested_replicas"] == "4"
    assert r0["selected_policy"] == "Critical CPU Spike Scale-Out"
    assert r0["trigger_metric"] == "cpu_utilization_percent"
    assert float(r0["observed_value"]) == 92.5
    assert r0["verification_status"] == "VERIFIED"

    r1 = rows[1]
    assert r1["decision_id"] == "eval-test-002"
    assert r1["decision_type"] == "HOLD"
    assert r1["verification_status"] == "NOT_APPLICABLE"


def test_export_empty_records():
    # Empty JSON
    content_j, mime_j, _ = ExportEngine.export_decisions([], format="json")
    data = json.loads(content_j)
    assert data["export_metadata"]["record_count"] == 0
    assert data["decisions"] == []

    # Empty CSV
    content_c, mime_c, _ = ExportEngine.export_decisions([], format="csv")
    reader = csv.DictReader(io.StringIO(content_c))
    assert list(reader) == []
    assert "decision_id" in reader.fieldnames


def test_export_invalid_format_raises(sample_decision_records):
    with pytest.raises(ValueError, match="Unsupported export format"):
        ExportEngine.export_decisions(sample_decision_records, format="xml")


def test_export_replay_session_json():
    frames = [
        {"t": 0.0, "timestamp": "2026-11-23T08:00:00Z", "replicas": 2, "metrics": {"cpu_utilization_percent": {"value": 45.0}}},
        {"t": 1.0, "timestamp": "2026-11-23T08:00:01Z", "replicas": 2, "metrics": {"cpu_utilization_percent": {"value": 95.0}}},
    ]
    traces = [
        {"frame_index": 0, "decision_type": "HOLD", "resulting_replicas": 2, "diverged": False},
        {"frame_index": 1, "decision_type": "SCALE_OUT", "resulting_replicas": 3, "diverged": True},
    ]

    content, mime, filename = ExportEngine.export_replay_session("test_session", frames, traces, format="json")
    assert mime == "application/json"
    data = json.loads(content)
    assert data["export_metadata"]["session_id"] == "test_session"
    assert len(data["frames"]) == 2
    assert len(data["traces"]) == 2


def test_export_replay_session_csv():
    frames = [
        {"t": 0.0, "timestamp": "2026-11-23T08:00:00Z", "replicas": 2, "metrics": {"cpu_utilization_percent": {"value": 45.0}}},
        {"t": 1.0, "timestamp": "2026-11-23T08:00:01Z", "replicas": 2, "metrics": {"cpu_utilization_percent": {"value": 95.0}}},
    ]
    traces = [
        {"frame_index": 0, "decision_type": "HOLD", "resulting_replicas": 2, "diverged": False, "policy_name": "Nominal"},
        {"frame_index": 1, "decision_type": "SCALE_OUT", "resulting_replicas": 3, "diverged": True, "policy_name": "Critical CPU"},
    ]

    content, mime, filename = ExportEngine.export_replay_session("test_session", frames, traces, format="csv")
    assert mime == "text/csv"
    reader = csv.DictReader(io.StringIO(content))
    rows = list(reader)
    assert len(rows) == 2
    assert rows[0]["action"] == "HOLD"
    assert rows[1]["action"] == "SCALE_OUT"
    assert rows[1]["diverged"] == "True"


def test_export_comparison_json_and_csv():
    comparison = {
        "session_id": "test_comparison",
        "summary_verdict": "MORE_RESPONSIVE_SCALE_OUT",
        "total_frames_compared": 10,
        "deltas": {"differences_count": 1, "scale_out_delta": 1},
        "differences": [
            {
                "frame_index": 5,
                "t": 5.0,
                "timestamp": "2026-11-23T08:00:05Z",
                "baseline_action": "HOLD",
                "candidate_action": "SCALE_OUT",
                "baseline_policy": "Nominal",
                "candidate_policy": "CPU Spike",
                "baseline_replicas": 2,
                "candidate_replicas": 3,
                "action_diverged": True,
                "replicas_diverged": True,
                "difference_explanation": "Candidate scaled out earlier.",
            }
        ],
    }

    # JSON
    content_j, mime_j, _ = ExportEngine.export_comparison(comparison, format="json")
    assert mime_j == "application/json"
    data = json.loads(content_j)
    assert data["export_metadata"]["summary_verdict"] == "MORE_RESPONSIVE_SCALE_OUT"

    # CSV
    content_c, mime_c, _ = ExportEngine.export_comparison(comparison, format="csv")
    assert mime_c == "text/csv"
    reader = csv.DictReader(io.StringIO(content_c))
    rows = list(reader)
    assert len(rows) == 1
    assert rows[0]["candidate_action"] == "SCALE_OUT"
    assert rows[0]["baseline_action"] == "HOLD"


def test_api_export_decisions_endpoints():
    client = app.test_client()

    # JSON export
    res_json = client.get("/api/export/decisions?format=json")
    assert res_json.status_code == 200
    assert "application/json" in res_json.content_type
    assert "attachment" in res_json.headers["Content-Disposition"]
    payload = json.loads(res_json.data)
    assert "export_metadata" in payload
    assert "decisions" in payload

    # CSV export
    res_csv = client.get("/api/export/decisions?format=csv")
    assert res_csv.status_code == 200
    assert "text/csv" in res_csv.content_type
    assert "attachment" in res_csv.headers["Content-Disposition"]
    assert b"decision_id,timestamp,workload" in res_csv.data


def test_api_export_replay_endpoint():
    client = app.test_client()

    res = client.get("/api/export/replay/phase6_spike_p1_KubePilot?format=json")
    assert res.status_code == 200
    assert "application/json" in res.content_type
    data = json.loads(res.data)
    assert data["export_metadata"]["session_id"] == "phase6_spike_p1_KubePilot"
    assert len(data["frames"]) > 0

    res_csv = client.get("/api/export/replay/phase6_spike_p1_KubePilot?format=csv")
    assert res_csv.status_code == 200
    assert "text/csv" in res_csv.content_type
    assert b"frame_index,t_seconds,timestamp,action" in res_csv.data
