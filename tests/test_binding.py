import sys, types
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
import pytest

# Stand-in for the VeloraERP contract (same field names as velora_erp.finance.adapters).
@dataclass(frozen=True)
class PostingLine:
    account: str
    debit: object = Decimal("0")
    credit: object = Decimal("0")
    party_type: str = None
    party: str = None
    line_description: str = ""
    transaction_date: date = None

@dataclass(frozen=True)
class PostingInstruction:
    posting_date: date
    currency: str
    idempotency_key: str
    lines: tuple
    exchange_rate: object = Decimal("1")
    posting_event: str = "Original"
    remarks: str = ""

calls = []
def post_source_document(doc, adapter):
    calls.append(adapter.build_posting(doc)); return "batch"

@pytest.fixture(autouse=True)
def fake_erp(monkeypatch):
    for name in ("velora_erp", "velora_erp.finance", "velora_erp.finance.adapters"):
        monkeypatch.setitem(sys.modules, name, types.ModuleType(name))
    m = sys.modules["velora_erp.finance.adapters"]
    m.PostingLine, m.PostingInstruction, m.post_source_document = PostingLine, PostingInstruction, post_source_document
    calls.clear()

from broker.engine.legs import Leg, Posting
from broker.engine.premium import PartyRef
from broker.engine.money import ValidationError
from broker.engine.rules import PolicyOptions, RuleSet
from broker.velora_binding import posting_sources as ps

ROLES = {"receivable_control": "1100", "premium_clearing": "2100"}

def _posting():
    ins = PartyRef("customer", "CUST-1")
    return Posting("Debit Note", "DN-1", date(2026, 1, 5), "NGN", [
        Leg("receivable_control", "Dr", Decimal("100.00"), ins),
        Leg("premium_clearing", "Cr", Decimal("100.00"))])

def test_instruction_maps_roles_and_parties():
    i = ps.to_instruction(_posting(), ROLES)
    assert i.idempotency_key == "broker-debit-note:DN-1:original"
    a, b = i.lines
    assert (a.account, a.debit, a.party_type, a.party) == ("1100", Decimal("100.00"), "Customer", "CUST-1")
    assert (b.account, b.credit, b.party) == ("2100", Decimal("100.00"), None)
    assert sum(l.debit for l in i.lines) == sum(l.credit for l in i.lines)

def test_unmapped_role_blocks_posting():
    with pytest.raises(ValidationError):
        ps.to_instruction(_posting(), {"receivable_control": "1100"})

def test_control_leg_without_party_refused():
    p = Posting("Debit Note", "DN-2", date(2026, 1, 5), "NGN", [
        Leg("receivable_control", "Dr", Decimal("5")), Leg("premium_clearing", "Cr", Decimal("5"))])
    with pytest.raises(ValidationError):
        ps.to_instruction(p, ROLES)

def test_unbalanced_posting_refused():
    p = _posting(); p.legs.append(Leg("premium_clearing", "Cr", Decimal("1")))
    with pytest.raises(Exception):
        ps.to_instruction(p, ROLES)

def test_adapter_submit_goes_through_erp_contract():
    doc = types.SimpleNamespace(narration="n")
    ad = ps.BrokerPostingAdapter(lambda s: _posting(), lambda: ROLES)
    assert ps.submit_to_ledger(doc, ad) == "batch"
    assert calls[0].remarks == "n"

def test_finance_readiness_lists_missing():
    r = ps.finance_readiness({}, RuleSet(), PolicyOptions(), uses_co_brokers=False, uses_reinsurance=False)
    assert not r["ready"] and "premium_clearing" in r["missing_roles"]
    full = {x: "A" for x in r["missing_roles"]}
    assert ps.finance_readiness(full, RuleSet(), PolicyOptions(), uses_co_brokers=False, uses_reinsurance=False)["ready"]


def test_document_mapping_and_json_valid():
    import json, glob
    from types import SimpleNamespace as NS
    from broker.velora_binding import documents as D
    from broker.rulepacks.nigeria import nigeria_rules, nigeria_options
    doc = NS(name="DN-1", insured="C1", gross_premium="1000000", posting_date=date(2026, 1, 5), jurisdiction="NG",
             class_code="motor", currency="NGN", lead_share_pct=None, admin_fee_rate=0, deduct_admin_fee=0,
             insurers=[NS(insurer="I1", proportion="100", commission_rate="10")], co_brokers=[],
             policy_start=date(2026, 1, 5), policy_end=date(2027, 1, 4))
    result, posting = D.compute_debit_note(doc, nigeria_rules(), nigeria_options())
    posting.validate()
    assert doc.receivable_total >= Decimal("1000000") and doc.commission_total == Decimal("100000.00")
    for p in glob.glob("broker/broker_module/doctype/*/*.json"):
        assert json.load(open(p))["module"] == "Broker"


def test_settings_roundtrip():
    from types import SimpleNamespace as NS
    from broker.velora_binding import documents as D
    s = NS(role_accounts=[NS(role="premium_clearing", account="2100"), NS(role="x", account="")],
           commission_recognition="at_placement", admin_fee_recognition=None, vat_treatment=None,
           reinsurance_settlement_basis="per_placement_statement")
    assert D.role_map_from_settings(s) == {"premium_clearing": "2100"}
    o = D.options_from_settings(s)
    assert o.commission_recognition == "at_placement" and o.reinsurance_settlement_basis == "per_placement_statement"
