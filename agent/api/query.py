"""Running SQL and charts directly, for workbooks and chat answers."""

from __future__ import annotations

import csv
import io
from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field

from agent.charts import ChartSpec, run_chart

router = APIRouter(tags=["query"])
CSV_ROWS = 100_000


class QueryBody(BaseModel):
    sql: str = Field(max_length=50_000)
    limit: int | None = Field(default=None, ge=1, le=50_000)


class ChartBody(BaseModel):
    chart: ChartSpec


def services(request: Request) -> Any:
    return request.app.state.services


@router.post("/api/query")
def query(body: QueryBody, request: Request) -> dict[str, Any]:
    return services(request).clickhouse.query(body.sql, limit=body.limit).as_dict()


@router.post("/api/query/csv")
def query_csv(body: QueryBody, request: Request) -> Response:
    result = services(request).clickhouse.query(body.sql, limit=CSV_ROWS)
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    names = [column["name"] for column in result.columns]
    writer.writerow(names)
    writer.writerows([row[name] for name in names] for row in result.rows)
    return Response(buffer.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": 'attachment; filename="nova-query.csv"'})


@router.post("/api/chart")
def chart(body: ChartBody, request: Request) -> dict[str, Any]:
    return run_chart(services(request).clickhouse, body.chart)
