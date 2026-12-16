-- A multi-tenant vehicle rental platform. Each tenant is a rental company.
-- Money is integer cents in the tenant's own currency; timestamps are UTC.
-- ClickHouse declares no keys or foreign keys: ORDER BY is the sort key, not a uniqueness rule.
-- Statements are separated by a line holding only `;`, because ClickHouse runs one at a time.
DROP DATABASE IF EXISTS rental
;
CREATE DATABASE rental COMMENT 'Vehicle rental platform: one tenant per rental company'
;
-- Lookup for payments.status_code, from the payment system's legacy codes.
CREATE TABLE rental.payment_statuses (
    status_code Int16,
    status_name String,
    description String,
    is_settled  Bool
) ENGINE = MergeTree ORDER BY status_code
;
-- What one unit of a currency was worth in US dollars, by month.
CREATE TABLE rental.fx_rates (
    rate_month   Date,
    currency     LowCardinality(String),
    usd_per_unit Float64
) ENGINE = MergeTree ORDER BY (rate_month, currency)
;
CREATE TABLE rental.tenants (
    tenant_id     Int32,
    tenant_name   String,
    country_code  LowCardinality(String),
    currency      LowCardinality(String),
    timezone      LowCardinality(String),
    plan          LowCardinality(String),
    status        LowCardinality(String),
    onboarded_on  Date,
    offboarded_on Nullable(Date),
    is_demo       Bool,
    created_at    DateTime('UTC'),
    updated_at    DateTime('UTC')
) ENGINE = MergeTree ORDER BY tenant_id
;
CREATE TABLE rental.branches (
    branch_id   Int32,
    tenant_id   Int32,
    branch_code String COMMENT 'unique only within a tenant',
    branch_name String,
    city        LowCardinality(String),
    branch_type LowCardinality(String),
    opened_on   Date,
    created_at  DateTime('UTC'),
    updated_at  DateTime('UTC')
) ENGINE = MergeTree ORDER BY (tenant_id, branch_id)
;
-- Prices by vehicle class. A new version starts each January and June; valid_to is NULL on the current one.
CREATE TABLE rental.rate_plans (
    rate_plan_id      UUID,
    tenant_id         Int32,
    vehicle_class     LowCardinality(String),
    plan_name         String,
    daily_rate_cents  Int32,
    weekly_rate_cents Int32,
    valid_from        Date,
    valid_to          Nullable(Date),
    created_at        DateTime('UTC'),
    updated_at        DateTime('UTC')
) ENGINE = MergeTree ORDER BY (tenant_id, rate_plan_id)
;
CREATE TABLE rental.vehicles (
    vehicle_id       Int32,
    tenant_id        Int32,
    home_branch_id   Int32,
    fleet_number     String COMMENT 'unique only within a tenant',
    plate            String,
    vin              String,
    make             LowCardinality(String),
    model            LowCardinality(String),
    model_year       Int32,
    vehicle_class    LowCardinality(String),
    fuel_type        LowCardinality(String),
    daily_rate_cents Int32 COMMENT 'the list price when it was bought, never updated',
    acquired_on      Date,
    retired_on       Nullable(Date),
    status           LowCardinality(String),
    created_at       DateTime('UTC'),
    updated_at       DateTime('UTC')
) ENGINE = MergeTree ORDER BY (tenant_id, vehicle_id)
;
CREATE TABLE rental.customers (
    customer_id      Int32,
    tenant_id        Int32,
    full_name        String,
    email            String,
    phone            String,
    country_code     LowCardinality(String),
    date_of_birth    Nullable(Date32),
    is_corporate     Bool,
    company_name     Nullable(String),
    loyalty_tier     LowCardinality(String),
    marketing_opt_in Bool,
    created_on       Date,
    created_at       DateTime('UTC'),
    updated_at       DateTime('UTC')
) ENGINE = MergeTree ORDER BY (tenant_id, customer_id)
;
-- One row per revision: a change to a reservation adds a row with the next revision.
CREATE TABLE rental.reservations (
    reservation_id     UUID,
    revision           Int16,
    is_current         Bool,
    tenant_id          Int32,
    confirmation_code  String,
    customer_id        Int32,
    vehicle_class      LowCardinality(String),
    rate_plan_id       UUID,
    pickup_branch_id   Int32,
    return_branch_id   Int32,
    pickup_at          DateTime('UTC'),
    return_at          DateTime('UTC'),
    booking_channel    LowCardinality(String),
    status             LowCardinality(String),
    quoted_total_cents Int64,
    cancelled_at       Nullable(DateTime('UTC')),
    created_at         DateTime('UTC'),
    updated_at         DateTime('UTC')
) ENGINE = MergeTree ORDER BY (tenant_id, reservation_id, revision)
;
CREATE TABLE rental.rental_agreements (
    agreement_id     Int64,
    tenant_id        Int32,
    agreement_number String,
    reservation_id   Nullable(UUID) COMMENT 'NULL for walk-ins',
    vehicle_id       Int32,
    customer_id      Int32,
    rate_plan_id     UUID,
    pickup_branch_id Int32,
    return_branch_id Int32,
    booked_at        DateTime('UTC'),
    start_ts         DateTime('UTC'),
    planned_end_ts   DateTime('UTC'),
    returned_ts      Nullable(DateTime('UTC')),
    status           LowCardinality(String),
    daily_rate_cents Int32,
    odometer_out_km  Nullable(Int32),
    odometer_in_km   Nullable(Int32),
    booking_channel  LowCardinality(String),
    source_system    LowCardinality(String),
    deleted_at       Nullable(DateTime('UTC')),
    created_at       DateTime('UTC'),
    updated_at       DateTime('UTC')
) ENGINE = MergeTree ORDER BY (tenant_id, agreement_id)
;
CREATE TABLE rental.invoices (
    invoice_id            Int64,
    tenant_id             Int32,
    agreement_id          Int64,
    invoice_number        String,
    invoice_type          LowCardinality(String) COMMENT 'invoice or credit_note',
    credits_invoice_id    Nullable(Int64),
    supersedes_invoice_id Nullable(Int64) COMMENT 'set on a corrected invoice; the one it replaces is superseded',
    issued_on             Date,
    due_on                Date,
    paid_on               Nullable(Date),
    status                LowCardinality(String),
    currency              LowCardinality(String),
    subtotal_cents        Int64 COMMENT 'negative on a credit note',
    tax_cents             Int64,
    total_cents           Int64,
    created_at            DateTime('UTC'),
    updated_at            DateTime('UTC')
) ENGINE = MergeTree ORDER BY (tenant_id, invoice_id)
;
CREATE TABLE rental.invoice_lines (
    invoice_line_id Int64,
    invoice_id      Int64,
    line_type       LowCardinality(String),
    description     String,
    quantity        Int32,
    unit_cents      Int64,
    amount_cents    Int64
) ENGINE = MergeTree ORDER BY (invoice_id, invoice_line_id)
;
-- Card payments arrive in real time; bank transfers are imported from statements days later.
CREATE TABLE rental.payments (
    payment_id         UUID,
    tenant_id          Int32,
    invoice_id         Nullable(Int64) COMMENT 'NULL on a deposit hold',
    agreement_id       Int64,
    payment_type       LowCardinality(String),
    payment_method     LowCardinality(String),
    status_code        Int16,
    amount_cents       Int64,
    currency           LowCardinality(String),
    provider           LowCardinality(Nullable(String)),
    provider_reference Nullable(String),
    attempted_at       DateTime('UTC'),
    settled_at         Nullable(DateTime('UTC')),
    created_at         DateTime('UTC'),
    updated_at         DateTime('UTC')
) ENGINE = MergeTree ORDER BY (tenant_id, attempted_at, payment_id)
;
CREATE TABLE rental.vehicle_damages (
    damage_id                 Int64,
    tenant_id                 Int32,
    vehicle_id                Int32,
    agreement_id              Nullable(Int64) COMMENT 'NULL when found between rentals',
    reported_on               Date,
    damage_type               LowCardinality(String),
    location_on_vehicle       LowCardinality(String),
    severity                  LowCardinality(String),
    status                    LowCardinality(String),
    estimated_cost_cents      Int64,
    final_cost_cents          Nullable(Int64) COMMENT 'NULL until repaired',
    repaired_on               Nullable(Date),
    charged_to_customer       Bool,
    insurance_claimed         Bool,
    insurance_recovered_cents Int64 DEFAULT 0,
    notes                     Nullable(String),
    created_at                DateTime('UTC'),
    updated_at                DateTime('UTC')
) ENGINE = MergeTree ORDER BY (tenant_id, damage_id)
;
CREATE TABLE rental.maintenance_events (
    maintenance_id UUID,
    tenant_id      Int32,
    vehicle_id     Int32,
    branch_id      Int32,
    damage_id      Nullable(Int64) COMMENT 'set when the job is a damage repair',
    event_type     LowCardinality(String),
    status         LowCardinality(String),
    scheduled_for  Date,
    started_on     Nullable(Date),
    completed_on   Nullable(Date),
    odometer_km    Int32,
    vendor_name    String,
    cost_cents     Nullable(Int64) COMMENT 'NULL until completed',
    created_at     DateTime('UTC'),
    updated_at     DateTime('UTC')
) ENGINE = MergeTree ORDER BY (tenant_id, maintenance_id)
