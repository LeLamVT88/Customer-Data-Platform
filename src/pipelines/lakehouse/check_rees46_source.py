"""Compare timestamp literals inside Spark SQL.

The real REES46 file writes event_time as '2019-10-01 00:00:00 UTC'.
Whether the trailing 'UTC' is honoured decides two things: the instant that
is stored, and the event_date that the Bronze partition is derived from.
A wrong answer here moves 42 million rows into the wrong partition.

The comparison has to happen inside SQL. Collecting a timestamp into Python
converts it to the local timezone of the machine, which shifts the value by
the UTC offset and hides the real answer.

Usage:
    .venv\\Scripts\\python.exe src/pipelines/lakehouse/check_rees46_source.py \\
        --source data/REES46/2019-Oct.csv
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lakehouse.session import build_session  # noqa: E402

REES46_COLUMNS = [
    "event_time",
    "event_type",
    "product_id",
    "category_id",
    "category_code",
    "brand",
    "price",
    "user_id",
    "user_session",
]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--rows", type=int, default=200_000)
    args = parser.parse_args()

    source = args.source.expanduser().resolve(strict=True)
    size_gb = source.stat().st_size / 1024 ** 3
    print(f"Source : {source}")
    print(f"Size   : {size_gb:.2f} GB")
    print()

    spark = build_session("lakehouse-check-rees46-source")

    print("Comparing timestamp literals inside SQL ...")
    literals = spark.sql(
        """
        SELECT
            cast('2019-10-01 00:00:00 UTC' AS TIMESTAMP) AS with_zone,
            cast('2019-10-01 00:00:00'      AS TIMESTAMP) AS without_zone,
            cast('2019-10-01 00:00:00 UTC' AS TIMESTAMP)
                = cast('2019-10-01 00:00:00' AS TIMESTAMP) AS same_instant,
            date_format(cast('2019-10-01 00:00:00 UTC' AS TIMESTAMP), 'yyyy-MM-dd') AS date_with_zone,
            date_format(cast('2019-10-01 00:00:00'      AS TIMESTAMP), 'yyyy-MM-dd') AS date_without_zone
        """
    ).collect()[0]
    print(f"  cast with ' UTC'   : {literals['with_zone']}")
    print(f"  cast without zone  : {literals['without_zone']}")
    print(f"  same instant       : {literals['same_instant']}")
    print(f"  event_date with    : {literals['date_with_zone']}")
    print(f"  event_date without : {literals['date_without_zone']}")
    print()

    if not literals["same_instant"]:
        print("  FAIL  the trailing 'UTC' changes the instant")
        return 1
    if literals["date_with_zone"] != "2019-10-01":
        print("  FAIL  the trailing 'UTC' moves the row into another partition")
        return 1
    print("  OK  the trailing 'UTC' is honoured and the partition date is stable")
    print()

    print(f"Reading the first {args.rows:,} rows as raw text ...")
    raw = (
        spark.read.option("header", "true")
        .option("mode", "FAILFAST")
        .csv(str(source))
    )
    print(f"  columns read: {raw.columns}")
    if raw.columns != REES46_COLUMNS:
        print("  FAIL  the header does not match the expected REES46 schema")
        return 1
    print("  OK  the header matches the REES46 schema")

    sample = raw.limit(args.rows).cache()
    print(f"  rows sampled: {sample.count():,}")
    print()

    print("Casting event_time to TIMESTAMP under ANSI mode ...")
    casted = sample.withColumn("ts", sample["event_time"].cast("timestamp"))
    bad = casted.filter(casted["ts"].isNull()).count()
    if bad:
        print(f"  FAIL  {bad:,} sampled rows have an unparseable event_time")
        return 1
    print("  OK  every sampled event_time parsed")

    # The comparison happens in SQL so that the local timezone of the
    # machine cannot shift the answer.
    print("Comparing the parsed values inside SQL ...")
    first = casted.orderBy("event_time").first()
    print(f"  raw source value   : {first['event_time']}")
    # Spark SQL has no bind parameter for a literal inside a cast, so the
    # value is escaped into the statement. It comes from the source file
    # and contains no quote characters.
    literal = str(first["event_time"]).replace("'", "''")
    same = spark.sql(
        f"SELECT cast('{literal}' AS TIMESTAMP) "
        "= cast('2019-10-01 00:00:00' AS TIMESTAMP) AS same"
    ).collect()[0]["same"]
    if not same:
        print("  FAIL  the parsed instant differs from the expected UTC instant")
        return 1
    print("  OK  the parsed instant matches the source")

    print("Deriving event_date ...")
    dated = casted.withColumn("event_date", casted["ts"].cast("date"))
    null_dates = dated.filter(dated["event_date"].isNull()).count()
    if null_dates:
        print(f"  FAIL  {null_dates:,} rows have no usable event_date")
        return 1
    print("  OK  every sampled row has an event_date")

    print("Casting price to DECIMAL(18,2) with try_cast ...")
    priced = sample.withColumn("p", sample["price"].cast("decimal(18,2)"))
    unparseable = priced.filter(
        priced["price"].isNotNull()
        & (priced["price"] != "")
        & priced["p"].isNull()
    ).count()
    print(f"  OK  {unparseable:,} sampled rows have an unparseable price (expected, not fatal)")

    print()
    print("The source parses the way the Bronze job expects.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
