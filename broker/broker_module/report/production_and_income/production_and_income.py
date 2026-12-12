from datetime import date
from decimal import Decimal

from velora.reporting import Column, ReportBuilder

from broker.velora_binding import insight_data as ID, insights as I
from broker.velora_binding.report_support import as_date, month_key

MEASURES = ["gross", "returned", "commission", "commission_returned", "admin_fee", "levy"]
GROUPS = {"Class": "class_label", "Insurer": "insurer", "Producer": "producer", "Insured": "insured", "Month": "month", "Business Source": "source"}


def facts(start, end, currency, group_by):
    """One fact per Debit Note (split by insurer share when grouping by insurer) and one per Return Premium."""
    labels, pmap = ID.class_labels(), ID.parties()
    dns = ID.debit_notes(start, end, currency)
    pol = ID.policies([d["policy"] for d in dns])
    shares = ID.dn_insurers([d["name"] for d in dns]) if group_by == "Insurer" else {}
    out = []
    for d in dns:
        p = pol.get(d["policy"], {})
        base = {"class_label": labels.get(d["class_code"], d["class_name"] or d["class_code"]), "producer": p.get("producer_name") or "(direct)", "insured": d["insured_name"], "month": month_key(d["posting_date"]),
                "source": p.get("business_source") or "", "n": 1}
        parts = [(sh["insurer_name"] or pmap.get(sh["insurer"], {}).get("party_name", sh["insurer"]), I._d(sh["proportion"]) / 100) for sh in shares.get(d["name"], [])] if group_by == "Insurer" else [("", Decimal(1))]
        for name, part in parts or [("(none)", Decimal(1))]:
            out.append({**base, "insurer": name, "gross": I._d(d["gross_premium"]) * part, "returned": 0, "commission": I._d(d["commission_total"]) * part, "commission_returned": 0,
                        "admin_fee": I._d(d["admin_fee_total"]) * part, "levy": I._d(d["levy_total"]) * part})
    rets = ID.return_premiums(start, end)
    if rets:
        by_name = {d["name"]: d for d in ID._in("Debit Note", "name", [r["debit_note"] for r in rets], ID.DN_FIELDS)}
        rpol = ID.policies([d["policy"] for d in by_name.values()])
        rshares = ID.dn_insurers(by_name) if group_by == "Insurer" else {}
        for r in rets:
            d = by_name.get(r["debit_note"])
            if not d or (currency and d["currency"] != currency):
                continue
            p = rpol.get(d["policy"], {})
            base = {"class_label": labels.get(d["class_code"], d["class_name"] or d["class_code"]), "producer": p.get("producer_name") or "(direct)", "insured": d["insured_name"],
                    "month": month_key(r["posting_date"]), "source": p.get("business_source") or "", "n": 0}
            parts = [(sh["insurer_name"] or sh["insurer"], I._d(sh["proportion"]) / 100) for sh in rshares.get(d["name"], [])] if group_by == "Insurer" else [("", Decimal(1))]
            for name, part in parts or [("(none)", Decimal(1))]:
                out.append({**base, "insurer": name, "gross": 0, "returned": I._d(r["return_gross"]) * part, "commission": 0, "commission_returned": I._d(r["commission_returned"]) * part,
                            "admin_fee": 0, "levy": 0})
    return out


def execute(filters):
    start, end = as_date(filters.get("from_date")), as_date(filters.get("to_date"), date.today())
    group_by = filters.get("group_by") or "Class"
    key = GROUPS[group_by]
    cur = filters.get("currency") or ID.base_currency()
    groups = I.group_totals(facts(start, end, cur, group_by), key, MEASURES + ["n"])
    report = ReportBuilder("Production and Income", columns=[
        Column("group", group_by), Column("policies", "Debit Notes", "Int"), Column("gross_premium", "Gross Premium", "Currency"), Column("returned", "Returned", "Currency"),
        Column("net_premium", "Net Premium", "Currency"), Column("commission", "Commission", "Currency"), Column("commission_returned", "Commission Returned", "Currency"),
        Column("admin_fee", "Admin Fee", "Currency"), Column("levy", "Levy Borne", "Currency"), Column("income", "Brokerage Income", "Currency"),
        Column("avg_rate", "Average Commission %", "Percent"), Column("share", "Share Of Premium %", "Percent"), Column("cumulative", "Running Share %", "Percent")])
    ordered = sorted(groups, key=lambda g: g[key]) if key == "month" else groups
    for g in ordered:
        net_commission = g["commission"] - g["commission_returned"]
        report.row({"group": g[key], "policies": int(g["n"]), "gross_premium": I.money(g["gross"]), "returned": I.money(g["returned"]), "net_premium": I.money(g["gross"] - g["returned"]),
                    "commission": I.money(g["commission"]), "commission_returned": I.money(g["commission_returned"]), "admin_fee": I.money(g["admin_fee"]), "levy": I.money(g["levy"]),
                    "income": I.money(net_commission + g["admin_fee"] - g["levy"]), "avg_rate": I.pct(net_commission, g["gross"] - g["returned"]), "share": g["share"], "cumulative": g["cumulative"]})
    total_net = sum((g["gross"] - g["returned"] for g in groups), Decimal(0))
    heads = [{"label": f"Net premium ({cur})", "value": I.money(total_net), "fieldtype": "Currency"},
             {"label": f"Brokerage income ({cur})", "value": I.money(sum((g["commission"] - g["commission_returned"] + g["admin_fee"] - g["levy"] for g in groups), Decimal(0))), "fieldtype": "Currency"}]
    if groups:
        heads.append({"label": f"Largest {group_by.lower()} share", "value": groups[0]["share"] if key != "month" else max(g["share"] for g in groups), "fieldtype": "Percent"})
    return report.build(summary=heads, notes=[f"Debit Notes dated {start.isoformat()} to {end.isoformat()} in {cur}; Return Premiums are shown in the period they were issued. Brokerage income is commission less commission returned, plus admin fee, less the levy the broker bears.",
                                              "This is billed income. What has been earned so far in the books (deferred commission released over the life of the cover) is on the Commission Statement. Grouped by insurer, each Debit Note is split by the insurers' shares. Share and running share are of gross premium written."])
