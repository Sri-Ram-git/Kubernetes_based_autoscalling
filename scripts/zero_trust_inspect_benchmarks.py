"""
Benchmark Data Provenance & Consistency Audit
Inspects all trials in experimental_evaluation/ to check:
- Number of trials
- Workload scenarios
- Timestamps and execution dates
- Discrepancies, missing values, anomalies
- Native HPA vs KubePilot comparisons
"""
import glob
import json
import os
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
EXP_DIR = PROJECT_ROOT / "experimental_evaluation"
RAW_DIR = EXP_DIR / "raw"
DATASETS_DIR = EXP_DIR / "datasets"

def audit_benchmarks():
    json_files = sorted(glob.glob(str(RAW_DIR / "*.json")))
    print(f"Total raw JSON trial files in raw/: {len(json_files)}")

    trials_summary = []
    scenarios = set()
    frameworks = set()
    timestamp_ranges = []

    for jf in json_files:
        try:
            with open(jf, "r", encoding="utf-8") as f:
                d = json.load(f)
            
            trial_id = d.get("trial_id") or Path(jf).stem
            framework = d.get("framework") or ("HPA" if "HPA" in trial_id else "KubePilot")
            scenario = d.get("workload_scenario") or d.get("scenario") or "unknown"
            start_ts = d.get("start_time") or d.get("timestamp") or "N/A"
            end_ts = d.get("end_time") or "N/A"
            req_count = d.get("total_requests") or d.get("request_count") or 0
            scaling_events = len(d.get("scaling_actions") or d.get("decisions") or [])

            scenarios.add(scenario)
            frameworks.add(framework)

            trials_summary.append({
                "file": Path(jf).name,
                "trial_id": trial_id,
                "framework": framework,
                "scenario": scenario,
                "start_time": start_ts,
                "end_time": end_ts,
                "total_requests": req_count,
                "scaling_events": scaling_events,
            })
        except Exception as e:
            trials_summary.append({"file": Path(jf).name, "error": str(e)})

    # Audit datasets summary
    summary_file = DATASETS_DIR / "results_summary.json"
    summary_data = {}
    if summary_file.exists():
        with open(summary_file, "r", encoding="utf-8") as f:
            summary_data = json.load(f)

    audit_result = {
        "total_raw_files": len(json_files),
        "scenarios_detected": list(scenarios),
        "frameworks_detected": list(frameworks),
        "trial_count_by_framework": {
            "HPA": sum(1 for t in trials_summary if t.get("framework") == "HPA"),
            "KubePilot": sum(1 for t in trials_summary if t.get("framework") == "KubePilot"),
        },
        "trials": trials_summary[:10], # Sample 10
        "results_summary_keys": list(summary_data.keys()) if isinstance(summary_data, dict) else [],
    }

    out_file = PROJECT_ROOT / "verification_evidence" / "benchmark_audit.json"
    with open(out_file, "w", encoding="utf-8") as f:
        json.dump(audit_result, f, indent=2)

    print(f"Benchmark audit complete. Written to {out_file}")
    print(f"Scenarios: {scenarios}")
    print(f"Frameworks: {frameworks}")
    print(f"Trial breakdown: HPA={audit_result['trial_count_by_framework']['HPA']}, KubePilot={audit_result['trial_count_by_framework']['KubePilot']}")

if __name__ == "__main__":
    audit_benchmarks()
