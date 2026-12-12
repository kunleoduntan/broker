from velora.reporting import Column, ReportBuilder

from broker.setup_check import MISSING, OK, WARN, checks


def execute(filters):
    items = checks()
    if (filters or {}).get("show") == "Problems only":
        items = [i for i in items if i["status"] != OK]
    report = ReportBuilder("Broker Setup Check", columns=[Column("area", "Area"), Column("check", "Check"), Column("status", "Status"), Column("detail", "Detail"), Column("fix", "What To Do")])
    for i in items:
        report.row(i)
    everything = checks()
    return report.build(summary=[{"label": "Ready", "value": sum(1 for i in everything if i["status"] == OK), "fieldtype": "Int"},
                                 {"label": "Missing", "value": sum(1 for i in everything if i["status"] == MISSING), "fieldtype": "Int"},
                                 {"label": "To check", "value": sum(1 for i in everything if i["status"] == WARN), "fieldtype": "Int"}],
                        notes=["Missing items stop Debit Notes from posting or leave the firm exposed. Items to check are advice."])
