import glob, json, pathlib, sys
import pytest
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from broker.core.binding import posting as P
from broker.core.engine.money import allocate, to_decimal
from broker.core.engine.errors import ValidationError
from broker.core.rulepacks.nigeria import nigeria_rules
from datetime import date

ROOT = pathlib.Path(__file__).resolve().parents[1] / "broker"
CORE = ROOT / "core"

def test_readiness():
    assert P.readiness({}, ["a", "b"])["missing_roles"] == ["a", "b"]
    assert P.readiness({"a": "1", "b": "2"}, ["a", "b"])["ready"]

def test_account_for_refuses_unmapped():
    with pytest.raises(ValidationError):
        P.account_for("x", {})

def test_idempotency_key_stable():
    assert P.idempotency_key("broker", "Debit Note", "DN-1") == "broker-debit-note:DN-1:original"

def test_core_has_no_broker_policy_and_no_platform_imports():
    import re
    for f in CORE.rglob("*.py"):
        assert not re.search(r"^\s*(from|import) broker(?!\.core)", f.read_text(), re.M), f      # the shared engine never reaches into broker policy

def test_nigeria_rules_resolve():
    r = nigeria_rules()
    assert r.tax_rule("NG", date(2026, 1, 1)).rate == 7.5 or str(r.tax_rule("NG", date(2026, 1, 1)).rate) == "7.5"

def test_master_definitions():
    names = set()
    for p in ROOT.glob("insurance_module/doctype/*/*.json"):
        d = json.loads(p.read_text()); names.add(d["name"])
        assert d["module"] == "Insurance Core" and d["fields"]
    assert names == {"Insurance Class", "Insurance Party", "Party Contact", "Party Address", "Party Identification", "Party Bank Account",
                     "Party Beneficial Owner", "KYC Check", "KYC Review"}


def test_kyc_engine():
    from datetime import date
    from broker.core.engine import kyc as K
    today = date(2026, 6, 1)
    company = {"party_type": "Company", "email": "a@b.c", "registration_no": "RC1", "tax_id": "T1", "addresses": [{"x": 1}], "source_of_funds": "Trading",
               "identifications": [{"verified": True, "expiry_date": date(2027, 1, 1)}], "beneficial_owners": [{"n": "A"}]}
    assert K.missing_evidence(company, today) == []
    assert K.risk_rating(company, today=today)["rating"] == "Low"
    # expired ID counts as no ID; missing owners and TIN are listed
    weak = {**company, "identifications": [{"verified": True, "expiry_date": date(2026, 1, 1)}], "beneficial_owners": [], "tax_id": ""}
    gaps = K.missing_evidence(weak, today)
    assert len(gaps) == 3 and K.risk_rating(weak, today=today)["rating"] == "Medium"
    # PEP and sanctions are always High
    assert K.risk_rating({**company, "is_pep": 1})["rating"] == "High"
    assert K.risk_rating(company, [{"check_type": "Sanctions", "result": "Match"}])["rating"] == "High"
    assert K.risk_rating({**company, "nationality": "ir"}, [], ["IR"])["score"] == 2
    # decisions
    assert K.decide("Approved", company, [], today) == "Approved"
    import pytest
    with pytest.raises(ValueError):
        K.decide("Approved", weak, [], today)
    assert K.decide("Approved with Conditions", weak, [], today) == "Approved with Conditions"
    with pytest.raises(ValueError):
        K.decide("Approved with Conditions", company, [{"check_type": "Sanctions", "result": "Match"}], today)
    assert K.decide("Rejected", weak, [], today) == "Rejected"
    # individuals need a birth date, not company numbers
    person = {"party_type": "Individual", "phone": "1", "addresses": [1], "identifications": [{"verified": True}], "date_of_birth": date(1990, 1, 1)}
    assert K.missing_evidence(person, today) == []


def test_review_dates_and_expiry():
    from datetime import date
    from broker.core.engine import kyc as K
    assert K.review_due("High", date(2026, 1, 31)) == date(2027, 1, 31)
    assert K.review_due("Low", date(2024, 2, 29)) == date(2027, 2, 28)
    ids = [{"id_type": "Passport", "expiry_date": date(2026, 7, 1)}, {"id_type": "National ID", "expiry_date": date(2030, 1, 1)}, {"id_type": "Other"}]
    out = K.expiring(ids, date(2026, 6, 1), 60)
    assert [i["id_type"] for i in out] == ["Passport"] and out[0]["days_left"] == 30
    assert K.ready_to_deal("Pending", "Block") and K.ready_to_deal("Approved", "Block") is None and K.ready_to_deal("Pending", "Off") is None
