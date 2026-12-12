from datetime import date
from decimal import Decimal

from sqlalchemy import func, select

from velora import db, get_doc, get_list, throw
from velora.db.tables import get_table
from velora.reporting import Column, ReportBuilder

from broker.broker_module.doctype.debit_note.debit_note import _settings
from broker.velora_binding import documents as D
from broker.velora_binding.documents import _d


def balances(ledger_rows, names):
    """One row per co-broker from its ledger totals: everything credited to it, everything debited (returns, payments), and the balance owed."""
    rows = []
    for r in ledger_rows:
        credit, debit = _d(r["credit"], "credit"), _d(r["debit"], "debit")
        rows.append({"co_broker": names.get(r["party"], r["party"]), "credited": credit, "debited": debit, "balance": credit - debit})
    rows.sort(key=lambda r: -r["balance"])
    return rows


def execute(filters):
    """With a co-broker chosen: its full account, every credit note, return and payment with a running balance. Otherwise one line per co-broker."""
    parties = {p["supplier"]: p["name"] for p in get_list("Insurance Party", filters=[["supplier", "is", "set"]], fields=["name", "supplier", "is_co_broker"],
                                                           limit=10000, ignore_permissions=True) if p["is_co_broker"]}
    chosen = (filters.get("co_broker") or "").strip()
    if chosen:
        from velora_erp.finance.report.account_ledger.account_ledger import execute as account_ledger
        supplier = get_doc("Insurance Party", chosen, ignore_permissions=True).get("supplier")
        if not supplier:
            throw(f"{chosen} has no Supplier linked, so it has no ledger activity.")
        result = account_ledger({"party": supplier, "party_type": "Supplier", "from_date": filters.get("from_date"), "to_date": filters.get("to_date")})
        result.title = "Co-broker Statement - " + chosen
        return result
    roles = D.role_map_from_settings(_settings())
    ledger = get_table("Account Ledger Record")
    q = select(ledger.c.party, func.coalesce(func.sum(ledger.c.base_credit), 0).label("credit"), func.coalesce(func.sum(ledger.c.base_debit), 0).label("debit")
               ).where(ledger.c.account == roles["payable_control"], ledger.c.party.in_(list(parties)),
                       ledger.c.posting_date <= (filters.get("to_date") or date.today())).group_by(ledger.c.party)
    with db.transaction() as conn:
        rows = balances([dict(r) for r in conn.execute(q).mappings()], parties)
    if filters.get("show") == "With a balance":
        rows = [r for r in rows if r["balance"] != 0]
    report = ReportBuilder("Co-broker Statement", columns=[
        Column("co_broker", "Co-broker"), Column("credited", "Credited", "Currency"), Column("debited", "Returns And Payments", "Currency"), Column("balance", "Balance Owed", "Currency")])
    for r in rows:
        report.row({k: (float(v) if isinstance(v, Decimal) else v) for k, v in r.items()})
    return report.build(summary=[{"label": "Co-brokers", "value": len(rows), "fieldtype": "Int"},
                                 {"label": "Balance owed", "value": float(sum((r["balance"] for r in rows), Decimal(0))), "fieldtype": "Currency"}])
