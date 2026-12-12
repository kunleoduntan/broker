"""Broker accounting policy (set in Broker Settings)."""
from __future__ import annotations

from dataclasses import dataclass

from broker.core.engine.errors import ValidationError

RECOGNITION = ("deferred", "at_placement")
VAT_TREATMENTS = ("retained_from_premium", "none")
SETTLEMENT_BASES = ("quarterly_account", "per_placement_statement")


@dataclass(frozen=True)
class PolicyOptions:
    """Company-level accounting policy. Defaults follow the current app:
    commission and admin fee are deferred and released over the policy
    period, and VAT on commission is retained out of the premium remitted."""
    commission_recognition: str = "deferred"
    admin_fee_recognition: str = "deferred"
    vat_treatment: str = "retained_from_premium"
    currency_precision: int = 2
    rounding: str = "half_up"
    require_full_allocation: bool = True
    reinsurance_settlement_basis: str = "quarterly_account"
    release_method: str = "daily"

    def __post_init__(self):
        if self.commission_recognition not in RECOGNITION:
            raise ValidationError("commission_recognition must be deferred or at_placement")
        if self.admin_fee_recognition not in RECOGNITION:
            raise ValidationError("admin_fee_recognition must be deferred or at_placement")
        if self.reinsurance_settlement_basis not in SETTLEMENT_BASES:
            raise ValidationError(f"reinsurance_settlement_basis must be one of {SETTLEMENT_BASES}")
        if self.release_method not in ("daily", "equal_months"):
            raise ValidationError("release_method must be daily or equal_months")
        if self.vat_treatment not in VAT_TREATMENTS:
            raise ValidationError(f"vat_treatment must be one of {VAT_TREATMENTS}")
