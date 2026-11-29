# TEST DATA: invented student submission for Loomed tests.

from .strategies import DiscountStrategy


class PriceCalculator:
    def __init__(self, strategy: DiscountStrategy) -> None:
        self._strategy = strategy

    def total(self, prices: list[float]) -> float:
        return round(self._strategy.apply(sum(prices)), 2)
