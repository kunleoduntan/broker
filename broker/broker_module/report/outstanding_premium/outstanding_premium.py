from datetime import date

from velora import get_list
from velora.reporting import Column, ReportBuilder

from broker.broker_module.doctype.premium_receipt.premium_receipt import due_of
from broker.velora_binding import receipts as R


KEYS = dict(zip(R.BUCKETS, ("not_due", "late_1_30", "late_31_60", "late_61_90", "late_over_90")))


def execute(filters):
    as_of = filters.get("as_of") or date.today()
    if isinstance(as_of, str):
        as_of = date.fromisoformat(as_of[:10])
    find = [["docstatus", "=", 1], ["posting_date", "<=", as_of]]
    if filters.get("insured"):
        find.append(["insured", "=", filters["insured"]])
    notes = get_list("Debit Note", filters=find, fields=["name", "insured_name", "policy", "currency", "posting_date", "due_date", "receivable_total", "amount_received"], limit=100000, ignore_permissions=True)
    items = [{"insured": n["insured_name"], "currency": n["currency"], "outstanding": R.outstanding(n["receivable_total"], n["amount_received"]), "due_date": due_of(n)} for n in notes]
    report = ReportBuilder("Outstanding Premium", columns=[Column("insured", "Insured"), Column("currency", "Currency")] +
                           [Column(KEYS[b], b, "Currency") for b in R.BUCKETS] + [Column("total", "Total Owed", "Currency")])
    for r in R.ageing(items, as_of):
        report.row({"insured": r["insured"], "currency": r["currency"], "total": r["total"],
                    **{KEYS[b]: r[b] for b in R.BUCKETS}})
    return report.build()
