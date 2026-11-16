"""A question to an answer, with the real model, on the real stack. Run with `make test-llm`.

One conversation, in order, because each turn costs real money: a question, then a follow-up that
only makes sense with the first, which proves a turn continues from the checkpoint alone.
"""

import uuid
from datetime import date

import pytest

from agent.chat_agent import run_chat
from agent.config import get_settings
from agent.dashboard_agent import RunStatus
from agent.dashboards import run_chart
from agent.db import apply_schema, create_checkpointer, create_langgraph_pool, create_pool
from agent.harness.audit import AuditLog, RunContext
from agent.llm import build_model
from agent.semantic.charts import ChartSpec, DashboardSpec, complete_window
from agent.semantic.client import CubeClient, CubeIdentity

pytestmark = [pytest.mark.llm, pytest.mark.integration]

THREAD = f"chat-test-{uuid.uuid4().hex[:10]}"
QUESTION = "How many rental agreements did each vehicle class have over the last 12 months?"
ADMIN = CubeIdentity(sub="tester", role="admin", catalogs=["demo_shop", "demo_marketing", "demo_rental"])


@pytest.fixture(scope="module")
def settings():
    return get_settings()


@pytest.fixture(scope="module")
def pool(settings):
    pool = create_pool(settings.database_url)
    apply_schema(pool)
    yield pool
    pool.close()


@pytest.fixture(scope="module")
def checkpointer(settings):
    graph_pool = create_langgraph_pool(settings.database_url)
    yield create_checkpointer(graph_pool)
    graph_pool.close()


@pytest.fixture(scope="module")
def cube(settings):
    client = CubeClient(settings.cube_url, settings.cubejs_api_secret)
    yield client
    client.close()


@pytest.fixture(scope="module")
def ask(settings, pool, checkpointer):
    model = build_model(settings, effort=settings.nova_chat_effort)
    contexts = []

    def go(prompt: str):
        context = RunContext(run_id=f"llm-chat-{uuid.uuid4().hex[:8]}", user_id="tester")
        contexts.append(context)
        return run_chat(settings=settings, pool=pool, model=model, checkpointer=checkpointer, context=context,
                        thread_id=THREAD, prompt=prompt)
    go.contexts = contexts
    return go


@pytest.fixture(scope="module")
def first(ask):
    return ask(QUESTION)



def test_a_question_is_answered_with_a_chart_from_the_semantic_layer(first, cube, pool, ask):
    assert first.status is RunStatus.FINISHED, first
    assert first.answer and first.results, first
    chart = ChartSpec.model_validate(first.results[0].chart)
    assert all(member.startswith("demo_rental__") for member in chart.members()), chart
    assert any("class" in dimension for dimension in chart.dimensions), chart
    # A rolling window of complete periods, resolved when it's shown, rather than dates written in.
    assert chart.grain and chart.periods and not chart.date_range, chart
    assert chart.window(date.today()) == complete_window(date.today(), chart.grain, chart.periods), chart

    data = run_chart(cube, ADMIN, DashboardSpec(title=chart.title, charts=[chart]), chart.key)
    assert data["rows"], data
    # The answer quotes the numbers the chart shows, rather than numbers of its own.
    largest = max(int(float(row[chart.measures[0]])) for row in data["rows"])
    quoted = (f"{largest:,}", str(largest), f"{largest / 1000:.1f}")
    assert any(text in first.answer for text in quoted), (first.answer, data["rows"])

    # Every query it made through Cube is in the audit log.
    audited = AuditLog(pool).for_run(ask.contexts[0].run_id)
    assert any(entry["kind"] == "semantic_query" and entry["status"] == "ok" for entry in audited), audited


def test_a_follow_up_builds_on_the_conversation(first, ask):
    follow_up = ask("Now show just the economy class, month by month.")
    assert follow_up.status is RunStatus.FINISHED, follow_up
    chart = ChartSpec.model_validate(follow_up.results[0].chart)
    assert chart.time_on_x and chart.grain == "month", chart
    assert any("economy" in value for f in chart.filters for value in f.values), chart
