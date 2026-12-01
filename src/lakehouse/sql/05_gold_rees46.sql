CREATE NAMESPACE IF NOT EXISTS cdp.gold;

-- One row per UTC day for the published REES46 batch.
CREATE TABLE IF NOT EXISTS cdp.gold.rees46_daily_activity (
    event_date         DATE   NOT NULL,
    event_count        BIGINT NOT NULL,
    view_count         BIGINT NOT NULL,
    cart_count         BIGINT NOT NULL,
    purchase_count     BIGINT NOT NULL,
    other_event_count  BIGINT NOT NULL,
    user_count         BIGINT NOT NULL,
    session_count      BIGINT NOT NULL,
    source_batch_id    STRING NOT NULL,
    silver_snapshot_id BIGINT NOT NULL
)
USING iceberg
TBLPROPERTIES (
    'format-version' = '2',
    'write.parquet.compression-codec' = 'zstd'
);
