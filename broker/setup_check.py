"""Is this company ready to start? One list of what is in place and what is missing, with how to fix each."""
from __future__ import annotations

from datetime import date
from typing import List

from velora import get_list

OK, MISSING, WARN = "Ready", "Missing", "Check"


def _n(doctype, filters=None) -> int:
    return len(get_list(doctype, filters=filters or {}, fields=["name"], limit=5, ignore_permissions=True))


def checks(today: date = None) -> List[dict]:
    today = today or date.today()
    out: List[dict] = []

    def add(area, check, status, detail, fix=""):
        out.append({"area": area, "check": check, "status": status, "detail": detail, "fix": fix if status != OK else ""})

    rows = get_list("Broker Settings", fields=["name"], limit=1, ignore_permissions=True)
    if not rows:
        add("Settings", "Broker Settings exist", MISSING, "Nothing is set up yet.", "Run python -m broker.starter install.")
        return out
    from broker.broker_module.doctype.debit_note.debit_note import _rules, _settings
    from broker.engine.roles import required_roles
    from broker.velora_binding import documents as D
    s = _settings()
    add("Settings", "Broker Settings exist", OK, s.name)
    mapped = D.role_map_from_settings(s)
    need = required_roles(_rules(s), D.options_from_settings(s))
    gaps = [r for r in need if not mapped.get(r)]
    add("Accounts", "Every posting account is mapped", OK if not gaps else MISSING, "All mapped." if not gaps else f"{len(gaps)} not mapped: {', '.join(gaps)}",
        "Run python -m broker.starter install to create and map them, or map them in Broker Settings.")
    year = get_list("Financial Year", filters={"status": "Open"}, fields=["name", "start_date", "end_date"], limit=20, ignore_permissions=True)
    live = [y for y in year if y["start_date"] <= today <= y["end_date"]]
    add("Accounts", "A financial year is open for today", OK if live else MISSING, live[0]["name"] if live else "No open financial year covers today.", "Create and open this year's Financial Year and its periods.")
    banked = [r for r in s.receipt_accounts or []]
    add("Accounts", "Receiving accounts are set up", OK if banked and any(int(r.is_default or 0) for r in banked) else MISSING,
        f"{len(banked)} set up." if banked else "Premium Receipts have no account to be banked into.",
        "Add them in Broker Settings under Where Receipts Are Banked, and mark one as the default, or run python -m broker.starter install.")
    add("Accounts", "A bank or cash account exists for receipts", OK if _n("Account", {"account_type": "BANK"}) or _n("Account", {"account_type": "CASH"}) else MISSING,
        "A bank or cash account was found." if _n("Account", {"account_type": "BANK"}) or _n("Account", {"account_type": "CASH"}) else "Receipts need an account of type Bank or Cash.", "Add the bank account in the chart of accounts.")
    add("Business", "Classes of business", OK if _n("Insurance Class") else MISSING, "Defined." if _n("Insurance Class") else "No class of business yet.", "Add classes such as Motor, Fire and Marine, or load them with the data import.")
    add("Business", "At least one insurer", OK if _n("Insurance Party", {"is_insurer": 1}) else WARN, "Found." if _n("Insurance Party", {"is_insurer": 1}) else "No insurer yet. Normal on day one.", "Name the insurer on your first Debit Note. It becomes an insurer, with its ERP Supplier, there.")
    add("Business", "At least one insured", OK if _n("Insurance Party", {"is_insured": 1}) else WARN, "Found." if _n("Insurance Party", {"is_insured": 1}) else "No insured yet. Normal on day one.", "Add clients as they come.")
    reg = [("licence_number", "licence number"), ("licence_expiry", "licence expiry"), ("pi_policy_expiry", "indemnity policy expiry"), ("pi_cover_amount", "indemnity cover amount"), ("ncrib_membership_expiry", "NCRIB membership expiry")]
    blank = [label for f, label in reg if not s.get(f)]
    add("Regulatory", "Licence and indemnity details recorded", OK if not blank else WARN, "Recorded." if not blank else f"Not recorded: {', '.join(blank)}",
        "Fill the Regulatory Details section of Broker Settings so the Compliance report can warn before things expire.")
    if s.get("licence_expiry") and s.licence_expiry < today:
        add("Regulatory", "Licence is in date", MISSING, f"The licence expired on {s.licence_expiry}.", "Renew it and update Broker Settings.")
    try:
        from velora import printing
        have = bool(printing.formats_for("Policy"))
    except Exception:
        have = False
    add("Documents", "Print formats installed", OK if have else WARN, "Installed." if have else "Not found.", "Print formats are installed when the app is installed or migrated. Run velora migrate.")
    add("Controls", "KYC enforcement", OK if s.kyc_enforcement in ("Warn", "Block") else WARN, f"Set to {s.kyc_enforcement or 'Off'}.", "Warn or Block is recommended: the regulator expects client identification.")
    add("Controls", "AI assistance", OK, "Switched on." if s.ai_enabled else "Off, which is the safe default. Switch on only after choosing a provider.")
    return out
