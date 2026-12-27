import unittest
from copy import deepcopy

from ledger import Invalid, Ledger, available


class Inventory(unittest.TestCase):
    def setUp(self):
        self.book = Ledger()
        self.receipt = dict(id="r", op="receive", day=2, site="A", sku="tea",
                            lot="green", expiry=5, qty=3)
        self.key = ("A", "tea", "green")
        self.assertIs(self.book.apply(self.receipt), True)

    def test_receive_and_expiry(self):
        self.book.apply(dict(self.receipt, id="r2", qty=2))
        self.assertEqual(available(self.book.snapshot(), *self.key), 5)
        self.book.apply(dict(id="t", op="tick", day=5))
        self.assertEqual(available(self.book.snapshot(), *self.key), 0)
        self.assertEqual(self.book.snapshot()["lots"][self.key]["qty"], 5)

    def test_retry_after_time_passes(self):
        self.book.apply(dict(id="t", op="tick", day=3))
        self.assertIs(self.book.apply(dict(reversed(self.receipt.items()))), False)
        with self.assertRaises(Invalid):
            self.book.apply(dict(self.receipt, qty=3.0))
        self.assertEqual(len(self.book.history()), 2)

    def test_atomic_rejection(self):
        before = self.book.snapshot()
        for change in (dict(day=1), dict(expiry=6), dict(day=5), dict(qty=True),
                       dict(lot="new", qty=0), dict(site=" "), dict(extra=1)):
            with self.assertRaises(Invalid):
                self.book.apply(dict(self.receipt, id="new", **change))
            self.assertEqual(self.book.snapshot(), before)
            self.assertEqual(self.book.history(), [self.receipt])
        self.assertTrue(self.book.apply(dict(self.receipt, id="new")))

    def test_detached_inputs_and_replay(self):
        original = deepcopy(self.receipt)
        self.receipt.clear()
        self.book.history()[0].clear()
        self.book.snapshot()["lots"].clear()
        copy = Ledger.replay(iter([original, original]))
        self.assertEqual(copy.history(), [original])
        self.assertEqual(copy.snapshot(), self.book.snapshot())
        self.assertEqual(self.book.history(), [original])

    def test_opening_balance(self):
        initial = self.book.snapshot()
        initial["holds"]["x"] = dict(site="A", sku="tea", until=4, parts=[("green", 2)])
        ledger = Ledger(initial)
        initial["holds"].clear()
        self.assertEqual(available(ledger.snapshot(), *self.key), 1)
        ledger.apply(dict(id="t", op="tick", day=4))
        self.assertEqual(ledger.snapshot()["holds"], {})


if __name__ == "__main__":
    unittest.main()
