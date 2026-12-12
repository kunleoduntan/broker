from velora import get_list
from velora.reporting import Column, ReportBuilder
from broker.velora_binding import service as SV

KEYS = ("source", "class_code", "producer", "lost_reason")


def execute(filters):
    key = filters.get("group_by") if filters.get("group_by") in KEYS else "source"
    opps = get_list("Broker Opportunity", fields=["stage", "expected_premium", "source", "class_code", "producer", "lost_reason"], limit=100000)
    rows = SV.win_loss(opps, key)
    rb = ReportBuilder("Win and Loss Analysis", columns=[Column("group", key.replace("_", " ").title()), Column("won", "Won", "Int", total="sum"), Column("lost", "Lost", "Int", total="sum"),
                                                        Column("win_rate", "Win Rate (%)", "Float"), Column("won_premium", "Premium Won", "Currency", total="sum"),
                                                        Column("lost_premium", "Premium Lost", "Currency", total="sum")])
    for r in rows:
        rb.row(r)
    won, lost = sum(r["won"] for r in rows), sum(r["lost"] for r in rows)
    return rb.build(summary=[{"label": "Won", "value": won, "fieldtype": "Int"}, {"label": "Lost", "value": lost, "fieldtype": "Int"},
                             {"label": "Win rate (%)", "value": round(100 * won / (won + lost), 1) if won + lost else 0, "fieldtype": "Float"}],
                    notes=["Only decided opportunities count. Open ones are in the Pipeline Summary."])
