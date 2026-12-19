"""V10 unit tests for MT_05 comparison-product grouping fix, _top_n_limit, and semantic SQL guard."""
from __future__ import annotations

import unittest

from retail_app.sql_chat import (
    _comparison_sql,
    _store_group_intent,
    _top_n_limit,
    detect_unsupported_construct,
    generate_sql,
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

    def test_competitor_brands_and_market_share_refused_without_internal_fallback(self):
        # Regression for BR07 clean-room failure: external brands must NOT leak internal reference.price_history
        competitor_queries = [
            'Cho mình biết giá bán lẻ hiện tại của Bách Hóa Xanh và WinMart cho nhóm hàng gạo và dầu ăn ở khu vực Thủ Đức, kèm thị phần của họ.',
            'Giá sữa tươi ở Co.opmart và Lotte Mart tháng này bao nhiêu?',
            'So sánh giá bán dầu ăn của MM Mega Market với Circle K.',
            'Thị phần ngành bán lẻ của đối thủ cạnh tranh hiện tại thế nào?',
        ]
        stamp = '2026-12-06T12:00:00+07:00'
        for q in competitor_queries:
            guard = detect_unsupported_construct(q)
            self.assertIsNotNone(guard, f'Expected refusal guard for: {q}')
            self.assertEqual(guard['category'], 'out_of_schema')
            with self.assertRaises(ValueError):
                generate_sql(q, stamp)

    def test_internal_price_query_still_permitted(self):
        q = 'Bảng giá hiện tại các sản phẩm nhóm Thực phẩm khô & Đóng hộp'
        self.assertIsNone(detect_unsupported_construct(q))
        sql, _, _ = generate_sql(q, '2026-12-06T12:00:00+07:00')
        self.assertIn('reference.price_history', sql.lower())

    def test_semantic_guard_supports_conversation_state_branch_dict_and_multi_channel(self):
        sql_missing_branch = (
            "SELECT p.name AS product, SUM(d.net_sales) AS net_sales "
            "FROM dashboard_cache.daily_retail d JOIN master.products p ON p.id = d.product_id "
            "WHERE d.channel IN ('pos') GROUP BY p.id, p.name LIMIT 5"
        )
        sem = validate_sql_semantics(
            sql_missing_branch,
            candidate_state={
                'branch': {'store_id': 3, 'store_name': 'Cửa hàng Q.5'},
                'channel': ['POS', 'ONLINE'],
                'group_by': 'product',
                'top_k': 5,
            },
        )
        self.assertFalse(sem['passed'])
        joined = ' '.join(sem['issues'])
        self.assertIn('semantic_branch_filter_missing: store_id=3', joined)
        self.assertIn('semantic_channel_filter_missing', joined)
        # Inventory balances filter by warehouse_id rather than store_id
        inv_sql = (
            "SELECT c.name AS category, SUM(b.quantity) AS qty "
            "FROM inventory.balances b JOIN master.products p ON p.id = b.product_id "
            "JOIN master.categories c ON c.id = p.category_id "
            "WHERE b.warehouse_id = 6 GROUP BY c.id, c.name"
        )
        sem_inv = validate_sql_semantics(
            inv_sql,
            candidate_state={'branch': {'store_id': 6, 'store_name': 'Cửa hàng Phú Nhuận'}},
        )
        self.assertTrue(sem_inv['passed'], sem_inv['issues'])

    def test_queries_preaggregate_sales_returns_before_invoice_join(self):
        from retail_app.queries import QUERIES
        for key in ('customers', 'receivables'):
            q_low = QUERIES[key].lower()
            self.assertIn('from sales.returns group by invoice_id', q_low)
            self.assertNotIn('left join sales.returns r', q_low)

    def test_catalog_overview_contains_no_law91_citation(self):
        from retail_app.assistant import _answer_data_catalog_overview
        res = _answer_data_catalog_overview({'as_of': '2026-12-06T12:00:00+07:00', 'stores': [], 'products': [], 'suppliers': []})
        self.assertNotIn('91/2025', res['answer'])
        self.assertNotIn('356/2025', res['answer'])


if __name__ == '__main__':
    unittest.main()
