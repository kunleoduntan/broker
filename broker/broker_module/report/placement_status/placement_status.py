from datetime import date

from velora import get_list
from velora.reporting import Column, ReportBuilder

OPEN_TREATY = ("Draft", "Placing")
OPEN_FAC = ("Open", "Quoting")


def rows_for(treaties, slips, today):
    out = []
    for t in treaties:
        if t["status"] in OPEN_TREATY or (t["status"] == "Bound" and (t["unplaced_percent"] or 0) > 0):
            out.append({"kind": "Treaty", "reference": t["name"], "description": f"{t['treaty_type']} {t['treaty_name']}", "cedant": t["cedant"], "status": t["status"],
                        "starts": t["period_start"], "days_to_start": (t["period_start"] - today).days, "placed": t["placed_percent"] or 0, "unplaced": t["unplaced_percent"] or 0})
    for s in slips:
        if s["status"] in OPEN_FAC or (s["status"] == "Bound" and (s["unplaced_percent"] or 0) > 0):
            out.append({"kind": "Facultative", "reference": s["name"], "description": s["insured_name"] or s["slip_reference"] or "", "cedant": s["cedant"], "status": s["status"],
                        "starts": s["period_start"], "days_to_start": (s["period_start"] - today).days, "placed": s["placed_percent"] or 0, "unplaced": s["unplaced_percent"] or 0})
    out.sort(key=lambda r: r["days_to_start"])
    return out


def execute(filters):
    treaties = get_list("Reinsurance Treaty", fields=["name", "treaty_name", "treaty_type", "cedant", "status", "period_start", "placed_percent", "unplaced_percent"], limit=100000, ignore_permissions=True)
    slips = get_list("Facultative Placement", fields=["name", "insured_name", "slip_reference", "cedant", "status", "period_start", "placed_percent", "unplaced_percent"], limit=100000, ignore_permissions=True)
    rows = rows_for(treaties, slips, date.today())
    if filters.get("kind") in ("Treaty", "Facultative"):
        rows = [r for r in rows if r["kind"] == filters["kind"]]
    report = ReportBuilder("Placement Status", columns=[
        Column("kind", "Kind"), Column("reference", "Reference"), Column("description", "Description"), Column("cedant", "Cedant"), Column("status", "Status"),
        Column("starts", "Cover Starts", "Date"), Column("days_to_start", "Days To Start", "Int"), Column("placed", "Placed %", "Float"), Column("unplaced", "Still To Place %", "Float")])
    for r in rows:
        report.row(r)
    return report.build(summary=[{"label": "Open placements", "value": len(rows), "fieldtype": "Int"},
                                 {"label": "Starting within 14 days", "value": sum(1 for r in rows if r["days_to_start"] <= 14), "fieldtype": "Int"}])
