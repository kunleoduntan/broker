from decimal import Decimal

from velora import get_doc, get_list
from velora.reporting import Column, ReportBuilder

from broker.engine import quantize
from broker.velora_binding.documents import _d


def schedule_rows(policies, only_co_insured=True, lead_only=False):
    """One row per policy and insurer, with the premium and commission that insurer's share carries."""
    out = []
    for p in policies:
        if p["status"] in ("Draft", "Cancelled"):
            continue
        if only_co_insured and len(p["insurers"]) < 2:
            continue
        gross, insured = _d(p["gross_premium"], "premium"), _d(p["sum_insured"], "sum insured")
        for r in p["insurers"]:
            lead = bool(int(r.get("is_lead") or 0)) or len(p["insurers"]) == 1
            if lead_only and not lead:
                continue
            share = _d(r["proportion"], "share")
            premium = quantize(gross * share / 100, 2)
            commission = quantize(premium * _d(r.get("commission_rate"), "rate") / 100, 2)
            out.append({"policy": p["name"], "insured": p["insured_name"], "insurer": r["insurer"], "role": "Lead" if lead else "Co-insurer", "share_pct": share,
                        "insurer_policy_no": r.get("insurer_policy_no") or "", "sum_insured_share": quantize(insured * share / 100, 2), "premium_share": premium,
                        "commission_rate": _d(r.get("commission_rate"), "rate"), "commission": commission, "net_premium": premium - commission})
    out.sort(key=lambda r: (r["policy"], r["role"] != "Lead"))
    return out


def execute(filters):
    policies = []
    for n in get_list("Policy", fields=["name"], limit=100000, ignore_permissions=True):
        d = get_doc("Policy", n["name"], ignore_permissions=True)
        policies.append({"name": d.name, "insured_name": d.get("insured_name") or d.insured, "status": d.status, "gross_premium": d.gross_premium, "sum_insured": d.sum_insured,
                         "insurers": [{k: r.get(k) for k in ("insurer", "proportion", "commission_rate", "is_lead", "insurer_policy_no")} for r in d.insurers or []]})
    rows = schedule_rows(policies, filters.get("scope") != "All policies", bool(int(filters.get("lead_only") or 0)))
    report = ReportBuilder("Co-insurance Schedule", columns=[
        Column("policy", "Policy"), Column("insured", "Insured"), Column("insurer", "Insurer"), Column("role", "Role"), Column("share_pct", "Share %", "Float"),
        Column("insurer_policy_no", "Insurer Policy No."), Column("sum_insured_share", "Sum Insured Share", "Currency"), Column("premium_share", "Premium", "Currency"),
        Column("commission_rate", "Commission %", "Float"), Column("commission", "Commission", "Currency"), Column("net_premium", "Net Premium", "Currency")])
    for r in rows:
        report.row({k: (float(v) if isinstance(v, Decimal) else v) for k, v in r.items()})
    return report.build(summary=[{"label": "Insurer shares", "value": len(rows), "fieldtype": "Int"},
                                 {"label": "Premium", "value": float(sum((r["premium_share"] for r in rows), Decimal(0))), "fieldtype": "Currency"}])
