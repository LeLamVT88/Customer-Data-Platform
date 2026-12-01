-- ---------------------------------------------------------------------------
-- Silver layer: cleaned, standardised and quarantined.
--
-- Rules (docs/lakehouse-contract.md section 5):
--   * One Silver table per source. Silver is still source-scoped; only the
--     Gold layer merges sources.
--   * UTC everywhere. event_date = date(event_time).
--   * Money is DECIMAL(18,2), parsed with try_cast. A malformed value
--     becomes NULL plus a quality flag, never an aborted batch.
--   * A row that cannot be trusted goes to cdp.silver.quarantine together
--     with the reason and the original payload (P4).
--   * The dedup key of the source is preserved, so Silver can be rebuilt
--     from Bronze at any time.
-- ---------------------------------------------------------------------------

-- ── REES46, standardised ────────────────────────────────────────────────────
-- currency stays NULL: REES46 carries no currency (P6).
CREATE TABLE IF NOT EXISTS cdp.silver.rees46_events (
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
    event_date        DATE      NOT NULL,

    -- Quality assessment of this row.
    quality_flags     ARRAY<STRING> NOT NULL,
    quality_score     INT         NOT NULL,

    -- Provenance, carried over from Bronze unchanged.
    source_system         STRING    NOT NULL,
    source_file           STRING    NOT NULL,
    source_file_checksum  STRING    NOT NULL,
    source_row_number     BIGINT    NOT NULL,
    ingestion_time        TIMESTAMP NOT NULL,
    batch_id              STRING    NOT NULL
)
USING iceberg
PARTITIONED BY (days(event_date))
TBLPROPERTIES (
    'format-version' = '2',
    'write.parquet.compression-codec' = 'zstd'
);

-- ── Website web events, standardised ────────────────────────────────────────
-- The nested JSON is parsed here, not in Bronze. Bronze keeps it verbatim;
-- Silver exposes typed columns so Gold does not have to parse JSON.
--
-- identity_status is the core identity rule (contract section 6):
--   anonymous    - no customer_id, not a customer
--   authenticated- customer_id present and backed by identity_links
--   unlinked     - customer_id present but no evidence of the link
CREATE TABLE IF NOT EXISTS cdp.silver.web_events (
    event_id           STRING,
    event_name         STRING,
    event_version      STRING,
    event_schema       STRING,

    event_time         TIMESTAMP,
    client_event_time  TIMESTAMP,
    event_date         DATE      NOT NULL,

    app_id             STRING,
    platform           STRING,
    tracker_name       STRING,
    tracker_version    STRING,

    url                STRING,
    page_title         STRING,
    referrer           STRING,
    user_agent         STRING,
    ip_address         STRING,

    -- Identity.
    user_id            STRING,
    anonymous_id       STRING,
    customer_id        STRING,
    session_id         STRING,
    run_id             STRING,
    persona            STRING,
    identity_status    STRING    NOT NULL,

    device_type        STRING,
    os_name            STRING,
    os_family          STRING,
    browser_name       STRING,
    browser_family     STRING,
    browser_version    STRING,

    -- Typed payload columns. Every one of them is nullable: an event type
    -- only carries the fields its own Iglu schema defines.
    product_id         STRING,
    category_id        STRING,
    quantity           INT,
    price              DECIMAL(18, 2),
    total_price        DECIMAL(18, 2),
    currency           STRING,
    order_id           STRING,
    cart_id            STRING,
    search_query       STRING,
    search_results_count INT,
    scroll_depth_percent INT,
    path               STRING,

    -- The original payloads, kept so nothing is lost (P3).
    payload            STRING,
    contexts           STRING,

    -- Quality assessment of this row.
    quality_flags      ARRAY<STRING> NOT NULL,
    quality_score      INT         NOT NULL,

    -- Provenance.
    kafka_topic        STRING    NOT NULL,
    kafka_partition    INT       NOT NULL,
    kafka_offset       BIGINT    NOT NULL,
    source_system      STRING    NOT NULL,
    ingestion_time     TIMESTAMP NOT NULL,
    batch_id           STRING    NOT NULL
)
USING iceberg
PARTITIONED BY (days(event_date))
TBLPROPERTIES (
    'format-version' = '2',
    'write.parquet.compression-codec' = 'zstd'
);

-- ── Unified quarantine for all three sources ───────────────────────────────
-- One table, so the failure backlog of every source is reviewed in one
-- place. The reason and the detail are mandatory (P4).
CREATE TABLE IF NOT EXISTS cdp.silver.quarantine (
    source_system      STRING    NOT NULL,
    quarantine_reason  STRING    NOT NULL,
    failure_detail     STRING,
    error_stage        STRING    NOT NULL,

    -- The offending data, exactly as it arrived.
    raw_payload        STRING,

    -- Location of the offending row: Kafka coordinates for the streaming
    -- sources, file coordinates for the batch source.
    kafka_topic        STRING,
    kafka_partition    INT,
    kafka_offset       BIGINT,
    source_file        STRING,
    source_row_number  BIGINT,

    event_date         DATE      NOT NULL,
    ingestion_time     TIMESTAMP NOT NULL,
    batch_id           STRING    NOT NULL
)
USING iceberg
PARTITIONED BY (days(event_date))
TBLPROPERTIES (
    'format-version' = '2',
    'write.parquet.compression-codec' = 'zstd'
);
