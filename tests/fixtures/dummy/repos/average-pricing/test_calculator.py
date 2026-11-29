# TEST DATA: invented student submission for Loomed tests.

from calculator import NoDiscount, PriceCalculator, StudentDiscount


def test_student_discount():
    assert PriceCalculator(StudentDiscount()).total([100]) == 90


def test_no_discount():
    assert PriceCalculator(NoDiscount()).total([10, 20]) == 30
