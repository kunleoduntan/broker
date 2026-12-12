import pytest
from datetime import date
from decimal import Decimal as D
from broker.engine import CapRule, LevyRule, RuleSet, TaxRule, RuleNotFoundError, ValidationError, PolicyOptions


def test_most_specific_then_latest_wins():
    rs = RuleSet(taxes=[
        TaxRule(date(2020, 1, 1), code="VAT", rate=D(5), jurisdiction="*"),
        TaxRule(date(2020, 1, 1), code="VAT", rate=D("7.5"), jurisdiction="NG"),
        TaxRule(date(2026, 1, 1), code="VAT", rate=D(8), jurisdiction="NG"),
    ])
    assert rs.tax_rule("NG", date(2025, 6, 1)).rate == D("7.5")
    assert rs.tax_rule("NG", date(2026, 6, 1)).rate == D(8)
    assert rs.tax_rule("GH", date(2026, 6, 1)).rate == D(5)


def test_effective_to_and_missing():
    rs = RuleSet(taxes=[TaxRule(date(2020, 1, 1), date(2021, 12, 31), code="VAT", rate=D(5), jurisdiction="NG")])
    assert rs.tax_rule("NG", date(2021, 12, 31)).rate == D(5)
    with pytest.raises(RuleNotFoundError):
        rs.tax_rule("NG", date(2022, 1, 1))
    with pytest.raises(RuleNotFoundError):
        rs.tax_rule("KE", date(2021, 1, 1))


def test_levy_one_winner_per_code_and_class_specificity():
    rs = RuleSet(levies=[
        LevyRule(date(2020, 1, 1), code="L1", rate=D(1), jurisdiction="NG"),
        LevyRule(date(2020, 1, 1), code="L1", rate=D(2), jurisdiction="NG", class_code="motor"),
        LevyRule(date(2020, 1, 1), code="L2", rate=D("0.5"), jurisdiction="NG", bearer="insured", basis="gross_premium"),
    ])
    motor = {l.code: l.rate for l in rs.levy_rules("NG", "motor", date(2026, 1, 1))}
    other = {l.code: l.rate for l in rs.levy_rules("NG", "fire", date(2026, 1, 1))}
    assert motor == {"L1": D(2), "L2": D("0.5")}
    assert other == {"L1": D(1), "L2": D("0.5")}
    assert rs.levy_rules("KE", "motor", date(2026, 1, 1)) == []


def test_cap_lookup_prefers_class():
    rs = RuleSet(caps=[CapRule(date(2020, 1, 1), max_rate=D(20), jurisdiction="NG"),
                       CapRule(date(2020, 1, 1), max_rate=D("12.5"), jurisdiction="NG", class_code="motor")])
    assert rs.cap_rule("NG", "motor", date(2026, 1, 1)).max_rate == D("12.5")
    assert rs.cap_rule("NG", "fire", date(2026, 1, 1)).max_rate == D(20)
    assert rs.cap_rule("KE", "fire", date(2026, 1, 1)) is None


def test_bad_rule_values_refused():
    with pytest.raises(ValidationError):
        LevyRule(date(2020, 1, 1), code="X", rate=D(1), bearer="nobody")
    with pytest.raises(ValidationError):
        LevyRule(date(2020, 1, 1), code="X", rate=D(1), basis="turnover")
    with pytest.raises(ValidationError):
        CapRule(date(2020, 1, 1), max_rate=D(5), mode="maybe")
    with pytest.raises(ValidationError):
        PolicyOptions(commission_recognition="whenever")
    with pytest.raises(ValidationError):
        PolicyOptions(vat_treatment="magic")


def test_settlement_basis_policy():
    import pytest
    from broker.engine.rules import PolicyOptions
    from broker.engine.money import ValidationError  # noqa
    assert PolicyOptions().reinsurance_settlement_basis == "quarterly_account"
    assert PolicyOptions(reinsurance_settlement_basis="per_placement_statement")
    with pytest.raises(Exception):
        PolicyOptions(reinsurance_settlement_basis="monthly")
