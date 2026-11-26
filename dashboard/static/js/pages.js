/**
 * KubePilot page features built on real backend data:
 *  - Telemetry: recorded history from /api/telemetry/history (Prometheus query_range)
 *  - Decision Engine / History / Overview: recorded decisions from /api/history
 *  - Overview / Workloads: sparklines and pod-count history
 * Every chart is drawn from what the API returned; missing data is shown as missing.
 */
(function () {
  "use strict";
  const $ = id => document.getElementById(id);
  const esc = s => (window.escapeHtml ? window.escapeHtml(String(s ?? "")) : String(s ?? ""));
  const num = v => (v === null || v === undefined || v === "" ? NaN : Number(v));
  const METRICS = {
    cpu_utilization_percent: { label: "CPU utilization", short: "CPU", unit: "%", color: "--accent" },
    memory_utilization_percent: { label: "Memory utilization", short: "Memory", unit: "%", color: "--green" },
    http_requests_per_second: { label: "HTTP request rate (per pod)", short: "Req/s", unit: "req/s", color: "--amber" },
    running_pods: { label: "Pods reporting to cAdvisor", short: "Pods", unit: "pods", color: "--ink" },
  };
  const cssVar = n => getComputedStyle(document.documentElement).getPropertyValue(n).trim();

  async function getJSON(url) {
    const res = await fetch(url);
    let body = null;
    try { body = await res.json(); } catch (_) { /* non-JSON error */ }
    if (!res.ok || !body) {
      const msg = (body && body.error) || `HTTP ${res.status}`;
      throw new Error(msg);
    }
    return body;
  }

  // ---------------------------------------------------------------- policies (thresholds for context)
  let policyCache = null;
  async function policyThresholds() {
    if (!policyCache) {
      try {
        const data = await getJSON("/api/policies");
        policyCache = (data.policies || []).filter(p => p.enabled !== false);
      } catch (_) { policyCache = []; }
    }
    const out = {};
    for (const p of policyCache) {
      (out[p.metric] = out[p.metric] || []).push({
        value: Number(p.threshold), label: `${p.id} ${p.operator} ${p.threshold}`,
        color: p.action === "SCALE_IN" ? cssVar("--green") : cssVar("--amber"),
      });
    }
    return out;
  }

  // ---------------------------------------------------------------- telemetry history
  async function loadHistory(range) {
    return getJSON(`/api/telemetry/history?range=${encodeURIComponent(range)}`);
  }

  function statsHtml(st, unit, gaps) {
    if (!st) return `<span class="muted">No recorded samples in this window.</span>`;
    const t = ts => KPChart.fmtTime(ts, false);
    const ch = st.change;
    const arrow = Math.abs(ch) < 1e-9 ? "→" : ch > 0 ? "↑" : "↓";
    return `
      <div class="kp-stat"><span>Latest</span><strong>${KPChart.fmtVal(st.last[1], unit)}</strong><small>${t(st.last[0])}</small></div>
      <div class="kp-stat"><span>Average</span><strong>${KPChart.fmtVal(st.avg, unit)}</strong><small>${st.n} samples</small></div>
      <div class="kp-stat kp-stat-peak"><span>Peak</span><strong>${KPChart.fmtVal(st.max[1], unit)}</strong><small>at ${t(st.max[0])}</small></div>
      <div class="kp-stat kp-stat-low"><span>Low</span><strong>${KPChart.fmtVal(st.min[1], unit)}</strong><small>at ${t(st.min[0])}</small></div>
      <div class="kp-stat"><span>Change</span><strong>${arrow} ${KPChart.fmtVal(Math.abs(ch), unit)}</strong><small>first → latest${gaps ? ` · ${gaps} gap${gaps > 1 ? "s" : ""}` : ""}</small></div>`;
  }

  function initTelemetryHistory() {
    const root = $("telemetry-history");
    if (!root) return;
    let range = "1h";
    let timer = null;
    let last = null;
    const status = $("history-load-status");

    async function render(data) {
      const th = await policyThresholds();
      for (const key of Object.keys(METRICS)) {
        const card = root.querySelector(`[data-metric="${key}"]`);
        if (!card) continue;
        const s = (data.series || {})[key] || { points: [], status: "ERROR", error: "No series returned" };
        const meta = METRICS[key];
        const res = KPChart.line(card.querySelector(".kp-chart"), {
          points: s.points, start: data.start, end: data.end, step: data.step_seconds, unit: meta.unit,
          color: cssVar(meta.color), thresholds: th[key] || [], label: meta.label,
          yMaxFloor: meta.unit === "%" ? 5 : key === "running_pods" ? 4 : 1,
          emptyText: s.status === "ERROR" ? `Query failed: ${s.error}` : "No recorded samples in this window",
        });
        card.querySelector(".kp-stats").innerHTML = statsHtml(res.stats, meta.unit, res.gaps);
        const q = card.querySelector(".kp-query code");
        if (q) q.textContent = s.query || "";
        const badge = card.querySelector(".kp-series-status");
        if (badge) {
          badge.textContent = s.status === "OK" ? (res.gaps ? "GAPS" : "RECORDED") : s.status;
          badge.className = `kp-series-status ${s.status === "OK" ? (res.gaps ? "warn" : "ok") : "bad"}`;
          badge.title = s.status === "OK" ? (res.gaps ? "Shaded bands are intervals where Prometheus holds no sample." : "Continuous recorded samples") : (s.error || "");
        }
      }
    }

    async function load() {
      if (status) status.textContent = "Loading recorded samples from Prometheus…";
      root.classList.add("is-loading");
      try {
        last = await loadHistory(range);
        await render(last);
        const span = `${KPChart.fmtTime(last.start, true)} → ${KPChart.fmtTime(last.end, false)}`;
        if (status) status.innerHTML = `Recorded window <strong>${esc(span)}</strong> · step ${last.step_seconds}s · loaded ${esc(new Date().toLocaleTimeString())}`;
      } catch (e) {
        if (status) status.innerHTML = `<span class="kp-error">History unavailable: ${esc(e.message)}</span>`;
        root.querySelectorAll(".kp-chart").forEach(c => KPChart.line(c, { points: [], start: Date.now() / 1000 - 3600, end: Date.now() / 1000, emptyText: "History unavailable" }));
        root.querySelectorAll(".kp-stats").forEach(c => { c.innerHTML = `<span class="kp-error">${esc(e.message)}</span>`; });
      } finally {
        root.classList.remove("is-loading");
      }
    }

    function schedule() {
      if (timer) clearInterval(timer);
      // Short windows refresh with the data; long windows only on demand.
      if (range === "15m" || range === "1h") timer = setInterval(() => { if (!document.hidden) load(); }, 30000);
    }

    root.querySelectorAll("[data-range]").forEach(btn => btn.addEventListener("click", () => {
      range = btn.dataset.range;
      root.querySelectorAll("[data-range]").forEach(b => b.setAttribute("aria-pressed", String(b === btn)));
      load(); schedule();
    }));
    const reload = $("btn-history-reload");
    if (reload) reload.addEventListener("click", load);

    // Live tiles drill down to their recorded history.
    document.querySelectorAll("[data-jump-metric]").forEach(tile => {
      tile.addEventListener("click", () => {
        const card = root.querySelector(`[data-metric="${tile.dataset.jumpMetric}"]`);
        if (card) { card.scrollIntoView({ behavior: "smooth", block: "center" }); card.classList.add("kp-flash"); setTimeout(() => card.classList.remove("kp-flash"), 1200); }
      });
    });

    let rt;
    window.addEventListener("resize", () => { clearTimeout(rt); rt = setTimeout(() => last && render(last), 150); });
    load(); schedule();
  }

  // ---------------------------------------------------------------- decision history
  function normDecision(r) {
    const d = r.decision || {}, g = r.guardrail || r.guardrail_evaluation || {}, e = r.execution || r.execution_result || {};
    const action = r.decision_type || r.proposed_action || d.action || "HOLD";
    const from = num(r.previous_replicas ?? d.current_replicas ?? e.initial_replicas);
    const to = num(r.requested_target_replicas ?? r.requested_replicas ?? d.target_replicas ?? from);
    const result = num(r.resulting_replicas ?? e.confirmed_replicas ?? from);
    const sp = r.selected_policy;
    const policy = r.policy_name || (sp && typeof sp === "object" ? sp.name || sp.id : sp) || null;
    const tele = r.telemetry_snapshot || r.metrics || {};
    const val = k => { const m = tele[k]; return m && typeof m === "object" ? num(m.value) : num(m); };
    return {
      id: r.decision_id || r.id || d.id || "", ts: Date.parse(r.timestamp) / 1000, action, from, to, result, policy,
      status: r.status || r.execution_status || "", mode: r.mode || "", source: r.decision_source || "",
      explanation: r.explanation || r.decision_explanation || d.explanation || "",
      guardrail: g.action ? `${g.action}${g.clamped ? " (clamped)" : ""}` : "—",
      rejection: r.guardrail_rejection_reason || g.rejection_reason || "",
      cpu: val("cpu_utilization_percent"), mem: val("memory_utilization_percent"), rps: val("http_requests_per_second"),
      validity: r.telemetry_validity || "",
    };
  }

  const ACTIONS = ["SCALE_OUT", "SCALE_IN", "HOLD"];
  const ACTION_LABEL = { SCALE_OUT: "Scale out", SCALE_IN: "Scale in", HOLD: "Hold" };
  const badgeClass = a => a === "SCALE_OUT" ? "badge-scale-out" : a === "SCALE_IN" ? "badge-scale-in" : "badge-hold";
  const fmtN = (v, d) => (isFinite(v) ? v.toFixed(d) : "—");

  function decisionRow(p) {
    const reps = p.action === "HOLD" ? `${isFinite(p.from) ? p.from : "—"}` : `${fmtN(p.from, 0)} → ${fmtN(p.to, 0)}`;
    const outcomeCls = /FAILED/.test(p.status) ? "kp-out-bad" : /BLOCKED|REJECT/.test(p.status) ? "kp-out-warn" : /VERIFIED|EXECUTED/.test(p.status) ? "kp-out-ok" : "";
    return `<tr class="kp-row-click" data-id="${esc(p.id)}" tabindex="0" title="Inspect full trace">
      <td class="mono">${esc(KPChart.fmtTime(p.ts, false))}</td>
      <td><span class="action-badge ${badgeClass(p.action)}">${esc(p.action)}</span></td>
      <td class="mono">${esc(reps)}</td>
      <td>${esc(p.policy || "—")}</td>
      <td class="mono kp-metrics-cell">${fmtN(p.cpu, 1)}% · ${fmtN(p.mem, 1)}% · ${fmtN(p.rps, 1)}</td>
      <td>${esc(p.guardrail)}</td>
      <td class="${outcomeCls}">${esc(p.status || "—")}</td>
    </tr>`;
  }

  function wireRows(tbody) {
    tbody.querySelectorAll(".kp-row-click").forEach(tr => {
      const open = () => tr.dataset.id && window.inspectDecision && window.inspectDecision(tr.dataset.id);
      tr.addEventListener("click", open);
      tr.addEventListener("keydown", e => { if (e.key === "Enter") open(); });
    });
  }

  function initDecisionHistory(opts) {
    const chartHost = $(opts.chartId);
    if (!chartHost) return;
    const active = new Set(opts.defaultActions || ACTIONS);
    let decisions = [];
    let lastSig = "";

    function render() {
      const shown = decisions.filter(p => active.has(p.action));
      const start = decisions.length ? Math.min(...decisions.map(p => p.ts)) : Date.now() / 1000 - 3600;
      const end = decisions.length ? Math.max(...decisions.map(p => p.ts)) : Date.now() / 1000;
      const pad = Math.max(30, (end - start) * 0.02);
      KPChart.decisions(chartHost, {
        decisions, actions: active, start: start - pad, end: end + pad, height: opts.height || 220,
        onSelect: id => window.inspectDecision && window.inspectDecision(id),
      });
      const counts = Object.fromEntries(ACTIONS.map(a => [a, decisions.filter(p => p.action === a).length]));
      document.querySelectorAll(`[data-dh="${opts.chartId}"] [data-action-filter]`).forEach(chip => {
        const a = chip.dataset.actionFilter;
        chip.querySelector(".kp-count").textContent = counts[a] ?? 0;
        chip.setAttribute("aria-pressed", String(active.has(a)));
      });
      const note = $(opts.noteId);
      if (note) {
        note.textContent = decisions.length
          ? `${decisions.length} recorded decisions, ${KPChart.fmtTime(start, true)} → ${KPChart.fmtTime(end, false)} (controller audit buffer, most recent ${decisions.length}). Hover a marker for details; click to inspect.`
          : "No decisions have been recorded by this controller yet. Run an evaluation cycle to create one.";
      }
      const tbody = $(opts.tableId);
      if (tbody) {
        const rows = shown.slice(0, opts.rows || 25);
        tbody.innerHTML = rows.length ? rows.map(decisionRow).join("")
          : `<tr><td colspan="7" class="empty-state">No recorded decisions match the selected actions.</td></tr>`;
        wireRows(tbody);
      }
    }

    async function load() {
      try {
        const data = await getJSON(`/api/history?limit=${opts.limit || 200}`);
        const recs = (data.records || []).map(normDecision).filter(p => isFinite(p.ts));
        const sig = recs.length + ":" + (recs[0] ? recs[0].id : "");
        if (sig === lastSig) return;  // unchanged: avoid redrawing under the cursor
        lastSig = sig;
        decisions = recs;
        render();
      } catch (e) {
        const note = $(opts.noteId);
        if (note) note.innerHTML = `<span class="kp-error">Decision history unavailable: ${esc(e.message)}</span>`;
      }
    }

    document.querySelectorAll(`[data-dh="${opts.chartId}"] [data-action-filter]`).forEach(chip => {
      chip.addEventListener("click", () => {
        const a = chip.dataset.actionFilter;
        if (active.has(a) && active.size > 1) active.delete(a); else active.add(a);
        render();
      });
    });
    let rt;
    window.addEventListener("resize", () => { clearTimeout(rt); rt = setTimeout(render, 150); });
    load();
    setInterval(() => { if (!document.hidden) load(); }, opts.refreshMs || 10000);
  }

  // ---------------------------------------------------------------- overview sparklines
  function initOverviewSparks() {
    const hosts = document.querySelectorAll("[data-spark]");
    if (!hosts.length) return;
    async function load() {
      try {
        const data = await loadHistory("1h");
        hosts.forEach(h => {
          const key = h.dataset.spark;
          const s = (data.series || {})[key];
          const pts = (s && s.points) || [];
          KPChart.spark(h.querySelector(".kp-spark"), pts, { start: data.start, end: data.end, step: data.step_seconds,
            color: cssVar(METRICS[key].color), zeroBase: true, minTop: METRICS[key].unit === "%" ? 10 : 1 });
          const st = KPChart.stats(pts);
          const note = h.querySelector(".kp-spark-note");
          if (note) note.textContent = st ? `1h peak ${KPChart.fmtVal(st.max[1], METRICS[key].unit)} · low ${KPChart.fmtVal(st.min[1], METRICS[key].unit)}` : "No recorded samples in the last hour";
        });
      } catch (e) {
        hosts.forEach(h => { const n = h.querySelector(".kp-spark-note"); if (n) n.textContent = `History unavailable: ${e.message}`; });
      }
    }
    load();
    setInterval(() => { if (!document.hidden) load(); }, 60000);
  }

  // ---------------------------------------------------------------- workloads: pod count history
  function initPodHistory() {
    const root = $("pod-history");
    if (!root) return;
    let range = "1h";
    async function load() {
      const host = root.querySelector(".kp-chart");
      try {
        const data = await loadHistory(range);
        const s = (data.series || {}).running_pods || { points: [] };
        const res = KPChart.line(host, { points: s.points, start: data.start, end: data.end, step: data.step_seconds, unit: "pods",
          color: cssVar("--ink"), yMaxFloor: 4, height: 170, label: "Pods over time" });
        root.querySelector(".kp-stats").innerHTML = statsHtml(res.stats, "pods", res.gaps);
      } catch (e) {
        root.querySelector(".kp-stats").innerHTML = `<span class="kp-error">History unavailable: ${esc(e.message)}</span>`;
      }
    }
    root.querySelectorAll("[data-range]").forEach(btn => btn.addEventListener("click", () => {
      range = btn.dataset.range;
      root.querySelectorAll("[data-range]").forEach(b => b.setAttribute("aria-pressed", String(b === btn)));
      load();
    }));
    load();
    setInterval(() => { if (!document.hidden && (range === "1h")) load(); }, 60000);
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
    initPodHistory();
    initDecisionHistory({ chartId: "decision-history-chart", noteId: "decision-history-note", tableId: "decision-history-body", rows: 30 });
    initDecisionHistory({ chartId: "history-decision-chart", noteId: "history-decision-note", height: 180 });
    initDecisionHistory({ chartId: "overview-decision-chart", noteId: "overview-decision-note", height: 150, refreshMs: 15000 });
  });
})();
