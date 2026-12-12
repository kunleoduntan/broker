from datetime import date
from decimal import Decimal as D
from types import SimpleNamespace as NS
import pytest

from broker.engine import legs as L
from broker.engine.money import ValidationError
from broker.engine.premium import PartyRef
from broker.engine.recognition import reduce_pending
from broker.engine.roles import required_roles
from broker.velora_binding import documents as DOC, releases as R
from broker.velora_binding.reports import commission_statement_rows
from conftest import single


def test_reduce_pending_latest_first_and_excess():
    new, ex = reduce_pending([D(10), D(10), D(10)], D(15))
    assert new == [D(10), D(5), D(0)] and ex == 0
    new, ex = reduce_pending([D(10), D(10)], D(25))
    assert new == [D(0), D(0)] and ex == D(5)
    with pytest.raises(ValidationError):
        reduce_pending([D(1)], D(-1))


def test_release_plan_matches_deferral_and_return_reduces_it(ng, opts):
    from broker.engine.premium import compute_premium
    inp = single("1200000", "10")
    res = compute_premium(inp, ng, opts)
    dn = L.debit_note_posting("DN", inp, res, opts, "NGN", date(2026, 1, 1), date(2026, 12, 31))
    plans = R.plan_releases(dn.deferrals, "daily")
    assert plans and sum(l["amount"] for l in plans[0]["lines"]) == plans[0]["total"]
    # half the premium returned: the deferred reversal comes off the pending lines
    refund, _, _ = L.return_premium_posting("RP", inp, D("600000"), date(2026, 7, 1), ng, opts, "NGN")
    rev = L.deferred_reversals(refund)["commission_deferred"]
    lines = [{"status": "Pending", "amount": l["amount"]} for l in plans[0]["lines"]]
    lines, excess = R.apply_return(lines, rev)
    assert excess == 0
    assert sum(l["amount"] for l in lines) == plans[0]["total"] - rev


def test_released_lines_are_not_touched():
    lines = [{"status": "Posted", "amount": D(5)}, {"status": "Pending", "amount": D(5)}]
    lines, excess = R.apply_return(lines, D(8))
    assert lines[0]["amount"] == D(5) and lines[1]["amount"] == 0 and excess == D(3)


def test_due_lines():
    lines = [{"status": "Pending", "release_date": date(2026, 1, 31), "amount": D(1)},
             {"status": "Pending", "release_date": date(2026, 3, 31), "amount": D(0)},
             {"status": "Posted", "release_date": date(2026, 1, 1), "amount": D(1)}]
    got = R.due_lines(lines, date(2026, 3, 31))
    assert [g["zero"] for g in got] == [False, True]


def test_transfer_and_claim_postings():
    t = L.transfer_posting("X", "1", date(2026, 1, 31), "NGN", "commission_deferred", "commission_income", D("5"))
    assert t.total("Dr") == t.total("Cr") == D(5)
    c = L.claim_settlement_posting("CS", date(2026, 1, 5), "NGN", PartyRef("customer", "I"), PartyRef("supplier", "AXA"), D(900))
    assert {(l.role, l.side) for l in c.legs} == {("claims_due_from_insurer", "Dr"), ("claims_payable_to_insured", "Cr")}
    with pytest.raises(ValidationError):
        L.claim_settlement_posting("CS", date(2026, 1, 5), "NGN", PartyRef("supplier", "I"), PartyRef("supplier", "AXA"), D(1))


def test_claims_roles_required_and_optional(ng, opts):
    assert "claims_due_from_insurer" in required_roles(ng, opts)
    assert "claims_due_from_insurer" not in required_roles(ng, opts, uses_claims=False)


def test_account_period_rules():
    v = DOC.validate_account_period
    v("quarterly_account", date(2026, 1, 1), date(2026, 3, 31))
    with pytest.raises(ValidationError):
        v("quarterly_account", date(2026, 1, 15), date(2026, 3, 31))
    v("per_placement_statement", date(2026, 1, 15), date(2026, 2, 10))
    with pytest.raises(ValidationError):
        v("per_placement_statement", date(2026, 2, 1), date(2026, 2, 28), [(date(2026, 1, 15), date(2026, 2, 10))])


def test_reinsurance_doc_mapping():
    doc = NS(cedant="C", placement_id="P1", period_start=date(2026, 1, 1), period_end=date(2026, 3, 31), premium="1000",
             return_premium="0", claims_paid="100", ceding_commission_rate="10",
             reinsurers=[NS(reinsurer="R1", signed_line="60", brokerage_rate="10"), NS(reinsurer="R2", signed_line="40", brokerage_rate="10")])
    from broker.engine.reinsurance import compute_reinsurance_account
    res = compute_reinsurance_account(DOC.reinsurance_input_from(doc), DOC.PolicyOptions() if hasattr(DOC, "PolicyOptions") else __import__("broker.engine.policy", fromlist=["PolicyOptions"]).PolicyOptions())
    assert res.cedant_balance == D("800.00") and len(res.reinsurers) == 2


def test_commission_statement_rows():
    z = lambda d, c: {"debit": D(d), "credit": D(c)}
    rows = commission_statement_rows({"commission_deferred": z(0, 1000)},
                                     {"commission_deferred": z(300, 500), "commission_income": z(0, 300)})
    d = {r["item"]: r for r in rows}
    assert d["Deferred commission"]["closing"] == D(1200) and d["Commission earned"]["added"] == D(300)


def test_workspace_still_fits():
    from broker import setup as S
    assert len(S.workspace_widgets()) <= 30


def test_premium_register_and_vat_schedule():
    from broker.velora_binding.registers import premium_register, vat_schedule
    dns = [dict(name="DN1", posting_date=date(2026, 1, 5), class_code="motor", gross_premium="1000", commission_total="100",
                tax_on_commission="7.5", admin_fee_total="10", tax_on_admin_fee="0.75", levy_total="1"),
           dict(name="DN2", posting_date=date(2026, 1, 20), class_code="motor", gross_premium="500", commission_total="50",
                tax_on_commission="3.75", admin_fee_total="0", tax_on_admin_fee="0", levy_total="0.5")]
    rps = [dict(posting_date=date(2026, 2, 3), debit_note="DN1", return_gross="400", commission_returned="40", tax_returned="3")]
    rows = premium_register(dns, rps, {"DN1": "motor", "DN2": "motor"})
    jan = next(r for r in rows if r["month"] == "2026-01"); feb = next(r for r in rows if r["month"] == "2026-02")
    assert jan["gross"] == D(1500) and jan["commission"] == D(150) and jan["vat_commission"] == D("11.25")
    assert feb["returned"] == D(400) and feb["net_premium_written"] == D(-400) and feb["commission"] == D(-40)
    v = vat_schedule(rows)
    assert [r["month"] for r in v] == ["2026-01", "2026-02"]
    assert v[0]["total_output_vat"] == D("12.00") and v[1]["total_output_vat"] == D(-3)


def test_workflow_templates_and_my_work():
    from broker import workflow_templates as W, setup as S
    t = W.templates()
    assert {x["doctype"] for x in t} == set(W.APPROVAL_DOCTYPES)
    assert all(x["enabled"] is False and x["state_field"] == "approval_status" for x in t)
    assert all(tr["prevent_self_approval"] for x in t for tr in x["transitions"] if tr["action"] in ("Approve", "Reject"))
    assert len(S.my_work_widgets()) <= 30


def test_approval_field_present_on_documents():
    import json
    for dt in ("debit_note", "return_premium", "reinsurance_account", "claim_settlement_note"):
        d = json.load(open(f"broker/broker_module/doctype/{dt}/{dt}.json"))
        f = next(x for x in d["fields"] if x["fieldname"] == "approval_status")
        assert f["options"] == ["Pending", "Approved", "Rejected"] and d["is_submittable"]
