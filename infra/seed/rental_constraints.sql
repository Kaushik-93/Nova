-- Applied after the rows are loaded: building keys and indexes once is much faster than
-- maintaining them row by row, and validating foreign keys in bulk is faster than checking each.

ALTER TABLE rental.payment_statuses ADD PRIMARY KEY (status_code);
ALTER TABLE rental.fx_rates ADD PRIMARY KEY (rate_month, currency);
ALTER TABLE rental.tenants ADD PRIMARY KEY (tenant_id), ADD UNIQUE (tenant_name);
ALTER TABLE rental.branches ADD PRIMARY KEY (branch_id);
ALTER TABLE rental.rate_plans ADD PRIMARY KEY (rate_plan_id);
ALTER TABLE rental.vehicles ADD PRIMARY KEY (vehicle_id), ADD UNIQUE (plate);
ALTER TABLE rental.customers ADD PRIMARY KEY (customer_id);
ALTER TABLE rental.reservations ADD PRIMARY KEY (reservation_id, revision);
ALTER TABLE rental.rental_agreements ADD PRIMARY KEY (agreement_id), ADD UNIQUE (agreement_number);
ALTER TABLE rental.invoices ADD PRIMARY KEY (invoice_id), ADD UNIQUE (invoice_number);
ALTER TABLE rental.invoice_lines ADD PRIMARY KEY (invoice_line_id);
ALTER TABLE rental.payments ADD PRIMARY KEY (payment_id);
ALTER TABLE rental.vehicle_damages ADD PRIMARY KEY (damage_id);
ALTER TABLE rental.maintenance_events ADD PRIMARY KEY (maintenance_id);

-- Deliberately undeclared, as in many real schemas: invoice_lines.invoice_id, payments.invoice_id,
-- payments.status_code, vehicle_damages.agreement_id, maintenance_events.damage_id and the
-- invoices' credits_ and supersedes_ links. rental_agreements.reservation_id can't be declared:
-- reservation_id repeats, once per revision.
ALTER TABLE rental.branches ADD FOREIGN KEY (tenant_id) REFERENCES rental.tenants;
ALTER TABLE rental.rate_plans ADD FOREIGN KEY (tenant_id) REFERENCES rental.tenants;
ALTER TABLE rental.vehicles
    ADD FOREIGN KEY (tenant_id) REFERENCES rental.tenants,
    ADD FOREIGN KEY (home_branch_id) REFERENCES rental.branches;
ALTER TABLE rental.customers ADD FOREIGN KEY (tenant_id) REFERENCES rental.tenants;
ALTER TABLE rental.reservations
    ADD FOREIGN KEY (tenant_id) REFERENCES rental.tenants,
    ADD FOREIGN KEY (customer_id) REFERENCES rental.customers,
    ADD FOREIGN KEY (rate_plan_id) REFERENCES rental.rate_plans,
    ADD FOREIGN KEY (pickup_branch_id) REFERENCES rental.branches,
    ADD FOREIGN KEY (return_branch_id) REFERENCES rental.branches;
ALTER TABLE rental.rental_agreements
    ADD FOREIGN KEY (tenant_id) REFERENCES rental.tenants,
    ADD FOREIGN KEY (vehicle_id) REFERENCES rental.vehicles,
    ADD FOREIGN KEY (customer_id) REFERENCES rental.customers,
    ADD FOREIGN KEY (rate_plan_id) REFERENCES rental.rate_plans,
    ADD FOREIGN KEY (pickup_branch_id) REFERENCES rental.branches,
    ADD FOREIGN KEY (return_branch_id) REFERENCES rental.branches;
ALTER TABLE rental.invoices
    ADD FOREIGN KEY (tenant_id) REFERENCES rental.tenants,
    ADD FOREIGN KEY (agreement_id) REFERENCES rental.rental_agreements;
ALTER TABLE rental.payments
    ADD FOREIGN KEY (tenant_id) REFERENCES rental.tenants,
    ADD FOREIGN KEY (agreement_id) REFERENCES rental.rental_agreements;
ALTER TABLE rental.vehicle_damages
    ADD FOREIGN KEY (tenant_id) REFERENCES rental.tenants,
    ADD FOREIGN KEY (vehicle_id) REFERENCES rental.vehicles;
ALTER TABLE rental.maintenance_events
    ADD FOREIGN KEY (tenant_id) REFERENCES rental.tenants,
    ADD FOREIGN KEY (vehicle_id) REFERENCES rental.vehicles,
    ADD FOREIGN KEY (branch_id) REFERENCES rental.branches;

CREATE INDEX vehicles_tenant_idx ON rental.vehicles (tenant_id);
CREATE INDEX customers_tenant_idx ON rental.customers (tenant_id);
CREATE INDEX reservations_tenant_idx ON rental.reservations (tenant_id, pickup_at);
CREATE INDEX agreements_tenant_idx ON rental.rental_agreements (tenant_id, start_ts);
CREATE INDEX agreements_vehicle_idx ON rental.rental_agreements (vehicle_id);
CREATE INDEX agreements_reservation_idx ON rental.rental_agreements (reservation_id);
CREATE INDEX invoices_tenant_idx ON rental.invoices (tenant_id, issued_on);
CREATE INDEX invoices_agreement_idx ON rental.invoices (agreement_id);
CREATE INDEX invoice_lines_invoice_idx ON rental.invoice_lines (invoice_id);
CREATE INDEX payments_tenant_idx ON rental.payments (tenant_id, attempted_at);
CREATE INDEX payments_invoice_idx ON rental.payments (invoice_id);
CREATE INDEX damages_tenant_idx ON rental.vehicle_damages (tenant_id, reported_on);
CREATE INDEX damages_vehicle_idx ON rental.vehicle_damages (vehicle_id);
CREATE INDEX maintenance_vehicle_idx ON rental.maintenance_events (vehicle_id);

COMMENT ON TABLE rental.tenants IS 'Rental companies on the platform.';
COMMENT ON TABLE rental.invoices IS 'One rental can have several invoices, and credit notes are negative.';
COMMENT ON COLUMN rental.invoices.total_cents IS 'In the invoice currency, including tax.';
COMMENT ON TABLE rental.payments IS 'Imported from the card processors and bank statements.';
COMMENT ON COLUMN rental.payments.status_code IS 'See payment_statuses.';
COMMENT ON TABLE rental.reservations IS 'Bookings, one row per revision.';
COMMENT ON COLUMN rental.rental_agreements.source_system IS 'legacy_import for rentals migrated from the old system in April 2023.';
COMMENT ON COLUMN rental.vehicle_damages.estimated_cost_cents IS 'Assessor estimate. final_cost_cents replaces it once repaired.';
