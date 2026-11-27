"""
Compute the report's nine metrics (Table 5.1 / 6.4) from raw trials written by
scripts/run_experimental_evaluation.py.

Usage: python scripts/compute_report_metrics.py <tag>      e.g. python scripts/compute_report_metrics.py r9
Reads  experimental_evaluation/raw/<tag>_*_p*_{HPA,KubePilot}.json
Writes experimental_evaluation/datasets_<tag>/report_9_metrics_per_trial.csv
       experimental_evaluation/datasets_<tag>/report_9_metrics_summary.csv

Metric mapping (report definition -> how it is computed from the raw data):
 1 Decision latency (ms)    KubePilot: mean telemetry-fetch + compute_decision time per cycle. HPA: NOT MEASURED.
 2 Scaling response (s)     load onset -> ready replicas reach the first scale-out target (1 s replica poll).
 3 App response time (ms)  mean client latency of successful requests (in-cluster load generator).
 4 CPU utilisation (%)      mean pod CPU usage / CPU request (Prometheus, 1 s sampling).
 5 Memory utilisation (%)   mean working set / memory REQUEST (runner records % of limit; limit = 2 x request).
 6 Efficiency (%)           sum(required replicas) / sum(ready replicas) x 100 over the trial, where
                            required = clamp(ceil(cpu_pct * ready / 75), 2, 10) (same 75 % target as HPA).
 7 Stability (events)       number of desired-replica changes in the trial (reversals reported alongside).
 8 Execution reliability(%) scaling events whose ready count reached the target / events; events still
                            rolling out when the trial ended (censored, < 120 s left) are excluded.
 9 Replica accuracy (%)     events whose new target is within +-1 replica of the reference required count
                            computed from the last CPU sample before the event / events.
"""
import csv, json, math, statistics, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "experimental_evaluation" / "raw"
TARGET, MIN_R, MAX_R, EXEC_TIMEOUT = 75.0, 2, 10, 120.0
MEM_LIMIT_OVER_REQUEST = 256 / 128

METRICS = [
    ("m1", "Scaling decision latency", "ms"),
    ("m2", "Scaling response time", "s"),
    ("m3", "Application response time", "ms"),
    ("m4", "CPU utilization", "%"),
    ("m5", "Memory utilization", "%"),
    ("m6", "Resource utilization efficiency", "%"),
    ("m7", "Scaling stability", "events"),
    ("m8", "Scaling execution reliability", "%"),
    ("m9", "Replica adjustment accuracy", "%"),
]


def required(cpu_pct, ready):
    return max(MIN_R, min(MAX_R, math.ceil(cpu_pct * max(ready, 1) / TARGET - 1e-9)))


def trial_metrics(path):
    d = json.load(open(path))
    s, samples = d["summary"], d["samples"]
    dur = s["duration_s"]
    onset = s.get("load_onset_s") or 0.0
    ev = s["scaling_events"]
    out = {"scenario": s["scenario"], "system": s["system"], "trial": s["trial"],
           "valid": bool(s.get("telemetry_valid")), "reversals": s["m8_reversals"]}
    out["m1"] = s.get("m1_decision_latency_ms_mean")
    fo = next((e for e in ev if e["dir"] > 0), None)
    out["m2"] = (fo["t"] - onset + fo["exec_time_s"]) if (fo and fo["exec_time_s"] is not None) else None
    out["m3"] = s["m3_resp_ms_mean"]
    out["m4"] = s["m6_cpu_pct_mean"]
    out["m5"] = s["m7_mem_pct_mean"] * MEM_LIMIT_OVER_REQUEST if s.get("m7_mem_pct_mean") is not None else None
    req_sum = prov_sum = 0
    for x in samples:
        if x["cpu_pct"] is None or not x["ready"]:
            continue
        req_sum += required(x["cpu_pct"], x["ready"]); prov_sum += x["ready"]
    out["m6"] = req_sum / prov_sum * 100 if prov_sum else None
    out["m7"] = len(ev)
    judged = [e for e in ev if e["verified"] or (dur - e["t"]) >= EXEC_TIMEOUT]
    out["m8"] = sum(e["verified"] for e in judged) / len(judged) * 100 if judged else None
    out["m8_censored"] = len(ev) - len(judged)
    acc = []
    for e in ev:
        prev = [x for x in samples if x["t"] < e["t"] and x["cpu_pct"] is not None]
        if prev:
            acc.append(abs(e["to"] - required(prev[-1]["cpu_pct"], prev[-1]["ready"])) <= 1)
    out["m9"] = sum(acc) / len(acc) * 100 if acc else None
    if s["system"] == "KubePilot" and s.get("kp_internal_executions") is not None:
        ex = s["kp_internal_executions"]
        out["kp_executor_verified"] = f"{sum(1 for x in ex if x['success'])}/{len(ex)}"
    return out


def main():
    tag = sys.argv[1]
    files = sorted(p for p in RAW.glob(f"{tag}_*_p*_*.json") if p.stem.split("_")[-1] in ("HPA", "KubePilot"))
    rows = [trial_metrics(p) for p in files]
    od = ROOT / "experimental_evaluation" / f"datasets_{tag}"; od.mkdir(exist_ok=True)
    keys = sorted({k for r in rows for k in r}, key=lambda k: (k[0] != "s", k))
    with open(od / "report_9_metrics_per_trial.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=keys); w.writeheader(); w.writerows(rows)
    valid = [r for r in rows if r["valid"]]
    summ = []
    for scope in ["ALL"] + sorted({r["scenario"] for r in valid}):
        for sysn in ("HPA", "KubePilot"):
            rs = [r for r in valid if r["system"] == sysn and (scope == "ALL" or r["scenario"] == scope)]
            for k, name, unit in METRICS:
                v = [r[k] for r in rs if r.get(k) is not None]
                summ.append({"scope": scope, "system": sysn, "metric": f"{k[1]}. {name}", "unit": unit, "n": len(v),
                             "mean": round(statistics.mean(v), 2) if v else "NOT MEASURED",
                             "std": round(statistics.stdev(v), 2) if len(v) > 1 else ""})
    with open(od / "report_9_metrics_summary.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(summ[0])); w.writeheader(); w.writerows(summ)
    print(f"{len(rows)} trials ({len(valid)} valid) -> {od}")
    for r in summ:
        if r["scope"] == "ALL":
            print(f"{r['system']:9s} {r['metric']:38s} {r['unit']:6s} n={r['n']:<2} mean={r['mean']} sd={r['std']}")


if __name__ == "__main__":
    main()
