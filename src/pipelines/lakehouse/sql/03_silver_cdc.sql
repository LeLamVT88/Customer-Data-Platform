-- ---------------------------------------------------------------------------
-- Silver layer for the business CDC stream.
--
-- The Bronze CDC table is an append-only log of changes. Silver turns that
-- log into the CURRENT state of every business record by replaying the
-- changes in order (contract section 5.3).
--
-- Replay order:
--   1. source_table
--   2. primary key
--   3. change_ts
--   4. kafka_offset
--
-- Step 4 is not optional. Two changes can share the same change_ts, and the
-- only way to break the tie deterministically is the Kafka offset, which is
-- monotonic within a partition. That is why Bronze keeps both.
--
-- A delete never removes a row physically: it sets is_deleted = true. The
-- row is hidden from Gold, not erased.
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS cdp.silver.business_cdc (
    source_table     STRING    NOT NULL,
    primary_key      MAP<STRING, STRING> NOT NULL,
    primary_key_id   STRING    NOT NULL,

    -- The current state of the record, flattened from the last image.
    customer_id      STRING,
    email            STRING,
    name             STRING,
    anonymous_id     STRING,
    session_id       STRING,
    link_id          STRING,
    evidence         STRING,
    run_id           STRING,
    product_id       STRING,
    category_id      STRING,
    brand            STRING,
    price            DECIMAL(18, 2),
    currency         STRING,
    order_id         STRING,
    status           STRING,
    total_price      DECIMAL(18, 2),
    item_count       INT,
    created_at       TIMESTAMP,
    paid_at          TIMESTAMP,
    cancelled_at     TIMESTAMP,
    refunded_at      TIMESTAMP,

    -- The change that produced this state.
    op               STRING    NOT NULL,
    op_category      STRING    NOT NULL,
    last_change_ts   TIMESTAMP,
    last_change_lsn  BIGINT,
    last_kafka_topic STRING,
    last_kafka_offset BIGINT,
    change_count     INT       NOT NULL,

    -- A deleted record stays in the table but is hidden from Gold.
    is_deleted       BOOLEAN   NOT NULL,

    quality_flags    ARRAY<STRING> NOT NULL,
    quality_score    INT         NOT NULL,

    event_date       DATE      NOT NULL,
    source_system    STRING    NOT NULL,
    ingestion_time   TIMESTAMP NOT NULL,
    batch_id         STRING    NOT NULL
)
USING iceberg
PARTITIONED BY (days(event_date))
TBLPROPERTIES (
    'format-version' = '2',
    'write.parquet.compression-codec' = 'zstd'
);
