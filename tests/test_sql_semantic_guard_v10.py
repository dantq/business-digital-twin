"""V10 unit tests for MT_05 comparison-product grouping fix, _top_n_limit, and semantic SQL guard."""
from __future__ import annotations

import unittest

from retail_app.sql_chat import (
    _comparison_sql,
    _store_group_intent,
    _top_n_limit,
    validate_sql_semantics,
)


class SqlSemanticGuardV10Tests(unittest.TestCase):
    def test_top_n_limit_ignores_store_id_before_channel(self):
        # Regression: "cửa hàng 3 kênh ONLINE" must NOT parse "3 kênh" as LIMIT 3!
        q = 'So sánh lợi nhuận gộp cửa hàng 3 kênh ONLINE từ 2026-09-01 đến 2026-09-30 và từ 2026-10-01 đến 2026-10-31'
        self.assertIsNone(_top_n_limit(q))
        # Explicit top 3 must still work
        self.assertEqual(_top_n_limit(q + ' top 3'), 3)
        self.assertEqual(_top_n_limit('5 sản phẩm bán chạy nhất tháng 10 năm 2026'), 5)

    def test_store_group_intent_does_not_override_product_top_k_with_store_filter(self):
        q = 'So sánh lợi nhuận gộp theo sản phẩm cửa hàng 3 kênh ONLINE từ 2026-09-01 đến 2026-09-30 và từ 2026-10-01 đến 2026-10-31 top 3'
        self.assertFalse(_store_group_intent(q))
        # Genuine store top-K without single store filter must still group by store
        self.assertTrue(_store_group_intent('Top 3 cửa hàng doanh thu cao nhất tháng 10 năm 2026'))

    def test_comparison_sql_groups_by_product_for_mt05_pattern(self):
        catalog = {'stores': [(3, 'Cửa hàng Q.5 — Chợ Lớn')], 'products': [], 'categories': [], 'suppliers': []}
        q = 'So sánh lợi nhuận gộp theo sản phẩm cửa hàng 3 kênh ONLINE từ 2026-09-01 đến 2026-09-30 và từ 2026-10-01 đến 2026-10-31 top 3'
        sql, _ = _comparison_sql(q, '2026-12-06T12:00:00+07:00', catalog=catalog)
        low = sql.lower()
        self.assertIn('master.products', low)
        self.assertIn('as product', low)
        self.assertIn('store_id = 3', low)
        self.assertIn("channel = 'online'", low)
        self.assertIn('limit 3', low)

        sem = validate_sql_semantics(
            sql,
            candidate_state={
                'metric': 'gross_profit',
                'branch_id': 3,
                'channel': 'ONLINE',
                'group_by': 'product',
                'top_k': 3,
                'cmp_start': '2026-09-01',
            },
        )
        self.assertTrue(sem['passed'], sem['issues'])

    def test_semantic_guard_catches_dimension_and_limit_mismatches(self):
        bad_sql = (
            "SELECT s.name AS store, SUM(net_sales) AS period_1, SUM(cogs) AS period_2 "
            "FROM dashboard_cache.daily_retail d JOIN master.stores s ON s.id = d.store_id "
            "WHERE d.store_id = 3 GROUP BY s.id, s.name LIMIT 5"
        )
        sem = validate_sql_semantics(
            bad_sql,
            candidate_state={
                'branch_id': 3,
                'channel': 'ONLINE',
                'group_by': 'product',
                'top_k': 3,
                'cmp_start': '2026-09-01',
            },
        )
        self.assertFalse(sem['passed'])
        joined = ' '.join(sem['issues'])
        self.assertIn('semantic_dim_mismatch', joined)
        self.assertIn('semantic_limit_mismatch', joined)
        self.assertIn('semantic_channel_filter_missing', joined)


if __name__ == '__main__':
    unittest.main()
