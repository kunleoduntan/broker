"""Know-your-customer rules: what evidence a party needs, how risky it is, when it must be reviewed again.

Pure standard-library code. The numbers (review intervals, weights) are sensible defaults a company can change in its settings;
they are not a statement of any regulator's requirement.
"""
from __future__ import annotations

from datetime import date
from typing import Dict, Iterable, List, Mapping, Optional

RATINGS = ("Low", "Medium", "High")
REVIEW_MONTHS = {"Low": 36, "Medium": 24, "High": 12}
CHECK_TYPES = ("Identity", "Address", "Sanctions", "PEP", "Adverse Media", "Source of Funds", "Beneficial Ownership")
RESULTS = ("Clear", "Match", "Not Done")
OUTCOMES = ("Approved", "Approved with Conditions", "Rejected")
INDIVIDUAL = ("Individual",)


def _d(v) -> Optional[date]:
    if v in (None, ""):
        return None
    return v if isinstance(v, date) else date.fromisoformat(str(v)[:10])


def add_months(d: date, months: int) -> date:
    y, m = divmod(d.month - 1 + months, 12)
    year, month = d.year + y, m + 1
    for day in (d.day, 30, 29, 28):
        try:
            return date(year, month, day)
        except ValueError:
            continue
    raise ValueError("bad date")


def review_due(rating: str, reviewed_on) -> date:
    return add_months(_d(reviewed_on), REVIEW_MONTHS[rating])


def _valid_ids(party: Mapping, today) -> list:
    return [i for i in party.get("identifications", []) if i.get("verified") and (_d(i.get("expiry_date")) is None or _d(i.get("expiry_date")) >= today)]


def missing_evidence(party: Mapping, today=None) -> List[str]:
    """What is still needed before the party can be approved. ``party`` is a plain dict of facts (see ``facts_from``)."""
    today = _d(today) or date.today()
    gaps: List[str] = []
    is_person = party.get("party_type") in INDIVIDUAL
    if not _valid_ids(party, today):
        gaps.append("A verified identification that has not expired")
    if not party.get("addresses"):
        gaps.append("An address")
    if not (party.get("email") or party.get("phone")):
        gaps.append("An email address or phone number")
    if is_person:
        if not party.get("date_of_birth"):
            gaps.append("Date of birth")
    else:
        if not party.get("registration_no"):
            gaps.append("Registration number")
        if not party.get("tax_id"):
            gaps.append("Tax identification number")
        owners = party.get("beneficial_owners", [])
        if party.get("party_type") == "Company" and not owners:
            gaps.append("Directors or beneficial owners")
    return gaps


def risk_rating(party: Mapping, checks: Iterable[Mapping] = (), high_risk_countries: Iterable[str] = (), today=None) -> Dict[str, object]:
    """Rating from the facts and the latest checks. A PEP, or any confirmed sanctions match, is always High."""
    high = {c.strip().upper() for c in high_risk_countries if c and c.strip()}
    score, reasons = 0, []
    results = {c.get("check_type"): c.get("result") for c in checks}
    if party.get("is_pep") or results.get("PEP") == "Match":
        return {"rating": "High", "score": 99, "reasons": ["Politically exposed person"]}
    if party.get("sanctions_status") in ("Potential Match", "Confirmed Match") or results.get("Sanctions") == "Match":
        return {"rating": "High", "score": 99, "reasons": ["Sanctions screening match"]}
    for field, label in (("nationality", "nationality"), ("country_of_residence", "country of residence")):
        if (party.get(field) or "").upper() in high:
            score += 2
            reasons.append(f"High-risk {label}")
    if results.get("Adverse Media") == "Match":
        score += 2
        reasons.append("Adverse media")
    if party.get("party_type") == "Company" and not party.get("beneficial_owners"):
        score += 1
        reasons.append("Owners not identified")
    if party.get("source_of_funds") in (None, "") and party.get("party_type") != "Government":
        score += 1
        reasons.append("Source of funds not stated")
    if not _valid_ids(party, _d(today) or date.today()):
        score += 1
        reasons.append("No valid identification")
    rating = "High" if score >= 3 else "Medium" if score >= 1 else "Low"
    return {"rating": rating, "score": score, "reasons": reasons}


def decide(outcome: str, party: Mapping, checks: Iterable[Mapping], today=None) -> str:
    """Refuse outcomes the evidence does not support; return the party's KYC status."""
    checks = list(checks)
    if outcome not in OUTCOMES:
        raise ValueError("Choose an outcome.")
    if outcome == "Rejected":
        return "Rejected"
    if party.get("sanctions_status") == "Confirmed Match" or any(c.get("check_type") == "Sanctions" and c.get("result") == "Match" for c in checks):
        raise ValueError("A sanctions match cannot be approved. Reject it or clear the match first.")
    gaps = missing_evidence(party, today)
    if outcome == "Approved" and gaps:
        raise ValueError("Cannot approve yet. Still needed: " + "; ".join(gaps) + ". Use Approved with Conditions if the business must proceed.")
    return outcome


def expiring(identifications: Iterable[Mapping], today=None, within_days: int = 60) -> List[Mapping]:
    today = _d(today) or date.today()
    out = []
    for i in identifications:
        e = _d(i.get("expiry_date"))
        if e is not None and (e - today).days <= within_days:
            out.append({**i, "days_left": (e - today).days})
    return sorted(out, key=lambda r: r["days_left"])


def ready_to_deal(kyc_status: str, mode: str) -> Optional[str]:
    """Message when a party's KYC does not allow dealing, or None. ``mode`` is Off, Warn or Block (Warn only returns the message)."""
    if mode == "Off" or kyc_status in ("Approved", "Approved with Conditions"):
        return None
    return f"KYC is {kyc_status or 'not started'} for this party."
