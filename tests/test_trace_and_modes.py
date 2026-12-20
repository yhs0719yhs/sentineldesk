from __future__ import annotations

import json

from sentineldesk.config import keys_status, langsmith_enabled, select_engine_mode
from sentineldesk.engine import SentinelEngine
from sentineldesk.live_pipeline import (
    LiveDeepAgentsPipeline,
    LiveEngineError,
    normalize_live_cost,
    normalize_live_risk,
    parse_json_object,
)
from sentineldesk.trace import build_langsmith_trace


def _keys(obj):
    if isinstance(obj, dict):
        return {k: _keys(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_keys(obj[0])] if obj else []
    return type(obj).__name__


def test_select_engine_mode_matrix():
    assert select_engine_mode({}) == "offline-deterministic"
    assert select_engine_mode({"OPENAI_API_KEY": "sk-x"}) == "langchain-live"
    assert select_engine_mode({"ANTHROPIC_API_KEY": "sk-ant"}) == "langchain-live"
    assert select_engine_mode({"OPENAI_API_KEY": "sk-x", "SENTINEL_ENGINE": "offline"}) == "offline-deterministic"
    assert select_engine_mode({"SENTINEL_ENGINE": "live"}) == "langchain-live"
    assert select_engine_mode({"LANGSMITH_API_KEY": "lsv2-x"}) == "offline-deterministic"
    assert keys_status({"OPENAI_API_KEY": "a", "ANTHROPIC_API_KEY": "", "LANGSMITH_API_KEY": "b"}).public() == {
        "openai": True, "anthropic": False, "langsmith": True, "any_llm": True,
    }
    assert langsmith_enabled({"LANGSMITH_API_KEY": "lsv2-x"}) is True
    assert langsmith_enabled({"LANGSMITH_API_KEY": "lsv2-x", "LANGSMITH_TRACING": "false"}) is False
    assert langsmith_enabled({}) is False


def test_offline_run_has_complete_trace_schema(engine):
    run = engine.create_run(scenario_id="cloud-pre-auth")
    trace = engine.get_trace(run["id"])
    assert trace["root_run_id"] == run["run_uuid"]
    assert trace["trace_id"] == run["trace_id"]
    assert len(trace["trace_id"]) == 32
    assert trace["run_count"] == len(run["steps"]) + 1

    ids = {r["id"] for r in trace["runs"]}
    assert len(ids) == trace["run_count"]  # ids are unique
    root = trace["runs"][0]
    for required in ("id", "trace_id", "parent_run_id", "dotted_order", "name", "run_type",
                     "start_time", "end_time", "inputs", "outputs", "extra", "tags", "status"):
        assert required in root
    assert root["parent_run_id"] is None
    assert root["status"] == "pending"  # awaiting approval
    assert root["extra"]["metadata"]["engine_mode"] == "offline-deterministic"
    assert root["extra"]["metadata"]["tokens"]["total"] == run["totals"]["tokens_total"]

    for item in trace["runs"][1:]:
        assert item["parent_run_id"] == root["id"]
        assert item["trace_id"] == run["trace_id"]
        assert item["dotted_order"].startswith(root["dotted_order"] + ".")
        assert item["run_type"] in {"chain", "llm", "tool", "retriever"}
        assert item["extra"]["metadata"]["phase"] in {
            "PLAN", "RISK_AUDIT", "COST_RECONCILE", "POLICY_CHECK", "HITL_GATE", "EXECUTE", "MEMORY_UPDATE",
        }
        assert item["extra"]["metadata"]["latency_ms"] >= 0
        assert "total" in item["extra"]["metadata"]["tokens"]
    assert trace["runs"][-1]["status"] == "pending"

    done = engine.decide(run["approval"]["id"], "reject", "Block pre-authorization holds over $50")
    trace2 = engine.get_trace(done["id"])
    assert trace2["runs"][0]["status"] == "success"
    assert trace2["runs"][0]["end_time"] is not None
    assert trace2["run_count"] == len(done["steps"]) + 1
    assert all(r["status"] in {"success", "pending", "error"} for r in trace2["runs"])


def test_trace_step_ids_are_deterministic_within_trace(engine):
    run = engine.create_run(scenario_id="oauth-overreach")
    t1 = build_langsmith_trace(run)
    t2 = build_langsmith_trace(run)
    assert [r["id"] for r in t1["runs"]] == [r["id"] for r in t2["runs"]]


def test_offline_metrics_are_deterministic_for_same_scenario(tmp_path):
    kwargs = dict(memory_path=tmp_path / "m.json", traces_dir=tmp_path / "t", environ={})
    r1 = SentinelEngine(**kwargs).create_run(scenario_id="budget-overrun")
    r2 = SentinelEngine(**kwargs).create_run(scenario_id="budget-overrun")
    assert [(s["latency_ms"], s["tokens"]["total"]) for s in r1["steps"]] == [
        (s["latency_ms"], s["tokens"]["total"]) for s in r2["steps"]
    ]
    assert r1["trace_id"] != r2["trace_id"]
    assert len(r1["trace_id"]) == 32


def test_live_fallback_when_pipeline_raises(tmp_path):
    class BrokenPipeline:
        model = "openai:gpt-4o-mini"

        def analyze(self, request, learned_policies, *, rate):
            raise LiveEngineError("network unreachable")

    engine = SentinelEngine(
        memory_path=tmp_path / "m.json", traces_dir=tmp_path / "t",
        environ={"OPENAI_API_KEY": "sk-test-dummy"}, live_pipeline=BrokenPipeline(),
    )
    run = engine.create_run(scenario_id="cloud-pre-auth")
    assert run["engine_mode"] == "offline-fallback"
    assert "LiveEngineError" in run["fallback_reason"]
    assert run["status"] == "awaiting_approval"
    assert run["risk"]["level"] == "BLOCK"
    assert run["steps"][0]["detail"]["fallback_reason"] == run["fallback_reason"]
    trace = engine.get_trace(run["id"])
    assert trace["runs"][0]["extra"]["metadata"]["engine_mode"] == "offline-fallback"


def test_live_pipeline_success_keeps_identical_schema(tmp_path):
    class FakePipeline:
        model = "openai:gpt-4o-mini"

        def analyze(self, request, learned_policies, *, rate):
            assert rate == 1450.0
            return {
                "plan": ["Inspect the offer", "Trace the hidden hold", "Compare safer plans", "Ask the human"],
                "risk": {
                    "level": "BLOCK", "score": 91,
                    "headline": "Live: hidden $138 hold found",
                    "summary": "Live audit found a hold and an annual lock-in.",
                    "recommended_action": "Reject the upgrade.",
                    "findings": [{"code": "L-01", "severity": "HIGH", "label": "Hold", "text": "Live finding text", "evidence": "Terms"}],
                },
                "cost": {"recommendation": "Live recommendation: pick monthly starter.", "exposure_note": "Live exposure note."},
                "usage": {"latency_ms": 1234, "prompt_tokens": 2100, "completion_tokens": 430},
            }

    offline_engine = SentinelEngine(
        memory_path=tmp_path / "m_off.json", traces_dir=tmp_path / "t_off", environ={},
    )
    live_engine = SentinelEngine(
        memory_path=tmp_path / "m_live.json", traces_dir=tmp_path / "t_live",
        environ={"OPENAI_API_KEY": "sk-test-dummy"}, live_pipeline=FakePipeline(),
    )
    offline = offline_engine.create_run(scenario_id="cloud-pre-auth")
    live = live_engine.create_run(scenario_id="cloud-pre-auth")

    assert live["engine_mode"] == "langchain-live"
    assert live["model"] == "openai:gpt-4o-mini"
    assert live["risk"]["headline"] == "Live: hidden $138 hold found"
    assert live["risk"]["findings"][0]["text"] == "Live finding text"
    assert live["risk"]["narrative_source"] == "langchain-live"
    assert live["cost"]["recommendation"] == "Live recommendation: pick monthly starter."
    assert live["cost"]["exposure_note"] == "Live exposure note."
    assert live["cost"]["headline_krw"] == 200100  # deterministic numbers preserved
    assert live["plan"][0]["text"] == "Inspect the offer"
    assert len(live["plan"]) == 4

    risk_step = next(s for s in live["steps"] if s["phase"] == "RISK_AUDIT")
    assert risk_step["metrics_source"] == "measured"
    assert risk_step["latency_ms"] == 1234
    assert risk_step["tokens"] == {"prompt": 2100, "completion": 430, "total": 2530}

    # Same schema, offline vs live
    assert set(live.keys()) == set(offline.keys())
    assert _keys(live["risk"]) == _keys(offline["risk"])
    assert _keys(live["cost"]) == _keys(offline["cost"])
    assert _keys(live["steps"][0]) == _keys(offline["steps"][0])
    assert _keys(live["approval"]) == _keys(offline["approval"])


def test_normalizers_ignore_malformed_live_payloads():
    base_risk = {"level": "WARN", "score": 64, "headline": "base", "summary": "base", "recommended_action": "base",
                 "findings": [{"code": "R-01", "severity": "HIGH", "label": "x", "text": "y", "evidence": "z"}]}
    merged = normalize_live_risk({"headline": "  ", "findings": "not-a-list", "level": "BOGUS"}, base_risk)
    assert merged["headline"] == "base"
    assert merged["level"] == "WARN"
    assert merged["findings"] == base_risk["findings"]
    # A live verdict can only escalate the level, never downgrade it.
    merged2 = normalize_live_risk({"level": "SAFE", "score": 1}, base_risk)
    assert merged2["level"] == "WARN"
    merged3 = normalize_live_risk({"level": "BLOCK", "score": 95}, base_risk)
    assert merged3["level"] == "BLOCK" and merged3["score"] == 95

    base_cost = {"recommendation": "base", "exposure_note": "base", "summary": "base", "headline_krw": 10}
    merged_cost = normalize_live_cost({"recommendation": "live rec", "exposure_note": 42}, base_cost)
    assert merged_cost["recommendation"] == "live rec"
    assert merged_cost["exposure_note"] == "base"
    assert merged_cost["headline_krw"] == 10


def test_parse_json_object_tolerates_fences():
    obj = parse_json_object('Here you go:\n```json\n{"risk": {"level": "WARN"}, "plan": ["a", "b"]}\n```')
    assert obj["risk"]["level"] == "WARN"
    assert parse_json_object('prefix {"a": 1} suffix')["a"] == 1


def test_pipeline_invokes_agent_and_extracts_usage():
    class FakeMessage:
        content = '```json\n{"plan":["a","b"],"risk":{"level":"WARN","score":60},"cost":{}}\n```'
        usage_metadata = {"input_tokens": 111, "output_tokens": 222, "total_tokens": 333}

    class FakeAgent:
        def invoke(self, message):
            assert message["messages"][0]["role"] == "user"
            payload = json.loads(message["messages"][0]["content"])
            assert payload["prompt"] == "Do the thing"
            return {"messages": [FakeMessage()]}

    pipeline = LiveDeepAgentsPipeline(environ={"OPENAI_API_KEY": "sk-x"}, model="openai:gpt-4o-mini", agent=FakeAgent())
    result = pipeline.analyze(
        {"prompt": "Do the thing", "category": "generic", "tool_call": "x.y()", "context": {}},
        [], rate=1450.0,
    )
    assert result["plan"] == ["a", "b"]
    assert result["risk"]["level"] == "WARN"
    assert result["usage"]["prompt_tokens"] == 111
    assert result["usage"]["completion_tokens"] == 222
    assert result["usage"]["latency_ms"] >= 1


def test_engine_persists_run_json_to_traces_dir(tmp_path):
    traces = tmp_path / "traces"
    engine = SentinelEngine(memory_path=tmp_path / "m.json", traces_dir=traces, environ={})
    run = engine.create_run(scenario_id="public-share-link")
    path = traces / f"{run['id']}.json"
    assert path.exists()
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["id"] == run["id"]
    assert data["status"] == "awaiting_approval"
