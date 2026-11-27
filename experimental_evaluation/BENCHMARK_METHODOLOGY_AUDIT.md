# KubePilot vs Native HPA: Benchmark Methodology Audit and Upgrade

Date: 26 Nov 2026 · Scope: `scripts/run_experimental_evaluation.py` (runner), `scripts/lg_pod.py` (load generator),
`scripts/analyze_and_report.py` / `scripts/compute_report_metrics.py` (old analysis), raw evidence in
`experimental_evaluation/raw/`, report Tables 5.1, 6.4, 8.4 and 8.6.

Labels used throughout: **MEASURED** (read from instrumentation), **CALCULATED** (derived from measured
series with a stated reference model), **NOT AVAILABLE** (no instrumentation exists; never imputed),
**RECOMMENDATION** (not yet implemented).

---

## 1. Current state of the evidence

| Campaign | Profiles | Pairs | Trials | Valid | Notes |
|---|---|---|---|---|---|
| `final` | spike, variable, sustained_high | 1 | 6 | 6 | Memory query defect (values > 100 %); superseded |
| `v2` | low, moderate, spike, sustained_high, reduction_recovery, variable | 3 | 36 | 36 | Current measurement code; primary dataset |
| `r9` | spike, variable, sustained_high | 3 | 18 planned | in progress | Same seed (357) as v2 → exact replay of v2 profiles; reproducibility check |

Older untagged / `phase6` files predate the telemetry fixes and are excluded from analysis.

All 36 v2 trials pass the re-validation in `scripts/research_benchmark.py` (§4). The r9 run was
not interrupted, and none of its files were modified.

## 2. Weaknesses found and how each was handled

| # | Weakness | Impact | Action | Status |
|---|---|---|---|---|
| W1 | **Closed-loop load generator.** Each worker sleeps after a response, so offered load falls when latency rises (coordinated omission). | Tail latency is understated for the slower system; throughput is not an independent variable. Both systems are affected the same way, so the comparison is fair but the absolute percentiles are optimistic. | Throughput is reported as a *context* metric; the light-probe percentile is reported separately because it is the closest to user-visible queueing. | RECOMMENDATION: open-loop (scheduled-arrival) generator for the next campaign. |
| W2 | **Small n** (3 pairs per scenario). | Per-scenario CIs are wide; per-scenario significance tests are meaningless. | Per-scenario results reported as descriptive (mean, SD, 95 % t-CI). Inference only on pooled pairs (n = 16–18), Wilcoxon signed-rank with Holm correction. | RECOMMENDATION: 5 pairs (report protocol §8.9); the runner resumes, so `--pairs 5` adds only the missing trials. |
| W3 | **Decision latency** stored only as mean/median/max per trial; includes the Prometheus HTTP round trip. | No percentiles; the value is "telemetry + decision", not pure PRAH cost. | Runner now also saves per-cycle values (`m1_decision_latency_ms_samples`, additive change). Analysis reports p95 when present. Definition updated to "telemetry fetch + policy evaluation + arbitration". HPA stays NOT AVAILABLE. | Fixed for future trials. |
| W4 | **Scaling response time** was one number mixing two mechanisms. | Hid where the difference comes from. | Split into *detection* (load onset → desired change) and *actuation* (desired → ready). Response = detection + actuation. | Fixed (analysis). |
| W5 | **Execution reliability censoring.** Events started < 120 s before trial end were counted as failures. | Penalised whichever controller scaled late in the trial (e.g. old `final` HPA variable = 33 %). | Censored events are excluded and counted separately. | Fixed (analysis). |
| W6 | **Report efficiency formula** (required ÷ provisioned) exceeds 100 % when under-provisioned, so "higher is better" is wrong past 100 %. | Misleading ranking. | Headline efficiency = Σ min(required, ready) / Σ ready (100 % = no idle capacity). The report's ratio is kept as *demand/supply* (context). Under- and over-provisioned time are reported separately. | Fixed (analysis). |
| W7 | **Reference model for "required replicas"** uses the HPA formula on the observer's instantaneous CPU (1 m rate). | Accuracy and efficiency are measured against an HPA-shaped yardstick; HPA itself decides on metrics-server windows, so part of its "inaccuracy" is observation lag. | Stated explicitly as CALCULATED; ±1 replica tolerance; a time-averaged tracking error (MAE) added as a second, event-independent measure. | Documented limitation. |
| W8 | **Memory unit.** Runner records % of limit (256 Mi); report defines % of request (128 Mi). | Values would be half of the report definition. | Converted ×2 in analysis; provenance noted. | Fixed (analysis). |
| W9 | **HPA scale-down stabilisation (300 s) > trial length (240 s).** | HPA can never scale in inside a 240 s trial, so scale-in behaviour is not comparable. Reversal counts favour HPA by construction. | Documented; reversals excluded from the relative-difference plot. | RECOMMENDATION: ≥ 420 s trials for the reduction profile, or report scale-in separately. |
| W10 | **Report scenarios E1–E7 ≠ runner profiles.** | Report Table 8.4 cannot be matched one-to-one. | Mapping in §3. E6/E7 are functional tests, not load benchmarks. | Documented. |
| W11 | **Single-node Minikube**: control plane, workload, load generator and observer share one host. | Absolute timings include host contention; noise is shared by both systems. | Analysis work during the run was niced and kept short. | Documented limitation. |
| W12 | **Multiple comparisons** across ~25 metrics. | Inflated false positives. | Holm-adjusted p reported beside raw p. | Fixed (analysis). |
| W13 | **Mixed request types.** Latency pools light probes (≈ 3–10 ms) and CPU-burn requests (≈ 55 ms+); the ECDF is bimodal. | Mean latency mostly reflects the request mix. | Percentiles and the light-probe p95 are reported separately; the ECDF is shown. | Fixed (analysis). |
| W14 | **Report Table 8.6 values were illustrative.** | They do not match any measurement (see §5). | Replace with the generated `report_table_8_6.csv`. | Action for the report author. |

## 3. Report scenarios mapped to runner profiles

| Report | Behaviour | Runner profile(s) | Covered by load benchmark |
|---|---|---|---|
| E1 Stable | HOLD when no condition is met | `low`, `moderate` | Yes (v2) |
| E2 Gradual increase | Threshold evaluation, scale-out | none (closest: `variable`) | Partly |
| E3 Sudden spike | Rapid demand | `spike` | Yes (v2, r9) |
| E4 Bursty | Band, direction delay, cooldown | `variable` | Yes (v2, r9) |
| E5 Sudden decrease | Scale-in, min-replica protection | `reduction_recovery` | Yes (v2), limited by W9 |
| E6 Policy conflict | PRAH arbitration | — | Unit tests only |
| E7 Capacity guardrail | Capacity rejection | — | Unit tests only |

## 4. Upgraded analysis pipeline (new files; no existing module rewritten)

```powershell
python scripts/research_benchmark.py v2 r9
```

| File | Purpose |
|---|---|
| `scripts/research_benchmark.py` | Re-validates every trial from raw data; computes 27 per-trial metrics; descriptive stats with 95 % t-CI; paired KP − HPA differences with CI, Wilcoxon signed-rank, Holm correction; writes CSV/JSON. |
| `scripts/research_figures.py` | IEEE-ready figures (3.5 in / 7.16 in widths, serif, colour-blind-safe), vector PDF + 300 dpi PNG. |
| `scripts/build_benchmark_dashboard.py` | Self-contained interactive Grafana-style dashboard (uPlot inlined, works offline). |
| `scripts/compute_report_metrics.py` | Lightweight nine-metric table (kept for quick checks). |

Outputs per campaign in `experimental_evaluation/research_grade/<tag>/`:
`trials.csv`, `summary_stats.csv`, `paired_comparison.csv`, `report_table_8_6.csv`, `integrity.json`, `figures/`.
Dashboard: `experimental_evaluation/research_grade/benchmark_dashboard.html`.

Trial validity checks: controller ownership (HPA present only in HPA trials), CPU telemetry coverage
≥ 80 %, ≥ 90 % of 1 s samples present, Kubernetes API connected throughout, client requests recorded,
and scaling events recomputed from raw samples match the stored summary.

## 5. Findings on v2 (18 complete pairs, all six profiles)

Paired KubePilot − HPA, pooled; p = Wilcoxon signed-rank, Holm-adjusted across metrics.

| Metric | HPA | KubePilot | Δ (95 % CI) | p (Holm) | Reading |
|---|---|---|---|---|---|
| Scale-out detection (s) | 56.8 | 31.5 | −25.3 [−35.7, −14.9] | 0.014 | KubePilot detects load ~25 s earlier |
| Actuation (s) | 10.2 | 10.1 | −0.1 [−1.2, 1.1] | 1.00 | Same: pod start-up dominates |
| Scaling response (s) | 67.0 | 41.6 | −25.4 [−36.1, −14.7] | 0.014 | 38 % faster, entirely from detection |
| Latency mean (ms) | 53.5 | 51.2 | −2.3 [−4.4, −0.1] | 0.81 | No significant difference |
| Latency p99 (ms) | 188.1 | 153.3 | −34.8 [−70.0, 0.3] | 0.067 | Trend in KubePilot's favour, not significant |
| CPU utilisation (% req) | 97.5 | 85.9 | −11.6 [−15.6, −7.6] | 0.001 | KubePilot runs pods cooler |
| Efficiency (%) | 94.5 | 94.1 | −0.4 [−3.3, 2.6] | 1.00 | Same |
| Replica-seconds (pod·s) | 1142 | 1187 | +45 [−55, 145] | 1.00 | No significant cost difference |
| Scaling events | 2.17 | 2.67 | +0.50 [0.19, 0.81] | 0.18 | KubePilot scales in more, smaller steps |
| Reliability (%) | 100 | 100 | 0 | 1.00 | Both fully verified |
| Replica accuracy (%) | 51.0 | 86.6 | +35.5 [17.8, 53.2] | 0.024 | Closer to the CPU-derived reference (see W7) |
| Decision latency (ms) | NOT AVAILABLE | 78.8 ± 24.0 | — | — | Telemetry fetch + PRAH per cycle |

Both systems are under-provisioned for ~55 % of samples under the heavier profiles. The 1 m CPU
rate window and ~10 s pod start-up delay both controllers equally.

## 6. Recommendations for the next campaign (not implemented, to avoid disturbing the running r9 run)

1. Extend `v2` and `r9` to 5 pairs (`--pairs 5`); only missing trials run.
2. Open-loop load generator (W1).
3. 420 s+ duration for `reduction_recovery` (W9).
4. A `gradual_increase` profile to cover report E2.
5. Run analysis only after the campaign completes, or on a second host (W11).
