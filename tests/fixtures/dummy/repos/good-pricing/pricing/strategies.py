# TEST DATA: invented student submission for Loomed tests.

from abc import ABC, abstractmethod


class DiscountStrategy(ABC):
    """One discount rule. Subclasses must not mutate shared state."""

    @abstractmethod
    def apply(self, amount: float) -> float: ...


class NoDiscount(DiscountStrategy):
    def apply(self, amount: float) -> float:
        return max(0.0, amount)


class PercentageDiscount(DiscountStrategy):
    def __init__(self, percent: float) -> None:
        if not 0 <= percent <= 100:
            raise ValueError("percent must be between 0 and 100")
        self.percent = percent

    def apply(self, amount: float) -> float:
        return max(0.0, amount) * (1 - self.percent / 100)


class FixedDiscount(DiscountStrategy):
    def __init__(self, off: float) -> None:
        self.off = off

    def apply(self, amount: float) -> float:
        return max(0.0, amount - self.off)


class BulkDiscount(DiscountStrategy):
    def __init__(self, threshold: float, percent: float) -> None:
        self.threshold = threshold
        self.inner = PercentageDiscount(percent)

    def apply(self, amount: float) -> float:
        return self.inner.apply(amount) if amount >= self.threshold else max(0.0, amount)
