"""Pure helpers for commission and admin-fee release schedules."""
from __future__ import annotations

from decimal import Decimal
from typing import Dict, List, Tuple

from ..engine.legs import Deferral
from ..engine.recognition import release_schedule, reduce_pending


def plan_releases(deferrals: List[Deferral], method: str = "daily", precision: int = 2) -> List[dict]:
    """One plan per deferral: roles, total, period and the monthly lines."""
    plans = []
    for d in deferrals:
        lines = release_schedule(d.amount, d.start, d.end, method, precision)
        plans.append({"from_role": d.from_role, "to_role": d.to_role, "total": d.amount, "start": d.start, "end": d.end,
                      "lines": [{"release_date": l.release_date, "amount": l.amount} for l in lines]})
    return plans


def apply_return(lines: List[dict], reversed_amount: Decimal) -> Tuple[List[dict], Decimal]:
    """Reduce the unreleased lines by a returned amount. Lines are dicts with ``amount`` and ``status``.

    Returns the lines (amounts changed in place for pending ones) and the excess that had already been released.
    """
    pending_idx = [i for i, l in enumerate(lines) if l["status"] == "Pending"]
    new, excess = reduce_pending([lines[i]["amount"] for i in pending_idx], reversed_amount)
    for i, amount in zip(pending_idx, new):
        lines[i]["amount"] = amount
    return lines, excess


def due_lines(lines: List[dict], today) -> List[dict]:
    """Pending lines whose release date has come. Zero lines (fully returned) are reported with ``zero`` set."""
    out = []
    for l in lines:
        if l["status"] == "Pending" and l["release_date"] <= today:
            out.append({**l, "zero": Decimal(str(l["amount"])) == 0})
    return out


def schedule_rows(plans: List[dict]) -> List[dict]:
    """One row per release date with the commission and the admin fee earned that day, as the Debit Note shows them."""
    by_date: Dict = {}
    for plan in plans:
        column = "admin_fee" if plan["from_role"].startswith("admin_fee") else "commission"
        for line in plan["lines"]:
            row = by_date.setdefault(line["release_date"], {"release_date": line["release_date"], "commission": 0, "admin_fee": 0})
            row[column] += float(line["amount"])
    return [by_date[k] for k in sorted(by_date)]
