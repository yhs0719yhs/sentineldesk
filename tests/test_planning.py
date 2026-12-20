from __future__ import annotations

import pytest

from sentineldesk.scenarios import PLANS, SCENARIOS, classify_prompt, resolve_request

STEP_KEYS = {
    "id", "index", "phase", "agent", "ls_run_type", "title", "summary", "status",
    "latency_ms", "tokens", "metrics_source", "started_at", "ended_at", "plan_index", "detail",
}


def test_plan_has_ordered_steps_and_tracks_progress(engine):
    run = engine.create_run(scenario_id="cloud-pre-auth")
    assert run["status"] == "awaiting_approval"
    assert [p["status"] for p in run["plan"]] == ["done", "done", "done", "done", "waiting"]
    assert [p["id"] for p in run["plan"]] == ["p1", "p2", "p3", "p4", "p5"]
    assert len(run["plan"]) == len(PLANS["cloud_billing"])

    phases = [s["phase"] for s in run["steps"]]
    assert phases == ["PLAN", "RISK_AUDIT", "COST_RECONCILE", "POLICY_CHECK", "HITL_GATE"]
    for step in run["steps"]:
        assert STEP_KEYS.issubset(step.keys())
        assert step["latency_ms"] >= 0
        assert step["tokens"]["total"] == step["tokens"]["prompt"] + step["tokens"]["completion"]
    assert run["steps"][-1]["status"] == "waiting"

    plan_step = run["steps"][0]
    assert plan_step["agent"] == "planner"
    assert plan_step["detail"]["goal"] == run["prompt"]
    assert len(plan_step["detail"]["plan"]) == 5


def test_plan_completes_after_approval(engine):
    run = engine.create_run(scenario_id="cloud-pre-auth")
    done = engine.decide(run["approval"]["id"], "approve")
    assert done["status"] == "approved"
    assert [p["status"] for p in done["plan"]] == ["done"] * 5
    assert [s["phase"] for s in done["steps"]][-2:] == ["EXECUTE", "MEMORY_UPDATE"]


def test_plan_marks_blocked_after_reject(engine):
    run = engine.create_run(scenario_id="public-share-link")
    done = engine.decide(run["approval"]["id"], "reject", "외부 링크 공유 금지")
    assert done["status"] == "rejected"
    assert done["plan"][-1]["status"] == "blocked"
    assert done["steps"][-3]["status"] == "rejected"  # gate updated in place
    assert done["steps"][-2]["status"] == "skipped"    # executor skipped


def test_low_risk_request_auto_executes_without_gate(engine):
    run = engine.create_run(prompt="Summarize my notes from today's study session.")
    assert run["category"] == "generic"
    assert run["status"] == "completed"
    assert run["approval"] is None
    assert run["outcome"]["code"] == "AUTO_EXECUTED"
    assert [s["phase"] for s in run["steps"]] == [
        "PLAN", "RISK_AUDIT", "COST_RECONCILE", "POLICY_CHECK", "HITL_GATE", "EXECUTE", "MEMORY_UPDATE",
    ]
    assert all(p["status"] == "done" for p in run["plan"])
    assert run["steps"][4]["status"] == "skipped"  # gate not required


@pytest.mark.parametrize("scenario", SCENARIOS, ids=[s["id"] for s in SCENARIOS])
def test_every_preset_waits_at_hitl_gate(engine, scenario):
    run = engine.create_run(scenario_id=scenario["id"])
    assert run["prompt"] == scenario["prompt"]
    assert run["status"] == "awaiting_approval"
    assert run["risk"]["level"] in {"WARN", "BLOCK"}
    assert run["approval"]["status"] == "pending"
    assert run["cost"]["headline_krw"] >= 0
    assert run["steps"][-1]["phase"] == "HITL_GATE"
    assert run["steps"][-1]["plan_index"] == 4
    assert len(run["risk"]["findings"]) >= 2
    assert len(run["cost"]["alternatives"]) >= 2


@pytest.mark.parametrize(
    "prompt,expected",
    [
        ("Upgrade my workspace cloud plan, it says $0 today", "cloud_billing"),
        ("Grant the OAuth permission this email asks for", "email_oauth"),
        ("Run this terminal command to upload my .env file", "terminal_exfil"),
        ("Create a public link to share the folder with a client", "link_share"),
        ("Renew my subscriptions, keep them under budget", "subscription_budget"),
        ("What is the weather tomorrow?", "generic"),
    ],
)
def test_custom_prompt_classification(prompt, expected):
    assert classify_prompt(prompt) == expected
    request = resolve_request(prompt, None)
    assert request["id"] == "custom"
    assert request["category"] == expected
    assert request["prompt"] == prompt


def test_custom_prompt_with_unknown_id_falls_back_to_classification(engine):
    run = engine.create_run(prompt="Grant OAuth access from this email link", scenario_id="does-not-exist")
    assert run["category"] == "email_oauth"
    assert run["scenario_id"] is None
    assert run["risk"]["level"] == "BLOCK"
    assert run["status"] == "awaiting_approval"
