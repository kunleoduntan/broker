"""Reinsurance technical account (usually quarterly), one per placement.

Premium, return premium, ceding commission and claims are split by each
reinsurer's signed line. Brokerage is the broker's deduction from the
reinsurers' share. The cedant ends with one net balance and each reinsurer
with one net balance, so one payment per party settles the period.

Cedant owes the broker:  premium - return premium - ceding commission - claims
Reinsurer j is owed:     share_j of that figure, less its brokerage
Broker keeps:            total brokerage
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import List

from .errors import ValidationError
from .legs import Leg, Posting, PAYABLE, RECEIVABLE, CLAIMS_DUE, CLAIMS_PAYABLE
from .money import allocate, pct, to_decimal
from .premium import PartyRef
from .rules import PolicyOptions

REINSURANCE_BROKERAGE = "reinsurance_brokerage_income"
REINSURANCE_CLEARING = "reinsurance_clearing"


@dataclass(frozen=True)
class ReinsurerLine:
    reinsurer: PartyRef
    signed_line: Decimal         # percent of the placement
    brokerage_rate: Decimal      # percent of that reinsurer's net premium


@dataclass
class ReinsuranceAccountInput:
    cedant: PartyRef
    placement_id: str
    period_start: date
    period_end: date
    premium: Decimal
    return_premium: Decimal
    claims_paid: Decimal
    ceding_commission_rate: Decimal
    reinsurers: List[ReinsurerLine]


@dataclass(frozen=True)
class ReinsurerBalance:
    reinsurer: PartyRef
    premium: Decimal
    return_premium: Decimal
    ceding_commission: Decimal
    claims: Decimal
    brokerage: Decimal
    net: Decimal  # positive = broker owes the reinsurer, negative = reinsurer owes the broker


@dataclass
class ReinsuranceAccountResult:
    cedant_balance: Decimal      # positive = cedant owes the broker, negative = broker owes the cedant
    brokerage_total: Decimal
    reinsurers: List[ReinsurerBalance] = field(default_factory=list)


def compute_reinsurance_account(inp: ReinsuranceAccountInput, opts: PolicyOptions = PolicyOptions()) -> ReinsuranceAccountResult:
    prec, mode = opts.currency_precision, opts.rounding
    if not inp.reinsurers:
        raise ValidationError("a reinsurance account needs at least one reinsurer")
    if inp.cedant.kind != "customer":
        raise ValidationError("the cedant must be a customer party")
    if inp.period_end < inp.period_start:
        raise ValidationError("period end is before period start")
    lines = [to_decimal(r.signed_line) for r in inp.reinsurers]
    if any(l <= 0 for l in lines) or sum(lines, Decimal(0)) != 100:
        raise ValidationError(f"signed lines add up to {sum(lines, Decimal(0))}, expected 100")
    ids = [r.reinsurer.id for r in inp.reinsurers]
    if len(set(ids)) != len(ids):
        raise ValidationError("a reinsurer appears twice")
    for r in inp.reinsurers:
        if r.reinsurer.kind != "supplier":
            raise ValidationError("reinsurers must be supplier parties")
        if not (0 <= to_decimal(r.brokerage_rate) <= 100):
            raise ValidationError("brokerage rate must be between 0 and 100")
    p, rp, cl = (to_decimal(inp.premium, "premium"), to_decimal(inp.return_premium, "return_premium"),
                 to_decimal(inp.claims_paid, "claims_paid"))
    if p < 0 or rp < 0 or cl < 0:
        raise ValidationError("premium, return premium and claims cannot be negative")
    if rp > p:
        raise ValidationError("return premium is more than premium")
    cc_rate = to_decimal(inp.ceding_commission_rate)
    if not (0 <= cc_rate <= 100):
        raise ValidationError("ceding commission rate must be between 0 and 100")
    cc_total = pct(p - rp, cc_rate, prec, mode)

    p_parts = allocate(p, lines, prec)
    rp_parts = allocate(rp, lines, prec)
    cc_parts = allocate(cc_total, lines, prec)
    cl_parts = allocate(cl, lines, prec)

    balances: List[ReinsurerBalance] = []
    brokerage_total = Decimal(0)
    for r, pj, rj, cj, lj in zip(inp.reinsurers, p_parts, rp_parts, cc_parts, cl_parts):
        brokerage = pct(pj - rj - cj, to_decimal(r.brokerage_rate), prec, mode)
        net = pj - rj - cj - brokerage - lj
        brokerage_total += brokerage
        balances.append(ReinsurerBalance(r.reinsurer, pj, rj, cj, lj, brokerage, net))
    cedant_balance = (p - rp - cc_total) - cl
    return ReinsuranceAccountResult(cedant_balance, brokerage_total, balances)


def reinsurance_account_posting(source_id: str, inp: ReinsuranceAccountInput, result: ReinsuranceAccountResult,
                                posting_date: date, currency: str) -> Posting:
    """One posting: cedant balance, one balance per reinsurer, brokerage income."""
    legs: List[Leg] = []
    cb = result.cedant_balance
    if cb > 0:
        legs.append(Leg(RECEIVABLE, "Dr", cb, inp.cedant, "balance due from cedant"))
    elif cb < 0:
        legs.append(Leg(CLAIMS_PAYABLE, "Cr", -cb, inp.cedant, "balance due to cedant"))
    for b in result.reinsurers:
        if b.net > 0:
            legs.append(Leg(PAYABLE, "Cr", b.net, b.reinsurer, "balance due to reinsurer"))
        elif b.net < 0:
            legs.append(Leg(CLAIMS_DUE, "Dr", -b.net, b.reinsurer, "balance due from reinsurer"))
    if result.brokerage_total > 0:
        legs.append(Leg(REINSURANCE_BROKERAGE, "Cr", result.brokerage_total, None, "brokerage retained"))
    return Posting("Reinsurance Account", source_id, posting_date, currency, legs).validate()


def reinsurance_recovery_posting(source_id: str, cedant: PartyRef, shares: List[tuple], posting_date: date, currency: str) -> Posting:
    """A cash call on reinsurers: each reinsurer owes the broker its share, the broker owes the cedant the total.

    ``shares`` is a list of (reinsurer PartyRef, amount). Amounts of zero are skipped.
    """
    if cedant.kind != "customer":
        raise ValidationError("the cedant must be a customer party")
    legs: List[Leg] = []
    total = Decimal(0)
    for party, amount in shares:
        amount = to_decimal(amount, "recovery share")
        if amount < 0:
            raise ValidationError("a recovery share cannot be negative")
        if party.kind != "supplier":
            raise ValidationError("reinsurers must be supplier parties")
        if amount > 0:
            legs.append(Leg(CLAIMS_DUE, "Dr", amount, party, "recovery due from reinsurer"))
            total += amount
    if total <= 0:
        raise ValidationError("there is no recovery to post")
    legs.append(Leg(CLAIMS_PAYABLE, "Cr", total, cedant, "recovery due to cedant"))
    return Posting("Reinsurance Recovery", source_id, posting_date, currency, legs).validate()
