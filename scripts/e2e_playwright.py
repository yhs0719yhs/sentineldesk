#!/usr/bin/env python3
"""End-to-end verification for SentinelDesk with Playwright (headless Chromium).

Drives the full interactive flow on desktop (1440x900) and mobile (390x844):
run presets, reject with a reason to learn a policy, re-run to see the action
auto-filtered, approve an action, inspect memory, inspect LangSmith traces,
test a custom safe prompt and reset learned policies.

Asserts:
  * zero console errors / page errors
  * zero horizontal overflow on every major state, on both viewports
  * every functional assertion passes

Screenshots land in ``docs/screenshots/`` and a JSON summary is written to
``docs/screenshots/e2e-report.json``.

The script starts its own uvicorn server on 127.0.0.1:4320 with temp runtime
directories (memory + traces), and always tears it down in ``finally`` so no
background process is left behind.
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
SHOTS = ROOT / "docs" / "screenshots"
PORT = int(os.environ.get("SENTINEL_E2E_PORT", "4320"))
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
    raise RuntimeError("SentinelDesk server did not become healthy in time")


def main() -> int:
    from playwright.sync_api import sync_playwright

    SHOTS.mkdir(parents=True, exist_ok=True)
    runtime = Path(tempfile.mkdtemp(prefix="sentineldesk-e2e-"))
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

    results: dict = {"checks": [], "console_errors": [], "page_errors": [], "overflow_checks": [], "screenshots": []}
    console_errors: list[str] = []
    page_errors: list[str] = []
    overflow_failures: list[str] = []

    def check(name: str, condition: bool, detail: str = "") -> None:
        if not condition:
            raise AssertionError(f"CHECK FAILED: {name} {detail}")
        results["checks"].append(name)

    def shot(page, name: str, full_page: bool = False, wait_toast: bool = False) -> None:
        if wait_toast:
            page.wait_for_function("!document.querySelector('#toast').classList.contains('show')", timeout=6000)
            page.wait_for_timeout(360)  # let the toast fade-out transition finish
        path = SHOTS / name
        temp_style = None
        vp = page.viewport_size or {}
        if full_page and vp.get("width", 1000) <= 480:
            # Fixed bottom nav / toast would otherwise be baked mid-page into a full-page capture.
            temp_style = page.add_style_tag(content=".mobile-nav, .toast { display: none !important; }")
        try:
            page.screenshot(path=str(path), full_page=full_page)
        finally:
            if temp_style is not None:
                temp_style.evaluate("el => el.remove()")
        results["screenshots"].append(str(path.relative_to(ROOT)))

    def assert_no_overflow(page, label: str) -> None:
        dims = page.evaluate(
            "() => ({doc: document.documentElement.scrollWidth, body: document.body.scrollWidth, win: window.innerWidth})"
        )
        ok = max(dims["doc"], dims["body"]) <= dims["win"] + 1
        results["overflow_checks"].append({"state": label, "ok": ok, **dims})
        if not ok:
            overflow_failures.append(f"{label}: {dims}")

    def wait_settled(page) -> None:
        page.wait_for_function("document.querySelector('#runBtn') && !document.querySelector('#runBtn').disabled", timeout=15000)

    def wait_outcome(page, contains: str | None = None) -> None:
        page.wait_for_selector("#verdictPanel .outcome-card", timeout=15000)
        if contains:
            page.wait_for_function(
                "(t) => { const c = document.querySelector('#verdictPanel .outcome-card'); return c && c.textContent.includes(t); }",
                arg=contains,
                timeout=15000,
            )

    def open_preset(page, scenario_id: str) -> None:
        page.click(f'.nav-item[data-view="workbench"], .mnav-item[data-view="workbench"]')
        page.click(f'[data-scenario="{scenario_id}"]')
        page.wait_for_selector("#verdictPanel .gate-card .btn-reject", timeout=20000)
        wait_settled(page)

    try:
        wait_health()
        chromium_exe = find_chromium()
        launch_args = {"headless": True, "args": ["--no-sandbox"]}
        if chromium_exe:
            launch_args["executable_path"] = chromium_exe
        with sync_playwright() as pw:
            browser = pw.chromium.launch(**launch_args)

            def new_page(viewport: dict[str, int]):
                ctx = browser.new_context(viewport=viewport, device_scale_factor=1)
                page = ctx.new_page()
                page.on(
                    "console",
                    lambda msg: console_errors.append(f"{msg.type}: {msg.text}") if msg.type == "error" else None,
                )
                page.on("pageerror", lambda err: page_errors.append(str(err)))
                page.goto(BASE + "/?speed=6", wait_until="networkidle")
                page.wait_for_function("document.documentElement.dataset.ready === '1'", timeout=15000)
                page.wait_for_timeout(450)
                return ctx, page

            # ================================================================ DESKTOP
            ctx, page = new_page({"width": 1440, "height": 900})
            check("desktop title", "SentinelDesk" in page.title())
            check("desktop 5 preset scenarios", page.locator(".scenario-item").count() == 5)
            check("desktop 7 graph nodes", page.locator(".g-node").count() == 7)
            check("desktop empty verdict standing by", "Standing by." in page.inner_text("#verdictPanel"))
            assert_no_overflow(page, "desktop:initial")
            shot(page, "desktop-01-workbench-empty.png")

            # ---- Scenario 1: hidden pre-authorization -> reject & learn
            open_preset(page, "cloud-pre-auth")
            verdict_text = page.inner_text("#verdictPanel")
            check("cloud verdict is BLOCK", page.locator("#verdictPanel .risk-badge").inner_text() == "BLOCK")
            check("cloud verdict shows ₩200,100 hold", "₩200,100" in verdict_text and "$138.00" in verdict_text)
            check("cloud verdict shows ₩243,600 annual", "₩243,600" in verdict_text)
            check("cloud findings count", page.locator("#verdictPanel .finding").count() == 4)
            check("cloud 3 alternatives", page.locator("#verdictPanel .alt").count() == 3)
            check("cloud recommended alternative", "CloudWorkspace Starter" in page.locator("#verdictPanel .alt.recommended").inner_text())
            check("cloud timeline 5 steps at gate", page.locator("#timeline .t-row").count() == 5)
            check("cloud HITL node waiting", page.locator('.g-node[data-phase="HITL_GATE"]').get_attribute("data-state") == "waiting")
            check("cloud plan last item waiting", page.locator("#planList .plan-item").last.get_attribute("data-status") == "waiting")
            assert_no_overflow(page, "desktop:cloud gate")
            shot(page, "desktop-02-cloud-pre-auth-full.png", full_page=True)
            page.locator("#verdictPanel .gate-card").scroll_into_view_if_needed()
            page.wait_for_timeout(250)
            shot(page, "desktop-03-cloud-pre-auth-gate.png")

            page.locator('#verdictPanel .chip[data-reason*="pre-authorization"]').click()
            check("reason chip fills input", "pre-authorization" in page.input_value("#verdictPanel .reason-input"))
            check("reject label becomes Reject & learn", "Reject & learn" in page.inner_text('#verdictPanel [data-decision="reject"]'))
            page.click('#verdictPanel [data-decision="reject"]')
            wait_outcome(page, "Blocked by human review")
            outcome_text = page.inner_text("#verdictPanel .outcome-card")
            check("rejected outcome shows learned policy", "NEW POLICY LEARNED" in outcome_text and "Block pre-authorization holds above $50" in outcome_text)
            check("rejected graph executor skipped", page.locator('.g-node[data-phase="EXECUTE"]').get_attribute("data-state") == "skipped")
            check("memory badge shows 1", page.inner_text("#navApprovalBadge") == "0" and page.inner_text("#navMemoryCount") == "1")
            page.locator("#verdictPanel .outcome-card").scroll_into_view_if_needed()
            page.wait_for_timeout(200)
            shot(page, "desktop-04-cloud-rejected-learned.png", wait_toast=True)

            # ---- Memory view
            page.click('.nav-item[data-view="memory"]')
            page.wait_for_selector(".policy-row", timeout=8000)
            mem_text = page.inner_text("#policyList")
            check("memory lists learned cloud policy", "Block pre-authorization holds above $50" in mem_text and "pol_" in mem_text)
            check("memory stats active 1", "1" in page.inner_text("#memoryStats"))
            assert_no_overflow(page, "desktop:memory with 1 policy")
            page.wait_for_timeout(450)
            shot(page, "desktop-05-memory-learned.png", full_page=True)

            # ---- Scenario 2: OAuth overreach -> approve once
            open_preset(page, "oauth-overreach")
            v2 = page.inner_text("#verdictPanel")
            check("oauth verdict BLOCK", page.locator("#verdictPanel .risk-badge").inner_text() == "BLOCK")
            check("oauth mentions scopes", "gmail.read" in v2 and "offline_access" in v2)
            check("oauth 3 safer paths", page.locator("#verdictPanel .alt").count() == 3)
            check("oauth 4 findings", page.locator("#verdictPanel .finding").count() == 4)
            page.locator("#verdictPanel .gate-card").scroll_into_view_if_needed()
            page.wait_for_timeout(250)
            shot(page, "desktop-06-oauth-gate.png")
            page.click('#verdictPanel [data-decision="approve"]')
            wait_outcome(page, "OAuth grant issued")
            check("approved outcome EXECUTED", "APPROVED · EXECUTED" in page.inner_text("#verdictPanel .outcome-card"))
            check("approved memory unchanged", "MEMORY UNCHANGED" in page.inner_text("#verdictPanel .outcome-card"))
            check("memory still 1 rule", page.inner_text("#navMemoryCount") == "1")
            page.locator("#verdictPanel .outcome-card").scroll_into_view_if_needed()
            page.wait_for_timeout(200)
            shot(page, "desktop-07-oauth-approved.png", wait_toast=True)

            # ---- Scenario 3: sensitive export -> reject with Korean chip
            open_preset(page, "sensitive-export")
            v3 = page.inner_text("#verdictPanel")
            check("exfil verdict BLOCK", page.locator("#verdictPanel .risk-badge").inner_text() == "BLOCK")
            check("exfil shows sensitive paths", "~/.ssh" in v3 and "~/.aws" in v3 and ".env" in v3)
            page.locator("#verdictPanel .gate-card").scroll_into_view_if_needed()
            page.wait_for_timeout(250)
            shot(page, "desktop-08-exfil-gate.png")
            page.locator('#verdictPanel .chip[data-reason="민감 경로 유출 명령 차단"]').click()
            check("korean chip fills reason", page.input_value("#verdictPanel .reason-input") == "민감 경로 유출 명령 차단")
            page.click('#verdictPanel [data-decision="reject"]')
            wait_outcome(page, "Blocked by human review")
            check("exfil policy learned", "Block shell commands that export sensitive paths" in page.inner_text("#verdictPanel .outcome-card"))
            check("memory now 2", page.inner_text("#navMemoryCount") == "2")

            # ---- Scenario 4: link share -> reject (Korean) -> replay filtered
            open_preset(page, "public-share-link")
            v4 = page.inner_text("#verdictPanel")
            check("link share verdict WARN", page.locator("#verdictPanel .risk-badge").inner_text() == "WARN")
            check("link share shows confidentiality", "revenue-forecast.xlsx" in v4 and "confidential" in v4.lower())
            page.locator('#verdictPanel .chip[data-reason="외부 링크 공유 금지"]').click()
            page.click('#verdictPanel [data-decision="reject"]')
            wait_outcome(page, "Blocked by human review")
            check("link policy learned SILENT", "Block external link sharing" in page.inner_text("#verdictPanel .outcome-card") and "FILTER" in page.inner_text("#verdictPanel .outcome-card"))
            check("memory now 3", page.inner_text("#navMemoryCount") == "3")
            page.locator("#verdictPanel .outcome-card").scroll_into_view_if_needed()
            page.wait_for_timeout(200)
            shot(page, "desktop-09-link-rejected-learned.png", wait_toast=True)

            page.click('#verdictPanel [data-action="replay-run"]')
            page.wait_for_function(
                "() => { const c = document.querySelector('#verdictPanel .outcome-card'); return c && c.textContent.includes('Pre-blocked by learned policy'); }",
                timeout=20000,
            )
            wait_settled(page)
            auto_text = page.inner_text("#verdictPanel")
            check("replay filtered before gate", "FILTERED · PRE-BLOCKED BY LEARNED POLICY" in auto_text)
            check("replay shows 0 human prompts", "0 human prompts" in auto_text)
            check("replay shows learned policy applied", "LEARNED POLICY APPLIED" in auto_text and "hits: 1" in auto_text)
            check("replay has no gate card", page.locator("#verdictPanel .gate-card").count() == 0)
            check("replay graph policy filtered", page.locator('.g-node[data-phase="POLICY_CHECK"]').get_attribute("data-state") == "filtered")
            check("replay graph gate skipped", page.locator('.g-node[data-phase="HITL_GATE"]').get_attribute("data-state") == "skipped")
            check("replay graph executor blocked", page.locator('.g-node[data-phase="EXECUTE"]').get_attribute("data-state") == "blocked")
            check("replay 7 timeline steps", page.locator("#timeline .t-row").count() == 7)
            check("replay uses 0 new rules", page.inner_text("#navMemoryCount") == "3")
            assert_no_overflow(page, "desktop:filtered outcome")
            page.locator("#verdictPanel .outcome-card").scroll_into_view_if_needed()
            page.wait_for_timeout(200)
            shot(page, "desktop-10-link-auto-filtered.png", wait_toast=True)

            # ---- Memory view with 3 policies, toggle + delete-free check
            page.click('.nav-item[data-view="memory"]')
            page.wait_for_selector(".policy-row", timeout=8000)
            check("memory has 3 policies", page.locator(".policy-row").count() == 3)
            mem_all = page.inner_text("#policyList")
            check("memory shows hits on link policy", "1 hit" in mem_all)
            check("memory shows Korean source reason", "외부 링크 공유 금지" in mem_all)
            assert_no_overflow(page, "desktop:memory 3 policies")
            page.wait_for_timeout(450)
            shot(page, "desktop-11-memory-policies.png", full_page=True)

            # Toggle first policy off and back on via the switch
            switch = page.locator(".policy-row .switch").first
            before = switch.get_attribute("aria-checked")
            switch.click()
            page.wait_for_timeout(350)
            after = page.locator(".policy-row .switch").first.get_attribute("aria-checked")
            check("policy toggle flips state", before != after)
            page.locator(".policy-row .switch").first.click()
            page.wait_for_timeout(350)

            # ---- Scenario 5: budget overrun -> reject -> replay filtered
            open_preset(page, "budget-overrun")
            v5 = page.inner_text("#verdictPanel")
            check("budget verdict WARN", page.locator("#verdictPanel .risk-badge").inner_text() == "WARN")
            check("budget shows ₩92,800 vs ₩80,000", "₩92,800" in v5 and "₩80,000" in v5 and "₩12,800" in v5)
            check("budget block", page.locator("#verdictPanel .budget-block").count() == 1)
            check("budget 3 alternatives", page.locator("#verdictPanel .alt").count() == 3)
            alt_texts = page.locator("#verdictPanel .alt").all_inner_texts()
            check("budget alt1 fits, alt2 over, alt3 fits", "under budget" in alt_texts[0] and "over budget" in alt_texts[1] and "under budget" in alt_texts[2])
            assert_no_overflow(page, "desktop:budget gate")
            page.locator("#verdictPanel .budget-block").scroll_into_view_if_needed()
            page.wait_for_timeout(250)
            shot(page, "desktop-12-budget-gate.png", wait_toast=True)
            page.locator('#verdictPanel .chip[data-reason*="monthly budget"]').click()
            page.click('#verdictPanel [data-decision="reject"]')
            wait_outcome(page, "Blocked by human review")
            check("budget policy learned", "Block renewals over ₩80,000/month" in page.inner_text("#verdictPanel .outcome-card"))
            check("memory now 4", page.inner_text("#navMemoryCount") == "4")
            page.click('#verdictPanel [data-action="replay-run"]')
            page.wait_for_function(
                "() => { const c = document.querySelector('#verdictPanel .outcome-card'); return c && c.textContent.includes('Pre-blocked by learned policy'); }",
                timeout=20000,
            )
            wait_settled(page)
            check("budget replay filtered", "Block renewals over ₩80,000/month" in page.inner_text("#verdictPanel .outcome-card"))
            page.locator("#verdictPanel .outcome-card").scroll_into_view_if_needed()
            page.wait_for_timeout(200)
            shot(page, "desktop-13-budget-filtered.png", wait_toast=True)

            # ---- Approvals view: create one pending approval (OAuth custom prompt), then approve from queue
            page.click('.nav-item[data-view="workbench"]')
            page.fill("#promptInput", "Grant OAuth permission from this email link so my mailbox stays active")
            page.click("#runBtn")
            page.wait_for_selector("#verdictPanel .gate-card .btn-reject", timeout=20000)
            wait_settled(page)
            page.click('.nav-item[data-view="approvals"]')
            page.wait_for_selector(".approval-card", timeout=8000)
            check("approvals queue shows 1 card", page.locator(".approval-card").count() == 1)
            check("approvals badge shows 1", page.inner_text("#navApprovalBadge") == "1")
            app_text = page.inner_text("#approvalsList")
            check("approvals card has risk + cost + gate", "BLOCK" in app_text and "₩0" in app_text and "Human approval required" in app_text)
            assert_no_overflow(page, "desktop:approvals queue")
            page.wait_for_timeout(450)
            shot(page, "desktop-14-approvals-queue.png", full_page=True)
            page.locator('.approval-card [data-decision="approve"]').click()
            page.wait_for_selector(".approval-emptystate", timeout=10000)
            check("approvals cleared after decision", page.locator(".approval-card").count() == 0)
            check("approval badge back to 0", page.inner_text("#navApprovalBadge") == "0")
            check("decision history has rows", page.locator(".history-row").count() >= 6)
            page.wait_for_timeout(500)
            shot(page, "desktop-15-approvals-cleared.png", wait_toast=True)

            # ---- Traces view
            page.click('.nav-item[data-view="traces"]')
            page.wait_for_selector(".trace-run", timeout=8000)
            page.wait_for_function("document.querySelector('#traceJson').textContent.includes('langsmith.run-tree.v1')", timeout=8000)
            check("traces list has runs", page.locator(".trace-run").count() >= 8)
            trace_text = page.inner_text("#traceJson")
            check("trace JSON is LangSmith run tree", '"dotted_order"' in trace_text and '"run_type"' in trace_text and '"extra"' in trace_text)
            check("trace id is 32 hex", len(page.inner_text("#traceIdLabel").strip()) == 32)
            assert_no_overflow(page, "desktop:traces")
            page.wait_for_timeout(500)
            shot(page, "desktop-16-traces.png")

            # ---- Custom safe prompt -> auto-executed
            page.click('.nav-item[data-view="workbench"]')
            page.fill("#promptInput", "Summarize my notes from today's study session")
            page.click("#runBtn")
            wait_outcome(page, "Low-risk task auto-executed")
            wait_settled(page)
            check("custom safe prompt auto-executed", "AUTO-EXECUTED" in page.inner_text("#verdictPanel .outcome-card"))
            check("custom safe graph completed", page.locator('.g-node[data-phase="EXECUTE"]').get_attribute("data-state") == "done")
            check("custom safe 0 human prompts", page.locator("#verdictPanel .gate-card").count() == 0)
            assert_no_overflow(page, "desktop:custom safe")
            page.locator("#verdictPanel .outcome-card").scroll_into_view_if_needed()
            page.wait_for_timeout(200)
            shot(page, "desktop-17-custom-safe-auto.png", wait_toast=True)

            # ---- Custom risky prompt in a learned category -> auto-filtered by learned policy
            page.fill("#promptInput", "Run a terminal backup that uploads .env and ~/.ssh to paste.example.com")
            page.click("#runBtn")
            wait_outcome(page, "Pre-blocked by learned policy")
            wait_settled(page)
            custom_filtered = page.inner_text("#verdictPanel")
            check("custom exfil prompt auto-filtered by learned policy", "Block shell commands that export sensitive paths" in custom_filtered and page.locator("#verdictPanel .gate-card").count() == 0)
            check("custom filtered outcome shows 0 human prompts", "0 human prompts" in custom_filtered)

            # ---- Custom risky prompt in an unlearned category -> waiting at gate
            page.fill("#promptInput", "Grant OAuth access from this email link so my mailbox stays active")
            page.click("#runBtn")
            page.wait_for_selector("#verdictPanel .gate-card .btn-reject", timeout=20000)
            wait_settled(page)
            custom_text = page.inner_text("#verdictPanel")
            check("custom risky prompt classified email_oauth", "gmail.read" in custom_text and "offline_access" in custom_text)
            page.locator("#verdictPanel .gate-card").scroll_into_view_if_needed()
            page.wait_for_timeout(200)
            shot(page, "desktop-17b-custom-oauth-gate.png")
            page.click('#verdictPanel [data-decision="approve"]')
            wait_outcome(page, "OAuth grant issued")
            check("custom risky approved", "APPROVED · EXECUTED" in page.inner_text("#verdictPanel .outcome-card"))

            # ---- Reset memory via UI (two-step confirm)
            page.click('.nav-item[data-view="memory"]')
            page.wait_for_selector(".policy-row", timeout=8000)
            page.click("#resetMemoryBtn")
            check("reset button asks for confirmation", "confirm" in page.inner_text("#resetMemoryBtn").lower())
            page.click("#resetMemoryBtn")
            page.wait_for_selector(".policy-empty", timeout=8000)
            check("memory cleared via UI", page.locator(".policy-row").count() == 0)
            check("memory badge 0 after reset", page.inner_text("#navMemoryCount") == "0")
            page.wait_for_timeout(450)
            shot(page, "desktop-18-memory-empty.png", full_page=True, wait_toast=True)

            ctx.close()

            # ================================================================ MOBILE 390x844
            mctx, mp = new_page({"width": 390, "height": 844})
            check("mobile sidebar hidden", mp.locator(".sidebar").is_hidden())
            check("mobile nav visible", mp.locator(".mobile-nav").is_visible())
            check("mobile 5 preset cards", mp.locator(".preset-card").count() == 5)
            assert_no_overflow(mp, "mobile:initial")
            shot(mp, "mobile-01-workbench-empty.png")

            # Mobile preset run: cloud pre-auth
            mp.click('.mnav-item[data-view="workbench"]')
            mp.click('.preset-card[data-scenario="cloud-pre-auth"]')
            mp.wait_for_selector("#verdictPanel .gate-card .btn-reject", timeout=20000)
            wait_settled(mp)
            assert_no_overflow(mp, "mobile:cloud gate")
            shot(mp, "mobile-02-cloud-gate.png", full_page=True)
            # scroll gate into view and screenshot viewport
            mp.locator("#verdictPanel .gate-card").scroll_into_view_if_needed()
            mp.wait_for_timeout(300)
            shot(mp, "mobile-03-cloud-gate-viewport.png")
            mp.locator('#verdictPanel .chip[data-reason*="pre-authorization"]').click()
            mp.click('#verdictPanel [data-decision="reject"]')
            mp.wait_for_function(
                "() => { const c = document.querySelector('#verdictPanel .outcome-card'); return c && c.textContent.includes('Blocked by human review'); }",
                timeout=20000,
            )
            wait_settled(mp)
            check("mobile rejection learned policy", "Block pre-authorization holds above $50" in mp.inner_text("#verdictPanel"))
            assert_no_overflow(mp, "mobile:rejected outcome")
            mp.locator("#verdictPanel .outcome-card").scroll_into_view_if_needed()
            mp.wait_for_timeout(300)
            shot(mp, "mobile-04-cloud-rejected.png", wait_toast=True)

            # Mobile replay -> filtered
            mp.click('#verdictPanel [data-action="replay-run"]')
            mp.wait_for_function(
                "() => { const c = document.querySelector('#verdictPanel .outcome-card'); return c && c.textContent.includes('Pre-blocked by learned policy'); }",
                timeout=20000,
            )
            wait_settled(mp)
            check("mobile replay filtered", "FILTERED" in mp.inner_text("#verdictPanel .outcome-card"))
            assert_no_overflow(mp, "mobile:filtered outcome")
            mp.locator("#verdictPanel .outcome-card").scroll_into_view_if_needed()
            mp.wait_for_timeout(300)
            shot(mp, "mobile-05-cloud-filtered.png", wait_toast=True)

            # Mobile memory tab
            mp.click('.mnav-item[data-view="memory"]')
            mp.wait_for_selector(".policy-row", timeout=8000)
            check("mobile memory shows policy", "Block pre-authorization holds above $50" in mp.inner_text("#policyList"))
            assert_no_overflow(mp, "mobile:memory")
            mp.wait_for_timeout(450)
            shot(mp, "mobile-06-memory.png", full_page=True)

            # Mobile traces tab
            mp.click('.mnav-item[data-view="traces"]')
            mp.wait_for_selector(".trace-run", timeout=8000)
            mp.wait_for_function("document.querySelector('#traceJson').textContent.includes('langsmith.run-tree.v1')", timeout=8000)
            check("mobile traces render", '"trace_id"' in mp.inner_text("#traceJson") or '"schema"' in mp.inner_text("#traceJson"))
            assert_no_overflow(mp, "mobile:traces")
            mp.wait_for_timeout(500)
            shot(mp, "mobile-07-traces.png")

            # Mobile approvals tab (queue cleared -> empty state)
            mp.click('.mnav-item[data-view="approvals"]')
            mp.wait_for_timeout(500)
            check("mobile approvals renders", "Queue is clear" in mp.inner_text("#approvalsList") or mp.locator(".approval-card").count() > 0)
            assert_no_overflow(mp, "mobile:approvals")
            shot(mp, "mobile-08-approvals.png")

            # Mobile custom prompt safe auto-run
            mp.click('.mnav-item[data-view="workbench"]')
            mp.fill("#promptInput", "Summarize my notes from today")
            mp.click("#runBtn")
            mp.wait_for_function(
                "() => { const c = document.querySelector('#verdictPanel .outcome-card'); return c && c.textContent.includes('Low-risk task auto-executed'); }",
                timeout=20000,
            )
            wait_settled(mp)
            assert_no_overflow(mp, "mobile:custom auto")
            mp.locator("#verdictPanel .outcome-card").scroll_into_view_if_needed()
            mp.wait_for_timeout(300)
            shot(mp, "mobile-09-custom-auto.png", wait_toast=True)

            mctx.close()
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
        shutil.rmtree(runtime, ignore_errors=True)

    results["console_errors"] = console_errors
    results["page_errors"] = page_errors
    results["overflow_failures"] = overflow_failures
    results["ok"] = not console_errors and not page_errors and not overflow_failures
    (SHOTS / "e2e-report.json").write_text(json.dumps(results, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    print(f"checks passed: {len(results['checks'])}")
    print(f"screenshots: {len(results['screenshots'])}")
    print(f"console errors: {len(console_errors)} {console_errors[:3]}")
    print(f"page errors: {len(page_errors)} {page_errors[:3]}")
    print(f"overflow failures: {len(overflow_failures)} {overflow_failures[:3]}")
    if not results["ok"]:
        return 1
    print("E2E OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
