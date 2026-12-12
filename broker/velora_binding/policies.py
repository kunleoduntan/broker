"""Policy book logic: validation, renewal terms, endorsements. Pure helpers first, then the parts that touch documents."""
from __future__ import annotations

from datetime import date, timedelta

PREMIUM_TYPES = ("Additional Premium", "Return Premium")
OPEN_STAGES = ("Upcoming", "Notice Sent", "Quoted", "Awaiting Client")


def _date(v):
    if v in (None, ""):
        return None
    return v if isinstance(v, date) else date.fromisoformat(str(v)[:10])


def _add_year(d: date) -> date:
    try:
        return d.replace(year=d.year + 1)
    except ValueError:                      # 29 February
        return d.replace(year=d.year + 1, day=28)


def renewal_term(start, end):
    """Dates of the next term: a one-year policy renews for a year, any other length renews for the same number of days."""
    start, end = _date(start), _date(end)
    new_start = end + timedelta(days=1)
    if _add_year(start) - timedelta(days=1) == end:
        return new_start, _add_year(new_start) - timedelta(days=1)
    return new_start, new_start + (end - start)


def days_to_expiry(end, today) -> int:
    return (_date(end) - _date(today)).days


def needs_renewal(end, today, lead_days: int = 90) -> bool:
    return days_to_expiry(end, today) <= lead_days


def validate_policy(p) -> None:
    start, end = _date(p.start_date), _date(p.end_date)
    if start and end and end <= start:
        raise ValueError("The policy must end after it starts.")
    seen, total = set(), 0.0
    for row in p.insurers or []:
        if row.insurer in seen:
            raise ValueError(f"{row.insurer} is listed twice.")
        seen.add(row.insurer)
        total += float(row.proportion or 0)
    if p.insurers and abs(total - 100.0) > 0.0001:
        raise ValueError(f"Insurer shares add up to {total:g}%, they must add up to 100%.")
    from broker.velora_binding.coclaims import check_policy_panel
    check_policy_panel(p)
    if p.get("risk_items") and not float(p.get("sum_insured") or 0):
        p.sum_insured = sum(float(r.sum_insured or 0) for r in p.risk_items)
    if p.get("payment_terms") == "Credit Arrangement" and not int(p.get("credit_days") or 0):
        raise ValueError("Enter the credit days for a credit arrangement.")
    if p.get("business_source") not in (None, "", "Direct") and not p.get("source_party"):
        raise ValueError("Say who the business came from.")
    for r in p.get("risk_items") or []:
        if r.item_type == "Vehicle" and not (r.reference_no or r.chassis_no):
            raise ValueError(f"Vehicle '{r.description}' needs a registration number or chassis number.")
    if p.get("renewal_of") and p.renewal_of == p.name:
        raise ValueError("A policy cannot renew itself.")


def validate_endorsement(e, policy) -> None:
    if policy.status not in ("Active",):
        raise ValueError("Endorse a policy only once it is Active, which happens when its Debit Note is submitted.")
    eff = _date(e.effective_date)
    if eff < _date(policy.start_date) or eff > _date(policy.end_date):
        raise ValueError("The effective date must fall within the policy period.")
    t = e.endorsement_type
    if t in PREMIUM_TYPES and not float(e.premium_amount or 0) > 0:
        raise ValueError("Enter the premium amount for this endorsement.")
    if t == "Return Premium" and not policy.debit_note:
        raise ValueError("This policy has no Debit Note to return premium against.")
    if t == "Extension of Period" and (not e.new_end_date or _date(e.new_end_date) <= _date(policy.end_date)):
        raise ValueError("An extension needs a new end date after the current one.")
    if t == "Change of Details" and not (e.new_sum_insured or e.reason):
        raise ValueError("Say what changes: a new sum insured or the reason.")


def _copy_children(src, dst, policy=False):
    """Insurer and co-broker rows for a new Debit Note, or (policy=True) a renewal Policy, which keeps the lead flag."""
    dst["insurers"] = [{"insurer": r.insurer, "proportion": r.proportion, "commission_rate": r.commission_rate, **({"is_lead": getattr(r, "is_lead", 0)} if policy else {})}
                       for r in src.insurers or []]
    dst["co_brokers"] = [{"co_broker": r.co_broker, "proportion": r.proportion} for r in src.co_brokers or []]


def _copy_risks(src, dst):
    """Risk items and wording travel with a renewal (a Debit Note does not carry them)."""
    dst["risk_items"] = [{k: r.get(k) for k in ("item_type", "description", "reference_no", "make_model", "year", "chassis_no", "engine_no", "usage",
                                                  "location", "construction", "voyage", "insured_person", "sum_insured", "premium")} for r in src.risk_items or []]
    dst["clauses"] = [{"clause_title": r.clause_title, "wording": r.wording, "applies": r.applies} for r in src.clauses or []]


def resolve_insurers(doc, with_lead: bool = False, required: bool = True) -> None:
    """One insurer on the body, or a panel only when the risk is co-insured. Works for a Debit Note and a Policy.

    * Not co-insured: the insurer chosen on the body becomes the one row at 100%, carrying the commission rate.
    * Co-insured: the table is the panel (at least two insurers); the body insurer shows the lead.
    * Older documents that only filled the table: one row means that insurer, several rows mean co-insurance.
    `required` is False for a draft Policy, which may still be waiting for a placement. Raises ValueError with a plain message.
    """
    rows = list(doc.insurers or [])
    if not doc.is_co_insured and not doc.insurer:
        if len(rows) == 1:
            doc.insurer = rows[0].insurer
        elif len(rows) > 1:
            doc.is_co_insured = 1
    if doc.is_co_insured:
        if len(rows) < 2:
            raise ValueError("Co-insurance needs at least two insurers in the table. For one insurer, untick Co-insured and choose it on the form.")
        flagged = [r for r in rows if getattr(r, "is_lead", 0)]
        lead = flagged[0] if len(flagged) == 1 else max(rows, key=lambda r: float(r.proportion or 0))
        doc.insurer = lead.insurer
        return
    if not doc.insurer:
        if required:
            raise ValueError("Choose the insurer.")
        return                                  # a draft Policy may not have an insurer yet; the Debit Note will ask for one
    own = next((r for r in rows if r.insurer == doc.insurer), None)
    rate = doc.commission_rate or (own.commission_rate if own else 0) or 0
    doc.commission_rate = rate
    doc.insurers = []
    doc.append("insurers", {"insurer": doc.insurer, "proportion": 100, "commission_rate": rate, **({"is_lead": 1} if with_lead else {})})


def fill_debit_note(dn, policy) -> None:
    """A Debit Note raised against a Policy takes whatever it has left blank from the Policy."""
    for field in ("insured", "class_code", "currency", "jurisdiction", "lead_share_pct", "admin_fee_rate", "deduct_admin_fee"):
        if dn.get(field) in (None, "", 0) and policy.get(field) not in (None, ""):
            dn.set(field, policy.get(field))
    if not dn.policy_start:
        dn.policy_start = policy.start_date
    if not dn.policy_end and not dn.get("tenure_days"):
        dn.policy_end = policy.end_date
    if not float(dn.gross_premium or 0):
        dn.gross_premium = policy.gross_premium
    if not dn.insurer and not dn.insurers:
        rows = list(policy.insurers or [])
        if policy.get("is_co_insured") or len(rows) > 1:
            dn.is_co_insured = 1
            for r in rows:
                dn.append("insurers", {"insurer": r.insurer, "proportion": r.proportion, "commission_rate": r.commission_rate})
        elif rows:
            dn.insurer, dn.commission_rate = rows[0].insurer, rows[0].commission_rate
        elif policy.get("insurer"):
            dn.insurer, dn.commission_rate = policy.insurer, policy.get("commission_rate")
    if not dn.co_brokers:
        for r in policy.co_brokers or []:
            dn.append("co_brokers", {"co_broker": r.co_broker, "proportion": r.proportion})


def _submit_if_no_approval_needed(doc):
    from velora_erp.finance.source_documents import settle_without_workflow
    if settle_without_workflow(doc):
        doc.submit(ignore_permissions=True)


def raise_premium_document(e, policy):
    """Create (and, when no approval is needed, submit) the Debit Note or Return Premium an endorsement calls for."""
    from velora import new_doc
    if e.endorsement_type == "Additional Premium":
        values = dict(policy=policy.name, insured=policy.insured, class_code=policy.class_code, currency=policy.currency,
                      jurisdiction=policy.jurisdiction, posting_date=e.effective_date, policy_start=e.effective_date,
                      policy_end=e.new_end_date or policy.end_date, gross_premium=e.premium_amount,
                      lead_share_pct=policy.lead_share_pct, admin_fee_rate=policy.admin_fee_rate, deduct_admin_fee=policy.deduct_admin_fee)
        _copy_children(policy, values)
        doc = new_doc("Debit Note", **values)
    else:
        doc = new_doc("Return Premium", debit_note=policy.debit_note, posting_date=e.effective_date, return_mode="Fixed amount",
                      fixed_amount=e.premium_amount, reason=e.reason or "Endorsement")
    doc.insert(ignore_permissions=True)
    _submit_if_no_approval_needed(doc)
    return doc.doctype, doc.name


def withdraw_follow_on(e) -> None:
    from velora import get_doc
    if not e.follow_on_name:
        return
    doc = get_doc(e.follow_on_doctype, e.follow_on_name, ignore_permissions=True)
    if int(doc.docstatus or 0) == 1:
        doc.cancel(ignore_permissions=True, reason="Endorsement cancelled")
    elif int(doc.docstatus or 0) == 0:
        doc.delete(ignore_permissions=True)


def validate_renewal(r) -> None:
    if r.stage == "Lost" and not r.lost_reason:
        raise ValueError("Say why the renewal was lost.")


def create_next_term(policy) -> str:
    """A draft Policy for the next term, with the same parties and premium, ready to adjust."""
    from velora import new_doc
    start, end = renewal_term(policy.start_date, policy.end_date)
    values = dict(insured=policy.insured, class_code=policy.class_code, currency=policy.currency, jurisdiction=policy.jurisdiction,
                  start_date=start, end_date=end, sum_insured=policy.sum_insured, gross_premium=policy.gross_premium,
                  lead_share_pct=policy.lead_share_pct, admin_fee_rate=policy.admin_fee_rate, deduct_admin_fee=policy.deduct_admin_fee,
                  producer=policy.producer, renewal_of=policy.name)
    _copy_children(policy, values, policy=True)
    _copy_risks(policy, values)
    doc = new_doc("Policy", **values)
    doc.insert(ignore_permissions=True)
    return doc.name
