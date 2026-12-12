"""Opening unearned commission: reading a pasted list, checking each line against straight-line expectation, and planning the releases.

Pure functions over plain values.
"""
from __future__ import annotations

import csv
import io
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Dict, Iterable, List, Mapping, Optional, Tuple

from ..engine.recognition import release_schedule

KINDS = ("Commission", "Admin fee")
HEADERS = {"policy_ref": ("policy_ref", "policy", "policy no", "policy number", "reference"), "insured": ("insured", "client", "customer"),
           "insurer": ("insurer",), "kind": ("kind", "type"), "start_date": ("start_date", "start", "inception", "inception date"),
           "expiry_date": ("expiry_date", "expiry", "end", "end_date", "expiry date"),
           "original_amount": ("original_amount", "original", "commission", "original commission"),
           "unearned_amount": ("unearned_amount", "unearned", "unutilised", "unutilized", "balance", "unearned commission")}


def _d(v) -> Decimal:
    return Decimal(repr(v)) if isinstance(v, float) else Decimal(str(v if v not in (None, "") else 0))


def _money(v) -> Decimal:
    return _d(v).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def parse_date(text) -> Optional[date]:
    """Dates are read day first (31/12/2026) or as 2026-12-31."""
    if isinstance(text, datetime):
        return text.date()
    if isinstance(text, date):
        return text
    t = str(text or "").strip()
    if not t:
        return None
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y"):
        try:
            return datetime.strptime(t, fmt).date()
        except ValueError:
            pass
    raise ValueError(f"'{t}' is not a date. Use 2026-12-31 or 31/12/2026.")


def parse_lines(text: str) -> Tuple[List[Dict], List[str]]:
    """Read pasted rows (with a header row; comma, tab or semicolon separated). Returns (lines, problems); a problem names its row."""
    text = (text or "").strip("\n\r ")
    if not text:
        return [], ["Paste the list first."]
    sample = text.splitlines()[0]
    delim = max((",", "\t", ";"), key=sample.count)
    rows = list(csv.reader(io.StringIO(text), delimiter=delim))
    header = [h.strip().lower() for h in rows[0]]
    col = {}
    for key, names in HEADERS.items():
        for i, h in enumerate(header):
            if h in names:
                col[key] = i
                break
    problems = [f"The header row has no '{k.replace('_', ' ')}' column." for k in ("policy_ref", "expiry_date", "unearned_amount") if k not in col]
    if problems:
        return [], problems
    lines = []
    for n, r in enumerate(rows[1:], 2):
        if not any(c.strip() for c in r):
            continue
        get = lambda k: r[col[k]].strip() if k in col and col[k] < len(r) else ""
        try:
            kind = get("kind").capitalize() or "Commission"
            kind = "Admin fee" if kind.lower().replace("_", " ") in ("admin fee", "admin", "fee") else kind
            if kind not in KINDS:
                raise ValueError(f"kind '{get('kind')}' must be Commission or Admin fee.")
            line = {"policy_ref": get("policy_ref"), "insured": get("insured"), "insurer": get("insurer"), "kind": kind,
                    "start_date": parse_date(get("start_date")), "expiry_date": parse_date(get("expiry_date")),
                    "original_amount": _money(get("original_amount").replace(",", "")) if get("original_amount") else None,
                    "unearned_amount": _money(get("unearned_amount").replace(",", ""))}
            if not line["policy_ref"]:
                raise ValueError("no policy reference.")
            if line["expiry_date"] is None:
                raise ValueError("no expiry date.")
        except (ValueError, ArithmeticError) as exc:
            problems.append(f"Row {n}: {exc}")
            continue
        lines.append(line)
    return lines, problems


def expected_unearned(original, start, end, cutover) -> Optional[Decimal]:
    """What straight-line gives: the original commission times the days left after cut-over over the days of cover."""
    if original in (None, "") or not start or not end:
        return None
    total = (end - start).days + 1
    left = max(0, (end - cutover).days)
    return _money(_d(original) * min(left, total) / total) if total > 0 else None


def check_lines(lines: Iterable[Mapping], cutover: date) -> Tuple[List[str], List[str]]:
    """(errors, notes). Errors stop submission; notes ask a person to look."""
    errors, notes, seen = [], [], set()
    for n, l in enumerate(lines, 1):
        who = f"Line {n} ({l.get('policy_ref') or 'no reference'})"
        if _d(l.get("unearned_amount")) <= 0:
            errors.append(f"{who}: enter the unearned amount.")
        if not l.get("expiry_date"):
            errors.append(f"{who}: enter the expiry date.")
            continue
        if l["expiry_date"] <= cutover:
            errors.append(f"{who}: the cover ended on or before the cut-over date, so nothing is left to earn.")
        if l.get("start_date") and l["expiry_date"] < l["start_date"]:
            errors.append(f"{who}: the cover ends before it starts.")
        if l.get("original_amount") not in (None, "") and _d(l["unearned_amount"]) > _d(l["original_amount"]):
            errors.append(f"{who}: the unearned amount is more than the original.")
        key = (l.get("policy_ref"), l.get("kind"))
        if key in seen:
            errors.append(f"{who}: listed twice for {l.get('kind')}.")
        seen.add(key)
        exp = expected_unearned(l.get("original_amount"), l.get("start_date"), l["expiry_date"], cutover)
        if exp is not None and abs(exp - _d(l["unearned_amount"])) > max(Decimal(1), exp * Decimal("0.01")):
            notes.append(f"{who}: your old system shows {_money(l['unearned_amount']):,.2f}, straight-line gives {exp:,.2f}. Check it.")
    return errors, notes


def totals(lines: Iterable[Mapping]) -> Dict[str, Decimal]:
    lines = list(lines)
    return {"commission": sum((_d(l["unearned_amount"]) for l in lines if l.get("kind") != "Admin fee"), Decimal(0)),
            "admin_fee": sum((_d(l["unearned_amount"]) for l in lines if l.get("kind") == "Admin fee"), Decimal(0))}


def plan(lines: Iterable[Mapping], cutover: date, method: str = "daily") -> Dict[str, List[Dict]]:
    """Releases from the day after cut-over to each expiry. All lines of one kind are added into one monthly schedule, so it adds up exactly."""
    out: Dict[str, Dict[date, Decimal]] = {"Commission": {}, "Admin fee": {}}
    for l in lines:
        for r in release_schedule(_d(l["unearned_amount"]), cutover + timedelta(days=1), l["expiry_date"], method):
            bucket = out[l.get("kind") or "Commission"]
            bucket[r.release_date] = bucket.get(r.release_date, Decimal(0)) + r.amount
    return {k: [{"release_date": d, "amount": a} for d, a in sorted(v.items())] for k, v in out.items() if v}
