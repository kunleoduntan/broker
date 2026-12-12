from __future__ import annotations

from dataclasses import replace
from decimal import Decimal

from .errors import ValidationError
from .legs import Posting
from .money import allocate, quantize, to_decimal


def convert_posting(posting: Posting, rate, base_currency: str, base_precision: int = 2, mode: str = "half_up") -> Posting:
    """Add base-currency amounts to every leg, with no plug account.

    The total debits are converted once and rounded; each side is then split
    across its legs by largest remainder, so base debits equal base credits
    exactly, whatever the rate.
    """
    r = to_decimal(rate, "rate")
    if r <= 0:
        raise ValidationError("exchange rate must be positive")
    if base_currency == posting.currency and r != 1:
        raise ValidationError("rate must be 1 when base currency equals document currency")
    total = quantize(posting.total("Dr") * r, base_precision, mode)
    dr_idx = [i for i, l in enumerate(posting.legs) if l.side == "Dr"]
    cr_idx = [i for i, l in enumerate(posting.legs) if l.side == "Cr"]
    new = list(posting.legs)
    for idx in (dr_idx, cr_idx):
        parts = allocate(total, [posting.legs[i].amount for i in idx], base_precision)
        for i, p in zip(idx, parts):
            new[i] = replace(posting.legs[i], base_amount=p)
    out = Posting(posting.source_type, posting.source_id, posting.posting_date, posting.currency, new,
                  list(posting.deferrals), list(posting.warnings))
    return out.validate()
