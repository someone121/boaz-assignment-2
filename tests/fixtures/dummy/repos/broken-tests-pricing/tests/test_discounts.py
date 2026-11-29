# TEST DATA: invented student submission for Loomed tests.

from discounts import HalfPrice, MissingDiscount  # ImportError: MissingDiscount does not exist


def test_half_price():
    assert HalfPrice().apply(10) == 6  # wrong expectation on purpose
