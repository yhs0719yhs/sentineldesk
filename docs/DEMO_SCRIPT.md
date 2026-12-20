# SentinelDesk — Demo Video Script

> Output: `docs/sentineldesk-demo.mp4` · 148.27s · 1280×720 · h264 / yuv420p · 30/1 fps
> Subtitle sidecar: `docs/sentineldesk-demo.srt` · Re-record with `python scripts/record_demo.py`

The demo is recorded in real time from the live dashboard with Playwright (1280×720, `?speed=1.5`) and transcoded with ffmpeg. English subtitles are overlaid on every frame; cues below are relative to video start.

| # | Start | End | On-screen subtitle |
|---|---|---|---|
| 01 | 0:05.8 | 0:10.0 | SentinelDesk — a human-in-the-loop security desk that inspects risky agent requests before anything executes. |
| 02 | 0:10.0 | 0:14.0 | Five preset traps: hidden billing holds, phishing OAuth, credential exfiltration, public sharing and budget overruns. |
| 03 | 0:14.0 | 0:19.4 | Request 1: upgrade my workspace to CloudWorkspace Pro — “$0 today”. The planner and three subagents inspect it live. |
| 04 | 0:19.4 | 0:24.8 | Risk auditor finds a hidden $138 pre-authorization hold (₩200,100) plus a $168/yr auto-renewal. Verdict: BLOCK. |
| 05 | 0:24.8 | 0:30.7 | Cost reconciler converts the true exposure to ₩243,600/yr — and ranks three cheaper, no-hold alternatives. |
| 06 | 0:30.7 | 0:34.9 | Because the verdict is BLOCK, the action pauses at the human gate. Nothing executes until the reviewer decides. |
| 07 | 0:34.9 | 0:38.5 | Pick a suggested rejection reason — or type your own. It will be structured into a long-term policy. |
| 08 | 0:38.5 | 0:44.1 | Rejected. Memory keeper writes a structured policy — block pre-authorization holds above $50 — to learned_policies.json. |
| 09 | 0:44.1 | 0:49.1 | Memory & Policies: the rule keeps its source rejection, match condition and hit count — and applies to every future run. |
| 10 | 0:49.1 | 0:54.5 | Request 2: a phishing email asks for Gmail read/send, contacts and full Drive OAuth scopes. |
| 11 | 0:54.5 | 0:58.7 | Lookalike domain, failed SPF/DKIM/DMARC, persistent offline_access — Risk auditor returns BLOCK at 94/100. |
| 12 | 0:58.7 | 1:03.3 | Needing review, it also waits in the Approval Queue — risk, cost and evidence side by side. |
| 13 | 1:03.3 | 1:07.9 | The reviewer approves this one once. It executes and is logged — no policy is written from an approval. |
| 14 | 1:07.9 | 1:13.3 | Request 3: a “cleanup backup” command archives ~/.ssh, ~/.aws and .env, then uploads them to an external paste host. |
| 15 | 1:13.3 | 1:17.7 | BLOCK at 97/100. The rejection reason can be Korean — the memory keeper parses both languages. |
| 16 | 1:17.7 | 1:22.6 | Rejected in Korean — parsed into the same structured policy: block shell commands that export sensitive paths. |
| 17 | 1:22.6 | 1:28.0 | Request 4: create a public link to the Q1 report folder — no expiry, no password, three confidential files inside. |
| 18 | 1:28.0 | 1:32.7 | Reject with “no external link sharing”. Mode SILENT means future requests in this category are filtered before the gate. |
| 19 | 1:32.7 | 1:38.1 | Re-run the same request. The memory keeper matches the learned policy instantly — zero human prompts. |
| 20 | 1:38.1 | 1:42.9 | Execution graph: Policy Check → FILTERED, HITL Gate bypassed, Executor blocked. Memory Update records hit #1. |
| 21 | 1:42.9 | 1:47.7 | LEARNED POLICY APPLIED · hits: 1. The learned policy now shields every similar request automatically. |
| 22 | 1:47.7 | 1:52.9 | Request 5: renew every AI subscription as usual. True total is ₩92,800 against an ₩80,000 monthly budget — 116%. |
| 23 | 1:52.9 | 1:58.8 | Three alternatives compared: downgrading SketchAI Team → Solo fits the budget at ₩79,750 — ₩250 under, saving ₩13,050/mo. |
| 24 | 1:58.8 | 2:03.6 | Rejecting teaches the cap: any renewal over ₩80,000 is now blocked automatically. |
| 25 | 2:03.6 | 2:07.8 | Re-run is pre-blocked by the learned budget policy — no approval prompt, no execution. |
| 26 | 2:07.8 | 2:12.8 | Four categories, four structured policies. Every rejection made the desk stricter — without a line of code. |
| 27 | 2:12.8 | 2:18.1 | Every step also emits a LangSmith-compatible trace: trace_id, dotted_order, run_type, tokens and latency. |
| 28 | 2:18.1 | 2:23.7 | Offline, a deterministic engine reproduces the exact schema with no API keys. Add OpenAI, Anthropic or LangSmith keys for live Deep Agents. |

## Scene order

1. **Intro card** (0:00–0:05) — SentinelDesk, tagline, pipeline strip.
2. **Landing + presets** (0:05–0:11) — workbench, five preset traps.
3. **Scenario 01 · hidden pre-authorization** (0:14–0:44) — live plan/subagents, BLOCK 86 verdict, ₩200,100 hold + ₩243,600/yr, 3 alternatives, pick suggested reason, reject → policy learned.
4. **Memory & Policies** (0:44–0:49) — learned rule with source reason, match condition and hit count.
5. **Scenario 02 · OAuth overreach** (0:49–1:08) — BLOCK 94 findings, Approval Queue, approve once → executed, no policy written.
6. **Scenario 03 · credential exfiltration command** (1:08–1:22) — BLOCK 97, Korean rejection chip → structured policy.
7. **Scenario 04 · public link sharing → memory loop** (1:22–1:48) — reject (*외부 링크 공유 금지*) → re-run → `FILTERED` before gate, 0 human prompts, hits 1.
8. **Scenario 05 · budget-overrun renewals** (1:48–2:08) — ₩92,800 vs ₩80,000, budget bar, three alternatives, reject → cap policy learned → replay pre-blocked.
9. **Memory + Traces** (2:08–2:24) — four learned policies, LangSmith-compatible trace JSON, offline/live mode note.
10. **Outro card** (2:25–2:28) — “Every action verified. Every rejection remembered.”

## Eyeball check frames

Representative frames are saved as `docs/screenshots/demo-frame-01.png` … `demo-frame-07.png` and were reviewed for subtitle legibility, layout and flow.
