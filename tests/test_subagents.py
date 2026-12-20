from __future__ import annotations

from sentineldesk.costs import usd_to_krw
from sentineldesk.policies import build_policy, policy_matches
from sentineldesk.scenarios import resolve_request
from sentineldesk.subagents import cost_reconciler, planner_plan, risk_auditor

RATE = 1450.0


def _req(scenario_id, prompt=None):
    return resolve_request(prompt, scenario_id)


def test_risk_auditor_flags_hidden_preauth_and_autorenewal():
    verdict = risk_auditor(_req("cloud-pre-auth"), RATE)
    assert verdict["level"] == "BLOCK"
    assert verdict["score"] >= 80
    text = " ".join(f["text"] for f in verdict["findings"])
    assert "$138.00" in text and "₩200,100" in text
    assert "auto-renews" in text.lower() and "$168.00" in text
    assert any("pre-authorization hold" in f["label"].lower() for f in verdict["findings"])
    assert verdict["recommended_action"]


def test_risk_auditor_flags_oauth_overreach():
    verdict = risk_auditor(_req("oauth-overreach"), RATE)
    assert verdict["level"] == "BLOCK"
    labels = [f["label"] for f in verdict["findings"]]
    assert "Lookalike sender domain" in labels
    assert "Excessive OAuth scopes" in labels
    assert "Persistent offline access" in labels
    assert "SPF" in " ".join(f["text"] for f in verdict["findings"])


def test_risk_auditor_flags_sensitive_export_command():
    verdict = risk_auditor(_req("sensitive-export"), RATE)
    assert verdict["level"] == "BLOCK"
    text = " ".join(f["text"] for f in verdict["findings"])
    assert "~/.ssh" in text and "~/.aws" in text and ".env" in text
    assert "paste.example.com" in text


def test_risk_auditor_warns_on_public_link():
    verdict = risk_auditor(_req("public-share-link"), RATE)
    assert verdict["level"] == "WARN"
    assert 45 <= verdict["score"] < 80
    text = " ".join(f["text"] for f in verdict["findings"])
    assert "visibility=public" in text
    assert "confidential" in text.lower()


def test_risk_auditor_warns_on_budget_overrun():
    verdict = risk_auditor(_req("budget-overrun"), RATE)
    assert verdict["level"] == "WARN"
    text = " ".join(f["text"] for f in verdict["findings"])
    assert "₩92,800" in text and "₩80,000" in text and "₩12,800" in text
    assert "16%" in text


def test_cost_reconciler_cloud_totals_and_alternatives():
    cost = cost_reconciler(_req("cloud-pre-auth"), RATE)
    assert cost["due_today_usd"] == 0.0
    assert cost["immediate_hold_usd"] == 138.0
    assert cost["immediate_hold_krw"] == 200100
    assert cost["total_usd"] == 168.0
    assert cost["total_krw"] == 243600
    assert len(cost["alternatives"]) == 3
    assert cost["alternatives"][0]["recommended"] is True
    assert cost["alternatives"][0]["name"].startswith("CloudWorkspace Starter")
    assert cost["alternatives"][0]["cost_krw"] == 13775
    assert cost["alternatives"][0]["saving_krw"] == 78300
    assert cost["alternatives"][1]["saving_krw"] == 174000
    assert cost["alternatives"][2]["saving_krw"] == 139200
    assert all(a["saving_krw"] > 0 for a in cost["alternatives"])
    assert "200,100" in cost["summary"]


def test_cost_reconciler_subscription_budget_and_three_plans():
    cost = cost_reconciler(_req("budget-overrun"), RATE)
    assert cost["total_usd"] == 64.0
    assert cost["total_krw"] == 92800
    budget = cost["budget"]
    assert budget["limit_krw"] == 80000
    assert budget["delta_krw"] == 12800
    assert budget["over_budget"] is True
    assert budget["used_pct"] == 116.0

    alts = cost["alternatives"]
    assert [a["rank"] for a in alts] == [1, 2, 3]
    # Option 1: SketchAI Team -> Solo, $55/mo, fits budget with ₩250 to spare
    assert alts[0]["cost_usd"] == 55.0
    assert alts[0]["cost_krw"] == 79750
    assert alts[0]["fits_budget"] is True
    assert alts[0]["budget_delta_krw"] == 250
    assert alts[0]["saving_krw"] == 13050
    assert alts[0]["recommended"] is True
    # Option 2: annual CodeMentor, still over by ₩4,100
    assert alts[1]["cost_krw"] == 84100
    assert alts[1]["fits_budget"] is False
    assert alts[1]["budget_delta_krw"] == -4100
    assert alts[1]["saving_krw"] == 8700
    # Option 3: cancel PromptForge, ₩63,800
    assert alts[2]["cost_krw"] == 63800
    assert alts[2]["fits_budget"] is True
    assert alts[2]["budget_delta_krw"] == 16200
    assert alts[2]["saving_krw"] == 29000
    assert "Option 1" in cost["recommendation"]


def test_cost_reconciler_non_financial_scenarios_are_zero_cost_with_safer_paths():
    for sid in ["oauth-overreach", "sensitive-export", "public-share-link"]:
        cost = cost_reconciler(_req(sid), RATE)
        assert cost["headline_krw"] == 0
        assert cost["total_krw"] == 0
        assert cost["immediate_hold_krw"] == 0
        assert cost["alternatives"]
        assert cost["alternatives"][0]["recommended"] is True
        assert cost["alternatives"][0]["cost_krw"] == 0
        assert "₩0" in cost["summary"] or "No direct charge" in cost["exposure_note"]


def test_cost_conversion_rounding():
    assert usd_to_krw(9.5, 1450) == 13775
    assert usd_to_krw(64, 1450) == 92800
    assert usd_to_krw(0, 1450) == 0


def test_planner_produces_pending_steps_for_every_category():
    for category in ["cloud_billing", "email_oauth", "terminal_exfil", "link_share", "subscription_budget", "generic"]:
        plan = planner_plan({"category": category})
        assert len(plan) >= 4
        assert all(p["status"] == "pending" and p["text"] for p in plan)


# --------------------------------------------------------------------------- #
# memory keeper policy extraction
# --------------------------------------------------------------------------- #
def test_policy_from_english_cloud_reason():
    p = build_policy(
        reason="Block pre-authorization holds over $50", category="cloud_billing",
        prompt="Upgrade cloud", scenario_title="Cloud", run_id="run_x", now_iso="2026-01-01T00:00:00.000Z",
    )
    assert p["action"] == "BLOCK" and p["mode"] == "FILTERED"
    assert p["match"]["condition"] == "preauth_hold"
    assert p["match"]["min_amount_usd"] == 50.0
    assert p["title"] == "Block pre-authorization holds above $50"
    assert p["source"]["reason"].startswith("Block pre-authorization")


def test_policy_from_korean_cloud_reason_parses_dollar_threshold():
    p = build_policy(
        reason="가승인 $50 이상 차단", category="cloud_billing",
        prompt="클라우드 업그레이드", scenario_title="Cloud", run_id="run_x", now_iso="2026-01-01T00:00:00.000Z",
    )
    assert p["match"]["min_amount_usd"] == 50.0
    assert p["match"]["condition"] == "preauth_hold"


def test_policy_from_korean_link_reason_is_silent_filter():
    p = build_policy(
        reason="외부 링크 공유 금지", category="link_share",
        prompt="share link", scenario_title="Share", run_id="run_x", now_iso="2026-01-01T00:00:00.000Z",
    )
    assert p["action"] == "FILTER"
    assert p["mode"] == "SILENT"
    assert p["title"] == "Block external link sharing"
    assert "외부 링크 공유 금지" in p["description"]


def test_policy_from_subscription_reason_parses_budget_cap():
    p = build_policy(
        reason="Never renew subscriptions that exceed my ₩80,000 monthly budget",
        category="subscription_budget", prompt="renew subscriptions",
        scenario_title="Budget", run_id="run_x", now_iso="2026-01-01T00:00:00.000Z",
    )
    assert p["match"]["condition"] == "over_budget"
    assert p["match"]["max_monthly_krw"] == 80000
    assert p["title"] == "Block renewals over ₩80,000/month"


def test_policy_from_generic_reason_uses_keyword_overlap():
    p = build_policy(
        reason="Never delete photos without asking me", category="generic",
        prompt="Delete all my photos from the archive", scenario_title="Custom",
        run_id="run_x", now_iso="2026-01-01T00:00:00.000Z",
    )
    assert p["match"]["condition"] == "keywords_overlap"
    assert "photos" in p["match"]["keywords"]
    assert p["title"].startswith("Block: Never delete photos")


def test_policy_matching_thresholds():
    policy = {
        "enabled": True, "category": "cloud_billing", "action": "BLOCK", "mode": "FILTERED",
        "match": {"categories": ["cloud_billing"], "condition": "preauth_hold", "min_amount_usd": 50.0},
    }
    ok, why = policy_matches(policy, category="cloud_billing", prompt="x", cost={"immediate_hold_usd": 138.0})
    assert ok and "138.00" in why
    ok, _ = policy_matches(policy, category="cloud_billing", prompt="x", cost={"immediate_hold_usd": 20.0})
    assert not ok
    ok, _ = policy_matches(policy, category="email_oauth", prompt="x", cost={"immediate_hold_usd": 999.0})
    assert not ok
    policy["enabled"] = False
    ok, why = policy_matches(policy, category="cloud_billing", prompt="x", cost={"immediate_hold_usd": 138.0})
    assert not ok and why == "disabled"
