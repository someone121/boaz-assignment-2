# TEST DATA: invented student submission for Loomed tests.

from pricing.calculator import PriceCalculator
from pricing.strategies import PercentageDiscount


def test_calculator_uses_injected_strategy():
    assert PriceCalculator(PercentageDiscount(50)).total([10, 30]) == 20
