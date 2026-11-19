"""The HTTP API on the real database and Cube. The model isn't involved: `run_dashboard`
is replaced by a stub for these tests, and the real thing is tested in tests/llm."""

import json
import threading
import uuid
from unittest import mock

import pytest
from fastapi.testclient import TestClient

from agent.api.main import create_app
from agent.api.runs import RunManager
from agent.config import get_settings
from agent.chat_agent import ChatResult, ShownResult
from agent.dashboard_agent import RunResult, RunStatus

pytestmark = pytest.mark.integration


class FakeRun:
    """Plays a run: emits steps, optionally waits, and returns a result."""

    def __init__(self):
        self.calls = []
        self.release = threading.Event()
        self.release.set()
        self.result = RunStatus.FINISHED

    def __call__(self, *, context, thread_id, sink, **options):
        self.calls.append({"thread_id": thread_id, **options})
        sink({"event": "model_start", "agent": "main"})
        self.release.wait(10)
        sink({"event": "model", "agent": "main", "seconds": 2, "tokens": 50, "tools": [], "text": "done"})
        return RunResult(status=self.result, thread_id=thread_id, run_id=context.run_id, title="T")


@pytest.fixture(scope="module")
def client():
    # Starting a server marks runs it finds in progress as abandoned. Here that would catch real
    # runs in the shared database, so these tests skip it, and remove their own runs afterwards.
    settings = get_settings()
    with mock.patch.object(RunManager, "mark_abandoned"), TestClient(create_app()) as client:
        signed_in = client.post("/api/auth/login", json={"email": settings.nova_admin_email, "password": settings.nova_admin_password})
        assert signed_in.status_code == 200, signed_in.text
        yield client
        with client.app.state.services.pool.connection() as conn:
            conn.execute("DELETE FROM runs WHERE prompt = 'p' OR prompt = 'Show sales'")
            conn.execute("DELETE FROM users WHERE email = %s", (settings.nova_admin_email,))


@pytest.fixture
def fake(client):
    runs = client.app.state.services.runs
    stub = FakeRun()
    original, runs._runner = runs._runner, stub
    yield stub
    stub.release.set()
    runs._runner = original


def wait_for(client, run_id):
    with client.stream("GET", f"/api/runs/{run_id}/events") as stream:
        return [line for line in stream.iter_lines() if line.startswith(("event:", "data:"))]


def test_health(client):
    assert client.get("/api/health").json() == {"status": "ok"}


def test_config_names_the_model_and_no_secrets(client):
    config = client.get("/api/config").json()
    assert set(config) == {"model", "provider"}
    assert get_settings().cubejs_api_secret not in json.dumps(config)


def test_a_run_starts_and_finishes(client, fake):
    started = client.post("/api/runs", json={"prompt": "Show sales"})
    assert started.status_code == 202
    run_id = started.json()["run_id"]

    lines = wait_for(client, run_id)
    run = client.get(f"/api/runs/{run_id}").json()

    assert run["status"] == "finished"
    assert run["result"]["title"] == "T"
    assert "event: end" in lines
    assert sum(line == "event: step" for line in lines) == 2


def test_the_stream_replays_after_a_reconnect(client, fake):
    run_id = client.post("/api/runs", json={"prompt": "p"}).json()["run_id"]
    wait_for(client, run_id)
    first = client.app.state.services.runs.events(run_id)[0]["id"]
    with client.stream("GET", f"/api/runs/{run_id}/events", params={"after": first}) as stream:
        steps = [line for line in stream.iter_lines() if line == "event: step"]
    assert len(steps) == 1


def test_timing_comes_with_the_run(client, fake):
    run_id = client.post("/api/runs", json={"prompt": "p"}).json()["run_id"]
    wait_for(client, run_id)
    timing = client.get(f"/api/runs/{run_id}").json()["timing"]
    assert timing["turns"] == 1 and timing["model_seconds"] == 2


def test_a_conversation_runs_one_thing_at_a_time(client, fake):
    fake.release.clear()
    thread = f"t-{uuid.uuid4().hex[:8]}"
    first = client.post("/api/runs", json={"prompt": "p", "thread_id": thread}).json()["run_id"]

    second = client.post("/api/runs", json={"prompt": "p", "thread_id": thread})

    assert second.status_code == 400
    fake.release.set()
    wait_for(client, first)


def test_an_empty_prompt_is_refused(client):
    assert client.post("/api/runs", json={"prompt": "  "}).status_code == 400


def test_an_unknown_run_is_404(client):
    assert client.get("/api/runs/nope").status_code == 404
    assert client.get("/api/runs/nope/events").status_code == 404


def test_a_paused_run_needs_an_answer_then_continues_on_its_thread(client, fake):
    fake.result = RunStatus.AWAITING_APPROVAL
    started = client.post("/api/runs", json={"prompt": "p", "require_approval": True}).json()
    wait_for(client, started["run_id"])
    assert client.get(f"/api/runs/{started['run_id']}").json()["status"] == "awaiting_approval"
    assert client.post(f"/api/runs/{started['run_id']}/resume", json={}).status_code == 400

    fake.result = RunStatus.FINISHED
    resumed = client.post(f"/api/runs/{started['run_id']}/resume", json={"plan": {"title": "Edited"}})

    assert resumed.status_code == 202
    assert resumed.json()["thread_id"] == started["thread_id"]
    wait_for(client, resumed.json()["run_id"])
    assert fake.calls[-1]["resume"] == {"plan": {"title": "Edited"}, "rejected": False}


def test_a_finished_run_cannot_be_resumed(client, fake):
    run_id = client.post("/api/runs", json={"prompt": "p"}).json()["run_id"]
    wait_for(client, run_id)
    assert client.post(f"/api/runs/{run_id}/resume", json={"answer": "x"}).status_code == 400


def test_a_crashing_run_is_reported_not_lost(client, fake):
    def explode(**options):
        raise RuntimeError("boom")

    client.app.state.services.runs._runner = explode
    run_id = client.post("/api/runs", json={"prompt": "p"}).json()["run_id"]
    wait_for(client, run_id)
    run = client.get(f"/api/runs/{run_id}").json()
    assert run["status"] == "failed"
    assert "boom" not in json.dumps(run)


def test_sources_list_their_skills_and_no_credentials(client):
    sources = client.get("/api/sources").json()
    assert {source["slug"] for source in sources} >= {"demo-rental"}
    assert "password" not in json.dumps(sources).lower()


def test_an_unknown_skill_is_404(client):
    assert client.get("/api/skills/nope").status_code == 404


def test_a_skill_is_served_with_its_definitions(client):
    if client.app.state.services.skills.read_model("demo-rental") is None:
        pytest.skip("generate it, as a Cube model, with make skill")
    skill = client.get("/api/skills/demo-rental").json()
    assert skill["cubes"] and skill["gotchas"] and skill["guide"]
    assert all(cube["measures"] or cube["dimensions"] for cube in skill["cubes"])


def test_an_unknown_dashboard_is_404(client):
    assert client.get("/api/dashboards/nope").status_code == 404


# --- Chat -----------------------------------------------------------------------------------------

CHART = {"key": "rentals", "title": "Rentals", "viz": "big_number", "measures": ["demo_rental__agreements.count"]}


class FakeChat:
    """Answers every question the same way, with one result."""

    def __init__(self):
        self.calls = []

    def __call__(self, *, context, thread_id, sink, prompt, **options):
        self.calls.append({"prompt": prompt, **options})
        sink({"event": "result", "agent": "main", "index": 0, "chart": CHART, "explanation": "e"})
        return ChatResult(status=RunStatus.FINISHED, thread_id=thread_id, run_id=context.run_id,
                          answer=f"answer to {prompt}", results=[ShownResult(chart=CHART, explanation="e", certified=False)])


@pytest.fixture
def fake_chat(client):
    runs = client.app.state.services.runs
    stub = FakeChat()
    original, runs._chat_runner = runs._chat_runner, stub
    yield stub
    runs._chat_runner = original


@pytest.fixture
def analyst(client):
    email, password = f"analyst-{uuid.uuid4().hex[:8]}@nova.local", "a-long-test-password"
    assert client.post("/api/users", json={"email": email, "password": password, "role": "analyst"}).status_code == 201
    other = TestClient(client.app)
    assert other.post("/api/auth/login", json={"email": email, "password": password}).status_code == 200
    yield other
    with client.app.state.services.pool.connection() as conn:
        conn.execute("DELETE FROM users WHERE email = %s", (email,))


def test_a_chat_keeps_its_turns_and_only_its_owner_can_read_or_continue_it(client, fake_chat, analyst):
    first = client.post("/api/chats", json={"prompt": "p"})
    assert first.status_code == 202, first.text
    thread = first.json()["thread_id"]
    assert thread.startswith("chat-")
    assert "event: end" in wait_for(client, first.json()["run_id"])
    follow_up = client.post("/api/chats", json={"prompt": "p", "thread_id": thread})
    assert follow_up.json()["thread_id"] == thread
    wait_for(client, follow_up.json()["run_id"])

    turns = client.get(f"/api/chats/{thread}").json()["turns"]
    assert [turn["status"] for turn in turns] == ["finished", "finished"]
    assert turns[0]["result"]["answer"] == "answer to p"
    assert turns[0]["result"]["results"][0]["chart"]["key"] == "rentals"
    assert "created_by" not in turns[0]
    assert {"thread_id": thread, "title": "p", "turns": 2}.items() <= next(
        chat for chat in client.get("/api/chats").json() if chat["thread_id"] == thread).items()
    assert all(run["thread_id"] != thread for run in client.get("/api/runs").json())  # chats aren't dashboards

    assert analyst.get(f"/api/chats/{thread}").status_code == 404
    assert analyst.post("/api/chats", json={"prompt": "p", "thread_id": thread}).status_code == 404
    assert all(chat["thread_id"] != thread for chat in analyst.get("/api/chats").json())


def test_an_empty_question_is_refused(client, fake_chat):
    assert client.post("/api/chats", json={"prompt": "  "}).status_code == 400


def test_a_chat_run_cannot_be_resumed_as_a_dashboard(client, fake_chat):
    run_id = client.post("/api/chats", json={"prompt": "p"}).json()["run_id"]
    wait_for(client, run_id)
    assert client.post(f"/api/runs/{run_id}/resume", json={"answer": "x"}).status_code == 400


def test_a_workbook_question_carries_the_open_query_and_stays_out_of_the_chat_list(client, fake_chat):
    query = {"key": "t", "title": "T", "viz": "big_number", "measures": ["demo_rental__agreements.count"]}
    started = client.post("/api/chats", json={"prompt": "p", "workbook_chart": query}).json()
    assert started["thread_id"].startswith("workbook-")
    wait_for(client, started["run_id"])
    assert fake_chat.calls[-1]["current_chart"]["key"] == "t"
    assert client.get(f"/api/chats/{started['thread_id']}").json()["turns"][0]["status"] == "finished"
    assert all(chat["thread_id"] != started["thread_id"] for chat in client.get("/api/chats").json())
    plain = client.post("/api/chats", json={"prompt": "p"}).json()
    wait_for(client, plain["run_id"])
    assert fake_chat.calls[-1]["current_chart"] is None
