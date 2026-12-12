"""Regulation as data.

Nothing here knows about any country. A rule pack (Nigeria, UK, ...) is just a
list of dated rule records loaded into a ``RuleSet``. The most specific rule
wins (exact class and jurisdiction beat the ``*`` wildcard), and among equals
the one with the latest ``effective_from`` on or before the document date wins.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import List, Optional, Sequence

from .errors import RuleNotFoundError, ValidationError
from .money import to_decimal

WILDCARD = "*"
BEARERS = ("broker", "insured")
LEVY_BASES = ("commission", "gross_premium")
CAP_MODES = ("block", "warn")


@dataclass(frozen=True)
class _Dated:
    effective_from: date
    effective_to: Optional[date] = None

    def active_on(self, on: date) -> bool:
        return self.effective_from <= on and (self.effective_to is None or on <= self.effective_to)


@dataclass(frozen=True)
class TaxRule(_Dated):
    """Tax charged on broker commission (VAT, GST, sales tax ...)."""
    code: str = "VAT"
    rate: Decimal = Decimal(0)  # percent
    jurisdiction: str = WILDCARD


@dataclass(frozen=True)
class LevyRule(_Dated):
    """Regulator levy or duty. ``bearer='broker'`` is the broker's own cost
    (expense against a payable to the authority); ``bearer='insured'`` is
    collected from the insured on top of the premium and passed on."""
    code: str = "LEVY"
    rate: Decimal = Decimal(0)  # percent
    basis: str = "commission"
    bearer: str = "broker"
    jurisdiction: str = WILDCARD
    class_code: str = WILDCARD

    def __post_init__(self):
        if self.basis not in LEVY_BASES:
            raise ValidationError(f"levy {self.code}: basis must be one of {LEVY_BASES}")
        if self.bearer not in BEARERS:
            raise ValidationError(f"levy {self.code}: bearer must be one of {BEARERS}")


@dataclass(frozen=True)
class CapRule(_Dated):
    """Maximum commission rate (percent of gross premium) for a class."""
    max_rate: Decimal = Decimal(100)
    mode: str = "block"
    jurisdiction: str = WILDCARD
    class_code: str = WILDCARD

    def __post_init__(self):
        if self.mode not in CAP_MODES:
            raise ValidationError(f"cap: mode must be one of {CAP_MODES}")


def _specificity(rule, jurisdiction: str, class_code: Optional[str]) -> Optional[int]:
    """None when the rule does not match, otherwise a score (higher = more specific)."""
    score = 0
    rj = getattr(rule, "jurisdiction", WILDCARD)
    if rj != WILDCARD:
        if rj != jurisdiction:
            return None
        score += 2
    rc = getattr(rule, "class_code", WILDCARD)
    if rc != WILDCARD:
        if class_code is None or rc != class_code:
            return None
        score += 1
    return score


def _pick(rules: Sequence, jurisdiction: str, class_code: Optional[str], on: date):
    best, best_key = None, None
    for r in rules:
        if not r.active_on(on):
            continue
        s = _specificity(r, jurisdiction, class_code)
        if s is None:
            continue
        key = (s, r.effective_from)
        if best_key is None or key > best_key:
            best, best_key = r, key
    return best


@dataclass
class RuleSet:
    taxes: List[TaxRule] = field(default_factory=list)
    levies: List[LevyRule] = field(default_factory=list)
    caps: List[CapRule] = field(default_factory=list)

    def tax_rule(self, jurisdiction: str, on: date) -> TaxRule:
        r = _pick(self.taxes, jurisdiction, None, on)
        if r is None:
            raise RuleNotFoundError(f"no tax rule for jurisdiction {jurisdiction!r} on {on}")
        return r

    def levy_rules(self, jurisdiction: str, class_code: str, on: date) -> List[LevyRule]:
        """One winning rule per levy code."""
        by_code = {}
        for code in {l.code for l in self.levies}:
            same = [l for l in self.levies if l.code == code]
            r = _pick(same, jurisdiction, class_code, on)
            if r is not None:
                by_code[code] = r
        return [by_code[c] for c in sorted(by_code)]

    def cap_rule(self, jurisdiction: str, class_code: str, on: date) -> Optional[CapRule]:
        return _pick(self.caps, jurisdiction, class_code, on)


def pct_value(v, field_name: str) -> Decimal:
    d = to_decimal(v, field_name)
    if d < 0 or d > 100:
        raise ValidationError(f"{field_name}: must be between 0 and 100")
    return d
