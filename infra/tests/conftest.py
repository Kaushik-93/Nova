from __future__ import annotations

import os
from datetime import date
from typing import Iterator

import psycopg
import pytest
import trino

from seed.rental_generate import RentalData, generate

# A few tenants are enough to test the generator, and tenants don't affect each other: tenant 1
# has the prompt-injection note, 12 and 29 churned, 41 joined in 2024, and 58 is a demo tenant.
SAMPLE = (1, 12, 29, 41, 58)


@pytest.fixture(scope="session")
def trino_cursor() -> Iterator[trino.dbapi.Cursor]:
    connection = trino.dbapi.connect(host="trino", port=8080, user="nova-tests")
    yield connection.cursor()
    connection.close()


def connect_rental(user: str = "nova_ro") -> psycopg.Connection:
    secret = "DEMO_RO_PASSWORD" if user == "nova_ro" else "DEMO_OWNER_PASSWORD"
    return psycopg.connect(host="demo-postgres", dbname="rental", user=user, password=os.environ[secret])


@pytest.fixture(scope="session")
def seeded_end_day() -> date:
    with connect_rental("rental_owner") as conn:
        return conn.execute("SELECT end_day FROM _seed.meta").fetchone()[0]


@pytest.fixture(scope="session")
def loaded_sample(seeded_end_day: date) -> RentalData:
    """The sample tenants regenerated to the same end date, so they must match what was loaded."""
    return generate(seeded_end_day, SAMPLE)
