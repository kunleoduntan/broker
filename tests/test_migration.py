import json
from decimal import Decimal
import pytest
from broker.migration import old_app as M

CFG = {"opening_date": "2026-01-01", "customer_group": "Insureds", "supplier_group": "Insurers", "accounts":
       {"customer_control": "1100", "supplier_control": "2100"}, "insurer_groups": ["Insurers"], "co_broker_groups": ["Co-Brokers"],
       "account_map": {"Debtors": "1100", "Creditors": "2100", "Equity": "3100"}}

def test_codes():
    assert M.class_code("Motor Vehicle (Private)") == "motor_vehicle_private"
    assert M.code("AXA Mansard", "S-") == "S-AXA-MANSARD"
    assert M.business_type("Group Life") == "Life" and M.business_type("Fire") == "General"

def test_convert_roundtrip(tmp_path):
    src, dst = tmp_path / "in", tmp_path / "out"; src.mkdir()
    (src / "customers.json").write_text(json.dumps([{"name": "Acme Ltd", "customer_name": "Acme Ltd", "tax_id": "T1"}]))
    (src / "suppliers.json").write_text(json.dumps([{"name": "AXA", "supplier_name": "AXA", "supplier_group": "Insurers"},
                                                    {"name": "Landlord", "supplier_name": "Landlord", "supplier_group": "Services"},
                                                    {"name": "BRK", "supplier_name": "BRK", "supplier_group": "Co-Brokers"}]))
    (src / "insurance_classes.json").write_text(json.dumps([{"class_name": "Group Life", "commission_rate": 9}]))
    (src / "reinsurers.json").write_text(json.dumps([{"reinsurer_code": "MUN", "reinsurer_name": "Munich Re", "am_best_rating": "A+", "is_naicom_approved": 1}]))
    (src / "cedants.json").write_text(json.dumps([{"cedant_code": "ARM", "cedant_name": "ARM Life", "license_number": "L1"}]))
    (src / "balances.json").write_text(json.dumps([
        {"party_type": "Customer", "party": "Acme Ltd", "account": "Debtors", "debit": "500", "credit": "0"},
        {"party_type": "Supplier", "party": "AXA", "account": "Creditors", "debit": "0", "credit": "400"},
        {"account": "Equity", "debit": "0", "credit": "100"}]))
    counts = M.convert(src, dst, CFG)
    assert counts["2_supplier.json"] == 3          # AXA, BRK, Munich Re; the landlord is an ordinary supplier and is skipped
    assert counts["1_customer.json"] == 2          # Acme and the cedant
    parties = json.loads((dst / "4_insurance_party.json").read_text())
    kinds = {p["party_name"]: p for p in parties}
    assert kinds["AXA"]["is_insurer"] == 1 and kinds["BRK"]["is_co_broker"] == 1 and kinds["Munich Re"]["is_reinsurer"] == 1
    assert kinds["ARM Life"]["is_cedant"] == 1 and "Landlord" not in kinds
    obe = json.loads((dst / "5_opening_balance_entry.json").read_text())[0]
    assert obe["lines"][0]["party"] == "C-ACME-LTD" and len(obe["lines"]) == 3

def test_unmapped_account_and_imbalance_refused():
    with pytest.raises(ValueError):
        M.opening_balance_entry([{"account": "Unknown", "debit": "1", "credit": "0"}], "2026-01-01", CFG["account_map"], "R")
    with pytest.raises(ValueError):
        M.opening_balance_entry([{"account": "Debtors", "debit": "5", "credit": "0"}], "2026-01-01", CFG["account_map"], "R")
    with pytest.raises(ValueError):
        M.opening_balance_entry([{"account": "Debtors", "debit": "5", "credit": "5"}], "2026-01-01", CFG["account_map"], "R")
