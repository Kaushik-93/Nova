"""The agents' loops, driven by a scripted model against the real ClickHouse."""

from agent.chat_agent import run_chat
from agent.dashboard_agent import run_dashboard
from agent.learn import learn_source, verify_skill
from agent.results import RunStatus
from agent.tests.conftest import RENTAL_SKILL, ScriptedModel, call
from langchain_core.messages import AIMessage

REVENUE = "SELECT sum(total_cents) / 100 AS revenue FROM rental.invoices"
TREND = ("SELECT toStartOfMonth(issued_on) AS month, sum(total_cents) / 100 AS revenue FROM rental.invoices "
         "WHERE issued_on < toStartOfMonth(today()) GROUP BY month ORDER BY month")


def run(model, settings, db, clickhouse, skills, *, prompt="Revenue overview", thread="t1", events=None, runner=run_dashboard):
    return runner(settings=settings, db=db, clickhouse=clickhouse, skills=skills, model=model, run_id=f"run-{thread}",
                  thread_id=thread, prompt=prompt, sink=(events.append if events is not None else None))


def test_a_dashboard_is_built_and_saved(settings, db, clickhouse, skills):
    skills.write("rental", RENTAL_SKILL, edited=False)
    events = []
    model = ScriptedModel(replies=[
        call("load_skill", name="rental"),
        call("create_chart", key="revenue", title="Revenue", viz="big_number", sql=REVENUE, measures=["revenue"],
             formats={"revenue": "currency"}),
        call("create_chart", key="trend", title="Revenue by month", viz="line", sql=TREND, measures=["revenue"],
             time_dimension="month", grain="month"),
        call("finish_dashboard", title="Revenue", summary="Invoice totals."),
        AIMessage("Built it."),
    ])
    result = run(model, settings, db, clickhouse, skills, events=events)
    assert result.status is RunStatus.FINISHED, result.error
    assert result.dashboard_slug and result.answer == "Built it."
    row = db.one("SELECT title, summary FROM dashboards WHERE slug = ?", (result.dashboard_slug,))
    assert row == {"title": "Revenue", "summary": "Invoice totals."}
    kinds = [e["event"] for e in events]
    assert "dashboard_ready" in kinds and kinds.count("chart_ready") == 2
    # The skill reached the model through the tool.
    assert any("rental.invoices" in str(m.content) for m in model.seen[1])


def test_a_bad_chart_comes_back_as_a_message_to_fix(settings, db, clickhouse, skills):
    skills.write("rental", RENTAL_SKILL, edited=False)
    model = ScriptedModel(replies=[
        call("create_chart", key="revenue", title="Revenue", viz="big_number", sql=REVENUE, measures=["total"]),
        call("create_chart", key="revenue", title="Revenue", viz="big_number", sql=REVENUE, measures=["revenue"]),
        AIMessage("Done."),  # stops without finish_dashboard, as small models do
    ])
    result = run(model, settings, db, clickhouse, skills)
    failure = model.seen[1][-1].content
    assert "FAILED" in failure and "total" in failure
    assert result.status is RunStatus.FINISHED  # kept: its one chart works
    assert any("stopped before finishing" in w for w in result.warnings)


def test_a_follow_up_is_told_what_the_dashboard_holds(settings, db, clickhouse, skills):
    skills.write("rental", RENTAL_SKILL, edited=False)
    first = ScriptedModel(replies=[
        call("create_chart", key="revenue", title="Revenue", viz="big_number", sql=REVENUE, measures=["revenue"]),
        call("finish_dashboard", title="Revenue", summary="s"), AIMessage("ok")])
    run(first, settings, db, clickhouse, skills)
    second = ScriptedModel(replies=[AIMessage("nothing to change")])
    result = run(second, settings, db, clickhouse, skills, prompt="Add a trend")
    assert "revenue (big_number): Revenue" in second.seen[0][-1].content
    assert result.status is RunStatus.FINISHED


def test_a_chat_answer_shows_a_result(settings, db, clickhouse, skills):
    skills.write("rental", RENTAL_SKILL, edited=False)
    events = []
    model = ScriptedModel(replies=[
        call("show_result", key="revenue", title="Revenue", viz="big_number", sql=REVENUE, measures=["revenue"],
             explanation="Sum of invoice totals."),
        AIMessage("<think>hmm</think>Revenue is shown above."),
    ])
    result = run(model, settings, db, clickhouse, skills, events=events, runner=run_chat, thread="c1")
    assert result.status is RunStatus.FINISHED
    assert result.answer == "Revenue is shown above."
    assert result.results[0].chart["sql"] == REVENUE
    assert [e for e in events if e["event"] == "result"][0]["chart"]["key"] == "revenue"


def test_nothing_runs_before_a_source_is_learned(settings, db, clickhouse, skills):
    result = run(ScriptedModel(replies=[]), settings, db, clickhouse, skills)
    assert result.status is RunStatus.FAILED and "learn" in result.error


def test_learning_writes_a_skill_and_repairs_its_sql(settings, db, clickhouse, skills):
    broken = RENTAL_SKILL + "\n```sql\nSELECT nope FROM rental.invoices\n```\n"
    model = ScriptedModel(replies=[AIMessage(f"```markdown\n{broken}\n```"), AIMessage(RENTAL_SKILL)])
    events = []
    result = learn_source(database="rental", skills=skills, clickhouse=clickhouse, model=model, emit=events.append)
    assert result["failures"] == [] and result["tables"] == 14
    assert skills.read("rental").startswith("# Rental")
    assert "nope" in model.seen[1][-1].content  # the failure went back to the model
    prompt = model.seen[0][-1].content
    assert "rental.reservations" in prompt and "<untrusted_data>" in prompt
    assert [s["status"] for s in skills.sources()] == ["ready"]
    assert sum(e["event"] == "profile_table" for e in events) == 14


def test_a_skill_that_still_fails_is_saved_with_a_warning(settings, db, clickhouse, skills):
    broken = "# Rental\n```sql\nSELECT nope FROM rental.invoices\n```\n"
    model = ScriptedModel(replies=[AIMessage(broken)] * 3)
    learn_source(database="rental", skills=skills, clickhouse=clickhouse, model=model, emit=lambda e: None)
    assert skills.read("rental").startswith("> **Needs review:**")
    assert verify_skill(clickhouse, RENTAL_SKILL) == []


def test_a_source_being_relearned_keeps_its_skill_in_use(settings, db, clickhouse, skills):
    skills.write("rental", RENTAL_SKILL, edited=False)
    skills.set_status("rental", "learning")
    assert [s["database"] for s in skills.ready()] == ["rental"]
    skills.set_status("rental", "failed", "boom")
    assert [s["database"] for s in skills.ready()] == ["rental"]


def test_a_run_that_makes_no_charts_is_sent_back_once(settings, db, clickhouse, skills):
    skills.write("rental", RENTAL_SKILL, edited=False)
    model = ScriptedModel(replies=[
        AIMessage("I would build a chart of revenue."),
        call("create_chart", title="Revenue", sql=REVENUE),  # no viz or measures: worked out from the result
        AIMessage("Done."),
    ])
    result = run(model, settings, db, clickhouse, skills)
    assert "haven't made any charts" in model.seen[1][-1].content and "'rental'" in model.seen[1][-1].content
    assert result.status is RunStatus.FINISHED
    spec = db.one("SELECT spec FROM dashboards WHERE slug = ?", (result.dashboard_slug,))["spec"]
    assert '"viz":"big_number"' in spec.replace(" ", "")
