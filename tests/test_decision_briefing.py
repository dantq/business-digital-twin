import re
import unittest
from datetime import date, timedelta

from retail_app.decision_briefing import build_daily_briefing


def briefing_snapshot():
    checkpoint = date(2026, 3, 16)
    daily = []
    for offset in range(14):
        day = checkpoint - timedelta(days=14 - offset)
        amount = 100 if offset < 7 else 80
        daily.append({'day': str(day), 'net_sales': amount})
    daily.append({'day': str(checkpoint), 'net_sales': 5000})
    return {
        'as_of': checkpoint.isoformat() + 'T00:00:00+07:00',
        'generated_at': '2026-03-16T01:00:00',
        'daily': daily,
        'customer_groups': [{
            'group': 'Lâu chưa quay lại',
            'customers': 12,
            'net_spend': 3400,
            'purchases': 26,
        }],
        'forecast': {
            'replenishment': [
                {'store': 'A', 'product': 'P1', 'cover_days': 3.0,
                 'available': 2, 'incoming': 0, 'suggested_units': 10},
                {'store': 'B', 'product': 'P2', 'cover_days': 1.0,
                 'available': 1, 'incoming': 0, 'suggested_units': 20},
                {'store': 'A', 'product': 'P3', 'cover_days': None,
                 'available': 0, 'incoming': 0, 'suggested_units': 0},
            ],
            'cash': [
                {'week': 1, 'ending': '2026-03-22',
                 'known_balance': 100, 'stress_balance': 50},
                {'week': 2, 'ending': '2026-03-29',
                 'known_balance': 20, 'stress_balance': -40},
            ],
        },
    }


def rich_briefing_snapshot():
    checkpoint = date(2026, 12, 5)
    daily = []
    # 70 days of history ending at last complete day (2026-12-04), with a sharp -60% anomaly on 2026-12-01.
    for offset in range(70, 0, -1):
        day = checkpoint - timedelta(days=offset)
        sales = 1_400_000_000.0
        if day == date(2026, 12, 1):
            sales = 560_000_000.0
        cogs = round(sales * 0.72, 2)
        daily.append({'day': str(day), 'net_sales': sales, 'cogs': cogs})
    # Partial checkpoint day must be ignored by sales/anomaly checks.
    daily.append({'day': str(checkpoint), 'net_sales': 10_000_000.0, 'cogs': 7_000_000.0})

    return {
        'as_of': '2026-12-05T00:01:00+07:00',
        'generated_at': '2026-12-05T00:05:00',
        'start_date': str(checkpoint - timedelta(days=70)),
        'daily': daily,
        'liquidity': [{'bank': 250_000_000_000.0, 'till_cash': 15_000_000_000.0}],
        'customer_groups': [
            {'group': 'Mua lặp lại', 'customers': 11543, 'net_spend': 843_367_666_050.0, 'purchases': 100},
            {'group': 'Lâu chưa quay lại', 'customers': 8457, 'net_spend': 423_136_190_070.0, 'purchases': 20},
        ],
        'lots': [
            {'store': 'Q.1', 'product': 'Váng sữa', 'quantity': 90, 'days_to_expiry': 2, 'expires_on': '2026-12-07'},
            {'store': 'Q.3', 'product': 'Sữa chua', 'quantity': 140, 'days_to_expiry': 18, 'expires_on': '2026-12-23'},
            {'store': 'Q.5', 'product': 'Gạo ST25', 'quantity': 200, 'days_to_expiry': 120, 'expires_on': '2027-04-04'},
        ],
        'aging': [
            {'store': 'Q.1', 'product': 'Váng sữa', 'quantity': 90, 'older_60d': 0, 'expires_30d': 90},
            {'store': 'Q.3', 'product': 'Sữa chua', 'quantity': 140, 'older_60d': 0, 'expires_30d': 140},
        ],
        'suppliers': [
            {
                'name': 'NCC Minh Phúc', 'outstanding': 3_400_000_000.0, 'overdue': 450_000_000.0,
                'completed_lines': 100, 'late_completed_lines': 30, 'overdue_open_lines': 4,
            },
            {
                'name': 'NCC Gia Thịnh', 'outstanding': 1_200_000_000.0, 'overdue': 0.0,
                'completed_lines': 100, 'late_completed_lines': 10, 'overdue_open_lines': 0,
            },
        ],
        'forecast': {
            'replenishment': [
                # Out of stock at shelf, BUT huge incoming shipment -> lower urgency than true zero-incoming stockout
                {'store': 'Q.7', 'product': 'Đậu xanh', 'daily_units': 25.0, 'cover_days': 0.0,
                 'available': 0, 'incoming': 600, 'suggested_units': 320},
                # Low effective cover (available + incoming = 40 -> 2.0 days)
                {'store': 'Q.5', 'product': 'Phở bò', 'daily_units': 20.0, 'cover_days': 2.0,
                 'available': 40, 'incoming': 0, 'suggested_units': 380},
                # True stockout: available=0 and incoming=0 -> highest urgency
                {'store': 'Q.1', 'product': 'Sữa tươi', 'daily_units': 30.0, 'cover_days': 0.0,
                 'available': 0, 'incoming': 0, 'suggested_units': 450},
            ],
            'cash': [
                {'week': 1, 'ending': '2026-12-12', 'known_balance': 260_000_000_000.0, 'stress_balance': 257_352_014_268.0},
                {'week': 2, 'ending': '2027-03-06', 'known_balance': 268_269_803_351.0, 'stress_balance': 250_000_000_000.0},
            ],
        },
    }


class DailyBriefingTests(unittest.TestCase):
    def test_builds_checkpoint_bound_daily_support_summary(self):
        result = build_daily_briefing(briefing_snapshot())
        items = {item['id']: item for item in result['items']}
        self.assertEqual(result['as_of'], '2026-03-16T00:00:00+07:00')
        self.assertEqual(result['as_of_display'], '16/03/2026 00:00 ICT')
        self.assertEqual(len(result['items']), 4)
        self.assertIn('mô phỏng', result['data_note'])
        self.assertEqual(items['sales']['current_7d'], 560)
        self.assertEqual(items['sales']['previous_7d'], 700)
        self.assertAlmostEqual(items['sales']['change_pct'], -20.0)
        self.assertEqual(items['inventory']['details'][0]['product'], 'P2')
        self.assertEqual(items['inventory']['details'][0]['available'], 1)
        self.assertEqual(items['inventory']['details'][0]['incoming'], 0)
        self.assertEqual(items['customers']['customers'], 12)
        self.assertEqual(items['cash']['stress_balance'], -40)
        self.assertTrue(any(
            item['question'] == 'Có bao nhiêu khách lâu chưa quay lại?'
            for item in result['questions']
        ))

    def test_requires_a_valid_checkpoint_and_forecast(self):
        for data in ({}, {'as_of': 'bad-date'}, {
            'as_of': '2026-03-16T00:00:00+07:00',
        }):
            with self.subTest(data=data), self.assertRaises(ValueError):
                build_daily_briefing(data)

    def test_vietnamese_formatting_and_no_raw_iso_dates_in_summaries(self):
        result = build_daily_briefing(rich_briefing_snapshot())
        self.assertEqual(result['as_of_display'], '05/12/2026 00:01 ICT')
        all_cards = result['items'] + result['risk_items']
        for card in all_cards:
            self.assertIsNone(
                re.search(r'\d{4}-\d{2}-\d{2}', card['summary']),
                msg=f"Found raw ISO date in {card['id']}: {card['summary']}",
            )
        items = {item['id']: item for item in result['items']}
        self.assertIn('06/03/2027', items['cash']['summary'])
        self.assertIn('250,0 tỷ VND', items['cash']['summary'])
        self.assertIn('8.457', items['customers']['summary'])
        self.assertIn('423,1 tỷ VND', items['customers']['summary'])

    def test_inventory_tiering_priority_and_gross_margin(self):
        result = build_daily_briefing(rich_briefing_snapshot())
        items = {item['id']: item for item in result['items']}
        inv = items['inventory']
        self.assertEqual(inv['severity'], 'critical')
        self.assertEqual(inv['stockout_no_incoming_count'], 1)
        self.assertEqual(inv['stockout_with_incoming_count'], 1)
        self.assertEqual(inv['low_effective_cover_count'], 2)
        # True stockout (incoming=0) first, then lowest effective_cover (2.0d), then large incoming (24.0d)
        self.assertEqual([row['product'] for row in inv['details']], ['Sữa tươi', 'Phở bò', 'Đậu xanh'])
        self.assertEqual(inv['details'][2]['effective_cover_days'], 24.0)
        self.assertIn('Newsvendor', inv['summary'])

        sales = items['sales']
        self.assertAlmostEqual(sales['gross_margin_7d_pct'], 28.0, places=1)
        self.assertGreater(sales['gross_profit_7d'], 0)
        self.assertIn('Biên lãi gộp', sales['summary'])

    def test_risk_items_overall_status_and_safe_questions(self):
        result = build_daily_briefing(rich_briefing_snapshot())
        self.assertEqual(len(result['items']), 4)
        risks = {item['id']: item for item in result['risk_items']}
        self.assertEqual(set(risks.keys()), {'expiry', 'suppliers', 'anomalies'})

        self.assertEqual(risks['expiry']['severity'], 'critical')
        self.assertEqual(risks['expiry']['exp7_count'], 1)
        self.assertEqual(risks['expiry']['exp30_count'], 2)
        self.assertEqual(risks['expiry']['expires_30d_units'], 230)
        self.assertEqual(risks['expiry']['action_question'], 'Lô hàng nào sắp hết hạn trong 30 ngày?')

        self.assertEqual(risks['suppliers']['severity'], 'critical')
        self.assertEqual(risks['suppliers']['overdue_supplier_count'], 1)
        self.assertEqual(risks['suppliers']['overdue_open_lines'], 4)
        self.assertAlmostEqual(risks['suppliers']['late_rate_pct'], 20.0)
        self.assertEqual(risks['suppliers']['action_question'], 'Công nợ và tỷ lệ giao hàng trễ theo nhà cung cấp')

        self.assertEqual(risks['anomalies']['severity'], 'critical')
        self.assertGreaterEqual(risks['anomalies']['anomaly_count'], 1)
        self.assertEqual(risks['anomalies']['details'][0]['day'], '2026-12-01')
        self.assertEqual(risks['anomalies']['action_question'], 'Có bất thường doanh thu 14 ngày gần đây không?')

        overall = result['overall_status']
        self.assertEqual(overall['severity'], 'critical')
        self.assertGreaterEqual(overall['counts']['critical'], 4)
        # Ensure questions only use deterministic supported prompts and always include customer recency
        self.assertTrue(all(q.get('question') for q in result['questions']))
        self.assertTrue(any(q['question'] == 'Có bao nhiêu khách lâu chưa quay lại?' for q in result['questions']))


if __name__ == '__main__':
    unittest.main()
