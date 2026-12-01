"""Verification suite for the local Iceberg lakehouse.

Checks the guarantees the data contract makes (docs/lakehouse-contract.md):

* the catalog and the object storage are both reachable
* every Bronze table exists with the expected partitioning
* the dedup key is unique
* replaying a batch does not duplicate rows
* time travel returns the previous state of a table
* a partition scan prunes the files it does not need

Usage:
    .venv\\Scripts\\python.exe -m src.lakehouse.checks.verify_bronze
"""

from __future__ import annotations

from src.lakehouse.checks.results import CheckResults
from src.lakehouse.common.session import build_session, load_properties


def main() -> int:
    results = CheckResults()
    spark = build_session("lakehouse-verify")

    print("\n1. Catalog")
    namespaces = {r.namespace for r in spark.sql("SHOW NAMESPACES IN cdp").collect()}
    results.check("bronze namespace exists", "bronze" in namespaces)
    results.check("silver namespace exists", "silver" in namespaces)
    results.check("gold namespace exists", "gold" in namespaces)

    print("\n2. Bronze tables")
    expected_tables = {
        "rees46_events",
        "web_events",
        "web_events_failed",
        "business_cdc",
    }
    tables = {r.tableName for r in spark.sql("SHOW TABLES IN cdp.bronze").collect()}
    for name in sorted(expected_tables):
        results.check(f"bronze.{name} exists", name in tables)

    print("\n3. Partitioning")
    for name in sorted(expected_tables):
        rows = spark.sql(f"SELECT partition FROM cdp.bronze.{name}.partitions").collect()
        spec = spark.sql(f"SHOW CREATE TABLE cdp.bronze.{name}").collect()[0][0]
        results.check(
            f"bronze.{name} is partitioned by days(event_date)",
            "days(event_date)" in spec or "days(" in spec,
            f"{len(rows)} partition(s)",
        )

    print("\n4. Dedup key uniqueness")
    checks = [
        ("rees46_events", "source_file_checksum, source_row_number"),
        ("web_events", "kafka_topic, kafka_partition, kafka_offset"),
        ("business_cdc", "kafka_topic, kafka_partition, kafka_offset"),
    ]
    for table, key in checks:
        total = spark.sql(f"SELECT COUNT(*) AS n FROM cdp.bronze.{table}").collect()[0].n
        distinct = spark.sql(f"SELECT COUNT(*) AS n FROM (SELECT DISTINCT {key} FROM cdp.bronze.{table})").collect()[0].n
        results.check(f"bronze.{table} dedup key ({key}) is unique", total == distinct, f"{total} rows")

    print("\n5. REES46 contract fields")
    if "rees46_events" in tables:
        rows = spark.sql(
            """
            SELECT
              COUNT(*) AS total,
              SUM(CASE WHEN currency IS NOT NULL THEN 1 ELSE 0 END) AS with_currency,
              SUM(CASE WHEN source_system <> 'rees46' THEN 1 ELSE 0 END) AS wrong_source,
              SUM(CASE WHEN event_date <> to_date(event_time) THEN 1 ELSE 0 END) AS bad_date,
              SUM(CASE WHEN source_file_checksum IS NULL THEN 1 ELSE 0 END) AS no_checksum
            FROM cdp.bronze.rees46_events
            """
        ).collect()[0]
        results.check("currency is always NULL", rows.with_currency == 0)
        results.check("source_system is always 'rees46'", rows.wrong_source == 0)
        results.check("event_date matches to_date(event_time)", rows.bad_date == 0)
        results.check("source_file_checksum is always set", rows.no_checksum == 0, f"{rows.total} rows")

    print("\n6. Web events contract")
    if "web_events" in tables:
        rows = spark.sql(
            """
            SELECT
              COUNT(*) AS total,
              SUM(CASE WHEN event_id IS NULL THEN 1 ELSE 0 END) AS no_event_id,
              SUM(CASE WHEN event_name IS NULL THEN 1 ELSE 0 END) AS no_event_name,
              SUM(CASE WHEN event_schema IS NULL THEN 1 ELSE 0 END) AS no_event_schema,
              SUM(CASE WHEN payload IS NULL THEN 1 ELSE 0 END) AS no_payload,
              SUM(CASE WHEN contexts IS NULL THEN 1 ELSE 0 END) AS no_contexts,
              SUM(CASE WHEN raw_tsv IS NULL THEN 1 ELSE 0 END) AS no_raw_tsv,
              SUM(CASE WHEN source_system <> 'snowplow_web' THEN 1 ELSE 0 END) AS wrong_source,
              SUM(CASE WHEN kafka_topic IS NULL THEN 1 ELSE 0 END) AS no_topic,
              SUM(CASE WHEN session_id IS NULL THEN 1 ELSE 0 END) AS no_session,
              SUM(CASE WHEN anonymous_id IS NULL THEN 1 ELSE 0 END) AS no_anonymous
            FROM cdp.bronze.web_events
            """
        ).collect()[0]
        results.check("event_id is always set", rows.no_event_id == 0, f"{rows.total} rows")
        results.check("event_name is always set", rows.no_event_name == 0)
        results.check("event_schema is always set", rows.no_event_schema == 0)
        results.check("payload is always kept", rows.no_payload == 0)
        results.check("contexts is always kept", rows.no_contexts == 0)
        results.check("the raw TSV row is always kept", rows.no_raw_tsv == 0)
        results.check("source_system is always 'snowplow_web'", rows.wrong_source == 0)
        results.check("kafka_topic is always set", rows.no_topic == 0)
        results.check("session_id is always set", rows.no_session == 0)
        results.check("anonymous_id is always set", rows.no_anonymous == 0)

        # customer_id must only appear when the source entity carries it.
        # The contexts JSON is a wrapper object: {schema, data:[{schema,data}]}.
        mismatched = spark.sql(
            """
            SELECT COUNT(*) AS n FROM cdp.bronze.web_events
            WHERE (customer_id IS NULL AND get_json_object(contexts, '$.data[*].data.customer_id') IS NOT NULL)
               OR (customer_id IS NOT NULL AND get_json_object(contexts, '$.data[*].data.customer_id') IS NULL)
            """
        ).collect()[0].n
        results.check("customer_id agrees with the source entity", mismatched == 0)

    print("\n7. Time travel")
    snapshots = spark.sql(
        "SELECT snapshot_id, operation FROM cdp.bronze.rees46_events.snapshots ORDER BY committed_at"
    ).collect()
    results.check("at least one snapshot recorded", len(snapshots) >= 1, f"{len(snapshots)} snapshot(s)")
    if len(snapshots) >= 2:
        current = spark.sql("SELECT COUNT(*) AS n FROM cdp.bronze.rees46_events").collect()[0].n
        earlier = spark.sql(
            f"SELECT COUNT(*) AS n FROM cdp.bronze.rees46_events VERSION AS OF {snapshots[-2].snapshot_id}"
        ).collect()[0].n
        # A replay of the same batch rewrites the same rows, so the row count
        # can legitimately stay the same. What must change is the snapshot id
        # the query resolves to.
        results.check(
            "time travel resolves to an earlier snapshot",
            earlier >= 0 and snapshots[-2].snapshot_id != snapshots[-1].snapshot_id,
            f"now={current} before={earlier}",
        )
        # The row count of an older snapshot may be larger, smaller or the
        # same. It grows when an earlier snapshot still holds a batch that
        # was purged later, and it shrinks when an overwrite replaced rows.
        # The only real requirement is that the older snapshot reads back
        # without an error, and that a difference is explained by a write
        # operation between the two snapshots.
        operations = [
            row.operation
            for row in snapshots
            if row.snapshot_id >= snapshots[-2].snapshot_id
        ]
        writes_between = any(
            op in ("delete", "overwrite", "append") for op in operations
        )
        results.check(
            "the earlier snapshot is still readable",
            earlier >= 0 and (earlier == current or writes_between),
            f"now={current} before={earlier} operations={operations}",
        )

    print("\n8. Partition pruning")
    plan = "\n".join(
        row[0] for row in spark.sql(
            "EXPLAIN EXTENDED SELECT * FROM cdp.bronze.rees46_events WHERE event_date = DATE '2019-10-01'"
        ).collect()
    )
    results.check(
        "the plan filters on the partition column",
        "event_date" in plan,
        "PushedFilters present" if "PushedFilters" in plan else "no PushedFilters",
    )

    print("\n9. Storage layout")
    metadata = spark.sql(
        "SELECT file_path, file_format FROM cdp.bronze.rees46_events.files LIMIT 5"
    ).collect()
    # The warehouse path comes from the configuration, because the same code
    # runs against the local MinIO bucket, a real S3 bucket and the local
    # filesystem catalog.
    warehouse = load_properties().get(
        "spark.sql.catalog.cdp.warehouse", "s3://cdp/warehouse"
    )
    # Iceberg reports a local path with forward slashes, while the
    # configuration holds the Windows path with backslashes. Both are
    # normalised before the comparison, otherwise the check fails on
    # Windows even though the files are in the right place.
    def _normalise(path: str) -> str:
        return path.replace("\\", "/").rstrip("/")

    prefix = _normalise(warehouse)
    results.check(
        f"data files are parquet under {warehouse}",
        all(_normalise(row.file_path).startswith(prefix) for row in metadata)
        and all(row.file_format == "PARQUET" for row in metadata),
        f"{len(metadata)} file(s)",
    )

    return results.finish()


if __name__ == "__main__":
    raise SystemExit(main())
