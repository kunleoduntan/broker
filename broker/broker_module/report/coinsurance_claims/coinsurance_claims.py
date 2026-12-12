from datetime import date
from decimal import Decimal

from velora import get_doc, get_list
from velora.reporting import Column, ReportBuilder

from broker.velora_binding.claims import CLOSED_STATES
from broker.velora_binding.documents import _d


def share_rows(claims, today, only_co_insured=True, include_closed=False):
    """One row per claim and insurer. A claim with a single insurer is shown only when asked for."""
    out = []
    for c in claims:
        if not include_closed and c["status"] in CLOSED_STATES:
            continue
        if only_co_insured and len(c["shares"]) < 2:
            continue
        days = (today - c["notified_date"]).days if c.get("notified_date") else 0
        for s in c["shares"]:
            out.append({"claim": c["name"], "policy": c["policy"], "insurer": s["insurer"], "role": "Lead" if int(s.get("is_lead") or 0) else "Co-insurer",
                        "share_pct": _d(s.get("share_pct"), "share"), "insurer_claim_no": s.get("insurer_claim_no") or "", "share_status": s.get("share_status") or "",
                        "claimed": _d(s.get("claimed_share"), "claimed"), "assessed": _d(s.get("assessed_amount"), "assessed"),
                        "settled": _d(s.get("settled_amount"), "settled"), "outstanding": _d(s.get("outstanding"), "outstanding"), "days_open": days})
    out.sort(key=lambda r: (-r["days_open"], r["claim"], r["role"] != "Lead"))
    return out


def execute(filters):
    names = get_list("Claim", fields=["name"], limit=100000, ignore_permissions=True)
    claims = []
    for n in names:
        d = get_doc("Claim", n["name"], ignore_permissions=True)
        claims.append({"name": d.name, "policy": d.policy, "status": d.status, "notified_date": d.notified_date,
                       "shares": [{k: r.get(k) for k in ("insurer", "is_lead", "share_pct", "insurer_claim_no", "share_status", "claimed_share",
                                                          "assessed_amount", "settled_amount", "outstanding")} for r in d.insurer_shares or []]})
    rows = share_rows(claims, date.today(), filters.get("scope") != "All claims", filters.get("show") == "All claims")
    report = ReportBuilder("Co-insurance Claims", columns=[
        Column("claim", "Claim"), Column("policy", "Policy"), Column("insurer", "Insurer"), Column("role", "Role"), Column("share_pct", "Share %", "Float"),
        Column("insurer_claim_no", "Insurer Claim No."), Column("share_status", "Status"), Column("claimed", "Claimed Share", "Currency"),
        Column("assessed", "Assessed", "Currency"), Column("settled", "Settled", "Currency"), Column("outstanding", "Outstanding", "Currency"),
        Column("days_open", "Days Open", "Int")])
    for r in rows:
        report.row({k: (float(v) if isinstance(v, Decimal) else v) for k, v in r.items()})
    return report.build(summary=[{"label": "Insurer shares", "value": len(rows), "fieldtype": "Int"},
                                 {"label": "Outstanding", "value": float(sum((r["outstanding"] for r in rows), Decimal(0))), "fieldtype": "Currency"}])
