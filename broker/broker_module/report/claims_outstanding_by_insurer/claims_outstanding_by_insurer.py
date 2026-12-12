from collections import defaultdict
from datetime import date
from decimal import Decimal

from velora import get_doc, get_list
from velora.reporting import Column, ReportBuilder

from broker.velora_binding.claims import CLOSED_STATES
from broker.velora_binding.documents import _d

MIN_DAYS = {"Any time": 0, "Over 30 days": 31, "Over 60 days": 61, "Over 90 days": 91}


def by_insurer(claims, today, min_days=0):
    """What each insurer owes, split into ageing buckets by days since the claim was notified."""
    acc = defaultdict(lambda: {"claims": set(), "b0": Decimal(0), "b1": Decimal(0), "b2": Decimal(0), "b3": Decimal(0), "oldest": 0})
    for c in claims:
        if c["status"] in CLOSED_STATES:
            continue
        days = (today - c["notified_date"]).days if c.get("notified_date") else 0
        if days < min_days:
            continue
        for s in c["shares"]:
            owed = _d(s.get("outstanding"), "outstanding")
            if owed <= 0:
                continue
            a = acc[s["insurer"]]
            a["claims"].add(c["name"])
            a["b0" if days <= 30 else "b1" if days <= 60 else "b2" if days <= 90 else "b3"] += owed
            a["oldest"] = max(a["oldest"], days)
    rows = [{"insurer": i, "claims": len(a["claims"]), "bucket_0_30": a["b0"], "bucket_31_60": a["b1"], "bucket_61_90": a["b2"], "bucket_90_plus": a["b3"],
             "total": a["b0"] + a["b1"] + a["b2"] + a["b3"], "oldest_days": a["oldest"]} for i, a in acc.items()]
    rows.sort(key=lambda r: -r["total"])
    return rows


def execute(filters):
    claims = []
    for n in get_list("Claim", fields=["name"], limit=100000, ignore_permissions=True):
        d = get_doc("Claim", n["name"], ignore_permissions=True)
        claims.append({"name": d.name, "status": d.status, "notified_date": d.notified_date,
                       "shares": [{"insurer": r.insurer, "outstanding": r.outstanding} for r in d.insurer_shares or []]})
    rows = by_insurer(claims, date.today(), MIN_DAYS.get(filters.get("older_than"), 0))
    report = ReportBuilder("Claims Outstanding By Insurer", columns=[
        Column("insurer", "Insurer"), Column("claims", "Claims", "Int"), Column("bucket_0_30", "0-30 Days", "Currency"), Column("bucket_31_60", "31-60 Days", "Currency"),
        Column("bucket_61_90", "61-90 Days", "Currency"), Column("bucket_90_plus", "Over 90 Days", "Currency"), Column("total", "Outstanding", "Currency"),
        Column("oldest_days", "Oldest (Days)", "Int")])
    for r in rows:
        report.row({k: (float(v) if isinstance(v, Decimal) else v) for k, v in r.items()})
    return report.build(summary=[{"label": "Insurers owing", "value": len(rows), "fieldtype": "Int"},
                                 {"label": "Outstanding", "value": float(sum((r["total"] for r in rows), Decimal(0))), "fieldtype": "Currency"}])
