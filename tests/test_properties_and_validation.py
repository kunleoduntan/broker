"""Randomised invariants over thousands of generated documents, plus input validation."""
import random
from datetime import date
from decimal import Decimal as D

import pytest

from broker.engine import (
    CoBroker, InsurerShare, PartyRef, PolicyOptions, PremiumInput, RuleSet, TaxRule, LevyRule, CapRule,
    compute_premium, debit_note_posting, credit_note_postings, return_premium_posting, convert_posting,
    ValidationError, CapExceededError,
)
from broker.engine import legs as L
from conftest import cust, sup, single, co_insured, co_brokered, TODAY

START, END = date(2026, 3, 15), date(2027, 3, 14)


def rules(rng):
    return RuleSet(
        taxes=[TaxRule(date(2020, 1, 1), code="VAT", rate=D(rng.randint(0, 250)) / 10, jurisdiction="*")],
        levies=[LevyRule(date(2020, 1, 1), code="L1", rate=D(rng.randint(0, 50)) / 10, basis="commission", bearer="broker"),
                LevyRule(date(2020, 1, 1), code="L2", rate=D(rng.randint(0, 30)) / 10, basis="gross_premium", bearer="insured")],
    )


def random_input(rng):
    k = rng.randint(1, 5)
    cuts = sorted(rng.sample(range(1, 1000), k - 1)) if k > 1 else []
    props = [D(b - a) / 10 for a, b in zip([0] + cuts, cuts + [1000])]
    insurers = [InsurerShare(sup(f"I{i}"), p, D(rng.randint(0, 300)) / 10) for i, p in enumerate(props)]
    cob, lead, admin, deduct = [], D(100), D(0), False
    if rng.random() < 0.5:
        m = rng.randint(1, 4)
        cuts = sorted(rng.sample(range(1, 1000), m - 1)) if m > 1 else []
        cp = [D(b - a) / 10 for a, b in zip([0] + cuts, cuts + [1000])]
        cob = [CoBroker(sup(f"B{i}"), p) for i, p in enumerate(cp)]
        lead = D(rng.randint(1, 99))
        deduct = rng.random() < 0.7
        admin = D(rng.randint(0, 300)) / 10
    return PremiumInput(cust(), D(rng.randint(1, 10**11)) / 100, TODAY, "XX", "any", insurers, lead, cob, admin, deduct)


@pytest.mark.parametrize("seed", range(6))
def test_random_documents_hold_every_invariant(seed):
    rng = random.Random(seed)
    rs = rules(rng)
    for n in range(800):
        prec = rng.choice([0, 2, 2, 2, 3])
        opts = PolicyOptions(
            commission_recognition=rng.choice(["deferred", "at_placement"]),
            admin_fee_recognition=rng.choice(["deferred", "at_placement"]),
            currency_precision=prec, rounding=rng.choice(["half_up", "half_even"]))
        inp = random_input(rng)
        inp.gross_premium = round(inp.gross_premium, prec)
        if inp.gross_premium <= 0:
            continue
        res = compute_premium(inp, rs, opts)
        # conservation
        assert sum(i.net_premium for i in res.insurers) + res.commission + res.tax_on_commission == res.gross_premium
        assert sum(i.shared_premium for i in res.insurers) == res.gross_premium
        assert res.lead_commission + sum(c.gross_share for c in res.co_brokers) == res.commission
        for c in res.co_brokers:
            assert c.gross_share == c.net_due + c.admin_fee + c.admin_fee_tax
        assert all(x >= 0 for x in (res.commission, res.tax_on_commission, res.net_premium, res.lead_commission))
        assert all(i.net_premium >= 0 for i in res.insurers)
        # posting balances, credit notes clear it
        dn = debit_note_posting(f"DN-{seed}-{n}", inp, res, opts, "USD", START, END)
        assert dn.total("Dr") == dn.total("Cr")
        assert dn.total("Dr") >= res.receivable_total
        cns = credit_note_postings("DN", res, TODAY, "USD")
        cleared = sum((l.amount for p in cns.values() for l in p.legs if l.side == "Dr"), D(0))
        posted = sum((l.amount for l in dn.legs if l.role in (L.PREMIUM_CLEARING, L.DUE_TO_CO_BROKERS)), D(0))
        assert cleared == posted
        # deferrals equal the deferred credit legs
        for d in dn.deferrals:
            assert d.amount == sum((l.amount for l in dn.legs if l.role == d.from_role), D(0))
        # base-currency conversion balances exactly at any rate
        out = convert_posting(dn, D(rng.randint(1, 5_000_000)) / D(1000), "NGN", 2)
        assert out.total("Dr", True) == out.total("Cr", True)
        assert all(l.base_amount == l.base_amount.quantize(D("0.01")) for l in out.legs)
        # return premium on a random fraction
        if inp.gross_premium >= 1:
            part = round(inp.gross_premium * D(rng.randint(1, 100)) / 100, prec)
            if 0 < part <= inp.gross_premium:
                refund, recov, rres = return_premium_posting(f"RP-{n}", inp, part, TODAY, rs, opts, "USD",
                                                             rng.choice(["full", "none"]))
                assert refund.total("Dr") == refund.total("Cr")
                assert all(p.total("Dr") == p.total("Cr") for p in recov.values())


# ---------- validation ----------

@pytest.mark.parametrize("mutate", [
    lambda i: setattr(i, "gross_premium", D(0)),
    lambda i: setattr(i, "gross_premium", D(-1)),
    lambda i: setattr(i, "insurers", []),
    lambda i: setattr(i, "insurers", [InsurerShare(sup("A"), D(60), D(10)), InsurerShare(sup("B"), D(30), D(10))]),
    lambda i: setattr(i, "insurers", [InsurerShare(sup("A"), D(50), D(10)), InsurerShare(sup("A"), D(50), D(10))]),
    lambda i: setattr(i, "insurers", [InsurerShare(sup("A"), D(100), D(101))]),
    lambda i: setattr(i, "insurers", [InsurerShare(cust("A"), D(100), D(10))]),
    lambda i: setattr(i, "insured", sup("X")),
    lambda i: setattr(i, "lead_share_pct", D(80)),                       # below 100 with no co-brokers
    lambda i: setattr(i, "deduct_admin_fee", True),                      # admin fee with no co-brokers
])
def test_bad_inputs_are_refused(mutate, ng, opts):
    inp = single()
    mutate(inp)
    with pytest.raises(ValidationError):
        compute_premium(inp, ng, opts)


@pytest.mark.parametrize("mutate", [
    lambda i: setattr(i, "lead_share_pct", D(100)),
    lambda i: setattr(i, "co_brokers", [CoBroker(sup("B1"), D(70)), CoBroker(sup("B2"), D(20))]),
    lambda i: setattr(i, "co_brokers", [CoBroker(sup("B1"), D(50)), CoBroker(sup("B1"), D(50))]),
    lambda i: setattr(i, "admin_fee_rate", D(120)),
])
def test_bad_co_broker_inputs_are_refused(mutate, ng, opts):
    inp = co_brokered()
    mutate(inp)
    with pytest.raises(ValidationError):
        compute_premium(inp, ng, opts)


def test_partial_allocation_allowed_by_policy(ng):
    o = PolicyOptions(require_full_allocation=False)
    inp = single()
    inp.insurers = [InsurerShare(sup("A"), D(60), D(10))]
    r = compute_premium(inp, ng, o)
    assert r.gross_premium == D("600000.00")           # only the allocated 60% is posted
    p = debit_note_posting("DN", inp, r, o, "NGN", START, END)
    assert p.total("Dr") == p.total("Cr")
    with pytest.raises(ValidationError):
        compute_premium(inp, ng, PolicyOptions())       # default policy demands 100%
    inp.insurers = [InsurerShare(sup("A"), D(70), D(10)), InsurerShare(sup("B"), D(40), D(10))]
    with pytest.raises(ValidationError):
        compute_premium(inp, ng, o)                     # never over 100%


def test_floats_in_premium_input_are_refused(ng, opts):
    inp = single()
    inp.gross_premium = 1000.5
    with pytest.raises(ValidationError):
        compute_premium(inp, ng, opts)


def test_party_validation():
    with pytest.raises(ValidationError):
        PartyRef("employee", "X")
    with pytest.raises(ValidationError):
        PartyRef("customer", "")


def test_commission_and_tax_cannot_exceed_the_premium_share(opts):
    rs = RuleSet(taxes=[TaxRule(date(2020, 1, 1), code="VAT", rate=D(50), jurisdiction="*")])
    inp = single("1000", "100", juris="XX")
    with pytest.raises(ValidationError):
        compute_premium(inp, rs, opts)
