"""Regulatory and management measures for a broker. Pure functions on plain rows: no database, so every rule is tested on its own.

Sources of the rules (Nigerian Insurance Industry Reform Act 2025, as read from NAICOM's published text, sections 39 to 62):
premium paid to the insurer within 20 working days or 30 calendar days of the later of receipt, cover start and due date (s.61);
advance payment is a condition of cover (s.60); a clients' account is kept at all times (s.47); commission caps (s.62);
audited accounts by 30 June and the auditor's certificate on premiums remitted (ss.44, 46); professional indemnity cover of at least
N100,000,000 or 50% of last year's brokerage income, whichever is higher (s.43). Confirm against the gazetted Act before relying on any figure.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP
from typing import Dict, Iterable, List, Optional, Tuple

TWO = Decimal("0.01")
PI_FLOOR = Decimal("100000000")
PI_SHARE = Decimal("0.5")
LATE_PENALTY_FLOOR = Decimal("500000")
CAP_PENALTY_MULTIPLE = Decimal(5)
CLAIM_AGE_BUCKETS = ("0-30 days", "31-90 days", "91-180 days", "Over 180 days")


def _d(v) -> Decimal:
    return Decimal(str(v if v is not None else 0))


def money(v) -> Decimal:
    return _d(v).quantize(TWO, ROUND_HALF_UP)


def pct(part, whole) -> Optional[Decimal]:
    """Percentage, or None when there is nothing to divide by."""
    whole = _d(whole)
    return None if whole == 0 else (_d(part) / whole * 100).quantize(TWO, ROUND_HALF_UP)


def change(current, previous) -> Optional[Decimal]:
    """Percentage change from previous to current; None when there is no base."""
    previous = _d(previous)
    return None if previous == 0 else ((_d(current) - previous) / abs(previous) * 100).quantize(TWO, ROUND_HALF_UP)


# ---- periods -------------------------------------------------------------------------------------------------------------------------

def quarter_range(year: int, quarter: int) -> Tuple[date, date]:
    if quarter not in (1, 2, 3, 4):
        raise ValueError("quarter must be 1 to 4")
    start = date(year, 3 * quarter - 2, 1)
    end = (date(year + 1, 1, 1) if quarter == 4 else date(year, 3 * quarter + 1, 1)) - timedelta(days=1)
    return start, end


def previous_range(start: date, end: date) -> Tuple[date, date]:
    """The comparison period just before ``start``. Whole months (a month, a quarter, a year) step back by the same whole months;
    any other period steps back by the same number of days."""
    if start.day == 1 and (end + timedelta(days=1)).day == 1:
        months = (end.year - start.year) * 12 + end.month - start.month + 1
        total = start.year * 12 + start.month - 1 - months
        first = date(total // 12, total % 12 + 1, 1)
        return first, start - timedelta(days=1)
    length = (end - start).days + 1
    return start - timedelta(days=length), start - timedelta(days=1)


def next_30_june(as_of: date) -> date:
    return date(as_of.year if as_of <= date(as_of.year, 6, 30) else as_of.year + 1, 6, 30)


# ---- premium remittance (s.60, s.61) ---------------------------------------------------------------------------------------------------

def remittance_deadline(received_on: date, cover_start: Optional[date], due_on: Optional[date], days: int = 30) -> date:
    """Calendar-day deadline: ``days`` after the later of the receipt, the cover's effective date and its due date."""
    return max(d for d in (received_on, cover_start, due_on) if d) + timedelta(days=int(days))


def remittance_position(items: Iterable[dict], paid: Dict[tuple, Decimal], as_of: date, soon_days: int = 7):
    """What the broker holds for each insurer and what is late.

    ``items``: key (insurer, currency), ref, received_on, deadline, amount: premium collected that belongs to the insurer.
    ``paid``: key -> total already paid to the insurer. Payments are applied to the earliest deadline first.
    Returns (summary rows, open items) where an open item still has ``open`` money against it."""
    by_key: Dict[tuple, List[dict]] = defaultdict(list)
    for i in items:
        by_key[i["key"]].append({**i, "amount": _d(i["amount"])})
    summary, open_items = [], []
    for key in sorted(set(by_key) | set(paid)):
        rows = sorted(by_key.get(key, []), key=lambda r: (r["deadline"], r["received_on"], r["ref"]))
        left = _d(paid.get(key, 0))
        collected = sum((r["amount"] for r in rows), Decimal(0))
        late = Decimal(0)
        oldest = None
        for r in rows:
            take = min(left, r["amount"])
            left -= take
            r["open"] = r["amount"] - take
            if r["open"] > 0:
                oldest = oldest or r["deadline"]
                overdue = r["deadline"] < as_of
                r["days_late"] = (as_of - r["deadline"]).days if overdue else 0
                r["status"] = "Overdue" if overdue else ("Due soon" if (r["deadline"] - as_of).days <= soon_days else "Within time")
                late += r["open"] if overdue else 0
                open_items.append({**r, "key": key})
        unremitted = collected - (_d(paid.get(key, 0)) - left)
        status = "Overdue" if late > 0 else ("Settled" if unremitted <= 0 else ("Due soon" if (oldest - as_of).days <= soon_days else "Within time"))
        summary.append({"insurer": key[0], "currency": key[1], "collected": money(collected), "remitted": money(_d(paid.get(key, 0))),
                        "unremitted": money(max(unremitted, 0)), "overdue": money(late), "oldest_deadline": oldest,
                        "days_late": (as_of - oldest).days if late > 0 else 0, "advance": money(left) if left > 0 else Decimal(0), "status": status})
    return summary, open_items


def late_penalty_floor(commission_earned) -> Decimal:
    """s.61(2): N500,000 or twice the commission earned, whichever is higher (shown as an exposure, not a finding)."""
    return max(LATE_PENALTY_FLOOR, money(_d(commission_earned) * 2))


# ---- commission (s.62) ---------------------------------------------------------------------------------------------------------------

def cap_excess(rate, cap) -> Decimal:
    """Percentage points a rate is over its cap (0 when within it or no cap applies)."""
    if cap is None:
        return Decimal(0)
    return max(_d(rate) - _d(cap), Decimal(0))


def cap_penalty_ceiling(gross_premium, excess_points) -> Decimal:
    """s.62(4): up to five times the excess commission."""
    return money(_d(gross_premium) * _d(excess_points) / 100 * CAP_PENALTY_MULTIPLE)


# ---- licence, indemnity, filings (ss.39 to 46) -----------------------------------------------------------------------------------------

def required_indemnity(prior_year_income) -> Decimal:
    return max(PI_FLOOR, money(_d(prior_year_income) * PI_SHARE))


def expiry_status(expiry: Optional[date], as_of: date, warn_days: int = 60) -> Tuple[str, Optional[int]]:
    if not expiry:
        return "Not recorded", None
    left = (expiry - as_of).days
    return ("Expired" if left < 0 else "Due soon" if left <= warn_days else "Valid"), left


# ---- management ---------------------------------------------------------------------------------------------------------------------

def group_totals(rows: Iterable[dict], key: str, measures: Iterable[str]) -> List[dict]:
    """Sum measures by a key, largest first by the first measure, each with its share and running share of that measure."""
    measures = list(measures)
    acc: Dict[str, dict] = {}
    for r in rows:
        a = acc.setdefault(r[key] or "(none)", {key: r[key] or "(none)", "count": 0, **{m: Decimal(0) for m in measures}})
        a["count"] += 1
        for m in measures:
            a[m] += _d(r.get(m))
    out = sorted(acc.values(), key=lambda a: (-a[measures[0]], str(a[key])))
    total = sum((a[measures[0]] for a in out), Decimal(0))
    run = Decimal(0)
    for a in out:
        run += a[measures[0]]
        a["share"] = pct(a[measures[0]], total) or Decimal(0)
        a["cumulative"] = pct(run, total) or Decimal(0)
    return out


def retention(rows: Iterable[dict]) -> dict:
    """Renewal outcome. ``rows``: stage, expected_premium. Open renewals are counted apart: they are neither kept nor lost yet."""
    out = {"renewed": 0, "lost": 0, "open": 0, "renewed_premium": Decimal(0), "lost_premium": Decimal(0)}
    for r in rows:
        p = _d(r.get("expected_premium"))
        if r["stage"] == "Renewed":
            out["renewed"] += 1; out["renewed_premium"] += p
        elif r["stage"] in ("Lost", "Lapsed"):
            out["lost"] += 1; out["lost_premium"] += p
        else:
            out["open"] += 1
    done = out["renewed"] + out["lost"]
    out["rate_by_count"] = pct(out["renewed"], done)
    out["rate_by_premium"] = pct(out["renewed_premium"], out["renewed_premium"] + out["lost_premium"])
    return out


def claim_age_bucket(days: int) -> str:
    return CLAIM_AGE_BUCKETS[0] if days <= 30 else CLAIM_AGE_BUCKETS[1] if days <= 90 else CLAIM_AGE_BUCKETS[2] if days <= 180 else CLAIM_AGE_BUCKETS[3]


def weighted_average_days(pairs: Iterable[Tuple[Decimal, int]]) -> Optional[Decimal]:
    """Average days weighted by amount (money collected and how long it took)."""
    pairs = [(_d(a), int(d)) for a, d in pairs if _d(a) > 0]
    total = sum((a for a, _ in pairs), Decimal(0))
    return None if total == 0 else (sum((a * d for a, d in pairs), Decimal(0)) / total).quantize(TWO, ROUND_HALF_UP)


def outstanding(dn: dict) -> Decimal:
    """What is still owed on a Debit Note row (receivable total less received)."""
    return max(money(dn["receivable_total"]) - money(dn.get("amount_received")), Decimal(0))
