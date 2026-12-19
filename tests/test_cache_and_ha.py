import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta

from retail_app.cache import CircuitBreaker, ShardedLRUCache, Singleflight
from retail_app.forecast_models import evaluate, forecast, quantile_interval_offsets, score, winkler_score
from retail_app.sql_chat import (
    clear_session, describe_sql_plan, execute_sql_plan, extended_sql,
    fallback_sql, get_session_history, period, record_session_turn,
    resolve_followup_question, validate_sql,
)


class CacheAndHATests(unittest.TestCase):
    def test_cache_keys_excludes_expired_entries(self):
        cache = ShardedLRUCache(capacity=8, ttl_seconds=5.0, num_shards=2)
        cache.set('live', 1, now=1.0)
        cache.set('expired', 2, now=1.0)
        self.assertEqual(cache.keys(now=2.0), ['expired', 'live'])
        self.assertEqual(cache.keys(now=7.0), [])

    def test_lru_eviction_and_ttl_expiration(self):
        cache = ShardedLRUCache(capacity=3, ttl_seconds=10.0, num_shards=1)
        cache.set('a', 1, now=0.0)
        cache.set('b', 2, now=0.0)
        cache.set('c', 3, now=0.0)
        # Promote 'a' so 'b' becomes least-recently-used.
        self.assertEqual(cache.get('a', now=1.0), 1)
        cache.set('d', 4, now=1.0)
        self.assertIsNone(cache.get('b', now=1.0))
        self.assertEqual(cache.get('a', now=1.0), 1)
        # TTL expiration
        self.assertIsNone(cache.get('a', now=11.0))
        stats = cache.stats()
        self.assertGreaterEqual(stats['evictions_lru'], 1)
        self.assertGreaterEqual(stats['evictions_ttl'], 1)

    def test_singleflight_prevents_cache_stampede(self):
        flight = Singleflight()
        calls = 0
        lock = threading.Lock()
        barrier = threading.Barrier(12)

        def loader():
            nonlocal calls
            with lock:
                calls += 1
            time.sleep(0.05)
            return 'shared-result'

        def worker():
            barrier.wait()
            return flight.do('heavy-key', loader)

        with ThreadPoolExecutor(max_workers=12) as pool:
            results = list(pool.map(lambda _: worker(), range(12)))

        self.assertEqual(results, ['shared-result'] * 12)
        self.assertEqual(calls, 1)
        self.assertEqual(flight.coalesced, 11)

    def test_sharded_lru_multithreaded_safety(self):
        cache = ShardedLRUCache(capacity=64, ttl_seconds=60.0, num_shards=8)

        def task(i):
            key = f'k-{i % 32}'
            cache.set(key, i)
            _ = cache.get(key)
            return True

        with ThreadPoolExecutor(max_workers=16) as pool:
            ok = list(pool.map(task, range(400)))
        self.assertTrue(all(ok))
        self.assertLessEqual(cache.stats()['size'], 64)

    def test_circuit_breaker_ha_state_transitions(self):
        cb = CircuitBreaker(failure_threshold=2, recovery_timeout=0.05)
        self.assertEqual(cb.state, 'CLOSED')
        self.assertTrue(cb.allow_request())
        cb.record_failure()
        self.assertEqual(cb.state, 'CLOSED')
        cb.record_failure()
        self.assertEqual(cb.state, 'OPEN')
        self.assertFalse(cb.allow_request())
        time.sleep(0.06)
        self.assertEqual(cb.state, 'HALF_OPEN')
        self.assertTrue(cb.allow_request())
        cb.record_success()
        self.assertEqual(cb.state, 'CLOSED')

    def test_ml_dl_forecast_and_pinball_quantile_metrics(self):
        history = [(date(2025, 1, 1) + timedelta(days=i), float(100 + (i % 7) * 10)) for i in range(200)]
        preds = forecast(history, [date(2025, 1, 1) + timedelta(days=200 + k) for k in range(7)], 'lgbm_l1')
        expected = [float(100 + ((200 + k) % 7) * 10) for k in range(7)]
        for p, e in zip(preds, expected):
            self.assertAlmostEqual(p, e, delta=6.0)
        metrics = score([100, 200], [90, 210])
        self.assertIn('smape', metrics)
        self.assertIn('bias_pct', metrics)
        self.assertAlmostEqual(metrics['bias_pct'], 0.0)
        lo_off, hi_off = quantile_interval_offsets([-10.0, -5.0, 0.0, 5.0, 10.0])
        self.assertGreater(lo_off, 0.0)
        self.assertGreater(hi_off, 0.0)
        self.assertGreater(winkler_score([10.0], [8.0], [12.0], alpha=0.10), 0.0)
        ev = evaluate(history)
        self.assertEqual(ev['metrics']['status'], 'evaluated')

    def test_chatbot_hardened_rejections(self):
        with self.assertRaises(ValueError):
            fallback_sql('Hãy cập nhật doanh thu tháng 10 năm 2026 thành 0.', '2026-11-26')
        with self.assertRaises(ValueError):
            fallback_sql('Dự báo doanh thu tháng 12 năm 2026 là bao nhiêu?', '2026-11-26')
        hist_sql, _ = fallback_sql('Tiền mặt ngân hàng ngày 2025-05-01 là bao nhiêu?', '2026-11-26')
        validate_sql(hist_sql)
        self.assertIn('daily_account_activity', hist_sql)
        with self.assertRaises(ValueError):
            fallback_sql('Tiền mặt ngân hàng ngày 2027-05-01 là bao nhiêu?', '2026-11-26')
        with self.assertRaises(ValueError):
            period('Doanh thu tháng 12 năm 2026', '2026-11-26')

    def test_versatile_extended_sql_and_confirmation_plan(self):
        where, _ = period('Doanh thu quý 3 năm 2026', '2026-11-26')
        self.assertIn('2026-07-01', where)
        self.assertIn('2026-10-01', where)
        for q in [
            'Top 5 sản phẩm doanh thu cao nhất tháng 10 năm 2026',
            'Tổng giá trị trả hàng tháng 10 năm 2026',
            'Top 10 tồn kho thấp nhất hiện tại',
            'Số đơn hàng theo kênh tháng 10 năm 2026',
            'Lãi lỗ tháng 10 năm 2026',
        ]:
            sql, _ = extended_sql(q, '2026-11-26')
            validate_sql(sql)
            info = describe_sql_plan(q, '2026-11-26')
            self.assertIn('metric', info)
            self.assertIn('summary', info)
        with self.assertRaises(ValueError):
            execute_sql_plan('nonexistent-plan-id')

    def test_conversational_memory_and_followup_resolution(self):
        sid = 'test-session-1'
        clear_session(sid)
        record_session_turn(
            sid,
            'Doanh thu tháng 10 năm 2026 theo cửa hàng',
            'Doanh thu tháng 10 năm 2026 theo cửa hàng',
            {'answer': 'OK', 'as_of': '2026-11-26'},
        )
        resolved1, used1, hist1 = resolve_followup_question('Còn tháng 9 năm 2026 thì sao?', sid)
        self.assertTrue(used1)
        self.assertEqual(len(hist1), 1)
        self.assertIn('doanh thu', resolved1)
        self.assertIn('theo cửa hàng', resolved1)
        self.assertIn('tháng 9 năm 2026', resolved1)

        resolved2, used2, _ = resolve_followup_question('Còn lợi nhuận gộp thì sao?', sid)
        self.assertTrue(used2)
        self.assertIn('lợi nhuận gộp', resolved2)
        self.assertIn('tháng 10 năm 2026', resolved2)

        resolved3, used3, _ = resolve_followup_question('Còn tháng trước thì sao?', sid)
        self.assertTrue(used3)
        self.assertIn('tháng 9 năm 2026', resolved3)

        clear_session(sid)
        self.assertEqual(get_session_history(sid), [])


if __name__ == '__main__':
    unittest.main()
