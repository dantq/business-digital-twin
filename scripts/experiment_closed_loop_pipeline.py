"""End-to-End 9-Step Unified Pipeline & Closed-Loop PostgreSQL Execution Benchmark.

Executes and verifies the complete chain requested in the unified thesis roadmap:
  Step 1: Live PostgreSQL twin ledger snapshot & zero-sum balance_cache check.
  Step 2-3: Summary from verified FreshRetailNet-50K outage-recovery & LightGBM/Ensemble JSONs.
  Step 4-5: Live PPO-FEFO replenishment proposal generation over PostgreSQL snapshot.
  Step 6: Isolated temporary SQLite approval ledger + idempotency + consolidation verification.
  Step 7: Closed-loop PostgreSQL sandbox execution (PURCHASE_BATCH -> PURCHASE_ORDER ->
          GOODS_RECEIPT -> FEFO Lot -> Supplier Invoice -> Balanced Double-Entry Journal),
          firing SET CONSTRAINTS ALL IMMEDIATE + 15/15 live-DB scoped checks AND full 63/63
          cross-ledger checks on an isolated temporary PostgreSQL twin DB, then rolling back cleanly.
  Step 8: Post-decision 14-day before-vs-after FEFO impact (nominal & +3d delay stress).
  Step 9: Cross-cutting Vietnamese AI assistant queries over the same unified snapshot.

Writes verified JSON report to docs/EXPERIMENT-CLOSED-LOOP-PIPELINE.json.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import sys
import tempfile
from uuid import uuid4

import psycopg
from psycopg import sql as psql

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))


def _load_env() -> None:
    env_path = ROOT / '.env'
    if env_path.exists():
        for raw in env_path.read_text(encoding='utf-8-sig').splitlines():
            line = raw.strip()
            if line and not line.startswith('#') and '=' in line:
                k, v = line.split('=', 1)
                os.environ.setdefault(k.strip(), v.strip())


_load_env()

from retail_app.assistant import answer_special_question  # noqa: E402
from retail_app.closed_loop_sim import (  # noqa: E402
    _snapshot_pg_state,
    simulate_decision_execution,
)
from retail_app.decisions import list_decisions, record_decision, record_execution_audit  # noqa: E402
from retail_app.server import snapshot as build_live_snapshot  # noqa: E402
from twin.engine import initialize as init_twin_db, run_until as run_twin_until  # noqa: E402
from twin.model import Config, START, at  # noqa: E402


def _verify_full_63_checks_on_isolated_pg(sample_rows: list[dict]) -> dict:
    """Create a fresh isolated twin PG DB, run closed-loop execution + all 63 checks, and drop DB."""
    tmp_dbname = f'twin_cl_{uuid4().hex[:10]}'
    cfg = Config(products=6, customers=60, stores=2, suppliers=2, orders_per_day=5)
    with psycopg.connect('', dbname='postgres', autocommit=True) as admin:
        admin.execute(psql.SQL('CREATE DATABASE {}').format(psql.Identifier(tmp_dbname)))
    try:
        with psycopg.connect('', dbname=tmp_dbname, autocommit=True) as conn:
            init_twin_db(conn, cfg)
            run_twin_until(conn, cfg, at(START.fromordinal(START.toordinal() + 3), 12), validate_final=True)
            rows_pg = conn.execute(
                'SELECT s.name, p.name, m.purchase_multiple, coalesce(m.shelf_life_days, 90), p.base_cost '
                'FROM master.stores s CROSS JOIN master.products p '
                'JOIN master.product_policies m ON m.product_id=p.id '
                'ORDER BY s.id, p.id LIMIT 4'
            ).fetchall()
            before_iso = _snapshot_pg_state(conn)

        iso_rows = [
            {
                'store': st,
                'product': pr,
                'daily_units': 10.0,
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
            'po_urgent', iso_rows, scope_target='Toàn chuỗi (2 CH)',
            late_days=0, run_full_checks=True, dbname=tmp_dbname, decision_id='iso63',
        )
        with psycopg.connect('', dbname=tmp_dbname, autocommit=True) as conn:
            after_iso = _snapshot_pg_state(conn)
        return {
            'isolated_db': tmp_dbname,
            'checks_passed': res['ledger_reconciliation']['checks_passed'],
            'checks_total': res['ledger_reconciliation']['checks_total'],
            'debit_equals_credit': res['ledger_reconciliation']['debit_equals_credit'],
            'po_count': res['executed_summary']['po_count'],
            'zero_mutation_after_rollback': (before_iso == after_iso),
        }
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


def main() -> None:
    print('=== Running End-to-End 9-Step Unified Closed-Loop Pipeline Benchmark ===', flush=True)

    # Step 1: Load dashboard snapshot (or build live) & snapshot live PG balance cache
    snap_cache = ROOT / '.venv' / 'dashboard-snapshot.json'
    if snap_cache.exists():
        snap = json.loads(snap_cache.read_text(encoding='utf-8'))
    else:
        snap = build_live_snapshot()
    rep = (snap.get('forecast') or {}).get('replenishment') or []
    positive_rep = [r for r in rep if int(r.get('suggested_units') or 0) > 0]
    urgent_rep = [
        r for r in positive_rep
        if str(r.get('po_priority') or '').startswith(('1.', '2.'))
    ]
    print(f'Live snapshot as_of={snap.get("as_of")}, replenishment={len(rep)}, positive={len(positive_rep)}, urgent={len(urgent_rep)}', flush=True)

    with psycopg.connect('', dbname='twin', autocommit=False) as conn:
        try:
            baseline_before = _snapshot_pg_state(conn)
        finally:
            conn.rollback()
    assert baseline_before['balance_cache_net_vnd'] == 0, 'balance_cache must sum to zero!'
    print(
        f'Step 1 Live PG baseline: balance_cache_pos==neg=={baseline_before["balance_cache_pos_vnd"]:,} VND, '
        f'inv_units={baseline_before["inventory_units"]:,}, active_lots={baseline_before["active_lots_count"]:,}',
        flush=True,
    )

    # Step 2-3: Load verified offline forecast benchmark summary
    fc_json = json.loads((ROOT / 'docs' / 'EXPERIMENT-ML-DL-FORECAST-247.json').read_text(encoding='utf-8'))
    pooled_fc = ((fc_json.get('part_b_multi_sku_forecasting') or {}).get('cohorts') or {}).get('pooled_247', {}).get('models') or {}
    rec_fc = (fc_json.get('part_a_censoring_imputation') or {}).get('by_severity') or {}

    # Step 6: Isolated temporary approval ledger + idempotency + consolidation check
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp_db = Path(tmpdir) / 'decision_test.sqlite3'
        as_of = str(snap.get('as_of') or '')
        po_urgent_cost = sum(int(r.get('estimated_po_cost') or 0) for r in urgent_rep)
        po_full_cost = sum(int(r.get('estimated_po_cost') or 0) for r in positive_rep)

        d_urg_1 = record_decision({
            'decision_type': 'po_urgent',
            'scope_target': 'Toàn chuỗi (10 CH)',
            'actor_role': 'ops',
            'status': 'approved',
            'estimated_amount': po_urgent_cost,
            'item_count': len(urgent_rep),
            'as_of': as_of,
            'note': 'Kiểm chứng khép kín đơn khẩn cấp PPO-FEFO',
        }, db_path=tmp_db)
        d_urg_dup = record_decision({
            'decision_type': 'po_urgent',
            'scope_target': 'Toàn chuỗi (10 CH)',
            'actor_role': 'ops',
            'status': 'approved',
            'estimated_amount': po_urgent_cost,
            'item_count': len(urgent_rep),
            'as_of': as_of,
            'note': 'Kiểm chứng khép kín đơn khẩn cấp PPO-FEFO',
        }, db_path=tmp_db)
        assert d_urg_dup.get('already_approved') is True

        # Step 7 & 8 on live 5-year twin PG: fast 15/15 scoped + trigger verification
        sim_urgent = simulate_decision_execution(
            'po_urgent', rep, scope_target='Toàn chuỗi (10 CH)',
            late_days=0, run_full_checks=False, decision_id=d_urg_1['decision_uid'],
        )
        record_execution_audit(sim_urgent, decision_uid=d_urg_1['decision_uid'], db_path=tmp_db)

        sim_urgent_delay3 = simulate_decision_execution(
            'po_urgent', rep, scope_target='Toàn chuỗi (10 CH)',
            late_days=3, run_full_checks=False,
        )

        d_sup = record_decision({
            'decision_type': 'po_supplier',
            'scope_target': '10 Nhà cung cấp (Toàn chuỗi)',
            'actor_role': 'owner',
            'status': 'approved',
            'estimated_amount': po_full_cost,
            'item_count': len(positive_rep),
            'as_of': as_of,
            'note': 'Kiểm chứng khép kín gói PO trọn 10 nhà cung cấp',
        }, db_path=tmp_db)
        assert int(d_sup.get('superseded_count') or 0) >= 1

        sim_supplier = simulate_decision_execution(
            'po_supplier', rep, scope_target='10 Nhà cung cấp (Toàn chuỗi)',
            late_days=0, run_full_checks=False, decision_id=d_sup['decision_uid'],
        )
        record_execution_audit(sim_supplier, decision_uid=d_sup['decision_uid'], db_path=tmp_db)
        ledger_state = list_decisions(db_path=tmp_db)

    # Confirm zero residual sandbox keys on live PG after rollbacks
    po_check_keys = (
        sim_urgent['executed_po_keys']
        + sim_urgent_delay3['executed_po_keys']
        + sim_supplier['executed_po_keys']
    )
    with psycopg.connect('', dbname='twin', autocommit=False) as conn:
        try:
            leftover_ev = conn.execute(
                'SELECT count(*) FROM simulation.events WHERE id = ANY(%s::text[])',
                (po_check_keys,),
            ).fetchone()[0]
            leftover_po = conn.execute(
                'SELECT count(*) FROM procurement.purchase_orders WHERE id = ANY(%s::text[])',
                (po_check_keys,),
            ).fetchone()[0]
            bal_after = _snapshot_pg_state(conn)
        finally:
            conn.rollback()
    assert int(leftover_ev) == 0 and int(leftover_po) == 0, 'Leftover sandbox keys in twin DB!'
    assert bal_after['balance_cache_net_vnd'] == 0, 'balance_cache net != 0!'
    print('Confirmed ZERO leftover sandbox keys on live PostgreSQL after all rollbacks.', flush=True)

    # Verify full 63/63 twin.checks.validate() on an isolated fresh PostgreSQL twin DB
    iso_63 = _verify_full_63_checks_on_isolated_pg([])
    assert iso_63['checks_passed'] == iso_63['checks_total'] == 63
    print(f'Isolated PG full cross-ledger verification: {iso_63["checks_passed"]}/{iso_63["checks_total"]} PASS, zero_mutation={iso_63["zero_mutation_after_rollback"]}', flush=True)

    # Step 9: Cross-cutting AI assistant queries over the same unified snapshot
    probe_questions = [
        'Đề xuất đặt hàng PO hoặc giao trễ nhà cung cấp hiện tại ra sao?',
        'Những lô hàng nào sắp hết hạn cần ưu tiên xử lý trước?',
        'Theo quy định nghiệp vụ FEFO của công ty thì ngưỡng xả hàng và giới hạn tồn là bao nhiêu?',
    ]
    ai_probes = []
    for q in probe_questions:
        ans = answer_special_question(q, data=snap) or {}
        ai_probes.append({
            'question': q,
            'route': ans.get('route') or ans.get('mode') or ans.get('source'),
            'ok': bool(ans.get('answer')),
            'answer_chars': len(str(ans.get('answer') or '')),
        })

    out = {
        'benchmark': 'Unified_9Step_Closed_Loop_PostgreSQL_Pipeline',
        'as_of': str(snap.get('as_of') or ''),
        'step1_pg_baseline': baseline_before,
        'isolated_full_63_checks_verification': iso_63,
        'step2_3_forecast_reference': {
            'primary_deployment_model': 'LightGBM Pinball [q05, q50, q95]',
            'lightgbm_wape_pct': ((pooled_fc.get('lgbm_raw') or {}).get('all_days') or {}).get('wape_pct'),
            'ensemble_benchmark_wape_pct': ((pooled_fc.get('ml_dl_ensemble') or {}).get('all_days') or {}).get('wape_pct'),
            'ensemble_pinball': ((pooled_fc.get('ml_dl_ensemble') or {}).get('all_days') or {}).get('mean_pinball'),
            'ensemble_cov90_pct': ((pooled_fc.get('ml_dl_ensemble') or {}).get('all_days') or {}).get('cov90_pct'),
            'outage_1h_raw_wape_pct': ((rec_fc.get('1h_outage') or {}).get('raw_observed') or {}).get('wape_pct'),
            'outage_12h_mlp_wape_pct': ((rec_fc.get('12h_outage') or {}).get('pytorch_mlp_imputer') or {}).get('wape_pct'),
        },
        'step4_5_replenishment_proposal': {
            'total_sku_store_pairs': len(rep),
            'positive_order_lines': len(positive_rep),
            'urgent_order_lines': len(urgent_rep),
            'po_urgent_estimated_vnd': po_urgent_cost,
            'po_supplier_estimated_vnd': po_full_cost,
        },
        'step6_approval_audit': {
            'idempotency_verified': True,
            'superseded_on_consolidated': True,
            'approved_count_after_consolidation': ledger_state['approved_count'],
            'executions_logged': len(ledger_state.get('executions') or []),
        },
        'step7_8_sandbox_po_urgent': sim_urgent,
        'step7_8_sandbox_po_urgent_delay_3d': sim_urgent_delay3,
        'step7_8_sandbox_po_supplier': sim_supplier,
        'pg_zero_mutation_after_rollback': (int(leftover_ev) == 0 and int(leftover_po) == 0 and iso_63['zero_mutation_after_rollback']),
        'step9_ai_cross_cutting': ai_probes,
    }
    out_path = ROOT / 'docs' / 'EXPERIMENT-CLOSED-LOOP-PIPELINE.json'
    out_path.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding='utf-8')
    print(f'Wrote {out_path}', flush=True)
    for label, s in [('PO Urgent (0d)', sim_urgent), ('PO Urgent (+3d)', sim_urgent_delay3), ('PO Full Supplier (0d)', sim_supplier)]:
        es = s['executed_summary']
        lr = s['ledger_reconciliation']
        ev = s['post_decision_evaluation']
        print(
            f'  {label}: PO={es["po_count"]}, Units={es["total_units"]:,}, Gross={es["gross_amount_vnd"]:,} VND, '
            f'Checks={lr["checks_passed"]}/{lr["checks_total"]}, Debit==Credit={lr["debit_equals_credit"]}, '
            f'Fill={ev["fill_rate_before_pct"]}%->{ev["fill_rate_after_pct"]}%, '
            f'Cover={ev["cover_days_before"]}d->{ev["cover_days_after"]}d, Spoil={ev["spoilage_rate_after_pct"]}%',
            flush=True,
        )


if __name__ == '__main__':
    main()
