"""Producer (sub-agent) commission: which agreement applies, and what each document earns. Pure functions over plain values."""
from __future__ import annotations

from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import Dict, Iterable, List, Mapping, Optional, Tuple

from .policies import _date

BASES = ("Broker commission", "Gross premium")


def _d(v) -> Decimal:
    return Decimal(repr(v)) if isinstance(v, float) else Decimal(str(v or 0))


def money(v) -> Decimal:
    return _d(v).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def validate_agreement(a: Mapping, others: Iterable[Mapping] = ()) -> None:
    if not 0 <= float(a.get("rate") or 0) <= 100:
        raise ValueError("The commission rate must be between 0 and 100.")
    if not 0 <= float(a.get("withholding_pct") or 0) < 100:
        raise ValueError("The tax withheld must be between 0 and 100 percent.")
    if a.get("basis") not in BASES:
        raise ValueError("Choose what the rate applies to.")
    start, end = _date(a.get("valid_from")), _date(a.get("valid_to"))
    if start and end and end < start:
        raise ValueError("The agreement cannot end before it starts.")
    for o in others:                                                     # two live agreements for the same producer and class must not overlap
        if o.get("name") == a.get("name") or not o.get("active") or not a.get("active"):
            continue
        if o["producer"] != a["producer"] or (o.get("class_code") or "") != (a.get("class_code") or ""):
            continue
        s2, e2 = _date(o.get("valid_from")), _date(o.get("valid_to"))
        if (end is None or s2 is None or s2 <= end) and (e2 is None or start is None or start <= e2):
            raise ValueError(f"This overlaps {o.get('name')} for the same producer and class. End one of them first.")


def resolve_agreement(agreements: Iterable[Mapping], producer: str, class_code: str, on) -> Optional[Mapping]:
    """The agreement in force on a date. One for the policy's class beats a general one; the later start wins a tie."""
    on = _date(on)
    live = [a for a in agreements if a.get("active") and a["producer"] == producer
            and (not a.get("valid_from") or _date(a["valid_from"]) <= on) and (not a.get("valid_to") or on <= _date(a["valid_to"]))
            and (not a.get("class_code") or a["class_code"] == class_code)]
    if not live:
        return None
    return max(live, key=lambda a: (bool(a.get("class_code")), _date(a.get("valid_from")) or date.min))


def statement_lines(producer: str, documents: Iterable[Mapping], policies: Mapping[str, Mapping], agreements: Iterable[Mapping]) -> Tuple[List[Dict], List[str]]:
    """Commission for each Debit Note (earned) and Return Premium (taken back) on the producer's policies.

    A document is {doctype, name, policy, posting_date, rate_date, gross, commission}. A return is rated as at its original Debit Note.
    """
    agreements, lines, skipped = list(agreements), [], []
    for d in sorted(documents, key=lambda d: (_date(d["posting_date"]), d["name"])):
        pol = policies.get(d.get("policy") or "")
        if not pol or pol.get("producer") != producer:
            continue
        ag = resolve_agreement(agreements, producer, pol.get("class_code"), d.get("rate_date") or d["posting_date"])
        override = pol.get("producer_rate")
        if override is None and ag is None:
            skipped.append(f"{d['name']}: no agreement in force on {_date(d.get('rate_date') or d['posting_date']).isoformat()} and no rate on the policy.")
            continue
        rate = _d(override) if override is not None else _d(ag["rate"])
        basis = ag["basis"] if ag else "Broker commission"
        base = _d(d["commission"] if basis == "Broker commission" else d["gross"])
        sign = -1 if d["doctype"] == "Return Premium" else 1
        lines.append({"doc_type": d["doctype"], "document": d["name"], "policy": d["policy"], "posting_date": _date(d["posting_date"]), "basis": basis,
                      "basis_amount": base * sign, "rate": rate, "commission": money(base * rate / 100) * sign})
    return lines, skipped


def totals(lines: Iterable[Mapping], withholding_pct) -> Dict[str, Decimal]:
    gross = sum((_d(l["commission"]) for l in lines), Decimal(0))
    wht = money(gross * _d(withholding_pct) / 100) if gross > 0 else Decimal(0)
    return {"gross": gross, "withholding": wht, "net": gross - wht}


def ready_to_submit(gross, net) -> List[str]:
    if _d(gross) <= 0:
        return ["There is no commission to pay. Returns may be larger than commission earned: leave this statement and include the documents in the next one."]
    if _d(net) <= 0:
        return ["Nothing is payable after tax withheld."]
    return []


def paid_on(doctype: str, name: str):
    """The Producer Statement that has already paid commission on this document, if any."""
    from velora import get_doc, get_list
    held = get_doc(doctype, name, ignore_permissions=True).producer_statement
    if held:
        return held
    if doctype == "Debit Note":
        for r in get_list("Return Premium", filters={"debit_note": name, "docstatus": 1}, fields=["producer_statement"], limit=1000, ignore_permissions=True):
            if r["producer_statement"]:
                return r["producer_statement"]
    return None


def guard_cancel(doc) -> None:
    from velora import throw
    held = paid_on(doc.doctype, doc.name)
    if held:
        throw(f"Commission on {doc.name} has been paid to a producer on {held}. Cancel that Producer Statement first.")
