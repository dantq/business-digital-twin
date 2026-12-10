"""V10 unit tests for shelf-life-tiered FEFO review cycles and feasibility guard."""
from __future__ import annotations

import math
import unittest

from retail_app.forecast import newsvendor_order_quantity, resolve_fefo_cycle_policy


class FefoFeasibilityV10Tests(unittest.TestCase):
    def test_auto_tiering_keeps_14d_and_21d_perishables_feasible(self):
        # 14-day chilled milk with 5-day base lead (p_late=12% -> eff_lead=5.36d, H_max=9d)
        # Old hardcoded R=16d had L_eff+R=21.36 >> 9 (structural stockout); auto-tier selects R<=3d!
        pol14 = resolve_fefo_cycle_policy(shelf_life_days=14, lead_days=5.0, supplier_late_pct=12.0, auto_tier=True)
        self.assertEqual(pol14['shelf_tier'], 'chilled_perishable')
        self.assertTrue(pol14['fefo_feasible'])
        self.assertLessEqual(pol14['eff_lead_days'] + pol14['effective_review_days'], pol14['max_cover_days'])
        self.assertLessEqual(pol14['effective_review_days'], 3.0)

        # 21-day yogurt with 5-day lead (H_max=13d, eff_lead=5.36d -> R=7d feasible!)
        pol21 = resolve_fefo_cycle_policy(shelf_life_days=21, lead_days=5.0, supplier_late_pct=12.0, auto_tier=True)
        self.assertTrue(pol21['fefo_feasible'])
        self.assertEqual(pol21['effective_review_days'], 7.0)

        # 120-day dry goods retain standard 16-day review cycle
        pol120 = resolve_fefo_cycle_policy(shelf_life_days=120, lead_days=5.0, supplier_late_pct=12.0, auto_tier=True)
        self.assertEqual(pol120['shelf_tier'], 'ambient_dry')
        self.assertTrue(pol120['fefo_feasible'])
        self.assertEqual(pol120['effective_review_days'], 16.0)

    def test_ultra_fresh_7d_avoids_5d_floor_distortion(self):
        # 7-day fresh produce at 65% cap -> floor(7*0.65)=4d (not artificially inflated to 5d)
        pol7 = resolve_fefo_cycle_policy(shelf_life_days=7, lead_days=1.0, supplier_late_pct=12.0, auto_tier=True)
        self.assertEqual(pol7['shelf_tier'], 'ultra_fresh')
        self.assertEqual(pol7['max_cover_days'], 4.0)
        self.assertTrue(pol7['fefo_feasible'])
        self.assertEqual(pol7['effective_review_days'], 2.0)

    def test_manual_infeasible_configuration_is_flagged_and_blocked_under_strict_mode(self):
        # Disabling auto_tier with R=16 on 14d shelf life MUST flag infeasible
        pol_bad = resolve_fefo_cycle_policy(
            shelf_life_days=14, lead_days=5.0, review_days=16.0, supplier_late_pct=12.0, auto_tier=False,
        )
        self.assertFalse(pol_bad['fefo_feasible'])
        self.assertIsNotNone(pol_bad['feasibility_warning'])

        # Lead time alone exceeding H_max (5d lead on 7d produce where H_max=4d) is infeasible even with auto_tier
        pol_lead_bad = resolve_fefo_cycle_policy(
            shelf_life_days=7, lead_days=5.0, supplier_late_pct=0.0, auto_tier=True,
        )
        self.assertFalse(pol_lead_bad['fefo_feasible'])
        with self.assertRaises(ValueError):
            newsvendor_order_quantity(
                daily_rate=20.0, available=0, incoming=0, purchase_multiple=6,
                lead_days=5.0, demand_std=4.0, unit_price=25000.0, unit_cost=18000.0,
                shelf_life_days=7, strict_feasibility=True,
            )

    def test_pack_rounding_and_cap_respects_horizon(self):
        q = newsvendor_order_quantity(
            daily_rate=15.0, available=0, incoming=0, purchase_multiple=6,
            lead_days=2.0, demand_std=3.0, unit_price=24500.0, unit_cost=18000.0,
            shelf_life_days=14, supplier_late_pct=12.0, strict_feasibility=True,
        )
        self.assertEqual(q % 6, 0)
        self.assertGreater(q, 0)
        self.assertLessEqual(q, math.ceil(15.0 * 9.0) + 6)


if __name__ == '__main__':
    unittest.main()
