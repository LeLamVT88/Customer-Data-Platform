"""Shared normalisation rules for the Silver layer.

Both sources need the same treatment, expressed once here so the two Silver
jobs cannot drift apart:

* UTC timestamps and ``event_date = date(event_time)``
* money as ``DECIMAL(18,2)`` parsed with ``try_cast``
* a ``quality_flags`` array naming every problem found on the row
* a ``quality_score``: 100 for a clean row, minus a penalty per flag

The flags are the contract vocabulary (contract section 5.1):
``missing_currency``, ``price_unparseable``, ``invalid_quantity``,
``negative_price``, ``missing_session_id``, ``unauthenticated_user``,
``missing_user_id``, ``missing_event_time``.
"""

from __future__ import annotations

from pyspark.sql import Column
from pyspark.sql import functions as F

#: Penalty applied to the quality score per flag.
FLAG_PENALTY = {
    "missing_currency": 10,
    "price_unparseable": 20,
    "invalid_quantity": 15,
    "negative_price": 15,
    "missing_session_id": 10,
    "unauthenticated_user": 5,
    "missing_user_id": 5,
    "missing_event_time": 30,
    "missing_evidence": 25,
    "unverified_evidence": 40,
    "missing_email": 10,
}

#: Score of a row without any flag.
PERFECT_SCORE = 100


def price_to_decimal(column: Column) -> Column:
    """Parse a money string into ``DECIMAL(18,2)``.

    ``try_cast`` is used on purpose: a malformed price must become NULL and
    raise the ``price_unparseable`` flag, not abort the batch. The session
    runs with ANSI mode enabled, where a plain ``cast`` would throw.
    """
    return F.expr(f"try_cast({column.expr().sql()} as decimal(18,2))")


def build_flags(conditions: list[tuple[Column, str]]) -> Column:
    """Build a ``quality_flags`` array from a list of (condition, flag) pairs.

    Spark has no way to filter a list of booleans, so the flags are assembled
    with ``when(...).otherwise(NULL)`` and the NULL placeholders are dropped.
    """
    parts = [
        F.when(condition, F.lit(flag)).otherwise(F.lit(None).cast("string"))
        for condition, flag in conditions
    ]
    flags = F.array(*parts)
    return F.filter(flags, lambda x: x.isNotNull())


def score_from_flags(flags: Column) -> Column:
    """Turn a flag array into a score between 0 and 100."""
    penalties = F.array(*[
        F.when(F.array_contains(flags, F.lit(flag)), F.lit(penalty)).otherwise(F.lit(0))
        for flag, penalty in FLAG_PENALTY.items()
    ])
    total = F.aggregate(penalties, F.lit(0), lambda acc, value: acc + value)
    return F.least(F.lit(PERFECT_SCORE), F.lit(PERFECT_SCORE) - total)


def flag_names() -> list[str]:
    """Return every flag this module can emit."""
    return list(FLAG_PENALTY)
