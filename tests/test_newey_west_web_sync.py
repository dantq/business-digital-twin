"""Unit and live-query tests verifying Bartlett Newey-West HAC variance synchronization in forecast.py."""
import os
import unittest

from retail_app.forecast import (
    _extract_daily_history,
    build,
    newey_west_horizon_variance,
    newsvendor_order_quantity,
)


class NeweyWestWebSyncTests(unittest.TestCase):
    def test_positive_autocorrelation_increases_horizon_variance_over_iid(self):
        # Strongly positively autocorrelated 28-day demand wave (persistent 7d swings)
        hist = [10, 11, 13, 15, 18, 20, 22, 21, 19, 16, 13, 11, 9, 8,
                9, 11, 14, 17, 20, 23, 24, 22, 19, 15, 12, 10, 8, 9]
        var_nw = newey_west_horizon_variance(hist, horizon_days=8.0)
        # Compute weekday-demeaned lag-0 i.i.d. reference
        wd_means = [sum(hist[i::7]) / len(hist[i::7]) for i in range(7)]
        res = [hist[t] - wd_means[t % 7] for t in range(len(hist))]
        g0 = sum(r * r for r in res) / len(res)
        var_iid = 8.0 * g0
        self.assertGreater(var_nw, var_iid)

    def test_alternating_negative_autocorrelation_reduces_horizon_variance(self):
        # Alternating high/low residuals after weekday removal -> negative lag-1 autocovariance
        hist = [20 if (t % 2 == 0) else 4 for t in range(28)]
        var_nw = newey_west_horizon_variance(hist, horizon_days=6.0)
        wd_means = [sum(hist[i::7]) / len(hist[i::7]) for i in range(7)]
        res = [hist[t] - wd_means[t % 7] for t in range(len(hist))]
        g0 = sum(r * r for r in res) / len(res)
        var_iid = 6.0 * g0
        self.assertLess(var_nw, var_iid)
        self.assertGreater(var_nw, 0.0)

    def test_newsvendor_newey_west_vs_iid_on_persistent_demand(self):
        # Persistent demand shock raises Newey-West order quantity above i.i.d. when shelf life is non-binding
        hist = [10, 12, 15, 18, 22, 25, 26, 24, 20, 16, 12, 9, 8, 9,
                11, 14, 18, 22, 25, 27, 26, 23, 19, 14, 11, 9, 8, 10]
        mu = sum(hist) / len(hist)
        sd = (sum((x - mu) ** 2 for x in hist) / (len(hist) - 1)) ** 0.5
        q_iid = newsvendor_order_quantity(
            mu, available=40, incoming=0, purchase_multiple=1,
            lead_days=4, review_days=5, demand_std=sd,
            unit_price=120000, unit_cost=70000, shelf_life_days=180,
            daily_history=hist, variance_mode='iid',
        )
        q_nw = newsvendor_order_quantity(
            mu, available=40, incoming=0, purchase_multiple=1,
            lead_days=4, review_days=5, demand_std=sd,
            unit_price=120000, unit_cost=70000, shelf_life_days=180,
            daily_history=hist, variance_mode='newey_west',
        )
        self.assertGreater(q_nw, q_iid)

    def test_extract_daily_history_from_pg_offsets_and_build_variance_mode(self):
        offsets = {str(i): float(10 + (i % 5)) for i in range(28)}
        hist = _extract_daily_history({'daily_qty_offsets': offsets}, exposure=28)
        self.assertIsNotNone(hist)
        self.assertEqual(len(hist), 28)
        self.assertEqual(hist[-1], offsets['0'])
        self.assertEqual(hist[0], offsets['27'])

        # Minimal synthetic build() input verifying variance_mode propagation
        days = [f'2026-10-{d:02d}' for d in range(1, 32)] + [f'2026-11-{d:02d}' for d in range(1, 31)]
        data = {
            'as_of': '2026-12-01T12:00:00+07:00',
            'start_date': '2026-10-01',
            'daily': [{'day': d, 'net_sales': 10_000_000, 'cogs': 7_000_000} for d in days],
            'daily_units': [{'day': d, 'units': 400} for d in days],
            'cash_daily': [{'day': d, 'inflow': 10_000_000, 'outflow': 8_000_000} for d in days],
            'liquidity': [{'bank': 500_000_000, 'till_cash': 50_000_000}],
            'obligations': [],
            'suppliers': [{'name': 'NCC A', 'completed_lines': 100, 'late_completed_lines': 12}],
            'inventory': [
                {
                    'store': 'CH 01', 'product': 'Sữa tươi', 'available': 20, 'incoming': 0,
                    'sold_28d': 280, 'sold_7d': 70, 'purchase_multiple': 6, 'shelf_life_days': 14,
                    'unit_cost': 20000, 'unit_price': 28000, 'demand_std': 3.5,
                    'daily_qty_offsets': offsets, 'supplier_name': 'NCC A',
                },
                {
                    'store': 'CH 01', 'product': 'Gạo ST25', 'available': 50, 'incoming': 0,
                    'sold_28d': 140, 'sold_7d': 35, 'purchase_multiple': 1, 'shelf_life_days': 365,
                    'unit_cost': 100000, 'unit_price': 130000, 'demand_std': 2.0,
                    'supplier_name': 'NCC A',
                },
            ],
        }
        out = build(data, evaluation_cutoff=None)
        by_prod = {r['product']: r for r in out['replenishment']}
        self.assertEqual(by_prod['Sữa tươi']['variance_mode'], 'rl_ppo_quantile_spread')
        self.assertEqual(by_prod['Gạo ST25']['variance_mode'], 'rl_ppo_baseline')

    def test_inventory_query_returns_daily_qty_offsets_live_pg(self):
        from pathlib import Path
        env_path = Path(__file__).resolve().parents[1] / '.env'
        if env_path.exists():
            for line in env_path.read_text(encoding='utf-8-sig').splitlines():
                if '=' in line and not line.strip().startswith('#'):
                    k, v = line.split('=', 1)
                    os.environ.setdefault(k.strip(), v.strip())
        import psycopg
        from retail_app.queries import QUERIES
        with psycopg.connect('', dbname='twin', connect_timeout=5) as conn:
            with conn.cursor() as cur:
                cur.execute(QUERIES['inventory'])
                cols = [desc.name for desc in cur.description]
                rows = cur.fetchall()
        self.assertIn('daily_qty_offsets', cols)
        self.assertGreater(len(rows), 0)
        idx_off = cols.index('daily_qty_offsets')
        non_empty = [r[idx_off] for r in rows if isinstance(r[idx_off], dict) and len(r[idx_off]) > 0]
        self.assertGreater(len(non_empty), 0)

    def test_fefo_boundary_distinguishes_order_feasibility_from_safety_buffer(self):
        from retail_app.forecast import resolve_fefo_cycle_policy

        # Case B3: shelf=10, lead=5, late=0% -> H_max=6, L_eff=5 => H_max - L_eff == 1.0
        # Order cycle R_eff=1 is schedule-feasible, but L_eff + R_eff == H_max leaves zero safety-buffer room.
        b3 = resolve_fefo_cycle_policy(shelf_life_days=10, lead_days=5.0, supplier_late_pct=0.0, fefo_cap_ratio=0.65)
        self.assertTrue(b3['fefo_feasible'])
        self.assertEqual(b3['effective_review_days'], 1.0)
        self.assertFalse(b3['safety_buffer_preserved'])
        self.assertEqual(b3['max_integer_review_with_buffer'], 0)
        self.assertEqual(b3['feasibility_status'], 'feasible')
        self.assertIsNotNone(b3['safety_buffer_note'])

        # Case B2: shelf=14, lead=5, late=12% -> H_max=9, L_eff=5.36 => H_max - L_eff = 3.64
        # R_eff=3 leaves 0.64 days of safety-buffer headroom (L_eff + R_eff = 8.36 < 9.0).
        b2 = resolve_fefo_cycle_policy(shelf_life_days=14, lead_days=5.0, supplier_late_pct=12.0, fefo_cap_ratio=0.65)
        self.assertTrue(b2['fefo_feasible'])
        self.assertEqual(b2['effective_review_days'], 3.0)
        self.assertTrue(b2['safety_buffer_preserved'])
        self.assertEqual(b2['max_integer_review_with_buffer'], 3)


if __name__ == '__main__':
    unittest.main()
