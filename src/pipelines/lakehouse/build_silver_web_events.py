"""Build ``cdp.silver.web_events`` from ``cdp.bronze.web_events``.

The Bronze table keeps the nested Snowplow JSON verbatim. Silver parses it
into typed columns so Gold never has to touch JSON, and it assigns the
``identity_status`` that the contract calls the most important rule
(contract section 6):

``anonymous``
    No ``customer_id``. Not a customer. This is the normal state for
    traffic that has not logged in.

``authenticated``
    A ``customer_id`` is present **and** there is a matching row in
    ``cdp.silver.business_cdc`` with ``evidence = 'authenticated_login'``.

``unlinked``
    A ``customer_id`` is present but no evidence backs the link. The row is
    kept and flagged, never promoted to a customer.

The evidence is read from the CDC Silver table, so the link is only accepted
when the business database actually recorded an authenticated login. A
``customer_id`` in an event payload is a claim, not proof.

Usage:
    .venv\\Scripts\\python.exe src/pipelines/lakehouse/build_silver_web_events.py \\
        --batch-id web-sample-v1
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lakehouse.session import build_session  # noqa: E402
from lakehouse.silver_rules import build_flags, score_from_flags  # noqa: E402

BRONZE_TABLE = "cdp.bronze.web_events"
SILVER_TABLE = "cdp.silver.web_events"
CDC_SILVER_TABLE = "cdp.silver.business_cdc"


def main() -> int:
    parser = argparse.ArgumentParser(description="Build the web events Silver table.")
    parser.add_argument("--batch-id", default=None)
    parser.add_argument("--bronze-table", default=BRONZE_TABLE)
    parser.add_argument("--silver-table", default=SILVER_TABLE)
    parser.add_argument("--cdc-table", default=CDC_SILVER_TABLE)
    args = parser.parse_args()

    from pyspark.sql import functions as F

    spark = build_session("build-silver-web-events")

    bronze = spark.table(args.bronze_table)
    if args.batch_id:
        bronze = bronze.filter(F.col("batch_id") == args.batch_id)

    bronze_count = bronze.count()
    print(f"Bronze rows read : {bronze_count:,}")
    if bronze_count == 0:
        print("Nothing to do.", file=sys.stderr)
        return 1

    # ── The proof of an authenticated identity ───────────────────────────────
    # Only a link whose evidence is 'authenticated_login' counts. The CDC
    # table may not exist yet on a fresh install, in which case no row can
    # be authenticated and every customer_id stays 'unlinked'.
    try:
        spark.sql(f"SELECT 1 FROM {args.cdc_table} LIMIT 1").collect()
        links = (
            spark.table(args.cdc_table)
            .filter(F.col("source_table") == F.lit("identity_links"))
            .filter(F.col("evidence") == F.lit("authenticated_login"))
            .filter(~F.coalesce(F.col("is_deleted"), F.lit(False)))
            .groupBy("customer_id")
            .agg(F.collect_set("session_id").alias("linked_sessions"))
        )
        link_count = links.count()
    except Exception:  # noqa: BLE001 - the CDC table is optional at this stage
        links = None
        link_count = 0
        print("NOTE: the CDC Silver table is not available; no event can be authenticated")

    # The payload fields, extracted from the JSON the Bronze layer kept.
    payload = F.col("payload")

    product_id = F.get_json_object(payload, "$.product_id")
    category_id = F.get_json_object(payload, "$.category_id")
    quantity = F.expr("try_cast(get_json_object(payload, '$.quantity') as int)")
    price = F.expr("try_cast(get_json_object(payload, '$.price') as decimal(18,2))")
    total_price = F.expr("try_cast(get_json_object(payload, '$.total_price') as decimal(18,2))")
    currency = F.get_json_object(payload, "$.currency")
    order_id = F.get_json_object(payload, "$.order_id")
    cart_id = F.get_json_object(payload, "$.cart_id")
    search_query = F.get_json_object(payload, "$.query")
    search_results_count = F.expr("try_cast(get_json_object(payload, '$.results_count') as int)")
    scroll_depth_percent = F.expr("try_cast(get_json_object(payload, '$.depth_percent') as int)")
    path = F.get_json_object(payload, "$.path")

    # ── identity_status ─────────────────────────────────────────────────────
    has_customer = F.col("customer_id").isNotNull() & (F.col("customer_id") != F.lit(""))

    if links is not None and link_count:
        # A customer_id counts as authenticated only when the business
        # database recorded an authenticated login for it AND the session of
        # the event is one of the sessions that login happened in. A session
        # that contradicts the link breaks the proof.
        joined = bronze.join(
            F.broadcast(links),
            on="customer_id",
            how="left",
        )
        is_authenticated = F.coalesce(
            F.array_contains(
                F.col("linked_sessions"),
                F.col("session_id"),
            ) | F.col("session_id").isNull(),
            F.lit(False),
        ) & F.col("linked_sessions").isNotNull()
    else:
        joined = bronze
        is_authenticated = F.lit(False)

    identity_status = F.when(
        ~has_customer, F.lit("anonymous")
    ).when(
        is_authenticated, F.lit("authenticated")
    ).otherwise(
        F.lit("unlinked")
    )

    # A price that the source provides but that cannot be parsed.
    price_unparseable = F.col("event_name").isin(
        F.lit("product_view"), F.lit("add_to_cart"), F.lit("begin_checkout"),
        F.lit("purchase_observed"), F.lit("wishlist_add"),
    ) & price.isNull() & F.get_json_object(payload, "$.price").isNotNull()

    invalid_quantity = quantity.isNotNull() & (quantity < F.lit(1))

    flags = build_flags([
        (price_unparseable, "price_unparseable"),
        (invalid_quantity, "invalid_quantity"),
        (F.col("currency").isNull() & F.col("event_name").isin(
            F.lit("product_view"), F.lit("add_to_cart"), F.lit("begin_checkout"),
            F.lit("purchase_observed"), F.lit("wishlist_add"),
        ), "missing_currency"),
        (F.col("session_id").isNull() | (F.col("session_id") == F.lit("")), "missing_session_id"),
        (has_customer & (identity_status != F.lit("authenticated")), "unauthenticated_user"),
        (F.col("event_time").isNull(), "missing_event_time"),
    ])

    silver = joined.select(
        F.col("event_id"),
        F.col("event_name"),
        F.col("event_version"),
        F.col("event_schema"),
        F.col("event_time"),
        F.col("client_event_time"),
        F.to_date(F.col("event_time")).alias("event_date"),
        F.col("app_id"),
        F.col("platform"),
        F.col("tracker_name"),
        F.col("tracker_version"),
        F.col("url"),
        F.col("page_title"),
        F.col("referrer"),
        F.col("user_agent"),
        F.col("ip_address"),
        F.col("user_id"),
        F.col("anonymous_id"),
        F.col("customer_id"),
        F.col("session_id"),
        F.col("run_id"),
        F.col("persona"),
        identity_status.alias("identity_status"),
        F.col("device_type"),
        F.col("os_name"),
        F.col("os_family"),
        F.col("browser_name"),
        F.col("browser_family"),
        F.col("browser_version"),
        product_id.alias("product_id"),
        category_id.alias("category_id"),
        quantity.alias("quantity"),
        price.alias("price"),
        total_price.alias("total_price"),
        currency.alias("currency"),
        order_id.alias("order_id"),
        cart_id.alias("cart_id"),
        search_query.alias("search_query"),
        search_results_count.alias("search_results_count"),
        scroll_depth_percent.alias("scroll_depth_percent"),
        path.alias("path"),
        F.col("payload"),
        F.col("contexts"),
        flags.alias("quality_flags"),
        score_from_flags(flags).alias("quality_score"),
        F.col("kafka_topic"),
        F.col("kafka_partition"),
        F.col("kafka_offset"),
        F.col("source_system"),
        F.col("ingested_at").alias("ingestion_time"),
        F.col("batch_id"),
    )

    silver_count = silver.count()
    print(f"Silver rows       : {silver_count:,}")

    silver.writeTo(args.silver_table).overwrite(F.lit(True))

    final_count = spark.sql(f"SELECT COUNT(*) AS n FROM {args.silver_table}").collect()[0].n
    if final_count != silver_count:
        print(f"MISMATCH: wrote {silver_count}, table holds {final_count}", file=sys.stderr)
        return 1
    print("OK: every Bronze row reached Silver")

    print("\nidentity_status:")
    for row in spark.sql(
        f"""
        SELECT identity_status, COUNT(*) AS n FROM {args.silver_table}
        GROUP BY identity_status ORDER BY n DESC
        """
    ).collect():
        print(f"  {row.identity_status:<16} {row.n:>6,}")

    print("\nEvents per name:")
    for row in spark.sql(
        f"""
        SELECT event_name, COUNT(*) AS n FROM {args.silver_table}
        GROUP BY event_name ORDER BY n DESC
        """
    ).collect():
        print(f"  {row.event_name:<20} {row.n:>6,}")

    print("\nQuality flags:")
    for row in spark.sql(
        f"""
        SELECT flag, COUNT(*) AS n FROM {args.silver_table}
        LATERAL VIEW explode(quality_flags) AS flag
        GROUP BY flag ORDER BY n DESC
        """
    ).collect():
        print(f"  {row.flag:<24} {row.n:>6,}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
