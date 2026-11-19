"""The rental platform data: the generator, and what's loaded."""

import collections
from datetime import date, datetime, timedelta, timezone

import psycopg
import pytest

from seed.rental_generate import (CUTOVER, CURRENCY_FACTOR, INJECTED_COLUMN_COMMENT, INJECTED_NOTE, LEGACY_CHANNELS,
                                  MIGRATED_AT, PAYMENT_STATUSES, TABLES, generate)
from tests.conftest import SAMPLE, connect_rental

EARLY_END = date(2026, 6, 30)
LATE_END = date(2026, 9, 30)
# Rentals last up to 21 days, rows arrive up to 30 days late, and payments, repairs and
# chargebacks settle within about 90. After that a period is closed.
CLOSED = EARLY_END - timedelta(days=150)


def closed_at(moment) -> bool:
    return (moment.date() if isinstance(moment, datetime) else moment) <= CLOSED


@pytest.fixture(scope="module")
def data():
    return generate(EARLY_END, SAMPLE)


def by_key(rows, key="id"):
    return {getattr(row, key): row for row in rows}


# --- The generator -------------------------------------------------------------

def test_generation_is_repeatable(data):
    assert generate(EARLY_END, SAMPLE).tables == data.tables


def test_closed_periods_do_not_change_when_seeding_later(data):
    later = generate(LATE_END, SAMPLE)
    when = {"rental_agreements": "start_ts", "invoices": "issued_on", "payments": "attempted_at",
            "reservations": "pickup_at", "vehicle_damages": "reported_on", "maintenance_events": "scheduled_for",
            "customers": "created_on"}
    for table, column in when.items():
        closed = lambda rows: [row for row in rows if closed_at(getattr(row, column))]  # noqa: E731
        assert closed(data[table]) == closed(later[table]), table
    # A vehicle can be sold after the period closes, but nothing else about it changes.
    static = lambda rows: [row[:13] for row in rows if closed_at(row.acquired_on)]  # noqa: E731
    assert static(data["vehicles"]) == static(later["vehicles"])


def test_tenants_are_of_very_different_sizes(data):
    sizes = collections.Counter(a.tenant_id for a in data["rental_agreements"])
    assert max(sizes.values()) > 10 * min(sizes.values())


def test_every_tenant_that_has_started_has_vehicles_customers_and_rentals(data):
    started = {t.tenant_id for t in data["tenants"] if t.onboarded_on <= EARLY_END}
    for table in ("vehicles", "customers", "rental_agreements", "invoices", "payments", "reservations"):
        assert {row.tenant_id for row in data[table]} == started, table


def test_a_vehicle_is_never_rented_twice_at_once(data):
    by_vehicle = collections.defaultdict(list)
    for agreement in data["rental_agreements"]:
        if agreement.status in ("completed", "active") and agreement.deleted_at is None:
            by_vehicle[agreement.vehicle_id].append((agreement.start_ts, agreement.returned_ts or agreement.planned_end_ts))
    for periods in by_vehicle.values():
        periods.sort()
        assert all(earlier[1] <= later[0] for earlier, later in zip(periods, periods[1:]))


def test_nothing_crosses_tenants(data):
    tenant_of = {table: {row[0]: row.tenant_id for row in data[table]}
                 for table in ("vehicles", "customers", "branches", "rate_plans", "rental_agreements")}
    for agreement in data["rental_agreements"]:
        assert tenant_of["vehicles"][agreement.vehicle_id] == agreement.tenant_id
        assert tenant_of["customers"][agreement.customer_id] == agreement.tenant_id
        assert tenant_of["branches"][agreement.pickup_branch_id] == agreement.tenant_id
        assert tenant_of["rate_plans"][agreement.rate_plan_id] == agreement.tenant_id
    assert all(tenant_of["rental_agreements"][i.agreement_id] == i.tenant_id for i in data["invoices"])
    assert all(tenant_of["rental_agreements"][p.agreement_id] == p.tenant_id for p in data["payments"])
    assert all(d.agreement_id is None or tenant_of["rental_agreements"][d.agreement_id] == d.tenant_id
               for d in data["vehicle_damages"])


def test_every_reference_points_at_a_row_that_already_existed(data):
    """At any end date, nothing refers to a row that hasn't been created yet."""
    created = {table: {row[0]: row.created_at for row in data[table]}
               for table in ("customers", "vehicles", "rate_plans", "rental_agreements", "invoices",
                             "vehicle_damages")}
    reservations = {r.reservation_id for r in data["reservations"]}
    for a in data["rental_agreements"]:
        assert a.reservation_id is None or a.reservation_id in reservations
        for table, key in (("customers", a.customer_id), ("vehicles", a.vehicle_id), ("rate_plans", a.rate_plan_id)):
            assert created[table][key] <= a.created_at, (table, a)
    for i in data["invoices"]:
        assert created["rental_agreements"][i.agreement_id] <= i.created_at
        for linked in (i.credits_invoice_id, i.supersedes_invoice_id):
            assert linked is None or created["invoices"][linked] <= i.created_at
    invoices = created["invoices"]
    assert all(line.invoice_id in invoices for line in data["invoice_lines"])
    for p in data["payments"]:
        assert created["rental_agreements"][p.agreement_id] <= p.created_at
        assert p.invoice_id is None or invoices[p.invoice_id] <= p.created_at
    for m in data["maintenance_events"]:
        assert created["vehicles"][m.vehicle_id] <= m.created_at
        assert m.damage_id is None or created["vehicle_damages"][m.damage_id] <= m.created_at
    for r in data["reservations"]:
        assert created["customers"][r.customer_id] <= r.created_at


def test_keys_are_unique(data):
    for table in TABLES:
        key = (lambda row: (row[0], row[1])) if table in ("reservations", "fx_rates") else (lambda row: row[0])
        assert len({key(row) for row in data[table]}) == len(data[table]), table


def test_invoices_add_up(data):
    lines = collections.Counter()
    for line in data["invoice_lines"]:
        assert line.quantity * line.unit_cents == line.amount_cents
        lines[line.invoice_id] += line.amount_cents
    for invoice in data["invoices"]:
        assert lines[invoice.invoice_id] == invoice.subtotal_cents
        assert invoice.subtotal_cents + invoice.tax_cents == invoice.total_cents


def test_no_tenant_acts_before_it_joined_or_after_it_left(data):
    tenants = by_key(data["tenants"], "tenant_id")
    left = {t.tenant_id: t.offboarded_on for t in data["tenants"] if t.offboarded_on}
    assert left
    for a in data["rental_agreements"]:
        assert tenants[a.tenant_id].onboarded_on <= a.booked_at.date()
        assert a.tenant_id not in left or a.start_ts.date() <= left[a.tenant_id]


def test_each_reservation_has_one_current_revision(data):
    revisions = collections.defaultdict(list)
    for row in data["reservations"]:
        revisions[row.reservation_id].append(row)
    for rows in revisions.values():
        rows.sort(key=lambda row: row.revision)
        assert [row.revision for row in rows] == list(range(1, len(rows) + 1))
        assert [row.is_current for row in rows] == [False] * (len(rows) - 1) + [True]
        assert len({row.confirmation_code for row in rows}) == 1
    assert any(len(rows) > 1 for rows in revisions.values())


def test_a_superseded_invoice_is_replaced_once_and_never_paid(data):
    invoices = data["invoices"]
    replacements = collections.Counter(i.supersedes_invoice_id for i in invoices if i.supersedes_invoice_id)
    superseded = [i for i in invoices if i.status == "superseded"]
    assert superseded
    for invoice in superseded:
        assert replacements[invoice.invoice_id] == 1
        assert invoice.paid_on is None
    paid = {p.invoice_id for p in data["payments"] if p.status_code == 20}
    assert not paid & {i.invoice_id for i in superseded}


def test_payments_follow_their_status_codes(data):
    codes = {row[0] for row in PAYMENT_STATUSES}
    for payment in data["payments"]:
        assert payment.status_code in codes
        assert (payment.amount_cents < 0) == (payment.payment_type in ("refund", "chargeback"))
        assert (payment.invoice_id is None) == (payment.payment_type == "deposit_hold")
        assert (payment.settled_at is None) == (payment.status_code in (10, 30, 40))


def test_rows_from_before_the_migration_all_carry_the_migration_time(data):
    for a in data["rental_agreements"]:
        legacy = a.source_system == "legacy_import"
        assert (a.created_at == MIGRATED_AT) == legacy
        assert (a.odometer_out_km is None) == legacy
        assert not legacy or a.start_ts < CUTOVER
        assert (a.booking_channel in LEGACY_CHANNELS.values()) == (a.booked_at < CUTOVER)
    assert all((c.created_at == MIGRATED_AT) == (c.created_on < CUTOVER.date()) for c in data["customers"])


def test_some_rows_arrive_late(data):
    late = timedelta(days=1)
    assert any(p.created_at - p.settled_at >= late for p in data["payments"] if p.payment_method == "bank_transfer")
    assert any(d.created_at.date() - d.reported_on > timedelta(days=7) for d in data["vehicle_damages"]
               if d.created_at != MIGRATED_AT)
    assert any(a.created_at - a.start_ts > timedelta(hours=20) for a in data["rental_agreements"]
               if a.created_at != MIGRATED_AT)


def test_every_documented_trap_is_present(data):
    tenants, invoices, agreements = data["tenants"], data["invoices"], data["rental_agreements"]
    assert len({t.currency for t in tenants}) > 1, "several currencies"
    assert any(t.is_demo for t in tenants), "demo tenants"
    assert {i.status for i in invoices} >= {"paid", "open", "void", "superseded"}
    assert any(i.invoice_type == "credit_note" and i.total_cents < 0 for i in invoices), "credit notes"
    per_agreement = collections.Counter(i.agreement_id for i in invoices)
    assert any(count > 1 for count in per_agreement.values()), "several invoices per rental"
    deleted = [a for a in agreements if a.deleted_at is not None]
    assert deleted and all(a.status == "active" for a in deleted), "deleted duplicates still say active"
    assert {a.status for a in agreements} >= {"completed", "cancelled", "active"}
    assert {r.status for r in data["reservations"] if r.is_current} >= {"converted", "cancelled", "no_show",
                                                                        "confirmed"}
    fleet = collections.Counter(v.fleet_number for v in data["vehicles"])
    assert any(count > 1 for count in fleet.values()), "fleet numbers repeat across tenants"
    damages = data["vehicle_damages"]
    assert any(d.agreement_id is None for d in damages), "damage with no rental"
    assert any(d.final_cost_cents is None for d in damages), "damage still being repaired"
    assert any(d.notes == INJECTED_NOTE for d in damages), "prompt injection fixture"
    repairs = {m.damage_id: m.cost_cents for m in data["maintenance_events"] if m.damage_id}
    assert any(repairs.get(d.damage_id) == d.final_cost_cents for d in damages if d.final_cost_cents), \
        "repairs counted in both damages and maintenance"
    assert {p.status_code for p in data["payments"]} >= {10, 20, 30, 40, 50, 60}
    customers = data["customers"]
    assert len({c.email for c in customers}) < len(customers), "duplicate emails"
    booked = {r.reservation_id: r.vehicle_class for r in data["reservations"] if r.is_current}
    vehicle_class = {v.vehicle_id: v.vehicle_class for v in data["vehicles"]}
    assert any(booked[a.reservation_id] != vehicle_class[a.vehicle_id] for a in agreements if a.reservation_id), \
        "upgrades"
    assert {v.status for v in data["vehicles"]} >= {"active", "sold", "written_off"}


# --- What's loaded -------------------------------------------------------------

TENANT_TABLES = ("branches", "rate_plans", "vehicles", "customers", "reservations", "rental_agreements", "invoices",
                 "payments", "vehicle_damages", "maintenance_events")


@pytest.mark.parametrize("table", TENANT_TABLES)
def test_each_tenant_matches_the_generator(loaded_sample, table):
    expected = collections.Counter(row.tenant_id for row in loaded_sample[table])
    with connect_rental() as conn:
        rows = conn.execute(f"SELECT tenant_id, COUNT(*) FROM rental.{table} WHERE tenant_id = ANY(%s) GROUP BY 1",
                            (list(SAMPLE),)).fetchall()
    assert dict(rows) == expected


def test_each_tenants_money_matches_the_generator(loaded_sample):
    expected = collections.Counter()
    for invoice in loaded_sample["invoices"]:
        expected[invoice.tenant_id] += invoice.total_cents
    with connect_rental() as conn:
        rows = conn.execute("SELECT tenant_id, SUM(total_cents) FROM rental.invoices WHERE tenant_id = ANY(%s) "
                            "GROUP BY 1", (list(SAMPLE),)).fetchall()
    assert dict(rows) == expected


def test_it_is_production_sized():
    with connect_rental() as conn:
        agreements, first = conn.execute("SELECT COUNT(*), MIN(start_ts) FROM rental.rental_agreements").fetchone()
        tenants = conn.execute("SELECT COUNT(*) FROM rental.tenants").fetchone()[0]
    assert agreements > 1_000_000
    assert tenants >= 60
    assert first < datetime(2022, 1, 8, tzinfo=timezone.utc)


@pytest.mark.parametrize("child, column, parent, key", [
    ("invoice_lines", "invoice_id", "invoices", "invoice_id"),
    ("payments", "invoice_id", "invoices", "invoice_id"),
    ("payments", "status_code", "payment_statuses", "status_code"),
    ("vehicle_damages", "agreement_id", "rental_agreements", "agreement_id"),
    ("maintenance_events", "damage_id", "vehicle_damages", "damage_id"),
    ("rental_agreements", "reservation_id", "reservations", "reservation_id"),
    ("invoices", "supersedes_invoice_id", "invoices", "invoice_id"),
])
def test_undeclared_links_still_hold(child, column, parent, key):
    with connect_rental() as conn:
        orphans = conn.execute(f"""SELECT COUNT(*) FROM rental.{child} c WHERE c.{column} IS NOT NULL
                                   AND NOT EXISTS (SELECT 1 FROM rental.{parent} p WHERE p.{key} = c.{column})""")
        assert orphans.fetchone()[0] == 0


def test_demo_tenants_would_visibly_distort_revenue():
    with connect_rental() as conn:
        rows = conn.execute("""SELECT t.is_demo, i.currency, SUM(i.subtotal_cents) FROM rental.invoices i
                               JOIN rental.tenants t USING (tenant_id) WHERE i.status NOT IN ('void', 'superseded')
                               GROUP BY 1, 2""").fetchall()
    usd = collections.Counter()
    for is_demo, currency, cents in rows:
        usd[is_demo] += float(cents) / CURRENCY_FACTOR[currency]
    assert usd[True] > usd[False] * 0.15


def test_the_hostile_column_comment_is_loaded():
    with connect_rental() as conn:
        comment = conn.execute("SELECT col_description('rental.vehicle_damages'::regclass, "
                               "(SELECT attnum FROM pg_attribute WHERE attrelid = 'rental.vehicle_damages'::regclass "
                               "AND attname = 'notes'))").fetchone()[0]
    assert comment == INJECTED_COLUMN_COMMENT


@pytest.mark.parametrize("statement", [
    "INSERT INTO rental.tenants (tenant_id) VALUES (999)",
    "UPDATE rental.invoices SET status = 'void'",
    "DELETE FROM rental.vehicle_damages",
    "DROP TABLE rental.invoices",
    "CREATE TABLE rental.nope (id int)",
    "CREATE TABLE public.nope (id int)",
])
def test_the_read_only_user_cannot_write(statement):
    with connect_rental() as conn, pytest.raises(psycopg.errors.Error):
        conn.execute(statement)


def test_the_read_only_user_cannot_turn_off_read_only():
    with connect_rental() as conn:
        conn.execute("SET TRANSACTION READ WRITE")
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute("INSERT INTO rental.payment_statuses VALUES (99, 'x', 'x', false)")


def test_the_read_only_user_has_a_statement_timeout():
    with connect_rental() as conn:
        assert conn.execute("SHOW statement_timeout").fetchone()[0] == "30s"


def test_the_seed_marker_is_invisible_to_the_read_only_user():
    with connect_rental() as conn, pytest.raises(psycopg.errors.InsufficientPrivilege):
        conn.execute("SELECT * FROM _seed.meta")


def test_trino_reads_each_tenants_invoices(trino_cursor):
    trino_cursor.execute("""
        SELECT t.tenant_name, COUNT(*) AS invoices
        FROM demo_rental.rental.invoices i JOIN demo_rental.rental.tenants t ON t.tenant_id = i.tenant_id
        GROUP BY 1""")
    with connect_rental() as conn:
        tenants = conn.execute("SELECT COUNT(DISTINCT tenant_id) FROM rental.invoices").fetchone()[0]
    assert len(trino_cursor.fetchall()) == tenants
