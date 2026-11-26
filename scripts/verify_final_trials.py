"""Strict integrity check of tagged benchmark trials: recomputes key values from the raw
samples/requests and compares them with each trial's stored summary. Read-only; changes no data.
Usage: python scripts/verify_final_trials.py [tag]   (default tag: final)"""
import json, sys
from pathlib import Path
import numpy as np

ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "experimental_evaluation" / "raw"
TAG = sys.argv[1] if len(sys.argv) > 1 else "final"
OUT = ROOT / "experimental_evaluation" / f"datasets_{TAG}"
OUT.mkdir(parents=True, exist_ok=True)


def close(a, b, tol=0.02):
    if a is None or b is None:
        return a is None and b is None
    return abs(a - b) <= tol * max(1.0, abs(b))


report, all_ok = [], True
for f in sorted(RAW.glob(f"{TAG}_*_p[0-9]_*.json")):
    d = json.load(open(f, encoding="utf-8"))
    s, smp, req = d["summary"], d["samples"], d["requests"]
    fields = d["requests_fields"]
    lat_i, code_i = fields.index("latency_ms") if "latency_ms" in fields else 1, None
    for i, n in enumerate(fields):
        if "status" in n or "code" in n:
            code_i = i
    desired = [x["desired"] for x in smp if x.get("desired") is not None]
    # Replica transitions observed in the raw 1 s samples.
    trans = [(a, b) for a, b in zip(desired, desired[1:]) if a != b]
    dirs = [1 if b > a else -1 for a, b in trans]
    reversals = sum(1 for a, b in zip(dirs, dirs[1:]) if a != b)
    ok_codes = [r for r in req if code_i is not None and r[code_i] == 200]
    err_pct = (1 - len(ok_codes) / len(req)) * 100 if req else None
    cpu = [x["cpu_pct"] for x in smp if x.get("cpu_pct") is not None]
    mem = [x["mem_pct"] for x in smp if x.get("mem_pct") is not None]
    exp_owner = ({"hpa_present": True, "kubepilot_live": False} if s["system"] == "HPA"
                 else {"hpa_present": False, "kubepilot_live": True})
    checks = {
        "telemetry_valid": bool(s["telemetry_valid"]),
        "pod_connected_all_samples": bool(s.get("pod_connected_all_samples")),
        "single_owner_as_designed": s["ownership"] == exp_owner,
        "hpa_state_at_end_consistent": s["hpa_present_at_end"] == (s["system"] == "HPA"),
        "initial_replicas_match": desired[0] == s["initial_replicas"],
        "peak_replicas_match": max(desired) == s["peak_replicas"],
        "events_match_raw": len(trans) == s["n_events"],
        "reversals_match_raw": reversals == s["m8_reversals"],
        "request_count_match": len(req) == s["total_requests"],
        "error_rate_match": close(err_pct, s["m5_error_rate_pct"]),
        "cpu_mean_match": close(float(np.mean(cpu)), s["m6_cpu_pct_mean"]),
        "mem_mean_match": close(float(np.mean(mem)), s["m7_mem_pct_mean"]),
    }
    # Informational, not validity conditions:
    #  - final_replicas is read once more AFTER the observation window; a live controller may still act
    #    in that gap, so a difference from the last 1 s sample is recorded, not treated as corruption.
    #  - holding replicas (no transition) is a correct outcome for low load.
    notes = []
    if desired[-1] != s["final_replicas"]:
        notes.append(f"post-window replica change: last sample {desired[-1]} -> final read {s['final_replicas']}")
    if not trans:
        notes.append("no replica transition during the trial (workload held)")
    ok = all(checks.values())
    all_ok &= ok
    report.append({"file": f.name, "scenario": s["scenario"], "system": s["system"], "valid": ok,
                   "failed_checks": [k for k, v in checks.items() if not v], "checks": checks, "notes": notes,
                   "raw_transitions": trans,
                   "kubepilot_internal_verified": s.get("kp_internal_verified"),
                   # Final async rollout outcomes (VERIFIED / TIMEOUT / FAILED), present from the v2 runner on.
                   "kubepilot_rollout_outcomes": ([v.get("outcome") for v in s["kp_rollout_verification"]]
                                                  if s.get("kp_rollout_verification") is not None else None)})
    print(f"{f.name:40s} {'PASS' if ok else 'FAIL'} {[k for k, v in checks.items() if not v]} transitions={trans} {notes if notes else ''}")

json.dump({"tag": TAG, "all_valid": all_ok, "trials": report}, open(OUT / "integrity_check.json", "w"), indent=1, default=str)
print("ALL VALID" if all_ok else "INTEGRITY FAILURES PRESENT")
sys.exit(0 if all_ok else 1)
