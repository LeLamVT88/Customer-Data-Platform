-- ---------------------------------------------------------------------------
-- Bronze layer: raw, append-only, no interpretation.
--
-- Rules (docs/lakehouse-contract.md):
--   * One table per source. No unions, no cross-source columns.
--   * Every row carries the provenance columns that make it replayable.
--   * Partitioned by event_date so a day can be rewritten in isolation.
--   * format-version 2 gives row-level deletes and schema evolution.
--
-- Verified against the running stack: every type below is accepted by
-- Spark 3.5.8 + Iceberg 1.11 and every column is produced by
-- src/lakehouse/website/bronze/snowplow_tsv.py or ingest_rees46.py.
-- ---------------------------------------------------------------------------

CREATE NAMESPACE IF NOT EXISTS cdp.bronze;
CREATE NAMESPACE IF NOT EXISTS cdp.silver;
CREATE NAMESPACE IF NOT EXISTS cdp.gold;

-- ── REES46 e-commerce history ───────────────────────────────────────────────
-- Source: monthly CSV dumps, one file per month. 42.4M rows, 5.6 GB.
-- currency is always NULL: the source carries no currency information.
CREATE TABLE IF NOT EXISTS cdp.bronze.rees46_events (
    -- Business columns, kept close to the source shape.
    event_time        TIMESTAMP,
    event_type        STRING    NOT NULL,
    product_id        STRING,
    category_id       STRING,
    category_code     STRING,
    brand             STRING,
    price_raw         STRING,
    price             DECIMAL(18, 2),
    currency          STRING,
    user_id           STRING,
    user_session      STRING,

    -- Derived partition column.
    event_date        DATE      NOT NULL,

    -- Provenance: makes the row traceable and the batch replayable.
    source_system         STRING    NOT NULL,
    source_file           STRING    NOT NULL,
    source_file_checksum  STRING    NOT NULL,
    source_row_number     BIGINT    NOT NULL,
    ingested_at           TIMESTAMP NOT NULL,
    batch_id              STRING    NOT NULL
)
USING iceberg
PARTITIONED BY (days(event_date))
TBLPROPERTIES (
    'format-version' = '2',
    'write.parquet.compression-codec' = 'zstd',
    -- The whole month lands in a single partition, so the default hash
    -- distribution would give one task all 42 million rows and write one
    -- enormous file. The 'none' mode lets the ingestion job spread the rows
    -- over several tasks, each writing its own file into the same partition.
    'write.distribution-mode' = 'none'
);

-- ── Website web events (Snowplow, Kafka topic cdp.web.good) ─────────────────
-- Source row format: Snowplow enriched TSV, 131 positional columns.
-- Dedup key: (kafka_topic, kafka_partition, kafka_offset).
--
-- payload and contexts hold the nested JSON verbatim. Spark 3.5 has no
-- VARIANT type, so they stay STRING and are parsed in the Silver layer.
CREATE TABLE IF NOT EXISTS cdp.bronze.web_events (
    event_id           STRING,
    event_name         STRING,
    event_version      STRING,
    event_format       STRING,
    event_vendor       STRING,
    event_schema       STRING,

    -- collector_tstamp is the server receipt time and is the reliable one.
    -- client_event_time mirrors the browser clock and can drift.
    event_time         TIMESTAMP,
    client_event_time  TIMESTAMP,
    etl_tstamp         TIMESTAMP,

    app_id             STRING,
    platform           STRING,
    tracker_name       STRING,
    tracker_version    STRING,

    url                STRING,
    page_title         STRING,
    referrer           STRING,
    user_agent         STRING,
    ip_address         STRING,

    -- user_id is the atomic Snowplow id. It is NOT proof of an
    -- authenticated customer; see contract section 6.
    user_id            STRING,
    anonymous_id       STRING,
    customer_id        STRING,
    run_id             STRING,
    persona            STRING,
    session_id         STRING,
    domain_sessionid   STRING,

    device_type        STRING,
    os_name            STRING,
    os_family          STRING,
    browser_name       STRING,
    browser_family     STRING,
    browser_version    STRING,

    -- Nested JSON, kept verbatim (contract P3).
    payload            STRING,
    contexts           STRING,

    -- The complete original TSV row. Kept so a row can be re-parsed with a
    -- different parser without going back to Kafka (contract P3).
    raw_tsv            STRING,

    -- Derived partition column.
    event_date         DATE      NOT NULL,

    -- Kafka provenance.
    kafka_topic        STRING    NOT NULL,
    kafka_partition    INT       NOT NULL,
    kafka_offset       BIGINT    NOT NULL,
    kafka_timestamp    TIMESTAMP,

    source_system      STRING    NOT NULL,
    ingested_at        TIMESTAMP NOT NULL,
    batch_id           STRING    NOT NULL
)
USING iceberg
PARTITIONED BY (days(event_date))
TBLPROPERTIES (
    'format-version' = '2',
    'write.parquet.compression-codec' = 'zstd'
);

-- ── Website web events rejected by Enrich ───────────────────────────────────
-- Source: Kafka topics cdp.web.bad / cdp.web.failed / cdp.web.collector_bad.
-- Kept separately so the failure reason survives (contract P4).
CREATE TABLE IF NOT EXISTS cdp.bronze.web_events_failed (
    event_date       DATE      NOT NULL,
    event_id         STRING,
    event_name       STRING,
    event_time       TIMESTAMP,
    payload_raw      STRING,
    contexts_raw     STRING,
    failure_stage    STRING,
    quarantine_reason STRING,
    failure_detail  STRING,

    kafka_topic      STRING    NOT NULL,
    kafka_partition  INT       NOT NULL,
    kafka_offset     BIGINT    NOT NULL,
    kafka_timestamp  TIMESTAMP,

    source_system    STRING    NOT NULL,
    ingested_at      TIMESTAMP NOT NULL,
    batch_id         STRING    NOT NULL
)
USING iceberg
PARTITIONED BY (days(event_date))
TBLPROPERTIES (
    'format-version' = '2',
    'write.parquet.compression-codec' = 'zstd'
);

-- ── PostgreSQL business CDC (Debezium, Kafka topic cdp.business.public.*) ──
-- Dedup key: (kafka_topic, kafka_partition, kafka_offset).
-- Rows are never deleted physically; a delete is op = 'd' with a null image.
CREATE TABLE IF NOT EXISTS cdp.bronze.business_cdc (
    source_table     STRING    NOT NULL,
    op              STRING    NOT NULL,
    op_category     STRING    NOT NULL,
    primary_key     MAP<STRING, STRING>,
    before_image    STRING,
    after_image     STRING,
    change_ts       TIMESTAMP,
    change_ts_ms    BIGINT,
    source_lsn      BIGINT,
    tx_id           STRING,

    event_date      DATE      NOT NULL,

    kafka_topic     STRING    NOT NULL,
    kafka_partition INT       NOT NULL,
    kafka_offset    BIGINT    NOT NULL,
    kafka_timestamp TIMESTAMP,

    source_system   STRING    NOT NULL,
    ingested_at     TIMESTAMP NOT NULL,
    batch_id        STRING    NOT NULL
)
USING iceberg
PARTITIONED BY (days(event_date))
TBLPROPERTIES (
    'format-version' = '2',
    'write.parquet.compression-codec' = 'zstd'
);
