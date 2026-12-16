"""What an agent run works with, and the tools built on it.

Tools close over the run, so the model never handles a connection or a credential. They're
shaped for small local models as well as large ones: flat arguments rather than nested objects,
short descriptions, and results capped so they fit a small context window. A tool reports a
problem as text starting with FAILED, which the model can read and fix, rather than raising.
"""

from __future__ import annotations

import functools
import re
import uuid
from dataclasses import dataclass, field
from typing import Any, Callable

from langchain_core.tools import BaseTool, StructuredTool
from pydantic import BaseModel, Field, ValidationError, field_validator

from agent.charts import SHAPES, TIME_SERIES, ChartSpec, DashboardSpec, Grain, Slot, Viz, default_rows, run_chart
from agent.clickhouse import ClickHouse, QueryResult
from agent.config import Settings
from agent.db import Database, dumps
from agent.harness.budgets import BudgetLimits, RunBudget
from agent.harness.errors import BudgetExceeded, NovaError
from agent.harness.middleware import EventSink
from agent.harness.untrusted import wrap_untrusted
from agent.skills import Skills

MAX_ROWS_SHOWN = 25
MAX_RESULT_CHARS = 2_500
MAX_SKILL_CHARS_SHOWN = 24_000
MAX_CHARTS = 12


@dataclass
class BuildState:
    """The dashboard a run is building. It survives a budget stop, so the run reports what exists."""

    slug: str
    thread_id: str
    spec: DashboardSpec | None = None
    laid_out: bool = False
    saved: bool = False
    finished: bool = False
    summary: str = ""
    warnings: list[str] = field(default_factory=list)


@dataclass
class Runtime:
    settings: Settings
    db: Database
    clickhouse: ClickHouse
    skills: Skills
    budget: RunBudget
    run_id: str
    sources: list[dict[str, Any]]
    state: BuildState
    sink: EventSink | None = None

    def emit(self, event: str, **fields: Any) -> None:
        """Tell the live view something happened. Ids and labels only: data is fetched when shown."""
        if self.sink:
            self.sink({"event": event, "agent": "main", "run_id": self.run_id, **fields})

    def save_dashboard(self) -> None:
        state, spec = self.state, self.state.spec
        if spec is None:
            return
        self.db.run("""INSERT INTO dashboards (slug, thread_id, title, summary, spec) VALUES (?, ?, ?, ?, ?)
                       ON CONFLICT (slug) DO UPDATE SET title = excluded.title, spec = excluded.spec,
                         summary = CASE WHEN excluded.summary != '' THEN excluded.summary ELSE dashboards.summary END,
                         updated_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now')""",
                    (state.slug, state.thread_id, spec.title, state.summary, dumps(spec.model_dump(mode="json"))))
        first = not state.saved
        state.saved = True
        self.emit("dashboard_ready" if first else "dashboard_updated", slug=state.slug, title=spec.title)


def make_runtime(settings: Settings, db: Database, clickhouse: ClickHouse, skills: Skills, *, run_id: str,
                 thread_id: str, sink: EventSink | None = None, limits: BudgetLimits | None = None) -> Runtime:
    budget = RunBudget(limits or BudgetLimits(max_steps=settings.nova_max_steps, max_tokens=settings.nova_max_tokens,
                                              max_wall_seconds=settings.nova_max_wall_seconds,
                                              max_sql_queries=settings.nova_max_sql_queries))
    return Runtime(settings=settings, db=db, clickhouse=clickhouse, skills=skills, budget=budget, run_id=run_id,
                   sources=skills.ready(), state=BuildState(slug=dashboard_slug(thread_id), thread_id=thread_id),
                   sink=sink)


def dashboard_slug(thread_id: str) -> str:
    """A conversation builds one dashboard, so its slug follows from the thread."""
    return f"dash-{uuid.uuid5(uuid.NAMESPACE_URL, thread_id).hex[:12]}"


def reporting_failures(func: Callable[..., str]) -> Callable[..., str]:
    """Turn a problem into text the model can act on. A spent budget still stops the run."""

    @functools.wraps(func)
    def wrapper(*args: Any, **kwargs: Any) -> str:
        try:
            return func(*args, **kwargs)
        except BudgetExceeded:
            raise
        except NovaError as error:
            return f"FAILED: {error.message}"
        except ValidationError as error:
            problems = "; ".join(f"{'.'.join(str(p) for p in item['loc']) or 'chart'}: {item['msg']}"
                                 for item in error.errors())
            return f"FAILED: {problems}"

    return wrapper


def rows_text(rows: list[dict[str, Any]], *, truncated: bool = False) -> str:
    """Rows for the model: compact, capped, and marked as data."""
    if not rows:
        return "(no rows)"
    columns = list(rows[0])
    lines = [" | ".join(columns)]
    for row in rows[:MAX_ROWS_SHOWN]:
        lines.append(" | ".join("" if row[c] is None else str(row[c])[:60] for c in columns))
    text = "\n".join(lines)[:MAX_RESULT_CHARS]
    more = len(rows) - MAX_ROWS_SHOWN
    if more > 0 or truncated:
        text += f"\n… {'more' if truncated else more} rows not shown"
    return wrap_untrusted(text)


# --- Reading: skills and SQL ---------------------------------------------------------------------

class SkillInput(BaseModel):
    name: str = Field(description="The database name, as listed")


class SqlInput(BaseModel):
    sql: str = Field(description="One ClickHouse SELECT. Write database.table")


def make_load_skill(runtime: Runtime) -> BaseTool:
    @reporting_failures
    def load_skill(name: str) -> str:
        """Read a database's skill: its tables, joins, metric definitions and pitfalls. Do this before
        writing SQL against it."""
        known = {source["database"] for source in runtime.sources}
        if name not in known:
            return f"FAILED: no source called {name!r}. Sources: {sorted(known) or 'none'}"
        markdown = runtime.skills.read(name) or ""
        if len(markdown) > MAX_SKILL_CHARS_SHOWN:
            markdown = markdown[:MAX_SKILL_CHARS_SHOWN] + "\n… (cut short)"
        return markdown

    return StructuredTool.from_function(func=load_skill, name="load_skill", args_schema=SkillInput)


def make_run_sql(runtime: Runtime) -> BaseTool:
    @reporting_failures
    def run_sql(sql: str) -> str:
        """Run a read-only ClickHouse query to look at the data. Aggregate: you see at most 25 rows."""
        runtime.budget.spend_query()
        result = runtime.clickhouse.query(sql, limit=200)
        return f"{result.row_count} rows\n{rows_text(result.rows, truncated=result.truncated)}"

    return StructuredTool.from_function(func=run_sql, name="run_sql", args_schema=SqlInput)


# --- Charts ----------------------------------------------------------------------------------------

class ChartInput(BaseModel):
    """A chart's arguments, flat. Everything rarer goes in `options`. Only `sql` is required: Nova
    works out what's left out from the query's result, which spares small models a failed call."""

    title: str = Field(default="", description="What it shows, in plain words")
    sql: str = Field(description="One ClickHouse SELECT. Alias every column the chart uses")
    viz: Viz | None = Field(default=None, description="big_number, line, bar, pie, table, area, … Left out: guessed")
    key: str = Field(default="", description="snake_case id, e.g. revenue_by_month. Left out: from the title")
    measures: list[str] = Field(default_factory=list, description="Numeric result columns. Left out: all numeric ones")
    dimensions: list[str] = Field(default_factory=list, description="Category result columns")
    time_dimension: str | None = Field(default=None, description="Result column with the period start, for trends")
    grain: Grain | None = Field(default=None, description="day, week, month, quarter or year")
    labels: dict[str, str] = Field(default_factory=dict, description="Column -> display name")
    formats: dict[str, str] = Field(default_factory=dict, description="Column -> currency, percent or number")
    options: dict[str, Any] = Field(default_factory=dict, description="Rarer settings, e.g. {\"horizontal\": true}")

    @field_validator("formats", "labels", mode="before")
    @classmethod
    def _a_mapping(cls, value: Any) -> Any:
        return value if isinstance(value, dict) else {}

    @field_validator("measures", "dimensions", mode="before")
    @classmethod
    def _a_name_is_a_list(cls, value: Any) -> Any:
        """Small models often send one column as a string, or a comma-separated list."""
        if isinstance(value, str):
            return [part.strip() for part in value.split(",") if part.strip()]
        return [] if value is None else value


NUMERIC = re.compile(r"Int|Float|Decimal")
FORMATS = ("currency", "percent", "number")


def guess_grain(values: list[Any]) -> str:
    days = [str(value)[:10] for value in values if value]
    if days and all(day[5:] == "01-01" for day in days):
        return "year"
    if days and all(day.endswith("-01") for day in days):
        return "quarter" if all(day[5:7] in ("01", "04", "07", "10") for day in days) and len(days) > 1 else "month"
    return "day"


def fill_in(fields: dict[str, Any], result: QueryResult) -> dict[str, Any]:
    """What a chart left out, from its query's result: numeric columns are measures, a date column is
    time, other columns are dimensions, and the chart kind follows from that."""
    columns = {column["name"]: column["type"] for column in result.columns}
    time = fields.get("time_dimension") or next((name for name, kind in columns.items() if "Date" in kind
                                                 and name not in fields.get("dimensions", [])), None)
    measures = fields.get("measures") or [name for name, kind in columns.items()
                                          if NUMERIC.search(kind) and name != time and name not in fields.get("dimensions", [])]
    dimensions = fields.get("dimensions") or [name for name in columns if name not in measures and name != time]
    viz = fields.get("viz")
    if not viz:
        if time and result.row_count > 1:
            viz = "line"
        elif not dimensions and len(measures) == 1 and result.row_count == 1:
            viz = "big_number"
        elif dimensions and len(measures) == 1:
            viz = "bar"
        else:
            viz = "table"
    shape = SHAPES.get(Viz(viz))
    if shape:  # keep within what the chart takes
        measures = measures[:shape.measures[1]]
        dimensions = dimensions[:shape.dimensions[1]]
    fields = {**fields, "viz": viz, "measures": measures, "dimensions": dimensions}
    if time and (Viz(viz) in TIME_SERIES or viz in ("bar", "area", "table", "calendar")):
        fields["time_dimension"] = time
        fields.setdefault("grain", guess_grain([row.get(time) for row in result.rows]))
        if Viz(viz) in TIME_SERIES:
            fields["dimensions"] = dimensions[:1] if viz != "big_number_trend" else []
    return fields


def chart_from(args: dict[str, Any], clickhouse: ClickHouse | None = None) -> ChartSpec:
    args = dict(args)
    options = args.pop("options", None) or {}
    fields = {**options, **{k: v for k, v in args.items() if v not in (None, "", [], {})}}
    for name in ("measures", "dimensions"):
        fields[name] = ChartInput._a_name_is_a_list(fields.get(name))
    # Formats the chart can't use, such as {"currency": "USD"}, are dropped rather than failing it.
    fields["formats"] = {column: kind for column, kind in (fields.get("formats") or {}).items()
                         if kind in FORMATS}
    fields["labels"] = {str(k): str(v) for k, v in (fields.get("labels") or {}).items()}
    if not fields.get("title"):
        fields["title"] = str(fields.get("key") or "Chart").replace("_", " ").capitalize()
    if not fields.get("key"):
        fields["key"] = re.sub(r"[^a-z0-9]+", "_", fields["title"].lower()).strip("_")[:40] or "chart"
        if not fields["key"][0].isalpha():
            fields["key"] = f"c_{fields['key']}"[:40]
    if clickhouse is not None and fields.get("sql") and (not fields.get("measures") or not fields.get("viz")):
        fields = fill_in(fields, clickhouse.query(fields["sql"], limit=200))
    return ChartSpec.model_validate(fields)


def check_chart(runtime: Runtime, chart: ChartSpec) -> dict[str, Any]:
    runtime.budget.spend_query()
    return run_chart(runtime.clickhouse, chart, max_rows=runtime.settings.nova_max_rows)


def make_chart_tools(runtime: Runtime) -> list[BaseTool]:
    state = runtime.state

    def current() -> DashboardSpec:
        if state.spec is None:
            state.spec = DashboardSpec(title="Dashboard")
        return state.spec

    def relayout(spec: DashboardSpec) -> DashboardSpec:
        """Until the agent lays it out, the dashboard shows every chart in a default layout."""
        if state.laid_out:
            placed = {slot.key for row in spec.rows for slot in row}
            extra = [[Slot(key=chart.key)] for chart in spec.charts if chart.key not in placed]
            rows = [[slot for slot in row if spec.chart(slot.key)] for row in spec.rows] + extra
            return spec.model_copy(update={"rows": [row for row in rows if row]})
        return spec.model_copy(update={"rows": default_rows(spec.charts)})

    @reporting_failures
    def create_chart(**args: Any) -> str:
        """Add a chart to the dashboard, or replace the one with the same key. It runs straight away."""
        chart = chart_from(args, runtime.clickhouse)
        spec = current()
        exists = spec.chart(chart.key) is not None
        if not exists and len(spec.charts) >= MAX_CHARTS:
            return f"FAILED: the dashboard has {len(spec.charts)} charts already. Reuse a key or finish."
        result = check_chart(runtime, chart)
        charts = [c for c in spec.charts if c.key != chart.key] + [chart]
        state.spec = relayout(DashboardSpec(title=spec.title, charts=charts, rows=spec.rows))
        runtime.save_dashboard()
        runtime.emit("chart_ready", key=chart.key, title=chart.title, viz=chart.viz.value, slug=state.slug)
        if result["row_count"] == 0:
            return f"{chart.key} saved, but it returned no rows. Check its filters."
        return f"{chart.key} saved: {result['row_count']} rows.\n{rows_text(result['rows'][:5])}"

    class KeyInput(BaseModel):
        key: str

    @reporting_failures
    def remove_chart(key: str) -> str:
        """Remove a chart from the dashboard."""
        spec = current()
        if spec.chart(key) is None:
            return f"FAILED: no chart {key}. Charts: {[c.key for c in spec.charts]}"
        state.spec = relayout(spec.model_copy(update={"charts": [c for c in spec.charts if c.key != key]}))
        runtime.save_dashboard()
        return f"Removed {key}."

    class LayoutInput(BaseModel):
        title: str = Field(default="", description="The dashboard's title")
        rows: list[list[str]] = Field(description="Chart keys, row by row, e.g. [[\"kpi_a\", \"kpi_b\"], [\"trend\"]]")

    @reporting_failures
    def set_layout(rows: list[list[str]], title: str = "") -> str:
        """Optional: title the dashboard and order its charts in rows. Big numbers go in rows of their own."""
        spec = current()
        laid = DashboardSpec(title=title or spec.title, charts=spec.charts, rows=[[Slot(key=k) for k in row] for row in rows if row])
        state.spec, state.laid_out = relayout(laid), True
        runtime.save_dashboard()
        return f"Laid out {sum(len(row) for row in rows)} charts in {len(rows)} rows."

    @reporting_failures
    def get_dashboard() -> str:
        """Read the dashboard so far: its title, charts and layout."""
        if state.spec is None or not state.spec.charts:
            return "No charts yet."
        return state.spec.model_dump_json(exclude_defaults=True)[:6000]

    class FinishInput(BaseModel):
        title: str = Field(default="", description="The dashboard's title")
        summary: str = Field(default="", description="Two or three sentences: what it shows and how its numbers are defined")

    @reporting_failures
    def finish_dashboard(title: str = "", summary: str = "") -> str:
        """Finish. Every chart runs again; you're done only if they all return rows."""
        spec = current()
        if not spec.charts:
            return "FAILED: there are no charts yet. Create some with create_chart first."
        problems = []
        for chart in spec.charts:
            try:
                if check_chart(runtime, chart)["row_count"] == 0:
                    problems.append(f"{chart.key}: no rows")
            except NovaError as error:
                if isinstance(error, BudgetExceeded):
                    raise
                problems.append(f"{chart.key}: {error.message}")
        state.spec = spec.model_copy(update={"title": (title or spec.title)[:120]})
        state.summary = summary
        if problems and state.warnings != problems:
            state.warnings = problems
            runtime.save_dashboard()
            return "FAILED: fix or remove these charts, then finish again:\n" + "\n".join(problems)
        state.warnings = problems
        state.finished = True
        runtime.save_dashboard()
        return "Finished. Reply with a short summary for the person."

    return [
        StructuredTool.from_function(func=create_chart, name="create_chart", args_schema=ChartInput),
        StructuredTool.from_function(func=remove_chart, name="remove_chart", args_schema=KeyInput),
        StructuredTool.from_function(func=set_layout, name="set_layout", args_schema=LayoutInput),
        StructuredTool.from_function(func=get_dashboard, name="get_dashboard"),
        StructuredTool.from_function(func=finish_dashboard, name="finish_dashboard", args_schema=FinishInput),
    ]


def finish_anyway(runtime: Runtime) -> bool:
    """A model, often a small one, can stop without calling finish_dashboard. If it made charts that
    work, keep them as the dashboard rather than throwing the work away."""
    state = runtime.state
    if state.finished or state.spec is None or not state.spec.charts:
        return state.finished
    working = []
    for chart in state.spec.charts:
        try:
            if check_chart(runtime, chart)["row_count"]:
                working.append(chart)
        except NovaError:
            continue
    if not working:
        return False
    kept = {chart.key for chart in working}
    dropped = len(state.spec.charts) != len(working)
    rows = [[slot for slot in row if slot.key in kept] for row in state.spec.rows]
    state.spec = DashboardSpec(title=state.spec.title, charts=working, rows=[row for row in rows if row]
                               or default_rows(working))
    state.warnings.append("The agent stopped before finishing, so Nova kept the charts that work"
                          + (" and dropped the rest." if dropped else "."))
    state.finished = True
    runtime.save_dashboard()
    return True
