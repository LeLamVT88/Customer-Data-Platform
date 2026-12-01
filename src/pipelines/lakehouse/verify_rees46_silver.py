"""Reconcile REES46 Silver and quarantine with a Bronze snapshot."""

from __future__ import annotations

import argparse
import sys
from collections import Counter
from pathlib import Path

from pyspark.sql import functions as F

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lakehouse.build_silver_rees46 import (  # noqa: E402
    SOURCE_SYSTEM,
    add_scope_arguments,
    in_batch,
    price_rejection,
    read_bronze,
)
from lakehouse.session import build_session  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    add_scope_arguments(parser)
    args = parser.parse_args()

    spark = build_session("verify-rees46-silver")
    bronze, snapshot_id = read_bronze(spark, args)
    silver = in_batch(spark.table(args.silver_table), args.batch_id)
    quarantine = in_batch(spark.table(args.quarantine_table), args.batch_id).where(
        F.col("source_system") == SOURCE_SYSTEM
    )
    print(f"Bronze snapshot: {snapshot_id}")

    classified = bronze.withColumn("quarantine_reason", price_rejection())
    days = classified.groupBy("event_date", "event_type").agg(
        F.count("*").alias("bronze"),
        F.count("quarantine_reason").alias("quarantine"),
    ).orderBy("event_date", "event_type").collect()
    if not days:
        print("No Bronze rows in scope.", file=sys.stderr)
        return 1

    bronze_count = sum(row.bronze for row in days)
    expected_quarantine = sum(row.quarantine for row in days)
    has_session_flag = F.array_contains("quality_flags", "missing_session_id")
    missing_session = F.coalesce(F.trim(F.col("user_session")), F.lit("")) == ""
    silver_stats = silver.agg(
        F.count("*").alias("rows"),
        F.count(F.when(F.col("currency").isNotNull() | F.array_contains("quality_flags", "missing_currency"), 1))
        .alias("bad_currency"),
        F.count(F.when(~F.col("event_date").eqNullSafe(F.to_date("event_time")), 1)).alias("bad_date"),
        F.count(F.when(has_session_flag, 1)).alias("flagged_sessions"),
        F.count(F.when(~has_session_flag.eqNullSafe(missing_session), 1)).alias("bad_session_flag"),
    ).first()
    quarantine_stats = quarantine.agg(
        F.count("*").alias("rows"),
        F.count(F.when(F.col("failure_detail").isNull() | F.col("raw_payload").isNull(), 1))
        .alias("missing_detail"),
    ).first()

    # A matched key must appear exactly once on both sides. Quarantine carries
    # the original batch, file and row position rather than the file checksum.
    lineage = ("source_system", "batch_id", "source_file", "source_row_number", "event_date")
    values = ("source_file_checksum", "event_type", "price_raw", "price", "quarantine_reason")
    blank = F.lit(None).cast("string")
    kept = F.col("quarantine_reason").isNull()
    expected = classified.select(
        *lineage,
        F.when(kept, F.col("source_file_checksum")).alias("source_file_checksum"),
        F.when(kept, F.col("event_type")).alias("event_type"),
        F.col("price_raw"),
        F.when(kept, F.col("price")).alias("price"),
        F.col("quarantine_reason"),
        F.lit(1).alias("expected"),
        F.lit(0).alias("actual"),
    )
    actual_silver = silver.select(
        *lineage, "source_file_checksum", "event_type", "price_raw", "price", blank.alias("quarantine_reason"),
        F.lit(0).alias("expected"), F.lit(1).alias("actual"),
    )
    actual_quarantine = quarantine.select(
        *lineage, blank.alias("source_file_checksum"), blank.alias("event_type"),
        F.col("raw_payload").alias("price_raw"), F.lit(None).cast("decimal(18,2)").alias("price"),
        "quarantine_reason",
        F.lit(0).alias("expected"), F.lit(1).alias("actual"),
    )
    mismatches = (expected.unionByName(actual_silver).unionByName(actual_quarantine)
                  .groupBy(*lineage, *values)
                  .agg(F.sum("expected").alias("expected"), F.sum("actual").alias("actual"))
                  .where((F.col("expected") != 1) | (F.col("actual") != 1)).take(5))
    duplicate_keys = (bronze.groupBy("source_file_checksum", "source_row_number").count()
                      .where(F.col("count") > 1).take(5))

    day_counts = Counter()
    event_counts = Counter()
    for row in days:
        day_counts[row.event_date] += row.bronze
        event_counts[row.event_type] += row.bronze
    dates = sorted(day_counts)
    print(f"Bronze: {bronze_count:,} | Silver: {silver_stats.rows:,} | Quarantine: {quarantine_stats.rows:,}")
    print(f"UTC days: {len(dates)} ({dates[0]} to {dates[-1]})")
    for event_type, rows in sorted(event_counts.items()):
        print(f"  {event_type:12} {rows:>12,}")
    print(f"Missing session flags: {silver_stats.flagged_sessions:,}")

    checks = {
        "Silver and quarantine volumes match the Bronze classification": (
            silver_stats.rows == bronze_count - expected_quarantine
            and quarantine_stats.rows == expected_quarantine
        ),
        "Every row matches its destination, UTC day, provenance and price": not mismatches,
        "Bronze checksum and row number are unique in scope": not duplicate_keys,
        "Currency is absent and unpenalized": silver_stats.bad_currency == 0,
        "Silver event dates match event timestamps": silver_stats.bad_date == 0,
        "Missing sessions are flagged": silver_stats.bad_session_flag == 0,
        "Quarantine retains the original price and error detail": quarantine_stats.missing_detail == 0,
    }
    for name, ok in checks.items():
        print(f"{'PASS' if ok else 'FAIL'}  {name}")
    for row in mismatches + duplicate_keys:
        print(row, file=sys.stderr)
    print(f"{sum(checks.values())}/{len(checks)} checks passed")
    return 0 if all(checks.values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
