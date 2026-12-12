import random
from decimal import Decimal as D

import pytest

from broker.engine import (
    FacLine, Layer, ValidationError, deposit_adjustment, facultative_terms, layer_event, profit_commission,
    programme_event, proportional_cession, proportional_recovery, sign_down, sliding_scale_rate, split_by_line,
    stop_loss_recovery, surplus_cession,
)


# placement --------------------------------------------------------------

def test_sign_down_scales_an_oversubscribed_panel_to_100():
    r = sign_down([D(30), D(40), D(50)])
    assert r.oversubscribed and r.unplaced == 0 and r.written_total == 120
    assert r.signed == [D("25.0000"), D("33.3333"), D("41.6667")] and sum(r.signed) == 100


def test_under_placement_keeps_lines_and_reports_the_shortfall():
    r = sign_down([D(30), D(40)])
    assert not r.oversubscribed and r.unplaced == 30 and r.signed == [D("30.0000"), D("40.0000")]


def test_exactly_100_is_unchanged():
    r = sign_down([D(60), D(40)])
    assert r.signed == [D("60.0000"), D("40.0000")] and not r.oversubscribed and r.unplaced == 0


def test_sign_down_rejects_empty_and_zero_lines():
    with pytest.raises(ValidationError):
        sign_down([])
    with pytest.raises(ValidationError):
        sign_down([D(50), D(0)])


def test_split_by_line_always_adds_up():
    rnd = random.Random(7)
    for _ in range(200):
        n = rnd.randint(1, 7)
        lines = [D(rnd.randint(1, 5000)) / 100 for _ in range(n)]
        amount = D(rnd.randint(0, 10**9)) / 100
        parts = split_by_line(amount, lines)
        assert sum(parts) == amount and all(p >= 0 for p in parts)


# proportional ------------------------------------------------------------

def test_quota_share():
    r = proportional_cession(D(10_000_000), D(4_000_000), D(40), D(30))
    assert (r.ceded_premium, r.ceded_loss, r.ceding_commission) == (D(4_000_000), D(1_600_000), D(1_200_000))
    assert (r.retained_premium, r.retained_loss) == (D(6_000_000), D(2_400_000))


def test_surplus_within_capacity():
    r = surplus_cession(D(50_000_000), D(10_000_000), D(4))
    assert r.ceded_sum_insured == D(40_000_000) and r.cession_percent == D("80.000000")
    assert r.retained_sum_insured == D(10_000_000) and r.over_capacity == 0 and r.capacity == D(50_000_000)


def test_surplus_over_capacity_leaves_the_rest_for_facultative():
    r = surplus_cession(D(80_000_000), D(10_000_000), D(4))
    assert r.ceded_sum_insured == D(40_000_000) and r.over_capacity == D(30_000_000)
    assert r.retained_sum_insured == D(10_000_000) and r.cession_percent == D("50.000000")
    assert r.retained_sum_insured + r.ceded_sum_insured + r.over_capacity == r.sum_insured


def test_surplus_below_retention_cedes_nothing():
    r = surplus_cession(D(6_000_000), D(10_000_000), D(4))
    assert r.ceded_sum_insured == 0 and r.cession_percent == 0 and r.retained_sum_insured == D(6_000_000)


def test_surplus_third_of_a_line_is_rounded_once():
    r = surplus_cession(D(30), D(10), D(1))
    assert r.cession_percent == D("33.333333")


# excess of loss -----------------------------------------------------------

LAYER = Layer(D(5_000_000), D(10_000_000), D(2_000_000), (D(100), D(100)))


def test_first_loss_in_a_layer_is_reinstated_pro_rata_to_amount():
    r = layer_event(LAYER, D(8_000_000))
    assert r.loss_to_layer == D(3_000_000) and r.recovery == D(3_000_000)
    assert r.reinstated == D(3_000_000) and r.reinstatement_premium == D(600_000)
    assert r.capacity_left == D(27_000_000)


def test_reinstatements_run_out_and_capacity_ends_at_three_limits():
    a = layer_event(LAYER, D(20_000_000), D(3_000_000))
    assert a.recovery == D(10_000_000) and a.reinstated == D(10_000_000) and a.reinstatement_premium == D(2_000_000)
    b = layer_event(LAYER, D(20_000_000), D(13_000_000))
    assert b.recovery == D(10_000_000) and b.reinstated == D(7_000_000) and b.reinstatement_premium == D(1_400_000)
    c = layer_event(LAYER, D(20_000_000), D(23_000_000))
    assert c.recovery == D(7_000_000) and c.reinstated == 0 and c.reinstatement_premium == 0 and c.capacity_left == 0
    d = layer_event(LAYER, D(20_000_000), D(30_000_000))
    assert d.recovery == 0


def test_total_recoveries_never_pass_the_annual_capacity():
    rnd = random.Random(3)
    for _ in range(100):
        layer = Layer(D(rnd.randint(1, 50)) * 100_000, D(rnd.randint(1, 50)) * 100_000, D(rnd.randint(1, 900)) * 1000,
                      tuple(D(rnd.choice([0, 50, 100])) for _ in range(rnd.randint(0, 3))))
        prior = D(0)
        paid_cost = D(0)
        for _ in range(8):
            loss = D(rnd.randint(0, 200)) * 100_000
            r = layer_event(layer, loss, prior)
            prior += r.recovery
            paid_cost += r.reinstatement_premium
            assert prior <= layer.limit * (1 + len(layer.reinstatement_rates))
        full = layer.premium * sum((x / 100 for x in layer.reinstatement_rates), D(0))
        assert paid_cost <= full + D("0.05") * 8


def test_layer_with_no_reinstatement_costs_nothing_and_pays_one_limit():
    plain = Layer(D(1_000_000), D(5_000_000), D(900_000))
    a = layer_event(plain, D(10_000_000))
    assert a.recovery == D(5_000_000) and a.reinstatement_premium == 0 and a.capacity_left == 0
    assert layer_event(plain, D(10_000_000), D(5_000_000)).recovery == 0


def test_a_loss_under_the_excess_recovers_nothing():
    assert layer_event(LAYER, D(4_000_000)).recovery == 0


def test_programme_shares_a_loss_up_the_tower_and_the_cedant_keeps_the_rest():
    tower = [Layer(D(2_000_000), D(3_000_000), D(1_000_000), (D(100),)), Layer(D(5_000_000), D(10_000_000), D(800_000))]
    r = programme_event(tower, D(9_000_000))
    assert [x.recovery for x in r.layers] == [D(3_000_000), D(4_000_000)]
    assert r.total_recovery == D(7_000_000) and r.retained_by_cedant == D(2_000_000)
    assert r.total_reinstatement_premium == D(1_000_000)


def test_programme_rejects_overlapping_layers():
    with pytest.raises(ValidationError):
        programme_event([Layer(D(2), D(4), D(1)), Layer(D(5), D(4), D(1))], D(10))


def test_deposit_adjustment_uses_the_minimum_premium():
    assert deposit_adjustment(D("2.5"), D(1_000_000_000), D(28_000_000), D(30_000_000)) == (D(30_000_000), D(2_000_000))
    assert deposit_adjustment(D("2.5"), D(1_400_000_000), D(28_000_000), D(30_000_000)) == (D(35_000_000), D(7_000_000))
    assert deposit_adjustment(D("2.5"), D(800_000_000), D(28_000_000), 0) == (D(20_000_000), D(-8_000_000))


def test_stop_loss():
    assert stop_loss_recovery(D(100_000_000), D(120_000_000), D(80), D(20)) == D(20_000_000)
    assert stop_loss_recovery(D(100_000_000), D(90_000_000), D(80), D(20)) == D(10_000_000)
    assert stop_loss_recovery(D(100_000_000), D(70_000_000), D(80), D(20)) == 0


# commission terms ----------------------------------------------------------

def test_sliding_scale_one_for_one_between_min_and_max():
    f = lambda lr: sliding_scale_rate(D(lr), D(25), D(60), D(1), D(20), D(35))
    assert f(60) == 25 and f(55) == 30 and f(40) == 35 and f(80) == 20 and f(100) == 20


def test_sliding_scale_rejects_provisional_outside_the_corridor():
    with pytest.raises(ValidationError):
        sliding_scale_rate(D(50), D(40), D(60), D(1), D(20), D(35))


def test_profit_commission_and_deficit_carry_forward():
    r = profit_commission(D(100), D(30), D(10), D(40), D(5), D(20))
    assert r.profit == D(15) and r.commission == D("3.00") and r.deficit_carried_forward == 0
    r2 = profit_commission(D(100), D(30), D(10), D(40), D(5), D(20), deficit_brought_forward=D(20))
    assert r2.commission == 0 and r2.deficit_carried_forward == D(5)


# facultative ---------------------------------------------------------------

def test_facultative_terms_hand_figures():
    t = facultative_terms(D(100_000_000), D(1_000_000), D(60), D(20), [FacLine(D(60), D(10)), FacLine(D(40), D("12.5"))])
    assert t.ceded_sum_insured == D(60_000_000) and t.ceded_premium == D(600_000) and t.ceding_commission == D(120_000)
    assert [r.premium for r in t.reinsurers] == [D(360_000), D(240_000)]
    assert [r.brokerage for r in t.reinsurers] == [D(28_800), D(24_000)] and t.brokerage_total == D(52_800)
    assert [r.net for r in t.reinsurers] == [D(259_200), D(168_000)] and t.net_due_from_cedant == D(480_000)
    assert sum(r.sum_reinsured for r in t.reinsurers) == t.ceded_sum_insured


def test_facultative_lines_must_add_to_100():
    with pytest.raises(ValidationError):
        facultative_terms(D(10), D(1), D(50), D(0), [FacLine(D(60), D(0)), FacLine(D(30), D(0))])


def test_proportional_recovery_is_shared_by_line_and_adds_up():
    r = proportional_recovery(D(1_000_000), D(40), [D(60), D(40)])
    assert r.gross == D(400_000) and r.reinsurer_shares == [D(240_000), D(160_000)] and r.cedant_share == D(600_000)
