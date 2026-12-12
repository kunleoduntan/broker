"""Broker app declarations for Velora."""
app_title = "Broker"
app_description = "Insurance and reinsurance brokerage: placement, debit and credit notes, commission, claims and reinsurance accounts."
required_apps = ["velora_erp"]
required_velora = ">=1.19.0,<1.21.0"
# setup_readiness_provider: to be wired once the readiness contract is checked on a live site (see broker.setup.readiness)
after_install = "broker.setup.after_install"
after_migrate = "broker.setup.after_migrate"
scheduler_events = {"daily": ["broker.jobs.release_due_commission", "broker.jobs.run_renewal_diary", "broker.jobs.expire_quotes"],
                    "hourly": ["broker.jobs.import_public_requests"]}
doc_events = {
    "Customer": {"on_update": "broker.events.customer_saved"},
    "Supplier": {"on_update": "broker.events.supplier_saved"},
}
api_routes_provider = "broker.api_routes"
workflow_template_provider = "broker.workflow_templates"

from broker.hub import HUBS as _HUBS
app_hubs = _HUBS
from broker.velora_binding.ai import ADVISORS as _ADVISORS
ai_advisors = _ADVISORS


# Long hub groups are split into named sections (rules: hub_sections.json).
from velora.hub_sections import sectionise as _sectionise
app_hubs = _sectionise('broker', app_hubs, __import__("json").loads((__import__("pathlib").Path(__file__).parent / "hub_sections.json").read_text(encoding="utf-8")))

app_roles = __import__('json').loads((__import__('pathlib').Path(__file__).parent / 'roles_catalogue.json').read_text(encoding='utf-8'))
erp_chart_packs = ['chart_packs/chart_pack.json']
print_formats = __import__('json').loads((__import__('pathlib').Path(__file__).parent / 'print_formats.json').read_text(encoding='utf-8'))
