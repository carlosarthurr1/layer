from decimal import Decimal

PRICES = {"cap": Decimal("19.00"), "cable": Decimal("4.37"), "pin": Decimal("0.03")}


def subtotal(lines):
    return sum((PRICES[sku] * units for sku, units in lines), Decimal("0.00"))
