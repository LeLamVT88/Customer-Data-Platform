"""Verify the Snowplow TSV parser against a synthetic enriched row.

The row is built exactly the way Snowplow Enrich writes it: 131 tab
separated fields, no header, with the ``contexts`` and ``unstruct_event``
fields holding nested JSON.
"""
from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

UTC = timezone.utc

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lakehouse.session import build_session  # noqa: E402
from lakehouse.snowplow_tsv import SNOWPLOW_TSV_COLUMNS, add_parsed_columns  # noqa: E402

UNSTRUCT = json.dumps({
    "schema": "iglu:com.snowplowanalytics.snowplow/unstruct_event/jsonschema/1-0-0",
    "data": {
        "schema": "iglu:com.cdp.demo/purchase_observed/jsonschema/1-0-1",
        "data": {
            "cart_id": "cart-9",
            "items": [{"product_id": "p001", "quantity": 2, "price": "19.99", "currency": "EUR"}],
            "total_price": "39.98",
            "currency": "EUR",
            "order_id": "order-77",
        },
    },
})

CONTEXTS = json.dumps({
    "schema": "iglu:com.snowplowanalytics.snowplow/contexts/jsonschema/1-0-0",
    "data": [
        {"schema": "iglu:com.cdp.demo/source/jsonschema/1-0-0",
         "data": {"run_id": "run-1", "anonymous_id": "anon-1", "persona": "lina"}},
        {"schema": "iglu:com.cdp.demo/session/jsonschema/1-0-0",
         "data": {"session_id": "sess-1"}},
    ],
})


def build_row() -> str:
    row = {name: "" for name in SNOWPLOW_TSV_COLUMNS}
    row.update({
        "app_id": "cdp-demo",
        "platform": "web",
        "etl_tstamp": "2026-11-19 12:00:00",
        "collector_tstamp": "2026-11-19 11:59:59",
        "dvce_created_tstamp": "2026-11-19 11:59:58",
        "event": "ue",
        "event_id": "3f2b1c9e-0000-4000-8000-000000000000",
        "txn_id": "1",
        "name_tracker": "cdpDemoBot",
        "v_tracker": "py-1.0.0",
        "user_id": "user-42",
        "user_ipaddress": "127.0.0.1",
        "domain_userid": "user-42",
        "domain_sessionidx": "1",
        "page_url": "https://demo.local/checkout",
        "page_title": "Checkout",
        "page_referrer": "https://demo.local/cart",
        "contexts": CONTEXTS,
        "unstruct_event": UNSTRUCT,
        "useragent": "Mozilla/5.0",
        "br_name": "Chrome",
        "br_family": "Chrome",
        "br_version": "120",
        "os_name": "Windows",
        "os_family": "Windows",
        "dvce_type": "desktop",
        "dvce_ismobile": "0",
        "domain_sessionid": "sess-1",
        "derived_tstamp": "2026-11-19 12:00:01",
        "event_vendor": "com.cdp.demo",
        "event_name": "purchase_observed",
        "event_format": "jsonschema",
        "event_version": "1-0-1",
        "true_tstamp": "2026-11-19 12:00:02",
    })
    return "\t".join(row[name] for name in SNOWPLOW_TSV_COLUMNS)


def main() -> int:
    spark = build_session("probe-snowplow-parser")
    spark.createDataFrame([(build_row(),)], "value string").createOrReplaceTempView("raw")

    parsed = add_parsed_columns(spark.table("raw"))
    parsed.createOrReplaceTempView("parsed")
    row = parsed.select("*").collect()[0].asDict()

    print("\nParsed columns:")
    for key in sorted(row):
        value = str(row[key])
        if len(value) > 70:
            value = value[:70] + "..."
        print(f"  {key:<22} = {value}")

    print("\nAssertions:")
    # Compare epochs, not rendered strings: PySpark renders timestamps in the
    # Python process timezone, which is the OS timezone, not the session one.
    event_epoch = row["event_time"].timestamp() if row["event_time"] else None
    expected_epoch = datetime(
        2026, 11, 19, 11, 59, 59, tzinfo=UTC
    ).timestamp()
    checks = [
        ("event_id", row["event_id"] == "3f2b1c9e-0000-4000-8000-000000000000"),
        ("event_name", row["event_name"] == "purchase_observed"),
        ("event_version", row["event_version"] == "1-0-1"),
        ("event_schema", row["event_schema"] == "iglu:com.cdp.demo/purchase_observed/jsonschema/1-0-1"),
        ("event_time is 11:59:59 UTC", event_epoch == expected_epoch),
        ("anonymous_id", row["anonymous_id"] == "anon-1"),
        ("session_id", row["session_id"] == "sess-1"),
        ("run_id", row["run_id"] == "run-1"),
        ("persona", row["persona"] == "lina"),
        ("customer_id is NULL", row["customer_id"] is None),
        ("payload has total_price", "39.98" in (row["payload"] or "")),
        ("payload has order_id", "order-77" in (row["payload"] or "")),
        ("contexts kept raw", "com.cdp.demo/session" in (row["contexts"] or "")),
        ("browser_name", row["browser_name"] == "Chrome"),
        ("device_type", row["device_type"] == "desktop"),
    ]
    failed = 0
    for name, ok in checks:
        print(f"  {'PASS' if ok else 'FAIL'}  {name}")
        failed += 0 if ok else 1

    print(f"\n{len(checks) - failed}/{len(checks)} checks passed")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
