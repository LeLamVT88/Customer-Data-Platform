"""Build the behaviour Gold marts from ``cdp.silver.web_events``.

Two marts are produced:

``cdp.gold.user_behavior``
    Grain: one identity x one day. The identity is the ``customer_id`` when
    the event is authenticated, and the ``anonymous_id`` otherwise. Both live
    in the ``identity_id`` column, and ``identity_type`` says which one it
    is. Merging them into one column would fuse different people into one
    row.

``cdp.gold.session_funnel``
    Grain: one session.

Both marts count behaviour. ``purchase_observed`` is a tracker event, so it
is counted as behaviour and never as revenue.

Usage:
    .venv\\Scripts\\python.exe src/pipelines/lakehouse/build_gold_behavior.py
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lakehouse.session import build_session  # noqa: E402

SILVER_WEB = "cdp.silver.web_events"
GOLD_BEHAVIOR = "cdp.gold.user_behavior"
GOLD_FUNNEL = "cdp.gold.session_funnel"


def count_if(event_name: str, alias: str):
    """Return a COUNT expression for one event name, with an alias.

    The count is a number of events, never a number of money.
    """
    from pyspark.sql import functions as F

    return F.sum(
        F.when(F.col("event_name") == F.lit(event_name), F.lit(1)).otherwise(F.lit(0))
    ).cast("int").alias(alias)


def main() -> int:
    parser = argparse.ArgumentParser(description="Build the behaviour Gold marts.")
    parser.add_argument("--silver-table", default=SILVER_WEB)
    parser.add_argument("--behavior-table", default=GOLD_BEHAVIOR)
    parser.add_argument("--funnel-table", default=GOLD_FUNNEL)
    parser.add_argument("--batch-id", default=None)
    args = parser.parse_args()

    from pyspark.sql import functions as F

    spark = build_session("build-gold-behavior")
    batch_id = args.batch_id or "gold-behavior"

    silver = spark.table(args.silver_table)
    silver_count = silver.count()
    print(f"Silver rows read : {silver_count:,}")
    if silver_count == 0:
        print("Nothing to do.", file=sys.stderr)
        return 1

    # ── The identity of a row ────────────────────────────────────────────────
    # An authenticated event belongs to the customer. Everything else
    # belongs to the anonymous browser, and only to it.
    identity_type = F.when(
        F.col("identity_status") == F.lit("authenticated"),
        F.lit("customer"),
    ).otherwise(
        F.lit("anonymous")
    )
    identity_id = F.when(
        F.col("identity_status") == F.lit("authenticated"),
        F.col("customer_id"),
    ).otherwise(
        F.col("anonymous_id"),
    )

    events = silver.withColumn("identity_type", identity_type).withColumn(
        "identity_id", identity_id
    )

    # ── user_behavior: one identity x one day ───────────────────────────────
    behavior = events.groupBy(
        F.col("identity_type"),
        F.col("identity_id"),
        F.to_date(F.col("event_time")).alias("behavior_date"),
    ).agg(
        F.max(F.when(F.col("identity_status") == F.lit("authenticated"),
                     F.col("customer_id"))).alias("customer_id"),
        F.max(F.when(F.col("identity_status") != F.lit("authenticated"),
                     F.col("anonymous_id"))).alias("anonymous_id"),
        F.countDistinct(F.col("session_id")).cast("int").alias("session_count"),
        F.count(F.lit(1)).cast("int").alias("event_count"),
        count_if("page_view", "page_views"),
        count_if("product_view", "product_views"),
        count_if("search", "searches"),
        count_if("add_to_cart", "add_to_cart"),
        count_if("remove_from_cart", "remove_from_cart"),
        count_if("begin_checkout", "begin_checkout"),
        count_if("purchase_observed", "purchase_observed"),
        count_if("cart_abandoned", "cart_abandoned"),
        count_if("wishlist_add", "wishlist_add"),
        F.countDistinct(F.col("product_id")).cast("int").alias("distinct_products"),
        F.countDistinct(F.col("search_query")).cast("int").alias("total_search_terms"),
        F.max("scroll_depth_percent").cast("int").alias("scroll_depth_max"),
        # The observed amount is behaviour, not revenue.
        F.sum(F.when(F.col("event_name") == F.lit("purchase_observed"),
                     F.col("total_price"))).alias("observed_amount"),
        F.max(F.when(F.col("currency").isNotNull(), F.col("currency"))).alias("currency"),
        F.max(F.col("ingestion_time")).alias("ingestion_time"),
        F.lit(batch_id).alias("batch_id"),
    ).select(
        F.col("identity_type"),
        F.col("identity_id"),
        F.col("customer_id"),
        F.col("anonymous_id"),
        F.col("session_count"),
        F.col("event_count"),
        F.col("page_views"),
        F.col("product_views"),
        F.col("searches"),
        F.col("add_to_cart"),
        F.col("remove_from_cart"),
        F.col("begin_checkout"),
        F.col("purchase_observed"),
        F.col("cart_abandoned"),
        F.col("wishlist_add"),
        F.col("distinct_products"),
        F.col("total_search_terms"),
        F.coalesce(F.col("scroll_depth_max"), F.lit(0)).alias("scroll_depth_max"),
        F.col("observed_amount"),
        F.col("currency"),
        F.col("behavior_date"),
        F.lit("snowplow_web").alias("source_system"),
        F.col("ingestion_time"),
        F.col("batch_id"),
    )

    behavior_count = behavior.count()
    print(f"user_behavior rows: {behavior_count:,}")
    behavior.writeTo(args.behavior_table).overwrite(F.lit(True))

    def has_event(event_name: str, alias: str):
        """Whether the session contains at least one event of this type.

        The ``otherwise`` belongs inside the ``when``: the sum must be
        computed per event name before it is aggregated.
        """
        return (
            F.max(
                F.when(F.col("event_name") == F.lit(event_name), F.lit(1))
                .otherwise(F.lit(0))
            ) > F.lit(0)
        ).alias(alias)

    # ── session_funnel: one session ──────────────────────────────────────────
    funnel = events.groupBy("session_id").agg(
        F.max("customer_id").alias("customer_id"),
        F.max("anonymous_id").alias("anonymous_id"),
        F.max("identity_status").alias("identity_status"),
        F.max("persona").alias("persona"),
        F.max("run_id").alias("run_id"),
        F.min("event_time").alias("session_start"),
        F.max("event_time").alias("session_end"),
        F.count(F.lit(1)).cast("int").alias("event_count"),
        F.countDistinct("product_id").cast("int").alias("distinct_products"),
        F.countDistinct("search_query").cast("int").alias("search_count"),
        F.max("scroll_depth_percent").cast("int").alias("max_scroll_depth"),
        has_event("page_view", "has_page_view"),
        has_event("product_view", "has_product_view"),
        has_event("search", "has_search"),
        has_event("add_to_cart", "has_add_to_cart"),
        has_event("begin_checkout", "has_begin_checkout"),
        has_event("purchase_observed", "has_purchase"),
        has_event("cart_abandoned", "has_cart_abandoned"),
        has_event("wishlist_add", "has_wishlist_add"),
        F.max("ingestion_time").alias("ingestion_time"),
        F.lit(batch_id).alias("batch_id"),
    ).select(
        F.col("session_id"),
        F.col("customer_id"),
        F.col("anonymous_id"),
        F.col("identity_status"),
        F.col("persona"),
        F.col("run_id"),
        F.col("session_start"),
        F.col("session_end"),
        F.expr(
            "cast(unix_timestamp(session_end) - unix_timestamp(session_start) as int)"
        ).alias("duration_seconds"),
        F.col("has_page_view"),
        F.col("has_product_view"),
        F.col("has_search"),
        F.col("has_add_to_cart"),
        F.col("has_begin_checkout"),
        F.col("has_purchase"),
        F.col("has_cart_abandoned"),
        F.col("has_wishlist_add"),
        F.col("event_count"),
        F.col("distinct_products").alias("product_count"),
        F.col("search_count"),
        F.col("distinct_products"),
        F.col("max_scroll_depth"),
        F.to_date(F.col("session_start")).alias("session_date"),
        F.lit("snowplow_web").alias("source_system"),
        F.col("ingestion_time"),
        F.col("batch_id"),
    )

    funnel_count = funnel.count()
    print(f"session_funnel rows: {funnel_count:,}")
    funnel.writeTo(args.funnel_table).overwrite(F.lit(True))

    print("\nFunnel steps:")
    for row in spark.sql(
        f"""
        SELECT
          SUM(CASE WHEN has_page_view THEN 1 ELSE 0 END) AS page_view,
          SUM(CASE WHEN has_product_view THEN 1 ELSE 0 END) AS product_view,
          SUM(CASE WHEN has_search THEN 1 ELSE 0 END) AS search,
          SUM(CASE WHEN has_add_to_cart THEN 1 ELSE 0 END) AS add_to_cart,
          SUM(CASE WHEN has_begin_checkout THEN 1 ELSE 0 END) AS begin_checkout,
          SUM(CASE WHEN has_purchase THEN 1 ELSE 0 END) AS purchase,
          SUM(CASE WHEN has_cart_abandoned THEN 1 ELSE 0 END) AS abandoned
        FROM {args.funnel_table}
        """
    ).collect():
        for name in ("page_view", "product_view", "search", "add_to_cart",
                     "begin_checkout", "purchase", "abandoned"):
            print(f"  {name:<16} {getattr(row, name):>6}")

    print("\nuser_behavior by identity type:")
    for row in spark.sql(
        f"""
        SELECT identity_type, COUNT(*) AS rows_, SUM(event_count) AS events
        FROM {args.behavior_table} GROUP BY identity_type ORDER BY identity_type
        """
    ).collect():
        print(f"  {row.identity_type:<12} rows={row.rows_:>4} events={row.events:>6}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
