"""SentinelDesk orchestration engine.

The engine implements the Deep Agents loop as a deterministic state machine so
that every run is reproducible and testable without API keys:

    PLAN → RISK_AUDIT → COST_RECONCILE → POLICY_CHECK → HITL_GATE → EXECUTE → MEMORY_UPDATE

WARN/BLOCK runs stop at ``HITL_GATE`` with ``status = "awaiting_approval"``.
Approve resumes execution; Reject writes a learned policy through the memory
keeper, and matching future runs are pre-filtered before the gate.
"""

from __future__ import annotations

import copy
import hashlib
import json
import os
import random
import threading
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

from .config import (
    DEFAULT_MODEL_OFFLINE,
    DEFAULT_USD_KRW,
    default_memory_path,
    default_traces_dir,
    keys_status,
    langsmith_enabled,
    live_model_name,
    select_engine_mode,
)
from .live_pipeline import (
    LiveDeepAgentsPipeline,
    LiveEngineError,
    build_live_pipeline_if_available,
    normalize_live_cost,
    normalize_live_risk,
)
from .memory import PolicyStore
from .policies import BASELINE_GUARDRAILS, build_policy
from .scenarios import CATEGORY_LABELS, PLANS, resolve_request, scenario_summaries
from .subagents import cost_reconciler, level_for_score, planner_plan, risk_auditor, simulate_execution
from .trace import build_langsmith_trace


class EngineError(Exception):
    """Base error for engine-level failures."""


class RunNotFound(EngineError, KeyError):
    pass


class ApprovalNotFound(EngineError, KeyError):
    pass


class ApprovalAlreadyResolved(EngineError):
    pass


class InvalidDecision(EngineError, ValueError):
    pass


# phase -> (latency_ms_range, prompt_tokens_range, completion_tokens_range)
_METRIC_RANGES: dict[str, tuple[tuple[int, int], tuple[int, int], tuple[int, int]]] = {
    "PLAN": ((180, 420), (380, 620), (220, 420)),
    "RISK_AUDIT": ((420, 760), (900, 1400), (320, 560)),
    "COST_RECONCILE": ((300, 600), (640, 980), (240, 420)),
    "POLICY_CHECK": ((90, 170), (160, 260), (60, 120)),
    "HITL_GATE": ((14, 32), (0, 0), (0, 0)),
    "EXECUTE": ((120, 260), (120, 260), (40, 100)),
    "MEMORY_UPDATE": ((70, 150), (120, 220), (60, 140)),
}

_AGENTS = {
    "PLAN": ("planner", "chain"),
    "RISK_AUDIT": ("risk_auditor", "llm"),
    "COST_RECONCILE": ("cost_reconciler", "llm"),
    "POLICY_CHECK": ("memory_keeper", "chain"),
    "HITL_GATE": ("hitl_gate", "chain"),
    "EXECUTE": ("executor", "tool"),
    "MEMORY_UPDATE": ("memory_keeper", "chain"),
}


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _parse(iso_text: str) -> datetime:
    return datetime.fromisoformat(iso_text.replace("Z", "+00:00"))


class SentinelEngine:
    """Stateful orchestrator + run store + approval queue."""

    def __init__(
        self,
        *,
        memory_path: str | Path | None = None,
        traces_dir: str | Path | None = None,
        usd_krw: float | None = None,
        environ: dict[str, str] | None = None,
        live_pipeline: LiveDeepAgentsPipeline | None = None,
        now_fn: Callable[[], datetime] | None = None,
    ):
        self.environ = dict(os.environ) if environ is None else environ
        self.rate = float(
            usd_krw
            if usd_krw is not None
            else self.environ.get("SENTINEL_USD_KRW", DEFAULT_USD_KRW)
        )
        self.memory_path = Path(memory_path) if memory_path else default_memory_path()
        self.traces_dir = Path(traces_dir) if traces_dir else default_traces_dir()
        self.policy_store = PolicyStore(self.memory_path)
        self._now_fn = now_fn or _utc_now
        self._lock = threading.RLock()
        self._runs: dict[str, dict[str, Any]] = {}
        self._approvals: dict[str, str] = {}  # approval_id -> run_id
        self._live_pipeline = live_pipeline
        self._live_pipeline_checked = live_pipeline is not None
        self._mode = select_engine_mode(self.environ)
        self._load_existing_runs()

    # ------------------------------------------------------------------ util
    def _now(self) -> datetime:
        return self._now_fn()

    def _now_iso(self) -> str:
        return _iso(self._now())

    def _get_live_pipeline(self) -> LiveDeepAgentsPipeline | None:
        if not self._live_pipeline_checked:
            if keys_status(self.environ).any_llm:
                self._live_pipeline = build_live_pipeline_if_available(self.environ)
            self._live_pipeline_checked = True
        return self._live_pipeline

    def _load_existing_runs(self) -> None:
        if not self.traces_dir.exists():
            return
        for path in sorted(self.traces_dir.glob("run_*.json")):
            try:
                run = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            if not isinstance(run, dict) or not run.get("id"):
                continue
            self._runs[run["id"]] = run
            approval = run.get("approval")
            if approval and approval.get("id"):
                self._approvals[approval["id"]] = run["id"]

    def _save_run(self, run: dict[str, Any]) -> None:
        self.traces_dir.mkdir(parents=True, exist_ok=True)
        path = self.traces_dir / f"{run['id']}.json"
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(run, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        tmp.replace(path)

    def _metrics(
        self, request: dict[str, Any], phase: str, index: int, *, live_usage: dict[str, Any] | None = None
    ) -> tuple[int, int, int, str]:
        seed = f"{request.get('id')}:{hashlib.sha1((request.get('prompt') or '').encode()).hexdigest()[:10]}:{phase}:{index}"
        if phase == "RISK_AUDIT" and live_usage:
            return (
                int(live_usage.get("latency_ms", 0)),
                int(live_usage.get("prompt_tokens", 0)),
                int(live_usage.get("completion_tokens", 0)),
                "measured",
            )
        rng = random.Random(seed)
        lat_r, p_r, c_r = _METRIC_RANGES.get(phase, ((100, 300), (120, 240), (40, 120)))
        latency = rng.randint(*lat_r)
        prompt = rng.randint(*p_r) if p_r[1] > 0 else 0
        completion = rng.randint(*c_r) if c_r[1] > 0 else 0
        return latency, prompt, completion, "deterministic"

    def _plan_index(self, category: str, phase: str, plan_len: int) -> int:
        if category == "generic":
            mapping = {"PLAN": 0, "RISK_AUDIT": 1, "COST_RECONCILE": 1, "POLICY_CHECK": 2,
                       "HITL_GATE": 3, "EXECUTE": 3, "MEMORY_UPDATE": 3}
        else:
            mapping = {"PLAN": 0, "RISK_AUDIT": 1, "COST_RECONCILE": 2, "POLICY_CHECK": 3,
                       "HITL_GATE": 4, "EXECUTE": 4, "MEMORY_UPDATE": 4}
        return max(0, min(plan_len - 1, mapping.get(phase, plan_len - 1)))

    def _append_step(
        self,
        run: dict[str, Any],
        request: dict[str, Any],
        *,
        phase: str,
        title: str,
        summary: str,
        status: str = "done",
        detail: dict[str, Any] | None = None,
        cursor: datetime,
        live_usage: dict[str, Any] | None = None,
        effective_phase: str | None = None,
    ) -> tuple[dict[str, Any], datetime]:
        metric_phase = effective_phase or phase
        latency, prompt_tok, completion_tok, source = self._metrics(
            request, metric_phase, len(run["steps"]) + 1, live_usage=live_usage
        )
        agent, ls_run_type = _AGENTS[phase]
        started = cursor
        ended = started + timedelta(milliseconds=latency)
        plan_index = self._plan_index(request.get("category", "generic"), phase, len(run["plan"]))
        step = {
            "id": f"step_{len(run['steps']) + 1:02d}",
            "index": len(run["steps"]) + 1,
            "phase": phase,
            "agent": agent,
            "ls_run_type": ls_run_type,
            "title": title,
            "summary": summary,
            "status": status,
            "latency_ms": latency,
            "tokens": {"prompt": prompt_tok, "completion": completion_tok, "total": prompt_tok + completion_tok},
            "metrics_source": source,
            "started_at": _iso(started),
            "ended_at": _iso(ended),
            "plan_index": plan_index,
            "detail": detail or {},
        }
        run["steps"].append(step)
        return step, ended

    def _recompute_totals(self, run: dict[str, Any]) -> None:
        steps = run.get("steps", [])
        run["totals"] = {
            "steps": len(steps),
            "latency_ms_total": sum(int(s.get("latency_ms", 0)) for s in steps),
            "tokens_prompt": sum(int((s.get("tokens") or {}).get("prompt", 0)) for s in steps),
            "tokens_completion": sum(int((s.get("tokens") or {}).get("completion", 0)) for s in steps),
            "tokens_total": sum(int((s.get("tokens") or {}).get("total", 0)) for s in steps),
        }

    def _sync_plan(self, run: dict[str, Any]) -> None:
        """Derive plan item statuses from the steps that map to each item."""
        plan = run.get("plan", [])
        category = run.get("category", "generic")
        # Highest-priority status per plan index.
        priority = ["blocked", "rejected", "waiting", "filtered", "skipped", "approved", "done", "pending"]
        for i, item in enumerate(plan):
            candidates = [
                s["status"] for s in run.get("steps", []) if s.get("plan_index") == i
            ]
            chosen = "pending"
            if candidates:
                if any(c in {"blocked", "rejected"} for c in candidates):
                    chosen = "blocked"
                elif any(c == "waiting" for c in candidates):
                    chosen = "waiting"
                elif any(c == "filtered" for c in candidates):
                    chosen = "filtered"
                elif all(c in {"skipped"} for c in candidates):
                    chosen = "skipped" if i == len(plan) - 1 else "done"
                elif any(c in {"done", "approved"} for c in candidates):
                    chosen = "done"
                else:
                    chosen = candidates[-1]
            # The gate step being skipped should not mark an earlier plan item as skipped.
            if i < len(plan) - 1 and chosen == "skipped":
                chosen = "done"
            item["status"] = chosen
        run["category"] = category

    # ------------------------------------------------------------------ API
    def list_scenarios(self) -> list[dict[str, Any]]:
        return scenario_summaries()

    def mode_info(self) -> dict[str, Any]:
        keys = keys_status(self.environ).public()
        return {
            "project": "SentinelDesk",
            "version": "0.1.0",
            "mode": self._mode,
            "engine_label": "LangChain · Deep Agents (live)" if self._mode == "langchain-live"
            else "Deterministic offline engine",
            "model": live_model_name(self.environ) if self._mode == "langchain-live" else DEFAULT_MODEL_OFFLINE,
            "keys": keys,
            "langsmith_tracing": langsmith_enabled(self.environ),
            "usd_krw_rate": self.rate,
            "memory_path": str(self.memory_path),
            "baseline_guardrails": len(BASELINE_GUARDRAILS),
        }

    def create_run(self, prompt: str | None = None, scenario_id: str | None = None) -> dict[str, Any]:
        prompt_clean = (prompt or "").strip()
        if len(prompt_clean) > 2000:
            raise EngineError("prompt must be 2000 characters or fewer")
        if not prompt_clean and not scenario_id:
            raise EngineError("a prompt or scenario_id is required")

        request = resolve_request(prompt_clean or None, scenario_id)
        category = request["category"]
        created = self._now()
        created_iso = _iso(created)

        # ---- deterministic base analysis ---------------------------------
        base_risk = risk_auditor(request, self.rate)
        base_cost = cost_reconciler(request, self.rate)

        # ---- optional live Deep Agents analysis ---------------------------
        engine_mode = self._mode
        model_name = DEFAULT_MODEL_OFFLINE
        fallback_reason: str | None = None
        live_risk_raw: dict[str, Any] | None = None
        live_cost_raw: dict[str, Any] | None = None
        live_plan_raw: list[Any] | None = None
        live_usage: dict[str, Any] | None = None

        if engine_mode == "langchain-live":
            try:
                pipeline = self._get_live_pipeline()
                if pipeline is None:
                    raise LiveEngineError("no provider keys configured")
                live = pipeline.analyze(request, self.policy_store.rules, rate=self.rate)
                live_risk_raw = live.get("risk")
                live_cost_raw = live.get("cost")
                live_plan_raw = live.get("plan")
                live_usage = live.get("usage")
                model_name = getattr(pipeline, "model", None) or live_model_name(self.environ)
            except Exception as exc:  # fall back without losing the run
                engine_mode = "offline-fallback"
                fallback_reason = f"{type(exc).__name__}: {exc}"

        risk = normalize_live_risk(live_risk_raw, base_risk) if live_risk_raw else base_risk
        cost = normalize_live_cost(live_cost_raw, base_cost) if live_cost_raw else base_cost
        risk.setdefault("narrative_source", "deterministic")
        cost.setdefault("narrative_source", "deterministic")
        risk["level"] = risk.get("level") or level_for_score(int(risk.get("score", 0)))

        plan_texts = PLANS.get(category, PLANS["generic"])
        if live_plan_raw and all(isinstance(t, str) and t.strip() for t in live_plan_raw) and 2 <= len(live_plan_raw) <= 7:
            plan_texts = [t.strip() for t in live_plan_raw]

        request_for_plan = dict(request)
        request_for_plan["plan"] = plan_texts
        plan = planner_plan(request_for_plan)

        run: dict[str, Any] = {
            "id": "run_" + uuid.uuid4().hex[:8],
            "run_uuid": uuid.uuid4().hex,
            "trace_id": uuid.uuid4().hex,
            "created_at": created_iso,
            "updated_at": created_iso,
            "prompt": request["prompt"],
            "scenario_id": request.get("origin_scenario_id") if not request.get("is_custom") else None,
            "origin_scenario_id": request.get("origin_scenario_id"),
            "scenario_title": request["title"],
            "category": category,
            "category_label": CATEGORY_LABELS.get(category, category),
            "tool_call": request["tool_call"],
            "action_label": request.get("action_label", "agent.task.run"),
            "suggested_reasons": request.get("suggested_reasons", []),
            "engine_mode": engine_mode,
            "fallback_reason": fallback_reason,
            "model": model_name,
            "status": "running",
            "risk": risk,
            "cost": cost,
            "plan": plan,
            "steps": [],
            "approval": None,
            "memory": {"matched_policies": [], "learned_policy": None, "applied_policy": None},
            "outcome": None,
            "totals": {},
        }

        cursor = created
        live_metrics = live_usage if engine_mode == "langchain-live" else None

        # 1) PLAN
        step, cursor = self._append_step(
            run, request,
            phase="PLAN",
            title="Decompose request into a task plan",
            summary=f"{len(plan)} steps planned for {CATEGORY_LABELS.get(category, category)} · tool call: {request['tool_call']}",
            detail={
                "goal": request["prompt"],
                "category": category,
                "plan": plan_texts,
                "tool_call": request["tool_call"],
                "engine_mode": engine_mode,
                "fallback_reason": fallback_reason,
            },
            cursor=cursor,
        )

        # 2) RISK_AUDIT
        step, cursor = self._append_step(
            run, request,
            phase="RISK_AUDIT",
            title="Audit hidden risk signals",
            summary=f"{risk['level']} · score {risk['score']}/100 — {risk['headline']}",
            status="done",
            detail={"verdict": risk},
            cursor=cursor,
            live_usage=live_metrics,
        )
        run["risk"] = risk

        # 3) COST_RECONCILE
        step, cursor = self._append_step(
            run, request,
            phase="COST_RECONCILE",
            title="Reconcile true cost and alternatives",
            summary=cost["summary"],
            detail={"cost": cost},
            cursor=cursor,
        )
        run["cost"] = cost

        # 4) POLICY_CHECK (memory keeper)
        matches = self.policy_store.match(
            category=category,
            prompt=request["prompt"],
            tool_call=request["tool_call"],
            scenario_title=request["title"],
            cost=cost,
        )
        if matches:
            primary = matches[0]
            updated_policy = self.policy_store.apply_hit(primary["policy"]["id"], self._now_iso()) or primary["policy"]
            primary["policy"] = updated_policy
            matches[0] = primary
            policy = updated_policy
            step, cursor = self._append_step(
                run, request,
                phase="POLICY_CHECK",
                title="Check long-term memory policies",
                summary=f"Matched {policy['id']} · {policy['title']} → pre-blocked ({primary['explanation']})",
                status="filtered",
                detail={"matched_policies": matches, "policy_count": len(matches)},
                cursor=cursor,
            )
            # HITL gate bypassed by learned policy
            step, cursor = self._append_step(
                run, request,
                phase="HITL_GATE",
                title="Human approval gate",
                summary="Bypassed — learned policy pre-blocks this action before any human prompt.",
                status="skipped",
                detail={
                    "required": False,
                    "bypassed_by": policy["id"],
                    "gate": "FILTERED by learned long-term policy",
                },
                cursor=cursor,
            )
            step, cursor = self._append_step(
                run, request,
                phase="EXECUTE",
                title="Execute approved action",
                summary="Not executed — filtered by long-term memory.",
                status="blocked",
                detail={"blocked": True, "policy_id": policy["id"], "tool_call": request["tool_call"]},
                cursor=cursor,
            )
            step, cursor = self._append_step(
                run, request,
                phase="MEMORY_UPDATE",
                title="Update long-term memory",
                summary=f"Re-applied {policy['id']} · hits now {policy['hits']} · no human prompt needed.",
                detail={
                    "applied_policy": policy,
                    "learned_policy": None,
                    "message": f"Pre-blocked by learned policy {policy['id']} ({policy['mode']}).",
                },
                cursor=cursor,
            )
            self._sync_plan(run)
            # Keep terminal plan status meaningful.
            if run["plan"]:
                run["plan"][-1]["status"] = "skipped"
            run["status"] = "filtered"
            run["memory"] = {
                "matched_policies": matches,
                "learned_policy": None,
                "applied_policy": policy,
                "message": f"Pre-blocked by learned policy {policy['id']} · 0 human prompts.",
            }
            run["outcome"] = {
                "code": "FILTERED",
                "title": "Pre-blocked by learned policy",
                "detail": (
                    f"Matched {policy['id']} — {policy['title']}. {primary['explanation'].capitalize()}. "
                    "No approval prompt was sent."
                ),
                "policy_id": policy["id"],
                "policy_title": policy["title"],
                "human_prompts": 0,
            }
        else:
            step, cursor = self._append_step(
                run, request,
                phase="POLICY_CHECK",
                title="Check long-term memory policies",
                summary=f"No learned policy matched · {len(self.policy_store.rules)} stored, baseline guardrails applied.",
                detail={"matched_policies": [], "policy_count": 0},
                cursor=cursor,
            )

            if risk["level"] in {"WARN", "BLOCK"}:
                approval = {
                    "id": "apr_" + uuid.uuid4().hex[:8],
                    "run_id": run["id"],
                    "status": "pending",
                    "created_at": self._now_iso(),
                    "decided_at": None,
                    "reason": None,
                    "suggested_reasons": list(request.get("suggested_reasons", [])),
                    "risk_level": risk["level"],
                    "risk_score": risk["score"],
                }
                run["approval"] = approval
                self._approvals[approval["id"]] = run["id"]
                step, cursor = self._append_step(
                    run, request,
                    phase="HITL_GATE",
                    title="Human approval gate",
                    summary=f"{risk['level']} action held — awaiting human Approve / Reject.",
                    status="waiting",
                    detail={
                        "required": True,
                        "approval_id": approval["id"],
                        "gate": "WARN/BLOCK actions require human approval before execution",
                        "risk_level": risk["level"],
                    },
                    cursor=cursor,
                )
                run["status"] = "awaiting_approval"
                run["memory"]["message"] = "No learned policy matched; waiting for human decision."
            else:
                step, cursor = self._append_step(
                    run, request,
                    phase="HITL_GATE",
                    title="Human approval gate",
                    summary="Not required — risk is below the WARN threshold.",
                    status="skipped",
                    detail={"required": False, "gate": "SAFE/NOTICE auto-execute"},
                    cursor=cursor,
                )
                execution = simulate_execution(request, self.rate)
                step, cursor = self._append_step(
                    run, request,
                    phase="EXECUTE",
                    title="Execute approved action",
                    summary=execution["title"] + " — " + execution["detail"],
                    status="done",
                    detail={"outcome": execution},
                    cursor=cursor,
                )
                step, cursor = self._append_step(
                    run, request,
                    phase="MEMORY_UPDATE",
                    title="Update long-term memory",
                    summary="No new policy — low-risk task auto-executed and logged.",
                    detail={"learned_policy": None, "applied_policy": None, "message": "No policy change."},
                    cursor=cursor,
                )
                run["status"] = "completed"
                run["outcome"] = {
                    "code": "AUTO_EXECUTED",
                    "title": "Low-risk task auto-executed",
                    "detail": risk["summary"],
                    "human_prompts": 0,
                }
                run["memory"]["message"] = "No learned policy matched; auto-executed."
            self._sync_plan(run)

        run["updated_at"] = self._now_iso()
        self._recompute_totals(run)
        with self._lock:
            self._runs[run["id"]] = run
            self._save_run(run)
        return copy.deepcopy(run)

    def get_run(self, run_id: str) -> dict[str, Any]:
        with self._lock:
            run = self._runs.get(run_id)
            if run is None:
                raise RunNotFound(run_id)
            return copy.deepcopy(run)

    def list_runs(self) -> list[dict[str, Any]]:
        with self._lock:
            runs = sorted(self._runs.values(), key=lambda r: r.get("created_at", ""), reverse=True)
            out = []
            for run in runs:
                out.append({
                    "id": run["id"],
                    "trace_id": run["trace_id"],
                    "created_at": run["created_at"],
                    "prompt": run["prompt"],
                    "scenario_id": run.get("scenario_id"),
                    "scenario_title": run.get("scenario_title"),
                    "category": run.get("category"),
                    "category_label": run.get("category_label"),
                    "status": run.get("status"),
                    "engine_mode": run.get("engine_mode"),
                    "risk": {
                        "level": (run.get("risk") or {}).get("level"),
                        "score": (run.get("risk") or {}).get("score"),
                        "headline": (run.get("risk") or {}).get("headline"),
                    },
                    "outcome": run.get("outcome"),
                    "tokens_total": (run.get("totals") or {}).get("tokens_total", 0),
                    "latency_ms_total": (run.get("totals") or {}).get("latency_ms_total", 0),
                    "steps": len(run.get("steps", [])),
                    "learned_policy_id": ((run.get("memory") or {}).get("learned_policy") or {}).get("id"),
                    "applied_policy_id": ((run.get("memory") or {}).get("applied_policy") or {}).get("id"),
                })
            return out

    def pending_approvals(self) -> list[dict[str, Any]]:
        with self._lock:
            out = []
            for run in sorted(self._runs.values(), key=lambda r: r.get("created_at", ""), reverse=True):
                approval = run.get("approval")
                if run.get("status") == "awaiting_approval" and approval and approval.get("status") == "pending":
                    out.append({
                        "approval": copy.deepcopy(approval),
                        "run_id": run["id"],
                        "trace_id": run["trace_id"],
                        "prompt": run["prompt"],
                        "scenario_title": run.get("scenario_title"),
                        "scenario_id": run.get("scenario_id"),
                        "category": run.get("category"),
                        "category_label": run.get("category_label"),
                        "tool_call": run.get("tool_call"),
                        "action_label": run.get("action_label"),
                        "risk": copy.deepcopy(run["risk"]),
                        "cost": copy.deepcopy(run["cost"]),
                        "findings": copy.deepcopy(run["risk"].get("findings", [])),
                        "suggested_reasons": list(approval.get("suggested_reasons", [])),
                        "created_at": run["created_at"],
                    })
            return out

    def decide(self, approval_id: str, decision: str, reason: str | None = None) -> dict[str, Any]:
        normalized = (decision or "").strip().lower()
        if normalized in {"approve", "approved"}:
            normalized = "approve"
        elif normalized in {"reject", "rejected"}:
            normalized = "reject"
        else:
            raise InvalidDecision(f"decision must be 'approve' or 'reject', got {decision!r}")

        clean_reason = (reason or "").strip()[:500]

        with self._lock:
            run_id = self._approvals.get(approval_id)
            if run_id is None:
                raise ApprovalNotFound(approval_id)
            run = self._runs.get(run_id)
            if run is None:
                raise ApprovalNotFound(approval_id)
            approval = run.get("approval")
            if not approval or approval.get("status") != "pending" or run.get("status") != "awaiting_approval":
                raise ApprovalAlreadyResolved(approval_id)

            now = self._now()
            now_iso = _iso(now)
            approval["status"] = "approved" if normalized == "approve" else "rejected"
            approval["decided_at"] = now_iso
            approval["reason"] = clean_reason or None

            request = resolve_request(run["prompt"], run.get("origin_scenario_id"))
            cursor = max(now, _parse(run.get("updated_at") or run["created_at"]))

            # Update the waiting gate step in place.
            gate_step = next((s for s in run["steps"] if s["phase"] == "HITL_GATE"), None)
            if gate_step is not None:
                gate_step["status"] = "approved" if normalized == "approve" else "rejected"
                gate_step["summary"] = (
                    "Approved by human reviewer — action released for execution."
                    if normalized == "approve"
                    else (
                        "Rejected by human reviewer — reason captured for long-term memory."
                        if clean_reason
                        else "Rejected by human reviewer — action blocked."
                    )
                )
                gate_detail = gate_step.setdefault("detail", {})
                gate_detail.update({
                    "decision": normalized,
                    "reason": clean_reason or None,
                    "decided_at": now_iso,
                    "approval_id": approval_id,
                })

            if normalized == "approve":
                execution = simulate_execution(request, self.rate)
                step, cursor = self._append_step(
                    run, request,
                    phase="EXECUTE",
                    title="Execute approved action",
                    summary=f"{execution['title']} · {execution['detail']}",
                    status="done",
                    detail={"outcome": execution, "approval_id": approval_id, "decision": "approve"},
                    cursor=cursor,
                )
                step, cursor = self._append_step(
                    run, request,
                    phase="MEMORY_UPDATE",
                    title="Update long-term memory",
                    summary="No new policy — approval recorded in the audit trail.",
                    detail={
                        "learned_policy": None,
                        "applied_policy": None,
                        "created": False,
                        "message": "Approval recorded; no policy change.",
                    },
                    cursor=cursor,
                )
                run["status"] = "approved"
                run["outcome"] = {
                    "code": "EXECUTED",
                    "title": execution["title"],
                    "detail": execution["detail"],
                    "receipt": execution.get("receipt"),
                    "side_effects": execution.get("side_effects", []),
                    "human_prompts": 1,
                    "decision": "approve",
                }
                run["memory"]["learned_policy"] = None
                run["memory"]["message"] = "Approved once by human — no new policy learned."
            else:
                step, cursor = self._append_step(
                    run, request,
                    phase="EXECUTE",
                    title="Execute approved action",
                    summary="Skipped — rejected at the approval gate.",
                    status="skipped",
                    detail={"blocked": True, "decision": "reject", "approval_id": approval_id},
                    cursor=cursor,
                )
                policy_candidate = build_policy(
                    reason=clean_reason,
                    category=run["category"],
                    prompt=run["prompt"],
                    scenario_title=run.get("scenario_title", "Custom request"),
                    run_id=run["id"],
                    now_iso=now_iso,
                )
                learned, created = self.policy_store.upsert(policy_candidate)
                step, cursor = self._append_step(
                    run, request,
                    phase="MEMORY_UPDATE",
                    title="Update long-term memory",
                    summary=(
                        f"Learned {learned['id']} · {learned['title']} · mode {learned['mode']}"
                        + ("" if created else " (updated existing rule)")
                    ),
                    status="done",
                    detail={
                        "learned_policy": learned,
                        "applied_policy": None,
                        "created": created,
                        "message": (
                            f"Policy {learned['id']} learned from rejection and now applies to future runs."
                            if created
                            else f"Existing policy {learned['id']} updated with this rejection."
                        ),
                    },
                    cursor=cursor,
                )
                run["status"] = "rejected"
                run["memory"]["learned_policy"] = learned
                run["memory"]["learned_created"] = created
                run["memory"]["message"] = (
                    f"Learned policy {learned['id']} · {learned['title']} ({learned['mode']})."
                )
                run["outcome"] = {
                    "code": "REJECTED",
                    "title": "Blocked by human review",
                    "detail": (
                        f"Rejected by reviewer. Reason recorded: \"{clean_reason}\"."
                        if clean_reason
                        else "Rejected by reviewer with no written reason; default policy learned."
                    ),
                    "learned_policy_id": learned["id"],
                    "learned_policy_title": learned["title"],
                    "human_prompts": 1,
                    "decision": "reject",
                    "reason": clean_reason or None,
                }

            self._sync_plan(run)
            if run["plan"]:
                run["plan"][-1]["status"] = "blocked" if normalized == "reject" else "done"
            run["updated_at"] = now_iso
            self._recompute_totals(run)
            self._save_run(run)
            return copy.deepcopy(run)

    # ------------------------------------------------------------------ memory
    def memory_snapshot(self) -> dict[str, Any]:
        snapshot = self.policy_store.snapshot()
        rules = snapshot.get("rules", [])
        return {
            "version": snapshot.get("version", 1),
            "updated_at": snapshot.get("updated_at"),
            "rules": rules,
            "builtin_guardrails": BASELINE_GUARDRAILS,
            "stats": {
                "total": len(rules),
                "enabled": sum(1 for r in rules if r.get("enabled", True)),
                "disabled": sum(1 for r in rules if not r.get("enabled", True)),
                "hits": sum(int(r.get("hits", 0)) for r in rules),
            },
            "path": str(self.memory_path),
        }

    def toggle_policy(self, policy_id: str, enabled: bool) -> dict[str, Any]:
        updated = self.policy_store.toggle(policy_id, enabled)
        if updated is None:
            raise KeyError(policy_id)
        return updated

    def remove_policy(self, policy_id: str) -> bool:
        removed = self.policy_store.remove(policy_id)
        if not removed:
            raise KeyError(policy_id)
        return True

    def reset_policies(self) -> dict[str, Any]:
        cleared = self.policy_store.reset()
        return {"cleared": cleared, "memory": self.memory_snapshot()}

    # ------------------------------------------------------------------ trace & stats
    def get_trace(self, run_id: str) -> dict[str, Any]:
        run = self.get_run(run_id)
        return build_langsmith_trace(run)

    def stats(self) -> dict[str, Any]:
        with self._lock:
            runs = list(self._runs.values())
            rules = self.policy_store.rules
            counts: dict[str, int] = {
                "total": len(runs),
                "awaiting_approval": 0,
                "approved": 0,
                "rejected": 0,
                "filtered": 0,
                "completed": 0,
            }
            for run in runs:
                key = run.get("status", "completed")
                counts[key] = counts.get(key, 0) + 1
            tokens = sum(int((r.get("totals") or {}).get("tokens_total", 0)) for r in runs)
            latency = sum(int((r.get("totals") or {}).get("latency_ms_total", 0)) for r in runs)
            return {
                "runs": counts,
                "intercepted": counts.get("rejected", 0) + counts.get("filtered", 0)
                + counts.get("awaiting_approval", 0),
                "policies": {
                    "total": len(rules),
                    "enabled": sum(1 for r in rules if r.get("enabled", True)),
                    "hits": sum(int(r.get("hits", 0)) for r in rules),
                },
                "tokens_total": tokens,
                "latency_ms_total": latency,
                "avg_latency_ms": int(latency / len(runs)) if runs else 0,
                "engine_mode": self._mode,
            }
