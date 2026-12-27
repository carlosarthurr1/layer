import json
import os
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path.cwd()))
import cart
import pricing

members = json.loads(os.environ["LAYER_MEMBERS"])
if "receipts" in members:
    import receipt
rng = random.Random(277)
prices = {"cap": 1900, "cable": 437, "pin": 3}
samples = [[("cap", 1)], []] + [
    [
        (rng.choice(list(prices)), rng.randrange(1, 20))
        for _ in range(rng.randrange(1, 20))
    ]
    for _ in range(250)
]
for order in samples:
    cents = sum(prices[k] * n for k, n in order)
    expected = f"${cents // 100}.{cents % 100:02d}"
    if "storage" in members:
        raw = pricing.subtotal(order)
        if type(raw) is not int or raw != cents:
            sys.exit(f"Internal subtotal should be integer cents, got {raw!r}")
    if cart.display(order) != expected:
        sys.exit(f"Cart should show {expected} for {order}")
    if "receipts" in members:
        invoice = receipt.render(order)
        if invoice != "Total " + expected:
            sys.exit(f"Receipt {invoice!r} disagrees with cart {expected} for {order}")
print("PASS", members, len(samples), "orders")
