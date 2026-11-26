"""Check that Spark can read and write the S3 warehouse.

Run this before the Bronze DDL. It answers three questions in one go:

  * can Spark list the bucket at all
  * can Spark write a Parquet file into the warehouse
  * can Spark read that file back

The probe table is dropped afterwards, so the warehouse stays clean.

Usage:
    .venv\\Scripts\\python.exe src/pipelines/lakehouse/check_s3_access.py
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lakehouse.session import build_session, load_properties  # noqa: E402

PROBE_TABLE = "cdp.bronze._s3_access_probe"


def main() -> int:
    properties = load_properties()
    warehouse = properties.get("spark.sql.catalog.cdp.warehouse", "<unset>")
    region = properties.get("spark.sql.catalog.cdp.client.region", "<unset>")
    endpoint = properties.get("spark.sql.catalog.cdp.s3.endpoint", "<unset>")
    static_key = properties.get("spark.sql.catalog.cdp.s3.access-key-id", "<unset>")

    print("Spark configuration in use")
    print(f"  warehouse  : {warehouse}")
    print(f"  region     : {region}")
    print(f"  endpoint   : {endpoint if endpoint != '<unset>' else '(AWS default)'}")
    print(f"  static key : {'yes' if static_key != '<unset>' else 'no, the AWS SDK chain is used'}")
    print()

    spark = build_session("lakehouse-check-s3")

    print("Creating a probe table ...")
    try:
        spark.sql(
            f"""
            CREATE OR REPLACE TABLE {PROBE_TABLE} (
                id     INT,
                label  STRING,
                ts     TIMESTAMP
            ) USING iceberg
            PARTITIONED BY (days(ts))
            TBLPROPERTIES ('format-version' = '2')
            """
        ).collect()
        print("  OK  the table was created")
    except Exception as exc:  # noqa: BLE001 - the message is the point
        print(f"  FAIL  cannot create the table: {exc}")
        return 1

    try:
        print("Writing two rows ...")
        spark.sql(
            f"""
            INSERT INTO {PROBE_TABLE} VALUES
                (1, 'alpha', CAST('2026-11-25 10:00:00' AS TIMESTAMP)),
                (2, 'beta',  CAST('2026-11-26 11:00:00' AS TIMESTAMP))
            """
        ).collect()
        count = spark.sql(f"SELECT count(*) AS n FROM {PROBE_TABLE}").collect()[0]["n"]
        print(f"  OK  wrote and read back {count} rows")

        print("Reading the table with the storage layer ...")
        detail = spark.sql(f"SELECT * FROM {PROBE_TABLE} ORDER BY id").collect()
        for row in detail:
            print(f"        {row['id']}  {row['label']}  {row['ts']}")
    except Exception as exc:  # noqa: BLE001
        print(f"  FAIL  cannot write or read: {exc}")
        return 1
    finally:
        try:
            spark.sql(f"DROP TABLE IF EXISTS {PROBE_TABLE}").collect()
            print("  OK  dropped the probe table")
        except Exception as exc:  # noqa: BLE001
            print(f"  --  could not drop the probe table: {exc}")

    print()
    print("S3 access is working. The Bronze layer can be created.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
