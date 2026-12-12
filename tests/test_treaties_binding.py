from datetime import date
from decimal import Decimal as D
from types import SimpleNamespace as NS

import pytest

from broker.engine import PartyRef, ValidationError, reinsurance_recovery_posting
from broker.velora_binding import treaties as T


def row(reinsurer, written, layer=0, status="Quoted", brokerage=10, signed=0):
    return NS(reinsurer=reinsurer, written_line=written, layer_no=layer, status=status, brokerage_rate=brokerage, signed_line=signed)


def xl_treaty(reinsurers):
    return NS(treaty_type="Excess of Loss", period_start=date(2026, 1, 1), period_end=date(2026, 12, 31), estimated_subject_premium=0,
              layers=[NS(layer_no=1, excess=5_000_000, limit=10_000_000, rate_on_line=20, premium=0, reinstatements="100,100"),
                      NS(layer_no=2, excess=15_000_000, limit=15_000_000, rate_on_line=0, premium=1_500_000, reinstatements="")],
              reinsurers=reinsurers, cession_percent=0, retention=0, surplus_lines=0, stop_loss_limit=0, stop_loss_attachment=0, ceding_commission_rate=0)


def qs_treaty(reinsurers, pct=40, cc=30):
    return NS(treaty_type="Quota Share", period_start=date(2026, 1, 1), period_end=date(2026, 12, 31), cession_percent=pct, ceding_commission_rate=cc,
              layers=[], reinsurers=reinsurers, retention=0, surplus_lines=0, estimated_subject_premium=0, stop_loss_limit=0, stop_loss_attachment=0)


def test_reinstatement_text_parses_and_rejects_nonsense():
    assert T.parse_reinstatements("100, 50") == [D(100), D(50)] and T.parse_reinstatements("") == [] and T.parse_reinstatements(None) == []
    with pytest.raises(ValidationError):
        T.parse_reinstatements("100,abc")
    with pytest.raises(ValidationError):
        T.parse_reinstatements("150")


def test_layer_premium_uses_the_amount_or_the_rate_on_line():
    assert T.layer_premium(NS(limit=10_000_000, rate_on_line=20, premium=0)) == D("2000000.00")
    assert T.layer_premium(NS(limit=10_000_000, rate_on_line=20, premium=1_800_000)) == D(1_800_000)


def test_panel_signs_down_each_layer_separately_and_declined_lines_carry_nothing():
    rows = [row("A", 60, 1), row("B", 60, 1), row("C", 40, 2), row("D", 30, 2, status="Declined")]
    placed = T.sign_panel(rows)
    assert [r.signed_line for r in rows[:2]] == [50.0, 50.0] and rows[2].signed_line == 40.0 and rows[3].signed_line == 0
    assert placed == {1: D(120), 2: D(40)} or placed[1] == 100
    t = xl_treaty(rows)
    assert T.placed_percent(t, {1: D(100), 2: D(40)}) == 40


def test_a_layered_treaty_with_an_empty_layer_is_not_placed():
    t = xl_treaty([row("A", 100, 1)])
    placed = T.sign_panel(t.reinsurers)
    assert T.placed_percent(t, placed) == 0


def test_terms_checks():
    T.check_treaty_terms(xl_treaty([row("A", 100, 1), row("B", 100, 2)]))
    with pytest.raises(ValidationError):
        T.check_treaty_terms(xl_treaty([row("A", 100, 3)]))
    with pytest.raises(ValidationError):
        T.check_treaty_terms(xl_treaty([row("A", 50, 1), row("A", 50, 1)]))
    with pytest.raises(ValidationError):
        T.check_treaty_terms(qs_treaty([row("A", 100, 1)]))
    with pytest.raises(ValidationError):
        T.check_treaty_terms(qs_treaty([row("A", 100)], pct=0))
    overlapping = xl_treaty([])
    overlapping.layers[1].excess = 10_000_000
    with pytest.raises(ValidationError):
        T.check_treaty_terms(overlapping)


def test_security_messages():
    today = date(2026, 6, 1)
    ok = {"status": "Approved", "approved_until": date(2027, 1, 1), "maximum_line": 25}
    assert T.security_message(ok, today, "Block", D(20)) == ""
    assert "above its maximum" in T.security_message(ok, today, "Block", D(30))
    assert "no Reinsurer Security" in T.security_message(None, today, "Warn")
    assert "expired" in T.security_message({**ok, "approved_until": date(2026, 5, 1)}, today, "Warn")
    assert "Suspended" in T.security_message({**ok, "status": "Suspended"}, today, "Warn")
    assert T.security_message(None, today, "Off") == ""


def test_panel_security_problems_skip_declined_lines():
    rows = [row("A", 50, signed=50), row("B", 50, signed=50, status="Declined")]
    out = T.panel_security_problems(rows, {"A": {"status": "Approved", "approved_until": None}}, date(2026, 1, 1), "Warn")
    assert out == []
    assert T.panel_security_problems([rows[0]], {}, date(2026, 1, 1), "Warn") == ["A has no Reinsurer Security record"]


def fac(written, ceded=60):
    return NS(sum_insured=100_000_000, premium=1_000_000, ceded_percent=ceded, ceding_commission_rate=20,
              reinsurers=[row(f"R{i}", w, brokerage=b) for i, (w, b) in enumerate(written)])


def test_fully_placed_slip_prices_as_the_engine_does():
    r = T.compute_facultative(fac([(60, 10), (40, 12.5)]))
    assert r["placed_percent"] == 100 and r["unplaced_percent"] == 0
    assert r["ceded_premium"] == D(600_000) and r["brokerage_total"] == D(52_800) and r["net_due_from_cedant"] == D(480_000)


def test_oversubscribed_slip_signs_down_and_still_prices_at_100():
    p = fac([(60, 10), (60, 10)])
    r = T.compute_facultative(p)
    assert [x.signed_line for x in p.reinsurers] == [50.0, 50.0] and r["placed_percent"] == 100 and r["ceded_premium"] == D(600_000)


def test_part_placed_slip_is_priced_on_what_is_placed():
    r = T.compute_facultative(fac([(50, 10)]))
    assert r["placed_percent"] == 50 and r["unplaced_percent"] == 50
    assert r["ceded_premium"] == D(300_000) and r["ceded_sum_insured"] == D(30_000_000)
    assert sum(x["premium"] for x in r["rows"]) == r["ceded_premium"]


def test_empty_slip_prices_nothing():
    r = T.compute_facultative(fac([]))
    assert r["placed_percent"] == 0 and r["ceded_premium"] == 0 and r["rows"] == []


def test_quota_share_recovery_is_shared_by_line():
    t = qs_treaty([row("A", 60), row("B", 40)])
    res = T.compute_recovery(NS(gross_loss=1_000_000, risk_sum_insured=0), treaty=t)
    assert res["recovery_total"] == D(400_000) and res["cedant_share"] == D(600_000)
    assert [(s["reinsurer"], s["amount"]) for s in res["shares"]] == [("A", D(240_000)), ("B", D(160_000))]


def test_surplus_recovery_uses_the_cession_of_the_risk():
    t = NS(treaty_type="Surplus", retention=10_000_000, surplus_lines=4, ceding_commission_rate=0, layers=[], reinsurers=[row("A", 100)],
           cession_percent=0, estimated_subject_premium=0, stop_loss_limit=0, stop_loss_attachment=0)
    res = T.compute_recovery(NS(gross_loss=5_000_000, risk_sum_insured=50_000_000), treaty=t)
    assert res["recovery_total"] == D(4_000_000)
    with pytest.raises(ValidationError):
        T.compute_recovery(NS(gross_loss=5_000_000, risk_sum_insured=0), treaty=t)


def test_xl_recovery_goes_up_the_tower_by_layer_with_reinstatement_and_panel_shares():
    t = xl_treaty([row("A", 60, 1), row("B", 40, 1), row("C", 100, 2)])
    res = T.compute_recovery(NS(gross_loss=20_000_000, risk_sum_insured=0), treaty=t)
    assert [(l["layer_no"], l["recovery"]) for l in res["layers"]] == [(1, D(10_000_000)), (2, D(5_000_000))]
    assert res["recovery_total"] == D(15_000_000) and res["cedant_share"] == D(5_000_000)
    assert res["reinstatement_premium"] == D(2_000_000)       # layer 1 premium 2m, one limit reinstated at 100%
    assert [(s["reinsurer"], s["layer_no"], s["amount"]) for s in res["shares"]] == [("A", 1, D(6_000_000)), ("B", 1, D(4_000_000)), ("C", 2, D(5_000_000))]
    assert sum(s["amount"] for s in res["shares"]) == res["recovery_total"]


def test_xl_second_loss_respects_what_the_layer_has_already_paid():
    t = xl_treaty([row("A", 100, 1), row("C", 100, 2)])
    res = T.compute_recovery(NS(gross_loss=15_000_000, risk_sum_insured=0), treaty=t, prior_by_layer={1: D(25_000_000)})
    assert res["layers"][0]["recovery"] == D(5_000_000)        # only 5m of the 30m annual capacity is left
    assert res["layers"][1]["recovery"] == 0


def test_xl_layer_without_reinsurers_is_refused():
    t = xl_treaty([row("A", 100, 1)])
    with pytest.raises(ValidationError):
        T.compute_recovery(NS(gross_loss=20_000_000, risk_sum_insured=0), treaty=t)


def test_stop_loss_recovery():
    t = NS(treaty_type="Stop Loss", estimated_subject_premium=100_000_000, stop_loss_attachment=80, stop_loss_limit=20, layers=[],
           reinsurers=[row("A", 100)], cession_percent=0, retention=0, surplus_lines=0, ceding_commission_rate=0)
    res = T.compute_recovery(NS(gross_loss=105_000_000, risk_sum_insured=0), treaty=t)
    assert res["recovery_total"] == D(20_000_000) and res["cedant_share"] == D(85_000_000)


def test_recovery_needs_a_source_and_a_positive_loss():
    with pytest.raises(ValidationError):
        T.compute_recovery(NS(gross_loss=1, risk_sum_insured=0))
    with pytest.raises(ValidationError):
        T.compute_recovery(NS(gross_loss=0, risk_sum_insured=0), treaty=qs_treaty([row("A", 100)]))


def test_fac_recovery_uses_placed_share():
    p = fac([(50, 10)])
    p.status = "Bound"
    res = T.compute_recovery(NS(gross_loss=10_000_000, risk_sum_insured=0), fac=p)
    assert res["recovery_total"] == D(3_000_000)      # 60% ceded x 50% placed


def test_account_figures_proportional_takes_bordereaux_and_recoveries():
    t = qs_treaty([row("A", 60, brokerage=10), row("B", 40, brokerage=12.5)])
    figs = T.account_figures(t, 0, [{"kind": "Premium", "ceded_premium": 4_000_000, "ceded_return": 100_000, "ceded_paid": 0},
                                    {"kind": "Claims", "ceded_premium": 0, "ceded_return": 0, "ceded_paid": 500_000}],
                             [{"recovery_total": 400_000, "reinstatement_premium": 0}])
    assert (figs["premium"], figs["return_premium"], figs["claims_paid"], figs["ceding_commission_rate"]) == (D(4_000_000), D(100_000), D(900_000), D(30))
    assert [r["reinsurer"] for r in figs["reinsurers"]] == ["A", "B"]


def test_account_figures_xl_takes_only_reinstatement_premium_and_the_layer_panel():
    t = xl_treaty([row("A", 100, 1), row("C", 100, 2)])
    figs = T.account_figures(t, 2, [], [{"recovery_total": 5_000_000, "reinstatement_premium": 0}])
    assert figs["premium"] == 0 and figs["claims_paid"] == D(5_000_000) and [r["reinsurer"] for r in figs["reinsurers"]] == ["C"]
    figs1 = T.account_figures(t, 1, [], [{"recovery_total": 10_000_000, "reinstatement_premium": 2_000_000}])
    assert figs1["premium"] == D(2_000_000)


def test_bordereau_line_figures():
    qs = qs_treaty([row("A", 100)])
    f = T.bordereau_line_figures(qs, NS(sum_insured=0, premium=1_000_000, return_premium=50_000, paid=200_000))
    assert (f["ceded_premium"], f["ceded_return"], f["ceded_paid"]) == (D(400_000), D(20_000), D(80_000))
    sp = NS(treaty_type="Surplus", retention=10_000_000, surplus_lines=4)
    f2 = T.bordereau_line_figures(sp, NS(sum_insured=50_000_000, premium=1_000_000, return_premium=0, paid=0))
    assert f2["ceded_premium"] == D(800_000) and f2["cession_percent"] == D("80.000000")
    f3 = T.bordereau_line_figures(xl_treaty([]), NS(sum_insured=1, premium=1, return_premium=0, paid=0))
    assert f3["ceded_premium"] == 0


def test_recovery_posting_balances_and_names_both_sides():
    p = reinsurance_recovery_posting("RREC-1", PartyRef("customer", "CED"), [(PartyRef("supplier", "A"), D(240_000)), (PartyRef("supplier", "B"), D(160_000)), (PartyRef("supplier", "Z"), D(0))],
                                     date(2026, 3, 1), "NGN")
    assert {l.role for l in p.legs} == {"claims_due_from_insurer", "claims_payable_to_insured"}
    drs = [l for l in p.legs if l.side == "Dr"]
    assert [l.amount for l in drs] == [D(240_000), D(160_000)] and [l.amount for l in p.legs if l.side == "Cr"] == [D(400_000)]
    with pytest.raises(ValidationError):
        reinsurance_recovery_posting("X", PartyRef("customer", "C"), [], date(2026, 3, 1), "NGN")
    with pytest.raises(ValidationError):
        reinsurance_recovery_posting("X", PartyRef("supplier", "C"), [(PartyRef("supplier", "A"), D(1))], date(2026, 3, 1), "NGN")


# report row builders ------------------------------------------------------------

def test_treaty_performance_uses_layer_premium_plus_reinstatement():
    import importlib
    m = importlib.import_module("broker.broker_module.report.treaty_performance.treaty_performance")
    t = {"treaty_type": "Excess of Loss", "layer_premium_total": 3_500_000, "adjusted_premium": 0, "deposit_premium": 0, "use_sliding_scale": 0, "ceding_commission_rate": 0,
         "provisional_loss_ratio": 0, "slide": 1, "min_commission": 0, "max_commission": 0, "profit_commission_rate": 0, "management_expense_rate": 0}
    f = m.figures(t, [], [{"recovery_total": 10_000_000, "reinstatement_premium": 2_000_000}])
    assert f["ceded_premium"] == 5_500_000 and f["claims"] == 10_000_000 and f["loss_ratio"] == pytest.approx(181.82)


def test_treaty_performance_sliding_scale_and_profit_commission():
    import importlib
    m = importlib.import_module("broker.broker_module.report.treaty_performance.treaty_performance")
    t = {"treaty_type": "Quota Share", "use_sliding_scale": 1, "ceding_commission_rate": 25, "provisional_loss_ratio": 60, "slide": 1, "min_commission": 20, "max_commission": 35,
         "profit_commission_rate": 20, "management_expense_rate": 5, "adjusted_premium": 0, "deposit_premium": 0}
    f = m.figures(t, [{"kind": "Premium", "total_ceded_premium": 1000, "total_ceded_return": 0, "total_ceded_paid": 0}, {"kind": "Claims", "total_ceded_premium": 0, "total_ceded_return": 0, "total_ceded_paid": 400}], [])
    assert f["loss_ratio"] == 40 and f["commission_rate"] == 35        # 25 + (60 - 40) capped at 35
    assert f["profit_commission"] == pytest.approx(0.2 * (1000 - 350 - 400 - 50))


def test_layer_capacity_rows():
    import importlib
    m = importlib.import_module("broker.broker_module.report.layer_capacity.layer_capacity")
    t = {"name": "T1", "treaty_name": "XL", "currency": "NGN", "status": "Bound", "layers": [{"layer_no": 1, "excess": 5_000_000, "limit": 10_000_000, "reinstatements": "100,100"}]}
    rows = m.rows_for([t], {("T1", 1): D(23_000_000)}, {("T1", 1): D(4_000_000)})
    r = rows[0]
    assert r["capacity"] == 30_000_000 and r["capacity_left"] == 7_000_000 and r["used_percent"] == 76.67
    assert r["reinstatements_used"] == 2.0 and r["reinstatement_premium"] == 4_000_000


def test_renewal_diary_and_security_expiry_rows():
    import importlib
    d = importlib.import_module("broker.broker_module.report.treaty_renewal_diary.treaty_renewal_diary")
    today = date(2026, 6, 1)
    ts = [{"name": "A", "treaty_name": "A", "cedant": "C", "treaty_type": "Quota Share", "period_end": date(2026, 6, 20), "status": "Bound", "placed_percent": 100},
          {"name": "B", "treaty_name": "B", "cedant": "C", "treaty_type": "Quota Share", "period_end": date(2027, 1, 1), "status": "Bound", "placed_percent": 100},
          {"name": "C", "treaty_name": "C", "cedant": "C", "treaty_type": "Quota Share", "period_end": date(2026, 5, 20), "status": "Expired", "placed_percent": 100},
          {"name": "D", "treaty_name": "D", "cedant": "C", "treaty_type": "Quota Share", "period_end": date(2026, 6, 20), "status": "Draft", "placed_percent": 0}]
    rows = d.rows_for(ts, today, 90)
    assert [(r["treaty"], r["stage"]) for r in rows] == [("C", "Expired"), ("A", "Due now")]
    s = importlib.import_module("broker.broker_module.report.reinsurer_security_expiry.reinsurer_security_expiry")
    recs = [{"reinsurer": "R1", "status": "Approved", "rating_agency": "AM Best", "rating": "A", "approved_until": date(2026, 6, 15)},
            {"reinsurer": "R2", "status": "Approved", "rating_agency": "", "rating": "", "approved_until": date(2027, 6, 15)},
            {"reinsurer": "R3", "status": "Suspended", "rating_agency": "", "rating": "", "approved_until": None},
            {"reinsurer": "R4", "status": "Approved", "rating_agency": "", "rating": "", "approved_until": date(2026, 1, 1)}]
    out = s.rows_for(recs, today, 90)
    assert [(r["reinsurer"], r["issue"]) for r in out] == [("R4", "Expired"), ("R1", "Expires soon"), ("R3", "Status is Suspended")]


def test_premium_register_and_balances_and_brokerage_rows():
    import importlib
    pr = importlib.import_module("broker.broker_module.report.reinsurance_premium_register.reinsurance_premium_register")
    rows = pr.rows_for([{"name": "B1", "treaty": "T1", "cedant": "C", "kind": "Premium", "period_start": date(2026, 1, 1), "period_end": date(2026, 3, 31), "total_premium": 100, "total_ceded_premium": 40, "total_ceded_return": 4},
                        {"name": "B2", "treaty": "T1", "cedant": "C", "kind": "Claims", "period_start": date(2026, 1, 1), "period_end": date(2026, 3, 31), "total_premium": 0, "total_ceded_premium": 0, "total_ceded_return": 0}],
                       [{"name": "F1", "status": "Bound", "cedant": "C", "insured_name": "X", "slip_reference": "", "currency": "NGN", "period_start": date(2026, 2, 1), "premium": 1000, "ceded_premium": 600},
                        {"name": "F2", "status": "Open", "cedant": "C", "insured_name": "Y", "slip_reference": "", "currency": "NGN", "period_start": date(2026, 2, 1), "premium": 5, "ceded_premium": 3}],
                       {"T1": {"treaty_name": "QS", "currency": "NGN"}}, date(2026, 1, 1), date(2026, 12, 31))
    assert [(r["reference"], r["net_ceded"]) for r in rows] == [("B1", 36.0), ("F1", 600.0)]
    bal = importlib.import_module("broker.broker_module.report.reinsurer_account_balances.reinsurer_account_balances")
    out = bal.rows_for([{"posting_date": date(2026, 3, 1), "currency": "NGN", "reinsurers": [{"reinsurer": "R1", "net": 100}, {"reinsurer": "R2", "net": -50}]},
                        {"posting_date": date(2026, 6, 1), "currency": "NGN", "reinsurers": [{"reinsurer": "R1", "net": 25}]}], date(2026, 1, 1), date(2026, 12, 31))
    assert [(r["reinsurer"], r["net"], r["accounts"], r["direction"]) for r in out] == [("R1", 125.0, 2, "Payable to reinsurer"), ("R2", -50.0, 1, "Due from reinsurer")]
    br = importlib.import_module("broker.broker_module.report.reinsurance_brokerage_income.reinsurance_brokerage_income")
    b = br.rows_for([{"name": "RA1", "cedant": "C", "currency": "NGN", "posting_date": date(2026, 3, 1), "brokerage_total": 10}],
                    [{"name": "F1", "cedant": "C", "currency": "NGN", "status": "Bound", "period_start": date(2026, 2, 1), "brokerage_total": 5}, {"name": "F2", "cedant": "C", "currency": "NGN", "status": "Open", "period_start": date(2026, 2, 1), "brokerage_total": 9}],
                    date(2026, 1, 1), date(2026, 12, 31))
    assert [(r["source"], r["brokerage"]) for r in b] == [("Slip", 5.0), ("Account", 10.0)]


def test_placement_status_and_exposure_rows():
    import importlib
    ps = importlib.import_module("broker.broker_module.report.placement_status.placement_status")
    today = date(2026, 6, 1)
    out = ps.rows_for([{"name": "T1", "treaty_name": "QS", "treaty_type": "Quota Share", "cedant": "C", "status": "Placing", "period_start": date(2026, 6, 10), "placed_percent": 60, "unplaced_percent": 40},
                       {"name": "T2", "treaty_name": "Q2", "treaty_type": "Quota Share", "cedant": "C", "status": "Bound", "period_start": date(2026, 1, 1), "placed_percent": 100, "unplaced_percent": 0}],
                      [{"name": "F1", "insured_name": "Refinery", "slip_reference": "", "cedant": "C", "status": "Quoting", "period_start": date(2026, 6, 2), "placed_percent": 0, "unplaced_percent": 100}], today)
    assert [(r["reference"], r["days_to_start"]) for r in out] == [("F1", 1), ("T1", 9)]
    ex = importlib.import_module("broker.broker_module.report.reinsurer_exposure.reinsurer_exposure")
    rows = ex.exposure([{"reinsurer": "R1", "status": "Approved", "rating": "A", "approved_until": None}],
                       [{"currency": "NGN", "reinsurers": [{"reinsurer": "R1", "status": "Signed", "sum_reinsured": 36, "premium": 3}, {"reinsurer": "R2", "status": "Declined", "sum_reinsured": 24, "premium": 2}]}],
                       [{"currency": "NGN", "treaty_type": "Excess of Loss", "layers": [{"layer_no": 1, "limit": 100}], "reinsurers": [{"reinsurer": "R1", "status": "Signed", "layer_no": 1, "signed_line": 25}]}])
    assert len(rows) == 1 and rows[0]["reinsurer"] == "R1" and float(rows[0]["sum_reinsured"]) == 36 and float(rows[0]["layer_limit"]) == 25 and rows[0]["security_status"] == "Approved"
