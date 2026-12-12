from datetime import date
from decimal import Decimal as D
import pytest
from broker.velora_binding import insights as I


def test_quarters_and_previous_period():
    assert I.quarter_range(2026, 1) == (date(2026, 1, 1), date(2026, 3, 31))
    assert I.quarter_range(2026, 4) == (date(2026, 10, 1), date(2026, 12, 31))
    assert I.quarter_range(2024, 1)[1] == date(2024, 3, 31)
    with pytest.raises(ValueError):
        I.quarter_range(2026, 5)
    assert I.previous_range(date(2026, 4, 1), date(2026, 6, 30)) == (date(2026, 1, 1), date(2026, 3, 31))
    assert I.previous_range(date(2026, 1, 1), date(2026, 1, 31)) == (date(2025, 12, 1), date(2025, 12, 31))
    assert I.next_30_june(date(2026, 6, 30)) == date(2026, 6, 30) and I.next_30_june(date(2026, 7, 1)) == date(2027, 6, 30)


def test_deadline_is_thirty_days_after_the_latest_of_receipt_cover_and_due():
    assert I.remittance_deadline(date(2026, 3, 1), date(2026, 3, 10), date(2026, 3, 5)) == date(2026, 4, 9)
    assert I.remittance_deadline(date(2026, 3, 20), date(2026, 3, 10), None) == date(2026, 4, 19)
    assert I.remittance_deadline(date(2026, 3, 1), None, None, days=20) == date(2026, 3, 21)


def item(ref, amount, recv, deadline, key=("INS-A", "NGN")):
    return {"key": key, "ref": ref, "received_on": recv, "deadline": deadline, "amount": amount}


def test_payments_clear_the_oldest_deadline_first_and_overdue_is_what_is_left_past_deadline():
    items = [item("DN-2", 600, date(2026, 2, 1), date(2026, 3, 3)), item("DN-1", 400, date(2026, 1, 1), date(2026, 1, 31)), item("DN-3", 500, date(2026, 5, 1), date(2026, 5, 31))]
    summary, open_items = I.remittance_position(items, {("INS-A", "NGN"): D(700)}, date(2026, 4, 1))
    [s] = summary
    assert (s["collected"], s["remitted"], s["unremitted"], s["overdue"]) == (1500, 700, 800, 300)
    assert s["oldest_deadline"] == date(2026, 3, 3) and s["days_late"] == 29 and s["status"] == "Overdue"
    assert [(o["ref"], o["open"], o["status"]) for o in open_items] == [("DN-2", 300, "Overdue"), ("DN-3", 500, "Within time")]


def test_fully_paid_is_settled_and_overpayment_is_an_advance():
    summary, open_items = I.remittance_position([item("DN-1", 400, date(2026, 1, 1), date(2026, 1, 31))], {("INS-A", "NGN"): D(500)}, date(2026, 4, 1))
    assert summary[0]["status"] == "Settled" and summary[0]["unremitted"] == 0 and summary[0]["advance"] == 100 and open_items == []


def test_due_soon_and_insurer_with_payments_but_no_collections():
    summary, _ = I.remittance_position([item("DN-1", 400, date(2026, 1, 1), date(2026, 4, 5))], {}, date(2026, 4, 1))
    assert summary[0]["status"] == "Due soon" and summary[0]["overdue"] == 0
    only_paid, _ = I.remittance_position([], {("INS-B", "NGN"): D(50)}, date(2026, 4, 1))
    assert only_paid[0]["advance"] == 50 and only_paid[0]["status"] == "Settled"


def test_currencies_are_kept_apart():
    items = [item("DN-1", 100, date(2026, 1, 1), date(2026, 1, 31)), item("DN-2", 100, date(2026, 1, 1), date(2026, 1, 31), key=("INS-A", "USD"))]
    summary, _ = I.remittance_position(items, {("INS-A", "NGN"): D(100)}, date(2026, 3, 1))
    assert {(s["currency"], s["status"]) for s in summary} == {("NGN", "Settled"), ("USD", "Overdue")}


def test_penalty_floor_and_cap_penalty():
    assert I.late_penalty_floor(100000) == 500000 and I.late_penalty_floor(400000) == 800000
    assert I.cap_excess(15, 12.5) == D("2.5") and I.cap_excess(10, 12.5) == 0 and I.cap_excess(50, None) == 0
    assert I.cap_penalty_ceiling(1000000, D("2.5")) == D("125000.00")


def test_indemnity_requirement_and_expiry_status():
    assert I.required_indemnity(100000000) == 100000000 and I.required_indemnity(500000000) == 250000000
    assert I.expiry_status(None, date(2026, 1, 1)) == ("Not recorded", None)
    assert I.expiry_status(date(2026, 1, 10), date(2026, 1, 1), 60) == ("Due soon", 9)
    assert I.expiry_status(date(2026, 1, 1), date(2026, 1, 1))[0] == "Due soon" and I.expiry_status(date(2025, 12, 31), date(2026, 1, 1))[0] == "Expired"
    assert I.expiry_status(date(2027, 1, 1), date(2026, 1, 1))[0] == "Valid"


def test_group_totals_share_and_cumulative():
    rows = [{"c": "A", "p": 600}, {"c": "B", "p": 300}, {"c": "A", "p": 100}, {"c": None, "p": 0}]
    out = I.group_totals(rows, "c", ["p"])
    assert [(o["c"], o["p"], o["count"]) for o in out] == [("A", 700, 2), ("B", 300, 1), ("(none)", 0, 1)]
    assert (out[0]["share"], out[0]["cumulative"], out[1]["cumulative"]) == (70, 70, 100)
    assert I.group_totals([], "c", ["p"]) == []


def test_retention_counts_open_apart():
    r = I.retention([{"stage": "Renewed", "expected_premium": 300}, {"stage": "Lost", "expected_premium": 100}, {"stage": "Lapsed", "expected_premium": 100}, {"stage": "Quoted", "expected_premium": 999}])
    assert (r["renewed"], r["lost"], r["open"]) == (1, 2, 1) and r["rate_by_count"] == D("33.33") and r["rate_by_premium"] == 60
    assert I.retention([])["rate_by_count"] is None


def test_pct_change_and_weighted_days():
    assert I.pct(1, 3) == D("33.33") and I.pct(1, 0) is None
    assert I.change(150, 100) == 50 and I.change(50, 100) == -50 and I.change(5, 0) is None
    assert I.weighted_average_days([(100, 10), (300, 30)]) == 25 and I.weighted_average_days([]) is None
    assert [I.claim_age_bucket(n) for n in (0, 30, 31, 90, 91, 180, 181)] == ["0-30 days", "0-30 days", "31-90 days", "31-90 days", "91-180 days", "91-180 days", "Over 180 days"]
