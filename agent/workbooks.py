"""Workbooks: someone's own explorations of the semantic layer. Each tab holds one query, kept as a
chart spec so it can be drawn the way a dashboard draws it, or copied onto a dashboard as it is.

A workbook is private to whoever made it. Its numbers come from Cube as that person, like every
other chart, so a tab copied onto a shared dashboard shows each viewer their own rows.
"""

from __future__ import annotations

from typing import Any

from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool
from pydantic import BaseModel, Field

from agent.harness.errors import InvalidRequest, NotFound
from agent.projects import new_slug
from agent.semantic.charts import ChartSpec, DashboardSpec, Slot

MAX_TABS = 30
MAX_CHARTS_ON_A_DASHBOARD = 24  # as many as the agent may build (agent/tools/dashboard_tools.py)


class Tab(BaseModel):
    id: str
    name: str
    position: int
    chart: ChartSpec | None = None


class Workbook(BaseModel):
    id: str
    slug: str
    name: str
    created_by: str
    updated_at: Any = None
    tabs: list[Tab] = Field(default_factory=list)


def create_workbook(pool: ConnectionPool, *, owner: str, name: str, chart: ChartSpec | None) -> str:
    with pool.connection() as conn:
        workbook_id, slug = conn.execute(
            "INSERT INTO workbooks (slug, name, created_by) VALUES (%s, %s, %s) RETURNING id, slug",
            (new_slug(name, fallback="workbook"), name, owner)).fetchone()
        conn.execute("INSERT INTO workbook_tabs (workbook_id, name, position, chart) VALUES (%s, %s, 0, %s)",
                     (workbook_id, chart.title if chart else "Query 1", _json(chart)))
    return slug


def list_workbooks(pool: ConnectionPool, *, owner: str) -> list[dict[str, Any]]:
    with pool.connection() as conn:
        cursor = conn.execute(
            """SELECT w.slug, w.name, w.updated_at, count(t.id) AS tabs
               FROM workbooks w LEFT JOIN workbook_tabs t ON t.workbook_id = w.id
               WHERE w.created_by = %s GROUP BY w.id ORDER BY w.updated_at DESC""", (owner,))
        columns = [c.name for c in cursor.description]
        return [dict(zip(columns, row)) for row in cursor.fetchall()]


def own_workbook(pool: ConnectionPool, slug: str, *, owner: str) -> Workbook:
    """A workbook, if it's this person's. Anyone else is told it doesn't exist."""
    with pool.connection() as conn:
        row = conn.execute("SELECT id::text, slug, name, created_by, updated_at FROM workbooks WHERE slug = %s",
                           (slug,)).fetchone()
        if row is None or row[3] != owner:
            raise NotFound(f"no workbook {slug}")
        tabs = conn.execute("""SELECT id::text, name, position, chart FROM workbook_tabs WHERE workbook_id = %s
                               ORDER BY position, created_at""", (row[0],)).fetchall()
    workbook = Workbook(**dict(zip(("id", "slug", "name", "created_by", "updated_at"), row)))
    workbook.tabs = [Tab(id=tab_id, name=name, position=position, chart=_chart(chart))
                     for tab_id, name, position, chart in tabs]
    return workbook


def _chart(stored: dict[str, Any] | None) -> ChartSpec | None:
    """A stored chart, or None if it no longer fits the current rules: the tab then starts empty
    rather than the whole workbook failing to open."""
    if not stored:
        return None
    try:
        return ChartSpec.model_validate(stored)
    except ValueError:
        return None


def _json(chart: ChartSpec | None) -> Jsonb | None:
    return Jsonb(chart.model_dump(mode="json")) if chart else None


def _touch(conn: Any, workbook: Workbook) -> None:
    conn.execute("UPDATE workbooks SET updated_at = now() WHERE id = %s", (workbook.id,))


def rename_workbook(pool: ConnectionPool, workbook: Workbook, name: str) -> None:
    with pool.connection() as conn:
        conn.execute("UPDATE workbooks SET name = %s, updated_at = now() WHERE id = %s", (name, workbook.id))


def delete_workbook(pool: ConnectionPool, workbook: Workbook) -> None:
    with pool.connection() as conn:
        conn.execute("DELETE FROM workbooks WHERE id = %s", (workbook.id,))


def add_tab(pool: ConnectionPool, workbook: Workbook, *, name: str | None, chart: ChartSpec | None) -> Tab:
    if len(workbook.tabs) >= MAX_TABS:
        raise InvalidRequest(f"a workbook holds at most {MAX_TABS} tabs")
    position = max((tab.position for tab in workbook.tabs), default=-1) + 1
    name = name or (chart.title if chart else f"Query {len(workbook.tabs) + 1}")
    with pool.connection() as conn:
        tab_id = conn.execute("""INSERT INTO workbook_tabs (workbook_id, name, position, chart) VALUES (%s, %s, %s, %s)
                                 RETURNING id::text""", (workbook.id, name, position, _json(chart))).fetchone()[0]
        _touch(conn, workbook)
    return Tab(id=tab_id, name=name, position=position, chart=chart)


def find_tab(workbook: Workbook, tab_id: str) -> Tab:
    tab = next((tab for tab in workbook.tabs if tab.id == tab_id), None)
    if tab is None:
        raise NotFound(f"no tab {tab_id}")
    return tab


def save_tab(pool: ConnectionPool, workbook: Workbook, tab: Tab, *, name: str | None, chart: ChartSpec | None,
             clear: bool = False) -> Tab:
    """Change a tab's name, its chart, or both. `clear` empties the chart."""
    tab = tab.model_copy(update={"name": name or tab.name, "chart": None if clear else chart or tab.chart})
    with pool.connection() as conn:
        conn.execute("UPDATE workbook_tabs SET name = %s, chart = %s, updated_at = now() WHERE id = %s",
                     (tab.name, _json(tab.chart), tab.id))
        _touch(conn, workbook)
    return tab


def delete_tab(pool: ConnectionPool, workbook: Workbook, tab: Tab) -> None:
    if len(workbook.tabs) == 1:
        raise InvalidRequest("a workbook keeps at least one tab; delete the workbook instead")
    with pool.connection() as conn:
        conn.execute("DELETE FROM workbook_tabs WHERE id = %s", (tab.id,))
        _touch(conn, workbook)


def with_chart(spec: DashboardSpec, chart: ChartSpec) -> DashboardSpec:
    """A dashboard with one more chart, in a row of its own at the bottom. Its key is made unique; the
    caller works out the filters again, since the new chart may or may not be reachable by them."""
    if len(spec.charts) >= MAX_CHARTS_ON_A_DASHBOARD:
        raise InvalidRequest("this dashboard already has as many charts as it can hold")
    keys = {existing.key for existing in spec.charts}
    key, number = chart.key, 2
    while key in keys:
        key, number = f"{chart.key[:36]}_{number}", number + 1
    added = chart.model_copy(update={"key": key})
    rows = [*spec.rows, [Slot(key=key)]] if spec.rows else []  # without rows, every chart is laid out by default
    return DashboardSpec.model_validate({**spec.model_dump(mode="json"),
                                         "charts": [*(c.model_dump(mode="json") for c in spec.charts), added.model_dump(mode="json")],
                                         "rows": [[slot.model_dump() for slot in row] for row in rows]})
