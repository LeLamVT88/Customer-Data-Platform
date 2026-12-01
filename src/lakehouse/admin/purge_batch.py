"""Remove the rows of one batch from a Bronze table.

The Bronze write is idempotent per batch, so a re-run replaces only its own
rows. A test batch has to be removed explicitly, otherwise it stays in the
table forever.

Usage:
    .venv\\Scripts\\python.exe -m src.lakehouse.admin.purge_batch \\
        --table cdp.bronze.rees46_events --batch-id rees46-head-test
"""

from __future__ import annotations

import argparse

from src.lakehouse.common.session import build_session


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--table", required=True)
    parser.add_argument("--batch-id", required=True)
    args = parser.parse_args()

    spark = build_session("lakehouse-purge-batch")

    before = spark.sql(f"SELECT COUNT(*) AS n FROM {args.table}").collect()[0].n
    target = spark.sql(
        f"SELECT COUNT(*) AS n FROM {args.table} WHERE batch_id = '{args.batch_id}'"
    ).collect()[0].n
    print(f"Table   : {args.table}")
    print(f"Batch   : {args.batch_id}")
    print(f"Rows    : {before:,} total, {target:,} in the batch")
    if target == 0:
        print("Nothing to remove.")
        return 0

    spark.sql(
        f"DELETE FROM {args.table} WHERE batch_id = '{args.batch_id}'"
    ).collect()

    after = spark.sql(f"SELECT COUNT(*) AS n FROM {args.table}").collect()[0].n
    print(f"Rows    : {after:,} after the purge")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
