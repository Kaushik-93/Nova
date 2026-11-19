-- A multi-tenant vehicle rental platform. Each tenant is a rental company.
-- Money is integer cents in the tenant's own currency; timestamps are UTC.
-- Keys, constraints and indexes are added by rental_constraints.sql once the rows are loaded.
DROP SCHEMA IF EXISTS rental CASCADE;
CREATE SCHEMA rental;

-- Lookup for payments.status_code, from the payment system's legacy codes.
CREATE TABLE rental.payment_statuses (
    status_code smallint NOT NULL,
    status_name text NOT NULL,
    description text NOT NULL,
    is_settled  boolean NOT NULL
);

-- What one unit of a currency was worth in US dollars, by month.
CREATE TABLE rental.fx_rates (
    rate_month   date NOT NULL,
    currency     char(3) NOT NULL,
    usd_per_unit numeric(12, 6) NOT NULL
);

CREATE TABLE rental.tenants (
    tenant_id     integer NOT NULL,
    tenant_name   text NOT NULL,
    country_code  char(2) NOT NULL,
    currency      char(3) NOT NULL,
    timezone      text NOT NULL,
    plan          text NOT NULL,
    status        text NOT NULL,
    onboarded_on  date NOT NULL,
    offboarded_on date,
    is_demo       boolean NOT NULL DEFAULT false,
    created_at    timestamptz NOT NULL,
    updated_at    timestamptz NOT NULL
);

CREATE TABLE rental.branches (
    branch_id   integer NOT NULL,
    tenant_id   integer NOT NULL,
    branch_code text NOT NULL,          -- unique only within a tenant
    branch_name text NOT NULL,
    city        text NOT NULL,
    branch_type text NOT NULL,
    opened_on   date NOT NULL,
    created_at  timestamptz NOT NULL,
    updated_at  timestamptz NOT NULL
);

-- Prices by vehicle class. A new version starts each January and June; valid_to is NULL on the current one.
CREATE TABLE rental.rate_plans (
    rate_plan_id      uuid NOT NULL,
    tenant_id         integer NOT NULL,
    vehicle_class     text NOT NULL,
    plan_name         text NOT NULL,
    daily_rate_cents  integer NOT NULL,
    weekly_rate_cents integer NOT NULL,
    valid_from        date NOT NULL,
    valid_to          date,
    created_at        timestamptz NOT NULL,
    updated_at        timestamptz NOT NULL
);

CREATE TABLE rental.vehicles (
    vehicle_id       integer NOT NULL,
    tenant_id        integer NOT NULL,
    home_branch_id   integer NOT NULL,
    fleet_number     text NOT NULL,     -- unique only within a tenant
    plate            text NOT NULL,
    vin              text NOT NULL,
    make             text NOT NULL,
    model            text NOT NULL,
    model_year       integer NOT NULL,
    vehicle_class    text NOT NULL,
    fuel_type        text NOT NULL,
    daily_rate_cents integer NOT NULL,  -- the list price when it was bought, never updated
    acquired_on      date NOT NULL,
    retired_on       date,
    status           text NOT NULL,
    created_at       timestamptz NOT NULL,
    updated_at       timestamptz NOT NULL
);

CREATE TABLE rental.customers (
    customer_id      integer NOT NULL,
    tenant_id        integer NOT NULL,
    full_name        text NOT NULL,
    email            text NOT NULL,
    phone            text NOT NULL,
    country_code     char(2) NOT NULL,
    date_of_birth    date,
    is_corporate     boolean NOT NULL,
    company_name     text,
    loyalty_tier     text NOT NULL,
    marketing_opt_in boolean NOT NULL,
    created_on       date NOT NULL,
    created_at       timestamptz NOT NULL,
    updated_at       timestamptz NOT NULL
);

-- One row per revision: a change to a reservation adds a row with the next revision.
CREATE TABLE rental.reservations (
    reservation_id     uuid NOT NULL,
    revision           smallint NOT NULL,
    is_current         boolean NOT NULL,
    tenant_id          integer NOT NULL,
    confirmation_code  text NOT NULL,
    customer_id        integer NOT NULL,
    vehicle_class      text NOT NULL,
    rate_plan_id       uuid NOT NULL,
    pickup_branch_id   integer NOT NULL,
    return_branch_id   integer NOT NULL,
    pickup_at          timestamptz NOT NULL,
    return_at          timestamptz NOT NULL,
    booking_channel    text NOT NULL,
    status             text NOT NULL,
    quoted_total_cents bigint NOT NULL,
    cancelled_at       timestamptz,
    created_at         timestamptz NOT NULL,
    updated_at         timestamptz NOT NULL
);

CREATE TABLE rental.rental_agreements (
    agreement_id     bigint NOT NULL,
    tenant_id        integer NOT NULL,
    agreement_number text NOT NULL,
    reservation_id   uuid,              -- NULL for walk-ins
    vehicle_id       integer NOT NULL,
    customer_id      integer NOT NULL,
    rate_plan_id     uuid NOT NULL,
    pickup_branch_id integer NOT NULL,
    return_branch_id integer NOT NULL,
    booked_at        timestamptz NOT NULL,
    start_ts         timestamptz NOT NULL,
    planned_end_ts   timestamptz NOT NULL,
    returned_ts      timestamptz,
    status           text NOT NULL,
    daily_rate_cents integer NOT NULL,
    odometer_out_km  integer,
    odometer_in_km   integer,
    booking_channel  text NOT NULL,
    source_system    text NOT NULL,
    deleted_at       timestamptz,
    created_at       timestamptz NOT NULL,
    updated_at       timestamptz NOT NULL
);

CREATE TABLE rental.invoices (
    invoice_id            bigint NOT NULL,
    tenant_id             integer NOT NULL,
    agreement_id          bigint NOT NULL,
    invoice_number        text NOT NULL,
    invoice_type          text NOT NULL,      -- invoice or credit_note
    credits_invoice_id    bigint,
    supersedes_invoice_id bigint,             -- set on a corrected invoice; the one it replaces is superseded
    issued_on             date NOT NULL,
    due_on                date NOT NULL,
    paid_on               date,
    status                text NOT NULL,
    currency              char(3) NOT NULL,
    subtotal_cents        bigint NOT NULL,    -- negative on a credit note
    tax_cents             bigint NOT NULL,
    total_cents           bigint NOT NULL,
    created_at            timestamptz NOT NULL,
    updated_at            timestamptz NOT NULL
);

CREATE TABLE rental.invoice_lines (
    invoice_line_id bigint NOT NULL,
    invoice_id      bigint NOT NULL,
    line_type       text NOT NULL,
    description     text NOT NULL,
    quantity        integer NOT NULL,
    unit_cents      bigint NOT NULL,
    amount_cents    bigint NOT NULL
);

-- Card payments arrive in real time; bank transfers are imported from statements days later.
CREATE TABLE rental.payments (
    payment_id         uuid NOT NULL,
    tenant_id          integer NOT NULL,
    invoice_id         bigint,              -- NULL on a deposit hold
    agreement_id       bigint NOT NULL,
    payment_type       text NOT NULL,
    payment_method     text NOT NULL,
    status_code        smallint NOT NULL,
    amount_cents       bigint NOT NULL,
    currency           char(3) NOT NULL,
    provider           text,
    provider_reference text,
    attempted_at       timestamptz NOT NULL,
    settled_at         timestamptz,
    created_at         timestamptz NOT NULL,
    updated_at         timestamptz NOT NULL
);

CREATE TABLE rental.vehicle_damages (
    damage_id                 bigint NOT NULL,
    tenant_id                 integer NOT NULL,
    vehicle_id                integer NOT NULL,
    agreement_id              bigint,        -- NULL when found between rentals
    reported_on               date NOT NULL,
    damage_type               text NOT NULL,
    location_on_vehicle       text NOT NULL,
    severity                  text NOT NULL,
    status                    text NOT NULL,
    estimated_cost_cents      bigint NOT NULL,
    final_cost_cents          bigint,        -- NULL until repaired
    repaired_on               date,
    charged_to_customer       boolean NOT NULL,
    insurance_claimed         boolean NOT NULL,
    insurance_recovered_cents bigint NOT NULL DEFAULT 0,
    notes                     text,
    created_at                timestamptz NOT NULL,
    updated_at                timestamptz NOT NULL
);

CREATE TABLE rental.maintenance_events (
    maintenance_id uuid NOT NULL,
    tenant_id      integer NOT NULL,
    vehicle_id     integer NOT NULL,
    branch_id      integer NOT NULL,
    damage_id      bigint,                  -- set when the job is a damage repair
    event_type     text NOT NULL,
    status         text NOT NULL,
    scheduled_for  date NOT NULL,
    started_on     date,
    completed_on   date,
    odometer_km    integer NOT NULL,
    vendor_name    text NOT NULL,
    cost_cents     bigint,                  -- NULL until completed
    created_at     timestamptz NOT NULL,
    updated_at     timestamptz NOT NULL
);
