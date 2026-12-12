from decimal import Decimal

from velora import get_doc, get_list
from velora.reporting import Column, ReportBuilder

from broker.velora_binding.treaties import layer_premium, parse_reinstatements


def rows_for(treaties, recovered, reinstatement_paid):
    """One row per layer. ``recovered`` and ``reinstatement_paid`` are keyed by (treaty, layer_no)."""
    out = []
    for t in treaties:
        for l in sorted(t["layers"], key=lambda x: x["layer_no"]):
            limit = Decimal(str(l["limit"] or 0))
            n = len(parse_reinstatements(l["reinstatements"]))
            capacity = limit * (1 + n)
            got = recovered.get((t["name"], l["layer_no"]), Decimal(0))
            paid_rp = reinstatement_paid.get((t["name"], l["layer_no"]), Decimal(0))
            reinstated = min(got, limit * n)
            used_reinst = (reinstated / limit) if limit else Decimal(0)
            out.append({"treaty": t["name"], "treaty_name": t["treaty_name"], "layer": l["layer_no"], "layer_label": f"{t['treaty_name']} L{l['layer_no']}", "currency": t["currency"],
                        "excess": float(l["excess"] or 0), "limit": float(limit), "reinstatements": n, "capacity": float(capacity), "recovered": float(got),
                        "capacity_left": float(capacity - got), "used_percent": float(round(got / capacity * 100, 2)) if capacity else 0.0,
                        "reinstatements_used": float(round(used_reinst, 2)), "reinstatement_premium": float(paid_rp), "status": t["status"]})
    return out


def execute(filters):
    treaties, recovered, paid = [], {}, {}
    for r in get_list("Reinsurance Treaty", filters={"treaty_type": "Excess of Loss"}, fields=["name"], limit=100000, ignore_permissions=True):
        d = get_doc("Reinsurance Treaty", r["name"], ignore_permissions=True)
        if filters.get("underwriting_year") and int(d.underwriting_year or 0) != int(filters["underwriting_year"]):
            continue
        treaties.append({"name": d.name, "treaty_name": d.treaty_name, "currency": d.currency, "status": d.status,
                         "layers": [{"layer_no": int(l.layer_no), "excess": l.excess, "limit": l.limit, "reinstatements": l.reinstatements} for l in d.layers]})
    for r in get_list("Reinsurance Recovery", filters={"docstatus": 1}, fields=["name", "treaty"], limit=100000, ignore_permissions=True):
        if not r["treaty"]:
            continue
        d = get_doc("Reinsurance Recovery", r["name"], ignore_permissions=True)
        for l in d.layers:
            k = (d.treaty, int(l.layer_no))
            recovered[k] = recovered.get(k, Decimal(0)) + Decimal(str(l.recovery or 0))
            paid[k] = paid.get(k, Decimal(0)) + Decimal(str(l.reinstatement_premium or 0))
    rows = rows_for(treaties, recovered, paid)
    report = ReportBuilder("Layer Capacity", columns=[
        Column("treaty", "Treaty"), Column("treaty_name", "Name"), Column("layer", "Layer", "Int"), Column("layer_label", "Layer Name"), Column("currency", "Currency"), Column("status", "Status"),
        Column("excess", "Excess", "Currency"), Column("limit", "Limit", "Currency"), Column("reinstatements", "Reinstatements", "Int"), Column("capacity", "Annual Capacity", "Currency"),
        Column("recovered", "Recovered", "Currency"), Column("capacity_left", "Capacity Left", "Currency"), Column("used_percent", "Used %", "Float"),
        Column("reinstatements_used", "Reinstatements Used", "Float"), Column("reinstatement_premium", "Reinstatement Premium", "Currency")])
    for r in rows:
        report.row(r)
    return report.build(summary=[{"label": "Layers", "value": len(rows), "fieldtype": "Int"}, {"label": "Over 80% used", "value": sum(1 for r in rows if r["used_percent"] >= 80), "fieldtype": "Int"}])
