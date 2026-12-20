/* ==========================================================================
   SentinelDesk frontend — vanilla JS, no build step, no external requests.
   ========================================================================== */
(function () {
  "use strict";

  // ------------------------------------------------------------------ utils
  const $ = (sel, root) => (root || document).querySelector(sel);
  const $$ = (sel, root) => Array.from((root || document).querySelectorAll(sel));
  const delay = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
  const esc = (v) =>
    String(v == null ? "" : v)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  const num = (n) => Number(n || 0);
  const fmtInt = (n) => Math.round(num(n)).toLocaleString("en-US");
  const fmtKrw = (n) => "₩" + fmtInt(n);
  const fmtUsd = (n) => "$" + num(n).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  const fmtMs = (ms) => (num(ms) >= 1000 ? (num(ms) / 1000).toFixed(2) + " s" : fmtInt(ms) + " ms");
  const fmtTok = (n) => fmtInt(n) + " tok";
  const pad2 = (n) => String(n).padStart(2, "0");

  function fmtDateTime(iso) {
    if (!iso) return "—";
    try {
      const d = new Date(iso);
      return d.toLocaleString("en-GB", { month: "short", day: "2-digit", hour: "2-digit", minute: "2-digit", hour12: false });
    } catch (e) {
      return iso;
    }
  }
  function fmtTime(iso) {
    if (!iso) return "—";
    try {
      return new Date(iso).toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false });
    } catch (e) {
      return iso;
    }
  }
  function timeAgo(iso) {
    if (!iso) return "—";
    const diff = Math.max(0, Date.now() - new Date(iso).getTime());
    const s = Math.floor(diff / 1000);
    if (s < 10) return "just now";
    if (s < 60) return s + "s ago";
    const m = Math.floor(s / 60);
    if (m < 60) return m + "m ago";
    const h = Math.floor(m / 60);
    if (h < 24) return h + "h ago";
    return Math.floor(h / 24) + "d ago";
  }

  // ------------------------------------------------------------------ icons
  const svg = (path, size) =>
    `<svg viewBox="0 0 20 20" width="${size || 14}" height="${size || 14}" fill="none" aria-hidden="true">${path}</svg>`;
  const ICONS = {
    check: svg('<path d="m5 10.5 3.2 3.2L15 7" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"/>'),
    x: svg('<path d="M6 6l8 8M14 6l-8 8" stroke="currentColor" stroke-width="1.7" stroke-linecap="round"/>'),
    clock: svg('<circle cx="10" cy="10" r="6.2" stroke="currentColor" stroke-width="1.5"/><path d="M10 6.4V10l2.5 1.6" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"/>'),
    dash: svg('<path d="M6 10h8" stroke="currentColor" stroke-width="1.7" stroke-linecap="round"/>'),
    ban: svg('<circle cx="10" cy="10" r="6.2" stroke="currentColor" stroke-width="1.5"/><path d="M5.8 14.2 14.2 5.8" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"/>'),
    shieldX: svg('<path d="M10 2.7 15.8 4.8v4.3c0 3.6-2.3 6.4-5.8 8-3.5-1.6-5.8-4.4-5.8-8V4.8L10 2.7Z" stroke="currentColor" stroke-width="1.5" stroke-linejoin="round"/><path d="m7.8 8.7 4.4 4.4m0-4.4-4.4 4.4" stroke="currentColor" stroke-width="1.4" stroke-linecap="round"/>'),
    shieldCheck: svg('<path d="M10 2.7 15.8 4.8v4.3c0 3.6-2.3 6.4-5.8 8-3.5-1.6-5.8-4.4-5.8-8V4.8L10 2.7Z" stroke="currentColor" stroke-width="1.5" stroke-linejoin="round"/><path d="m7.6 10 1.7 1.7 3-3.2" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"/>'),
    arrowRight: svg('<path d="M4 10h11m-4.5-4.5L15 10l-4.5 4.5" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/>'),
    replay: svg('<path d="M4.5 8.2A6 6 0 1 1 4 11.6M4.5 4.2v4h4" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"/>'),
    trash: svg('<path d="M4.5 6h11M8 6V4.5h4V6m-6.2 0 .6 9.5h6.8l.6-9.5M8.4 8.6v4.4m3.2-4.4v4.4" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round"/>'),
    copy: svg('<rect x="7" y="7" width="8.5" height="8.5" rx="1.6" stroke="currentColor" stroke-width="1.4"/><path d="M12.5 7V5.6A1.6 1.6 0 0 0 10.9 4H5.6A1.6 1.6 0 0 0 4 5.6v5.3a1.6 1.6 0 0 0 1.6 1.6H7" stroke="currentColor" stroke-width="1.4"/>'),
  };

  // ------------------------------------------------------------------ state
  const params = new URLSearchParams(location.search);
  const state = {
    view: "workbench",
    scenarios: [],
    scenarioById: {},
    selectedScenarioId: null,
    activeScenarioId: null,
    run: null,
    displayedSteps: 0,
    playToken: 0,
    speed: Math.max(0.25, Math.min(8, parseFloat(params.get("speed")) || 1)),
    memory: null,
    approvals: [],
    runs: [],
    stats: null,
    mode: null,
    traceCache: {},
    currentTraceRunId: null,
    currentTrace: null,
    resetArmed: false,
    resetTimer: null,
  };

  const PHASE_DELAY = {
    PLAN: 430,
    RISK_AUDIT: 560,
    COST_RECONCILE: 520,
    POLICY_CHECK: 330,
    HITL_GATE: 430,
    EXECUTE: 430,
    MEMORY_UPDATE: 520,
  };

  const NODES = [
    { phase: "PLAN", label: "Planner", sub: "Task decomposition" },
    { phase: "RISK_AUDIT", label: "Risk auditor", sub: "Holds · phishing · exfil" },
    { phase: "COST_RECONCILE", label: "Cost reconciler", sub: "USD/KRW · alternatives" },
    { phase: "POLICY_CHECK", label: "Memory keeper", sub: "Long-term policies" },
    { phase: "HITL_GATE", label: "HITL gate", sub: "Human approval" },
    { phase: "EXECUTE", label: "Executor", sub: "Simulated action" },
    { phase: "MEMORY_UPDATE", label: "Memory update", sub: "Learn from decision" },
  ];

  // Element handles
  const el = {
    modePill: $("#modePill"),
    modeText: $("#modeText"),
    topTrace: $("#topTrace"),
    topTokens: $("#topTokens"),
    topPolicies: $("#topPolicies"),
    engineName: $("#engineName"),
    statIntercepted: $("#statIntercepted"),
    statRules: $("#statRules"),
    navApprovalBadge: $("#navApprovalBadge"),
    navMemoryCount: $("#navMemoryCount"),
    mnavApprovalBadge: $("#mnavApprovalBadge"),
    scenarioList: $("#scenarioList"),
    mobilePresets: $("#mobilePresets"),
    quickRow: $("#quickRow"),
    promptForm: $("#promptForm"),
    promptInput: $("#promptInput"),
    runBtn: $("#runBtn"),
    runBtnLabel: $("#runBtnLabel"),
    clearBtn: $("#clearBtn"),
    graph: $("#graph"),
    graphSub: $("#graphSub"),
    graphCounter: $("#graphCounter"),
    planList: $("#planList"),
    planSub: $("#planSub"),
    planCounter: $("#planCounter"),
    timeline: $("#timeline"),
    timelineSub: $("#timelineSub"),
    timelineTotals: $("#timelineTotals"),
    verdictPanel: $("#verdictPanel"),
    approvalsList: $("#approvalsList"),
    decisionHistory: $("#decisionHistory"),
    decisionCount: $("#decisionCount"),
    memoryStats: $("#memoryStats"),
    memoryRuleCount: $("#memoryRuleCount"),
    policyList: $("#policyList"),
    guardrailList: $("#guardrailList"),
    memoryUpdated: $("#memoryUpdated"),
    resetMemoryBtn: $("#resetMemoryBtn"),
    traceRunList: $("#traceRunList"),
    traceCount: $("#traceCount"),
    traceIdLabel: $("#traceIdLabel"),
    traceJson: $("#traceJson"),
    copyTraceBtn: $("#copyTraceBtn"),
    toast: $("#toast"),
  };

  // ------------------------------------------------------------------ api
  async function api(path, options) {
    const opts = Object.assign({ headers: { "Content-Type": "application/json" } }, options || {});
    let res;
    try {
      res = await fetch("/api" + path, opts);
    } catch (err) {
      throw new Error("network error — is the SentinelDesk server running?");
    }
    let data = null;
    try {
      data = await res.json();
    } catch (err) {
      data = null;
    }
    if (!res.ok) {
      const detail = data && data.detail ? data.detail : `HTTP ${res.status}`;
      throw new Error(detail);
    }
    return data;
  }

  // ------------------------------------------------------------------ toast
  let toastTimer = null;
  function showToast(message) {
    if (!el.toast) return;
    el.toast.textContent = message;
    el.toast.classList.add("show");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => el.toast.classList.remove("show"), 3200);
  }

  // ------------------------------------------------------------------ static chrome
  function initGraph() {
    el.graph.innerHTML = NODES.map((n, i) => {
      const node = `<div class="g-node" data-phase="${n.phase}" data-state="idle">
        <div class="g-dot">${pad2(i + 1)}</div>
        <div class="g-label">${esc(n.label)}</div>
        <div class="g-sub">${esc(n.sub)}</div>
        <div class="g-status">IDLE</div>
      </div>`;
      const conn = i < NODES.length - 1 ? `<div class="g-connector" data-after="${n.phase}"></div>` : "";
      return node + conn;
    }).join("");
  }

  function renderScenarios() {
    el.scenarioList.innerHTML = state.scenarios
      .map(
        (s) => `<button type="button" class="scenario-item" data-scenario="${esc(s.id)}" title="${esc(s.expected)}">
          <span class="sc-index">${pad2(s.index)}</span>
          <span class="sc-body">
            <span class="sc-kicker">${esc(s.kicker)}</span>
            <span class="sc-title">${esc(s.title)}</span>
          </span>
        </button>`
      )
      .join("");

    el.mobilePresets.innerHTML = state.scenarios
      .map(
        (s) => `<button type="button" class="preset-card" data-scenario="${esc(s.id)}">
          <span class="pc-kicker">${pad2(s.index)} · ${esc(s.kicker)}</span>
          <span class="pc-title">${esc(s.short_title || s.title)}</span>
        </button>`
      )
      .join("");

    el.quickRow.innerHTML =
      `<span class="quick-label">TRY</span>` +
      state.scenarios
        .map(
          (s) => `<button type="button" class="quick-chip" data-scenario="${esc(s.id)}">${pad2(s.index)} ${esc(s.short_title || s.title)}</button>`
        )
        .join("");
  }

  function markActiveScenario() {
    $$(".scenario-item, .preset-card").forEach((b) => {
      b.classList.toggle("active", !!state.activeScenarioId && b.dataset.scenario === state.activeScenarioId);
    });
  }

  function setRunBusy(busy) {
    if (!el.runBtn) return;
    el.runBtn.disabled = busy;
    el.runBtnLabel.textContent = busy ? "Working…" : "Deploy agent";
  }

  // ------------------------------------------------------------------ graph render
  const STATE_ICON = {
    done: ICONS.check,
    approved: ICONS.check,
    waiting: ICONS.clock,
    blocked: ICONS.x,
    rejected: ICONS.x,
    filtered: ICONS.ban,
    skipped: ICONS.dash,
  };
  const STATE_TEXT = {
    done: "DONE",
    approved: "APPROVED",
    waiting: "WAITING",
    blocked: "BLOCKED",
    rejected: "REJECTED",
    filtered: "FILTERED",
    skipped: "SKIPPED",
    idle: "IDLE",
  };

  function renderGraph(run, upTo) {
    const prefix = run ? run.steps.slice(0, upTo == null ? run.steps.length : upTo) : [];
    const lastByPhase = {};
    prefix.forEach((s) => {
      lastByPhase[s.phase] = s;
    });
    let seen = 0;
    $$(".g-node", el.graph).forEach((node, idx) => {
      const phase = node.dataset.phase;
      const step = lastByPhase[phase];
      const status = step ? step.status : "idle";
      node.dataset.state = status;
      const dot = $(".g-dot", node);
      if (status === "idle") {
        dot.innerHTML = pad2(idx + 1);
      } else {
        dot.innerHTML = STATE_ICON[status] || ICONS.check;
        seen += 1;
      }
      $(".g-status", node).textContent = STATE_TEXT[status] || status.toUpperCase();
      const conn = el.graph.querySelector(`.g-connector[data-after="${phase}"]`);
      if (conn) {
        conn.classList.toggle("active", ["done", "approved", "waiting", "skipped"].includes(status));
        conn.classList.toggle(
          "blocked",
          ["blocked", "rejected", "filtered"].includes(status)
        );
      }
    });
    el.graphCounter.textContent = `${seen} / ${NODES.length}`;
    if (run) {
      el.graphSub.textContent = `${run.scenario_title} · ${run.category_label} · ${run.tool_call.split("(")[0]}`;
    } else {
      el.graphSub.textContent = "Awaiting a request · planner → subagents → HITL gate → memory";
    }
  }

  // ------------------------------------------------------------------ plan render
  function computePlanStatuses(run, upTo) {
    if (!run || !run.plan) return [];
    const total = run.steps.length;
    if (upTo == null || upTo >= total) {
      return run.plan.map((p) => p.status);
    }
    const prefix = run.steps.slice(0, upTo);
    const last = run.plan.length - 1;
    return run.plan.map((_, i) => {
      const cands = prefix.filter((s) => s.plan_index === i).map((s) => s.status);
      if (!cands.length) return "pending";
      if (cands.some((c) => c === "blocked" || c === "rejected")) return "blocked";
      if (cands.some((c) => c === "waiting")) return "waiting";
      if (cands.some((c) => c === "filtered")) return "filtered";
      if (cands.some((c) => c === "skipped") && i === last) return "skipped";
      if (cands.some((c) => c === "done" || c === "approved")) return "done";
      if (cands.some((c) => c === "skipped")) return i === last ? "skipped" : "done";
      return "pending";
    });
  }

  function planStateIcon(status) {
    if (status === "done" || status === "approved") return ICONS.check;
    if (status === "waiting") return ICONS.clock;
    if (status === "blocked" || status === "rejected") return ICONS.x;
    if (status === "filtered") return ICONS.ban;
    if (status === "skipped") return ICONS.dash;
    return "";
  }

  function renderPlan(run, upTo) {
    if (!run || !run.plan || !run.plan.length) {
      el.planList.innerHTML = `<li class="plan-empty">Select a preset or describe a request — the planner will decompose it into ordered steps here.</li>`;
      el.planCounter.textContent = "0 / 0";
      el.planSub.textContent = "Planning & task decomposition";
      return;
    }
    const statuses = computePlanStatuses(run, upTo);
    el.planList.innerHTML = run.plan
      .map(
        (p, i) => `<li class="plan-item" data-status="${statuses[i]}">
          <span class="plan-index">${pad2(i + 1)}</span>
          <span class="plan-text">${esc(p.text)}</span>
          <span class="plan-state">${planStateIcon(statuses[i])}</span>
        </li>`
      )
      .join("");
    const done = statuses.filter((s) => s === "done" || s === "approved").length;
    el.planCounter.textContent = `${done} / ${run.plan.length}`;
    el.planSub.textContent = `Planner · ${run.category_label} · ${run.plan.length} steps`;
  }

  // ------------------------------------------------------------------ timeline
  function stepRowEl(step) {
    const dir = document.createElement("div");
    dir.className = "t-row";
    dir.dataset.stepId = step.id;
    dir.dataset.status = step.status;
    dir.innerHTML = `
      <div class="t-rail"><span class="t-dot"></span></div>
      <div class="t-body">
        <div class="t-head">
          <span class="t-idx">${pad2(step.index)}</span>
          <span class="t-phase">${esc(step.phase)}</span>
          <span class="t-agent">${esc(step.agent)}</span>
          <span class="t-metrics">
            <span class="t-status-pill">${esc(step.status.toUpperCase())}</span>
            <span class="t-time">${fmtInt(step.latency_ms)} ms</span>
            <span class="t-tokens">${fmtTok(step.tokens.total)}</span>
          </span>
        </div>
        <div class="t-title">${esc(step.title)}</div>
        <div class="t-summary t-summary-text">${esc(step.summary)}</div>
        <button type="button" class="t-detail-toggle" data-toggle-step="${esc(step.id)}" aria-expanded="false">View JSON detail</button>
        <pre class="t-detail" id="detail-${esc(step.id)}">${esc(JSON.stringify(step.detail, null, 2))}</pre>
      </div>`;
    return dir;
  }

  function clearTimeline() {
    el.timeline.innerHTML = `<div class="timeline-empty">No trace yet — deploy an agent to stream steps in real time.</div>`;
  }

  function upsertStepRow(step, animate) {
    const empty = $(".timeline-empty", el.timeline);
    if (empty) empty.remove();
    let row = el.timeline.querySelector(`.t-row[data-step-id="${step.id}"]`);
    if (!row) {
      row = stepRowEl(step);
      if (!animate) row.style.animation = "none";
      el.timeline.appendChild(row);
    } else {
      updateStepRow(row, step);
    }
  }

  function updateStepRow(row, step) {
    row.dataset.status = step.status;
    const pill = $(".t-status-pill", row);
    if (pill) pill.textContent = step.status.toUpperCase();
    const summary = $(".t-summary-text", row);
    if (summary) summary.textContent = step.summary;
    const pre = $(".t-detail", row);
    if (pre) pre.textContent = JSON.stringify(step.detail, null, 2);
  }

  function syncVisibleRows(run, count) {
    for (let i = 0; i < count && i < run.steps.length; i++) {
      const step = run.steps[i];
      const row = el.timeline.querySelector(`.t-row[data-step-id="${step.id}"]`);
      if (row) updateStepRow(row, step);
      else upsertStepRow(step, false);
    }
  }

  // ------------------------------------------------------------------ verdict helpers
  function findingsHtml(findings) {
    if (!Array.isArray(findings) || !findings.length) return "";
    return `<div class="v-section">
      <div class="v-section-head"><h4>Findings</h4><span class="v-count">${findings.length} signal${findings.length === 1 ? "" : "s"}</span></div>
      <ul class="findings">
        ${findings
          .map(
            (f) => `<li class="finding sev-${esc(String(f.severity || "info").toLowerCase())}">
              <div class="f-top">
                <span class="f-code">${esc(f.code || "")}</span>
                <span class="f-sev">${esc(String(f.severity || "INFO").toUpperCase())}</span>
                <span class="f-label">${esc(f.label || "")}</span>
              </div>
              <p>${esc(f.text || "")}</p>
              ${f.evidence ? `<span class="f-evidence">${esc(f.evidence)}</span>` : ""}
            </li>`
          )
          .join("")}
      </ul>
    </div>`;
  }

  function riskHeaderHtml(risk, opts) {
    risk = risk || {};
    opts = opts || {};
    const lvl = String(risk.level || "SAFE").toUpperCase();
    const idx = { SAFE: 0, NOTICE: 1, WARN: 2, BLOCK: 3 }[lvl] || 0;
    const score = Math.max(0, Math.min(100, num(risk.score)));
    const segs = ["safe", "notice", "warn", "block"]
      .map((name, i) => `<span class="meter-seg seg-${name} ${i <= idx ? "on" : ""}"></span>`)
      .join("");
    return `<div class="verdict-head">
      <div class="v-topline">
        <span class="risk-badge" data-level="${esc(lvl)}">${esc(lvl)}</span>
        <span class="v-kicker">${opts.kicker || "RISK VERDICT"}</span>
        ${opts.runId ? `<span class="v-run-id">${esc(opts.runId)}</span>` : ""}
      </div>
      <div class="score-row">
        <div class="score"><span class="score-num">${fmtInt(score)}</span><span class="score-den">/100</span></div>
        <div class="risk-meter" aria-hidden="true">
          <div class="meter-track">${segs}<span class="meter-marker" style="left:${score}%"></span></div>
          <div class="meter-labels"><span>SAFE</span><span>NOTICE</span><span>WARN</span><span>BLOCK</span></div>
        </div>
      </div>
      <h3 class="verdict-headline">${esc(risk.headline || "")}</h3>
      <p class="verdict-summary">${esc(risk.summary || "")}</p>
      ${risk.recommended_action ? `<p class="verdict-rec" data-level="${esc(lvl)}"><span>RECOMMENDATION</span>${esc(risk.recommended_action)}</p>` : ""}
    </div>`;
  }

  function costSectionHtml(cost, category) {
    if (!cost) return "";
    const alts = cost.alternatives || [];
    const isBudget = !!cost.budget;
    const altsLabel = isBudget || category === "cloud_billing" ? "Cheaper alternatives" : "Safer alternatives";
    const rate = cost.rate_krw_per_usd ? Math.round(num(cost.rate_krw_per_usd)) : 1450;

    // Hero side metric
    let sideLabel = "Total exposure";
    let sideValue = fmtKrw(cost.total_krw);
    let sideSub = `${fmtUsd(cost.total_usd)} · ${cost.total_period || "none"}`;
    if (category === "cloud_billing") {
      sideLabel = "Annual exposure";
      sideValue = fmtKrw(cost.total_krw) + "/yr";
      sideSub = `${fmtUsd(cost.total_usd)} auto-renew`;
    } else if (isBudget) {
      sideLabel = "Monthly budget";
      sideValue = fmtKrw(cost.budget.limit_krw);
      sideSub = `${cost.budget.used_pct}% used`;
    } else if (category !== "generic") {
      sideLabel = "Exposure";
      sideValue = "₩0";
      sideSub = "non-monetary risk";
    } else {
      sideLabel = "Direct cost";
      sideValue = fmtKrw(cost.total_krw);
      sideSub = "no billing entity";
    }

    const itemsHtml = (cost.items || [])
      .map(
        (item) => `<div class="cost-item ${item.kind === "hold" ? "hold" : ""}">
          <div class="ci-left">
            <span class="ci-label">${esc(item.label)}</span>
            ${item.note ? `<span class="ci-note">${esc(item.note)}</span>` : ""}
          </div>
          <div class="ci-right">
            <span class="ci-krw">${fmtKrw(item.krw)}</span>
            <span class="ci-usd">${fmtUsd(item.usd)}</span>
          </div>
        </div>`
      )
      .join("");

    let budgetHtml = "";
    if (isBudget) {
      const b = cost.budget;
      const over = !!b.over_budget;
      const capLeft = over && b.total_krw > 0 ? Math.max(0, Math.min(100, (b.limit_krw / b.total_krw) * 100)) : null;
      const fillWidth = over ? 100 : Math.min(100, b.used_pct);
      budgetHtml = `<div class="budget-block ${over ? "" : "ok"}">
        <div class="budget-top">
          <span>${esc(b.label || "Monthly budget")}</span>
          <span class="budget-nums"><b>${fmtKrw(b.total_krw)}</b> / ${fmtKrw(b.limit_krw)}</span>
        </div>
        <div class="budget-bar">
          <div class="budget-fill" style="width:${fillWidth}%"></div>
          ${capLeft != null ? `<div class="budget-cap" style="left:${capLeft}%"></div>` : ""}
        </div>
        <div class="budget-foot">
          <span class="${over ? "over" : "under"}">${over ? "▲ over by " + fmtKrw(b.delta_krw) : "under by " + fmtKrw(Math.abs(b.delta_krw))}</span>
          <span>${num(b.used_pct).toFixed(0)}% of ${fmtKrw(b.limit_krw)}</span>
        </div>
      </div>`;
    }

    const altsHtml = alts.length
      ? `<div class="alts-head"><h5>${altsLabel}</h5><span>auto-ranked · ${alts.length} found</span></div>
        <div class="alts">
          ${alts
            .map((a) => {
              let priceHtml;
              if (a.period === "none" || a.cost_usd === 0) {
                priceHtml = `<b>₩0</b><span>no direct cost</span>`;
              } else {
                priceHtml = `<b>${fmtKrw(a.cost_krw)}</b><span>${a.period === "month" ? "/mo" : "/yr"} · ${fmtUsd(a.cost_usd)}</span>`;
              }
              let saveHtml = "";
              if (a.budget_delta_krw != null) {
                if (a.fits_budget) {
                  saveHtml = `<span class="alt-save">${fmtKrw(a.budget_delta_krw)} under</span>
                    <span class="alt-save">saves ${fmtKrw(a.saving_krw)}/mo</span>`;
                } else {
                  saveHtml = `<span class="alt-save over">${fmtKrw(Math.abs(a.budget_delta_krw))} over</span>
                    <span class="alt-save">saves ${fmtKrw(a.saving_krw)}/mo</span>`;
                }
              } else if (a.period !== "none" && a.saving_krw > 0) {
                saveHtml = `<span class="alt-save">saves ${fmtKrw(a.saving_krw)}/yr</span>`;
              }
              return `<div class="alt ${a.recommended ? "recommended" : ""}">
                <div class="alt-rank">${pad2(a.rank)}</div>
                <div>
                  <span class="alt-name">${esc(a.name)}</span>
                  <div class="alt-tagline">
                    ${a.recommended ? `<span class="alt-tag">RECOMMENDED</span>` : ""}
                    ${a.tag ? `<span class="alt-tag">${esc(a.tag)}</span>` : ""}
                  </div>
                  <p class="alt-note">${esc(a.note)}</p>
                  ${a.provider ? `<div class="alt-provider">${esc(a.provider)}</div>` : ""}
                </div>
                <div class="alt-price">${priceHtml}${saveHtml}</div>
              </div>`;
            })
            .join("")}
        </div>`
      : "";

    return `<div class="v-section cost-section">
      <div class="v-section-head"><h4>Cost reconciliation</h4><span class="v-count">1 USD = ${fmtKrw(rate)}</span></div>
      <div class="cost-hero">
        <div>
          <span class="cost-label">${esc(cost.headline_label || "Direct cost")}</span>
          <div class="cost-big">${fmtKrw(cost.headline_krw)}<span class="cost-usd">${fmtUsd(cost.headline_usd)}</span></div>
        </div>
        <div class="cost-side">${esc(sideLabel)}<b>${esc(sideValue)}</b><span>${esc(sideSub)}</span></div>
      </div>
      <p class="cost-note">${esc(cost.exposure_note || "")}</p>
      <div class="cost-items">${itemsHtml}</div>
      ${budgetHtml}
      ${altsHtml}
    </div>`;
  }

  function policyMetaChips(policy, opts) {
    opts = opts || {};
    const m = policy.match || {};
    const chips = [
      `action: ${policy.action}`,
      `mode: ${policy.mode}`,
      `category: ${policy.category}`,
    ];
    if (m.condition === "preauth_hold") chips.push(`hold ≥ ${fmtUsd(m.min_amount_usd || 50).replace(".00", "")}`);
    else if (m.condition === "over_budget") chips.push(`total > ${fmtKrw(m.max_monthly_krw || 0)}`);
    else if (m.condition === "keywords_overlap") {
      const kw = (m.keywords || []).slice(0, 4).join(", ");
      chips.push(`keywords: ${kw}${(m.keywords || []).length > 4 ? "…" : ""}`);
    } else chips.push("match: any in category");
    if (opts.isApplied) {
      chips.push(`hits: ${policy.hits}`);
      chips.push("0 human prompts");
    }
    if (policy.source && policy.source.scenario_title) chips.push(`from: ${policy.source.scenario_title}`);
    return chips.map((c) => `<span>${esc(c)}</span>`).join("");
  }

  function gateCardHtml(approval, risk, ctx) {
    const lvl = String((risk && risk.level) || approval.risk_level || "WARN").toUpperCase();
    const suggested = approval.suggested_reasons || (ctx && ctx.suggested_reasons) || [];
    const toolCall = (ctx && ctx.tool_call) || approval.tool_call || "";
    const chips = suggested
      .map(
        (r) =>
          `<button type="button" class="chip" data-action="chip" data-target="reason-${esc(approval.id)}" data-reason="${esc(r)}">${esc(r)}</button>`
      )
      .join("");
    return `<div class="gate-card level-${esc(lvl)}" data-gate="${esc(approval.id)}">
      <div class="gate-head">
        <span class="gate-pulse"></span>
        <span class="gate-title">Human approval required</span>
        <span class="gate-sub">${esc(approval.id)}</span>
      </div>
      <p class="gate-desc">This <b>${esc(lvl)}</b> action is paused before execution. Approve it once, or reject it with a reason to teach SentinelDesk a lasting rule.</p>
      <div class="gate-tool"><span class="gt-label">REQUESTED ACTION</span><code>${esc(toolCall)}</code></div>
      <div class="reason-label"><label for="reason-${esc(approval.id)}">Rejection reason <span>learned as a long-term policy</span></label></div>
      <textarea id="reason-${esc(approval.id)}" class="reason-input" data-approval="${esc(approval.id)}" rows="2" maxlength="500" placeholder="e.g. Block pre-authorization holds over $50"></textarea>
      <div class="reason-chips">${chips}</div>
      <div class="gate-actions">
        <button type="button" class="btn btn-reject" data-decision="reject" data-approval="${esc(approval.id)}">${ICONS.x}<span class="btn-label">Reject</span></button>
        <button type="button" class="btn btn-approve" data-decision="approve" data-approval="${esc(approval.id)}">${ICONS.check}<span class="btn-label">Approve once</span></button>
      </div>
      <p class="gate-foot">Nothing runs until you choose. Rejections become structured rules in <code>memory/learned_policies.json</code>.</p>
    </div>`;
  }

  function outcomeCardHtml(run) {
    const o = run.outcome || {};
    const mem = run.memory || {};
    const code = o.code || "EXECUTED";
    const tone = code === "REJECTED" ? "bad" : code === "FILTERED" ? "warn" : "ok";
    const icon = code === "REJECTED" || code === "FILTERED" ? ICONS.shieldX : ICONS.shieldCheck;
    const codeText =
      code === "REJECTED"
        ? "REJECTED · BLOCKED BY HUMAN"
        : code === "FILTERED"
        ? "FILTERED · PRE-BLOCKED BY LEARNED POLICY"
        : code === "EXECUTED"
        ? "APPROVED · EXECUTED"
        : "AUTO-EXECUTED · LOW RISK";
    let html = `<div class="outcome-card ${tone}">
      <div class="outcome-head">
        <span class="outcome-icon">${icon}</span>
        <div>
          <span class="outcome-code">${codeText}</span>
          <h4>${esc(o.title || "")}</h4>
        </div>
      </div>
      <p class="outcome-detail">${esc(o.detail || "")}</p>`;
    if (o.receipt) html += `<div class="receipt">receipt · ${esc(o.receipt)}</div>`;
    if (Array.isArray(o.side_effects) && o.side_effects.length) {
      html += `<ul class="side-effects">${o.side_effects.map((s) => `<li>${esc(s)}</li>`).join("")}</ul>`;
    }
    const learned = mem.learned_policy;
    const applied = mem.applied_policy;
    const policy = learned || applied;
    if (policy) {
      const isApplied = !learned && applied;
      const badge = isApplied
        ? "LEARNED POLICY APPLIED"
        : mem.learned_created === false
        ? "POLICY UPDATED"
        : "NEW POLICY LEARNED";
      html += `<div class="learned-card">
        <div class="learned-top"><span class="learned-badge">${badge}</span><code>${esc(policy.id)}</code></div>
        <div class="learned-title">${esc(policy.title)}</div>
        <p class="learned-desc">${esc(policy.description)}</p>
        <div class="learned-meta">${policyMetaChips(policy, { isApplied })}</div>
      </div>`;
    } else if (code === "EXECUTED" || code === "AUTO_EXECUTED") {
      html += `<div class="learned-card">
        <div class="learned-top"><span class="learned-badge">MEMORY UNCHANGED</span><code>0 rules written</code></div>
        <p class="learned-desc">${
          code === "EXECUTED"
            ? "Approval recorded in the audit trail. No new policy was learned from an approval."
            : "Low-risk auto-execution logged. No human prompt was needed."
        }</p>
      </div>`;
    }
    html += `<div class="outcome-actions">`;
    if (code === "REJECTED" || code === "FILTERED") {
      html += `<button type="button" class="btn btn-ghost btn-small" data-action="open-memory">View in memory ${ICONS.arrowRight}</button>`;
      html += `<button type="button" class="btn btn-primary-ghost btn-small" data-action="replay-run">${ICONS.replay} Re-run request</button>`;
    } else {
      html += `<button type="button" class="btn btn-ghost btn-small" data-action="open-trace" data-run="${esc(run.id)}">View LangSmith trace ${ICONS.arrowRight}</button>`;
    }
    html += `</div></div>`;
    return html;
  }

  function emptyVerdictHtml() {
    return `<div class="verdict-empty">
      <div class="overline"><span class="overline-line"></span>DECISION PANEL</div>
      <h3>Standing by.</h3>
      <p>Pick a preset scenario or type a request. SentinelDesk will plan, audit and pause here before anything irreversible happens.</p>
      <div class="legend">
        <div class="legend-row"><span class="risk-dot safe"></span><b>SAFE / NOTICE</b><span>auto-executes, logged to trace</span></div>
        <div class="legend-row"><span class="risk-dot warn"></span><b>WARN</b><span>pauses for human approval</span></div>
        <div class="legend-row"><span class="risk-dot block"></span><b>BLOCK</b><span>pauses · rejection teaches memory</span></div>
        <div class="legend-row"><span class="risk-dot notice"></span><b>LEARNED</b><span>policy pre-blocks before the gate</span></div>
      </div>
      <div class="empty-foot">Baseline guardrails · 4 active · deterministic offline engine</div>
    </div>`;
  }

  function analyzingHtml() {
    return `<div class="analyzing">
      <div class="overline"><span class="overline-line"></span>ANALYZING REQUEST</div>
      <div class="skel" style="width:38%"></div>
      <div class="skel" style="width:86%;height:6px;margin-top:18px"></div>
      <div class="skel" style="width:64%"></div>
      <div class="skel" style="width:74%"></div>
      <div class="skel" style="width:52%"></div>
      <p class="panel-sub" style="margin-top:16px">Planner is decomposing the request…</p>
    </div>`;
  }

  function renderVerdict(run, upTo) {
    if (!el.verdictPanel) return;
    let html;
    if (!run) {
      html = emptyVerdictHtml();
    } else if (upTo === 0) {
      html = analyzingHtml();
    } else {
      const visible = run.steps.slice(0, upTo);
      const lastByPhase = {};
      visible.forEach((s) => {
        lastByPhase[s.phase] = s;
      });
      const total = run.steps.length;
      if (!lastByPhase.RISK_AUDIT) {
        html = analyzingHtml();
      } else {
        html = riskHeaderHtml(run.risk, { runId: run.id });
        html += findingsHtml(run.risk.findings);
        if (lastByPhase.COST_RECONCILE) html += costSectionHtml(run.cost, run.category);

        const approval = run.approval;
        if (run.status === "awaiting_approval" && approval && approval.status === "pending" && lastByPhase.HITL_GATE && lastByPhase.HITL_GATE.status === "waiting") {
          html += gateCardHtml(approval, run.risk, { tool_call: run.tool_call, suggested_reasons: run.approval.suggested_reasons });
        } else if (
          approval &&
          approval.status !== "pending" &&
          run.status !== "awaiting_approval" &&
          upTo < total
        ) {
          const approved = approval.status === "approved";
          html += `<div class="gate-card resolved">
            <div class="gate-head">
              <span class="gate-pulse"></span>
              <span class="gate-title">${approved ? "Approved — executing action…" : "Rejected — memory keeper is structuring your reason…"}</span>
              <span class="gate-sub">${esc(approval.id)}</span>
            </div>
          </div>`;
        } else if (run.outcome && upTo >= total) {
          html += outcomeCardHtml(run);
        }
      }
    }
    if (el.verdictPanel.dataset.html !== html) {
      el.verdictPanel.innerHTML = html;
      el.verdictPanel.dataset.html = html;
    }
  }

  function updateCounters(run, count) {
    const shown = run ? run.steps.slice(0, count) : [];
    const lat = shown.reduce((a, s) => a + num(s.latency_ms), 0);
    const tok = shown.reduce((a, s) => a + num(s.tokens && s.tokens.total), 0);
    if (run) {
      el.timelineTotals.textContent = `${count} / ${run.steps.length} steps · ${fmtMs(lat)} · ${fmtTok(tok)}`;
      el.topTrace.textContent = run.trace_id.slice(0, 8);
      el.topTrace.title = run.trace_id;
      el.topTokens.textContent = fmtInt(tok);
      el.timelineSub.textContent = `Streaming · ${run.engine_mode} · ${run.model}`;
    } else {
      el.timelineTotals.textContent = "0 steps";
      el.topTrace.textContent = "—";
      el.topTokens.textContent = "0";
    }
  }

  // ------------------------------------------------------------------ playback
  function setupRunShell(run) {
    clearTimeline();
    el.verdictPanel.dataset.html = "";
    renderGraph(run, 0);
    renderPlan(run, 0);
    renderVerdict(run, 0);
    updateCounters(run, 0);
    el.topTrace.textContent = run.trace_id.slice(0, 8);
    el.topTrace.title = run.trace_id;
  }

  async function playFrom(run, fromIndex, token) {
    for (let i = fromIndex; i < run.steps.length; i++) {
      const step = run.steps[i];
      if (token !== state.playToken) return false;
      const waitMs = Math.max(30, Math.round((PHASE_DELAY[step.phase] || 400) / state.speed));
      await delay(waitMs);
      if (token !== state.playToken) return false;
      upsertStepRow(step, true);
      syncVisibleRows(run, i + 1);
      state.displayedSteps = i + 1;
      renderGraph(run, i + 1);
      renderPlan(run, i + 1);
      renderVerdict(run, i + 1);
      updateCounters(run, i + 1);
    }
    return true;
  }

  async function submitRun(promptArg, scenarioIdArg) {
    const prompt = (promptArg != null ? promptArg : el.promptInput.value).trim();
    const scenarioId = scenarioIdArg !== undefined ? scenarioIdArg : state.selectedScenarioId;
    if (!prompt && !scenarioId) {
      el.promptInput.focus();
      showToast("Type a request or pick a preset scenario.");
      return;
    }
    const token = ++state.playToken;
    setRunBusy(true);
    try {
      const run = await api("/runs", {
        method: "POST",
        body: JSON.stringify({ prompt, scenario_id: scenarioId || null }),
      });
      if (token !== state.playToken) return;
      state.run = run;
      state.displayedSteps = 0;
      state.activeScenarioId = scenarioId || null;
      markActiveScenario();
      setupRunShell(run);
      const completed = await playFrom(run, 0, token);
      if (!completed) return;
      state.displayedSteps = run.steps.length;
      renderGraph(run, run.steps.length);
      renderPlan(run, run.steps.length);
      renderVerdict(run, run.steps.length);
      updateCounters(run, run.steps.length);
      if (run.fallback_reason) {
        showToast("Live engine unavailable — fell back to deterministic offline engine.");
      }
      await afterRunShown(run);
    } catch (err) {
      showToast("Run failed: " + err.message);
    } finally {
      if (token === state.playToken) setRunBusy(false);
    }
  }

  async function afterRunShown(run) {
    await Promise.all([refreshStats(), refreshApprovals(), refreshRuns(), refreshMemory()]);
    if (state.view === "memory") renderMemory();
    if (state.view === "approvals") renderApprovalsView();
    if (state.view === "traces") renderTraceList();
  }

  async function decide(approvalId, decision, reason, source) {
    const buttons = $$(`[data-decision][data-approval="${approvalId}"]`);
    buttons.forEach((b) => {
      b.disabled = true;
    });
    const clicked = buttons.find((b) => b.dataset.decision === decision);
    if (clicked) {
      const label = $(".btn-label", clicked);
      if (label) label.textContent = decision === "approve" ? "Approving…" : "Rejecting…";
    }
    try {
      const updated = await api(`/approvals/${approvalId}/decision`, {
        method: "POST",
        body: JSON.stringify({ decision, reason: reason || "" }),
      });
      if (source === "workbench" && state.run && state.run.id === updated.id) {
        const prev = state.run.steps.length;
        state.run = updated;
        // Show a resolved-gate state during the short resume animation.
        renderVerdict(updated, prev);
        syncVisibleRows(updated, prev);
        const token = ++state.playToken;
        const completed = await playFrom(updated, prev, token);
        if (!completed) return;
        state.displayedSteps = updated.steps.length;
        renderGraph(updated, updated.steps.length);
        renderPlan(updated, updated.steps.length);
        renderVerdict(updated, updated.steps.length);
        updateCounters(updated, updated.steps.length);
        await afterRunShown(updated);
        if (decision === "reject") {
          const pid = updated.memory && updated.memory.learned_policy ? updated.memory.learned_policy.id : "";
          showToast(`Rejection learned — policy ${pid} saved to long-term memory.`);
        } else {
          showToast("Approved once — action executed and logged.");
        }
      } else {
        if (decision === "reject") {
          const pid = updated.memory && updated.memory.learned_policy ? updated.memory.learned_policy.id : "";
          showToast(`Rejection learned — policy ${pid} saved to long-term memory.`);
        } else {
          showToast("Approved once — action executed and logged.");
        }
        await refreshAll();
        if (state.view === "approvals") renderApprovalsView();
        if (state.view === "memory") renderMemory();
        if (state.view === "traces") renderTraceList();
      }
    } catch (err) {
      showToast("Decision failed: " + err.message);
      await refreshApprovals();
      if (state.view === "approvals") renderApprovalsView();
      else if (state.run) renderVerdict(state.run, state.displayedSteps);
    }
  }

  function syncApprovalState() {
    // Refresh badge counts right away after a decision.
    refreshApprovals();
  }

  async function replayCurrentRun() {
    if (!state.run) return;
    const prompt = state.run.prompt;
    const scenarioId = state.run.scenario_id || null;
    el.promptInput.value = prompt;
    state.selectedScenarioId = scenarioId;
    await submitRun(prompt, scenarioId);
  }

  async function loadRunInWorkbench(runId) {
    try {
      const run = await api(`/runs/${runId}`);
      state.playToken += 1;
      state.run = run;
      state.displayedSteps = run.steps.length;
      state.selectedScenarioId = run.scenario_id || null;
      state.activeScenarioId = run.scenario_id || null;
      el.promptInput.value = run.prompt;
      markActiveScenario();
      switchView("workbench");
      setupRunShell(run);
      run.steps.forEach((s) => upsertStepRow(s, false));
      syncVisibleRows(run, run.steps.length);
      renderGraph(run, run.steps.length);
      renderPlan(run, run.steps.length);
      renderVerdict(run, run.steps.length);
      updateCounters(run, run.steps.length);
      setRunBusy(false);
    } catch (err) {
      showToast("Could not load run: " + err.message);
    }
  }

  // ------------------------------------------------------------------ approvals view
  async function refreshApprovals() {
    try {
      const data = await api("/approvals");
      state.approvals = data.pending || [];
      updateApprovalBadges();
      if (state.view === "approvals") renderApprovalsView();
    } catch (err) {
      /* keep previous state */
    }
  }

  function updateApprovalBadges() {
    const n = state.approvals.length;
    if (el.navApprovalBadge) {
      el.navApprovalBadge.textContent = String(n);
      el.navApprovalBadge.classList.toggle("hot", n > 0);
    }
    if (el.mnavApprovalBadge) {
      el.mnavApprovalBadge.textContent = String(n);
      el.mnavApprovalBadge.classList.toggle("hot", n > 0);
    }
  }

  function renderApprovalsView() {
    if (!el.approvalsList) return;
    const pending = state.approvals || [];
    if (!pending.length) {
      el.approvalsList.innerHTML = `<div class="approval-emptystate">
        <h3>Queue is clear.</h3>
        <p>No WARN or BLOCK action is waiting for review. Run a preset from the workbench and SentinelDesk will pause any risky request here before it executes.</p>
        <button type="button" class="btn btn-ghost btn-small" data-action="go-workbench">Open workbench ${ICONS.arrowRight}</button>
      </div>`;
    } else {
      el.approvalsList.innerHTML = pending
        .map((item) => {
          const risk = item.risk || {};
          const approval = item.approval || {};
          return `<article class="approval-card" data-card-approval="${esc(approval.id)}">
            <div class="approval-top">
              <div class="v-topline">
                <span class="risk-badge" data-level="${esc(risk.level || "WARN")}">${esc(risk.level || "WARN")}</span>
                <span class="v-kicker">${esc((item.category_label || "").toUpperCase())} · WAITING FOR HUMAN</span>
                <span class="v-run-id">${esc(item.run_id)} · ${esc(fmtDateTime(item.created_at))}</span>
              </div>
              <p class="approval-prompt">“${esc(item.prompt)}”</p>
            </div>
            <div class="approval-grid">
              <div class="approval-left">
                ${riskHeaderHtml(risk, { kicker: "RISK VERDICT" })}
                ${findingsHtml(item.findings)}
                ${costSectionHtml(item.cost, item.category)}
              </div>
              <div class="approval-right">
                ${gateCardHtml(approval, risk, item)}
              </div>
            </div>
          </article>`;
        })
        .join("");
    }
    renderDecisionHistory();
  }

  function renderDecisionHistory() {
    if (!el.decisionHistory) return;
    const decided = (state.runs || []).filter((r) => r.status !== "awaiting_approval");
    if (el.decisionCount) el.decisionCount.textContent = `${decided.length} run${decided.length === 1 ? "" : "s"}`;
    if (!decided.length) {
      el.decisionHistory.innerHTML = `<div class="trace-empty" style="padding:14px 2px">No decisions yet. Approved, rejected and auto-executed runs will appear here.</div>`;
      return;
    }
    el.decisionHistory.innerHTML = decided
      .map((r) => {
        const tone = r.status === "rejected" ? "rejected" : r.status === "filtered" ? "filtered" : r.status === "approved" || r.status === "completed" ? "approved" : "";
        return `<div class="history-row" data-history-run="${esc(r.id)}" role="button" tabindex="0">
          <span class="history-time">${esc(fmtDateTime(r.created_at))}</span>
          <span class="history-prompt">${esc(r.prompt)}</span>
          <span class="history-outcome tr-status ${esc(tone)}">${esc((r.status === "completed" ? "auto-executed" : r.status).toUpperCase())}</span>
        </div>`;
      })
      .join("");
  }

  // ------------------------------------------------------------------ memory view
  function renderMemory() {
    const mem = state.memory;
    if (!mem) return;
    const rules = mem.rules || [];
    const stats = mem.stats || { total: rules.length, enabled: rules.length, disabled: 0, hits: 0 };

    if (el.memoryStats) {
      el.memoryStats.innerHTML = `
        <div class="mstat"><span class="mstat-label">ACTIVE POLICIES</span><b>${stats.enabled}</b><span>${stats.total} learned · ${stats.disabled} paused</span></div>
        <div class="mstat"><span class="mstat-label">TOTAL HITS</span><b>${stats.hits}</b><span>auto-filtered before the HITL gate</span></div>
        <div class="mstat"><span class="mstat-label">STORE</span><b>v${mem.version || 1}</b><span>learned_policies.json</span></div>`;
    }
    if (el.memoryRuleCount) el.memoryRuleCount.textContent = `${rules.length} rule${rules.length === 1 ? "" : "s"}`;
    if (el.memoryUpdated) el.memoryUpdated.textContent = `updated ${fmtDateTime(mem.updated_at)}`;
    if (el.navMemoryCount) el.navMemoryCount.textContent = String(stats.total);
    if (el.topPolicies) el.topPolicies.textContent = String(stats.enabled);
    if (el.statRules) el.statRules.textContent = String(stats.total);

    if (el.guardrailList) {
      el.guardrailList.innerHTML = (mem.builtin_guardrails || [])
        .map(
          (g) => `<div class="guardrail">
            <span class="g-code">${esc(g.id)}</span>
            <span class="g-title">${esc(g.title)}</span>
            <span class="g-text">${esc(g.text)}</span>
          </div>`
        )
        .join("");
    }

    if (!el.policyList) return;
    if (!rules.length) {
      el.policyList.innerHTML = `<div class="policy-empty">
        <h3>No learned policies yet.</h3>
        <p>Reject an action with a reason and SentinelDesk writes a structured rule here. Re-run the same request and it is filtered before the approval gate — with zero human prompts.</p>
        <button type="button" class="btn btn-ghost btn-small" data-action="try-memory-demo">Try scenario 04 — public share link ${ICONS.arrowRight}</button>
      </div>`;
      return;
    }
    el.policyList.innerHTML = rules
      .map((p) => {
        const disabled = p.enabled === false;
        const actionClass = p.action === "BLOCK" ? "action-block" : "action-filter";
        const modeClass = p.mode === "SILENT" ? "mode-silent" : "mode-filtered";
        const reason = p.source && p.source.reason ? p.source.reason : "";
        const srcRun = p.source && p.source.run_id ? p.source.run_id : "";
        const srcTitle = p.source && p.source.scenario_title ? p.source.scenario_title : "";
        return `<article class="policy-row ${disabled ? "disabled" : ""}" data-policy="${esc(p.id)}">
          <div class="policy-top">
            <span class="policy-id">${esc(p.id)}</span>
            <span class="pill ${actionClass}">${esc(p.action)}</span>
            <span class="pill ${modeClass}">${esc(p.mode)}</span>
            <span class="policy-hits"><b>${num(p.hits)}</b> hit${num(p.hits) === 1 ? "" : "s"}${p.last_applied_at ? " · last " + esc(timeAgo(p.last_applied_at)) : " · never triggered"}</span>
            <button type="button" class="switch" role="switch" aria-checked="${p.enabled ? "true" : "false"}" aria-label="Toggle policy ${esc(p.id)}" data-policy-toggle="${esc(p.id)}"><span></span></button>
            <button type="button" class="icon-btn" aria-label="Delete policy ${esc(p.id)}" title="Delete policy" data-policy-delete="${esc(p.id)}">${ICONS.trash}</button>
          </div>
          <h3 class="policy-title">${esc(p.title)}</h3>
          <p class="policy-desc">${esc(p.description)}</p>
          <div class="policy-source">
            <span class="ps-label">FROM REJECTION</span>
            <blockquote>${esc(reason)}</blockquote>
            <span class="ps-run">${esc(srcRun)}${srcTitle ? " · " + esc(srcTitle) : ""} · ${esc(fmtDateTime(p.created_at))}</span>
          </div>
          <div class="policy-match">${policyMetaChips(p)}</div>
        </article>`;
      })
      .join("");
  }

  async function refreshMemory() {
    try {
      state.memory = await api("/memory");
      renderMemory();
    } catch (err) {
      /* keep previous */
    }
  }

  async function togglePolicy(policyId) {
    const rule = (state.memory && state.memory.rules || []).find((r) => r.id === policyId);
    if (!rule) return;
    try {
      const res = await api(`/memory/${policyId}/toggle`, {
        method: "POST",
        body: JSON.stringify({ enabled: !rule.enabled }),
      });
      state.memory = res.memory;
      renderMemory();
      showToast(`${policyId} ${res.policy.enabled ? "enabled" : "paused"}.`);
      await refreshStats();
    } catch (err) {
      showToast("Toggle failed: " + err.message);
    }
  }

  async function deletePolicy(policyId) {
    try {
      const res = await api(`/memory/${policyId}`, { method: "DELETE" });
      state.memory = res.memory;
      renderMemory();
      await refreshStats();
      showToast(`Policy ${policyId} deleted.`);
    } catch (err) {
      showToast("Delete failed: " + err.message);
    }
  }

  function disarmReset() {
    state.resetArmed = false;
    clearTimeout(state.resetTimer);
    if (el.resetMemoryBtn) {
      el.resetMemoryBtn.classList.remove("confirming");
      el.resetMemoryBtn.textContent = "Reset all policies";
    }
  }

  async function handleResetClick() {
    if (!state.resetArmed) {
      state.resetArmed = true;
      el.resetMemoryBtn.classList.add("confirming");
      el.resetMemoryBtn.textContent = "Click again to confirm reset";
      clearTimeout(state.resetTimer);
      state.resetTimer = setTimeout(disarmReset, 3200);
      return;
    }
    disarmReset();
    try {
      const res = await api("/memory", { method: "DELETE" });
      state.memory = res.memory;
      renderMemory();
      await refreshStats();
      showToast(`Cleared ${res.cleared} learned polic${res.cleared === 1 ? "y" : "ies"}.`);
    } catch (err) {
      showToast("Reset failed: " + err.message);
    }
  }

  // ------------------------------------------------------------------ traces view
  async function refreshRuns() {
    try {
      const data = await api("/runs");
      state.runs = data.runs || [];
      if (state.view === "traces") renderTraceList();
      if (state.view === "approvals") renderDecisionHistory();
    } catch (err) {
      /* keep previous */
    }
  }

  function renderTraceList() {
    if (!el.traceRunList) return;
    const runs = state.runs || [];
    if (el.traceCount) el.traceCount.textContent = `${runs.length} run${runs.length === 1 ? "" : "s"}`;
    if (!runs.length) {
      el.traceRunList.innerHTML = `<div class="trace-empty">No runs yet. Deploy an agent from the workbench to capture a trace.</div>`;
      if (el.traceJson) el.traceJson.textContent = "{}";
      if (el.traceIdLabel) el.traceIdLabel.textContent = "—";
      return;
    }
    if (!state.currentTraceRunId || !runs.some((r) => r.id === state.currentTraceRunId)) {
      state.currentTraceRunId = runs[0].id;
    }
    el.traceRunList.innerHTML = runs
      .map((r) => {
        const active = r.id === state.currentTraceRunId;
        return `<button type="button" class="trace-run ${active ? "active" : ""}" data-trace-run="${esc(r.id)}">
          <div class="tr-top">
            <span>${esc(fmtDateTime(r.created_at))} · ${esc(r.id)}</span>
            <span class="tr-status ${esc(r.status)}">${esc((r.status || "").replace("_", " ").toUpperCase())}</span>
          </div>
          <p class="tr-prompt">${esc(r.prompt)}</p>
          <div class="tr-meta">
            <span>${esc(r.scenario_title || "Custom request")}</span>
            <span>${num(r.steps)} steps</span>
            <span>${fmtTok(r.tokens_total)}</span>
            <span>${fmtMs(r.latency_ms_total)}</span>
            <span>${esc(r.engine_mode || "")}</span>
          </div>
        </button>`;
      })
      .join("");
    if (state.currentTraceRunId) selectTrace(state.currentTraceRunId);
  }

  async function selectTrace(runId) {
    state.currentTraceRunId = runId;
    $$(".trace-run", el.traceRunList).forEach((b) => b.classList.toggle("active", b.dataset.traceRun === runId));
    try {
      let trace = state.traceCache[runId];
      if (!trace) {
        trace = await api(`/runs/${runId}/trace`);
        state.traceCache[runId] = trace;
      }
      state.currentTrace = trace;
      if (el.traceIdLabel) el.traceIdLabel.textContent = trace.trace_id;
      if (el.traceJson) el.traceJson.textContent = JSON.stringify(trace, null, 2);
    } catch (err) {
      showToast("Trace load failed: " + err.message);
    }
  }

  async function copyTraceJson() {
    if (!state.currentTrace) {
      showToast("No trace selected.");
      return;
    }
    const text = JSON.stringify(state.currentTrace, null, 2);
    try {
      if (navigator.clipboard && navigator.clipboard.writeText) {
        await navigator.clipboard.writeText(text);
      } else {
        throw new Error("clipboard unavailable");
      }
      showToast("Trace JSON copied to clipboard.");
    } catch (err) {
      const ta = document.createElement("textarea");
      ta.value = text;
      ta.style.position = "fixed";
      ta.style.opacity = "0";
      document.body.appendChild(ta);
      ta.select();
      try {
        document.execCommand("copy");
        showToast("Trace JSON copied to clipboard.");
      } catch (e2) {
        showToast("Copy failed — select the JSON manually.");
      }
      ta.remove();
    }
  }

  // ------------------------------------------------------------------ stats / mode
  async function refreshStats() {
    try {
      state.stats = await api("/stats");
      const s = state.stats;
      if (el.statIntercepted) el.statIntercepted.textContent = String(s.intercepted || 0);
      if (el.statRules) el.statRules.textContent = String((s.policies && s.policies.total) || 0);
      if (el.topPolicies) el.topPolicies.textContent = String((s.policies && s.policies.enabled) || 0);
      if (el.navMemoryCount) el.navMemoryCount.textContent = String((s.policies && s.policies.total) || 0);
    } catch (err) {
      /* ignore */
    }
  }

  async function refreshMode() {
    try {
      state.mode = await api("/mode");
      const m = state.mode;
      const live = m.mode === "langchain-live";
      el.modeText.textContent = live ? "LIVE · LANGCHAIN" : "OFFLINE · DETERMINISTIC";
      el.modePill.classList.toggle("live", live);
      if (el.engineName) el.engineName.textContent = live ? "Deep Agents" : "Deterministic";
      el.modePill.title = `${m.engine_label} · model: ${m.model} · LangSmith: ${m.langsmith_tracing ? "on" : "off"}`;
    } catch (err) {
      /* ignore */
    }
  }

  async function refreshAll() {
    await Promise.all([refreshMode(), refreshStats(), refreshMemory(), refreshApprovals(), refreshRuns()]);
    if (state.view === "approvals") renderApprovalsView();
    if (state.view === "traces") renderTraceList();
  }

  // ------------------------------------------------------------------ navigation
  function switchView(name) {
    state.view = name;
    $$(".view").forEach((v) => {
      const active = v.dataset.view === name;
      v.hidden = !active;
      v.classList.toggle("active", active);
    });
    $$(".nav-item").forEach((b) => b.classList.toggle("active", b.dataset.view === name));
    $$(".mnav-item").forEach((b) => b.classList.toggle("active", b.dataset.view === name));
    try {
      window.scrollTo({ top: 0, behavior: "instant" });
    } catch (e) {
      window.scrollTo(0, 0);
    }
    if (name === "memory") refreshMemory();
    if (name === "approvals") {
      refreshApprovals().then(renderApprovalsView);
      refreshRuns();
    }
    if (name === "traces") {
      refreshRuns().then(renderTraceList);
    }
  }

  // ------------------------------------------------------------------ event handlers
  function handleScenarioClick(scenarioId) {
    const s = state.scenarioById[scenarioId];
    if (!s) return;
    el.promptInput.value = s.prompt;
    state.selectedScenarioId = scenarioId;
    state.activeScenarioId = scenarioId;
    markActiveScenario();
    if (state.view !== "workbench") switchView("workbench");
    submitRun(s.prompt, scenarioId);
  }

  function handleChipClick(targetId, reason) {
    const input = document.getElementById(targetId);
    if (!input) return;
    input.value = reason;
    input.dispatchEvent(new Event("input", { bubbles: true }));
    input.focus({ preventScroll: true });
  }

  function handleReasonInput(input) {
    const card = input.closest(".gate-card");
    if (!card) return;
    const val = input.value.trim();
    $$(".chip", card).forEach((c) => c.classList.toggle("active", c.dataset.reason === val));
    const rejectLabel = $('[data-decision="reject"] .btn-label', card);
    if (rejectLabel) rejectLabel.textContent = val ? "Reject & learn" : "Reject";
  }

  async function tryMemoryDemo() {
    switchView("workbench");
    handleScenarioClick("public-share-link");
  }

  function bindEvents() {
    // Top-level delegated clicks
    document.addEventListener("click", async (ev) => {
      const t = ev.target;
      if (!(t instanceof Element)) return;

      const navBtn = t.closest(".nav-item, .mnav-item, .brand[data-nav]");
      if (navBtn) {
        const view = navBtn.dataset.view || navBtn.dataset.nav;
        if (view) switchView(view);
        return;
      }

      const scBtn = t.closest("[data-scenario]");
      if (scBtn) {
        handleScenarioClick(scBtn.dataset.scenario);
        return;
      }

      const chip = t.closest('[data-action="chip"]');
      if (chip) {
        handleChipClick(chip.dataset.target, chip.dataset.reason);
        return;
      }

      const decisionBtn = t.closest("[data-decision]");
      if (decisionBtn) {
        const approvalId = decisionBtn.dataset.approval;
        const decision = decisionBtn.dataset.decision;
        const card = decisionBtn.closest(".gate-card");
        const input = card ? $(".reason-input", card) : null;
        const reason = input ? input.value.trim() : "";
        const source = state.view === "workbench" && state.run && state.run.approval && state.run.approval.id === approvalId ? "workbench" : "other";
        await decide(approvalId, decision, reason, source);
        return;
      }

      const toggle = t.closest("[data-policy-toggle]");
      if (toggle) {
        await togglePolicy(toggle.dataset.policyToggle);
        return;
      }

      const del = t.closest("[data-policy-delete]");
      if (del) {
        await deletePolicy(del.dataset.policyDelete);
        return;
      }

      const traceBtn = t.closest("[data-trace-run]");
      if (traceBtn) {
        selectTrace(traceBtn.dataset.traceRun);
        return;
      }

      const histRow = t.closest("[data-history-run]");
      if (histRow) {
        loadRunInWorkbench(histRow.dataset.historyRun);
        return;
      }

      const stepToggle = t.closest("[data-toggle-step]");
      if (stepToggle) {
        const pre = document.getElementById("detail-" + stepToggle.dataset.toggleStep);
        if (pre) {
          const open = pre.classList.toggle("open");
          stepToggle.setAttribute("aria-expanded", open ? "true" : "false");
          stepToggle.textContent = open ? "Hide JSON detail" : "View JSON detail";
        }
        return;
      }

      const actionBtn = t.closest("[data-action]");
      if (actionBtn) {
        const action = actionBtn.dataset.action;
        if (action === "open-memory") switchView("memory");
        else if (action === "replay-run") replayCurrentRun();
        else if (action === "open-trace" && actionBtn.dataset.run) {
          state.currentTraceRunId = actionBtn.dataset.run;
          switchView("traces");
          refreshRuns().then(renderTraceList);
        } else if (action === "go-workbench") switchView("workbench");
        else if (action === "try-memory-demo") tryMemoryDemo();
        return;
      }
    });

    document.addEventListener("input", (ev) => {
      const t = ev.target;
      if (!(t instanceof Element)) return;
      if (t.id === "promptInput") {
        state.selectedScenarioId = null;
        state.activeScenarioId = null;
        markActiveScenario();
      } else if (t.classList.contains("reason-input")) {
        handleReasonInput(t);
      }
    });

    el.promptForm.addEventListener("submit", (ev) => {
      ev.preventDefault();
      const prompt = el.promptInput.value.trim();
      const s = state.selectedScenarioId ? state.scenarioById[state.selectedScenarioId] : null;
      const scenarioId = s && prompt === s.prompt ? s.id : null;
      if (!scenarioId) state.activeScenarioId = null;
      markActiveScenario();
      submitRun(prompt, scenarioId);
    });

    el.clearBtn.addEventListener("click", () => {
      el.promptInput.value = "";
      state.selectedScenarioId = null;
      state.activeScenarioId = null;
      markActiveScenario();
      el.promptInput.focus();
    });

    el.promptInput.addEventListener("keydown", (ev) => {
      if ((ev.metaKey || ev.ctrlKey) && ev.key === "Enter") {
        ev.preventDefault();
        el.promptForm.requestSubmit();
      }
    });

    el.modePill.addEventListener("click", () => {
      const m = state.mode;
      if (!m) return;
      const keys = Object.keys(m.keys || {})
        .filter((k) => k !== "any_llm" && m.keys[k])
        .map((k) => k.toUpperCase());
      showToast(`${m.engine_label} · ${m.model} · API keys: ${keys.length ? keys.join(", ") : "none (offline mode)"}`);
    });

    el.resetMemoryBtn.addEventListener("click", handleResetClick);
    el.copyTraceBtn.addEventListener("click", copyTraceJson);

    // Collapse reason chips reset when typing clears them; keep Enter simple.
    document.addEventListener("keydown", (ev) => {
      if (ev.key === "Enter" && (ev.metaKey || ev.ctrlKey) && ev.target && ev.target.id === "promptInput") {
        el.promptForm.requestSubmit();
      }
    });
  }

  // ------------------------------------------------------------------ init
  async function init() {
    initGraph();
    clearTimeline();
    renderVerdict(null, 0);
    renderPlan(null, 0);
    bindEvents();
    try {
      const data = await api("/scenarios");
      state.scenarios = data.scenarios || [];
      state.scenarios.forEach((s) => {
        state.scenarioById[s.id] = s;
      });
      renderScenarios();
    } catch (err) {
      showToast("Could not load scenarios: " + err.message);
    }
    await refreshAll();
    if (document.fonts && document.fonts.ready) {
      try {
        await document.fonts.ready;
      } catch (e) {
        /* ignore */
      }
    }
    document.documentElement.dataset.ready = "1";
  }

  // Expose a tiny control surface for automated QA / demo recording.
  window.__sentinel = {
    state,
    switchView,
    submitRun,
    handleScenarioClick,
    loadRunInWorkbench,
    replayCurrentRun,
    setSpeed(v) {
      state.speed = Math.max(0.25, Math.min(8, Number(v) || 1));
    },
    refreshAll,
  };

  init();
})();
