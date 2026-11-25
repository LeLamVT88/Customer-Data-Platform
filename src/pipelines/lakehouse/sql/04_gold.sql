-- ---------------------------------------------------------------------------
-- Gold layer: data marts that serve analysis and the API.
--
-- Rules (docs/lakehouse-contract.md section 7):
--   * One grain per table, stated in the comment above each table.
--   * Gold merges sources. This is the first layer where that happens.
--   * purchase_observed is behaviour, not revenue. Revenue comes only from
--     the business CDC.
--   * gold.customer_360 contains only customers with an authenticated_login
--     proof. REES46 never reaches this layer (P2).
--   * Deleted CDC records are hidden, never deleted.
-- ---------------------------------------------------------------------------

-- ── Behaviour per user per day ─────────────────────────────────────────────
-- Grain: one identity x one day.
--
-- The identity is the customer_id when the event is authenticated, and the
-- anonymous_id otherwise. Mixing the two in one column would merge
-- different people into one row.
CREATE TABLE IF NOT EXISTS cdp.gold.user_behavior (
    identity_type      STRING    NOT NULL,
    identity_id        STRING    NOT NULL,
    customer_id        STRING,
    anonymous_id       STRING,
    session_count      INT       NOT NULL,
    event_count        INT       NOT NULL,

    page_views         INT       NOT NULL,
    product_views      INT       NOT NULL,
    searches           INT       NOT NULL,
    add_to_cart        INT       NOT NULL,
    remove_from_cart   INT       NOT NULL,
    begin_checkout     INT       NOT NULL,
    purchase_observed  INT       NOT NULL,
    cart_abandoned     INT       NOT NULL,
    wishlist_add       INT       NOT NULL,

    distinct_products  INT       NOT NULL,
    total_search_terms INT       NOT NULL,
    scroll_depth_max   INT       NOT NULL,

    -- The observed price sum. NOT revenue: purchase_observed is a tracker
    -- event, not a business transaction.
    observed_amount    DECIMAL(18, 2),
    currency           STRING,

    behavior_date      DATE      NOT NULL,
    source_system      STRING    NOT NULL,
    ingestion_time     TIMESTAMP NOT NULL,
    batch_id           STRING    NOT NULL
)
USING iceberg
PARTITIONED BY (days(behavior_date))
TBLPROPERTIES (
    'format-version' = '2',
    'write.parquet.compression-codec' = 'zstd'
);

-- ── Session funnel ──────────────────────────────────────────────────────────
-- Grain: one session.
CREATE TABLE IF NOT EXISTS cdp.gold.session_funnel (
    session_id         STRING    NOT NULL,
    customer_id        STRING,
    anonymous_id       STRING,
    identity_status    STRING,
    persona            STRING,
    run_id             STRING,

    session_start      TIMESTAMP,
    session_end        TIMESTAMP,
    duration_seconds   INT,

    has_page_view      BOOLEAN   NOT NULL,
    has_product_view   BOOLEAN   NOT NULL,
    has_search         BOOLEAN   NOT NULL,
    has_add_to_cart    BOOLEAN   NOT NULL,
    has_begin_checkout BOOLEAN   NOT NULL,
    has_purchase       BOOLEAN   NOT NULL,
    has_cart_abandoned BOOLEAN   NOT NULL,
    has_wishlist_add   BOOLEAN   NOT NULL,

    event_count        INT       NOT NULL,
    product_count      INT       NOT NULL,
    search_count       INT       NOT NULL,
    distinct_products  INT       NOT NULL,
    max_scroll_depth   INT,

    session_date       DATE      NOT NULL,
    source_system      STRING    NOT NULL,
    ingestion_time     TIMESTAMP NOT NULL,
    batch_id           STRING    NOT NULL
)
USING iceberg
PARTITIONED BY (days(session_date))
TBLPROPERTIES (
    'format-version' = '2',
    'write.parquet.compression-codec' = 'zstd'
);

-- ── Business transactions ───────────────────────────────────────────────────
-- Grain: one order.
--
-- Source: silver.business_cdc only. A tracker event never produces a row
-- here (P3/P6). The money comes from the business database, which is
-- authoritative.
CREATE TABLE IF NOT EXISTS cdp.gold.transaction (
    order_id         STRING    NOT NULL,
    customer_id      STRING,
    status           STRING,
    total_price      DECIMAL(18, 2),
    currency         STRING,
    item_count       INT,
    created_at       TIMESTAMP,
    paid_at          TIMESTAMP,
    cancelled_at     TIMESTAMP,
    refunded_at      TIMESTAMP,
    created_date     DATE      NOT NULL,

    -- Whether the order was ever paid. Derived from the business status,
    -- never from a tracker event.
    is_paid          BOOLEAN   NOT NULL,
    is_cancelled     BOOLEAN   NOT NULL,
    is_refunded      BOOLEAN   NOT NULL,

    source_system    STRING    NOT NULL,
    ingestion_time   TIMESTAMP NOT NULL,
    batch_id         STRING    NOT NULL
)
USING iceberg
PARTITIONED BY (days(created_date))
TBLPROPERTIES (
    'format-version' = '2',
    'write.parquet.compression-codec' = 'zstd'
);

-- ── Customer 360 ────────────────────────────────────────────────────────────
-- Grain: one customer.
--
-- Built only from customers that have an authenticated_login proof in
-- identity_links. No REES46 row can ever appear here: REES46 has no
-- authentication evidence, so joining it would be identity poisoning (P2).
CREATE TABLE IF NOT EXISTS cdp.gold.customer_360 (
    customer_id        STRING    NOT NULL,
    email              STRING,
    name               STRING,
    registered_at      TIMESTAMP,
    first_event_at     TIMESTAMP,
    last_event_at      TIMESTAMP,
    total_sessions     INT       NOT NULL,
    total_events       INT       NOT NULL,
    total_orders       INT       NOT NULL,
    total_paid_amount  DECIMAL(18, 2),
    currency           STRING,
    last_order_status  STRING,
    identity_source    STRING    NOT NULL,
    ingestion_time     TIMESTAMP NOT NULL,
    batch_id           STRING    NOT NULL
)
USING iceberg
TBLPROPERTIES (
    'format-version' = '2',
    'write.parquet.compression-codec' = 'zstd'
);
