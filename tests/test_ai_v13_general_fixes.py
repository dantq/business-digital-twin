"""Generalizable regression tests for V13 AI SQL & multi-turn upgrades.

Tests the 6 general capability classes upgraded in V13 without hardcoding any
specific benchmark string:
  1. Vietnamese date ranges (DD/MM/YYYY, D/M..D/M/YYYY, month ranges) & Q1-Q4 non-collision with districts.
  2. Lexical guards ("đồ ăn vặt" vs VAT, "trả lại cao nhất" vs store EBITDA, store inventory vs expiry rescue).
  3. Colloquial return normalization & combined AR+AP snapshot SQL.
  4. Category-filtered multi-metric & category-filtered product ranking (both fast rollup and store/channel CTE).
  5. Plural vs singular store pronoun disambiguation ("các chi nhánh đó" vs "kho đó") & category state persistence.
  6. Branch reset ("mở rộng ra toàn hệ thống thay vì chỉ cửa hàng...") across deep multi-turn chains.
"""
from __future__ import annotations

import unittest
from unittest.mock import patch

from retail_app.assistant import (
    _is_expiry_rescue_question,
    _is_store_ebitda_question,
)
from retail_app.conversation_state import empty_conversation_state, resolve_turn_with_state
from retail_app.sql_chat import (
    _is_vat_inclusive_request,
    _resolve_store_from_text,
    extended_sql,
    period,
    validate_sql,
)

MOCK_CATALOG = {
    'stores': [
        (1, 'Cửa hàng Bến Nghé — Q.1'),
        (2, 'Cửa hàng Võ Thị Sáu — Q.3'),
        (3, 'Cửa hàng Chợ Lớn — Q.5'),
        (4, 'Cửa hàng Phú Mỹ Hưng — Q.7'),
        (5, 'Cửa hàng Hàng Xanh — Bình Thạnh'),
        (6, 'Cửa hàng Phan Xích Long — Phú Nhuận'),
        (7, 'Cửa hàng Cộng Hòa — Tân Bình'),
        (8, 'Cửa hàng Quang Trung — Gò Vấp'),
        (9, 'Cửa hàng Thảo Điền — TP. Thủ Đức'),
        (10, 'Cửa hàng Ba Tháng Hai — Q.10'),
    ],
    'categories': [
        (1, 'Lương thực & Ngũ cốc'),
        (2, 'Thực phẩm khô & Đóng hộp'),
        (3, 'Đồ uống & Trà cà phê'),
        (4, 'Sữa & Sản phẩm từ sữa'),
        (5, 'Gia vị & Nấu nướng'),
        (6, 'Bánh kẹo & Đồ ăn vặt'),
    ],
    'products': [
        (1, 'Gạo thơm ST25 túi 5kg'),
        (2, 'Cà phê hòa tan G7 hộp 21 gói'),
        (3, 'Sữa tươi tiệt trùng Vinamilk lốc 4 hộp'),
    ],
    'suppliers': [(1, 'Công ty Phân phối Nam Bộ')],
}


class TestAIV13GeneralFixes(unittest.TestCase):
    def test_vietnamese_date_ranges_and_quarter_non_collision(self):
        w1, _ = period('Doanh thu từng ngày từ 05/04/2026 đến 18/04/2026', '2026-12-10T10:00:00+07:00')
        self.assertIn("DATE '2026-04-05'", w1)
        self.assertIn("DATE '2026-04-19'", w1)

        w2, _ = period('dt theo ngay tu 2/8 den 12/8/2026 kenh pos', '2026-12-10T10:00:00+07:00')
        self.assertIn("DATE '2026-08-02'", w2)
        self.assertIn("DATE '2026-08-13'", w2)

        w3, _ = period('Doanh thu từng tháng từ tháng 2 đến hết tháng 9/2026', '2026-12-10T10:00:00+07:00')
        self.assertIn("DATE '2026-02-01'", w3)
        self.assertIn("DATE '2026-10-01'", w3)

        # Disconnected multi-month in single-period query still rejected
        with self.assertRaises(ValueError):
            period('Doanh thu tháng 4 và tháng 5 năm 2026', '2026-12-10T10:00:00+07:00')

        # Quarter tokens q1/2026..q4/2026 must NEVER resolve as district stores Q.1/Q.3/Q.5/Q.7
        self.assertIsNone(_resolve_store_from_text('lai gop kenh online q3/2026', catalog=MOCK_CATALOG))
        self.assertIsNone(_resolve_store_from_text('doanh thu b2b q1/2026', catalog=MOCK_CATALOG))
        # Explicit district Q3 without /YYYY still resolves cleanly
        st = _resolve_store_from_text('doanh thu q3 vo thi sau thang 5/2026', catalog=MOCK_CATALOG)
        self.assertEqual(st[0], 2)

    def test_lexical_and_tool_routing_guards(self):
        # Unaccented 'do an vat' must not trigger VAT refusal, while true VAT still does
        self.assertFalse(_is_vat_inclusive_request('xem ton kho nhom banh keo do an vat o kho q5'))
        self.assertTrue(_is_vat_inclusive_request('doanh thu gom vat thang 9/2026'))

        # Return ranking must not false-trigger store EBITDA ("trả lại cao nhất" != "lãi cao nhất")
        self.assertFalse(_is_store_ebitda_question('Tháng 8/2026, ba chi nhánh nào phát sinh hàng khách trả lại cao nhất?'))
        self.assertTrue(_is_store_ebitda_question('Chi nhánh nào có EBITDA cao nhất quý 2/2026?'))

        # General store inventory balance mentioning transfer rationale must not trigger expiry rescue tool
        self.assertFalse(_is_expiry_rescue_question('Thống kê tổng số lượng và giá trị tồn kho hiện tại theo từng cửa hàng để cân đối điều chuyển.'))
        self.assertTrue(_is_expiry_rescue_question('Kế hoạch điều chuyển và xả hàng cận hạn trong 15 ngày tới'))

    @patch('retail_app.sql_chat._get_entity_catalog', return_value=MOCK_CATALOG)
    def test_category_filters_and_combined_ar_ap(self, _mock_cat):
        # Category-filtered multi-metric must include p.category_id filter
        sql_cat_mm, _ = extended_sql('Nhóm hàng Đồ uống & Trà cà phê tháng 6/2026 có giá vốn và lợi nhuận gộp bao nhiêu?', '2026-12-10T10:00:00+07:00')
        self.assertIn('p.category_id = 3', sql_cat_mm)
        validate_sql(sql_cat_mm)

        # Category + Top-K products must group by product, NOT collapse to 1 category row
        sql_cat_prod, _ = extended_sql('Top 5 sp doanh thu thuan cao nhat nhom gia vi nau nuong t5/2026', '2026-12-10T10:00:00+07:00')
        self.assertIn('p.category_id = 5', sql_cat_prod)
        self.assertIn('p.name AS product', sql_cat_prod)
        self.assertIn('LIMIT 5', sql_cat_prod)
        validate_sql(sql_cat_prod)

        # Category + Top-K products WITH store & channel filter must also group by product
        sql_cat_sc, _ = extended_sql('Top 4 sản phẩm số lượng bán cao nhất cửa hàng 8 kênh POS nhóm hàng Thực phẩm khô & Đóng hộp tháng 9/2026', '2026-12-10T10:00:00+07:00')
        self.assertIn('p.category_id = 2', sql_cat_sc)
        self.assertIn('o.store_id = 8', sql_cat_sc)
        self.assertIn("o.channel = 'POS'", sql_cat_sc)
        self.assertIn('p.name AS product', sql_cat_sc)
        validate_sql(sql_cat_sc)

        # Combined AR + AP query (via transactional double-entry balance_cache)
        sql_arap, _ = extended_sql('Tổng công nợ phải thu khách hàng và công nợ phải trả nhà cung cấp hiện tại là bao nhiêu?', '2026-12-10T10:00:00+07:00')
        self.assertIn('accounting.balance_cache', sql_arap)
        self.assertIn('ar_outstanding', sql_arap)
        self.assertIn('ap_outstanding', sql_arap)
        validate_sql(sql_arap)

        # Colloquial returns by branch & specific branch
        sql_ret_br, _ = extended_sql('Tháng 8/2026, năm chi nhánh nào phát sinh giá trị hàng khách trả lại cao nhất?', '2026-12-10T10:00:00+07:00')
        self.assertIn('sales.returns', sql_ret_br)
        self.assertIn('LIMIT 5', sql_ret_br)
        validate_sql(sql_ret_br)

    def test_multiturn_plural_pronoun_category_persistence_and_reset(self):
        stamp = '2026-12-10T10:00:00+07:00'

        # Chain A: plural store pronoun keeps GROUP BY store
        r1 = resolve_turn_with_state('Tổng doanh thu thuần theo từng chi nhánh quý 2/2026', None, stamp_iso=stamp, catalog=MOCK_CATALOG)
        s1 = r1['candidate_state']
        s1['last_result_reference'] = {'as_of': stamp, 'top_entity': {'store_id': 10, 'store_name': MOCK_CATALOG['stores'][9][1]}}
        r2 = resolve_turn_with_state('Đổi sang xem lợi nhuận gộp và giá vốn của các chi nhánh đó nhé.', {'conversation_state': s1, 'history': [('q1', 'a1')]}, stamp_iso=stamp, catalog=MOCK_CATALOG)
        self.assertEqual(r2['confidence'], 'CONFIDENT')
        self.assertEqual(r2['candidate_state']['group_by'], 'store')
        self.assertIsNone(r2['candidate_state']['branch'])

        # Chain B: category drill-down -> shrink top-K + metric switch -> reset branch keeping category & date
        b1 = resolve_turn_with_state('Tháng 9/2026 cửa hàng quận 10 bán doanh thu thuần theo từng nhóm hàng?', None, stamp_iso=stamp, catalog=MOCK_CATALOG)
        sb1 = b1['candidate_state']
        b2 = resolve_turn_with_state('Đi sâu vào nhóm Lương thực & Ngũ cốc đi, liệt kê 5 sản phẩm doanh thu cao nhất.', {'conversation_state': sb1, 'history': [('b1', 'a1')]}, stamp_iso=stamp, catalog=MOCK_CATALOG)
        sb2 = b2['candidate_state']
        self.assertEqual(sb2['filters'].get('category_id'), 1)
        self.assertEqual(sb2['branch']['store_id'], 10)
        self.assertEqual(sb2['date_range']['start'], '2026-09-01')
        self.assertEqual(sb2['group_by'], 'product')
        self.assertEqual(sb2['top_k'], 5)

        b3 = resolve_turn_with_state('Rút gọn lại top 3 thôi, xếp theo sản lượng bán ra nhé.', {'conversation_state': sb2, 'history': [('b1', 'a1'), ('b2', 'a2')]}, stamp_iso=stamp, catalog=MOCK_CATALOG)
        sb3 = b3['candidate_state']
        self.assertEqual(sb3['top_k'], 3)
        self.assertEqual(sb3['metric'], 'units_sold')
        self.assertEqual(sb3['filters'].get('category_id'), 1)
        self.assertEqual(sb3['date_range']['start'], '2026-09-01')

        b4 = resolve_turn_with_state('Mở rộng ra toàn hệ thống thay vì chỉ cửa hàng quận 10 xem top 3 sản lượng của nhóm hàng này.', {'conversation_state': sb3, 'history': [('b1', 'a1'), ('b2', 'a2'), ('b3', 'a3')]}, stamp_iso=stamp, catalog=MOCK_CATALOG)
        sb4 = b4['candidate_state']
        self.assertIsNone(sb4['branch'])
        self.assertEqual(sb4['filters'].get('category_id'), 1)
        self.assertEqual(sb4['date_range']['start'], '2026-09-01')
        self.assertEqual(sb4['top_k'], 3)

        # Chain C: singular "kho đó" pronoun + category persistence into sales follow-up
        c1 = resolve_turn_with_state('Tổng số lượng tồn kho hiện tại theo 6 ngành hàng.', None, stamp_iso=stamp, catalog=MOCK_CATALOG)
        c2 = resolve_turn_with_state('Lọc riêng tại kho Quang Trung Gò Vấp giúp tôi.', {'conversation_state': c1['candidate_state'], 'history': [('c1', 'a1')]}, stamp_iso=stamp, catalog=MOCK_CATALOG)
        sc2 = c2['candidate_state']
        self.assertEqual(sc2['branch']['store_id'], 8)
        c3 = resolve_turn_with_state('Trong nhóm Thực phẩm khô & Đóng hộp ở kho đó, 5 mặt hàng nào tồn ít nhất?', {'conversation_state': sc2, 'history': [('c1', 'a1'), ('c2', 'a2')]}, stamp_iso=stamp, catalog=MOCK_CATALOG)
        sc3 = c3['candidate_state']
        self.assertEqual(sc3['branch']['store_id'], 8)
        self.assertEqual(sc3['filters'].get('category_id'), 2)
        self.assertEqual(sc3['group_by'], 'product')
        self.assertEqual(sc3['top_k'], 5)
        self.assertEqual(sc3['sort_by'], 'ASC')


if __name__ == '__main__':
    unittest.main()
