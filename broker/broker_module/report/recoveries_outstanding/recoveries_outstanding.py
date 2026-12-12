from datetime import date

from velora import get_doc, get_list
from velora.reporting import Column, ReportBuilder


def rows_for(recoveries, today):
    out = []
    for rec in recoveries:
        days = (today - rec["posting_date"]).days
        for r in rec["reinsurers"]:
            share, got = float(r["amount"] or 0), float(r["collected"] or 0)
            if share - got > 0.004:
                out.append({"recovery": rec["name"], "cedant": rec["cedant"], "treaty": rec["treaty"] or rec["fac_placement"], "reinsurer": r["reinsurer"], "layer": r["layer_no"],
                            "posting_date": rec["posting_date"], "days": days, "currency": rec["currency"], "share": share, "collected": got, "outstanding": round(share - got, 2),
                            "settlement": rec["settlement_method"]})
    out.sort(key=lambda r: -r["days"])
    return out


def execute(filters):
    recoveries = []
    for r in get_list("Reinsurance Recovery", filters={"docstatus": 1}, fields=["name"], limit=100000, ignore_permissions=True):
        d = get_doc("Reinsurance Recovery", r["name"], ignore_permissions=True)
        recoveries.append({"name": d.name, "cedant": d.cedant, "treaty": d.treaty, "fac_placement": d.fac_placement, "posting_date": d.posting_date, "currency": d.currency,
                           "settlement_method": d.settlement_method, "reinsurers": [{"reinsurer": x.reinsurer, "layer_no": x.layer_no, "amount": x.amount, "collected": x.collected} for x in d.reinsurers]})
    rows = rows_for(recoveries, date.today())
    if filters.get("reinsurer"):
        rows = [r for r in rows if r["reinsurer"] == filters["reinsurer"]]
    report = ReportBuilder("Recoveries Outstanding", columns=[
        Column("recovery", "Recovery"), Column("cedant", "Cedant"), Column("treaty", "Treaty Or Slip"), Column("reinsurer", "Reinsurer"), Column("layer", "Layer", "Int"),
        Column("posting_date", "Posted", "Date"), Column("days", "Days", "Int"), Column("currency", "Currency"), Column("share", "Share", "Currency"),
        Column("collected", "Collected", "Currency"), Column("outstanding", "Outstanding", "Currency"), Column("settlement", "Settlement")])
    for r in rows:
        report.row(r)
    by_ccy = {}
    for r in rows:
        by_ccy[r["currency"]] = by_ccy.get(r["currency"], 0) + r["outstanding"]
    return report.build(summary=[{"label": "Open reinsurer shares", "value": len(rows), "fieldtype": "Int"}] +
                        [{"label": f"Outstanding {c}", "value": v, "fieldtype": "Currency"} for c, v in sorted(by_ccy.items())])
