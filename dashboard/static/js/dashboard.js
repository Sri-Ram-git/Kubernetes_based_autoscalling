/**
 * Kubernetes Auto-Scaling Framework - Review-Ready Dashboard Logic
 * Project ID: 357 | Alliance University, Bengaluru
 * Algorithm: PRAH (Priority-based Rule Arbitration with Hysteresis)
 */

let pollInterval = null;
let isFetching = false;
let currentLiveStatus = false;
let modalResolver = null;
let latestDecisionId = null;
let allHistoryRecords = [];
let allPolicies = [];
let latestReplayTrace = null;
let currentReplaySessionId = null;
let replayPlaying = false;
let apiErrorSeen = false;

function setApiError(message) {
  apiErrorSeen = true;
  const banner = document.getElementById("global-api-error");
  const text = document.getElementById("global-api-error-text");
  if (text) text.textContent = message;
  if (banner) banner.classList.remove("hidden");
}

function clearApiError() {
  const banner = document.getElementById("global-api-error");
  if (banner) banner.classList.add("hidden");
}

function showToast(message, kind = "error") {
  const region = document.getElementById("toast-region");
  if (!region) return;
  const toast = document.createElement("div");
  toast.className = `toast toast-${kind}`;
  toast.textContent = message;
  const close = document.createElement("button");
  close.type = "button";
  close.className = "toast-close";
  close.setAttribute("aria-label", "Dismiss notification");
  close.textContent = "\u2715";
  close.addEventListener("click", () => toast.remove());
  toast.appendChild(close);
  region.appendChild(toast);
  setTimeout(() => toast.remove(), kind === "error" ? 10000 : 5000);
}

// In-page replacement for window.confirm(). Resolves true only on explicit confirmation.
function showConfirm({ title, html, confirmLabel = "Proceed", confirmClass = "btn btn-primary" }) {
  const modal = document.getElementById("modal-confirm");
  if (!modal) return Promise.resolve(false);
  if (modalResolver) modalResolver(false);
  document.getElementById("modal-title").textContent = title;
  document.getElementById("modal-body-text").innerHTML = html;
  const confirmBtn = document.getElementById("modal-confirm-btn");
  confirmBtn.className = confirmClass;
  confirmBtn.textContent = confirmLabel;
  modal.classList.remove("hidden");
  confirmBtn.focus();
  return new Promise(resolve => { modalResolver = resolve; });
}

function settleModal(result) {
  document.getElementById("modal-confirm").classList.add("hidden");
  const resolve = modalResolver;
  modalResolver = null;
  if (resolve) resolve(result);
}

function closeModal() { settleModal(false); }

function executeModalAction() { settleModal(true); }

// fetch() wrapper: returns parsed JSON and throws with the backend's own error message.
async function apiRequest(url, { method = "GET", body } = {}) {
  const options = { method, headers: { "Accept": "application/json" } };
  if (body !== undefined) {
    options.headers["Content-Type"] = "application/json";
    options.body = JSON.stringify(body);
  }
  const res = await fetch(url, options);
  const data = await res.json().catch(() => null);
  if (!res.ok || !data || data.success === false) {
    const detail = data && (data.error || data.execution?.error || data.execution?.message);
    throw new Error(detail || `Backend returned HTTP ${res.status}`);
  }
  return data;
}

function setText(id, value) {
  const el = document.getElementById(id);
  if (el) el.textContent = value;
}

function setDot(id, state) {
  const el = document.getElementById(id);
  if (el) el.className = `status-dot ${state}`;
}

document.addEventListener("DOMContentLoaded", () => {
  fetchAllData();

  if (document.getElementById("replay-session-select")) {
    initReplayPage();
  }


  const policyBody = document.getElementById("policies-table-body");
  if (policyBody) policyBody.addEventListener("click", onPolicyTableClick);

  document.addEventListener("keydown", event => {
    if (event.key !== "Escape") return;
    if (modalResolver) closeModal();
    closeDecisionTraceModal();
  });
  document.querySelectorAll(".modal-overlay").forEach(overlay => {
    overlay.addEventListener("click", event => {
      if (event.target !== overlay) return;
      if (overlay.id === "modal-confirm") closeModal();
      else closeDecisionTraceModal();
    });
  });

  // Poll every 3 seconds
  startPolling();

  // Pause polling when browser tab is hidden to prevent resource thrashing
  document.addEventListener("visibilitychange", () => {
    if (document.hidden) {
      stopPolling();
    } else {
      fetchAllData();
      startPolling();
    }
  });
});

function startPolling() {
  if (pollInterval) clearInterval(pollInterval);
  pollInterval = setInterval(fetchAllData, 3000);
}

function stopPolling() {
  if (pollInterval) {
    clearInterval(pollInterval);
    pollInterval = null;
  }
}

async function triggerManualRefresh() {
  const btn = document.getElementById("btn-manual-refresh");
  if (btn) btn.classList.add("spinning");
  await fetchAllData();
  if (btn) btn.classList.remove("spinning");
}

async function fetchAllData() {
  if (isFetching) return;
  isFetching = true;
  apiErrorSeen = false;

  try {
    await Promise.all([
      fetchStatus(),
      fetchMetrics(),
      fetchDecisions(),
      fetchPolicies(),
      fetchHistory(),
    ]);

    if (!apiErrorSeen) clearApiError();

    // Update refresh timestamp
    const now = new Date();
    const timeStr = now.toLocaleTimeString();
    const refreshEl = document.getElementById("last-refresh-time");
    if (refreshEl) refreshEl.textContent = `Refreshed: ${timeStr}`;

  } catch (err) {
    console.error("Dashboard synchronization error:", err);
    setApiError(`Unable to refresh dashboard data: ${err.message}`);
  } finally {
    isFetching = false;
  }
}

async function fetchStatus() {
  try {
    const res = await fetch("/api/status");
    if (!res.ok) {
      setApiError(`System status request failed (HTTP ${res.status}).`);
      return;
    }
    const data = await res.json();
    const targetContext = document.getElementById("target-context");
    if (targetContext) targetContext.textContent = `${data.target.namespace} / ${data.target.deployment}`;

    // 1. K8s pill
    const k8sPill = document.getElementById("badge-k8s");
    const k8sText = document.getElementById("k8s-status-text");
    const k8sSource = document.getElementById("k8s-source-tag");

    if (data.connectivity.kubernetes.connected) {
      k8sPill.className = "status-pill pill-success";
      k8sText.textContent = "Connected";
      if (k8sSource) k8sSource.textContent = "Source: Kubernetes API (Live)";
      const clusterStatus = document.getElementById("cluster-status-value");
      if (clusterStatus) clusterStatus.textContent = "Connected";
    } else {
      k8sPill.className = "status-pill pill-danger";
      k8sText.textContent = "Offline";
      if (k8sSource) k8sSource.textContent = "Source: Offline (Local Mode)";
      const clusterStatus = document.getElementById("cluster-status-value");
      if (clusterStatus) clusterStatus.textContent = "Offline";
    }
    const healthK8s = document.getElementById("health-k8s-detail");
    if (healthK8s) healthK8s.textContent = data.connectivity.kubernetes.connected ? "Connected" : `Unavailable — ${data.connectivity.kubernetes.message || "connection failed"}`;

    // 2. Prometheus pill
    const promPill = document.getElementById("badge-prom");
    const promText = document.getElementById("prom-status-text");
    const promEndpoint = document.getElementById("telemetry-endpoint-tag");
    const dotTargets = document.getElementById("dot-targets");

    if (data.connectivity.prometheus.connected) {
      promPill.className = "status-pill pill-success";
      promText.textContent = "Online";
      if (promEndpoint) promEndpoint.textContent = data.connectivity.prometheus.url || "http://localhost:9090";
    } else {
      promPill.className = "status-pill pill-danger";
      promText.textContent = "Offline";
      if (promEndpoint) promEndpoint.textContent = "Endpoint Unreachable";
    }

    const k8sUp = data.connectivity.kubernetes.connected;
    const promUp = data.connectivity.prometheus.connected;
    ["dot-k8s", "strip-dot-k8s", "overview-dot-k8s"].forEach(id => setDot(id, k8sUp ? "success" : "danger"));
    ["dot-prom", "strip-dot-prom"].forEach(id => setDot(id, promUp ? "success" : "danger"));
    setText("cluster-status-note", data.connectivity.kubernetes.message || "");
    setText("telemetry-staleness-limit", `Staleness Threshold: ${data.staleness_threshold_seconds}s`);

    // Autonomous controller heartbeat (published by the controller process itself)
    const auto = data.controller;
    let controllerText = "Not detected";
    let controllerState = "warning";
    if (auto) {
      const autoMode = auto.shadow_mode ? "SHADOW" : (auto.enable_live_execution && !auto.dry_run ? "LIVE" : "DRY RUN");
      controllerText = auto.running
        ? `Running \u00b7 ${autoMode} \u00b7 ${Math.round(auto.age_seconds)}s ago`
        : `Stopped \u00b7 last seen ${Math.round(auto.age_seconds)}s ago`;
      controllerState = auto.running ? "success" : "danger";
    }
    ["controller-status-text", "health-controller-detail"].forEach(id => setText(id, controllerText));
    ["strip-dot-controller", "dot-controller", "env-dot"].forEach(id => setDot(id, controllerState));
    setText("env-label", auto && auto.running ? "Controller online" : "Controller not detected");

    const scaleInput = document.getElementById("manual-target-replicas");
    if (scaleInput) {
      scaleInput.min = data.guardrails.min_replicas;
      scaleInput.max = data.guardrails.max_replicas;
    }

    const healthProm = document.getElementById("health-prom-detail");
    if (healthProm) healthProm.textContent = data.connectivity.prometheus.connected ? `Online — Reachable at ${data.connectivity.prometheus.url || "http://localhost:9090"}` : `Unavailable — ${data.connectivity.prometheus.message || "connection failed"}`;
    
    const healthTargets = document.getElementById("health-targets-detail");
    if (healthTargets) {
      const healthy = data.connectivity.prometheus.healthy_targets || 0;
      const total = data.connectivity.prometheus.total_targets || 0;
      healthTargets.textContent = `${healthy} of ${total} scrape targets UP`;
      if (dotTargets) dotTargets.className = `status-dot ${healthy > 0 ? 'success' : (total > 0 ? 'danger' : 'warning')}`;
    }

    const healthLastCheck = document.getElementById("health-last-check");
    if (healthLastCheck) healthLastCheck.textContent = `Last diagnostics check: ${new Date().toLocaleTimeString()}`;

    const healthMode = document.getElementById("health-mode-detail");
    if (healthMode) healthMode.textContent = data.mode;

    // 3. Operational mode pill
    const modePill = document.getElementById("badge-mode");
    const modeText = document.getElementById("mode-status-text");
    const btnToggle = document.getElementById("btn-toggle-live");
    currentLiveStatus = data.enable_live_execution;

    if (data.enable_live_execution && !data.dry_run) {
      modePill.className = "status-pill pill-live";
      modeText.textContent = "LIVE EXECUTION";
      if (btnToggle) { btnToggle.textContent = "Disable live execution (switch to dry-run)"; btnToggle.className = "btn btn-secondary"; }
    } else {
      modePill.className = "status-pill pill-dry-run";
      modeText.textContent = "DRY RUN (Preview)";
      if (btnToggle) { btnToggle.textContent = "Enable live execution (caution)"; btnToggle.className = "btn btn-warning"; }
    }

    // 4. Global Simulation Banner
    const banner = document.getElementById("global-mode-banner");
    if (banner) {
      if (data.simulation_mode) {
        banner.classList.remove("hidden");
      } else {
        banner.classList.add("hidden");
      }
    }

    // 5. Workload stats
    const desiredEl = document.getElementById("stat-desired-replicas");
    const currentEl = document.getElementById("stat-current-replicas");
    const readyEl = document.getElementById("stat-ready-replicas");
    const unavailableEl = document.getElementById("stat-unavail-replicas");
    if (desiredEl) desiredEl.textContent = data.connectivity.kubernetes.connected && data.target.desired_replicas != null ? data.target.desired_replicas : "Unavailable";
    if (currentEl) currentEl.textContent = data.connectivity.kubernetes.connected && data.target.current_replicas != null ? data.target.current_replicas : "Unavailable";
    if (readyEl) readyEl.textContent = data.connectivity.kubernetes.connected && data.target.ready_replicas != null ? data.target.ready_replicas : "Unavailable";
    if (unavailableEl) unavailableEl.textContent = data.connectivity.kubernetes.connected && data.target.desired_replicas != null && data.target.ready_replicas != null ? Math.max(0, data.target.desired_replicas - data.target.ready_replicas) : "Unknown";
    const healthStatus = document.getElementById("health-status-value");
    if (healthStatus) healthStatus.textContent = data.connectivity.kubernetes.connected && data.target.ready_replicas != null ? `${data.target.ready_replicas} ready` : "Unavailable";
    const boundsEl = document.getElementById("stat-bounds");
    const workloadMsg = document.getElementById("workload-msg");
    const workloadTag = document.getElementById("workload-tag");
    if (boundsEl) boundsEl.textContent = `${data.guardrails.min_replicas} – ${data.guardrails.max_replicas}`;
    if (workloadMsg) workloadMsg.textContent = data.target.status_message || "";
    if (workloadTag) workloadTag.textContent = `${data.target.namespace} / ${data.target.deployment}`;

    // 6. Pod list inspection
    const podBody = document.getElementById("pod-table-body");
    if (!podBody) return;
    const podBadge = document.getElementById("pod-count-badge");
    const pods = data.target.pods || [];

    if (podBadge) podBadge.textContent = `${pods.length} pod(s)`;

    if (pods.length === 0) {
      podBody.innerHTML = `<tr><td colspan="5" class="empty-state">${data.connectivity.kubernetes.connected ? 'No active pods found matching selector app=' + data.target.deployment : 'Cluster offline. Pod inspection suspended.'}</td></tr>`;
    } else {
      podBody.innerHTML = pods.map(p => `
        <tr>
          <td class="font-mono"><small>${escapeHtml(p.name)}</small></td>
          <td><span class="badge ${p.phase === 'Running' ? 'badge-accent' : ''}">${escapeHtml(p.phase)}</span></td>
          <td><span class="${p.ready ? 'text-success' : 'text-danger'} font-mono">${p.ready ? '&#10003; Ready' : '&#10007; Not Ready'}</span></td>
          <td class="font-mono">${p.restarts}</td>
          <td><small class="font-mono">${escapeHtml(p.node || 'unassigned')}</small></td>
        </tr>
      `).join("");
    }

  } catch (e) {
    console.error("fetchStatus error:", e);
    setApiError(`System status unavailable: ${e.message}`);
  }
}

async function fetchMetrics() {
  try {
    const res = await fetch("/api/metrics");
    if (!res.ok) {
      setApiError(`Telemetry request failed (HTTP ${res.status}).`);
      return;
    }
    const data = await res.json();
    const metrics = data.metrics || {};
    if (!document.getElementById("val-cpu")) return;

    const sourceBadge = document.getElementById("telemetry-source-badge");
    if (sourceBadge) {
      sourceBadge.textContent = data.source;
      if (data.source === "SIMULATED") {
        sourceBadge.className = "badge badge-accent";
      } else {
        sourceBadge.className = "badge";
      }
    }

    // CPU
    updateMetricCard("cpu", metrics["cpu_utilization_percent"], "%", 100);
    // Memory
    updateMetricCard("mem", metrics["memory_utilization_percent"], "%", 100);
    // RPS
    updateMetricCard("rps", metrics["http_requests_per_second"], "req/s", 200);

    // Scrape Targets Table Rendering
    const targetsBody = document.getElementById("targets-table-body");
    const targetsBadge = document.getElementById("targets-count-badge");
    const targetsSummary = data.targets_summary || {};
    const targets = targetsSummary.targets || [];

    if (targetsBadge) {
      if (targetsSummary.reachable) {
        targetsBadge.textContent = `${targetsSummary.healthy_targets}/${targetsSummary.total_targets} Targets UP`;
        targetsBadge.className = targetsSummary.healthy_targets > 0 ? "badge badge-accent" : "badge";
      } else {
        targetsBadge.textContent = "Prometheus unreachable";
        targetsBadge.className = "badge";
      }
    }

    if (targetsBody) {
      if (!targetsSummary.reachable) {
        targetsBody.innerHTML = `<tr><td colspan="5" class="empty-state">Prometheus unreachable (${escapeHtml(targetsSummary.error || "Connection failed")})</td></tr>`;
      } else if (targets.length === 0) {
        targetsBody.innerHTML = `<tr><td colspan="5" class="empty-state">No scrape targets configured in Prometheus</td></tr>`;
      } else {
        targetsBody.innerHTML = targets.map(t => {
          const isUp = t.health === "up";
          const lastTime = t.last_scrape ? t.last_scrape.split(".")[0].replace("T", " ") : "Never";
          return `
            <tr>
              <td><strong>${escapeHtml(t.job)}</strong></td>
              <td class="font-mono"><small>${escapeHtml(t.scrape_url || t.instance)}</small></td>
              <td><span class="badge ${isUp ? 'badge-accent' : ''}">${isUp ? '● UP' : '○ ' + escapeHtml(t.health.toUpperCase())}</span></td>
              <td class="font-mono"><small>${escapeHtml(lastTime)}</small></td>
              <td><small class="${isUp ? 'text-success' : 'text-danger'}">${escapeHtml(t.last_error || 'Healthy (Scraping successful)')}</small></td>
            </tr>
          `;
        }).join("");
      }
    }

    // Warning banner check
    const warningBox = document.getElementById("telemetry-warning");
    const warningText = document.getElementById("telemetry-warning-text");
    const freshnessMsg = document.getElementById("telemetry-freshness-msg");

    const degraded = Object.entries(metrics).filter(([_, m]) => m.status === "MISSING" || m.status === "STALE" || m.status === "ERROR" || m.status === "UNAVAILABLE" || m.status === "INVALID");

    if (degraded.length > 0) {
      if (warningBox) warningBox.classList.remove("hidden");
      if (warningText) warningText.textContent = `Telemetry degraded: ${degraded.map(([k, m]) => `${k} [${m.status}]`).join(", ")}. Safe fallback HOLD triggered.`;
      if (freshnessMsg) freshnessMsg.textContent = "Telemetry status degraded. Autoscaler fallback is holding replica counts.";
    } else {
      if (warningBox) warningBox.classList.add("hidden");
      if (freshnessMsg) {
        if (data.source === "SIMULATED") {
          freshnessMsg.textContent = "Telemetry Source: Injected simulation dataset (deterministic testing).";
        } else {
          freshnessMsg.textContent = "Telemetry Source: Verified real-time Prometheus HTTP scrape vector.";
        }
      }
    }

  } catch (e) {
    console.error("fetchMetrics error:", e);
    setApiError(`Telemetry unavailable: ${e.message}`);
  }
}

function updateMetricCard(prefix, metricObj, defaultUnit, scaleMax) {
  const numEl = document.getElementById(`val-${prefix}`);
  const fillEl = document.getElementById(`fill-${prefix}`);
  const statusEl = document.getElementById(`status-${prefix}`);
  const freshnessEl = document.getElementById(`freshness-${prefix}`);
  const unitEl = document.getElementById(`unit-${prefix}`);

  const queryEl = document.getElementById(`query-${prefix}`);
  if (queryEl) {
    queryEl.title = metricObj && metricObj.query ? metricObj.query : "No query recorded";
  }

  const unit = (metricObj && metricObj.unit) ? metricObj.unit : defaultUnit;
  if (unitEl) unitEl.textContent = unit;

  if (!metricObj || metricObj.value === null || metricObj.value === undefined) {
    if (numEl) {
      numEl.textContent = "Unavailable";
      numEl.style.fontSize = "1.05rem";
    }
    if (fillEl) fillEl.style.width = "0%";
    if (statusEl) {
      statusEl.textContent = metricObj ? metricObj.status : "MISSING";
      statusEl.className = "metric-status-tag missing";
    }
    if (freshnessEl) {
      freshnessEl.textContent = metricObj && metricObj.error_message ? metricObj.error_message : "Telemetry unavailable";
    }
    return;
  }

  const val = metricObj.value;
  if (numEl) {
    numEl.style.fontSize = "1.6rem";
    numEl.textContent = unitEl ? val.toFixed(1) : `${val.toFixed(1)} ${unit}`;
  }

  const pct = Math.min(100, Math.max(0, (val / scaleMax) * 100));
  if (fillEl) fillEl.style.width = `${pct}%`;

  if (statusEl) {
    statusEl.textContent = metricObj.status;
    if (metricObj.status === "VALID") {
      statusEl.className = "metric-status-tag";
    } else if (metricObj.status === "SIMULATED") {
      statusEl.className = "metric-status-tag simulated";
    } else if (metricObj.status === "STALE") {
      statusEl.className = "metric-status-tag stale";
    } else {
      statusEl.className = "metric-status-tag missing";
    }
  }

  if (freshnessEl) {
    const age = metricObj.freshness_seconds != null ? `${metricObj.freshness_seconds.toFixed(1)}s` : (metricObj.age_seconds != null ? `${metricObj.age_seconds.toFixed(1)}s` : '--');
    freshnessEl.textContent = `Sample age: ${age} · Source: ${metricObj.source || 'prometheus'}`;
  }
}

async function refreshTelemetryManual() {
  const btn = document.getElementById("btn-refresh-telemetry");
  if (btn) {
    btn.disabled = true;
    btn.textContent = "Querying Prometheus...";
  }
  try {
    await apiRequest("/api/telemetry/refresh", { method: "POST" });
    await fetchAllData();
    showToast("Telemetry re-queried.", "success");
  } catch (e) {
    showToast(`Telemetry refresh failed: ${e.message}`);
    console.error("Telemetry refresh error:", e);
  } finally {
    if (btn) {
      btn.disabled = false;
      btn.textContent = "↻ Query Prometheus";
    }
  }
}

async function fetchDecisions() {
  try {
    const res = await fetch("/api/decisions");
    if (!res.ok) {
      setApiError(`Decision trace request failed (HTTP ${res.status}).`);
      return;
    }
    const data = await res.json();
    const d = data.decision;
    const g = data.guardrail;

    latestDecisionId = data.decision_id || null;

    if (!document.getElementById("decision-action-badge")) return;

    const actionBadge = document.getElementById("decision-action-badge");
    const cooldownPill = document.getElementById("cooldown-indicator");

    if (!d) {
      actionBadge.textContent = "IDLE";
      actionBadge.className = "action-badge badge-hold";
      setText("decision-explanation", "No cycle recorded yet. Start the controller or run an evaluation.");
      return;
    }

    const originLabel = data.origin === "AUTONOMOUS_CONTROLLER"
      ? (data.controller_running ? "Autonomous controller" : "Autonomous controller (stopped)")
      : "Evaluation run from this dashboard";
    const when = data.timestamp ? ` \u00b7 ${data.timestamp.substring(11, 19)} UTC` : "";
    setText("decision-origin", `${originLabel}${when}`);

    if (d.cooldown_active) {
      actionBadge.textContent = `BLOCKED BY COOLDOWN (${d.cooldown_remaining_seconds ? d.cooldown_remaining_seconds.toFixed(0) + 's' : 'ACTIVE'})`;
      actionBadge.className = "action-badge badge-warning";
    } else if (g && g.action === "REJECTED") {
      actionBadge.textContent = "GUARDRAIL REJECTED";
      actionBadge.className = "action-badge badge-danger";
    } else if (d.action === "HOLD" && !d.selected_policy_id) {
      actionBadge.textContent = "NO POLICY MATCHED";
      actionBadge.className = "action-badge badge-hold";
    } else if (d.action === "SCALE_OUT") {
      actionBadge.textContent = "SCALE_OUT";
      actionBadge.className = "action-badge badge-scale-out";
    } else if (d.action === "SCALE_IN") {
      actionBadge.textContent = "SCALE_IN";
      actionBadge.className = "action-badge badge-scale-in";
    } else {
      actionBadge.textContent = d.action || "HOLD";
      actionBadge.className = "action-badge badge-hold";
    }

    if (d.cooldown_active) {
      cooldownPill.textContent = `Cooldown: ${d.cooldown_remaining_seconds.toFixed(1)}s remaining`;
      cooldownPill.className = "cooldown-pill active";
    } else {
      cooldownPill.textContent = "Cooldown: Inactive";
      cooldownPill.className = "cooldown-pill";
    }

    document.getElementById("decision-policy").textContent = d.selected_policy_name || "NO POLICY MATCHED";
    document.getElementById("decision-priority").textContent = d.priority || 0;
    document.getElementById("decision-delta").textContent = d.proposed_replica_delta >= 0 ? `+${d.proposed_replica_delta}` : `${d.proposed_replica_delta}`;
    document.getElementById("decision-target").textContent = d.target_replicas;
    document.getElementById("decision-explanation").textContent = d.explanation;

    const guardrailText = document.getElementById("guardrail-status-text");
    if (g) {
      if (g.action === "EXECUTE") {
        guardrailText.textContent = `Approved (Target: ${g.authorized_target_replicas})`;
        guardrailText.style.color = "var(--color-success)";
      } else if (g.action === "REJECTED") {
        guardrailText.textContent = `Rejected: ${g.rejection_reason || 'Boundary exceeded'}`;
        guardrailText.style.color = "var(--color-danger)";
      } else {
        guardrailText.textContent = `HOLD: ${g.authorization_note || 'Maintained'}`;
        guardrailText.style.color = "var(--text-muted)";
      }
    }

    renderDecisionTimeline(d, g, data.execution);

    // Populate proposals / evaluated policies table with rich arbitration reasons
    const proposalsBody = document.getElementById("proposals-table-body");
    const evaluated = d.evaluated_policies && d.evaluated_policies.length > 0
      ? withRejections(d.evaluated_policies, d.rejected_policies) : null;
    const proposals = d.competing_proposals || [];

    if (evaluated && evaluated.length > 0) {
      proposalsBody.innerHTML = evaluated.map(p => {
        const isSelected = (d.selected_policy_id && (p.policy_id === d.selected_policy_id || p.name === d.selected_policy_name));
        let reasonNote = '';
        if (isSelected) {
          reasonNote = '<span class="badge badge-success">SELECTED</span>';
        } else if (p.rejection_code) {
          reasonNote = `<span class="badge badge-warning" style="margin-right: 4px;">${escapeHtml(p.rejection_code)}</span> <small>${escapeHtml(p.rejection_reason || '')}</small>`;
        } else if (p.matched) {
          reasonNote = '<small class="text-muted">Eligible rule superseded</small>';
        } else {
          reasonNote = `<small class="text-muted">${escapeHtml(p.rejection_reason || p.reason || 'Condition not breached')}</small>`;
        }
        return `
          <tr class="${isSelected ? 'selected-policy-row' : ''}">
            <td><span class="badge font-mono">${p.priority ?? '--'}</span></td>
            <td><strong>${escapeHtml(p.policy_name || p.name || p.policy_id || '')}</strong></td>
            <td><span class="font-mono ${p.action === 'SCALE_OUT' ? 'highlight' : ''}">${p.action || '--'}</span></td>
            <td class="font-mono">${p.replica_delta >= 0 ? '+' : ''}${p.replica_delta ?? '--'}</td>
            <td class="font-mono">${p.observed_value !== null && p.observed_value !== undefined ? Number(p.observed_value).toFixed(1) : '--'}</td>
            <td class="font-mono">${p.threshold !== null && p.threshold !== undefined ? p.threshold : (p.condition_threshold ?? '--')}</td>
            <td>${reasonNote}</td>
          </tr>
        `;
      }).join("");
    } else if (proposals.length > 0) {
      proposalsBody.innerHTML = proposals.map(p => `
        <tr>
          <td><span class="badge font-mono">${p.priority}</span></td>
          <td><strong>${escapeHtml(p.policy_name)}</strong></td>
          <td><span class="font-mono ${p.action === 'SCALE_OUT' ? 'highlight' : ''}">${p.action}</span></td>
          <td class="font-mono">${p.replica_delta >= 0 ? '+' : ''}${p.replica_delta}</td>
          <td class="font-mono">${p.observed_value !== null && p.observed_value !== undefined ? Number(p.observed_value).toFixed(1) : '--'}</td>
          <td class="font-mono">${p.threshold !== null && p.threshold !== undefined ? p.threshold : '--'}</td>
          <td><small>${escapeHtml(p.reason || '')}</small></td>
        </tr>
      `).join("");
    } else {
      proposalsBody.innerHTML = `<tr><td colspan="7" class="empty-state">NO POLICY MATCHED — Workload operating within nominal parameters.</td></tr>`;
    }

  } catch (e) {
    console.error("fetchDecisions error:", e);
    setApiError(`Decision engine unavailable: ${e.message}`);
  }
}

async function fetchPolicies() {
  try {
    const res = await fetch("/api/policies");
    if (!res.ok) {
      setApiError(`Policy request failed (HTTP ${res.status}).`);
      return;
    }
    const data = await res.json();
    const policies = data.policies || [];
    allPolicies = policies;
    const evaluations = data.evaluations || [];
    const policyCount = document.getElementById("health-policy-count");
    if (policyCount) policyCount.textContent = `${policies.filter(p => p.enabled !== false).length} active rules`;
    if (!document.getElementById("policies-table-body")) return;
    const fileLabel = document.getElementById("policy-file-label");
    if (fileLabel) fileLabel.textContent = data.policy_file || "";

    const tbody = document.getElementById("policies-table-body");
    if (policies.length === 0) {
      tbody.innerHTML = `<tr><td colspan="10" class="empty-state">No policies found.</td></tr>`;
      return;
    }

    const evalMap = {};
    evaluations.forEach(e => { evalMap[e.policy_id] = e; });

    tbody.innerHTML = policies.map(p => {
      const ev = evalMap[p.id];
      let statusHtml = '<small class="text-muted">Awaiting cycle</small>';
      if (ev) {
        if (ev.matched) {
          statusHtml = `<span class="policy-status policy-status-match">&#10003; MATCHED</span><br><small title="${escapeHtml(ev.reason)}">${escapeHtml(ev.reason)}</small>`;
        } else if (!ev.evaluable) {
          statusHtml = `<span class="policy-status policy-status-warning">&#9888; UNEVALUABLE</span><br><small title="${escapeHtml(ev.reason)}">${escapeHtml(ev.reason)}</small>`;
        } else {
          statusHtml = `<span class="policy-status policy-status-muted">NOT BREACHED</span><br><small class="text-muted" title="${escapeHtml(ev.reason)}">${escapeHtml(ev.reason)}</small>`;
        }
      }

       return `
        <tr>
          <td class="font-mono"><small>${escapeHtml(p.id)}</small></td>
          <td><strong>${escapeHtml(p.name)}</strong></td>
          <td><span class="badge">${p.priority}</span></td>
          <td><small class="font-mono">${escapeHtml(p.metric)}</small></td>
          <td><span class="policy-condition"><span class="operator font-mono">${escapeHtml(p.operator || p.operator_str || "")}</span> <span class="font-mono">${escapeHtml(String(p.threshold))}</span></span></td>
          <td><span class="font-mono ${p.action === 'SCALE_OUT' ? 'text-success' : (p.action === 'SCALE_IN' ? 'text-danger' : '')}">${p.action}</span></td>
          <td class="font-mono">${p.replica_delta >= 0 ? '+' : ''}${p.replica_delta}</td>
          <td>${p.cooldown_seconds}s</td>
          <td>${statusHtml}</td>
          <td class="policy-actions">
            <button class="btn btn-sm btn-quiet" type="button" data-policy-action="edit" data-policy-id="${escapeHtml(p.id)}">Edit</button>
            <button class="btn btn-sm ${p.enabled ? "btn-warning" : "btn-secondary"}" type="button" data-policy-action="toggle" data-policy-id="${escapeHtml(p.id)}">${p.enabled ? "Disable" : "Enable"}</button>
            <button class="btn btn-sm btn-danger" type="button" data-policy-action="delete" data-policy-id="${escapeHtml(p.id)}">Delete</button>
          </td>
        </tr>
      `;
    }).join("");
  } catch (e) {
    console.error("fetchPolicies error:", e);
    setApiError(`Policy configuration unavailable: ${e.message}`);
  }
}

function onPolicyTableClick(event) {
  const button = event.target.closest("button[data-policy-action]");
  if (!button) return;
  const policy = allPolicies.find(p => p.id === button.dataset.policyId);
  if (!policy) return;
  if (button.dataset.policyAction === "edit") editPolicy(policy);
  else if (button.dataset.policyAction === "toggle") togglePolicy(policy.id, !policy.enabled);
  else confirmDeletePolicy(policy.id, policy.name);
}

// The controller records rejection codes separately; attach them to each evaluated rule.
function withRejections(evaluated, rejected) {
  const byId = {};
  (rejected || []).forEach(r => { byId[r.policy_id] = r; });
  return (evaluated || []).map(p => {
    const r = byId[p.policy_id];
    return {
      ...p,
      rejection_code: r ? (r.rejection_reason_code || r.rejection_code) : p.rejection_code,
      rejection_reason: r ? r.rejection_reason : p.rejection_reason,
    };
  });
}

function renderDecisionTimeline(d, g, execution) {
  const metrics = Object.values(d.telemetry_snapshot || d.telemetry_summary || {});
  setText("timeline-step-telemetry", metrics.length
    ? `${metrics.filter(m => m !== null && (typeof m !== "object" || (m.value != null && m.is_usable !== false))).length} of ${metrics.length} metrics usable (${d.telemetry_validity || "status unknown"}).`
    : "No telemetry recorded for this cycle.");
  const evaluated = d.evaluated_policies || [];
  setText("timeline-step-policies", `${evaluated.length} rules evaluated, ${evaluated.filter(p => p.matched).length} matched.`);
  let verification = "No execution recorded.";
  if (execution) {
    if (execution.action_type === "HOLD") verification = "No replica change requested.";
    else if (execution.dry_run) verification = "Dry run: nothing was changed in the cluster.";
    else if (execution.success) verification = `Verified: ${execution.confirmed_replicas} replicas.`;
    else verification = execution.message || execution.error || "Execution failed.";
  }
  setText("timeline-step-verification", verification);
}

function editPolicy(policy) {
  document.getElementById("policy-edit-id").value = policy.id;
  document.getElementById("policy-id").value = policy.id;
  document.getElementById("policy-id").disabled = true;
  document.getElementById("policy-name").value = policy.name || "";
  document.getElementById("policy-metric").value = policy.metric;
  document.getElementById("policy-operator").value = policy.operator || policy.operator_str || ">";
  document.getElementById("policy-threshold").value = policy.threshold;
  document.getElementById("policy-priority").value = policy.priority;
  document.getElementById("policy-action").value = policy.action;
  document.getElementById("policy-delta").value = policy.replica_delta;
  document.getElementById("policy-duration").value = policy.duration_seconds;
  document.getElementById("policy-cooldown").value = policy.cooldown_seconds;
  document.getElementById("policy-description").value = policy.description || "";
  document.getElementById("policy-enabled").checked = policy.enabled !== false;
  document.getElementById("policy-save-btn").textContent = "Save policy";
  const deleteBtn = document.getElementById("policy-delete-btn");
  if (deleteBtn) deleteBtn.classList.remove("hidden");
  document.getElementById("policy-editor").scrollIntoView({ behavior: "smooth", block: "center" });
}

function resetPolicyEditor(clearStatus = true) {
  const form = document.getElementById("policy-editor");
  if (!form) return;
  form.reset();
  document.getElementById("policy-edit-id").value = "";
  document.getElementById("policy-id").disabled = false;
  document.getElementById("policy-save-btn").textContent = "Create policy";
  const deleteBtn = document.getElementById("policy-delete-btn");
  if (deleteBtn) deleteBtn.classList.add("hidden");
  if (clearStatus) {
    const statusEl = document.getElementById("policy-editor-status");
    if (statusEl) statusEl.textContent = "";
  }
}

function onFormDeletePolicy() {
  const editId = document.getElementById("policy-edit-id").value;
  const name = document.getElementById("policy-name").value;
  if (editId) {
    confirmDeletePolicy(editId, name || editId);
  }
}

async function confirmDeletePolicy(policyId, policyName) {
  const confirmed = await showConfirm({
    title: "Confirm policy deletion",
    html: `Delete policy <strong>${escapeHtml(policyId)}</strong> (${escapeHtml(policyName)})?<br><br>
      This permanently removes the rule from active evaluation and updates the policy configuration on disk.`,
    confirmLabel: "Delete policy",
    confirmClass: "btn btn-danger",
  });
  if (confirmed) await deletePolicy(policyId);
}

async function deletePolicy(policyId) {
  const statusEl = document.getElementById("policy-editor-status");
  try {
    await apiRequest(`/api/policies/${encodeURIComponent(policyId)}`, { method: "DELETE" });
    const editIdInput = document.getElementById("policy-edit-id");
    if (editIdInput && editIdInput.value === policyId) resetPolicyEditor(false);
    if (statusEl) {
      statusEl.textContent = `Confirmed deleted: ${policyId}.`;
      statusEl.className = "control-note text-success";
    }
    showToast(`Policy ${policyId} deleted.`, "success");
    await fetchAllData();
  } catch (e) {
    showToast(`Deletion rejected: ${e.message}`);
    if (statusEl) {
      statusEl.textContent = `Deletion failed: ${e.message}`;
      statusEl.className = "control-note text-danger";
    }
  }
}

function policyPayload() {
  return {
    id: document.getElementById("policy-id").value.trim(),
    name: document.getElementById("policy-name").value.trim(),
    description: document.getElementById("policy-description").value.trim(),
    metric: document.getElementById("policy-metric").value,
    operator: document.getElementById("policy-operator").value,
    threshold: Number(document.getElementById("policy-threshold").value),
    priority: Number(document.getElementById("policy-priority").value),
    action: document.getElementById("policy-action").value,
    replica_delta: Number(document.getElementById("policy-delta").value),
    duration_seconds: Number(document.getElementById("policy-duration").value),
    cooldown_seconds: Number(document.getElementById("policy-cooldown").value),
    enabled: document.getElementById("policy-enabled").checked,
  };
}

async function savePolicy(event) {
  event.preventDefault();
  const status = document.getElementById("policy-editor-status");
  const id = document.getElementById("policy-edit-id").value;
  const btn = document.getElementById("policy-save-btn");
  btn.disabled = true;
  status.textContent = "Validating and saving…";
  try {
    const res = await fetch(id ? `/api/policies/${encodeURIComponent(id)}` : "/api/policies", {
      method: id ? "PUT" : "POST",
      headers: {
        "Content-Type": "application/json",
        "Accept": "application/json",
      },
      body: JSON.stringify(policyPayload()),
    });

    const contentType = res.headers.get("content-type") || "";
    let data = null;
    if (contentType.includes("application/json")) {
      data = await res.json();
    } else {
      const text = await res.text();
      throw new Error(`Server returned status ${res.status} (${res.statusText || "non-JSON response"})`);
    }

    if (!res.ok) {
      throw new Error(data && data.error ? data.error : `Policy was not saved (HTTP ${res.status})`);
    }

    resetPolicyEditor(false);
    status.textContent = `Confirmed saved: ${data.policy.id} (${data.policy.enabled ? "enabled" : "disabled"}).`;
    await fetchAllData();
  } catch (error) {
    status.textContent = `Not saved: ${error.message}`;
  } finally {
    btn.disabled = false;
  }
}

async function togglePolicy(policyId, enabled) {
  const confirmed = await showConfirm({
    title: `${enabled ? "Enable" : "Disable"} policy`,
    html: `${enabled ? "Enable" : "Disable"} policy <strong>${escapeHtml(policyId)}</strong>? The change is written to the active policy file.`,
    confirmLabel: enabled ? "Enable" : "Disable",
  });
  if (!confirmed) return;
  try {
    await apiRequest(`/api/policies/${encodeURIComponent(policyId)}/enabled`, { method: "PATCH", body: { enabled } });
    showToast(`Policy ${policyId} ${enabled ? "enabled" : "disabled"}.`, "success");
    await fetchAllData();
  } catch (error) {
    showToast(`Failed to update policy: ${error.message}`);
  }
}

async function fetchHistory() {
  try {
    const res = await fetch("/api/history?limit=200");
    if (!res.ok) {
      setApiError(`Execution history request failed (HTTP ${res.status}).`);
      return;
    }
    const data = await res.json();
    const records = data.records || [];
    allHistoryRecords = records;

    const histBadge = document.getElementById("history-count-badge");
    if (histBadge) histBadge.textContent = `${records.length} records`;

    renderHistoryTimeline(records);
    applyHistoryFiltersAndRender();
  } catch (e) {
    console.error("fetchHistory error:", e);
    setApiError(`Execution history unavailable: ${e.message}`);
  }
}

function renderHistoryTimeline(records) {
  const ribbon = document.getElementById("history-timeline-ribbon");
  if (!ribbon) return;

  if (!records || records.length === 0) {
    ribbon.innerHTML = `<span class="timeline-ribbon-label">Recent Timeline:</span> <span class="muted" style="font-size: 11px;">No decision records logged yet.</span>`;
    return;
  }

  // Display the 15 most recent records chronologically
  const recent = records.slice(0, 15);
  const itemsHtml = recent.map(r => {
    const d = r.decision || {};
    const g = r.guardrail || r.guardrail_evaluation || {};
    const e = r.execution || {};
    const id = r.decision_id || r.id || d.id || "";
    const action = r.proposed_action || d.action || r.decision_type || "HOLD";
    const status = r.status || (e.success ? (r.mode === "DRY_RUN" ? "DRY_RUN" : "VERIFIED") : (g.action === "REJECTED" ? "BLOCKED" : "HOLD"));
    const timeStr = r.timestamp ? r.timestamp.replace("T", " ").substring(11, 19) : "--";

    let badgeClass = "badge-hold";
    if (action === "SCALE_OUT") badgeClass = "badge-scale-out";
    else if (action === "SCALE_IN") badgeClass = "badge-scale-in";
    if (status === "BLOCKED") badgeClass = "badge-warning";
    if (status === "FAILED") badgeClass = "badge-danger";

    const prev = r.previous_replicas ?? d.current_replicas ?? "-";
    const target = r.resulting_replicas ?? r.requested_replicas ?? d.target_replicas ?? "-";
    const repStr = action !== "HOLD" ? `${prev}→${target}` : `${prev}`;

    return `
      <button class="timeline-pill ${badgeClass}" onclick="inspectDecision('${escapeHtml(id)}')" title="Click to inspect trace ${escapeHtml(id)}">
        <span class="timeline-pill-time">${escapeHtml(timeStr)}</span>
        <strong class="timeline-pill-action">${escapeHtml(action)}</strong>
        <span class="timeline-pill-rep">${escapeHtml(repStr)}</span>
      </button>
    `;
  }).join("");

  ribbon.innerHTML = `<span class="timeline-ribbon-label">Decision Timeline:</span>` + itemsHtml;
}

function filterHistory() {
  applyHistoryFiltersAndRender();
}

function resetHistoryFilters() {
  const fa = document.getElementById("filter-action");
  const fs = document.getElementById("filter-status");
  const fsrc = document.getElementById("filter-source");
  const fq = document.getElementById("filter-search");
  if (fa) fa.value = "";
  if (fs) fs.value = "";
  if (fsrc) fsrc.value = "";
  if (fq) fq.value = "";
  applyHistoryFiltersAndRender();
}

function updateExportLinks() {
  const params = new URLSearchParams();
  const fields = { action: "filter-action", status: "filter-status", source: "filter-source", search: "filter-search" };
  Object.entries(fields).forEach(([key, id]) => {
    const value = (document.getElementById(id)?.value || "").trim();
    if (value) params.set(key, value);
  });
  ["json", "csv"].forEach(format => {
    const link = document.getElementById(`export-decisions-${format}`);
    if (!link) return;
    const query = new URLSearchParams(params);
    query.set("format", format);
    link.href = `/api/export/decisions?${query}`;
  });
}

function applyHistoryFiltersAndRender() {
  updateExportLinks();
  const tbody = document.getElementById("history-table-body");
  if (!tbody) return;

  const isHistoryPage = !!document.getElementById("history-table");

  const actionFilter = document.getElementById("filter-action")?.value || "";
  const statusFilter = document.getElementById("filter-status")?.value || "";
  const sourceFilter = document.getElementById("filter-source")?.value || "";
  const searchFilter = (document.getElementById("filter-search")?.value || "").toLowerCase().trim();

  let filtered = allHistoryRecords;

  if (isHistoryPage) {
    if (actionFilter) {
      filtered = filtered.filter(r => {
        const act = r.proposed_action || (r.decision && r.decision.action) || r.decision_type || "HOLD";
        return act === actionFilter;
      });
    }
    if (statusFilter) {
      filtered = filtered.filter(r => {
        const d = r.decision || {};
        const g = r.guardrail || r.guardrail_evaluation || {};
        const e = r.execution || {};
        const status = r.status || (e.success ? (r.mode === "DRY_RUN" ? "DRY_RUN" : "VERIFIED") : (g.action === "REJECTED" ? "BLOCKED" : "HOLD"));
        return status === statusFilter;
      });
    }
    if (sourceFilter) {
      filtered = filtered.filter(r => {
        const src = r.decision_source || r.source || "LIVE_CONTROLLER";
        return src === sourceFilter;
      });
    }
    if (searchFilter) {
      filtered = filtered.filter(r => {
        const jsonStr = JSON.stringify(r).toLowerCase();
        return jsonStr.includes(searchFilter);
      });
    }
  }

  const histBadge = document.getElementById("history-count-badge");
  if (histBadge) {
    if (filtered.length !== allHistoryRecords.length) {
      histBadge.textContent = `${filtered.length} / ${allHistoryRecords.length} records`;
    } else {
      histBadge.textContent = `${allHistoryRecords.length} records`;
    }
  }

  if (filtered.length === 0) {
    tbody.innerHTML = isHistoryPage
      ? `<tr><td colspan="9" class="empty-state">No matching execution records found.</td></tr>`
      : `<tr><td colspan="5" class="empty-state">No verified decision records loaded.</td></tr>`;
    return;
  }

  tbody.innerHTML = filtered.map(r => {
    const d = r.decision || {};
    const g = r.guardrail || r.guardrail_evaluation || {};
    const e = r.execution || {};
    const id = r.decision_id || r.id || d.id || "";
    const shortId = id.length > 12 ? id.substring(0, 10) + '…' : (id || '--');
    const ts = r.timestamp ? r.timestamp.replace("T", " ").substring(11, 19) : "--";

    const mode = r.mode || (g.is_dry_run ? "DRY_RUN" : "LIVE");
    const isDry = mode === "DRY_RUN";
    const source = r.decision_source || r.source || "LIVE_CONTROLLER";
    const action = r.proposed_action || d.action || r.decision_type || "HOLD";
    const status = r.status || (e.success ? (isDry ? "DRY_RUN" : "VERIFIED") : (g.action === "REJECTED" ? "BLOCKED" : "HOLD"));
    const policyId = r.policy_id || d.selected_policy_id || "Nominal";
    const explanation = r.explanation || e.message || d.explanation || g.authorization_note || "";

    let statusClass = "badge";
    if (status === "VERIFIED") statusClass = "badge badge-success";
    else if (status === "BLOCKED") statusClass = "badge badge-warning";
    else if (status === "FAILED") statusClass = "badge badge-danger";
    else if (status === "DRY_RUN") statusClass = "badge badge-accent";
    else if (status === "EXECUTED") statusClass = "badge badge-accent";

    let actionClass = "badge";
    if (action === "SCALE_OUT") actionClass = "badge badge-accent";
    else if (action === "SCALE_IN") actionClass = "badge badge-scale-in";

    const prev = r.previous_replicas ?? d.current_replicas ?? "-";
    let repStr = `${prev}`;
    if (action !== "HOLD") {
      if (isDry) {
        repStr = `${prev} &rarr; ${r.requested_replicas ?? d.target_replicas ?? '-'} <small class="text-muted">(preview)</small>`;
      } else if (status === "VERIFIED") {
        repStr = `${prev} &rarr; ${r.resulting_replicas ?? e.confirmed_replicas ?? '-'}`;
      } else {
        repStr = `${prev} &rarr; ${r.requested_replicas ?? d.target_replicas ?? '-'}`;
      }
    }

    const guardrailAction = g.action || (r.guardrail_evaluation && r.guardrail_evaluation.action) || "--";
    let guardrailClass = "text-muted";
    if (guardrailAction === "EXECUTE") guardrailClass = "text-success";
    else if (guardrailAction === "REJECTED") guardrailClass = "text-danger";

    if (isHistoryPage) {
      return `
        <tr>
          <td class="font-mono"><small>${ts}</small></td>
          <td class="font-mono"><code style="font-size: 11px;">${escapeHtml(shortId)}</code></td>
          <td><span class="${actionClass}">${action}</span></td>
          <td class="font-mono">${repStr}</td>
          <td><span class="badge font-mono" style="font-size: 10px;">${escapeHtml(source)}</span> <small class="text-muted">${mode}</small></td>
          <td><strong>${escapeHtml(policyId)}</strong></td>
          <td><small class="${guardrailClass}">${escapeHtml(guardrailAction)}</small></td>
          <td><span class="${statusClass}">${status}</span></td>
          <td>
            <button class="btn btn-sm btn-quiet inspect-btn" onclick="inspectDecision('${escapeHtml(id)}')" title="Inspect complete decision trace">
              Inspect &rarr;
            </button>
          </td>
        </tr>
      `;
    } else {
      return `
        <tr>
          <td class="font-mono"><small>${ts}</small></td>
          <td><span class="${actionClass}">${action}</span></td>
          <td><small class="font-mono">${mode}</small></td>
          <td><small>${escapeHtml(policyId)}</small></td>
          <td><span class="${statusClass}" style="margin-right: 6px;">${status}</span><small title="${escapeHtml(explanation)}">${escapeHtml(explanation.substring(0, 60))}${explanation.length > 60 ? '…' : ''}</small></td>
        </tr>
      `;
    }
  }).join("");
}

async function inspectDecision(decisionId) {
  const modal = document.getElementById("decision-trace-modal");
  if (!modal) return;

  modal.classList.remove("hidden");
  const loading = document.getElementById("trace-modal-loading");
  const content = document.getElementById("trace-modal-content-inner");
  if (loading) loading.classList.remove("hidden");
  if (content) content.classList.add("hidden");

  try {
    let t = null;
    if (latestReplayTrace && decisionId && latestReplayTrace.decision_id === decisionId) {
      t = latestReplayTrace;
    }
    if (!t && decisionId) {
      const res = await fetch(`/api/decisions/${encodeURIComponent(decisionId)}`);
      if (res.ok) {
        const json = await res.json();
        if (json.success && json.decision) {
          t = json.decision;
        }
      }
    }

    if (!t) {
      t = allHistoryRecords.find(r => (r.decision_id === decisionId || r.id === decisionId));
    }

    if (!t && (!decisionId || decisionId === "latest")) {
      const curRes = await fetch("/api/decisions");
      if (curRes.ok) {
        const curJson = await curRes.json();
        t = curJson.decision;
      }
    }

    if (!t) {
      if (loading) loading.innerHTML = `<span class="text-danger">Decision record '${escapeHtml(decisionId || '')}' could not be loaded.</span>`;
      return;
    }

    const d = t.decision || t;
    const g = t.guardrail || t.guardrail_evaluation || {};
    const e = t.execution || {};

    const traceId = t.decision_id || t.id || d.id || "--";
    const ts = t.timestamp || d.timestamp || "--";
    const targetNs = t.namespace || d.namespace || "autoscaling-demo";
    const targetWk = t.workload_id || d.workload_id || "sample-web-app";
    const controllerId = t.controller_id || d.controller_id || "kubepilot-controller";
    const action = t.decision_type || d.action || t.proposed_action || "HOLD";
    const prevRep = t.previous_replicas ?? d.current_replicas ?? "--";
    const targetRep = t.requested_target_replicas ?? t.resulting_replicas ?? d.target_replicas ?? "--";
    const execStatus = t.execution_status || (e.success ? (t.mode === "DRY_RUN" ? "DRY_RUN_COMPLETED" : "EXECUTED") : "STANDBY");
    const verifStatus = t.verification_status || (e.verified ? "VERIFIED" : (t.mode === "DRY_RUN" ? "DRY_RUN_NO_MUTATION" : "PENDING"));
    const explanation = t.decision_explanation || t.explanation || d.explanation || g.authorization_note || "No explanation provided.";

    const elId = document.getElementById("trace-id");
    const elTs = document.getElementById("trace-timestamp");
    const elWk = document.getElementById("trace-workload");
    const elCtrl = document.getElementById("trace-controller-id");
    const elAct = document.getElementById("trace-action");
    const elRep = document.getElementById("trace-replicas");
    const elExec = document.getElementById("trace-execution-status");
    const elVer = document.getElementById("trace-verification-status");
    const elExp = document.getElementById("trace-explanation");
    const elSource = document.getElementById("trace-modal-source");

    if (elId) elId.textContent = traceId;
    if (elTs) elTs.textContent = t.last_evaluated_at ? `${ts} (unchanged through ${t.last_evaluated_at})` : ts;
    if (elWk) elWk.textContent = `${targetNs} / ${targetWk}`;
    if (elCtrl) elCtrl.textContent = controllerId;
    if (elAct) {
      elAct.innerHTML = `<span class="action-badge ${action === 'SCALE_OUT' ? 'badge-scale-out' : (action === 'SCALE_IN' ? 'badge-scale-in' : 'badge-hold')}">${action}</span>`;
    }
    if (elRep) elRep.textContent = `${prevRep} → ${targetRep}`;
    if (elExec) elExec.textContent = execStatus;
    if (elVer) elVer.textContent = verifStatus;
    if (elExp) elExp.textContent = explanation;
    if (elSource) elSource.textContent = `TRACE SOURCE: ${t.decision_source || 'LIVE_CONTROLLER'}`;

    // Selected Policy Box
    const selectedPolicy = t.selected_policy || (d.selected_policy_id ? {
      id: d.selected_policy_id,
      name: d.selected_policy_name,
      priority: d.priority,
      replica_delta: d.proposed_replica_delta,
      action: d.action
    } : null);

    const selBox = document.getElementById("trace-selected-policy-content");
    if (selBox) {
      if (selectedPolicy && selectedPolicy.id) {
        selBox.innerHTML = `
          <div style="display: flex; gap: 12px; align-items: center; flex-wrap: wrap;">
            <strong>${escapeHtml(selectedPolicy.name || selectedPolicy.id)}</strong>
            <span class="badge">Priority: ${selectedPolicy.priority ?? '--'}</span>
            <span class="badge ${selectedPolicy.action === 'SCALE_OUT' ? 'badge-success' : 'badge-scale-in'}">${selectedPolicy.action || action}</span>
            <span class="font-mono">Delta: ${selectedPolicy.replica_delta >= 0 ? '+' : ''}${selectedPolicy.replica_delta ?? 0}</span>
          </div>
        `;
      } else {
        selBox.innerHTML = `<span class="text-muted">No policy matched (Nominal operating conditions or hold triggered).</span>`;
      }
    }

    // Telemetry Snapshot
    const telBody = document.getElementById("trace-telemetry-body");
    if (telBody) {
      const snap = t.telemetry_snapshot || d.telemetry_snapshot || {};
      const entries = Object.entries(snap);
      if (entries.length === 0) {
        telBody.innerHTML = `<tr><td colspan="7" class="empty-state">No telemetry snapshot recorded in trace.</td></tr>`;
      } else {
        telBody.innerHTML = entries.map(([mName, mObj]) => {
          const val = mObj && mObj.value !== null && mObj.value !== undefined ? Number(mObj.value).toFixed(2) : '--';
          const unit = (mObj && mObj.unit) || '';
          const st = (mObj && mObj.status) || 'UNKNOWN';
          const fresh = mObj && (mObj.freshness_seconds != null ? `${Number(mObj.freshness_seconds).toFixed(1)}s` : '--');
          const src = (mObj && mObj.source) || 'prometheus';
          const usable = mObj && (mObj.is_usable ? '✓ Yes' : '✗ No');
          return `
            <tr>
              <td><strong>${escapeHtml(mName)}</strong></td>
              <td class="font-mono">${val}</td>
              <td>${escapeHtml(unit)}</td>
              <td><span class="metric-status-tag ${st === 'VALID' ? '' : 'stale'}">${escapeHtml(st)}</span></td>
              <td class="font-mono">${fresh}</td>
              <td>${escapeHtml(src)}</td>
              <td>${usable}</td>
            </tr>
          `;
        }).join("");
      }
    }

    // Evaluated Policies & Rejection Table
    const polBody = document.getElementById("trace-policies-body");
    if (polBody) {
      const evaluated = withRejections(t.evaluated_policies || d.evaluated_policies,
        t.rejected_policies || d.rejected_policies);
      if (evaluated.length === 0) {
        polBody.innerHTML = `<tr><td colspan="8" class="empty-state">No evaluated policies logged.</td></tr>`;
      } else {
        polBody.innerHTML = evaluated.map(p => {
          const isSelected = selectedPolicy && (p.policy_id === selectedPolicy.id || p.id === selectedPolicy.id);
          const pName = p.policy_name || p.name || p.policy_id || '--';
          const pAct = p.action || '--';
          const pCond = `${p.condition_operator || p.operator || ''} ${p.condition_threshold ?? p.threshold ?? ''}`;
          const pObs = p.observed_value != null ? Number(p.observed_value).toFixed(1) : '--';
          const pStatus = isSelected ? '<span class="badge badge-success">SELECTED</span>' : (p.matched ? '<span class="badge">MATCHED</span>' : '<span class="badge badge-quiet">NOT BREACHED</span>');
          const pRejCode = isSelected ? '—' : (p.rejection_code ? `<code class="font-mono text-xs">${escapeHtml(p.rejection_code)}</code>` : '—');
          const pRejReason = isSelected ? 'Highest priority eligible rule chosen' : escapeHtml(p.rejection_reason || 'Condition not satisfied');

          return `
            <tr class="${isSelected ? 'selected-policy-row' : ''}">
              <td class="font-mono"><span class="badge">${p.priority ?? '--'}</span></td>
              <td><strong>${escapeHtml(pName)}</strong></td>
              <td><span class="font-mono ${pAct === 'SCALE_OUT' ? 'highlight' : ''}">${pAct}</span></td>
              <td class="font-mono"><small>${escapeHtml(pCond)}</small></td>
              <td class="font-mono">${pObs}</td>
              <td>${pStatus}</td>
              <td>${pRejCode}</td>
              <td><small>${pRejReason}</small></td>
            </tr>
          `;
        }).join("");
      }
    }

    // Guardrail & Verification
    const gAction = g.action || (t.guardrail_evaluation && t.guardrail_evaluation.action) || "--";
    const gDelta = g.authorized_replica_delta ?? (t.guardrail_evaluation && t.guardrail_evaluation.authorized_replica_delta) ?? "--";
    const gClamped = g.clamped ? "YES" : "NO";
    const vResult = t.verification_result || (e.verified ? "Replicas verified matching desired target" : (t.mode === "DRY_RUN" ? "Dry run (no cluster mutation)" : "Pending confirmation"));
    const gNote = g.authorization_note || g.rejection_reason || (t.guardrail_evaluation && t.guardrail_evaluation.rejection_reason) || "Guardrail evaluation nominal.";

    const elGAct = document.getElementById("trace-guardrail-action");
    const elGDel = document.getElementById("trace-guardrail-delta");
    const elGClamp = document.getElementById("trace-guardrail-clamped");
    const elVRes = document.getElementById("trace-verification-result");
    const elGNote = document.getElementById("trace-guardrail-note");

    if (elGAct) elGAct.textContent = gAction;
    if (elGDel) elGDel.textContent = String(gDelta);
    if (elGClamp) elGClamp.textContent = gClamped;
    if (elVRes) elVRes.textContent = vResult;
    if (elGNote) elGNote.textContent = gNote;

    if (loading) loading.classList.add("hidden");
    if (content) content.classList.remove("hidden");

  } catch (err) {
    console.error("inspectDecision error:", err);
    if (loading) loading.innerHTML = `<span class="text-danger">Failed to load decision trace: ${escapeHtml(err.message)}</span>`;
  }
}

async function inspectLatestDecision() {
  if (!latestDecisionId) {
    showToast("No recorded decision trace is available to inspect yet.", "info");
    return;
  }
  await inspectDecision(latestDecisionId);
}

function closeDecisionTraceModal() {
  const modal = document.getElementById("decision-trace-modal");
  if (modal) modal.classList.add("hidden");
}

// ==============================================================================
async function requestWorkloadScale(event) {
  event.preventDefault();
  const target = Number(document.getElementById("manual-target-replicas").value);
  const status = document.getElementById("manual-scale-status");
  const button = document.getElementById("btn-manual-scale");
  if (!status || !button) return;
  if (!Number.isInteger(target) || target < 1) { status.textContent = "Target replicas must be a positive integer."; return; }
  const mode = currentLiveStatus
    ? "<strong>LIVE EXECUTION is enabled:</strong> the Deployment will be changed."
    : "Dry-run mode: the request is checked by guardrails and nothing in the cluster changes.";
  const confirmed = await showConfirm({
    title: "Request guarded scale",
    html: `Request a guarded scale operation to <strong>${target}</strong> replicas?<br><br>${mode}`,
    confirmLabel: "Submit request",
    confirmClass: currentLiveStatus ? "btn btn-danger" : "btn btn-primary",
  });
  if (!confirmed) return;
  button.disabled = true; status.textContent = "Submitting to the controller\u2026";
  try {
    const data = await apiRequest("/api/workloads/scale", { method: "POST", body: { target_replicas: target } });
    const workload = data.workload || {};
    const stateText = workload.connected
      ? `Cluster state: desired ${workload.desired_replicas}, observed ${workload.current_replicas}, ready ${workload.ready_replicas}.`
      : "Kubernetes state could not be verified.";
    const clamp = data.authorized_replicas !== data.requested_replicas
      ? ` Guardrails limited the request from ${data.requested_replicas} to ${data.authorized_replicas}.`
      : "";
    const outcome = data.applied ? "Kubernetes change applied and verified." : "No Kubernetes mutation was applied.";
    status.textContent = `${data.execution?.message || "Controller completed the request."}${clamp} ${outcome} ${stateText}`;
    await fetchAllData();
  } catch (error) { status.textContent = `Operation not completed: ${error.message}`; }
  finally { button.disabled = false; }
}

// Interactive Control Handlers
// ==============================================================================

async function triggerEvaluation() {
  const btn = document.getElementById("btn-eval");
  const label = btn ? btn.innerHTML : "";
  if (btn) { btn.disabled = true; btn.textContent = "Evaluating\u2026"; }
  try {
    await apiRequest("/api/evaluate", { method: "POST" });
    await fetchAllData();
    showToast("Evaluation cycle completed.", "success");
  } catch (e) {
    showToast(`Evaluation did not complete: ${e.message}`);
  } finally {
    if (btn) { btn.disabled = false; btn.innerHTML = label; }
  }
}

async function promptToggleLive() {
  const enable = !currentLiveStatus;
  const confirmed = await showConfirm(enable ? {
    title: "Confirm LIVE cluster execution",
    html: `Enable <strong>LIVE EXECUTION</strong> for actions run from this dashboard?<br><br>
      Evaluations and manual scale requests will patch real Deployment replicas. The autonomous controller keeps its own configured mode.`,
    confirmLabel: "Enable live execution",
    confirmClass: "btn btn-danger",
  } : {
    title: "Switch to safe dry-run mode",
    html: "Switch this dashboard back to <strong>dry-run preview</strong>? No Kubernetes writes will be issued.",
    confirmLabel: "Switch to dry-run",
  });
  if (!confirmed) return;
  try {
    await apiRequest("/api/controls/live-execution", { method: "POST", body: { enable } });
    await fetchAllData();
  } catch (e) {
    showToast(`Execution mode was not changed: ${e.message}`);
  }
}

async function resetCooldown() {
  try {
    await apiRequest("/api/controls/reset-cooldown", { method: "POST" });
    await fetchAllData();
    showToast("Dashboard evaluation cooldown reset. The autonomous controller's cooldown is unaffected.", "success");
  } catch (e) {
    showToast(`Reset cooldown failed: ${e.message}`);
  }
}

async function clearSimulationMode() {
  try {
    await apiRequest("/api/controls/clear-simulation", { method: "POST" });
    await fetchAllData();
  } catch (e) {
    showToast(`Clear simulation failed: ${e.message}`);
  }
}

function escapeHtml(str) {
  if (str === null || str === undefined) return "";
  return String(str).replace(/[&<>'"]/g, tag => ({
    "&": "&amp;",
    "<": "&lt;",
    ">": "&gt;",
    "'": "&#39;",
    '"': "&quot;",
  }[tag] || tag));
}



let latestReplayTrace = null;

// ==============================================================================
// Historical Telemetry Replay Engine Logic
// ==============================================================================

async function initReplayPage() {
  await fetchReplaySessions();
  await fetchReplayStatus();
}

async function fetchReplaySessions() {
  const sel = document.getElementById("replay-session-select");
  if (!sel) return;

  try {
    const res = await fetch("/api/replay/sessions");
    if (!res.ok) return;
    const data = await res.json();
    const sessions = data.sessions || [];

    if (sessions.length === 0) {
      sel.innerHTML = `<option value="">No recorded sessions found</option>`;
      return;
    }

    sel.innerHTML = sessions.map(s => `
      <option value="${escapeHtml(s.session_id)}">
        ${escapeHtml(s.session_id)} — ${escapeHtml(s.scenario)} (${s.total_frames} frames, ${s.scaling_events_count} events)
      </option>
    `).join("");

  } catch (err) {
    console.error("fetchReplaySessions error:", err);
  }
}

async function loadSelectedReplaySession() {
  const sel = document.getElementById("replay-session-select");
  const btn = document.getElementById("btn-load-session");
  if (!sel || !sel.value) return;

  const sessionId = sel.value;
  if (btn) {
    btn.disabled = true;
    btn.textContent = "Loading…";
  }

  try {
    const res = await fetch("/api/replay/load", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ session_id: sessionId }),
    });

    const data = await res.json();
    if (!res.ok || !data.success) {
      alert("Failed to load replay session: " + (data.error || "Unknown error"));
      return;
    }

    const st = data.status || {};
    updateReplayMeta(st);
    updateReplayUI(st, null, st.current_frame_telemetry);

  } catch (err) {
    alert("Network error loading session: " + err.message);
  } finally {
    if (btn) {
      btn.disabled = false;
      btn.textContent = "Load Dataset";
    }
  }
}

async function fetchReplayStatus() {
  try {
    const res = await fetch("/api/replay/status");
    if (!res.ok) return;
    const data = await res.json();
    if (data.success && data.status) {
      const st = data.status;
      if (st.session_id) {
        updateReplayMeta(st);
        updateReplayUI(st, st.latest_trace, st.current_frame_telemetry);
      }
    }
  } catch (e) {
    console.error("fetchReplayStatus error:", e);
  }
}

function updateReplayMeta(st) {
  const elScen = document.getElementById("meta-scenario");
  const elDur = document.getElementById("meta-duration");
  const elFrames = document.getElementById("meta-frames");
  const elInitRep = document.getElementById("meta-initial-replicas");
  const elEvents = document.getElementById("meta-events");

  if (elScen) elScen.textContent = st.scenario || st.session_id || "—";
  if (elDur) elDur.textContent = `${st.total_frames || 0} seconds`;
  if (elFrames) elFrames.textContent = `${st.total_frames || 0} frames`;
  if (elInitRep) elInitRep.textContent = `${st.initial_replicas || 2} replicas`;
  if (elEvents) elEvents.textContent = `${st.scaling_events_count || 0} recorded events`;

  const slider = document.getElementById("replay-frame-slider");
  if (slider && st.total_frames) {
    slider.max = Math.max(0, st.total_frames - 1);
  }
}

function updateReplayUI(status, trace, frameTel) {
  if (!status) return;

  // Status badge
  const statusBadge = document.getElementById("replay-status-badge");
  if (statusBadge) {
    statusBadge.textContent = `STATUS: ${status.status || 'IDLE'}`;
    if (status.status === "COMPLETED") statusBadge.className = "badge badge-success";
    else if (status.status === "PLAYING") statusBadge.className = "badge badge-accent";
    else statusBadge.className = "badge";
  }

  // Frame progress
  const slider = document.getElementById("replay-frame-slider");
  if (slider) slider.value = status.current_frame_index || 0;
  const counter = document.getElementById("replay-frame-counter");
  if (counter) counter.textContent = `Frame: ${status.current_frame_index || 0} / ${status.total_frames || 0}`;
  const pctBadge = document.getElementById("replay-progress-percent");
  if (pctBadge) pctBadge.textContent = `${status.progress_percent || 0.0}%`;

  // Workload virtual replicas
  const repBadge = document.getElementById("replay-virtual-replicas");
  if (repBadge) repBadge.textContent = status.virtual_replicas ?? "--";

  // Telemetry gauges at current frame
  if (frameTel) {
    const elHistDes = document.getElementById("replay-historical-desired");
    if (elHistDes) elHistDes.textContent = frameTel.historical_desired != null ? `${frameTel.historical_desired} replicas` : "--";

    const elCpu = document.getElementById("replay-cpu-val");
    const elCpuFill = document.getElementById("replay-cpu-fill");
    if (elCpu) elCpu.textContent = frameTel.cpu_percent != null ? `${Number(frameTel.cpu_percent).toFixed(1)}%` : "--";
    if (elCpuFill) elCpuFill.style.width = `${Math.min(100, Math.max(0, Number(frameTel.cpu_percent || 0)))}%`;

    const elMem = document.getElementById("replay-mem-val");
    const elMemFill = document.getElementById("replay-mem-fill");
    if (elMem) elMem.textContent = frameTel.mem_percent != null ? `${Number(frameTel.mem_percent).toFixed(1)}%` : "--";
    if (elMemFill) elMemFill.style.width = `${Math.min(100, Math.max(0, Number(frameTel.mem_percent || 0)))}%`;

    const elRps = document.getElementById("replay-rps-val");
    const elRpsFill = document.getElementById("replay-rps-fill");
    if (elRps) elRps.textContent = frameTel.rps != null ? `${Number(frameTel.rps).toFixed(1)} req/s` : "--";
    if (elRpsFill) elRpsFill.style.width = `${Math.min(100, Math.max(0, (Number(frameTel.rps || 0) / 250) * 100))}%`;

    const elT = document.getElementById("replay-frame-t");
    if (elT) elT.textContent = `Offset: ${frameTel.t != null ? Number(frameTel.t).toFixed(1) : 0.0}s`;
  }

  // Active decision trace
  if (trace) {
    latestReplayTrace = trace;
    const decBadge = document.getElementById("replay-decision-badge");
    const action = trace.decision_type || "HOLD";
    if (decBadge) {
      decBadge.textContent = action;
      decBadge.className = `action-badge ${action === 'SCALE_OUT' ? 'badge-scale-out' : (action === 'SCALE_IN' ? 'badge-scale-in' : 'badge-hold')}`;
    }

    const elTraceId = document.getElementById("replay-trace-id");
    if (elTraceId) elTraceId.textContent = trace.decision_id || trace.id || "—";
    const elTraceTs = document.getElementById("replay-trace-ts");
    if (elTraceTs) elTraceTs.textContent = trace.timestamp || "—";
    const elTracePol = document.getElementById("replay-trace-policy");
    if (elTracePol) elTracePol.textContent = trace.policy_name || trace.policy_id || "Nominal";
    const elTraceRep = document.getElementById("replay-trace-replicas");
    if (elTraceRep) elTraceRep.textContent = `${trace.previous_replicas ?? '--'} → ${trace.resulting_replicas ?? '--'}`;
    const elTraceExp = document.getElementById("replay-trace-explanation");
    if (elTraceExp) elTraceExp.textContent = trace.decision_explanation || trace.explanation || "Nominal operating state.";

    // Evaluated policies table
    const proposalsBody = document.getElementById("replay-proposals-tbody");
    if (proposalsBody) {
      const evaluated = trace.evaluated_policies || [];
      if (evaluated.length === 0) {
        proposalsBody.innerHTML = `<tr><td colspan="8" class="empty-state">No policy breached. Nominal operating state maintained.</td></tr>`;
      } else {
        proposalsBody.innerHTML = evaluated.map(p => {
          const isSelected = trace.selected_policy && (p.policy_id === trace.selected_policy.id || p.name === trace.selected_policy.name);
          const pName = p.policy_name || p.name || p.policy_id || '--';
          const pAct = p.action || '--';
          const pCond = `${p.condition_operator || p.operator || ''} ${p.condition_threshold ?? p.threshold ?? ''}`;
          const pObs = p.observed_value != null ? Number(p.observed_value).toFixed(1) : '--';
          const pDelta = p.replica_delta >= 0 ? `+${p.replica_delta}` : `${p.replica_delta}`;
          const pRejCode = isSelected ? '<span class="badge badge-success">SELECTED</span>' : (p.rejection_code ? `<code class="font-mono text-xs">${escapeHtml(p.rejection_code)}</code>` : '—');
          const pRejReason = isSelected ? 'Highest eligible priority applied' : escapeHtml(p.rejection_reason || p.reason || 'Condition not breached');

          return `
            <tr class="${isSelected ? 'selected-policy-row' : ''}">
              <td class="font-mono"><span class="badge">${p.priority ?? '--'}</span></td>
              <td><strong>${escapeHtml(pName)}</strong></td>
              <td><span class="font-mono ${pAct === 'SCALE_OUT' ? 'highlight' : ''}">${pAct}</span></td>
              <td class="font-mono">${pDelta}</td>
              <td class="font-mono"><small>${escapeHtml(pCond)}</small></td>
              <td class="font-mono">${pObs}</td>
              <td>${pRejCode}</td>
              <td><small>${pRejReason}</small></td>
            </tr>
          `;
        }).join("");
      }
    }
  }

  // Divergences badge and table
  const divBadge = document.getElementById("divergence-count-badge");
  if (divBadge) divBadge.textContent = `${status.divergence_count || 0} divergences`;
}

async function stepReplay() {
  const btn = document.getElementById("btn-replay-step");
  if (btn) btn.disabled = true;

  try {
    const res = await fetch("/api/replay/step", { method: "POST" });
    const data = await res.json();
    if (!res.ok || !data.success) {
      alert("Replay step error: " + (data.error || "Unknown"));
      return;
    }

    const st = data.status || {};
    updateReplayUI(st, data.trace, st.current_frame_telemetry);

    if (data.divergence) {
      appendDivergenceRow(data.divergence);
    }

  } catch (err) {
    console.error("stepReplay error:", err);
  } finally {
    if (btn) btn.disabled = false;
  }
}

async function runReplayAll() {
  const btn = document.getElementById("btn-replay-run");
  if (btn) {
    btn.disabled = true;
    btn.textContent = "Running Continuous Replay…";
  }

  try {
    const res = await fetch("/api/replay/run", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({}),
    });

    const data = await res.json();
    if (!res.ok || !data.success) {
      alert("Continuous replay error: " + (data.error || "Unknown"));
      return;
    }

    const traces = data.traces || [];
    const latest = traces[traces.length - 1];
    await fetchReplayStatus();

    // Populate full divergences table
    const divTbody = document.getElementById("replay-divergence-tbody");
    const divs = data.divergences || [];
    if (divTbody) {
      if (divs.length === 0) {
        divTbody.innerHTML = `<tr><td colspan="7" class="empty-state">No divergence recorded. Replay decisions perfectly aligned with historical record.</td></tr>`;
      } else {
        divTbody.innerHTML = divs.map(d => `
          <tr>
            <td class="font-mono">#${d.frame_index}</td>
            <td class="font-mono">${Number(d.t).toFixed(1)}s</td>
            <td><strong>${d.replay_replicas}</strong></td>
            <td>${d.historical_desired ?? '--'}</td>
            <td>${d.historical_current ?? '--'}</td>
            <td><span class="badge ${d.replay_action === 'SCALE_OUT' ? 'badge-scale-out' : 'badge-hold'}">${escapeHtml(d.replay_action)}</span></td>
            <td><small>${escapeHtml(d.reason)}</small></td>
          </tr>
        `).join("");
      }
    }

  } catch (err) {
    alert("Run replay error: " + err.message);
  } finally {
    if (btn) {
      btn.disabled = false;
      btn.textContent = "Run All Frames ►►";
    }
  }
}

async function resetReplay() {
  try {
    const res = await fetch("/api/replay/reset", { method: "POST" });
    const data = await res.json();
    if (data.success && data.status) {
      const st = data.status;
      updateReplayUI(st, null, st.current_frame_telemetry);

      const proposalsBody = document.getElementById("replay-proposals-tbody");
      if (proposalsBody) {
        proposalsBody.innerHTML = `<tr><td colspan="8" class="empty-state">Replay reset to frame 0. Click "Step 1 Frame" or "Run All Frames".</td></tr>`;
      }
      const divTbody = document.getElementById("replay-divergence-tbody");
      if (divTbody) {
        divTbody.innerHTML = `<tr><td colspan="7" class="empty-state">No divergence recorded.</td></tr>`;
      }
    }
  } catch (e) {
    console.error("resetReplay error:", e);
  }
}

async function jumpReplay(frameIndex) {
  try {
    const res = await fetch("/api/replay/jump", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ frame_index: Number(frameIndex) }),
    });
    const data = await res.json();
    if (data.success && data.status) {
      const st = data.status;
      updateReplayUI(st, st.latest_trace, st.current_frame_telemetry);
    }
  } catch (e) {
    console.error("jumpReplay error:", e);
  }
}

function appendDivergenceRow(d) {
  const tbody = document.getElementById("replay-divergence-tbody");
  if (!tbody) return;

  const empty = tbody.querySelector(".empty-state");
  if (empty) tbody.innerHTML = "";

  const tr = document.createElement("tr");
  tr.innerHTML = `
    <td class="font-mono">#${d.frame_index}</td>
    <td class="font-mono">${Number(d.t).toFixed(1)}s</td>
    <td><strong>${d.replay_replicas}</strong></td>
    <td>${d.historical_desired ?? '--'}</td>
    <td>${d.historical_current ?? '--'}</td>
    <td><span class="badge ${d.replay_action === 'SCALE_OUT' ? 'badge-scale-out' : 'badge-hold'}">${escapeHtml(d.replay_action)}</span></td>
    <td><small>${escapeHtml(d.reason)}</small></td>
  `;
  tbody.appendChild(tr);
}

function inspectCurrentReplayTrace() {
  if (latestReplayTrace) {
    inspectDecision(latestReplayTrace.decision_id || latestReplayTrace.id);
  } else {
    alert("No replay frame has been evaluated yet. Step or run replay first.");
  }
}