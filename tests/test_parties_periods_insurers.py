"""Pure rules behind: cover days, one insurer on the form, party sync, entry labels."""
from datetime import date
from decimal import Decimal
from types import SimpleNamespace as NS

import pytest

from broker.engine.legs import Leg, Posting
from broker.engine.premium import PartyRef
from broker.velora_binding import documents as D, parties as PT, periods as PE, policies as PO, releases as RL


# --- cover days --------------------------------------------------------------------------------

def test_days_give_the_end_date_counting_both_days():
    assert PE.end_date_for(date(2026, 1, 1), 365) == date(2026, 12, 31)
    assert PE.end_date_for("2026-03-01", 1) == date(2026, 3, 1)


def test_end_date_gives_the_days_and_all_three_must_agree():
    assert PE.resolve_period("2026-01-01", "2026-12-31", None) == (date(2026, 1, 1), date(2026, 12, 31), 365)
    assert PE.resolve_period(date(2026, 1, 1), None, 30)[1] == date(2026, 1, 30)
    assert PE.resolve_period(date(2026, 1, 1), date(2026, 1, 30), 30)[2] == 30
    with pytest.raises(ValueError, match="Change the days or the end date"):
        PE.resolve_period(date(2026, 1, 1), date(2026, 2, 1), 30)


def test_a_period_needs_a_start_and_some_length():
    for args in ((None, date(2026, 1, 1), 5), (date(2026, 1, 1), None, None), (date(2026, 2, 1), date(2026, 1, 1), None)):
        with pytest.raises(ValueError):
            PE.resolve_period(*args)


# --- one insurer on the form -------------------------------------------------------------------

class Doc:
    """A stand-in for a Debit Note or Policy with the same get, set and append the real one has."""
    def __init__(self, **kw):
        self.insurer = self.commission_rate = None
        self.is_co_insured = 0
        self.insurers = []
        for k, v in kw.items():
            setattr(self, k, v)
        self.insurers = [NS(**r) for r in self.insurers]

    def append(self, table, row):
        getattr(self, table).append(NS(**row))


def test_one_insurer_on_the_form_becomes_the_single_row_at_full_share():
    d = Doc(insurer="AXA", commission_rate=12.5)
    PO.resolve_insurers(d)
    assert [(r.insurer, r.proportion, r.commission_rate) for r in d.insurers] == [("AXA", 100, 12.5)]
    d = Doc(insurer="AXA")
    PO.resolve_insurers(d, with_lead=True)
    assert d.insurers[0].is_lead == 1


def test_older_documents_that_only_filled_the_table_still_work():
    one = Doc(insurers=[{"insurer": "AXA", "proportion": 100, "commission_rate": 10}])
    PO.resolve_insurers(one)
    assert one.insurer == "AXA" and not one.is_co_insured and one.commission_rate == 10
    many = Doc(insurers=[{"insurer": "AXA", "proportion": 30, "commission_rate": 10}, {"insurer": "LEAD", "proportion": 70, "commission_rate": 10}])
    PO.resolve_insurers(many)
    assert many.is_co_insured and many.insurer == "LEAD"          # the body shows the larger share


def test_co_insurance_needs_a_panel_and_a_single_risk_needs_an_insurer():
    with pytest.raises(ValueError, match="at least two insurers"):
        PO.resolve_insurers(Doc(is_co_insured=1, insurers=[{"insurer": "AXA", "proportion": 100, "commission_rate": 10}]))
    with pytest.raises(ValueError, match="Choose the insurer"):
        PO.resolve_insurers(Doc())


def test_a_flagged_lead_is_what_the_body_shows():
    d = Doc(is_co_insured=1, insurers=[{"insurer": "A", "proportion": 70, "commission_rate": 5, "is_lead": 0}, {"insurer": "B", "proportion": 30, "commission_rate": 5, "is_lead": 1}])
    PO.resolve_insurers(d, with_lead=True)
    assert d.insurer == "B"


# --- parties ------------------------------------------------------------------------------------

def test_roles_say_which_erp_record_is_needed():
    assert PT.sides_needed({"is_insured": 1}) == {"customer"}
    assert PT.sides_needed({"is_insurer": 1, "is_cedant": 1}) == {"customer", "supplier"}
    assert PT.sides_needed({}) == set()


def test_only_real_differences_are_copied_across():
    party = {"party_name": "Prime Plc", "tax_id": "T1", "email": "", "phone": None, "disabled": 0}
    erp = {"supplier_name": "Prime Plc", "tax_registration_number": "T0", "email": None, "phone": "", "disabled": 0}
    assert PT.differences(erp, PT.erp_values(party, "supplier")) == {"tax_registration_number": "T1"}
    assert PT.differences(erp, {"disabled": 1}) == {"disabled": 1}
    back = PT.party_values({"customer_name": "Renamed", "disabled": 1}, "customer")
    assert back["party_name"] == "Renamed" and back["disabled"] == 1


def test_erp_codes_are_readable_and_never_clash():
    assert PT.code_from("Acme Insurance Plc") == "ACME-INSURANCE-PLC"
    used = {"ACME", "ACME-2"}
    assert PT.code_from("Acme", lambda c: c in used) == "ACME-3"


# --- entries on the form -----------------------------------------------------------------------

def _posting():
    pi = PartyRef("customer", "ACME")
    return Posting("Debit Note", "DN-1", date(2026, 1, 1), "NGN", [
        Leg("receivable_control", "Dr", Decimal("100"), pi, "premium due"),
        Leg("premium_clearing", "Cr", Decimal("80"), PartyRef("supplier", "AXA")),
        Leg("commission_deferred", "Cr", Decimal("10")),
        Leg("levy_expense:NAICOM", "Dr", Decimal("1")),
        Leg("levy_payable:NAICOM", "Cr", Decimal("1")),
        Leg("output_tax_commission", "Cr", Decimal("10")),
    ])


def test_entry_rows_name_each_line_like_the_old_accounting_table():
    rows = D.entry_rows(_posting(), {"receivable_control": "1100 Receivables"})
    assert [r["entry_type"] for r in rows] == ["Gross Premium", "Net Premium (due to insurer)", "Deferred Commission", "NAICOM Levy Expense", "NAICOM Levy Liability", "VAT on Commission"]
    assert rows[0]["effect"] == "Debit" and rows[0]["account"] == "1100 Receivables" and rows[0]["party"] == "ACME"
    assert rows[1]["account"] == ""                               # an unmapped role is shown blank, not hidden


def test_release_schedule_has_one_row_per_date_with_commission_and_admin_fee():
    plans = [{"from_role": "commission_deferred", "to_role": "commission_income", "lines": [{"release_date": date(2026, 2, 1), "amount": Decimal("5")}, {"release_date": date(2026, 3, 1), "amount": Decimal("5")}]},
             {"from_role": "admin_fee_deferred", "to_role": "admin_fee_income", "lines": [{"release_date": date(2026, 2, 1), "amount": Decimal("1")}]}]
    assert RL.schedule_rows(plans) == [{"release_date": date(2026, 2, 1), "commission": 5.0, "admin_fee": 1.0}, {"release_date": date(2026, 3, 1), "commission": 5.0, "admin_fee": 0}]


def test_a_draft_policy_may_wait_for_its_insurer():
    d = Doc()
    PO.resolve_insurers(d, with_lead=True, required=False)
    assert d.insurers == [] and d.insurer is None
