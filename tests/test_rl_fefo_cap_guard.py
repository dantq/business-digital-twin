import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))

from retail_app.rl_inventory import _pack_round_with_fefo_guard
from retail_app.forecast import select_pack_rounded_order


class TestRLFefoPackCapGuard(unittest.TestCase):
    def test_large_pack_strict_cap_never_exceeds_s_cap_when_within_cap(self):
        # ChatGPT P0 #2 counterexample: inv_pos=30, raw_need=25, pack=24, s_cap=45
        # q_ceil=48 violates 30+48 > 45; naive q_floor=24 also violated 30+24=54 > 45.
        # Strict cap guard caps remaining room at max(0, 45 - 30) = 15 -> floor(15/24)*24 = 0.
        q = _pack_round_with_fefo_guard(
            raw_need=25.0,
            pack_size=24,
            inv_pos=30,
            s_cap=45,
            perishable=True,
        )
        self.assertEqual(q, 0)
        self.assertLessEqual(30 + q, 45)

    def test_large_pack_allows_partial_pack_within_remaining_room(self):
        q = _pack_round_with_fefo_guard(
            raw_need=50.0,
            pack_size=24,
            inv_pos=10,
            s_cap=45,
            perishable=True,
        )
        self.assertEqual(q, 24)
        self.assertLessEqual(10 + q, 45)

    def test_large_pack_when_already_above_cap_returns_zero(self):
        q = _pack_round_with_fefo_guard(
            raw_need=20.0,
            pack_size=24,
            inv_pos=46,
            s_cap=45,
            perishable=True,
        )
        self.assertEqual(q, 0)

    def test_standard_pack_le_12_unchanged_ceil_behavior(self):
        q = _pack_round_with_fefo_guard(
            raw_need=25.0,
            pack_size=12,
            inv_pos=30,
            s_cap=45,
            perishable=True,
        )
        self.assertEqual(q, 36)

    def test_select_pack_rounded_order_matches_strict_cap_invariant(self):
        res = select_pack_rounded_order(
            need=25.0,
            pack_size=24,
            inv_pos=30,
            s_cap=45,
            shelf_life_days=7,
            mode='auto',
        )
        self.assertEqual(res['quantity'], 0)
        self.assertEqual(res['rule'], 'large_pack_cap_guarded_floor')
        self.assertFalse(res['exceeds_s_cap'])
        self.assertLessEqual(30 + res['quantity'], 45)


if __name__ == '__main__':
    unittest.main()
