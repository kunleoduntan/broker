"""Loads the rows the regulatory and management reports work on. All reads go through Velora's list API with the report's own permissions
bypassed on purpose: a report's access is decided by who may open it, as for the other broker reports."""
from __future__ import annotations

from collections import defaultdict
from datetime import date
from decimal import Decimal
from typing import Dict, Iterable, List, Optional

from sqlalchemy import func, select

from velora import db, get_list
from velora.db.tables import get_table

from broker.broker_module.doctype.debit_note.debit_note import _settings
from broker.velora_binding import documents as D, insights as I

OWN_SOURCES = ("Credit Note", "Return Premium", "Claim Settlement Note", "Reinsurance Account", "Reinsurance Recovery", "Debit Note", "Producer Statement", "Premium Receipt", "Commission Release")
DN_FIELDS = ["name", "insured", "insured_name", "policy", "posting_date", "policy_start", "policy_end", "jurisdiction", "class_code", "class_name", "currency", "gross_premium",
             "commission_total", "admin_fee_total", "levy_total", "net_premium", "receivable_total", "due_date", "amount_received", "payment_status"]


def _chunks(items: List, n: int = 400):
    for i in range(0, len(items), n):
        yield items[i:i + n]


def _all(doctype, filters, fields, limit=200000):
    # an open-ended period has no bound on that side, so the condition is dropped rather than compared with nothing
    if isinstance(filters, list):
        filters = [f for f in filters if not (isinstance(f, (list, tuple)) and len(f) == 3 and f[1] in (">=", "<=", ">", "<") and f[2] is None)]
    return get_list(doctype, filters=filters, fields=fields, limit=limit, ignore_permissions=True)


def _in(doctype, field, values, fields, extra=None):
    out = []
    for part in _chunks(sorted(set(values))):
        out += _all(doctype, [[field, "in", part]] + (extra or []), fields)
    return out


def base_currency() -> str:
    from velora_erp.finance.multicurrency import base_currency as bc
    return bc() or "NGN"


def parties() -> Dict[str, dict]:
    return {p["name"]: p for p in _all("Insurance Party", [], ["name", "party_name", "supplier", "customer", "is_insurer", "is_insured", "is_co_broker"])}


def class_labels() -> Dict[str, str]:
    """Class code -> the label a return should carry (the regulatory return code when one is set, else the class name)."""
    return {c["name"]: (c.get("regulatory_return_code") or c.get("class_name") or c["name"]) for c in _all("Insurance Class", [], ["name", "class_name", "regulatory_return_code"])}


def debit_notes(start: Optional[date], end: date, currency: Optional[str] = None) -> List[dict]:
    f = [["docstatus", "=", 1], ["posting_date", "<=", end]]
    if start:
        f.append(["posting_date", ">=", start])
    if currency:
        f.append(["currency", "=", currency])
    return _all("Debit Note", f, DN_FIELDS)


def policies(names: Iterable[str]) -> Dict[str, dict]:
    rows = _in("Policy", "name", list(names), ["name", "producer", "producer_name", "business_source", "status", "class_code", "insured", "insured_name", "currency", "start_date", "end_date"])
    return {r["name"]: r for r in rows}


def dn_insurers(dn_names: Iterable[str]) -> Dict[str, List[dict]]:
    out: Dict[str, List[dict]] = defaultdict(list)
    for r in _in("Debit Note Insurer", "parent", list(dn_names), ["parent", "insurer", "insurer_name", "proportion", "commission_rate"]):
        out[r["parent"]].append(r)
    return out


def return_premiums(start: Optional[date], end: date) -> List[dict]:
    f = [["docstatus", "=", 1], ["posting_date", "<=", end]]
    if start:
        f.append(["posting_date", ">=", start])
    return _all("Return Premium", f, ["name", "debit_note", "posting_date", "return_gross", "commission_returned", "tax_returned", "refund_total"])


def receipts(start: Optional[date], end: date, currency: Optional[str] = None) -> List[dict]:
    f = [["docstatus", "=", 1], ["posting_date", "<=", end]]
    if start:
        f.append(["posting_date", ">=", start])
    if currency:
        f.append(["currency", "=", currency])
    return _all("Premium Receipt", f, ["name", "insured", "posting_date", "currency", "amount", "bank_account"])


def receipt_lines(receipt_names: Iterable[str]) -> List[dict]:
    return _in("Premium Receipt Line", "parent", list(receipt_names), ["parent", "debit_note", "amount"])


def insurer_credit_notes(dn_names: Iterable[str]) -> Dict[str, List[dict]]:
    """Premium Credit Notes per Debit Note: what is owed to each insurer."""
    out: Dict[str, List[dict]] = defaultdict(list)
    for r in _in("Credit Note", "debit_note", list(dn_names), ["debit_note", "payee", "payee_name", "amount", "currency"], [["docstatus", "=", 1], ["kind", "=", "Premium"]]):
        out[r["debit_note"]].append(r)
    return out


def collected_for_insurers(as_of: date, days: int) -> List[dict]:
    """Premium received from insureds that belongs to insurers, one item per receipt line and insurer, with its remittance deadline."""
    pmap = parties()
    by_supplier = {p["supplier"]: n for n, p in pmap.items() if p.get("supplier") and p.get("is_insurer")}  # Credit Notes name the insurer by its ERP supplier
    rcs = {r["name"]: r for r in receipts(None, as_of)}
    lines = receipt_lines(rcs)
    dns = {d["name"]: d for d in _in("Debit Note", "name", [l["debit_note"] for l in lines], DN_FIELDS)}
    cns = insurer_credit_notes(dns)
    items = []
    for l in lines:
        dn, rc = dns.get(l["debit_note"]), rcs[l["parent"]]
        if not dn or not D._d(dn["receivable_total"], "receivable_total"):
            continue
        for cn in cns.get(dn["name"], []):
            insurer = by_supplier.get(cn["payee"])
            if not insurer:
                continue
            amount = D._d(l["amount"], "amount") * D._d(cn["amount"], "amount") / D._d(dn["receivable_total"], "receivable_total")
            items.append({"key": (insurer, rc["currency"]), "ref": f"{l['debit_note']} / {l['parent']}", "debit_note": dn["name"], "receipt": l["parent"], "received_on": rc["posting_date"],
                          "deadline": I.remittance_deadline(rc["posting_date"], dn["policy_start"], dn["due_date"], days), "amount": amount, "commission": D._d(dn["commission_total"], "c"),
                          "gross": D._d(dn["gross_premium"], "g"), "insured_name": dn["insured_name"], "policy": dn["policy"]})
    return items


def payment_rows(start: Optional[date], end: date) -> List[dict]:
    """Payments made to insurers: debits on the payables account that did not come from our own documents (the ERP's supplier payments)."""
    roles = D.role_map_from_settings(_settings())
    pmap = parties()
    supplier_to_insurer = {p["supplier"]: n for n, p in pmap.items() if p.get("supplier") and p.get("is_insurer")}
    if not supplier_to_insurer or not roles.get("payable_control"):
        return []
    ledger = get_table("Account Ledger Record")
    q = select(ledger.c.party, ledger.c.currency, ledger.c.posting_date, ledger.c.debit).where(
        ledger.c.account == roles["payable_control"], ledger.c.party.in_(list(supplier_to_insurer)), ledger.c.posting_date <= end,
        ledger.c.source_doctype.notin_(OWN_SOURCES), ledger.c.debit > 0)
    if start:
        q = q.where(ledger.c.posting_date >= start)
    with db.transaction() as conn:
        rows = [dict(r) for r in conn.execute(q).mappings()]
    return [{"insurer": supplier_to_insurer[r["party"]], "currency": r["currency"], "date": r["posting_date"], "amount": Decimal(str(r["debit"]))} for r in rows]


def payments_to_insurers(start: Optional[date], end: date) -> Dict[tuple, Decimal]:
    """Total paid to each insurer, keyed by (insurer party, currency)."""
    out: Dict[tuple, Decimal] = defaultdict(Decimal)
    for r in payment_rows(start, end):
        out[(r["insurer"], r["currency"])] += r["amount"]
    return dict(out)


def remittance(as_of: date, currency: Optional[str] = None):
    s = _settings()
    items = [i for i in collected_for_insurers(as_of, int(s.remittance_days or 30)) if not currency or i["key"][1] == currency]
    paid = {k: v for k, v in payments_to_insurers(None, as_of).items() if not currency or k[1] == currency}
    return I.remittance_position(items, paid, as_of), items
