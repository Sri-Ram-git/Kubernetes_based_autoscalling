"""Read-only sanity check of KubePilot PromQL against a live Prometheus (no cluster mutation).
Flags: empty results, label-structure that could double count, pod-count vs kubectl-visible pods."""
import subprocess, sys
from pathlib import Path
import requests
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from controller.telemetry import build_metric_queries

NS, DEP, PROM = "autoscaling-demo", "sample-web-app", "http://localhost:9090/api/v1/query"
q = lambda s: requests.get(PROM, params={"query": s}, timeout=5).json()["data"]["result"]
for k, v in build_metric_queries(NS, DEP, 0.1).items():
    r = q(v); print(f"{k:28s}", [x["value"][1] for x in r] or "EMPTY (would be MISSING)")
sel = f'namespace="{NS}",pod=~"{DEP}-.*"'
series = q(f'container_cpu_usage_seconds_total{{{sel}}}')
labels = {x["metric"].get("container") for x in series}
print("container label values on cAdvisor series:", labels)
if "" in labels and len(labels) > 1: print("WARNING: aggregate container=\"\" series coexists with per-container series -> double count risk")
counted = int(float((q(f'count(count by (pod)(rate(container_cpu_usage_seconds_total{{{sel},container!="POD"}}[1m])))') or [{"value": [0, 0]}])[0]["value"][1]))
pods = subprocess.run(f"kubectl get pods -n {NS} -l app={DEP} --field-selector=status.phase=Running -o name", shell=True, capture_output=True, text=True).stdout.split()
print(f"pods counted by query: {counted} | running pods per kubectl: {len(pods)}", "OK" if counted == len(pods) else "MISMATCH")
