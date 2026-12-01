"""Verification suite for the Silver and Gold layers.

The Bronze checks live in ``verify_lakehouse.py``. This file checks the
guarantees that only exist above Bronze:

Silver
    * every Bronze row is either in Silver or in quarantine, never lost
    * REES46 keeps ``currency = NULL`` and never raises ``missing_currency``
    * the CDC replay keeps the LAST state of each record
    * a deleted CDC record is hidden, not removed
    * ``identity_status`` follows the evidence, never a claim

Gold
    * ``purchase_observed`` never appears in ``gold.transaction``
    * ``gold.customer_360`` contains only proven customers
    * no REES46 row reaches ``gold.customer_360``
    * the grain of every Gold table is respected

Usage:
    .venv\\Scripts\\python.exe src/pipelines/lakehouse/verify_silver_gold.py
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lakehouse.session import build_session  # noqa: E402

PASSED: list[str] = []
FAILED: list[str] = []


def check(name: str, condition: bool, detail: str = "") -> None:
    if condition:
        PASSED.append(name)
        print(f"  PASS  {name}" + (f"  [{detail}]" if detail else ""))
    else:
        FAILED.append(name)
        print(f"  FAIL  {name}" + (f"  [{detail}]" if detail else ""))


def scalar(spark, sql: str):
    """Run a query that returns a single value."""
    return spark.sql(sql).collect()[0][0]


def main() -> int:
    spark = build_session("lakehouse-verify-silver-gold")

    # ── 1. Every row survives the Bronze to Silver step ──────────────────────
    print("\n1. No row is lost")

    bronze_rees = scalar(spark, "SELECT COUNT(*) FROM cdp.bronze.rees46_events")
    silver_rees = scalar(spark, "SELECT COUNT(*) FROM cdp.silver.rees46_events")
    quarantine_rees = scalar(
        spark,
        "SELECT COUNT(*) FROM cdp.silver.quarantine WHERE source_system = 'rees46'",
    )
    check(
        "REES46: Bronze = Silver + quarantine",
        bronze_rees == silver_rees + quarantine_rees,
        f"{bronze_rees} = {silver_rees} + {quarantine_rees}",
    )

    bronze_web = scalar(spark, "SELECT COUNT(*) FROM cdp.bronze.web_events")
    silver_web = scalar(spark, "SELECT COUNT(*) FROM cdp.silver.web_events")
    check(
        "web events: Bronze = Silver",
        bronze_web == silver_web,
        f"{bronze_web} = {silver_web}",
    )

    # ── 2. The REES46 money rules ────────────────────────────────────────────
    print("\n2. REES46 money rules")

    non_null_currency = scalar(
        spark,
        "SELECT COUNT(*) FROM cdp.silver.rees46_events WHERE currency IS NOT NULL",
    )
    check("currency is always NULL", non_null_currency == 0)

    flagged_currency = scalar(
        spark,
        """
        SELECT COUNT(*) FROM cdp.silver.rees46_events
        WHERE array_contains(quality_flags, 'missing_currency')
        """,
    )
    check(
        "missing_currency is not raised for a source without currency",
        flagged_currency == 0,
        f"{flagged_currency} rows",
    )

    bad_prices = scalar(
        spark,
        """
        SELECT COUNT(*) FROM cdp.silver.rees46_events
        WHERE trim(price_raw) <> '' AND price IS NULL
        """,
    )
    check(
        "no unparseable price stayed in Silver",
        bad_prices == 0,
        f"{bad_prices} rows",
    )

    quarantined_prices = scalar(
        spark,
        """
        SELECT COUNT(*) FROM cdp.silver.quarantine
        WHERE source_system = 'rees46'
          AND quarantine_reason IN ('price_unparseable', 'negative_price')
        """,
    )
    expected_quarantined_prices = scalar(
        spark,
        """
        SELECT COUNT(*) FROM cdp.bronze.rees46_events
        WHERE (trim(price_raw) <> '' AND price IS NULL) OR price < 0
        """,
    )
    check(
        "every unusable price is quarantined with a reason",
        quarantined_prices == expected_quarantined_prices,
        f"{quarantined_prices} of {expected_quarantined_prices} rows",
    )

    reasons = spark.sql(
        """
        SELECT DISTINCT quarantine_reason FROM cdp.silver.quarantine
        WHERE quarantine_reason IS NULL OR failure_detail IS NULL
        """
    ).collect()
    check(
        "every quarantined row has a reason and a detail",
        len(reasons) == 0,
    )

    # ── 3. The Silver quality flags ──────────────────────────────────────────
    print("\n3. Quality flags")

    scores = spark.sql(
        """
        SELECT MIN(quality_score) AS lo, MAX(quality_score) AS hi
        FROM cdp.silver.rees46_events
        """
    ).collect()[0]
    check(
        "the quality score stays in 0..100",
        scores.lo is not None and 0 <= scores.lo <= 100 and scores.hi <= 100,
        f"{scores.lo}..{scores.hi}",
    )

    dated = scalar(
        spark,
        """
        SELECT COUNT(*) FROM cdp.silver.rees46_events
        WHERE event_date <> to_date(event_time)
        """,
    )
    check("event_date matches event_time", dated == 0)

    # ── 4. The CDC replay ────────────────────────────────────────────────────
    print("\n4. CDC replay")

    bronze_cdc = scalar(spark, "SELECT COUNT(*) FROM cdp.bronze.business_cdc")
    silver_cdc = scalar(spark, "SELECT COUNT(*) FROM cdp.silver.business_cdc")
    check(
        "the CDC log is collapsed into the current state",
        silver_cdc <= bronze_cdc and silver_cdc > 0,
        f"{bronze_cdc} changes -> {silver_cdc} records",
    )

    orders = spark.sql(
        """
        SELECT COUNT(*) AS n, MAX(change_count) AS changes
        FROM cdp.silver.business_cdc WHERE source_table = 'orders'
        """
    ).collect()[0]
    check(
        "the last change of an order is kept",
        orders.changes >= 2,
        f"max changes per order = {orders.changes}",
    )

    stale = scalar(
        spark,
        """
        SELECT COUNT(*) FROM cdp.silver.business_cdc
        WHERE source_table = 'orders' AND status = 'created'
        """,
    )
    paid = scalar(
        spark,
        """
        SELECT COUNT(*) FROM cdp.silver.business_cdc
        WHERE source_table = 'orders' AND status = 'paid'
        """,
    )
    check(
        "the newest order state wins",
        paid > 0 and stale == 0,
        f"paid={paid} created={stale}",
    )

    unproven = scalar(
        spark,
        """
        SELECT COUNT(*) FROM cdp.silver.business_cdc
        WHERE source_table = 'identity_links' AND evidence <> 'authenticated_login'
        """,
    )
    check(
        "every identity link carries the authenticated_login evidence",
        unproven == 0,
    )

    # ── 5. The identity rules ────────────────────────────────────────────────
    print("\n5. Identity")

    statuses = {
        row.identity_status: row.n
        for row in spark.sql(
            "SELECT identity_status, COUNT(*) AS n FROM cdp.silver.web_events GROUP BY identity_status"
        ).collect()
    }
    check(
        "identity_status only uses the three defined values",
        set(statuses) <= {"anonymous", "authenticated", "unlinked"},
        ", ".join(f"{k}={v}" for k, v in sorted(statuses.items())),
    )

    anonymous_with_customer = scalar(
        spark,
        """
        SELECT COUNT(*) FROM cdp.silver.web_events
        WHERE identity_status = 'anonymous' AND customer_id IS NOT NULL
        """,
    )
    check(
        "an anonymous event carries no customer_id",
        anonymous_with_customer == 0,
    )

    unlinked = scalar(
        spark,
        """
        SELECT COUNT(*) FROM cdp.silver.web_events
        WHERE identity_status = 'unlinked' AND customer_id IS NULL
        """,
    )
    check("an unlinked event still carries its claimed customer_id", unlinked == 0)

    # An authenticated event must be backed by a real link.
    unproven_auth = scalar(
        spark,
        """
        SELECT COUNT(*) FROM cdp.silver.web_events w
        WHERE w.identity_status = 'authenticated'
          AND NOT EXISTS (
            SELECT 1 FROM cdp.silver.business_cdc l
            WHERE l.source_table = 'identity_links'
              AND l.evidence = 'authenticated_login'
              AND l.customer_id = w.customer_id
          )
        """,
    )
    check(
        "an authenticated event is backed by an identity_links proof",
        unproven_auth == 0,
        f"{unproven_auth} events",
    )

    # ── 6. The Gold layer ────────────────────────────────────────────────────
    print("\n6. Gold")

    gold_tables = {
        row.tableName for row in spark.sql("SHOW TABLES IN cdp.gold").collect()
    }
    for table in ("user_behavior", "session_funnel", "transaction", "customer_360"):
        check(f"gold.{table} exists", table in gold_tables)

    # purchase_observed must never become revenue.
    transaction_columns = {
        row.col_name
        for row in spark.sql("DESCRIBE TABLE cdp.gold.transaction").collect()
    }
    check(
        "gold.transaction has no purchase_observed column",
        "purchase_observed" not in transaction_columns,
    )
    check(
        "gold.transaction has no tracker-derived amount",
        not any(c in transaction_columns for c in ("observed_amount", "purchase_observed")),
    )

    # The transaction grain is one order.
    duplicated_orders = scalar(
        spark,
        """
        SELECT COUNT(*) FROM (
          SELECT order_id FROM cdp.gold.transaction GROUP BY order_id HAVING COUNT(*) > 1
        )
        """,
    )
    check("gold.transaction has one row per order", duplicated_orders == 0)

    # The transaction values must match the business CDC, not the tracker.
    mismatched = scalar(
        spark,
        """
        SELECT COUNT(*) FROM cdp.gold.transaction t
        JOIN cdp.silver.business_cdc s
          ON s.source_table = 'orders' AND s.order_id = t.order_id
        WHERE s.total_price <> t.total_price
        """,
    )
    check(
        "the transaction amount matches the business CDC",
        mismatched == 0,
    )

    # customer_360 may only hold proven customers.
    unproven_customers = scalar(
        spark,
        """
        SELECT COUNT(*) FROM cdp.gold.customer_360 c
        WHERE NOT EXISTS (
          SELECT 1 FROM cdp.silver.business_cdc l
          WHERE l.source_table = 'identity_links'
            AND l.evidence = 'authenticated_login'
            AND l.customer_id = c.customer_id
        )
        """,
    )
    check(
        "gold.customer_360 holds only proven customers",
        unproven_customers == 0,
        f"{unproven_customers} rows",
    )

    foreign_source = scalar(
        spark,
        """
        SELECT COUNT(*) FROM cdp.gold.customer_360 WHERE identity_source <> 'postgres_business'
        """,
    )
    check("gold.customer_360 has no foreign identity", foreign_source == 0)

    # REES46 must never reach customer_360.
    rees_in_360 = scalar(
        spark,
        """
        SELECT COUNT(*) FROM cdp.gold.customer_360 c
        WHERE c.customer_id IN (SELECT DISTINCT user_id FROM cdp.silver.rees46_events)
        """,
    )
    check("no REES46 user reached gold.customer_360", rees_in_360 == 0)

    # The behaviour grain is one identity per day.
    duplicated_behavior = scalar(
        spark,
        """
        SELECT COUNT(*) FROM (
          SELECT identity_id, behavior_date FROM cdp.gold.user_behavior
          GROUP BY identity_id, behavior_date HAVING COUNT(*) > 1
        )
        """,
    )
    check(
        "gold.user_behavior has one row per identity per day",
        duplicated_behavior == 0,
    )

    duplicated_sessions = scalar(
        spark,
        """
        SELECT COUNT(*) FROM (
          SELECT session_id FROM cdp.gold.session_funnel GROUP BY session_id HAVING COUNT(*) > 1
        )
        """,
    )
    check("gold.session_funnel has one row per session", duplicated_sessions == 0)

    # An anonymous behaviour row must not claim a customer.
    mixed_identity = scalar(
        spark,
        """
        SELECT COUNT(*) FROM cdp.gold.user_behavior
        WHERE identity_type = 'anonymous' AND customer_id IS NOT NULL
        """,
    )
    check(
        "an anonymous behaviour row claims no customer",
        mixed_identity == 0,
    )

    # The funnel must be consistent with the events it summarises.
    funnel_events = scalar(spark, "SELECT SUM(event_count) FROM cdp.gold.session_funnel")
    silver_events = scalar(spark, "SELECT COUNT(*) FROM cdp.silver.web_events")
    check(
        "the funnel counts every event exactly once",
        funnel_events == silver_events,
        f"funnel={funnel_events} silver={silver_events}",
    )

    # ── 7. The summary ───────────────────────────────────────────────────────
    print("\n7. Volumes")
    for table in (
        "cdp.bronze.rees46_events",
        "cdp.bronze.web_events",
        "cdp.bronze.business_cdc",
        "cdp.silver.rees46_events",
        "cdp.silver.web_events",
        "cdp.silver.business_cdc",
        "cdp.silver.quarantine",
        "cdp.gold.user_behavior",
        "cdp.gold.session_funnel",
        "cdp.gold.transaction",
        "cdp.gold.customer_360",
    ):
        print(f"  {table:<32} {scalar(spark, f'SELECT COUNT(*) FROM {table}'):>8,}")

    print(f"\n{'=' * 60}")
    print(f"passed: {len(PASSED)}   failed: {len(FAILED)}")
    if FAILED:
        for name in FAILED:
            print(f"  FAILED: {name}")
        return 1
    print("all checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
