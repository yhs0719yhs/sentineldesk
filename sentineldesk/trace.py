"""LangSmith-compatible trace export.

Every run (offline or live) can be exported as a LangSmith run tree: a list of
runs carrying ``id``, ``trace_id``, ``parent_run_id``, ``dotted_order``,
``run_type``, timings, inputs/outputs and ``extra.metadata`` (tokens, latency,
phase). The schema mirrors what the LangSmith SDK stores, so the same payload
can be posted to ``POST /runs`` or inspected locally without a key.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any


def _parse_iso(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def _compact(ts: datetime) -> str:
    return ts.strftime("%Y%m%dT%H%M%S%fZ")


def _compact_from_iso(value: str) -> str:
    try:
        return _compact(_parse_iso(value))
    except Exception:
        return _compact(datetime.utcnow())


def step_uuid(trace_id: str, step_id: str) -> str:
    """Deterministic UUID for a step within a trace."""
    return uuid.uuid5(uuid.NAMESPACE_URL, f"sentineldesk:{trace_id}:{step_id}").hex


def build_langsmith_trace(run: dict[str, Any]) -> dict[str, Any]:
    """Build a LangSmith-compatible run tree for a SentinelDesk run."""
    trace_id = run["trace_id"]
    root_id = run["run_uuid"]
    root_start = run["created_at"]
    root_end = run.get("updated_at") or root_start
    root_order = f"{_compact_from_iso(root_start)}.{root_id}"

    totals = run.get("totals", {})
    status = run.get("status", "completed")
    root_status = "pending" if status == "awaiting_approval" else "success"
    if status in {"rejected", "filtered", "blocked"}:
        root_status = "success"  # the pipeline itself succeeded; the action was blocked

    runs: list[dict[str, Any]] = [
        {
            "id": root_id,
            "trace_id": trace_id,
            "parent_run_id": None,
            "dotted_order": root_order,
            "name": "SentinelDesk.pipeline",
            "run_type": "chain",
            "start_time": root_start,
            "end_time": root_end if root_status == "success" else None,
            "inputs": {
                "prompt": run.get("prompt"),
                "scenario_id": run.get("scenario_id"),
                "category": run.get("category"),
            },
            "outputs": {
                "status": status,
                "risk_level": (run.get("risk") or {}).get("level"),
                "risk_score": (run.get("risk") or {}).get("score"),
                "outcome": run.get("outcome"),
                "learned_policy_id": ((run.get("memory") or {}).get("learned_policy") or {}).get("id"),
            },
            "extra": {
                "metadata": {
                    "ls_provider": "sentineldesk",
                    "ls_model_name": run.get("model"),
                    "engine_mode": run.get("engine_mode"),
                    "app": "SentinelDesk",
                    "tokens": {
                        "prompt": totals.get("tokens_prompt", 0),
                        "completion": totals.get("tokens_completion", 0),
                        "total": totals.get("tokens_total", 0),
                    },
                    "latency_ms_total": totals.get("latency_ms_total", 0),
                    "step_count": len(run.get("steps", [])),
                }
            },
            "tags": [
                "sentineldesk",
                "v0.1",
                f"status:{status}",
                f"risk:{(run.get('risk') or {}).get('level', 'UNKNOWN').lower()}",
                f"engine:{run.get('engine_mode', 'offline-deterministic')}",
            ],
            "status": root_status,
            "error": None,
        }
    ]

    for step in run.get("steps", []):
        suuid = step_uuid(trace_id, step["id"])
        started = step.get("started_at") or root_start
        ended = step.get("ended_at") or started
        order = f"{root_order}.{_compact_from_iso(started)}.{suuid}"
        step_status = step.get("status", "done")
        ls_status = "pending" if step_status == "waiting" else "success"
        if step_status in {"blocked", "rejected", "filtered"}:
            ls_status = "success"  # intervention completed successfully
        tokens = step.get("tokens") or {}
        metadata = {
            "ls_provider": "sentineldesk",
            "ls_model_name": run.get("model"),
            "phase": step.get("phase"),
            "agent": step.get("agent"),
            "step_status": step_status,
            "latency_ms": step.get("latency_ms", 0),
            "tokens": tokens,
            "metrics_source": step.get("metrics_source", "deterministic"),
            "engine_mode": run.get("engine_mode"),
        }
        if step.get("fallback_reason"):
            metadata["fallback_reason"] = step["fallback_reason"]
        runs.append(
            {
                "id": suuid,
                "trace_id": trace_id,
                "parent_run_id": root_id,
                "dotted_order": order,
                "name": f"{step.get('agent', 'agent')}.{step.get('phase', 'STEP').lower()}",
                "run_type": step.get("ls_run_type", "chain"),
                "start_time": started,
                "end_time": ended if ls_status == "success" else None,
                "inputs": {
                    "title": step.get("title"),
                    "summary": step.get("summary"),
                    "prompt": run.get("prompt"),
                    "scenario_id": run.get("scenario_id"),
                },
                "outputs": {
                    "status": step_status,
                    "summary": step.get("summary"),
                    "detail": step.get("detail") or {},
                },
                "extra": {"metadata": metadata},
                "tags": [
                    "sentineldesk",
                    str(step.get("phase", "")).lower(),
                    f"agent:{step.get('agent', '')}",
                    f"status:{step_status}",
                ],
                "status": ls_status,
                "error": None,
            }
        )

    return {
        "schema": "langsmith.run-tree.v1",
        "trace_id": trace_id,
        "root_run_id": root_id,
        "run_count": len(runs),
        "runs": runs,
    }
