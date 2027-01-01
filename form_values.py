"""Small input checks shared by transfers and the shop."""

from decimal import Decimal, InvalidOperation


def read_money(value, maximum):
    """Return an exact non-negative amount with at most two decimal places."""
    try:
        amount = Decimal(value)
    except InvalidOperation:
        return None
    if not amount.is_finite() or amount < 0 or amount > maximum:
        return None
    if amount.as_tuple().exponent < -2:
        return None
    return amount


def read_count(value, maximum=4294967295):
    """Read a whole number that fits the corresponding unsigned MySQL column."""
    if not value.isascii() or not value.isdigit() or len(value) > 10:
        return None
    number = int(value)
    if number > maximum:
        return None
    return number
