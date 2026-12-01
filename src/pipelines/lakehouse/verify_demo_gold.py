"""Trace one generated website order and its Snowplow events to Gold."""

from __future__ import annotations

import argparse
import json
import sys
from decimal import Decimal
from pathlib import Path

from pyspark.sql import functions as F

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lakehouse.session import build_session  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path, help="ground-truth.json from the website generator")
    args = parser.parse_args()
    manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    orders, customers = manifest["orders"], manifest["customers"]
    if len(orders) != 1 or len(customers) != 1:
        parser.error("generate a journey with one customer and one order (use --users 2)")
    order, customer = orders[0], customers[0]
    order_id, customer_id, session_id = order["order_id"], customer["customer_id"], customer["session_id"]
    order_amount = Decimal(str(order["total_price"]))
    expected_events = {event["event_id"]: event for event in manifest["events"]}
    expected_session_events = sum(event["session_id"] == session_id for event in expected_events.values())

    spark = build_session("verify-demo-gold")
    bronze_web = spark.table("cdp.bronze.web_events").where(F.col("run_id") == manifest["run_id"])
    silver_web = spark.table("cdp.silver.web_events").where(F.col("run_id") == manifest["run_id"])
    bronze_ids = [row.event_id for row in bronze_web.select("event_id").collect()]
    silver_events = silver_web.select("event_id", "event_name", "session_id", "customer_id", "identity_status").collect()
    silver_events_match = len(silver_events) == len(expected_events) and {
        row.event_id: (row.event_name, row.session_id, row.customer_id, row.identity_status) for row in silver_events
    } == {
        event_id: (event["event_name"], event["session_id"], event["customer_id"],
                   "authenticated" if event["customer_id"] else "anonymous")
        for event_id, event in expected_events.items()
    }

    cdc = spark.table("cdp.silver.business_cdc")
    links = cdc.where(
        (F.col("source_table") == "identity_links") & (F.col("link_id") == customer["link_id"])
        & (F.col("customer_id") == customer_id) & (F.col("session_id") == session_id)
        & (F.col("evidence") == "authenticated_login") & ~F.col("is_deleted")
    ).count()
    orders_cdc = cdc.where((F.col("source_table") == "orders") & (F.col("order_id") == order_id)).collect()
    transactions = spark.table("cdp.gold.transaction").where(F.col("order_id") == order_id).collect()
    funnel = spark.table("cdp.gold.session_funnel").where(F.col("session_id") == session_id).collect()
    profiles = spark.table("cdp.gold.customer_360").where(F.col("customer_id") == customer_id).collect()

    checks = {
        "Snowplow event IDs reached Bronze once": sorted(bronze_ids) == sorted(expected_events),
        "Silver preserved event names, session and authenticated identity": silver_events_match,
        "Silver CDC has the authenticated login proof": links == 1,
        "Silver CDC has the paid order": len(orders_cdc) == 1 and orders_cdc[0].status == order["status"],
        "Gold funnel has the checkout and observed purchase": len(funnel) == 1 and funnel[0].has_purchase
        and funnel[0].has_begin_checkout and funnel[0].event_count == expected_session_events,
        "Gold transaction matches the order and amount": len(transactions) == 1 and transactions[0].is_paid
        and transactions[0].customer_id == customer_id and transactions[0].status == order["status"]
        and transactions[0].total_price == order_amount and transactions[0].currency == order["currency"],
        "Gold Customer 360 links the session and paid order": len(profiles) == 1 and profiles[0].total_sessions == 1
        and profiles[0].total_orders == 1 and profiles[0].total_paid_amount == order_amount
        and profiles[0].identity_source == "postgres_business",
    }
    print(f"Journey: {manifest['run_id']} | order: {order_id} | {order['status']} {order_amount} {order['currency']}")
    for name, passed in checks.items():
        print(f"{'PASS' if passed else 'FAIL'}  {name}")
    print(f"{sum(checks.values())}/{len(checks)} checks passed")
    return 0 if all(checks.values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
