/**
 * KubePilot product page interactions.
 * Self-contained: does not load dashboard.js polling. Reads live state from /api/status only.
 */
(() => {
  "use strict";
  const $ = (sel, root = document) => root.querySelector(sel);
  const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));
  const reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  /* ---------- Generic tabs (click + arrow keys) ---------- */
  function setupTabs({ tabs, panes, onChange, orientation = "horizontal" }) {
    let current = Math.max(0, tabs.findIndex(t => t.getAttribute("aria-selected") === "true"));
    function select(index, focus = false) {
      if (index < 0 || index >= tabs.length) return;
      current = index;
      tabs.forEach((t, i) => {
        const on = i === index;
        t.setAttribute("aria-selected", on ? "true" : "false");
        t.tabIndex = on ? 0 : -1;
      });
      panes.forEach((p, i) => p.classList.toggle("is-active", i === index));
      if (focus) tabs[index].focus();
      if (onChange) onChange(index);
    }
    tabs.forEach((tab, i) => {
      tab.addEventListener("click", () => select(i));
      tab.addEventListener("keydown", e => {
        const next = orientation === "vertical" ? "ArrowDown" : "ArrowRight";
        const prev = orientation === "vertical" ? "ArrowUp" : "ArrowLeft";
        if (e.key === next || (orientation === "vertical" && e.key === "ArrowRight")) { e.preventDefault(); select((i + 1) % tabs.length, true); }
        else if (e.key === prev || (orientation === "vertical" && e.key === "ArrowLeft")) { e.preventDefault(); select((i - 1 + tabs.length) % tabs.length, true); }
        else if (e.key === "Home") { e.preventDefault(); select(0, true); }
        else if (e.key === "End") { e.preventDefault(); select(tabs.length - 1, true); }
      });
    });
    return { select, get current() { return current; }, count: tabs.length };
  }

  /* ---------- Nav: scrolled state, mobile menu, active section ---------- */
  const nav = $("#pp-nav");
  const menuBtn = $("#pp-menu-btn");
  const onScroll = () => nav.classList.toggle("is-scrolled", window.scrollY > 8);
  window.addEventListener("scroll", onScroll, { passive: true });
  onScroll();

  menuBtn.addEventListener("click", () => {
    const open = !nav.classList.contains("is-open");
    nav.classList.toggle("is-open", open);
    menuBtn.setAttribute("aria-expanded", String(open));
    menuBtn.setAttribute("aria-label", open ? "Close menu" : "Open menu");
  });
  $$("#pp-nav-links a").forEach(a => a.addEventListener("click", () => {
    nav.classList.remove("is-open");
    menuBtn.setAttribute("aria-expanded", "false");
  }));

  const navLinks = $$("#pp-nav-links a");
  const sections = navLinks.map(a => $(a.getAttribute("href"))).filter(Boolean);
  if ("IntersectionObserver" in window) {
    const spy = new IntersectionObserver(entries => {
      entries.forEach(entry => {
        if (!entry.isIntersecting) return;
        navLinks.forEach(a => a.classList.toggle("is-active", a.getAttribute("href") === `#${entry.target.id}`));
      });
    }, { rootMargin: "-45% 0px -50% 0px" });
    sections.forEach(s => spy.observe(s));
  }

  $("#pp-to-top")?.addEventListener("click", e => { e.preventDefault(); window.scrollTo({ top: 0, behavior: reduceMotion ? "auto" : "smooth" }); });

  /* ---------- Scroll reveal ---------- */
  const reveals = $$(".pp-reveal");
  if ("IntersectionObserver" in window && !reduceMotion) {
    const io = new IntersectionObserver(entries => {
      entries.forEach(entry => {
        if (entry.isIntersecting) { entry.target.classList.add("is-visible"); io.unobserve(entry.target); }
      });
    }, { rootMargin: "0px 0px -8% 0px", threshold: 0.08 });
    reveals.forEach(el => io.observe(el));
  } else {
    reveals.forEach(el => el.classList.add("is-visible"));
  }

  /* ---------- Hero screenshot switcher ---------- */
  const shotTabs = $$(".pp-shot-tab");
  const shotImgs = $$(".pp-frame-view img");
  const frameUrl = $("#pp-frame-url");
  const frameOpen = $("#pp-frame-open");
  let shotTimer = null;
  const shots = setupTabs({
    tabs: shotTabs,
    panes: shotImgs,
    onChange: i => {
      const path = shotTabs[i].dataset.path;
      frameUrl.textContent = `kubepilot ${path.replace("/", "/ ")}`;
      frameOpen.href = path;
    },
  });
  function startShotRotation() {
    if (reduceMotion) return;
    stopShotRotation();
    shotTimer = setInterval(() => shots.select((shots.current + 1) % shots.count), 6000);
  }
  function stopShotRotation() { if (shotTimer) clearInterval(shotTimer); shotTimer = null; }
  shotTabs.forEach(t => t.addEventListener("click", stopShotRotation));
  $(".pp-showcase").addEventListener("mouseenter", stopShotRotation);
  startShotRotation();

  /* ---------- Features master/detail ---------- */
  setupTabs({
    tabs: $$(".pp-feature"),
    panes: $$(".pp-detail-pane"),
    orientation: "vertical",
    onChange: () => {
      // On single-column layouts, bring the detail into view after choosing a feature.
      const detail = $(".pp-feature-detail");
      if (window.innerWidth <= 900) detail.scrollIntoView({ behavior: reduceMotion ? "auto" : "smooth", block: "nearest" });
    },
  });

  /* ---------- Architecture flow ---------- */
  const stageTabs = $$(".pp-stage");
  const flowLabel = $("#pp-flow-label");
  const flowProgress = $("#pp-flow-progress");
  const playBtn = $("#pp-flow-play");
  let playTimer = null;
  const flow = setupTabs({
    tabs: stageTabs,
    panes: $$(".pp-flow-pane"),
    onChange: i => {
      stageTabs.forEach((t, j) => t.classList.toggle("is-done", j < i));
      flowLabel.textContent = `Stage ${i + 1} of ${stageTabs.length}`;
      if (flowProgress) flowProgress.style.width = `${(i / (stageTabs.length - 1)) * 100}%`;
    },
  });
  function stopPlay() {
    if (playTimer) clearInterval(playTimer);
    playTimer = null;
    playBtn.textContent = "▶ Play cycle";
    playBtn.setAttribute("aria-pressed", "false");
  }
  function startPlay() {
    if (flow.current === flow.count - 1) flow.select(0);
    playBtn.textContent = "❚❚ Pause";
    playBtn.setAttribute("aria-pressed", "true");
    playTimer = setInterval(() => {
      if (flow.current >= flow.count - 1) { stopPlay(); return; }
      flow.select(flow.current + 1);
    }, 2600);
  }
  playBtn.addEventListener("click", () => (playTimer ? stopPlay() : startPlay()));
  $("#pp-flow-prev").addEventListener("click", () => { stopPlay(); flow.select(Math.max(0, flow.current - 1)); });
  $("#pp-flow-next").addEventListener("click", () => { stopPlay(); flow.select(Math.min(flow.count - 1, flow.current + 1)); });
  stageTabs.forEach(t => t.addEventListener("click", stopPlay));
  flow.select(0);

  /* ---------- Application guide ---------- */
  const guideTabs = $$(".pp-guide-tab");
  const guide = setupTabs({
    tabs: guideTabs,
    panes: $$(".pp-guide-card"),
    onChange: i => guideTabs[i].scrollIntoView({ behavior: reduceMotion ? "auto" : "smooth", block: "nearest", inline: "nearest" }),
  });
  $$("[data-guide-go]").forEach(btn => btn.addEventListener("click", () => {
    guide.select(Number(btn.dataset.guideGo));
    const top = $("#guide").getBoundingClientRect().top + window.scrollY - 70;
    if (window.scrollY > top + 200) window.scrollTo({ top, behavior: reduceMotion ? "auto" : "smooth" });
  }));

  /* ---------- Getting started walkthrough ---------- */
  const STORE_KEY = "kubepilot.walkthrough.v1";
  const steps = $$(".pp-step");
  let done = new Set();
  try { done = new Set(JSON.parse(localStorage.getItem(STORE_KEY) || "[]")); } catch (_) { done = new Set(); }

  function persist() { try { localStorage.setItem(STORE_KEY, JSON.stringify([...done])); } catch (_) { /* storage unavailable */ } }
  function openStep(i) {
    steps.forEach((s, j) => {
      const on = j === i;
      s.classList.toggle("is-open", on);
      $(".pp-step-head", s).setAttribute("aria-expanded", String(on));
    });
  }
  function renderSteps() {
    steps.forEach((s, i) => {
      const isDone = done.has(i);
      s.classList.toggle("is-done", isDone);
      $(".pp-check", s).textContent = isDone ? "✓" : String(i + 1);
      const btn = $("[data-step-done]", s);
      btn.textContent = isDone ? "Mark as not done" : "Mark as done";
      btn.classList.toggle("pp-btn-primary", !isDone);
    });
    $("#pp-progress-text").textContent = `${done.size} of ${steps.length} done`;
    $("#pp-progress-fill").style.width = `${(done.size / steps.length) * 100}%`;
  }
  steps.forEach((s, i) => {
    $(".pp-step-head", s).addEventListener("click", () => openStep(s.classList.contains("is-open") ? -1 : i));
    $("[data-step-done]", s).addEventListener("click", () => {
      if (done.has(i)) { done.delete(i); }
      else {
        done.add(i);
        const next = steps.findIndex((_, j) => j > i && !done.has(j));
        if (next !== -1) openStep(next);
      }
      persist();
      renderSteps();
    });
  });
  $("#pp-reset-steps").addEventListener("click", () => { done.clear(); persist(); renderSteps(); openStep(0); });
  const firstOpen = steps.findIndex((_, j) => !done.has(j));
  openStep(firstOpen === -1 ? 0 : firstOpen);
  renderSteps();

  /* ---------- Copy buttons ---------- */
  $$("[data-copy]").forEach(btn => btn.addEventListener("click", async () => {
    const text = $(`#${btn.dataset.copy}`).innerText;
    try {
      await navigator.clipboard.writeText(text);
      btn.textContent = "Copied";
    } catch (_) {
      btn.textContent = "Select & copy";
    }
    setTimeout(() => { btn.textContent = "Copy"; }, 1600);
  }));

  /* ---------- Live status from this instance ---------- */
  function setLive(key, label, state) {
    const el = $(`#live-${key}`);
    const dot = $(`#live-${key}-dot`);
    if (el) el.textContent = label;
    if (dot) dot.className = `pp-dot ${state}`;
  }
  async function loadStatus() {
    try {
      const res = await fetch("/api/status", { headers: { Accept: "application/json" } });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const s = await res.json();
      const k8s = s.connectivity?.kubernetes?.connected;
      const prom = s.connectivity?.prometheus?.connected;
      setLive("k8s", k8s ? "connected" : "not connected", k8s ? "ok" : "off");
      setLive("prom", prom ? "online" : "offline", prom ? "ok" : "off");
      setLive("ctrl", s.controller_running ? "running" : "not detected", s.controller_running ? "ok" : "warn");
      let mode = "dry run";
      let modeState = "warn";
      if (s.shadow_mode) mode = "shadow";
      else if (!s.dry_run) { mode = "live"; modeState = "ok"; }
      setLive("mode", mode, modeState);
    } catch (_) {
      ["k8s", "prom", "ctrl", "mode"].forEach(k => setLive(k, "unavailable", ""));
    }
  }
  loadStatus();
  setInterval(() => { if (!document.hidden) loadStatus(); }, 15000);
})();
