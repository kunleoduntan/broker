from datetime import date, timedelta
from decimal import Decimal as D

import pytest

from broker.velora_binding import service as SV

TODAY = date(2026, 6, 15)


def opp(**kw):
    base = {"stage": "Lead", "prospect": "P1", "prospect_name": "Acme", "expected_premium": 1000000, "expected_commission_rate": 10, "opened_on": date(2026, 6, 1)}
    base.update(kw)
    return base


# ---------------------------------------------------------------- pipeline
def test_probability_follows_the_stage_unless_typed_and_won_lost_are_fixed():
    assert SV.probability_for("Quoting", None) == 50 and SV.probability_for("Quoting", "") == 50
    assert SV.probability_for("Quoting", 30) == 30
    assert SV.probability_for("Won", 20) == 100 and SV.probability_for("Lost", 90) == 0


def test_amounts_are_exact_to_the_kobo():
    a = SV.pipeline_amounts("1000000.55", 12.5, 65)
    assert a["expected_commission"] == D("125000.07") and a["weighted_premium"] == D("650000.36") and a["weighted_commission"] == D("81250.05")
    assert SV.pipeline_amounts(None, None, None) == {"expected_commission": D("0.00"), "weighted_premium": D("0.00"), "weighted_commission": D("0.00")}


@pytest.mark.parametrize("change,fragment", [
    ({"stage": "Nope"}, "Choose a stage"), ({"prospect": None, "prospect_name": " "}, "Name the prospect"), ({"probability": 101}, "between 0 and 100"),
    ({"expected_premium": -1}, "cannot be negative"), ({"expected_commission_rate": 120}, "commission rate"),
    ({"stage": "Lost"}, "why the business was lost"), ({"stage": "Won"}, "date the business was won"),
    ({"stage": "Proposal Sent"}, "next step date"), ({"expected_close": date(2026, 5, 1)}, "before the opportunity was opened"),
])
def test_opportunity_rules(change, fragment):
    assert fragment in " ".join(SV.check_opportunity(opp(**change)))


def test_a_good_opportunity_passes():
    assert SV.check_opportunity(opp()) == []
    assert SV.check_opportunity(opp(stage="Lost", lost_reason="Price")) == []
    assert SV.check_opportunity(opp(stage="Won", won_on=TODAY)) == []
    assert SV.check_opportunity(opp(stage="Negotiation", next_step_date=TODAY)) == []


def test_pipeline_summary_counts_and_weights_by_stage():
    rows = SV.pipeline_summary([opp(), opp(stage="Quoting", expected_premium=2000000), opp(stage="Quoting", probability=100, expected_premium=1000000), opp(stage="Lost", expected_premium=5)])
    by = {r["stage"]: r for r in rows}
    assert [r["stage"] for r in rows] == ["Lead", "Contacted", "Needs Analysed", "Quoting", "Proposal Sent", "Negotiation", "Lost"]
    assert by["Lead"]["weighted"] == D("100000.00") and by["Quoting"]["count"] == 2
    assert by["Quoting"]["weighted"] == D("2000000.00") and by["Quoting"]["weighted_commission"] == D("200000.00") and by["Lost"]["weighted"] == D("0.00")


def test_win_loss_ignores_open_business_and_reports_the_rate():
    rows = SV.win_loss([opp(stage="Won", source="Referral"), opp(stage="Won", source="Referral"), opp(stage="Lost", source="Referral"), opp(stage="Lost", source="Tender"), opp(source="Tender")])
    by = {r["group"]: r for r in rows}
    assert by["Referral"]["win_rate"] == 66.7 and by["Tender"]["win_rate"] == 0.0 and sum(r["won"] + r["lost"] for r in rows) == 4
    assert SV.win_loss([opp(stage="Lost", lost_reason=None)], "lost_reason")[0]["group"] == "Not recorded"


def test_stale_opportunities():
    rows = SV.stale_opportunities([opp(next_step_date=date(2026, 6, 10)), opp(opened_on=date(2026, 5, 1)), opp(stage="Won"), opp(opened_on=date(2026, 6, 14))], TODAY)
    assert [r["days"] for r in rows] == [45, 5] and "due 2026-06-10" in rows[1]["issue"] and "Untouched" in rows[0]["issue"]


# ---------------------------------------------------------------- complaints
def clock(received, ack=None, res=None, status="Open", today=TODAY, **kw):
    return SV.complaint_clock(received, ack, res, status, today, **kw)


def test_clock_dates_and_lateness():
    c = clock(date(2026, 6, 1))
    assert c["acknowledge_due"] == date(2026, 6, 3) and c["resolve_due"] == date(2026, 6, 11) and c["days_open"] == 14 and c["ack_overdue"] and c["resolve_overdue"]
    c = clock(date(2026, 6, 14), ack=date(2026, 6, 15), status="Acknowledged")
    assert not c["ack_overdue"] and not c["resolve_overdue"] and c["days_open"] == 1
    assert clock(date(2026, 6, 1), ack=date(2026, 6, 5), status="Acknowledged")["ack_overdue"]            # acknowledged, but late
    assert clock(date(2026, 6, 1), ack=date(2026, 6, 2), res=date(2026, 6, 9), status="Resolved")["met_target"] is True
    late = clock(date(2026, 6, 1), ack=date(2026, 6, 2), res=date(2026, 6, 13), status="Closed")
    assert late["met_target"] is False and late["days_open"] == 12 and late["resolve_overdue"]          # the clock stops on the resolve date
    assert clock(None)["days_open"] is None


def test_targets_come_from_settings():
    c = clock(date(2026, 6, 1), ack_days=5, resolve_days=30)
    assert c["acknowledge_due"] == date(2026, 6, 6) and c["resolve_due"] == date(2026, 7, 1) and not c["resolve_overdue"]


def complaint(**kw):
    base = {"received_on": date(2026, 6, 1), "status": "Open"}
    base.update(kw)
    return base


@pytest.mark.parametrize("change,fragment", [
    ({"received_on": None}, "date the complaint was received"), ({"acknowledged_on": date(2026, 5, 1)}, "acknowledged before it was received"),
    ({"resolved_on": date(2026, 5, 1)}, "resolved before it was received"), ({"acknowledged_on": date(2026, 6, 5), "resolved_on": date(2026, 6, 3)}, "before it was acknowledged"),
    ({"status": "Investigating"}, "date the complaint was acknowledged"),
    ({"status": "Resolved", "acknowledged_on": date(2026, 6, 2)}, "how the complaint was resolved"),
    ({"status": "Resolved", "acknowledged_on": date(2026, 6, 2), "resolution": "Paid"}, "date it was resolved"),
    ({"status": "Resolved", "acknowledged_on": date(2026, 6, 2), "resolution": "Paid", "resolved_on": date(2026, 6, 4)}, "root cause"),
    ({"status": "Closed", "acknowledged_on": date(2026, 6, 2), "resolution": "Paid", "resolved_on": date(2026, 6, 4), "root_cause": "x", "complainant_satisfied": "Not Asked"}, "satisfied"),
    ({"escalated_to_regulator": 1}, "regulator's reference"), ({"status": "Escalated", "acknowledged_on": date(2026, 6, 2)}, "named owner"),
])
def test_complaint_rules(change, fragment):
    assert fragment in " ".join(SV.check_complaint(complaint(**change)))


def test_a_properly_closed_complaint_passes():
    c = complaint(status="Closed", acknowledged_on=date(2026, 6, 2), resolution="Refunded", resolved_on=date(2026, 6, 4), root_cause="Wrong rate", complainant_satisfied="Yes")
    assert SV.check_complaint(c) == []


def test_ageing_buckets_and_only_open_complaints_count():
    rows = SV.complaint_ageing([complaint(received_on=TODAY - timedelta(days=3), severity="High"), complaint(received_on=TODAY - timedelta(days=20), severity="Low"),
                                complaint(received_on=TODAY - timedelta(days=90), severity="Medium"), complaint(status="Closed", received_on=TODAY - timedelta(days=90))], TODAY)
    by = {r["bucket"]: r for r in rows}
    assert by["0-7 days"]["High"] == 1 and by["15-30 days"]["Low"] == 1 and by["Over 60 days"]["Medium"] == 1 and sum(r["total"] for r in rows) == 3
    assert by["0-7 days"]["late"] == 0 and by["15-30 days"]["late"] == 1 and SV.ageing_bucket(7) == "0-7 days" and SV.ageing_bucket(8) == "8-14 days"


# ---------------------------------------------------------------- follow-up
def test_followup_state():
    assert SV.followup_state("Open", TODAY - timedelta(days=1), TODAY) == "Overdue"
    assert SV.followup_state("Open", TODAY, TODAY) == "Due today" and SV.followup_state("Open", TODAY + timedelta(days=1), TODAY) == "Upcoming"
    assert SV.followup_state("Done", TODAY - timedelta(days=9), TODAY) == "Done" and SV.followup_state("Open", None, TODAY) == "No date"


def test_followup_rules():
    ok = {"subject": "Call", "due_date": TODAY, "status": "Open"}
    assert SV.check_followup(ok) == []
    assert "Say what" in " ".join(SV.check_followup({**ok, "subject": " "})) and "due date" in " ".join(SV.check_followup({**ok, "due_date": None}))
    assert "completed" in " ".join(SV.check_followup({**ok, "status": "Done"}))
    assert "Name the record" in " ".join(SV.check_followup({**ok, "related_to": "Policy"}))
    assert SV.check_followup({**ok, "related_to": "Policy", "related_name": "POL-1"}) == []
