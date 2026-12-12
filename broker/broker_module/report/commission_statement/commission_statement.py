from datetime import date

from sqlalchemy import func, select

from velora import db, throw
from velora.db.tables import get_table
from velora.reporting import Column, ReportBuilder

from broker.broker_module.doctype.debit_note.debit_note import _settings
from broker.velora_binding import documents as D
from broker.velora_binding.reports import STATEMENT_ROLES, commission_statement_rows


def _sums(accounts, lo, hi):
    ledger = get_table("Account Ledger Record")
    q = select(ledger.c.account, func.coalesce(func.sum(ledger.c.base_debit), 0).label("debit"),
               func.coalesce(func.sum(ledger.c.base_credit), 0).label("credit")).where(ledger.c.account.in_(list(accounts.values())))
    if lo:
        q = q.where(ledger.c.posting_date >= lo)
    if hi:
        q = q.where(ledger.c.posting_date <= hi)
    q = q.group_by(ledger.c.account)
    by_account = {}
    with db.transaction() as conn:
        for r in conn.execute(q).mappings():
            by_account[r["account"]] = {"debit": r["debit"], "credit": r["credit"]}
    return {role: by_account[acc] for role, acc in accounts.items() if acc in by_account}


def execute(filters):
    start, end = filters.get("from_date"), filters.get("to_date") or date.today()
    if not start or start > end:
        throw("Enter a From Date that is not after the To Date.")
    roles = D.role_map_from_settings(_settings())
    accounts = {r: roles[r] for r, _, _ in STATEMENT_ROLES if roles.get(r)}
    from datetime import timedelta
    rows = commission_statement_rows(_sums(accounts, None, start - timedelta(days=1)), _sums(accounts, start, end))
    report = ReportBuilder("Commission Statement", columns=[
        Column("item", "Item"), Column("opening", "Opening", "Currency"), Column("added", "Added / Earned", "Currency"),
        Column("released", "Released", "Currency"), Column("closing", "Closing", "Currency")])
    for r in rows:
        report.row(r)
    return report.build()
