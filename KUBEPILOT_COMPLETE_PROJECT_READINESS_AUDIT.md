# KUBEPILOT: COMPLETE PROJECT AND RESEARCH READINESS AUDIT

**Project Title:** KubePilot — Kubernetes-Based Auto-Scaling Framework Using Prometheus Telemetry  
**Repository:** `https://github.com/Sri-Ram-git/Kubernetes_based_autoscalling`  
**Workspace Root:** `c:\Users\SRIRAM\design_project`  
**Audit Date:** November 12, 2026  
**Auditor Mode:** Strictly Read-Only Technical Inspection  
**Audit Scope:** 7 Core Modules, Product Functionality, Live Infrastructure, Test Suite, Experimental Evaluation (9 Metrics), and Research Paper Readiness.

---

## A. EXECUTIVE SUMMARY AND ACTUAL PROJECT COMPLETION STATUS

### A.1 High-Level Verdict
**The KubePilot project is NOT READY for final comparative benchmarking or academic paper submission.**

While core Python algorithms for rule evaluation, priority arbitration, guardrails, and Kubernetes API patching are solidly implemented and verified by 114 passing unit tests, the system has critical functional gaps, disconnected UI components, unverified live cluster requirements, and substantial discrepancies between published claims and empirical reality.

Previous benchmark reports (notably in early handoffs and `documents/markdown/EXPERIMENTS_AND_EVALUATION.md`) contain **illustrative, artifactual, and uncalibrated metrics**—such as claimed scaling response times of `<1.0s (0.0s)` and `43s faster reaction`—that were produced by calculation bugs (offset subtraction producing negative numbers clipped to `0.01s`) and telemetry residual bleed-through (Prometheus 1-minute rate smoothing carrying over CPU utilization from preceding trials). When subjected to clean experimental baselines, KubePilot frequently did not scale on short transient spikes because PromQL 1-minute smoothing intentionally dampened the surge.

Furthermore, an attempt on November 6, 2026 to execute a rigorous, in-cluster randomized experimental evaluation (`scripts/run_experimental_evaluation.py`) failed prematurely due to broken `kubectl exec` streams from the load generator pod (`kp-loadgen`), leaving behind fragmented, partial raw datasets in `experimental_evaluation/raw/` with zero complete symmetric scenario comparisons.

Currently, the Docker daemon and Minikube cluster on the host are completely stopped, making the live product, Prometheus telemetry, and end-to-end integration non-functional.

### A.2 High-Level Status Dashboard

| Dimension | Overall Status | Summary Assessment |
|---|:---:|---|
| **Core Controller Logic** | **COMPLETE** | PRAH arbitration, guardrail clamping, capacity heuristics, and rollout verification are fully coded in Python. |
| **Operational Product** | **PARTIAL** | REST API exists, but Policy Deletion is completely unimplemented; Experiments tab is orphaned/removed; live mode requires manual cluster boot. |
| **Cluster & Environment** | **BROKEN / OFFLINE** | Docker Desktop and Minikube are Stopped; ports 5000, 8080, and 9090 are offline; `kube-state-metrics` is missing from manifests. |
| **Automated Test Suite** | **PARTIAL** | 114 passed, 1 skipped. 100% of passing tests rely on mocks and in-memory stubs; only 1 test targets live Minikube and it skips when offline. |
| **Empirical Evaluation** | **INCOMPLETE** | Previous data packages contain known residual coupling artifacts; the new protocol in `experimental_evaluation/` was aborted mid-run. |
| **Research Paper Readiness** | **NOT READY** | No formal LaTeX/Word manuscript exists in repository; claims of 0.01s latency, 5% metric hysteresis band, and high concurrency protection are refuted by code and raw data. |

---

## B. SEVEN-MODULE IMPLEMENTATION STATUS TABLE

| # | Module Name | Primary Source Files | Implementation Status | Works vs Mocked | Tests Covering Module | Known Bugs, Discrepancies & Dependencies |
|:---:|---|---|:---:|:---:|---|---|
| **M1** | **Monitoring Module** (Prometheus Telemetry Collection) | [`controller/telemetry.py`](file:///c:/Users/SRIRAM/design_project/controller/telemetry.py), [`monitoring/prometheus-config.yaml`](file:///c:/Users/SRIRAM/design_project/monitoring/prometheus-config.yaml) | **PARTIAL** | Works live when Prometheus is up; fallback to `SimulatedTelemetryProvider` when offline. | `tests/test_telemetry.py` (12 tests) | Only vector instant queries (`/api/v1/query`) implemented; no range queries. `kube-state-metrics` missing from cluster manifests. PromQL `rate(...[1m])` creates 60s smoothing lag. 100% of automated tests use mocked HTTP sessions. |
| **M2** | **Telemetry Processing Module** (Validation, Normalization & Quality) | [`controller/telemetry.py`](file:///c:/Users/SRIRAM/design_project/controller/telemetry.py) (`MetricSample`, `MetricStatus`) | **COMPLETE** | Works live. Pure Python deterministic validation. | `tests/test_telemetry.py` (12 tests), `tests/test_decision_controller.py` (2 tests) | Enforces 7 statuses (`VALID`, `MISSING`, `STALE`, `ERROR`, `SIMULATED`, `INVALID`, `UNAVAILABLE`). Finite number check (`math.isfinite`) rejects NaN/Inf. CPU normalized to $100\text{m}$ requests. Rejection of any metric drops entire cycle to `HOLD`. |
| **M3** | **Policy Engine Module** (Storage, Loading & Rule Evaluation) | [`controller/policy_engine.py`](file:///c:/Users/SRIRAM/design_project/controller/policy_engine.py), [`policies/scaling-policies.yaml`](file:///c:/Users/SRIRAM/design_project/policies/scaling-policies.yaml) | **COMPLETE** | Works live. Reads/writes YAML files atomically. | `tests/test_policy_engine.py` (18 tests) | Strict schema validation. Operators (`>`, `>=`, `<`, `<=`, `==`, `!=`). Explicit boundary comparisons. Condition duration persistence (`_breach_timestamps`). Does not support multi-condition AND/OR rules within a single YAML policy rule. |
| **M4** | **Scaling Decision Controller** (PRAH Arbitration, Cooldown, Hysteresis) | [`controller/decision_controller.py`](file:///c:/Users/SRIRAM/design_project/controller/decision_controller.py) | **PARTIAL** | Works live. Pure Python deterministic logic. | `tests/test_decision_controller.py` (4 tests), `tests/test_hysteresis.py` (4 tests) | **Discrepancy:** The widely claimed "5% hysteresis band" (`self.hysteresis_band_percent = 5.0`) is assigned in `__init__` but **NEVER USED** in any calculation. Anti-flapping is enforced purely as a time delay (`min_direction_flip_delay_seconds = 30.0s`). Tie-breaking (`SCALE_OUT_WINS`) and 60s cooldown are fully functional. |
| **M5** | **Scaling Strategy Coordinator** (Ownership & Coordination) | [`controller/strategy_coordinator.py`](file:///c:/Users/SRIRAM/design_project/controller/strategy_coordinator.py) | **COMPLETE** | Works live when cluster is connected. | `tests/test_capacity_validator.py` (3 tests) | Enforces exclusive ownership via `check_competing_hpa()`; halts scaling if Native HPA is detected. Coordinates guardrails, capacity pre-checks, and Kubernetes executor. Only implements single strategy (Deployment replica scaling). |
| **M6** | **Guardrails and Execution Module** (Bounds & Capacity Validation) | [`controller/guardrails.py`](file:///c:/Users/SRIRAM/design_project/controller/guardrails.py), [`controller/capacity_validator.py`](file:///c:/Users/SRIRAM/design_project/controller/capacity_validator.py) | **COMPLETE** | Works live. Pure logic + Kubernetes Node API queries. | `tests/test_guardrails.py` (8 tests), `tests/test_capacity_validator.py` (12 tests) | Guardrail clamps bounds ($2 \le N \le 10$) and step sizes (+2/-1). Capacity validator inspects node allocatable CPU/RAM against committed pod requests across all active pods; filters cordoned nodes and taints. Rejects scale-out on `INSUFFICIENT_CPU` or `INSUFFICIENT_MEMORY`. |
| **M7** | **Kubernetes Integration & Verification Module** (API & Rollout Verification) | [`controller/kubernetes_executor.py`](file:///c:/Users/SRIRAM/design_project/controller/kubernetes_executor.py) | **COMPLETE** | Works live. Communicates via official `kubernetes` client. | `tests/test_kubernetes_executor.py` (4 tests), `tests/test_fixes_regression.py` (case 5) | Scales via `patch_namespaced_deployment_scale`. Synchronously polls cluster until `ready_replicas == target_replicas`. Filters terminating pods (`deletion_timestamp is not None`). Inspects conditions for `ProgressDeadlineExceeded` and fatal container states (`CrashLoopBackOff`, `ImagePullBackOff`). 15s default timeout can be tight for slow image pulls. |

---

## C. ACTUAL PRODUCT FUNCTIONALITY

### C.1 Feature-by-Feature Verification

| Feature / Subsystem | Implementation Details | Operational State | Identified Gaps / Failure Modes |
|---|---|:---:|---|
| **Prometheus Telemetry** | `PrometheusTelemetryProvider.query_instant()` | **BLOCKED** | Prometheus is offline (`localhost:9090` connection refused). Controller falls back to `SimulatedTelemetryProvider` when simulation enabled, or returns `MetricStatus.UNAVAILABLE`. |
| **Policy Creation & Editing** | `POST /api/policies`, `PUT /api/policies/<id>` | **FUNCTIONAL** | Validates schema, persists atomically via temporary file replacement, reloads engine without restarting service. Tested and verified in `test_dashboard_api.py`. |
| **Policy Deletion** | N/A | **NOT IMPLEMENTED** | **Missing from API and UI.** No `DELETE /api/policies/<id>` endpoint exists in [`dashboard/app.py`](file:///c:/Users/SRIRAM/design_project/dashboard/app.py). No `deletePolicy()` function exists in [`dashboard/static/js/dashboard.js`](file:///c:/Users/SRIRAM/design_project/dashboard/static/js/dashboard.js). No Delete button in [`dashboard/templates/policies.html`](file:///c:/Users/SRIRAM/design_project/dashboard/templates/policies.html). |
| **Priority Arbitration** | PRAH in `DecisionController.compute_decision()` | **FUNCTIONAL** | Higher priority policies strictly take precedence. Tie-breaking between opposing actions resolves in favor of `SCALE_OUT`. |
| **Replica Scaling** | `KubernetesExecutor.execute_scaling()` | **FUNCTIONAL (When Cluster Online)** | Currently fails because Minikube is stopped. In dry-run mode, returns preview without cluster mutation. In live mode, fails safely with clear HTTP 409 error. |
| **Guardrails & Bounds** | `GuardrailEngine.validate_action()` | **FUNCTIONAL** | Clamps scaling step to +2 / -1; enforces minimum 2 and maximum 10 replicas; filters redundant scaling actions. |
| **Capacity Admission Check** | `CapacityValidator.validate_scale_out()` | **FUNCTIONAL** | Evaluates node headroom. Blocks scale-out if unreserved CPU/RAM cannot host additional pod request ($100\text{m}$ / $128\text{Mi}$). |
| **Cooldown & Hysteresis** | `DecisionController` timers | **PARTIAL** | Cooldown timer (60s) works. Hysteresis anti-flapping is purely a 30s direction-flip timer; **the 5% metric deadband is completely uncomputed**. |
| **Rollout Verification** | `KubernetesExecutor` polling loop | **FUNCTIONAL** | Polls pod conditions and readiness; aborts immediately on fatal container states (`CrashLoopBackOff`, `ImagePullBackOff`, `Unschedulable`). |
| **Audit Logging** | `DecisionLogger.log_cycle()` | **FUNCTIONAL** | Appends structured JSON Lines to `logs/decisions.jsonl`. Provides in-memory circular buffer for `GET /api/history`. |
| **Dashboard UI Data Integration** | Flask HTML templates + `dashboard.js` polling | **FUNCTIONAL** | All active pages (`/overview`, `/workloads`, `/telemetry`, `/policies`, `/decisions`, `/history`, `/system-health`) correctly consume backend REST endpoints and display "Unavailable" when offline instead of dummy values. |
| **Dashboard Operational Controls** | Guarded Scale, Live Toggle, Cooldown Reset | **FUNCTIONAL** | Manual scale requires cluster connectivity; live toggle enforces safety checks; cooldown reset functions as expected. |

### C.2 Dummy, Disconnected, or Orphaned Features
1. **Orphaned Benchmark Experiment JS Code in Dashboard:**
   - In [`dashboard/static/js/dashboard.js`](file:///c:/Users/SRIRAM/design_project/dashboard/static/js/dashboard.js) lines 954–1317, 360 lines of JavaScript code (`fetchExperimentsState`, `triggerExperiment`, `updateActiveMonitor`, `renderOverviewBenchmarkTable`, `pollActiveExperiment`, `stopActiveExperiment`, `viewHistoricalRun`, `renderExperimentResults`, `renderExperimentHistory`) reference DOM elements (`exp-active-card`, `benchmark-summary-table`, `exp-history-tbody`, `exp-status-pill`) that were completely deleted from [`dashboard/templates/overview.html`](file:///c:/Users/SRIRAM/design_project/dashboard/templates/overview.html) and `base.html`.
   - The `/experiments` navigation route was intentionally removed (`test_experiments_nav_tab_and_overview_clean` tests this), leaving this JS dead and producing console errors when invoked.
2. **Disconnected Scenario Injection Function:**
   - `dashboard.js` line 878 defines `injectScenario(scenario)`, but there are no buttons or UI controls in `overview.html` or `decisions.html` to trigger it.
3. **Missing Policy Delete Button:**
   - Users can create, edit, enable, disable, and adjust thresholds of policies, but can never delete a policy from the UI or API.

---

## D. KUBERNETES AND ENVIRONMENT AUDIT

### D.1 Current Host Environment Status

```
Host OS: Microsoft Windows (Kernel WSL2: 6.6.87.2-microsoft-standard-WSL2)
Active Python: Python 3.13.14 (Windows Apps executable)
Pytest Version: pytest 9.1.1 (Plugins: anyio-4.14.0, asyncio-1.4.0, cov-7.1.0)
Docker Desktop Service: STOPPED (com.docker.service)
Minikube Cluster: STOPPED (host: Stopped, kubelet: Stopped, apiserver: Stopped)
Kubectl Client: v1.36.1 (API connection refused: dial tcp 127.0.0.1:54498)
Prometheus Service (:9090): OFFLINE (Port 9090 not listening)
Dashboard Service (:5000 / :5055): OFFLINE (Port 5055 not listening)
Sample Workload Service (:8080): OFFLINE (Port 8080 not listening)
```

### D.2 In-Cluster Configuration & Manifest Verification

* **Target Workload (`app/sample-app.yaml`):**
  * Namespace: `autoscaling-demo` | Deployment: `sample-web-app`
  * Container Image: `sample-web-app:latest` (`imagePullPolicy: IfNotPresent`)
  * Resource Requests: CPU `100m` ($0.100\text{ cores}$), Memory `128Mi` ($134,217,728\text{ bytes}$)
  * Resource Limits: CPU `500m` ($0.500\text{ cores}$), Memory `256Mi` ($268,435,456\text{ bytes}$)
  * Probes: Liveness (`/healthz` :8080), Readiness (`/readyz` :8080)
* **Native Baseline HPA (`k8s/baseline-hpa.yaml`):**
  * Target: `Deployment/sample-web-app`
  * Boundaries: `minReplicas: 2`, `maxReplicas: 10`
  * Metric Target: CPU averageUtilization = $75\%$ (corresponds to $75\text{m}$ per pod, matching $0.150\text{ cores}$ for 2 baseline pods).
* **Autoscaling Controller & Dashboard (`k8s/controller-deployment.yaml`, `k8s/dashboard-deployment.yaml`):**
  * Deployment `autoscaling-controller`: 1 replica, mounted with `kubepilot-policies-pvc` (100Mi) at `/app/policies`. Uses an initContainer (`busybox:1.36`) to seed default YAML policies.
  * RBAC (`k8s/controller-rbac.yaml`): Least-privilege `Role` for `deployments/scale`, `pods`, `hpa`; `ClusterRole` for reading cluster `nodes`.
* **Prometheus Setup (`monitoring/prometheus-deployment.yaml`, `monitoring/prometheus-config.yaml`):**
  * Scrapes `kubernetes-pods` (port 8080) and `kubernetes-cadvisor`.
  * **Critical Absence:** `kube-state-metrics` is NOT deployed. Metrics such as `kube_pod_status_ready` or `kube_deployment_status_replicas_ready` do not exist in Prometheus TSDB. KubePilot bypasses this by querying the Kubernetes API directly.

### D.3 Controller Ownership Coordination
* **Conflict Potential:** High if uncoordinated. `kube-controller-manager` (Native HPA) and KubePilot both patch `sample-web-app.spec.replicas`.
* **Safety Mechanism:** KubePilot's `StrategyCoordinator.check_competing_hpa()` queries `AutoscalingV2Api` and actively halts mutation if Native HPA is present (`Action rejected: Competing native HPA detected`).
* **Reproducibility Assessment:** The environment **CANNOT** support reproducible experiments in its current state. Docker and Minikube must be running; Prometheus must be collecting real cAdvisor data; and load generation must run inside the cluster (to prevent host port-forward connection pinning).

---

## E. AUTOMATED TESTING AND LIVE VALIDATION STATUS

### E.1 Test Suite Execution Breakdown

The automated test suite was executed in read-only test mode using Python 3.13:
```
============================= test session starts =============================
platform win32 -- Python 3.13.14, pytest-9.1.1, pluggy-1.6.0
collected 115 items

tests\test_capacity_validator.py ............                            [ 10%]
tests\test_dashboard_api.py ...............................              [ 37%]
tests\test_decision_controller.py ....                                   [ 40%]
tests\test_experiments.py .............                                  [ 52%]
tests\test_fixes_regression.py ....s....                                 [ 60%]
tests\test_guardrails.py ........                                        [ 66%]
tests\test_hysteresis.py ....                                            [ 70%]
tests\test_kubernetes_executor.py ....                                   [ 73%]
tests\test_policy_engine.py ..................                           [ 89%]
tests\test_telemetry.py ............                                     [100%]

================= 114 passed, 1 skipped in 151.29s (0:02:31) ==================
```

* **Total Tests Collected:** 115
* **Passed Tests:** 114
* **Failed Tests:** 0
* **Skipped Tests:** 1 (`tests/test_fixes_regression.py::test_case_5_live_scaling_real_deployment_mutation`, skipped because Minikube is unreachable).

### E.2 Mock vs. Live Kubernetes Communication Audit

| Test Module | Test Count | Mock vs. Live Nature | Kubernetes Communication | Prometheus Communication |
|---|:---:|---|:---:|:---:|
| `test_capacity_validator.py` | 12 | **Mocked** (MagicMock node/pod specs) | None | None |
| `test_dashboard_api.py` | 31 | **Mocked / In-Memory** (Flask client + mocked K8s API) | None | None |
| `test_decision_controller.py` | 4 | **In-Memory** (Synthesized MetricSample objects) | None | None |
| `test_experiments.py` | 13 | **In-Memory / Stubs** (Mocked controller) | None | None |
| `test_fixes_regression.py` | 9 | **Hybrid** (8 mocked/stubbed, 1 live cluster test) | **Case 5 only (Skipped)** | None |
| `test_guardrails.py` | 8 | **In-Memory** (Pure mathematical boundary tests) | None | None |
| `test_hysteresis.py` | 4 | **In-Memory** (Time progression stubs) | None | None |
| `test_kubernetes_executor.py` | 4 | **Mocked** (Mocked AppsV1Api patch/get responses) | None | None |
| `test_policy_engine.py` | 18 | **In-Memory** (YAML parsing and rule evaluation) | None | None |
| `test_telemetry.py` | 12 | **Mocked** (`unittest.mock.patch("requests.Session.get")`) | None | None |

> [!CRITICAL]
> **114 out of 115 automated tests rely entirely on mocks, stubs, and in-memory structures.**  
> Passing this test suite proves that the internal algorithm logic is sound. It **DOES NOT** prove that the system can connect to a real Minikube cluster, query a live Prometheus TSDB, schedule pods across physical nodes, or scale under actual network traffic. Scaling has only been verified against a live cluster in standalone script executions (`run_functional_tests_v2.py`), never in continuous automated regression.

---

## F. NINE-METRIC EXPERIMENTAL READINESS TABLE

The project plans to evaluate 9 core comparative metrics between KubePilot (PRAH) and Native Kubernetes HPA. The table below details the actual state of instrumentation, data availability, calculation validity, and empirical support.

| # | Metric Name | Instrumentation Exists? | Data Collected? | Actual Values Recoverable? | Calculations Correct? | HPA vs. KubePilot Equivalent? | Metric Category (Actual / Calc / Est / Unavail) | Discrepancies, Estimates & Empirical Truth |
|:---:|---|:---:|:---:|:---:|:---:|:---:|:---:|---|
| **M1** | **Scaling Decision Latency (ms)** | **Partial** (`time.perf_counter` in `run_experimental_evaluation.py`) | Only in partial Nov 6 trials | Recoverable for KubePilot only (~15–25ms) | Correct for KubePilot | **NO** (HPA exposes no decision timestamp; internal to controller-manager) | **Unavailable for HPA; Calculated for KubePilot** | **Unsupported Claim:** Previous reports claiming KubePilot decision latency was faster than HPA are methodologically invalid because HPA decision latency is unmeasured. |
| **M2** | **Scaling Execution Time (s)** | **Yes** (1s polling loop from patch to `readyReplicas == target`) | Yes, in `research_evidence_v3` (E2, E3, E6) | Yes | Correct when scaling occurs | **YES** (Both observe same pod container rollout) | **Actual** (when scaling occurs) | In trials where no scaling was triggered (e.g. E1, E4), $T_{\text{ready}}$ is N/A. In E2, HPA took $25.59 \pm 6.32\text{s}$; KubePilot took $10.72\text{s}$ in E6. |
| **M3** | **Application Response Time (ms)** | **Yes** (Per-request latency logged by client) | Yes, thousands of requests in CSVs | Yes | Correct ($p_{50}, p_{95}, p_{99}$, mean) | **YES** (Identical client hitting Service) | **Actual** | Under nominal load, both show ~28–46ms. Under sudden 12-thread bursts, both experienced severe tail latency ($p_{95} > 1000\text{ms}$) due to WSGI thread saturation. |
| **M4** | **Throughput (req/s)** | **Yes** (`completed_requests / duration`) | Yes | Yes | Correct | **YES** | **Actual** | In E3 (Spike) Trials 1 & 2, recorded throughput was **0.0 req/s** because all 68 burst requests failed with connection refusals. |
| **M5** | **Application Error Rate (%)** | **Yes** (`failed / total * 100`) | Yes | Yes | Correct | **YES** | **Actual** | Claim of "0% error rate under spike" in `EXPERIMENTS_AND_EVALUATION.md` is **FALSE**. Raw data shows error rates up to **31.4%** during sudden concurrency bursts. |
| **M6** | **CPU Utilization (% Request)** | **Yes** (Prometheus cAdvisor vector query) | Yes | Yes | Correct (normalized to $100\text{m}$ request) | **YES** (Both evaluated against $75\text{m}$ threshold) | **Actual / Calculated** | PromQL `rate(...[1m])` is a 60-second moving average. A 20s spike reaches only ~35% average CPU, preventing KubePilot from scaling on transient bursts. |
| **M7** | **Memory Utilization (% Limit)** | **Yes** (Prometheus cAdvisor vector query) | Yes | Yes | Correct (normalized to $256\text{Mi}$ limit) | **YES** | **Actual** | Workload is CPU-bound; memory remained stable at ~15–20% across all trials. |
| **M8** | **Scaling Direction Reversals (Count)** | **Yes** (Tracking sign changes in desired replicas) | Yes (recorded as 0 in all runs) | Yes | Correct | **NO** (HPA uses 300s stabilization window; KubePilot uses 60s cooldown) | **Actual (Trivialized)** | Reversals were 0 because trials were too short (20–55s) to allow cooldown/stabilization timers to expire. True anti-flapping across multi-cycle oscillations has not been evaluated. |
| **M9** | **Execution Verification Success (%)** | **Yes** (Check `ready == desired` within timeout) | Yes, for KubePilot | Yes | Correct | **NO** (Native HPA does not implement verification; it fires and forgets) | **Actual for KubePilot; N/A for HPA** | Compares an architectural feature present in KubePilot to a non-existent feature in HPA. Cannot be framed as a statistical comparison. |

---

## G. RESEARCH PAPER READINESS AND UNSUPPORTED CLAIMS

### G.1 Manuscript Availability
* **Status:** **NO FORMAL MANUSCRIPT EXISTS.**
* There are no `.tex`, `.docx`, or publication-formatted draft files in the repository.
* Available research documentation consists solely of:
  - Markdown claim matrices (`research_evidence_v3/paper_claims_matrix.md`)
  - Analysis write-ups (`research_evidence_v3/results_analysis.md`)
  - Documentation summaries (`documents/markdown/EXPERIMENTS_AND_EVALUATION.md`)
  - Handoff logs (`FINAL_HANDOFF_V3.md`)

### G.2 Audit of Academic Claims

| Claim ID | Paper Claim | Current Technical Reality | Academic Recommendation |
|:---:|---|---|---|
| **C1** | **Multi-Metric Conflict Resolution** | **Supported by Code:** Implemented via priority integer ordering ($1 \le P \le 100$). | Maintain claim, but explicitly clarify it uses integer priority ranking, not multi-objective Pareto optimization. |
| **C2** | **Deterministic Priority Arbitration** | **Supported by Code & Test:** Verified in unit tests and Scenario E6. | Maintain claim. |
| **C3** | **5% Hysteresis Band Anti-Flapping** | **UNSUPPORTED BY IMPLEMENTATION:** `self.hysteresis_band_percent = 5.0` is completely unused in `controller/decision_controller.py`. Anti-flapping is purely a 30s direction-flip timer delay. | **Must be corrected:** Either implement the 5% threshold deadband in code or rewrite the paper claim to describe a temporal direction-flip delay. |
| **C4** | **Pre-Scaling Capacity Guardrail** | **Supported by Code:** Evaluates node allocatable CPU/RAM vs committed requests. | Maintain claim, noting it is a pre-admission heuristic and physical binding remains with `kube-scheduler`. |
| **C5** | **Verified Pod Readiness** | **Supported by Code:** Synchronously polls pod conditions and container states before completing. | Maintain claim. |
| **C6** | **Sub-Second Scaling Reaction (<1.0s / 0.0s)** | **REFUTED AS AN ARTIFACT:** Caused by negative time differences in offset subtraction (`trigger_start_time = trial_start + 20s` clipped to `0.01s`) and residual Prometheus CPU carryover. | **MUST BE ELIMINATED.** Report true reaction times: Native HPA reacted in $13.58 \pm 0.64\text{s}$; KubePilot under clean baselines held at 2 replicas. |
| **C7** | **Superior Reactivity on Sudden Spikes (<25s)** | **REFUTED BY EMPIRICAL DATA:** In Scenario E3, Native HPA scaled to 3 pods in $8.02\text{s}$, while KubePilot did not scale at all (PromQL 1m rate smoothing damped the 20s spike). | **MUST BE REVISED:** Acknowledge PromQL rate smoothing deliberately prioritizes anti-flapping stability over sub-25s transient spike reaction. |
| **C8** | **Microservice Latency Protection Under Concurrency** | **REFUTED BY EMPIRICAL DATA:** Single-process WSGI server crashed/dropped requests (up to 31.4% error rate) under 12-thread bursts before pods could be provisioned. | **MUST BE REVISED:** Clarify that single-metric CPU autoscaling cannot prevent connection pool exhaustion during sudden concurrency surges; multi-metric RPS/concurrency policies are required. |
| **C9** | **Orderly Downscaling & Cooldown** | **Observed in Theory, Not in Full Practice:** Downscaling was held by 60s cooldown and 300s HPA stabilization window, meaning scale-in was never physically completed in short trials. | Require longer trials (300s+) to observe full scale-in dynamics. |
| **C10** | **Fail-Safe Operation on Outages** | **Supported by Code:** Degrades to `HOLD` on telemetry or API errors. | Maintain claim. |

---

## H. CRITICAL BLOCKERS

### Blocker 1: Host Docker Daemon and Minikube Cluster Are Offline
* **Root Cause:** Windows Service `com.docker.service` is stopped, leaving the Docker engine, Minikube VM/container, and Kubernetes API endpoint unreachable.
* **Impact:** Prevents any live controller execution, dashboard cluster inspection, or experimental benchmarking. `test_case_5_live_scaling_real_deployment_mutation` skips automatically.
* **Resolution:** Start Docker Desktop service (`Start-Service com.docker.service`), run `minikube start --driver=docker`, and verify API connectivity (`kubectl get nodes`).

### Blocker 2: Missing Policy Deletion Functionality in API and Dashboard
* **Root Cause:** No endpoint exists for `DELETE /api/policies/<policy_id>` in `dashboard/app.py`, and no delete handler exists in `dashboard.js` or `policies.html`.
* **Impact:** Users and automated pipelines cannot delete obsolete or faulty policies through the product API or UI.
* **Resolution:** Implement `DELETE` route in `dashboard/app.py`, wire `deletePolicy()` in `dashboard.js`, and add action button in `policies.html`.

### Blocker 3: Unimplemented 5% Metric Hysteresis Band in Decision Controller
* **Root Cause:** Variable `hysteresis_band_percent` is assigned in `DecisionController.__init__` but never evaluated in `compute_decision()`.
* **Impact:** Severe discrepancy between published paper claims and actual code. System relies entirely on a 30s temporal flip delay rather than a true metric deadband.
* **Resolution:** Add mathematical deadband logic: suppress scale-in if metric is within $T \times (1 \pm \text{band}/100)$ of threshold.

### Blocker 4: In-Cluster Load Generator Stream Failures Aborting Randomized Benchmarks
* **Root Cause:** `scripts/run_experimental_evaluation.py` executes `/tmp/lg.py` inside `kp-loadgen` via `kubectl exec`. Network drops or process exits cause dropped streams, triggering trial exclusions and script aborts.
* **Impact:** Benchmark evaluation cannot run to completion; left `experimental_evaluation/raw/` in a fragmented, unpaired state.
* **Resolution:** Replace interactive `kubectl exec` pipe with a persistent job or self-contained in-cluster runner writing results directly to a persistent volume or HTTP collector.

### Blocker 5: Sample Web App Single-Process Concurrency Saturation
* **Root Cause:** `app/app.py` runs on a lightweight single-threaded WSGI server without process pooling.
* **Impact:** Under 12-thread bursts, the socket backlog overflows, producing HTTP 500/connection refused errors (up to 31.4%) before CPU metrics can trigger autoscaling.
* **Resolution:** Package `app/app.py` with `gunicorn -w 4` or `uvicorn` in its container image.

---

## I. MISSING IMPLEMENTATION WORK

1. **Dashboard UI Cleanup:**
   - Either re-integrate the Experiments UI panel into `overview.html` and `base.html` or delete the 360 lines of dead code in `dashboard.js` (lines 954–1317) to prevent JavaScript runtime errors.
2. **Auto-Rollback on Scaling Failure:**
   - If `KubernetesExecutor` detects `CrashLoopBackOff`, `ImagePullBackOff`, or `Unschedulable` during pod rollout, it currently logs the error and leaves `desired_replicas` stranded. It should automatically patch `spec.replicas` back to `initial_replicas`.
3. **Range Query Telemetry Support:**
   - Implement `/api/v1/query_range` in `PrometheusTelemetryProvider` to allow the dashboard to render true historical metric sparklines rather than relying solely on polling instant queries.
4. **Cluster Manifest Enhancement (`kube-state-metrics`):**
   - Add a deployment manifest for `kube-state-metrics` and a corresponding scrape job in `monitoring/prometheus-config.yaml` to ensure standard Kubernetes telemetry exists in Prometheus TSDB.

---

## J. PRIORITISED COMPLETION ROADMAP

### Phase P0: Critical Blockers Preventing a Working Product

#### Task P0.1: Environment Activation
* **What to do:** Start Docker Desktop service, boot Minikube cluster, verify node health and port bindings.
* **Why necessary:** Prerequisites for all live controller, Prometheus, and cluster operations.
* **Files:** None (Operational).
* **Dependencies:** Docker Desktop, Minikube CLI.
* **Verification:** `kubectl get nodes` returns `Ready`; `kubectl cluster-info` succeeds.
* **Cluster Access:** Required.

#### Task P0.2: Implement Policy Deletion in API and UI
* **What to do:** 
  1. Add `@app.route("/api/policies/<policy_id>", methods=["DELETE"])` in `dashboard/app.py`.
  2. Implement `deletePolicy(policyId)` in `dashboard/static/js/dashboard.js`.
  3. Add `<button class="btn btn-sm btn-danger" onclick="deletePolicy(...)">Delete</button>` in `dashboard/templates/policies.html`.
* **Why necessary:** Complete fundamental CRUD requirements for policy management.
* **Files:** `dashboard/app.py`, `dashboard/static/js/dashboard.js`, `dashboard/templates/policies.html`.
* **Dependencies:** None.
* **Verification:** New pytest test in `tests/test_dashboard_api.py` validating 200 OK and persistent removal from YAML.
* **Cluster Access:** Not required.

#### Task P0.3: Implement Metric Hysteresis Band in Decision Controller
* **What to do:** In `controller/decision_controller.py`, implement mathematical deadband checking using `self.hysteresis_band_percent` so that metrics oscillating within 5% of threshold do not trigger opposing proposals.
* **Why necessary:** Aligns code with research claims and prevents borderline threshold oscillation.
* **Files:** `controller/decision_controller.py`, `tests/test_hysteresis.py`.
* **Dependencies:** None.
* **Verification:** Unit tests in `test_hysteresis.py` asserting that metric values within 5% of threshold are held.
* **Cluster Access:** Not required.

#### Task P0.4: Clean Up Orphaned Dashboard JavaScript Code
* **What to do:** Remove lines 954–1317 in `dashboard/static/js/dashboard.js` (or cleanly wire them if an experiments view is restored).
* **Why necessary:** Eliminates console errors and broken DOM queries.
* **Files:** `dashboard/static/js/dashboard.js`.
* **Dependencies:** None.
* **Verification:** Clean browser console on all dashboard routes.
* **Cluster Access:** Not required.

---

### Phase P1: Missing Core Implementation

#### Task P1.1: Multi-Worker Web Server for Sample Workload
* **What to do:** Update `app/Dockerfile` and `app/requirements.txt` to run `gunicorn -w 4 -b 0.0.0.0:8080 app:app`.
* **Why necessary:** Prevents socket connection refusal and 31.4% error rates under concurrent burst testing.
* **Files:** `app/Dockerfile`, `app/requirements.txt`, `app/sample-app.yaml`.
* **Dependencies:** `gunicorn`.
* **Verification:** Run 12-thread concurrency test without dropped connections.
* **Cluster Access:** Required (to build/deploy updated image).

#### Task P1.2: Automatic Rollback on Rollout Failure
* **What to do:** In `KubernetesExecutor.execute_scaling()`, if pod inspection detects fatal failure (`CrashLoopBackOff`, `ImagePullBackOff`, `Unschedulable`), automatically patch `spec.replicas` back to `initial_replicas`.
* **Why necessary:** Prevents cluster from staying in a broken, half-provisioned state.
* **Files:** `controller/kubernetes_executor.py`, `tests/test_kubernetes_executor.py`.
* **Dependencies:** None.
* **Verification:** Unit test simulating `ImagePullBackOff` and verifying rollback patch is sent.
* **Cluster Access:** Not required.

#### Task P1.3: Robust In-Cluster Benchmark Execution Pipeline
* **What to do:** Refactor `scripts/run_experimental_evaluation.py` to decouple load generation from interactive `kubectl exec` streams; write output files directly to shared volume or local directory upon completion.
* **Why necessary:** Prevents benchmark runs from crashing mid-trial due to stream drops.
* **Files:** `scripts/run_experimental_evaluation.py`, `scripts/lg_pod.py`.
* **Dependencies:** Kubernetes API.
* **Verification:** Successful execution of a 2-trial baseline without stream loss.
* **Cluster Access:** Required.

---

### Phase P2: Integration and Functional Verification

#### Task P2.1: Live Cluster Automated Test Verification
* **What to do:** Boot cluster and run full pytest suite, ensuring `test_case_5_live_scaling_real_deployment_mutation` executes and passes against real Minikube deployment.
* **Why necessary:** Validates real Kubernetes API client interaction in automated CI.
* **Files:** `tests/test_fixes_regression.py`.
* **Dependencies:** Running Minikube cluster.
* **Verification:** `pytest -v` shows 115 passed, 0 skipped, 0 failed.
* **Cluster Access:** Required.

#### Task P2.2: Unbuffered Logging for Verification Reports
* **What to do:** Update `scripts/run_functional_tests_v2.py` and benchmark runners to write unbuffered stdout/stderr (`python -u`) to eliminate 0-byte log files.
* **Why necessary:** Ensures full audit trail in evidence packages.
* **Files:** `scripts/run_functional_tests_v2.py`, `scripts/run_benchmarks_v3.py`.
* **Dependencies:** None.
* **Verification:** Logs in `logs/` directory have non-zero size after test runs.
* **Cluster Access:** Required.

---

### Phase P3: Benchmark Instrumentation and Actual Experiments

#### Task P3.1: Mandatory Telemetry Quiescence Enforcer
* **What to do:** Enforce a strict 90–120s inter-trial cooldown in benchmark runners, actively polling Prometheus until `cpu_utilization_percent < 20.0%` before starting subsequent trials.
* **Why necessary:** Eliminates residual Prometheus 1-minute rate smoothing bleed-through that generated false reaction times in prior tests.
* **Files:** `scripts/run_experimental_evaluation.py`.
* **Dependencies:** Prometheus API.
* **Verification:** Log confirmation of CPU quiescence before every trial launch.
* **Cluster Access:** Required.

#### Task P3.2: Complete Symmetric 6-Scenario Evaluation
* **What to do:** Execute the full benchmark suite across all 6 scenarios (`low`, `moderate`, `spike`, `sustained_high`, `reduction_recovery`, `variable`) for both Native HPA and KubePilot with $N \ge 5$ trials per system.
* **Why necessary:** Generates genuine, statistically valid empirical evidence for all 9 metrics.
* **Files:** `scripts/run_experimental_evaluation.py`, `scripts/analyze_and_report.py`.
* **Dependencies:** Minikube, Prometheus, loadgen pod.
* **Verification:** Full symmetric JSON and CSV datasets in `experimental_evaluation/raw/` with zero missing pairs.
* **Cluster Access:** Required.

#### Task P3.3: Reconcile and Plot Publication Figures
* **What to do:** Execute `scripts/analyze_and_report.py` to compile summary CSVs, statistical tables (mean, median, standard deviation, p95), and publication-grade PDF/PNG charts.
* **Why necessary:** Produces un-doctored, verifiable data figures for the research paper.
* **Files:** `scripts/analyze_and_report.py`.
* **Dependencies:** `matplotlib`, `numpy`, `pandas`.
* **Verification:** Generated figures match raw datasets with zero discrepancy.
* **Cluster Access:** Not required.

---

### Phase P4: Research Paper Corrections and Final Submission

#### Task P4.1: Author Formal IEEE Conference Manuscript
* **What to do:** Create formal LaTeX manuscript (`research/paper/KubePilot_IEEE.tex`) using standard IEEE conference template (`IEEEtran`).
* **Why necessary:** No paper draft currently exists in the repository.
* **Files:** New directory `research/paper/`.
* **Dependencies:** LaTeX toolchain.
* **Verification:** Clean PDF compilation.
* **Cluster Access:** Not required.

#### Task P4.2: Revise Abstract and Results to Match Empirical Reality
* **What to do:** 
  - Remove all claims of `<1.0s (0.0s)` reaction time and "43s faster reaction".
  - Explicitly report that PromQL 1-minute rate smoothing intentionally dampens short transient spikes (<25s) to preserve anti-flapping stability.
  - Transparently document that single-metric CPU autoscaling cannot prevent microservice socket exhaustion under intense concurrency surges without parallel RPS/concurrency policies.
* **Why necessary:** Complies with strict scientific and IEEE academic integrity standards.
* **Files:** `research/paper/KubePilot_IEEE.tex`, `documents/markdown/EXPERIMENTS_AND_EVALUATION.md`.
* **Dependencies:** Phase P3 benchmark outputs.
* **Verification:** Peer review check against raw experimental data.
* **Cluster Access:** Not required.

---

## CONCLUSION

The core algorithms of KubePilot represent solid systems engineering with strict separation of concerns, deterministic priority arbitration, and explainable safety guardrails. However, previous benchmark documentation contains inaccurate numbers caused by calculation bugs and telemetry coupling, essential product features like policy deletion are missing, the live cluster environment is currently offline, and a formal research paper draft has not yet been authored.

Following the prioritized roadmap above will bridge the gap from an unverified prototype to a reproducible, academically defensible publication.
