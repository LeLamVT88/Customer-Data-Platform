"""Build ``cdp.silver.business_cdc`` from ``cdp.bronze.business_cdc``.

The Bronze CDC table is an append-only log of changes. Silver replays that
log and keeps the resulting current state of every business record.

Replay order (contract section 5.3):

1. ``source_table``
2. the primary key
3. ``change_ts``
4. ``kafka_offset``

Step 4 breaks ties: two changes can carry the same ``change_ts``, and only
the Kafka offset orders them deterministically.

A delete is not a removal: it sets ``is_deleted = true`` and keeps the row,
so the delete stays auditable. Gold hides those rows.

Usage:
    .venv\\Scripts\\python.exe src/pipelines/lakehouse/build_silver_cdc.py \\
        --batch-id cdc-sample-v1
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lakehouse.session import build_session  # noqa: E402
from lakehouse.silver_rules import build_flags, score_from_flags  # noqa: E402

BRONZE_TABLE = "cdp.bronze.business_cdc"
SILVER_TABLE = "cdp.silver.business_cdc"


def main() -> int:
    parser = argparse.ArgumentParser(description="Build the business CDC Silver table.")
    parser.add_argument("--batch-id", default=None)
    parser.add_argument("--bronze-table", default=BRONZE_TABLE)
    parser.add_argument("--silver-table", default=SILVER_TABLE)
    args = parser.parse_args()

    from pyspark.sql import Window, functions as F

    spark = build_session("build-silver-cdc")

    bronze = spark.table(args.bronze_table).filter(F.col("op") != "t")
    if args.batch_id:
        bronze = bronze.filter(F.col("batch_id") == args.batch_id)

    bronze_count = bronze.count()
    print(f"Bronze rows read : {bronze_count:,}")
    if bronze_count == 0:
        print("Nothing to do.", file=sys.stderr)
        return 1

    # The image that carries the record state: the after image for an
    # insert or update, the before image for a delete.
    image = F.coalesce(F.col("after_image"), F.col("before_image"))
    # The same expression as SQL text, for the casts that need a string
    # literal path inside F.expr.
    image_sql = "coalesce(after_image, before_image)"

    # A stable string for the primary key, so it can be grouped and joined.
    key_id = F.concat_ws(
        ":",
        F.col("source_table"),
        F.coalesce(F.col("primary_key").getItem("customer_id"), F.lit("")),
        F.coalesce(F.col("primary_key").getItem("link_id"), F.lit("")),
        F.coalesce(F.col("primary_key").getItem("order_id"), F.lit("")),
        F.coalesce(F.col("primary_key").getItem("product_id"), F.lit("")),
    )

    # The replay order. change_ts alone is not enough: the offset breaks
    # the tie when two changes share a timestamp.
    #
    # The window is DESCENDING because row_number() == 1 then selects the
    # LAST change of each key, not the first one. An ascending window would
    # keep the oldest state and silently drop every update.
    replay_window = Window.partitionBy("source_table", "key_id").orderBy(
        F.col("change_ts").desc_nulls_last(),
        F.col("kafka_offset").desc_nulls_last(),
    )

    # The row that survives the replay: the last change for each key.
    # The window is ordered descending, so row_number == 1 is the newest
    # change.
    latest = (
        bronze.withColumn("key_id", key_id)
        .withColumn("row_number", F.row_number().over(replay_window))
        .filter(F.col("row_number") == 1)
    )

    # How many changes each record went through, for the audit trail.
    change_counts = (
        bronze.withColumn("key_id", key_id)
        .groupBy("source_table", "key_id")
        .agg(F.count(F.lit(1)).alias("change_count"))
    )

    state = latest.join(change_counts, on=["source_table", "key_id"], how="left")

    # The flattened current state. Every column is nullable because each
    # business table has its own shape.
    flags = build_flags([
        (F.col("evidence").isNull() & (F.col("source_table") == F.lit("identity_links")),
         "missing_evidence"),
        (F.col("evidence").isNotNull() & (F.col("evidence") != F.lit("authenticated_login")),
         "unverified_evidence"),
        (F.col("email").isNull() & (F.col("source_table") == F.lit("customers")),
         "missing_email"),
        (F.col("currency").isNull() & (F.col("source_table") == F.lit("orders")),
         "missing_currency"),
    ])

    silver = state.select(
        F.col("source_table"),
        F.col("primary_key"),
        F.col("key_id").alias("primary_key_id"),
        F.get_json_object(image, "$.customer_id").alias("customer_id"),
        F.get_json_object(image, "$.email").alias("email"),
        F.get_json_object(image, "$.name").alias("name"),
        F.get_json_object(image, "$.anonymous_id").alias("anonymous_id"),
        F.get_json_object(image, "$.session_id").alias("session_id"),
        F.get_json_object(image, "$.link_id").alias("link_id"),
        F.get_json_object(image, "$.evidence").alias("evidence"),
        F.get_json_object(image, "$.run_id").alias("run_id"),
        F.get_json_object(image, "$.product_id").alias("product_id"),
        F.get_json_object(image, "$.category_id").alias("category_id"),
        F.get_json_object(image, "$.brand").alias("brand"),
        F.expr(f"try_cast(get_json_object({image_sql}, '$.price') as decimal(18,2))").alias("price"),
        F.get_json_object(image, "$.currency").alias("currency"),
        F.get_json_object(image, "$.order_id").alias("order_id"),
        F.get_json_object(image, "$.status").alias("status"),
        F.expr(f"try_cast(get_json_object({image_sql}, '$.total_price') as decimal(18,2))").alias("total_price"),
        F.expr(f"try_cast(get_json_object({image_sql}, '$.item_count') as int)").alias("item_count"),
        F.expr(f"try_cast(get_json_object({image_sql}, '$.created_at') as timestamp)").alias("created_at"),
        F.expr(f"try_cast(get_json_object({image_sql}, '$.paid_at') as timestamp)").alias("paid_at"),
        F.expr(f"try_cast(get_json_object({image_sql}, '$.cancelled_at') as timestamp)").alias("cancelled_at"),
        F.expr(f"try_cast(get_json_object({image_sql}, '$.refunded_at') as timestamp)").alias("refunded_at"),
        F.col("op"),
        F.col("op_category"),
        F.col("change_ts").alias("last_change_ts"),
        F.col("source_lsn").alias("last_change_lsn"),
        F.col("kafka_topic").alias("last_kafka_topic"),
        F.col("kafka_offset").alias("last_kafka_offset"),
        F.col("change_count"),
        # A delete is a state, not a removal.
        F.when(F.col("op") == F.lit("d"), F.lit(True)).otherwise(F.lit(False)).alias("is_deleted"),
        flags.alias("quality_flags"),
        score_from_flags(flags).alias("quality_score"),
        F.to_date(F.col("change_ts")).alias("event_date"),
        F.col("source_system"),
        F.col("ingested_at").alias("ingestion_time"),
        F.col("batch_id"),
    )

    silver_count = silver.count()
    print(f"Silver rows       : {silver_count:,}")

    silver.writeTo(args.silver_table).overwrite(F.lit(True))

    final_count = spark.sql(f"SELECT COUNT(*) AS n FROM {args.silver_table}").collect()[0].n
    print(f"Silver rows (table): {final_count:,}")
    if final_count != silver_count:
        print(f"MISMATCH: wrote {silver_count}, table holds {final_count}", file=sys.stderr)
        return 1

    print("\nState per table:")
    for row in spark.sql(
        f"""
        SELECT source_table, COUNT(*) AS records,
               SUM(CASE WHEN is_deleted THEN 1 ELSE 0 END) AS deleted,
               MAX(change_count) AS max_changes
        FROM {args.silver_table}
        GROUP BY source_table ORDER BY source_table
        """
    ).collect():
        print(f"  {row.source_table:<16} records={row.records:>4} "
              f"deleted={row.deleted:>3} max_changes={row.max_changes}")

    print("\nQuality flags:")
    for row in spark.sql(
        f"""
        SELECT flag, COUNT(*) AS n FROM {args.silver_table}
        LATERAL VIEW explode(quality_flags) AS flag
        GROUP BY flag ORDER BY n DESC
        """
    ).collect():
        print(f"  {row.flag:<24} {row.n:>6,}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
