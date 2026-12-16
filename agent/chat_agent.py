"""Analytics Chat: a question in, an answer from the semantic layer out.

A light agent with no subagents. It reads the skills, asks Cube, and shows its answer as a chart or
table with `show_result`. A result holds the chart's spec, not its numbers: the page fetches those as
the person looking, the way a dashboard's charts are fetched, so an answer can't show anyone more
than their own query would. A conversation is a thread, so a follow-up knows what came before.
"""

from __future__ import annotations

import json
import logging
from typing import Any

from langchain.agents import create_agent
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.tools import BaseTool, StructuredTool
from langgraph.checkpoint.base import BaseCheckpointSaver
from psycopg_pool import ConnectionPool
from pydantic import BaseModel, Field

from agent.config import Settings
from agent.dashboard_agent import RunStatus, dashboard_key_for, load_prompt
from agent.dashboards import published_model, run_chart
from agent.harness.access import UserAccess
from agent.harness.audit import RunContext
from agent.harness.budgets import BudgetLimits
from agent.harness.errors import BudgetExceeded, InvalidRequest, NovaError
from agent.harness.middleware import EventSink, RunMiddleware
from agent.runtime import Runtime, make_runtime
from agent.semantic.charts import ChartSpec, DashboardSpec
from agent.tools.dashboard_tools import make_semantic_query, rows_text
from agent.tools.skill_tools import make_source_tools
from agent.tools.sql_tools import reporting_failures

logger = logging.getLogger(__name__)

# A question is far smaller than a dashboard, and someone is waiting for the answer.
CHAT_LIMITS = BudgetLimits(max_steps=30, max_tokens=600_000, max_wall_seconds=300, max_sql_queries=30)
MAX_RESULTS = 4
RECURSION_LIMIT = 80


class ShownResult(BaseModel):
    chart: dict[str, Any]
    explanation: str
    certified: bool


class ChatResult(BaseModel):
    status: RunStatus
    thread_id: str
    run_id: str
    answer: str = ""
    results: list[ShownResult] = Field(default_factory=list)
    error: str | None = None
    usage: dict[str, float] = Field(default_factory=dict)


class ShowInput(BaseModel):
    chart: ChartSpec
    explanation: str = Field(max_length=600, description="One or two sentences: what it shows, and how its numbers "
                                                         "are defined")


def make_show_result(runtime: Runtime, shown: list[ShownResult]) -> BaseTool:
    @reporting_failures
    def show_result(chart: ChartSpec, explanation: str) -> str:
        """Show the person your answer as a chart or a table: the same chart spec a dashboard uses.
        It's run first, as them, and only shown if it works, so fix whatever it reports."""
        if len(shown) >= MAX_RESULTS:
            raise InvalidRequest(f"an answer shows at most {MAX_RESULTS} results; answer with what's shown")
        runtime.budget.spend_query()
        spec = DashboardSpec(title=chart.title, charts=[chart])
        data = run_chart(runtime.cube, runtime.cube_identity, spec, chart.key, model=published_model(runtime.store))
        if not data["rows"]:
            return ("That returned no rows, so it wasn't shown. Check its filters and window with semantic_query, "
                    "or tell the person nothing matched.")
        result = ShownResult(chart=chart.model_dump(mode="json"), explanation=explanation, certified=data["certified"])
        shown.append(result)
        # The spec and the explanation, never the rows: the page fetches those as the person looking.
        runtime.emit("result", index=len(shown) - 1, chart=result.chart, explanation=explanation)
        mark = "certified" if result.certified else "uses AI-inferred definitions"
        return f"Shown ({mark}). It has {len(data['rows'])} rows:\n{rows_text(data['rows'])}"

    return StructuredTool.from_function(func=show_result, name="show_result", args_schema=ShowInput)


def build_chat_agent(runtime: Runtime, shown: list[ShownResult], *, checkpointer: BaseCheckpointSaver):
    source_tools = {tool.name: tool for tool in make_source_tools(runtime)}
    tools = [source_tools["list_sources"], source_tools["load_skill"], make_semantic_query(runtime),
             make_show_result(runtime, shown)]
    middleware = RunMiddleware(runtime.budget, agent="chat", run_id=runtime.context.run_id, sink=runtime.sink)
    return create_agent(model=runtime.model, tools=tools, system_prompt=load_prompt("chat"), middleware=[middleware],
                        checkpointer=checkpointer)


def final_text(result: dict[str, Any]) -> str:
    """What the agent said last, as plain text."""
    for message in reversed(result.get("messages", [])):
        if isinstance(message, AIMessage) and not message.tool_calls:
            content = message.content
            if isinstance(content, list):
                content = "".join(part.get("text", "") for part in content if isinstance(part, dict))
            return str(content).strip()
    return ""


def in_workbook(prompt: str, current_chart: dict[str, Any]) -> str:
    """A question asked from a workbook, with the query open in its tab."""
    return ("The person is asking from a workbook. The query open in their tab, as a chart spec:\n"
            f"```json\n{json.dumps(current_chart, indent=1)}\n```\n"
            "To change it, show the changed chart with show_result, keeping its key and whatever they didn't ask "
            "to change. They can then use it in the tab.\n\n" + prompt)


def run_chat(*, settings: Settings, pool: ConnectionPool, model: BaseChatModel, checkpointer: BaseCheckpointSaver,
             context: RunContext, thread_id: str, prompt: str, sink: EventSink | None = None,
             access: UserAccess | None = None, current_chart: dict[str, Any] | None = None, **_: Any) -> ChatResult:
    if not thread_id:
        raise InvalidRequest("a chat needs a thread_id")
    runtime = make_runtime(settings, pool, model, context=context, dashboard_key=dashboard_key_for(thread_id),
                           thread_id=thread_id, sink=sink, access=access, limits=CHAT_LIMITS)
    shown: list[ShownResult] = []

    def finish(status: RunStatus, *, answer: str = "", error: str | None = None) -> ChatResult:
        return ChatResult(status=status, thread_id=thread_id, run_id=context.run_id, answer=answer, results=shown,
                          error=error, usage=runtime.budget.snapshot())

    if not runtime.sources:
        # With nothing to load, a model invents arguments for load_skill rather than saying so.
        runtime.close()
        return finish(RunStatus.FAILED, error="There's no data source you can ask about yet. A source has to finish "
                                              "connecting, and you need access to it.")
    try:
        agent = build_chat_agent(runtime, shown, checkpointer=checkpointer)
        config = {"configurable": {"thread_id": thread_id}, "recursion_limit": RECURSION_LIMIT}
        question = in_workbook(prompt, current_chart) if current_chart else prompt
        # Naming the sources saves the agent a round trip to list them before it can start.
        sources = "\n".join(f"- {source.slug}: {source.display_name}" for source in runtime.sources)
        intro = f"Sources this person can read (load_skill takes the name before the colon):\n{sources or '(none)'}\n\n"
        result = agent.invoke({"messages": [HumanMessage(intro + question)]}, config)
        answer = final_text(result)
        if not answer and not shown:
            return finish(RunStatus.FAILED, error="the agent stopped without an answer")
        return finish(RunStatus.FINISHED, answer=answer)
    except BudgetExceeded as error:
        logger.warning("chat stopped by budget", extra={"run_id": context.run_id, "resource": error.resource})
        return finish(RunStatus.PARTIAL, error="That took longer than a question should. Try asking something narrower.")
    except NovaError as error:
        logger.error("chat failed", extra={"run_id": context.run_id, "reason": error.message})
        return finish(RunStatus.FAILED, error=error.message)
    except Exception:
        logger.exception("chat crashed", extra={"run_id": context.run_id})
        return finish(RunStatus.FAILED, error="something went wrong answering that; try again")
    finally:
        runtime.close()
