from collections import defaultdict
from datetime import date
from decimal import Decimal as D

import pytest

from broker.engine import (
    PolicyOptions, compute_premium, debit_note_posting, credit_note_postings, return_premium_posting,
    ImbalanceError, Leg, Posting, ValidationError,
)
from broker.engine import legs as L
from conftest import single, co_insured, co_brokered, sup, cust, TODAY

START, END = date(2026, 3, 15), date(2027, 3, 14)


def by_role(posting):
    d = defaultdict(lambda: D(0))
    for l in posting.legs:
        d[l.role] += l.amount if l.side == "Cr" else -l.amount   # credit-positive
    return dict(d)


def make(inp, rules, opts):
    r = compute_premium(inp, rules, opts)
    return r, debit_note_posting("DN-1", inp, r, opts, "NGN", START, END)


def test_basic_debit_note_matches_old_journal_rows(ng, opts):
    """Old JE for a 1,000,000 note at 12.5%: Dr gross; Cr deferred commission, VAT, net premium; levy Dr/Cr."""
    r, p = make(single("1000000", "12.5"), ng, opts)
    roles = by_role(p)
    assert roles[L.RECEIVABLE] == D("-1000000.00")
    assert roles[L.COMMISSION_DEFERRED] == D("125000.00")
    assert roles[L.OUTPUT_TAX_COMMISSION] == D("9375.00")
    assert roles[L.PREMIUM_CLEARING] == D("865625.00")
    assert roles[L.levy_expense("NAICOM")] == D("-1250.00")
    assert roles[L.levy_payable("NAICOM")] == D("1250.00")
    assert p.total("Dr") == p.total("Cr") == D("1001250.00")
    assert len(p.deferrals) == 1 and p.deferrals[0].amount == D("125000.00")


def test_co_broker_with_admin_matches_old_net_by_account(ng, opts):
    r, p = make(co_brokered(admin=True), ng, opts)
    roles = by_role(p)
    # old rows netted by account: lead commission, due to brokers net of fee and fee VAT, fee income, fee VAT
    assert roles[L.COMMISSION_DEFERRED] == D("90000.00")
    assert roles[L.DUE_TO_CO_BROKERS] == D("53550.00")  # 37,485.00 + 16,065.00
    assert roles[L.ADMIN_FEE_DEFERRED] == D("6000.00")
    assert roles[L.OUTPUT_TAX_ADMIN_FEE] == D("450.00")
    assert roles[L.OUTPUT_TAX_COMMISSION] == D("11250.00")
    assert [d.amount for d in p.deferrals] == [D("90000.00"), D("6000.00")]
    # each co-broker is its own party leg
    parties = {l.party.id: l.amount for l in p.legs if l.role == L.DUE_TO_CO_BROKERS}
    assert parties == {"BRK-A": D("37485.00"), "BRK-B": D("16065.00")}


def test_at_placement_has_income_roles_and_no_deferrals(ng):
    o = PolicyOptions(commission_recognition="at_placement", admin_fee_recognition="at_placement")
    inp = co_brokered(admin=True)
    r = compute_premium(inp, ng, o)
    p = debit_note_posting("DN-2", inp, r, o, "NGN")   # no period needed
    roles = by_role(p)
    assert L.COMMISSION_DEFERRED not in roles and roles[L.COMMISSION_INCOME] == D("90000.00")
    assert L.ADMIN_FEE_DEFERRED not in roles and roles[L.ADMIN_FEE_INCOME] == D("6000.00")
    assert p.deferrals == []


def test_deferred_needs_a_period(ng, opts):
    inp = single()
    r = compute_premium(inp, ng, opts)
    with pytest.raises(ValidationError):
        debit_note_posting("DN-3", inp, r, opts, "NGN")
    with pytest.raises(ValidationError):
        debit_note_posting("DN-3", inp, r, opts, "NGN", END, START)


@pytest.mark.parametrize("inp_fn", [single, co_insured, lambda: co_brokered(True), lambda: co_brokered(False)])
def test_credit_notes_clear_the_debit_note_exactly(inp_fn, ng, opts):
    """The control check: for every payee, Cr on the Debit Note equals Dr on its Credit Note."""
    inp = inp_fn()
    r, dn = make(inp, ng, opts)
    cns = credit_note_postings("DN-1", r, TODAY, "NGN")
    cleared = defaultdict(lambda: D(0))
    for p in cns.values():
        assert p.total("Dr") == p.total("Cr")
        for l in p.legs:
            if l.side == "Dr":
                cleared[(l.role, l.party.id)] += l.amount
    posted = defaultdict(lambda: D(0))
    for l in dn.legs:
        if l.role in (L.PREMIUM_CLEARING, L.DUE_TO_CO_BROKERS):
            posted[(l.role, l.party.id)] += l.amount
    assert dict(cleared) == dict(posted)
    assert sum(cleared.values()) == sum(i.net_premium for i in r.insurers) + sum(c.net_due for c in r.co_brokers)


def test_one_credit_note_per_payee_with_stable_ids(ng, opts):
    r, _ = make(co_brokered(True), ng, opts)
    cns = credit_note_postings("DN-9", r, TODAY, "NGN")
    assert sorted(cns) == ["AXA", "BRK-A", "BRK-B"]
    assert cns["BRK-A"].source_id == "DN-9/CN/BRK-A"
    assert all(l.party.kind == "supplier" for p in cns.values() for l in p.legs)


def test_same_party_as_insurer_and_co_broker_is_refused(ng, opts):
    inp = co_brokered(True)
    inp.co_brokers[0] = type(inp.co_brokers[0])(sup("AXA"), D(70))
    r = compute_premium(inp, ng, opts)
    with pytest.raises(ValidationError):
        credit_note_postings("DN-1", r, TODAY, "NGN")


def test_unbalanced_posting_is_refused():
    legs = [Leg("a", "Dr", D("10.00")), Leg("b", "Cr", D("9.99"))]
    with pytest.raises(ImbalanceError):
        Posting("X", "1", TODAY, "NGN", legs).validate()
    with pytest.raises(ImbalanceError):
        Posting("X", "1", TODAY, "NGN", []).validate()
    with pytest.raises(ValidationError):
        Leg("a", "Dr", D("0"))
    with pytest.raises(ValidationError):
        Leg("a", "Up", D("1"))


def test_return_premium_mirrors_debit_note_and_recovers_from_payees(ng, opts):
    inp = co_brokered(True)
    refund, recov, res = return_premium_posting("RP-1", inp, D("250000"), date(2026, 9, 1), ng, opts, "NGN")
    roles = by_role(refund)
    # sides are the flip of a Debit Note on 250,000 at the same shares
    assert roles[L.RECEIVABLE] == D("250000.00")
    # 250,000 at 15%: commission 37,500, tax 2,812.50, net premium 209,687.50; lead keeps 60% of commission
    assert roles[L.PREMIUM_CLEARING] == D("-209687.50")
    assert roles[L.OUTPUT_TAX_COMMISSION] == D("-2812.50")
    assert roles[L.COMMISSION_DEFERRED] == D("-22500.00")
    assert refund.total("Dr") == refund.total("Cr")
    assert sorted(recov) == ["AXA", "BRK-A", "BRK-B"]
    for p in recov.values():
        assert [l.side for l in p.legs] == ["Cr", "Dr"]  # flipped credit note: clearing back up, payable down
    assert res.gross_premium == D("250000.00")


def test_return_premium_clawback_none_keeps_commission(ng, opts):
    refund, recov, res = return_premium_posting("RP-2", single(), D("100000"), date(2026, 9, 1), ng, opts, "NGN",
                                                commission_clawback="none")
    roles = by_role(refund)
    assert set(roles) == {L.RECEIVABLE, L.PREMIUM_CLEARING}
    assert roles[L.PREMIUM_CLEARING] == D("-100000.00")


def test_return_premium_guards(ng, opts):
    inp = single("1000")
    for amt in ("0", "-5", "1000.01"):
        with pytest.raises(ValidationError):
            return_premium_posting("RP", inp, D(amt), TODAY, ng, opts, "NGN")
    with pytest.raises(ValidationError):
        return_premium_posting("RP", inp, D("10"), TODAY, ng, opts, "NGN", commission_clawback="half")


def test_readiness_lists_exactly_the_unmapped_roles(ng, opts):
    from broker.engine.roles import required_roles, missing_roles
    need = required_roles(ng, opts)
    assert "levy_expense:NAICOM" in need and "levy_payable:NAICOM" in need and "commission_deferred" in need
    assert missing_roles({r: "ACC" for r in need}, ng, opts) == []
    partial = {r: "ACC" for r in need if r != "premium_clearing" and r != "output_tax_commission"}
    assert missing_roles(partial, ng, opts) == ["output_tax_commission", "premium_clearing"]
    assert missing_roles({r: "" for r in need}, ng, opts) == need           # blank mapping counts as missing
    o2 = PolicyOptions(commission_recognition="at_placement", admin_fee_recognition="at_placement", vat_treatment="none")
    need2 = required_roles(ng, o2, uses_co_brokers=False, uses_reinsurance=False)
    assert "commission_deferred" not in need2 and "output_tax_commission" not in need2
    assert "due_to_co_brokers" not in need2 and "reinsurance_brokerage_income" not in need2
