"""The engine must reproduce the old app's numbers (calculate_all_amounts,
co-insurance row maths and the co-broker admin-fee maths) to within one rounding step."""
from datetime import date
from decimal import Decimal as D

import pytest

from broker.engine import compute_premium, CapExceededError, PolicyOptions, RuleSet, CapRule, ValidationError
from conftest import single, co_insured, co_brokered, sup, cust, TODAY
from broker.engine import InsurerShare, PremiumInput, CoBroker, TaxRule


def old_single(gross, comm_rate, vat=7.5, levy=1.0):
    c = gross * comm_rate / 100
    v = c * vat / 100
    return dict(commission=c, vat=v, levy=c * levy / 100, net=gross - c - v)


def test_single_insurer_matches_old_formula(ng, opts):
    r = compute_premium(single("1000000", "12.5"), ng, opts)
    o = old_single(1_000_000, 12.5)
    assert r.commission == D("125000.00") and float(r.commission) == o["commission"]
    assert r.tax_on_commission == D("9375.00") and float(r.tax_on_commission) == o["vat"]
    assert r.levies[0].amount == D("1250.00") and float(r.levies[0].amount) == o["levy"]
    assert r.net_premium == D("865625.00") and float(r.net_premium) == o["net"]
    assert r.receivable_total == D("1000000.00")


def test_single_insurer_odd_amount_within_one_cent(ng, opts):
    r = compute_premium(single("123456.78", "7.35"), ng, opts)
    o = old_single(123456.78, 7.35)
    for new, old in ((r.commission, o["commission"]), (r.tax_on_commission, o["vat"]), (r.net_premium, o["net"])):
        assert abs(float(new) - old) <= 0.0051


def test_co_insurance_matches_old_row_formula(ng, opts):
    inp = co_insured("2500000")
    r = compute_premium(inp, ng, opts)
    for share, row in zip(inp.insurers, r.insurers):
        sp = 2_500_000 * float(share.proportion) / 100
        comm = sp * float(share.commission_rate) / 100
        vat = comm * 7.5 / 100
        assert float(row.shared_premium) == sp
        assert abs(float(row.commission) - comm) <= 0.0051
        assert abs(float(row.tax) - vat) <= 0.0051
        assert abs(float(row.net_premium) - (sp - comm - vat)) <= 0.0101
    assert r.gross_premium == D("2500000.00")
    # conservation: gross = nets + commission + tax
    assert sum(i.net_premium for i in r.insurers) + r.commission + r.tax_on_commission == r.gross_premium


def test_co_broker_with_admin_fee_matches_old_pool_formula(ng, opts):
    inp = co_brokered(admin=True)
    r = compute_premium(inp, ng, opts)
    gross, rate = 1_000_000.0, 15.0
    comm = gross * rate / 100                       # 150,000
    gross_due_other = comm * 40 / 100               # 60,000 (old: pool)
    admin = gross_due_other * 10 / 100              # 6,000
    admin_vat = admin * 7.5 / 100                   # 450
    due_other = gross_due_other - admin - admin_vat # 53,550
    assert float(r.lead_commission) == comm * 60 / 100
    assert sum(float(c.gross_share) for c in r.co_brokers) == gross_due_other
    assert abs(float(r.admin_fee_total) - admin) <= 0.0101
    assert abs(float(r.admin_fee_tax_total) - admin_vat) <= 0.0101
    assert abs(sum(float(c.net_due) for c in r.co_brokers) - due_other) <= 0.0201
    a, b = r.co_brokers
    assert a.gross_share == D("42000.00") and b.gross_share == D("18000.00")
    assert a.admin_fee == D("4200.00") and a.admin_fee_tax == D("315.00") and a.net_due == D("37485.00")


def test_co_broker_without_admin_fee(ng, opts):
    r = compute_premium(co_brokered(admin=False), ng, opts)
    assert r.admin_fee_total == 0 and r.admin_fee_tax_total == 0
    assert sum(c.net_due for c in r.co_brokers) == D("60000.00")


def test_cap_blocks_or_warns(opts):
    cap_block = RuleSet(taxes=[TaxRule(date(2020, 1, 1), code="VAT", rate=D("7.5"), jurisdiction="*")],
                        caps=[CapRule(date(2020, 1, 1), max_rate=D(10), mode="block")])
    with pytest.raises(CapExceededError):
        compute_premium(single("1000", "12.5"), cap_block, opts)
    cap_warn = RuleSet(taxes=cap_block.taxes, caps=[CapRule(cap_block.caps[0].effective_from, max_rate=D(10), mode="warn")])
    r = compute_premium(single("1000", "12.5"), cap_warn, opts)
    assert r.warnings and "above the 10% cap" in r.warnings[0]


def test_nigeria_pack_warns_on_motor_over_cap(ng, opts):
    r = compute_premium(single("1000000", "15", cls="motor"), ng, opts)
    assert any("12.5% cap" in w for w in r.warnings)
    assert not compute_premium(single("1000000", "12.5", cls="motor"), ng, opts).warnings


def test_vat_treatment_none_has_no_tax_and_no_rule_needed(opts):
    o = PolicyOptions(vat_treatment="none")
    r = compute_premium(single("1000", "10", juris="XX"), RuleSet(), o)
    assert r.tax_on_commission == 0 and r.tax_code is None
    assert r.net_premium == D("900.00")


def test_missing_tax_rule_is_an_error_not_a_default(opts):
    from broker.engine import RuleNotFoundError
    with pytest.raises(RuleNotFoundError):
        compute_premium(single("1000", "10", juris="XX"), RuleSet(), opts)


def test_insured_borne_levy_is_added_to_receivable(opts):
    from broker.engine import LevyRule
    rs = RuleSet(taxes=[TaxRule(date(2020, 1, 1), code="VAT", rate=D(5), jurisdiction="*")],
                 levies=[LevyRule(date(2020, 1, 1), code="STAMP", rate=D(1), basis="gross_premium", bearer="insured")])
    r = compute_premium(single("1000", "10", juris="XX"), rs, opts)
    assert r.insured_levy_total == D("10.00")
    assert r.receivable_total == D("1010.00")


def test_zero_decimal_currency(ng):
    o = PolicyOptions(currency_precision=0)
    r = compute_premium(single("1000001", "12.5"), ng, o)
    assert r.commission == D("125000") and r.tax_on_commission == D("9375")
    assert sum(i.net_premium for i in r.insurers) + r.commission + r.tax_on_commission == D("1000001")
