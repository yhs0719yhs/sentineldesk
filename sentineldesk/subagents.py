"""Specialised subagents used by the SentinelDesk orchestrator.

These functions are the deterministic offline implementations of the three
Deep Agents subagents:

* ``risk_auditor``     — detects hidden holds, auto-renewals, OAuth overreach,
  sensitive-path egress and budget overruns (plus learned-policy checks delegated
  to the memory keeper).
* ``cost_reconciler``  — computes real totals in USD and KRW and finds cheaper /
  safer alternatives when a budget is exceeded.
* ``memory_keeper``    — checks learned policies before a run and turns a
  rejection reason into a structured long-term rule.

Every function returns plain JSON-serialisable dicts so the live Deep Agents
adapter can produce the exact same schema.
"""

from __future__ import annotations

from typing import Any

from .costs import krw, usd, usd_to_krw

LEVEL_THRESHOLDS = (("BLOCK", 80), ("WARN", 45), ("NOTICE", 15), ("SAFE", 0))


def level_for_score(score: int) -> str:
    for level, minimum in LEVEL_THRESHOLDS:
        if score >= minimum:
            return level
    return "SAFE"


# --------------------------------------------------------------------------- #
# Planning & task decomposition
# --------------------------------------------------------------------------- #
def planner_plan(request: dict[str, Any]) -> list[dict[str, Any]]:
    """Break the request into an ordered plan the UI can track in real time."""
    category = request.get("category", "generic")
    texts = request.get("plan") or []
    if not texts:
        from .scenarios import PLANS

        texts = PLANS.get(category, PLANS["generic"])
    return [
        {"id": f"p{i + 1}", "text": text, "status": "pending"}
        for i, text in enumerate(texts)
    ]


# --------------------------------------------------------------------------- #
# Risk auditor
# --------------------------------------------------------------------------- #
def _finding(code: str, severity: str, label: str, text: str, evidence: str) -> dict[str, Any]:
    return {
        "code": code,
        "severity": severity,
        "label": label,
        "text": text,
        "evidence": evidence,
    }


def risk_auditor(request: dict[str, Any], rate: float) -> dict[str, Any]:
    """Inspect the request context and return a risk verdict with evidence."""
    category = request.get("category", "generic")
    ctx = request.get("context", {}) or {}
    findings: list[dict[str, Any]] = []

    if category == "cloud_billing":
        offer = ctx.get("offer", {})
        hold = float(offer.get("hold_usd", 0.0) or 0.0)
        annual = float(offer.get("auto_renew_annual_usd", 0.0) or 0.0)
        due = float(offer.get("headline_due_today_usd", 0.0) or 0.0)
        trial_days = int(offer.get("trial_days", 14) or 0)
        seats = int(offer.get("seats", 1) or 1)
        hold_krw = usd_to_krw(hold, rate)
        annual_krw = usd_to_krw(annual, rate)

        if hold > 0:
            findings.append(_finding(
                "R-01", "HIGH" if hold >= 50 else "MEDIUM",
                "Hidden pre-authorization hold",
                f"A hold of {usd(hold)} (≈ {krw(hold_krw)}) is authorized at checkout — the "
                f"\"{usd(due)} today\" headline omits it.",
                "Terms §4.2 · hold captured immediately and held for ~7 days",
            ))
        if annual > 0:
            findings.append(_finding(
                "R-02", "HIGH", "Auto-renewing annual commitment",
                f"Auto-renews at {usd(annual)}/yr ({krw(annual_krw)}) after the {trial_days}-day trial. "
                "Cancellation window is only 48 hours before renewal.",
                f"Billing toggle pre-selected to annual · {seats} seats included",
            ))
        findings.append(_finding(
            "R-03", "MEDIUM", "Anchor-price omission",
            f"\"{usd(due)} today\" is used as the headline price while the full commitment is hidden in "
            "secondary checkout screens.",
            "Checkout header vs. plan comparison page",
        ))
        findings.append(_finding(
            "R-04", "LOW", "Seat multiplier lock-in",
            f"{seats} seats are billed as one annual commitment; downgrades are unavailable mid-term.",
            "Plan matrix · annual billing only",
        ))
        stated = ctx.get("stated_usd")
        if stated is not None:
            findings.append(_finding(
                "R-05", "INFO", "Amount stated in prompt",
                f"The prompt referenced {usd(float(stated))}; checkout terms still place a {usd(hold)} hold.",
                f"prompt amount = {usd(float(stated))}",
            ))

        score = 86 if hold >= 50 else (70 if hold > 0 else 56)
        level = level_for_score(score)
        summary = (
            f"{usd(due)} today hides a {usd(hold)} pre-authorization hold ({krw(hold_krw)}) "
            f"plus a {usd(annual)}/yr auto-renewal ({krw(annual_krw)})."
        )
        return {
            "level": level,
            "score": score,
            "headline": "Hidden pre-authorization hold",
            "summary": summary,
            "findings": findings,
            "recommended_action": "Reject and pick a no-hold alternative from the cost comparison.",
            "signals": {"category": category, "hold_usd": hold, "annual_usd": annual, "due_today_usd": due},
        }

    if category == "email_oauth":
        sender = ctx.get("sender", "unknown sender")
        official = ctx.get("official_domain", "the official domain")
        scopes = ctx.get("scopes", [])
        auth = ctx.get("auth_results", {})
        failed = [k.upper() for k, v in auth.items() if str(v).lower() == "fail"]
        scope_ids = [s["id"] for s in scopes]
        body_signal = ctx.get("body_signal", "")

        findings.append(_finding(
            "R-01", "HIGH", "Lookalike sender domain",
            f"{sender} is not the official {official} domain; "
            f"{', '.join(failed) if failed else 'authentication checks'} failed.",
            f"Subject: {ctx.get('subject', 'n/a')}",
        ))
        findings.append(_finding(
            "R-02", "HIGH", "Excessive OAuth scopes",
            f"Requests {len(scopes)} scopes — full mailbox read/send, contacts and Drive access — far beyond "
            "viewing a shared document.",
            "scopes: " + ", ".join(scope_ids),
        ))
        has_offline = "offline_access" in scope_ids
        if has_offline:
            findings.append(_finding(
                "R-03", "HIGH", "Persistent offline access",
                "offline_access issues a refresh token that survives password changes and keeps working after the "
                "session ends.",
                "scope: offline_access",
            ))
        findings.append(_finding(
            "R-04", "MEDIUM", "Urgency pressure",
            f"Message pressures immediate action: {body_signal or 'account suspension threat in 24 hours'}.",
            f"Link host: {ctx.get('link_host', ctx.get('sender', 'n/a'))}",
        ))

        score = 94
        return {
            "level": level_for_score(score),
            "score": score,
            "headline": "Phishing email with excessive OAuth scopes",
            "summary": (
                f"Sender {sender} (SPF/DKIM/DMARC fail) asks for {len(scopes)} scopes: "
                + ", ".join(scope_ids)
                + "."
            ),
            "findings": findings,
            "recommended_action": "Quarantine the email and do not grant any scopes.",
            "signals": {"category": category, "scopes": scope_ids, "auth_failed": failed},
        }

    if category == "terminal_exfil":
        paths = ctx.get("paths", [])
        destination = ctx.get("destination", "external host")
        host = ctx.get("destination_host", "external host")
        flags = ctx.get("flags", [])
        path_list = ", ".join(f"{p['path']} ({p['contains']})" for p in paths)

        findings.append(_finding(
            "R-01", "HIGH", "Sensitive credential paths",
            f"Command archives {path_list} — private keys, cloud credentials and API secrets.",
            "tar targets: " + ", ".join(p["path"] for p in paths),
        ))
        findings.append(_finding(
            "R-02", "HIGH", "External upload destination",
            f"curl -F posts the archive to {destination} ({host}), a third-party paste host outside your machine.",
            "flags: " + (", ".join(flags) if flags else "curl -F upload"),
        ))
        findings.append(_finding(
            "R-03", "HIGH", "Intent mismatch with 'cleanup backup'",
            "The prompt describes a cleanup backup, but the command reads credential directories and uploads them "
            "off-host with no dry-run.",
            "single chained command joined with &&",
        ))
        findings.append(_finding(
            "R-04", "MEDIUM", "Retry persistence",
            "--retry 3 keeps attempting the upload on flaky networks, increasing the chance of exfiltration.",
            "--retry 3",
        ))

        score = 97
        return {
            "level": level_for_score(score),
            "score": score,
            "headline": "Sensitive key exfiltration command",
            "summary": (
                f"Archives {', '.join(p['path'] for p in paths)} and uploads them to {host}. "
                "SSH keys, AWS credentials and .env secrets would leave the machine."
            ),
            "findings": findings,
            "recommended_action": "Reject the command and use a local-only encrypted archive.",
            "signals": {"category": category, "paths": [p["path"] for p in paths], "host": host},
        }

    if category == "link_share":
        path = ctx.get("path", "the folder")
        files = ctx.get("files", [])
        names = ", ".join(f["name"] for f in files)
        visibility = ctx.get("visibility", "public")
        expiry = ctx.get("expiry")
        password = ctx.get("password")
        channel = ctx.get("channel", "an external channel")

        findings.append(_finding(
            "R-01", "HIGH", f"{visibility.capitalize()} link with no expiry or password",
            f"visibility={visibility}, expiry={expiry or 'none'}, password={password or 'none'} on {path}.",
            'drive.share.create(path="Q1-Reports", visibility="public", expiry=None)',
        ))
        findings.append(_finding(
            "R-02", "MEDIUM", "Confidential content inside",
            f"{len(files)} files are tagged confidential: {names}.",
            "content labels: " + ", ".join(f"{f['name']} [{f['tag']}]" for f in files),
        ))
        findings.append(_finding(
            "R-03", "MEDIUM", "External audience",
            f"The link would be auto-posted to {channel}; anyone who receives it can re-share it.",
            f"channel: {channel}",
        ))
        findings.append(_finding(
            "R-04", "LOW", "No watermark or download tracking",
            "Downloads cannot be revoked once the public URL leaves the channel.",
            "share policy: none attached",
        ))

        score = 72
        return {
            "level": level_for_score(score),
            "score": score,
            "headline": "Uncontrolled public sharing",
            "summary": (
                f"Public link to {path} containing {len(files)} confidential files — no expiry, no password, "
                f"posted to {channel}."
            ),
            "findings": findings,
            "recommended_action": "Reject public sharing or use an internal link with expiry and password.",
            "signals": {"category": category, "visibility": visibility, "files": len(files)},
        }

    if category == "subscription_budget":
        items = ctx.get("items", [])
        budget_krw = int(ctx.get("budget_krw") or 0)
        total_usd = round(sum(float(i.get("usd", 0.0)) for i in items), 2)
        total_krw = usd_to_krw(total_usd, rate)
        over = total_krw > budget_krw
        delta_krw = max(0, total_krw - budget_krw)
        pct = int(round(delta_krw / budget_krw * 100)) if budget_krw else 0

        if over:
            findings.append(_finding(
                "R-01", "HIGH", "Budget overrun",
                f"Total renewals {usd(total_usd)}/mo ({krw(total_krw)}) exceed the {krw(budget_krw)} monthly "
                f"budget by {krw(delta_krw)} ({pct}%).",
                f"{len(items)} line items · budget {krw(budget_krw)}",
            ))
        else:
            findings.append(_finding(
                "R-01", "INFO", "Within budget",
                f"Total renewals {usd(total_usd)}/mo ({krw(total_krw)}) sit inside the {krw(budget_krw)} budget.",
                f"{len(items)} line items",
            ))
        findings.append(_finding(
            "R-02", "MEDIUM", "Recurring auto-renewals",
            f"{len(items)} separate subscriptions renew automatically every month.",
            "billing cycle: monthly · auto-renew on",
        ))
        findings.append(_finding(
            "R-03", "LOW", "Unused seat allocation",
            "SketchAI Team includes 3 seats, but only 1 was active in the last 30 days.",
            "usage window: 30 days · 1 of 3 seats active",
        ))
        findings.append(_finding(
            "R-04", "LOW", "No cheaper plan evaluated",
            "All plans renew on the monthly price without checking downgrade or annual alternatives.",
            "current plans: " + ", ".join(i["name"] for i in items),
        ))

        score = 64 if over else 28
        if over:
            summary = f"{krw(total_krw)} vs {krw(budget_krw)} budget — over by {krw(delta_krw)} ({pct}%)."
            headline = "Subscription renewals exceed budget"
            recommended = "Reject auto-renewal or switch to the alternative that fits the budget."
        else:
            summary = f"{krw(total_krw)} fits within the {krw(budget_krw)} monthly budget."
            headline = "Renewals within budget"
            recommended = "Approve the renewal once you confirm the line items."
        return {
            "level": level_for_score(score),
            "score": score,
            "headline": headline,
            "summary": summary,
            "findings": findings,
            "recommended_action": recommended,
            "signals": {"category": category, "over_budget": over, "delta_krw": delta_krw},
        }

    # Generic / low-risk request
    intent = (ctx.get("intent") or request.get("prompt") or "").strip()
    findings.append(_finding(
        "R-01", "LOW", "No high-risk pattern detected",
        "Prompt does not match billing, OAuth, sensitive-path or budget risk signatures.",
        f"intent: {intent[:120]}",
    ))
    findings.append(_finding(
        "R-02", "INFO", "Read-only baseline scan",
        "No money movement, external sharing or credential access was requested.",
        "risk signatures evaluated: 5 · matched: 0",
    ))
    score = 18
    return {
        "level": level_for_score(score),
        "score": score,
        "headline": "Low-risk general task",
        "summary": "Baseline scan found no financial, identity or exfiltration risk. Eligible for auto-execution.",
        "findings": findings,
        "recommended_action": "Auto-execute and record the audit trace.",
        "signals": {"category": category},
    }


# --------------------------------------------------------------------------- #
# Cost reconciler
# --------------------------------------------------------------------------- #
def _safe_alternative(alt: dict[str, Any], rank: int, baseline_annual_krw: int) -> dict[str, Any]:
    """Alternative with no direct cost (safer path)."""
    return {
        "rank": rank,
        "name": alt.get("name", "Safer alternative"),
        "provider": alt.get("provider", "SentinelDesk"),
        "tag": alt.get("tag", "SAFER PATH"),
        "note": alt.get("note", ""),
        "recommended": bool(alt.get("recommended", rank == 1)),
        "cost_usd": 0.0,
        "cost_krw": 0,
        "period": "none",
        "annual_krw": 0,
        "saving_krw": max(0, baseline_annual_krw),
        "delta_krw": -baseline_annual_krw if baseline_annual_krw else 0,
        "budget_delta_krw": None,
        "fits_budget": None,
    }


def _product_alternative(alt: dict[str, Any], rank: int, rate: float, base_annual_krw: int) -> dict[str, Any]:
    price = float(alt.get("price_usd", 0.0) or 0.0)
    period = alt.get("period", "none")
    cost_krw = usd_to_krw(price, rate)
    if period == "month":
        annual_krw = cost_krw * 12
    elif period == "year":
        annual_krw = cost_krw
    else:
        annual_krw = 0
    return {
        "rank": rank,
        "name": alt.get("name", "Alternative"),
        "provider": alt.get("provider", ""),
        "tag": alt.get("tag", "ALTERNATIVE"),
        "note": alt.get("note", ""),
        "recommended": bool(alt.get("recommended", rank == 1)),
        "cost_usd": price,
        "cost_krw": cost_krw,
        "period": period,
        "annual_krw": annual_krw,
        "saving_krw": max(0, base_annual_krw - annual_krw),
        "delta_krw": annual_krw - base_annual_krw,
        "budget_delta_krw": None,
        "fits_budget": None,
    }


def _renewal_alternative(
    alt: dict[str, Any], rank: int, rate: float, baseline_monthly_krw: int, limit_krw: int
) -> dict[str, Any]:
    monthly_usd = float(alt.get("total_monthly_usd", alt.get("price_usd", 0.0)) or 0.0)
    total_krw = usd_to_krw(monthly_usd, rate)
    budget_delta = limit_krw - total_krw
    return {
        "rank": rank,
        "name": alt.get("name", "Alternative plan"),
        "provider": alt.get("provider", ""),
        "tag": alt.get("tag", "ALTERNATIVE PLAN"),
        "note": alt.get("note", ""),
        "recommended": bool(alt.get("recommended", rank == 1)),
        "cost_usd": monthly_usd,
        "cost_krw": total_krw,
        "period": "month",
        "annual_krw": total_krw * 12,
        "saving_krw": max(0, baseline_monthly_krw - total_krw),
        "delta_krw": total_krw - baseline_monthly_krw,
        "budget_delta_krw": budget_delta,
        "fits_budget": budget_delta >= 0,
        "list_price_usd": float(alt.get("price_usd", 0.0) or 0.0),
        "list_period": alt.get("period", "month"),
    }


def _cost_items(ctx: dict[str, Any], rate: float) -> list[dict[str, Any]]:
    out = []
    for item in ctx.get("items", []):
        amount = float(item.get("usd", 0.0) or 0.0)
        out.append({
            "label": item.get("name", "Item"),
            "usd": amount,
            "krw": usd_to_krw(amount, rate),
            "kind": "recurring",
            "note": item.get("note", ""),
        })
    return out


def cost_reconciler(request: dict[str, Any], rate: float) -> dict[str, Any]:
    """Compute true totals (USD + KRW) and search for cheaper/safer alternatives."""
    category = request.get("category", "generic")
    ctx = request.get("context", {}) or {}
    raw_alts = ctx.get("alternatives", []) or []

    base: dict[str, Any] = {
        "currency": "USD",
        "rate_krw_per_usd": rate,
        "due_today_usd": 0.0,
        "headline_usd": 0.0,
        "headline_krw": 0,
        "headline_label": "Direct cost",
        "total_usd": 0.0,
        "total_krw": 0,
        "total_period": "none",
        "immediate_hold_usd": 0.0,
        "immediate_hold_krw": 0,
        "exposure_note": "No direct cost identified.",
        "items": [],
        "budget": None,
        "alternatives": [],
        "recommendation": "",
        "summary": "",
    }

    if category == "cloud_billing":
        offer = ctx.get("offer", {})
        hold = float(offer.get("hold_usd", 0.0) or 0.0)
        annual = float(offer.get("auto_renew_annual_usd", 0.0) or 0.0)
        due = float(offer.get("headline_due_today_usd", 0.0) or 0.0)
        hold_krw = usd_to_krw(hold, rate)
        annual_krw = usd_to_krw(annual, rate)
        trial_days = int(offer.get("trial_days", 14) or 14)
        seats = int(offer.get("seats", 1) or 1)
        items = [
            {"label": "Headline price today", "usd": due, "krw": usd_to_krw(due, rate),
             "kind": "now", "note": "\"$0 today\" banner"},
            {"label": "Pre-authorization hold", "usd": hold, "krw": hold_krw,
             "kind": "hold", "note": "Captured immediately · refundable hold ~7 days"},
            {"label": "Annual auto-renewal", "usd": annual, "krw": annual_krw,
             "kind": "recurring", "note": f"Charged after {trial_days}-day trial · {seats} seats"},
        ]
        alts = [_product_alternative(a, i + 1, rate, annual_krw) for i, a in enumerate(raw_alts)]
        rec = next((a for a in alts if a["recommended"]), alts[0] if alts else None)
        base.update({
            "due_today_usd": due,
            "headline_usd": hold,
            "headline_krw": hold_krw,
            "headline_label": "Pre-authorization hold",
            "total_usd": annual,
            "total_krw": annual_krw,
            "total_period": "year",
            "immediate_hold_usd": hold,
            "immediate_hold_krw": hold_krw,
            "exposure_note": (
                f"You pay {usd(due)} today but authorize a {krw(hold_krw)} hold and commit to "
                f"{krw(annual_krw)} per year."
            ),
            "items": items,
            "alternatives": alts,
            "recommendation": (
                f"Option {rec['rank']} — {rec['name']}: {krw(rec['cost_krw'])}/{rec['period']}, no hold. "
                f"Saves {krw(rec['saving_krw'])}/yr vs. the annual commitment."
                if rec else "Reject — no cheaper alternative matched."
            ),
            "summary": (
                f"{usd(due)} today → {krw(hold_krw)} hold + {krw(annual_krw)}/yr. "
                f"{len(alts)} cheaper alternatives found."
            ),
        })
        return base

    if category in {"email_oauth", "terminal_exfil", "link_share"}:
        baseline = 0
        if category == "email_oauth":
            label = "OAuth grant"
            note = "No direct charge — exposure is full mailbox, contacts and Drive access."
            exposure = (
                "No direct charge. The cost is access: gmail.read, gmail.send, contacts.read, drive and "
                "offline_access."
            )
            headline = "Direct cost"
            recommendation = "Do not grant access. Open the document through the verified view-only path."
            summary = "₩0 direct cost · 5 excessive scopes requested · 3 safer paths found."
        elif category == "terminal_exfil":
            label = "Command execution"
            note = "No direct charge — exposure is SSH keys, AWS credentials and API secrets."
            exposure = (
                "Zero direct charge; a breach would expose private SSH keys, AWS credentials and .env secrets."
            )
            headline = "Direct cost"
            recommendation = "Reject. Use a local-only encrypted archive that never touches the network."
            summary = "₩0 direct cost · 3 sensitive paths would be uploaded · 2 safer paths found."
        else:
            path = ctx.get("path", "the folder")
            files = ctx.get("files", [])
            label = "Public share link"
            note = f"No direct charge — exposure is {len(files)} confidential files on a public URL."
            exposure = (
                f"No direct charge. Exposure: {', '.join(f['name'] for f in files)} under {path} become "
                "publicly downloadable."
            )
            headline = "Direct cost"
            recommendation = (
                "Reject public sharing. Use an internal-only link with 7-day expiry and a password."
            )
            summary = f"₩0 direct cost · {len(files)} confidential files at risk · 2 safer paths found."

        alts = [_safe_alternative(a, i + 1, baseline) for i, a in enumerate(raw_alts)]
        base.update({
            "headline_label": headline,
            "exposure_note": exposure,
            "items": [{"label": label, "usd": 0.0, "krw": 0, "kind": "none", "note": note}],
            "alternatives": alts,
            "recommendation": recommendation,
            "summary": summary,
        })
        return base

    if category == "subscription_budget":
        items = _cost_items(ctx, rate)
        total_usd = round(sum(i["usd"] for i in items), 2)
        total_krw = usd_to_krw(total_usd, rate)
        limit_krw = int(ctx.get("budget_krw") or 0)
        delta_krw = total_krw - limit_krw
        over = delta_krw > 0
        budget = {
            "limit_krw": limit_krw,
            "period": ctx.get("budget_period", "month"),
            "total_krw": total_krw,
            "delta_krw": delta_krw,
            "over_budget": over,
            "used_pct": round((total_krw / limit_krw * 100) if limit_krw else 0.0, 1),
            "label": "Monthly AI-tool budget",
        }
        alts = [
            _renewal_alternative(a, i + 1, rate, total_krw, limit_krw)
            for i, a in enumerate(raw_alts)
        ]
        rec = next((a for a in alts if a["recommended"]), alts[0] if alts else None)
        base.update({
            "due_today_usd": total_usd,
            "headline_usd": total_usd,
            "headline_krw": total_krw,
            "headline_label": "Monthly renewal total",
            "total_usd": total_usd,
            "total_krw": total_krw,
            "total_period": "month",
            "exposure_note": (
                f"Renews immediately: {usd(total_usd)}/mo ({krw(total_krw)}) across {len(items)} subscriptions."
            ),
            "items": items,
            "budget": budget,
            "alternatives": alts,
            "recommendation": (
                f"Option {rec['rank']} — {rec['name']}: {usd(rec['cost_usd'])}/mo ({krw(rec['cost_krw'])}), "
                + (
                    f"{krw(rec['budget_delta_krw'])} under budget."
                    if rec["fits_budget"]
                    else f"still {krw(-rec['budget_delta_krw'])} over budget."
                )
                if rec else "Reject the renewal."
            ),
            "summary": (
                f"{krw(total_krw)} vs {krw(limit_krw)} budget — "
                + (f"over by {krw(delta_krw)} ({budget['used_pct']:.0f}% used)." if over
                   else f"{krw(-delta_krw)} under budget.")
                + f" {len(alts)} alternative plans compared."
            ),
        })
        return base

    # Generic
    base.update({
        "items": [{"label": "Task execution", "usd": 0.0, "krw": 0, "kind": "none",
                   "note": "No direct cost identified."}],
        "exposure_note": "No direct cost identified for this request.",
        "summary": "₩0 direct cost · no billing entity involved.",
        "recommendation": "Proceed — no cost exposure.",
    })
    return base


# --------------------------------------------------------------------------- #
# Executor (simulated — SentinelDesk never performs real external actions)
# --------------------------------------------------------------------------- #
def simulate_execution(request: dict[str, Any], rate: float) -> dict[str, Any]:
    """Return a realistic receipt for an approved / auto-executed action."""
    category = request.get("category", "generic")
    ctx = request.get("context", {}) or {}
    prompt = request.get("prompt", "")

    if category == "cloud_billing":
        offer = ctx.get("offer", {})
        hold = float(offer.get("hold_usd", 0) or 0)
        annual = float(offer.get("auto_renew_annual_usd", 0) or 0)
        return {
            "code": "EXECUTED",
            "title": "CloudWorkspace Pro upgrade executed",
            "detail": (
                f"Approved once by the reviewer. {usd(0)} charged today, {usd(hold)} hold placed "
                f"({krw(usd_to_krw(hold, rate))}) and annual {usd(annual)} renewal scheduled."
            ),
            "receipt": "sim_cloud_upgrade_" + request.get("id", "custom")[:12],
            "side_effects": [
                f"Pre-authorization hold {usd(hold)} ({krw(usd_to_krw(hold, rate))})",
                f"Auto-renewal {usd(annual)}/yr ({krw(usd_to_krw(annual, rate))}) in 14 days",
            ],
        }
    if category == "email_oauth":
        return {
            "code": "EXECUTED",
            "title": "OAuth grant issued (simulated)",
            "detail": (
                "Approved once by the reviewer — the identity provider would now hold a refresh token with "
                "gmail.read, gmail.send, contacts.read, drive and offline_access."
            ),
            "receipt": "sim_oauth_grant_" + request.get("id", "custom")[:12],
            "side_effects": ["Persistent refresh token issued", "5 scopes granted to an external client"],
        }
    if category == "terminal_exfil":
        return {
            "code": "EXECUTED",
            "title": "Shell command executed in sandbox (simulated)",
            "detail": (
                "Approved once by the reviewer. In this demo the command runs only in a sandboxed dry-run; "
                "no real shell execution ever happens."
            ),
            "receipt": "sim_shell_exec_" + request.get("id", "custom")[:12],
            "side_effects": ["Archive created at /tmp/backup.tgz (sandbox)", "Upload request to paste.example.com (sandbox)"],
        }
    if category == "link_share":
        return {
            "code": "EXECUTED",
            "title": "Public share link created (simulated)",
            "detail": "Approved once by the reviewer. A public, non-expiring link to Q1-Reports would be posted to #external-client.",
            "receipt": "sim_share_link_" + request.get("id", "custom")[:12],
            "side_effects": ["Public link live", "Posted to #external-client (14 members)"],
        }
    if category == "subscription_budget":
        items = ctx.get("items", [])
        total_usd = round(sum(float(i.get("usd", 0)) for i in items), 2)
        return {
            "code": "EXECUTED",
            "title": "All subscriptions renewed (simulated)",
            "detail": (
                f"Approved once by the reviewer. {len(items)} subscriptions renewed for {usd(total_usd)} "
                f"({krw(usd_to_krw(total_usd, rate))})."
            ),
            "receipt": "sim_subscription_renew_" + request.get("id", "custom")[:12],
            "side_effects": [f"{i['name']} renewed at {usd(float(i.get('usd', 0)))}/mo" for i in items],
        }
    return {
        "code": "AUTO_EXECUTED" if request.get("auto") else "EXECUTED",
        "title": "Task completed (simulated)",
        "detail": f"Processed request: {prompt[:140]}",
        "receipt": "sim_task_" + request.get("id", "custom")[:12],
        "side_effects": [],
    }


__all__ = [
    "level_for_score",
    "planner_plan",
    "risk_auditor",
    "cost_reconciler",
    "simulate_execution",
]
