"""Maps Velora document rows to engine inputs and back. No database access: callers pass plain objects."""
from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Mapping

from ..engine import legs as L
from ..engine.money import ValidationError, to_decimal
from ..engine.premium import CoBroker, InsurerShare, PartyRef, PremiumInput, compute_premium
from ..engine.rules import PolicyOptions, RuleSet


def _d(v, label):
    """Numbers reach us from the database as floats; the engine accepts only exact values, so convert here."""
    if v in (None, ""):
        v = 0
    if isinstance(v, float):
        v = Decimal(repr(v))
    return to_decimal(v, label)


def premium_input_from(doc, resolve=None) -> PremiumInput:
    """Build the engine input from a Debit Note document (header plus insurer and co-broker rows).

    ``resolve(insurance_party, kind)`` returns the ERP Customer or Supplier id that carries the money;
    without it the party names are used as they are.
    """
    resolve = resolve or (lambda party, kind: party)
    return PremiumInput(
        insured=PartyRef("customer", resolve(doc.insured, "customer")),
        gross_premium=_d(doc.gross_premium, "gross premium"),
        posting_date=doc.posting_date,
        jurisdiction=doc.jurisdiction,
        class_code=doc.class_code,
        insurers=[InsurerShare(PartyRef("supplier", resolve(r.insurer, "supplier")), _d(r.proportion, "proportion"),
                               _d(r.commission_rate, "commission rate")) for r in doc.insurers],
        lead_share_pct=_d(doc.lead_share_pct if doc.lead_share_pct not in (None, "") else 100, "lead share"),
        co_brokers=[CoBroker(PartyRef("supplier", resolve(r.co_broker, "supplier")), _d(r.proportion, "proportion")) for r in (doc.co_brokers or [])],
        admin_fee_rate=_d(doc.admin_fee_rate, "admin fee rate"),
        deduct_admin_fee=bool(doc.deduct_admin_fee),
    )


def compute_debit_note(doc, rules: RuleSet, opts: PolicyOptions, resolve=None):
    """Returns (premium_result, posting). Also fills the document's read-only totals."""
    inp = premium_input_from(doc, resolve)
    result = compute_premium(inp, rules, opts)
    posting = L.debit_note_posting(doc.name or "NEW", inp, result, opts, doc.currency,
                                   period_start=getattr(doc, "policy_start", None), period_end=getattr(doc, "policy_end", None))
    doc.commission_total = result.commission
    doc.tax_on_commission = result.tax_on_commission
    doc.net_premium = result.net_premium
    doc.receivable_total = result.receivable_total
    doc.admin_fee_total = result.admin_fee_total
    doc.tax_on_admin_fee = result.admin_fee_tax_total
    doc.levy_total = sum((l.amount for l in result.levies), Decimal(0))
    return result, posting


def role_map_from_settings(settings) -> Mapping[str, str]:
    """Broker Settings child table 'role_accounts' (role, account) to a plain mapping."""
    return {r.role: r.account for r in (settings.role_accounts or []) if r.role and r.account}


def options_from_settings(settings) -> PolicyOptions:
    return PolicyOptions(
        commission_recognition=settings.commission_recognition or "deferred",
        admin_fee_recognition=settings.admin_fee_recognition or "deferred",
        vat_treatment=settings.vat_treatment or "retained_from_premium",
        reinsurance_settlement_basis=settings.reinsurance_settlement_basis or "quarterly_account",
        release_method=getattr(settings, "release_method", None) or "daily",
    )


def clawback_mode(own, policy_choice, settings_choice) -> str:
    """'none' (commission kept, only the unexpired net premium goes back) or 'full' (the Debit Note reversed for the unexpired premium). A choice on the Return Premium wins, then the Policy's, then Broker Settings; with nothing set commission is kept."""
    if own in ("none", "full"):
        return own
    for choice in (policy_choice, settings_choice):
        if choice == "Return unexpired commission":
            return "full"
        if choice == "Do not return commission":
            return "none"
    return "none"


def net_premium_of(original, rules, opts) -> Decimal:
    """What the insurers hold from a Debit Note: the premium less commission and tax on it. A 'none' return is worked out on this, not on the gross."""
    from ..engine import compute_premium
    return sum((i.net_premium for i in compute_premium(original, rules, opts).insurers), Decimal(0))


def return_gross_for(dn, mode: str, effective=None, fixed=None, prior_returns=0, precision: int = 2, rounding: str = "half_up", base=None):
    """Premium to return for a Debit Note, never beyond what is left after earlier returns. ``base`` replaces the gross premium (the net premium, when commission is kept)."""
    from ..engine.recognition import pro_rata_return
    gross = _d(base, "premium") if base is not None else _d(dn.gross_premium, "gross premium")
    if mode == "Fixed amount":
        amount = _d(fixed, "return amount")
    elif mode == "Pro-rata from date":
        if not effective:
            raise ValidationError("enter the date cover ends for a pro-rata return")
        amount = pro_rata_return(gross, dn.policy_start, dn.policy_end, effective, precision, rounding)
    else:
        raise ValidationError("return basis must be Pro-rata from date or Fixed amount")
    left = gross - _d(prior_returns, "earlier returns")
    if amount <= 0:
        raise ValidationError("nothing to return: the amount is zero")
    if amount > left:
        raise ValidationError(f"return of {amount} is more than the {left} still returnable on this Debit Note")
    return amount


def reinsurance_input_from(doc, resolve=None):
    from ..engine.reinsurance import ReinsuranceAccountInput, ReinsurerLine
    resolve = resolve or (lambda party, kind: party)
    return ReinsuranceAccountInput(
        cedant=PartyRef("customer", resolve(doc.cedant, "customer")), placement_id=doc.placement_id,
        period_start=doc.period_start, period_end=doc.period_end,
        premium=_d(doc.premium, "premium"), return_premium=_d(doc.return_premium, "return premium"),
        claims_paid=_d(doc.claims_paid, "claims paid"), ceding_commission_rate=_d(doc.ceding_commission_rate, "ceding commission"),
        reinsurers=[ReinsurerLine(PartyRef("supplier", resolve(r.reinsurer, "supplier")), _d(r.signed_line, "signed line"),
                                  _d(r.brokerage_rate, "brokerage")) for r in doc.reinsurers])


def validate_account_period(basis: str, start: date, end: date, existing=()):
    """Period rules for a reinsurance account under the company's settlement basis.

    quarterly_account: exactly one calendar quarter. per_placement_statement: any period.
    Either way the period may not overlap an earlier account for the same cedant and placement.
    """
    if end < start:
        raise ValidationError("period end is before period start")
    if basis == "quarterly_account":
        q_start_month = ((start.month - 1) // 3) * 3 + 1
        import calendar
        q_end_month = q_start_month + 2
        ok = (start == date(start.year, q_start_month, 1) and end == date(start.year, q_end_month, calendar.monthrange(start.year, q_end_month)[1]))
        if not ok:
            raise ValidationError("under quarterly accounts the period must be one whole calendar quarter")
    for s0, e0 in existing:
        if start <= e0 and end >= s0:
            raise ValidationError(f"this period overlaps an earlier account ({s0} to {e0}) for the same placement")


def resolve_receipt_account(rows, method, chosen=None) -> str:
    """The account a receipt is banked into, from the accounts set up in Broker Settings: the one chosen if it is on the list, else the method's own, else the default."""
    rows = [(r["method"], r["account"], bool(int(r.get("is_default") or 0))) for r in rows or [] if r.get("account")]
    if not rows:
        raise ValueError("No receiving accounts are set up. Add them in Broker Settings under Where Receipts Are Banked.")
    if chosen:
        if chosen not in {a for _, a, _ in rows}:
            raise ValueError(f"{chosen} is not one of the receiving accounts set up in Broker Settings.")
        return chosen
    for m, a, _ in rows:
        if m == method:
            return a
    for _, a, default in rows:
        if default:
            return a
    raise ValueError(f"No receiving account is set up for {method}, and none is marked as the default. Set one in Broker Settings.")


# What each ledger role is called on the Debit Note's entries table (the "transaction type" of the old accounting table).
ENTRY_LABELS = {
    "receivable_control": "Gross Premium",
    "premium_clearing": "Net Premium (due to insurer)",
    "commission_deferred": "Deferred Commission",
    "commission_income": "Commission Income",
    "due_to_co_brokers": "Due To Other Brokers",
    "admin_fee_deferred": "Admin Fee (deferred)",
    "admin_fee_income": "Admin Fee Income",
    "output_tax_commission": "VAT on Commission",
    "output_tax_admin_fee": "VAT on Admin Fee",
}


def entry_label(role: str) -> str:
    """A readable name for a ledger role. A levy role is 'levy_expense:NAICOM' or 'levy_payable:NAICOM'."""
    if role in ENTRY_LABELS:
        return ENTRY_LABELS[role]
    kind, _, code = role.partition(":")
    return f"{code} Levy Expense" if kind == "levy_expense" else f"{code} Levy Liability" if kind == "levy_payable" else role.replace("_", " ").title()


def entry_rows(posting, role_map: Mapping[str, str]) -> list:
    """The Debit Note's ledger entries as table rows: entry, account, party, Debit or Credit, amount."""
    return [{"entry_type": entry_label(l.role), "account": role_map.get(l.role, ""), "party": l.party.id if l.party else "",
             "effect": "Debit" if l.side == "Dr" else "Credit", "amount": l.amount, "remark": l.memo} for l in posting.legs]
