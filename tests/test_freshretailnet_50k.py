import importlib.util
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

from scripts.experiment_freshretailnet_50k import (
    compute_stockout_stats,
    evaluate_freshretailnet,
    select_top_store_skus,
    validate_split_dates,
)

HAS_PARQUET = bool(importlib.util.find_spec('pandas') and importlib.util.find_spec('pyarrow'))


class FreshRetailNetValidationTests(unittest.TestCase):
    def test_validate_split_dates_accepts_disjoint_contiguous_split(self):
        start = date(2024, 3, 28)
        train_dates = [start + timedelta(days=i) for i in range(90)]
        eval_dates = [train_dates[-1] + timedelta(days=1 + i) for i in range(7)]

        got_train, got_eval = validate_split_dates(train_dates, eval_dates)

        self.assertEqual(len(got_train), 90)
        self.assertEqual(len(got_eval), 7)
        self.assertEqual(got_train[-1] + timedelta(days=1), got_eval[0])

    def test_validate_split_dates_rejects_overlap_gap_and_short_history(self):
        start = date(2024, 3, 28)
        train_90 = [start + timedelta(days=i) for i in range(90)]

        # Overlapping date
        with self.assertRaisesRegex(ValueError, 'strictly disjoint'):
            validate_split_dates(train_90, [train_90[-1], train_90[-1] + timedelta(days=1)])

        # Gap between train and eval
        with self.assertRaisesRegex(ValueError, 'immediately follow'):
            validate_split_dates(train_90, [train_90[-1] + timedelta(days=2)])

        # Too short training history for ML (LOOKBACK + HORIZON = 84)
        short_train = [start + timedelta(days=i) for i in range(83)]
        with self.assertRaisesRegex(ValueError, 'Need at least 84'):
            validate_split_dates(short_train, [short_train[-1] + timedelta(days=1)])

    @unittest.skipUnless(HAS_PARQUET, 'pandas and pyarrow are installed in .venv')
    def test_select_top_store_skus_uses_training_volume_only(self):
        import pandas as pd

        train_df = pd.DataFrame([
            {'store_id': 2, 'product_id': 10, 'dt': '2024-03-28', 'sale_amount': 5.0, 'stock_hour6_22_cnt': 0},
            {'store_id': 1, 'product_id': 20, 'dt': '2024-03-28', 'sale_amount': 5.0, 'stock_hour6_22_cnt': 0},
            {'store_id': 3, 'product_id': 30, 'dt': '2024-03-28', 'sale_amount': 1.0, 'stock_hour6_22_cnt': 0},
        ])
        selected, volumes = select_top_store_skus(train_df, limit=2)

        # Deterministic tie-break: (1, 20) before (2, 10), and (3, 30) excluded.
        self.assertEqual(selected, [(1, 20), (2, 10)])
        self.assertEqual(volumes[(1, 20)], 5.0)
        self.assertNotIn((3, 30), volumes)

    @unittest.skipUnless(HAS_PARQUET, 'pandas and pyarrow are installed in .venv')
    def test_compute_stockout_stats_and_end_to_end_stratification(self):
        import pandas as pd

        sample = pd.DataFrame([
            {'sale_amount': 4.0, 'stock_hour6_22_cnt': 0},
            {'sale_amount': 2.0, 'stock_hour6_22_cnt': 3},
            {'sale_amount': 6.0, 'stock_hour6_22_cnt': 0},
        ])
        stats = compute_stockout_stats(sample)
        self.assertEqual(stats['rows'], 3)
        self.assertEqual(stats['stockout_days'], 1)
        self.assertEqual(stats['in_stock_days'], 2)
        self.assertAlmostEqual(stats['stockout_day_rate'], 1.0 / 3.0)
        self.assertAlmostEqual(stats['mean_sale_in_stock'], 5.0)
        self.assertAlmostEqual(stats['mean_sale_stockout'], 2.0)

        # Build synthetic 90-day train + 7-day eval parquet fixture
        start = date(2024, 3, 28)
        train_rows = []
        eval_rows = []
        series_defs = [
            (1, 101, 5.0),
            (1, 102, 3.0),
            # High eval volume but tiny train volume: must NOT be picked when limit=2
            (9, 999, 0.1),
        ]
        for store_id, product_id, base_sale in series_defs:
            for offset in range(90):
                day = start + timedelta(days=offset)
                train_rows.append({
                    'store_id': store_id,
                    'product_id': product_id,
                    'dt': day.isoformat(),
                    'sale_amount': base_sale + (offset % 7) * 0.2,
                    'stock_hour6_22_cnt': 2 if offset % 5 == 0 else 0,
                })
            for offset in range(90, 97):
                day = start + timedelta(days=offset)
                is_oos = (offset % 2 == 0)
                eval_sale = 999.0 if store_id == 9 else (base_sale * (0.5 if is_oos else 1.0))
                eval_rows.append({
                    'store_id': store_id,
                    'product_id': product_id,
                    'dt': day.isoformat(),
                    'sale_amount': eval_sale,
                    'stock_hour6_22_cnt': 4 if is_oos else 0,
                })

        with tempfile.TemporaryDirectory() as tmp_dir:
            train_path = Path(tmp_dir) / 'train.parquet'
            eval_path = Path(tmp_dir) / 'eval.parquet'
            pd.DataFrame(train_rows).to_parquet(train_path, index=False)
            pd.DataFrame(eval_rows).to_parquet(eval_path, index=False)

            report = evaluate_freshretailnet(train_path, eval_path, series_limit=2, include_ml=False)

        self.assertEqual(set(report['per_series_metrics'].keys()), {'store_1__sku_101', 'store_1__sku_102'})
        self.assertEqual(report['split']['train_days'], 90)
        self.assertEqual(report['split']['eval_days'], 7)
        self.assertEqual(report['split']['n_eval_observations'], 14)
        in_stock_n = report['stratified_metrics']['in_stock_only']['n_obs']
        oos_n = report['stratified_metrics']['stockout_days']['n_obs']
        self.assertEqual(in_stock_n + oos_n, 14)
        self.assertGreater(in_stock_n, 0)
        self.assertGreater(oos_n, 0)
        self.assertIn('lgbm_l1', report['aggregate_metrics'])
        self.assertIn('dlinear_torch', report['aggregate_metrics'])

    def test_double_dqn_updates_per_epoch_equal_budget_smoke(self):
        import numpy as np
        from retail_app.rl_inventory import ACTION_DIM, DoubleDQNFEFOAgent, PerishableFEFOEnv

        env = PerishableFEFOEnv(shelf_life_days=7, lead_days=1, review_days=2, pack_size=6, seed=7)
        dem = np.full(20, 8.0, dtype=float)
        fc = np.full(20, 8.0, dtype=float)
        wid = np.full(20, 3.0, dtype=float)
        episodes = [(env, {'demand_trace': dem, 'forecast_daily': fc, 'forecast_width': wid, 'init_rate': 8.0, 'init_aging_frac': 0.0}) for _ in range(15)]
        agent = DoubleDQNFEFOAgent(lr=1e-3, gamma=0.98, seed=42)
        agent.train_on_episodes(episodes, n_epochs=1, updates_per_epoch=2)
        act = agent.select_action(env.reset(demand_trace=dem, forecast_daily=fc, forecast_width=wid, init_rate=8.0), epsilon=0.0)
        self.assertIn(act, range(ACTION_DIM))

    def test_decoupled_ppo_agent_save_load_roundtrip_and_mult_adaptivity(self):
        import numpy as np
        from retail_app.rl_inventory import ACTION_DIM, PPOFEFOAgent, PerishableFEFOEnv, rl_order_quantity

        env = PerishableFEFOEnv(shelf_life_days=7, lead_days=1, review_days=2, pack_size=6, seed=11)
        dem = np.full(20, 8.0, dtype=float)
        fc = np.full(20, 8.0, dtype=float)
        wid = np.full(20, 3.0, dtype=float)
        episodes = [(env, {'demand_trace': dem, 'forecast_daily': fc, 'forecast_width': wid, 'init_rate': 8.0, 'init_aging_frac': 0.0}) for _ in range(8)]
        agent = PPOFEFOAgent(lr=2e-3, gamma=0.98, gae_lambda=0.95, clip_eps=0.20, seed=42)
        self.assertTrue(hasattr(agent.net, 'actor') and hasattr(agent.net, 'critic'))
        agent.train_on_episodes(episodes, n_epochs=2, ppo_iters=2)
        with tempfile.TemporaryDirectory() as tmp_dir:
            ckpt = Path(tmp_dir) / 'ppo_test.pt'
            agent.save(ckpt)
            loaded = PPOFEFOAgent.load(ckpt)
            res = rl_order_quantity(
                daily_rate=8.0, available=6, incoming=0, purchase_multiple=6,
                lead_days=1.0, review_days=2, demand_std=1.5, unit_price=25200.0,
                unit_cost=18000.0, shelf_life_days=7, agent=loaded,
            )
            self.assertIn(res['action_idx'], range(ACTION_DIM))
            self.assertEqual(res['policy_source'], 'ppo_fefo_trained')
            self.assertGreaterEqual(res['quantity'], 0)


if __name__ == '__main__':
    unittest.main()
