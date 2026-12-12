from datetime import date

from velora import get_list
from velora.reporting import Column, ReportBuilder

from broker.velora_binding.claims import CLOSED_STATES, ageing_bucket


def register_rows(claims, today):
    rows = []
    for c in claims:
        days = (today - c["notified_date"]).days
        outstanding = max(float(c.get("assessed_amount") or c.get("claimed_amount") or 0) - float(c.get("settled_amount") or 0), 0)
        rows.append({"claim": c["name"], "policy": c["policy"], "insurer": c["insurer"], "status": c["status"], "loss_date": c["loss_date"],
                     "days_open": days, "ageing": ageing_bucket(days), "claimed": c.get("claimed_amount") or 0,
                     "settled": c.get("settled_amount") or 0, "outstanding": 0 if c["status"] in CLOSED_STATES else outstanding})
    rows.sort(key=lambda r: -r["days_open"])
    return rows


def execute(filters):
    claims = get_list("Claim", fields=["name", "policy", "insurer", "status", "loss_date", "notified_date", "claimed_amount", "assessed_amount", "settled_amount"],
                      limit=100000, ignore_permissions=True)
    if not filters.get("include_closed"):
        claims = [c for c in claims if c["status"] not in CLOSED_STATES]
    report = ReportBuilder("Claims Register", columns=[
        Column("claim", "Claim"), Column("policy", "Policy"), Column("insurer", "Insurer"), Column("status", "Status"),
        Column("loss_date", "Date of Loss", "Date"), Column("days_open", "Days Open", "Int"), Column("ageing", "Ageing"),
        Column("claimed", "Claimed", "Currency"), Column("settled", "Settled", "Currency"), Column("outstanding", "Outstanding", "Currency")])
    rows = register_rows(claims, date.today())
    for r in rows:
        report.row(r)
    return report.build(summary=[{"label": "Open claims", "value": len(rows), "fieldtype": "Int"},
                                 {"label": "Outstanding", "value": sum(float(r["outstanding"]) for r in rows), "fieldtype": "Currency"}])
