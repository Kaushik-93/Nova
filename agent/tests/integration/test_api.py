"""The HTTP API against the real ClickHouse. Runs that need a model aren't started here."""

import pytest
from fastapi.testclient import TestClient

from agent.config import get_settings
from agent.tests.conftest import RENTAL_SKILL

CHART = {"key": "by_status", "title": "Invoices by status", "viz": "bar",
         "sql": "SELECT status, count() AS invoices FROM rental.invoices GROUP BY status ORDER BY invoices DESC",
         "measures": ["invoices"], "dimensions": ["status"]}


@pytest.fixture
def api(settings, clickhouse, monkeypatch):
    monkeypatch.setenv("NOVA_DB_PATH", settings.nova_db_path)
    monkeypatch.setenv("NOVA_SKILLS_DIR", settings.nova_skills_dir)
    monkeypatch.setenv("MODEL_PROVIDER", "ollama")
    get_settings.cache_clear()
    from agent.api.main import create_app
    with TestClient(create_app()) as client:
        yield client
    get_settings.cache_clear()


def test_sources_list_the_databases(api):
    rental = next(s for s in api.get("/api/sources").json() if s["slug"] == "rental")
    assert rental["status"] == "new" and rental["tables"] == 14
    assert api.get("/api/skills/rental").status_code == 404


def test_a_skill_can_be_read_and_edited(api):
    api.app.state.services.skills.write("rental", RENTAL_SKILL, edited=False)
    skill = api.get("/api/skills/rental").json()
    assert skill["markdown"].startswith("# Rental") and len(skill["tables"]) == 14 and not skill["edited"]
    saved = api.put("/api/skills/rental", json={"markdown": "# Edited"}).json()
    assert saved["markdown"].strip() == "# Edited" and saved["edited"]
    assert api.put("/api/skills/..%2Fetc", json={"markdown": "x"}).status_code in (400, 404)


def test_queries_run_read_only(api):
    result = api.post("/api/query", json={"sql": "SELECT count() AS n FROM rental.tenants"}).json()
    assert result["rows"] == [{"n": 60}] and result["columns"][0]["type"] == "UInt64"
    refused = api.post("/api/query", json={"sql": "DROP TABLE rental.tenants"})
    assert refused.status_code == 400 and "SELECT" in refused.json()["error"]
    wrong = api.post("/api/query", json={"sql": "SELECT nope FROM rental.tenants"})
    assert wrong.status_code == 400 and "nope" in wrong.json()["error"]
    csv = api.post("/api/query/csv", json={"sql": "SELECT tenant_id FROM rental.tenants ORDER BY tenant_id LIMIT 2"})
    assert csv.text.splitlines() == ["tenant_id", "1", "2"]


def test_a_chart_runs(api):
    data = api.post("/api/chart", json={"chart": CHART}).json()
    assert data["row_count"] > 1 and data["sql"] == CHART["sql"]
    assert data["annotation"]["measures"]["invoices"]["format"] == "number"
    bad = api.post("/api/chart", json={"chart": {**CHART, "dimensions": ["missing"]}})
    assert bad.status_code == 400 and "missing" in bad.json()["error"]


def test_a_workbook_tab_goes_onto_a_dashboard(api):
    slug = api.post("/api/workbooks", json={"name": "Mine"}).json()["slug"]
    workbook = api.get(f"/api/workbooks/{slug}").json()
    tab = workbook["tabs"][0]
    assert tab["chart"] is None
    api.put(f"/api/workbooks/{slug}/tabs/{tab['id']}", json={"chart": CHART, "name": "Status"})
    added = api.post(f"/api/workbooks/{slug}/tabs/{tab['id']}/to-dashboard", json={"title": "Ops"}).json()
    again = api.post(f"/api/workbooks/{slug}/tabs/{tab['id']}/to-dashboard",
                     json={"dashboard": added["dashboard"]}).json()
    assert again["key"] == "by_status_2"
    board = api.get(f"/api/dashboards/{added['dashboard']}").json()
    assert board["title"] == "Ops" and len(board["spec"]["charts"]) == 2
    data = api.post(f"/api/dashboards/{added['dashboard']}/charts/by_status_2/data", json={}).json()
    assert data["row_count"] > 1
    assert api.patch(f"/api/dashboards/{added['dashboard']}", json={"title": "Ops 2"}).json()["title"] == "Ops 2"
    assert api.get("/api/workbooks").json()[0]["tabs"] == 1
    assert api.delete(f"/api/dashboards/{added['dashboard']}").status_code == 200
    assert api.delete(f"/api/workbooks/{slug}").status_code == 200


def test_unknown_things_are_404(api):
    assert api.get("/api/runs/run-nope").status_code == 404
    assert api.get("/api/dashboards/nope").status_code == 404
    assert api.get("/api/chats/nope").status_code == 404
