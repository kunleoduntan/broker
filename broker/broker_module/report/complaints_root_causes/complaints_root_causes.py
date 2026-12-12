from datetime import date

from velora import get_list
from velora.reporting import Column, ReportBuilder
from broker.broker_module.doctype.broker_complaint.broker_complaint import clock_days
from broker.velora_binding import service as SV


def execute(filters):
    conds = []
    if filters.get("from_date"):
        conds.append(["received_on", ">=", filters["from_date"]])
    if filters.get("to_date"):
        conds.append(["received_on", "<=", filters["to_date"]])
    rows = get_list("Broker Complaint", filters=conds, fields=["category", "status", "received_on", "acknowledged_on", "resolved_on", "complainant_satisfied", "compensation"], limit=100000)
    ack_days, resolve_days = clock_days()
    groups = {}
    for r in rows:
        g = groups.setdefault(r["category"] or "Not recorded", {"category": r["category"] or "Not recorded", "count": 0, "settled": 0, "in_time": 0, "satisfied": 0, "asked": 0, "compensation": 0})
        g["count"] += 1
        c = SV.complaint_clock(r["received_on"], r["acknowledged_on"], r["resolved_on"], r["status"], date.today(), ack_days, resolve_days)
        if r["status"] in SV.COMPLAINT_CLOSED:
            g["settled"] += 1
            g["in_time"] += 1 if c["met_target"] else 0
            if r["complainant_satisfied"] in ("Yes", "No"):
                g["asked"] += 1
                g["satisfied"] += 1 if r["complainant_satisfied"] == "Yes" else 0
        g["compensation"] += float(r["compensation"] or 0)
    rb = ReportBuilder("Complaints Root Causes", columns=[Column("category", "Category"), Column("count", "Complaints", "Int", total="sum"), Column("settled", "Settled", "Int", total="sum"),
                                                         Column("in_time", "Settled in Time", "Int", total="sum"), Column("satisfied", "Complainant Satisfied", "Int", total="sum"),
                                                         Column("asked", "Asked", "Int", total="sum"), Column("compensation", "Compensation Paid", "Currency", total="sum")])
    for g in sorted(groups.values(), key=lambda x: -x["count"]):
        rb.row(g)
    return rb.build(summary=[{"label": "Complaints", "value": len(rows), "fieldtype": "Int"}], notes=["Open the Complaints Register to read the root cause recorded on each complaint."])
