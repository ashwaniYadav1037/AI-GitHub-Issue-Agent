import unittest
from inventory.metrics import average_stock

class StockTests(unittest.TestCase):
    def test_nonempty(self):
        self.assertEqual(average_stock([3,5]),4)
