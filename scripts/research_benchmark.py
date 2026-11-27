"""
Research-grade analysis of KubePilot (PRAH) vs Native Kubernetes HPA benchmark trials.

Read-only with respect to the raw evidence: it only READS experimental_evaluation/raw/<tag>_*.json
(written by scripts/run_experimental_evaluation.py) and WRITES new files under
experimental_evaluation/research_grade/<tag>/. No value is simulated or imputed; anything the
instrumentation did not record is reported as NOT AVAILABLE.

Usage:
    python scripts/research_benchmark.py v2 r9            # analyse one or more campaign tags
    python scripts/research_benchmark.py r9 --no-figures  # tables/JSON only

Every output value carries one of three provenance classes:
    MEASURED      read directly from instrumentation (client request log, 1 s Kubernetes poll,
                  Prometheus samples, KubePilot cycle timer)
    CALCULATED    derived from measured series with a documented reference model
                  (e.g. required replicas from CPU and the shared 75 % target)
    NOT AVAILABLE instrumentation does not exist for that system (e.g. HPA decision latency)

Statistics: per scenario x system -> n, mean, SD, 95 % CI (Student t). Paired KubePilot - HPA
differences (same seeded workload profile, same pair index) -> mean difference, 95 % t-CI,
exact Wilcoxon signed-rank p with Holm correction across metrics. With n = 3 pairs per scenario
the per-scenario results are descriptive; inferential statements use the pooled pairs only.
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np
from scipy import stats as st

ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "experimental_evaluation" / "raw"
OUTROOT = ROOT / "experimental_evaluation" / "research_grade"

# Shared experimental constants (identical for both systems; see k8s/baseline-hpa.yaml, app/sample-app.yaml)
CPU_TARGET_PCT = 75.0
MIN_R, MAX_R = 2, 10
EXEC_TIMEOUT_S = 120.0
MEM_LIMIT_OVER_REQUEST = 256 / 128          # runner records memory as % of limit; report defines % of request
SYSTEMS = ("HPA", "KubePilot")

# ------------------------------------------------------------------------------------------------
# Metric catalogue: key -> (label, unit, better, provenance, report_no or None, description)
# better: "lower" | "higher" | "context"
# ------------------------------------------------------------------------------------------------
METRICS = {
    "decision_latency_ms":   ("Scaling decision latency", "ms", "lower", "MEASURED", 1,
                              "Mean per-cycle time of telemetry fetch + policy evaluation + PRAH arbitration (KubePilot cycle timer). HPA: no decision timestamp exposed."),
    "decision_latency_ms_max": ("Decision latency (max cycle)", "ms", "lower", "MEASURED", None,
                              "Slowest control cycle in the trial."),
    "decision_latency_ms_p95": ("Decision latency p95", "ms", "lower", "MEASURED", None,
                              "95th percentile of per-cycle decision latency (only trials recorded after the runner began saving per-cycle values)."),
    "detection_s":           ("Scale-out detection time", "s", "lower", "MEASURED", None,
                              "Load onset -> first desired-replica increase (1 s Kubernetes poll)."),
    "actuation_s":           ("Scale-out actuation time", "s", "lower", "MEASURED", None,
                              "First desired-replica increase -> ready replicas reach the new target."),
    "response_s":            ("Scaling response time", "s", "lower", "MEASURED", 2,
                              "Load onset -> ready replicas reach the first scale-out target (detection + actuation)."),
    "exec_time_s_mean":      ("Mean actuation time (all events)", "s", "lower", "MEASURED", None,
                              "Mean desired -> ready time over every verified scaling event."),
    "lat_mean_ms":           ("Application response time (mean)", "ms", "lower", "MEASURED", 3,
                              "Mean client latency of successful requests (in-cluster generator)."),
    "lat_p50_ms":            ("Application latency p50", "ms", "lower", "MEASURED", None, "Median client latency."),
    "lat_p95_ms":            ("Application latency p95", "ms", "lower", "MEASURED", None, "95th percentile client latency."),
    "lat_p99_ms":            ("Application latency p99", "ms", "lower", "MEASURED", None, "99th percentile client latency."),
    "light_p95_ms":          ("Light-probe latency p95", "ms", "lower", "MEASURED", None,
                              "p95 of the constant-rate light probe (no CPU work) - user-visible queueing."),
    "throughput_rps":        ("Throughput", "req/s", "context", "MEASURED", None,
                              "Successful requests / trial duration (closed-loop generator: depends on latency)."),
    "error_pct":             ("Application error rate", "%", "lower", "MEASURED", None,
                              "Non-200 or >5 s timeout requests / all requests."),
    "cpu_mean_pct":          ("CPU utilization", "%", "context", "MEASURED", 4,
                              "Mean pod CPU usage / CPU request (Prometheus cAdvisor, 1 s sampling)."),
    "cpu_p95_pct":           ("CPU utilization p95", "%", "context", "MEASURED", None, "95th percentile of the CPU series."),
    "time_over_target_pct":  ("Time above CPU target", "%", "lower", "CALCULATED", None,
                              "Share of samples with CPU > 75 % of request (time the workload ran hotter than the shared target)."),
    "mem_mean_pct":          ("Memory utilization", "%", "context", "MEASURED", 5,
                              "Mean working set / memory request (recorded as % of the 256 Mi limit x 2)."),
    "efficiency_pct":        ("Resource utilization efficiency", "%", "higher", "CALCULATED", 6,
                              "Sum(min(required, ready)) / sum(ready) x 100: share of provisioned replica-seconds the load actually needed; 100 % = no idle capacity. required = clamp(ceil(CPU% x ready / 75), 2, 10). Under-provisioning is reported separately."),
    "demand_supply_pct":     ("Demand/supply ratio (report formula)", "%", "context", "CALCULATED", None,
                              "Sum(required) / sum(ready) x 100 (the report's original formula). >100 % = demand exceeded provisioned capacity."),
    "replica_seconds":       ("Provisioned replica-seconds", "pod-s", "lower", "MEASURED", None,
                              "Integral of ready replicas over the trial (cost proxy)."),
    "under_prov_pct":        ("Under-provisioned time", "%", "lower", "CALCULATED", None,
                              "Share of samples with ready < required replicas."),
    "over_prov_pct":         ("Over-provisioned time", "%", "lower", "CALCULATED", None,
                              "Share of samples with ready > required replicas."),
    "events":                ("Scaling stability (replica changes)", "events", "lower", "MEASURED", 7,
                              "Number of desired-replica changes in the trial."),
    "reversals":             ("Direction reversals", "count", "lower", "MEASURED", None,
                              "Scale-out <-> scale-in direction changes (oscillation)."),
    "reliability_pct":       ("Scaling execution reliability", "%", "higher", "MEASURED", 8,
                              "Scaling events whose ready count reached the target within 120 s / events (censored end-of-trial events excluded)."),
    "accuracy_pct":          ("Replica adjustment accuracy", "%", "higher", "CALCULATED", 9,
                              "Events whose new target is within +-1 of the reference required count at decision time."),
    "replica_mae":           ("Replica tracking error (MAE)", "replicas", "lower", "CALCULATED", None,
                              "Time-averaged |ready - required| replicas."),
}
REPORT_ORDER = sorted([k for k, v in METRICS.items() if v[4]], key=lambda k: METRICS[k][4])


# ------------------------------------------------------------------------------------------------
# helpers
# ------------------------------------------------------------------------------------------------
def required(cpu_pct: float, ready: int) -> int:
    return max(MIN_R, min(MAX_R, math.ceil(cpu_pct * max(ready, 1) / CPU_TARGET_PCT - 1e-9)))


def pct(a, q):
    return float(np.percentile(a, q)) if len(a) else None


def offered_level(schedule, t):
    for t0, t1, w in schedule:
        if t0 <= t < t1:
            return w
    return 0


def describe(vals):
    v = np.array([x for x in vals if x is not None and not (isinstance(x, float) and math.isnan(x))], float)
    n = len(v)
    if n == 0:
        return {"n": 0, "mean": None, "sd": None, "ci_lo": None, "ci_hi": None, "median": None, "min": None, "max": None}
    m = float(v.mean())
    sd = float(v.std(ddof=1)) if n > 1 else 0.0
    h = float(st.t.ppf(0.975, n - 1) * sd / math.sqrt(n)) if n > 1 else None
    return {"n": n, "mean": m, "sd": sd, "ci_lo": (m - h) if h is not None else None,
            "ci_hi": (m + h) if h is not None else None, "median": float(np.median(v)),
            "min": float(v.min()), "max": float(v.max())}


def holm(pvals):
    idx = [i for i, p in enumerate(pvals) if p is not None]
    order = sorted(idx, key=lambda i: pvals[i])
    adj, running = [None] * len(pvals), 0.0
    m = len(order)
    for rank, i in enumerate(order):
        running = max(running, min(1.0, (m - rank) * pvals[i]))
        adj[i] = running
    return adj


# ------------------------------------------------------------------------------------------------
# integrity
# ------------------------------------------------------------------------------------------------
def integrity(d):
    s, smp, req = d["summary"], d["samples"], d["requests"]
    problems = []
    exp = {"HPA": {"hpa_present": True, "kubepilot_live": False},
           "KubePilot": {"hpa_present": False, "kubepilot_live": True}}[s["system"]]
    if s.get("ownership") != exp:
        problems.append("ownership mismatch")
    if s["system"] == "HPA" and not s.get("hpa_present_at_end"):
        problems.append("HPA absent at end of HPA trial")
    if s["system"] == "KubePilot" and s.get("hpa_present_at_end"):
        problems.append("HPA present during KubePilot trial")
    cov = sum(1 for x in smp if x.get("cpu_pct") is not None) / max(1, len(smp))
    if cov < 0.8:
        problems.append(f"CPU telemetry coverage {cov:.2f} < 0.80")
    if len(smp) < 0.9 * s["duration_s"]:
        problems.append(f"only {len(smp)} samples for {s['duration_s']} s")
    if not req:
        problems.append("no client requests")
    if not all(x.get("connected", True) for x in smp):
        problems.append("Kubernetes API disconnected during trial")
    # recompute scaling events from raw samples and compare with the stored summary
    prev, n_ev = s["initial_replicas"], 0
    for x in smp:
        if x["desired"] != prev:
            n_ev += 1; prev = x["desired"]
    if n_ev != s["n_events"]:
        problems.append(f"event count mismatch raw={n_ev} summary={s['n_events']}")
    return {"valid": not problems, "problems": problems, "telemetry_coverage": round(cov, 3)}


# ------------------------------------------------------------------------------------------------
# per-trial metrics
# ------------------------------------------------------------------------------------------------
def trial_metrics(d):
    s, smp, req = d["summary"], d["samples"], d["requests"]
    prof = s.get("profile") or {}
    dur = s["duration_s"]
    onset = s.get("load_onset_s")
    ref = onset if onset is not None else 0.0
    ev = s["scaling_events"]
    m = {k: None for k in METRICS}

    if s["system"] == "KubePilot":
        m["decision_latency_ms"] = s.get("m1_decision_latency_ms_mean")
        m["decision_latency_ms_max"] = s.get("m1_decision_latency_ms_max")
        cyc = s.get("m1_decision_latency_ms_samples")
        m["decision_latency_ms_p95"] = pct(np.asarray(cyc, float), 95) if cyc else None

    fo = next((e for e in ev if e["dir"] > 0 and e["t"] >= ref - 1e-9), None)
    if fo is not None:
        m["detection_s"] = fo["t"] - ref
        m["actuation_s"] = fo["exec_time_s"]
        if fo["exec_time_s"] is not None:
            m["response_s"] = fo["t"] - ref + fo["exec_time_s"]
    ex = [e["exec_time_s"] for e in ev if e.get("exec_time_s") is not None]
    m["exec_time_s_mean"] = float(np.mean(ex)) if ex else None

    ok = np.array([r[1] for r in req if r[2] == 1], float)
    light = np.array([r[1] for r in req if r[2] == 1 and r[4] == "light"], float)
    if len(ok):
        m["lat_mean_ms"] = float(ok.mean())
        m["lat_p50_ms"], m["lat_p95_ms"], m["lat_p99_ms"] = pct(ok, 50), pct(ok, 95), pct(ok, 99)
    m["light_p95_ms"] = pct(light, 95)
    m["throughput_rps"] = len(ok) / dur
    m["error_pct"] = (len(req) - len(ok)) / max(1, len(req)) * 100

    cpu = np.array([x["cpu_pct"] for x in smp if x.get("cpu_pct") is not None], float)
    mem = np.array([x["mem_pct"] for x in smp if x.get("mem_pct") is not None], float)
    if len(cpu):
        m["cpu_mean_pct"], m["cpu_p95_pct"] = float(cpu.mean()), pct(cpu, 95)
        m["time_over_target_pct"] = float((cpu > CPU_TARGET_PCT).mean() * 100)
    if len(mem):
        m["mem_mean_pct"] = float(mem.mean() * MEM_LIMIT_OVER_REQUEST)

    req_sum = used_sum = prov_sum = under = over = n = 0
    abs_err = []
    for x in smp:
        if x.get("cpu_pct") is None or not x.get("ready"):
            continue
        r = required(x["cpu_pct"], x["ready"])
        req_sum += r; used_sum += min(r, x["ready"]); prov_sum += x["ready"]; n += 1
        under += x["ready"] < r; over += x["ready"] > r
        abs_err.append(abs(x["ready"] - r))
    if n:
        m["efficiency_pct"] = used_sum / prov_sum * 100
        m["demand_supply_pct"] = req_sum / prov_sum * 100
        m["under_prov_pct"], m["over_prov_pct"] = under / n * 100, over / n * 100
        m["replica_mae"] = float(np.mean(abs_err))
    # replica-seconds: integrate ready replicas with the actual sample spacing
    ts = [x["t"] for x in smp]
    rd = [x["ready"] or 0 for x in smp]
    m["replica_seconds"] = float(sum(rd[i] * (ts[i + 1] - ts[i]) for i in range(len(ts) - 1)))

    m["events"] = len(ev)
    m["reversals"] = s.get("m8_reversals")
    judged = [e for e in ev if e.get("verified") or (dur - e["t"]) >= EXEC_TIMEOUT_S]
    m["reliability_pct"] = (sum(bool(e.get("verified")) for e in judged) / len(judged) * 100) if judged else None
    acc = []
    for e in ev:
        prev = [x for x in smp if x["t"] < e["t"] and x.get("cpu_pct") is not None]
        if prev:
            acc.append(abs(e["to"] - required(prev[-1]["cpu_pct"], prev[-1]["ready"])) <= 1)
    m["accuracy_pct"] = (sum(acc) / len(acc) * 100) if acc else None

    extra = {
        "censored_events": len(ev) - len(judged),
        "peak_replicas": s.get("peak_replicas"), "final_replicas": s.get("final_replicas"),
        "total_requests": len(req), "load_onset_s": onset, "controller_cycles": s.get("controller_cycles"),
        "kp_executor_verified": (f"{sum(1 for x in s['kp_internal_executions'] if x.get('success'))}/"
                                 f"{len(s['kp_internal_executions'])}") if s.get("kp_internal_executions") is not None else None,
    }
    return m, extra


def timeseries(d, bin_s=5):
    """Compact series for the dashboard: 1 s samples + binned client latency/throughput."""
    s, smp, req = d["summary"], d["samples"], d["requests"]
    sched = (s.get("profile") or {}).get("schedule") or []
    t = [x["t"] for x in smp]
    req_rep = []
    for x in smp:
        req_rep.append(required(x["cpu_pct"], x["ready"]) if (x.get("cpu_pct") is not None and x.get("ready")) else None)
    nb = int(math.ceil(s["duration_s"] / bin_s))
    bins = [[] for _ in range(nb)]
    okc, errc = [0] * nb, [0] * nb
    for r in req:
        b = min(nb - 1, max(0, int(r[0] // bin_s)))
        if r[2] == 1:
            bins[b].append(r[1]); okc[b] += 1
        else:
            errc[b] += 1
    r1 = lambda v: None if v is None else round(v, 2)
    return {
        "t": t,
        "desired": [x["desired"] for x in smp], "ready": [x["ready"] for x in smp],
        "required": req_rep,
        "cpu": [r1(x.get("cpu_pct")) for x in smp],
        "mem": [r1(x["mem_pct"] * MEM_LIMIT_OVER_REQUEST) if x.get("mem_pct") is not None else None for x in smp],
        "load": [offered_level(sched, tt) for tt in t],
        "bin_t": [i * bin_s + bin_s / 2 for i in range(nb)],
        "lat_p50": [r1(pct(b, 50)) if b else None for b in bins],
        "lat_p95": [r1(pct(b, 95)) if b else None for b in bins],
        "lat_p99": [r1(pct(b, 99)) if b else None for b in bins],
        "rps": [round(c / bin_s, 2) for c in okc], "errors": errc,
        "events": s["scaling_events"],
    }


# ------------------------------------------------------------------------------------------------
# campaign analysis
# ------------------------------------------------------------------------------------------------
def load_tag(tag):
    files = sorted(p for p in RAW.glob(f"{tag}_*_p*_*.json") if p.stem.rsplit("_", 1)[-1] in SYSTEMS)
    return [(p, json.load(open(p, encoding="utf-8"))) for p in files]


def analyse(tag):
    trials, series, lat_samples = [], {}, defaultdict(list)
    for p, d in load_tag(tag):
        s = d["summary"]
        chk = integrity(d)
        m, extra = trial_metrics(d)
        key = f"{s['scenario']}|p{s['trial']}|{s['system']}"
        trials.append({"file": p.name, "scenario": s["scenario"], "pair": s["trial"], "system": s["system"],
                       "t0_epoch": s.get("t0_epoch"), **chk, **extra, "metrics": m})
        series[key] = timeseries(d)
        if chk["valid"]:
            ok = np.array([r[1] for r in d["requests"] if r[2] == 1], float)
            # deterministic thinning for the ECDF (every k-th sorted value), keeps the distribution shape
            ok.sort()
            k = max(1, len(ok) // 400)
            lat_samples[f"{s['scenario']}|{s['system']}"].extend(ok[::k].round(2).tolist())

    valid = [t for t in trials if t["valid"]]
    scenarios = sorted({t["scenario"] for t in valid})

    # per scenario x system descriptive stats
    summary = []
    for sc in scenarios + ["ALL"]:
        for sy in SYSTEMS:
            rows = [t for t in valid if t["system"] == sy and (sc == "ALL" or t["scenario"] == sc)]
            for k in METRICS:
                d = describe([t["metrics"][k] for t in rows])
                summary.append({"scenario": sc, "system": sy, "metric": k, **d})

    # paired comparisons (only complete pairs)
    pairs = defaultdict(dict)
    for t in valid:
        pairs[(t["scenario"], t["pair"])][t["system"]] = t["metrics"]
    complete = {k: v for k, v in pairs.items() if len(v) == 2}
    paired = []
    for sc in scenarios + ["ALL"]:
        keys = [k for k in complete if sc == "ALL" or k[0] == sc]
        rows = []
        for mk in METRICS:
            diffs, rel, hv, kv = [], [], [], []
            for k in keys:
                h, kp = complete[k]["HPA"][mk], complete[k]["KubePilot"][mk]
                if h is None or kp is None:
                    continue
                diffs.append(kp - h); hv.append(h); kv.append(kp)
                if h != 0:
                    rel.append((kp - h) / abs(h) * 100)
            dd = describe(diffs)
            p = None
            if sc == "ALL" and len(diffs) >= 5:
                nz = [x for x in diffs if abs(x) > 1e-12]
                p = 1.0 if not nz else float(st.wilcoxon(diffs, zero_method="zsplit").pvalue)
            mh, mkp = (float(np.mean(hv)) if hv else None), (float(np.mean(kv)) if kv else None)
            better = METRICS[mk][2]
            change = None
            if mh not in (None, 0) and mkp is not None and better != "context":
                change = ((mh - mkp) / mh * 100) if better == "lower" else ((mkp - mh) / mh * 100)
            rows.append({"scenario": sc, "metric": mk, "n_pairs": dd["n"], "hpa_mean": mh, "kp_mean": mkp,
                         "diff_mean": dd["mean"], "diff_ci_lo": dd["ci_lo"], "diff_ci_hi": dd["ci_hi"],
                         "rel_diff_pct_mean": float(np.mean(rel)) if rel else None,
                         "improvement_pct": change, "wilcoxon_p": p})
        adj = holm([r["wilcoxon_p"] for r in rows])
        for r, a in zip(rows, adj):
            r["wilcoxon_p_holm"] = a
        paired.extend(rows)

    return {"tag": tag, "trials": trials, "summary": summary, "paired": paired, "series": series,
            "lat_samples": dict(lat_samples), "scenarios": scenarios,
            "n_valid": len(valid), "n_total": len(trials), "n_complete_pairs": len(complete)}


# ------------------------------------------------------------------------------------------------
# outputs
# ------------------------------------------------------------------------------------------------
def fmt(v, d=2):
    return "" if v is None else (f"{v:.{d}f}" if isinstance(v, float) else str(v))


def write_tables(res, od):
    od.mkdir(parents=True, exist_ok=True)
    with open(od / "trials.csv", "w", newline="") as f:
        cols = ["file", "scenario", "pair", "system", "valid", "problems", "telemetry_coverage",
                "censored_events", "peak_replicas", "final_replicas", "total_requests", "kp_executor_verified"] + list(METRICS)
        w = csv.writer(f); w.writerow(cols)
        for t in res["trials"]:
            w.writerow([t["file"], t["scenario"], t["pair"], t["system"], t["valid"], "; ".join(t["problems"]),
                        t["telemetry_coverage"], t["censored_events"], t["peak_replicas"], t["final_replicas"],
                        t["total_requests"], t["kp_executor_verified"]] + [fmt(t["metrics"][k], 4) for k in METRICS])
    with open(od / "summary_stats.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["scenario", "system", "metric", "label", "unit", "provenance", "n", "mean", "sd",
                    "ci95_lo", "ci95_hi", "median", "min", "max"])
        for r in res["summary"]:
            lab, unit, _, prov, _, _ = METRICS[r["metric"]]
            if r["n"] == 0:
                prov = "NOT AVAILABLE"
            w.writerow([r["scenario"], r["system"], r["metric"], lab, unit, prov, r["n"]] +
                       [fmt(r[k], 4) for k in ("mean", "sd", "ci_lo", "ci_hi", "median", "min", "max")])
    with open(od / "paired_comparison.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["scenario", "metric", "label", "unit", "better", "n_pairs", "hpa_mean", "kubepilot_mean",
                    "diff_mean(KP-HPA)", "diff_ci95_lo", "diff_ci95_hi", "mean_rel_diff_pct",
                    "improvement_pct(report formula)", "wilcoxon_p", "wilcoxon_p_holm"])
        for r in res["paired"]:
            lab, unit, better, *_ = METRICS[r["metric"]]
            w.writerow([r["scenario"], r["metric"], lab, unit, better, r["n_pairs"]] +
                       [fmt(r[k], 4) for k in ("hpa_mean", "kp_mean", "diff_mean", "diff_ci_lo", "diff_ci_hi",
                                               "rel_diff_pct_mean", "improvement_pct", "wilcoxon_p", "wilcoxon_p_holm")])
    # report Table 8.6 replacement (pooled over all valid trials)
    rows = []
    for k in REPORT_ORDER:
        lab, unit, better, prov, no, _ = METRICS[k]
        g = {r["system"]: r for r in res["summary"] if r["scenario"] == "ALL" and r["metric"] == k}
        pr = next(r for r in res["paired"] if r["scenario"] == "ALL" and r["metric"] == k)
        cell = lambda r: "NOT AVAILABLE" if r["n"] == 0 else (
            f"{r['mean']:.2f} ± {r['sd']:.2f} [{r['ci_lo']:.2f}, {r['ci_hi']:.2f}]" if r["ci_lo"] is not None else f"{r['mean']:.2f}")
        rows.append({"no": no, "metric": lab, "unit": unit, "provenance": prov,
                     "hpa": cell(g["HPA"]), "kubepilot": cell(g["KubePilot"]),
                     "improvement_pct": fmt(pr["improvement_pct"], 1) or ("n/a (context metric)" if better == "context" else "n/a"),
                     "wilcoxon_p_holm": fmt(pr["wilcoxon_p_holm"], 3)})
    with open(od / "report_table_8_6.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0])); w.writeheader(); w.writerows(rows)
    integ = [{"file": t["file"], "valid": t["valid"], "problems": t["problems"]} for t in res["trials"]]
    json.dump({"tag": res["tag"], "n_total": res["n_total"], "n_valid": res["n_valid"],
               "n_complete_pairs": res["n_complete_pairs"], "trials": integ}, open(od / "integrity.json", "w"), indent=1)
    return rows


def dashboard_payload(results):
    return {
        "generated_by": "scripts/research_benchmark.py",
        "metrics": {k: {"label": v[0], "unit": v[1], "better": v[2], "provenance": v[3], "report_no": v[4], "desc": v[5]}
                    for k, v in METRICS.items()},
        "report_order": REPORT_ORDER,
        "campaigns": {r["tag"]: {k: r[k] for k in ("trials", "summary", "paired", "series", "lat_samples", "scenarios",
                                                    "n_valid", "n_total", "n_complete_pairs")} for r in results},
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("tags", nargs="+")
    ap.add_argument("--no-figures", action="store_true")
    ap.add_argument("--no-dashboard", action="store_true")
    a = ap.parse_args()
    results = []
    for tag in a.tags:
        res = analyse(tag)
        if not res["n_total"]:
            print(f"[{tag}] no trials found"); continue
        od = OUTROOT / tag
        rows = write_tables(res, od)
        print(f"[{tag}] {res['n_valid']}/{res['n_total']} valid trials, {res['n_complete_pairs']} complete pairs -> {od}")
        for r in rows:
            print(f"  {r['no']}. {r['metric']:34s} {r['unit']:6s} HPA {r['hpa']:38s} KP {r['kubepilot']:38s} impr {r['improvement_pct']}")
        if not a.no_figures:
            from research_figures import make_figures  # local module
            make_figures(res, od / "figures", METRICS)
        results.append(res)
    if results and not a.no_dashboard:
        OUTROOT.mkdir(parents=True, exist_ok=True)
        json.dump(dashboard_payload(results), open(OUTROOT / "dashboard_data.json", "w"), separators=(",", ":"))
        from build_benchmark_dashboard import build  # local module
        out = build(OUTROOT / "dashboard_data.json", OUTROOT / "benchmark_dashboard.html")
        print(f"dashboard -> {out}")


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    main()
