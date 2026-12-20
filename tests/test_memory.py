from __future__ import annotations

from sentineldesk.engine import SentinelEngine
from sentineldesk.policies import policy_matches


def test_rejected_link_share_teaches_policy_and_rerun_is_auto_filtered(engine):
    first = engine.create_run(scenario_id="public-share-link")
    assert first["status"] == "awaiting_approval"
    learned = engine.decide(first["approval"]["id"], "reject", "외부 링크 공유 금지")["memory"]["learned_policy"]
    assert learned["action"] == "FILTER"
    assert learned["mode"] == "SILENT"
    assert learned["hits"] == 0

    second = engine.create_run(scenario_id="public-share-link")
    assert second["status"] == "filtered"
    assert second["approval"] is None
    assert second["outcome"]["code"] == "FILTERED"
    assert second["outcome"]["human_prompts"] == 0
    assert second["outcome"]["policy_id"] == learned["id"]
    assert "Block external link sharing" in second["outcome"]["detail"]

    matched = second["memory"]["matched_policies"]
    assert len(matched) == 1
    assert matched[0]["policy"]["id"] == learned["id"]
    assert matched[0]["policy"]["hits"] == 1
    assert "category matched" in matched[0]["explanation"]
    assert second["memory"]["applied_policy"]["hits"] == 1
    assert second["memory"]["applied_policy"]["last_applied_at"] is not None

    phases = [(s["phase"], s["status"]) for s in second["steps"]]
    assert phases == [
        ("PLAN", "done"),
        ("RISK_AUDIT", "done"),
        ("COST_RECONCILE", "done"),
        ("POLICY_CHECK", "filtered"),
        ("HITL_GATE", "skipped"),
        ("EXECUTE", "blocked"),
        ("MEMORY_UPDATE", "done"),
    ]
    assert second["plan"][3]["status"] == "filtered"
    assert second["plan"][-1]["status"] == "skipped"
    assert engine.pending_approvals() == []
    assert len(engine.memory_snapshot()["rules"]) == 1


def test_disabled_policy_is_not_applied(engine):
    first = engine.create_run(scenario_id="public-share-link")
    learned = engine.decide(first["approval"]["id"], "reject", "외부 링크 공유 금지")["memory"]["learned_policy"]
    engine.toggle_policy(learned["id"], False)
    assert engine.memory_snapshot()["stats"]["disabled"] == 1

    second = engine.create_run(scenario_id="public-share-link")
    assert second["status"] == "awaiting_approval"
    assert second["memory"]["matched_policies"] == []
    assert engine.memory_snapshot()["rules"][0]["hits"] == 0

    engine.toggle_policy(learned["id"], True)
    third = engine.create_run(scenario_id="public-share-link")
    assert third["status"] == "filtered"


def test_reset_clears_learned_policies(engine):
    first = engine.create_run(scenario_id="public-share-link")
    engine.decide(first["approval"]["id"], "reject", "외부 링크 공유 금지")
    assert len(engine.memory_snapshot()["rules"]) == 1
    result = engine.reset_policies()
    assert result["cleared"] == 1
    assert result["memory"]["rules"] == []
    rerun = engine.create_run(scenario_id="public-share-link")
    assert rerun["status"] == "awaiting_approval"


def test_cloud_policy_threshold_is_respected(engine):
    first = engine.create_run(scenario_id="cloud-pre-auth")
    learned = engine.decide(first["approval"]["id"], "reject", "Block pre-authorization holds over $200")["memory"]["learned_policy"]
    assert learned["match"]["min_amount_usd"] == 200.0

    # The $138 hold is below the learned $200 threshold, so the gate is shown again.
    second = engine.create_run(scenario_id="cloud-pre-auth")
    assert second["status"] == "awaiting_approval"
    assert second["memory"]["matched_policies"] == []

    # A stricter policy at $50 blocks it.
    learned2 = engine.decide(second["approval"]["id"], "reject", "가승인 $50 이상 차단")["memory"]["learned_policy"]
    assert learned2["match"]["min_amount_usd"] == 50.0
    third = engine.create_run(scenario_id="cloud-pre-auth")
    assert third["status"] == "filtered"
    assert third["memory"]["applied_policy"]["match"]["min_amount_usd"] == 50.0
    assert len(engine.memory_snapshot()["rules"]) == 2


def test_subscription_policy_cap_is_respected(engine):
    first = engine.create_run(scenario_id="budget-overrun")
    learned = engine.decide(
        first["approval"]["id"], "reject", "Never renew subscriptions that exceed my ₩100,000 monthly budget"
    )["memory"]["learned_policy"]
    assert learned["match"]["max_monthly_krw"] == 100000
    assert learned["title"] == "Block renewals over ₩100,000/month"

    # ₩92,800 is under the learned ₩100,000 cap -> approval gate still applies.
    second = engine.create_run(scenario_id="budget-overrun")
    assert second["status"] == "awaiting_approval"
    assert second["memory"]["matched_policies"] == []

    learned2 = engine.decide(
        second["approval"]["id"], "reject", "Never renew subscriptions that exceed my ₩80,000 monthly budget"
    )["memory"]["learned_policy"]
    assert learned2["match"]["max_monthly_krw"] == 80000
    third = engine.create_run(scenario_id="budget-overrun")
    assert third["status"] == "filtered"
    assert "exceeds learned cap ₩80,000" in third["memory"]["matched_policies"][0]["explanation"]


def test_generic_policy_matches_by_keyword_overlap(engine):
    from sentineldesk.policies import build_policy

    candidate = build_policy(
        reason="Never delete photos without asking me",
        category="generic",
        prompt="Remove every photo from the album drop box",
        scenario_title="Custom request",
        run_id="run_seed",
        now_iso="2026-01-01T00:00:00.000Z",
    )
    learned, created = engine.policy_store.upsert(candidate)
    assert created is True
    assert learned["match"]["condition"] == "keywords_overlap"
    assert "photos" in learned["match"]["keywords"]

    again = engine.create_run(prompt="Remove every photo from the album drop box")
    assert again["category"] == "generic"
    assert again["status"] == "filtered"
    assert again["outcome"]["policy_id"] == learned["id"]
    assert again["outcome"]["human_prompts"] == 0

    unrelated = engine.create_run(prompt="Summarize my reading list for the weekend")
    assert unrelated["status"] == "completed"
    assert unrelated["outcome"]["code"] == "AUTO_EXECUTED"


def test_generic_keyword_policy_unit():
    policy = {
        "enabled": True, "category": "generic", "action": "BLOCK", "mode": "FILTERED",
        "match": {"categories": ["generic"], "condition": "keywords_overlap", "keywords": ["photos", "delete"]},
    }
    ok, why = policy_matches(policy, category="generic", prompt="Delete my photos")
    assert ok and "photos" in why
    ok, _ = policy_matches(policy, category="generic", prompt="Summarize my notes")
    assert not ok


def test_policies_persist_across_engine_instances(tmp_path):
    kwargs = dict(
        memory_path=tmp_path / "memory" / "learned_policies.json",
        traces_dir=tmp_path / "traces",
        environ={},
    )
    e1 = SentinelEngine(**kwargs)
    run = e1.create_run(scenario_id="oauth-overreach")
    learned = e1.decide(run["approval"]["id"], "reject", "Never grant OAuth access from email links")["memory"]["learned_policy"]

    e2 = SentinelEngine(**kwargs)
    snap = e2.memory_snapshot()
    assert [r["id"] for r in snap["rules"]] == [learned["id"]]
    again = e2.create_run(scenario_id="oauth-overreach")
    assert again["status"] == "filtered"
    # Runs and traces are restored from disk too.
    assert any(r["id"] == run["id"] for r in e2.list_runs())
    assert e2.get_run(run["id"])["outcome"]["code"] == "REJECTED"


def test_same_policy_signature_merges_instead_of_duplicating(engine):
    first = engine.create_run(scenario_id="public-share-link")
    p1 = engine.decide(first["approval"]["id"], "reject", "외부 링크 공유 금지")["memory"]["learned_policy"]
    # Simulate a second rejection of the same category after disabling the rule.
    engine.toggle_policy(p1["id"], False)
    second = engine.create_run(scenario_id="public-share-link")
    assert second["status"] == "awaiting_approval"
    p2 = engine.decide(second["approval"]["id"], "reject", "Do not create public links for confidential folders")["memory"]["learned_policy"]
    assert p2["id"] == p1["id"]
    assert p2["enabled"] is True
    rules = engine.memory_snapshot()["rules"]
    assert len(rules) == 1
    assert rules[0]["source"]["reason"] == "Do not create public links for confidential folders"
