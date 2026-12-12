from datetime import date
from decimal import Decimal
import pytest
from broker.velora_binding import receipts as R
from broker.engine.legs import premium_receipt_posting, BANK_RECEIPT, RECEIVABLE
from broker.engine.premium import PartyRef
from broker.engine.money import ValidationError


def item(name, owed, due):
    return {"name": name, "outstanding": owed, "due_date": due}


def test_status_and_outstanding():
    assert R.status(1000, 0) == "Unpaid" and R.status(1000, 400) == "Part Paid" and R.status(1000, 1000) == "Paid"
    assert R.outstanding(1000, 1500) == Decimal(0) and R.outstanding("1000.50", "0.25") == Decimal("1000.25")


def test_suggest_puts_named_notes_first_then_oldest_due():
    items = [item("DN-1", 500, date(2026, 1, 10)), item("DN-2", 700, date(2026, 2, 10)), item("DN-3", 300, date(2026, 3, 10))]
    got = R.suggest(900, items, "Payment for dn 3 and balance")
    assert [(l["debit_note"], l["amount"]) for l in got["lines"]] == [("DN-3", Decimal(300)), ("DN-1", Decimal(500)), ("DN-2", Decimal(100))]
    assert got["unallocated"] == 0


def test_suggest_leaves_the_rest_unallocated_and_skips_paid_notes():
    got = R.suggest(1000, [item("DN-1", 400, date(2026, 1, 1)), item("DN-2", 0, date(2026, 1, 2))])
    assert [l["debit_note"] for l in got["lines"]] == ["DN-1"] and got["unallocated"] == 600
    assert R.suggest(50, [])["lines"] == [] and R.suggest(50, [])["unallocated"] == 50


def test_reference_match_is_not_fooled_by_prefix():
    got = R.suggest(100, [item("DN-1", 100, date(2026, 5, 1)), item("DN-12", 100, date(2026, 1, 1))], "DN-12")
    assert got["lines"][0]["debit_note"] == "DN-12"


def test_check_allocations():
    ok = [{"debit_note": "DN-1", "amount": 400, "outstanding": 500}]
    assert R.check_allocations(400, ok) == []
    assert any("more than the 500" in p for p in R.check_allocations(900, [{"debit_note": "DN-1", "amount": 600, "outstanding": 500}]))
    assert any("more than the 300" in p for p in R.check_allocations(300, [{"debit_note": "A", "amount": 200, "outstanding": 500}, {"debit_note": "B", "amount": 200, "outstanding": 500}]))
    assert any("twice" in p for p in R.check_allocations(900, ok + ok))
    assert any("above zero" in p for p in R.check_allocations(10, [{"debit_note": "A", "amount": 0, "outstanding": 5}]))


def test_ageing_buckets_and_totals():
    as_of = date(2026, 6, 30)
    assert [R.bucket(date(2026, 6, 30) - __import__("datetime").timedelta(days=n), as_of) for n in (-5, 0, 1, 30, 31, 60, 61, 90, 91)] == [
        "Not due", "Not due", "1-30 days", "1-30 days", "31-60 days", "31-60 days", "61-90 days", "61-90 days", "Over 90 days"]
    rows = R.ageing([{"insured": "A", "currency": "NGN", "outstanding": 100, "due_date": date(2026, 7, 1)},
                     {"insured": "A", "currency": "NGN", "outstanding": 50, "due_date": date(2026, 1, 1)},
                     {"insured": "A", "currency": "USD", "outstanding": 5, "due_date": date(2026, 6, 1)},
                     {"insured": "B", "currency": "NGN", "outstanding": 0, "due_date": date(2026, 1, 1)}], as_of)
    ngn = next(r for r in rows if r["currency"] == "NGN")
    assert ngn["Not due"] == 100 and ngn["Over 90 days"] == 50 and ngn["total"] == 150 and len(rows) == 2


def test_duplicate_receipt_needs_same_insured_amount_and_reference():
    others = [{"name": "PR-1", "insured": "A", "reference": "trf 123", "amount": 500}]
    assert R.duplicate_of({"name": "PR-2", "insured": "A", "reference": "TRF-123", "amount": 500}, others) == "PR-1"
    assert R.duplicate_of({"name": "PR-2", "insured": "A", "reference": "TRF-123", "amount": 501}, others) is None
    assert R.duplicate_of({"name": "PR-2", "insured": "B", "reference": "TRF-123", "amount": 500}, others) is None
    assert R.duplicate_of({"name": "PR-2", "insured": "A", "reference": "", "amount": 500}, others) is None
    assert R.duplicate_of({"name": "PR-1", "insured": "A", "reference": "trf 123", "amount": 500}, others) is None


def test_receipt_posting_debits_bank_credits_the_insured():
    p = premium_receipt_posting("PR-1", date(2026, 3, 1), "NGN", PartyRef("customer", "C001"), Decimal("1000.50"))
    assert [(l.role, l.side, l.amount) for l in p.legs] == [(BANK_RECEIPT, "Dr", Decimal("1000.50")), (RECEIVABLE, "Cr", Decimal("1000.50"))]
    assert p.legs[1].party.kind == "customer"
    with pytest.raises(ValidationError):
        premium_receipt_posting("PR-1", date(2026, 3, 1), "NGN", PartyRef("supplier", "S1"), 10)
    with pytest.raises(ValidationError):
        premium_receipt_posting("PR-1", date(2026, 3, 1), "NGN", PartyRef("customer", "C1"), 0)
