"""Rigorous FreshRetailNet-50K scientific experiments (V6):
1. Controlled Stockout Re-Censoring Ground-Truth Recovery (S1: 1h, S2: 2h, S3: 4h, S4: 6h, S5: 4h peak)
   using actual hourly sales (`hours_sale`) on 100% in-stock days.
2. 5-Window Rolling-Origin Evaluation (5 x 7-day horizons = 1,750 obs) with strict causal ranking on days 1..62,
   comparing 7 models + Strict Split-Conformal CQR (no post-cal refit) vs Refitted CQR (coverage & MPIW).
3. Cross-Tier Demand Generalization (High-Volume Top 50, Mid-Volume 50, Intermittent Long-Tail 50).
"""

from __future__ import annotations

import json
import math
import sys
from collections import defaultdict
from datetime import date, datetime
from pathlib import Path

import numpy as np
import pyarrow.parquet as pq
from scipy.stats import wilcoxon

sys.stdout.reconfigure(encoding='utf-8')
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))

from retail_app.forecast_models import forecast as stat_forecast, score as score_metrics  # noqa: E402
from retail_app.panel_forecast import GlobalPanelForecaster, uncensor_stockout_series  # noqa: E402


def _m(actual: list[float] | np.ndarray, pred: list[float] | np.ndarray) -> dict[str, float]:
    a = np.asarray(actual, dtype=float)
    p = np.asarray(pred, dtype=float)
    diff = a - p
    mae = float(np.mean(np.abs(diff)))
    rmse = float(np.sqrt(np.mean(diff ** 2)))
    denom = float(np.sum(np.abs(a)))
    wape = (float(np.sum(np.abs(diff))) / denom * 100.0) if denom > 1e-9 else 0.0
    bias = (float(np.sum(diff)) / denom * 100.0) if denom > 1e-9 else 0.0
    return {
        'mae': round(mae, 4),
        'rmse': round(rmse, 4),
        'wape_pct': round(wape, 2),
        'bias_pct': round(bias, 2),
    }


def _holm_adjust(pvals: dict[str, float]) -> dict[str, float]:
    items = sorted(pvals.items(), key=lambda kv: kv[1])
    m = len(items)
    out = {}
    running_max = 0.0
    for rank, (k, p) in enumerate(items):
        adj = min(1.0, p * (m - rank))
        running_max = max(running_max, adj)
        out[k] = running_max
    return out


def load_freshretailnet_panel():
    cols = ['store_id', 'product_id', 'dt', 'sale_amount', 'hours_sale', 'stock_hour6_22_cnt']
    tr = pq.read_table(ROOT / 'artifacts/external/freshretailnet-50k/train.parquet', columns=cols)
    ev = pq.read_table(ROOT / 'artifacts/external/freshretailnet-50k/eval.parquet', columns=cols)

    # First pass: compute training totals (days 1..90 and days 1..62) across all 50,000 series without loading all hourly arrays
    tr_s = tr['store_id'].to_pylist()
    tr_p = tr['product_id'].to_pylist()
    tr_dt = [date.fromisoformat(str(x)[:10]) for x in tr['dt'].to_pylist()]
    tr_y = tr['sale_amount'].to_pylist()
    tr_oos = tr['stock_hour6_22_cnt'].to_pylist()

    all_tr_dates = sorted(set(tr_dt))
    day62_cutoff = all_tr_dates[61]  # 62nd training day (index 0..61)

    tot_90 = defaultdict(float)
    pos_days_90 = defaultdict(int)
    tot_62 = defaultdict(float)
    for s, p, d, y in zip(tr_s, tr_p, tr_dt, tr_y):
        key = (int(s), int(p))
        fy = float(y)
        tot_90[key] += fy
        if fy > 0.0:
            pos_days_90[key] += 1
        if d <= day62_cutoff:
            tot_62[key] += fy

    ranked_90 = sorted(tot_90.keys(), key=lambda k: (-tot_90[k], k[0], k[1]))
    ranked_62 = sorted(tot_62.keys(), key=lambda k: (-tot_62[k], k[0], k[1]))

    top50_90 = ranked_90[:50]
    top50_62 = ranked_62[:50]

    # Mid-volume 50 (around median of series with >= 60 positive days) & Intermittent Long-Tail 50 (15-45 positive days in 90d, total >= 15)
    regular_mid_pool = [k for k in ranked_90 if 45 <= pos_days_90[k] <= 85 and 90.0 <= tot_90[k] <= 360.0]
    mid50 = regular_mid_pool[len(regular_mid_pool) // 2 - 25: len(regular_mid_pool) // 2 + 25]

    intermittent_pool = [k for k in ranked_90 if 18 <= pos_days_90[k] <= 45 and 20.0 <= tot_90[k] <= 120.0]
    tail50 = intermittent_pool[len(intermittent_pool) // 2 - 25: len(intermittent_pool) // 2 + 25]

    needed_keys = set(top50_90) | set(top50_62) | set(mid50) | set(tail50)
    print(f'Selected subsets: top50_90={len(top50_90)}, top50_62={len(top50_62)} (overlap={len(set(top50_90)&set(top50_62))}), mid50={len(mid50)}, tail50={len(tail50)}, unique={len(needed_keys)}', flush=True)

    # Extract full 97-day series (including hours_sale for top50_90) for needed_keys only
    top90_set = set(top50_90)
    series_map = {k: {} for k in needed_keys}

    tr_hs_col = tr['hours_sale']
    for idx, (s, p, d, y, oos) in enumerate(zip(tr_s, tr_p, tr_dt, tr_y, tr_oos)):
        key = (int(s), int(p))
        if key in needed_keys:
            hs = tr_hs_col[idx].as_py() if key in top90_set else None
            series_map[key][d] = (float(y), float(oos), hs)

    ev_s = ev['store_id'].to_pylist()
    ev_p = ev['product_id'].to_pylist()
    ev_dt = [date.fromisoformat(str(x)[:10]) for x in ev['dt'].to_pylist()]
    ev_y = ev['sale_amount'].to_pylist()
    ev_oos = ev['stock_hour6_22_cnt'].to_pylist()
    ev_hs_col = ev['hours_sale']
    for idx, (s, p, d, y, oos) in enumerate(zip(ev_s, ev_p, ev_dt, ev_y, ev_oos)):
        key = (int(s), int(p))
        if key in needed_keys:
            hs = ev_hs_col[idx].as_py() if key in top90_set else None
            series_map[key][d] = (float(y), float(oos), hs)

    all_dates = sorted(next(iter(series_map.values())).keys())
    return {
        'all_dates': all_dates,
        'day62_cutoff': day62_cutoff,
        'top50_90': top50_90,
        'top50_62': top50_62,
        'mid50': mid50,
        'tail50': tail50,
        'series_map': series_map,
    }


def run_controlled_recensoring(panel_data: dict) -> dict:
    """Experiment 1: Controlled Stockout Censoring on 100% in-stock days with real hourly sales."""
    print('=== Running Experiment 1: Controlled Stockout Re-Censoring Ground-Truth Test ===', flush=True)
    dates = panel_data['all_dates']
    top50 = panel_data['top50_90']
    smap = panel_data['series_map']

    # Determine empirical peak 4-hour consecutive block within open hours 6..21 on clean in-stock days
    hourly_sum = np.zeros(24, dtype=float)
    for k in top50:
        for d in dates[:62]:  # strictly determined on early training window!
            y, oos, hs = smap[k][d]
            if oos <= 0.0 and hs is not None:
                hourly_sum += np.asarray(hs, dtype=float)
    best_h0 = max(range(6, 19), key=lambda h0: float(np.sum(hourly_sum[h0:h0 + 4])))
    peak_hours = list(range(best_h0, best_h0 + 4))
    open_total = float(np.sum(hourly_sum[6:22]))
    peak_share_pct = round(float(np.sum(hourly_sum[best_h0:best_h0 + 4])) / max(open_total, 1e-9) * 100.0, 2)
    print(f'Empirical peak 4-hour window (determined on days 1..62): {best_h0:02d}:00-{best_h0+4:02d}:00 ({peak_share_pct}% of open-hour volume)', flush=True)

    scenarios = {
        'S0_no_stockout_0h': {'hours_masked': [], 'oos_cnt': 0.0},
        'S1_tail_1h_21_22': {'hours_masked': [21], 'oos_cnt': 1.0},
        'S2_tail_2h_20_22': {'hours_masked': [20, 21], 'oos_cnt': 2.0},
        'S3_tail_4h_18_22': {'hours_masked': [18, 19, 20, 21], 'oos_cnt': 4.0},
        'S4_tail_6h_16_22': {'hours_masked': [16, 17, 18, 19, 20, 21], 'oos_cnt': 6.0},
        f'S5_peak_4h_{best_h0:02d}_{best_h0+4:02d}': {'hours_masked': peak_hours, 'oos_cnt': 4.0},
    }

    methods = ('observed_censored', 'linear_hour_scaling', 'same_weekday_median', 'proposed_causal_shrinkage')
    out_scenarios = {}

    for sc_name, cfg in scenarios.items():
        masked_idx = cfg['hours_masked']
        oos_h = float(cfg['oos_cnt'])

        true_full, true_lost = [], []
        rec_full = {m: [] for m in methods}
        rec_lost = {m: [] for m in methods}
        series_mae = {m: [] for m in methods}

        for k in top50:
            # Build strictly causal clean in-stock history tracker per series
            in_stock_by_wd = {w: [] for w in range(7)}
            in_stock_all = []
            s_err = {m: [] for m in methods}

            for t, d in enumerate(dates):
                y, real_oos, hs = smap[k][d]
                wd = d.weekday()
                # Evaluate strictly on genuine 100% in-stock days after 28-day causal burn-in
                if t >= 28 and real_oos <= 0.0 and y > 0.0 and hs is not None:
                    prior_hist = in_stock_by_wd[wd][-8:] or in_stock_all[-28:]
                    if prior_hist:
                        masked_loss = float(sum(hs[h] for h in masked_idx)) if masked_idx else 0.0
                        y_obs = max(0.0, float(y) - masked_loss)
                        prior = float(np.median(prior_hist))

                        if oos_h <= 0.0:
                            ests = {m: float(y) for m in methods}
                        else:
                            open_frac = max(0.25, 1.0 - min(oos_h, 16.0) / 16.0)
                            scaled = y_obs / open_frac
                            lam = min(0.85, oos_h / 16.0)
                            shrink = max(y_obs, (1.0 - lam) * scaled + lam * prior) if y_obs > 0.0 else max(y_obs, prior)
                            ests = {
                                'observed_censored': y_obs,
                                'linear_hour_scaling': max(y_obs, scaled),
                                'same_weekday_median': max(y_obs, prior),
                                'proposed_causal_shrinkage': shrink,
                            }

                        true_full.append(float(y))
                        true_lost.append(masked_loss)
                        for m in methods:
                            rec_full[m].append(ests[m])
                            rec_lost[m].append(ests[m] - y_obs)
                            s_err[m].append(abs(float(y) - ests[m]))

                # Update causal prior history ONLY using real unmasked historical status
                if real_oos <= 0.0:
                    in_stock_by_wd[wd].append(float(y))
                    in_stock_all.append(float(y))

            for m in methods:
                series_mae[m].append(float(np.mean(s_err[m])) if s_err[m] else 0.0)

        pvals_raw = {}
        if oos_h > 0.0:
            prop_arr = np.asarray(series_mae['proposed_causal_shrinkage'])
            for base_m in ('observed_censored', 'linear_hour_scaling', 'same_weekday_median'):
                diff = np.asarray(series_mae[base_m]) - prop_arr
                nz = diff[np.abs(diff) > 1e-12]
                _, pv = wilcoxon(nz) if len(nz) > 0 else (0.0, 1.0)
                pvals_raw[base_m] = float(pv)
            pvals_holm = _holm_adjust(pvals_raw)
        else:
            pvals_holm = {bm: 1.0 for bm in ('observed_censored', 'linear_hour_scaling', 'same_weekday_median')}

        out_scenarios[sc_name] = {
            'n_clean_days_evaluated': len(true_full),
            'oos_hours': oos_h,
            'mean_true_daily_demand': round(float(np.mean(true_full)), 3),
            'mean_true_hidden_lost_demand': round(float(np.mean(true_lost)), 3),
            'hidden_demand_share_pct': round(float(np.sum(true_lost)) / max(float(np.sum(true_full)), 1e-9) * 100.0, 2),
            'full_day_recovery_metrics': {m: _m(true_full, rec_full[m]) for m in methods},
            'hidden_portion_recovery_metrics': {m: _m(true_lost, rec_lost[m]) for m in methods} if oos_h > 0 else None,
            'wilcoxon_holm_p_proposed_vs_baselines': pvals_holm,
        }

    return {
        'protocol': 'Controlled hourly re-censoring on genuine 100% in-stock days (stock_hour6_22_cnt == 0, t >= 28) of Top 50 FreshRetailNet-50K series',
        'peak_4h_window_hours': f'{best_h0:02d}:00-{best_h0+4:02d}:00',
        'peak_4h_open_volume_share_pct': peak_share_pct,
        'scenarios': out_scenarios,
        'top50_90_unique_stores': len({s for s, _ in top50}),
        'top50_90_unique_products': len({p for _, p in top50}),
    }


def _eval_single_origin(keys: list, smap: dict, all_dates: list[date], train_len: int, horizon: int = 7) -> dict:
    tr_dates = all_dates[:train_len]
    ev_dates = all_dates[train_len:train_len + horizon]

    raw_series, unc_series, eval_truth, eval_instock = [], [], [], []
    for k in keys:
        tr_y = [smap[k][d][0] for d in tr_dates]
        tr_o = [smap[k][d][1] for d in tr_dates]
        tr_u = uncensor_stockout_series(tr_y, tr_dates, tr_o, open_hours=16.0)
        raw_series.append({'values': tr_y, 'dates': tr_dates, 'stockout_hours': tr_o})
        unc_series.append({'values': tr_u, 'dates': tr_dates, 'stockout_hours': tr_o})
        ev_y = [smap[k][d][0] for d in ev_dates]
        ev_o = [smap[k][d][1] for d in ev_dates]
        eval_truth.append(ev_y)
        eval_instock.append([o <= 0.0 for o in ev_o])

    # Fit Global Panel L1 (strict Split-CQR AND refitted CQR), Global Panel L2, Global Panel Uncensored
    panel_l1_strict = GlobalPanelForecaster(
        horizon=horizon, min_history=28, loss='absolute_error', max_iter=180, max_depth=5,
        learning_rate=0.05, enable_cqr=True, strict_split_cqr=True, random_state=42,
    ).fit(raw_series)
    panel_l1_refit = GlobalPanelForecaster(
        horizon=horizon, min_history=28, loss='absolute_error', max_iter=180, max_depth=5,
        learning_rate=0.05, enable_cqr=True, strict_split_cqr=False, random_state=42,
    ).fit(raw_series)
    panel_l2 = GlobalPanelForecaster(
        horizon=horizon, min_history=28, loss='squared_error', max_iter=180, max_depth=5,
        learning_rate=0.05, enable_cqr=False, random_state=42,
    ).fit(raw_series)
    panel_unc = GlobalPanelForecaster(
        horizon=horizon, min_history=28, loss='absolute_error', max_iter=180, max_depth=5,
        learning_rate=0.05, enable_cqr=False, random_state=42,
    ).fit(unc_series)

    models = [
        'seasonal_naive', 'auto_ets_damped', 'croston_sba',
        'global_panel_l1', 'global_panel_l2', 'hybrid_panel_auto_ets', 'global_panel_uncensored',
    ]
    preds = {m: [] for m in models}
    all_actual = [y for seq in eval_truth for y in seq]
    in_mask = [flag for seq in eval_instock for flag in seq]

    strict_cov_all, strict_cov_in, strict_widths = 0, 0, []
    refit_cov_all, refit_cov_in, refit_widths = 0, 0, []
    series_mae_all = {m: [] for m in models}
    series_mae_in = {m: [] for m in models}

    for idx, k in enumerate(keys):
        tr_y = raw_series[idx]['values']
        tr_u = unc_series[idx]['values']
        tr_o = raw_series[idx]['stockout_hours']
        hist = list(zip(tr_dates, tr_y))

        s_preds = {}
        for bm in ('seasonal_naive', 'auto_ets_damped', 'croston_sba'):
            s_preds[bm] = np.asarray([max(0.0, float(v)) for v in stat_forecast(hist, ev_dates, bm)])

        p_l1, lo_st, hi_st = panel_l1_strict.predict(tr_y, tr_dates, horizon=horizon, stockout_hours=tr_o, return_intervals=True)
        _, lo_rf, hi_rf = panel_l1_refit.predict(tr_y, tr_dates, horizon=horizon, stockout_hours=tr_o, return_intervals=True)
        p_l2 = panel_l2.predict(tr_y, tr_dates, horizon=horizon, stockout_hours=tr_o, return_intervals=False)
        p_unc = panel_unc.predict(tr_u, tr_dates, horizon=horizon, stockout_hours=tr_o, return_intervals=False)
        p_hyb = 0.55 * p_l1 + 0.45 * s_preds['auto_ets_damped']

        s_preds['global_panel_l1'] = p_l1
        s_preds['global_panel_l2'] = p_l2
        s_preds['hybrid_panel_auto_ets'] = p_hyb
        s_preds['global_panel_uncensored'] = p_unc

        truth_arr = np.asarray(eval_truth[idx], dtype=float)
        mask_arr = np.asarray(eval_instock[idx], dtype=bool)
        for m in models:
            preds[m].extend(s_preds[m].tolist())
            series_mae_all[m].append(float(np.mean(np.abs(truth_arr - s_preds[m]))))
            series_mae_in[m].append(
                float(np.mean(np.abs(truth_arr[mask_arr] - s_preds[m][mask_arr]))) if np.any(mask_arr) else float('nan')
            )

        for j, ay in enumerate(eval_truth[idx]):
            c_st = int(lo_st[j] <= ay <= hi_st[j])
            c_rf = int(lo_rf[j] <= ay <= hi_rf[j])
            strict_cov_all += c_st
            refit_cov_all += c_rf
            strict_widths.append(float(hi_st[j] - lo_st[j]))
            refit_widths.append(float(hi_rf[j] - lo_rf[j]))
            if eval_instock[idx][j]:
                strict_cov_in += c_st
                refit_cov_in += c_rf
        s_preds['_strict_hits'] = [float(lo_st[j] <= eval_truth[idx][j] <= hi_st[j]) for j in range(horizon)]
        s_preds['_refit_hits'] = [float(lo_rf[j] <= eval_truth[idx][j] <= hi_rf[j]) for j in range(horizon)]
        preds.setdefault('_strict_hits_by_series', []).append(s_preds['_strict_hits'])
        preds.setdefault('_refit_hits_by_series', []).append(s_preds['_refit_hits'])
        preds.setdefault('_instock_by_series', []).append([bool(x) for x in eval_instock[idx]])

    in_actual = [y for y, f in zip(all_actual, in_mask) if f]
    n_all = len(all_actual)
    n_in = len(in_actual)
    return {
        'train_days': train_len,
        'train_range': f'{tr_dates[0]}..{tr_dates[-1]}',
        'eval_range': f'{ev_dates[0]}..{ev_dates[-1]}',
        'n_all': n_all,
        'n_instock': n_in,
        'all_days': {m: _m(all_actual, preds[m]) for m in models},
        'instock_days': {m: _m(in_actual, [p for p, f in zip(preds[m], in_mask) if f]) for m in models},
        'cqr_comparison_90': {
            'strict_split_cqr': {
                'coverage_all_pct': round(strict_cov_all / n_all * 100.0, 2),
                'coverage_instock_pct': round(strict_cov_in / max(n_in, 1) * 100.0, 2),
                'mpiw': round(float(np.mean(strict_widths)), 4),
            },
            'refitted_cqr': {
                'coverage_all_pct': round(refit_cov_all / n_all * 100.0, 2),
                'coverage_instock_pct': round(refit_cov_in / max(n_in, 1) * 100.0, 2),
                'mpiw': round(float(np.mean(refit_widths)), 4),
            },
        },
        '_series_mae_all': series_mae_all,
        '_series_mae_in': series_mae_in,
        '_all_actual': all_actual,
        '_in_mask': in_mask,
        '_preds': preds,
    }


def run_rolling_origin_5w(panel_data: dict) -> dict:
    """Experiment 2: 5-window expanding rolling-origin (train_len = 62, 69, 76, 83, 90; 5 x 7 = 35 eval days, 1,750 obs)."""
    print('=== Running Experiment 2: 5-Window Rolling-Origin & Strict Split-CQR Evaluation ===', flush=True)
    dates = panel_data['all_dates']
    keys = panel_data['top50_62']  # Ranked strictly on days 1..62 BEFORE Window 1 starts!
    smap = panel_data['series_map']

    origins = [62, 69, 76, 83, 90]
    windows = []
    models = [
        'seasonal_naive', 'auto_ets_damped', 'croston_sba',
        'global_panel_l1', 'global_panel_l2', 'hybrid_panel_auto_ets', 'global_panel_uncensored',
    ]
    pooled_actual = []
    pooled_in_mask = []
    pooled_preds = {m: [] for m in models}
    per_series_5w_mae_all = {m: [] for m in models}
    per_series_5w_mae_in = {m: [] for m in models}

    for w_idx, tr_len in enumerate(origins, start=1):
        print(f'  Rolling Window {w_idx}/5: train=1..{tr_len}, test={tr_len+1}..{tr_len+7}', flush=True)
        res = _eval_single_origin(keys, smap, dates, tr_len, horizon=7)
        pooled_actual.extend(res['_all_actual'])
        pooled_in_mask.extend(res['_in_mask'])
        for m in models:
            pooled_preds[m].extend(res['_preds'][m])
            per_series_5w_mae_all[m].append(res['_series_mae_all'][m])
            per_series_5w_mae_in[m].append(res['_series_mae_in'][m])
        pooled_preds.setdefault('_strict_hits_5w', []).append(res['_preds']['_strict_hits_by_series'])
        pooled_preds.setdefault('_refit_hits_5w', []).append(res['_preds']['_refit_hits_by_series'])
        pooled_preds.setdefault('_instock_5w', []).append(res['_preds']['_instock_by_series'])

        clean_res = {k: v for k, v in res.items() if not k.startswith('_')}
        clean_res['window_id'] = f'W{w_idx}'
        windows.append(clean_res)

    per_series_mean_all = {m: np.nanmean(np.asarray(per_series_5w_mae_all[m], dtype=float), axis=0) for m in models}
    per_series_mean_in = {m: np.nanmean(np.asarray(per_series_5w_mae_in[m], dtype=float), axis=0) for m in models}

    summary_across_5w = {}
    for m in models:
        wapes_all = [w['all_days'][m]['wape_pct'] for w in windows]
        wapes_in = [w['instock_days'][m]['wape_pct'] for w in windows]
        maes_all = [w['all_days'][m]['mae'] for w in windows]
        rmses_all = [w['all_days'][m]['rmse'] for w in windows]
        biases_all = [w['all_days'][m]['bias_pct'] for w in windows]
        summary_across_5w[m] = {
            'wape_all_mean_pct': round(float(np.mean(wapes_all)), 2),
            'wape_all_sd_pct': round(float(np.std(wapes_all, ddof=1)), 2),
            'wape_instock_mean_pct': round(float(np.mean(wapes_in)), 2),
            'wape_instock_sd_pct': round(float(np.std(wapes_in, ddof=1)), 2),
            'mae_all_mean': round(float(np.mean(maes_all)), 4),
            'mae_all_sd': round(float(np.std(maes_all, ddof=1)), 4),
            'rmse_all_mean': round(float(np.mean(rmses_all)), 4),
            'bias_all_mean_pct': round(float(np.mean(biases_all)), 2),
            'pooled_1750_all': _m(pooled_actual, pooled_preds[m]),
            'pooled_instock': _m(
                [y for y, f in zip(pooled_actual, pooled_in_mask) if f],
                [p for p, f in zip(pooled_preds[m], pooled_in_mask) if f],
            ),
        }

    # Wilcoxon-Holm paired across 50 independent series (averaged over 5 windows) for Hybrid Panel-ETS vs baselines
    hyb_all = per_series_mean_all['hybrid_panel_auto_ets']
    hyb_in = per_series_mean_in['hybrid_panel_auto_ets']
    p_raw_all, p_raw_in = {}, {}
    for bm in models:
        if bm == 'hybrid_panel_auto_ets':
            continue
        diff_a = per_series_mean_all[bm] - hyb_all
        diff_i = per_series_mean_in[bm] - hyb_in
        diff_i = diff_i[np.isfinite(diff_i)]
        _, pa = wilcoxon(diff_a)
        _, pi = wilcoxon(diff_i)
        p_raw_all[bm] = float(pa)
        p_raw_in[bm] = float(pi)

    # Build (50, 35) binary coverage matrices across the 5 windows for cluster and moving-block bootstrap CIs
    strict_hits_5w = np.hstack([np.asarray(h, dtype=float) for h in pooled_preds.pop('_strict_hits_5w')])
    refit_hits_5w = np.hstack([np.asarray(h, dtype=float) for h in pooled_preds.pop('_refit_hits_5w')])
    instock_5w = np.hstack([np.asarray(h, dtype=bool) for h in pooled_preds.pop('_instock_5w')])

    rng_cl = np.random.default_rng(42)
    b_idx = rng_cl.integers(0, len(keys), size=(5000, len(keys)))

    def _cluster_ci(h_mat: np.ndarray, m_mat: np.ndarray | None = None) -> list[float]:
        if m_mat is None:
            vals = h_mat.mean(axis=1)[b_idx].mean(axis=1) * 100.0
        else:
            sh = (h_mat * m_mat).sum(axis=1)
            sc = m_mat.sum(axis=1)
            vals = (sh[b_idx].sum(axis=1) / np.maximum(sc[b_idx].sum(axis=1), 1)) * 100.0
        return [round(float(np.percentile(vals, 2.5)), 2), round(float(np.percentile(vals, 97.5)), 2)]

    rng_tb = np.random.default_rng(2026)
    tb_starts = rng_tb.integers(0, strict_hits_5w.shape[1] - 7 + 1, size=(5000, 5))

    def _mbb_ci(h_mat: np.ndarray, m_mat: np.ndarray | None = None) -> list[float]:
        vals = []
        for b in range(5000):
            cols = np.concatenate([np.arange(s, s + 7) for s in tb_starts[b]])
            sub_h = h_mat[:, cols]
            vals.append(float((sub_h.mean() if m_mat is None else sub_h[m_mat[:, cols]].mean()) * 100.0))
        return [round(float(np.percentile(vals, 2.5)), 2), round(float(np.percentile(vals, 97.5)), 2)]

    cqr_summary = {}
    for variant, h_mat in (('strict_split_cqr', strict_hits_5w), ('refitted_cqr', refit_hits_5w)):
        cov_a = [w['cqr_comparison_90'][variant]['coverage_all_pct'] for w in windows]
        cov_i = [w['cqr_comparison_90'][variant]['coverage_instock_pct'] for w in windows]
        mpiws = [w['cqr_comparison_90'][variant]['mpiw'] for w in windows]
        cqr_summary[variant] = {
            'coverage_all_mean_pct': round(float(np.mean(cov_a)), 2),
            'coverage_all_sd_pct': round(float(np.std(cov_a, ddof=1)), 2),
            'coverage_instock_mean_pct': round(float(np.mean(cov_i)), 2),
            'coverage_instock_sd_pct': round(float(np.std(cov_i, ddof=1)), 2),
            'mpiw_mean': round(float(np.mean(mpiws)), 4),
            'mpiw_sd': round(float(np.std(mpiws, ddof=1)), 4),
            'pooled_instock_pct': round(float(h_mat[instock_5w].mean() * 100.0), 2),
            'cluster_bootstrap_50series_ci95_all_pct': _cluster_ci(h_mat),
            'cluster_bootstrap_50series_ci95_instock_pct': _cluster_ci(h_mat, instock_5w),
            'moving_block_7d_bootstrap_ci95_all_pct': _mbb_ci(h_mat),
            'moving_block_7d_bootstrap_ci95_instock_pct': _mbb_ci(h_mat, instock_5w),
        }

    return {
        'protocol': '5 expanding rolling-origin 7-day windows (days 63..97, N = 1,750 total obs); Top 50 series selected strictly on days 1..62',
        'top50_overlap_with_day90_selection': len(set(panel_data['top50_62']) & set(panel_data['top50_90'])),
        'n_total_obs': len(pooled_actual),
        'n_instock_obs': int(sum(pooled_in_mask)),
        'summary_across_5_windows': summary_across_5w,
        'cqr_5_window_summary': cqr_summary,
        'wilcoxon_holm_50series_all_days_hybrid_vs': _holm_adjust(p_raw_all),
        'wilcoxon_holm_50series_instock_hybrid_vs': _holm_adjust(p_raw_in),
        'raw_p_50series_all_days_hybrid_vs': p_raw_all,
        'windows': windows,
        'top50_62_unique_stores': len({s for s, _ in keys}),
        'top50_62_unique_products': len({p for _, p in keys}),
    }


def run_tier_generalization(panel_data: dict) -> dict:
    """Experiment 3: Volume-tier generalization (High Top-50, Mid-Volume 50, Intermittent Long-Tail 50) on days 91..97."""
    print('=== Running Experiment 3: Demand-Tier Generalization (High / Mid / Long-Tail Intermittent) ===', flush=True)
    dates = panel_data['all_dates']
    smap = panel_data['series_map']
    out = {}
    for tier_name, keys in [
        ('high_volume_top50', panel_data['top50_90']),
        ('mid_volume_50', panel_data['mid50']),
        ('intermittent_long_tail_50', panel_data['tail50']),
    ]:
        res = _eval_single_origin(keys, smap, dates, train_len=90, horizon=7)
        tr_means = [float(np.mean([smap[k][d][0] for d in dates[:90]])) for k in keys]
        tr_zeros = [float(np.mean([smap[k][d][0] <= 0.0 for d in dates[:90]])) * 100.0 for k in keys]
        out[tier_name] = {
            'n_series': len(keys),
            'mean_daily_units_train': round(float(np.mean(tr_means)), 2),
            'zero_sales_day_rate_train_pct': round(float(np.mean(tr_zeros)), 2),
            'n_eval_obs': res['n_all'],
            'n_instock_obs': res['n_instock'],
            'all_days': res['all_days'],
            'instock_days': res['instock_days'],
            'strict_split_cqr_90': res['cqr_comparison_90']['strict_split_cqr'],
        }
    return out


def main() -> None:
    panel_data = load_freshretailnet_panel()
    report = {
        'generated_at': datetime.now().isoformat(timespec='seconds'),
        'controlled_stockout_recensoring': run_controlled_recensoring(panel_data),
        'rolling_origin_5_windows': run_rolling_origin_5w(panel_data),
        'demand_tier_generalization': run_tier_generalization(panel_data),
    }
    out_path = ROOT / 'docs' / 'EXPERIMENT-FRESHRETAILNET-RIGOR-V6.json'
    out_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding='utf-8')
    print(f'Wrote {out_path}')


if __name__ == '__main__':
    main()
