"""Generate a Snowplow enriched TSV dump for pipeline verification.

The rows are written exactly the way Snowplow Enrich writes them: 131 tab
separated fields, no header, nested JSON in the ``contexts`` and
``unstruct_event`` fields. The payload of each event follows the Iglu schema
in ``config/snowplow/iglu-client-embedded``.

Usage:
    .venv\\Scripts\\python.exe src/pipelines/lakehouse/make_sample_web_events.py \\
        --events 200 --output data/demo-events/session-1.tsv
"""

from __future__ import annotations

import argparse
import json
import random
import uuid
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]

#: Column order of a Snowplow enriched TSV row.
COLUMNS = [
    "app_id", "platform", "etl_tstamp", "collector_tstamp", "dvce_created_tstamp",
    "event", "event_id", "txn_id", "name_tracker", "v_tracker", "v_collector",
    "v_etl", "user_id", "user_ipaddress", "user_fingerprint", "domain_userid",
    "domain_sessionidx", "network_userid", "geo_country", "geo_region",
    "geo_city", "geo_zipcode", "geo_latitude", "geo_longitude",
    "geo_region_name", "ip_isp", "ip_organization", "ip_domain", "ip_netspeed",
    "page_url", "page_title", "page_referrer", "page_urlscheme", "page_urlhost",
    "page_urlport", "page_urlpath", "page_urlquery", "page_urlfragment",
    "refr_urlscheme", "refr_urlhost", "refr_urlport", "refr_urlpath",
    "refr_urlquery", "refr_urlfragment", "refr_medium", "refr_source",
    "refr_term", "mkt_medium", "mkt_source", "mkt_term", "mkt_content",
    "mkt_campaign", "contexts", "se_category", "se_action", "se_label",
    "se_property", "se_value", "unstruct_event", "tr_orderid", "tr_affiliation",
    "tr_total", "tr_tax", "tr_shipping", "tr_city", "tr_state", "tr_country",
    "ti_orderid", "ti_sku", "ti_name", "ti_category", "ti_price", "ti_quantity",
    "pp_xoffset_min", "pp_xoffset_max", "pp_yoffset_min", "pp_yoffset_max",
    "useragent", "br_name", "br_family", "br_version", "br_type",
    "br_renderengine", "br_lang", "br_features_pdf", "br_features_flash",
    "br_features_java", "br_features_director", "br_features_quicktime",
    "br_features_realplayer", "br_features_windowsmedia", "br_features_gears",
    "br_features_silverlight", "br_cookies", "br_colordepth", "br_viewwidth",
    "br_viewheight", "os_name", "os_family", "os_manufacturer", "os_timezone",
    "dvce_type", "dvce_ismobile", "dvce_screenwidth", "dvce_screenheight",
    "doc_charset", "doc_width", "doc_height", "tr_currency", "tr_total_base",
    "tr_tax_base", "tr_shipping_base", "ti_currency", "ti_price_base",
    "base_currency", "geo_timezone", "mkt_clickid", "mkt_network", "etl_tags",
    "dvce_sent_tstamp", "refr_domain_userid", "refr_device_tstamp",
    "derived_contexts", "domain_sessionid", "derived_tstamp", "event_vendor",
    "event_name", "event_format", "event_version", "event_fingerprint",
    "true_tstamp",
]

VENDOR = "com.cdp.demo"

#: event name -> payload builder
EVENTS = {
    "page_view": lambda r: {"path": f"/p/{r.randint(1, 20)}", "title": f"Page {r.randint(1, 20)}"},
    "product_view": lambda r: {
        "product_id": f"p{r.randint(1, 60):05d}",
        "category_id": r.choice(["electronics.audio", "apparel", "home"]),
        "price": f"{r.uniform(5, 900):.2f}",
        "currency": "EUR",
    },
    "search": lambda r: {"query": r.choice(["laptop", "sneaker", "coffee", "phone"]),
                         "results_count": r.randint(0, 30)},
    "add_to_cart": lambda r: {
        "product_id": f"p{r.randint(1, 60):05d}", "quantity": r.randint(1, 3),
        "price": f"{r.uniform(5, 900):.2f}", "currency": "EUR",
        "category_id": "apparel", "updated": True,
    },
    "remove_from_cart": lambda r: {"product_id": f"p{r.randint(1, 60):05d}", "quantity": 1},
    "begin_checkout": lambda r: {
        "cart_id": str(uuid.uuid4()),
        "items": [{"product_id": f"p{r.randint(1, 60):05d}", "quantity": 1,
                   "price": f"{r.uniform(5, 900):.2f}", "currency": "EUR"}],
    },
    "purchase_observed": lambda r: {
        "cart_id": str(uuid.uuid4()),
        "items": [{"product_id": f"p{r.randint(1, 60):05d}", "quantity": r.randint(1, 3),
                   "price": f"{r.uniform(5, 900):.2f}", "currency": "EUR"}],
        "total_price": f"{r.uniform(20, 1800):.2f}",
        "currency": "EUR",
        "order_id": f"order-{r.randint(1, 500)}",
    },
    "cart_abandoned": lambda r: {"cart_id": str(uuid.uuid4()),
                                  "items": [], "total_price": "0.00", "currency": "EUR"},
    "wishlist_add": lambda r: {"product_id": f"p{r.randint(1, 60):05d}",
                                "price": f"{r.uniform(5, 900):.2f}", "currency": "EUR"},
    "scroll_depth": lambda r: {"depth_percent": r.choice([25, 50, 75, 90, 100])},
    "identity_authenticated": lambda r: {"customer_id": str(uuid.uuid4()),
                                         "link_id": str(uuid.uuid4())},
}


def schema_uri(name: str, version: str) -> str:
    return f"iglu:{VENDOR}/{name}/jsonschema/{version}"


def wrap_unstruct(name: str, version: str, payload: dict) -> str:
    return json.dumps({
        "schema": "iglu:com.snowplowanalytics.snowplow/unstruct_event/jsonschema/1-0-0",
        "data": {"schema": schema_uri(name, version), "data": payload},
    })


def wrap_contexts(run_id: str, anonymous_id: str, session_id: str,
                   customer_id: str | None, persona: str | None) -> str:
    entities = [
        {"schema": schema_uri("source", "1-0-0"),
         "data": {"run_id": run_id, "anonymous_id": anonymous_id,
                  **({"persona": persona} if persona else {}),
                  **({"customer_id": customer_id} if customer_id else {})}},
        {"schema": schema_uri("session", "1-0-0"), "data": {"session_id": session_id}},
    ]
    return json.dumps({
        "schema": "iglu:com.snowplowanalytics.snowplow/contexts/jsonschema/1-0-0",
        "data": entities,
    })


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate a Snowplow enriched TSV dump.")
    parser.add_argument("--events", type=int, default=200)
    parser.add_argument("--output", type=Path,
                        default=REPO_ROOT / "data" / "demo-events" / "session-1.tsv")
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument(
        "--identity-links",
        type=Path,
        default=None,
        help="A CDC JSONL file to take real customer identities from. When given, "
             "the generated events carry customer_id and session_id values that "
             "really exist in identity_links, so the authenticated branch of the "
             "identity rule can be exercised.",
    )
    args = parser.parse_args()

    random.seed(args.seed)
    output = args.output.expanduser().resolve()
    output.parent.mkdir(parents=True, exist_ok=True)

    run_id = f"run-{uuid.uuid4().hex[:12]}"
    personas = ["lina", "minh", "hoa", "quang"]

    # Real identities, when a CDC dump is available.
    identities: list[dict] = []
    if args.identity_links and args.identity_links.exists():
        with args.identity_links.open(encoding="utf-8") as handle:
            for line in handle:
                record = json.loads(line)
                after = (record.get("payload") or {}).get("after")
                if not after:
                    continue
                if after.get("evidence") != "authenticated_login":
                    continue
                identities.append({
                    "customer_id": after["customer_id"],
                    "anonymous_id": after["anonymous_id"],
                    "session_id": after["session_id"],
                })
    if identities:
        print(f"Using {len(identities)} real identities from {args.identity_links.name}")

    with output.open("w", encoding="utf-8", newline="") as handle:
        for index in range(args.events):
            name = random.choice(list(EVENTS))
            # begin_checkout and purchase_observed have a 1-0-1 variant that
            # carries order_id; the others stay at 1-0-0.
            version = "1-0-1" if name in ("begin_checkout", "purchase_observed") else "1-0-0"
            payload = EVENTS[name](random)

            session_id = str(uuid.uuid4())
            anonymous_id = f"anon-{uuid.uuid4().hex[:16]}"
            customer_id = str(uuid.uuid4()) if index % 7 == 0 else None

            # When real identities are available, some events carry them.
            # The event must then use the session of the link, otherwise the
            # proof does not hold and the event stays 'unlinked'.
            if identities and index % 5 == 0:
                identity = random.choice(identities)
                customer_id = identity["customer_id"]
                anonymous_id = identity["anonymous_id"]
                session_id = identity["session_id"]

            persona = random.choice(personas) if index % 3 == 0 else None
            event_id = str(uuid.uuid4())
            stamp = f"2026-11-19 {10 + index // 3600:02d}:{index // 60 % 60:02d}:{index % 60:02d}"

            row = {column: "" for column in COLUMNS}
            row.update({
                "app_id": "cdp-demo",
                "platform": "web",
                "etl_tstamp": stamp,
                "collector_tstamp": stamp,
                "dvce_created_tstamp": stamp,
                "event": "ue",
                "event_id": event_id,
                "txn_id": str(index + 1),
                "name_tracker": "cdpDemoBot",
                "v_tracker": "py-1.0.0",
                "user_id": f"user-{uuid.uuid4().hex[:12]}",
                "user_ipaddress": "127.0.0.1",
                "domain_userid": f"user-{uuid.uuid4().hex[:12]}",
                "domain_sessionidx": str(index % 20 + 1),
                "page_url": f"https://demo.local/{name}",
                "page_title": name.replace("_", " ").title(),
                "page_referrer": "https://demo.local/",
                "contexts": wrap_contexts(run_id, anonymous_id, session_id, customer_id, persona),
                "unstruct_event": wrap_unstruct(name, version, payload),
                "useragent": "Mozilla/5.0 (Windows NT 10.0)",
                "br_name": "Chrome", "br_family": "Chrome", "br_version": "120",
                "os_name": "Windows", "os_family": "Windows",
                "dvce_type": "desktop", "dvce_ismobile": "0",
                "dvce_screenwidth": "1920", "dvce_screenheight": "1080",
                "domain_sessionid": session_id,
                "derived_tstamp": stamp,
                "event_vendor": VENDOR,
                "event_name": name,
                "event_format": "jsonschema",
                "event_version": version,
                "true_tstamp": stamp,
            })
            handle.write("\t".join(row[column] for column in COLUMNS) + "\n")

    size = output.stat().st_size
    print(f"Wrote {args.events} events to {output} ({size / 1024:.1f} KB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
