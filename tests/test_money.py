import pytest
from decimal import Decimal as D
from broker.engine import allocate, quantize, to_decimal, ValidationError


def test_floats_and_bools_rejected():
    for bad in (1.5, True, float("nan")):
        with pytest.raises(ValidationError):
            to_decimal(bad)
    with pytest.raises(ValidationError):
        to_decimal("abc")
    with pytest.raises(ValidationError):
        to_decimal(D("Infinity"))


def test_quantize_modes():
    assert quantize(D("2.345"), 2, "half_up") == D("2.35")
    assert quantize(D("2.345"), 2, "half_even") == D("2.34")
    assert quantize(D("2.5"), 0) == D("3")
    with pytest.raises(ValidationError):
        quantize(D("1"), 9)
    with pytest.raises(ValidationError):
        quantize(D("1"), 2, "bogus")


def test_allocate_sums_exactly_and_is_deterministic():
    parts = allocate(D("100.00"), [D(1), D(1), D(1)])
    assert sum(parts) == D("100.00")
    assert parts == [D("33.34"), D("33.33"), D("33.33")]  # tie goes to the earliest
    assert allocate(D("100.00"), [D(1), D(1), D(1)]) == parts


def test_allocate_precision_zero_and_negative_total():
    assert sum(allocate(D("10"), [D(1), D(2)], 0)) == D("10")
    assert allocate(D("-10.00"), [D(1), D(1), D(1)]) == [D("-3.34"), D("-3.33"), D("-3.33")]


def test_allocate_rejects_bad_weights():
    for w in ([], [D(0), D(0)], [D(1), D(-1)]):
        with pytest.raises(ValidationError):
            allocate(D("10"), w)
