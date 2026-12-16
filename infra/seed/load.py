"""Load the rental demo data into ClickHouse.

    python -m seed.load            load unless this seed version is already there
    python -m seed.load --force    drop everything and load again

Rows are streamed from the generator in batches, so memory stays flat however much there is.
The version marker lives in a `_nova_seed` database; Nova hides databases starting with `_`.
"""

from __future__ import annotations

import argparse
import collections
import os
import time as clock
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import clickhouse_connect
from clickhouse_connect.driver.client import Client

from seed.rental_generate import INJECTED_COLUMN_COMMENT, SEED_VERSION, TABLES, stream

HERE = Path(__file__).parent
DATABASE = "rental"
BATCH_ROWS = 100_000


def connect() -> Client:
    return clickhouse_connect.get_client(host=os.environ.get("CLICKHOUSE_HOST", "clickhouse"), port=8123,
                                         username=os.environ.get("CLICKHOUSE_USER", "default"),
                                         password=os.environ["CLICKHOUSE_PASSWORD"])


def is_seeded(client: Client) -> bool:
    if not client.command("EXISTS TABLE _nova_seed.meta"):
        return False
    # command() turns a single value into a number when it can, so "2" comes back as 2.
    return str(client.command("SELECT any(seed_version) FROM _nova_seed.meta")) == SEED_VERSION


def statements(text: str) -> list[str]:
    """The schema file's statements: each ends on a line holding only `;`."""
    return [part.strip() for part in text.split("\n;\n") if part.strip().strip(";").strip()]


def load(client: Client, end_day: date) -> collections.Counter:
    started = clock.monotonic()
    counts: collections.Counter = collections.Counter()
    for statement in statements((HERE / "rental_schema.sql").read_text()):
        client.command(statement)
    batches: dict[str, list[tuple]] = {table: [] for table in TABLES}

    def flush(table: str) -> None:
        batch = batches[table]
        client.insert(f"{DATABASE}.{table}", batch, column_names=list(TABLES[table]))
        counts[table] += len(batch)
        batch.clear()

    for table, row in stream(end_day):
        batches[table].append(row)
        if len(batches[table]) >= BATCH_ROWS:
            flush(table)
            total = sum(counts.values())
            if total % 1_000_000 < BATCH_ROWS:
                print(f"[seed] {total:,} rows in {clock.monotonic() - started:.0f}s", flush=True)
    for table, batch in batches.items():
        if batch:
            flush(table)
    client.command(f"ALTER TABLE {DATABASE}.vehicle_damages COMMENT COLUMN notes %(comment)s",
                   parameters={"comment": INJECTED_COLUMN_COMMENT})
    client.command("CREATE DATABASE IF NOT EXISTS _nova_seed")
    client.command("DROP TABLE IF EXISTS _nova_seed.meta")
    client.command("CREATE TABLE _nova_seed.meta (seed_version String, end_day Date) ENGINE = MergeTree ORDER BY tuple()")
    client.insert("_nova_seed.meta", [(SEED_VERSION, end_day)], column_names=["seed_version", "end_day"])
    print(f"[seed] {sum(counts.values()):,} rows loaded in {clock.monotonic() - started:.0f}s", flush=True)
    return counts


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--force", action="store_true", help="drop and reload even if already seeded")
    args = parser.parse_args()

    client = connect()
    if not args.force and is_seeded(client):
        print(f"[seed] rental version {SEED_VERSION} already loaded; use --force to rebuild")
        return
    end_day = datetime.now(timezone.utc).date() - timedelta(days=1)
    counts = load(client, end_day)
    for table, count in sorted(counts.items()):
        print(f"[seed]   {table}: {count:,}")


if __name__ == "__main__":
    main()
