# KUBEPILOT — COMPLETE PROJECT PURPOSE, PRODUCT, ARCHITECTURE, OPERATION & DEMONSTRATION GUIDE

**Project Title:** Kubernetes-Based Auto-Scaling Framework for Cloud Applications  
**Project Name:** KubePilot  
**Institutional Affiliation:** Project ID 357 | Alliance University, Bengaluru  
**Authoritative Source Code Repository:** `https://github.com/Sri-Ram-git/Kubernetes_based_autoscalling`  
**Primary Language & Stack:** Python 3.12+, Flask, Kubernetes Python Client (`AppsV1Api`, `CoreV1Api`, `AutoscalingV2Api`), Prometheus / PromQL, Docker, HTML5 / Vanilla ES6 JavaScript, CSS3 Design System  
**Document Classification:** Master Technical Reference, Operator Manual, Architectural Blueprint & Single Source of Truth  
**Current Date:** November 2026  

---

## EXECUTIVE SUMMARY & PURPOSE OF THIS GUIDE

This document serves as the exhaustive, authoritative, single source of truth for **KubePilot**. It covers every dimension of the project: foundational philosophy, practical real-world use cases, feature inventory, reconstructed system architecture, low-level execution mechanics, mathematical rule arbitration (PRAH), application workflows, UI element catalogs, operator manuals, troubleshooting guides, demonstration scripts, research significance, and brutal evaluations of technical limitations.

Every architectural claim, numerical constant, threshold, algorithm, and operational constraint documented herein has been audited and verified directly against the actual project codebase, Kubernetes manifests, Prometheus configurations, and experimental evidence.

---

# PART 1 — WHAT IS KUBEPILOT ACTUALLY?

### 1.1 What Exactly is KubePilot?
**KubePilot** is an open-source, deterministic, policy-based autoscaling and explainability framework designed specifically for cloud-native workloads running on Kubernetes. Rather than treating autoscaling as an opaque, reactive black-box mechanism, KubePilot implements a transparent, multi-metric decision-control pipeline that:
1. Continuously monitors multi-dimensional workload telemetry (CPU utilization, memory working set, and application HTTP throughput) from Prometheus.
2. Evaluates user-defined, declarative scaling rules with explicit duration gating.
3. Arbitrates competing and conflicting scaling proposals through a deterministic algorithm known as **PRAH** (Priority-based Rule Arbitration with Hysteresis).
4. Validates proposed actions against strict operational guardrails (minimum/maximum replica floors/ceilings, directional rate step clamping, and anti-thrashing load projections).
5. Validates cluster node schedulability and unreserved allocatable resources via an integrated **Capacity Validator** before issuing scale-out mutations.
6. Executes scale subresource patches directly against the Kubernetes API (`patch_namespaced_deployment_scale`) and verifies container rollout convergence before confirming success.
7. Emits structured, immutable, RFC-compliant decision traces detailing exactly why an action was executed or why competing policies were rejected.
8. Provides an isolated, authentic telemetry **Replay Engine** and **What-If Policy Comparison Engine** that allows DevOps engineers to simulate alternative scaling policies against historical cluster telemetry without touching or disrupting the live cluster.

> [!IMPORTANT]
> **Strict Non-ML Policy:** KubePilot contains **zero Machine Learning, zero Artificial Intelligence, zero predictive regression models, and zero statistical forecasting algorithms**. It is purely deterministic, transparent, explainable, and mathematically reproducible. A given set of telemetry inputs and policy rules will produce the exact same scaling decision every single time.

---

### 1.2 What Real-World Problem is KubePilot Trying to Solve?
Modern cloud infrastructure operators face a fundamental dilemma when deploying autoscaling in production:
- **The "Black Box" Problem:** Default autoscalers make reactive scaling decisions based on opaque internal loops. When an application scales out unexpectedly—incurring massive cloud provider costs—or fails to scale out during a critical traffic surge, DevOps teams are left sifting through fragmented pod logs with no clear explanation of why the scaling controller acted or withheld action.
- **Single-Metric Limitations:** Native autoscaling primarily thrives on single-metric thresholds (typically CPU utilization). Real-world web microservices, however, suffer bottlenecks across multiple dimensions simultaneously: sudden spikes in HTTP request rates (RPS) often exhaust web server thread pools before CPU usage crosses traditional thresholds; memory pressure can cause Out-Of-Memory (OOM) pod evictions before CPU registers a breach.
- **Scaling Oscillation ("Flapping" and "Thrashing"):** In dynamic environments, fluctuating workloads cause rapid alternating cycles of scaling out and scaling in. This thrashing wastes container startup overhead, degrades database connection pools, causes cache invalidation, and destabilizes distributed applications.
- **Lack of Pre-Scaling Cluster Capacity Awareness:** Standard pod autoscalers request replica increases from Kubernetes without checking if cluster nodes actually have sufficient unreserved allocatable resources to schedule them. This leads to pods getting stuck indefinitely in `Pending` state, triggering cascading scheduler bottlenecks.
- **Inability to Test Scaling Policies Offline:** In standard Kubernetes, testing a new autoscaling policy requires deploying it directly to a staging or production cluster and generating synthetic load. Operators cannot test "what-if" counterfactual scenarios (e.g., *"What would have happened during yesterday's 10:00 AM traffic surge if our scale-out cooldown had been 30 seconds instead of 60 seconds?"*) without risking application downtime.

---

### 1.3 Why is Kubernetes Native Autoscaling Alone Insufficient for These Use Cases?
The Kubernetes **Horizontal Pod Autoscaler (HPA)** is a robust, battle-tested component of the Kubernetes control plane. It is natively integrated, lightweight, and extraordinarily reliable for standard resource-driven autoscaling. However, native HPA was deliberately designed with a minimal, generic feature set to maintain core Kubernetes simplicity. 

Consequently, native HPA exhibits specific architectural limitations in complex enterprise and research environments:
1. **Rudimentary Multi-Metric Arbitration:** When native HPA v2 evaluates multiple metrics (e.g., CPU, Memory, and custom metrics), its algorithm calculates the desired replica count for each metric independently and simply chooses the **maximum** desired replica count. It does not provide rule prioritization, domain-specific rule hierarchies, business-logic arbitration, or conditional execution (e.g., *"Scale on RPS only if CPU is also above 40%"* or *"Prioritize memory-spike protection above HTTP request rates"*).
2. **Zero Auditability and Decision Traces:** Native HPA updates the `status` block of the HPA resource and writes generic Kubernetes Events (e.g., `SuccessfulRescale`). It does not persist structured, queryable decision records. There is no trace showing which alternative rules were evaluated, what observed values were measured at the millisecond of decision, or why a scale-in operation was withheld.
3. **Coarse Stabilization Windows:** While native HPA v2 introduced configurable `behavior` stabilization windows (scale-up and scale-down rules), it lacks directional hysteresis deadbands that calculate the percentage gap beyond a metric threshold needed to escape thrashing.
4. **Disconnected from Cluster Node Capacity:** HPA scales `Deployment.spec.replicas` blindly. It has zero visibility into cluster node capacity, allocatable CPU/memory, existing committed pod requests, node taints, or cordon states.
5. **No Counterfactual or Replay Capabilities:** Native HPA has no concept of historical telemetry replay, session recording ingestion, or offline candidate policy simulation.

---

### 1.4 Does KubePilot Replace Kubernetes HPA, or Coordinate and Complement It?
**KubePilot does NOT replace Kubernetes HPA; it can operate either as an autonomous replacement for specific workloads OR as a complementary, coordinating intelligence layer.**

Specifically, KubePilot supports three distinct operational relationships with native HPA:
1. **Autonomous Direct Ownership (Active Mode):** KubePilot assumes sole, exclusive ownership of a Deployment's replica subresource (`/scale`). To ensure absolute cluster safety and prevent catastrophic dual-writer split-brain conditions, KubePilot's `StrategyCoordinator` actively inspects the target namespace. If an active native HPA object is detected targeting the same Deployment, KubePilot **immediately halts active execution and rejects scaling requests**, preventing competing controllers from fighting over replica counts.
2. **Passive Parallel Observation (Shadow Mode):** In Shadow Mode, native HPA retains 100% authoritative scaling control over the live cluster. KubePilot passively scrapes the same Prometheus telemetry, evaluates its declarative PRAH rules in memory, and records what decision it *would* have made. It continuously compares its proposed actions against the native HPA's observed actions and logs divergence metrics (`AGREEMENT`, `DIVERGE_ACTION`, `DIVERGE_MAGNITUDE`, `DIVERGE_DIRECTION`) without mutating the cluster.
3. **Offline Evaluation & Policy Validation (Replay Mode):** In Replay Mode, KubePilot operates entirely detached from live cluster scaling. It ingests authentic historical telemetry datasets recorded during prior production runs and evaluates alternative policies inside an isolated virtual state machine.

---

### 1.5 System Comparison: KubePilot vs. HPA, VPA, KEDA, and Cluster Autoscaler

| Dimension | Native HPA | Vertical Pod Autoscaler (VPA) | KEDA (Kubernetes Event-driven Autoscaling) | Cluster Autoscaler (CA) | **KubePilot (Project 357)** |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **Primary Scaling Axis** | Horizontal (Pod replica count) | Vertical (Pod CPU/Memory resource requests/limits) | Horizontal (Pod replica count, scales $0 \leftrightarrow N$) | Node level (Adds/removes physical or virtual VM nodes) | **Horizontal (Deployment replica count)** |
| **Decision Mechanism** | Proportional ratio: $Target = \lceil Current \times \frac{Observed}{Target} \rceil$ | Statistical recommendation / container in-place or eviction restart | Metric adapter that feeds metrics into standard native HPA | Cloud provider node group autoscaling based on unschedulable pod queue | **Deterministic PRAH (Priority-based Rule Arbitration with Hysteresis)** |
| **Multi-Metric Conflict Resolution** | Naive Max: Highest replica calculation always wins | Separate CPU and Memory recommendations | Delegates to underlying HPA (Max calculation) | N/A (Evaluates pending pod requirements) | **Explicit Rule Priorities, Availability-First Tie-Breaking, and Scale-In Consensus** |
| **Explainability & Audit Traces** | Ephemeral Kubernetes Events (cleared after 1 hour) | Recommendation object in status | Ephemeral metrics and standard HPA events | Pod scheduling failure events / Cloud provider logs | **Structured JSONL/SQLite Decision Traces with evaluated rules, rejection codes, and CSV/JSON export** |
| **Anti-Thrashing Controls** | Time-based stabilization window (`behavior.scaleDown.stabilizationWindowSeconds`) | Recommendation percentiles and update modes | Relies entirely on underlying HPA behavior | Cooldown timers for node scale-down | **5% Hysteresis deadband, Direction-flip temporal delay (30s), Asymmetric cooldowns, and Anti-Thrashing Load Projection** |
| **Capacity Awareness** | None (Blind to node resources) | None (Requests resources from nodes) | None (Blind to node resources) | Directly manages node provisioning | **Pre-scaling node capacity validator checking unreserved allocatable resources before scale-out** |
| **Historical Telemetry Replay** | No | No | No | No | **Yes (Deterministic VCR-style playback of authentic recordings with zero cluster mutations)** |
| **What-If Policy Simulation** | No | Recommender-only mode (`UpdateMode: "Off"`) | No | Simulation via cluster autoscaler dry-run flag | **Yes (Side-by-side comparative simulation of candidate YAML against authentic telemetry)** |
| **Operational Visibility** | CLI (`kubectl get hpa`, `kubectl describe hpa`) | CLI (`kubectl describe vpa`) | CLI / External metric dashboards | Cloud provider console / Cluster autoscaler logs | **Dedicated 8-page responsive Web Dashboard with live timeline ribbon and deep-dive trace modal** |

---

### 1.6 Unique Value Proposition and Technical Differentiators
What makes KubePilot technically innovative and practically valuable is not that it scales containers, but **how it governs, explains, and validates scaling operations**:
1. **Mathematical Determinism with Complete Transparency:** Every single scaling cycle yields an atomic, immutable decision trace containing the exact millisecond timestamp, the raw telemetry vector with data freshness ratings, all competing policy evaluations, the winning rule's priority, and explicit machine-readable rejection codes for every rejected rule (`CONDITION_NOT_MET`, `DURATION_NOT_MET`, `LOWER_PRIORITY_IN_PRAH`, `COOLDOWN_ACTIVE`, `HYSTERESIS_FLAP_DELAY`, `HYSTERESIS_DEADBAND`, `ANTI_THRASHING_VETO`, `SCALE_IN_CONSENSUS_VETO`).
2. **Availability-First Arbitration:** In high-concurrency environments where competing metrics trigger simultaneously (e.g., CPU is low at 20% suggesting scale-in, but an incoming HTTP spike has reached 180 RPS suggesting scale-out), KubePilot's arbitration engine deterministically favors availability, guaranteeing that scale-out overrides scale-in to prevent SLA violations.
3. **Consensus-Driven Scale-In & Load Projection:** Premature scale-in is the leading cause of autoscaler thrashing. KubePilot enforces two unique protections:
   - *Scale-In Consensus:* All enabled scale-in rules must agree before a scale-in action is approved. If CPU is low but memory is nominal, scale-in is withheld.
   - *Anti-Thrashing Load Projection:* Before approving a scale-in operation, KubePilot calculates the projected load on the reduced replica set ($Load_{projected} = Load_{current} \times \frac{R_{current}}{R_{target}}$). If scaling down from 3 replicas to 2 would cause CPU to immediately spike above the scale-out threshold, the scale-in is held.
4. **Authentic Replay & Counterfactual Evaluation:** KubePilot is the first lightweight Kubernetes autoscaler to integrate an authentic time-series replay engine that reads recorded production datasets and evaluates alternative policy configurations with zero live cluster mutations.

---

### 1.7 Realistic Technical Limitations
To maintain complete academic and operational honesty, KubePilot's realistic limitations must be acknowledged:
- **Single-Node Minikube Context:** Current live cluster verifications and benchmark trials were conducted on single-node Minikube clusters running in Docker. Multi-node cloud deployments (EKS, GKE, AKS) introduce cross-node network latency and distributed scheduling variances not captured in single-node testing.
- **Single-Controller Replica:** The controller currently runs as a single replica. It does not implement distributed leader election (e.g., Kubernetes `coordination.k8s.io/v1` Lease API) for multi-pod high-availability.
- **Gunicorn Multi-Worker Telemetry Anomaly:** In the target sample application, running multi-worker Gunicorn without `PROMETHEUS_MULTIPROC_DIR` causes Prometheus counter resets that artificially inflate HTTP request rates. Live scaling on RPS requires single-worker configurations or multiprocess metric aggregation.
- **In-Cluster Container Image Drift:** In local development environments, code modifications in the workspace must be explicitly rebuilt into the Minikube Docker daemon; otherwise, the in-cluster pods run older container images.
- **No Machine Learning or Traffic Forecasting:** KubePilot does not predict future traffic surges. It responds deterministically to observed telemetry breaches.

---

# PART 2 — REAL-WORLD USE CASES

The practical utility of KubePilot spans operations teams, DevOps engineers, site reliability engineers (SREs), and cloud platform administrators. Below are 17 practical use case scenarios analyzed across their problem, operation, components, benefits, limitations, and verification status.

---

### Use Case 1: Web Applications Experiencing Sudden HTTP Traffic Spikes
- **The Problem:** Web applications frequently experience instantaneous traffic surges (e.g., flash sales, breaking news announcements, marketing campaign launches). Traditional CPU-based autoscalers do not react until CPU usage rises, which often takes 30–90 seconds as worker threads queue up, causing elevated latency and HTTP 504 gateway timeouts.
- **How KubePilot is Used:** An operator configures an HTTP request rate scaling policy (`metric: http_requests_per_second`, `threshold: 150.0`, `duration_seconds: 0`, `action: SCALE_OUT`, `replica_delta: 2`).
- **Components Involved:** `PrometheusTelemetryProvider`, `PolicyEngine`, `DecisionController` (PRAH), `GuardrailEngine`, `KubernetesExecutor`.
- **How It Operates:** When incoming request rates breach 150 RPS per pod, the policy engine matches immediately (`duration_seconds: 0`). PRAH assigns this rule Priority 60. If no higher-priority rule conflicts, the controller immediately proposes $+2$ replicas. Guardrails verify that $+2$ is within `max_scale_step_up` (2) and that total replicas do not exceed `max_replicas` (10). The executor applies the patch directly to Kubernetes.
- **Why Features Matter:** Near-zero duration threshold and direct RPS metric ingestion bypass slow CPU thermal accumulation.
- **Realistic Benefits:** Mitigates gateway timeouts; scales out within one evaluation interval (10s) plus rollout time.
- **Remaining Limitations:** If Prometheus scrape intervals are set too coarsely (e.g., 30s or 60s), telemetry ingestion lag delays the reaction.
- **Status:** **IMPLEMENTED & LIVE-VERIFIED** (Verified in benchmark trial `phase6_spike_p1_KubePilot`).

---

### Use Case 2: Multi-Policy Microservices with Conflicting Resource Demands
- **The Problem:** A complex microservice may experience high memory consumption due to large in-memory caches while its CPU remains nearly idle, or high network throughput while memory usage is nominal. Native HPA evaluates these metrics independently and takes the maximum, but cannot prioritize memory safety over CPU efficiency or enforce complex business hierarchies.
- **How KubePilot is Used:** Operator configures tiered policies: Critical CPU Spike (Priority 100, Threshold 90%), High CPU (Priority 80, Threshold 75%), High Memory (Priority 70, Threshold 80%), and Low CPU Scale-In (Priority 40, Threshold 25%).
- **Components Involved:** `PolicyEngine`, `DecisionController` (PRAH arbitration matrix).
- **How It Operates:** When CPU is at 20% (triggering Low CPU Scale-In at Priority 40) but Memory is at 82% (triggering High Memory Scale-Out at Priority 70), PRAH arbitrates between the two proposals. Priority 70 strictly beats Priority 40. Furthermore, KubePilot's **Availability-First** rule dictates that any valid Scale-Out proposal overrides a Scale-In proposal.
- **Why Features Matter:** Prevents service crashes caused by scaling down a workload that is experiencing memory pressure simply because its CPU is low.
- **Realistic Benefits:** Deterministic resolution of multi-metric conflicts without code modifications.
- **Remaining Limitations:** Policies must be carefully weighted by human operators; incorrect priority assignments can lead to suboptimal decisions.
- **Status:** **IMPLEMENTED & UNIT/INTEGRATION TESTED** (Verified in `tests/test_decision_controller.py`).

---

### Use Case 3: Preventing Autoscaler Oscillation (Thrashing) in Bursty Workloads
- **The Problem:** Bursty workloads fluctuate rapidly around threshold boundaries (e.g., fluctuating between 74% and 76% CPU). A naive autoscaler scales out when CPU hits 76%, the added replica drops CPU to 60%, the autoscaler scales in, and the cycle repeats endlessly, wasting cluster CPU and destabilizing pods.
- **How KubePilot is Used:** Operator enables the default 5% hysteresis deadband (`hysteresis_band_percent: 5.0`), directional flip delay (`min_direction_flip_delay_seconds: 30.0`), and scale-out cooldown (`cooldown_seconds: 60.0`).
- **Components Involved:** `DecisionController` hysteresis module, `GuardrailEngine`.
- **How It Operates:** After scaling out, if traffic decreases and a scale-in policy triggers, KubePilot checks two conditions:
  1. Has 30 seconds elapsed since the last directional scaling action?
  2. Has the metric dropped strictly below the hysteresis deadband limit ($Threshold \times (1 - 0.05)$)?
  If either check fails, the action is converted to `HOLD` with rejection code `HYSTERESIS_DEADBAND` or `HYSTERESIS_FLAP_DELAY`.
- **Why Features Matter:** Mathematical deadbands decouple scale-out trigger thresholds from scale-in trigger thresholds.
- **Realistic Benefits:** Eliminates pod flapping and stabilizes deployment replica counts.
- **Remaining Limitations:** Hysteresis deadband slightly delays legitimate scale-in operations during rapid permanent traffic drops.
- **Status:** **IMPLEMENTED & LIVE-VERIFIED** (Verified in benchmark trial `phase6_variable_p1_KubePilot` and `tests/test_hysteresis.py`).

---

### Use Case 4: Pre-Scaling Cluster Capacity Validation to Prevent Unschedulable Pod Deadlocks
- **The Problem:** In resource-constrained clusters, an autoscaler scales a deployment from 2 to 6 replicas. However, the cluster nodes do not have enough unreserved CPU or memory to host 4 additional pods. The pods are created by Kubernetes but remain stuck in `Pending` state indefinitely, creating an illusion of scaling while application performance continues to degrade.
- **How KubePilot is Used:** Operator enables KubePilot's integrated `CapacityValidator`.
- **Components Involved:** `CapacityValidator`, `StrategyCoordinator`, `KubernetesExecutor` (Kubernetes `CoreV1Api` node and pod inspection).
- **How It Operates:** When an approved scale-out action requests $+2$ replicas, `StrategyCoordinator` invokes `CapacityValidator.validate_scale_out(delta=2)`. The validator queries all nodes in the cluster, filters out unready, cordoned, or unschedulable nodes, calculates each node's allocatable CPU and memory minus existing committed pod resource requests, and determines whether any eligible node can host the target pods. If capacity is insufficient, the scale-out is blocked before patching Kubernetes, returning `INSUFFICIENT_CPU` or `INSUFFICIENT_MEMORY`.
- **Why Features Matter:** Prevents the creation of ghost `Pending` pods and alerts operators to cluster resource exhaustion.
- **Realistic Benefits:** Clean execution boundaries; safeguards cluster scheduler health.
- **Remaining Limitations:** In single-node Minikube clusters, all pods share one node; multi-zone taints and pod affinity rules are evaluated conservatively.
- **Status:** **IMPLEMENTED & VERIFIED** (Verified in `tests/test_capacity_validator.py`).

---

### Use Case 5: Offline Policy Testing and "What-If" Counterfactual Analysis
- **The Problem:** DevOps engineers wanting to tune scaling sensitivity (e.g., testing whether decreasing cooldown from 60s to 30s improves responsiveness) previously had to test in live staging environments, risking stability and requiring artificial load generators.
- **How KubePilot is Used:** The operator navigates to the **Replay & Evaluation** dashboard page, selects an authentic production recording (e.g., `phase6_spike_p1_KubePilot.json`), edits candidate policy YAML in the browser, and executes **Policy Comparison**.
- **Components Involved:** `ReplayEngine`, `PolicyEngine`, `ExportEngine`, Web Dashboard (`replay.html`, `dashboard.js`).
- **How It Operates:** The `ReplayEngine` loads the 240-frame recorded telemetry dataset into an in-memory `WorkloadState`. It runs two isolated evaluation passes: Pass 1 evaluates baseline policies; Pass 2 evaluates candidate policies. Neither pass calls the Kubernetes API (`KubernetesExecutor.execute_scaling` is mathematically bypassed). The engine compares frame-by-frame decisions, detects deltas, and renders a comparative verdict (`MORE_RESPONSIVE_SCALE_OUT`, `MORE_CONSERVATIVE`, `EQUIVALENT_BEHAVIOR`).
- **Why Features Matter:** 100% risk-free policy tuning against genuine, un-mocked historical production data.
- **Realistic Benefits:** Enables data-driven policy optimization prior to production deployment.
- **Remaining Limitations:** Offline replay cannot simulate workload performance feedback (i.e., scaling up in replay does not artificially reduce recorded CPU in subsequent frames; it replays historical recorded telemetry as observed).
- **Status:** **IMPLEMENTED & FULLY VERIFIED** (Verified in `tests/test_policy_comparison.py`).

---

### Use Case 6: Regulatory Auditing and Operational Explainability in Enterprise Cloud
- **The Problem:** Highly regulated industries (finance, healthcare, defense) require complete auditability of automated infrastructure mutations. Standard Kubernetes autoscalers produce ephemeral logs that disappear, leaving no permanent record of why a system scaled or who authorized it.
- **How KubePilot is Used:** KubePilot's `DecisionLogger` records every cycle to an append-only JSONL file (`logs/decisions.jsonl`). Operators use the **Execution History** dashboard and one-click JSON/CSV export buttons.
- **Components Involved:** `DecisionLogger`, `ExportEngine`, Web Dashboard (`history.html`).
- **How It Operates:** Every decision is assigned an atomic UUID (`eval-*` or `dec-*`). The record stores the exact telemetry vector, metric freshness, evaluated rules, winning rule, rejected rules with reason codes, guardrail outcomes, and Kubernetes rollout verification status. Operators download RFC 4180-compliant CSV files containing 17 standardized columns for compliance audits.
- **Why Features Matter:** Complete forensic traceability of every automated infrastructure decision.
- **Realistic Benefits:** Zero audit blind spots; instant compliance evidence generation.
- **Remaining Limitations:** High-frequency 10-second evaluations generate substantial log volume over months; log rotation policies must be maintained.
- **Status:** **IMPLEMENTED & VERIFIED** (Verified in `tests/test_decision_export.py` and `logs/decisions.jsonl` audit).

---

### Use Case 7: Non-Intrusive Migration from Native HPA (Shadow Mode)
- **The Problem:** Organizations running mission-critical workloads on native HPA are hesitant to switch to a new autoscaler without empirical proof that the new system performs better.
- **How KubePilot is Used:** The platform team deploys KubePilot alongside the existing HPA with `SHADOW_MODE="true"`.
- **Components Involved:** `ShadowEvaluator`, `StrategyCoordinator`, `ControllerMetrics`.
- **How It Operates:** Native HPA maintains active control over the Deployment. KubePilot's `ShadowEvaluator` evaluates live Prometheus telemetry in a detached evaluation loop with independent cooldown timers. It logs its proposals and records comparative metrics against the HPA's observed actions (`AGREEMENT`, `DIVERGE_ACTION`, `DIVERGE_MAGNITUDE`).
- **Why Features Matter:** Allows organizations to benchmark KubePilot's decision quality on live production traffic with zero operational risk.
- **Realistic Benefits:** Transparent, risk-free validation of policy rules.
- **Remaining Limitations:** Shadow mode cannot measure how KubePilot's proposed replica count would have affected actual response times, since it does not actuate.
- **Status:** **IMPLEMENTED & VERIFIED** (Verified in `tests/test_shadow_mode_phase7.py`).

---

### Summary Classification of All 17 Use Cases

| # | Use Case Scenario | Primary Audience | Operational Status | Key Enabling Module |
| :---: | :--- | :--- | :--- | :--- |
| **1** | Web apps with sudden HTTP traffic spikes | DevOps / SRE | **Implemented & Live-Verified** | `PrometheusTelemetryProvider` + `PolicyEngine` |
| **2** | Multi-policy microservices with conflicting demands | Backend / Cloud Platform | **Implemented & Verified** | `DecisionController` (PRAH Arbitration) |
| **3** | Preventing thrashing in bursty workloads | SRE / Infrastructure | **Implemented & Live-Verified** | PRAH Hysteresis Deadband + Flip Delay |
| **4** | Pre-scaling cluster capacity validation | Kubernetes Admins | **Implemented & Verified** | `CapacityValidator` |
| **5** | Offline policy testing & what-if analysis | Platform Engineers / Researchers | **Implemented & Verified** | `ReplayEngine` + `PolicyEngine` |
| **6** | Regulatory auditability & compliance | Enterprise Security / Auditors | **Implemented & Verified** | `DecisionLogger` + `ExportEngine` |
| **7** | Safe migration from native HPA (Shadow Mode) | DevOps / SRE | **Implemented & Verified** | `ShadowEvaluator` |
| **8** | Gradual sustained traffic growth | Cloud Engineers | **Implemented & Live-Verified** | Duration-gated policy evaluation |
| **9** | Rapid scale-in with anti-thrashing safety | FinOps / Cloud Cost Optimization | **Implemented & Verified** | Anti-Thrashing Load Projection |
| **10** | Resource-intensive batch & data pipelines | Data Engineering | **Demonstrated (Local)** | Multi-metric memory/CPU policies |
| **11** | Controlled step-size scaling for stateful services | Platform Architects | **Implemented & Verified** | `GuardrailEngine` step clamping ($\le +2, \ge -1$) |
| **12** | Telemetry outage fail-safe protection | SRE / Operations | **Implemented & Verified** | `MetricStatus` Fail-Closed HOLD fallback |
| **13** | Dual-writer prevention with native autoscalers | Kubernetes Administrators | **Implemented & Verified** | `StrategyCoordinator.check_competing_hpa()` |
| **14** | Guarded manual administrative scaling | Operations / Incident Response | **Implemented & Verified** | Dashboard Guarded Manual Scale Form |
| **15** | Academic autoscaling research & benchmarking | University Researchers | **Implemented & Live-Verified** | `ExperimentManager` + Benchmarking Suite |
| **16** | Multi-cluster federated autoscaling | Enterprise Platform Teams | **Proposed (Future)** | Multi-kubeconfig executor architecture |
| **17** | Custom business metric autoscaling (Queue depths) | Cloud Applications Teams | **Proposed (Future)** | Pluggable PromQL metric definitions |


---

# PART 3 — COMPLETE FEATURE INVENTORY

This inventory documents every major functional module and capability found in the KubePilot codebase. Every entry reflects actual code inspected in `controller/`, `dashboard/`, `policies/`, `k8s/`, and `tests/`.

---

### 3.1 Kubernetes API Integration & Scaling Executor
- **Feature Name:** Kubernetes Scale Subresource Executor & Rollout Verifier
- **Source File:** `controller/kubernetes_executor.py`
- **Purpose:** Manages direct communication with the Kubernetes API server to query workload states, execute scaling mutations, and verify rollout convergence.
- **Problem Solved:** Traditional scaling scripts fire an API patch and immediately report success without confirming whether pods actually started or passed readiness probes.
- **How It Works Internally:**
  1. Initializes Kubernetes client using `config.load_incluster_config()` when running in a pod, or `config.load_kube_config()` with fallback to custom `KUBECONFIG_PATH`.
  2. Implements `get_workload_state()` using `AppsV1Api.read_namespaced_deployment()` and `CoreV1Api.list_namespaced_pod()` with label selector `app=sample-web-app`.
  3. Executes mutations using `patch_namespaced_deployment_scale(name, namespace, body={"spec": {"replicas": target}})`.
  4. Implements two-phase rollout verification: loops until `deployment.status.ready_replicas == target` or `verification_timeout_seconds` (default: 15.0s) expires.
  5. If disconnected or if an API exception occurs, gracefully falls back to simulated workload state (`_simulated_replicas = 2`).
- **Frontend Location:** Workloads page (`/workloads`), Overview page (`/overview`), Connection strip (`#badge-k8s`).
- **Backend / API Connection:** `GET /api/workloads`, `POST /api/workloads/scale`, `GET /api/status`.
- **Dependencies:** `kubernetes` Python package (`AppsV1Api`, `CoreV1Api`, `ApiException`).
- **Inputs:** Namespace, Deployment name, target replica integer, timeout duration.
- **Outputs:** `WorkloadState` dataclass (`desired`, `current`, `ready`, `unavailable`, `connected`, `pods`), `ExecutionResult` dataclass (`success`, `dry_run`, `patch_applied`, `confirmed_replicas`, `duration_ms`).
- **Implementation Status:** **IMPLEMENTED**
- **Test Status:** **TESTED** (`tests/test_kubernetes_executor.py`, `tests/test_controller_phase1_correctness.py`).
- **Live Verification Status:** **VERIFIED** on Minikube v1.38.1.
- **Limitations:** Only targets `Deployment` resources (does not support `StatefulSet` or `DaemonSet`).

---

### 3.2 Prometheus Telemetry Collection & Signal Quality Engine
- **Feature Name:** Prometheus Telemetry Provider & Quality Assessment
- **Source File:** `controller/telemetry.py`
- **Purpose:** Ingests raw time-series metrics from Prometheus, validates signal freshness, and categorizes telemetry into operational quality states.
- **Problem Solved:** Prevents autoscaling decisions from acting on stale, missing, or corrupt metric data, which causes erratic scaling during monitoring outages.
- **How It Works Internally:**
  1. Queries Prometheus instant vector HTTP API (`/api/v1/query?query=...`) with strict timeout (`metric_timeout_seconds: 1.5s`).
  2. Evaluates three standardized queries:
     - **CPU Utilization (% of request):**  
       `sum(rate(container_cpu_usage_seconds_total{namespace="autoscaling-demo",pod=~"sample-web-app-.*",container!="POD",container!=""}[1m])) / sum(kube_pod_container_resource_requests{namespace="autoscaling-demo",pod=~"sample-web-app-.*",resource="cpu"}) * 100`  
       *(Fallback if kube-state-metrics request is absent: divides by `count(pods) * default_pod_cpu_request_cores`).*
     - **Memory Utilization (% of limit):**  
       `sum(container_memory_working_set_bytes{namespace="autoscaling-demo",pod=~"sample-web-app-.*",container!="POD",container!=""}) / sum(kube_pod_container_resource_limits{namespace="autoscaling-demo",pod=~"sample-web-app-.*",resource="memory"}) * 100`
     - **HTTP Request Rate (RPS per pod):**  
       `sum(rate(sample_app_requests_total{namespace="autoscaling-demo"}[1m])) / count(count by (pod)(rate(sample_app_requests_total{namespace="autoscaling-demo"}[1m])))`
  3. Evaluates timestamp freshness against `metric_staleness_seconds` (default: 60.0s).
  4. Categorizes samples into `MetricStatus`: `VALID` (fresh and within bounds), `STALE` (age $> 60$s), `DEGRADED` (calculation fallback used), or `MISSING` (query returned empty or failed).
- **Frontend Location:** Telemetry page (`/telemetry`), Telemetry summary card on Overview (`/overview`).
- **Backend / API Connection:** `GET /api/metrics`, `POST /api/telemetry/refresh`, `GET /api/telemetry/targets`.
- **Dependencies:** `urllib.request`, standard JSON parser (zero external HTTP client libraries required).
- **Inputs:** Prometheus base URL, metric PromQL queries, current timestamp.
- **Outputs:** Dictionary mapping metric names to `MetricSample` dataclasses (`name`, `value`, `timestamp`, `status`, `source`, `freshness_seconds`).
- **Implementation Status:** **IMPLEMENTED**
- **Test Status:** **TESTED** (`tests/test_telemetry.py`, `tests/test_telemetry_phase2_correctness.py`).
- **Live Verification Status:** **VERIFIED** against Prometheus v2.51.0 on Minikube.
- **Limitations:** As audited under zero-trust rules, multi-worker Gunicorn in the sample app causes counter resets that artificially inflate the RPS metric unless running single-worker or configured with multiprocess directory.

---

### 3.3 Rule-Based Scaling Policy Engine
- **Feature Name:** Declarative YAML Policy Engine
- **Source File:** `controller/policy_engine.py`
- **Purpose:** Loads, validates, persists, and evaluates declarative scaling rules against observed telemetry.
- **Problem Solved:** Eliminates hardcoded scaling logic, allowing operators to dynamically configure multi-metric threshold rules without modifying source code.
- **How It Works Internally:**
  1. Ingests declarative YAML schema (`policies/scaling-policies.yaml`). Validates root schema, unique rule IDs, operator strings (`>`, `>=`, `<`, `<=`, `==`, `!=`), metric names, threshold floats, priorities, and action strings (`SCALE_OUT`, `SCALE_IN`, `HOLD`).
  2. Implements duration persistence tracking via `_breach_timestamps`: condition must remain continuously breached for `duration_seconds` before `matched` evaluates to `True`.
  3. Supports dynamic runtime reloading: tracks policy file modification timestamp (`_last_policies_mtime`) and automatically reloads configuration when modified on disk.
  4. Atomic file persistence: writes updates to a temporary file (`.scaling-policies.yaml.tmp`) and performs atomic filesystem rename (`os.replace`) to prevent corrupt writes.
- **Frontend Location:** Scaling Policies page (`/policies`), Policy list and policy editor form.
- **Backend / API Connection:** `GET /api/policies`, `POST /api/policies`, `PUT /api/policies/<id>`, `DELETE /api/policies/<id>`, `PATCH /api/policies/<id>/enabled`, `GET /api/policies/raw`.
- **Dependencies:** `PyYAML`.
- **Inputs:** `metrics` dictionary (`Dict[str, MetricSample]`), current timestamp float, workload state.
- **Outputs:** List of `PolicyEvaluationResult` dataclasses (`policy_id`, `matched`, `evaluable`, `priority`, `action`, `replica_delta`, `observed_value`, `threshold`, `duration_met`, `reason`).
- **Implementation Status:** **IMPLEMENTED**
- **Test Status:** **TESTED** (`tests/test_policy_engine.py` — 18 tests).
- **Live Verification Status:** **VERIFIED** on host and Minikube.
- **Limitations:** Evaluates individual metric conditions per rule (does not support compound boolean `AND`/`OR` expressions within a single rule; compound arbitration is handled by PRAH).

---

### 3.4 PRAH Decision Controller (Priority-based Rule Arbitration with Hysteresis)
- **Feature Name:** Deterministic PRAH Arbitration Engine
- **Source File:** `controller/decision_controller.py`
- **Purpose:** Coordinates rule evaluation, multi-policy conflict arbitration, anti-thrashing load projections, hysteresis deadbands, and cooldown enforcement into an atomic decision.
- **Problem Solved:** Resolves simultaneous, conflicting scaling proposals (e.g., scale-out vs. scale-in) deterministically while eliminating flapping.
- **How It Works Internally:**
  1. *Step 0 (Workload State Validation):* If the target Kubernetes workload is disconnected, immediately issues fail-safe `HOLD` (`FALLBACK_K8S_DISCONNECTED`).
  2. *Step 1 (Policy Evaluation):* Evaluates all enabled rules through `PolicyEngine`. Records evaluation matrix.
  3. *Step 2 (Telemetry Validity Check):* If all metrics referenced by enabled policies are missing/degraded, triggers fail-safe `HOLD` (`FALLBACK_TELEMETRY_INVALID`).
  4. *Step 3 (Scale-In Veto & Consensus):* If any metric referenced by a scale-in rule is degraded, scale-in is vetoed. If `require_scale_in_consensus` is true, all enabled scale-in rules must be breached; if any rule dissents, scale-in is vetoed (`SCALE_IN_CONSENSUS_VETO`).
  5. *Step 4 (PRAH Arbitration):* Sorts matched proposals by priority descending. If candidates conflict at equal priority:
     - **Availability-First Rule:** Scale-Out strictly beats Scale-In.
     - Multiple Scale-Outs: Largest positive delta wins.
     - Multiple Scale-Ins: Most conservative delta (closest to 0) wins.
     - Unselected rules receive explicit rejection codes (`LOWER_PRIORITY`, `ARBITRATION_TIE_BREAKER`).
  6. *Step 4b (Anti-Thrashing Load Projection):* For approved Scale-In actions, calculates projected metric load on target replicas ($Load_{proj} = Load_{curr} \times \frac{R_{curr}}{R_{target}}$). If projected load breaches any enabled Scale-Out threshold, the action is held (`ANTI_THRASHING_VETO`).
  7. *Step 5 (Hysteresis & Direction-Flip Check):* If reversing direction (e.g., scale-in after scale-out), enforces 30-second temporal delay (`HYSTERESIS_FLAP_DELAY`) and 5% metric deadband (`HYSTERESIS_DEADBAND`).
  8. *Step 6 (Direction-Specific Cooldown):* Evaluates scale-out cooldown (45s or 60s), scale-in cooldown (60s), and post-scale-out stabilization window (`COOLDOWN_ACTIVE`).
  9. *Step 7 (Approved Decision Construction):* Emits complete `Decision` dataclass with full audit trail.
- **Frontend Location:** Decision Engine page (`/decisions`), Execution History page (`/history`), Decision Trace Inspector Modal (`#decision-trace-modal`).
- **Backend / API Connection:** `POST /api/evaluate`, `GET /api/decisions`, `GET /api/decisions/<id>`, `GET /api/history`.
- **Dependencies:** Internal modules (`policy_engine`, `telemetry`).
- **Inputs:** `metrics` dictionary, `current_replicas` integer, `workload` state.
- **Outputs:** `Decision` dataclass (`action`, `current_replicas`, `target_replicas`, `selected_policy_id`, `priority`, `explanation`, `cooldown_active`, `evaluated_policies`, `rejected_policies`, `telemetry_validity`).
- **Implementation Status:** **IMPLEMENTED**
- **Test Status:** **TESTED** (`tests/test_decision_controller.py`, `tests/test_hysteresis.py`).
- **Live Verification Status:** **VERIFIED** on host and Minikube.
- **Limitations:** Cooldown timers are tracked in controller process memory; synchronized with audit log on restart, but multi-process synchronization requires persistent store.

---

### 3.5 Operational Guardrail Engine
- **Feature Name:** Operational Boundary Guardrails & Step Clamping
- **Source File:** `controller/guardrails.py`
- **Purpose:** Enforces absolute operational safety limits on proposed decisions, decoupling decision generation from execution authorization.
- **Problem Solved:** Prevents rogue policy configurations or extreme metric spikes from collapsing a deployment to 0 replicas or exploding replicas beyond budget ceilings.
- **How It Works Internally:**
  1. Filters redundant actions where `target_replicas == current_replicas` (`approved=False`, `action="HOLD"`).
  2. Enforces step limits: clamps scale-out delta to `max_scale_step_up` ($+2$) and scale-in delta to `max_scale_step_down` ($-1$).
  3. Enforces boundary limits: rejects scale-in if already at `min_replicas` ($2$); clamps scale-in if target $< min_replicas$; rejects scale-out if already at `max_replicas` ($10$); clamps scale-out if target $> max_replicas$.
  4. Enforces dry-run permissions: if `dry_run=True` or `enable_live_execution=False`, marks action as preview-only, forbidding cluster mutation.
- **Frontend Location:** Top bar mode pill (`#badge-mode`), Decision Engine guardrail step, History table guardrail column.
- **Backend / API Connection:** `POST /api/controls/live-execution`, `POST /api/workloads/scale`.
- **Dependencies:** None (Pure Python dataclasses and validation logic).
- **Inputs:** `proposed_action`, `current_replicas`, `target_replicas`, `replica_delta`.
- **Outputs:** `GuardrailResult` dataclass (`approved`, `action`, `authorized_target_replicas`, `replica_delta`, `clamped`, `rejection_reason`, `is_dry_run`, `authorization_note`).
- **Implementation Status:** **IMPLEMENTED**
- **Test Status:** **TESTED** (`tests/test_guardrails.py`, `tests/test_scaling_safety_phase3.py`).
- **Live Verification Status:** **VERIFIED** on Minikube.
- **Limitations:** Step limits are hardcoded to integers; does not support dynamic percentage-based step clamping (e.g., "scale by 10%").

---

### 3.6 Cluster Node Capacity Validator
- **Feature Name:** Pre-Scaling Node Capacity & Schedulability Validator
- **Source File:** `controller/capacity_validator.py`
- **Purpose:** Verifies that physical or virtual Kubernetes cluster nodes have sufficient unreserved allocatable resources before authorizing scale-out mutations.
- **Problem Solved:** Prevents the creation of pods that cannot be scheduled, avoiding `Pending` pod accumulation and cluster scheduler thrashing.
- **How It Works Internally:**
  1. Inspects cluster nodes via `CoreV1Api.list_node()`.
  2. Filters out unready nodes, cordoned nodes (`spec.unschedulable == True`), and nodes with untolerated taints (`NoSchedule`, `NoExecute`).
  3. For eligible nodes, retrieves `status.allocatable` CPU (millicores) and memory (bytes).
  4. Inspects all active pods on each node (`CoreV1Api.list_pod_for_all_namespaces(field_selector=f"spec.nodeName={node_name}")`).
  5. Sums committed container CPU and memory requests across all non-terminated pods on that node.
  6. Calculates unreserved allocatable resources: $Available = Allocatable - CommittedRequests$.
  7. Reads target pod template CPU/memory requests from `Deployment.spec.template.spec.containers`.
  8. Evaluates whether the requested replicas can be placed on eligible nodes. Returns `CapacityOutcome`: `CAPACITY_SUFFICIENT`, `INSUFFICIENT_CPU`, `INSUFFICIENT_MEMORY`, `NO_ELIGIBLE_NODE`, or `CAPACITY_UNKNOWN`.
- **Frontend Location:** Diagnostics strip on System Health page (`/system-health`), API route `/api/capacity`.
- **Backend / API Connection:** `GET /api/capacity`, invoked internally by `StrategyCoordinator.coordinate_and_execute()`.
- **Dependencies:** `kubernetes.client.CoreV1Api`, `AppsV1Api`.
- **Inputs:** Requested replica delta integer.
- **Outputs:** `CapacityValidationResult` dataclass (`outcome`, `is_sufficient`, `details`, `eligible_nodes`, `message`).
- **Implementation Status:** **IMPLEMENTED**
- **Test Status:** **TESTED** (`tests/test_capacity_validator.py` — 12 tests).
- **Live Verification Status:** **VERIFIED** on Minikube.
- **Limitations:** Schedulability validation evaluates node resource requests conservatively; does not simulate advanced pod topology spread constraints or complex pod anti-affinity expressions.

---

### 3.7 Scaling Strategy Coordinator & HPA Conflict Guard
- **Feature Name:** Scaling Strategy Coordinator & Exclusive Ownership Enforcer
- **Source File:** `controller/strategy_coordinator.py`
- **Purpose:** Enforces exclusive scaling ownership over the target workload, detects competing native HPAs, and coordinates capacity checks with guardrails.
- **Problem Solved:** Eliminates catastrophic dual-writer race conditions where KubePilot and Kubernetes native HPA write conflicting replica values simultaneously.
- **How It Works Internally:**
  1. Queries Kubernetes `AutoscalingV2Api.list_namespaced_horizontal_pod_autoscaler()`.
  2. Inspects `spec.scaleTargetRef`: checks if any HPA targets `Deployment/sample-web-app`.
  3. If an active HPA is found and KubePilot is in Active Mode, `check_competing_hpa()` returns `(True, "Conflict detected: Native HPA 'sample-web-app' is already targeting...")`.
  4. The scaling operation is immediately rejected before touching the deployment.
  5. If `shadow_mode=True`, the conflict is ignored and the HPA's desired replica count is passively recorded for divergence tracking.
  6. Checks pending rollout verification: if a previous rollout has not converged (`is_scaling_in_progress() == True`), suppresses new scaling requests to prevent stacking.
- **Frontend Location:** Overview page, System Health page, Decision Engine.
- **Backend / API Connection:** Invoked internally by `AutoscalingController.run_single_cycle()`.
- **Dependencies:** `kubernetes.client.AutoscalingV2Api`.
- **Inputs:** Proposed scaling action, current replicas, target replicas, replica delta.
- **Outputs:** Coordinated `(GuardrailResult, ExecutionResult)` tuple.
- **Implementation Status:** **IMPLEMENTED**
- **Test Status:** **TESTED** (`tests/test_fixes_regression.py`, `tests/test_scaling_safety_phase3.py`).
- **Live Verification Status:** **VERIFIED** on Minikube (Confirmed zero patches sent when baseline HPA is present).
- **Limitations:** Only detects `HorizontalPodAutoscaler` objects; does not detect third-party custom controllers (e.g., custom CRDs) unless they manifest as an HPA.

---

### 3.8 Shadow Mode Passive Evaluator
- **Feature Name:** Shadow Mode Evaluator & Divergence Tracker
- **Source File:** `controller/shadow.py`
- **Purpose:** Enables passive, non-intrusive evaluation of KubePilot scaling policies in parallel with an active native HPA without modifying the cluster.
- **Problem Solved:** Allows zero-risk production evaluation of KubePilot prior to cutting over from native HPA.
- **How It Works Internally:**
  1. Instantiates a dedicated `shadow_decision_controller` that maintains independent simulated cooldown timers and hysteresis state, guaranteeing zero state contamination with active controllers.
  2. Scrapes live Prometheus telemetry each cycle.
  3. Queries native HPA state (`spec.min_replicas`, `spec.max_replicas`, `status.desired_replicas`, `status.current_replicas`).
  4. Computes KubePilot's proposed decision in memory.
  5. Compares KubePilot proposed replicas against HPA desired replicas: categorizes outcome into `AGREEMENT`, `DIVERGE_ACTION`, `DIVERGE_MAGNITUDE`, or `DIVERGE_DIRECTION`.
  6. Maintains a rolling in-memory history of comparison records (`deque(maxlen=100)`).
- **Frontend Location:** System Health page (`/system-health`), API route `/api/shadow`.
- **Backend / API Connection:** `GET /api/shadow`, `POST /api/controls/shadow-mode`.
- **Dependencies:** `controller.decision_controller`, `controller.strategy_coordinator`.
- **Inputs:** Live Prometheus telemetry, live HPA status.
- **Outputs:** Comparison dictionary (`cycle`, `timestamp`, `hpa_state`, `kubepilot_decision`, `comparison_outcome`, `metrics_snapshot`).
- **Implementation Status:** **IMPLEMENTED**
- **Test Status:** **TESTED** (`tests/test_shadow_mode_phase7.py` — 6 tests).
- **Live Verification Status:** **VERIFIED** on Minikube.
- **Limitations:** Passive observer only; cannot assess how application response times would have varied had KubePilot's proposed replicas been actuated.

---

### 3.9 Decision Logging & Structured Decision Trace Engine
- **Feature Name:** Structured Decision Trace Engine & JSONL Audit Logger
- **Source File:** `controller/decision_logger.py`, `controller/decision_controller.py`
- **Purpose:** Emits, formats, and persists complete, structured, explainable decision records to disk.
- **Problem Solved:** Eliminates ephemeral, un-auditable scaling logs by creating a persistent, forensic audit trail for every single evaluation cycle.
- **How It Works Internally:**
  1. Generates an atomic UUID for every cycle (`eval-*` or `dec-*`).
  2. Constructs an explainable record containing:
     - Workload identity (`namespace`, `target_deployment`, `controller_id`).
     - Millisecond UTC timestamp (`isoformat()`).
     - Telemetry snapshot with per-metric freshness and status.
     - Full evaluation matrix: list of all evaluated policies, conditions, observed values, and matching results.
     - Winning policy details: ID, name, priority, delta.
     - Complete list of rejected policies with standardized rejection codes (`CONDITION_NOT_MET`, `DURATION_NOT_MET`, `LOWER_PRIORITY`, `COOLDOWN_ACTIVE`, `HYSTERESIS_FLAP_DELAY`, `HYSTERESIS_DEADBAND`, `ANTI_THRASHING_VETO`, `SCALE_IN_CONSENSUS_VETO`).
     - Guardrail check outcome and rollout verification status.
  3. Appends records atomically to JSONL file (`logs/decisions.jsonl`).
  4. Maintains an in-memory SQLite/deque cache for high-speed dashboard querying (`get_recent_decisions(limit=100)`).
- **Frontend Location:** Execution History page (`/history`), Decision Timeline ribbon, Decision Trace Inspector Modal (`#decision-trace-modal`).
- **Backend / API Connection:** `GET /api/history`, `GET /api/decisions/<id>`.
- **Dependencies:** Standard library `json`, `pathlib`, `sqlite3`.
- **Inputs:** `Decision`, `GuardrailResult`, `ExecutionResult`, `WorkloadState`.
- **Outputs:** Serialized JSONL audit records on disk; JSON dictionaries via REST API.
- **Implementation Status:** **IMPLEMENTED**
- **Test Status:** **TESTED** (`tests/test_decision_trace_engine.py` — 6 tests).
- **Live Verification Status:** **VERIFIED** (Verified 2,945 historical traces in `logs/decisions.jsonl`).
- **Limitations:** File growth requires standard log rotation (e.g., `logrotate`) in multi-month production deployments.

---

### 3.10 Authentic Telemetry Replay Engine
- **Feature Name:** Isolated Historical Telemetry Replay Engine
- **Source File:** `controller/replay_engine.py`
- **Purpose:** Ingests authentic recorded experimental telemetry sessions and chronologically steps through the deterministic PRAH decision engine with mathematical cluster isolation.
- **Problem Solved:** Allows operators and researchers to test scaling behavior on authentic workload conditions without risking live infrastructure or generating artificial load.
- **How It Works Internally:**
  1. Discovers recorded experimental sessions in `experimental_evaluation/raw/` (`phase6_spike_p1_KubePilot.json`, `phase6_variable_p1_KubePilot.json`, etc.).
  2. Loads authentic frames containing genuine Prometheus time-series samples (`cpu_utilization_percent`, `memory_utilization_percent`, `http_requests_per_second`).
  3. Maintains playback state in an isolated in-memory `WorkloadState` container (`virtual_replicas`).
  4. **Strict Isolation Tripwire:** Replay operates completely detached from `KubernetesExecutor`. It never issues `patch_namespaced_deployment_scale` or interacts with Kubernetes APIs.
  5. Implements VCR playback controls:
     - `step()`: Advances replay by exactly 1 frame.
     - `run()`: Advances through all frames sequentially.
     - `pause()` / `resume()`: Halts or resumes execution.
     - `reset()`: Resets pointer to Frame 0 and restores initial replicas.
     - `jump(frame_index)`: Directly seeks to any arbitrary frame index.
  6. Compares replay decisions against historical recorded cluster events and logs divergence points.
- **Frontend Location:** Replay & Evaluation page (`/replay`).
- **Backend / API Connection:** `GET /api/replay/sessions`, `POST /api/replay/load`, `GET /api/replay/status`, `POST /api/replay/step`, `POST /api/replay/run`, `POST /api/replay/reset`, `POST /api/replay/jump`.
- **Dependencies:** `controller.decision_controller`, `controller.policy_engine`, `controller.guardrails`.
- **Inputs:** Selected `session_id`, playback commands.
- **Outputs:** Playback status dictionary, virtual replica count, frame telemetry, replay decision trace.
- **Implementation Status:** **IMPLEMENTED**
- **Test Status:** **TESTED** (`tests/test_telemetry_replay.py`, `tests/test_replay_dashboard_integration.py`).
- **Live Verification Status:** **VERIFIED** on host (240 frames replayed with zero live cluster mutations).
- **Limitations:** Replay evaluates historical recorded metrics; it does not simulate synthetic workload feedback (i.e., scaling up does not artificially decrease CPU in subsequent historical frames).

---

### 3.11 Counterfactual Policy Comparison Engine ("What-If" Analysis)
- **Feature Name:** Offline Policy Comparison & Candidate Simulation
- **Source File:** `controller/replay_engine.py` (`compare_policies()`)
- **Purpose:** Executes side-by-side comparative evaluations of a candidate scaling policy against the baseline policy across authentic recorded telemetry.
- **Problem Solved:** Empirically answers "what-if" operational questions before altering production configuration files.
- **How It Works Internally:**
  1. Accepts candidate policy YAML from user input via REST API or dashboard textarea.
  2. Ingests the candidate YAML into a temporary, isolated `PolicyEngine` instance. Validates syntax and rules without touching the active `policies/scaling-policies.yaml` file.
  3. Executes two independent evaluation passes across the recorded dataset:
     - Pass A: Baseline policy evaluation using baseline virtual replicas.
     - Pass B: Candidate policy evaluation using candidate virtual replicas.
  4. Calculates comparative metrics: scale-out delta, scale-in delta, peak replica delta, reversals count, and divergent frames count.
  5. Emits a deterministic comparative verdict:
     - `MORE_RESPONSIVE_SCALE_OUT`: Candidate triggered scale-out earlier or more frequently during surges.
     - `MORE_CONSERVATIVE`: Candidate performed fewer scale-outs or maintained lower peak replicas.
     - `MORE_AGGRESSIVE_SCALE_IN`: Candidate scaled down faster during traffic reduction.
     - `EQUIVALENT_BEHAVIOR`: Candidate produced identical decisions on every frame.
     - `DIVERGENT_BEHAVIOR`: General divergent scaling patterns.
- **Frontend Location:** Policy Comparison section on Replay & Evaluation page (`/replay`).
- **Backend / API Connection:** `POST /api/replay/compare`.
- **Dependencies:** `controller.replay_engine`, `controller.policy_engine`.
- **Inputs:** `session_id`, `candidate_policies_yaml` string, `max_frames` integer.
- **Outputs:** Comparison results dictionary (`verdict`, `summary`, `deltas`, `differences_count`, `differences` list).
- **Implementation Status:** **IMPLEMENTED**
- **Test Status:** **TESTED** (`tests/test_policy_comparison.py` — 7 tests).
- **Live Verification Status:** **VERIFIED** (Verified baseline YAML SHA-256 hash remained unchanged after simulation).
- **Limitations:** Computational time scales linearly with dataset length (e.g., 240 frames takes ~1.5s).

---

### 3.12 RFC-Compliant Decision Evidence Export Engine
- **Feature Name:** Evidence Exporter (JSON & RFC 4180 CSV)
- **Source File:** `controller/export_engine.py`
- **Purpose:** Serializes operational decision traces, replay playback timelines, and policy comparison evidence into downloadable, industry-standard JSON and CSV files.
- **Problem Solved:** Provides one-click, standards-compliant evidence extraction for academic publications, compliance reports, and external business intelligence tools.
- **How It Works Internally:**
  1. *Operational Decision Export:* Queries decision records, extracts 17 standardized columns (`decision_id`, `timestamp`, `workload`, `decision_type`, `previous_replicas`, `requested_replicas`, `resulting_replicas`, `selected_policy`, `trigger_metric`, `observed_value`, `threshold`, `guardrail_status`, `guardrail_rejection_reason`, `execution_status`, `verification_status`, `telemetry_validity`, `explanation`).
  2. *Replay Session Export:* Serializes all evaluated frames, timestamps, observed CPU/Memory/RPS values, virtual replicas, and PRAH decision rationales.
  3. *Policy Comparison Export:* Serializes divergent frames, baseline vs. candidate actions, and comparative rationales.
  4. Sets RFC-compliant HTTP headers: `Content-Disposition: attachment; filename="kubepilot_*.csv"`, MIME type `text/csv` or `application/json`.
- **Frontend Location:** Execution History page (Export JSON/CSV buttons), Replay page (Export Replay and Export Comparison buttons).
- **Backend / API Connection:** `GET /api/export/decisions`, `GET /api/export/replay/<id>`, `GET`/`POST /api/export/comparison`.
- **Dependencies:** Standard library `csv`, `json`, `io`.
- **Inputs:** Format string (`json` or `csv`), record lists.
- **Outputs:** HTTP attachment stream containing valid RFC 4180 CSV or formatted JSON.
- **Implementation Status:** **IMPLEMENTED**
- **Test Status:** **TESTED** (`tests/test_decision_export.py` — 9 tests).
- **Live Verification Status:** **VERIFIED** on host.
- **Limitations:** Exports are generated in memory; very large record sets ($> 50,000$ records) should use streaming generators to conserve server RAM.

---

### 3.13 Multi-Page Operations & Explainability Web Dashboard
- **Feature Name:** Responsive Web Dashboard & REST API
- **Source File:** `dashboard/app.py`, `dashboard/static/js/dashboard.js`, `dashboard/templates/*.html`
- **Purpose:** Provides complete visual monitoring, policy management, replay playback, and explainability inspection through a modern browser interface.
- **Problem Solved:** Bridges the gap between complex Kubernetes CLI commands and operations teams by visualizing multi-metric telemetry and scaling decisions in real time.
- **How It Works Internally:**
  1. Implements Flask WSGI application serving 8 distinct page routes and 35+ REST API endpoints.
  2. Dynamic polling architecture: `dashboard.js` polls `/api/status`, `/api/metrics`, `/api/decisions`, `/api/policies`, and `/api/history` every 5 seconds.
  3. Interactive features:
     - *Timeline Ribbon:* Visual chronological pill bar of recent decisions.
     - *Trace Inspector Modal:* Deep-dive inspection modal displaying full evaluation matrices and telemetry snapshots.
     - *Filter Strip:* Client-side filtering by action, execution status, source, and search terms.
     - *Guarded Manual Scale:* Form allowing operators to manually scale deployments through controller guardrails.
     - *Replay Panel:* Interactive VCR buttons, progress slider, and live metric gauges.
- **Frontend Location:** Available on HTTP port 5000 (default) or NodePort 30500 on Minikube.
- **Backend / API Connection:** Central Flask application in `dashboard/app.py`.
- **Dependencies:** `Flask`, vanilla JavaScript (zero heavy frontend frameworks like React/Angular; zero NPM build step required).
- **Inputs:** User clicks, form submissions, REST API queries.
- **Outputs:** Rendered HTML5 templates, JSON API responses, SVG/CSS meter bars.
- **Implementation Status:** **IMPLEMENTED**
- **Test Status:** **TESTED** (`tests/test_dashboard_api.py`, `tests/test_dashboard_explainability.py`).
- **Live Verification Status:** **VERIFIED** on host and Minikube.
- **Limitations:** In-cluster dashboard pod on Minikube suffered container image drift during zero-trust audit; must be rebuilt to expose newest replay endpoints inside Minikube.

---

### 3.14 System Health Diagnostics & Liveness Probes
- **Feature Name:** Component Health Diagnostics & Probes
- **Source File:** `dashboard/app.py`, `controller/main.py`
- **Purpose:** Independently audits connectivity to Kubernetes and Prometheus, providing standard Kubernetes liveness and readiness probe endpoints.
- **Problem Solved:** Prevents silent failures by clearly separating application web server availability from underlying infrastructure connectivity.
- **How It Works Internally:**
  1. `/healthz`: Liveness probe. Returns HTTP 200 `{"status": "healthy"}` if the Flask process is responsive.
  2. `/readyz`: Readiness probe. Returns HTTP 200 `{"status": "ready"}` if policies are loaded and controller components are initialized.
  3. `/api/status`: Deep connectivity probe. Directly tests TCP/HTTP connectivity to Prometheus (`/api/v1/targets`) and Kubernetes API (`CoreV1Api.get_api_resources()`). Reports healthy targets count, total targets, and API latency.
- **Frontend Location:** Top bar connection strip, System Health page (`/system-health`).
- **Backend / API Connection:** `GET /healthz`, `GET /readyz`, `GET /api/status`.
- **Dependencies:** `controller.kubernetes_executor`, `controller.telemetry`.
- **Inputs:** HTTP GET requests.
- **Outputs:** JSON health dictionaries, visual status dots (green = connected, amber = degraded, red = disconnected).
- **Implementation Status:** **IMPLEMENTED**
- **Test Status:** **TESTED** (`tests/test_dashboard_api.py`).
- **Live Verification Status:** **VERIFIED** on host and Minikube.
- **Limitations:** Diagnostics are checked on request and cached for 5 seconds to prevent overwhelming Prometheus with diagnostic requests.

---

# PART 4 — COMPLETE ARCHITECTURE

The architecture of KubePilot is reconstructed directly from the source code. It is structured into clearly delineated tiers: Telemetry Ingestion, PRAH Policy Arbitration, Operational Guardrails, Execution & Verification, Audit Logging, and User Presentation.

---

### 4.1 High-Level Architecture Diagram
The high-level architecture diagram illustrates the end-to-end relationship between the external Kubernetes cluster, the Prometheus monitoring infrastructure, the KubePilot Control Plane, and the DevOps operator:

```mermaid
flowchart TD
    subgraph K8sCluster["Kubernetes Cluster (Minikube / Cloud)"]
        subgraph TargetNamespace["Namespace: autoscaling-demo"]
            Workload["Deployment: sample-web-app<br/>(Pods: 2 to 10 Replicas)"]
            K8sAPI["Kubernetes API Server<br/>(AppsV1Api & CoreV1Api)"]
            NativeHPA["Native HPA<br/>(Passive in Shadow Mode / Conflicting in Active)"]
        end
        subgraph MonitoringNamespace["Namespace: monitoring"]
            PromServer["Prometheus Server v2.51.0<br/>(Scrapes cAdvisor & Pod /metrics)"]
        end
    end

    subgraph KubePilotCore["KubePilot Control Plane (Project 357)"]
        TelemetryProvider["Prometheus Telemetry Provider<br/>(Validates Freshness & Quality)"]
        PRAHEngine["PRAH Decision Controller<br/>(Priority Arbitration, Hysteresis & Deadbands)"]
        PolicyEngine["Policy Engine<br/>(scaling-policies.yaml)"]
        Guardrails["Guardrail Engine<br/>(Min/Max Bounds & Rate Steps)"]
        CapValidator["Capacity Validator<br/>(Node Allocatable & Committed Requests)"]
        Coord["Strategy Coordinator<br/>(HPA Conflict Detection & Ownership)"]
        Executor["Kubernetes Executor<br/>(Rollout Verification & Scale Patching)"]
        Logger["Decision Logger<br/>(logs/decisions.jsonl & SQLite)"]
        Replay["Isolated Replay Engine<br/>(VCR Controls & What-If Simulation)"]
        Export["Export Engine<br/>(RFC 4180 CSV & JSON)"]
    end

    subgraph UserInterface["User Presentation & Operator Tools"]
        Dashboard["Flask Web Dashboard (:5000)<br/>(8 Responsive Pages & REST API)"]
        DevOps["DevOps Engineer / SRE Operator<br/>(Browser / Compliance Auditor)"]
    end

    %% Data and Control Flows
    Workload -.->|Exposes /metrics & cAdvisor| PromServer
    PromServer -->|PromQL HTTP Queries| TelemetryProvider
    TelemetryProvider -->|Validated Telemetry Vector| PRAHEngine
    PolicyEngine <-->|Declarative Rules| PRAHEngine
    PRAHEngine -->|Proposed Decision| Coord
    Coord <-->|Detects Competing Autoscalers| NativeHPA
    Coord -->|Validates Action| Guardrails
    Guardrails -->|Validates Node Schedulability| CapValidator
    CapValidator <-->|Queries Nodes & Pods| K8sAPI
    Guardrails -->|Authorized Execution| Executor
    Executor -->|patch_namespaced_deployment_scale| K8sAPI
    K8sAPI -->|Rolls out Pods| Workload
    Executor -->|Rollout Status| Logger
    PRAHEngine -->|Audit Traces| Logger
    Logger -->|Formatted Records| Export
    Logger -->|Live Status & History| Dashboard
    Replay <-->|What-If Comparative Passes| PolicyEngine
    Replay -->|Replay Traces| Export
    Export -->|Downloadable Evidence| DevOps
    Dashboard <-->|Visual Operations & Guarded Scaling| DevOps
```

---

### 4.2 Component Architecture Diagram
The component architecture diagram details the internal Python classes, their relationships, and data encapsulation across the controller and dashboard:

```mermaid
classDiagram
    class AutoscalingController {
        +ControllerConfig config
        +PolicyEngine policy_engine
        +DecisionController decision_controller
        +GuardrailEngine guardrail_engine
        +KubernetesExecutor executor
        +StrategyCoordinator strategy_coordinator
        +CapacityValidator capacity_validator
        +PrometheusTelemetryProvider prometheus_provider
        +DecisionLogger decision_logger
        +run_single_cycle()
        +set_live_execution(bool)
        +set_shadow_mode(bool)
        +reload_policies()
    }

    class PolicyEngine {
        +List~PolicyRule~ rules
        +Dict breach_timestamps
        +load_from_yaml(path)
        +validate_and_parse(data)
        +evaluate(metrics, now) List~PolicyEvaluationResult~
    }

    class DecisionController {
        +PolicyEngine policy_engine
        +float default_cooldown_seconds
        +float hysteresis_band_percent
        +float min_direction_flip_delay_seconds
        +bool require_scale_in_consensus
        +compute_decision(metrics, replicas, now) Decision
        +is_within_hysteresis_deadband()
        +reset_cooldown()
    }

    class GuardrailEngine {
        +int min_replicas
        +int max_replicas
        +int max_scale_step_up
        +int max_scale_step_down
        +bool dry_run
        +bool enable_live_execution
        +validate_action(action, curr, target, delta) GuardrailResult
    }

    class CapacityValidator {
        +CoreV1Api core_v1_api
        +AppsV1Api apps_v1_api
        +validate_scale_out(delta) CapacityValidationResult
        +get_cluster_capacity_summary()
    }

    class StrategyCoordinator {
        +KubernetesExecutor executor
        +GuardrailEngine guardrail_engine
        +bool shadow_mode
        +check_competing_hpa() Tuple~bool, str~
        +coordinate_and_execute() Tuple~GuardrailResult, ExecutionResult~
    }

    class KubernetesExecutor {
        +str namespace
        +str deployment_name
        +float verification_timeout_seconds
        +get_workload_state() WorkloadState
        +execute_scaling(target) ExecutionResult
        +verify_scaling(target) Tuple~bool, int~
    }

    class ReplayEngine {
        +Path raw_datasets_dir
        +PolicyEngine policy_engine
        +DecisionController decision_controller
        +int virtual_replicas
        +load_session(id)
        +step() Dict
        +run(max_frames) List
        +compare_policies(candidate_yaml) Dict
    }

    class ExportEngine {
        +export_decisions(records, format) Tuple
        +export_replay_session(session, format) Tuple
        +export_comparison(comp_data, format) Tuple
    }

    AutoscalingController *-- PolicyEngine
    AutoscalingController *-- DecisionController
    AutoscalingController *-- GuardrailEngine
    AutoscalingController *-- KubernetesExecutor
    AutoscalingController *-- StrategyCoordinator
    AutoscalingController *-- CapacityValidator
    StrategyCoordinator o-- CapacityValidator
    StrategyCoordinator o-- KubernetesExecutor
    DecisionController o-- PolicyEngine
    ReplayEngine o-- PolicyEngine
    ReplayEngine o-- DecisionController
```

---

### 4.3 Data-Flow Architecture Diagram
The data-flow diagram traces the transformation of raw bytes into structured scaling decisions and audit records:

```mermaid
flowchart LR
    RawProm["Prometheus API<br/>(/api/v1/query)"] -->|Raw JSON Samples| Provider["Telemetry Provider"]
    Provider -->|MetricSample Dict<br/>(Value, Status, Freshness)| Filter["Telemetry Quality Filter"]
    Filter -->|Validated Vector| PRAH["PRAH Decision Controller"]
    
    YAML["scaling-policies.yaml"] -->|Rule Definitions| PE["Policy Engine"]
    PE -->|Evaluation Matrix| PRAH
    
    K8sCluster["Kubernetes API"] -->|Current Replicas & State| Exec["Kubernetes Executor"]
    Exec -->|WorkloadState| PRAH
    
    PRAH -->|Proposed Action & Delta| Coord["Strategy Coordinator"]
    HPAQuery["HPA API Query"] -->|Conflict Status| Coord
    
    Coord -->|Proposed Scaling Target| Guard["Guardrail Engine"]
    NodeQuery["Node Resource Query"] -->|Allocatable vs Committed| Cap["Capacity Validator"]
    Cap -->|Capacity Approval| Guard
    
    Guard -->|Authorized Target Replicas| Exec
    Exec -->|patch_namespaced_deployment_scale| K8sCluster
    
    PRAH -->|Decision Trace| Logger["Decision Logger"]
    Guard -->|Guardrail Outcome| Logger
    Exec -->|Rollout Duration & Success| Logger
    
    Logger -->|decisions.jsonl| Storage[("Disk Storage / JSONL")]
    Storage -->|Queried Records| ExportEngine["Export Engine"]
    ExportEngine -->|RFC 4180 CSV / JSON| Downloader["Operator / Dashboard"]
```

---

### 4.4 Scaling-Decision Flowchart (PRAH Pipeline)
This detailed flowchart illustrates the exact sequence of logical checks executed during every 10-second reconciliation cycle:

```mermaid
flowchart TD
    Start(["Start Evaluation Cycle (t=10s)"]) --> CheckK8s{"Is Kubernetes Workload Connected?"}
    CheckK8s -- No --> FallbackK8s["Emit HOLD Decision<br/>(FALLBACK_K8S_DISCONNECTED)"] --> EndCycle
    CheckK8s -- Yes --> IngestMetrics["Ingest CPU, Memory & RPS Telemetry"]
    
    IngestMetrics --> CheckStaleness{"Are all referenced metrics<br/>fresh and usable?"}
    CheckStaleness -- No, Complete Outage --> FallbackTel["Emit HOLD Decision<br/>(FALLBACK_TELEMETRY_INVALID)"] --> EndCycle
    CheckStaleness -- Yes or Partial --> EvaluateRules["Evaluate all Policy Rules against Observations"]
    
    EvaluateRules --> MatchCheck{"Did any rule breach threshold<br/>for duration_seconds?"}
    MatchCheck -- No --> HoldNominal["Emit HOLD Decision<br/>(Workload Operating Nominally)"] --> EndCycle
    MatchCheck -- Yes --> FilterProposals["Collect Competing Proposals"]
    
    FilterProposals --> ScaleInCheck{"Are any proposals SCALE_IN?"}
    ScaleInCheck -- Yes --> ConsensusCheck{"Do all enabled SCALE_IN rules agree?<br/>(require_scale_in_consensus)"}
    ConsensusCheck -- No --> VetoConsensus["Veto SCALE_IN proposals<br/>(SCALE_IN_CONSENSUS_VETO)"] --> CheckRemaining
    ConsensusCheck -- Yes --> CheckRemaining{"Any remaining proposals?"}
    ScaleInCheck -- No --> CheckRemaining
    
    CheckRemaining -- No --> HoldNominal
    CheckRemaining -- Yes --> PrioritySort["Sort Proposals by Priority Descending"]
    
    PrioritySort --> TieCheck{"Is there a conflict at top priority?"}
    TieCheck -- Yes --> AvailFirst{"Does conflict involve SCALE_OUT vs SCALE_IN?"}
    AvailFirst -- Yes --> OutWins["Availability-First Rule: SCALE_OUT Wins!"] --> SelectWinner
    AvailFirst -- No --> PickDelta["Pick Largest Delta for Scale-Out / Conservative for Scale-In"] --> SelectWinner
    TieCheck -- No --> SingleTop["Select Highest Priority Rule"] --> SelectWinner
    
    SelectWinner["Winning Proposal Selected"] --> ThrashCheck{"Is Action SCALE_IN?"}
    ThrashCheck -- Yes --> ProjectLoad{"Calculate Projected Load on Reduced Replicas:<br/>Load_curr * (R_curr / R_target)"}
    ProjectLoad -- Breaches Scale-Out Threshold --> VetoThrash["Emit HOLD Decision<br/>(ANTI_THRASHING_VETO)"] --> EndCycle
    ProjectLoad -- Safe --> FlipCheck
    ThrashCheck -- No --> FlipCheck
    
    FlipCheck{"Is action flipping direction after opposite action?<br/>(e.g., SCALE_IN after SCALE_OUT)"}
    FlipCheck -- Yes --> TemporalDelay{"Has min_direction_flip_delay_seconds (30s) elapsed?"}
    TemporalDelay -- No --> VetoDelay["Emit HOLD Decision<br/>(HYSTERESIS_FLAP_DELAY)"] --> EndCycle
    TemporalDelay -- Yes --> DeadbandCheck{"Is metric inside 5% Hysteresis Deadband?<br/>(Threshold * [1 - 0.05])"}
    DeadbandCheck -- Yes --> VetoDeadband["Emit HOLD Decision<br/>(HYSTERESIS_DEADBAND)"] --> EndCycle
    DeadbandCheck -- No --> CooldownCheck
    FlipCheck -- No --> CooldownCheck
    
    CooldownCheck{"Is direction-specific cooldown active?<br/>(Scale-Out: 45s/60s, Scale-In: 60s)"}
    CooldownCheck -- Yes --> VetoCooldown["Emit HOLD Decision<br/>(COOLDOWN_ACTIVE)"] --> EndCycle
    CooldownCheck -- No --> GuardrailValidation["Pass to Guardrail Engine"]
    
    GuardrailValidation --> RedundantCheck{"Does Target == Current Replicas?"}
    RedundantCheck -- Yes --> HoldRedundant["Emit HOLD (Redundant Action)"] --> EndCycle
    RedundantCheck -- No --> ClampLimits["Clamp Step Size (Max +2 / -1)<br/>Clamp Boundaries (Min 2 / Max 10)"]
    
    ClampLimits --> HPAConflict{"Is competing native HPA present?<br/>(and not in Shadow Mode)"}
    HPAConflict -- Yes --> RejectHPA["Reject Action<br/>(HPA Ownership Conflict)"] --> EndCycle
    HPAConflict -- No --> CapacityCheck{"Is Action SCALE_OUT?"}
    
    CapacityCheck -- Yes --> EvalNodes{"Do eligible nodes have sufficient<br/>unreserved allocatable CPU & Memory?"}
    EvalNodes -- No --> RejectCapacity["Reject Action<br/>(INSUFFICIENT_CPU / INSUFFICIENT_MEMORY)"] --> EndCycle
    EvalNodes -- Yes --> ModeCheck
    CapacityCheck -- No --> ModeCheck
    
    ModeCheck{"Execution Mode?"}
    ModeCheck -- DRY_RUN --> SimulateExecution["Simulate Scaling in Logs & Audit Record"] --> LogDecision
    ModeCheck -- LIVE --> ExecutePatch["Apply patch_namespaced_deployment_scale<br/>Wait for Rollout Convergence (15s)"] --> LogDecision
    
    LogDecision["Write Atomic Trace to logs/decisions.jsonl<br/>Update In-Memory History Cache"]
    EndCycle(["End Reconciliation Cycle"])
```

---

### 4.5 Replay & Policy Comparison Architecture
This diagram illustrates how the `ReplayEngine` ingests authentic recorded telemetry and achieves strict cluster isolation:

```mermaid
flowchart TD
    subgraph DataProvenance["Authentic Data Ingestion (Zero Mocking)"]
        RawFiles["Recorded Experimental Sessions<br/>(experimental_evaluation/raw/*.json)"]
        RawFiles -->|Ingests Samples & Events| Parser["Dataset Parser"]
    end

    subgraph IsolationTripwire["Strict Cluster Isolation Boundary"]
        Parser --> VirtualState["In-Memory WorkloadState<br/>(virtual_replicas, initial_replicas)"]
        VirtualState -.->|TRIPWIRE: Calls to KubernetesExecutor.execute_scaling FORBIDDEN| K8sBlock["[MUTATION BLOCKED]"]
    end

    subgraph PRAHReplayExecution["Deterministic Replay Execution Core"]
        VirtualState --> FrameIterator["Chronological Frame Iterator<br/>(Frame 0 to N)"]
        FrameIterator --> ReplayPRAH["PRAH Decision Controller (Replay Mode)"]
        
        subgraph WhatIfEngine["Counterfactual Simulation ('What-If')"]
            BaselinePass["Pass A: Baseline Policies (scaling-policies.yaml)"]
            CandidatePass["Pass B: Candidate Policies (Browser Candidate YAML)"]
        end
        
        ReplayPRAH --> BaselinePass
        ReplayPRAH --> CandidatePass
    end

    subgraph ReplayOutputs["Analysis & Verification Outputs"]
        BaselinePass --> DivergenceDetector["Divergence Detector<br/>(Replay vs Historical Cluster Events)"]
        CandidatePass --> VerdictCalc["Comparative Verdict Calculator<br/>(MORE_RESPONSIVE / MORE_CONSERVATIVE)"]
        
        DivergenceDetector --> ReplayUI["Dashboard Replay Panel (/replay)<br/>(VCR Controls, Frame Slider, Gauges)"]
        VerdictCalc --> ComparisonTable["Side-by-Side Differences Table<br/>(Deltas, Divergent Frames, Rationale)"]
        
        ReplayUI --> CSVExport["ExportEngine (CSV / JSON)"]
        ComparisonTable --> CSVExport
    end
```

---

### 4.6 Frontend-to-Backend Architecture
This diagram maps browser templates and JavaScript handlers to Flask REST API routes and backend services:

```mermaid
flowchart LR
    subgraph BrowserUI["Browser Presentation Tier (dashboard/templates/*.html)"]
        OverviewHTML["overview.html<br/>(Summary Cards & Pod Table)"]
        WorkloadsHTML["workloads.html<br/>(Guarded Manual Scale Form)"]
        TelemetryHTML["telemetry.html<br/>(Metric Gauges & Scrape Targets)"]
        PoliciesHTML["policies.html<br/>(Rule Table & Policy Editor Form)"]
        DecisionsHTML["decisions.html<br/>(Timeline & Arbitration Trace)"]
        HistoryHTML["history.html<br/>(Filter Strip & Trace Modal)"]
        ReplayHTML["replay.html<br/>(VCR Controls & What-If Panel)"]
        HealthHTML["system_health.html<br/>(Diagnostics Cards)"]
    end

    subgraph DashboardJS["Frontend Controller (static/js/dashboard.js)"]
        Poller["5-Second Poller & Manual Refresh"]
        TraceModalJS["Decision Trace Deep-Dive Inspector"]
        ReplayController["Replay VCR & Progress Controller"]
        PolicyManager["Policy Create/Edit/Delete Handlers"]
    end

    subgraph FlaskBackend["Backend REST API (dashboard/app.py)"]
        RouteStatus["GET /api/status<br/>GET /healthz, /readyz"]
        RouteMetrics["GET /api/metrics<br/>POST /api/telemetry/refresh"]
        RoutePolicies["GET /api/policies<br/>POST, PUT, DELETE /api/policies"]
        RouteDecisions["GET /api/decisions<br/>GET /api/decisions/<id><br/>POST /api/evaluate"]
        RouteHistory["GET /api/history"]
        RouteReplay["GET /api/replay/sessions<br/>POST /api/replay/load<br/>POST /api/replay/step, /run, /jump<br/>POST /api/replay/compare"]
        RouteExports["GET /api/export/decisions<br/>GET /api/export/replay/<id><br/>POST /api/export/comparison"]
        RouteControls["POST /api/controls/live-execution<br/>POST /api/controls/reset-cooldown"]
    end

    subgraph BackendCore["Controller Core Tier (controller/*.py)"]
        MainController["AutoscalingController"]
        PRAHController["DecisionController"]
        PolicyEngineCore["PolicyEngine"]
        ReplayCore["ReplayEngine"]
        ExportCore["ExportEngine"]
    end

    %% Connections
    BrowserUI --> DashboardJS
    DashboardJS --> FlaskBackend
    FlaskBackend --> BackendCore
```


---

# PART 5 — HOW KUBEPILOT ACTUALLY WORKS

This section walks through the complete, end-to-end execution mechanism of KubePilot during normal operations. The reconciliation cycle operates continuously every 10 seconds.

---

### 5.1 The Complete 14-Step Operating Cycle

```
[Workload Running in K8s] ──(1)──> [Prometheus Scrapes Metrics] ──(2)──> [KubePilot Queries PromQL]
                                                                                │ (3)
[Cluster Patched / Converged] <──(11)── [Executor Authorization] <──(8-10)── [PRAH Arbitration]
            │ (12)                                                              │ (4-7)
            ▼                                                                   ▼
[Rollout Verified & Latency] ────(13)────> [Structured Trace Logged] ────(14)───> [Dashboard Updates]
```

#### Step 1: Workload Execution & Metrics Exposition
The target workload (`deployment.apps/sample-web-app` in namespace `autoscaling-demo`) runs between 2 and 10 container replicas. Each pod exposes an internal HTTP `/metrics` endpoint on port 8080 instrumented with `prometheus_client`. Simultaneously, the Kubernetes node's cAdvisor daemon collects container-level resource statistics (CPU seconds, memory working set bytes).

#### Step 2: Prometheus Telemetry Scrape Engine
The Prometheus server (deployed in the `monitoring` namespace) scrapes:
- cAdvisor metrics on node port 443 every 5 seconds.
- Pod metrics on port 8080 every 5 seconds via Kubernetes pod annotations (`prometheus.io/scrape: "true"`).

#### Step 3: Telemetry Query & Quality Assessment
At the beginning of each 10-second evaluation interval (`EVALUATION_INTERVAL_SECONDS: 10.0`), `AutoscalingController` invokes `PrometheusTelemetryProvider.get_all_metrics()`.
- Executes 3 parallel PromQL queries with an HTTP timeout of 1.5 seconds (`METRIC_TIMEOUT_SECONDS: 1.5`).
- Evaluates the sample timestamp against `metric_staleness_seconds: 60.0`.
- Categorizes each signal into `MetricStatus.VALID`, `DEGRADED`, `STALE`, or `MISSING`.
- If an individual metric query fails or is empty, it is marked `MISSING`. If all referenced metrics across all enabled rules are invalid, the controller immediately branches to a fail-safe `HOLD` (`FALLBACK_TELEMETRY_INVALID`).

#### Step 4: Workload State Query
`KubernetesExecutor.get_workload_state()` calls `AppsV1Api.read_namespaced_deployment("sample-web-app", "autoscaling-demo")`.
- Captures `desired_replicas`, `current_replicas`, `ready_replicas`, and `unavailable_replicas`.
- Calls `CoreV1Api.list_namespaced_pod(label_selector="app=sample-web-app")` to inventory pod IPs, phases, restart counts, and node placements.
- **Fail-Safe Gate:** If the Kubernetes API server is unreachable, `connected` is set to `False`. The controller immediately halts all scaling decisions and issues a fail-safe `HOLD` (`FALLBACK_K8S_DISCONNECTED`).

#### Step 5: Declarative Policy Condition Evaluation
`PolicyEngine.evaluate()` iterates over all enabled rules in `scaling-policies.yaml`.
- For each rule, compares the observed metric value against `rule.threshold` using explicit Python comparison operators (`>`, `>=`, `<`, `<=`, `==`, `!=`).
- **Duration Gating:** Evaluates `duration_seconds`. If a condition breaches for the first time, `_breach_timestamps[rule.id]` records the start time. The rule will only evaluate `matched=True` once:
  $$\Delta t = t_{now} - t_{breach\_start} \ge rule.duration\_seconds$$
- Emits a `PolicyEvaluationResult` for every rule, documenting whether it matched, whether it was evaluable, the observed value, and the evaluation rationale.

#### Step 6: Scale-In Veto & Consensus Gating
Before entering arbitration, all proposals requesting `SCALE_IN` undergo two safety checks:
1. *Degraded Signal Check:* If any metric referenced by an enabled scale-in rule is `DEGRADED` or `MISSING`, scale-in is vetoed immediately (`SCALE_IN_VETO`).
2. *Consensus Enforcement:* If `require_scale_in_consensus: true`, all enabled scale-in rules must match their conditions simultaneously. If CPU is at 20% (breaching `CPU_LOW_LOAD`), but Memory is at 60% (nominal, failing `MEM_LOW_USAGE`), the scale-in proposal is vetoed with reason code `SCALE_IN_CONSENSUS_VETO`.

#### Step 7: PRAH Multi-Policy Arbitration
`DecisionController.compute_decision()` gathers all surviving proposals:
- If no rules matched, emits `action="HOLD"` citing nominal workload operations.
- If multiple rules matched, sorts them by `priority` descending.
- **Availability-First Tie-Breaking:** If a `SCALE_OUT` proposal and a `SCALE_IN` proposal share the same winning priority, `SCALE_OUT` wins automatically to preserve service availability.
- Unselected rules receive rejection reason codes (`LOWER_PRIORITY`, `ARBITRATION_TIE_BREAKER`).

#### Step 8: Anti-Thrashing Projected Load Verification
For approved `SCALE_IN` proposals, KubePilot projects the anticipated load on the reduced replica count:
$$\text{ProjectedMetric} = \text{ObservedMetric} \times \left(\frac{\text{CurrentReplicas}}{\text{CurrentReplicas} + \text{ReplicaDelta}}\right)$$
If scaling down from 3 replicas to 2 ($ratio = \frac{3}{2} = 1.5$) would cause CPU (currently at 22%) to jump to $22 \times 1.5 = 33\%$—breaching a hypothetical threshold—or if it would cause any enabled Scale-Out rule to breach, the scale-in is held with code `ANTI_THRASHING_VETO`.

#### Step 9: Hysteresis Deadband & Direction-Flip Delays
If the proposed action reverses the direction of the previous scaling action (e.g., `SCALE_IN` following `SCALE_OUT`):
1. *Temporal Delay:* Enforces a minimum delay of 30.0 seconds (`min_direction_flip_delay_seconds: 30.0`). If $\Delta t < 30.0\text{s}$, the action is held with code `HYSTERESIS_FLAP_DELAY`.
2. *5% Metric Deadband:* The observed metric must drop strictly below the 5% hysteresis boundary:
   $$\text{Boundary} = \text{Threshold} \times \left(1 - \frac{5.0}{100}\right) = \text{Threshold} \times 0.95$$
   If the metric is within the 5% deadband, the action is held with code `HYSTERESIS_DEADBAND`.

#### Step 10: Asymmetric Directional Cooldown Check
The controller checks whether the workload is inside a cooldown window:
- For `SCALE_OUT`: Checks time elapsed since last scale-out against rule cooldown (45s for critical spikes, 60s standard).
- For `SCALE_IN`: Checks time elapsed since last scale-in against scale-in cooldown (60s), AND checks time elapsed since last scale-out against the post-scale-out stabilization window (60s).
- If cooldown is active, emits `action="HOLD"` with code `COOLDOWN_ACTIVE` and displays exact remaining seconds.

#### Step 11: Guardrail Validation, HPA Conflict & Capacity Check
The approved decision passes to `StrategyCoordinator.coordinate_and_execute()`:
1. *HPA Conflict Check:* Inspects namespace for competing `HorizontalPodAutoscaler` objects targeting `sample-web-app`. In Active Mode, if an HPA is found, the action is rejected immediately.
2. *Guardrails:* Clamps scale-out delta to $+2$ (`max_scale_step_up: 2`), scale-in delta to $-1$ (`max_scale_step_down: 1`), and enforces bounds $[2, 10]$ (`min_replicas: 2`, `max_replicas: 10`).
3. *Capacity Validation:* For scale-out actions, `CapacityValidator` queries cluster nodes to confirm that unreserved allocatable CPU and memory can accommodate $+2$ pods without causing scheduling deadlocks.

#### Step 12: Execution Mode Branching & Kubernetes Mutation
- **If `DRY_RUN=True` or `ENABLE_LIVE_EXECUTION=False`:**  
  The controller logs `[DRY-RUN] Simulating scaling autoscaling-demo/sample-web-app from 2 to 4 (Action: SCALE_OUT)`. Zero mutations are sent to Kubernetes. Replicas remain unchanged.
- **If `LIVE_EXECUTION=True`:**  
  `KubernetesExecutor.execute_scaling()` sends a JSON merge patch to the Kubernetes API server:
  ```json
  {"spec": {"replicas": 4}}
  ```
  against endpoint `/apis/apps/v1/namespaces/autoscaling-demo/deployments/sample-web-app/scale`.

#### Step 13: Rollout Verification & State Confirmation
The executor does not return success upon receiving the HTTP 200 patch response. It enters a polling loop:
- Re-reads deployment status every 1.0 second.
- Verifies that `deployment.status.ready_replicas == target_replicas`.
- Records total execution duration in milliseconds (`execution_duration_ms`).
- If `verification_timeout_seconds: 15.0` expires before convergence, logs a timeout warning, but records `patch_applied=True` so that cooldown timers arm correctly to prevent duplicate scaling.

#### Step 14: Atomic Audit Logging & Dashboard Broadcast
1. `DecisionLogger.log_decision()` writes the full structured trace to `logs/decisions.jsonl`.
2. Updates in-memory sliding window cache.
3. Controller loop updates Prometheus exposition metrics (`/metrics`).
4. Dashboard browser clients polling `/api/decisions` and `/api/history` receive the fresh decision, update the timeline ribbon, and update real-time telemetry gauges.

---

# PART 6 — PRAH AND POLICY ARBITRATION

**PRAH** stands for **Priority-based Rule Arbitration with Hysteresis**. It is the central mathematical and decision-making algorithm of KubePilot.

---

### 6.1 Why is PRAH Necessary?
In production Kubernetes environments, multiple metrics fluctuate simultaneously. A system monitoring CPU, memory, and HTTP traffic will encounter frequent states where:
- Rule A suggests scaling out by $+2$ replicas (CPU is at 92%).
- Rule B suggests scaling out by $+1$ replica (RPS is at 160).
- Rule C suggests scaling in by $-1$ replica (Memory is low at 24%).

Without deterministic arbitration, an autoscaler will either thrash, apply the last evaluated rule, or execute an un-auditable average. PRAH provides a mathematically sound, completely predictable arbitration hierarchy.

---

### 6.2 Priority Hierarchy and Sorting
Every policy rule in KubePilot carries an integer `priority` attribute (from 1 to 100, where higher numbers represent higher urgency).

The six active policies configured in `policies/scaling-policies.yaml` establish the following strict hierarchy:

| Priority | Policy ID | Policy Name | Trigger Condition | Duration | Proposed Action | Replica Delta | Cooldown |
| :---: | :--- | :--- | :---: | :---: | :---: | :---: | :---: |
| **100** | `CPU_CRITICAL_SPIKE` | Critical CPU Spike Scale-Out | CPU $\ge 90.0\%$ | 0s | `SCALE_OUT` | $+2$ | 45s |
| **80** | `CPU_HIGH_LOAD` | High CPU Load Scale-Out | CPU $> 75.0\%$ | 5s | `SCALE_OUT` | $+1$ | 60s |
| **70** | `MEM_HIGH_USAGE` | High Memory Utilization Scale-Out | Memory $> 80.0\%$ | 5s | `SCALE_OUT` | $+1$ | 60s |
| **60** | `RPS_HIGH_TRAFFIC` | High HTTP Request Rate Scale-Out | RPS $> 150.0$ | 0s | `SCALE_OUT` | $+1$ | 60s |
| **40** | `CPU_LOW_LOAD` | Low CPU Load Scale-In | CPU $< 25.0\%$ | 5s | `SCALE_IN` | $-1$ | 60s |
| **30** | `MEM_LOW_USAGE` | Low Memory Utilization Scale-In | Memory $< 30.0\%$ | 5s | `SCALE_IN` | $-1$ | 60s |

---

### 6.3 Deterministic Tie-Breaking Rules
When multiple rules trigger in the same cycle, PRAH sorts them by `priority` descending.
1. **Single Top Candidate:** If exactly one rule has the highest priority, it is selected immediately.
2. **Equal Priority Conflict (Availability-First):** If competing rules share the same priority:
   - If one is `SCALE_OUT` and another is `SCALE_IN`, **`SCALE_OUT` strictly wins**. In cloud computing, an unnecessary scale-out temporarily increases compute cost, whereas a failed scale-out drops user traffic and violates SLAs.
   - If multiple candidates are `SCALE_OUT`: The candidate requesting the largest positive delta (`max(replica_delta)`) wins. Ties are broken deterministically by alphabetical `policy_id`.
   - If multiple candidates are `SCALE_IN`: The candidate requesting the most conservative delta (`max(replica_delta)`, closest to 0, e.g., $-1$ over $-2$) wins. Ties are broken deterministically by alphabetical `policy_id`.

---

### 6.4 Mathematical Hysteresis Deadband Calculation
To prevent rapid oscillation across threshold boundaries, KubePilot implements a 5.0% hysteresis deadband (`hysteresis_band_percent: 5.0`).

When an action flips direction (e.g., proposing `SCALE_IN` when the previous action was `SCALE_OUT`):
- For `SCALE_IN`, the metric must drop strictly below:
  $$\text{EffectiveBoundary} = \text{Threshold} \times \left(1.0 - \frac{\text{HysteresisBandPercent}}{100.0}\right)$$
  For `CPU_LOW_LOAD` (Threshold = 25.0%):
  $$\text{EffectiveBoundary} = 25.0 \times (1.0 - 0.05) = 23.75\%$$
  If observed CPU is 24.5%, the policy condition ($24.5\% < 25.0\%$) matches, but PRAH detects that it is inside the hysteresis deadband ($24.5\% \ge 23.75\%$). The action is converted to `HOLD` with rejection code `HYSTERESIS_DEADBAND`.

- For `SCALE_OUT`, when reversing from a prior `SCALE_IN`:
  $$\text{EffectiveBoundary} = \text{Threshold} \times \left(1.0 + \frac{\text{HysteresisBandPercent}}{100.0}\right)$$
  For `CPU_HIGH_LOAD` (Threshold = 75.0%):
  $$\text{EffectiveBoundary} = 75.0 \times (1.0 + 0.05) = 78.75\%$$
  Observed CPU must rise strictly above 78.75% to trigger scale-out immediately following a scale-in.

---

### 6.5 Direction-Flip Delay & Anti-Thrashing Load Projection
1. **Direction-Flip Delay:** Even if a metric clears the hysteresis deadband, if the previous action occurred within 30 seconds (`min_direction_flip_delay_seconds: 30.0`), the action is held with code `HYSTERESIS_FLAP_DELAY`.
2. **Anti-Thrashing Load Projection:** Before scaling in, KubePilot calculates the projected load on target replicas:
   $$\text{ProjectedLoad} = \text{ObservedLoad} \times \left(\frac{R_{current}}{R_{target}}\right)$$
   *Concrete Scenario:*
   - Current replicas: 2. Scale-in delta: $-1$. Target replicas: 1.
   - Observed CPU: 20.0%.
   - Projected CPU on 1 replica: $20.0\% \times \frac{2}{1} = 40.0\%$.
   - Scale-out threshold for `CPU_HIGH_LOAD` is 75.0%. Here, $40.0\% < 75.0\%$, so load projection passes.
   - If observed CPU had been 52.0% on 3 replicas scaling to 2: $52.0\% \times \frac{3}{2} = 78.0\%$. Since $78.0\% > 75.0\%$, scaling down would immediately trigger an emergency scale-out on the next cycle! PRAH catches this and vetoes scale-in with code `ANTI_THRASHING_VETO`.

---

### 6.6 Standardized Rejection Reason Codes
Every rejected policy evaluation is tagged with an explicit, machine-readable reason code:

| Rejection Code | Trigger Condition | Explanation |
| :--- | :--- | :--- |
| `CONDITION_NOT_MET` | Metric did not cross threshold | Observed value does not satisfy operator (e.g., $65.2\% > 75.0\%$ is False). |
| `DURATION_NOT_MET` | Breach duration $< duration\_seconds$ | Condition breached, but duration requirement (5s) not yet satisfied. |
| `TELEMETRY_DEGRADED` | Metric sample degraded or missing | Metric provider returned degraded or stale sample; policy cannot be evaluated safely. |
| `SCALE_IN_VETO` | Degraded metric blocks scale-in | Scale-in rule matched, but another scale-in metric is degraded; safety veto applied. |
| `SCALE_IN_CONSENSUS_VETO` | Scale-in consensus not reached | Not all enabled scale-in rules agreed (e.g., CPU is low, but Memory is not low). |
| `LOWER_PRIORITY` | Beaten by higher-priority rule | Rule matched, but another rule with higher priority won the arbitration. |
| `ARBITRATION_TIE_BREAKER` | Lost equal-priority tie-break | Lost tie-break to an equal-priority rule via Availability-First or Delta rules. |
| `ANTI_THRASHING_VETO` | Projected load causes immediate breach | Scaling in would cause projected load on reduced replicas to trigger scale-out. |
| `HYSTERESIS_FLAP_DELAY` | Direction flip within 30s | Action reverses direction within 30s of previous action; held to prevent flapping. |
| `HYSTERESIS_DEADBAND` | Metric inside 5% deadband | Reversing metric has not crossed the 5% hysteresis boundary beyond threshold. |
| `COOLDOWN_ACTIVE` | Cooldown timer currently running | Cooldown period has not elapsed since previous scaling execution. |

---

### 6.7 Concrete Walkthrough: Real Repository Scenario
Let us walk through an actual scenario from benchmark trial `phase6_spike_p1_KubePilot.json` (Frame 19, $t = 19.01\text{s}$):
- **Current Workload State:** Deployment `sample-web-app` at 2 replicas. Cooldown inactive. Last action: None.
- **Observed Telemetry Vector:**
  - `cpu_utilization_percent`: 18.4% (Status: `VALID`, Freshness: 1.2s)
  - `memory_utilization_percent`: 42.1% (Status: `VALID`, Freshness: 1.2s)
  - `http_requests_per_second`: 184.6 req/s (Status: `VALID`, Freshness: 0.8s)
- **Policy Engine Evaluations:**
  1. `CPU_CRITICAL_SPIKE` (Priority 100): $18.4\% \ge 90.0\%$ $\to$ **False** (`CONDITION_NOT_MET`).
  2. `CPU_HIGH_LOAD` (Priority 80): $18.4\% > 75.0\%$ $\to$ **False** (`CONDITION_NOT_MET`).
  3. `MEM_HIGH_USAGE` (Priority 70): $42.1\% > 80.0\%$ $\to$ **False** (`CONDITION_NOT_MET`).
  4. `RPS_HIGH_TRAFFIC` (Priority 60): $184.6 > 150.0$ $\to$ **True** (`matched=True`, `duration_seconds=0` satisfied!).
  5. `CPU_LOW_LOAD` (Priority 40): $18.4\% < 25.0\%$ $\to$ **True** (`matched=True`, duration satisfied!).
  6. `MEM_LOW_USAGE` (Priority 30): $42.1\% < 30.0\%$ $\to$ **False** (`CONDITION_NOT_MET`).
- **PRAH Arbitration:**
  - Scale-in rule `CPU_LOW_LOAD` matched, BUT `MEM_LOW_USAGE` failed! `require_scale_in_consensus: true` triggers: `CPU_LOW_LOAD` is vetoed (`SCALE_IN_CONSENSUS_VETO`).
  - Surviving proposal: `RPS_HIGH_TRAFFIC` (Priority 60, Action `SCALE_OUT`, Delta $+1$).
  - Priority check: 60 is top priority.
  - Hysteresis check: No previous action; passed.
  - Cooldown check: Cooldown inactive; passed.
  - Guardrail check: $2 + 1 = 3$ replicas. Within bounds $[2, 10]$ and step limit $\le +2$; approved.
  - Capacity check: Node allocatable resources sufficient for 1 additional pod; approved.
- **Outcome:** Decision emitted: `SCALE_OUT` from 2 to 3 replicas via `High HTTP Request Rate Scale-Out` (Priority 60). Trace logged to `logs/decisions.jsonl`.

---

# PART 7 — APPLICATION FLOW AND USER WORKFLOW

KubePilot provides a comprehensive 8-page responsive web dashboard served by Flask on port 5000 (or NodePort 30500 on Minikube).

---

### 7.1 Page Catalog & Application Flow

```
[Overview (/overview)] ───┬───> [Workloads (/workloads)] ───> Guarded Scale
                          ├───> [Telemetry (/telemetry)] ───> Refresh Queries
                          ├───> [Scaling Policies (/policies)] ───> YAML Editor
                          ├───> [Decision Engine (/decisions)] ───> Trigger Evaluation / Toggle Live
                          ├───> [Execution History (/history)] ───> Trace Inspector Modal / Exports
                          ├───> [Replay & Evaluation (/replay)] ───> VCR Playback / What-If Comparison
                          └───> [System Health (/system-health)] ───> Integration Diagnostics
```

#### Page 1: Overview (`/overview` or `/`)
- **Navigation Path:** Top navigation brand or "Overview" link (`⌂`).
- **Purpose:** Executive operations summary providing an at-a-glance view of cluster health, target workload replicas, telemetry signals, and recent scaling activity.
- **Displayed Information:** Cluster status card, Workload health card, Desired vs. Ready replicas, Runtime pod inventory table, Telemetry summary list (CPU, Memory), and Recent scaling decisions table.
- **Data Origin:** `GET /api/status`, `GET /api/metrics`, `GET /api/decisions`, `GET /api/workloads`.
- **User Actions:** Clickable links to deep dive into `/workloads`, `/telemetry`, `/system-health`, or `/history`.
- **Operational Importance:** Primary monitoring screen for DevOps shifts.

#### Page 2: Workloads (`/workloads`)
- **Navigation Path:** Navigation link "Workloads" (`▦`).
- **Purpose:** Detailed runtime inventory of the target Kubernetes Deployment and individual pod replicas, plus administrative guarded scaling controls.
- **Displayed Information:** Target workload metadata (`namespace: autoscaling-demo`, `name: sample-web-app`), replica metric cards (Desired, Observed, Ready, Unavailable), and Pod Table (Pod name, Phase, Readiness, Restarts, Node).
- **Guarded Manual Operation Panel:** Form allowing operators to manually scale the deployment (`#manual-target-replicas` input, `#btn-manual-scale` button). Requests pass through controller guardrails and require verified Kubernetes connectivity.
- **Data Origin:** `GET /api/workloads`, `POST /api/workloads/scale`.
- **User Actions:** Enter target replicas (1–10) and submit guarded scale; table automatically refreshes upon rollout convergence.

#### Page 3: Telemetry Processing & Metrics (`/telemetry`)
- **Navigation Path:** Navigation link "Telemetry" (`⌁`).
- **Purpose:** Real-time signal quality monitoring, staleness detection, and Prometheus query diagnostics.
- **Displayed Information:** Telemetry processing cards for CPU Utilization, Memory Utilization, and HTTP Request Rate. Each card displays observed value, unit, status tag (`VALID`, `DEGRADED`, `STALE`, `MISSING`), visual animated meter fill bar, signal age/freshness, and underlying PromQL query string.
- **Scrape Targets Inventory:** Table of active Prometheus scrape targets (`kubernetes-cadvisor`, `kubernetes-pods`), endpoint URLs, and health state.
- **User Actions:** Click `↻ Query Prometheus` (`#btn-refresh-telemetry`) to force an immediate query refresh.

#### Page 4: Scaling Policies (`/policies`)
- **Navigation Path:** Navigation link "Scaling Policies" (`◌`).
- **Purpose:** Review active declarative scaling rules, inspect live evaluation status, and dynamically create, edit, enable/disable, or delete rules.
- **Displayed Information:** Configured Policy Rules Table displaying rule ID, name, priority, metric, condition, action, delta, cooldown, and live evaluation status badge (`Breached & Duration Met`, `Breached (Pending Duration)`, or `Nominal`).
- **Policy Editor Form:** Form with validated inputs for ID, Name, Metric, Operator, Threshold, Priority, Action, Delta, Duration, Cooldown, Description, and Enabled checkbox.
- **Data Origin:** `GET /api/policies`, `POST /api/policies`, `PUT /api/policies/<id>`, `DELETE /api/policies/<id>`, `PATCH /api/policies/<id>/enabled`.
- **User Actions:** Edit existing rule in-place, create new rule, toggle rule enablement, or delete rule with confirmation.

#### Page 5: Decision Engine (`/decisions`)
- **Navigation Path:** Navigation link "Decision Engine" (`↯`).
- **Purpose:** Transparent operational window into the PRAH decision cycle, showing real-time arbitration output and guardrail evaluation.
- **Displayed Information:** Cooldown status pill (`#cooldown-indicator`), Action badge (`SCALE_OUT`, `SCALE_IN`, `HOLD`), 5-step Decision Timeline (`Telemetry received` $\to$ `Policies evaluated` $\to$ `Proposals arbitrated` $\to$ `Guardrails checked` $\to$ `Execution verified`), Decision summary grid, Evaluated proposals table, and `🔍 Inspect full trace` button.
- **Operator Controls:** `Run evaluation cycle` (`#btn-eval`), `Enable live execution` (`#btn-toggle-live`), and `Reset cooldown` (`#btn-reset-cooldown`).
- **Data Origin:** `GET /api/decisions`, `POST /api/evaluate`, `POST /api/controls/live-execution`, `POST /api/controls/reset-cooldown`.

#### Page 6: Execution History & Decision Traces (`/history`)
- **Navigation Path:** Navigation link "Execution History" (`≡`).
- **Purpose:** Permanent, forensic audit trail of all historical autoscaling cycles with client-side filtering, timeline ribbon, deep-dive trace inspection, and export triggers.
- **Displayed Information:** Recent Decision Timeline ribbon (clickable status pills), Filter strip (Action, Status, Source, Search), and Execution History Table (Timestamp, Trace ID, Action, Replicas, Source, Selected Policy, Guardrail, Verification, Inspect button).
- **Export Controls:** One-click `⬇ Export JSON` and `⬇ Export CSV` download buttons.
- **Trace Inspector Modal (`#decision-trace-modal`):** Full-screen modal displaying metadata grid, selected policy box, telemetry snapshot table, evaluated rules table with rejection reasons, and guardrail check details.
- **Data Origin:** `GET /api/history`, `GET /api/decisions/<id>`, `GET /api/export/decisions`.

#### Page 7: Replay & Evaluation (`/replay`)
- **Navigation Path:** Navigation link "Replay & Evaluation" (`↺`).
- **Purpose:** Deterministic replay of authentic recorded telemetry datasets and side-by-side counterfactual policy evaluation ("What-If" analysis) with strict cluster isolation.
- **Displayed Information:** Dataset selection dropdown, dataset metadata summary box, VCR playback controls (`Step 1 Frame`, `Run All Frames`, `Reset`, `Jump Slider`), virtual workload replica gauge, frame telemetry gauges, active replay decision trace card, and divergence audit table.
- **Policy Comparison Panel:** Candidate Policy YAML textarea, `Load Baseline as Candidate Template` button, `Compare Against Baseline` button, Comparative Verdict banner, deltas summary grid, and side-by-side divergent frames table.
- **Data Origin:** `GET /api/replay/sessions`, `POST /api/replay/load`, `POST /api/replay/step`, `POST /api/replay/run`, `POST /api/replay/jump`, `POST /api/replay/compare`, `/api/export/replay/<id>`, `/api/export/comparison`.

#### Page 8: System Health & Diagnostics (`/system-health`)
- **Navigation Path:** Navigation link "System Health" (`◉`).
- **Purpose:** Independent health verification separating application dashboard availability from external Kubernetes and Prometheus dependencies.
- **Displayed Information:** Dashboard & Control Plane service card (Status: Available, Loaded Policy Rules count, Decision Mode, `/healthz` and `/readyz` probe links), and External Dependencies card (Prometheus Server connection dot and URL, Scrape Targets count and health, Kubernetes API connection dot and version, and `Run Diagnostics Now` button).
- **Data Origin:** `GET /api/status`, `GET /healthz`, `GET /readyz`.

---

### 7.2 Ideal 12-Step End-to-End Operator Workflow

When operating KubePilot during a production shift or demonstration, follow this standardized workflow:

1. **Step 1: Access Control Plane:** Open browser to `http://localhost:5000` (or Minikube NodePort `http://192.168.49.2:30500`).
2. **Step 2: Verify System Health:** Navigate to **System Health** (`/system-health`). Confirm that Prometheus Server is green (`Connected`), scrape targets report healthy (e.g., `3/3 UP`), and Kubernetes API reports green.
3. **Step 3: Inspect Connection Strip:** Check the top bar connection strip across all pages. Ensure target deployment is identified (`autoscaling-demo/sample-web-app`).
4. **Step 4: Check Target Workload State:** Navigate to **Workloads** (`/workloads`). Verify that `sample-web-app` has 2/2 ready replicas and that all pods report Phase `Running`.
5. **Step 5: Inspect Telemetry Signals:** Navigate to **Telemetry** (`/telemetry`). Verify that CPU, Memory, and RPS signals are tagged `VALID` with freshness $< 5.0\text{s}$.
6. **Step 6: Review Active Policy Hierarchy:** Navigate to **Scaling Policies** (`/policies`). Inspect the 6 active rules. Verify priorities, thresholds, and durations.
7. **Step 7: Check Execution Mode & Safety Controls:** Navigate to **Decision Engine** (`/decisions`). Confirm mode is `DRY RUN` (safe preview). Verify cooldown is `Inactive`.
8. **Step 8: Observe Scaling Decision Cycle:** Click `Run evaluation cycle` (`#btn-eval`). Observe the 5-step timeline update. Confirm that proposal arbitration reflects nominal load (`action: HOLD`).
9. **Step 9: Deep-Dive Decision Traces:** Navigate to **Execution History** (`/history`). Click `Inspect` on the latest decision record. Review the evaluated policies table in the modal, noting the rejection codes for unbreached rules.
10. **Step 10: Replay Historical Workload Scenario:** Navigate to **Replay & Evaluation** (`/replay`). Select `phase6_spike_p1_KubePilot.json` from the dropdown and click `Load Dataset`. Click `Step 1 Frame` through Frame 19. Observe the virtual replicas scale from 2 to 3 when HTTP request rate breaches 150 RPS.
11. **Step 11: Execute Counterfactual "What-If" Analysis:** In the Policy Comparison panel, click `Load Baseline as Candidate Template`. Modify `cooldown_seconds: 15` in the textarea. Click `Compare Against Baseline`. Review the comparative verdict (`MORE_RESPONSIVE_SCALE_OUT`) and inspect the side-by-side divergent frames.
12. **Step 12: Export Compliance Evidence:** Click `⬇ Export CSV` on the History page or `⬇ Export CSV` on the Replay page to download RFC 4180-compliant evidence files for auditing.


---

# PART 8 — EXPLAIN EVERY UI ELEMENT

This section provides an exhaustive reference for every visual element, section, card, button, input, dropdown, status badge, table, and modal across the KubePilot dashboard.

---

### 8.1 Shared Shell & Top Navigation Elements (All Pages via `base.html`)

1. **Brand Mark & Header (`.brand`):**
   - *What it displays:* KubePilot logo image (`static/img/logo.png`) and application title ("KubePilot · Autoscaling Control Plane").
   - *Behavior on click:* Navigates directly to the Overview page (`/overview`).
2. **Primary Navigation Links (`.nav-list`):**
   - *What it displays:* 8 navigation items with Unicode icons: Overview (`⌂`), Workloads (`▦`), Telemetry (`⌁`), Scaling Policies (`◌`), Decision Engine (`↯`), Execution History (`≡`), Replay & Evaluation (`↺`), System Health (`◉`).
   - *Behavior on click:* Loads the respective page route. Active page is highlighted with a blue accent border.
3. **Target Workload Context (`#target-context`):**
   - *What it displays:* Active target namespace and deployment name (e.g., `autoscaling-demo/sample-web-app`).
   - *Data Origin:* Derived from `GET /api/status` response (`target_workload` object).
4. **Execution Mode Pill (`#badge-mode` / `#mode-status-text`):**
   - *What it displays:* Operational execution state: `DRY RUN` (styled in neutral amber/gray) or `LIVE EXECUTION` (styled in warning red).
   - *Data Origin:* Derived from `GET /api/status` (`controller_config.dry_run` and `enable_live_execution`).
5. **Manual Refresh Button (`#btn-manual-refresh`):**
   - *What it displays:* Circular reload icon (`↻`).
   - *Behavior on click:* Calls `triggerManualRefresh()` in `dashboard.js`. Temporarily rotates the icon and issues parallel `fetch()` requests to `/api/status`, `/api/metrics`, `/api/decisions`, `/api/policies`, and `/api/history`.
6. **Connection Strip (`#system-health-strip`):**
   - *What it displays:* Independent status indicators for Kubernetes (`#badge-k8s`) and Prometheus (`#badge-prom`), plus the last refresh timestamp (`#last-refresh-time`).
   - *Data Origin:* Polled from `GET /api/status`. If connected, displays `Connected` with green dot; if unreachable, displays `Disconnected` or `Checking…` with amber/red dot.
7. **Global API Error Banner (`#global-api-error`):**
   - *What it displays:* User-visible alert banner shown when any background fetch request fails.
   - *Behavior:* Hidden by default; unhides automatically via `setApiError(message)` when a REST endpoint returns an HTTP 500/502/504 error.
8. **Simulation Mode Notice Banner (`#global-mode-banner`):**
   - *What it displays:* Informational notice shown only when running with simulated metric injection. Contains a `Return to live mode` button that calls `POST /api/controls/clear-simulation`.
9. **Confirmation Modal (`#modal-confirm`):**
   - *What it displays:* Modal overlay used to protect destructive or cluster-mutating actions (e.g., enabling live execution, deleting a policy, or requesting a manual scale). Requires explicit user click on `Proceed` (`#modal-confirm-btn`) before executing.
10. **Decision Trace Inspector Modal (`#decision-trace-modal`):**
    - *What it displays:* Deep-dive inspection modal containing:
      - Header: Decision ID, Evaluation Source, and close button (`✕`).
      - Metadata Grid: UTC timestamp, Target Workload, Controller ID, Decision Action, Replica Transition, Execution Status, Verification Status, and Deterministic Explanation.
      - Selected Policy Box: Details of winning policy.
      - Telemetry Snapshot Table: Metric, Observed Value, Unit, Status, Freshness, Source, Usable boolean.
      - Evaluated Policies Table: Priority, Name, Action, Condition, Observed, Status, Rejection Code, Rejection Reason.
      - Operational Guardrail Grid: Guardrail Action, Authorized Delta, Clamped boolean, Verification Result, Authorization Note.
    - *Behavior on click:* Opened by clicking `🔍 Inspect full trace` on Decision Engine, History, or Replay pages. Closed by clicking `✕`, pressing `Escape`, or clicking outside the modal content.

---

### 8.2 Page-Specific UI Elements

#### Overview Page (`/overview`)
1. **Cluster Status Metric Card (`#cluster-status-value`, `#cluster-status-note`):** Displays Kubernetes API connection state (`Connected` / `Disconnected`) and cluster version or error message.
2. **Workload Health Card (`#health-status-value`, `#workload-tag`):** Displays `Healthy` when all desired replicas are ready; displays `Degraded` or `Unconverged` when ready != desired.
3. **Desired Replicas Card (`#stat-desired-replicas`):** Large monospace number indicating `spec.replicas` configured on the Kubernetes Deployment.
4. **Ready Replicas Card (`#stat-ready-replicas`, `#stat-unavail-replicas`):** Monospace number indicating `status.ready_replicas` actively serving traffic, with subtext showing unavailable replicas.
5. **Runtime Pod Inventory Table (`#pod-table`):** Lists all observed pods for the workload with Pod Name, Phase (`Running`, `Pending`, `Terminating`), Readiness (`1/1`), Restarts count, and Host Node.
6. **Telemetry Summary List (`#val-cpu`, `#val-mem`):** Quick-reference gauges showing current CPU and Memory percentages.
7. **Recent Scaling Decisions Table (`#history-table-body`):** Compact 5-row table showing the most recent decisions logged by the controller.

#### Workloads Page (`/workloads`)
1. **Target Workload Banner (`#workload-tag`):** Displays verified Deployment name and namespace.
2. **Compact Replicas Row:** 4 cards showing Desired, Observed, Ready, and Unavailable replicas.
3. **Pod Inventory Table:** Full pod table with node placement details.
4. **Guarded Manual Scale Form (`#manual-scale-form`):**
   - *Target Replicas Input (`#manual-target-replicas`):* Number input with `min="1"`, `max="10"`, `step="1"`.
   - *Request Guarded Scale Button (`#btn-manual-scale`):* Submits request to `POST /api/workloads/scale`. Triggers confirmation modal.
   - *Operation Status Text (`#manual-scale-status`):* Displays real-time API response (e.g., `Scale operation accepted: 2 -> 4 (Pending rollout verification)` or error message if rejected by guardrails).

#### Telemetry Page (`/telemetry`)
1. **Query Prometheus Button (`#btn-refresh-telemetry`):** Issues `POST /api/telemetry/refresh` to query Prometheus immediately and refresh the page.
2. **Telemetry Source Badge (`#telemetry-source-badge`):** Displays `PROMETHEUS` in live mode or `SIMULATED` in simulation mode.
3. **Metric Processing Cards (CPU, Memory, RPS):**
   - *Status Tag (`#status-cpu`, `#status-mem`, `#status-rps`):* Pill badge displaying `VALID` (green), `DEGRADED` (amber), `STALE` (amber), or `MISSING` (red).
   - *Observed Value Display (`#val-cpu`, `#val-mem`, `#val-rps`):* Large typography with unit tag (`%` or `req/s`).
   - *Animated Meter Fill Bar (`#fill-cpu`, `#fill-mem`, `#fill-rps`):* CSS progress bar filling proportionally from 0% to 100%.
   - *Freshness Label (`#freshness-cpu`, `#freshness-mem`, `#freshness-rps`):* Signal age in seconds (e.g., `Freshness: 1.2s`).
   - *PromQL Query Tag:* Hoverable tag displaying the exact PromQL query string executed by the backend.
4. **Scrape Targets Table:** Lists active Prometheus scrape targets (`kubernetes-cadvisor`, `kubernetes-pods`), scrape URLs, health status (`UP`), and scrape interval.

#### Scaling Policies Page (`/policies`)
1. **Configured Policy Rules Table (`#policies-table`):**
   - Columns: Rule ID, Policy Name, Priority (integer), Metric, Condition (e.g., `>= 90.0%`), Action (`SCALE_OUT` / `SCALE_IN`), Replica Delta (e.g., `+2`), Cooldown (`60s`), Evaluation Status, Controls.
   - *Evaluation Status Badges:* Live-updated pills indicating whether the condition is currently breached and whether duration is satisfied.
   - *Controls Column:* Edit button (loads rule into editor form) and Enable/Disable toggle checkbox.
2. **Policy Editor Form (`#policy-editor`):**
   - Form inputs: ID (`#policy-id`), Name (`#policy-name`), Metric dropdown (`#policy-metric`), Operator dropdown (`#policy-operator`), Threshold input (`#policy-threshold`), Priority input (`#policy-priority`), Action dropdown (`#policy-action`), Replica Delta (`#policy-delta`), Duration (`#policy-duration`), Cooldown (`#policy-cooldown`), Description (`#policy-description`), Enabled checkbox (`#policy-enabled`).
   - *Buttons:* `Create policy` / `Update policy` (`#policy-save-btn`), `Delete policy` (`#policy-delete-btn`, visible only when editing existing rule), and `Clear` (resets form).

#### Decision Engine Page (`/decisions`)
1. **Cooldown Indicator Pill (`#cooldown-indicator`):** Displays `Cooldown: Inactive` in green or `Cooldown: Active (42.5s remaining)` in amber.
2. **Action Badge (`#decision-action-badge`):** Prominent badge showing latest arbitrated action: `HOLD` (gray), `SCALE_OUT` (green), or `SCALE_IN` (blue).
3. **5-Step Decision Timeline (`.decision-timeline`):** Step cards indicating progress through the pipeline (`01 Telemetry received`, `02 Policies evaluated`, `03 Proposals arbitrated`, `04 Guardrails checked`, `05 Execution verified`).
4. **Decision Summary Grid (`#decision-policy`, `#decision-priority`, `#decision-delta`, `#decision-target`):** Key decision variables at a glance.
5. **Evaluated Policies & Rejection Table (`#proposals-table`):** Full table of competing rules, observed values, thresholds, and rejection reason codes.
6. **Inspect Full Trace Button (`#btn-inspect-latest-decision`):** Opens `#decision-trace-modal` populated with latest decision details.
7. **Operator Action Stack:**
   - *Run evaluation cycle Button (`#btn-eval`):* Calls `POST /api/evaluate`. Triggers an immediate decision cycle.
   - *Enable/Disable Live Execution Button (`#btn-toggle-live`):* Toggles operational mode. Triggers confirmation modal before altering cluster mutation permissions.
   - *Reset Cooldown Button (`#btn-reset-cooldown`):* Calls `POST /api/controls/reset-cooldown`. Immediately clears all cooldown and hysteresis timers.

#### Execution History Page (`/history`)
1. **Decision Timeline Ribbon (`#history-timeline-ribbon`):** Horizontal scrollable container rendering recent decisions as clickable colored pills (`SCALE_OUT +2`, `HOLD`, `SCALE_IN -1`). Clicking any pill opens its full trace modal.
2. **Multi-Criteria Filter Strip:**
   - *Action Filter (`#filter-action`):* Dropdown filtering by `All Actions`, `SCALE_OUT`, `SCALE_IN`, `HOLD`.
   - *Status Filter (`#filter-status`):* Dropdown filtering by `VERIFIED`, `EXECUTED`, `DRY_RUN`, `BLOCKED`, `FAILED`, `SHADOW`, `HOLD`.
   - *Source Filter (`#filter-source`):* Dropdown filtering by `LIVE_CONTROLLER`, `SIMULATED`, `SHADOW`, `REPLAY`, `MANUAL`.
   - *Search Input (`#filter-search`):* Real-time text search filtering across policy names, explanations, and trace IDs.
   - *Reset Filters Button:* Clears all filters back to default.
3. **Execution History Table (`#history-table`):** Full audit table with columns: Time (UTC), Trace ID, Action, Replicas, Source, Selected Policy, Guardrail, Verification, and Inspect button.
4. **Export Buttons:**
   - `⬇ Export JSON`: Direct download link to `GET /api/export/decisions?format=json`.
   - `⬇ Export CSV`: Direct download link to `GET /api/export/decisions?format=csv`.

#### Replay & Evaluation Page (`/replay`)
1. **Dataset Selection Dropdown (`#replay-session-select`):** Dropdown populated from `GET /api/replay/sessions` listing available recordings (e.g., `phase6_spike_p1_KubePilot (Spike Surge · 240 frames · 162.8 KB)`).
2. **Load Dataset Button (`#btn-load-session`):** Calls `POST /api/replay/load`. Loads dataset into the isolated replay engine, sets Frame to 0, and updates summary cards.
3. **Dataset Summary Box (`#meta-scenario`, `#meta-duration`, `#meta-frames`, `#meta-initial-replicas`, `#meta-events`):** Metadata describing the loaded recording.
4. **Playback Control Strip:**
   - *Step 1 Frame Button (`#btn-replay-step`):* Advances playback by exactly 1 frame.
   - *Run All Frames Button (`#btn-replay-run`):* Advances through all remaining frames sequentially.
   - *Reset Button (`#btn-replay-reset`):* Resets playback to Frame 0.
   - *Export JSON / CSV Buttons (`#btn-replay-export-json`, `#btn-replay-export-csv`):* Downloads replay frames and traces.
   - *Progress Slider (`#replay-frame-slider`):* Interactive range slider allowing instant seek jumps to any frame index.
   - *Frame Counter & Percent Badge (`#replay-frame-counter`, `#replay-progress-percent`):* Monospace indicator (e.g., `Frame: 19 / 240` · `7.9%`).
5. **Virtual Workload Replicas Card (`#replay-virtual-replicas`):** Large badge showing current virtual replicas in memory.
6. **Telemetry Gauges (`#replay-cpu-val`, `#replay-mem-val`, `#replay-rps-val`):** Live gauges showing telemetry at the current frame.
7. **Replay Decision Trace Card:** Displays the decision evaluated for the current frame, winning policy, and evaluated proposals table.
8. **Historical Divergence Audit Table (`#replay-divergence-table`):** Table showing frames where replay decisions diverged from recorded historical cluster events.
9. **Policy Comparison & What-If Panel:**
   - *Candidate Policy YAML Textarea (`#candidate-policy-yaml`):* Monospace editor for entering candidate YAML.
   - *Load Baseline Button:* Ingests active baseline YAML into textarea as a template.
   - *Compare Against Baseline Button (`#btn-run-comparison`):* Issues `POST /api/replay/compare`.
   - *Comparative Verdict Banner (`#comp-verdict-banner`):* Large colored banner displaying simulation verdict (`MORE_RESPONSIVE_SCALE_OUT`, `MORE_CONSERVATIVE`, `EQUIVALENT_BEHAVIOR`).
   - *Key Deltas Grid (`#delta-scale-out`, `#delta-peak-replicas`, `#delta-scale-in`, `#delta-differences-count`):* Numerical differences between baseline and candidate.
   - *Side-by-Side Differences Table (`#comparison-differences-table`):* Detailed frame-by-frame divergence breakdown with comparative explanations.
   - *Export Comparison Buttons (`#btn-export-comp-json`, `#btn-export-comp-csv`):* Downloads comparison results.

#### System Health Page (`/system-health`)
1. **Application Service Card:** Displays control plane status (`Available`), Loaded Policy Rules count (`#health-policy-count`), Active Decision Mode (`#health-mode-detail`), and direct links to `/healthz` and `/readyz`.
2. **External Dependencies Card:**
   - *Prometheus Server Row (`#dot-prom`, `#health-prom-detail`):* Status dot and connection details for Prometheus.
   - *Scrape Targets Row (`#dot-targets`, `#health-targets-detail`):* Healthy vs. Total scrape targets count.
   - *Kubernetes API Row (`#dot-k8s`, `#health-k8s-detail`):* Status dot and cluster version.
   - *Run Diagnostics Now Button:* Forces an immediate connectivity audit.

---

# PART 9 — COMPLETE OPERATOR MANUAL

This manual provides verified operational procedures for starting, validating, managing, and troubleshooting KubePilot.

---

### 9.1 Software Requirements & Prerequisites
Before starting KubePilot, ensure the following software is installed on the host system:
- **Operating System:** Linux, macOS, or Windows 11 with WSL2 / PowerShell.
- **Python:** Python 3.12 or 3.13 (`python --version`).
- **Kubernetes CLI:** `kubectl` (`kubectl version --client`).
- **Local Cluster Engine:** `minikube` v1.35+ or Docker Desktop with Kubernetes enabled.
- **Container Runtime:** Docker engine (`docker version`).
- **Python Dependencies:** Listed in `dashboard/requirements.txt` and `app/requirements.txt` (`Flask`, `PyYAML`, `kubernetes`, `prometheus_client`).

---

### 9.2 Complete Startup Procedure

Execute these steps in order using actual repository configurations:

#### Step 1: Start the Local Minikube Cluster
```powershell
# Start Minikube with Docker driver and adequate resource allocation
minikube start --cpus=2 --memory=4096 --driver=docker
```
*Verification:* Confirm cluster is active:
```powershell
kubectl cluster-info
kubectl get nodes
```

#### Step 2: Deploy Namespaces, Workloads, and RBAC
Deploy the core framework manifests:
```powershell
# Create namespaces: autoscaling-demo and monitoring
kubectl apply -f k8s/namespace.yaml

# Deploy persistent storage and seed ConfigMap for scaling policies
kubectl apply -f k8s/policies-pvc.yaml
kubectl apply -f k8s/policies-configmap.yaml

# Deploy ServiceAccount and RBAC permissions
kubectl apply -f k8s/controller-rbac.yaml

# Deploy target sample web application and service
kubectl apply -f app/sample-app.yaml
```
*Verification:* Confirm target application pods are running:
```powershell
kubectl get pods -n autoscaling-demo -l app=sample-web-app
```
*(Expect 2 pods reporting Status `Running` and Readiness `1/1`).*

#### Step 3: Deploy and Configure Prometheus Monitoring
```powershell
# Deploy Prometheus ConfigMap and Server
kubectl apply -f monitoring/prometheus-config.yaml
kubectl apply -f monitoring/prometheus-deployment.yaml
```
*Verification:* Confirm Prometheus server is running:
```powershell
kubectl get pods -n monitoring -l app=prometheus-server
```

#### Step 4: Establish Port-Forwards for Local Dashboard Access
In separate terminal sessions (or using background jobs), port-forward Prometheus and the Target Application:
```powershell
# Forward Prometheus server to localhost:9090
kubectl port-forward -n monitoring service/prometheus-server 9090:9090

# Optional: Forward sample web application to localhost:8080
kubectl port-forward -n autoscaling-demo service/sample-web-app 8080:8080
```

#### Step 5: Start the KubePilot Dashboard and Control Plane Locally
The recommended operator mode is running the dashboard server directly from the repository root:
```powershell
# Set environment variables
$env:PROMETHEUS_URL = "http://localhost:9090"
$env:TARGET_NAMESPACE = "autoscaling-demo"
$env:TARGET_DEPLOYMENT = "sample-web-app"
$env:DRY_RUN = "true"
$env:ENABLE_LIVE_EXECUTION = "false"

# Start dashboard server on port 5000
python -m dashboard.app
```
*Verification:* Open browser to `http://localhost:5000/system-health`. Confirm that all diagnostics report green.

*(Alternative In-Cluster Deployment):*
If running KubePilot entirely inside Kubernetes:
```powershell
kubectl apply -f k8s/controller-deployment.yaml
kubectl apply -f k8s/dashboard-deployment.yaml
```
Access dashboard via Minikube NodePort:
```powershell
minikube service autoscaling-dashboard -n autoscaling-demo --url
```

---

### 9.3 Cluster Health Verification Commands

Use these exact commands to verify system health prior to operations:

```powershell
# 1. Check all cluster pods
kubectl get pods -A

# 2. Check pods in KubePilot namespaces
kubectl get pods -n autoscaling-demo
kubectl get pods -n monitoring

# 3. Check deployment replica counts
kubectl get deployments -n autoscaling-demo

# 4. Check Prometheus targets API
curl -s http://localhost:9090/api/v1/targets | Select-String -Pattern '"health":"up"'

# 5. Check KubePilot Liveness and Readiness probes
curl -s http://localhost:5000/healthz
curl -s http://localhost:5000/readyz

# 6. Check KubePilot status API
curl -s http://localhost:5000/api/status

# 7. Check controller audit logs (last 5 records)
Get-Content logs/decisions.jsonl -Tail 5
```

---

### 9.4 Scaling Operations Guide

#### Safe Dry-Run Mode (Default)
In Dry-Run mode (`DRY_RUN=True`), KubePilot evaluates live telemetry and simulates scaling actions without sending any mutations to Kubernetes.
- Verify status bar shows: `DRY RUN`.
- Controller logs indicate: `[DRY-RUN] Simulating scaling...`.
- Replicas in the cluster remain strictly constant.

#### Transitioning to Live Execution
To enable live cluster mutations:
1. Navigate to **Decision Engine** (`/decisions`).
2. Click `Enable live execution` (`#btn-toggle-live`).
3. Confirmation modal appears: *"Confirm cluster mutation: Enabling live execution will allow the KubePilot controller to execute scale subresource patches against Kubernetes Deployment autoscaling-demo/sample-web-app."*
4. Click `Proceed`.
5. Mode pill transitions to `LIVE EXECUTION` (red).
6. **Safety Tripwire:** Live execution will be rejected automatically if:
   - A competing native HPA is detected on the target deployment.
   - Kubernetes API connectivity is lost.
   - Node capacity is insufficient.

#### Executing a Guarded Manual Scale
To manually adjust deployment replicas through the controller's safety guardrails:
1. Navigate to **Workloads** (`/workloads`).
2. Scroll to **Request replica change** form.
3. Enter desired target replicas (e.g., `4`).
4. Click `Request guarded scale`.
5. Confirmation modal appears. Click `Proceed`.
6. Guardrails evaluate request:
   - If target $> 10$, clamped to 10.
   - If target $< 2$, clamped to 2.
   - If delta $> +2$, clamped to $+2$.
   - CapacityValidator confirms cluster resources.
7. Executor patches Kubernetes. Wait 15 seconds for rollout convergence. Pod table automatically updates to show 4 running pods.

---

### 9.5 Practical Troubleshooting Guide

#### Problem 1: Minikube Unavailable or Docker Driver Stopped
- **Symptom:** `kubectl` commands fail with `Unable to connect to the server: dial tcp 192.168.49.2:8443: connectex: No connection could be made`.
- **Root Cause:** Minikube VM or Docker desktop daemon is stopped.
- **Resolution:**
  ```powershell
  # Check minikube status
  minikube status
  # Restart minikube
  minikube start --driver=docker
  ```

#### Problem 2: Kubernetes Disconnected / Fail-Safe HOLD
- **Symptom:** Controller decision is permanently `HOLD` with explanation `Kubernetes API Disconnected: Workload state for 'sample-web-app' is unavailable`.
- **Root Cause:** Controller cannot reach the Kubernetes API server (kubeconfig path invalid or cluster stopped).
- **Resolution:**
  ```powershell
  # Verify kubectl access
  kubectl get ns
  # If running locally, verify KUBECONFIG environment variable
  $env:KUBECONFIG = "$HOME\.kube\config"
  ```

#### Problem 3: Prometheus Unavailable / Missing Metrics
- **Symptom:** Telemetry cards show `UNKNOWN` or `MISSING`. Controller emits `FALLBACK_TELEMETRY_INVALID`.
- **Root Cause:** Prometheus port-forward is closed or Prometheus pod crashed.
- **Resolution:**
  ```powershell
  # Check prometheus pod in monitoring namespace
  kubectl get pods -n monitoring
  # Re-establish port-forward
  kubectl port-forward -n monitoring service/prometheus-server 9090:9090
  ```

#### Problem 4: Stale Container Image Drift in Cluster
- **Symptom:** Minikube pod serves older UI without `/replay` or `/api/export/decisions` (HTTP 404), while local Python server works perfectly.
- **Root Cause:** Container image `autoscaling-framework:latest` was built prior to recent code updates and has not been rebuilt into Minikube.
- **Resolution:**
  ```powershell
  # Point local shell to Minikube's Docker daemon
  & minikube -p minikube docker-env --shell powershell | Invoke-Expression
  # Rebuild the container image directly inside Minikube
  docker build -t autoscaling-framework:latest .
  # Rollout restart the deployments
  kubectl rollout restart deployment/autoscaling-controller -n autoscaling-demo
  kubectl rollout restart deployment/autoscaling-dashboard -n autoscaling-demo
  ```

#### Problem 5: Dual-Writer HPA Conflict
- **Symptom:** Scale requests rejected with `Conflict detected: Native HPA 'sample-web-app' is already targeting Deployment 'sample-web-app'`.
- **Root Cause:** Both native HPA and KubePilot are targeting the same deployment in Active Mode.
- **Resolution:**
  ```powershell
  # Delete the competing native HPA to grant KubePilot exclusive ownership
  kubectl delete hpa sample-web-app -n autoscaling-demo
  # OR enable Shadow Mode in KubePilot to observe passively without conflict:
  # In dashboard: navigate to System Health or POST /api/controls/shadow-mode
  ```

#### Problem 6: Scale-Out Blocked by Capacity Guardrail
- **Symptom:** Decision rejected with `Scale-out blocked by capacity guardrail: (Outcome: INSUFFICIENT_CPU)`.
- **Root Cause:** Nodes lack sufficient unreserved allocatable CPU to host target pod requests.
- **Resolution:**
  ```powershell
  # Inspect node resource capacity and allocated requests
  kubectl describe node minikube
  # If testing on Minikube, increase minikube VM CPU/RAM:
  minikube stop
  minikube start --cpus=4 --memory=8192
  ```

#### Problem 7: Multi-Worker Gunicorn Counter Reset Anomaly (Inflated RPS)
- **Symptom:** Under zero load, Prometheus reports 300–600 req/s, triggering spurious `RPS_HIGH_TRAFFIC` scale-out.
- **Root Cause:** Sample app Gunicorn runs 4 workers without `PROMETHEUS_MULTIPROC_DIR`, causing Prometheus scrapes to alternate across workers, registering false counter resets.
- **Resolution:**
  ```powershell
  # Reconfigure sample-web-app to run single-worker for accurate Prometheus metrics
  kubectl set env deployment/sample-web-app -n autoscaling-demo GUNICORN_WORKERS="1"
  # Or disable RPS policy in KubePilot dashboard:
  # Navigate to /policies and uncheck 'Enabled' on RPS_HIGH_TRAFFIC
  ```

#### Problem 8: Replay Dataset Loading Failure
- **Symptom:** Clicking `Load Dataset` on `/replay` displays error `Historical replay dataset not found`.
- **Root Cause:** Dataset JSON missing from `experimental_evaluation/raw/`.
- **Resolution:** Verify that authentic JSON files exist in `experimental_evaluation/raw/` (e.g., `phase6_spike_p1_KubePilot.json`). Do not delete or rename raw datasets.


---

# PART 10 — DEMONSTRATION PLAN

This demonstration plan is tailored for a technical panel, college project evaluation, faculty review, or DevOps engineering audience. It structures a logical, evidence-driven narrative of 10–15 minutes.

---

### 10.1 Demo Narrative: The Core Story
Do not present KubePilot as "just another autoscaler" or a fancy dashboard. Present it as **an answer to the black-box opacity, thrashing, and un-auditability of automated cloud infrastructure**.

The core story arc:
1. **The Hook:** Automated autoscaling in cloud computing saves money, but DevOps teams dread it when it acts unpredictably or causes thrashing. Native Kubernetes HPA gives you zero auditability, naively takes the maximum metric, and cannot explain why it scaled.
2. **The Innovation:** KubePilot solves this not by guessing with unexplainable AI or Machine Learning, but through **mathematical determinism (PRAH)**, **rigorous operational guardrails**, and **forensic decision explainability**.
3. **The Proof:** We will prove this live: first by inspecting live telemetry and the deterministic decision pipeline, then by using authentic production replay to test counterfactual "what-if" policies without risking cluster uptime.

---

### 10.2 Pre-Demo Preparation Checklist

Execute this checklist 15 minutes before the presentation:
- [ ] Minikube cluster is running (`minikube status`).
- [ ] Target application `sample-web-app` has 2/2 ready pods (`kubectl get pods -n autoscaling-demo`).
- [ ] Prometheus server is active in `monitoring` (`kubectl get pods -n monitoring`).
- [ ] Port-forward for Prometheus is established on `localhost:9090`.
- [ ] Dashboard server is running locally on `http://localhost:5000` (`python -m dashboard.app`).
- [ ] Browser window is open to `http://localhost:5000/system-health` (all diagnostics green).
- [ ] Controller mode is verified as `DRY RUN` (safe preview).
- [ ] No competing native HPA is present in `autoscaling-demo` (`kubectl get hpa -n autoscaling-demo` returns empty).
- [ ] Replay datasets are confirmed present in `experimental_evaluation/raw/`.

---

### 10.3 Step-by-Step Live Demonstration Sequence (12–15 Minutes)

#### Step 1: Establish System Health & Architecture (2 Minutes)
- **What to open:** Open browser to `/system-health`.
- **What to show:** Point to the Application Service card and External Dependencies card.
- **What to explain:** *"We begin at System Health. Notice that KubePilot clearly separates application control-plane availability from underlying infrastructure connectivity. Both Prometheus and Kubernetes API report connected. 6 declarative scaling policies are loaded."*
- **What to avoid:** Do not jump straight to scaling pods; show the foundational infrastructure first.

#### Step 2: Show Target Workload & Kubernetes Integration (2 Minutes)
- **What to open:** Navigate to **Workloads** (`/workloads`).
- **What to show:** Point to the 4 metric cards (Desired: 2, Observed: 2, Ready: 2, Unavailable: 0) and the Pod Table.
- **What to explain:** *"Here is our target cloud application: a containerized deployment running 2 replicas. KubePilot is connected directly to the Kubernetes API, monitoring pod readiness, container restarts, and node placement in real time."*

#### Step 3: Inspect Multi-Metric Telemetry (2 Minutes)
- **What to open:** Navigate to **Telemetry** (`/telemetry`).
- **What to show:** Point to the 3 metric processing cards (CPU, Memory, HTTP Request Rate). Point out the green `VALID` status pills and the exact PromQL query tags.
- **What to explain:** *"Unlike simple autoscalers that blindly check raw numbers, KubePilot validates signal quality. Every sample is checked for staleness (threshold: 60s). If Prometheus metrics become stale or corrupt, KubePilot triggers a fail-closed HOLD fallback to protect the cluster."*

#### Step 4: Explain Declarative Policies & PRAH Hierarchy (2 Minutes)
- **What to open:** Navigate to **Scaling Policies** (`/policies`).
- **What to show:** Point to the Policy Table. Highlight priorities: Priority 100 (`CPU_CRITICAL_SPIKE`), Priority 80 (`CPU_HIGH_LOAD`), Priority 70 (`MEM_HIGH_USAGE`), Priority 60 (`RPS_HIGH_TRAFFIC`), Priority 40 (`CPU_LOW_LOAD`), Priority 30 (`MEM_LOW_USAGE`).
- **What to explain:** *"Here is KubePilot's declarative rule set. Notice the priority tiers. If a sudden HTTP traffic surge occurs while CPU is temporarily low, KubePilot does not get confused. It arbitrates using PRAH (Priority-based Rule Arbitration with Hysteresis). Priority 60 beats Priority 40, and our Availability-First rule ensures that Scale-Out strictly overrides Scale-In."*

#### Step 5: Trigger a Decision Cycle & Inspect Trace (3 Minutes)
- **What to open:** Navigate to **Decision Engine** (`/decisions`).
- **What to click:** Click `Run evaluation cycle` (`#btn-eval`).
- **What to show:** Watch the 5-step timeline light up. Point out the summary grid showing `action: HOLD` (nominal load).
- **What to click next:** Click `🔍 Inspect full trace` (`#btn-inspect-latest-decision`).
- **What to explain in modal:** *"This is the core differentiator of KubePilot: complete operational explainability. Look at the Evaluated Policies table inside this trace modal. For every single rule, KubePilot records the observed value, the threshold, and an explicit machine-readable rejection code. We don't just know that it chose HOLD; we know mathematically why every competing rule was rejected."*

#### Step 6: Demonstrate Historical Telemetry Replay (3 Minutes)
- **What to open:** Navigate to **Replay & Evaluation** (`/replay`).
- **What to click:** Select `phase6_spike_p1_KubePilot.json` from the dropdown and click `Load Dataset`.
- **What to explain:** *"Now, let's see how KubePilot handles a genuine production crisis. This recording captures an authentic experimental traffic spike from our research benchmarks. Notice the green badge: 'Isolated (Zero K8s Mutations)'. We can replay this full scenario through our deterministic PRAH engine without touching the live cluster."*
- **What to click next:** Click `Step 1 Frame` repeatedly until Frame 19.
- **What to show:** Point out Frame 19: Request rate breaches 150 RPS. The decision instantly fires: `SCALE_OUT` from 2 to 3 replicas via `High HTTP Request Rate Scale-Out` (Priority 60). Virtual replicas update to 3.

#### Step 7: Demonstrate Counterfactual "What-If" Analysis & Export (2 Minutes)
- **What to show:** Scroll down to the **Policy Comparison** panel on the Replay page.
- **What to click:** Click `Load Baseline as Candidate Template`. Edit the YAML in the textarea: change `cooldown_seconds: 60` to `cooldown_seconds: 15`.
- **What to click next:** Click `Compare Against Baseline`.
- **What to explain:** *"Here we ask an empirical 'what-if' question: What if our cooldown had been 15 seconds instead of 60 seconds? The engine runs two isolated passes side-by-side. Look at the comparative verdict: 'MORE_RESPONSIVE_SCALE_OUT'. It shows that with a 15-second cooldown, the candidate executed 5 scale-outs versus 2 baseline scale-outs, reacting faster to secondary bursts."*
- **What to click next:** Click `⬇ Export CSV`. Show the downloaded CSV file in Excel or text editor.
- **Conclusion:** *"In summary, KubePilot gives cloud infrastructure teams complete operational explainability, deterministic safety, and risk-free policy simulation."*

---

# PART 11 — PRESENTATION SCRIPTS

Use these spoken scripts for different presentation contexts. They are phrased in natural, professional engineering language.

---

### 11.1 60-Second Elevator Pitch

> *"KubePilot is a deterministic, explainable autoscaling framework for Kubernetes applications. Standard Kubernetes autoscalers act like black boxes—they scale containers reactively based on simple CPU averages, offer zero audit trails, and frequently oscillate during bursty traffic. KubePilot replaces that guesswork with a deterministic decision algorithm called PRAH—Priority-based Rule Arbitration with Hysteresis.*  
>  
> *It monitors multiple metrics like CPU, memory, and HTTP request rates, arbitrates competing scaling rules with strict priority hierarchies, enforces anti-thrashing guardrails, and verifies that cluster nodes actually have capacity before scaling. Best of all, every single decision generates an immutable, RFC-compliant audit trace explaining exactly why it scaled or why rules were rejected. It even includes a cluster-isolated Replay Engine that lets DevOps teams test alternative scaling policies against authentic historical telemetry without touching live workloads. It contains zero AI or machine learning—it is 100% deterministic, explainable, and safe."*

---

### 11.2 3-Minute Academic / Evaluator Pitch

> *"Good morning, respected evaluators. The title of our project is 'Kubernetes-Based Auto-Scaling Framework for Cloud Applications', codenamed KubePilot. In cloud computing, autoscaling is vital for maintaining service level agreements while controlling cloud infrastructure costs. However, current production autoscalers like Kubernetes Native HPA suffer from three critical engineering challenges:*  
>  
> *First, the Black Box problem: Native HPA provides minimal visibility into why decisions occur. When an application scales unexpectedly or fails to scale, operators have no structured audit trail to determine why.*  
>  
> *Second, naive multi-metric arbitration: When multiple metrics fluctuate—for instance, if CPU is low but an incoming HTTP request spike threatens to crash the web server—native HPA simply takes the mathematical maximum replica calculation. It cannot enforce domain-specific rule hierarchies, business priorities, or scale-in consensus.*  
>  
> *Third, the inability to test policies offline: DevOps engineers cannot evaluate new scaling policies without deploying them directly to production or staging clusters and generating artificial load.*  
>  
> *KubePilot addresses these challenges through a deterministic, policy-based framework. At its core is PRAH—Priority-based Rule Arbitration with Hysteresis. PRAH evaluates declarative YAML policies, arbitrates conflicting proposals using strict priority hierarchies and an Availability-First tie-breaking rule, and suppresses flapping using 5% hysteresis deadbands and anti-thrashing load projections. Before any pod is scaled out, our integrated Capacity Validator queries Kubernetes node allocatable resources and existing committed pod requests to guarantee the cluster can schedule the new replicas.*  
>  
> *Furthermore, KubePilot introduces an authentic telemetry Replay Engine and What-If policy comparison simulator. DevOps engineers can load authentic historical telemetry datasets recorded during prior production runs and simulate alternative policies side-by-side with mathematical cluster isolation—zero Kubernetes mutations are sent.*  
>  
> *KubePilot contains zero machine learning or opaque forecasting models. It is fully deterministic, fully explainable, passes a comprehensive 225-test regression suite, and provides complete JSON and CSV decision exports for regulatory compliance. Thank you."*

---

### 11.3 10-Minute Technical Architecture Deep Dive

> *"Hello everyone. Today I am going to walk you through the technical architecture and operational mechanics of KubePilot.*  
>  
> *Let's look at the problem from an systems engineering perspective. In Kubernetes, the Horizontal Pod Autoscaler computes desired replicas using a basic ratio formula: desired replicas equals current replicas multiplied by observed metric over target metric. While elegant, this formula breaks down in complex microservices. It assumes linear metric scaling, evaluates multiple metrics independently by taking the naive maximum, and relies on generic cooldown timers that do not prevent directional flapping.*  
>  
> *KubePilot re-engineers this pipeline into six distinct architectural layers:*  
>  
> *Layer 1 is Telemetry Quality Assessment. Our Prometheus provider doesn't just read numbers; it queries instant vectors for CPU, memory, and HTTP request rate with a strict 1.5-second timeout, measures sample freshness against a 60-second staleness threshold, and classifies samples into VALID, DEGRADED, STALE, or MISSING. If all referenced metrics are invalid, KubePilot executes a fail-safe HOLD, protecting the cluster from flying blind during monitoring outages.*  
>  
> *Layer 2 is the Policy Engine. Scaling rules are declared in YAML with explicit duration gating. For example, our High CPU policy requires CPU to exceed 75% continuously for 5 seconds before triggering. This filters out transient 1-second CPU spikes caused by garbage collection.*  
>  
> *Layer 3 is our core innovation: PRAH, or Priority-based Rule Arbitration with Hysteresis. When multiple rules match, PRAH resolves them deterministically. Priority 100 beats Priority 60. But what happens if rules conflict at equal priority—say, a scale-out rule and a scale-in rule? PRAH enforces our Availability-First invariant: Scale-Out strictly wins. For scale-in actions, PRAH enforces two unique protections: first, scale-in consensus—all enabled scale-in rules must agree; second, anti-thrashing load projection—it calculates whether reducing replicas would cause the projected metric to immediately spike and breach a scale-out threshold. If so, scale-in is held.*  
>  
> *Layer 4 is Directional Hysteresis. When reversing scaling direction, PRAH enforces a 30-second flip delay and a 5% metric deadband. For instance, to scale down from a 25% threshold, the metric must drop strictly below 23.75%.*  
>  
> *Layer 5 is Operational Guardrails and Capacity Validation. Guardrails clamp scaling step sizes to plus-two and minus-one, and enforce replica boundaries between 2 and 10. Our Capacity Validator queries node allocatable CPU and memory minus committed pod requests to ensure the cluster can actually schedule the new pods before we issue the scale subresource patch.*  
>  
> *Layer 6 is Execution and Rollout Verification. KubePilot does not assume an API patch succeeded. The executor polls the deployment status until ready replicas match desired replicas, recording execution latency in milliseconds.*  
>  
> *Every cycle produces a structured decision trace stored in an append-only JSONL audit log. Operators can inspect these traces in real time on our web dashboard, run counterfactual 'what-if' simulations using authentic recorded telemetry, and download RFC 4180 CSV evidence for compliance.*  
>  
> *Every component has been verified on Minikube and validated across 225 automated unit and safety tests. We are ready to demonstrate the live system."*

---

### 11.4 15-Minute Live Demonstration Script (Spoken Narration + UI Actions)

*(Operator stands before the presentation screen with browser open to `http://localhost:5000/system-health`)*

- **[00:00 – 01:30] Navigation: `/system-health`**  
  **Narration:** *"Welcome. We are looking at KubePilot, a deterministic auto-scaling and explainability framework for Kubernetes. We begin on the System Health page. Notice how KubePilot independently audits its environment: our dashboard control plane is running, 6 scaling policies are loaded, Prometheus is connected with 3 healthy scrape targets, and the Kubernetes API is responsive. We are currently operating in DRY RUN mode, meaning the controller actively evaluates live telemetry and simulates decisions without mutating the live cluster."*

- **[01:30 – 03:00] Navigation: Click `Workloads` (`/workloads`)**  
  **Narration:** *"Let's inspect our managed workload. Here is `sample-web-app` running in namespace `autoscaling-demo`. The Kubernetes API reports 2 desired replicas and 2 ready replicas. Below is our pod table, showing individual pod phases, readiness, restart counts, and node placement. At the bottom is our Guarded Manual Scale form. Notice that manual scaling does not bypass the system—it passes directly through controller guardrails to ensure operators cannot accidentally scale beyond cluster safety limits."*

- **[03:00 – 04:30] Navigation: Click `Telemetry` (`/telemetry`)**  
  **Narration:** *"Next, let's look at the Telemetry processing engine. KubePilot monitors three real-time signals: CPU Utilization, Memory Utilization, and HTTP Request Rate. Notice the status pills: each signal is tagged `VALID`, and the freshness indicates our metrics are less than 2 seconds old. If I click 'Query Prometheus', the backend executes our standardized PromQL queries against Prometheus and refreshes the meters immediately. If Prometheus were to stop responding, KubePilot would mark these signals `MISSING` and trigger an automated fail-closed HOLD."*

- **[04:30 – 06:30] Navigation: Click `Scaling Policies` (`/policies`)**  
  **Narration:** *"Here is our declarative policy hierarchy. Notice that we do not treat metrics equally. At Priority 100, we have Critical CPU Spike, which scales out by 2 replicas immediately with zero duration delay. At Priority 80, we have High CPU Load, requiring a 5-second sustained breach. At Priority 70 is Memory Spike protection. At Priority 60 is HTTP Request Rate. And at Priorities 40 and 30 are our Scale-In rules. Operators can create, edit, disable, or delete rules right here in the web UI, and the controller reloads them atomically from disk."*

- **[06:30 – 09:00] Navigation: Click `Decision Engine` (`/decisions`)**  
  **Narration:** *"Now let's examine the Decision Engine. At the top, we see the cooldown pill is Inactive and the arbitrated action is HOLD. Let's trigger a manual evaluation cycle by clicking 'Run evaluation cycle'. Look at the 5-step timeline: Telemetry was validated, policies were evaluated, proposals were arbitrated by PRAH, guardrails were checked, and execution was verified. Let's click 'Inspect full trace'. In this modal, KubePilot provides complete operational explainability. Look at the Evaluated Policies table: every single rule is listed with its observed value, threshold, and explicit rejection code. Rules that did not breach show `CONDITION_NOT_MET`. Scale-in rules that did not achieve consensus show `SCALE_IN_CONSENSUS_VETO`. Nothing is hidden."*

- **[09:00 – 11:30] Navigation: Click `Replay & Evaluation` (`/replay`)**  
  **Narration:** *"Now, let's explore our most powerful feature: the Historical Telemetry Replay Engine. In production, you cannot test scaling policies on live traffic without risking outages. Here, we can select authentic recordings from our benchmark experiments. Let's select `phase6_spike_p1_KubePilot.json` and click 'Load Dataset'. Notice the badge: 'Isolated (Zero K8s Mutations)'. The Replay Engine runs purely against an in-memory virtual state machine; all Kubernetes scaling APIs are tripwired and locked. Let's step through the frames. As I click 'Step 1 Frame', we advance chronologically. Watch Frame 19: the HTTP request rate surges past 150 RPS. Immediately, PRAH selects the High HTTP Request Rate policy, and virtual replicas scale from 2 to 3. We have verified scaling responsiveness without risking a single live pod."*

- **[11:30 – 13:30] Navigation: Scroll to Policy Comparison on `/replay`**  
  **Narration:** *"Next, let's conduct a What-If analysis. Suppose an engineering lead asks: 'What if we reduced our cooldown timer from 60 seconds to 15 seconds?' Let's click 'Load Baseline as Candidate Template'. In the candidate YAML editor, let's change `cooldown_seconds: 15`. Now let's click 'Compare Against Baseline'. The engine runs two isolated passes side-by-side. Look at the result: our Comparative Verdict is 'MORE_RESPONSIVE_SCALE_OUT'. The summary grid highlights that the candidate policy executed 5 scale-outs compared to 2 baseline scale-outs. Below, the side-by-side table pinpoints every divergent frame with an exact comparative explanation."*

- **[13:30 – 15:00] Navigation: Click `Execution History` (`/history`) & Download Export**  
  **Narration:** *"Finally, let's visit Execution History. The Timeline Ribbon renders recent decisions chronologically. We can filter instantly by action, status, or source. For compliance and research auditing, we click 'Export CSV'. In seconds, KubePilot generates an RFC 4180-compliant CSV containing all 17 standardized decision columns, ready for external auditing. That is KubePilot: deterministic, explainable, safe, and reproducible. Thank you, and we welcome your questions."*

---

# PART 12 — WHY THIS PROJECT MATTERS

This section outlines the engineering, operational, and research significance of KubePilot across cloud engineering, SRE, and systems research.

---

### 12.1 Engineering Significance: Determinism vs. Black-Box Machine Learning
In recent years, the academic literature has seen a surge of proposals advocating Machine Learning (ML), Long Short-Term Memory (LSTM) neural networks, and Reinforcement Learning (RL) for predictive autoscaling. While mathematically intriguing, **black-box AI models have encountered massive resistance from production DevOps and SRE teams**.

The reasons for this resistance are well-documented:
1. **Unpredictability in the Tail:** Neural networks make unpredictable scaling decisions when confronted with out-of-distribution traffic patterns (e.g., sudden DDoS attacks or unprecedented Black Friday surges), potentially scaling in during a crisis.
2. **Zero Explainability:** An ML model cannot provide a deterministic rationale for why it scaled. Telling an incident response team that *"the neural weights produced a 0.82 probability"* is unacceptable during a post-mortem.
3. **Training & Inference Overhead:** Running real-time inference and continuous model retraining inside a Kubernetes cluster consumes significant CPU and memory resources—the very resources the autoscaler is supposed to conserve.

KubePilot proves that **deterministic, policy-based architectures with sophisticated rule arbitration (PRAH) can solve complex autoscaling challenges without the fragility, compute cost, or opacity of machine learning**.

---

### 12.2 Operational Transparency & SRE Incident Response
For Site Reliability Engineers, mean time to resolution (MTTR) during outages is heavily dictated by observability. When a service crashes due to resource exhaustion, SREs must answer:
- *Did the autoscaler trigger?*
- *If not, why not? Was telemetry missing, was cooldown active, or was duration unmet?*
- *Did the cluster nodes have capacity to host new replicas?*

By generating atomic decision records with standardized rejection codes (`COOLDOWN_ACTIVE`, `HYSTERESIS_DEADBAND`, `SCALE_IN_CONSENSUS_VETO`, `INSUFFICIENT_CPU`), KubePilot eliminates guesswork, transforming autoscaling from an opaque source of instability into a fully transparent operational partner.

---

### 12.3 Reproducibility & Research Utility
In academic systems research, reproducibility is paramount. KubePilot's integration of authentic recorded telemetry datasets, deterministic replay mechanics, and RFC 4180 CSV exports establishes a benchmark framework for evaluating scaling policies. Researchers can run repeatable, identical experiments across identical time-series curves, providing an empirical platform for cloud optimization research.

---

# PART 13 — TECHNICAL LIMITATIONS & KNOWN ISSUES

In accordance with strict zero-trust reality auditing, this section details the genuine limitations, architectural boundaries, and known defects of KubePilot.

---

### 13.1 What KubePilot Does NOT Do
- **No Machine Learning or Prediction:** KubePilot is purely reactive and deterministic. It does not forecast future traffic patterns or predict workload trends.
- **No Vertical Autoscaling:** KubePilot scales the number of pod replicas (horizontal scaling). It does not dynamically resize pod CPU/memory limits in place (VPA).
- **No Node Provisioning:** KubePilot validates node capacity, but it cannot provision physical or virtual VM nodes. It relies on the cloud provider or Cluster Autoscaler to add nodes.
- **No Non-Deployment Workload Support:** KubePilot currently manages Kubernetes `Deployment` resources only. It does not scale `StatefulSet`, `DaemonSet`, or `Argo Rollout` objects.

---

### 13.2 Architectural & Integration Limitations

1. **Multi-Worker Gunicorn Prometheus Counter Reset Anomaly:**
   - *Technical Reality:* In the target sample application (`sample-web-app`), Gunicorn runs with 4 worker processes (`--workers=4`) using standard in-memory `prometheus_client` counters without `PROMETHEUS_MULTIPROC_DIR`.
   - *Operational Consequence:* Prometheus scrapes alternate across workers, interpreting differing counter values as counter resets. This generates artificial spikes in the calculated rate (reporting 300–600 RPS under zero load). Live autoscaling on RPS is unreliable unless the application is reconfigured to single-worker mode or configured with multiprocess metric shared directories.
2. **In-Cluster Container Image Drift:**
   - *Technical Reality:* In local Minikube setups, the in-cluster pods (`autoscaling-controller` and `autoscaling-dashboard`) run the image `autoscaling-framework:latest`. When source code in the host workspace is updated, the changes do not automatically reflect inside the cluster pods unless explicitly rebuilt into the Minikube Docker environment (`minikube docker-env`).
   - *Operational Consequence:* Running the dashboard inside Minikube on NodePort 30500 may return HTTP 404 on newer endpoints (`/replay`, `/api/export/decisions`) unless the container image is rebuilt. The local Python server (`python -m dashboard.app`) always serves the latest code.
3. **Single Controller Replica (Lack of Leader Election):**
   - *Technical Reality:* The controller deployment runs `replicas: 1`. It does not implement distributed leader election via the Kubernetes Lease API (`coordination.k8s.io`).
   - *Operational Consequence:* Running multiple controller pod replicas concurrently would lead to race conditions and duplicate scaling patches.
4. **Single-Node Minikube Context:**
   - *Technical Reality:* All live cluster verifications were performed on a single-node Minikube cluster using the Docker driver.
   - *Operational Consequence:* Multi-node cloud environments (EKS, GKE, AKS) with complex cross-availability-zone latency, inter-node network plugins (CNI), and complex pod topology spread constraints have not been live-tested.
5. **In-Cluster Deployment Default Dry-Run Mode:**
   - *Technical Reality:* The manifest `k8s/controller-deployment.yaml` sets `DRY_RUN="true"` and `ENABLE_LIVE_EXECUTION="false"`.
   - *Operational Consequence:* The in-cluster controller runs perpetually in simulation mode by default. Autonomous live scaling requires manual manifest edits or runtime toggling via the dashboard.

---

# PART 14 — COMPREHENSIVE FEATURE STATUS MATRIX

This matrix provides the verified, truthful status for every capability in KubePilot, categorized according to strict audit classifications:
- **Implementation:** Implemented, Partially Implemented, Proposed, or Not Implemented.
- **Testing:** Unit Tested, Integration Tested, Regressed, or Untested.
- **Live Verification:** Verified, Verified with Limitations, or Falsified / Unverified.

---

| Feature Module | Purpose | Implementation Status | Testing Status | Live Verification Status | Documented Limitations & Operational Constraints |
| :--- | :--- | :---: | :---: | :---: | :--- |
| **Kubernetes API Executor** | Scales Deployments via `/scale` and verifies rollout convergence | **Implemented** | Integration Tested | **Verified** | Deployment resources only; timeout defaults to 15.0s. |
| **Prometheus Telemetry Provider** | Queries PromQL instant vectors and validates signal freshness | **Implemented** | Unit & Integration Tested | **Verified with Limitations** | Multi-worker Gunicorn counter reset anomaly inflates RPS metric under multi-process setups. |
| **Declarative Policy Engine** | Ingests, validates, and evaluates YAML scaling policies with durations | **Implemented** | Unit Tested (18 tests) | **Verified** | Single-metric conditions per rule; duration gating tracked in controller memory. |
| **PRAH Arbitration Controller** | Deterministic rule prioritization, Availability-First, and consensus | **Implemented** | Unit & Integration Tested | **Verified** | Cooldown state held in memory; syncs with audit log on restart. |
| **Hysteresis Deadband & Delay** | Suppresses flapping via 5% deadband and 30s directional flip delay | **Implemented** | Unit Tested (9 tests) | **Verified** | Delays legitimate scale-in during rapid permanent drops. |
| **Anti-Thrashing Load Projection**| Projects metric load on target replicas before authorizing scale-in | **Implemented** | Unit Tested | **Verified** | Assumes linear metric distribution across pod replicas. |
| **Operational Guardrails** | Enforces min/max boundaries $[2, 10]$ and step limits $[+2, -1]$ | **Implemented** | Unit Tested (8 tests) | **Verified** | Integer step sizes only; percentage steps not supported. |
| **Capacity Validator** | Checks node allocatable resources and committed pod requests | **Implemented** | Unit Tested (12 tests) | **Verified** | Evaluates node requests conservatively; does not simulate complex topology spread. |
| **HPA Conflict Detection** | Rejects active scaling if native HPA targets the same deployment | **Implemented** | Integration Tested | **Verified** | Detects standard HPA resources; ignores custom third-party CRDs. |
| **Shadow Mode Evaluator** | Passive evaluation alongside native HPA without cluster mutations | **Implemented** | Unit Tested (6 tests) | **Verified** | Passive observer only; cannot assess latency impact of proposed replicas. |
| **Structured Decision Traces** | Atomic UUID traces with evaluated/rejected rules and reason codes | **Implemented** | Unit Tested (6 tests) | **Verified** | Stored in `logs/decisions.jsonl`; log rotation required for long-running deployments. |
| **Explainability Web Dashboard** | 8-page responsive Flask web UI with live polling and modal inspector | **Implemented** | Integration Tested | **Verified with Limitations** | Host Python server verified; in-cluster Minikube dashboard pod suffered image drift during audit. |
| **Authentic Telemetry Replay** | Chronological VCR playback of authentic experimental datasets | **Implemented** | Integration Tested (11 tests)| **Verified** | Replays recorded metrics; does not simulate dynamic workload feedback. |
| **Policy Comparison ("What-If")**| Side-by-side comparative simulation of candidate YAML vs. baseline | **Implemented** | Unit Tested (7 tests) | **Verified** | In-memory evaluation; computational time scales with dataset length. |
| **Decision Evidence Exporter** | Generates RFC 4180 CSV and formatted JSON evidence downloads | **Implemented** | Unit Tested (9 tests) | **Verified** | In-memory buffer generation; large datasets ($> 50\text{k}$) require streaming. |
| **Guarded Manual Scale Form** | Operator UI form for manual scaling through controller guardrails | **Implemented** | Integration Tested | **Verified** | Requires verified cluster connectivity; blocked if cluster is disconnected. |
| **System Health Diagnostics** | Independent verification of Prometheus and Kubernetes connectivity | **Implemented** | Integration Tested | **Verified** | Diagnostic cache expires after 5 seconds. |
| **Multi-Node Cluster Scaling** | Federated autoscaling across multi-node cloud clusters (EKS/GKE) | **Proposed** | Untested | **Not Verified** | Requires multi-node testing infrastructure and cloud provider credentials. |
| **Distributed Leader Election** | High-availability active-passive controller clustering via Lease API | **Proposed** | Untested | **Not Verified** | Controller currently runs as a single replica. |

---

# PART 15 — GUIDE METADATA & SOURCE OF TRUTH SUMMARY

This document concludes the comprehensive technical analysis of **KubePilot**. It represents the definitive architectural blueprint, operator manual, and single source of truth for Project 357 at Alliance University, Bengaluru.

### Summary of System Guarantees:
1. **100% Deterministic:** Zero machine learning, zero black-box heuristics, zero un-explainable decisions.
2. **Absolute Cluster Safety:** Replay and What-If simulations are mathematically isolated from live cluster actuation.
3. **Availability First:** PRAH strictly favors application availability during policy conflicts.
4. **Forensic Auditability:** Every scaling action and rejection reason code is permanently recorded in RFC-compliant JSONL and CSV formats.
5. **Empirically Verified:** Validated across 225 regression tests and authentic production benchmark recordings.
