"""Analytics Chat: a question in, a chart or table and a short answer out.

A light agent: it reads the skill, writes ClickHouse SQL, and shows its answer with `show_result`.
A result holds the chart's spec, not its rows: the page fetches those when it's shown. A follow-up
starts a fresh agent with a short recap of the conversation, not the whole of it, so it fits a
local model's context.
"""

from __future__ import annotations

import json
import logging
from typing import Any

from langchain.agents import create_agent
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import HumanMessage
from langchain_core.tools import BaseTool, StructuredTool
from pydantic import BaseModel, Field

from agent.clickhouse import ClickHouse
from agent.config import Settings
from agent.db import Database, loads
from agent.harness.budgets import BudgetLimits
from agent.harness.errors import BudgetExceeded, InvalidRequest, NovaError
from agent.harness.middleware import EventSink, RunMiddleware
from agent.prompts import load_prompt
from agent.results import RECURSION_LIMIT, RunStatus, final_text
from agent.skills import Skills, describe_sources
from agent.tools import (ChartInput, Runtime, chart_from, check_chart, make_load_skill, make_run_sql, make_runtime,
                         reporting_failures, rows_text)

logger = logging.getLogger(__name__)

# A question is far smaller than a dashboard, and someone is waiting.
CHAT_LIMITS = BudgetLimits(max_steps=20, max_tokens=400_000, max_wall_seconds=300, max_sql_queries=20)
MAX_RESULTS = 3
HISTORY_TURNS = 4
UNCHECKED = ("You answered without running a query. Numbers must come from the data, not from the skill's text. "
             "Call show_result with a chart whose SQL answers the question, then reply in a sentence or two.")


class ShownResult(BaseModel):
    chart: dict[str, Any]
    explanation: str


class ChatResult(BaseModel):
    status: RunStatus
    thread_id: str
    run_id: str
    answer: str = ""
    results: list[ShownResult] = Field(default_factory=list)
    error: str | None = None
    usage: dict[str, float] = Field(default_factory=dict)


class ShowInput(ChartInput):
    explanation: str = Field(default="", description="One sentence: what it shows and how it's defined")


def make_show_result(runtime: Runtime, shown: list[ShownResult]) -> BaseTool:
    @reporting_failures
    def show_result(explanation: str = "", **args: Any) -> str:
        """Show the person your answer as a chart or table. It runs first, and is shown only if it works."""
        if len(shown) >= MAX_RESULTS:
            raise InvalidRequest(f"an answer shows at most {MAX_RESULTS} results; reply with what's shown")
        chart = chart_from(args, runtime.clickhouse)
        data = check_chart(runtime, chart)
        if not data["rows"]:
            return "FAILED: that returned no rows, so it wasn't shown. Check its filters, or say nothing matched."
        result = ShownResult(chart=chart.model_dump(mode="json"), explanation=explanation)
        shown.append(result)
        runtime.emit("result", index=len(shown) - 1, chart=result.chart, explanation=explanation)
        return f"Shown. It has {data['row_count']} rows:\n{rows_text(data['rows'])}\nNow reply to the person."

    return StructuredTool.from_function(func=show_result, name="show_result", args_schema=ShowInput)


def history(db: Database, thread_id: str, run_id: str) -> str:
    """The conversation so far, briefly: each question, the answer, and the SQL behind it."""
    turns = db.all("""SELECT prompt, result FROM runs WHERE thread_id = ? AND run_id != ? AND status != 'running'
                      ORDER BY started_at DESC LIMIT ?""", (thread_id, run_id, HISTORY_TURNS))
    if not turns:
        return ""
    lines = []
    for turn in reversed(turns):
        result = loads(turn["result"]) or {}
        lines.append(f"Q: {turn['prompt'][:500]}")
        if result.get("answer"):
            lines.append(f"A: {result['answer'][:600]}")
        for shown in result.get("results") or []:
            chart = shown.get("chart") or {}
            lines.append(f"Shown: {chart.get('title')} ({chart.get('viz')}), sql: {' '.join(chart.get('sql', '').split())[:400]}")
    return "The conversation so far:\n" + "\n".join(lines) + "\n\nNew question: "


def in_workbook(prompt: str, current_chart: dict[str, Any]) -> str:
    return ("The person is asking from a workbook. The query open in their tab, as a chart:\n"
            f"```json\n{json.dumps(current_chart, indent=1)}\n```\n"
            "To change it, show the changed chart with show_result, keeping its key and whatever they didn't ask "
            "to change.\n\n" + prompt)


def run_chat(*, settings: Settings, db: Database, clickhouse: ClickHouse, skills: Skills, model: BaseChatModel,
             run_id: str, thread_id: str, prompt: str, sink: EventSink | None = None,
             current_chart: dict[str, Any] | None = None, **_: Any) -> ChatResult:
    runtime = make_runtime(settings, db, clickhouse, skills, run_id=run_id, thread_id=thread_id, sink=sink,
                           limits=CHAT_LIMITS)
    shown: list[ShownResult] = []

    def finish(status: RunStatus, *, answer: str = "", error: str | None = None) -> ChatResult:
        return ChatResult(status=status, thread_id=thread_id, run_id=run_id, answer=answer, results=shown, error=error,
                          usage=runtime.budget.snapshot())

    if not runtime.sources:
        # With nothing to load, a model invents arguments for load_skill rather than saying so.
        return finish(RunStatus.FAILED, error="No source has been learned yet. Open Sources and learn one.")
    try:
        tools = [make_load_skill(runtime), make_run_sql(runtime), make_show_result(runtime, shown)]
        middleware = RunMiddleware(runtime.budget, agent="chat", run_id=run_id, sink=sink)
        agent = create_agent(model=model, tools=tools, system_prompt=load_prompt("chat"), middleware=[middleware])
        question = in_workbook(prompt, current_chart) if current_chart else prompt
        intro = f"Sources (load_skill takes the name before the colon):\n{describe_sources(runtime.sources)}\n\n"
        config = {"recursion_limit": RECURSION_LIMIT}
        result = agent.invoke({"messages": [HumanMessage(intro + history(db, thread_id, run_id) + question)]}, config)
        if not shown and runtime.budget.sql_queries == 0:
            # Small models in particular answer from the skill's text, with numbers nobody ran. Send it
            # back once to get the number from the data.
            result = agent.invoke({"messages": [*result["messages"], HumanMessage(UNCHECKED)]}, config)
        answer = final_text(result)
        if not answer and not shown:
            return finish(RunStatus.FAILED, error="The agent stopped without an answer. Try asking more specifically.")
        if not shown and runtime.budget.sql_queries == 0:
            answer = f"{answer}\n\n_Nova didn't run a query for this answer, so its numbers aren't checked against the data._"
        return finish(RunStatus.FINISHED, answer=answer)
    except BudgetExceeded as error:
        logger.warning("chat stopped by budget", extra={"run_id": run_id, "resource": error.resource})
        return finish(RunStatus.PARTIAL, error="That took longer than a question should. Try asking something narrower.")
    except NovaError as error:
        logger.error("chat failed", extra={"run_id": run_id, "reason": error.message})
        return finish(RunStatus.FAILED, error=error.message)
    except Exception:
        logger.exception("chat crashed", extra={"run_id": run_id})
        return finish(RunStatus.FAILED, error="Something went wrong answering that; try again.")
