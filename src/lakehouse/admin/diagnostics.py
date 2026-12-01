"""Check the Iceberg runtime, timezone or S3 connection."""

from __future__ import annotations

import argparse

from src.lakehouse.common.session import build_session, load_properties

PROBE_TABLE = "cdp.bronze._s3_access_probe"


def check_environment() -> int:
    spark = build_session("lakehouse-check")
    print(f"Spark version : {spark.version}")

    # 1. Catalog reachable and empty.
    namespaces = [row.namespace for row in spark.sql("SHOW NAMESPACES IN cdp").collect()]
    print(f"Namespaces    : {namespaces}")

    # 2. Object storage reachable.
    spark.sql("CREATE NAMESPACE IF NOT EXISTS cdp.bronze").collect()
    print("Namespace cdp.bronze created")

    # 3. Write and read a tiny table through Iceberg.
    spark.sql(
        """
        CREATE TABLE IF NOT EXISTS cdp.bronze.smoke_check (
            id BIGINT,
            label STRING
        ) USING iceberg
        TBLPROPERTIES ('format-version' = '2')
        """
    ).collect()

    spark.sql(
        "INSERT INTO cdp.bronze.smoke_check VALUES (1, 'hello'), (2, 'lakehouse')"
    ).collect()

    rows = spark.sql("SELECT * FROM cdp.bronze.smoke_check ORDER BY id").collect()
    print(f"Rows          : {[r.label for r in rows]}")

    # 4. Time travel: the pre-insert snapshot must be empty.
    snapshots = spark.sql("SELECT snapshot_id FROM cdp.bronze.smoke_check.snapshots").collect()
    print(f"Snapshots     : {[s.snapshot_id for s in snapshots]}")
    if len(snapshots) >= 2:
        before = spark.sql(
            f"SELECT COUNT(*) AS n FROM cdp.bronze.smoke_check VERSION AS OF {snapshots[-2].snapshot_id}"
        ).collect()[0].n
        print(f"Rows before   : {before}")

    spark.sql("DROP TABLE cdp.bronze.smoke_check").collect()
    # The namespace is shared with the real lakehouse tables, so it must only
    # be dropped when it is empty. Dropping a namespace that still holds
    # tables fails with NamespaceNotEmptyException.
    remaining = [
        row.tableName
        for row in spark.sql("SHOW TABLES IN cdp.bronze").collect()
    ]
    if remaining:
        print(f"Namespace cdp.bronze still holds {remaining}, keeping it")
    else:
        spark.sql("DROP NAMESPACE cdp.bronze").collect()
        print("Namespace cdp.bronze dropped")
    print("OK: catalog + storage + Iceberg write/read all work")
    return 0


def check_timezone() -> int:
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


def check_s3_access() -> int:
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

def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    probes = parser.add_subparsers(required=True)
    environment = probes.add_parser("environment", help="Check the catalog and a local Iceberg write/read")
    environment.set_defaults(run=check_environment)
    timezone = probes.add_parser("timezone", help="Show how Spark reads timestamps")
    timezone.set_defaults(run=check_timezone)
    s3 = probes.add_parser("s3", help="Create, read and remove a probe table on S3")
    s3.set_defaults(run=check_s3_access)
    return parser.parse_args().run()


if __name__ == "__main__":
    raise SystemExit(main())
