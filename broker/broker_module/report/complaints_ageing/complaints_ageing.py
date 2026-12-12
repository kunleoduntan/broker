from datetime import date

from velora import get_list
from velora.reporting import Column, ReportBuilder
from broker.broker_module.doctype.broker_complaint.broker_complaint import clock_days
from broker.velora_binding import service as SV


def execute(filters):
    conds = [[k, "=", filters[k]] for k in ("assigned_to", "category") if filters.get(k)]
    rows = get_list("Broker Complaint", filters=conds, fields=["status", "severity", "received_on", "acknowledged_on", "resolved_on"], limit=100000)
    ack_days, resolve_days = clock_days()
    table = SV.complaint_ageing(rows, date.today(), ack_days, resolve_days)
    rb = ReportBuilder("Complaints Ageing", columns=[Column("bucket", "Open For"), Column("Low", "Low", "Int", total="sum"), Column("Medium", "Medium", "Int", total="sum"),
                                                    Column("High", "High", "Int", total="sum"), Column("total", "Total", "Int", total="sum"), Column("late", "Past Resolve Date", "Int", total="sum")])
    for r in table:
        rb.row(r)
    return rb.build(summary=[{"label": "Open complaints", "value": sum(r["total"] for r in table), "fieldtype": "Int"}, {"label": "Past resolve date", "value": sum(r["late"] for r in table), "fieldtype": "Int"}])
