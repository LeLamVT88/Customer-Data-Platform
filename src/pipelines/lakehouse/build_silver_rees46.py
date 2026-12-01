"""Build ``cdp.silver.rees46_events`` from ``cdp.bronze.rees46_events``.

Each Bronze row in the selected snapshot and batch goes to either Silver or
quarantine. Replay the same snapshot to recover from a failed run. The two
Iceberg tables commit independently, so verify both before serving the result.

What the job does:

* carries ``price_raw`` and the decimal ``price`` from Bronze
* leaves ``currency`` NULL, because REES46 carries no currency (P6)
* raises ``quality_flags`` for every problem found on the row
* moves rows that cannot be trusted at all into ``cdp.silver.quarantine``

Usage:
    .venv\\Scripts\\python.exe src/pipelines/lakehouse/build_silver_rees46.py \\
        --batch-id rees46-sample-v1
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from pyspark.sql import functions as F

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lakehouse.session import build_session  # noqa: E402
from lakehouse.silver_rules import build_flags, score_from_flags  # noqa: E402

BRONZE_TABLE = "cdp.bronze.rees46_events"
SILVER_TABLE = "cdp.silver.rees46_events"
QUARANTINE_TABLE = "cdp.silver.quarantine"
SOURCE_SYSTEM = "rees46"


def price_rejection():
    """Classify unusable prices while allowing an absent price in Silver."""
    unparseable = (F.trim(F.col("price_raw")) != "") & F.col("price").isNull()
    return F.when(unparseable, "price_unparseable").when(F.col("price") < 0, "negative_price")


def add_scope_arguments(parser):
    parser.add_argument("--batch-id", default=None,
                        help="Limit processing to this batch. Default: every batch.")
    parser.add_argument("--bronze-table", default=BRONZE_TABLE)
    parser.add_argument("--silver-table", default=SILVER_TABLE)
    parser.add_argument("--quarantine-table", default=QUARANTINE_TABLE)
    parser.add_argument("--bronze-snapshot-id", type=int,
                        help="Read this Bronze snapshot. Default: the current snapshot at startup.")


def in_batch(rows, batch_id):
    return rows if batch_id is None else rows.filter(F.col("batch_id") == batch_id)


def read_bronze(spark, args):
    snapshot_id = args.bronze_snapshot_id
    if snapshot_id is None:
        main_ref = spark.table(f"{args.bronze_table}.refs").where(F.col("name") == "main").first()
        if main_ref is None:
            return spark.table(args.bronze_table).limit(0), None
        snapshot_id = main_ref.snapshot_id
    rows = spark.read.option("snapshot-id", str(snapshot_id)).table(args.bronze_table)
    return in_batch(rows, args.batch_id), snapshot_id


def replace_scope(spark, rows, table, batch_id, keys):
    """Replace selected REES46 rows, including removals, in one table commit."""
    rows.createOrReplaceTempView("rees46_replacement_rows")
    args = {"source_system": SOURCE_SYSTEM}
    scope = "target.source_system = :source_system"
    if batch_id is not None:
        scope += " AND target.batch_id = :batch_id"
        args["batch_id"] = batch_id
    match = " AND ".join(f"target.{key} = source.{key}" for key in ("batch_id", *keys))
    try:
        spark.sql(f"""
            MERGE INTO {table} AS target
            USING rees46_replacement_rows AS source
            ON {scope} AND {match}
            WHEN MATCHED THEN UPDATE SET *
            WHEN NOT MATCHED THEN INSERT *
            WHEN NOT MATCHED BY SOURCE AND {scope} THEN DELETE
        """, args=args).collect()
    finally:
        spark.catalog.dropTempView("rees46_replacement_rows")


def main() -> int:
    parser = argparse.ArgumentParser(description="Build the REES46 Silver table.")
    add_scope_arguments(parser)
    args = parser.parse_args()

    spark = build_session("build-silver-rees46")
    bronze, snapshot_id = read_bronze(spark, args)
    classified = bronze.withColumn("quarantine_reason", price_rejection())
    counts = classified.agg(
        F.count("*").alias("total"),
        F.count("quarantine_reason").alias("quarantined"),
        F.count(F.when(~F.col("source_system").eqNullSafe(F.lit(SOURCE_SYSTEM)), 1)).alias("wrong_source"),
    ).first()
    print(f"Bronze snapshot   : {snapshot_id}")
    print(f"Bronze rows read  : {counts.total:,}")
    if not counts.total:
        print("Nothing to do.", file=sys.stderr)
        return 1
    if counts.wrong_source:
        print(f"Bronze contains {counts.wrong_source:,} rows outside REES46.", file=sys.stderr)
        return 1

    # Currency is absent from the source schema and does not incur a penalty.
    flags = build_flags([
        (F.coalesce(F.trim(F.col("user_id")), F.lit("")) == "", "missing_user_id"),
        (F.coalesce(F.trim(F.col("user_session")), F.lit("")) == "", "missing_session_id"),
        (F.col("event_time").isNull(), "missing_event_time"),
    ])

    kept = classified.where(F.col("quarantine_reason").isNull()).select(
        F.col("event_time"),
        F.col("event_type"),
        F.col("product_id"),
        F.col("category_id"),
        F.col("category_code"),
        F.col("brand"),
        F.col("price_raw"),
        F.col("price"),
        F.lit(None).cast("string").alias("currency"),
        F.col("user_id"),
        F.col("user_session"),
        F.to_date(F.col("event_time")).alias("event_date"),
        flags.alias("quality_flags"),
        score_from_flags(flags).alias("quality_score"),
        F.col("source_system"),
        F.col("source_file"),
        F.col("source_file_checksum"),
        F.col("source_row_number"),
        F.col("ingested_at").alias("ingestion_time"),
        F.col("batch_id"),
    )

    quarantine = classified.where(F.col("quarantine_reason").isNotNull()).select(
        F.col("source_system"),
        F.col("quarantine_reason"),
        F.concat(F.lit("price_raw="), F.coalesce(F.col("price_raw"), F.lit("<null>"))).alias("failure_detail"),
        F.when(F.col("quarantine_reason") == "price_unparseable", "parse")
        .otherwise("validate").alias("error_stage"),
        F.col("price_raw").alias("raw_payload"),
        F.lit(None).cast("string").alias("kafka_topic"),
        F.lit(None).cast("int").alias("kafka_partition"),
        F.lit(None).cast("long").alias("kafka_offset"),
        F.col("source_file"),
        F.col("source_row_number"),
        F.col("event_date"),
        F.col("ingested_at").alias("ingestion_time"),
        F.col("batch_id"),
    )

    if args.batch_id is None:
        kept.writeTo(args.silver_table).overwrite(F.lit(True))
    else:
        replace_scope(spark, kept, args.silver_table, args.batch_id,
                      ("source_file_checksum", "source_row_number"))
    replace_scope(spark, quarantine, args.quarantine_table, args.batch_id,
                  ("source_file", "source_row_number"))

    silver = in_batch(spark.table(args.silver_table), args.batch_id)
    rejected = in_batch(spark.table(args.quarantine_table), args.batch_id).where(
        F.col("source_system") == SOURCE_SYSTEM
    )
    silver_count, quarantine_count = silver.count(), rejected.count()
    print(f"Silver rows       : {silver_count:,}")
    print(f"Quarantine rows   : {quarantine_count:,}")
    if (silver_count, quarantine_count) != (counts.total - counts.quarantined, counts.quarantined):
        print(
            f"MISMATCH: expected {counts.total - counts.quarantined:,} Silver rows and "
            f"{counts.quarantined:,} quarantined rows for Bronze snapshot {snapshot_id}",
            file=sys.stderr,
        )
        return 1
    print("OK: every Bronze row is either in Silver or in quarantine")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
