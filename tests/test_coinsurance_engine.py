from decimal import Decimal as D

import pytest

from broker.engine import (PanelMember, check_panel, lead_of, apportion, claim_lines, rollup, check_settlement, settlement_plan,
                           ValidationError, return_premium_posting, credit_note_postings, compute_premium)
from conftest import co_brokered, single

PANEL = [PanelMember("AXA", D(50), True), PanelMember("LEAD", D(30)), PanelMember("ARM", D(20))]


def test_panel_needs_100_and_one_lead():
    assert lead_of(PANEL) == "AXA"
    with pytest.raises(ValidationError):
        check_panel([PanelMember("A", D(60), True), PanelMember("B", D(30))])
    with pytest.raises(ValidationError):
        check_panel([PanelMember("A", D(50)), PanelMember("B", D(50))])           # no lead
    with pytest.raises(ValidationError):
        check_panel([PanelMember("A", D(50), True), PanelMember("B", D(50), True)])  # two leads
    with pytest.raises(ValidationError):
        check_panel([PanelMember("A", D(50), True), PanelMember("A", D(50))])      # duplicate
    assert check_panel([PanelMember("A", D(100))])[0].is_lead                      # sole insurer leads


def test_apportion_adds_up_exactly():
    parts = apportion(D("100.01"), [PanelMember("A", D(33), True), PanelMember("B", D(33)), PanelMember("C", D(34))])
    assert sum(parts.values()) == D("100.01")


def test_claim_lines_split_by_share_and_track_settlement():
    lines = claim_lines(D(1000000), D(800000), PANEL, settled={"AXA": D(400000), "LEAD": D(240000)})
    by = {l.insurer: l for l in lines}
    assert [by[i].claimed for i in ("AXA", "LEAD", "ARM")] == [D(500000), D(300000), D(200000)]
    assert [by[i].assessed for i in ("AXA", "LEAD", "ARM")] == [D(400000), D(240000), D(160000)]
    assert by["AXA"].status == "Settled" and by["LEAD"].status == "Settled" and by["ARM"].status == "Assessed"
    r = rollup(lines)
    assert (r.assessed, r.settled, r.outstanding, r.status) == (D(800000), D(640000), D(160000), "Part Settled")
    assert settlement_plan(lines) == {"ARM": D(160000)}


def test_one_insurer_allows_less_than_its_share():
    lines = claim_lines(D(1000000), D(800000), PANEL, manual={"ARM": D(100000)})
    by = {l.insurer: l for l in lines}
    assert by["ARM"].assessed == D(100000) and by["ARM"].manual and by["AXA"].assessed == D(400000)
    assert rollup(lines).assessed == D(740000)


def test_repudiating_one_insurer_leaves_the_rest_payable():
    lines = claim_lines(D(1000000), D(800000), PANEL, repudiated=["ARM"])
    r = rollup(lines)
    assert {l.insurer: l.status for l in lines}["ARM"] == "Repudiated"
    assert r.assessed == D(640000) and r.outstanding == D(640000) and r.status == "Assessed"
    all_rep = rollup(claim_lines(D(1000), D(800), PANEL, repudiated=["AXA", "LEAD", "ARM"]))
    assert all_rep.status == "Repudiated"


def test_nothing_assessed_keeps_the_claim_status():
    assert rollup(claim_lines(D(1000), D(0), PANEL)).status is None


def test_settlement_stays_within_that_insurers_outstanding():
    lines = claim_lines(D(1000000), D(800000), PANEL, settled={"AXA": D(100000)})
    by = {l.insurer: l for l in lines}
    check_settlement(by["AXA"], D(300000))
    with pytest.raises(ValidationError):
        check_settlement(by["AXA"], D(300001))
    check_settlement(by["AXA"], D(350000), already_in_note=D(50000))   # editing a note: its own amount is not double counted
    with pytest.raises(ValidationError):
        check_settlement(None, D(1))
    with pytest.raises(ValidationError):
        check_settlement(claim_lines(D(10), D(10), PANEL, repudiated=["ARM"])[2], D(1))


def test_return_premium_gives_each_co_broker_a_reversal_credit_note(ng, opts):
    inp = co_brokered(True)
    original = credit_note_postings("DN", compute_premium(inp, ng, opts), inp.posting_date, "NGN")
    _, recov, _ = return_premium_posting("RP", inp, inp.gross_premium, inp.posting_date, ng, opts, "NGN")
    assert sorted(recov) == sorted(original) == ["AXA", "BRK-A", "BRK-B"]
    for pid, p in recov.items():   # a full return reverses each original credit note to the cent, sides flipped
        assert p.total("Dr") == original[pid].total("Dr")
        assert [l.side for l in p.legs] == ["Cr", "Dr"]
    part = return_premium_posting("RP2", inp, D(400000), inp.posting_date, ng, opts, "NGN")[1]
    assert "BRK-A" in part and "BRK-B" in part


def test_clawback_none_returns_everything_to_the_insurers_and_not_the_co_brokers(ng, opts):
    inp = co_brokered(True)
    _, recov, _ = return_premium_posting("RP3", inp, D(100000), inp.posting_date, ng, opts, "NGN", commission_clawback="none")
    assert sorted(recov) == ["AXA"]   # the broker keeps its commission, so there is no co-broker share to take back
