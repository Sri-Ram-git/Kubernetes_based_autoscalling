"""
Build a self-contained, Grafana-style interactive benchmark dashboard (single HTML file).

Input : experimental_evaluation/research_grade/dashboard_data.json (from research_benchmark.py)
Output: experimental_evaluation/research_grade/benchmark_dashboard.html
uPlot 1.6.31 is inlined from dashboard/static/vendor (MIT), so the file opens offline.
Usage : python scripts/build_benchmark_dashboard.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
VENDOR = ROOT / "dashboard" / "static" / "vendor" / "uplot-1.6.31"
OUTROOT = ROOT / "experimental_evaluation" / "research_grade"

TEMPLATE = r"""<title>KubePilot Benchmark Evidence</title>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="claude:viewport-fit-sides" content="cover">
<style>/*__UPLOT_CSS__*/</style>
<style>
/* Layout: Grafana-like panel grid under a sticky variables bar; summary (Table 8.6) first, then timelines, distributions, paired effects, integrity. */
:root{
  --bg:#0f1218; --panel:#171b23; --panel-2:#1d222c; --line:#2a303c; --fg:#d9dee8; --muted:#8b93a5;
  --hpa:#3d8fd6; --kp:#f08a3c; --req:#9aa4b6; --load:#2a3140;
  --ok:#3fb27f; --warn:#e0b341; --bad:#e2574c; --calc:#9b7be0;
  --font:"Inter",system-ui,-apple-system,"Segoe UI",Roboto,sans-serif; --mono:"JetBrains Mono",ui-monospace,Consolas,monospace;
  color-scheme:dark;
}
@media (prefers-color-scheme: light){:root:not([data-theme="dark"]){
  --bg:#f3f4f7; --panel:#ffffff; --panel-2:#f6f7fa; --line:#dde1e8; --fg:#1d2330; --muted:#5d6678;
  --hpa:#1f6fb8; --kp:#c8601a; --req:#6c7486; --load:#e6e9f0; --ok:#1f8a5b; --warn:#a97a00; --bad:#c0392b; --calc:#6a4cc2; color-scheme:light}}
:root[data-theme="light"]{
  --bg:#f3f4f7; --panel:#ffffff; --panel-2:#f6f7fa; --line:#dde1e8; --fg:#1d2330; --muted:#5d6678;
  --hpa:#1f6fb8; --kp:#c8601a; --req:#6c7486; --load:#e6e9f0; --ok:#1f8a5b; --warn:#a97a00; --bad:#c0392b; --calc:#6a4cc2; color-scheme:light}
*{box-sizing:border-box}
body{background:var(--bg);color:var(--fg);font:13px/1.45 var(--font);margin:0}
body::before{content:"";position:fixed;inset:0 0 auto;height:env(safe-area-inset-top,0px);z-index:10;background:var(--panel)}
.wrap{padding-left:max(16px,env(safe-area-inset-left,0px));padding-right:max(16px,env(safe-area-inset-right,0px));padding-block:0 32px;max-width:1600px;margin:0 auto}
header.bar{position:sticky;top:env(safe-area-inset-top,0px);z-index:5;background:var(--panel);border-bottom:1px solid var(--line);
  padding-left:max(16px,env(safe-area-inset-left,0px));padding-right:max(16px,env(safe-area-inset-right,0px));padding-block:10px}
.bar-in{max-width:1600px;margin:0 auto;display:flex;flex-wrap:wrap;gap:10px 18px;align-items:center}
h1{font-size:15px;margin:0;font-weight:600;letter-spacing:.01em;text-wrap:balance}
h1 small{color:var(--muted);font-weight:400;margin-left:6px}
.vars{display:flex;flex-wrap:wrap;gap:8px;margin-left:auto}
.var{display:flex;align-items:stretch;border:1px solid var(--line);border-radius:3px;overflow:hidden;background:var(--panel-2)}
.var label{padding:4px 8px;color:var(--muted);font-size:11px;text-transform:uppercase;letter-spacing:.06em;border-right:1px solid var(--line);display:flex;align-items:center}
.var select{background:transparent;color:var(--fg);border:0;padding:4px 6px;font:inherit;min-width:0}
.var select:focus-visible,button:focus-visible{outline:2px solid var(--hpa);outline-offset:1px}
.row-title{display:flex;align-items:baseline;gap:10px;margin:22px 0 8px;font-size:12px;text-transform:uppercase;letter-spacing:.08em;color:var(--muted)}
.row-title b{color:var(--fg);font-weight:600}
.grid{display:grid;gap:8px;grid-template-columns:repeat(12,minmax(0,1fr))}
.panel{background:var(--panel);border:1px solid var(--line);border-radius:3px;min-width:0;display:flex;flex-direction:column}
.panel>h3{margin:0;padding:7px 10px;font-size:12px;font-weight:600;border-bottom:1px solid var(--line);display:flex;gap:8px;align-items:center}
.panel>h3 .hint{margin-left:auto;color:var(--muted);font-weight:400;font-size:11px}
.panel .body{padding:8px 10px;min-width:0}
.s3{grid-column:span 3}.s4{grid-column:span 4}.s6{grid-column:span 6}.s8{grid-column:span 8}.s12{grid-column:span 12}
@media (max-width:1100px){.s3{grid-column:span 6}.s4,.s6,.s8{grid-column:span 12}}
@media (max-width:560px){.s3{grid-column:span 12}.vars{margin-left:0}}
.stat{display:flex;flex-direction:column;gap:2px}
.stat .k{font-size:11px;color:var(--muted);text-transform:uppercase;letter-spacing:.05em}
.stat .v{font:600 22px/1.15 var(--mono);font-variant-numeric:tabular-nums}
.stat .sub{font-size:11px;color:var(--muted);font-variant-numeric:tabular-nums}
.up{color:var(--ok)}.down{color:var(--bad)}.flat{color:var(--muted)}
.tbl-wrap{overflow-x:auto}
table{border-collapse:collapse;width:100%;font-size:12px;font-variant-numeric:tabular-nums}
th,td{padding:5px 8px;border-bottom:1px solid var(--line);text-align:right;white-space:nowrap}
th{color:var(--muted);font-weight:500;font-size:11px;text-transform:uppercase;letter-spacing:.04em;position:sticky;top:0;background:var(--panel)}
td:first-child,th:first-child,td.l,th.l{text-align:left}
td.l{white-space:normal;min-width:180px}
tr:hover td{background:var(--panel-2)}
.chip{display:inline-block;font-size:10px;padding:1px 6px;border-radius:2px;letter-spacing:.04em;font-weight:600;border:1px solid}
.chip.MEASURED{color:var(--ok);border-color:var(--ok)}
.chip.CALCULATED{color:var(--calc);border-color:var(--calc)}
.chip.NA{color:var(--muted);border-color:var(--line)}
.chip.ok{color:var(--ok);border-color:var(--ok)}.chip.bad{color:var(--bad);border-color:var(--bad)}
.sw{display:inline-block;width:10px;height:3px;vertical-align:middle;margin-right:4px}
.legend{display:flex;flex-wrap:wrap;gap:12px;font-size:11px;color:var(--muted)}
.chart{width:100%;min-height:220px}
.uplot{font-family:var(--font)}
.u-legend{font-size:11px;color:var(--fg)}
.u-legend th{position:static;background:transparent;text-transform:none;letter-spacing:0}
.note{color:var(--muted);font-size:12px;max-width:110ch}
.note p{margin:4px 0}
svg text{fill:var(--muted);font:11px var(--font)}
svg .lab{fill:var(--fg)}
.empty{color:var(--muted);padding:20px;text-align:center}
@media (prefers-reduced-motion: reduce){*{transition:none!important}}
</style>

<header class="bar"><div class="bar-in">
  <h1>KubePilot vs Native HPA <small id="sub"></small></h1>
  <div class="vars">
    <div class="var"><label for="v-camp">Campaign</label><select id="v-camp"></select></div>
    <div class="var"><label for="v-sc">Scenario</label><select id="v-sc"></select></div>
    <div class="var"><label for="v-pair">Pair</label><select id="v-pair"></select></div>
    <div class="var"><label for="v-metric">Metric</label><select id="v-metric"></select></div>
  </div>
</div></header>

<div class="wrap">
  <div class="row-title"><b>Headline</b> paired KubePilot vs HPA, selected scenario</div>
  <div class="grid" id="stats"></div>

  <div class="row-title"><b>Report Table 8.6</b> nine evaluation metrics · mean ± SD [95 % CI] over valid trials</div>
  <div class="grid"><div class="panel s12"><div class="body tbl-wrap" id="t86"></div></div></div>

  <div class="row-title"><b>Trial timeline</b> same seeded workload, both controllers · grey band = offered load (burn workers)</div>
  <div class="grid">
    <div class="panel s6"><h3>Replicas <span class="hint">ready (solid) · desired (dotted) · required by CPU (dashed)</span></h3><div class="body"><div class="chart" id="c-rep"></div></div></div>
    <div class="panel s6"><h3>CPU utilisation <span class="hint">% of 100m request · target 75 %</span></h3><div class="body"><div class="chart" id="c-cpu"></div></div></div>
    <div class="panel s6"><h3>Client latency <span class="hint">p50 / p95 / p99 per 5 s bin</span></h3><div class="body"><div class="chart" id="c-lat"></div></div></div>
    <div class="panel s6"><h3>Throughput &amp; memory <span class="hint">successful req/s per 5 s bin · memory % of request</span></h3><div class="body"><div class="chart" id="c-rps"></div></div></div>
  </div>

  <div class="row-title"><b>Workload analysis</b> selected metric across all scenarios</div>
  <div class="grid">
    <div class="panel s8"><h3 id="dist-title">Metric by scenario</h3><div class="body"><div id="c-dist"></div><div class="legend" style="margin-top:6px"><span><i class="sw" style="background:var(--hpa)"></i>HPA</span><span><i class="sw" style="background:var(--kp)"></i>KubePilot</span><span>bar = mean · whisker = 95 % CI · dots = individual trials</span></div></div></div>
    <div class="panel s4"><h3>Latency distribution <span class="hint">ECDF, all valid trials, log scale</span></h3><div class="body"><div class="chart" id="c-ecdf"></div></div></div>
  </div>

  <div class="row-title"><b>Paired effects</b> KubePilot − HPA over all complete pairs</div>
  <div class="grid">
    <div class="panel s6"><h3>Relative difference <span class="hint">mean and 95 % CI · left = KubePilot better</span></h3><div class="body" id="c-forest"></div></div>
    <div class="panel s6"><h3>Paired statistics <span class="hint">Wilcoxon signed-rank, Holm-adjusted</span></h3><div class="body tbl-wrap" id="t-paired"></div></div>
  </div>

  <div class="row-title" id="repro-title"><b>Reproducibility</b> identical seeded profiles across campaigns</div>
  <div class="grid" id="repro-grid"><div class="panel s12"><div class="body tbl-wrap" id="t-repro"></div></div></div>

  <div class="row-title"><b>Trial integrity</b> every trial is re-validated from raw data</div>
  <div class="grid"><div class="panel s12"><div class="body tbl-wrap" id="t-int"></div></div></div>

  <div class="row-title"><b>Method</b></div>
  <div class="grid"><div class="panel s12"><div class="body note">
    <p><span class="chip MEASURED">MEASURED</span> read directly from instrumentation: in-cluster client request log, 1 s Kubernetes replica poll, Prometheus cAdvisor samples, KubePilot cycle timer.</p>
    <p><span class="chip CALCULATED">CALCULATED</span> derived from measured series with a stated reference model: required replicas = clamp(ceil(CPU% × ready / 75), 2, 10), the same 75 % target the HPA uses.</p>
    <p><span class="chip NA">NOT AVAILABLE</span> no instrumentation exists for that system (HPA decision latency: kube-controller-manager exposes no per-decision timestamp). Never imputed.</p>
    <p>Scaling response = load onset → ready replicas reach the first scale-out target, split into detection (onset → desired change) and actuation (desired → ready). Reliability excludes events still rolling out when the trial ended. Confidence intervals use Student t over trials; with n = 3 per scenario they are wide and descriptive. Inferential p-values are reported only for the pooled pairs and are Holm-corrected across metrics.</p>
    <p id="gen"></p>
  </div></div></div>
</div>

<script>/*__UPLOT_JS__*/</script>
<script>
const DATA = /*__DATA__*/;
const M = DATA.metrics, ORDER = DATA.report_order, SYS = ["HPA","KubePilot"];
const $ = s => document.querySelector(s);
const css = v => getComputedStyle(document.documentElement).getPropertyValue(v).trim();
const SCN = {low:"Low",moderate:"Moderate",spike:"Spike",sustained_high:"Sustained high",reduction_recovery:"Reduction / recovery",variable:"Variable",ALL:"All scenarios"};
const fmt = (v,d=2) => v==null||Number.isNaN(v) ? "—" : (Math.abs(v)>=1000? v.toFixed(0) : v.toFixed(d));
const esc = s => String(s).replace(/[&<>"]/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));
let state = {camp:null, sc:"ALL", pair:1, metric:"response_s"};
try { Object.assign(state, JSON.parse(localStorage.getItem("kp-bench-state")||"{}")); } catch(e) {}
const save = () => { try { localStorage.setItem("kp-bench-state", JSON.stringify(state)); } catch(e) {} };
const camps = Object.keys(DATA.campaigns);
if (!camps.includes(state.camp)) state.camp = camps[camps.length-1];
const C = () => DATA.campaigns[state.camp];

function fillSelect(el, opts, val){ el.innerHTML = opts.map(([v,l])=>`<option value="${esc(v)}"${String(v)===String(val)?" selected":""}>${esc(l)}</option>`).join(""); }
function initVars(){
  fillSelect($("#v-camp"), camps.map(c=>[c, `${c} (${DATA.campaigns[c].n_valid}/${DATA.campaigns[c].n_total} valid)`]), state.camp);
  const scs = C().scenarios; if (state.sc!=="ALL" && !scs.includes(state.sc)) state.sc="ALL";
  fillSelect($("#v-sc"), [["ALL","All scenarios"], ...scs.map(s=>[s,SCN[s]||s])], state.sc);
  const pairs = [...new Set(C().trials.filter(t=>state.sc==="ALL"||t.scenario===state.sc).map(t=>t.pair))].sort((a,b)=>a-b);
  if (!pairs.includes(+state.pair)) state.pair = pairs[0]||1;
  fillSelect($("#v-pair"), pairs.map(p=>[p,"pair "+p]), state.pair);
  const mk = Object.keys(M).filter(k=>k!=="decision_latency_ms_max");
  if (!mk.includes(state.metric)) state.metric = "response_s";
  fillSelect($("#v-metric"), mk.map(k=>[k, M[k].label]), state.metric);
}
["camp","sc","pair","metric"].forEach(k=>$("#v-"+k).addEventListener("change",e=>{ state[k]= k==="pair"? +e.target.value : e.target.value; save(); render(); }));

const summ = (sc,sys,k) => C().summary.find(r=>r.scenario===sc&&r.system===sys&&r.metric===k);
const pairedRow = (sc,k) => C().paired.find(r=>r.scenario===sc&&r.metric===k);
const provChip = (k, n) => n===0 ? `<span class="chip NA">NOT AVAILABLE</span>` : `<span class="chip ${M[k].provenance}">${M[k].provenance}</span>`;
const cell = r => !r||r.n===0 ? `<span class="flat">NOT AVAILABLE</span>` :
  `${fmt(r.mean)}<span class="flat"> ± ${fmt(r.sd)}</span>${r.ci_lo!=null?`<br><span class="flat">[${fmt(r.ci_lo)}, ${fmt(r.ci_hi)}]</span>`:""}`;
function improvement(k, pr){
  if (!pr || pr.improvement_pct==null) return `<span class="flat">${M[k].better==="context"?"context":"—"}</span>`;
  const v = pr.improvement_pct, cls = Math.abs(v)<0.5?"flat":(v>0?"up":"down");
  return `<span class="${cls}">${v>0?"+":""}${fmt(v,1)} %</span>`;
}

function renderStats(){
  const sc = state.sc, keys = ["response_s","lat_p95_ms","cpu_mean_pct","replica_seconds"];
  $("#stats").innerHTML = keys.map(k=>{
    const pr = pairedRow(sc,k);  // paired means: same pairs on both sides, consistent with the improvement figure
    return `<div class="panel s3"><div class="body stat"><span class="k">${esc(M[k].label)} · ${esc(M[k].unit)}</span>
      <span class="v"><span style="color:var(--kp)">${fmt(pr&&pr.kp_mean,1)}</span> <span class="flat" style="font-size:14px">vs</span> <span style="color:var(--hpa)">${fmt(pr&&pr.hpa_mean,1)}</span></span>
      <span class="sub">KubePilot vs HPA · ${improvement(k,pr)} ${M[k].better==="lower"?"(lower is better)":M[k].better==="higher"?"(higher is better)":""} · n=${pr?pr.n_pairs:0} pairs</span></div></div>`;
  }).join("");
}

function renderT86(){
  const sc = state.sc;
  const rows = ORDER.map(k=>{
    const h = summ(sc,"HPA",k), p = summ(sc,"KubePilot",k), pr = pairedRow(sc,"ALL"===sc?k:k);
    const pv = pairedRow("ALL",k);
    return `<tr><td>${M[k].report_no}</td><td class="l" title="${esc(M[k].desc)}">${esc(M[k].label)}</td><td>${esc(M[k].unit)}</td>
      <td>${provChip(k, (h?h.n:0)+(p?p.n:0))}</td><td>${cell(h)}</td><td>${cell(p)}</td><td>${improvement(k,pr)}</td>
      <td>${pr?pr.n_pairs:0}</td><td>${sc==="ALL"&&pv&&pv.wilcoxon_p_holm!=null?fmt(pv.wilcoxon_p_holm,3):"—"}</td></tr>`;
  }).join("");
  $("#t86").innerHTML = `<table><thead><tr><th>No.</th><th class="l">Metric</th><th>Unit</th><th>Source</th><th>HPA</th><th>KubePilot</th><th>Improvement</th><th>Pairs</th><th>p (Holm)</th></tr></thead><tbody>${rows}</tbody></table>
  <p class="note">Scope: ${esc(SCN[sc]||sc)}. Improvement uses the report's formulas: (HPA − KP)/HPA for lower-is-better, (KP − HPA)/HPA for higher-is-better; context metrics (CPU, memory) have no better direction. Hover a metric name for its exact definition.</p>`;
}

// ---- uPlot helpers ---------------------------------------------------------------------------
const plots = [];
function mk(el, opts, data){
  const w = el.clientWidth || 600;
  const u = new uPlot(Object.assign({width:w, height:230, legend:{live:true}, cursor:{sync:{key:"tl"}}}, opts), data, el);
  plots.push([u, el]); return u;
}
function axes(ylabel, xlabel="s since load start"){
  const g = {stroke:css("--muted"), grid:{stroke:css("--line"), width:1}, ticks:{stroke:css("--line"), width:1}};
  return [Object.assign({label:xlabel, labelSize:18}, g), Object.assign({label:ylabel, labelSize:24, size:48}, g)];
}
const stepped = uPlot.paths.stepped({align:1});
function loadBandPlugin(t, load, ymaxFrac=0.22){
  return {hooks:{drawClear:[u=>{
    const ctx=u.ctx, mx=Math.max(1,...load); ctx.save(); ctx.fillStyle=css("--load");
    for(let i=0;i<t.length-1;i++){ if(!load[i]) continue;
      const x0=u.valToPos(t[i],"x",true), x1=u.valToPos(t[i+1],"x",true), h=(load[i]/mx)*u.bbox.height*ymaxFrac;
      ctx.fillRect(x0, u.bbox.top+u.bbox.height-h, x1-x0+0.5, h);}
    ctx.restore();}]}};
}
function eventPlugin(evs){
  return {hooks:{draw:[u=>{ const ctx=u.ctx; ctx.save(); ctx.lineWidth=1; ctx.setLineDash([2,3]);
    for(const [sys,list] of evs) for(const e of list){ const x=u.valToPos(e.t,"x",true); ctx.strokeStyle=css(sys==="HPA"?"--hpa":"--kp"); ctx.globalAlpha=.5;
      ctx.beginPath(); ctx.moveTo(x,u.bbox.top); ctx.lineTo(x,u.bbox.top+u.bbox.height); ctx.stroke(); }
    ctx.restore(); }]}};
}
function alignSeries(sA, sB, fields, tKey="t"){
  // join two systems' series on a common 1 s grid (samples are ~1 s apart; nearest-second bucketing)
  const grid = new Map();
  const put = (s, tag) => s[tKey].forEach((t,i)=>{ const k=Math.round(t); if(!grid.has(k)) grid.set(k,{}); const g=grid.get(k);
    fields.forEach(f=>{ g[tag+f]=s[f][i]; }); });
  put(sA,"A_"); put(sB,"B_");
  const ts=[...grid.keys()].sort((a,b)=>a-b);
  const out={t:ts}; ["A_","B_"].forEach(tag=>fields.forEach(f=>out[tag+f]=ts.map(t=>{const v=grid.get(t)[tag+f]; return v==null?null:v;})));
  return out;
}

function renderTimeline(){
  plots.splice(0).forEach(([u])=>u.destroy());
  ["#c-rep","#c-cpu","#c-lat","#c-rps"].forEach(s=>$(s).innerHTML="");
  let sc = state.sc==="ALL" ? (C().scenarios.includes("spike")?"spike":C().scenarios[0]) : state.sc;
  const A = C().series[`${sc}|p${state.pair}|HPA`], B = C().series[`${sc}|p${state.pair}|KubePilot`];
  if(!A||!B){ ["#c-rep","#c-cpu","#c-lat","#c-rps"].forEach(s=>$(s).innerHTML=`<div class="empty">Pair ${state.pair} of ${esc(SCN[sc]||sc)} is not complete yet.</div>`); return; }
  const hpa=css("--hpa"), kp=css("--kp"), rq=css("--req");
  const J = alignSeries(A,B,["desired","ready","required","cpu","mem","load"]);
  const evs=[["HPA",A.events],["KubePilot",B.events]];
  const load = J.A_load.map((v,i)=>v ?? J.B_load[i] ?? 0);
  const base = {scales:{x:{time:false}}, plugins:[loadBandPlugin(J.t, load), eventPlugin(evs)]};
  mk($("#c-rep"), Object.assign({}, base, {axes:axes("replicas"), series:[{label:"t (s)"},
    {label:"HPA ready",stroke:hpa,width:2,paths:stepped},{label:"HPA desired",stroke:hpa,width:1,dash:[2,3],paths:stepped},
    {label:"KP ready",stroke:kp,width:2,paths:stepped},{label:"KP desired",stroke:kp,width:1,dash:[2,3],paths:stepped},
    {label:"required (HPA run)",stroke:rq,width:1,dash:[6,4],paths:stepped,show:false},{label:"required (KP run)",stroke:rq,width:1,dash:[6,4],paths:stepped,show:false}],
    scales:{x:{time:false},y:{range:(u,a,b)=>[0,Math.max(10,b+1)]}}}),
    [J.t,J.A_ready,J.A_desired,J.B_ready,J.B_desired,J.A_required,J.B_required]);
  mk($("#c-cpu"), Object.assign({}, base, {axes:axes("% of request"), series:[{label:"t (s)"},
    {label:"HPA CPU",stroke:hpa,width:1.5},{label:"KP CPU",stroke:kp,width:1.5}],
    plugins:[...base.plugins, {hooks:{draw:[u=>{const y=u.valToPos(75,"y",true),c=u.ctx;c.save();c.strokeStyle=css("--muted");c.setLineDash([5,4]);c.beginPath();c.moveTo(u.bbox.left,y);c.lineTo(u.bbox.left+u.bbox.width,y);c.stroke();c.restore();}]}}]}),
    [J.t,J.A_cpu,J.B_cpu]);
  const L = alignSeries(A,B,["lat_p50","lat_p95","lat_p99","rps"],"bin_t");
  mk($("#c-lat"), {scales:{x:{time:false}}, plugins:[eventPlugin(evs)], axes:axes("ms"), series:[{label:"t (s)"},
    {label:"HPA p50",stroke:hpa,width:1,dash:[2,2]},{label:"HPA p95",stroke:hpa,width:2},{label:"HPA p99",stroke:hpa,width:1,show:false},
    {label:"KP p50",stroke:kp,width:1,dash:[2,2]},{label:"KP p95",stroke:kp,width:2},{label:"KP p99",stroke:kp,width:1,show:false}]},
    [L.t,L.A_lat_p50,L.A_lat_p95,L.A_lat_p99,L.B_lat_p50,L.B_lat_p95,L.B_lat_p99]);
  mk($("#c-rps"), {scales:{x:{time:false}}, plugins:[eventPlugin(evs)], axes:axes("req/s · % mem"), series:[{label:"t (s)"},
    {label:"HPA req/s",stroke:hpa,width:1.5},{label:"KP req/s",stroke:kp,width:1.5}]},
    [L.t,L.A_rps,L.B_rps]);
  $("#sub").textContent = `· ${state.camp} · timeline: ${SCN[sc]||sc}, pair ${state.pair}`;
}

function tCI(v){ const n=v.length; if(!n) return [null,null]; const m=v.reduce((a,b)=>a+b,0)/n; if(n<2) return [m,0];
  const sd=Math.sqrt(v.reduce((a,b)=>a+(b-m)**2,0)/(n-1)); const T={1:12.706,2:4.303,3:3.182,4:2.776,5:2.571,6:2.447,7:2.365,8:2.306,9:2.262,10:2.228,12:2.179,15:2.131,17:2.110,20:2.086,25:2.060,30:2.042};
  const df=n-1, key=Object.keys(T).map(Number).filter(k=>k<=df).pop(); return [m,(T[df]||T[key]||1.96)*sd/Math.sqrt(n)]; }

function renderDist(){
  const k=state.metric, scs=C().scenarios, W=Math.max(320,$("#c-dist").clientWidth||700), H=260, pad={l:52,r:10,t:10,b:34};
  $("#dist-title").innerHTML = `${esc(M[k].label)} <span class="hint">${esc(M[k].unit)} · ${provChip(k,1)}</span>`;
  const groups = scs.map(sc=>SYS.map(sys=>{ const v=C().trials.filter(t=>t.valid&&t.scenario===sc&&t.system===sys&&t.metrics[k]!=null).map(t=>t.metrics[k]); const [m,h]=tCI(v); return {v,m,h}; }));
  const all = groups.flat().flatMap(g=>[...g.v, g.m!=null?g.m+g.h:0]);
  if(!all.some(x=>x!=null&&x!==0)){ $("#c-dist").innerHTML=`<div class="empty">${esc(M[k].label)} is not available for this campaign.</div>`; return; }
  const ymax = Math.max(...all)*1.1 || 1, y = v=>pad.t+(H-pad.t-pad.b)*(1-v/ymax);
  const gw=(W-pad.l-pad.r)/scs.length, bw=Math.min(34,gw*0.32);
  let s=`<svg viewBox="0 0 ${W} ${H}" width="100%" role="img" aria-label="${esc(M[k].label)} by scenario">`;
  for(let i=0;i<=4;i++){ const v=ymax*i/4, yy=y(v); s+=`<line x1="${pad.l}" x2="${W-pad.r}" y1="${yy}" y2="${yy}" stroke="${css("--line")}"/><text x="${pad.l-6}" y="${yy+4}" text-anchor="end">${fmt(v,v<10?1:0)}</text>`; }
  groups.forEach((g,i)=>{ const cx=pad.l+gw*i+gw/2;
    s+=`<text class="lab" x="${cx}" y="${H-12}" text-anchor="middle">${esc(SCN[scs[i]]||scs[i])}</text>`;
    g.forEach((d,j)=>{ if(d.m==null) return; const x=cx+(j-0.5)*(bw+4)-bw/2, col=css(j?"--kp":"--hpa");
      s+=`<rect x="${x}" y="${y(d.m)}" width="${bw}" height="${y(0)-y(d.m)}" fill="${col}" opacity=".85"><title>${SYS[j]}: ${fmt(d.m)} ± ${fmt(d.h)} (n=${d.v.length})</title></rect>`;
      if(d.h){ const lo=Math.max(0,d.m-d.h); s+=`<line x1="${x+bw/2}" x2="${x+bw/2}" y1="${y(d.m+d.h)}" y2="${y(lo)}" stroke="${css("--fg")}" stroke-width="1"/><line x1="${x+bw/2-4}" x2="${x+bw/2+4}" y1="${y(d.m+d.h)}" y2="${y(d.m+d.h)}" stroke="${css("--fg")}"/>`; }
      d.v.forEach((v,q)=>{ s+=`<circle cx="${x+bw/2+(q-(d.v.length-1)/2)*4}" cy="${y(v)}" r="2" fill="${css("--fg")}" opacity=".7"/>`; });
    }); });
  $("#c-dist").innerHTML = s+`</svg>`;
}

function renderECDF(){
  const el=$("#c-ecdf"); el.innerHTML="";
  const pool = sys => C().scenarios.filter(sc=>state.sc==="ALL"||sc===state.sc).flatMap(sc=>C().lat_samples[`${sc}|${sys}`]||[]).sort((a,b)=>a-b);
  const A=pool("HPA"), B=pool("KubePilot");
  if(!A.length||!B.length){ el.innerHTML=`<div class="empty">No latency samples yet.</div>`; return; }
  // ECDF on unique x values (uPlot.join needs strictly increasing x); F(x) = share of samples <= x
  const ec = v => { const xs=[], ys=[]; v.forEach((x,i)=>{ if(x<=0) return; if(xs.length&&xs[xs.length-1]===x) ys[ys.length-1]=(i+1)/v.length; else { xs.push(x); ys.push((i+1)/v.length); } }); return [xs, ys]; };
  const data = uPlot.join([ec(A), ec(B)]);
  const g = {stroke:css("--muted"), grid:{stroke:css("--line"),width:1}, ticks:{stroke:css("--line"),width:1}};
  const u = new uPlot({width:el.clientWidth||400, height:230, cursor:{sync:{key:"ecdf"}},
    scales:{x:{time:false, distr:3}, y:{range:[0,1]}},
    axes:[Object.assign({label:"latency (ms, log)",labelSize:18},g), Object.assign({label:"ECDF",labelSize:24,size:44},g)],
    series:[{label:"ms"},{label:"HPA",stroke:css("--hpa"),width:1.5,paths:stepped,spanGaps:true},{label:"KubePilot",stroke:css("--kp"),width:1.5,paths:stepped,spanGaps:true}]}, data, el);
  plots.push([u, el]);
}

function renderForest(){
  const keys = Object.keys(M).filter(k=>M[k].better!=="context"&&!["over_prov_pct","under_prov_pct","reversals","error_pct","time_over_target_pct","decision_latency_ms","decision_latency_ms_max"].includes(k));
  const pairs={}; C().trials.filter(t=>t.valid).forEach(t=>{ (pairs[t.scenario+"|"+t.pair]=pairs[t.scenario+"|"+t.pair]||{})[t.system]=t.metrics; });
  const rows = keys.map(k=>{ const rel=Object.values(pairs).filter(p=>p.HPA&&p.KubePilot&&p.HPA[k]&&p.KubePilot[k]!=null).map(p=>(p.KubePilot[k]-p.HPA[k])/Math.abs(p.HPA[k])*100);
    let [m,h]=tCI(rel); if(m!=null&&M[k].better==="higher") m=-m; return {k,m,h,n:rel.length}; }).filter(r=>r.n>=2);
  if(!rows.length){ $("#c-forest").innerHTML=`<div class="empty">Needs at least two complete pairs.</div>`; return; }
  const W=Math.max(320,$("#c-forest").clientWidth||600), rowH=22, H=rows.length*rowH+36, L=Math.min(210,W*0.42), R=40;
  const lim=Math.min(150, Math.max(20,...rows.map(r=>Math.abs(r.m)+r.h))*1.1), x=v=>L+(W-L-R)*(Math.max(-lim,Math.min(lim,v))+lim)/(2*lim);
  let s=`<svg viewBox="0 0 ${W} ${H}" width="100%" role="img" aria-label="paired relative differences">`;
  [-lim,-lim/2,0,lim/2,lim].forEach(v=>{ s+=`<line x1="${x(v)}" x2="${x(v)}" y1="4" y2="${H-26}" stroke="${css(v===0?"--muted":"--line")}"/><text x="${x(v)}" y="${H-12}" text-anchor="middle">${fmt(v,0)} %</text>`; });
  rows.forEach((r,i)=>{ const yy=10+i*rowH+rowH/2, col= r.m+r.h<0?css("--kp"): r.m-r.h>0?css("--hpa"):css("--muted");
    s+=`<text class="lab" x="${L-8}" y="${yy+4}" text-anchor="end">${esc(M[r.k].label)}</text>`;
    s+=`<line x1="${x(r.m-r.h)}" x2="${x(r.m+r.h)}" y1="${yy}" y2="${yy}" stroke="${col}" stroke-width="2"/><circle cx="${x(r.m)}" cy="${yy}" r="4" fill="${col}"><title>${esc(M[r.k].label)}: ${fmt(r.m,1)} % ± ${fmt(r.h,1)} (n=${r.n})</title></circle>`;
    s+=`<text x="${W-4}" y="${yy+4}" text-anchor="end">n=${r.n}</text>`; });
  $("#c-forest").innerHTML = s+`</svg><p class="note">Sign oriented so that left of zero always means KubePilot better. Orange: CI excludes zero in KubePilot's favour; blue: in HPA's favour; grey: inconclusive. Axis clipped at ±${fmt(lim,0)} %.</p>`;
}

function renderPaired(){
  const rows = C().paired.filter(r=>r.scenario==="ALL"&&r.n_pairs>0).map(r=>`<tr><td class="l">${esc(M[r.metric].label)}</td><td>${r.n_pairs}</td>
    <td>${fmt(r.hpa_mean)}</td><td>${fmt(r.kp_mean)}</td><td>${fmt(r.diff_mean)}</td><td>${r.diff_ci_lo!=null?`[${fmt(r.diff_ci_lo)}, ${fmt(r.diff_ci_hi)}]`:"—"}</td>
    <td>${r.wilcoxon_p!=null?fmt(r.wilcoxon_p,3):"—"}</td><td>${r.wilcoxon_p_holm!=null?`<span class="${r.wilcoxon_p_holm<0.05?"up":"flat"}">${fmt(r.wilcoxon_p_holm,3)}</span>`:"—"}</td></tr>`).join("");
  $("#t-paired").innerHTML = `<table><thead><tr><th class="l">Metric</th><th>Pairs</th><th>HPA</th><th>KP</th><th>Δ KP−HPA</th><th>95 % CI of Δ</th><th>p</th><th>p Holm</th></tr></thead><tbody>${rows}</tbody></table>
  <p class="note">p-values need ≥ 5 pairs; Holm controls the family-wise error across all listed metrics.</p>`;
}

function renderRepro(){
  const k=state.metric;
  if(camps.length<2){ $("#repro-title").hidden=true; $("#repro-grid").hidden=true; return; }
  $("#repro-title").hidden=false; $("#repro-grid").hidden=false;
  const scs=[...new Set(camps.flatMap(c=>DATA.campaigns[c].scenarios))];
  const rows = scs.flatMap(sc=>SYS.map(sys=>{ const cells=camps.map(c=>{ const r=DATA.campaigns[c].summary.find(x=>x.scenario===sc&&x.system===sys&&x.metric===k); return r&&r.n?`${fmt(r.mean)} <span class="flat">(n=${r.n})</span>`:"—"; });
    return `<tr><td class="l">${esc(SCN[sc]||sc)}</td><td style="color:var(${sys==="HPA"?"--hpa":"--kp"})">${sys}</td>${cells.map(c=>`<td>${c}</td>`).join("")}</tr>`; })).join("");
  $("#t-repro").innerHTML = `<table><thead><tr><th class="l">Scenario</th><th>System</th>${camps.map(c=>`<th>${esc(c)}</th>`).join("")}</tr></thead><tbody>${rows}</tbody></table>
  <p class="note">${esc(M[k].label)} (${esc(M[k].unit)}) per campaign. Campaigns share the seed (357), so pair p of a scenario replays the identical load schedule; agreement across campaigns indicates run-to-run reproducibility.</p>`;
}

function renderIntegrity(){
  const rows = C().trials.map(t=>`<tr><td class="l">${esc(t.file)}</td><td>${esc(SCN[t.scenario]||t.scenario)}</td><td>${t.pair}</td><td style="color:var(${t.system==="HPA"?"--hpa":"--kp"})">${t.system}</td>
    <td>${t.valid?'<span class="chip ok">VALID</span>':'<span class="chip bad">EXCLUDED</span>'}</td><td>${fmt(t.telemetry_coverage*100,0)} %</td><td>${t.total_requests}</td><td>${t.peak_replicas}</td>
    <td>${t.censored_events||0}</td><td>${t.kp_executor_verified||"—"}</td><td class="l">${esc(t.problems.join("; ")||"—")}</td></tr>`).join("");
  $("#t-int").innerHTML = `<table><thead><tr><th class="l">Raw file</th><th>Scenario</th><th>Pair</th><th>System</th><th>Status</th><th>CPU coverage</th><th>Requests</th><th>Peak pods</th><th>Censored events</th><th>KP executor verified</th><th class="l">Problems</th></tr></thead><tbody>${rows}</tbody></table>
  <p class="note">Checks: controller ownership (HPA present only in HPA trials), CPU telemetry coverage ≥ 80 %, ≥ 90 % of 1 s samples present, API connectivity, client requests recorded, and scaling events recomputed from raw samples match the stored summary.</p>`;
}

function render(){ initVars(); renderStats(); renderT86(); renderTimeline(); renderDist(); renderECDF(); renderForest(); renderPaired(); renderRepro(); renderIntegrity();
  $("#gen").textContent = `Generated by ${DATA.generated_by} from experimental_evaluation/raw/. Campaigns: ${camps.map(c=>`${c} (${DATA.campaigns[c].n_valid} valid trials, ${DATA.campaigns[c].n_complete_pairs} complete pairs)`).join(", ")}.`; }
let rt; window.addEventListener("resize",()=>{ clearTimeout(rt); rt=setTimeout(()=>{ plots.forEach(([u,el])=>u.setSize({width:el.clientWidth,height:230})); renderDist(); renderForest(); },150); });
window.matchMedia("(prefers-color-scheme: dark)").addEventListener("change", render);
render();
</script>
"""


def build(data_path: Path, out_path: Path) -> Path:
    data = data_path.read_text(encoding="utf-8")
    js = (VENDOR / "uPlot.iife.min.js").read_text(encoding="utf-8")
    cssx = (VENDOR / "uPlot.min.css").read_text(encoding="utf-8")
    html = (TEMPLATE.replace("/*__UPLOT_CSS__*/", cssx)
                    .replace("/*__UPLOT_JS__*/", js.replace("</script>", "<\\/script>"))
                    .replace("/*__DATA__*/", data.replace("</", "<\\/")))
    out_path.write_text("<!doctype html>\n<html lang=\"en\"><head>\n" + html.replace("</style>\n\n<header", "</style>\n</head><body>\n<header", 1) + "\n</body></html>\n", encoding="utf-8")
    return out_path


if __name__ == "__main__":
    print(build(OUTROOT / "dashboard_data.json", OUTROOT / "benchmark_dashboard.html"))
