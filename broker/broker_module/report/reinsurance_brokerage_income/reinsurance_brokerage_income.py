from collections import defaultdict

from velora import get_doc, get_list
from velora.reporting import Column, ReportBuilder


def rows_for(accounts, slips, start, end):
    out = []
    for a in accounts:
        if start <= a["posting_date"] <= end:
            out.append({"source": "Account", "reference": a["name"], "cedant": a["cedant"], "currency": a["currency"], "posting_date": a["posting_date"], "brokerage": float(a["brokerage_total"] or 0)})
    for s in slips:
        if s["status"] == "Bound" and start <= s["period_start"] <= end:
            out.append({"source": "Slip", "reference": s["name"], "cedant": s["cedant"], "currency": s["currency"], "posting_date": s["period_start"], "brokerage": float(s["brokerage_total"] or 0)})
    out.sort(key=lambda r: (r["posting_date"], r["reference"]))
    return out


def execute(filters):
    accounts = get_list("Reinsurance Account", filters={"docstatus": 1}, fields=["name", "cedant", "currency", "posting_date", "brokerage_total"], limit=100000, ignore_permissions=True)
    slips = get_list("Facultative Placement", fields=["name", "cedant", "currency", "status", "period_start", "brokerage_total"], limit=100000, ignore_permissions=True)
    rows = rows_for(accounts, slips, filters["from_date"], filters["to_date"])
    report = ReportBuilder("Reinsurance Brokerage Income", columns=[
        Column("source", "Source"), Column("reference", "Reference"), Column("cedant", "Cedant"), Column("currency", "Currency"), Column("posting_date", "Date", "Date"), Column("brokerage", "Brokerage", "Currency")])
    by = defaultdict(float)
    for r in rows:
        report.row(r)
        by[(r["source"], r["currency"])] += r["brokerage"]
    return report.build(summary=[{"label": f"{s} brokerage {c}", "value": v, "fieldtype": "Currency"} for (s, c), v in sorted(by.items())] or [{"label": "Lines", "value": 0, "fieldtype": "Int"}])
