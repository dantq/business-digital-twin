"""V11 unit & boundary tests for integer-day FEFO feasibility (including 0 < H_max - L_eff < 1)
and adaptive case-pack rounding (small packs <= 12 vs large wholesale perishable packs > 12).
"""
from __future__ import annotations

import unittest
from math import ceil

from retail_app.forecast import (
    SMALL_PACK_CEIL_THRESHOLD,
    newsvendor_order_quantity,
    resolve_fefo_cycle_policy,
    select_pack_rounded_order,
)


class FefoBoundaryAndPackRoundingV11Tests(unittest.TestCase):
    def test_fefo_sub_day_margin_0_to_1_is_explicitly_infeasible(self):
        # Shelf=10d, cap=0.65 -> H_max = floor(6.5) = 6.0d.
        # L_0=5.0d, supplier_late_pct=12% -> L_eff = 5.36d.
        # H_max - L_eff = 0.64d in (0, 1): NO positive integer R_eff >= 1 satisfies L_eff + R_eff <= H_max!
        pol = resolve_fefo_cycle_policy(
            shelf_life_days=10,
            lead_days=5.0,
            review_days=None,
            supplier_late_pct=12.0,
            fefo_cap_ratio=0.65,
            auto_tier=True,
        )
        self.assertEqual(pol['max_cover_days'], 6.0)
        self.assertAlmostEqual(pol['eff_lead_days'], 5.36, places=2)
        self.assertEqual(pol['max_integer_review_days'], 0)
        self.assertFalse(pol['fefo_feasible'])
        self.assertEqual(pol['feasibility_status'], 'infeasible_sub_day_margin')
        self.assertIn('(0; 1)', pol['feasibility_warning'])
        self.assertNotIn('>= trần', pol['feasibility_warning'])
        with self.assertRaises(ValueError):
            newsvendor_order_quantity(
                daily_rate=20.0,
                available=10,
                incoming=0,
                purchase_multiple=6,
                lead_days=5.0,
                supplier_late_pct=12.0,
                shelf_life_days=10,
                strict_feasibility=True,
            )

    def test_fefo_exact_one_day_margin_and_zero_margin_boundaries(self):
        # Exact 1.0-day margin: shelf=10d -> H_max=6.0d, L_0=5.0d, late=0% -> L_eff=5.0d -> H_max - L_eff = 1.0 -> R_eff=1 feasible!
        pol_ok = resolve_fefo_cycle_policy(
            shelf_life_days=10, lead_days=5.0, supplier_late_pct=0.0, fefo_cap_ratio=0.65, auto_tier=True
        )
        self.assertTrue(pol_ok['fefo_feasible'])
        self.assertEqual(pol_ok['feasibility_status'], 'feasible')
        self.assertEqual(pol_ok['effective_review_days'], 1.0)
        self.assertEqual(pol_ok['max_integer_review_days'], 1)
        self.assertLessEqual(pol_ok['eff_lead_days'] + pol_ok['effective_review_days'], pol_ok['max_cover_days'])

        # Exact 0.0-day margin (L_eff == H_max): infeasible_lead_exceeds_cap
        pol_zero = resolve_fefo_cycle_policy(
            shelf_life_days=10, lead_days=6.0, supplier_late_pct=0.0, fefo_cap_ratio=0.65, auto_tier=True
        )
        self.assertFalse(pol_zero['fefo_feasible'])
        self.assertEqual(pol_zero['feasibility_status'], 'infeasible_lead_exceeds_cap')
        self.assertEqual(pol_zero['max_integer_review_days'], 0)

        # Ultra-short shelf life (3d): floor(3 * 0.65) = 1.0 (matches Eq. 1.18, never forced to 2.0)
        pol_ultra = resolve_fefo_cycle_policy(
            shelf_life_days=3, lead_days=1.0, supplier_late_pct=0.0, fefo_cap_ratio=0.65, auto_tier=True
        )
        self.assertEqual(pol_ultra['max_cover_days'], 1.0)
        self.assertFalse(pol_ultra['fefo_feasible'])

    def test_adaptive_pack_rounding_separates_small_and_large_perishable_packs(self):
        self.assertEqual(SMALL_PACK_CEIL_THRESHOLD, 12)
        # Small pack (m_pack=6, 12) uses ceil to protect fill rate
        for pack in (6, 12):
            r = select_pack_rounded_order(
                need=25, pack_size=pack, inv_pos=10, s_cap=35, shelf_life_days=14, mode='auto'
            )
            self.assertEqual(r['rule'], 'small_pack_ceil')
            self.assertEqual(r['quantity'], ceil(25 / pack) * pack)

        # Large wholesale perishable pack (m_pack=24, 48) switches to cap-guarded floor when ceil exceeds S_cap
        for pack in (24, 48):
            r = select_pack_rounded_order(
                need=25, pack_size=pack, inv_pos=10, s_cap=35, shelf_life_days=14, mode='auto'
            )
            self.assertEqual(r['rule'], 'large_pack_cap_guarded_floor')
            self.assertFalse(r['exceeds_s_cap'])
            self.assertEqual(r['overshoot_units'], 0)
            self.assertLessEqual(10 + r['quantity'], 35)

        # Exact multiple on large pack still fits within S_cap cleanly
        r_exact = select_pack_rounded_order(
            need=48, pack_size=24, inv_pos=12, s_cap=60, shelf_life_days=14, mode='auto'
        )
        self.assertEqual(r_exact['quantity'], 48)
        self.assertFalse(r_exact['exceeds_s_cap'])

    def test_newsvendor_order_quantity_enforces_large_pack_cap_guard_and_supports_modes(self):
        # 14d perishable SKU, daily_rate=10 -> H_max=9d -> S_cap <= 90. With inv_pos=35, need <= 55.
        # Under m_pack=48: ceil would order 96 (post-order 131 >> 90!), while auto caps at floor=48 (83 <= 90)!
        q_auto = newsvendor_order_quantity(
            daily_rate=10.0,
            available=35,
            incoming=0,
            purchase_multiple=48,
            lead_days=5.0,
            demand_std=2.0,
            unit_price=25200,
            unit_cost=18000,
            shelf_life_days=14,
            pack_rounding_mode='auto',
        )
        q_ceil = newsvendor_order_quantity(
            daily_rate=10.0,
            available=35,
            incoming=0,
            purchase_multiple=48,
            lead_days=5.0,
            demand_std=2.0,
            unit_price=25200,
            unit_cost=18000,
            shelf_life_days=14,
            pack_rounding_mode='ceil',
        )
        q_disc = newsvendor_order_quantity(
            daily_rate=10.0,
            available=35,
            incoming=0,
            purchase_multiple=48,
            lead_days=5.0,
            demand_std=2.0,
            unit_price=25200,
            unit_cost=18000,
            shelf_life_days=14,
            pack_rounding_mode='discrete',
        )
        self.assertEqual(q_auto % 48, 0)
        self.assertLessEqual(35 + q_auto, 90)
        self.assertGreaterEqual(q_ceil, q_auto)
        self.assertEqual(q_disc % 48, 0)


if __name__ == '__main__':
    unittest.main()
