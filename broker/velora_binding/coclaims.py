"""Co-insurance on the Policy and the Claim: the lead insurer, and each insurer's share of a claim."""
from __future__ import annotations

from decimal import Decimal
from typing import Dict, List

from velora import get_list, new_doc

from broker.engine import PanelMember, check_panel, claim_lines, rollup, ValidationError
from broker.velora_binding.documents import _d


def ensure_lead(rows) -> None:
    """Make sure a policy's insurer rows name one lead. A sole insurer leads; older policies with none flagged get the largest share."""
    rows = list(rows or [])
    if not rows:
        return
    flagged = [r for r in rows if int(getattr(r, "is_lead", 0) or 0)]
    if len(rows) == 1:
        rows[0].is_lead = 1
    elif not flagged:
        best = max(rows, key=lambda r: float(r.proportion or 0))
        best.is_lead = 1
    elif len(flagged) > 1:
        raise ValueError("Only one insurer can be the lead. Untick the others.")


def panel_of(rows) -> List[PanelMember]:
    return [PanelMember(r.insurer, _d(r.proportion, "share"), bool(int(getattr(r, "is_lead", 0) or 0))) for r in rows or []]


def check_policy_panel(policy) -> None:
    """Shares total 100 and exactly one lead; raised as ValueError for the controller to show."""
    if not policy.insurers:
        return
    ensure_lead(policy.insurers)
    try:
        check_panel(panel_of(policy.insurers))
    except ValidationError as exc:
        raise ValueError(str(exc).capitalize() + ".")


def settled_by_insurer(claim_name: str, exclude: str = "") -> Dict[str, Decimal]:
    out: Dict[str, Decimal] = {}
    if not claim_name:
        return out
    for r in get_list("Claim Settlement Note", filters={"claim": claim_name, "docstatus": 1}, fields=["name", "insurer", "amount"], limit=100000,
                      ignore_permissions=True):
        if r["name"] != exclude:
            out[r["insurer"]] = out.get(r["insurer"], Decimal(0)) + _d(r["amount"], "amount")
    return out


def _panel_for_claim(claim, policy, settled) -> List[PanelMember]:
    """The policy's panel, except for a claim brought from the old system or already paid to one insurer: that stays a single-insurer claim."""
    if (claim.get("legacy_ref") or (not claim.is_new() and not claim.get("insurer_shares") and settled)) and claim.get("insurer"):
        return [PanelMember(claim.insurer, Decimal(100), True)]
    rows = policy.insurers or []
    ensure_lead(rows)
    return panel_of(rows)


def sync_claim(claim, policy, exclude_note: str = "") -> List:
    """Rebuild the share-of-risk table from the policy's panel and the settlements paid, and roll the totals up to the Claim."""
    existing = {r.insurer: r for r in claim.get("insurer_shares") or []}
    settled = settled_by_insurer(claim.name, exclude_note) if not claim.is_new() else {}
    panel = _panel_for_claim(claim, policy, settled)
    if claim.get("legacy_ref") and not settled and claim.get("insurer") and float(claim.settled_amount or 0):
        settled = {claim.insurer: _d(claim.settled_amount, "settled")}
    manual = {i: _d(r.assessed_amount, "assessed") for i, r in existing.items() if int(getattr(r, "own_assessment", 0) or 0) and i in {m.insurer for m in panel}}
    repudiated = [i for i, r in existing.items() if int(getattr(r, "repudiated", 0) or 0)]
    if claim.status == "Repudiated" and not existing:
        repudiated = [m.insurer for m in panel]
    lines = claim_lines(_d(claim.claimed_amount, "claimed"), _d(claim.assessed_amount, "assessed"), panel, settled, manual, repudiated)
    claim.insurer_shares = []
    for l in lines:
        old = existing.get(l.insurer)
        claim.append("insurer_shares", {
            "insurer": l.insurer, "share_pct": float(l.share_pct), "is_lead": int(l.is_lead),
            "insurer_claim_no": (old.insurer_claim_no if old else None) or (claim.get("insurer_claim_no") if l.is_lead else None),
            "claimed_share": float(l.claimed), "own_assessment": int(l.manual), "assessed_amount": float(l.assessed), "repudiated": int(l.repudiated),
            "settled_amount": float(l.settled), "outstanding": float(l.outstanding), "share_status": l.status})
    r = rollup(lines)
    lead = next((l.insurer for l in lines if l.is_lead), None)
    if lead:
        claim.insurer = lead
    claim.settled_amount = float(r.settled)
    claim.outstanding_amount = float(r.outstanding)
    return lines


def line_for(claim, insurer: str, exclude_note: str = ""):
    """The insurer's current position on the claim, from the table and the payments made, leaving out the note being edited."""
    from broker.engine import claim_lines as _cl
    rows = claim.get("insurer_shares") or []
    if not rows:
        return None
    panel = [PanelMember(r.insurer, _d(r.share_pct, "share"), bool(int(getattr(r, "is_lead", 0) or 0))) for r in rows]
    manual = {r.insurer: _d(r.assessed_amount, "assessed") for r in rows if int(getattr(r, "own_assessment", 0) or 0)}
    rep = [r.insurer for r in rows if int(getattr(r, "repudiated", 0) or 0)]
    lines = _cl(_d(claim.claimed_amount, "claimed"), _d(claim.assessed_amount, "assessed"), panel, settled_by_insurer(claim.name, exclude_note), manual, rep)
    return next((l for l in lines if l.insurer == insurer), None)


def create_settlements(claim, posting_date) -> List[str]:
    """One draft Claim Settlement Note for each insurer that still owes something and has none waiting."""
    made = []
    waiting = {r["insurer"] for r in get_list("Claim Settlement Note", filters={"claim": claim.name, "docstatus": 0}, fields=["insurer"], limit=1000,
                                              ignore_permissions=True)}
    for row in claim.get("insurer_shares") or []:
        if float(row.outstanding or 0) > 0 and row.insurer not in waiting:
            n = new_doc("Claim Settlement Note", claim=claim.name, insurer=row.insurer, amount=float(row.outstanding), posting_date=posting_date)
            n.insert(ignore_permissions=True)
            made.append(n.name)
    return made
