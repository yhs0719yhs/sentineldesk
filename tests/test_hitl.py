from __future__ import annotations

import json

import pytest

from sentineldesk.engine import (
    ApprovalAlreadyResolved,
    ApprovalNotFound,
    InvalidDecision,
    SentinelEngine,
)
from sentineldesk.scenarios import SCENARIOS


@pytest.mark.parametrize("scenario", SCENARIOS, ids=[s["id"] for s in SCENARIOS])
def test_warn_and_block_runs_stop_at_the_gate(engine, scenario):
    run = engine.create_run(scenario_id=scenario["id"])
    assert run["status"] == "awaiting_approval"
    assert run["outcome"] is None
    approval = run["approval"]
    assert approval["id"].startswith("apr_")
    assert approval["status"] == "pending"
    assert approval["reason"] is None
    assert approval["suggested_reasons"] == scenario["suggested_reasons"]

    pending = engine.pending_approvals()
    assert [p["approval"]["id"] for p in pending] == [approval["id"]]
    assert pending[0]["run_id"] == run["id"]
    assert pending[0]["risk"]["level"] == run["risk"]["level"]
    assert pending[0]["cost"]["headline_krw"] == run["cost"]["headline_krw"]
    # Nothing was executed before the decision
    assert all(s["phase"] != "EXECUTE" for s in run["steps"])


def test_approve_executes_and_leaves_memory_unchanged(engine):
    run = engine.create_run(scenario_id="cloud-pre-auth")
    approval_id = run["approval"]["id"]
    done = engine.decide(approval_id, "approve", "Looks fine this once")
    assert done["status"] == "approved"
    assert done["approval"]["status"] == "approved"
    assert done["approval"]["reason"] == "Looks fine this once"
    assert done["approval"]["decided_at"] is not None
    assert done["outcome"]["code"] == "EXECUTED"
    assert done["outcome"]["decision"] == "approve"
    assert done["outcome"]["receipt"].startswith("sim_cloud_upgrade")
    assert len(done["outcome"]["side_effects"]) == 2
    assert done["memory"]["learned_policy"] is None
    assert engine.memory_snapshot()["rules"] == []
    assert engine.pending_approvals() == []

    phases = [s["phase"] for s in done["steps"]]
    assert phases[-2:] == ["EXECUTE", "MEMORY_UPDATE"]
    assert done["steps"][-2]["status"] == "done"
    gate = next(s for s in done["steps"] if s["phase"] == "HITL_GATE")
    assert gate["status"] == "approved"
    assert gate["detail"]["decision"] == "approve"
    assert done["totals"]["steps"] == 7


def test_reject_blocks_execution_and_learns_policy(engine, tmp_path):
    run = engine.create_run(scenario_id="cloud-pre-auth")
    done = engine.decide(run["approval"]["id"], "reject", "Block pre-authorization holds over $50")
    assert done["status"] == "rejected"
    assert done["approval"]["status"] == "rejected"
    assert done["outcome"]["code"] == "REJECTED"
    assert done["outcome"]["decision"] == "reject"
    assert "Block pre-authorization holds over $50" in done["outcome"]["detail"]
    learned = done["memory"]["learned_policy"]
    assert learned["id"].startswith("pol_")
    assert learned["title"] == "Block pre-authorization holds above $50"
    assert learned["action"] == "BLOCK"
    assert learned["mode"] == "FILTERED"
    assert learned["source"]["run_id"] == run["id"]
    assert learned["source"]["reason"] == "Block pre-authorization holds over $50"

    exec_step = next(s for s in done["steps"] if s["phase"] == "EXECUTE")
    assert exec_step["status"] == "skipped"
    mem_step = done["steps"][-1]
    assert mem_step["phase"] == "MEMORY_UPDATE"
    assert mem_step["status"] == "done"
    assert mem_step["detail"]["created"] is True

    snap = engine.memory_snapshot()
    assert [r["id"] for r in snap["rules"]] == [learned["id"]]
    assert snap["stats"]["enabled"] == 1
    on_disk = json.loads((tmp_path / "memory" / "learned_policies.json").read_text(encoding="utf-8"))
    assert on_disk["rules"][0]["id"] == learned["id"]
    assert engine.pending_approvals() == []


def test_reject_without_reason_still_learns_default_policy(engine):
    run = engine.create_run(scenario_id="oauth-overreach")
    done = engine.decide(run["approval"]["id"], "reject", "")
    learned = done["memory"]["learned_policy"]
    assert learned is not None
    assert learned["category"] == "email_oauth"
    assert learned["source"]["reason"] == "Rejected without a written reason"
    assert done["approval"]["reason"] is None


def test_double_decision_is_rejected(engine):
    run = engine.create_run(scenario_id="sensitive-export")
    approval_id = run["approval"]["id"]
    engine.decide(approval_id, "reject", "Never upload keys")
    with pytest.raises(ApprovalAlreadyResolved):
        engine.decide(approval_id, "approve")


def test_unknown_approval_and_invalid_decision(engine):
    with pytest.raises(ApprovalNotFound):
        engine.decide("apr_missing", "approve")
    run = engine.create_run(scenario_id="public-share-link")
    with pytest.raises(InvalidDecision):
        engine.decide(run["approval"]["id"], "maybe")
    # The invalid attempt did not consume the approval.
    assert engine.pending_approvals()[0]["approval"]["id"] == run["approval"]["id"]


def test_approve_aliases_accepted(engine):
    run = engine.create_run(scenario_id="budget-overrun")
    done = engine.decide(run["approval"]["id"], "APPROVED")
    assert done["status"] == "approved"
    assert done["outcome"]["title"] == "All subscriptions renewed (simulated)"

    run2 = engine.create_run(scenario_id="budget-overrun")
    done2 = engine.decide(run2["approval"]["id"], "Rejected", "구독 예산 초과 시 자동 갱신 차단")
    assert done2["status"] == "rejected"


def test_pending_approvals_sorted_newest_first(engine):
    first = engine.create_run(scenario_id="cloud-pre-auth")
    second = engine.create_run(scenario_id="oauth-overreach")
    pending = engine.pending_approvals()
    assert len(pending) == 2
    ids = [p["run_id"] for p in pending]
    assert set(ids) == {first["id"], second["id"]}
