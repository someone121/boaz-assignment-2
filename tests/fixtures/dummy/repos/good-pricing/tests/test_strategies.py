# TEST DATA: invented student submission for Loomed tests.

import pytest

from pricing.strategies import BulkDiscount, FixedDiscount, NoDiscount, PercentageDiscount


@pytest.mark.parametrize("amount,expected", [(0, 0), (-5, 0), (100, 100)])
def test_no_discount(amount, expected):
    assert NoDiscount().apply(amount) == expected


def test_percentage_bounds():
    assert PercentageDiscount(10).apply(200) == 180
    with pytest.raises(ValueError):
        PercentageDiscount(150)


def test_fixed_never_negative():
    assert FixedDiscount(50).apply(20) == 0


def test_bulk_threshold():
    assert BulkDiscount(100, 10).apply(99) == 99
    assert BulkDiscount(100, 10).apply(100) == 90
