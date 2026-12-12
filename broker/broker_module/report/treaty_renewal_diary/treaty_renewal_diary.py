from datetime import date

from velora import get_list
from velora.reporting import Column, ReportBuilder


def rows_for(treaties, today, within):
    out = []
    for t in treaties:
        if t["status"] in ("Cancelled", "Draft"):
            continue
        days = (t["period_end"] - today).days
        if days > within:
            continue
        out.append({"treaty": t["name"], "treaty_name": t["treaty_name"], "cedant": t["cedant"], "treaty_type": t["treaty_type"], "period_end": t["period_end"], "days_to_expiry": days,
                    "status": t["status"], "placed": t["placed_percent"] or 0, "stage": "Expired" if days < 0 else ("Due now" if days <= 30 else "Upcoming")})
    out.sort(key=lambda r: r["days_to_expiry"])
    return out


def execute(filters):
    within = int(filters.get("within_days") or 90)
    treaties = get_list("Reinsurance Treaty", fields=["name", "treaty_name", "cedant", "treaty_type", "period_end", "status", "placed_percent"], limit=100000, ignore_permissions=True)
    rows = rows_for(treaties, date.today(), within)
    report = ReportBuilder("Treaty Renewal Diary", columns=[
        Column("treaty", "Treaty"), Column("treaty_name", "Name"), Column("cedant", "Cedant"), Column("treaty_type", "Type"), Column("period_end", "Ends", "Date"),
        Column("days_to_expiry", "Days To Expiry", "Int"), Column("stage", "Stage"), Column("status", "Status"), Column("placed", "Placed %", "Float")])
    for r in rows:
        report.row(r)
    return report.build(summary=[{"label": "Treaties in the window", "value": len(rows), "fieldtype": "Int"}, {"label": "Due within 30 days", "value": sum(1 for r in rows if 0 <= r["days_to_expiry"] <= 30), "fieldtype": "Int"}])
