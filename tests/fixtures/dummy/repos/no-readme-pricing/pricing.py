# TEST DATA: invented student submission for Loomed tests.

def price(amount, kind):
    if kind == "student":
        return amount * 0.9
    elif kind == "senior":
        return amount * 0.8
    elif kind == "staff":
        return amount - 5
    else:
        return amount
