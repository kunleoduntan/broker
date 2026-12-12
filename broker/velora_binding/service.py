"""Sales pipeline, complaints and follow-up: the rules, with no database.

Everything here takes plain values so it can be tested alone. The DocTypes call it from validate, and the reports call it to classify rows,
so the form and the report can never disagree about when something is overdue.
"""
from __future__ import annotations

from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Dict, Iterable, List, Optional

CENT = Decimal("0.01")

STAGES = ["Lead", "Contacted", "Needs Analysed", "Quoting", "Proposal Sent", "Negotiation", "Won", "Lost"]
OPEN_STAGES = STAGES[:6]
DEFAULT_PROBABILITY = {"Lead": 10, "Contacted": 20, "Needs Analysed": 35, "Quoting": 50, "Proposal Sent": 65, "Negotiation": 80, "Won": 100, "Lost": 0}

COMPLAINT_OPEN = ("Open", "Acknowledged", "Investigating", "Escalated")
COMPLAINT_CLOSED = ("Resolved", "Closed")
DEFAULT_ACK_DAYS = 2
DEFAULT_RESOLVE_DAYS = 10


def money(value) -> Decimal:
    return Decimal(str(value or 0)).quantize(CENT, rounding=ROUND_HALF_UP)


def _day(value) -> Optional[date]:
    if value is None or value == "":
        return None
    return value if isinstance(value, date) else date.fromisoformat(str(value)[:10])


# ------------------------------------------------------------------ pipeline
def probability_for(stage: str, entered: Optional[float]) -> float:
    """The probability to use: a value the person typed stays, otherwise the stage's usual one. Won is always 100 and Lost always 0."""
    if stage == "Won":
        return 100.0
    if stage == "Lost":
        return 0.0
    if entered is None or entered == "":
        return float(DEFAULT_PROBABILITY[stage])
    return float(entered)


def pipeline_amounts(premium, commission_rate, probability) -> Dict[str, Decimal]:
    gross = money(premium)
    commission = (gross * Decimal(str(commission_rate or 0)) / 100).quantize(CENT, rounding=ROUND_HALF_UP)
    weight = Decimal(str(probability or 0)) / 100
    return {"expected_commission": commission, "weighted_premium": (gross * weight).quantize(CENT, rounding=ROUND_HALF_UP),
            "weighted_commission": (commission * weight).quantize(CENT, rounding=ROUND_HALF_UP)}


def check_opportunity(o: dict) -> List[str]:
    """Problems with an opportunity, as plain sentences."""
    out = []
    if o.get("stage") not in STAGES:
        out.append("Choose a stage.")
        return out
    if not (o.get("prospect") or (o.get("prospect_name") or "").strip()):
        out.append("Name the prospect, or pick the party if they are already on file.")
    p = o.get("probability")
    if p not in (None, "") and not 0 <= float(p) <= 100:
        out.append("The probability must be between 0 and 100.")
    if o.get("expected_premium") not in (None, "") and money(o["expected_premium"]) < 0:
        out.append("The expected premium cannot be negative.")
    rate = o.get("expected_commission_rate")
    if rate not in (None, "") and not 0 <= float(rate) <= 100:
        out.append("The commission rate must be between 0 and 100.")
    if o["stage"] == "Lost" and not (o.get("lost_reason") or "").strip():
        out.append("Say why the business was lost; the win and loss report depends on it.")
    if o["stage"] == "Won" and not (o.get("won_on")):
        out.append("Give the date the business was won.")
    if o["stage"] in OPEN_STAGES and not o.get("next_step_date") and o["stage"] in ("Quoting", "Proposal Sent", "Negotiation"):
        out.append("Set a next step date so this opportunity is not forgotten.")
    d_created, d_close = _day(o.get("opened_on")), _day(o.get("expected_close"))
    if d_created and d_close and d_close < d_created:
        out.append("The expected close date is before the opportunity was opened.")
    return out


def pipeline_summary(opps: Iterable[dict]) -> List[dict]:
    """One row per stage in order: count, expected premium, weighted premium, expected and weighted commission."""
    rows = {s: {"stage": s, "count": 0, "premium": Decimal(0), "weighted": Decimal(0), "commission": Decimal(0), "weighted_commission": Decimal(0)} for s in STAGES}
    for o in opps:
        r = rows.get(o.get("stage"))
        if not r:
            continue
        a = pipeline_amounts(o.get("expected_premium"), o.get("expected_commission_rate"), probability_for(o["stage"], o.get("probability")))
        r["count"] += 1
        r["premium"] += money(o.get("expected_premium"))
        r["weighted"] += a["weighted_premium"]
        r["commission"] += a["expected_commission"]
        r["weighted_commission"] += a["weighted_commission"]
    return [rows[s] for s in STAGES if rows[s]["count"] or s in OPEN_STAGES]


def win_loss(opps: Iterable[dict], key: str = "source") -> List[dict]:
    """Won and lost counts and premium by `key`, with the win rate of decided opportunities (open ones are not counted)."""
    grouped: Dict[str, dict] = {}
    for o in opps:
        if o.get("stage") not in ("Won", "Lost"):
            continue
        if key == "lost_reason" and o["stage"] != "Lost":
            continue                                   # a reason for losing says nothing about business that was won
        g = grouped.setdefault(o.get(key) or "Not recorded", {"group": o.get(key) or "Not recorded", "won": 0, "lost": 0, "won_premium": Decimal(0), "lost_premium": Decimal(0)})
        if o["stage"] == "Won":
            g["won"] += 1
            g["won_premium"] += money(o.get("expected_premium"))
        else:
            g["lost"] += 1
            g["lost_premium"] += money(o.get("expected_premium"))
    out = []
    for g in grouped.values():
        decided = g["won"] + g["lost"]
        g["win_rate"] = round(100 * g["won"] / decided, 1) if decided else None
        out.append(g)
    return sorted(out, key=lambda r: (-r["won"] - r["lost"], r["group"]))


def stale_opportunities(opps: Iterable[dict], today: date, quiet_days: int = 14) -> List[dict]:
    """Open opportunities whose next step is overdue, or that have no next step and have not been touched for `quiet_days`."""
    out = []
    for o in opps:
        if o.get("stage") not in OPEN_STAGES:
            continue
        nxt = _day(o.get("next_step_date"))
        touched = _day(o.get("modified")) or _day(o.get("opened_on"))
        if nxt and nxt < today:
            out.append({**o, "issue": f"Next step was due {nxt.isoformat()}", "days": (today - nxt).days})
        elif not nxt and touched and (today - touched).days >= quiet_days:
            out.append({**o, "issue": f"Untouched for {(today - touched).days} days", "days": (today - touched).days})
    return sorted(out, key=lambda r: -r["days"])


# ------------------------------------------------------------------ complaints
def complaint_clock(received_on, acknowledged_on, resolved_on, status: str, today: date, ack_days: int = DEFAULT_ACK_DAYS, resolve_days: int = DEFAULT_RESOLVE_DAYS) -> dict:
    """The service clock for a complaint: when it had to be acknowledged and resolved, and whether it is late. Days count on the calendar."""
    rec, ack, res = _day(received_on), _day(acknowledged_on), _day(resolved_on)
    if rec is None:
        return {"acknowledge_due": None, "resolve_due": None, "days_open": None, "ack_overdue": False, "resolve_overdue": False, "met_target": None}
    ack_due, res_due = rec + timedelta(days=ack_days), rec + timedelta(days=resolve_days)
    done = status in COMPLAINT_CLOSED
    end = res if done and res else today
    ack_overdue = (ack is None and not done and today > ack_due) or (ack is not None and ack > ack_due)
    resolve_overdue = (not done and today > res_due) or (done and res is not None and res > res_due)
    return {"acknowledge_due": ack_due, "resolve_due": res_due, "days_open": max((end - rec).days, 0), "ack_overdue": bool(ack_overdue),
            "resolve_overdue": bool(resolve_overdue), "met_target": (not resolve_overdue) if done else None}


def check_complaint(c: dict) -> List[str]:
    out = []
    rec, ack, res = _day(c.get("received_on")), _day(c.get("acknowledged_on")), _day(c.get("resolved_on"))
    if rec is None:
        return ["Give the date the complaint was received."]
    if ack and ack < rec:
        out.append("The complaint cannot be acknowledged before it was received.")
    if res and res < rec:
        out.append("The complaint cannot be resolved before it was received.")
    if ack and res and res < ack:
        out.append("The complaint cannot be resolved before it was acknowledged.")
    status = c.get("status")
    if status in ("Acknowledged", "Investigating", "Escalated", "Resolved", "Closed") and not ack:
        out.append("Record the date the complaint was acknowledged.")
    if status in COMPLAINT_CLOSED:
        if not (c.get("resolution") or "").strip():
            out.append("Describe how the complaint was resolved.")
        if not res:
            out.append("Give the date it was resolved.")
        if not (c.get("root_cause") or "").strip():
            out.append("Record the root cause; it is how the firm learns from complaints.")
    if status == "Closed" and c.get("complainant_satisfied") in (None, "", "Not Asked"):
        out.append("Ask the complainant whether they are satisfied and record the answer before closing.")
    if c.get("escalated_to_regulator") and not (c.get("regulator_reference") or "").strip():
        out.append("Record the regulator's reference for a complaint that has gone to the regulator.")
    if status == "Escalated" and not (c.get("assigned_to") or "").strip():
        out.append("An escalated complaint needs a named owner.")
    return out


def ageing_bucket(days: Optional[int]) -> str:
    if days is None:
        return "Unknown"
    for limit, name in ((7, "0-7 days"), (14, "8-14 days"), (30, "15-30 days"), (60, "31-60 days")):
        if days <= limit:
            return name
    return "Over 60 days"


BUCKETS = ["0-7 days", "8-14 days", "15-30 days", "31-60 days", "Over 60 days"]


def complaint_ageing(complaints: Iterable[dict], today: date, ack_days: int = DEFAULT_ACK_DAYS, resolve_days: int = DEFAULT_RESOLVE_DAYS) -> List[dict]:
    """Open complaints by age and severity, and how many are past their resolve date."""
    table = {b: {"bucket": b, "Low": 0, "Medium": 0, "High": 0, "total": 0, "late": 0} for b in BUCKETS}
    for c in complaints:
        if c.get("status") not in COMPLAINT_OPEN:
            continue
        clock = complaint_clock(c.get("received_on"), c.get("acknowledged_on"), c.get("resolved_on"), c["status"], today, ack_days, resolve_days)
        if clock["days_open"] is None:
            continue
        row = table[ageing_bucket(clock["days_open"])]
        row[c.get("severity") if c.get("severity") in ("Low", "Medium", "High") else "Medium"] += 1
        row["total"] += 1
        row["late"] += 1 if clock["resolve_overdue"] else 0
    return [table[b] for b in BUCKETS]


# ------------------------------------------------------------------ follow-up
def followup_state(status: str, due_date, today: date) -> str:
    if status == "Done":
        return "Done"
    if status == "Cancelled":
        return "Cancelled"
    due = _day(due_date)
    if due is None:
        return "No date"
    if due < today:
        return "Overdue"
    if due == today:
        return "Due today"
    return "Upcoming"


def check_followup(f: dict) -> List[str]:
    out = []
    if not (f.get("subject") or "").strip():
        out.append("Say what needs doing.")
    if not f.get("due_date"):
        out.append("Give a due date.")
    if f.get("status") == "Done" and not f.get("completed_on"):
        out.append("Give the date it was completed.")
    if bool(f.get("related_to")) != bool((f.get("related_name") or "").strip()):
        out.append("Name the record this relates to, or leave both blank.")
    return out
