"""Install-time readiness: reports roles still unmapped in Broker Settings."""
from broker.velora_binding import documents as D, posting_sources as P


def readiness():
    from broker.broker_module.doctype.debit_note.debit_note import _settings, _rules
    s = _settings()
    return P.finance_readiness(D.role_map_from_settings(s), _rules(s), D.options_from_settings(s))


def _sc(title, description, route):
    return {"type": "shortcut", "title": title, "description": description, "route": route, "width": 2}


def _app(title, description, doctype):
    return _sc(title, description, f"#/app/{doctype}")


def _rep(title, description, report=None):
    return _sc(title, description, f"#/report/{report or title}")


def _num(title, doctype, filters, width=1):
    return {"type": "number", "title": title, "doctype": doctype, "filters": filters, "width": width}


def _by(title, doctype, field, filters=None):
    return {"type": "group_by", "title": title, "doctype": doctype, "field": field, "filters": filters or {}, "limit": 10, "width": 2}


ACTIVITY = {"type": "activity", "title": "Recent Activity", "width": 4}
HUB = "Insurance"


def group_workspaces():
    """The hub and its areas, as (name, description, widgets). The hub is the daily starting point; each area holds everything for one kind of work."""
    hub = [
        _num("Submissions awaiting quotes", "Risk Submission", {"status": "Sent to Markets"}),
        _num("Renewals to chase", "Renewal", {"stage": "Upcoming"}),
        _num("Claims awaiting documents", "Claim", {"status": "Documents Pending"}),
        _num("Parties awaiting KYC", "Insurance Party", {"kyc_status": "Pending"}),
        _num("Draft Debit Notes", "Debit Note", {"docstatus": 0}),
        _num("AI intakes to review", "AI Intake", {"stage": "Extracted"}),
        _app("Risk Submissions", "Take a risk to market and compare quotes", "Risk Submission"),
        _app("Policies", "Cover held for insureds", "Policy"),
        _app("Debit Notes", "Bill insureds and create Credit Notes", "Debit Note"), _app("Premium Receipts", "Money received from insureds, shared across their Debit Notes", "Premium Receipt"),
        _app("Claims", "Losses reported under policies", "Claim"),
        _app("Renewals", "Renewals being chased", "Renewal"),
        _app("Insurance Parties", "Insureds, insurers, co-brokers, agents and reinsurers", "Insurance Party"),
        _rep("Renewal Diary", "Policies expiring soon and where each renewal stands"),
        _rep("Claims Register", "Open claims, ageing and amounts outstanding"),
        _rep("Premium Control", "Premium held and amounts owed"), _rep("Broker Scorecard", "This period against the one before"),
        _rep("Regulatory Compliance Status", "Licence, indemnity, remittance and caps on one page"),
        ACTIVITY,
    ]
    dashboard = [
        _num("Active policies", "Policy", {"status": "Active"}),
        _num("Open claims", "Claim", [["status", "in", ["Notified", "Documents Pending", "With Insurer", "Assessed", "Part Settled"]]]),
        _num("Debit Notes not fully paid", "Debit Note", [["docstatus", "=", 1], ["payment_status", "in", ["Unpaid", "Part Paid"]]]),
        _num("Renewals to chase", "Renewal", {"stage": "Upcoming"}),
        _num("Parties awaiting KYC", "Insurance Party", [["kyc_status", "in", ["Pending", "In Review"]]]),
        _num("High-risk parties", "Insurance Party", {"risk_rating": "High"}),
        _by("Policies by class of business", "Policy", "class_code"), _by("Policies by status", "Policy", "status"),
        _by("Policies by business source", "Policy", "business_source"), _by("Claims by status", "Claim", "status"),
        _by("Claims by cause of loss", "Claim", "cause_of_loss"),
        _by("Debit Notes by payment status", "Debit Note", "payment_status", {"docstatus": 1}), _by("Debit Notes by currency", "Debit Note", "currency", {"docstatus": 1}),
        _by("Renewals by stage", "Renewal", "stage"), _by("Risk submissions by status", "Risk Submission", "status"),
        _by("Parties by KYC status", "Insurance Party", "kyc_status"), _by("Parties by risk rating", "Insurance Party", "risk_rating"),
        _rep("Production and Income", "Premium and brokerage income, with charts"), _rep("Outstanding Premium", "Premium billed and not yet received, by lateness"),
        _rep("Unremitted Premium", "Premium held for insurers and how late it is"), _rep("Claims Performance", "Claims notified, settled and open"),
        _rep("Renewal Retention", "Renewals kept and lost"), _rep("Broker Scorecard", "This period against the one before"), ACTIVITY,
    ]
    clients = [
        _num("Parties awaiting KYC", "Insurance Party", {"kyc_status": "Pending"}), _num("AI intakes to review", "AI Intake", {"stage": "Extracted"}),
        _by("Parties by KYC status", "Insurance Party", "kyc_status"), _by("Parties by risk rating", "Insurance Party", "risk_rating"),
        _app("Insurance Parties", "Insureds, insurers, co-brokers, agents and reinsurers", "Insurance Party"),
        _app("KYC Reviews", "Identity checks and decisions on parties", "KYC Review"),
        _rep("KYC Register", "Every party's KYC status, risk and review date"),
        _app("AI Intake", "Read pasted documents into draft records for review", "AI Intake"),
        _app("Producer Agreements", "Commission rates for sub-agents", "Producer Agreement"), ACTIVITY,
    ]
    placement = [
        _num("Submissions awaiting quotes", "Risk Submission", {"status": "Sent to Markets"}), _num("Renewals to chase", "Renewal", {"stage": "Upcoming"}),
        _by("Submissions by status", "Risk Submission", "status"), _by("Policies by status", "Policy", "status"),
        _app("Risk Submissions", "Risks taken to market, quotes and placement", "Risk Submission"),
        _rep("Quote Comparison", "Quotes for one risk side by side"),
        _app("Policies", "Cover held for insureds", "Policy"), _app("Endorsements", "Changes to cover after issue", "Endorsement"),
        _app("Renewals", "Renewals being chased", "Renewal"), _rep("Renewal Diary", "Policies expiring soon and where each renewal stands"), ACTIVITY,
    ]
    billing = [
        _num("Draft Debit Notes", "Debit Note", {"docstatus": 0}), _num("Debit Notes awaiting approval", "Debit Note", {"docstatus": 0, "approval_status": "Pending"}),
        _by("Reconciliations by status", "Insurer Reconciliation", "status"),
        _app("Debit Notes", "Bill insureds and create Credit Notes", "Debit Note"), _app("Credit Notes", "Amounts owed to, or recovered from, insurers and co-brokers", "Credit Note"),
        _app("Return Premiums", "Refund premium to insureds and recover from insurers", "Return Premium"),
        _app("Commission Releases", "Deferred commission and fees earned over time", "Commission Release"),
        _app("Opening Commission Balances", "Bring unearned commission from the old system", "Opening Commission Balance"),
        _app("Producer Statements", "Commission due to producers", "Producer Statement"), _app("Producer Agreements", "Commission rates for sub-agents", "Producer Agreement"),
        _app("Reinsurance Accounts", "Periodic technical accounts per placement", "Reinsurance Account"),
        _app("Insurer Reconciliations", "Match an insurer's statement with our books", "Insurer Reconciliation"),
        _rep("Commission Statement", "Commission earned and still deferred"), _rep("Premium Control", "Premium held and amounts owed"), _rep("Outstanding Premium", "Premium billed and not yet received, by lateness"), ACTIVITY,
    ]
    claims = [
        _num("Claims awaiting documents", "Claim", {"status": "Documents Pending"}), _num("Claims part settled", "Claim", {"status": "Part Settled"}),
        _num("Settlement notes in draft", "Claim Settlement Note", {"docstatus": 0}), _by("Claims by status", "Claim", "status"),
        _app("Claims", "Losses reported under policies", "Claim"), _app("Claim Settlement Notes", "Claims the insurer has agreed to pay", "Claim Settlement Note"),
        _rep("Claims Register", "Open claims, ageing and amounts outstanding"), _rep("Co-insurance Claims", "Each claim split by insurer, with what each owes"),
        _rep("Claims Outstanding By Insurer", "What each insurer still owes, by how long the claim has been open"),
        _rep("Co-insurance Schedule", "Each policy's insurers, shares, premium and commission"), _rep("Co-broker Statement", "What each co-broker is owed before payments"), ACTIVITY,
    ]
    service = [
        _num("Open opportunities", "Broker Opportunity", [["stage", "in", ["Lead", "Contacted", "Needs Analysed", "Quoting", "Proposal Sent", "Negotiation"]]]),
        _num("Open complaints", "Broker Complaint", [["status", "in", ["Open", "Acknowledged", "Investigating", "Escalated"]]]),
        _num("Open follow-ups", "Broker Follow-up", {"status": "Open"}),
        _by("Opportunities by stage", "Broker Opportunity", "stage"), _by("Opportunities by source", "Broker Opportunity", "source"),
        _by("Complaints by category", "Broker Complaint", "category"), _by("Complaints by status", "Broker Complaint", "status"),
        _app("Opportunities", "Prospects followed from lead to policy", "Broker Opportunity"), _app("Complaints", "Client complaints and how they were settled", "Broker Complaint"),
        _app("Follow-ups", "Tasks with a due date and an owner", "Broker Follow-up"),
        _rep("Pipeline Summary", "Open business by stage, with weighted value"), _rep("Win and Loss Analysis", "Business won and lost, and why"),
        _rep("Stale Opportunities", "Opportunities that need a nudge"), _rep("Complaints Register", "Every complaint and its service clock"),
        _rep("Complaints Ageing", "Open complaints by age and severity"), _rep("Complaints Root Causes", "What complaints are about and what was learned"),
        _rep("Follow-ups Due", "Overdue and upcoming tasks"), ACTIVITY,
    ]
    reports = [
        _rep("Pipeline Summary", "Open business by stage, with weighted value"), _rep("Win and Loss Analysis", "Business won and lost, and why"),
        _rep("Stale Opportunities", "Opportunities that need a nudge"), _rep("Complaints Register", "Every complaint and its service clock"),
        _rep("Complaints Ageing", "Open complaints by age and severity"), _rep("Complaints Root Causes", "What complaints are about and what was learned"),
        _rep("Follow-ups Due", "Overdue and upcoming tasks"),
        _rep("Premium Register", "Premium written by month and class"), _rep("Commission Statement", "Commission earned and still deferred"),
        _rep("Premium Control", "Premium held and amounts owed"), _rep("VAT Schedule", "Output VAT by month"),
        _rep("Insured Statement", "Account activity for an insured"), _rep("Insurer Statement", "Account activity for an insurer"),
        _rep("Claims Register", "Open claims, ageing and amounts outstanding"), _rep("Renewal Diary", "Policies expiring soon and where each renewal stands"),
        _rep("KYC Register", "Every party's KYC status, risk and review date"), _rep("Quote Comparison", "Quotes for one risk side by side"),
        _rep("Outstanding Premium", "Premium billed and not yet received, by lateness"),
        _rep("Broker Scorecard", "This period against the one before"), _rep("Production and Income", "Premium and brokerage income grouped your way"),
        _rep("Renewal Retention", "Renewals kept and lost"), _rep("Claims Performance", "Claims notified, settled and open"),
        _rep("Unremitted Premium", "Premium held for insurers and how late it is"), _rep("Cover Without Premium", "Cover in force with premium unpaid"),
        _rep("Clients Account Movement", "Money received and passed on, month by month"), _rep("Commission Cap Check", "Commission against the regulator's cap"),
        _rep("Regulatory Compliance Status", "Licence, indemnity, remittance and caps on one page"), _rep("Quarterly Return Pack", "Figures for the regulator's periodic return"),
    ]
    reinsurance = [
        _num("Treaties being placed", "Reinsurance Treaty", {"status": "Placing"}),
        _num("Slips open", "Facultative Placement", [["status", "in", ["Open", "Quoting"]]]),
        _num("Recoveries awaiting approval", "Reinsurance Recovery", {"docstatus": 0, "approval_status": "Pending"}),
        _by("Treaties by type", "Reinsurance Treaty", "treaty_type"), _by("Treaties by status", "Reinsurance Treaty", "status"), _by("Slips by status", "Facultative Placement", "status"),
        _app("Reinsurance Treaties", "Quota share, surplus, excess of loss and stop loss placed for cedants", "Reinsurance Treaty"),
        _app("Facultative Placements", "One risk placed with a panel of reinsurers", "Facultative Placement"),
        _app("Treaty Bordereaux", "Premium and claims reported under a treaty", "Treaty Bordereau"),
        _app("Reinsurance Recoveries", "Losses ceded to reinsurers", "Reinsurance Recovery"),
        _app("Reinsurance Accounts", "Periodic technical accounts per placement", "Reinsurance Account"),
        _app("Reinsurer Security", "Approval, rating and limits for each reinsurer", "Reinsurer Security"),
        _rep("Treaty Register", "Every treaty with its status and how much is placed"), _rep("Placement Status", "What is still to place and how soon cover starts"),
        _rep("Reinsurer Exposure", "What each reinsurer carries"), _rep("Recoveries Outstanding", "Reinsurer shares not yet collected"),
        _rep("Treaty Performance", "Loss ratio and indicated commission for each treaty"),
        _rep("Layer Capacity", "Capacity, recoveries and reinstatements left on each layer"), _rep("Reinsurance Premium Register", "Premium ceded by treaty and slip"),
        _rep("Reinsurer Account Balances", "What each reinsurer owes or is owed"), _rep("Reinsurance Brokerage Income", "Brokerage on accounts and slips"),
        _rep("Treaty Renewal Diary", "Treaties ending soon"), _rep("Reinsurer Security Expiry", "Approvals expired or about to expire"),
        _by("Recoveries by settlement", "Reinsurance Recovery", "settlement_method"), _by("Recoveries by approval", "Reinsurance Recovery", "approval_status"),
        _by("Treaties by underwriting year", "Reinsurance Treaty", "underwriting_year"), _by("Reinsurers by security status", "Reinsurer Security", "status"),
        _by("Slips by class", "Facultative Placement", "class_code"), _by("Bordereaux by kind", "Treaty Bordereau", "kind"), ACTIVITY,
    ]
    regulatory = [
        _rep("Regulatory Compliance Status", "Licence, indemnity, remittance and caps on one page"), _rep("Quarterly Return Pack", "Figures for the regulator's periodic return"),
        _rep("Unremitted Premium", "Premium held for insurers and how late it is"), _rep("Clients Account Movement", "Money received and passed on, month by month"),
        _rep("Commission Cap Check", "Commission against the regulator's cap"), _rep("Cover Without Premium", "Cover in force with premium unpaid"),
        _rep("VAT Schedule", "Output VAT by month"), _rep("Premium Register", "Premium written by month and class"),
        _app("Broker Settings", "Licence, indemnity and remittance settings", "Broker Settings"), ACTIVITY,
    ]
    management = [
        _rep("Broker Scorecard", "This period against the one before"), _rep("Production and Income", "Premium and brokerage income grouped your way"),
        _rep("Renewal Retention", "Renewals kept and lost"), _rep("Claims Performance", "Claims notified, settled and open"),
        _rep("Outstanding Premium", "Premium billed and not yet received, by lateness"), _rep("Commission Statement", "Commission earned and still deferred"),
        _rep("Renewal Diary", "Policies expiring soon and where each renewal stands"), _rep("Claims Register", "Open claims, ageing and amounts outstanding"), ACTIVITY,
    ]
    setup = [
        _rep("Broker Setup Check", "What is ready and what is still missing"), _app("Broker Settings", "Policies and account mapping", "Broker Settings"), _app("Insurance Classes", "Classes of business and their rules", "Insurance Class"),
        _app("Insurance Parties", "Insureds, insurers, co-brokers, agents and reinsurers", "Insurance Party"),
        _app("Producer Agreements", "Commission rates for sub-agents", "Producer Agreement"),
        _app("Opening Commission Balances", "Bring unearned commission from the old system", "Opening Commission Balance"),
        _sc("Company Setup", "Financial years, accounts and approvals", "#/settings/company-setup"),
    ]
    return [(HUB, "Your daily starting point. Open the other Insurance workspaces for each area.", hub),
            (f"{HUB} - Dashboard", "The firm at a glance: policies, claims, collections, renewals and KYC.", dashboard),
            (f"{HUB} - Clients and KYC", "Parties, identity checks and sub-agents.", clients),
            (f"{HUB} - Placement and Policies", "Quotes, placement, policies, endorsements and renewals.", placement),
            (f"{HUB} - Billing and Commission", "Debit and credit notes, returns, commission, producers and reconciliation.", billing),
            (f"{HUB} - Sales and Service", "Opportunities, complaints and follow-up tasks.", service),
            (f"{HUB} - Claims", "Claims and settlements.", claims),
            (f"{HUB} - Reinsurance", "Treaties, facultative placements, bordereaux, recoveries and reinsurer security.", reinsurance),
            (f"{HUB} - Regulatory", "What the regulator expects: licence, remittance, caps and returns.", regulatory),
            (f"{HUB} - Management", "Scorecard, production, retention and claims for the people running the firm.", management),
            (f"{HUB} - Reports", "Every report in one place.", reports),
            (f"{HUB} - Setup", "Settings, classes and opening balances.", setup)]


def workspace_widgets():
    """The hub's widgets."""
    return group_workspaces()[0][2]


def my_work_widgets():
    from broker.workflow_templates import APPROVAL_DOCTYPES
    out = []
    for dt in APPROVAL_DOCTYPES:
        out.append({"type": "number", "title": f"{dt}: awaiting approval", "doctype": dt,
                    "filters": {"docstatus": 0, "approval_status": "Pending"}, "width": 1})
        out.append({"type": "number", "title": f"{dt}: approved, ready to submit", "doctype": dt,
                    "filters": {"docstatus": 0, "approval_status": "Approved"}, "width": 1})
    out.append({"type": "activity", "title": "Recent Activity", "width": 4})
    return out


def install_print_formats():
    from broker.print_formats import install_print_formats as _install
    _install()


def _ensure_insurance_groups():
    """The INSURANCE Customer and Supplier groups parties are filed under. They are also made on first use, so a failure here must not stop an install."""
    try:
        from broker.velora_binding.parties import ensure_groups
        ensure_groups()
    except Exception:
        pass


def _seed_starter_masters():
    """Classes of business and the default settings, added once. A failure here must not stop an install."""
    try:
        from broker.starter_masters import seed_masters
        seed_masters()
    except Exception:
        import logging
        logging.getLogger(__name__).exception("Broker starter masters could not be added")


def after_install():
    ensure_workspace()
    install_print_formats()
    _ensure_insurance_groups()
    _seed_starter_masters()


def after_migrate():
    ensure_workspace()
    install_print_formats()
    _ensure_insurance_groups()
    _seed_starter_masters()


LEGACY_TITLES = {"Quote Comparison", "Endorsements", "Insurance Classes", "Commission Releases", "Credit Notes", "Draft Debit Notes", "Premium Register", "VAT Schedule",
                 "Reinsurance Accounts", "Insured Statement", "Insurer Statement", "Broker Settings", "Claim Settlement Notes", "Return Premiums", "Debit Notes", "Policies",
                 "Renewals", "Renewal Diary", "Claims", "Claims Register", "Commission Statement", "Premium Control", "Insurance Parties", "KYC Reviews", "KYC Register", "AI Intake",
                 "Risk Submissions", "Insurer Reconciliations", "Producer Agreements", "Producer Statements", "Premium Receipts", "Outstanding Premium"}


def _owned_titles():
    return LEGACY_TITLES | {w["title"] for _, _, ws in group_workspaces() for w in ws}


def _publish(name, description, new_widgets, replace_ours=False):
    """Publish a workspace. Widgets we ship are refreshed (so regrouping reaches existing sites); widgets people added themselves are kept."""
    from velora.application_workspaces import listing, save
    current = next((r for r in listing() if r.get("scope") == "company" and r.get("name") == name), None)
    existing = list((current or {}).get("layout") or [])
    if replace_ours:
        owned = _owned_titles()
        mine = [w for w in existing if w.get("title") not in owned]
        widgets = list(new_widgets) + mine
    else:
        titles = {w.get("title") for w in existing}
        widgets = existing + [w for w in new_widgets if w["title"] not in titles]
    save({"id": (current or {}).get("id"), "name": name, "description": description,
          "visibility": "company", "roles": [], "widgets": widgets[:30]}, "company")


def ensure_workspace():
    """Publish the Insurance hub, its area workspaces and Insurance My Work; widgets people added themselves are kept."""
    for name, description, widgets in group_workspaces():
        _publish(name, description, widgets, replace_ours=True)
    _publish("Insurance My Work", "What is waiting for approval or ready to submit.", my_work_widgets())
