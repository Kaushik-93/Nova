"""Load the rental demo data and (re)create the read-only user.

    python -m seed.load            load unless this seed version is already there
    python -m seed.load --force    drop everything and load again

The read-only user is reapplied on every run so it always matches .env. The marker
lives in a `_seed` schema that nova_ro can't read, so the profiler never sees it.

The rows are streamed from the generator into COPY in batches, so memory stays flat
however much there is. Keys, foreign keys and indexes are added once it's all in.
"""

from __future__ import annotations

import argparse
import collections
import os
import time as clock
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import psycopg
from psycopg import sql

from seed.rental_generate import INJECTED_COLUMN_COMMENT, SEED_VERSION, TABLES, stream

HERE = Path(__file__).parent
DATABASE = "rental"
OWNER = "rental_owner"
RO_USER = "nova_ro"
BATCH_ROWS = 50_000


def connect() -> psycopg.Connection:
    return psycopg.connect(host="demo-postgres", dbname=DATABASE, user=OWNER,
                           password=os.environ["DEMO_OWNER_PASSWORD"], autocommit=False)


def is_seeded(conn: psycopg.Connection) -> bool:
    with conn.cursor() as cur:
        cur.execute("SELECT to_regclass('_seed.meta')")
        if cur.fetchone()[0] is None:
            conn.rollback()
            return False
        cur.execute("SELECT seed_version FROM _seed.meta")
        row = cur.fetchone()
    conn.rollback()
    return row is not None and row[0] == SEED_VERSION


def _copy(cur: psycopg.Cursor, table: str, rows: list[tuple]) -> None:
    statement = sql.SQL("COPY rental.{} ({}) FROM STDIN").format(
        sql.Identifier(table), sql.SQL(", ").join(map(sql.Identifier, TABLES[table])))
    with cur.copy(statement) as copy:
        for row in rows:
            copy.write_row(row)


def load(conn: psycopg.Connection, end_day: date) -> collections.Counter:
    """Everything in one transaction, so a failed load leaves the previous data in place."""
    started = clock.monotonic()
    counts: collections.Counter = collections.Counter()
    batches: dict[str, list[tuple]] = {table: [] for table in TABLES}
    with conn.cursor() as cur:
        cur.execute((HERE / "rental_schema.sql").read_text())
        for table, row in stream(end_day):
            batch = batches[table]
            batch.append(row)
            if len(batch) >= BATCH_ROWS:
                _copy(cur, table, batch)
                counts[table] += len(batch)
                batch.clear()
                total = sum(counts.values())
                if total % 1_000_000 < BATCH_ROWS:
                    print(f"[seed] {total:,} rows in {clock.monotonic() - started:.0f}s", flush=True)
        for table, batch in batches.items():
            if batch:
                _copy(cur, table, batch)
                counts[table] += len(batch)
        print(f"[seed] {sum(counts.values()):,} rows loaded in {clock.monotonic() - started:.0f}s; adding keys",
              flush=True)
        cur.execute((HERE / "rental_constraints.sql").read_text())
        cur.execute(sql.SQL("COMMENT ON COLUMN rental.vehicle_damages.notes IS {}").format(
            sql.Literal(INJECTED_COLUMN_COMMENT)))
        cur.execute("ANALYZE")
        cur.execute("DROP SCHEMA IF EXISTS _seed CASCADE")
        cur.execute("CREATE SCHEMA _seed")
        cur.execute("CREATE TABLE _seed.meta (seed_version text NOT NULL, end_day date NOT NULL)")
        cur.execute("INSERT INTO _seed.meta VALUES (%s, %s)", (SEED_VERSION, end_day))
    conn.commit()
    return counts


def apply_readonly(conn: psycopg.Connection, password: str) -> None:
    with conn.cursor() as cur:
        cur.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (RO_USER,))
        verb = "ALTER" if cur.fetchone() else "CREATE"
        cur.execute(sql.SQL("{} ROLE {} LOGIN PASSWORD {}").format(
            sql.SQL(verb), sql.Identifier(RO_USER), sql.Literal(password)))
        cur.execute(sql.SQL("""
            ALTER ROLE {ro} SET default_transaction_read_only = on;
            ALTER ROLE {ro} SET statement_timeout = '30s';
            REVOKE ALL ON DATABASE {db} FROM PUBLIC;
            REVOKE ALL ON SCHEMA public FROM PUBLIC;
            GRANT CONNECT ON DATABASE {db} TO {ro};
            GRANT USAGE ON SCHEMA rental TO {ro};
            GRANT SELECT ON ALL TABLES IN SCHEMA rental TO {ro};
        """).format(ro=sql.Identifier(RO_USER), db=sql.Identifier(DATABASE)))
    conn.commit()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--force", action="store_true", help="drop and reload even if already seeded")
    args = parser.parse_args()

    with connect() as conn:
        if not args.force and is_seeded(conn):
            print(f"[seed] rental version {SEED_VERSION} already loaded; use --force to rebuild")
        else:
            started = clock.monotonic()
            # Whole days only: today is still in progress.
            end_day = datetime.now(timezone.utc).date() - timedelta(days=1)
            print(f"[seed] generating rental data through {end_day}", flush=True)
            counts = load(conn, end_day)
            print(f"[seed] {counts['tenants']} tenants, {counts['vehicles']:,} vehicles, "
                  f"{counts['reservations']:,} reservation rows, {counts['rental_agreements']:,} agreements, "
                  f"{counts['invoices']:,} invoices, {counts['payments']:,} payments "
                  f"in {clock.monotonic() - started:.0f}s")
        apply_readonly(conn, os.environ["DEMO_RO_PASSWORD"])
        print(f"[seed] read-only user '{RO_USER}' ready")


if __name__ == "__main__":
    main()
