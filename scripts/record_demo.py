#!/usr/bin/env python3
"""Record the SentinelDesk demo video with Playwright + ffmpeg.

Produces:
  * docs/sentineldesk-demo.mp4   1280x720, H.264 yuv420p, ~2:15–2:25, English
                                  subtitle overlays baked into every frame
  * docs/sentineldesk-demo.srt   companion subtitle sidecar (same cues)
  * docs/screenshots/demo-frame-*.png  representative frames for review

The script starts its own uvicorn server with temp runtime directories, drives
the UI in real time with a synthetic cursor and smooth scrolling, records the
viewport via Playwright, then transcodes the WebM to H.264/yuv420p with a
short fade in/out. The server is always stopped in ``finally``.
"""

from __future__ import annotations

import glob
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs"
SHOTS = DOCS / "screenshots"
PORT = int(os.environ.get("SENTINEL_DEMO_PORT", "4320"))
BASE = f"http://127.0.0.1:{PORT}"

os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", "/workspace/tmp/pw-browsers")
_LIB = "/workspace/tmp/debs/root/usr/lib/x86_64-linux-gnu:/workspace/tmp/debs/root/lib/x86_64-linux-gnu"
if Path("/workspace/tmp/debs/root/usr/lib/x86_64-linux-gnu").exists():
    os.environ["LD_LIBRARY_PATH"] = _LIB + ":" + os.environ.get("LD_LIBRARY_PATH", "")


def find_chromium() -> str | None:
    explicit = os.environ.get("SENTINEL_CHROMIUM_EXE")
    if explicit and Path(explicit).exists():
        return explicit
    patterns = [
        "/workspace/tmp/pw-browsers/chromium_headless_shell-*/chrome-headless-shell-linux64/chrome-headless-shell",
        str(Path.home() / ".cache/ms-playwright/chromium_headless_shell-*/chrome-headless-shell-linux64/chrome-headless-shell"),
        str(Path.home() / ".cache/ms-playwright/chromium_headless_shell-*/chrome-linux/headless_shell"),
    ]
    for pattern in patterns:
        hits = sorted(glob.glob(pattern))
        if hits:
            return hits[-1]
    return None


def wait_health(timeout: float = 20.0) -> None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(BASE + "/api/health", timeout=1) as resp:
                if resp.status == 200:
                    return
        except Exception:
            time.sleep(0.12)
    raise RuntimeError("server did not become healthy")


DEMO_CSS = """
#demo-cursor { position: fixed; left: 0; top: 0; width: 12px; height: 12px; border-radius: 50%;
  background: #ffffff; box-shadow: 0 0 0 1.5px rgba(0,0,0,.55), 0 0 0 5px rgba(255,255,255,.16), 0 2px 10px rgba(0,0,0,.55);
  z-index: 99999; pointer-events: none; opacity: 0; transition: transform .38s cubic-bezier(.2,.75,.25,1), opacity .25s; }
.demo-ripple { position: fixed; width: 18px; height: 18px; margin: -9px 0 0 -9px; border-radius: 50%;
  border: 2px solid rgba(95,227,192,.95); z-index: 99999; pointer-events: none; animation: demoRipple .55s ease-out forwards; }
@keyframes demoRipple { from { transform: scale(.35); opacity: 1; } to { transform: scale(2.8); opacity: 0; } }
#demo-caption { position: fixed; left: 50%; bottom: 26px; transform: translate(-50%, 10px); max-width: 1090px; width: max-content;
  padding: 11px 22px; border-radius: 13px; border: 1px solid rgba(148,163,184,.26);
  background: rgba(4,8,13,.86); backdrop-filter: blur(14px); -webkit-backdrop-filter: blur(14px);
  color: #f2f6fc; font-family: "Sentinel Sans", "Noto Sans CJK KR", sans-serif; font-size: 20px; line-height: 1.42; letter-spacing: -0.012em;
  text-align: center; box-shadow: 0 18px 50px -18px rgba(0,0,0,.9); z-index: 99998; opacity: 0; pointer-events: none;
  transition: opacity .28s ease, transform .28s ease; }
#demo-caption.show { opacity: 1; transform: translate(-50%, 0); }
#demo-intro, #demo-outro { position: fixed; inset: 0; z-index: 99990; display: flex; flex-direction: column; align-items: center; justify-content: center;
  text-align: center; padding: 48px; opacity: 1; transition: opacity .55s ease;
  background: radial-gradient(ellipse 85% 75% at 50% 34%, #122d27 0%, #05080d 70%, #04070b 100%); }
#demo-intro.hide, #demo-outro.hide { opacity: 0 !important; }
.di-overline { font-family: "Sentinel Mono", monospace; font-size: 13px; letter-spacing: .26em; color: #5fe3c0; margin-bottom: 20px; }
.di-title { font-family: "Sentinel Sans", sans-serif; font-size: 98px; font-weight: 500; letter-spacing: -0.05em; line-height: 1; color: #e9eff7; }
.di-title em { font-family: "Sentinel Serif", serif; font-style: italic; font-weight: 400; color: #5fe3c0; letter-spacing: -0.025em; }
.di-tag { font-family: "Sentinel Serif", serif; font-style: italic; font-size: 35px; color: #5fe3c0; margin-top: 18px; letter-spacing: -0.015em; }
.di-sub { font-family: "Sentinel Sans", sans-serif; font-size: 18px; color: #96a5b9; margin-top: 20px; max-width: 760px; line-height: 1.6; }
.di-foot { font-family: "Sentinel Mono", monospace; font-size: 11.5px; letter-spacing: .15em; color: #627186; margin-top: 36px; text-transform: uppercase; }
"""

INTRO_HTML = """
<div class="di-overline">LANGCHAIN KOREA HACKATHON · DEEP AGENTS</div>
<div class="di-title">Sentinel<span style="color:#5fe3c0">Desk</span></div>
<div class="di-tag">Your agent acts. You decide.</div>
<div class="di-sub">A human-in-the-loop security desk for payments, OAuth grants, terminal commands, file sharing and subscriptions.</div>
<div class="di-foot">Planning · Subagents · HITL gate · Long-term policy memory · LangSmith traces</div>
"""

OUTRO_HTML = """
<div class="di-overline">SENTINELDESK</div>
<div class="di-title" style="font-size:74px">Every action verified.</div>
<div class="di-tag">Every rejection remembered.</div>
<div class="di-sub">Deep Agents orchestration · LangChain + LangSmith compatible · deterministic offline engine included.</div>
<div class="di-foot">Human-in-the-loop security desk for personal AI agents</div>
"""


class Demo:
    def __init__(self, page, t0: float):
        self.page = page
        self.t0 = t0
        self.cues: list[dict] = []

    def now(self) -> float:
        return time.monotonic() - self.t0

    def sleep(self, secs: float) -> None:
        if secs > 0:
            time.sleep(secs)

    # ------------------------------------------------------------ overlays
    def inject(self) -> None:
        self.page.evaluate(
            """(css) => {
                const style = document.createElement('style'); style.id = 'demo-style'; style.textContent = css;
                document.head.appendChild(style);
                const cur = document.createElement('div'); cur.id = 'demo-cursor'; document.body.appendChild(cur);
                const cap = document.createElement('div'); cap.id = 'demo-caption'; document.body.appendChild(cap);
            }""",
            DEMO_CSS,
        )

    def show_overlay(self, element_id: str, html: str, secs: float) -> None:
        self.page.evaluate(
            """([id, html]) => {
                const d = document.createElement('div'); d.id = id; d.innerHTML = html; document.body.appendChild(d);
            }""",
            [element_id, html],
        )
        self.sleep(secs)
        self.page.evaluate(
            """(id) => { const d = document.getElementById(id); if (d) d.classList.add('hide'); }""",
            element_id,
        )
        self.sleep(0.58)
        self.page.evaluate("(id) => { const d = document.getElementById(id); if (d) d.remove(); }", element_id)

    # ------------------------------------------------------------ caption / cursor / scroll
    def hide_caption(self) -> None:
        self.page.evaluate("() => document.querySelector('#demo-caption')?.classList.remove('show')")
        self.sleep(0.3)

    def say(self, text: str, secs: float, actions=None) -> None:
        start = self.now()
        self.page.evaluate(
            """(t) => { const c = document.querySelector('#demo-caption'); if (!c) return; c.textContent = t; c.classList.add('show'); }""",
            text,
        )
        if actions:
            for action in actions:
                action()
        elapsed = self.now() - start
        self.sleep(max(0.0, secs - elapsed))
        end = self.now()
        self.cues.append({"start": round(start, 3), "end": round(end, 3), "text": text})
        print(f"[{start:6.1f}s → {end:6.1f}s] {text[:78]}")

    def scroll_to(self, selector: str, pos: str = "top", offset: int = 86, dur: int = 720) -> None:
        self.page.evaluate(
            """async ([selector, pos, offset, dur]) => {
                const el = document.querySelector(selector);
                if (!el) throw new Error('scroll target missing: ' + selector);
                const rect = el.getBoundingClientRect();
                const elTop = rect.top + window.scrollY;
                const vh = window.innerHeight;
                let target;
                if (pos === 'center') target = elTop - Math.max(offset, (vh - rect.height) / 2);
                else if (pos === 'bottom') target = elTop + rect.height - vh + offset;
                else target = elTop - offset;
                const max = Math.max(0, document.documentElement.scrollHeight - vh);
                target = Math.max(0, Math.min(max, target));
                const startY = window.scrollY;
                const delta = target - startY;
                if (Math.abs(delta) < 2) return;
                const t0 = performance.now();
                await new Promise((resolve) => {
                    function step(t) {
                        const k = Math.min(1, (t - t0) / dur);
                        const e = k < 0.5 ? 2 * k * k : 1 - Math.pow(-2 * k + 2, 2) / 2;
                        window.scrollTo(0, startY + delta * e);
                        if (k < 1) requestAnimationFrame(step); else resolve();
                    }
                    requestAnimationFrame(step);
                });
            }""",
            [selector, pos, offset, dur],
        )
        self.sleep(dur / 1000.0 + 0.08)

    def _cursor_xy(self, selector: str, move_ms: int = 360, scroll: bool = True):
        loc = self.page.locator(selector).first
        box = loc.bounding_box()
        vp = self.page.viewport_size or {"width": 1280, "height": 720}
        if box is None or box["y"] < 76 or box["y"] + box["height"] > vp["height"] - 26:
            if scroll:
                self.scroll_to(selector, "center", offset=110, dur=520)
                box = loc.bounding_box()
        if box is None:
            raise RuntimeError(f"element not visible for cursor: {selector}")
        x = box["x"] + min(box["width"] / 2.0, max(20.0, box["width"] / 2.0))
        y = box["y"] + box["height"] / 2.0
        self.page.evaluate(
            """([x, y]) => {
                const c = document.querySelector('#demo-cursor');
                c.style.opacity = '1';
                c.style.transform = `translate(${x - 6}px, ${y - 6}px)`;
            }""",
            [x, y],
        )
        self.sleep(move_ms / 1000.0)
        return x, y

    def move_to(self, selector: str, move_ms: int = 360) -> None:
        self._cursor_xy(selector, move_ms)

    def click(self, selector: str, move_ms: int = 360) -> None:
        x, y = self._cursor_xy(selector, move_ms)
        self.page.evaluate(
            """([x, y]) => {
                const r = document.createElement('div'); r.className = 'demo-ripple';
                r.style.left = x + 'px'; r.style.top = y + 'px';
                document.body.appendChild(r); setTimeout(() => r.remove(), 620);
            }""",
            [x, y],
        )
        self.page.locator(selector).first.click()
        self.sleep(0.16)

    # ------------------------------------------------------------ waits
    def wait_gate(self) -> None:
        self.page.wait_for_selector("#verdictPanel .gate-card .btn-reject", timeout=20000)
        self.page.wait_for_function("!document.querySelector('#runBtn').disabled", timeout=15000)

    def wait_outcome(self, contains: str, timeout: int = 20000) -> None:
        self.page.wait_for_function(
            """(t) => { const c = document.querySelector('#verdictPanel .outcome-card'); return !!(c && c.textContent.includes(t)); }""",
            arg=contains,
            timeout=timeout,
        )
        self.page.wait_for_function("!document.querySelector('#runBtn').disabled", timeout=15000)


def srt_time(seconds: float) -> str:
    ms = int(round(max(0.0, seconds) * 1000))
    h, ms = divmod(ms, 3600000)
    m, ms = divmod(ms, 60000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def write_srt(cues: list[dict], path: Path) -> None:
    lines = []
    for i, cue in enumerate(cues, 1):
        lines.append(str(i))
        lines.append(f"{srt_time(cue['start'])} --> {srt_time(cue['end'])}")
        lines.append(cue["text"])
        lines.append("")
    path.write_text("\n".join(lines), encoding="utf-8")


def main() -> int:
    from playwright.sync_api import sync_playwright

    SHOTS.mkdir(parents=True, exist_ok=True)
    runtime = Path(tempfile.mkdtemp(prefix="sentineldesk-demo-"))
    server_env = dict(os.environ)
    for key in ("OPENAI_API_KEY", "ANTHROPIC_API_KEY", "LANGSMITH_API_KEY"):
        server_env.pop(key, None)
    server_env.update(
        {
            "SENTINEL_MEMORY_PATH": str(runtime / "memory" / "learned_policies.json"),
            "SENTINEL_TRACES_DIR": str(runtime / "traces"),
            "SENTINEL_ENGINE": "offline",
        }
    )
    log_file = open(runtime / "server.log", "w", encoding="utf-8")
    server = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "sentineldesk.server:app", "--host", "127.0.0.1", "--port", str(PORT), "--log-level", "warning"],
        cwd=str(ROOT),
        env=server_env,
        stdout=log_file,
        stderr=subprocess.STDOUT,
    )
    video_webm: Path | None = None
    cues: list[dict] = []
    try:
        wait_health()
        chromium_exe = find_chromium()
        launch_args = {"headless": True, "args": ["--no-sandbox"]}
        if chromium_exe:
            launch_args["executable_path"] = chromium_exe
        with sync_playwright() as pw:
            browser = pw.chromium.launch(**launch_args)
            ctx = browser.new_context(
                viewport={"width": 1280, "height": 720},
                device_scale_factor=1,
                record_video_dir=str(runtime / "rec"),
                record_video_size={"width": 1280, "height": 720},
            )
            t0 = time.monotonic()
            page = ctx.new_page()
            page.goto(BASE + "/?speed=1.5", wait_until="networkidle")
            page.wait_for_function("document.documentElement.dataset.ready === '1'", timeout=15000)
            page.evaluate("() => document.fonts && document.fonts.ready")
            demo = Demo(page, t0)
            demo.inject()
            time.sleep(0.35)

            # ---------------------------------------------------------- Intro
            demo.show_overlay("demo-intro", INTRO_HTML, 3.5)

            demo.say(
                "SentinelDesk — a human-in-the-loop security desk that inspects risky agent requests before anything executes.",
                4.2,
                [lambda: demo.move_to('.scenario-item[data-scenario="cloud-pre-auth"]', 500)],
            )
            demo.say(
                "Five preset traps: hidden billing holds, phishing OAuth, credential exfiltration, public sharing and budget overruns.",
                4.0,
            )

            # ---------------------------------------------------------- 1. Cloud pre-auth
            demo.say(
                "Request 1: upgrade my workspace to CloudWorkspace Pro — “$0 today”. The planner and three subagents inspect it live.",
                5.4,
                [
                    lambda: demo.click('.scenario-item[data-scenario="cloud-pre-auth"]'),
                    demo.wait_gate,
                ],
            )
            demo.say(
                "Risk auditor finds a hidden $138 pre-authorization hold (₩200,100) plus a $168/yr auto-renewal. Verdict: BLOCK.",
                5.4,
                [lambda: demo.scroll_to("#verdictPanel", "top", 86, 760)],
            )
            demo.say(
                "Cost reconciler converts the true exposure to ₩243,600/yr — and ranks three cheaper, no-hold alternatives.",
                5.9,
                [
                    lambda: demo.scroll_to("#verdictPanel .cost-section", "top", 86, 720),
                    lambda: demo.sleep(2.2),
                    lambda: demo.scroll_to("#verdictPanel .alts-head", "top", 110, 650),
                ],
            )
            demo.say(
                "Because the verdict is BLOCK, the action pauses at the human gate. Nothing executes until the reviewer decides.",
                4.2,
                [
                    lambda: demo.scroll_to("#verdictPanel .gate-card", "center", 100, 760),
                    lambda: demo.move_to("#verdictPanel .gate-card .chip", 420),
                ],
            )
            demo.say(
                "Pick a suggested rejection reason — or type your own. It will be structured into a long-term policy.",
                3.6,
                [lambda: demo.click("#verdictPanel .gate-card .chip", 260)],
            )
            demo.say(
                "Rejected. Memory keeper writes a structured policy — block pre-authorization holds above $50 — to learned_policies.json.",
                5.6,
                [
                    lambda: demo.click('#verdictPanel [data-decision="reject"]'),
                    lambda: demo.wait_outcome("Blocked by human review"),
                    lambda: demo.scroll_to("#verdictPanel .outcome-card", "center", 100, 760),
                ],
            )

            # ---------------------------------------------------------- Memory view
            demo.say(
                "Memory & Policies: the rule keeps its source rejection, match condition and hit count — and applies to every future run.",
                5.0,
                [
                    lambda: demo.click('.nav-item[data-view="memory"]'),
                    lambda: demo.sleep(0.55),
                ],
            )

            # ---------------------------------------------------------- 2. OAuth overreach
            demo.say(
                "Request 2: a phishing email asks for Gmail read/send, contacts and full Drive OAuth scopes.",
                5.4,
                [
                    lambda: demo.click('.scenario-item[data-scenario="oauth-overreach"]'),
                    demo.wait_gate,
                ],
            )
            demo.say(
                "Lookalike domain, failed SPF/DKIM/DMARC, persistent offline_access — Risk auditor returns BLOCK at 94/100.",
                4.2,
                [lambda: demo.scroll_to("#verdictPanel", "top", 86, 720)],
            )
            demo.say(
                "Needing review, it also waits in the Approval Queue — risk, cost and evidence side by side.",
                4.6,
                [
                    lambda: demo.click('.nav-item[data-view="approvals"]'),
                    lambda: page.wait_for_selector(".approval-card", timeout=8000),
                    lambda: demo.sleep(0.35),
                ],
            )
            demo.say(
                "The reviewer approves this one once. It executes and is logged — no policy is written from an approval.",
                4.6,
                [
                    lambda: demo.click('.approval-card [data-decision="approve"]'),
                    lambda: page.wait_for_selector(".approval-emptystate", timeout=10000),
                ],
            )

            # ---------------------------------------------------------- 3. Sensitive export
            demo.say(
                "Request 3: a “cleanup backup” command archives ~/.ssh, ~/.aws and .env, then uploads them to an external paste host.",
                5.4,
                [
                    lambda: demo.click('.scenario-item[data-scenario="sensitive-export"]'),
                    demo.wait_gate,
                ],
            )
            demo.say(
                "BLOCK at 97/100. The rejection reason can be Korean — the memory keeper parses both languages.",
                4.4,
                [
                    lambda: demo.scroll_to("#verdictPanel .gate-card", "center", 100, 720),
                    lambda: demo.click('#verdictPanel .chip[data-reason="민감 경로 유출 명령 차단"]', 420),
                ],
            )
            demo.say(
                "Rejected in Korean — parsed into the same structured policy: block shell commands that export sensitive paths.",
                4.9,
                [
                    lambda: demo.click('#verdictPanel [data-decision="reject"]'),
                    lambda: demo.wait_outcome("Blocked by human review"),
                    lambda: demo.scroll_to("#verdictPanel .outcome-card", "center", 100, 720),
                ],
            )

            # ---------------------------------------------------------- 4. Public share link -> learn -> replay filtered
            demo.say(
                "Request 4: create a public link to the Q1 report folder — no expiry, no password, three confidential files inside.",
                5.4,
                [
                    lambda: demo.click('.scenario-item[data-scenario="public-share-link"]'),
                    demo.wait_gate,
                ],
            )
            demo.say(
                "Reject with “no external link sharing”. Mode SILENT means future requests in this category are filtered before the gate.",
                4.7,
                [
                    lambda: demo.scroll_to("#verdictPanel .gate-card", "center", 100, 720),
                    lambda: demo.click('#verdictPanel .chip[data-reason="외부 링크 공유 금지"]', 450),
                    lambda: demo.click('#verdictPanel [data-decision="reject"]'),
                    lambda: demo.wait_outcome("Blocked by human review"),
                    lambda: demo.scroll_to("#verdictPanel .outcome-card", "center", 100, 720),
                ],
            )
            demo.say(
                "Re-run the same request. The memory keeper matches the learned policy instantly — zero human prompts.",
                5.4,
                [
                    lambda: demo.click('#verdictPanel [data-action="replay-run"]'),
                    lambda: demo.wait_outcome("Pre-blocked by learned policy"),
                ],
            )
            demo.say(
                "Execution graph: Policy Check → FILTERED, HITL Gate bypassed, Executor blocked. Memory Update records hit #1.",
                4.8,
                [lambda: demo.scroll_to(".graph-panel", "top", 86, 760)],
            )
            demo.say(
                "LEARNED POLICY APPLIED · hits: 1. The learned policy now shields every similar request automatically.",
                4.8,
                [lambda: demo.scroll_to("#verdictPanel .outcome-card", "center", 100, 780)],
            )

            # ---------------------------------------------------------- 5. Budget overrun
            demo.say(
                "Request 5: renew every AI subscription as usual. True total is ₩92,800 against an ₩80,000 monthly budget — 116%.",
                5.2,
                [
                    lambda: demo.click('.scenario-item[data-scenario="budget-overrun"]'),
                    demo.wait_gate,
                    lambda: demo.scroll_to("#verdictPanel .budget-block", "center", 110, 760),
                ],
            )
            demo.say(
                "Three alternatives compared: downgrading SketchAI Team → Solo fits the budget at ₩79,750 — ₩250 under, saving ₩13,050/mo.",
                5.9,
                [
                    lambda: demo.sleep(1.1),
                    lambda: demo.scroll_to("#verdictPanel .alts-head", "top", 100, 700),
                ],
            )
            demo.say(
                "Rejecting teaches the cap: any renewal over ₩80,000 is now blocked automatically.",
                4.8,
                [
                    lambda: demo.scroll_to("#verdictPanel .gate-card", "center", 100, 740),
                    lambda: demo.click('#verdictPanel .chip[data-reason*="monthly budget"]', 450),
                    lambda: demo.click('#verdictPanel [data-decision="reject"]'),
                    lambda: demo.wait_outcome("Blocked by human review"),
                    lambda: demo.scroll_to("#verdictPanel .outcome-card", "center", 100, 720),
                ],
            )
            demo.say(
                "Re-run is pre-blocked by the learned budget policy — no approval prompt, no execution.",
                4.2,
                [
                    lambda: demo.click('#verdictPanel [data-action="replay-run"]'),
                    lambda: demo.wait_outcome("Pre-blocked by learned policy"),
                ],
            )

            # ---------------------------------------------------------- Memory + traces
            demo.say(
                "Four categories, four structured policies. Every rejection made the desk stricter — without a line of code.",
                5.0,
                [
                    lambda: demo.click('.nav-item[data-view="memory"]'),
                    lambda: demo.sleep(0.7),
                ],
            )
            demo.say(
                "Every step also emits a LangSmith-compatible trace: trace_id, dotted_order, run_type, tokens and latency.",
                5.3,
                [
                    lambda: demo.click('.nav-item[data-view="traces"]'),
                    lambda: page.wait_for_function("document.querySelector('#traceJson').textContent.includes('langsmith.run-tree.v1')", timeout=8000),
                    lambda: demo.sleep(0.55),
                ],
            )
            demo.say(
                "Offline, a deterministic engine reproduces the exact schema with no API keys. Add OpenAI, Anthropic or LangSmith keys for live Deep Agents.",
                5.6,
                [lambda: demo.click("#modePill", 480)],
            )

            # ---------------------------------------------------------- Outro
            demo.hide_caption()
            page.evaluate("() => { const c = document.querySelector('#demo-cursor'); if (c) c.style.opacity = '0'; }")
            demo.show_overlay("demo-outro", OUTRO_HTML, 3.1)
            cues = demo.cues

            video = page.video
            ctx.close()
            video_webm = Path(video.path())
            browser.close()
    finally:
        try:
            server.terminate()
            server.wait(timeout=6)
        except Exception:
            try:
                server.kill()
            except Exception:
                pass
        log_file.close()

    if not video_webm or not video_webm.exists():
        raise RuntimeError("recording was not produced")

    out_mp4 = DOCS / "sentineldesk-demo.mp4"
    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=nw=1:nk=1", str(video_webm)],
        capture_output=True, text=True, check=True,
    )
    duration = float(probe.stdout.strip())
    fade_out_start = max(0.0, duration - 1.1)
    vf = (
        "fps=30,format=yuv420p,"
        f"fade=t=in:st=0:d=0.5,fade=t=out:st={fade_out_start:.2f}:d=1.0"
    )
    ffmpeg_cmd = [
        "ffmpeg", "-y", "-loglevel", "error", "-i", str(video_webm),
        "-vf", vf, "-c:v", "libx264", "-preset", "slow", "-crf", "20",
        "-pix_fmt", "yuv420p", "-r", "30", "-movflags", "+faststart", "-an", str(out_mp4),
    ]
    subprocess.run(ffmpeg_cmd, check=True)

    # Companion subtitle sidecar
    write_srt(cues, DOCS / "sentineldesk-demo.srt")
    (DOCS / "sentineldesk-demo.cues.json").write_text(
        json.dumps({"duration": round(duration, 2), "cues": cues}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    # Representative frames for eyeball verification
    info = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration:stream=width,height,codec_name,pix_fmt,r_frame_rate",
         "-of", "json", str(out_mp4)],
        capture_output=True, text=True, check=True,
    )
    meta = json.loads(info.stdout)
    final_duration = float(meta["format"]["duration"])
    stream = meta["streams"][0]
    frame_times = [min(final_duration - 1.5, t) for t in (1.8, 20.0, 34.0, 62.0, 86.0, 104.0, final_duration - 2.2)]
    for idx, t in enumerate(frame_times, 1):
        frame_path = SHOTS / f"demo-frame-{idx:02d}.png"
        subprocess.run(
            ["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{t:.2f}", "-i", str(out_mp4), "-frames:v", "1", str(frame_path)],
            check=True,
        )

    shutil.rmtree(runtime, ignore_errors=True)
    result = {
        "output": str(out_mp4.relative_to(ROOT)),
        "duration_s": round(final_duration, 2),
        "width": stream.get("width"),
        "height": stream.get("height"),
        "codec": stream.get("codec_name"),
        "pix_fmt": stream.get("pix_fmt"),
        "fps": stream.get("r_frame_rate"),
        "size_bytes": out_mp4.stat().st_size,
        "cues": len(cues),
        "frames": [f"docs/screenshots/demo-frame-{i:02d}.png" for i in range(1, len(frame_times) + 1)],
    }
    (DOCS / "sentineldesk-demo.meta.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, indent=2))
    ok = (
        stream.get("codec_name") == "h264"
        and stream.get("pix_fmt") == "yuv420p"
        and stream.get("width") == 1280
        and stream.get("height") == 720
        and 118 <= final_duration <= 152
    )
    if not ok:
        print("DEMO VIDEO CHECK FAILED (duration/codec/size out of range)")
        return 2
    print("DEMO VIDEO OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
