"""
Read-only preflight check before a live KubePilot demo or benchmark. Changes nothing.

Usage: python scripts/preflight.py
Checks: Docker engine, kubectl context, KubePilot pods, no HPA on the target, Prometheus
reachable on localhost:9090, and the three telemetry signals returning VALID values.
"""
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
NS, DEP = "autoscaling-demo", "sample-web-app"
ok_all = True


def run(cmd, timeout=20):
    try:
        r = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=timeout)
        return r.returncode, (r.stdout or r.stderr).strip()
    except subprocess.TimeoutExpired:
        return 1, "timed out"


def check(name, ok, detail, fix=""):
    global ok_all
    ok_all &= ok
    print(f"[{'PASS' if ok else 'FAIL'}] {name}: {detail}")
    if not ok and fix:
        print(f"       fix: {fix}")


rc, out = run("docker version --format {{.Server.Version}}")
check("Docker engine", rc == 0 and out != "", out or "not running", "start Docker Desktop (see FACULTY_DEMO_GUIDE.md if it shows 'unexpected error')")

rc, out = run("kubectl config current-context")
check("kubectl context", rc == 0 and out == "minikube", out, "minikube start")

rc, out = run(f"kubectl get pods -n {NS} --no-headers")
lines = [l.split() for l in out.splitlines() if l.strip()] if rc == 0 else []
app = [l for l in lines if l[0].startswith(DEP + "-")]
app_ready = [l for l in app if l[1].split("/")[0] == l[1].split("/")[1] and l[2] == "Running"]
check("Sample app pods", len(app_ready) >= 2, f"{len(app_ready)} ready of {len(app)}",
      f"kubectl rollout status deploy/{DEP} -n {NS}")

rc, out = run("kubectl get pods -n monitoring --no-headers")
check("Prometheus pod", rc == 0 and "Running" in out, out.splitlines()[0] if out else "none")

rc, out = run(f"kubectl get hpa -n {NS} -o name")
check("No HPA left on target", rc == 0 and out == "", out or "none present",
      f"kubectl delete hpa {DEP} -n {NS}")

try:
    from controller.main import AutoscalingController
    from controller.telemetry import build_metric_queries
    import logging
    logging.disable(logging.CRITICAL)
    c = AutoscalingController()
    ok, msg = c.prometheus_provider.check_connection()
    check("Prometheus on localhost:9090", ok, msg, "kubectl port-forward -n monitoring svc/prometheus-server 9090:9090  (leave it running)")
    if ok:
        q = build_metric_queries(NS, DEP, 0.1, c.executor.get_pod_memory_limit_bytes())
        for k, v in q.items():
            s = c.prometheus_provider.query_instant(v, k)
            check(f"Telemetry {k}", s.is_usable(), f"{s.status.value} {'' if s.value is None else round(s.value, 2)}")
except Exception as e:  # pragma: no cover - preflight must never crash silently
    check("Controller import / telemetry", False, str(e))

print("\nREADY for the live demo." if ok_all else "\nNOT READY: fix the FAIL lines above, then run this again.")
sys.exit(0 if ok_all else 1)
