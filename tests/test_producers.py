from datetime import date
from decimal import Decimal
import pytest
from broker.velora_binding import producers as PR
from broker.engine import legs as L
from broker.engine.premium import PartyRef
from broker.engine.roles import required_roles
from broker.engine.rules import PolicyOptions


def ag(name, rate=10, cls=None, start=date(2026, 1, 1), end=None, basis="Broker commission", wht=5, producer="AG1", active=1):
    return {"name": name, "producer": producer, "class_code": cls, "rate": rate, "basis": basis, "withholding_pct": wht, "valid_from": start, "valid_to": end, "active": active}


def test_agreement_validation_and_overlap():
    PR.validate_agreement(ag("A"))
    for bad in (ag("A", rate=120), ag("A", wht=100), ag("A", basis="x"), ag("A", start=date(2026, 5, 1), end=date(2026, 1, 1))):
        with pytest.raises(ValueError):
            PR.validate_agreement(bad)
    with pytest.raises(ValueError, match="overlaps"):
        PR.validate_agreement(ag("B"), [ag("A")])
    PR.validate_agreement(ag("B", start=date(2027, 1, 1)), [ag("A", end=date(2026, 12, 31))])
    PR.validate_agreement(ag("B", cls="motor"), [ag("A")])            # a class agreement does not clash with the general one


def test_resolution_prefers_class_then_latest_and_respects_dates():
    a = [ag("GEN", 5), ag("MOT", 12, cls="motor"), ag("OLD", 9, cls="motor", start=date(2025, 1, 1), end=date(2025, 12, 31)), ag("OFF", 20, active=0)]
    assert PR.resolve_agreement(a, "AG1", "motor", date(2026, 3, 1))["name"] == "MOT"
    assert PR.resolve_agreement(a, "AG1", "fire", date(2026, 3, 1))["name"] == "GEN"
    assert PR.resolve_agreement(a, "AG1", "motor", date(2025, 6, 1))["name"] == "OLD"
    assert PR.resolve_agreement(a, "AG1", "fire", date(2024, 6, 1)) is None and PR.resolve_agreement(a, "OTHER", "fire", date(2026, 3, 1)) is None


def doc(kind, name, policy="P1", d=date(2026, 3, 1), gross=1000000, commission=100000, rate_date=None):
    return {"doctype": kind, "name": name, "policy": policy, "posting_date": d, "rate_date": rate_date, "gross": gross, "commission": commission}


def test_statement_lines_signs_basis_override_and_skips():
    pols = {"P1": {"producer": "AG1", "class_code": "motor"}, "P2": {"producer": "AG1", "class_code": "fire", "producer_rate": 2.5}, "P3": {"producer": "AG2"}, "P4": {"producer": "AG1", "class_code": "fire"}}
    agreements = [ag("MOT", 12, cls="motor")]
    lines, skipped = PR.statement_lines("AG1", [doc("Debit Note", "DN1"), doc("Return Premium", "RP1", gross=200000, commission=20000, d=date(2026, 3, 20), rate_date=date(2026, 3, 1)),
                                               doc("Debit Note", "DN2", policy="P2"), doc("Debit Note", "DN3", policy="P3"), doc("Debit Note", "DN4", policy="P4")], pols, agreements)
    by = {l["document"]: l for l in lines}
    assert by["DN1"]["commission"] == Decimal("12000.00") and by["RP1"]["commission"] == Decimal("-2400.00") and by["DN2"]["commission"] == Decimal("2500.00")
    assert "DN3" not in by and len(skipped) == 1 and "DN4" in skipped[0]
    t = PR.totals(lines, 5)
    assert t["gross"] == Decimal("12100.00") and t["withholding"] == Decimal("605.00") and t["net"] == Decimal("11495.00")
    g, _ = PR.statement_lines("AG1", [doc("Debit Note", "D", gross=1000000, commission=100000)], {"P1": {"producer": "AG1", "class_code": "x"}}, [ag("G", 1.5, basis="Gross premium")])
    assert g[0]["commission"] == Decimal("15000.00")


def test_ready_to_submit():
    assert PR.ready_to_submit(0, 0) and PR.ready_to_submit(-5, -5) and PR.ready_to_submit(100, 0) and PR.ready_to_submit(100, 95) == []


def test_posting_balances_and_roles():
    p = L.producer_statement_posting("PS-1", date(2026, 3, 31), "NGN", PartyRef("supplier", "SUP1"), Decimal("12100"), Decimal("605"))
    assert p.total("Dr") == p.total("Cr") == Decimal("12100")
    assert {l.role for l in p.legs} == {L.PRODUCER_EXPENSE, L.PAYABLE, L.WITHHOLDING_PAYABLE}
    assert {l.role for l in L.producer_statement_posting("PS-2", date(2026, 3, 31), "NGN", PartyRef("supplier", "S"), Decimal("100"), Decimal("0")).legs} == {L.PRODUCER_EXPENSE, L.PAYABLE}
    for bad in (Decimal("0"), Decimal("-1")):
        with pytest.raises(Exception):
            L.producer_statement_posting("X", date(2026, 3, 31), "NGN", PartyRef("supplier", "S"), bad, Decimal("0"))
    with pytest.raises(Exception):
        L.producer_statement_posting("X", date(2026, 3, 31), "NGN", PartyRef("customer", "S"), Decimal("100"), Decimal("0"))
    from broker.engine.rules import RuleSet
    base = set(required_roles(RuleSet(), PolicyOptions()))
    assert {L.PRODUCER_EXPENSE, L.WITHHOLDING_PAYABLE} <= set(required_roles(RuleSet(), PolicyOptions(), uses_producers=True)) and not ({L.PRODUCER_EXPENSE} & base)
