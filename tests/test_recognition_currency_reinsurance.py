import random
from datetime import date
from decimal import Decimal as D

import pytest

from broker.engine import (
    PartyRef, ReinsurerLine, ReinsuranceAccountInput, compute_reinsurance_account, reinsurance_account_posting,
    release_schedule, convert_posting, ValidationError, ImbalanceError, Leg, Posting,
)
from broker.engine.recognition import pro_rata_return
from conftest import cust, sup, TODAY


# ---------- release schedule and pro-rata return ----------

def test_release_daily_weights_and_exact_total():
    lines = release_schedule("1200.00", date(2026, 1, 1), date(2026, 12, 31), "daily")
    assert len(lines) == 12 and sum(l.amount for l in lines) == D("1200.00")
    assert lines[0].release_date == date(2026, 1, 31) and lines[-1].release_date == date(2026, 12, 31)
    jan, feb = lines[0].amount, lines[1].amount
    assert jan == D("101.92") and feb == D("92.05")   # 31/365 and 28/365 of 1200


def test_release_equal_months_matches_old_monthly_rows():
    lines = release_schedule("1200.00", date(2026, 1, 1), date(2026, 12, 31), "equal_months")
    assert [l.amount for l in lines] == [D("100.00")] * 12


def test_release_mid_month_start_and_one_month_policy():
    lines = release_schedule("100.00", date(2026, 3, 15), date(2027, 3, 14), "daily")
    assert len(lines) == 13 and sum(l.amount for l in lines) == D("100.00")
    assert lines[0].release_date == date(2026, 3, 31) and lines[-1].release_date == date(2027, 3, 14)
    one = release_schedule("100.00", date(2026, 5, 3), date(2026, 5, 20))
    assert [(l.release_date, l.amount) for l in one] == [(date(2026, 5, 20), D("100.00"))]


def test_release_leap_year_total():
    lines = release_schedule("366.00", date(2028, 1, 1), date(2028, 12, 31), "daily")
    assert lines[1].amount == D("29.00") and sum(l.amount for l in lines) == D("366.00")


def test_release_rejects_bad_input():
    for args in (("0", date(2026, 1, 1), date(2026, 2, 1)), ("10", date(2026, 2, 1), date(2026, 1, 1))):
        with pytest.raises(ValidationError):
            release_schedule(*args)
    with pytest.raises(ValidationError):
        release_schedule("10", date(2026, 1, 1), date(2026, 2, 1), "weekly")


def test_pro_rata_return():
    s, e = date(2026, 1, 1), date(2026, 12, 31)
    assert pro_rata_return("36500", s, e, date(2026, 1, 1)) == D("36500.00")       # cancelled at inception
    assert pro_rata_return("36500", s, e, date(2027, 1, 1)) == D("0.00")           # after expiry
    assert pro_rata_return("36500", s, e, date(2026, 7, 2)) == D("18300.00")       # 183 of 365 days
    with pytest.raises(ValidationError):
        pro_rata_return("1", s, e, date(2025, 12, 31))


# ---------- currency ----------

def test_convert_posting_balances_exactly_with_no_plug():
    rng = random.Random(7)
    for _ in range(500):
        n = rng.randint(2, 7)
        amts = [D(rng.randint(1, 10**7)) / 100 for _ in range(n)]
        cr = [D(rng.randint(1, 10**7)) / 100 for _ in range(rng.randint(1, 6))]
        total = sum(amts)
        # make credits add up to the debits
        parts = [round(total * c / sum(cr), 2) for c in cr]
        parts[-1] += total - sum(parts)
        if any(p <= 0 for p in parts):
            continue
        legs = [Leg(f"d{i}", "Dr", a) for i, a in enumerate(amts)] + [Leg(f"c{i}", "Cr", p) for i, p in enumerate(parts)]
        p = Posting("X", "1", TODAY, "USD", legs).validate()
        rate = D(rng.randint(1, 2_000_000)) / D(1000)
        out = convert_posting(p, rate, "NGN")
        assert out.total("Dr", True) == out.total("Cr", True)
        # every base amount is a whole number of kobo, and the total is the rounded converted total
        assert all(l.base_amount == l.base_amount.quantize(D("0.01")) for l in out.legs)
        assert out.total("Dr", True) == (p.total("Dr") * rate).quantize(D("0.01"), rounding="ROUND_HALF_UP")


def test_convert_posting_known_value_and_guards():
    p = Posting("X", "1", TODAY, "USD", [Leg("a", "Dr", D("100.00")), Leg("b", "Cr", D("100.00"))])
    out = convert_posting(p, "1500.255", "NGN")
    assert out.legs[0].base_amount == out.legs[1].base_amount == D("150025.50")
    with pytest.raises(ValidationError):
        convert_posting(p, "0", "NGN")
    with pytest.raises(ValidationError):
        convert_posting(p, "2", "USD")
    same = convert_posting(p, "1", "USD")
    assert [l.base_amount for l in same.legs] == [D("100.00")] * 2


# ---------- reinsurance technical account ----------

def ra(premium="1000000", ret="100000", claims="200000", cc="20", lines=((60, 10), (40, "12.5"))):
    return ReinsuranceAccountInput(
        cedant=cust("CEDANT"), placement_id="TR-2026", period_start=date(2026, 1, 1), period_end=date(2026, 3, 31),
        premium=D(premium), return_premium=D(ret), claims_paid=D(claims), ceding_commission_rate=D(cc),
        reinsurers=[ReinsurerLine(sup(f"RI{i}"), D(l), D(str(b))) for i, (l, b) in enumerate(lines)])


def test_reinsurance_account_worked_example():
    inp = ra()
    r = compute_reinsurance_account(inp)
    assert r.cedant_balance == D("520000.00")
    a, b = r.reinsurers
    assert (a.premium, a.return_premium, a.ceding_commission, a.claims) == (D("600000.00"), D("60000.00"), D("108000.00"), D("120000.00"))
    assert (a.brokerage, a.net) == (D("43200.00"), D("268800.00"))
    assert (b.brokerage, b.net) == (D("36000.00"), D("172000.00"))
    assert r.brokerage_total == D("79200.00")
    p = reinsurance_account_posting("RA-1", inp, r, TODAY, "USD")
    assert p.total("Dr") == p.total("Cr") == D("520000.00")
    assert {l.party.id: l.side for l in p.legs if l.party} == {"CEDANT": "Dr", "RI0": "Cr", "RI1": "Cr"}


def test_reinsurance_claims_exceed_premium_flips_sides_and_still_balances():
    inp = ra(premium="100000", ret="0", claims="500000", cc="10")
    r = compute_reinsurance_account(inp)
    assert r.cedant_balance == D("-410000.00")       # 100,000 - 10,000 ceding commission - 500,000 claims; broker owes the cedant
    assert all(b.net < 0 for b in r.reinsurers)       # reinsurers owe the broker
    p = reinsurance_account_posting("RA-2", inp, r, TODAY, "USD")
    assert p.total("Dr") == p.total("Cr")
    assert {l.party.id: l.side for l in p.legs if l.party} == {"CEDANT": "Cr", "RI0": "Dr", "RI1": "Dr"}


def test_reinsurance_random_accounts_always_balance():
    rng = random.Random(11)
    for _ in range(1500):
        k = rng.randint(1, 6)
        cuts = sorted(rng.sample(range(1, 1000), k - 1)) if k > 1 else []
        shares = [D(b - a) / 10 for a, b in zip([0] + cuts, cuts + [1000])]
        inp = ReinsuranceAccountInput(
            cedant=cust("C"), placement_id="P", period_start=date(2026, 1, 1), period_end=date(2026, 3, 31),
            premium=D(rng.randint(0, 10**9)) / 100, return_premium=D(0), claims_paid=D(rng.randint(0, 10**9)) / 100,
            ceding_commission_rate=D(rng.randint(0, 400)) / 10,
            reinsurers=[ReinsurerLine(sup(f"R{i}"), s, D(rng.randint(0, 250)) / 10) for i, s in enumerate(shares)])
        inp.return_premium = round(inp.premium * D(rng.randint(0, 100)) / 100, 2)
        r = compute_reinsurance_account(inp)
        assert sum(b.net for b in r.reinsurers) + r.brokerage_total == r.cedant_balance
        if r.cedant_balance or any(b.net for b in r.reinsurers) or r.brokerage_total:
            reinsurance_account_posting("RA", inp, r, TODAY, "USD")


def test_reinsurance_validation():
    with pytest.raises(ValidationError):
        compute_reinsurance_account(ra(lines=((60, 10), (30, 10))))          # lines add to 90
    with pytest.raises(ValidationError):
        compute_reinsurance_account(ra(ret="2000000"))                       # return > premium
    with pytest.raises(ValidationError):
        compute_reinsurance_account(ra(cc="101"))
    with pytest.raises(ValidationError):
        compute_reinsurance_account(ra(claims="-1"))
    inp = ra()
    inp.reinsurers = []
    with pytest.raises(ValidationError):
        compute_reinsurance_account(inp)
    inp = ra()
    inp.reinsurers[1] = ReinsurerLine(sup("RI0"), D(40), D(10))
    with pytest.raises(ValidationError):
        compute_reinsurance_account(inp)
