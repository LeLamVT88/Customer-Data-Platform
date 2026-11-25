"""Build ``cdp.silver.rees46_events`` from ``cdp.bronze.rees46_events``.

The job is a pure function of Bronze: it reads every Bronze row, applies the
normalisation rules and writes Silver. Nothing is skipped and nothing is
invented, so the Silver row count always equals the Bronze row count.

What the job does:

* keeps ``price_raw`` untouched and parses ``price`` with ``try_cast``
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

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lakehouse.session import build_session  # noqa: E402
from lakehouse.silver_rules import build_flags, score_from_flags  # noqa: E402

BRONZE_TABLE = "cdp.bronze.rees46_events"
SILVER_TABLE = "cdp.silver.rees46_events"
QUARANTINE_TABLE = "cdp.silver.quarantine"

#: A REES46 row is quarantined when its price exists but cannot be parsed,
#: or when the price is negative. A missing price is only a warning.
QUARANTINE_REASONS = {
    "price_unparseable": "parse",
    "negative_price": "validate",
}


def main() -> int:
    parser = argparse.ArgumentParser(description="Build the REES46 Silver table.")
    parser.add_argument("--batch-id", default=None,
                        help="Only rebuild the rows of this batch. Default: every batch.")
    parser.add_argument("--bronze-table", default=BRONZE_TABLE)
    parser.add_argument("--silver-table", default=SILVER_TABLE)
    parser.add_argument("--quarantine-table", default=QUARANTINE_TABLE)
    args = parser.parse_args()

    from pyspark.sql import functions as F

    spark = build_session("build-silver-rees46")

    bronze = spark.table(args.bronze_table)
    if args.batch_id:
        bronze = bronze.filter(F.col("batch_id") == args.batch_id)

    bronze_count = bronze.count()
    print(f"Bronze rows read : {bronze_count:,}")
    if bronze_count == 0:
        print("Nothing to do.", file=sys.stderr)
        return 1

    # A row is quarantined when the price is present but unusable. A missing
    # price stays in Silver with the quality flag: it is a warning, not a
    # rejection.
    #
    # price_unparseable is detected by comparing the raw string with the
    # parsed value: the raw string is there but the parse produced nothing.
    # Checking "price IS NOT NULL AND price IS NULL" would never be true and
    # the malformed rows would silently pass.
    price_unparseable = F.col("price_raw").isNotNull() & (
        F.col("price_raw") != F.lit("")
    ) & F.col("price").isNull()
    negative_price = F.col("price").isNotNull() & (F.col("price") < F.lit(0))

    # The missing_currency flag is deliberately NOT raised here.
    #
    # REES46 has no currency field at all, so currency is NULL on every row
    # *by design* (P6). Flagging every row would give every row the same
    # penalty, drive the score of a perfectly good row down to 90 and make
    # the score useless for ranking. The flag exists to catch a missing
    # currency where the source is supposed to have one, which is the case
    # for the web events.
    flags = build_flags([
        (price_unparseable, "price_unparseable"),
        (negative_price, "negative_price"),
        (F.col("user_id").isNull() | (F.col("user_id") == F.lit("")), "missing_user_id"),
        (F.col("user_session").isNull() | (F.col("user_session") == F.lit("")), "missing_session_id"),
        (F.col("event_time").isNull(), "missing_event_time"),
    ])

    silver = bronze.select(
        F.col("event_time"),
        F.col("event_type"),
        F.col("product_id"),
        F.col("category_id"),
        F.col("category_code"),
        F.col("brand"),
        F.col("price_raw"),
        F.col("price"),
        F.col("currency"),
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

    quarantined = silver.filter(price_unparseable | negative_price)
    kept = silver.filter(~(price_unparseable | negative_price))

    kept_count = kept.count()
    quarantine_count = quarantined.count()
    print(f"Rows to Silver    : {kept_count:,}")
    print(f"Rows to quarantine: {quarantine_count:,}")

    # The quarantine rows are rewritten with the reason that explains them.
    reason = F.when(price_unparseable, F.lit("price_unparseable")).otherwise(F.lit("negative_price"))
    stage = F.when(price_unparseable, F.lit("parse")).otherwise(F.lit("validate"))

    quarantine = quarantined.select(
        F.col("source_system"),
        reason.alias("quarantine_reason"),
        F.concat(F.lit("price_raw="), F.coalesce(F.col("price_raw"), F.lit("<null>"))).alias("failure_detail"),
        stage.alias("error_stage"),
        F.col("price_raw").alias("raw_payload"),
        F.lit(None).cast("string").alias("kafka_topic"),
        F.lit(None).cast("int").alias("kafka_partition"),
        F.lit(None).cast("long").alias("kafka_offset"),
        F.col("source_file"),
        F.col("source_row_number"),
        F.col("event_date"),
        F.col("ingestion_time"),
        F.col("batch_id"),
    )

    if args.batch_id:
        kept = kept.withColumn("batch_id", F.lit(args.batch_id))
        quarantine = quarantine.withColumn("batch_id", F.lit(args.batch_id))

    kept.writeTo(args.silver_table).overwrite(F.lit(True))
    quarantine.writeTo(args.quarantine_table).overwrite(F.lit(True))

    silver_count = spark.sql(f"SELECT COUNT(*) AS n FROM {args.silver_table}").collect()[0].n
    quarantine_total = spark.sql(f"SELECT COUNT(*) AS n FROM {args.quarantine_table}").collect()[0].n

    print(f"Silver rows       : {silver_count:,}")
    print(f"Quarantine rows   : {quarantine_total:,}")

    if silver_count + quarantine_total != bronze_count:
        print(
            f"MISMATCH: bronze {bronze_count} != silver {silver_count} + quarantine {quarantine_total}",
            file=sys.stderr,
        )
        return 1
    print("OK: every Bronze row is either in Silver or in quarantine")

    flag_rows = spark.sql(
        f"""
        SELECT flag, COUNT(*) AS n FROM {args.silver_table}
        LATERAL VIEW explode(quality_flags) AS flag
        GROUP BY flag ORDER BY n DESC
        """
    ).collect()
    print("\nQuality flags:")
    for row in flag_rows:
        print(f"  {row.flag:<24} {row.n:>8,}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
