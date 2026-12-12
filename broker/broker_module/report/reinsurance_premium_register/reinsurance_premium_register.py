from collections import defaultdict
from datetime import date

from velora import get_list
from velora.reporting import Column, ReportBuilder


def rows_for(bordereaux, slips, treaties, start, end):
    out = []
    for b in bordereaux:
        if b["kind"] != "Premium" or b["period_end"] < start or b["period_start"] > end:
            continue
        t = treaties.get(b["treaty"], {})
        out.append({"kind": "Treaty", "reference": b["name"], "description": t.get("treaty_name", b["treaty"]), "cedant": b["cedant"], "currency": t.get("currency", ""),
                    "period_start": b["period_start"], "gross_premium": float(b["total_premium"] or 0), "ceded_premium": float(b["total_ceded_premium"] or 0),
                    "ceded_return": float(b["total_ceded_return"] or 0), "net_ceded": float(b["total_ceded_premium"] or 0) - float(b["total_ceded_return"] or 0)})
    for s in slips:
        if s["status"] != "Bound" or s["period_start"] < start or s["period_start"] > end:
            continue
        out.append({"kind": "Facultative", "reference": s["name"], "description": s["insured_name"] or s["slip_reference"] or "", "cedant": s["cedant"], "currency": s["currency"],
                    "period_start": s["period_start"], "gross_premium": float(s["premium"] or 0), "ceded_premium": float(s["ceded_premium"] or 0), "ceded_return": 0.0,
                    "net_ceded": float(s["ceded_premium"] or 0)})
    out.sort(key=lambda r: (r["period_start"], r["reference"]))
    return out


def execute(filters):
    start, end = filters["from_date"], filters["to_date"]
    treaties = {t["name"]: t for t in get_list("Reinsurance Treaty", fields=["name", "treaty_name", "currency"], limit=100000, ignore_permissions=True)}
    bdx = get_list("Treaty Bordereau", filters={"status": "Final"}, fields=["name", "treaty", "cedant", "kind", "period_start", "period_end", "total_premium", "total_ceded_premium", "total_ceded_return"], limit=100000, ignore_permissions=True)
    slips = get_list("Facultative Placement", fields=["name", "cedant", "status", "insured_name", "slip_reference", "currency", "period_start", "premium", "ceded_premium"], limit=100000, ignore_permissions=True)
    rows = rows_for(bdx, slips, treaties, start, end)
    if filters.get("cedant"):
        rows = [r for r in rows if r["cedant"] == filters["cedant"]]
    report = ReportBuilder("Reinsurance Premium Register", columns=[
        Column("kind", "Kind"), Column("reference", "Reference"), Column("description", "Treaty Or Insured"), Column("cedant", "Cedant"), Column("currency", "Currency"),
        Column("period_start", "Period Start", "Date"), Column("gross_premium", "Original Premium (100%)", "Currency"), Column("ceded_premium", "Ceded Premium", "Currency"),
        Column("ceded_return", "Ceded Returns", "Currency"), Column("net_ceded", "Net Ceded", "Currency")])
    totals = defaultdict(float)
    for r in rows:
        report.row(r)
        totals[r["currency"]] += r["net_ceded"]
    return report.build(summary=[{"label": f"Net ceded {c}", "value": v, "fieldtype": "Currency"} for c, v in sorted(totals.items())] or [{"label": "Lines", "value": 0, "fieldtype": "Int"}])
