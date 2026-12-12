from datetime import date
from decimal import Decimal

from velora.reporting import Column, ReportBuilder

from broker.broker_module.doctype.debit_note.debit_note import _settings
from broker.velora_binding import insight_data as ID, insights as I


def execute(filters):
    year, quarter = int(filters.get("year") or date.today().year), int(filters.get("quarter") or (date.today().month - 1) // 3 + 1)
    start, end = I.quarter_range(year, quarter)
    cur = filters.get("currency") or ID.base_currency()
    pmap, labels = ID.parties(), ID.class_labels()
    report = ReportBuilder(f"Quarterly Return Pack {year} Q{quarter}", columns=[
        Column("item", "Item"), Column("detail", "Class / Note"), Column("count", "Debit Notes", "Int"), Column("gross_premium", "Gross Premium", "Currency"), Column("commission", "Commission", "Currency"),
        Column("received", "Received", "Currency"), Column("remitted", "Paid To Insurers", "Currency"), Column("unremitted", "Held At Quarter End", "Currency"), Column("overdue", "Overdue", "Currency")])
    dns = ID.debit_notes(start, end, cur)
    shares = ID.dn_insurers([d["name"] for d in dns])
    prod = {}
    for d in dns:
        for sh in shares.get(d["name"]) or [{"insurer": "(none)", "insurer_name": "(none)", "proportion": 100, "commission_rate": 0}]:
            part = I._d(sh["proportion"]) / 100
            key = (sh["insurer_name"] or sh["insurer"], labels.get(d["class_code"], d["class_name"] or ""))
            row = prod.setdefault(key, {"count": 0, "gross": Decimal(0), "commission": Decimal(0)})
            row["count"] += 1
            row["gross"] += I._d(d["gross_premium"]) * part
            row["commission"] += I._d(d["gross_premium"]) * part * I._d(sh["commission_rate"]) / 100
    report.section("A. Business written in the quarter, by insurer and class")
    for (ins, cls), v in sorted(prod.items()):
        report.row({"item": ins, "detail": cls, "count": v["count"], "gross_premium": I.money(v["gross"]), "commission": I.money(v["commission"])})
    report.subtotal("Total written")
    days = int(_settings().remittance_days or 30)
    items = [i for i in ID.collected_for_insurers(end, days) if i["key"][1] == cur]
    paid_all = {k: v for k, v in ID.payments_to_insurers(None, end).items() if k[1] == cur}
    summary, _open = I.remittance_position(items, paid_all, end)
    paid_q = ID.payments_to_insurers(start, end)
    report.section("B. Premium received for insurers and still unpaid at quarter end")
    for s in summary:
        recv = sum((i["amount"] for i in items if i["key"] == (s["insurer"], cur) and start <= i["received_on"] <= end), Decimal(0))
        report.row({"item": pmap.get(s["insurer"], {}).get("party_name", s["insurer"]), "detail": "", "received": I.money(recv), "remitted": I.money(paid_q.get((s["insurer"], cur), 0)),
                    "unremitted": s["unremitted"], "overdue": s["overdue"]})
    report.subtotal("Total premium position")
    rec_total = sum((Decimal(str(r["amount"])) for r in ID.receipts(start, end, cur)), Decimal(0))
    report.section("C. Clients account")
    held = sum((s["unremitted"] for s in summary), Decimal(0))
    report.row({"item": "Premium received from insureds", "detail": "all receipts in the quarter", "received": I.money(rec_total)})
    report.row({"item": "Held for insurers at quarter end", "detail": "premium received and not yet paid over", "unremitted": held})
    report.subtotal("Clients account")
    return report.build(notes=[f"Figures in {cur} for {start.isoformat()} to {end.isoformat()}, from your own records. This is a working pack for the regulator's quarterly return: copy the figures into the official template, which is not published with this app.",
                               "Premium for insurers is worked out from Credit Notes and the receipts that paid each Debit Note; payments are the ERP's supplier payments to the insurer. Reinsurance and co-broker business are not included."])
