"""Quote comparison and placement rules. Pure functions over plain values."""
from __future__ import annotations

from datetime import date, timedelta
from typing import Dict, Iterable, List, Mapping

from .policies import _date

LIVE = ("Quoted", "Accepted")


def validate_quotes(quotes: Iterable[Mapping]) -> None:
    seen = set()
    for q in quotes:
        who = q["insurer"]
        if who in seen:
            raise ValueError(f"{who} appears twice. Keep one line per insurer and update it.")
        seen.add(who)
        status = q.get("status")
        if status in LIVE:
            if not float(q.get("premium") or 0) > 0:
                raise ValueError(f"{who}: enter the quoted premium.")
            if q.get("commission_rate") is None or float(q["commission_rate"]) < 0:
                raise ValueError(f"{who}: enter the commission rate.")
            if q.get("quoted_on") and q.get("requested_on") and _date(q["quoted_on"]) < _date(q["requested_on"]):
                raise ValueError(f"{who}: the quote cannot be dated before it was requested.")
            if q.get("valid_until") and q.get("quoted_on") and _date(q["valid_until"]) < _date(q["quoted_on"]):
                raise ValueError(f"{who}: the quote expires before it was given.")
        if status == "Declined" and not q.get("decline_reason"):
            raise ValueError(f"{who}: say why the insurer declined.")
        if status == "Accepted" and not float(q.get("share_pct") or 0) > 0:
            raise ValueError(f"{who}: enter the share the insurer will take.")


def rank_quotes(quotes: Iterable[Mapping]) -> Dict[str, int]:
    """1 = lowest premium among the quotes still live. Equal premiums share a rank."""
    live = sorted((q for q in quotes if q.get("status") in LIVE), key=lambda q: float(q["premium"]))
    ranks, last, rank = {}, None, 0
    for i, q in enumerate(live, 1):
        if float(q["premium"]) != last:
            rank, last = i, float(q["premium"])
        ranks[q["insurer"]] = rank
    return ranks


def comparison_notes(quotes: Iterable[Mapping], today=None) -> List[str]:
    """Plain facts for the person choosing. Price and commission are shown side by side; neither is recommended over the other."""
    today = _date(today) or date.today()
    quotes = list(quotes)
    live = [q for q in quotes if q.get("status") in LIVE]
    notes: List[str] = []
    if live:
        low = min(live, key=lambda q: float(q["premium"]))
        high = max(live, key=lambda q: float(q["premium"]))
        notes.append(f"Lowest premium: {low['insurer']} at {float(low['premium']):,.2f}.")
        if float(high["premium"]) > float(low["premium"]):
            spread = (float(high["premium"]) - float(low["premium"])) / float(low["premium"]) * 100
            notes.append(f"Premiums differ by {spread:.1f}% from lowest to highest.")
        top = max(live, key=lambda q: float(q["commission_rate"] or 0))
        notes.append(f"Highest commission: {top['insurer']} at {float(top['commission_rate'] or 0):g}%. Choose on cover and price for the client, not on commission.")
        excesses = {float(q.get("excess") or 0) for q in live}
        if len(excesses) > 1:
            notes.append("Excess differs between quotes, so premiums are not like for like.")
        for q in live:
            if q.get("valid_until") and 0 <= (_date(q["valid_until"]) - today).days <= 7:
                notes.append(f"{q['insurer']}'s quote expires on {_date(q['valid_until']).isoformat()}.")
            if q.get("valid_until") and _date(q["valid_until"]) < today:
                notes.append(f"{q['insurer']}'s quote has expired.")
    waiting = [q["insurer"] for q in quotes if q.get("status") == "Requested"]
    if waiting:
        notes.append("Still waiting for: " + ", ".join(waiting) + ".")
    declined = [q["insurer"] for q in quotes if q.get("status") == "Declined"]
    if declined:
        notes.append("Declined: " + ", ".join(declined) + ".")
    return notes


def check_placement(quotes: Iterable[Mapping], today=None) -> List[Dict[str, object]]:
    """The accepted quotes, once they are fit to place: shares add up to 100% and none has expired."""
    today = _date(today) or date.today()
    acc = [q for q in quotes if q.get("status") == "Accepted"]
    if not acc:
        raise ValueError("Accept at least one quote before placing the risk.")
    total = sum(float(q["share_pct"]) for q in acc)
    if abs(total - 100.0) > 0.0001:
        raise ValueError(f"Accepted shares add up to {total:g}%, they must add up to 100%.")
    for q in acc:
        if q.get("valid_until") and _date(q["valid_until"]) < today:
            raise ValueError(f"{q['insurer']}'s quote expired on {_date(q['valid_until']).isoformat()}. Ask for a fresh quote.")
    return acc


def placement_terms(accepted: Iterable[Mapping]) -> Dict[str, object]:
    """Gross premium and each insurer's share of it. An insurer's premium is its quote (for 100%) times its share."""
    accepted = list(accepted)
    parts = [(q, float(q["premium"]) * float(q["share_pct"]) / 100.0) for q in accepted]
    gross = sum(p for _, p in parts)
    insurers = [{"insurer": q["insurer"], "proportion": round(p / gross * 100.0, 6), "commission_rate": float(q["commission_rate"])} for q, p in parts]
    drift = 100.0 - sum(i["proportion"] for i in insurers)
    insurers[0]["proportion"] = round(insurers[0]["proportion"] + drift, 6)       # keep the total at exactly 100
    return {"gross_premium": round(gross, 2), "insurers": insurers}


def slip_text(insured: str, class_name: str, start, end, currency: str, sum_insured: float, accepted: Iterable[Mapping], gross: float) -> str:
    lines = [f"PLACEMENT SLIP", f"Insured: {insured}", f"Class: {class_name}", f"Period: {_date(start).isoformat()} to {_date(end).isoformat()}",
             f"Sum insured: {currency} {float(sum_insured or 0):,.2f}", f"Premium (100%): {currency} {gross:,.2f}", "Insurers:"]
    for q in accepted:
        lines.append(f"  {q['insurer']}: {float(q['share_pct']):g}%  commission {float(q['commission_rate']):g}%  ref {q.get('quote_ref') or '-'}")
    return "\n".join(lines)
