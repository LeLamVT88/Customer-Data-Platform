"""Remove the data files that Iceberg no longer references.

A rewrite or a delete leaves the old Parquet files in the bucket. The
catalog stops pointing at them, but the bytes stay in S3 and cost money.

This script compares the files the catalog knows about with the files that
are actually in the bucket and deletes the difference. It only ever removes
files that no live snapshot references, so it cannot destroy data.

Usage:
    .venv\\Scripts\\python.exe src/pipelines/lakehouse/purge_orphan_files.py \\
        --table cdp.bronze.rees46_events --dry-run
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lakehouse.session import build_session, load_properties  # noqa: E402


def referenced_keys(spark, table: str) -> set[str]:
    """Return the S3 keys the catalog references for one table."""
    keys = set()
    for row in spark.sql(f"SELECT file_path FROM {table}.files").collect():
        path = row["file_path"]
        if path.startswith("s3://"):
            _, _, key = path[len("s3://"):].partition("/")
            keys.add(key)
    return keys


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--table", required=True, help="For example cdp.bronze.rees46_events")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    spark = build_session("lakehouse-purge-orphans")
    warehouse = load_properties()["spark.sql.catalog.cdp.warehouse"]
    bucket, _, prefix = warehouse[len("s3://"):].partition("/")
    _, namespace, table = args.table.split(".")
    data_prefix = f"{prefix}/{namespace}/{table}/data/"

    referenced = referenced_keys(spark, args.table)

    import boto3  # type: ignore[import-not-found]

    client = boto3.client("s3")
    paginator = client.get_paginator("list_objects_v2")
    present = set()
    for page in paginator.paginate(Bucket=bucket, Prefix=data_prefix):
        for item in page.get("Contents", []):
            present.add(item["Key"])

    orphans = sorted(present - referenced)

    print(f"Table      : {args.table}")
    print(f"Bucket     : s3://{bucket}/{data_prefix}")
    print(f"Referenced : {len(referenced)} data file(s)")
    print(f"Present    : {len(present)} data file(s)")
    print(f"Orphans    : {len(orphans)}")
    for key in orphans:
        print(f"  {key}")

    if not orphans:
        print("Nothing to remove.")
        return 0

    if args.dry_run:
        print()
        print("Dry run, nothing was deleted.")
        return 0

    print()
    for key in orphans:
        client.delete_object(Bucket=bucket, Key=key)
        print(f"  deleted {key}")

    print()
    print(f"Removed {len(orphans)} orphan file(s).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
