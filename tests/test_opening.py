from datetime import date
from decimal import Decimal
import pytest
from broker.velora_binding import opening as O
from broker.engine import legs as L


def test_parse_pasted_list_various_formats():
    text = "Policy No,Insured,Insurer,Type,Start,Expiry,Original,Unearned\nP-1,Acme,AXA,Commission,01/07/2026,30/06/2027,\"120,000.00\",\"60,000\"\nP-2,Beta,,admin fee,,2027-03-31,,1500.50\n\n"
    lines, problems = O.parse_lines(text)
    assert problems == [] and len(lines) == 2
    assert lines[0]["expiry_date"] == date(2027, 6, 30) and lines[0]["original_amount"] == Decimal("120000.00") and lines[0]["unearned_amount"] == Decimal("60000.00")
    assert lines[1]["kind"] == "Admin fee" and lines[1]["start_date"] is None and lines[1]["unearned_amount"] == Decimal("1500.50")
    tab, _ = O.parse_lines("policy\texpiry\tunearned\nP9\t31/12/2026\t100")
    assert tab[0]["policy_ref"] == "P9" and tab[0]["kind"] == "Commission"


def test_parse_reports_problems_by_row():
    _, p = O.parse_lines("policy,expiry\nP1,2026-12-31")
    assert any("unearned amount" in x for x in p)
    lines, p = O.parse_lines("policy,expiry,unearned,type\nP1,31/13/2026,100,\nP2,2026-12-31,abc,\nP3,2026-12-31,100,bonus\n,2026-12-31,100,")
    assert lines == [] and len(p) == 4 and p[0].startswith("Row 2") and p[3].startswith("Row 5")
    assert O.parse_lines("")[1]


def test_expected_unearned_and_checks():
    cut = date(2026, 12, 31)
    exp = O.expected_unearned(365000, date(2026, 7, 1), date(2027, 6, 30), cut)
    assert exp == Decimal("181000.00")                        # 181 of 365 days left
    assert O.expected_unearned(None, None, None, cut) is None
    good = {"policy_ref": "A", "kind": "Commission", "start_date": date(2026, 7, 1), "expiry_date": date(2027, 6, 30), "original_amount": 365000, "unearned_amount": 181000}
    assert O.check_lines([good], cut) == ([], [])
    errors, notes = O.check_lines([{**good, "unearned_amount": 200000}, {**good, "policy_ref": "B", "unearned_amount": 0}, {**good, "policy_ref": "C", "expiry_date": cut},
                                   {**good, "policy_ref": "D", "unearned_amount": 400000}, good, good], cut)
    text = " ".join(errors)
    assert "enter the unearned" in text and "nothing is left" in text and "more than the original" in text and "listed twice" in text
    assert any("straight-line gives 181,000.00" in n for n in notes)


def test_plan_spreads_exactly_from_day_after_cutover():
    cut = date(2026, 12, 31)
    lines = [{"policy_ref": "A", "kind": "Commission", "expiry_date": date(2027, 3, 31), "unearned_amount": 90000},
             {"policy_ref": "B", "kind": "Commission", "expiry_date": date(2027, 2, 28), "unearned_amount": 59000.5},
             {"policy_ref": "C", "kind": "Admin fee", "expiry_date": date(2027, 1, 31), "unearned_amount": 1000}]
    p = O.plan(lines, cut, "daily")
    assert sum(r["amount"] for r in p["Commission"]) == Decimal("149000.50") and sum(r["amount"] for r in p["Admin fee"]) == Decimal("1000")
    assert p["Commission"][0]["release_date"] == date(2027, 1, 31) and p["Admin fee"][0]["release_date"] == date(2027, 1, 31)
    assert [r["release_date"] for r in p["Commission"]] == [date(2027, 1, 31), date(2027, 2, 28), date(2027, 3, 31)]
    assert O.totals(lines) == {"commission": Decimal("149000.5"), "admin_fee": Decimal("1000")}


def test_opening_posting_balances():
    p = L.opening_commission_posting("OCB-1", date(2026, 12, 31), "NGN", Decimal("149000.50"), Decimal("1000"))
    assert p.total("Dr") == p.total("Cr") == Decimal("150000.50") and {l.role for l in p.legs} == {L.OPENING_EQUITY, L.COMMISSION_DEFERRED, L.ADMIN_FEE_DEFERRED}
    assert {l.role for l in L.opening_commission_posting("X", date(2026, 12, 31), "NGN", Decimal("5"), Decimal("0")).legs} == {L.OPENING_EQUITY, L.COMMISSION_DEFERRED}
    with pytest.raises(Exception):
        L.opening_commission_posting("X", date(2026, 12, 31), "NGN", Decimal("0"), Decimal("0"))
