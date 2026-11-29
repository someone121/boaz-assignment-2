# TEST DATA: invented student submission for Loomed tests.

class Discount:
    def apply(self, amount):
        raise NotImplementedError


class NoDiscount(Discount):
    def apply(self, amount):
        return amount


class StudentDeal(Discount):
    def apply(self, amount):
        return amount * 0.9


class PriceCalculator:
    def __init__(self, discount):
        self.discount = discount

    def total(self, prices):
        sub_total = sum(prices)
        if sub_total < 0:
            sub_total = 0
        return self.discount.apply(sub_total)
