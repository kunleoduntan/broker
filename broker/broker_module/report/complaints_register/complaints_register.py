from datetime import date

from velora import get_list
from velora.reporting import Column, ReportBuilder
from broker.broker_module.doctype.broker_complaint.broker_complaint import clock_days
from broker.velora_binding import service as SV


def execute(filters):
    conds = []
    if filters.get("status"):
        conds.append(["status", "=", filters["status"]])
    if filters.get("from_date"):
        conds.append(["received_on", ">=", filters["from_date"]])
    if filters.get("to_date"):
        conds.append(["received_on", "<=", filters["to_date"]])
    rows = get_list("Broker Complaint", filters=conds, fields=["name", "subject", "complainant", "category", "severity", "status", "assigned_to", "received_on", "acknowledged_on", "resolved_on"],
                    order_by="received_on desc", limit=100000)
    ack_days, resolve_days = clock_days()
    rb = ReportBuilder("Complaints Register", columns=[Column("name", "Complaint", "Link"), Column("subject", "Subject"), Column("complainant", "Complainant"), Column("category", "Category"),
                                                      Column("severity", "Severity"), Column("status", "Status"), Column("assigned_to", "Handled By"), Column("received_on", "Received", "Date"),
                                                      Column("resolve_due", "Resolve By", "Date"), Column("days_open", "Days", "Int"), Column("clock", "Clock")])
    late = 0
    for r in rows:
        c = SV.complaint_clock(r["received_on"], r["acknowledged_on"], r["resolved_on"], r["status"], date.today(), ack_days, resolve_days)
        text = "Past resolve date" if c["resolve_overdue"] else ("Acknowledgement late" if c["ack_overdue"] else ("Met" if c["met_target"] else "On time"))
        late += 1 if c["resolve_overdue"] else 0
        rb.row({**r, "resolve_due": c["resolve_due"], "days_open": c["days_open"], "clock": text}, links={"name": {"doctype": "Broker Complaint", "name": r["name"]}})
    return rb.build(summary=[{"label": "Complaints", "value": len(rows), "fieldtype": "Int"}, {"label": "Past their resolve date", "value": late, "fieldtype": "Int"}],
                    notes=[f"Targets: acknowledge within {ack_days} days and resolve within {resolve_days} days of receipt (Broker Settings). They are the firm's own service targets."])
