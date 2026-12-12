"""Release of deferred commission and admin fee, and pro-rata return premium."""
from __future__ import annotations

import calendar
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from typing import List

from .errors import ValidationError
from .money import allocate, pct, quantize, to_decimal


@dataclass(frozen=True)
class ReleaseLine:
    release_date: date
    amount: Decimal


def _month_buckets(start: date, end: date):
    cur = date(start.year, start.month, 1)
    out = []
    while cur <= end:
        last = date(cur.year, cur.month, calendar.monthrange(cur.year, cur.month)[1])
        lo, hi = max(cur, start), min(last, end)
        out.append((hi, (hi - lo).days + 1))
        cur = last + timedelta(days=1)
    return out


def release_schedule(total, start: date, end: date, method: str = "daily", precision: int = 2) -> List[ReleaseLine]:
    """Spread ``total`` over the cover period, one line per calendar month.

    ``daily`` weights each month by the days of cover in it (the default);
    ``equal_months`` gives each month touched the same weight (the old app's
    behaviour). Lines add up to ``total`` exactly.
    """
    t = to_decimal(total, "total")
    if t <= 0:
        raise ValidationError("amount to release must be positive")
    if end < start:
        raise ValidationError("period end is before period start")
    if method not in ("daily", "equal_months"):
        raise ValidationError("method must be daily or equal_months")
    buckets = _month_buckets(start, end)
    weights = [Decimal(d) if method == "daily" else Decimal(1) for _, d in buckets]
    parts = allocate(t, weights, precision)
    return [ReleaseLine(b[0], p) for b, p in zip(buckets, parts) if p != 0]


def pro_rata_return(gross, start: date, end: date, effective: date, precision: int = 2, mode: str = "half_up") -> Decimal:
    """Return premium for the unexpired days. ``effective`` is the first
    uncovered day; both ``start`` and ``end`` count as covered days."""
    g = to_decimal(gross, "gross")
    if end < start:
        raise ValidationError("period end is before period start")
    if effective < start or effective > end + timedelta(days=1):
        raise ValidationError("effective date is outside the policy period")
    total_days = (end - start).days + 1
    unexpired = (end - effective).days + 1
    if unexpired <= 0:
        return Decimal(0).quantize(Decimal(1).scaleb(-precision))
    return pct(g, Decimal(unexpired) * 100 / Decimal(total_days), precision, mode)


def reduce_pending(pending: List[Decimal], amount) -> "tuple[List[Decimal], Decimal]":
    """Take ``amount`` off the not-yet-released lines, latest first.

    Returns the new amounts (same length, some possibly zero) and the excess that
    could not be taken because everything left was already released.
    """
    left = to_decimal(amount, "amount")
    if left < 0:
        raise ValidationError("amount to reduce cannot be negative")
    out = [to_decimal(p, "pending") for p in pending]
    for i in range(len(out) - 1, -1, -1):
        if left <= 0:
            break
        take = min(out[i], left)
        out[i] -= take
        left -= take
    return out, left
