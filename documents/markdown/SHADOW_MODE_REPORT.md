# KubePilot Phase 7: Shadow Mode Implementation & Verification Report

## Executive Summary
In Phase 7, a deterministic, lightweight **Shadow Mode** was designed, implemented, and verified for KubePilot. Shadow Mode enables KubePilot to continuously evaluate its multi-metric scaling policies, guardrails, and cooldown logic against live workload telemetry **without applying any mutating patches to the target Kubernetes deployment**, allowing it to safely observe and benchmark against a live Native Horizontal Pod Autoscaler (HPA).

All 9 requirements specified in the Phase 7 scope have been met and verified with **187 passing unit and integration tests**, plus live validation on local Minikube.

---

## 1. Architectural Changes & Key Components

### 1.1 Configuration & Execution Safety
- [controller/config.py](file:///c:/Users/SRIRAM/design_project/controller/config.py):
  - Added `shadow_mode: bool = False` to `ControllerConfig`.
  - Updated `is_live_execution_permitted()` to return `False` unconditionally whenever `shadow_mode=True`, guaranteeing zero accidental cluster mutation.
  - Exposed `shadow_mode` in `to_dict()`.

### 1.2 Isolated Simulation State Separation
- [controller/shadow.py](file:///c:/Users/SRIRAM/design_project/controller/shadow.py):
  - Implemented `ShadowEvaluator` with a dedicated, isolated `shadow_decision_controller: DecisionController`.
  - **State Separation Guarantee:** When KubePilot proposes a simulated scaling action in shadow mode, simulated scale-out and scale-in cooldowns are armed strictly on `shadow_decision_controller`. The live `decision_controller` cooldown timestamps remain `None`, preventing simulated actions from corrupting or delaying subsequent live execution.
  - Applies guardrails in dry-run mode (`is_dry_run = True`), verifying min/max bounds and step limits without mutating cluster state.

### 1.3 Non-Interference with Native HPA
- [controller/strategy_coordinator.py](file:///c:/Users/SRIRAM/design_project/controller/strategy_coordinator.py):
  - Added `get_hpa_state(target_name: Optional[str] = None)` querying Kubernetes `AutoscalingV2Api` for target HPA status (`desired_replicas`, `current_replicas`, `min_replicas`, `max_replicas`, `last_scale_time`).
  - Updated `coordinate_and_execute()`: In live mode, competing HPA presence triggers `OWNERSHIP_CONFLICT` rejection; in shadow mode, HPA presence is inspected as a benchmark peer, permitting passive evaluation while enforcing `dry_run=True` and `patch_applied=False`.

### 1.4 Structured Audit Logging
- [controller/decision_logger.py](file:///c:/Users/SRIRAM/design_project/controller/decision_logger.py):
  - Updated `_normalize_record()` and `log_cycle()` to accept `shadow_mode` and `shadow_comparison`.
  - When in shadow mode, decisions are permanently recorded with `mode: "SHADOW"`, `status: "SHADOW"`, `resulting_replicas: None`, and full comparison metadata.

### 1.5 Controller Routing
- [controller/main.py](file:///c:/Users/SRIRAM/design_project/controller/main.py):
  - Added `self.shadow_mode`, `self.shadow_evaluator`, and `set_shadow_mode(enabled: bool)`.
  - In `run_single_cycle()`: routes passive evaluation through `ShadowEvaluator.evaluate_cycle()`, automatically querying live HPA state and logging shadow comparison records.

### 1.6 Dashboard Observability Endpoints
- [dashboard/app.py](file:///c:/Users/SRIRAM/design_project/dashboard/app.py):
  - `GET /api/shadow`: Returns shadow mode activation state, summary agreement counts (`AGREE`, `DIVERGE_MAGNITUDE`, `DIVERGE_DIRECTION`, `KUBEPILOT_LEAD`, `HPA_LEAD`, `INDEPENDENT`), recent comparison history, and the explicit limitations statement.
  - `POST /api/controls/shadow-mode`: Toggles shadow mode on/off via JSON body `{"enabled": true/false}`.
  - `GET /api/status`: Includes `shadow_mode: true/false` and marks mode as `SHADOW_MODE` when active.

---

## 2. Comparison Engine Outcomes

The `ShadowEvaluator` deterministically classifies the delta between KubePilot's proposed target and the native HPA's desired replica count:

| Outcome Code | Condition | Explanation |
| :--- | :--- | :--- |
| `AGREE` | $KP_{target} = HPA_{desired}$ ($KP \ne HOLD$) | Both systems agree on the direction and exact replica count. |
| `DIVERGE_MAGNITUDE` | Both scale same direction, but $KP_{target} \ne HPA_{desired}$ | Both detected load change, but step sizing or metric calculations differ. |
| `DIVERGE_DIRECTION` | One scales out while the other scales in | Fundamental policy conflict or anti-flapping divergence. |
| `KUBEPILOT_LEAD` | $KP \in \{SCALE\_OUT, SCALE\_IN\}$ while $HPA = HOLD$ | KubePilot reacted earlier (e.g. RPS threshold or critical CPU spike). |
| `HPA_LEAD` | $HPA \in \{SCALE\_OUT, SCALE\_IN\}$ while $KP = HOLD$ | Native HPA reacted before KubePilot policy met duration/hysteresis conditions. |
| `INDEPENDENT` | No native HPA detected | KubePilot evaluated passively without any active HPA in the namespace. |

---

## 3. Verification & Test Results

### 3.1 Unit & Integration Suite (`tests/test_shadow_mode_phase7.py`)
| Test Name | Verified Functionality | Status |
| :--- | :--- | :--- |
| `test_shadow_evaluator_state_separation` | Simulated cooldown does not contaminate live controller state | **PASSED** |
| `test_shadow_comparison_outcomes` | Deterministic categorization of `AGREE`, `LEAD`, `DIVERGE`, `INDEPENDENT` | **PASSED** |
| `test_shadow_mode_avoids_hpa_ownership_conflict` | HPA presence does not block passive evaluation | **PASSED** |
| `test_shadow_mode_decision_logging` | Log output formats `mode='SHADOW'`, `status='SHADOW'`, `resulting_replicas=None` | **PASSED** |
| `test_dashboard_shadow_api` | `GET /api/shadow` exposes metrics, history, and limitations | **PASSED** |
| `test_dashboard_toggle_shadow_mode_endpoint` | `POST /api/controls/shadow-mode` toggles mode dynamically | **PASSED** |

### 3.2 Full Regression Suite
- **187 passed** out of 187 tests in `15.80s`.
- Zero regressions across Phase 1 (controller correctness), Phase 2 (telemetry), Phase 3 (safety guardrails), Phase 4 (deployment wiring), Phase 5 (observability), and Phase 6 (benchmarking).

### 3.3 Live Minikube Cluster Sanity Check
Applied `k8s/baseline-hpa.yaml` in `autoscaling-demo` namespace and ran single cycle of `AutoscalingController` with `shadow_mode=True`:
```json
{
  "Config shadow_mode": true,
  "Live execution permitted": false,
  "Live HPA detected": {
    "name": "sample-web-app",
    "min_replicas": 2,
    "max_replicas": 10,
    "desired_replicas": 2,
    "current_replicas": 2
  },
  "Record mode": "SHADOW",
  "Record status": "SHADOW",
  "Patch applied": false,
  "Shadow comparison": {
    "outcome": "KUBEPILOT_LEAD",
    "hpa_detected": true,
    "hpa_name": "sample-web-app",
    "hpa_desired": 2,
    "hpa_action": "HOLD",
    "kubepilot_action": "SCALE_OUT",
    "kubepilot_target": 3,
    "summary": "KubePilot proposes SCALE_OUT to 3 while HPA remains at HOLD (2). KubePilot triggered policy 'RPS_HIGH_TRAFFIC' earlier."
  }
}
```
Baseline HPA was subsequently cleanly deleted, leaving the cluster in its pristine baseline state.

---

## 4. Limitations of Shadow Mode

> [!WARNING]
> ### Crucial Operational Limitations
> 1. **Passive Observer Only:** Shadow Mode runs as a read-only, non-actuating observer. Simulated decisions do **not** mutate the Kubernetes Deployment replica count.
> 2. **Telemetry Decoupling:** In live mode, KubePilot scaling actions add or remove pods, directly changing subsequent per-pod telemetry. In shadow mode, observed telemetry reflects the **real workload managed by the native HPA** (or static load), so KubePilot's simulated decisions do not provide physical closed-loop feedback.
> 3. **Synthetic Cooldown:** Shadow cooldown timers operate on simulated timestamps. While they accurately reflect KubePilot's policy throttling logic, they cannot simulate Kubernetes pod provisioning latency, container startup times, or readiness probe delays.
> 4. **HPA Status Latency:** Comparisons rely on Kubernetes `AutoscalingV2Api` status fields (`status.desiredReplicas`), which are updated periodically by the Kubernetes `horizontal-pod-autoscaler` controller sync loop (typically every 15s). Short transient spikes may produce temporary `KUBEPILOT_LEAD` or `HPA_LEAD` classifications due to polling phase differences.
