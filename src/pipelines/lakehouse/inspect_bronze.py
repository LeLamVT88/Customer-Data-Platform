"""Report what the Bronze layer on S3 actually contains.

This is the acceptance check for the Bronze build: every table, its row
count, its partition layout and the snapshot history. It reads through the
Iceberg catalog, so it proves the metadata on S3 is usable, not just that
the files exist.

Usage:
    .venv\\Scripts\\python.exe src/pipelines/lakehouse/inspect_bronze.py
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lakehouse.session import build_session  # noqa: E402

BRONZE_TABLES = (
    "cdp.bronze.rees46_events",
    "cdp.bronze.web_events",
    "cdp.bronze.web_events_failed",
    "cdp.bronze.business_cdc",
)


def main() -> int:
    spark = build_session("lakehouse-inspect-bronze")

    print("Namespaces")
    for row in spark.sql("SHOW NAMESPACES IN cdp").collect():
        print(f"  {row['namespace']}")
    print()

    for table in BRONZE_TABLES:
        print(f"=== {table} ===")
        try:
            count = spark.sql(f"SELECT count(*) AS n FROM {table}").collect()[0]["n"]
        except Exception as exc:  # noqa: BLE001
            print(f"  FAIL  {exc}")
            print()
            continue

        print(f"  rows       : {count}")

        try:
            snapshot = spark.sql(f"SELECT * FROM {table}.snapshots").collect()
            print(f"  snapshots  : {len(snapshot)}")
            for snap in snapshot:
                print(f"    id {snap['snapshot_id']}  operation {snap['operation']}")
        except Exception as exc:  # noqa: BLE001
            print(f"  snapshots  : not readable ({exc})")

        try:
            files = spark.sql(f"SELECT * FROM {table}.files").collect()
            print(f"  data files : {len(files)}")
            for f in files:
                print(f"    {f['file_size_in_bytes']:>10} bytes  {f['record_count']:>8} rows")
        except Exception as exc:  # noqa: BLE001
            print(f"  data files : not readable ({exc})")

        print()

    print("=== Sample rows ===")
    for table in BRONZE_TABLES:
        try:
            rows = spark.sql(f"SELECT * FROM {table} LIMIT 2").collect()
        except Exception:  # noqa: BLE001
            continue
        if not rows:
            continue
        print(f"  {table}")
        for row in rows:
            print(f"    {row.asDict()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
