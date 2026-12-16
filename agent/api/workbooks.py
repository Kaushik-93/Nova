"""Workbooks: tabs of SQL, each with a chart, that can be added to a dashboard."""

from __future__ import annotations

import re
import uuid
from typing import Any

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

from agent.charts import KEY, ChartSpec, DashboardSpec, Slot
from agent.db import NOW, dumps, loads
from agent.harness.errors import InvalidRequest, NotFound

router = APIRouter(prefix="/api/workbooks", tags=["workbooks"])
MAX_TABS = 30


class NewWorkbook(BaseModel):
    name: str | None = Field(default=None, max_length=120)
    chart: ChartSpec | None = None


class Rename(BaseModel):
    name: str = Field(min_length=1, max_length=120)


class NewTab(BaseModel):
    chart: ChartSpec | None = None


class TabChange(BaseModel):
    name: str | None = Field(default=None, max_length=80)
    chart: ChartSpec | None = None
    clear: bool = False


class ToDashboard(BaseModel):
    dashboard: str | None = None
    title: str | None = Field(default=None, max_length=120)


def db(request: Request) -> Any:
    return request.app.state.services.db


def tab_out(row: dict[str, Any]) -> dict[str, Any]:
    return {"id": row["id"], "name": row["name"], "position": row["position"], "chart": loads(row["chart"])}


def get_workbook(request: Request, slug: str) -> dict[str, Any]:
    row = db(request).one("SELECT slug, name, updated_at FROM workbooks WHERE slug = ?", (slug,))
    if row is None:
        raise NotFound(f"no workbook {slug}")
    tabs = db(request).all("SELECT * FROM workbook_tabs WHERE workbook = ? ORDER BY position", (slug,))
    return {**row, "tabs": [tab_out(tab) for tab in tabs]}


def touch(request: Request, slug: str) -> None:
    db(request).run(f"UPDATE workbooks SET updated_at = {NOW} WHERE slug = ?", (slug,))


def insert_tab(request: Request, slug: str, chart: ChartSpec | None) -> dict[str, Any]:
    count = db(request).one("SELECT count(*) AS n, COALESCE(max(position) + 1, 0) AS next FROM workbook_tabs "
                            "WHERE workbook = ?", (slug,))
    if count["n"] >= MAX_TABS:
        raise InvalidRequest(f"a workbook holds at most {MAX_TABS} tabs")
    tab_id = uuid.uuid4().hex[:10]
    name = chart.title if chart else f"Query {count['next'] + 1}"
    db(request).run("INSERT INTO workbook_tabs (id, workbook, name, position, chart) VALUES (?, ?, ?, ?, ?)",
                    (tab_id, slug, name[:80], count["next"], dumps(chart.model_dump(mode="json")) if chart else None))
    touch(request, slug)
    return tab_out(db(request).one("SELECT * FROM workbook_tabs WHERE id = ?", (tab_id,)))


@router.get("")
def workbooks(request: Request) -> list[dict[str, Any]]:
    return db(request).all("""SELECT slug, name, updated_at,
                                     (SELECT count(*) FROM workbook_tabs WHERE workbook = slug) AS tabs
                              FROM workbooks ORDER BY updated_at DESC""")


@router.post("")
def create(body: NewWorkbook, request: Request) -> dict[str, str]:
    slug = f"wb-{uuid.uuid4().hex[:10]}"
    db(request).run("INSERT INTO workbooks (slug, name) VALUES (?, ?)",
                    (slug, body.name or (body.chart.title if body.chart else "Untitled workbook")))
    insert_tab(request, slug, body.chart)
    return {"slug": slug}


@router.get("/{slug}")
def workbook(slug: str, request: Request) -> dict[str, Any]:
    return get_workbook(request, slug)


@router.patch("/{slug}")
def rename(slug: str, body: Rename, request: Request) -> dict[str, Any]:
    get_workbook(request, slug)
    db(request).run(f"UPDATE workbooks SET name = ?, updated_at = {NOW} WHERE slug = ?", (body.name, slug))
    return get_workbook(request, slug)


@router.delete("/{slug}")
def delete(slug: str, request: Request) -> dict[str, Any]:
    if not db(request).run("DELETE FROM workbooks WHERE slug = ?", (slug,)):
        raise NotFound(f"no workbook {slug}")
    return {}


@router.post("/{slug}/tabs")
def add_tab(slug: str, body: NewTab, request: Request) -> dict[str, Any]:
    get_workbook(request, slug)
    return insert_tab(request, slug, body.chart)


def get_tab(request: Request, slug: str, tab_id: str) -> dict[str, Any]:
    row = db(request).one("SELECT * FROM workbook_tabs WHERE workbook = ? AND id = ?", (slug, tab_id))
    if row is None:
        raise NotFound(f"no tab {tab_id}")
    return row


@router.put("/{slug}/tabs/{tab_id}")
def save_tab(slug: str, tab_id: str, body: TabChange, request: Request) -> dict[str, Any]:
    row = get_tab(request, slug, tab_id)
    chart = None if body.clear else (dumps(body.chart.model_dump(mode="json")) if body.chart else row["chart"])
    db(request).run("UPDATE workbook_tabs SET name = ?, chart = ? WHERE id = ?", (body.name or row["name"], chart, tab_id))
    touch(request, slug)
    return tab_out(get_tab(request, slug, tab_id))


@router.delete("/{slug}/tabs/{tab_id}")
def delete_tab(slug: str, tab_id: str, request: Request) -> dict[str, Any]:
    get_tab(request, slug, tab_id)
    db(request).run("DELETE FROM workbook_tabs WHERE id = ?", (tab_id,))
    touch(request, slug)
    return {}


def unique_key(spec: DashboardSpec, wanted: str) -> str:
    base = re.sub(r"[^a-z0-9_]", "_", wanted.lower()).strip("_") or "chart"
    base = base if KEY.match(base) else f"c_{base}"[:40]
    key, number = base[:40], 2
    while spec.chart(key):
        key, number = f"{base[:36]}_{number}", number + 1
    return key


@router.post("/{slug}/tabs/{tab_id}/to-dashboard")
def to_dashboard(slug: str, tab_id: str, body: ToDashboard, request: Request) -> dict[str, str]:
    tab = get_tab(request, slug, tab_id)
    if not tab["chart"]:
        raise InvalidRequest("this tab has no chart yet")
    chart = ChartSpec.model_validate(loads(tab["chart"]))
    if body.dashboard:
        row = db(request).one("SELECT spec FROM dashboards WHERE slug = ?", (body.dashboard,))
        if row is None:
            raise NotFound(f"no dashboard {body.dashboard}")
        spec, target = DashboardSpec.model_validate_json(row["spec"]), body.dashboard
    else:
        title = (body.title or chart.title).strip()[:120]
        spec, target = DashboardSpec(title=title), f"dash-{uuid.uuid4().hex[:12]}"
    chart = chart.model_copy(update={"key": unique_key(spec, chart.key)})
    charts, slot = [*spec.charts, chart], Slot(key=chart.key)
    try:  # beside the last row's charts if it fits there, such as a number among numbers
        if not spec.rows:
            raise ValueError("no rows yet")
        spec = DashboardSpec(title=spec.title, charts=charts, rows=[*spec.rows[:-1], [*spec.rows[-1], slot]])
    except ValueError:
        spec = DashboardSpec(title=spec.title, charts=charts, rows=[*spec.rows, [slot]])
    db(request).run("""INSERT INTO dashboards (slug, title, spec) VALUES (?, ?, ?)
                       ON CONFLICT (slug) DO UPDATE SET spec = excluded.spec, updated_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now')""",
                    (target, spec.title, spec.model_dump_json()))
    return {"dashboard": target, "key": chart.key}
