import unittest
from datetime import date, timedelta
from retail_app.forecast_models import evaluate, forecast, MODELS, score


class ModelTests(unittest.TestCase):
    def history(self, n):
        return [(date(2022, 1, 1)+timedelta(days=i), float(10+i % 7)) for i in range(n)]

    def test_weekly_pattern(self):
        h = self.history(200)
        result = evaluate(h)
        self.assertAlmostEqual(result['metrics']['mae'], 0)
        self.assertEqual(len(result['values']), 28)
        self.assertEqual(result['metrics']['selection_folds'], 3)

    def test_holdout_does_not_select_model(self):
        h = self.history(200)
        other = h[:-28]+[(d, v*100) for d, v in h[-28:]]
        a, b = evaluate(h), evaluate(other)
        self.assertEqual(a['model'], b['model'])
        self.assertEqual(a['candidates'], b['candidates'])
        self.assertEqual(a['spread'], b['spread'])
        self.assertEqual(a['lead_spreads'], b['lead_spreads'])
        self.assertEqual(a['metrics']['interval_nominal_coverage'], 0.9)
        self.assertEqual(a['metrics']['holdout_interval_coverage'], 1.0)
        self.assertEqual(b['metrics']['holdout_interval_coverage'], 0.0)
        self.assertEqual(a['metrics']['holdout_interval_days'], 28)
        self.assertEqual(len(a['metrics']['interval_by_lead_week']), 4)
        self.assertGreater(b['metrics']['mae'], a['metrics']['mae'])

    def test_zero_short_and_negative(self):
        self.assertEqual(evaluate([])['metrics']['status'], 'insufficient_history')
        h = [(d, 0) for d, _ in self.history(300)]
        self.assertIsNone(evaluate(h)['metrics']['wape'])
        negative = [(d, -10) for d, _ in h]
        self.assertEqual(evaluate(negative, nonnegative=False)['values'], [-10]*28)
        self.assertEqual(evaluate(negative)['values'], [0]*28)

    def test_evaluation_rejects_misaligned_or_invalid_sequences(self):
        with self.assertRaisesRegex(ValueError,'equal lengths'):
            score([1,2,3],[1,2])
        with self.assertRaisesRegex(ValueError,'non-empty'):
            score([],[])
        with self.assertRaisesRegex(ValueError,'non-finite'):
            score([1,float('nan')],[1,2])
        history=self.history(60)
        with self.assertRaisesRegex(ValueError,'strictly increasing'):
            evaluate([history[1],history[0]])
        with self.assertRaisesRegex(ValueError,'non-finite'):
            evaluate([(history[0][0],float('inf'))])

    def test_cash_horizon_and_unknown_model(self):
        result = evaluate(self.history(500), horizon=91)
        self.assertEqual(result['metrics']['holdout_days'], 91)
        self.assertEqual(len(result['values']), 91)
        with self.assertRaises(ValueError):
            forecast([], [], 'unknown')

    def test_dashboard_bands_use_validation_spread_for_each_lead_week(self):
        from retail_app.forecast import build
        start=date(2022,1,1)
        history=[
            (start+timedelta(days=index),float(100+2*index+(index%7)*3))
            for index in range(300)
        ]
        end=history[-1][0]
        data=dict(
            as_of=(end+timedelta(days=1)).isoformat()+'T00:00:00+07:00',
            start_date=start.isoformat(),
            daily=[dict(day=day.isoformat(),net_sales=value) for day,value in history],
            daily_units=[],cash_daily=[],inventory=[],
            liquidity=[dict(bank=100,till_cash=0)],obligations=[],
        )
        report=build(data,evaluation_cutoff=end)
        self.assertEqual(len(report['sales']),28)
        for lead,row in enumerate(report['sales']):
            interval=report['metrics']['interval_by_lead_week'][lead//7]
            self.assertEqual(row['interval_half_width'],round(interval['half_width']))
            self.assertLessEqual(row['low'],row['forecast'])
            self.assertGreaterEqual(row['high'],row['forecast'])

    def test_partial_day_excluded_and_cash_starts_tomorrow(self):
        from retail_app.forecast import build
        data = dict(as_of='2022-08-01T12:00:00+07:00', start_date='2022-01-01',
                    daily=[], daily_units=[], cash_daily=[], inventory=[],
                    liquidity=[dict(bank=100, till_cash=0)], obligations=[])
        original = build(data)
        data['daily'] = [dict(day='2022-08-01', net_sales=10**12)]
        self.assertEqual(original['sales'], build(data)['sales'])
        self.assertEqual(original['cash'][0]['ending'], '2022-08-08')

    def test_locked_holdout_is_excluded_from_dashboard_metrics(self):
        from retail_app.forecast import build
        start = date(2022, 1, 1)
        end = date(2026, 11, 19)
        all_days = [start+timedelta(days=i) for i in range((end-start).days)]
        daily = [dict(day=str(d), net_sales=float(100+d.weekday())) for d in all_days]
        units = [dict(day=str(d), units=float(10+d.weekday())) for d in all_days]
        data = dict(as_of='2026-11-19T12:00:00+07:00', start_date=str(start),
                    daily=daily, daily_units=units, cash_daily=[], inventory=[],
                    liquidity=[dict(bank=100, till_cash=0)], obligations=[])
        changed = dict(data, daily=[dict(row, net_sales=10**12) if row['day'] >= '2026-11-15' else row
                                   for row in daily])
        a = build(data, evaluation_cutoff=date(2026, 11, 14))
        b = build(changed, evaluation_cutoff=date(2026, 11, 14))
        automatic = build(data)
        self.assertEqual(automatic['metrics']['evaluation_cutoff'], '2026-11-14')
        self.assertEqual(a['metrics']['holdout_end'], '2026-11-14')
        self.assertEqual(a['metrics'], b['metrics'])
        self.assertEqual(a['models']['units']['metrics'], b['models']['units']['metrics'])
        self.assertNotEqual(a['sales'], b['sales'])

    def test_holdout_cutoff_requires_valid_lock_checksum(self):
        import hashlib
        import json
        import tempfile
        from pathlib import Path
        from retail_app.forecast import locked_evaluation_end
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            folder = root/'artifacts/ml/future-test'
            folder.mkdir(parents=True)
            raw = b'{"test_start":"2026-11-15"}'
            (folder/'forecast-lock.json').write_bytes(raw)
            pointer = dict(folder='artifacts/ml/future-test',
                           lock_sha256=hashlib.sha256(raw).hexdigest())
            pointer_path = root/'artifacts/ml/future-test-current.json'
            pointer_path.write_text(json.dumps(pointer),encoding='utf-8')
            self.assertEqual(locked_evaluation_end(root), date(2026, 11, 14))
            pointer['lock_sha256'] = 'tampered'
            pointer_path.write_text(json.dumps(pointer),encoding='utf-8')
            with self.assertRaises(RuntimeError):
                locked_evaluation_end(root)

    def test_locked_holdout_releases_once_evaluated(self):
        import hashlib, json, tempfile
        from pathlib import Path
        from retail_app.forecast import locked_evaluation_end
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            folder = root/'artifacts/ml/future-test'
            folder.mkdir(parents=True)
            raw = b'{"test_start":"2026-11-15"}'
            (folder/'forecast-lock.json').write_bytes(raw)
            (folder/'evaluation.json').write_text('{}', encoding='utf-8')
            pointer = dict(folder='artifacts/ml/future-test',
                           lock_sha256=hashlib.sha256(raw).hexdigest())
            (root/'artifacts/ml/future-test-current.json').write_text(json.dumps(pointer), encoding='utf-8')
            self.assertIsNone(locked_evaluation_end(root))

    def test_seasonal_yoy_weekday_recovers_monthly_multiplier(self):
        start = date(2023, 1, 1)
        history = []
        for i in range(1095):
            day = start + timedelta(days=i)
            mult = 1.4 if day.month in (11, 12) else 1.0
            history.append((day, 100.0 * mult))
        nov_days = [date(2025, 11, 1) + timedelta(days=i) for i in range(28)]
        # Feed through Oct 31 only; seasonal_yoy_weekday should still anticipate Nov 1.4x lift
        oct_end = [x for x in history if x[0] <= date(2025, 10, 31)]
        preds = forecast(oct_end, nov_days, 'seasonal_yoy_weekday')
        self.assertGreater(preds[0], 130.0)

    def test_cash_stress_accounts_for_week1_obligations(self):
        from retail_app.forecast import build
        start = date(2022, 1, 1)
        end = date(2022, 3, 1)
        days = [start + timedelta(days=i) for i in range((end - start).days)]
        data = dict(
            as_of='2022-03-01T00:00:00+07:00',
            start_date='2022-01-01',
            daily=[dict(day=str(d), net_sales=100.0) for d in days],
            daily_units=[],
            cash_daily=[dict(day=str(d), inflow=100.0, outflow=80.0) for d in days],
            inventory=[],
            liquidity=[dict(bank=1000.0, till_cash=0.0)],
            obligations=[dict(due_at='2022-03-03', outstanding=400.0)],
        )
        res = build(data, evaluation_cutoff=end)
        # Week 1 stressed inflow=70*7=490; stressed outflow=max(80*1.15*7=644, 400)=644 -> 846
        # If AP due=800 (> 644), stressed outflow must absorb 800
        data['obligations'] = [dict(due_at='2022-03-03', outstanding=800.0)]
        res2 = build(data, evaluation_cutoff=end)
        self.assertLess(res2['cash'][0]['stress_balance'], res['cash'][0]['stress_balance'])
        self.assertLess(res2['cash'][0]['stress_balance'], res2['cash'][0]['trend_balance'])
