# KubePilot: Faculty Demonstration Guide

Everything below runs from PowerShell in `C:\Users\SRIRAM\design_project`. No AI tool is needed.
Plan about 25 minutes: Part A (2 min) can be done before faculty arrive.

| Part | What faculty see | Needs cluster | Time |
|---|---|---|---|
| A | Environment ready (preflight) | yes | 2 min, beforehand |
| B | 218 automated tests pass | no | 3 min |
| C | KubePilot decision logic, 12 scenarios (simulated telemetry) | no | 5 min |
| D | Live benchmark: HPA vs KubePilot on the real cluster | yes | 10 min |
| E | Results: dashboard, figures, 9-metric table | no | 5 min |

If Docker or Minikube fails on the day, Parts B, C and E still work, and E can show the
already-recorded `v2` and `r10` campaigns.

---

## A. Before faculty arrive

1. Start **Docker Desktop** from the Start menu and wait until it says *Engine running*.
2. Start the cluster:
   ```powershell
   minikube start
   ```
3. Open a **second PowerShell window** and leave this running for the whole demo:
   ```powershell
   kubectl port-forward -n monitoring svc/prometheus-server 9090:9090
   ```
4. In the first window, check everything:
   ```powershell
   python scripts/preflight.py
   ```
   It must end with `READY for the live demo.` Each FAIL line prints the command that fixes it.

---

## B. Automated tests (no cluster needed)

```powershell
python -m pytest -q tests -k "not test_case_5_live_scaling_real_deployment_mutation"
```

Expected: `218 passed, 1 deselected`. The deselected test changes live replicas, so it is
excluded on purpose. Say: *"Each pipeline stage (telemetry validation, policy engine, PRAH,
guardrails, ownership coordination, executor, dashboard API) has its own unit tests."*

---

## C. Decision-logic demonstration (no cluster needed)

```powershell
python scripts/demo_simulation.py --pause
```

Press Enter to move to the next scenario. Every metric is labelled **SIMULATED**, replica
changes happen only inside the script, and Kubernetes is never contacted. The script drives
the real `PolicyEngine`, `DecisionController` (PRAH) and `GuardrailEngine` with
`policies/scaling-policies.yaml`.

| # | Scenario | What to point at |
|---|---|---|
| 1 | Normal load | HOLD: no rule fires |
| 2 | Sustained high CPU | HOLD for the first 5 s (persistence), then SCALE_OUT +1 |
| 3 | Hysteresis on reversal | After a scale-in, 77 % CPU is inside the band (75 × 1.05 = 78.75 %): HOLD; 82 % scales out |
| 4 | Critical spike | Two scale-out rules compete; priority 100 beats 80 → +2 replicas |
| 5 | Cooldown | Repeated scale-out is held until the 45 s cooldown expires |
| 6 | Policy conflict | Scale-out (priority 60) vs two scale-in rules (40, 30): scale-out wins |
| 7 | Scale-in consensus | Low CPU alone is not enough; CPU and memory must both be low |
| 8 | Direction change | Scale-in 16 s after a scale-out is blocked (30 s anti-flap delay) |
| 9 | All telemetry lost | Safety fallback HOLD |
| 10 | Missing CPU | Missing value is never read as 0 %: scale-in blocked |
| 11 | Max replicas | +2 clamped to 10; at 10, scale-out rejected |
| 12 | Min replicas | Scale-in at 2 replicas rejected |

Run one scenario on its own: `python scripts/demo_simulation.py 6`. List them: `--list`.

---

## D. Live benchmark on the cluster (about 10 minutes)

Runs one paired trial: the same seeded spike workload once under Native HPA and once under
KubePilot, one controller at a time. Use a **new tag** each time (`demo1`, `demo2`, …);
a tag that already has results is skipped.

1. In a **third PowerShell window**, show pods scaling live:
   ```powershell
   kubectl get pods -n autoscaling-demo -w
   ```
2. In the first window, start the trial pair (about 9-10 minutes):
   ```powershell
   python scripts/run_experimental_evaluation.py --scenarios spike --pairs 1 --tag demo1
   ```
   Each finished trial prints one line, for example
   `spike KubePilot p1 ...: peak=8 final=8 events=3 rev=0 resp=55ms err=0.0% cpu=86 ... valid=True`.
3. While it runs, explain: load is generated inside the cluster; during the HPA trial the
   HPA owns the Deployment and KubePilot is off; during the KubePilot trial the HPA is
   deleted and KubePilot scales live through the Kubernetes API.

**If you must stop it early** (Ctrl+C), clean up so the next run starts correctly:
```powershell
kubectl delete hpa sample-web-app -n autoscaling-demo --ignore-not-found
kubectl scale deployment sample-web-app -n autoscaling-demo --replicas=2
kubectl scale deployment autoscaling-controller -n autoscaling-demo --replicas=1
```

---

## E. Show the results

1. Analyse the demo trial together with the full campaigns:
   ```powershell
   python scripts/research_benchmark.py v2 r10 demo1
   ```
   This prints the nine report metrics (Table 8.6) for each campaign and rebuilds the figures and dashboard.
2. Open the interactive dashboard:
   ```powershell
   python -m http.server 8765 --directory experimental_evaluation/research_grade
   ```
   Then browse to <http://localhost:8765/benchmark_dashboard.html>. Pick the campaign
   (`demo1`, `r10` or `v2`), the scenario and the pair at the top. Stop the server with Ctrl+C.
3. Publication figures (PDF and PNG): `experimental_evaluation/research_grade/<tag>/figures/`.
4. Nine-metric table for the report: `experimental_evaluation/research_grade/<tag>/report_table_8_6.csv`.

What to say about the numbers: a single demo pair is an illustration; the claims rest on the
`v2` campaign (18 pairs, all six profiles) and `r10` (9 pairs), with 95 % confidence intervals
and Holm-corrected Wilcoxon tests. See `experimental_evaluation/BENCHMARK_METHODOLOGY_AUDIT.md`.

---

## Troubleshooting

**Docker Desktop: "An unexpected error occurred … remove …\*.sock: The file cannot be accessed by the system."**
Happens after an unclean shutdown. Click **Quit** (never *Reset to factory defaults*, which deletes
the cluster), then in PowerShell:
```powershell
Get-Process "Docker Desktop","com.docker.backend" -ErrorAction SilentlyContinue | Stop-Process -Force
Rename-Item "$env:LOCALAPPDATA\Docker\run" "run.old-$(Get-Date -Format yyyyMMddHHmm)"
Rename-Item "$env:LOCALAPPDATA\docker-secrets-engine" "docker-secrets-engine.old-$(Get-Date -Format yyyyMMddHHmm)"
```
Start Docker Desktop again. Quit Docker from its tray menu at the end of the day to avoid this.

**Pods show `Error` after a reboot.** Wait 1-2 minutes after `minikube start`; they restart on their own.
Then delete the load-generator pod so the runner recreates it:
`kubectl delete pod kp-loadgen -n autoscaling-demo --ignore-not-found`.

**`STOP: Prometheus not reachable`.** The port-forward window was closed; start step A.3 again.

**`HPA still present - aborting`.** A previous run was interrupted; run the clean-up commands in Part D.

**`Skipping existing trial`.** That tag already has results; use a new tag such as `demo2`.
