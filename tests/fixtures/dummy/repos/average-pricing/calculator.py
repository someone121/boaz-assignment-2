# TEST DATA: invented student submission for Loomed tests.

class Discount:
    def apply(self, amount):
        raise NotImplementedError


class NoDiscount(Discount):
    def apply(self, amount):
        return amount


class StudentDiscount(Discount):
    def apply(self, amount):
        return amount * 0.9


class PriceCalculator:
    def __init__(self, discount):
        self.discount = discount

    def total(self, prices):
        subtotal = sum(prices)
        if subtotal < 0:
            subtotal = 0
        return self.discount.apply(subtotal)
