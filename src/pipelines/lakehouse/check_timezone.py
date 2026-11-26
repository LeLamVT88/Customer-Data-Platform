"""Round-trip a timestamp and report the session timezone.

The probe table read back 17:00 for an input of 10:00, a +7 shift. Bronze
partitions by days(event_date), so the session timezone decides which
partition a row lands in. This script shows which timezone Spark actually
uses and where the shift comes from.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lakehouse.session import build_session, load_properties  # noqa: E402


def main() -> int:
    properties = load_properties()
    print(f"configured spark.sql.session.timeZone = "
          f"{properties.get('spark.sql.session.timeZone', '<unset>')}")
    print()

    spark = build_session("lakehouse-timezone-probe")

    session_tz = spark.conf.get("spark.sql.session.timeZone", "<unset>")
    print(f"effective spark.sql.session.timeZone = {session_tz}")
    print(f"effective spark.sql.ansi.enabled    = {spark.conf.get('spark.sql.ansi.enabled', '<unset>')}")
    print()

    row = spark.sql(
        "SELECT CAST('2026-11-25 10:00:00' AS TIMESTAMP) AS ts, "
        "current_timestamp() AS now"
    ).collect()[0]
    print(f"literal 10:00:00  ->  {row['ts']}")
    print(f"current_timestamp ->  {row['now']}")
    print()

    # The value that was written and read back during the S3 access check.
    df = spark.sql(
        "SELECT ts, CAST(ts AS STRING) AS as_string, "
        "date_format(ts, 'yyyy-MM-dd HH:mm:ss') AS formatted, "
        "CAST(ts AS DATE) AS as_date "
        "FROM VALUES (CAST('2026-11-25 10:00:00' AS TIMESTAMP)) AS t(ts)"
    )
    df.show(truncate=False)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
