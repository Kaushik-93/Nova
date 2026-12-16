"""Analytics Chat over HTTP. Each question is a run of kind `chat` (or `workbook`, asked from a
workbook tab), streamed from `/api/runs/{run_id}/events` like any run."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

from agent.charts import ChartSpec
from agent.harness.errors import NotFound

router = APIRouter(prefix="/api/chats", tags=["chat"])


class Ask(BaseModel):
    prompt: str = Field(max_length=4000)
    thread_id: str | None = None
    workbook_chart: ChartSpec | None = Field(default=None, description="Asked from a workbook: the open tab's query")


def services(request: Request) -> Any:
    return request.app.state.services


@router.post("", status_code=202)
def ask(body: Ask, request: Request) -> dict[str, str]:
    runs = services(request).runs
    if body.thread_id and not runs.turns(body.thread_id):
        raise NotFound("no such conversation")
    current = body.workbook_chart.model_dump(mode="json") if body.workbook_chart else None
    return runs.start("workbook" if current else "chat", body.prompt, thread_id=body.thread_id, current_chart=current)


@router.get("")
def conversations(request: Request) -> list[dict[str, Any]]:
    return services(request).runs.chats()


@router.get("/{thread_id}")
def conversation(thread_id: str, request: Request) -> dict[str, Any]:
    turns = services(request).runs.turns(thread_id)
    if not turns:
        raise NotFound("no such conversation")
    return {"thread_id": thread_id, "turns": turns}
