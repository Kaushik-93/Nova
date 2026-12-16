from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

import pytest

from agent.clickhouse import check_sql, clean_error, jsonable
from agent.harness.errors import InvalidRequest


@pytest.mark.parametrize("sql", [
    "SELECT 1",
    "  with t AS (SELECT 1 AS a) SELECT a FROM t;  ",
    "(SELECT 1) UNION ALL (SELECT 2)",
    "SELECT format('{} {}', 'a', 'b')",
    "SELECT 'a; b' AS text -- trailing; comment",
    "SELECT `settings` FROM t",
])
def test_a_select_is_accepted(sql):
    assert check_sql(sql).lower().lstrip("( ").startswith(("select", "with"))


@pytest.mark.parametrize("sql, reason", [
    ("", "empty"),
    ("INSERT INTO t VALUES (1)", "only SELECT"),
    ("DROP TABLE t", "only SELECT"),
    ("SELECT 1; DROP TABLE t", "one statement"),
    ("SELECT 1 FORMAT JSON", "FORMAT"),
    ("SELECT 1 INTO OUTFILE 'x'", "FORMAT"),
    ("SELECT 1 SETTINGS max_execution_time = 9999", "SETTINGS"),
    ("SELECT * FROM (SELECT 1 SETTINGS readonly = 0)", "SETTINGS"),
])
def test_anything_else_is_refused(sql, reason):
    with pytest.raises(InvalidRequest, match=reason):
        check_sql(sql)


def test_values_become_json():
    assert jsonable(date(2024, 1, 1)) == "2024-01-01T00:00:00.000"
    assert jsonable(datetime(2024, 1, 2, 3, 4, 5)) == "2024-01-02T03:04:05.000"
    assert jsonable(Decimal("1.5")) == 1.5
    assert jsonable(float("nan")) is None
    assert jsonable(UUID(int=1)) == "00000000-0000-0000-0000-000000000001"
    assert jsonable([date(2024, 1, 1), (1, "a")]) == ["2024-01-01T00:00:00.000", [1, "a"]]


def test_errors_lose_the_stack_trace():
    raw = "HTTPDriver for http://x received ClickHouse error code 47\n Code: 47. DB::Exception: Unknown identifier x. (UNKNOWN_IDENTIFIER) (version 25.8.1)\nStack trace: blah"
    assert clean_error(Exception(raw)) == "Code: 47. DB::Exception: Unknown identifier x. (UNKNOWN_IDENTIFIER)"
