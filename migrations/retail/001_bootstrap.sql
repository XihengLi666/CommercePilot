CREATE EXTENSION IF NOT EXISTS vector WITH SCHEMA public;
REVOKE CREATE ON SCHEMA public FROM PUBLIC;

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'commercepilot_retail_app') THEN
        CREATE ROLE commercepilot_retail_app LOGIN NOINHERIT;
    END IF;
END
$$;

CREATE SCHEMA IF NOT EXISTS business;
CREATE SCHEMA IF NOT EXISTS app;
CREATE SCHEMA IF NOT EXISTS observability;
CREATE SCHEMA IF NOT EXISTS evaluation;
REVOKE ALL ON SCHEMA business, app, observability, evaluation FROM PUBLIC;

CREATE TABLE IF NOT EXISTS business.business_snapshots (
    snapshot_id text PRIMARY KEY,
    as_of date NOT NULL,
    fixture_version text NOT NULL,
    component_versions jsonb NOT NULL,
    seed integer NOT NULL,
    checksum text NOT NULL,
    synthetic boolean NOT NULL CHECK (synthetic)
);

CREATE TABLE IF NOT EXISTS business.products (
    snapshot_id text REFERENCES business.business_snapshots,
    sku text,
    category text NOT NULL CHECK (category IN ('laptop', 'monitor', 'phone', 'keyboard')),
    title text NOT NULL,
    model_spec jsonb NOT NULL,
    list_price_cents integer NOT NULL CHECK (list_price_cents > 0),
    unit_cost_cents integer NOT NULL CHECK (unit_cost_cents >= 0),
    active boolean NOT NULL,
    version integer NOT NULL,
    PRIMARY KEY (snapshot_id, sku)
);

CREATE TABLE IF NOT EXISTS business.inventory_snapshots (
    snapshot_id text,
    sku text,
    snapshot_at date,
    available_qty integer NOT NULL CHECK (available_qty >= 0),
    safety_qty integer NOT NULL CHECK (safety_qty BETWEEN 0 AND available_qty),
    version integer NOT NULL,
    PRIMARY KEY (snapshot_id, sku, snapshot_at),
    FOREIGN KEY (snapshot_id, sku) REFERENCES business.products
);

CREATE TABLE IF NOT EXISTS business.orders (
    snapshot_id text REFERENCES business.business_snapshots,
    order_id text,
    order_date date NOT NULL,
    completed_at timestamptz,
    status text NOT NULL CHECK (status IN ('completed', 'cancelled', 'pending')),
    channel text NOT NULL,
    session_id text NOT NULL,
    PRIMARY KEY (snapshot_id, order_id),
    UNIQUE (snapshot_id, session_id),
    CHECK ((status = 'completed') = (completed_at IS NOT NULL))
);

CREATE TABLE IF NOT EXISTS business.order_items (
    snapshot_id text,
    order_id text,
    line_id integer,
    sku text NOT NULL,
    quantity integer NOT NULL CHECK (quantity > 0),
    paid_unit_cents integer NOT NULL CHECK (paid_unit_cents > 0),
    cost_unit_cents integer NOT NULL CHECK (cost_unit_cents >= 0),
    PRIMARY KEY (snapshot_id, order_id, line_id),
    FOREIGN KEY (snapshot_id, order_id) REFERENCES business.orders,
    FOREIGN KEY (snapshot_id, sku) REFERENCES business.products
);

CREATE TABLE IF NOT EXISTS business.traffic_daily (
    snapshot_id text,
    date date,
    sku text,
    channel text,
    sessions integer NOT NULL CHECK (sessions >= 0),
    impressions integer NOT NULL CHECK (impressions >= sessions),
    clicks integer NOT NULL CHECK (clicks BETWEEN 0 AND impressions),
    cart_sessions integer NOT NULL CHECK (cart_sessions BETWEEN 0 AND sessions),
    order_sessions integer NOT NULL CHECK (order_sessions BETWEEN 0 AND cart_sessions),
    PRIMARY KEY (snapshot_id, date, sku, channel),
    FOREIGN KEY (snapshot_id, sku) REFERENCES business.products
);

CREATE TABLE IF NOT EXISTS business.promotion_history (
    snapshot_id text,
    campaign_id text,
    sku text,
    start_at date NOT NULL,
    end_at date NOT NULL CHECK (end_at > start_at),
    discount_cents integer NOT NULL CHECK (discount_cents > 0),
    cap_qty integer NOT NULL CHECK (cap_qty > 0),
    redeemed_qty integer NOT NULL CHECK (redeemed_qty BETWEEN 0 AND cap_qty),
    observed_sales integer NOT NULL CHECK (observed_sales >= redeemed_qty),
    note text NOT NULL,
    PRIMARY KEY (snapshot_id, campaign_id, sku),
    FOREIGN KEY (snapshot_id, sku) REFERENCES business.products
);

CREATE TABLE IF NOT EXISTS business.purchase_orders (
    snapshot_id text,
    po_id text,
    sku text NOT NULL,
    expected_arrival date NOT NULL,
    qty integer NOT NULL CHECK (qty > 0),
    status text NOT NULL CHECK (status IN ('planned', 'confirmed')),
    observed_at date NOT NULL,
    version integer NOT NULL,
    PRIMARY KEY (snapshot_id, po_id),
    FOREIGN KEY (snapshot_id, sku) REFERENCES business.products
);

CREATE TABLE IF NOT EXISTS business.competitor_prices (
    snapshot_id text,
    competitor_id text,
    matched_sku text,
    spec_match boolean NOT NULL,
    observed_at date,
    price_cents integer NOT NULL CHECK (price_cents > 0),
    currency text NOT NULL CHECK (currency = 'CNY'),
    source_id text NOT NULL,
    PRIMARY KEY (snapshot_id, competitor_id, matched_sku, observed_at),
    FOREIGN KEY (snapshot_id, matched_sku) REFERENCES business.products
);

CREATE TABLE IF NOT EXISTS business.policy_rules (
    snapshot_id text REFERENCES business.business_snapshots,
    policy_id text,
    version integer,
    valid_from date NOT NULL,
    valid_to date,
    sku_min_margin_bps integer NOT NULL CHECK (sku_min_margin_bps BETWEEN 0 AND 10000),
    prohibited_skus text[] NOT NULL,
    max_campaign_days integer NOT NULL CHECK (max_campaign_days > 0),
    PRIMARY KEY (snapshot_id, policy_id, version)
);

CREATE TABLE IF NOT EXISTS business.knowledge_documents (
    snapshot_id text REFERENCES business.business_snapshots,
    doc_id text,
    version integer,
    domain text NOT NULL,
    title text NOT NULL,
    body text NOT NULL,
    effective_at date NOT NULL,
    checksum text NOT NULL,
    source_uri text NOT NULL,
    PRIMARY KEY (snapshot_id, doc_id, version)
);

CREATE TABLE IF NOT EXISTS business.demand_model_configs (
    snapshot_id text REFERENCES business.business_snapshots,
    version integer,
    category text,
    seasonal_factor_bps integer NOT NULL CHECK (seasonal_factor_bps > 0),
    elasticity_assumption_bps integer NOT NULL CHECK (elasticity_assumption_bps >= 0),
    scenario_multipliers jsonb NOT NULL,
    checksum text NOT NULL,
    PRIMARY KEY (snapshot_id, version, category)
);

CREATE TABLE IF NOT EXISTS observability.runs (
    run_id uuid PRIMARY KEY,
    component text NOT NULL,
    started_at timestamptz NOT NULL,
    ended_at timestamptz NOT NULL,
    status text NOT NULL,
    snapshot_id text NOT NULL,
    fixture_version text NOT NULL
);

CREATE TABLE IF NOT EXISTS observability.run_events (
    event_id uuid PRIMARY KEY,
    run_id uuid NOT NULL REFERENCES observability.runs,
    event_type text NOT NULL,
    recorded_at timestamptz NOT NULL,
    payload jsonb NOT NULL
);

GRANT USAGE ON SCHEMA business, observability TO commercepilot_retail_app;
GRANT SELECT ON ALL TABLES IN SCHEMA business TO commercepilot_retail_app;
GRANT INSERT ON observability.runs, observability.run_events TO commercepilot_retail_app;
ALTER ROLE commercepilot_retail_app SET statement_timeout = '5s';
