"""Learning a source: profile a ClickHouse database, then have the model write its skill.

Built to work with small local models as well as large hosted ones:
- Profiling is plain SQL, done by Nova, never by the model.
- Writing the skill is a plain completion that returns markdown: no tool calling.
- Nova checks the skill itself: every ```sql block in it is run, and the failures go back to the
  model to fix, a few rounds at most. A skill that still has failing examples is saved with a
  warning at the top, so a person can see what to fix, rather than not saved at all.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from typing import Any, Callable

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage

from agent.clickhouse import ClickHouse, check_sql
from agent.harness.errors import NovaError
from agent.harness.untrusted import wrap_untrusted
from agent.prompts import load_prompt
from agent.skills import Skills

logger = logging.getLogger(__name__)

EventSink = Callable[[dict[str, Any]], None]
MAX_COLUMNS_PROFILED = 60  # per table
MAX_TABLES = 60
PROFILE_ROWS = 2_000_000  # columns are measured on at most this many rows of a table
TOP_VALUES = 5
LOW_CARDINALITY = 40  # a column with at most this many values gets its top values listed
REPAIR_ROUNDS = 2
SQL_BLOCK = re.compile(r"```sql\s*\n(.*?)```", re.DOTALL | re.IGNORECASE)
THINKING = re.compile(r"<think>.*?</think>", re.DOTALL)


@dataclass
class ColumnProfile:
    name: str
    type: str
    comment: str = ""
    nulls: float = 0.0
    distinct: int = 0
    low: Any = None
    high: Any = None
    top: list[Any] = field(default_factory=list)


@dataclass
class TableProfile:
    name: str
    rows: int
    comment: str
    sort_key: list[str]
    columns: list[ColumnProfile]


def numeric(kind: str) -> bool:
    return bool(re.search(r"Int|Float|Decimal", kind))


def temporal(kind: str) -> bool:
    return "Date" in kind


def profile_table(clickhouse: ClickHouse, database: str, table: dict[str, Any], columns: list[dict[str, Any]]
                  ) -> TableProfile:
    """One query measures every column: nulls, distinct values, range and the commonest values."""
    picked = columns[:MAX_COLUMNS_PROFILED]
    parts = []
    for index, column in enumerate(picked):
        name, kind = f"`{column['name']}`", column["type"]
        parts.append(f"countIf(isNull({name})) AS n{index}")
        parts.append(f"uniq({name}) AS d{index}")
        if numeric(kind) or temporal(kind):
            parts.append(f"toString(min({name})) AS lo{index}")
            parts.append(f"toString(max({name})) AS hi{index}")
        if not ("Array" in kind or "Map" in kind or "JSON" in kind):
            parts.append(f"arrayMap(x -> toString(x), topK({TOP_VALUES})({name})) AS t{index}")
    source = f"`{database}`.`{table['name']}`"
    sql = f"SELECT count() AS total, {', '.join(parts)} FROM (SELECT * FROM {source} LIMIT {PROFILE_ROWS})"
    row = clickhouse.query(sql, limit=1).rows[0] if parts else {"total": 0}
    total = row["total"] or 0
    profiles = []
    for index, column in enumerate(picked):
        distinct = row.get(f"d{index}") or 0
        profiles.append(ColumnProfile(
            name=column["name"], type=column["type"], comment=column.get("comment") or "",
            nulls=(row.get(f"n{index}") or 0) / total if total else 0.0, distinct=distinct,
            low=row.get(f"lo{index}"), high=row.get(f"hi{index}"),
            top=(row.get(f"t{index}") or []) if distinct <= LOW_CARDINALITY else []))
    return TableProfile(name=table["name"], rows=int(table.get("rows") or total), comment=table.get("comment") or "",
                        sort_key=[c["name"] for c in columns if c.get("is_in_sorting_key")], columns=profiles)


def describe_column(column: ColumnProfile) -> str:
    facts = [column.type]
    if column.nulls:
        facts.append(f"{column.nulls:.0%} null")
    facts.append(f"~{column.distinct:,} distinct")
    if column.low is not None and column.high is not None:
        facts.append(f"{column.low} to {column.high}")
    if column.top:
        facts.append("values: " + ", ".join(str(value)[:40] for value in column.top))
    if column.comment:
        facts.append(f"comment: {column.comment[:200]}")
    return f"  - {column.name}: " + "; ".join(facts)


def describe_profile(database: str, tables: list[TableProfile]) -> str:
    """The measurements as compact text. Values and comments come from the data, so they're
    wrapped as untrusted."""
    lines = []
    for table in tables:
        heading = f"### {database}.{table.name} ({table.rows:,} rows"
        heading += f", sorted by {', '.join(table.sort_key)})" if table.sort_key else ")"
        lines.append(heading)
        if table.comment:
            lines.append(f"  comment: {table.comment[:300]}")
        lines.extend(describe_column(column) for column in table.columns)
    return wrap_untrusted("\n".join(lines))


def sql_blocks(markdown: str) -> list[str]:
    return [block.strip() for block in SQL_BLOCK.findall(markdown) if block.strip()]


def verify_skill(clickhouse: ClickHouse, markdown: str) -> list[str]:
    """Run every SQL block in the skill, and say which fail or return nothing."""
    failures = []
    for number, sql in enumerate(sql_blocks(markdown), start=1):
        first_line = sql.splitlines()[0][:80]
        try:
            check_sql(sql)
            result = clickhouse.query(sql, limit=5)
        except NovaError as error:
            failures.append(f"SQL block {number} ({first_line}): {error.message}")
            continue
        if not result.rows:
            failures.append(f"SQL block {number} ({first_line}): returned no rows")
    return failures


def text_of(message: BaseMessage) -> str:
    content = message.content
    if isinstance(content, list):
        content = "".join(part.get("text", "") for part in content if isinstance(part, dict))
    return THINKING.sub("", str(content)).strip()


def strip_fence(markdown: str) -> str:
    """Some models wrap the whole answer in a ```markdown fence."""
    match = re.match(r"^```(?:markdown|md)?\s*\n(.*)\n```\s*$", markdown.strip(), re.DOTALL)
    return match.group(1) if match else markdown


def write_skill(model: BaseChatModel, database: str, profile_text: str, clickhouse: ClickHouse,
                emit: EventSink) -> tuple[str, list[str]]:
    """The model drafts the skill; Nova runs its SQL and sends failures back, a few rounds."""
    messages: list[BaseMessage] = [
        SystemMessage(load_prompt("skill_writer")),
        HumanMessage(f"Database: `{database}`\n\nMeasurements:\n{profile_text}\n\n"
                     f"Write the skill for `{database}` now, as markdown."),
    ]
    emit({"event": "learn_step", "step": "write"})
    markdown = strip_fence(text_of(model.invoke(messages)))
    failures: list[str] = []
    for round_number in range(REPAIR_ROUNDS + 1):
        emit({"event": "learn_step", "step": "verify"})
        failures = verify_skill(clickhouse, markdown)
        if not failures or round_number == REPAIR_ROUNDS:
            break
        emit({"event": "learn_step", "step": "write"})
        messages += [AIMessage(markdown), HumanMessage(
            "These SQL blocks failed when Nova ran them:\n" + "\n".join(f"- {f}" for f in failures) +
            "\n\nFix them and send the complete skill again, as markdown. Change nothing else.")]
        markdown = strip_fence(text_of(model.invoke(messages)))
    return markdown, failures


def learn_source(*, database: str, skills: Skills, clickhouse: ClickHouse, model: BaseChatModel,
                 emit: EventSink) -> dict[str, Any]:
    skills.set_status(database, "learning")
    try:
        emit({"event": "learn_step", "step": "schema"})
        tables = clickhouse.tables(database)[:MAX_TABLES]
        if not tables:
            raise NovaError(f"{database} has no tables")
        columns_by_table: dict[str, list[dict[str, Any]]] = {}
        for column in clickhouse.columns(database):
            columns_by_table.setdefault(column["table"], []).append(column)

        emit({"event": "learn_step", "step": "profile"})
        profiles = []
        for done, table in enumerate(tables, start=1):
            profiles.append(profile_table(clickhouse, database, table, columns_by_table.get(table["name"], [])))
            emit({"event": "profile_table", "table": table["name"], "done": done, "total": len(tables)})

        markdown, failures = write_skill(model, database, describe_profile(database, profiles), clickhouse, emit)
        if not markdown.strip():
            raise NovaError("the model returned an empty skill; try again, or use a larger model")
        if failures:
            warning = ("> **Needs review:** Nova couldn't get these examples to run. Fix or remove them:\n" +
                       "\n".join(f"> - {failure}" for failure in failures) + "\n\n")
            markdown = warning + markdown
        skills.write(database, markdown, edited=False)
        emit({"event": "learn_step", "step": "done"})
        return {"status": "finished", "database": database, "tables": len(profiles), "failures": failures}
    except NovaError as error:
        skills.set_status(database, "failed", error.message)
        raise
    except Exception:
        skills.set_status(database, "failed", "something went wrong learning this source; see the server logs")
        raise
