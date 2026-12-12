"""Treaty and facultative reinsurance arithmetic. Decimal only, no database.

Proportional: quota share, surplus lines.
Non-proportional: excess of loss layers with reinstatements, stop loss.
Terms: deposit and minimum premium adjustment, sliding scale commission,
profit commission with deficit carried forward.
Placement: signing down written lines to 100 percent, splitting an amount by
signed line, and the facultative terms for one slip.

Nothing here rounds twice: each money figure is rounded once, and every split
adds up exactly (largest remainder).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal, localcontext
from typing import List, Optional, Sequence

from .errors import ValidationError
from .money import allocate, pct, quantize, to_decimal

ZERO = Decimal(0)
HUNDRED = Decimal(100)
LINE_PRECISION = 4   # signed lines are kept to four decimals of a percent


def _d(value, field_name="value") -> Decimal:
    return to_decimal(value, field_name)


def _rate(value, name: str) -> Decimal:
    r = _d(value, name)
    if not (0 <= r <= 100):
        raise ValidationError(f"{name} must be between 0 and 100")
    return r


def _non_negative(value, name: str) -> Decimal:
    v = _d(value, name)
    if v < 0:
        raise ValidationError(f"{name} cannot be negative")
    return v


# --------------------------------------------------------------------------
# Placement: written lines, signing down, splitting by signed line
# --------------------------------------------------------------------------

@dataclass(frozen=True)
class PlacementResult:
    written_total: Decimal
    signed: List[Decimal]        # one per reinsurer, adds up to 100 when fully placed
    unplaced: Decimal            # percent still to place (0 when fully placed)
    oversubscribed: bool


def sign_down(written: Sequence[Decimal]) -> PlacementResult:
    """Turn written lines into signed lines.

    Over 100: every line is scaled down in proportion so the panel adds to 100
    (signing down). Under 100: lines are signed as written and the shortfall is
    reported as unplaced.
    """
    lines = [_d(w, "written line") for w in written]
    if not lines:
        raise ValidationError("a placement needs at least one reinsurer")
    if any(w <= 0 for w in lines):
        raise ValidationError("every written line must be above zero")
    total = sum(lines, ZERO)
    if total >= HUNDRED:
        signed = allocate(HUNDRED, lines, LINE_PRECISION)
        return PlacementResult(total, signed, ZERO, total > HUNDRED)
    return PlacementResult(total, [quantize(w, LINE_PRECISION) for w in lines], HUNDRED - total, False)


def split_by_line(amount: Decimal, signed_lines: Sequence[Decimal], precision: int = 2) -> List[Decimal]:
    """Share an amount among reinsurers by signed line; the parts add up exactly."""
    lines = [_d(l, "signed line") for l in signed_lines]
    if not lines or any(l <= 0 for l in lines):
        raise ValidationError("signed lines must all be above zero")
    return allocate(_d(amount, "amount"), lines, precision)


# --------------------------------------------------------------------------
# Proportional treaties
# --------------------------------------------------------------------------

@dataclass(frozen=True)
class ProportionalResult:
    cession_percent: Decimal
    ceded_premium: Decimal
    ceded_loss: Decimal
    ceding_commission: Decimal
    retained_premium: Decimal
    retained_loss: Decimal


def proportional_cession(premium, loss, cession_percent, ceding_commission_rate=0,
                         precision: int = 2, mode: str = "half_up") -> ProportionalResult:
    """Quota share, or a surplus cession once its percentage is known."""
    p, l = _non_negative(premium, "premium"), _non_negative(loss, "loss")
    c = _rate(cession_percent, "cession percent")
    cc = _rate(ceding_commission_rate, "ceding commission rate")
    ceded_p = pct(p, c, precision, mode)
    ceded_l = pct(l, c, precision, mode)
    commission = pct(ceded_p, cc, precision, mode)
    return ProportionalResult(c, ceded_p, ceded_l, commission, p - ceded_p, l - ceded_l)


@dataclass(frozen=True)
class SurplusResult:
    sum_insured: Decimal
    retained_sum_insured: Decimal
    ceded_sum_insured: Decimal
    cession_percent: Decimal         # ceded share of the risk, six decimals
    capacity: Decimal                # retention plus lines
    over_capacity: Decimal           # sum insured the treaty cannot take (needs facultative)


def surplus_cession(sum_insured, retention, lines) -> SurplusResult:
    """A surplus treaty of ``lines`` times the retention, per risk.

    Below the retention nothing is ceded. Above it the treaty takes the excess
    up to ``lines`` x retention. Anything beyond that is over capacity and
    goes to facultative or stays with the cedant.
    """
    si = _non_negative(sum_insured, "sum insured")
    ret = _d(retention, "retention")
    n = _non_negative(lines, "lines")
    if ret <= 0:
        raise ValidationError("retention must be above zero")
    if si == 0:
        raise ValidationError("sum insured must be above zero")
    capacity = ret + ret * n
    ceded = min(max(si - ret, ZERO), ret * n)
    retained = si - ceded - max(si - capacity, ZERO)
    over = max(si - capacity, ZERO)
    with localcontext() as ctx:
        ctx.prec = 50
        cession = quantize(ceded * HUNDRED / si, 6)
    return SurplusResult(si, retained, ceded, cession, capacity, over)


# --------------------------------------------------------------------------
# Excess of loss layers and reinstatements
# --------------------------------------------------------------------------

@dataclass(frozen=True)
class Layer:
    excess: Decimal                         # attachment point
    limit: Decimal                          # limit of one layer
    premium: Decimal                        # annual layer premium (adjusted)
    reinstatement_rates: Sequence[Decimal] = ()   # percent of premium, one per reinstatement, e.g. (100, 100)


@dataclass(frozen=True)
class LayerRecovery:
    layer_index: int
    loss_to_layer: Decimal          # the part of the loss that falls in the layer
    recovery: Decimal               # after the annual capacity is applied
    reinstated: Decimal             # part of the recovery that is reinstated
    reinstatement_premium: Decimal
    capacity_left: Decimal          # limit x (1 + reinstatements) still available


def _layer_checks(layer: Layer) -> None:
    if _d(layer.excess, "excess") < 0:
        raise ValidationError("excess cannot be negative")
    if _d(layer.limit, "limit") <= 0:
        raise ValidationError("layer limit must be above zero")
    if _d(layer.premium, "layer premium") < 0:
        raise ValidationError("layer premium cannot be negative")
    for r in layer.reinstatement_rates:
        _rate(r, "reinstatement rate")


def layer_event(layer: Layer, loss, prior_recovered=0, index: int = 0,
                precision: int = 2, mode: str = "half_up") -> LayerRecovery:
    """One loss against one layer, given what the layer has already paid this year.

    Capacity for the year is limit x (1 + number of reinstatements). The first
    ``n`` limits of recovery are reinstated, each at its own rate, pro rata as
    to amount and 100 percent as to time. The last limit is not reinstated.
    """
    _layer_checks(layer)
    exc, lim = _d(layer.excess, "excess"), _d(layer.limit, "limit")
    prem = _d(layer.premium, "layer premium")
    rates = [_d(r) for r in layer.reinstatement_rates]
    n = len(rates)
    loss_d = _non_negative(loss, "loss")
    prior = _non_negative(prior_recovered, "prior recovered")
    capacity = lim * (1 + n)
    if prior > capacity:
        raise ValidationError("prior recoveries are more than the layer's annual capacity")
    to_layer = min(max(loss_d - exc, ZERO), lim)
    recovery = min(to_layer, capacity - prior)
    r0 = min(prior, lim * n)
    r1 = min(prior + recovery, lim * n)
    reinstated = r1 - r0
    cost = ZERO
    with localcontext() as ctx:
        ctx.prec = 50
        for k, rate in enumerate(rates):
            lo, hi = lim * k, lim * (k + 1)
            overlap = max(min(r1, hi) - max(r0, lo), ZERO)
            if overlap:
                cost += overlap / lim * prem * rate / HUNDRED
    return LayerRecovery(index, to_layer, recovery, reinstated, quantize(cost, precision, mode),
                         capacity - prior - recovery)


@dataclass(frozen=True)
class ProgrammeRecovery:
    loss: Decimal
    layers: List[LayerRecovery]
    total_recovery: Decimal
    total_reinstatement_premium: Decimal
    retained_by_cedant: Decimal      # loss not recovered from any layer


def programme_event(layers: Sequence[Layer], loss, prior_recovered: Optional[Sequence[Decimal]] = None,
                    precision: int = 2, mode: str = "half_up") -> ProgrammeRecovery:
    """A loss against a tower of layers. ``prior_recovered`` is one figure per layer."""
    if not layers:
        raise ValidationError("a programme needs at least one layer")
    prior = list(prior_recovered) if prior_recovered is not None else [ZERO] * len(layers)
    if len(prior) != len(layers):
        raise ValidationError("prior recoveries must have one figure per layer")
    ordered = sorted(range(len(layers)), key=lambda i: _d(layers[i].excess))
    for a, b in zip(ordered, ordered[1:]):
        if _d(layers[a].excess) + _d(layers[a].limit) > _d(layers[b].excess):
            raise ValidationError("layers overlap")
    out = [layer_event(layers[i], loss, prior[i], i, precision, mode) for i in range(len(layers))]
    total = sum((r.recovery for r in out), ZERO)
    cost = sum((r.reinstatement_premium for r in out), ZERO)
    loss_d = _d(loss, "loss")
    return ProgrammeRecovery(loss_d, out, total, cost, loss_d - total)


def deposit_adjustment(rate_percent, subject_premium, deposit_premium, minimum_premium=0,
                       precision: int = 2, mode: str = "half_up"):
    """Adjust a rated treaty at expiry.

    Adjusted premium is the rate on the final subject premium, never below the
    minimum premium. The difference to the deposit is due (positive) or
    returnable (negative).
    Returns (adjusted_premium, adjustment).
    """
    rate = _rate(rate_percent, "rate")
    spi = _non_negative(subject_premium, "subject premium")
    dep = _non_negative(deposit_premium, "deposit premium")
    floor = _non_negative(minimum_premium, "minimum premium")
    adjusted = max(pct(spi, rate, precision, mode), floor)
    return adjusted, adjusted - dep


def stop_loss_recovery(subject_premium, claims, attachment_loss_ratio, limit_loss_ratio,
                       precision: int = 2, mode: str = "half_up") -> Decimal:
    """Stop loss: pays claims above an attachment loss ratio, up to a limit ratio of premium."""
    spi = _non_negative(subject_premium, "subject premium")
    cl = _non_negative(claims, "claims")
    attach = pct(spi, _d(attachment_loss_ratio, "attachment ratio"), precision, mode)
    limit = pct(spi, _d(limit_loss_ratio, "limit ratio"), precision, mode)
    return min(max(cl - attach, ZERO), limit)


# --------------------------------------------------------------------------
# Commission terms
# --------------------------------------------------------------------------

def sliding_scale_rate(loss_ratio, provisional_rate, provisional_loss_ratio, slide, min_rate, max_rate) -> Decimal:
    """Sliding scale ceding commission.

    The rate moves by ``slide`` points for every point the loss ratio is below
    (up) or above (down) the provisional loss ratio, kept between the minimum
    and maximum rate. A slide of 1 is the common one-for-one scale.
    """
    lr = _non_negative(loss_ratio, "loss ratio")
    prov, plr = _rate(provisional_rate, "provisional rate"), _d(provisional_loss_ratio, "provisional loss ratio")
    lo, hi = _rate(min_rate, "minimum rate"), _rate(max_rate, "maximum rate")
    if lo > hi:
        raise ValidationError("minimum rate is above the maximum rate")
    if not (lo <= prov <= hi):
        raise ValidationError("provisional rate is outside the minimum and maximum")
    raw = prov + (plr - lr) * _d(slide, "slide")
    return min(max(raw, lo), hi)


@dataclass(frozen=True)
class ProfitCommissionResult:
    profit: Decimal                  # before the deficit brought forward is used
    commission: Decimal
    deficit_carried_forward: Decimal


def profit_commission(premium, ceding_commission, brokerage, claims, management_expense_percent,
                      profit_commission_percent, deficit_brought_forward=0,
                      precision: int = 2, mode: str = "half_up") -> ProfitCommissionResult:
    """Profit commission for one accounting period.

    profit = premium - ceding commission - brokerage - claims
             - management expense (percent of premium) - deficit brought forward
    The commission is the agreed percent of a positive profit. A negative
    profit is carried forward as a deficit.
    """
    p = _non_negative(premium, "premium")
    cc, br, cl = _non_negative(ceding_commission, "ceding commission"), _non_negative(brokerage, "brokerage"), _non_negative(claims, "claims")
    mgmt = pct(p, _rate(management_expense_percent, "management expense"), precision, mode)
    dbf = _non_negative(deficit_brought_forward, "deficit brought forward")
    profit = p - cc - br - cl - mgmt - dbf
    if profit > 0:
        return ProfitCommissionResult(profit, pct(profit, _rate(profit_commission_percent, "profit commission rate"), precision, mode), ZERO)
    return ProfitCommissionResult(profit, ZERO, -profit)


# --------------------------------------------------------------------------
# Facultative placement terms for one slip
# --------------------------------------------------------------------------

@dataclass(frozen=True)
class FacLine:
    signed_line: Decimal
    brokerage_rate: Decimal


@dataclass(frozen=True)
class FacReinsurerTerms:
    premium: Decimal
    ceding_commission: Decimal
    brokerage: Decimal
    net: Decimal             # the reinsurer's net premium after commission and brokerage
    sum_reinsured: Decimal


@dataclass(frozen=True)
class FacTerms:
    ceded_sum_insured: Decimal
    ceded_premium: Decimal
    ceding_commission: Decimal
    brokerage_total: Decimal
    net_due_from_cedant: Decimal       # ceded premium less ceding commission
    reinsurers: List[FacReinsurerTerms] = field(default_factory=list)


def facultative_terms(sum_insured, premium, ceded_percent, ceding_commission_rate,
                      lines: Sequence[FacLine], precision: int = 2, mode: str = "half_up") -> FacTerms:
    """Terms of a facultative cession: what each reinsurer carries and pays."""
    si, p = _non_negative(sum_insured, "sum insured"), _non_negative(premium, "premium")
    c = _rate(ceded_percent, "ceded percent")
    if c == 0:
        raise ValidationError("ceded percent must be above zero")
    cc_rate = _rate(ceding_commission_rate, "ceding commission rate")
    signed = [_d(l.signed_line, "signed line") for l in lines]
    if not lines or any(s <= 0 for s in signed) or sum(signed, ZERO) != HUNDRED:
        raise ValidationError(f"signed lines add up to {sum(signed, ZERO)}, expected 100")
    ceded_si = pct(si, c, precision, mode)
    ceded_p = pct(p, c, precision, mode)
    cc_total = pct(ceded_p, cc_rate, precision, mode)
    p_parts = allocate(ceded_p, signed, precision)
    cc_parts = allocate(cc_total, signed, precision)
    si_parts = allocate(ceded_si, signed, precision)
    terms: List[FacReinsurerTerms] = []
    brokerage_total = ZERO
    for line, pj, cj, sj in zip(lines, p_parts, cc_parts, si_parts):
        rate = _rate(line.brokerage_rate, "brokerage rate")
        b = pct(pj - cj, rate, precision, mode)
        brokerage_total += b
        terms.append(FacReinsurerTerms(pj, cj, b, pj - cj - b, sj))
    return FacTerms(ceded_si, ceded_p, cc_total, brokerage_total, ceded_p - cc_total, terms)


# --------------------------------------------------------------------------
# Recoveries (cash call, loss advice) split by signed line
# --------------------------------------------------------------------------

@dataclass(frozen=True)
class RecoveryShare:
    gross: Decimal
    reinsurer_shares: List[Decimal]
    cedant_share: Decimal        # loss left with the cedant after the cession percent


def proportional_recovery(loss, cession_percent, signed_lines: Sequence[Decimal],
                          precision: int = 2, mode: str = "half_up") -> RecoveryShare:
    """Recovery under a proportional treaty or a fac cession, shared by line."""
    l = _non_negative(loss, "loss")
    recoverable = pct(l, _rate(cession_percent, "cession percent"), precision, mode)
    return RecoveryShare(recoverable, split_by_line(recoverable, signed_lines, precision), l - recoverable)


def programme_recovery_shares(recovery, signed_lines: Sequence[Decimal], precision: int = 2) -> List[Decimal]:
    """Share a layer's recovery among that layer's reinsurers by signed line."""
    return split_by_line(_d(recovery, "recovery"), signed_lines, precision)
