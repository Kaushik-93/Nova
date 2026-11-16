"""Workbooks over HTTP. Each person sees and changes only their own. A tab's numbers are fetched like
any chart's, from `/api/semantic/chart`, and a tab can be added to a dashboard someone may edit.
"""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Depends, Request
from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field

from agent.api.auth import User, require_builder
from agent.api.projects import editable_project, find_sheet, refuse_if_running
from agent.api.semantic import _identity
from agent.dashboard_agent import dashboard_key_for
from agent.dashboards import catalogs_of, filter_reach, load_spec, published_model, run_chart
from agent.harness.errors import InvalidRequest
from agent.semantic.charts import ChartSpec, DashboardSpec
from agent.workbooks import (Workbook, add_tab, create_workbook, delete_tab, delete_workbook, find_tab, list_workbooks,
                             own_workbook, rename_workbook, save_tab, with_chart)

router = APIRouter(prefix="/api/workbooks", tags=["workbooks"])


class NewWorkbook(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    chart: ChartSpec | None = None


class WorkbookChange(BaseModel):
    name: str = Field(min_length=1, max_length=120)


class NewTab(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=80)
    chart: ChartSpec | None = None


class TabChange(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=80)
    chart: ChartSpec | None = None
    clear: bool = Field(default=False, description="Empty the tab's query")


class ToDashboard(BaseModel):
    project: str
    sheet: str | None = Field(default=None, description="An existing sheet; without one, a new sheet is made")
    sheet_name: str | None = Field(default=None, min_length=1, max_length=120)


def _services(request: Request) -> Any:
    return request.app.state.services


def _describe(workbook: Workbook) -> dict[str, Any]:
    return {"slug": workbook.slug, "name": workbook.name, "updated_at": workbook.updated_at,
            "tabs": [{"id": tab.id, "name": tab.name, "position": tab.position,
                      "chart": tab.chart.model_dump(mode="json") if tab.chart else None} for tab in workbook.tabs]}


def _own(request: Request, slug: str, user: User) -> Workbook:
    return own_workbook(_services(request).pool, slug, owner=user.email)


@router.get("")
def workbooks(request: Request, user: User = Depends(require_builder)) -> list[dict[str, Any]]:
    return list_workbooks(_services(request).pool, owner=user.email)


@router.post("", status_code=201)
def new_workbook(body: NewWorkbook, request: Request, user: User = Depends(require_builder)) -> dict[str, str]:
    name = body.name or (body.chart.title if body.chart else "Untitled workbook")
    return {"slug": create_workbook(_services(request).pool, owner=user.email, name=name, chart=body.chart)}


@router.get("/{slug}")
def workbook(slug: str, request: Request, user: User = Depends(require_builder)) -> dict[str, Any]:
    return _describe(_own(request, slug, user))


@router.patch("/{slug}")
def change_workbook(slug: str, body: WorkbookChange, request: Request, user: User = Depends(require_builder)) -> dict[str, Any]:
    rename_workbook(_services(request).pool, _own(request, slug, user), body.name)
    return _describe(_own(request, slug, user))


@router.delete("/{slug}")
def remove_workbook(slug: str, request: Request, user: User = Depends(require_builder)) -> dict[str, bool]:
    delete_workbook(_services(request).pool, _own(request, slug, user))
    return {"deleted": True}


@router.post("/{slug}/tabs", status_code=201)
def new_tab(slug: str, body: NewTab, request: Request, user: User = Depends(require_builder)) -> dict[str, Any]:
    tab = add_tab(_services(request).pool, _own(request, slug, user), name=body.name, chart=body.chart)
    return {"id": tab.id, "name": tab.name, "position": tab.position, "chart": body.chart.model_dump(mode="json") if body.chart else None}


@router.put("/{slug}/tabs/{tab_id}")
def change_tab(slug: str, tab_id: str, body: TabChange, request: Request, user: User = Depends(require_builder)) -> dict[str, Any]:
    workbook = _own(request, slug, user)
    tab = save_tab(_services(request).pool, workbook, find_tab(workbook, tab_id), name=body.name, chart=body.chart,
                   clear=body.clear)
    return {"id": tab.id, "name": tab.name, "position": tab.position, "chart": tab.chart.model_dump(mode="json") if tab.chart else None}


@router.delete("/{slug}/tabs/{tab_id}")
def remove_tab(slug: str, tab_id: str, request: Request, user: User = Depends(require_builder)) -> dict[str, bool]:
    workbook = _own(request, slug, user)
    delete_tab(_services(request).pool, workbook, find_tab(workbook, tab_id))
    return {"deleted": True}


@router.post("/{slug}/tabs/{tab_id}/to-dashboard")
def to_dashboard(slug: str, tab_id: str, body: ToDashboard, request: Request,
                 user: User = Depends(require_builder)) -> dict[str, str]:
    """Copy a tab's chart onto a dashboard this person may edit: an existing sheet, or a new one in
    the project. It's run as them first, so only a chart that works is added."""
    services = _services(request)
    tab = find_tab(_own(request, slug, user), tab_id)
    if tab.chart is None:
        raise InvalidRequest("this tab has no query yet")
    project = editable_project(services, body.project, user)
    identity, _ = _identity(services, user)
    if body.sheet:
        sheet = find_sheet(project, body.sheet)
        refuse_if_running(services, [sheet])
        spec, _ = load_spec(services.pool, sheet.slug)
        if spec is None:
            raise InvalidRequest("this sheet was built before Nova drew its own dashboards; rebuild it first")
        sheet_slug, thread_id = sheet.slug, sheet.thread_id
    else:
        thread_id = f"sheet-{uuid.uuid4().hex[:12]}"
        sheet_slug = dashboard_key_for(thread_id)
        spec = DashboardSpec(title=body.sheet_name or tab.chart.title)
    updated = filter_reach(services.cube, identity, with_chart(spec, tab.chart))
    added = updated.charts[-1].key
    run_chart(services.cube, identity, updated, added, model=published_model(services.skills))
    catalogs = catalogs_of(updated, services.skills)
    with services.pool.connection() as conn:
        if body.sheet:
            conn.execute("UPDATE dashboards SET spec = %s, catalogs = %s, updated_at = now() WHERE slug = %s",
                         (Jsonb(updated.model_dump(mode="json")), catalogs, sheet_slug))
        else:
            conn.execute(
                """INSERT INTO dashboards (slug, thread_id, title, summary, created_by, catalogs, project_id, sheet_name,
                                          position, spec)
                   VALUES (%s, %s, %s, '', %s, %s, %s, %s,
                           (SELECT COALESCE(MAX(position) + 1, 0) FROM dashboards WHERE project_id = %s), %s)""",
                (sheet_slug, thread_id, updated.title, user.email, catalogs, project.id, updated.title, project.id,
                 Jsonb(updated.model_dump(mode="json"))))
        conn.execute("UPDATE projects SET updated_at = now() WHERE id = %s", (project.id,))
    return {"project": project.slug, "sheet": sheet_slug, "key": added}
