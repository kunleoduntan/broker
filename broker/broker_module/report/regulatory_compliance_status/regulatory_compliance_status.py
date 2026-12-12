from datetime import date

from velora.reporting import Column, ReportBuilder

from broker.broker_module.doctype.debit_note.debit_note import _settings
from broker.broker_module.report.commission_cap_check.commission_cap_check import cap_rows
from broker.velora_binding import insight_data as ID, insights as I
from broker.velora_binding.report_support import as_date


def _expiry(report, area, requirement, basis, expiry, as_of, warn, action):
    status, left = I.expiry_status(expiry, as_of, warn)
    report.row({"area": area, "requirement": requirement, "basis": basis, "position": expiry.isoformat() if expiry else "Not recorded in Broker Settings", "due": expiry,
                "days_left": left, "status": status, "action": action if status != "Valid" else ""})


def execute(filters):
    as_of = as_date(filters.get("as_of"), date.today())
    s = _settings()
    warn = int(s.warn_days or 60)
    report = ReportBuilder("Regulatory Compliance Status", columns=[
        Column("area", "Area"), Column("requirement", "Requirement"), Column("basis", "Basis"), Column("position", "Where You Stand"), Column("due", "Date", "Date"),
        Column("days_left", "Days Left", "Int", total="none"), Column("status", "Status"), Column("action", "What To Do")])
    _expiry(report, "Licence", "Broker licence is current", "s.39, s.41: five-year licence, renew within six months of expiry", s.licence_expiry, as_of, warn, "Start renewal and file the evidence of professional body membership.")
    _expiry(report, "Licence", "Professional body membership is current", "s.44(1): evidence of current membership kept", s.ncrib_membership_expiry, as_of, warn, "Renew membership and keep the clearance certificate.")
    _expiry(report, "Indemnity", "Professional indemnity policy is in force", "s.43(a)", s.pi_policy_expiry, as_of, warn, "Renew the indemnity policy before it lapses.")
    base = ID.base_currency()
    prior = ID.debit_notes(date(as_of.year - 1, 1, 1), date(as_of.year - 1, 12, 31), base)
    income = sum((I._d(d["commission_total"]) + I._d(d["admin_fee_total"]) for d in prior), 0)
    need = I.required_indemnity(income)
    held = I.money(s.pi_cover_amount)
    short = need - held
    report.row({"area": "Indemnity", "requirement": "Cover is at least N100 million or half of last year's brokerage income", "basis": "s.43(a)",
                "position": f"Held {held:,.2f} {base}; needed {need:,.2f} (last year's billed brokerage {I.money(income):,.2f})", "due": None, "days_left": None,
                "status": "Valid" if held >= need else ("Not recorded" if held == 0 else "Short"), "action": "" if held >= need else f"Raise cover by {short:,.2f} {base}."})
    due = I.next_30_june(as_of)
    report.row({"area": "Filings", "requirement": "Audited financial statements and revenue account filed", "basis": "s.44(2): by 30 June each year", "position": "Confirm filing with your auditors", "due": due,
                "days_left": (due - as_of).days, "status": "Due soon" if (due - as_of).days <= warn else "Valid", "action": "Send the audited accounts and revenue account to the regulator." if (due - as_of).days <= warn else ""})
    (summary, open_items), _ = ID.remittance(as_of)
    overdue = [s_ for s_ in summary if s_["overdue"] > 0]
    late_total = sum((s_["overdue"] for s_ in overdue), 0)
    report.row({"area": "Premium", "requirement": "All premium collected has been paid to insurers on time", "basis": "s.46(1)(a): auditor's certificate; s.61: payment period",
                "position": f"{len(overdue)} insurer(s) with overdue premium, {I.money(late_total):,.2f} in all" if overdue else "No overdue premium", "due": None, "days_left": None,
                "status": "Overdue" if overdue else "Valid", "action": "Pay the overdue premium and see Unremitted Premium. The auditor cannot certify while any is outstanding." if overdue else ""})
    unpaid = ID._all("Debit Note", [["docstatus", "=", 1], ["posting_date", "<=", as_of], ["payment_status", "in", ["Unpaid", "Part Paid"]]], ID.DN_FIELDS)
    bad = [d for d in unpaid if (d["due_date"] or d["posting_date"]) < as_of and d["policy_start"] <= as_of <= d["policy_end"]]
    report.row({"area": "Premium", "requirement": "No cover is running on unpaid premium", "basis": "s.60: advance payment is a condition of cover", "position": f"{len(bad)} Debit Note(s) overdue on cover in force" if bad else "None",
                "due": None, "days_left": None, "status": "Overdue" if bad else "Valid", "action": "Collect the premium or suspend cover. See Cover Without Premium." if bad else ""})
    caps = [r for r in cap_rows(date(as_of.year - 1, as_of.month, 1), as_of) if r["status"] == "Over cap"]
    report.row({"area": "Commission", "requirement": "No commission above the cap", "basis": "s.62", "position": f"{len(caps)} Debit Note(s) over the cap in the last twelve months" if caps else "None", "due": None,
                "days_left": None, "status": "Overdue" if caps else "Valid", "action": "Review the rates and correct them. See Commission Cap Check." if caps else ""})
    pend = ID._all("Insurance Party", [["kyc_status", "=", "Pending"]], ["name"])
    report.row({"area": "Know your client", "requirement": "Every client's identity is verified", "basis": "Anti-money-laundering rules", "position": f"{len(pend)} party(ies) awaiting KYC" if pend else "None awaiting",
                "due": None, "days_left": None, "status": "Due soon" if pend else "Valid", "action": "Finish the KYC reviews. See KYC Register." if pend else ""})
    return report.build(notes=["Read from the NIIRA 2025 text published by the regulator, sections 39 to 62. Confirm each point with your compliance officer and the regulator's circulars before relying on it.",
                               "Prior-year brokerage is the commission and admin fee billed on Debit Notes in the base currency during the previous calendar year. Dates come from Broker Settings."])
