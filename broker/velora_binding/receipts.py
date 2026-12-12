"""Premium receipts: how money received is shared across Debit Notes, and how overdue premium is aged. Pure functions, no database."""
from __future__ import annotations

import re
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP
from typing import Dict, Iterable, List

TWO = Decimal("0.01")
BUCKETS = ("Not due", "1-30 days", "31-60 days", "61-90 days", "Over 90 days")
METHODS = ("Bank Transfer", "Cheque", "Card", "Cash", "Mobile Money", "Other")


def _d(v) -> Decimal:
    return Decimal(str(v if v is not None else 0)).quantize(TWO, ROUND_HALF_UP)


def norm(text) -> str:
    """Letters and digits only, upper case, so 'dn-00012' and 'DN 00012' compare equal."""
    return re.sub(r"[^A-Z0-9]", "", str(text or "").upper())


def due_date(posting_date: date, credit_days) -> date:
    return posting_date + timedelta(days=int(credit_days or 0))


def status(total, received) -> str:
    total, received = _d(total), _d(received)
    if received <= 0:
        return "Unpaid"
    return "Paid" if received >= total else "Part Paid"


def outstanding(total, received) -> Decimal:
    return max(_d(total) - _d(received), Decimal(0))


def suggest(amount, items: Iterable[dict], narration: str = "") -> Dict[str, object]:
    """Share an amount across open Debit Notes. Notes named in the narration or reference come first, then the oldest due date.
    ``items``: name, outstanding, due_date. Nothing is allocated beyond what is outstanding; any rest stays unallocated."""
    left = _d(amount)
    text = norm(narration)
    open_items = [i for i in items if _d(i["outstanding"]) > 0]
    named = [i for i in open_items if norm(i["name"]) and norm(i["name"]) in text]
    rest = sorted([i for i in open_items if i not in named], key=lambda i: (i["due_date"], i["name"]))
    out: List[dict] = []
    for i in sorted(named, key=lambda i: (i["due_date"], i["name"])) + rest:
        if left <= 0:
            break
        take = min(left, _d(i["outstanding"]))
        out.append({"debit_note": i["name"], "amount": take, "named": i in named})
        left -= take
    return {"lines": out, "unallocated": left}


def check_allocations(amount, lines: Iterable[dict]) -> List[str]:
    """Problems with the allocation lines, each already carrying ``outstanding`` as it stands excluding this receipt."""
    problems, seen, total = [], set(), Decimal(0)
    for l in lines:
        a = _d(l["amount"])
        if a <= 0:
            problems.append(f"{l['debit_note']}: enter an amount above zero or remove the line.")
        if l["debit_note"] in seen:
            problems.append(f"{l['debit_note']} appears twice.")
        seen.add(l["debit_note"])
        if a > _d(l["outstanding"]):
            problems.append(f"{l['debit_note']}: {a} is more than the {_d(l['outstanding'])} still owed.")
        total += a
    if total > _d(amount):
        problems.append(f"Allocated {total} is more than the {_d(amount)} received.")
    return problems


def bucket(due: date, as_of: date) -> str:
    late = (as_of - due).days
    if late <= 0:
        return BUCKETS[0]
    return BUCKETS[1] if late <= 30 else BUCKETS[2] if late <= 60 else BUCKETS[3] if late <= 90 else BUCKETS[4]


def ageing(items: Iterable[dict], as_of: date) -> List[dict]:
    """One row per insured and currency with amounts in each overdue bucket. ``items``: insured, currency, outstanding, due_date."""
    rows: Dict[tuple, dict] = {}
    for i in items:
        o = _d(i["outstanding"])
        if o <= 0:
            continue
        r = rows.setdefault((i["insured"], i["currency"]), {"insured": i["insured"], "currency": i["currency"], **{b: Decimal(0) for b in BUCKETS}, "total": Decimal(0)})
        r[bucket(i["due_date"], as_of)] += o
        r["total"] += o
    return sorted(rows.values(), key=lambda r: (-r["total"], r["insured"]))


def duplicate_of(candidate: dict, others: Iterable[dict]):
    """A receipt entered twice: same insured, amount, date and a non-empty reference."""
    ref = norm(candidate.get("reference"))
    if not ref:
        return None
    for o in others:
        if (o["name"] != candidate.get("name") and o["insured"] == candidate["insured"] and norm(o.get("reference")) == ref
                and _d(o["amount"]) == _d(candidate["amount"])):
            return o["name"]
    return None


def guard_cancel(doc) -> None:
    """A Debit Note that has received money cannot be cancelled until the receipts are."""
    from velora import get_list, throw
    held = get_list("Premium Receipt Line", filters={"debit_note": doc.name}, fields=["parent"], limit=50, ignore_permissions=True)
    live = sorted({h["parent"] for h in held if get_list("Premium Receipt", filters={"name": h["parent"], "docstatus": 1}, fields=["name"], limit=1, ignore_permissions=True)})
    if live:
        throw(f"{doc.name} has received money on {', '.join(live)}. Cancel the receipt first.")
