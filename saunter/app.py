"""FastAPI app — the bridge between claude.ai (via MCP) and local Claude Code."""
from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, HTTPException
from pydantic import BaseModel, Field

from .auth import make_auth_dependency
from .formulator import Formulator
from .runner import ClaudeRunner
from .settings import Settings, load_settings
from .store import Store

log = logging.getLogger(__name__)

# Module-level holders populated in lifespan.
_state: dict[str, Any] = {}


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = load_settings()
    store = Store(settings.db_path)

    prompt_path = Path(__file__).parent.parent / "prompts" / "walk_mode.md"
    template = prompt_path.read_text(encoding="utf-8")

    runner = ClaudeRunner(
        binary=settings.claude_binary,
        project_root=settings.project_root,
        project_parent=settings.resolved_parent(),
        timeout_seconds=settings.claude_timeout_seconds,
        system_prompt_template=template,
    )

    formulator = (
        Formulator(settings.anthropic_api_key, settings.formulate_model)
        if settings.anthropic_api_key
        else None
    )

    _state["settings"] = settings
    _state["store"] = store
    _state["runner"] = runner
    _state["formulator"] = formulator

    log.info(
        "saunter ready",
        extra={"project_root": str(settings.project_root), "host": settings.host, "port": settings.port},
    )
    yield
    _state.clear()


def create_app() -> FastAPI:
    settings = load_settings()
    auth = make_auth_dependency(settings.bearer_token)
    app = FastAPI(title="saunter", lifespan=lifespan)

    # ----- schemas -----

    class CreateWalkReq(BaseModel):
        label: str | None = None

    class CreateWalkResp(BaseModel):
        walk_id: str

    class FormulateReq(BaseModel):
        intent: str
        extra_context: str | None = None

    class FormulateResp(BaseModel):
        prompt: str

    class DispatchReq(BaseModel):
        prompt: str
        python_execution: bool = False

    class DispatchResp(BaseModel):
        job_id: str
        status: str

    class JobResp(BaseModel):
        job_id: str
        status: str
        summary: str | None = None
        error: str | None = None
        created_at: str
        completed_at: str | None = None

    class HistoryEntry(BaseModel):
        job_id: str
        status: str
        prompt: str
        summary: str | None = None
        error: str | None = None
        created_at: str

    class HistoryResp(BaseModel):
        walk_id: str
        entries: list[HistoryEntry]

    # ----- helpers -----

    def get_store() -> Store:
        return _state["store"]

    def get_runner() -> ClaudeRunner:
        return _state["runner"]

    def get_formulator() -> Formulator | None:
        return _state["formulator"]

    def require_walk(walk_id: str) -> None:
        if not get_store().walk_exists(walk_id):
            raise HTTPException(404, f"walk {walk_id} not found")

    async def run_job(job_id: str, walk_id: str, prompt: str, python_execution: bool) -> None:
        store = get_store()
        runner = get_runner()
        store.mark_running(job_id)
        # Pass history *excluding* this job (it was just inserted as pending).
        history = [j for j in store.get_walk_history(walk_id) if j["job_id"] != job_id]
        result = await runner.dispatch(prompt, python_execution, history)
        if result.success:
            store.mark_done(job_id, result.summary, result.raw)
        else:
            store.mark_error(job_id, result.error or "unknown error")

    # ----- endpoints -----

    @app.post("/walks", response_model=CreateWalkResp, dependencies=[Depends(auth)])
    async def create_walk(body: CreateWalkReq) -> CreateWalkResp:
        walk_id = get_store().create_walk(body.label)
        return CreateWalkResp(walk_id=walk_id)

    @app.post(
        "/walks/{walk_id}/formulate",
        response_model=FormulateResp,
        dependencies=[Depends(auth)],
    )
    async def formulate(walk_id: str, body: FormulateReq) -> FormulateResp:
        require_walk(walk_id)
        f = get_formulator()
        if f is None:
            raise HTTPException(503, "formulator disabled (no anthropic_api_key configured)")
        history = get_store().get_walk_history(walk_id)
        prompt = await f.formulate(body.intent, history, body.extra_context)
        return FormulateResp(prompt=prompt)

    @app.post(
        "/walks/{walk_id}/dispatch",
        response_model=DispatchResp,
        dependencies=[Depends(auth)],
    )
    async def dispatch(walk_id: str, body: DispatchReq) -> DispatchResp:
        require_walk(walk_id)
        store = get_store()
        job_id = store.create_job(walk_id, body.prompt, body.python_execution)
        # fire-and-forget; client polls /jobs/{id}
        asyncio.create_task(run_job(job_id, walk_id, body.prompt, body.python_execution))
        return DispatchResp(job_id=job_id, status="pending")

    @app.get(
        "/walks/{walk_id}/jobs/{job_id}",
        response_model=JobResp,
        dependencies=[Depends(auth)],
    )
    async def get_job(walk_id: str, job_id: str) -> JobResp:
        require_walk(walk_id)
        job = get_store().get_job(job_id)
        if not job or job["walk_id"] != walk_id:
            raise HTTPException(404, f"job {job_id} not found in walk {walk_id}")
        return JobResp(
            job_id=job["job_id"],
            status=job["status"],
            summary=job.get("summary"),
            error=job.get("error"),
            created_at=job["created_at"],
            completed_at=job.get("completed_at"),
        )

    @app.get(
        "/walks/{walk_id}/history",
        response_model=HistoryResp,
        dependencies=[Depends(auth)],
    )
    async def get_history(walk_id: str) -> HistoryResp:
        require_walk(walk_id)
        rows = get_store().get_walk_history(walk_id)
        return HistoryResp(
            walk_id=walk_id,
            entries=[HistoryEntry(**r) for r in rows],
        )

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    return app


app = create_app()
