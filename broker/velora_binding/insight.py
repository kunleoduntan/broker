"""Rules that flag things worth a second look. Plain arithmetic and comparisons, no model involved."""
from __future__ import annotations

from datetime import date, timedelta
from statistics import median
from typing import Iterable, List, Mapping


def _d(v):
    if v in (None, ""):
        return None
    return v if isinstance(v, date) else date.fromisoformat(str(v)[:10])


def claim_flags(claim: Mapping, policy: Mapping, other_claims: Iterable[Mapping] = ()) -> List[str]:
    """Reasons an adjuster might look harder at a claim. ``other_claims`` are the other claims on the same policy."""
    flags: List[str] = []
    loss, noted, start = _d(claim.get("loss_date")), _d(claim.get("notified_date")), _d(policy.get("start_date"))
    if loss and start and 0 <= (loss - start).days <= 30:
        flags.append(f"Loss happened {(loss - start).days} days after the policy started")
    if loss and noted and (noted - loss).days > 30:
        flags.append(f"Notified {(noted - loss).days} days after the loss")
    amount = float(claim.get("claimed_amount") or 0)
    insured = float(policy.get("sum_insured") or 0)
    if insured and amount > insured:
        flags.append("Claimed amount is more than the sum insured")
    others = [c for c in other_claims if c.get("name") != claim.get("name")]
    if len(others) >= 2:
        flags.append(f"{len(others)} other claims already on this policy")
    for c in others:
        if _d(c.get("loss_date")) == loss and (c.get("cause_of_loss") or "") == (claim.get("cause_of_loss") or ""):
            flags.append(f"Looks like a duplicate of {c.get('name')} (same date and cause)")
    if claim.get("third_party_involved") and not claim.get("subrogation"):
        flags.append("Third party involved: consider whether recovery is possible")
    return flags


def rate_outlier(rate: float, history: Iterable[float], min_history: int = 5) -> str:
    """Compare a premium rate (premium / sum insured) with the rates charged before for the same class. Median and spread, so one odd past rate does not distort it."""
    past = sorted(float(r) for r in history if r and r > 0)
    if len(past) < min_history or rate <= 0:
        return ""
    mid = median(past)
    spread = median(abs(r - mid) for r in past) or mid * 0.1
    z = (rate - mid) / (1.4826 * spread)
    if abs(z) < 3:
        return ""
    return f"Premium rate {rate * 100:.2f}% is {'above' if z > 0 else 'below'} the usual {mid * 100:.2f}% for this class"


def renewal_notice(insured: str, broker: str, class_name: str, expiry, premium: float, currency: str) -> str:
    """The plain renewal notice used whether or not AI is switched on."""
    exp = _d(expiry)
    return (f"Dear {insured},\n\nYour {class_name} insurance expires on {exp.strftime('%d %B %Y')}. "
            f"To avoid a gap in cover, please confirm that you would like us to renew it. "
            f"The expected premium is {currency} {premium:,.2f}, subject to the insurers' final terms.\n\n"
            f"Please tell us about any changes to what is insured, and we will send you the renewal terms.\n\nKind regards,\n{broker}")
