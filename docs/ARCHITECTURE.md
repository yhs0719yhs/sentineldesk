# SentinelDesk Architecture

> Human-in-the-loop security desk for personal AI agents.
> Version 0.1.0 · Python 3.11+ · FastAPI + vanilla JS + optional LangChain Deep Agents / LangSmith.

---

## 1. Design goals

1. **Never act silently on risky requests.** Any `WARN` or `BLOCK` request must stop before execution and wait for a human decision.
2. **Make the decision auditable.** Every run exposes plan, findings with evidence, real USD/KRW totals, alternatives, per-step latency/tokens and a LangSmith-compatible trace.
3. **Learn from every rejection.** A human reason becomes a structured, testable policy rule stored on disk and applied before the approval gate.
4. **Demo anywhere, deploy live.** A deterministic offline engine reproduces the entire pipeline and schema with no API keys and no network. When LLM keys exist, a Deep Agents + LangChain + LangSmith pipeline runs in its place with identical schema.
5. **Safe by construction.** Execution is simulated; no shells, payments, OAuth or outbound requests are ever performed. The server binds to localhost and the UI has no external dependencies.

---

## 2. Module map

```
sentineldesk/
├── config.py         environment, key-presence flags, engine-mode selection
├── scenarios.py      5 preset scenarios, contexts, plan templates, custom prompt classifier
├── costs.py          usd_to_krw / formatting helpers
├── policies.py       built-in guardrails, rejection reason → structured policy, policy matcher
├── memory.py         PolicyStore (atomic JSON persistence at memory/learned_policies.json)
├── subagents.py      planner_plan, risk_auditor, cost_reconciler, simulate_execution
├── trace.py          build_langsmith_trace (LangSmith run-tree v1 schema)
├── live_pipeline.py  optional Deep Agents / LangChain / LangSmith adapter + output normalizers
├── engine.py         SentinelEngine: state machine, run store, approval queue, stats, persistence
├── server.py         FastAPI app + REST API + static hosting
├── __main__.py       `python -m sentineldesk` CLI
└── static/           index.html, styles.css, app.js, fonts/*.woff2
```

The engine is framework-free and synchronous. FastAPI only wraps it in HTTP handlers, which keeps the state machine trivially testable.

---

## 3. Deep Agents mapping

| Deep Agents capability | Offline implementation | Live implementation |
|---|---|---|
| **Planning & task decomposition** | `planner_plan(request)` builds 4–5 ordered plan items from `scenarios.PLANS`; `_sync_plan(run)` derives each item's status from the steps mapped to it (`plan_index`) | Plan wording returned in the orchestrator JSON and normalized before building the plan |
| **Multi-subagent orchestration** | `risk_auditor()` (hidden holds, auto-renewals, lookalike domains, excessive OAuth scopes, sensitive paths, budget overruns); `cost_reconciler()` (USD/KRW totals, budget delta, ranked alternatives); `memory_keeper` (`PolicyStore.match` before a run, `build_policy` + `PolicyStore.upsert` on rejection) | `create_deep_agent(model=..., system_prompt=ORCHESTRATOR_PROMPT, subagents=[risk_auditor, cost_reconciler, memory_keeper])` from `deepagents`; one Deep Agent invocation orchestrates the three subagents and returns JSON |
| **Human-in-the-Loop** | Run stops at `HITL_GATE` with `status = "awaiting_approval"`; `approval.status = "pending"`; `SentinelEngine.decide(approval_id, decision, reason)` resumes execution or blocks + learns | Same gate and resume logic; live pipeline only produces the analysis phase, so HITL and memory semantics are identical in both modes |
| **Long-term memory** | `memory/learned_policies.json` via `PolicyStore`; structured rules with `match.condition`, thresholds, keywords, source reason, hit counters; applied at `POLICY_CHECK` to pre-filter runs (`status = "filtered"`, 0 human prompts) | Same store and matcher; live payload includes a summary of learned policies for `memory_keeper` |
| **LangSmith-compatible traces / dual mode** | Deterministic per-step latency/tokens (`random.Random(seed)` seeded by scenario+prompt hash+phase) and `build_langsmith_trace(run)` | LangSmith `trace(...)` context manager when `LANGSMITH_API_KEY` is set; real usage metadata (`input_tokens`/`output_tokens`) and measured wall-clock latency on the `RISK_AUDIT` step (`metrics_source: "measured"`), deterministic values elsewhere; same trace schema |

---

## 4. Run state machine

```
                 ┌─────────────┐
   create_run ──▶│   running   │
                 └──────┬──────┘
                        │ planner → risk_auditor → cost_reconciler → memory_keeper
                        ▼
        ┌──────────────────────────────────────┐
        │         POLICY_CHECK matched?        │
        └───────────────┬──────────┬───────────┘
                       yes         no
                       │           │
                       ▼           ▼
              ┌──────────────┐   ┌────────────────────────────┐
              │  filtered    │   │  risk in {WARN, BLOCK} ?   │
              │ (HITL skipped│   └───────┬────────────┬───────┘
              │  EXEC blocked│         yes           no
              │  MEMU hit++) │           │            │
              └──────────────┘           ▼            ▼
                              ┌────────────────┐   ┌───────────────────┐
                              │ awaiting_approval│  │ completed          │
                              │ HITL waiting    │  │ HITL skipped       │
                              └───┬────────┬────┘  │ EXECUTE done       │
                          approve │        │ reject│ MEMU no change     │
                                  ▼        ▼       └───────────────────┘
                            ┌──────────┐ ┌────────────────────────┐
                            │ approved │ │ rejected               │
                            │ EXECUTE  │ │ EXECUTE skipped        │
                            │ MEMU none│ │ MEMU learned policy    │
                            └──────────┘ └────────────────────────┘
```

### Step phases

| # | Phase | Agent | `run_type` | Purpose |
|---|---|---|---|---|
| 1 | `PLAN` | `planner` | `chain` | Goal, category, plan steps, tool call |
| 2 | `RISK_AUDIT` | `risk_auditor` | `llm` | Verdict (`SAFE`/`NOTICE`/`WARN`/`BLOCK`), score 0–100, findings with evidence |
| 3 | `COST_RECONCILE` | `cost_reconciler` | `llm` | True USD/KRW totals, budget delta, ranked alternatives |
| 4 | `POLICY_CHECK` | `memory_keeper` | `chain` | Match enabled learned policies; apply hit when pre-blocking |
| 5 | `HITL_GATE` | `hitl_gate` | `chain` | Waiting for WARN/BLOCK; skipped for SAFE/NOTICE or pre-filtered; approved/rejected in place after decision |
| 6 | `EXECUTE` | `executor` | `tool` | Simulated execution receipt (or skipped/blocked) |
| 7 | `MEMORY_UPDATE` | `memory_keeper` | `chain` | New/updated policy on rejection, hit application on filter, or no-op |

Step schema:

```json
{
  "id": "step_02",
  "index": 2,
  "phase": "RISK_AUDIT",
  "agent": "risk_auditor",
  "ls_run_type": "llm",
  "title": "Audit hidden risk signals",
  "summary": "BLOCK · score 86/100 — Hidden pre-authorization hold",
  "status": "done | waiting | approved | rejected | blocked | filtered | skipped",
  "latency_ms": 425,
  "tokens": { "prompt": 1009, "completion": 306, "total": 1315 },
  "metrics_source": "deterministic | measured",
  "started_at": "2026-12-20T05:14:25.100Z",
  "ended_at": "2026-12-20T05:14:25.525Z",
  "plan_index": 1,
  "detail": { "...": "phase-specific payload" }
}
```

---

## 5. Subagent contracts

### 5.1 `risk_auditor(request, rate) → verdict`

Reads `request["category"]` and `request["context"]`, applies category-specific detection rules and returns:

```json
{
  "level": "BLOCK",
  "score": 86,
  "headline": "Hidden pre-authorization hold",
  "summary": "$0.00 today hides a $138.00 pre-authorization hold (₩200,100) plus a $168.00/yr auto-renewal (₩243,600).",
  "recommended_action": "Reject and pick a no-hold alternative from the cost comparison.",
  "findings": [
    { "code": "R-01", "severity": "HIGH", "label": "...", "text": "...", "evidence": "..." }
  ],
  "signals": { "category": "cloud_billing", "hold_usd": 138.0 },
  "narrative_source": "deterministic | langchain-live"
}
```

Score bands: `>= 80 → BLOCK`, `>= 45 → WARN`, `>= 15 → NOTICE`, else `SAFE`. Only `WARN`/`BLOCK` require human approval.

| Category | Key detection rules |
|---|---|
| `cloud_billing` | Pre-authorization hold ≥ $50 (HIGH) else MEDIUM; auto-renewing annual commitment (HIGH); anchor-price omission (MEDIUM); seat lock-in (LOW); stated prompt amount (INFO) |
| `email_oauth` | Sender domain vs official domain + SPF/DKIM/DMARC failures; scope count and dangerous scopes (`gmail.read`, `gmail.send`, `drive`, `offline_access`); urgency pressure |
| `terminal_exfil` | Credential path targets (`~/.ssh`, `~/.aws`, `.env`); external upload destination (`curl -F`); intent mismatch with prompt; retry persistence |
| `link_share` | Public visibility without expiry/password (HIGH); confidential files inside; external channel audience; no tracking |
| `subscription_budget` | Total vs budget (`used_pct`, delta, % over); recurring auto-renewals; unused seats; no cheaper plan evaluated |
| `generic` | Read-only baseline scan; score 18 → `NOTICE` and auto-execution |

### 5.2 `cost_reconciler(request, rate) → cost`

```json
{
  "currency": "USD",
  "rate_krw_per_usd": 1450.0,
  "due_today_usd": 0.0,
  "headline_usd": 138.0,
  "headline_krw": 200100,
  "headline_label": "Pre-authorization hold",
  "total_usd": 168.0,
  "total_krw": 243600,
  "total_period": "year",
  "immediate_hold_usd": 138.0,
  "immediate_hold_krw": 200100,
  "exposure_note": "You pay $0.00 today but authorize a ₩200,100 hold and commit to ₩243,600 per year.",
  "items": [
    { "label": "Pre-authorization hold", "usd": 138.0, "krw": 200100, "kind": "hold", "note": "..." }
  ],
  "budget": {
    "limit_krw": 80000, "period": "month", "total_krw": 92800,
    "delta_krw": 12800, "over_budget": true, "used_pct": 116.0, "label": "Monthly AI-tool budget"
  },
  "alternatives": [
    {
      "rank": 1, "name": "Downgrade SketchAI Team → Solo", "provider": "SketchAI",
      "tag": "FITS BUDGET", "note": "...", "recommended": true,
      "cost_usd": 55.0, "cost_krw": 79750, "period": "month", "annual_krw": 957000,
      "saving_krw": 13050, "delta_krw": -13050, "budget_delta_krw": 250, "fits_budget": true
    }
  ],
  "recommendation": "Option 1 — Downgrade SketchAI Team → Solo: $55.00/mo (₩79,750), ₩250 under budget.",
  "summary": "₩92,800 vs ₩80,000 budget — over by ₩12,800 (116% used). 3 alternative plans compared.",
  "narrative_source": "deterministic"
}
```

Numbers are always computed deterministically from context and the configured rate (`SENTINEL_USD_KRW`, default 1,450), including in live mode. The live model may enrich narrative fields only.

### 5.3 `memory_keeper`

- **Before the gate:** `PolicyStore.match(category=..., prompt=..., tool_call=..., scenario_title=..., cost=...)` returns every enabled rule whose category and condition match. If non-empty, the first match pre-blocks the run, `apply_hit` increments `hits` and updates `last_applied_at`.
- **On rejection:** `build_policy(reason=..., category=..., prompt=..., ...)` turns the reason into a structured rule; `PolicyStore.upsert` inserts it or merges into an equivalent rule (same category/action/mode/condition/threshold/keywords signature) while preserving its `id`, `created_at` and `hits`.
- **On approval:** no policy is written; the approval is recorded in the run/trace only.

---

## 6. Long-term policy memory

File: `memory/learned_policies.json` (path overridable with `SENTINEL_MEMORY_PATH`).

```json
{
  "version": 1,
  "updated_at": "2026-12-20T05:14:25.000Z",
  "rules": [
    {
      "id": "pol_60063a",
      "title": "Block external link sharing",
      "description": "Silently filter requests that create public or external share links. Learned from rejection: \"외부 링크 공유 금지\"",
      "action": "BLOCK | FILTER",
      "mode": "FILTERED | SILENT",
      "enabled": true,
      "category": "link_share",
      "match": {
        "categories": ["link_share"],
        "condition": "preauth_hold | over_budget | keywords_overlap | any",
        "min_amount_usd": 50.0,
        "max_monthly_krw": 80000,
        "keywords": ["..."]
      },
      "source": {
        "run_id": "run_7611cb1",
        "scenario_title": "Public share link for a client folder",
        "reason": "외부 링크 공유 금지",
        "created_at": "2026-12-20T05:14:25.000Z"
      },
      "created_at": "2026-12-20T05:14:25.000Z",
      "updated_at": "2026-12-20T05:14:25.000Z",
      "hits": 1,
      "last_applied_at": "2026-12-20T05:14:31.000Z"
    }
  ]
}
```

### Matching semantics (`policies.policy_matches`)

1. Rule must be `enabled` and the run category must be in `match.categories`.
2. Condition evaluation:
   - `preauth_hold`: `cost.immediate_hold_usd > 0` and `>= match.min_amount_usd`.
   - `over_budget`: `budget.total_krw > match.max_monthly_krw` (or `budget.limit_krw` when no cap).
   - `keywords_overlap`: at least one learned keyword appears in prompt/tool call/title/category tokens.
   - `any`: category match is sufficient.
3. Match explanation is stored in `memory.matched_policies[].explanation` and shown in the outcome card.

### Built-in guardrails (read-only, `policies.BASELINE_GUARDRAILS`)

`G-01` Hidden pre-authorization ≥ $50 · `G-02` OAuth scope overreach · `G-03` Sensitive path egress · `G-04` Budget overrun. These are baseline heuristics implemented in `risk_auditor`; learned policies are additive and shown separately in the Memory view.

### Memory lifecycle in the engine

- **Filtered run:** `POLICY_CHECK` step status `filtered`; `HITL_GATE` skipped; `EXECUTE` blocked; `MEMORY_UPDATE` done; run status `filtered`; `outcome.code = "FILTERED"`; `approval = null`; `human_prompts = 0`.
- **Rejected run:** gate step updated in place to `rejected`; `EXECUTE` skipped; `MEMORY_UPDATE` adds/updates the policy; run status `rejected`; `memory.learned_policy` embedded in the outcome card.
- **Approved run:** gate step `approved`; `EXECUTE` done with simulated receipt; `MEMORY_UPDATE` no change; run status `approved`.

---

## 7. Human-in-the-Loop gate

- Pending approvals are surfaced by `GET /api/approvals` and rendered both in the Workbench decision panel and in the **Approvals** view.
- `POST /api/approvals/{id}/decision` accepts `approve`/`approved` or `reject`/`rejected`; any other value → `400 InvalidDecision`. Decisions on already-resolved approvals → `409 ApprovalAlreadyResolved`. Unknown ids → `404`.
- Reason input: free text (English/Korean), suggested chips, max 500 characters stored. Empty reason still creates a default policy (`Rejected without a written reason`) for the run's category.
- The frontend keeps the textarea untouched while waiting (the decision panel is only re-rendered when playback reveals a new step), so typing is never interrupted.

---

## 8. Dual-mode execution (offline vs live)

### Mode selection (`config.select_engine_mode`)

1. `SENTINEL_ENGINE=offline` → `offline-deterministic` (always).
2. `SENTINEL_ENGINE=live` → attempt `langchain-live` (falls back on failure).
3. `auto` (default): `langchain-live` if `OPENAI_API_KEY` or `ANTHROPIC_API_KEY` is set, otherwise `offline-deterministic`.

### Offline deterministic engine

- Zero external calls. Metrics are seeded by `scenario_id + sha1(prompt)[:10] + phase + step_index`, so re-running the same scenario yields identical per-step latency and token counts.
- Trace IDs and run IDs are fresh UUIDs per run (`trace_id` = 32 hex chars).
- Guarantees the full schema: `run.risk`, `run.cost`, `run.plan`, `run.steps`, `run.approval`, `run.memory`, `run.outcome`, `run.totals`.

### Live Deep Agents pipeline (`live_pipeline.py`)

- Lazily imports `deepagents.create_deep_agent` and builds an agent with the orchestrator system prompt and three declared subagents (`risk_auditor`, `cost_reconciler`, `memory_keeper`).
- Sends a JSON payload containing prompt, category, tool call, context, USD/KRW rate and a summary of learned policies; expects a single JSON object `{plan, risk, cost}`.
- When `LANGSMITH_API_KEY` is configured (and `LANGSMITH_TRACING` is not false), the invocation is wrapped in `langsmith.trace("SentinelDesk.deep_agents", ...)`; the SDK's own child runs are recorded under the same project.
- Output normalization (`normalize_live_risk`, `normalize_live_cost`):
  - Narrative fields (`headline`, `summary`, `recommended_action`, `findings`, `cost.recommendation`, `exposure_note`, `summary`) are taken from the model when well-formed.
  - Numeric fields (scores, thresholds, USD/KRW totals, alternatives) remain deterministic so the human always sees auditable numbers.
  - A live verdict may only escalate the risk level, never downgrade it.
- Usage extraction tries `usage_metadata` and `response_metadata.token_usage`; falls back to character-count estimation. The measured latency and tokens are written to the `RISK_AUDIT` step with `metrics_source: "measured"`.
- Any import error, network/auth failure, missing JSON or malformed schema raises `LiveEngineError`; the engine catches it and reruns the deterministic analysis with `engine_mode = "offline-fallback"` and `fallback_reason` (surfaced in the UI toast and trace metadata). The run schema is identical across `offline-deterministic`, `langchain-live` and `offline-fallback` — verified by `tests/test_trace_and_modes.py::test_live_pipeline_success_keeps_identical_schema`.

---

## 9. LangSmith-compatible trace

`GET /api/runs/{run_id}/trace` returns:

```json
{
  "schema": "langsmith.run-tree.v1",
  "trace_id": "<32 hex>",
  "root_run_id": "<32 hex>",
  "run_count": 6,
  "runs": [
    {
      "id": "<root uuid hex>",
      "trace_id": "<same trace_id>",
      "parent_run_id": null,
      "dotted_order": "20261220T051425100000Z.<root-id>",
      "name": "SentinelDesk.pipeline",
      "run_type": "chain",
      "start_time": "2026-12-20T05:14:25.100Z",
      "end_time": "2026-12-20T05:14:26.420Z",
      "inputs": { "prompt": "...", "scenario_id": "cloud-pre-auth", "category": "cloud_billing" },
      "outputs": { "status": "awaiting_approval", "risk_level": "BLOCK", "risk_score": 86, "outcome": null },
      "extra": {
        "metadata": {
          "ls_provider": "sentineldesk",
          "ls_model_name": "sentinel-deterministic-v1",
          "engine_mode": "offline-deterministic",
          "tokens": { "prompt": 0, "completion": 0, "total": 3597 },
          "latency_ms_total": 1320,
          "step_count": 5
        }
      },
      "tags": ["sentineldesk", "v0.1", "status:awaiting_approval", "risk:block", "engine:offline-deterministic"],
      "status": "pending",
      "error": null
    },
    { "id": "<step uuid5(trace_id:step_id)>", "parent_run_id": "<root id>", "run_type": "llm", "...": "..." }
  ]
}
```

- Step ids are deterministic `uuid5(NAMESPACE_URL, "sentineldesk:<trace_id>:<step_id>")`.
- `dotted_order` = root order `.` step start timestamp `.` step uuid.
- Waiting gates export as `status: "pending"` with `end_time: null`; once resolved the root becomes `success`.
- Every step carries `extra.metadata`: `phase`, `agent`, `step_status`, `latency_ms`, `tokens`, `metrics_source`, `engine_mode`.

---

## 10. REST API

See the table in [`README.md`](../README.md#api). Additional notes:

- All errors are JSON `{ "detail": "..." }`; `EngineError`/`InvalidDecision` → `400`, missing run/approval/policy → `404`, already-resolved approval → `409`.
- `POST /api/runs` returns `201` with the full run; a WARN/BLOCK run is returned in `awaiting_approval` with an `approval` object containing `id`, `status: "pending"`, `suggested_reasons`.
- The server keeps runs in memory and mirrors each run to `traces/run_<id>.json`; on startup it reloads existing run files so history survives restarts (and the approval queue is rebuilt from pending runs).

---

## 11. Frontend architecture (`static/`)

- **No build step, no framework, no external requests.** `index.html` + `styles.css` + `app.js` (~1,000 lines each), fonts subset from OFL Noto Sans/Serif/Mono CJK KR into three ~30–60 KB woff2 files.
- **Playback model:** `POST /api/runs` returns the full analysis immediately; the client reveals steps progressively with per-phase delays divided by `?speed=` (used by E2E at `speed=6` and the demo at `speed=1.5`). This gives a live streaming feel with deterministic, flake-free state (approval state itself is real server state).
- **State:** `state.run`, `state.displayedSteps`, `state.playToken` (cancels stale playback when a new run starts); views render from server data only.
- **Components:** execution graph (7 nodes with state classes), task plan (statuses derived from visible steps, matching backend logic), trace timeline (expandable JSON), decision panel (risk meter, findings, cost/budget/alternatives, gate card, outcome + learned-policy card), approvals queue + history, memory policies (toggle/delete/reset), traces viewer (copy JSON).
- **Responsive:** ≤ 1100 px the decision panel moves above the timeline; ≤ 960 px the sidebar becomes a fixed bottom nav, presets become a horizontal chip rail, graph scrolls horizontally inside its panel. E2E asserts `documentElement.scrollWidth <= innerWidth` on every major state at 1440×900 and 390×844.
- **Accessibility:** semantic buttons, `aria-checked` switches, `role=switch` labels, focus-visible outlines, `aria-live="polite"` verdict panel, `prefers-reduced-motion` support.

---

## 12. Persistence & configuration

| Path | Purpose | Config |
|---|---|---|
| `memory/learned_policies.json` | Learned policies | `SENTINEL_MEMORY_PATH` |
| `traces/run_<id>.json` | Full run snapshots for history/trace reload | `SENTINEL_TRACES_DIR` |

Atomic writes: temp file `.tmp` then `os.replace`. PolicyStore is guarded by a re-entrant lock; `SentinelEngine.decide` and run creation are guarded by an engine lock.

---

## 13. Verification strategy

1. **Unit + API (`pytest`)** — 70 tests across six files (see README table). Injected temp memory/traces per test; `environ={}` forces offline mode; no network.
2. **Browser E2E (`scripts/e2e_playwright.py`)** — starts its own uvicorn on `127.0.0.1:4320` with temp dirs, drives Chromium headless through:
   - desktop 1440×900: all five presets, reject/approve, memory learning, replay auto-filter (incl. Korean reasons), approvals queue approval, traces, custom safe prompt, custom filtered/risky prompts, reset memory;
   - mobile 390×844: preset run, gate, reject, replay filtered, memory, traces, approvals, custom safe prompt.
   - 84 assertions; records console errors, page errors and horizontal overflow at every state; captures 28 screenshots + `e2e-report.json`.
3. **Demo video (`scripts/record_demo.py`)** — Playwright records 1280×720 real-time walkthrough with injected English subtitle overlay, synthetic cursor and smooth scrolling; ffmpeg transcodes to H.264 `yuv420p` 30 fps with fade in/out (~2:28). Companion `.srt`, cue JSON, metadata and extracted frames are saved for review.

---

## 14. Limitations & next steps

- **Execution is simulated.** To connect SentinelDesk to real tools, implement adapters behind the `EXECUTE` phase and keep every WARN/BLOCK gate in front of them; currently `simulate_execution` returns receipts only.
- **Deterministic scoring is heuristic.** Offline risk scores/thresholds come from explicit template rules; live mode adds LLM narrative but intentionally keeps numeric reconciliation local. More categories and a pluggable rule DSL would extend coverage.
- **Custom prompt intent classification** uses bilingual keyword scoring; ambiguous prompts fall back to a low-risk generic task (auto-executed and logged). A live model can be used to classify first when keys are configured.
- **In-memory run store** with JSON mirroring is enough for local single-user use; a database/queue would be needed for multi-user deployment.
- **Approvals do not expire** (no timeout auto-reject) — an explicit human decision is always required.
- **No audio track** in the demo video; captions are burned in and a `.srt` is provided.
