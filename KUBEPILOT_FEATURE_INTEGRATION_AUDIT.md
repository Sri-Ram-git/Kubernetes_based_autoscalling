# KubePilot Feature Integration Audit: Explainability, Decision Trace, Replay & Policy Evaluation

**Project:** Kubernetes-Based Auto-Scaling Framework for Cloud Applications (KubePilot)  
**Date:** 2026-11-24  
**Audit Status:** Phase 0 Completed  
**Baseline Test Suite Status:** 187 Passed / 0 Failed (50.96s)

---

## 1. Existing Architecture Overview

KubePilot is a deterministic, rule-based Kubernetes horizontal autoscaling control plane built on the PRAH (Priority-based Rule Arbitration with Hysteresis) algorithm. It consists of the following components:

- **Telemetry Ingestion (`controller/telemetry.py`):**
  - Connects to Prometheus HTTP API at `http://prometheus-server.monitoring.svc.cluster.local:9090` (in-cluster) or configured Prometheus URL.
  - Queries `cpu_utilization_percent`, `memory_utilization_percent`, and `http_requests_per_second`.
  - Normalizes metric values into `MetricSample` with strict statuses: `VALID`, `MISSING`, `STALE`, `ERROR`, `SIMULATED`, `INVALID`, `UNAVAILABLE`.
  - Enforces finite numbers; rejects NaN/Inf; provides fail-safe fallback HOLD when telemetry is degraded.
- **Policy Engine (`controller/policy_engine.py`):**
  - Declarative YAML rules in `policies/scaling-policies.yaml`.
  - Evaluates comparison operators (`>`, `>=`, `<`, `<=`, `==`, `!=`) strictly and independently without AI/ML or forecasting.
  - Produces `PolicyEvaluationResult` for each rule with condition breach duration tracking.
- **Decision Controller (`controller/decision_controller.py`):**
  - Executes PRAH decision arbitration.
  - Telemetry validation failsafe (triggers `FALLBACK_TELEMETRY_INVALID` HOLD if required metrics are degraded).
  - Collects candidate proposals, checks scale-in consensus, enforces priority sorting and tie-breaking (scale-out preference for availability).
  - Evaluates projected utilization anti-thrashing check, 5% hysteresis deadband, 30s directional flip delay, and directional cooldowns.
  - Produces `Decision` object with full audit trail.
- **Guardrail Engine (`controller/guardrails.py`):**
  - Separates decision proposal from execution authorization.
  - Enforces `min_replicas`, `max_replicas`, `max_scale_step_up`, `max_scale_step_down`, duplicate suppression, and dry-run vs live execution.
  - Produces `GuardrailResult`.
- **Kubernetes Executor (`controller/kubernetes_executor.py`):**
  - Communicates with Kubernetes API using `kubernetes` Python client (in-cluster or kubeconfig).
  - Reads Deployment and Pod state (`WorkloadState`).
  - Scales deployment via scale subresource patch and verifies replica convergence and pod readiness.
  - Produces `ExecutionResult`.
- **Decision Logger (`controller/decision_logger.py`):**
  - Thread-safe persistence of decisions to JSON Lines (`logs/decisions.jsonl`) and in-memory ring buffer (default max 200 items).
  - Normalizes raw records into structured format with deduplication of consecutive nominal HOLDs.
- **Web Dashboard (`dashboard/app.py` & `dashboard/static/js/dashboard.js`):**
  - Flask web app serving operational dashboards (`overview`, `workloads`, `telemetry`, `policies`, `decisions`, `history`, `system_health`).
  - REST API for live telemetry, decision inspection, policies CRUD, manual scaling, experiment runner, and shadow mode.

---

## 2. Frontend Integration Locations

Existing frontend structure:
- `dashboard/templates/base.html`: Common shell layout, navigation bar, topbar, status indicators, and modal confirmations.
- `dashboard/templates/decisions.html`: Current Decision Engine page showing 5-step visual pipeline, summary metrics, and competing proposals table.
- `dashboard/templates/history.html`: Execution History page showing chronological table of logged executions.
- `dashboard/static/js/dashboard.js`: Client-side logic for polling, formatting, table rendering, and user interactions.
- `dashboard/static/css/style.css` & `dashboard/static/css/ui-overrides.css`: Dashboard styling.

**Safe Integration Points for Explainability, Replay & Evaluation:**
1. **Explainability Dashboard (Phase 2):**
   - Enhance `dashboard/templates/history.html` and `dashboard/templates/decisions.html` to integrate deep decision trace inspection (drawer/modal or expandable row inspection) without disrupting existing navigation.
   - Add filtering (by Action: HOLD, SCALE_OUT, SCALE_IN; by Status: VERIFIED, BLOCKED, FAILED, DRY_RUN; by Workload; by Date/Search).
   - Display full evaluation context: all evaluated policies, rejected policies with explicit rejection reasons, metric freshness, guardrail outcomes, and verification details.
2. **Historical Replay & Policy Comparison (Phases 3 & 4):**
   - Add a dedicated "Replay & Evaluation" view in `dashboard/templates/replay.html` accessible from primary navigation (`/replay`), or an integrated tab within `history`/`decisions`.
   - Provide session selector (loading existing recorded sessions from `experimental_evaluation/raw/` or `logs/decisions.jsonl`), playback controls (Play, Pause, Step Forward, Reset), live replay timeline, metric gauges, and isolated comparison view.
3. **Export Controls (Phase 5):**
   - Add "Export JSON" and "Export CSV" buttons to `dashboard/templates/history.html` and the Replay view.

---

## 3. Backend Integration Locations

Existing backend structure:
- `dashboard/app.py`: Flask application with routes and API endpoints.
- `controller/decision_logger.py`: Decision logging and retrieval.
- `controller/decision_controller.py`: PRAH arbitration and decision explanation.
- `controller/policy_engine.py`: Policy evaluation.

**Safe Integration Points:**
1. **Decision Trace Engine (Phase 1):**
   - Extend `controller/decision_logger.py` and `controller/decision_controller.py` to ensure all evaluated policies, rejected policies, rejection reasons, metric freshness, guardrail explanations, and execution/verification states are systematically recorded in every trace.
   - Add `/api/decisions/<decision_id>` in `dashboard/app.py` for single decision deep-dive retrieval.
2. **Replay Engine (Phase 3):**
   - Implement `controller/replay_engine.py` (or extend `controller/decision_controller.py`) for deterministic playback of recorded telemetry series against the policy engine in strict simulation mode (CRITICAL: zero Kubernetes mutations, bypass executor).
   - Add replay endpoints in `dashboard/app.py`:
     - `GET /api/replay/sessions`: List available recorded telemetry sessions.
     - `GET /api/replay/sessions/<session_id>`: Get session metadata and telemetry snapshots.
     - `POST /api/replay/evaluate`: Run isolated policy evaluation against a session or step through snapshots.
3. **Policy Comparison (Phase 4):**
   - Extend replay evaluation to accept an alternative policy YAML or rule overrides and return side-by-side comparison metrics (decision counts, scale out/in counts, differences in replica targets, rejection reasons).
   - Add `POST /api/replay/compare`: Run side-by-side baseline vs alternative policy comparison.
4. **Export Engine (Phase 5):**
   - Add endpoints in `dashboard/app.py`:
     - `GET /api/export/decisions?format=json|csv`
     - `GET /api/export/decisions/<decision_id>?format=json|csv`
     - `GET /api/export/replay/<session_id>?format=json|csv`

---

## 4. Existing Database & Storage Models

- **Storage Type:** File-based JSON Lines (`logs/decisions.jsonl`) backed by an in-memory ring buffer `collections.deque(maxlen=200)` in `DecisionLogger`.
- **Recorded Data Structure:**
  - `id` / `evaluation_id`: Unique identifier (`eval-xxxxxxxx`).
  - `timestamp`: ISO-8601 UTC timestamp.
  - `target_namespace`, `target_deployment`: Target Kubernetes workload.
  - `decision`: Dict containing `action`, `current_replicas`, `proposed_replica_delta`, `target_replicas`, `selected_policy_id`, `selected_policy_name`, `priority`, `explanation`, `cooldown_active`, `cooldown_remaining_seconds`, `competing_proposals`, `telemetry_summary`.
  - `guardrail`: Dict containing `approved`, `action`, `original_target_replicas`, `authorized_target_replicas`, `replica_delta`, `clamped`, `rejection_reason`, `is_dry_run`, `authorization_note`.
  - `execution`: Dict containing `success`, `dry_run`, `initial_replicas`, `target_replicas`, `confirmed_replicas`, `action_type`, `message`, `error`, `execution_duration_ms`, `patch_applied`.
  - `metrics`: Dict mapping metric names to values, statuses, and sources.
  - `mode`: `LIVE`, `DRY_RUN`, or `SHADOW`.
  - `status`: `VERIFIED`, `EXECUTED`, `DRY_RUN`, `HOLD`, `BLOCKED`, `FAILED`, `SHADOW`.
  - `explanation`: Deterministic human-readable explanation.
- **Recorded Telemetry Sessions:**
  - Located in `experimental_evaluation/raw/` (e.g. `phase6_spike_p1_KubePilot.json`, `phase6_variable_p1_KubePilot.json`, etc.) with full chronological timeseries samples: `t`, `iso`, `desired`, `current`, `ready`, `cpu_pct`, `mem_pct`, `rps_prom`.

---

## 5. Existing Decision Logging & Policy Engine Behavior

- **Deterministic Evaluation:** `PolicyEngine.evaluate()` iterates over all enabled rules, checks conditions against `MetricSample.value`, tracks duration persistence via timestamps, and returns a list of `PolicyEvaluationResult` instances.
- **Arbitration:** `DecisionController.compute_decision()` filters non-matching or un-evaluable rules, collects proposals, sorts by priority descending and tie-breaks by policy ID (favoring SCALE_OUT on conflict), evaluates projected load anti-thrashing, checks hysteresis deadbands and cooldowns.
- **Missing Elements for Complete Explainability:**
  - In the current `DecisionLogger`, `decision.competing_proposals` records only rules that *matched* (`res.matched and res.action != 'HOLD'`). Rules that were evaluable but did NOT match, or rules that were rejected during arbitration (and the specific arbitration reason why they lost, e.g. lower priority, consensus veto, projected thrash, or hysteresis) are not preserved as a first-class rejection list with explicit rejection reasons.
  - Decision trace needs to preserve:
    1. Complete list of all evaluated policies.
    2. Selected policy.
    3. Rejected policies with specific, structured rejection reasons (e.g. `CONDITION_NOT_MET`, `DURATION_NOT_MET`, `LOWER_PRIORITY_ARBITRATION`, `SCALE_IN_CONSENSUS_VETO`, `ANTI_THRASHING_VETO`, `HYSTERESIS_DEADBAND`, `COOLDOWN_ACTIVE`, `GUARDRAIL_BOUND_REACHED`).
    4. Metric freshness and validity snapshot.

---

## 6. Existing Telemetry Pipeline

- Telemetry queries are built in `build_metric_queries`:
  - `cpu_utilization_percent`: Container CPU usage rate divided by pod CPU request cores.
  - `memory_utilization_percent`: Container working set bytes divided by node memory.
  - `http_requests_per_second`: Rate of HTTP requests.
- Queries are executed against Prometheus HTTP API `/api/v1/query`.
- Metric staleness is checked: if sample timestamp is older than `staleness_threshold_seconds` (60s), status is `MetricStatus.STALE`.
- If query returns empty result or error, status is `MetricStatus.MISSING` or `MetricStatus.ERROR`.
- If value is NaN/Inf, status is `MetricStatus.INVALID`.
- Fail-safe fallback triggers HOLD if all enabled metrics are degraded.

---

## 7. Existing API Endpoints

- `GET /api/status`: Cluster and framework connectivity status.
- `GET /api/workloads`: Current deployment and pod state.
- `POST /api/workloads/scale`: Guarded manual scaling.
- `GET /api/metrics`: Current validated telemetry.
- `POST /api/telemetry/refresh`: Force fresh Prometheus query.
- `GET /api/telemetry/targets`: Prometheus scrape targets status.
- `GET /api/decisions`: Latest decision, guardrail check, and policy evaluations.
- `GET /api/history`: Recent decision log records (query param `limit`).
- `GET /api/policies`: Active policies and latest rule evaluations.
- `POST /api/policies`: Create policy rule.
- `PUT /api/policies/<id>`: Update policy rule.
- `DELETE /api/policies/<id>`: Delete policy rule.
- `PATCH /api/policies/<id>/enabled`: Toggle policy rule.
- `POST /api/policies/update-threshold`: Update threshold.
- `POST /api/evaluate`: Trigger single evaluation cycle.
- `POST /api/controls/live-execution`: Toggle live execution.
- `POST /api/controls/simulate-metric`: Injected simulated metric.
- `POST /api/controls/clear-simulation`: Clear simulated metric.
- `POST /api/controls/reset-cooldown`: Reset cooldown.
- `GET /api/shadow` & `POST /api/controls/shadow-mode`: Shadow mode management.
- `GET /api/experiments` & related endpoints: Automated experiment runner.

---

## 8. Existing Functionality That Can Be Reused

1. **`DecisionLogger` (`controller/decision_logger.py`):** Highly optimized JSONL storage and ring-buffer mechanism. We can enrich its schema to support complete decision traces without altering the underlying JSONL file format.
2. **`PolicyEngine` (`controller/policy_engine.py`):** Deterministic YAML-based policy parser and evaluation engine. We can reuse it directly for both live evaluation and isolated replay/comparison.
3. **`DecisionController` (`controller/decision_controller.py`):** Pure deterministic PRAH logic. We can reuse it for replay by decoupling the input stream (feeding chronological telemetry snapshots).
4. **`experimental_evaluation/raw/` Sessions:** Real recorded telemetry sessions with 240+ samples containing genuine timestamps, CPU, memory, RPS, and replica counts. These provide authentic datasets for replay without fabricating operational data.
5. **Dashboard Shell and CSS (`dashboard/templates/base.html`, `style.css`):** Consistent UI components, dark theme, navigation, and modal systems.

---

## 9. Missing Functionality to Implement

1. **Phase 1: Structured Decision Trace Engine:**
   - Full evaluation trace including all evaluated policies, rejected policies, and structured rejection reasons (`LOWER_PRIORITY`, `SCALE_IN_CONSENSUS`, `ANTI_THRASH`, `HYSTERESIS`, `COOLDOWN`, `GUARDRAIL_BOUND`, `TELEMETRY_DEGRADED`).
   - Decision trace retrieval API by ID (`/api/decisions/<id>`).
   - Distinguish simulated decisions from real operational decisions.
2. **Phase 2: Explainability Dashboard:**
   - Chronological decision timeline with clear status badges (`HOLD`, `SCALE_OUT`, `SCALE_IN`, `BLOCKED`, `FAILED`, `DRY_RUN`, `VERIFIED`).
   - Decision filtering (action, status, workload, search).
   - Decision detail inspector showing timestamp, workload, telemetry validity, selected policy, rejected policies with rejection reasons, guardrails, and verified execution state.
3. **Phase 3: Historical Telemetry Replay Engine:**
   - Replay engine (`controller/replay_engine.py`) executing isolated PRAH evaluation over recorded telemetry sessions.
   - Strict replay safety: zero Kubernetes mutations, completely bypasses `KubernetesExecutor.execute_scaling`.
   - Interactive replay controls: Play, Pause, Resume, Step Forward, Step Backward, Reset.
   - Replay API endpoints (`/api/replay/*`).
   - Replay UI view integrated into dashboard.
4. **Phase 4: Policy Evaluation & Comparison:**
   - Isolated simulation engine comparing baseline policy configuration against alternative configurations over the same historical session.
   - Comparison metrics: decision counts, scale out/in counts, difference in replica targets, rejection distribution.
   - Comparison UI integrated into replay interface.
5. **Phase 5: Exportable Decision Evidence:**
   - Export utilities for JSON and CSV formatting of decision traces and replay evidence.
   - Export API endpoints (`/api/export/decisions`, `/api/export/replay/<session_id>`).
   - UI export triggers.

---

## 10. Baseline Tests & Results

The entire existing test suite was executed before any modifications:
```
python -m pytest tests/
============================ 187 passed in 50.96s =============================
```
Breakdown:
- `tests/test_capacity_validator.py`: 12 passed
- `tests/test_controller_phase1_correctness.py`: 8 passed
- `tests/test_dashboard_api.py`: 34 passed
- `tests/test_decision_controller.py`: 4 passed
- `tests/test_deployment_phase4.py`: 8 passed
- `tests/test_experiments.py`: 13 passed
- `tests/test_fixes_regression.py`: 9 passed
- `tests/test_guardrails.py`: 8 passed
- `tests/test_hysteresis.py`: 9 passed
- `tests/test_kubernetes_executor.py`: 4 passed
- `tests/test_observability_phase5.py`: 11 passed
- `tests/test_policy_engine.py`: 18 passed
- `tests/test_research_fixes.py`: 11 passed
- `tests/test_scaling_safety_phase3.py`: 8 passed
- `tests/test_shadow_mode_phase7.py`: 6 passed
- `tests/test_telemetry.py`: 12 passed
- `tests/test_telemetry_phase2_correctness.py`: 12 passed

---

## 11. Risks and Preservation Strategy

| Risk | Mitigation Strategy |
| :--- | :--- |
| **Breaking existing decision logging format** | Maintain backward compatibility in `_normalize_record` so all previous records in `logs/decisions.jsonl` remain readable. |
| **Accidental cluster mutation during Replay** | Replay engine will use a dedicated `ReplayEvaluator` that does NOT instantiate or invoke `KubernetesExecutor.execute_scaling`. Tests will assert executor calls are 0. |
| **Policy engine redesign** | Strict rule: Do not replace or redesign `PolicyEngine` or `DecisionController`. Enhance outputs with structured rejection metadata and feed them to `DecisionLogger`. |
| **Frontend route or style breaking** | Reuse `base.html`, existing CSS classes, and maintain all existing navigation items and routes. |
| **Regression in existing 187 tests** | Run pytest after every phase to ensure 100% pass rate before advancing through phase gates. |

---

### PHASE 0 GATE VERIFICATION
- Full repository audit: Completed.
- Baseline test suite verified: 187/187 tests passing.
- Safe integration points identified and documented.
- Non-negotiable constraints understood: No AI/ML, deterministic policy engine preserved, zero cluster mutations in replay, production-quality integration.
- Ready to proceed to Phase 1.
