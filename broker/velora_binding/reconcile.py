"""Matching an insurer's statement against our own books. Rules decide; a person confirms anything uncertain.

Pure functions over plain values. Amounts are exact decimals; a line the insurer shows as owed to it is positive.
"""
from __future__ import annotations

import re
from datetime import date
from decimal import Decimal
from typing import Dict, Iterable, List, Mapping, Optional

from .policies import _date

MATCHED, DIFFERS, SUGGESTED, MISSING = "Matched", "Amount differs", "Suggested", "Not in our books"
CONFIRMED, DISPUTED = "Confirmed", "Disputed"
PERSON_DECIDED = (CONFIRMED, DISPUTED)


def _d(v) -> Decimal:
    return Decimal(repr(v)) if isinstance(v, float) else Decimal(str(v or 0))


def norm(ref) -> str:
    """Compare references ignoring case, spaces and punctuation: 'dn-0001' equals 'DN 0001'."""
    return re.sub(r"[^A-Z0-9]", "", str(ref or "").upper())


def ledger_items(credit_notes: Iterable[Mapping], debit_notes: Iterable[Mapping]) -> List[Dict[str, object]]:
    """What our books say about one insurer.

    Premium items are submitted Credit Notes (Return notes count negative). Commission items are the commission we expect
    on each Debit Note: gross premium times the insurer's proportion times its commission rate.
    """
    items = []
    for c in credit_notes:
        amt = _d(c["amount"])
        items.append({"document": c["name"], "doc_type": "Credit Note", "kind": "Premium", "date": _date(c.get("posting_date")),
                      "amount": -amt if c.get("kind") == "Return" else amt, "keys": [norm(c["name"]), norm(c.get("debit_note")), norm(c.get("return_premium"))]})
    for d in debit_notes:
        amt = (_d(d["gross_premium"]) * _d(d["proportion"]) / 100 * _d(d["commission_rate"]) / 100).quantize(Decimal("0.01"))
        items.append({"document": d["name"], "doc_type": "Debit Note", "kind": "Commission", "date": _date(d.get("posting_date")),
                      "amount": amt, "keys": [norm(d["name"]), norm(d.get("policy"))]})
    return [i for i in items if i["amount"] != 0]


def match(lines: Iterable[Mapping], items: Iterable[Mapping], tolerance="0.01", window_days: int = 45) -> Dict[str, object]:
    """Match statement lines to ledger items of the same kind.

    A line a person has already decided on (Confirmed or Disputed) is left alone, and the document it was confirmed against is not offered again.
    Returns {"lines": [{id, result, document, our_amount, difference, note}], "not_on_statement": [items]}.
    """
    tol = _d(tolerance)
    lines, items = list(lines), [dict(i) for i in items]
    used = {l["document"] for l in lines if l.get("result") == CONFIRMED and l.get("document")}
    out: Dict[str, Dict[str, object]] = {}

    def free(kind):
        return [i for i in items if i["kind"] == kind and i["document"] not in used]

    def take(line, item, result, note=""):
        used.add(item["document"])
        out[line["id"]] = {"id": line["id"], "result": result, "document": item["document"], "our_amount": item["amount"],
                           "difference": _d(line["amount"]) - item["amount"], "note": note}

    for l in lines:                                                         # decisions already made stand
        if l.get("result") in PERSON_DECIDED:
            ours = next((i for i in items if i["document"] == l.get("document")), None)
            out[l["id"]] = {"id": l["id"], "result": l["result"], "document": l.get("document") or "",
                            "our_amount": ours["amount"] if ours else None, "difference": (_d(l["amount"]) - ours["amount"]) if ours else None, "note": l.get("note") or ""}
    todo = [l for l in lines if l["id"] not in out]
    # 1. the insurer quotes one of our references
    for l in todo:
        key = norm(l.get("reference"))
        if not key:
            continue
        hits = [i for i in free(l["kind"]) if key in i["keys"]]
        if hits:
            best = min(hits, key=lambda i: abs(_d(l["amount"]) - i["amount"]))
            exact = abs(_d(l["amount"]) - best["amount"]) <= tol
            take(l, best, MATCHED if exact else DIFFERS, "" if exact else f"The insurer shows {_d(l['amount']):,.2f}, our books show {best['amount']:,.2f}.")
    # 2. no usable reference: same amount, close in date, and only one candidate
    for l in [l for l in todo if l["id"] not in out]:
        cands = [i for i in free(l["kind"]) if abs(_d(l["amount"]) - i["amount"]) <= tol
                 and (not l.get("line_date") or not i["date"] or abs((_date(l["line_date"]) - i["date"]).days) <= window_days)]
        if len(cands) == 1:
            take(l, cands[0], SUGGESTED, "Same amount and close in date, no reference quoted. Confirm it is the same item.")
        elif len(cands) > 1:
            out[l["id"]] = {"id": l["id"], "result": MISSING, "document": "", "our_amount": None, "difference": None,
                            "note": f"{len(cands)} items of the same amount: " + ", ".join(c["document"] for c in cands[:5]) + ". Pick the right one."}
    for l in lines:
        out.setdefault(l["id"], {"id": l["id"], "result": MISSING, "document": "", "our_amount": None, "difference": None, "note": "Not found in our books."})
    return {"lines": [out[l["id"]] for l in lines], "not_on_statement": [i for i in items if i["document"] not in used]}


def summarise(lines: Iterable[Mapping], not_on_statement: Iterable[Mapping], statement_total=None) -> Dict[str, object]:
    lines, rest = list(lines), list(not_on_statement)
    count = lambda r: sum(1 for l in lines if l["result"] == r)
    stmt = sum((_d(l["amount"]) for l in lines if l["kind"] == "Premium"), Decimal(0))
    diff = sum((_d(l["difference"]) for l in lines if l.get("difference") is not None and l["result"] in (DIFFERS, SUGGESTED, MATCHED)), Decimal(0))
    unlisted = sum((i["amount"] for i in rest if i["kind"] == "Premium"), Decimal(0))
    notes = []
    if statement_total is not None and abs(_d(statement_total) - stmt) > Decimal("0.01"):
        notes.append(f"The statement lines add up to {stmt:,.2f} but the statement total is {_d(statement_total):,.2f}. A line may be missing or mistyped.")
    return {"matched": count(MATCHED), "differs": count(DIFFERS), "suggested": count(SUGGESTED), "missing": count(MISSING),
            "confirmed": count(CONFIRMED), "disputed": count(DISPUTED), "not_on_statement": len(rest),
            "premium_difference": diff, "premium_not_on_statement": unlisted, "notes": notes}


def summary_text(s: Mapping) -> str:
    out = [f"Matched {s['matched']}, amount differs {s['differs']}, suggested {s['suggested']}, not in our books {s['missing']}, confirmed {s['confirmed']}, disputed {s['disputed']}.",
           f"In our books but not on the statement: {s['not_on_statement']} item(s), premium {s['premium_not_on_statement']:,.2f}.",
           f"Premium difference on lines found: {s['premium_difference']:,.2f}."]
    return "\n".join(out + list(s["notes"]))


def ready_to_review(lines: Iterable[Mapping]) -> List[str]:
    """Problems that stop a reconciliation being marked Reviewed. A person must decide on anything the rules could not settle."""
    problems = []
    for n, l in enumerate(lines, 1):
        if l["result"] == SUGGESTED:
            problems.append(f"Line {n}: confirm or dispute the suggested match.")
        elif l["result"] in (DIFFERS, MISSING) and not l.get("note_by_person"):
            problems.append(f"Line {n}: {l['result'].lower()}. Confirm it, dispute it, or write why it can stay.")
        elif l["result"] == DISPUTED and not l.get("note_by_person"):
            problems.append(f"Line {n}: say why it is disputed.")
    return problems


def validate_ai_matches(answer: Mapping, line_ids: Iterable[str], item_documents: Iterable[str]) -> Dict[str, str]:
    """Keep only suggestions that name a line we asked about and an item we offered, one line per item."""
    ids, docs, seen, good = set(line_ids), set(item_documents), set(), {}
    for k, v in answer.items():
        if str(k) in ids and v in docs and v not in seen:
            good[str(k)] = v
            seen.add(v)
    return good
