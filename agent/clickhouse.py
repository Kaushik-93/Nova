"""Nova's only way into the data: read-only queries against ClickHouse.

Safety is layered. ClickHouse itself is the main guard: Nova connects as `nova_ro`, whose profile
is readonly=2 with server-side caps on time, rows and memory (infra/clickhouse/users.d/nova.xml),
and which has no grants for table functions such as url() or file(). On top of that, `check_sql`
accepts one SELECT statement and nothing else, so a bad query fails here with a clear message, and
refuses SETTINGS clauses, which ClickHouse doesn't check against the caps inside a subquery.
"""

from __future__ import annotations

import math
import re
import threading
import time
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from ipaddress import IPv4Address, IPv6Address
from typing import Any
from uuid import UUID

import clickhouse_connect
from clickhouse_connect.driver.client import Client
from clickhouse_connect.driver.exceptions import ClickHouseError, OperationalError

from agent.config import Settings
from agent.harness.errors import ConnectionFailure, InvalidRequest, QueryFailure, QueryTimedOut

SYSTEM_DATABASES = {"system", "information_schema", "INFORMATION_SCHEMA"}
STARTS_LIKE_A_QUERY = re.compile(r"^\s*(\(\s*)*(select|with)\b", re.IGNORECASE)
COMMENTS = re.compile(r"--[^\n]*|/\*.*?\*/", re.DOTALL)
STRINGS = re.compile(r"'(?:[^'\\]|\\.)*'|\"(?:[^\"\\]|\\.)*\"|`[^`]*`")
OUTPUT_CLAUSES = re.compile(r"\bformat\b(?!\s*\()|\binto\s+outfile\b", re.IGNORECASE)  # not format(), a function
# ClickHouse checks a user's setting constraints on the query, but not on a SETTINGS clause inside a
# subquery, so a query could raise its own time limit that way. Nova sets the limits itself.
SETTINGS_CLAUSE = re.compile(r"\bsettings\b", re.IGNORECASE)
MAX_ERROR = 700


def check_sql(sql: str) -> str:
    """The statement to run: one SELECT (or WITH … SELECT), without a trailing semicolon.
    Raises InvalidRequest otherwise."""
    text = sql.strip().rstrip(";").strip()
    if not text:
        raise InvalidRequest("the query is empty")
    bare = STRINGS.sub("''", COMMENTS.sub(" ", text))
    if ";" in bare:
        raise InvalidRequest("send one statement at a time")
    if not STARTS_LIKE_A_QUERY.match(bare):
        raise InvalidRequest("only SELECT queries can run (WITH … SELECT is fine)")
    if OUTPUT_CLAUSES.search(bare):
        raise InvalidRequest("leave out FORMAT and INTO OUTFILE: Nova returns rows itself")
    if SETTINGS_CLAUSE.search(bare):
        raise InvalidRequest("leave out SETTINGS: Nova sets the query limits")
    return text


def jsonable(value: Any) -> Any:
    """A ClickHouse value as JSON: dates and times as `YYYY-MM-DDTHH:MM:SS.000`, which the chart
    renderer reads as a period; NaN and infinity as null."""
    if value is None or isinstance(value, (bool, int, str)):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, datetime):
        return value.replace(tzinfo=None).isoformat(timespec="milliseconds")
    if isinstance(value, date):
        return f"{value.isoformat()}T00:00:00.000"
    if isinstance(value, (UUID, IPv4Address, IPv6Address)):
        return str(value)
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    if isinstance(value, (list, tuple)):
        return [jsonable(item) for item in value]
    if isinstance(value, dict):
        return {str(key): jsonable(item) for key, item in value.items()}
    return str(value)


def clean_error(error: Exception) -> str:
    """ClickHouse's message without the stack trace and version noise."""
    text = str(error)
    text = re.sub(r"\s*\(version [^)]*\)", "", text)
    text = re.sub(r"Stack trace.*", "", text, flags=re.DOTALL)
    text = re.sub(r"^.*?Code: ", "Code: ", text, flags=re.DOTALL)
    return " ".join(text.split())[:MAX_ERROR]


@dataclass
class QueryResult:
    columns: list[dict[str, str]]
    rows: list[dict[str, Any]]
    truncated: bool
    elapsed_ms: int

    @property
    def row_count(self) -> int:
        return len(self.rows)

    def as_dict(self) -> dict[str, Any]:
        return {"columns": self.columns, "rows": self.rows, "row_count": self.row_count, "truncated": self.truncated,
                "elapsed_ms": self.elapsed_ms}


class ClickHouse:
    """Thread-safe: clickhouse-connect clients aren't, so each thread gets its own."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._local = threading.local()

    def _client(self) -> Client:
        client = getattr(self._local, "client", None)
        if client is None:
            settings = self._settings
            try:
                client = clickhouse_connect.get_client(
                    host=settings.clickhouse_host, port=settings.clickhouse_port, username=settings.clickhouse_user,
                    password=settings.clickhouse_password, secure=settings.clickhouse_secure,
                    send_receive_timeout=settings.nova_query_timeout_seconds + 15, autogenerate_session_id=False)
            except (OperationalError, ClickHouseError) as error:
                raise ConnectionFailure(f"can't reach ClickHouse: {clean_error(error)}") from error
            self._local.client = client
        return client

    def query(self, sql: str, *, limit: int | None = None, parameters: dict[str, Any] | None = None) -> QueryResult:
        """Run a SELECT and return at most `limit` rows, saying if there were more."""
        statement = check_sql(sql)
        limit = limit or self._settings.nova_max_rows
        wrapped = f"SELECT * FROM (\n{statement}\n) LIMIT {limit + 1}"
        started = time.monotonic()
        try:
            result = self._client().query(wrapped, parameters=parameters,
                                          settings={"max_execution_time": self._settings.nova_query_timeout_seconds})
        except OperationalError as error:
            self._local.client = None
            raise ConnectionFailure(f"ClickHouse didn't answer: {clean_error(error)}") from error
        except ClickHouseError as error:
            message = clean_error(error)
            if "TIMEOUT_EXCEEDED" in message or "Timeout exceeded" in message:
                raise QueryTimedOut(f"the query ran longer than {self._settings.nova_query_timeout_seconds}s; "
                                    "aggregate more or filter to less data") from error
            raise QueryFailure(message) from error
        names = list(result.column_names)
        rows = [dict(zip(names, (jsonable(value) for value in row))) for row in result.result_rows]
        columns = [{"name": name, "type": kind.name} for name, kind in zip(names, result.column_types)]
        truncated = len(rows) > limit
        return QueryResult(columns=columns, rows=rows[:limit], truncated=truncated,
                           elapsed_ms=int((time.monotonic() - started) * 1000))

    # --- Metadata, for listing sources and profiling ------------------------------------------------

    def databases(self) -> list[dict[str, Any]]:
        """Every database a person could ask about, with its number of tables."""
        result = self.query(
            """SELECT d.name AS database, d.comment AS comment, countIf(t.name != '') AS tables
               FROM system.databases AS d LEFT JOIN system.tables AS t ON t.database = d.name AND NOT t.is_temporary
               GROUP BY d.name, d.comment ORDER BY d.name""", limit=1000)
        return [row for row in result.rows
                if row["database"] not in SYSTEM_DATABASES and not row["database"].startswith("_")
                and not (row["database"] == "default" and not row["tables"])]

    def tables(self, database: str) -> list[dict[str, Any]]:
        return self.query(
            """SELECT name, engine, total_rows AS rows, comment FROM system.tables
               WHERE database = {database:String} AND NOT is_temporary ORDER BY name""",
            limit=2000, parameters={"database": database}).rows

    def columns(self, database: str) -> list[dict[str, Any]]:
        return self.query(
            """SELECT table, name, type, comment, is_in_sorting_key FROM system.columns
               WHERE database = {database:String} ORDER BY table, position""",
            limit=20_000, parameters={"database": database}).rows

    def close(self) -> None:
        client = getattr(self._local, "client", None)
        if client is not None:
            client.close()
