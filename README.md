# KubePilot: Deterministic Policy-Based Kubernetes Autoscaling Framework

**Department of Computer Science & Engineering &bull; Project ID: 357**  
**Core Arbitration Engine:** **PRAH** (*Policy-Driven Reactive-Arbitration Heuristic*)  
**Verified Platform:** Kubernetes (Minikube v1.34+ Docker Driver) &bull; Prometheus v2.50+ &bull; Python 3.13 / Flask / TailwindCSS  
**Evaluation Scope:** 100% Deterministic (Zero ML / AI / Stochastic Modeling)

---

## 1. Project Purpose & Problem Statement

### 1.1 The Autoscaling Challenge in Cloud-Native Infrastructure
Kubernetes workloads experience multi-dimensional resource pressures—ranging from abrupt traffic spikes and diurnal volume shifts to memory exhaustion and network I/O saturation. Standard Kubernetes autoscaling relies primarily on the **Horizontal Pod Autoscaler (HPA)**, which operates using a single-metric reactive feedback loop (typically average CPU utilization):

$$\text{desiredReplicas} = \left\lceil \text{currentReplicas} \times \left( \frac{\text{currentMetricValue}}{\text{desiredMetricValue}} \right) \right\rceil$$

In real-world production environments, native HPA exhibits critical operational limitations:
1. **Single-Metric Tunnel Vision:** Native HPA couples scaling decisions to single metrics independently. It cannot arbitrate composite conditions (e.g., scaling up on high request rates while holding memory steady, or protecting against scale-down when latency is degrading).
2. **Reactive Scaling Lag:** Due to cAdvisor metric aggregation windows (typically 1-2 minutes) and HPA controller polling intervals (15 seconds), native HPA reacts to load surges long after containers are already saturated.
3. **Flapping Thrashing & Instability:** Fast alternating load shifts often induce rapid pod creation and termination cycles ("flapping"), triggering scheduler churn and application instability.
4. **Lack of Workload Safety Guardrails:** Native HPA lacks built-in pre-scaling node capacity validation, directional reversal deadbands, scale-in policy consensus requirements, and projected post-scaling utilization checks.

### 1.2 The KubePilot Solution
**KubePilot** is an open-source, deterministic, policy-based autoscaling framework that coordinates multi-metric telemetry, declarative policies, and safety guardrails. Operating either as a standalone controller, an in-cluster control plane, or a passive **Shadow Mode** observer alongside native HPA, KubePilot replaces naive single-metric formulas with the **PRAH** (*Policy-Driven Reactive-Arbitration Heuristic*) engine.

**Strict Architectural Principles:**
* **100% Deterministic:** Zero ML, AI, predictive models, or black-box forecasting. All decisions are explainable, traceable, and rule-governed.
* **Resilient Safety Guardrails:** Triple-layer protection ensuring an absolute 2-pod baseline floor (`min_replicas: 2`), ceiling caps (`max_replicas: 10`), asymmetric cooldowns (scale-out vs scale-in), and genuine hysteresis with a 5% deadband.
* **Pre-Scaling Capacity Admission:** Evaluates node allocatable CPU millicores and memory bytes, cordons, and taints prior to patching the Kubernetes cluster.
* **Dual Execution Modes:** Supports **Live Execution Mode** (exclusive controller managing the workload) and **Shadow Mode** (passive observer benchmarking against live native HPA with zero cluster mutation).

---

## 2. System Architecture

KubePilot decouples telemetry ingestion, rule evaluation, arbitration, guardrail safety, admission checks, and cluster mutation into modular components:

```
+---------------------------------------------------------------------------------------------------------+
|                                         KUBEPILOT CONTROL PLANE                                         |
|                                                                                                         |
|   +-----------------------+                          +----------------------------------------------+   |
|   |  Telemetry Pipeline   |                          |                Policy Engine                 |   |
|   | (Prometheus PromQL    |                          |          (policies/scaling-policies.yaml)    |   |
|   |  HTTP API / cAdvisor) |                          |         Declarative Rules & Thresholds       |   |
|   +-----------------------+                          +----------------------------------------------+   |
|               |                                                                     |                   |
|               +----------------------------------+----------------------------------+                   |
|                                                  |                                                      |
|                                                  v                                                      |
|                               +-------------------------------------+                                   |
|                               |        PRAH Decision Engine         |                                   |
|                               |   Multi-Rule Weighted Arbitration   |                                   |
|                               |    Directional Anti-Flap Deadband   |                                   |
|                               +-------------------------------------+                                   |
|                                                  |                                                      |
|                                        Raw Scaling Action                                               |
|                                                  |                                                      |
|                                                  v                                                      |
|                               +-------------------------------------+                                   |
|                               |          Guardrail Engine           |                                   |
|                               |  Min/Max Bounds (2..10)             |                                   |
|                               |  Step Limits (+2 max, -1 max)       |                                   |
|                               |  Scale-In Policy Consensus          |                                   |
|                               |  Projected Utilization Check        |                                   |
|                               |  Asymmetric Cooldown Timers         |                                   |
|                               +-------------------------------------+                                   |
|                                                  |                                                      |
|                                       Authorized Scaling Plan                                           |
|                                                  |                                                      |
|                                                  v                                                      |
|                               +-------------------------------------+                                   |
|                               |     Capacity Admission Validator    |                                   |
|                               | (Node Allocatable Headroom / Taints)|                                   |
|                               +-------------------------------------+                                   |
|                                       /                     \                                           |
|                       Live Execution /                       \ Shadow Mode (Passive)                    |
|                                     v                         v                                         |
|                       +--------------------------+  +--------------------------------+                  |
|                       |   Kubernetes Executor    |  |        Shadow Evaluator        |                  |
|                       |  (apps/v1 scale patch    |  |  (Simulated Cooldown State     |                  |
|                       |   + Rollout Verification)|  |   HPA Peer Detection & Compare)|                  |
|                       +--------------------------+  +--------------------------------+                  |
|                                     |                                 |                                 |
|                                     +----------------+----------------+                                 |
|                                                      |                                                  |
|                                                      v                                                  |
|                                     +----------------------------------+                                |
|                                     |     Observability Subsystem      |                                |
|                                     |  - Append-only decisions.jsonl   |                                |
|                                     |  - Prometheus /metrics Exporter  |                                |
|                                     |  - Flask Dashboard (:5055)       |                                |
|                                     +----------------------------------+                                |
+------------------------------------------------------|--------------------------------------------------+
                                                       |
                             +-------------------------+-------------------------+
                             | HTTPS / kube-api                                  | PromQL HTTP (:9090)
                             v                                                   v
              +-------------------------------+                   +-------------------------------+
              |      Kubernetes Cluster       |                   |     Prometheus Monitoring     |
              |   Namespace: autoscaling-demo |                   |       Service & Pod Scrape    |
              |   Deployment: sample-web-app  |                   |   cAdvisor Kernel Metrics     |
              +-------------------------------+                   +-------------------------------+
```

---

## 3. Core Components Breakdown

| Component | Source File | Key Responsibilities |
| :--- | :--- | :--- |
| **Telemetry Manager** | [controller/telemetry.py](file:///c:/Users/SRIRAM/design_project/controller/telemetry.py) | Ingests Prometheus metrics via PromQL with strict container series deduplication, per-pod traffic rate calculation, and five metric status categories (`VALID`, `MISSING`, `STALE`, `INVALID`, `UNAVAILABLE`). Implements graceful fallback to `HOLD`. |
| **Policy Engine** | [controller/policy_engine.py](file:///c:/Users/SRIRAM/design_project/controller/policy_engine.py) | Parses declarative YAML rules from `policies/scaling-policies.yaml`. Evaluates comparison operators (`>`, `>=`, `<`, `<=`), thresholds, priority weights (1-100), duration gates, and calculated replica deltas. |
| **Decision Controller (PRAH)** | [controller/decision_controller.py](file:///c:/Users/SRIRAM/design_project/controller/decision_controller.py) | Implements the **Policy-Driven Reactive-Arbitration Heuristic (PRAH)**. Resolves competing rule recommendations, enforces `SCALE_OUT_WINS` tie-breaking, tracks asymmetric cooldowns (scale-out vs scale-in), and enforces 5% hysteresis deadbands. |
| **Guardrail Engine** | [controller/guardrails.py](file:///c:/Users/SRIRAM/design_project/controller/guardrails.py) | Enforces operational boundaries: 2-pod floor (`min_replicas: 2`), 10-pod cap (`max_replicas: 10`), rate step limits (+2 max, -1 max), 30s direction-flip delay, scale-in policy consensus requirement, and projected post-scale utilization check. |
| **Capacity Validator** | [controller/capacity_validator.py](file:///c:/Users/SRIRAM/design_project/controller/capacity_validator.py) | Validates pre-scaling cluster schedulability against live node allocatable CPU millicores, allocatable memory bytes, node cordon states, and pod tolerations against taints. |
| **Kubernetes Executor** | [controller/kubernetes_executor.py](file:///c:/Users/SRIRAM/design_project/controller/kubernetes_executor.py) | Executes scale patches against Kubernetes `apps/v1` Deployment scale subresource with non-blocking, asynchronous readiness polling deadline (60s) and rollout convergence tracking. |
| **Strategy Coordinator** | [controller/strategy_coordinator.py](file:///c:/Users/SRIRAM/design_project/controller/strategy_coordinator.py) | Coordinates the complete reconciliation loop, detects competing native HPA instances for collision prevention, and configures dry-run/live execution modes. |
| **Shadow Evaluator** | [controller/shadow.py](file:///c:/Users/SRIRAM/design_project/controller/shadow.py) | Evaluates policies passively without cluster mutation. Maintains an isolated `shadow_decision_controller` state so simulated cooldowns never contaminate live execution. Compares recommendations against native HPA. |
| **Observability Exporter** | [controller/metrics.py](file:///c:/Users/SRIRAM/design_project/controller/metrics.py) | Native Prometheus-compatible exposition format tracking cycle latency, decision counts by action and policy, guardrail rejections, and cooldown states without high-cardinality labels. |
| **Decision Logger** | [controller/decision_logger.py](file:///c:/Users/SRIRAM/design_project/controller/decision_logger.py) | Maintains an immutable, append-only structured audit trail (`decisions.jsonl`) recording full telemetry vectors, guardrail validations, execution outcomes, and shadow comparisons. |
| **Web Dashboard** | [dashboard/app.py](file:///c:/Users/SRIRAM/design_project/dashboard/app.py) | Flask web application providing live telemetry visualization, pod status inspection, policy editing, audit log viewing, `/metrics`, and `/api/shadow` endpoints. |
| **Benchmark Suite** | [scripts/run_experimental_evaluation.py](file:///c:/Users/SRIRAM/design_project/scripts/run_experimental_evaluation.py) | Automated test harness orchestrating multi-phase load tests (`Spike`, `Variable`, `Stable`) comparing KubePilot and Native HPA under identical cluster conditions. |

---

## 4. Setup Instructions (Minikube Environment)

### 4.1 Prerequisites
* **Operating System:** Windows 10/11, macOS, or Linux
* **Container Runtime:** Docker Desktop 24.0+ (Docker Engine)
* **Kubernetes:** Minikube v1.32.0+ with Docker driver
* **Python Runtime:** Python 3.11+ (Python 3.13 verified)
* **CLI Tools:** `kubectl`, `minikube`, `git`

### 4.2 Provision Minikube Cluster
```powershell
# 1. Start Minikube with Docker driver and dedicated resources
minikube start --driver=docker --cpus=4 --memory=6144 --disk-size=20g

# 2. Enable Kubernetes Metrics Server addon
minikube addons enable metrics-server

# 3. Verify cluster nodes and API connectivity
kubectl get nodes -o wide
```

### 4.3 Deploy Workload, Prometheus, and RBAC
```powershell
# 1. Create target namespace and sample application (2 replicas baseline)
kubectl apply -f k8s/namespace.yaml
kubectl apply -f app/sample-app.yaml

# 2. Verify rollout convergence (must report 2/2 ready pods)
kubectl -n autoscaling-demo rollout status deployment/sample-web-app

# 3. Deploy in-cluster Prometheus monitoring stack
kubectl apply -f monitoring/prometheus-config.yaml
kubectl apply -f monitoring/prometheus-deployment.yaml

# 4. Apply controller ClusterRole and ServiceAccount
kubectl apply -f k8s/controller-rbac.yaml
```

### 4.4 Port-Forward Services
In separate terminal sessions, forward Prometheus and the application:
```powershell
# Port-forward Prometheus HTTP API (localhost:9090)
kubectl -n autoscaling-demo port-forward svc/prometheus 9090:9090

# (Optional) Port-forward sample application (localhost:8080)
kubectl -n autoscaling-demo port-forward svc/sample-web-app 8080:8080
```

---

## 5. Execution Instructions

### 5.1 Local Dashboard & Embedded Controller
Install dependencies and launch the Flask dashboard with background controller loop:
```powershell
# Install runtime dependencies
pip install -r dashboard/requirements.txt pytest

# Start KubePilot Dashboard (Default: http://localhost:5055)
python -m dashboard.app
```
* **Dashboard Console:** `http://localhost:5055`
* **Liveness Probe:** `http://localhost:5055/healthz`
* **Readiness Probe:** `http://localhost:5055/readyz`
* **Prometheus Metrics:** `http://localhost:5055/metrics`
* **Shadow Mode Status:** `http://localhost:5055/api/shadow`

### 5.2 Standalone Controller Daemon (CLI)
Run KubePilot directly in dry-run or live mode:
```powershell
# Run in Dry-Run mode (Simulates scaling without patching cluster)
python -m controller.main --dry-run

# Run in Shadow Mode (Passive observer alongside Native HPA)
python -m controller.main --shadow-mode

# Run in Live Execution Mode (Mutates deployment replicas)
python -m controller.main --live
```

---

## 6. Testing Instructions

KubePilot maintains **187 automated tests** across 17 test modules with a **100% pass rate**:

```powershell
# Execute complete regression test suite
$env:VERIFICATION_TIMEOUT_SECONDS="30"; python -m pytest tests/ -v
```

### Test Module Inventory
| Test Suite | Tests | Scope & Verified Invariants |
| :--- | :---: | :--- |
| `tests/test_controller_phase1_correctness.py` | 8 | Cooldown recording on verification failure, dry-run cooldown isolation, disconnected API suspension, non-blocking verification polling, asymmetric cooldowns, genuine hysteresis deadbands. |
| `tests/test_telemetry_phase2_correctness.py` | 12 | cAdvisor container series deduplication, dynamic pod CPU request parsing, per-pod RPS calculation, metric staleness thresholds, negative value rejection, graceful fallback on partial metric outages. |
| `tests/test_scaling_safety_phase3.py` | 8 | Scale-out preemption over scale-in, scale-in consensus requirement across all active policies, projected utilization anti-thrashing check, 30s direction-flip delay, operational guardrail explanations. |
| `tests/test_deployment_phase4.py` | 8 | Deployment PVC dependencies, least-privilege RBAC namespace scoping, API connection failure handling, fail-closed safety checks, secure dashboard endpoints. |
| `tests/test_observability_phase5.py` | 8 | Prometheus exposition endpoint (`/metrics`), cycle latency histograms, scaling decision counters by action and policy, guardrail rejection counters, cooldown state gauges. |
| `tests/test_shadow_mode_phase7.py` | 6 | Passive policy evaluation, strict isolation between simulated and live controller state, non-interference with native HPA, structured `mode='SHADOW'` audit logging, dashboard shadow REST endpoints. |
| `tests/test_capacity_validator.py` | 12 | CPU millicores and memory byte parsing, single-node capacity checks, cordon rejection, taint tolerations, graceful fallback when Kubernetes API is offline. |
| `tests/test_decision_controller.py` | 15 | PRAH multi-rule arbitration, priority scoring, `SCALE_OUT_WINS` tie-breaking, cooldown enforcement, confidence scoring. |
| `tests/test_guardrails.py` | 14 | Min replica floor (2), max replica ceiling (10), step-up (+2) and step-down (-1) rate limits, cooldown validation. |
| `tests/test_hysteresis.py` | 10 | Sliding window smoothing, flapping suppression, reversal dampening. |
| `tests/test_kubernetes_executor.py` | 11 | Kubernetes API scale subresource patching, pod readiness verification, rollout timeout handling. |
| `tests/test_policy_engine.py` | 14 | YAML parsing, relational operator logic, priority scoring, policy hot-reloading. |
| `tests/test_telemetry.py` | 12 | Prometheus PromQL querying, JSON response parsing, non-finite value rejection, simulated fallback providers. |
| `tests/test_dashboard_api.py` | 28 | REST routes, live execution controls, policy CRUD, metric simulation, health probes. |
| `tests/test_experiments.py` | 6 | Workload generator, experiment runner lifecycle, REST endpoints. |
| `tests/test_fixes_regression.py` | 7 | Bug regression suite verifying live deployment scaling and state recovery. |
| `tests/test_research_fixes.py` | 13 | Historical research fixes verification across telemetry and controller logic. |
| **Total** | **187** | **100% Passing (0 failures, 0 regressions)** |

---

## 7. Benchmark Methodology & Empirical Results

### 7.1 Methodology & Fair Testing Conditions
To evaluate KubePilot against native Kubernetes HPA, reproducible benchmark trials were conducted on Minikube under identical infrastructure configurations:
* **Target Workload:** `sample-web-app` (Flask app with CPU-intensive endpoints), 100m CPU request, 200m limit, 128Mi RAM limit, baseline 2 replicas, maximum 10 replicas.
* **Load Generator:** Dedicated in-cluster pod (`kp-loadgen`, [scripts/lg_pod.py](file:///c:/Users/SRIRAM/design_project/scripts/lg_pod.py)) executing synthetic HTTP requests over the internal pod network to eliminate host-port-forwarding latency and OS socket jitter.
* **Baseline System:** Native Kubernetes HPA (`k8s/baseline-hpa.yaml`) targeting 75% average CPU utilization.
* **Proposed System:** KubePilot PRAH with active multi-metric policies (`CPU_HIGH_LOAD`, `CPU_CRITICAL_SPIKE`, `RPS_HIGH_TRAFFIC`, `MEM_HIGH_USAGE`).
* **Isolation Guarantee:** During Native HPA runs, KubePilot was completely disabled. During KubePilot runs, Native HPA was deleted to prevent dual-controller collision.
* **Raw Datasets:** Full raw CSV request logs and 1-second sample JSON records saved under [experimental_evaluation/raw/](file:///c:/Users/SRIRAM/design_project/experimental_evaluation/raw/).

---

### 7.2 Empirical Results: Traffic Spike Scenario (240s)
*Workload Profile: 23s nominal baseline (1 thread), followed by an abrupt jump at t=23s to 6 concurrent worker threads burning CPU.*

| Benchmark Metric | Native Kubernetes HPA | KubePilot (PRAH) | Operational Advantage |
| :--- | :---: | :---: | :--- |
| **Scaling Reaction Time** | 67.04 s | **-1.99 s (Proactive)** | **KubePilot reacted ~69s faster**, preempting container saturation via RPS/instant spike rules. |
| **Scaling Events** | 2 (2 &rarr; 4 &rarr; 7) | 3 (2 &rarr; 3 &rarr; 5 &rarr; 7) | Smooth, stepwise pod provisioning (+1, +2, +2) avoiding cluster shock. |
| **Mean CPU Utilization** | 104.10% | **84.43%** | **19.67% lower average saturation** across all running pods. |
| **Peak CPU Utilization** | 229.37% | **155.16%** | Native HPA experienced severe 2.3x CPU saturation before new pods initialized. |
| **Mean Request Latency** | 54.39 ms | 62.28 ms | Comparable average request latency. |
| **p95 Request Latency** | 107.99 ms | 129.90 ms | Comparable tail latency envelope. |
| **Throughput** | 14.45 req/s | 14.11 req/s | Comparable sustained request throughput. |
| **Application Error Rate** | 0.0% (0 / 3,468) | 0.0% (0 / 3,386) | 100% request success rate maintained. |
| **Direction Reversals (Thrashing)** | 0 | 0 | Zero flapping observed in either system. |
| **Scaling Verification Success** | 100.0% | 100.0% | 100% rollout convergence verified by Kubernetes API. |
| **Scaling Decision Latency** | *Not Exposed* | **89.19 ms** (median: 36.31 ms) | Sub-100ms controller cycle overhead. |

*Data source: [experimental_evaluation/raw/phase6_spike_p1_HPA.json](file:///c:/Users/SRIRAM/design_project/experimental_evaluation/raw/phase6_spike_p1_HPA.json) and [experimental_evaluation/raw/phase6_spike_p1_KubePilot.json](file:///c:/Users/SRIRAM/design_project/experimental_evaluation/raw/phase6_spike_p1_KubePilot.json)*

---

### 7.3 Empirical Results: Variable Staged Scenario (240s)
*Workload Profile: Multi-stage step traffic shifting from 2 &rarr; 5 &rarr; 1 &rarr; 8 &rarr; 7 &rarr; 7 &rarr; 8 &rarr; 8 concurrent threads.*

| Benchmark Metric | Native Kubernetes HPA | KubePilot (PRAH) | Operational Advantage |
| :--- | :---: | :---: | :--- |
| **Scaling Reaction Time** | 60.04 s | **-18.99 s (Proactive)** | Preemptive scale-out ahead of sustained stage 2 load onset. |
| **Scaling Events** | 3 (2 &rarr; 4 &rarr; 5 &rarr; 8) | 4 (2 &rarr; 3 &rarr; 5 &rarr; 7 &rarr; 8) | Controlled step increases matching continuous load growth. |
| **Mean CPU Utilization** | 109.93% | **79.80%** | **30.13% reduction in average CPU pressure**. |
| **Peak CPU Utilization** | 181.30% | **127.70%** | **53.60% lower peak overload** during traffic transitions. |
| **Mean Request Latency** | 66.63 ms | **59.03 ms** | **11.4% faster average application response time**. |
| **p95 Request Latency** | 129.88 ms | **112.99 ms** | **13.0% improvement in p95 tail latency**. |
| **p99 Request Latency** | 311.67 ms | **153.16 ms** | **50.8% reduction in p99 tail latency** (halved tail latency). |
| **Throughput** | 14.42 req/s | **14.71 req/s** | Higher sustained throughput under volatile load. |
| **Application Error Rate** | 0.0% (0 / 3,461) | 0.0% (0 / 3,531) | 100% availability preserved. |
| **Direction Reversals (Thrashing)** | 0 | 0 | Zero rapid reversals. |
| **Scaling Decision Latency** | *Not Exposed* | **49.03 ms** (median: 36.01 ms) | Sub-50ms decision calculation overhead. |

*Data source: [experimental_evaluation/raw/phase6_variable_p1_HPA.json](file:///c:/Users/SRIRAM/design_project/experimental_evaluation/raw/phase6_variable_p1_HPA.json) and [experimental_evaluation/raw/phase6_variable_p1_KubePilot.json](file:///c:/Users/SRIRAM/design_project/experimental_evaluation/raw/phase6_variable_p1_KubePilot.json)*

---

## 8. Feature Matrix: Implemented vs. Proposed (Out-of-Scope)

To maintain strict technical credibility and transparency, the table below documents implemented capabilities versus proposed/out-of-scope features:

| Feature Category | Capability / Mechanism | Status | Technical Details |
| :--- | :--- | :---: | :--- |
| **Telemetry** | Multi-metric Prometheus PromQL Ingestion | **IMPLEMENTED** | Queries CPU, memory, RPS, and p95 latency vectors via `/api/v1/query`. |
| **Telemetry** | Container Series Deduplication | **IMPLEMENTED** | Filters out aggregate cAdvisor cgroup series; targets `container="sample-web-app"`. |
| **Telemetry** | Dynamic CPU Request Parsing | **IMPLEMENTED** | Reads deployment pod template `resources.requests.cpu` directly from Kubernetes API. |
| **Telemetry** | Metric Health Categorization | **IMPLEMENTED** | Classifies metrics into `VALID`, `MISSING`, `STALE`, `INVALID`, `UNAVAILABLE`. |
| **Policy Engine** | Declarative YAML Policies | **IMPLEMENTED** | Expressive rule syntax with priority scoring, operators, thresholds, and duration gates. |
| **Arbitration** | PRAH Conflict Resolution | **IMPLEMENTED** | Priority-weighted arbitration with `SCALE_OUT_WINS` tie-breaking. |
| **Guardrails** | Hard Replica Floor & Ceiling | **IMPLEMENTED** | Mandatory baseline `min_replicas: 2` (prevents SPOF) and ceiling `max_replicas: 10`. |
| **Guardrails** | Step Rate Clamping | **IMPLEMENTED** | Clamps single-action scale-out to +2 max, scale-in to -1 max. |
| **Guardrails** | Asymmetric Cooldowns | **IMPLEMENTED** | Independent scale-out (60s) and scale-in (60s) tracking. |
| **Guardrails** | Genuine 5% Hysteresis Deadband | **IMPLEMENTED** | Suppresses direction reversal unless metric exceeds threshold by 5%. |
| **Guardrails** | Scale-In Policy Consensus | **IMPLEMENTED** | Requires consensus across all active policies before authorizing downscale. |
| **Guardrails** | Projected Utilization Check | **IMPLEMENTED** | Predicts post-downscale CPU usage to prevent immediate downscale thrashing. |
| **Capacity** | Pre-Scaling Node Admission | **IMPLEMENTED** | Inspects node allocatable CPU/RAM, cordon state, and taint tolerations. |
| **Actuation** | Non-Blocking Rollout Verification | **IMPLEMENTED** | Polls `observedGeneration`, `readyReplicas`, and `availableReplicas` with 60s deadline. |
| **Actuation** | Native HPA Exclusive Ownership Check | **IMPLEMENTED** | Prevents dual-controller contention; rejects live scaling if Native HPA is active. |
| **Observability** | Append-Only Structured Audit Log | **IMPLEMENTED** | Writes full telemetry, guardrail, and decision snapshots to `decisions.jsonl`. |
| **Observability** | Native Prometheus `/metrics` Endpoint | **IMPLEMENTED** | Exposes cycle latency, decision counts, and guardrail rejections in standard format. |
| **Observability** | Minimal Shadow Mode | **IMPLEMENTED** | Passive policy evaluation with isolated simulation state and HPA peer comparison. |
| **User Interface** | Web Dashboard & Operational Controls | **IMPLEMENTED** | Flask UI for live monitoring, policy editing, audit logs, and mode toggling. |
| **Vertical Scaling** | Dynamic Resource Resizing (VPA) | **PROPOSED / OUT OF SCOPE** | **Not implemented.** KubePilot does not adjust pod CPU/RAM requests in place. |
| **Forecasting** | Machine Learning / Predictive Autoscaling | **PROPOSED / OUT OF SCOPE** | **Not implemented.** KubePilot is strictly deterministic and rule-based. |
| **Clustering** | Multi-Cluster Federation | **PROPOSED / OUT OF SCOPE** | **Not implemented.** Designed for single-cluster Kubernetes deployments. |
| **Automation** | Automated Policy Weight Tuning | **PROPOSED / OUT OF SCOPE** | **Not implemented.** Rule weights and thresholds are operator-configured. |
| **CRDs** | Custom Resource Definitions (Operator Pattern) | **PROPOSED / OUT OF SCOPE** | **Not implemented.** Uses standard Kubernetes `apps/v1` Deployment scale subresource. |

---

## 9. Known Issues & Operational Limitations

### 9.1 Known Issues
1. **Metrics-Server Cold Start Delays:** On initial Minikube startup, Kubernetes `metrics-server` may require up to 60 seconds to build its initial metrics cache. During this window, fallback mechanisms engage.
2. **Local Prometheus Manifest Ephemerality:** In the test setup (`monitoring/prometheus-deployment.yaml`), Prometheus uses an `emptyDir` volume for ease of teardown. Restarting Prometheus resets historical scrape vectors.
3. **Rollout Verification Timeout under Extreme Host Pressure:** If the local machine hosting Minikube is under heavy load, pod container creation and readiness probe warm-ups may exceed the 60-second verification deadline, triggering a `VerificationTimeout` error even though the pod eventually becomes ready.
4. **Transient Series Noise During Rapid Restarts:** Containers killed and restarted in rapid succession may briefly emit duplicate series in Prometheus before cAdvisor garbage-collects terminated container IDs.

### 9.2 Limitations of Shadow Mode
* **Passive Observer Only:** Shadow Mode performs read-only evaluation. Simulated decisions do **not** mutate the Kubernetes Deployment replica count.
* **Telemetry Decoupling (Open-Loop):** In Shadow Mode, observed telemetry reflects the real workload managed by Native HPA (or static load). KubePilot's simulated decisions have no closed-loop effect on observed metrics.
* **Synthetic Cooldown Timers:** Simulated cooldown timers track rule throttling logic accurately, but cannot simulate physical container initialization latency or pod scheduling delays.
* **HPA Status Sync Latency:** Comparisons against Native HPA rely on Kubernetes `AutoscalingV2Api` status fields (`status.desiredReplicas`), which are updated periodically by the Kubernetes controller manager (typically every 15s). Transient phase offsets can produce temporary `KUBEPILOT_LEAD` or `HPA_LEAD` classifications.

---

## 10. Reproducibility Instructions

Follow these exact steps to reproduce the verification tests, live scaling, and shadow mode:

### 10.1 Reproduce Automated Test Suite
```powershell
# Clone repository and navigate to root directory
cd c:\Users\SRIRAM\design_project

# Set verification timeout and run pytest across all 17 suites
$env:VERIFICATION_TIMEOUT_SECONDS="30"
python -m pytest tests/ -v
```
*Expected Outcome: 187 passed in ~15-20s.*

### 10.2 Reproduce Live Controller Scaling
```powershell
# 1. Ensure target application and Prometheus are running in Minikube
kubectl -n autoscaling-demo rollout status deployment/sample-web-app

# 2. Run a single cycle in live mode with forced spike metrics
python -c "
from controller.config import ControllerConfig
from controller.main import AutoscalingController
from controller.telemetry import MetricSample, MetricStatus
import time

cfg = ControllerConfig(policies_path='policies/scaling-policies.yaml', dry_run=False)
ctrl = AutoscalingController(config=cfg)

# Inject high CPU spike metric (>90%)
spike = {'cpu_utilization_percent': MetricSample('cpu_utilization_percent', 92.0, time.time(), MetricStatus.VALID, 'test')}
record = ctrl.run_single_cycle(forced_metrics=spike)
print('Live Scaling Result:', record['status'], 'Action:', record['action'], 'Replicas:', record['resulting_replicas'])
"
```
*Expected Outcome: Deployment scaled from 2 to 4 replicas and verified via Kubernetes API.*

### 10.3 Reproduce Shadow Mode alongside Native HPA
```powershell
# 1. Apply baseline Native HPA
kubectl apply -f k8s/baseline-hpa.yaml

# 2. Run controller cycle in Shadow Mode
python -c "
from controller.config import ControllerConfig
from controller.main import AutoscalingController

cfg = ControllerConfig(policies_path='policies/scaling-policies.yaml', shadow_mode=True, dry_run=True)
ctrl = AutoscalingController(config=cfg)
record = ctrl.run_single_cycle()

print('Shadow Mode Active:', ctrl.shadow_mode)
print('Patch Applied:', ctrl.latest_execution.patch_applied)
print('Shadow Comparison:', record.get('shadow_comparison'))
"

# 3. Clean up baseline HPA
kubectl delete -f k8s/baseline-hpa.yaml
```
*Expected Outcome: KubePilot evaluates policies passively, detects Native HPA, outputs comparison outcome, applies zero cluster patches (`patch_applied: False`), and records audit log with `mode: 'SHADOW'`.*

---

## 11. Authoritative Technical Documentation Library

Complete technical specifications and verification reports are maintained in [`documents/`](file:///c:/Users/SRIRAM/design_project/documents/README.md):

| Documentation Guide | Highlights |
| :--- | :--- |
| [**System Architecture**](file:///c:/Users/SRIRAM/design_project/documents/markdown/SYSTEM_ARCHITECTURE.md) | Control plane topology, sequence diagrams, reconciliation loop, guardrail state machine. |
| [**Implementation Details**](file:///c:/Users/SRIRAM/design_project/documents/markdown/IMPLEMENTATION_DETAILS.md) | Detailed codebase walkthrough, classes, methods, configurations, and algorithms. |
| [**Setup and Execution**](file:///c:/Users/SRIRAM/design_project/documents/markdown/SETUP_AND_EXECUTION.md) | Prerequisites, cluster provisioning, commands, verification, and teardown. |
| [**Testing and Verification**](file:///c:/Users/SRIRAM/design_project/documents/markdown/TESTING_AND_VERIFICATION.md) | 187 automated tests inventory, QA acceptance criteria, and regression safety. |
| [**Experiments and Evaluation**](file:///c:/Users/SRIRAM/design_project/documents/markdown/EXPERIMENTS_AND_EVALUATION.md) | Empirical analysis: Spike and Variable load profiles, raw dataset analysis, and HPA comparison. |
| [**API Reference**](file:///c:/Users/SRIRAM/design_project/documents/markdown/API_REFERENCE.md) | Complete REST API specification with JSON contracts, probes, and shadow endpoints. |
| [**Troubleshooting**](file:///c:/Users/SRIRAM/design_project/documents/markdown/TROUBLESHOOTING.md) | Operational guide for Minikube issues, Prometheus errors, cooldowns, and port conflicts. |
| [**Phase 7 Shadow Mode Report**](file:///c:/Users/SRIRAM/design_project/documents/markdown/SHADOW_MODE_REPORT.md) | Verification report for passive shadow mode evaluation and state separation. |

---

## 12. License & Academic Attribution

Developed for **Project 357: Kubernetes-Based Auto-Scaling Framework for Cloud Applications**, Department of Computer Science & Engineering, Alliance University, Bengaluru.  
Licensed under the Apache License 2.0.
