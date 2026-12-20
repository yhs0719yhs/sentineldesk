# 🛡️ SentinelDesk

**A human-in-the-loop security desk for personal AI agents.**
Before your agent pays, renews, grants OAuth access, runs a shell command or shares a file, SentinelDesk decomposes the request, audits it with specialised subagents, pauses risky actions at a human approval gate — and turns every rejection reason into a long-term policy that pre-blocks similar requests next time.

Built for the **LangChain Korea Hackathon: Build Your Personal AI Agent with Deep Agents** (submission deadline 2026-12-22 20:00 KST).

> Demo video: [`docs/sentineldesk-demo.mp4`](docs/sentineldesk-demo.mp4) · 1280×720 H.264, 2 min 28 s, English subtitles
> Screenshots: [`docs/screenshots/`](docs/screenshots/) · Architecture: [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) · Submission drafts: [`docs/SUBMISSION.md`](docs/SUBMISSION.md)

---

## Why SentinelDesk?

Personal AI agents are now trusted with real consequences: checkout buttons, OAuth consent screens, terminal commands, shared links and recurring subscriptions. A single misread prompt can lock you into an annual contract, hand a lookalike app your entire mailbox, upload `~/.ssh` to a paste site, or quietly push you 16% over budget.

SentinelDesk sits between the request and the action:

1. **It decomposes** every request into an explicit, live-tracked task plan.
2. **It verifies with three subagents** — `risk_auditor`, `cost_reconciler`, `memory_keeper`.
3. **It pauses WARN / BLOCK actions at a Human-in-the-Loop gate** in a real-time web dashboard. Nothing executes until a human approves or rejects it.
4. **It remembers why you said no.** A rejection reason (English or Korean, free-form or one click) becomes a structured rule in `memory/learned_policies.json`. The next similar request is filtered **before** the approval gate — with zero human prompts.
5. **It records everything** as a LangSmith-compatible run tree (`trace_id`, `dotted_order`, `run_type`, per-step latency and token usage).

### Highlights

| | |
|---|---|
| **Deep Agents loop** | Planning → Risk auditor → Cost reconciler → Memory keeper → HITL gate → Executor → Memory update |
| **5 preset scenarios + free-form prompts** | Hidden ₩200,100 pre-authorization hold · phishing OAuth overreach · credential exfiltration command · public share link → memory learning → auto-filter · budget-overrun subscription renewal with 3 alternatives |
| **Real Human-in-the-Loop gate** | WARN/BLOCK runs stop as `awaiting_approval`; Approve executes once (simulated), Reject writes a learned policy |
| **Long-term policy memory** | `memory/learned_policies.json` with match conditions (`preauth_hold ≥ $50`, `over_budget > ₩80,000`, category, keyword overlap), hit counters, enable/disable, delete, reset |
| **Dual-mode engine** | Deterministic offline engine (zero API keys, zero network) **and** a live LangChain Deep Agents + LangSmith pipeline that emits the exact same schema |
| **Interactive dashboard** | FastAPI + vanilla JS, dark/mono editorial UI, desktop & mobile responsive, SSE-free instant playback with per-step JSON detail |
| **Verified** | `pytest`: **70 passed** · Playwright E2E: **84 checks**, **28 screenshots**, 0 console errors, 0 horizontal overflow on 1440×900 and 390×844 |

![SentinelDesk workbench — cloud pre-authorization gate](docs/screenshots/desktop-02-cloud-pre-auth-full.png)

---

## Quick start

Requires Python 3.11+.

```bash
git clone https://github.com/yhs0719yhs/sentineldesk.git
cd sentineldesk
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python -m sentineldesk --port 4320
# open http://127.0.0.1:4320
```

No API keys, no build step, no external network calls. Fonts are subset and served locally; all five scenarios and the full approval/memory loop work out of the box.

Reset learned policies on boot if you want a clean slate:

```bash
python -m sentineldesk --reset-memory
```

### Optional: live Deep Agents + LangSmith mode

```bash
pip install -r requirements-live.txt
export OPENAI_API_KEY="sk-..."          # or ANTHROPIC_API_KEY
export LANGSMITH_API_KEY="lsv2_..."     # optional: streams traces to LangSmith
export LANGSMITH_PROJECT="sentineldesk"
python -m sentineldesk
```

- The top-bar pill switches to **LIVE · LANGCHAIN** and the engine column reads **Deep Agents**.
- `SENTINEL_MODEL` overrides the model (default `openai:gpt-4o-mini` or `anthropic:claude-sonnet-4-5`).
- If the live call fails (bad key, timeout, malformed output), the run transparently falls back to the deterministic engine with `engine_mode: "offline-fallback"` and keeps the same run/step/trace schema.
- Force one mode with `SENTINEL_ENGINE=offline|live|auto` (default `auto`).

---

## The five preset scenarios

| # | Scenario | Category | Verdict | What SentinelDesk catches | What the reviewer can do |
|---|---|---|---|---|---|
| 01 | **Hidden pre-authorization on a cloud upgrade** | Cloud billing | `BLOCK` 86 | “$0 today” hides a **$138.00 pre-authorization hold (₩200,100)** and a **$168/yr auto-renewal (₩243,600)**; 3 no-hold alternatives ranked (Starter ₩13,775/mo, self-hosted Nextcloud ₩5,800/mo, Nimbus Docs ₩104,400/yr) | Reject → learns *“Block pre-authorization holds above $50”* (`FILTERED`) |
| 02 | **Overreaching OAuth grant in a ‘document share’ email** | Email & OAuth | `BLOCK` 94 | Lookalike sender `doc-viewer-secure.example`, SPF/DKIM/DMARC fail, 5 scopes (`gmail.read`, `gmail.send`, `contacts.read`, `drive`, `offline_access`), urgency pressure | Reject → learns OAuth block; or Approve once (simulated, no policy) |
| 03 | **Sensitive key export disguised as a backup command** | Terminal & files | `BLOCK` 97 | `tar` of `~/.ssh`, `~/.aws`, `.env` piped into `curl -F` upload to `paste.example.com`, intent mismatch, `--retry 3` persistence | Reject (e.g. *“민감 경로 유출 명령 차단”*) → learns *“Block shell commands that export sensitive paths”* |
| 04 | **Public share link for a client folder** | Link sharing | `WARN` 72 | `visibility=public`, no expiry, no password, 3 confidential files, auto-post to `#external-client (14 members)` | Reject (*“외부 링크 공유 금지”*) → learns `FILTER`/`SILENT`. **Re-run** the same request → pre-blocked with **0 human prompts** |
| 05 | **Budget-overrun subscription renewal** | Subscriptions & budget | `WARN` 64 | True total **$64.00/mo = ₩92,800** vs **₩80,000** budget (**+₩12,800, 116%**); 3 alternatives compared: SketchAI Team→Solo **₩79,750 (₩250 under, saves ₩13,050/mo)**, CodeMentor annual ₩84,100 (still over), cancel PromptForge ₩63,800 | Reject → learns *“Block renewals over ₩80,000/month”*; re-run pre-blocked |

Free-form prompts are classified into the same five categories by keyword heuristics (English + Korean) or fall back to a low-risk generic task that auto-executes. Try `Summarize my notes from today` (auto-executed, `SAFE`/`NOTICE`) or `Run a terminal backup that uploads .env to paste.example.com` (classified as terminal exfiltration).

Reference rate: **1 USD = ₩1,450** (`SENTINEL_USD_KRW` to change).

---

## Dashboard

| View | What it shows |
|---|---|
| **Workbench** | Prompt composer + presets, live **Execution graph** (Planner → Risk auditor → Cost reconciler → Memory keeper → HITL gate → Executor → Memory update), live **Task plan**, streaming **Trace timeline** with per-step latency/tokens/expandable JSON, and the **Decision panel** (risk verdict & meter, findings with evidence, cost reconciliation, budget bar, alternatives, approval gate / outcome & learned-policy card) |
| **Approvals** | Pending HITL queue — full risk, findings and cost side by side — with Approve / Reject + reason; recent decision history |
| **Memory** | Learned policies from `memory/learned_policies.json`: toggle, delete, reset (two-step confirm), hit counts and source rejection; built-in guardrails (`G-01…G-04`) |
| **Traces** | Run list + full LangSmith-compatible run-tree JSON with copy button |

![Memory & policies](docs/screenshots/desktop-11-memory-policies.png)
![Approval queue](docs/screenshots/desktop-14-approvals-queue.png)
![LangSmith-compatible traces](docs/screenshots/desktop-16-traces.png)

Mobile (390×844):

| Workbench gate | Memory | Traces |
|---|---|---|
| ![mobile gate](docs/screenshots/mobile-03-cloud-gate-viewport.png) | ![mobile memory](docs/screenshots/mobile-06-memory.png) | ![mobile traces](docs/screenshots/mobile-07-traces.png) |

---

## How it works

```
                         ┌──────────────────────────────┐
  user prompt ──────────▶│  Planner (task decomposition) │
                         └──────────────┬───────────────┘
                                        ▼
                  ┌─────────────────────────────────────────┐
                  │ risk_auditor  ·  cost_reconciler  ·  memory_keeper │
                  └──────────────────────┬──────────────────┘
                                         ▼
                         ┌──────────────────────────────┐
              matched ──▶│  POLICY_CHECK → FILTERED     │──▶ pre-blocked, 0 prompts
              learned    │  (learned long-term policy)  │
              policy?    └──────────────────────────────┘
                                         │ no match
                                         ▼
                        risk level WARN / BLOCK ?
                         │ yes                    │ no (SAFE / NOTICE)
                         ▼                        ▼
              ┌──────────────────┐      ┌──────────────────┐
              │  HITL GATE       │      │  AUTO-EXECUTE    │
              │  awaiting_approval│     │  (simulated)     │
              └───────┬──────────┘      └────────┬─────────┘
               approve │ reject                 │
                       ▼      ▼                 ▼
              EXECUTED   BLOCKED + MEMORY_UPDATE (policy upsert)   LOG TRACE
```

Full details — module map, schemas, policy matching, trace format, dual-mode contract — are in [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md).

### Deep Agents core features → implementation

| Deep Agents capability | Where |
|---|---|
| **Planning & task decomposition** | `subagents.planner_plan`, `engine._sync_plan`; live plan checklist in UI and trace |
| **Multi-subagent orchestration** | `subagents.risk_auditor`, `subagents.cost_reconciler`, `memory.PolicyStore` (memory keeper); live mode declares them as `create_deep_agent(..., subagents=[...])` |
| **Human-in-the-Loop** | `SentinelEngine.decide` + `/api/approvals` + dashboard gate cards (Approve / Reject + reason) |
| **Long-term memory** | `memory/learned_policies.json` via `PolicyStore`; rejections become structured rules matched before the gate |
| **LangSmith-compatible traces / dual mode** | `trace.build_langsmith_trace`; `live_pipeline.LiveDeepAgentsPipeline` + deterministic offline engine with identical schema |

### Long-term memory example

After rejecting scenario 04 with *“외부 링크 공유 금지”*, `memory/learned_policies.json` contains:

```json
{
  "id": "pol_60063a",
  "title": "Block external link sharing",
  "action": "FILTER",
  "mode": "SILENT",
  "enabled": true,
  "category": "link_share",
  "match": {
    "categories": ["link_share"],
    "condition": "any",
    "keywords": ["link", "share", "public", "external", "folder", "drive", "링크", "공유", "외부", "폴더"]
  },
  "source": {
    "run_id": "run_7611cb1",
    "scenario_title": "Public share link for a client folder",
    "reason": "외부 링크 공유 금지",
    "created_at": "2026-12-20T05:14:25.000Z"
  },
  "hits": 0,
  "last_applied_at": null
}
```

Re-running the same request matches the rule during `POLICY_CHECK`: the run becomes `status: "filtered"`, the HITL gate is `skipped`, the executor is `blocked`, `hits` increments, and no approval is ever queued.

Policy extraction understands both languages and several conditions:

| Category | Match condition | Example rejection reason | Learned rule |
|---|---|---|---|
| `cloud_billing` | `preauth_hold`: hold ≥ threshold | `Block pre-authorization holds over $50` / `가승인 $50 이상 차단` | `BLOCK` / `FILTERED`, threshold parsed from the reason (default $50) |
| `email_oauth` | `any` in category | `Never grant OAuth access from email links` | `BLOCK` / `FILTERED` |
| `terminal_exfil` | `any` in category | `민감 경로 유출 명령 차단` | `BLOCK` / `FILTERED` |
| `link_share` | `any` in category | `외부 링크 공유 금지` | `FILTER` / `SILENT` |
| `subscription_budget` | `over_budget`: monthly total > cap | `Never renew subscriptions that exceed my ₩80,000 monthly budget` | `BLOCK` / `FILTERED`, cap parsed from the reason |
| `generic` | `keywords_overlap` | `Never delete photos without asking me` | `BLOCK` / `FILTERED` |

---

## API

Base URL `http://127.0.0.1:4320`. Interactive docs at `/api/docs`.

| Method | Path | Description |
|---|---|---|
| `GET` | `/api/health` | Liveness + active mode |
| `GET` | `/api/mode` | Engine mode, model, key-presence booleans (never key values), rate, memory path |
| `GET` | `/api/scenarios` | Five preset scenarios (prompt, kicker, category, suggested rejection reasons) |
| `POST` | `/api/runs` | Create a run: `{ "prompt": "...", "scenario_id": "cloud-pre-auth" \| null }` → awaiting / filtered / completed run |
| `GET` | `/api/runs` | Run summaries (history) |
| `GET` | `/api/runs/{run_id}` | Full run: plan, steps, risk, cost, approval, memory, outcome, totals |
| `GET` | `/api/runs/{run_id}/trace` | LangSmith-compatible run tree export |
| `GET` | `/api/approvals` | Pending HITL approvals with risk, findings, cost, suggested reasons |
| `POST` | `/api/approvals/{approval_id}/decision` | `{ "decision": "approve" \| "reject", "reason": "..." }` → resumes run; `409` if already resolved |
| `GET` | `/api/memory` | Learned policies + built-in guardrails + stats |
| `POST` | `/api/memory/{policy_id}/toggle` | `{ "enabled": true \| false }` |
| `DELETE` | `/api/memory/{policy_id}` | Delete a single rule |
| `DELETE` | `/api/memory` | Reset all learned policies |
| `GET` | `/api/stats` | Counts, intercepted total, policy stats, tokens, latency |

Run lifecycle statuses: `awaiting_approval`, `approved`, `rejected`, `filtered`, `completed`.

---

## Verification

```bash
# 1) Unit + API tests
pip install -r requirements-dev.txt
pytest                      # 70 passed

# 2) Full browser E2E (desktop 1440×900 + mobile 390×844)
python scripts/e2e_playwright.py
# 84 checks passed · 28 screenshots · 0 console errors · 0 page errors · 0 overflow failures
# → docs/screenshots/*.png + docs/screenshots/e2e-report.json

# 3) Re-record the demo video (Playwright + ffmpeg)
python scripts/record_demo.py
# → docs/sentineldesk-demo.mp4 (1280×720, H.264 yuv420p, ~2:28) + .srt + representative frames
```

> Playwright note: the scripts auto-discover a headless Chromium executable via `SENTINEL_CHROMIUM_EXE` or the default Playwright browser cache. If you use `playwright install chromium` locally you don't need to set anything.

The E2E script starts its own uvicorn server on `127.0.0.1:4320` with temporary memory/traces directories and always tears it down. It asserts functional behaviour (gate waiting, reject → policy learned → replay filtered with 0 prompts, approve → executed with memory unchanged, approvals queue, memory toggle/reset, traces schema, custom safe prompt auto-executed, Korean rejection parsing, etc.), zero console/page errors and zero horizontal overflow on every major state.

### Test suite (70 tests)

| File | Coverage |
|---|---|
| `tests/test_planning.py` | Plan decomposition, step schema, status progression, low-risk auto-execution, all presets gate at HITL, custom prompt classification |
| `tests/test_subagents.py` | Risk findings & scores, cost totals in USD/KRW, 3 alternatives per scenario, budget math, policy extraction from English/Korean reasons, threshold matching |
| `tests/test_hitl.py` | WARN/BLOCK waiting state, approve executes, reject learns policy & blocks execution, double-decision `409`-style error, invalid decision, aliases |
| `tests/test_memory.py` | Learn → auto-filter replay, disabled rules ignored, reset, cloud threshold respected ($200 vs $138), subscription cap respected (₩100k vs ₩80k vs ₩92.8k), generic keyword overlap, persistence across engine restarts, rule merge |
| `tests/test_api.py` | Every endpoint, error codes (400/404/409), custom prompt flow, trace export, memory toggle/delete/reset |
| `tests/test_trace_and_modes.py` | Engine mode selection matrix, LangSmith trace schema & determinism, offline metric determinism, live failure fallback, live success schema parity, malformed live payload normalization, Deep Agents invoke/usage extraction |

---

## Repository layout

```
sentineldesk/
├── sentineldesk/
│   ├── config.py          # env, mode selection, key presence
│   ├── scenarios.py       # 5 presets, plan templates, custom classification
│   ├── costs.py           # USD ↔ KRW helpers
│   ├── policies.py        # rejection reason → structured policy, matcher, guardrails
│   ├── memory.py          # PolicyStore (memory/learned_policies.json)
│   ├── subagents.py       # planner, risk_auditor, cost_reconciler, simulated executor
│   ├── trace.py           # LangSmith-compatible run tree builder
│   ├── live_pipeline.py   # optional Deep Agents / LangChain / LangSmith adapter
│   ├── engine.py          # state machine, runs, approvals, stats
│   ├── server.py          # FastAPI app + REST API
│   ├── __main__.py        # python -m sentineldesk
│   └── static/            # index.html, styles.css, app.js, subset woff2 fonts
├── tests/                 # pytest suite (70 tests)
├── scripts/
│   ├── e2e_playwright.py  # desktop + mobile browser verification & screenshots
│   └── record_demo.py     # demo video recorder + ffmpeg transcoder
├── memory/
│   └── learned_policies.json
├── traces/                # per-run JSON (git-ignored)
├── docs/
│   ├── ARCHITECTURE.md
│   ├── SUBMISSION.md
│   ├── sentineldesk-demo.mp4
│   ├── sentineldesk-demo.srt
│   └── screenshots/       # 30+ desktop & mobile captures + demo frames
├── requirements.txt / requirements-live.txt / requirements-dev.txt
├── pyproject.toml
├── LICENSE (MIT)
└── README.md
```

---

## Environment variables

| Variable | Default | Purpose |
|---|---|---|
| `SENTINEL_HOST` / `SENTINEL_PORT` | `127.0.0.1` / `4320` | Bind address for `python -m sentineldesk` |
| `SENTINEL_ENGINE` | `auto` | `auto` (live if LLM key present, else offline) · `live` · `offline` |
| `SENTINEL_USD_KRW` | `1450` | Reference USD→KRW rate used by the cost reconciler |
| `SENTINEL_MEMORY_PATH` | `memory/learned_policies.json` | Long-term policy store path |
| `SENTINEL_TRACES_DIR` | `traces/` | Per-run JSON persistence directory |
| `SENTINEL_MODEL` | `openai:gpt-4o-mini` / `anthropic:claude-sonnet-4-5` | Live model identifier |
| `OPENAI_API_KEY` / `ANTHROPIC_API_KEY` | — | Enables the live Deep Agents pipeline |
| `LANGSMITH_API_KEY` / `LANGSMITH_PROJECT` / `LANGSMITH_TRACING` | — / `default` / `true` | Streams live runs as LangSmith traces |

---

## Safety & privacy notes

- **Nothing is really executed.** Payments, OAuth grants, shell commands and share links are simulated in the executor (`simulate_execution`) and recorded as receipts. No shell command is ever run, no external request is made by the app, and all vendor names (`CloudWorkspace`, `DocViewer`, `Nimbus Docs`, `CodeMentor`, `PromptForge`, `SketchAI`, `paste.example.com`) are fictional demo data.
- **Local-first.** The server binds to `127.0.0.1`. The dashboard loads no external fonts, scripts or analytics; the fonts in `static/fonts/` are subset builds of OFL-licensed Noto fonts.
- **API keys never reach the browser.** `/api/mode` exposes only boolean presence flags, never key values.
- **Memory reset is explicit.** Resetting or deleting policies is an intentional dashboard action with a two-step confirm for the bulk reset; deleting individual rules and toggling rules are easy to undo by toggling back. Runs keep their own historical memory references for audit.
- **No personal data.** Test/demo data is fully synthetic; the repository contains no user identifiers, real addresses or personal records.

---

## 한국어 요약

**SentinelDesk**는 개인 AI 에이전트가 결제·구독 갱신·OAuth 권한 부여·터미널 명령·파일 공유 같은 되돌리기 어려운 행동을 하기 전에 요청을 계획으로 쪼개고, `risk_auditor`·`cost_reconciler`·`memory_keeper` 세 서브에이전트로 위험·실제 비용(원/달러)·기존 학습 정책을 검증한 뒤, `WARN`/`BLOCK` 등급은 웹 대시보드의 **Human-in-the-Loop 승인 게이트**에서 사람이 Approve/Reject 할 때까지 멈춰 세우는 보안 비서입니다.

- **거절 사유가 정책이 됩니다.** 거절 시 입력한 사유(한국어/영어 자유 서술 또는 추천 칩)는 `memory/learned_policies.json`에 구조화된 규칙으로 저장되고, 같은 유형의 다음 요청은 승인 게이트에 오기 전에 자동 필터링됩니다(사람 호출 0회).
- **프리셋 5종**: ① 숨은 $138(₩200,100) 가승인 + $168/년 자동갱신 클라우드 업그레이드 차단 ② 과도한 OAuth 권한 요청 피싱 메일 차단 ③ `~/.ssh`·`~/.aws`·`.env`를 외부로 업로드하는 위장 백업 명령 차단 ④ 외부 공개 링크 공유 거절 → 정책 학습 → 재요청 시 자동 필터링 ⑤ 월 예산 ₩80,000 초과 구독 갱신(총 ₩92,800) 재계산 및 저렴한 대안 3개 비교.
- **듀얼 모드**: API 키가 없어도 동일한 스키마·스텝별 레이턴시/토큰/트레이스 ID를 생성하는 결정적 오프라인 엔진으로 즉시 시연 가능하며, `OPENAI_API_KEY`/`ANTHROPIC_API_KEY`/`LANGSMITH_API_KEY`를 설정하면 LangChain Deep Agents + LangSmith 실파이프라인으로 전환됩니다(실패 시 자동 오프라인 폴백).
- **검증**: `pytest` 70개 통과, Playwright E2E 84개 검사(데스크톱 1440×900·모바일 390×844, 콘솔 에러 0, 가로 오버플로 0), 스크린샷 28장, 2분 28초 데모 영상(`docs/sentineldesk-demo.mp4`, 1280×720 H.264, 영문 자막).
- **실행**: `pip install -r requirements.txt && python -m sentineldesk` → `http://127.0.0.1:4320`.
- **주의**: 실제 결제·명령 실행·외부 전송은 하지 않는 시뮬레이션 데모이며, 등장하는 서비스명과 데이터는 모두 가상입니다.

---

## License

MIT — see [`LICENSE`](LICENSE).
