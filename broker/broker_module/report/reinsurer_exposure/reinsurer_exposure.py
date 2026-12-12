from collections import defaultdict
from decimal import Decimal

from velora import get_doc, get_list
from velora.reporting import Column, ReportBuilder


def exposure(security, slips, treaties):
    """One row per reinsurer from bound slips and bound treaties. Amounts are summed per currency in the row key."""
    acc = defaultdict(lambda: {"slips": 0, "sum_reinsured": Decimal(0), "slip_premium": Decimal(0), "treaty_lines": 0, "layer_limit": Decimal(0)})
    for s in slips:
        for r in s["reinsurers"]:
            if r["status"] == "Declined":
                continue
            a = acc[(r["reinsurer"], s["currency"])]
            a["slips"] += 1; a["sum_reinsured"] += Decimal(str(r["sum_reinsured"] or 0)); a["slip_premium"] += Decimal(str(r["premium"] or 0))
    for t in treaties:
        limits = {l["layer_no"]: Decimal(str(l["limit"] or 0)) for l in t["layers"]}
        for r in t["reinsurers"]:
            if r["status"] == "Declined":
                continue
            a = acc[(r["reinsurer"], t["currency"])]
            a["treaty_lines"] += 1
            if t["treaty_type"] == "Excess of Loss":
                a["layer_limit"] += limits.get(r["layer_no"], Decimal(0)) * Decimal(str(r["signed_line"] or 0)) / Decimal(100)
    sec = {s["reinsurer"]: s for s in security}
    out = []
    for (reinsurer, currency), a in sorted(acc.items()):
        s = sec.get(reinsurer, {})
        out.append({"reinsurer": reinsurer, "currency": currency, "security_status": s.get("status") or "No record", "rating": s.get("rating") or "", "approved_until": s.get("approved_until"),
                    "slips": a["slips"], "sum_reinsured": a["sum_reinsured"], "slip_premium": a["slip_premium"], "treaty_lines": a["treaty_lines"], "layer_limit": a["layer_limit"]})
    return out


def execute(filters):
    security = get_list("Reinsurer Security", fields=["reinsurer", "status", "rating", "approved_until"], limit=100000, ignore_permissions=True)
    slips = [get_doc("Facultative Placement", r["name"], ignore_permissions=True) for r in
             get_list("Facultative Placement", filters={"status": "Bound"}, fields=["name"], limit=100000, ignore_permissions=True)]
    treaties = [get_doc("Reinsurance Treaty", r["name"], ignore_permissions=True) for r in
                get_list("Reinsurance Treaty", filters={"status": "Bound"}, fields=["name"], limit=100000, ignore_permissions=True)]
    pack = lambda d, keys, kids: {**{k: d.get(k) for k in keys}, **{n: [{f: c.get(f) for f in fs} for c in (d.get(n) or [])] for n, fs in kids.items()}}
    slip_rows = [pack(s, ["currency"], {"reinsurers": ["reinsurer", "status", "sum_reinsured", "premium"]}) for s in slips]
    treaty_rows = [pack(t, ["currency", "treaty_type"], {"reinsurers": ["reinsurer", "status", "layer_no", "signed_line"], "layers": ["layer_no", "limit"]}) for t in treaties]
    rows = exposure(security, slip_rows, treaty_rows)
    if filters.get("security") == "Approved only":
        rows = [r for r in rows if r["security_status"] == "Approved"]
    elif filters.get("security") == "Not approved":
        rows = [r for r in rows if r["security_status"] != "Approved"]
    report = ReportBuilder("Reinsurer Exposure", columns=[
        Column("reinsurer", "Reinsurer"), Column("currency", "Currency"), Column("security_status", "Security"), Column("rating", "Rating"), Column("approved_until", "Approved Until", "Date"),
        Column("slips", "Fac Slips", "Int"), Column("sum_reinsured", "Fac Sum Reinsured", "Currency"), Column("slip_premium", "Fac Premium", "Currency"),
        Column("treaty_lines", "Treaty Lines", "Int"), Column("layer_limit", "XL Limit Carried", "Currency")])
    for r in rows:
        report.row({k: (float(v) if isinstance(v, Decimal) else v) for k, v in r.items()})
    return report.build(summary=[{"label": "Reinsurers with exposure", "value": len({r["reinsurer"] for r in rows}), "fieldtype": "Int"},
                                 {"label": "Without approved security", "value": len({r["reinsurer"] for r in rows if r["security_status"] != "Approved"}), "fieldtype": "Int"}])
