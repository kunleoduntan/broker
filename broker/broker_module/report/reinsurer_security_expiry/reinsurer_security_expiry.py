from datetime import date

from velora import get_list
from velora.reporting import Column, ReportBuilder


def rows_for(records, today, within):
    out = []
    for r in records:
        until = r["approved_until"]
        days = (until - today).days if until else None
        if r["status"] != "Approved":
            issue = f"Status is {r['status']}"
        elif days is None:
            issue = "No approval date"
        elif days < 0:
            issue = "Expired"
        elif days <= within:
            issue = "Expires soon"
        else:
            continue
        out.append({"reinsurer": r["reinsurer"], "status": r["status"], "rating_agency": r["rating_agency"], "rating": r["rating"], "approved_until": until, "days_left": days, "issue": issue})
    out.sort(key=lambda x: (x["days_left"] is None, x["days_left"] if x["days_left"] is not None else 0))
    return out


def execute(filters):
    within = int(filters.get("within_days") or 90)
    records = get_list("Reinsurer Security", fields=["reinsurer", "status", "rating_agency", "rating", "approved_until"], limit=100000, ignore_permissions=True)
    rows = rows_for(records, date.today(), within)
    report = ReportBuilder("Reinsurer Security Expiry", columns=[
        Column("reinsurer", "Reinsurer"), Column("status", "Status"), Column("rating_agency", "Agency"), Column("rating", "Rating"), Column("approved_until", "Approved Until", "Date"),
        Column("days_left", "Days Left", "Int"), Column("issue", "Issue")])
    for r in rows:
        report.row(r)
    return report.build(summary=[{"label": "Needing attention", "value": len(rows), "fieldtype": "Int"}])
