"""What an insured may see and do through the customer portal, and website requests from the public.

Rule, as in the ERP's own portal: a provider never reads a party from the request. It starts from the signed-in user, finds the
ERP customer on their Portal Account, and from that the insurance parties linked to it. A person can only ever see their own records.
"""
from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

from velora import get_doc, get_list, new_doc, throw

OPEN_RENEWAL = ("Upcoming", "Notice Sent", "Quoted", "Awaiting Client")
VISIBLE_POLICY = ("Active", "Expired", "Renewed")
MAX_PENDING_REPORTS = 20
PUBLIC_FORMS = {
    "quote_request": {"name": {"required": True, "max_length": 120}, "email": {"type": "email", "required": True}, "phone": {"max_length": 40},
                      "class_of_business": {"max_length": 80}, "sum_insured": {"type": "number"}, "description": {"type": "textarea", "required": True, "max_length": 2000}},
    "claim_report": {"name": {"required": True, "max_length": 120}, "email": {"type": "email", "required": True}, "phone": {"max_length": 40},
                     "policy_number": {"max_length": 60}, "loss_date": {"required": True, "max_length": 30}, "location": {"max_length": 200},
                     "description": {"type": "textarea", "required": True, "max_length": 2000}},
}
FORM_KIND = {"quote_request": "Proposal Form", "claim_report": "Claim Report"}
LABELS = {"name": "Name", "email": "Email", "phone": "Phone", "class_of_business": "Class of business", "sum_insured": "Sum insured", "description": "Description",
          "policy_number": "Policy number", "loss_date": "Date of loss", "location": "Where it happened"}


def _num(v):
    return float(v) if isinstance(v, Decimal) else v


def parties_for(user: dict) -> list:
    """The insurance parties linked to the signed-in customer. Empty when none are."""
    from velora_erp.portal_service import account_for
    account = account_for(user, "Customer")
    rows = get_list("Insurance Party", filters=[["customer", "=", account["customer"]]], fields=["name"], limit=50, ignore_permissions=True)
    return [r["name"] for r in rows]


def _policies(parties, statuses=VISIBLE_POLICY):
    if not parties:
        return []
    return get_list("Policy", filters=[["insured", "in", parties], ["status", "in", list(statuses)]],
                    fields=["name", "class_name", "insurer_policy_no", "status", "start_date", "end_date", "currency", "sum_insured", "gross_premium", "insured_name"],
                    order_by="end_date desc", limit=500, ignore_permissions=True)


def policies(user, args):
    out = []
    for p in _policies(parties_for(user)):
        doc = get_doc("Policy", p["name"], ignore_permissions=True)
        out.append({**p, "insurers": [{"insurer": i.insurer_name, "share_pct": i.proportion} for i in doc.insurers or []],
                    "risks": [{"description": r.description, "reference": r.reference_no} for r in doc.risk_items or []]})
    return {"items": out}


def debit_notes(user, args):
    parties = parties_for(user)
    if not parties:
        return {"items": []}
    return {"items": get_list("Debit Note", filters=[["insured", "in", parties], ["docstatus", "=", 1]], order_by="posting_date desc", limit=500, ignore_permissions=True,
                              fields=["name", "posting_date", "policy", "currency", "gross_premium", "receivable_total", "policy_start", "policy_end", "due_date", "amount_received", "payment_status"])}


def claims(user, args):
    names = [p["name"] for p in _policies(parties_for(user), VISIBLE_POLICY + ("Cancelled",))]
    if not names:
        return {"items": []}
    out = []
    for c in get_list("Claim", filters=[["policy", "in", names]], order_by="loss_date desc", limit=500, ignore_permissions=True,
                      fields=["name", "policy", "loss_date", "notified_date", "status", "claimed_amount", "settled_amount", "insurer_claim_no"]):
        doc = get_doc("Claim", c["name"], ignore_permissions=True)
        out.append({**c, "documents_needed": [d.document_name for d in doc.documents or [] if not d.received]})
    return {"items": out}


def renewals(user, args):
    names = [p["name"] for p in _policies(parties_for(user), ("Active",))]
    if not names:
        return {"items": []}
    return {"items": get_list("Renewal", filters=[["policy", "in", names], ["stage", "in", list(OPEN_RENEWAL)]], order_by="due_date", limit=200, ignore_permissions=True,
                              fields=["name", "policy", "due_date", "stage", "expected_premium"])}


def overview(user, args):
    parties = parties_for(user)
    pol = _policies(parties)
    active = [p for p in pol if p["status"] == "Active"]
    totals = {}
    for p in active:
        totals[p["currency"]] = totals.get(p["currency"], Decimal(0)) + Decimal(str(p["gross_premium"] or 0))
    soon = [r for r in renewals(user, {})["items"] if r["due_date"] <= date.today() + timedelta(days=90)]
    open_claims = [c for c in claims(user, {})["items"] if c["status"] not in ("Settled", "Repudiated", "Closed")]
    return {"who": {"name": user.get("full_name"), "email": user.get("email")}, "linked": bool(parties), "active_policies": len(active),
            "premium_by_currency": [{"currency": k, "premium": float(v)} for k, v in sorted(totals.items())], "renewals_due_90_days": len(soon), "open_claims": len(open_claims)}


def claim_notify(user, body):
    """The insured reports a loss. It becomes an AI Intake of kind Claim Report, already filled in, for the broker's team to review before any Claim exists."""
    parties = parties_for(user)
    mine = {p["name"] for p in _policies(parties)}
    policy = str(body.get("policy") or "")
    if policy not in mine:
        throw("Choose one of your policies.")
    try:
        loss_date = date.fromisoformat(str(body.get("loss_date") or "")[:10])
    except ValueError:
        throw("Enter the date of the loss.")
    if loss_date > date.today():
        throw("The date of loss cannot be in the future.")
    text = str(body.get("description") or "").strip()
    if not text or len(text) > 2000:
        throw("Describe what happened (up to 2,000 characters).")
    pending = get_list("AI Intake", filters=[["origin", "=", "Portal"], ["party", "in", parties], ["stage", "in", ["New", "Extracted"]]], fields=["name"], limit=MAX_PENDING_REPORTS + 1, ignore_permissions=True)
    if len(pending) >= MAX_PENDING_REPORTS:
        throw("You already have several reports waiting. Your broker will contact you about them.")
    values = {"loss_date": loss_date.isoformat(), "description": text, "loss_location": str(body.get("location") or "")[:200],
              "police_report_no": str(body.get("police_report_no") or "")[:60]}
    for flag in ("third_party_involved", "injuries"):
        if body.get(flag) is True:
            values[flag] = "yes"
    intake = new_doc("AI Intake", kind="Claim Report", stage="Extracted", origin="Portal", party=parties[0], policy=policy,
                     source_text=f"Reported by the insured through the portal. Policy {policy}, loss on {loss_date.isoformat()}. {text}",
                     extraction_note="Reported by the insured through the portal. Check it with them, then mark it Reviewed and apply it to create the claim.",
                     fields=[{"field_name": k, "value": v} for k, v in values.items() if v])
    intake.insert(ignore_permissions=True)
    return {"received": True, "reference": intake.name}


def import_public_requests(limit: int = 100):
    """Turn website quote and claim requests into AI Intakes. Does nothing unless the broker has switched it on."""
    from sqlalchemy import select, update
    from velora import db
    from velora import portal as portal_core
    from velora.portal import submissions
    from broker.broker_module.doctype.debit_note.debit_note import _settings
    portal_core.ensure()
    if not _settings().accept_public_requests:
        return 0
    made = 0
    with db.transaction() as c:
        rows = [dict(r) for r in c.execute(select(submissions).where(submissions.c.status == "new", submissions.c.form_key.in_(list(FORM_KIND))).order_by(submissions.c.submitted_on).limit(limit)).mappings()]
    for r in rows:
        text = "\n".join(f"{LABELS.get(k, k)}: {v}" for k, v in (r["payload"] or {}).items())
        new_doc("AI Intake", kind=FORM_KIND[r["form_key"]], origin="Public form", source_text=f"Sent from the website ({r['form_key'].replace('_', ' ')}).\n{text}",
                extraction_note="Sent from the website by someone who is not signed in. Check who they are before acting.").insert(ignore_permissions=True)
        with db.transaction() as c:
            c.execute(update(submissions).where(submissions.c.id == r["id"]).values(status="imported"))
        made += 1
    return made


RESOURCES = (("insured.overview", overview), ("insured.policies", policies), ("insured.debit_notes", debit_notes), ("insured.claims", claims), ("insured.renewals", renewals))
ACTIONS = (("insured.claim_notify", claim_notify),)


def register():
    """Register the providers and public forms (safe to call more than once)."""
    from velora import portal as core
    for key, fn in RESOURCES:
        core.register_resource_provider(key, fn)
    for key, fn in ACTIONS:
        core.register_action_provider(key, fn)
    for key, fields in PUBLIC_FORMS.items():
        if key not in core.FORMS:
            core.register_public_form(key, fields)
