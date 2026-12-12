from collections import defaultdict
from datetime import date
from decimal import Decimal as D
from types import SimpleNamespace as NS
import pytest

from broker.engine import legs as L
from broker.engine.money import ValidationError
from broker.engine.premium import PartyRef, compute_premium
from broker.engine.rules import PolicyOptions
from broker.velora_binding import documents as DOC
from conftest import co_brokered, co_insured, single


def _dn(gross="1200000"):
    return NS(gross_premium=gross, policy_start=date(2026, 1, 1), policy_end=date(2026, 12, 31))


def test_pro_rata_amount():
    # cover ends 1 Jul: 184 of 365 days unexpired
    amt = DOC.return_gross_for(_dn("365000"), "Pro-rata from date", effective=date(2026, 7, 1))
    assert amt == D("184000.00")


def test_fixed_and_limits():
    assert DOC.return_gross_for(_dn(), "Fixed amount", fixed="100000") == D("100000")
    with pytest.raises(ValidationError):
        DOC.return_gross_for(_dn(), "Fixed amount", fixed="0")
    with pytest.raises(ValidationError):
        DOC.return_gross_for(_dn(), "Fixed amount", fixed="300000", prior_returns="1000000")
    with pytest.raises(ValidationError):
        DOC.return_gross_for(_dn(), "Pro-rata from date")
    with pytest.raises(ValidationError):
        DOC.return_gross_for(_dn(), "Weekly")


def _net_by_role(postings, base="Dr"):
    net = defaultdict(lambda: D(0))
    for p in postings:
        for l in p.legs:
            net[l.role] += l.amount if l.side == "Dr" else -l.amount
    return {k: v for k, v in net.items() if v != 0}


@pytest.mark.parametrize("make", [lambda: single(), lambda: co_insured(), lambda: co_brokered(True)])
def test_full_return_cancels_every_role(make, ng, opts):
    inp = make()
    result = compute_premium(inp, ng, opts)
    dn = L.debit_note_posting("DN", inp, result, opts, "NGN", date(2026, 3, 15), date(2027, 3, 14))
    cns = L.credit_note_postings("DN", result, inp.posting_date, "NGN")
    refund, recoveries, _ = L.return_premium_posting("RP", inp, inp.gross_premium, inp.posting_date, ng, opts, "NGN")
    net = _net_by_role([dn, *cns.values(), refund, *recoveries.values()])
    # the deferred and tax roles reverse in full; only deferral schedules differ (handled by release logic)
    assert net == {}, net


def test_recovery_equals_flipped_credit_note(ng, opts):
    inp = co_insured()
    _, recoveries, result = L.return_premium_posting("RP", inp, D("500000"), inp.posting_date, ng, opts, "NGN")
    for payee, rec in recoveries.items():
        amount = max(l.amount for l in rec.legs)
        role = next(l.role for l in rec.legs if l.role in ("premium_clearing", "due_to_co_brokers"))
        rebuilt = L.flip(L.credit_note_posting("x", rec.posting_date, "NGN", PartyRef("supplier", payee), amount, role), "Credit Note", "x")
        key = lambda p: sorted((l.role, l.side, l.amount, l.party.id if l.party else None) for l in p.legs)
        assert key(rebuilt) == key(rec)
