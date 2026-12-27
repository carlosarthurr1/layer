from pricing import subtotal


def display(lines):
    return f"${subtotal(lines):.2f}"
