from datetime import date
import pytest
from broker.velora_binding import quotes as Q
from broker.broker_module.report.quote_comparison.quote_comparison import comparison_rows


def q(insurer, status="Quoted", premium=1000, comm=10, **kw):
    return {"insurer": insurer, "status": status, "premium": premium, "commission_rate": comm, "excess": 0, "valid_until": date(2026, 12, 31), **kw}


def test_validation():
    Q.validate_quotes([q("A"), q("B", "Requested", premium=0, comm=None), q("C", "Declined", decline_reason="Out of appetite")])
    for bad in ([q("A"), q("A")], [q("A", premium=0)], [q("A", comm=None)], [q("A", "Declined")], [q("A", "Accepted")],
                [q("A", quoted_on=date(2026, 3, 1), requested_on=date(2026, 4, 1))], [q("A", quoted_on=date(2026, 3, 1), valid_until=date(2026, 2, 1))]):
        with pytest.raises(ValueError):
            Q.validate_quotes(bad)


def test_rank_ties_and_ignores_dead_quotes():
    r = Q.rank_quotes([q("A", premium=900), q("B", premium=900), q("C", premium=1200), q("D", "Declined"), q("E", "Expired", premium=1)])
    assert r == {"A": 1, "B": 1, "C": 3}


def test_comparison_notes_are_neutral_about_commission():
    notes = " ".join(Q.comparison_notes([q("A", premium=1000, comm=5), q("B", premium=1100, comm=15, excess=50000), q("C", "Requested", premium=None, comm=None),
                                         q("D", "Declined", decline_reason="x")], today=date(2026, 12, 28)))
    assert "Lowest premium: A" in notes and "10.0%" in notes and "Highest commission: B" in notes and "not on commission" in notes
    assert "Excess differs" in notes and "expires on 2026-12-31" in notes and "waiting for: C" in notes and "Declined: D" in notes


def test_placement_checks_and_terms():
    acc = [q("A", "Accepted", premium=1000, comm=10, share_pct=60), q("B", "Accepted", premium=1100, comm=12.5, share_pct=40)]
    got = Q.check_placement(acc, today=date(2026, 6, 1))
    t = Q.placement_terms(got)
    assert t["gross_premium"] == 1040.0                               # 600 + 440
    assert [round(i["proportion"], 4) for i in t["insurers"]] == [57.6923, 42.3077] and sum(i["proportion"] for i in t["insurers"]) == pytest.approx(100.0)
    for bad in ([q("A", "Accepted", share_pct=60)], [], [q("A", "Accepted", share_pct=100, valid_until=date(2026, 1, 1))]):
        with pytest.raises(ValueError):
            Q.check_placement(bad, today=date(2026, 6, 1))
    assert "PLACEMENT SLIP" in Q.slip_text("Acme", "Motor", date(2026, 1, 1), date(2026, 12, 31), "NGN", 5000000, acc, 1040.0)


def test_comparison_rows_rate_and_order():
    rows = comparison_rows([q("B", premium=1100), q("A", premium=1000), q("C", "Declined", decline_reason="x")], 100000)
    assert [r["insurer"] for r in rows] == ["A", "B", "C"] and rows[0]["rate"] == pytest.approx(1.0) and rows[2]["premium"] is None
