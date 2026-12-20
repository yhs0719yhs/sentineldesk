"""Live Deep Agents / LangChain / LangSmith pipeline (optional).

Activated automatically when ``OPENAI_API_KEY`` or ``ANTHROPIC_API_KEY`` is
present (or when ``SENTINEL_ENGINE=live``). The live pipeline uses LangChain's
``create_deep_agent`` with three specialised subagents — ``risk_auditor``,
``cost_reconciler`` and ``memory_keeper`` — and wraps the invocation in a
LangSmith trace when ``LANGSMITH_API_KEY`` is configured.

The orchestration returns the same narrative schema as the deterministic
offline engine. Numeric reconciliation (KRW conversion, thresholds) stays
deterministic so approvals always show auditable figures; the live model
contributes plan wording, findings and recommendations. Any import, network or
parsing failure raises :class:`LiveEngineError`, which the engine catches to
fall back to the offline engine with ``engine_mode = "offline-fallback"``.
"""

from __future__ import annotations

import json
import os
import re
import time
from typing import Any

from .config import keys_status, langsmith_enabled, live_model_name

ORCHESTRATOR_PROMPT = """You are SentinelDesk, a security desk that sits between a user's personal AI
agent and risky actions (payments, email/OAuth grants, terminal commands, file sharing, subscriptions).
You never execute actions yourself. You coordinate three subagents and return ONE JSON object only.

Workflow:
1. Decompose the request into 3-6 ordered plan steps.
2. Delegate to `risk_auditor` to find hidden pre-authorization holds, auto-renewals, phishing/OAuth
   scope overreach, sensitive path exfiltration and budget overruns.
3. Delegate to `cost_reconciler` to verify the true USD/KRW totals and cheaper or safer alternatives.
4. Delegate to `memory_keeper` to check the learned policies provided in the payload.

Return strict JSON with this shape:
{
  "plan": ["step 1", "step 2", "..."],
  "risk": {
    "level": "SAFE|NOTICE|WARN|BLOCK",
    "score": 0-100,
    "headline": "short title",
    "summary": "one or two sentences",
    "recommended_action": "what the human should do",
    "findings": [{"code":"R-01","severity":"HIGH|MEDIUM|LOW|INFO","label":"...","text":"...","evidence":"..."}]
  },
  "cost": {"recommendation": "...", "exposure_note": "..."}
}
Do not wrap the JSON in prose."""

RISK_PROMPT = """You are `risk_auditor`, a subagent of SentinelDesk. Inspect the request context for:
hidden pre-authorization holds, auto-renewing commitments, lookalike senders and excessive OAuth scopes,
credential paths (~/.ssh, ~/.aws, .env) sent to external hosts, public link sharing of confidential files,
and subscription renewals that exceed budget. Quote concrete evidence from the payload. Be concise."""

COST_PROMPT = """You are `cost_reconciler`, a subagent of SentinelDesk. Verify totals in USD and KRW using
the provided rate, flag budget overruns, and recommend the cheapest or safest alternative that resolves the
risk. Never invent prices that are not in the payload."""

MEMORY_PROMPT = """You are `memory_keeper`, a subagent of SentinelDesk. Compare the request against the learned
policies in the payload. If a policy already matches, say so and state that the action must be pre-blocked with
zero human prompts. If nothing matches, say that baseline guardrails apply."""

SUBAGENT_SPECS = [
    {
        "name": "risk_auditor",
        "description": "Audits a request for hidden fees, phishing/OAuth overreach, sensitive path egress and budget risk.",
        "system_prompt": RISK_PROMPT,
    },
    {
        "name": "cost_reconciler",
        "description": "Reconciles true USD/KRW costs and finds cheaper or safer alternatives.",
        "system_prompt": COST_PROMPT,
    },
    {
        "name": "memory_keeper",
        "description": "Checks learned long-term policies and applies them to the current request.",
        "system_prompt": MEMORY_PROMPT,
    },
]


class LiveEngineError(RuntimeError):
    """Raised when the live pipeline cannot produce a usable result."""


def build_deep_agent(model: str | None = None, environ: dict | None = None):
    """Create the LangChain Deep Agent used by the live pipeline."""
    from deepagents import create_deep_agent  # lazy import

    env = os.environ if environ is None else environ
    model_name = model or live_model_name(env)
    return create_deep_agent(
        model=model_name,
        tools=[],
        system_prompt=ORCHESTRATOR_PROMPT,
        subagents=SUBAGENT_SPECS,
        name="sentineldesk",
    )


def _extract_text(result: Any) -> str:
    """Pull the final assistant text out of a LangGraph/Deep Agents result."""
    if isinstance(result, str):
        return result
    if not isinstance(result, dict):
        return str(result)
    structured = result.get("structured_response")
    if structured:
        return json.dumps(structured, ensure_ascii=False)
    messages = result.get("messages") or []
    for message in reversed(messages):
        content = getattr(message, "content", None)
        if content is None and isinstance(message, dict):
            content = message.get("content")
        if isinstance(content, str) and content.strip():
            return content
        if isinstance(content, list):
            parts = []
            for block in content:
                if isinstance(block, str):
                    parts.append(block)
                elif isinstance(block, dict) and block.get("type") == "text":
                    parts.append(str(block.get("text", "")))
            text = "\n".join(p for p in parts if p).strip()
            if text:
                return text
    return ""


def _extract_usage(result: Any) -> tuple[int, int]:
    """Extract (prompt_tokens, completion_tokens) from the final AI message."""
    if not isinstance(result, dict):
        return 0, 0
    messages = result.get("messages") or []
    for message in reversed(messages):
        usage = getattr(message, "usage_metadata", None)
        if not usage and isinstance(message, dict):
            usage = message.get("usage_metadata")
        if isinstance(usage, dict) and usage:
            prompt = int(usage.get("input_tokens", usage.get("prompt_tokens", 0)) or 0)
            completion = int(usage.get("output_tokens", usage.get("completion_tokens", 0)) or 0)
            if prompt or completion:
                return prompt, completion
        response_meta = getattr(message, "response_metadata", None)
        if not response_meta and isinstance(message, dict):
            response_meta = message.get("response_metadata")
        if isinstance(response_meta, dict):
            token_usage = response_meta.get("token_usage") or response_meta.get("usage") or {}
            if isinstance(token_usage, dict) and token_usage:
                prompt = int(token_usage.get("prompt_tokens", token_usage.get("input_tokens", 0)) or 0)
                completion = int(token_usage.get("completion_tokens", token_usage.get("output_tokens", 0)) or 0)
                if prompt or completion:
                    return prompt, completion
    return 0, 0


def parse_json_object(text: str) -> dict[str, Any]:
    """Parse a JSON object from model text, tolerating markdown fences."""
    if not text:
        raise LiveEngineError("empty model response")
    cleaned = text.strip()
    fence = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", cleaned, re.S)
    if fence:
        cleaned = fence.group(1)
    else:
        start = cleaned.find("{")
        end = cleaned.rfind("}")
        if start != -1 and end != -1 and end > start:
            cleaned = cleaned[start : end + 1]
    try:
        data = json.loads(cleaned)
    except json.JSONDecodeError as exc:
        raise LiveEngineError(f"model did not return JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise LiveEngineError("model JSON is not an object")
    return data


class LiveDeepAgentsPipeline:
    """Thin wrapper that invokes the Deep Agent and returns normalized output."""

    def __init__(self, environ: dict | None = None, model: str | None = None, agent: Any | None = None):
        self.environ = os.environ if environ is None else environ
        self.model = model or live_model_name(self.environ)
        self._agent = agent
        self._owns_agent = agent is None

    def _get_agent(self):
        if self._agent is None:
            self._agent = build_deep_agent(self.model, self.environ)
            self._owns_agent = True
        return self._agent

    def analyze(
        self,
        request: dict[str, Any],
        learned_policies: list[dict[str, Any]],
        *,
        rate: float,
    ) -> dict[str, Any]:
        """Invoke the Deep Agent and return ``{plan, risk, cost, usage}``."""
        agent = self._get_agent()
        payload = {
            "prompt": request.get("prompt"),
            "category": request.get("category"),
            "tool_call": request.get("tool_call"),
            "context": request.get("context", {}),
            "usd_krw_rate": rate,
            "learned_policies": [
                {"id": p.get("id"), "title": p.get("title"), "action": p.get("action"), "mode": p.get("mode")}
                for p in learned_policies
            ],
        }
        message = {"messages": [{"role": "user", "content": json.dumps(payload, ensure_ascii=False)}]}
        started = time.perf_counter()
        try:
            result = self._invoke(agent, message, payload)
        except Exception as exc:  # network / auth / provider errors
            raise LiveEngineError(f"live invocation failed: {type(exc).__name__}: {exc}") from exc
        latency_ms = max(1, int((time.perf_counter() - started) * 1000))

        text = _extract_text(result)
        data = parse_json_object(text)
        prompt_tokens, completion_tokens = _extract_usage(result)
        if not (prompt_tokens or completion_tokens):
            # Estimate when the provider does not report usage metadata.
            payload_chars = len(json.dumps(payload, ensure_ascii=False)) + len(ORCHESTRATOR_PROMPT)
            prompt_tokens = max(64, payload_chars // 4)
            completion_tokens = max(32, len(text) // 4)

        risk = data.get("risk")
        cost = data.get("cost")
        plan = data.get("plan")
        if not isinstance(risk, dict):
            raise LiveEngineError("model response missing risk object")
        return {
            "plan": plan if isinstance(plan, list) else None,
            "risk": risk,
            "cost": cost if isinstance(cost, dict) else {},
            "usage": {
                "latency_ms": latency_ms,
                "prompt_tokens": int(prompt_tokens),
                "completion_tokens": int(completion_tokens),
            },
            "raw_text": text,
        }

    def _invoke(self, agent: Any, message: dict[str, Any], payload: dict[str, Any]) -> Any:
        if not langsmith_enabled(self.environ):
            return agent.invoke(message)

        os.environ.setdefault("LANGSMITH_TRACING", "true")
        os.environ.setdefault("LANGSMITH_API_KEY", self.environ["LANGSMITH_API_KEY"])
        if self.environ.get("LANGSMITH_PROJECT"):
            os.environ.setdefault("LANGSMITH_PROJECT", self.environ["LANGSMITH_PROJECT"])
        os.environ.setdefault("LANGSMITH_ENDPOINT", self.environ.get("LANGSMITH_ENDPOINT", "https://api.smith.langchain.com"))
        try:
            from langsmith import trace
        except Exception:
            return agent.invoke(message)

        with trace(
            "SentinelDesk.deep_agents",
            run_type="chain",
            inputs={"prompt": payload.get("prompt"), "category": payload.get("category")},
            metadata={"ls_model_name": self.model, "app": "SentinelDesk"},
        ) as rt:
            result = agent.invoke(message)
            rt.end(outputs={"excerpt": _extract_text(result)[:2000]})
            return result


def normalize_live_risk(live_risk: dict[str, Any], base_risk: dict[str, Any]) -> dict[str, Any]:
    """Overlay live narrative fields on the deterministic risk schema.

    Numeric thresholds and scoring stay deterministic so the UI always shows
    auditable figures; only narrative fields and findings are taken from the
    live model when they are well-formed.
    """
    merged = dict(base_risk)
    if not isinstance(live_risk, dict):
        return merged
    if isinstance(live_risk.get("headline"), str) and live_risk["headline"].strip():
        merged["headline"] = live_risk["headline"].strip()
    if isinstance(live_risk.get("summary"), str) and live_risk["summary"].strip():
        merged["summary"] = live_risk["summary"].strip()
    if isinstance(live_risk.get("recommended_action"), str) and live_risk["recommended_action"].strip():
        merged["recommended_action"] = live_risk["recommended_action"].strip()

    findings = live_risk.get("findings")
    if isinstance(findings, list) and findings:
        clean: list[dict[str, Any]] = []
        for i, f in enumerate(findings):
            if not isinstance(f, dict):
                continue
            if not f.get("text"):
                continue
            clean.append({
                "code": str(f.get("code") or f"R-{i + 1:02d}"),
                "severity": str(f.get("severity") or "INFO").upper(),
                "label": str(f.get("label") or "Finding"),
                "text": str(f.get("text") or ""),
                "evidence": str(f.get("evidence") or ""),
            })
        if clean:
            merged["findings"] = clean

    # The deterministic level is authoritative, but if the model raises the
    # level we honour the safer verdict.
    level = str(live_risk.get("level") or "").upper()
    order = {"SAFE": 0, "NOTICE": 1, "WARN": 2, "BLOCK": 3}
    if level in order and order[level] > order.get(base_risk.get("level", "SAFE"), 0):
        merged["level"] = level
        merged["score"] = max(int(base_risk.get("score", 0)), int(live_risk.get("score", 0) or 0))
    merged["narrative_source"] = "langchain-live"
    return merged


def normalize_live_cost(live_cost: dict[str, Any], base_cost: dict[str, Any]) -> dict[str, Any]:
    """Overlay live narrative fields on the deterministic cost schema."""
    merged = dict(base_cost)
    if not isinstance(live_cost, dict):
        return merged
    for key in ("recommendation", "exposure_note", "summary"):
        value = live_cost.get(key)
        if isinstance(value, str) and value.strip():
            merged[key] = value.strip()
    merged["narrative_source"] = "langchain-live"
    return merged


def build_live_pipeline_if_available(environ: dict | None = None) -> LiveDeepAgentsPipeline | None:
    """Return a live pipeline when provider keys exist, otherwise ``None``."""
    env = os.environ if environ is None else environ
    if not keys_status(env).any_llm:
        return None
    return LiveDeepAgentsPipeline(env)


__all__ = [
    "LiveDeepAgentsPipeline",
    "LiveEngineError",
    "ORCHESTRATOR_PROMPT",
    "SUBAGENT_SPECS",
    "build_deep_agent",
    "normalize_live_risk",
    "normalize_live_cost",
    "parse_json_object",
]
