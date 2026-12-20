"""FastAPI server and REST API for SentinelDesk."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import PROJECT_NAME, __version__
from .config import STATIC_DIR
from .engine import (
    ApprovalAlreadyResolved,
    ApprovalNotFound,
    EngineError,
    InvalidDecision,
    RunNotFound,
    SentinelEngine,
)


class RunCreateBody(BaseModel):
    prompt: str | None = None
    scenario_id: str | None = None


class DecisionBody(BaseModel):
    decision: str
    reason: str | None = None


class ToggleBody(BaseModel):
    enabled: bool


def create_app(engine: SentinelEngine | None = None) -> FastAPI:
    """Create the FastAPI app. Tests can inject a preconfigured engine."""
    eng = engine or SentinelEngine()
    app = FastAPI(
        title=PROJECT_NAME,
        version=__version__,
        description="Human-in-the-loop security desk for personal AI agents.",
        docs_url="/api/docs",
        redoc_url=None,
    )
    app.state.engine = eng

    if STATIC_DIR.exists():
        app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    # ------------------------------------------------------------ errors
    @app.exception_handler(RunNotFound)
    @app.exception_handler(ApprovalNotFound)
    async def _not_found(_: Request, exc: Exception) -> JSONResponse:
        return JSONResponse(status_code=404, content={"detail": f"not found: {exc}"})

    @app.exception_handler(ApprovalAlreadyResolved)
    async def _conflict(_: Request, exc: Exception) -> JSONResponse:
        return JSONResponse(status_code=409, content={"detail": f"approval already resolved: {exc}"})

    @app.exception_handler(InvalidDecision)
    @app.exception_handler(EngineError)
    async def _bad_request(_: Request, exc: Exception) -> JSONResponse:
        return JSONResponse(status_code=400, content={"detail": str(exc)})

    @app.exception_handler(KeyError)
    async def _key_error(_: Request, exc: Exception) -> JSONResponse:
        return JSONResponse(status_code=404, content={"detail": f"not found: {exc}"})

    # ------------------------------------------------------------ pages
    @app.get("/", include_in_schema=False)
    def index() -> FileResponse:
        return FileResponse(Path(STATIC_DIR) / "index.html")

    # ------------------------------------------------------------ core api
    @app.get("/api/health")
    def health() -> dict[str, Any]:
        return {"status": "ok", "project": PROJECT_NAME, "version": __version__, "mode": eng._mode}

    @app.get("/api/mode")
    def mode() -> dict[str, Any]:
        return eng.mode_info()

    @app.get("/api/scenarios")
    def scenarios() -> dict[str, Any]:
        items = eng.list_scenarios()
        return {"count": len(items), "scenarios": items}

    @app.post("/api/runs", status_code=201)
    def create_run(body: RunCreateBody) -> dict[str, Any]:
        return eng.create_run(prompt=body.prompt, scenario_id=body.scenario_id)

    @app.get("/api/runs")
    def list_runs() -> dict[str, Any]:
        runs = eng.list_runs()
        return {"count": len(runs), "runs": runs}

    @app.get("/api/runs/{run_id}")
    def get_run(run_id: str) -> dict[str, Any]:
        return eng.get_run(run_id)

    @app.get("/api/runs/{run_id}/trace")
    def get_trace(run_id: str) -> dict[str, Any]:
        return eng.get_trace(run_id)

    # ------------------------------------------------------------ approvals (HITL)
    @app.get("/api/approvals")
    def pending_approvals() -> dict[str, Any]:
        pending = eng.pending_approvals()
        return {"count": len(pending), "pending": pending}

    @app.post("/api/approvals/{approval_id}/decision")
    def decide(approval_id: str, body: DecisionBody) -> dict[str, Any]:
        return eng.decide(approval_id, body.decision, body.reason)

    # ------------------------------------------------------------ memory
    @app.get("/api/memory")
    def get_memory() -> dict[str, Any]:
        return eng.memory_snapshot()

    @app.post("/api/memory/{policy_id}/toggle")
    def toggle_policy(policy_id: str, body: ToggleBody) -> dict[str, Any]:
        updated = eng.toggle_policy(policy_id, body.enabled)
        return {"policy": updated, "memory": eng.memory_snapshot()}

    @app.delete("/api/memory/{policy_id}")
    def delete_policy(policy_id: str) -> dict[str, Any]:
        eng.remove_policy(policy_id)
        return {"removed": True, "id": policy_id, "memory": eng.memory_snapshot()}

    @app.delete("/api/memory")
    def reset_memory() -> dict[str, Any]:
        return eng.reset_policies()

    # ------------------------------------------------------------ stats
    @app.get("/api/stats")
    def stats() -> dict[str, Any]:
        return eng.stats()

    return app


app = create_app()
