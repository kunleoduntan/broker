from datetime import date, timedelta

from velora import get_list
from velora.reporting import Column, ReportBuilder

from broker.velora_binding.policies import OPEN_STAGES, days_to_expiry


def diary_rows(renewals, policies, today):
    """Join renewals to their policy and order by expiry; a renewal's days-to-expiry is negative once it has expired."""
    rows = []
    for r in renewals:
        p = policies.get(r["policy"], {})
        rows.append({"policy": r["policy"], "insured": p.get("insured", ""), "class_code": p.get("class_code", ""),
                     "due_date": r["due_date"], "days": days_to_expiry(r["due_date"], today), "stage": r["stage"],
                     "assigned_to": r.get("assigned_to") or "", "premium": r.get("expected_premium") or 0})
    rows.sort(key=lambda x: (x["due_date"], x["policy"]))
    return rows


def execute(filters):
    today = date.today()
    start = filters.get("from_date") or today
    end = filters.get("to_date") or today + timedelta(days=90)
    conds = [["due_date", ">=", start], ["due_date", "<=", end]]
    if not filters.get("include_closed"):
        conds.append(["stage", "in", list(OPEN_STAGES)])
    renewals = get_list("Renewal", filters=conds, fields=["policy", "due_date", "stage", "assigned_to", "expected_premium"], limit=100000, ignore_permissions=True)
    names = [r["policy"] for r in renewals]
    policies = {p["name"]: p for p in get_list("Policy", filters=[["name", "in", names]], fields=["name", "insured", "class_code"], limit=100000, ignore_permissions=True)} if names else {}
    report = ReportBuilder("Renewal Diary", columns=[
        Column("policy", "Policy"), Column("insured", "Insured"), Column("class_code", "Class"), Column("due_date", "Expires", "Date"),
        Column("days", "Days Left", "Int"), Column("stage", "Stage"), Column("assigned_to", "Assigned To"), Column("premium", "Expected Premium", "Currency")])
    rows = diary_rows(renewals, policies, today)
    for r in rows:
        report.row(r)
    total = sum(float(r["premium"]) for r in rows)
    return report.build(summary=[{"label": "Renewals", "value": len(rows), "fieldtype": "Int"},
                                 {"label": "Premium at stake", "value": total, "fieldtype": "Currency"}])
