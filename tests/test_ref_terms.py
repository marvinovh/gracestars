"""Personal referral rates: real database, accrual and admin handler, no network."""
import asyncio
import json
import unittest
from unittest.mock import AsyncMock, patch
from scripts.offline import offline_bot
import webapp_api as W


class ReferralTerms(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.runtime = offline_bot()
        cls.B = cls.runtime.__enter__()
        W.B = cls.B

    @classmethod
    def tearDownClass(cls):
        cls.runtime.__exit__(None, None, None)

    def setUp(self):
        self.uid, self.friend = 910000001, 910000002
        for uid in (self.uid, self.friend):
            self.B.db_query('DELETE FROM users WHERE user_id = ?', (uid,), commit=True)
            self.B.db_query('INSERT INTO users (user_id, username) VALUES (?, ?)', (uid, 'fixture'), commit=True)

    def test_priority_persistence_zero_and_reset(self):
        B = self.B
        for active in (False, True):
            with patch.object(B, 'is_plus', return_value=active):
                self.assertEqual(B.ref_pcts(self.uid), (max(B.REF_FIRST_PCT, B.PLUS_REF_FIRST_PCT), max(B.REF_NEXT_PCT, B.PLUS_REF_NEXT_PCT)) if active else (B.REF_FIRST_PCT, B.REF_NEXT_PCT))
                B.set_ref_pcts(self.uid, '0', '2,5')
                B.init_db()
                with patch.object(B, 'REF_FIRST_PCT', 40), patch.object(B, 'PLUS_REF_NEXT_PCT', 45):
                    self.assertEqual(B.ref_pcts(self.uid), (0, 2.5))
                B.set_ref_pcts(self.uid)
                self.assertIsNone(B.ref_custom_pcts(self.uid))

    def test_subscription_lifecycle_keeps_personal_rates(self):
        B = self.B
        B.set_ref_pcts(self.uid, 25, 9)
        B.plus_activate(self.uid, 30, kind="gift")
        self.assertEqual(B.ref_pcts(self.uid), (25, 9))
        B.plus_revoke(self.uid)
        self.assertEqual(B.ref_pcts(self.uid), (25, 9))

    def test_referral_screen_shows_custom_rates_in_both_bots(self):
        B = self.B
        B.set_ref_pcts(self.uid, 0, 3)
        for pb in (None, 42):
            req = {'user': {'id': self.uid, 'username': 'fixture'}, 'pb': pb}
            with patch.object(B, 'ref_star_cost', new=AsyncMock(return_value=1000)), patch.object(
                B, 'get_unit_price', new=AsyncMock(return_value=1.5)
            ), patch.object(B, 'pb_row', return_value={'id': 42, 'username': 'fixturebot', 'markup': 0}):
                response = json.loads(asyncio.run(W.referrals(req)).text)
            self.assertEqual((response['first_pct'], response['next_pct']), (0, 3))
            self.assertTrue(response['ref_custom'])
            self.assertFalse(response['plus_boost'])

    def test_invalid_input_never_overwrites(self):
        B = self.B
        B.set_ref_pcts(self.uid, 30, 10)
        for first, next_ in [(None, 5), (10, None), ('', 1), ('nan', 1), ('inf', 1), (51, 1), (-1, 1), (True, 1), ([], 1), ({}, 1)]:
            with self.subTest(first=first, next_=next_):
                with self.assertRaises(ValueError):
                    B.set_ref_pcts(self.uid, first, next_)
                self.assertEqual(B.ref_pcts(self.uid), (30, 10))

    def test_real_first_and_repeat_accrual_uses_referrer_terms(self):
        B = self.B
        B.db_query('UPDATE users SET referrer_id = ? WHERE user_id = ?', (self.uid, self.friend), commit=True)
        B.set_ref_pcts(self.uid, 30, 2.5)
        B.set_ref_pcts(self.friend, 50, 50)
        with patch.object(B, 'plus_cashback'), patch.object(B, 'ref_hold_reason', return_value=None), patch.object(B, 'is_plus', return_value=True):
            self.assertEqual(B.update_user_stats(self.friend, 100, 50), (self.uid, 30))
            self.assertEqual(B.update_user_stats(self.friend, 200, 100), (self.uid, 5))
            B.set_ref_pcts(self.uid, 0, 0)
            self.assertEqual(B.update_user_stats(self.friend, 200, 100), (self.uid, 0))
        self.assertAlmostEqual(B.get_user(self.uid)[2], 35)

    def test_admin_permissions_validation_and_reset(self):
        class Request(dict):
            match_info = {'uid': str(self.uid), 'action': 'ref_terms'}
            payload = {'first': 35, 'next': 12}
            async def json(self):
                return self.payload
        req = Request(user={'id': 1})
        with patch.object(self.B, 'can', return_value=False):
            self.assertEqual(asyncio.run(W.admin_user_action(req)).status, 403)
        self.assertIsNone(self.B.ref_custom_pcts(self.uid))
        with patch.object(self.B, 'can', return_value=True):
            response = asyncio.run(W.admin_user_action(req))
            self.assertEqual(json.loads(response.text)['ref_pcts'], [35, 12])
            req.payload = {'first': None, 'next': None}
            self.assertEqual(asyncio.run(W.admin_user_action(req)).status, 400)
            self.assertEqual(self.B.ref_pcts(self.uid), (35, 12))
            req.payload = {'reset': True}
            self.assertEqual(asyncio.run(W.admin_user_action(req)).status, 200)
            self.assertIsNone(self.B.ref_custom_pcts(self.uid))
            req.match_info = {'uid': '919999999', 'action': 'ref_terms'}
            self.assertEqual(asyncio.run(W.admin_user_action(req)).status, 404)


if __name__ == '__main__':
    unittest.main(verbosity=2)
