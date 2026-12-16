"""Sources (the databases in ClickHouse) and their skills."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

from agent.harness.errors import InvalidRequest, NotFound
from agent.skills import MAX_SKILL_CHARS, check_name

router = APIRouter(tags=["sources"])


class SkillBody(BaseModel):
    markdown: str = Field(max_length=MAX_SKILL_CHARS)


def services(request: Request) -> Any:
    return request.app.state.services


@router.get("/api/sources")
def sources(request: Request) -> list[dict[str, Any]]:
    return services(request).skills.sources()


@router.post("/api/sources/{slug}/learn", status_code=202)
def learn(slug: str, request: Request) -> dict[str, str]:
    app = services(request)
    database = check_name(slug)
    found = next((source for source in app.skills.sources() if source["database"] == database), None)
    if found is None:
        raise NotFound(f"no database {database} in ClickHouse")
    if found["status"] == "learning":
        raise InvalidRequest(f"{database} is being learned already")
    app.skills.set_status(database, "learning")
    return app.runs.start("learn", f"Learn {database}", thread_id=f"learn-{database}", database=database)


@router.get("/api/skills/{slug}")
def skill(slug: str, request: Request) -> dict[str, Any]:
    return services(request).skills.detail(check_name(slug))


@router.put("/api/skills/{slug}")
def save_skill(slug: str, body: SkillBody, request: Request) -> dict[str, Any]:
    skills = services(request).skills
    database = check_name(slug)
    if skills.read(database) is None:
        raise NotFound(f"{database} hasn't been learned yet")
    if not body.markdown.strip():
        raise InvalidRequest("a skill can't be empty")
    skills.write(database, body.markdown, edited=True)
    return skills.detail(database)
