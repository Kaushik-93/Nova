"""Charts and dashboards: each chart is one ClickHouse query plus how to draw its result.

`measures`, `dimensions` and the other column fields name columns of the query's result. The rules
that keep a chart drawable are here rather than in a prompt: a chart takes the columns its kind
needs, and every column it names must be in its result, checked each time it runs.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from agent.clickhouse import ClickHouse, QueryResult
from agent.harness.errors import InvalidRequest

GRID_COLUMNS = 12
MAX_KPIS_PER_ROW = 4
MAX_CHARTS_PER_ROW = 3
KEY = re.compile(r"^[a-z][a-z0-9_]{0,40}$")
Grain = Literal["day", "week", "month", "quarter", "year"]
NumberFormat = Literal["currency", "percent", "number"]


class Viz(StrEnum):
    BIG_NUMBER = "big_number"
    BIG_NUMBER_TREND = "big_number_trend"
    GAUGE = "gauge"
    BULLET = "bullet"
    LINE = "line"
    SMOOTH_LINE = "smooth_line"
    STEP_LINE = "step_line"
    AREA = "area"
    BAR = "bar"
    DOTS = "dots"
    COMBO = "combo"
    WATERFALL = "waterfall"
    PIE = "pie"
    TREEMAP = "treemap"
    SUNBURST = "sunburst"
    FUNNEL = "funnel"
    HISTOGRAM = "histogram"
    BOX_PLOT = "box_plot"
    SCATTER = "scatter"
    HEATMAP = "heatmap"
    CALENDAR = "calendar"
    RADAR = "radar"
    SANKEY = "sankey"
    NETWORK = "network"
    TREE = "tree"
    WORLD_MAP = "world_map"
    TABLE = "table"
    PIVOT = "pivot"
    WORD_CLOUD = "word_cloud"


class Stacking(StrEnum):
    NONE = "none"
    STACKED = "stacked"
    PERCENT = "percent"


KPIS = {Viz.BIG_NUMBER, Viz.BIG_NUMBER_TREND, Viz.GAUGE, Viz.BULLET}
TIME_SERIES = {Viz.LINE, Viz.SMOOTH_LINE, Viz.STEP_LINE, Viz.AREA, Viz.BIG_NUMBER_TREND}
X_AXIS_CHARTS = {*TIME_SERIES, Viz.BAR, Viz.DOTS, Viz.COMBO, Viz.WATERFALL, Viz.HEATMAP}


@dataclass(frozen=True)
class Shape:
    measures: tuple[int, int] = (1, 99)
    dimensions: tuple[int, int] = (0, 99)
    note: str = ""


SHAPES: dict[Viz, Shape] = {
    Viz.BIG_NUMBER: Shape((1, 1), (0, 0), "Set target to show progress towards it."),
    Viz.BIG_NUMBER_TREND: Shape((1, 1), (0, 0), "One row per period, oldest first: it shows the latest, its change on "
                                                "the one before, and a sparkline."),
    Viz.GAUGE: Shape((1, 1), (0, 0), "Set gauge_max, or the dial has no meaningful end."),
    Viz.BULLET: Shape((1, 1), (0, 0), "Set bullet_ranges, and target for the target line."),
    Viz.PIE: Shape((1, 1), (1, 1)),
    Viz.TREEMAP: Shape((1, 1), (1, 4), "Dimensions run from the largest grouping to the smallest."),
    Viz.SUNBURST: Shape((1, 1), (1, 4), "Dimensions run from the centre outwards."),
    Viz.FUNNEL: Shape((1, 1), (1, 1), "The dimension holds the stages, in order."),
    Viz.WATERFALL: Shape((1, 1), (0, 1), "The measure is the change at each step."),
    Viz.HISTOGRAM: Shape((1, 1), (0, 0), "Set value_dimension to the numeric column to bin; the measure counts rows "
                                         "at each value."),
    Viz.BOX_PLOT: Shape((1, 1), (1, 1), "The dimension is the groups. Set distribute_across to what each dot is."),
    Viz.SCATTER: Shape((2, 3), (1, 2), "Measures are x, y and optionally size. The first dimension is what each point "
                                       "is, and an optional second one colours them."),
    Viz.HEATMAP: Shape((1, 1), (1, 2), "It needs two axes: two dimensions, or one dimension with time on the other."),
    Viz.CALENDAR: Shape((1, 1), (0, 0), "Set time_dimension to a daily date column; it shows one square a day."),
    Viz.RADAR: Shape((3, 9), (0, 1), "Each measure is a spoke. An optional dimension draws one shape per value."),
    Viz.SANKEY: Shape((1, 1), (2, 2), "Dimensions are the source and the target."),
    Viz.NETWORK: Shape((1, 1), (2, 2), "Dimensions are the source and the target."),
    Viz.TREE: Shape((1, 1), (2, 3), "Dimensions are the id, the parent's id, and optionally a name."),
    Viz.WORD_CLOUD: Shape((1, 1), (1, 1)),
    Viz.WORLD_MAP: Shape((1, 1), (1, 1), "The dimension holds countries, in the form set by country_codes."),
    Viz.TABLE: Shape((0, 30), (0, 30), "Measures and dimensions are its columns."),
    Viz.PIVOT: Shape((1, 9), (0, 4), "Dimensions are the rows and pivot_columns the columns."),
}


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ChartSpec(Strict):
    key: str = Field(description="Stable id within the dashboard, snake_case")
    title: str = Field(max_length=120)
    viz: Viz
    sql: str = Field(description="One ClickHouse SELECT. Its result columns are what the fields below name")
    subtitle: str | None = Field(default=None, max_length=160, description="A short caption")
    measures: list[str] = Field(default_factory=list, description="Numeric result columns")
    dimensions: list[str] = Field(default_factory=list, description="Category result columns")
    time_dimension: str | None = Field(default=None, description="A result column holding the period start, bucketed "
                                                                 "in SQL, e.g. toStartOfMonth(ts) AS month")
    grain: Grain | None = Field(default=None, description="How time_dimension is bucketed, for its labels")
    time_axis: bool | None = Field(default=None, description="Whether time runs along the bottom. With a dimension "
                                                             "it doesn't unless set")
    labels: dict[str, str] = Field(default_factory=dict, description="Column -> display name")
    formats: dict[str, NumberFormat] = Field(default_factory=dict, description="Column -> currency, percent (0-1) or "
                                                                               "number")
    descending: bool = True
    horizontal: bool = Field(default=False, description="Bar: draw the bars sideways")
    stacking: Stacking = Field(default=Stacking.NONE, description="Bar, line and area with several series")
    donut: bool = Field(default=True, description="Pie: a ring. False draws a solid pie")
    line_measures: list[str] = Field(default_factory=list, description="Combo: drawn as lines; `measures` are the bars")
    pivot_columns: list[str] = Field(default_factory=list, description="Pivot: the columns across the top")
    totals: bool = Field(default=True, description="Pivot and table: show totals. Off for rates, which can't be added")
    distribute_across: list[str] = Field(default_factory=list, description="Box plot: what one dot is")
    value_dimension: str | None = Field(default=None, description="Histogram: the numeric column to bin")
    bins: int = Field(default=20, ge=2, le=100)
    gauge_min: float = 0
    gauge_max: float | None = None
    target: float | None = Field(default=None, description="Big number and bullet: the target")
    bullet_ranges: list[float] = Field(default_factory=list, description="Bullet: band boundaries")
    country_codes: Literal["cca2", "cca3", "name"] = Field(default="cca2", description="World map: how countries are named")
    tree_root: str | None = Field(default=None, description="Tree: the id of the top node")

    @model_validator(mode="after")
    def _matches_viz(self) -> "ChartSpec":
        if not KEY.match(self.key):
            raise ValueError("a chart key is snake_case, such as revenue_trend")
        if not self.sql.strip():
            raise ValueError("a chart needs its sql")
        shape = SHAPES.get(self.viz, Shape())
        for name, have, (low, high) in (("measure", len(self.measures), shape.measures),
                                        ("dimension", len(self.dimensions), shape.dimensions)):
            if not low <= have <= high:
                count = "one" if low == 1 else low
                wanted = f"exactly {count}" if low == high else f"{low} to {high}" if high < 99 else f"at least {count}"
                plural = "" if low == high == 1 else "s"
                raise ValueError(f"{self.viz.value} takes {wanted} {name}{plural}, not {have}. {shape.note}".strip())
        if self.viz in TIME_SERIES and not (self.time_dimension and self.grain):
            raise ValueError(f"{self.viz.value} needs time_dimension and grain")
        if self.viz in {Viz.BAR, Viz.DOTS, Viz.COMBO, Viz.WATERFALL} and not (self.dimensions or self.time_dimension):
            raise ValueError(f"{self.viz.value} needs a dimension or a time_dimension for its x axis")
        if self.time_axis and not (self.time_dimension and self.grain):
            raise ValueError("time_axis needs time_dimension and grain")
        if self.viz is Viz.HEATMAP and len(self.dimensions) + self.time_on_x != 2:
            raise ValueError(SHAPES[Viz.HEATMAP].note)
        if self.viz is Viz.CALENDAR and not self.time_dimension:
            raise ValueError(SHAPES[Viz.CALENDAR].note)
        if self.viz is Viz.COMBO and not self.line_measures:
            raise ValueError("a combo chart needs line_measures as well as measures")
        if self.viz is Viz.HISTOGRAM and not self.value_dimension:
            raise ValueError(SHAPES[Viz.HISTOGRAM].note)
        if self.viz is Viz.BOX_PLOT and not self.distribute_across:
            raise ValueError(SHAPES[Viz.BOX_PLOT].note)
        if self.viz is Viz.PIVOT and not (self.dimensions or self.pivot_columns):
            raise ValueError("a pivot needs dimensions for its rows, pivot_columns for its columns, or both")
        if self.viz is Viz.TABLE and not (self.measures or self.dimensions):
            raise ValueError("a table needs at least one measure or dimension")
        if len(set(self.measures + self.line_measures)) != len(self.measures + self.line_measures):
            raise ValueError("a measure can only appear once on a chart")
        return self

    @property
    def time_on_x(self) -> bool:
        """Whether time runs along the bottom, rather than being one of the columns compared."""
        if self.viz in TIME_SERIES or self.viz is Viz.CALENDAR:
            return True
        if self.viz is Viz.TABLE:
            return bool(self.time_axis and self.time_dimension and self.grain)
        if self.viz not in X_AXIS_CHARTS or not (self.time_dimension and self.grain):
            return False
        if self.time_axis is not None:
            return self.time_axis
        return len(self.dimensions) < (2 if self.viz is Viz.HEATMAP else 1)

    def columns(self) -> list[str]:
        """Every result column this chart reads."""
        return [*self.measures, *self.line_measures, *self.dimensions, *self.pivot_columns, *self.distribute_across,
                *([self.value_dimension] if self.value_dimension else []),
                *([self.time_dimension] if self.time_dimension else [])]


class Slot(Strict):
    key: str = Field(description="A chart's key")
    width: int = Field(default=0, ge=0, le=GRID_COLUMNS, description="Columns of 12. 0 shares the row evenly")


class DashboardSpec(Strict):
    title: str = Field(max_length=120)
    charts: list[ChartSpec] = Field(default_factory=list)
    rows: list[list[Slot]] = Field(default_factory=list)

    def chart(self, key: str) -> ChartSpec | None:
        return next((chart for chart in self.charts if chart.key == key), None)

    @model_validator(mode="after")
    def _consistent(self) -> "DashboardSpec":
        keys = [chart.key for chart in self.charts]
        if len(set(keys)) != len(keys):
            raise ValueError("two charts share a key")
        placed = [slot.key for row in self.rows for slot in row]
        unknown = [key for key in placed if key not in keys]
        if unknown:
            raise ValueError(f"the layout names charts that don't exist: {unknown}")
        if len(set(placed)) != len(placed):
            raise ValueError("a chart appears twice in the layout")
        for row in self.rows:
            if not row:
                raise ValueError("a row is empty")
            if sum(slot.width for slot in row) > GRID_COLUMNS:
                raise ValueError(f"a row is wider than {GRID_COLUMNS} columns")
            kpis = [slot for slot in row if self.chart(slot.key).viz in KPIS]
            if kpis and len(kpis) != len(row):
                raise ValueError("keep single numbers in rows of their own, so they line up")
            if len(row) > (MAX_KPIS_PER_ROW if kpis else MAX_CHARTS_PER_ROW):
                raise ValueError(f"at most {MAX_KPIS_PER_ROW} numbers or {MAX_CHARTS_PER_ROW} charts fit in a row")
        return self

    def unplaced(self) -> list[str]:
        placed = {slot.key for row in self.rows for slot in row}
        return [chart.key for chart in self.charts if chart.key not in placed]


# --- Running a chart ---------------------------------------------------------------------------------

def annotation(chart: ChartSpec) -> dict[str, Any]:
    """Titles and formats in the shape the chart renderer reads."""
    numeric = [*chart.measures, *chart.line_measures]
    measures = {name: {"title": chart.labels.get(name, name.replace("_", " ")),
                       "format": chart.formats.get(name, "number")} for name in numeric}
    others = [name for name in chart.columns() if name not in measures]
    dimensions = {name: {"title": chart.labels.get(name, name.replace("_", " "))} for name in others}
    return {"measures": measures, "dimensions": dimensions}


def check_columns(chart: ChartSpec, result: QueryResult) -> None:
    have = [column["name"] for column in result.columns]
    missing = [name for name in chart.columns() if name not in have]
    if missing:
        raise InvalidRequest(f"the chart names columns its query doesn't return: {missing}. The query returns {have}. "
                             "Alias the SELECT's expressions to the names the chart uses.")


def run_chart(clickhouse: ClickHouse, chart: ChartSpec, *, max_rows: int | None = None) -> dict[str, Any]:
    """Run a chart's query and return its data, as the UI draws it."""
    result = clickhouse.query(chart.sql, limit=max_rows)
    check_columns(chart, result)
    return {"key": chart.key, "sql": chart.sql, "columns": result.columns, "rows": result.rows,
            "row_count": result.row_count, "truncated": result.truncated, "annotation": annotation(chart)}


def widths(row: list[Slot]) -> list[int]:
    """Columns for each slot: given widths are kept and the rest share what's left evenly."""
    fixed = sum(slot.width for slot in row)
    flexible = [slot for slot in row if not slot.width]
    if not flexible:
        return [slot.width for slot in row]
    share, extra = divmod(max(GRID_COLUMNS - fixed, len(flexible)), len(flexible))
    result, given = [], 0
    for slot in row:
        if slot.width:
            result.append(slot.width)
        else:
            result.append(share + (1 if given < extra else 0))
            given += 1
    return result


def default_rows(charts: list[ChartSpec]) -> list[list[Slot]]:
    """Numbers first, four a row, then two charts a row."""
    kpis = [chart for chart in charts if chart.viz in KPIS]
    rest = [chart for chart in charts if chart.viz not in KPIS]
    rows = [[Slot(key=c.key) for c in kpis[i:i + MAX_KPIS_PER_ROW]] for i in range(0, len(kpis), MAX_KPIS_PER_ROW)]
    rows += [[Slot(key=c.key) for c in rest[i:i + 2]] for i in range(0, len(rest), 2)]
    return rows
