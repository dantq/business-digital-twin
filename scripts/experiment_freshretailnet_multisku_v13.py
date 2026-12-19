"""V13 Multi-SKU Generalization Experiment on FreshRetailNet-50K (300 Stratified Series).

Eliminates the 2-SKU limitation of the earlier Top-50 fresh subset by sampling 300
diverse series strictly causally on days 1..62 across 3 demand velocity tiers
(100 high-regular, 100 mid-regular, 100 intermittent/sparse) with at most 2 stores
per product_id within each tier (>= 150 distinct SKUs across >= 15 categories).

Produces docs/EXPERIMENT-FRESHRETAILNET-MULTISKU-V13.json containing:
  Part 1: 5-Window Rolling-Origin Forecasting & Conformal Uncertainty (300 x 35 = 10,500 obs)
          - 8 focused models: seasonal_naive, holt_winters_damped, auto_ets_damped,
            croston_sba, global_panel_l1, global_panel_l2, global_panel_uncensored,
            hybrid_panel_auto_ets.
          - Strict Split-CQR (90%) and causal NexCP (90%, rho=0.95) weekly coverage & MPIW.
          - Cross-series residual correlation r_bar, paired Wilcoxon-Holm (n=100/tier),
            and calendar-day moving-block bootstrap 95% CIs (b=3 and b=7, B=2,000).
  Part 2: Closed-Loop Perishable Inventory (Newsvendor-FEFO vs Base-Stock + Newey-West/Block)
          on 100 high-regular diverse SKUs & 100 mid-regular diverse SKUs (35 OOS days each)
          with common random numbers across:
          - Fresh 7d (R=2, L0=1, p_late=12%, +2d) [observed & uncensored D_hat]
          - Chilled 14d (R_auto=3, L0=5, p_late=12%, +3d) [observed & uncensored D_hat]
          - Chilled 14d Severe-Delay Stress (R_auto=3, L0=5, p_late=35%, +4d)
          Reporting operational KPIs (unit fill rate, stockout day rate, lost units,
          expired units, waste rate) BEFORE simulated economic profit & CVaR_10%.
"""
from __future__ import annotations

import json
import math
import sys
import time
from collections import defaultdict
from datetime import date, datetime, timezone
from pathlib import Path
from statistics import NormalDist

import numpy as np
import pyarrow.parquet as pq
from scipy.stats import wilcoxon

sys.stdout.reconfigure(encoding='utf-8')
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))

from retail_app.forecast_models import forecast as stat_forecast  # noqa: E402
from retail_app.panel_forecast import (  # noqa: E402
    GlobalPanelForecaster,
    _build_window_features,
    uncensor_stockout_series,
)

_STD_NORM = NormalDist(0.0, 1.0)
MODELS = [
    'seasonal_naive',
    'holt_winters_damped',
    'auto_ets_damped',
    'croston_sba',
    'global_panel_l1',
    'global_panel_l2',
    'global_panel_uncensored',
    'hybrid_panel_auto_ets',
]
POLICIES = [
    'base_stock_q85_nocap',
    'base_stock_qstar_nocap',
    'base_stock_qstar_fefo',
    'panel_ets_nv_fefo_iid',
    'panel_ets_cqr_fefo_iid',
    'panel_ets_cqr_fefo_newey_west',
    'panel_ets_cqr_fefo_block_var',
]


def _metrics(actual: np.ndarray, pred: np.ndarray) -> dict[str, float]:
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
    ordered = sorted(pvals.items(), key=lambda kv: kv[1])
    m = len(ordered)
    out = {}
    running = 0.0
    for rank, (k, pv) in enumerate(ordered):
        running = max(running, min(1.0, (m - rank) * float(pv)))
        out[k] = round(running, 6)
    return out


def _cliffs_delta(x: np.ndarray, y: np.ndarray) -> float:
    a = np.asarray(x, dtype=float)
    b = np.asarray(y, dtype=float)
    diff = a[:, None] - b[None, :]
    gt = int(np.sum(diff > 1e-12))
    lt = int(np.sum(diff < -1e-12))
    return round(float(gt - lt) / max(1, a.size * b.size), 3)


def _cohens_dz(diff: np.ndarray) -> float:
    arr = np.asarray(diff, dtype=float)
    sd = float(np.std(arr, ddof=1)) if len(arr) > 1 else 0.0
    return round(float(np.mean(arr) / sd), 3) if sd > 1e-12 else 0.0


def _cvar10(values: np.ndarray) -> float:
    arr = np.sort(np.asarray(values, dtype=float))
    k = max(1, int(math.ceil(0.10 * len(arr))))
    return float(np.mean(arr[:k]))


def _bartlett_newey_west_var(residuals: np.ndarray, h_int: int) -> float:
    e = np.asarray(residuals, dtype=float)
    n = len(e)
    if n < 4 or h_int <= 1:
        return max(1e-6, float(h_int) * (float(np.var(e, ddof=1)) if n > 1 else 1.0))
    ec = e - float(np.mean(e))
    g0 = float(np.dot(ec, ec) / n)
    var_sum = float(h_int) * g0
    max_lag = min(h_int - 1, n // 3)
    for k in range(1, max_lag + 1):
        gk = float(np.dot(ec[k:], ec[:-k]) / n)
        w_b = 1.0 - (k / float(max_lag + 1))
        var_sum += 2.0 * float(h_int - k) * w_b * gk
    return max(1e-6, var_sum)


def _empirical_block_var(series: np.ndarray, h_int: int) -> float:
    arr = np.asarray(series, dtype=float)
    if len(arr) < h_int + 3:
        return max(1e-6, float(h_int) * float(np.var(arr, ddof=1)))
    sums = np.array([float(np.sum(arr[i:i + h_int])) for i in range(len(arr) - h_int + 1)], dtype=float)
    return max(1e-6, float(np.var(sums, ddof=1)))


def _calendar_day_block_bootstrap_wape_ci(
    actual_mat: np.ndarray,
    pred_mat: np.ndarray,
    ref_mat: np.ndarray | None = None,
    *,
    block_len: int = 3,
    n_boot: int = 2000,
    seed: int = 2026,
) -> dict:
    """Joint calendar-day moving-block bootstrap across (T=35 days, S=100 series)."""
    t_len = actual_mat.shape[0]
    day_abs_err = np.sum(np.abs(actual_mat - pred_mat), axis=1)
    day_abs_act = np.sum(np.abs(actual_mat), axis=1)
    n_blocks = int(math.ceil(t_len / float(block_len)))
    max_start = t_len - block_len + 1
    rng = np.random.default_rng(seed)
    starts = rng.integers(0, max_start, size=(n_boot, n_blocks))
    offs = np.arange(block_len)
    idx = (starts[:, :, None] + offs[None, None, :]).reshape(n_boot, -1)[:, :t_len]
    boot_wape = np.sum(day_abs_err[idx], axis=1) / np.maximum(np.sum(day_abs_act[idx], axis=1), 1e-9) * 100.0
    lo, hi = np.percentile(boot_wape, [2.5, 97.5])
    out = {'wape_ci95': [round(float(lo), 2), round(float(hi), 2)]}
    if ref_mat is not None:
        day_ref_err = np.sum(np.abs(actual_mat - ref_mat), axis=1)
        boot_ref = np.sum(day_ref_err[idx], axis=1) / np.maximum(np.sum(day_abs_act[idx], axis=1), 1e-9) * 100.0
        diff_w = boot_wape - boot_ref  # negative means pred better than ref
        dlo, dhi = np.percentile(diff_w, [2.5, 97.5])
        p_two = float(2.0 * min(np.mean(diff_w <= 0.0), np.mean(diff_w >= 0.0)))
        out['diff_wape_ci95'] = [round(float(dlo), 2), round(float(dhi), 2)]
        out['diff_p_two_sided'] = round(min(1.0, p_two), 4)
    return out


def _day_block_bootstrap_profit_ci(
    daily_profit_mat: np.ndarray,
    *,
    block_len: int = 3,
    n_boot: int = 2000,
    seed: int = 2026,
) -> list[float]:
    t_len = daily_profit_mat.shape[0]
    daily_mean = np.mean(daily_profit_mat, axis=1)
    n_blocks = int(math.ceil(t_len / float(block_len)))
    max_start = t_len - block_len + 1
    rng = np.random.default_rng(seed)
    starts = rng.integers(0, max_start, size=(n_boot, n_blocks))
    offs = np.arange(block_len)
    idx = (starts[:, :, None] + offs[None, None, :]).reshape(n_boot, -1)[:, :t_len]
    totals = np.sum(daily_mean[idx], axis=1)
    lo, hi = np.percentile(totals, [2.5, 97.5])
    return [round(float(lo), 2), round(float(hi), 2)]


def _cross_series_residual_corr(actual_mat: np.ndarray, pred_mat: np.ndarray) -> float:
    res = actual_mat - pred_mat  # (T, S)
    stds = np.std(res, axis=0)
    valid = stds > 1e-9
    if int(np.sum(valid)) < 2:
        return 0.0
    corr = np.corrcoef(res[:, valid], rowvar=False)
    n = corr.shape[0]
    iu = np.triu_indices(n, k=1)
    vals = corr[iu]
    vals = vals[np.isfinite(vals)]
    return round(float(np.mean(vals)), 4) if len(vals) > 0 else 0.0


def _pick_diverse_skus(
    candidates: list[tuple[int, int]],
    target_n: int,
    max_per_sku: int = 2,
    evenly_spaced: bool = False,
) -> list[tuple[int, int]]:
    """Select target_n series enforcing <= max_per_sku stores per product_id."""
    if evenly_spaced and len(candidates) > target_n * 2:
        # Spread selection across the ranked candidate pool while respecting SKU cap
        by_sku = defaultdict(list)
        for s, p in candidates:
            if len(by_sku[p]) < max_per_sku:
                by_sku[p].append((s, p))
        pool = [item for lst in by_sku.values() for item in lst]
        # Deterministic rank order preserved from candidates
        cand_rank = {k: i for i, k in enumerate(candidates)}
        pool.sort(key=lambda k: cand_rank[k])
        if len(pool) <= target_n:
            return pool
        indices = np.linspace(0, len(pool) - 1, target_n, dtype=int)
        seen = set()
        out = []
        for idx in indices:
            k = pool[int(idx)]
            if k not in seen:
                seen.add(k)
                out.append(k)
        for k in pool:
            if len(out) >= target_n:
                break
            if k not in seen:
                seen.add(k)
                out.append(k)
        return out[:target_n]

    sku_cnt = defaultdict(int)
    out = []
    for s, p in candidates:
        if sku_cnt[p] < max_per_sku:
            out.append((s, p))
            sku_cnt[p] += 1
            if len(out) >= target_n:
                break
    return out


def load_stratified_multisku_panel() -> tuple[dict[str, list[tuple[int, int]]], dict, list[date], dict]:
    """Load 300 causally stratified multi-SKU series (days 1..62 selection only)."""
    cols = ['store_id', 'product_id', 'first_category_id', 'second_category_id', 'dt', 'sale_amount', 'stock_hour6_22_cnt']
    tr = pq.read_table(ROOT / 'artifacts/external/freshretailnet-50k/train.parquet', columns=cols)
    ev = pq.read_table(ROOT / 'artifacts/external/freshretailnet-50k/eval.parquet', columns=cols)

    tr_s = tr['store_id'].to_numpy(zero_copy_only=False)
    tr_p = tr['product_id'].to_numpy(zero_copy_only=False)
    tr_c1 = tr['first_category_id'].to_numpy(zero_copy_only=False)
    tr_c2 = tr['second_category_id'].to_numpy(zero_copy_only=False)
    tr_dt_raw = tr['dt'].to_pylist()
    tr_y = tr['sale_amount'].to_numpy(zero_copy_only=False).astype(float)
    tr_oos = tr['stock_hour6_22_cnt'].to_numpy(zero_copy_only=False).astype(float)

    tr_dates_unique = sorted({str(x)[:10] for x in tr_dt_raw})
    day62_str = tr_dates_unique[61]  # strictly days 1..62
    dt_to_idx = {ds: i for i, ds in enumerate(tr_dates_unique)}

    tot62 = defaultdict(float)
    pos62 = defaultdict(int)
    cat_map: dict[tuple[int, int], tuple[int, int]] = {}

    for s, p, c1, c2, d_raw, y in zip(tr_s, tr_p, tr_c1, tr_c2, tr_dt_raw, tr_y):
        ds = str(d_raw)[:10]
        key = (int(s), int(p))
        if key not in cat_map:
            cat_map[key] = (int(c1), int(c2))
        if ds <= day62_str:
            fy = float(y)
            tot62[key] += fy
            if fy > 0.0:
                pos62[key] += 1

    ranked = sorted(tot62.keys(), key=lambda k: (-tot62[k], k[0], k[1]))

    high_pool = [k for k in ranked if pos62[k] >= 50 and tot62[k] >= 120.0]
    mid_pool = [k for k in ranked if 35 <= pos62[k] <= 58 and 62.0 <= tot62[k] <= 248.0]
    sparse_pool = [k for k in ranked if 12 <= pos62[k] <= 34 and 12.0 <= tot62[k] <= 90.0]

    tier_keys = {
        'high_regular_100': _pick_diverse_skus(high_pool, 100, max_per_sku=2, evenly_spaced=False),
        'mid_regular_100': _pick_diverse_skus(mid_pool, 100, max_per_sku=2, evenly_spaced=True),
        'intermittent_sparse_100': _pick_diverse_skus(sparse_pool, 100, max_per_sku=2, evenly_spaced=True),
    }

    # Ensure disjoint across tiers
    used = set()
    for tname in ('high_regular_100', 'mid_regular_100', 'intermittent_sparse_100'):
        cleaned = [k for k in tier_keys[tname] if k not in used]
        if len(cleaned) < 100:
            src_pool = high_pool if tname.startswith('high') else (mid_pool if tname.startswith('mid') else sparse_pool)
            sku_cnt = defaultdict(int)
            for _, p in cleaned:
                sku_cnt[p] += 1
            for k in src_pool:
                if len(cleaned) >= 100:
                    break
                if k not in used and k not in cleaned and sku_cnt[k[1]] < 2:
                    cleaned.append(k)
                    sku_cnt[k[1]] += 1
        tier_keys[tname] = cleaned[:100]
        used.update(tier_keys[tname])

    ev_dt_raw = ev['dt'].to_pylist()
    ev_dates_unique = sorted({str(x)[:10] for x in ev_dt_raw})
    all_date_strs = tr_dates_unique + ev_dates_unique
    all_dates = [date.fromisoformat(ds) for ds in all_date_strs]
    full_dt_to_idx = {ds: i for i, ds in enumerate(all_date_strs)}
    n_days = len(all_dates)

    series_map = {k: {'y': np.zeros(n_days, dtype=float), 'oos': np.zeros(n_days, dtype=float)} for k in used}

    for s, p, d_raw, y, oos in zip(tr_s, tr_p, tr_dt_raw, tr_y, tr_oos):
        key = (int(s), int(p))
        if key in series_map:
            di = full_dt_to_idx[str(d_raw)[:10]]
            series_map[key]['y'][di] = float(y)
            series_map[key]['oos'][di] = float(oos)

    ev_s = ev['store_id'].to_numpy(zero_copy_only=False)
    ev_p = ev['product_id'].to_numpy(zero_copy_only=False)
    ev_y = ev['sale_amount'].to_numpy(zero_copy_only=False).astype(float)
    ev_oos = ev['stock_hour6_22_cnt'].to_numpy(zero_copy_only=False).astype(float)
    for s, p, d_raw, y, oos in zip(ev_s, ev_p, ev_dt_raw, ev_y, ev_oos):
        key = (int(s), int(p))
        if key in series_map:
            di = full_dt_to_idx[str(d_raw)[:10]]
            series_map[key]['y'][di] = float(y)
            series_map[key]['oos'][di] = float(oos)

    meta = {}
    all_prods, all_stores, all_cat1, all_cat2 = set(), set(), set(), set()
    for tname, keys in tier_keys.items():
        prods = {p for _, p in keys}
        stores = {s for s, _ in keys}
        c1s = {cat_map[k][0] for k in keys}
        c2s = {cat_map[k][1] for k in keys}
        all_prods |= prods
        all_stores |= stores
        all_cat1 |= c1s
        all_cat2 |= c2s
        pre62_y = np.array([series_map[k]['y'][:62] for k in keys])
        eval35_oos = np.array([series_map[k]['oos'][62:] for k in keys])
        meta[tname] = {
            'n_series': len(keys),
            'unique_products': len(prods),
            'unique_stores': len(stores),
            'unique_categories_l1': len(c1s),
            'unique_categories_l2': len(c2s),
            'mean_daily_units_pre62': round(float(np.mean(pre62_y)), 2),
            'zero_sales_day_rate_pre62_pct': round(float(np.mean(pre62_y <= 0.0) * 100.0), 2),
            'stockout_day_rate_eval35_pct': round(float(np.mean(eval35_oos > 0.0) * 100.0), 2),
        }
    meta['overall_300'] = {
        'n_series': len(used),
        'unique_products': len(all_prods),
        'unique_stores': len(all_stores),
        'unique_categories_l1': len(all_cat1),
        'unique_categories_l2': len(all_cat2),
        'selection_cutoff': day62_str,
        'eval_span': f'{all_date_strs[62]}..{all_date_strs[-1]}',
        'max_stores_per_product_per_tier': 2,
    }
    return tier_keys, series_map, all_dates, meta


def _nexcp_quantile(blocks: list[list[float]], rho: float = 0.95, alpha: float = 0.10) -> float:
    """Weighted quantile from strictly earlier weekly nonconformity blocks."""
    k_blocks = len(blocks)
    scores, weights = [], []
    for b_idx, blk in enumerate(blocks):
        age = k_blocks - b_idx  # 1 for most recent block
        w = rho ** (2.0 * age)
        for sc in blk:
            scores.append(float(sc))
            weights.append(w)
    if not scores:
        return 0.0
    total_w = 1.0 + sum(weights)
    order = np.argsort(scores)
    cum = 0.0
    target = 1.0 - alpha
    for idx in order:
        cum += weights[int(idx)] / total_w
        if cum >= target:
            return float(scores[int(idx)])
    return float(max(scores))


def run_tier_5window_forecast(
    tier_name: str,
    keys: list[tuple[int, int]],
    series_map: dict,
    all_dates: list[date],
    *,
    return_inventory_inputs: bool = False,
) -> tuple[dict, dict | None]:
    """Run strict 5-window rolling-origin evaluation on 100 series in one tier."""
    origins = [62, 69, 76, 83, 90]
    horizon = 7
    n_series = len(keys)
    t_eval = len(origins) * horizon  # 35 days

    actual_mat = np.zeros((t_eval, n_series), dtype=float)
    instock_mat = np.zeros((t_eval, n_series), dtype=bool)
    pred_mats = {m: np.zeros((t_eval, n_series), dtype=float) for m in MODELS}
    cqr_lo_mat = np.zeros((t_eval, n_series), dtype=float)
    cqr_hi_mat = np.zeros((t_eval, n_series), dtype=float)
    nexcp_lo_mat = np.zeros((t_eval, n_series), dtype=float)
    nexcp_hi_mat = np.zeros((t_eval, n_series), dtype=float)

    prev_nc_blocks: list[list[float]] = []
    window_summaries = []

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

        q_nexcp = _nexcp_quantile(prev_nc_blocks, rho=0.95, alpha=0.10) if prev_nc_blocks else None
        cur_week_nc_scores: list[float] = []

        for s_idx, k in enumerate(keys):
            y_tr = raw_series[s_idx]['values']
            o_tr = raw_series[s_idx]['stockout_hours']
            u_tr = unc_series[s_idx]['values']
            hist = list(zip(tr_dates, y_tr))

            y_ev = series_map[k]['y'][origin:origin + horizon]
            o_ev = series_map[k]['oos'][origin:origin + horizon]
            actual_mat[t_start:t_start + horizon, s_idx] = y_ev
            instock_mat[t_start:t_start + horizon, s_idx] = (o_ev <= 0.0)

            for bm in ('seasonal_naive', 'holt_winters_damped', 'auto_ets_damped', 'croston_sba'):
                pv = np.asarray([max(0.0, float(v)) for v in stat_forecast(hist, ev_dates, bm)], dtype=float)
                pred_mats[bm][t_start:t_start + horizon, s_idx] = pv

            p_l1, lo_st, hi_st = panel_l1.predict(y_tr, tr_dates, horizon=horizon, stockout_hours=o_tr, return_intervals=True)
            p_l2 = panel_l2.predict(y_tr, tr_dates, horizon=horizon, stockout_hours=o_tr, return_intervals=False)
            p_unc = panel_unc.predict(u_tr, tr_dates, horizon=horizon, stockout_hours=o_tr, return_intervals=False)
            p_hyb = 0.55 * p_l1 + 0.45 * pred_mats['auto_ets_damped'][t_start:t_start + horizon, s_idx]

            pred_mats['global_panel_l1'][t_start:t_start + horizon, s_idx] = p_l1
            pred_mats['global_panel_l2'][t_start:t_start + horizon, s_idx] = p_l2
            pred_mats['global_panel_uncensored'][t_start:t_start + horizon, s_idx] = p_unc
            pred_mats['hybrid_panel_auto_ets'][t_start:t_start + horizon, s_idx] = p_hyb

            cqr_lo_mat[t_start:t_start + horizon, s_idx] = lo_st
            cqr_hi_mat[t_start:t_start + horizon, s_idx] = hi_st

            # Raw quantile predictions from strict split quantile estimators for NexCP
            vals_arr = np.asarray(y_tr, dtype=float)
            oos_arr = np.asarray(o_tr, dtype=float)
            L_scale = panel_l1._causal_scale(vals_arr, len(vals_arr))
            X_ev = np.asarray(
                [_build_window_features(vals_arr, tr_dates, len(vals_arr), h, L_scale, stockout_flags=oos_arr)
                 for h in range(1, horizon + 1)],
                dtype=np.float32,
            )
            ql_raw = panel_l1.low_model_.predict(X_ev) * L_scale
            qh_raw = panel_l1.high_model_.predict(X_ev) * L_scale
            if q_nexcp is None:
                nexcp_lo_mat[t_start:t_start + horizon, s_idx] = lo_st
                nexcp_hi_mat[t_start:t_start + horizon, s_idx] = hi_st
            else:
                nexcp_lo_mat[t_start:t_start + horizon, s_idx] = np.maximum(0.0, ql_raw - q_nexcp * L_scale)
                nexcp_hi_mat[t_start:t_start + horizon, s_idx] = np.maximum(
                    nexcp_lo_mat[t_start:t_start + horizon, s_idx],
                    qh_raw + q_nexcp * L_scale,
                )
            for j in range(horizon):
                e_norm = max(float(ql_raw[j]) - float(y_ev[j]), float(y_ev[j]) - float(qh_raw[j])) / L_scale
                cur_week_nc_scores.append(e_norm)

        prev_nc_blocks.append(cur_week_nc_scores)

        w_act = actual_mat[t_start:t_start + horizon, :]
        w_in = instock_mat[t_start:t_start + horizon, :]
        cqr_cov = float(np.mean((w_act >= cqr_lo_mat[t_start:t_start + horizon, :]) & (w_act <= cqr_hi_mat[t_start:t_start + horizon, :])) * 100.0)
        cqr_mpiw = float(np.mean(cqr_hi_mat[t_start:t_start + horizon, :] - cqr_lo_mat[t_start:t_start + horizon, :]))
        nex_cov = float(np.mean((w_act >= nexcp_lo_mat[t_start:t_start + horizon, :]) & (w_act <= nexcp_hi_mat[t_start:t_start + horizon, :])) * 100.0)
        nex_mpiw = float(np.mean(nexcp_hi_mat[t_start:t_start + horizon, :] - nexcp_lo_mat[t_start:t_start + horizon, :]))
        window_summaries.append({
            'window': f'W{w_idx + 1}',
            'eval_range': f'{ev_dates[0]}..{ev_dates[-1]}',
            'n_obs': int(w_act.size),
            'n_instock': int(np.sum(w_in)),
            'hybrid_wape_all': _metrics(w_act, pred_mats['hybrid_panel_auto_ets'][t_start:t_start + horizon, :])['wape_pct'],
            'ets_wape_all': _metrics(w_act, pred_mats['auto_ets_damped'][t_start:t_start + horizon, :])['wape_pct'],
            'croston_wape_all': _metrics(w_act, pred_mats['croston_sba'][t_start:t_start + horizon, :])['wape_pct'],
            'split_cqr_cov_pct': round(cqr_cov, 2),
            'split_cqr_mpiw': round(cqr_mpiw, 3),
            'nexcp_cov_pct': round(nex_cov, 2),
            'nexcp_mpiw': round(nex_mpiw, 3),
        })
        print(f'  [{tier_name}] W{w_idx + 1} done (Hybrid WAPE={window_summaries[-1]["hybrid_wape_all"]}%, CQR={cqr_cov:.1f}%, NexCP={nex_cov:.1f}%)', flush=True)

    # Aggregate 5-window metrics + block bootstrap + Wilcoxon-Holm
    all_summary = {m: _metrics(actual_mat, pred_mats[m]) for m in MODELS}
    in_summary = {m: _metrics(actual_mat[instock_mat], pred_mats[m][instock_mat]) for m in MODELS}

    # Block bootstrap (b=3 and b=7) for each model vs best baseline
    hyb_mat = pred_mats['hybrid_panel_auto_ets']
    r_bar_hyb = _cross_series_residual_corr(actual_mat, hyb_mat)
    boot_b3, boot_b7 = {}, {}
    for m in MODELS:
        ref = hyb_mat if m != 'hybrid_panel_auto_ets' else None
        boot_b3[m] = _calendar_day_block_bootstrap_wape_ci(actual_mat, pred_mats[m], ref, block_len=3, n_boot=2000, seed=2026)
        boot_b7[m] = _calendar_day_block_bootstrap_wape_ci(actual_mat, pred_mats[m], ref, block_len=7, n_boot=2000, seed=2027)

    # Series-level paired Wilcoxon-Holm (n=100 series): hybrid vs every other model
    hyb_s_mae = np.mean(np.abs(actual_mat - hyb_mat), axis=0)
    raw_p = {}
    for m in MODELS:
        if m == 'hybrid_panel_auto_ets':
            continue
        m_s_mae = np.mean(np.abs(actual_mat - pred_mats[m]), axis=0)
        diff = m_s_mae - hyb_s_mae
        nz = diff[np.abs(diff) > 1e-12]
        _, pv = wilcoxon(nz) if len(nz) > 0 else (0.0, 1.0)
        raw_p[m] = float(pv)
    holm_p = _holm_adjust(raw_p)

    cqr_covs = [w['split_cqr_cov_pct'] for w in window_summaries]
    cqr_mpiws = [w['split_cqr_mpiw'] for w in window_summaries]
    nex_covs = [w['nexcp_cov_pct'] for w in window_summaries]
    nex_mpiws = [w['nexcp_mpiw'] for w in window_summaries]
    mean_act = float(np.mean(actual_mat))

    tier_report = {
        'n_series': n_series,
        'n_total_obs': int(actual_mat.size),
        'n_instock_obs': int(np.sum(instock_mat)),
        'mean_actual_eval35': round(mean_act, 3),
        'cross_series_residual_corr_r_bar': r_bar_hyb,
        'all_days_5w': all_summary,
        'instock_days_5w': in_summary,
        'block_bootstrap_b3': boot_b3,
        'block_bootstrap_b7': boot_b7,
        'wilcoxon_holm_hybrid_vs_baselines_n100': holm_p,
        'conformal_5w': {
            'split_cqr_90': {
                'mean_cov_pct': round(float(np.mean(cqr_covs)), 2),
                'sd_cov_pct': round(float(np.std(cqr_covs, ddof=1)), 2),
                'mean_mpiw': round(float(np.mean(cqr_mpiws)), 3),
                'mpiw_pct_of_mean': round(float(np.mean(cqr_mpiws)) / max(mean_act, 1e-9) * 100.0, 1),
                'instock_cov_pct': round(float(np.mean((actual_mat[instock_mat] >= cqr_lo_mat[instock_mat]) & (actual_mat[instock_mat] <= cqr_hi_mat[instock_mat])) * 100.0), 2),
            },
            'nexcp_rho95_90': {
                'mean_cov_pct': round(float(np.mean(nex_covs)), 2),
                'sd_cov_pct': round(float(np.std(nex_covs, ddof=1)), 2),
                'mean_mpiw': round(float(np.mean(nex_mpiws)), 3),
                'mpiw_pct_of_mean': round(float(np.mean(nex_mpiws)) / max(mean_act, 1e-9) * 100.0, 1),
                'instock_cov_pct': round(float(np.mean((actual_mat[instock_mat] >= nexcp_lo_mat[instock_mat]) & (actual_mat[instock_mat] <= nexcp_hi_mat[instock_mat])) * 100.0), 2),
            },
        },
        'windows': window_summaries,
    }

    inv_inputs = None
    if return_inventory_inputs:
        inv_inputs = {
            'keys': keys,
            'actual_35': actual_mat,  # (35, 100)
            'hyb_pt_35': pred_mats['hybrid_panel_auto_ets'],
            'cqr_hi_35': cqr_hi_mat,
        }
    return tier_report, inv_inputs


def _simulate_single_series_inventory(
    hist_62: np.ndarray,
    eval_35: np.ndarray,
    fc_pt_35: np.ndarray,
    fc_hi_35: np.ndarray,
    *,
    policy: str,
    shelf_life_days: int,
    lead_days: int,
    review_days: int,
    p_late: float,
    late_extra: int,
    late_flags_35: np.ndarray,
    fefo_cap_ratio: float = 0.65,
    unit_cost: float = 18000.0,
    unit_price: float = 25200.0,
    scale_units: float = 10.0,
    pack_size: int = 6,
) -> dict:
    """Common-random-number FEFO perishable inventory simulation on one series."""
    hist = [max(0.0, float(x) * scale_units) for x in hist_62]
    dem = [max(0.0, float(x) * scale_units) for x in eval_35]
    f_pt = [max(0.0, float(x) * scale_units) for x in fc_pt_35]
    f_hi = [max(0.0, float(x) * scale_units) for x in fc_hi_35]

    mu_init = max(1.0, float(np.mean(hist[-28:])))
    init_cover = min(lead_days + review_days, max(2, int(round(0.6 * shelf_life_days))))
    lots: list[list[int]] = [[int(round(mu_init * init_cover)), shelf_life_days]]
    pipeline: list[list[int]] = []

    eff_lead = lead_days + p_late * late_extra
    sigma_lead = late_extra * math.sqrt(p_late * (1.0 - p_late))
    if shelf_life_days < 8:
        h_max = max(2.0, float(int(math.floor(shelf_life_days * fefo_cap_ratio))))
    else:
        h_max = max(5.0, float(int(math.floor(shelf_life_days * fefo_cap_ratio))))
    h_eff = min(eff_lead + review_days, h_max) if 'nocap' not in policy else (eff_lead + review_days)
    h_int = max(1, int(round(h_eff)))

    c_u = (unit_price - unit_cost) + 0.5 * unit_cost
    h_cost = min(eff_lead + review_days, h_max)
    c_o = max(1.0, unit_cost * 0.20 * (h_cost / 365.0) + unit_cost * (h_cost / max(1.0, float(shelf_life_days))))
    q_star = min(0.975, max(0.50, c_u / (c_u + c_o)))
    z_q = _STD_NORM.inv_cdf(q_star)

    hist_arr = np.asarray(hist, dtype=float)
    wd_means = np.array([float(np.mean(hist_arr[i::7])) for i in range(7)])
    hist_res = np.array([hist_arr[t] - wd_means[t % 7] for t in range(len(hist_arr))], dtype=float)
    sd_res = max(1.0, float(np.std(hist_res, ddof=1)))
    var_iid_ref = float(h_int) * (sd_res ** 2)
    var_nw_ref = _bartlett_newey_west_var(hist_res, h_int)
    var_blk_ref = _empirical_block_var(hist_arr, h_int)
    nw_sd_ratio = math.sqrt(max(1e-6, var_nw_ref) / max(1e-6, var_iid_ref))

    sold_tot = req_tot = lost_tot = expired_tot = 0.0
    stockout_days = cap_bind_cnt = review_cnt = 0
    observed_hist = list(hist)
    daily_profit = []

    for t in range(len(dem)):
        still_pipe = []
        for arr_d, q_in in pipeline:
            if arr_d <= t:
                if q_in > 0:
                    lots.append([q_in, shelf_life_days])
            else:
                still_pipe.append([arr_d, q_in])
        pipeline = still_pipe

        exp_today = 0.0
        alive_lots = []
        for lq, llife in lots:
            if llife <= 0:
                exp_today += lq
            elif lq > 0:
                alive_lots.append([lq, llife])
        lots = alive_lots
        expired_tot += exp_today

        if t % review_days == 0:
            review_cnt += 1
            inv_pos = sum(lq for lq, _ in lots) + sum(q_in for _, q_in in pipeline)
            recent_28 = observed_hist[-28:]
            mu_emp = max(0.5, float(np.mean(recent_28)))
            sd_emp = max(0.15 * mu_emp, float(np.std(recent_28, ddof=1)))
            fc_slice = f_pt[t:min(len(dem), t + h_int)]
            hi_slice = f_hi[t:min(len(dem), t + h_int)]
            mu_fc = float(np.mean(fc_slice)) if fc_slice else mu_emp
            cqr_half = float(np.mean([max(0.0, hi - pt) for hi, pt in zip(hi_slice, fc_slice)])) if fc_slice else sd_emp * 1.6449
            sigma_cqr_daily = max(0.15 * mu_fc, cqr_half / 1.6449)

            if policy in ('base_stock_q85_nocap', 'base_stock_qstar_nocap', 'base_stock_qstar_fefo'):
                q_use = 0.85 if policy == 'base_stock_q85_nocap' else q_star
                win56 = observed_hist[-56:]
                if len(win56) >= h_int + 5:
                    rsums = [sum(win56[i:i + h_int]) for i in range(len(win56) - h_int + 1)]
                    s_emp = float(np.quantile(rsums, q_use))
                else:
                    s_emp = mu_emp * h_int + _STD_NORM.inv_cdf(q_use) * math.sqrt(h_int) * sd_emp
                if policy == 'base_stock_qstar_fefo':
                    cap_u = math.ceil(mu_emp * h_max)
                    if s_emp > cap_u:
                        cap_bind_cnt += 1
                    target = min(math.ceil(s_emp), cap_u)
                else:
                    target = math.ceil(s_emp)
            elif policy == 'panel_ets_nv_fefo_iid':
                sig_h = math.sqrt(h_eff * (sd_emp ** 2) + (mu_fc ** 2) * (sigma_lead ** 2))
                s_nv = math.ceil(mu_fc * h_eff + z_q * sig_h)
                cap_u = math.ceil(mu_fc * h_max)
                if s_nv > cap_u:
                    cap_bind_cnt += 1
                target = min(s_nv, cap_u)
            elif policy == 'panel_ets_cqr_fefo_iid':
                sig_h = math.sqrt(h_eff * (sigma_cqr_daily ** 2) + (mu_fc ** 2) * (sigma_lead ** 2))
                s_nv = math.ceil(mu_fc * h_eff + z_q * sig_h)
                cap_u = math.ceil(mu_fc * h_max)
                if s_nv > cap_u:
                    cap_bind_cnt += 1
                target = min(s_nv, cap_u)
            elif policy == 'panel_ets_cqr_fefo_newey_west':
                sig_h = math.sqrt(h_eff * (sigma_cqr_daily ** 2) * (max(1.0, nw_sd_ratio) ** 2) + (mu_fc ** 2) * (sigma_lead ** 2))
                s_nv = math.ceil(mu_fc * h_eff + z_q * sig_h)
                cap_u = math.ceil(mu_fc * h_max)
                if s_nv > cap_u:
                    cap_bind_cnt += 1
                target = min(s_nv, cap_u)
            elif policy == 'panel_ets_cqr_fefo_block_var':
                sig_h = math.sqrt(max(h_eff * (sigma_cqr_daily ** 2), var_blk_ref) + (mu_fc ** 2) * (sigma_lead ** 2))
                s_nv = math.ceil(mu_fc * h_eff + z_q * sig_h)
                cap_u = math.ceil(mu_fc * h_max)
                if s_nv > cap_u:
                    cap_bind_cnt += 1
                target = min(s_nv, cap_u)
            else:
                raise ValueError(policy)

            need = max(0, int(target - inv_pos))
            q_ord = int(math.ceil(need / pack_size) * pack_size) if need > 0 else 0
            if q_ord > 0:
                actual_lead = lead_days + (late_extra if bool(late_flags_35[t]) else 0)
                pipeline.append([t + actual_lead, q_ord])

        d_today = int(round(dem[t]))
        req_tot += d_today
        rem = d_today
        lots.sort(key=lambda x: x[1])  # strict FEFO
        sold_today = 0
        for lot in lots:
            if rem <= 0:
                break
            take = min(lot[0], rem)
            lot[0] -= take
            rem -= take
            sold_today += take
        lost_today = rem
        if lost_today > 0:
            stockout_days += 1
        sold_tot += sold_today
        lost_tot += lost_today

        on_hand_end = sum(lq for lq, _ in lots)
        hold_today = on_hand_end * unit_cost * (0.20 / 365.0)
        profit_today = (
            sold_today * (unit_price - unit_cost)
            - lost_today * (0.5 * unit_cost)
            - exp_today * unit_cost
            - hold_today
        )
        daily_profit.append(profit_today / 1e6)

        for lot in lots:
            lot[1] -= 1
        observed_hist.append(float(d_today))

    return {
        'profit_m': float(sum(daily_profit)),
        'daily_profit_m': daily_profit,
        'sold': sold_tot,
        'req': req_tot,
        'lost': lost_tot,
        'expired': expired_tot,
        'stockout_days': stockout_days,
        'cap_bind_rate': (cap_bind_cnt / max(1, review_cnt)) * 100.0,
        'nw_sd_ratio': nw_sd_ratio,
        'q_star': q_star,
    }


def run_multisku_inventory(
    tier_label: str,
    inv_inputs: dict,
    series_map: dict,
    all_dates: list[date],
) -> dict:
    """Evaluate all 7 inventory policies across 3 regimes (observed & uncensored D_hat)."""
    keys = inv_inputs['keys']
    n_series = len(keys)
    actual_35 = inv_inputs['actual_35']  # (35, N)
    hyb_pt_35 = inv_inputs['hyb_pt_35']
    cqr_hi_35 = inv_inputs['cqr_hi_35']

    # Build causal uncensored 35-day demand matrix D_hat (using strictly causal history)
    dhat_35 = np.zeros_like(actual_35)
    hist_obs_62 = []
    hist_dhat_62 = []
    for s_idx, k in enumerate(keys):
        y_full = series_map[k]['y']
        o_full = series_map[k]['oos']
        u_full = uncensor_stockout_series(y_full, all_dates, o_full, open_hours=16.0)
        hist_obs_62.append(y_full[:62])
        hist_dhat_62.append(u_full[:62])
        dhat_35[:, s_idx] = u_full[62:]

    regimes = [
        ('fresh_7d_R2_L1', 7, 1, 2, 0.12, 2, 18000.0, 25200.0, ('observed', 'uncensored_dhat')),
        ('chilled_14d_R3_L5', 14, 5, 3, 0.12, 3, 18000.0, 24500.0, ('observed', 'uncensored_dhat')),
        ('chilled_14d_severe_delay_L5_p35', 14, 5, 3, 0.35, 4, 18000.0, 24500.0, ('observed',)),
    ]

    out = {}
    for reg_name, shelf, lead, rev, p_late, late_ex, u_cost, u_price, demand_modes in regimes:
        out[reg_name] = {}
        # Pre-draw common random numbers (late_flags) per series so ALL policies share identical delays
        rng = np.random.default_rng(20260 + shelf * 100 + int(p_late * 100))
        common_late_flags = rng.random((n_series, 35)) < p_late

        for dmode in demand_modes:
            ev_mat = actual_35 if dmode == 'observed' else dhat_35
            h_list = hist_obs_62 if dmode == 'observed' else hist_dhat_62
            pol_results = {}
            prof_by_pol = {}

            for pol in POLICIES:
                profits = []
                dprof_mat = np.zeros((35, n_series), dtype=float)
                sold_sum = req_sum = lost_sum = exp_sum = 0.0
                so_days_sum = 0
                cap_binds, nw_ratios = [], []
                q_star_val = 0.0

                for s_idx in range(n_series):
                    res = _simulate_single_series_inventory(
                        h_list[s_idx],
                        ev_mat[:, s_idx],
                        hyb_pt_35[:, s_idx],
                        cqr_hi_35[:, s_idx],
                        policy=pol,
                        shelf_life_days=shelf,
                        lead_days=lead,
                        review_days=rev,
                        p_late=p_late,
                        late_extra=late_ex,
                        late_flags_35=common_late_flags[s_idx],
                        unit_cost=u_cost,
                        unit_price=u_price,
                    )
                    profits.append(res['profit_m'])
                    dprof_mat[:, s_idx] = res['daily_profit_m']
                    sold_sum += res['sold']
                    req_sum += res['req']
                    lost_sum += res['lost']
                    exp_sum += res['expired']
                    so_days_sum += res['stockout_days']
                    cap_binds.append(res['cap_bind_rate'])
                    nw_ratios.append(res['nw_sd_ratio'])
                    q_star_val = res['q_star']

                prof_arr = np.asarray(profits, dtype=float)
                prof_by_pol[pol] = prof_arr
                pol_results[pol] = {
                    'operational_kpis': {
                        'unit_fill_rate_pct': round(sold_sum / max(1.0, req_sum) * 100.0, 2),
                        'stockout_day_rate_pct': round(so_days_sum / (n_series * 35.0) * 100.0, 2),
                        'mean_lost_units_per_series': round(lost_sum / n_series, 1),
                        'mean_expired_units_per_series': round(exp_sum / n_series, 2),
                        'waste_rate_pct_of_demand': round(exp_sum / max(1.0, req_sum) * 100.0, 3),
                        'fefo_cap_bind_pct': round(float(np.mean(cap_binds)), 1),
                    },
                    'simulated_economics_m_vnd': {
                        'mean_profit_per_series': round(float(np.mean(prof_arr)), 2),
                        'ci95_block_b3': _day_block_bootstrap_profit_ci(dprof_mat, block_len=3, n_boot=2000, seed=2026),
                        'cvar10_worst_10_series': round(_cvar10(prof_arr), 2),
                    },
                    'nw_sd_ratio_mean': round(float(np.mean(nw_ratios)), 3),
                    'q_star': round(q_star_val, 4),
                }

            # Paired comparisons vs Base-Stock (q* + FEFO) and Base-Stock (q=0.85, no cap)
            bs_qstar_fefo = prof_by_pol['base_stock_qstar_fefo']
            bs_q85 = prof_by_pol['base_stock_q85_nocap']
            for pol in POLICIES:
                if pol in ('base_stock_qstar_fefo', 'base_stock_q85_nocap'):
                    continue
                arr = prof_by_pol[pol]
                pol_results[pol]['paired_vs_base_stock_qstar_fefo'] = {
                    'mean_diff_m_vnd': round(float(np.mean(arr - bs_qstar_fefo)), 2),
                    'cohens_dz': _cohens_dz(arr - bs_qstar_fefo),
                    'cliffs_delta': _cliffs_delta(arr, bs_qstar_fefo),
                    'win_series_count': int(np.sum(arr > bs_qstar_fefo)),
                }
                pol_results[pol]['paired_vs_base_stock_q85_nocap'] = {
                    'mean_diff_m_vnd': round(float(np.mean(arr - bs_q85)), 2),
                    'cohens_dz': _cohens_dz(arr - bs_q85),
                    'cliffs_delta': _cliffs_delta(arr, bs_q85),
                    'win_series_count': int(np.sum(arr > bs_q85)),
                }
            out[reg_name][dmode] = pol_results
        print(f'  [Inventory {tier_label}] {reg_name} done', flush=True)
    return out


def main() -> None:
    t0 = time.monotonic()
    print('Loading stratified 300 multi-SKU FreshRetailNet-50K panel...', flush=True)
    tier_keys, series_map, all_dates, meta = load_stratified_multisku_panel()
    print('Cohort metadata:', json.dumps(meta['overall_300'], ensure_ascii=False), flush=True)

    forecast_results = {}
    inv_inputs_by_tier = {}
    for tname in ('high_regular_100', 'mid_regular_100', 'intermittent_sparse_100'):
        print(f'Running 5-window rolling forecast for {tname}...', flush=True)
        rep, inv_in = run_tier_5window_forecast(
            tname, tier_keys[tname], series_map, all_dates,
            return_inventory_inputs=(tname in ('high_regular_100', 'mid_regular_100')),
        )
        forecast_results[tname] = rep
        if inv_in is not None:
            inv_inputs_by_tier[tname] = inv_in

    print('Running closed-loop perishable inventory on 100 high-regular & 100 mid-regular diverse SKUs...', flush=True)
    inventory_results = {
        'high_regular_100': run_multisku_inventory('high_regular_100', inv_inputs_by_tier['high_regular_100'], series_map, all_dates),
        'mid_regular_100': run_multisku_inventory('mid_regular_100', inv_inputs_by_tier['mid_regular_100'], series_map, all_dates),
    }

    payload = {
        'experiment': 'V13 FreshRetailNet-50K Stratified Multi-SKU (300 Series, 5 Rolling Weeks) Forecast & Closed-Loop FEFO Inventory',
        'generated_at': datetime.now(timezone.utc).isoformat(),
        'runtime_seconds': round(time.monotonic() - t0, 1),
        'protocol': {
            'selection_rule': 'Strictly causal selection on days 1..62 before 5 rolling test weeks (days 63..97); <= 2 stores per product_id per tier',
            'tiers': ['high_regular_100', 'mid_regular_100', 'intermittent_sparse_100'],
            'windows': '5 x 7-day rolling origins (origins at days 62, 69, 76, 83, 90; 10,500 total series-days)',
            'inventory_common_random_numbers': True,
            'simulated_economics_disclaimer': 'FreshRetailNet-50K contains unit sales and stockout hours only; VND profits use explicit research cost parameters (unit_cost=18,000, unit_price=25,200/24,500, holding=20%/yr, g=0.5*c_unit, disposal=1.0*c_unit, scale=10x). Operational KPIs (unit fill rate, stockout day rate, lost & expired units) are reported prior to simulated VND.',
        },
        'cohort_metadata': meta,
        'part_1_multisku_5window_forecast': forecast_results,
        'part_2_multisku_closed_loop_inventory': inventory_results,
    }

    out_path = ROOT / 'docs' / 'EXPERIMENT-FRESHRETAILNET-MULTISKU-V13.json'
    out_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding='utf-8')
    print(f'Wrote {out_path} in {payload["runtime_seconds"]}s', flush=True)


if __name__ == '__main__':
    main()
