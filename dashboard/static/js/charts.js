/**
 * KubePilot charts: small dependency-free SVG charts for recorded telemetry and decision history.
 *
 * Honesty rules built in:
 *  - Only points that were passed in are drawn. Nothing is interpolated or smoothed.
 *  - A gap larger than 1.5 x the query step breaks the line, so missing samples stay visible.
 *  - Tooltips show the exact sample timestamp and value.
 */
(function () {
  "use strict";
  const NS = "http://www.w3.org/2000/svg";
  const css = name => getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  const COLORS = () => ({
    ink: css("--ink") || "#2c2926", muted: css("--muted") || "#77716a", faint: css("--faint") || "#9a938b",
    line: css("--line") || "#ded9d0", accent: css("--accent") || "#c66d4a", green: css("--green") || "#4f7760",
    amber: css("--amber") || "#a26c32", red: css("--red") || "#a6534b", paper: css("--paper") || "#fffefa",
  });

  function el(tag, attrs, parent) {
    const n = document.createElementNS(NS, tag);
    for (const k in attrs || {}) n.setAttribute(k, attrs[k]);
    if (parent) parent.appendChild(n);
    return n;
  }

  function fmtTime(ts, withDate) {
    const d = new Date(ts * 1000);
    const opts = { hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false };
    if (withDate) Object.assign(opts, { year: "numeric", month: "short", day: "2-digit", timeZoneName: "short" });
    return d.toLocaleString(undefined, opts);
  }

  function fmtVal(v, unit) {
    if (v === null || v === undefined || !isFinite(v)) return "—";
    const abs = Math.abs(v);
    const s = abs >= 100 ? v.toFixed(0) : abs >= 10 ? v.toFixed(1) : v.toFixed(2);
    return unit ? `${s} ${unit}` : s;
  }

  function niceTicks(min, max, count) {
    if (!(isFinite(min) && isFinite(max))) return [];
    if (min === max) { max = min + 1; }
    const span = max - min;
    const raw = span / Math.max(1, count);
    const mag = Math.pow(10, Math.floor(Math.log10(raw)));
    const step = [1, 2, 2.5, 5, 10].map(m => m * mag).find(s => s >= raw) || raw;
    const out = [];
    for (let v = Math.ceil(min / step) * step; v <= max + step * 1e-6; v += step) out.push(+v.toFixed(10));
    return out;
  }

  function timeTicks(start, end, count) {
    const span = end - start;
    const steps = [60, 120, 300, 600, 900, 1800, 3600, 7200, 10800, 21600, 43200, 86400];
    const step = steps.find(s => span / s <= count) || 86400;
    const out = [];
    for (let t = Math.ceil(start / step) * step; t <= end; t += step) out.push(t);
    return out;
  }

  /** Split points into contiguous segments; a gap larger than maxGap seconds starts a new segment. */
  function segments(points, maxGap) {
    const segs = [];
    let cur = [];
    for (let i = 0; i < points.length; i++) {
      if (cur.length && points[i][0] - cur[cur.length - 1][0] > maxGap) { segs.push(cur); cur = []; }
      cur.push(points[i]);
    }
    if (cur.length) segs.push(cur);
    return segs;
  }

  /** Summary statistics from recorded points only. */
  function stats(points) {
    if (!points || !points.length) return null;
    let min = points[0], max = points[0], sum = 0;
    for (const p of points) { if (p[1] < min[1]) min = p; if (p[1] > max[1]) max = p; sum += p[1]; }
    const first = points[0], last = points[points.length - 1];
    return { n: points.length, min, max, avg: sum / points.length, first, last, change: last[1] - first[1] };
  }

  function tooltip(host) {
    let tip = host.querySelector(".kpc-tip");
    if (!tip) { tip = document.createElement("div"); tip.className = "kpc-tip"; tip.hidden = true; host.appendChild(tip); }
    return tip;
  }

  function placeTip(host, tip, x, y) {
    const w = host.clientWidth;
    tip.hidden = false;
    const tw = tip.offsetWidth;
    tip.style.left = `${Math.min(Math.max(4, x + 12), w - tw - 4)}px`;
    tip.style.top = `${Math.max(0, y - tip.offsetHeight - 10)}px`;
  }

  /**
   * Line chart for one recorded series.
   * opts: { points: [[ts, v]], start, end, step, unit, color, yMin, yMax, thresholds: [{value, label, color}], height }
   */
  function line(host, opts) {
    host.classList.add("kpc-host");
    host.querySelectorAll("svg").forEach(n => n.remove());
    const C = COLORS();
    const W = Math.max(280, host.clientWidth || 600), H = opts.height || 190;
    const m = { l: 46, r: 14, t: 12, b: 26 };
    const pw = W - m.l - m.r, ph = H - m.t - m.b;
    const pts = opts.points || [];
    const svg = el("svg", { viewBox: `0 0 ${W} ${H}`, width: W, height: H, role: "img", "aria-label": opts.label || "chart" });
    host.insertBefore(svg, host.firstChild);

    // The scale fits the recorded data (so low values stay readable); thresholds outside it are listed, not drawn.
    const vals = pts.map(p => p[1]);
    let yMin = opts.yMin !== undefined ? opts.yMin : Math.min(0, ...(vals.length ? vals : [0]));
    let yMax = Math.max(...(vals.length ? vals : [1]), opts.yMaxFloor || 0);
    if (yMax === yMin) yMax = yMin + 1;
    yMax = yMax + (yMax - yMin) * 0.15;
    const x = t => m.l + ((t - opts.start) / (opts.end - opts.start)) * pw;
    const y = v => m.t + ph - ((v - yMin) / (yMax - yMin)) * ph;

    // grid + axes
    const g = el("g", {}, svg);
    for (const v of niceTicks(yMin, yMax, 4)) {
      el("line", { x1: m.l, x2: W - m.r, y1: y(v), y2: y(v), stroke: C.line, "stroke-width": 1 }, g);
      const tx = el("text", { x: m.l - 6, y: y(v) + 3, "text-anchor": "end", class: "kpc-axis" }, g);
      tx.textContent = fmtVal(v);
    }
    for (const t of timeTicks(opts.start, opts.end, Math.max(3, Math.floor(pw / 90)))) {
      const tx = el("text", { x: x(t), y: H - 8, "text-anchor": "middle", class: "kpc-axis" }, g);
      tx.textContent = new Date(t * 1000).toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit", hour12: false });
    }

    // thresholds (configured policy values, drawn for context)
    const above = (opts.thresholds || []).filter(t => t.value > yMax).sort((a, b) => a.value - b.value);
    if (above.length) {
      const at = el("text", { x: m.l + 4, y: m.t + 9, class: "kpc-th", fill: C.amber }, svg);
      at.textContent = `↑ above range: ${above.map(t => t.label).join(" · ")}`;
    }
    let lastLabelY = -Infinity;
    for (const th of (opts.thresholds || []).slice().sort((a, b) => b.value - a.value)) {
      if (th.value < yMin || th.value > yMax) continue;
      const ty = y(th.value);
      el("line", { x1: m.l, x2: W - m.r, y1: ty, y2: ty, stroke: th.color || C.amber,
        "stroke-dasharray": "4 4", "stroke-width": 1 }, svg);
      const ly = Math.max(ty - 4, lastLabelY + 11);  // keep stacked labels legible
      const lt = el("text", { x: W - m.r - 2, y: ly, "text-anchor": "end", class: "kpc-th", fill: th.color || C.amber }, svg);
      lt.textContent = th.label;
      lastLabelY = ly;
    }

    if (!pts.length) {
      const nt = el("text", { x: m.l + pw / 2, y: m.t + ph / 2, "text-anchor": "middle", class: "kpc-empty" }, svg);
      nt.textContent = opts.emptyText || "No recorded samples in this window";
      return { stats: null };
    }

    // data: one path per contiguous segment, with a light area fill
    const color = opts.color || C.accent;
    const maxGap = (opts.step || 15) * 1.5;
    const segs = segments(pts, maxGap);
    for (const seg of segs) {
      if (seg.length === 1) { el("circle", { cx: x(seg[0][0]), cy: y(seg[0][1]), r: 2, fill: color }, svg); continue; }
      const d = seg.map((p, i) => `${i ? "L" : "M"}${x(p[0]).toFixed(1)},${y(p[1]).toFixed(1)}`).join("");
      el("path", { d: `${d}L${x(seg[seg.length - 1][0]).toFixed(1)},${y(yMin)}L${x(seg[0][0]).toFixed(1)},${y(yMin)}Z`,
        fill: color, "fill-opacity": 0.08, stroke: "none" }, svg);
      el("path", { d, fill: "none", stroke: color, "stroke-width": 1.6, "stroke-linejoin": "round" }, svg);
    }
    // missing-data bands: between segments, and at the start/end of the window when samples are absent there
    const band = (a, b) => el("rect", { x: x(a), y: m.t, width: Math.max(1, x(b) - x(a)), height: ph, class: "kpc-gap" }, svg);
    for (let i = 1; i < segs.length; i++) band(segs[i - 1][segs[i - 1].length - 1][0], segs[i][0][0]);
    if (pts[0][0] - opts.start > maxGap) band(opts.start, pts[0][0]);
    if (opts.end - pts[pts.length - 1][0] > maxGap) band(pts[pts.length - 1][0], opts.end);

    // peak / low markers
    const st = stats(pts);
    if (st && st.max[1] !== st.min[1]) {
      el("circle", { cx: x(st.max[0]), cy: y(st.max[1]), r: 3.5, fill: C.paper, stroke: C.red, "stroke-width": 1.5 }, svg);
      el("circle", { cx: x(st.min[0]), cy: y(st.min[1]), r: 3.5, fill: C.paper, stroke: C.green, "stroke-width": 1.5 }, svg);
    }

    // hover: nearest recorded sample
    const cross = el("line", { y1: m.t, y2: m.t + ph, stroke: C.faint, "stroke-width": 1, visibility: "hidden" }, svg);
    const dot = el("circle", { r: 3.5, fill: color, visibility: "hidden" }, svg);
    const tip = tooltip(host);
    const hit = el("rect", { x: m.l, y: m.t, width: pw, height: ph, fill: "transparent" }, svg);
    const move = ev => {
      const r = svg.getBoundingClientRect();
      const px = (ev.clientX - r.left) * (W / r.width);
      const t = opts.start + ((px - m.l) / pw) * (opts.end - opts.start);
      let lo = 0, hi = pts.length - 1;
      while (hi - lo > 1) { const mid = (lo + hi) >> 1; if (pts[mid][0] < t) lo = mid; else hi = mid; }
      const p = Math.abs(pts[lo][0] - t) < Math.abs(pts[hi][0] - t) ? pts[lo] : pts[hi];
      const cx = x(p[0]), cy = y(p[1]);
      cross.setAttribute("x1", cx); cross.setAttribute("x2", cx); cross.setAttribute("visibility", "visible");
      dot.setAttribute("cx", cx); dot.setAttribute("cy", cy); dot.setAttribute("visibility", "visible");
      tip.innerHTML = `<strong>${fmtVal(p[1], opts.unit)}</strong><span>${fmtTime(p[0], true)}</span>`;
      placeTip(host, tip, cx * (r.width / W), cy * (r.height / H));
    };
    const leave = () => { cross.setAttribute("visibility", "hidden"); dot.setAttribute("visibility", "hidden"); tip.hidden = true; };
    hit.addEventListener("mousemove", move);
    hit.addEventListener("mouseleave", leave);
    return { stats: st, gaps: segs.length - 1 };
  }

  /**
   * Decision history chart: replica count after each recorded decision, with one marker per decision.
   * opts: { decisions: [{id, ts, action, from, to, policy, status, explanation}], start, end, onSelect, height, actions: Set }
   */
  function decisions(host, opts) {
    host.classList.add("kpc-host");
    host.querySelectorAll("svg").forEach(n => n.remove());
    const C = COLORS();
    const W = Math.max(300, host.clientWidth || 700), H = opts.height || 220;
    const m = { l: 40, r: 14, t: 14, b: 26 };
    const pw = W - m.l - m.r, ph = H - m.t - m.b;
    const all = (opts.decisions || []).filter(d => isFinite(d.ts));
    const shown = all.filter(d => !opts.actions || opts.actions.has(d.action));
    const svg = el("svg", { viewBox: `0 0 ${W} ${H}`, width: W, height: H, role: "img", "aria-label": "Decision history" });
    host.insertBefore(svg, host.firstChild);
    if (!all.length) {
      const nt = el("text", { x: W / 2, y: H / 2, "text-anchor": "middle", class: "kpc-empty" }, svg);
      nt.textContent = "No recorded decisions yet";
      return;
    }
    const start = opts.start, end = opts.end;
    const reps = all.flatMap(d => [d.from, d.to]).filter(v => isFinite(v));
    const yMin = 0, yMax = Math.max(4, ...reps) + 1;
    const x = t => m.l + ((t - start) / Math.max(1, end - start)) * pw;
    const y = v => m.t + ph - ((v - yMin) / (yMax - yMin)) * ph;

    for (const v of niceTicks(yMin, yMax, 4)) {
      el("line", { x1: m.l, x2: W - m.r, y1: y(v), y2: y(v), stroke: C.line }, svg);
      const t = el("text", { x: m.l - 6, y: y(v) + 3, "text-anchor": "end", class: "kpc-axis" }, svg);
      t.textContent = v;
    }
    for (const t of timeTicks(start, end, Math.max(3, Math.floor(pw / 90)))) {
      const tx = el("text", { x: x(t), y: H - 8, "text-anchor": "middle", class: "kpc-axis" }, svg);
      tx.textContent = new Date(t * 1000).toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit", hour12: false });
    }
    const yl = el("text", { x: 4, y: m.t + 4, class: "kpc-axis" }, svg);
    yl.textContent = "replicas";

    // replica step line through every recorded decision (resulting replicas)
    const ordered = all.slice().sort((a, b) => a.ts - b.ts);
    let d = "";
    ordered.forEach(p => {
      const v = isFinite(p.result) ? p.result : p.to;  // replicas actually reached after the decision
      if (!isFinite(v)) return;
      d += !d ? `M${x(p.ts).toFixed(1)},${y(v).toFixed(1)}` : `H${x(p.ts).toFixed(1)}V${y(v).toFixed(1)}`;
    });
    if (d) el("path", { d, fill: "none", stroke: C.faint, "stroke-width": 1.2 }, svg);

    const colorFor = a => a === "SCALE_OUT" ? C.green : a === "SCALE_IN" ? C.accent : C.faint;
    const tip = tooltip(host);
    for (const p of shown) {
      const cx = x(p.ts), cy = y(isFinite(p.to) ? p.to : (p.from || 0));
      let mk;
      if (p.action === "SCALE_OUT") mk = el("path", { d: `M${cx},${cy - 6}L${cx + 5.5},${cy + 4}L${cx - 5.5},${cy + 4}Z` }, svg);
      else if (p.action === "SCALE_IN") mk = el("path", { d: `M${cx},${cy + 6}L${cx + 5.5},${cy - 4}L${cx - 5.5},${cy - 4}Z` }, svg);
      else mk = el("circle", { cx, cy, r: 2.6 }, svg);
      mk.setAttribute("fill", colorFor(p.action));
      if (p.status === "FAILED" || p.status === "BLOCKED") { mk.setAttribute("stroke", C.red); mk.setAttribute("stroke-width", 1.5); }
      mk.setAttribute("class", "kpc-marker");
      mk.setAttribute("tabindex", "0");
      const show = () => {
        tip.innerHTML = `<strong>${p.action}${p.action !== "HOLD" ? ` · ${p.from}→${p.to}` : ` · ${p.from ?? "?"} replicas`}</strong>` +
          `<span>${fmtTime(p.ts, true)}</span>` +
          (p.policy ? `<span>Policy: ${escape(p.policy)}</span>` : "") +
          `<span>Outcome: ${escape(p.status || "—")}</span><em>Click to inspect the full trace</em>`;
        const r = svg.getBoundingClientRect();
        placeTip(host, tip, cx * (r.width / W), cy * (r.height / H));
      };
      mk.addEventListener("mouseenter", show);
      mk.addEventListener("focus", show);
      mk.addEventListener("mouseleave", () => { tip.hidden = true; });
      mk.addEventListener("blur", () => { tip.hidden = true; });
      const pick = () => opts.onSelect && opts.onSelect(p.id);
      mk.addEventListener("click", pick);
      mk.addEventListener("keydown", e => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); pick(); } });
    }
  }

  function escape(s) {
    return String(s).replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  }

  /** Sparkline without axes (Overview). */
  function spark(host, points, opts) {
    host.querySelectorAll("svg").forEach(n => n.remove());
    const W = Math.max(120, host.clientWidth || 160), H = (opts && opts.height) || 34;
    const svg = el("svg", { viewBox: `0 0 ${W} ${H}`, width: W, height: H, "aria-hidden": "true" });
    host.appendChild(svg);
    if (!points || points.length < 2) return;
    const C = COLORS();
    const t0 = opts.start, t1 = opts.end;
    const vals = points.map(p => p[1]);
    // zeroBase: draw from 0 so small fluctuations are not visually exaggerated.
    const lo = opts.zeroBase ? Math.min(0, ...vals) : Math.min(...vals);
    const hi = Math.max(...vals, opts.minTop || 0) || 1;
    const x = t => ((t - t0) / Math.max(1, t1 - t0)) * W;
    const y = v => H - 3 - ((v - lo) / Math.max(1e-9, hi - lo)) * (H - 6);
    for (const seg of segments(points, (opts.step || 15) * 1.5)) {
      if (seg.length < 2) continue;
      el("path", { d: seg.map((p, i) => `${i ? "L" : "M"}${x(p[0]).toFixed(1)},${y(p[1]).toFixed(1)}`).join(""),
        fill: "none", stroke: (opts && opts.color) || C.accent, "stroke-width": 1.4 }, svg);
    }
  }

  window.KPChart = { line, decisions, spark, stats, fmtTime, fmtVal };
})();
