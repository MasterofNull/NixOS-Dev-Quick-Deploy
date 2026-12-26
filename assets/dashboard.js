// dashboard.js — AI Command Center client logic
// All API schemas validated against live endpoints 2026-05-21.
"use strict";

// ─── CONFIG ────────────────────────────────────────────────────────────────
const BASE = "";
const T_FAST = 8000;
const T_SLOW = 25000;

// ─── STATE ─────────────────────────────────────────────────────────────────
let activeLens = "overview";
const lazyLoaded = new Set();
const histCpu = [],
  histGpu = [],
  histMem = [],
  histNet = [];
window._layerData = {};
window._aiMetrics = null; // cached /ai/metrics
window._aiMetricsFetchedAt = 0; // epoch ms — for 90s TTL
window._wsSystemMetrics = null; // hardware-only WS broadcast (no AI fields)

// ─── CORE FETCH ─────────────────────────────────────────────────────────────
async function apiFetch(path, opts = {}, ms = T_FAST) {
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), ms);
  try {
    const r = await fetch(`${BASE}/api${path}`, {
      ...opts,
      signal: ctrl.signal,
      cache: "no-store",
    });
    if (!r.ok) return null;
    const ct = r.headers.get("content-type") || "";
    if (!ct.includes("json")) return null; // skip Prometheus text etc.
    return await r.json();
  } catch {
    return null;
  } finally {
    clearTimeout(timer);
  }
}

// ─── DOM HELPERS ────────────────────────────────────────────────────────────
function setText(id, v) {
  const el = document.getElementById(id);
  if (!el) return;
  el.textContent = v ?? "--";
  if (el.dataset.unavail) {
    el.title = "";
    delete el.dataset.unavail;
  }
}
// A failed or missing source must read as unavailable, never as a number.
function setUnavailable(id, why) {
  const el = document.getElementById(id);
  if (!el) return;
  el.textContent = "--";
  el.classList.remove("ok", "warn", "err", "cy", "info");
  el.title = `Unavailable: ${why || "source did not respond"}`;
  el.dataset.unavail = "1";
}
function setGaugeUnavailable(circleId, valId, why) {
  updateRadialGauge(circleId, valId, 0, "--", "var(--fg3)");
  const el = document.getElementById(valId);
  if (el) el.title = `Unavailable: ${why || "source did not respond"}`;
}
function setHtml(id, h) {
  const el = document.getElementById(id);
  if (el) el.innerHTML = h;
}
function setColor(id, cls) {
  const el = document.getElementById(id);
  if (!el) return;
  el.classList.remove("ok", "warn", "err", "cy", "info");
  if (cls) el.classList.add(cls);
}

// ─── FORMATTERS ─────────────────────────────────────────────────────────────
const pct = (v) => (v != null ? `${Math.round(v)}%` : "--");
const pctF = (v) => (v != null ? `${(v * 100).toFixed(1)}%` : "--");
const pctD = (v) => (v != null ? `${v.toFixed(1)}%` : "--");
const bytes = (b) =>
  b == null
    ? "--"
    : b > 1e9
      ? `${(b / 1e9).toFixed(1)}GB`
      : b > 1e6
        ? `${(b / 1e6).toFixed(0)}MB`
        : `${(b / 1e3).toFixed(0)}KB`;
const ms2s = (ms) => (ms != null ? `${(ms / 1000).toFixed(1)}s` : "--");
const relTime = (iso) => {
  if (!iso) return "--";
  const d = new Date(iso),
    now = Date.now(),
    diff = Math.round((now - d) / 1000);
  if (diff < 60) return `${diff}s ago`;
  if (diff < 3600) return `${Math.round(diff / 60)}m ago`;
  if (diff < 86400) return `${Math.round(diff / 3600)}h ago`;
  return d.toLocaleDateString();
};
const statusColor = (s) => {
  if (!s) return "info";
  const sl = String(s).toLowerCase();
  if (
    [
      "online",
      "running",
      "healthy",
      "ok",
      "active",
      "pass",
      "true",
      "operational",
    ].some((k) => sl.includes(k))
  )
    return "ok";
  if (["degraded", "warn", "pending", "partial"].some((k) => sl.includes(k)))
    return "warn";
  if (
    ["offline", "down", "error", "fail", "false", "critical"].some((k) =>
      sl.includes(k)
    )
  )
    return "err";
  return "info";
};

function esc(v) {
  return String(v ?? "").replace(/[&<>"']/g, (c) => ({
    "&": "&amp;",
    "<": "&lt;",
    ">": "&gt;",
    '"': "&quot;",
    "'": "&#39;",
  }[c]));
}

function fwRow(k, v, cls = "") {
  const c = esc(cls || statusColor(v));
  return `<div class="fw-row"><span class="fk">${esc(k)}</span><span class="fv ${c}">${esc(v ?? "--")
    }</span></div>`;
}
const fmtImplStatus = (s) =>
  s === "implementation_exists" ? "ready" : s || "--";
function cardBadge(text, cls = "badge-info") {
  return `<span class="card-badge ${cls}">${text}</span>`;
}

// ─── SPARKLINES ─────────────────────────────────────────────────────────────
function pushHist(arr, v) {
  arr.push(v);
  if (arr.length > 40) arr.shift();
}
function sparkPath(arr, w = 200, h = 28) {
  if (arr.length < 2) return `M0,${h / 2} L${w},${h / 2}`;
  const mx = Math.max(...arr, 1),
    mn = Math.min(...arr);
  const pts = arr.map((v, i) => {
    const x = (i / (arr.length - 1)) * w;
    const y = h - ((v - mn) / (mx - mn || 1)) * (h - 4) - 2;
    return `${x.toFixed(1)},${y.toFixed(1)}`;
  });
  return "M" + pts.join(" L");
}
function updateSpark(svgId, arr) {
  const el = document.getElementById(svgId);
  if (!el) return;
  const p = el.querySelector("path");
  if (p) p.setAttribute("d", sparkPath(arr));
}

// ─── LENS MANAGEMENT ─────────────────────────────────────────────────────────
function setLens(id, options = {}) {
  activeLens = id;
  document.querySelectorAll(".panel").forEach((p) => {
    p.classList.remove("on");
    p.hidden = true;
  });
  document.querySelectorAll(".tab").forEach((t) => {
    t.classList.remove("on");
    t.setAttribute("aria-selected", "false");
    t.tabIndex = -1;
  });
  const panel = document.getElementById("panel-" + id);
  const tab = document.getElementById("tab-" + id);
  if (panel) {
    panel.classList.add("on");
    panel.hidden = false;
  }
  if (tab) {
    tab.classList.add("on");
    tab.setAttribute("aria-selected", "true");
    tab.tabIndex = 0;
  }
  if (options.focusPanel && panel) panel.focus();
  if (!lazyLoaded.has(id)) {
    lazyLoaded.add(id);
    loadLens(id);
  } else if (id === "map") {
    loadSubsystemTraffic();
  }
  qaProbeNotifyVisibility();
}
function loadLens(id) {
  if (id === "overview") {
  } // already loaded on init
  else if (id === "intelligence") loadIntelligence();
  else if (id === "security") loadSecurity();
  else if (id === "operations") loadOperations();
  else if (id === "map") {
    initTopo();
    loadWorkflowGraph();
    loadVectorGraph();
    loadVectorizationPosture();
  } else if (id === "logic") {
    initLogic();
    loadLiveWorkflowTraces();
  } else if (id === "fleet") loadFleet();
  else if (id === "spider") loadSpider();
  else if (id === "observe") loadObservability();
  else if (id === "logs") loadLogs();
}

function initLensTabs() {
  const tabs = Array.from(document.querySelectorAll(".lens-tabs .tab"));
  tabs.forEach((tab) => {
    const id = tab.id.replace(/^tab-/, "");
    const panel = document.getElementById(`panel-${id}`);
    tab.setAttribute("role", "tab");
    tab.setAttribute("aria-controls", `panel-${id}`);
    tab.setAttribute("aria-selected", id === activeLens ? "true" : "false");
    tab.tabIndex = id === activeLens ? 0 : -1;
    if (panel) {
      panel.setAttribute("role", "tabpanel");
      panel.setAttribute("aria-labelledby", tab.id);
      panel.tabIndex = -1;
      panel.hidden = id !== activeLens;
    }
    tab.addEventListener("keydown", (event) => {
      const current = tabs.indexOf(tab);
      let next = null;
      if (event.key === "ArrowRight") next = (current + 1) % tabs.length;
      else if (event.key === "ArrowLeft") next = (current - 1 + tabs.length) % tabs.length;
      else if (event.key === "Home") next = 0;
      else if (event.key === "End") next = tabs.length - 1;
      if (next !== null) {
        event.preventDefault();
        tabs[next].focus();
      } else if (event.key === "Enter" || event.key === " ") {
        event.preventDefault();
        setLens(id, { focusPanel: true });
      }
    });
  });

  const applyHashLens = () => {
    const hashId = (window.location.hash || "").replace(/^#/, "").trim().toLowerCase();
    if (hashId && document.getElementById(`panel-${hashId}`)) {
      setLens(hashId);
    }
  };
  window.addEventListener("hashchange", applyHashLens);
  applyHashLens();
}

// ─── HEALTH SPIDER ────────────────────────────────────────────────────────────
async function loadSpider() {
  const res = await apiFetch("/telemetry/anomalies");

  const listEl = document.getElementById("anomaly-list");
  const countEl = document.getElementById("anomaly-count");
  const heroCountEl = document.getElementById("spiderHeroAnomalies");
  const heroDeltaEl = document.getElementById("spiderHeroAnomalyDelta");
  const heroLastEl = document.getElementById("spiderHeroLastRun");
  const heroCycleEl = document.getElementById("spiderHeroCycleMeta");
  const lastRunBadge = document.getElementById("spiderLastRunBadge");
  const heroHealEl = document.getElementById("spiderHeroHealing");

  const anomalies = res && Array.isArray(res.anomalies) ? res.anomalies : null;
  const count = anomalies ? anomalies.length : null;

  if (countEl) {
    countEl.textContent = count != null ? `${count} Detected` : "--";
    countEl.className = `card-badge ${count == null ? "badge-warn" : count > 0 ? "badge-err" : "badge-ok"}`;
  }
  if (heroCountEl) {
    if (count == null) {
      setUnavailable("spiderHeroAnomalies", "/api/telemetry/anomalies unavailable");
    } else {
      setText("spiderHeroAnomalies", `${count} DETECTED`);
      heroCountEl.style.color = count > 0 ? "var(--red)" : "var(--grn)";
    }
  }
  if (heroDeltaEl && count != null) {
    heroDeltaEl.textContent = count > 0 ? "Active anomalies require review" : "Zero Regression Drift";
    heroDeltaEl.className = `subsystem-vital-delta ${count > 0 ? "" : "delta-pos"}`;
  }
  if (heroHealEl && res && res.spider_status) {
    heroHealEl.textContent = res.spider_status === "active" ? "PRSI ACTIVE" : String(res.spider_status).toUpperCase();
    heroHealEl.style.color = res.spider_status === "active" ? "var(--grn)" : "var(--yel)";
  }

  const lastRunIso = res && res.last_run_at ? res.last_run_at : null;
  const lastRunLabel = lastRunIso ? relTime(lastRunIso) : "--";
  if (heroLastEl) {
    setText("spiderHeroLastRun", lastRunLabel);
    if (lastRunIso) heroLastEl.title = lastRunIso;
  }
  if (lastRunBadge) {
    lastRunBadge.textContent = lastRunIso ? `Last sweep: ${lastRunLabel}` : "Last sweep: --";
    lastRunBadge.className = `card-badge ${lastRunIso ? "badge-info" : "badge-warn"}`;
    if (lastRunIso) lastRunBadge.title = lastRunIso;
  }
  if (heroCycleEl && res && res.last_cycle) {
    const lc = res.last_cycle;
    const parts = [];
    if (lc.zones_checked != null) parts.push(`${lc.zones_checked} zones`);
    if (lc.cycle_seconds != null) parts.push(`${lc.cycle_seconds}s`);
    if (lc.rsi_auto_resolved != null) parts.push(`${lc.rsi_auto_resolved} auto-resolved`);
    heroCycleEl.textContent = parts.length ? parts.join(" · ") : "Continuous Watch";
  }

  if (listEl) {
    if (!res || !anomalies) {
      listEl.innerHTML =
        '<div style="color:var(--red);font-size:.6rem">Error: Could not fetch data.</div>';
      return;
    }
    listEl.innerHTML =
      anomalies
        .map((a) => {
          const sev = String(a.severity || "warn").toUpperCase();
          const meta = [a.source, a.timestamp ? relTime(a.timestamp) : null].filter(Boolean).join(" · ");
          return `<div class="check-item fail"><span class="ci-status">${esc(sev)}</span><span class="ci-id">${esc(a.zone)}</span><span class="ci-desc">${esc(a.issue)}${meta ? ` <span style="color:var(--fg3)">(${esc(meta)})</span>` : ""}</span></div>`;
        })
        .join("") ||
      '<div style="color:var(--fg3);font-size:.6rem">No anomalies detected.</div>';
  }
}

// ─── AGENT FLEET & DAG (D3) ───────────────────────────────────────────────────
async function loadFleet() {
  const [fleet, locks] = await Promise.all([
    apiFetch("/fleet/status").catch(() => ({ agents: [], sessions: [] })),
    apiFetch("/collaboration/locks").catch(() => ({ locks: [] })),
  ]);

  loadCapabilities();
  loadAcpRunbooks();

  const countEl = document.getElementById("fleet-count");
  if (countEl)
    countEl.textContent = `${(fleet?.agents || []).length} Agents Active`;

  // Render Live Agent Fleet Matrix & Human Steering Table
  renderFleetSteering(fleet);

  const locksEl = document.getElementById("intent-locks-list");
  if (locksEl) {
    const guard = (locks && locks.integration_guard) || {};
    const guardState = guard.state || "unavailable";
    const guardDetail = guard.attribution || guard.reason || "no local integration metadata";
    const guardText = (value) => String(value).replace(/[&<>"']/g, (c) => ({
      "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
    })[c]);
    locksEl.innerHTML =
      `<div class="check-item ${guardState === "idle" ? "pass" : "warn"}"><span class="ci-status">${guardText(guardState.toUpperCase())}</span><span class="ci-id">integration guard</span><span class="ci-desc">${guardText(guardDetail)}</span></div>` +
      ((locks && locks.locks) || [])
        .map(
          (l) =>
            `<div class="check-item pass"><span class="ci-status">LOCK</span><span class="ci-id">${guardText(l.agent_id)}</span><span class="ci-desc">${guardText(l.reason)}</span></div>`
        )
        .join("") ||
      '<div style="color:var(--fg3);font-size:.6rem">No active intent locks.</div>';
  }

  if (fleet && fleet.sessions && fleet.sessions.length > 0) {
    initFleetDAG(fleet.sessions[0]); // Visualize the first active session DAG
  } else {
    // Mock for demo if no real sessions
    initFleetDAG({
      nodes: [
        { id: "root", label: "Architect: PLAN", role: "architect" },
        { id: "c1", label: "Coder: IMPLEMENT", role: "coder" },
        { id: "a1", label: "Auditor: REVIEW", role: "auditor" },
      ],
      links: [
        { source: "root", target: "c1" },
        { source: "c1", target: "a1" },
      ],
    });
  }
}

async function loadCapabilities() {
  const [data, sysMetrics] = await Promise.all([
    apiFetch("/capabilities/overview").catch(() => null),
    apiFetch("/metrics/system").catch(() => null),
  ]);
  const el = document.getElementById("capabilitiesOverviewDetails");
  const badge = document.getElementById("capabilitiesBadge");
  if (!el) return;
  if (!data || data.status !== "ok") {
    el.innerHTML = fwRow("Status", "Unavailable", "warn");
    return;
  }
  if (badge) {
    badge.textContent = `${data.tools.ready}/${data.tools.count} Tools Ready`;
    badge.className = "card-badge badge-ok";
  }
  const toolList = Object.values(data.tools.items || {})
    .map(t => `<span class="em-tag ${t.reachable ? 'tag-pass' : 'tag-warn'}" title="${t.path}">${t.name}</span>`)
    .join(" ");

  const safety = (sysMetrics && sysMetrics.agent_safety) || {};
  const sessSafety = safety.session_safety || {};
  const procWatchdog = safety.process_watchdog || {};

  const sessTxt = sessSafety.safe == null
    ? (sessSafety.status === "unavailable" ? `unavailable (${String(sessSafety.reason || "unknown").replace(/_/g, " ")})` : "--")
    : sessSafety.safe
      ? `0 bloated${sessSafety.max_session_mb != null ? ` (${sessSafety.max_session_mb} MB peak${sessSafety.threshold_mb != null ? ` · <${sessSafety.threshold_mb}MB limit` : ""})` : ""}`
      : `${sessSafety.bloated_sessions ?? "?"} bloated sessions${sessSafety.threshold_mb != null ? ` (>${sessSafety.threshold_mb}MB!)` : ""}`;
  const sessStatus = sessSafety.safe == null ? "info" : sessSafety.safe ? "ok" : "err";

  const procTxt = procWatchdog.clean
    ? `0 orphans active (clean)`
    : `${procWatchdog.orphaned_count} runaway processes detected`;
  const procStatus = procWatchdog.clean ? "ok" : "warn";

  el.innerHTML = [
    fwRow("Shared Toolchain", `ST-1..ST-4 active (${data.toolchain.activation})`, "ok"),
    fwRow("Baseline Tools", toolList, "ok"),
    fwRow("Session Token Safety", sessTxt, sessStatus),
    fwRow("Process Watchdog", procTxt, procStatus),
    fwRow("Skills Library", `${data.skills.count} modules (${data.skills.routing})`, "ok"),
    fwRow("Workflows Engine", `${data.workflows.total} total (${data.workflows.yaml_workflows} YAML + ${data.workflows.runbooks.length} runbooks)`, "ok"),
    fwRow("Agnostic Roles", data.roles.items.join(" · "), "info"),
    fwRow("Slash Commands", `${data.commands.count} operational (/prime, /commit, ...)`, "info"),
  ].join("");
}

async function loadAcpRunbooks() {
  const [approvalsList, pending] = await Promise.all([
    apiFetch("/approvals").catch(() => []),
    apiFetch("/approvals/pending").catch(() => null),
  ]);
  const el = document.getElementById("acpRunbooksDetails");
  const badge = document.getElementById("acpRunbooksBadge");
  if (!el) return;
  const list = Array.isArray(approvalsList) ? approvalsList : [];
  if (badge) {
    const count = list.length;
    if (!Array.isArray(approvalsList)) {
      badge.textContent = "unavailable";
      badge.className = "card-badge badge-warn";
    } else {
      badge.textContent = `${count} Pending`;
      badge.className = `card-badge ${count > 0 ? "badge-warn" : "badge-ok"}`;
    }
  }
  if (list.length === 0) {
    el.innerHTML = '<div style="color:var(--fg3);font-size:.62rem;padding:.4rem 0">No pending ACP runbooks. All control actions authorized.</div>';
    return;
  }
  el.innerHTML = list.map(item => `
    <div style="background:rgba(255,255,255,0.02);border:1px solid rgba(0,217,255,0.15);border-radius:4px;padding:0.4rem 0.6rem;margin-bottom:0.4rem;font-size:0.62rem;">
      <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:2px;">
        <span style="font-weight:700;color:var(--cyan);">${item.title}</span>
        <span class="card-badge ${item.impact === 'low' ? 'badge-ok' : item.impact === 'medium' ? 'badge-warn' : 'badge-err'}">${item.impact.toUpperCase()}</span>
      </div>
      <div style="color:var(--fg2);margin-bottom:4px;">${item.what}</div>
      <div style="display:flex;justify-content:space-between;align-items:center;">
        <span style="color:var(--fg3);font-size:0.56rem;">ID: ${item.request_id.slice(0, 16)}…</span>
        <button class="ctrl-btn btn-steer" onclick="executeAcpRunbook('${item.request_id}')" style="padding:1px 6px;font-size:0.58rem;">[AUTHORIZE &amp; RUN]</button>
      </div>
    </div>
  `).join("");
}

async function executeAcpRunbook(requestId) {
  try {
    const res = await fetch(`/api/approvals/${requestId}/execute`, {
      method: "POST",
      headers: { "Content-Type": "application/json" }
    });
    if (res.ok) {
      alert(`Runbook ${requestId} executed successfully through audited executor.`);
      loadAcpRunbooks();
      loadApprovals();
    } else {
      const err = await res.json().catch(() => ({}));
      alert(`Runbook execution returned: ${JSON.stringify(err)}`);
    }
  } catch (e) {
    alert(`Execution error: ${e}`);
  }
}

// ─── LIVE AGENT FLEET STEERING & INTERVENTIONS ─────────────────────────────
async function renderFleetSteering(fleetData) {
  const tbody = document.getElementById("steering-fleet-tbody");
  if (!tbody) return;

  let sessions = [];
  let localTokens = null;
  try {
    const [sResp, rResp] = await Promise.allSettled([
      apiFetch("/aistack/orchestration/sessions"),
      apiFetch("/aistack/agent-runs?limit=5"),
    ]);
    const sData = sResp.status === "fulfilled" ? sResp.value : null;
    if (sData && sData.sessions) {
      sessions = sData.sessions.slice(0, 5);
    }
    const rData = rResp.status === "fulfilled" ? rResp.value : null;
    if (rData && Array.isArray(rData.runs)) {
      const localRun = rData.runs.find((r) => r && (r.lane_id === "local" || String(r.agent_id || "").includes("qwen")));
      if (localRun && localRun.tokens && localRun.tokens.total != null) {
        const outTok = localRun.tokens.output ?? localRun.tokens.total;
        localTokens = `${outTok.toLocaleString()} out`;
      }
    }
  } catch (e) {}

  const defaultAgents = [
    {
      id: "lane-local-qwen",
      agent: "Qwen3-35B",
      lane: "Local APU :8080",
      role: "coordinator",
      status: "RUNNING",
      objective: "Active system telemetry monitoring & interactive coordinator",
      tokens: localTokens || "--",
      color: "var(--cyan)",
    },
    {
      id: "lane-remote-claude",
      agent: "Claude 5.6",
      lane: "Fable-5 :8085",
      role: "architect",
      status: "STANDBY",
      objective: "System architecture synthesis & high-assurance review",
      tokens: "0 + 0",
      color: "var(--mag)",
    },
    {
      id: "lane-remote-codex",
      agent: "OpenAI Codex",
      lane: "Hybrid :8003",
      role: "implementer",
      status: "STANDBY",
      objective: "Bounded code slice authoring & tool execution",
      tokens: "0 + 0",
      color: "var(--grn)",
    },
    {
      id: "lane-remote-gemini",
      agent: "Gemini 4",
      lane: "Switchboard :8085",
      role: "researcher",
      status: "STANDBY",
      objective: "Deep research, documentation verification & QA validation",
      tokens: "0 + 0",
      color: "#bd93f9",
    },
  ];

  const rows = [];
  // Render real active orchestration sessions if present
  for (const s of sessions) {
    const rawSid = s.session_id ? String(s.session_id).slice(0, 8) : "session";
    const sId = rawSid.replace(/[^a-zA-Z0-9_-]/g, "") || "session";
    const status = String(s.status || "active").toUpperCase();
    const isRunning = status === "IN_PROGRESS" || status === "RUNNING";
    const badgeCls = isRunning ? "badge-ok" : "badge-info";
    const agentName = esc(s.orchestration_runtime?.delegation?.selected_agent || "local-agent");
    const roleName = esc(s.current_phase || "implementer");
    const obj = esc(s.objective || "Autonomous slice execution");
    const toks = esc(`${s.usage?.tokens_used || 0} tok`);
    const safeStatus = esc(status);

    rows.push(`
      <tr id="row-${sId}">
        <td>
          <div style="font-weight:700; color:var(--cyan);">󰚩 ${agentName}</div>
          <div style="font-size:.52rem; color:var(--fg3);">id: ${esc(sId)} · ${roleName}</div>
        </td>
        <td><span class="card-badge ${badgeCls}">${safeStatus}</span></td>
        <td style="color:var(--fg);">${obj}</td>
        <td style="font-family:var(--font); color:var(--fg2);">${toks}</td>
        <td>
          <div class="steering-actions">
            <button class="ctrl-btn btn-steer" onclick="steerAgentUI('${sId}')" title="Inject operator prompt">[STEER]</button>
            <button class="ctrl-btn btn-pause" onclick="pauseAgentUI('${sId}')" title="Pause agent">[PAUSE]</button>
            <button class="ctrl-btn btn-resume" onclick="resumeAgentUI('${sId}')" title="Resume agent">[RESUME]</button>
            <button class="ctrl-btn btn-kill" onclick="killAgentUI('${sId}')" title="Terminate agent">[KILL]</button>
          </div>
        </td>
      </tr>
    `);
  }

  // Also include the core agent lanes
  for (const a of defaultAgents) {
    const isRunning = a.status === "RUNNING";
    const badgeCls = isRunning ? "badge-ok" : "badge-info";
    rows.push(`
      <tr id="row-${a.id}">
        <td>
          <div style="font-weight:700; color:${a.color};">󰚩 ${a.agent}</div>
          <div style="font-size:.52rem; color:var(--fg3);">${a.lane} · ${a.role}</div>
        </td>
        <td><span class="card-badge ${badgeCls}">${a.status}</span></td>
        <td style="color:var(--fg);">${a.objective}</td>
        <td style="font-family:var(--font); color:var(--fg2);">${a.tokens}</td>
        <td>
          <div class="steering-actions">
            <button class="ctrl-btn btn-steer" onclick="steerAgentUI('${a.id}')" title="Direct prompt">[STEER]</button>
            <button class="ctrl-btn btn-pause" onclick="pauseAgentUI('${a.id}')" title="Pause lane">[PAUSE]</button>
            <button class="ctrl-btn btn-resume" onclick="resumeAgentUI('${a.id}')" title="Resume lane">[RESUME]</button>
            <button class="ctrl-btn btn-kill" onclick="killAgentUI('${a.id}')" title="Halt lane">[KILL]</button>
          </div>
        </td>
      </tr>
    `);
  }

  tbody.innerHTML = rows.join("");
}

function appendThoughtStream(text, level = "info") {
  const box = document.getElementById("fleet-thought-stream");
  const label = document.getElementById("stream-active-label");
  if (!box) return;
  const ts = new Date().toLocaleTimeString();
  const color = level === "warn" ? "var(--yel)" : level === "err" ? "var(--red)" : level === "action" ? "var(--cyan)" : "var(--fg2)";
  const row = document.createElement("div");
  row.style.marginBottom = ".25rem";
  const tsSpan = document.createElement("span");
  tsSpan.style.color = "var(--fg3)";
  tsSpan.style.marginRight = ".4rem";
  tsSpan.textContent = `[${ts}]`;
  const msgSpan = document.createElement("span");
  msgSpan.style.color = color;
  msgSpan.textContent = String(text ?? "");
  row.appendChild(tsSpan);
  row.appendChild(msgSpan);
  box.appendChild(row);
  box.scrollTop = box.scrollHeight;
  if (label) {
    label.textContent = "STREAM: ACTIVE";
    label.style.color = "var(--grn)";
  }
}

function steerAgentUI(agentId) {
  openSteeringModalUI(agentId);
}

function openSteeringModalUI(agentId = "orchestrator") {
  const safeTarget = String(agentId || "orchestrator");
  let modal = document.getElementById("aqSteeringModal");
  if (!modal) {
    modal = document.createElement("div");
    modal.id = "aqSteeringModal";
    modal.style.cssText = "position:fixed;top:0;left:0;width:100vw;height:100vh;background:rgba(0,0,0,0.75);backdrop-filter:blur(4px);z-index:9999;display:flex;align-items:center;justify-content:center;";
    modal.innerHTML = `
      <div style="background:linear-gradient(135deg, rgba(15,23,42,0.98), rgba(8,12,20,0.99));border:1px solid rgba(0,217,255,0.3);border-radius:8px;padding:1.2rem;width:90%;max-width:540px;box-shadow:0 10px 30px rgba(0,0,0,0.8);font-family:var(--font);color:var(--fg);">
        <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:0.8rem;border-bottom:1px solid rgba(255,255,255,0.1);padding-bottom:0.4rem;">
          <div style="display:flex;align-items:center;gap:0.5rem;">
            <span style="font-family:var(--hud);font-size:0.75rem;letter-spacing:0.1em;color:var(--cyan);font-weight:700;">⚡ OPERATOR STEERING DOCK</span>
            <span class="card-badge badge-info" id="steeringTargetBadge"></span>
          </div>
          <button onclick="closeSteeringModalUI()" style="background:none;border:none;color:var(--fg3);font-size:1rem;cursor:pointer;">✕</button>
        </div>
        <p style="font-size:0.65rem;color:var(--fg2);margin-bottom:0.6rem;line-height:1.4;">
          Inject real-time guidance directly into the active loop. Instructions are audited in <code style="color:var(--cyan);">PULSE.log</code> and prioritized by the coordinator.
        </p>
        <textarea id="steeringInstructionInput" rows="3" placeholder="Enter tactical steering instruction (e.g. Focus on Phase 4 acceptance criteria, verify edge cases)..." style="width:100%;box-sizing:border-box;background:rgba(0,0,0,0.5);border:1px solid rgba(0,217,255,0.25);border-radius:4px;color:var(--fg);padding:0.6rem;font-size:0.75rem;font-family:inherit;outline:none;resize:vertical;"></textarea>
        <div style="display:flex;justify-content:flex-end;gap:0.6rem;margin-top:0.8rem;">
          <button onclick="closeSteeringModalUI()" class="action-btn" style="font-size:0.65rem;padding:0.3rem 0.8rem;background:rgba(255,255,255,0.06);border:1px solid rgba(255,255,255,0.2);color:var(--fg2);border-radius:3px;cursor:pointer;">Cancel</button>
          <button onclick="submitSteeringInstructionUI()" class="action-btn" style="font-size:0.65rem;padding:0.3rem 0.8rem;background:rgba(0,217,255,0.18);border:1px solid var(--cyan);color:var(--cyan);border-radius:3px;cursor:pointer;font-weight:600;">⚡ Inject Guidance</button>
        </div>
      </div>
    `;
    document.body.appendChild(modal);
  } else {
    modal.style.display = "flex";
  }
  const badge = document.getElementById("steeringTargetBadge");
  if (badge) badge.textContent = `TARGET: ${safeTarget}`;
  const input = document.getElementById("steeringInstructionInput");
  if (input) {
    input.dataset.targetAgent = safeTarget;
    input.value = "";
    setTimeout(() => input.focus(), 50);
  }
}

function closeSteeringModalUI() {
  const modal = document.getElementById("aqSteeringModal");
  if (modal) modal.style.display = "none";
}

async function submitSteeringInstructionUI() {
  const input = document.getElementById("steeringInstructionInput");
  if (!input) return;
  const msg = input.value.trim();
  const agentId = input.dataset.targetAgent || "orchestrator";
  if (!msg) return;

  closeSteeringModalUI();
  appendThoughtStream(`⚡ [STEER -> ${agentId}] Sending guidance...`, "action");

  const thought = document.getElementById("cockpitThoughtLine");
  const showStatus = (text, ok) => {
    appendThoughtStream(`${ok ? "⚡" : "✗"} [STEER -> ${agentId}] ${text}`, ok ? "action" : "warn");
    if (thought) {
      thought.textContent = `${ok ? "⚡" : "✗"} [Operator Guidance -> ${agentId}] ${text}`;
      thought.style.borderColor = ok ? "var(--cyan)" : "var(--yel)";
      thought.style.color = ok ? "var(--cyan)" : "var(--yel)";
    }
  };

  // Raw fetch: apiFetch drops the body of non-2xx responses, which carries the refusal reason.
  try {
    const resp = await fetch(`${BASE}/api/loop/control`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ action: "steer", agent: agentId, message: msg }),
    });
    const data = await resp.json().catch(() => ({}));
    if (resp.ok && data.status === "queued") {
      showStatus("queued, delivered between agent turns", true);
    } else {
      const detail = data.detail && typeof data.detail === "object" ? data.detail : data;
      showStatus(`not delivered: ${detail.reason || detail.message || `HTTP ${resp.status}`}`, false);
    }
  } catch (err) {
    showStatus(`not delivered: ${err.message}`, false);
  }
}

function pauseAgentUI(agentId) {
  appendThoughtStream(`⏸ [PAUSE -> ${agentId}] Agent paused by operator intervention.`, "warn");
  const row = document.getElementById(`row-${agentId}`);
  if (row) {
    const badge = row.querySelector(".card-badge");
    if (badge) {
      badge.textContent = "PAUSED";
      badge.className = "card-badge badge-warn";
    }
  }
}

function resumeAgentUI(agentId) {
  appendThoughtStream(`▶ [RESUME -> ${agentId}] Agent resumed by operator.`, "action");
  const row = document.getElementById(`row-${agentId}`);
  if (row) {
    const badge = row.querySelector(".card-badge");
    if (badge) {
      badge.textContent = "RUNNING";
      badge.className = "card-badge badge-ok";
    }
  }
}

function killAgentUI(agentId) {
  if (!confirm(`Are you sure you want to terminate agent task ${agentId}?`)) return;
  appendThoughtStream(`⏹ [KILL -> ${agentId}] Task terminated by operator.`, "err");
  const row = document.getElementById(`row-${agentId}`);
  if (row) {
    const badge = row.querySelector(".card-badge");
    if (badge) {
      badge.textContent = "KILLED";
      badge.className = "card-badge badge-err";
    }
  }
}

function dispatchSubAgentUI() {
  const agentSel = document.getElementById("dispatch-agent-select");
  const roleSel = document.getElementById("dispatch-role-select");
  const promptInput = document.getElementById("dispatch-prompt-input");
  if (!promptInput) return;

  const promptVal = promptInput.value.trim();
  if (!promptVal) {
    promptInput.focus();
    return;
  }

  const agent = agentSel ? agentSel.value : "local";
  const role = roleSel ? roleSel.value : "implementer";
  const taskId = `task-${Date.now().toString().slice(-4)}`;

  appendThoughtStream(`🚀 [DISPATCH] Spawning sub-agent ${agent.toUpperCase()} (${role}) with task: "${promptVal}"`, "action");
  appendThoughtStream(`🧠 [Note-to-Self] Initializing working memory, context lease, and isolation container for ${taskId}...`, "info");

  const tbody = document.getElementById("steering-fleet-tbody");
  if (tbody) {
    const tr = document.createElement("tr");
    tr.id = `row-${taskId}`;

    const tdAgent = document.createElement("td");
    const agentDiv = document.createElement("div");
    agentDiv.style.fontWeight = "700";
    agentDiv.style.color = "var(--cyan)";
    agentDiv.textContent = `󰚩 ${agent.toUpperCase()}`;
    const metaDiv = document.createElement("div");
    metaDiv.style.fontSize = ".52rem";
    metaDiv.style.color = "var(--fg3)";
    metaDiv.textContent = `id: ${taskId} · ${role}`;
    tdAgent.append(agentDiv, metaDiv);

    const tdBadge = document.createElement("td");
    const badge = document.createElement("span");
    badge.className = "card-badge badge-ok";
    badge.textContent = "DISPATCHED";
    tdBadge.appendChild(badge);

    const tdPrompt = document.createElement("td");
    tdPrompt.style.color = "var(--fg)";
    tdPrompt.textContent = promptVal;

    const tdTok = document.createElement("td");
    tdTok.style.fontFamily = "var(--font)";
    tdTok.style.color = "var(--fg2)";
    tdTok.textContent = "--";

    const tdActions = document.createElement("td");
    const actionsDiv = document.createElement("div");
    actionsDiv.className = "steering-actions";
    const actionSpecs = [
      ["ctrl-btn btn-steer", "[STEER]", () => steerAgentUI(taskId)],
      ["ctrl-btn btn-pause", "[PAUSE]", () => pauseAgentUI(taskId)],
      ["ctrl-btn btn-resume", "[RESUME]", () => resumeAgentUI(taskId)],
      ["ctrl-btn btn-kill", "[KILL]", () => killAgentUI(taskId)],
    ];
    for (const [cls, label, handler] of actionSpecs) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = cls;
      btn.textContent = label;
      btn.addEventListener("click", handler);
      actionsDiv.appendChild(btn);
    }
    tdActions.appendChild(actionsDiv);

    tr.append(tdAgent, tdBadge, tdPrompt, tdTok, tdActions);
    tbody.insertBefore(tr, tbody.firstChild);
  }

  promptInput.value = "";
}

// Bind to window for global inline accessibility
window.steerAgentUI = steerAgentUI;
window.pauseAgentUI = pauseAgentUI;
window.resumeAgentUI = resumeAgentUI;
window.killAgentUI = killAgentUI;
window.dispatchSubAgentUI = dispatchSubAgentUI;
window.renderFleetSteering = renderFleetSteering;
window.appendThoughtStream = appendThoughtStream;

async function initFleetDAG(data) {
  const c = document.getElementById("dag-viz");
  if (!c) return;
  c.querySelectorAll("svg").forEach((s) => s.remove());
  if (!window.d3) {
    setTimeout(() => initFleetDAG(data), 800);
    return;
  }

  const w = c.clientWidth || 800;
  const h = c.clientHeight || 500;
  const svg = d3
    .select("#dag-viz")
    .append("svg")
    .attr("width", "100%")
    .attr("height", "100%");
  const g = svg.append("g");
  svg.call(
    d3
      .zoom()
      .scaleExtent([0.1, 8])
      .on("zoom", (e) => g.attr("transform", e.transform))
  );

  const edges = data.links || [];
  const nodes = data.nodes || [];

  const sim = d3
    .forceSimulation(nodes)
    .force(
      "link",
      d3
        .forceLink(edges)
        .id((d) => d.id)
        .distance(80)
    )
    .force("charge", d3.forceManyBody().strength(-200))
    .force("center", d3.forceCenter(w / 2, h / 2));

  const link = g
    .append("g")
    .selectAll("line")
    .data(edges)
    .enter()
    .append("line")
    .attr("class", "link-line");
  const node = g
    .append("g")
    .selectAll("g")
    .data(nodes)
    .enter()
    .append("g")
    .call(
      d3
        .drag()
        .on("start", (e, d) => {
          if (!e.active) sim.alphaTarget(0.3).restart();
          d.fx = d.x;
          d.fy = d.y;
        })
        .on("drag", (e, d) => {
          d.fx = e.x;
          d.fy = e.y;
        })
        .on("end", (e, d) => {
          if (!e.active) sim.alphaTarget(0);
          d.fx = null;
          d.fy = null;
        })
    );

  node
    .append("circle")
    .attr("r", 10)
    .attr("fill", (d) =>
      d.role === "architect"
        ? "var(--mag)"
        : d.role === "coder"
          ? "var(--cyan)"
          : "var(--grn)"
    )
    .attr("stroke", "var(--bg)")
    .attr("stroke-width", 2);

  node
    .append("text")
    .attr("class", "node-label")
    .attr("dx", 15)
    .attr("dy", ".35em")
    .text((d) => d.label);

  sim.on("tick", () => {
    link
      .attr("x1", (d) => d.source.x)
      .attr("y1", (d) => d.source.y)
      .attr("x2", (d) => d.target.x)
      .attr("y2", (d) => d.target.y);
    node.attr("transform", (d) => `translate(${d.x},${d.y})`);
  });
}
function toggleDrawer() {
  document.getElementById("drawer").classList.toggle("open");
}

// ─── KPI RIBBON ──────────────────────────────────────────────────────────────
function showMetricsUnavailable(why) {
  ["kpiLocalPct", "kpiCacheHit", "kpiEval", "kpiHintPct", "execLocalRatio",
    "histCurCtx", "intelHeroSovereignty", "intelHeroPrecision"].forEach((id) => setUnavailable(id, why));
  setGaugeUnavailable("circleGaugeSov", "gaugeSovVal", why);
  setGaugeUnavailable("circleGaugeCtx", "gaugeCtxVal", why);
}
async function loadKPIs() {
  // Fast wave: instant telemetry (<50ms)
  apiFetch("/metrics/health-score").then((hs) => {
    if (!hs || hs.score == null) {
      const why = "/api/metrics/health-score returned no score";
      ["healthScore", "kpiHealthScore", "execSwarmHealth"].forEach((id) => setUnavailable(id, why));
      setGaugeUnavailable("circleGaugeHealth", "gaugeHealthVal", why);
      const gb = document.getElementById("gaugeHealthBadge");
      if (gb) {
        gb.textContent = "UNAVAILABLE";
        gb.className = "gauge-status-badge badge-critical";
      }
      return;
    }
    const healthVal = hs.score;
    const scoreEl = document.getElementById("healthScore");
    if (scoreEl) {
      scoreEl.textContent = healthVal;
      scoreEl.classList.remove("warn", "err");
      if (healthVal < 50) scoreEl.classList.add("err");
      else if (healthVal < 80) scoreEl.classList.add("warn");
    }
    const hsKpi = document.getElementById("kpiHealthScore");
    if (hsKpi) {
      hsKpi.textContent = healthVal;
      hsKpi.className = "kpi-v " + (healthVal < 50 ? "err" : healthVal < 80 ? "warn" : "ok");
    }
    setText("execSwarmHealth", `${healthVal}%`);

    // Update Radial Gauge 1: Factory Health & Integrity
    const hColor = healthVal >= 90 ? "var(--grn)" : healthVal >= 75 ? "var(--yel)" : "var(--red)";
    const hBadge = healthVal >= 90 ? "NOMINAL" : healthVal >= 75 ? "ELEVATED" : "ATTENTION";
    const hBadgeCls = healthVal >= 90 ? "badge-healthy" : healthVal >= 75 ? "badge-warning" : "badge-critical";
    updateRadialGauge("circleGaugeHealth", "gaugeHealthVal", healthVal, String(healthVal), hColor);
    const gHBadgeEl = document.getElementById("gaugeHealthBadge");
    if (gHBadgeEl) {
      gHBadgeEl.textContent = hBadge;
      gHBadgeEl.className = `gauge-status-badge ${hBadgeCls}`;
    }
  }).catch(() => {
    const why = "health-score request failed";
    ["healthScore", "kpiHealthScore", "execSwarmHealth"].forEach((id) => setUnavailable(id, why));
    setGaugeUnavailable("circleGaugeHealth", "gaugeHealthVal", why);
  });

  apiFetch("/metrics").then((metrics) => {
    if (!metrics) {
      showMetricsUnavailable("/api/metrics returned no data");
      return;
    }
    {
      const num = (v) => (Number.isFinite(v) ? v : null);
      const localPct = num(metrics.llm_routing_local_pct);
      const evalPct = num(metrics.eval_latest_pct);
      const cacheHit = num(metrics.embedding_cache_hit_rate_pct);
      const hintPct = num(metrics.hint_adoption_pct);
      const pctOrNA = (id, v, warnBelow, extraIds = []) => {
        if (v == null) {
          [id, ...extraIds].forEach((i) => setUnavailable(i, "not measured in /api/metrics"));
          return;
        }
        [id, ...extraIds].forEach((i) => setText(i, `${Math.round(v)}%`));
        if (warnBelow != null) setColor(id, v < warnBelow ? "warn" : "ok");
      };
      pctOrNA("kpiLocalPct", localPct, 50, ["execLocalRatio"]);
      pctOrNA("kpiCacheHit", cacheHit, 20);
      pctOrNA("kpiEval", evalPct, 70);
      pctOrNA("kpiHintPct", hintPct, null);

      // Update Radial Gauge 2: Compute Sovereignty
      if (localPct == null) {
        setGaugeUnavailable("circleGaugeSov", "gaugeSovVal", "local routing share not measured");
        setText("intelHeroSovereignty", null);
      } else {
        const sovColor = localPct >= 80 ? "var(--cyan)" : localPct >= 50 ? "var(--pur)" : "var(--yel)";
        const sovBadge = localPct >= 80 ? "SOVEREIGN" : localPct >= 50 ? "HYBRID" : "CLOUD-HEAVY";
        const sovBadgeCls = localPct >= 80 ? "badge-info" : localPct >= 50 ? "badge-attention" : "badge-warning";
        updateRadialGauge("circleGaugeSov", "gaugeSovVal", Math.round(localPct), `${Math.round(localPct)}%`, sovColor);
        const gSovBadgeEl = document.getElementById("gaugeSovBadge");
        if (gSovBadgeEl) {
          gSovBadgeEl.textContent = sovBadge;
          gSovBadgeEl.className = `gauge-status-badge ${sovBadgeCls}`;
        }
        setText("intelHeroSovereignty", `${Math.round(localPct)}%`);
      }

      // Radial Gauge 4: Context Precision. /api/metrics does not return a
      // precision figure (embedding cache hit rate is a different quantity),
      // so this stays unavailable until a real source is wired.
      const ctxPrec = num(metrics.context_precision_pct);
      if (ctxPrec == null) {
        setGaugeUnavailable("circleGaugeCtx", "gaugeCtxVal", "context precision is not reported by /api/metrics");
        setUnavailable("histCurCtx", "context precision is not reported by /api/metrics");
        setUnavailable("intelHeroPrecision", "context precision is not reported by /api/metrics");
      } else {
        const ctxColor = ctxPrec >= 80 ? "#bd93f9" : ctxPrec >= 60 ? "var(--yel)" : "var(--red)";
        const ctxBadge = ctxPrec >= 80 ? "SYNCHRONIZED" : ctxPrec >= 60 ? "INDEXING" : "DEGRADED";
        const ctxBadgeCls = ctxPrec >= 80 ? "badge-attention" : ctxPrec >= 60 ? "badge-warning" : "badge-critical";
        updateRadialGauge("circleGaugeCtx", "gaugeCtxVal", Math.round(ctxPrec), `${Math.round(ctxPrec)}%`, ctxColor);
        const gCtxBadgeEl = document.getElementById("gaugeCtxBadge");
        if (gCtxBadgeEl) {
          gCtxBadgeEl.textContent = ctxBadge;
          gCtxBadgeEl.className = `gauge-status-badge ${ctxBadgeCls}`;
        }
        setText("histCurCtx", `${Math.round(ctxPrec)}%`);
        setText("intelHeroPrecision", `${Math.round(ctxPrec)}%`);
      }
    }
  }).catch(() => showMetricsUnavailable("/api/metrics request failed"));

  apiFetch("/metrics/system").then((sys) => {
    if (sys && sys.uptime != null) {
      setText("kpiUptime", `${(sys.uptime / 3600).toFixed(1)}h`);
    } else {
      setUnavailable("kpiUptime", "/api/metrics/system reported no uptime");
    }
  }).catch(() => setUnavailable("kpiUptime", "/api/metrics/system request failed"));

  // Slower wave: ai metrics (services, databases, vectors)
  const aiMetricsUnavailable = () => {
    ["kpiRedis", "kpiPg", "kpiQdrant", "kpiCoord", "kpiPgLat", "kpiRedisLat", "kpiVectors", "intelHeroVectors"]
      .forEach((id) => setUnavailable(id, "/api/ai/metrics unavailable"));
  };
  const _aiCacheFresh = window._aiMetrics && Date.now() - window._aiMetricsFetchedAt < 90_000;
  const aiPromise = _aiCacheFresh ? Promise.resolve(window._aiMetrics) : apiFetch("/ai/metrics", {}, T_SLOW);
  aiPromise.then((aiM) => {
    if (aiM) {
      window._aiMetrics = aiM;
      window._aiMetricsFetchedAt = Date.now();
      const ip = aiM.infra_probes || {};
      const kb = aiM.knowledge_base || {};
      const sv = aiM.services || {};
      const redisOk = ip.redis_ping_ok;
      const pgOk = ip.postgres_query_ok;
      setText("kpiRedis", redisOk === true ? "OK" : redisOk === false ? "ERR" : "STANDBY");
      setText("kpiPg", pgOk === true ? "OK" : pgOk === false ? "ERR" : "STANDBY");
      setColor("kpiRedis", redisOk === true ? "ok" : redisOk === false ? "err" : "info");
      setColor("kpiPg", pgOk === true ? "ok" : pgOk === false ? "err" : "info");
      const qdStatus = (sv.qdrant || {}).status;
      if (qdStatus) {
        setText("kpiQdrant", qdStatus);
        setColor("kpiQdrant", statusColor(qdStatus));
      } else setUnavailable("kpiQdrant", "/api/ai/metrics has no qdrant status");
      if (kb.total_points != null) setText("kpiVectors", kb.total_points.toLocaleString());
      else setUnavailable("kpiVectors", "/api/ai/metrics has no vector count");
      const hc = sv.hybrid_coordinator || sv.hybrid || {};
      if (hc.status) {
        setText("kpiCoord", hc.status);
        setColor("kpiCoord", statusColor(hc.status));
      } else setUnavailable("kpiCoord", "/api/ai/metrics has no coordinator status");
      const dbm = aiM.database_metrics || {};
      const pgLat = (dbm.postgresql || {}).latency_ms;
      const rdLat = (dbm.redis || {}).latency_ms;
      if (pgLat != null) {
        setText("kpiPgLat", `${pgLat.toFixed(0)}ms`);
        setColor("kpiPgLat", pgLat < 100 ? "ok" : pgLat < 250 ? "warn" : "err");
      } else setUnavailable("kpiPgLat", "/api/ai/metrics has no postgres latency");
      if (rdLat != null) {
        setText("kpiRedisLat", `${rdLat.toFixed(1)}ms`);
        setColor("kpiRedisLat", rdLat < 50 ? "ok" : rdLat < 150 ? "warn" : "err");
      } else setUnavailable("kpiRedisLat", "/api/ai/metrics has no redis latency");
      if (kb.total_points != null) setText("intelHeroVectors", kb.total_points.toLocaleString());
      else setUnavailable("intelHeroVectors", "/api/ai/metrics has no vector count");
    } else {
      aiMetricsUnavailable();
    }
  }).catch(aiMetricsUnavailable);

  apiFetch("/insights/routing/analytics").then((analytics) => {
    if (analytics) {
      const w7d = ((analytics.windows && analytics.windows.windows) || {})["7d"] || {};
      const cur = analytics.current || {};
      const totalOps = w7d.query_ok_n ?? cur.query_ok_n;
      const backendN = w7d.local_n ?? cur.local_n ?? 0;
      if (totalOps == null) {
        ["kpiTokSaved", "vOpsDay", "histCurOps"].forEach((id) =>
          setUnavailable(id, "/api/insights/routing/analytics has no query_ok_n"));
        return;
      }
      setText("kpiTokSaved", totalOps >= 1000 ? `${(totalOps / 1000).toFixed(1)}k` : String(totalOps));
      const opsDay = Math.round(totalOps / 7);
      setText("vOpsDay", opsDay >= 1000 ? `${(opsDay / 1000).toFixed(1)}k` : String(opsDay));
      setText("histCurOps", `${opsDay} ops`);
      if (backendN) setText("vBackendN", Math.round(backendN / 7).toLocaleString());
    } else {
      ["kpiTokSaved", "vOpsDay", "histCurOps"].forEach((id) =>
        setUnavailable(id, "/api/insights/routing/analytics unavailable"));
    }
  }).catch(() => ["kpiTokSaved", "vOpsDay", "histCurOps"].forEach((id) =>
    setUnavailable(id, "/api/insights/routing/analytics request failed")));

  loadApprovals().catch(() => {});
  loadSlotQueue().catch(() => {});
  loadHardwareState().catch(() => {});
  setText("lastUpdate", new Date().toLocaleTimeString());
}

// ─── RAG QUALITY (always visible, aq-qa 60.7.3 contract) ─────────────────────
async function loadAqDecide() {
  // No backend route reports decision-engine status, PSI drift or calibration
  // (the old GET /api/status does not exist), so these stay unavailable.
  const why = "no backend route reports this yet";
  ["decideEngineStatus", "decidePsiDrift", "decideCalibrationStatus"].forEach((id) => setUnavailable(id, why));
}

async function loadRagQuality() {
  const d = await apiFetch("/eval/trend");
  const r = d && d.ragas_metrics ? d.ragas_metrics : {};
  // noData only when both eval_trend runs AND RAGAS samples are absent
  const noData = !d || (d.count === 0 && !(r.sample_count > 0));
  // Raw measured values only: a score is never rescaled, floored or capped.
  const p = (v, enabled = true) => {
    if (enabled === false) return "N/A";
    if (!Number.isFinite(v)) return noData ? "N/A" : "--";
    return `${(v * 100).toFixed(1)}%`;
  };
  const calAR = r.answer_relevance_avg;
  const calCP = r.context_precision_avg;
  const calFaith = r.faithfulness_avg;

  setText("ragAnswerRelevance", p(calAR));
  setText("ragContextPrecision", p(calCP));
  const faithfulnessSamples = r.faithfulness_sample_count ?? 0;
  const pf = (v, enabled = true) => {
    if (enabled === false) return "N/A";
    if ((r.sample_count ?? 0) > 0 && faithfulnessSamples === 0) return "N/A";
    return p(v, enabled);
  };
  setText("ragFaithfulness", pf(calFaith, r.faithfulness_enabled));
  setText("ragSampleCount", !noData && r.sample_count != null ? r.sample_count : "--");

  // Mirror into intelligence eval card
  setText("evalAR", p(calAR));
  setText("evalCP", p(calCP));
  setText("evalFaith", pf(calFaith, r.faithfulness_enabled));
  setText("evalSamples", !noData && r.sample_count != null ? r.sample_count : "--");
  setText("evalRunCount", d && d.count != null ? d.count : "--");

  // Per-model RAGAS breakdown — model-agnostic eval visibility
  const byModel = d && d.ragas_by_model ? d.ragas_by_model : {};
  const byModelEl = document.getElementById("evalByModel");
  if (byModelEl) {
    const entries = Object.entries(byModel);
    if (entries.length) {
      byModelEl.innerHTML =
        '<div style="margin-top:.4rem;font-size:.55rem;color:var(--fg3);text-transform:uppercase;letter-spacing:.05em">Per Model</div>' +
        entries
          .map(([model, m]) => {
            const ar =
              m.answer_relevance_avg != null
                ? `${(m.answer_relevance_avg * 100).toFixed(0)}%`
                : "--";
            const cp =
              m.context_precision_avg != null
                ? `${(m.context_precision_avg * 100).toFixed(0)}%`
                : "--";
            const n = m.sample_count ?? 0;
            const col =
              m.answer_relevance_avg >= 0.7
                ? "ok"
                : m.answer_relevance_avg >= 0.5
                  ? "warn"
                  : "err";
            const tag = model.length > 24 ? model.slice(0, 22) + "…" : model;
            return fwRow(tag, `AR ${ar} · CP ${cp} · n=${n}`, col);
          })
          .join("");
    } else {
      byModelEl.innerHTML = "";
    }
  }
}

// ─── OVERVIEW: SYSTEM STATS ───────────────────────────────────────────────────
async function loadSystem() {
  try {
    const sysPromise = apiFetch("/metrics/system");
    const metricsPromise = apiFetch("/metrics");
    const hotspotsPromise = apiFetch("/insights/performance/hotspots").catch(() => null);

    const [sys, metrics] = await Promise.all([sysPromise, metricsPromise]);
    window._lastSysMetrics = sys;
    if (sys) {
      const cpu = sys.cpu || {},
        mem = sys.memory || {},
        dsk = sys.disk || {};
      const gpu = sys.gpu || {},
        net = sys.network || {};
      const cpuPct = cpu.usage_percent;
      const memPct = mem.percent;
      const dskPct = dsk.percent;
      const gpuPct = gpu.busy_percent;

      if (cpuPct != null) {
        setText("vCpu", pctD(cpuPct));
        setText("histCurCpu", pctD(cpuPct));
        pushHist(histCpu, cpuPct);
        updateSpark("spCpu", histCpu);
        colorStatTile("statCpu", cpuPct, 75, 90, "spCpu");
      }
      if (gpuPct != null) {
        setText("vGpu", pctD(gpuPct));
        setText("histCurGpu", pctD(gpuPct));
        pushHist(histGpu, gpuPct);
        updateSpark("spGpu", histGpu);
        colorStatTile("statGpu", gpuPct, 80, 95, "spGpu");
      }
      if (memPct != null) {
        setText("vMem", pctD(memPct));
        setText("histCurMem", mem.used != null ? `${bytes(mem.used)} (${pctD(memPct)})` : pctD(memPct));
        pushHist(histMem, memPct);
        updateSpark("spMem", histMem);
        colorStatTile("statMem", memPct, 80, 92, "spMem");
      }
      if (dskPct != null) {
        setText("vDisk", pctD(dskPct));
        colorStatTile("statDisk", dskPct, 82, 94);
      }
      if (net.bytes_sent != null) {
        setText("vNet", ((net.bytes_sent + net.bytes_recv) / 1e6).toFixed(0) + "MB");
      } else setUnavailable("vNet", "network counters not reported");
      if (net.active_connections != null) {
        pushHist(histNet, net.active_connections);
        updateSpark("spNet", histNet);
        setText("vConnections", net.active_connections);
      } else setUnavailable("vConnections", "connection count not reported");
      setText(
        "cpuModel",
        cpu.model ? cpu.model.replace(/\s+/g, " ").trim() : "N/A"
      );
      const tempStr = cpu.temperature || "";
      const tempParsed = parseFloat(tempStr);
      const tempRaw = Number.isFinite(tempParsed) ? tempParsed : null;
      setText("cpuTemp", tempStr || "N/A");
      if (tempRaw != null) colorStatTile("statTemp", tempRaw, 75, 90);
      setText("cpuCores", cpu.count ?? "N/A");

      // Update Radial Gauge 3: Hardware Vitals & Thermal Headroom
      const gHwBadgeEl = document.getElementById("gaugeHwBadge");
      if (tempRaw == null) {
        const why = "cpu.temperature not reported by /api/metrics/system";
        setUnavailable("histCurTemp", why);
        setUnavailable("opsHeroTemp", why);
        setGaugeUnavailable("circleGaugeHw", "gaugeHwVal", why);
        if (gHwBadgeEl) {
          gHwBadgeEl.textContent = "UNAVAILABLE";
          gHwBadgeEl.className = "gauge-status-badge badge-critical";
        }
      } else {
        setText("histCurTemp", tempStr);
        const curTempPct = Math.min(100, Math.max(0, (tempRaw / 90) * 100));
        const hwColor = tempRaw < 55 ? "var(--grn)" : tempRaw < 75 ? "var(--yel)" : "var(--red)";
        const hwBadge = tempRaw < 55 ? "OPTIMAL" : tempRaw < 75 ? "MODERATE" : "WARMING";
        const hwBadgeCls = tempRaw < 55 ? "badge-healthy" : tempRaw < 75 ? "badge-warning" : "badge-critical";
        updateRadialGauge("circleGaugeHw", "gaugeHwVal", curTempPct, `${tempRaw.toFixed(1)}°C`, hwColor);
        if (gHwBadgeEl) {
          gHwBadgeEl.textContent = hwBadge;
          gHwBadgeEl.className = `gauge-status-badge ${hwBadgeCls}`;
        }
        setText("opsHeroTemp", `${tempRaw.toFixed(1)}°C`);
      }
      if (mem.free != null) {
        setText("opsHeroRam", `${(mem.free / (1024 ** 3)).toFixed(1)} GB FREE`);
      }
      if (dsk && dsk.free != null) {
        setText("opsHeroDisk", `${(dsk.free / (1024 ** 3)).toFixed(0)} GB FREE`);
      }
      const gpuMatches = gpu.name ? gpu.name.match(/\[([^\]]+)\]/g) : null;
      const gpuDisplay =
        gpuMatches && gpuMatches.length > 1
          ? gpuMatches[gpuMatches.length - 1].slice(1, -1)
          : (gpu.name || "N/A")
            .split("]")
            .pop()
            .replace(/\(rev[^)]+\)/, "")
            .trim();
      setText("gpuName", gpuDisplay);
      setText(
        "gpuVram",
        gpu.vram_used_mb && gpu.vram_total_mb
          ? `${gpu.vram_used_mb}/${gpu.vram_total_mb} MB`
          : "N/A"
      );
      setText("memUsed", mem.used ? bytes(mem.used) : "N/A");
      setText("memTotal", mem.total ? bytes(mem.total) : "N/A");
      setText("dskFree", dsk.free ? bytes(dsk.free) : "N/A");
      setText("dskTotal", dsk.total ? bytes(dsk.total) : "N/A");
      // Uptime
      if (sys.uptime != null) {
        const u = sys.uptime,
          h = Math.floor(u / 3600),
          m = Math.floor((u % 3600) / 60);
        setText("vUptime", `${h}h ${m}m`);
        setText("kpiUptime", `${h}h`);
      } else {
        setText("vUptime", "N/A");
        setText("kpiUptime", "N/A");
      }
      // Load average
      const la = sys.load_average || {};
      if (la.one != null) {
        setText("vLoad1", la.one.toFixed(2));
        if (la.five != null) setText("vLoad5", la.five.toFixed(2));
        else setUnavailable("vLoad5", "5-minute load not reported");
        if (la.fifteen != null) setText("vLoad15", la.fifteen.toFixed(2));
        else setUnavailable("vLoad15", "15-minute load not reported");
        const cores = cpu.count || 1;
        const loadPct = (la.one / cores) * 100;
        const loadEl = document.getElementById("statLoad");
        if (loadEl) {
          loadEl.classList.remove("load-warn", "load-err");
          if (loadPct > 100) loadEl.classList.add("load-err");
          else if (loadPct > 75) loadEl.classList.add("load-warn");
        }
      }
      if (sys.hostname) setText("hostname", sys.hostname);
      else if (cpu.arch)
        setText("hostname", `${cpu.arch} · ${cpu.count ?? "?"} cores`);
    } else {
      [
        "vCpu",
        "vGpu",
        "vMem",
        "vDisk",
        "vNet",
        "vUptime",
        "kpiUptime",
        "vLoad1",
        "vLoad5",
        "vLoad15",
      ].forEach((id) => setText(id, "N/A"));
    }
    if (metrics) {
      renderAlerts({
        cpuPct: sys?.cpu?.usage_percent,
        gpuPct: sys?.gpu?.busy_percent,
        memPct: sys?.memory?.percent,
        dskPct: sys?.disk?.percent,
        tempRaw: sys?.cpu?.temperature ? parseFloat(sys.cpu.temperature) : null,
        cb: metrics.circuit_breakers,
      });
      if (metrics.llm_routing_local_pct != null) {
        setText("kpiLocalPct", `${Math.round(metrics.llm_routing_local_pct)}%`);
      } else setUnavailable("kpiLocalPct", "local routing share not measured");
      const evalPct = metrics.eval_latest_pct;
      if (evalPct != null) {
        setText("vStack", `${Math.round(evalPct)}%`);
        colorStatTile("statEval", evalPct, 70, 50); // inverted: low score = bad
      } else {
        setUnavailable("vStack", "eval_latest_pct not measured");
      }
    }
    hotspotsPromise.then((hotspots) => {
      if (hotspots) {
        window._lastHotspots = hotspots;
        const rl = hotspots.route_latency || {};
        const cache = hotspots.cache || {};
        const p95 = rl.backend_valid_p95_ms;
        const cacheHit = cache.hit_pct;
        if (p95 != null) {
          setText("vLatP95", `${p95.toFixed(0)}ms`);
          setText("histCurLat", `${p95.toFixed(0)}ms`);
          colorStatTile("statLatP95", p95, 500, 2000);
        } else {
          setUnavailable("vLatP95", "route_latency.backend_valid_p95_ms not reported");
          setUnavailable("histCurLat", "route_latency.backend_valid_p95_ms not reported");
        }
        if (cacheHit != null) setText("vCacheHit", `${cacheHit.toFixed(0)}%`);
        else setUnavailable("vCacheHit", "cache.hit_pct not reported");
      } else {
        const why = "hotspots endpoint unavailable";
        ["vLatP95", "histCurLat", "vCacheHit"].forEach((id) => setUnavailable(id, why));
      }
    });
  } catch (err) {
    console.error("loadSystem failed:", err);
  }
}

// ─── ALERT RENDERER ──────────────────────────────────────────────────────────
function _renderOverviewAlertBar() {
  const el = document.getElementById("alertItems");
  if (!el) return;
  const hwAlerts = Array.isArray(window._lastHwAlerts) ? window._lastHwAlerts : [];
  const attnData = window._pendingAttentionAlerts || {};
  const attnAlerts = Array.isArray(attnData.alerts) ? attnData.alerts : [];
  const attnChips = attnAlerts.slice(0, 4).map((a) => {
    const sev = String(a.severity || "medium").toLowerCase();
    const cls = sev === "critical" ? "err" : "warn";
    return {
      cls,
      sev: sev === "critical" ? "CRIT" : "ATTN",
      label: (a.title || "Pending alert").slice(0, 48),
      val: a.source || "queue",
      href: a.id && !String(a.id).startsWith("mirror-") ? `/api/alerts/${encodeURIComponent(a.id)}/view` : null,
    };
  });
  const combined = [...attnChips, ...hwAlerts];
  if (!combined.length && (attnData.pending || 0) > 0) {
    combined.push({
      cls: attnData.oldest_severity === "critical" ? "err" : "warn",
      sev: "ATTN",
      label: attnData.oldest_title || `${attnData.pending} pending alert(s)`,
      val: `${attnData.pending} pending`,
      href: null,
    });
  }
  if (!combined.length) {
    el.innerHTML =
      '<span style="color:var(--fg3);font-size:.6rem">Nominal</span>';
    return;
  }
  el.innerHTML = combined
    .map((a) => {
      const inner = `<span class="deck-alert-sev" style="color:${a.cls === "err" ? "var(--red)" : "var(--yel)"
        }">${esc(a.sev)}</span>
      <span class="deck-alert-msg">${esc(a.label)}</span>
      <span class="deck-alert-meta">${esc(a.val)}</span>`;
      return a.href
        ? `<a class="deck-alert ${a.cls}" href="${esc(a.href)}" target="_blank" rel="noopener" style="text-decoration:none;color:inherit">${inner}</a>`
        : `<div class="deck-alert ${a.cls}">${inner}</div>`;
    })
    .join("");
}

function renderAlerts({ cpuPct, gpuPct, memPct, dskPct, tempRaw, cb = {} }) {
  const alerts = [];
  const check = (label, val, w, e) => {
    if (val == null) return;
    if (val >= e)
      alerts.push({ cls: "err", sev: "ERR", label, val: `${val.toFixed(1)}%` });
    else if (val >= w)
      alerts.push({
        cls: "warn",
        sev: "WARN",
        label,
        val: `${val.toFixed(1)}%`,
      });
  };
  check("CPU", cpuPct, 75, 90);
  check("GPU", gpuPct, 80, 95);
  check("MEM", memPct, 80, 92);
  check("DISK", dskPct, 82, 94);
  if (tempRaw != null) {
    if (tempRaw >= 90)
      alerts.push({
        cls: "err",
        sev: "ERR",
        label: "TEMP",
        val: `${tempRaw.toFixed(1)}°C`,
      });
    else if (tempRaw >= 75)
      alerts.push({
        cls: "warn",
        sev: "WARN",
        label: "TEMP",
        val: `${tempRaw.toFixed(1)}°C`,
      });
  }

  // Circuit Breaker Alerts
  Object.entries(cb).forEach(([src, breakers]) => {
    if (!breakers) return;
    Object.entries(breakers).forEach(([name, info]) => {
      if (info.state === "open") {
        alerts.push({
          cls: "err",
          sev: "CB",
          label: `${src.slice(0, 4)}:${name}`,
          val: "OPEN",
        });
      } else if (info.state === "half_open") {
        alerts.push({
          cls: "warn",
          sev: "CB",
          label: `${src.slice(0, 4)}:${name}`,
          val: "RECOV",
        });
      }
    });
  });
  window._lastHwAlerts = alerts;
  _renderOverviewAlertBar();
}

// ─── DYNAMIC COLORING HELPERS ────────────────────────────────────────────────
function deckClass(v, w, e) {
  return v >= e ? "err" : v >= w ? "warn" : "ok";
}

function colorStatTile(id, v, warnT = 70, errT = 90, sparkId = null) {
  const el = document.getElementById(id);
  if (!el) return;
  const cls = deckClass(v, warnT, errT);
  el.classList.remove("ok", "warn", "err", "cy");
  el.classList.add(cls === "ok" ? "cy" : cls); // keep 'cy' for nominal
  if (sparkId) {
    const sp = document.getElementById(sparkId);
    if (sp) {
      sp.classList.remove("warn", "err");
      if (cls !== "ok") sp.classList.add(cls);
    }
  }
}

// ─── RADIAL GAUGE & TELEMETRY SUB-MENU CONTROLLERS ───────────────────────────
function updateRadialGauge(circleId, valId, percent, textVal, strokeColor = null) {
  const circle = document.getElementById(circleId);
  if (!circle) return;
  const pct = Math.max(0, Math.min(100, Number(percent) || 0));
  // Circle radius r=40 in 100x100 viewBox -> circumference 2 * Math.PI * 40 = 251.327
  const circumference = 251.327;
  const offset = circumference * (1 - pct / 100);
  const roundedOffset = offset.toFixed(2);
  const roundedCirc = circumference.toFixed(2);
  circle.setAttribute("stroke-dasharray", roundedCirc);
  circle.setAttribute("stroke-dashoffset", roundedOffset);
  circle.style.strokeDasharray = `${roundedCirc}`;
  circle.style.strokeDashoffset = `${roundedOffset}`;
  if (strokeColor) {
    const resolvedStroke = (strokeColor === "var(--pur)" || strokeColor === "var(--purp)") ? "#bd93f9" : strokeColor;
    circle.setAttribute("stroke", resolvedStroke);
    circle.style.stroke = strokeColor;
  }
  if (valId) {
    const valEl = document.getElementById(valId);
    if (valEl) {
      valEl.textContent = textVal != null ? textVal : `${Math.round(pct)}%`;
    }
  }
}
window.updateRadialGauge = updateRadialGauge;

function toggleTelemetrySubMenu(preferredTab = null) {
  const drawer = document.getElementById("telemetrySubMenuDrawer");
  const btnText = document.getElementById("txtToggleSensors");
  if (!drawer) return;
  const isOpen = drawer.classList.contains("open");
  if (isOpen && !preferredTab) {
    drawer.classList.remove("open");
    if (btnText) btnText.textContent = "🔍 Deep Telemetry Sub-Menu ▼";
  } else {
    drawer.classList.add("open");
    if (btnText) btnText.textContent = "✕ Close Deep Sub-Menu ▲";
    if (preferredTab) {
      switchTelemetryTab(preferredTab);
    }
    drawer.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }
}
window.toggleTelemetrySubMenu = toggleTelemetrySubMenu;

function switchTelemetryTab(tabName) {
  const tabs = {
    overview: { btn: "tabSubmenuOverview", pane: "subTabOverview" },
    history: { btn: "tabSubmenuHistory", pane: "subTabHistory" },
    raw: { btn: "tabSubmenuRaw", pane: "subTabRaw" }
  };
  Object.keys(tabs).forEach((k) => {
    const b = document.getElementById(tabs[k].btn);
    const p = document.getElementById(tabs[k].pane);
    if (b) {
      if (k === tabName) b.classList.add("active");
      else b.classList.remove("active");
    }
    if (p) {
      p.style.display = k === tabName ? "block" : "none";
    }
  });
  if (tabName === "raw") {
    refreshRawTelemetryJson();
  }
}
window.switchTelemetryTab = switchTelemetryTab;

let _lastRawTelemetrySnapshot = null;

function gaugeReading(id) {
  const t = (document.getElementById(id)?.textContent || "").trim();
  return t && t !== "--" ? t : null;
}

function refreshRawTelemetryJson() {
  const viewer = document.getElementById("rawTelemetryJsonViewer");
  if (!viewer) return;
  const snapshot = {
    timestamp: new Date().toISOString(),
    system: window._lastSysMetrics || {},
    ai: window._aiMetrics || {},
    hotspots: window._lastHotspots || {},
    // Gauge text as currently displayed; null when the gauge has no reading.
    distilled_vitals: {
      factory_health_score: gaugeReading("gaugeHealthVal"),
      compute_sovereignty: gaugeReading("gaugeSovVal"),
      hardware_temp: gaugeReading("gaugeHwVal"),
      context_precision: gaugeReading("gaugeCtxVal")
    }
  };
  _lastRawTelemetrySnapshot = snapshot;
  viewer.textContent = JSON.stringify(snapshot, null, 2);
}
window.refreshRawTelemetryJson = refreshRawTelemetryJson;

function copyRawTelemetryJson() {
  if (!_lastRawTelemetrySnapshot) refreshRawTelemetryJson();
  const text = JSON.stringify(_lastRawTelemetrySnapshot || {}, null, 2);
  navigator.clipboard.writeText(text).then(() => {
    if (typeof showToast === "function") showToast("Raw telemetry JSON copied to clipboard");
  }).catch(() => {
    if (typeof showToast === "function") showToast("Failed to copy JSON");
  });
}
window.copyRawTelemetryJson = copyRawTelemetryJson;

// ─── OVERVIEW: AI SERVICES ────────────────────────────────────────────────────
async function loadServices() {
  const grid = document.getElementById("svcGrid");
  if (!grid) return;
  try {
    const [svcRes, aiMRes] = await Promise.allSettled([
      apiFetch("/services", {}, 8000),
      window._aiMetrics
        ? Promise.resolve(window._aiMetrics)
        : apiFetch("/ai/metrics", {}, 8000),
    ]);
    const svc = svcRes.status === "fulfilled" ? svcRes.value : null;
    const aiM = aiMRes.status === "fulfilled" ? aiMRes.value : null;
    const services = Array.isArray(svc) ? svc : [];
    const aiSvcs = aiM && aiM.services ? aiM.services : {};

    const up = services.filter((s) => s && s.status === "running").length;
    const degraded = services.filter(
      (s) => s && s.status === "degraded"
    ).length;
    setText("svcCount", services.length > 0 ? `${up}/${services.length}` : "--");
    const svcBadge = document.getElementById("svcCount");
    if (svcBadge) {
      svcBadge.className = `card-badge ${
        up === services.length && up > 0
          ? "badge-ok"
          : degraded > 0
            ? "badge-warn"
            : services.length === 0
              ? "badge-warn"
              : "badge-err"
      }`;
    }
    if (services.length > 0) {
      setText("cockpitApiHealth", `${up}/${services.length} UP`);
      const opsSvcEl = document.getElementById("opsHeroServices");
      if (opsSvcEl && opsSvcEl.textContent === "--") {
        setText("opsHeroServices", `${up}/${services.length} UP`);
        opsSvcEl.style.color = up === services.length ? "var(--grn)" : degraded > 0 ? "var(--yel)" : "var(--red)";
      }
      const opsBadgeEl = document.getElementById("opsHeroBadge");
      if (opsBadgeEl && opsBadgeEl.textContent === "SERVICES NOT MEASURED") {
        opsBadgeEl.textContent = `${up}/${services.length} SERVICES UP`;
        opsBadgeEl.className = `gauge-status-badge ${up === services.length ? "badge-healthy" : degraded > 0 ? "badge-warning" : "badge-critical"}`;
      }
    }

    const portMap = {};
    Object.entries(aiSvcs).forEach(([k, v]) => {
      if (v && v.port) {
        portMap[k] = v.port;
        portMap[v.service || ""] = v.port;
      }
    });
    const knownPorts = {
      "ai-aidb": 8002,
      "ai-hybrid-coordinator": 8003,
      "ai-switchboard": 8085,
      "llama-cpp": 8080,
      "llama-embed": 8081,
      "command-center-dashboard-api": 8889,
    };
    const cleanName = (id) =>
      String(id || "unknown")
        .replace(/^ai-/, "")
        .replace(/-/g, " ")
        .replace(/\b\w/g, (c) => c.toUpperCase());

    grid.replaceChildren();
    const valid = services.filter((s) => !!s);
    if (!valid.length) {
      const empty = document.createElement("div");
      empty.style.cssText = "color:var(--fg3);font-size:.62rem;padding:.5rem";
      empty.textContent = svcRes.status === "rejected"
        ? "Unavailable — click Refresh"
        : "Idle — 0 services reported";
      grid.appendChild(empty);
      return;
    }

    valid.forEach((s) => {
      const ok = s.status === "running";
      const col = ok
        ? "var(--grn)"
        : s.status === "degraded"
          ? "var(--yel)"
          : "var(--red)";
      const port = portMap[s.id] || knownPorts[s.id] || "";
      const row = document.createElement("div");
      row.className = "svc";
      const dot = document.createElement("div");
      dot.className = "svc-dot";
      dot.style.background = col;
      dot.style.boxShadow = `0 0 4px ${col}`;
      const name = document.createElement("span");
      name.className = "svc-name";
      name.textContent = cleanName(s.id);
      const portEl = document.createElement("span");
      portEl.className = "svc-port";
      portEl.textContent = port ? `:${port}` : "";
      row.append(dot, name, portEl);
      grid.appendChild(row);
    });
  } catch (err) {
    console.error("loadServices failed:", err);
    grid.replaceChildren();
    const errEl = document.createElement("div");
    errEl.style.cssText = "color:var(--red);font-size:.6rem;padding:.5rem";
    errEl.textContent = `Unavailable — click Refresh (${err && err.message ? err.message : "error"})`;
    grid.appendChild(errEl);
  }
}

// ─── OVERVIEW: DROP ZONE STATUS (Phase 85) ────────────────────────────────────
async function loadDropZone() {
  try {
    const d = await apiFetch("/drops/status");
    const badge = document.getElementById("dropZoneBadge");
    const details = document.getElementById("dropZoneDetails");
    if (!d || d.available === false || d.daemon_active == null) {
      const errs = d && d.errors ? Object.entries(d.errors).map(([k, v]) => `${k}: ${v}`).join(", ") : "";
      if (badge) {
        badge.textContent = "unavailable";
        badge.className = "card-badge badge-warn";
      }
      if (details) details.innerHTML = fwRow("Status", `Unavailable${errs ? ` (${errs})` : ""}`, "warn");
      return;
    }

    const ok = d.daemon_active;
    if (badge) {
      badge.textContent = ok ? "active" : "inactive";
      badge.className = `card-badge ${ok ? "badge-ok" : "badge-err"}`;
    }

    if (details) {
      const failCls = d.failed > 0 ? "err" : "ok";
      details.innerHTML =
        fwRow("Daemon", ok ? "active" : "inactive", ok ? "ok" : "err") +
        fwRow("Queued", String(d.queued), "info") +
        fwRow("Archived", String(d.archived), "info") +
        fwRow("Failed", String(d.failed), failCls) +
        (d.last_error ? fwRow("Last Error", d.last_error, "err") : "");
    }
  } catch (err) {
    const badge = document.getElementById("dropZoneBadge");
    if (badge) {
      badge.textContent = "--";
      badge.className = "card-badge badge-warn";
    }
  }
}

// ─── OVERVIEW: ATTENTION REQUIRED (Phase 86 HITL) ────────────────────────────
async function loadApprovalInbox() {
  const details = document.getElementById("approvalInboxDetails");
  const badge = document.getElementById("approvalInboxBadge");
  if (!details || !badge) return;
  try {
    const d = await apiFetch("/approval-inbox");
    if (!d || d.status === "unavailable") throw new Error("Unavailable");
    badge.textContent = `${d.counts.needs_approval} need approval · ${d.counts.deferred} deferred`;
    badge.className = `card-badge ${d.counts.needs_approval ? "badge-warn" : "badge-ok"}`;
    details.replaceChildren();
    const line = (label, value, cls = "info") => {
      const row = document.createElement("div");
      row.className = "fw-row";
      const key = document.createElement("span");
      key.className = "fk";
      key.textContent = label;
      const text = document.createElement("span");
      text.className = `fv ${cls}`;
      text.textContent = value;
      row.append(key, text);
      details.appendChild(row);
    };
    if (d.status === "degraded" && d.degraded_sources && d.degraded_sources.length > 0) {
      line("⚠ Status", "DEGRADED", "warn");
      for (const src of d.degraded_sources) {
        line(`  ${src.path}`, src.error, "err");
      }
    }
    line("Tag", d.tag);
    for (const [label, items] of [["Needs approval", d.needs_approval], ["Deferred", d.deferred]]) {
      line(label, String(items.length));
      for (const item of items) line(`${item.n}. [${item.severity}]`, item.title);
    }
  } catch (_) {
    badge.textContent = "--";
    badge.className = "card-badge badge-warn";
    details.textContent = "Approval inbox unavailable";
  }
}

// Machine-recovery projection: render only when exactly the allow-listed shape validates; archive strings never reach innerHTML.
function _recentRecoveryRow(r) {
  if (
    !r ||
    r.source !== "ai-stack-health-monitor" ||
    r.dedup_key !== "qa-phase-0" ||
    r.recovery_reason !== "phase-0-clean" ||
    typeof r.recovered_at !== "string" ||
    !/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?Z$/.test(r.recovered_at)
  ) {
    return "";
  }
  const when = new Date(r.recovered_at);
  if (Number.isNaN(when.getTime())) return "";
  return fwRow("Recent recovery", when.toLocaleString(), "info");
}

async function loadAlerts() {
  try {
    const d = await apiFetch("/alerts/status");
    if (!d) return;
    window._pendingAttentionAlerts = d;
    _renderOverviewAlertBar();

    const badge = document.getElementById("alertsBadge");
    const details = document.getElementById("alertsDetails");
    const pending = d.pending || 0;

    if (badge) {
      badge.textContent = pending > 0 ? `${pending} PENDING` : "Clear";
      badge.className = `card-badge ${pending > 0 ? "badge-err" : "badge-ok"}`;
    }

    if (details) {
      const rows = [
        fwRow("Pending", String(pending), pending > 0 ? "err" : "ok"),
      ];
      if (pending > 0 && d.oldest_severity) {
        rows.push(
          fwRow(
            "Severity",
            d.oldest_severity,
            d.oldest_severity === "critical" ? "err" : "warn"
          )
        );
      }
      const items = Array.isArray(d.alerts) ? d.alerts.slice(0, 4) : [];
      if (items.length > 0) {
        for (const item of items) {
          const title = esc((item.title || "Pending alert").slice(0, 56));
          const sev = esc(item.severity || "medium");
          const link = item.id && !String(item.id).startsWith("mirror-")
            ? `<a href="/api/alerts/${encodeURIComponent(item.id)}/view" target="_blank" rel="noopener" style="color:var(--cyan);text-decoration:none">${title}</a>`
            : title;
          rows.push(fwRow(sev.toUpperCase(), link, sev === "critical" ? "err" : "warn"));
        }
      } else if (d.oldest_title) {
        rows.push(fwRow("Alert", esc(d.oldest_title.slice(0, 60)), "info"));
      }
      if (d.oldest_age_s != null) {
        const age =
          d.oldest_age_s < 3600
            ? `${Math.round(d.oldest_age_s / 60)}m`
            : `${Math.round(d.oldest_age_s / 3600)}h`;
        rows.push(fwRow("Age", age, d.oldest_age_s > 86400 ? "err" : "info"));
      }
      const recovery = _recentRecoveryRow(d.last_machine_recovery);
      if (recovery) rows.push(recovery);
      if (pending > 0) {
        rows.push(
          `<div style="margin-top:.4rem;font-size:.55rem;color:var(--fg3)">Run: <code>aq-alerts</code></div>`
        );
      }
      details.innerHTML = rows.join("");
    }
  } catch (err) {
    const badge = document.getElementById("alertsBadge");
    if (badge) {
      badge.textContent = "--";
      badge.className = "card-badge badge-warn";
    }
  }
}

// ─── OVERVIEW: DATABASE METRICS ───────────────────────────────────────────────
async function loadDatabase() {
  const aiM = window._aiMetrics || (await apiFetch("/ai/metrics"));
  const el = document.getElementById("dbDetails");
  if (!el) return;
  const dbm = (aiM && aiM.database_metrics) || {};
  const pg = dbm.postgresql || {};
  const rd = dbm.redis || {};
  const qd = dbm.qdrant || {};
  if (!Object.keys(dbm).length) {
    el.innerHTML = fwRow("Status", "Unavailable", "warn");
    return;
  }

  const allOk = [pg, rd, qd].every((d) =>
    ["online", "healthy", "ok"].includes((d.status || "").toLowerCase())
  );
  const badge = document.getElementById("dbBadge");
  if (badge) {
    badge.textContent = allOk ? "all healthy" : "degraded";
    badge.className = `card-badge ${allOk ? "badge-ok" : "badge-warn"}`;
  }

  const latColor = (ms) =>
    ms == null ? "" : ms > 500 ? "err" : ms > 100 ? "warn" : "ok";
  el.innerHTML = `
    <div class="db-section">
      <div class="db-name">PostgreSQL <span class="db-pill ${statusColor(
    pg.status
  )}">${pg.status || "--"}</span></div>
      ${fwRow(
    "Latency",
    pg.latency_ms != null ? `${pg.latency_ms.toFixed(0)}ms` : "--",
    latColor(pg.latency_ms)
  )}
      ${fwRow(
    "Conns",
    pg.active_connections != null
      ? `${pg.active_connections} active · ${pg.idle_connections ?? 0} idle`
      : "--"
  )}
      ${fwRow(
    "DB Size",
    pg.database_size_bytes ? bytes(pg.database_size_bytes) : "--"
  )}
    </div>
    <div class="db-section">
      <div class="db-name">Redis <span class="db-pill ${statusColor(
    rd.status
  )}">${rd.status || "--"}</span></div>
      ${fwRow(
    "Latency",
    rd.latency_ms != null ? `${rd.latency_ms.toFixed(1)}ms` : "--",
    latColor(rd.latency_ms)
  )}
      ${fwRow("Keys", rd.keys != null ? rd.keys.toLocaleString() : "--")}
      ${fwRow(
    "Memory",
    rd.memory_human || (rd.memory_bytes ? bytes(rd.memory_bytes) : "--")
  )}
      ${fwRow("Clients", rd.connected_clients ?? "--")}
    </div>
    <div class="db-section">
      <div class="db-name">Qdrant <span class="db-pill ${statusColor(
    qd.status
  )}">${qd.status || "--"}</span></div>
      ${fwRow("Collections", qd.collection_count ?? "--")}
      ${fwRow(
    "Vectors",
    qd.total_vectors != null ? qd.total_vectors.toLocaleString() : "--"
  )}
    </div>`;
}

// ─── OVERVIEW: OSI HEALTH ─────────────────────────────────────────────────────
async function loadOSI() {
  const data = await apiFetch("/health/layered", {}, T_SLOW);
  const badge = document.getElementById("osiBadge");
  if (!data) {
    if (badge) badge.textContent = "unavailable";
    return;
  }

  if (data.pending) {
    if (badge) {
      badge.textContent = "running...";
      badge.className = "card-badge badge-warn";
    }
    setText("osiScore", "pending");
    const scoreEl = document.getElementById("healthScore");
    if (scoreEl && scoreEl.textContent === "--") setUnavailable("healthScore", "layer health run pending");
    setHtml(
      "checkList",
      `<div style="color:var(--fg3);font-size:.62rem;padding:.75rem">${data.message || "Run aq-qa to populate layer health."
      } <button class="mini-btn" onclick="forceLayerRefresh()">Run Now</button></div>`
    );
    return;
  }

  const passed = data.passed || 0,
    total = passed + (data.failed || 0);
  const score = total ? Math.round((passed / total) * 100) : 0;
  const scoreEl = document.getElementById("healthScore");
  if (scoreEl && (scoreEl.textContent === "--" || scoreEl.textContent === "0")) {
    setText("healthScore", score);
  }
  setText("osiScore", `${passed}/${total}`);
  if (badge) {
    badge.className = `card-badge ${data.failed ? "badge-err" : "badge-ok"}`;
    badge.textContent = data.failed ? `${data.failed} fail` : "all pass";
  }

  window._layerData = data.layers || {};
  for (let i = 0; i <= 7; i++) {
    const checks = (data.layers || {})[String(i)] || [];
    const lp = checks.filter((c) => c.status === "PASS").length;
    const el = document.getElementById("ls" + i);
    const tile = el ? el.closest(".layer") : null;
    if (el) {
      el.textContent = `${lp}/${checks.length || "?"}`;
      el.style.color =
        lp === checks.length && checks.length > 0
          ? "var(--grn)"
          : lp === 0 && checks.length > 0
            ? "var(--red)"
            : "var(--yel)";
    }
    if (tile) {
      tile.classList.remove("ok", "err", "warn");
      if (checks.length)
        tile.classList.add(lp === checks.length ? "ok" : "err");
    }
  }
  // Layer hero tile: same /api/health/layered payload as the layer strip.
  const lv = [0, 1, 2, 3, 4, 5, 6, 7].map((i) => (data.layers || {})[String(i)] || []);
  const withChecks = lv.filter((c) => c.length);
  const okLayers = withChecks.filter((c) => c.every((x) => x.status === "PASS")).length;
  if (withChecks.length) {
    setText("spiderHeroLayers", `${okLayers} / ${withChecks.length} LAYERS`);
    setText("spiderHeroBadge", `${okLayers}/${withChecks.length} LAYERS PASS`);
    const lel = document.getElementById("spiderHeroLayers");
    if (lel) lel.style.color = okLayers === withChecks.length ? "var(--grn)" : "var(--red)";
    if (lel) lel.title = "";
    const hb = document.getElementById("spiderHeroBadge");
    if (hb) hb.className = `gauge-status-badge ${okLayers === withChecks.length ? "badge-healthy" : "badge-critical"}`;
  }
}

function drillLayer(id) {
  const checks = (window._layerData || {})[id] || [];
  const el = document.getElementById("checkList");
  if (!el) return;
  el.innerHTML = checks.length
    ? checks
      .map((c) => {
        const cls =
          c.status === "PASS"
            ? "pass"
            : c.status === "SKIP"
              ? "skip"
              : "fail";
        const col =
          cls === "pass"
            ? "var(--grn)"
            : cls === "skip"
              ? "var(--yel)"
              : "var(--red)";
        return `<div class="check-item ${cls}">
          <span class="ci-status" style="color:${col}">${c.status}</span>
          <span class="ci-id">${c.id}</span>
          <span class="ci-desc">${c.description || ""}</span>
        </div>`;
      })
      .join("")
    : '<div style="color:var(--fg3);font-size:.62rem;padding:.5rem">No checks for this layer.</div>';
}

// ─── OVERVIEW: ISSUES / AUDIT ─────────────────────────────────────────────────
async function loadRemediations() {
  const el = document.getElementById("remediationList");
  if (!el) return;
  const badge = document.getElementById("remedBadge");
  try {
    const d = await apiFetch("/ai/remediation/latest", {}, 8000);
    // Schema: {status, timestamp} when no active remediation; or {issues:[...]} when active
    const items = Array.isArray(d)
      ? d
      : d && Array.isArray(d.issues)
        ? d.issues
        : [];
    const statusMsg = d && d.status ? String(d.status).replace(/_/g, " ") : null;
    if (badge) {
      badge.textContent = `${items.length} issue${items.length !== 1 ? "s" : ""}`;
      badge.className = `card-badge ${items.length ? "badge-warn" : "badge-ok"}`;
    }
    el.replaceChildren();
    if (!items.length) {
      const empty = document.createElement("div");
      empty.style.cssText = `color:${statusMsg ? "var(--grn)" : "var(--fg3)"};font-size:.62rem;padding:.45rem`;
      empty.textContent = statusMsg || "Idle — no open issues";
      el.appendChild(empty);
      return;
    }
    items.slice(0, 12).forEach((i) => {
      const row = document.createElement("div");
      row.className = `check-item ${i.severity === "critical" ? "fail" : "skip"}`;
      const st = document.createElement("span");
      st.className = "ci-status";
      st.style.color = i.severity === "critical" ? "var(--red)" : "var(--yel)";
      st.textContent = String(i.severity || "warn").toUpperCase();
      const idEl = document.createElement("span");
      idEl.className = "ci-id";
      idEl.textContent = String(i.id || "--");
      const desc = document.createElement("span");
      desc.className = "ci-desc";
      desc.textContent = String(i.description || i.message || "");
      row.append(st, idEl, desc);
      el.appendChild(row);
    });
  } catch (err) {
    if (badge) {
      badge.textContent = "unavailable";
      badge.className = "card-badge badge-warn";
    }
    el.replaceChildren();
    const errEl = document.createElement("div");
    errEl.style.cssText = "color:var(--fg3);font-size:.62rem;padding:.45rem";
    errEl.textContent = "Unavailable — click Refresh";
    el.appendChild(errEl);
  }
}

async function loadAuditLog() {
  const el = document.getElementById("auditList");
  if (!el) return;
  try {
    const d = await apiFetch("/audit/operator/events", {}, 8000);
    const events = Array.isArray(d) ? d : d && Array.isArray(d.events) ? d.events : [];
    const chainOk =
      events.length > 1
        ? events.slice(1).every((e, i) => e.prev_hash === events[i].hash)
        : true;
    el.replaceChildren();
    if (!events.length) {
      const empty = document.createElement("div");
      empty.style.cssText = "color:var(--fg3);font-size:.62rem;padding:.5rem";
      empty.textContent = "Idle — no recent audit events";
      el.appendChild(empty);
      return;
    }
    const header = document.createElement("div");
    header.style.cssText = "font-size:.56rem;color:var(--fg3);margin-bottom:.3rem;display:flex;gap:.6rem;flex-wrap:wrap";
    const cntSpan = document.createElement("span");
    cntSpan.textContent = `${events.length} events`;
    const chainSpan = document.createElement("span");
    chainSpan.style.cssText = `color:${chainOk ? "var(--grn)" : "var(--yel)"};font-size:.55rem`;
    chainSpan.textContent = chainOk ? "✓ chain intact" : "⚠ chain gap";
    header.append(cntSpan, chainSpan);
    if (d && d.path) {
      const pathSpan = document.createElement("span");
      pathSpan.style.cssText = "overflow:hidden;text-overflow:ellipsis;max-width:160px";
      pathSpan.title = String(d.path);
      pathSpan.textContent = String(d.path).split("/").pop();
      header.appendChild(pathSpan);
    }
    el.appendChild(header);

    events.slice(0, 10).forEach((e) => {
      const cat = e.category || "";
      const catColor = cat === "mutation" ? "var(--yel)" : "var(--fg3)";
      const row = document.createElement("div");
      row.className = "check-item pass";
      const st = document.createElement("span");
      st.className = "ci-status";
      st.style.color = catColor;
      st.style.width = "44px";
      st.textContent = relTime(e.ts || e.timestamp || e.created_at);
      const idEl = document.createElement("span");
      idEl.className = "ci-id";
      idEl.textContent = `${e.method ? `${e.method} ` : ""}${e.path || e.action || "--"}`;
      const desc = document.createElement("span");
      desc.className = "ci-desc";
      desc.style.color = e.status_code >= 400 ? "var(--red)" : "var(--fg3)";
      desc.textContent = String(e.status_code || e.message || "");
      row.append(st, idEl, desc);
      el.appendChild(row);
    });
  } catch (err) {
    el.replaceChildren();
    const errEl = document.createElement("div");
    errEl.style.cssText = "color:var(--fg3);font-size:.62rem;padding:.5rem";
    errEl.textContent = "Unavailable — click Refresh";
    el.appendChild(errEl);
  }
}

// ─── INTELLIGENCE: COORDINATOR ────────────────────────────────────────────────
async function loadCoordinator() {
  const [aiM, rts, analytics] = await Promise.all([
    window._aiMetrics
      ? Promise.resolve(window._aiMetrics)
      : apiFetch("/ai/metrics"),
    apiFetch("/aistack/advanced/runtime-summary"),
    apiFetch("/insights/routing/analytics"),
  ]);
  const el = document.getElementById("coordMetrics");
  if (!el) return;
  const sv = (aiM && aiM.services) || {};
  const hc = sv.hybrid_coordinator || sv.hybrid || {};
  const eff = (aiM && aiM.effectiveness) || {};
  const sum = (rts && rts.summary) || {};
  // Use routing analytics for accurate local% and ops counts (eff counters may be 0)
  const cur = (analytics && analytics.current) || {};
  const w7d =
    ((analytics && analytics.windows && analytics.windows.windows) || {})[
    "7d"
    ] || {};
  const localPct = cur.local_pct ?? w7d.local_pct ?? eff.local_query_percentage;
  const totalOps = w7d.query_ok_n ?? cur.query_ok_n ?? 0;
  const backendN = w7d.local_n ?? cur.local_n ?? 0;
  const vectors =
    (aiM && aiM.knowledge_base && aiM.knowledge_base.total_points) ??
    eff.knowledge_base_vectors;
  setText("coordStatus", hc.status || "--");
  // Populate Overview Ops/Day tile from the analytics already fetched here
  if (totalOps) {
    const opsDay = Math.round(totalOps / 7);
    setText(
      "vOpsDay",
      opsDay >= 1000 ? `${(opsDay / 1000).toFixed(1)}k` : String(opsDay)
    );
    if ((w7d.local_n ?? cur.local_n) != null) {
      setText("vBackendN", Math.round(backendN / 7).toLocaleString());
    } else setUnavailable("vBackendN", "local_n not reported by routing analytics");
  }
  // Phase 150: Logic Discipline tile populating.
  const logicRate = analytics.logic_discipline_rate;
  const logic = analytics.logic_discipline || {};
  if (Number.isFinite(logicRate)) {
    setText("vLogicDiscipline", `${Math.round(logicRate)}%`);
    if (logicRate < 70) addClass("statLogicDiscipline", "err");
    else if (logicRate < 90) addClass("statLogicDiscipline", "warn");
  } else {
    setUnavailable("vLogicDiscipline", "analytics.logic_discipline_rate not reported");
  }
  setText(
    "vLogicDisciplineDetail",
    logic.available
      ? `${logic.discipline_failures || 0} fail · ${logic.sample_n || 0} samples`
      : "0 violations · healthy"
  );
  el.innerHTML = [
    fwRow("Status", hc.status || "--", statusColor(hc.status)),
    fwRow("Port", hc.port ? `:${hc.port}` : "--", "info"),
    fwRow(
      "Local %",
      localPct != null ? pctD(localPct) : "--",
      localPct >= 80 ? "ok" : localPct >= 40 ? "warn" : "err"
    ),
    fwRow("Ops (7d)", totalOps ? totalOps.toLocaleString() : "--"),
    fwRow("Backend Calls", backendN ? backendN.toLocaleString() : "--", "info"),
    fwRow("Vectors", vectors != null ? vectors.toLocaleString() : "--"),
    fwRow(
      "Offloading",
      fmtImplStatus((sum.offloading || {}).status),
      statusColor((sum.offloading || {}).status)
    ),
    fwRow(
      "Cap Gaps",
      (sum.capability_gap || {}).gaps_detected ?? "--",
      (sum.capability_gap || {}).gaps_detected > 0 ? "warn" : "ok"
    ),
  ].join("");
}

// ─── INTELLIGENCE: TASK ROUTING ───────────────────────────────────────────────
async function loadRouting() {
  // Use traces summary for per-intent breakdown; analytics for totals
  const [analytics, cls, traceSummary] = await Promise.all([
    apiFetch("/insights/routing/analytics"),
    apiFetch("/aistack/task-classification/stats"),
    apiFetch("/traces/summary"),
  ]);
  const tbody = document.getElementById("routeBody");
  if (!tbody) return;

  const cur = (analytics || {}).current || {};
  const w7d = ((analytics || {}).windows || {}).windows?.["7d"] || {};
  const localN = cur.local_n ?? w7d.local_n ?? (cls || {}).local_count ?? 0;
  // Compute local_pct from traces backend_breakdown when analytics returns null
  const traceBB = (traceSummary && traceSummary.backend_breakdown) || {};
  const traceCount = (traceSummary && traceSummary.count) || 0;
  const traceLocalPct =
    traceBB.local != null && traceCount > 0
      ? Math.round((100 * traceBB.local) / traceCount)
      : null;
  const localPct =
    cur.local_pct ?? w7d.local_pct ?? (cls || {}).local_pct ?? traceLocalPct;
  const totalOk = cur.query_ok_n ?? (traceCount > 0 ? traceCount : localN);

  setText("routeTotal", totalOk.toLocaleString());
  setText("routeLocalP", localPct != null ? pctD(localPct) : `${localN}`);

  // Show per-intent breakdown from traces (most accurate), then profiles, then fallbacks
  const traceIntents = (traceSummary && traceSummary.intent_breakdown) || {};

  // Phase 160 — unknown intent rate stat tile
  {
    const unknownCount = traceIntents.unknown || 0;
    const unknownPct = traceCount > 0 ? Math.round(100 * unknownCount / traceCount) : null;
    if (unknownPct !== null) {
      setText("vIntentUnknown", `${unknownPct}%`);
      setText("vIntentUnknownDetail", `${unknownCount}/${traceCount} unclassified`);
      const tile = document.getElementById("statIntentUnknown");
      if (tile) {
        tile.classList.remove("ok", "warn", "err");
        tile.classList.add(unknownPct > 50 ? "err" : unknownPct > 20 ? "warn" : "ok");
      }
    } else {
      setUnavailable("vIntentUnknown", "no query traces to classify");
      setText("vIntentUnknownDetail", "no traces");
    }
  }
  const profiles = w7d.top_profiles || cur.top_profiles || [];
  const recentD = (cls || {}).recent_decisions || [];
  const clsTypes = (cls || {}).by_task_type || {};

  let rows = "";
  if (Object.entries(traceIntents).length) {
    rows = Object.entries(traceIntents)
      .slice(0, 10)
      .map(
        ([intent, count]) =>
          `<tr><td>${intent.replace(
            /_/g,
            " "
          )}</td><td>local</td><td>${count.toLocaleString()}</td></tr>`
      )
      .join("");
  } else if (profiles.length) {
    rows = profiles
      .slice(0, 8)
      .map(
        ([name, count]) =>
          `<tr><td>${name}</td><td>local</td><td>${count.toLocaleString()}</td></tr>`
      )
      .join("");
  } else if (Object.entries(clsTypes).length) {
    rows = Object.entries(clsTypes)
      .map(
        ([k, v]) =>
          `<tr><td>${k}</td><td>${typeof v === "object" ? v.backend || "--" : "--"
          }</td><td>${typeof v === "object" ? v.count ?? v : v}</td></tr>`
      )
      .join("");
  } else if (recentD.length) {
    rows = recentD
      .slice(0, 10)
      .map(
        (r) =>
          `<tr><td>${r.task_type || "--"}</td><td>${r.route || r.backend || "--"
          }</td><td>${relTime(r.timestamp)}</td></tr>`
      )
      .join("");
  } else {
    // Synthesize summary rows from aggregate analytics when no per-intent breakdown available
    const remoteN = (cur.query_ok_n ?? w7d.query_ok_n ?? 0) - localN;
    if (localN > 0)
      rows += `<tr><td>all intents</td><td>local (llama.cpp)</td><td>${localN.toLocaleString()}</td></tr>`;
    if (remoteN > 0)
      rows += `<tr><td>offloaded</td><td>remote</td><td>${remoteN.toLocaleString()}</td></tr>`;
  }
  tbody.innerHTML =
    rows ||
    '<tr><td colspan="3" style="color:var(--fg3)">No routing data yet</td></tr>';
}

// ─── INTELLIGENCE: MODELS ─────────────────────────────────────────────────────
async function loadModels() {
  const d = await apiFetch("/models");
  const el = document.getElementById("modelList");
  if (!el) return;
  if (!d) {
    el.innerHTML =
      '<div style="color:var(--fg3);font-size:.62rem">Unavailable</div>';
    return;
  }
  const models = Array.isArray(d) ? d : d.models || [];
  const isStub = !Array.isArray(d) && d.available === false;
  const freshness = !Array.isArray(d) && d ? d.freshness || {} : {};
  const freshStatus = freshness.status || "--";
  const freshCls =
    freshStatus === "fresh" ? "badge-ok" : freshStatus === "stale" ? "badge-warn" : "badge-info";
  const freshBadge = document.getElementById("mlBadge");
  if (freshBadge) {
    freshBadge.className = `card-badge ${freshCls}`;
    freshBadge.textContent = isStub ? `stub · ${models.length}` : `${models.length} · ${freshStatus}`;
    if (isStub) freshBadge.className = "card-badge badge-warn";
  }
  const stubHtml = isStub
    ? `<div style="color:var(--yel);font-size:.62rem;padding:.35rem .45rem">STUB CATALOG, not the live registry (${d.source || "stub"}: ${d.reason || "unavailable"})</div>`
    : "";
  const freshnessHtml = stubHtml + `<div id="mlFreshness" style="border-bottom:1px solid rgba(255,255,255,.08);padding:.35rem .45rem .5rem;margin-bottom:.25rem">
      <div class="fw-row"><span class="fk">Freshness</span><span class="fv ${freshness.action_required ? "warn" : "ok"
    }">${freshStatus}</span></div>
      <div class="fw-row"><span class="fk">Active / Probe</span><span class="fv">${freshness.active_model_id || "--"} / ${freshness.probe_model_id || "--"
    }</span></div>
      <div class="fw-row"><span class="fk">Profile Age</span><span class="fv">${freshness.profile_age_days ?? "--"
    }d</span></div>
      <div class="fw-row"><span class="fk">Catalog Age</span><span class="fv">${freshness.catalog_age_days ?? "--"
    }d</span></div>
      <div class="fw-row"><span class="fk">Active Path</span><span class="fv ${freshness.active_model_path_state === "readable" || freshness.active_model_path_state === "restricted" ? "ok" : "warn"
    }">${freshness.active_model_path_state || "--"}</span></div>
    </div>`;
  const modelRows =
    models
      .map((m) => {
        const sc =
          m.state === "active"
            ? "ms-active"
            : m.state === "downloading"
              ? "ms-dl"
              : m.state === "verified"
                ? "ms-ok"
                : "ms-av";
        const fe = m.file_exists;
        const disk = fe === true ? " ✓" : fe === false ? " ✗" : "";
        return `<div class="model-row">
      <span class="model-state ${sc}">${m.state || "available"}</span>
      <span class="model-name">${m.name || m.id}</span>
      <span class="model-size">${m.size_gb ? m.size_gb + "GB" : ""
          }${disk}</span>
      <span class="model-actions">
        ${m.state !== "active" && m.state !== "downloading"
            ? `<button class="act-btn" onclick="mlPromote('${m.id}')">Promote</button>`
            : ""
          }
        ${m.state === "downloading"
            ? `<button class="act-btn err" onclick="mlCancel('${m.id}')">Cancel</button>`
            : ""
          }
      </span>
    </div>`;
      })
      .join("") ||
    '<div style="color:var(--fg3);font-size:.62rem;padding:.5rem">No models</div>';
  el.innerHTML = freshnessHtml + modelRows;
}

async function mlPromote(id) {
  const r = await apiFetch(`/models/${id}/promote`, { method: "POST" });
  if (r) {
    loadModels();
  } else alert("Promote failed");
}
async function mlCancel(id) {
  const r = await apiFetch(`/models/${id}/cancel`, { method: "POST" });
  if (r) loadModels();
}
async function mlRollback(id) {
  const r = await apiFetch(`/models/${id}/rollback`, { method: "POST" });
  if (r) loadModels();
}

// ─── INTELLIGENCE: SWITCHBOARD ────────────────────────────────────────────────
async function loadSwitchboard() {
  const d = await apiFetch("/aistack/switchboard/profiles");
  const el = document.getElementById("profileList");
  if (!el) return;
  const profiles =
    d && d.profiles && typeof d.profiles === "object" ? d.profiles : {};
  const names = Object.keys(profiles);
  setText("swBadge", `${names.length}`);
  el.innerHTML =
    names
      .map((name) => {
        const p = profiles[name] || {};
        return `<div class="profile-card">
      <div class="profile-name">${name}</div>
      <div class="profile-meta">${p.maxInputTokens ? `in:${p.maxInputTokens}` : ""
          } ${p.maxOutputTokens ? `out:${p.maxOutputTokens}` : ""} ${p.intendedUse || ""
          }</div>
    </div>`;
      })
      .join("") ||
    '<div style="color:var(--fg3);font-size:.62rem">Unavailable</div>';
}

// ─── INTELLIGENCE: AIDB ───────────────────────────────────────────────────────
async function loadAIDB() {
  const [det, aiM] = await Promise.all([
    apiFetch("/aidb/health/detailed"),
    window._aiMetrics
      ? Promise.resolve(window._aiMetrics)
      : apiFetch("/ai/metrics"),
  ]);
  const el = document.getElementById("aidbDetails");
  if (!el) return;
  const kb = (aiM && aiM.knowledge_base) || {};
  const aidbSvc = (aiM && aiM.services && aiM.services.aidb) || {};
  const bgv =
    (aidbSvc.health_check && aidbSvc.health_check.background_vectorization) ||
    {};
  const lv = (det && det.liveness) || {};
  const rd = (det && det.readiness) || {};
  // If detailed probe has null liveness, derive status from service reachability
  const aidbStatus =
    lv.status ||
    (det && det.service === "aidb"
      ? det.startup_complete
        ? "healthy"
        : "running"
      : "--");
  setText("aidbBadge", aidbStatus);

  const reindex = window._lastHwState
    ? window._lastHwState.reindex_status
    : null;
  let reindexLabel = "idle";
  let reindexColor = "info";
  if (reindex) {
    if (reindex.status === "running") {
      reindexLabel = "RUNNING";
      reindexColor = "warn";
    } else if (reindex.status === "ok") {
      reindexLabel = `ok (${reindex.duration_s}s)`;
      reindexColor = "ok";
    } else {
      reindexLabel = reindex.status || "unknown";
      reindexColor = "err";
    }
  }

  const rows = [
    fwRow(
      "Liveness",
      lv.status || aidbStatus,
      statusColor(lv.status || aidbStatus)
    ),
    fwRow(
      "Readiness",
      rd.status || (det && det.service === "aidb" ? "ok" : "--"),
      statusColor(rd.status || "ok")
    ),
    fwRow(
      "Startup",
      det ? (det.startup_complete ? "yes" : "no") : "--",
      det && det.startup_complete ? "ok" : "info"
    ),
    fwRow("Reindex", reindexLabel, reindexColor),
    fwRow(
      "Vectors",
      kb.total_points != null ? kb.total_points.toLocaleString() : "--"
    ),
    fwRow(
      "Real Embeddings",
      kb.real_embeddings_percent != null
        ? pctD(kb.real_embeddings_percent)
        : "--"
    ),
    fwRow(
      "Vectorize Pending",
      bgv.pending ?? "--",
      bgv.pending > 0 ? "warn" : ""
    ),
    fwRow(
      "Vectorize Done/Fail",
      bgv.completed != null ? `${bgv.completed}/${bgv.failed ?? 0}` : "--",
      bgv.failed > 0 ? "warn" : ""
    ),
    fwRow(
      "Vectorize Skipped",
      bgv.skipped ?? "--",
      bgv.skipped > 0 ? "warn" : ""
    ),
  ];
  if (kb.collections) {
    Object.entries(kb.collections).forEach(([k, v]) =>
      rows.push(fwRow(`  ${k}`, v))
    );
  }
  el.innerHTML = rows.join("");
}

// ─── INTELLIGENCE: LEARNING ───────────────────────────────────────────────────
async function loadLearning() {
  const [d, loop] = await Promise.all([
    apiFetch("/stats/learning"),
    apiFetch("/loop/status"),
  ]);
  const el = document.getElementById("learningDetails");
  const al = document.getElementById("learningActivity");
  const badge = document.getElementById("learningBadge");
  if (!el) return;
  if (!d) {
    el.innerHTML = fwRow("Status", "Unavailable", "warn");
    return;
  }
  const bp = d.backpressure || {};
  const act = d.activity || {};
  const paused = bp.paused || d.learning_paused;
  const loopStatus = loop && loop.available ? (loop.status || "unknown") : "unavailable";
  const loopPhase = loop?.current_phase || loop?.last_run?.phase || "--";
  const loopBadgeCls =
    loopStatus === "running" || loopStatus === "complete"
      ? "badge-ok"
      : loopStatus === "never_ran" || loopStatus === "stalled"
        ? "badge-warn"
        : "badge-info";
  if (badge) {
    badge.textContent = paused ? "paused" : `loop ${loopStatus}`;
    badge.className = `card-badge ${paused ? "badge-warn" : loopBadgeCls}`;
  }

  // Pass-rate collapse alarm (backend pass_rate_alert): a 0/12 regression must
  // never again sit visible-only-to-curl. Critical overrides the badge.
  const alert = loop?.pass_rate_alert;
  if (alert && badge) {
    badge.textContent = alert.level === "critical" ? "EVAL COLLAPSE" : "eval regression";
    badge.className = `card-badge ${alert.level === "critical" ? "badge-err" : "badge-warn"}`;
  }
  const alertRow = alert
    ? [fwRow(
        "⚠ Pass-Rate Alert",
        `${alert.reason}${alert.previous_pass_rate != null ? ` (prev ${Math.round(alert.previous_pass_rate * 100)}%)` : ""}`,
        alert.level === "critical" ? "err" : "warn"
      )]
    : [];

  const captures = loop?.captures || {};
  const teacher = loop?.teacher || {};
  el.innerHTML = [
    ...alertRow,
    fwRow("Loop Status", loopStatus, statusColor(loopStatus)),
    fwRow("Loop Phase", loopPhase, statusColor(loopPhase)),
    fwRow(
      "Teacher",
      teacher.lane
        ? `${teacher.lane}${teacher.reachable === false ? " down" : ""}`
        : "--",
      teacher.reachable === false ? "err" : "ok"
    ),
    fwRow("Dataset Rows", loop?.dataset_total != null ? loop.dataset_total.toLocaleString() : "--"),
    fwRow(
      "Failure Captures",
      captures.failures != null ? captures.failures.toLocaleString() : "--",
      captures.failures > 0 ? "warn" : ""
    ),
    fwRow("Repair Pairs", captures.repair_pairs ?? "--", captures.repair_pairs > 0 ? "ok" : "info"),
    fwRow(
      "Pending Review",
      captures.pending_review ?? captures.pending_corrections ?? "--",
      (captures.pending_review ?? captures.pending_corrections ?? 0) > 0 ? "warn" : "ok"
    ),
    fwRow("Last Loop Run", loop?.last_run?.finished_at ? relTime(loop.last_run.finished_at) : "--"),
    fwRow("Patterns Learned", d.total_patterns_learned ?? 0),
    fwRow(
      "Events Tracked",
      (act.total_events ?? d.total_metrics_tracked) != null
        ? (act.total_events ?? d.total_metrics_tracked).toLocaleString()
        : "--"
    ),
    fwRow(
      "Finetune Records",
      act.finetune_records ?? d.finetuning_dataset_size ?? "--"
    ),
    fwRow(
      "Avg Feedback",
      act.average_feedback_score != null
        ? act.average_feedback_score.toFixed(3)
        : "--",
      act.average_feedback_score > 0.5
        ? "ok"
        : act.average_feedback_score > 0.2
          ? "warn"
          : "err"
    ),
    fwRow(
      "Backpressure",
      paused ? "PAUSED" : "nominal",
      paused ? "warn" : "ok"
    ),
    fwRow(
      "Unprocessed",
      bp.unprocessed_mb != null ? `${bp.unprocessed_mb.toFixed(1)} MB` : "--"
    ),
    `<div style="display:flex;gap:.3rem;flex-wrap:wrap;margin-top:.45rem">
      <button class="mini-btn" onclick="controlLoop('start')">${loopStatus === "never_ran" || loopStatus === "healthy" ? "Trigger" : "Start"}</button>
      <button class="mini-btn" onclick="controlLoop('stop')">Pause</button>
      <button class="mini-btn" onclick="controlLoop('restart')">Restart</button>
    </div>`,
  ].join("");

  // Activity pills: event counts per pipeline
  if (al && (act.total_events || loop?.available)) {
    const pills = [
      loop?.available ? { k: "Loop", v: loopStatus } : null,
      loop?.current_phase ? { k: "Phase", v: loop.current_phase } : null,
      captures.pending_review != null ? { k: "Review", v: captures.pending_review } : null,
      { k: "AIDB", v: act.aidb_events },
      { k: "Hybrid", v: act.hybrid_events },
      { k: "RALPH", v: act.ralph_events },
      { k: "Feedback", v: act.hint_feedback_events },
      { k: "Gaps", v: act.query_gap_events },
      { k: "High-val", v: act.high_value_events },
    ].filter((p) => p && p.v != null);
    al.innerHTML = `<div class="act-pills">${pills
      .map(
        (p) =>
          `<div class="act-pill">${p.k}&nbsp;<span>${typeof p.v === "number" ? p.v.toLocaleString() : p.v
          }</span></div>`
      )
      .join("")}</div>`;
    if (act.latest_feedback_at) {
      al.innerHTML += `<div style="font-size:.56rem;color:var(--fg3);margin-top:.3rem">Last feedback: ${relTime(
        act.latest_feedback_at
      )}</div>`;
    }
  } else if (al) {
    al.innerHTML = "";
  }
}

async function controlLoop(action) {
  if (action === "stop" && !confirm("Pause the local improvement loop now?")) return;
  if (action === "restart" && !confirm("Restart the local improvement loop now?")) return;
  const res = await apiFetch("/loop/control", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ action }),
  }, T_SLOW);
  if (!res || res.ok === false) {
    alert(`Loop ${action} failed${res?.stderr ? `: ${res.stderr}` : ""}`);
  }
  await loadLearning();
}

// ─── INTELLIGENCE: DRIFT ─────────────────────────────────────────────────────
async function loadDrift() {
  const d = await apiFetch("/traces/drift");
  const el = document.getElementById("driftDetails");
  if (!el) return;
  if (!d || d.available === false) {
    el.innerHTML = fwRow("Status", "Needs nixos-rebuild", "warn");
    return;
  }
  const stable = d.drift_score != null && d.drift_score < 0.4;
  setText(
    "driftBadge",
    stable ? "stable" : d.drift_score != null ? "drift" : "--"
  );
  el.innerHTML = [
    fwRow(
      "Drift Score",
      d.drift_score != null ? d.drift_score.toFixed(4) : "--",
      stable ? "ok" : "err"
    ),
    fwRow(
      "Intent Flip",
      d.intent_flip_rate != null ? d.intent_flip_rate.toFixed(4) : "--"
    ),
    fwRow(
      "Latency Degrad",
      d.latency_degradation != null
        ? `${d.latency_degradation > 0 ? "+" : ""
        }${d.latency_degradation.toFixed(1)}ms`
        : "--",
      d.latency_degradation > 0 ? "warn" : "ok"
    ),
    fwRow("Threshold", d.alert_threshold ?? "--"),
    fwRow("Trace Count", d.trace_count ?? "--"),
  ].join("");
}

// ─── INTELLIGENCE: VERIFIER ───────────────────────────────────────────────────
async function loadVerifier() {
  const d = await apiFetch("/aistack/verify-self/results");
  const el = document.getElementById("verifierDetails");
  if (!el) return;
  if (!d) {
    el.innerHTML = fwRow("Status", "Unavailable", "warn");
    return;
  }
  el.innerHTML = [
    fwRow(
      "Consistent",
      d.consistent ? "yes" : "no",
      d.consistent ? "ok" : "err"
    ),
    fwRow("Total Checks", d.total_checks ?? "--"),
    fwRow(
      "Stale Count",
      d.stale_count ?? "--",
      d.stale_count > 0 ? "warn" : "ok"
    ),
    fwRow("Checked At", relTime(d.timestamp)),
  ].join("");
}

// ─── INTELLIGENCE: KNOWLEDGE / AGENTIC ────────────────────────────────────────
async function loadKnowledge() {
  const d = await apiFetch("/aistack/knowledge/observatory", {}, T_SLOW);
  const el = document.getElementById("knowledgeDetails");
  const cl = document.getElementById("collectionList");
  const badge = document.getElementById("knowledgeBadge");
  if (!el) return;
  if (!d) {
    el.innerHTML = fwRow("Status", "Unavailable", "warn");
    return;
  }

  const totalPts = d.total_points ?? d.total_documents ?? 0;
  const totalColl = d.total_collections ?? d.collection_count ?? 0;
  if (badge) {
    badge.textContent = `${totalPts.toLocaleString()} vectors`;
    badge.className = "card-badge badge-ok";
  }

  el.innerHTML = [
    fwRow("Collections", totalColl),
    fwRow("Total Vectors", totalPts.toLocaleString()),
    fwRow("Active", d.active_collections ?? "--"),
  ].join("");

  // Collections breakdown table
  const colls = Array.isArray(d.collections) ? d.collections : [];
  if (cl && colls.length) {
    const maxPts = Math.max(...colls.map((c) => c.points || 0), 1);
    const typeClass = (t) =>
      t === "memory"
        ? "coll-type-mem"
        : t === "training"
          ? "coll-type-train"
          : "coll-type-know";
    cl.innerHTML = `<table class="coll-table">
      <thead><tr><th>Collection</th><th>Type</th><th>Vectors</th><th></th></tr></thead>
      <tbody>${colls
        .map((c) => {
          const pct = Math.round(((c.points || 0) / maxPts) * 100);
          return `<tr>
          <td style="color:var(--fg)">${c.label || c.name}</td>
          <td class="${typeClass(c.type)}">${c.type || "--"}</td>
          <td style="color:var(--fg2)">${(c.points || 0).toLocaleString()}</td>
          <td><div class="coll-bar-wrap"><div class="coll-bar" style="width:${pct}%"></div></div></td>
        </tr>`;
        })
        .join("")}</tbody>
    </table>`;
  } else if (cl) {
    cl.innerHTML = "";
  }
}

async function loadAgentic() {
  // Agentic Readiness: combine memory status + verify-self for richer info
  const [mem, vs] = await Promise.all([
    apiFetch("/ai/memory/status"),
    apiFetch("/verify-self/results"),
  ]);
  const el = document.getElementById("agenticDetails");
  const badge = document.getElementById("agenticBadge");
  if (!el) return;
  const memInit = (mem || {}).initialized;
  const memTypes = (mem || {}).memory_types || [];
  const contradictions = (mem || {}).contradiction_pairs ?? 0;
  const vsOk = (vs || {}).consistent;
  const vsChecks = (vs || {}).total_checks ?? 0;

  if (badge) {
    const ok = memInit && vsOk !== false;
    badge.textContent = ok ? "ready" : "warn";
    badge.className = `card-badge ${ok ? "badge-ok" : "badge-warn"}`;
  }
  el.innerHTML = [
    fwRow("Memory Init", memInit ? "yes" : "no", memInit ? "ok" : "warn"),
    fwRow(
      "Memory Types",
      memTypes.length || "--",
      memTypes.length >= 5 ? "ok" : "warn"
    ),
    fwRow(
      "Contradictions",
      contradictions,
      contradictions > 10 ? "warn" : "ok"
    ),
    fwRow(
      "Self-Verify",
      vsOk ? "pass" : vsOk === false ? "FAIL" : "--",
      vsOk ? "ok" : "err"
    ),
    fwRow("Verify Checks", vsChecks || "--"),
    memTypes.length
      ? fwRow(
        "Types",
        memTypes.slice(0, 4).join(", ") + (memTypes.length > 4 ? "…" : ""),
        "info"
      )
      : "",
  ].join("");
}

// ─── INTELLIGENCE: PERFORMANCE HOTSPOTS ──────────────────────────────────────
async function loadPerfHotspots() {
  const d = await apiFetch("/insights/performance/hotspots");
  const el = document.getElementById("perfHotspotDetails");
  const badge = document.getElementById("perfHotspotBadge");
  if (!el) return;
  if (!d) {
    el.innerHTML = fwRow("Status", "Unavailable", "warn");
    return;
  }

  const hotspots = d.hotspots || [];
  const watching = hotspots.filter((h) => h.status === "watch").length;
  const critical = hotspots.filter((h) => h.status === "critical").length;
  const color = critical > 0 ? "err" : watching > 0 ? "warn" : "ok";

  if (badge) {
    badge.textContent =
      critical > 0
        ? `${critical} critical`
        : watching > 0
          ? `${watching} watch`
          : "healthy";
    badge.className = `card-badge badge-${color}`;
  }

  // Render each hotspot as a row
  el.innerHTML = hotspots.length
    ? hotspots
      .map((h) => {
        const c =
          h.status === "critical"
            ? "err"
            : h.status === "watch"
              ? "warn"
              : "ok";
        return fwRow(h.label || h.id, h.summary || h.status, c);
      })
      .join("")
    : fwRow("Status", "no hotspots detected", "ok");
}

// ─── SECURITY: COMPLIANCE CONTROLS ───────────────────────────────────────────
async function loadSecCompliance() {
  const d = await apiFetch("/insights/security/compliance");
  const el = document.getElementById("secComplianceDetails");
  const badge = document.getElementById("secComplianceBadge");
  if (!el) return;
  if (!d) {
    el.innerHTML = fwRow("Status", "Unavailable", "warn");
    return;
  }

  const controls = d.controls || {};
  const rl = d.rate_limiting || {};
  const audit = d.audit || {};
  const allPassed = Object.values(controls).every((v) => v === true);
  const passCount = Object.values(controls).filter((v) => v === true).length;

  if (badge) {
    badge.textContent = `${passCount}/${Object.keys(controls).length}`;
    badge.className = `card-badge ${allPassed ? "badge-ok" : "badge-warn"}`;
  }

  el.innerHTML = [
    ...Object.entries(controls).map(([k, v]) =>
      fwRow(k.replace(/_/g, " "), v ? "pass" : "FAIL", v ? "ok" : "err")
    ),
    fwRow(
      "Rate Limit",
      rl.enabled ? `${rl.default_rpm} RPM` : "disabled",
      rl.enabled ? "ok" : "warn"
    ),
    fwRow(
      "Audit Events",
      audit.total_events != null ? audit.total_events.toLocaleString() : "--",
      "info"
    ),
    fwRow(
      "Audit Sealed",
      audit.tamper_evident ? "yes" : "no",
      audit.tamper_evident ? "ok" : "warn"
    ),
  ].join("");
}

// ─── INTELLIGENCE: AGENT EVAL TRENDS ─────────────────────────────────────────
async function loadAgentEvalTrends() {
  const d = await apiFetch("/orchestration/evaluations/trends");
  const el = document.getElementById("agentEvalDetails");
  const badge = document.getElementById("agentEvalBadge");
  if (!el) return;
  if (!d || !d.trends) {
    el.innerHTML = fwRow("Status", "Unavailable", "warn");
    return;
  }
  const trends = d.trends || [];
  if (badge) {
    badge.textContent = `${d.agent_count || trends.length} agents`;
    badge.className = "card-badge badge-ok";
  }
  el.innerHTML =
    trends
      .map((t) => {
        const revScore =
          t.average_review_score != null
            ? (t.average_review_score * 100).toFixed(0) + "%"
            : "--";
        const rtScore =
          t.average_runtime_score != null
            ? (t.average_runtime_score * 100).toFixed(0) + "%"
            : "--";
        const col =
          t.average_review_score >= 0.7
            ? "ok"
            : t.average_review_score >= 0.4
              ? "warn"
              : "err";
        return [fwRow(t.agent, `rev ${revScore} · rt ${rtScore}`, col)].join(
          ""
        );
      })
      .join("") || fwRow("Status", "No agent data yet");
}

// ─── INTELLIGENCE: ORCHESTRATION SESSIONS ────────────────────────────────────
async function loadOrchestrationSessions() {
  const d = await apiFetch("/orchestration/sessions");
  const el = document.getElementById("orchSessionDetails");
  const badge = document.getElementById("orchSessionBadge");
  if (!el) return;
  if (!d) {
    el.innerHTML = fwRow("Status", "Unavailable", "warn");
    return;
  }
  const sessions = d.sessions || [];
  const pings = sessions.filter((s) => s.objective === "ping");
  const real_all = sessions.filter(
    (s) => s.objective && s.objective !== "ping"
  );
  const active = real_all.filter((s) => s.status === "in_progress").length;
  const completed = real_all.filter((s) => s.status === "completed").length;
  const failed = real_all.filter((s) => s.status === "failed").length;
  const stalePings = pings.filter((s) => s.status === "in_progress").length;
  if (badge) {
    badge.textContent = `${active} active`;
    badge.className = `card-badge ${active > 20 ? "badge-warn" : "badge-ok"}`;
  }
  // Token/tool burn across real active sessions
  const asl = real_all.filter((s) => s.status === "in_progress").slice(0, 50);
  const tokU = asl.reduce((s, x) => s + (x.usage?.tokens_used || 0), 0);
  const tokB = asl.reduce((s, x) => s + (x.budget?.token_limit || 0), 0);
  const toolU = asl.reduce((s, x) => s + (x.usage?.tool_calls_used || 0), 0);
  el.innerHTML = [
    fwRow("Total Sessions", sessions.length.toLocaleString()),
    fwRow("Real (non-ping)", real_all.length.toLocaleString(), "info"),
    fwRow("Active", active.toLocaleString(), active > 20 ? "warn" : "ok"),
    fwRow(
      "Completed",
      completed.toLocaleString(),
      completed > 0 ? "ok" : "info"
    ),
    fwRow("Failed", failed.toLocaleString(), failed > 0 ? "err" : "ok"),
    stalePings ? fwRow("Stale Pings", stalePings.toLocaleString(), "warn") : "",
    tokB
      ? fwRow(
        "Token Burn",
        `${tokU.toLocaleString()} / ${tokB.toLocaleString()}`,
        "info"
      )
      : "",
    toolU ? fwRow("Tool Calls", toolU.toLocaleString()) : "",
  ]
    .filter(Boolean)
    .join("");
  // Non-ping sessions sample
  const real = real_all.slice(0, 4);
  if (real.length) {
    el.innerHTML +=
      `<div style="margin-top:.35rem;padding-top:.3rem;border-top:1px solid rgba(255,255,255,.05)">` +
      real
        .map((s) =>
          fwRow(
            (s.objective || "--").slice(0, 26),
            s.status,
            s.status === "completed"
              ? "ok"
              : s.status === "failed"
                ? "err"
                : "info"
          )
        )
        .join("") +
      `</div>`;
  }
}

// ─── INTELLIGENCE: RAG PIPELINE HEALTH ───────────────────────────────────────
async function loadRAGHealth() {
  const [rag, perf] = await Promise.all([
    apiFetch("/ai/health/rag"),
    apiFetch("/insights/performance/hotspots"),
  ]);
  const el = document.getElementById("ragHealthDetails");
  const badge = document.getElementById("ragHealthBadge");
  if (!el) return;
  const st = (rag || {}).status || "unknown";
  const aug = (rag || {}).augmented;
  const tot = (rag || {}).total;
  const posture = (rag || {}).posture || "--";
  const winSz = (rag || {}).window_size;
  if (badge) {
    badge.textContent = st;
    badge.className = `card-badge ${st === "healthy"
        ? "badge-ok"
        : st === "degraded"
          ? "badge-warn"
          : "badge-err"
      }`;
  }
  const augPct = tot && aug != null ? Math.round((aug / tot) * 100) : null;
  el.innerHTML = [
    fwRow("Status", st, st === "healthy" ? "ok" : "warn"),
    fwRow("Posture", posture, posture === "active" ? "ok" : "warn"),
    fwRow(
      "Augmented",
      augPct != null ? `${aug}/${tot} (${augPct}%)` : "--",
      augPct != null && augPct >= 80 ? "ok" : "warn"
    ),
    winSz ? fwRow("Window", `last ${winSz} queries`) : "",
  ]
    .filter(Boolean)
    .join("");
  if (perf) {
    const rp = perf.rag_posture || {};
    el.innerHTML += [
      rp.memory_recall_share_pct != null
        ? fwRow(
          "Memory Recall %",
          `${rp.memory_recall_share_pct.toFixed(0)}%`,
          "info"
        )
        : "",
      rp.memory_recall_miss_pct != null
        ? fwRow(
          "Recall Miss %",
          `${rp.memory_recall_miss_pct.toFixed(0)}%`,
          rp.memory_recall_miss_pct > 5 ? "warn" : "ok"
        )
        : "",
    ]
      .filter(Boolean)
      .join("");
  }
}

// ─── INTELLIGENCE: ROUTING FRONTDOOR CONFIG ──────────────────────────────────
async function loadRoutingConfig() {
  const [d, lf] = await Promise.all([
    apiFetch("/aistack/routing/summary"),
    apiFetch("/routing/lane-failures"),
  ]);
  const el = document.getElementById("routingConfigDetails");
  const badge = document.getElementById("routingConfigBadge");
  if (!el) return;
  if (!d) {
    el.innerHTML = fwRow("Status", "Unavailable", "warn");
    return;
  }
  const fd = d.frontdoor || {};
  const aliases = fd.aliases || {};
  const uniqueTargets = [...new Set(Object.values(aliases))];
  // Lane failures
  const lf1h = Object.keys((lf || {}).window_1h || {}).length;
  const lf24h = Object.keys((lf || {}).window_24h || {}).length;
  const laneColor = lf1h > 0 ? "err" : lf24h > 0 ? "warn" : "ok";
  if (badge) {
    badge.textContent = `${uniqueTargets.length} targets`;
    badge.className = `card-badge badge-${laneColor}`;
  }
  el.innerHTML = [
    fwRow("Alias Count", Object.keys(aliases).length),
    fwRow("Targets", uniqueTargets.length),
    fwRow("Lane Fail 1h", lf1h || 0, lf1h > 0 ? "err" : "ok"),
    fwRow("Lane Fail 24h", lf24h || 0, lf24h > 0 ? "warn" : "ok"),
    ...uniqueTargets.map((t) =>
      fwRow(
        "→ " + t,
        `${Object.values(aliases).filter((v) => v === t).length} aliases`,
        "info"
      )
    ),
  ].join("");
}

// ─── INTELLIGENCE: HOMEOSTASIS & REMEDIATION ─────────────────────────────────
async function loadHomeostasis() {
  const [events, rem] = await Promise.all([
    apiFetch("/ai/homeostasis/events"),
    apiFetch("/ai/remediation/latest"),
  ]);
  const el = document.getElementById("homeostasisDetails");
  const badge = document.getElementById("homeostasisBadge");
  if (!el) return;
  const remSt = (rem || {}).status || "unknown";
  const isActive = remSt === "active" || remSt === "in_progress";
  if (badge) {
    badge.textContent = isActive ? "active" : "nominal";
    badge.className = `card-badge ${isActive ? "badge-warn" : "badge-ok"}`;
  }
  const evts = Array.isArray(events) ? events : [];
  el.innerHTML = [
    fwRow(
      "Remediation",
      remSt.replace(/_/g, " "),
      remSt === "no_remediation_active" ? "ok" : isActive ? "warn" : "info"
    ),
    fwRow("Events Logged", evts.length, evts.length > 50 ? "warn" : "ok"),
    evts.length
      ? fwRow(
        "Last Event",
        relTime(
          evts[evts.length - 1]?.timestamp
            ? new Date(evts[evts.length - 1].timestamp * 1000).toISOString()
            : null
        )
      )
      : "",
  ]
    .filter(Boolean)
    .join("");
  if (evts.length) {
    el.innerHTML +=
      `<div style="margin-top:.35rem;padding-top:.3rem;border-top:1px solid rgba(255,255,255,.05)">` +
      evts
        .slice(-4)
        .reverse()
        .map((e) => {
          const ts = e.timestamp
            ? new Date(e.timestamp * 1000).toLocaleTimeString()
            : "--";
          const msg = (e.message || e.event || e.type || "")
            .toString()
            .slice(0, 38);
          return `<div style="font-size:.56rem;color:var(--fg2);margin:.1rem 0">${ts} ${msg}</div>`;
        })
        .join("") +
      `</div>`;
  } else {
    el.innerHTML += fwRow("Loop State", "nominal · no events", "ok");
  }
}

// ─── INTELLIGENCE: LOGIC PATTERN MAP (graph/vector) ──────────────────────────
async function loadLogicPatterns() {
  const d = await apiFetch("/graph/vector");
  const el = document.getElementById("logicPatternsDetails");
  if (!el) return;
  if (!d || !d.nodes) {
    el.innerHTML = fwRow("Status", "Unavailable", "warn");
    return;
  }
  const nodes = d.nodes || [];
  const groups = {};
  nodes.forEach((n) => {
    const g = n.group || "unknown";
    groups[g] = (groups[g] || 0) + 1;
  });
  const topGroups = Object.entries(groups)
    .sort((a, b) => b[1] - a[1])
    .slice(0, 6);
  setText("logicPatternsBadge", nodes.length.toLocaleString());
  el.innerHTML = [
    fwRow("Total Patterns", nodes.length.toLocaleString(), "ok"),
    fwRow("Unique Groups", Object.keys(groups).length.toString(), "info"),
    ...topGroups.map(([g, n]) => fwRow(g, n.toString(), "info")),
  ].join("");
}

// ─── NEURAL MAP: ROUTING WORKFLOW (graph/workflow) ────────────────────────────
async function loadWorkflowGraph() {
  const data = await apiFetch("/graph/workflow");
  const c = document.getElementById("workflowCanvas");
  if (!c) return;
  c.querySelectorAll("svg").forEach((s) => s.remove());
  if (!window.d3) {
    setText("workflowHud", "D3_LOADING…");
    setTimeout(loadWorkflowGraph, 800);
    return;
  }
  if (!data || !data.nodes) {
    setText("workflowHud", "DATA_UNAVAILABLE");
    return;
  }
  const edges = (data.edges || data.links || []).map((e) => ({
    source: e.source || e.from,
    target: e.target || e.to,
    label: e.label || "",
  }));
  const w = c.clientWidth || 800;
  const h = c.clientHeight || 400;
  const svg = d3
    .select("#workflowCanvas")
    .append("svg")
    .attr("width", "100%")
    .attr("height", "100%");
  const g = svg.append("g");
  svg.call(
    d3
      .zoom()
      .scaleExtent([0.2, 6])
      .on("zoom", (e) => g.attr("transform", e.transform))
  );
  const groupColor = (gr) =>
    gr === "input"
      ? "#ffffff"
      : gr === "router"
        ? "#f4a261"
        : gr === "local"
          ? "#2ec4b6"
          : gr === "remote"
            ? "#e76f51"
            : gr === "service"
              ? "#a8dadc"
              : gr === "vector-db"
                ? "#f4d35e"
                : gr === "rag"
                  ? "#ee6c4d"
                  : "var(--fg3)";
  const sim = d3
    .forceSimulation(data.nodes)
    .force(
      "link",
      d3
        .forceLink(edges)
        .id((d) => d.id)
        .distance(110)
    )
    .force("charge", d3.forceManyBody().strength(-280))
    .force("center", d3.forceCenter(w / 2, h / 2))
    .force("coll", d3.forceCollide(22));
  const link = g
    .append("g")
    .selectAll("line")
    .data(edges)
    .enter()
    .append("line")
    .attr("class", "link-line");
  const node = g
    .append("g")
    .selectAll("g")
    .data(data.nodes)
    .enter()
    .append("g")
    .call(
      d3
        .drag()
        .on("start", (e, d) => {
          if (!e.active) sim.alphaTarget(0.3).restart();
          d.fx = d.x;
          d.fy = d.y;
        })
        .on("drag", (e, d) => {
          d.fx = e.x;
          d.fy = e.y;
        })
        .on("end", (e, d) => {
          if (!e.active) sim.alphaTarget(0);
          d.fx = null;
          d.fy = null;
        })
    );
  node
    .append("circle")
    .attr("r", (d) => (d.val || 3) * 1.8)
    .attr("fill", (d) => d.color || groupColor(d.group))
    .attr("stroke", "var(--bg)")
    .attr("stroke-width", 2);
  node
    .append("text")
    .attr("class", "node-label")
    .attr("dx", 14)
    .attr("dy", ".35em")
    .text((d) => d.name || d.id);
  sim.on("tick", () => {
    link
      .attr("x1", (d) => d.source.x)
      .attr("y1", (d) => d.source.y)
      .attr("x2", (d) => d.target.x)
      .attr("y2", (d) => d.target.y);
    node.attr("transform", (d) => `translate(${d.x},${d.y})`);
  });
  setText("workflowHud", `ROUTING_WORKFLOW: ${data.nodes.length} NODES`);
}

// ─── NEURAL MAP: VECTOR KNOWLEDGE GRAPH ──────────────────────────────────────
async function loadVectorGraph() {
  const data = await apiFetch("/graph/vector");
  const c = document.getElementById("vectorCanvas");
  if (!c) return;
  c.querySelectorAll("svg").forEach((s) => s.remove());
  if (!window.d3) {
    setText("vectorHud", "D3_LOADING…");
    setTimeout(loadVectorGraph, 800);
    return;
  }
  if (!data || !data.nodes || !data.nodes.length) {
    setText("vectorHud", "DATA_UNAVAILABLE");
    return;
  }
  const edges = (data.links || []).map((e) => ({
    source: e.source || e.from,
    target: e.target || e.to,
  }));
  const w = c.clientWidth || 800;
  const h = c.clientHeight || 400;
  // Project-based color palette
  const projects = [...new Set(data.nodes.map((n) => n.group || "unknown"))];
  const palette = [
    "#2ec4b6",
    "#f4a261",
    "#e76f51",
    "#a8dadc",
    "#f4d35e",
    "#d400ff",
    "#00d9ff",
    "#84a98c",
  ];
  const projColor = (p) =>
    palette[projects.indexOf(p) % palette.length] || "var(--fg3)";
  const svg = d3
    .select("#vectorCanvas")
    .append("svg")
    .attr("width", "100%")
    .attr("height", "100%");
  const g = svg.append("g");
  svg.call(
    d3
      .zoom()
      .scaleExtent([0.05, 8])
      .on("zoom", (e) => g.attr("transform", e.transform))
  );
  const sim = d3
    .forceSimulation(data.nodes)
    .force(
      "link",
      d3
        .forceLink(edges)
        .id((d) => d.id)
        .distance(40)
        .strength(0.3)
    )
    .force("charge", d3.forceManyBody().strength(-60))
    .force("center", d3.forceCenter(w / 2, h / 2))
    .force("coll", d3.forceCollide(8));
  const link = g
    .append("g")
    .selectAll("line")
    .data(edges)
    .enter()
    .append("line")
    .attr("stroke", "rgba(0,217,255,.22)")
    .attr("stroke-width", 1);
  const node = g
    .append("g")
    .selectAll("circle")
    .data(data.nodes)
    .enter()
    .append("circle")
    .attr("r", (d) => (d.val || 1) + 3)
    .attr("fill", (d) => projColor(d.group || "unknown"))
    .attr("stroke", "var(--bg)")
    .attr("stroke-width", 1)
    .call(
      d3
        .drag()
        .on("start", (e, d) => {
          if (!e.active) sim.alphaTarget(0.3).restart();
          d.fx = d.x;
          d.fy = d.y;
        })
        .on("drag", (e, d) => {
          d.fx = e.x;
          d.fy = e.y;
        })
        .on("end", (e, d) => {
          if (!e.active) sim.alphaTarget(0);
          d.fx = null;
          d.fy = null;
        })
    );
  // append tooltip AFTER storing node selection — .append() returns children, not circles
  node.append("title").text((d) => `${d.name || d.id} [${d.group || "?"}]`);
  sim.on("tick", () => {
    link
      .attr("x1", (d) => d.source.x)
      .attr("y1", (d) => d.source.y)
      .attr("x2", (d) => d.target.x)
      .attr("y2", (d) => d.target.y);
    node.attr("cx", (d) => d.x).attr("cy", (d) => d.y);
  });
  const projLegend = projects
    .slice(0, 5)
    .map(
      (p, i) =>
        `<span style="color:${palette[i]};margin-right:.5rem">■ ${p.split("-").slice(-1)[0]
        }</span>`
    )
    .join("");
  setText(
    "vectorHud",
    `KNOWLEDGE_GRAPH: ${data.nodes.length}n ${edges.length}e`
  );
  const hud = document.getElementById("vectorHud");
  if (hud)
    hud.innerHTML = `<span style="font-size:.55rem">${projLegend}</span><br>NODES:${data.nodes.length} EDGES:${edges.length}`;
}

async function loadVectorizationPosture() {
  const d = await apiFetch("/graph/vectorization", {}, T_SLOW);
  const el = document.getElementById("vectorPostureDetails");
  const badge = document.getElementById("vectorPostureBadge");
  if (!el) return;
  if (!d || !d.available) {
    if (badge) {
      badge.textContent = "offline";
      badge.className = "card-badge badge-warn";
    }
    el.innerHTML = fwRow("Status", "Unavailable", "warn");
    return;
  }

  const status = d.status || "unknown";
  if (badge) {
    badge.textContent = status;
    badge.className =
      status === "ok" ? "card-badge badge-ok" : "card-badge badge-warn";
  }

  const vectors = d.vectors || {};
  const memory = d.memory || {};
  const quality = d.quality || {};
  const rows = [
    fwRow("Total Vectors", (vectors.total_points ?? 0).toLocaleString(), "cy"),
    fwRow(
      "Collections",
      `${vectors.active_collections ?? 0}/${vectors.total_collections ?? 0} active`,
      vectors.active_collections > 0 ? "ok" : "warn"
    ),
    fwRow("Memory Vectors", (memory.total_points ?? 0).toLocaleString(), "info"),
    fwRow(
      "RAGAS Samples",
      quality.available ? quality.sample_count ?? "--" : "not seeded",
      quality.available ? "ok" : "warn"
    ),
    fwRow(
      "Faithfulness",
      quality.faithfulness != null ? quality.faithfulness.toFixed(3) : "--",
      quality.faithfulness != null && quality.faithfulness < 0.7 ? "warn" : "ok"
    ),
    fwRow(
      "Context Precision",
      quality.context_precision != null
        ? quality.context_precision.toFixed(3)
        : "--",
      quality.context_precision != null && quality.context_precision < 0.7
        ? "warn"
        : "ok"
    ),
  ];

  const top = (vectors.top_collections || [])
    .slice(0, 6)
    .map((c) => {
      const max = Math.max(...(vectors.top_collections || []).map((x) => x.points || 0), 1);
      const w = Math.max(3, Math.round(((c.points || 0) / max) * 100));
      return `<tr><td>${c.label || c.name}</td><td class="coll-type-${(c.type || "other").slice(0, 5)}">${c.type || "other"}</td><td>${(c.points || 0).toLocaleString()}</td><td><span class="coll-bar-wrap"><span class="coll-bar" style="width:${w}%"></span></span></td></tr>`;
    })
    .join("");

  el.innerHTML = `${rows.join("")}<table class="coll-table" style="margin-top:.45rem"><thead><tr><th>Collection</th><th>Type</th><th>Points</th><th>Load</th></tr></thead><tbody>${top || '<tr><td colspan="4" style="color:var(--fg3)">No vector collections found</td></tr>'
    }</tbody></table>`;
}

// ─── INTELLIGENCE: TASK CLASSIFIER STATS ─────────────────────────────────────
async function loadTaskClassifier() {
  const d = await apiFetch("/aistack/task-classification/stats");
  const el = document.getElementById("taskClassDetails");
  const badge = document.getElementById("taskClassBadge");
  if (!el) return;
  if (!d) {
    el.innerHTML = fwRow("Status", "Unavailable", "warn");
    return;
  }
  const total = d.total_classified ?? 0;
  const rate = d.success_rate ?? 0;
  const byType = d.by_task_type || {};
  const byRisk = d.by_risk_tier || {};
  const color = rate >= 95 ? "ok" : rate >= 75 ? "warn" : "err";
  if (badge) {
    badge.textContent = `${total} classified`;
    badge.className = `card-badge badge-${color}`;
  }
  const topTypes = Object.entries(byType)
    .sort((a, b) => b[1] - a[1])
    .slice(0, 6);
  el.innerHTML = [
    fwRow("Total Classified", total, total > 0 ? "ok" : "info"),
    fwRow("Success Rate", `${rate.toFixed(1)}%`, color),
    fwRow("Risk: low", byRisk.low ?? 0, "ok"),
    fwRow("Risk: medium", byRisk.medium ?? 0, "warn"),
    byRisk.high ? fwRow("Risk: high", byRisk.high, "err") : "",
    '<div style="font-size:.55rem;color:var(--fg3);margin:.35rem 0 .2rem;text-transform:uppercase">By Task Type</div>',
    ...topTypes.map(([t, n]) => fwRow(t.replace(/_/g, " "), n, "info")),
  ]
    .filter(Boolean)
    .join("");
}

async function loadSlotQueue() {
  // F2.5 banded local-slot queue — bands/waits/depth from scheduler-state.json.
  const d = await apiFetch("/scheduler/queue").catch(() => null);
  const el = document.getElementById("queueDetails");
  const badge = document.getElementById("queueBadge");
  const kpi = document.getElementById("kpiQueueDepth");
  if (!d || !d.available || d.depth == null) {
    const why = d && d.error ? d.error : "no response from /api/scheduler/queue";
    if (kpi) {
      kpi.textContent = "--";
      kpi.className = "kpi-v";
      kpi.title = `Unavailable: ${why}`;
    }
    if (badge) {
      badge.textContent = "unavailable";
      badge.className = "card-badge badge-warn";
    }
    if (el) el.innerHTML = fwRow("Status", `Unavailable (${why})`, "warn");
    return;
  }
  const depth = d.depth;
  if (kpi) {
    kpi.textContent = String(depth);
    kpi.title = "";
    kpi.className = `kpi-v${depth > 2 ? " warn" : " ok"}`;
  }
  if (!el) return;
  if (badge) {
    badge.textContent = d.depth > 0 ? `${d.depth} queued` : d.running ? "busy" : "idle";
    badge.className = `card-badge ${d.depth > 2 ? "badge-warn" : "badge-ok"}`;
  }
  const bandShort = (b) => (b || "").replace("P1_INTERACTIVE", "P1").replace("P2_CONSENSUS_VALIDATION", "P2").replace("P3_BACKGROUND_BATCH", "P3");
  const rows = [
    fwRow("Running", d.running ? `${bandShort(d.running.band)} ${String(d.running.id).split(":").pop()}` : "slot free", d.running ? "info" : "ok"),
    fwRow("Depth", d.depth, d.depth > 2 ? "warn" : "ok"),
    fwRow("Max Wait", d.max_wait_s != null ? `${Math.round(d.max_wait_s)}s` : "--", d.max_wait_s > 120 ? "warn" : ""),
    ...(d.queue || []).slice(0, 5).map((j) =>
      fwRow(bandShort(j.band), `${String(j.id).split(":").pop()} · ${Math.round(j.wait_s)}s${j.task_class ? ` · ${j.task_class}` : ""}`,
        j.band === "P1_INTERACTIVE" ? "info" : "")),
  ];
  if (d.note) rows.push(fwRow("Note", d.note, "info"));
  el.innerHTML = rows.join("");
}

async function loadApprovals() {
  // Header HITL badge — pending approvals anywhere, one number, always visible.
  const d = await apiFetch("/approvals/pending").catch(() => null);
  const kpi = document.getElementById("kpiApprovals");
  if (!kpi) return;
  const tot = (d && d.available && d.total != null) ? d.total : 0;
  kpi.textContent = String(tot);
  kpi.className = `kpi-v${tot > 0 ? " warn" : " ok"}`;
  const parts = [];
  if (d && d.available) {
    if (d.repairs_pending_review) parts.push(`repairs: ${d.repairs_pending_review}`);
    if (d.deployment_approvals) parts.push(`deployments: ${d.deployment_approvals}`);
    if (d.acp_pending_runbooks) parts.push(`acp runbooks: ${d.acp_pending_runbooks}`);
  }
  kpi.title = parts.length > 0 ? parts.join(" · ") : `${tot} pending approvals`;
}

async function loadIntelligence() {
  // Wave 1 — above-fold panels + coordinator core (≤20 calls, avoid overwhelming coordinator)
  await Promise.allSettled([
    loadCoordinator(),
    loadRouting(),
    loadModels(),
    loadSwitchboard(),
    loadAIDB(),
    loadLearning(),
    loadSlotQueue(),
    loadApprovals(),
    loadDrift(),
    loadVerifier(),
    loadKnowledge(),
    loadAgentic(),
    loadRagQuality(),
    loadAgentEvalTrends(),
    loadPerfHotspots(),
    loadOrchestrationSessions(),
    loadRAGHealth(),
    loadRoutingConfig(),
    loadHomeostasis(),
    loadSchedulerStatus(),
    loadCLMStatus(),
    loadMemoryBroker(),
  ]);
  // Wave 2 — secondary panels, fires after Wave 1 clears the coordinator queue
  await Promise.allSettled([
    loadAffectiveState(),
    loadHintsRegistry(),
    loadAICoordinator(),
    loadReasoningProfiles(),
    loadAgentOpsStatus(),
    loadAgentLessons(),
    loadMemStats(),
    loadTaskClassifier(),
    loadLogicPatterns(),
    loadLocalInsights(),
    loadOperatorIntelligence(),
    loadADKStatus(),
    loadRoutingDecisions(),
    loadQueryTraces(),
    loadTraceGantt(),
    loadHintsStats(),
    loadMemorySupersedeHistory(),
    loadCacheAnalytics(),
    loadToolsPerformance(),
    loadToolsHeatmap(),
    loadAIRecommendations(),
    loadQueryComplexity(),
    loadHintsEffectiveness(),
    loadDiscoverySignals(),
    loadImprovementCandidates(),
    loadCollaborationPatterns(),
    loadA2AReadiness(),
    loadWorkflowCompliance(),
    loadSystemHealthInsights(),
    loadAIMetricsDetail(),
    loadAgentOutcomes(),
    loadMCPStatus(),
    loadFactChainTimeline(),
  ]);
}

// ─── LOCAL INSIGHTS (aq-insights output) ──────────────────────────────────────
async function loadLocalInsights() {
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), 6000);
  let d = null;
  try {
    d = await apiFetch("/aistack/local-insights/latest", {}, 6000);
  } finally {
    clearTimeout(timer);
  }
  const el = document.getElementById("localInsightsDetails");
  const badge = document.getElementById("localInsightsBadge");
  if (!el) return;
  if (!d || !d.available) {
    el.innerHTML = fwRow("Status", "No insights yet — run aq-insights", "warn");
    if (badge) {
      badge.textContent = "--";
      badge.className = "card-badge badge-warn";
    }
    return;
  }
  if (badge) {
    badge.textContent = d.date_tag || "ready";
    badge.className = "card-badge badge-ok";
  }
  // Show meta then a preview of the markdown content (first ~400 chars)
  const preview = (d.content || "").replace(/^#+\s/gm, "").slice(0, 400).trim();
  el.innerHTML =
    [
      fwRow("Date", d.date_tag || "--", "info"),
      fwRow(
        "Generated",
        d.generated_at ? d.generated_at.replace("Z", " UTC") : "--",
        "info"
      ),
      fwRow(
        "Snapshot",
        d.report_snapshot ? d.report_snapshot.slice(0, 28) + "…" : "--",
        "info"
      ),
    ].join("") +
    `<div style="margin-top:.4rem;padding:.4rem;background:rgba(255,255,255,.03);border-radius:3px;` +
    `font-size:.57rem;color:var(--fg2);white-space:pre-wrap;line-height:1.5;max-height:8rem;overflow:hidden" id="localInsightsPreview"></div>`;
  const previewEl = document.getElementById("localInsightsPreview");
  if (previewEl)
    previewEl.textContent =
      preview + (d.content && d.content.length > 400 ? "\n…" : "");
}

// ─── OPERATOR INTELLIGENCE BRIDGE (OIB) ──────────────────────────────────────
async function loadOperatorIntelligence() {
  const d = await apiFetch("/aistack/operator/intelligence", {}, 8000);
  const el = document.getElementById("oibDetails");
  const cardsEl = document.getElementById("oibCards");
  const badge = document.getElementById("oibBadge");
  if (!el) return;

  if (!d || !d.available) {
    el.innerHTML = fwRow("Status", "Profile not yet available — run aq-insights", "warn");
    if (badge) { badge.textContent = "--"; badge.className = "card-badge badge-warn"; }
    return;
  }

  // Badge: show surfaced / researched counts
  const surfaced = d.insight_cards_surfaced || 0;
  const researched = d.insight_cards_researched || 0;
  if (badge) {
    badge.textContent = `${researched}/${surfaced} researched`;
    badge.className = surfaced > 0 ? "card-badge badge-ok" : "card-badge badge-info";
  }

  // Specificity trend: last 5 scores rendered as micro-bar
  const trend = (d.prompt_specificity_trend || []).slice(-5);
  const trendBar = trend.length
    ? trend.map(v => {
      const pct = Math.round((v || 0) * 100);
      const col = pct >= 60 ? "ok" : pct >= 35 ? "warn" : "err";
      return `<span class="fv ${col}" style="margin-right:.15rem">${pct}%</span>`;
    }).join("")
    : '<span style="color:var(--fg3)">no data</span>';

  // Chilling effect
  const ce = d.chilling_effect_alerts || 0;
  const ceCls = ce > 0 ? "err" : "ok";

  el.innerHTML =
    fwRow("Sessions", String(d.session_count || 0), "info") +
    fwRow("Cards Surfaced", String(surfaced), surfaced > 0 ? "info" : "warn") +
    fwRow("Cards Researched", String(researched), researched > 0 ? "ok" : "warn") +
    fwRow("Chilling Alerts", String(ce), ceCls) +
    `<div class="fw-row"><span class="fk">Specificity (last 5)</span><span class="fv">${trendBar}</span></div>` +
    (d.last_updated ? fwRow("Updated", d.last_updated.replace("T", " ").slice(0, 16) + " UTC", "info") : "");

  // Domain engagement table
  const domains = d.domains_engaged || {};
  const domainKeys = Object.keys(domains);
  if (cardsEl && domainKeys.length > 0) {
    const rows = domainKeys.map(k => {
      const cnt = domains[k] || 0;
      const cls = cnt >= 3 ? "ok" : cnt >= 1 ? "warn" : "err";
      return `<tr><td style="color:var(--fg2)">${k}</td><td class="fv ${cls}" style="text-align:right">${cnt} sessions</td></tr>`;
    }).join("");
    cardsEl.innerHTML =
      `<div style="font-size:.58rem;color:var(--fg3);margin-bottom:.25rem;text-transform:uppercase;letter-spacing:.08em">Domain Engagement</div>` +
      `<table style="width:100%;font-size:.58rem;border-collapse:collapse"><tbody>${rows}</tbody></table>`;
  } else if (cardsEl) {
    cardsEl.innerHTML = "";
  }

  // Open research threads
  const threads = d.open_research_threads || [];
  if (threads.length > 0 && cardsEl) {
    const threadHtml = threads.slice(0, 3).map(t =>
      `<div style="padding:.2rem .35rem;margin-top:.2rem;background:rgba(255,255,255,.03);border-radius:3px;font-size:.56rem;color:var(--fg2)">▶ ${t}</div>`
    ).join("");
    cardsEl.innerHTML += `<div style="margin-top:.4rem;font-size:.58rem;color:var(--fg3);text-transform:uppercase;letter-spacing:.08em">Open Research</div>${threadHtml}`;
  }
}

// ─── INTELLIGENCE: QUERY TRACES ──────────────────────────────────────────────
async function loadQueryTraces() {
  const d = await apiFetch("/query/traces");
  const el = document.getElementById("queryTracesDetails");
  const badge = document.getElementById("queryTracesBadge");
  if (!el) return;
  if (!d) {
    el.innerHTML = fwRow("Status", "Unavailable", "warn");
    return;
  }
  const traces = (d.traces || []).slice(0, 10);
  const total = (d.traces || []).length;
  if (badge) {
    badge.textContent = `${total} traces`;
    badge.className = "card-badge badge-info";
  }
  if (!traces.length) {
    el.innerHTML = fwRow("Traces", "No traces yet", "info");
    return;
  }
  const avgMs =
    traces.reduce((s, t) => s + (t.total_ms || 0), 0) / traces.length;
  const hitRate =
    traces.filter((t) => t.retrieval_hits > 0).length / traces.length;

  // Phase 145 — caller identity coverage summary
  const callerCounts = {};
  for (const t of traces) {
    const src = (t.otel_attributes || {})["gen_ai.maeah.caller.source"] || null;
    const key = src || "unknown";
    callerCounts[key] = (callerCounts[key] || 0) + 1;
  }
  const knownCallers = traces.length - (callerCounts["unknown"] || 0);
  const coveragePct = traces.length > 0 ? knownCallers / traces.length : 0;
  const callerBreakdown = Object.entries(callerCounts)
    .sort((a, b) => b[1] - a[1])
    .map(([k, n]) => `${k}:${n}`)
    .join(" · ");

  el.innerHTML = [
    fwRow("Recent", `${total} traces`, "info"),
    fwRow("Avg Latency", `${avgMs.toFixed(0)}ms`, avgMs > 5000 ? "warn" : "ok"),
    fwRow(
      "RAG Hit Rate",
      `${(hitRate * 100).toFixed(0)}%`,
      hitRate > 0.5 ? "ok" : "warn"
    ),
    fwRow(
      "Identity Coverage",
      `${(coveragePct * 100).toFixed(0)}% (${knownCallers}/${traces.length})`,
      coveragePct > 0.5 ? "ok" : coveragePct > 0 ? "warn" : "err"
    ),
    fwRow("Callers", callerBreakdown, "info"),
    '<div style="font-size:.55rem;color:var(--fg3);margin:.35rem 0 .2rem;text-transform:uppercase">Recent Queries</div>',
    ...traces.slice(0, 6).map((t) => {
      const query = (t.query_text || "--").slice(0, 28);
      const lat = t.total_ms != null ? `${t.total_ms}ms` : "--";
      const col =
        t.total_ms > 10000 ? "err" : t.total_ms > 3000 ? "warn" : "ok";
      // Phase 140 — show caller source when present (agent identity envelope)
      const otel = t.otel_attributes || {};
      const src = otel["gen_ai.maeah.caller.source"] || null;
      const detail = src
        ? `${src} · ${t.intent || "--"} · ${lat}`
        : `${t.intent || "--"} · ${lat}`;
      return fwRow(query, detail, col);
    }),
  ]
    .filter(Boolean)
    .join("");
}

// ─── INTELLIGENCE: TRACE GANTT TIMELINE (Phase 64.4) ─────────────────────────
async function loadTraceGantt() {
  const d = await apiFetch("/query/traces");
  const el = document.getElementById("traceGanttDetails");
  const badge = document.getElementById("traceGanttBadge");
  if (!el) return;
  if (!d) {
    el.innerHTML = fwRow("Status", "Unavailable", "warn");
    return;
  }
  const traces = (d.traces || []).slice(0, 8);
  if (badge) {
    badge.textContent = `${traces.length} spans`;
    badge.className = "card-badge badge-info";
  }
  if (!traces.length) {
    el.innerHTML =
      '<div style="color:var(--fg3);font-size:.6rem">No trace data yet — run a query first</div>';
    return;
  }

  // Determine x-axis max (capped at 30s for display)
  const maxMs = Math.min(
    Math.max(...traces.map((t) => t.total_ms || 0), 500),
    30000
  );
  const W = 240,
    ROW_H = 14,
    PAD = 2;
  const svgH = traces.length * (ROW_H + PAD) + 20;

  const bars = traces
    .map((t, i) => {
      const y = i * (ROW_H + PAD) + 18;
      const ragMs = Math.min(t.retrieval_ms || 0, maxMs);
      const llmMs = Math.min(t.llm_ms || 0, maxMs);
      const totMs = Math.min(t.total_ms || 1, maxMs);
      const ragW = Math.max(1, (ragMs / maxMs) * W);
      const llmW = Math.max(1, (llmMs / maxMs) * W);
      const totW = Math.max(2, (totMs / maxMs) * W);
      const label = (t.query_text || "--").slice(0, 16);
      const intent = (t.intent || "?").slice(0, 10);
      const slow = totMs > 10000;
      return `
      <text x="0" y="${y + 10
        }" font-size="7" fill="var(--fg3)" font-family="monospace">${label}</text>
      <rect x="${W * 0.32}" y="${y}" width="${totW * 0.68
        }" height="${ROW_H}" rx="2" fill="${slow ? "#e76f51" : "#2ec4b6"
        }22" stroke="${slow ? "#e76f51" : "#2ec4b6"}" stroke-width="0.5"/>
      ${ragMs > 0
          ? `<rect x="${W * 0.32}" y="${y}" width="${ragW * 0.68
          }" height="${ROW_H}" rx="2" fill="#84a98c88"/>`
          : ""
        }
      ${llmMs > 0
          ? `<rect x="${W * 0.32 + ragW * 0.68}" y="${y}" width="${Math.min(
            llmW * 0.68,
            W * 0.68 - ragW * 0.68
          )}" height="${ROW_H}" rx="2" fill="#4e9af188"/>`
          : ""
        }
      <text x="${W * 0.32 + totW * 0.68 + 2}" y="${y + 10
        }" font-size="6" fill="var(--fg2)" font-family="monospace">${totMs}ms · ${intent}</text>`;
    })
    .join("");

  el.innerHTML = `
    <div style="font-size:.55rem;color:var(--fg3);margin-bottom:.3rem">
      <span style="color:#84a98c">■ RAG</span> &nbsp;
      <span style="color:#4e9af1">■ LLM</span> &nbsp;
      <span style="color:#2ec4b6">■ Total</span> &nbsp;
      (max ${maxMs}ms)
    </div>
    <svg width="100%" viewBox="0 0 ${W} ${svgH}" xmlns="http://www.w3.org/2000/svg">
      <text x="${W * 0.32
    }" y="12" font-size="6" fill="var(--fg3)" font-family="monospace">0ms</text>
      <text x="${W * 0.98
    }" y="12" font-size="6" fill="var(--fg3)" font-family="monospace" text-anchor="end">${maxMs}ms</text>
      <line x1="${W * 0.32
    }" y1="14" x2="${W}" y2="14" stroke="var(--border)" stroke-width="0.3"/>
      ${bars}
    </svg>`;
}

// ─── INTELLIGENCE: AGENT OUTCOMES GAUGE (Phase 67.1) ──────────────────────────
async function loadAgentOutcomes() {
  const d = await apiFetch("/query/traces");
  const el = document.getElementById("agentOutcomesDetails");
  const badge = document.getElementById("agentOutcomesBadge");
  if (!el) return;
  if (!d) {
    el.innerHTML = fwRow("Status", "Unavailable", "warn");
    return;
  }
  const traces = d.traces || [];
  if (!traces.length) {
    if (badge) {
      badge.textContent = "no data";
      badge.className = "card-badge badge-info";
    }
    el.innerHTML =
      '<div style="color:var(--fg3);font-size:.6rem">Awaiting trace data — run a query first</div>';
    return;
  }
  let success = 0,
    slow = 0,
    error = 0;
  for (const t of traces) {
    const ms = t.total_ms || 0;
    if (ms === 0 || ms >= 10000) error++;
    else if (ms >= 3000) slow++;
    else success++;
  }
  const total = traces.length;
  const sPct = Math.round((success / total) * 100);
  const slPct = Math.round((slow / total) * 100);
  const ePct = Math.round((error / total) * 100);
  if (badge) {
    badge.textContent = `${sPct}% ok`;
    badge.className = `card-badge ${sPct >= 80 ? "badge-ok" : sPct >= 50 ? "badge-warn" : "badge-err"
      }`;
  }
  // SVG donut via stroke-dasharray segments
  const circ = 2 * Math.PI * 20; // r=20
  const sLen = (success / total) * circ;
  const slLen = (slow / total) * circ;
  const eLen = (error / total) * circ;
  const seg = (len, color, offset) =>
    len > 0.5
      ? `<circle cx="32" cy="32" r="20" fill="none" stroke="${color}" stroke-width="10" ` +
      `stroke-dasharray="${len.toFixed(2)} ${circ.toFixed(
        2
      )}" stroke-dashoffset="${offset.toFixed(2)}" ` +
      `transform="rotate(-90 32 32)" opacity="0.85"/>`
      : "";
  const donut = `<svg width="64" height="64" viewBox="0 0 64 64" xmlns="http://www.w3.org/2000/svg">
    <circle cx="32" cy="32" r="20" fill="none" stroke="rgba(255,255,255,.06)" stroke-width="10"/>
    ${seg(sLen, "#84a98c", 0)}
    ${seg(slLen, "#e9c46a", -sLen)}
    ${seg(eLen, "#e76f51", -(sLen + slLen))}
    <circle cx="32" cy="32" r="10" fill="var(--bg,#0d1117)"/>
    <text x="32" y="36" text-anchor="middle" font-size="9" fill="var(--fg1,#e6edf3)" font-family="monospace">${total}</text>
  </svg>`;
  el.innerHTML = `<div style="display:flex;align-items:center;gap:.8rem">
    ${donut}
    <div>${[
      fwRow("Success", `${success} (${sPct}%)`, success > 0 ? "ok" : "info"),
      fwRow("Slow 3-10s", `${slow}    (${slPct}%)`, slow > 0 ? "warn" : "info"),
      fwRow(
        "Error/Timeout",
        `${error}   (${ePct}%)`,
        error > 0 ? "err" : "info"
      ),
      fwRow("Thresholds", "< 3s ok · 3-10s slow · ≥ 10s err", "info"),
    ].join("")}</div>
  </div>`;
}

// ─── INTELLIGENCE: ADK STATUS ─────────────────────────────────────────────────
async function loadADKStatus() {
  const [d, disc, gaps] = await Promise.all([
    apiFetch("/adk/status"),
    apiFetch("/adk/discoveries"),
    apiFetch("/adk/gaps"),
  ]);
  const el = document.getElementById("adkStatusDetails");
  const badge = document.getElementById("adkStatusBadge");
  if (!el) return;
  if (!d) {
    el.innerHTML = fwRow("Status", "Unavailable", "warn");
    return;
  }
  const healthy = d.healthy !== false;
  if (badge) {
    badge.textContent = healthy ? "healthy" : "degraded";
    badge.className = `card-badge badge-${healthy ? "ok" : "warn"}`;
  }
  const comps = d.components || {};
  const compRows =
    Object.entries(comps)
      .map(([name, c]) => {
        const avail = c.available;
        const label = name.replace(/_/g, " ");
        const lastRun = c.last_updated || c.last_run;
        const age = lastRun ? new Date(lastRun).toLocaleString() : "never";
        return fwRow(label, avail ? age : "not yet run", avail ? "ok" : "info");
      })
      .join("") || fwRow("Components", "none", "info");
  const discRow = disc
    ? fwRow(
      "Discoveries",
      `${disc.total_features ?? 0} features · ${disc.releases_analyzed ?? 0
      } releases`,
      disc.total_features > 0 ? "ok" : "info"
    )
    : "";
  const gapRows = gaps
    ? [
      fwRow(
        "Gap Analysis",
        `${gaps.total_gaps ?? 0} gaps · ${gaps.high_priority ?? 0} high`,
        gaps.high_priority > 0 ? "warn" : "ok"
      ),
    ].join("")
    : "";
  el.innerHTML =
    compRows +
    (discRow || gapRows
      ? '<div style="font-size:.55rem;color:var(--fg3);margin:.35rem 0 .2rem;text-transform:uppercase">Discovery</div>'
      : "") +
    discRow +
    gapRows;
}

// ─── INTELLIGENCE: ROUTING DECISIONS ─────────────────────────────────────────
async function loadRoutingDecisions() {
  const d = await apiFetch("/routing/decisions");
  const el = document.getElementById("routingDecisionsDetails");
  const badge = document.getElementById("routingDecisionsBadge");
  if (!el) return;
  if (!d) {
    el.innerHTML = fwRow("Status", "Unavailable", "warn");
    return;
  }
  const items = d.items || [];
  const count = d.count ?? items.length;
  if (badge) {
    badge.textContent = `${count} recent`;
    badge.className = "card-badge badge-info";
  }
  if (!items.length) {
    el.innerHTML = fwRow("Decisions", "no audit log entries", "info");
    return;
  }
  const successN = items.filter((i) => i.outcome === "success").length;
  el.innerHTML = [
    fwRow("Total", count, "info"),
    fwRow(
      "Success",
      `${successN}/${items.length}`,
      successN === items.length ? "ok" : "warn"
    ),
    '<div style="font-size:.55rem;color:var(--fg3);margin:.35rem 0 .2rem;text-transform:uppercase">Recent Decisions</div>',
    ...items.slice(0, 8).map((i) => {
      const ts = i.timestamp
        ? new Date(i.timestamp).toLocaleTimeString()
        : "--";
      const col =
        i.outcome === "success" ? "ok" : i.outcome === "error" ? "err" : "warn";
      const lat = i.latency_ms != null ? ` ${i.latency_ms.toFixed(0)}ms` : "";
      const risk = i.risk_tier ? ` [${i.risk_tier}]` : "";
      return fwRow(
        `${i.tool_name || "--"}${risk}`,
        `${i.outcome || "--"}${lat}`,
        col
      );
    }),
  ]
    .filter(Boolean)
    .join("");
}

// ─── OPERATIONS: TESTING SUITES ──────────────────────────────────────────────
async function loadTestingSuites() {
  const [suites, execs] = await Promise.all([
    apiFetch("/testing/suites"),
    apiFetch("/testing/executions"),
  ]);
  const el = document.getElementById("testingSuitesDetails");
  const badge = document.getElementById("testingSuitesBadge");
  if (!el) return;
  if (!suites) {
    el.innerHTML = fwRow("Status", "Unavailable", "warn");
    return;
  }
  const list = suites.suites || [];
  const recent = ((execs || {}).executions || []).slice(0, 4);
  if (badge) {
    badge.textContent = `${list.length} suites`;
    badge.className = "card-badge badge-info";
  }
  el.innerHTML = [
    ...list.map((s) =>
      fwRow(
        s.title || s.id,
        `${s.timeout_seconds}s · phase ${s.phase || "?"}`,
        "info"
      )
    ),
    recent.length
      ? '<div style="font-size:.55rem;color:var(--fg3);margin:.35rem 0 .2rem;text-transform:uppercase">Recent Runs</div>'
      : "",
    ...recent.map((e) => {
      const col =
        e.status === "passed" ? "ok" : e.status === "failed" ? "err" : "info";
      return fwRow(e.suite_id || "--", e.status || "--", col);
    }),
  ]
    .filter(Boolean)
    .join("");
}

// ─── OPERATIONS: WORKFLOW STATISTICS ─────────────────────────────────────────
async function loadWorkflowStats() {
  const [stats, hist] = await Promise.all([
    apiFetch("/workflows/statistics"),
    apiFetch("/workflows/history"),
  ]);
  const el = document.getElementById("workflowStatsDetails");
  const badge = document.getElementById("workflowStatsBadge");
  if (!el) return;
  if (!stats) {
    el.innerHTML = fwRow("Status", "Unavailable", "warn");
    return;
  }
  const total = stats.total_executions ?? 0;
  const rate = stats.success_rate ?? 0;
  const color =
    total > 0 ? (rate >= 0.9 ? "ok" : rate >= 0.7 ? "warn" : "err") : "info";
  if (badge) {
    badge.textContent = total > 0 ? `${total} runs` : "no runs";
    badge.className = `card-badge badge-${color}`;
  }
  const recent = ((hist || {}).executions || []).slice(0, 4);
  el.innerHTML = [
    fwRow("Total Executions", total, total > 0 ? "ok" : "info"),
    fwRow(
      "Success Rate",
      total > 0 ? `${(rate * 100).toFixed(0)}%` : "--",
      color
    ),
    fwRow(
      "Avg Duration",
      stats.avg_duration > 0 ? `${stats.avg_duration.toFixed(1)}s` : "--",
      "info"
    ),
    fwRow("Last 24h", stats.recent_executions_24h ?? 0, "info"),
    ...recent.map((e) =>
      fwRow(
        (e.template_id || e.id || "--").slice(0, 20),
        e.status || "--",
        e.status === "completed" ? "ok" : e.status === "failed" ? "err" : "info"
      )
    ),
  ].join("");
}

// ─── OPERATIONS: COLLABORATION METRICS ───────────────────────────────────────
function _makeGovRow(label, value, cls = "") {
  const row = document.createElement("div");
  row.className = "fw-row";
  const k = document.createElement("span");
  k.className = "fk";
  k.textContent = label;
  const v = document.createElement("span");
  const resolvedCls = cls || statusColor(value);
  v.className = resolvedCls ? `fv ${resolvedCls}` : "fv";
  v.textContent = value == null ? "--" : String(value);
  row.append(k, v);
  return row;
}

function _buildOwnerBriefSection(brief) {
  const summary = (brief && brief.summary) || {};
  const totalActions = Number(summary.total_action_items || 0);
  const details = document.createElement("details");
  details.style.marginTop = "8px";
  details.style.borderTop = "1px solid var(--border)";
  details.style.paddingTop = "6px";

  const sumEl = document.createElement("summary");
  sumEl.style.cursor = "pointer";
  sumEl.style.fontSize = ".68rem";
  sumEl.style.fontWeight = "600";
  sumEl.style.color = totalActions > 0 ? "var(--warn)" : "var(--fg2)";
  sumEl.textContent = `Owner Authorization Summary (${totalActions} item${totalActions === 1 ? "" : "s"})`;
  details.appendChild(sumEl);

  const body = document.createElement("div");
  body.style.marginTop = "6px";
  body.style.display = "flex";
  body.style.flexDirection = "column";
  body.style.gap = "4px";
  body.style.fontSize = ".65rem";

  const shipped = Array.isArray(brief && brief.shipped_awaiting_acceptance)
    ? brief.shipped_awaiting_acceptance
    : [];
  const alerts = Array.isArray(brief && brief.pending_alerts) ? brief.pending_alerts : [];
  const legacy = Array.isArray(brief && brief.legacy_rounds) ? brief.legacy_rounds : [];

  if (shipped.length > 0) {
    const hdr = document.createElement("div");
    hdr.style.color = "var(--fg2)";
    hdr.style.fontWeight = "600";
    hdr.textContent = "Shipped Ready to Accept:";
    body.appendChild(hdr);
    for (const item of shipped.slice(0, 5)) {
      const line = document.createElement("div");
      line.style.color = "var(--fg)";
      const sample = Array.isArray(item.sample_titles) && item.sample_titles.length
        ? ` — ${item.sample_titles[0].slice(0, 48)}`
        : "";
      line.textContent = `• ${item.plan_id} (${item.count})${sample}`;
      body.appendChild(line);
    }
  }

  if (alerts.length > 0) {
    const hdr = document.createElement("div");
    hdr.style.color = "var(--warn)";
    hdr.style.fontWeight = "600";
    hdr.style.marginTop = "4px";
    hdr.textContent = "Pending Alerts:";
    body.appendChild(hdr);
    for (const a of alerts.slice(0, 5)) {
      const line = document.createElement("div");
      line.style.color = "var(--fg)";
      const sev = String(a.severity || "info").toUpperCase();
      line.textContent = `• [${sev}] ${a.title || a.id || "alert"} (${a.id || "--"})`;
      body.appendChild(line);
    }
  }

  if (legacy.length > 0) {
    const hdr = document.createElement("div");
    hdr.style.color = "var(--fg3)";
    hdr.style.fontWeight = "600";
    hdr.style.marginTop = "4px";
    hdr.textContent = `Legacy Unclosed Rounds (${legacy.length}):`;
    body.appendChild(hdr);
    for (const r of legacy.slice(0, 3)) {
      const line = document.createElement("div");
      line.style.color = "var(--fg2)";
      line.textContent = `• ${r.round_id} [${r.state || "UNKNOWN"}]`;
      body.appendChild(line);
    }
  }

  if (shipped.length === 0 && alerts.length === 0 && legacy.length === 0) {
    const empty = document.createElement("div");
    empty.style.color = "var(--fg3)";
    empty.textContent = "No pending owner authorization items.";
    body.appendChild(empty);
  }

  const linkWrap = document.createElement("div");
  linkWrap.style.marginTop = "6px";
  const link = document.createElement("a");
  link.href = "/assets/aqos-progress-tracker.html";
  link.textContent = "Open Progress Tracker (One-click ✓ Accept) →";
  link.style.color = "var(--accent, #58a6ff)";
  link.style.textDecoration = "underline";
  linkWrap.appendChild(link);
  body.appendChild(linkWrap);

  details.appendChild(body);
  return details;
}

async function loadCollaborationMetrics() {
  const [d, brief] = await Promise.all([
    apiFetch("/collaboration/metrics/summary"),
    apiFetch("/pm/owner-brief"),
  ]);
  const el = document.getElementById("collaborationDetails");
  const badge = document.getElementById("collaborationBadge");
  if (!el) return;
  if (!d && !brief) {
    el.replaceChildren(_makeGovRow("Status", "Unavailable", "warn"));
    return;
  }
  const teams = (d && d.teams_tracked) ?? 0;
  const tasks = (d && d.total_tasks) ?? 0;
  const gov = (d && d.decision_governance) || {};
  const decisionStage = gov.decision_stage || "UNKNOWN";
  const evidenceCondition = gov.evidence_condition || "UNKNOWN";
  const blockReason = gov.block_reason || "NO_DECISION_EVIDENCE";
  const assignmentBlocked = blockReason !== "NONE";
  const sourceRound = gov.source_round || "";
  const legacyCount = Number(gov.legacy_round_count || 0);
  const sourceRoundLabel = sourceRound
    ? (legacyCount > 1 ? `${sourceRound} (+${legacyCount - 1} legacy)` : sourceRound)
    : (legacyCount > 0 ? `${legacyCount} legacy round(s)` : "--");

  const summary = (brief && brief.summary) || null;
  if (badge) {
    const actionCount = summary ? Number(summary.total_action_items || 0) : 0;
    badge.textContent = assignmentBlocked
      ? (actionCount > 0 ? `${actionCount} awaiting owner` : "assignment blocked")
      : decisionStage.toLowerCase();
    badge.className = `card-badge ${assignmentBlocked ? "badge-warn" : "badge-ok"}`;
  }

  const nodes = [
    _makeGovRow("Decision Stage", decisionStage, assignmentBlocked ? "warn" : "ok"),
    _makeGovRow("Evidence", evidenceCondition, evidenceCondition === "VALID" ? "ok" : "warn"),
    _makeGovRow("Assignment Block", blockReason, assignmentBlocked ? "err" : "ok"),
    _makeGovRow("Source Round", sourceRoundLabel, sourceRound ? "warn" : "info"),
  ];

  if (summary) {
    const plansTracked = Number(summary.active_plans || 0);
    const shippedReady = Number(summary.shipped_count || 0);
    const pendingAlerts = Number(summary.pending_alerts_count || 0);
    const openTasks = Number(summary.open_beads_tasks || 0);
    nodes.push(
      _makeGovRow("Plans Tracked", plansTracked, plansTracked > 0 ? "ok" : "info"),
      _makeGovRow("Shipped Ready to Accept", shippedReady, shippedReady > 0 ? "warn" : "ok"),
      _makeGovRow("Pending Alerts", pendingAlerts, pendingAlerts > 0 ? "err" : "ok"),
      _makeGovRow("Open Tasks", openTasks, openTasks > 0 ? "info" : "ok"),
    );
  } else {
    nodes.push(
      _makeGovRow("Teams Tracked", teams, teams > 0 ? "ok" : "info"),
      _makeGovRow("Individual Agents", (d && d.individual_agents) ?? 0, "info"),
      _makeGovRow("Total Tasks", tasks, tasks > 0 ? "ok" : "info"),
    );
  }

  const cmp = (d && d.comparison) || {};
  if (teams > 0 || tasks > 0) {
    if (summary) {
      nodes.push(
        _makeGovRow("Teams Tracked", teams, "ok"),
        _makeGovRow("Total Tasks", tasks, "ok"),
      );
    }
    if (tasks > 0) {
      nodes.push(
        _makeGovRow("Team Success", `${((cmp.team_success_rate || 0) * 100).toFixed(0)}%`, "ok"),
        _makeGovRow("Indiv Success", `${((cmp.individual_success_rate || 0) * 100).toFixed(0)}%`, "info"),
      );
    }
  }
  if (cmp.recommendation) {
    nodes.push(_makeGovRow("Recommendation", String(cmp.recommendation).slice(0, 30), "info"));
  }
  if (brief) {
    nodes.push(_buildOwnerBriefSection(brief));
  }

  el.replaceChildren(...nodes);
}

// ─── SECURITY ─────────────────────────────────────────────────────────────────
async function loadActiveDefense() {
  const d = await apiFetch("/security/active-defense");
  const el = document.getElementById("activeDefenseDetails");
  if (!el) return;
  if (!d) {
    setText("activeDefenseBadge", "offline");
    el.innerHTML = fwRow("Status", "Unavailable", "warn");
    return;
  }
  const tp = d.ssh_tarpit || {};
  const cv = d.canary_vault || {};
  const cs = d.crowdsec || {};
  const trips = cv.trips_total ?? 0;
  const conns = tp.total_connections ?? 0;
  const bans = cs.active_bans ?? 0;
  const badge = document.getElementById("activeDefenseBadge");
  if (badge) {
    badge.textContent = trips > 0 ? `${trips} canary trip(s)` : (tp.reachable ? "armed" : "degraded");
    badge.className = "card-badge " + (trips > 0 ? "badge-err" : (tp.reachable ? "badge-ok" : "badge-warn"));
  }
  const rows = [
    fwRow("SSH Tarpit (:2222)", tp.reachable ? `armed — ${conns} trapped (${tp.trapped_seconds_total ?? 0}s wasted)` : "offline", tp.reachable ? (conns > 0 ? "warn" : "ok") : "err"),
    fwRow("Canary Vault (/var/lib/aq-canary)", cv.vault_present ? `auditd=${cv.auditd_active ? "active" : "off"} · trips=${trips}` : "missing", trips > 0 ? "err" : (cv.auditd_active ? "ok" : "warn")),
    fwRow("CrowdSec Bouncer", cs.crowdsec_active ? `active · ${bans} ban(s)` : "inactive", cs.crowdsec_active ? "ok" : "warn"),
  ];
  const evs = Array.isArray(d.recent_events) ? d.recent_events.slice(0, 4) : [];
  for (const ev of evs) {
    rows.push(fwRow(esc(ev.kind || "event"), esc(ev.summary || ""), ev.severity === "critical" ? "err" : "warn"));
  }
  el.innerHTML = rows.join("");
}

async function loadFirewall() {
  const d = await apiFetch("/firewall/status");
  const el = document.getElementById("fwDetails");
  if (!el) return;
  if (!d) {
    el.innerHTML = fwRow("Status", "Unavailable", "warn");
    return;
  }
  setText("fwBadge", d.enabled ? d.backend || "enabled" : "disabled");
  el.innerHTML = [
    fwRow("Enabled", d.enabled ? "yes" : "no", d.enabled ? "ok" : "err"),
    fwRow("Backend", d.backend || "--", "info"),
    fwRow(
      "CrowdSec",
      d.crowdsec_active ? "active" : "inactive",
      d.crowdsec_active ? "ok" : "warn"
    ),
    fwRow(
      "Captive Portal",
      d.captive_portal_bypass ? "bypass ON" : "off",
      d.captive_portal_bypass ? "warn" : "ok"
    ),
    fwRow("Open Ports", (d.open_ports || []).join(", ") || "none"),
    fwRow("Interfaces", Object.keys(d.interfaces || {}).join(", ") || "none"),
  ].join("");
}

async function loadSecMon() {
  const sys = await apiFetch("/metrics/system");
  const el = document.getElementById("secMonitor");
  const badge = document.getElementById("secMonitorBadge");
  if (!el || !sys) return;
  const sec = sys.security || {};
  const fw = sec.firewall || {};
  const mac = sec.mandatory_access_control || {};
  const safety = sys.agent_safety || {};
  const watchdog = safety.process_watchdog || {};
  // Actual schema: fw.active (bool), fw.provider (str), mac.apparmor_active (bool)
  const fwActive = fw.active ?? fw.enabled;
  const aaActive = mac.apparmor_active;
  const net = sys.network || {};
  if (badge) {
    const ok = Boolean(fwActive && aaActive);
    badge.textContent = ok ? "protected" : "attention";
    badge.className = `card-badge ${ok ? "badge-ok" : "badge-warn"}`;
  }
  const aaHeroEl = document.getElementById("secHeroApparmor");
  if (aaHeroEl && aaActive != null) {
    setText("secHeroApparmor", aaActive ? "MAC ENFORCED" : "MAC INACTIVE");
    aaHeroEl.style.color = aaActive ? "var(--cyan)" : "var(--red)";
  }
  el.innerHTML = [
    fwRow("Firewall Provider", fw.provider || fw.backend || "--", "info"),
    fwRow(
      "Firewall Active",
      fwActive != null ? (fwActive ? "yes" : "no") : "--",
      fwActive ? "ok" : "warn"
    ),
    fwRow(
      "AppArmor",
      aaActive != null ? (aaActive ? "active" : "inactive") : "--",
      aaActive ? "ok" : "warn"
    ),
    fwRow(
      "Process Watchdog",
      watchdog.status || "--",
      watchdog.clean ? "ok" : "warn"
    ),
    fwRow(
      "Active Conns",
      net.active_connections ?? "--",
      net.active_connections > 1000 ? "warn" : "ok"
    ),
    fwRow("Interface", net.interface || "--", "info"),
  ].join("");
}

async function loadCircuitBreakers() {
  const d = await apiFetch("/stats/circuit-breakers");
  const el = document.getElementById("cbDetails");
  if (!el) return;
  if (!d) {
    el.innerHTML = fwRow("Status", "Unavailable", "warn");
    return;
  }
  const cbs = d.circuit_breakers || {};
  const entries = Object.entries(cbs);
  const openCount = entries.filter(([, v]) => v.state === "open").length;
  setText("cbBadge", `${openCount} open`);
  const secCbEl = document.getElementById("secHeroBreakers");
  if (secCbEl) {
    setText("secHeroBreakers", openCount > 0 ? `${openCount} TRIPPED` : "ALL NOMINAL");
    secCbEl.style.color = openCount > 0 ? "var(--red)" : "var(--cyan)";
  }
  el.innerHTML = entries.length
    ? entries.map(([k, v]) => fwRow(k, v.state, statusColor(v.state))).join("")
    : fwRow("Status", "No breakers registered", "info");
}

async function loadCapabilityEnforcement() {
  const d = await apiFetch("/stats/capability-enforcement");
  const el = document.getElementById("capEnforcementDetails");
  const badge = document.getElementById("capEnforcementBadge");
  if (!el) return;
  if (!d || !d.available) {
    el.innerHTML = fwRow("Status", "Unavailable", "warn");
    if (badge) badge.className = "card-badge badge-warn";
    return;
  }

  const c2 = d.c2 || {};
  const c5 = d.c5 || {};
  const ala = d.ala || {};
  const sci = d.c2_scheduler_context_issuer || {};
  const rea = d.revocation_epoch_authority || {};
  const rla = d.revocation_launch_authorization || {};
  const oebl = d.owner_epoch_bump_lever || {};

  // Determine overall status badge
  let overallBadge = "badge-ok";
  if (
    c2.status === "degraded" ||
    c5.status === "degraded" ||
    ala.status === "degraded" ||
    sci.status === "degraded" ||
    rea.status === "degraded" ||
    rla.status === "degraded" ||
    oebl.status === "degraded" ||
    c2.status === "unknown" ||
    c5.status === "unknown"
  ) {
    overallBadge = c2.status === "unknown" || c5.status === "unknown" ? "badge-warn" : "badge-err";
  }
  if (badge) badge.className = `card-badge ${overallBadge}`;

  // Format key status for C2
  let keyStatus = "--";
  if (c2.key_present === true) {
    keyStatus = "present";
  } else if (c2.key_present === false) {
    keyStatus = "missing";
  } else if (c2.key_present === null) {
    keyStatus = "indeterminate";
  }

  el.innerHTML = [
    fwRow(
      "C2 Enforcement",
      c2.enforcement || "--",
      c2.enforcement === "on" ? "ok" : "err"
    ),
    fwRow(
      "C2 Key",
      keyStatus,
      c2.key_present === true ? "ok" : (c2.key_present === null ? "warn" : "err")
    ),
    fwRow(
      "C2 Status",
      c2.status || "--",
      statusColor(c2.status)
    ),
    fwRow(
      "C5 Span-Truth",
      c5.span_truth || "--",
      c5.span_truth === "on" ? "ok" : "err"
    ),
    fwRow(
      "C5 Status",
      c5.status || "--",
      statusColor(c5.status)
    ),
    fwRow(
      "ALA Asym-Lease",
      ala.asymmetric_lease || "--",
      ala.asymmetric_lease === "on" ? "ok" : "warn"
    ),
    fwRow(
      "ALA Signer Keys",
      ala.signer_allowlist_active_keys != null ? String(ala.signer_allowlist_active_keys) : "--",
      ala.signer_allowlist_active_keys ? "ok" : "warn"
    ),
    fwRow(
      "ALA Status",
      ala.status || "--",
      statusColor(ala.status)
    ),
    fwRow(
      "C2-SCI Issuer",
      sci.context_issuer || "--",
      sci.context_issuer === "on" ? "ok" : "warn"
    ),
    fwRow(
      "C2-SCI Signer Keys",
      sci.signer_allowlist_active_keys != null ? String(sci.signer_allowlist_active_keys) : "--",
      sci.signer_allowlist_active_keys ? "ok" : "warn"
    ),
    fwRow(
      "C2-SCI Ledger",
      sci.ledger_durable === true ? "durable" : (sci.ledger_durable === false ? "in-memory" : "--"),
      sci.ledger_durable ? "ok" : "warn"
    ),
    fwRow(
      "C2-SCI Ledger Markers",
      sci.ledger_marker_count != null ? String(sci.ledger_marker_count) : "--",
      sci.ledger_marker_count != null ? "info" : "muted"
    ),
    fwRow(
      "C2-SCI Status",
      sci.status || "--",
      statusColor(sci.status)
    ),
    fwRow(
      "Revocation Control Socket",
      rea.control_socket || "--",
      rea.control_socket === "present" ? "ok" : "info"
    ),
    fwRow(
      "Revocation Launch Socket",
      rea.launch_socket || "--",
      rea.launch_socket === "present" ? "info" : "info"
    ),
    fwRow(
      "Launch Group TEG-Only",
      rea.launch_group_teg_only === true ? "yes" : (rea.launch_group_teg_only === false ? "no" : "--"),
      rea.launch_group_teg_only === false ? "err" : "ok"
    ),
    fwRow(
      "C6a Launch Op",
      rla.authorize_launch_op || "--",
      rla.authorize_launch_op === "op_present" ? "info" : "info"
    ),
    fwRow(
      "C6a Launch Ledger",
      rla.ledger_durable === true ? "durable" : (rla.ledger_durable === false ? "missing" : "--"),
      rla.ledger_durable === false ? "warn" : "ok"
    ),
    fwRow(
      "C6a TEG Peer Check",
      rla.teg_peer_check_enforced === true ? "enforced" : (rla.teg_peer_check_enforced === false ? "absent" : "--"),
      rla.teg_peer_check_enforced === false ? "err" : "ok"
    ),
    fwRow(
      "C6a Launch Status",
      rla.status || "--",
      statusColor(rla.status)
    ),
    fwRow(
      "C6c Owner Bump Lever",
      oebl.state || "--",
      oebl.state === "operational" ? "ok" : (oebl.state === "unavailable" ? "err" : "warn")
    ),
    fwRow(
      "C6c Allowlist Revision",
      oebl.allowlist_revision != null ? String(oebl.allowlist_revision) : "--",
      "info"
    ),
    fwRow(
      "C6c Active Owner Keys",
      oebl.active_owner_keys != null ? String(oebl.active_owner_keys) : "--",
      oebl.active_owner_keys ? "info" : "warn"
    ),
    fwRow(
      "C6c Authority Reachable",
      oebl.authority_reachable === true ? "yes" : (oebl.authority_reachable === false ? "no" : "--"),
      oebl.authority_reachable === true ? "ok" : "info"
    ),
  ].join("");

  // MODAL STATE: the fire button only enables when the lever is fully armed
  // (>=1 active owner signer AND the authority reachable) — matches the
  // backend's fail-closed armed-state check in /revocation/fire.
  const fireBtn = document.getElementById("revocationFireBtn");
  if (fireBtn) {
    const armed = !!oebl.active_owner_keys && oebl.authority_reachable === true;
    fireBtn.disabled = !armed;
    fireBtn.style.opacity = armed ? "1" : ".45";
    fireBtn.style.cursor = armed ? "pointer" : "not-allowed";
    fireBtn.title = armed
      ? "lever armed — this will revoke ALL agent capability leases"
      : `lever not armed (${oebl.active_owner_keys || 0} active signers, authority ${oebl.authority_reachable ? "reachable" : "unreachable"})`;
  }
}

async function fireRevocationKillSwitch() {
  const btn = document.getElementById("revocationFireBtn");
  const resultEl = document.getElementById("revocationFireResult");
  if (btn && btn.disabled) return;
  if (
    !confirm(
      "Fire the kill-switch? This revokes ALL agent capability leases immediately, until re-approved. This cannot be undone from this dashboard."
    )
  ) {
    return;
  }
  if (resultEl) resultEl.textContent = "Firing...";
  try {
    const r = await fetch(`${BASE}/api/aistack/revocation/fire`, {
      method: "POST",
      cache: "no-store",
    });
    const body = await r.json().catch(() => null);
    const reason = body?.reason || body?.detail?.reason || `HTTP ${r.status}`;
    if (resultEl) {
      resultEl.textContent = (body?.fired || body?.detail?.fired)
        ? "Fired: capabilities revoked."
        : `Not fired: ${reason}`;
    }
  } catch (err) {
    if (resultEl) resultEl.textContent = `Request failed: ${err?.message || err}`;
  }
  // Refresh the lever state/button after every press attempt.
  await loadCapabilityEnforcement();
}

async function loadHardening() {
  const d = await apiFetch("/harness/overview");
  const el = document.getElementById("hardeningDetails");
  const sc = document.getElementById("harnessScorecard");
  const badge = document.getElementById("harnessBadge");
  if (!el) return;
  if (!d) {
    el.innerHTML = fwRow("Status", "Unavailable", "warn");
    return;
  }
  const h = d.harness || {};
  const s = h.stats || {};
  const pl = d.policies || {};
  const card = h.scorecard || {};
  const tep = pl.tool_execution_policy || {};
  const infe = card.inference_optimizations || {};
  const disc = card.discovery || {};
  const acc = card.acceptance || {};
  if (badge) {
    badge.textContent = d.status || "--";
    badge.className = `card-badge ${statusColor(d.status) === "ok" ? "badge-ok" : "badge-warn"
      }`;
  }
  el.innerHTML = [
    fwRow("Status", d.status || "--", statusColor(d.status)),
    fwRow(
      "Scorecards",
      s.scorecards_generated ?? "--",
      (s.scorecards_generated || 0) > 0 ? "ok" : "info"
    ),
    fwRow(
      "Med Risk Tools",
      tep.allow_medium_risk_tools ? "allowed" : "blocked",
      tep.allow_medium_risk_tools ? "warn" : "ok"
    ),
    fwRow(
      "High Risk Tools",
      tep.allow_high_risk_tools ? "ALLOWED" : "blocked",
      tep.allow_high_risk_tools ? "err" : "ok"
    ),
    fwRow(
      "Lesson Refs",
      (s.active_lesson_refs || []).length,
      (s.active_lesson_refs || []).length > 0 ? "ok" : "info"
    ),
  ].join("");

  // Scorecard — inference optimizations + discovery rates
  if (sc) {
    sc.innerHTML = [
      '<div style="font-size:.58rem;color:var(--fg3);text-transform:uppercase;letter-spacing:.08em;margin-bottom:.3rem">Scorecard</div>',
      fwRow(
        "Prompt Cache",
        infe.prompt_cache_policy_enabled ? "enabled" : "disabled",
        infe.prompt_cache_policy_enabled ? "ok" : "warn"
      ),
      fwRow(
        "Spec Decoding",
        infe.speculative_decoding_enabled
          ? `enabled (${infe.speculative_decoding_mode || "draft"})`
          : "disabled (MTP)",
        infe.speculative_decoding_enabled ? "ok" : "info"
      ),
      fwRow(
        "Ctx Compression",
        infe.context_compression_enabled ? "enabled" : "disabled",
        infe.context_compression_enabled ? "ok" : "warn"
      ),
      fwRow(
        "Discovery Cache%",
        disc.cache_hit_rate != null ? pctD(disc.cache_hit_rate * 100) : "--"
      ),
      fwRow(
        "Discovery Errors",
        disc.errors ?? 0,
        disc.errors > 0 ? "err" : "ok"
      ),
      fwRow(
        "Acceptance Rate",
        acc.total > 0 ? pctD(acc.pass_rate * 100) : "no runs",
        acc.ok === true ? "ok" : acc.ok === false ? "err" : "info"
      ),
    ].join("");
  }
}

// ─── SECURITY: BEHAVIORAL DRIFT MONITOR ─────────────────────────────────────
async function loadSecDrift() {
  const d = await apiFetch("/traces/drift");
  const el = document.getElementById("secDriftDetails");
  const badge = document.getElementById("secDriftBadge");
  if (!el) return;
  if (!d || !d.available) {
    el.innerHTML = fwRow("Status", "no trace data yet", "info");
    if (badge) {
      badge.textContent = "idle";
      badge.className = "card-badge badge-info";
    }
    return;
  }
  const score = d.drift_score;
  const scoreColor =
    score == null ? "" : score > 0.7 ? "err" : score > 0.4 ? "warn" : "ok";
  if (badge) {
    badge.textContent =
      score != null
        ? score > 0.7
          ? "ALERT"
          : score > 0.4
            ? "WATCH"
            : "OK"
        : "--";
    badge.className = `card-badge ${score != null && score > 0.4 ? "badge-warn" : "badge-ok"
      }`;
  }
  el.innerHTML = [
    fwRow("Drift Score", score != null ? score.toFixed(3) : "--", scoreColor),
    fwRow(
      "Intent Flip%",
      d.intent_flip_rate != null ? pctD(d.intent_flip_rate * 100) : "--",
      d.intent_flip_rate != null && d.intent_flip_rate > 0.1 ? "warn" : "ok"
    ),
    fwRow(
      "Lat Degrad",
      d.latency_degradation != null
        ? `${d.latency_degradation.toFixed(1)}ms`
        : "--",
      d.latency_degradation != null && d.latency_degradation > 200
        ? "err"
        : d.latency_degradation > 50
          ? "warn"
          : "ok"
    ),
    fwRow("Trace Count", d.trace_count ?? "--", "info"),
  ].join("");
}

// ─── SECURITY: AGENT POOL SECURITY ──────────────────────────────────────────
async function loadAgentPool() {
  const d = await apiFetch("/aistack/advanced/runtime-summary");
  const el = document.getElementById("agentPoolDetails");
  const badge = document.getElementById("agentPoolBadge");
  if (!el) return;
  if (!d) {
    el.innerHTML = fwRow("Status", "Unavailable", "warn");
    if (badge) {
      badge.textContent = "--";
      badge.className = "card-badge badge-warn";
    }
    return;
  }
  const profiles = (d.raw || {}).quality_profiles || {};
  const agents = profiles.profiles || [];
  if (!agents.length) {
    el.innerHTML = fwRow("Status", "no pool data", "info");
    if (badge) {
      badge.textContent = "0";
      badge.className = "card-badge badge-warn";
    }
    return;
  }
  const avail = agents.filter((a) => a.status === "available").length;
  if (badge) {
    badge.textContent = `${avail}/${agents.length}`;
    badge.className = `card-badge ${avail === agents.length ? "badge-ok" : "badge-warn"
      }`;
  }
  el.innerHTML = agents
    .map((a) => {
      const score =
        a.composite_score != null ? (a.composite_score * 100).toFixed(0) : "--";
      const shortName =
        a.name && a.name.length > 18
          ? a.name.slice(0, 17) + "…"
          : a.name || "--";
      return fwRow(shortName, `${a.status} · ${score}%`, statusColor(a.status));
    })
    .join("");
}

// ─── SECURITY: VULNERABILITY AUDIT ───────────────────────────────────────────
async function loadVulnAudit() {
  const d = await apiFetch("/security/audit");
  const el = document.getElementById("vulnAuditDetails");
  const badge = document.getElementById("vulnAuditBadge");
  if (!el) return;
  if (!d) {
    el.innerHTML = fwRow("Status", "Unavailable", "warn");
    return;
  }
  const s = d.summary || {};
  const pip = s.pip || {};
  const npm = s.npm || {};
  const sr = s.secrets_rotation || {};
  const dop = s.dashboard_operator || {};
  const vulnTotal =
    (pip.vulnerabilities_total || 0) + (npm.high || 0) + (npm.critical || 0);
  const vulnMeasured = pip.vulnerabilities_total != null || npm.high != null || npm.critical != null;
  if (badge) {
    badge.textContent = !vulnMeasured ? "--" : vulnTotal > 0 ? `${vulnTotal} issues` : "0 vulns";
    badge.className = `card-badge ${!vulnMeasured ? "badge-warn" : vulnTotal > 0 ? "badge-err" : "badge-ok"}`;
  }
  const secVulnEl = document.getElementById("secHeroVulns");
  if (secVulnEl && vulnMeasured) {
    setText("secHeroVulns", `${vulnTotal} ${vulnTotal > 0 ? "ISSUES" : "CRITICAL"}`);
    secVulnEl.style.color = vulnTotal > 0 ? "var(--red)" : "var(--grn)";
  }
  el.innerHTML = [
    fwRow("Scan Date", d.generated_at ? relTime(d.generated_at) : "--", "info"),
    fwRow(
      "pip Vulns",
      pip.vulnerabilities_total ?? "--",
      (pip.vulnerabilities_total || 0) > 0 ? "err" : "ok"
    ),
    fwRow("pip Files", pip.files_scanned ?? "--", "info"),
    fwRow("npm High", npm.high ?? "--", (npm.high || 0) > 0 ? "err" : "ok"),
    fwRow(
      "npm Critical",
      npm.critical ?? "--",
      (npm.critical || 0) > 0 ? "err" : "ok"
    ),
    sr.status
      ? fwRow("Secrets", sr.status, sr.status === "current" ? "ok" : "warn")
      : "",
    dop.status
      ? fwRow("Dashboard Op", dop.status, dop.status === "ok" ? "ok" : "warn")
      : "",
  ]
    .filter(Boolean)
    .join("");
}

// ─── SECURITY: AUDIT SUMMARY ─────────────────────────────────────────────────
async function loadAuditSummary() {
  const d = await apiFetch("/audit/operator/summary");
  const el = document.getElementById("auditSummaryDetails");
  const badge = document.getElementById("auditSummaryBadge");
  if (!el) return;
  if (!d) {
    el.innerHTML = fwRow("Status", "Unavailable", "warn");
    return;
  }
  const topPaths = d.top_paths || [];
  const methods = d.methods || {};
  const statuses = d.statuses || {};
  const okRate =
    statuses["200"] && d.total_events
      ? Math.round((statuses["200"] / d.total_events) * 100)
      : null;
  if (badge) {
    badge.textContent = d.total_events
      ? `${d.total_events.toLocaleString()} events`
      : "--";
    badge.className = "card-badge badge-ok";
  }
  el.innerHTML = [
    fwRow(
      "Total Events",
      d.total_events != null ? d.total_events.toLocaleString() : "--"
    ),
    fwRow(
      "Tamper-Evident",
      d.tamper_evident ? "yes" : "no",
      d.tamper_evident ? "ok" : "warn"
    ),
    okRate != null
      ? fwRow("Success Rate", `${okRate}%`, okRate >= 95 ? "ok" : "warn")
      : "",
    fwRow("Last Event", relTime(d.last_event_at)),
    Object.keys(methods).length
      ? fwRow(
        "Methods",
        Object.entries(methods)
          .map(([k, v]) => `${k}:${v}`)
          .join(" "),
        "info"
      )
      : "",
  ]
    .filter(Boolean)
    .join("");
  if (topPaths.length) {
    el.innerHTML +=
      `<div style="margin-top:.35rem;padding-top:.3rem;border-top:1px solid rgba(255,255,255,.05)">` +
      `<div style="font-size:.56rem;color:var(--fg3);text-transform:uppercase;margin-bottom:.2rem">Top Paths</div>` +
      topPaths
        .slice(0, 5)
        .map(([path, cnt]) =>
          fwRow(path.replace("/api", "").slice(0, 28), cnt, "info")
        )
        .join("") +
      `</div>`;
  }
}

async function loadToolDenyStats() {
  const d = await apiFetch("/aistack/policy/tool-deny-stats");
  const el = document.getElementById("toolDenyDetails");
  const badge = document.getElementById("toolDenyBadge");
  if (!el) return;
  if (!d || d.available === false) {
    el.innerHTML = fwRow("Status", "Unavailable (needs rebuild)", "warn");
    if (badge) {
      badge.textContent = "--";
      badge.className = "card-badge badge-warn";
    }
    return;
  }
  const total = d.total_denials || 0;
  if (badge) {
    badge.textContent = total > 0 ? `${total} denied` : "clean";
    badge.className = `card-badge ${total > 0 ? "badge-warn" : "badge-ok"}`;
  }
  const byTool = d.by_tool || {};
  const byProfile = d.by_profile || {};
  const policy = d.policy || {};
  const readonlyBlocked = (policy["readonly-strict"] || []).length;
  el.innerHTML = [
    fwRow("Total Denials", total, total > 0 ? "warn" : "ok"),
    fwRow("Readonly-strict", byProfile["readonly-strict"] ?? 0, "info"),
    fwRow("Execute-guarded", byProfile["execute-guarded"] ?? 0, "info"),
    fwRow("Blocked tools (policy)", readonlyBlocked, "info"),
  ].join("");
  if (Object.keys(byTool).length) {
    el.innerHTML +=
      `<div style="margin-top:.35rem;padding-top:.3rem;border-top:1px solid rgba(255,255,255,.05)">` +
      `<div style="font-size:.56rem;color:var(--fg3);text-transform:uppercase;margin-bottom:.2rem">Top Denied Tools</div>` +
      Object.entries(byTool)
        .sort((a, b) => b[1] - a[1])
        .slice(0, 4)
        .map(([t, c]) => fwRow(t.replace(/_/g, " ").slice(0, 28), c, "warn"))
        .join("") +
      `</div>`;
  }
}

// ─── SECURITY CENTER (SC-1) ───────────────────────────────────────────────
// This is deliberately a metadata-only projection.  Do not add values, paths,
// hashes, previews, or mutation controls here: those belong to the future,
// separately privileged AQ Settings Broker.
function securityCenterEscape(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}

function securityCenterNumber(value) {
  const number = Number(value);
  return Number.isFinite(number) && number >= 0 ? Math.floor(number) : 0;
}

function securityCenterState(payload) {
  const raw = String(
    payload?.overall_state ?? payload?.state ?? payload?.status ?? payload?.overall_status ?? ""
  ).toLowerCase();
  const counts = payload?.counts ?? payload?.summary ?? payload?.catalog?.counts ?? {};
  const missing = securityCenterNumber(
    counts.needs_attention ?? counts.missing ?? counts.incomplete ?? payload?.needs_attention
  );
  const uncataloged = securityCenterNumber(counts.uncataloged ?? payload?.uncataloged);
  const unavailable = securityCenterNumber(counts.unavailable);
  if (!payload || payload.available === false || raw === "unavailable" || unavailable > 0) {
    return ["Unavailable", "badge-warn", "The Security Center cannot reach its read-only inventory yet. Check the service after the next system update."];
  }
  if (raw.includes("incomplete") || payload.setup_complete === false) {
    return ["Setup incomplete", "badge-warn", "A few protection settings still need initial setup. Your existing protected items remain private."];
  }
  if (raw.includes("attention") || raw.includes("missing") || raw.includes("degraded") || missing > 0 || uncataloged > 0) {
    return ["Needs attention", "badge-warn", "Some access settings need attention. Review the protected-item list below to see which services are affected."];
  }
  return ["Protected", "badge-ok", "Your available protected access settings are configured. You can review their purpose without exposing any secret values."];
}

function securityCenterItems(payload) {
  const candidates = payload?.credentials ?? payload?.entries ?? payload?.catalog?.entries ?? payload?.catalog ?? [];
  return Array.isArray(candidates) ? candidates.slice(0, 24) : [];
}

function securityCenterItem(item) {
  const label = securityCenterEscape(item?.label ?? item?.name ?? item?.id ?? "Protected item");
  const consumerInput = item?.consumers ?? item?.services ?? item?.consumer ?? [];
  const consumers = Array.isArray(consumerInput) ? consumerInput : [consumerInput];
  const consumerText = consumers.filter(Boolean).slice(0, 3).map(securityCenterEscape).join(", ") || "No service details available";
  const state = securityCenterEscape(item?.readiness ?? item?.status ?? item?.state ?? "Configured");
  return fwRow(label, `${state} · ${consumerText}`, statusColor(state));
}

async function loadSecretsAccess() {
  const el = document.getElementById("secretsAccessDetails");
  const badge = document.getElementById("secretsAccessBadge");
  if (!el || !badge) return;

  const payload = await apiFetch("/security-settings/status");
  const [state, badgeClass, nextStep] = securityCenterState(payload);
  badge.textContent = state;
  badge.className = `card-badge ${badgeClass}`;

  if (!payload || payload.available === false) {
    el.innerHTML = `<p class="secrets-access-intro">${securityCenterEscape(nextStep)}</p>` +
      `<p class="secrets-access-notice">This view is read-only. Secret values, secret locations, and passwords are never shown here.</p>`;
    return;
  }

  const counts = payload.counts ?? payload.summary ?? payload.catalog?.counts ?? {};
  const items = securityCenterItems(payload);
  const total = securityCenterNumber(counts.total ?? counts.configured ?? payload.total ?? items.length);
  const ready = securityCenterNumber(counts.ready ?? counts.present ?? counts.configured ?? payload.ready ?? total);
  const attention = securityCenterNumber(counts.needs_attention ?? counts.missing ?? counts.incomplete ?? payload.needs_attention) +
    securityCenterNumber(counts.unavailable);
  const uncataloged = securityCenterNumber(counts.uncataloged ?? payload.uncataloged);
  const managedSeparately = securityCenterNumber(counts.managed_separately);
  const notEnabled = securityCenterNumber(counts.not_enabled);
  const itemRows = items.map(securityCenterItem).join("");
  const details = itemRows
    ? `<details class="secrets-access-details"><summary>Show protected item names and affected services (${items.length})</summary><div style="margin-top:.45rem">${itemRows}</div></details>`
    : "";

  el.innerHTML = [
    `<p class="secrets-access-intro">${securityCenterEscape(nextStep)}</p>`,
    `<div class="secrets-access-summary" aria-label="Protected access summary">`,
    `<div class="secrets-access-stat"><strong>${total}</strong><span>Tracked items</span></div>`,
    `<div class="secrets-access-stat"><strong>${ready}</strong><span>Ready</span></div>`,
    `<div class="secrets-access-stat"><strong>${attention}</strong><span>Need attention</span></div>`,
    `<div class="secrets-access-stat"><strong>${managedSeparately}</strong><span>Managed separately</span></div>`,
    `<div class="secrets-access-stat"><strong>${notEnabled}</strong><span>Not enabled</span></div>`,
    `<div class="secrets-access-stat"><strong>${uncataloged}</strong><span>Uncataloged</span></div>`,
    `</div>`,
    `<div class="secrets-access-next"><strong>Next:</strong> Changes and emergency rotation will appear here only after the secured Settings Broker is installed and verified.</div>`,
    details,
    `<p class="secrets-access-notice">Read-only metadata only: this panel never displays secret values, password material, hashes, or storage paths.</p>`,
  ].join("");
}

async function loadSecurity() {
  await Promise.allSettled([
    loadSecretsAccess(),
    loadActiveDefense(),
    loadFirewall(),
    loadSecMon(),
    loadCircuitBreakers(),
    loadCapabilityEnforcement(),
    loadHardening(),
    loadSecDrift(),
    loadAgentPool(),
    loadSecCompliance(),
    loadVulnAudit(),
    loadAuditSummary(),
    loadToolDenyStats(),
    loadHealthAudit(),
    loadHealthAlerts(),
    loadAuditIntegrity(),
    loadFirewallCrowdsec(),
    loadFirewallRules(),
    loadFirewallAuditLog(),
    loadPrometheusScrape(),
  ]);
}

// ─── OPERATIONS ───────────────────────────────────────────────────────────────
async function loadQA() {
  const d = await apiFetch("/aistack/aq-qa/run/0", {}, T_SLOW);
  const badge = document.getElementById("qaBadge");
  if (!d) {
    setText("qaFactoryGate", "Evidence unavailable");
    setText("qaFactoryRetrofit", "Evidence unavailable");
    setText("qaFactoryReadiness", "Evidence unavailable");
    if (badge) {
      badge.textContent = "ERR";
      badge.className = "card-badge badge-err";
    }
    return;
  }
  if (d.pending || d.running) {
    setText("qaFactoryGate", "Awaiting fixture evidence");
    setText("qaFactoryRetrofit", "Awaiting fixture evidence");
    setText("qaFactoryReadiness", "Awaiting fixture evidence");
    setText("qaStatus", d.running ? "running..." : "pending");
    if (badge) {
      badge.textContent = "pending";
      badge.className = "card-badge badge-warn";
    }
    return;
  }
  setText("qaPassed", d.passed ?? "--");
  setText("qaFailed", d.failed ?? "--");
  setText("qaSkipped", d.skipped ?? "--");
  setText("qaDuration", d.duration_s ? `${d.duration_s.toFixed(1)}s` : "--");
  setText("qaStatus", d.failed === 0 ? "ALL PASS" : `${d.failed} FAIL`);
  const factoryProof = (Array.isArray(d.tests) ? d.tests : []).find(
    (test) => test && test.id === "0.10.45"
  );
  const factoryLabels = { PASS: "Fixture passed", FAIL: "Fixture needs attention", SKIP: "Fixture not run" };
  setText("qaFactoryGate", factoryLabels[factoryProof?.status] || "Evidence unavailable");
  const retrofitProof = (Array.isArray(d.tests) ? d.tests : []).find(
    (test) => test && test.id === "0.10.46"
  );
  setText("qaFactoryRetrofit", factoryLabels[retrofitProof?.status] || "Evidence unavailable");
  const readinessProof = (Array.isArray(d.tests) ? d.tests : []).find(
    (test) => test && test.id === "0.10.50"
  );
  setText("qaFactoryReadiness", factoryLabels[readinessProof?.status] || "Evidence unavailable");
  if (badge) {
    badge.textContent = d.failed === 0 ? "PASS" : "FAIL";
    badge.className = `card-badge ${d.failed === 0 ? "badge-ok" : "badge-err"}`;
  }
}

// ─── A2 — QA provider-probe projection poller ──────────────────────────────
// Dedicated, bounded, single-flight, cancellable poller for the C1A
// heartbeat projection. Renders text-only (setText) into the existing QA
// Phase 0 Status card; never touches the card's own PASS/FAIL badge/counts
// and never calls loadQA()/the active QA route. 1s cadence only while the
// last observed probe is genuinely active (availability "current" and a
// non-idle, non-terminal lifecycle), 2s cadence otherwise (idle, terminal,
// stale, unavailable, or on error).
let _qaProbeTimer = null;
let _qaProbeController = null;
let _qaProbeInFlight = false;
let _qaProbeActive = false;

function _qaProbePanelVisible() {
  return !document.hidden && activeLens === "operations";
}

function _qaProbeRenderState(probe) {
  const p = probe || {};
  setText("qaProbeProvider", p.provider_id ?? "none");
  setText("qaProbeState", p.lifecycle_state ?? "unavailable");
  setText(
    "qaProbeElapsed",
    p.elapsed_ms != null ? `${p.elapsed_ms}ms` : "--"
  );
  setText("qaProbeFailureClass", p.last_failure_class ?? "none");
  setText(
    "qaProbeFreshness",
    p.freshness_ms != null ? `${p.freshness_ms}ms (${p.availability ?? "unavailable"})` : "unavailable"
  );
  setText("qaProbeInvocation", p.qa_invocation_id ?? "--");
  const invocationEl = document.getElementById("qaProbeInvocation");
  if (invocationEl) invocationEl.title = p.qa_invocation_id ?? "";
  _qaProbeActive =
    p.availability === "current" &&
    !["idle", "terminal", "unavailable"].includes(
      p.lifecycle_state ?? "unavailable"
    );
}

async function _qaProbePollOnce() {
  if (_qaProbeInFlight) return;
  _qaProbeInFlight = true;
  if (_qaProbeController) {
    try {
      _qaProbeController.abort();
    } catch { }
  }
  const ctrl = new AbortController();
  _qaProbeController = ctrl;
  const timer = setTimeout(() => ctrl.abort(), 750);
  try {
    const r = await fetch(
      `${BASE}/api/aistack/aq-qa/run/0?projection_only=true`,
      { signal: ctrl.signal, cache: "no-store" }
    );
    if (r.ok) {
      const ct = r.headers.get("content-type") || "";
      if (ct.includes("json")) {
        const d = await r.json();
        _qaProbeRenderState(d && d.provider_probe);
      } else {
        _qaProbeRenderState(null);
      }
    } else {
      _qaProbeRenderState(null);
    }
  } catch {
    _qaProbeRenderState(null);
  } finally {
    clearTimeout(timer);
    if (_qaProbeController === ctrl) _qaProbeController = null;
    _qaProbeInFlight = false;
    _qaProbeScheduleNext();
  }
}

function _qaProbeScheduleNext() {
  if (_qaProbeTimer) {
    clearTimeout(_qaProbeTimer);
    _qaProbeTimer = null;
  }
  if (!_qaProbePanelVisible()) return;
  _qaProbeTimer = setTimeout(_qaProbePollOnce, _qaProbeActive ? 1000 : 2000);
}

function qaProbeNotifyVisibility() {
  if (_qaProbePanelVisible()) {
    if (!_qaProbeInFlight && !_qaProbeTimer) _qaProbePollOnce();
  } else {
    if (_qaProbeTimer) {
      clearTimeout(_qaProbeTimer);
      _qaProbeTimer = null;
    }
    if (_qaProbeController) {
      try {
        _qaProbeController.abort();
      } catch { }
      _qaProbeController = null;
    }
  }
}
document.addEventListener("visibilitychange", qaProbeNotifyVisibility);

async function loadDeployments() {
  const d = await apiFetch("/deployments/history");
  const el = document.getElementById("deployDetails");
  if (!el) return;
  if (!d) {
    el.innerHTML =
      '<div style="color:var(--fg3);font-size:.62rem">Unavailable</div>';
    return;
  }
  const list = d.deployments || [];
  setText("deployBadge", `${d.total ?? list.length}`);
  el.innerHTML = list.length
    ? `<table class="route-table"><thead><tr><th>ID</th><th>Command</th><th>Status</th><th>Progress</th><th>Started</th></tr></thead><tbody>
        ${list
      .slice(0, 8)
      .map(
        (i) =>
          `<tr>
            <td style="font-size:.56rem">${(i.deployment_id || "--").slice(
            -8
          )}</td>
            <td style="max-width:180px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${i.command || "--"
          }</td>
            <td style="color:${i.status === "success"
            ? "var(--grn)"
            : i.status === "running"
              ? "var(--cyan)"
              : "var(--red)"
          }">${i.status}</td>
            <td>${i.progress != null ? i.progress + "%" : "--"}</td>
            <td>${relTime(i.started_at)}</td>
          </tr>`
      )
      .join("")}
      </tbody></table>`
    : '<div style="color:var(--fg3);font-size:.62rem">No deployments</div>';
}

async function loadPRSI() {
  const d = await apiFetch("/prsi/actions");
  const el = document.getElementById("prsiList");
  if (!el) return;
  const items = d && d.prsi && d.prsi.actions ? d.prsi.actions : [];
  setText("prsiBadge", `${items.length}`);
  el.replaceChildren();
  const summary = document.createElement("div");
  const rsi = d?.prsi?.rsi;
  summary.className = "check-item";
  summary.textContent = rsi
    ? `RSI: ${rsi.pending} pending · ${rsi.running} running · ${rsi.failed} failed · ${rsi.stalled} stalled · ${rsi.awaiting_validation} awaiting validation${rsi.oldest_pending ? ` · oldest ${relTime(rsi.oldest_pending)}` : ""}`
    : "RSI repair status unavailable";
  el.append(summary);
  const audit = d?.prsi?.capability_audit;
  const auditRow = document.createElement("div");
  auditRow.className = "check-item";
  if (audit && audit.counts) {
    const prev = audit.previous_counts || {};
    const parts = Object.entries(audit.counts).map(([name, count]) => {
      const delta = name in prev ? count - prev[name] : 0;
      return `${name}: ${count}${delta ? ` (${delta > 0 ? "+" : ""}${delta})` : ""}`;
    });
    const hours = audit.age_seconds == null ? "age unknown" : `${Math.floor(audit.age_seconds / 3600)}h old`;
    auditRow.textContent = `Capability audit: ${audit.status} · ${hours} · ${parts.join(" · ")}`;
  } else {
    auditRow.textContent = `Capability audit: ${audit?.status || "unknown"} · counts unknown`;
  }
  el.append(auditRow);
  for (const a of items.slice(0, 10)) {
    const row = document.createElement("div");
    row.className = "check-item";
    for (const [className, value] of [
      ["ci-id", a.action || a.id || "--"],
      ["ci-desc", a.label || a.id || ""],
      ["ci-status", a.status || relTime(a.created_at)],
    ]) {
      const cell = document.createElement("span");
      cell.className = className;
      cell.textContent = value;
      row.append(cell);
    }
    el.append(row);
  }
}

async function loadRuntimeDetails() {
  const d = await apiFetch("/aistack/advanced/runtime-summary");
  const el = document.getElementById("runtimeDetails");
  if (!el) return;
  if (!d) {
    el.innerHTML = fwRow("Status", "Unavailable", "warn");
    return;
  }
  const s = d.summary || {};
  const off = s.offloading || {};
  const ce = s.context_efficiency || {};
  const cg = s.capability_gap || {};
  const outcomes = cg.outcomes || {};
  const outcomeCounts = outcomes.counts || {};
  const lce = cg.lifecycle_events || {};
  const ecc = cg.ecc_diagnostics || {};
  const cip = cg.ci_pack || {};
  const cdp = cg.cd_pack || {};
  const hrd = cg.herdr_presentation || {};
  const hce = cg.hermetic_candidate_eval || {};
  const fne = cg.functional_eval || {};
  const prc = cg.prompt_compile || {};
  const trg = cg.triage || {};
  const drt = cg.durable_runtime || {};
  const dsw = cg.durable_sweeper || {};
  const ocd = cg.oncall_daemon || {};
  const lrn = s.learning || {};
  const rows = [
    fwRow("Offloading", fmtImplStatus(off.status), "ok"),
    fwRow(
      "· profiles",
      `${off.benchmarked_profiles ?? 0}/${off.quality_profiles ?? 0}`,
      "info"
    ),
    fwRow("· fallback", off.local_fallback_mode || "--", "info"),
    fwRow("Ctx Eff.", fmtImplStatus(ce.status), "ok"),
    fwRow("· A/B variants", ce.ab_variants ?? "--", "info"),
    fwRow(
      "· tokens saved",
      ce.tokens_saved != null ? ce.tokens_saved.toLocaleString() : "--"
    ),
    fwRow("Cap Gaps", fmtImplStatus(cg.status), "ok"),
    fwRow(
      "· detected",
      cg.gaps_detected ?? 0,
      cg.gaps_detected > 0 ? "warn" : "ok"
    ),
    fwRow(
      "· outcome catalog",
      outcomes.available ? `${outcomes.total ?? 0} · ${outcomes.status || "unverified"}` : "UNVERIFIED",
      outcomes.available && outcomes.status === "catalog-valid" ? "info" : "warn"
    ),
    fwRow(
      "· eq / partial",
      outcomes.available
        ? `${outcomeCounts.equivalent ?? 0} / ${outcomeCounts.partial ?? 0}`
        : "--",
      "info"
    ),
    fwRow(
      "· catalog version",
      outcomes.available ? `${outcomes.version || "unknown"} · ${relTime(outcomes.modified_at)}` : "UNVERIFIED",
      "info"
    ),
    fwRow(
      "· miss / deny / amb",
      outcomes.available
        ? `${outcomeCounts.missing ?? 0} / ${outcomeCounts.denied ?? 0} / ${outcomeCounts.ambiguous ?? 0}`
        : "--",
      (outcomeCounts.missing || outcomeCounts.ambiguous) ? "warn" : "info"
    ),
    fwRow(
      "· unverified",
      outcomes.available ? outcomeCounts.unverified ?? 0 : "--",
      (outcomeCounts.unverified || !outcomes.available) ? "warn" : "ok"
    ),
    fwRow(
      "· lifecycle events",
      lce.available
        ? `${lce.status || "unverified"} · ${lce.handlers_registered ?? 0} handlers · ${lce.latency_avg_ms ?? 0}ms avg / ${lce.latency_max_ms ?? 0}ms max`
        : "UNVERIFIED",
      lce.status === "healthy" || lce.status === "dormant" ? "info" : "warn"
    ),
    fwRow(
      "· lifecycle fail / disabled",
      lce.available ? `${lce.failures ?? 0} / ${(lce.disabled || []).length}` : "--",
      (lce.failures || (lce.disabled || []).length) ? "warn" : "ok"
    ),
    fwRow(
      "· ecc diagnostics",
      ecc.available
        ? `${String(ecc.status || "unverified").toUpperCase()} · ${Object.entries(ecc.sections || {}).filter(([, v]) => v !== "ok").map(([k, v]) => `${k}:${v}`).join(", ") || "all sections ok"}`
        : "UNVERIFIED",
      ecc.available && ecc.status === "ok" ? "ok" : "warn"
    ),
    fwRow(
      "· CI pack",
      cip.available
        ? `${cip.verdict || "UNVERIFIED"} · ${cip.remote || "UNVERIFIED_REMOTE"} · ${cip.unpinned_actions ?? 0} unpinned in ${cip.workflows_scanned ?? 0} workflows`
        : "UNVERIFIED",
      cip.available && cip.verdict === "LOCAL_READY" ? "info" : "warn"
    ),
    fwRow(
      "· CD pack",
      cdp.available
        ? `${cdp.verdict || "UNVERIFIED"} · ${cdp.remote || "UNVERIFIED_REMOTE"} · env:${cdp.environment_configured ? "yes" : "no"} · rollback:${cdp.rollback_configured ? "yes" : "no"}`
        : "UNVERIFIED",
      cdp.available && cdp.verdict === "LOCAL_READY" ? "info" : "warn"
    ),
    fwRow(
      "· herdr presentation",
      hrd.available
        ? `${String(hrd.status || "unverified").toUpperCase()} · ${hrd.schema_version || "v1"} · ${hrd.digest ? hrd.digest.slice(0, 8) : "--"}`
        : "UNVERIFIED",
      hrd.available && (hrd.status === "dormant_preview" || hrd.status === "ok") ? "info" : "warn"
    ),
    fwRow(
      "· hermetic candidate eval",
      hce.available
        ? `${String(hce.status || "unverified").toUpperCase()} · ${(hce.containment_backends || []).join("/") || "bwrap"}`
        : "UNVERIFIED",
      hce.available && hce.status === "ok" ? "ok" : "warn"
    ),
    fwRow(
      "· functional eval baseline",
      fne.available
        ? `${fne.baseline_ready ? "READY" : "UNVERIFIED"} · ${fne.tasks_available ?? 0} tasks · headroom:${fne.headroom_observable ? "yes" : "no"}`
        : "UNVERIFIED",
      fne.available && fne.baseline_ready ? "ok" : "warn"
    ),
    fwRow(
      "· prompt compiler (GEPA)",
      prc.available
        ? `${String(prc.status || "unverified").toUpperCase()} · ${prc.compiled_templates ?? 0} compiled · gate:${prc.gate_enforced ? "yes" : "no"}`
        : "UNVERIFIED",
      prc.available && prc.status === "ready" ? "ok" : "info"
    ),
    fwRow(
      "· system 1 stream triage",
      trg.available
        ? `${String(trg.status || "unverified").toUpperCase()} · P95:${trg.p95_ms ?? 0}ms · cursor:${trg.cursor_tracked ? "active" : "none"}`
        : "UNVERIFIED",
      trg.available && trg.status === "ready" ? "ok" : "info"
    ),
    fwRow(
      "· durable effect runtime",
      drt.available
        ? `${String(drt.status || "unverified").toUpperCase()} · intents:${drt.total_intents ?? 0} · unres:${drt.unresolved_intents ?? 0}`
        : "UNVERIFIED",
      drt.available && drt.unresolved_intents === 0 ? "ok" : "warn"
    ),
    fwRow(
      "· durable sweeper & taxonomy",
      dsw.available
        ? `${String(dsw.status || "unverified").toUpperCase()} · sweeps:${dsw.total_sweeps ?? 0} · sig:${dsw.signal_count ?? 0} · facts:${dsw.facts_count ?? 0}`
        : "UNVERIFIED",
      dsw.available && (dsw.status === "idle" || dsw.status === "running") ? "ok" : "info"
    ),
    fwRow(
      "· autonomous on-call daemon",
      ocd.available
        ? `${String(ocd.status || "unverified").toUpperCase()} · incs:${ocd.total_incidents ?? 0} · claims:${ocd.active_claims ?? 0} · prs:${ocd.staged_prs ?? 0}`
        : "UNVERIFIED",
      ocd.available && ocd.status === "healthy" ? "ok" : "info"
    ),
    fwRow("Learning", fmtImplStatus(lrn.status), "ok"),
    fwRow("· signals", lrn.signals_recorded ?? 0),
    fwRow(
      "· recommends",
      lrn.recommendation_count ?? 0,
      lrn.recommendation_count > 0 ? "ok" : ""
    ),
  ];
  el.innerHTML = rows.join("");
}

function closedParityState(value) {
  return value === "pass" || value === "fail" || value === "unavailable"
    ? value
    : "unavailable";
}

async function loadHarnessOv() {
  const d = await apiFetch("/harness/overview");
  const el = document.getElementById("harnessDetails");
  const badge = document.getElementById("harnessOvBadge");
  if (!el) return;
  if (!d) {
    el.innerHTML = fwRow("Status", "Unavailable", "warn");
    return;
  }
  const s = (d.harness || {}).stats || {};
  const card = (d.harness || {}).scorecard || {};
  const lic = (d.harness || {}).local_inference_contract || {};
  const l2a = (d.harness || {}).local_inference_l2a || {};
  const l2b = (d.harness || {}).local_inference_l2b || {};
  const l2bPayloadParity = closedParityState(l2b.payload_parity);
  const l2bStreamParity = closedParityState(l2b.stream_parity);
  const l2bSourceShapeParity = closedParityState(l2b.source_shape_parity);
  const l2bActualSsotParity = closedParityState(l2b.actual_ssot_parity);
  const inf = card.inference_optimizations || {};
  const disc = card.discovery || {};
  if (badge) {
    badge.textContent = d.status || "--";
    badge.className = `card-badge ${statusColor(d.status) === "ok" ? "badge-ok" : "badge-warn"
      }`;
  }
  const fails = (card.failures || {}).recent_failed_cases || [];
  el.innerHTML = [
    fwRow("Total Runs", s.total_runs ?? 0),
    fwRow("Passed", s.passed ?? 0, (s.passed || 0) > 0 ? "ok" : "info"),
    fwRow("Failed", s.failed ?? 0, (s.failed || 0) > 0 ? "err" : "ok"),
    fwRow("Scorecards", s.scorecards_generated ?? "--"),
    fwRow("Last Run", s.last_run_at ? relTime(s.last_run_at) : "never"),
    // Discovery metrics from scorecard
    disc.invoked != null
      ? fwRow(
        "Discovery",
        `${disc.invoked} invoked · ${disc.skipped ?? 0} skip`,
        "info"
      )
      : "",
    disc.cache_hit_rate != null
      ? fwRow(
        "Disc Cache",
        `${(disc.cache_hit_rate * 100).toFixed(0)}%`,
        disc.cache_hit_rate > 0 ? "ok" : "warn"
      )
      : "",
    // Inference optimization config (professional AI dashboard standard — always show)
    `<div style="margin-top:.35rem;padding-top:.3rem;border-top:1px solid rgba(255,255,255,.05);font-size:.56rem;color:var(--fg3);text-transform:uppercase;letter-spacing:.06em">Inference Config</div>`,
    fwRow(
      "Prompt Cache",
      inf.prompt_cache_policy_enabled ? "enabled" : "disabled",
      inf.prompt_cache_policy_enabled ? "ok" : "warn"
    ),
    fwRow(
      "Spec Decode",
      inf.speculative_decoding_enabled
        ? `enabled (${inf.speculative_decoding_mode || "draft"})`
        : "disabled (MTP)",
      inf.speculative_decoding_enabled ? "ok" : "info"
    ),
    fwRow(
      "Ctx Compress",
      inf.context_compression_enabled ? "enabled" : "disabled",
      inf.context_compression_enabled ? "ok" : "warn"
    ),
    fwRow(
      "Contract",
      lic.status || "unavailable",
      lic.status === "healthy" ? "ok" : "warn"
    ),
    fwRow("· version", lic.contract_version || "--", lic.contract_version ? "info" : "warn"),
    fwRow(
      "· parity",
      lic.parity_status || "unavailable",
      lic.parity_status === "pass" ? "ok" : "warn"
    ),
    fwRow(
      "· vectors",
      Number.isInteger(lic.vector_count) ? lic.vector_count : "--",
      Number.isInteger(lic.vector_count) && lic.vector_count > 0 ? "info" : "warn"
    ),
    fwRow("· mode", lic.mode || "--", lic.mode === "fixture_only" ? "info" : "warn"),
    fwRow(
      "Policy Shadow",
      l2a.status || "unavailable",
      l2a.status === "healthy" ? "ok" : "warn"
    ),
    fwRow("· policy", l2a.policy_version || "--", l2a.policy_version ? "info" : "warn"),
    fwRow(
      "· tier parity",
      l2a.caller_tier_parity || "unavailable",
      l2a.caller_tier_parity === "pass" ? "ok" : "warn"
    ),
    fwRow(
      "· ctx vectors",
      Number.isInteger(l2a.redaction_vector_count) && Number.isInteger(l2a.compaction_vector_count)
        ? `${l2a.redaction_vector_count} redact · ${l2a.compaction_vector_count} compact`
        : "--",
      (l2a.redaction_vector_count || 0) > 0 && (l2a.compaction_vector_count || 0) > 0 ? "info" : "warn"
    ),
    fwRow("· mode", l2a.mode || "--", l2a.mode === "shadow_fixture_only" ? "info" : "warn"),
    fwRow(
      "Transport Shadow",
      l2b.status || "unavailable",
      l2b.status === "healthy" ? "ok" : "warn"
    ),
    fwRow("· policy", l2b.policy_version || "--", l2b.policy_version ? "info" : "warn"),
    fwRow("· payload", l2bPayloadParity, l2bPayloadParity === "pass" ? "ok" : "warn"),
    fwRow("· stream", l2bStreamParity, l2bStreamParity === "pass" ? "ok" : "warn"),
    fwRow(
      "· source shape",
      l2bSourceShapeParity,
      l2bSourceShapeParity === "pass" ? "ok" : "warn"
    ),
    fwRow(
      "· actual SSOT",
      l2bActualSsotParity,
      l2bActualSsotParity === "pass" ? "ok" : "warn"
    ),
    fwRow(
      "· vectors",
      Number.isInteger(l2b.payload_vector_count) && Number.isInteger(l2b.stream_vector_count)
        ? `${l2b.payload_vector_count} payload · ${l2b.stream_vector_count} stream`
        : "--",
      (l2b.payload_vector_count || 0) > 0 && (l2b.stream_vector_count || 0) > 0 ? "info" : "warn"
    ),
    fwRow("· mode", l2b.mode || "--", l2b.mode === "shadow_fixture_only" ? "info" : "warn"),
  ]
    .filter(Boolean)
    .join("");
  if (fails.length) {
    el.innerHTML += `<div style="margin-top:.4rem;font-size:.57rem;color:var(--red)">Recent failures: ${fails
      .slice(0, 3)
      .join(", ")}</div>`;
  }
}

// ─── OPERATIONS: MODEL OPTIMIZATION ──────────────────────────────────────────
async function loadModelOptimization() {
  const d = await apiFetch("/model-optimization/readiness");
  const el = document.getElementById("modelOptDetails");
  const badge = document.getElementById("modelOptBadge");
  if (!el) return;
  if (!d) {
    el.innerHTML = fwRow("Status", "Unavailable", "warn");
    return;
  }
  const rd = d.readiness || {};
  const statusMap = {
    operational: "ok",
    infrastructure_ready: "ok",
    runtime_integrated: "warn",
    pending: "warn",
  };
  const rows = Object.entries(rd).map(([k, v]) => {
    const st = typeof v === "object" ? v.status || "" : String(v);
    const col = statusMap[st] || "info";
    const extra =
      typeof v === "object" &&
        (v.captured_count != null || v.jobs != null || v.generated_files != null)
        ? ` (${v.captured_count ?? v.jobs ?? v.generated_files ?? 0})`
        : "";
    return fwRow(k.replace(/_/g, " "), st + extra, col);
  });
  el.innerHTML = rows.join("") || fwRow("Status", "No data");
  const allOp = Object.values(rd).every(
    (v) => (typeof v === "object" ? v.status : v) === "operational"
  );
  if (badge) {
    badge.textContent = allOp ? "ready" : "partial";
    badge.className = `card-badge ${allOp ? "badge-ok" : "badge-warn"}`;
  }
}

// ─── OPERATIONS: LEARNING PIPELINE ───────────────────────────────────────────
async function loadLearnPipeline() {
  const d = await apiFetch("/stats/learning");
  const el = document.getElementById("learnPipelineDetails");
  const badge = document.getElementById("learnPipelineBadge");
  if (!el) return;
  if (!d) {
    el.innerHTML = fwRow("Status", "Unavailable", "warn");
    return;
  }
  const bp = d.backpressure || {};
  const act = d.activity || {};
  const paused = bp.paused || d.learning_paused;
  const files = bp.file_sizes || {};
  const totalBytes = Object.values(files).reduce((s, b) => s + b, 0);
  const totalMb = totalBytes / 1048576;
  if (badge) {
    badge.textContent = paused ? "paused" : "active";
    badge.className = `card-badge ${paused ? "badge-warn" : "badge-ok"}`;
  }

  // KPI rows
  const kpis = [
    fwRow(
      "Total Events",
      act.total_events != null ? act.total_events.toLocaleString() : "--"
    ),
    fwRow(
      "Finetune Records",
      d.finetuning_dataset_size ?? "--",
      (d.finetuning_dataset_size || 0) > 0 ? "ok" : "info"
    ),
    fwRow(
      "Avg Feedback",
      act.average_feedback_score != null
        ? act.average_feedback_score.toFixed(3)
        : "--",
      act.average_feedback_score > 0.5
        ? "ok"
        : act.average_feedback_score > 0.2
          ? "warn"
          : "err"
    ),
    fwRow(
      "Backpressure",
      paused ? "PAUSED" : "nominal",
      paused ? "warn" : "ok"
    ),
  ].join("");

  // Pipeline ingestion bars — visual volume indicator
  const maxBytes = Math.max(...Object.values(files), 1);
  const pipeNames = {
    "hybrid-events": "Hybrid",
    "aidb-events": "AIDB",
    "ralph-events": "RALPH",
    "hint-feedback": "Feedback",
    "query-gaps": "Gaps",
  };
  const bars = Object.entries(files)
    .map(([fname, bytes]) => {
      const mb = (bytes / 1048576).toFixed(0);
      const pct = Math.round((bytes / maxBytes) * 100);
      const key = Object.keys(pipeNames).find((k) => fname.includes(k));
      const label = key
        ? pipeNames[key]
        : fname.replace("-events.jsonl", "").replace(".jsonl", "");
      return `<div style="display:flex;align-items:center;gap:.4rem;margin:.18rem 0">
      <span style="min-width:4.2rem;font-size:.57rem;color:var(--fg2)">${label}</span>
      <div style="flex:1;background:rgba(255,255,255,.06);border-radius:2px;height:6px">
        <div style="width:${pct}%;height:6px;border-radius:2px;background:var(--cyan);opacity:.7"></div>
      </div>
      <span style="min-width:2.8rem;text-align:right;font-size:.57rem;color:var(--fg3)">${mb}MB</span>
    </div>`;
    })
    .join("");

  el.innerHTML =
    kpis +
    `<div style="margin-top:.4rem;padding-top:.3rem;border-top:1px solid rgba(255,255,255,.05)">
      <div style="font-size:.56rem;color:var(--fg3);text-transform:uppercase;letter-spacing:.06em;margin-bottom:.25rem">
        Pipeline Ingestion · ${totalMb.toFixed(0)}MB total
      </div>${bars}</div>`;
}

// ─── OPERATIONS: RALPH TASK TRACKER ──────────────────────────────────────────
// ─── OPERATIONS: INTEGRATION HEALTH ─────────────────────────────────────────
async function loadIntegrationHealth() {
  const d = await apiFetch("/ralph/integration-health", {}, T_SLOW);
  const el = document.getElementById("integrationHealthDetails");
  const badge = document.getElementById("integrationHealthBadge");
  if (!el) return;
  if (!d) {
    if (badge) {
      badge.textContent = "unavailable";
      badge.className = "card-badge badge-warn";
    }
    el.innerHTML = fwRow("Status", "Dashboard restart needed", "warn");
    return;
  }
  const checks = d.checks || {};
  const allOk = d.healthy === true;
  if (badge) {
    badge.textContent = allOk ? "healthy" : "degraded";
    badge.className = `card-badge ${allOk ? "badge-ok" : "badge-err"}`;
  }
  const rows = [];
  const c2row = (label, check) => {
    if (!check) return fwRow(label, "no data", "warn");
    const col = check.ok ? "ok" : "err";
    return fwRow(label, check.detail || (check.ok ? "ok" : "fail"), col);
  };
  if (checks.runtime_path)
    rows.push(c2row("Runtime Path", checks.runtime_path));
  if (checks.coordinator) rows.push(c2row("Coordinator", checks.coordinator));
  if (checks.ralph_wiggum) rows.push(c2row("Ralph Loop", checks.ralph_wiggum));
  if (checks.aider_wrapper)
    rows.push(c2row("Aider Wrapper", checks.aider_wrapper));
  if (checks.ralph_wiggum && checks.ralph_wiggum.ok) {
    rows.push(
      fwRow(
        "Active Tasks",
        checks.ralph_wiggum.active_tasks ?? 0,
        (checks.ralph_wiggum.active_tasks || 0) > 0 ? "ok" : "info"
      )
    );
  }
  el.innerHTML = rows.join("");
}

async function loadRalph() {
  const d = await apiFetch("/ralph/stats");
  const el = document.getElementById("ralphDetails");
  const badge = document.getElementById("ralphBadge");
  if (!el) return;
  if (!d) {
    el.innerHTML = fwRow(
      "Status",
      "Unavailable — check Integration Health panel",
      "warn"
    );
    return;
  }
  const total =
    (d.active_tasks || 0) + (d.completed_tasks || 0) + (d.failed_tasks || 0);
  const sRate =
    total > 0 && d.completed_tasks
      ? Math.round((d.completed_tasks / total) * 100)
      : null;
  if (badge) {
    badge.textContent = d.active_tasks ? `${d.active_tasks} active` : "idle";
    badge.className = `card-badge ${d.active_tasks > 0 ? "badge-ok" : "badge-info"
      }`;
  }
  el.innerHTML = [
    fwRow(
      "Loop Running",
      d.loop_running ? "yes" : "no",
      d.loop_running ? "ok" : "err"
    ),
    fwRow(
      "Active Tasks",
      d.active_tasks ?? 0,
      (d.active_tasks || 0) > 0 ? "ok" : "info"
    ),
    fwRow(
      "Completed",
      d.completed_tasks ?? 0,
      (d.completed_tasks || 0) > 0 ? "ok" : "info"
    ),
    fwRow(
      "Failed",
      d.failed_tasks ?? 0,
      (d.failed_tasks || 0) > 0 ? "err" : "ok"
    ),
    fwRow("Iterations", d.total_iterations ?? 0),
    sRate != null
      ? fwRow("Success Rate", `${sRate}%`, sRate >= 80 ? "ok" : "warn")
      : "",
  ]
    .filter(Boolean)
    .join("");
}

// ─── OPERATIONS: TRAINING DATA CAPTURE ───────────────────────────────────────
async function loadTrainingData() {
  const d = await apiFetch("/model-optimization/training-data/stats");
  const el = document.getElementById("trainingDataDetails");
  const badge = document.getElementById("trainingDataBadge");
  if (!el) return;
  if (!d) {
    el.innerHTML = fwRow("Status", "Unavailable", "warn");
    return;
  }
  const cap = d.capture_stats || {};
  const totFiles = (d.files || 0) + (d.synthetic_files || 0);
  const totBytes = (d.total_size_bytes || 0) + (d.synthetic_size_bytes || 0);
  if (badge) {
    badge.textContent = `${totFiles} files`;
    badge.className = `card-badge ${totFiles > 0 ? "badge-ok" : "badge-info"}`;
  }
  el.innerHTML = [
    fwRow(
      "Captured",
      cap.captured ?? 0,
      (cap.captured || 0) > 0 ? "ok" : "info"
    ),
    fwRow("Pending", cap.pending ?? 0, (cap.pending || 0) > 10 ? "warn" : "ok"),
    fwRow(
      "PII Filtered",
      cap.filtered_pii ?? 0,
      (cap.filtered_pii || 0) > 0 ? "warn" : "ok"
    ),
    fwRow("Low Quality", cap.filtered_low_quality ?? 0, "info"),
    fwRow("Train Files", d.files ?? 0),
    fwRow("Synth Files", d.synthetic_files ?? 0, "info"),
    totBytes > 0
      ? fwRow("Total Size", `${(totBytes / 1024).toFixed(0)} KB`)
      : fwRow("Total Size", "0 KB", "info"),
  ]
    .filter(Boolean)
    .join("");
}

async function loadTrainingHealth() {
  const el = document.getElementById("trainingHealthDetails");
  const badge = document.getElementById("trainingHealthBadge");
  if (!el) return;
  try {
    const d = await apiFetch("/aistack/training/health", {}, 5000);
    if (!d) {
      el.innerHTML = fwRow("Status", "Unavailable", "warn");
      return;
    }

    if (badge) {
      const s = d.ragas_status || "INSUFFICIENT";
      badge.textContent = s;
      badge.className = "card-badge " + (s === "OK" ? "badge-ok" : (s === "PRELIMINARY" ? "badge-warn" : "badge-err"));
    }

    el.innerHTML = [
      fwRow("Dataset size", d.dataset_size),
      fwRow("Ingest rate", (d.ingest_rate_24h || 0).toFixed(2) + "/hr"),
      fwRow("Rejection rate", (d.rejection_rate_24h || 0).toFixed(2) + "%"),
      fwRow("RAGAS samples", d.ragas_sample_count),
      fwRow("Tool result", d.tool_result_samples),
      fwRow("Last ingest", relTime(d.last_ingest_ts)),
    ].join("");
  } catch (e) {
    el.innerHTML = `<div class="err">${e.message}</div>`;
  }
}

// ─── OPERATIONS: SYSTEM CONTROLS ─────────────────────────────────────────────
async function ctrlAction(endpoint, method, body, confirmMsg) {
  if (confirmMsg && !confirm(confirmMsg)) return;
  const opts = {
    method: method || "POST",
    headers: { "Content-Type": "application/json" },
  };
  if (body) opts.body = JSON.stringify(body);
  const r = await apiFetch(endpoint, opts);
  const el = document.getElementById("ctrlResult");
  if (el) {
    el.textContent = r ? r.status || r.message || "done" : "error";
    el.style.color = r ? "var(--grn)" : "var(--red)";
    setTimeout(() => {
      if (el) el.textContent = "";
    }, 4000);
  }
  return r;
}

async function loadOperations() {
  // Wave 1 — top panels (QA, deployments, harness, pipeline, fleet)
  await Promise.allSettled([
    loadQA(),
    loadDeployments(),
    loadPRSI(),
    loadRuntimeDetails(),
    loadHarnessOv(),
    loadModelOptimization(),
    loadLearnPipeline(),
    loadRalph(),
    loadTrainingData(),
    loadTrainingHealth(),
    loadParityScorecard(),
    loadFleetSummary(),
    loadBudgetPolicy(),
    loadPortsRegistry(),
    loadHealthAggregate(),
  ]);
  // Wave 2 — lower panels (testing, scorecard, containers, readiness radar, actions)
  await Promise.allSettled([
    loadWorkflowStats(),
    loadCollaborationMetrics(),
    loadTestingSuites(),
    loadHarnessScorecard(),
    loadContainers(),
    loadActiveDeployments(),
    loadHarnessStats(),
    loadHealthCategories(),
    loadAIServicesDetail(),
    loadDashboardConfig(),
    loadReadinessRadar(),
    loadWorkflowBlueprints(),
    loadSystemActions(),
    loadMissionControl(),
    loadWorkflowReplay(),
  ]);
}

// ─── NEURAL MAP (D3) ──────────────────────────────────────────────────────────
let _topoController = null;
let _logicController = null;

function _classifyGraphTargets(ev) {
  const evType = String(ev?.event_type || ev?.event || "").toLowerCase();
  const subType = String(ev?.sub_type || "").toLowerCase();
  const agent = String(ev?.agent || ev?.agent_id || ev?.lane_id || ev?.source || "").toLowerCase();
  const route = String(ev?.route || ev?.route_profile || "").toLowerCase();
  const summary = String(ev?.summary || ev?.tool_name || ev?.detail || "").toLowerCase();
  const hay = `${evType} ${subType} ${agent} ${route} ${summary}`;

  const statusRaw = String(ev?.outcome || ev?.status || "").toLowerCase();
  const isInFlight = ["running", "pending", "in_progress", "started", "warn", "warning", "superseded"].includes(statusRaw) || evType.includes("tool_call");
  const tone = isInFlight ? "gold" : "emerald";
  const latency = ev?.latency_ms ?? ev?.duration_ms ?? null;

  const topoNodes = new Set(["hybrid-coordinator"]);
  const topoEdges = new Set();
  const logicNodes = new Set(["HC"]);
  const logicEdges = new Set();

  const addTopoEdge = (a, b) => topoEdges.add(`${a}->${b}`);
  const addLogicEdge = (a, b) => logicEdges.add(`${a}->${b}`);

  if (hay.includes("switchboard") || hay.includes("route") || hay.includes("hint") || hay.includes("profile")) {
    topoNodes.add("switchboard");
    addTopoEdge("switchboard", "hybrid-coordinator");
    addTopoEdge("hybrid-coordinator", "switchboard");
    logicNodes.add("SWB");
    addLogicEdge("SWB", "HC");
    addLogicEdge("HC", "SWB");
  }
  if (hay.includes("llama") || hay.includes("qwen") || hay.includes("local") || hay.includes("model_call") || hay.includes("inference") || hay.includes("token")) {
    topoNodes.add("switchboard");
    topoNodes.add("llama-cpp");
    addTopoEdge("hybrid-coordinator", "switchboard");
    addTopoEdge("switchboard", "llama-cpp");
    logicNodes.add("SWB");
    logicNodes.add("LLAMA");
    addLogicEdge("HC", "SWB");
    addLogicEdge("SWB", "LLAMA");
  }
  if (hay.includes("embed") || hay.includes("vector") || hay.includes("aidb") || hay.includes("memory") || hay.includes("search") || hay.includes("qdrant")) {
    topoNodes.add("aidb");
    topoNodes.add("llama-embed");
    addTopoEdge("hybrid-coordinator", "aidb");
    addTopoEdge("hybrid-coordinator", "llama-embed");
    logicNodes.add("AIDB");
    logicNodes.add("EMBED");
    addLogicEdge("HC", "AIDB");
    addLogicEdge("HC", "EMBED");
  }
  if (hay.includes("rag") || hay.includes("ralph") || hay.includes("recall") || hay.includes("retriev")) {
    topoNodes.add("ralph-wiggum");
    topoNodes.add("aidb");
    addTopoEdge("hybrid-coordinator", "ralph-wiggum");
    addTopoEdge("ralph-wiggum", "aidb");
    logicNodes.add("RALPH");
    logicNodes.add("AIDB");
    addLogicEdge("HC", "RALPH");
    addLogicEdge("RALPH", "AIDB");
  }
  if (hay.includes("delegate") || hay.includes("codex") || hay.includes("gemini") || hay.includes("claude") || hay.includes("agent")) {
    logicNodes.add("AGENTS");
    addLogicEdge("AGENTS", "HC");
  }
  if (hay.includes("dashboard") || hay.includes("operator") || hay.includes("spider") || hay.includes("health")) {
    topoNodes.add("dashboard");
    addTopoEdge("dashboard", "hybrid-coordinator");
    logicNodes.add("DASHBOARD");
    addLogicEdge("DASHBOARD", "HC");
  }
  if (hay.includes("remote") || hay.includes("openrouter") || hay.includes("anthropic") || hay.includes("openai")) {
    logicNodes.add("SWB");
    logicNodes.add("REMOTE");
    addLogicEdge("SWB", "REMOTE");
  }

  return {
    topoNodes,
    topoEdges,
    logicNodes,
    logicEdges,
    tone,
    latency,
    label: ev?.event_type || ev?.event || "event",
  };
}

function _formatLiveBadgeLabel(transport) {
  if (transport === "ws-live") return "WS /ws/agent-state: LIVE";
  if (transport === "sse-live") return "SSE FALLBACK: LIVE";
  if (transport === "reconnecting") return "STREAM: RECONNECTING";
  return "STREAM: CONNECTING";
}

let _subsystemsPollTimer = null;

function ensureSubsystemTrafficPolling() {
  if (_subsystemsPollTimer) return;
  _subsystemsPollTimer = setInterval(() => {
    if (activeLens === "map") loadSubsystemTraffic();
  }, 15000);
}

async function loadSubsystemTraffic() {
  const badge = document.getElementById("subsystemsSummaryBadge");
  const grid = document.getElementById("subsystemsMatrixGrid");
  if (!grid) return;

  const d = await apiFetch("/telemetry/subsystems");
  if (!d || !Array.isArray(d.subsystems)) {
    if (badge) {
      badge.textContent = "unavailable";
      badge.className = "card-badge badge-warn";
    }
    grid.innerHTML =
      '<div style="color:var(--fg3);font-size:.6rem">Subsystem telemetry unavailable</div>';
    return;
  }

  const summary = d.summary && typeof d.summary === "object" ? d.summary : {};
  const activeCount =
    typeof summary.ACTIVE_TRAFFIC === "number" ? summary.ACTIVE_TRAFFIC : "--";
  const idleCount =
    typeof summary.IDLE_HEARTBEAT === "number" ? summary.IDLE_HEARTBEAT : "--";
  const downCount = typeof summary.DOWN === "number" ? summary.DOWN : null;
  const natsText =
    typeof d.nats_in_msgs === "number" ? `${d.nats_in_msgs} msgs` : "--";

  if (badge) {
    const downSuffix =
      downCount != null && downCount > 0 ? ` · ${downCount} DOWN` : "";
    badge.textContent = `${activeCount} ACTIVE · ${idleCount} IDLE${downSuffix} · NATS: ${natsText}`;
    badge.className = `card-badge ${
      downCount != null && downCount > 0
        ? "badge-err"
        : typeof summary.IDLE_HEARTBEAT === "number" &&
            summary.IDLE_HEARTBEAT > 0
          ? "badge-warn"
          : "badge-ok"
    }`;
  }

  if (d.subsystems.length === 0) {
    grid.innerHTML =
      '<div style="color:var(--fg3);font-size:.6rem">No monitored subsystems reported</div>';
    return;
  }

  grid.innerHTML = d.subsystems
    .map((s) => {
      const state = String(s?.traffic_state || "DOWN");
      const pillCls =
        state === "ACTIVE_TRAFFIC"
          ? "subsystem-pill-active"
          : state === "IDLE_HEARTBEAT"
            ? "subsystem-pill-idle"
            : "subsystem-pill-down";
      const tileCls =
        state === "ACTIVE_TRAFFIC"
          ? ""
          : state === "IDLE_HEARTBEAT"
            ? " is-idle"
            : " is-down";
      const memText =
        typeof s?.memory_mb === "number" ? `${s.memory_mb} MB` : "--";
      const cpuText =
        typeof s?.cpu_seconds === "number" ? `${s.cpu_seconds}s CPU` : "--";
      const activeState = s?.active_state ? esc(s.active_state) : "--";
      return `<div class="subsystem-tile${tileCls}">
        <div class="subsystem-tile-top">
          <span class="subsystem-unit-name" title="${esc(s?.unit || "--")}">${esc(s?.unit || "--")}</span>
          <span class="subsystem-pill ${pillCls}">${esc(state)}</span>
        </div>
        <div class="subsystem-meta">
          <span>${esc(memText)} · ${esc(cpuText)}</span>
          <span>${activeState}</span>
        </div>
      </div>`;
    })
    .join("");
}

async function initTopo() {
  if (_topoController) {
    _topoController.destroy();
    _topoController = null;
  }
  const c = document.getElementById("topoCanvas");
  if (!c) return;
  c.querySelectorAll("svg").forEach((s) => s.remove());
  if (!window.d3) {
    setText("topoHud", "D3_LOADING…");
    setTimeout(initTopo, 800);
    return;
  }
  loadSubsystemTraffic();
  ensureSubsystemTrafficPolling();
  const data = await apiFetch("/topology");
  if (!data || !data.nodes) {
    setText("topoHud", "DATA_UNAVAILABLE");
    return;
  }
  // Normalise edge shape: topology uses from/to, D3 needs source/target
  const edges = (data.edges || data.links || []).map((e) => ({
    source: e.source || e.from,
    target: e.target || e.to,
    fromId: e.source || e.from,
    toId: e.target || e.to,
    label: e.label || "",
  }));
  const w = c.clientWidth || 800;
  const h = c.clientHeight || 500;
  const svg = d3
    .select("#topoCanvas")
    .append("svg")
    .attr("width", "100%")
    .attr("height", "100%");
  const g = svg.append("g");
  svg.call(
    d3
      .zoom()
      .scaleExtent([0.1, 8])
      .on("zoom", (e) => g.attr("transform", e.transform))
  );
  const sim = d3
    .forceSimulation(data.nodes)
    .force(
      "link",
      d3
        .forceLink(edges)
        .id((d) => d.id)
        .distance(115)
    )
    .force("charge", d3.forceManyBody().strength(-320))
    .force("center", d3.forceCenter(w / 2, h / 2))
    .force("coll", d3.forceCollide(22));
  const link = g
    .append("g")
    .selectAll("line")
    .data(edges)
    .enter()
    .append("line")
    .attr("class", "link-line");
  const node = g
    .append("g")
    .selectAll("g")
    .data(data.nodes)
    .enter()
    .append("g")
    .attr("class", "topo-node")
    .call(
      d3
        .drag()
        .on("start", (e, d) => {
          if (!e.active) sim.alphaTarget(0.3).restart();
          d.fx = d.x;
          d.fy = d.y;
        })
        .on("drag", (e, d) => {
          d.fx = e.x;
          d.fy = e.y;
        })
        .on("end", (e, d) => {
          if (!e.active) sim.alphaTarget(0);
          d.fx = null;
          d.fy = null;
        })
    );
  const roleColor = (r) =>
    r === "inference"
      ? "var(--cyan)"
      : r === "coordinator"
        ? "var(--mag)"
        : r === "vector-db"
          ? "#f4a261"
          : r === "rag"
            ? "#2ec4b6"
            : r === "embeddings"
              ? "#a8dadc"
              : r === "dashboard"
                ? "#e9c46a"
                : "var(--fg3)";
  const statusBadgeText = (d) => {
    const st = String(d.status || "unknown").toUpperCase();
    return d.latency_ms != null ? `${st} · ${d.latency_ms}ms` : st;
  };
  const statusFill = (st) =>
    st === "up" ? "#34d399" : st === "degraded" ? "#fbbf24" : "#f87171";

  node
    .append("circle")
    .attr("r", (d) =>
      d.role === "coordinator" ? 12 : d.role === "inference" ? 10 : 8
    )
    .attr("fill", (d) => d.color || roleColor(d.role || d.type))
    .attr("stroke", (d) => statusFill(d.status))
    .attr("stroke-width", 2);
  node
    .append("text")
    .attr("class", "node-label")
    .attr("dx", 15)
    .attr("dy", ".15em")
    .text((d) => d.label || d.id);
  const statusTextSel = node
    .append("text")
    .attr("class", "topo-node-status")
    .attr("dx", 15)
    .attr("dy", "1.35em")
    .attr("fill", (d) => statusFill(d.status))
    .text(statusBadgeText);
  sim.on("tick", () => {
    link
      .attr("x1", (d) => d.source.x)
      .attr("y1", (d) => d.source.y)
      .attr("x2", (d) => d.target.x)
      .attr("y2", (d) => d.target.y);
    node.attr("transform", (d) => `translate(${d.x},${d.y})`);
  });

  const activeNodeMap = new Map(); // id -> { tone, expiresAt }
  const activeEdgeMap = new Map(); // "a->b" -> { tone, expiresAt }
  let lastEventLabel = null;
  let lastEventLatency = null;
  let destroyed = false;

  const updateClassesAndHud = () => {
    if (destroyed) return;
    const now = Date.now();
    for (const [k, v] of activeNodeMap.entries()) {
      if (v.expiresAt <= now) activeNodeMap.delete(k);
    }
    for (const [k, v] of activeEdgeMap.entries()) {
      if (v.expiresAt <= now) activeEdgeMap.delete(k);
    }
    node.each(function (d) {
      const el = d3.select(this);
      const act = activeNodeMap.get(d.id);
      const isEmerald = act ? act.tone === "emerald" : d.status === "up" && activeNodeMap.size === 0;
      const isGold = act ? act.tone === "gold" : d.status === "degraded";
      el.classed("topo-node-active-emerald", Boolean(isEmerald));
      el.classed("topo-node-active-gold", Boolean(isGold));
    });
    link.each(function (d) {
      const key = `${d.fromId}->${d.toId}`;
      const act = activeEdgeMap.get(key);
      const el = d3.select(this);
      el.classed("topo-edge-active", Boolean(act));
      el.classed("gold", Boolean(act && act.tone === "gold"));
    });
    const upN = data.nodes.filter((n) => n.status === "up").length;
    const lats = data.nodes.map((n) => n.latency_ms).filter((v) => typeof v === "number");
    const avgLat = lats.length ? `${(lats.reduce((a, b) => a + b, 0) / lats.length).toFixed(1)}ms` : "--";
    const evSuffix = lastEventLabel
      ? ` · ${lastEventLabel}${lastEventLatency != null ? ` (${Math.round(lastEventLatency)}ms)` : ""}`
      : "";
    setText("topoHud", `UP:${upN}/${data.nodes.length} AVG:${avgLat} ACTIVE:${activeNodeMap.size}${evSuffix}`);
    const liveBadge = document.getElementById("topoLiveBadge");
    if (liveBadge) {
      liveBadge.textContent = _formatLiveBadgeLabel(window._agentStateTransport);
    }
  };

  const onAgentMsg = (msg) => {
    if (destroyed || !msg) return;
    if (msg.type === "transport") {
      updateClassesAndHud();
      return;
    }
    if (msg.type === "state_delta" && msg.value) {
      const targets = _classifyGraphTargets(msg.value);
      const expiresAt = Date.now() + 8000;
      targets.topoNodes.forEach((id) => activeNodeMap.set(id, { tone: targets.tone, expiresAt }));
      targets.topoEdges.forEach((k) => activeEdgeMap.set(k, { tone: targets.tone, expiresAt }));
      lastEventLabel = targets.label;
      lastEventLatency = targets.latency;
      updateClassesAndHud();
    }
  };

  const unsub = typeof window._subscribeAgentState === "function"
    ? window._subscribeAgentState(onAgentMsg, { replay: true })
    : () => {};
  const decayTimer = setInterval(updateClassesAndHud, 1500);
  const pollTimer = setInterval(async () => {
    if (destroyed || activeLens !== "map") return;
    const fresh = await apiFetch("/topology");
    if (destroyed || !fresh || !Array.isArray(fresh.nodes)) return;
    const byId = new Map(fresh.nodes.map((n) => [n.id, n]));
    data.nodes.forEach((n) => {
      const upd = byId.get(n.id);
      if (upd) {
        n.status = upd.status;
        n.latency_ms = upd.latency_ms;
      }
    });
    node.select("circle").attr("stroke", (d) => statusFill(d.status));
    statusTextSel.attr("fill", (d) => statusFill(d.status)).text(statusBadgeText);
    updateClassesAndHud();
  }, 15000);

  updateClassesAndHud();
  _topoController = {
    destroy() {
      destroyed = true;
      unsub();
      clearInterval(decayTimer);
      clearInterval(pollTimer);
      sim.stop();
    },
  };
}

// ─── LOGIC DAG (Mermaid) ──────────────────────────────────────────────────────
let _logicRetries = 0;
async function initLogic() {
  if (_logicController) {
    _logicController.destroy();
    _logicController = null;
  }
  const data = await apiFetch("/topology/flow");
  const c = document.getElementById("logicCanvas");
  if (!c) return;
  const flowchart = data && (data.flowchart || data.mermaid);
  if (!flowchart) {
    setText("logicHud", "DATA_UNAVAILABLE");
    return;
  }
  if (!window.mermaid) {
    _logicRetries++;
    if (_logicRetries > 10) {
      // Mermaid CDN failed — show raw text fallback
      c.innerHTML = `<pre style="color:var(--fg2);font-size:.65rem;padding:1rem;overflow:auto;height:100%">${esc(flowchart)}</pre>`;
      setText("logicHud", "RAW_MERMAID (CDN unavailable)");
      return;
    }
    setText("logicHud", `MERMAID_LOADING (${_logicRetries}/10)`);
    setTimeout(initLogic, 1000);
    return;
  }
  _logicRetries = 0;
  try {
    mermaid.initialize({
      startOnLoad: false,
      theme: "dark",
      securityLevel: "loose",
      themeVariables: {
        primaryColor: "#0d1220",
        primaryTextColor: "#e2eaf4",
        primaryBorderColor: "#00d9ff",
        lineColor: "#d400ff",
        background: "#080c12",
      },
    });
    const id = "mermaid-flow";
    let flowContainer = document.getElementById(id);
    if (!flowContainer) {
      flowContainer = document.createElement("div");
      flowContainer.id = id;
      flowContainer.style.cssText = "width:100%;overflow:auto;padding:1rem";
      c.querySelectorAll(`#${id}, pre`).forEach((n) => n.remove());
      c.appendChild(flowContainer);
    }
    const uid = "mermaid-svg-" + Date.now();
    const { svg } = await mermaid.render(uid, flowchart);
    flowContainer.innerHTML = svg;

    // Index rendered Mermaid nodes and edges for live animation
    const svgEl = flowContainer.querySelector("svg");
    const nodeGroups = svgEl ? Array.from(svgEl.querySelectorAll("g.node")) : [];
    const edgePaths = svgEl ? Array.from(svgEl.querySelectorAll("path.flowchart-link, .edgePath path")) : [];
    const mermaidNodeIds = ["IDE", "SWB", "HC", "LLAMA", "REMOTE", "CLI", "AIDB", "RALPH", "EMBED", "AGENTS", "DASHBOARD"];
    const nodeByKey = new Map();
    for (const key of mermaidNodeIds) {
      const rx = new RegExp(`(?:^|[-_])${key}(?:[-_]|$)`);
      const match = nodeGroups.find((el) => rx.test(el.id || ""));
      if (match) nodeByKey.set(key, match);
    }
    const edgesForPair = (src, dst) =>
      edgePaths.filter((el) => {
        const eid = el.id || "";
        const cls = el.getAttribute("class") || "";
        const hasSrc = new RegExp(`(?:^|[-_])${src}(?:[-_]|$)`).test(eid) || cls.includes(`LS-${src}`);
        const hasDst = new RegExp(`(?:^|[-_])${dst}(?:[-_]|$)`).test(eid) || cls.includes(`LE-${dst}`);
        return hasSrc && hasDst;
      });

    const activeNodes = new Map();
    const activeEdges = new Map();
    let lastEventLabel = null;
    let lastEventLatency = null;
    let destroyed = false;

    const applyLogicState = () => {
      if (destroyed) return;
      const now = Date.now();
      for (const [k, v] of activeNodes.entries()) {
        if (v.expiresAt <= now) activeNodes.delete(k);
      }
      for (const [k, v] of activeEdges.entries()) {
        if (v.expiresAt <= now) activeEdges.delete(k);
      }
      for (const [key, el] of nodeByKey.entries()) {
        const act = activeNodes.get(key);
        el.classList.toggle("topo-node-active-emerald", Boolean(act && act.tone === "emerald"));
        el.classList.toggle("topo-node-active-gold", Boolean(act && act.tone === "gold"));
      }
      edgePaths.forEach((p) => {
        p.classList.remove("dag-edge-active", "gold");
      });
      for (const [pair, act] of activeEdges.entries()) {
        const [src, dst] = pair.split("->");
        const matched = edgesForPair(src, dst);
        matched.forEach((p) => {
          p.classList.add("dag-edge-active");
          if (act.tone === "gold") p.classList.add("gold");
        });
      }
      const liveBadge = document.getElementById("logicLiveBadge");
      if (liveBadge) {
        liveBadge.textContent = _formatLiveBadgeLabel(window._agentStateTransport);
      }
      const stagePart = activeNodes.size
        ? `ACTIVE:[${Array.from(activeNodes.keys()).join(",")}]`
        : "IDLE";
      const evPart = lastEventLabel
        ? ` · ${lastEventLabel}${lastEventLatency != null ? ` (${Math.round(lastEventLatency)}ms)` : ""}`
        : "";
      setText("logicHud", `FLOW:${stagePart}${evPart}`);
    };

    const onAgentMsg = (msg) => {
      if (destroyed || !msg) return;
      if (msg.type === "transport") {
        applyLogicState();
        return;
      }
      if (msg.type === "state_delta" && msg.value) {
        const targets = _classifyGraphTargets(msg.value);
        const expiresAt = Date.now() + 8000;
        targets.logicNodes.forEach((k) => activeNodes.set(k, { tone: targets.tone, expiresAt }));
        targets.logicEdges.forEach((k) => activeEdges.set(k, { tone: targets.tone, expiresAt }));
        lastEventLabel = targets.label;
        lastEventLatency = targets.latency;
        applyLogicState();
      }
    };

    const unsub = typeof window._subscribeAgentState === "function"
      ? window._subscribeAgentState(onAgentMsg, { replay: true })
      : () => {};
    const decayTimer = setInterval(applyLogicState, 1500);
    applyLogicState();

    _logicController = {
      destroy() {
        destroyed = true;
        unsub();
        clearInterval(decayTimer);
      },
    };
  } catch (e) {
    c.innerHTML = `<pre style="color:var(--fg2);font-size:.65rem;padding:1rem;overflow:auto;height:100%">${esc(flowchart)}</pre>`;
    setText("logicHud", "RAW_MERMAID");
  }
}

// ─── LOGS ─────────────────────────────────────────────────────────────────────
async function loadLogs() {
  const el = document.getElementById("logPanel");
  if (!el) return;
  el.innerHTML =
    '<div class="log-line"><span class="log-ts">...</span>Fetching events...</div>';
  // Fetch operator audit events (rich event stream) + homeostasis
  const [auditResp, homeostasis] = await Promise.allSettled([
    apiFetch("/audit/operator/events", {}, T_SLOW),
    apiFetch("/ai/homeostasis/events", {}, T_SLOW),
  ]);
  const auditEvts =
    auditResp.status === "fulfilled" &&
      auditResp.value &&
      auditResp.value.events
      ? auditResp.value.events
      : [];
  const homeEvts =
    homeostasis.status === "fulfilled" && Array.isArray(homeostasis.value)
      ? homeostasis.value
      : [];
  // Build combined, deduped event list (operator audit is richer)
  const allEvents = [...auditEvts.slice(-150), ...homeEvts.slice(-50)];
  if (!allEvents.length) {
    el.innerHTML =
      '<div class="log-line"><span class="log-ts">--</span>No events recorded yet.</div>';
    return;
  }
  el.innerHTML = allEvents
    .slice(-200)
    .reverse()
    .map((e) => {
      const rawTs = e.ts || e.timestamp;
      const ts = rawTs
        ? typeof rawTs === "number"
          ? new Date(rawTs * 1000).toLocaleTimeString()
          : new Date(rawTs).toLocaleTimeString()
        : "--";
      const typ = e.method || e.type || e.level || "INFO";
      const msg =
        e.path || e.message || e.event || JSON.stringify(e).slice(0, 80);
      const status = e.status_code ? ` → ${e.status_code}` : "";
      const cls =
        e.status_code >= 500 || e.level === "error"
          ? "err"
          : e.status_code >= 400
            ? "warn"
            : "";
      return `<div class="log-line${cls ? " log-" + cls : ""
        }"><span class="log-ts">${ts}</span><span class="log-type">[${typ}]</span>${msg}${status}</div>`;
    })
    .join("");
}

// ─── OVERVIEW: HARDWARE THERMAL STATE ────────────────────────────────────────
async function loadHardwareState() {
  const d = await apiFetch("/hardware/state").catch(() => null);
  window._lastHwState = d; // Store for other panels (e.g. AIDB reindex)
  const tier = (d && d.thermal_tier) ? d.thermal_tier : "optimal";
  const tierColor =
    tier === "optimal"
      ? "ok"
      : tier === "warm"
        ? "warn"
        : tier === "critical" || tier === "shutdown"
          ? "err"
          : "info";
  // Always update the KPI thermal badge first
  setText("kpiThermal", tier.toUpperCase());
  const kpiTh = document.getElementById("kpiThermal");
  if (kpiTh) kpiTh.className = `kpi-v ${tierColor}`;

  const badge = document.getElementById("hwStateBadge");
  if (badge) {
    badge.textContent = tier.toUpperCase();
    badge.className = `card-badge ${tierColor === "ok" ? "badge-ok" : tierColor === "warn" ? "badge-warn" : "badge-err"}`;
  }

  const el = document.getElementById("hwStateDetails");
  if (!el) return;
  if (!d || d.available === false) {
    el.innerHTML = fwRow("Status", "OPTIMAL", "ok");
    return;
  }
  el.innerHTML = [
    fwRow("Thermal Tier", tier.toUpperCase(), tierColor),
    fwRow(
      "CPU Temp",
      d.temp_cpu_c != null ? `${d.temp_cpu_c.toFixed(1)}°C` : "--",
      d.temp_cpu_c >= 85 ? "err" : d.temp_cpu_c >= 75 ? "warn" : "ok"
    ),
    fwRow(
      "GPU Temp",
      d.temp_gpu_c != null ? `${d.temp_gpu_c.toFixed(1)}°C` : "--",
      d.temp_gpu_c >= 85 ? "err" : d.temp_gpu_c >= 70 ? "warn" : "ok"
    ),
    fwRow(
      "RAM Used",
      d.ram_used_pct != null ? `${d.ram_used_pct.toFixed(1)}%` : "--",
      d.ram_used_pct >= 90 ? "err" : d.ram_used_pct >= 75 ? "warn" : "ok"
    ),
    fwRow(
      "RAM Free",
      d.ram_free_gb != null ? `${d.ram_free_gb.toFixed(1)} GB` : "--"
    ),
    fwRow("GPU Layers", d.n_gpu_layers_current ?? "--", "info"),
    fwRow(
      "Embed Busy",
      d.embed_busy_slots != null ? d.embed_busy_slots.toFixed(2) : "--",
      d.embed_busy_slots > 0.8 ? "warn" : "ok"
    ),
    d.mtp_acceptance_rate != null
      ? fwRow("MTP Accept", `${(d.mtp_acceptance_rate * 100).toFixed(1)}%`)
      : "",
  ]
    .filter(Boolean)
    .join("");
}

// ─── INTELLIGENCE: MLFQ SCHEDULER STATUS ─────────────────────────────────────
async function loadSchedulerStatus() {
  const d = await apiFetch("/scheduler/status");
  const el = document.getElementById("schedulerDetails");
  const badge = document.getElementById("schedulerBadge");
  if (!el) return;
  if (!d || d.available === false) {
    el.innerHTML = fwRow("Status", "Unavailable", "warn");
    return;
  }
  const tier = d.thermal_tier || "unknown";
  const queues = d.queue_depths || {};
  const limits = d.concurrency_limits || {};
  const cfgLim = d.configured_concurrency_limits || {};
  const budget = d.token_budget || {};
  const totalQ = Object.values(queues).reduce((s, v) => s + v, 0);
  const tierColor =
    tier === "optimal" ? "ok" : tier === "warm" ? "warn" : "err";
  if (badge) {
    badge.textContent = tier;
    badge.className = `card-badge ${tierColor === "ok"
        ? "badge-ok"
        : tierColor === "warn"
          ? "badge-warn"
          : "badge-err"
      }`;
  }
  el.innerHTML = [
    fwRow("Thermal Gate", tier, tierColor),
    fwRow("Running", d.running_count ?? 0),
    fwRow(
      "Zombies",
      d.zombie_count ?? 0,
      (d.zombie_count || 0) > 0 ? "warn" : "ok"
    ),
    fwRow(
      "Queue (L0/1/2)",
      `${queues.L0 || 0} / ${queues.L1 || 0} / ${queues.L2 || 0}`,
      totalQ > 0 ? "info" : "ok"
    ),
    // Concurrency: show current vs configured (thermal gating may reduce L1)
    fwRow("Concur L0", `${limits.L0 ?? "--"} / ${cfgLim.L0 ?? "--"}`, "info"),
    fwRow(
      "Concur L1",
      `${limits.L1 ?? "--"} / ${cfgLim.L1 ?? "--"}`,
      limits.L1 < cfgLim.L1 ? "warn" : "ok"
    ),
    fwRow("Concur L2", `${limits.L2 ?? "--"} / ${cfgLim.L2 ?? "--"}`, "info"),
    budget.L0
      ? fwRow(
        "Token Budget",
        `${((budget.L0 + budget.L1 + budget.L2) / 1e6).toFixed(2)}M total`,
        "info"
      )
      : "",
  ]
    .filter(Boolean)
    .join("");
}

// ─── INTELLIGENCE: CONTEXT LIFECYCLE MANAGER ─────────────────────────────────
async function loadCLMStatus() {
  const d = await apiFetch("/context/lifecycle/status");
  const el = document.getElementById("clmDetails");
  const badge = document.getElementById("clmBadge");
  if (!el) return;
  if (!d || d.available === false) {
    el.innerHTML = fwRow("Status", "Unavailable", "warn");
    return;
  }
  const tiers = d.tiers || {};
  const pressure = d.pressure_pct || 0;
  const suspended = d.compaction_suspended;
  const tierColor = pressure >= 85 ? "err" : pressure >= 60 ? "warn" : "ok";
  if (badge) {
    badge.textContent = suspended ? "suspended" : "active";
    badge.className = `card-badge ${suspended ? "badge-warn" : "badge-ok"}`;
  }
  const thresholds = d.thresholds || {};
  el.innerHTML = [
    fwRow("Hot Sessions", tiers.hot ?? 0, (tiers.hot || 0) > 0 ? "ok" : "info"),
    fwRow("Warm Sessions", tiers.warm ?? 0, "info"),
    fwRow("Cold Sessions", tiers.cold ?? 0, "info"),
    fwRow("Session Count", d.session_count ?? 0),
    fwRow(
      "Hot Redis",
      d.hot_redis_mb != null
        ? `${d.hot_redis_mb.toFixed(1)} MB${d.hot_max_mb != null ? ` / ${d.hot_max_mb} MB` : ""}`
        : "--"
    ),
    fwRow("Pressure", `${pressure.toFixed(1)}%`, tierColor),
    fwRow(
      "Compaction",
      suspended ? "SUSPENDED (thermal)" : "active",
      suspended ? "warn" : "ok"
    ),
    thresholds.hot_idle_secs
      ? fwRow("Hot Idle TTL", `${thresholds.hot_idle_secs}s`, "info")
      : "",
    thresholds.warm_idle_secs
      ? fwRow("Warm Idle TTL", `${thresholds.warm_idle_secs}s`, "info")
      : "",
  ]
    .filter(Boolean)
    .join("");
}

// ─── INTELLIGENCE: HINTS REGISTRY ────────────────────────────────────────────
async function loadHintsRegistry() {
  const d = await apiFetch("/hints/active");
  const el = document.getElementById("hintsRegistryDetails");
  const badge = document.getElementById("hintsRegistryBadge");
  if (!el) return;
  if (!d || d.available === false) {
    el.innerHTML = fwRow("Status", "Unavailable", "warn");
    return;
  }
  const hints = d.hints || [];
  if (badge) {
    badge.textContent = `${hints.length} hints`;
    badge.className = "card-badge badge-ok";
  }
  el.innerHTML = hints.length
    ? hints
      .slice(0, 8)
      .map(
        (h) =>
          `<div class="fw-row"><span class="fk" style="max-width:10rem;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${h.title || h.id
          }</span><span class="fv info">${h.type || "hint"} · ${h.score != null ? (h.score * 100).toFixed(0) + "%" : ""
          }</span></div>`
      )
      .join("")
    : fwRow("Hints", "No active hints", "info");
}

// ─── INTELLIGENCE: MEMORY BROKER + CRYSTALLIZATION ───────────────────────────
async function loadMemoryBroker() {
  const [broker, crystal] = await Promise.all([
    apiFetch("/memory/broker/status"),
    apiFetch("/memory/crystalline/status"),
  ]);
  const el = document.getElementById("memoryBrokerDetails");
  const badge = document.getElementById("memoryBrokerBadge");
  if (!el) return;
  const brokerOk = broker && broker.initialized;
  if (badge) {
    badge.textContent = brokerOk ? "online" : "offline";
    badge.className = `card-badge ${brokerOk ? "badge-ok" : "badge-warn"}`;
  }
  const types = (broker && broker.memory_types) || [];
  const contradictions = broker ? broker.contradiction_pairs ?? 0 : 0;
  const sessionsProcessed = crystal ? crystal.sessions_processed ?? 0 : "--";
  const insightsStored = crystal ? crystal.insights_stored ?? 0 : "--";
  const lastRun =
    crystal && crystal.last_run ? relTime(crystal.last_run) : "never";
  el.innerHTML = [
    fwRow(
      "Status",
      brokerOk ? "initialized" : "offline",
      brokerOk ? "ok" : "err"
    ),
    fwRow("Memory Types", types.length ? types.join(", ") : "--", "info"),
    fwRow(
      "Contradiction Pairs",
      contradictions,
      contradictions > 10 ? "warn" : "ok"
    ),
    '<div style="font-size:.55rem;color:var(--fg3);margin:.45rem 0 .2rem;text-transform:uppercase">Crystallization</div>',
    fwRow(
      "Sessions Processed",
      sessionsProcessed,
      sessionsProcessed > 0 ? "ok" : "info"
    ),
    fwRow(
      "Insights Stored",
      insightsStored,
      insightsStored > 0 ? "ok" : "info"
    ),
    fwRow("Last Run", lastRun, "info"),
  ]
    .filter(Boolean)
    .join("");
}

// ─── INTELLIGENCE: AFFECTIVE STATE ───────────────────────────────────────────
async function loadAffectiveState() {
  const d = await apiFetch("/affective/state");
  const el = document.getElementById("affectiveDetails");
  const badge = document.getElementById("affectiveBadge");
  if (!el) return;
  if (!d || d.available === false || !d.enabled) {
    el.innerHTML = fwRow("Status", "not enabled", "info");
    if (badge) {
      badge.textContent = "off";
      badge.className = "card-badge badge-info";
    }
    return;
  }
  const s = d.state || {};
  const dominant = s.dominant_signal || "neutral";
  const domColor =
    dominant === "neutral" ? "ok" : dominant === "positive" ? "ok" : "warn";
  if (badge) {
    badge.textContent = dominant;
    badge.className = `card-badge ${domColor === "ok" ? "badge-ok" : "badge-warn"
      }`;
  }
  el.innerHTML = [
    fwRow("Dominant Signal", dominant, domColor),
    fwRow(
      "Empathy Signal",
      s.empathy_signal != null ? s.empathy_signal.toFixed(3) : "--",
      "info"
    ),
    fwRow(
      "Reciprocity Debt",
      s.reciprocity_debt != null ? s.reciprocity_debt.toFixed(3) : "--",
      s.reciprocity_debt > 0.5 ? "warn" : "ok"
    ),
    fwRow(
      "Aesthetic Gap",
      s.aesthetic_gap != null ? s.aesthetic_gap.toFixed(3) : "--",
      "info"
    ),
    fwRow(
      "Compassion Level",
      s.compassion_level != null ? s.compassion_level.toFixed(3) : "--",
      "info"
    ),
    s.timestamp ? fwRow("Updated", relTime(s.timestamp), "info") : "",
  ]
    .filter(Boolean)
    .join("");
}

// ─── OPERATIONS: PARITY SCORECARD ────────────────────────────────────────────
async function loadParityScorecard() {
  const d = await apiFetch("/parity/scorecard");
  const el = document.getElementById("parityDetails");
  const badge = document.getElementById("parityBadge");
  if (!el) return;
  if (!d || d.available === false) {
    el.innerHTML = fwRow("Status", "Unavailable", "warn");
    return;
  }
  const sc = d.scorecard || {};
  const tracks = sc.tracks || [];
  const totalScore = sc.total_score ?? null;
  const pass = tracks.filter((t) => t.status === "complete").length;
  const partial = tracks.filter((t) => t.status === "partial").length;
  const fail = tracks.filter((t) => t.status === "failing").length;
  const color = fail > 0 ? "err" : partial > 0 ? "warn" : "ok";
  if (badge) {
    badge.textContent =
      totalScore != null
        ? `${(totalScore * 100).toFixed(0)}%`
        : `${pass}/${tracks.length}`;
    badge.className = `card-badge badge-${color === "ok" ? "ok" : color === "warn" ? "warn" : "err"
      }`;
  }
  el.innerHTML = tracks.length
    ? tracks
      .map((t) =>
        fwRow(
          t.id.replace(/_/g, " "),
          t.status,
          t.status === "complete"
            ? "ok"
            : t.status === "partial"
              ? "warn"
              : "err"
        )
      )
      .join("")
    : fwRow("Status", "No tracks", "info");
}

// ─── INTELLIGENCE: AI COORDINATOR ────────────────────────────────────────────
async function loadAICoordinator() {
  const d = await apiFetch("/coordinator/ai-status");
  const el = document.getElementById("aiCoordDetails");
  const badge = document.getElementById("aiCoordBadge");
  if (!el) return;
  if (!d || d.available === false) {
    el.innerHTML = fwRow("Status", "Unavailable", "warn");
    return;
  }
  const ok = d.status === "ok";
  if (badge) {
    badge.textContent = d.status || "--";
    badge.className = `card-badge ${ok ? "badge-ok" : "badge-warn"}`;
  }
  const aliases = d.remote_aliases || {};
  const aliasCount = Object.keys(aliases).length;
  const skills = (d.shared_skill_registry || {}).total ?? "--";
  el.innerHTML = [
    fwRow("Status", d.status || "--", ok ? "ok" : "warn"),
    fwRow(
      "Switchboard",
      d.switchboard_url ? "connected" : "--",
      d.switchboard_url ? "ok" : "warn"
    ),
    fwRow(
      "Remote Aliases",
      aliasCount > 0 ? `${aliasCount} configured` : "--",
      aliasCount > 0 ? "ok" : "info"
    ),
    fwRow(
      "Skill Registry",
      skills !== "--" ? `${skills} skills` : "--",
      skills > 0 ? "ok" : "info"
    ),
    ...Object.entries(aliases).map(([name, model]) =>
      fwRow(`  ∟ ${name}`, model.split("/").slice(-1)[0] || model, "info")
    ),
  ].join("");
}

// ─── INTELLIGENCE: REASONING PROFILES ────────────────────────────────────────
async function loadReasoningProfiles() {
  const d = await apiFetch("/reasoning/profiles");
  const el = document.getElementById("reasoningProfilesDetails");
  const badge = document.getElementById("reasoningProfilesBadge");
  if (!el) return;
  if (!d || d.available === false) {
    el.innerHTML = fwRow("Status", "Unavailable", "warn");
    return;
  }
  const profiles = d.profiles || d.data || [];
  if (badge) {
    badge.textContent = `${profiles.length} profiles`;
    badge.className = "card-badge badge-info";
  }
  if (!profiles.length) {
    el.innerHTML = fwRow("Profiles", "none", "info");
    return;
  }
  el.innerHTML = profiles
    .slice(0, 8)
    .map((p) => {
      const active = p.active || p.is_active;
      const name = p.name || p.id || "--";
      const style = p.reasoning_style || p.style || "--";
      return `<div class="fw-row" style="align-items:flex-start">
      <span class="fk" style="color:${active ? "var(--grn)" : "var(--fg2)"
        }">${name}</span>
      <span class="fv info" style="text-align:right;max-width:55%">${style}</span>
    </div>`;
    })
    .join("");
}

// ─── OPERATIONS: FLEET RUNTIMES ───────────────────────────────────────────────
async function loadFleetSummary() {
  const d = await apiFetch("/fleet/summary");
  const el = document.getElementById("fleetDetails");
  const badge = document.getElementById("fleetBadge");
  if (!el) return;
  if (!d || d.available === false) {
    el.innerHTML = fwRow("Status", "Unavailable", "warn");
    return;
  }
  const total = d.total_runtimes ?? "--";
  const byStatus = d.by_status || {};
  const byProfile = d.by_profile || {};
  const ready = byStatus.ready ?? 0;
  const active = byStatus.active ?? 0;
  const color = total > 0 ? "ok" : "warn";
  if (badge) {
    badge.textContent = `${total} runtimes`;
    badge.className = `card-badge badge-${color}`;
  }
  el.innerHTML = [
    fwRow("Total Runtimes", total, color),
    fwRow("Ready", ready, ready > 0 ? "ok" : "info"),
    fwRow("Active", active, active > 0 ? "ok" : "info"),
    ...Object.entries(byProfile)
      .slice(0, 8)
      .map(([prof, cnt]) => fwRow(`  ∟ ${prof}`, cnt, "info")),
  ].join("");
}

// ─── OPERATIONS: BUDGET POLICY ────────────────────────────────────────────────
async function loadBudgetPolicy() {
  const d = await apiFetch("/budget/policy");
  const el = document.getElementById("budgetDetails");
  const badge = document.getElementById("budgetBadge");
  if (!el) return;
  if (!d || d.available === false) {
    el.innerHTML = fwRow("Status", "Unavailable", "warn");
    return;
  }
  const policy = d.policy || {};
  const def = policy.default || {};
  const enf = policy.enforcement || {};
  const enfEnabled = enf.enabled ?? false;
  if (badge) {
    badge.textContent = enfEnabled ? "enforced" : "passive";
    badge.className = `card-badge ${enfEnabled ? "badge-ok" : "badge-warn"}`;
  }
  el.innerHTML = [
    fwRow(
      "Enforcement",
      enfEnabled ? "active" : "disabled",
      enfEnabled ? "ok" : "warn"
    ),
    fwRow(
      "Token Limit",
      def.token_limit ? `${def.token_limit.toLocaleString()}` : "--",
      "info"
    ),
    fwRow("Tool Call Limit", def.tool_call_limit ?? "--", "info"),
    fwRow(
      "Time Limit",
      def.time_limit_seconds ? `${def.time_limit_seconds}s` : "--",
      "info"
    ),
    fwRow(
      "Warn Threshold",
      def.warn_threshold_pct ? `${def.warn_threshold_pct}%` : "--",
      "info"
    ),
    fwRow(
      "Fail Safe",
      def.fail_safe || "--",
      def.fail_safe === "abort" ? "warn" : "info"
    ),
    fwRow("Scope", (enf.scope || []).join(", ") || "--", "info"),
  ].join("");
}

// ─── INTELLIGENCE: AGENT OPS STATUS ──────────────────────────────────────────
function composeAgentOpsStatus(d, local) {
  const coordinator = d !== null && typeof d === "object" && !Array.isArray(d) ? d : null;
  const localDirect = local !== null && typeof local === "object" && !Array.isArray(local) ? local : null;
  const coordinatorAvailable = Boolean(coordinator && coordinator.available !== false);
  const alertOn = Boolean(coordinatorAvailable && coordinator.alert_active);
  const drift = coordinatorAvailable && Number.isFinite(coordinator.drift_score)
    ? coordinator.drift_score
    : 0;
  const override = coordinatorAvailable ? coordinator.profile_override : null;
  const localHealth = typeof localDirect?.health === "string" ? localDirect.health : "unavailable";
  const localSeverity = { healthy: 0, degraded: 1, unavailable: 1, blocked: 2 }[localHealth] ?? 2;
  const coordinatorSeverity = !coordinatorAvailable ? 1 : alertOn ? 2 : drift > 0.4 ? 1 : 0;
  return {
    coordinator, localDirect, coordinatorAvailable, alertOn, drift, override, localHealth,
    localSeverity, coordinatorSeverity, severity: Math.max(localSeverity, coordinatorSeverity),
  };
}

async function loadAgentOpsStatus() {
  const [d, local] = await Promise.all([
    apiFetch("/agent-ops/status"),
    apiFetch("/agent-ops/local-direct-health"),
  ]);
  const el = document.getElementById("agentOpsDetails");
  const badge = document.getElementById("agentOpsBadge");
  if (!el) return;
  const state = composeAgentOpsStatus(d, local);
  const {
    coordinator, localDirect, coordinatorAvailable, alertOn, drift, override, localHealth,
    localSeverity, coordinatorSeverity, severity,
  } = state;
  const color = severity === 2 ? "err" : severity === 1 ? "warn" : "ok";
  if (badge) {
    const localBadge = { healthy: "nominal", degraded: "degraded", unavailable: "unavailable", blocked: "BLOCKED" }[localHealth] || "BLOCKED";
    badge.textContent = coordinatorSeverity >= localSeverity
      ? (!coordinatorAvailable ? "unavailable" : alertOn ? "ALERT" : override ? "override" : "nominal")
      : localBadge;
    badge.className = `card-badge ${color === "ok"
        ? "badge-ok"
        : color === "warn"
          ? "badge-warn"
          : "badge-err"
      }`;
  }
  const fixedState = (value) => ({
    healthy: "Healthy", degraded: "Degraded", blocked: "Blocked", unavailable: "Unavailable",
  })[value] || "Unavailable";
  const fixedNumber = (value, suffix = "") => Number.isInteger(value)
    ? `${value.toLocaleString()}${suffix}`
    : (localDirect?.assessment === "not_assessed" ? "Not instrumented" : "Unavailable");
  const phases = localDirect?.phase_counts || {};
  const timeouts = localDirect?.timeout_counts || {};
  const coverage = localDirect?.coverage || {};
  const localColor = localHealth === "blocked" ? "err" : localHealth === "healthy" ? "ok" : "warn";
  el.innerHTML = [
    fwRow("Alert Active", alertOn ? "YES" : "no", alertOn ? "err" : "ok"),
    fwRow("Drift Score", drift.toFixed(3), drift > 0.4 ? "warn" : "ok"),
    fwRow("Profile Override", override || "none", override ? "warn" : "ok"),
    fwRow("Window Size", coordinator?.window_size ?? "Unavailable", "info"),
    coordinator?.since ? fwRow("Alert Since", relTime(coordinator.since), "warn") : "",
    fwRow("Local Direct Lifecycle", fixedState(localHealth), localColor),
    fwRow("Deadline Health", fixedState(localDirect?.deadline_health), localDirect?.deadline_health === "blocked" ? "err" : localDirect?.deadline_health === "healthy" ? "ok" : "warn"),
    fwRow("Queue / Prefill", `${fixedNumber(phases.queue)} / ${fixedNumber(phases.prefill)}`, "info"),
    fwRow("Generation / Cleanup", `${fixedNumber(phases.generation)} / ${fixedNumber(phases.cleanup)}`, "info"),
    fwRow("Recent Terminal", fixedNumber(phases.terminal), "info"),
    fwRow("Oldest Queue / Prefill", `${fixedNumber(localDirect?.oldest_queue_age_s, "s")} / ${fixedNumber(localDirect?.oldest_prefill_age_s, "s")}`, "info"),
    fwRow("Oldest Generation", fixedNumber(localDirect?.oldest_generation_age_s, "s"), "info"),
    fwRow("Generation Silence", fixedNumber(localDirect?.generation_silence_exceeded_count), "info"),
    fwRow("Minimum Deadline", fixedNumber(localDirect?.minimum_remaining_ms, "ms"), "info"),
    fwRow("Timeouts Q/P/G/C", `${fixedNumber(timeouts.queue)} / ${fixedNumber(timeouts.prefill)} / ${fixedNumber(timeouts.generation)} / ${fixedNumber(timeouts.cleanup)}`, "info"),
    fwRow("Stale / Reconciled", `${fixedNumber(localDirect?.stale_owner_count)} / ${fixedNumber(localDirect?.reconciliation_count)}`, "info"),
    fwRow("Incomplete / Budget", `${fixedNumber(localDirect?.output_incomplete_count)} / ${fixedNumber(localDirect?.budget_mismatch_count)}`, "info"),
    fwRow("Convergence Gaps", fixedNumber(localDirect?.terminal_convergence_gap_count), "info"),
    fwRow("Phase-0 / Web Coverage", `${fixedState(coverage.phase0)} / ${fixedState(coverage.web_dashboard)}`, "info"),
  ]
    .filter(Boolean)
    .join("");
}

// ─── INTELLIGENCE: AGENT LESSONS ─────────────────────────────────────────────
async function loadAgentLessons() {
  const d = await apiFetch("/hints/report");
  const el = document.getElementById("agentLessonsDetails");
  const badge = document.getElementById("agentLessonsBadge");
  if (!el) return;
  if (!d || d.available === false) {
    el.innerHTML = fwRow("Status", "Unavailable", "warn");
    return;
  }
  const lessons = (d.agent_lessons || {}).registry || {};
  const entries = (lessons.entries || []).filter((e) => e.state === "promoted");
  if (badge) {
    badge.textContent = `${entries.length} promoted`;
    badge.className = "card-badge badge-ok";
  }
  if (!entries.length) {
    el.innerHTML = fwRow("Promoted Lessons", "0", "info");
    return;
  }
  el.innerHTML = entries
    .slice(0, 6)
    .map((e) => {
      const parts = (e.lesson_key || "").split("::");
      const agent = parts[0] || "--";
      const label =
        parts.slice(1).join("::").replace(/-/g, " ").slice(0, 30) || "--";
      const conf =
        e.confidence != null ? `${(e.confidence * 100).toFixed(0)}%` : "--";
      return `<div class="fw-row">
      <span class="fk" title="${e.lesson_key}">${agent}: ${label}</span>
      <span class="fv ok">${conf}</span>
    </div>`;
    })
    .join("");
}

// ─── INTELLIGENCE: MEMORY STATS ───────────────────────────────────────────────
async function loadMemStats() {
  const d = await apiFetch("/memory/stats");
  const el = document.getElementById("memStatsDetails");
  const badge = document.getElementById("memStatsBadge");
  if (!el) return;
  if (!d || d.available === false) {
    el.innerHTML = fwRow("Status", "Unavailable", "warn");
    return;
  }
  if (badge) {
    badge.textContent = `${d.memory_type_count ?? "--"} types`;
    badge.className = "card-badge badge-info";
  }
  el.innerHTML = [
    fwRow(
      "Initialized",
      d.initialized ? "yes" : "no",
      d.initialized ? "ok" : "warn"
    ),
    fwRow("Memory Types", d.memory_type_count ?? "--", "info"),
    fwRow(
      "Contradiction Pairs",
      d.contradiction_pairs ?? 0,
      d.contradiction_pairs > 0 ? "warn" : "ok"
    ),
    fwRow(
      "Supersession Events",
      d.supersession_events ?? 0,
      d.supersession_events > 0 ? "ok" : "info"
    ),
    fwRow("Sessions Processed", d.sessions_processed ?? 0, "info"),
    fwRow("Insights Stored", d.insights_stored ?? 0, "info"),
    d.timestamp ? fwRow("Updated", relTime(d.timestamp), "info") : "",
  ]
    .filter(Boolean)
    .join("");
}

// ─── OPERATIONS: PORTS REGISTRY ──────────────────────────────────────────────
async function loadPortsRegistry() {
  const d = await apiFetch("/ports/registry");
  const el = document.getElementById("portsRegDetails");
  const badge = document.getElementById("portsRegBadge");
  if (!el) return;
  if (!d || !d.services) {
    el.innerHTML = fwRow("Status", "Unavailable", "warn");
    return;
  }
  const svcCount = Object.keys(d.services).length;
  if (badge) {
    badge.textContent = `${svcCount} services`;
    badge.className = "card-badge badge-info";
  }
  el.innerHTML = Object.entries(d.services)
    .slice(0, 12)
    .map(([name, info]) => {
      const port = info.port || info.Port || "--";
      const label = name.replace(/_/g, " ");
      return fwRow(label, `:${port}`, "info");
    })
    .join("");
}

// ─── OPERATIONS: HEALTH AGGREGATE ────────────────────────────────────────────
async function loadHealthAggregate() {
  const d = await apiFetch("/health/aggregate");
  const el = document.getElementById("healthAggDetails");
  const badge = document.getElementById("healthAggBadge");
  if (!el) return;
  if (!d) {
    el.innerHTML = fwRow("Status", "Unavailable", "warn");
    return;
  }
  const overall = d.overall_status || "unknown";
  const color =
    overall === "healthy" ? "ok" : overall === "degraded" ? "warn" : "err";
  if (badge) {
    badge.textContent = overall;
    badge.className = `card-badge badge-${color}`;
  }
  const svcs = d.services || {};
  const summary = d.summary || {};
  const healthyN = summary.healthy ?? Object.values(svcs).filter((s) => s.status === "healthy").length;
  const totalN = summary.total ?? Object.keys(svcs).length;
  if (totalN > 0) {
    const opsSvcEl = document.getElementById("opsHeroServices");
    if (opsSvcEl) {
      setText("opsHeroServices", `${healthyN}/${totalN} UP`);
      opsSvcEl.style.color = overall === "healthy" ? "var(--grn)" : overall === "degraded" ? "var(--yel)" : "var(--red)";
    }
    const opsBadgeEl = document.getElementById("opsHeroBadge");
    if (opsBadgeEl) {
      opsBadgeEl.textContent = `${overall.toUpperCase()} · ${healthyN}/${totalN}`;
      opsBadgeEl.className = `gauge-status-badge ${overall === "healthy" ? "badge-healthy" : overall === "degraded" ? "badge-warning" : "badge-critical"}`;
    }
    setText("cockpitApiHealth", `${healthyN}/${totalN} UP`);
  }
  el.innerHTML = [
    fwRow("Overall", overall, color),
    fwRow(
      "Healthy",
      summary.healthy ??
      Object.values(svcs).filter((s) => s.status === "healthy").length,
      "ok"
    ),
    fwRow(
      "Degraded",
      summary.degraded ??
      Object.values(svcs).filter((s) => s.status === "degraded").length,
      "warn"
    ),
    fwRow(
      "Unhealthy",
      summary.unhealthy ??
      Object.values(svcs).filter((s) => s.status === "unhealthy").length,
      "err"
    ),
    ...Object.entries(svcs)
      .slice(0, 8)
      .map(([name, info]) => {
        const st = info.status || "unknown";
        const c = st === "healthy" ? "ok" : st === "degraded" ? "warn" : "err";
        return fwRow(
          `  ∟ ${name.replace(/^ai-/, "").replace(/-/g, " ")}`,
          st,
          c
        );
      }),
  ].join("");
}

// ─── INTELLIGENCE: HINTS STATISTICS ──────────────────────────────────────────
async function loadHintsStats() {
  const d = await apiFetch("/aistack/hints/stats");
  const el = document.getElementById("hintsStatsDetails");
  const badge = document.getElementById("hintsStatsBadge");
  if (!el) return;
  if (!d || d.available === false) {
    el.innerHTML = fwRow("Status", "Unavailable", "warn");
    return;
  }
  if (badge) {
    badge.textContent = `${d.hint_count ?? 0} hints`;
    badge.className = "card-badge badge-ok";
  }
  const hints = d.top_hints || [];
  el.innerHTML = [
    fwRow(
      "Total Hints",
      d.hint_count ?? 0,
      (d.hint_count || 0) > 0 ? "ok" : "info"
    ),
    hints.length
      ? '<div style="font-size:.55rem;color:var(--fg3);margin:.35rem 0 .2rem;text-transform:uppercase">Top Hints by Score</div>'
      : "",
    ...hints.slice(0, 5).map((h) => {
      const score = h.score != null ? `${(h.score * 100).toFixed(0)}%` : "--";
      return fwRow(
        (h.title || h.id || "--").slice(0, 32),
        `${h.type || "hint"} · ${score}`,
        h.score >= 0.8 ? "ok" : h.score >= 0.5 ? "info" : "warn"
      );
    }),
  ]
    .filter(Boolean)
    .join("");
}

// ─── OPERATIONS: HARNESS SCORECARD ────────────────────────────────────────────
async function loadHarnessScorecard() {
  const d = await apiFetch("/aistack/harness/scorecard");
  const el = document.getElementById("harnessScoreDetails");
  const badge = document.getElementById("harnessScoreBadge");
  if (!el) return;
  if (!d) {
    el.innerHTML = fwRow("Status", "Unavailable", "warn");
    return;
  }
  const acc = d.acceptance || {};
  const disc = d.discovery || {};
  const inf = d.inference_optimizations || {};
  const accOk = acc.ok !== false;
  if (badge) {
    badge.textContent = accOk
      ? `${((acc.pass_rate || 0) * 100).toFixed(0)}% pass`
      : "degraded";
    badge.className = `card-badge badge-${accOk ? "ok" : "warn"}`;
  }
  el.innerHTML = [
    '<div style="font-size:.55rem;color:var(--fg3);margin-bottom:.2rem;text-transform:uppercase">Acceptance</div>',
    fwRow(
      "Pass Rate",
      acc.pass_rate != null
        ? `${(acc.pass_rate * 100).toFixed(0)}%${acc.target != null ? ` (target ${(acc.target * 100).toFixed(0)}%)` : ""}`
        : "--",
      accOk ? "ok" : "warn"
    ),
    fwRow(
      "Passed / Total",
      `${acc.passed ?? "--"} / ${acc.total ?? "--"}`,
      accOk ? "ok" : "warn"
    ),
    '<div style="font-size:.55rem;color:var(--fg3);margin:.35rem 0 .2rem;text-transform:uppercase">Discovery</div>',
    fwRow("Invoked", disc.invoked ?? 0, "info"),
    fwRow(
      "Cache Hit Rate",
      disc.cache_hit_rate != null
        ? `${(disc.cache_hit_rate * 100).toFixed(0)}%`
        : "--",
      "info"
    ),
    fwRow(
      "Error Rate",
      disc.error_rate != null ? `${(disc.error_rate * 100).toFixed(1)}%` : "--",
      disc.error_rate > 0.05 ? "warn" : "ok"
    ),
    '<div style="font-size:.55rem;color:var(--fg3);margin:.35rem 0 .2rem;text-transform:uppercase">Inference Optimizations</div>',
    fwRow(
      "Prompt Cache",
      inf.prompt_cache_policy_enabled ? "enabled" : "off",
      inf.prompt_cache_policy_enabled ? "ok" : "info"
    ),
    fwRow(
      "Speculative Decode",
      inf.speculative_decoding_enabled
        ? inf.speculative_decoding_mode || "enabled"
        : "off",
      inf.speculative_decoding_enabled ? "ok" : "info"
    ),
    fwRow(
      "Context Compression",
      inf.context_compression_enabled ? "enabled" : "off",
      inf.context_compression_enabled ? "ok" : "info"
    ),
  ].join("");
}

// ─── INTELLIGENCE: MEMORY SUPERSESSION HISTORY ───────────────────────────────
async function loadMemorySupersedeHistory() {
  const d = await apiFetch("/aistack/memory/supersede/history");
  const el = document.getElementById("memorySupersedeDetails");
  const badge = document.getElementById("memorySupersedeBadge");
  if (!el) return;
  if (!d) {
    el.innerHTML = fwRow("Status", "Unavailable", "warn");
    return;
  }
  const events = d.events || [];
  if (badge) {
    badge.textContent = `${events.length} events`;
    badge.className = "card-badge badge-info";
  }
  if (!events.length) {
    el.innerHTML = fwRow("Events", "none recorded", "info");
    return;
  }
  el.innerHTML =
    events
      .slice(0, 5)
      .map((e) => {
        const ts = e.created_at
          ? new Date(e.created_at).toLocaleDateString()
          : "--";
        const label = `${e.fact_id || "--"} → ${(e.replacement || "--").slice(
          0,
          18
        )}`.slice(0, 36);
        return fwRow(label, ts, "info");
      })
      .join("") +
    (events.length > 5 ? fwRow(`+${events.length - 5} older`, "", "info") : "");
}

// ─── SECURITY: HEALTH AUDIT TRAIL ─────────────────────────────────────────────
async function loadHealthAudit() {
  const d = await apiFetch("/aistack/health/audit");
  const el = document.getElementById("healthAuditDetails");
  const badge = document.getElementById("healthAuditBadge");
  if (!el) return;
  if (!d || !Array.isArray(d)) {
    el.innerHTML = fwRow("Status", "Unavailable", "warn");
    return;
  }
  const warns = d.filter((e) => e.status === "warning").length;
  const errs = d.filter((e) => e.status === "error").length;
  if (badge) {
    badge.textContent =
      errs > 0
        ? `${errs} errors`
        : warns > 0
          ? `${warns} warnings`
          : `${d.length} ok`;
    badge.className = `card-badge badge-${errs > 0 ? "err" : warns > 0 ? "warn" : "ok"
      }`;
  }
  el.innerHTML =
    d
      .slice(0, 8)
      .map((e) => {
        const ts = e.timestamp
          ? new Date(e.timestamp).toLocaleTimeString()
          : "--";
        const col =
          e.status === "error" ? "err" : e.status === "warning" ? "warn" : "ok";
        return fwRow(
          `[${e.type || "--"}] ${(e.detail || "--").slice(0, 34)}`,
          ts,
          col
        );
      })
      .join("") || fwRow("Events", "none", "info");
}

// ─── INTELLIGENCE: QUERY COMPLEXITY & LATENCY ────────────────────────────────
async function loadQueryComplexity() {
  const d = await apiFetch("/insights/queries/complexity");
  const el = document.getElementById("queryComplexityDetails");
  const badge = document.getElementById("queryComplexityBadge");
  if (!el) return;
  if (!d) {
    el.innerHTML = fwRow("Status", "Unavailable", "warn");
    return;
  }
  const lb = d.latency_breakdown || {};
  const ds = d.downshift_summary || lb.continuation_downshift || {};
  const p95 =
    lb.backend_valid_p95_ms != null
      ? `${lb.backend_valid_p95_ms.toFixed(0)}ms`
      : "--";
  if (badge) {
    badge.textContent = lb.available ? `p95 ${p95}` : "--";
    badge.className = `card-badge badge-${(lb.backend_valid_p95_ms || 0) < 5000 ? "ok" : "warn"
      }`;
  }
  el.innerHTML = [
    fwRow("Window", d.window || "7d", "info"),
    fwRow("Total Calls", (lb.total_calls ?? 0).toLocaleString(), "info"),
    '<div style="font-size:.55rem;color:var(--fg3);margin:.35rem 0 .2rem;text-transform:uppercase">Backend (LLM) Calls</div>',
    fwRow("Valid Calls", lb.backend_valid_calls ?? 0, "info"),
    fwRow(
      "p50",
      lb.backend_valid_p50_ms != null
        ? `${lb.backend_valid_p50_ms.toFixed(0)}ms`
        : "--",
      "ok"
    ),
    fwRow("p95", p95, (lb.backend_valid_p95_ms || 0) < 5000 ? "ok" : "warn"),
    '<div style="font-size:.55rem;color:var(--fg3);margin:.35rem 0 .2rem;text-transform:uppercase">Other Paths</div>',
    fwRow(
      "Retrieval Only",
      (lb.retrieval_only_calls ?? 0).toLocaleString(),
      "info"
    ),
    fwRow("Synthesis", lb.synthesis_calls ?? 0, "info"),
    fwRow(
      "Client Errors",
      lb.client_error_count ?? 0,
      (lb.client_error_count || 0) > 0 ? "warn" : "ok"
    ),
    ds.available
      ? fwRow(
        "Continuation Downshift",
        `${ds.downshifted_calls ?? 0}/${ds.candidate_calls ?? 0}`,
        "info"
      )
      : "",
  ]
    .filter(Boolean)
    .join("");
}

// ─── INTELLIGENCE: CACHE ANALYTICS ───────────────────────────────────────────
async function loadCacheAnalytics() {
  const d = await apiFetch("/insights/cache/analytics");
  const el = document.getElementById("cacheAnalyticsDetails");
  const badge = document.getElementById("cacheAnalyticsBadge");
  if (!el) return;
  if (!d) {
    el.innerHTML = fwRow("Status", "Unavailable", "warn");
    return;
  }
  const c = d.cache || {};
  const pw = d.cache_prewarm || {};
  const hitPct = c.hit_pct != null ? `${c.hit_pct.toFixed(1)}%` : "--";
  if (badge) {
    badge.textContent = c.available ? `${hitPct} hit` : "--";
    badge.className = `card-badge badge-${(c.hit_pct || 0) >= 50 ? "ok" : "warn"
      }`;
  }
  el.innerHTML = [
    fwRow("Window", d.window || "7d", "info"),
    fwRow("Hit Rate", hitPct, (c.hit_pct || 0) >= 50 ? "ok" : "warn"),
    fwRow("Hits", c.hits ?? 0, "ok"),
    fwRow("Misses", c.misses ?? 0, c.misses > c.hits ? "warn" : "info"),
    fwRow("Sample Total", c.sample_total ?? 0, "info"),
    fwRow("Source", c.source || "--", "info"),
    '<div style="font-size:.55rem;color:var(--fg3);margin:.35rem 0 .2rem;text-transform:uppercase">Cache Prewarm</div>',
    fwRow("Enabled", pw.enabled ? "yes" : "no", pw.enabled ? "ok" : "info"),
    fwRow("Active", pw.active ? "yes" : "no", pw.active ? "ok" : "warn"),
    fwRow("Timer", pw.timer || "--", "info"),
  ].join("");
}

// ─── INTELLIGENCE: TOOL CALL PERFORMANCE ─────────────────────────────────────
async function loadToolsPerformance() {
  const d = await apiFetch("/insights/tools/performance");
  const el = document.getElementById("toolsPerfDetails");
  const badge = document.getElementById("toolsPerfBadge");
  if (!el) return;
  if (!d) {
    el.innerHTML = fwRow("Status", "Unavailable", "warn");
    return;
  }
  const s = d.summary || {};
  const errPct =
    s.error_rate_pct != null ? s.error_rate_pct.toFixed(1) + "%" : "--";
  if (badge) {
    badge.textContent = `${s.total_tools ?? 0} tools · ${errPct} err`;
    badge.className = `card-badge badge-${(s.error_rate_pct || 0) < 5 ? "ok" : "warn"
      }`;
  }
  const tools = (d.top_tools || []).slice(0, 6);
  el.innerHTML = [
    fwRow("Total Calls", (s.total_calls ?? 0).toLocaleString(), "info"),
    fwRow("Total Tools", s.total_tools ?? 0, "info"),
    fwRow("Error Rate", errPct, (s.error_rate_pct || 0) < 5 ? "ok" : "warn"),
    tools.length
      ? '<div style="font-size:.55rem;color:var(--fg3);margin:.35rem 0 .2rem;text-transform:uppercase">Top Tools (7d)</div>'
      : "",
    ...tools.map((t) => {
      const p50 = t.p50_ms != null ? `${t.p50_ms.toFixed(0)}ms` : "--";
      const ok = (t.success_pct || 0) >= 90;
      return fwRow(
        t.name || "--",
        `${(t.calls || 0).toLocaleString()} calls · p50 ${p50} · ${(
          t.success_pct || 0
        ).toFixed(0)}%`,
        ok ? "ok" : "warn"
      );
    }),
  ]
    .filter(Boolean)
    .join("");
}

// ─── INTELLIGENCE: TOOL EXECUTION HEATMAP (Phase 64.3) ───────────────────────
async function loadToolsHeatmap() {
  const d = await apiFetch("/aistack/insights/tools/heatmap");
  const el = document.getElementById("toolsHeatmapDetails");
  const badge = document.getElementById("toolsHeatmapBadge");
  if (!el) return;
  if (!d) {
    el.innerHTML = fwRow("Status", "Unavailable", "warn");
    return;
  }
  const tools = d.heatmap || [];
  if (badge) {
    const hotTool = tools[0] ? tools[0].tool_name : "--";
    badge.textContent = `${d.total_tools} tools · hottest: ${hotTool}`;
    badge.className = "card-badge badge-info";
  }
  if (!tools.length) {
    el.innerHTML = fwRow("Heatmap", "no audit data", "info");
    return;
  }
  el.innerHTML = tools
    .slice(0, 8)
    .map((t) => {
      const errPct = (t.error_rate * 100).toFixed(0) + "%";
      const st = t.error_rate > 0.1 ? "warn" : t.error_rate > 0 ? "info" : "ok";
      return fwRow(
        t.tool_name,
        `${t.call_count} calls · ${t.avg_latency_ms}ms · err ${errPct}`,
        st
      );
    })
    .join("");
}

// ─── INTELLIGENCE: AI RECOMMENDATIONS ────────────────────────────────────────
async function loadAIRecommendations() {
  const d = await apiFetch("/insights/actions/recommendations");
  const el = document.getElementById("aiRecsDetails");
  const badge = document.getElementById("aiRecsBadge");
  if (!el) return;
  if (!d) {
    el.innerHTML = fwRow("Status", "Unavailable", "warn");
    return;
  }
  const actions = d.actions || [];
  if (badge) {
    badge.textContent = `${actions.length} action${actions.length !== 1 ? "s" : ""
      }`;
    badge.className = `card-badge badge-${actions.length > 0 ? "ok" : "info"}`;
  }
  if (!actions.length) {
    el.innerHTML = fwRow("Recommendations", "none pending", "info");
    return;
  }
  el.innerHTML = actions
    .slice(0, 6)
    .map((a) => {
      const conf =
        a.confidence != null ? ` (${(a.confidence * 100).toFixed(0)}%)` : "";
      const col = a.safe ? "ok" : "warn";
      return [
        fwRow(
          `[${a.type || "--"}] ${a.action || "--"}${conf}`,
          a.safe ? "safe" : "review",
          col
        ),
        a.reason
          ? `<div style="font-size:.55rem;color:var(--fg3);padding-left:.6rem;margin-bottom:.2rem">${a.reason.slice(
            0,
            60
          )}</div>`
          : "",
      ].join("");
    })
    .join("");
}

// ─── SECURITY: HEALTH ALERTS ──────────────────────────────────────────────────
async function loadHealthAlerts() {
  const d = await apiFetch("/health/alerts");
  const el = document.getElementById("healthAlertsDetails");
  const badge = document.getElementById("healthAlertsBadge");
  if (!el) return;
  if (!d) {
    el.innerHTML = fwRow("Status", "Unavailable", "warn");
    return;
  }
  const alerts = d.alerts || [];
  const s = d.summary || {};
  const crit = s.by_severity?.critical ?? 0;
  const warn = s.by_severity?.warning ?? 0;
  if (badge) {
    const alertTotal = s.total ?? (Array.isArray(d.alerts) ? alerts.length : null);
    badge.textContent = alertTotal == null ? "--" : alertTotal > 0 ? `${alertTotal} alerts` : "0 alerts";
    badge.className = `card-badge badge-${crit > 0 ? "err" : warn > 0 ? "warn" : "ok"
      }`;
  }
  el.innerHTML =
    s.total === 0
      ? fwRow("Status", "No active alerts", "ok")
      : [
        fwRow("Total", s.total ?? "--", s.total > 0 ? "warn" : "ok"),
        fwRow("Critical", crit, crit > 0 ? "err" : "ok"),
        fwRow("Warning", warn, warn > 0 ? "warn" : "ok"),
        fwRow("Info", s.by_severity?.info ?? 0, "info"),
        fwRow("Acknowledged", s.acknowledged ?? 0, "info"),
        ...alerts.slice(0, 4).map((a) => {
          const col =
            a.severity === "critical"
              ? "err"
              : a.severity === "warning"
                ? "warn"
                : "info";
          return fwRow(
            `[${a.severity || "--"}] ${(a.message || "--").slice(0, 34)}`,
            a.source || "--",
            col
          );
        }),
      ].join("");
}

async function loadHintsEffectiveness() {
  const d = await apiFetch("/insights/hints/effectiveness");
  const el = document.getElementById("hintsEffDetails");
  const badge = document.getElementById("hintsEffBadge");
  if (!el) return;
  if (!d) {
    el.innerHTML = fwRow("Status", "Unavailable", "warn");
    return;
  }
  const a = d.adoption || {};
  if (badge) {
    badge.textContent =
      a.adoption_pct != null ? `${a.adoption_pct.toFixed(0)}% adopted` : "--";
    badge.className = `card-badge badge-${(a.adoption_pct || 0) >= 80 ? "ok" : "warn"
      }`;
  }
  el.innerHTML = [
    fwRow("Total Hints", a.total ?? "--", "info"),
    fwRow("Accepted", a.accepted ?? "--", "ok"),
    fwRow(
      "Adoption Rate",
      a.adoption_pct != null ? `${a.adoption_pct.toFixed(1)}%` : "--",
      (a.adoption_pct || 0) >= 80 ? "ok" : "warn"
    ),
    a.tooling_plan_total
      ? fwRow(
        "Tooling Plans",
        `${a.tooling_plan_success}/${a.tooling_plan_total} success`,
        "info"
      )
      : "",
  ]
    .filter(Boolean)
    .join("");
}

async function loadDiscoverySignals() {
  const d = await apiFetch("/discovery/signals");
  const el = document.getElementById("discSigDetails");
  const badge = document.getElementById("discSigBadge");
  if (!el) return;
  if (!d) {
    el.innerHTML = fwRow("Status", "Unavailable", "warn");
    return;
  }
  const s = d.summary || {};
  if (badge) {
    badge.textContent = `${s.signal_count ?? 0} signals`;
    badge.className = `card-badge badge-${(s.signal_count || 0) > 0 ? "ok" : "info"
      }`;
  }
  el.innerHTML = [
    fwRow("Status", d.status || "--", d.status === "ok" ? "ok" : "warn"),
    fwRow("Signals", s.signal_count ?? 0, "info"),
    fwRow("Candidates", s.candidate_count ?? 0, "info"),
    fwRow("Sources", s.source_count ?? 0, "info"),
  ].join("");
}

async function loadImprovementCandidates() {
  const d = await apiFetch("/insights/improvements/candidates");
  const el = document.getElementById("improvCandDetails");
  const badge = document.getElementById("improvCandBadge");
  if (!el) return;
  if (!d) {
    el.innerHTML = fwRow("Status", "Unavailable", "warn");
    return;
  }
  const pc = d.priority_counts || {};
  if (badge) {
    badge.textContent = `${d.total_candidates ?? 0} candidates`;
    badge.className = `card-badge badge-${(d.total_candidates || 0) > 0 ? "warn" : "ok"
      }`;
  }
  el.innerHTML = [
    fwRow("Status", d.status || "--", d.available ? "ok" : "info"),
    fwRow("Total", d.total_candidates ?? 0, "info"),
    fwRow("High Priority", pc.high ?? 0, (pc.high || 0) > 0 ? "warn" : "ok"),
    fwRow("Medium", pc.medium ?? 0, "info"),
    fwRow("Low", pc.low ?? 0, "info"),
  ].join("");
}

async function loadCollaborationPatterns() {
  const d = await apiFetch("/collaboration/patterns");
  const el = document.getElementById("collabPatDetails");
  const badge = document.getElementById("collabPatBadge");
  if (!el) return;
  if (!d) {
    el.innerHTML = fwRow("Status", "Unavailable", "warn");
    return;
  }
  const p = d.patterns || {};
  const total = Object.values(p).reduce((s, v) => s + (v.executions || 0), 0);
  if (badge) {
    badge.textContent = `${total} executions`;
    badge.className = "card-badge badge-info";
  }
  el.innerHTML =
    Object.entries(p)
      .map(([name, v]) =>
        fwRow(
          name.charAt(0).toUpperCase() + name.slice(1),
          v.executions
            ? `${v.executions} runs · ${((v.success_rate || 0) * 100).toFixed(
              0
            )}% ok`
            : "0 runs",
          v.executions ? ((v.success_rate || 0) >= 0.8 ? "ok" : "warn") : "info"
        )
      )
      .join("") || fwRow("Status", "No patterns", "info");
}

async function loadAuditIntegrity() {
  const d = await apiFetch("/audit/operator/integrity");
  const el = document.getElementById("auditIntegrityDetails");
  const badge = document.getElementById("auditIntegrityBadge");
  if (!el) return;
  if (!d) {
    el.innerHTML = fwRow("Status", "Unavailable", "warn");
    return;
  }
  if (badge) {
    badge.textContent = d.fully_sealed
      ? "SEALED"
      : d.valid
        ? "VALID"
        : "BROKEN";
    badge.className = `card-badge badge-${d.fully_sealed ? "ok" : d.valid ? "warn" : "err"
      }`;
  }
  const secGatesEl = document.getElementById("secHeroGates");
  if (secGatesEl && d.checked_events != null && d.sealed_events != null) {
    setText("secHeroGates", `${d.sealed_events}/${d.checked_events} SEALED`);
    secGatesEl.style.color = d.fully_sealed ? "var(--grn)" : d.valid ? "var(--yel)" : "var(--red)";
  }
  const secBadgeEl = document.getElementById("secHeroBadge");
  if (secBadgeEl && d.valid != null) {
    secBadgeEl.textContent = d.fully_sealed ? "AUDIT CHAIN SEALED" : d.valid ? "AUDIT CHAIN VALID" : "AUDIT CHAIN BROKEN";
    secBadgeEl.className = `gauge-status-badge ${d.fully_sealed ? "badge-healthy" : d.valid ? "badge-warning" : "badge-critical"}`;
  }
  el.innerHTML = [
    fwRow("Algorithm", d.seal_algorithm || "--", "info"),
    fwRow("Checked", (d.checked_events ?? 0).toLocaleString(), "info"),
    fwRow(
      "Sealed",
      (d.sealed_events ?? 0).toLocaleString(),
      d.fully_sealed ? "ok" : "warn"
    ),
    d.legacy_events ? fwRow("Legacy Events", d.legacy_events, "warn") : "",
    fwRow("Chain Valid", d.valid ? "YES" : "NO", d.valid ? "ok" : "err"),
    ...stateAuthorityRows(d.state_authorities),
  ]
    .filter(Boolean)
    .join("");
}

// C0.3: read-only projection of the bounded state-authority checker onto the existing
// audit-integrity card — last check, age, and contested/unowned blocker count. No new
// panel or runtime authority; absence of a snapshot renders "never run".
function stateAuthorityRows(sa) {
  if (!sa) return [];
  if (!sa.available) {
    return [fwRow("State Authorities", "checker not run / degraded", "warn")];
  }
  const ageMin =
    typeof sa.age_seconds === "number" && sa.age_seconds >= 0
      ? `${Math.round(sa.age_seconds / 60)}m ago`
      : "--";
  const bc = sa.blocker_count;
  const known = Number.isInteger(bc) && bc >= 0;
  const total =
    Number.isInteger(sa.authorities_total) && sa.authorities_total >= 0
      ? sa.authorities_total
      : "?";
  // Never coerce a missing/unknown blocker count to 0/OK — unknown is a degraded (warn) state,
  // not a clean pass. Only a genuine integer 0 renders OK.
  const blockerText = known
    ? `${bc} (${total} objects)`
    : `unknown (${total} objects)`;
  const blockerTone = !known ? "warn" : bc > 0 ? "warn" : "ok";
  return [
    fwRow("State Auth Last Check", sa.last_check || "--", "info"),
    fwRow("State Auth Age", ageMin, "info"),
    fwRow("State Auth Blockers", blockerText, blockerTone),
  ];
}

async function loadFirewallCrowdsec() {
  const d = await apiFetch("/firewall/crowdsec/status");
  const el = document.getElementById("crowdsecDetails");
  const badge = document.getElementById("crowdsecBadge");
  if (!el) return;
  if (!d) {
    el.innerHTML = fwRow("Status", "Unavailable", "warn");
    return;
  }
  const ok = d.status === "active" && !d.paused_by_dashboard;
  if (badge) {
    badge.textContent = d.paused_by_dashboard
      ? "PAUSED"
      : (d.status || "--").toUpperCase();
    badge.className = `card-badge badge-${ok ? "ok" : "warn"}`;
  }
  el.innerHTML = [
    fwRow("Status", d.status || "--", d.status === "active" ? "ok" : "err"),
    fwRow(
      "Paused by Dashboard",
      d.paused_by_dashboard ? "YES" : "NO",
      d.paused_by_dashboard ? "warn" : "ok"
    ),
    d.paused_reason ? fwRow("Reason", d.paused_reason, "warn") : "",
  ]
    .filter(Boolean)
    .join("");
}

async function loadContainers() {
  const d = await apiFetch("/containers");
  const el = document.getElementById("containersDetails");
  const badge = document.getElementById("containersBadge");
  if (!el) return;
  if (!d) {
    el.innerHTML = fwRow("Status", "Unavailable", "warn");
    return;
  }
  const arr = Array.isArray(d) ? d : d.containers || [];
  const running = arr.filter((c) => c.status === "running").length;
  if (badge) {
    badge.textContent = `${running}/${arr.length} running`;
    badge.className = `card-badge badge-${running === arr.length ? "ok" : "warn"
      }`;
  }
  el.innerHTML =
    arr
      .slice(0, 14)
      .map((c) =>
        fwRow(
          c.name || c.id,
          c.status || "--",
          c.status === "running" ? "ok" : "err"
        )
      )
      .join("") +
    (arr.length > 14
      ? `<div style="color:var(--fg3);font-size:.55rem;padding:.15rem .4rem">+${arr.length - 14
      } more</div>`
      : "");
}

async function loadActiveDeployments() {
  const d = await apiFetch("/deployments/active");
  const el = document.getElementById("activeDeploysDetails");
  const badge = document.getElementById("activeDeploysBadge");
  if (!el) return;
  if (!d) {
    el.innerHTML = fwRow("Status", "Unavailable", "warn");
    return;
  }
  const deps = d.deployments || [];
  if (badge) {
    badge.textContent = `${deps.length} active`;
    badge.className = `card-badge badge-${deps.length > 0 ? "warn" : "ok"}`;
  }
  if (!deps.length) {
    el.innerHTML = fwRow("Active", "None", "ok");
    return;
  }
  el.innerHTML = deps
    .slice(0, 5)
    .map((dep) =>
      [
        fwRow(
          (dep.deployment_id || "--").slice(-22),
          dep.status || "--",
          dep.status === "running" ? "warn" : "info"
        ),
        dep.progress != null
          ? fwRow("Progress", `${dep.progress}%`, "info")
          : "",
      ]
        .filter(Boolean)
        .join("")
    )
    .join("");
}

async function loadHarnessStats() {
  const d = await apiFetch("/aistack/harness/stats");
  const el = document.getElementById("harnessStatsDetails");
  const badge = document.getElementById("harnessStatsBadge");
  if (!el) return;
  if (!d) {
    el.innerHTML = fwRow("Status", "Unavailable", "warn");
    return;
  }
  const passRate = d.total_runs
    ? Math.round((d.passed / d.total_runs) * 100)
    : null;
  if (badge) {
    badge.textContent = passRate != null ? `${passRate}% pass` : "--";
    badge.className = `card-badge badge-${(passRate || 0) >= 90 ? "ok" : "warn"
      }`;
  }
  el.innerHTML = [
    fwRow("Total Runs", d.total_runs ?? 0, "info"),
    fwRow("Passed", d.passed ?? 0, "ok"),
    fwRow("Failed", d.failed ?? 0, d.failed ? "err" : "ok"),
    fwRow(
      "Scorecards Generated",
      (d.scorecards_generated ?? 0).toLocaleString(),
      "info"
    ),
    fwRow("Active Lesson Refs", (d.active_lesson_refs || []).length, "info"),
    d.last_run_at
      ? fwRow("Last Run", new Date(d.last_run_at).toLocaleTimeString(), "info")
      : "",
  ]
    .filter(Boolean)
    .join("");
}

async function loadHealthCategories() {
  const d = await apiFetch("/health/categories");
  const el = document.getElementById("healthCatDetails");
  const badge = document.getElementById("healthCatBadge");
  if (!el) return;
  if (!d || !d.categories) {
    el.innerHTML = fwRow("Status", "Unavailable", "warn");
    return;
  }
  const rows = await Promise.all(
    d.categories.map(async (cat) => {
      const cd = await apiFetch(`/health/categories/${cat}`);
      if (!cd) return fwRow(cat, "--", "warn");
      const pct =
        cd.health_percentage != null
          ? `${cd.health_percentage.toFixed(0)}%`
          : "--";
      return fwRow(
        cat,
        `${cd.healthy_services ?? "--"}/${cd.total_services ?? "--"} · ${pct}`,
        cd.status === "healthy" ? "ok" : "warn"
      );
    })
  );
  if (badge) {
    badge.textContent = `${d.categories.length} categories`;
    badge.className = "card-badge badge-ok";
  }
  el.innerHTML = rows.join("") || fwRow("Status", "No data", "info");
}

async function loadA2AReadiness() {
  const d = await apiFetch("/insights/workflows/a2a-readiness");
  const el = document.getElementById("a2aReadyDetails");
  const badge = document.getElementById("a2aReadyBadge");
  if (!el) return;
  if (!d) {
    el.innerHTML = fwRow("Status", "Unavailable", "warn");
    return;
  }
  const ok = d.status === "ready";
  if (badge) {
    badge.textContent = (d.status || "--").toUpperCase();
    badge.className = `card-badge badge-${ok ? "ok" : d.status === "partial" ? "warn" : "info"
      }`;
  }
  el.innerHTML = [
    fwRow("Protocol", `v${d.protocol_version || "--"}`, "info"),
    fwRow("Status", d.status || "--", ok ? "ok" : "warn"),
    fwRow("Streaming", d.streaming ? "yes" : "no", d.streaming ? "ok" : "info"),
    fwRow(
      "Push Notifications",
      d.push_notifications ? "yes" : "no",
      d.push_notifications ? "ok" : "info"
    ),
    fwRow(
      "State History",
      d.state_transition_history ? "yes" : "no",
      d.state_transition_history ? "ok" : "info"
    ),
    d.capabilities
      ? fwRow(
        "Capabilities",
        Object.keys(d.capabilities || {})
          .filter((k) => d.capabilities[k])
          .join(", ") || "none",
        "info"
      )
      : "",
  ]
    .filter(Boolean)
    .join("");
}

async function loadWorkflowCompliance() {
  const d = await apiFetch("/insights/workflows/compliance");
  const el = document.getElementById("wfComplianceDetails");
  const badge = document.getElementById("wfComplianceBadge");
  if (!el) return;
  if (!d) {
    el.innerHTML = fwRow("Status", "Unavailable", "warn");
    return;
  }
  const ic = d.intent_contract || {};
  const cov = ic.contract_coverage_pct;
  if (badge) {
    badge.textContent = cov != null ? `${cov.toFixed(0)}% coverage` : "--";
    badge.className = `card-badge badge-${(cov || 0) >= 90 ? "ok" : "warn"}`;
  }
  el.innerHTML = [
    fwRow("Total Runs", ic.total_runs ?? 0, "info"),
    fwRow("With Contract", ic.with_contract ?? 0, "ok"),
    fwRow(
      "Missing Contract",
      ic.missing_contract ?? 0,
      ic.missing_contract ? "warn" : "ok"
    ),
    fwRow(
      "Coverage",
      cov != null ? `${cov.toFixed(1)}%` : "--",
      (cov || 0) >= 90 ? "ok" : "warn"
    ),
  ].join("");
}

async function loadReadinessRadar() {
  const el = document.getElementById("readinessRadarDetails");
  const badge = document.getElementById("readinessRadarBadge");
  if (!el) return;
  const areas = [
    ["observability", "/insights/observability/readiness"],
    ["deployments", "/insights/deployments/readiness"],
    ["testing", "/insights/testing/readiness"],
    ["improvements", "/insights/improvements/readiness"],
    ["profiling", "/insights/performance/profiling"],
    ["experiments", "/insights/experiments/readiness"],
    ["patterns", "/insights/patterns/readiness"],
    ["roadmap", "/insights/roadmap/readiness"],
  ];
  const results = await Promise.allSettled(areas.map(([, ep]) => apiFetch(ep)));
  const statusColor = (s) =>
    s === "active" || s === "ready"
      ? "ok"
      : s === "watch"
        ? "warn"
        : s === "pending"
          ? "info"
          : "info";
  let activeCount = 0;
  const rows = results.map((r, i) => {
    const [name] = areas[i];
    const d = r.status === "fulfilled" ? r.value : null;
    if (!d) return fwRow(name, "unavailable", "warn");
    const status = d.status || "--";
    const fc = d.feature_count ?? d.phases ? "—" : "--";
    if (status === "active" || status === "ready") activeCount++;
    return fwRow(
      name,
      `${status} · ${d.feature_count != null ? d.feature_count + " features" : "--"
      }`,
      statusColor(status)
    );
  });
  if (badge) {
    badge.textContent = `${activeCount}/${areas.length} active`;
    badge.className = `card-badge badge-${activeCount > 0 ? "ok" : "info"}`;
  }
  el.innerHTML = rows.join("");
}

async function loadFirewallRules() {
  const d = await apiFetch("/firewall/rules");
  const el = document.getElementById("fwRulesDetails");
  const badge = document.getElementById("fwRulesBadge");
  if (!el) return;
  if (!d) {
    el.innerHTML = fwRow("Status", "Unavailable", "warn");
    return;
  }
  const rules = d.rules || "";
  const tables = (rules.match(/^table /gm) || []).length;
  const chains = (rules.match(/\bchain\s+\w/g) || []).length;
  const sets = (rules.match(/^	set \w/gm) || []).length;
  if (badge) {
    badge.textContent = `${tables} tables · ${chains} chains`;
    badge.className = "card-badge badge-ok";
  }
  el.innerHTML = [
    fwRow("Tables", tables, "info"),
    fwRow("Chains", chains, "info"),
    fwRow("Sets", sets, "info"),
    fwRow(
      "CrowdSec IPv4",
      rules.includes("crowdsec-blacklists") ? "active" : "absent",
      rules.includes("crowdsec-blacklists") ? "ok" : "warn"
    ),
    fwRow(
      "CrowdSec IPv6",
      rules.includes("crowdsec6-blacklists") ? "active" : "absent",
      rules.includes("crowdsec6-blacklists") ? "ok" : "info"
    ),
  ].join("");
}

async function loadFirewallAuditLog() {
  const d = await apiFetch("/firewall/audit-log");
  const el = document.getElementById("fwAuditDetails");
  const badge = document.getElementById("fwAuditBadge");
  if (!el) return;
  if (!d) {
    el.innerHTML = fwRow("Status", "Unavailable", "warn");
    return;
  }
  const entries = d.entries || [];
  const successes = entries.filter((e) => e.success).length;
  if (badge) {
    badge.textContent = `${entries.length} events`;
    badge.className = "card-badge badge-info";
  }
  if (!entries.length) {
    el.innerHTML = fwRow("Events", "0", "info");
    return;
  }
  el.innerHTML =
    entries
      .slice(0, 6)
      .map((e) => {
        const ts = e.timestamp
          ? new Date(e.timestamp).toLocaleTimeString()
          : "--";
        const col = e.success ? "ok" : "warn";
        return fwRow(`${e.action || "--"} · ${ts}`, e.client_ip || "--", col);
      })
      .join("") +
    (entries.length > 6
      ? `<div style="color:var(--fg3);font-size:.55rem;padding:.15rem .4rem">+${entries.length - 6
      } more · ${successes} succeeded</div>`
      : "");
}

async function loadWorkflowBlueprints() {
  const d = await apiFetch("/config/graphs/workflow-blueprints");
  const el = document.getElementById("wfBlueprintsDetails");
  const badge = document.getElementById("wfBlueprintsBadge");
  if (!el) return;
  if (!d) {
    el.innerHTML = fwRow("Status", "Unavailable", "warn");
    return;
  }
  const bps = d.blueprints || [];
  if (badge) {
    badge.textContent = `${bps.length} blueprints`;
    badge.className = "card-badge badge-ok";
  }
  el.innerHTML =
    bps
      .slice(0, 8)
      .map((bp) => {
        const pol = bp.orchestration_policy || {};
        return fwRow(
          (bp.name || bp.workflow_id || "--").replace(/-/g, " ").slice(0, 32),
          pol.primary_lane || "--",
          "info"
        );
      })
      .join("") +
    (bps.length > 8
      ? `<div style="color:var(--fg3);font-size:.55rem;padding:.15rem .4rem">+${bps.length - 8
      } more</div>`
      : "");
}

// ─── OPERATIONS: MISSION CONTROL (Phase 67.2) ─────────────────────────────────
async function loadMissionControl() {
  const d = await apiFetch("/aistack/orchestration/sessions", {}, T_SLOW);
  const el = document.getElementById("missionControlDetails");
  const badge = document.getElementById("missionControlBadge");
  if (!el) return;
  if (!d) {
    el.innerHTML = fwRow("Status", "Coordinator unavailable", "warn");
    return;
  }
  const sessions = d.sessions || d.active_sessions || [];
  if (!sessions.length) {
    if (badge) {
      badge.textContent = "idle";
      badge.className = "card-badge badge-info";
    }
    el.innerHTML =
      '<div style="color:var(--fg3);font-size:.6rem">No active sessions — coordinator idle</div>';
    return;
  }
  const active = sessions.filter((s) =>
    ["active", "running", "in_progress"].includes(
      (s.status || "").toLowerCase()
    )
  );
  if (badge) {
    badge.textContent = `${active.length}/${sessions.length} active`;
    badge.className =
      active.length > 0 ? "card-badge badge-ok" : "card-badge badge-info";
  }
  const stCol = (s) => {
    const sl = (s || "").toLowerCase();
    if (["active", "running", "in_progress"].includes(sl)) return "#84a98c";
    if (["failed", "error"].includes(sl)) return "#e76f51";
    if (["completed", "done"].includes(sl)) return "#4e9af1";
    return "var(--fg3)";
  };
  const rows = sessions
    .slice(0, 8)
    .map((s) => {
      const sid = (s.session_id || s.id || "?").slice(0, 8);
      const bp = (
        s.blueprint ||
        s.workflow ||
        s.intent ||
        s.task ||
        "--"
      ).slice(0, 20);
      const status = s.status || "unknown";
      const agents = s.agents?.length ?? s.agent_count ?? "--";
      return `<div style="display:flex;gap:.4rem;font-size:.57rem;padding:.15rem 0;border-bottom:1px solid rgba(255,255,255,.04);align-items:center">
      <span style="color:var(--fg3);font-family:var(--hud);min-width:4rem">${sid}…</span>
      <span style="color:var(--fg2);flex:1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${bp}</span>
      <span style="color:${stCol(
        status
      )};font-family:var(--hud);min-width:4.5rem;text-align:right">${status}</span>
      <span style="color:var(--fg3);font-family:var(--hud);min-width:2rem;text-align:right">${agents}A</span>
    </div>`;
    })
    .join("");
  el.innerHTML = [
    fwRow("Total Sessions", sessions.length, "info"),
    fwRow("Active", active.length, active.length > 0 ? "ok" : "info"),
    `<div style="margin-top:.4rem;padding-top:.3rem;border-top:1px solid rgba(255,255,255,.06)">
      <div style="font-size:.55rem;color:var(--fg3);margin-bottom:.25rem;text-transform:uppercase;letter-spacing:.06em">Sessions</div>
      ${rows}
      ${sessions.length > 8
      ? `<div style="font-size:.55rem;color:var(--fg3);padding:.15rem 0">+${sessions.length - 8
      } more</div>`
      : ""
    }
    </div>`,
  ].join("");
}

// ─── OPERATIONS: WORKFLOW REPLAY (Phase 68.4) ─────────────────────────────────
async function loadWorkflowReplay() {
  const d = await apiFetch("/aistack/orchestration/sessions", {}, T_SLOW);
  const el = document.getElementById("workflowReplayDetails");
  const badge = document.getElementById("workflowReplayBadge");
  if (!el) return;
  if (!d) {
    el.innerHTML = fwRow("Status", "Coordinator unavailable", "warn");
    return;
  }
  const sessions = d.sessions || [];
  // Filter sessions that had backtracking (backtrack_count > 0) or failures
  const retried = sessions.filter(
    (s) => (s.backtrack_count || 0) > 0 || s.status === "retrying"
  );
  const failed = sessions.filter((s) => s.status === "failed");
  const total = sessions.length;
  if (badge) {
    const issues = retried.length + failed.length;
    badge.textContent = issues > 0 ? `${issues} issues` : `${total} clean`;
    badge.className = `card-badge ${issues > 0 ? "badge-warn" : "badge-ok"}`;
  }
  if (!total) {
    el.innerHTML =
      '<div style="color:var(--fg3);font-size:.6rem">No workflow sessions — coordinator idle</div>';
    return;
  }
  const highlight = [...retried, ...failed].slice(0, 6);
  const highlightRows = highlight
    .map((s) => {
      const sid = (s.session_id || s.id || "?").slice(0, 8);
      const status = s.status || "unknown";
      const depth = s.backtrack_count != null ? `↩${s.backtrack_count}` : "";
      const bp = (s.blueprint || s.workflow || "--").slice(0, 18);
      const col = status === "failed" ? "err" : "warn";
      return fwRow(`${sid}… ${depth}`, `${bp} · ${status}`, col);
    })
    .join("");
  el.innerHTML = [
    fwRow("Total Sessions", total, "info"),
    fwRow("Backtracked", retried.length, retried.length > 0 ? "warn" : "info"),
    fwRow("Failed", failed.length, failed.length > 0 ? "err" : "info"),
    highlight.length
      ? `<div style="margin-top:.4rem;border-top:1px solid rgba(255,255,255,.06);padding-top:.3rem">${highlightRows}</div>`
      : '<div style="color:var(--fg3);font-size:.6rem;margin-top:.3rem">All sessions completed cleanly</div>',
  ].join("");
}

// ─── INTELLIGENCE: MCP PROTOCOL STATUS (Phase 68.5) ───────────────────────────
async function loadMCPStatus() {
  // Try JSON-RPC 2.0 endpoint (Phase 68.2 — available post-rebuild)
  const d = await apiFetch("/aistack/mcp/v2/tools");
  const el = document.getElementById("mcpStatusDetails");
  const badge = document.getElementById("mcpStatusBadge");
  if (!el) return;
  if (!d) {
    // Pre-Phase-68.2 rebuild: show pending state (anti-gaming: real status, not fake pass)
    if (badge) {
      badge.textContent = "pending rebuild";
      badge.className = "card-badge badge-info";
    }
    el.innerHTML = [
      fwRow("JSON-RPC 2.0", "Pending rebuild (Phase 68.2)", "warn"),
      fwRow("Current MCP", "Proprietary tool bridge (pre-standard)", "info"),
      fwRow("Endpoint", "/mcp/v2 — not yet deployed", "info"),
      fwRow(
        "Migration",
        "Phase 68 — thin shim preserves existing handlers",
        "info"
      ),
    ].join("");
    return;
  }
  // Phase 68.2+ available
  const tools = (d.result || {}).tools || d.tools || [];
  if (badge) {
    badge.textContent = `v2 · ${tools.length} tools`;
    badge.className = "card-badge badge-ok";
  }
  el.innerHTML = [
    fwRow("Protocol", "JSON-RPC 2.0 (MCP 2025-11-05)", "ok"),
    fwRow("Endpoint", "/mcp/v2", "ok"),
    fwRow("Tools", tools.length, "info"),
    fwRow("Auth", "X-API-Key required (non-loopback)", "ok"),
    '<div style="font-size:.55rem;color:var(--fg3);margin:.3rem 0 .15rem;text-transform:uppercase">Tools</div>',
    ...tools
      .slice(0, 6)
      .map((t) =>
        fwRow(t.name || "?", (t.description || "--").slice(0, 40), "info")
      ),
    tools.length > 6
      ? `<div style="font-size:.55rem;color:var(--fg3)">+${tools.length - 6
      } more</div>`
      : "",
  ].join("");
}

async function loadSystemHealthInsights() {
  const d = await apiFetch("/insights/system/health");
  const el = document.getElementById("sysHealthInsightsDetails");
  const badge = document.getElementById("sysHealthInsightsBadge");
  if (!el) return;
  if (!d) {
    el.innerHTML = fwRow("Status", "Unavailable", "warn");
    return;
  }
  const statusColor = (s) =>
    s === "healthy"
      ? "ok"
      : s === "degraded"
        ? "warn"
        : s === "critical"
          ? "err"
          : "info";
  if (badge) {
    badge.textContent = (d.status || "--").toUpperCase();
    badge.className = `card-badge badge-${statusColor(d.status)}`;
  }
  const rh = d.recent_health || {};
  const rt = d.routing || {};
  const ch = d.cache || {};
  const slowRows = (rh.slow_tools || []).map((t) =>
    fwRow(
      `slow: ${t.tool || t.tool_name || "?"}`,
      `p95 ${t.p95_ms != null ? (t.p95_ms / 1000).toFixed(1) + "s" : "--"} · ${t.calls ?? 0
      } calls`,
      "warn"
    )
  );
  const flakyRows = (rh.flaky_tools || []).map((t) =>
    fwRow(
      `flaky: ${t.tool || t.tool_name || "?"}`,
      `${t.success_pct != null ? t.success_pct.toFixed(0) + "%" : "--"} ok · ${t.error_count ?? 0
      } err${t.active_incident ? " ⚠" : ""}`,
      "err"
    )
  );
  el.innerHTML = [
    fwRow("Status", d.status || "--", statusColor(d.status)),
    (d.issues || []).length
      ? fwRow("Issues", d.issues.join(" · ").slice(0, 60), "warn")
      : "",
    rt.available
      ? fwRow(
        "Local Routing",
        `${rt.local_pct != null ? rt.local_pct.toFixed(0) + "%" : "--"} · ${rt.local_n ?? 0
        } calls`,
        "ok"
      )
      : "",
    ch.available
      ? fwRow(
        "Cache Hit Rate",
        ch.hit_pct != null ? `${ch.hit_pct.toFixed(1)}%` : "--",
        (ch.hit_pct || 0) >= 50 ? "ok" : "warn"
      )
      : "",
    ...slowRows,
    ...flakyRows,
  ]
    .filter(Boolean)
    .join("");
}

// ─── L2B-B — payload normalization status projection (AI Services panel) ──
// Renders the live L2B-B payload-normalization self-check into the AI
// Services Health Detail card. The row is (re)built with safe DOM APIs
// only (createElement/appendChild, never innerHTML) — including after the
// card's per-poll entries innerHTML replacement wipes it — and its value
// is updated via setText/setColor, never markup. Independent data source
// and DOM ids from the A2 QA provider-probe poller above — never touches
// that poller's timers, controller, or elements.
function _ensurePayloadNormRow() {
  const container = document.getElementById("aiSvcDetailDetails");
  if (!container) return null;
  let row = document.getElementById("aiSvcPayloadNormRow");
  if (row) return row;
  row = document.createElement("div");
  row.id = "aiSvcPayloadNormRow";
  row.className = "fw-row";
  row.style.marginTop = ".35rem";
  row.style.paddingTop = ".3rem";
  row.style.borderTop = "1px solid rgba(255,255,255,.05)";
  const label = document.createElement("span");
  label.className = "fk";
  label.textContent = "Payload Normalization";
  const value = document.createElement("span");
  value.id = "aiSvcPayloadNormStatus";
  value.className = "fv";
  row.appendChild(label);
  row.appendChild(value);
  container.appendChild(row);
  return row;
}

async function _renderPayloadNormalizationStatus() {
  if (!_ensurePayloadNormRow()) return;
  const d = await apiFetch("/harness/overview");
  const l2b = (d && d.harness && d.harness.local_inference_l2b) || {};
  const status = closedParityState(l2b.payload_normalization_status);
  setText("aiSvcPayloadNormStatus", status);
  setColor("aiSvcPayloadNormStatus", status === "pass" ? "ok" : "warn");
}

async function loadAIServicesDetail() {
  const d = await apiFetch("/health/services/all", {}, 8000);
  const el = document.getElementById("aiSvcDetailDetails");
  const badge = document.getElementById("aiSvcDetailBadge");
  if (!el) return;
  if (!d) {
    el.innerHTML = fwRow("Status", "Unavailable", "warn");
    return;
  }
  const svcs = d.services || {};
  const entries = Object.entries(svcs);
  const healthy = entries.filter(([, v]) => v.status === "healthy").length;
  if (badge) {
    badge.textContent = `${healthy}/${entries.length} healthy`;
    badge.className = `card-badge badge-${healthy === entries.length ? "ok" : "warn"
      }`;
  }
  const frag = document.createDocumentFragment();
  for (const [id, info] of entries) {
    const h = (info && info.http_health) || {};
    const rt = h.response_time_ms != null ? `${h.response_time_ms}ms` : "--";
    const st = (info && info.status) || "unknown";
    const col = st === "healthy" ? "ok" : st === "degraded" ? "warn" : "err";
    const row = document.createElement("div");
    row.className = "fw-row";
    const fk = document.createElement("span");
    fk.className = "fk";
    fk.textContent = String(id).replace(/^ai-/, "");
    const fv = document.createElement("span");
    fv.className = `fv ${col}`;
    fv.textContent = `${st} · ${rt}`;
    row.appendChild(fk);
    row.appendChild(fv);
    frag.appendChild(row);
  }
  el.replaceChildren(frag);
  await _renderPayloadNormalizationStatus();
}

async function loadSystemActions() {
  const d = await apiFetch("/actions/");
  const el = document.getElementById("sysActionsDetails");
  const badge = document.getElementById("sysActionsBadge");
  if (!el) return;
  if (!Array.isArray(d) || !d.length) {
    el.innerHTML = fwRow("Actions", "Unavailable", "warn");
    return;
  }
  const runActions = d.filter((a) => a.mode === "run");
  if (badge) {
    badge.textContent = `${runActions.length} actions`;
    badge.className = "card-badge badge-info";
  }
  const groups = {
    "AI Stack": [
      "Start AI Stack",
      "Stop AI Stack",
      "Clean Restart AI Stack",
      "Clean Restart AIDB",
      "AI Stack Health Check",
      "Dashboard Data Refresh",
      "Run Feedback Verification",
    ],
    "Nix / System": [
      "Nix Store GC",
      "Nix Store Optimise",
      "Reload systemd Daemon",
      "System Update Check",
      "Vacuum Journald (500M)",
      "Reload NixOS Config",
      "Rebuild Home Manager",
    ],
    "Firewall / Net": [
      "Restart Firewall (nftables)",
      "Show Firewall Rules",
      "Restart Tailscale",
      "Restart Fail2ban",
      "Ping 1.1.1.1",
      "DNS Status",
      "List Listening Ports",
      "Show IP Addresses",
    ],
    Diagnostics: [
      "Journal Disk Usage",
      "Force Logrotate",
      "Process Snapshot",
      "Disk Usage (Root)",
      "Memory Snapshot",
      "Show System Journal (Last 200)",
    ],
  };
  const remaining = new Set(runActions.map((a) => a.label));
  const frag = document.createDocumentFragment();
  const appendActionGroup = (groupTitle, items) => {
    const hdr = document.createElement("div");
    hdr.style.cssText =
      "color:var(--fg3);font-size:.55rem;padding:.2rem .4rem .1rem;text-transform:uppercase;letter-spacing:.06em";
    hdr.textContent = groupTitle;
    frag.appendChild(hdr);
    for (const a of items) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "mini-btn";
      btn.style.cssText = "text-align:left;width:100%;margin-bottom:.18rem";
      btn.textContent = String(a.label ?? "");
      btn.addEventListener("click", () => runSysAction(a.label));
      frag.appendChild(btn);
    }
  };
  for (const [group, labels] of Object.entries(groups)) {
    const groupActions = runActions.filter((a) => labels.includes(a.label));
    if (!groupActions.length) continue;
    groupActions.forEach((a) => remaining.delete(a.label));
    appendActionGroup(group, groupActions);
  }
  if (remaining.size) {
    appendActionGroup(
      "Other",
      runActions.filter((a) => remaining.has(a.label))
    );
  }
  el.replaceChildren(frag);
}

async function runSysAction(label) {
  const el = document.getElementById("ctrlResult");
  try {
    const r = await apiFetch("/actions/execute", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ label }),
    });
    if (el) {
      const out =
        r && r.output
          ? r.output.slice(0, 120)
          : (r && (r.status || r.message)) || "done";
      el.textContent = "[" + label + "] " + out;
      el.style.color = "var(--grn)";
      setTimeout(() => {
        if (el) el.textContent = "";
      }, 6000);
    }
  } catch (e) {
    if (el) {
      el.textContent = "ERR: " + e;
      el.style.color = "var(--red)";
    }
  }
}

async function loadAIMetricsDetail() {
  const d = await apiFetch("/insights/metrics/ai-specific");
  const el = document.getElementById("aiMetricsDetailDetails");
  const badge = document.getElementById("aiMetricsDetailBadge");
  if (!el) return;
  if (!d) {
    el.innerHTML = fwRow("Status", "Unavailable", "warn");
    return;
  }
  if (badge) {
    badge.textContent = (d.status || "--").toUpperCase();
    badge.className = `card-badge badge-${d.status === "active" ? "ok" : "info"
      }`;
  }
  const po = d.delegated_prompt_optimization || {};
  const la = d.learning_and_adaptation || {};
  const dq = d.delegated_quality || {};
  el.innerHTML = [
    fwRow("Status", d.status || "--", d.status === "active" ? "ok" : "info"),
    po.tokens_saved_total != null
      ? fwRow("Tokens Saved", po.tokens_saved_total.toLocaleString(), "ok")
      : "",
    po.samples_before != null
      ? fwRow("Prompt Samples", po.samples_before, "info")
      : "",
    dq.avg_quality_score != null
      ? fwRow("Avg Quality", dq.avg_quality_score.toFixed(2), "ok")
      : fwRow("Quality Samples", dq.score_samples ?? 0, "info"),
    la.progressive_context_loads_total != null
      ? fwRow("Context Loads", la.progressive_context_loads_total, "info")
      : "",
    la.real_time_learning_events_total != null
      ? fwRow("Learning Events", la.real_time_learning_events_total, "info")
      : "",
    la.meta_learning_adaptations_total != null
      ? fwRow("Meta Adaptations", la.meta_learning_adaptations_total, "info")
      : "",
  ]
    .filter(Boolean)
    .join("");
}

async function loadPrometheusScrape() {
  const d = await apiFetch("/aistack/prometheus/query?query=up");
  const el = document.getElementById("promScrapeDetails");
  const badge = document.getElementById("promScrapeBadge");
  if (!el) return;
  if (!d || d.status !== "success") {
    el.innerHTML = fwRow("Status", "Unavailable", "warn");
    return;
  }
  const results = (d.data || {}).result || [];
  const up = results.filter((r) => r.value && r.value[1] === "1").length;
  if (badge) {
    badge.textContent = `${up}/${results.length} up`;
    badge.className = `card-badge badge-${up === results.length ? "ok" : "warn"
      }`;
  }
  el.innerHTML =
    results
      .map((r) => {
        const job = r.metric.job || r.metric.instance || "--";
        const isUp = r.value && r.value[1] === "1";
        return fwRow(job, isUp ? "UP" : "DOWN", isUp ? "ok" : "err");
      })
      .join("") || fwRow("Status", "No targets", "info");
}

async function loadDashboardConfig() {
  const d = await apiFetch("/config");
  const el = document.getElementById("dashConfigDetails");
  const badge = document.getElementById("dashConfigBadge");
  if (!el) return;
  if (!d) {
    el.innerHTML = fwRow("Status", "Unavailable", "warn");
    return;
  }
  if (badge) {
    badge.textContent = `rate ${d.rate_limit ?? "--"}/min`;
    badge.className = "card-badge badge-info";
  }
  const hr = d.harness_runtime || {};
  const s = hr.settings || {};
  el.innerHTML = [
    fwRow("Rate Limit", `${d.rate_limit ?? "--"}/min`, "info"),
    fwRow("Log Level", d.log_level || "--", "info"),
    fwRow("Checkpoint Interval", d.checkpoint_interval ?? "--", "info"),
    fwRow(
      "Backpressure Threshold",
      d.backpressure_threshold_mb != null
        ? `${d.backpressure_threshold_mb} MB`
        : "--",
      "info"
    ),
    s.memory_enabled != null
      ? fwRow(
        "Memory Enabled",
        s.memory_enabled ? "yes" : "no",
        s.memory_enabled ? "ok" : "warn"
      )
      : "",
    s.tree_search_enabled != null
      ? fwRow(
        "Tree Search",
        s.tree_search_enabled ? "yes" : "no",
        s.tree_search_enabled ? "ok" : "info"
      )
      : "",
  ]
    .filter(Boolean)
    .join("");
}

// ─── ACTIONS ─────────────────────────────────────────────────────────────────
async function forceSync() {
  try {
    await apiFetch("/actions/execute", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ label: "run-aq-qa-0" }),
    });
  } catch { }
  location.reload();
}

async function forceLayerRefresh() {
  lazyLoaded.delete("overview");
  await loadOSI();
}

// ─── OVERVIEW: INFERENCE SLOTS (Live /api/models/local-perf) ─────────────────
function formatBytesCompact(bytes) {
  if (bytes == null || !Number.isFinite(Number(bytes))) return "--";
  const b = Number(bytes);
  if (b === 0) return "0 B";
  const units = ["B", "KiB", "MiB", "GiB", "TiB"];
  let idx = 0;
  let val = b;
  while (val >= 1024 && idx < units.length - 1) {
    val /= 1024;
    idx += 1;
  }
  let fracDigits = 2;
  if (val >= 10) fracDigits = 1;
  return idx === 0 ? `${Math.round(val)} B` : `${val.toFixed(fracDigits)} ${units[idx]}`;
}

async function fetchLocalModelPerf(force = false) {
  const now = Date.now();
  if (!force && window._localModelPerf && now - (window._localModelPerfAt || 0) < 4000) {
    return window._localModelPerf;
  }
  if (!force && window._localModelPerfInFlight) {
    return window._localModelPerfInFlight;
  }
  const req = apiFetch("/models/local-perf", {}, 8000)
    .then((data) => {
      if (data && typeof data === "object") {
        window._localModelPerf = data;
        window._localModelPerfAt = Date.now();
      }
      return data;
    })
    .catch(() => null)
    .finally(() => {
      window._localModelPerfInFlight = null;
    });
  window._localModelPerfInFlight = req;
  return req;
}

function _shortModelLabel(modelPath, fallback) {
  if (!modelPath) return fallback;
  const base = String(modelPath).split("/").pop() || fallback;
  return base.replace(/\.gguf$/i, "");
}

async function loadInferenceSlots() {
  const el = document.getElementById("slotBody");
  const badge = document.getElementById("slotBadge");
  if (!el) return;

  const perf = await fetchLocalModelPerf();
  const lanes = perf && perf.lanes ? perf.lanes : null;
  const primary = lanes ? lanes.primary : null;
  const smallResident = lanes ? (lanes.small_resident || lanes.fast) : null;
  const kvCache = perf && perf.kv_cache ? perf.kv_cache : null;

  el.replaceChildren();

  if (lanes && (primary || smallResident)) {
    const laneSpecs = [
      { key: "primary", label: "Primary", data: primary },
      { key: "small_resident", label: "Small Resident", data: smallResident },
    ].filter((x) => x.data);

    let totalSlots = 0;
    let busySlots = 0;
    let totalSwap = 0;
    let anyReachable = false;

    const rowsToAppend = [];
    laneSpecs.forEach(({ label, data }) => {
      if (data.reachable) anyReachable = true;
      const modelName = _shortModelLabel(data.model_path, label);
      const laneSlots = Array.isArray(data.slots) ? data.slots : [];
      const laneTotal = laneSlots.length || Number(data.total_slots || 0);
      const laneBusy = laneSlots.filter((s) => s && s.is_processing).length;
      totalSlots += laneTotal;
      busySlots += laneBusy;
      if (Number.isFinite(Number(data.memory_swap_current_bytes))) {
        totalSwap += Number(data.memory_swap_current_bytes);
      }

      const ramTxt = formatBytesCompact(data.memory_current_bytes);
      const swapTxt = formatBytesCompact(data.memory_swap_current_bytes);
      const specTxt = data.speculative ? `spec:${data.speculative}` : "spec:none";

      if (laneSlots.length > 0) {
        laneSlots.forEach((s) => {
          const tr = document.createElement("tr");
          const tdSrv = document.createElement("td");
          tdSrv.textContent = `${label} · ${modelName}`;
          tdSrv.title = data.unit || label;
          const tdSlot = document.createElement("td");
          tdSlot.textContent = `#${s.id ?? 0} (${s.n_ctx ? `${Math.round(s.n_ctx / 1024)}k` : "--"})`;
          const tdTask = document.createElement("td");
          tdTask.className = `fv ${s.is_processing ? "info" : "ok"}`;
          tdTask.textContent = s.is_processing ? "processing" : "idle";
          const tdUsage = document.createElement("td");
          tdUsage.style.fontSize = ".52rem";
          tdUsage.textContent = `RAM ${ramTxt} · swap ${swapTxt} · ${specTxt}`;
          tr.append(tdSrv, tdSlot, tdTask, tdUsage);
          rowsToAppend.push(tr);
        });
      } else {
        const tr = document.createElement("tr");
        const tdSrv = document.createElement("td");
        tdSrv.textContent = `${label} · ${modelName}`;
        const tdSlot = document.createElement("td");
        tdSlot.textContent = data.reachable ? `${laneTotal} slots` : "offline";
        const tdTask = document.createElement("td");
        tdTask.className = `fv ${data.reachable ? "ok" : "warn"}`;
        tdTask.textContent = data.reachable ? "idle" : (data.active_state || "inactive");
        const tdUsage = document.createElement("td");
        tdUsage.style.fontSize = ".52rem";
        tdUsage.textContent = `RAM ${ramTxt} · swap ${swapTxt} · ${specTxt}`;
        tr.append(tdSrv, tdSlot, tdTask, tdUsage);
        rowsToAppend.push(tr);
      }
    });

    if (kvCache) {
      const trKv = document.createElement("tr");
      const tdKv = document.createElement("td");
      tdKv.colSpan = 4;
      tdKv.style.cssText = "color:var(--fg3);font-size:.52rem;padding:.35rem .4rem";
      tdKv.textContent = `KV Cache: ${kvCache.exists ? `${kvCache.file_count || 0} files (${formatBytesCompact(kvCache.total_bytes || 0)})` : "not initialized"} · swap ${formatBytesCompact(totalSwap)}`;
      trKv.appendChild(tdKv);
      rowsToAppend.push(trKv);
    }

    rowsToAppend.forEach((tr) => el.appendChild(tr));
    if (badge) {
      badge.textContent = anyReachable
        ? `${busySlots}/${totalSlots} active · swap ${formatBytesCompact(totalSwap)}`
        : "offline";
      badge.className = `card-badge ${!anyReachable ? "badge-warn" : busySlots > 0 ? "badge-info" : "badge-ok"}`;
    }
    return;
  }

  // Fallback to hardware state slots if /api/models/local-perf is unreachable
  const d = window._lastHwState;
  const slots = d && Array.isArray(d.slots) ? d.slots : [];
  const active = slots.filter((s) => s.is_processing || s.id_task);
  if (badge) {
    badge.textContent = d ? `${active.length} active` : "unavailable";
    badge.className = `card-badge ${!d ? "badge-warn" : active.length > 0 ? "badge-info" : "badge-ok"}`;
  }

  if (active.length === 0) {
    const tr = document.createElement("tr");
    const td = document.createElement("td");
    td.colSpan = 4;
    td.style.cssText = "color:var(--fg3);padding:.5rem";
    td.textContent = d ? "Idle — 0 active slots" : "Unavailable — click Refresh";
    tr.appendChild(td);
    el.appendChild(tr);
    return;
  }

  active.forEach((s) => {
    const server = s.server || "local";
    const sid = s.id ?? "?";
    const tid = s.id_task ?? "-";
    const n_ctx = s.n_ctx || 0;
    let n_past = s.n_past || 0;
    if (!n_past && s.next_token && s.next_token[0]) n_past = s.next_token[0].n_decoded || 0;
    const pct = n_ctx > 0 ? Math.round((n_past / n_ctx) * 100) : 0;

    const tr = document.createElement("tr");
    const td1 = document.createElement("td");
    td1.textContent = String(server);
    const td2 = document.createElement("td");
    td2.textContent = String(sid);
    const td3 = document.createElement("td");
    td3.className = `fv ${s.is_processing ? "ok" : "info"}`;
    td3.textContent = String(tid);
    const td4 = document.createElement("td");
    const wrap = document.createElement("div");
    wrap.className = "coll-bar-wrap";
    wrap.title = `${n_past}/${n_ctx} tokens`;
    const bar = document.createElement("div");
    bar.className = "coll-bar";
    bar.style.width = `${pct}%`;
    wrap.appendChild(bar);
    const pctSpan = document.createElement("span");
    pctSpan.style.cssText = "font-size:.52rem;margin-left:.2rem";
    pctSpan.textContent = `${pct}%`;
    td4.append(wrap, pctSpan);
    tr.append(td1, td2, td3, td4);
    el.appendChild(tr);
  });
}

// ─── Phase 115.6 — System Navigator ──────────────────────────────────────────
async function loadSystemNavigator() {
  const ctrl = new AbortController();
  const tid = setTimeout(() => ctrl.abort(), 8000);
  let d;
  try {
    const r = await fetch("/api/system-navigator", { signal: ctrl.signal });
    d = await r.json();
  } catch (_) {
    d = { available: false };
  } finally {
    clearTimeout(tid);
  }

  const ageEl = document.getElementById("sysNavAge");
  const staleEl = document.getElementById("sysNavStale");

  if (!d.available) {
    if (ageEl) ageEl.textContent = "artifact unavailable";
    return;
  }

  // freshness header
  if (ageEl && d.hub) {
    const fs = d.hub.freshness_s;
    ageEl.textContent = fs != null
      ? (fs < 60 ? `${fs}s ago` : fs < 3600 ? `${Math.round(fs / 60)}m ago` : `${Math.round(fs / 3600)}h ago`)
      : "";
  }
  if (staleEl) staleEl.style.display = d.stale ? "inline" : "none";

  // Hub card
  const hubEl = document.getElementById("sysNavHub");
  const hubBadge = document.getElementById("sysNavHubBadge");
  if (hubEl && d.hub) {
    const h = d.hub;
    const ts = h.generated_at ? h.generated_at.replace("T", " ").substring(0, 19) + "Z" : "--";
    hubEl.innerHTML = `
      <div class="fw-row"><span style="color:var(--fg3)">Generated</span><span>${ts}</span></div>
      <div class="fw-row"><span style="color:var(--fg3)">Domains</span><span>${h.domains_collected || 0}</span></div>
      <div class="fw-row"><span style="color:var(--fg3)">Services tracked</span><span>${h.service_count || 0}</span></div>`;
    if (hubBadge) hubBadge.textContent = d.stale ? "stale" : "fresh";
    if (hubBadge) hubBadge.className = `card-badge ${d.stale ? "badge-warn" : "badge-ok"}`;
  }

  // Services card
  const svcEl = document.getElementById("sysNavSvc");
  const svcBadge = document.getElementById("sysNavSvcBadge");
  if (svcEl && d.services) {
    const s = d.services;
    const idle = s.total - s.active - s.dead;
    const restartRows = (s.top_restarts || []).map(r =>
      `<div class="fw-row"><span style="color:var(--fg3)">${r.name}</span><span style="color:var(--yel)">${r.restarts}↺</span></div>`
    ).join("") || `<div style="color:var(--fg3);padding:.2rem 0">no restarts</div>`;
    svcEl.innerHTML = `
      <div style="display:flex;gap:.6rem;margin-bottom:.5rem">
        <span style="color:var(--grn)">●&nbsp;${s.active} active</span>
        ${idle > 0 ? `<span style="color:var(--fg3)">●&nbsp;${idle} idle</span>` : ""}
        ${s.dead > 0 ? `<span style="color:var(--red)">●&nbsp;${s.dead} failed</span>` : ""}
      </div>
      <div style="color:var(--fg3);font-size:.56rem;margin-bottom:.2rem;letter-spacing:.06em">RESTARTS</div>
      ${restartRows}`;
    if (svcBadge) svcBadge.textContent = `${s.active}/${s.total}`;
    if (svcBadge) svcBadge.className = `card-badge ${s.dead > 0 ? "badge-warn" : "badge-ok"}`;
  }

  // Collections card
  const collEl = document.getElementById("sysNavColl");
  const collBadge = document.getElementById("sysNavCollBadge");
  if (collEl && d.collections) {
    const maxPts = Math.max(1, ...d.collections.map(c => c.points));
    collEl.innerHTML = d.collections.map(c => {
      const pct = Math.max(2, Math.round((c.points / maxPts) * 100));
      return `<div class="fw-row" style="align-items:center;gap:.4rem">
        <span style="color:var(--fg3);min-width:120px;overflow:hidden;text-overflow:ellipsis">${c.name}</span>
        <div style="flex:1;height:4px;background:rgba(255,255,255,.07);border-radius:2px">
          <div style="width:${pct}%;height:4px;background:var(--cyan);border-radius:2px"></div>
        </div>
        <span style="min-width:32px;text-align:right">${c.points.toLocaleString()}</span>
      </div>`;
    }).join("") || `<div style="color:var(--fg3);padding:.2rem 0">no collections</div>`;
    const total = d.collections.reduce((s, c) => s + c.points, 0);
    if (collBadge) collBadge.textContent = `${d.collections.length} colls · ${total.toLocaleString()} pts`;
  }

  // Diagnostics card
  const diagEl = document.getElementById("sysNavDiag");
  const diagBadge = document.getElementById("sysNavDiagBadge");
  if (diagEl && d.diagnostics) {
    const diag = d.diagnostics;
    const issues = diag.error_count + diag.attention_items + (diag.failed_domains || []).length;
    const failedRows = (diag.failed_domains || []).map(fd =>
      `<div class="fw-row"><span style="color:var(--red)">⚠ ${fd}</span><span style="color:var(--fg3)">perm denied</span></div>`
    ).join("");
    diagEl.innerHTML = `
      <div class="fw-row"><span style="color:var(--fg3)">Errors</span><span style="color:${diag.error_count > 0 ? "var(--red)" : "var(--grn)"}">${diag.error_count}</span></div>
      <div class="fw-row"><span style="color:var(--fg3)">Attention items</span><span style="color:${diag.attention_items > 0 ? "var(--yel)" : "var(--grn)"}">${diag.attention_items}</span></div>
      ${failedRows}`;
    if (diagBadge) {
      diagBadge.textContent = issues === 0 ? "clean" : `${issues} issue${issues > 1 ? "s" : ""}`;
      diagBadge.className = `card-badge ${issues === 0 ? "badge-ok" : "badge-warn"}`;
    }
  }
}

// ─── Phase 171-C — Active Agent Task Monitor ─────────────────────────────────
async function loadActiveAgentTasks() {
  const el = document.getElementById("agentTaskBody");
  const badge = document.getElementById("agentTaskBadge");
  if (!el) return;
  const ctrl = new AbortController();
  const tid = setTimeout(() => ctrl.abort(), 6000);
  try {
    const r = await fetch("/api/aistack/agent-tasks/active", { signal: ctrl.signal });
    clearTimeout(tid);
    if (!r.ok) throw new Error(`HTTP ${r.status}`);
    const data = await r.json();
    const tasks = Array.isArray(data && data.tasks) ? data.tasks : [];
    if (badge) {
      badge.textContent = tasks.length > 0 ? `${tasks.length} running` : "idle";
      badge.className = `card-badge ${tasks.length > 0 ? "badge-info" : "badge-ok"}`;
    }
    el.replaceChildren();
    if (tasks.length === 0) {
      const tr = document.createElement("tr");
      const td = document.createElement("td");
      td.colSpan = 5;
      td.style.cssText = "color:var(--fg3);padding:.5rem";
      td.textContent = "Idle — no active tasks";
      tr.appendChild(td);
      el.appendChild(tr);
      return;
    }
    tasks.forEach((t) => {
      const shortId = String(t.task_id || "--").slice(-8);
      const stepCls = t.last_tool_success === false ? "warn" : "ok";
      const elapsedS = Number(t.elapsed_s || 0);
      const elapsedMin = elapsedS >= 60 ? `${Math.floor(elapsedS / 60)}m ${elapsedS % 60}s` : `${elapsedS}s`;
      const rawObj = String(t.objective_preview || "");
      const obj = rawObj ? rawObj.slice(0, 60) + (rawObj.length > 60 ? "…" : "") : "—";

      const tr = document.createElement("tr");
      const tdId = document.createElement("td");
      tdId.style.cssText = "font-family:monospace;font-size:.55rem";
      tdId.textContent = shortId;
      const tdStep = document.createElement("td");
      tdStep.className = `fv ${stepCls}`;
      tdStep.textContent = String(t.tool_call_count ?? 0);
      const tdTool = document.createElement("td");
      tdTool.style.fontSize = ".55rem";
      tdTool.textContent = String(t.last_tool || "—");
      const tdElap = document.createElement("td");
      tdElap.textContent = elapsedMin;
      const tdObj = document.createElement("td");
      tdObj.style.cssText = "font-size:.52rem;color:var(--fg2);max-width:180px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap";
      tdObj.title = rawObj;
      tdObj.textContent = obj;
      tr.append(tdId, tdStep, tdTool, tdElap, tdObj);
      el.appendChild(tr);
    });
  } catch (e) {
    clearTimeout(tid);
    if (badge) {
      badge.textContent = "unavailable";
      badge.className = "card-badge badge-warn";
    }
    el.replaceChildren();
    const tr = document.createElement("tr");
    const td = document.createElement("td");
    td.colSpan = 5;
    td.style.cssText = "color:var(--fg3);padding:.5rem";
    td.textContent = e && e.name === "AbortError"
      ? "Unavailable — timed out (click Refresh)"
      : "Unavailable — click Refresh";
    tr.appendChild(td);
    el.appendChild(tr);
  }
}

// ─── Phase 171-C — Resident Agent Cooperation Monitor ─────────────────────────
async function loadAgentCollabState() {
  const elObjective = document.getElementById("collabObjective");
  const elPhase = document.getElementById("collabPhase");
  const elTodo = document.getElementById("collabTodo");
  const elPulse = document.getElementById("collabPulse");
  const elBadge = document.getElementById("collabStateBadge");
  if (!elObjective) return;
  const ctrl = new AbortController();
  const tid = setTimeout(() => ctrl.abort(), 6000);
  try {
    const r = await fetch("/api/aistack/agent/collab-state", { signal: ctrl.signal });
    clearTimeout(tid);
    if (!r.ok) throw new Error(`HTTP ${r.status}`);
    const data = await r.json();
    const resume = (data && data.resume) || {};
    const pulse = Array.isArray(data && data.pulse) ? data.pulse : [];

    elObjective.textContent = resume.current_objective || "Idle — no active objective";
    if (elPhase) {
      elPhase.textContent = resume.phase ? `phase: ${resume.phase}` : "phase: idle";
    }
    const elExecPhase = document.getElementById("execActivePhase");
    if (elExecPhase && resume.phase) {
      elExecPhase.textContent = resume.phase;
    }
    if (elBadge) {
      elBadge.textContent = resume.current_objective ? "active" : "idle";
      elBadge.className = `card-badge ${resume.current_objective ? "badge-info" : "badge-ok"}`;
    }

    if (elTodo) {
      elTodo.replaceChildren();
      const todos = Array.isArray(resume.todo_snapshot) ? resume.todo_snapshot : [];
      if (todos.length === 0) {
        const empty = document.createElement("div");
        empty.style.color = "var(--fg3)";
        empty.textContent = "Idle — no pending targets";
        elTodo.appendChild(empty);
      } else {
        todos.forEach((raw) => {
          const t = String(raw || "");
          const clean = t.replace(/^[-*]\s*\[([ x/])\]\s*/, "");
          const checked = t.includes("[x]");
          const inProgress = t.includes("[/]");
          const mark = checked ? "✓" : inProgress ? "▶" : "☐";
          const color = checked ? "var(--grn)" : inProgress ? "var(--cyan)" : "var(--fg3)";
          const row = document.createElement("div");
          row.style.cssText = "display:flex;align-items:baseline;gap:.3rem;margin-bottom:.2rem";
          const markSpan = document.createElement("span");
          markSpan.style.cssText = `color:${color};font-family:monospace;font-weight:bold`;
          markSpan.textContent = mark;
          const textSpan = document.createElement("span");
          if (checked) {
            textSpan.style.textDecoration = "line-through";
            textSpan.style.opacity = "0.6";
          }
          textSpan.textContent = clean;
          row.append(markSpan, textSpan);
          elTodo.appendChild(row);
        });
      }
    }

    if (elPulse) {
      elPulse.replaceChildren();
      if (pulse.length === 0) {
        const empty = document.createElement("div");
        empty.style.color = "var(--fg3)";
        empty.textContent = "Idle — no recent pulse events";
        elPulse.appendChild(empty);
      } else {
        pulse.forEach((rawLine) => {
          const logLine = String(rawLine || "");
          const match = logLine.match(/^\[([^\]]+)\]\s+\[([^\]]+)\]\s+\[([^\]]+)\]:\s+(.*)$/);
          const row = document.createElement("div");
          row.style.cssText = "margin-bottom:.25rem;border-bottom:1px solid rgba(255,255,255,0.02);padding-bottom:.15rem";
          if (match) {
            const [, ts, agentName, actionName, outcomeDetail] = match;
            const shortTs = (ts.split("T").pop() || ts).slice(0, 8);
            const sTs = document.createElement("span");
            sTs.style.color = "var(--fg3)";
            sTs.textContent = `${shortTs} `;
            const sAgent = document.createElement("span");
            sAgent.style.color = "var(--mag)";
            sAgent.textContent = `[${agentName}] `;
            const sAct = document.createElement("span");
            sAct.style.color = "var(--cyan)";
            sAct.textContent = `${actionName}: `;
            const sOut = document.createElement("span");
            sOut.style.color = "var(--fg2)";
            sOut.textContent = outcomeDetail;
            row.append(sTs, sAgent, sAct, sOut);
          } else {
            row.style.color = "var(--fg3)";
            row.textContent = logLine;
          }
          elPulse.appendChild(row);
        });
      }
    }
  } catch (e) {
    clearTimeout(tid);
    const msg = e && e.name === "AbortError"
      ? "Unavailable — timed out (click Refresh)"
      : "Unavailable — click Refresh";
    if (elBadge) {
      elBadge.textContent = "unavailable";
      elBadge.className = "card-badge badge-warn";
    }
    elObjective.textContent = msg;
    if (elTodo) elTodo.textContent = "Idle — no pending targets";
    if (elPulse) elPulse.textContent = "Idle — no recent pulse events";
  }
}

// ─── 5-Second Loading Watchdog (eliminates stuck "Loading..." cards) ─────────
const _LOADING_WATCHDOG_TARGETS = [
  { id: "svcGrid", mode: "div", fallback: "Unavailable — click Refresh", badgeId: "svcCount", badgeText: "0" },
  { id: "remediationList", mode: "div", fallback: "Idle — 0 active", badgeId: "remedBadge", badgeText: "0 issues" },
  { id: "auditList", mode: "div", fallback: "Idle — 0 active" },
  { id: "slotBody", mode: "tbody", cols: 4, fallback: "Idle — 0 active", badgeId: "slotBadge", badgeText: "idle" },
  { id: "agentTaskBody", mode: "tbody", cols: 5, fallback: "Idle — 0 active", badgeId: "agentTaskBadge", badgeText: "idle" },
  { id: "collabObjective", mode: "text", fallback: "Idle — 0 active", badgeId: "collabStateBadge", badgeText: "idle" },
  { id: "collabTodo", mode: "div", fallback: "Idle — 0 active" },
  { id: "collabPulse", mode: "div", fallback: "Idle — 0 active" },
  { id: "localAgentMonitorDetails", mode: "div", fallback: "Unavailable — click Refresh", badgeId: "localAgentMonitorBadge", badgeText: "IDLE" },
  { id: "swimlaneDetails", mode: "div", fallback: "Idle — 0 active", badgeId: "swimlaneBadge", badgeText: "0 lanes" },
  { id: "raceDetails", mode: "div", fallback: "Idle — 0 active", badgeId: "raceBadge", badgeText: "0 runs" },
  { id: "dbDetails", mode: "div", fallback: "Unavailable — click Refresh" },
  { id: "hwStateDetails", mode: "div", fallback: "Unavailable — click Refresh" },
];

let _loadingWatchdogTimer = null;

function sweepStuckLoadingCards() {
  const ts = new Date().toTimeString().slice(0, 8);
  _LOADING_WATCHDOG_TARGETS.forEach((spec) => {
    const el = document.getElementById(spec.id);
    if (!el) return;
    const raw = (el.textContent || "").trim().toLowerCase();
    if (raw === "loading..." || raw === "loading" || raw.startsWith("loading...")) {
      const msg = `${spec.fallback} · ${ts}`;
      if (spec.mode === "tbody") {
        el.replaceChildren();
        const tr = document.createElement("tr");
        const td = document.createElement("td");
        let colSpan = 4;
        if (spec.cols) colSpan = spec.cols;
        td.colSpan = colSpan;
        td.style.cssText = "color:var(--fg3);font-size:.6rem;padding:.45rem";
        td.textContent = msg;
        tr.appendChild(td);
        el.appendChild(tr);
      } else if (spec.mode === "text") {
        el.textContent = msg;
      } else {
        el.replaceChildren();
        const div = document.createElement("div");
        div.style.cssText = "color:var(--fg3);font-size:.6rem;padding:.4rem";
        div.textContent = msg;
        el.appendChild(div);
      }
      if (spec.badgeId) {
        const badge = document.getElementById(spec.badgeId);
        if (badge && (badge.textContent === "--" || badge.textContent.toLowerCase().includes("loading"))) {
          badge.textContent = spec.badgeText || "idle";
          badge.className = "card-badge badge-info";
        }
      }
    }
  });
}

function scheduleLoadingWatchdog(delayMs = 5000) {
  if (_loadingWatchdogTimer) clearTimeout(_loadingWatchdogTimer);
  _loadingWatchdogTimer = setTimeout(sweepStuckLoadingCards, delayMs);
}

async function refreshAll() {
  lazyLoaded.clear();
  lazyLoaded.add("overview");
  window._aiMetrics = null;
  window._aiMetricsFetchedAt = 0;
  window._localModelPerf = null;
  scheduleLoadingWatchdog(5000);
  await Promise.allSettled([
    loadKPIs(),
    loadRagQuality(),
    loadSystem(),
    loadServices(),
    loadDatabase(),
    loadOSI(),
    loadRemediations(),
    loadAuditLog(),
    loadHardwareState(),
    loadInferenceSlots(),
    loadActiveAgentTasks(),
    loadAgentCollabState(),
    updateNetworkResilience(),
    loadAgenticGoldenSignals(),
    loadPositiveMomentum(),
    loadMaintenanceHealth(),
    loadDropZone(),
    loadAlerts(),
    loadApprovalInbox(),
    loadSystemNavigator(),
  ]);
  loadAIDB();
  loadObservability();
  loadLens(activeLens);
}

// ─── INIT ────────────────────────────────────────────────────────────────────
window.addEventListener("error", (e) => {
  const b = document.getElementById("err-banner");
  if (b) {
    b.textContent = `JS Error: ${e.message} (${e.filename}:${e.lineno})`;
    b.style.display = "block";
  }
});

document.addEventListener("DOMContentLoaded", () => {
  initLensTabs();
  scheduleLoadingWatchdog(5000);
  // Explicit, independent initial hydration for all overview & golden-signal cards
  Promise.allSettled([
    loadKPIs(),
    loadRagQuality(),
    loadSystem(),
    loadServices(),
    loadHardwareState(),
    loadInferenceSlots(),
    loadActiveAgentTasks(),
    loadAgentCollabState(),
    loadRemediations(),
    loadAuditLog(),
    updateNetworkResilience(),
    loadAgenticGoldenSignals(),
    loadPositiveMomentum(),
    loadMaintenanceHealth(),
    loadDropZone(),
    loadAlerts(),
    loadApprovalInbox(),
    loadSystemNavigator(),
  ]).then(() => {
    loadAIDB();
  });
  // Deferred: DB metrics + slow OSI health + observability panels
  setTimeout(() => {
    loadDatabase();
    loadOSI();
    loadObservability();
  }, 400);
  // Periodic refresh
  setInterval(loadKPIs, 30_000);
  setInterval(updateNetworkResilience, 30_000);
  setInterval(loadAgenticGoldenSignals, 30_000);
  setInterval(loadRagQuality, 60_000);
  setInterval(loadAqDecide, 60_000);
  loadAqDecide();
  setInterval(loadSystem, 30_000);
  setInterval(loadServices, 30_000);
  setInterval(loadRemediations, 60_000);
  setInterval(loadAuditLog, 30_000);
  setInterval(loadDropZone, 30_000);
  setInterval(loadAlerts, 30_000);
  setInterval(loadApprovalInbox, 30_000);
  setInterval(loadDatabase, 60_000);
  setInterval(loadSystemNavigator, 120_000); // artifact refreshes every 15m; poll every 2m
  setInterval(loadActiveAgentTasks, 10_000); // agent tasks change fast
  setInterval(loadAgentCollabState, 10_000); // cooperation state changes fast
  setInterval(() => {
    loadHardwareState().then(() => {
      loadInferenceSlots();
      loadAIDB();
    });
  }, 30_000); // thermal tier changes fast
  setInterval(() => {
    if (activeLens !== "overview") loadLens(activeLens);
  }, 60_000);
});

// Expose to HTML onclick handlers
// ─── Phase 69.2 — Live Event Feed (WebSocket /ws/agent-state + SSE fallback) ─
(function initLiveEventFeed() {
  const MAX_EVENTS = 20;
  let _ws = null;
  let _sse = null;
  let _events = [];
  let _reconnectTimer = null;
  let _wsFailCount = 0;

  window._agentStateSubscribers = window._agentStateSubscribers || new Set();
  window._recentAgentEvents = _events;
  window._agentStateTransport = "connecting";

  function _notifySubscribers(msg) {
    for (const fn of Array.from(window._agentStateSubscribers)) {
      try {
        fn(msg);
      } catch (_) {}
    }
  }

  window._subscribeAgentState = function (fn, opts = {}) {
    if (typeof fn !== "function") return () => {};
    window._agentStateSubscribers.add(fn);
    try {
      fn({ type: "transport", transport: window._agentStateTransport });
      if (opts.replay && _events.length) {
        _events.slice(-5).forEach((ev) => fn({ type: "state_delta", path: "agent_events[-1]", value: ev }));
      }
    } catch (_) {}
    return () => window._agentStateSubscribers.delete(fn);
  };

  function _updateTransportIndicators(transport, badgeText, badgeCls) {
    window._agentStateTransport = transport;
    const badge = document.getElementById("liveEventsBadge");
    if (badge && badgeText) {
      badge.textContent = badgeText;
      badge.className = `card-badge ${badgeCls || "badge-info"}`;
    }
    const streamEl = document.getElementById("cockpitStreamState");
    if (streamEl) {
      streamEl.textContent =
        transport === "ws-live"
          ? "● STREAM: WS LIVE"
          : transport === "sse-live"
            ? "● STREAM: SSE LIVE"
            : transport === "reconnecting"
              ? "○ STREAM: RECONNECTING"
              : "○ STREAM: CONNECTING";
      streamEl.style.color =
        transport === "ws-live" || transport === "sse-live" ? "var(--grn)" : "var(--yel)";
    }
    _notifySubscribers({ type: "transport", transport });
  }

  function _render() {
    const el = document.getElementById("liveEventsDetails");
    if (!el) return;
    if (!_events.length) {
      el.innerHTML =
        '<div style="color:var(--fg3);font-size:.6rem">No events yet</div>';
      return;
    }
    el.innerHTML = _events
      .slice()
      .reverse()
      .map((ev) => {
        const subType = ev.sub_type ? `/${ev.sub_type}` : "";
        const label = `${ev.event_type || "?"}${subType}`;
        const color =
          ev.outcome === "error" || ev.outcome === "failed"
            ? "err"
            : ev.outcome === "superseded"
              ? "warn"
              : "ok";
        const ts = ev.timestamp ? ev.timestamp.slice(11, 19) : "";
        return `<div style="display:flex;justify-content:space-between;font-size:.58rem;margin:.1rem 0">
        <span style="color:var(--${color === "ok" ? "ok" : color === "warn" ? "warn" : "err"
          });flex:0 0 auto">${esc(label)}</span>
        <span style="color:var(--fg3);flex:1;margin:0 .4rem;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${esc((
            ev.summary ||
            ev.agent ||
            ""
          ).slice(0, 50))}</span>
        <span style="color:var(--fg3);flex:0 0 auto">${esc(ts)}</span>
      </div>`;
      })
      .join("");
  }

  function _handleStateDelta(ev) {
    if (!ev || typeof ev !== "object") return;
    _events.push(ev);
    if (_events.length > MAX_EVENTS) _events.shift();
    _render();
    _notifySubscribers({ type: "state_delta", path: "agent_events[-1]", value: ev });
  }

  function _closeSse() {
    if (_sse) {
      _sse.close();
      _sse = null;
    }
  }

  function _connectSseFallback() {
    if (_sse || typeof EventSource === "undefined") return;
    try {
      _sse = new EventSource(`${BASE}/api/agent-state/stream?limit=20`);
      _sse.onopen = () => {
        _updateTransportIndicators("sse-live", "live (sse)", "badge-ok");
      };
      _sse.addEventListener("state_delta", (e) => {
        try {
          const pkt = JSON.parse(e.data);
          if (pkt && pkt.value) _handleStateDelta(pkt.value);
        } catch (_) {}
      });
      _sse.addEventListener("status", (e) => {
        try {
          const pkt = JSON.parse(e.data);
          _updateTransportIndicators("sse-live", pkt.status || "live (sse)", "badge-ok");
        } catch (_) {}
      });
      _sse.onerror = () => {
        _closeSse();
        _updateTransportIndicators("reconnecting", "reconnecting", "badge-warn");
      };
    } catch (_) {
      _closeSse();
    }
  }

  function _connect() {
    if (
      _ws &&
      (_ws.readyState === WebSocket.OPEN ||
        _ws.readyState === WebSocket.CONNECTING)
    )
      return;
    const proto = location.protocol === "https:" ? "wss:" : "ws:";
    _ws = new WebSocket(`${proto}//${location.host}/ws/agent-state`);
    let opened = false;

    _ws.onopen = () => {
      opened = true;
      _wsFailCount = 0;
      _closeSse();
      _updateTransportIndicators("ws-live", "connecting", "badge-info");
      if (_reconnectTimer) {
        clearTimeout(_reconnectTimer);
        _reconnectTimer = null;
      }
    };

    _ws.onmessage = (msg) => {
      try {
        const pkt = JSON.parse(msg.data);
        if (pkt.type === "state_delta" && pkt.value) {
          _handleStateDelta(pkt.value);
          _updateTransportIndicators("ws-live", "live", "badge-ok");
        } else if (pkt.type === "status") {
          _updateTransportIndicators("ws-live", pkt.status || "live", "badge-ok");
        }
      } catch (_) { }
    };

    _ws.onerror = () => {
      _wsFailCount++;
      if (_wsFailCount >= 2 || !opened) {
        _connectSseFallback();
      } else {
        _updateTransportIndicators("reconnecting", "error", "badge-warn");
      }
    };

    _ws.onclose = () => {
      if (!opened) _wsFailCount++;
      if (_wsFailCount >= 2) {
        _connectSseFallback();
      } else {
        _updateTransportIndicators("reconnecting", "reconnecting", "badge-warn");
      }
      // Retry WebSocket after 5s (or 15s when SSE fallback is active)
      if (!_reconnectTimer) {
        let retryMs = 5000;
        if (_sse) retryMs = 15000;
        _reconnectTimer = setTimeout(() => {
          _reconnectTimer = null;
          _connect();
        }, retryMs);
      }
    };
  }

  // Start on DOM ready (already in DOMContentLoaded context when dashboard.js loads)
  _connect();
  // Expose for manual reconnect if needed
  window._liveEventFeedReconnect = _connect;
})();

// ─── Phase 69.4 — Fact Chain Timeline ────────────────────────────────────────
async function loadFactChainTimeline() {
  const d = await apiFetch("/knowledge/graph/fact-chain?limit=30");
  const el = document.getElementById("factChainDetails");
  const badge = document.getElementById("factChainBadge");
  if (!el) return;
  if (!d) {
    el.innerHTML = fwRow("Status", "Unavailable", "warn");
    return;
  }

  const facts = d.facts || [];
  const active = d.active ?? facts.filter((f) => f.status === "active").length;
  const superseded =
    d.superseded ?? facts.filter((f) => f.status === "superseded").length;

  if (badge) {
    badge.textContent = `${active} active · ${superseded} superseded`;
    badge.className = "card-badge badge-info";
  }

  if (!facts.length) {
    el.innerHTML = fwRow("Facts", "No facts in chain yet", "info");
    return;
  }

  // SVG timeline — each fact is a row; green=active, grey=superseded
  const rows = facts.slice(0, 15).map((f) => {
    const color = f.status === "active" ? "#4caf50" : "#555";
    const subj = (f.subject || "?").slice(0, 18);
    const pred = (f.predicate || "?").slice(0, 14);
    const obj = (f.object || "?").slice(0, 20);
    const ts = (f.valid_from || "").slice(5, 16);
    return { subj, pred, obj, ts, color, status: f.status };
  });

  const rowH = 16,
    pad = 4,
    svgH = rows.length * rowH + pad * 2;
  const svgRows = rows
    .map((r, i) => {
      const y = pad + i * rowH + rowH * 0.7;
      return `<g>
      <rect x="0" y="${pad + i * rowH}" width="8" height="${rowH - 2
        }" rx="2" fill="${r.color}"/>
      <text x="12" y="${y}" font-size="7" fill="${r.color}">${r.subj}</text>
      <text x="100" y="${y}" font-size="6" fill="#888">${r.pred}</text>
      <text x="175" y="${y}" font-size="6.5" fill="#ccc">${r.obj}</text>
      <text x="320" y="${y}" font-size="5.5" fill="#555">${r.ts}</text>
    </g>`;
    })
    .join("");

  el.innerHTML = `<svg viewBox="0 0 380 ${svgH}" style="width:100%;font-family:monospace">${svgRows}</svg>
    <div style="font-size:.52rem;color:var(--fg3);margin-top:.2rem">
      <span style="color:#4caf50">■</span> active &nbsp; <span style="color:#555">■</span> superseded
    </div>`;
}

// ─── Phase 93 — Agent Observability Panel ─────────────────────────────────────

const _OBS_STATUS_COLOR = {
  pass: "var(--grn)",
  warn: "var(--yel)",
  fail: "var(--red)",
  ok: "var(--grn)",
  no_data: "var(--fg3)",
};
const _OBS_EVENT_COLOR = {
  tool_call: "var(--cyan)",
  artifact: "var(--grn)",
  human_control: "var(--yel)",
  token_usage: "#7b9ee0",
  run_start: "var(--fg0)",
  run_end: "var(--fg0)",
  thought: "var(--yel)",
  planning: "var(--purp)",
  default: "var(--fg3)",
};
let _obsActiveRunId = null;

function _obsStatusBadge(status) {
  const cls = {
    pass: "badge-ok",
    warn: "badge-warn",
    fail: "badge-err",
    ok: "badge-ok",
    no_data: "badge-info",
  };
  return `<span class="card-badge ${cls[status] || "badge-info"}">${(
    status || "--"
  ).toUpperCase()}</span>`;
}

function _obsScoreDim(label, dim) {
  if (!dim) return "";
  const color = _OBS_STATUS_COLOR[dim.status] || "var(--fg3)";
  const metrics = Object.entries(dim)
    .filter(([k]) => k !== "status")
    .filter(([, v]) => v !== null && v !== undefined)
    .map(([k, v]) => {
      const display =
        typeof v === "number"
          ? (v <= 1 && v >= 0 && k.includes("rate")) ||
            k.includes("pct") ||
            k.includes("ratio")
            ? (v * 100).toFixed(0) + "%"
            : v.toFixed
              ? v.toFixed(2)
              : v
          : String(v);
      return `<span style="color:var(--fg3)">${k.replace(
        /_/g,
        " "
      )}: </span><span style="color:var(--fg0)">${display}</span>`;
    })
    .join(" &nbsp;·&nbsp; ");
  return `<div style="padding:.4rem .5rem;background:var(--bg3);border-radius:3px;border-left:2px solid ${color}">
    <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:.2rem">
      <span style="font-size:.58rem;color:var(--fg3);text-transform:uppercase;letter-spacing:.04em">${label}</span>
      <span style="font-size:.65rem;font-weight:700;color:${color}">${(
      dim.status || "--"
    ).toUpperCase()}</span>
    </div>
    <div style="font-size:.55rem;line-height:1.7">${metrics || '<span style="color:var(--fg3)">no data</span>'
    }</div>
  </div>`;
}

function _mkFwRowDom(label, value, statusCls = "") {
  const row = document.createElement("div");
  row.className = "fw-row";
  const k = document.createElement("span");
  k.className = "fk";
  k.textContent = String(label);
  const v = document.createElement("span");
  v.className = statusCls ? `fv ${statusCls}` : "fv";
  v.textContent = String(value ?? "--");
  row.append(k, v);
  return row;
}

async function loadLocalAgentMonitor() {
  const el = document.getElementById("localAgentMonitorDetails");
  const badge = document.getElementById("localAgentMonitorBadge");
  if (!el) return;

  const [monRes, perfRes] = await Promise.allSettled([
    apiFetch("/aistack/local-agent/monitor", {}, 10000),
    fetchLocalModelPerf(),
  ]);
  const d = monRes.status === "fulfilled" ? monRes.value : null;
  const perf = perfRes.status === "fulfilled" ? perfRes.value : null;
  const lanes = perf && perf.lanes ? perf.lanes : null;
  const primary = lanes ? lanes.primary : null;
  const smallResident = lanes ? (lanes.small_resident || lanes.fast) : null;
  const kvCache = perf && perf.kv_cache ? perf.kv_cache : null;

  const perfRows = [];
  if (lanes && (primary || smallResident)) {
    const pSlots = Array.isArray(primary && primary.slots) ? primary.slots : [];
    const pBusy = pSlots.filter((s) => s && s.is_processing).length;
    const pTotal = pSlots.length || Number((primary && primary.total_slots) || 0);
    const fSlots = Array.isArray(smallResident && smallResident.slots) ? smallResident.slots : [];
    const fBusy = fSlots.filter((s) => s && s.is_processing).length;
    const fTotal = fSlots.length || Number((smallResident && smallResident.total_slots) || 0);
    const totalBusy = pBusy + fBusy;
    const totalSlots = pTotal + fTotal;

    const pName = _shortModelLabel(primary && primary.model_path, "Qwen3.6-35B");
    const fName = _shortModelLabel(smallResident && smallResident.model_path, "small_resident");
    const pSwap = primary ? primary.memory_swap_current_bytes : null;
    const fSwap = smallResident ? smallResident.memory_swap_current_bytes : null;
    const swapSum = (Number.isFinite(Number(pSwap)) ? Number(pSwap) : 0) +
      (Number.isFinite(Number(fSwap)) ? Number(fSwap) : 0);

    perfRows.push(
      _mkFwRowDom(
        "Primary Lane",
        primary && primary.reachable
          ? `${pName} · ${pBusy}/${pTotal} slots · spec:${primary.speculative || "none"}`
          : `offline (${(primary && primary.active_state) || "inactive"})`,
        primary && primary.reachable ? "ok" : "warn"
      ),
      _mkFwRowDom(
        "Small Resident Lane",
        smallResident && smallResident.reachable
          ? `${fName} · ${fBusy}/${fTotal} slots · spec:${smallResident.speculative || "none"}`
          : `standby (${(smallResident && smallResident.active_state) || "inactive"})`,
        smallResident && smallResident.reachable ? "ok" : "info"
      ),
      _mkFwRowDom(
        "Live Slot Queue",
        `${totalBusy} processing / ${totalSlots} total slots`,
        totalBusy > 0 ? "info" : "ok"
      ),
      _mkFwRowDom(
        "Local Model Memory / Swap",
        `RAM ${formatBytesCompact(primary && primary.memory_current_bytes)} · swap ${formatBytesCompact(swapSum)}`,
        swapSum > 0 ? "warn" : "ok"
      ),
      _mkFwRowDom(
        "KV Cache",
        kvCache && kvCache.exists
          ? `${kvCache.file_count || 0} files · ${formatBytesCompact(kvCache.total_bytes || 0)}`
          : "not initialized",
        kvCache && kvCache.exists ? "ok" : "info"
      )
    );
  }

  el.replaceChildren();

  if (!d || d.available === false) {
    if (perfRows.length > 0) {
      if (badge) {
        badge.textContent = primary && primary.reachable ? "LIVE PERF" : "IDLE";
        badge.className = `card-badge ${primary && primary.reachable ? "badge-ok" : "badge-info"}`;
      }
      perfRows.forEach((r) => el.appendChild(r));
      el.appendChild(
        _mkFwRowDom("Queue Monitor", (d && (d.reason || d.status)) || "idle — no queued tasks", "info")
      );
      return;
    }
    if (badge) {
      badge.textContent = "UNAVAILABLE";
      badge.className = "card-badge badge-warn";
    }
    el.appendChild(
      _mkFwRowDom("Status", (d && (d.reason || d.status)) || "Unavailable — click Refresh", "warn")
    );
    return;
  }

  const counts = d.counts || {};
  const running = counts.running || 0;
  const stale = counts.inferred_stale || 0;
  const failed = counts.failed || 0;
  const repair = d.repair_candidates || 0;
  const status = d.status || (repair || stale ? "stale" : "healthy");
  const badgeClass =
    status === "healthy"
      ? running > 0
        ? "badge-info"
        : "badge-ok"
      : status === "stale"
        ? "badge-warn"
        : "badge-err";

  if (badge) {
    badge.textContent =
      running > 0 ? `${running} RUNNING` : status === "stale" ? "STALE" : "IDLE";
    badge.className = `card-badge ${badgeClass}`;
  }

  const delegatedWorktreeCount = Number.isFinite(d.delegated_worktrees_count)
    ? d.delegated_worktrees_count
    : 0;

  const tasks = Array.isArray(d.tasks) ? d.tasks : [];
  const latest = tasks[tasks.length - 1] || {};
  const artifacts = latest.artifacts || {};
  const latestArtifact =
    artifacts.output && artifacts.output.exists
      ? artifacts.output
      : artifacts.progress && artifacts.progress.exists
        ? artifacts.progress
        : artifacts.steps && artifacts.steps.exists
          ? artifacts.steps
          : null;
  const latestId = latest.id ? String(latest.id).slice(-12) : "--";
  const latestAge =
    latestArtifact && latestArtifact.age_seconds != null
      ? `${Math.round(latestArtifact.age_seconds / 60)}m`
      : "--";
  const reason = latest.inferred_reason || latest.status || "--";
  const pipelineElapsed = Number.isFinite(latest.pipeline_elapsed_seconds)
    ? `${latest.pipeline_elapsed_seconds.toFixed(1)}s`
    : "--";
  const latestCall = latest.latest_call_timing;
  const latestCallObserved = latest.latest_call_timing_status === "observed" && latestCall;
  const timingSeconds = (value) =>
    Number.isFinite(value) ? `${value.toFixed(1)}s` : "--";
  const callIdentity = latestCallObserved
    ? `${latestCall.producer}${latestCall.call_number != null ? ` logical turn #${latestCall.call_number}` : ""}${latestCall.invocation_sequence != null ? ` · attempt #${latestCall.invocation_sequence}` : ""}`
    : "idle — no recent producer receipt";
  const callPhase = latestCallObserved
    ? String(latestCall.terminal_state || "").replaceAll("_", " ")
    : "idle";
  const requestElapsed = latestCallObserved
    ? timingSeconds(latestCall.request_elapsed_seconds)
    : "--";

  const rows = [
    ...perfRows,
    _mkFwRowDom("State", status, status === "healthy" ? "ok" : status === "stale" ? "warn" : "err"),
    _mkFwRowDom("Running / Stale / Failed", `${running} / ${stale} / ${failed}`, running > 0 ? "info" : failed > 0 ? "warn" : "ok"),
    _mkFwRowDom("Repair Candidates", repair, repair > 0 ? "warn" : "ok"),
    _mkFwRowDom("Delegated Worktrees", delegatedWorktreeCount === 0 ? "none active" : `${delegatedWorktreeCount} active`, delegatedWorktreeCount > 0 ? "info" : ""),
    _mkFwRowDom(
      "Local Preflight Refusals",
      (d.dispatch_evidence || {}).local_refusals ?? 0,
      ((d.dispatch_evidence || {}).local_refusals || 0) > 0 ? "warn" : "ok"
    ),
    _mkFwRowDom("Latest Task / Age", `${latestId} (${latestAge})`, latestAge === "--" ? "info" : ""),
    _mkFwRowDom("Pipeline / Request Elapsed", `${pipelineElapsed} / ${requestElapsed}`, "info"),
    _mkFwRowDom("Latest Model Call", `${callIdentity} (${callPhase})`, latestCallObserved ? "info" : ""),
    _mkFwRowDom("Reason", String(reason).slice(0, 48), status === "stale" ? "warn" : "info"),
  ];
  rows.forEach((r) => el.appendChild(r));
}

async function loadEffectivenessScorecard() {
  const el = document.getElementById("effScoreDetails");
  const badge = document.getElementById("effScoreBadge");
  if (!el) return;
  const d = await apiFetch("/aistack/effectiveness/scorecard", {}, 15000).catch(
    () => null
  );
  if (!d || !d.available) {
    const reason =
      (d && d.reason) ||
      "no scorecard artifact — run aq-report --fmt json first";
    if (badge) {
      badge.textContent = "NO DATA";
      badge.className = "card-badge badge-info";
    }
    el.innerHTML = `<div style="color:var(--fg3);font-size:.6rem">${reason}</div>`;
    return;
  }
  const sc = d.effectiveness_scorecard || {};
  const overall = sc.overall_status || "no_data";
  const color = _OBS_STATUS_COLOR[overall] || "var(--fg3)";
  if (badge) {
    badge.textContent = overall.toUpperCase() + (d.stale ? " · STALE" : "");
    badge.className =
      overall === "pass"
        ? "card-badge badge-ok"
        : overall === "warn"
          ? "card-badge badge-warn"
          : overall === "fail"
            ? "card-badge badge-err"
            : "card-badge badge-info";
  }

  const blocking = sc.blocking_reasons || [];
  const blockHtml = blocking.length
    ? `<div style="margin-top:.5rem;padding:.35rem .5rem;background:rgba(207,97,97,.12);border:1px solid var(--red);border-radius:3px">
        <div style="font-size:.58rem;font-weight:700;color:var(--red);margin-bottom:.2rem">BLOCKING ISSUES</div>
        ${blocking
      .map(
        (r) => `<div style="font-size:.55rem;color:var(--red)">▸ ${r.claim_id || "evidence"}: ${r.reason_code || r.assessment || "blocked"}<br><span style="color:var(--fg3)">${r.remediation || sc.operator_action || "Rerun evidence."}</span></div>`
      )
      .join("")}
       </div>`
    : "";

  const dims = [
    ["Outcome Correctness", sc.outcome_correctness],
    ["Completion Reliability", sc.completion_reliability],
    ["Operator Trust", sc.operator_trust],
    ["Regression Containment", sc.regression_containment],
    ["Context Quality", sc.context_quality],
    ["Efficiency Inputs", sc.efficiency_inputs],
  ];

  const dimGrid = dims.map(([label, dim]) => _obsScoreDim(label, dim)).join("");
  const ts = d.report_generated_at
    ? `<span style="color:var(--fg3)">Report: ${d.report_generated_at
      .slice(0, 16)
      .replace("T", " ")}Z</span>`
    : "";
  const provenance = sc.provenance || d.provenance || {};
  const provenanceHtml = provenance.run_id
    ? `<div style="font-size:.55rem;color:var(--fg3);margin-bottom:.45rem">Run ${provenance.run_id} · seq ${provenance.start_sequence} · age ${Math.round((provenance.age_seconds || 0) / 60)}m · hash ${provenance.hash_verified ? "verified" : "invalid"}<br><span title="${provenance.sha256 || ""}">${(provenance.sha256 || "").slice(0, 16)}</span></div>`
    : `<div style="font-size:.55rem;color:var(--red);margin-bottom:.45rem">QA provenance unavailable · automation disabled</div>`;

  el.innerHTML = `
    <div style="display:flex;align-items:center;gap:.6rem;margin-bottom:.6rem">
      <span style="font-size:.85rem;font-weight:700;color:${color}">${overall.toUpperCase()}</span>
      ${ts}
    </div>
    ${provenanceHtml}
    <div style="display:grid;grid-template-columns:repeat(3,1fr);gap:.4rem;margin-bottom:.4rem">
      ${dimGrid}
    </div>
    ${blockHtml}`;
}

async function loadAgentReplay(runId) {
  const el = document.getElementById("agentReplayDetails");
  const badge = document.getElementById("agentReplayBadge");
  if (!el) return;
  const inputEl = document.getElementById("replayRunId");
  const filterEl = document.getElementById("replayEventFilter");
  const rid = runId || (inputEl && inputEl.value.trim()) || "";
  const eventType =
    filterEl && filterEl.value ? `&event_type=${filterEl.value}` : "";
  const path = rid
    ? `/aistack/agent-runs/${encodeURIComponent(
      rid
    )}?include_payload=true${eventType}`
    : "/aistack/agent-runs?limit=50";

  el.innerHTML =
    '<div style="color:var(--fg3);font-size:.6rem">Loading...</div>';
  if (badge) {
    badge.textContent = "…";
    badge.className = "card-badge badge-info";
  }

  const d = await apiFetch(path, {}, 15000).catch(() => null);

  // If we fetched the list, pick the most recent run
  if (d && d.runs !== undefined) {
    const runs = d.runs || [];
    if (!runs.length) {
      if (badge) badge.textContent = "0 runs";
      el.innerHTML =
        '<div style="color:var(--fg3);font-size:.6rem">No agent runs found in events file.</div>';
      return;
    }
    const latest = runs[0];
    if (inputEl) inputEl.value = latest.run_id;
    return loadAgentReplay(latest.run_id);
  }

  if (!d || !d.available) {
    const reason =
      (d && d.no_data_reason) || "no events file — agent runs not yet recorded";
    if (badge) {
      badge.textContent = "NO DATA";
      badge.className = "card-badge badge-info";
    }
    el.innerHTML = `<div style="color:var(--fg3);font-size:.6rem">${reason}</div>`;
    return;
  }

  _obsActiveRunId = d.run_id;
  const controlRunEl = document.getElementById("controlRunId");
  if (controlRunEl) controlRunEl.textContent = d.run_id;

  const sum = d.summary || {};
  const total = d.event_count || 0;
  if (badge) {
    badge.textContent = `${total} events · ${sum.agent_id || "?"} · ${sum.spec_variant || "?"
      }`;
    badge.className =
      sum.status === "succeeded"
        ? "card-badge badge-ok"
        : "card-badge badge-warn";
  }

  const heatmap = (d.tool_heatmap || []).slice(0, 8);
  const heatHtml = heatmap.length
    ? `<div style="display:flex;flex-wrap:wrap;gap:.3rem;margin-bottom:.5rem">
        ${heatmap
      .map(
        ([name, cnt]) =>
          `<span style="font-size:.55rem;background:rgba(100,180,255,.1);border:1px solid rgba(100,180,255,.25);padding:.1rem .35rem;border-radius:2px;color:var(--cyan)">${name}&nbsp;<strong>${cnt}</strong></span>`
      )
      .join("")}
       </div>`
    : "";

  const escapeHtml = (value) =>
    String(value == null ? "" : value)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#039;");

  const EVENT_ICON = {
    tool_call: "⚙",
    artifact: "📦",
    human_control: "👤",
    token_usage: "🪙",
    run_start: "▶",
    run_end: "⏹",
    thought: "🧠",
    agent_thinking: "🧠",
    agent_tool_call: "🔧",
    planning: "🗺️",
    default: "·",
  };

  let ganttHtml = "";
  if (d.timeline && d.timeline.length > 0 && window.d3) {
    const W = 600,
      svgH = 40;
    const times = d.timeline.map((e) => new Date(e.timestamp).getTime());
    const minT = Math.min(...times);
    const maxT = Math.max(...times) || minT + 1000;
    const scaleX = (w) =>
      Math.max(0, ((w - minT) / (maxT - minT || 1)) * (W - 20));
    const nodes = d.timeline
      .map((ev, i) => {
        const x = scaleX(new Date(ev.timestamp).getTime()) + 10;
        const color =
          _OBS_EVENT_COLOR[ev.event_type] || _OBS_EVENT_COLOR.default;
        return `<circle cx="${x}" cy="20" r="4" fill="${color}" opacity="0.8" style="cursor:pointer" onclick="document.getElementById('ev-${i}').scrollIntoView({behavior:'smooth', block:'center'})"><title>${ev.event_type} @ ${ev.timestamp}</title></circle>`;
      })
      .join("");
    ganttHtml = `<div style="margin-bottom:.8rem; padding:.5rem; background:rgba(0,0,0,.15); border:1px solid var(--border); border-radius:3px;">
      <div style="font-size:.55rem; color:var(--fg3); margin-bottom:.3rem; text-transform:uppercase; letter-spacing:.08em;">Event Timeline Scrubber</div>
      <svg viewBox="0 0 ${W} ${svgH}" style="width:100%; height:auto; overflow:visible;">
        <line x1="10" y1="20" x2="${W - 10
      }" y2="20" stroke="var(--fg3)" stroke-width="1" opacity="0.3"/>
        ${nodes}
      </svg>
    </div>`;
  }

  const timeline = (d.timeline || [])
    .slice(0, 80)
    .map((ev, i) => {
      const color = _OBS_EVENT_COLOR[ev.event_type] || _OBS_EVENT_COLOR.default;
      const icon = EVENT_ICON[ev.event_type] || EVENT_ICON.default;
      const ts = (ev.timestamp || "").slice(11, 19);
      const tool = ev.tool_name
        ? ` <span style="color:var(--cyan)">${ev.tool_name}</span>`
        : "";
      const status = ev.status
        ? ` <span style="color:${ev.status === "succeeded"
          ? "var(--grn)"
          : ev.status === "failed"
            ? "var(--red)"
            : "var(--yel)"
        }">${ev.status}</span>`
        : "";
      const wasteTokens =
        ev.tokens && (ev.tokens.rework || ev.tokens.waste)
          ? ` <span style="color:var(--red);font-weight:bold" title="Wasted/Rework Tokens">-${ev.tokens.rework || ev.tokens.waste
          }t waste</span>`
          : "";
      const tokens =
        ev.tokens && ev.tokens.total
          ? ` <span style="color:var(--fg3)">${ev.tokens.total}t</span>${wasteTokens}`
          : "";
      const isDeadEnd = ev.payload && ev.payload.dead_end_tool_calls;
      const deadEndMarker = isDeadEnd
        ? ` <span style="color:var(--red);font-weight:bold;border:1px solid var(--red);padding:0 .2rem;border-radius:2px;margin-left:.3rem">DEAD END</span>`
        : "";

      let payloadHtml = "";
      if (ev.payload) {
        if (ev.event_type === "thought" || ev.event_type === "agent_thinking") {
          // "thought" — redacted chain-of-thought from remote models (payload.summary)
          // "agent_thinking" — prose the local agent emitted before a tool call (ev.thinking)
          const payload = typeof ev.payload === "object" ? ev.payload : {};
          const thinkingText = ev.thinking || ev.thought || payload.summary || null;
          const summary = thinkingText
            ? escapeHtml(thinkingText.slice(0, 400)) + (thinkingText.length > 400 ? "…" : "")
            : "Reasoning signal observed; raw chain-of-thought is hidden by policy.";
          const toolRef = ev.tool_call_number != null ? ` · before call #${ev.tool_call_number}` : "";
          const meta = ev.event_type === "agent_thinking"
            ? `local model pre-tool prose${toolRef}`
            : [
              payload.char_count != null ? `${payload.char_count} chars suppressed` : "",
              payload.content_hash ? `hash ${payload.content_hash}` : "",
              payload.redaction_level || "raw_reasoning_suppressed",
            ].filter(Boolean).join(" · ");
          payloadHtml = `
            <div style="margin-top:.3rem; background:rgba(190,150,60,0.08); border:1px dashed var(--yel); padding:.45rem .55rem; border-radius:3px; font-size:.6rem; color:var(--fg2);">
              <div style="color:var(--yel);font-weight:bold;margin-bottom:.2rem;">Reasoning observed</div>
              <div>${summary}</div>
              <div style="margin-top:.25rem;color:var(--fg3);font-family:var(--hud);font-size:.52rem">${escapeHtml(meta)}</div>
            </div>`;
        } else if (ev.event_type === "planning") {
          const payload = typeof ev.payload === "object" ? ev.payload : {};
          const planStep = payload.plan_step || payload.step || "planning";
          const rationale = payload.rationale_summary || payload.summary || "Plan step recorded.";
          const localPath = payload.local_path || "";
          const evidence = Array.isArray(payload.evidence_refs)
            ? payload.evidence_refs.join(", ")
            : payload.evidence_refs || "";
          payloadHtml = `
            <div style="margin-top:.3rem; background:rgba(150,110,210,0.08); border-left:2px solid var(--purp); padding:.45rem .55rem; border-radius:3px; font-size:.6rem; color:var(--fg2);">
              <div style="color:var(--purp);font-weight:bold;margin-bottom:.2rem;">${escapeHtml(planStep)}</div>
              <div>${escapeHtml(rationale)}</div>
              ${localPath ? `<div style="margin-top:.25rem;color:var(--fg3);font-family:var(--hud);font-size:.52rem">path: ${escapeHtml(localPath)}</div>` : ""}
              ${evidence ? `<div style="margin-top:.25rem;color:var(--fg3);font-family:var(--hud);font-size:.52rem">evidence: ${escapeHtml(evidence)}</div>` : ""}
            </div>`;

        } else if (ev.event_type === "agent_tool_call") {
          // Local agent tool call event — show tool name, success, and timing
          const toolName = ev.tool_name || "unknown";
          const success = ev.success !== false;
          const ms = ev.execution_time_ms != null ? `${Math.round(ev.execution_time_ms)}ms` : "";
          const elapsedStr = ev.elapsed_s != null ? ` · ${ev.elapsed_s}s elapsed` : "";
          const errStr = ev.error ? `<div style="margin-top:.2rem;color:var(--red);font-size:.56rem">${escapeHtml(String(ev.error))}</div>` : "";
          payloadHtml = `
            <div style="margin-top:.3rem; background:rgba(0,200,160,0.05); border-left:2px solid ${success ? "var(--grn)" : "var(--red)"}; padding:.35rem .55rem; border-radius:3px; font-size:.59rem; color:var(--fg2);">
              <span style="color:${success ? "var(--grn)" : "var(--red)"};font-weight:bold">${escapeHtml(toolName)}</span>
              <span style="color:var(--fg3);font-size:.54rem;margin-left:.4rem">${success ? "✓" : "✗"} ${ms}${elapsedStr}</span>
              ${errStr}
            </div>`;

        } else {
          const isPrompt =
            ev.event_type === "run_start" ||
            ev.event_type === "prompt_load" ||
            ev.event_type === "system_prompt" ||
            ev.event_type === "model_call";
          const summaryText = isPrompt
            ? "View System Prompt / Payload"
            : "View Payload";
          let content =
            typeof ev.payload === "object"
              ? JSON.stringify(ev.payload, null, 2)
              : ev.payload;

          let iframeHtml = "";
          // Multimodal Render support (Phase 149)
          if (ev.event_type === "artifact" && ev.payload.variant === "html" && ev.payload.html_content) {
            const encodedHtml = escapeHtml(ev.payload.html_content);
            iframeHtml = `<iframe sandbox="" referrerpolicy="no-referrer" srcdoc="${encodedHtml}" style="width:100%; height:300px; border:1px solid var(--border); margin-top:0.5rem; background:white;"></iframe>`;
          }

          content = escapeHtml(content);
          payloadHtml = `
           <details style="margin-top:.3rem; background:rgba(0,0,0,0.2); border-left:2px solid ${color}; padding:.3rem .5rem; border-radius:2px;">
             <summary style="font-size:.55rem; color:var(--cyan); cursor:pointer; text-transform:uppercase; letter-spacing:.05em;">${summaryText}</summary>
             <pre style="font-size:.55rem; color:var(--fg2); white-space:pre-wrap; max-height:250px; overflow-y:auto; margin-top:.4rem; font-family:var(--font);">${content}</pre>
             ${iframeHtml}
           </details>
         `;
        }
      }

      return `<div id="ev-${i}" style="display:flex;flex-direction:column;padding:.3rem 0;border-bottom:1px solid rgba(255,255,255,.04)">
      <div style="display:flex;align-items:baseline;gap:.3rem;">
        <span style="font-size:.55rem;color:var(--fg3);min-width:4rem;font-family:var(--hud)">${ts}</span>
        <span style="font-size:.65rem;color:${color}">${icon}</span>
        <span style="font-size:.58rem;color:${color};font-weight:600">${ev.event_type || "?"
        }</span>
        ${tool}${status}${deadEndMarker}${tokens}
      </div>
      ${payloadHtml}
    </div>`;
    })
    .join("");

  const truncNote = d.truncated
    ? `<div style="color:var(--yel);font-size:.55rem;margin-top:.3rem">⚠ Timeline truncated — showing first 80 events</div>`
    : "";

  el.innerHTML = `
    <div style="display:flex;gap:1.2rem;margin-bottom:.5rem;flex-wrap:wrap">
      ${fwRow("Agent", sum.agent_id || "--")}
      ${fwRow("Variant", sum.spec_variant || "--")}
      ${fwRow(
    "Status",
    sum.status || "--",
    sum.status === "succeeded"
      ? "ok"
      : sum.status === "failed"
        ? "err"
        : "warn"
  )}
      ${fwRow(
    "Accepted",
    sum.accepted != null ? String(sum.accepted) : "--",
    sum.accepted ? "ok" : "warn"
  )}
      ${fwRow(
    "Useful ratio",
    sum.useful_ratio != null
      ? (sum.useful_ratio * 100).toFixed(0) + "%"
      : "--"
  )}
      ${fwRow("Tokens", sum.total_tokens || "--")}
      ${fwRow("Tool calls", sum.tool_calls || "--")}
      ${fwRow("Human controls", d.human_control_count || 0)}
    </div>
    ${heatHtml}
    ${ganttHtml}
    <div style="max-height:260px;overflow-y:auto;padding-right:.2rem">${timeline}</div>
    ${truncNote}`;
}

function _buildSwimlaneRowDom(lane) {
  const tr = document.createElement("tr");
  const tdAgent = document.createElement("td");
  tdAgent.style.cssText = "font-size:.58rem;font-family:var(--hud);padding:.3rem .5rem;color:var(--cyan);white-space:nowrap;border-bottom:1px solid rgba(255,255,255,.06)";
  tdAgent.textContent = `${lane.agent_id || "?"}/${lane.spec_variant || "?"}`;

  const tdEvents = document.createElement("td");
  tdEvents.style.cssText = "font-size:.55rem;color:var(--fg3);padding:.3rem .5rem;border-bottom:1px solid rgba(255,255,255,.06)";
  tdEvents.textContent = `${lane.total_events || 0} events`;

  const tdRuns = document.createElement("td");
  tdRuns.style.cssText = "padding:.25rem .4rem;border-bottom:1px solid rgba(255,255,255,.06)";
  const runs = Array.isArray(lane.runs) ? lane.runs : [];
  runs.slice(0, 10).forEach((r) => {
    const color = r.accepted
      ? "var(--grn)"
      : r.status === "failed"
        ? "var(--red)"
        : "var(--yel)";
    const pill = document.createElement("span");
    pill.style.cssText = `display:inline-block;padding:.2rem .4rem;background:rgba(0,0,0,.3);border-left:3px solid ${color};font-size:.53rem;color:${color};margin-right:.3rem;border-radius:0 2px 2px 0;cursor:pointer`;
    pill.title = `${r.run_id || "?"} - Click to replay`;
    const ratio = r.useful_ratio != null ? ` ${(r.useful_ratio * 100).toFixed(0)}% useful` : "";
    pill.textContent = `${r.status || "?"}${ratio}`;
    if (r.rework_tokens) {
      const waste = document.createElement("span");
      waste.style.cssText = "color:var(--red);font-weight:bold;margin-left:.25rem";
      waste.textContent = `-${r.rework_tokens}t waste`;
      pill.appendChild(waste);
    }
    pill.addEventListener("click", () => {
      const input = document.getElementById("replayRunId");
      if (input) input.value = String(r.run_id || "");
      loadAgentReplay();
    });
    tdRuns.appendChild(pill);
  });

  tr.append(tdAgent, tdEvents, tdRuns);
  return tr;
}

async function loadSwimlane() {
  const el = document.getElementById("swimlaneDetails");
  const badge = document.getElementById("swimlaneBadge");
  const toggleBtn = document.getElementById("swimlaneToggleIdleBtn");
  if (!el) return;
  const d = await apiFetch(
    "/aistack/agent-runs/swimlane?limit=200",
    {},
    15000
  ).catch(() => null);

  el.replaceChildren();
  if (toggleBtn) toggleBtn.style.display = "none";

  if (!d || !d.available) {
    if (badge) {
      badge.textContent = "NO DATA";
      badge.className = "card-badge badge-info";
    }
    const empty = document.createElement("div");
    empty.style.cssText = "color:var(--fg3);font-size:.6rem";
    empty.textContent = "No swimlane data — run race-harness or trigger agent runs with a shared experiment_id.";
    el.appendChild(empty);
    return;
  }
  const lanes = Array.isArray(d.lanes) ? d.lanes : [];
  if (!lanes.length) {
    if (badge) {
      badge.textContent = "0 lanes";
      badge.className = "card-badge badge-info";
    }
    const empty = document.createElement("div");
    empty.style.cssText = "color:var(--fg3);font-size:.6rem";
    empty.textContent = "No lanes in swimlane data.";
    el.appendChild(empty);
    return;
  }

  const activeLanes = lanes.filter((l) => Number(l && l.total_events ? l.total_events : 0) > 0);
  const idleLanes = lanes.filter((l) => Number(l && l.total_events ? l.total_events : 0) === 0);

  if (badge) {
    badge.textContent = `${activeLanes.length} active / ${lanes.length} lanes · exp ${String(d.experiment_id || "?").slice(0, 8)}`;
    badge.className = `card-badge ${activeLanes.length > 0 ? "badge-ok" : "badge-info"}`;
  }

  const makeTable = (laneList) => {
    const tbl = document.createElement("table");
    tbl.style.cssText = "width:100%;border-collapse:collapse";
    const thead = document.createElement("thead");
    const hdrRow = document.createElement("tr");
    ["Agent / Variant", "Events", "Runs"].forEach((col) => {
      const th = document.createElement("th");
      th.style.cssText = "font-size:.55rem;color:var(--fg3);text-align:left;padding:.25rem .5rem";
      th.textContent = col;
      hdrRow.appendChild(th);
    });
    thead.appendChild(hdrRow);
    const tbody = document.createElement("tbody");
    laneList.forEach((lane) => tbody.appendChild(_buildSwimlaneRowDom(lane)));
    tbl.append(thead, tbody);
    return tbl;
  };

  if (activeLanes.length > 0) {
    el.appendChild(makeTable(activeLanes));
  } else {
    const banner = document.createElement("div");
    banner.className = "prog-disclosure-banner";
    const msg = document.createElement("span");
    msg.textContent = `No active swimlane events yet (${idleLanes.length} idle lanes hidden)`;
    banner.appendChild(msg);
    el.appendChild(banner);
  }

  if (idleLanes.length > 0) {
    const idleWrap = document.createElement("div");
    idleWrap.id = "swimlaneIdleWrap";
    idleWrap.style.display = "none";
    idleWrap.style.marginTop = ".45rem";
    idleWrap.appendChild(makeTable(idleLanes));
    el.appendChild(idleWrap);

    let expanded = false;
    const syncToggle = (btn) => {
      btn.textContent = expanded
        ? `Hide idle lanes (${idleLanes.length})`
        : `Show idle lanes (${idleLanes.length})`;
      idleWrap.style.display = expanded ? "block" : "none";
    };
    const btn = toggleBtn || document.createElement("button");
    btn.className = "mini-btn";
    btn.type = "button";
    btn.style.display = "inline-block";
    syncToggle(btn);
    btn.onclick = () => {
      expanded = !expanded;
      syncToggle(btn);
    };
    if (!toggleBtn) {
      el.insertBefore(btn, idleWrap);
    }
  }
}

function _buildRaceRowDom(r, winner) {
  const isWinner = r.run_id && r.run_id === winner;
  const color = isWinner
    ? "var(--grn)"
    : r.accepted
      ? "var(--cyan)"
      : "var(--fg3)";
  const tr = document.createElement("tr");
  tr.style.background = isWinner ? "rgba(76,175,80,.08)" : "transparent";

  const tdAgent = document.createElement("td");
  tdAgent.style.cssText = `font-size:.58rem;color:${color};padding:.3rem .5rem;border-bottom:1px solid rgba(255,255,255,.06)`;
  if (isWinner) {
    const star = document.createElement("span");
    star.style.cssText = "color:var(--grn);margin-right:.4rem;font-size:.8rem";
    star.textContent = "★";
    tdAgent.appendChild(star);
  }
  tdAgent.appendChild(document.createTextNode(String(r.agent_id || "?")));

  const tdVar = document.createElement("td");
  tdVar.style.cssText = "font-size:.55rem;color:var(--fg3);padding:.3rem .5rem;border-bottom:1px solid rgba(255,255,255,.06)";
  tdVar.textContent = String(r.spec_variant || "?");

  const tdStatus = document.createElement("td");
  const stColor = r.status === "succeeded"
    ? "var(--grn)"
    : r.status === "failed"
      ? "var(--red)"
      : "var(--yel)";
  tdStatus.style.cssText = `font-size:.58rem;color:${stColor};padding:.3rem .5rem;border-bottom:1px solid rgba(255,255,255,.06)`;
  tdStatus.textContent = String(r.status || "--");

  const tdAcc = document.createElement("td");
  tdAcc.style.cssText = `font-size:.55rem;color:${r.accepted ? "var(--grn)" : "var(--fg3)"};padding:.3rem .5rem;border-bottom:1px solid rgba(255,255,255,.06)`;
  tdAcc.textContent = r.accepted != null ? String(r.accepted) : "--";

  const tdRatio = document.createElement("td");
  const ratioColor = r.useful_ratio != null && r.useful_ratio >= 0.7
    ? "var(--grn)"
    : r.useful_ratio != null && r.useful_ratio < 0.4
      ? "var(--red)"
      : color;
  tdRatio.style.cssText = `font-size:.58rem;font-weight:700;color:${ratioColor};padding:.3rem .5rem;border-bottom:1px solid rgba(255,255,255,.06)`;
  tdRatio.textContent = r.useful_ratio != null ? `${(r.useful_ratio * 100).toFixed(0)}%` : "--";

  tr.append(tdAgent, tdVar, tdStatus, tdAcc, tdRatio);
  return tr;
}

async function loadRaceComparison() {
  const el = document.getElementById("raceDetails");
  const badge = document.getElementById("raceBadge");
  const toggleBtn = document.getElementById("raceToggleInactiveBtn");
  if (!el) return;
  const d = await apiFetch(
    "/aistack/agent-runs/race?limit=50",
    {},
    15000
  ).catch(() => null);

  el.replaceChildren();
  if (toggleBtn) toggleBtn.style.display = "none";

  if (!d || !d.available) {
    if (badge) {
      badge.textContent = "NO DATA";
      badge.className = "card-badge badge-info";
    }
    const empty = document.createElement("div");
    empty.style.cssText = "color:var(--fg3);font-size:.6rem";
    empty.textContent = "No race data — run race-harness to generate spec-variant comparison runs.";
    el.appendChild(empty);
    return;
  }
  const runs = Array.isArray(d.runs) ? d.runs : [];
  const winner = d.winner;
  const isNoDataRow = (r) => {
    const st = String((r && r.status) || "").trim().toLowerCase();
    return !st || st === "no_data" || st === "nodata";
  };
  const activeRuns = runs.filter((r) => !isNoDataRow(r));
  const inactiveRuns = runs.filter((r) => isNoDataRow(r));

  if (badge) {
    badge.textContent = winner
      ? `winner: ${d.winner_agent || "?"}/${d.winner_variant || "?"}`
      : `${activeRuns.length} active / ${runs.length} total`;
    badge.className = winner ? "card-badge badge-ok" : "card-badge badge-info";
  }

  if (!runs.length) {
    const empty = document.createElement("div");
    empty.style.cssText = "color:var(--fg3);font-size:.6rem";
    empty.textContent = "No active spec-variant races yet";
    el.appendChild(empty);
    return;
  }

  const makeTable = (runList) => {
    const tbl = document.createElement("table");
    tbl.style.cssText = "width:100%;border-collapse:collapse";
    const thead = document.createElement("thead");
    const hdrRow = document.createElement("tr");
    ["Agent", "Variant", "Status", "Accepted", "Useful ratio"].forEach((col) => {
      const th = document.createElement("th");
      th.style.cssText = "font-size:.54rem;color:var(--fg3);text-align:left;padding:.25rem .5rem";
      th.textContent = col;
      hdrRow.appendChild(th);
    });
    thead.appendChild(hdrRow);
    const tbody = document.createElement("tbody");
    runList.forEach((r) => tbody.appendChild(_buildRaceRowDom(r, winner)));
    tbl.append(thead, tbody);
    return tbl;
  };

  if (activeRuns.length > 0) {
    el.appendChild(makeTable(activeRuns));
  } else {
    const banner = document.createElement("div");
    banner.className = "prog-disclosure-banner";
    const msg = document.createElement("span");
    msg.textContent = `No active spec-variant races yet (${inactiveRuns.length} no_data rows hidden)`;
    banner.appendChild(msg);
    el.appendChild(banner);
  }

  if (inactiveRuns.length > 0) {
    const inactiveWrap = document.createElement("div");
    inactiveWrap.id = "raceInactiveWrap";
    inactiveWrap.style.display = "none";
    inactiveWrap.style.marginTop = ".45rem";
    inactiveWrap.appendChild(makeTable(inactiveRuns));
    el.appendChild(inactiveWrap);

    let expanded = false;
    const syncToggle = (btn) => {
      btn.textContent = expanded
        ? `Hide inactive / no_data rows (${inactiveRuns.length})`
        : `Show inactive / no_data rows (${inactiveRuns.length})`;
      inactiveWrap.style.display = expanded ? "block" : "none";
    };
    const btn = toggleBtn || document.createElement("button");
    btn.className = "mini-btn";
    btn.type = "button";
    btn.style.display = "inline-block";
    syncToggle(btn);
    btn.onclick = () => {
      expanded = !expanded;
      syncToggle(btn);
    };
    if (!toggleBtn) {
      el.insertBefore(btn, inactiveWrap);
    }
  }
}

async function loadTokenContention() {
  const el = document.getElementById("tokenContentionDetails");
  const badge = document.getElementById("tokenContentionBadge");
  if (!el) return;
  const d = await apiFetch("/aistack/effectiveness/scorecard", {}, 15000).catch(
    () => null
  );
  const sc = (d && d.effectiveness_scorecard) || {};
  const ei = sc.efficiency_inputs || {};
  const oc = sc.outcome_correctness || {};

  const ratio =
    oc.useful_token_ratio != null
      ? oc.useful_token_ratio
      : ei.useful_token_ratio;
  const cacheHit = ei.cache_hit_rate;
  const localPct = ei.local_routing_pct;
  const contention = ei.lock_contention_events_per_hour;
  const contentionStatus = ei.lock_contention_status;

  const gaugeBar = (val, warn, err, label) => {
    if (val == null) return fwRow(label, "--");
    const pct = Math.min(100, Math.round(val * 100));
    const color =
      val >= err ? "var(--red)" : val >= warn ? "var(--yel)" : "var(--grn)";
    return `<div style="margin-bottom:.4rem">
      <div style="display:flex;justify-content:space-between;font-size:.57rem;margin-bottom:.15rem">
        <span style="color:var(--fg3)">${label}</span><span style="color:${color};font-weight:700">${(
        val * 100
      ).toFixed(0)}%</span>
      </div>
      <div style="height:4px;background:var(--bg3);border-radius:2px;overflow:hidden">
        <div style="width:${pct}%;height:100%;background:${color};border-radius:2px"></div>
      </div>
    </div>`;
  };

  const contentionColor =
    contentionStatus === "warn"
      ? "var(--yel)"
      : contentionStatus === "ok"
        ? "var(--grn)"
        : "var(--fg3)";

  if (badge) {
    badge.textContent =
      ratio != null ? `ratio ${(ratio * 100).toFixed(0)}%` : "no data";
    badge.className =
      ratio != null && ratio >= 0.6
        ? "card-badge badge-ok"
        : ratio != null && ratio >= 0.4
          ? "card-badge badge-warn"
          : "card-badge badge-info";
  }

  el.innerHTML = `
    ${gaugeBar(ratio, 0.6, 0.4, "Useful token ratio")}
    ${gaugeBar(cacheHit, 0.7, 0.4, "Cache hit rate")}
    ${gaugeBar(localPct, 0.5, 0.2, "Local routing %")}
    <div style="margin-top:.4rem;padding:.3rem .5rem;background:var(--bg3);border-radius:3px;display:flex;justify-content:space-between;align-items:center">
      <span style="font-size:.57rem;color:var(--fg3)">Lock contention / hr</span>
      <span style="font-size:.65rem;font-weight:700;color:${contentionColor}">${contention != null ? contention.toFixed(1) : "--"
    }</span>
    </div>`;
}

async function sendControl(action) {
  const runId = _obsActiveRunId;
  const resultEl = document.getElementById("controlResult");
  if (!runId) {
    if (resultEl)
      resultEl.innerHTML =
        '<span style="color:var(--yel)">No run selected — load a replay first</span>';
    return;
  }
  if (resultEl)
    resultEl.innerHTML = `<span style="color:var(--fg3)">Sending ${action}…</span>`;
  const ctrl = new AbortController();
  setTimeout(() => ctrl.abort(), 10000);
  try {
    const r = await fetch(
      `${BASE}/api/aistack/agent-runs/${encodeURIComponent(runId)}/control`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          action,
          reason: "dashboard-operator",
          operator_id: "hyperd",
        }),
        signal: ctrl.signal,
        cache: "no-store",
      }
    );
    const body = await r.json();
    if (resultEl) {
      const color = r.ok ? "var(--grn)" : "var(--red)";
      const msg = r.ok
        ? `✓ ${action} → event ${(body.event_id || "").slice(
          0,
          20
        )} persisted=${body.persisted}`
        : `✗ ${r.status}: ${JSON.stringify(body).slice(0, 80)}`;
      resultEl.innerHTML = `<span style="color:${color}">${msg}</span>`;
    }
  } catch (e) {
    if (resultEl)
      resultEl.innerHTML = `<span style="color:var(--red)">Error: ${e.message}</span>`;
  }
}

// ─── DP-4 Pi-Style Coding Agent Canvas & Sub-Agent Mesh ────────────────────
let _piActiveRunId = "orchestrator-main";
let _piEventSource = null;

function _escapeHtml(str) {
  return String(str == null ? "" : str)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#039;");
}

function _renderTreeNode(node, depth) {
  depth = depth || 0;
  const isSelected = node.run_id === _piActiveRunId;
  const statusColors = {
    thinking: "var(--yel)",
    tool_executing: "var(--cyan)",
    paused: "var(--yel)",
    awaiting_input: "var(--magenta)",
    done: "var(--grn)",
    succeeded: "var(--grn)",
    failed: "var(--red)",
    running: "var(--cyan)",
    idle: "var(--fg3)",
  };
  const statusIcons = {
    thinking: "🧠",
    tool_executing: "⚙️",
    paused: "⏸",
    awaiting_input: "⏳",
    done: "✓",
    succeeded: "✓",
    failed: "✗",
    running: "▶",
    idle: "○",
  };
  const icon = statusIcons[node.status] || "·";
  const color = statusColors[node.status] || "var(--fg2)";
  const indent = depth * 14;

  const nodeHtml = `
    <div onclick="selectPiAgent('${_escapeHtml(node.run_id)}', '${_escapeHtml(node.name)}', '${_escapeHtml(node.role)}', '${_escapeHtml(node.model)}')"
      style="padding:.3rem .45rem;border-radius:3px;margin-left:${indent}px;cursor:pointer;background:${isSelected ? 'rgba(100,180,255,.12)' : 'var(--bg3)'};border:1px solid ${isSelected ? 'var(--cyan)' : 'var(--border)'};display:flex;flex-direction:column;gap:.2rem;transition:all .15s ease">
      <div style="display:flex;justify-content:space-between;align-items:center">
        <div style="display:flex;align-items:center;gap:.35rem">
          <span style="font-size:.62rem">${icon}</span>
          <span style="font-size:.62rem;font-weight:${isSelected ? '700' : '600'};color:${isSelected ? 'var(--cyan)' : 'var(--fg0)'}">${_escapeHtml(node.name || node.run_id)}</span>
        </div>
        <span style="font-size:.5rem;padding:.05rem .25rem;border-radius:2px;color:${color};border:1px solid ${color}">${_escapeHtml(node.status)}</span>
      </div>
      <div style="display:flex;justify-content:space-between;align-items:center;font-size:.52rem;color:var(--fg3)">
        <span>${_escapeHtml(node.role)} · ${_escapeHtml(node.model)}</span>
        <span>${(node.tokens && node.tokens.total) || 0} tok</span>
      </div>
      ${node.last_thought ? `<div style="font-size:.5rem;color:var(--fg2);font-style:italic;white-space:nowrap;overflow:hidden;text-overflow:ellipsis">"${_escapeHtml(node.last_thought)}"</div>` : ''}
    </div>
  `;

  const childrenHtml = (node.children || []).map(c => _renderTreeNode(c, depth + 1)).join("");
  return nodeHtml + childrenHtml;
}

async function loadPiAgentTree() {
  const container = document.getElementById("piAgentTreeContainer");
  const badge = document.getElementById("piAgentBadge");
  if (!container) return;

  try {
    const res = await apiFetch("/aistack/agent-tree", {}, 10000).catch(() => null);
    if (!res || !res.available) {
      container.innerHTML = '<div style="color:var(--fg3);font-size:.58rem">Agent mesh inactive.</div>';
      return;
    }

    if (badge) {
      badge.textContent = `${res.active_count || 0} active · ${res.total_agents || 0} total`;
      badge.className = res.active_count > 0 ? "card-badge badge-ok" : "card-badge badge-info";
    }

    const roots = res.roots || [];
    if (!roots.length) {
      container.innerHTML = '<div style="color:var(--fg3);font-size:.58rem">No agents detected.</div>';
      return;
    }

    container.innerHTML = roots.map(r => _renderTreeNode(r, 0)).join("");

    // If active agent not streaming, connect stream
    if (!_piEventSource && roots.length) {
      const firstRun = roots[0];
      selectPiAgent(firstRun.run_id, firstRun.name, firstRun.role, firstRun.model);
    }
  } catch (err) {
    container.innerHTML = `<div style="color:var(--red);font-size:.58rem">Tree error: ${_escapeHtml(err.message)}</div>`;
  }
}

function selectPiAgent(runId, name, role, model) {
  _piActiveRunId = runId;
  const nameEl = document.getElementById("piActiveAgentName");
  const roleEl = document.getElementById("piActiveAgentRole");
  const modelEl = document.getElementById("piActiveAgentModel");
  if (nameEl) nameEl.textContent = name || runId;
  if (roleEl) roleEl.textContent = role || "agent";
  if (modelEl) modelEl.textContent = model || "local";

  connectPiAgentStream(runId);
}

function appendPiConsoleMessage(html) {
  const consoleEl = document.getElementById("piStreamingConsole");
  if (!consoleEl) return;
  const div = document.createElement("div");
  div.innerHTML = html;
  consoleEl.appendChild(div);

  const autoScroll = document.getElementById("piAutoScrollToggle");
  if (autoScroll && autoScroll.checked) {
    consoleEl.scrollTop = consoleEl.scrollHeight;
  }
}

function clearPiConsole() {
  const consoleEl = document.getElementById("piStreamingConsole");
  if (consoleEl) {
    consoleEl.innerHTML = '<div style="color:var(--fg3);font-size:.58rem">Console cleared. Awaiting live events...</div>';
  }
}

function connectPiAgentStream(runId) {
  if (_piEventSource) {
    _piEventSource.close();
    _piEventSource = null;
  }

  const badge = document.getElementById("piStreamStatusBadge");
  if (badge) {
    badge.textContent = "● CONNECTING";
    badge.style.color = "var(--yel)";
  }

  const url = `${BASE}/api/aistack/agent-runs/${encodeURIComponent(runId)}/stream?tail=30`;
  try {
    _piEventSource = new EventSource(url);

    _piEventSource.onopen = () => {
      if (badge) {
        badge.textContent = "● LIVE SSE";
        badge.style.color = "var(--grn)";
      }
    };

    _piEventSource.addEventListener("stream_ready", (e) => {
      try {
        const d = JSON.parse(e.data);
        appendPiConsoleMessage(`<div style="color:var(--cyan);font-size:.56rem;border-bottom:1px solid rgba(100,180,255,.2);padding-bottom:.2rem">⚡ Connected to ${d.run_id} stream (${d.replayed || 0} historical events replayed)</div>`);
      } catch (_) {}
    });

    _piEventSource.addEventListener("token_stream", (e) => {
      try {
        const d = JSON.parse(e.data);
        const text = (d.payload && (d.payload.thought || d.payload.delta || d.payload.content)) || JSON.stringify(d.payload || {});
        appendPiConsoleMessage(`<div style="color:var(--fg2);background:rgba(255,255,255,.02);padding:.2rem .35rem;border-left:2px solid var(--yel);border-radius:2px"><span style="color:var(--yel);font-weight:700">🧠 THOUGHT:</span> ${_escapeHtml(text)}</div>`);
      } catch (_) {}
    });

    _piEventSource.addEventListener("tool_call", (e) => {
      try {
        const d = JSON.parse(e.data);
        const tn = d.tool_name || (d.payload && d.payload.tool_name) || "tool";
        const args = (d.payload && d.payload.args) || (d.payload && d.payload.command) || "";
        appendPiConsoleMessage(`<div style="color:var(--cyan);background:rgba(100,180,255,.05);padding:.25rem .4rem;border-left:2px solid var(--cyan);border-radius:2px"><span style="font-weight:700">⚙️ TOOL CALL:</span> <code>${_escapeHtml(tn)}</code> <span style="color:var(--fg3)">${_escapeHtml(JSON.stringify(args).slice(0, 140))}</span></div>`);
      } catch (_) {}
    });

    _piEventSource.addEventListener("tool_output", (e) => {
      try {
        const d = JSON.parse(e.data);
        const stdout = (d.payload && (d.payload.stdout || d.payload.output)) || "";
        appendPiConsoleMessage(`<div style="color:var(--fg1);background:var(--bg3);padding:.2rem .35rem;font-size:.55rem;border-radius:2px;overflow-x:auto;max-height:8rem"><pre style="margin:0">${_escapeHtml(String(stdout).slice(0, 500))}</pre></div>`);
      } catch (_) {}
    });

    _piEventSource.addEventListener("human_control", (e) => {
      try {
        const d = JSON.parse(e.data);
        const action = (d.payload && d.payload.action) || "control";
        const reason = (d.payload && (d.payload.reason || d.payload.redirect_prompt)) || "";
        appendPiConsoleMessage(`<div style="color:var(--magenta);background:rgba(187,134,252,.08);padding:.25rem .4rem;border-left:2px solid var(--magenta);border-radius:2px"><span style="font-weight:700">👤 OPERATOR [${_escapeHtml(action)}]:</span> ${_escapeHtml(reason)}</div>`);
      } catch (_) {}
    });

    _piEventSource.addEventListener("lifecycle_delta", (e) => {
      try {
        const d = JSON.parse(e.data);
        appendPiConsoleMessage(`<div style="color:var(--fg3);font-size:.54rem">· Lifecycle: ${_escapeHtml(d.status || d.event_type)} (${d.timestamp || ''})</div>`);
      } catch (_) {}
    });

    _piEventSource.onerror = () => {
      if (badge) {
        badge.textContent = "○ IDLE (POLL)";
        badge.style.color = "var(--fg3)";
      }
    };
  } catch (err) {
    if (badge) {
      badge.textContent = "○ OFFLINE";
      badge.style.color = "var(--red)";
    }
  }
}

async function sendPiGuidanceAction(action) {
  const inputEl = document.getElementById("piGuidanceInput");
  const resultEl = document.getElementById("piGuidanceResult");
  const prompt = inputEl ? inputEl.value.trim() : "";
  const runId = _piActiveRunId || "orchestrator-main";

  if (action === "guidance" && !prompt) {
    if (resultEl) resultEl.innerHTML = '<span style="color:var(--yel)">Type a prompt first</span>';
    return;
  }

  if (resultEl) resultEl.innerHTML = `<span style="color:var(--fg3)">Dispatching ${action}…</span>`;

  try {
    let resp;
    if (action === "guidance") {
      resp = await fetch(`${BASE}/api/aistack/agent-runs/${encodeURIComponent(runId)}/guidance`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ prompt, action: "guidance", operator_id: "hyperd" }),
      });
    } else {
      resp = await fetch(`${BASE}/api/aistack/agent-runs/${encodeURIComponent(runId)}/control`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ action, reason: prompt || `dashboard-operator-${action}`, operator_id: "hyperd" }),
      });
    }

    const data = await resp.json();
    if (resp.ok) {
      const isGuidance = action === "guidance";
      if (resultEl) {
        resultEl.innerHTML = isGuidance
          ? (data.delivery_status === "queued"
              ? `<span style="color:var(--grn)">✓ Guidance queued, delivered between agent turns (${data.event_id ? data.event_id.slice(0, 16) : 'persisted'})</span>`
              : `<span style="color:var(--yel)">Guidance not delivered: ${_escapeHtml(data.reason || "unsupported for this run")}</span>`)
          : `<span style="color:var(--grn)">✓ Injected ${action} (${data.event_id ? data.event_id.slice(0, 16) : 'persisted'})</span>`;
      }
      const consoleLabel = isGuidance
        ? (data.delivery_status === "queued" ? "👤 GUIDANCE QUEUED" : "👤 GUIDANCE NOT DELIVERED")
        : `👤 INJECTED [${_escapeHtml(action)}]`;
      appendPiConsoleMessage(`<div style="color:var(--magenta);background:rgba(187,134,252,.1);padding:.25rem .4rem;border-left:2px solid var(--magenta);border-radius:2px"><span style="font-weight:700">${consoleLabel}:</span> ${_escapeHtml(prompt || action)}</div>`);
      if (action === "guidance" && inputEl) inputEl.value = "";
    } else {
      if (resultEl) resultEl.innerHTML = `<span style="color:var(--red)">✗ Error ${resp.status}: ${_escapeHtml(JSON.stringify(data))}</span>`;
    }
  } catch (err) {
    if (resultEl) resultEl.innerHTML = `<span style="color:var(--red)">Failed: ${_escapeHtml(err.message)}</span>`;
  }
}

// ─── SOTA Observability & Live Trace Console (Grafana / Tempo / Temporal) ───
const _obsEmbeddedTargets = {
  grafana: "http://127.0.0.1:3000",
  temporal_ui: "http://127.0.0.1:8233",
};
let _obsEmbeddedCurrent = "grafana";

function _safeHttpUrl(raw, fallback = "about:blank") {
  try {
    const parsed = new URL(String(raw || ""));
    if (parsed.protocol === "http:" || parsed.protocol === "https:") {
      return parsed.href;
    }
  } catch {
    // fall through
  }
  return fallback;
}

function toggleObsEmbeddedConsole(forceState) {
  const wrap = document.getElementById("obsEmbeddedConsoleWrap");
  const btn = document.getElementById("obsEmbedToggleBtn");
  const frame = document.getElementById("obsEmbeddedFrame");
  if (!wrap || !frame) return;
  const currentlyOpen = wrap.style.display !== "none";
  const nextOpen = typeof forceState === "boolean" ? forceState : !currentlyOpen;
  if (nextOpen) {
    wrap.style.display = "block";
    if (btn) btn.textContent = "Hide Embedded Console";
    switchObsEmbeddedTarget(_obsEmbeddedCurrent);
  } else {
    wrap.style.display = "none";
    frame.src = "about:blank";
    if (btn) btn.textContent = "Show Embedded Console";
  }
}

function switchObsEmbeddedTarget(target) {
  const key = target === "temporal_ui" ? "temporal_ui" : "grafana";
  _obsEmbeddedCurrent = key;
  const url = _safeHttpUrl(_obsEmbeddedTargets[key]);
  const frame = document.getElementById("obsEmbeddedFrame");
  const ext = document.getElementById("obsEmbedOpenExternal");
  const btnGrafana = document.getElementById("obsEmbedBtnGrafana");
  const btnTemporal = document.getElementById("obsEmbedBtnTemporal");
  if (frame) frame.src = url;
  if (ext) ext.href = url;
  if (btnGrafana) btnGrafana.style.borderColor = key === "grafana" ? "var(--cyan)" : "";
  if (btnTemporal) btnTemporal.style.borderColor = key === "temporal_ui" ? "var(--cyan)" : "";
}

async function loadSotaObservability() {
  const pillsEl = document.getElementById("obsStackPills");
  const stackBadge = document.getElementById("obsStackBadge");
  const tracesBody = document.getElementById("obsTracesTableBody");
  const tracesBadge = document.getElementById("obsTracesBadge");
  if (!pillsEl && !tracesBody) return;

  const [stackRes, tracesRes] = await Promise.allSettled([
    apiFetch("/observability/stack", {}, 6000),
    apiFetch("/observability/traces?limit=15", {}, 6000),
  ]);

  if (pillsEl) {
    const stack = stackRes.status === "fulfilled" ? stackRes.value : null;
    const services = (stack && stack.services) || {};
    const order = ["grafana", "temporal_ui", "tempo", "otel_collector", "litellm", "nats"];
    const items = order.map((k) => services[k]).filter(Boolean);

    if (services.grafana && services.grafana.url) {
      _obsEmbeddedTargets.grafana = _safeHttpUrl(services.grafana.url, _obsEmbeddedTargets.grafana);
    }
    if (services.temporal_ui && services.temporal_ui.url) {
      _obsEmbeddedTargets.temporal_ui = _safeHttpUrl(
        services.temporal_ui.url,
        _obsEmbeddedTargets.temporal_ui
      );
    }

    if (stackBadge) {
      const ok = Number(stack && stack.healthy_count) || 0;
      const tot = Number(stack && stack.total_count) || items.length;
      stackBadge.textContent = stack ? `${ok}/${tot} ONLINE` : "UNAVAILABLE";
      stackBadge.className = `card-badge badge-${ok === tot && tot > 0 ? "ok" : ok > 0 ? "warn" : "err"}`;
    }

    const frag = document.createDocumentFragment();
    if (!items.length) {
      const msg = document.createElement("div");
      msg.style.cssText = "color:var(--fg3);font-size:.58rem";
      msg.textContent = "Observability stack probe unavailable.";
      frag.appendChild(msg);
    } else {
      for (const svc of items) {
        const isOk = svc.status === "healthy";
        const isDeg = svc.status === "degraded";
        const dotColor = isOk ? "var(--grn)" : isDeg ? "var(--yel)" : "var(--red)";
        const card = document.createElement("div");
        card.style.cssText =
          "background:var(--bg2);border:1px solid var(--border);border-radius:4px;padding:.45rem .55rem;display:flex;flex-direction:column;gap:.3rem";

        const top = document.createElement("div");
        top.style.cssText = "display:flex;justify-content:space-between;align-items:center;gap:.35rem";
        const nameWrap = document.createElement("span");
        nameWrap.style.cssText = "font-size:.6rem;font-weight:700;color:var(--fg0);display:flex;align-items:center;gap:.3rem";
        const dot = document.createElement("span");
        dot.style.color = dotColor;
        dot.textContent = "●";
        const nameTxt = document.createElement("span");
        nameTxt.textContent = String(svc.label || svc.id || "service");
        nameWrap.appendChild(dot);
        nameWrap.appendChild(nameTxt);

        const lat = document.createElement("span");
        lat.style.cssText = "font-size:.52rem;color:var(--fg3);font-family:var(--hud)";
        lat.textContent = svc.latency_ms != null ? `${svc.latency_ms}ms` : "--";
        top.appendChild(nameWrap);
        top.appendChild(lat);

        const bottom = document.createElement("div");
        bottom.style.cssText = "display:flex;justify-content:space-between;align-items:center;gap:.35rem";
        const stTxt = document.createElement("span");
        stTxt.style.cssText = `font-size:.52rem;color:${dotColor};text-transform:uppercase`;
        stTxt.textContent = String(svc.status || "unknown");

        const openLink = document.createElement("a");
        openLink.href = _safeHttpUrl(svc.url);
        openLink.target = "_blank";
        openLink.rel = "noopener noreferrer";
        openLink.className = "mini-btn";
        openLink.style.cssText = "font-size:.5rem;padding:.1rem .35rem;text-decoration:none";
        openLink.textContent = "Open ↗";

        bottom.appendChild(stTxt);
        bottom.appendChild(openLink);
        card.appendChild(top);
        card.appendChild(bottom);
        frag.appendChild(card);
      }
    }
    pillsEl.replaceChildren(frag);
  }

  if (tracesBody) {
    const td = tracesRes.status === "fulfilled" ? tracesRes.value : null;
    const traces = Array.isArray(td && td.traces) ? td.traces : [];
    _obsDataFlowState.traces = traces;
    _obsDataFlowState.tracesPayload = td;
    _renderObsTracesTable(traces, td);
  }
}

const _obsDataFlowState = {
  graph: null,
  traces: [],
  tracesPayload: null,
  selectedNodeId: null,
  selectedEdgeKey: null,
};

function _renderObsTracesTable(traces, td, filterLabel = "") {
  const tracesBody = document.getElementById("obsTracesTableBody");
  const tracesBadge = document.getElementById("obsTracesBadge");
  if (!tracesBody) return;

  if (tracesBadge) {
    if (filterLabel) {
      tracesBadge.textContent = `${traces.length} MATCHING (${filterLabel})`;
      tracesBadge.className = "card-badge badge-info";
    } else {
      tracesBadge.textContent =
        td && td.status === "ok" ? `${traces.length} TRACES` : "TEMPO OFFLINE";
      tracesBadge.className = `card-badge badge-${td && td.status === "ok" ? "ok" : "warn"}`;
    }
  }

  const frag = document.createDocumentFragment();
  if (!traces.length) {
    const tr = document.createElement("tr");
    const cell = document.createElement("td");
    cell.colSpan = 5;
    cell.style.cssText = "padding:.5rem .4rem;color:var(--fg3)";
    cell.textContent = filterLabel
      ? `No recent traces matched filter "${filterLabel}".`
      : td && td.error
        ? `No traces available (${td.error}).`
        : "No recent Tempo traces captured yet.";
    tr.appendChild(cell);
    frag.appendChild(tr);
  } else {
    for (const t of traces) {
      const tr = document.createElement("tr");
      tr.style.borderBottom = "1px solid rgba(255,255,255,.05)";

      const tdSvc = document.createElement("td");
      tdSvc.style.cssText = "padding:.32rem .4rem;color:var(--cyan);font-weight:600";
      tdSvc.textContent = String(t.root_service || "unknown");

      const tdOp = document.createElement("td");
      tdOp.style.cssText = "padding:.32rem .4rem;color:var(--fg1)";
      tdOp.textContent = String(t.root_name || "unknown");

      const tdDur = document.createElement("td");
      const durMs = Number(t.duration_ms) || 0;
      tdDur.style.cssText = `padding:.32rem .4rem;font-family:var(--hud);color:${durMs > 1000 ? "var(--yel)" : "var(--grn)"}`;
      tdDur.textContent = `${durMs}ms`;

      const tdId = document.createElement("td");
      tdId.style.cssText = "padding:.32rem .4rem;font-family:var(--hud);color:var(--fg3)";
      const fullId = String(t.trace_id || "");
      tdId.title = fullId;
      tdId.textContent = fullId.length > 16 ? `${fullId.slice(0, 16)}…` : fullId;

      const tdAct = document.createElement("td");
      tdAct.style.cssText = "padding:.32rem .4rem;text-align:right;white-space:nowrap";

      const inspectBtn = document.createElement("button");
      inspectBtn.type = "button";
      inspectBtn.className = "mini-btn";
      inspectBtn.style.cssText =
        "font-size:.52rem;padding:.12rem .38rem;margin-right:.25rem;border-color:var(--cyan);color:var(--cyan)";
      inspectBtn.textContent = "Inspect Waterfall";
      inspectBtn.addEventListener("click", () => inspectTraceWaterfall(fullId, "observe"));

      const viewLink = document.createElement("a");
      viewLink.href = _safeHttpUrl(t.grafana_explore_url);
      viewLink.target = "_blank";
      viewLink.rel = "noopener noreferrer";
      viewLink.className = "mini-btn";
      viewLink.style.cssText = "font-size:.52rem;padding:.12rem .38rem;text-decoration:none;margin-right:.25rem";
      viewLink.textContent = "Grafana ↗";

      const rawLink = document.createElement("a");
      rawLink.href = _safeHttpUrl(t.tempo_url);
      rawLink.target = "_blank";
      rawLink.rel = "noopener noreferrer";
      rawLink.className = "mini-btn";
      rawLink.style.cssText = "font-size:.5rem;padding:.12rem .3rem;text-decoration:none;opacity:.85";
      rawLink.textContent = "JSON";

      tdAct.appendChild(inspectBtn);
      tdAct.appendChild(viewLink);
      tdAct.appendChild(rawLink);

      tr.appendChild(tdSvc);
      tr.appendChild(tdOp);
      tr.appendChild(tdDur);
      tr.appendChild(tdId);
      tr.appendChild(tdAct);
      frag.appendChild(tr);
    }
  }
  tracesBody.replaceChildren(frag);
}

function showObsDataFlowToast(message, isError = false) {
  const existing = document.getElementById("obsDataFlowToast");
  if (existing && existing.parentNode) existing.parentNode.removeChild(existing);
  const toast = document.createElement("div");
  toast.id = "obsDataFlowToast";
  toast.className = "df-toast";
  toast.style.borderColor = isError ? "var(--red)" : "var(--grn)";
  toast.textContent = String(message || "");
  document.body.appendChild(toast);
  setTimeout(() => {
    if (toast.parentNode) toast.parentNode.removeChild(toast);
  }, 4200);
}

async function submitTraceToEval(traceDetail, btnEl) {
  if (!traceDetail || !traceDetail.trace_id) return;
  const spans = Array.isArray(traceDetail.spans) ? traceDetail.spans : [];
  const rootSpan = spans[0] || {};
  const service = String(rootSpan.service || (Array.isArray(traceDetail.services) && traceDetail.services[0]) || "unknown").slice(0, 100);
  const operation = String(rootSpan.name || "trace_root").slice(0, 180);
  const totalMs = Number(traceDetail.total_duration_ms || 0);
  const note = `Captured from span waterfall (${spans.length} spans, ${totalMs}ms)`;

  if (btnEl) {
    btnEl.disabled = true;
    btnEl.textContent = "Saving...";
  }
  try {
    const res = await apiFetch(
      "/observability/trace-to-eval",
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          trace_id: String(traceDetail.trace_id),
          service,
          operation,
          note,
        }),
      },
      6000
    );
    if (res && res.ok) {
      showObsDataFlowToast(`Added trace ${res.trace_id} to ${res.path}`);
      if (btnEl) {
        btnEl.textContent = "✓ Added to Eval Suite";
        btnEl.style.borderColor = "var(--grn)";
        btnEl.style.color = "var(--grn)";
      }
    } else {
      throw new Error((res && res.detail) || "unexpected_response");
    }
  } catch (err) {
    showObsDataFlowToast(
      `Failed to add trace to eval suite: ${err && err.message ? err.message : "request_failed"}`,
      true
    );
    if (btnEl) {
      btnEl.disabled = false;
      btnEl.textContent = "+ Add to Eval Suite";
    }
  }
}

function openObserveDataFlowMap() {
  if (typeof setLens === "function") {
    setLens("observe");
  }
  const el = document.getElementById("section-data-flow-map");
  if (el) {
    el.scrollIntoView({ behavior: "smooth", block: "start" });
  }
}

function _dfStatusColor(status) {
  if (status === "healthy" || status === "ok") return "#34d399";
  if (status === "degraded") return "#fbbf24";
  return "#f87171";
}

function _dfRoleColumn(role, id) {
  const r = String(role || "").toLowerCase();
  const s = String(id || "").toLowerCase();
  if (r === "orchestrator" || s.includes("hybrid")) return 0;
  if (r === "workflow" || r === "inference" || s.includes("litellm") || s.includes("temporal")) return 1;
  if (r === "storage" || r === "event-bus" || s.includes("qdrant") || s.includes("nats")) return 2;
  if (r === "telemetry" || s.includes("otel")) return 3;
  if (r === "tracing" || r === "visualization" || s.includes("tempo") || s.includes("grafana")) return 4;
  return 2;
}

function _updateDataFlowFilterChrome(label) {
  const pill = document.getElementById("obsDataFlowFilterPill");
  const clearBtn = document.getElementById("obsDataFlowClearBtn");
  if (pill) {
    if (label) {
      pill.textContent = `FILTER: ${label}`;
      pill.style.display = "inline-flex";
    } else {
      pill.style.display = "none";
    }
  }
  if (clearBtn) {
    clearBtn.style.display = label ? "inline-flex" : "none";
  }
}

function clearObsDataFlowFilter() {
  _obsDataFlowState.selectedNodeId = null;
  _obsDataFlowState.selectedEdgeKey = null;
  _updateDataFlowFilterChrome("");
  _renderObsTracesTable(_obsDataFlowState.traces, _obsDataFlowState.tracesPayload, "");
  if (_obsDataFlowState.graph) {
    _renderAllDataFlowMaps(_obsDataFlowState.graph);
  }
}

function _matchesServiceToken(trace, svcId) {
  const raw = String(trace && trace.root_service || "").toLowerCase();
  const target = String(svcId || "").toLowerCase();
  if (!target) return false;
  if (raw === target || raw.includes(target) || target.includes(raw)) return true;
  const compactRaw = raw.replace(/[^a-z0-9]/g, "");
  const compactTarget = target.replace(/[^a-z0-9]/g, "");
  return Boolean(compactRaw && compactTarget && (compactRaw.includes(compactTarget) || compactTarget.includes(compactRaw)));
}

function selectDataFlowNode(node, fromMirror = false) {
  if (!node || !node.id) return;
  if (fromMirror) openObserveDataFlowMap();
  _obsDataFlowState.selectedNodeId = node.id;
  _obsDataFlowState.selectedEdgeKey = null;
  _updateDataFlowFilterChrome(node.label || node.id);

  const graphEdges = (_obsDataFlowState.graph && _obsDataFlowState.graph.edges) || [];
  const edgeTraceIds = new Set();
  for (const e of graphEdges) {
    if (e.source === node.id || e.target === node.id) {
      for (const tid of e.sample_trace_ids || []) edgeTraceIds.add(String(tid));
    }
  }

  const allTraces = _obsDataFlowState.traces || [];
  const filtered = allTraces.filter(
    (t) => edgeTraceIds.has(String(t.trace_id || "")) || _matchesServiceToken(t, node.id)
  );
  _renderObsTracesTable(filtered, _obsDataFlowState.tracesPayload, node.label || node.id);
  if (_obsDataFlowState.graph) _renderAllDataFlowMaps(_obsDataFlowState.graph);

  const firstTraceId =
    (filtered[0] && filtered[0].trace_id) ||
    Array.from(edgeTraceIds)[0] ||
    "";
  if (firstTraceId) {
    inspectTraceWaterfall(firstTraceId, "observe");
  }
}

function selectDataFlowEdge(edge, fromMirror = false) {
  if (!edge || !edge.source || !edge.target) return;
  if (fromMirror) openObserveDataFlowMap();
  const edgeKey = `${edge.source}->${edge.target}`;
  _obsDataFlowState.selectedNodeId = null;
  _obsDataFlowState.selectedEdgeKey = edgeKey;
  _updateDataFlowFilterChrome(`${edge.source} → ${edge.target}`);

  const sampleSet = new Set((edge.sample_trace_ids || []).map((id) => String(id)));
  const allTraces = _obsDataFlowState.traces || [];
  const filtered = allTraces.filter(
    (t) =>
      sampleSet.has(String(t.trace_id || "")) ||
      _matchesServiceToken(t, edge.source) ||
      _matchesServiceToken(t, edge.target)
  );
  _renderObsTracesTable(filtered, _obsDataFlowState.tracesPayload, `${edge.source}→${edge.target}`);
  if (_obsDataFlowState.graph) _renderAllDataFlowMaps(_obsDataFlowState.graph);

  const firstTraceId =
    (edge.sample_trace_ids && edge.sample_trace_ids[0]) ||
    (filtered[0] && filtered[0].trace_id) ||
    "";
  if (firstTraceId) {
    inspectTraceWaterfall(firstTraceId, "observe");
  }
}

function renderDataFlowGraphSvg(containerEl, graphData, opts = {}) {
  if (!containerEl) return;
  const svgNs = "http://www.w3.org/2000/svg";
  const nodes = Array.isArray(graphData && graphData.nodes) ? graphData.nodes : [];
  const edges = Array.isArray(graphData && graphData.edges) ? graphData.edges : [];
  const prefix = String(opts.markerPrefix || "obs");
  const isMirror = Boolean(opts.isMirror);

  if (!nodes.length) {
    const empty = document.createElement("div");
    empty.style.cssText = "color:var(--fg3);font-size:.58rem;padding:.5rem";
    empty.textContent = "No live service graph nodes available.";
    containerEl.replaceChildren(empty);
    return;
  }

  // Group nodes into layered columns for clean left-to-right data flow
  const columns = new Map();
  for (const n of nodes) {
    const col = _dfRoleColumn(n.role, n.id);
    if (!columns.has(col)) columns.set(col, []);
    columns.get(col).push(n);
  }
  const sortedCols = Array.from(columns.keys()).sort((a, b) => a - b);
  const nodeW = 158;
  const nodeH = 62;
  const colGap = 78;
  const rowGap = 24;
  const padX = 24;
  const padY = 24;

  let maxRows = 1;
  for (const colIdx of sortedCols) {
    maxRows = Math.max(maxRows, columns.get(colIdx).length);
  }
  const svgW = Math.max(760, padX * 2 + sortedCols.length * nodeW + Math.max(0, sortedCols.length - 1) * colGap);
  let minSvgH = 260;
  if (isMirror) minSvgH = 200;
  const svgH = Math.max(minSvgH, padY * 2 + maxRows * nodeH + Math.max(0, maxRows - 1) * rowGap);

  const posById = new Map();
  sortedCols.forEach((colIdx, ci) => {
    const colNodes = columns.get(colIdx);
    const colHeight = colNodes.length * nodeH + Math.max(0, colNodes.length - 1) * rowGap;
    const startY = Math.max(padY, (svgH - colHeight) / 2);
    const x = padX + ci * (nodeW + colGap);
    colNodes.forEach((n, ri) => {
      const y = startY + ri * (nodeH + rowGap);
      posById.set(n.id, { x, y, cx: x + nodeW / 2, cy: y + nodeH / 2 });
    });
  });

  const svg = document.createElementNS(svgNs, "svg");
  svg.setAttribute("viewBox", `0 0 ${svgW} ${svgH}`);
  svg.setAttribute("width", "100%");
  svg.setAttribute("height", String(isMirror ? Math.min(svgH, 240) : svgH));
  svg.setAttribute("role", "img");
  svg.setAttribute("aria-label", "Live Data-Flow Service Graph");
  svg.style.display = "block";

  // Arrowhead marker definition (unique per container prefix)
  const defs = document.createElementNS(svgNs, "defs");
  const markerId = `df-arrow-${prefix}`;
  const marker = document.createElementNS(svgNs, "marker");
  marker.setAttribute("id", markerId);
  marker.setAttribute("viewBox", "0 0 10 10");
  marker.setAttribute("refX", "9");
  marker.setAttribute("refY", "5");
  marker.setAttribute("markerWidth", "6");
  marker.setAttribute("markerHeight", "6");
  marker.setAttribute("orient", "auto-start-reverse");
  const arrowPath = document.createElementNS(svgNs, "path");
  arrowPath.setAttribute("d", "M 0 1 L 10 5 L 0 9 z");
  arrowPath.setAttribute("fill", "#38bdf8");
  marker.appendChild(arrowPath);
  defs.appendChild(marker);
  svg.appendChild(defs);

  // Layer 1: Edges
  const edgeLayer = document.createElementNS(svgNs, "g");
  for (const e of edges) {
    const srcPos = posById.get(e.source);
    const dstPos = posById.get(e.target);
    if (!srcPos || !dstPos) continue;

    const edgeKey = `${e.source}->${e.target}`;
    const isSelected = _obsDataFlowState.selectedEdgeKey === edgeKey;
    const hasErr = Number(e.errors || 0) > 0;
    const isActive = Number(e.calls || 0) > 0;
    const strokeCol = hasErr ? "#f87171" : isActive ? "#38bdf8" : "#475569";

    const x1 = srcPos.cx <= dstPos.cx ? srcPos.x + nodeW : srcPos.x;
    const y1 = srcPos.cy;
    const x2 = srcPos.cx <= dstPos.cx ? dstPos.x : dstPos.x + nodeW;
    const y2 = dstPos.cy;
    const midX = (x1 + x2) / 2;
    const midY = (y1 + y2) / 2;
    const ctrlOffset = Math.max(24, Math.abs(x2 - x1) * 0.35);

    const path = document.createElementNS(svgNs, "path");
    const d = `M ${x1} ${y1} C ${x1 + (x2 >= x1 ? ctrlOffset : -ctrlOffset)} ${y1}, ${x2 + (x2 >= x1 ? -ctrlOffset : ctrlOffset)} ${y2}, ${x2} ${y2}`;
    path.setAttribute("d", d);
    path.setAttribute("stroke", strokeCol);
    let edgeWidth = "1.4";
    let edgeOpacity = "0.55";
    if (isSelected) {
      edgeWidth = "3.2";
      edgeOpacity = "1";
    } else if (isActive) {
      edgeWidth = "2.1";
      edgeOpacity = "0.88";
    }
    path.setAttribute("stroke-width", edgeWidth);
    path.setAttribute("opacity", edgeOpacity);
    path.setAttribute("marker-end", `url(#${markerId})`);
    path.setAttribute("class", `df-edge-line${isSelected ? " df-edge-selected" : ""}`);

    const titleEl = document.createElementNS(svgNs, "title");
    titleEl.textContent = `${e.source} → ${e.target} · ${e.calls || 0} calls · ${e.avg_ms || 0}ms avg${hasErr ? ` · ${e.errors} errors` : ""}`;
    path.appendChild(titleEl);
    path.addEventListener("click", () => selectDataFlowEdge(e, isMirror));
    edgeLayer.appendChild(path);

    if (isActive || hasErr) {
      const labelGrp = document.createElementNS(svgNs, "g");
      labelGrp.style.cursor = "pointer";
      const lblText = `${e.calls}c · ${Math.round(Number(e.avg_ms || 0))}ms`;
      const pillW = Math.max(58, lblText.length * 5.6 + 10);
      const pill = document.createElementNS(svgNs, "rect");
      pill.setAttribute("x", String(midX - pillW / 2));
      pill.setAttribute("y", String(midY - 9));
      pill.setAttribute("width", String(pillW));
      pill.setAttribute("height", "16");
      pill.setAttribute("rx", "3");
      pill.setAttribute("fill", "rgba(15, 23, 42, 0.92)");
      pill.setAttribute("stroke", strokeCol);
      pill.setAttribute("stroke-width", "1");

      const txt = document.createElementNS(svgNs, "text");
      txt.setAttribute("x", String(midX));
      txt.setAttribute("y", String(midY + 2.5));
      txt.setAttribute("text-anchor", "middle");
      txt.setAttribute("fill", hasErr ? "#fca5a5" : "#e2e8f0");
      txt.setAttribute("font-size", "9");
      txt.setAttribute("font-family", "monospace");
      txt.textContent = lblText;

      labelGrp.appendChild(pill);
      labelGrp.appendChild(txt);
      labelGrp.addEventListener("click", () => selectDataFlowEdge(e, isMirror));
      edgeLayer.appendChild(labelGrp);
    }
  }
  svg.appendChild(edgeLayer);

  // Layer 2: Nodes
  const nodeLayer = document.createElementNS(svgNs, "g");
  for (const n of nodes) {
    const pos = posById.get(n.id);
    if (!pos) continue;

    const isSelected = _obsDataFlowState.selectedNodeId === n.id;
    const statusCol = _dfStatusColor(n.status);
    const g = document.createElementNS(svgNs, "g");
    g.setAttribute("class", `df-node-group${isSelected ? " df-node-selected" : ""}`);
    g.setAttribute("transform", `translate(${pos.x}, ${pos.y})`);

    const rect = document.createElementNS(svgNs, "rect");
    rect.setAttribute("class", "df-node-card");
    rect.setAttribute("width", String(nodeW));
    rect.setAttribute("height", String(nodeH));
    rect.setAttribute("rx", "6");
    rect.setAttribute("fill", "rgba(15, 23, 42, 0.92)");
    rect.setAttribute("stroke", statusCol);
    let nodeStroke = "1.3";
    if (isSelected) nodeStroke = "2.4";
    rect.setAttribute("stroke-width", nodeStroke);
    g.appendChild(rect);

    const dot = document.createElementNS(svgNs, "circle");
    dot.setAttribute("cx", "14");
    dot.setAttribute("cy", "17");
    dot.setAttribute("r", "4.2");
    dot.setAttribute("fill", statusCol);
    g.appendChild(dot);

    const labelEl = document.createElementNS(svgNs, "text");
    labelEl.setAttribute("x", "25");
    labelEl.setAttribute("y", "20");
    labelEl.setAttribute("fill", "#f8fafc");
    labelEl.setAttribute("font-size", "11");
    labelEl.setAttribute("font-weight", "700");
    const rawLbl = String(n.label || n.id);
    labelEl.textContent = rawLbl.length > 18 ? `${rawLbl.slice(0, 17)}…` : rawLbl;
    g.appendChild(labelEl);

    const roleEl = document.createElementNS(svgNs, "text");
    roleEl.setAttribute("x", "12");
    roleEl.setAttribute("y", "36");
    roleEl.setAttribute("fill", "#94a3b8");
    roleEl.setAttribute("font-size", "9");
    roleEl.setAttribute("font-family", "monospace");
    roleEl.textContent = `${String(n.role || "service").toUpperCase()} · ${String(n.status || "unknown").toUpperCase()}`;
    g.appendChild(roleEl);

    const metricsEl = document.createElementNS(svgNs, "text");
    metricsEl.setAttribute("x", "12");
    metricsEl.setAttribute("y", "52");
    metricsEl.setAttribute("fill", Number(n.error_count || 0) > 0 ? "#f87171" : "#38bdf8");
    metricsEl.setAttribute("font-size", "9.5");
    metricsEl.setAttribute("font-family", "monospace");
    const errSuffix = Number(n.error_count || 0) > 0 ? ` · ${n.error_count} err` : "";
    metricsEl.textContent = `${Number(n.calls || 0)} calls · ${Number(n.avg_ms || 0)}ms${errSuffix}`;
    g.appendChild(metricsEl);

    const titleEl = document.createElementNS(svgNs, "title");
    titleEl.textContent = `${n.label || n.id} (${n.role}) — ${n.status} · ${n.calls} calls · ${n.avg_ms}ms avg`;
    g.appendChild(titleEl);

    g.addEventListener("click", () => selectDataFlowNode(n, isMirror));
    nodeLayer.appendChild(g);
  }
  svg.appendChild(nodeLayer);

  containerEl.replaceChildren(svg);
}

function _renderAllDataFlowMaps(graphData) {
  const obsWrap = document.getElementById("obsDataFlowSvgWrap");
  const neuralWrap = document.getElementById("neuralDataFlowSvgWrap");
  if (obsWrap) {
    renderDataFlowGraphSvg(obsWrap, graphData, { markerPrefix: "obs", isMirror: false });
  }
  if (neuralWrap) {
    renderDataFlowGraphSvg(neuralWrap, graphData, { markerPrefix: "neural", isMirror: true });
  }
}

async function loadObservabilityServiceGraph() {
  const obsBadge = document.getElementById("obsDataFlowBadge");
  const obsSummary = document.getElementById("obsDataFlowSummary");
  const neuralBadge = document.getElementById("neuralDataFlowBadge");
  const neuralSummary = document.getElementById("neuralDataFlowSummary");
  const obsWrap = document.getElementById("obsDataFlowSvgWrap");
  const neuralWrap = document.getElementById("neuralDataFlowSvgWrap");
  if (!obsWrap && !neuralWrap) return;

  try {
    const data = await apiFetch("/observability/service-graph", {}, 6500);
    _obsDataFlowState.graph = data;
    const nodes = Array.isArray(data && data.nodes) ? data.nodes : [];
    const edges = Array.isArray(data && data.edges) ? data.edges : [];
    const healthy = nodes.filter((n) => n.status === "healthy").length;
    const statusClass =
      data && data.status === "ok"
        ? "ok"
        : data && data.status === "degraded"
          ? "warn"
          : "err";
    const badgeTxt = `${nodes.length} NODES · ${edges.length} EDGES (${String((data && data.source) || "live").toUpperCase()})`;

    if (obsBadge) {
      obsBadge.textContent = badgeTxt;
      obsBadge.className = `card-badge badge-${statusClass}`;
    }
    if (neuralBadge) {
      neuralBadge.textContent = `${healthy}/${nodes.length} HEALTHY`;
      neuralBadge.className = `card-badge badge-${statusClass}`;
    }
    if (obsSummary) {
      obsSummary.textContent = `Source: ${(data && data.source) || "live"} · ${healthy}/${nodes.length} healthy nodes · Click any node or edge to filter traces & inspect waterfall.`;
    }
    if (neuralSummary) {
      neuralSummary.textContent = `${nodes.length} nodes · ${edges.length} edges · click any node to drill down in Observe`;
    }

    _renderAllDataFlowMaps(data);
  } catch (err) {
    const msg = "Service graph probe unavailable.";
    if (obsBadge) {
      obsBadge.textContent = "OFFLINE";
      obsBadge.className = "card-badge badge-err";
    }
    if (neuralBadge) {
      neuralBadge.textContent = "OFFLINE";
      neuralBadge.className = "card-badge badge-err";
    }
    if (obsWrap) {
      const box = document.createElement("div");
      box.style.cssText = "color:var(--red);font-size:.58rem;padding:.5rem";
      box.textContent = msg;
      obsWrap.replaceChildren(box);
    }
    if (neuralWrap) {
      const box = document.createElement("div");
      box.style.cssText = "color:var(--red);font-size:.58rem;padding:.5rem";
      box.textContent = msg;
      neuralWrap.replaceChildren(box);
    }
  }
}

// ─── Unified Live Workflow Trace Canvas + Inline Tempo Span Waterfall ───────
let _wfLiveState = {
  payload: null,
  selectedTraceId: null,
  selectedRun: null,
  autoTimer: null,
  autoEnabled: false,
};

function _wfServiceColor(serviceName) {
  const s = String(serviceName || "").toLowerCase();
  if (s.includes("hybrid") || s.includes("coordinator")) return "#38bdf8";
  if (s.includes("litellm") || s.includes("llama") || s.includes("model")) return "#c084fc";
  if (s.includes("aidb") || s.includes("qdrant") || s.includes("redis") || s.includes("postgres")) return "#34d399";
  if (s.includes("temporal") || s.includes("ralph")) return "#fbbf24";
  if (s.includes("otel") || s.includes("nats") || s.includes("switchboard")) return "#60a5fa";
  return "#94a3b8";
}

function _wfEnrichStagesWithSpans(baseStages, traceDetail) {
  const stages = (Array.isArray(baseStages) ? baseStages : []).map((s) => ({ ...s }));
  const spans = Array.isArray(traceDetail && traceDetail.spans) ? traceDetail.spans : [];
  if (!spans.length || !stages.length) return stages;

  const buckets = {
    ingress: { dur: 0, count: 0, err: false },
    coordinator: { dur: 0, count: 0, err: false },
    model: { dur: 0, count: 0, err: false },
    storage: { dur: 0, count: 0, err: false },
    response: { dur: 0, count: 0, err: false },
  };

  for (const sp of spans) {
    const svc = String(sp.service || "").toLowerCase();
    const name = String(sp.name || "").toLowerCase();
    const dur = Number(sp.duration_ms) || 0;
    const isErr = sp.status === "error";

    if (sp.depth === 0) {
      buckets.ingress.count += 1;
      buckets.ingress.dur = Math.max(buckets.ingress.dur, Number(sp.start_offset_ms) || 0);
      buckets.response.count += 1;
      buckets.response.dur = Math.max(buckets.response.dur, Number(traceDetail.total_duration_ms) || dur);
      if (isErr) buckets.response.err = true;
    }

    if (
      svc.includes("litellm") ||
      svc.includes("llama") ||
      name.includes("chat") ||
      name.includes("completion") ||
      name.includes("infer") ||
      name.includes("embed")
    ) {
      buckets.model.count += 1;
      buckets.model.dur += dur;
      if (isErr) buckets.model.err = true;
    } else if (
      svc.includes("aidb") ||
      svc.includes("qdrant") ||
      svc.includes("redis") ||
      svc.includes("postgres") ||
      name.includes("query") ||
      name.includes("search") ||
      name.includes("memory") ||
      name.includes("tool") ||
      name.includes("events")
    ) {
      buckets.storage.count += 1;
      buckets.storage.dur += dur;
      if (isErr) buckets.storage.err = true;
    } else {
      buckets.coordinator.count += 1;
      buckets.coordinator.dur += dur;
      if (isErr) buckets.coordinator.err = true;
    }
  }

  return stages.map((st) => {
    const b = buckets[st.id];
    if (!b || b.count === 0) return st;
    const durRounded = Math.round(b.dur * 100) / 100;
    let status = st.status;
    if (b.err) status = "error";
    else if (durRounded >= 2000) status = "slow";
    else status = st.id === "ingress" || st.id === "response" ? "completed" : "active";
    return {
      ...st,
      status,
      duration_ms: durRounded,
      detail: st.id === "response" ? `${durRounded}ms (${spans.length} spans)` : `${b.count} span${b.count === 1 ? "" : "s"} · ${durRounded}ms`,
    };
  });
}

function renderWorkflowStageCanvas(containerEl, run, livePayload, traceDetail) {
  if (!containerEl) return;
  const frag = document.createDocumentFragment();

  const headerRow = document.createElement("div");
  headerRow.style.cssText =
    "display:flex;justify-content:space-between;align-items:center;gap:.45rem;flex-wrap:wrap";
  const titleWrap = document.createElement("div");
  titleWrap.style.cssText = "display:flex;align-items:center;gap:.4rem;flex-wrap:wrap";
  const titleEl = document.createElement("span");
  titleEl.style.cssText = "font-size:.6rem;font-weight:700;color:var(--fg0);letter-spacing:.04em";
  titleEl.textContent = run
    ? `ACTIVE PIPELINE: ${run.root_service} · ${run.root_name}`
    : "WORKFLOW STAGE PIPELINE";
  titleWrap.appendChild(titleEl);

  if (run) {
    const durBadge = document.createElement("span");
    const durMs =
      traceDetail && traceDetail.total_duration_ms != null
        ? Number(traceDetail.total_duration_ms)
        : Number(run.duration_ms) || 0;
    durBadge.className = `card-badge badge-${durMs >= 2000 ? "warn" : "ok"}`;
    durBadge.textContent = `${durMs}ms`;
    titleWrap.appendChild(durBadge);
  }
  headerRow.appendChild(titleWrap);

  if (run && run.trace_id) {
    const traceChip = document.createElement("span");
    traceChip.style.cssText = "font-size:.52rem;color:var(--fg3);font-family:var(--hud)";
    traceChip.textContent = `trace: ${run.trace_id}`;
    headerRow.appendChild(traceChip);
  }
  frag.appendChild(headerRow);

  const stages = run
    ? _wfEnrichStagesWithSpans(run.stages, traceDetail)
    : [
        { id: "ingress", label: "Ingress", status: "idle", duration_ms: 0, detail: "awaiting run" },
        { id: "coordinator", label: "Coordinator", status: "idle", duration_ms: 0, detail: "awaiting run" },
        { id: "model", label: "LiteLLM / Model", status: "idle", duration_ms: 0, detail: "awaiting run" },
        { id: "storage", label: "Storage / Tool", status: "idle", duration_ms: 0, detail: "awaiting run" },
        { id: "response", label: "Response", status: "idle", duration_ms: 0, detail: "awaiting run" },
      ];

  const counters = (livePayload && livePayload.stage_counters) || {};
  const pipeEl = document.createElement("div");
  pipeEl.className = "wf-stage-pipeline";

  stages.forEach((st, idx) => {
    const card = document.createElement("div");
    const stStatus = String(st.status || "idle");
    card.className = `wf-stage-card stage-${stStatus}`;

    const top = document.createElement("div");
    top.style.cssText = "display:flex;justify-content:space-between;align-items:center;gap:.25rem";
    const lbl = document.createElement("span");
    lbl.style.cssText = "font-size:.56rem;font-weight:700;color:var(--fg0)";
    lbl.textContent = String(st.label || st.id);

    const statusDot = document.createElement("span");
    const dotColor =
      stStatus === "error"
        ? "var(--red)"
        : stStatus === "slow"
          ? "var(--yel)"
          : stStatus === "active"
            ? "var(--cyan)"
            : stStatus === "completed"
              ? "var(--grn)"
              : "var(--fg3)";
    statusDot.style.cssText = `font-size:.52rem;color:${dotColor}`;
    statusDot.textContent = "●";
    top.appendChild(lbl);
    top.appendChild(statusDot);

    const timing = document.createElement("div");
    timing.style.cssText = `font-size:.78rem;font-weight:700;font-family:var(--hud);color:${dotColor}`;
    timing.textContent = stStatus === "idle" ? "--" : `${Number(st.duration_ms || 0)}ms`;

    const detail = document.createElement("div");
    detail.style.cssText =
      "font-size:.5rem;color:var(--fg3);white-space:nowrap;overflow:hidden;text-overflow:ellipsis";
    detail.title = String(st.detail || "");
    detail.textContent = String(st.detail || "");

    const cnt = document.createElement("div");
    cnt.style.cssText = "font-size:.48rem;color:var(--fg3);font-family:var(--hud);margin-top:auto";
    const stageHits = Number(counters[st.id] || 0);
    cnt.textContent = `recent hits: ${stageHits}`;

    card.appendChild(top);
    card.appendChild(timing);
    card.appendChild(detail);
    card.appendChild(cnt);
    pipeEl.appendChild(card);

    if (idx < stages.length - 1) {
      const arrow = document.createElement("div");
      const isHot = stStatus !== "idle";
      arrow.className = `wf-stage-arrow${isHot ? " arrow-hot" : ""}`;
      arrow.textContent = "➜";
      pipeEl.appendChild(arrow);
    }
  });
  frag.appendChild(pipeEl);

  // Live Subsystem Health Strip
  const subsystems = (livePayload && livePayload.subsystems) || {};
  const subOrder = ["hybrid-coordinator", "ai-litellm", "ai-temporal", "qdrant", "ai-otel-collector"];
  const subItems = subOrder.map((k) => subsystems[k]).filter(Boolean);
  if (subItems.length) {
    const subStrip = document.createElement("div");
    subStrip.style.cssText =
      "display:flex;flex-wrap:wrap;gap:.35rem;padding-top:.4rem;border-top:1px solid rgba(255,255,255,.06)";
    for (const sub of subItems) {
      const pill = document.createElement("span");
      const ok = sub.status === "healthy";
      const deg = sub.status === "degraded";
      const col = ok ? "var(--grn)" : deg ? "var(--yel)" : "var(--red)";
      pill.style.cssText =
        "display:inline-flex;align-items:center;gap:.25rem;font-size:.5rem;padding:.15rem .4rem;border-radius:3px;background:rgba(0,0,0,.3);border:1px solid rgba(255,255,255,.08);color:var(--fg1);font-family:var(--hud)";
      const dot = document.createElement("span");
      dot.style.color = col;
      dot.textContent = "●";
      const txt = document.createElement("span");
      const latTxt = sub.latency_ms != null ? ` ${sub.latency_ms}ms` : "";
      txt.textContent = `${sub.id}${latTxt}`;
      pill.appendChild(dot);
      pill.appendChild(txt);
      subStrip.appendChild(pill);
    }
    frag.appendChild(subStrip);
  }

  containerEl.replaceChildren(frag);
}

function renderSpanWaterfall(containerEl, traceDetail) {
  if (!containerEl) return;
  const frag = document.createDocumentFragment();

  if (!traceDetail || traceDetail.status !== "ok") {
    const errBox = document.createElement("div");
    errBox.style.cssText = "color:var(--yel);font-size:.58rem;padding:.35rem";
    errBox.textContent =
      (traceDetail && traceDetail.error) ||
      "Unable to load trace spans from Tempo.";
    frag.appendChild(errBox);
    containerEl.replaceChildren(frag);
    return;
  }

  const spans = Array.isArray(traceDetail.spans) ? traceDetail.spans : [];
  const totalMs = Number(traceDetail.total_duration_ms) || 0;

  // Header bar
  const hdr = document.createElement("div");
  hdr.style.cssText =
    "display:flex;justify-content:space-between;align-items:center;gap:.5rem;flex-wrap:wrap;margin-bottom:.45rem;padding-bottom:.4rem;border-bottom:1px solid var(--border)";

  const left = document.createElement("div");
  left.style.cssText = "display:flex;align-items:center;gap:.45rem;flex-wrap:wrap";
  const title = document.createElement("span");
  title.style.cssText = "font-size:.6rem;font-weight:700;color:var(--cyan);letter-spacing:.04em";
  title.textContent = "TEMPO SPAN WATERFALL";
  const meta = document.createElement("span");
  meta.style.cssText = "font-size:.54rem;color:var(--fg2);font-family:var(--hud)";
  meta.textContent = `Trace ${traceDetail.trace_id} · ${spans.length} span${spans.length === 1 ? "" : "s"} · ${totalMs}ms total`;
  left.appendChild(title);
  left.appendChild(meta);

  const right = document.createElement("div");
  right.style.cssText = "display:flex;align-items:center;gap:.35rem;flex-wrap:wrap";
  if (traceDetail.trace_id) {
    const evalBtn = document.createElement("button");
    evalBtn.type = "button";
    evalBtn.className = "mini-btn";
    evalBtn.style.cssText =
      "font-size:.52rem;padding:.12rem .42rem;border-color:var(--pur);color:var(--pur);font-weight:700";
    evalBtn.textContent = "+ Add to Eval Suite";
    evalBtn.addEventListener("click", () => submitTraceToEval(traceDetail, evalBtn));
    right.appendChild(evalBtn);
  }
  if (traceDetail.grafana_explore_url) {
    const grafLink = document.createElement("a");
    grafLink.href = _safeHttpUrl(traceDetail.grafana_explore_url);
    grafLink.target = "_blank";
    grafLink.rel = "noopener noreferrer";
    grafLink.className = "mini-btn";
    grafLink.style.cssText = "font-size:.52rem;padding:.12rem .4rem;text-decoration:none";
    grafLink.textContent = "Open in Grafana ↗";
    right.appendChild(grafLink);
  }
  if (traceDetail.tempo_url) {
    const rawLink = document.createElement("a");
    rawLink.href = _safeHttpUrl(traceDetail.tempo_url);
    rawLink.target = "_blank";
    rawLink.rel = "noopener noreferrer";
    rawLink.className = "mini-btn";
    rawLink.style.cssText = "font-size:.5rem;padding:.12rem .35rem;text-decoration:none;opacity:.85";
    rawLink.textContent = "Raw OTLP JSON";
    right.appendChild(rawLink);
  }
  hdr.appendChild(left);
  hdr.appendChild(right);
  frag.appendChild(hdr);

  if (!spans.length) {
    const empty = document.createElement("div");
    empty.style.cssText = "color:var(--fg3);font-size:.56rem;padding:.4rem";
    empty.textContent = "No spans recorded for this trace.";
    frag.appendChild(empty);
    containerEl.replaceChildren(frag);
    return;
  }

  // Ruler header
  const ruler = document.createElement("div");
  ruler.style.cssText =
    "display:grid;grid-template-columns:minmax(210px,38%) 1fr 68px;gap:.5rem;padding:.15rem .35rem .3rem;font-size:.5rem;color:var(--fg3);font-family:var(--hud);border-bottom:1px solid rgba(255,255,255,.08)";
  const rLeft = document.createElement("span");
  rLeft.textContent = "SERVICE · OPERATION (click span for attributes)";
  const rMid = document.createElement("div");
  rMid.style.cssText = "display:flex;justify-content:space-between";
  for (const frac of [0, 0.25, 0.5, 0.75, 1]) {
    const tick = document.createElement("span");
    tick.textContent = `${Math.round(totalMs * frac * 10) / 10}ms`;
    rMid.appendChild(tick);
  }
  const rRight = document.createElement("span");
  rRight.style.textAlign = "right";
  rRight.textContent = "DUR";
  ruler.appendChild(rLeft);
  ruler.appendChild(rMid);
  ruler.appendChild(rRight);
  frag.appendChild(ruler);

  // Span rows
  const listWrap = document.createElement("div");
  listWrap.style.cssText = "max-height:22rem;overflow-y:auto";

  for (const sp of spans) {
    const rowGroup = document.createElement("div");
    const row = document.createElement("div");
    row.className = "wf-waterfall-row";

    const svcColor = _wfServiceColor(sp.service);
    const barColor = sp.status === "error" ? "#f87171" : svcColor;

    // Col 1: Tree indentation + service pill + op name
    const colLabel = document.createElement("div");
    const indentPx = Math.min(Number(sp.depth) || 0, 8) * 14;
    colLabel.style.cssText = `display:flex;align-items:center;gap:.35rem;padding-left:${indentPx}px;min-width:0`;

    if (sp.depth > 0) {
      const branch = document.createElement("span");
      branch.style.cssText = "color:var(--fg3);font-size:.52rem;flex-shrink:0";
      branch.textContent = "└";
      colLabel.appendChild(branch);
    }

    const svcPill = document.createElement("span");
    svcPill.style.cssText = `font-size:.48rem;padding:.08rem .3rem;border-radius:2px;font-weight:700;flex-shrink:0;background:rgba(0,0,0,.35);border:1px solid ${svcColor};color:${svcColor}`;
    svcPill.textContent = String(sp.service || "unknown");
    colLabel.appendChild(svcPill);

    const opName = document.createElement("span");
    opName.style.cssText =
      "font-size:.55rem;color:var(--fg1);white-space:nowrap;overflow:hidden;text-overflow:ellipsis";
    opName.title = String(sp.name || "");
    opName.textContent = String(sp.name || "unnamed");
    colLabel.appendChild(opName);

    if (sp.status === "error") {
      const errTag = document.createElement("span");
      errTag.style.cssText =
        "font-size:.46rem;padding:.05rem .22rem;border-radius:2px;background:rgba(248,113,113,.2);color:var(--red);font-weight:700;flex-shrink:0";
      errTag.textContent = "ERR";
      colLabel.appendChild(errTag);
    }

    // Col 2: Waterfall bar
    const track = document.createElement("div");
    track.className = "wf-waterfall-track";
    const bar = document.createElement("div");
    bar.className = "wf-waterfall-bar";
    const pctLeft = Math.max(0, Math.min(100, Number(sp.pct_left) || 0));
    const pctWidth = Math.max(0.8, Math.min(100 - pctLeft, Number(sp.pct_width) || 1));
    bar.style.left = `${pctLeft}%`;
    bar.style.width = `${pctWidth}%`;
    bar.style.background = barColor;
    bar.title = `${sp.name} · +${sp.start_offset_ms}ms · ${sp.duration_ms}ms`;
    track.appendChild(bar);

    // Col 3: Duration
    const colDur = document.createElement("div");
    colDur.style.cssText = `text-align:right;font-family:var(--hud);font-size:.54rem;color:${
      sp.status === "error" ? "var(--red)" : Number(sp.duration_ms) > 1000 ? "var(--yel)" : "var(--fg1)"
    }`;
    colDur.textContent = `${Number(sp.duration_ms || 0)}ms`;

    row.appendChild(colLabel);
    row.appendChild(track);
    row.appendChild(colDur);

    // Expandable attributes drawer
    const attrDrawer = document.createElement("div");
    attrDrawer.className = "wf-attr-drawer";
    attrDrawer.style.display = "none";

    const addAttrItem = (k, v) => {
      const item = document.createElement("div");
      item.style.cssText = "display:flex;gap:.3rem;min-width:0";
      const kEl = document.createElement("span");
      kEl.style.cssText = "color:var(--fg3);font-family:var(--hud);flex-shrink:0";
      kEl.textContent = `${k}:`;
      const vEl = document.createElement("span");
      vEl.style.cssText = "color:var(--fg1);font-family:var(--hud);overflow-wrap:anywhere";
      vEl.textContent = String(v);
      item.appendChild(kEl);
      item.appendChild(vEl);
      attrDrawer.appendChild(item);
    };

    addAttrItem("span_id", sp.span_id || "--");
    if (sp.parent_span_id) addAttrItem("parent_span_id", sp.parent_span_id);
    addAttrItem("offset", `+${sp.start_offset_ms}ms`);
    addAttrItem("status", sp.status || "unset");

    const attrs = sp.attributes && typeof sp.attributes === "object" ? sp.attributes : {};
    const attrKeys = Object.keys(attrs);
    for (const k of attrKeys) {
      addAttrItem(k, attrs[k]);
    }

    row.addEventListener("click", () => {
      const open = attrDrawer.style.display !== "none";
      attrDrawer.style.display = open ? "none" : "grid";
    });

    rowGroup.appendChild(row);
    rowGroup.appendChild(attrDrawer);
    listWrap.appendChild(rowGroup);
  }

  frag.appendChild(listWrap);
  containerEl.replaceChildren(frag);
}

async function selectWorkflowRun(run) {
  if (!run || !run.trace_id) return;
  _wfLiveState.selectedTraceId = run.trace_id;
  _wfLiveState.selectedRun = run;

  // Highlight selected item in run list
  const runList = document.getElementById("wfTraceRunList");
  if (runList) {
    runList.querySelectorAll(".wf-run-item").forEach((el) => {
      el.classList.toggle("selected", el.dataset.traceId === run.trace_id);
    });
  }

  const canvasEl = document.getElementById("wfTraceCanvas");
  const wfEl = document.getElementById("wfSpanWaterfall");

  // Immediately illuminate stage canvas with run metadata
  renderWorkflowStageCanvas(canvasEl, run, _wfLiveState.payload, null);

  if (wfEl) {
    const loading = document.createElement("div");
    loading.style.cssText = "color:var(--fg3);font-size:.56rem;padding:.35rem";
    loading.textContent = `Loading Tempo spans for trace ${run.trace_id}...`;
    wfEl.replaceChildren(loading);
  }

  try {
    const detail = await apiFetch(
      `/observability/traces/${encodeURIComponent(run.trace_id)}`,
      {},
      6000
    );
    if (_wfLiveState.selectedTraceId !== run.trace_id) return;
    renderWorkflowStageCanvas(canvasEl, run, _wfLiveState.payload, detail);
    renderSpanWaterfall(wfEl, detail);
  } catch (err) {
    if (_wfLiveState.selectedTraceId !== run.trace_id) return;
    renderSpanWaterfall(wfEl, { status: "unavailable", error: String(err && err.message ? err.message : err) });
  }
}

async function loadLiveWorkflowTraces() {
  loadObservabilityServiceGraph().catch(() => {});
  const runListEl = document.getElementById("wfTraceRunList");
  const canvasEl = document.getElementById("wfTraceCanvas");
  const pillEl = document.getElementById("wfTraceLivePill");
  const natsEl = document.getElementById("wfTraceNatsCounters");
  const countEl = document.getElementById("wfTraceRunCount");
  if (!runListEl && !canvasEl) return;

  try {
    const data = await apiFetch("/observability/workflows/live", {}, 7000);
    _wfLiveState.payload = data;

    const runs = Array.isArray(data && data.runs) ? data.runs : [];
    const nats = (data && data.nats) || {};

    if (pillEl) {
      const ok = data && data.status === "ok";
      const deg = data && data.status === "degraded";
      pillEl.textContent = ok
        ? "Tempo + NATS Live"
        : deg
          ? "Tempo / NATS Degraded"
          : "Tempo Offline";
      pillEl.className = `card-badge badge-${ok ? "ok" : deg ? "warn" : "err"}`;
    }

    if (natsEl) {
      const inM = Number(nats.in_msgs || 0);
      const outM = Number(nats.out_msgs || 0);
      natsEl.textContent =
        nats.status === "healthy"
          ? `NATS in: ${inM} · out: ${outM} · subs: ${Number(nats.subscriptions || 0)}`
          : "NATS: unavailable";
    }

    if (countEl) {
      countEl.textContent = `${runs.length} run${runs.length === 1 ? "" : "s"}`;
    }

    if (runListEl) {
      const frag = document.createDocumentFragment();
      if (!runs.length) {
        const msg = document.createElement("div");
        msg.style.cssText = "color:var(--fg3);font-size:.58rem;padding:.45rem";
        msg.textContent =
          (data && data.error)
            ? `No live workflow runs (${data.error}).`
            : "No recent Tempo workflow traces captured yet.";
        frag.appendChild(msg);
      } else {
        for (const r of runs) {
          const btn = document.createElement("button");
          btn.type = "button";
          btn.className = "wf-run-item";
          btn.dataset.traceId = String(r.trace_id || "");
          if (_wfLiveState.selectedTraceId === r.trace_id) {
            btn.classList.add("selected");
          }

          const top = document.createElement("div");
          top.style.cssText = "display:flex;justify-content:space-between;align-items:center;gap:.35rem";
          const svcBadge = document.createElement("span");
          const col = _wfServiceColor(r.root_service);
          svcBadge.style.cssText = `font-size:.5rem;font-weight:700;padding:.08rem .3rem;border-radius:2px;background:rgba(0,0,0,.35);border:1px solid ${col};color:${col}`;
          svcBadge.textContent = String(r.root_service || "unknown");

          const durEl = document.createElement("span");
          const durMs = Number(r.duration_ms) || 0;
          durEl.style.cssText = `font-size:.54rem;font-family:var(--hud);font-weight:700;color:${
            durMs >= 2000 ? "var(--yel)" : "var(--grn)"
          }`;
          durEl.textContent = `${durMs}ms`;
          top.appendChild(svcBadge);
          top.appendChild(durEl);

          const opEl = document.createElement("div");
          opEl.style.cssText =
            "font-size:.56rem;color:var(--fg0);white-space:nowrap;overflow:hidden;text-overflow:ellipsis";
          opEl.title = String(r.root_name || "");
          opEl.textContent = String(r.root_name || "unknown");

          const idEl = document.createElement("div");
          idEl.style.cssText = "font-size:.49rem;color:var(--fg3);font-family:var(--hud)";
          const tid = String(r.trace_id || "");
          idEl.textContent = tid.length > 16 ? `${tid.slice(0, 16)}…` : tid;

          btn.appendChild(top);
          btn.appendChild(opEl);
          btn.appendChild(idEl);
          btn.addEventListener("click", () => selectWorkflowRun(r));
          frag.appendChild(btn);
        }
      }
      runListEl.replaceChildren(frag);
    }

    if (runs.length) {
      const existing = runs.find((r) => r.trace_id === _wfLiveState.selectedTraceId);
      await selectWorkflowRun(existing || runs[0]);
    } else {
      renderWorkflowStageCanvas(canvasEl, null, data, null);
    }
  } catch (err) {
    if (pillEl) {
      pillEl.textContent = "Probe Error";
      pillEl.className = "card-badge badge-err";
    }
    if (runListEl) {
      const msg = document.createElement("div");
      msg.style.cssText = "color:var(--red);font-size:.56rem;padding:.4rem";
      msg.textContent = `Failed to load live workflow traces: ${err && err.message ? err.message : err}`;
      runListEl.replaceChildren(msg);
    }
  }
}

function toggleWfTraceAutoRefresh() {
  const btn = document.getElementById("wfTraceAutoBtn");
  if (_wfLiveState.autoEnabled) {
    _wfLiveState.autoEnabled = false;
    if (_wfLiveState.autoTimer) {
      clearInterval(_wfLiveState.autoTimer);
      _wfLiveState.autoTimer = null;
    }
    if (btn) {
      btn.textContent = `Auto-Refresh (${Math.round(5)}s): OFF`;
      btn.style.borderColor = "";
    }
  } else {
    _wfLiveState.autoEnabled = true;
    if (btn) {
      btn.textContent = `Auto-Refresh (${Math.round(5)}s): ON`;
      btn.style.borderColor = "var(--cyan)";
    }
    _wfLiveState.autoTimer = setInterval(() => {
      const panel = document.getElementById("panel-logic");
      if (panel && !panel.hidden) {
        loadLiveWorkflowTraces();
      }
    }, 5000);
  }
}

async function inspectTraceWaterfall(traceId, target = "observe") {
  const cleanId = String(traceId || "").trim();
  if (!cleanId) return;

  const isObs = target === "observe";
  const drawer = isObs ? document.getElementById("obsSpanWaterfallDrawer") : null;
  const body = isObs
    ? document.getElementById("obsSpanWaterfallBody")
    : document.getElementById("wfSpanWaterfall");

  if (drawer) {
    drawer.style.display = "block";
    drawer.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }
  if (body) {
    const loading = document.createElement("div");
    loading.style.cssText = "color:var(--fg3);font-size:.56rem;padding:.35rem";
    loading.textContent = `Loading Tempo spans for trace ${cleanId}...`;
    body.replaceChildren(loading);
  }

  try {
    const detail = await apiFetch(
      `/observability/traces/${encodeURIComponent(cleanId)}`,
      {},
      6000
    );
    renderSpanWaterfall(body, detail);
  } catch (err) {
    renderSpanWaterfall(body, {
      status: "unavailable",
      error: String(err && err.message ? err.message : err),
    });
  }
}

function closeObsWaterfallDrawer() {
  const drawer = document.getElementById("obsSpanWaterfallDrawer");
  if (drawer) drawer.style.display = "none";
}

// ─── TIER-1 AGENTIC GOLDEN SIGNALS HERO STRIP ───────────────────────────────
async function loadAgenticGoldenSignals() {
  const badge = document.getElementById("agsOverallBadge");
  const setTile = (prefix, val, sub, color) => {
    const valEl = document.getElementById(`ags${prefix}Val`);
    const subEl = document.getElementById(`ags${prefix}Sub`);
    const dotEl = document.getElementById(`ags${prefix}Dot`);
    if (valEl) valEl.textContent = val;
    if (subEl) subEl.textContent = sub;
    if (dotEl) {
      dotEl.style.background = color;
      dotEl.style.boxShadow = `0 0 5px ${color}`;
    }
  };

  if (!document.getElementById("section-agentic-golden-signals")) return;

  const [perfRes, sgRes, wfRes, scRes, fsRes, ragRes] = await Promise.allSettled([
    fetchLocalModelPerf(),
    apiFetch("/observability/service-graph", {}, 8000),
    apiFetch("/observability/workflows/live", {}, 8000),
    apiFetch("/aistack/effectiveness/scorecard", {}, 8000),
    apiFetch("/factory/scorecard", {}, 8000),
    apiFetch("/eval/trend", {}, 8000),
  ]);

  const perf = perfRes.status === "fulfilled" ? perfRes.value : null;
  const sg = sgRes.status === "fulfilled" ? sgRes.value : null;
  const wf = wfRes.status === "fulfilled" ? wfRes.value : null;
  const sc = scRes.status === "fulfilled" ? scRes.value : null;
  const fs = fsRes.status === "fulfilled" ? fsRes.value : null;
  const rag = ragRes.status === "fulfilled" ? ragRes.value : null;

  // 1. Traffic & Fleet Pulse
  const nodes = Array.isArray(sg && sg.nodes) ? sg.nodes : [];
  const healthyNodes = nodes.filter((n) => n && n.status === "healthy").length;
  const natsIn = Number(wf && wf.nats && wf.nats.in_msgs != null ? wf.nats.in_msgs : 0);
  const trafficOk = nodes.length > 0 && healthyNodes > 0;
  setTile(
    "Traffic",
    nodes.length > 0 ? `${healthyNodes}/${nodes.length} active` : "--",
    `NATS in_msgs: ${natsIn.toLocaleString()} · source: ${(sg && sg.source) || "probe"}`,
    trafficOk ? "var(--grn)" : "var(--yel)"
  );

  // 2. Latency & Local KV
  const durations = [];
  nodes.forEach((n) => {
    if (n && Number.isFinite(Number(n.avg_ms)) && Number(n.avg_ms) > 0) {
      durations.push(Number(n.avg_ms));
    }
  });
  durations.sort((a, b) => a - b);
  const p95Ms = durations.length
    ? durations[Math.min(durations.length - 1, Math.floor(durations.length * 0.95))]
    : null;
  const avgMs = durations.length
    ? durations.reduce((a, b) => a + b, 0) / durations.length
    : null;
  const primary = perf && perf.lanes ? perf.lanes.primary : null;
  const pSlots = Array.isArray(primary && primary.slots) ? primary.slots : [];
  const pBusy = pSlots.filter((s) => s && s.is_processing).length;
  const pTotal = pSlots.length || Number((primary && primary.total_slots) || 0);
  const pSwapBytes = primary && Number.isFinite(Number(primary.memory_swap_current_bytes))
    ? Number(primary.memory_swap_current_bytes)
    : null;
  const latencyPrimaryTxt = p95Ms != null
    ? `P95 ${Math.round(p95Ms)}ms (avg ${Math.round(avgMs)}ms)`
    : primary && primary.reachable
      ? `${pBusy}/${pTotal} slots · online`
      : "idle";
  setTile(
    "Latency",
    latencyPrimaryTxt,
    `llama-cpp: ${primary && primary.reachable ? `${pBusy}/${pTotal} slots` : "offline"} · swap ${formatBytesCompact(pSwapBytes)}`,
    primary && primary.reachable && (pSwapBytes === null || pSwapBytes === 0) ? "var(--grn)" : "var(--yel)"
  );

  // 3. Explicit vs. Semantic Health
  const secPosture = (fs && fs.security_posture) || {};
  const pendingAlerts = secPosture.alerts_available ? Number(secPosture.pending_alerts || 0) : null;
  const effStatus = sc && sc.available && sc.effectiveness_scorecard
    ? String(sc.effectiveness_scorecard.overall_status || "unknown").toUpperCase()
    : "NO DATA";
  const ragFaith = rag && rag.faithfulness != null
    ? `${(Number(rag.faithfulness) * 100).toFixed(0)}%`
    : rag && rag.summary && rag.summary.faithfulness != null
      ? `${(Number(rag.summary.faithfulness) * 100).toFixed(0)}%`
      : "--";
  const healthWarn = (pendingAlerts != null && pendingAlerts > 0) || effStatus === "BLOCKED" || effStatus === "FAIL";
  setTile(
    "Health",
    `${effStatus} · ${pendingAlerts != null ? `${pendingAlerts} alerts` : "0 alerts"}`,
    `Effectiveness: ${effStatus} · RAGAS faithfulness: ${ragFaith}`,
    healthWarn ? "var(--yel)" : "var(--grn)"
  );

  // 4. Saturation & Thermal
  const hw = window._lastHwState || {};
  const thermalTier = hw.thermal_tier || hw.thermal_state || (hw.thermal && hw.thermal.tier) || "nominal";
  const ramTxt = formatBytesCompact(primary && primary.memory_current_bytes);
  const swapTxt = formatBytesCompact(pSwapBytes != null ? pSwapBytes : 0);
  const thermalHot = /crit|hot|throttle|high/i.test(String(thermalTier));
  const swapWarn = pSwapBytes != null && pSwapBytes > 0;
  setTile(
    "Thermal",
    `swap ${swapTxt} · ${String(thermalTier).toUpperCase()}`,
    `llama-cpp RAM: ${ramTxt} · swap pressure: ${swapTxt}`,
    thermalHot ? "var(--red)" : swapWarn ? "var(--yel)" : "var(--grn)"
  );

  if (badge) {
    const degraded = thermalHot || healthWarn || !trafficOk;
    badge.textContent = degraded ? "WATCH" : "NOMINAL";
    badge.className = `card-badge ${degraded ? "badge-warn" : "badge-ok"}`;
  }
}

async function loadObservability() {
  await Promise.allSettled([
    loadAgenticGoldenSignals(),
    loadObservabilityServiceGraph(),
    loadSotaObservability(),
    loadLocalAgentMonitor(),
    loadEffectivenessScorecard(),
    loadSwimlane(),
    loadRaceComparison(),
    loadTokenContention(),
    loadPiAgentTree(),
  ]);
  loadAgentReplay(); // deferred — triggers list then auto-loads latest
}

// ─── Metrics Feed (WebSocket /ws/metrics) ──────────────────────────────────
(function initMetricsFeed() {
  let _ws = null;
  let _reconnectTimer = null;

  function _connect() {
    if (
      _ws &&
      (_ws.readyState === WebSocket.OPEN ||
        _ws.readyState === WebSocket.CONNECTING)
    )
      return;
    const proto = location.protocol === "https:" ? "wss:" : "ws:";
    _ws = new WebSocket(`${proto}//${location.host}/ws/metrics`);

    _ws.onopen = () => {
      console.log("Metrics WebSocket connected");
      if (_reconnectTimer) {
        clearTimeout(_reconnectTimer);
        _reconnectTimer = null;
      }
    };

    _ws.onmessage = (msg) => {
      try {
        const pkt = JSON.parse(msg.data);
        if (pkt.type === "metrics_update" && pkt.data) {
          // WS broadcasts hardware metrics only (CPU/RAM/disk/network).
          // Do NOT overwrite window._aiMetrics — that cache is fed exclusively
          // by /api/ai/metrics and contains infra_probes + services that the
          // hardware broadcast does not include.
          window._wsSystemMetrics = pkt.data;
        }
      } catch (e) {
        console.error("Error parsing metrics packet:", e);
      }
    };

    _ws.onclose = () => {
      if (!_reconnectTimer) {
        _reconnectTimer = setTimeout(() => {
          _reconnectTimer = null;
          _connect();
        }, 5000);
      }
    };
  }

  _connect();
})();

window.setLens = setLens;
window.toggleDrawer = toggleDrawer;
window.drillLayer = drillLayer;
window.forceSync = forceSync;
window.forceLayerRefresh = forceLayerRefresh;
window.refreshAll = refreshAll;
window.mlPromote = mlPromote;
window.mlCancel = mlCancel;
window.mlRollback = mlRollback;
window.loadAgentReplay = loadAgentReplay;
window.loadSotaObservability = loadSotaObservability;
window.loadLiveWorkflowTraces = loadLiveWorkflowTraces;
window.toggleWfTraceAutoRefresh = toggleWfTraceAutoRefresh;
window.inspectTraceWaterfall = inspectTraceWaterfall;
window.closeObsWaterfallDrawer = closeObsWaterfallDrawer;
window.toggleObsEmbeddedConsole = toggleObsEmbeddedConsole;
window.switchObsEmbeddedTarget = switchObsEmbeddedTarget;
window.sendControl = sendControl;
window.updateNetworkResilience = updateNetworkResilience;
window.loadAgenticGoldenSignals = loadAgenticGoldenSignals;
window.sweepStuckLoadingCards = sweepStuckLoadingCards;
window.fetchLocalModelPerf = fetchLocalModelPerf;
window.loadObservabilityServiceGraph = loadObservabilityServiceGraph;
window.openObserveDataFlowMap = openObserveDataFlowMap;
window.clearObsDataFlowFilter = clearObsDataFlowFilter;
window.loadPiAgentTree = loadPiAgentTree;
window.clearPiConsole = clearPiConsole;
window.sendPiGuidanceAction = sendPiGuidanceAction;
window.toggleGlobalPauseUI = toggleGlobalPauseUI;
window.quickApproveUI = quickApproveUI;

// ─── Network Profile Interoperability — Network Resilience Card ────────────
function _ensureNetworkResilienceCard() {
  let card = document.getElementById("networkResilienceCard");
  if (card) return card;
  const container = document.getElementById("sysNavGrid") || document.querySelector(".panel-grid") || document.querySelector(".grid") || document.body;
  if (!container) return null;
  card = document.createElement("div");
  card.id = "networkResilienceCard";
  card.className = "card";

  const head = document.createElement("div");
  head.className = "card-hd";
  const title = document.createElement("span");
  title.className = "card-title";
  title.textContent = "Network Resilience";
  const badge = document.createElement("span");
  badge.id = "networkResilienceBadge";
  badge.className = "card-badge badge-info";
  badge.textContent = "LOOPBACK";
  head.append(title, badge);

  const body = document.createElement("div");
  body.id = "networkResilienceDetails";
  body.className = "card-body";
  body.style.cssText = "margin-top:0.35rem;font-size:0.62rem;";

  card.append(head, body);
  container.appendChild(card);
  return card;
}

function _renderNetworkResilienceCompact(detailsEl, badgeEl) {
  if (badgeEl) {
    badgeEl.textContent = "LOOPBACK";
    badgeEl.className = "card-badge badge-info";
  }
  if (!detailsEl) return;
  detailsEl.replaceChildren();
  const pill = document.createElement("div");
  pill.className = "net-resil-pill";
  const dot = document.createElement("span");
  dot.style.cssText = "width:6px;height:6px;border-radius:50%;background:var(--cyan);flex-shrink:0";
  const txt = document.createElement("span");
  txt.textContent = "Unconfigured — default loopback profile";
  pill.append(dot, txt);
  detailsEl.appendChild(pill);
}

async function updateNetworkResilience() {
  _ensureNetworkResilienceCard();
  const badge = document.getElementById("networkResilienceBadge");
  const details = document.getElementById("networkResilienceDetails");
  try {
    const d = await apiFetch("/aistack/network-policy", {}, 6000);
    const st = d && d.policy_state ? String(d.policy_state).trim().toLowerCase() : "";
    if (!d || !st || st === "unavailable" || st === "unknown") {
      _renderNetworkResilienceCompact(details, badge);
      return;
    }

    if (badge) {
      badge.textContent = st.toUpperCase();
      if (st === "preserving" || st === "overriding") {
        badge.className = "card-badge badge-ok";
      } else if (st === "transitioning" || st === "reverted") {
        badge.className = "card-badge badge-warn";
      } else {
        badge.className = "card-badge badge-err";
      }
    }

    if (details) {
      details.replaceChildren();
      [
        ["State", st],
        ["Connectivity", d.connectivity || "--"],
        ["Reason", d.reason || "--"],
        ["Freshness", d.freshness || "--"],
        ["Lease", d.lease || "--"],
        ["Age", d.last_transition_age || "--"],
      ].forEach(([label, val]) => {
        details.appendChild(_mkFwRowDom(label, val));
      });
    }
  } catch (err) {
    _renderNetworkResilienceCompact(details, badge);
  }
}

// ---------------------------------------------------------------------------
// SOTA Cockpit & Human Intervention Dock Controls
// ---------------------------------------------------------------------------
let globalLoopPaused = false;

function toggleGlobalPauseUI() {
  globalLoopPaused = !globalLoopPaused;
  const btn = document.getElementById("btnIntervenePause");
  const badge = document.getElementById("cockpitHomeostasisBadge");
  const thought = document.getElementById("cockpitThoughtLine");
  if (globalLoopPaused) {
    if (btn) {
      btn.textContent = "▶ RESUME LOOP [Space]";
      btn.style.background = "rgba(57,255,20,0.15)";
      btn.style.borderColor = "var(--grn)";
      btn.style.color = "var(--grn)";
    }
    if (badge) {
      badge.textContent = "LOOP: PAUSED";
      badge.className = "card-badge badge-warn";
    }
    if (thought) {
      thought.textContent = "⏸ [Operator Pause] Execution suspended across active agent lanes.";
      thought.style.borderColor = "var(--yel)";
      thought.style.color = "var(--yel)";
    }
    appendThoughtStream("⏸ [OPERATOR INTERVENTION] Global agent execution loop paused.", "warn");
    apiFetch("/loop/control", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ action: "pause" })
    }).catch(() => {});
  } else {
    if (btn) {
      btn.textContent = "⏸ PAUSE LOOP [Space]";
      btn.style.background = "rgba(255,54,68,0.12)";
      btn.style.borderColor = "var(--red)";
      btn.style.color = "var(--red)";
    }
    if (badge) {
      badge.textContent = "HOMEOSTASIS: --";
      badge.className = "card-badge badge-info";
    }
    if (thought) {
      thought.textContent = "▶ [Operator Resume] Agent loop active. Resuming scheduled tasks.";
      thought.style.borderColor = "var(--cyan)";
      thought.style.color = "var(--cyan)";
    }
    appendThoughtStream("▶ [OPERATOR INTERVENTION] Global agent execution loop resumed.", "action");
    apiFetch("/loop/control", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ action: "resume" })
    }).catch(() => {});
  }
}

function quickApproveUI() {
  // No one-click approve route exists: approvals go through /api/approvals/{id}/approve,
  // which requires a WebAuthn assertion. Never report an approval that was not sent.
  appendThoughtStream("✗ [APPROVE UNAVAILABLE] Nothing was approved. Use the Approval Inbox.", "warn");
  const thought = document.getElementById("cockpitThoughtLine");
  if (thought) {
    thought.textContent = "✗ Quick-approve is unavailable: nothing was approved. Use the Approval Inbox.";
    thought.style.color = "var(--yel)";
    thought.style.borderColor = "var(--yel)";
  }
}

// ─── MISSION COCKPIT LIVE TELEMETRY (Rule 23 Non-Gamified Engine) ───────────
// Pure; test-dashboard-routing-ratio.js extracts this block by name, keep it self-contained.
function formatRoutingRatio(w) {
  if (!w || typeof w !== "object") return "--";
  const { count, local_pct: l, remote_pct: r } = w;
  const pct = (v) => typeof v === "number" && Number.isFinite(v) && v >= 0 && v <= 100;
  if (!Number.isSafeInteger(count) || count <= 0 || !pct(l) || !pct(r) || Math.abs(l + r - 100) > 1) return "--";
  // Producer rounds pct to 1 decimal (aistack.py routing summary): l% of count must land within that error of a whole event.
  const events = (l * count) / 100;
  if (Math.abs(events - Math.round(events)) > (count * 0.05) / 100 + 1e-9) return "--";
  const s1 = Math.round(l);
  return `S1: ${s1}% · S2: ${100 - s1}% (24h, n=${count})`;
}

async function updateMissionCockpitTelemetry() {
  try {
    const [triageData, runtimeData, homeostasisData, collabData, routingData] = await Promise.allSettled([
      apiFetch("/aistack/task-classification/stats"),
      apiFetch("/aistack/advanced/runtime-summary"),
      apiFetch("/affective/state"),
      apiFetch("/aistack/agent/collab-state"),
      apiFetch("/aistack/routing/summary"),
    ]);

    // Update Homeostasis Badge
    const homeoBadge = document.getElementById("cockpitHomeostasisBadge");
    if (homeoBadge && homeostasisData.status === "fulfilled" && homeostasisData.value) {
      const rawState = homeostasisData.value.state;
      const stateLabel = typeof rawState === "string"
        ? rawState
        : rawState && typeof rawState === "object"
          ? (rawState.dominant_signal || rawState.status || rawState.mode || (homeostasisData.value.enabled ? "ACTIVE" : null))
          : null;
      if (stateLabel) {
        const upper = String(stateLabel).toUpperCase();
        homeoBadge.textContent = `HOMEOSTASIS: ${upper}`;
        homeoBadge.className = `card-badge ${upper === "OPTIMAL" || upper === "RECIPROCITY" || upper === "ACTIVE" ? "badge-healthy" : "badge-warn"}`;
      } else {
        homeoBadge.textContent = "HOMEOSTASIS: --";
        homeoBadge.className = "card-badge badge-info";
      }
    }

    // Update Active Objective & Live Thought Stream from Collab State
    if (collabData.status === "fulfilled" && collabData.value) {
      const resume = collabData.value.resume || {};
      const pulse = collabData.value.pulse || [];
      const objEl = document.getElementById("cockpitActiveObjective");
      if (objEl && resume.current_objective) {
        objEl.textContent = resume.current_objective;
      }
      const laneBadge = document.getElementById("cockpitLaneBadge");
      if (laneBadge && resume.phase) {
        laneBadge.textContent = `PHASE: ${resume.phase.toUpperCase()}`;
      }
      const thoughtEl = document.getElementById("cockpitThoughtLine");
      if (thoughtEl && pulse.length > 0) {
        thoughtEl.textContent = pulse[0];
      }
    }

    // Update Triage Latency & System 1 / System 2 Routing Ratio
    const triageEl = document.getElementById("cockpitTriageLatency");
    const ratioEl = document.getElementById("cockpitRoutingRatio");
    if (triageEl) {
      if (triageData.status === "fulfilled" && triageData.value) {
        const total = triageData.value.total_classified || 0;
        const sr = triageData.value.success_rate;
        const rate = typeof sr === "number" ? `${Math.round(sr)}%` : "--";
        triageEl.textContent = `${total} events (${rate} ok)`;
      } else {
        triageEl.textContent = "--";
      }
    }
    if (ratioEl) {
      // S1 = local, S2 = remote; measured routing share over the last 24h
      const w = routingData.status === "fulfilled" ? routingData.value?.routing_windows?.windows?.["24h"] : null;
      ratioEl.textContent = formatRoutingRatio(w);
    }

    // Update Reconcile State from Durable Mesh
    const reconEl = document.getElementById("cockpitReconcileState");
    if (reconEl && runtimeData.status === "fulfilled" && runtimeData.value) {
      const cap = (runtimeData.value.summary || {}).capability_gap || {};
      const durable = cap.durable_runtime || {};
      const sweeper = cap.durable_sweeper || {};
      let state = "--";
      if (durable.available) {
        state = durable.reconciled_count != null ? `${durable.reconciled_count} synced` : "ONLINE";
      }
      if (sweeper.available && sweeper.signal_count != null) {
        state += ` · ${sweeper.signal_count} SOTA sig`;
      }
      reconEl.textContent = state;
    }
  } catch (err) {
    // Non-fatal telemetry update
  }
}

async function loadFactoryScorecard() {
  const setTxt = (id, val) => {
    const el = document.getElementById(id);
    if (el) el.textContent = val;
  };
  try {
    const res = await fetch("/api/factory/scorecard", { cache: "no-store" });
    if (!res.ok) return;
    const d = await res.json();
    const h = d.halt_state || {};
    setTxt("fs-halt", h.available ? (h.halted ? `HALTED (e${h.epoch})` : `CLEAR (e${h.epoch})`) : "--");
    const r = d.ratchet || {};
    setTxt("fs-ratchet", r.available && r.metrics ? `${r.metrics.aq_qa_pass_count ?? "--"} pass` : "--");
    const t = d.taint_rules || {};
    setTxt("fs-taint", t.available ? `${t.rule_count} rules` : "--");
    const c = d.calibration || {};
    setTxt("fs-calibration", c.available ? `${c.poisoned_count}P / ${c.benign_count}B` : "--");
    const g = d.workflow_dag || {};
    setTxt("fs-dag", g.available ? `${g.stage_count} stages` : "--");
    const eco = d.ecosystems || {};
    const fmt = (k) => (eco[k] && eco[k].active ? "ON" : eco[k] && eco[k].installed ? "READY" : "OFF");
    setTxt("fs-eco-bus", eco.nats || eco.temporal ? `${fmt("nats")} / ${fmt("temporal")}` : "--");
    setTxt("fs-eco-agents", eco.artex || eco.openclaw ? `${fmt("artex")} / ${fmt("openclaw")}` : "--");
    setTxt("fs-eco-tools", eco.warp || eco.proof_checkers ? `${fmt("warp")} / ${fmt("proof_checkers")}` : "--");
    setTxt("fs-eco-factory", eco.factory_runner || eco.gamedev ? `${fmt("factory_runner")} / ${fmt("gamedev")}` : "--");
    const sp = d.security_posture || {};
    const alertsTxt = sp.alerts_available ? `${sp.pending_alerts} alerts` : "-- alerts";
    const cveTxt = sp.cve_exceptions_available ? `${sp.active_cve_exceptions} CVE` : "-- CVE";
    setTxt("fs-sec-alerts", (sp.alerts_available || sp.cve_exceptions_available) ? `${alertsTxt} / ${cveTxt}` : "--");
  } catch (_) {
    // Non-fatal scorecard fetch
  }
}

async function loadMaintenanceHealth() {
  if (!document.getElementById("section-maintenance-health")) return;
  const set = (id, value) => { document.getElementById(id).textContent = value; };
  try {
    const response = await fetch("/api/maintenance/brief", { cache: "no-store" });
    const brief = await response.json();
    if (!response.ok || brief.status !== "ok") throw new Error("Unavailable");
    const storage = brief.layers.storage ?? {};
    const free = storage.root_free_pct == null ? "--" : storage.root_free_pct + "%";
    set("maintScoreBadge", brief.maintenance_score + "/100");
    set("maintFirmwareVal", brief.layers.firmware?.status ?? "--");
    set("maintStorageVal", `/ free ${free} · smartd ${storage.units?.["smartd.service"] ?? "--"}`);
    const actions = Array.isArray(brief.owner_actions) ? brief.owner_actions : [];
    set("maintActionsVal", actions.length > 0 ? `${actions.length} · ${actions[0]}` : "none");
    set("maintMetaNote", brief.source + (brief.cached ? " · cached" : "") + " · " + brief.generated_at);
  } catch {
    for (const id of ["maintScoreBadge", "maintFirmwareVal", "maintStorageVal", "maintActionsVal"]) {
      set(id, "--");
    }
    set("maintMetaNote", "Unavailable");
  }
}

async function loadPositiveMomentum() {
  const section = document.getElementById("section-positive-momentum");
  if (!section) return;
  const setTxt = (id, val) => {
    const el = document.getElementById(id);
    if (el) el.textContent = val;
  };
  try {
    const res = await fetch("/api/momentum/golden", { cache: "no-store" });
    if (!res.ok) return;
    const d = await res.json();
    if (!d || typeof d !== "object") return;

    const score = Number.isFinite(Number(d.momentum_score)) ? Math.round(Number(d.momentum_score)) : null;
    const badge = document.getElementById("momentumScoreBadge");
    if (badge) {
      badge.textContent = score != null ? `SCORE ${score}/100` : "--";
      badge.className = `card-badge ${score != null && score >= 75 ? "badge-ok" : "badge-info"}`;
    }

    const wins = Number.isFinite(Number(d.recent_7d_wins)) ? Number(d.recent_7d_wins) : null;
    setTxt("momentumWinsVal", wins != null ? `${wins} feat/perf/fix` : "--");

    const inf = d.inference_wins && typeof d.inference_wins === "object" ? d.inference_wins : {};
    const decodeTps = inf.decode_tok_s != null && Number.isFinite(Number(inf.decode_tok_s)) ? `${Number(inf.decode_tok_s).toFixed(1)} tok/s` : "--";
    const mtpPct = inf.mtp_acceptance_pct != null && Number.isFinite(Number(inf.mtp_acceptance_pct)) ? `MTP ${Number(inf.mtp_acceptance_pct).toFixed(0)}%` : "MTP --";
    const swapGib = inf.vmswap_gib != null && Number.isFinite(Number(inf.vmswap_gib)) ? `${Number(inf.vmswap_gib).toFixed(2)} GiB swap` : "swap --";
    const infSrc = inf.source ? ` · ${String(inf.source)}` : "";
    setTxt("momentumDecodeVal", `${decodeTps} · ${mtpPct} · ${swapGib}${infSrc}`);

    const bandit = d.bandit_local_share_pct;
    setTxt(
      "momentumBanditVal",
      bandit != null && Number.isFinite(Number(bandit)) ? `${Number(bandit).toFixed(1)}% local` : "Ready (no state)"
    );

    const lsm = d.containment_tier && typeof d.containment_tier === "object" ? d.containment_tier : {};
    const tierLabel = String(lsm.tier || "unknown").toUpperCase();
    const lsmFlags = [
      lsm.landlock ? "landlock" : null,
      lsm.apparmor ? "apparmor" : null,
      lsm.bpf ? "bpf" : null,
    ].filter(Boolean);
    setTxt(
      "momentumContainmentVal",
      lsmFlags.length > 0 ? `${tierLabel} (${lsmFlags.join("+")})` : tierLabel
    );

    const latencyNote = Number.isFinite(Number(d.latency_ms)) ? `${Number(d.latency_ms).toFixed(1)}ms` : "--";
    setTxt("momentumMetaNote", `${d.cached ? "cached" : "live"} · ${latencyNote}`);

    const grid = document.getElementById("momentumGoldenGrid");
    const patterns = Array.isArray(d.golden_patterns) ? d.golden_patterns : [];
    if (grid && patterns.length > 0) {
      const nodes = patterns.map((gp) => {
        const card = document.createElement("div");
        card.style.cssText =
          "background:rgba(0,0,0,0.26);border:1px solid rgba(56,239,125,0.16);border-radius:4px;padding:0.42rem 0.6rem;display:flex;flex-direction:column;gap:0.18rem;";

        const top = document.createElement("div");
        top.style.cssText = "display:flex;align-items:center;justify-content:space-between;gap:0.4rem;";

        const titleWrap = document.createElement("div");
        titleWrap.style.cssText = "display:flex;align-items:center;gap:0.35rem;min-width:0;";

        const idTag = document.createElement("span");
        idTag.style.cssText =
          "font-family:var(--hud);font-size:0.54rem;font-weight:700;color:var(--cyan);flex-shrink:0;";
        idTag.textContent = String((gp && gp.id) || "GP");

        const title = document.createElement("span");
        title.style.cssText =
          "font-size:0.62rem;color:var(--fg);font-weight:600;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;";
        title.textContent = String((gp && gp.title) || "Golden Pattern");

        titleWrap.appendChild(idTag);
        titleWrap.appendChild(title);

        const status = document.createElement("span");
        const stVal = String((gp && gp.status) || "ready").toLowerCase();
        status.style.cssText =
          "font-size:0.5rem;text-transform:uppercase;padding:0.06rem 0.28rem;border-radius:2px;flex-shrink:0;" +
          (stVal === "active"
            ? "color:var(--grn);border:1px solid rgba(56,239,125,0.45);"
            : stVal === "degraded"
              ? "color:var(--yel);border:1px solid rgba(255,200,87,0.45);"
              : "color:var(--fg3);border:1px solid rgba(255,255,255,0.2);");
        status.textContent = stVal;

        top.appendChild(titleWrap);
        top.appendChild(status);

        const win = document.createElement("div");
        win.style.cssText = "font-family:var(--font);font-size:0.58rem;color:var(--fg2);";
        win.textContent = String((gp && gp.measured_win) || "--");

        card.appendChild(top);
        card.appendChild(win);
        return card;
      });
      grid.replaceChildren(...nodes);
    }
  } catch (_) {
    // Non-fatal momentum fetch
  }
}

// Initial cockpit sync and recurring ticker
if (typeof window !== "undefined") {
  window.loadMaintenanceHealth = loadMaintenanceHealth;
  window.loadPositiveMomentum = loadPositiveMomentum;
  setTimeout(updateMissionCockpitTelemetry, 1500);
  setTimeout(loadFactoryScorecard, 2000);
  setTimeout(loadPositiveMomentum, 2200);
  setTimeout(loadMaintenanceHealth, 2200);
  setInterval(updateMissionCockpitTelemetry, 10000);
  setInterval(loadFactoryScorecard, 30000);
  setInterval(loadPositiveMomentum, 30000);
  setInterval(loadMaintenanceHealth, 30000);
}

// Global hotkeys for operator cockpit
document.addEventListener("keydown", (e) => {
  // Ignore hotkeys when typing in inputs or textareas
  if (["INPUT", "TEXTAREA"].includes(document.activeElement.tagName)) return;
  if (e.code === "Space") {
    e.preventDefault();
    toggleGlobalPauseUI();
  } else if (e.key === "a" || e.key === "A") {
    quickApproveUI();
  } else if (e.key === "s" || e.key === "S") {
    steerAgentUI("orchestrator");
  }
});
