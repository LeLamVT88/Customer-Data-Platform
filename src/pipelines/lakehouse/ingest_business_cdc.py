"""Ingest business CDC into ``cdp.bronze.business_cdc``.

Two input modes:

``--mode kafka`` (default)
    Read the Debezium topics ``cdp.business.public.*``.

``--mode file``
    Read newline-delimited JSON records. Used to exercise the pipeline
    without the broker, and to replay a topic dump.

Both modes produce the same rows and the same dedup key
``(kafka_topic, kafka_partition, kafka_offset)``.

The CDC stream is append-only: a delete is a record with ``op = 'd'``, never
a physical row removal (contract P8).

Usage:
    .venv\\Scripts\\python.exe src/pipelines/lakehouse/ingest_business_cdc.py \\
        --mode file --source data/demo-cdc/business_cdc.jsonl --batch-id cdc-sample-v1
"""

from __future__ import annotations

import argparse
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lakehouse.session import build_session  # noqa: E402

BRONZE_TABLE = "cdp.bronze.business_cdc"
DEFAULT_BOOTSTRAP = "127.0.0.1:19092"

#: Business tables captured by Debezium.
BUSINESS_TABLES = ("customers", "products", "orders", "order_items", "identity_links")


def read_from_kafka(spark, bootstrap: str):
    """Read every Debezium business topic."""
    topics = [f"cdp.business.public.{table}" for table in BUSINESS_TABLES]
    raw = (
        spark.read.format("kafka")
        .option("kafka.bootstrap.servers", bootstrap)
        .option("subscribe", ",".join(topics))
        .option("startingOffsets", "earliest")
        .option("endingOffsets", "latest")
        .option("failOnDataLoss", "false")
        .load()
    )
    return raw.withColumn("value", F.col("value").cast("string"))


def read_from_file(spark, source: str):
    """Read newline-delimited JSON records."""
    path = Path(source)
    files = sorted(str(p) for p in path.glob("*.jsonl")) if path.is_dir() else [str(path)]
    if not files:
        raise FileNotFoundError(f"No JSONL files under {source}")
    return spark.read.text(files).withColumn("value", F.col("value"))


def main() -> int:
    parser = argparse.ArgumentParser(description="Ingest business CDC into the Bronze layer.")
    parser.add_argument("--mode", choices=("kafka", "file"), default="kafka")
    parser.add_argument("--source", default=None, help="JSONL file or directory (file mode)")
    parser.add_argument("--bootstrap", default=DEFAULT_BOOTSTRAP)
    parser.add_argument("--batch-id", default=None)
    parser.add_argument("--table", default=BRONZE_TABLE)
    args = parser.parse_args()

    from pyspark.sql import functions as F
    from pyspark.sql.types import (
        StringType,
        StructField,
        StructType,
        TimestampType,
    )

    batch_id = args.batch_id or f"cdc-{datetime.now(timezone.utc):%Y%m%dT%H%M%S}"
    spark = build_session("ingest-business-cdc")

    if args.mode == "kafka":
        raw = read_from_kafka(spark, args.bootstrap)
        kafka_topic = F.col("topic")
        kafka_partition = F.col("partition")
        kafka_offset = F.col("offset")
        kafka_timestamp = F.col("timestamp")
    else:
        if not args.source:
            parser.error("--source is required in file mode")
        raw = read_from_file(spark, args.source)
        # The coordinates travel inside the record in file mode.
        kafka_topic = F.get_json_object(F.col("value"), "$.kafka_topic")
        kafka_partition = F.get_json_object(F.col("value"), "$.kafka_partition").cast("int")
        kafka_offset = F.get_json_object(F.col("value"), "$.kafka_offset").cast("long")
        kafka_timestamp = (
            F.get_json_object(F.col("value"), "$.kafka_timestamp").cast("long") / 1000
        ).cast(TimestampType())

    # The Debezium envelope: {schema, payload:{before, after, source:{...}, op}}.
    envelope = F.from_json(
        F.col("value"),
        StructType([
            StructField("payload", StructType([
                StructField("before", StringType()),
                StructField("after", StringType()),
                StructField("op", StringType()),
                StructField("ts_ms", StringType()),
                StructField("source", StructType([
                    StructField("table", StringType()),
                    StructField("ts_ms", StringType()),
                    StructField("lsn", StringType()),
                    StructField("txId", StringType()),
                    StructField("snapshot", StringType()),
                ])),
            ])),
        ]),
    )

    parsed = raw.select(
        kafka_topic.alias("kafka_topic"),
        kafka_partition.alias("kafka_partition"),
        kafka_offset.alias("kafka_offset"),
        kafka_timestamp.alias("kafka_timestamp"),
        F.col("value"),
    ).withColumn("payload", envelope["payload"])

    parsed = parsed.withColumn(
        "source_table", F.coalesce(F.col("payload.source.table"), F.lit("unknown"))
    ).withColumn(
        "op", F.col("payload.op")
    ).withColumn(
        "before_image", F.col("payload.before")
    ).withColumn(
        "after_image", F.col("payload.after")
    ).withColumn(
        "change_ts", (F.col("payload.source.ts_ms").cast("long") / 1000).cast(TimestampType())
    ).withColumn(
        "change_ts_ms", F.col("payload.source.ts_ms").cast("long")
    ).withColumn(
        "source_lsn", F.col("payload.source.lsn").cast("long")
    ).withColumn(
        "tx_id", F.col("payload.source.txId").cast("string")
    )

    # A tombstone: the after image is null. Debezium sends op = 'd' for it.
    parsed = parsed.withColumn(
        "op",
        F.when(
            F.col("after_image").isNull() & F.col("op").isNotNull(),
            F.lit("d"),
        ).otherwise(F.col("op")),
    ).withColumn(
        # P8: a snapshot read is not the same thing as a change.
        "op_category",
        F.when(F.col("op") == F.lit("r"), F.lit("snapshot")).otherwise(F.lit("change")),
    )

    # The primary key of the record. It lives in the after image, or in the
    # before image for a delete.
    key_source = F.coalesce(F.col("after_image"), F.col("before_image"))
    parsed = parsed.withColumn(
        "primary_key",
        F.map_from_entries(
            F.array(
                F.struct(F.lit("link_id").alias("key"),
                         F.get_json_object(key_source, "$.link_id").alias("value")),
                F.struct(F.lit("customer_id").alias("key"),
                         F.get_json_object(key_source, "$.customer_id").alias("value")),
                F.struct(F.lit("order_id").alias("key"),
                         F.get_json_object(key_source, "$.order_id").alias("value")),
                F.struct(F.lit("product_id").alias("key"),
                         F.get_json_object(key_source, "$.product_id").alias("value")),
            )
        ),
    ).withColumn(
        # A map with null values is not usable as a key. Drop the entries
        # that do not apply to this table.
        "primary_key",
        F.map_from_entries(
            F.filter(
                F.map_entries(F.col("primary_key")),
                lambda entry: entry["value"].isNotNull(),
            )
        ),
    )

    parsed = parsed.withColumn(
        "event_date", F.to_date(F.col("change_ts"))
    ).withColumn(
        "source_system", F.lit("postgres_business")
    ).withColumn(
        "ingested_at", F.current_timestamp()
    ).withColumn(
        "batch_id", F.lit(batch_id)
    )

    final = parsed.select(
        F.col("source_table"),
        F.col("op"),
        F.col("op_category"),
        F.col("primary_key"),
        F.col("before_image"),
        F.col("after_image"),
        F.col("change_ts"),
        F.col("change_ts_ms"),
        F.col("source_lsn"),
        F.col("tx_id"),
        F.col("event_date"),
        F.col("kafka_topic"),
        F.col("kafka_partition"),
        F.col("kafka_offset"),
        F.col("kafka_timestamp"),
        F.col("source_system"),
        F.col("ingested_at"),
        F.col("batch_id"),
    )

    null_dates = final.filter(F.col("event_date").isNull()).count()
    if null_dates:
        print(f"WARNING: {null_dates} records have no usable change_ts", file=sys.stderr)

    total = final.count()
    print(f"Batch    : {batch_id}")
    print(f"Mode     : {args.mode}")
    print(f"Rows read: {total}")

    final.writeTo(args.table).overwrite(F.col("batch_id") == F.lit(batch_id))

    in_table = spark.sql(f"SELECT COUNT(*) AS n FROM {args.table}").collect()[0].n
    for_batch = spark.sql(
        f"SELECT COUNT(*) AS n FROM {args.table} WHERE batch_id = '{batch_id}'"
    ).collect()[0].n
    print(f"Rows in table       : {in_table}")
    print(f"Rows for this batch : {for_batch}")
    if for_batch != total:
        print(f"MISMATCH: read {total}, wrote {for_batch}", file=sys.stderr)
        return 1
    print("OK: the batch row count matches the source")
    return 0


if __name__ == "__main__":
    from pyspark.sql import functions as F  # noqa: E402

    raise SystemExit(main())
