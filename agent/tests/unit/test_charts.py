import pytest
from pydantic import ValidationError

from agent.charts import ChartSpec, DashboardSpec, Slot, annotation, check_columns, default_rows
from agent.clickhouse import QueryResult
from agent.harness.errors import InvalidRequest

SQL = "SELECT 1 AS revenue"


def chart(**fields) -> ChartSpec:
    return ChartSpec.model_validate({"key": "k", "title": "T", "sql": SQL, **fields})


def test_a_big_number_takes_one_measure_and_no_dimensions():
    chart(viz="big_number", measures=["revenue"])
    with pytest.raises(ValidationError, match="exactly one measure"):
        chart(viz="big_number", measures=["a", "b"])
    with pytest.raises(ValidationError, match="dimension"):
        chart(viz="big_number", measures=["a"], dimensions=["b"])


def test_a_trend_needs_its_time_column_and_grain():
    with pytest.raises(ValidationError, match="time_dimension and grain"):
        chart(viz="line", measures=["revenue"])
    line = chart(viz="line", measures=["revenue"], time_dimension="month", grain="month")
    assert line.time_on_x and line.columns() == ["revenue", "month"]


def test_a_chart_needs_sql_and_a_snake_case_key():
    with pytest.raises(ValidationError, match="sql"):
        chart(viz="table", dimensions=["a"], sql="  ")
    with pytest.raises(ValidationError, match="snake_case"):
        ChartSpec(key="Bad Key", title="T", viz="table", sql=SQL, dimensions=["a"])


def test_every_named_column_must_be_in_the_result():
    bar = chart(viz="bar", measures=["revenue"], dimensions=["country"])
    result = QueryResult(columns=[{"name": "revenue", "type": "Float64"}], rows=[], truncated=False, elapsed_ms=1)
    with pytest.raises(InvalidRequest, match="country"):
        check_columns(bar, result)


def test_the_annotation_carries_labels_and_formats():
    bar = chart(viz="bar", measures=["revenue"], dimensions=["country"], labels={"revenue": "Revenue"},
                formats={"revenue": "currency"})
    assert annotation(bar) == {"measures": {"revenue": {"title": "Revenue", "format": "currency"}},
                               "dimensions": {"country": {"title": "country"}}}


def test_numbers_sit_in_rows_of_their_own():
    kpi = chart(key="kpi", viz="big_number", measures=["revenue"])
    bar = chart(key="bar", viz="bar", measures=["revenue"], dimensions=["c"])
    with pytest.raises(ValidationError, match="rows of their own"):
        DashboardSpec(title="D", charts=[kpi, bar], rows=[[Slot(key="kpi"), Slot(key="bar")]])
    assert [[s.key for s in row] for row in default_rows([bar, kpi])] == [["kpi"], ["bar"]]


def test_chart_tools_take_a_single_column_as_a_string():
    from agent.tools import ChartInput

    args = ChartInput(key="k", title="T", viz="bar", sql=SQL, measures="revenue", dimensions="a, b")
    assert args.measures == ["revenue"] and args.dimensions == ["a", "b"]


def result_of(columns, rows):
    return QueryResult(columns=[{"name": n, "type": t} for n, t in columns], rows=rows, truncated=False, elapsed_ms=1)


def test_a_chart_left_incomplete_is_filled_in_from_its_result():
    from agent.tools import fill_in

    one = fill_in({"sql": SQL}, result_of([("revenue", "Float64")], [{"revenue": 1.0}]))
    assert one["viz"] == "big_number" and one["measures"] == ["revenue"] and one["dimensions"] == []

    rows = [{"month": f"2024-0{m}-01T00:00:00.000", "revenue": m} for m in (1, 2, 3)]
    trend = fill_in({"sql": SQL}, result_of([("month", "Date"), ("revenue", "UInt64")], rows))
    assert (trend["viz"], trend["time_dimension"], trend["grain"], trend["measures"]) == ("line", "month", "month", ["revenue"])

    bars = fill_in({"sql": SQL, "measures": []}, result_of([("status", "LowCardinality(String)"), ("n", "UInt64")],
                                                           [{"status": "a", "n": 1}, {"status": "b", "n": 2}]))
    assert (bars["viz"], bars["dimensions"], bars["measures"]) == ("bar", ["status"], ["n"])


def test_a_key_and_title_follow_from_each_other():
    from agent.tools import chart_from

    chart = chart_from({"title": "Revenue by month", "sql": SQL, "viz": "big_number", "measures": ["revenue"]})
    assert chart.key == "revenue_by_month"
    assert chart_from({"key": "total_revenue", "sql": SQL, "viz": "big_number", "measures": "revenue"}).title == "Total revenue"


def test_formats_a_chart_cant_use_are_dropped():
    from agent.tools import chart_from

    chart = chart_from({"title": "T", "sql": SQL, "viz": "big_number", "measures": ["revenue"],
                        "formats": {"currency": "USD", "revenue": "currency"}})
    assert chart.formats == {"revenue": "currency"}


def test_the_ui_is_allowed_by_either_name_for_this_machine():
    from agent.api.main import ui_origins

    assert ui_origins("http://localhost:13000/") == ["http://localhost:13000", "http://127.0.0.1:13000"]
    assert ui_origins("https://nova.example.com, http://127.0.0.1:3000") == [
        "https://nova.example.com", "http://127.0.0.1:3000", "http://localhost:3000"]
