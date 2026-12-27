import unittest
from cart import display


class Cart(unittest.TestCase):
    def test_cart(self):
        self.assertEqual(display([]), "$0.00")
        self.assertEqual(display([("cap", 1)]), "$19.00")
        self.assertEqual(display([("cable", 4), ("pin", 1)]), "$17.51")
