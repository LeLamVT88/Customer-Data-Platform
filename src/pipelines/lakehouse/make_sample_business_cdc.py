"""Generate Debezium-shaped CDC records for pipeline verification.

The real CDC stream comes from Debezium on the business PostgreSQL, which
needs the source stack (Docker). This generator produces the same JSON shape
so the Bronze CDC table, the Silver state table and the identity rules can be
exercised without the broker.

Each output line is one Kafka record: a JSON object with the Debezium
envelope and the Kafka coordinates.

Usage:
    .venv\\Scripts\\python.exe src/pipelines/lakehouse/make_sample_business_cdc.py \\
        --customers 40 --output data/demo-cdc/business_cdc.jsonl
"""

from __future__ import annotations

import argparse
import json
import random
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]


def envelope(table: str, op: str, before: dict | None, after: dict | None,
             ts_ms: int, lsn: int | None, tx_id: int) -> dict:
    """Build one Debezium record."""
    payload = {
        "schema": {"type": "struct"},
        "payload": {
            "before": before,
            "after": after,
            "source": {
                "version": "3.0.0",
                "connector": "postgresql",
                "name": "business",
                "ts_ms": ts_ms,
                "snapshot": op == "r",
                "db": "business",
                "schema": "public",
                "table": table,
                "txId": tx_id,
                "lsn": lsn,
            },
            "op": op,
            "ts_ms": ts_ms + 1,
            "transaction": {"id": str(tx_id), "total_order": 1, "data_collection_order": 1},
        },
    }
    return payload


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate Debezium-shaped CDC records.")
    parser.add_argument("--customers", type=int, default=40)
    parser.add_argument("--output", type=Path,
                        default=REPO_ROOT / "data" / "demo-cdc" / "business_cdc.jsonl")
    parser.add_argument("--seed", type=int, default=11)
    args = parser.parse_args()

    random.seed(args.seed)
    output = args.output.expanduser().resolve()
    output.parent.mkdir(parents=True, exist_ok=True)

    start = datetime(2026, 11, 19, 9, 0, 0, tzinfo=timezone.utc)
    records: list[dict] = []
    offset = 0

    def emit(table: str, op: str, before, after, ts: datetime, lsn, tx_id: int):
        nonlocal offset
        record = envelope(table, op, before, after, int(ts.timestamp() * 1000), lsn, tx_id)
        record["kafka_topic"] = f"cdp.business.public.{table}"
        record["kafka_partition"] = 0
        record["kafka_offset"] = offset
        record["kafka_timestamp"] = int(ts.timestamp() * 1000)
        records.append(record)
        offset += 1

    # Customers: a snapshot read, then a couple of updates.
    customer_ids: list[str] = []
    for index in range(args.customers):
        customer_id = str(uuid.uuid4())
        customer_ids.append(customer_id)
        row = {
            "customer_id": customer_id,
            "email": f"customer{index}@demo.local",
            "name": f"Customer {index}",
            "run_id": f"run-{index % 4}",
            "created_at": (start - timedelta(days=index)).isoformat(),
        }
        # The snapshot read: lsn is null for a snapshot record.
        emit("customers", "r", None, row, start, None, 1000 + index)

    # identity_links: the only source of proof that an anonymous_id belongs
    # to a customer. evidence is always 'authenticated_login'.
    link_ids: list[str] = []
    for index, customer_id in enumerate(customer_ids):
        link_id = str(uuid.uuid4())
        link_ids.append(link_id)
        row = {
            "link_id": link_id,
            "anonymous_id": f"anon-{uuid.uuid4().hex[:16]}",
            "session_id": f"sess-{uuid.uuid4().hex[:16]}",
            "customer_id": customer_id,
            "run_id": f"run-{index % 4}",
            "evidence": "authenticated_login",
            "linked_at": start.isoformat(),
        }
        emit("identity_links", "c", None, row, start + timedelta(seconds=index), 2000 + index, 2000 + index)

    # orders: insert, then a payment update, so the Silver state table has to
    # apply a sequence of changes rather than read a single row.
    for index in range(min(args.customers, 20)):
        order_id = str(uuid.uuid4())
        customer_id = random.choice(customer_ids)
        total = f"{random.uniform(20, 900):.2f}"
        created = {
            "order_id": order_id,
            "customer_id": customer_id,
            "status": "created",
            "total_price": total,
            "currency": "EUR",
            "item_count": random.randint(1, 4),
            "created_at": start.isoformat(),
        }
        emit("orders", "c", None, created, start + timedelta(minutes=index), 3000 + index, 3000 + index)

        paid = dict(created)
        paid["status"] = "paid"
        paid["paid_at"] = (start + timedelta(minutes=index, seconds=45)).isoformat()
        emit("orders", "u", created, paid, start + timedelta(minutes=index, seconds=45),
             3001 + index, 3001 + index)

    with output.open("w", encoding="utf-8") as handle:
        for record in records:
            handle.write(json.dumps(record) + "\n")

    size = output.stat().st_size
    print(f"Wrote {len(records)} CDC records to {output} ({size / 1024:.1f} KB)")
    print(f"  customers    : {args.customers}")
    print(f"  identity_links: {len(link_ids)}")
    print(f"  orders       : {min(args.customers, 20)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
