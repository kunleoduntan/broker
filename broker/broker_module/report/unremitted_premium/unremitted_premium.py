from datetime import date

from velora.reporting import Column, ReportBuilder

from broker.velora_binding import insight_data as ID, insights as I
from broker.velora_binding.report_support import as_date, drill, summary_item


def execute(filters):
    as_of = as_date(filters.get("as_of"), date.today())
    (summary, open_items), _ = ID.remittance(as_of, filters.get("currency") or None)
    names = {n: p["party_name"] for n, p in ID.parties().items()}
    if filters.get("insurer"):
        summary = [s for s in summary if s["insurer"] == filters["insurer"]]
        open_items = [o for o in open_items if o["key"][0] == filters["insurer"]]
    report = ReportBuilder("Unremitted Premium", columns=[
        Column("insurer", "Insurer"), Column("insurer_name", "Name"), Column("currency", "Currency"), Column("collected", "Collected For Insurer", "Currency"),
        Column("remitted", "Paid To Insurer", "Currency"), Column("unremitted", "Still Held", "Currency"), Column("overdue", "Overdue", "Currency"),
        Column("oldest_deadline", "Oldest Deadline", "Date"), Column("days_late", "Days Late", "Int", total="none"), Column("status", "Status"),
        Column("exposure", "Penalty Exposure (minimum)", "Currency")])
    by_insurer = {}
    for o in open_items:
        by_insurer.setdefault(o["key"], []).append(o)
    for s in summary:
        row = {"insurer": s["insurer"], "insurer_name": names.get(s["insurer"], ""), **{k: s[k] for k in ("currency", "collected", "remitted", "unremitted", "overdue", "oldest_deadline", "days_late", "status")}}
        late = [o for o in by_insurer.get((s["insurer"], s["currency"]), []) if o["status"] == "Overdue"]
        row["exposure"] = sum((I.late_penalty_floor(o["commission"]) for o in late), 0) if late else 0
        report.row(row, indent=0, links=drill(row, insurer="Insurance Party"))
        if filters.get("detail"):
            for o in by_insurer.get((s["insurer"], s["currency"]), []):
                report.row({"insurer": o["debit_note"], "insurer_name": f"{o['insured_name']} (receipt {o['receipt']})", "currency": s["currency"], "collected": I.money(o["amount"]),
                            "unremitted": I.money(o["open"]), "overdue": I.money(o["open"]) if o["status"] == "Overdue" else 0, "oldest_deadline": o["deadline"],
                            "days_late": o["days_late"], "status": o["status"], "exposure": I.late_penalty_floor(o["commission"]) if o["status"] == "Overdue" else 0},
                           indent=1, links={"insurer": {"doctype": "Debit Note", "name": o["debit_note"]}})
    heads = []
    for cur in sorted({s["currency"] for s in summary}):
        rows = [s for s in summary if s["currency"] == cur]
        heads += [summary_item(f"Still held for insurers ({cur})", sum(r["unremitted"] for r in rows)), summary_item(f"Overdue ({cur})", sum(r["overdue"] for r in rows))]
    return report.build(summary=heads, notes=[
        "Premium is treated as paid to the insurer from the day you receive it (NIIRA 2025 s.60). It must reach the insurer within the days set in Broker Settings after the later of receipt, cover start and due date (s.61).",
        "The insurer's share of each receipt is taken from the Credit Notes of its Debit Note. Payments are the supplier payments recorded in the ERP for the insurer, applied to the oldest deadline first. Return premiums are not netted.",
        "Penalty exposure is the least the regulator can impose per late item: N500,000 or twice the commission earned on it, whichever is higher. It is a warning, not a finding. Interest is not computed."])
