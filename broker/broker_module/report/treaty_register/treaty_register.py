from velora import get_list
from velora.reporting import Column, ReportBuilder


def rows_for(treaties, include_closed):
    out = []
    for t in treaties:
        if not include_closed and t["status"] in ("Expired", "Cancelled"):
            continue
        out.append({"treaty": t["name"], "treaty_name": t["treaty_name"], "cedant": t["cedant"], "treaty_type": t["treaty_type"],
                    "underwriting_year": t["underwriting_year"], "period_start": t["period_start"], "period_end": t["period_end"],
                    "status": t["status"], "placed": t["placed_percent"] or 0, "unplaced": t["unplaced_percent"] or 0, "warning": t["security_warning"] or ""})
    out.sort(key=lambda r: (r["period_start"], r["treaty"]), reverse=True)
    return out


def execute(filters):
    treaties = get_list("Reinsurance Treaty", fields=["name", "treaty_name", "cedant", "treaty_type", "underwriting_year", "period_start", "period_end", "status",
                                                      "placed_percent", "unplaced_percent", "security_warning"], limit=100000, ignore_permissions=True)
    rows = rows_for(treaties, filters.get("include_closed"))
    report = ReportBuilder("Treaty Register", columns=[
        Column("treaty", "Treaty"), Column("treaty_name", "Name"), Column("cedant", "Cedant"), Column("treaty_type", "Type"),
        Column("underwriting_year", "UW Year", "Int"), Column("period_start", "From", "Date"), Column("period_end", "To", "Date"),
        Column("status", "Status"), Column("placed", "Placed %", "Float"), Column("unplaced", "Still To Place %", "Float"), Column("warning", "Security Warning")])
    for r in rows:
        report.row(r)
    return report.build(summary=[{"label": "Treaties", "value": len(rows), "fieldtype": "Int"},
                                 {"label": "Not fully placed", "value": sum(1 for r in rows if r["unplaced"] > 0), "fieldtype": "Int"}])
