"""Co-insurance: one risk shared by several insurers, one claim split across them.

Pure Decimal logic, no database. A policy's insurers form a *panel*: each has a
share of the risk and exactly one is the lead (the insurer that leads
negotiation and the claim). A claim against the policy is split over the same
panel, and each insurer then has its own claimed, assessed, settled and
outstanding figures, because each insurer assesses and pays for itself.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from decimal import Decimal
from typing import Dict, Iterable, List, Optional, Sequence

from .money import ValidationError, allocate, quantize, to_decimal

HUNDRED = Decimal(100)


@dataclass(frozen=True)
class PanelMember:
    insurer: str
    share_pct: Decimal
    is_lead: bool = False


def check_panel(members: Sequence[PanelMember]) -> List[PanelMember]:
    """Validate a panel and return it with the lead set. A sole insurer is the lead by definition."""
    if not members:
        raise ValidationError("a policy needs at least one insurer")
    ids = [m.insurer for m in members]
    if len(set(ids)) != len(ids):
        raise ValidationError("an insurer appears more than once on the panel")
    total = sum((to_decimal(m.share_pct, "share") for m in members), Decimal(0))
    if total != HUNDRED:
        raise ValidationError(f"insurer shares add up to {total}%, they must add up to 100%")
    if any(to_decimal(m.share_pct) <= 0 for m in members):
        raise ValidationError("every insurer needs a share above zero")
    if len(members) == 1:
        return [replace(members[0], is_lead=True)]
    leads = [m for m in members if m.is_lead]
    if len(leads) != 1:
        raise ValidationError("mark exactly one insurer as the lead" if not leads else "only one insurer can be the lead")
    return list(members)


def lead_of(members: Sequence[PanelMember]) -> str:
    return next(m.insurer for m in check_panel(members) if m.is_lead)


def apportion(total, members: Sequence[PanelMember], precision: int = 2) -> Dict[str, Decimal]:
    """Split an amount over the panel by share; the parts add up exactly to the amount."""
    parts = allocate(to_decimal(total, "amount"), [to_decimal(m.share_pct) for m in members], precision)
    return {m.insurer: p for m, p in zip(members, parts)}


STATUSES = ("Not Assessed", "Assessed", "Part Settled", "Settled", "Repudiated")


@dataclass(frozen=True)
class ClaimLine:
    insurer: str
    share_pct: Decimal
    is_lead: bool
    claimed: Decimal
    assessed: Decimal
    settled: Decimal
    repudiated: bool
    manual: bool

    @property
    def outstanding(self) -> Decimal:
        return Decimal(0) if self.repudiated else max(self.assessed - self.settled, Decimal(0))

    @property
    def status(self) -> str:
        if self.repudiated:
            return "Repudiated"
        if self.assessed <= 0:
            return "Not Assessed"
        if self.settled <= 0:
            return "Assessed"
        return "Settled" if self.settled >= self.assessed else "Part Settled"


def claim_lines(claimed_total, assessed_total, members: Sequence[PanelMember], settled: Optional[Dict[str, Decimal]] = None,
                manual: Optional[Dict[str, Decimal]] = None, repudiated: Iterable[str] = (), precision: int = 2) -> List[ClaimLine]:
    """Each insurer's position on a claim.

    ``assessed_total`` is split by share. An insurer in ``manual`` has its own
    assessed figure instead (one insurer allows less than its share); the rest
    keep their share of the claim-level assessment.
    """
    members = check_panel(members)
    settled, manual, repudiated = settled or {}, manual or {}, set(repudiated)
    claimed = apportion(claimed_total, members, precision)
    assessed = apportion(assessed_total, members, precision)
    out = []
    for m in members:
        is_manual = m.insurer in manual
        a = quantize(to_decimal(manual[m.insurer], "assessed"), precision) if is_manual else assessed[m.insurer]
        if a < 0:
            raise ValidationError("an assessed amount cannot be negative")
        s = quantize(to_decimal(settled.get(m.insurer, 0), "settled"), precision)
        rep = m.insurer in repudiated
        out.append(ClaimLine(m.insurer, to_decimal(m.share_pct), m.is_lead, claimed[m.insurer], Decimal(0) if rep else a, s, rep, is_manual))
    return out


@dataclass(frozen=True)
class ClaimRollup:
    claimed: Decimal
    assessed: Decimal
    settled: Decimal
    outstanding: Decimal
    status: Optional[str]  # None when nothing has been assessed yet: keep the claim's own status


def rollup(lines: Sequence[ClaimLine]) -> ClaimRollup:
    live = [l for l in lines if not l.repudiated]
    assessed = sum((l.assessed for l in lines), Decimal(0))
    settled = sum((l.settled for l in lines), Decimal(0))
    outstanding = sum((l.outstanding for l in lines), Decimal(0))
    if lines and not live:
        status = "Repudiated"
    elif assessed <= 0:
        status = None
    elif settled <= 0:
        status = "Assessed"
    elif outstanding <= 0:
        status = "Settled"
    else:
        status = "Part Settled"
    return ClaimRollup(sum((l.claimed for l in lines), Decimal(0)), assessed, settled, outstanding, status)


def settlement_cap(line: ClaimLine) -> Decimal:
    return line.outstanding


def check_settlement(line: Optional[ClaimLine], amount, already_in_note: Decimal = Decimal(0)) -> None:
    """A settlement note must name an insurer on the claim and stay within what that insurer still owes."""
    if line is None:
        raise ValidationError("this insurer is not on the claim's share of risk")
    if line.repudiated:
        raise ValidationError("this insurer has repudiated its share of the claim")
    amount = to_decimal(amount, "amount")
    if amount <= 0:
        raise ValidationError("enter the amount to settle")
    room = line.outstanding + to_decimal(already_in_note)
    if amount > room:
        raise ValidationError(f"this insurer owes {room} on the claim, the settlement is {amount}")


def settlement_plan(lines: Sequence[ClaimLine]) -> Dict[str, Decimal]:
    """One settlement per insurer, for what each still owes."""
    return {l.insurer: l.outstanding for l in lines if l.outstanding > 0}
