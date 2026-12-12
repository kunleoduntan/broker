from datetime import date
from decimal import Decimal

from velora.reporting import Column, ReportBuilder

from broker.broker_module.doctype.debit_note.debit_note import _rules, _settings
from broker.velora_binding import insight_data as ID, insights as I
from broker.velora_binding.report_support import as_date, drill


def cap_rows(start, end, currency=None):
    rules = _rules(_settings())
    out = []
    for d in ID.debit_notes(start, end, currency):
        gross = I._d(d["gross_premium"])
        if gross <= 0:
            continue
        rate = I._d(d["commission_total"]) / gross * 100
        rule = rules.cap_rule(d["jurisdiction"] or "NG", d["class_code"], d["posting_date"])
        cap = rule.max_rate if rule else None
        excess = I.cap_excess(rate, cap)
        out.append({"debit_note": d["name"], "policy": d["policy"], "insured_name": d["insured_name"], "class_name": d["class_name"], "currency": d["currency"],
                    "gross_premium": I.money(gross), "commission": I.money(d["commission_total"]), "rate": rate.quantize(Decimal("0.01")), "cap": cap, "excess": excess.quantize(Decimal("0.01")),
                    "excess_amount": I.money(gross * excess / 100), "ceiling": I.cap_penalty_ceiling(gross, excess),
                    "status": "Over cap" if excess > 0 else ("Within cap" if cap is not None else "No cap set")})
    return out


def execute(filters):
    start, end = as_date(filters.get("from_date")), as_date(filters.get("to_date"), date.today())
    rows = cap_rows(start, end, filters.get("currency") or None)
    if filters.get("only_breaches"):
        rows = [r for r in rows if r["status"] == "Over cap"]
    report = ReportBuilder("Commission Cap Check", columns=[
        Column("debit_note", "Debit Note"), Column("policy", "Policy"), Column("insured_name", "Insured"), Column("class_name", "Class"), Column("currency", "Currency"),
        Column("gross_premium", "Gross Premium", "Currency"), Column("commission", "Commission", "Currency"), Column("rate", "Rate %", "Percent"), Column("cap", "Cap %", "Percent"),
        Column("excess", "Over By (points)", "Percent"), Column("excess_amount", "Excess Commission", "Currency"), Column("ceiling", "Penalty Ceiling (5x)", "Currency"), Column("status", "Status")])
    for r in sorted(rows, key=lambda r: (-r["ceiling"], r["debit_note"])):
        report.row(r, links=drill(r, debit_note="Debit Note", policy="Policy"))
    return report.build(notes=["Caps on commission as a share of premium (NIIRA 2025 s.62): motor 12.5%, workmen's compensation 15%, group life 9%, single-premium annuity 3%, other non-life 20%. Changing a rate needs the regulator's approval, and paying or receiving more than the cap can cost up to five times the excess.",
                               "A class gets its own cap only when its class code is motor, workmen_comp, group_life or annuity. Any other class falls under the 20% general cap. The rate is all commission on the Debit Note over its gross premium."])
