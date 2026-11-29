# TEST DATA: invented student submission for Loomed tests.

class Discount:
    def apply(self, amount):
        return amount


class HalfPrice(Discount):
    def apply(self, amount):
        return amount / 2
