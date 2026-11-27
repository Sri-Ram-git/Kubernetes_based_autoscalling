"""
KubePilot decision-logic demonstration (SIMULATED telemetry, no cluster needed).

Drives the real KubePilot modules - PolicyEngine (YAML rules), DecisionController (PRAH:
persistence, hysteresis band, priority arbitration, tie-break, direction-change delay, cooldown)
and GuardrailEngine (min/max replicas, step limits) - with scripted telemetry on a virtual clock.

Safety: nothing here talks to Kubernetes or Prometheus. Every metric is labelled SIMULATED and
replica counts are tracked inside this script only ("simulated execution").

Usage:
    python scripts/demo_simulation.py            # run all scenarios
    python scripts/demo_simulation.py 3 7        # run selected scenarios
    python scripts/demo_simulation.py --list     # list scenarios
    python scripts/demo_simulation.py --pause    # wait for Enter between scenarios (for presenting)
"""
from __future__ import annotations

import logging
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
logging.disable(logging.CRITICAL)  # keep the console readable; decisions are printed below

import yaml  # noqa: E402
from controller.decision_controller import DecisionController  # noqa: E402
from controller.guardrails import GuardrailEngine  # noqa: E402
from controller.policy_engine import PolicyEngine  # noqa: E402
from controller.telemetry import MetricSample, MetricStatus  # noqa: E402

POLICY_FILE = ROOT / "policies" / "scaling-policies.yaml"
T0 = 1_000_000.0  # virtual clock origin (seconds)

USE_COLOR = sys.stdout.isatty()
def c(code, s): return f"\033[{code}m{s}\033[0m" if USE_COLOR else s
GREEN, YELLOW, RED, CYAN, DIM, BOLD = "32", "33", "31", "36", "2", "1"


class Sim:
    """One isolated KubePilot decision pipeline with simulated replicas and a virtual clock."""

    def __init__(self, replicas: int):
        cfg = yaml.safe_load(POLICY_FILE.read_text(encoding="utf-8"))
        g = cfg["guardrails"]
        self.policies = PolicyEngine(str(POLICY_FILE))
        self.dc = DecisionController(
            self.policies,
            default_cooldown_seconds=g["cooldown_seconds"],
            hysteresis_band_percent=g["hysteresis_band_percent"],
            min_direction_flip_delay_seconds=g["min_direction_flip_delay_seconds"],
            require_scale_in_consensus=g["require_scale_in_consensus"],
        )
        self.guard = GuardrailEngine(min_replicas=g["min_replicas"], max_replicas=g["max_replicas"],
                                     max_scale_step_up=g["max_scale_step_up"], max_scale_step_down=g["max_scale_step_down"],
                                     dry_run=False, enable_live_execution=True)  # authorise -> simulated execution
        self.replicas = replicas
        self.cooldowns = {p["id"]: p.get("cooldown_seconds", g["cooldown_seconds"]) for p in cfg["policies"]}
        self.default_cd = g["cooldown_seconds"]

    def step(self, t: float, cpu=None, mem=None, rps=None, status=None):
        """Run one control cycle at virtual time t (seconds). status: {metric: 'MISSING'|'STALE'}."""
        now = T0 + t
        status = status or {}
        vals = {"cpu_utilization_percent": cpu, "memory_utilization_percent": mem, "http_requests_per_second": rps}
        metrics = {}
        for name, v in vals.items():
            st = MetricStatus(status.get(name, "SIMULATED"))
            metrics[name] = MetricSample(metric_name=name, value=None if st == MetricStatus.MISSING else v,
                                         timestamp=now - (120 if st == MetricStatus.STALE else 0), status=st,
                                         source="simulated", unit="req/s" if name.startswith("http") else "%")
        before = self.replicas
        d = self.dc.compute_decision(metrics, current_replicas=before, now=now)
        gr = self.guard.validate_action(d.action, before, d.target_replicas, d.proposed_replica_delta)
        if gr.approved and gr.action == "EXECUTE":
            self.replicas = gr.authorized_target_replicas
            self.dc.record_action_executed(d.action, d.selected_policy_id,
                                           self.cooldowns.get(d.selected_policy_id, self.default_cd), now=now)
        self._print(t, vals, status, d, gr, before)
        return d, gr

    def _print(self, t, vals, status, d, gr, before):
        def mv(name, unit):
            s = status.get(name)
            if s == "MISSING":
                return c(RED, "MISSING")
            if s == "STALE":
                return c(RED, f"{vals[name]:g}{unit} STALE")
            return f"{vals[name]:g}{unit}"
        inp = f"CPU {mv('cpu_utilization_percent', '%')}, Mem {mv('memory_utilization_percent', '%')}, RPS {mv('http_requests_per_second', '/s')}"
        col = GREEN if d.action == "SCALE_OUT" else YELLOW if d.action == "SCALE_IN" else CYAN
        after = self.replicas
        rep = f"{before} -> {after}" if after != before else f"{before}"
        gtxt = {"EXECUTE": c(GREEN, "APPROVED"), "HOLD": "no action", "REJECTED": c(RED, "REJECTED")}.get(gr.action, gr.action)
        if gr.clamped:
            gtxt += c(YELLOW, " (clamped)")
        print(f"  t={t:>5.0f}s  {inp}")
        print(f"          decision {c(col, f'{d.action:<9}')} policy {d.selected_policy_id or '-':<20} "
              f"guardrail {gtxt:<10}  replicas {c(BOLD, rep)}")
        n_prop = len(d.competing_proposals or [])
        if n_prop > 1:
            print(c(DIM, f"          competing proposals: " + ", ".join(
                f"{p.get('policy_id')}({p.get('action')}, prio {p.get('priority')})" for p in d.competing_proposals)))
        why = (gr.rejection_reason if gr.action == "REJECTED" else d.explanation) or ""
        print(c(DIM, "          why: " + why.replace("\n", " ")[:220]))


SCENARIOS = []
def scenario(title, expect):
    def deco(fn):
        SCENARIOS.append((title, expect, fn)); return fn
    return deco


@scenario("Normal load - nothing to do", "HOLD: no rule condition is met")
def s1():
    s = Sim(2); s.step(0, cpu=50, mem=50, rps=20)


@scenario("Sustained high CPU - persistence rule", "HOLD until CPU stays > 75 % for the rule's 5 s duration, then SCALE_OUT +1")
def s2():
    s = Sim(2)
    s.step(0, cpu=84, mem=50, rps=20)
    s.step(3, cpu=84, mem=50, rps=20)
    s.step(6, cpu=84, mem=50, rps=20)


@scenario("Hysteresis band on direction reversal",
          "After a scale-in, CPU 77 % (above 75 % but inside the band 75 x 1.05 = 78.75 %) does not scale out; 82 % does")
def s3():
    s = Sim(5)
    s.step(0, cpu=10, mem=20, rps=5)
    s.step(6, cpu=10, mem=20, rps=5)      # scale-in executes
    s.step(80, cpu=77, mem=50, rps=20)    # cooldown and flip delay over; 77 % is inside the deadband
    s.step(90, cpu=77, mem=50, rps=20)
    s.step(96, cpu=82, mem=50, rps=20)    # above 78.75 % -> scale-out allowed


@scenario("Critical spike - priority arbitration", "SCALE_OUT +2 by CPU_CRITICAL_SPIKE (priority 100) over CPU_HIGH_LOAD (80)")
def s4():
    s = Sim(2)
    s.step(0, cpu=84, mem=50, rps=20)     # high-load rule starts its 5 s persistence timer
    s.step(6, cpu=97, mem=50, rps=20)     # spike: both CPU rules propose in the same cycle


@scenario("Cooldown - no repeated scaling", "First cycle scales out; the next cycles HOLD until the 45 s cooldown expires")
def s5():
    s = Sim(2)
    s.step(0, cpu=97, mem=50, rps=20)
    s.step(20, cpu=97, mem=50, rps=20)
    s.step(50, cpu=97, mem=50, rps=20)


@scenario("Policy conflict - scale-out vs scale-in",
          "High request rate (scale out, prio 60) vs low CPU + low memory (scale in, prio 40/30): higher priority scale-out wins")
def s6():
    s = Sim(4)
    s.step(0, cpu=10, mem=20, rps=20)     # low CPU + memory start their 5 s persistence timers
    s.step(6, cpu=10, mem=20, rps=200)    # traffic surge: three proposals compete in the same cycle


@scenario("Scale-in needs consensus", "Low CPU alone -> HOLD; low CPU and low memory for 5 s -> SCALE_IN -1")
def s7():
    s = Sim(5)
    s.step(0, cpu=10, mem=60, rps=5)
    s.step(6, cpu=10, mem=60, rps=5)
    s.step(10, cpu=10, mem=20, rps=5)
    s.step(16, cpu=10, mem=20, rps=5)


@scenario("Direction-change protection", "After a scale-out, an immediate scale-in is blocked (30 s delay and cooldown)")
def s8():
    s = Sim(4)
    s.step(0, cpu=97, mem=50, rps=20)
    s.step(10, cpu=10, mem=20, rps=5)
    s.step(16, cpu=10, mem=20, rps=5)
    s.step(80, cpu=10, mem=20, rps=5)
    s.step(86, cpu=10, mem=20, rps=5)


@scenario("Fail-closed telemetry - all metrics unavailable", "Safety fallback HOLD: zero visibility, no action")
def s9():
    s = Sim(3)
    s.step(0, cpu=0, mem=0, rps=0, status={"cpu_utilization_percent": "MISSING",
                                          "memory_utilization_percent": "MISSING",
                                          "http_requests_per_second": "STALE"})


@scenario("Fail-closed telemetry - missing CPU is not zero",
          "Memory is low, but CPU is MISSING: scale-in is blocked instead of reading the missing CPU as 0 %")
def s10():
    s = Sim(4)
    s.step(0, cpu=0, mem=20, rps=5, status={"cpu_utilization_percent": "MISSING"})
    s.step(6, cpu=0, mem=20, rps=5, status={"cpu_utilization_percent": "MISSING"})


@scenario("Guardrail - maximum replicas", "At 9 replicas a +2 step is clamped to 10; at 10 replicas scale-out is refused")
def s11():
    s = Sim(9)
    s.step(0, cpu=97, mem=50, rps=20)
    s.step(60, cpu=97, mem=50, rps=20)


@scenario("Guardrail - minimum replicas", "At the 2-replica floor a scale-in is refused")
def s12():
    s = Sim(2)
    s.step(0, cpu=10, mem=20, rps=5)
    s.step(6, cpu=10, mem=20, rps=5)


def main(argv):
    if "--list" in argv:
        for i, (t, e, _) in enumerate(SCENARIOS, 1):
            print(f"{i:>2}. {t}  ->  {e}")
        return
    pause = "--pause" in argv
    pick = [int(a) for a in argv if a.isdigit()] or list(range(1, len(SCENARIOS) + 1))
    print(c(BOLD, "KubePilot decision-logic demonstration") + c(DIM, f"  (policies: {POLICY_FILE.relative_to(ROOT)})"))
    print(c(DIM, "All telemetry is SIMULATED; replica changes are simulated; no cluster is contacted.\n"))
    for i in pick:
        title, expect, fn = SCENARIOS[i - 1]
        print(c(BOLD, f"[{i}] {title}"))
        print(c(DIM, f"    expected: {expect}"))
        fn()
        print()
        if pause and i != pick[-1]:
            input(c(DIM, "    press Enter for the next scenario..."))


if __name__ == "__main__":
    main(sys.argv[1:])
