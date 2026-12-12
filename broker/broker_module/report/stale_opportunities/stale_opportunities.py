from datetime import date

from velora import get_list
from velora.reporting import Column, ReportBuilder
from broker.velora_binding import service as SV


def execute(filters):
    quiet = int(filters.get("quiet_days") or 14)
    opps = get_list("Broker Opportunity", fields=["name", "prospect_label", "stage", "owner_user", "expected_premium", "next_step", "next_step_date", "opened_on", "modified"], limit=100000)
    rows = SV.stale_opportunities(opps, date.today(), quiet)
    rb = ReportBuilder("Stale Opportunities", columns=[Column("name", "Opportunity", "Link"), Column("prospect_label", "Prospect"), Column("stage", "Stage"), Column("owner_user", "Owner"),
                                                      Column("expected_premium", "Expected Premium", "Currency", total="sum"), Column("next_step", "Next Step"),
                                                      Column("next_step_date", "Next Step Date", "Date"), Column("issue", "Issue"), Column("days", "Days", "Int")])
    for r in rows:
        rb.row(r, links={"name": {"doctype": "Broker Opportunity", "name": r["name"]}})
    return rb.build(summary=[{"label": "Needing attention", "value": len(rows), "fieldtype": "Int"}])
