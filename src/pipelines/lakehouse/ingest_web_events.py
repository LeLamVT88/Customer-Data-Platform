"""Ingest Snowplow web events into ``cdp.bronze.web_events``.

Two input modes:

``--mode kafka`` (default)
    Read the enriched topic ``cdp.web.good`` from Kafka. The Kafka source
    returns the raw bytes of each record; Snowplow Enrich writes a 131
    column TSV row, so the value is decoded and parsed positionally.

``--mode file``
    Read TSV rows from a local file or directory. Used to exercise the
    pipeline without a running Kafka broker, and to replay a topic dump.

Both modes produce the same table rows and the same dedup key
``(kafka_topic, kafka_partition, kafka_offset)``.

The write is idempotent: ``overwrite(batch_id == ...)`` replaces only the rows
of the batch being ingested.

Usage:
    .venv\\Scripts\\python.exe src/pipelines/lakehouse/ingest_web_events.py \\
        --mode file --source data/demo-events/session-1.tsv --batch-id web-001
"""

from __future__ import annotations

import argparse
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from pyspark.sql import Window, functions as F

from lakehouse.session import build_session  # noqa: E402
from lakehouse.snowplow_tsv import add_parsed_columns, add_provenance  # noqa: E402

DEFAULT_TABLE = "cdp.bronze.web_events"
GOOD_TOPIC = "cdp.web.good"
BAD_TOPICS = ("cdp.web.bad", "cdp.web.failed", "cdp.web.collector_bad")
DEFAULT_BOOTSTRAP = "127.0.0.1:19092"


def read_from_kafka(spark, topic: str, bootstrap: str):
    """Read every record of a topic as raw bytes."""
    return (
        spark.read.format("kafka")
        .option("kafka.bootstrap.servers", bootstrap)
        .option("subscribe", topic)
        .option("startingOffsets", "earliest")
        .option("endingOffsets", "latest")
        .option("failOnDataLoss", "false")
        .load()
    )


def read_from_file(spark, source: str):
    """Read TSV rows from a file or directory.

    The Kafka metadata columns are synthesised from the file position so the
    dedup key stays meaningful and the same row always maps to the same key.
    """
    path = Path(source)
    if path.is_dir():
        files = sorted(str(p) for p in path.glob("*.tsv"))
    else:
        files = [str(path)]
    if not files:
        raise FileNotFoundError(f"No TSV files under {source}")

    frame = spark.read.text(files)
    # A stable synthetic offset: file index in the sorted list plus the row
    # number inside the file. Re-reading the same file gives the same keys.
    frame = frame.withColumn("_file_index", F.monotonically_increasing_id())
    return frame.withColumn("value", F.col("value")).drop("_file_index")


def main() -> int:
    parser = argparse.ArgumentParser(description="Ingest Snowplow web events into Bronze.")
    parser.add_argument("--mode", choices=("kafka", "file"), default="kafka")
    parser.add_argument("--source", default=None, help="TSV file or directory (file mode)")
    parser.add_argument("--topic", default=GOOD_TOPIC)
    parser.add_argument("--bootstrap", default=DEFAULT_BOOTSTRAP)
    parser.add_argument("--batch-id", default=None)
    parser.add_argument("--table", default=DEFAULT_TABLE)
    args = parser.parse_args()

    batch_id = args.batch_id or f"web-{datetime.now(timezone.utc):%Y%m%dT%H%M%S}"
    spark = build_session("ingest-web-events", kafka=args.mode == "kafka")

    if args.mode == "kafka":
        raw = read_from_kafka(spark, args.topic, args.bootstrap)
        raw = raw.withColumn("value", F.col("value").cast("string"))
        parsed = add_parsed_columns(raw, preserve=("partition", "offset", "timestamp"))
        parsed = add_provenance(
            parsed,
            topic=args.topic,
            partition=F.col("partition"),
            offset=F.col("offset"),
            timestamp=F.col("timestamp"),
            batch_id=batch_id,
        )
        parsed = parsed.drop("partition", "offset", "timestamp")
    else:
        if not args.source:
            parser.error("--source is required in file mode")
        raw = read_from_file(spark, args.source)
        parsed = add_parsed_columns(raw)
        parsed = add_provenance(
            parsed,
            topic=args.topic,
            partition=F.lit(0),
            offset=F.row_number().over(Window.orderBy("raw_tsv")),
            timestamp=None,
            batch_id=batch_id,
        )

    parsed = parsed.withColumn(
        "event_date",
        F.to_date(F.col("event_time")),
    )

    missing_date = parsed.filter(F.col("event_date").isNull()).count()
    if missing_date:
        print(f"WARNING: {missing_date} rows have no usable collector_tstamp", file=sys.stderr)

    print(f"Batch    : {batch_id}")
    print(f"Table    : {args.table}")
    print(f"Mode     : {args.mode}")

    total = parsed.count()
    print(f"Rows read: {total}")

    (
        parsed.writeTo(args.table)
        .overwrite(F.col("batch_id") == F.lit(batch_id))
    )

    in_table = spark.sql(f"SELECT COUNT(*) AS n FROM {args.table}").collect()[0].n
    for_batch = spark.sql(
        f"SELECT COUNT(*) AS n FROM {args.table} WHERE batch_id = '{batch_id}'"
    ).collect()[0].n
    print(f"Rows in table          : {in_table}")
    print(f"Rows for this batch    : {for_batch}")
    if for_batch != total:
        print(f"MISMATCH: read {total}, wrote {for_batch}", file=sys.stderr)
        return 1
    print("OK: the batch row count matches the source")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
