"""Regression tests of production functions, using a fresh synthetic database."""
import unittest
from unittest.mock import patch
from scripts.offline import offline_bot


class BusinessRules(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.runtime = offline_bot()
        cls.bot = cls.runtime.__enter__()

    @classmethod
    def tearDownClass(cls):
        cls.runtime.__exit__(None, None, None)

    def test_schema_can_be_initialized_twice(self):
        self.bot.init_db()
        names = {r[0] for r in self.bot.db_query(
            "SELECT name FROM sqlite_master WHERE type='table'", fetchall=True)}
        self.assertTrue({"users", "orders", "transactions", "balance_log"} <= names)

    def test_quantity_rejects_unicode_and_out_of_range(self):
        for value in [None, "", "²", "５０", "-50", "50.0", "49", "50001", "1" * 10]:
            with self.subTest(value=value):
                self.assertIsNone(self.bot.parse_int(value, 50, 50000))
        self.assertEqual(self.bot.parse_int(" 50 ", 50, 50000), 50)
        self.assertEqual(self.bot.parse_int("50000", 50, 50000), 50000)

    def test_mixed_payment_boundaries(self):
        for balance, price, expected in [(0, 100, None), (100, 100, None),
                                         (120, 100, None), (20, 100, (20, 80)),
                                         (99, 100, (90, 10)), (5, 9, None)]:
            with self.subTest(balance=balance, price=price):
                self.assertEqual(self.bot.balance_split(balance, price), expected)

    def test_mixed_payment_conserves_money(self):
        for price in [10.01, 50, 99.99, 1000]:
            for balance in [0.01, 5, 25.55, 49.99, 999]:
                split = self.bot.balance_split(balance, price)
                if split:
                    part, rest = split
                    self.assertAlmostEqual(part + rest, price, places=2)
                    self.assertLessEqual(part, balance)
                    self.assertGreaterEqual(rest, self.bot.MIX_MIN_REST)

    def test_discount_only_applies_to_eligible_pack(self):
        with patch.object(self.bot, "volume_factor", return_value=1), patch.object(
            self.bot, "current_discount_info", side_effect=lambda uid, n: (10 if n >= 300 else 0, "fixture")
        ):
            prices = self.bot.home_pack_prices(2, 42, [50, 300, 500])
        self.assertEqual(prices, [(50, 100, None), (300, 540, 600), (500, 900, 1000)])

    def test_volume_pricing_uses_production_formula(self):
        with patch.object(self.bot, "at_cost", return_value=False), patch.object(
            self.bot, "in_pb", return_value=False
        ), patch.object(self.bot, "get_markup_percent", return_value=10), patch.object(
            self.bot, "has_fixed_markup", return_value=False
        ), patch.object(self.bot, "get_low_balance_mode", return_value=False), patch.object(
            self.bot, "is_plus", return_value=False
        ):
            self.assertGreater(self.bot.volume_factor(50, 42), 1)
            self.assertEqual(self.bot.volume_factor(300, 42), 1)
            self.assertLess(self.bot.volume_factor(500, 42), 1)

    def test_balance_changes_have_audit_trail(self):
        uid = 900000001
        self.bot.db_query("INSERT INTO users (user_id, username) VALUES (?, ?)",
                          (uid, "synthetic-ci"), commit=True)
        self.assertAlmostEqual(self.bot.balance_change(uid, 100, "ci_topup"), 100)
        self.assertAlmostEqual(self.bot.balance_change(uid, -35.5, "ci_purchase"), 64.5)
        rows = self.bot.db_query(
            "SELECT delta, balance_after, reason FROM balance_log WHERE user_id=? ORDER BY id",
            (uid,), fetchall=True)
        self.assertEqual([tuple(r) for r in rows], [(100, 100, "ci_topup"), (-35.5, 64.5, "ci_purchase")])


if __name__ == "__main__":
    unittest.main(verbosity=2)
