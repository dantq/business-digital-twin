import tempfile
from pathlib import Path
import unittest

from retail_app.assistant import answer_special_question
from retail_app.business_ops import (
    build_expiry_rescue_plan,
    build_supplier_po_plan,
    compute_model_health_monitor,
    compute_working_capital_metrics,
    enrich_customer_clv,
    enrich_market_basket_rules,
    enrich_store_pnl_ebitda,
)
from retail_app.decision_briefing import build_daily_briefing
from retail_app.decisions import list_decisions, manage_decision, record_decision
from retail_app.forecast import build, estimate_expiring_waste, newsvendor_order_quantity
from retail_app.forecast_models import evaluate


class ExecutiveBusinessOpsTests(unittest.TestCase):
    def test_perishable_newsvendor_caps_by_shelf_life_and_blocks_overordering(self):
        # Real bug scenario: 14-day fresh milk at Phu Nhuan with 496 available + 242 incoming = 738 units
        # at 39.43/day (~18.7 days cover > 14d shelf life) MUST NOT suggest ordering +160 more!
        waste = estimate_expiring_waste(39.43, 1.0, expired_qty=0, exp_3d_qty=136, exp_7d_qty=136)
        self.assertGreater(waste, 0)
        qty_overstocked = newsvendor_order_quantity(
            daily_rate=39.43,
            available=496,
            incoming=242,
            purchase_multiple=4,
            demand_mult=1.08,
            demand_std=8.5,
            unit_price=78000,
            unit_cost=59000,
            shelf_life_days=14,
            expiring_waste_units=waste,
        )
        self.assertEqual(qty_overstocked, 0)

        # When truly low stock (only 40 units on hand, 0 incoming), order is positive AND capped <= 65% of 14d (9 days)
        qty_low = newsvendor_order_quantity(
            daily_rate=40.0,
            available=40,
            incoming=0,
            purchase_multiple=4,
            demand_mult=1.0,
            demand_std=8.0,
            unit_price=78000,
            unit_cost=59000,
            shelf_life_days=14,
            expiring_waste_units=0,
        )
        self.assertGreater(qty_low, 0)
        self.assertLessEqual(40 + qty_low, 40 * 9 + 4)

    def test_forecast_build_emits_po_cost_and_shelf_life_policy(self):
        data = {
            'as_of': '2026-12-05T08:00:00+07:00',
            'start_date': '2026-10-01',
            'daily': [{'day': f'2026-11-{d:02d}', 'net_sales': 100_000_000} for d in range(1, 31)],
            'cash_daily': [],
            'liquidity': [{'bank': 500_000_000, 'till_cash': 0}],
            'obligations': [],
            'inventory': [{
                'store': 'Cửa hàng Q.1 — Bến Nghé',
                'product': 'Sữa tươi tiệt trùng',
                'sold_28d': 560,
                'sold_7d': 154,
                'available': 30,
                'incoming': 0,
                'purchase_multiple': 6,
                'shelf_life_days': 14,
                'unit_cost': 55000,
                'unit_price': 72000,
                'demand_std': 4.5,
                'expired_qty': 0,
                'exp_3d_qty': 0,
                'exp_7d_qty': 0,
                'supplier_name': 'NCC Sữa Việt',
            }],
        }
        res = build(data)
        rep = res['replenishment'][0]
        self.assertEqual(rep['policy_mode'], 'Newsvendor + Trần FEFO')
        self.assertGreater(rep['suggested_units'], 0)
        self.assertEqual(rep['estimated_po_cost'], rep['suggested_units'] * 55000)
        self.assertEqual(rep['supplier_name'], 'NCC Sữa Việt')
        self.assertEqual(rep['po_priority'], '1. Khẩn cấp (≤ 3,5 ngày)')

    def test_forecast_build_sorts_urgent_po_before_routine_replenishment(self):
        data = {
            'as_of': '2026-12-05T08:00:00+07:00',
            'start_date': '2026-10-01',
            'daily': [{'day': f'2026-11-{d:02d}', 'net_sales': 100_000_000} for d in range(1, 31)],
            'cash_daily': [],
            'liquidity': [{'bank': 500_000_000, 'till_cash': 0}],
            'obligations': [],
            'inventory': [
                {
                    'store': 'Cửa hàng Bình Thạnh',
                    'product': 'Gạo ST25 5kg',
                    'sold_28d': 280,
                    'sold_7d': 70,
                    'available': 85,
                    'incoming': 0,
                    'purchase_multiple': 10,
                    'shelf_life_days': 180,
                    'unit_cost': 140000,
                    'unit_price': 185000,
                    'demand_std': 2.0,
                    'expired_qty': 0,
                    'exp_3d_qty': 0,
                    'exp_7d_qty': 0,
                    'supplier_name': 'NCC Lương Thực',
                },
                {
                    'store': 'Cửa hàng Q.1 — Bến Nghé',
                    'product': 'Trứng gà tươi hộp 10',
                    'sold_28d': 560,
                    'sold_7d': 140,
                    'available': 0,
                    'incoming': 0,
                    'purchase_multiple': 10,
                    'shelf_life_days': 14,
                    'unit_cost': 28000,
                    'unit_price': 38000,
                    'demand_std': 4.0,
                    'expired_qty': 0,
                    'exp_3d_qty': 0,
                    'exp_7d_qty': 0,
                    'supplier_name': 'NCC Nông Sản',
                },
            ],
        }
        res = build(data)
        self.assertEqual(res['replenishment'][0]['product'], 'Trứng gà tươi hộp 10')
        self.assertEqual(res['replenishment'][0]['po_priority'], '1. Khẩn cấp — Hết hàng')
        self.assertEqual(res['replenishment'][1]['po_priority'], '3. Bổ sung định kỳ')

    def test_live_bgnbd_clv_enrichment_identifies_vip_at_risk(self):
        customers = []
        # 25 active loyal customers
        for i in range(1, 26):
            customers.append({
                'id': i,
                'name': f'Khách Trung Thành {i}',
                'segment': 'loyal',
                'purchases': 18,
                'distinct_order_days': 18,
                'net_spend': 25_000_000 + i * 100_000,
                'recency_days': 5,
                'tenure_days': 360,
                'tx_days': 355,
            })
        # 3 Hot VIPs (recency 78d <= 90d, fast historical cycle ~3d) and 3 Cold VIPs (recency 150d > 90d)
        for h in range(26, 29):
            customers.append({
                'id': h,
                'name': f'Khách VIP Nóng {h}',
                'segment': 'business',
                'purchases': 35,
                'distinct_order_days': 35,
                'net_spend': 70_000_000,
                'recency_days': 78,
                'tenure_days': 180,
                'tx_days': 102,
            })
        for j in range(29, 32):
            customers.append({
                'id': j,
                'name': f'Khách VIP Nguội {j}',
                'segment': 'business',
                'purchases': 15,
                'distinct_order_days': 15,
                'net_spend': 65_000_000,
                'recency_days': 150,
                'tenure_days': 400,
                'tx_days': 250,
            })
        info = enrich_customer_clv(customers, '2026-12-05T00:00:00+07:00', '2025-01-01')
        self.assertTrue(info['clv_summary']['fitted'])
        self.assertGreaterEqual(info['clv_summary']['vip_at_risk_count'], 2)
        self.assertGreaterEqual(info['clv_summary']['hot_vip_at_risk_count'], 1)
        self.assertGreater(info['clv_summary']['hot_vip_revenue_at_risk'], 0)
        self.assertGreater(info['clv_summary']['vip_revenue_at_risk'], 0)
        top_vip = info['vip_at_risk'][0]
        self.assertEqual(top_vip['risk_tier'], '1. Nóng (25–90 ngày · Cứu ngay)')
        self.assertIn('VIP Nóng', top_vip['name'])
        self.assertGreater(top_vip['avg_cycle_days'], 0)
        self.assertLess(top_vip['p_alive'], 0.65)

    def test_expiry_rescue_matches_interstore_transfer_and_markdown(self):
        lots = [{
            'id': 'lot-1',
            'store': 'Phú Nhuận',
            'product': 'Sữa tươi 1L',
            'quantity': 140,
            'days_to_expiry': 4,
            'expires_on': '2026-12-09',
            'unit_cost': 60000,
            'lot_value': 8_400_000,
        }]
        aging = [{
            'store': 'Phú Nhuận',
            'product': 'Sữa tươi 1L',
            'quantity': 140,
            'older_60d': 0,
            'expired_units': 0,
            'expires_7d': 140,
            'expires_14d': 140,
            'expires_30d': 140,
            'expired_lots': 0,
            'exp7_lots': 1,
            'exp30_lots': 1,
            'unit_cost': 60000,
            'at_risk_7d_value': 8_400_000,
            'at_risk_30d_value': 8_400_000,
        }]
        inventory = [
            {'store': 'Phú Nhuận', 'product': 'Sữa tươi 1L', 'quantity': 140, 'value': 8_400_000, 'unit_cost': 60000, 'unit_price': 78000},
            {'store': 'Quận 3', 'product': 'Sữa tươi 1L', 'quantity': 20, 'value': 1_200_000, 'unit_cost': 60000, 'unit_price': 78000},
        ]
        replenishment = [
            {'store': 'Phú Nhuận', 'product': 'Sữa tươi 1L', 'daily_units': 15.0, 'available': 140, 'incoming': 0},
            {'store': 'Quận 3', 'product': 'Sữa tươi 1L', 'daily_units': 25.0, 'available': 20, 'incoming': 220},
        ]
        plan = build_expiry_rescue_plan(lots, aging, inventory, replenishment)
        self.assertEqual(plan['expiry_summary']['at_risk_7d_value'], 8_400_000)
        self.assertEqual(len(plan['expiry_rescue']), 1)
        row = plan['expiry_rescue'][0]
        # Phu Nhuan sells 15 * 4 = 60 naturally -> 80 surplus; Quan 3 has low shelf stock (20) despite future PO (220)
        self.assertEqual(row['surplus_units'], 80)
        self.assertGreater(row['transfer_units'], 0)
        self.assertEqual(row['target_store'], 'Quận 3')
        self.assertGreater(row['expected_recovery'], 0)

    def test_new_executive_assistant_tools_respond_deterministically(self):
        snap = {
            'as_of': '2026-12-05T08:00:00+07:00',
            'vip_at_risk': [
                {'id': 10, 'name': 'Công ty Minh Châu', 'purchases': 22, 'recency_days': 95,
                 'net_spend': 90_000_000, 'p_alive': 0.28, 'pred_orders_90d': 0.6,
                 'clv_90d': 2_500_000, 'revenue_at_risk': 12_000_000, 'recommended_action': 'Gọi CSKH VIP'},
            ],
            'clv_summary': {'vip_at_risk_count': 1, 'vip_revenue_at_risk': 12_000_000, 'predicted_90d_clv_total': 500_000_000},
            'expiry_rescue': [
                {'store': 'Phú Nhuận', 'product': 'Sữa tươi', 'days_to_expiry': 3, 'quantity': 120,
                 'surplus_units': 60, 'transfer_units': 40, 'target_store': 'Q.3', 'markdown_pct': 40,
                 'at_risk_value': 3_600_000, 'expected_recovery': 2_900_000, 'recommended_action': 'Chuyển 40 ĐV → Q.3'},
            ],
            'shrinkage': [
                {'store': 'Thảo Điền', 'net_sales': 10_000_000_000, 'expiry_loss': 80_000_000,
                 'stocktake_loss': 5_000_000, 'total_shrink_loss': 85_000_000, 'shrink_rate_pct': 0.85,
                 'return_count': 120, 'return_net': 30_000_000, 'return_rate_pct': 0.30},
            ],
            'combos': [
                {'product_a': 'Nước mắm cá cơm', 'product_b': 'Tương ớt chua cay',
                 'co_orders': 74, 'support_pct': 1.23, 'confidence_pct': 15.2, 'lift_score': 1.80},
            ],
        }
        r_vip = answer_special_question('Khách VIP nào có nguy cơ rời bỏ theo BG/NBD?', snap)
        self.assertEqual(r_vip['answer_type'], 'tool')
        self.assertEqual(len(r_vip['rows']), 1)

        r_res = answer_special_question('Kế hoạch luân chuyển và xả hàng cận hạn', snap)
        self.assertEqual(r_res['answer_type'], 'tool')
        self.assertEqual(r_res['rows'][0]['target_store'], 'Q.3')

        r_shr = answer_special_question('Cửa hàng nào hao hụt kho cao nhất?', snap)
        self.assertEqual(r_shr['answer_type'], 'tool')
        self.assertEqual(r_shr['rows'][0]['store'], 'Thảo Điền')

        r_cmb = answer_special_question('Gợi ý combo sản phẩm hay mua kèm', snap)
        self.assertEqual(r_cmb['answer_type'], 'tool')
        self.assertEqual(r_cmb['rows'][0]['lift_score'], 1.80)

    def test_supplier_late_variance_and_consolidated_po_credit_hold(self):
        # Non-perishable SKU from unreliable supplier (40% late) requires higher safety stock than 0% late supplier
        q_reliable = newsvendor_order_quantity(
            daily_rate=20.0, available=100, incoming=0, purchase_multiple=1,
            demand_std=4.0, unit_price=120000, unit_cost=80000, shelf_life_days=180, supplier_late_pct=0.0,
        )
        q_late = newsvendor_order_quantity(
            daily_rate=20.0, available=100, incoming=0, purchase_multiple=1,
            demand_std=4.0, unit_price=120000, unit_cost=80000, shelf_life_days=180, supplier_late_pct=40.0,
        )
        self.assertGreater(q_late, q_reliable)

        replenishment = [
            {'supplier_name': 'NCC Quá Hạn', 'store': 'Q.1', 'product': 'P1', 'suggested_units': 200, 'estimated_po_cost': 25_000_000, 'po_priority': '1. Khẩn cấp (≤ 3,5 ngày)'},
            {'supplier_name': 'NCC Nhỏ', 'store': 'Q.3', 'product': 'P2', 'suggested_units': 50, 'estimated_po_cost': 4_000_000, 'po_priority': '3. Bổ sung định kỳ'},
        ]
        suppliers = [
            {'name': 'NCC Quá Hạn', 'terms_days': 30, 'completed_lines': 100, 'late_completed_lines': 35, 'outstanding': 900_000_000, 'overdue': 120_000_000, 'overdue_open_lines': 4},
            {'name': 'NCC Nhỏ', 'terms_days': 14, 'completed_lines': 100, 'late_completed_lines': 5, 'outstanding': 20_000_000, 'overdue': 0, 'overdue_open_lines': 0},
        ]
        po_plan = build_supplier_po_plan(replenishment, suppliers)
        self.assertEqual(po_plan['supplier_po_summary']['credit_hold_suppliers'], 1)
        self.assertEqual(po_plan['supplier_po_summary']['below_mov_suppliers'], 1)
        self.assertIn('giữ đơn', po_plan['supplier_po'][0]['procurement_status'])

    def test_cfo_working_capital_ccc_store_ebitda_and_mlops_monitor(self):
        bal = [{'month': '2026-11-01', 'stock': 11_000_000_000, 'receivables': 1_300_000_000, 'payables': 18_000_000_000, 'cash': 90_000_000_000}]
        daily = [{'day': f'2026-11-{d:02d}', 'net_sales': 1_300_000_000, 'cogs': 1_000_000_000} for d in range(1, 31)]
        wc_res = compute_working_capital_metrics(bal, daily, '2026-12-01T00:00:00+07:00')
        wc = wc_res['working_capital']
        self.assertAlmostEqual(wc['dio_days'], 11.0, places=1)
        self.assertAlmostEqual(wc['dso_days'], 1.0, places=1)
        self.assertAlmostEqual(wc['dpo_days'], 18.0, places=1)
        self.assertAlmostEqual(wc['ccc_days'], -6.0, places=1)
        self.assertGreater(wc['supplier_float_benefit'], 0)

        pnl = enrich_store_pnl_ebitda([{'store': 'Q.1', 'net_sales': 10_000_000_000, 'depreciation': 150_000_000, 'profit_before_income_tax': 1_200_000_000}])
        self.assertEqual(pnl[0]['ebitda'], 1_350_000_000)
        self.assertAlmostEqual(pnl[0]['ebitda_margin_pct'], 13.5, places=2)

        mh = compute_model_health_monitor({
            'forecast': {
                'models': {
                    'revenue': {'model': 'seasonal_yoy_weekday', 'metrics': {'wape': 0.20, 'naive_wape': 0.28, 'bias_pct': 2.5, 'holdout_interval_coverage': 0.92, 'aci_coverage': 0.89}},
                }
            }
        }, lock_ok=True, lock_cutoff='2026-11-14')
        self.assertEqual(mh['model_health_summary']['healthy_pipelines'], 1)
        self.assertIn('SHA-256', mh['model_health_summary']['holdout_lock_status'])

    def test_briefing_fefo_waste_cover_decision_ledger_and_round3_tools(self):
        # Morning briefing must deduct expiring_waste_units so Q.7 Vang sua (249 avail - 171 expiring = 78 -> 2.4d <= 7d) triggers warning!
        brief = build_daily_briefing({
            'as_of': '2026-12-06T08:00:00+07:00',
            'daily': [{'day': f'2026-11-{d:02d}', 'net_sales': 100_000_000, 'cogs': 75_000_000} for d in range(15, 31)]
                     + [{'day': f'2026-12-{d:02d}', 'net_sales': 100_000_000, 'cogs': 75_000_000} for d in range(1, 6)],
            'customer_groups': [{'group': 'Lâu chưa quay lại', 'customers': 10, 'net_spend': 50_000_000, 'purchases': 20}],
            'clv_summary': {'vip_at_risk_count': 100, 'hot_vip_at_risk_count': 5, 'vip_revenue_at_risk': 500_000_000, 'hot_vip_revenue_at_risk': 80_000_000},
            'working_capital': {'ccc_days': -5.4},
            'forecast': {
                'replenishment': [{
                    'store': 'Q.7', 'product': 'Váng sữa', 'daily_units': 32.5, 'cover_days': 2.4,
                    'available': 249, 'expiring_waste_units': 171, 'incoming': 0, 'suggested_units': 188,
                }],
                'cash': [{'week': 1, 'ending': '2026-12-13', 'known_balance': 50_000_000_000, 'stress_balance': 45_000_000_000}],
            },
        })
        items = {it['id']: it for it in brief['items']}
        self.assertEqual(items['inventory']['low_effective_cover_count'], 1)
        self.assertEqual(items['inventory']['severity'], 'warning')
        self.assertIn('VIP Nóng', items['customers']['summary'])
        self.assertIn('CCC', items['cash']['summary'])

        with tempfile.TemporaryDirectory() as tmp:
            db_file = Path(tmp) / 'decisions.sqlite3'
            entry = record_decision({
                'decision_type': 'po_urgent',
                'scope_target': 'Toàn chuỗi (10 CH)',
                'actor_role': 'owner',
                'status': 'approved',
                'estimated_amount': 485_989_272,
                'item_count': 23,
                'as_of': '2026-12-06T17:30:00+07:00',
                'note': 'Duyệt đơn khẩn cấp sáng thứ Hai',
            }, db_path=db_file)
            self.assertEqual(entry['estimated_amount'], 485_989_272)
            # Clicking again on same checkpoint + scope must be idempotent (no duplicate row or budget inflation!)
            dup = record_decision({
                'decision_type': 'po_urgent',
                'scope_target': 'Toàn chuỗi (10 cửa hàng)',
                'actor_role': 'owner',
                'status': 'approved',
                'estimated_amount': 485_989_272,
                'item_count': 23,
                'as_of': '2026-12-06T17:30:00+07:00',
            }, db_path=db_file)
            self.assertTrue(dup.get('already_approved'))
            self.assertEqual(dup['decision_id'], entry['decision_id'])
            # Approving full consolidated PO (po_supplier) supersedes standalone po_urgent (no double-counting!)
            sup_entry = record_decision({
                'decision_type': 'po_supplier',
                'scope_target': '10 Nhà cung cấp',
                'actor_role': 'owner',
                'status': 'approved',
                'estimated_amount': 8_821_078_046,
                'item_count': 10,
                'as_of': '2026-12-06T17:30:00+07:00',
            }, db_path=db_file)
            self.assertEqual(sup_entry.get('superseded_count'), 1)
            # Protected value (VIP rescue) is tracked separately from PO cash outflow!
            record_decision({
                'decision_type': 'vip_rescue',
                'scope_target': 'Tệp Khách VIP Nóng',
                'actor_role': 'owner',
                'status': 'approved',
                'estimated_amount': 373_144_688,
                'item_count': 40,
                'as_of': '2026-12-06T17:30:00+07:00',
            }, db_path=db_file)
            listed = list_decisions(db_path=db_file)
            self.assertEqual(listed['approved_count'], 2)
            self.assertEqual(listed['po_outflow_total'], 8_821_078_046)
            self.assertEqual(listed['protected_value_total'], 373_144_688)
            # Revoking po_supplier removes it from active PO outflow while keeping audit trail
            rev = manage_decision({'action': 'revoke', 'decision_id': sup_entry['decision_uid']}, db_path=db_file)
            self.assertEqual(rev['decision']['status'], 'revoked')
            after_rev = list_decisions(db_path=db_file)
            self.assertEqual(after_rev['po_outflow_total'], 0)
            self.assertEqual(after_rev['protected_value_total'], 373_144_688)

        snap3 = {
            'as_of': '2026-12-06T08:00:00+07:00',
            'supplier_po': [{'supplier_name': 'NCC Hòa Phát', 'store_count': 4, 'sku_store_lines': 12, 'urgent_lines': 2, 'total_units': 600, 'urgent_po_cost': 15_000_000, 'total_po_cost': 80_000_000, 'late_rate_pct': 22.0, 'overdue_payable': 0, 'terms_days': 21, 'procurement_status': '4. Đủ điều kiện phát hành PO ngay'}],
            'supplier_po_summary': {'total_po_cost': 80_000_000, 'urgent_po_cost': 15_000_000, 'credit_hold_suppliers': 0},
            'working_capital': {'stock': 11_000_000_000, 'receivables': 1_300_000_000, 'payables': 17_800_000_000, 'dio_days': 10.5, 'dso_days': 1.0, 'dpo_days': 16.9, 'ccc_days': -5.4, 'net_working_capital': -5_500_000_000, 'supplier_float_benefit': 5_670_000_000, 'status_label': 'Tự tài trợ vốn lưu động'},
            'working_capital_history': [{'month': '2026-11-01', 'dio_days': 10.5, 'dso_days': 1.0, 'dpo_days': 16.9, 'ccc_days': -5.4, 'stock': 11_000_000_000, 'receivables': 1_300_000_000, 'payables': 17_800_000_000, 'net_working_capital': -5_500_000_000}],
            'model_health': [{'pipeline_target': 'Doanh thu 28 ngày', 'selected_model': 'seasonal_yoy_weekday', 'wape_pct': 21.1, 'naive_wape_pct': 27.9, 'skill_gain_pct': 24.4, 'bias_pct': 2.6, 'cqr_coverage_pct': 100.0, 'aci_coverage_pct': 89.3, 'sla_status': 'Đạt SLA vận hành'}],
            'model_health_summary': {'total_pipelines': 1, 'healthy_pipelines': 1, 'holdout_lock_status': 'Nguyên vẹn SHA-256', 'overall_sla': 'Ổn định'},
        }
        self.assertEqual(answer_special_question('Gom đơn PO theo nhà cung cấp', snap3)['answer_type'], 'tool')
        self.assertEqual(answer_special_question('Chu kỳ chuyển đổi tiền mặt CCC', snap3)['answer_type'], 'tool')
        self.assertEqual(answer_special_question('Sức khỏe mô hình dự báo', snap3)['answer_type'], 'tool')

    def test_market_basket_hypergeometric_fdr_and_monotonic_asymmetric_conformal(self):
        from datetime import date, timedelta
        import math
        combos = enrich_market_basket_rules([
            {'product_a': 'Cà phê 3in1', 'product_b': 'Nước sâm', 'co_orders': 63, 'support_pct': 1.05, 'confidence_pct': 13.1, 'lift_score': 1.76},
            {'product_a': 'Phở bò', 'product_b': 'Bún gạo', 'co_orders': 79, 'support_pct': 1.32, 'confidence_pct': 14.1, 'lift_score': 1.74},
        ], sample_orders=6000)
        self.assertEqual(len(combos), 2)
        self.assertAlmostEqual(combos[0]['expected_co_orders'], round(63 / 1.76, 1), places=1)
        self.assertGreater(combos[0]['z_score'], 4.0)
        self.assertLess(combos[0]['fdr_q_value'], 0.001)
        self.assertIn('q < 1%', combos[0]['significance'])

        start = date(2025, 1, 1)
        history = [
            (start + timedelta(days=i), 1000.0 + 180.0 * math.sin(2 * math.pi * i / 7.0) + ((i % 19) - 9) * (4.0 + (i % 4) * 9.0))
            for i in range(220)
        ]
        ev = evaluate(history, horizon=28, nonnegative=True)
        by_week = ev['metrics']['interval_by_lead_week']
        lows = [w['lower_offset'] for w in by_week]
        highs = [w['upper_offset'] for w in by_week]
        self.assertEqual(lows, sorted(lows))
        self.assertEqual(highs, sorted(highs))
        self.assertIsNotNone(ev['metrics'].get('asym_holdout_interval_coverage'))


if __name__ == '__main__':
    unittest.main()
