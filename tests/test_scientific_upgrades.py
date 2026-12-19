import math
import unittest
from datetime import date, timedelta
import numpy as np

from retail_app.calendar_signals import TET_DATES, holiday_phase, horizon_target_calendar, known_calendar_event
from retail_app.forecast_models import (
    evaluate,
    forecast,
    forecast_evaluated,
    monotonic_lead_spreads,
    quantile_interval_offsets,
)
from retail_app.ml_dl_forecast import pinball_loss, winkler_score
from retail_app.panel_forecast import (
    GlobalPanelForecaster,
    HorizonAwareSingleSeriesForecaster,
    uncensor_stockout_series,
)
from retail_app.customer_clv import (
    LightGBMCLV,
    PyTorchResNetCLV,
    XGBoostCLV,
    build_clv_features,
    validate_ml_clv_holdout,
)
from retail_app.rl_inventory import (
    ACTION_MULTS,
    PPOFEFOAgent,
    PerishableFEFOEnv,
    rl_order_quantity,
)
from retail_app.assistant import answer_special_question


class ScientificUpgradesTests(unittest.TestCase):
    def test_calendar_signals_extend_past_2026_and_detect_events(self):
        self.assertIn(2027, TET_DATES)
        self.assertIn(2035, TET_DATES)
        self.assertEqual(holiday_phase(date(2027, 1, 31)), (1, 0, 0))
        self.assertEqual(known_calendar_event(date(2027, 1, 31)), 'Tuần cao điểm giáp Tết')
        self.assertEqual(known_calendar_event(date(2027, 4, 10)), 'Ngày khuyến mãi định kỳ (10/20)')
        self.assertEqual(len(horizon_target_calendar(date(2028, 1, 26))), 15)

    def test_ml_dl_models_pinball_winkler_and_monotonic_bounds(self):
        self.assertEqual(monotonic_lead_spreads([10.0, 7.0, 12.0, 9.0]), [10.0, 10.0, 12.0, 12.0])
        lo, hi = quantile_interval_offsets([-5.0, -2.0, 1.0, 4.0, 20.0, 30.0])
        self.assertGreater(hi, lo)
        self.assertGreater(pinball_loss([10.0, 20.0], [9.0, 18.0], 0.95), 0.0)
        self.assertGreater(winkler_score([10.0, 25.0], [8.0, 12.0], [12.0, 18.0], alpha=0.10), 4.0)

        start = date(2024, 1, 1)
        hist_mult = [
            (start + timedelta(days=i), (100.0 + 0.8 * i) * (1.3 if (start + timedelta(days=i)).weekday() in (5, 6) else 0.9))
            for i in range(180)
        ]
        future = [start + timedelta(days=180 + k) for k in range(28)]

        for mname in ('lgbm_l1', 'xgb_l1', 'dlinear_torch', 'gru_torch'):
            preds = forecast(hist_mult, future, mname)
            self.assertEqual(len(preds), 28)
            self.assertTrue(all(math.isfinite(v) and v >= 0.0 for v in preds))

        res = evaluate(hist_mult, horizon=28, nonnegative=True)
        model_names = {c['model'] for c in res['candidates']}
        self.assertIn('lgbm_l1', model_names)
        self.assertIn('dlinear_torch', model_names)
        self.assertIn('ml_dl_ensemble', model_names)
        self.assertIsNotNone(res['metrics']['winkler_90'])
        self.assertIsNotNone(res['metrics']['quantile_coverage_90'])

    def test_stockout_uncensoring_is_causal_and_bounded_below_by_observed(self):
        start = date(2025, 1, 1)
        dates = [start + timedelta(days=i) for i in range(22)]
        sales = [20.0] * 20 + [8.0, 999.0]
        oos = [0.0] * 20 + [10.0, 0.0]
        rec_a = uncensor_stockout_series(sales, dates, oos)
        sales_mut = list(sales)
        sales_mut[-1] = 1.0
        rec_b = uncensor_stockout_series(sales_mut, dates, oos)
        self.assertAlmostEqual(rec_a[20], rec_b[20])
        self.assertGreater(rec_a[20], sales[20])

    def test_global_panel_ml_and_dl_models_predict_ordered_quantiles(self):
        start = date(2024, 1, 1)
        dates = [start + timedelta(days=i) for i in range(150)]
        s1 = {'values': [50.0 + 0.3 * i + (i % 7) * 4.0 for i in range(150)], 'dates': dates}
        s2 = {'values': [200.0 + 2.0 * i + (i % 7) * 15.0 for i in range(150)], 'dates': dates}
        tr_sub = [
            {'values': s1['values'][:136], 'dates': dates[:136]},
            {'values': s2['values'][:136], 'dates': dates[:136]},
        ]
        for mtype in ('lgbm', 'dlinear', 'patchtst'):
            panel = GlobalPanelForecaster(horizon=14, min_history=28, model_type=mtype).fit(tr_sub)
            pred, lo, hi = panel.predict(s2['values'][:136], dates[:136], horizon=14, return_intervals=True)
            self.assertEqual(len(pred), 14)
            self.assertTrue(np.all(lo <= pred + 1e-6))
            self.assertTrue(np.all(hi + 1e-6 >= pred))

        single = HorizonAwareSingleSeriesForecaster(horizon=14, min_history=28).fit(s2['values'][:136], dates[:136])
        p_s, lo_s, hi_s = single.predict(s2['values'][:136], dates[:136], return_intervals=True)
        self.assertEqual(len(p_s), 14)
        self.assertTrue(np.all(lo_s <= p_s + 1e-6))
        self.assertTrue(np.all(hi_s + 1e-6 >= p_s))

    def test_ml_dl_clv_models_and_holdout_validation(self):
        rng = np.random.default_rng(42)
        n = 300
        T = rng.uniform(60.0, 240.0, size=n)
        freq = rng.poisson(3.0, size=n).astype(float)
        rec = np.where(freq > 0, rng.uniform(10.0, T * 0.95), 0.0)
        mon = rng.uniform(80000.0, 350000.0, size=n)
        X = build_clv_features(freq, rec, T, mon)
        y_ord = np.maximum(0.0, (freq / np.maximum(T, 1.0)) * 90.0 * (rec / np.maximum(T, 1.0)) + rng.normal(0.0, 0.2, size=n))
        y_mon = mon * rng.uniform(0.85, 1.15, size=n)

        for cls in (LightGBMCLV, XGBoostCLV, PyTorchResNetCLV):
            mdl = cls().fit(X, y_ord, y_mon)
            p, o, m = mdl.predict(X[:10])
            self.assertEqual(len(p), 10)
            self.assertTrue(np.all((p >= 0.0) & (p <= 1.0)))
            self.assertTrue(np.all(o >= 0.0))
            self.assertTrue(np.all(m >= 0.0))

        orders_by_cust = []
        cal_end = date(2025, 6, 30)
        hold_end = date(2025, 9, 28)
        for idx in range(150):
            start_c = date(2025, 1, 1) + timedelta(days=idx % 20)
            step = 10 if idx % 2 == 0 else 45
            cust_days = []
            d = start_c
            while d <= hold_end:
                if idx % 3 != 0 or d <= date(2025, 4, 1):
                    cust_days.append(d)
                d += timedelta(days=step)
            orders_by_cust.append(cust_days)
        val = validate_ml_clv_holdout(orders_by_cust, cal_end, hold_end, model_type='lgbm')
        self.assertGreater(val['customers_evaluated'], 50)
        self.assertGreaterEqual(val['top_quartile_p_alive_actual_mean'], val['bottom_quartile_p_alive_actual_mean'])

    def test_rl_perishable_fefo_env_and_ppo_order_caps(self):
        env = PerishableFEFOEnv(shelf_life_days=7, lead_days=1, review_days=2, pack_size=6, seed=42)
        state = env.reset(init_rate=6.0)
        self.assertEqual(len(state), 10)
        next_s, reward, done, info = env.step(4)
        self.assertEqual(len(next_s), 10)
        self.assertTrue(math.isfinite(reward))
        self.assertFalse(done)
        self.assertIn('profit', info)

        agent = PPOFEFOAgent(seed=42)
        res_order = rl_order_quantity(
            daily_rate=10.0, available=0, incoming=0, purchase_multiple=6,
            unit_price=25200.0, unit_cost=18000.0, shelf_life_days=7, agent=agent,
        )
        self.assertGreaterEqual(res_order['quantity'], 0)
        self.assertLessEqual(res_order['quantity'], math.ceil(10.0 * 7 * 0.85) + 6)
        self.assertIn(res_order['action_mult'], ACTION_MULTS)

    def test_forecast_evaluated_supports_ml_dl_ensemble_and_build(self):
        from retail_app.forecast import build
        start = date(2024, 1, 1)
        rng = np.random.default_rng(7)
        days = [start + timedelta(days=i) for i in range(220)]
        hist = [(d, float(1000.0 + (i % 7) * 50.0 + rng.normal(0.0, 40.0))) for i, d in enumerate(days)]
        ev_res = evaluate(hist, horizon=28, nonnegative=True)
        ens_mock = {**ev_res, 'model': 'ml_dl_ensemble'}
        preds = forecast_evaluated(hist, [days[-1] + timedelta(days=k) for k in range(1, 29)], ens_mock, nonnegative=True)
        self.assertEqual(len(preds), 28)
        self.assertTrue(all(math.isfinite(v) and v >= 0.0 for v in preds))
        data = dict(
            as_of=(days[-1] + timedelta(days=1)).isoformat() + 'T00:00:00+07:00',
            start_date=str(days[0]),
            daily=[dict(day=str(d), net_sales=v) for d, v in hist],
            daily_units=[dict(day=str(d), units=max(1.0, v / 10.0)) for d, v in hist],
            cash_daily=[dict(day=str(d), inflow=v, outflow=v * 0.8) for d, v in hist],
            inventory=[],
            liquidity=[dict(bank=1000.0, till_cash=0.0)],
            obligations=[],
        )
        rep = build(data, evaluation_cutoff=days[-1])
        self.assertEqual(len(rep['sales']), 28)
        self.assertEqual(len(rep['cash']), 13)

    def test_bh_fdr_anomaly_and_calendar_context_annotation(self):
        checkpoint = date(2026, 2, 18)
        start = checkpoint - timedelta(days=80)
        daily = []
        for offset in range(80):
            day = start + timedelta(days=offset)
            val = 1000.0 if day == date(2026, 2, 17) else 100.0
            daily.append({'day': str(day), 'net_sales': val, 'cogs': 40.0})
        res = answer_special_question(
            'Phát hiện bất thường doanh thu 7 ngày',
            {'as_of': checkpoint.isoformat(), 'daily': daily},
        )
        self.assertEqual(len(res['rows']), 1)
        self.assertEqual(res['rows'][0]['day'], '2026-02-17')
        self.assertEqual(res['rows'][0]['calendar_context'], 'Kỳ nghỉ Tết Âm lịch')
        self.assertLessEqual(res['rows'][0]['fdr_adjusted_p'], 0.05)


if __name__ == '__main__':
    unittest.main()
