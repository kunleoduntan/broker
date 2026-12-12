"""Premium, commission, tax, levy and split computation.

Order of rounding (so everything balances by construction, no plug):

* shared premium per insurer: largest-remainder split of gross premium;
* commission per insurer: rounded once;
* tax on commission per insurer: rounded once;
* net premium per insurer: *derived* (shared - commission - tax), never rounded;
* lead commission: rounded once; the co-broker pool is the remainder, then
  split by largest remainder;
* admin fee and tax on it per co-broker: rounded once; net due is derived.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import List, Optional

from .errors import CapExceededError, ValidationError
from .money import allocate, pct, to_decimal
from .rules import PolicyOptions, RuleSet, pct_value


@dataclass(frozen=True)
class PartyRef:
    kind: str  # "customer" | "supplier"
    id: str

    def __post_init__(self):
        if self.kind not in ("customer", "supplier"):
            raise ValidationError("party kind must be customer or supplier")
        if not self.id:
            raise ValidationError("party id is required")


@dataclass(frozen=True)
class InsurerShare:
    insurer: PartyRef
    proportion: Decimal            # percent of the risk
    commission_rate: Decimal       # percent of this insurer's shared premium


@dataclass(frozen=True)
class CoBroker:
    broker: PartyRef
    proportion: Decimal            # percent of the co-broker pool


@dataclass
class PremiumInput:
    insured: PartyRef
    gross_premium: Decimal
    posting_date: date
    jurisdiction: str
    class_code: str
    insurers: List[InsurerShare]
    lead_share_pct: Decimal = Decimal(100)
    co_brokers: List[CoBroker] = field(default_factory=list)
    admin_fee_rate: Decimal = Decimal(0)
    deduct_admin_fee: bool = False


@dataclass(frozen=True)
class InsurerResult:
    insurer: PartyRef
    proportion: Decimal
    shared_premium: Decimal
    commission: Decimal
    tax: Decimal
    net_premium: Decimal


@dataclass(frozen=True)
class CoBrokerResult:
    broker: PartyRef
    gross_share: Decimal
    admin_fee: Decimal
    admin_fee_tax: Decimal
    net_due: Decimal


@dataclass(frozen=True)
class LevyAmount:
    code: str
    amount: Decimal
    rate: Decimal
    basis: str
    bearer: str


@dataclass
class PremiumResult:
    gross_premium: Decimal
    commission: Decimal
    tax_on_commission: Decimal
    tax_code: Optional[str]
    net_premium: Decimal
    lead_commission: Decimal
    insurers: List[InsurerResult]
    co_brokers: List[CoBrokerResult]
    levies: List[LevyAmount]
    admin_fee_total: Decimal
    admin_fee_tax_total: Decimal
    insured_levy_total: Decimal
    receivable_total: Decimal
    warnings: List[str] = field(default_factory=list)


def _validate(inp: PremiumInput, opts: PolicyOptions):
    if inp.gross_premium is None or to_decimal(inp.gross_premium, "gross_premium") <= 0:
        raise ValidationError("gross premium must be greater than zero")
    if not inp.insurers:
        raise ValidationError("at least one insurer is required")
    seen = set()
    for s in inp.insurers:
        pct_value(s.commission_rate, "commission_rate")
        p = to_decimal(s.proportion, "proportion")
        if p <= 0 or p > 100:
            raise ValidationError("insurer proportion must be above 0 and at most 100")
        if s.insurer.id in seen:
            raise ValidationError(f"insurer {s.insurer.id} appears twice")
        seen.add(s.insurer.id)
        if s.insurer.kind != "supplier":
            raise ValidationError("insurers must be supplier parties")
    total = sum((to_decimal(s.proportion) for s in inp.insurers), Decimal(0))
    if opts.require_full_allocation and total != 100:
        raise ValidationError(f"insurer proportions add up to {total}, expected 100")
    if not opts.require_full_allocation and total > 100:
        raise ValidationError(f"insurer proportions add up to {total}, more than 100")
    if inp.insured.kind != "customer":
        raise ValidationError("the insured must be a customer party")
    pct_value(inp.lead_share_pct, "lead_share_pct")
    if inp.co_brokers:
        if to_decimal(inp.lead_share_pct) >= 100:
            raise ValidationError("lead share must be below 100 when co-brokers are present")
        tot = sum((to_decimal(c.proportion) for c in inp.co_brokers), Decimal(0))
        if tot != 100:
            raise ValidationError(f"co-broker proportions add up to {tot}, expected 100")
        ids = [c.broker.id for c in inp.co_brokers]
        if len(set(ids)) != len(ids):
            raise ValidationError("a co-broker appears twice")
    elif to_decimal(inp.lead_share_pct) != 100:
        raise ValidationError("lead share below 100 needs at least one co-broker")
    pct_value(inp.admin_fee_rate, "admin_fee_rate")
    if inp.deduct_admin_fee and not inp.co_brokers:
        raise ValidationError("admin fee is deducted from co-brokers; none were given")


def compute_premium(inp: PremiumInput, rules: RuleSet, opts: PolicyOptions = PolicyOptions()) -> PremiumResult:
    _validate(inp, opts)
    prec, mode = opts.currency_precision, opts.rounding
    gross = to_decimal(inp.gross_premium, "gross_premium")
    warnings: List[str] = []

    # Tax on commission
    if opts.vat_treatment == "retained_from_premium":
        tax_rule = rules.tax_rule(inp.jurisdiction, inp.posting_date)
        tax_rate, tax_code = tax_rule.rate, tax_rule.code
    else:
        tax_rate, tax_code = Decimal(0), None

    # Shared premium per insurer (sums exactly to the allocated gross)
    weights = [to_decimal(s.proportion) for s in inp.insurers]
    covered = sum(weights, Decimal(0))
    if covered == 100:
        shared = allocate(gross, weights, prec)
    else:  # partial allocation allowed by policy: each share is taken from gross directly
        shared = [pct(gross, w, prec, mode) for w in weights]

    insurers: List[InsurerResult] = []
    for s, sp in zip(inp.insurers, shared):
        comm = pct(sp, to_decimal(s.commission_rate), prec, mode)
        tax = pct(comm, tax_rate, prec, mode) if tax_rate else Decimal(0).quantize(Decimal(1).scaleb(-prec))
        if comm + tax > sp:
            raise ValidationError(f"commission and tax on it exceed the premium share of {s.insurer.id}")
        insurers.append(InsurerResult(s.insurer, to_decimal(s.proportion), sp, comm, tax, sp - comm - tax))

    commission = sum((i.commission for i in insurers), Decimal(0))
    tax_total = sum((i.tax for i in insurers), Decimal(0))
    net_total = sum((i.net_premium for i in insurers), Decimal(0))
    shared_total = sum(shared, Decimal(0))

    # Commission cap
    max_declared = max(to_decimal(s.commission_rate) for s in inp.insurers)
    cap = rules.cap_rule(inp.jurisdiction, inp.class_code, inp.posting_date)
    if cap is not None and max_declared > cap.max_rate:
        msg = f"commission rate {max_declared}% is above the {cap.max_rate}% cap for class {inp.class_code}"
        if cap.mode == "block":
            raise CapExceededError(msg)
        warnings.append(msg)

    # Levies
    levies: List[LevyAmount] = []
    for lr in rules.levy_rules(inp.jurisdiction, inp.class_code, inp.posting_date):
        base = commission if lr.basis == "commission" else shared_total
        levies.append(LevyAmount(lr.code, pct(base, lr.rate, prec, mode), lr.rate, lr.basis, lr.bearer))
    insured_levy_total = sum((l.amount for l in levies if l.bearer == "insured"), Decimal(0))

    # Co-brokers and admin fee
    lead_pct = to_decimal(inp.lead_share_pct)
    co_results: List[CoBrokerResult] = []
    fee_total = fee_tax_total = Decimal(0)
    if inp.co_brokers:
        lead_commission = pct(commission, lead_pct, prec, mode)
        pool = commission - lead_commission
        shares = allocate(pool, [to_decimal(c.proportion) for c in inp.co_brokers], prec)
        for c, gs in zip(inp.co_brokers, shares):
            fee = pct(gs, to_decimal(inp.admin_fee_rate), prec, mode) if inp.deduct_admin_fee else Decimal(0).quantize(Decimal(1).scaleb(-prec))
            fee_tax = pct(fee, tax_rate, prec, mode) if (fee and tax_rate) else Decimal(0).quantize(Decimal(1).scaleb(-prec))
            co_results.append(CoBrokerResult(c.broker, gs, fee, fee_tax, gs - fee - fee_tax))
            fee_total += fee
            fee_tax_total += fee_tax
    else:
        lead_commission = commission

    return PremiumResult(
        gross_premium=shared_total if covered != 100 else gross,
        commission=commission,
        tax_on_commission=tax_total,
        tax_code=tax_code,
        net_premium=net_total,
        lead_commission=lead_commission,
        insurers=insurers,
        co_brokers=co_results,
        levies=levies,
        admin_fee_total=fee_total,
        admin_fee_tax_total=fee_tax_total,
        insured_levy_total=insured_levy_total,
        receivable_total=(shared_total if covered != 100 else gross) + insured_levy_total,
        warnings=warnings,
    )
