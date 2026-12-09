import math
import unittest
from datetime import date, timedelta
import numpy as np

from retail_app.calendar_signals import TET_DATES, holiday_phase, horizon_target_calendar, known_calendar_event
from retail_app.forecast_models import (
    adaptive_conformal_evaluate,
    asymmetric_conformal_quantiles,
    evaluate,
    forecast,
    forecast_evaluated,
    monotonic_lead_spreads,
)
from retail_app.panel_forecast import (
    GlobalPanelForecaster,
    HorizonAwareSingleSeriesForecaster,
    uncensor_stockout_series,
)
from retail_app.customer_clv import (
    fit_bgnbd,
    fit_gamma_gamma,
    predict_expected_purchases,
    predict_expected_value,
    predict_p_alive,
    validate_bgnbd_holdout,
)
from retail_app.forecast import newsvendor_order_quantity
from retail_app.assistant import answer_special_question


class ScientificUpgradesTests(unittest.TestCase):
    def test_calendar_signals_extend_past_2026_and_detect_events(self):
        self.assertIn(2027, TET_DATES)
        self.assertIn(2035, TET_DATES)
        # 2027 Tet is Feb 6 -> Jan 31 is 6 days before Tet -> (1, 0, 0)
        self.assertEqual(holiday_phase(date(2027, 1, 31)), (1, 0, 0))
        self.assertEqual(known_calendar_event(date(2027, 1, 31)), 'Tuần cao điểm giáp Tết')
        self.assertEqual(known_calendar_event(date(2027, 4, 10)), 'Ngày khuyến mãi định kỳ (10/20)')
        self.assertEqual(len(horizon_target_calendar(date(2028, 1, 26))), 15)

    def test_auto_ets_croston_monthday_ensemble_and_monotonic_aci(self):
        # Monotonic spreads enforcement
        self.assertEqual(monotonic_lead_spreads([10.0, 7.0, 12.0, 9.0]), [10.0, 10.0, 12.0, 12.0])
        # Asymmetric conformal quantiles preserve skewed upper/lower bounds
        lo, hi = asymmetric_conformal_quantiles([-5.0, -2.0, 1.0, 4.0, 20.0, 30.0], alpha=0.1)
        self.assertGreater(hi, lo)

        # Auto-ETS additive/multiplicative damped captures growing multiplicative weekly seasonal curve
        start = date(2024, 1, 1)
        hist_mult = [
            (start + timedelta(days=i), (100.0 + 0.8 * i) * (1.3 if (start + timedelta(days=i)).weekday() in (5, 6) else 0.9))
            for i in range(180)
        ]
        future = [start + timedelta(days=180 + k) for k in range(28)]
        preds_ets = forecast(hist_mult, future, 'auto_ets_damped')
        self.assertEqual(len(preds_ets), 28)
        sat_idx = next(idx for idx, d in enumerate(future) if d.weekday() == 5)
        tue_idx = next(idx for idx, d in enumerate(future) if d.weekday() == 1)
        self.assertGreater(preds_ets[sat_idx], preds_ets[tue_idx])  # Saturday > Tuesday

        # Croston-SBA outputs non-negative steady rate on intermittent zeros
        hist_sparse = [(start + timedelta(days=i), 12.0 if i % 6 == 0 else 0.0) for i in range(90)]
        preds_croston = forecast(hist_sparse, future[:7], 'croston_sba')
        self.assertTrue(all(0.5 < v < 5.0 for v in preds_croston))

        # Month-day hybrid captures monthly payday surge (day 10 & 25)
        hist_pay = [
            (start + timedelta(days=i), 500.0 if (start + timedelta(days=i)).day in (10, 25) else 100.0)
            for i in range(180)
        ]
        preds_md = forecast(hist_pay, [date(2024, 7, 10), date(2024, 7, 12)], 'monthday_hybrid')
        self.assertGreater(preds_md[0], preds_md[1] * 2.0)

        # Full evaluate() includes adaptive_ensemble + ACI diagnostics
        res = evaluate(hist_mult, horizon=28, nonnegative=True)
        model_names = {c['model'] for c in res['candidates']}
        self.assertIn('auto_ets_damped', model_names)
        self.assertIn('adaptive_ensemble', model_names)
        self.assertIsNotNone(res['metrics']['aci_coverage'])
        aci = adaptive_conformal_evaluate([100.0] * 28, [80.0] * 28, init_half_width=5.0, alpha=0.1, gamma=0.1)
        self.assertGreaterEqual(aci['coverage'], 0.65)

    def test_stockout_uncensoring_is_causal_and_bounded_below_by_observed(self):
        start = date(2025, 1, 1)
        dates = [start + timedelta(days=i) for i in range(22)]
        sales = [20.0] * 20 + [8.0, 999.0]  # day 21 is future relative to day 20
        oos = [0.0] * 20 + [10.0, 0.0]
        rec_a = uncensor_stockout_series(sales, dates, oos)
        sales_mut = list(sales)
        sales_mut[-1] = 1.0  # alter future after stockout day
        rec_b = uncensor_stockout_series(sales_mut, dates, oos)
        self.assertAlmostEqual(rec_a[20], rec_b[20])
        self.assertGreater(rec_a[20], sales[20])

    def test_global_panel_extrapolates_linear_trend_and_cqr_covers(self):
        start = date(2024, 1, 1)
        dates = [start + timedelta(days=i) for i in range(150)]
        # Series 2 has shifted upward slope beyond initial training range
        s1 = {'values': [50.0 + 0.3 * i + (i % 7) * 4.0 for i in range(150)], 'dates': dates}
        s2 = {'values': [200.0 + 2.0 * i + (i % 7) * 15.0 for i in range(150)], 'dates': dates}
        panel = GlobalPanelForecaster(horizon=14, min_history=28, max_iter=80).fit([
            {'values': s1['values'][:136], 'dates': dates[:136]},
            {'values': s2['values'][:136], 'dates': dates[:136]},
        ])
        pred, lo, hi = panel.predict(s2['values'][:136], dates[:136], horizon=14, return_intervals=True)
        # Trailing value at day 135 is ~470; local-scale model must extrapolate >= 420 (not collapse to early mean ~330)
        self.assertGreater(float(np.mean(pred)), 420.0)
        self.assertTrue(np.all(lo <= pred))
        self.assertTrue(np.all(hi >= pred))

        single = HorizonAwareSingleSeriesForecaster(horizon=14, min_history=28).fit(s2['values'][:136], dates[:136])
        p_s, lo_s, hi_s = single.predict(s2['values'][:136], dates[:136], return_intervals=True)
        self.assertEqual(len(p_s), 14)
        self.assertTrue(np.all(lo_s <= p_s))
        self.assertTrue(np.all(hi_s >= p_s))

    def test_bgnbd_gamma_gamma_properties_and_holdout_validation(self):
        rng = np.random.default_rng(42)
        n = 400
        T = np.full(n, 180.0)
        freq = rng.poisson(3.5, size=n).astype(float)
        # Recent vs dormant
        recency = np.where(freq > 0, rng.uniform(5.0, 175.0, size=n), 0.0)
        params = fit_bgnbd(freq, recency, T)
        self.assertTrue(all(params[k] > 0 for k in ('r', 'alpha', 'a', 'b')))

        # Monotonicity: for fixed frequency x=5 and T=180, higher recency t_x -> higher P(alive)
        p_low_rec = predict_p_alive(params, [5.0], [20.0], [180.0])[0]
        p_high_rec = predict_p_alive(params, [5.0], [175.0], [180.0])[0]
        self.assertGreater(p_high_rec, p_low_rec)

        exp_90 = predict_expected_purchases(params, 90.0, [5.0, 5.0], [20.0, 175.0], [180.0, 180.0])
        self.assertGreater(exp_90[1], exp_90[0])

        mon = np.where(freq >= 1, 250000.0 + rng.normal(0.0, 30000.0, size=n), 0.0)
        mon = np.maximum(mon, 10000.0)
        gg = fit_gamma_gamma(freq, mon)
        ev = predict_expected_value(gg, freq[freq >= 1], mon[freq >= 1])
        self.assertTrue(np.all(ev > 0))
        # Exact Fader-Hardie (2013) shrinkage mean must track sample mean closely
        self.assertAlmostEqual(float(np.mean(ev)), float(np.mean(mon[freq >= 1])), delta=20000.0)

        # Chronological holdout validator
        orders_by_cust = []
        cal_end = date(2025, 6, 30)
        hold_end = date(2025, 9, 28)
        for idx in range(120):
            start_c = date(2025, 1, 1) + timedelta(days=idx % 20)
            step = 10 if idx % 2 == 0 else 45
            cust_days = []
            d = start_c
            while d <= hold_end:
                if idx % 3 != 0 or d <= date(2025, 4, 1):
                    cust_days.append(d)
                d += timedelta(days=step)
            orders_by_cust.append(cust_days)
        val = validate_bgnbd_holdout(orders_by_cust, cal_end, hold_end)
        self.assertGreater(val['customers_evaluated'], 50)
        self.assertGreater(val['top_quartile_p_alive_actual_mean'], val['bottom_quartile_p_alive_actual_mean'])

    def test_perishable_newsvendor_respects_margin_and_shelf_life(self):
        # High margin SKU orders more safety stock than low margin SKU
        high_margin = newsvendor_order_quantity(
            10.0, available=50, incoming=0, purchase_multiple=1,
            demand_std=4.0, unit_price=200.0, unit_cost=100.0, shelf_life_days=90,
        )
        low_margin = newsvendor_order_quantity(
            10.0, available=50, incoming=0, purchase_multiple=1,
            demand_std=4.0, unit_price=110.0, unit_cost=100.0, shelf_life_days=90,
        )
        self.assertGreater(high_margin, low_margin)
        # Perishable cap prevents ordering beyond 0.65 * shelf_life
        short_life = newsvendor_order_quantity(
            10.0, available=0, incoming=0, purchase_multiple=1,
            demand_std=8.0, unit_price=300.0, unit_cost=100.0, shelf_life_days=14,
        )
        self.assertLessEqual(short_life, math.ceil(10.0 * max(7, int(14 * 0.65))))

    def test_forecast_evaluated_supports_adaptive_ensemble_and_build(self):
        from retail_app.forecast import build
        start = date(2024, 1, 1)
        rng = np.random.default_rng(7)
        days = [start + timedelta(days=i) for i in range(220)]
        hist = [(d, float(1000.0 + (i % 7) * 50.0 + rng.normal(0.0, 40.0))) for i, d in enumerate(days)]
        ev_res = evaluate(hist, horizon=28, nonnegative=True)
        ens_mock = {**ev_res, 'model': 'adaptive_ensemble'}
        preds = forecast_evaluated(hist, [days[-1] + timedelta(days=k) for k in range(1, 29)], ens_mock, nonnegative=True)
        self.assertEqual(len(preds), 28)
        self.assertTrue(all(math.isfinite(v) and v >= 0.0 for v in preds))
        # Ensure forecast.build() works cleanly even when adaptive_ensemble wins on real-like noisy series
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
        checkpoint = date(2026, 2, 18)  # 1 day after 2026 Tet (Feb 17) -> event on Feb 17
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

    def test_strict_split_cqr_preserves_disjoint_calibration_quantiles(self):
        start = date(2024, 1, 1)
        dates = [start + timedelta(days=i) for i in range(95)]
        rng = np.random.default_rng(123)
        series_list = [
            {'values': [40.0 + (i % 7) * 3.0 + float(rng.normal(0.0, 2.0)) for i in range(88)], 'dates': dates[:88]}
            for _ in range(6)
        ]
        strict_model = GlobalPanelForecaster(
            horizon=7, min_history=28, max_iter=50, enable_cqr=True, strict_split_cqr=True
        ).fit(series_list)
        pred, lo, hi = strict_model.predict(series_list[0]['values'], dates[:88], horizon=7, return_intervals=True)
        self.assertEqual(len(pred), 7)
        self.assertTrue(np.all(lo >= 0.0))
        self.assertTrue(np.all(hi > lo))


if __name__ == '__main__':
    unittest.main()
