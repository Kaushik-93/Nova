"""Workbooks over HTTP, on the real database and Cube, using the chart gallery's small semantic model.
A workbook is its owner's alone, and a tab reaches a dashboard only one its owner may change."""

import shutil
import uuid
from unittest import mock

import pytest
from fastapi.testclient import TestClient

from agent.api.main import create_app
from agent.api.runs import RunManager
from agent.config import get_settings
from agent.dashboards import load_spec
from agent.db import apply_schema, create_pool
from agent.gallery import MODEL_SLUG, A, publish_model
from agent.harness.audit import AuditLog
from agent.harness.executor import SqlExecutor
from agent.semantic.access import tenancy_of
from agent.tools.skill_store import SkillStore
from agent.tools.sources import get_source_by_slug

pytestmark = pytest.mark.integration

PASSWORD = "a-long-test-password"
BY_CLASS = {"key": "by_class", "title": "Rentals by class", "viz": "bar", "measures": [f"{A}.rentals"],
            "dimensions": [f"{A}.vehicle_class"], "time_dimension": f"{A}.start_ts", "grain": "month", "periods": 12}


@pytest.fixture(scope="module")
def gallery_model():
    settings = get_settings()
    pool = create_pool(settings.database_url)
    apply_schema(pool)
    store = SkillStore(settings.nova_skills_dir, pool)
    existed = store.path(MODEL_SLUG).exists()
    publish_model(store, SqlExecutor(settings.trino_url, AuditLog(pool)), tenancy_of(get_source_by_slug(pool, "demo-rental")))
    yield
    if not existed:
        shutil.rmtree(store.path(MODEL_SLUG), ignore_errors=True)
    pool.close()


@pytest.fixture(scope="module")
def app(gallery_model):
    with mock.patch.object(RunManager, "mark_abandoned"), TestClient(create_app()) as client:
        yield client.app


@pytest.fixture(scope="module")
def admin(app):
    settings = get_settings()
    client = TestClient(app)
    assert client.post("/api/auth/login", json={"email": settings.nova_admin_email,
                                                "password": settings.nova_admin_password}).status_code == 200
    return client


@pytest.fixture
def person(app, admin):
    created = []

    def make() -> TestClient:
        email = f"wb-{uuid.uuid4().hex[:10]}@nova.local"
        response = admin.post("/api/users", json={"email": email, "password": PASSWORD, "role": "analyst"})
        assert response.status_code == 201, response.text
        assert admin.put(f"/api/users/{response.json()['id']}/access", json=[{"source": "demo-rental", "tenant_ids": None}]).status_code == 200
        created.append(email)
        client = TestClient(app)
        assert client.post("/api/auth/login", json={"email": email, "password": PASSWORD}).status_code == 200
        return client

    yield make
    with app.state.services.pool.connection() as conn:
        for email in created:
            conn.execute("DELETE FROM workbooks WHERE created_by = %s", (email,))
            projects = [row[0] for row in conn.execute("SELECT id FROM projects WHERE created_by = %s", (email,)).fetchall()]
            conn.execute("DELETE FROM dashboards WHERE project_id = ANY(%s)", (projects,))
            conn.execute("DELETE FROM projects WHERE id = ANY(%s)", (projects,))
            conn.execute("DELETE FROM users WHERE email = %s", (email,))


def test_a_workbook_keeps_a_query_per_tab_and_is_its_owners_alone(person):
    owner, other = person(), person()
    slug = owner.post("/api/workbooks", json={"chart": BY_CLASS}).json()["slug"]
    workbook = owner.get(f"/api/workbooks/{slug}").json()
    assert workbook["name"] == "Rentals by class"
    first = workbook["tabs"][0]
    assert first["chart"]["measures"] == [f"{A}.rentals"]

    second = owner.post(f"/api/workbooks/{slug}/tabs", json={}).json()
    assert second["chart"] is None and second["name"] == "Query 2"
    total = {"key": "total", "title": "Total", "viz": "big_number", "measures": [f"{A}.rentals"]}
    saved = owner.put(f"/api/workbooks/{slug}/tabs/{second['id']}", json={"chart": total, "name": "Total"})
    assert saved.status_code == 200, saved.text
    unfit = owner.put(f"/api/workbooks/{slug}/tabs/{second['id']}", json={"chart": {**total, "dimensions": [f"{A}.plan"]}})
    assert unfit.status_code == 422  # a number takes no dimensions, and the server says so
    assert [tab["name"] for tab in owner.get(f"/api/workbooks/{slug}").json()["tabs"]] == ["Rentals by class", "Total"]

    assert owner.delete(f"/api/workbooks/{slug}/tabs/{second['id']}").status_code == 200
    assert owner.delete(f"/api/workbooks/{slug}/tabs/{first['id']}").status_code == 400  # the last tab stays
    assert all(row["slug"] != slug for row in other.get("/api/workbooks").json())
    assert other.get(f"/api/workbooks/{slug}").status_code == 404
    assert other.put(f"/api/workbooks/{slug}/tabs/{first['id']}", json={"name": "mine"}).status_code == 404
    assert other.delete(f"/api/workbooks/{slug}").status_code == 404


def test_a_tab_runs_as_a_chart_and_lists_periods_in_its_results(person):
    owner = person()
    results = {**BY_CLASS, "viz": "table", "time_axis": True}
    response = owner.post("/api/semantic/chart", json={"chart": results})
    assert response.status_code == 200, response.text
    body = response.json()
    assert f"{A}.start_ts.month" in body["rows"][0]
    assert {"granularity": "month"}.items() <= body["query"]["time_dimensions"][0].items()


def test_a_tab_goes_onto_a_dashboard_its_owner_can_change(person, admin):
    owner, other = person(), person()
    slug = owner.post("/api/workbooks", json={"chart": BY_CLASS}).json()["slug"]
    tab = owner.get(f"/api/workbooks/{slug}").json()["tabs"][0]["id"]
    project = owner.post("/api/projects", json={"name": "Workbook test", "description": ""}).json()["slug"]

    made = owner.post(f"/api/workbooks/{slug}/tabs/{tab}/to-dashboard", json={"project": project, "sheet": None, "sheet_name": "From a workbook"})
    assert made.status_code == 200, made.text
    sheet = made.json()["sheet"]
    again = owner.post(f"/api/workbooks/{slug}/tabs/{tab}/to-dashboard", json={"project": project, "sheet": sheet})
    assert again.status_code == 200, again.text
    assert again.json()["key"] == "by_class_2"  # a second copy gets a key of its own

    spec, record = load_spec(owner.app.state.services.pool, sheet)
    assert [chart.key for chart in spec.charts] == ["by_class", "by_class_2"]
    assert record["catalogs"] == ["demo_rental"]
    shown = owner.post(f"/api/dashboards/{sheet}/charts/by_class_2/data", json={})
    assert shown.status_code == 200 and shown.json()["rows"], shown.text

    # Someone else can't add to it, even with a workbook of their own.
    theirs = other.post("/api/workbooks", json={"chart": BY_CLASS}).json()["slug"]
    their_tab = other.get(f"/api/workbooks/{theirs}").json()["tabs"][0]["id"]
    refused = other.post(f"/api/workbooks/{theirs}/tabs/{their_tab}/to-dashboard", json={"project": project, "sheet": sheet})
    assert refused.status_code in (403, 404)
    assert len(load_spec(owner.app.state.services.pool, sheet)[0].charts) == 2
