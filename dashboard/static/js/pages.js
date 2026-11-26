/**
 * KubePilot page charts. Each page gets the chart that answers its own question:
 *  - Telemetry        : recorded CPU / memory / request-rate trends (Prometheus query_range), synchronised,
 *                       with policy thresholds and verified scaling actions as context
 *  - Execution History: replica transitions over time from the controller audit log, plus time to verified Ready
 *  - Decision Engine  : policy evaluation matrix (matched / selected per policy, per cycle) and outcome volume
 *  - Workloads        : observed pod count (cAdvisor) against the guardrail replica bounds
 *  - Overview         : compact summaries only (sparklines, activity counts, a one-line outcome strip)
 * Every chart is drawn from what the backend returned; missing data is shown as missing.
 */
(function () {
  "use strict";
  const $ = id => document.getElementById(id);
  const esc = s => (window.escapeHtml ? window.escapeHtml(String(s ?? "")) : String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c])));
  const num = v => (v === null || v === undefined || v === "" ? NaN : Number(v));
  const cssVar = n => getComputedStyle(document.documentElement).getPropertyValue(n).trim();
  const METRICS = {
    cpu_utilization_percent: { label: "CPU utilization", short: "CPU", unit: "%", color: "--kpc-s1", floor: 10 },
    memory_utilization_percent: { label: "Memory utilization", short: "Memory", unit: "%", color: "--kpc-s2", floor: 10 },
    http_requests_per_second: { label: "HTTP request rate (per pod)", short: "Req/s", unit: "req/s", color: "--kpc-s3", floor: 1 },
    running_pods: { label: "Pods reporting to cAdvisor", short: "Pods", unit: "pods", color: "--ink", floor: 2 },
  };
  const C = () => ({
    s1: cssVar("--kpc-s1"), s2: cssVar("--kpc-s2"), s3: cssVar("--kpc-s3"), ink: cssVar("--ink"), muted: cssVar("--muted"),
    faint: cssVar("--faint"), ok: cssVar("--green"), warn: cssVar("--amber"), bad: cssVar("--red"), target: cssVar("--kpc-target"),
  });

  async function getJSON(url) {
    const res = await fetch(url, { cache: "no-store" });
    let body = null;
    try { body = await res.json(); } catch (_) { /* non-JSON error */ }
    if (!res.ok || !body) throw new Error((body && body.error) || `HTTP ${res.status}`);
    return body;
  }

  // ---------------------------------------------------------------- shared data: policies, decisions
  let policyCache = null;
  async function policies() {
    if (!policyCache) {
      try { policyCache = (await getJSON("/api/policies")).policies || []; } catch (_) { policyCache = []; }
    }
    return policyCache;
  }
  async function policyThresholds() {
    const out = {}, c = C();
    for (const p of (await policies()).filter(p => p.enabled !== false)) {
      (out[p.metric] = out[p.metric] || []).push({
        value: Number(p.threshold), label: `${p.id} ${p.operator} ${p.threshold}`,
        color: p.action === "SCALE_IN" ? c.ok : c.warn,
      });
    }
    return out;
  }

  /** Normalise one audit record. Proposals, guardrail results and verified outcomes are kept apart. */
  function normDecision(r) {
    const d = r.decision || {}, g = r.guardrail || r.guardrail_evaluation || {}, e = r.execution || r.execution_result || {};
    const action = r.decision_type || r.proposed_action || d.action || "HOLD";
    const from = num(r.previous_replicas ?? d.current_replicas ?? e.initial_replicas);
    const to = num(r.requested_target_replicas ?? r.requested_replicas ?? d.target_replicas ?? from);
    const confirmed = num(e.confirmed_replicas);
    const sp = r.selected_policy;
    const policyId = r.policy_id || (sp && typeof sp === "object" ? sp.id : null) || null;
    const policy = r.policy_name || (sp && typeof sp === "object" ? sp.name || sp.id : sp) || policyId;
    const evals = Array.isArray(r.evaluated_policies) ? r.evaluated_policies : [];
    const selEval = evals.find(x => x.policy_id === policyId) || null;
    const tele = r.telemetry_snapshot || r.metrics || {};
    const val = k => { const m = tele[k]; return m && typeof m === "object" ? num(m.value) : num(m); };
    const status = r.status || r.execution_status || "";
    const p = {
      id: r.decision_id || r.id || d.id || "", ts: Date.parse(r.timestamp) / 1000, action, from, to, confirmed,
      result: num(r.resulting_replicas ?? e.confirmed_replicas ?? from), policy, policyId, status,
      // what the selected policy asked for, even when cooldown/guardrails turned the decision into HOLD
      proposed: selEval ? selEval.action : (action !== "HOLD" ? action : null),
      proposedDelta: selEval ? num(selEval.replica_delta) : num(r.replica_delta),
      mode: r.mode || "", source: r.decision_source || "",
      explanation: r.explanation || r.decision_explanation || d.explanation || "",
      guardrail: g.action ? `${g.action}${g.clamped ? " (clamped)" : ""}` : "—",
      rejection: r.guardrail_rejection_reason || g.rejection_reason || "",
      durationMs: num(e.execution_duration_ms), patchApplied: !!e.patch_applied, dryRun: !!e.dry_run,
      execMessage: e.message || "", verification: r.verification_status || "",
      cpu: val("cpu_utilization_percent"), mem: val("memory_utilization_percent"), rps: val("http_requests_per_second"),
      evals, validity: r.telemetry_validity || "",
    };
    p.outcome = outcomeOf(p);
    return p;
  }
  function outcomeOf(p) {
    const s = p.status || "";
    if (/FAILED/.test(s)) return "failed";
    if (/DRY_RUN/.test(s)) return "dryrun";
    if (/BLOCKED|REJECT/.test(s)) return "blocked";
    if (/VERIFIED/.test(s) && p.action !== "HOLD") return "verified";
    if (/EXECUTED/.test(s) && p.action !== "HOLD") return "executed";
    return "hold";
  }
  const OUTCOMES = () => {
    const c = C();
    return [
      { key: "verified", label: "Scaled · verified Ready", color: c.ok },
      { key: "executed", label: "Scaled · not yet verified", color: cssVar("--kpc-ok-soft") || c.ok },
      { key: "dryrun", label: "Dry run (no mutation)", color: c.target },
      { key: "blocked", label: "Proposal blocked", color: c.warn },
      { key: "failed", label: "Execution failed", color: c.bad },
      { key: "hold", label: "Hold (no rule fired)", color: cssVar("--kpc-hold") || c.faint },
    ];
  };
  const outcomeMeta = k => OUTCOMES().find(o => o.key === k) || OUTCOMES()[5];

  let historyPromise = null, historyAt = 0;
  async function decisions(force) {
    if (force || !historyPromise || Date.now() - historyAt > 8000) {
      historyAt = Date.now();
      historyPromise = getJSON("/api/history?limit=200").then(d => (d.records || []).map(normDecision).filter(p => isFinite(p.ts)).sort((a, b) => a.ts - b.ts));
      historyPromise.catch(() => { historyPromise = null; });
    }
    return historyPromise;
  }
  const inspect = id => id && window.inspectDecision && window.inspectDecision(id);
  const fmtN = (v, d) => (isFinite(v) ? v.toFixed(d) : "—");
  const ft = (ts, full) => KPChart.fmtTime(ts, full);

  function decisionTip(p) {
    const o = outcomeMeta(p.outcome);
    const change = p.outcome === "verified" || p.outcome === "executed" ? `${fmtN(p.from, 0)} → ${fmtN(p.confirmed, 0)} replicas`
      : p.outcome === "dryrun" || p.outcome === "failed" ? `${fmtN(p.from, 0)} → ${fmtN(p.to, 0)} requested`
      : p.proposed && p.proposed !== "HOLD" ? `${p.proposed} ${isFinite(p.proposedDelta) ? (p.proposedDelta > 0 ? "+" : "") + p.proposedDelta : ""} proposed · stayed at ${fmtN(p.from, 0)}`
      : `held at ${fmtN(p.from, 0)} replicas`;
    return `<div class="kpc-tip-time">${esc(ft(p.ts, true))}</div>
      <div class="kpc-tip-row"><i style="background:${o.color}"></i><b>${esc(o.label)}</b></div>
      <div class="kpc-tip-kv"><span>Change</span><b>${esc(change)}</b></div>
      ${p.policy ? `<div class="kpc-tip-kv"><span>Policy</span><b>${esc(p.policy)}</b></div>` : ""}
      ${isFinite(p.durationMs) && p.patchApplied ? `<div class="kpc-tip-kv"><span>Time to Ready</span><b>${(p.durationMs / 1000).toFixed(1)} s</b></div>` : ""}
      ${p.rejection || (p.outcome === "blocked" && p.explanation) ? `<div class="kpc-tip-note">${esc(p.rejection || p.explanation)}</div>` : ""}
      <em>Click to inspect the full trace</em>`;
  }

  function statLine(st, unit) {
    if (!st) return `<span class="muted">No recorded samples in view</span>`;
    return `<span><small>last</small><b>${esc(KPChart.fmtVal(st.last[1], unit))}</b></span>
      <span><small>avg</small><b>${esc(KPChart.fmtVal(st.avg, unit))}</b></span>
      <span class="kp-st-peak" title="at ${esc(ft(st.max[0], true))}"><small>peak</small><b>${esc(KPChart.fmtVal(st.max[1], unit))}</b><i>${esc(ft(st.max[0]))}</i></span>
      <span class="kp-st-low" title="at ${esc(ft(st.min[0], true))}"><small>low</small><b>${esc(KPChart.fmtVal(st.min[1], unit))}</b><i>${esc(ft(st.min[0]))}</i></span>`;
  }
  const inView = (pts, g) => g.x ? pts.filter(p => p[0] >= g.x[0] && p[0] <= g.x[1]) : pts;

  async function loadHistory(range) { return getJSON(`/api/telemetry/history?range=${encodeURIComponent(range)}`); }

  function rangeButtons(root, onPick) {
    root.querySelectorAll("[data-range]").forEach(btn => btn.addEventListener("click", () => {
      root.querySelectorAll("[data-range]").forEach(b => b.setAttribute("aria-pressed", String(b === btn)));
      onPick(btn.dataset.range);
    }));
  }

  /** Verified scaling actions as event lines (completed actions only, never proposals). */
  function scalingEvents(list) {
    const c = C();
    return list.filter(p => p.outcome === "verified" || p.outcome === "executed").map(p => ({
      t: p.ts, id: p.id, color: c.ok, dash: p.outcome === "executed" ? "3 3" : null,
      tip: decisionTip(p),
    }));
  }

  // ---------------------------------------------------------------- TELEMETRY: synchronised metric panels
  function initTelemetryHistory() {
    const root = $("telemetry-history");
    if (!root) return;
    const G = KPChart.group("telemetry");
    let range = "1h", timer = null, data = null, events = [];
    const status = $("history-load-status");
    const charts = {};
    KPChart.toolbar($("telemetry-toolbar"), G);
    KPChart.navigator($("telemetry-nav"), G, {
      points: () => ((data && data.series.cpu_utilization_percent) || { points: [] }).points,
      step: () => data && data.step_seconds, color: C().s1, ticks: () => events.map(e => e.t),
    });
    G.onChange(() => updateStats());

    function updateStats() {
      if (!data) return;
      for (const key of Object.keys(charts)) {
        const card = root.querySelector(`[data-metric="${key}"]`);
        const s = data.series[key] || { points: [] };
        card.querySelector(".kp-ts-stats").innerHTML = statLine(KPChart.stats(inView(s.points, G)), METRICS[key].unit);
      }
    }

    async function render() {
      const th = await policyThresholds();
      root.querySelectorAll("[data-metric]").forEach(card => {
        const key = card.dataset.metric, meta = METRICS[key];
        const s = (data.series || {})[key] || { points: [], status: "ERROR", error: "No series returned" };
        const cfg = {
          group: "telemetry", domain: [data.start, data.end], height: 150, label: meta.label, minSpan: data.step_seconds * 6,
          y: { unit: meta.unit, floor: meta.floor, label: meta.unit },
          series: [{ name: meta.label, type: "line", color: cssVar(meta.color), points: s.points, step: data.step_seconds,
            unit: meta.unit, area: true, extrema: true, gapBands: true }],
          thresholds: th[key] || [], events, onSelect: inspect,
          emptyText: s.status === "ERROR" ? `Query failed: ${s.error}` : "Prometheus returned no samples for this window",
        };
        if (!charts[key]) charts[key] = new KPChart.TimeChart(card.querySelector(".kp-chart"), cfg); else charts[key].update(cfg);
        const q = card.querySelector(".kp-query code"); if (q) q.textContent = s.query || "";
        const badge = card.querySelector(".kp-series-status");
        const gaps = s.points.length ? KPChart.segments(s.points, data.step_seconds * 1.5).length - 1 : 0;
        badge.textContent = s.status === "OK" ? (gaps ? `${gaps} GAP${gaps > 1 ? "S" : ""}` : "RECORDED") : s.status;
        badge.className = `kp-series-status ${s.status === "OK" ? (gaps ? "warn" : "ok") : "bad"}`;
        badge.title = s.status === "OK" ? `${s.points.length} samples at ${data.step_seconds}s step${gaps ? "; hatched bands have no recorded sample" : ""}` : (s.error || "");
      });
      updateStats();
    }

    async function load(resetZoom) {
      if (status) status.textContent = "Loading recorded samples from Prometheus…";
      root.classList.add("is-loading");
      try {
        const [h, recs] = await Promise.all([loadHistory(range), decisions().catch(() => [])]);
        data = h;
        events = scalingEvents(recs.filter(p => p.ts >= h.start && p.ts <= h.end));
        if (resetZoom) G.x = null;
        await render();
        const ev = events.length ? ` · ${events.length} verified scaling action${events.length > 1 ? "s" : ""} in window` : " · no verified scaling actions in this window";
        if (status) status.innerHTML = `Prometheus · step ${data.step_seconds}s · loaded ${esc(new Date().toLocaleTimeString())}${esc(ev)}`;
      } catch (e) {
        if (status) status.innerHTML = `<span class="kp-error">History unavailable: ${esc(e.message)}</span>`;
        const now = Date.now() / 1000;
        root.querySelectorAll("[data-metric]").forEach(card => {
          const cfg = { group: "telemetry", domain: [now - 3600, now], height: 150, series: [], emptyText: `History unavailable: ${e.message}` };
          const key = card.dataset.metric;
          if (!charts[key]) charts[key] = new KPChart.TimeChart(card.querySelector(".kp-chart"), cfg); else charts[key].update(cfg);
          card.querySelector(".kp-ts-stats").innerHTML = `<span class="kp-error">${esc(e.message)}</span>`;
        });
      } finally { root.classList.remove("is-loading"); }
    }
    function schedule() {
      if (timer) clearInterval(timer);
      if (range === "15m" || range === "1h") timer = setInterval(() => { if (!document.hidden) load(false); }, 30000);
    }
    rangeButtons(root, r => { range = r; load(true); schedule(); });
    const reload = $("btn-history-reload");
    if (reload) reload.addEventListener("click", () => load(false));
    document.querySelectorAll("[data-jump-metric]").forEach(tile => tile.addEventListener("click", () => {
      const card = root.querySelector(`[data-metric="${tile.dataset.jumpMetric}"]`);
      if (card) { card.scrollIntoView({ behavior: "smooth", block: "center" }); card.classList.add("kp-flash"); setTimeout(() => card.classList.remove("kp-flash"), 1200); }
    }));
    load(true); schedule();
  }

  // ---------------------------------------------------------------- WORKLOADS: observed pods vs guardrail bounds
  function initPodHistory() {
    const root = $("pod-history");
    if (!root) return;
    const G = KPChart.group("pods");
    let range = "1h", chart = null, data = null, events = [];
    KPChart.toolbar(root.querySelector(".kp-toolbar-host"), G);
    KPChart.navigator(root.querySelector(".kp-nav-host"), G, {
      points: () => ((data && data.series.running_pods) || { points: [] }).points, step: () => data && data.step_seconds,
      stepped: true, ticks: () => events.map(e => e.t),
    });
    const statsEl = root.querySelector(".kp-ts-stats");
    G.onChange(() => { if (data) statsEl.innerHTML = statLine(KPChart.stats(inView(data.series.running_pods.points || [], G)), "pods"); });
    async function load(resetZoom) {
      const host = root.querySelector(".kp-chart");
      try {
        const [h, recs, st] = await Promise.all([loadHistory(range), decisions().catch(() => []), getJSON("/api/status").catch(() => null)]);
        data = h;
        const s = h.series.running_pods || { points: [], status: "ERROR" };
        events = scalingEvents(recs.filter(p => p.ts >= h.start && p.ts <= h.end));
        const g = (st && st.guardrails) || {}, c = C();
        const bounds = [];
        if (isFinite(num(g.min_replicas))) bounds.push({ value: num(g.min_replicas), label: `guardrail min ${g.min_replicas}`, color: c.faint });
        if (isFinite(num(g.max_replicas))) bounds.push({ value: num(g.max_replicas), label: `guardrail max ${g.max_replicas}`, color: c.faint });
        if (resetZoom) G.x = null;
        const cfg = {
          group: "pods", domain: [h.start, h.end], height: 200, label: "Observed pods over time", minSpan: h.step_seconds * 6,
          y: { unit: "pods", integer: true, floor: Math.max(2, num(g.max_replicas) || 0), label: "pods" },
          series: [{ name: "Pods reporting to cAdvisor", type: "step", color: c.ink, points: s.points, step: h.step_seconds, unit: "pods", area: true, gapBands: true }],
          thresholds: bounds, events, onSelect: inspect,
          emptyText: s.status === "ERROR" ? `Query failed: ${s.error}` : "Prometheus returned no samples for this window",
        };
        if (!chart) chart = new KPChart.TimeChart(host, cfg); else chart.update(cfg);
        statsEl.innerHTML = statLine(KPChart.stats(inView(s.points, G)), "pods");
        const note = root.querySelector(".kp-pod-note");
        if (note) note.textContent = `${s.points.length} samples · step ${h.step_seconds}s · ${events.length} verified scaling action${events.length === 1 ? "" : "s"} from the audit log in this window`;
      } catch (e) {
        statsEl.innerHTML = `<span class="kp-error">History unavailable: ${esc(e.message)}</span>`;
      }
    }
    rangeButtons(root, r => { range = r; load(true); });
    load(true);
    setInterval(() => { if (!document.hidden && range === "1h") load(false); }, 60000);
  }

  // ---------------------------------------------------------------- EXECUTION HISTORY: replica transitions
  function initReplicaHistory() {
    const host = $("history-decision-chart");
    if (!host) return;
    const G = KPChart.group("replicas");
    const active = new Set(["scaled", "blocked", "hold"]);
    let recs = [], sig = "", main = null, lat = null;
    KPChart.toolbar($("replica-toolbar"), G);
    let stepPts = [];
    KPChart.navigator($("replica-nav"), G, { points: () => stepPts, stepped: true, ticks: () => recs.filter(p => p.outcome !== "hold").map(p => p.ts) });
    const kindOf = p => (p.outcome === "verified" || p.outcome === "executed" || p.outcome === "dryrun" || p.outcome === "failed") ? "scaled" : p.outcome === "blocked" ? "blocked" : "hold";

    function render() {
      const c = C();
      if (!recs.length) {
        const now = Date.now() / 1000;
        main = main || new KPChart.TimeChart(host, { group: "replicas", domain: [now - 3600, now], height: 230, series: [], emptyText: "No decisions have been recorded by the controller yet" });
        return;
      }
      const t0 = recs[0].ts, t1 = recs[recs.length - 1].ts, pad = Math.max(30, (t1 - t0) * 0.02);
      // Replica count as recorded: observed at each evaluation, then the Kubernetes-confirmed count once verified Ready.
      stepPts = [];
      for (const p of recs) {
        if (isFinite(p.from)) stepPts.push([p.ts, p.from]);
        if ((p.outcome === "verified") && isFinite(p.confirmed)) stepPts.push([p.ts + (isFinite(p.durationMs) ? p.durationMs / 1000 : 0), p.confirmed]);
      }
      stepPts.sort((a, b) => a[0] - b[0]);
      const marks = [], top = [];
      for (const p of recs) {
        const k = kindOf(p);
        if (!active.has(k)) continue;
        if (p.outcome === "verified" || p.outcome === "executed") {
          // placed where Kubernetes confirmed the new Ready count (evaluation time + execution duration)
          const tv = p.ts + (isFinite(p.durationMs) ? p.durationMs / 1000 : 0);
          top.push({ t: tv, y: p.confirmed, shape: p.action === "SCALE_IN" ? "down" : "up", color: p.outcome === "verified" ? c.ok : outcomeMeta("executed").color, id: p.id, tip: decisionTip(p), size: 5.5 });
          if (isFinite(p.to) && p.to !== p.confirmed) top.push({ t: tv, y: p.to, shape: "ring", color: c.target, id: p.id, tip: decisionTip(p) });
        } else if (p.outcome === "dryrun") marks.push({ t: p.ts, y: p.to, shape: "ring", color: c.target, id: p.id, tip: decisionTip(p), size: 5.5 });
        else if (p.outcome === "failed") marks.push({ t: p.ts, y: p.to, shape: "x", color: c.bad, id: p.id, tip: decisionTip(p), size: 5.5 });
        else if (p.outcome === "blocked") marks.push({ t: p.ts, y: p.from, shape: "x", color: c.warn, id: p.id, tip: decisionTip(p), size: 3.2 });
        else marks.push({ t: p.ts, y: p.from, shape: "dot", color: outcomeMeta("hold").color, id: p.id, tip: decisionTip(p), size: 3.5 });
      }
      marks.push(...top);   // executed actions draw on top of the denser blocked/hold markers
      const cfgMain = {
        group: "replicas", domain: [t0 - pad, t1 + pad], height: 230, label: "Replica transitions", minSpan: 60, eventZoom: 90,
        y: { unit: "replicas", integer: true, floor: 4, label: "replicas" },
        series: [{ name: "Replicas (observed → verified Ready)", type: "step", color: c.ink, points: stepPts, unit: "replicas", width: 1.8 }],
        marks, onSelect: inspect,
      };
      if (!main) main = new KPChart.TimeChart(host, cfgMain); else main.update(cfgMain);

      // time from patch to Kubernetes-verified Ready, per executed action
      const latMarks = recs.filter(p => p.patchApplied && isFinite(p.durationMs) && active.has(kindOf(p))).map(p => ({
        t: p.ts, y: p.durationMs / 1000, shape: "stem", color: p.outcome === "verified" ? c.ok : p.outcome === "failed" ? c.bad : outcomeMeta("executed").color,
        id: p.id, tip: decisionTip(p),
      }));
      const latHost = $("replica-latency-chart");
      const cfgLat = {
        group: "replicas", domain: [t0 - pad, t1 + pad], height: 120, label: "Time to verified Ready", minSpan: 60,
        y: { unit: "s", floor: 5, label: "s" }, series: [], marks: latMarks, onSelect: inspect, showX: true,
        emptyText: "No executed scaling actions in the recorded decisions",
      };
      if (latHost) { if (!lat) lat = new KPChart.TimeChart(latHost, cfgLat); else lat.update(cfgLat); }

      // summary
      const cnt = k => recs.filter(p => p.outcome === k).length;
      const durs = recs.filter(p => p.outcome === "verified" && isFinite(p.durationMs)).map(p => p.durationMs / 1000).sort((a, b) => a - b);
      const med = durs.length ? durs[Math.floor(durs.length / 2)] : NaN;
      const reps = stepPts.map(p => p[1]);
      const sum = $("replica-summary");
      if (sum) sum.innerHTML = `
        <div><span>Verified scale-outs</span><b>${recs.filter(p => p.outcome === "verified" && p.action === "SCALE_OUT").length}</b></div>
        <div><span>Verified scale-ins</span><b>${recs.filter(p => p.outcome === "verified" && p.action === "SCALE_IN").length}</b></div>
        <div><span>Blocked proposals</span><b>${cnt("blocked")}</b></div>
        <div><span>Failed / dry run</span><b>${cnt("failed")} / ${cnt("dryrun")}</b></div>
        <div><span>Replica range</span><b>${reps.length ? `${Math.min(...reps)} – ${Math.max(...reps)}` : "—"}</b></div>
        <div><span>Time to Ready (median · max)</span><b>${durs.length ? `${med.toFixed(1)} s · ${durs[durs.length - 1].toFixed(1)} s` : "—"}</b></div>`;
      const counts = { scaled: recs.filter(p => kindOf(p) === "scaled").length, blocked: cnt("blocked"), hold: cnt("hold") };
      document.querySelectorAll("[data-dh='history-decision-chart'] [data-kind-filter]").forEach(chip => {
        chip.querySelector(".kp-count").textContent = counts[chip.dataset.kindFilter] ?? 0;
        chip.setAttribute("aria-pressed", String(active.has(chip.dataset.kindFilter)));
      });
      const note = $("history-decision-note");
      if (note) note.textContent = `${recs.length} recorded decisions · ${ft(t0, true)} → ${ft(t1, false)} · controller audit log (most recent ${recs.length})`;
    }
    async function load() {
      try {
        const r = await decisions(true);
        const s = r.length + ":" + (r.length ? r[r.length - 1].id : "");
        if (s === sig) return;
        sig = s; recs = r; render();
      } catch (e) {
        const note = $("history-decision-note");
        if (note) note.innerHTML = `<span class="kp-error">Decision history unavailable: ${esc(e.message)}</span>`;
      }
    }
    document.querySelectorAll("[data-dh='history-decision-chart'] [data-kind-filter]").forEach(chip => chip.addEventListener("click", () => {
      const k = chip.dataset.kindFilter;
      if (active.has(k) && active.size > 1) active.delete(k); else active.add(k);
      render();
    }));
    load();
    setInterval(() => { if (!document.hidden) load(); }, 10000);
  }

  // ---------------------------------------------------------------- DECISION ENGINE: policy evaluation matrix
  const ACTIONS = ["SCALE_OUT", "SCALE_IN", "HOLD"];
  const badgeClass = a => a === "SCALE_OUT" ? "badge-scale-out" : a === "SCALE_IN" ? "badge-scale-in" : "badge-hold";
  function decisionRow(p) {
    const o = outcomeMeta(p.outcome);
    const reps = p.outcome === "verified" || p.outcome === "executed" ? `${fmtN(p.from, 0)} → ${fmtN(p.confirmed, 0)}`
      : p.action !== "HOLD" ? `${fmtN(p.from, 0)} → ${fmtN(p.to, 0)} req.` : `${fmtN(p.from, 0)}`;
    return `<tr class="kp-row-click" data-id="${esc(p.id)}" tabindex="0" title="Inspect full trace">
      <td class="mono">${esc(ft(p.ts, false))}</td>
      <td><span class="action-badge ${badgeClass(p.action)}">${esc(p.action)}</span>${p.action === "HOLD" && p.proposed && p.proposed !== "HOLD" ? `<small class="muted"> (${esc(p.proposed)} proposed)</small>` : ""}</td>
      <td class="mono">${esc(reps)}</td>
      <td>${esc(p.policy || "—")}</td>
      <td class="mono kp-metrics-cell">${fmtN(p.cpu, 1)}% · ${fmtN(p.mem, 1)}% · ${fmtN(p.rps, 1)}</td>
      <td>${esc(p.guardrail)}</td>
      <td><span class="kp-outcome"><i style="background:${o.color}"></i>${esc(p.status || "—")}</span></td>
    </tr>`;
  }
  function wireRows(tbody) {
    tbody.querySelectorAll(".kp-row-click").forEach(tr => {
      tr.addEventListener("click", () => inspect(tr.dataset.id));
      tr.addEventListener("keydown", e => { if (e.key === "Enter") inspect(tr.dataset.id); });
    });
  }

  function initDecisionMatrix() {
    const host = $("decision-history-chart");
    if (!host) return;
    const G = KPChart.group("decisions");
    const active = new Set(ACTIONS);
    let recs = [], sig = "", matrix = null, vol = null, shown = [];
    KPChart.toolbar($("decision-toolbar"), G);
    KPChart.navigator($("decision-nav"), G, { left: 212, ticks: () => shown.filter(p => p.outcome !== "hold").map(p => p.ts) });

    async function render() {
      const c = C();
      shown = recs.filter(p => active.has(p.action) || (p.action === "HOLD" && p.proposed && active.has(p.proposed)));
      const pols = (await policies()).slice().sort((a, b) => (b.priority || 0) - (a.priority || 0));
      const rows = pols.map(p => ({ id: p.id, label: p.name || p.id, sub: `P${p.priority} · ${p.metric.replace(/_percent|_per_second/g, "").replace(/_/g, " ")} ${p.operator} ${p.threshold}${p.enabled === false ? " · disabled" : ""}` }));
      for (const r of recs) for (const e of r.evals) if (!rows.some(x => x.id === e.policy_id)) rows.push({ id: e.policy_id, label: e.policy_name || e.policy_id, sub: "no longer configured" });
      const outcomeRow = rows.length;
      const cats = rows.map(r => ({ label: r.label, sub: r.sub })).concat([{ label: "Outcome", strong: true, divider: true }]);
      const rowIdx = Object.fromEntries(rows.map((r, i) => [r.id, i]));
      const marks = [];
      for (const p of shown) {
        for (const e of p.evals) {
          const i = rowIdx[e.policy_id];
          if (i === undefined) continue;
          if (e.policy_id === p.policyId) marks.push({ t: p.ts, row: i, shape: "square", color: c.ink });
          else if (e.matched) marks.push({ t: p.ts, row: i, shape: "ring", color: c.muted });
          else if (e.evaluable === false) marks.push({ t: p.ts, row: i, shape: "tick", color: c.faint });
        }
        const o = outcomeMeta(p.outcome);
        const shape = p.outcome === "verified" || p.outcome === "executed" ? (p.action === "SCALE_IN" ? "down" : "up")
          : p.outcome === "blocked" || p.outcome === "failed" ? "x" : p.outcome === "dryrun" ? "ring" : "dot";
        marks.push({ t: p.ts, row: outcomeRow, shape, color: o.color });
      }
      const t0 = recs.length ? recs[0].ts : Date.now() / 1000 - 3600, t1 = recs.length ? recs[recs.length - 1].ts : Date.now() / 1000;
      const pad = Math.max(30, (t1 - t0) * 0.02);
      const pickRec = (t, px) => {
        if (!shown.length || !matrix || !matrix.sx) return null;
        const i = KPChart.nearest(shown, t, "ts");
        const p = shown[i];
        return p && Math.abs(matrix.sx(p.ts) - (px ? px.x : matrix.sx(t))) <= 8 ? p : null;
      };
      const cfg = {
        group: "decisions", domain: [t0 - pad, t1 + pad], height: 30 + cats.length * 30, label: "Policy evaluation matrix", minSpan: 60, eventZoom: 90,
        y: { categories: cats }, series: [], marks, emptyText: "No decisions recorded yet",
        tooltip: (t) => {
          const p = pickRec(t, matrix && matrix._lastHoverPx);
          if (!p) return null;
          const o = outcomeMeta(p.outcome);
          const lines = p.evals.slice().sort((a, b) => (b.priority || 0) - (a.priority || 0)).map(e =>
            `<div class="kpc-tip-pol ${e.policy_id === p.policyId ? "is-sel" : e.matched ? "is-match" : ""}"><span>${e.policy_id === p.policyId ? "■" : e.matched ? "□" : "·"} ${esc(e.policy_id)}</span><b>${esc(KPChart.fmtVal(num(e.observed_value)))} ${esc(e.operator || "")} ${esc(e.threshold ?? "")}</b></div>`).join("");
          return `<div class="kpc-tip-time">${esc(ft(p.ts, true))}</div>
            <div class="kpc-tip-row"><i style="background:${o.color}"></i><b>${esc(o.label)}</b><span>${esc(p.policy ? "· " + p.policy : "")}</span></div>
            ${lines}<div class="kpc-tip-note">${esc(p.explanation || "")}</div><em>Click to inspect the full trace</em>`;
        },
        pick: (t, px) => { const p = pickRec(t, px); return p ? p.id : null; },
        onSelect: inspect,
      };
      if (!matrix) matrix = new KPChart.TimeChart(host, cfg); else matrix.update(cfg);

      const volHost = $("decision-volume-chart");
      const cfgVol = {
        group: "decisions", domain: [t0 - pad, t1 + pad], height: 120, label: "Decision outcomes per interval", minSpan: 60,
        margin: { l: 212 }, y: { integer: true, floor: 2, label: "cycles" },
        series: [{ name: "Outcomes", type: "bars", bars: { items: shown.map(p => ({ t: p.ts, key: p.outcome })), keys: OUTCOMES() } }],
        emptyText: "No decisions recorded yet",
      };
      if (volHost) { if (!vol) vol = new KPChart.TimeChart(volHost, cfgVol); else vol.update(cfgVol); }

      const lg = $("decision-outcome-legend");
      if (lg) lg.innerHTML = OUTCOMES().map(o => { const n = shown.filter(p => p.outcome === o.key).length; return n ? `<span><i style="background:${o.color}"></i>${esc(o.label)} <b>${n}</b></span>` : ""; }).join("");
      const counts = Object.fromEntries(ACTIONS.map(a => [a, recs.filter(p => p.action === a).length]));
      document.querySelectorAll(`[data-dh="decision-history-chart"] [data-action-filter]`).forEach(chip => {
        chip.querySelector(".kp-count").textContent = counts[chip.dataset.actionFilter] ?? 0;
        chip.setAttribute("aria-pressed", String(active.has(chip.dataset.actionFilter)));
      });
      const note = $("decision-history-note");
      if (note) note.textContent = recs.length
        ? `${recs.length} recorded cycles · ${ft(t0, true)} → ${ft(t1, false)} · controller audit log (most recent ${recs.length}). Columns are evaluation cycles.`
        : "No decisions have been recorded by this controller yet. Run an evaluation cycle to create one.";
      const tbody = $("decision-history-body");
      if (tbody) {
        const rowsHtml = shown.slice().reverse().slice(0, 30);
        tbody.innerHTML = rowsHtml.length ? rowsHtml.map(decisionRow).join("") : `<tr><td colspan="7" class="empty-state">No recorded decisions match the selected actions.</td></tr>`;
        wireRows(tbody);
      }
    }
    async function load() {
      try {
        const r = await decisions(true);
        const s = r.length + ":" + (r.length ? r[r.length - 1].id : "");
        if (s === sig) return;
        sig = s; recs = r; render();
      } catch (e) {
        const note = $("decision-history-note");
        if (note) note.innerHTML = `<span class="kp-error">Decision history unavailable: ${esc(e.message)}</span>`;
      }
    }
    document.querySelectorAll(`[data-dh="decision-history-chart"] [data-action-filter]`).forEach(chip => chip.addEventListener("click", () => {
      const a = chip.dataset.actionFilter;
      if (active.has(a) && active.size > 1) active.delete(a); else active.add(a);
      render();
    }));
    load();
    setInterval(() => { if (!document.hidden) load(); }, 10000);
  }

  // ---------------------------------------------------------------- OVERVIEW: compact summaries
  function initOverviewSparks() {
    const hosts = document.querySelectorAll("[data-spark]");
    if (!hosts.length) return;
    async function load() {
      try {
        const data = await loadHistory("1h");
        hosts.forEach(h => {
          const key = h.dataset.spark, meta = METRICS[key];
          const s = (data.series || {})[key], pts = (s && s.points) || [];
          KPChart.spark(h.querySelector(".kp-spark"), pts, { start: data.start, end: data.end, step: data.step_seconds,
            color: cssVar(meta.color), minTop: meta.floor, unit: meta.unit, name: meta.label });
          const st = KPChart.stats(pts), note = h.querySelector(".kp-spark-note");
          if (note) note.textContent = st ? `1h peak ${KPChart.fmtVal(st.max[1], meta.unit)} · low ${KPChart.fmtVal(st.min[1], meta.unit)}` : "No recorded samples in the last hour";
        });
      } catch (e) {
        hosts.forEach(h => { const n = h.querySelector(".kp-spark-note"); if (n) n.textContent = `History unavailable: ${e.message}`; });
      }
    }
    load();
    setInterval(() => { if (!document.hidden) load(); }, 60000);
  }

  function initOverviewActivity() {
    const host = $("overview-decision-chart");
    if (!host) return;
    let strip = null, sig = "";
    async function load() {
      try {
        const recs = await decisions(true);
        const s = recs.length + ":" + (recs.length ? recs[recs.length - 1].id : "");
        if (s === sig) return; sig = s;
        const kpi = $("overview-activity-kpis"), note = $("overview-decision-note");
        if (!recs.length) {
          if (kpi) kpi.innerHTML = "";
          if (note) note.textContent = "No decisions recorded yet.";
          host.innerHTML = `<p class="muted kp-pad">No decisions recorded yet.</p>`;
          return;
        }
        const lastScale = recs.slice().reverse().find(p => p.outcome === "verified");
        const n = k => recs.filter(p => p.outcome === k).length;
        if (kpi) kpi.innerHTML = `
          <div><span>Verified scaling</span><b>${n("verified")}</b></div>
          <div><span>Blocked proposals</span><b>${n("blocked")}</b></div>
          <div><span>Holds</span><b>${n("hold")}</b></div>
          <div><span>Failed</span><b class="${n("failed") ? "kp-out-bad" : ""}">${n("failed")}</b></div>
          <div class="kp-kpi-wide"><span>Last verified scaling</span><b>${lastScale ? `${esc(lastScale.action)} ${fmtN(lastScale.from, 0)}→${fmtN(lastScale.confirmed, 0)}` : "none recorded"}</b>
            <small>${lastScale ? esc(ft(lastScale.ts, true)) : ""}</small></div>`;
        const t0 = recs[0].ts, t1 = recs[recs.length - 1].ts, pad = Math.max(30, (t1 - t0) * 0.02);
        const cfg = {
          group: "overview-strip", domain: [t0 - pad, t1 + pad], height: 58, label: "Recent decision outcomes", minSpan: 60,
          margin: { l: 70 }, y: { categories: [{ label: "Outcome" }] }, series: [],
          marks: recs.map(p => {
            const o = outcomeMeta(p.outcome);
            const shape = p.outcome === "verified" || p.outcome === "executed" ? (p.action === "SCALE_IN" ? "down" : "up") : p.outcome === "blocked" || p.outcome === "failed" ? "x" : p.outcome === "dryrun" ? "ring" : "dot";
            return { t: p.ts, row: 0, shape, color: o.color, id: p.id, tip: decisionTip(p) };
          }),
          onSelect: inspect,
        };
        if (!strip) strip = new KPChart.TimeChart(host, cfg); else strip.update(cfg);
        if (note) note.textContent = `Last ${recs.length} recorded decisions · ${ft(t0, true)} → ${ft(t1, false)}`;
      } catch (e) {
        const note = $("overview-decision-note");
        if (note) note.innerHTML = `<span class="kp-error">Decision history unavailable: ${esc(e.message)}</span>`;
      }
    }
    load();
    setInterval(() => { if (!document.hidden) load(); }, 15000);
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
    initTelemetryHistory();
    initOverviewSparks();
    initOverviewActivity();
    initPodHistory();
    initReplicaHistory();
    initDecisionMatrix();
  });
})();
