from collections import defaultdict

from velora import get_doc, get_list
from velora.reporting import Column, ReportBuilder


def rows_for(accounts, start, end):
    """One row per reinsurer and currency. A positive net is payable by the reinsurer to the broker's cedant side; a negative net is due from the reinsurer."""
    acc = defaultdict(lambda: {"accounts": 0, "net": 0.0, "last": None})
    for a in accounts:
        if not (start <= a["posting_date"] <= end):
            continue
        for r in a["reinsurers"]:
            k = (r["reinsurer"], a["currency"])
            acc[k]["accounts"] += 1
            acc[k]["net"] += float(r["net"] or 0)
            acc[k]["last"] = max(filter(None, [acc[k]["last"], a["posting_date"]]))
    return [{"reinsurer": k[0], "currency": k[1], "accounts": v["accounts"], "net": round(v["net"], 2), "last_account": v["last"],
             "direction": "Payable to reinsurer" if v["net"] > 0 else ("Due from reinsurer" if v["net"] < 0 else "Settled")} for k, v in sorted(acc.items())]


def execute(filters):
    accounts = []
    for r in get_list("Reinsurance Account", filters={"docstatus": 1}, fields=["name"], limit=100000, ignore_permissions=True):
        d = get_doc("Reinsurance Account", r["name"], ignore_permissions=True)
        accounts.append({"posting_date": d.posting_date, "currency": d.currency, "reinsurers": [{"reinsurer": x.reinsurer, "net": x.net} for x in d.reinsurers]})
    rows = rows_for(accounts, filters["from_date"], filters["to_date"])
    report = ReportBuilder("Reinsurer Account Balances", columns=[
        Column("reinsurer", "Reinsurer"), Column("currency", "Currency"), Column("accounts", "Accounts", "Int"), Column("net", "Net Balance", "Currency"),
        Column("direction", "Direction"), Column("last_account", "Last Account", "Date")])
    for r in rows:
        report.row(r)
    return report.build(summary=[{"label": "Reinsurers", "value": len({r["reinsurer"] for r in rows}), "fieldtype": "Int"}])
