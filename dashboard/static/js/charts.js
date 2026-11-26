/**
 * KubePilot panels — Grafana-style time-series panels built on uPlot (https://github.com/leeoniya/uPlot,
 * the plotting engine Grafana's own time-series panel uses).
 *
 * Every panel in the dashboard is a KPPanel: title bar, plot, table legend (last / min / max / mean or total),
 * hover tooltip with exact values and timestamps, threshold lines and annotation markers.
 *
 * Interaction (identical on every panel; panels in one sync group share zoom and crosshair):
 *   drag            select a time range (zooms to it)
 *   double-click    reset zoom to the queried window
 *   scroll wheel    zoom around the cursor (after clicking the panel, or any time with Ctrl held)
 *   Shift + drag    pan the time axis            ← / →  pan     + / −  zoom     0 / Esc  reset
 *
 * Honesty: only values returned by the backend are plotted. Missing samples are null, which breaks the line;
 * nothing is interpolated, smoothed or extended past the last sample.
 */
(function () {
  "use strict";
  const cssv = n => getComputedStyle(document.documentElement).getPropertyValue(n).trim();
  const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const clamp = (v, a, b) => Math.min(b, Math.max(a, v));

  // ------------------------------------------------------------------ formatting
  function fmtTime(ts, withDate) {
    const o = { hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false };
    if (withDate) Object.assign(o, { year: "numeric", month: "short", day: "2-digit", timeZoneName: "short" });
    return new Date(ts * 1000).toLocaleString(undefined, o);
  }
  function fmtVal(v, unit) {
    if (v === null || v === undefined || !isFinite(v)) return "—";
    const a = Math.abs(v);
    const s = Number.isInteger(v) ? String(v) : a >= 100 ? v.toFixed(0) : a >= 10 ? v.toFixed(1) : a >= 1 ? v.toFixed(2) : v.toFixed(3);
    if (!unit) return s;
    return unit === "%" ? `${s}%` : `${s} ${unit}`;
  }
  function fmtSpan(sec) {
    sec = Math.round(sec);
    if (sec < 60) return `${sec}s`;
    const d = Math.floor(sec / 86400), h = Math.floor(sec % 86400 / 3600), m = Math.floor(sec % 3600 / 60), s = sec % 60;
    return [d && `${d}d`, h && `${h}h`, m && `${m}m`, !d && !h && s && `${s}s`].filter(Boolean).join(" ");
  }
  /** Grafana-style single-line time ticks: 24h clock; date added when the window spans more than a day. */
  function timeAxis(u, vals) {
    const span = u.scales.x.max - u.scales.x.min;
    return vals.map(v => {
      const d = new Date(v * 1000);
      const hm = d.toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit", hour12: false, second: span < 180 ? "2-digit" : undefined });
      return span > 86400 * 1.2 || (span > 3 * 3600 && d.getHours() === 0 && d.getMinutes() === 0)
        ? `${d.toLocaleDateString(undefined, { month: "2-digit", day: "2-digit" })} ${hm}` : hm;
    });
  }
  const BUCKETS = [10, 15, 30, 60, 120, 300, 600, 900, 1800, 3600, 7200, 10800, 21600, 43200, 86400];

  /** Count items per fixed time bucket. Returns {xs (bucket centres), size, cols: {key: counts[]}} */
  function bucketCounts(items, keys, start, end, target) {
    const size = BUCKETS.find(b => b >= (end - start) / (target || 60)) || 86400;
    const tz = new Date().getTimezoneOffset() * 60;
    const b0 = Math.floor((start - tz) / size) * size + tz;
    const n = Math.max(1, Math.ceil((end - b0) / size));
    const xs = Array.from({ length: n }, (_, i) => b0 + i * size + size / 2);
    const cols = Object.fromEntries(keys.map(k => [k, new Array(n).fill(0)]));
    for (const it of items) {
      const i = Math.floor((it.t - b0) / size);
      if (i >= 0 && i < n && cols[it.key]) cols[it.key][i]++;
    }
    return { xs, size, cols };
  }

  /** Align [[t, v]] series on one time axis; a gap > 1.5 × step becomes an explicit null so the line breaks. */
  function align(seriesPoints, step) {
    const ts = new Set();
    seriesPoints.forEach(pts => pts.forEach(p => ts.add(p[0])));
    let xs = [...ts].sort((a, b) => a - b);
    if (step) {
      const withGaps = [];
      xs.forEach((t, i) => { if (i && t - xs[i - 1] > step * 1.5) withGaps.push((t + xs[i - 1]) / 2); withGaps.push(t); });
      xs = withGaps;
    }
    const idx = new Map(xs.map((t, i) => [t, i]));
    const cols = seriesPoints.map(pts => {
      const col = new Array(xs.length).fill(null);
      pts.forEach(p => { col[idx.get(p[0])] = p[1]; });
      return col;
    });
    return [xs, ...cols];
  }

  // ------------------------------------------------------------------ sync groups
  const groups = new Map();
  let panelSeq = 0;
  class Group {
    constructor(name) { this.name = name; this.panels = new Set(); this.domain = null; this.listeners = new Set(); this.busy = false; }
    get window() {
      if (this.win) return this.win.slice();
      const p = [...this.panels].find(p => p.u);
      return p ? [p.u.scales.x.min, p.u.scales.x.max] : this.domain;
    }
    setWindow(a, b, src) {
      if (!this.domain) return;
      const [d0, d1] = this.domain, full = d1 - d0;
      let span = clamp(b - a, Math.min(full, 30), full);
      const mid = (a + b) / 2;
      a = mid - span / 2; b = mid + span / 2;
      if (a < d0) { b += d0 - a; a = d0; }
      if (b > d1) { a -= b - d1; b = d1; }
      this.win = [a, b];   // uPlot commits scale changes asynchronously; keep our own copy
      this.busy = true;
      this.panels.forEach(p => { if (p.u && p !== src) p.u.setScale("x", { min: a, max: b }); });
      this.busy = false;
      this.emit();
    }
    zoomBy(f, center) { const [a, b] = this.window; const c = center ?? (a + b) / 2; this.setWindow(c - (c - a) * f, c + (b - c) * f); }
    panBy(frac) { const [a, b] = this.window, s = b - a; this.setWindow(a + s * frac, b + s * frac); }
    reset() { if (this.domain) this.setWindow(this.domain[0], this.domain[1]); }
    isZoomed() { const w = this.window; return !!(w && this.domain && (w[0] > this.domain[0] + 0.5 || w[1] < this.domain[1] - 0.5)); }
    onChange(fn) { this.listeners.add(fn); }
    emit() { this.listeners.forEach(fn => fn(this)); }
  }
  const group = name => { if (!groups.has(name)) groups.set(name, new Group(name)); return groups.get(name); };

  // ------------------------------------------------------------------ panel
  const AXIS = () => ({ stroke: cssv("--kpc-axis-text") || "#7a7470", grid: cssv("--kpc-grid") || "#ecebe8", font: "11px " + (cssv("--sans") || "system-ui") });

  /**
   * new KPPanel(host, cfg)
   * cfg: { group, domain: [t0, t1], height, unit, integer, yFloor, yMax,
   *        series: [{ label, color, kind: 'line'|'step'|'bars'|'points', dash, fill, width, unit }],
   *        data: [xs, ...cols], raw (bars: unstacked cols for tooltip/legend), bucket (seconds, bars only),
   *        thresholds: [{ value, label, color }], annotations: [{ t, color, html, id }],
   *        legend: ['last','min','max','mean'] | ['total'] | false, onSelect(id), emptyText, label }
   */
  class KPPanel {
    constructor(host, cfg) {
      this.host = host;
      this.cfg = cfg;
      this.group = group(cfg.group || `kpp-${++panelSeq}`);
      this.group.panels.add(this);
      host.classList.add("kpp");
      host.innerHTML = `<div class="kpp-plot" tabindex="0"></div><div class="kpp-empty" hidden></div><div class="kpp-tip" hidden></div><div class="kpp-hint" hidden></div><div class="kpp-legend"></div>`;
      this.plotEl = host.querySelector(".kpp-plot");
      this.tip = host.querySelector(".kpp-tip");
      this.hint = host.querySelector(".kpp-hint");
      this.legendEl = host.querySelector(".kpp-legend");
      this.emptyEl = host.querySelector(".kpp-empty");
      this.active = false;
      if (!window.uPlot) {
        this.emptyEl.hidden = false;
        this.emptyEl.textContent = "Chart library (uPlot) did not load — static/vendor/uplot-1.6.31 is missing";
        return;
      }
      this._build();
      this._bind();
      new ResizeObserver(() => this._resize()).observe(host);
    }

    _build() {
      const c = this.cfg, A = AXIS();
      const paths = s => s.kind === "step" ? uPlot.paths.stepped({ align: 1 })
        : s.kind === "bars" ? uPlot.paths.bars({ size: [0.72, s.maxBar || 28], align: 0 })
        : s.kind === "points" ? () => null : uPlot.paths.linear();
      const series = [{}].concat(c.series.map(s => ({
        label: s.label, stroke: s.color, width: s.kind === "bars" ? 0 : (s.width || 1.5), dash: s.dash,
        fill: s.kind === "bars" ? s.color : s.fill ? hexA(s.color, 0.10) : undefined,
        paths: paths(s), spanGaps: false, show: s.show !== false,
        points: s.kind === "points" ? { show: true, size: 7, width: 1.5, fill: s.color, stroke: cssv("--paper") || "#fff" } : { show: false },
      })));
      const unit = c.unit;
      const opts = {
        width: this._width(), height: c.height || 200,
        padding: [10, 12, 0, 0],
        legend: { show: false },
        cursor: {
          sync: { key: this.group.name, setSeries: false },
          drag: { x: true, y: false, setScale: false, dist: 4 },
          points: { size: 7, width: 2, fill: cssv("--paper") || "#fff" },
          bind: { dblclick: () => null },
          focus: { prox: 16 },
        },
        focus: { alpha: 0.45 },
        scales: {
          x: { time: true },
          y: {
            range: (u, dmin, dmax) => {
              let lo = Math.min(0, isFinite(dmin) && dmin !== null ? dmin : 0);
              let hi = Math.max(isFinite(dmax) && dmax !== null ? dmax : 0, c.yFloor || 0);
              if (c.yMax !== undefined) hi = c.yMax; else hi = hi === lo ? lo + 1 : hi * 1.1;
              if (c.integer) hi = Math.ceil(hi);
              return [lo, hi];
            },
          },
        },
        axes: [
          { stroke: A.stroke, font: A.font, grid: { stroke: A.grid, width: 1 }, ticks: { show: false }, gap: 6, size: 24, values: timeAxis },
          {
            stroke: A.stroke, font: A.font, grid: { stroke: A.grid, width: 1 }, ticks: { show: false }, gap: 6, size: 52,
            values: (u, vals) => vals.map(v => c.integer && !Number.isInteger(v) ? "" : `${+v.toFixed(3)}${unit === "%" ? "%" : ""}`),
            incrs: c.integer ? [1, 2, 5, 10, 20, 50, 100] : undefined,
          },
        ],
        series,
        hooks: {
          draw: [u => this._drawOverlays(u)],
          setCursor: [u => this._tooltip(u)],
          setSelect: [u => {
            if (u.select.width > 4) {
              const a = u.posToVal(u.select.left, "x"), b = u.posToVal(u.select.left + u.select.width, "x");
              this.group.setWindow(a, b);
            }
            u.setSelect({ left: 0, width: 0, top: 0, height: 0 }, false);
          }],
          setScale: [(u, key) => {
            if (key !== "x" || this.group.busy) return;
            this.group.setWindow(u.scales.x.min, u.scales.x.max, this);
          }],
        },
      };
      this.u = new uPlot(opts, c.data, this.plotEl);
      this._afterData();
    }

    _width() { return Math.max(240, Math.floor(this.host.clientWidth || 600)); }
    _resize() { if (this.u) { this.u.setSize({ width: this._width(), height: this.cfg.height || 200 }); } }

    update(cfg) {
      const sameShape = cfg.series && cfg.series.length === this.cfg.series.length;
      Object.assign(this.cfg, cfg);
      if (!this.u) return;
      if (!sameShape) { this.u.destroy(); this.plotEl.innerHTML = ""; this._build(); return; }
      this.u.setData(this.cfg.data, true);
      this._afterData();
    }

    _afterData() {
      const c = this.cfg;
      if (c.domain) {
        const g = this.group;
        const keep = g.domain && g.isZoomed() && c.keepZoom;
        const w = keep ? g.window : null;
        g.domain = c.domain.slice();
        g.busy = true;
        g.win = w ? [Math.max(w[0], c.domain[0]), Math.min(w[1], c.domain[1])] : c.domain.slice();
        g.panels.forEach(p => { if (p.u) p.u.setScale("x", { min: g.win[0], max: g.win[1] }); });
        g.busy = false;
        g.emit();
      }
      const has = c.series.some((s, i) => (c.data[i + 1] || []).some(v => v !== null && v !== undefined && (s.kind !== "bars" || v > 0)));
      this.emptyEl.hidden = has;
      this.emptyEl.textContent = has ? "" : (c.emptyText || "No data");
      this._legend();
    }

    _visibleIdx() {
      const xs = this.u.data[0], [min, max] = this.group.window || [this.u.scales.x.min, this.u.scales.x.max];
      let a = 0, b = xs.length - 1;
      while (a < xs.length && xs[a] < min) a++;
      while (b >= 0 && xs[b] > max) b--;
      return [a, b];
    }

    _legend() {
      const c = this.cfg;
      if (c.legend === false) { this.legendEl.innerHTML = ""; return; }
      const cols = c.legend || ["last", "min", "max", "mean"];
      const [a, b] = this._visibleIdx();
      const rawCols = c.raw || c.data.slice(1);
      const rows = c.series.map((s, i) => {
        const vals = [];
        let last = null;
        for (let j = a; j <= b; j++) { const v = rawCols[i][j]; if (v !== null && v !== undefined && isFinite(v)) { vals.push(v); last = v; } }
        const st = {
          last, min: vals.length ? Math.min(...vals) : null, max: vals.length ? Math.max(...vals) : null,
          mean: vals.length ? vals.reduce((x, y) => x + y, 0) / vals.length : null, total: vals.reduce((x, y) => x + y, 0),
        };
        const u = s.unit ?? c.unit;
        const off = this.u.series[i + 1].show === false;
        return `<tr data-i="${i + 1}" class="${off ? "is-off" : ""}" title="Click to show / hide">
          <td><span class="kpp-key kpp-key-${s.kind === "bars" ? "bar" : s.dash ? "dash" : s.kind === "points" ? "pt" : "line"}" style="--c:${s.color}"></span>${esc(s.label)}</td>
          ${cols.map(k => `<td class="num">${esc(k === "total" ? String(st.total) : fmtVal(st[k], u))}</td>`).join("")}</tr>`;
      }).join("");
      this.legendEl.innerHTML = `<table><thead><tr><th></th>${cols.map(k => `<th class="num">${k === "mean" ? "Mean" : k[0].toUpperCase() + k.slice(1)}</th>`).join("")}</tr></thead><tbody>${rows}</tbody></table>`;
      this.legendEl.querySelectorAll("tr[data-i]").forEach(tr => tr.addEventListener("click", () => {
        const i = +tr.dataset.i;
        this.u.setSeries(i, { show: !this.u.series[i].show });
        this._legend();
      }));
    }

    _drawOverlays(u) {
      const c = this.cfg, ctx = u.ctx, { left, top, width, height } = u.bbox, dpr = devicePixelRatio || 1;
      ctx.save();
      ctx.beginPath(); ctx.rect(left, top, width, height); ctx.clip();
      // thresholds (dashed, Grafana "line" threshold style)
      for (const th of c.thresholds || []) {
        const y = u.valToPos(th.value, "y", true);
        if (y < top || y > top + height) continue;
        ctx.strokeStyle = th.color; ctx.lineWidth = 1 * dpr; ctx.setLineDash([4 * dpr, 4 * dpr]);
        ctx.beginPath(); ctx.moveTo(left, y); ctx.lineTo(left + width, y); ctx.stroke();
        ctx.setLineDash([]);
        ctx.font = `${10 * dpr}px ${cssv("--mono") || "monospace"}`; ctx.fillStyle = th.color; ctx.textAlign = "right";
        ctx.fillText(th.label, left + width - 4 * dpr, y - 3 * dpr);
      }
      // annotations: vertical line + small marker on the x axis (Grafana annotation style)
      for (const an of c.annotations || []) {
        const x = u.valToPos(an.t, "x", true);
        if (x < left || x > left + width) continue;
        ctx.strokeStyle = an.color; ctx.globalAlpha = 0.55; ctx.lineWidth = 1 * dpr; ctx.setLineDash([3 * dpr, 3 * dpr]);
        ctx.beginPath(); ctx.moveTo(x, top); ctx.lineTo(x, top + height); ctx.stroke();
        ctx.setLineDash([]); ctx.globalAlpha = 1; ctx.fillStyle = an.color;
        ctx.beginPath(); ctx.moveTo(x, top + height - 6 * dpr); ctx.lineTo(x + 4 * dpr, top + height); ctx.lineTo(x - 4 * dpr, top + height); ctx.closePath(); ctx.fill();
      }
      ctx.restore();
    }

    _annotationAt(px) {
      let best = null, bd = 6;
      for (const an of this.cfg.annotations || []) {
        const d = Math.abs(this.u.valToPos(an.t, "x") - px);
        if (d < bd) { bd = d; best = an; }
      }
      return best;
    }

    _tooltip(u) {
      const { idx, left, top } = u.cursor;
      if (idx === null || idx === undefined || left < 0 || !this.hovered) { this.tip.hidden = true; this._hoverAn = null; this.plotEl.style.cursor = ""; return; }
      const c = this.cfg, x = u.data[0][idx];
      const an = this._annotationAt(left);
      this._hoverAn = an;
      this.plotEl.style.cursor = an && an.id ? "pointer" : "";
      const rawCols = c.raw || c.data.slice(1);
      const head = c.bucket ? `${fmtTime(x - c.bucket / 2, true)} · ${fmtSpan(c.bucket)} interval` : fmtTime(x, true);
      let rows = "";
      c.series.forEach((s, i) => {
        if (!u.series[i + 1].show) return;
        const v = rawCols[i][idx];
        if (s.kind === "bars" && !v) return;
        if (s.kind === "points" && (v === null || v === undefined)) return;
        rows += `<div class="kpp-tip-row"><i style="background:${s.color}"></i><span>${esc(s.label)}</span><b>${esc(s.kind === "bars" ? String(v) : fmtVal(v, s.unit ?? c.unit))}</b></div>`;
      });
      if (!rows && c.series.some(s => s.kind === "bars")) rows = `<div class="kpp-tip-row muted"><span>No events in this interval</span></div>`;
      this.tip.innerHTML = (an ? `<div class="kpp-tip-an">${an.html}</div>` : "") + `<div class="kpp-tip-time">${esc(head)}</div>${rows}`;
      this.tip.hidden = false;
      const ox = u.over.offsetLeft + this.plotEl.offsetLeft, oy = u.over.offsetTop + this.plotEl.offsetTop;
      const tw = this.tip.offsetWidth, hw = this.host.clientWidth;
      let tx = ox + left + 14;
      if (tx + tw > hw - 4) tx = ox + left - tw - 14;
      this.tip.style.left = `${Math.max(4, tx)}px`;
      this.tip.style.top = `${Math.max(0, oy + top - 20)}px`;
    }

    _hintMsg(s) {
      this.hint.textContent = s; this.hint.hidden = false;
      clearTimeout(this._ht); this._ht = setTimeout(() => { this.hint.hidden = true; }, 1500);
    }

    _bind() {
      const over = this.u.over, g = this.group;
      // Shift+drag pans; intercepted before uPlot's own drag-to-select handler.
      this.host.addEventListener("mousedown", e => {
        this.active = true;
        if (!(e.shiftKey || e.button === 1) || !over.contains(e.target)) return;
        e.stopPropagation(); e.preventDefault();
        const x0 = e.clientX, [a, b] = g.window, pxPerSec = over.clientWidth / (b - a);
        this.host.classList.add("is-panning");
        const move = ev => { const dt = -(ev.clientX - x0) / pxPerSec; g.setWindow(a + dt, b + dt); };
        const up = () => { document.removeEventListener("mousemove", move); document.removeEventListener("mouseup", up); this.host.classList.remove("is-panning"); };
        document.addEventListener("mousemove", move);
        document.addEventListener("mouseup", up);
      }, true);
      over.addEventListener("mouseenter", () => { this.hovered = true; });
      over.addEventListener("mouseleave", () => { this.hovered = false; this.tip.hidden = true; });
      over.addEventListener("dblclick", () => g.reset());
      over.addEventListener("click", () => { if (this._hoverAn && this._hoverAn.id && this.cfg.onSelect) this.cfg.onSelect(this._hoverAn.id); });
      over.addEventListener("wheel", e => {
        if (!(this.active || e.ctrlKey || e.metaKey)) { this._hintMsg("Click the panel (or hold Ctrl) to zoom with the scroll wheel"); return; }
        e.preventDefault();
        const t = this.u.posToVal(this.u.cursor.left, "x");
        g.zoomBy(e.deltaY < 0 ? 0.8 : 1.25, isFinite(t) ? t : undefined);
      }, { passive: false });
      this.plotEl.addEventListener("focus", () => { this.active = true; });
      this.plotEl.addEventListener("blur", () => { this.active = false; });
      this.plotEl.addEventListener("keydown", e => {
        const k = e.key;
        if (k === "ArrowLeft") g.panBy(-0.15); else if (k === "ArrowRight") g.panBy(0.15);
        else if (k === "+" || k === "=") g.zoomBy(0.7); else if (k === "-" || k === "_") g.zoomBy(1 / 0.7);
        else if (k === "0" || k === "Escape") g.reset(); else return;
        e.preventDefault();
      });
      g.onChange(() => this._legend());
      this.plotEl.setAttribute("aria-label", `${this.cfg.label || "Chart"}. Drag to select a time range, double-click to reset, arrow keys pan, plus and minus zoom.`);
      this.plotEl.setAttribute("role", "img");
    }
  }

  function hexA(hex, a) {
    const m = /^#?([0-9a-f]{6})$/i.exec(hex || "");
    if (!m) return hex;
    const n = parseInt(m[1], 16);
    return `rgba(${n >> 16},${(n >> 8) & 255},${n & 255},${a})`;
  }

  /** Stack bar columns (bottom → top) so each drawn bar's height is the running total; raw values stay for display. */
  function stack(cols) {
    const out = [], acc = new Array(cols[0] ? cols[0].length : 0).fill(0);
    cols.forEach(col => { col.forEach((v, i) => { acc[i] += v || 0; }); out.push(acc.slice()); });
    return out;
  }

  /** Stacked bar series: metas/cols bottom → top. Drawn top-first so each lower bar paints over the taller total. */
  function stackSeries(metas, rawCols) {
    const cum = stack(rawCols);
    return { series: metas.map(m => Object.assign({ kind: "bars" }, m)).reverse(), cols: cum.reverse(), raw: rawCols.slice().reverse() };
  }

  // ------------------------------------------------------------------ toolbar (zoom readout + controls for a group)
  function toolbar(host, groupName) {
    const g = group(groupName);
    host.classList.add("kpp-toolbar");
    host.innerHTML = `<span class="kpp-window" aria-live="polite"></span>
      <div class="kpp-tools" role="group" aria-label="Zoom">
        <button type="button" data-z="out" title="Zoom out (−)">Zoom out</button>
        <button type="button" data-z="reset" title="Reset zoom (double-click a panel, 0 or Esc)" disabled>Reset zoom</button>
      </div>
      <details class="kpp-help"><summary title="How to interact">?</summary><div>
        <b>Drag</b> select a time range · <b>Double-click</b> reset · <b>Scroll</b> zoom (click the panel first, or hold Ctrl) ·
        <b>Shift + drag</b> pan · <b>Hover</b> exact values · <b>Legend</b> click to show/hide a series · <b>← → + − 0</b> keyboard</div></details>`;
    const label = host.querySelector(".kpp-window"), reset = host.querySelector('[data-z="reset"]');
    host.querySelector('[data-z="out"]').onclick = () => g.zoomBy(1.6);
    reset.onclick = () => g.reset();
    const sync = () => {
      const w = g.window; if (!w || !isFinite(w[0])) return;
      label.textContent = `${fmtTime(w[0], true)} → ${fmtTime(w[1], false)} (${fmtSpan(w[1] - w[0])})${g.isZoomed() ? " · zoomed" : ""}`;
      reset.disabled = !g.isZoomed();
    };
    g.onChange(sync);
    sync();
  }

  // ------------------------------------------------------------------ sparkline (Overview)
  function spark(host, points, opts) {
    host.innerHTML = "";
    if (!window.uPlot || !points || points.length < 2) { host.innerHTML = `<span class="kpp-spark-empty">${points && points.length ? "" : "no samples"}</span>`; return; }
    const data = align([points], opts.step);
    const W = Math.max(120, host.clientWidth || 160), H = opts.height || 36;
    const tip = document.createElement("div"); tip.className = "kpp-tip kpp-tip-sm"; tip.hidden = true;
    host.classList.add("kpp-spark");
    new uPlot({
      width: W, height: H, padding: [3, 2, 3, 2], legend: { show: false },
      cursor: { drag: { x: false, y: false }, points: { size: 5 }, y: false },
      scales: { x: { time: true, range: () => [opts.start, opts.end] }, y: { range: (u, a, b) => [Math.min(0, a ?? 0), Math.max(b ?? 1, opts.minTop || 0) * 1.08] } },
      axes: [{ show: false }, { show: false }],
      series: [{}, { stroke: opts.color, width: 1.4, fill: hexA(opts.color, 0.12), points: { show: false }, spanGaps: false }],
      hooks: {
        setCursor: [u => {
          const i = u.cursor.idx;
          if (i === null || i === undefined || u.data[1][i] === null) { tip.hidden = true; return; }
          tip.innerHTML = `<div class="kpp-tip-time">${esc(fmtTime(u.data[0][i], true))}</div><div class="kpp-tip-row"><i style="background:${opts.color}"></i><span>${esc(opts.name || "")}</span><b>${esc(fmtVal(u.data[1][i], opts.unit))}</b></div>`;
          tip.hidden = false;
          tip.style.left = `${Math.min(u.cursor.left + 10, W - tip.offsetWidth)}px`; tip.style.top = `${-tip.offsetHeight - 4}px`;
        }],
      },
    }, data, host);
    host.appendChild(tip);
  }

  function stats(points) {
    if (!points || !points.length) return null;
    let min = points[0], max = points[0], sum = 0;
    for (const p of points) { if (p[1] < min[1]) min = p; if (p[1] > max[1]) max = p; sum += p[1]; }
    return { n: points.length, min, max, avg: sum / points.length, first: points[0], last: points[points.length - 1] };
  }

  window.KPChart = { Panel: KPPanel, group, toolbar, spark, align, stack, stackSeries, bucketCounts, stats, fmtTime, fmtVal, fmtSpan, esc };
})();
