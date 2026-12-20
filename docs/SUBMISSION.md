# SentinelDesk — Submission (AIFactory · Luma)

> Event: **LangChain Korea Hackathon: Build Your Personal AI Agent with Deep Agents**
> Deadline: **2026-12-22 20:00 KST** · Repository: `https://github.com/yhs0719yhs/sentineldesk`
> Ready-to-submit English and Korean descriptions for the AIFactory and Luma forms.

---

## 1. Quick fields (copy-paste)

| Field | English | 한국어 |
|---|---|---|
| **Project name** | SentinelDesk | SentinelDesk (센티널데스크) |
| **Tagline (≤ 120 chars)** | A human-in-the-loop security desk that verifies risky agent actions and learns from every rejection. | 위험한 에이전트 행동을 검증하고 거절 사유를 정책으로 학습하는 Human-in-the-Loop 보안 데스크 |
| **One-liner** | Intercept. Verify. Then decide. | 가로채고, 검증하고, 그리고 결정합니다. |
| **Category / track** | Deep Agents · Personal AI Agent · Safety & Human-in-the-Loop | Deep Agents · 개인 AI 에이전트 · 안전/HITL |
| **Tech tags** | Python, FastAPI, LangChain, Deep Agents, LangSmith, Playwright, Vanilla JS | Python, FastAPI, LangChain, Deep Agents, LangSmith, Playwright, Vanilla JS |
| **Demo video (local path)** | `docs/sentineldesk-demo.mp4` (1280×720, H.264, 2:28, English subtitles) | 동일 |
| **Demo video URL** | `https://github.com/yhs0719yhs/sentineldesk/blob/main/docs/sentineldesk-demo.mp4` | 동일 |
| **GitHub repository** | `https://github.com/yhs0719yhs/sentineldesk` | 동일 |
| **Live demo** | Local run — `pip install -r requirements.txt && python -m sentineldesk` → `http://127.0.0.1:4320` (no deployment or API keys required) | 로컬 실행 — `pip install -r requirements.txt && python -m sentineldesk` → `http://127.0.0.1:4320` (별도 배포·API 키 불필요) |

---

## 2. English submission

### 2.1 Short description (≈ 260 characters)

SentinelDesk is a human-in-the-loop security desk for personal AI agents. Before an agent pays, renews, grants OAuth access, runs a shell command or shares a file, SentinelDesk audits the request with Deep Agents subagents, pauses risky actions for human approval, and turns rejection reasons into long-term policies that pre-block similar requests next time.

### 2.2 Full description

Personal AI agents are now trusted with actions that are hard to undo: checkout buttons, OAuth consent screens, terminal commands, public share links and recurring subscriptions. A single misread prompt can lock you into an annual contract, hand a lookalike app your entire mailbox, upload `~/.ssh` to a paste site, or quietly push you over budget.

**SentinelDesk** is a security desk that sits between the request and the action.

1. **Plan & decompose.** Every request is broken into an explicit, live-tracked task plan.
2. **Audit with three Deep Agents subagents.**
   - `risk_auditor` finds hidden pre-authorization holds, auto-renewing commitments, lookalike sender domains, excessive OAuth scopes, sensitive credential paths leaving the machine, and budget overruns.
   - `cost_reconciler` computes the true exposure in USD and KRW (reference rate ₩1,450/USD) and ranks cheaper or safer alternatives when a budget is exceeded.
   - `memory_keeper` checks learned long-term policies before the approval gate, and turns a rejection reason into a structured rule afterwards.
3. **Pause at a human gate.** Any `WARN` or `BLOCK` request stops in `awaiting_approval`. The dashboard shows the risk verdict and score, findings with concrete evidence, the real cost breakdown, a budget bar, ranked alternatives and the exact tool call. Nothing executes until a human presses **Approve once** or **Reject** with a reason.
4. **Learn from every rejection.** Rejection reasons (English or Korean, free-form or a suggested chip) are parsed into structured policies stored in `memory/learned_policies.json` — with category, match condition, thresholds (`pre-authorization hold ≥ $50`, `monthly total > ₩80,000`), keywords, source reason and hit counters. Re-running the same request matches the policy during `POLICY_CHECK` and filters it **before** the gate with **zero human prompts**.
5. **Record everything.** Every run exports a LangSmith-compatible run tree: `trace_id`, `parent_run_id`, `dotted_order`, `run_type`, per-step latency and token usage in `extra.metadata`.

**Five preset scenarios** make the full loop immediately testable:

- **01 · Hidden pre-authorization on a cloud upgrade** — “$0 today” hides a $138.00 hold (₩200,100) and a $168/yr auto-renewal (₩243,600). Verdict `BLOCK` 86/100; three no-hold alternatives ranked.
- **02 · Overreaching OAuth grant in a ‘document share’ email** — lookalike sender, failed SPF/DKIM/DMARC, five scopes including full mailbox, contacts, Drive and `offline_access`. Verdict `BLOCK` 94/100; queued in the Approval Queue where the reviewer can approve once (logged, no policy) or reject.
- **03 · Sensitive key export disguised as a backup command** — `tar` of `~/.ssh`, `~/.aws`, `.env` piped into `curl -F` to an external paste host. Verdict `BLOCK` 97/100; Korean rejection reason is parsed into the same structured policy.
- **04 · Public share link for a client folder** — public, no expiry, no password, three confidential files. Reject with “no external link sharing”; re-run is `FILTERED` before the gate (`LEARNED POLICY APPLIED · hits: 1 · 0 human prompts`).
- **05 · Budget-overrun subscription renewal** — total $64/mo = ₩92,800 vs an ₩80,000 budget (116%). Three alternatives compared: downgrade SketchAI Team → Solo fits at ₩79,750 (₩250 under, saves ₩13,050/mo), annual CodeMentor is still ₩4,100 over, cancelling PromptForge lands at ₩63,800. Rejecting teaches the ₩80,000 cap and the next run is pre-blocked.

Free-form prompts are welcome too: keyword classification (English + Korean) maps them to the same five risk categories, and low-risk requests auto-execute (`SAFE`/`NOTICE`) with a full trace.

### 2.3 How we built it (Deep Agents mapping)

- **Orchestration:** Python 3.11 + FastAPI. `SentinelEngine` runs the deterministic state machine `PLAN → RISK_AUDIT → COST_RECONCILE → POLICY_CHECK → HITL_GATE → EXECUTE → MEMORY_UPDATE`.
- **Dual mode:**
  - **Offline deterministic engine (default, no keys):** seeded per-step latency and token counts, real risk/cost computations, real policy persistence, and the identical run/step/trace schema — so judges can run the whole demo with zero setup and zero network.
  - **Live Deep Agents pipeline:** when `OPENAI_API_KEY` or `ANTHROPIC_API_KEY` is present, `live_pipeline.py` lazily calls `deepagents.create_deep_agent(model=..., system_prompt=..., subagents=[risk_auditor, cost_reconciler, memory_keeper])` and wraps the call with `langsmith.trace(...)` when `LANGSMITH_API_KEY` is set. Narrative fields come from the model; numeric reconciliation stays deterministic; a live verdict can only escalate risk, never downgrade it. Any failure falls back to the offline engine with `engine_mode: "offline-fallback"` and the same schema.
- **Long-term memory:** atomic JSON store (`memory/learned_policies.json`), lock-guarded `PolicyStore` with upsert/merge, hit tracking, toggle, delete and reset. Matching supports four conditions: `preauth_hold` (threshold), `over_budget` (cap), `keywords_overlap`, and `any`.
- **Frontend:** vanilla JS + CSS with no build step; local subset fonts; live execution graph with 7 nodes, task plan checklist, streaming trace timeline with expandable JSON, risk meter, findings, cost/budget/alternatives, gate cards, approvals queue, memory manager and trace viewer. Responsive down to 390 px with a fixed bottom nav.
- **Verification:** `pytest` (70 tests), Playwright E2E (84 assertions across 1440×900 and 390×844, 28 screenshots, 0 console errors, 0 overflow), and a 2:28 demo video recorded with Playwright and transcoded with ffmpeg (H.264 `yuv420p`, 1280×720, English subtitles).

### 2.4 Challenges we ran into

- **Making HITL and memory real, not mocked.** Rejections had to survive restarts and actually change the next run. We built `PolicyStore` with structured match conditions and thresholds, then wrote tests that prove a `$200` threshold does not block a `$138` hold and a `₩100,000` cap does not block a `₩92,800` renewal.
- **Keeping live and offline schemas identical.** LLM output is flexible; the dashboard and tests need fixed schemas. We normalize live output onto the deterministic schema and keep all numbers local, so approvals always show auditable figures.
- **A dashboard that feels live without flakiness.** Runs return full analysis immediately; the client reveals steps with per-phase pacing while approval state lives on the server. Playback can be cancelled by a new run without racing the backend.
- **Small-screen and short-laptop-viewport layout.** E2E caught sidebar overlap at 720 px height and horizontal overflow on mobile; both are fixed and guarded by automated overflow checks.

### 2.5 Accomplishments we are proud of

- A complete human-in-the-loop loop that goes **learn → persist → pre-filter**: one rejection removes the need for a human prompt on future similar requests, with a visible policy id and hit count.
- Five realistic, bilingual scenarios with concrete numbers (₩200,100 hold, ₩243,600/yr, ₩92,800 vs ₩80,000) and 2–3 ranked alternatives each.
- 70 unit/API tests + 84 browser checks, all passing, fully reproducible.
- A 2:28 narrated-by-subtitle demo video that shows every view and every transition in real time.

### 2.6 What we learned

- Human-in-the-loop is as much about **what happens after a “no”** as about the pause itself; structured rejection memory is where the real leverage is.
- Keeping financial/risk arithmetic deterministic and letting the model contribute narrative gives both auditability and natural language flexibility.
- Deterministic offline engines are a superpower for demos, tests and judges without API keys.

### 2.7 What's next

- Real execution adapters (billing, mail, shell, drive) sitting behind the same gate, with dry-run and policy-scoped approvals.
- More categories and a pluggable rule DSL; per-user memory profiles and signed policy export/import.
- Live model-assisted intent classification for ambiguous custom prompts.
- Optional approval expiry and two-person approval for high-value actions.

---

## 3. 한국어 제출용 초안

### 3.1 한 줄 소개

**SentinelDesk** — 위험한 에이전트 행동을 가로채 검증하고, 거절 사유를 정책으로 학습하는 Human-in-the-Loop 보안 데스크.

### 3.2 짧은 설명 (≈ 300자)

SentinelDesk는 개인 AI 에이전트가 결제·구독 갱신·OAuth 권한 부여·터미널 명령·파일 공유를 하기 전에 요청을 계획으로 나누고, 세 서브에이전트(risk_auditor · cost_reconciler · memory_keeper)로 위험·실제 비용(원/달러)·학습 정책을 검증하는 보안 비서입니다. WARN/BLOCK 등급은 웹 대시보드의 승인 게이트에서 사람이 Approve/Reject 할 때까지 멈추고, 거절 사유는 장기 정책으로 저장되어 다음 유사 요청을 승인 게이트 전에 자동 필터링합니다.

### 3.3 긴 설명

개인 AI 에이전트에게 맡기는 일은 이제 되돌리기 어렵습니다. $0 오늘만 내라는 문구 아래 숨은 가승인과 연간 자동갱신, 문서 공유를 가장한 OAuth 권한 요청, `~/.ssh`·`~/.aws`·`.env`를 외부로 올리는 백업 명령, 만료·비밀번호 없는 공개 공유 링크, 예산을 넘기는 구독 갱신처럼 한 번의 오판이 실제 피해로 이어집니다.

**SentinelDesk**는 요청과 실행 사이에 서는 보안 데스크입니다.

1. **계획 분해** — 모든 요청을 추적 가능한 작업 계획으로 나눕니다.
2. **세 서브에이전트 검증** — `risk_auditor`는 숨은 가승인·자동갱신·피싱 도메인·과도한 OAuth 권한·민감 경로 유출·예산 초과를 탐지하고, `cost_reconciler`는 실제 비용을 원/달러(기준 환율 ₩1,450/USD)로 계산해 예산 초과 시 2~3개의 저렴하거나 더 안전한 대안을 순위화하며, `memory_keeper`는 승인 게이트 전에 학습된 장기 정책을 확인하고 거절 사유를 구조화된 규칙으로 저장합니다.
3. **Human-in-the-Loop 게이트** — `WARN`/`BLOCK` 등급은 `awaiting_approval` 상태로 멈춥니다. 대시보드는 위험 점수·근거가 붙은 발견 사항·실제 비용·예산 바·대안 비교·요청된 도구 호출을 보여주고, 사람이 **Approve once** 또는 사유와 함께 **Reject**를 누르기 전에는 아무것도 실행하지 않습니다.
4. **거절에서 배우는 장기 메모리** — 추천 칩 또는 자유 서술(한국어/영어)로 입력한 거절 사유는 `memory/learned_policies.json`에 카테고리·매칭 조건·임계값(`가승인 $50 이상`, `월 합계 ₩80,000 초과`)·키워드·출처·적중 횟수와 함께 저장됩니다. 같은 요청을 다시 보내면 `POLICY_CHECK` 단계에서 정책이 매칭되어 승인 게이트에 오기 전에 자동 필터링되고, 사람 호출은 0회가 됩니다.
5. **전 단계 추적** — 모든 실행은 LangSmith 호환 run tree(`trace_id`, `parent_run_id`, `dotted_order`, `run_type`, 스텝별 레이턴시·토큰 사용량)로 내보낼 수 있습니다.

**프리셋 5종**

- **01 · 숨은 20만 원 가승인 클라우드 업그레이드** — “$0 today” 뒤에 $138.00 가승인(₩200,100)과 $168/년 자동갱신(₩243,600). `BLOCK` 86점, 가승인 없는 대안 3개 순위화.
- **02 · 과도한 OAuth 권한 요청 메일** — 유사 도메인, SPF/DKIM/DMARC 실패, 전체 메일 읽기/보내기·연락처·드라이브·`offline_access` 요청. `BLOCK` 94점, Approval Queue에서 한 번 승인(실행·기록, 정책 미생성) 또는 거절.
- **03 · 위장 백업 명령의 민감 파일 유출** — `~/.ssh`, `~/.aws`, `.env`를 압축해 외부 붙여넣기 호스트로 업로드. `BLOCK` 97점, 한국어 거절 사유도 동일한 구조로 정책화.
- **04 · 고객 폴더 공개 링크 공유** — 공개·만료 없음·비밀번호 없음·기밀 파일 3개. “외부 링크 공유 금지”로 거절하면 재요청 시 게이트 전에 `FILTERED`(`LEARNED POLICY APPLIED · hits: 1 · 0 human prompts`).
- **05 · 예산 초과 구독 갱신** — 월 $64 = ₩92,800, 예산 ₩80,000(116%). 대안 3개 비교: SketchAI Team → Solo 다운그레이드가 ₩79,750으로 예산 내(₩250 여유, 월 ₩13,050 절감), CodeMentor 연간 전환은 ₩4,100 초과, PromptForge 해지는 ₩63,800. 거절 시 ₩80,000 상한 정책이 학습되어 다음 실행은 사전 차단.

프리셋 외 자유 프롬프트도 키워드 분류(한국어/영어)로 같은 위험 카테고리에 연결되며, 저위험 요청은 사람 호출 없이 자동 실행(`SAFE`/`NOTICE`)되고 추적이 남습니다.

### 3.4 구현 방식

- **구성:** Python 3.11 + FastAPI, `SentinelEngine`이 `PLAN → RISK_AUDIT → COST_RECONCILE → POLICY_CHECK → HITL_GATE → EXECUTE → MEMORY_UPDATE` 상태 머신을 구동합니다.
- **듀얼 모드:** API 키가 없어도 결정적 오프라인 엔진이 동일한 스키마·스텝별 레이턴시/토큰·트레이스 ID를 생성해 즉시 시연·테스트가 가능합니다. `OPENAI_API_KEY`/`ANTHROPIC_API_KEY`가 있으면 `deepagents.create_deep_agent`로 세 서브에이전트를 선언한 실파이프라인이 동작하고, `LANGSMITH_API_KEY`가 있으면 `langsmith.trace(...)`로 트레이스를 전송합니다. 서술 필드는 모델이, 숫자·임계값·정책은 결정적 로직이 담당하며, 실패 시 `offline-fallback`으로 자동 전환됩니다.
- **프론트엔드:** 빌드 없는 바닐라 JS/CSS, 로컬 서브셋 폰트. 실행 그래프(7노드), 작업 계획, 스트리밍 트레이스 타임라인(JSON 상세 펼치기), 결정 패널(위험 미터·발견 사항·비용·예산 바·대안·게이트·결과/학습 정책 카드), 승인 큐, 메모리 관리, 트레이스 뷰어. 390px 모바일까지 반응형.
- **검증:** `pytest` 70개 통과, Playwright E2E 84개 검사(1440×900·390×844, 콘솔 에러 0, 가로 오버플로 0, 스크린샷 28장), 2분 28초 데모 영상(1280×720 H.264 `yuv420p`, 영문 자막 오버레이).

### 3.5 심사·제출 체크리스트

- [x] GitHub 공개 저장소 생성 및 푸시: `https://github.com/yhs0719yhs/sentineldesk` (`.venv/`·`__pycache__`·`traces/run_*.json` 제외 확인)
- [x] 데모 영상 공개 링크: `https://github.com/yhs0719yhs/sentineldesk/blob/main/docs/sentineldesk-demo.mp4`
- [ ] AIFactory 제출 폼: 프로젝트명·한 줄/짧은/긴 설명·영상 URL·저장소 URL·태그 입력
- [ ] Luma 제출 폼: 동일 내용 + 데모 영상 링크, 필요 시 팀/크레딧 기재
- [ ] 마감: **2026-12-22 20:00 KST** — 마감 전 최종 제출 화면 캡처 보관
- [ ] 제출물에 개인정보(실명·소속·주소 등) 및 기존 프로젝트 명칭이 없는지 최종 확인

---

## 4. Suggested tags

`langchain` · `deep-agents` · `langsmith` · `human-in-the-loop` · `ai-safety` · `personal-agent` · `fastapi` · `playwright` · `security` · `korean`
