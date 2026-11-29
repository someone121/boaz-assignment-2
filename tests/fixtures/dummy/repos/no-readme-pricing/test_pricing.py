# TEST DATA: invented student submission for Loomed tests.

from pricing import price


def test_student():
    assert price(100, "student") == 90
