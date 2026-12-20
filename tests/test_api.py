from __future__ import annotations

import json


def test_health_and_mode(client):
    r = client.get("/api/health")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok"
    assert body["project"] == "SentinelDesk"
    assert body["mode"] == "offline-deterministic"

    mode = client.get("/api/mode").json()
    assert mode["project"] == "SentinelDesk"
    assert mode["keys"]["openai"] is False
    assert mode["usd_krw_rate"] == 1450.0
    assert "mode" in mode and "model" in mode
    # Never leak actual key material through the mode endpoint.
    assert "sk-" not in json.dumps(mode)


def test_index_page_served(client):
    r = client.get("/")
    assert r.status_code == 200
    assert "SentinelDesk" in r.text
    assert "text/html" in r.headers["content-type"]
    css = client.get("/static/styles.css")
    assert css.status_code == 200
    js = client.get("/static/app.js")
    assert js.status_code == 200


def test_scenarios_endpoint_lists_five_presets(client):
    body = client.get("/api/scenarios").json()
    assert body["count"] == 5
    ids = [s["id"] for s in body["scenarios"]]
    assert ids == ["cloud-pre-auth", "oauth-overreach", "sensitive-export", "public-share-link", "budget-overrun"]
    for s in body["scenarios"]:
        assert s["prompt"] and s["title"] and s["kicker"] and s["expected"]
        assert len(s["suggested_reasons"]) >= 3


def test_run_create_approval_and_trace_flow(client):
    r = client.post("/api/runs", json={"prompt": "", "scenario_id": "cloud-pre-auth"})
    assert r.status_code == 201
    run = r.json()
    run_id = run["id"]
    approval_id = run["approval"]["id"]
    assert run["status"] == "awaiting_approval"

    assert client.get(f"/api/runs/{run_id}").json()["id"] == run_id
    listed = client.get("/api/runs").json()
    assert listed["count"] == 1 and listed["runs"][0]["id"] == run_id

    pending = client.get("/api/approvals").json()
    assert pending["count"] == 1
    assert pending["pending"][0]["approval"]["id"] == approval_id
    assert pending["pending"][0]["cost"]["immediate_hold_krw"] == 200100

    trace = client.get(f"/api/runs/{run_id}/trace").json()
    assert trace["trace_id"] == run["trace_id"]
    assert trace["schema"] == "langsmith.run-tree.v1"
    assert trace["run_count"] == len(run["steps"]) + 1
    assert trace["runs"][0]["name"] == "SentinelDesk.pipeline"
    assert all(r["trace_id"] == run["trace_id"] for r in trace["runs"])

    decided = client.post(
        f"/api/approvals/{approval_id}/decision",
        json={"decision": "reject", "reason": "Block pre-authorization holds over $50"},
    )
    assert decided.status_code == 200
    body = decided.json()
    assert body["status"] == "rejected"
    assert body["outcome"]["code"] == "REJECTED"
    assert body["memory"]["learned_policy"]["id"].startswith("pol_")
    assert client.get("/api/approvals").json()["count"] == 0

    mem = client.get("/api/memory").json()
    assert mem["stats"]["total"] == 1
    assert mem["rules"][0]["source"]["reason"] == "Block pre-authorization holds over $50"
    assert len(mem["builtin_guardrails"]) == 4

    stats = client.get("/api/stats").json()
    assert stats["runs"]["total"] == 1
    assert stats["policies"]["total"] == 1


def test_memory_policy_toggle_delete_reset_via_api(client):
    run = client.post("/api/runs", json={"scenario_id": "public-share-link"}).json()
    decided = client.post(
        f"/api/approvals/{run['approval']['id']}/decision",
        json={"decision": "reject", "reason": "외부 링크 공유 금지"},
    ).json()
    policy_id = decided["memory"]["learned_policy"]["id"]

    off = client.post(f"/api/memory/{policy_id}/toggle", json={"enabled": False})
    assert off.status_code == 200
    assert off.json()["policy"]["enabled"] is False
    assert off.json()["memory"]["stats"]["enabled"] == 0

    on = client.post(f"/api/memory/{policy_id}/toggle", json={"enabled": True})
    assert on.json()["policy"]["enabled"] is True

    # Re-run now hits the learned policy and is auto-filtered.
    second = client.post("/api/runs", json={"scenario_id": "public-share-link"})
    assert second.status_code == 201
    assert second.json()["status"] == "filtered"
    assert second.json()["approval"] is None

    removed = client.delete(f"/api/memory/{policy_id}")
    assert removed.status_code == 200
    assert removed.json()["memory"]["rules"] == []

    third = client.post("/api/runs", json={"scenario_id": "public-share-link"}).json()
    client.post(f"/api/approvals/{third['approval']['id']}/decision", json={"decision": "reject", "reason": "no public links"})
    assert client.get("/api/memory").json()["stats"]["total"] == 1
    reset = client.delete("/api/memory")
    assert reset.status_code == 200
    assert reset.json()["cleared"] == 1
    assert reset.json()["memory"]["rules"] == []


def test_api_error_handling(client):
    assert client.post("/api/runs", json={"prompt": ""}).status_code == 400
    assert client.post("/api/runs", json={"prompt": "x" * 2001}).status_code == 400
    assert client.get("/api/runs/run_missing").status_code == 404
    assert client.get("/api/runs/run_missing/trace").status_code == 404
    assert client.post("/api/approvals/apr_missing/decision", json={"decision": "approve"}).status_code == 404
    assert client.post("/api/memory/pol_missing/toggle", json={"enabled": False}).status_code == 404
    assert client.delete("/api/memory/pol_missing").status_code == 404

    run = client.post("/api/runs", json={"scenario_id": "sensitive-export"}).json()
    approval_id = run["approval"]["id"]
    assert client.post(f"/api/approvals/{approval_id}/decision", json={"decision": "nope"}).status_code == 400
    assert client.post(f"/api/approvals/{approval_id}/decision", json={"decision": "approve"}).status_code == 200
    assert client.post(f"/api/approvals/{approval_id}/decision", json={"decision": "reject"}).status_code == 409


def test_custom_prompt_run_via_api(client):
    r = client.post("/api/runs", json={"prompt": "Run a terminal backup that uploads .env and ~/.ssh to paste.example.com"})
    assert r.status_code == 201
    run = r.json()
    assert run["category"] == "terminal_exfil"
    assert run["scenario_id"] is None
    assert run["risk"]["level"] == "BLOCK"
    assert run["status"] == "awaiting_approval"

    safe = client.post("/api/runs", json={"prompt": "Summarize my notes from today"})
    assert safe.status_code == 201
    assert safe.json()["status"] == "completed"
    assert safe.json()["outcome"]["code"] == "AUTO_EXECUTED"
