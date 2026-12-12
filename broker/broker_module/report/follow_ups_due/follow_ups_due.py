from datetime import date, timedelta

from velora import get_list
from velora.reporting import Column, ReportBuilder
from broker.velora_binding import service as SV

ORDER = {"Overdue": 0, "Due today": 1, "Upcoming": 2, "No date": 3}


def execute(filters):
    within = int(filters.get("within_days") or 14)
    conds = [["status", "=", "Open"]]
    if filters.get("assigned_to"):
        conds.append(["assigned_to", "=", filters["assigned_to"]])
    rows = get_list("Broker Follow-up", filters=conds, fields=["name", "subject", "priority", "due_date", "assigned_to", "related_to", "related_name", "status"], limit=100000)
    today = date.today()
    out = []
    for r in rows:
        state = SV.followup_state(r["status"], r["due_date"], today)
        if state == "Upcoming" and r["due_date"] > today + timedelta(days=within):
            continue
        out.append({**r, "state": state, "days": (r["due_date"] - today).days if r["due_date"] else None})
    out.sort(key=lambda r: (ORDER.get(r["state"], 9), r["due_date"] or today))
    rb = ReportBuilder("Follow-ups Due", columns=[Column("name", "Follow-up", "Link"), Column("subject", "What"), Column("priority", "Priority"), Column("due_date", "Due", "Date"),
                                                 Column("state", "State"), Column("assigned_to", "Assigned To"), Column("related_to", "Relates To"), Column("related_name", "Record")])
    for r in out:
        rb.row(r, links={"name": {"doctype": "Broker Follow-up", "name": r["name"]}})
    return rb.build(summary=[{"label": "Overdue", "value": sum(1 for r in out if r["state"] == "Overdue"), "fieldtype": "Int"}, {"label": "Due today", "value": sum(1 for r in out if r["state"] == "Due today"), "fieldtype": "Int"},
                             {"label": "Shown", "value": len(out), "fieldtype": "Int"}])
