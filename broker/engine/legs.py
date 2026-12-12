"""Ledger legs for each insurance document.

A leg names an *account role* (for example ``premium_clearing``), never an
account. The Velora binding maps roles to ERP service items and accounts and
checks the mapping in ``finance_readiness()``. A posting must balance exactly
or it is refused; there is no rounding plug.
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import date
from decimal import Decimal
from typing import Dict, List, Optional

from .errors import ImbalanceError, ValidationError
from .money import to_decimal
from .premium import PartyRef, PremiumInput, PremiumResult, compute_premium
from .rules import PolicyOptions, RuleSet

# Account roles
RECEIVABLE = "receivable_control"
PAYABLE = "payable_control"
PREMIUM_CLEARING = "premium_clearing"
DUE_TO_CO_BROKERS = "due_to_co_brokers"
COMMISSION_DEFERRED = "commission_deferred"
COMMISSION_INCOME = "commission_income"
ADMIN_FEE_DEFERRED = "admin_fee_deferred"
ADMIN_FEE_INCOME = "admin_fee_income"
OUTPUT_TAX_COMMISSION = "output_tax_commission"
CLAIMS_DUE = "claims_due_from_insurer"
CLAIMS_PAYABLE = "claims_payable_to_insured"
OUTPUT_TAX_ADMIN_FEE = "output_tax_admin_fee"
PRODUCER_EXPENSE = "producer_commission_expense"
OPENING_EQUITY = "opening_balance_equity"
WITHHOLDING_PAYABLE = "withholding_tax_payable"
BANK_RECEIPT = "bank_receipt"   # not mapped in settings: each Premium Receipt names the account that received the money


def levy_expense(code: str) -> str:
    return f"levy_expense:{code}"


def levy_payable(code: str) -> str:
    return f"levy_payable:{code}"


@dataclass(frozen=True)
class Leg:
    role: str
    side: str  # "Dr" | "Cr"
    amount: Decimal
    party: Optional[PartyRef] = None
    memo: str = ""
    base_amount: Optional[Decimal] = None  # set by convert_posting

    def __post_init__(self):
        if self.side not in ("Dr", "Cr"):
            raise ValidationError("leg side must be Dr or Cr")
        if self.amount <= 0:
            raise ValidationError(f"leg {self.role}: amount must be positive, got {self.amount}")


@dataclass(frozen=True)
class Deferral:
    """A deferred amount the ERP releases over time (commission, admin fee)."""
    from_role: str
    to_role: str
    amount: Decimal
    start: date
    end: date


@dataclass
class Posting:
    source_type: str
    source_id: str
    posting_date: date
    currency: str
    legs: List[Leg]
    deferrals: List[Deferral] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)

    def total(self, side: str, base: bool = False) -> Decimal:
        return sum(((l.base_amount if base else l.amount) for l in self.legs if l.side == side), Decimal(0))

    def validate(self) -> "Posting":
        if not self.legs:
            raise ImbalanceError(f"{self.source_type} {self.source_id}: no legs")
        dr, cr = self.total("Dr"), self.total("Cr")
        if dr != cr:
            raise ImbalanceError(f"{self.source_type} {self.source_id}: Dr {dr} != Cr {cr}")
        if any(l.base_amount is not None for l in self.legs):
            bdr, bcr = self.total("Dr", True), self.total("Cr", True)
            if bdr != bcr:
                raise ImbalanceError(f"{self.source_type} {self.source_id}: base Dr {bdr} != Cr {bcr}")
        return self


def _add(legs: List[Leg], role: str, side: str, amount: Decimal, party: Optional[PartyRef] = None, memo: str = ""):
    if amount and amount > 0:
        legs.append(Leg(role, side, amount, party, memo))


def _premium_legs(result: PremiumResult, insured: PartyRef, opts: PolicyOptions):
    """Debit Note legs. Returns (legs, deferral_specs)."""
    legs: List[Leg] = []
    _add(legs, RECEIVABLE, "Dr", result.receivable_total, insured, "premium due from insured")
    for i in result.insurers:
        _add(legs, PREMIUM_CLEARING, "Cr", i.net_premium, i.insurer, "net premium remittable")
    comm_role = COMMISSION_DEFERRED if opts.commission_recognition == "deferred" else COMMISSION_INCOME
    _add(legs, comm_role, "Cr", result.lead_commission, None, "brokerage commission")
    for c in result.co_brokers:
        _add(legs, DUE_TO_CO_BROKERS, "Cr", c.net_due, c.broker, "commission due to co-broker")
    fee_role = ADMIN_FEE_DEFERRED if opts.admin_fee_recognition == "deferred" else ADMIN_FEE_INCOME
    _add(legs, fee_role, "Cr", result.admin_fee_total, None, "admin fee on co-broker commission")
    _add(legs, OUTPUT_TAX_ADMIN_FEE, "Cr", result.admin_fee_tax_total, None, "tax on admin fee")
    _add(legs, OUTPUT_TAX_COMMISSION, "Cr", result.tax_on_commission, None, "tax on commission")
    for l in result.levies:
        if l.bearer == "broker":
            _add(legs, levy_expense(l.code), "Dr", l.amount, None, f"{l.code} levy cost")
        _add(legs, levy_payable(l.code), "Cr", l.amount, None, f"{l.code} payable to authority")
    return legs, comm_role, fee_role


def debit_note_posting(
    source_id: str,
    inp: PremiumInput,
    result: PremiumResult,
    opts: PolicyOptions,
    currency: str,
    period_start: Optional[date] = None,
    period_end: Optional[date] = None,
) -> Posting:
    legs, comm_role, fee_role = _premium_legs(result, inp.insured, opts)
    deferrals: List[Deferral] = []
    if comm_role == COMMISSION_DEFERRED or fee_role == ADMIN_FEE_DEFERRED:
        if period_start is None or period_end is None or period_end < period_start:
            raise ValidationError("deferred recognition needs a valid policy period")
    if comm_role == COMMISSION_DEFERRED and result.lead_commission > 0:
        deferrals.append(Deferral(COMMISSION_DEFERRED, COMMISSION_INCOME, result.lead_commission, period_start, period_end))
    if fee_role == ADMIN_FEE_DEFERRED and result.admin_fee_total > 0:
        deferrals.append(Deferral(ADMIN_FEE_DEFERRED, ADMIN_FEE_INCOME, result.admin_fee_total, period_start, period_end))
    return Posting("Debit Note", source_id, inp.posting_date, currency, legs, deferrals, list(result.warnings)).validate()


def credit_note_posting(source_id: str, posting_date: date, currency: str, payee: PartyRef,
                        amount: Decimal, clearing_role: str = PREMIUM_CLEARING) -> Posting:
    """One Credit Note: clears the payee's share and records what is owed to them."""
    if payee.kind != "supplier":
        raise ValidationError("a credit note payee must be a supplier party")
    amount = to_decimal(amount, "amount")
    legs = [
        Leg(clearing_role, "Dr", amount, payee, "share cleared from premium clearing"),
        Leg(PAYABLE, "Cr", amount, payee, "payable to payee"),
    ]
    return Posting("Credit Note", source_id, posting_date, currency, legs).validate()


def credit_note_postings(debit_note_id: str, result: PremiumResult, posting_date: date, currency: str) -> Dict[str, Posting]:
    """Every Credit Note a Debit Note generates, keyed by payee id."""
    out: Dict[str, Posting] = {}
    for i in result.insurers:
        if i.net_premium > 0:
            out[i.insurer.id] = credit_note_posting(f"{debit_note_id}/CN/{i.insurer.id}", posting_date, currency,
                                                    i.insurer, i.net_premium, PREMIUM_CLEARING)
    for c in result.co_brokers:
        if c.net_due > 0:
            if c.broker.id in out:
                raise ValidationError(f"{c.broker.id} is both an insurer and a co-broker on {debit_note_id}")
            out[c.broker.id] = credit_note_posting(f"{debit_note_id}/CN/{c.broker.id}", posting_date, currency,
                                                   c.broker, c.net_due, DUE_TO_CO_BROKERS)
    return out


def flip(posting: Posting, source_type: str, source_id: str) -> Posting:
    legs = [replace(l, side="Cr" if l.side == "Dr" else "Dr") for l in posting.legs]
    return Posting(source_type, source_id, posting.posting_date, posting.currency, legs, [], list(posting.warnings)).validate()


def return_premium_posting(
    source_id: str,
    original: PremiumInput,
    return_gross: Decimal,
    return_date: date,
    rules: RuleSet,
    opts: PolicyOptions,
    currency: str,
    commission_clawback: str = "full",
):
    """Return Premium (refund to the insured, recovery from payees).

    The returned premium is run through the same rules and shares as the
    original, then the sides are flipped. ``commission_clawback='none'`` means
    the broker keeps its commission on the returned premium: no commission,
    tax, co-broker or admin-fee adjustment, the whole return goes back to the
    insurers' clearing.

    Returns ``(refund_posting, {payee_id: recovery_posting})``.
    """
    if commission_clawback not in ("full", "none"):
        raise ValidationError("commission_clawback must be full or none")
    rg = to_decimal(return_gross, "return_gross")
    if rg <= 0:
        raise ValidationError("return premium must be positive")
    if rg > to_decimal(original.gross_premium):
        raise ValidationError("return premium is more than the original gross premium")
    from dataclasses import replace as dc_replace
    from .premium import InsurerShare
    if commission_clawback == "none":
        shares = [InsurerShare(s.insurer, s.proportion, Decimal(0)) for s in original.insurers]
        inp = dc_replace(original, gross_premium=rg, posting_date=return_date, insurers=shares,
                         lead_share_pct=Decimal(100), co_brokers=[], deduct_admin_fee=False)
    else:
        inp = dc_replace(original, gross_premium=rg, posting_date=return_date)
    result = compute_premium(inp, rules, opts)
    legs, _, _ = _premium_legs(result, inp.insured, opts)
    base = Posting("Return Premium", source_id, return_date, currency, legs).validate()
    refund = flip(base, "Return Premium", source_id)
    recoveries = {
        pid: flip(p, "Return Premium", f"{source_id}/CN/{pid}")
        for pid, p in credit_note_postings(source_id, result, return_date, currency).items()
    }
    return refund, recoveries, result


def transfer_posting(source_type: str, source_id: str, posting_date: date, currency: str, from_role: str, to_role: str,
                     amount: Decimal, memo: str = "") -> Posting:
    """Move an amount between two roles: Dr ``from_role``, Cr ``to_role`` (a deferred-commission release, for example)."""
    amount = to_decimal(amount, "amount")
    if amount <= 0:
        raise ValidationError("transfer amount must be positive")
    return Posting(source_type, source_id, posting_date, currency,
                   [Leg(from_role, "Dr", amount, None, memo), Leg(to_role, "Cr", amount, None, memo)]).validate()


def claim_settlement_posting(source_id: str, posting_date: date, currency: str, insured: PartyRef, insurer: PartyRef,
                             amount: Decimal) -> Posting:
    """A claim the insurer has agreed to pay: due from the insurer, payable to the insured. No income, no cost."""
    if insured.kind != "customer" or insurer.kind != "supplier":
        raise ValidationError("a claim settlement is between an insured (customer) and an insurer (supplier)")
    amount = to_decimal(amount, "amount")
    if amount <= 0:
        raise ValidationError("claim amount must be positive")
    return Posting("Claim Settlement Note", source_id, posting_date, currency, [
        Leg(CLAIMS_DUE, "Dr", amount, insurer, "claim due from insurer"),
        Leg(CLAIMS_PAYABLE, "Cr", amount, insured, "claim payable to insured")]).validate()


def producer_statement_posting(source_id: str, posting_date: date, currency: str, producer: PartyRef, gross: Decimal, withholding: Decimal) -> Posting:
    """Commission earned by a producer: a cost to the broker, owed to the producer net of tax withheld, and the tax owed to the tax authority."""
    if producer.kind != "supplier":
        raise ValidationError("a producer is paid as a supplier")
    gross, withholding = to_decimal(gross, "gross"), to_decimal(withholding, "withholding")
    if gross <= 0 or withholding < 0 or withholding >= gross:
        raise ValidationError("producer commission must be positive and the tax withheld must be less than it")
    legs = [Leg(PRODUCER_EXPENSE, "Dr", gross, None, "producer commission"),
            Leg(PAYABLE, "Cr", gross - withholding, producer, "payable to producer")]
    if withholding > 0:
        legs.append(Leg(WITHHOLDING_PAYABLE, "Cr", withholding, None, "tax withheld from producer"))
    return Posting("Producer Statement", source_id, posting_date, currency, legs).validate()


def opening_commission_posting(source_id: str, posting_date: date, currency: str, commission: Decimal, admin_fee: Decimal) -> Posting:
    """Commission and admin fee already received but not yet earned when the books were opened, brought in against opening balance equity."""
    commission, admin_fee = to_decimal(commission, "commission"), to_decimal(admin_fee, "admin fee")
    if commission < 0 or admin_fee < 0 or commission + admin_fee <= 0:
        raise ValidationError("opening commission must be positive")
    legs = [Leg(OPENING_EQUITY, "Dr", commission + admin_fee, None, "opening unearned commission and fees")]
    if commission > 0:
        legs.append(Leg(COMMISSION_DEFERRED, "Cr", commission, None, "opening unearned commission"))
    if admin_fee > 0:
        legs.append(Leg(ADMIN_FEE_DEFERRED, "Cr", admin_fee, None, "opening unearned admin fee"))
    return Posting("Opening Commission Balance", source_id, posting_date, currency, legs).validate()


def premium_receipt_posting(source_id: str, posting_date: date, currency: str, customer: PartyRef, amount: Decimal) -> Posting:
    """Money received from an insured: the bank (or cash) account is debited and the insured's receivable is reduced."""
    if customer.kind != "customer":
        raise ValidationError("a premium receipt is received from a customer")
    amount = to_decimal(amount, "amount")
    if amount <= 0:
        raise ValidationError("the amount received must be positive")
    legs = [Leg(BANK_RECEIPT, "Dr", amount, None, "premium received"), Leg(RECEIVABLE, "Cr", amount, customer, "received from insured")]
    return Posting("Premium Receipt", source_id, posting_date, currency, legs).validate()


def deferred_reversals(posting: Posting) -> dict:
    """Deferred commission and admin fee reversed by a posting (the Dr legs on the deferred roles)."""
    out: dict = {}
    for l in posting.legs:
        if l.role in (COMMISSION_DEFERRED, ADMIN_FEE_DEFERRED) and l.side == "Dr":
            out[l.role] = out.get(l.role, Decimal(0)) + l.amount
    return out
