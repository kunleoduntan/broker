from datetime import date

from velora.reporting import Column, ReportBuilder

from broker.velora_binding import insight_data as ID, insights as I
from broker.velora_binding.report_support import as_date, drill


def execute(filters):
    as_of = as_date(filters.get("as_of"), date.today())
    owing = ID._all("Debit Note", [["docstatus", "=", 1], ["posting_date", "<=", as_of], ["payment_status", "in", ["Unpaid", "Part Paid"]]], ID.DN_FIELDS)
    pol = ID.policies([d["policy"] for d in owing])
    report = ReportBuilder("Cover Without Premium", columns=[
        Column("policy", "Policy"), Column("insured_name", "Insured"), Column("class_name", "Class"), Column("policy_start", "Cover From", "Date"), Column("policy_end", "Cover To", "Date"),
        Column("currency", "Currency"), Column("billed", "Billed", "Currency"), Column("outstanding", "Still Owed", "Currency"), Column("due_date", "Due", "Date"),
        Column("days_past_due", "Days Past Due", "Int", total="none"), Column("situation", "Situation"), Column("debit_note", "Debit Note")])
    billed_policies = set()
    for d in sorted(owing, key=lambda r: (r["due_date"] or r["posting_date"], r["name"])):
        p = pol.get(d["policy"], {})
        due = d["due_date"] or d["posting_date"]
        in_force = d["policy_start"] <= as_of <= d["policy_end"] and p.get("status") in ("Active", "Renewed")
        if not in_force or due >= as_of:
            continue
        row = {"policy": d["policy"], "insured_name": d["insured_name"], "class_name": d["class_name"], "policy_start": d["policy_start"], "policy_end": d["policy_end"], "currency": d["currency"],
               "billed": I.money(d["receivable_total"]), "outstanding": I.outstanding(d), "due_date": due, "days_past_due": (as_of - due).days,
               "situation": "Cover in force, premium overdue", "debit_note": d["name"]}
        report.row(row, links=drill(row, policy="Policy", debit_note="Debit Note"))
    live = ID._all("Policy", [["status", "=", "Active"], ["start_date", "<=", as_of], ["end_date", ">=", as_of]], ["name", "insured_name", "class_name", "start_date", "end_date", "currency", "gross_premium", "debit_note", "legacy_ref"])
    seen = {d["policy"] for d in ID._in("Debit Note", "policy", [p["name"] for p in live], ["policy"], [["docstatus", "=", 1]])}
    for p in live:
        if p["debit_note"] or p["name"] in seen or p.get("legacy_ref"):  # policies brought from the previous system were billed there
            continue
        row = {"policy": p["name"], "insured_name": p["insured_name"], "class_name": p["class_name"], "policy_start": p["start_date"], "policy_end": p["end_date"], "currency": p["currency"],
               "billed": 0, "outstanding": I.money(p["gross_premium"]), "due_date": None, "days_past_due": (as_of - p["start_date"]).days, "situation": "Active, no Debit Note raised", "debit_note": ""}
        report.row(row, links=drill(row, policy="Policy"))
    return report.build(notes=["Advance payment of premium is a condition of cover (NIIRA 2025 s.60); an insurer that grants cover otherwise can be penalised, and the broker's name is on the business.",
                               "Days past due are counted from the due date on the Debit Note (the policy's credit days), or from the start of cover when no Debit Note exists."])
