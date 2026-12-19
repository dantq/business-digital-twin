"""Unit and live PostgreSQL sandbox tests for closed-loop execution (Steps 7-8)."""
from __future__ import annotations

import json
import os
from pathlib import Path
import sys
import tempfile
import unittest

import psycopg

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))

from retail_app.closed_loop_sim import (  # noqa: E402
    _snapshot_pg_state,
    evaluate_post_decision_impact,
    filter_decision_replenishment_rows,
    simulate_decision_execution,
)
from retail_app.decisions import (  # noqa: E402
    list_decisions,
    manage_decision,
    record_decision,
    record_execution_audit,
)


def _load_env_for_pg() -> None:
    env_path = ROOT / '.env'
    if env_path.exists():
        for raw in env_path.read_text(encoding='utf-8-sig').splitlines():
            line = raw.strip()
            if line and not line.startswith('#') and '=' in line:
                k, v = line.split('=', 1)
                os.environ.setdefault(k.strip(), v.strip())


def _sample_replenishment_rows() -> list[dict]:
    return [
        {
            'store': 'Store 1',
            'product': 'SKU 1',
            'daily_units': 12.0,
            'available': 10,
            'incoming': 0,
            'suggested_units': 48,
            'po_priority': '1. Khẩn cấp (≤ 3,5 ngày)',
            'shelf_life_days': 14,
            'unit_cost': 25000,
        },
        {
            'store': 'Store 2',
            'product': 'SKU 2',
            'daily_units': 8.0,
            'available': 60,
            'incoming': 10,
            'suggested_units': 24,
            'po_priority': '3. Bổ sung định kỳ',
            'shelf_life_days': 90,
            'unit_cost': 30000,
        },
    ]


class ClosedLoopExecutionTest(unittest.TestCase):
    def test_filter_replenishment_by_type_and_store_scope(self) -> None:
        rows = _sample_replenishment_rows()
        urg = filter_decision_replenishment_rows(rows, 'po_urgent', 'Toàn chuỗi (10 CH)')
        self.assertEqual(len(urg), 1)
        self.assertEqual(urg[0]['store'], 'Store 1')

        sup = filter_decision_replenishment_rows(rows, 'po_supplier', 'Toàn chuỗi (10 CH)')
        self.assertEqual(len(sup), 2)

        scoped = filter_decision_replenishment_rows(rows, 'po_supplier', 'Store 2')
        self.assertEqual(len(scoped), 1)
        self.assertEqual(scoped[0]['store'], 'Store 2')

        with self.assertRaises(ValueError):
            filter_decision_replenishment_rows(rows, 'vip_rescue')

    def test_post_decision_evaluation_improves_fill_and_respects_delay(self) -> None:
        lines = [
            {
                'daily_units': 10.0,
                'available': 10.0,
                'incoming': 0.0,
                'quantity': 120.0,
                'unit_cost': 20000.0,
                'unit_price': 28000.0,
                'shelf_life_days': 14,
                'lead_days': 2,
            }
        ]
        ev0 = evaluate_post_decision_impact(lines, horizon_days=14, late_days=0)
        ev3 = evaluate_post_decision_impact(lines, horizon_days=14, late_days=3)

        self.assertGreater(ev0['fill_rate_after_pct'], ev0['fill_rate_before_pct'])
        self.assertGreater(ev0['cover_days_after'], ev0['cover_days_before'])
        self.assertGreater(ev0['protected_revenue_vnd'], 0)
        self.assertGreaterEqual(ev0['fill_rate_after_pct'], ev3['fill_rate_after_pct'])
        self.assertEqual(ev3['late_days_applied'], 3)

    def test_decision_execution_audit_persistence_and_clear(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db = Path(tmpdir) / 'audit.sqlite3'
            dec = record_decision(
                {
                    'decision_type': 'po_urgent',
                    'scope_target': 'Toàn chuỗi (10 CH)',
                    'actor_role': 'ops',
                    'status': 'approved',
                    'estimated_amount': 1200000,
                    'item_count': 1,
                    'as_of': '2026-12-16T14:00:00+07:00',
                    'note': 'Unit test decision',
                },
                db_path=db,
            )
            fake_sim = {
                'ok': True,
                'execution_id': 'SIMDEAD1234',
                'decision_type': 'po_urgent',
                'scope_target': 'Toàn chuỗi (10 CH)',
                'sandbox_rolled_back': True,
                'executed_summary': {
                    'po_count': 2,
                    'gr_count': 2,
                    'lot_count': 2,
                    'total_units': 96,
                    'net_amount_vnd': 2400000,
                    'tax_amount_vnd': 240000,
                    'gross_amount_vnd': 2640000,
                },
                'ledger_reconciliation': {
                    'checks_passed': 63,
                    'checks_total': 63,
                    'debit_equals_credit': True,
                },
                'post_decision_evaluation': {
                    'fill_rate_before_pct': 64.0,
                    'fill_rate_after_pct': 98.5,
                    'cover_days_before': 3.2,
                    'cover_days_after': 12.1,
                    'spoilage_rate_after_pct': 0.0,
                },
            }
            audit = record_execution_audit(fake_sim, decision_uid=dec['decision_uid'], db_path=db)
            self.assertEqual(audit['checks_passed'], 63)

            listing = list_decisions(db_path=db)
            self.assertEqual(len(listing['executions']), 1)
            self.assertIn('latest_execution', listing['decisions'][0])
            self.assertEqual(listing['decisions'][0]['latest_execution']['execution_id'], 'SIMDEAD1234')

            manage_decision({'action': 'clear_history', 'keep_active': False}, db_path=db)
            cleared = list_decisions(db_path=db)
            self.assertEqual(len(cleared['executions']), 0)

    def test_live_postgresql_sandbox_po_execution_and_zero_mutation(self) -> None:
        _load_env_for_pg()
        with psycopg.connect('', dbname='twin', autocommit=False) as conn:
            try:
                before = _snapshot_pg_state(conn)
                rows_pg = conn.execute(
                    'SELECT s.name, p.name, m.purchase_multiple, coalesce(m.shelf_life_days, 90), p.base_cost '
                    'FROM master.stores s CROSS JOIN master.products p '
                    'JOIN master.product_policies m ON m.product_id=p.id '
                    'ORDER BY s.id, p.id LIMIT 3'
                ).fetchall()
            finally:
                conn.rollback()

        sample_rows = [
            {
                'store': st,
                'product': pr,
                'daily_units': 10.0,
                'available': 5,
                'incoming': 0,
                'suggested_units': max(mult, mult * 2),
                'po_priority': '1. Khẩn cấp (≤ 3,5 ngày)',
                'shelf_life_days': sh,
                'unit_cost': int(bc),
            }
            for st, pr, mult, sh, bc in rows_pg
        ]

        res = simulate_decision_execution(
            'po_urgent',
            sample_rows,
            scope_target='Toàn chuỗi (10 CH)',
            late_days=1,
            run_full_checks=False,
            decision_id='unittest_pg_01',
        )
        self.assertTrue(res['ok'])
        self.assertTrue(res['sandbox_rolled_back'])
        self.assertTrue(res['ledger_reconciliation']['debit_equals_credit'])
        self.assertEqual(res['executed_summary']['po_count'], 3)
        self.assertEqual(res['executed_summary']['lot_count'], 3)
        self.assertEqual(res['ledger_reconciliation']['checks_total'], 15)
        self.assertEqual(
            res['ledger_reconciliation']['checks_passed'],
            res['ledger_reconciliation']['checks_total'],
        )
        self.assertGreater(
            res['post_decision_evaluation']['fill_rate_after_pct'],
            res['post_decision_evaluation']['fill_rate_before_pct'],
        )

        # Verify rollback left ZERO residual unittest_pg_01 rows on live twin DB
        with psycopg.connect('', dbname='twin', autocommit=False) as conn:
            try:
                leftover = conn.execute(
                    'SELECT count(*) FROM simulation.events WHERE id = ANY(%s::text[])',
                    (res['executed_po_keys'],),
                ).fetchone()[0]
            finally:
                conn.rollback()
        self.assertEqual(int(leftover), 0)

    def test_empty_eligible_rows_raises_value_error(self) -> None:
        with self.assertRaises(ValueError):
            simulate_decision_execution('po_urgent', [], scope_target='Toàn chuỗi (10 CH)')

    def test_isolated_postgresql_full_63_checks_execution(self) -> None:
        _load_env_for_pg()
        from uuid import uuid4
        from psycopg import sql as psql
        from twin.engine import initialize as init_twin_db, run_until as run_twin_until
        from twin.model import Config, START, at

        tmp_dbname = f'twin_ut_{uuid4().hex[:10]}'
        cfg = Config(products=6, customers=40, stores=1, suppliers=2, orders_per_day=3)
        with psycopg.connect('', dbname='postgres', autocommit=True) as admin:
            admin.execute(psql.SQL('CREATE DATABASE {}').format(psql.Identifier(tmp_dbname)))
        try:
            with psycopg.connect('', dbname=tmp_dbname, autocommit=True) as conn:
                init_twin_db(conn, cfg)
                run_twin_until(conn, cfg, at(START.fromordinal(START.toordinal() + 2), 12), validate_final=True)
                rows_pg = conn.execute(
                    'SELECT s.name, p.name, m.purchase_multiple, coalesce(m.shelf_life_days, 90), p.base_cost '
                    'FROM master.stores s CROSS JOIN master.products p '
                    'JOIN master.product_policies m ON m.product_id=p.id '
                    'ORDER BY s.id, p.id LIMIT 2'
                ).fetchall()
                before_iso = _snapshot_pg_state(conn)

            iso_rows = [
                {
                    'store': st,
                    'product': pr,
                    'daily_units': 8.0,
                    'available': 4,
                    'incoming': 0,
                    'suggested_units': max(mult, mult * 2),
                    'po_priority': '1. Khẩn cấp (≤ 3,5 ngày)',
                    'shelf_life_days': sh,
                    'unit_cost': int(bc),
                }
                for st, pr, mult, sh, bc in rows_pg
            ]
            res = simulate_decision_execution(
                'po_urgent', iso_rows, scope_target=str(iso_rows[0]['store']),
                late_days=0, run_full_checks=True, dbname=tmp_dbname, decision_id='ut_iso63',
            )
            self.assertEqual(res['ledger_reconciliation']['checks_passed'], 63)
            self.assertEqual(res['ledger_reconciliation']['checks_total'], 63)
            self.assertTrue(res['ledger_reconciliation']['debit_equals_credit'])
            with psycopg.connect('', dbname=tmp_dbname, autocommit=True) as conn:
                after_iso = _snapshot_pg_state(conn)
            self.assertEqual(before_iso, after_iso)
        finally:
            with psycopg.connect('', dbname='postgres', autocommit=True) as admin:
                admin.execute(
                    psql.SQL(
                        "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
                        "WHERE datname=%s AND pid <> pg_backend_pid()"
                    ),
                    (tmp_dbname,),
                )
                admin.execute(psql.SQL('DROP DATABASE IF EXISTS {}').format(psql.Identifier(tmp_dbname)))


if __name__ == '__main__':
    unittest.main()
