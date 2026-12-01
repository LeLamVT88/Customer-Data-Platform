"""Publish and reconcile daily REES46 activity from a single Silver snapshot."""

from __future__ import annotations

import argparse
import calendar
import csv
import sys
from datetime import date
from pathlib import Path
from tempfile import NamedTemporaryFile

from pyspark.sql import functions as F

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lakehouse.session import build_session  # noqa: E402

SILVER_TABLE = "cdp.silver.rees46_events"
GOLD_TABLE = "cdp.gold.rees46_daily_activity"
EVENT_TYPES = ("view", "cart", "addtocart", "purchase")


def month_dates(value: str) -> list[date]:
    try:
        first = date.fromisoformat(f"{value}-01")
    except ValueError as exc:
        raise argparse.ArgumentTypeError("Use YYYY-MM for the expected UTC month") from exc
    days = calendar.monthrange(first.year, first.month)[1]
    return [first.replace(day=day) for day in range(1, days + 1)]


def daily_activity(silver, batch_id: str, snapshot_id: int):
    event_type = F.col("event_type")
    return (
        silver.groupBy("event_date").agg(
            F.count("*").alias("event_count"),
            F.count(F.when(event_type == "view", 1)).alias("view_count"),
            F.count(F.when(event_type.isin("cart", "addtocart"), 1)).alias("cart_count"),
            F.count(F.when(event_type == "purchase", 1)).alias("purchase_count"),
            F.count(F.when(~event_type.isin(*EVENT_TYPES) | event_type.isNull(), 1)).alias("other_event_count"),
            F.countDistinct(F.when(F.trim("user_id") != "", F.col("user_id"))).alias("user_count"),
            F.countDistinct(F.when(F.trim("user_session") != "", F.col("user_session"))).alias("session_count"),
        )
        .withColumn("source_batch_id", F.lit(batch_id))
        .withColumn("silver_snapshot_id", F.lit(snapshot_id).cast("bigint"))
        .orderBy("event_date")
    )


def export_csv(path: Path, columns, rows) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with NamedTemporaryFile(mode="w", encoding="utf-8", newline="", dir=path.parent, delete=False) as handle:
            temporary = Path(handle.name)
            writer = csv.writer(handle)
            writer.writerow(columns)
            writer.writerows(rows)
        temporary.replace(path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--batch-id", required=True, help="Source Silver batch to publish")
    parser.add_argument("--silver-snapshot-id", type=int, help="Defaults to the current Silver snapshot")
    parser.add_argument("--expected-month", type=month_dates, metavar="YYYY-MM",
                        help="Require every UTC day in this month before publishing")
    parser.add_argument("--verify-only", action="store_true", help="Compare Gold with Silver without writing Gold")
    parser.add_argument("--csv", type=Path, help="Export the verified Gold rows")
    args = parser.parse_args()

    spark = build_session("build-gold-rees46")
    snapshot_id = args.silver_snapshot_id
    if snapshot_id is None:
        current = spark.table(f"{SILVER_TABLE}.refs").where(F.col("name") == "main").first()
        if current is None:
            print("No Silver snapshot to publish.", file=sys.stderr)
            return 1
        snapshot_id = current.snapshot_id

    silver = spark.read.option("snapshot-id", str(snapshot_id)).table(SILVER_TABLE).where(
        (F.col("batch_id") == args.batch_id) & (F.col("source_system") == "rees46")
    )
    daily = daily_activity(silver, args.batch_id, snapshot_id)
    expected = daily.collect()
    if not expected:
        print(f"No Silver rows for batch {args.batch_id} at snapshot {snapshot_id}.", file=sys.stderr)
        return 1
    days = [row.event_date for row in expected]
    if args.expected_month and days != args.expected_month:
        print("Silver batch does not cover exactly the requested UTC month.", file=sys.stderr)
        return 1
    if not args.verify_only:
        # Gold is the published batch. Replace it in one Iceberg commit.
        gold = spark.table(GOLD_TABLE)
        spark.createDataFrame(expected, gold.schema).writeTo(GOLD_TABLE).overwrite(F.lit(True))
    actual = spark.table(GOLD_TABLE).select(*daily.columns).orderBy("event_date").collect()
    if actual != expected:
        print("Gold daily metrics do not match the selected Silver batch and snapshot.", file=sys.stderr)
        return 1

    print(f"Silver snapshot: {snapshot_id} | batch: {args.batch_id}")
    print(f"Verified {len(actual)} Gold days ({days[0]} to {days[-1]})")
    for metric in ("event_count", "view_count", "cart_count", "purchase_count", "other_event_count"):
        print(f"{metric}: {sum(row[metric] for row in actual):,}")
    if args.csv:
        export_csv(args.csv, daily.columns, actual)
        print(f"Exported {args.csv}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
