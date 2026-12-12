"""Small helpers shared by the regulatory and management reports."""
from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
from typing import Optional


def as_date(value, default: Optional[date] = None) -> Optional[date]:
    if not value:
        return default
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value)[:10])


def year_start(today: Optional[date] = None) -> date:
    today = today or date.today()
    return date(today.year, 1, 1)


def month_key(d: date) -> str:
    return f"{d.year:04d}-{d.month:02d}"


def months_between(start: date, end: date):
    """First day of every month from start's month to end's month."""
    y, m = start.year, start.month
    while (y, m) <= (end.year, end.month):
        yield date(y, m, 1)
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)


def summary_item(label: str, value, fieldtype: str = "Currency") -> dict:
    return {"label": label, "value": value, "fieldtype": fieldtype}


def link(doctype: str, name: Optional[str]) -> dict:
    return {"doctype": doctype, "name": name} if name else {}


def drill(values: dict, **targets) -> dict:
    """Drill-down links limited to columns that carry a real record name."""
    return {col: {"doctype": dt, "name": values[col]} for col, dt in targets.items() if values.get(col) and values[col] != "(none)"}
