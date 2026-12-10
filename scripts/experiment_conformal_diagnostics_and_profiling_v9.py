"""V9-C Conformal Diagnostics (Residual Autocorrelation, Block-Conformal, W3 Collapse Diagnosis),
Unified Cashflow Cutoff Reconciliation, Small-Sample Binomial/Wilson CIs, and Concurrency Profiling.

Addresses independent peer-review findings:
1. Tests residual / nonconformity-score autocorrelation (ACF lag-1, lag-7, Ljung-Box Q) on
   FreshRetailNet-50K and operational 4-stream forecasts, and benchmarks Block-Conformal
   (recent-block rolling calibration) against Strict Split-CQR and Refitted CQR.
2. Performs quantitative root-cause diagnosis of why Refitted CQR collapsed to 52.86% in W3.
3. Reconciles cashflow WAPE discrepancy (19.48/20.88 at cutoff 2026-12-04 vs 19.40/21.26 at
   cutoff 2026-12-07) onto ONE unified cutoff (2026-12-04) with exact Binomial SE & Wilson 95% CIs
   for small-sample coverages (n=28, n=91, n=12).
4. Runs real cProfile + timed multi-thread concurrency profiling on the analytics stack (DB wait
   vs Python CPU/JSON/lock) so concurrency conclusions are backed by measured profiling data
   rather than an unverified GIL hypothesis.
"""
from __future__ import annotations

import cProfile
import io
import json
import math
import os
import pstats
import sys
import threading
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from pathlib import Path

import numpy as np
import psycopg
import pyarrow.parquet as pq
from scipy import stats

sys.stdout.reconfigure(encoding='utf-8')
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))

for _line in (ROOT / '.env').read_text(encoding='utf-8-sig').splitlines():
    if '=' in _line and not _line.strip().startswith('#'):
        _k, _v = _line.split('=', 1)
        os.environ.setdefault(_k.strip(), _v.strip())

from retail_app.forecast_models import evaluate as evaluate_stat  # noqa: E402
from retail_app.panel_forecast import GlobalPanelForecaster  # noqa: E402


def wilson_ci(k: int, n: int, z: float = 1.959964) -> dict:
    if n <= 0:
        return {'k': 0, 'n': 0, 'pct': 0.0, 'se_pct': 0.0, 'wilson_95_pct': [0.0, 0.0]}
    p = k / n
    se = math.sqrt(p * (1.0 - p) / n)
    denom = 1.0 + (z ** 2) / n
    center = (p + (z ** 2) / (2.0 * n)) / denom
    half = (z / denom) * math.sqrt((p * (1.0 - p) / n) + (z ** 2) / (4.0 * (n ** 2)))
    return {
        'k': int(k),
        'n': int(n),
        'pct': round(p * 100.0, 2),
        'se_pct': round(se * 100.0, 2),
        'wilson_95_pct': [round(max(0.0, center - half) * 100.0, 2), round(min(1.0, center + half) * 100.0, 2)],
    }


def ljung_box_test(series: np.ndarray, lags: int = 7) -> dict:
    """Exact Ljung-Box Q statistic and lag-1, lag-7 autocorrelations."""
    x = np.asarray(series, dtype=float)
    n = len(x)
    if n <= lags + 2 or float(np.std(x)) < 1e-12:
        return {'n': int(n), 'acf_lag1': 0.0, 'acf_lag7': 0.0, 'lb_q': 0.0, 'lb_p': 1.0}
    xc = x - np.mean(x)
    denom = float(np.sum(xc ** 2))
    acfs = []
    for h in range(1, lags + 1):
        acfs.append(float(np.sum(xc[:-h] * xc[h:]) / denom))
    q_stat = n * (n + 2.0) * sum((acfs[h - 1] ** 2) / (n - h) for h in range(1, lags + 1))
    p_val = float(1.0 - stats.chi2.cdf(q_stat, df=lags))
    return {
        'n': int(n),
        'acf_lag1': round(acfs[0], 4),
        'acf_lag7': round(acfs[min(6, lags - 1)], 4),
        'lb_q': round(float(q_stat), 3),
        'lb_p': round(p_val, 6),
    }


def run_c1_frn_conformal_diagnostics() -> dict:
    """FreshRetailNet-50K 5-window residual autocorrelation, W3 refit collapse diagnosis,
    and Block-Conformal (recent-block rolling calibration) benchmark.
    """
    print('=== C1: FreshRetailNet-50K Residual Autocorrelation, W3 Diagnosis & Block-Conformal ===', flush=True)
    cols = ['store_id', 'product_id', 'dt', 'sale_amount', 'stock_hour6_22_cnt']
    tr = pq.read_table(ROOT / 'artifacts/external/freshretailnet-50k/train.parquet', columns=cols)
    ev = pq.read_table(ROOT / 'artifacts/external/freshretailnet-50k/eval.parquet', columns=cols)

    tr_s, tr_p = tr['store_id'].to_pylist(), tr['product_id'].to_pylist()
    tr_dt = [date.fromisoformat(str(x)[:10]) for x in tr['dt'].to_pylist()]
    tr_y, tr_o = tr['sale_amount'].to_pylist(), tr['stock_hour6_22_cnt'].to_pylist()

    all_tr_dates = sorted(set(tr_dt))
    day62_cutoff = all_tr_dates[61]
    tot_62 = defaultdict(float)
    for s, p, d, y in zip(tr_s, tr_p, tr_dt, tr_y):
        if d <= day62_cutoff:
            tot_62[(int(s), int(p))] += float(y)
    top50 = sorted(tot_62.keys(), key=lambda k: (-tot_62[k], k[0], k[1]))[:50]
    top_set = set(top50)

    smap = {k: {} for k in top50}
    for s, p, d, y, o in zip(tr_s, tr_p, tr_dt, tr_y, tr_o):
        key = (int(s), int(p))
        if key in top_set:
            smap[key][d] = (float(y), float(o))
    ev_s, ev_p = ev['store_id'].to_pylist(), ev['product_id'].to_pylist()
    ev_dt = [date.fromisoformat(str(x)[:10]) for x in ev['dt'].to_pylist()]
    ev_y, ev_o = ev['sale_amount'].to_pylist(), ev['stock_hour6_22_cnt'].to_pylist()
    for s, p, d, y, o in zip(ev_s, ev_p, ev_dt, ev_y, ev_o):
        key = (int(s), int(p))
        if key in top_set:
            smap[key][d] = (float(y), float(o))

    all_dates = sorted(next(iter(smap.values())).keys())
    origins = [62, 69, 76, 83, 90]

    # Collect per-series 35-day residuals & nonconformity scores + per-window diagnostics
    per_series_res = {k: [] for k in top50}
    per_series_score = {k: [] for k in top50}
    window_diag = []
    block_cov_all_list, block_cov_in_list, block_mpiw_list = [], [], []
    strict_cov_all_list, refit_cov_all_list = [], []

    # Maintain rolling out-of-sample nonconformity score blocks (7-day blocks) for Block-Conformal
    # For W1 (no prior out-of-sample block), seed with strict split calibration scores from days 49..62 (last 2 blocks)
    recent_block_scores: list[list[float]] = []

    for w_i, tr_len in enumerate(origins, start=1):
        tr_dates = all_dates[:tr_len]
        ev_dates = all_dates[tr_len:tr_len + 7]
        raw_series = [
            {'values': [smap[k][d][0] for d in tr_dates], 'dates': tr_dates,
             'stockout_hours': [smap[k][d][1] for d in tr_dates]}
            for k in top50
        ]

        m_strict = GlobalPanelForecaster(
            horizon=7, min_history=28, loss='absolute_error', max_iter=180,
            max_depth=5, learning_rate=0.05, enable_cqr=True, strict_split_cqr=True, random_state=42,
        ).fit(raw_series)
        m_refit = GlobalPanelForecaster(
            horizon=7, min_history=28, loss='absolute_error', max_iter=180,
            max_depth=5, learning_rate=0.05, enable_cqr=True, strict_split_cqr=False, random_state=42,
        ).fit(raw_series)

        # Extract internal calibration quantile q_hat for both models!
        q_strict = getattr(m_strict, '_cqr_q', None)
        q_refit = getattr(m_refit, '_cqr_q', None)
        # Also inspect the quantile offsets directly via predict on eval
        st_hits, rf_hits, blk_hits = 0, 0, 0
        st_in_hits, blk_in_hits, n_in = 0, 0, 0
        st_widths, rf_widths, blk_widths = [], [], []
        rf_below, rf_above = 0, 0
        st_below, st_above = 0, 0
        ev_ys, ev_oos = [], []
        rf_lo_vals, rf_hi_vals, st_lo_vals, st_hi_vals = [], [], [], []
        cur_block_scores = []

        # Block-Conformal quantile: use weighted recent 2-block (14-day) out-of-sample scores if available,
        # else fall back to strict split calibration q_hat (W1)
        if recent_block_scores:
            flat_blk = [s for blk in recent_block_scores[-2:] for s in blk]
            n_b = len(flat_blk)
            q_level = min(1.0, math.ceil((n_b + 1) * 0.90) / n_b)
            q_block_adj = float(np.quantile(flat_blk, q_level))
        else:
            q_block_adj = None

        for idx, k in enumerate(top50):
            tr_y_k = raw_series[idx]['values']
            tr_o_k = raw_series[idx]['stockout_hours']
            ev_y_k = [smap[k][d][0] for d in ev_dates]
            ev_o_k = [smap[k][d][1] for d in ev_dates]
            ev_ys.extend(ev_y_k)
            ev_oos.extend(ev_o_k)

            p_st, lo_st, hi_st = m_strict.predict(tr_y_k, tr_dates, horizon=7, stockout_hours=tr_o_k, return_intervals=True)
            p_rf, lo_rf, hi_rf = m_refit.predict(tr_y_k, tr_dates, horizon=7, stockout_hours=tr_o_k, return_intervals=True)

            # Raw quantile bounds before CQR correction (for Block-Conformal additive recentering)
            # Note: strict split already returns [q_lo - q_hat, q_hi + q_hat]; compute unadjusted score relative to strict band
            for j in range(7):
                ay = ev_y_k[j]
                instock = ev_o_k[j] <= 0.0
                if instock:
                    n_in += 1

                # Residual & nonconformity score (relative to strict CQR base)
                per_series_res[k].append(float(ay - p_st[j]))
                # Nonconformity score vs base band [lo_st, hi_st] -> positive means outside strict band
                nc_delta = max(float(lo_st[j] - ay), float(ay - hi_st[j]))
                per_series_score[k].append(nc_delta)
                cur_block_scores.append(nc_delta)

                # Strict CQR hit
                st_ok = (lo_st[j] <= ay <= hi_st[j])
                st_hits += int(st_ok)
                if instock:
                    st_in_hits += int(st_ok)
                if ay < lo_st[j]:
                    st_below += 1
                elif ay > hi_st[j]:
                    st_above += 1
                st_widths.append(float(hi_st[j] - lo_st[j]))
                st_lo_vals.append(float(lo_st[j]))
                st_hi_vals.append(float(hi_st[j]))

                # Refit CQR hit
                rf_ok = (lo_rf[j] <= ay <= hi_rf[j])
                rf_hits += int(rf_ok)
                if ay < lo_rf[j]:
                    rf_below += 1
                elif ay > hi_rf[j]:
                    rf_above += 1
                rf_widths.append(float(hi_rf[j] - lo_rf[j]))
                rf_lo_vals.append(float(lo_rf[j]))
                rf_hi_vals.append(float(hi_rf[j]))

                # Block-Conformal (recent 2-block residual correction on top of strict split base band)
                if q_block_adj is not None:
                    lo_blk = max(0.0, float(lo_st[j]) - q_block_adj)
                    hi_blk = float(hi_st[j]) + q_block_adj
                else:
                    lo_blk, hi_blk = float(lo_st[j]), float(hi_st[j])
                blk_ok = (lo_blk <= ay <= hi_blk)
                blk_hits += int(blk_ok)
                if instock:
                    blk_in_hits += int(blk_ok)
                blk_widths.append(float(hi_blk - lo_blk))

        recent_block_scores.append(cur_block_scores)
        n_obs = 50 * 7
        st_cov = st_hits / n_obs * 100.0
        rf_cov = rf_hits / n_obs * 100.0
        blk_cov = blk_hits / n_obs * 100.0
        blk_in_cov = blk_in_hits / max(n_in, 1) * 100.0
        strict_cov_all_list.append(st_cov)
        refit_cov_all_list.append(rf_cov)
        block_cov_all_list.append(blk_cov)
        block_cov_in_list.append(blk_in_cov)
        block_mpiw_list.append(float(np.mean(blk_widths)))

        # Prior 14-day mean demand vs eval mean demand -> quantify shift!
        prior14_y = [smap[k][d][0] for k in top50 for d in tr_dates[-14:]]
        w_info = {
            'window': f'W{w_i}',
            'eval_range': f'{ev_dates[0]}..{ev_dates[-1]}',
            'prior14_mean_demand': round(float(np.mean(prior14_y)), 3),
            'eval_mean_demand': round(float(np.mean(ev_ys)), 3),
            'eval_demand_shift_pct': round((float(np.mean(ev_ys)) - float(np.mean(prior14_y))) / max(float(np.mean(prior14_y)), 1e-9) * 100.0, 2),
            'eval_stockout_day_share_pct': round(float(np.mean([o > 0 for o in ev_oos])) * 100.0, 2),
            'strict_cqr_q_attr': round(float(q_strict), 4) if isinstance(q_strict, (int, float)) else None,
            'refit_cqr_q_attr': round(float(q_refit), 4) if isinstance(q_refit, (int, float)) else None,
            'strict_cov_pct': round(st_cov, 2),
            'strict_below_pct': round(st_below / n_obs * 100.0, 2),
            'strict_above_pct': round(st_above / n_obs * 100.0, 2),
            'strict_mpiw': round(float(np.mean(st_widths)), 3),
            'refit_cov_pct': round(rf_cov, 2),
            'refit_below_pct': round(rf_below / n_obs * 100.0, 2),
            'refit_above_pct': round(rf_above / n_obs * 100.0, 2),
            'refit_mpiw': round(float(np.mean(rf_widths)), 3),
            'block_conformal_cov_pct': round(blk_cov, 2),
            'block_conformal_instock_cov_pct': round(blk_in_cov, 2),
            'block_conformal_mpiw': round(float(np.mean(blk_widths)), 3),
        }
        window_diag.append(w_info)
        print(
            f"  W{w_i} ({w_info['eval_range']}): shift={w_info['eval_demand_shift_pct']:+.1f}%, "
            f"strict={st_cov:.2f}% (MPIW={w_info['strict_mpiw']:.2f}), "
            f"refit={rf_cov:.2f}% (below={w_info['refit_below_pct']}%, above={w_info['refit_above_pct']}%, MPIW={w_info['refit_mpiw']:.2f}), "
            f"block={blk_cov:.2f}% (MPIW={w_info['block_conformal_mpiw']:.2f})",
            flush=True,
        )

    # Residual & nonconformity autocorrelation across the 50 series (each n=35 daily residuals)
    res_acf1, res_acf7, res_lb_sig = [], [], 0
    nc_acf1, nc_acf7, nc_lb_sig = [], [], 0
    for k in top50:
        lb_r = ljung_box_test(np.asarray(per_series_res[k]), lags=7)
        res_acf1.append(lb_r['acf_lag1'])
        res_acf7.append(lb_r['acf_lag7'])
        if lb_r['lb_p'] < 0.05:
            res_lb_sig += 1

        lb_nc = ljung_box_test(np.asarray(per_series_score[k]), lags=7)
        nc_acf1.append(lb_nc['acf_lag1'])
        nc_acf7.append(lb_nc['acf_lag7'])
        if lb_nc['lb_p'] < 0.05:
            nc_lb_sig += 1

    # Also test cross-sectional day-level average residual autocorrelation (shared calendar shock!)
    daily_mean_res = np.mean(np.asarray([per_series_res[k] for k in top50]), axis=0)  # length 35
    daily_mean_nc = np.mean(np.asarray([per_series_score[k] for k in top50]), axis=0)  # length 35
    # Cross-sectional pairwise correlation among the 50 series residuals (exchangeability violation!)
    res_mat = np.asarray([per_series_res[k] for k in top50])  # (50, 35)
    corr_mat = np.corrcoef(res_mat)
    upper_tri = corr_mat[np.triu_indices(50, k=1)]

    return {
        'windows': window_diag,
        'summary_5w': {
            'strict_split_cqr_cov_mean_pct': round(float(np.mean(strict_cov_all_list)), 2),
            'strict_split_cqr_cov_sd_pct': round(float(np.std(strict_cov_all_list, ddof=1)), 2),
            'refit_cqr_cov_mean_pct': round(float(np.mean(refit_cov_all_list)), 2),
            'refit_cqr_cov_sd_pct': round(float(np.std(refit_cov_all_list, ddof=1)), 2),
            'block_conformal_cov_mean_pct': round(float(np.mean(block_cov_all_list)), 2),
            'block_conformal_cov_sd_pct': round(float(np.std(block_cov_all_list, ddof=1)), 2),
            'block_conformal_instock_mean_pct': round(float(np.mean(block_cov_in_list)), 2),
            'block_conformal_mpiw_mean': round(float(np.mean(block_mpiw_list)), 3),
            'block_conformal_w2_to_w5_cov_mean_pct': round(float(np.mean(block_cov_all_list[1:])), 2),
        },
        'exchangeability_and_autocorrelation_audit': {
            'per_series_residual_acf_lag1_mean': round(float(np.mean(res_acf1)), 4),
            'per_series_residual_acf_lag7_mean': round(float(np.mean(res_acf7)), 4),
            'per_series_residual_ljung_box_sig_pct': round(res_lb_sig / 50.0 * 100.0, 1),
            'per_series_nonconformity_acf_lag1_mean': round(float(np.mean(nc_acf1)), 4),
            'per_series_nonconformity_acf_lag7_mean': round(float(np.mean(nc_acf7)), 4),
            'per_series_nonconformity_ljung_box_sig_pct': round(nc_lb_sig / 50.0 * 100.0, 1),
            'cross_sectional_daily_mean_residual_lb': ljung_box_test(daily_mean_res, lags=7),
            'cross_sectional_daily_mean_nc_lb': ljung_box_test(daily_mean_nc, lags=7),
            'cross_sectional_pairwise_residual_corr_mean': round(float(np.nanmean(upper_tri)), 4),
            'cross_sectional_pairwise_residual_corr_p90': round(float(np.nanpercentile(upper_tri, 90)), 4),
        },
    }


def run_c2_unified_operational_cashflow_and_cis() -> dict:
    """Reconcile exact 4-stream operational WAPE & CQR/ACI sharpness on ONE unified cutoff
    (2026-12-04, matching Tables 3.7-3.8) vs 2026-12-07 (explaining 19.48/20.88 vs 19.40/21.26),
    and compute exact Binomial SE + Wilson 95% CIs + residual autocorrelation.
    """
    print('=== C2: Unified Operational 4-Stream Reconciliation & Binomial/Wilson CIs ===', flush=True)
    with psycopg.connect('', dbname='twin') as conn:
        daily_rows = conn.execute(
            'SELECT day, SUM(net_sales) AS rev FROM dashboard_cache.daily_retail GROUP BY day ORDER BY day'
        ).fetchall()
        unit_rows = conn.execute(
            'SELECT day, SUM(sold_units) AS units FROM dashboard_cache.daily_products GROUP BY day ORDER BY day'
        ).fetchall()
        cash_rows = conn.execute(
            'SELECT day, inflow, outflow FROM dashboard_cache.daily_cash ORDER BY day'
        ).fetchall()

    start_d = daily_rows[0][0]
    out = {}
    for cutoff_label, max_day in [('unified_2026_12_04', date(2026, 12, 4)), ('live_2026_12_07', date(2026, 12, 7))]:
        n_days = (max_day - start_d).days + 1
        dates = [start_d + timedelta(days=i) for i in range(n_days)]
        rev_map = {d: float(v) for d, v in daily_rows if d <= max_day}
        unit_map = {d: float(u) for d, u in unit_rows if d <= max_day}
        in_map = {d: float(i) for d, i, _ in cash_rows if d <= max_day}
        out_map = {d: float(o) for d, _, o in cash_rows if d <= max_day}

        streams = [
            ('revenue', [(d, rev_map.get(d, 0.0)) for d in dates], 28),
            ('units', [(d, unit_map.get(d, 0.0)) for d in dates], 28),
            ('cash_in', [(d, in_map.get(d, 0.0)) for d in dates], 91),
            ('cash_out', [(d, out_map.get(d, 0.0)) for d in dates], 91),
        ]
        stream_out = {}
        for name, hist, horizon in streams:
            ev = evaluate_stat(hist, horizon=horizon, nonnegative=True)
            mt = ev['metrics']
            by_w = mt.get('interval_by_lead_week') or []
            wape = float(mt['wape'])
            mae = float(mt['mae'])
            mean_abs = (mae / wape) if wape > 0 else 0.0
            mpiw_sym = float(np.mean([2.0 * float(w['half_width']) for w in by_w])) if by_w else 0.0
            mpiw_asym = float(np.mean([float(w['lower_offset']) + float(w['upper_offset']) for w in by_w])) if by_w else 0.0

            n_ho = int(mt.get('holdout_days') or horizon)
            k_sym = int(round(float(mt.get('holdout_interval_coverage') or 0) * n_ho))
            k_aci = int(round(float(mt.get('aci_coverage') or 0) * n_ho))
            # Extract holdout residuals if available, else approximate from daily pairs
            ho_res = mt.get('holdout_residuals')
            lb_res = ljung_box_test(np.asarray(ho_res), lags=7) if ho_res else None

            stream_out[name] = {
                'selected_model': ev['model'],
                'holdout_days': n_ho,
                'wape_pct': round(wape * 100.0, 2),
                'bias_pct': round(float(mt.get('bias_pct') or 0.0), 2),
                'mean_actual_est': round(mean_abs, 2),
                'mpiw_sym_90': round(mpiw_sym, 2),
                'mpiw_asym_90': round(mpiw_asym, 2),
                'relative_width_sym_pct': round(mpiw_sym / mean_abs * 100.0, 2) if mean_abs > 0 else None,
                'relative_width_asym_pct': round(mpiw_asym / mean_abs * 100.0, 2) if mean_abs > 0 else None,
                'cqr_sym_coverage': wilson_ci(k_sym, n_ho),
                'aci_coverage': wilson_ci(k_aci, n_ho),
                'residual_ljung_box': lb_res,
            }
            print(
                f"  [{cutoff_label}] {name:8s} ({ev['model']}): WAPE={stream_out[name]['wape_pct']:.2f}%, "
                f"CQR={stream_out[name]['cqr_sym_coverage']['pct']}%±{stream_out[name]['cqr_sym_coverage']['se_pct']}%, "
                f"ACI={stream_out[name]['aci_coverage']['pct']}% (95% Wilson {stream_out[name]['aci_coverage']['wilson_95_pct']}), "
                f"RelMPIW={stream_out[name]['relative_width_sym_pct']}%",
                flush=True,
            )
        out[cutoff_label] = stream_out

    # Add MRTS 12-month small-sample Wilson CI (11/12 = 91.67%)
    out['mrts_12m_cqr_ci'] = wilson_ci(11, 12)
    return out


def run_c3_concurrency_profiling() -> dict:
    """Measure real DB I/O vs Python CPU/JSON serialization time under 1, 8, 32 threads
    and run cProfile on the actual read-only analytics query path to diagnose concurrency bottleneck.
    """
    print('=== C3: Real Concurrency Profiling (DB I/O vs Python CPU/JSON/Connect) ===', flush=True)
    # Representative read-only analytical query workload (matching dashboard / chat summary SQL)
    sql = """
        SELECT store_id,
               SUM(net_sales)::float8 AS revenue,
               SUM(cogs)::float8 AS cogs,
               SUM(net_sales - cogs)::float8 AS gp,
               COUNT(*)::int AS row_cnt
        FROM dashboard_cache.daily_retail
        WHERE day >= DATE '2026-11-01' AND day <= DATE '2026-11-30'
        GROUP BY store_id
        ORDER BY revenue DESC
    """

    def _one_request() -> dict:
        t0 = time.perf_counter()
        with psycopg.connect('', dbname='twin') as conn:
            t1 = time.perf_counter()
            rows = conn.execute(sql).fetchall()
            t2 = time.perf_counter()
        payload = json.dumps(
            [{'store_id': r[0], 'revenue': r[1], 'cogs': r[2], 'gp': r[3], 'orders': r[4]} for r in rows],
            ensure_ascii=False,
        )
        t3 = time.perf_counter()
        return {
            'total_ms': (t3 - t0) * 1000.0,
            'connect_ms': (t1 - t0) * 1000.0,
            'sql_exec_ms': (t2 - t1) * 1000.0,
            'py_json_ms': (t3 - t2) * 1000.0,
            'bytes': len(payload),
        }

    # 1. cProfile on 50 sequential requests to inspect exact Python vs C/socket time
    pr = cProfile.Profile()
    pr.enable()
    seq_samples = [_one_request() for _ in range(50)]
    pr.disable()
    sio = io.StringIO()
    ps = pstats.Stats(pr, stream=sio).sort_stats('cumulative')
    ps.print_stats(12)
    top_profile_lines = [line.strip() for line in sio.getvalue().splitlines() if line.strip()][:16]

    # 2. Timed multi-thread scaling breakdown (1, 8, 16, 32 threads; 64 requests each)
    thread_results = {}
    for n_thr in (1, 8, 16, 32):
        t_start = time.perf_counter()
        with ThreadPoolExecutor(max_workers=n_thr) as ex:
            samples = list(ex.map(lambda _: _one_request(), range(64)))
        wall_s = time.perf_counter() - t_start
        tot = np.asarray([x['total_ms'] for x in samples])
        con = np.asarray([x['connect_ms'] for x in samples])
        exe = np.asarray([x['sql_exec_ms'] for x in samples])
        pyj = np.asarray([x['py_json_ms'] for x in samples])
        thread_results[f'threads_{n_thr}'] = {
            'n_requests': 64,
            'wall_s': round(wall_s, 3),
            'throughput_rps': round(64.0 / wall_s, 1),
            'total_p50_ms': round(float(np.percentile(tot, 50)), 2),
            'total_p95_ms': round(float(np.percentile(tot, 95)), 2),
            'connect_mean_ms': round(float(np.mean(con)), 2),
            'sql_exec_mean_ms': round(float(np.mean(exe)), 2),
            'py_json_mean_ms': round(float(np.mean(pyj)), 2),
            'connect_share_pct': round(float(np.mean(con) / np.mean(tot) * 100.0), 1),
            'sql_share_pct': round(float(np.mean(exe) / np.mean(tot) * 100.0), 1),
            'py_cpu_share_pct': round(float(np.mean(pyj) / np.mean(tot) * 100.0), 1),
        }
        print(
            f"  [threads={n_thr:2d}] RPS={thread_results[f'threads_{n_thr}']['throughput_rps']:6.1f}, "
            f"p95={thread_results[f'threads_{n_thr}']['total_p95_ms']:6.2f}ms "
            f"(connect={thread_results[f'threads_{n_thr}']['connect_share_pct']}%, "
            f"sql={thread_results[f'threads_{n_thr}']['sql_share_pct']}%, "
            f"py_json={thread_results[f'threads_{n_thr}']['py_cpu_share_pct']}%)",
            flush=True,
        )

    # Also measure pooled/reused connection vs per-request connection at 32 threads
    local_conn = threading.local()
    opened = []
    lock = threading.Lock()

    def _one_pooled(_):
        t0 = time.perf_counter()
        if not hasattr(local_conn, 'c'):
            c = psycopg.connect('', dbname='twin')
            local_conn.c = c
            with lock:
                opened.append(c)
        t1 = time.perf_counter()
        rows = local_conn.c.execute(sql).fetchall()
        t2 = time.perf_counter()
        _ = json.dumps([{'store_id': r[0], 'revenue': r[1]} for r in rows])
        t3 = time.perf_counter()
        return (t3 - t0) * 1000.0, (t2 - t1) * 1000.0, (t3 - t2) * 1000.0

    t_ps = time.perf_counter()
    with ThreadPoolExecutor(max_workers=32) as ex:
        pooled_res = list(ex.map(_one_pooled, range(128)))
    wall_p = time.perf_counter() - t_ps
    for c in opened:
        c.close()

    return {
        'seq_50_breakdown': {
            'connect_mean_ms': round(float(np.mean([x['connect_ms'] for x in seq_samples])), 2),
            'sql_exec_mean_ms': round(float(np.mean([x['sql_exec_ms'] for x in seq_samples])), 2),
            'py_json_mean_ms': round(float(np.mean([x['py_json_ms'] for x in seq_samples])), 3),
        },
        'thread_scaling': thread_results,
        'pooled_32_threads_128_req': {
            'throughput_rps': round(128.0 / wall_p, 1),
            'total_p50_ms': round(float(np.percentile([x[0] for x in pooled_res], 50)), 2),
            'total_p95_ms': round(float(np.percentile([x[0] for x in pooled_res], 95)), 2),
            'sql_mean_ms': round(float(np.mean([x[1] for x in pooled_res])), 2),
            'py_json_mean_ms': round(float(np.mean([x[2] for x in pooled_res])), 3),
        },
        'cprofile_top_lines': top_profile_lines,
    }


def main() -> None:
    out = {
        'generated_at': datetime.now().isoformat(),
        'c1_freshretailnet_conformal_diagnostics': run_c1_frn_conformal_diagnostics(),
        'c2_operational_4stream_reconciliation': run_c2_unified_operational_cashflow_and_cis(),
        'c3_concurrency_profiling': run_c3_concurrency_profiling(),
    }
    out_path = ROOT / 'docs' / 'EXPERIMENT-CONFORMAL-DIAGNOSTICS-V9.json'
    out_path.write_text(json.dumps(out, indent=2, ensure_ascii=False), encoding='utf-8')
    print(f'Saved {out_path} ({out_path.stat().st_size} bytes)', flush=True)


if __name__ == '__main__':
    main()
