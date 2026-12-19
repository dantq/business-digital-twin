"""V15 P0 Forensic Fixes & Uncensored Panel-ETS Closed-Loop Verification:
1. Exact PostgreSQL procurement receipt reconciliation using ROW_NUMBER() separating
   the 600 opening-stock seed receipts (initial-purchase:*) from operational purchase orders
   (fixing the prior LIKE '%:1'/'%:2' bug that omitted 580 initial receipts).
2. Direct comparison of Panel-ETS (raw) vs Panel-ETS (uncensored via Eq. 1.2) on the exact
   247-series / 124-SKU 5-window FreshRetailNet-50K cohort:
   - Forecasting: All-day WAPE/Bias vs In-stock-day WAPE/Bias (where observed = true demand)
     + SKU-clustered paired Wilcoxon-Holm.
   - Closed-loop FEFO Inventory (200 regular series, 7d fresh & 14d chilled, regular & 35% delay):
     evaluated on BOTH observed sales (y) and uncensored recovered demand (D_hat), proving
     the exact trade-off between raw Panel-ETS and uncensored Panel-ETS when linked to FEFO.
3. Exact FreshRetailNet-50K global normalization audit stats (fraction non-integer, mean, range).
"""

from __future__ import annotations

import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import psycopg
import pyarrow.parquet as pq
from scipy.stats import wilcoxon

sys.stdout.reconfigure(encoding='utf-8')
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
sys.path.insert(0, str(ROOT / 'scripts'))

import experiment_freshretailnet_multisku_v13 as v13  # noqa: E402
from retail_app.forecast_models import forecast as stat_forecast  # noqa: E402
from retail_app.panel_forecast import GlobalPanelForecaster, uncensor_stockout_series  # noqa: E402


def _load_env() -> None:
    env_p = ROOT / '.env'
    if env_p.exists():
        for line in env_p.read_text(encoding='utf-8-sig').splitlines():
            if '=' in line and not line.strip().startswith('#'):
                k, v = line.split('=', 1)
                os.environ.setdefault(k.strip(), v.strip())


def run_part_1_exact_pg_receipt_reconciliation() -> dict:
    """Audit live PostgreSQL procurement receipts with zero missing rows."""
    print('=== PART 1: Exact PostgreSQL Receipt Reconciliation (ROW_NUMBER) ===', flush=True)
    _load_env()
    with psycopg.connect('', dbname='twin', connect_timeout=5) as conn:
        with conn.cursor() as cur:
            cur.execute('SELECT processed_until::text FROM simulation.dataset WHERE id = 1')
            as_of = cur.fetchone()[0]
            cur.execute("""
                SELECT
                    count(*) AS total_pos_all,
                    count(*) FILTER (WHERE id LIKE 'initial-purchase:%') AS initial_pos,
                    count(*) FILTER (WHERE id NOT LIKE 'initial-purchase:%') AS op_pos_all
                FROM procurement.purchase_orders
            """)
            po_all, po_init, po_op = [int(x) for x in cur.fetchone()]

            cur.execute("""
                WITH ranked AS (
                    SELECT
                        g.id,
                        g.purchase_id,
                        e.occurred_at,
                        po.expected_at,
                        (g.purchase_id LIKE 'initial-purchase:%') AS is_init,
                        ROW_NUMBER() OVER (PARTITION BY g.purchase_id ORDER BY e.occurred_at, g.id) AS seq
                    FROM procurement.goods_receipts g
                    JOIN simulation.events e ON e.id = g.id
                    JOIN procurement.purchase_orders po ON po.id = g.purchase_id
                )
                SELECT
                    count(*) AS gr_all,
                    count(*) FILTER (WHERE is_init) AS gr_init,
                    count(*) FILTER (WHERE is_init AND occurred_at > expected_at) AS gr_init_late,
                    count(*) FILTER (WHERE NOT is_init) AS gr_op,
                    count(*) FILTER (WHERE NOT is_init AND occurred_at > expected_at) AS gr_op_late,
                    count(*) FILTER (WHERE NOT is_init AND seq = 1) AS gr_op_1,
                    count(*) FILTER (WHERE NOT is_init AND seq = 1 AND occurred_at > expected_at) AS gr_op_1_late,
                    count(*) FILTER (WHERE NOT is_init AND seq = 2) AS gr_op_2,
                    count(*) FILTER (WHERE NOT is_init AND seq = 2 AND occurred_at > expected_at) AS gr_op_2_late,
                    count(*) FILTER (WHERE NOT is_init AND seq >= 3) AS gr_op_3plus,
                    count(DISTINCT purchase_id) FILTER (WHERE NOT is_init) AS op_pos_received,
                    count(DISTINCT purchase_id) FILTER (WHERE NOT is_init AND occurred_at > expected_at) AS op_pos_any_late,
                    max(EXTRACT(EPOCH FROM (occurred_at - expected_at)) / 86400.0) FILTER (WHERE NOT is_init) AS max_delay,
                    round(avg(GREATEST(0.0, EXTRACT(EPOCH FROM (occurred_at - expected_at)) / 86400.0)) FILTER (WHERE NOT is_init)::numeric, 2) AS avg_delay_all,
                    round(avg(EXTRACT(EPOCH FROM (occurred_at - expected_at)) / 86400.0) FILTER (WHERE NOT is_init AND occurred_at > expected_at)::numeric, 2) AS avg_delay_late
                FROM ranked
            """)
            r = cur.fetchone()

    gr_all, gr_init, gr_init_late = int(r[0]), int(r[1]), int(r[2])
    gr_op, gr_op_late = int(r[3]), int(r[4])
    gr_op_1, gr_op_1_late = int(r[5]), int(r[6])
    gr_op_2, gr_op_2_late = int(r[7]), int(r[8])
    gr_op_3plus = int(r[9])
    op_pos_recv, op_pos_late = int(r[10]), int(r[11])
    op_pos_pending = po_op - op_pos_recv

    # Verify exact arithmetic invariants!
    assert gr_op_1 + gr_op_2 + gr_op_3plus == gr_op, 'Operational receipt partition mismatch!'
    assert gr_op + gr_init == gr_all, 'Total DB receipt partition mismatch!'
    assert po_init + po_op == po_all, 'PO partition mismatch!'
    assert op_pos_recv == gr_op_1, 'Received operational POs must equal batch-1 receipts!'

    out = {
        'db_as_of': as_of,
        'pos_total_all': po_all,
        'pos_initial_seed': po_init,
        'pos_operational_total': po_op,
        'pos_operational_received': op_pos_recv,
        'pos_operational_pending': op_pos_pending,
        'receipts_total_all_db': gr_all,
        'receipts_initial_seed': gr_init,
        'receipts_initial_seed_late': gr_init_late,
        'receipts_operational_total': gr_op,
        'receipts_operational_late': gr_op_late,
        'receipts_operational_late_pct': round(100.0 * gr_op_late / max(gr_op, 1), 2),
        'receipts_op_batch1_total': gr_op_1,
        'receipts_op_batch1_late': gr_op_1_late,
        'receipts_op_batch1_late_pct': round(100.0 * gr_op_1_late / max(gr_op_1, 1), 2),
        'receipts_op_batch2_total': gr_op_2,
        'receipts_op_batch2_late': gr_op_2_late,
        'receipts_op_batch2_late_pct': round(100.0 * gr_op_2_late / max(gr_op_2, 1), 2),
        'receipts_op_batch3plus': gr_op_3plus,
        'pos_operational_any_late': op_pos_late,
        'pos_operational_any_late_pct': round(100.0 * op_pos_late / max(op_pos_recv, 1), 2),
        'max_delay_days': round(float(r[12] or 0.0), 2),
        'avg_delay_all_days': float(r[13] or 0.0),
        'avg_delay_when_late_days': float(r[14] or 0.0),
        'arithmetic_check': (
            f'Batch1 ({gr_op_1}) + Batch2 ({gr_op_2}) + Batch3+ ({gr_op_3plus}) = Operational ({gr_op}); '
            f'Operational ({gr_op}) + InitialSeed ({gr_init}) = AllDB ({gr_all}); '
            f'OpPO_Recv ({op_pos_recv}) + OpPO_Pending ({op_pos_pending}) + InitPO ({po_init}) = AllPO ({po_all}).'
        ),
        'prior_bug_root_cause': (
            'Prior LIKE %:1 / %:2 pattern omitted 580 opening-stock receipts (initial-purchase:* for product_id 3..60) '
            'and misclassified 10 initial receipts of product_id=2 as split batch-2.'
        ),
    }
    print(f"  DB as_of={as_of}: {out['arithmetic_check']}", flush=True)
    print(
        f"  Op late={gr_op_late}/{gr_op} ({out['receipts_operational_late_pct']}%), "
        f"B1 late={gr_op_1_late}/{gr_op_1} ({out['receipts_op_batch1_late_pct']}%), "
        f"B2 late={gr_op_2_late}/{gr_op_2} ({out['receipts_op_batch2_late_pct']}%), "
        f"PO any late={op_pos_late}/{op_pos_recv} ({out['pos_operational_any_late_pct']}%), "
        f"max={out['max_delay_days']}d, avg={out['avg_delay_all_days']}d",
        flush=True,
    )
    return out


def run_part_2_normalization_audit() -> dict:
    """Record exact FreshRetailNet-50K global normalization statistics from parquet."""
    tr = pq.read_table(ROOT / 'artifacts/external/freshretailnet-50k/train.parquet', columns=['sale_amount'])
    y = tr['sale_amount'].to_numpy(zero_copy_only=False)
    frac_non_int = float(np.mean(np.abs(y - np.round(y)) > 1e-6)) * 100.0
    return {
        'dataset': 'FreshRetailNet-50K (train.parquet, 4.5M rows)',
        'dtype': str(y.dtype),
        'mean_normalized': round(float(np.mean(y)), 4),
        'min_normalized': round(float(np.min(y)), 4),
        'max_normalized': round(float(np.max(y)), 4),
        'non_integer_fraction_pct': round(frac_non_int, 2),
        'scale_invariant_metrics': ['WAPE', 'Bias', 'Fill Rate %', 'Stockout Day %', 'Waste Rate %', 'Conformal Coverage %', 'MPIW % of Mean'],
        'note': (
            'Official FreshRetailNet-50K specification (arXiv:2505.16319) states sale_amount and hours_sale '
            'are globally normalized by a hidden constant multiplier. All ratio/percentage KPIs are mathematically '
            'invariant; MAE/MPIW are in normalized units, and FEFO 10x integer scaling + VND unit prices represent '
            'scenario parameterization for relative policy comparison only.'
        ),
    }


def run_part_3_uncensored_panel_ets_comparison() -> dict:
    """Direct comparison of Panel-ETS (raw) vs Panel-ETS (uncensored) across 247 series & 200-series FEFO."""
    print('=== PART 3: Panel-ETS (Raw) vs Panel-ETS (Uncensored) Forecast + Closed-Loop FEFO ===', flush=True)
    tier_keys, series_map, all_dates, _meta = v13.load_stratified_multisku_panel()
    origins = [62, 69, 76, 83, 90]
    horizon = 7
    t_eval = len(origins) * horizon

    fc_out = {}
    inv_inputs = {}

    for tier_name in ('high_regular_100', 'mid_regular_100', 'intermittent_sparse_100'):
        keys = tier_keys[tier_name]
        n_series = len(keys)
        actual_mat = np.zeros((t_eval, n_series), dtype=float)
        dhat_mat = np.zeros((t_eval, n_series), dtype=float)
        instock_mat = np.zeros((t_eval, n_series), dtype=bool)

        p_raw_hyb = np.zeros((t_eval, n_series), dtype=float)
        p_unc_hyb = np.zeros((t_eval, n_series), dtype=float)
        p_unc_panel = np.zeros((t_eval, n_series), dtype=float)
        p_unc_ets = np.zeros((t_eval, n_series), dtype=float)
        cqr_hi_raw = np.zeros((t_eval, n_series), dtype=float)
        cqr_hi_unc = np.zeros((t_eval, n_series), dtype=float)

        # Precompute strictly causal uncensored full 97-day series for each (s, p) to obtain D_hat_eval
        for s_idx, k in enumerate(keys):
            full_u = uncensor_stockout_series(
                series_map[k]['y'].tolist(), all_dates, series_map[k]['oos'].tolist(), open_hours=16.0
            )
            dhat_mat[:, s_idx] = full_u[62:62 + t_eval]

        for w_idx, origin in enumerate(origins):
            tr_dates = all_dates[:origin]
            ev_dates = all_dates[origin:origin + horizon]
            t_start = w_idx * horizon

            raw_series, unc_series = [], []
            for k in keys:
                y_tr = series_map[k]['y'][:origin].tolist()
                o_tr = series_map[k]['oos'][:origin].tolist()
                u_tr = uncensor_stockout_series(y_tr, tr_dates, o_tr, open_hours=16.0).tolist()
                raw_series.append({'values': y_tr, 'dates': tr_dates, 'stockout_hours': o_tr})
                unc_series.append({'values': u_tr, 'dates': tr_dates, 'stockout_hours': o_tr})

            panel_raw = GlobalPanelForecaster(
                horizon=horizon, min_history=28, loss='absolute_error',
                max_iter=140, max_depth=5, learning_rate=0.05,
                enable_cqr=True, strict_split_cqr=True, random_state=42,
            ).fit(raw_series)
            panel_unc = GlobalPanelForecaster(
                horizon=horizon, min_history=28, loss='absolute_error',
                max_iter=140, max_depth=5, learning_rate=0.05,
                enable_cqr=True, strict_split_cqr=True, random_state=42,
            ).fit(unc_series)

            for s_idx, k in enumerate(keys):
                y_tr = raw_series[s_idx]['values']
                o_tr = raw_series[s_idx]['stockout_hours']
                u_tr = unc_series[s_idx]['values']
                actual_mat[t_start:t_start + horizon, s_idx] = series_map[k]['y'][origin:origin + horizon]
                instock_mat[t_start:t_start + horizon, s_idx] = (series_map[k]['oos'][origin:origin + horizon] <= 0.0)

                ets_raw = np.asarray([max(0.0, float(v)) for v in stat_forecast(list(zip(tr_dates, y_tr)), ev_dates, 'auto_ets_damped')], dtype=float)
                ets_unc = np.asarray([max(0.0, float(v)) for v in stat_forecast(list(zip(tr_dates, u_tr)), ev_dates, 'auto_ets_damped')], dtype=float)

                pl_raw, _, hi_r = panel_raw.predict(y_tr, tr_dates, horizon=horizon, stockout_hours=o_tr, return_intervals=True)
                pl_unc, _, hi_u = panel_unc.predict(u_tr, tr_dates, horizon=horizon, stockout_hours=o_tr, return_intervals=True)

                p_raw_hyb[t_start:t_start + horizon, s_idx] = 0.55 * pl_raw + 0.45 * ets_raw
                p_unc_hyb[t_start:t_start + horizon, s_idx] = 0.55 * pl_unc + 0.45 * ets_unc
                p_unc_panel[t_start:t_start + horizon, s_idx] = pl_unc
                p_unc_ets[t_start:t_start + horizon, s_idx] = ets_unc
                cqr_hi_raw[t_start:t_start + horizon, s_idx] = hi_r
                cqr_hi_unc[t_start:t_start + horizon, s_idx] = hi_u

        # Paired Wilcoxon on in-stock days per series (raw Panel-ETS vs uncensored Panel-ETS)
        diff_in = []
        for s_idx in range(n_series):
            mask = instock_mat[:, s_idx]
            if np.any(mask):
                e_raw = float(np.mean(np.abs(actual_mat[mask, s_idx] - p_raw_hyb[mask, s_idx])))
                e_unc = float(np.mean(np.abs(actual_mat[mask, s_idx] - p_unc_hyb[mask, s_idx])))
                diff_in.append(e_raw - e_unc)
        diff_arr = np.asarray(diff_in, dtype=float)
        nz = diff_arr[np.abs(diff_arr) > 1e-12]
        _, p_in = wilcoxon(nz) if len(nz) > 0 else (0.0, 1.0)

        fc_out[tier_name] = {
            'n_series': n_series,
            'n_instock_obs': int(np.sum(instock_mat)),
            'all_days_vs_raw_y': {
                'panel_ets_raw': v13._metrics(actual_mat, p_raw_hyb),
                'panel_ets_uncensored': v13._metrics(actual_mat, p_unc_hyb),
                'panel_l1_uncensored': v13._metrics(actual_mat, p_unc_panel),
                'auto_ets_uncensored': v13._metrics(actual_mat, p_unc_ets),
            },
            'instock_days_true_demand': {
                'panel_ets_raw': v13._metrics(actual_mat[instock_mat], p_raw_hyb[instock_mat]),
                'panel_ets_uncensored': v13._metrics(actual_mat[instock_mat], p_unc_hyb[instock_mat]),
                'panel_l1_uncensored': v13._metrics(actual_mat[instock_mat], p_unc_panel[instock_mat]),
                'auto_ets_uncensored': v13._metrics(actual_mat[instock_mat], p_unc_ets[instock_mat]),
                'wilcoxon_p_raw_vs_unc_instock': round(float(p_in), 6),
            },
            'all_days_vs_dhat_recovered': {
                'panel_ets_raw': v13._metrics(dhat_mat, p_raw_hyb),
                'panel_ets_uncensored': v13._metrics(dhat_mat, p_unc_hyb),
                'panel_l1_uncensored': v13._metrics(dhat_mat, p_unc_panel),
            },
        }
        print(
            f"  [Forecast {tier_name}] All-day WAPE: raw={fc_out[tier_name]['all_days_vs_raw_y']['panel_ets_raw']['wape_pct']}% "
            f"vs unc={fc_out[tier_name]['all_days_vs_raw_y']['panel_ets_uncensored']['wape_pct']}% | "
            f"In-stock WAPE: raw={fc_out[tier_name]['instock_days_true_demand']['panel_ets_raw']['wape_pct']}% "
            f"vs unc={fc_out[tier_name]['instock_days_true_demand']['panel_ets_uncensored']['wape_pct']}% (p={p_in:.5f}) | "
            f"vs D_hat: raw={fc_out[tier_name]['all_days_vs_dhat_recovered']['panel_ets_raw']['wape_pct']}% "
            f"vs unc={fc_out[tier_name]['all_days_vs_dhat_recovered']['panel_ets_uncensored']['wape_pct']}%",
            flush=True,
        )

        if tier_name in ('high_regular_100', 'mid_regular_100'):
            inv_inputs[tier_name] = {
                'keys': keys,
                'actual_35': actual_mat,
                'dhat_35': dhat_mat,
                'raw_pt': p_raw_hyb,
                'raw_hi': cqr_hi_raw,
                'unc_pt': p_unc_hyb,
                'unc_hi': cqr_hi_unc,
            }

    # Closed-loop FEFO inventory comparison (200 regular series): Raw Panel-ETS vs Uncensored Panel-ETS vs Base-Stock
    # Uses IDENTICAL regimes, common random numbers (late_flags), and aggregation formulas as V13 Bảng 3.8/3.9.
    inv_out = {}
    regimes = [
        ('fresh_7d_R2_L1', 7, 1, 2, 0.12, 2, 18000.0, 25200.0),
        ('chilled_14d_R3_L5', 14, 5, 3, 0.12, 3, 18000.0, 24500.0),
        ('chilled_14d_severe_delay_L5_p35', 14, 5, 3, 0.35, 4, 18000.0, 24500.0),
    ]
    for tier_name in ('high_regular_100', 'mid_regular_100'):
        inp = inv_inputs[tier_name]
        keys = inp['keys']
        n_series = len(keys)
        hist_obs_62 = [series_map[k]['y'][:62] for k in keys]
        hist_dhat_62 = [
            uncensor_stockout_series(series_map[k]['y'], all_dates, series_map[k]['oos'], open_hours=16.0)[:62]
            for k in keys
        ]
        inv_out[tier_name] = {}
        for rname, shelf, lead, rev, p_late, late_ex, u_cost, u_price in regimes:
            rng = np.random.default_rng(20260 + shelf * 100 + int(p_late * 100))
            common_late_flags = rng.random((n_series, 35)) < p_late
            inv_out[tier_name][rname] = {}
            for eval_target, eval_mat, h_list in (
                ('observed_y', inp['actual_35'], hist_obs_62),
                ('uncensored_dhat', inp['dhat_35'], hist_dhat_62),
            ):
                res_by_pol = {}
                prof_by_pol = {}
                for pname, pol_code, pt_mat, hi_mat in (
                    ('base_stock_q85_nocap', 'base_stock_q85_nocap', inp['raw_pt'], inp['raw_hi']),
                    ('base_stock_qstar_fefo', 'base_stock_qstar_fefo', inp['raw_pt'], inp['raw_hi']),
                    ('panel_ets_raw_fefo_block', 'panel_ets_cqr_fefo_block_var', inp['raw_pt'], inp['raw_hi']),
                    ('panel_ets_unc_fefo_block', 'panel_ets_cqr_fefo_block_var', inp['unc_pt'], inp['unc_hi']),
                ):
                    profits = []
                    sold_sum = req_sum = lost_sum = exp_sum = 0.0
                    so_days_sum = 0
                    cap_binds = []
                    for s_idx in range(n_series):
                        sim = v13._simulate_single_series_inventory(
                            h_list[s_idx],
                            eval_mat[:, s_idx],
                            pt_mat[:, s_idx],
                            hi_mat[:, s_idx],
                            policy=pol_code,
                            shelf_life_days=shelf,
                            lead_days=lead,
                            review_days=rev,
                            p_late=p_late,
                            late_extra=late_ex,
                            late_flags_35=common_late_flags[s_idx],
                            unit_cost=u_cost,
                            unit_price=u_price,
                        )
                        profits.append(sim['profit_m'])
                        sold_sum += sim['sold']
                        req_sum += sim['req']
                        lost_sum += sim['lost']
                        exp_sum += sim['expired']
                        so_days_sum += sim['stockout_days']
                        cap_binds.append(sim['cap_bind_rate'])
                    prof_arr = np.asarray(profits, dtype=float)
                    prof_by_pol[pname] = prof_arr
                    res_by_pol[pname] = {
                        'fill_rate_pct': round(sold_sum / max(1.0, req_sum) * 100.0, 2),
                        'stockout_day_pct': round(so_days_sum / (n_series * 35.0) * 100.0, 2),
                        'waste_rate_pct': round(exp_sum / max(1.0, req_sum) * 100.0, 3),
                        'cap_bind_pct': round(float(np.mean(cap_binds)), 1),
                        'mean_profit_m': round(float(np.mean(prof_arr)), 2),
                        'cvar10_m': round(float(v13._cvar10(prof_arr)), 2),
                    }
                # Paired stats: unc vs raw, and unc vs base_stock
                for ref_name in ('panel_ets_raw_fefo_block', 'base_stock_qstar_fefo'):
                    diff = prof_by_pol['panel_ets_unc_fefo_block'] - prof_by_pol[ref_name]
                    nz = diff[np.abs(diff) > 1e-12]
                    _, pv = wilcoxon(nz) if len(nz) > 0 else (0.0, 1.0)
                    res_by_pol['panel_ets_unc_fefo_block'][f'vs_{ref_name}'] = {
                        'mean_diff_m': round(float(np.mean(diff)), 2),
                        'cohens_dz': v13._cohens_dz(diff),
                        'win_series': int(np.sum(diff > 0)),
                        'wilcoxon_p': round(float(pv), 6),
                    }
                inv_out[tier_name][rname][eval_target] = res_by_pol
            o_raw = inv_out[tier_name][rname]['observed_y']['panel_ets_raw_fefo_block']
            o_unc = inv_out[tier_name][rname]['observed_y']['panel_ets_unc_fefo_block']
            d_bs = inv_out[tier_name][rname]['uncensored_dhat']['base_stock_qstar_fefo']
            d_raw = inv_out[tier_name][rname]['uncensored_dhat']['panel_ets_raw_fefo_block']
            d_unc = inv_out[tier_name][rname]['uncensored_dhat']['panel_ets_unc_fefo_block']
            print(
                f"  [FEFO {tier_name} {rname}] on y: raw fill={o_raw['fill_rate_pct']}% waste={o_raw['waste_rate_pct']}% prof={o_raw['mean_profit_m']} "
                f"vs unc fill={o_unc['fill_rate_pct']}% waste={o_unc['waste_rate_pct']}% prof={o_unc['mean_profit_m']} | "
                f"on D_hat: BS={d_bs['fill_rate_pct']}%({d_bs['mean_profit_m']}) raw={d_raw['fill_rate_pct']}%({d_raw['mean_profit_m']}) "
                f"unc={d_unc['fill_rate_pct']}%({d_unc['mean_profit_m']}, waste={d_unc['waste_rate_pct']}%)",
                flush=True,
            )

    return {'forecast_comparison': fc_out, 'closed_loop_fefo_comparison': inv_out}


def main() -> None:
    t0 = time.perf_counter()
    p1 = run_part_1_exact_pg_receipt_reconciliation()
    p2 = run_part_2_normalization_audit()
    p3 = run_part_3_uncensored_panel_ets_comparison()
    report = {
        'experiment': 'V15 P0 Forensic Fixes: Exact PG Receipt Audit, FreshRetailNet Normalization Audit, and Uncensored Panel-ETS Closed-Loop Verification',
        'generated_at': datetime.now(timezone.utc).isoformat(),
        'runtime_seconds': round(time.perf_counter() - t0, 2),
        'part_1_exact_pg_receipt_reconciliation': p1,
        'part_2_freshretailnet_normalization_audit': p2,
        'part_3_uncensored_panel_ets_vs_raw': p3,
    }
    out_path = ROOT / 'docs' / 'EXPERIMENT-P0-FIXES-V15.json'
    out_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding='utf-8')
    print(f'\nWrote {out_path} in {report["runtime_seconds"]}s', flush=True)


if __name__ == '__main__':
    main()
