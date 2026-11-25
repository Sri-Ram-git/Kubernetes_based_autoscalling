# KubePilot — Research Readiness Audit (HPA vs KubePilot/PRAH)

**Audit date:** 2026-11-13 | **Mode:** read-only (no code/config/cluster changes, no benchmarks run, Antigravity's 123 tests / 14 live checks **not** repeated)
**Reviewer stance:** senior Kubernetes researcher + IEEE reviewer. Constraints respected: no ML/AI/prediction/forecasting/sidecars; Kubernetes-first; Prometheus + PRAH + guardrails + K8s API; native HPA is the baseline.

**Evidence read:** `KUBEPILOT_PHASE2_LIVE_VERIFICATION.md`, `KUBEPILOT_COMPLETE_PROJECT_READINESS_AUDIT.md`, `controller/{decision_controller,main,telemetry,strategy_coordinator,kubernetes_executor,config}.py`, `policies/scaling-policies.yaml`, `k8s/baseline-hpa.yaml`, `scripts/{run_experimental_evaluation,lg_pod}.py`, `experimental_evaluation/{run_plan.json,raw/*,excluded_trials/*,calibration/*,logs/*}`, `documents/markdown/EXPERIMENTS_AND_EVALUATION.md`, `IEEE_Research_Evidence_Package*/paper_claims_matrix.md`, `README.md`. Everything below is traceable to those; where I **infer** rather than observe, I say so.

---

## 1. Overall research-readiness verdict

| Dimension | Verdict | One-line reason |
|---|:---:|---|
| Software implementation | 🟡 **Good prototype** | PRAH pipeline, guardrails, executor all work; but 3 correctness defects (§5) bias results. |
| Experimental validity | 🔴 **Not ready** | Existing raw data pre-dates Phase 1 fixes, has N=1 per cell, an unexplained 2.5× CPU-signal discrepancy between arms, and confounds. |
| Fairness of HPA-vs-KubePilot comparison | 🔴 **Not ready** | The two arms use different telemetry paths, different operating points (75 % vs 25–75 % dead zone), different step logic, and different metric sets. |
| Novelty / contribution | 🟡 **Narrow but defensible if re-framed** | "Priority arbitration + hysteresis" alone is *not* novel against HPA v2; an explainable, fail-safe policy layer is defensible *if measured*. |
| IEEE paper readiness | 🔴 **Not ready (≈ no manuscript, no valid results)** | No numeric result in the repo is currently safe to cite as an HPA-vs-KubePilot finding. |

**Bottom line:** *Phase 2 proves the software runs on a live cluster. It does not make the project research-ready, and "Phase 3: READY TO PROCEED" (Phase 2 §7) is premature.* Running the planned Phase 3 now would produce another dataset that cannot be defended. The work needed is mostly **experimental design and four small controller fixes**, not new features.

---

## 2. What Phase 2 actually established (and what it did not)

Phase 2 is a legitimate functional verification. It should not be read as validation of the research claims.

| Phase 2 claim | What the evidence really is | Research relevance |
|---|---|---|
| 14/14 live checks PASS | Checks #1–6 are dashboard/CRUD plumbing — irrelevant to the paper. | None |
| #10 "5 % deadband verified" | Done with a **simulated direction flip and injected CPU 24.0 %** via the API (Phase 2 §4 row 10), not an organic reversal under load. Proves the arithmetic, not the behaviour. | Weak |
| #12 "Live scaling 2→3→2" | Triggered by **manual `POST /api/workloads/scale`**, not by a PRAH decision from real telemetry. The autonomous loop (telemetry → PRAH → guardrail → patch → verify) under real load is **not shown in Phase 2**. | Weak |
| #14 "Telemetry failure recovery" | Injected `MISSING` via `/api/controls/simulate-metric`; no real Prometheus outage. | Weak |
| #11 capacity validation | Single-node 12-CPU Minikube; `delta=+2` trivially sufficient, `+500` trivially rejected. The guard is never *binding* in any realistic experiment. | Not testable on this rig |
| §5 "no competing controllers ever target the Deployment" | The report cites a status-flag check. In code, the live toggle in `dashboard/app.py` is **not** gated on HPA absence; the only protection is the per-cycle `StrategyCoordinator.check_competing_hpa()` which **fails open** on any exception (`except … return False, None`). The claim is operator-discipline, not enforced. | Medium |
| 123 tests pass | Unit/integration tests of logic. They cannot detect the §5 defects (they mock time, executor and Prometheus). | Necessary, not sufficient |
| "KubePilot is now fully functional … verified against all functional requirements" (§7) | Over-stated (see above). | — |
| "Phase 3: 10 paired trials across 5 workloads" (§7) | The harness default is `--pairs 2` over **6** profiles (`run_experimental_evaluation.py` `main()`, `run_plan.json: "pairs": 2`). Plan and report disagree. | Fix before running |

---

## 3. Architecture and design assessment

### 3.1 What is sound (keep)
- Clean separation: `telemetry → policy_engine → decision_controller (PRAH) → strategy_coordinator → guardrails → kubernetes_executor`; every cycle emits a structured, explainable `Decision` (competing proposals, selected policy, reason) — `decision_controller.py:43–60`, `decision_logger.py`.
- Fail-safe posture: unusable telemetry ⇒ `HOLD` (`decision_controller.py:173–194`); live execution off by default (`config.py` `dry_run=true`).
- Hard bounds (min 2 / max 10, step +2/−1) enforced independently of rules (`guardrails.py`).
- Harness strengths worth keeping: seeded randomized trial order, one controller owns the Deployment per trial, HPA deleted/verified absent before KubePilot trials, in-cluster load generator (avoids port-forward pinning), raw per-request/per-second data kept, excluded trials preserved rather than deleted. This is better practice than most student autoscaler papers.

### 3.2 Design weaknesses (ranked by research impact)

**D1 — Scale-in rules can fire against a busy system (arbitration has no veto).**
`policies/scaling-policies.yaml`: `MEM_LOW_USAGE` (prio 30, mem < 30 % ⇒ −1) and `CPU_LOW_LOAD` (prio 40, CPU < 25 %) are *independent* scale-in triggers. Arbitration (`decision_controller.py:233–275`) only compares **matched** proposals. If CPU = 60 % (no CPU rule matches) and memory is low (this app idles at 12–20 % memory — see `mem_pct` at trial start in `raw/*_samples.csv`), `MEM_LOW_USAGE` is the *only* matched proposal and wins by default ⇒ scale-in while CPU is mid-range. HPA's multi-metric rule (take the **max** of per-metric desired replicas) cannot do this: it scales in only if *all* metrics agree. This is a genuine safety regression of PRAH relative to HPA and is exactly the kind of thing a reviewer will find. Evidence of fallout: `variable_p2_KubePilot` and `reduction_recovery_p2_KubePilot` show scale-in events and `m8_reversals` of 1–2 while HPA arms show 0.

**D2 — The "5 % hysteresis" is redundant with the policy gap, so "H" in PRAH is not a measurable contribution as built.**
Scale-out is at > 75 %, scale-in at < 25 %. The 5 % deadband (`is_within_hysteresis_deadband`, `decision_controller.py:105–128`) applies **only on direction flips** and shifts the scale-in bound from 25 → 23.75. The real anti-flap mechanism is the 50-point dead zone plus the 30 s flip delay and 60 s cooldown. HPA v2 already provides a 10 % tolerance, `behavior.scaleDown.stabilizationWindowSeconds` (default 300 s) and per-period scale policies. Without an ablation showing the deadband changes outcomes, "H" is unsupported.

**D3 — Fixed-step threshold control vs HPA's proportional control (structural responsiveness gap).**
HPA computes `ceil(n × current/target)` and can jump several replicas per sync. KubePilot adds a fixed +1/+2 per ≥ 45–60 s cooldown (`policies` + `decision_controller.py:343–367`). Observed: `sustained_high_p2_HPA` reached 10 replicas (2→3→6→7→10, `raw/sustained_high_p2_HPA.json` events); a +1/+2-per-minute controller needs ≥ 4–5 minutes to do the same. A reviewer will say the framework is slower *by construction*, not by evidence. Either add a deterministic proportional step (pure arithmetic, no prediction) or state the trade-off explicitly as a stability-vs-speed design point and measure it.

**D4 — Unequal operating points make "cost" comparisons meaningless.**
HPA holds ≈ 75 % utilisation (fewer pods); KubePilot tolerates anything in 25–75 % (more pods when load falls, fewer when it rises slowly). With no replica-seconds metric (§7), any "KubePilot used fewer/more pods" statement is uncontrolled.

**D5 — Telemetry-path confound (policy vs plumbing).**
HPA reads metrics-server (≈ 15 s resolution); KubePilot reads Prometheus with `rate(...[1m])` (`telemetry.py:445–467`), a 60 s window, evaluated every 10 s. A ~30 s average lag difference is independent of PRAH. The previous audit documented this (C7 refuted). Any result is "HPA+metrics-server vs KubePilot+Prometheus-1m", not "HPA vs PRAH", unless the telemetry path is controlled (§8 E4/E7).

**D6 — The PromQL layer silently changes semantics via `or` fallbacks and has validity risks.**
`build_metric_queries()` (`telemetry.py:440–467`):
- The CPU query falls through `or`-chains to (a) CPU as % of CFS quota/limit, (b) raw `rate()*100` (% of **one core**, not % of request), then (c) app-level metric. A fallback silently changes units and the threshold meaning (75 % of request ≠ 75 % of a core).
- No `container!=""` / `container!="POD"` filter on `container_cpu_usage_seconds_total`. cAdvisor emits a pod-level aggregate series (`container=""`) in addition to per-container series; unfiltered `sum(rate())` can double-count. **I cannot confirm this from files alone** — it must be checked against the live series before any CPU number is trusted (§6 finding F1).
- `pod_cpu_request_cores=0.1` is hard-coded rather than read from the Deployment.
- Pod count uses `count(count by (pod)(...))`, which includes terminating/not-yet-ready pods.
- `http_requests_per_second` is **namespace-wide total** (`sum(rate(sample_app_requests_total{namespace=…}[1m]))`), yet the policy is described and thresholded as "per pod" (150 rps/pod). Max observed throughput in all trials is ≈ 20 rps total, so `RPS_HIGH_TRAFFIC` can **never fire**.
- Result: in every experiment so far the "multi-metric" framework was effectively **CPU (+ accidental memory)**.

**D7 — Telemetry fallback is over-broad (availability risk).**
`decision_controller.py:161–194`: the loop marks *any* unusable metric in the dict as a reason to `HOLD`, although the comment says "evaluated by policies". If the RPS or memory series goes `MISSING` (e.g. app not scraped), a CPU ≥ 90 % emergency is also held. For a framework whose selling point is fail-safe behaviour, the safe default should be *per-policy* (a rule whose metric is unusable is skipped/neutral; scale-**in** is blocked, scale-**out** on healthy metrics still allowed).

**D8 — Synchronous, blocking actuation.**
`KubernetesExecutor.execute_scaling` blocks the control loop until `ready==desired` or `verification_timeout_seconds=15.0` (`kubernetes_executor.py:74, 372`). During a scale-out, no telemetry is evaluated for up to 15 s. HPA is a level-triggered reconciler and does not need this; "verified execution" is an engineering safeguard with a measurable cost and a bug (§5 B1), not an inherent advantage.

**D9 — Capacity pre-check is a heuristic that the rig cannot exercise.**
`capacity_validator.py` compares node allocatable vs committed requests. It ignores ResourceQuota, affinity/anti-affinity, topology spread, fragmentation across nodes, and Cluster Autoscaler interplay. On one 12-vCPU node it never binds. The claim "Pre-Scaling Capacity Guardrail" (C4) is **untestable** in the current environment.

**D10 — Ownership safety is advisory.**
`check_competing_hpa()` swallows exceptions and returns "no conflict" (fail-open), and nothing prevents another actor (the harness `kubectl scale`, a second controller replica) from writing `spec.replicas`. Single replica, no leader election, in-memory cooldown/breach state (lost on restart). For a paper this is a P2 limitation to *declare*, not necessarily fix.

---

## 4. Genuine research contribution and novelty

### 4.1 Honest comparison with what Kubernetes already does (no external citations asserted — a literature search is still required, see §9)
HPA `autoscaling/v2` already supplies: multiple metrics with max-of-proposals semantics, tolerance band, `behavior` scale-up/scale-down policies and stabilization windows, min/max replicas. Event-driven scalers (e.g. KEDA-style) and custom-metrics adapters extend metric sources. **None of these is claimed as the contribution of KubePilot, and the paper must not imply HPA lacks them.**

| Component | Verdict | Reasoning |
|---|:---:|---|
| Rule-based thresholds on Prometheus metrics | Standard engineering | Any HPA + custom/external-metrics setup does this. |
| Priority-based arbitration (PRAH "PR") | **Weak novelty; a design trade-off** | HPA's max-of-metrics already gives "scale-out wins". Priority only matters for scale-in/scale-out *conflicts* — conflicts that exist because KubePilot models scale-in as independent rules (D1). To be a contribution it must be shown to (a) resolve conflicts HPA cannot express *and* (b) not regress safety. |
| Hysteresis (PRAH "H") | Standard mechanism, re-labelled | HPA tolerance + stabilization are equivalent in intent. Only publishable as an ablated component with measured effect (D2). |
| Guardrails (bounds, step limits) | Standard engineering | HPA has min/max and `behavior.policies`. |
| Fail-safe HOLD on bad telemetry | Standard good practice; **potentially differentiating if measured** | HPA also refuses to act without metrics, so "HPA can't do this" is *false* — compare behaviour under a controlled outage instead. |
| Readiness-verified actuation | Engineering (and currently buggy) | Not a research claim. |
| Pre-scale capacity check | Heuristic; untestable here | See D9. |
| Per-decision explainability / audit trail (competing proposals, selected policy, reason, guardrail result) | **Most defensible differentiator** | HPA exposes only conditions/events. Needs a defined, measured property (e.g. % of scaling/hold decisions with a complete machine-readable justification; operator time-to-diagnose is out of scope). |
| "No ML, deterministic, reproducible" | A *constraint*, not novelty | Valuable framing for predictability/safety, nothing more. |

### 4.2 Defensible contribution (if and only if re-framed and measured)
> *A deterministic, explainable policy-coordination layer over Deployment replicas whose conflict-resolution, anti-flap and fail-safe semantics are explicit and auditable — evaluated against native HPA on **stability, safety under degraded telemetry, scaling cost and responsiveness**, with an ablation of each PRAH component.*

This is a **systems/engineering-evaluation paper** (workshop or applied-track conference), **not** a "we beat HPA" paper. Current data cannot support superiority on responsiveness (D3, D5) and may not support it on cost or stability.

### 4.3 Claims that must be dropped or rewritten now
- "KubePilot reacts faster than HPA" — refuted by the repo's own data (previous audit C6/C7) and contradicted by the structure in D3/D5.
- "5 % hysteresis prevents flapping" — unsupported until ablated (D2).
- "Multi-metric" — until the RPS rule is attainable and memory/CPU conflicts are actually exercised (D6), and until compared with **HPA on CPU + memory**, which HPA supports natively.
- README claims not backed by code: "p95 latency, 5xx error rate" telemetry (only 3 queries exist in `build_metric_queries`), "asymmetric cooldowns (60 s up / 180 s down)" (policy file uses symmetric 60 s), "mathematical target functions", "intelligent" (conflicts with the no-AI framing).

---

## 5. Critical gaps (ranked)

### P0 — blocks any valid HPA-vs-KubePilot result

| ID | Gap | Evidence (file / function / data) | Why it blocks |
|---|---|---|---|
| **B1** | **A verification timeout disables cooldown ⇒ runaway scale-out.** `main.py:227` records cooldown only `if exec_res.success and guardrail_res.action == "EXECUTE"`. On a rollout-verification timeout the executor has already patched `spec.replicas` but returns `success=False`, so no cooldown is armed and the next 10 s cycle scales out again. | `raw/variable_p2_KubePilot.json`: four consecutive `SCALE_OUT` executions with *"readiness verification timed out"* (15.4–16.3 s each); events at t = 41.2, 58.2, 74.5, 92.5 s ⇒ 2→4→6→8→10 in 51 s, spacing 16–18 s, well inside the 45–60 s cooldowns. | The controller's headline safety property (cooldown) is violated in exactly the stress scenarios used for comparison. Direct bias in replicas, reversals and cost. |
| **B2** | **Unexplained 2.5× difference in the CPU signal for the *same* load.** Same scenario, same seed, same start state (2 pods), same PromQL: HPA arm CPU 121–168 % at 2–3 pods with ≈ 19 rps; KubePilot arm plateaus at ≈ 60 % at 2 pods with ≈ 19 rps. Memory at start also differs (20.6 % vs 59.1 %). | `raw/sustained_high_p2_{HPA,KubePilot}_samples.csv` (cpu_pct, mem_pct, rps_prom columns). KubePilot never crossed 75 %, so it never scaled; HPA reached 10 replicas. | Either the offered load/pod state was not equivalent, or the CPU measurement is unreliable (D6 double-count / pod counting). Until root-caused, **no scaling-count comparison is interpretable**. |
| **B3** | **Trials are not independent / not reset to identical state.** `Rig.reset()` scales to 2 and waits for CPU < 20 % but does **not** recreate pods; memory at trial start ranges 12 %–81 % (`mem_pct` first samples across all trials). | Example: `low_p1_KubePilot` scaled 2→3 at t = 41 s with CPU ≤ 10 % — the series shows `mem_pct` = 81.3 % (> 80 % `MEM_HIGH_USAGE` threshold) until the new pod arrives, then drops to 50 %. **Inference** (decision record not saved per trial): leftover memory state from earlier trials triggered a scale-out under an idle CPU load. HPA (CPU-only) is blind to it. | Cross-trial carry-over decides outcomes. Also means KP and HPA see different metric inputs by design (memory rule) — §6 F3. |
| **B4** | **Existing raw data is from the pre-Phase-1 code and mixes software states.** Raw files are dated 2026-11-06; Hysteresis deadband, Gunicorn image, loadgen persistence were added afterwards (`git status`: modified, uncommitted). `variable_p1_KubePilot` and `reduction_recovery_p2_KubePilot` are untracked (new) and were produced after the last commit, while their partner arms are older. | `git status`, file mtimes, `app/Dockerfile` diff (single process → Gunicorn ×4). | Datasets cannot be pooled or paired. All must be regenerated against a frozen commit/image (record digest). |
| **B5** | **Sample size is N = 1 per cell.** `run_plan.json`: 2 pairs × 6 profiles = 12 planned pairs; only 4 pairs are complete and valid (`low_p1`, `moderate_p2`, `sustained_high_p2`, `variable_p1`), plus the separate `decreasing_t1` pair. `spike` — the headline scenario — has **no** valid pair (both `spike_p2` arms excluded). | `experimental_evaluation/raw`, `excluded_trials`, `calibration`. | No variance, no inference. Spike is only available as calibration data (`spike_*_t1`, not for reporting). |
| **B6** | **Possible concurrent runners contaminated the cluster.** `variable_p2_KubePilot` has an event `8→2` at t = 238.7 s — impossible under `max_scale_step_down = 1` — and its file mtime (14:52) coincides with `decreasing_KubePilot_t1` (14:52), a different script/log (`logs/run_decreasing.log`). **Inference:** another process reset/scaled the Deployment mid-trial. | `raw/variable_p2_KubePilot.json` events; mtimes. | Needs a lock file and per-trial provenance; trial must be rejected. |
| **B7** | **HPA arm is not configured to a stated, matched behaviour.** `k8s/baseline-hpa.yaml` has no `behavior:` block ⇒ default 300 s scale-down stabilization and proportional scale-up, while KubePilot uses 60 s cooldown and ±1/2 steps. | `baseline-hpa.yaml`; `reduction_recovery` profile has a 115 s low segment, shorter than HPA's 300 s window. | Scale-in comparison is predetermined by configuration, not by algorithm. |

### P1 — required for a credible paper

| ID | Gap | Evidence |
|---|---|---|
| **G1** | Scale-in veto/consensus missing (D1). | `scaling-policies.yaml`, `decision_controller.py:233–275` |
| **G2** | Over-broad telemetry fallback (D7). | `decision_controller.py:161–194` |
| **G3** | PromQL semantic fall-through, missing container filter, hard-coded request, namespace-wide RPS labelled per-pod (D6). | `telemetry.py:440–467` |
| **G4** | RPS rule unreachable at this workload (max ≈ 20 rps vs 150) ⇒ multi-metric/arbitration never exercised. | all `rps_prom` columns |
| **G5** | No baseline with equal metric access (HPA on CPU+memory) ⇒ "multi-metric advantage" would be a strawman. | `baseline-hpa.yaml` is CPU-only |
| **G6** | Reaction-time metric invalid outside step profiles: `variable_p1_HPA` reports `reaction_s_first_out = −14.99 s` (scaled 15 s *before* the nominal onset at 30 s), `low_p1_HPA` scaled at 74 s under constant load ⇒ events are noise-/state-driven, not load-driven. | `raw/variable_p1_HPA.json`, `low_p1_HPA.json` |
| **G7** | No ablations (PRAH-full vs without arbitration, without hysteresis, without capacity check). | none exist |
| **G8** | Trials too short for the claims: 240 s trials vs HPA 300 s scale-down window ⇒ "orderly downscaling / reversal" claims (C9) unobservable; reversals recorded as 0 for the wrong reason. | `run_experimental_evaluation.py` `make_profile` |
| **G9** | Controller runs on the host (Python on Windows, Prometheus via `localhost:9090` port-forward, 1.5 s timeout) during experiments, while Phase 2 tested the in-cluster Deployment. A Prometheus read-timeout already aborted a run (`logs/run_random.log`). | `run_experimental_evaluation.py` `Rig`; `logs/run_random.log` |
| **G10** | Closed-loop, fixed-worker load generator: offered load drops when latency rises (coordinated omission), "level" ≠ req/s, burn cost per request not calibrated; loadgen shares the single 12-vCPU node with Prometheus, controller and pods. | `lg_pod.py`, `burn()` |

### P2 — nice to have / declare as limitations
In-memory cooldown/breach state and no HA/leader election (D10); fail-open HPA check (D10, but see E-list: cheap to make fail-closed); `now or time.time()` treats `now=0.0` as unset (`decision_controller.py:151,…`); dashboard cleanup, range queries, `kube-state-metrics`, auto-rollback (all listed in the previous audit) — **none improves research validity; defer**.

---

## 6. Implementation status — based on actual evidence

| Item | Status | Evidence |
|---|:---:|---|
| Telemetry via Prometheus (3 metrics) | ✅ works / ⚠ unvalidated semantics | Phase 2 #7–8 (idle values); D6 / B2 |
| Policy engine (YAML, duration persistence) | ✅ | tests; `policy_engine.py` |
| PRAH arbitration + tie-break | ✅ logic / ⚠ design (D1) | `decision_controller.py:233–275` |
| 5 % metric deadband | ✅ implemented (post-Nov 12) / ❌ not evidenced to matter | `decision_controller.py:92–128, 312–341`; D2 |
| Cooldown | ⚠ **defective on verification timeout** | B1 |
| Guardrails | ✅ | `guardrails.py` |
| Capacity validator | ✅ code / ❌ untestable on this rig | D9 |
| K8s executor + rollout verification | ✅ / ⚠ blocking, 15 s timeout | D8, B1 |
| Ownership exclusion | ⚠ advisory, fail-open | D10 |
| Dashboard / CRUD | ✅ (irrelevant to paper) | Phase 2 #1–6 |
| In-cluster autonomous loop under real load, end-to-end | ⚠ seen only in research harness (host-run) | G9 |
| HPA-vs-KubePilot dataset | ❌ **no citable data** | B2–B6 |
| IEEE manuscript | ❌ none | `research/` holds only `evidence/` (old Nov 5 runs) |

**Unresolved factual flags I could not close without running anything (listed so they are not forgotten):**
F1 container-series double-count in CPU PromQL; F2 cause of 8→2 event (B6); F3 whether KubePilot arm's memory rule drove scale-outs in other trials (needs the per-cycle decision log, which the harness does **not** save per trial).

---

## 7. Experimental readiness and missing measurements

### 7.1 Readiness checklist
| Requirement | Ready? | Note |
|---|:---:|---|
| Same workload/image/requests/limits both arms | ❌ | image changed mid-campaign (B4); pods not recreated (B3) |
| Same telemetry path or controlled for | ❌ | D5 |
| Same operating point / documented rationale | ❌ | D4, D3 |
| Single controller owns target | ✅ procedure / ⚠ enforcement | D10 |
| Randomised order, seeds | ✅ | `run_plan.json` |
| Identical start state per trial | ❌ | B3 |
| Statistical power | ❌ | B5 |
| Pre-registered exclusion rule | ⚠ exists (`telemetry_coverage ≥ 0.8` and `pod_connected_all_samples`) but was applied post hoc and removed the whole `spike_p2` pair | state it in advance; report all exclusions |
| Provenance recorded per trial (git SHA, image digest, policy hash, HPA spec, K8s/Prom versions, node spec) | ❌ | not in `summary` |
| Concurrency lock for runners | ❌ | B6 |

### 7.2 Metric review (M1–M9 of the previous audit) — keep / redefine / drop
| Metric | Action |
|---|---|
| M1 decision latency | **Drop as a comparison.** HPA exposes no decision timestamp. Report KubePilot's compute+query overhead as a *controller-overhead* number only. The comparable quantity is **time from load step to first `spec.replicas` change**, measured identically for both arms. |
| M2 execution time (patch→ready) | Keep; define from the API `spec.replicas` change to `readyReplicas ≥ target`, per event, both arms (already symmetric). Add pod-startup breakdown (scheduled/pulled/started/ready) from pod conditions so executor time is not confused with image/startup time. |
| M3–M5 latency / throughput / error | Keep but fix the load model (open-loop or at least report offered vs achieved load). Add an explicit **SLO** (e.g. p95 < X ms, error < 1 %) and report **SLO-violation seconds**. |
| M6 CPU utilisation | Keep **from a single instrument for both arms** (metrics API *and* Prometheus logged together — see B2). |
| M7 memory | Keep (only meaningful if memory policies are in the experiment). |
| M8 reversals | Keep; requires trials ≥ 600 s so HPA windows and KubePilot cooldowns both expire; add total scaling actions and replica-trajectory total variation (Σ|Δreplicas|). |
| M9 verification success | **Not a comparison** (HPA has none). Report as KubePilot property **including timeout rate** (currently non-zero — B1). |

### 7.3 Missing instrumentation (essential only)
1. **Replica-seconds (∫ replicas dt)** and mean replicas — the cost metric; absent from `summarize()`.
2. **Over/under-provisioning time** relative to a calibrated "required replicas" for each load level (calibrate per-pod capacity once, offline).
3. **SLO-violation seconds** and **time-to-recover** after each load step.
4. **Per-cycle decision log saved with each trial** (selected policy, all proposals, HOLD reason, metric values/status). Currently only execution dicts are stored (`save()` writes summary/samples/requests).
5. **Both metric sources logged in every trial for both arms** (metrics-server value HPA uses + Prometheus value KubePilot uses).
6. **Provenance block** per trial (commit SHA, image digest, policy file hash, HPA YAML, K8s/Prometheus versions, node allocatable).
7. **Controller overhead**: KubePilot pod CPU/memory vs baseline (HPA lives in kube-controller-manager; do not claim "zero overhead").
8. **Fault-injection marker** events (start/stop of Prometheus or metrics-server outage) for the fail-safe experiment.

---

## 8. Reports containing estimated/unsupported results — must **not** be cited as findings

| File | Problem | Action |
|---|---|---|
| `documents/markdown/EXPERIMENTS_AND_EVALUATION.md:96,108` | Still states "43.0 s vs **<1.0 s (0.0 s)**", "43 s faster reaction", "responded within <1.0 s". Previous audit identified this as an offset-subtraction artifact + Prometheus residual bleed-through. **Not fixed in the working tree** (file is unmodified in `git status`). | Remove/replace before any release; this is the single most dangerous sentence in the repo. |
| `IEEE_Research_Evidence_Package*/paper_claims_matrix.md` (C3, C7, C8) | C3 marks a "5 % hysteresis band" verified on 2026-11-05 — the band did not exist in code until after 11-12. C7/C8 conclusions reversed by later data. | Mark superseded. |
| `IEEE_Research_Evidence_Package*/results_analysis.md`, `experiment_summary.csv`, `research/evidence/*`, `research_evidence/*` | Generated by pre-fix harness (single-process app, short 20–55 s trials, no quiescence, 0-reversal artifacts). | Archive as "development evidence – not citable". |
| `experimental_evaluation/calibration/*` | Explicitly calibration (N=1). | Not reportable. |
| `experimental_evaluation/raw/*` (current) | Pre-Phase-1 code, N=1, unresolved B2/B3/B6. | Treat as pilot; do not tabulate as results. |
| `KUBEPILOT_PHASE2_LIVE_VERIFICATION.md` §1, §7 | "fully functional … verified against all functional requirements"; "Phase 3 READY". | Qualify per §2. |
| `README.md` | Claims p95/5xx telemetry, 60 s/180 s asymmetric cooldowns, "mathematical target functions". Not in code/policies. | Correct. |
| `KUBEPILOT_COMPLETE_PROJECT_READINESS_AUDIT.md` | Date-stamped 11-12 (114 pass/1 skip; policy delete & deadband "missing") — now stale; its "auto-rollback / range queries / kube-state-metrics" recommendations are not research-essential. | Note as superseded. |

---

## 9. IEEE paper readiness

| Section | State |
|---|---|
| Manuscript (IEEEtran) | **None** |
| Problem statement / gap vs HPA v2 | Not written; must be framed per §4.2 |
| Related work | **Not done.** I did not search the literature and assert no references. A proper survey (HPA/VPA/KEDA-style scalers, threshold/rule-based and control-theoretic autoscalers, Kubernetes autoscaling evaluations) is required; do **not** cite from memory. |
| Method (PRAH formalisation) | Needs a precise formal definition (inputs, proposal set, arbitration order, flip-delay, deadband, cooldown, guardrail, HOLD semantics) — currently only prose in docstrings. Include the policy set as a table and the exact HPA spec. |
| Evaluation | Not possible with current data (§5–7). |
| Threats to validity | Single-node Minikube/Docker-on-WSL2, one synthetic workload, closed-loop load, different telemetry paths, one policy set — must be listed. |
| Reproducibility | Partial (`EXPERIMENT_REPRODUCIBILITY_GUIDE.md`, seeds); needs frozen commit + image digest + one command. |

**Venue realism:** a workshop/short applied paper on *"explainable, fail-safe, rule-based replica coordination vs native HPA"* is attainable. A claim of performance superiority is not currently supportable and should not be the thesis.

---

## 10. Minimum essential improvements (do only these)

**Controller (4 small fixes; no new features):**
- **E1 (B1)** Arm the cooldown whenever a patch was *applied* (success or verification-timeout), and refuse a new scale-out while a previous rollout is unconverged (or back off). Files: `main.py:227–235`, `kubernetes_executor.py` result semantics. Add a regression test that a timed-out scale-out still starts cooldown.
- **E2 (D1/G1)** Scale-in must require *no* scale-out-direction rule near its threshold and *all* applicable scale-in metrics satisfied (consensus), or drop `MEM_LOW_USAGE`. Alternative deterministic check: scale in only if post-removal utilisation `v·n/(n−1)` stays below the scale-out threshold minus band (plain arithmetic, not forecasting).
- **E3 (D7/G2)** Evaluate telemetry validity per policy, not globally: a rule with unusable metric is skipped; scale-in is blocked when any referenced metric is unusable; scale-out on valid metrics proceeds.
- **E4 (D6/G3)** Make PromQL strict: single definition per metric, no unit-changing `or` fallbacks (return INVALID instead), add `container!=""`, read the CPU request from the Deployment, make RPS per-pod (÷ ready replicas) or rename it. **First** verify F1/B2 against live series (read-only queries).

**Experiment design (the bulk of the remaining work):** items E5–E12 in the roadmap below.

Not recommended now: new dashboard features, rollback, range queries, kube-state-metrics, HA, ML of any kind.

---

## 11. Step-by-step roadmap

**Phase R0 — Freeze and quarantine (½ day)**
1. Commit current work; tag `kubepilot-eval-v1`. Record image digest. Move old evidence packages and current `experimental_evaluation/raw` to `archive/pilot_not_citable/`.
2. Fix/remove the §8 claims (start with `EXPERIMENTS_AND_EVALUATION.md:96,108`, README, claims matrices).

**Phase R1 — Resolve measurement validity (1 day, read-only first)**
3. Root-cause B2 (F1): compare, for the same pods, Prometheus CPU vs `kubectl top`/metrics API vs expected burn load; log both always.
4. Calibrate per-pod capacity (req/s or burn workers a pod sustains at 75 % request-CPU); define "required replicas" per load level. This replaces ad-hoc "level 1–8" profiles.

**Phase R2 — Controller fixes (1–2 days)** — E1–E4 with unit tests (extend `tests/test_hysteresis.py`, `tests/test_kubernetes_executor.py`, `tests/test_decision_controller.py`).

**Phase R3 — Harness repair (1–2 days)**
5. Per-trial fresh state: `rollout restart` + warm-up + readiness, then quiescence check on *both* metric sources.
6. Single-runner lock file; abort if Deployment replicas change outside the trial owner.
7. Per-trial provenance + per-cycle decision log + metrics-server/Prometheus dual logging + replica-seconds/SLO/time-to-recover computation.
8. Run KubePilot in-cluster as deployed (or document and justify host-run); fix the 1.5 s Prometheus timeout fragility.
9. Open-loop (constant arrival rate) generator, or report offered vs achieved rate and justify closed-loop.

**Phase R4 — Define arms and ablations (½ day)**
10. Arms (state each in the paper): **HPA-default** (CPU 75 %), **HPA-matched** (`behavior` aligned to KubePilot cooldown/step), **HPA-CPU+memory** (fairness for any multi-metric claim), **KubePilot-as-designed**, **KubePilot-matched-telemetry** (same CPU window as HPA to isolate policy from telemetry), and ablations **PRAH−hysteresis**, **PRAH single-rule (no arbitration)**.
11. Scenarios (trim to what supports claims): step-up (the old "spike", ≥ 3 min after the step), sustained high, step-down/recovery **≥ 600 s**, variable/bursty, plus two **claim-specific** tests: (a) CPU-vs-memory conflict workload (memory-leaking endpoint) where arbitration matters, and (b) **fault injection**: stop Prometheus (KubePilot) / metrics-server (HPA) mid-load and compare behaviour. Capacity-guard test: constrain a ResourceQuota/small node so scale-out would go Pending.
12. Pre-register primary metrics (≤ 4): SLO-violation seconds, replica-seconds, time-to-first-action / time-to-recover after step, scaling actions + reversals. Everything else secondary. Pre-register exclusion criteria.

**Phase R5 — Execute (1–3 days of cluster time)**
13. Pilot (N = 3) to check variance and the rig; fix only what the pilot proves broken, then freeze.
14. Full campaign: **N ≥ 10 paired trials per scenario** (more for the high-variance ones), randomized order, same session blocks. Keep every excluded trial with its reason.

**Phase R6 — Analysis (1–2 days)**
15. Report median/IQR + bootstrap CIs; paired non-parametric tests (e.g. Wilcoxon signed-rank) with effect sizes and multiplicity control; show full replica-trajectory plots; report negative results (e.g. slower scale-up) plainly.
16. Reconcile every number in the paper to a raw file via script (`scripts/analyze_and_report.py` pattern); no hand-typed results.

**Phase R7 — Paper (1–2 weeks)**
17. Literature search (real, verified references). 18. Formal PRAH definition and policy table. 19. Evaluation with threats to validity. 20. Limitations stated: single node, synthetic workload, in-memory controller state, advisory ownership, capacity heuristic.

---

## 12. Final honest assessment

- The engineering is real and more careful than most prototypes (explainable decisions, hard bounds, fail-safe default, thoughtful harness design).
- The **current numbers are not evidence**: they are N=1, pre-fix, internally inconsistent (B2), carry state across trials (B3) and contain a controller bug that manufactures scale-outs (B1).
- The **contribution is thin if framed as "better autoscaling"** and credible if framed as **"auditable, deterministic, fail-safe policy coordination with measured cost/stability trade-offs"** — and only after PRAH's own weaknesses (scale-in veto, blocking actuation, fixed steps) are fixed or openly measured.
- Two outcomes should be accepted in advance: (1) HPA may be faster and cheaper on pure CPU workloads; (2) the deadband may show no measurable effect. A paper that reports those honestly is publishable; one that hides them is not.
