"""The HTTP API. Run with: uvicorn agent.api.main:app

There's no sign-in: anyone who can reach the API can use it, so keep it on a trusted network.
"""

from __future__ import annotations

import asyncio
import json
from contextlib import asynccontextmanager
from typing import Any, AsyncIterator

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sse_starlette.sse import EventSourceResponse

from agent.api import chats, dashboards, query, sources, workbooks
from agent.api.runs import RunManager
from agent.api.timing import summarise
from agent.chat_agent import run_chat
from agent.clickhouse import ClickHouse
from agent.config import Settings, get_settings
from agent.dashboard_agent import run_dashboard
from agent.db import Database
from agent.harness.errors import ErrorCategory, NovaError
from agent.harness.logs import configure_logging
from agent.learn import learn_source
from agent.llm import build_model
from agent.skills import Skills

POLL_SECONDS = 0.5
STATUS_BY_CATEGORY = {ErrorCategory.NOT_FOUND: 404, ErrorCategory.PERMISSION: 403, ErrorCategory.INVALID_REQUEST: 400,
                      ErrorCategory.SQL: 400}


class StartRun(BaseModel):
    prompt: str
    thread_id: str | None = None


class Services:
    """Everything the API works with, made once at startup."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.db = Database(settings.nova_db_path)
        self.clickhouse = ClickHouse(settings)
        self.skills = Skills(settings.nova_skills_dir, self.db, self.clickhouse)
        self.model = build_model(settings)
        self.chat_model = build_model(settings, effort=settings.nova_chat_effort)
        common = {"settings": settings, "db": self.db, "clickhouse": self.clickhouse, "skills": self.skills}
        self.runs = RunManager(self.db, runners={
            "dashboard": lambda **options: run_dashboard(model=self.model, **common, **options),
            "chat": lambda **options: run_chat(model=self.chat_model, **common, **options),
            "workbook": lambda **options: run_chat(model=self.chat_model, **common, **options),
            "learn": self._learn,
        })
        self.runs.mark_abandoned()
        self.skills.mark_abandoned()

    def _learn(self, *, database: str, sink: Any, **_: Any) -> dict[str, Any]:
        return learn_source(database=database, skills=self.skills, clickhouse=self.clickhouse, model=self.model,
                            emit=sink)

    def close(self) -> None:
        self.runs.close()
        self.clickhouse.close()


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    configure_logging()
    app.state.services = Services(get_settings())
    yield
    app.state.services.close()


def ui_origins(setting: str) -> list[str]:
    """The UI's origins: NOVA_UI_ORIGIN (comma-separated for several), each also as its localhost or
    127.0.0.1 twin, since a browser treats those as different sites. Never every origin: with no
    sign-in, that would let any web page someone visits use their Nova."""
    origins = []
    for origin in (part.strip().rstrip("/") for part in setting.split(",") if part.strip()):
        origins.append(origin)
        for a, b in (("//localhost", "//127.0.0.1"), ("//127.0.0.1", "//localhost")):
            if a in origin:
                origins.append(origin.replace(a, b))
    return list(dict.fromkeys(origins))


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(title="Nova Lite", lifespan=lifespan)
    app.add_middleware(CORSMiddleware, allow_origins=ui_origins(settings.nova_ui_origin), allow_methods=["*"],
                       allow_headers=["*"])
    for module in (sources, query, dashboards, chats, workbooks):
        app.include_router(module.router)

    @app.exception_handler(NovaError)
    async def nova_error(request: Request, error: NovaError) -> JSONResponse:
        status = STATUS_BY_CATEGORY.get(error.category, 502 if error.retryable else 500)
        return JSONResponse(status_code=status, content={"error": error.message, "category": error.category.value})

    @app.exception_handler(RequestValidationError)
    async def invalid_request(request: Request, error: RequestValidationError) -> JSONResponse:
        problems = [f"{'.'.join(str(part) for part in item['loc'] if part != 'body')}: {item['msg']}" for item in error.errors()]
        return JSONResponse(status_code=422, content={"error": "; ".join(problems)})

    @app.exception_handler(HTTPException)
    async def http_error(request: Request, error: HTTPException) -> JSONResponse:
        return JSONResponse(status_code=error.status_code, content={"error": error.detail})

    def services(request: Request) -> Services:
        return request.app.state.services

    @app.get("/api/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/api/config")
    def config(request: Request) -> dict[str, Any]:
        settings = services(request).settings
        return {"model": settings.model_name, "provider": settings.model_provider}

    @app.post("/api/runs", status_code=202)
    def start_run(body: StartRun, request: Request) -> dict[str, str]:
        return services(request).runs.start("dashboard", body.prompt, thread_id=body.thread_id)

    @app.get("/api/runs")
    def list_runs(request: Request, thread_id: str | None = None) -> list[dict[str, Any]]:
        return services(request).runs.list(thread_id=thread_id)

    @app.get("/api/runs/{run_id}")
    def get_run(run_id: str, request: Request) -> dict[str, Any]:
        runs = services(request).runs
        run = runs.get(run_id)
        return {**run, "timing": summarise(runs.events(run_id), run["wall_seconds"])}

    @app.get("/api/runs/{run_id}/events")
    async def stream_events(run_id: str, request: Request, after: int = 0) -> EventSourceResponse:
        runs = services(request).runs
        runs.get(run_id)  # a 404 here beats an empty stream

        async def generate() -> AsyncIterator[dict[str, str]]:
            last = after
            while not await request.is_disconnected():
                events = await asyncio.to_thread(runs.events, run_id, after=last)
                for event in events:
                    last = event["id"]
                    yield {"id": str(last), "event": "step", "data": json.dumps(event)}
                status = (await asyncio.to_thread(runs.get, run_id))["status"]
                if status != "running" and not events:
                    yield {"event": "end", "data": json.dumps({"status": status})}
                    return
                await asyncio.sleep(POLL_SECONDS)

        return EventSourceResponse(generate())

    return app


app = create_app()
