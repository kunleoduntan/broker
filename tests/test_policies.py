from datetime import date
from types import SimpleNamespace as NS
import pytest
from broker.velora_binding import policies as PO
from broker.broker_module.report.renewal_diary.renewal_diary import diary_rows


def test_renewal_term_one_year():
    assert PO.renewal_term(date(2026, 1, 1), date(2026, 12, 31)) == (date(2027, 1, 1), date(2027, 12, 31))
    assert PO.renewal_term(date(2027, 3, 15), date(2028, 3, 14)) == (date(2028, 3, 15), date(2029, 3, 14))


def test_renewal_term_odd_length_keeps_days():
    s, e = PO.renewal_term(date(2026, 1, 1), date(2026, 6, 30))
    assert s == date(2026, 7, 1) and (e - s).days == (date(2026, 6, 30) - date(2026, 1, 1)).days


def test_renewal_window():
    assert PO.needs_renewal(date(2026, 3, 1), date(2026, 1, 1), 90) and not PO.needs_renewal(date(2026, 6, 1), date(2026, 1, 1), 90)
    assert PO.days_to_expiry("2026-01-31", "2026-01-01") == 30


def _policy(**kw):
    base = dict(start_date=date(2026, 1, 1), end_date=date(2026, 12, 31), insurers=[NS(insurer="A", proportion=60), NS(insurer="B", proportion=40)],
                name="P1", renewal_of=None)
    base.update(kw)
    return NS(get=lambda k, d=None: base.get(k, d), **base)


def test_policy_validation():
    PO.validate_policy(_policy())
    with pytest.raises(ValueError):
        PO.validate_policy(_policy(end_date=date(2026, 1, 1)))
    with pytest.raises(ValueError):
        PO.validate_policy(_policy(insurers=[NS(insurer="A", proportion=60), NS(insurer="B", proportion=30)]))
    with pytest.raises(ValueError):
        PO.validate_policy(_policy(insurers=[NS(insurer="A", proportion=50), NS(insurer="A", proportion=50)]))


def _end(**kw):
    base = dict(endorsement_type="Additional Premium", effective_date=date(2026, 3, 1), premium_amount=100, new_end_date=None, new_sum_insured=None, reason="")
    base.update(kw)
    return NS(**base)


def test_endorsement_rules():
    pol = NS(status="Active", start_date=date(2026, 1, 1), end_date=date(2026, 12, 31), debit_note="DN-1")
    PO.validate_endorsement(_end(), pol)
    for bad in (_end(premium_amount=0), _end(effective_date=date(2027, 1, 5)), _end(endorsement_type="Extension of Period", new_end_date=date(2026, 6, 1)),
                _end(endorsement_type="Change of Details")):
        with pytest.raises(ValueError):
            PO.validate_endorsement(bad, pol)
    with pytest.raises(ValueError):
        PO.validate_endorsement(_end(), NS(**{**pol.__dict__, "status": "Draft"}))
    with pytest.raises(ValueError):
        PO.validate_endorsement(_end(endorsement_type="Return Premium"), NS(**{**pol.__dict__, "debit_note": None}))


def test_diary_rows_sorted_and_negative_days():
    rows = diary_rows([{"policy": "B", "due_date": date(2026, 3, 1), "stage": "Upcoming"}, {"policy": "A", "due_date": date(2025, 12, 1), "stage": "Quoted", "expected_premium": 5}],
                      {"A": {"insured": "X", "class_code": "motor"}}, date(2026, 1, 1))
    assert [r["policy"] for r in rows] == ["A", "B"] and rows[0]["days"] < 0 and rows[0]["insured"] == "X"


def test_claim_rules():
    from broker.velora_binding import claims as CL
    pol = NS(start_date=date(2026, 1, 1), end_date=date(2026, 12, 31), status="Active", insurers=[NS(insurer="A")])
    ok = NS(loss_date=date(2026, 5, 1), notified_date=date(2026, 5, 3), insurer="A", status="Notified", repudiation_reason="", assessed_amount=0, documents=[])
    CL.validate_claim(ok, pol)
    for bad in (NS(**{**ok.__dict__, "loss_date": date(2027, 1, 2)}), NS(**{**ok.__dict__, "notified_date": date(2026, 4, 1)}),
                NS(**{**ok.__dict__, "insurer": "Z"}), NS(**{**ok.__dict__, "status": "Repudiated"})):
        with pytest.raises(ValueError):
            CL.validate_claim(bad, pol)
    assert CL.settlement_status(100, 100) == "Settled" and CL.settlement_status(100, 40) == "Part Settled"
    assert CL.ageing_bucket(5) == "0-30" and CL.ageing_bucket(95) == "90+"
    assert "Repair estimate" in CL.default_documents("Motor")


def test_policy_enrichment_rules():
    risk = lambda **kw: NS(**{"item_type": "Vehicle", "description": "Toyota Camry", "reference_no": "LAG-123", "chassis_no": "", "sum_insured": 3000000, **kw})
    p = _policy(risk_items=[risk(), risk(description="Hilux", sum_insured=2000000)], sum_insured=0, payment_terms="Instalments", business_source="Direct")
    PO.validate_policy(p)
    assert p.sum_insured == 5000000                                  # taken from the risk items when left blank
    with pytest.raises(ValueError):
        PO.validate_policy(_policy(risk_items=[risk(reference_no="")]))
    with pytest.raises(ValueError):
        PO.validate_policy(_policy(payment_terms="Credit Arrangement", credit_days=0))
    with pytest.raises(ValueError):
        PO.validate_policy(_policy(business_source="Agent", source_party=None))


def test_claim_enrichment_rules():
    from broker.velora_binding import claims as CL
    pol = NS(start_date=date(2026, 1, 1), end_date=date(2026, 12, 31), status="Active", insurers=[NS(insurer="A")])
    base = dict(loss_date=date(2026, 5, 1), notified_date=date(2026, 5, 3), insurer="A", status="Notified", repudiation_reason="", assessed_amount=0, documents=[],
                cause_of_loss="Theft", police_report_no="", injuries=0, description="")
    with pytest.raises(ValueError):
        CL.validate_claim(NS(**base, get=lambda k, d=None: base.get(k, d)), pol)
    base["police_report_no"] = "PR-1"
    CL.validate_claim(NS(**base, get=lambda k, d=None: base.get(k, d)), pol)
    base.update(injuries=1)
    with pytest.raises(ValueError):
        CL.validate_claim(NS(**base, get=lambda k, d=None: base.get(k, d)), pol)
