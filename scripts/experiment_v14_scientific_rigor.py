"""V14 Scientific Rigor Extension Experiments on FreshRetailNet-50K:
Part A: Product-level (product_id) clustered statistical inference across all 124 independent SKUs
        (eliminating cross-store same-SKU dependence) + simultaneous day-block bootstrap (b=3, b=7)
        + SKU-cluster bootstrap + exact per-week Split-CQR breakdown explaining Table 3.3 vs Table B.7.
Part B: Multi-tier controlled hourly stockout re-censoring across all 3 velocity tiers (high/mid/sparse,
        247 series / 124 SKUs) AND activation-zone parameter sensitivity sweep (6h, 8h, 10h, 12h, 13h, 14h)
        for (f_open, lambda_max) extending Table B.5.
"""

from __future__ import annotations

import json
import sys
import time
from collections import defaultdict
from datetime import date, datetime, timezone
from pathlib import Path

import numpy as np
import pyarrow.parquet as pq
from scipy.stats import wilcoxon

sys.stdout.reconfigure(encoding='utf-8')
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
sys.path.insert(0, str(ROOT / 'scripts'))

import experiment_freshretailnet_multisku_v13 as v13  # noqa: E402
from retail_app.forecast_models import forecast as stat_forecast  # noqa: E402
from retail_app.panel_forecast import GlobalPanelForecaster, uncensor_stockout_series  # noqa: E402


def _sku_aggregate_matrix(mat: np.ndarray, keys: list[tuple[int, int]]) -> tuple[np.ndarray, list[int]]:
    """Aggregate (T, n_series) matrix by unique product_id -> (T, n_skus)."""
    sku_cols: dict[int, list[int]] = defaultdict(list)
    for idx, (_store_id, prod_id) in enumerate(keys):
        sku_cols[int(prod_id)].append(idx)
    skus = sorted(sku_cols.keys())
    out = np.zeros((mat.shape[0], len(skus)), dtype=float)
    for j, pid in enumerate(skus):
        out[:, j] = np.sum(mat[:, sku_cols[pid]], axis=1)
    return out, skus


def _sku_cluster_bootstrap_wape_diff(
    actual_sku: np.ndarray,
    pred_base_sku: np.ndarray,
    pred_ref_sku: np.ndarray,
    *,
    n_boot: int = 2000,
    seed: int = 2028,
) -> dict:
    """Cluster bootstrap resampling unique SKUs (columns) with replacement."""
    rng = np.random.default_rng(seed)
    n_skus = actual_sku.shape[1]
    sku_denom = np.sum(np.abs(actual_sku), axis=0)
    sku_err_base = np.sum(np.abs(actual_sku - pred_base_sku), axis=0)
    sku_err_ref = np.sum(np.abs(actual_sku - pred_ref_sku), axis=0)

    diffs = np.empty(n_boot, dtype=float)
    for b in range(n_boot):
        idx = rng.integers(0, n_skus, size=n_skus)
        den = float(np.sum(sku_denom[idx]))
        w_base = float(np.sum(sku_err_base[idx])) / max(den, 1e-9) * 100.0
        w_ref = float(np.sum(sku_err_ref[idx])) / max(den, 1e-9) * 100.0
        diffs[b] = w_base - w_ref

    lo, hi = np.percentile(diffs, [2.5, 97.5])
    p_two = float(2.0 * min(np.mean(diffs <= 0.0), np.mean(diffs >= 0.0)))
    return {
        'delta_wape_pct': round(float(np.mean(diffs)), 2),
        'ci95_lo': round(float(lo), 2),
        'ci95_hi': round(float(hi), 2),
        'p_two_sided': round(min(1.0, p_two), 4),
    }


def run_part_a_sku_clustered_inference() -> tuple[dict, dict, list[date]]:
    """Run exact V13 5-window forecasts per tier and compute SKU-clustered inference."""
    print('=== PART A: Product-Level (SKU) Clustered Inference across 124 Independent SKUs ===', flush=True)
    tier_keys, series_map, all_dates, meta = v13.load_stratified_multisku_panel()
    origins = [62, 69, 76, 83, 90]
    horizon = 7
    t_eval = len(origins) * horizon

    part_a_out = {
        'protocol': (
            'Exact V13 247-series / 124-SKU 5-window rolling-origin cohort (pre-test selection t<=62); '
            'all series sharing a product_id are aggregated to 1 independent SKU unit before paired '
            'Wilcoxon-Holm, SKU-cluster bootstrap (2,000 reps), and simultaneous day-block bootstrap (b=3, b=7).'
        ),
        'tiers': {},
    }

    for tier_name in ('high_regular_100', 'mid_regular_100', 'intermittent_sparse_100'):
        keys = tier_keys[tier_name]
        n_series = len(keys)
        actual_mat = np.zeros((t_eval, n_series), dtype=float)
        pred_mats = {m: np.zeros((t_eval, n_series), dtype=float) for m in v13.MODELS}
        cqr_lo = np.zeros((t_eval, n_series), dtype=float)
        cqr_hi = np.zeros((t_eval, n_series), dtype=float)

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

            panel_l1 = GlobalPanelForecaster(
                horizon=horizon, min_history=28, loss='absolute_error',
                max_iter=140, max_depth=5, learning_rate=0.05,
                enable_cqr=True, strict_split_cqr=True, random_state=42,
            ).fit(raw_series)
            panel_l2 = GlobalPanelForecaster(
                horizon=horizon, min_history=28, loss='squared_error',
                max_iter=140, max_depth=5, learning_rate=0.05,
                enable_cqr=False, random_state=42,
            ).fit(raw_series)
            panel_unc = GlobalPanelForecaster(
                horizon=horizon, min_history=28, loss='absolute_error',
                max_iter=140, max_depth=5, learning_rate=0.05,
                enable_cqr=False, random_state=42,
            ).fit(unc_series)

            for s_idx, k in enumerate(keys):
                y_tr = raw_series[s_idx]['values']
                o_tr = raw_series[s_idx]['stockout_hours']
                u_tr = unc_series[s_idx]['values']
                hist = list(zip(tr_dates, y_tr))
                actual_mat[t_start:t_start + horizon, s_idx] = series_map[k]['y'][origin:origin + horizon]

                for bm in ('seasonal_naive', 'holt_winters_damped', 'auto_ets_damped', 'croston_sba'):
                    pred_mats[bm][t_start:t_start + horizon, s_idx] = np.asarray(
                        [max(0.0, float(v)) for v in stat_forecast(hist, ev_dates, bm)], dtype=float
                    )

                p_l1, lo_st, hi_st = panel_l1.predict(y_tr, tr_dates, horizon=horizon, stockout_hours=o_tr, return_intervals=True)
                p_l2 = panel_l2.predict(y_tr, tr_dates, horizon=horizon, stockout_hours=o_tr, return_intervals=False)
                p_unc = panel_unc.predict(u_tr, tr_dates, horizon=horizon, stockout_hours=o_tr, return_intervals=False)
                p_hyb = 0.55 * p_l1 + 0.45 * pred_mats['auto_ets_damped'][t_start:t_start + horizon, s_idx]

                pred_mats['global_panel_l1'][t_start:t_start + horizon, s_idx] = p_l1
                pred_mats['global_panel_l2'][t_start:t_start + horizon, s_idx] = p_l2
                pred_mats['global_panel_uncensored'][t_start:t_start + horizon, s_idx] = p_unc
                pred_mats['hybrid_panel_auto_ets'][t_start:t_start + horizon, s_idx] = p_hyb
                cqr_lo[t_start:t_start + horizon, s_idx] = lo_st
                cqr_hi[t_start:t_start + horizon, s_idx] = hi_st

        # Aggregate strictly by unique product_id (SKU unit)
        actual_sku, skus = _sku_aggregate_matrix(actual_mat, keys)
        pred_sku = {m: _sku_aggregate_matrix(pred_mats[m], keys)[0] for m in v13.MODELS}
        hyb_sku = pred_sku['hybrid_panel_auto_ets']
        n_skus = len(skus)

        # Product-level paired Wilcoxon-Holm (1 unit = 1 unique product_id, MAE summed across its 1-2 stores)
        hyb_sku_mae = np.mean(np.abs(actual_sku - hyb_sku), axis=0)
        raw_p_sku_mae = {}
        raw_p_sku_wape = {}
        sku_denom = np.maximum(np.sum(np.abs(actual_sku), axis=0), 1e-9)
        hyb_sku_wape = np.sum(np.abs(actual_sku - hyb_sku), axis=0) / sku_denom * 100.0
        sku_win_counts = {}
        sku_boot_ci = {}
        day_b3_raw_p, day_b7_raw_p = {}, {}
        day_b3_out, day_b7_out = {}, {}

        # Also SKU-aggregated (summed store) WAPE vs series-level WAPE
        sku_agg_wape = {m: v13._metrics(actual_sku, pred_sku[m])['wape_pct'] for m in v13.MODELS}
        series_wape = {m: v13._metrics(actual_mat, pred_mats[m])['wape_pct'] for m in v13.MODELS}

        for m in v13.MODELS:
            if m == 'hybrid_panel_auto_ets':
                continue
            m_sku_mae = np.mean(np.abs(actual_sku - pred_sku[m]), axis=0)
            diff_mae = m_sku_mae - hyb_sku_mae
            nz = diff_mae[np.abs(diff_mae) > 1e-12]
            _, pv_mae = wilcoxon(nz) if len(nz) > 0 else (0.0, 1.0)
            raw_p_sku_mae[m] = float(pv_mae)

            m_sku_wape = np.sum(np.abs(actual_sku - pred_sku[m]), axis=0) / sku_denom * 100.0
            diff_w = m_sku_wape - hyb_sku_wape
            nz_w = diff_w[np.abs(diff_w) > 1e-12]
            _, pv_w = wilcoxon(nz_w) if len(nz_w) > 0 else (0.0, 1.0)
            raw_p_sku_wape[m] = float(pv_w)

            sku_win_counts[m] = f'{int(np.sum(diff_mae > 0))}/{n_skus}'
            sku_boot_ci[m] = _sku_cluster_bootstrap_wape_diff(
                actual_sku, pred_sku[m], hyb_sku, n_boot=2000, seed=2028
            )
            # Simultaneous day-block bootstrap b=3 and b=7 on original series (same as V13) with Holm-7
            b3_res = v13._calendar_day_block_bootstrap_wape_ci(
                actual_mat, pred_mats[m], pred_mats['hybrid_panel_auto_ets'], block_len=3, n_boot=2000, seed=2026
            )
            b7_res = v13._calendar_day_block_bootstrap_wape_ci(
                actual_mat, pred_mats[m], pred_mats['hybrid_panel_auto_ets'], block_len=7, n_boot=2000, seed=2027
            )
            day_b3_out[m] = b3_res
            day_b7_out[m] = b7_res
            day_b3_raw_p[m] = float(b3_res['diff_p_two_sided'])
            day_b7_raw_p[m] = float(b7_res['diff_p_two_sided'])

        holm_sku_mae = v13._holm_adjust(raw_p_sku_mae)
        holm_sku_wape = v13._holm_adjust(raw_p_sku_wape)
        holm_b3 = v13._holm_adjust(day_b3_raw_p)
        holm_b7 = v13._holm_adjust(day_b7_raw_p)

        # Weekly Split-CQR breakdown for Table 3.3 transparency
        weekly_cqr = []
        for w_idx in range(len(origins)):
            sl = slice(w_idx * horizon, (w_idx + 1) * horizon)
            cov_w = float(np.mean((actual_mat[sl] >= cqr_lo[sl]) & (actual_mat[sl] <= cqr_hi[sl])) * 100.0)
            weekly_cqr.append({'window': f'W{w_idx+1}', 'n_obs': int(actual_mat[sl].size), 'cov_pct': round(cov_w, 2)})

        part_a_out['tiers'][tier_name] = {
            'n_series': n_series,
            'n_unique_skus': n_skus,
            'series_wape_pct': series_wape,
            'sku_aggregated_wape_pct': sku_agg_wape,
            'sku_level_wilcoxon_holm_mae_p': {k: round(v, 6) for k, v in holm_sku_mae.items()},
            'sku_level_wilcoxon_holm_wape_p': {k: round(v, 6) for k, v in holm_sku_wape.items()},
            'sku_level_win_counts': sku_win_counts,
            'sku_cluster_bootstrap_2000': sku_boot_ci,
            'day_block_b3_holm7_p': {k: round(v, 4) for k, v in holm_b3.items()},
            'day_block_b7_holm7_p': {k: round(v, 4) for k, v in holm_b7.items()},
            'day_block_b3_ci': {k: day_b3_out[k]['diff_wape_ci95'] for k in day_b3_out},
            'day_block_b7_ci': {k: day_b7_out[k]['diff_wape_ci95'] for k in day_b7_out},
            'split_cqr_weekly': weekly_cqr,
            'split_cqr_mean_cov_pct': round(float(np.mean([w['cov_pct'] for w in weekly_cqr])), 2),
            'split_cqr_sd_cov_pct': round(float(np.std([w['cov_pct'] for w in weekly_cqr], ddof=1)), 2),
        }
        print(
            f'  [{tier_name}] n_skus={n_skus} | SKU-Wilcoxon-Holm vs HW={holm_sku_mae["holt_winters_damped"]:.5f}, '
            f'vs Croston={holm_sku_mae["croston_sba"]:.5f} | b3_Holm vs Croston={holm_b3["croston_sba"]:.4f}, '
            f'b7_Holm vs Croston={holm_b7["croston_sba"]:.4f} | CQR={part_a_out["tiers"][tier_name]["split_cqr_mean_cov_pct"]}%±{part_a_out["tiers"][tier_name]["split_cqr_sd_cov_pct"]}%',
            flush=True,
        )

    return part_a_out, tier_keys, all_dates


def _eval_recensor_dataset(
    keys: list[tuple[int, int]],
    hourly_map: dict,
    all_dates: list[date],
    scenarios: dict[str, list[int]],
    f_open: float = 0.25,
    lambda_max: float = 0.85,
) -> dict:
    """Evaluate recovery formula (1.2) vs baselines across clean 100% in-stock days (t >= 28)."""
    methods = ('observed_censored', 'linear_hour_scaling', 'same_weekday_median', 'proposed_causal_shrinkage')
    out = {}
    for sc_name, masked_idx in scenarios.items():
        oos_h = float(len(masked_idx))
        true_full = []
        rec_full = {m: [] for m in methods}
        sku_err: dict[int, dict[str, list[float]]] = defaultdict(lambda: {m: [] for m in methods})

        for s_id, p_id in keys:
            k = (s_id, p_id)
            in_stock_by_wd = {w: [] for w in range(7)}
            in_stock_all = []
            for t, d in enumerate(all_dates):
                rec = hourly_map[k].get(d)
                if rec is None:
                    continue
                y, real_oos, hs = rec
                wd = d.weekday()
                if t >= 28 and real_oos <= 0.0 and y > 0.0 and hs is not None:
                    prior_hist = in_stock_by_wd[wd][-8:] or in_stock_all[-28:]
                    if prior_hist:
                        masked_loss = float(sum(hs[h] for h in masked_idx))
                        y_obs = max(0.0, float(y) - masked_loss)
                        prior = float(np.median(prior_hist))
                        open_frac = max(f_open, 1.0 - min(oos_h, 16.0) / 16.0)
                        scaled = y_obs / open_frac
                        lam = min(lambda_max, oos_h / 16.0)
                        shrink = max(y_obs, (1.0 - lam) * scaled + lam * prior) if y_obs > 0.0 else max(y_obs, prior)
                        ests = {
                            'observed_censored': y_obs,
                            'linear_hour_scaling': max(y_obs, scaled),
                            'same_weekday_median': max(y_obs, prior),
                            'proposed_causal_shrinkage': shrink,
                        }
                        true_full.append(float(y))
                        for m in methods:
                            rec_full[m].append(ests[m])
                            sku_err[p_id][m].append(abs(float(y) - ests[m]))
                if real_oos <= 0.0:
                    in_stock_by_wd[wd].append(float(y))
                    in_stock_all.append(float(y))

        # Product-level paired Wilcoxon-Holm
        skus_present = [pid for pid, emap in sku_err.items() if emap['proposed_causal_shrinkage']]
        prop_mae = np.array([float(np.mean(sku_err[pid]['proposed_causal_shrinkage'])) for pid in skus_present])
        raw_p = {}
        for bm in ('observed_censored', 'linear_hour_scaling', 'same_weekday_median'):
            bm_mae = np.array([float(np.mean(sku_err[pid][bm])) for pid in skus_present])
            diff = bm_mae - prop_mae
            nz = diff[np.abs(diff) > 1e-12]
            _, pv = wilcoxon(nz) if len(nz) > 0 else (0.0, 1.0)
            raw_p[bm] = float(pv)
        holm_p = v13._holm_adjust(raw_p)

        out[sc_name] = {
            'n_clean_obs': len(true_full),
            'n_unique_skus_with_obs': len(skus_present),
            'oos_hours': oos_h,
            'metrics': {m: v13._metrics(true_full, rec_full[m]) for m in methods},
            'sku_wilcoxon_holm_p': {k: round(v, 6) for k, v in holm_p.items()},
        }
    return out


def run_part_b_multitier_recensoring_and_activation(
    tier_keys: dict[str, list[tuple[int, int]]],
    all_dates: list[date],
) -> dict:
    """Run controlled hourly re-censoring on ALL 3 velocity tiers + activation sweep (6h..14h) on Top-50."""
    print('=== PART B: Multi-Tier Censored Demand Recovery + 8h-14h Threshold Activation Sweep ===', flush=True)
    cols = ['store_id', 'product_id', 'dt', 'sale_amount', 'hours_sale', 'stock_hour6_22_cnt']
    tr = pq.read_table(ROOT / 'artifacts/external/freshretailnet-50k/train.parquet', columns=cols)
    ev = pq.read_table(ROOT / 'artifacts/external/freshretailnet-50k/eval.parquet', columns=cols)

    # Identify exact Top-50_90 keys from V6 (for B.5 continuity) + all 247 V13 multi-SKU keys
    tr_s = tr['store_id'].to_pylist()
    tr_p = tr['product_id'].to_pylist()
    tr_dt = [date.fromisoformat(str(x)[:10]) for x in tr['dt'].to_pylist()]
    tr_y = tr['sale_amount'].to_pylist()
    tr_oos = tr['stock_hour6_22_cnt'].to_pylist()

    tot_90 = defaultdict(float)
    for s, p, y in zip(tr_s, tr_p, tr_y):
        tot_90[(int(s), int(p))] += float(y)
    top50_90 = sorted(tot_90.keys(), key=lambda k: (-tot_90[k], k[0], k[1]))[:50]

    multisku_all = set()
    for ks in tier_keys.values():
        multisku_all.update(ks)
    needed = multisku_all | set(top50_90)
    hourly_map: dict[tuple[int, int], dict[date, tuple[float, float, list[float]]]] = {k: {} for k in needed}

    tr_hs = tr['hours_sale']
    for idx, (s, p, d, y, oos) in enumerate(zip(tr_s, tr_p, tr_dt, tr_y, tr_oos)):
        k = (int(s), int(p))
        if k in needed:
            hourly_map[k][d] = (float(y), float(oos), tr_hs[idx].as_py())

    ev_s = ev['store_id'].to_pylist()
    ev_p = ev['product_id'].to_pylist()
    ev_dt = [date.fromisoformat(str(x)[:10]) for x in ev['dt'].to_pylist()]
    ev_y = ev['sale_amount'].to_pylist()
    ev_oos = ev['stock_hour6_22_cnt'].to_pylist()
    ev_hs = ev['hours_sale']
    for idx, (s, p, d, y, oos) in enumerate(zip(ev_s, ev_p, ev_dt, ev_y, ev_oos)):
        k = (int(s), int(p))
        if k in needed:
            hourly_map[k][d] = (float(y), float(oos), ev_hs[idx].as_py())

    # 1. Multi-tier recovery across 247 series / 124 SKUs (fast, mid, sparse)
    multitier_scenarios = {
        'S1_1h_21_22': [21],
        'S2_2h_20_22': [20, 21],
        'S3_4h_18_22': [18, 19, 20, 21],
        'S4_6h_16_22': [16, 17, 18, 19, 20, 21],
        'S5_peak_4h_14_18': [14, 15, 16, 17],
        'S6_8h_14_22': list(range(14, 22)),
        'S7_10h_12_22': list(range(12, 22)),
        'S8_12h_10_22': list(range(10, 22)),
        'S9_13h_09_22': list(range(9, 22)),
    }

    multitier_out = {}
    for tname in ('high_regular_100', 'mid_regular_100', 'intermittent_sparse_100'):
        res = _eval_recensor_dataset(tier_keys[tname], hourly_map, all_dates, multitier_scenarios)
        multitier_out[tname] = res
        s4 = res['S4_6h_16_22']
        s7 = res['S7_10h_12_22']
        print(
            f'  [Multi-tier {tname}] n_obs={s4["n_clean_obs"]}, skus={s4["n_unique_skus_with_obs"]} | '
            f'6h raw={s4["metrics"]["observed_censored"]["wape_pct"]}% -> prop={s4["metrics"]["proposed_causal_shrinkage"]["wape_pct"]}% '
            f'(p_sku={s4["sku_wilcoxon_holm_p"]["observed_censored"]}) | '
            f'10h raw={s7["metrics"]["observed_censored"]["wape_pct"]}% -> prop={s7["metrics"]["proposed_causal_shrinkage"]["wape_pct"]}%',
            flush=True,
        )

    # 2. Threshold activation sweep (6h, 8h, 10h, 11h, 12h, 13h, 14h) on Top-50 (1,504 clean obs -> direct Table B.5 extension)
    # Note: 1 - h/16 = 0.375 (10h), 0.3125 (11h -> activates f_open=0.33), 0.25 (12h), 0.1875 (13h -> activates f_open=0.25 & 0.20, and lam=0.8125 activates lam_max=0.75), 0.125 (14h -> activates lam_max=0.85)
    activation_scenarios = {
        '6h_16_22': list(range(16, 22)),
        '8h_14_22': list(range(14, 22)),
        '10h_12_22': list(range(12, 22)),
        '11h_11_22': list(range(11, 22)),
        '12h_10_22': list(range(10, 22)),
        '13h_09_22': list(range(9, 22)),
        '14h_08_22': list(range(8, 22)),
    }
    grid_out = []
    for f_open in (0.20, 0.25, 0.33):
        for lam_max in (0.75, 0.85, 0.90):
            r = _eval_recensor_dataset(top50_90, hourly_map, all_dates, activation_scenarios, f_open=f_open, lambda_max=lam_max)
            row = {
                'f_open': f_open,
                'lambda_max': lam_max,
                'wape_by_hour': {sc: r[sc]['metrics']['proposed_causal_shrinkage']['wape_pct'] for sc in activation_scenarios},
                'bias_by_hour': {sc: r[sc]['metrics']['proposed_causal_shrinkage']['bias_pct'] for sc in activation_scenarios},
            }
            grid_out.append(row)

    # Baselines on activation scenarios (Top-50 1,504 obs)
    base_act = _eval_recensor_dataset(top50_90, hourly_map, all_dates, activation_scenarios, f_open=0.25, lambda_max=0.85)
    act_baselines = {
        sc: {
            'n_clean_obs': base_act[sc]['n_clean_obs'],
            'observed_wape': base_act[sc]['metrics']['observed_censored']['wape_pct'],
            'linear_wape': base_act[sc]['metrics']['linear_hour_scaling']['wape_pct'],
            'median_wape': base_act[sc]['metrics']['same_weekday_median']['wape_pct'],
            'proposed_default_wape': base_act[sc]['metrics']['proposed_causal_shrinkage']['wape_pct'],
        }
        for sc in activation_scenarios
    }
    for sc, info in act_baselines.items():
        wapes = [row['wape_by_hour'][sc] for row in grid_out]
        print(
            f'  [Top50 Activation {sc}] obs={info["observed_wape"]}% lin={info["linear_wape"]}% '
            f'med={info["median_wape"]}% prop={info["proposed_default_wape"]}% | grid=[{min(wapes):.2f}..{max(wapes):.2f}]%',
            flush=True,
        )

    return {
        'multitier_247_series_124_skus': multitier_out,
        'top50_threshold_activation_sweep': {
            'n_clean_obs': base_act['6h_16_22']['n_clean_obs'],
            'scenarios_baselines': act_baselines,
            'grid_3x3': grid_out,
            'activation_mechanics': (
                'For h <= 10h (open_frac >= 0.375, h/16 <= 0.625), neither f_open in {0.20, 0.25, 0.33} nor '
                'lambda_max in {0.75, 0.85, 0.90} binds; at 11h f_open=0.33 binds; at 13h f_open in {0.20, 0.25, 0.33} '
                'and lambda_max=0.75 bind; at 14h lambda_max=0.85 also binds.'
            ),
        },
    }


def main() -> None:
    t0 = time.perf_counter()
    part_a, tier_keys, all_dates = run_part_a_sku_clustered_inference()
    part_b = run_part_b_multitier_recensoring_and_activation(tier_keys, all_dates)

    report = {
        'experiment': 'V14 Scientific Rigor Extension: SKU-Clustered Inference + Multi-Tier Censored Recovery + 8h-14h Activation Sweep',
        'generated_at': datetime.now(timezone.utc).isoformat(),
        'runtime_seconds': round(time.perf_counter() - t0, 2),
        'part_a_sku_clustered_inference': part_a,
        'part_b_multitier_recensoring_and_activation': part_b,
    }
    out_path = ROOT / 'docs' / 'EXPERIMENT-V14-SCIENTIFIC-RIGOR.json'
    out_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding='utf-8')
    print(f'\nWrote {out_path} in {report["runtime_seconds"]}s', flush=True)


if __name__ == '__main__':
    main()
