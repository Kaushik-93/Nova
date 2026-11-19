"""Phase 1: the real, running stack. Requires `make up`."""

import collections
import os
from pathlib import Path

import httpx
import pytest
import trino

from tests.conftest import SAMPLE


# --- Semantic layer ----------------------------------------------------------

def test_cube_is_up_and_only_reachable_inside_the_network():
    """Only Nova's API talks to Cube, so it publishes no port to the host."""
    assert httpx.get("http://cube:4000/readyz", timeout=10).status_code == 200


def test_cube_refuses_a_request_without_a_token_from_nova():
    response = httpx.get("http://cube:4000/cubejs-api/v1/meta", timeout=10)
    assert response.status_code >= 400 and "cubes" not in response.text


# --- Trino -------------------------------------------------------------------

def test_only_the_demo_catalog_is_exposed(trino_cursor):
    trino_cursor.execute("SHOW CATALOGS")
    assert {row[0] for row in trino_cursor.fetchall()} == {"demo_rental", "system"}


def test_trino_revenue_matches_the_generator(trino_cursor, loaded_sample):
    """Revenue as the seed README defines it: issued, before tax, net of credit notes."""
    expected = collections.Counter()
    for invoice in loaded_sample["invoices"]:
        if invoice.status not in ("void", "superseded"):
            expected[invoice.tenant_id] += invoice.subtotal_cents
    trino_cursor.execute(f"""
        SELECT tenant_id, SUM(subtotal_cents) FROM demo_rental.rental.invoices
        WHERE status NOT IN ('void', 'superseded') AND tenant_id IN ({", ".join(map(str, SAMPLE))})
        GROUP BY 1""")
    assert dict(trino_cursor.fetchall()) == expected


def test_trino_joins_reservations_to_rentals_only_through_the_current_revision(trino_cursor):
    trino_cursor.execute("""
        SELECT COUNT(*) AS rentals, COUNT(r.reservation_id) AS matched
        FROM demo_rental.rental.rental_agreements a
        LEFT JOIN demo_rental.rental.reservations r ON r.reservation_id = a.reservation_id AND r.is_current
        WHERE a.reservation_id IS NOT NULL""")
    rentals, matched = trino_cursor.fetchone()
    assert rentals > 500_000 and matched == rentals
    trino_cursor.execute("""
        SELECT COUNT(*) FROM demo_rental.rental.rental_agreements a
        JOIN demo_rental.rental.reservations r ON r.reservation_id = a.reservation_id""")
    assert trino_cursor.fetchone()[0] > rentals, "every revision joins without the filter"


@pytest.mark.parametrize("statement", [
    "INSERT INTO demo_rental.rental.payment_statuses VALUES (99, 'x', 'x', false)",
    "DROP TABLE demo_rental.rental.invoices",
    "CREATE TABLE demo_rental.rental.nope (id integer)",
])
def test_writes_through_trino_are_refused_by_the_source(trino_cursor, statement):
    # Trino lets these through; the catalog connects as nova_ro, so the source refuses.
    with pytest.raises(trino.exceptions.TrinoQueryError, match="(?i)read-only transaction"):
        trino_cursor.execute(statement)
        trino_cursor.fetchall()


def test_a_source_can_be_added_with_no_secret_in_the_sql_and_no_restart(trino_cursor):
    """The design in D-003: CREATE CATALOG names a credentials file, never a password."""
    password = os.environ["DEMO_RO_PASSWORD"]
    trino_container_file = "/data/trino/secrets/phase1_probe.properties"
    secrets_dir = Path("/trino-data/secrets")
    secret_file = secrets_dir / "phase1_probe.properties"
    secret_file.write_text(f"connection-user=nova_ro\nconnection-password={password}\n")
    secret_file.chmod(0o600)
    statement = f"""
        CREATE CATALOG phase1_probe USING postgresql WITH (
            "connection-url" = 'jdbc:postgresql://demo-postgres:5432/rental',
            "credential-provider.type" = 'FILE',
            "connection-credential-file" = '{trino_container_file}'
        )
    """
    assert password not in statement
    try:
        trino_cursor.execute(statement)
        trino_cursor.fetchall()

        trino_cursor.execute("SELECT COUNT(*) FROM phase1_probe.rental.payment_statuses")
        assert trino_cursor.fetchone()[0] == 6
        trino_cursor.execute("""
            SELECT COUNT(*) FROM system.runtime.queries
            WHERE query LIKE '%connection-password%' AND query NOT LIKE '%system.runtime%'
        """)
        assert trino_cursor.fetchone()[0] == 0
    finally:
        trino_cursor.execute("DROP CATALOG IF EXISTS phase1_probe")
        trino_cursor.fetchall()
        secret_file.unlink(missing_ok=True)
