"""Cover period: start date, number of days, end date. Give any two and the third follows.

Cover runs from the start date to the end date with both days counted, so a one-year policy
starting on 1 January for 365 days ends on 31 December. This is the same counting the
pro-rata return of premium uses, so a day on the policy is a day on the return.

Pure: dates and numbers in, dates and numbers out.
"""
from __future__ import annotations

from datetime import date, timedelta


def _date(v):
    if v in (None, ""):
        return None
    return v if isinstance(v, date) else date.fromisoformat(str(v)[:10])


def end_date_for(start, days: int) -> date:
    """The last day of cover that begins on `start` and lasts `days` days."""
    return _date(start) + timedelta(days=int(days) - 1)


def days_between(start, end) -> int:
    """Days of cover from start to end, both counted."""
    return (_date(end) - _date(start)).days + 1


def resolve_period(start, end, days):
    """Return (start, end, days) with whichever of end or days was left blank worked out.

    Raises ValueError when the three disagree or the period is not at least one day.
    """
    start, end = _date(start), _date(end)
    days = int(days) if days not in (None, "") else 0
    if not start:
        raise ValueError("Enter the start date.")
    if days and not end:
        end = end_date_for(start, days)
    elif end and not days:
        days = days_between(start, end)
    elif not end and not days:
        raise ValueError("Enter the number of days or the end date.")
    elif days_between(start, end) != days:
        raise ValueError(f"{days} days from {start:%d %b %Y} ends on {end_date_for(start, days):%d %b %Y}, not {end:%d %b %Y}. Change the days or the end date.")
    if days < 1:
        raise ValueError("The cover must last at least one day, and end on or after it starts.")
    return start, end, days


def apply_period(doc, start_field: str, end_field: str, days_field: str = "tenure_days") -> None:
    """Fill the days or end date on a document, raising ValueError with a plain message if they disagree."""
    start, end, days = resolve_period(doc.get(start_field), doc.get(end_field), doc.get(days_field))
    doc.set(start_field, start)
    doc.set(end_field, end)
    doc.set(days_field, days)
