from velora import get_list
from velora.reporting import Column, ReportBuilder
from broker.velora_binding import service as SV


def execute(filters):
    conds = [[k, "=", filters[k]] for k in ("currency", "owner_user") if filters.get(k)]
    opps = get_list("Broker Opportunity", filters=conds, fields=["stage", "expected_premium", "expected_commission_rate", "probability"], limit=100000)
    rows = SV.pipeline_summary(opps)
    rb = ReportBuilder("Pipeline Summary", columns=[Column("stage", "Stage"), Column("count", "Opportunities", "Int"), Column("premium", "Expected Premium", "Currency", total="sum"),
                                                   Column("weighted", "Weighted Premium", "Currency", total="sum"), Column("commission", "Expected Commission", "Currency", total="sum"),
                                                   Column("weighted_commission", "Weighted Commission", "Currency", total="sum")])
    for r in rows:
        rb.row(r)
    open_rows = [r for r in rows if r["stage"] in SV.OPEN_STAGES]
    return rb.build(summary=[{"label": "Open opportunities", "value": sum(r["count"] for r in open_rows), "fieldtype": "Int"},
                             {"label": "Weighted open premium", "value": sum(r["weighted"] for r in open_rows), "fieldtype": "Currency"},
                             {"label": "Weighted open commission", "value": sum(r["weighted_commission"] for r in open_rows), "fieldtype": "Currency"}],
                    notes=["Amounts are added up as entered. If opportunities are in different currencies, filter by currency before reading the totals."])
