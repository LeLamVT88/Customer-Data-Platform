"""List the batches in a Bronze table with their row counts.

Every ingestion carries a batch_id. The Bronze write replaces only the rows
of the batch being ingested, so a table can hold several batches at the same
time. This script makes the batches visible so a synthetic batch can be
purged once the real data has landed.

Usage:
    .venv\\Scripts\\python.exe src/pipelines/lakehouse/batch_report.py \\
        --table cdp.bronze.rees46_events
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lakehouse.session import build_session  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--table", required=True)
    args = parser.parse_args()

    spark = build_session("lakehouse-batch-report")

    total = spark.sql(f"SELECT COUNT(*) AS n FROM {args.table}").collect()[0].n
    print(f"Table : {args.table}")
    print(f"Rows  : {total:,}")
    print()

    rows = spark.sql(
        f"""
        SELECT batch_id,
               source_system,
               source_file,
               count(*)                AS rows,
               min(source_row_number)  AS first_row,
               max(source_row_number)  AS last_row
        FROM {args.table}
        GROUP BY batch_id, source_system, source_file
        ORDER BY rows DESC
        """
    ).collect()

    print(f"{'batch_id':<28} {'rows':>12}  {'first':>8}  {'last':>8}  source")
    for row in rows:
        print(
            f"{row['batch_id']:<28} {row['rows']:>12,}  "
            f"{row['first_row']:>8,}  {row['last_row']:>8,}  {row['source_file']}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
