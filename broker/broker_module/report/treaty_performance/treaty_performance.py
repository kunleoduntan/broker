from decimal import Decimal

from velora import get_doc, get_list
from velora.reporting import Column, ReportBuilder

from broker.engine import ValidationError, profit_commission, sliding_scale_rate


def figures(treaty, bordereaux, recoveries):
    prem = sum(float(b["total_ceded_premium"] or 0) - float(b["total_ceded_return"] or 0) for b in bordereaux if b["kind"] == "Premium")
    paid = sum(float(b["total_ceded_paid"] or 0) for b in bordereaux if b["kind"] == "Claims") + sum(float(r["recovery_total"] or 0) for r in recoveries)
    if treaty["treaty_type"] == "Excess of Loss":
        base = float(treaty.get("layer_premium_total") or treaty["adjusted_premium"] or treaty["deposit_premium"] or 0)
        prem = base + sum(float(r["reinstatement_premium"] or 0) for r in recoveries)
    lr = round(paid / prem * 100, 2) if prem else 0
    sliding = None
    if treaty["use_sliding_scale"] and prem:
        try:
            sliding = float(sliding_scale_rate(Decimal(str(lr)), Decimal(str(treaty["ceding_commission_rate"] or 0)), Decimal(str(treaty["provisional_loss_ratio"] or 0)),
                                               Decimal(str(treaty["slide"] or 1)), Decimal(str(treaty["min_commission"] or 0)), Decimal(str(treaty["max_commission"] or 0))))
        except (ValidationError, Exception):
            sliding = None
    rate = sliding if sliding is not None else float(treaty["ceding_commission_rate"] or 0)
    pc = 0.0
    if treaty["profit_commission_rate"] and prem:
        res = profit_commission(Decimal(str(prem)), Decimal(str(round(prem * rate / 100, 2))), 0, Decimal(str(paid)), Decimal(str(treaty["management_expense_rate"] or 0)), Decimal(str(treaty["profit_commission_rate"])))
        pc = float(res.commission)
    return {"ceded_premium": prem, "claims": paid, "loss_ratio": lr, "commission_rate": rate, "profit_commission": pc}


def execute(filters):
    report = ReportBuilder("Treaty Performance", columns=[
        Column("treaty", "Treaty"), Column("treaty_name", "Name"), Column("treaty_type", "Type"), Column("underwriting_year", "UW Year", "Int"), Column("currency", "Currency"),
        Column("ceded_premium", "Ceded Premium", "Currency"), Column("claims", "Claims Recovered", "Currency"), Column("loss_ratio", "Loss Ratio %", "Float"),
        Column("commission_rate", "Indicated Commission %", "Float"), Column("profit_commission", "Indicated Profit Commission", "Currency")])
    fields = ["name", "treaty_name", "treaty_type", "underwriting_year", "currency", "adjusted_premium", "deposit_premium", "use_sliding_scale", "ceding_commission_rate",
              "provisional_loss_ratio", "slide", "min_commission", "max_commission", "profit_commission_rate", "management_expense_rate"]
    rows = 0
    for t in get_list("Reinsurance Treaty", fields=fields, limit=100000, ignore_permissions=True):
        if filters.get("underwriting_year") and int(t["underwriting_year"] or 0) != int(filters["underwriting_year"]):
            continue
        bdx = get_list("Treaty Bordereau", filters={"treaty": t["name"], "status": "Final"}, fields=["kind", "total_ceded_premium", "total_ceded_return", "total_ceded_paid"], limit=100000, ignore_permissions=True)
        recs = get_list("Reinsurance Recovery", filters={"treaty": t["name"], "docstatus": 1}, fields=["recovery_total", "reinstatement_premium"], limit=100000, ignore_permissions=True)
        if t["treaty_type"] == "Excess of Loss":
            t["layer_premium_total"] = sum(float(l.premium or 0) for l in get_doc("Reinsurance Treaty", t["name"], ignore_permissions=True).layers)
        f = figures(t, bdx, recs)
        report.row({"treaty": t["name"], "treaty_name": t["treaty_name"], "treaty_type": t["treaty_type"], "underwriting_year": t["underwriting_year"], "currency": t["currency"], **f})
        rows += 1
    return report.build(summary=[{"label": "Treaties", "value": rows, "fieldtype": "Int"}])
