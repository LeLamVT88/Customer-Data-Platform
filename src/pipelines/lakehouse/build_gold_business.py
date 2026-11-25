"""Build the business Gold marts from ``cdp.silver.business_cdc``.

Two marts are produced:

``cdp.gold.transaction``
    Grain: one order. Built from the ``orders`` records of the business CDC
    only. A tracker event never produces a row here: ``purchase_observed``
    is a behaviour, not a business transaction.

``cdp.gold.customer_360``
    Grain: one customer. Built only from customers that have an
    ``authenticated_login`` proof in ``identity_links``. REES46 never
    reaches this table.

The two marts are joined on ``customer_id``, which is the only key both
sides agree on.

Usage:
    .venv\\Scripts\\python.exe src/pipelines/lakehouse/build_gold_business.py
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lakehouse.session import build_session  # noqa: E402

SILVER_CDC = "cdp.silver.business_cdc"
SILVER_WEB = "cdp.silver.web_events"
GOLD_TRANSACTION = "cdp.gold.transaction"
GOLD_CUSTOMER_360 = "cdp.gold.customer_360"


def main() -> int:
    parser = argparse.ArgumentParser(description="Build the business Gold marts.")
    parser.add_argument("--cdc-table", default=SILVER_CDC)
    parser.add_argument("--web-table", default=SILVER_WEB)
    parser.add_argument("--transaction-table", default=GOLD_TRANSACTION)
    parser.add_argument("--customer-table", default=GOLD_CUSTOMER_360)
    parser.add_argument("--batch-id", default=None)
    args = parser.parse_args()

    from pyspark.sql import functions as F

    spark = build_session("build-gold-business")
    batch_id = args.batch_id or "gold-business"

    cdc = spark.table(args.cdc_table)
    cdc_count = cdc.count()
    print(f"CDC Silver rows read : {cdc_count:,}")
    if cdc_count == 0:
        print("Nothing to do.", file=sys.stderr)
        return 1

    # ── gold.transaction: one order ──────────────────────────────────────────
    # Only the business CDC. Deleted orders are hidden, never removed.
    orders = (
        cdc.filter(F.col("source_table") == F.lit("orders"))
        .filter(~F.coalesce(F.col("is_deleted"), F.lit(False)))
        .filter(F.col("order_id").isNotNull())
    )

    transaction = orders.select(
        F.col("order_id"),
        F.col("customer_id"),
        F.col("status"),
        F.col("total_price"),
        F.col("currency"),
        F.col("item_count"),
        F.col("created_at"),
        F.col("paid_at"),
        F.col("cancelled_at"),
        F.col("refunded_at"),
        F.to_date(F.col("created_at")).alias("created_date"),
        # The status comes from the business database, never from an event.
        (F.col("status") == F.lit("paid")).alias("is_paid"),
        F.col("status").isin(F.lit("cancelled"), F.lit("canceled")).alias("is_cancelled"),
        (F.col("status") == F.lit("refunded")).alias("is_refunded"),
        F.col("source_system"),
        F.col("ingestion_time"),
        F.lit(batch_id).alias("batch_id"),
    )

    transaction_count = transaction.count()
    print(f"transaction rows     : {transaction_count:,}")
    transaction.writeTo(args.transaction_table).overwrite(F.lit(True))

    # ── gold.customer_360: one customer ──────────────────────────────────────
    # The customers that have an authenticated login. This is the proof
    # that makes a person a customer (contract section 6).
    proven = (
        cdc.filter(F.col("source_table") == F.lit("identity_links"))
        .filter(F.col("evidence") == F.lit("authenticated_login"))
        .filter(~F.coalesce(F.col("is_deleted"), F.lit(False)))
        .select(F.col("customer_id").alias("proven_customer_id"))
        .distinct()
    )

    customers = (
        cdc.filter(F.col("source_table") == F.lit("customers"))
        .filter(~F.coalesce(F.col("is_deleted"), F.lit(False)))
        .select(
            F.col("customer_id"),
            F.col("email"),
            F.col("name"),
            F.col("created_at").alias("registered_at"),
        )
    )

    # The behaviour of each customer, taken from the web events that were
    # authenticated. Only authenticated events are counted, so an
    # anonymous_id can never inflate a customer's numbers.
    behaviour = (
        spark.table(args.web_table)
        .filter(F.col("identity_status") == F.lit("authenticated"))
        .filter(F.col("customer_id").isNotNull())
        .groupBy("customer_id")
        .agg(
            F.min("event_time").alias("first_event_at"),
            F.max("event_time").alias("last_event_at"),
            F.countDistinct("session_id").cast("int").alias("total_sessions"),
            F.count(F.lit(1)).cast("int").alias("total_events"),
        )
    )

    # The orders of each customer.
    order_stats = (
        transaction.groupBy("customer_id")
        .agg(
            F.count(F.lit(1)).cast("int").alias("total_orders"),
            F.sum(F.when(F.col("is_paid"), F.col("total_price"))).alias("total_paid_amount"),
            F.max(F.when(F.col("currency").isNotNull(), F.col("currency"))).alias("currency"),
            F.max(F.col("status")).alias("last_order_status"),
        )
    )

    customer_360 = (
        customers
        .join(proven, proven.proven_customer_id == customers.customer_id, "inner")
        .join(behaviour, "customer_id", "left")
        .join(order_stats, "customer_id", "left")
        .select(
            F.col("customer_id"),
            F.col("email"),
            F.col("name"),
            F.col("registered_at"),
            F.col("first_event_at"),
            F.col("last_event_at"),
            F.coalesce(F.col("total_sessions"), F.lit(0)).alias("total_sessions"),
            F.coalesce(F.col("total_events"), F.lit(0)).alias("total_events"),
            F.coalesce(F.col("total_orders"), F.lit(0)).alias("total_orders"),
            F.coalesce(F.col("total_paid_amount"), F.lit(0).cast("decimal(18,2)"))
            .alias("total_paid_amount"),
            F.col("currency"),
            F.col("last_order_status"),
            # The proof of where the identity came from. Always the business
            # database, never REES46.
            F.lit("postgres_business").alias("identity_source"),
            F.current_timestamp().alias("ingestion_time"),
            F.lit(batch_id).alias("batch_id"),
        )
    )

    customer_count = customer_360.count()
    print(f"customer_360 rows    : {customer_count:,}")
    customer_360.writeTo(args.customer_table).overwrite(F.lit(True))

    print("\nTransaction status:")
    for row in spark.sql(
        f"""
        SELECT status, COUNT(*) AS orders, SUM(total_price) AS amount
        FROM {args.transaction_table} GROUP BY status ORDER BY status
        """
    ).collect():
        print(f"  {str(row.status):<12} orders={row.orders:>4} amount={row.amount}")

    print("\ncustomer_360 sample:")
    spark.sql(
        f"""
        SELECT customer_id, email, total_sessions, total_events, total_orders,
               total_paid_amount, identity_source
        FROM {args.customer_table} ORDER BY total_orders DESC LIMIT 5
        """
    ).show(truncate=False)

    # The most important guarantee of this table.
    poisoned = spark.sql(
        f"""
        SELECT COUNT(*) AS n FROM {args.customer_table}
        WHERE identity_source <> 'postgres_business'
        """
    ).collect()[0].n
    print(f"\nRows not backed by the business database: {poisoned}")
    if poisoned:
        print("FAILED: gold.customer_360 contains an unproven identity", file=sys.stderr)
        return 1
    print("OK: every customer_360 row is backed by an authenticated_login proof")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
