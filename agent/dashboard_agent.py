"""Building a dashboard from a prompt: one agent with a handful of tools.

It reads the source's skill, writes ClickHouse SQL, and saves each chart as it goes, so the
dashboard can be watched while it's built. A follow-up in the same conversation starts a fresh
agent that is told what the dashboard holds, rather than replaying the whole conversation, which
keeps every turn small enough for a local model's context.
"""

from __future__ import annotations

import logging
from typing import Any

from langchain.agents import create_agent
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import HumanMessage
from pydantic import BaseModel, Field

from agent.charts import DashboardSpec
from agent.clickhouse import ClickHouse
from agent.config import Settings
from agent.db import Database, loads
from agent.harness.errors import BudgetExceeded, NovaError
from agent.harness.middleware import EventSink, RunMiddleware
from agent.prompts import load_prompt
from agent.results import RECURSION_LIMIT, RunStatus, final_text
from agent.skills import Skills, describe_sources
from agent.tools import Runtime, finish_anyway, make_chart_tools, make_load_skill, make_run_sql, make_runtime

logger = logging.getLogger(__name__)


class RunResult(BaseModel):
    status: RunStatus
    thread_id: str
    run_id: str
    dashboard_slug: str | None = None
    title: str | None = None
    summary: str = ""
    answer: str = ""
    warnings: list[str] = Field(default_factory=list)
    error: str | None = None
    usage: dict[str, float] = Field(default_factory=dict)


def build_agent(runtime: Runtime, model: BaseChatModel):
    tools = [make_load_skill(runtime), make_run_sql(runtime), *make_chart_tools(runtime)]
    middleware = RunMiddleware(runtime.budget, agent="main", run_id=runtime.run_id, sink=runtime.sink)
    return create_agent(model=model, tools=tools, system_prompt=load_prompt("dashboard"), middleware=[middleware])


def load_existing(runtime: Runtime) -> None:
    row = runtime.db.one("SELECT spec, summary FROM dashboards WHERE slug = ?", (runtime.state.slug,))
    if row:
        runtime.state.spec = DashboardSpec.model_validate(loads(row["spec"]))
        runtime.state.summary, runtime.state.saved, runtime.state.laid_out = row["summary"], True, True


def describe_existing(runtime: Runtime) -> str:
    spec = runtime.state.spec
    if spec is None or not spec.charts:
        return ""
    charts = "\n".join(f"- {c.key} ({c.viz.value}): {c.title}\n  sql: {' '.join(c.sql.split())[:400]}"
                       for c in spec.charts)
    return f"The dashboard so far, \"{spec.title}\", has these charts:\n{charts}\n\nChange it as asked.\n\n"


def result_from(runtime: Runtime, status: RunStatus, *, answer: str = "", error: str | None = None) -> RunResult:
    state = runtime.state
    return RunResult(status=status, thread_id=state.thread_id, run_id=runtime.run_id,
                     dashboard_slug=state.slug if state.saved else None,
                     title=state.spec.title if state.spec else None, summary=state.summary, answer=answer,
                     warnings=state.warnings, error=error, usage=runtime.budget.snapshot())


def run_dashboard(*, settings: Settings, db: Database, clickhouse: ClickHouse, skills: Skills, model: BaseChatModel,
                  run_id: str, thread_id: str, prompt: str, sink: EventSink | None = None, **_: Any) -> RunResult:
    runtime = make_runtime(settings, db, clickhouse, skills, run_id=run_id, thread_id=thread_id, sink=sink)
    if not runtime.sources:
        return result_from(runtime, RunStatus.FAILED, error="No source has been learned yet. Open Sources and learn one.")
    try:
        load_existing(runtime)
        agent = build_agent(runtime, model)
        intro = f"Sources (load_skill takes the name before the colon):\n{describe_sources(runtime.sources)}\n\n"
        config = {"recursion_limit": RECURSION_LIMIT}
        result = agent.invoke({"messages": [HumanMessage(intro + describe_existing(runtime) + prompt)]}, config)
        if runtime.state.spec is None or not runtime.state.spec.charts:
            # Small models in particular stop to describe a plan instead of building it. Send it back
            # once, naming the source, since a wrong source name is a common way they stall.
            nudge = (f"You haven't made any charts yet. The source is "
                     f"{' or '.join(repr(s['database']) for s in runtime.sources)}. Call create_chart now, once per "
                     "chart, with SQL that answers the request, then finish_dashboard.")
            result = agent.invoke({"messages": [*result["messages"], HumanMessage(nudge)]}, config)
        answer = final_text(result)
        if finish_anyway(runtime):
            return result_from(runtime, RunStatus.FINISHED, answer=answer)
        return result_from(runtime, RunStatus.FAILED, answer=answer,
                           error="The agent stopped without making a chart that works. Try asking more specifically.")
    except BudgetExceeded as error:
        logger.warning("run stopped by budget", extra={"run_id": run_id, "resource": error.resource})
        finish_anyway(runtime)
        return result_from(runtime, RunStatus.PARTIAL, error=error.message)
    except NovaError as error:
        logger.error("run failed", extra={"run_id": run_id, "reason": error.message})
        return result_from(runtime, RunStatus.FAILED, error=error.message)
    except Exception:
        logger.exception("run crashed", extra={"run_id": run_id})
        return result_from(runtime, RunStatus.FAILED, error="Something went wrong building this; try again.")
