"""Premium register and VAT schedule, derived from posted documents (nothing is hand-keyed)."""
from __future__ import annotations

from collections import defaultdict
from decimal import Decimal
from typing import Dict, Iterable, List, Mapping


def _d(v) -> Decimal:
    return Decimal(str(v or 0))


def _month(dt) -> str:
    return f"{dt.year}-{dt.month:02d}"


def premium_register(debit_notes: Iterable[Mapping], returns: Iterable[Mapping], dn_class: Mapping[str, str]) -> List[Dict]:
    """One row per month and class of business. Debit notes add, return premiums subtract."""
    acc: Dict[tuple, Dict[str, Decimal]] = defaultdict(lambda: defaultdict(Decimal))
    for n in debit_notes:
        a = acc[(_month(n["posting_date"]), n["class_code"])]
        a["gross"] += _d(n["gross_premium"]); a["commission"] += _d(n["commission_total"])
        a["vat_commission"] += _d(n["tax_on_commission"]); a["admin_fee"] += _d(n["admin_fee_total"])
        a["vat_admin_fee"] += _d(n["tax_on_admin_fee"]); a["levies"] += _d(n["levy_total"]); a["count"] += 1
    for r in returns:
        a = acc[(_month(r["posting_date"]), dn_class.get(r["debit_note"], "(unknown)"))]
        a["returned"] += _d(r["return_gross"]); a["commission"] -= _d(r["commission_returned"])
        a["vat_commission"] -= _d(r["tax_returned"])
    rows = []
    for (month, cls), a in sorted(acc.items()):
        rows.append({"month": month, "class_code": cls, "gross": a["gross"], "returned": a["returned"],
                     "net_premium_written": a["gross"] - a["returned"], "commission": a["commission"],
                     "vat_commission": a["vat_commission"], "admin_fee": a["admin_fee"],
                     "vat_admin_fee": a["vat_admin_fee"], "levies": a["levies"]})
    return rows


def vat_schedule(register_rows: Iterable[Mapping]) -> List[Dict]:
    """Output VAT by month, from the premium register rows."""
    acc: Dict[str, Dict[str, Decimal]] = defaultdict(lambda: defaultdict(Decimal))
    for r in register_rows:
        a = acc[r["month"]]
        a["vat_commission"] += _d(r["vat_commission"]); a["vat_admin_fee"] += _d(r["vat_admin_fee"])
    return [{"month": m, "vat_commission": a["vat_commission"], "vat_admin_fee": a["vat_admin_fee"],
             "total_output_vat": a["vat_commission"] + a["vat_admin_fee"]} for m, a in sorted(acc.items())]
