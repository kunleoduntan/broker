import importlib
from datetime import date
from decimal import Decimal as D
from types import SimpleNamespace as NS

import pytest

from broker.velora_binding import coclaims as CO

R = lambda m: importlib.import_module(f"broker.broker_module.report.{m}.{m}")


def rows(*spec):
    return [NS(insurer=i, proportion=p, is_lead=lead) for i, p, lead in spec]


def test_sole_insurer_is_the_lead_and_nothing_flagged_defaults_to_the_largest_share():
    one = rows(("A", 100, 0)); CO.ensure_lead(one); assert one[0].is_lead == 1
    two = rows(("A", 40, 0), ("B", 60, 0)); CO.ensure_lead(two); assert [r.is_lead for r in two] == [0, 1]


def test_two_leads_or_wrong_total_is_refused():
    with pytest.raises(ValueError):
        CO.ensure_lead(rows(("A", 50, 1), ("B", 50, 1)))
    with pytest.raises(ValueError):
        CO.check_policy_panel(NS(insurers=rows(("A", 50, 1), ("B", 40, 0))))
    CO.check_policy_panel(NS(insurers=rows(("A", 50, 1), ("B", 50, 0))))


def claims():
    sh = lambda ins, lead, pct, claimed, assessed, settled: {"insurer": ins, "is_lead": lead, "share_pct": pct, "claimed_share": claimed, "assessed_amount": assessed,
                                                              "settled_amount": settled, "outstanding": assessed - settled, "share_status": "Assessed", "insurer_claim_no": ""}
    return [{"name": "C1", "policy": "P1", "status": "Part Settled", "notified_date": date(2026, 1, 1),
             "shares": [sh("AXA", 1, 60, 600, 480, 480), sh("LEAD", 0, 40, 400, 320, 0)]},
            {"name": "C2", "policy": "P2", "status": "Assessed", "notified_date": date(2026, 4, 1), "shares": [sh("AXA", 1, 100, 100, 100, 0)]},
            {"name": "C3", "policy": "P3", "status": "Settled", "notified_date": date(2026, 1, 1), "shares": [sh("AXA", 1, 50, 10, 10, 10), sh("ARM", 0, 50, 10, 10, 10)]}]


def test_coinsurance_claims_lists_each_insurer_of_open_co_insured_claims():
    out = R("coinsurance_claims").share_rows(claims(), date(2026, 4, 11))
    assert [(r["claim"], r["insurer"], r["role"]) for r in out] == [("C1", "AXA", "Lead"), ("C1", "LEAD", "Co-insurer")]
    assert sum(r["outstanding"] for r in out) == D(320)
    assert len(R("coinsurance_claims").share_rows(claims(), date(2026, 4, 11), only_co_insured=False, include_closed=True)) == 5


def test_claims_outstanding_by_insurer_ages_what_is_owed():
    out = R("claims_outstanding_by_insurer").by_insurer(claims(), date(2026, 4, 11))
    by = {r["insurer"]: r for r in out}
    assert by["LEAD"]["bucket_90_plus"] == D(320) and by["LEAD"]["total"] == D(320) and by["LEAD"]["oldest_days"] == 100
    assert by["AXA"]["bucket_0_30"] == D(100) and by["AXA"]["claims"] == 1       # C1 is settled for AXA; C3 is closed
    assert [r["insurer"] for r in R("claims_outstanding_by_insurer").by_insurer(claims(), date(2026, 4, 11), 91)] == ["LEAD"]


def test_co_insurance_schedule_splits_premium_and_commission_by_share():
    pol = {"name": "P1", "insured_name": "Zenith", "status": "Active", "gross_premium": 1_000_000, "sum_insured": 5_000_000,
           "insurers": [{"insurer": "AXA", "proportion": 60, "commission_rate": 10, "is_lead": 1, "insurer_policy_no": "AX-1"},
                        {"insurer": "LEAD", "proportion": 40, "commission_rate": 12.5, "is_lead": 0}]}
    sole = dict(pol, name="P2", insurers=[{"insurer": "AXA", "proportion": 100, "commission_rate": 10}])
    out = R("coinsurance_schedule").schedule_rows([pol, sole])
    assert [(r["insurer"], r["role"], r["premium_share"], r["commission"], r["net_premium"]) for r in out] == [
        ("AXA", "Lead", D(600000), D(60000), D(540000)), ("LEAD", "Co-insurer", D(400000), D(50000), D(350000))]
    assert out[0]["insurer_policy_no"] == "AX-1" and out[0]["sum_insured_share"] == D(3000000)
    assert len(R("coinsurance_schedule").schedule_rows([pol, sole], only_co_insured=False)) == 3
    assert [r["insurer"] for r in R("coinsurance_schedule").schedule_rows([pol], lead_only=True)] == ["AXA"]


def test_co_broker_balances_come_from_every_ledger_entry():
    out = R("co_broker_statement").balances([{"party": "S1", "credit": 100000, "debit": 30000}, {"party": "S2", "credit": 5000, "debit": 5000}], {"S1": "Co-Broker One"})
    assert out[0] == {"co_broker": "Co-Broker One", "credited": D(100000), "debited": D(30000), "balance": D(70000)} and out[1]["balance"] == 0


def test_commission_choice_resolves_return_then_policy_then_settings():
    from broker.velora_binding.documents import clawback_mode
    KEEP, BACK = "Do not return commission", "Return unexpired commission"
    assert clawback_mode(None, None, None) == "none"                      # nothing set: commission is kept
    assert clawback_mode(None, "Use Broker Settings", BACK) == "full"     # the policy defers to settings
    assert clawback_mode(None, KEEP, BACK) == "none" and clawback_mode(None, BACK, KEEP) == "full"   # the policy wins over settings
    assert clawback_mode("none", BACK, BACK) == "none" and clawback_mode("full", KEEP, KEEP) == "full"  # the return wins over both


def test_receipt_account_comes_from_settings():
    from broker.velora_binding.documents import resolve_receipt_account as pick
    rows = [{"method": "Bank Transfer", "account": "BANK1", "is_default": 1}, {"method": "Cash", "account": "CASH1", "is_default": 0}]
    assert pick(rows, "Cash") == "CASH1" and pick(rows, "Card") == "BANK1" and pick(rows, "Cash", "BANK1") == "BANK1"
    for bad in (lambda: pick(rows, "Cash", "OTHER"), lambda: pick([], "Cash"), lambda: pick([{"method": "Cash", "account": "C"}], "Card")):
        with pytest.raises(ValueError):
            bad()
