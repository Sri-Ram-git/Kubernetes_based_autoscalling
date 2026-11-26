/**
 * KPChart — KubePilot's interactive time-series chart engine (dependency-free SVG).
 *
 * One design system for every chart in the dashboard:
 *   TimeChart  : line / step / stacked-bucket bars / categorical lanes, with markers, events and thresholds
 *   Group      : charts sharing one time viewport and crosshair (synchronised zoom/pan)
 *   toolbar()  : zoom −/+, reset, range-select mode and the visible-window readout
 *   navigator(): overview strip with a draggable/resizable brush for selecting the time range
 *   spark()    : compact sparkline with hover readout (Overview)
 *
 * Interaction: hover crosshair + tooltip (exact sample value and timestamp) · drag to pan (x; y too once y is
 * zoomed, or drag the y-axis) · wheel zoom (after clicking the chart, or with Ctrl) · Shift+wheel zooms y ·
 * Shift+drag or "Select" mode selects a time range · double-click zooms in (onto an event if one is under the
 * pointer) · double-click the y-axis resets y · keys: ←/→ pan, +/− zoom, 0 or Esc reset.
 *
 * Honesty rules:
 *   - Only the points passed in are drawn; nothing is interpolated, smoothed or extended past the last sample.
 *   - A gap larger than 1.5 × the series step breaks the line and is shaded as "no recorded samples".
 *   - Peaks/lows are computed from the samples visible in the current window.
 */
(function () {
  "use strict";
  const NS = "http://www.w3.org/2000/svg";
  const cssv = n => getComputedStyle(document.documentElement).getPropertyValue(n).trim();
  const TOK = () => ({
    ink: cssv("--ink") || "#2c2926", muted: cssv("--muted") || "#77716a", faint: cssv("--faint") || "#9a938b",
    grid: cssv("--kpc-grid") || "#ece8e1", axis: cssv("--kpc-axis") || "#d8d2c8", paper: cssv("--paper") || "#fffefa",
    green: cssv("--green") || "#4f7760", amber: cssv("--amber") || "#a26c32", red: cssv("--red") || "#a6534b",
  });

  // ------------------------------------------------------------------ helpers
  function el(tag, attrs, parent) {
    const n = document.createElementNS(NS, tag);
    if (attrs) for (const k in attrs) if (attrs[k] !== undefined && attrs[k] !== null) n.setAttribute(k, attrs[k]);
    if (parent) parent.appendChild(n);
    return n;
  }
  const txt = (parent, attrs, s) => { const t = el("text", attrs, parent); t.textContent = s; return t; };
  const clamp = (v, a, b) => Math.min(b, Math.max(a, v));
  const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

  function fmtTime(ts, withDate) {
    const d = new Date(ts * 1000);
    const o = { hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false };
    if (withDate) Object.assign(o, { year: "numeric", month: "short", day: "2-digit", timeZoneName: "short" });
    return d.toLocaleString(undefined, o);
  }
  function fmtVal(v, unit) {
    if (v === null || v === undefined || !isFinite(v)) return "—";
    const a = Math.abs(v);
    const s = Number.isInteger(v) ? String(v) : a >= 100 ? v.toFixed(0) : a >= 10 ? v.toFixed(1) : a >= 1 ? v.toFixed(2) : v === 0 ? "0" : v.toFixed(3);
    return unit ? `${s}${unit === "%" ? "" : " "}${unit}` : s;
  }
  function fmtSpan(sec) {
    sec = Math.round(sec);
    if (sec < 60) return `${sec}s`;
    const d = Math.floor(sec / 86400), h = Math.floor(sec % 86400 / 3600), m = Math.floor(sec % 3600 / 60), s = sec % 60;
    return [d && `${d}d`, h && `${h}h`, m && `${m}m`, !d && !h && s && `${s}s`].filter(Boolean).join(" ");
  }
  function niceTicks(min, max, count, integer) {
    if (!(isFinite(min) && isFinite(max))) return [];
    if (min === max) max = min + 1;
    const raw = (max - min) / Math.max(1, count);
    const mag = Math.pow(10, Math.floor(Math.log10(raw)));
    let step = (integer ? [1, 2, 5, 10] : [1, 2, 2.5, 5, 10]).map(m => m * mag).find(s => s >= raw) || raw;
    if (integer) step = Math.max(1, Math.round(step));
    const out = [];
    for (let v = Math.ceil(min / step) * step; v <= max + step * 1e-6; v += step) out.push(+v.toFixed(10));
    return out;
  }
  const TIME_STEPS = [1, 2, 5, 10, 15, 30, 60, 120, 300, 600, 900, 1800, 3600, 7200, 10800, 21600, 43200, 86400];
  function timeTicks(a, b, count) {
    const step = TIME_STEPS.find(s => (b - a) / s <= count) || 86400;
    const tz = new Date().getTimezoneOffset() * 60;   // align ticks to local wall-clock boundaries
    const out = [];
    for (let t = Math.ceil((a - tz) / step) * step + tz; t <= b; t += step) out.push(t);
    return { ticks: out, step };
  }
  function tickLabel(t, step, span) {
    const d = new Date(t * 1000);
    const o = { hour: "2-digit", minute: "2-digit", hour12: false };
    if (step < 60) o.second = "2-digit";
    if (span > 86400 * 0.9 && d.getHours() === 0 && d.getMinutes() === 0) return d.toLocaleDateString(undefined, { month: "short", day: "2-digit" });
    return d.toLocaleTimeString(undefined, o);
  }
  function segments(points, maxGap) {
    const segs = []; let cur = [];
    for (const p of points) {
      if (cur.length && p[0] - cur[cur.length - 1][0] > maxGap) { segs.push(cur); cur = []; }
      cur.push(p);
    }
    if (cur.length) segs.push(cur);
    return segs;
  }
  function stats(points) {
    if (!points || !points.length) return null;
    let min = points[0], max = points[0], sum = 0;
    for (const p of points) { if (p[1] < min[1]) min = p; if (p[1] > max[1]) max = p; sum += p[1]; }
    const first = points[0], last = points[points.length - 1];
    return { n: points.length, min, max, avg: sum / points.length, first, last, change: last[1] - first[1] };
  }
  /** index of the point nearest to t (points sorted by time) */
  function nearest(points, t, key) {
    if (!points.length) return -1;
    const g = key ? (p => p[key]) : (p => p[0]);
    let lo = 0, hi = points.length - 1;
    while (hi - lo > 1) { const mid = (lo + hi) >> 1; if (g(points[mid]) < t) lo = mid; else hi = mid; }
    return Math.abs(g(points[lo]) - t) <= Math.abs(g(points[hi]) - t) ? lo : hi;
  }
  const BUCKETS = [5, 10, 15, 30, 60, 120, 300, 600, 900, 1800, 3600, 7200, 10800, 21600, 43200, 86400];

  // ------------------------------------------------------------------ shared tooltip element
  function tipFor(host) {
    let tip = host.querySelector(":scope > .kpc-tip");
    if (!tip) { tip = document.createElement("div"); tip.className = "kpc-tip"; tip.setAttribute("role", "status"); tip.hidden = true; host.appendChild(tip); }
    return tip;
  }
  function placeTip(host, tip, x, y) {
    tip.hidden = false;
    const w = host.clientWidth, tw = tip.offsetWidth, th = tip.offsetHeight;
    let left = x + 14; if (left + tw > w - 4) left = x - tw - 14;
    tip.style.left = `${clamp(left, 4, Math.max(4, w - tw - 4))}px`;
    tip.style.top = `${Math.max(2, y - th / 2)}px`;
  }

  // ------------------------------------------------------------------ viewport groups (sync)
  class Group {
    constructor(name) { this.name = name; this.charts = new Set(); this.listeners = new Set(); this.x = null; this.domain = null; this.mode = "pan"; }
    add(c) { this.charts.add(c); if (this.domain) c._applyDomainFromGroup(); }
    setDomain(d) {
      const keep = this.x && this.domain && (this.x[0] > this.domain[0] + 1 || this.x[1] < this.domain[1] - 1);
      this.domain = d.slice();
      if (!keep) this.x = d.slice();
      else this.x = [clamp(this.x[0], d[0], d[1]), clamp(this.x[1], d[0], d[1])];
      if (this.x[1] - this.x[0] < 1) this.x = d.slice();
      this._emit();
    }
    setX(a, b, src) {
      if (!this.domain) return;
      const [d0, d1] = this.domain, full = d1 - d0;
      const minSpan = Math.min(full, this.minSpan());
      let span = clamp(b - a, minSpan, full);
      const mid = (a + b) / 2;
      a = mid - span / 2; b = mid + span / 2;
      if (a < d0) { b += d0 - a; a = d0; }
      if (b > d1) { a -= b - d1; b = d1; }
      this.x = [Math.max(d0, a), Math.min(d1, b)];
      this._emit(src);
    }
    minSpan() { let s = 30; this.charts.forEach(c => { s = Math.max(s, (c.cfg.minSpan || 0)); }); return s; }
    zoomBy(f, center) {
      if (!this.x) return;
      const c = center ?? (this.x[0] + this.x[1]) / 2, [a, b] = this.x;
      this.setX(c - (c - a) * f, c + (b - c) * f);
    }
    panBy(frac) { if (!this.x) return; const s = this.x[1] - this.x[0]; this.setX(this.x[0] + s * frac, this.x[1] + s * frac); }
    reset() { if (this.domain) { this.x = this.domain.slice(); this.charts.forEach(c => c.resetY(true)); this._emit(); } }
    isZoomed() { return !!(this.x && this.domain && (this.x[0] > this.domain[0] + 0.5 || this.x[1] < this.domain[1] - 0.5)); }
    setMode(m) { this.mode = m; this.charts.forEach(c => c._syncMode()); this.listeners.forEach(fn => fn(this)); }
    crosshair(t, src) { this.charts.forEach(c => { if (c !== src) c._drawCross(t, false); }); }
    onChange(fn) { this.listeners.add(fn); return () => this.listeners.delete(fn); }
    _emit(src) {
      this.charts.forEach(c => c._scheduleRender());
      this.listeners.forEach(fn => fn(this, src));
    }
  }
  const groups = new Map();
  const group = name => { if (!groups.has(name)) groups.set(name, new Group(name)); return groups.get(name); };
  let autoId = 0;

  // ------------------------------------------------------------------ TimeChart
  /**
   * cfg:
   *  domain: [t0, t1]            full extent (seconds)
   *  height, label (aria), group (name; charts in a group share zoom/pan/crosshair)
   *  y: { unit, min, max, floor, integer, label, categories: [{label, sub}] (lane mode) }
   *  series: [{ name, type: 'line'|'step'|'bars', color, points: [[t, v]], step, dash, width, area, extrema,
   *             gapBands, unit, endAt,   bars: { items: [{t, key}], keys: [{key, label, color}] } }]
   *  marks:  [{ t, y | row, shape: 'up'|'down'|'x'|'dot'|'square'|'ring'|'tick', color, size, id, tip(html), stroke }]
   *  events: [{ t, label, color, tip(html), id }]   vertical event lines spanning the plot
   *  thresholds: [{ value, label, color }]
   *  tooltip: (t, chart) => html | null              custom hover readout (lanes)
   *  onSelect: id => void                            mark / event click
   *  emptyText, showX (default true), margin
   */
  class TimeChart {
    constructor(host, cfg) {
      this.host = host;
      this.cfg = Object.assign({ height: 180, series: [], marks: [], events: [], thresholds: [], showX: true }, cfg);
      this.group = group(this.cfg.group || `kpc-${++autoId}`);
      this.yManual = null;
      this.active = false;
      host.classList.add("kpc-host");
      host.innerHTML = "";
      this.wrap = document.createElement("div");
      this.wrap.className = "kpc-wrap";
      this.wrap.tabIndex = 0;
      this.wrap.setAttribute("role", "img");
      host.appendChild(this.wrap);
      this.tip = tipFor(host);
      this.hint = document.createElement("div");
      this.hint.className = "kpc-hint"; this.hint.hidden = true;
      host.appendChild(this.hint);
      this.group.add(this);
      if (this.cfg.domain) this.group.setDomain(this.cfg.domain);
      this._bind();
      this._ro = new ResizeObserver(() => this._scheduleRender());
      this._ro.observe(host);
      this.render();
    }

    update(cfg) {
      Object.assign(this.cfg, cfg);
      if (cfg.domain) this.group.setDomain(cfg.domain); else this._scheduleRender();
    }
    _applyDomainFromGroup() { this._scheduleRender(); }
    resetY(silent) { this.yManual = null; if (!silent) this._scheduleRender(); }
    _syncMode() { this.wrap.dataset.mode = this.group.mode; }
    _scheduleRender() {
      if (this._raf) return;
      this._raf = requestAnimationFrame(() => { this._raf = 0; this.render(); });
    }

    // ---- scales
    _layout() {
      const c = this.cfg, lanes = c.y && c.y.categories;
      const W = Math.max(260, Math.floor(this.host.clientWidth || 600));
      const H = c.height;
      const m = Object.assign({ l: lanes ? 212 : 48, r: 12, t: lanes ? 6 : 16, b: c.showX ? 24 : 6 }, c.margin || {});
      return { W, H, m, pw: W - m.l - m.r, ph: H - m.t - m.b, lanes };
    }
    _visible(points) {
      const [a, b] = this.group.x;
      return points.filter(p => p[0] >= a && p[0] <= b);
    }
    _yAuto() {
      const c = this.cfg, y = c.y || {};
      let lo = y.min !== undefined ? y.min : Infinity, hi = -Infinity;
      for (const s of c.series) {
        if (s.type === "bars") continue;
        for (const p of this._visible(s.points || [])) { if (p[1] < lo) lo = p[1]; if (p[1] > hi) hi = p[1]; }
      }
      for (const mk of c.marks) if (isFinite(mk.y) && mk.t >= this.group.x[0] && mk.t <= this.group.x[1]) { lo = Math.min(lo, mk.y); hi = Math.max(hi, mk.y); }
      if (this._bars) hi = Math.max(hi, this._bars.max);
      if (!isFinite(lo)) lo = 0;
      if (!isFinite(hi)) hi = 1;
      lo = Math.min(lo, 0);   // magnitudes are read from zero
      hi = Math.max(hi, y.floor || 0);
      if (y.max !== undefined) hi = y.max;
      if (hi === lo) hi = lo + 1;
      if (y.max === undefined) hi += (hi - lo) * 0.12;
      return [lo, hi];
    }

    render() {
      const c = this.cfg, L = this._layout(), { W, H, m, pw, ph, lanes } = L;
      const T = TOK();
      if (!this.group.x) { const now = Date.now() / 1000; this.group.domain = [now - 3600, now]; this.group.x = this.group.domain.slice(); }
      const [x0, x1] = this.group.x;
      const sx = t => m.l + ((t - x0) / Math.max(1e-9, x1 - x0)) * pw;
      this.sx = sx; this.L = L;
      this.tFromPx = px => x0 + ((px - m.l) / pw) * (x1 - x0);

      // bucket bars for the visible window (re-bucketed on every zoom)
      this._bars = null;
      const barSeries = c.series.find(s => s.type === "bars");
      if (barSeries) this._bars = this._bucket(barSeries, pw);

      let yr = lanes ? [0, lanes.length] : (this.yManual || this._yAuto());
      const sy = lanes ? (row => m.t + (row + 0.5) * (ph / lanes.length)) : (v => m.t + ph - ((v - yr[0]) / (yr[1] - yr[0])) * ph);
      this.sy = sy; this.yr = yr;

      const svg = el("svg", { viewBox: `0 0 ${W} ${H}`, width: W, height: H, class: "kpc-svg" });
      const clipId = `kpc-clip-${this._cid || (this._cid = ++autoId)}`;
      const defs = el("defs", null, svg);
      el("rect", { x: m.l, y: m.t - 1, width: pw, height: ph + 2 }, el("clipPath", { id: clipId }, defs));
      const pat = el("pattern", { id: `${clipId}-gap`, width: 6, height: 6, patternUnits: "userSpaceOnUse", patternTransform: "rotate(45)" }, defs);
      el("rect", { width: 6, height: 6, fill: T.paper }, pat);
      el("line", { x1: 0, y1: 0, x2: 0, y2: 6, stroke: T.axis, "stroke-width": 2 }, pat);

      // grid & axes
      const g = el("g", { class: "kpc-grid" }, svg);
      if (lanes) {
        lanes.forEach((ln, i) => {
          const top = m.t + i * (ph / lanes.length), hgt = ph / lanes.length;
          if (i % 2 === 0) el("rect", { x: m.l, y: top, width: pw, height: hgt, fill: T.grid, opacity: 0.45 }, g);
          if (ln.divider) el("line", { x1: 0, x2: W - m.r, y1: top, y2: top, stroke: T.axis }, g);
          const maxCh = Math.floor((m.l - 16) / 6.2);
          const lt = txt(g, { x: m.l - 10, y: top + hgt / 2 + (ln.sub ? -1 : 3.5), "text-anchor": "end", class: `kpc-lane${ln.strong ? " kpc-lane-strong" : ""}` },
            ln.label.length > maxCh ? ln.label.slice(0, maxCh - 1) + "…" : ln.label);
          el("title", null, lt).textContent = ln.label;
          if (ln.sub) txt(g, { x: m.l - 10, y: top + hgt / 2 + 10, "text-anchor": "end", class: "kpc-lane-sub" }, ln.sub);
        });
      } else {
        const yt = niceTicks(yr[0], yr[1], Math.max(2, Math.floor(ph / 34)), c.y && c.y.integer);
        for (const v of yt) {
          if (v < yr[0] || v > yr[1]) continue;
          el("line", { x1: m.l, x2: W - m.r, y1: sy(v), y2: sy(v), stroke: v === 0 ? T.axis : T.grid }, g);
          txt(g, { x: m.l - 7, y: sy(v) + 3.5, "text-anchor": "end", class: "kpc-axis" }, String(+v.toFixed(3)));
        }
        if (c.y && c.y.label) txt(g, { x: m.l - 7, y: m.t - 5, "text-anchor": "end", class: "kpc-axis kpc-axis-unit" }, c.y.label);
      }
      if (c.showX) {
        const { ticks, step } = timeTicks(x0, x1, Math.max(2, Math.floor(pw / 92)));
        for (const t of ticks) {
          el("line", { x1: sx(t), x2: sx(t), y1: m.t + ph, y2: m.t + ph + 4, stroke: T.axis }, g);
          txt(g, { x: sx(t), y: H - 7, "text-anchor": "middle", class: "kpc-axis" }, tickLabel(t, step, x1 - x0));
        }
      }
      el("line", { x1: m.l, x2: W - m.r, y1: m.t + ph + 0.5, y2: m.t + ph + 0.5, stroke: T.axis }, g);

      const plot = el("g", { "clip-path": `url(#${clipId})` }, svg);

      // missing-data bands
      for (const s of c.series) {
        if (!s.gapBands || !(s.points || []).length) continue;
        const maxGap = (s.step || 15) * 1.5, segs = segments(s.points, maxGap);
        const band = (a, b) => el("rect", { x: sx(a), y: m.t, width: Math.max(1, sx(b) - sx(a)), height: ph, fill: `url(#${clipId}-gap)`, opacity: 0.7, class: "kpc-gapband" }, plot);
        for (let i = 1; i < segs.length; i++) band(segs[i - 1][segs[i - 1].length - 1][0], segs[i][0][0]);
        const dom = this.group.domain;
        if (s.points[0][0] - dom[0] > maxGap) band(dom[0], s.points[0][0]);
        if (dom[1] - s.points[s.points.length - 1][0] > maxGap) band(s.points[s.points.length - 1][0], dom[1]);
      }

      // thresholds
      if (!lanes) {
        const outside = [];
        let lastY = -1e9;
        for (const th of c.thresholds.slice().sort((a, b) => b.value - a.value)) {
          if (th.value > yr[1] || th.value < yr[0]) { outside.push(th); continue; }
          const ty = sy(th.value);
          el("line", { x1: m.l, x2: W - m.r, y1: ty, y2: ty, stroke: th.color || T.amber, "stroke-dasharray": "3 3", "stroke-width": 1, opacity: 0.9 }, svg);
          const ly = Math.max(ty - 3, lastY + 10);
          txt(svg, { x: W - m.r - 3, y: ly, "text-anchor": "end", class: "kpc-th" }, th.label);
          lastY = ly;
        }
        if (outside.length) {
          const hiTh = outside.filter(t => t.value > yr[1]);
          if (hiTh.length) txt(svg, { x: m.l + 4, y: m.t - 5, class: "kpc-th kpc-th-out" }, `↑ off-scale: ${hiTh.map(t => t.label).join(" · ")}`);
        }
      }

      // events (vertical lines)
      const evG = el("g", { class: "kpc-events" }, plot);
      for (const ev of c.events) {
        if (ev.t < x0 || ev.t > x1) continue;
        const ex = sx(ev.t);
        el("line", { x1: ex, x2: ex, y1: m.t, y2: m.t + ph, stroke: ev.color || T.faint, "stroke-width": 1, "stroke-dasharray": ev.dash || null, opacity: 0.75 }, evG);
        el("rect", { x: ex - 2, y: m.t, width: 4, height: 4, fill: ev.color || T.faint }, evG);
      }

      // bars
      if (this._bars) {
        const { buckets, size, keys } = this._bars;
        const bw = Math.max(1, (size / (x1 - x0)) * pw - 2);   // 2px surface gap between adjacent bars
        for (const b of buckets) {
          let acc = 0;
          const bx = sx(b.t0) + 1;
          keys.forEach(k => {
            const n = b.counts[k.key] || 0;
            if (!n) return;
            const yTop = sy(acc + n), yBot = sy(acc);
            el("rect", { x: bx, y: yTop + (acc ? 0 : 0), width: bw, height: Math.max(0.5, yBot - yTop - (acc ? 1 : 0)), fill: k.color, class: "kpc-bar" }, plot);
            acc += n;
          });
        }
      }

      // lines / steps
      for (const s of c.series) {
        if (s.type === "bars" || !(s.points || []).length) continue;
        const color = s.color || T.ink;
        const maxGap = s.type === "step" && !s.step ? Infinity : (s.step || 15) * 1.5;
        for (const seg of segments(s.points, maxGap)) {
          if (seg.length === 1) { el("circle", { cx: sx(seg[0][0]), cy: sy(seg[0][1]), r: 2, fill: color }, plot); continue; }
          let d = "";
          seg.forEach((p, i) => {
            const X = sx(p[0]).toFixed(1), Y = sy(p[1]).toFixed(1);
            d += !i ? `M${X},${Y}` : s.type === "step" ? `H${X}V${Y}` : `L${X},${Y}`;
          });
          if (s.endAt && seg[seg.length - 1] === s.points[s.points.length - 1]) d += `H${sx(s.endAt).toFixed(1)}`;
          if (s.area) {
            const base = sy(Math.max(yr[0], 0));
            el("path", { d: `${d}V${base}H${sx(seg[0][0]).toFixed(1)}Z`, fill: color, "fill-opacity": 0.07, stroke: "none" }, plot);
          }
          el("path", { d, fill: "none", stroke: color, "stroke-width": s.width || 1.5, "stroke-dasharray": s.dash || null,
            "stroke-linejoin": "round", "stroke-linecap": "round", "vector-effect": "non-scaling-stroke" }, plot);
        }
        if (s.extrema) this._extrema(plot, s, T);
      }

      // marks
      const mkG = el("g", { class: "kpc-marks" }, svg);
      this._markPos = [];
      for (const mk of c.marks) {
        if (mk.t < x0 || mk.t > x1) continue;
        const cx = sx(mk.t), cy = lanes ? sy(mk.row) : sy(mk.y);
        if (cy < m.t - 2 || cy > m.t + ph + 2) continue;
        this._drawMark(mkG, mk, cx, cy, T, lanes ? Math.min(7, ph / lanes.length / 2 - 1) : null);
        this._markPos.push({ mk, cx, cy });
      }

      if (!c.series.some(s => (s.points || []).length || (s.bars && s.bars.items.length)) && !c.marks.length) {
        txt(svg, { x: m.l + pw / 2, y: m.t + ph / 2 + 4, "text-anchor": "middle", class: "kpc-empty" }, c.emptyText || "No recorded data in this window");
      }

      // crosshair layer
      this.crossG = el("g", { class: "kpc-cross", "pointer-events": "none", "clip-path": `url(#${clipId})` }, svg);
      this.brushR = el("rect", { class: "kpc-brush", y: m.t, height: ph, visibility: "hidden" }, svg);

      const old = this.wrap.querySelector("svg");
      if (old) this.wrap.replaceChild(svg, old); else this.wrap.appendChild(svg);
      this.svg = svg;
      this._syncMode();
      this.wrap.setAttribute("aria-label", `${c.label || "Chart"}. Showing ${fmtTime(x0, true)} to ${fmtTime(x1, false)}. ` +
        "Arrow keys pan, plus and minus zoom, 0 resets. Click and drag to pan, Shift-drag to select a range.");
      if (this._lastHoverT !== undefined && this._hovering) this._hover(this._lastHoverPx);
    }

    _bucket(s, pw) {
      const [a, b] = this.group.x, span = b - a;
      const target = span / Math.max(8, pw / 9);
      const size = BUCKETS.find(x => x >= target) || 86400;
      const tz = new Date().getTimezoneOffset() * 60;
      const start = Math.floor((a - tz) / size) * size + tz;
      const map = new Map();
      for (const it of s.bars.items) {
        if (it.t < start || it.t > b) continue;
        const k = Math.floor((it.t - start) / size);
        let bk = map.get(k);
        if (!bk) { bk = { t0: start + k * size, counts: {}, n: 0 }; map.set(k, bk); }
        bk.counts[it.key] = (bk.counts[it.key] || 0) + 1; bk.n++;
      }
      const buckets = [...map.values()].sort((x, y) => x.t0 - y.t0);
      return { buckets, size, keys: s.bars.keys, max: Math.max(1, ...buckets.map(x => x.n)) };
    }

    _extrema(svg, s, T) {
      const st = stats(this._visible(s.points));
      // skip when the visible range is flat relative to the axis (labels would be noise)
      if (!st || st.max[1] - st.min[1] < (this.yr[1] - this.yr[0]) * 0.03) return;
      const { m, W } = this.L;
      const put = (p, kind) => {
        const cx = this.sx(p[0]), cy = this.sy(p[1]);
        el("circle", { cx, cy, r: 3, fill: T.paper, stroke: s.color || T.ink, "stroke-width": 1.5 }, svg);
        const label = `${kind} ${fmtVal(p[1], s.unit)}`;
        const right = cx > W - m.r - 90;
        const ly = kind === "peak" ? Math.max(m.t + 9, cy - 6) : Math.min(this.L.H - this.L.m.b - 3, cy + 13);
        txt(svg, { x: right ? cx - 6 : cx + 6, y: ly, "text-anchor": right ? "end" : "start", class: `kpc-ext kpc-ext-${kind}` }, label);
      };
      put(st.max, "peak");
      put(st.min, "low");
    }

    _drawMark(g, mk, cx, cy, T, laneR) {
      const r = laneR || mk.size || 5, color = mk.color || T.ink;
      let n;
      switch (mk.shape) {
        case "up": n = el("path", { d: `M${cx},${cy - r}L${cx + r * 0.95},${cy + r * 0.7}L${cx - r * 0.95},${cy + r * 0.7}Z`, fill: color }, g); break;
        case "down": n = el("path", { d: `M${cx},${cy + r}L${cx + r * 0.95},${cy - r * 0.7}L${cx - r * 0.95},${cy - r * 0.7}Z`, fill: color }, g); break;
        case "x": n = el("path", { d: `M${cx - r * .7},${cy - r * .7}L${cx + r * .7},${cy + r * .7}M${cx + r * .7},${cy - r * .7}L${cx - r * .7},${cy + r * .7}`, stroke: color, "stroke-width": 2, "stroke-linecap": "round", fill: "none" }, g); break;
        case "square": n = el("rect", { x: cx - r * 0.75, y: cy - r * 0.75, width: r * 1.5, height: r * 1.5, rx: 1.5, fill: color }, g); break;
        case "ring": n = el("rect", { x: cx - r * 0.6, y: cy - r * 0.6, width: r * 1.2, height: r * 1.2, rx: 1.5, fill: T.paper, stroke: color, "stroke-width": 1.3 }, g); break;
        case "stem": {
          const base = this.sy(Math.max(this.yr[0], 0));
          el("line", { x1: cx, x2: cx, y1: base, y2: cy, stroke: color, "stroke-width": 1.5, opacity: 0.55 }, g);
          n = el("circle", { cx, cy, r: 3.5, fill: color }, g); break;
        }
        case "tick": n = el("line", { x1: cx, x2: cx, y1: cy - r * 0.6, y2: cy + r * 0.6, stroke: color, "stroke-width": 1.5 }, g); break;
        default: n = el("circle", { cx, cy, r: r * 0.55, fill: color }, g);
      }
      if (mk.stroke) { n.setAttribute("stroke", mk.stroke); n.setAttribute("stroke-width", 1.5); }
      n.setAttribute("class", "kpc-mark");
    }

    // ---- hover / crosshair
    _drawCross(t, own) {
      if (!this.crossG) return;
      this.crossG.innerHTML = "";
      if (t === null || t === undefined || !this.group.x || t < this.group.x[0] || t > this.group.x[1]) return;
      const { m, ph } = this.L, x = this.sx(t), T = TOK();
      el("line", { x1: x, x2: x, y1: m.t, y2: m.t + ph, stroke: T.muted, "stroke-width": 1, "stroke-dasharray": own ? null : "2 3", opacity: 0.8 }, this.crossG);
      if (this.L.lanes) return;
      for (const s of this.cfg.series) {
        if (s.type === "bars" || !(s.points || []).length) continue;
        const i = nearest(s.points, t);
        const p = s.points[i];
        const ev = s.type === "step" && !s.step;   // event-driven step (value holds until the next record)
        if (!ev && Math.abs(p[0] - t) > (s.step || 15) * 1.5) continue;
        if (ev) {
          // value in effect at t (last change at or before t)
          let j = i; while (j > 0 && s.points[j][0] > t) j--;
          if (s.points[j][0] > t) continue;
          if (j === s.points.length - 1 && !s.endAt && t > s.points[j][0]) continue;
          el("circle", { cx: x, cy: this.sy(s.points[j][1]), r: 3.5, fill: s.color || T.ink, stroke: T.paper, "stroke-width": 1.5 }, this.crossG);
        } else {
          el("circle", { cx: this.sx(p[0]), cy: this.sy(p[1]), r: 3.5, fill: s.color || T.ink, stroke: T.paper, "stroke-width": 1.5 }, this.crossG);
        }
      }
    }

    _valueRows(t) {
      const rows = [];
      let sampleTs = null;
      for (const s of this.cfg.series) {
        if (s.type === "bars" || !(s.points || []).length || s.tip === false) continue;
        const i = nearest(s.points, t), p = s.points[i];
        if (s.type === "step" && !s.step) {
          let j = i; while (j > 0 && s.points[j][0] > t) j--;
          const q = s.points[j];
          const beyond = j === s.points.length - 1 && !s.endAt && t > q[0] + 1;
          if (q[0] > t || beyond) { rows.push([s, null, "no record"]); continue; }
          rows.push([s, q[1], `since ${fmtTime(q[0], false)}`]);
        } else {
          if (Math.abs(p[0] - t) > (s.step || 15) * 1.5) { rows.push([s, null, "no sample"]); continue; }
          sampleTs = sampleTs ?? p[0];
          rows.push([s, p[1], ""]);
        }
      }
      return { rows, sampleTs };
    }

    _hover(px) {
      if (!this.L || !this.group.x) return;
      const { m, pw } = this.L;
      this._lastHoverPx = px;
      const t = this.tFromPx(clamp(px.x, m.l, m.l + pw));
      this._lastHoverT = t;
      // marks under the pointer take precedence
      let hit = null, best = 12;
      for (const p of this._markPos || []) {
        const d = Math.hypot(p.cx - px.x, p.cy - px.y);
        if (d < best && p.mk.tip) { best = d; hit = p; }
      }
      let evHit = null;
      if (!hit) for (const ev of this.cfg.events) {
        if (!ev.tip) continue;
        const d = Math.abs(this.sx(ev.t) - px.x);
        if (d < 5 && (!evHit || d < evHit.d)) evHit = { ev, d };
      }
      const pickable = this.cfg.pick && this.cfg.pick(t, px);
      this.wrap.style.cursor = (hit && hit.mk.id) || (evHit && evHit.ev.id) || pickable ? "pointer" : "";
      this._hoverHit = hit ? hit.mk : evHit ? evHit.ev : null;
      let html;
      if (hit) html = hit.mk.tip;
      else if (evHit) html = evHit.ev.tip;
      else if (this.cfg.tooltip) html = this.cfg.tooltip(t, this);
      else {
        const { rows, sampleTs } = this._valueRows(t);
        let bars = "";
        if (this._bars) {
          const b = this._bars.buckets.find(x => t >= x.t0 && t < x.t0 + this._bars.size);
          bars = this._bars.keys.map(k => `<div class="kpc-tip-row"><i style="background:${k.color}"></i><b>${b ? (b.counts[k.key] || 0) : 0}</b><span>${esc(k.label)}</span></div>`).join("");
          bars = `<div class="kpc-tip-time">${esc(fmtTime(b ? b.t0 : t, true))} · ${fmtSpan(this._bars.size)} bucket</div>${bars}`;
        }
        html = bars + (rows.length ? `<div class="kpc-tip-time">${esc(fmtTime(sampleTs ?? t, true))}</div>` + rows.map(([s, v, note]) =>
          `<div class="kpc-tip-row"><i style="background:${s.color}"></i><b>${v === null ? "—" : esc(fmtVal(v, s.unit))}</b><span>${esc(s.name)}${note ? ` · ${esc(note)}` : ""}</span></div>`).join("") : "");
      }
      this._drawCross(hit ? hit.mk.t : evHit ? evHit.ev.t : t, true);
      this.group.crosshair(hit ? hit.mk.t : t, this);
      if (html) { this.tip.innerHTML = html; placeTip(this.host, this.tip, px.cx, px.cy); } else this.tip.hidden = true;
    }
    _leave() {
      this._hovering = false; this.tip.hidden = true; this._drawCross(null); this.group.crosshair(null, this);
      this.wrap.style.cursor = "";
    }

    // ---- interaction
    _px(ev) {
      const r = this.svg.getBoundingClientRect();
      const k = this.L.W / r.width;
      const hr = this.host.getBoundingClientRect();
      return { x: (ev.clientX - r.left) * k, y: (ev.clientY - r.top) * k, cx: ev.clientX - hr.left, cy: ev.clientY - hr.top };
    }
    _showHint(s) {
      this.hint.textContent = s; this.hint.hidden = false;
      clearTimeout(this._hintT); this._hintT = setTimeout(() => { this.hint.hidden = true; }, 1400);
    }
    _bind() {
      const w = this.wrap;
      let drag = null;
      w.addEventListener("pointerdown", ev => {
        if (ev.button !== 0 || !this.L) return;
        const p = this._px(ev), { m, pw, ph } = this.L;
        const inPlot = p.x >= m.l && p.x <= m.l + pw && p.y >= m.t - 4 && p.y <= m.t + ph + 4;
        const onYAxis = p.x < m.l && !this.L.lanes;
        if (!inPlot && !onYAxis) return;
        w.focus({ preventScroll: true, focusVisible: false });
        this.active = true;
        const select = (ev.shiftKey || this.group.mode === "select") && inPlot;
        drag = { kind: onYAxis ? "ypan" : select ? "select" : "pan", p0: p, x: this.group.x.slice(), y: (this.yManual || this.yr).slice(), moved: false, hit: this._hoverHit };
        w.setPointerCapture(ev.pointerId);
        ev.preventDefault();
      });
      w.addEventListener("pointermove", ev => {
        if (!this.L) return;
        const p = this._px(ev);
        if (!drag) { this._hovering = true; this._hover(p); return; }
        const dx = p.x - drag.p0.x, dy = p.y - drag.p0.y;
        if (Math.abs(dx) + Math.abs(dy) > 3) drag.moved = true;
        if (!drag.moved) return;
        this.tip.hidden = true;
        const { m, pw, ph } = this.L;
        if (drag.kind === "select") {
          const a = clamp(Math.min(p.x, drag.p0.x), m.l, m.l + pw), b = clamp(Math.max(p.x, drag.p0.x), m.l, m.l + pw);
          this.brushR.setAttribute("x", a); this.brushR.setAttribute("width", b - a); this.brushR.setAttribute("visibility", "visible");
          return;
        }
        w.classList.add("is-dragging");
        if (drag.kind === "pan") {
          const span = drag.x[1] - drag.x[0], dt = -dx / pw * span;
          this.group.setX(drag.x[0] + dt, drag.x[1] + dt, this);
        }
        if ((drag.kind === "pan" && this.yManual && !this.L.lanes) || drag.kind === "ypan") {
          const yspan = drag.y[1] - drag.y[0], dv = dy / ph * yspan;
          this.yManual = [drag.y[0] + dv, drag.y[1] + dv];
          this._scheduleRender();
        }
      });
      const end = ev => {
        if (!drag) return;
        const d = drag; drag = null;
        w.classList.remove("is-dragging");
        try { w.releasePointerCapture(ev.pointerId); } catch (_) { /* already released */ }
        if (d.kind === "select" && d.moved) {
          this.brushR.setAttribute("visibility", "hidden");
          const p = this._px(ev), { m, pw } = this.L;
          const a = clamp(Math.min(p.x, d.p0.x), m.l, m.l + pw), b = clamp(Math.max(p.x, d.p0.x), m.l, m.l + pw);
          if (b - a > 4) this.group.setX(this.tFromPx(a), this.tFromPx(b), this);
          return;
        }
        if (d.moved || !this.cfg.onSelect) return;
        const id = (d.hit && d.hit.id) || (this.cfg.pick && this.cfg.pick(this.tFromPx(d.p0.x), d.p0));
        if (id) this.cfg.onSelect(id, d.hit);
      };
      w.addEventListener("pointerup", end);
      w.addEventListener("pointercancel", end);
      w.addEventListener("pointerleave", () => { if (!drag) this._leave(); });
      w.addEventListener("dblclick", ev => {
        if (!this.L) return;
        const p = this._px(ev), { m } = this.L;
        if (p.x < m.l) { this.resetY(); return; }   // double-click the y-axis: reset y
        const t = this.tFromPx(p.x);
        const hit = this._hoverHit;
        if (hit && isFinite(hit.t)) {
          // zoom onto the event: ±max(2 min, 4% of the full domain) around it
          const dom = this.group.domain, half = Math.max(this.cfg.eventZoom || 120, (dom[1] - dom[0]) * 0.04);
          this.group.setX(hit.t - half, hit.t + half, this);
        } else this.group.zoomBy(1 / 3, t);
        ev.preventDefault();
      });
      w.addEventListener("wheel", ev => {
        if (!this.L) return;
        const zoomOk = this.active || ev.ctrlKey || ev.metaKey;
        if (!zoomOk) { this._showHint("Click the chart (or hold Ctrl) to zoom with the scroll wheel"); return; }
        ev.preventDefault();
        const p = this._px(ev), delta = ev.deltaY || ev.deltaX;
        const f = Math.exp(clamp(delta, -300, 300) * 0.0018);
        if (ev.shiftKey && !this.L.lanes) {
          const yr = (this.yManual || this.yr).slice(), v = this.yr[0] + (1 - (p.y - this.L.m.t) / this.L.ph) * (this.yr[1] - this.yr[0]);
          this.yManual = [v - (v - yr[0]) * f, v + (yr[1] - v) * f];
          this._scheduleRender();
        } else this.group.zoomBy(f, this.tFromPx(clamp(p.x, this.L.m.l, this.L.m.l + this.L.pw)));
      }, { passive: false });
      w.addEventListener("focus", () => { this.active = true; });
      w.addEventListener("blur", () => { this.active = false; });
      w.addEventListener("keydown", ev => {
        const k = ev.key;
        if (k === "ArrowLeft") this.group.panBy(-0.15);
        else if (k === "ArrowRight") this.group.panBy(0.15);
        else if (k === "+" || k === "=") this.group.zoomBy(0.6);
        else if (k === "-" || k === "_") this.group.zoomBy(1 / 0.6);
        else if (k === "0" || k === "Escape" || k === "Home") this.group.reset();
        else return;
        ev.preventDefault();
      });
    }
    destroy() { this._ro.disconnect(); this.group.charts.delete(this); }
  }

  // ------------------------------------------------------------------ toolbar
  /** Zoom controls + visible-window readout for a group (or a chart's group). */
  function toolbar(host, target) {
    const g = target instanceof TimeChart ? target.group : typeof target === "string" ? group(target) : target;
    host.classList.add("kpc-toolbar");
    host.innerHTML = `
      <span class="kpc-window" aria-live="polite"></span>
      <div class="kpc-tools" role="group" aria-label="Chart zoom controls">
        <button type="button" data-z="out" title="Zoom out (−)" aria-label="Zoom out">−</button>
        <button type="button" data-z="in" title="Zoom in (+)" aria-label="Zoom in">+</button>
        <button type="button" data-z="select" aria-pressed="false" title="Drag across the chart to select a time range (or hold Shift while dragging)">Select range</button>
        <button type="button" data-z="reset" title="Reset zoom (0 / Esc)" disabled>Reset</button>
      </div>
      <details class="kpc-help"><summary title="Chart controls">?</summary><div>
        <b>Hover</b> exact values · <b>Drag</b> pan · <b>Shift+drag</b> select range · <b>Double-click</b> zoom in / onto an event ·
        <b>Wheel</b> zoom (click chart first, or hold Ctrl) · <b>Shift+wheel</b> zoom y · <b>Drag y-axis</b> pan y ·
        <b>Double-click y-axis</b> reset y · <b>←/→ + − 0</b> keyboard</div></details>`;
    const label = host.querySelector(".kpc-window"), reset = host.querySelector('[data-z="reset"]'), sel = host.querySelector('[data-z="select"]');
    host.querySelector('[data-z="out"]').onclick = () => g.zoomBy(1 / 0.6);
    host.querySelector('[data-z="in"]').onclick = () => g.zoomBy(0.6);
    reset.onclick = () => g.reset();
    sel.onclick = () => g.setMode(g.mode === "select" ? "pan" : "select");
    const sync = () => {
      if (!g.x) return;
      const z = g.isZoomed();
      label.textContent = `${fmtTime(g.x[0], true)} → ${fmtTime(g.x[1], false)} · ${fmtSpan(g.x[1] - g.x[0])}${z ? " (zoomed)" : ""}`;
      reset.disabled = !z && !([...g.charts].some(c => c.yManual));
      sel.setAttribute("aria-pressed", String(g.mode === "select"));
    };
    g.onChange(sync); sync();
    return g;
  }

  // ------------------------------------------------------------------ navigator (time-range brush)
  function navigator(host, target, opts) {
    const g = target instanceof TimeChart ? target.group : typeof target === "string" ? group(target) : target;
    host.classList.add("kpc-nav");
    host.innerHTML = "";
    opts = opts || {};
    let svg, L;
    const draw = () => {
      if (!g.domain) return;
      const T = TOK(), W = Math.max(260, host.clientWidth || 600), H = opts.height || 36;
      const m = { l: opts.left ?? 48, r: 12 }, pw = W - m.l - m.r;
      const [d0, d1] = g.domain, sx = t => m.l + ((t - d0) / Math.max(1e-9, d1 - d0)) * pw;
      L = { W, H, m, pw, sx, tx: px => d0 + ((px - m.l) / pw) * (d1 - d0) };
      const s = el("svg", { viewBox: `0 0 ${W} ${H}`, width: W, height: H, class: "kpc-nav-svg" });
      el("rect", { x: m.l, y: 0.5, width: pw, height: H - 1, fill: T.grid, opacity: 0.5, rx: 3 }, s);
      const pts = (opts.points && opts.points()) || [];
      if (pts.length > 1) {
        let lo = Infinity, hi = -Infinity; pts.forEach(p => { lo = Math.min(lo, p[1]); hi = Math.max(hi, p[1]); });
        lo = Math.min(lo, 0); if (hi === lo) hi = lo + 1;
        const sy = v => H - 4 - ((v - lo) / (hi - lo)) * (H - 8);
        const stp = typeof opts.step === "function" ? opts.step() : opts.step;
        for (const seg of segments(pts, stp ? stp * 1.5 : Infinity)) {
          if (seg.length < 2) continue;
          el("path", { d: seg.map((p, i) => `${i ? (opts.stepped ? "H" + sx(p[0]).toFixed(1) + "V" : "L" + sx(p[0]).toFixed(1) + ",") : "M" + sx(p[0]).toFixed(1) + ","}${sy(p[1]).toFixed(1)}`).join(""),
            fill: "none", stroke: opts.color || T.muted, "stroke-width": 1, opacity: 0.9 }, s);
        }
      }
      for (const t of (opts.ticks && opts.ticks()) || []) el("line", { x1: sx(t), x2: sx(t), y1: H - 7, y2: H - 1, stroke: T.muted, opacity: 0.7 }, s);
      const [a, b] = g.x;
      el("rect", { x: m.l, y: 0, width: Math.max(0, sx(a) - m.l), height: H, class: "kpc-nav-shade" }, s);
      el("rect", { x: sx(b), y: 0, width: Math.max(0, m.l + pw - sx(b)), height: H, class: "kpc-nav-shade" }, s);
      el("rect", { x: sx(a), y: 0.5, width: Math.max(2, sx(b) - sx(a)), height: H - 1, class: "kpc-nav-win", rx: 2 }, s);
      el("rect", { x: sx(a) - 3, y: H / 2 - 7, width: 6, height: 14, rx: 2, class: "kpc-nav-handle" }, s);
      el("rect", { x: sx(b) - 3, y: H / 2 - 7, width: 6, height: 14, rx: 2, class: "kpc-nav-handle" }, s);
      if (svg) host.replaceChild(s, svg); else host.appendChild(s);
      svg = s;
    };
    let drag = null;
    const px = ev => { const r = svg.getBoundingClientRect(); return (ev.clientX - r.left) * (L.W / r.width); };
    host.addEventListener("pointerdown", ev => {
      if (!svg || !g.x) return;
      const x = px(ev), xa = L.sx(g.x[0]), xb = L.sx(g.x[1]);
      const kind = Math.abs(x - xa) < 7 ? "a" : Math.abs(x - xb) < 7 ? "b" : x > xa && x < xb ? "move" : "new";
      drag = { kind, x0: x, win: g.x.slice() };
      host.setPointerCapture(ev.pointerId); ev.preventDefault();
    });
    host.addEventListener("pointermove", ev => {
      if (!svg) return;
      const x = px(ev);
      if (!drag) { const xa = L.sx(g.x[0]), xb = L.sx(g.x[1]); host.style.cursor = Math.abs(x - xa) < 7 || Math.abs(x - xb) < 7 ? "ew-resize" : x > xa && x < xb ? "grab" : "crosshair"; return; }
      const t = L.tx(clamp(x, L.m.l, L.m.l + L.pw)), t0 = L.tx(drag.x0);
      if (drag.kind === "move") { const dt = t - t0; g.setX(drag.win[0] + dt, drag.win[1] + dt); }
      else if (drag.kind === "a") g.setX(Math.min(t, drag.win[1] - 1), drag.win[1]);
      else if (drag.kind === "b") g.setX(drag.win[0], Math.max(t, drag.win[0] + 1));
      else if (Math.abs(x - drag.x0) > 3) g.setX(Math.min(t, t0), Math.max(t, t0));
    });
    const up = ev => { drag = null; try { host.releasePointerCapture(ev.pointerId); } catch (_) { /* noop */ } };
    host.addEventListener("pointerup", up);
    host.addEventListener("pointercancel", up);
    host.addEventListener("dblclick", () => g.reset());
    host.setAttribute("role", "slider");
    host.setAttribute("aria-label", "Time range selector: drag the window to move it, drag its edges to resize, double-click to show everything");
    host.tabIndex = 0;
    host.addEventListener("keydown", ev => {
      if (ev.key === "ArrowLeft") g.panBy(-0.1); else if (ev.key === "ArrowRight") g.panBy(0.1); else if (ev.key === "0" || ev.key === "Escape") g.reset(); else return;
      ev.preventDefault();
    });
    g.onChange(() => requestAnimationFrame(draw));
    new ResizeObserver(() => draw()).observe(host);
    draw();
    return { redraw: draw };
  }

  // ------------------------------------------------------------------ sparkline (Overview)
  function spark(host, points, opts) {
    opts = opts || {};
    host.classList.add("kpc-host");
    host.querySelectorAll("svg").forEach(n => n.remove());
    const T = TOK(), W = Math.max(120, host.clientWidth || 160), H = opts.height || 36;
    const svg = el("svg", { viewBox: `0 0 ${W} ${H}`, width: W, height: H, class: "kpc-spark-svg" });
    host.appendChild(svg);
    if (!points || points.length < 2) {
      txt(svg, { x: W / 2, y: H / 2 + 3, "text-anchor": "middle", class: "kpc-empty kpc-empty-sm" }, opts.emptyText || "no samples");
      return;
    }
    const t0 = opts.start, t1 = opts.end, vals = points.map(p => p[1]);
    const lo = Math.min(0, ...vals), hi = Math.max(...vals, opts.minTop || 0) || 1;
    const sx = t => 1 + ((t - t0) / Math.max(1, t1 - t0)) * (W - 2), sy = v => H - 3 - ((v - lo) / Math.max(1e-9, hi - lo)) * (H - 7);
    const color = opts.color || T.ink;
    for (const seg of segments(points, (opts.step || 15) * 1.5)) {
      if (seg.length < 2) continue;
      const d = seg.map((p, i) => `${i ? "L" : "M"}${sx(p[0]).toFixed(1)},${sy(p[1]).toFixed(1)}`).join("");
      el("path", { d: `${d}V${H}H${sx(seg[0][0]).toFixed(1)}Z`, fill: color, "fill-opacity": 0.08 }, svg);
      el("path", { d, fill: "none", stroke: color, "stroke-width": 1.4, "stroke-linejoin": "round" }, svg);
    }
    const st = stats(points);
    if (st.max[1] > st.min[1]) el("circle", { cx: sx(st.max[0]), cy: sy(st.max[1]), r: 2.4, fill: T.paper, stroke: color, "stroke-width": 1.3 }, svg);
    const cross = el("line", { y1: 0, y2: H, stroke: T.muted, visibility: "hidden" }, svg);
    const dot = el("circle", { r: 3, fill: color, stroke: T.paper, "stroke-width": 1.2, visibility: "hidden" }, svg);
    const tip = tipFor(host);
    svg.addEventListener("pointermove", ev => {
      const r = svg.getBoundingClientRect(), x = (ev.clientX - r.left) * (W / r.width);
      const t = t0 + ((x - 1) / (W - 2)) * (t1 - t0), p = points[nearest(points, t)];
      cross.setAttribute("x1", sx(p[0])); cross.setAttribute("x2", sx(p[0])); cross.setAttribute("visibility", "visible");
      dot.setAttribute("cx", sx(p[0])); dot.setAttribute("cy", sy(p[1])); dot.setAttribute("visibility", "visible");
      tip.innerHTML = `<div class="kpc-tip-time">${esc(fmtTime(p[0], true))}</div><div class="kpc-tip-row"><i style="background:${color}"></i><b>${esc(fmtVal(p[1], opts.unit))}</b><span>${esc(opts.name || "")}</span></div>`;
      const hr = host.getBoundingClientRect();
      placeTip(host, tip, ev.clientX - hr.left, ev.clientY - hr.top);
    });
    svg.addEventListener("pointerleave", () => { cross.setAttribute("visibility", "hidden"); dot.setAttribute("visibility", "hidden"); tip.hidden = true; });
  }

  window.KPChart = { TimeChart, group, toolbar, navigator, spark, stats, fmtTime, fmtVal, fmtSpan, segments, nearest, esc };
})();
