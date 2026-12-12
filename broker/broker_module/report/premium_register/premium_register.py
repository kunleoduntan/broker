from velora import get_list, throw
from velora.reporting import Column, ReportBuilder
from broker.velora_binding.registers import premium_register

FIELDS = ["name", "posting_date", "class_code", "gross_premium", "commission_total", "tax_on_commission", "admin_fee_total", "tax_on_admin_fee", "levy_total"]


def register_rows(filters):
    start, end = filters.get("from_date"), filters.get("to_date")
    if not start or not end or start > end:
        throw("Enter a From Date that is not after the To Date.")
    window = [["docstatus", "=", 1], ["posting_date", ">=", start], ["posting_date", "<=", end]]
    dns = get_list("Debit Note", filters=window, fields=FIELDS, limit=100000)
    rps = get_list("Return Premium", filters=window, fields=["name", "posting_date", "debit_note", "return_gross", "commission_returned", "tax_returned"], limit=100000)
    names = {r["debit_note"] for r in rps} - {n["name"] for n in dns}
    classes = {n["name"]: n["class_code"] for n in dns}
    if names:
        classes.update({r["name"]: r["class_code"] for r in get_list("Debit Note", filters=[["name", "in", list(names)]], fields=["name", "class_code"], limit=100000)})
    return premium_register(dns, rps, classes)


def execute(filters):
    report = ReportBuilder("Premium Register", columns=[
        Column("month", "Month"), Column("class_code", "Class"), Column("gross", "Gross Premium", "Currency"),
        Column("returned", "Returned", "Currency"), Column("net_premium_written", "Net Premium Written", "Currency"),
        Column("commission", "Commission", "Currency"), Column("vat_commission", "VAT on Commission", "Currency"),
        Column("admin_fee", "Admin Fee", "Currency"), Column("vat_admin_fee", "VAT on Admin Fee", "Currency"),
        Column("levies", "Levies", "Currency")])
    for r in register_rows(filters):
        report.row(r)
    return report.build()
