from datetime import date

from sqlalchemy import func, select

from velora import db, get_doc, get_list
from velora.db.tables import get_table
from velora.reporting import Column, ReportBuilder

from broker.broker_module.doctype.debit_note.debit_note import _settings
from broker.velora_binding import documents as D
from broker.velora_binding.reports import premium_control_rows


def _balances(accounts, as_of):
    ledger = get_table("Account Ledger Record")
    q = select(ledger.c.account, ledger.c.party,
               (func.coalesce(func.sum(ledger.c.base_credit), 0) - func.coalesce(func.sum(ledger.c.base_debit), 0)).label("owed")
               ).where(ledger.c.account.in_(list(accounts.values())), ledger.c.posting_date <= as_of
                       ).group_by(ledger.c.account, ledger.c.party)
    with db.transaction() as conn:
        return [dict(r) for r in conn.execute(q).mappings()]


def execute(filters):
    as_of = filters.get("as_of") or date.today()
    roles = D.role_map_from_settings(_settings())
    accounts = {r: roles[r] for r in ("premium_clearing", "due_to_co_brokers") if roles.get(r)}
    # Money owed to insurers and co-brokers sits on their supplier accounts once Credit Notes are issued; show only
    # suppliers that are insurance parties, filed under the insurer or co-broker line.
    kinds = {}
    for p in get_list("Insurance Party", filters=[["supplier", "is", "set"]], fields=["supplier", "is_insurer", "is_co_broker", "is_reinsurer"],
                      limit=10000, ignore_permissions=True):
        kinds[p["supplier"]] = "due_to_co_brokers" if p["is_co_broker"] and not p["is_insurer"] else "premium_clearing"
    balances = []
    for b in _balances({**accounts, "payable_control": roles["payable_control"]}, as_of):
        if b["account"] == roles["payable_control"]:
            role = kinds.get(b["party"])
            if not role or not accounts.get(role):
                continue
            b = {**b, "account": accounts[role]}
        balances.append(b)
    rows = premium_control_rows(balances, accounts)
    report = ReportBuilder("Premium Control", columns=[
        Column("payee", "Payee"), Column("kind", "Held For"),
        Column("owed", "Amount", "Currency")])
    for r in rows:
        report.row(r)
    return report.build()
