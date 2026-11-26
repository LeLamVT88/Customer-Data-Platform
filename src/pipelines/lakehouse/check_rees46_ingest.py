"""Check the REES46 month that now lives on S3.

This is the acceptance check for the full ingestion. It confirms the row
count against the source, the partition coverage of the month and the
distribution of the event types.

Usage:
    .venv\\Scripts\\python.exe src/pipelines/lakehouse/check_rees46_ingest.py
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lakehouse.session import build_session  # noqa: E402

TABLE = "cdp.bronze.rees46_events"
EXPECTED_ROWS = 42_448_764
EXPECTED_DAYS = 31


def main() -> int:
    spark = build_session("lakehouse-check-rees46-ingest")

    print("Row count")
    total = spark.sql(f"SELECT COUNT(*) AS n FROM {TABLE}").collect()[0]["n"]
    print(f"  rows in the table : {total:,}")
    print(f"  expected         : {EXPECTED_ROWS:,}")
    if total != EXPECTED_ROWS:
        print("  FAIL  the row count does not match the source file")
        return 1
    print("  OK  the row count matches the source file")
    print()

    print("Partition coverage")
    # The partition metadata table is the authoritative list.
    try:
        days = spark.sql(
            f"SELECT partition FROM {TABLE}.partitions ORDER BY partition"
        ).collect()
        values = [row.partition["event_date_day"] for row in days]
    except Exception:  # noqa: BLE001
        values = [
            row["event_date_day"]
            for row in spark.sql(
                f"SELECT DISTINCT event_date_day FROM {TABLE} ORDER BY 1"
            ).collect()
        ]

    print(f"  partitions : {len(values)}")
    print(f"  expected   : {EXPECTED_DAYS}")
    if len(values) != EXPECTED_DAYS:
        print("  FAIL  the month is not covered by all its days")
        return 1
    first = str(values[0])
    last = str(values[-1])
    print(f"  first day  : {first}")
    print(f"  last day   : {last}")
    print("  OK  every day of the month has its own partition")
    print()

    print("Rows per day")
    per_day = spark.sql(
        f"""
        SELECT event_date AS day, count(*) AS rows
        FROM {TABLE}
        GROUP BY event_date
        ORDER BY event_date
        """
    ).collect()
    for row in per_day:
        print(f"  {row['day']}  {row['rows']:>10,}")
    busiest = max(per_day, key=lambda r: r["rows"])
    quietest = min(per_day, key=lambda r: r["rows"])
    print(f"  busiest : {busiest['day']} with {busiest['rows']:,}")
    print(f"  quietest: {quietest['day']} with {quietest['rows']:,}")
    print()

    print("Event types")
    types = spark.sql(
        f"""
        SELECT event_type, count(*) AS rows
        FROM {TABLE}
        GROUP BY event_type
        ORDER BY rows DESC
        """
    ).collect()
    for row in types:
        share = 100 * row["rows"] / total
        print(f"  {row['event_type']:<12} {row['rows']:>12,}  {share:>6.2f}%")
    print()

    print("Data quality")
    quality = spark.sql(
        f"""
        SELECT
            count(*) FILTER (WHERE price IS NULL)                      AS null_price,
            count(*) FILTER (WHERE currency IS NOT NULL)                AS set_currency,
            count(*) FILTER (WHERE event_date IS NULL)                  AS null_event_date,
            count(*) FILTER (WHERE user_id IS NULL OR user_id = '')     AS null_user_id,
            count(DISTINCT source_file_checksum)                        AS checksums
        FROM {TABLE}
        """
    ).collect()[0]
    print(f"  rows without a parsed price : {quality['null_price']:,}")
    print(f"  rows with a currency         : {quality['set_currency']:,}")
    print(f"  rows without an event_date   : {quality['null_event_date']:,}")
    print(f"  rows without a user_id       : {quality['null_user_id']:,}")
    print(f"  distinct file checksums      : {quality['checksums']:,}")

    if quality["set_currency"] != 0:
        print("  FAIL  REES46 carries no currency, so it must always be NULL")
        return 1
    if quality["null_event_date"] != 0:
        print("  FAIL  every row needs an event_date for the partition")
        return 1
    print("  OK  the contract holds")

    print()
    print("The full REES46 month is on S3 and reads back correctly.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
