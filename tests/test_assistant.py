import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

from retail_app.assistant import answer_special_question


def forecast_snapshot():
    start = date(2026, 11, 28)
    forecast_days = [
        {
            'day': str(start + timedelta(days=index + 1)),
            'forecast': 1000 + index,
            'forecast_units': 10 + index,
            'low': 900 + index,
            'high': 1100 + index,
        }
        for index in range(28)
    ]
    return {
        'as_of': '2026-11-28T14:00:00+07:00',
        'forecast': {
            'sales': forecast_days,
            'cash': [
                {'week': 1, 'known_balance': 100, 'trend_balance': 110, 'stress_balance': 80},
                {'week': 2, 'known_balance': 120, 'trend_balance': 130, 'stress_balance': 70},
            ],
            'replenishment': [
                {'store': 'A', 'product': 'P1', 'suggested_units': 12, 'available': 2, 'incoming': 0},
            ],
            'metrics': {'wape': 0.1},
            'notes': ['Forecast assumption'],
        },
    }


class AssistantToolTests(unittest.TestCase):
    def test_customer_recency_question_returns_checkpointed_aggregate(self):
        data = {
            'as_of': '2026-11-28T14:00:00+07:00',
            'customer_groups': [{
                'group': 'Lâu chưa quay lại',
                'customers': 23,
                'net_spend': 450000,
                'purchases': 31,
            }],
        }
        result = answer_special_question('Có bao nhiêu khách lâu chưa quay lại?', data)
        self.assertEqual(result['source'], 'decision_support')
        self.assertEqual(result['rows'][0]['customers'], 23)
        self.assertIn('không phải xác nhận khách đã rời bỏ', result['answer'])

    def test_forecast_obeys_requested_horizon_and_available_limit(self):
        data = forecast_snapshot()
        with patch.dict('os.environ', {'RETAIL_AI_MODEL': ''}):
            result = answer_special_question('Dự báo doanh thu 7 ngày tới', data)
            too_long = answer_special_question('Dự báo doanh thu 30 ngày', data)
        self.assertEqual(result['source'], 'forecast')
        self.assertEqual(len(result['rows']), 7)
        self.assertIn('7 ngày', result['answer'])
        self.assertEqual(too_long['rows'], [])
        self.assertIn('tối đa 28 ngày', too_long['answer'])

    def test_numeric_forecast_summary_is_deterministic(self):
        with patch.dict('os.environ', {'RETAIL_AI_MODEL': 'configured-local-model'}):
            with patch('retail_app.local_ai.chat') as model:
                result = answer_special_question('Dự báo doanh thu 7 ngày tới', forecast_snapshot())
                model.assert_not_called()
        self.assertIn('7.021 VND', result['answer'])
        self.assertIn('Dự báo xác định', result['mode'])

    def test_cash_forecast_keeps_scenarios_separate(self):
        data = forecast_snapshot()
        with patch.dict('os.environ', {'RETAIL_AI_MODEL': ''}):
            result = answer_special_question('Dự báo dòng tiền tuần tới', data)
        self.assertEqual(len(result['rows']), 1)
        self.assertEqual(result['rows'][0]['trend_balance'], 110)
        self.assertIn('không cộng chúng với nhau', result['answer'])

    def test_inventory_forecast_returns_suggested_replenishment(self):
        data = forecast_snapshot()
        with patch.dict('os.environ', {'RETAIL_AI_MODEL': ''}):
            result = answer_special_question('Đề xuất nhập hàng tồn kho', data)
        self.assertEqual(result['rows'][0]['suggested_units'], 12)
        self.assertIn('đơn mua đã được phê duyệt', result['answer'])

    def test_forecast_does_not_substitute_revenue_for_unsupported_metrics(self):
        with patch.dict('os.environ', {'RETAIL_AI_MODEL': ''}):
            profit = answer_special_question('Dự báo lợi nhuận tháng tới', forecast_snapshot())
            ambiguous = answer_special_question('Dự báo 7 ngày tới', forecast_snapshot())
        self.assertEqual(profit['rows'], [])
        self.assertIn('chưa có mô hình', profit['answer'])
        self.assertIn('Bạn muốn dự báo', ambiguous['answer'])

    def test_anomaly_detection_excludes_partial_checkpoint_day(self):
        checkpoint = date(2026, 11, 28)
        start = checkpoint - timedelta(days=70)
        daily = []
        for offset in range(70):
            day = start + timedelta(days=offset)
            value = 1000 if day == checkpoint - timedelta(days=1) else 100
            daily.append({'day': str(day), 'net_sales': value, 'cogs': 40})
        daily.append({'day': str(checkpoint), 'net_sales': 9000, 'cogs': 40})
        data = {'as_of': checkpoint.isoformat(), 'daily': daily}
        with patch.dict('os.environ', {'RETAIL_AI_MODEL': ''}):
            result = answer_special_question('Phát hiện bất thường doanh thu', data)
        self.assertEqual(len(result['rows']), 1)
        self.assertEqual(result['rows'][0]['day'], '2026-11-27')
        self.assertEqual(result['rows'][0]['baseline'], 100)
        self.assertIn('không xác định nguyên nhân', result['answer'])

    def test_anomaly_detector_supports_gross_profit_metric(self):
        checkpoint = date(2026, 11, 28)
        start = checkpoint - timedelta(days=70)
        daily = []
        for offset in range(70):
            day = start + timedelta(days=offset)
            gross_profit = 100 if day != checkpoint - timedelta(days=1) else 500
            daily.append({'day': str(day), 'net_sales': gross_profit + 50, 'cogs': 50})
        with patch.dict('os.environ', {'RETAIL_AI_MODEL': ''}):
            result = answer_special_question(
                'Phát hiện bất thường lợi nhuận gộp',
                {'as_of': checkpoint.isoformat(), 'daily': daily},
            )
        self.assertEqual(result['rows'][0]['metric'], 'Lợi nhuận gộp')
        self.assertEqual(result['rows'][0]['actual'], 500)

    def test_anomaly_tool_refuses_unsupported_inventory_series(self):
        with patch.dict('os.environ', {'RETAIL_AI_MODEL': ''}):
            result = answer_special_question('Có bất thường tồn kho không?', {'daily': []})
        self.assertEqual(result['rows'], [])
        self.assertIn('chưa có chuỗi lịch sử', result['answer'])

    def test_anomaly_tool_reports_insufficient_history(self):
        today = date(2026, 11, 28)
        daily = [
            {'day': str(today - timedelta(days=offset)), 'net_sales': 100, 'cogs': 40}
            for offset in range(1, 10)
        ]
        with patch.dict('os.environ', {'RETAIL_AI_MODEL': ''}):
            result = answer_special_question(
                'Phát hiện bất thường doanh thu',
                {'as_of': today.isoformat(), 'daily': daily},
            )
        self.assertEqual(result['rows'], [])
        self.assertIn('Chưa đủ dữ liệu lịch sử', result['answer'])

    def test_document_search_cites_relative_source_and_ignores_other_formats(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / 'returns.md').write_text(
                '# Chính sách\nQuy trình đổi trả sản phẩm trong vòng bảy ngày.',
                encoding='utf-8',
            )
            (root / 'unrelated.txt').write_text('Hướng dẫn vệ sinh cửa hàng.', encoding='utf-8')
            (root / 'private.pdf').write_bytes(b'not indexed')
            with patch.dict('os.environ', {'RETAIL_AI_MODEL': ''}):
                result = answer_special_question(
                    'Chính sách quy trình đổi trả sản phẩm là gì?',
                    {'as_of': '2026-11-28'},
                    knowledge_root=root,
                )
        self.assertEqual(result['source'], 'knowledge_base')
        self.assertEqual(result['sources'][0]['source'], 'returns.md')
        self.assertNotIn(str(root), result['sources'][0]['source'])
        self.assertIn('bảy ngày', result['rows'][0]['excerpt'])

    def test_explicit_document_intent_takes_priority_over_forecast_intent(self):
        with tempfile.TemporaryDirectory() as temporary:
            Path(temporary, 'guide.md').write_text(
                'Hướng dẫn dự báo dòng tiền theo ba kịch bản.',
                encoding='utf-8',
            )
            result = answer_special_question(
                'Hướng dẫn dự báo dòng tiền',
                forecast_snapshot(),
                knowledge_root=temporary,
            )
        self.assertEqual(result['source'], 'knowledge_base')
        self.assertEqual(result['sources'][0]['source'], 'guide.md')

    def test_document_question_without_evidence_is_explicit(self):
        with tempfile.TemporaryDirectory() as temporary:
            with patch.dict('os.environ', {'RETAIL_AI_MODEL': ''}):
                result = answer_special_question(
                    'Tìm trong tài liệu chính sách đổi trả',
                    knowledge_root=temporary,
                )
        self.assertEqual(result['rows'], [])
        self.assertIn('Không tìm thấy', result['answer'])

    def test_document_answer_returns_verbatim_evidence_even_when_model_is_configured(self):
        with tempfile.TemporaryDirectory() as temporary:
            Path(temporary, 'policy.txt').write_text(
                'Chính sách bảo hành trong ba mươi ngày.',
                encoding='utf-8',
            )
            with patch.dict('os.environ', {'RETAIL_AI_MODEL': 'local-test'}):
                result = answer_special_question(
                    'Tra cứu tài liệu chính sách bảo hành',
                    knowledge_root=temporary,
                )
        self.assertIn('Chính sách bảo hành trong ba mươi ngày.', result['answer'])
        self.assertIn('policy.txt', result['answer'])
        self.assertIn('trích dẫn', result['mode'])

    def test_unrelated_business_question_stays_on_sql_route(self):
        self.assertIsNone(answer_special_question('Doanh thu tháng 10/2026'))

    def test_near_future_date_routes_to_forecast_and_far_future_stays_off_tool(self):
        data = forecast_snapshot()
        day_ahead = answer_special_question('Doanh thu ngày 2026-11-30 là bao nhiêu?', data)
        self.assertIsNotNone(day_ahead)
        self.assertEqual(day_ahead['source'], 'forecast')
        self.assertEqual(len(day_ahead['rows']), 1)
        self.assertIn('chế độ dự báo', day_ahead['answer'])

        range_ahead = answer_special_question('Lượng bán từ 2026-11-29 đến 2026-12-01', data)
        self.assertEqual(len(range_ahead['rows']), 3)

        # Far future (>28d) returns None so SQL chat cleanly refuses it as future date
        self.assertIsNone(answer_special_question('Doanh thu ngày 2099-12-31', data))

    def test_expiry_lots_question_filters_horizon_and_store(self):
        data = {
            'as_of': '2026-12-05T00:01:00+07:00',
            'lots': [
                {'store': 'Cửa hàng Q.1 — Bến Nghé', 'product': 'Váng sữa', 'quantity': 90,
                 'expires_on': '2026-12-07', 'days_to_expiry': 2, 'age_days': 12},
                {'store': 'Cửa hàng Q.10 — Ba Tháng Hai', 'product': 'Sữa tươi', 'quantity': 140,
                 'expires_on': '2026-12-20', 'days_to_expiry': 15, 'age_days': 20},
                {'store': 'Cửa hàng Q.1 — Bến Nghé', 'product': 'Sữa chua cũ', 'quantity': 30,
                 'expires_on': '2026-12-04', 'days_to_expiry': -1, 'age_days': 31},
                {'store': 'Cửa hàng Q.5 — Chợ Lớn', 'product': 'Gạo ST25', 'quantity': 200,
                 'expires_on': '2027-04-04', 'days_to_expiry': 120, 'age_days': 5},
            ],
        }
        with patch('retail_app.local_ai.chat') as model:
            res_7d = answer_special_question('Lô hàng nào sắp hết hạn trong 7 ngày tới?', data)
            res_q1 = answer_special_question('Lô hàng hết hạn tại Q.1 trong 30 ngày', data)
            res_expired = answer_special_question('Lô hàng đã quá hạn là những lô nào?', data)
            model.assert_not_called()

        self.assertEqual(res_7d['source'], 'decision_support')
        self.assertEqual([r['product'] for r in res_7d['rows']], ['Sữa chua cũ', 'Váng sữa'])
        self.assertEqual([r['product'] for r in res_q1['rows']], ['Sữa chua cũ', 'Váng sữa'])
        self.assertEqual([r['product'] for r in res_expired['rows']], ['Sữa chua cũ'])
        self.assertIn('quantity', res_7d['column_labels'])
        self.assertIn('days_to_expiry', res_7d['column_labels'])

    def test_supplier_performance_question_sorts_by_late_rate_and_debt(self):
        data = {
            'as_of': '2026-12-05T00:01:00+07:00',
            'suppliers': [
                {'name': 'NCC Minh Phúc', 'terms_days': 21, 'completed_lines': 100,
                 'late_completed_lines': 40, 'overdue_open_lines': 5, 'outstanding': 2_000_000_000.0,
                 'overdue': 0.0},
                {'name': 'NCC Gia Thịnh', 'terms_days': 30, 'completed_lines': 100,
                 'late_completed_lines': 10, 'overdue_open_lines': 1, 'outstanding': 5_000_000_000.0,
                 'overdue': 300_000_000.0},
            ],
        }
        with patch('retail_app.local_ai.chat') as model:
            late_res = answer_special_question('Nhà cung cấp nào giao trễ nhiều nhất?', data)
            debt_res = answer_special_question('Công nợ phải trả nhà cung cấp hiện tại', data)
            combo_res = answer_special_question('Công nợ và tỷ lệ giao hàng trễ theo nhà cung cấp', data)
            forecast_refusal = answer_special_question('Dự báo công nợ nhà cung cấp tuần tới', data)
            model.assert_not_called()

        self.assertEqual(late_res['source'], 'decision_support')
        self.assertEqual(late_res['rows'][0]['name'], 'NCC Minh Phúc')
        self.assertAlmostEqual(late_res['rows'][0]['late_rate_pct'], 40.0)
        self.assertEqual(debt_res['rows'][0]['name'], 'NCC Gia Thịnh')
        self.assertEqual(len(combo_res['rows']), 2)
        self.assertIn('late_rate_pct', debt_res['column_labels'])
        self.assertEqual(forecast_refusal['source'], 'forecast')
        self.assertEqual(forecast_refusal['rows'], [])


if __name__ == '__main__':
    unittest.main()
