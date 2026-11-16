"""Analytics Chat over HTTP: ask a question, follow the answer as it's worked out, and read a
conversation back. Each question is a run of kind `chat`, streamed like any run from
`/api/runs/{run_id}/events`. Conversations are private to whoever started them.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field

from agent.api.auth import User, require_builder
from agent.harness.errors import NotFound
from agent.semantic.charts import ChartSpec

router = APIRouter(prefix="/api/chats", tags=["chat"])


class Ask(BaseModel):
    prompt: str = Field(max_length=4000)
    thread_id: str | None = None
    workbook_chart: ChartSpec | None = Field(default=None, description="Asked from a workbook: the open tab's query")


def _services(request: Request) -> Any:
    return request.app.state.services


def _own_thread(services: Any, thread_id: str, user: User) -> list[dict[str, Any]]:
    turns = services.runs.turns(thread_id)
    if not turns or turns[0]["created_by"] != user.email:
        raise NotFound("no such conversation")  # not 403, which would confirm it exists
    return turns


@router.post("", status_code=202)
def ask(body: Ask, request: Request, user: User = Depends(require_builder)) -> dict[str, str]:
    services = _services(request)
    if body.thread_id:
        _own_thread(services, body.thread_id, user)
    current = body.workbook_chart.model_dump(mode="json") if body.workbook_chart else None
    return services.runs.start_chat(body.prompt, thread_id=body.thread_id, user_id=user.email,
                                    access=services.access_of(user), current_chart=current)


@router.get("")
def conversations(request: Request, user: User = Depends(require_builder)) -> list[dict[str, Any]]:
    return _services(request).runs.chats(user_id=user.email)


@router.get("/{thread_id}")
def conversation(thread_id: str, request: Request, user: User = Depends(require_builder)) -> dict[str, Any]:
    turns = _own_thread(_services(request), thread_id, user)
    return {"thread_id": thread_id, "turns": [{key: value for key, value in turn.items() if key != "created_by"}
                                              for turn in turns]}
