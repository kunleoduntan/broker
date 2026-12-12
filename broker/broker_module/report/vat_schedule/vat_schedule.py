from velora.reporting import Column, ReportBuilder
from broker.broker_module.report.premium_register.premium_register import register_rows
from broker.velora_binding.registers import vat_schedule


def execute(filters):
    report = ReportBuilder("VAT Schedule", columns=[
        Column("month", "Month"), Column("vat_commission", "VAT on Commission", "Currency"),
        Column("vat_admin_fee", "VAT on Admin Fee", "Currency"), Column("total_output_vat", "Total Output VAT", "Currency")])
    for r in vat_schedule(register_rows(filters)):
        report.row(r)
    return report.build()
