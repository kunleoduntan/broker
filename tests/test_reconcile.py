from datetime import date
from decimal import Decimal
import pytest
from broker.velora_binding import reconcile as R


def cn(name, amount, kind="Premium", dn=None, d=date(2026, 3, 1)):
    return {"name": name, "amount": amount, "kind": kind, "debit_note": dn, "return_premium": None, "posting_date": d}


def line(i, amount, ref="", kind="Premium", d=date(2026, 3, 3), **kw):
    return {"id": i, "amount": amount, "reference": ref, "kind": kind, "line_date": d, **kw}


def test_ledger_items_signs_and_commission():
    items = R.ledger_items([cn("CN-1", 600000, dn="DN-1"), cn("CN-2", 100000, "Return")],
                           [{"name": "DN-1", "gross_premium": 1000000, "proportion": 60, "commission_rate": 10, "policy": "POL-1", "posting_date": date(2026, 3, 1)}])
    assert {i["document"]: i["amount"] for i in items} == {"CN-1": Decimal(600000), "CN-2": Decimal(-100000), "DN-1": Decimal("60000.00")}


def test_reference_match_amount_differs_and_tolerance():
    items = R.ledger_items([cn("CN-1", 600000), cn("CN-2", 250000), cn("CN-3", 90000)], [])
    got = R.match([line("1", 600000, "cn 1"), line("2", 240000, "CN-2"), line("3", 90000.004, "CN-3")], items)
    res = {r["id"]: r for r in got["lines"]}
    assert res["1"]["result"] == R.MATCHED and res["3"]["result"] == R.MATCHED
    assert res["2"]["result"] == R.DIFFERS and res["2"]["difference"] == Decimal(-10000)
    assert got["not_on_statement"] == []


def test_no_reference_unique_amount_is_only_suggested_and_ambiguity_is_not_guessed():
    items = R.ledger_items([cn("CN-1", 500000), cn("CN-2", 70000), cn("CN-3", 70000)], [])
    res = {r["id"]: r for r in R.match([line("1", 500000), line("2", 70000), line("3", 500000, d=date(2027, 1, 1))], items)["lines"]}
    assert res["1"]["result"] == R.SUGGESTED and res["1"]["document"] == "CN-1"
    assert res["2"]["result"] == R.MISSING and "CN-2" in res["2"]["note"] and "CN-3" in res["2"]["note"]
    assert res["3"]["result"] == R.MISSING                       # too far in date


def test_commission_lines_only_match_commission_items_and_leftovers_listed():
    items = R.ledger_items([cn("CN-1", 600000)], [{"name": "DN-1", "gross_premium": 1000000, "proportion": 60, "commission_rate": 10, "policy": "P1", "posting_date": date(2026, 3, 1)}])
    got = R.match([line("1", 60000, "DN-1", kind="Commission")], items)
    assert got["lines"][0]["result"] == R.MATCHED and [i["document"] for i in got["not_on_statement"]] == ["CN-1"]


def test_person_decisions_stand_and_reserve_their_document():
    items = R.ledger_items([cn("CN-1", 500000), cn("CN-2", 500000)], [])
    got = R.match([line("1", 480000, result=R.CONFIRMED, document="CN-1"), line("2", 500000)], items)
    res = {r["id"]: r for r in got["lines"]}
    assert res["1"]["result"] == R.CONFIRMED and res["1"]["difference"] == Decimal(-20000)
    assert res["2"]["result"] == R.SUGGESTED and res["2"]["document"] == "CN-2"


def test_summary_and_review_gate():
    items = R.ledger_items([cn("CN-1", 600000), cn("CN-9", 5000)], [])
    got = R.match([line("1", 600000, "CN-1"), line("2", 1234, "X")], items)
    lines = [{**l, "amount": a, "kind": "Premium"} for l, a in zip(got["lines"], (600000, 1234))]
    s = R.summarise(lines, got["not_on_statement"], statement_total=700000)
    assert s["matched"] == 1 and s["missing"] == 1 and s["not_on_statement"] == 1 and s["premium_not_on_statement"] == Decimal(5000)
    assert "statement total" in " ".join(s["notes"]) and "Matched 1" in R.summary_text(s)
    assert len(R.ready_to_review(lines)) == 1
    assert R.ready_to_review([{**lines[1], "note_by_person": "Insurer will reissue"}]) == []
    assert R.ready_to_review([{"result": R.SUGGESTED}]) and R.ready_to_review([{"result": R.DISPUTED}])


def test_ai_suggestions_must_name_known_lines_and_offered_items():
    ok = R.validate_ai_matches({"1": "CN-1", "2": "CN-1", "9": "CN-2", "3": "CN-HACK"}, ["1", "2", "3"], ["CN-1", "CN-2"])
    assert ok == {"1": "CN-1"}
