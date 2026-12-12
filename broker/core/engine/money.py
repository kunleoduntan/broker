"""Decimal money helpers.

All amounts are ``Decimal``. Floats are rejected at the boundary so a stray
float can never leak into a posting. Splits use the largest-remainder method,
so the parts always add up to the whole to the last unit of precision and no
rounding plug is ever needed.
"""
from __future__ import annotations

from decimal import Decimal, ROUND_HALF_UP, ROUND_HALF_EVEN, ROUND_DOWN, localcontext
from typing import Iterable, List, Sequence, Union

from .errors import ValidationError

Money = Decimal
Number = Union[int, str, Decimal]

ROUNDING_MODES = {
    "half_up": ROUND_HALF_UP,
    "half_even": ROUND_HALF_EVEN,
}


def to_decimal(value: Number, field: str = "value") -> Decimal:
    if isinstance(value, bool) or isinstance(value, float):
        raise ValidationError(f"{field}: floats are not accepted, pass a string, int or Decimal")
    if isinstance(value, Decimal):
        d = value
    else:
        try:
            d = Decimal(str(value))
        except Exception as exc:  # decimal.InvalidOperation
            raise ValidationError(f"{field}: not a number: {value!r}") from exc
    if not d.is_finite():
        raise ValidationError(f"{field}: not finite")
    return d


def quantize(value: Decimal, precision: int = 2, mode: str = "half_up") -> Decimal:
    if precision < 0 or precision > 6:
        raise ValidationError("precision must be between 0 and 6")
    if mode not in ROUNDING_MODES:
        raise ValidationError(f"unknown rounding mode {mode!r}")
    exp = Decimal(1).scaleb(-precision)
    with localcontext() as ctx:
        ctx.prec = 50
        return value.quantize(exp, rounding=ROUNDING_MODES[mode])


def pct(base: Decimal, rate_percent: Decimal, precision: int = 2, mode: str = "half_up") -> Decimal:
    """``base * rate_percent / 100`` rounded once."""
    with localcontext() as ctx:
        ctx.prec = 50
        return quantize(base * rate_percent / Decimal(100), precision, mode)


def allocate(total: Decimal, weights: Sequence[Decimal], precision: int = 2) -> List[Decimal]:
    """Split ``total`` in proportion to ``weights`` so the parts add up exactly.

    Largest-remainder method; ties go to the earlier item, so the result is
    deterministic. Weights must be non-negative and not all zero.
    """
    if not weights:
        raise ValidationError("allocate: no weights")
    if any(w < 0 for w in weights):
        raise ValidationError("allocate: negative weight")
    wsum = sum(weights, Decimal(0))
    if wsum == 0:
        raise ValidationError("allocate: weights add up to zero")
    unit = Decimal(1).scaleb(-precision)
    with localcontext() as ctx:
        ctx.prec = 50
        total_q = quantize(total, precision)
        sign = -1 if total_q < 0 else 1
        units = int((abs(total_q) / unit).to_integral_value())
        raw = [Decimal(units) * w / wsum for w in weights]
        base = [int(r.to_integral_value(rounding=ROUND_DOWN)) for r in raw]
        left = units - sum(base)
        order = sorted(range(len(weights)), key=lambda i: (-(raw[i] - base[i]), i))
        for i in order[:left]:
            base[i] += 1
        return [sign * Decimal(b) * unit for b in base]


def allocate_by_weights(total: Decimal, weights: Iterable[Decimal], precision: int = 2) -> List[Decimal]:
    return allocate(total, list(weights), precision)
