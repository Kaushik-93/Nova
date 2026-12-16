"""Dashboards: list, open, rename, delete, and each chart's data."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

from agent.charts import DashboardSpec, run_chart
from agent.harness.errors import NotFound

router = APIRouter(prefix="/api/dashboards", tags=["dashboards"])


class Rename(BaseModel):
    title: str = Field(min_length=1, max_length=120)


def services(request: Request) -> Any:
    return request.app.state.services


def load(request: Request, slug: str) -> dict[str, Any]:
    app = services(request)
    row = app.db.one("SELECT slug, thread_id, title, summary, updated_at, spec FROM dashboards WHERE slug = ?", (slug,))
    if row is None:
        raise NotFound(f"no dashboard {slug}")
    first = app.db.one("SELECT prompt FROM runs WHERE thread_id = ? AND kind = 'dashboard' ORDER BY started_at LIMIT 1",
                       (row["thread_id"] or "",))
    spec = DashboardSpec.model_validate_json(row.pop("spec"))
    return {**row, "spec": spec.model_dump(mode="json"), "prompt": first["prompt"] if first else None}


@router.get("")
def dashboards(request: Request) -> list[dict[str, Any]]:
    return services(request).db.all("SELECT slug, thread_id, title, summary, updated_at FROM dashboards "
                                    "ORDER BY updated_at DESC")


@router.get("/{slug}")
def dashboard(slug: str, request: Request) -> dict[str, Any]:
    return load(request, slug)


@router.patch("/{slug}")
def rename(slug: str, body: Rename, request: Request) -> dict[str, Any]:
    current = load(request, slug)
    spec = DashboardSpec.model_validate({**current["spec"], "title": body.title})
    services(request).db.run("UPDATE dashboards SET title = ?, spec = ?, updated_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now') "
                             "WHERE slug = ?", (body.title, spec.model_dump_json(), slug))
    return load(request, slug)


@router.delete("/{slug}")
def delete(slug: str, request: Request) -> dict[str, Any]:
    if not services(request).db.run("DELETE FROM dashboards WHERE slug = ?", (slug,)):
        raise NotFound(f"no dashboard {slug}")
    return {}


@router.post("/{slug}/charts/{key}/data")
def chart_data(slug: str, key: str, request: Request) -> dict[str, Any]:
    spec = DashboardSpec.model_validate(load(request, slug)["spec"])
    chart = spec.chart(key)
    if chart is None:
        raise NotFound(f"no chart {key} on {slug}")
    return run_chart(services(request).clickhouse, chart)
