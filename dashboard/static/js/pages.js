/**
 * KubePilot dashboards (Grafana-style panels on uPlot). Each page has the panels for its own question:
 *  - Telemetry         : CPU, memory, request rate and replica (pod) history from Prometheus query_range
 *  - Decision Engine   : replica changes, policy triggers and decisions per interval from the controller audit log
 *  - Execution History : scaling executions — replica change, outcome and time to Kubernetes-verified Ready
 *  - Overview          : compact summaries only (sparklines, counts)
 * Only values returned by the backend are plotted; missing samples stay missing.
 */
(function () {
  "use strict";
  const $ = id => document.getElementById(id);
  const esc = s => (window.escapeHtml ? window.escapeHtml(String(s ?? "")) : KPChart.esc(s));
  const num = v => (v === null || v === undefined || v === "" ? NaN : Number(v));
  const cssVar = n => getComputedStyle(document.documentElement).getPropertyValue(n).trim();
  const C = () => ({
    cpu: cssVar("--kpc-cpu"), mem: cssVar("--kpc-mem"), rps: cssVar("--kpc-rps"), rep: cssVar("--kpc-rep"),
    target: cssVar("--kpc-target"), ok: cssVar("--kpc-ok"), warn: cssVar("--kpc-warn"), bad: cssVar("--kpc-bad"),
    hold: cssVar("--kpc-hold"), dry: cssVar("--kpc-dry"), okSoft: cssVar("--kpc-ok-soft"), muted: cssVar("--muted"),
    cat: [1, 2, 3, 4, 5, 6, 7, 8].map(i => cssVar(`--kpc-cat-${i}`)),
  });
  const METRICS = {
    cpu_utilization_percent: { label: "CPU utilization", unit: "%", color: "cpu", floor: 10 },
    memory_utilization_percent: { label: "Memory utilization", unit: "%", color: "mem", floor: 10 },
    http_requests_per_second: { label: "Request rate (per pod)", unit: "req/s", color: "rps", floor: 1 },
    running_pods: { label: "Running pods", unit: "pods", color: "rep", floor: 4, integer: true },
  };

  async function getJSON(url) {
    const res = await fetch(url, { cache: "no-store" });
    let body = null;
    try { body = await res.json(); } catch (_) { /* non-JSON */ }
    if (!res.ok || !body) throw new Error((body && body.error) || `HTTP ${res.status}`);
    return body;
  }
  const ft = (ts, full) => KPChart.fmtTime(ts, full);
  const fmtN = (v, d) => (isFinite(v) ? v.toFixed(d) : "—");
  const inspect = id => id && window.inspectDecision && window.inspectDecision(id);

  // ---------------------------------------------------------------- shared data
  let policyCache = null;
  async function policies() {
    if (!policyCache) { try { policyCache = (await getJSON("/api/policies")).policies || []; } catch (_) { policyCache = []; } }
    return policyCache;
  }

  function normDecision(r) {
    const d = r.decision || {}, g = r.guardrail || r.guardrail_evaluation || {}, e = r.execution || r.execution_result || {};
    const action = r.decision_type || r.proposed_action || d.action || "HOLD";
    const from = num(r.previous_replicas ?? d.current_replicas ?? e.initial_replicas);
    const to = num(r.requested_target_replicas ?? r.requested_replicas ?? d.target_replicas ?? from);
    const sp = r.selected_policy;
    const policyId = r.policy_id || (sp && typeof sp === "object" ? sp.id : null) || null;
    const evals = Array.isArray(r.evaluated_policies) ? r.evaluated_policies : [];
    const selEval = evals.find(x => x.policy_id === policyId) || null;
    const tele = r.telemetry_snapshot || r.metrics || {};
    const val = k => { const m = tele[k]; return m && typeof m === "object" ? num(m.value) : num(m); };
    const p = {
      id: r.decision_id || r.id || d.id || "", ts: Date.parse(r.timestamp) / 1000, action, from, to,
      confirmed: num(e.confirmed_replicas), policyId,
      policy: r.policy_name || (sp && typeof sp === "object" ? sp.name || sp.id : sp) || policyId,
      status: r.status || r.execution_status || "",
      proposed: selEval ? selEval.action : (action !== "HOLD" ? action : null),
      explanation: r.explanation || r.decision_explanation || d.explanation || "",
      guardrail: g.action ? `${g.action}${g.clamped ? " (clamped)" : ""}` : "—",
      rejection: r.guardrail_rejection_reason || g.rejection_reason || "",
      durationMs: num(e.execution_duration_ms), patchApplied: !!e.patch_applied,
      cpu: val("cpu_utilization_percent"), mem: val("memory_utilization_percent"), rps: val("http_requests_per_second"),
      evals,
    };
    const s = p.status;
    p.outcome = /FAILED/.test(s) ? "failed" : /DRY_RUN/.test(s) ? "dryrun" : /BLOCKED|REJECT/.test(s) ? "blocked"
      : /VERIFIED/.test(s) && action !== "HOLD" ? "verified" : /EXECUTED/.test(s) && action !== "HOLD" ? "executed" : "hold";
    p.isExecution = ["verified", "executed", "failed", "dryrun"].includes(p.outcome);
    return p;
  }
  let histP = null, histAt = 0;
  function decisions(force) {
    if (force || !histP || Date.now() - histAt > 8000) {
      histAt = Date.now();
      histP = getJSON("/api/history?limit=200").then(d => (d.records || []).map(normDecision).filter(p => isFinite(p.ts)).sort((a, b) => a.ts - b.ts));
      histP.catch(() => { histP = null; });
    }
    return histP;
  }
  const OUTCOME_LABEL = { verified: "Scaled · verified Ready", executed: "Scaled · not verified", failed: "Execution failed", dryrun: "Dry run (no mutation)", blocked: "Proposal blocked", hold: "Hold" };

  function decisionTip(p) {
    const change = p.outcome === "verified" || p.outcome === "executed" ? `${fmtN(p.from, 0)} → ${fmtN(p.confirmed, 0)} replicas`
      : p.isExecution ? `${fmtN(p.from, 0)} → ${fmtN(p.to, 0)} requested` : `stayed at ${fmtN(p.from, 0)}`;
    return `<b>${esc(p.action)} · ${esc(OUTCOME_LABEL[p.outcome])}</b><span>${esc(change)}${p.policy ? " · " + esc(p.policy) : ""}</span>` +
      (isFinite(p.durationMs) && p.patchApplied ? `<span>Ready after ${(p.durationMs / 1000).toFixed(1)} s</span>` : "") + `<em>Click to inspect the trace</em>`;
  }
  const annotationsFor = (list, c) => list.filter(p => p.isExecution).map(p => ({
    t: p.ts, id: p.id, html: decisionTip(p),
    color: p.outcome === "failed" ? c.bad : p.outcome === "dryrun" ? c.dry : c.ok,
  }));

  function makeOrUpdate(store, key, host, cfg) {
    if (!host) return null;
    if (!store[key]) store[key] = new KPChart.Panel(host, cfg); else store[key].update(cfg);
    return store[key];
  }
  function rangeButtons(root, onPick) {
    root.querySelectorAll("[data-range]").forEach(btn => btn.addEventListener("click", () => {
      root.querySelectorAll("[data-range]").forEach(b => b.setAttribute("aria-pressed", String(b === btn)));
      onPick(btn.dataset.range);
    }));
  }

  // ---------------------------------------------------------------- TELEMETRY
  function initTelemetry() {
    const root = $("telemetry-history");
    if (!root) return;
    const panels = {};
    let range = "1h", timer = null, first = true;
    KPChart.toolbar($("telemetry-toolbar"), "tel");
    const status = $("history-load-status");

    async function thresholds() {
      const out = {}, c = C();
      for (const p of (await policies()).filter(p => p.enabled !== false)) {
        (out[p.metric] = out[p.metric] || []).push({ value: Number(p.threshold), label: `${p.id} ${p.operator} ${p.threshold}`, color: p.action === "SCALE_IN" ? c.ok : c.warn });
      }
      return out;
    }

    async function load(resetZoom) {
      if (status) status.textContent = "Querying Prometheus…";
      try {
        const [h, recs, th] = await Promise.all([getJSON(`/api/telemetry/history?range=${range}`), decisions().catch(() => []), thresholds()]);
        const c = C();
        const ann = annotationsFor(recs.filter(p => p.ts >= h.start && p.ts <= h.end), c);
        root.querySelectorAll("[data-metric]").forEach(card => {
          const key = card.dataset.metric, m = METRICS[key];
          const s = (h.series || {})[key] || { points: [], status: "ERROR", error: "not returned" };
          makeOrUpdate(panels, key, card.querySelector(".kp-panel-body"), {
            group: "tel", domain: [h.start, h.end], keepZoom: !resetZoom && !first, height: 190, unit: m.unit, yFloor: m.floor, integer: m.integer,
            label: m.label, data: KPChart.align([s.points], h.step_seconds),
            series: [{ label: m.label, color: c[m.color], kind: key === "running_pods" ? "step" : "line", fill: true, unit: m.unit }],
            thresholds: th[key] || [], annotations: ann, onSelect: inspect,
            emptyText: s.status === "ERROR" ? `Query failed: ${s.error}` : "No samples recorded by Prometheus in this window",
          });
          const q = card.querySelector(".kp-query code"); if (q) q.textContent = s.query || "";
          const st = card.querySelector(".kp-panel-status");
          if (st) { st.textContent = s.status === "OK" ? `${s.points.length} samples · ${h.step_seconds}s step` : s.status; st.className = `kp-panel-status ${s.status === "OK" ? "" : "bad"}`; }
        });
        first = false;
        if (status) status.textContent = `Prometheus query_range · loaded ${new Date().toLocaleTimeString()} · ${ann.length} scaling execution${ann.length === 1 ? "" : "s"} annotated in this window`;
      } catch (e) {
        if (status) status.innerHTML = `<span class="kp-error">History unavailable: ${esc(e.message)}</span>`;
      }
    }
    function schedule() {
      clearInterval(timer);
      if (range === "15m" || range === "1h") timer = setInterval(() => { if (!document.hidden) load(false); }, 30000);
    }
    rangeButtons(root, r => { range = r; load(true); schedule(); });
    const reload = $("btn-history-reload"); if (reload) reload.addEventListener("click", () => load(false));
    document.querySelectorAll("[data-jump-metric]").forEach(tile => tile.addEventListener("click", () => {
      const card = root.querySelector(`[data-metric="${tile.dataset.jumpMetric}"]`);
      if (card) { card.scrollIntoView({ behavior: "smooth", block: "center" }); card.classList.add("kp-flash"); setTimeout(() => card.classList.remove("kp-flash"), 1200); }
    }));
    load(true); schedule();
  }

  // ---------------------------------------------------------------- DECISION ENGINE
  function initDecisionPanels() {
    const host = $("decision-replica-panel");
    if (!host) return;
    const panels = {};
    let sig = "";
    KPChart.toolbar($("decision-toolbar"), "dec");

    async function render(recs) {
      const c = C();
      const note = $("decision-history-note");
      if (!recs.length) {
        if (note) note.textContent = "No decisions have been recorded by this controller yet.";
        return;
      }
      const t0 = recs[0].ts, t1 = recs[recs.length - 1].ts, pad = Math.max(60, (t1 - t0) * 0.02), dom = [t0 - pad, t1 + pad];

      // 1. Replica changes: observed at evaluation, requested target, Kubernetes-confirmed Ready.
      const observed = recs.filter(p => isFinite(p.from)).map(p => [p.ts, p.from]);
      const requested = recs.filter(p => p.action !== "HOLD" && isFinite(p.to)).map(p => [p.ts, p.to]);
      const confirmed = recs.filter(p => p.outcome === "verified" && isFinite(p.confirmed))
        .map(p => [p.ts + (isFinite(p.durationMs) ? p.durationMs / 1000 : 0), p.confirmed]);
      makeOrUpdate(panels, "rep", host, {
        group: "dec", domain: dom, keepZoom: true, height: 220, unit: "replicas", integer: true, yFloor: 4, label: "Replica changes",
        data: KPChart.align([observed, requested, confirmed]),
        series: [
          { label: "Replicas at evaluation", color: c.rep, kind: "step", width: 2 },
          { label: "Requested target", color: c.target, kind: "points" },
          { label: "Verified Ready", color: c.ok, kind: "points" },
        ],
        legend: ["last", "min", "max"], annotations: annotationsFor(recs, c), onSelect: inspect,
      });

      // 2. Policy triggers: cycles in which each policy's condition held, per interval.
      const pols = (await policies()).slice().sort((a, b) => (b.priority || 0) - (a.priority || 0));
      const fired = new Map();
      for (const p of recs) for (const e of p.evals) if (e.matched) {
        if (!fired.has(e.policy_id)) fired.set(e.policy_id, []);
        fired.get(e.policy_id).push({ t: p.ts, key: e.policy_id });
      }
      const ids = pols.map(p => p.id).filter(id => fired.has(id)).concat([...fired.keys()].filter(id => !pols.some(p => p.id === id)));
      const items = ids.flatMap(id => fired.get(id));
      const bk = KPChart.bucketCounts(items, ids, dom[0], dom[1], 70);
      const st = KPChart.stackSeries(ids.map((id, i) => ({ label: (pols.find(p => p.id === id) || {}).name || id, color: c.cat[i % 8] })), ids.map(id => bk.cols[id]));
      makeOrUpdate(panels, "pol", $("decision-trigger-panel"), {
        group: "dec", domain: dom, keepZoom: true, height: 170, unit: "", integer: true, yFloor: 2, label: "Policy triggers",
        data: [bk.xs, ...st.cols], raw: st.raw, bucket: bk.size, series: st.series, legend: ["total"],
        emptyText: "No policy condition held in the recorded cycles",
      });

      // 3. Decisions per interval by final decision.
      const kinds = [
        { key: "out", label: "Scale-out executed", color: c.ok },
        { key: "in", label: "Scale-in executed", color: c.rps },
        { key: "blocked", label: "Proposal blocked (cooldown / guardrail)", color: c.warn },
        { key: "hold", label: "Hold (no rule fired)", color: c.hold },
      ];
      const kindOf = p => p.isExecution ? (p.action === "SCALE_IN" ? "in" : "out") : p.outcome === "blocked" ? "blocked" : "hold";
      const bk2 = KPChart.bucketCounts(recs.map(p => ({ t: p.ts, key: kindOf(p) })), kinds.map(k => k.key), dom[0], dom[1], 70);
      const st2 = KPChart.stackSeries(kinds.map(k => ({ label: k.label, color: k.color })), kinds.map(k => bk2.cols[k.key]));
      makeOrUpdate(panels, "dec", $("decision-outcome-panel"), {
        group: "dec", domain: dom, keepZoom: true, height: 170, unit: "", integer: true, yFloor: 2, label: "Decisions per interval",
        data: [bk2.xs, ...st2.cols], raw: st2.raw, bucket: bk2.size, series: st2.series, legend: ["total"],
      });
      if (note) note.textContent = `${recs.length} recorded cycles · ${ft(t0, true)} → ${ft(t1, false)} · controller audit log (most recent ${recs.length})`;
      renderDecisionTable(recs);
    }

    async function load() {
      try {
        const recs = await decisions(true);
        const s = recs.length + ":" + (recs.length ? recs[recs.length - 1].id : "");
        if (s === sig) return;
        sig = s; render(recs);
      } catch (e) {
        const note = $("decision-history-note");
        if (note) note.innerHTML = `<span class="kp-error">Decision history unavailable: ${esc(e.message)}</span>`;
      }
    }
    load();
    setInterval(() => { if (!document.hidden) load(); }, 10000);
  }

  const badgeClass = a => a === "SCALE_OUT" ? "badge-scale-out" : a === "SCALE_IN" ? "badge-scale-in" : "badge-hold";
  function renderDecisionTable(recs) {
    const tbody = $("decision-history-body");
    if (!tbody) return;
    const rows = recs.slice().reverse().slice(0, 30);
    tbody.innerHTML = rows.length ? rows.map(p => {
      const reps = p.outcome === "verified" || p.outcome === "executed" ? `${fmtN(p.from, 0)} → ${fmtN(p.confirmed, 0)}` : p.action !== "HOLD" ? `${fmtN(p.from, 0)} → ${fmtN(p.to, 0)} req.` : fmtN(p.from, 0);
      const cls = p.outcome === "verified" ? "kp-out-ok" : p.outcome === "failed" ? "kp-out-bad" : p.outcome === "blocked" ? "kp-out-warn" : "";
      return `<tr class="kp-row-click" data-id="${esc(p.id)}" tabindex="0" title="Inspect full trace">
        <td class="mono">${esc(ft(p.ts, false))}</td>
        <td><span class="action-badge ${badgeClass(p.action)}">${esc(p.action)}</span>${p.action === "HOLD" && p.proposed && p.proposed !== "HOLD" ? `<small class="muted"> (${esc(p.proposed)} proposed)</small>` : ""}</td>
        <td class="mono">${esc(reps)}</td><td>${esc(p.policy || "—")}</td>
        <td class="mono kp-metrics-cell">${fmtN(p.cpu, 1)}% · ${fmtN(p.mem, 1)}% · ${fmtN(p.rps, 1)}</td>
        <td>${esc(p.guardrail)}</td><td class="${cls}">${esc(p.status || "—")}</td></tr>`;
    }).join("") : `<tr><td colspan="7" class="empty-state">No recorded decisions.</td></tr>`;
    tbody.querySelectorAll(".kp-row-click").forEach(tr => {
      tr.addEventListener("click", () => inspect(tr.dataset.id));
      tr.addEventListener("keydown", e => { if (e.key === "Enter") inspect(tr.dataset.id); });
    });
  }

  // ---------------------------------------------------------------- EXECUTION HISTORY
  function initExecutionPanels() {
    const host = $("exec-change-panel");
    if (!host) return;
    const panels = {};
    let sig = "";
    KPChart.toolbar($("exec-toolbar"), "exec");

    function render(recs) {
      const c = C();
      const ex = recs.filter(p => p.isExecution);
      const note = $("exec-note");
      const stats = $("exec-stats");
      const durs = ex.filter(p => p.outcome === "verified" && isFinite(p.durationMs)).map(p => p.durationMs / 1000).sort((a, b) => a - b);
      const n = k => ex.filter(p => p.outcome === k).length;
      if (stats) stats.innerHTML = [
        ["Executions", ex.length, ""], ["Verified Ready", n("verified"), "ok"], ["Not verified", n("executed"), n("executed") ? "warn" : ""],
        ["Failed", n("failed"), n("failed") ? "bad" : ""], ["Dry run", n("dryrun"), ""],
        ["Time to Ready · median", durs.length ? `${durs[Math.floor(durs.length / 2)].toFixed(1)} s` : "—", ""],
        ["Time to Ready · max", durs.length ? `${durs[durs.length - 1].toFixed(1)} s` : "—", ""],
      ].map(([k, v, cls]) => `<div class="kp-stat-tile ${cls}"><span>${esc(k)}</span><b>${esc(v)}</b></div>`).join("");
      if (!ex.length) {
        if (note) note.textContent = `No scaling executions among the ${recs.length} most recent recorded decisions.`;
        return;
      }
      const t0 = recs[0].ts, t1 = recs[recs.length - 1].ts, pad = Math.max(60, (t1 - t0) * 0.02), dom = [t0 - pad, t1 + pad];
      const by = k => ex.filter(p => p.outcome === k);
      const delta = p => (p.outcome === "verified" || p.outcome === "executed") && isFinite(p.confirmed) ? p.confirmed - p.from : p.to - p.from;
      const groups = [
        { k: "verified", label: "Verified Ready", color: c.ok }, { k: "executed", label: "Applied, not verified", color: c.okSoft },
        { k: "failed", label: "Failed (requested change)", color: c.bad }, { k: "dryrun", label: "Dry run (requested change)", color: c.dry },
      ].filter(gp => by(gp.k).length);
      makeOrUpdate(panels, "chg", host, {
        group: "exec", domain: dom, keepZoom: true, height: 200, unit: "replicas", integer: true, label: "Replica change per execution",
        data: KPChart.align(groups.map(gp => by(gp.k).map(p => [p.ts, delta(p)]))),
        series: groups.map(gp => ({ label: gp.label, color: gp.color, kind: "bars", maxBar: 10 })),
        legend: ["total", "max"], annotations: ex.map(p => ({ t: p.ts, id: p.id, html: decisionTip(p), color: "transparent" })), onSelect: inspect,
      });
      const ready = ex.filter(p => p.patchApplied && isFinite(p.durationMs));
      makeOrUpdate(panels, "rdy", $("exec-ready-panel"), {
        group: "exec", domain: dom, keepZoom: true, height: 180, unit: "s", yFloor: 5, label: "Time to verified Ready",
        data: KPChart.align([ready.filter(p => p.outcome === "verified").map(p => [p.ts, p.durationMs / 1000]), ready.filter(p => p.outcome !== "verified").map(p => [p.ts, p.durationMs / 1000])]),
        series: [{ label: "Verified Ready", color: c.ok, kind: "bars", maxBar: 10, unit: "s" }, { label: "Not verified / failed", color: c.bad, kind: "bars", maxBar: 10, unit: "s" }],
        legend: ["mean", "min", "max"], annotations: ex.map(p => ({ t: p.ts, id: p.id, html: decisionTip(p), color: "transparent" })), onSelect: inspect,
        emptyText: "No executions applied a patch",
      });
      if (note) note.textContent = `${ex.length} scaling executions among ${recs.length} recorded decisions · ${ft(t0, true)} → ${ft(t1, false)}`;
    }
    async function load() {
      try {
        const recs = await decisions(true);
        const s = recs.length + ":" + (recs.length ? recs[recs.length - 1].id : "");
        if (s === sig) return;
        sig = s; render(recs);
      } catch (e) {
        const note = $("exec-note");
        if (note) note.innerHTML = `<span class="kp-error">Execution history unavailable: ${esc(e.message)}</span>`;
      }
    }
    load();
    setInterval(() => { if (!document.hidden) load(); }, 10000);
  }

  // ---------------------------------------------------------------- OVERVIEW
  function initOverview() {
    const hosts = document.querySelectorAll("[data-spark]");
    async function sparks() {
      try {
        const h = await getJSON("/api/telemetry/history?range=1h"), c = C();
        hosts.forEach(el => {
          const key = el.dataset.spark, m = METRICS[key], pts = ((h.series || {})[key] || {}).points || [];
          KPChart.spark(el.querySelector(".kp-spark"), pts, { start: h.start, end: h.end, step: h.step_seconds, color: c[m.color], unit: m.unit, name: m.label, minTop: m.floor });
          const st = KPChart.stats(pts), note = el.querySelector(".kp-spark-note");
          if (note) note.textContent = st ? `1h max ${KPChart.fmtVal(st.max[1], m.unit)} · min ${KPChart.fmtVal(st.min[1], m.unit)}` : "No samples in the last hour";
        });
      } catch (e) {
        hosts.forEach(el => { const n = el.querySelector(".kp-spark-note"); if (n) n.textContent = `History unavailable: ${e.message}`; });
      }
    }
    if (hosts.length) { sparks(); setInterval(() => { if (!document.hidden) sparks(); }, 60000); }
    const kpi = $("overview-activity-kpis");
    if (!kpi) return;
    async function activity() {
      try {
        const recs = await decisions(true), note = $("overview-decision-note");
        const n = k => recs.filter(p => p.outcome === k).length;
        const last = recs.slice().reverse().find(p => p.outcome === "verified");
        kpi.innerHTML = [
          ["Verified scaling", n("verified"), "ok"], ["Blocked proposals", n("blocked"), ""], ["Holds", n("hold"), ""], ["Failed", n("failed"), n("failed") ? "bad" : ""],
          ["Last verified scaling", last ? `${last.action} ${fmtN(last.from, 0)}→${fmtN(last.confirmed, 0)}` : "none recorded", "", last ? ft(last.ts, true) : ""],
        ].map(([k, v, cls, sub]) => `<div class="kp-stat-tile ${cls}"><span>${esc(k)}</span><b>${esc(v)}</b>${sub ? `<small>${esc(sub)}</small>` : ""}</div>`).join("");
        if (note) note.textContent = recs.length ? `Last ${recs.length} recorded decisions · ${ft(recs[0].ts, true)} → ${ft(recs[recs.length - 1].ts, false)}` : "No decisions recorded yet.";
      } catch (e) {
        kpi.innerHTML = `<p class="kp-error kp-pad">Decision history unavailable: ${esc(e.message)}</p>`;
      }
    }
    activity();
    setInterval(() => { if (!document.hidden) activity(); }, 15000);
  }

  // ---------------------------------------------------------------- system health diagnostics
  const ENDPOINT_CHECKS = [
    ["/healthz", "Dashboard liveness"],
    ["/readyz", "Dashboard readiness (controller loaded)"],
    ["/api/status", "Kubernetes + Prometheus connectivity"],
    ["/api/metrics", "Controller instant telemetry queries"],
    ["/api/telemetry/targets", "Prometheus scrape targets"],
    ["/api/telemetry/history?range=15m", "Prometheus range queries (charts)"],
    ["/api/history?limit=1", "Decision audit log"],
  ];

  async function runEndpointChecks() {
    const body = $("endpoint-checks-body");
    if (!body) return;
    const rows = [];
    for (const [url, purpose] of ENDPOINT_CHECKS) {
      const t0 = performance.now();
      let code = "—", result = "", cls = "kp-out-ok";
      try {
        const res = await fetch(url, { cache: "no-store" });
        code = res.status;
        let j = null; try { j = await res.json(); } catch (_) { /* not JSON */ }
        if (!res.ok) { cls = "kp-out-bad"; result = (j && (j.error || j.status)) || res.statusText; }
        else if (j && j.success === false) { cls = "kp-out-warn"; result = j.error || "reported success=false"; }
        else result = "OK";
      } catch (e) { cls = "kp-out-bad"; result = e.message; }
      const ms = performance.now() - t0;
      rows.push(`<tr><td class="mono">${esc(url)}</td><td>${esc(purpose)}</td><td class="mono">${esc(code)}</td>
        <td class="mono ${ms > 2000 ? "kp-out-warn" : ""}">${ms.toFixed(0)} ms</td><td class="${cls}">${esc(result)}</td></tr>`);
    }
    body.innerHTML = rows.join("");
    const t = $("endpoint-checks-time");
    if (t) t.textContent = `Last run ${new Date().toLocaleTimeString()} · response time includes the backend's own calls to Kubernetes/Prometheus`;
  }

  async function loadActiveConfig() {
    const dl = $("active-config");
    if (!dl) return;
    try {
      const s = await getJSON("/api/status");
      const g = s.guardrails || {};
      const t = s.target || {};
      const items = [
        ["Target", `${t.namespace || "?"} / ${t.deployment || "?"}`],
        ["Execution mode", s.mode || "—"],
        ["Live execution enabled", s.enable_live_execution ? "yes" : "no"],
        ["Replica bounds", `${g.min_replicas ?? "?"} – ${g.max_replicas ?? "?"}`],
        ["Max step", `+${g.max_scale_step_up ?? "?"} / −${g.max_scale_step_down ?? "?"} per action`],
        ["Global cooldown", `${g.cooldown_seconds ?? "?"} s`],
        ["Telemetry staleness limit", `${s.staleness_threshold_seconds ?? "?"} s`],
        ["Simulated telemetry", s.simulation_mode ? "ACTIVE (values are simulated)" : "off"],
      ];
      dl.innerHTML = items.map(([k, v]) => `<div><dt>${esc(k)}</dt><dd>${esc(v)}</dd></div>`).join("");
    } catch (e) {
      dl.innerHTML = `<div><dt>Status unavailable</dt><dd class="kp-error">${esc(e.message)}</dd></div>`;
    }
  }

  function initHealthDiagnostics() {
    if (!$("endpoint-checks-body")) return;
    const btn = $("btn-run-endpoint-checks");
    if (btn) btn.addEventListener("click", async () => { btn.disabled = true; await runEndpointChecks(); await loadActiveConfig(); btn.disabled = false; });
    runEndpointChecks();
    loadActiveConfig();
    setInterval(() => { if (!document.hidden) loadActiveConfig(); }, 15000);
  }

  // ---------------------------------------------------------------- policy activity (from recorded decisions)
  function initPolicyActivity() {
    const list = $("policy-activity-list");
    if (!list) return;
    async function load() {
      try {
        const [pol, hist] = await Promise.all([getJSON("/api/policies"), getJSON("/api/history?limit=200")]);
        const recs = hist.records || [];
        const stats = {};
        for (const p of pol.policies || []) stats[p.id] = { p, evaluated: 0, matched: 0, selected: 0, acted: 0, lastSel: null };
        for (const r of recs) {
          for (const ev of r.evaluated_policies || []) {
            const s = stats[ev.policy_id]; if (!s) continue;
            s.evaluated++; if (ev.matched) s.matched++;
          }
          const s = stats[r.policy_id];
          if (s && r.decision_type !== "HOLD" && !/BLOCKED|FAILED/.test(r.status || "")) s.acted++;
          if (s) { s.selected++; const ts = Date.parse(r.timestamp) / 1000; if (!s.lastSel || ts > s.lastSel) s.lastSel = ts; }
        }
        const rows = Object.values(stats).sort((a, b) => b.p.priority - a.p.priority);
        const max = Math.max(1, ...rows.map(s => s.evaluated));
        list.innerHTML = rows.map(s => `
          <a class="kp-activity-row" href="/decisions" title="Open the decision engine to inspect these decisions">
            <div><strong>${esc(s.p.name)}</strong><small class="mono">${esc(s.p.id)} · ${esc(s.p.metric)} ${esc(s.p.operator)} ${esc(s.p.threshold)} · P${esc(s.p.priority)}${s.p.enabled === false ? " · disabled" : ""}</small></div>
            <div class="kp-bar" title="condition held in ${s.matched} of ${s.evaluated} evaluations; chosen by PRAH ${s.selected} times; changed replicas ${s.acted} times">
              <i class="kp-bar-matched" style="width:${(s.matched / max * 100).toFixed(1)}%"></i>
              <i class="kp-bar-selected" style="width:${(s.selected / max * 100).toFixed(1)}%"></i>
            </div>
            <div class="kp-activity-num"><b>${s.acted}</b> acted · ${s.selected} selected · ${s.matched}/${s.evaluated} matched<br>
              <small>${s.lastSel ? "last selected " + esc(KPChart.fmtTime(s.lastSel, true)) : "never selected in this window"}</small></div>
          </a>`).join("") || `<p class="muted">No policies configured.</p>`;
        const note = $("policy-activity-note");
        if (note) note.textContent = recs.length
          ? `Across the ${recs.length} most recent recorded decisions: matched = the rule's condition held; selected = PRAH chose it (cooldown or hysteresis may still hold it); acted = it changed the replica count.`
          : "No recorded decisions yet.";
      } catch (e) {
        list.innerHTML = `<p class="kp-error">Policy activity unavailable: ${esc(e.message)}</p>`;
      }
    }
    load();
    setInterval(() => { if (!document.hidden) load(); }, 20000);
  }

  document.addEventListener("DOMContentLoaded", () => {
    initHealthDiagnostics();
    initPolicyActivity();
    if (!window.KPChart) return;
    initTelemetry();
    initDecisionPanels();
    initExecutionPanels();
    initOverview();
  });
})();
