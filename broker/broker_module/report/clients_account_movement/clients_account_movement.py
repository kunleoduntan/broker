from datetime import date
from decimal import Decimal

from velora.reporting import Column, ReportBuilder

from broker.broker_module.doctype.debit_note.debit_note import _settings
from broker.velora_binding import insight_data as ID, insights as I
from broker.velora_binding.report_support import as_date, month_key, months_between


def execute(filters):
    start, end = as_date(filters.get("from_date")), as_date(filters.get("to_date"), date.today())
    cur_filter = filters.get("currency") or None
    days = int(_settings().remittance_days or 30)
    items = [i for i in ID.collected_for_insurers(end, days) if not cur_filter or i["key"][1] == cur_filter]
    pays = [p for p in ID.payment_rows(None, end) if not cur_filter or p["currency"] == cur_filter]
    receipts = [r for r in ID.receipts(None, end) if not cur_filter or r["currency"] == cur_filter]
    currencies = sorted({i["key"][1] for i in items} | {p["currency"] for p in pays} | {r["currency"] for r in receipts})
    report = ReportBuilder("Clients Account Movement", columns=[
        Column("month", "Month"), Column("currency", "Currency"), Column("opening", "Held For Insurers, Opening", "Currency", total="none"), Column("received", "Received From Insureds", "Currency"),
        Column("for_insurers", "Of Which Belongs To Insurers", "Currency"), Column("remitted", "Paid To Insurers", "Currency"), Column("closing", "Held For Insurers, Closing", "Currency", total="none")])
    for cur in currencies:
        held = sum((i["amount"] for i in items if i["key"][1] == cur and i["received_on"] < start), Decimal(0)) - sum((p["amount"] for p in pays if p["currency"] == cur and p["date"] < start), Decimal(0))
        for m in months_between(start, end):
            key = month_key(m)
            rec = sum((Decimal(str(r["amount"])) for r in receipts if r["currency"] == cur and month_key(r["posting_date"]) == key and r["posting_date"] >= start), Decimal(0))
            share = sum((i["amount"] for i in items if i["key"][1] == cur and month_key(i["received_on"]) == key and i["received_on"] >= start), Decimal(0))
            paid = sum((p["amount"] for p in pays if p["currency"] == cur and month_key(p["date"]) == key and p["date"] >= start), Decimal(0))
            report.row({"month": key, "currency": cur, "opening": I.money(held), "received": I.money(rec), "for_insurers": I.money(share), "remitted": I.money(paid), "closing": I.money(held + share - paid)})
            held = held + share - paid
    return report.build(notes=[
        "A broker keeps a clients' account at all times, and all premium, claims and recoveries for clients, insurers and reinsurers go through it (NIIRA 2025 s.47). This report shows the premium side: what came in, what belongs to insurers and what has gone out to them.",
        "The part that belongs to insurers is worked out from the Credit Notes on the Debit Notes each receipt paid. The rest of a receipt is the broker's own commission and fees. Claims money and bank balances are not in this report: agree the closing figure with the bank statement of the clients' account.",
        "A negative closing figure means more was paid to an insurer than has been collected for it (an advance)."])
