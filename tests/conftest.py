import random
import sys
from datetime import date
from decimal import Decimal as D
from pathlib import Path

_here = Path(__file__).resolve()
sys.path.insert(0, str(_here.parents[1]))

import pytest

from broker.engine import (
    CapRule, CoBroker, InsurerShare, LevyRule, PartyRef, PolicyOptions, PremiumInput, RuleSet, TaxRule,
)
from broker.rulepacks.nigeria import nigeria_rules

TODAY = date(2026, 3, 15)


def cust(i="INS-1"):
    return PartyRef("customer", i)


def sup(i):
    return PartyRef("supplier", i)


@pytest.fixture
def ng():
    return nigeria_rules()


@pytest.fixture
def opts():
    return PolicyOptions()


def single(gross="1000000", rate="12.5", cls="motor", juris="NG", insurer="AIICO"):
    return PremiumInput(cust(), D(gross), TODAY, juris, cls, [InsurerShare(sup(insurer), D(100), D(rate))])


def co_insured(gross="2500000", cls="other"):
    return PremiumInput(cust(), D(gross), TODAY, "NG", cls, [
        InsurerShare(sup("AXA"), D(50), D(10)),
        InsurerShare(sup("LEAD"), D(30), D("12.5")),
        InsurerShare(sup("ARM"), D(20), D(15)),
    ])


def co_brokered(admin=True):
    return PremiumInput(cust(), D("1000000"), TODAY, "NG", "other",
                        [InsurerShare(sup("AXA"), D(100), D(15))],
                        lead_share_pct=D(60),
                        co_brokers=[CoBroker(sup("BRK-A"), D(70)), CoBroker(sup("BRK-B"), D(30))],
                        admin_fee_rate=D(10), deduct_admin_fee=admin)
