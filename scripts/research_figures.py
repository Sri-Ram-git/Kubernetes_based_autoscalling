"""
Publication-quality figures for research_benchmark.py (IEEE column widths, serif type,
colour-blind-safe Okabe-Ito palette, vector PDF + 300 dpi PNG). Plots only values computed
from raw trials; error bars are 95 % Student-t confidence intervals over trials.
"""
from __future__ import annotations

import math
from collections import defaultdict
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
from scipy import stats as st  # noqa: E402

COL = {"HPA": "#0072B2", "KubePilot": "#D55E00"}
MARK = {"HPA": "o", "KubePilot": "s"}
ONE_COL, TWO_COL = 3.5, 7.16
SC_LABEL = {"low": "Low", "moderate": "Mod.", "spike": "Spike", "sustained_high": "Sust.",
            "reduction_recovery": "Red./rec.", "variable": "Var."}
SC_FULL = {"low": "Low", "moderate": "Moderate", "spike": "Spike", "sustained_high": "Sustained high",
           "reduction_recovery": "Reduction/recovery", "variable": "Variable"}
# Relative paired differences are ill-defined when the HPA baseline is frequently zero.
FOREST_EXCLUDE = {"over_prov_pct", "under_prov_pct", "reversals", "error_pct", "time_over_target_pct"}

plt.rcParams.update({
    "font.family": "serif", "font.serif": ["Times New Roman", "Times", "DejaVu Serif"],
    "font.size": 8, "axes.titlesize": 8.5, "axes.labelsize": 8, "legend.fontsize": 7,
    "xtick.labelsize": 7, "ytick.labelsize": 7, "axes.linewidth": 0.6, "grid.linewidth": 0.4,
    "axes.grid": True, "grid.alpha": 0.35, "axes.spines.top": False, "axes.spines.right": False,
    "savefig.bbox": "tight", "savefig.pad_inches": 0.02, "pdf.fonttype": 42, "ps.fonttype": 42,
})


def _save(fig, od, name):
    fig.savefig(od / f"{name}.pdf"); fig.savefig(od / f"{name}.png", dpi=300); plt.close(fig)


def _ci(v):
    v = np.asarray([x for x in v if x is not None], float)
    if len(v) < 2:
        return (float(v.mean()) if len(v) else np.nan), 0.0
    return float(v.mean()), float(st.t.ppf(0.975, len(v) - 1) * v.std(ddof=1) / math.sqrt(len(v)))


def _vals(res, sc, sy, k):
    return [t["metrics"][k] for t in res["trials"]
            if t["valid"] and t["system"] == sy and t["scenario"] == sc and t["metrics"][k] is not None]


def fig_scenario_bars(res, od, M, keys, name, ncols=3):
    scs = res["scenarios"]
    nrows = math.ceil(len(keys) / ncols)
    fig, axes = plt.subplots(nrows, ncols, figsize=(TWO_COL, 1.95 * nrows), squeeze=False)
    x = np.arange(len(scs)); w = 0.36
    for ax, k in zip(axes.flat, keys):
        for j, sy in enumerate(("HPA", "KubePilot")):
            mh = [_ci(_vals(res, sc, sy, k)) for sc in scs]
            pos = x + (j - 0.5) * w
            # all plotted quantities are non-negative: clip the lower whisker at 0 (asymmetric CI display)
            lo = [min(h, m) if not np.isnan(m) else 0 for m, h in mh]
            ax.bar(pos, [m for m, _ in mh], w, yerr=[lo, [h for _, h in mh]], color=COL[sy], alpha=0.85,
                   error_kw=dict(lw=0.6, capsize=1.8, capthick=0.6), label=sy, zorder=2)
            for i, sc in enumerate(scs):  # individual trials
                v = _vals(res, sc, sy, k)
                ax.scatter(np.full(len(v), pos[i]) + np.linspace(-0.07, 0.07, len(v)), v, s=4,
                           color="black", alpha=0.55, lw=0, zorder=3)
        lab, unit = M[k][0], M[k][1]
        ax.set_title(lab, loc="left"); ax.set_ylabel(unit)
        ax.set_xticks(x); ax.set_xticklabels([SC_LABEL.get(s, s) for s in scs])
        if k in ("cpu_mean_pct",):
            ax.axhline(75, color="0.3", lw=0.6, ls="--"); ax.text(len(scs) - 0.5, 77, "target 75 %", fontsize=6, ha="right")
    for ax in list(axes.flat)[len(keys):]:
        ax.axis("off")
    axes.flat[0].legend(frameon=False, loc="upper left")
    fig.tight_layout(h_pad=0.8, w_pad=0.6)
    _save(fig, od, name)


def fig_forest(res, od, M):
    """Pooled paired relative difference (KP - HPA) / HPA per metric, mean and 95 % CI over pairs."""
    pairs = defaultdict(dict)
    for t in res["trials"]:
        if t["valid"]:
            pairs[(t["scenario"], t["pair"])][t["system"]] = t["metrics"]
    keys = [k for k, v in M.items() if v[2] != "context" and k not in FOREST_EXCLUDE]
    rows = []
    for k in keys:
        rel = [(p["KubePilot"][k] - p["HPA"][k]) / abs(p["HPA"][k]) * 100 for p in pairs.values()
               if len(p) == 2 and p["HPA"][k] not in (None, 0) and p["KubePilot"][k] is not None]
        if len(rel) >= 2:
            m, h = _ci(rel)
            if M[k][2] == "higher":
                m = -m  # orient so that negative always means "KubePilot better"
            rows.append((M[k][0], m, h, len(rel)))
    if not rows:
        return
    fig, ax = plt.subplots(figsize=(ONE_COL, 0.24 * len(rows) + 0.7))
    y = np.arange(len(rows))[::-1]
    for yi, (lab, m, h, n) in zip(y, rows):
        c = COL["KubePilot"] if m + h < 0 else (COL["HPA"] if m - h > 0 else "0.45")
        ax.errorbar(m, yi, xerr=h, fmt="o", ms=3, color=c, elinewidth=0.8, capsize=2)
        ax.text(1.02, yi, f"n={n}", transform=ax.get_yaxis_transform(), fontsize=6, va="center")
    ax.axvline(0, color="0.2", lw=0.6)
    ax.set_yticks(y); ax.set_yticklabels([r[0] for r in rows])
    ax.set_xlabel("Paired relative difference, mean and 95 % CI (%)\n← KubePilot better | HPA better →")
    ax.grid(axis="y", alpha=0)
    _save(fig, od, "fig_paired_forest")


def fig_timeseries(res, od, sc, pair=1):
    ser = {sy: res["series"].get(f"{sc}|p{pair}|{sy}") for sy in ("HPA", "KubePilot")}
    if not all(ser.values()):
        return
    fig, axes = plt.subplots(3, 1, figsize=(TWO_COL, 4.2), sharex=True)
    load = ser["HPA"]
    for ax in axes:
        ax2 = ax.twinx(); ax2.fill_between(load["t"], load["load"], step="post", color="0.85", lw=0, zorder=0)
        ax2.set_ylim(0, max(1, max(load["load"])) * 3.2); ax2.set_yticks([]); ax2.grid(False)
        ax2.spines["right"].set_visible(False); ax.set_zorder(ax2.get_zorder() + 1); ax.patch.set_visible(False)
    for sy, s in ser.items():
        axes[0].step(s["t"], s["ready"], where="post", color=COL[sy], lw=1.1, label=f"{sy} ready")
        axes[0].step(s["t"], s["desired"], where="post", color=COL[sy], lw=0.7, ls=":", label=f"{sy} desired")
        axes[1].plot(s["t"], [np.nan if v is None else v for v in s["cpu"]], color=COL[sy], lw=0.9, label=sy)
        axes[2].plot(s["bin_t"], [np.nan if v is None else v for v in s["lat_p95"]], color=COL[sy], lw=0.9,
                     marker=MARK[sy], ms=2, label=sy)
        for e in s["events"]:
            axes[0].axvline(e["t"], color=COL[sy], lw=0.4, alpha=0.35)
    axes[0].set_ylabel("Replicas"); axes[0].legend(ncol=4, frameon=False, loc="upper left", fontsize=6)
    axes[1].axhline(75, color="0.3", lw=0.6, ls="--"); axes[1].set_ylabel("CPU (% of request)")
    axes[2].set_ylabel("Latency p95 (ms)\n5 s bins"); axes[2].set_xlabel("Time since load start (s)")
    axes[1].legend(frameon=False, loc="upper left", ncol=2)
    axes[0].set_title(f"Scenario: {SC_FULL.get(sc, sc)} (pair {pair}); grey = offered load level",
                      loc="left")
    fig.tight_layout(h_pad=0.4)
    _save(fig, od, f"fig_timeseries_{sc}")


def fig_latency_ecdf(res, od):
    scs = res["scenarios"]
    ncols = min(3, len(scs)); nrows = math.ceil(len(scs) / ncols)
    fig, axes = plt.subplots(nrows, ncols, figsize=(TWO_COL, 1.8 * nrows), squeeze=False, sharey=True)
    for ax, sc in zip(axes.flat, scs):
        for sy in ("HPA", "KubePilot"):
            v = np.sort(np.asarray(res["lat_samples"].get(f"{sc}|{sy}", []), float))
            if len(v):
                ax.step(v, np.arange(1, len(v) + 1) / len(v), where="post", color=COL[sy], lw=0.9, label=sy)
        ax.set_xscale("log"); ax.set_title(SC_FULL.get(sc, sc), loc="left")
        for q in (0.95, 0.99):
            ax.axhline(q, color="0.5", lw=0.4, ls=":")
        ax.set_xlabel("Client latency (ms, log)")
    for ax in list(axes.flat)[len(scs):]:
        ax.axis("off")
    axes[0][0].set_ylabel("ECDF"); axes[0][0].legend(frameon=False, loc="lower right")
    fig.tight_layout()
    _save(fig, od, "fig_latency_ecdf")


def fig_scaling_decomposition(res, od):
    """Stacked detection + actuation time of the first scale-out, per scenario and system."""
    scs = [sc for sc in res["scenarios"] if any(_vals(res, sc, sy, "response_s") for sy in ("HPA", "KubePilot"))]
    if not scs:
        return
    fig, ax = plt.subplots(figsize=(ONE_COL, 2.1))
    x = np.arange(len(scs)); w = 0.36
    for j, sy in enumerate(("HPA", "KubePilot")):
        det = [_ci(_vals(res, sc, sy, "detection_s")) for sc in scs]
        act = [_ci(_vals(res, sc, sy, "actuation_s")) for sc in scs]
        pos = x + (j - 0.5) * w
        ax.bar(pos, [d[0] for d in det], w, color=COL[sy], alpha=0.95, label=f"{sy} detection")
        ax.bar(pos, [a[0] for a in act], w, bottom=[d[0] for d in det], color=COL[sy], alpha=0.4,
               hatch="////", edgecolor="white", lw=0, label=f"{sy} actuation")
        tot = [_ci(_vals(res, sc, sy, "response_s")) for sc in scs]
        ax.errorbar(pos, [t[0] for t in tot], yerr=[t[1] for t in tot], fmt="none", ecolor="0.2", elinewidth=0.6, capsize=1.8)
    ax.set_xticks(x); ax.set_xticklabels([SC_LABEL.get(s, s) for s in scs])
    ax.set_ylabel("Time from load onset (s)"); ax.legend(frameon=False, fontsize=6, ncol=2, loc="upper left")
    ax.set_ylim(top=ax.get_ylim()[1] * 1.25)
    _save(fig, od, "fig_scaling_decomposition")


def make_figures(res, od: Path, M):
    od.mkdir(parents=True, exist_ok=True)
    fig_scenario_bars(res, od, M, ["response_s", "lat_mean_ms", "lat_p95_ms", "lat_p99_ms", "cpu_mean_pct", "mem_mean_pct"],
                      "fig_performance_by_scenario")
    fig_scenario_bars(res, od, M, ["efficiency_pct", "replica_seconds", "under_prov_pct", "events", "accuracy_pct", "replica_mae"],
                      "fig_resources_stability_by_scenario")
    fig_forest(res, od, M)
    fig_latency_ecdf(res, od)
    fig_scaling_decomposition(res, od)
    for sc in res["scenarios"]:
        fig_timeseries(res, od, sc)
