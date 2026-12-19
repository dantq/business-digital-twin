"""ML & Deep Learning Multi-SKU Forecasting + Causal Censored Imputation Benchmark (FreshRetailNet-50K).

Evaluates strictly without future leakage on the 247-series causally stratified cohort
(selected solely from Days 1..62: 100 high, 100 mid, 47 sparse = 247 SKU-store pairs):
  Part A: Self-supervised causal hourly censoring recovery (LightGBMCensoredImputer &
          PyTorchMLPCensoredImputer vs Raw Observed & Causal Linear Scaling across 1h..12h outages).
  Part B: 5-window rolling-origin (Days 63..97) point & Pinball quantile [q05, q95] forecasting
          comparing Naive-7d, Global LightGBM, Global XGBoost, PyTorch DLinear, PyTorch PatchTST,
          PyTorch GRU, ML+DL Ensemble, and Imputed LightGBM.
"""
from __future__ import annotations

import json
import math
import sys
import time
from collections import defaultdict
from datetime import date
from pathlib import Path

import numpy as np
import pyarrow.parquet as pq
import torch
from scipy.stats import wilcoxon

torch.set_num_threads(min(8, torch.get_num_threads() or 8))
sys.stdout.reconfigure(encoding='utf-8')

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))

from retail_app.ml_dl_forecast import (  # noqa: E402
    GlobalLightGBMQuantile,
    GlobalXGBoostQuantile,
    LightGBMCensoredImputer,
    PyTorchDLinearQuantile,
    PyTorchGRUQuantile,
    PyTorchMLPCensoredImputer,
    PyTorchPatchTSTQuantile,
    _impute_row_features,
    pinball_loss,
    winkler_score,
)


def _holm_adjust(pvals: dict[str, float]) -> dict[str, float]:
    items = sorted(pvals.items(), key=lambda kv: kv[1])
    m = len(items)
    out = {}
    running_max = 0.0
    for rank, (k, p) in enumerate(items):
        adj = min(1.0, p * (m - rank))
        running_max = max(running_max, adj)
        out[k] = round(float(running_max), 6)
    return out


def _cohens_dz(diff: np.ndarray) -> float:
    sd = float(np.std(diff, ddof=1))
    return round(float(np.mean(diff) / sd), 4) if sd > 1e-12 else 0.0


def _cliffs_delta(a: np.ndarray, b: np.ndarray) -> float:
    return round(float(np.mean(a > b) - np.mean(a < b)), 4)


def _metrics(a: np.ndarray, p: np.ndarray, lo: np.ndarray | None = None, hi: np.ndarray | None = None) -> dict:
    diff = a - p
    abs_err = np.abs(diff)
    denom = float(np.sum(np.abs(a)))
    wape = (float(np.sum(abs_err)) / denom * 100.0) if denom > 1e-9 else 0.0
    bias = (float(np.sum(diff)) / denom * 100.0) if denom > 1e-9 else 0.0
    out = {
        'mae': round(float(np.mean(abs_err)), 4),
        'rmse': round(float(np.sqrt(np.mean(diff ** 2))), 4),
        'wape_pct': round(wape, 2),
        'bias_pct': round(bias, 2),
    }
    if lo is not None and hi is not None:
        cov = float(np.mean((a >= lo) & (a <= hi)) * 100.0)
        mpiw = float(np.mean(np.maximum(0.0, hi - lo)))
        med_w = float(np.median(np.maximum(0.0, hi - lo)))
        p05 = pinball_loss(a, lo, 0.05)
        p50 = pinball_loss(a, p, 0.50)
        p95 = pinball_loss(a, hi, 0.95)
        wink = winkler_score(a, lo, hi, alpha=0.10)
        out.update({
            'cov90_pct': round(cov, 2),
            'mpiw': round(mpiw, 4),
            'median_width': round(med_w, 4),
            'pinball_q05': round(p05, 4),
            'pinball_q50': round(p50, 4),
            'pinball_q95': round(p95, 4),
            'mean_pinball': round((p05 + p50 + p95) / 3.0, 4),
            'winkler_90': round(wink, 4),
        })
    return out


def _day_block_bootstrap_wape_ci(
    actual_mat: np.ndarray,
    pred_mat: np.ndarray,
    block_len: int = 7,
    n_boot: int = 1000,
    seed: int = 42,
) -> list[float]:
    t_len = actual_mat.shape[0]
    if t_len < block_len:
        return [0.0, 0.0]
    day_err = np.sum(np.abs(actual_mat - pred_mat), axis=1)
    day_act = np.sum(np.abs(actual_mat), axis=1)
    n_blocks = int(math.ceil(t_len / block_len))
    rng = np.random.default_rng(seed)
    starts = rng.integers(0, t_len - block_len + 1, size=(n_boot, n_blocks))
    offs = np.arange(block_len)
    idx = (starts[:, :, None] + offs[None, None, :]).reshape(n_boot, -1)[:, :t_len]
    wapes = np.sum(day_err[idx], axis=1) / np.maximum(np.sum(day_act[idx], axis=1), 1e-9) * 100.0
    lo, hi = np.percentile(wapes, [2.5, 97.5])
    return [round(float(lo), 2), round(float(hi), 2)]


def _day_block_bootstrap_wape_diff_ci(
    actual_mat: np.ndarray,
    pred_base: np.ndarray,
    pred_cand: np.ndarray,
    block_len: int = 7,
    n_boot: int = 1000,
    seed: int = 42,
) -> list[float]:
    """95% block-bootstrap CI for WAPE(pred_base) - WAPE(pred_cand) in percentage points (>0 favors cand)."""
    t_len = actual_mat.shape[0]
    if t_len < block_len:
        return [0.0, 0.0]
    err_base = np.sum(np.abs(actual_mat - pred_base), axis=1)
    err_cand = np.sum(np.abs(actual_mat - pred_cand), axis=1)
    day_act = np.sum(np.abs(actual_mat), axis=1)
    n_blocks = int(math.ceil(t_len / block_len))
    rng = np.random.default_rng(seed)
    starts = rng.integers(0, t_len - block_len + 1, size=(n_boot, n_blocks))
    offs = np.arange(block_len)
    idx = (starts[:, :, None] + offs[None, None, :]).reshape(n_boot, -1)[:, :t_len]
    denom = np.maximum(np.sum(day_act[idx], axis=1), 1e-9)
    diffs = (np.sum(err_base[idx], axis=1) - np.sum(err_cand[idx], axis=1)) / denom * 100.0
    lo, hi = np.percentile(diffs, [2.5, 97.5])
    return [round(float(lo), 2), round(float(hi), 2)]


def _cross_series_corr(actual_mat: np.ndarray, pred_mat: np.ndarray) -> float:
    res = actual_mat - pred_mat
    valid = np.std(res, axis=0) > 1e-9
    if int(np.sum(valid)) < 2:
        return 0.0
    corr = np.corrcoef(res[:, valid], rowvar=False)
    vals = corr[np.triu_indices(corr.shape[0], k=1)]
    vals = vals[np.isfinite(vals)]
    return round(float(np.mean(vals)), 4) if len(vals) > 0 else 0.0


def _pick_diverse_skus(candidates, target_n, max_per_sku=2, evenly_spaced=False):
    if evenly_spaced and len(candidates) > target_n * 2:
        by_sku = defaultdict(list)
        for s, p in candidates:
            if len(by_sku[p]) < max_per_sku:
                by_sku[p].append((s, p))
        pool = [item for lst in by_sku.values() for item in lst]
        cand_rank = {k: i for i, k in enumerate(candidates)}
        pool.sort(key=lambda k: cand_rank[k])
        if len(pool) <= target_n:
            return pool
        indices = np.linspace(0, len(pool) - 1, target_n, dtype=int)
        seen, out = set(), []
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


def load_247_cohort():
    cols = ['store_id', 'product_id', 'dt', 'sale_amount', 'hours_sale', 'stock_hour6_22_cnt']
    tr = pq.read_table(ROOT / 'artifacts/external/freshretailnet-50k/train.parquet', columns=cols)
    ev = pq.read_table(ROOT / 'artifacts/external/freshretailnet-50k/eval.parquet', columns=cols)

    tr_s = tr['store_id'].to_numpy(zero_copy_only=False)
    tr_p = tr['product_id'].to_numpy(zero_copy_only=False)
    tr_dt_raw = tr['dt'].to_pylist()
    tr_y = tr['sale_amount'].to_numpy(zero_copy_only=False).astype(float)
    tr_oos = tr['stock_hour6_22_cnt'].to_numpy(zero_copy_only=False).astype(float)
    tr_hrs = tr['hours_sale'].to_pylist()

    tr_dates_unique = sorted({str(x)[:10] for x in tr_dt_raw})
    day62_str = tr_dates_unique[61]

    tot62, pos62 = defaultdict(float), defaultdict(int)
    for s, p, d_raw, y in zip(tr_s, tr_p, tr_dt_raw, tr_y):
        if str(d_raw)[:10] <= day62_str:
            k = (int(s), int(p))
            fy = float(y)
            tot62[k] += fy
            if fy > 0.0:
                pos62[k] += 1

    ranked = sorted(tot62.keys(), key=lambda k: (-tot62[k], k[0], k[1]))
    high_pool = [k for k in ranked if pos62[k] >= 50 and tot62[k] >= 120.0]
    mid_pool = [k for k in ranked if 35 <= pos62[k] <= 58 and 62.0 <= tot62[k] <= 248.0]
    sparse_pool = [k for k in ranked if 12 <= pos62[k] <= 34 and 12.0 <= tot62[k] <= 90.0]

    tier_keys = {
        'high_regular_100': _pick_diverse_skus(high_pool, 100, max_per_sku=2, evenly_spaced=False),
        'mid_regular_100': _pick_diverse_skus(mid_pool, 100, max_per_sku=2, evenly_spaced=True),
        'intermittent_sparse_47': _pick_diverse_skus(sparse_pool, 100, max_per_sku=2, evenly_spaced=True),
    }
    used = set()
    for tname in ('high_regular_100', 'mid_regular_100', 'intermittent_sparse_47'):
        cleaned = [k for k in tier_keys[tname] if k not in used]
        target_cap = 100
        if len(cleaned) < target_cap:
            src_pool = high_pool if tname.startswith('high') else (mid_pool if tname.startswith('mid') else sparse_pool)
            sku_cnt = defaultdict(int)
            for _, p in cleaned:
                sku_cnt[p] += 1
            for k in src_pool:
                if len(cleaned) >= target_cap:
                    break
                if k not in used and k not in cleaned and sku_cnt[k[1]] < 2:
                    cleaned.append(k)
                    sku_cnt[k[1]] += 1
        tier_keys[tname] = cleaned[:target_cap]
        used.update(tier_keys[tname])

    ev_dt_raw = ev['dt'].to_pylist()
    ev_dates_unique = sorted({str(x)[:10] for x in ev_dt_raw})
    all_date_strs = tr_dates_unique + ev_dates_unique
    all_dates = [date.fromisoformat(ds) for ds in all_date_strs]
    dt_to_idx = {ds: i for i, ds in enumerate(all_date_strs)}
    n_days = len(all_dates)

    series_map = {
        k: {
            'y': np.zeros(n_days, dtype=float),
            'oos': np.zeros(n_days, dtype=float),
            'hrs': np.zeros((n_days, 24), dtype=float),
        }
        for k in used
    }

    for s, p, d_raw, y, oos, hr in zip(tr_s, tr_p, tr_dt_raw, tr_y, tr_oos, tr_hrs):
        k = (int(s), int(p))
        if k in series_map:
            di = dt_to_idx[str(d_raw)[:10]]
            series_map[k]['y'][di] = float(y)
            series_map[k]['oos'][di] = float(oos)
            series_map[k]['hrs'][di] = np.asarray(hr, dtype=float)

    ev_s = ev['store_id'].to_numpy(zero_copy_only=False)
    ev_p = ev['product_id'].to_numpy(zero_copy_only=False)
    ev_y = ev['sale_amount'].to_numpy(zero_copy_only=False).astype(float)
    ev_oos = ev['stock_hour6_22_cnt'].to_numpy(zero_copy_only=False).astype(float)
    ev_hrs = ev['hours_sale'].to_pylist()
    for s, p, d_raw, y, oos, hr in zip(ev_s, ev_p, ev_dt_raw, ev_y, ev_oos, ev_hrs):
        k = (int(s), int(p))
        if k in series_map:
            di = dt_to_idx[str(d_raw)[:10]]
            series_map[k]['y'][di] = float(y)
            series_map[k]['oos'][di] = float(oos)
            series_map[k]['hrs'][di] = np.asarray(hr, dtype=float)

    return tier_keys, series_map, all_dates


def run_part_a_imputation(all_keys, series_map, all_dates):
    print('=== Part A: Causal Self-Supervised Censoring Imputation (ML & DL) ===', flush=True)
    # Fit strict causal imputers strictly on Days 1..62
    tr_series = [
        {
            'series_id': f'{k[0]}_{k[1]}',
            'values': series_map[k]['y'][:62],
            'stockout_hours': series_map[k]['oos'][:62],
            'hours_sale': series_map[k]['hrs'][:62],
            'dates': all_dates[:62],
        }
        for k in all_keys
    ]
    lgbm_imp = LightGBMCensoredImputer(n_estimators=120, learning_rate=0.05, seed=42).fit(tr_series)
    mlp_imp = PyTorchMLPCensoredImputer(epochs=22, lr=3e-3, seed=42).fit(tr_series)

    # Evaluate on completely clean Days 63..97 (oos == 0 and true open sum > 0) across masking levels
    severities = [1, 2, 4, 8, 12]
    results_by_sev = {}
    all_true, all_raw, all_lin, all_lgb, all_mlp = [], [], [], [], []
    per_sku_diff_lgb, per_sku_diff_mlp = [], []

    for sev in severities:
        open_cnt = max(1, 16 - sev)
        y_t_list, obs_list, lin_list, lgb_list, mlp_list = [], [], [], [], []
        X_sev = []
        sku_err_raw, sku_err_lgb, sku_err_mlp = defaultdict(list), defaultdict(list), defaultdict(list)

        for k in all_keys:
            y_arr = series_map[k]['y']
            oos_arr = series_map[k]['oos']
            hrs_arr = series_map[k]['hrs']
            # Build strictly causal clean hourly profile ending at t-1
            cum_prof = np.ones(16, dtype=float) / 16.0
            clean_seen = 0
            for t in range(62):
                if oos_arr[t] == 0:
                    vec = np.maximum(0.0, hrs_arr[t, 6:22])
                    tot = float(np.sum(vec))
                    if tot > 1e-6:
                        clean_seen += 1
                        a_up = 1.0 / min(30, clean_seen + 2)
                        cum_prof = (1.0 - a_up) * cum_prof + a_up * (vec / tot)
                        cum_prof /= max(1e-9, float(np.sum(cum_prof)))

            for t in range(62, len(all_dates)):
                vec = np.maximum(0.0, hrs_arr[t, 6:22])
                true_y = float(np.sum(vec))
                if oos_arr[t] == 0 and true_y > 0.0:
                    obs_y = float(np.sum(vec[:open_cnt]))
                    f_open = float(np.sum(cum_prof[:open_cnt]))
                    lin_y = max(obs_y, obs_y / max(0.20, f_open))
                    feat = _impute_row_features(
                        y_arr[:t], t, all_dates[t].weekday(), obs_y, float(sev), cum_profile=cum_prof,
                    )
                    X_sev.append(feat)
                    y_t_list.append(true_y)
                    obs_list.append(obs_y)
                    lin_list.append(lin_y)
                if oos_arr[t] == 0 and true_y > 1e-6:
                    clean_seen += 1
                    a_up = 1.0 / min(30, clean_seen + 2)
                    cum_prof = (1.0 - a_up) * cum_prof + a_up * (vec / true_y)
                    cum_prof /= max(1e-9, float(np.sum(cum_prof)))

        X_mat = np.asarray(X_sev, dtype=float)
        obs_arr_ev = np.asarray(obs_list, dtype=float)
        oos_ev = np.full(len(obs_arr_ev), float(sev), dtype=float)
        lgb_pred = lgbm_imp.impute_features(X_mat, obs_arr_ev, oos_ev)
        mlp_pred = mlp_imp.impute_features(X_mat, obs_arr_ev, oos_ev)

        yt = np.asarray(y_t_list, dtype=float)
        lin_a = np.asarray(lin_list, dtype=float)

        all_true.extend(yt.tolist())
        all_raw.extend(obs_arr_ev.tolist())
        all_lin.extend(lin_a.tolist())
        all_lgb.extend(lgb_pred.tolist())
        all_mlp.extend(mlp_pred.tolist())

        # Observation-level paired Wilcoxon vs Raw Observed
        diff_lgb_raw = np.abs(yt - obs_arr_ev) - np.abs(yt - lgb_pred)
        diff_mlp_raw = np.abs(yt - obs_arr_ev) - np.abs(yt - mlp_pred)
        _, p_lgb = wilcoxon(diff_lgb_raw) if np.any(diff_lgb_raw != 0) else (0.0, 1.0)
        _, p_mlp = wilcoxon(diff_mlp_raw) if np.any(diff_mlp_raw != 0) else (0.0, 1.0)

        results_by_sev[f'{sev}h_outage'] = {
            'n_clean_eval_obs': int(len(yt)),
            'raw_observed': _metrics(yt, obs_arr_ev),
            'causal_linear_scaling': _metrics(yt, lin_a),
            'lightgbm_imputer': _metrics(yt, lgb_pred),
            'pytorch_mlp_imputer': _metrics(yt, mlp_pred),
            'wilcoxon_p_lgb_vs_raw': float(p_lgb),
            'wilcoxon_p_mlp_vs_raw': float(p_mlp),
            'cohens_dz_lgb_vs_raw': _cohens_dz(diff_lgb_raw),
            'cohens_dz_mlp_vs_raw': _cohens_dz(diff_mlp_raw),
        }
        print(
            f"  Outage {sev:2d}h (n={len(yt)}): Raw WAPE={results_by_sev[f'{sev}h_outage']['raw_observed']['wape_pct']}%, "
            f"Lin={results_by_sev[f'{sev}h_outage']['causal_linear_scaling']['wape_pct']}%, "
            f"LGBM={results_by_sev[f'{sev}h_outage']['lightgbm_imputer']['wape_pct']}%, "
            f"MLP={results_by_sev[f'{sev}h_outage']['pytorch_mlp_imputer']['wape_pct']}%",
            flush=True,
        )

    yt_all = np.asarray(all_true, dtype=float)
    raw_all = np.asarray(all_raw, dtype=float)
    lin_all = np.asarray(all_lin, dtype=float)
    lgb_all = np.asarray(all_lgb, dtype=float)
    mlp_all = np.asarray(all_mlp, dtype=float)

    return {
        'n_total_masked_obs': int(len(yt_all)),
        'by_severity': results_by_sev,
        'pooled_all_severities': {
            'raw_observed': _metrics(yt_all, raw_all),
            'causal_linear_scaling': _metrics(yt_all, lin_all),
            'lightgbm_imputer': _metrics(yt_all, lgb_all),
            'pytorch_mlp_imputer': _metrics(yt_all, mlp_all),
        },
        'fitted_lgbm_imputer': lgbm_imp,
    }


def run_part_b_forecasting(tier_keys, all_keys, series_map, all_dates, lgbm_imp):
    print('=== Part B: 247-Series Rolling 5x7d ML & Deep Learning Benchmark ===', flush=True)
    origins = [62, 69, 76, 83, 90]
    horizon = 7
    n_series = len(all_keys)
    t_eval = len(origins) * horizon  # 35 days

    model_names = [
        'naive_7d',
        'weekday_ma28',
        'lgbm_raw',
        'lgbm_imputed',
        'xgb_raw',
        'dlinear_torch',
        'patchtst_torch',
        'gru_torch',
        'ml_dl_ensemble',
    ]
    actual_mat = np.zeros((t_eval, n_series), dtype=float)
    instock_mat = np.zeros((t_eval, n_series), dtype=bool)
    preds = {m: np.zeros((t_eval, n_series), dtype=float) for m in model_names}
    q_lo = {m: np.zeros((t_eval, n_series), dtype=float) for m in model_names if m not in ('naive_7d', 'weekday_ma28')}
    q_hi = {m: np.zeros((t_eval, n_series), dtype=float) for m in model_names if m not in ('naive_7d', 'weekday_ma28')}

    for w_idx, origin in enumerate(origins):
        t0 = time.perf_counter()
        tr_dates = all_dates[:origin]
        w_start = w_idx * horizon

        raw_list, imp_list = [], []
        for k in all_keys:
            yv = series_map[k]['y'][:origin]
            ov = series_map[k]['oos'][:origin]
            hv = series_map[k]['hrs'][:origin]
            wds = [d.weekday() for d in tr_dates]
            rec = lgbm_imp.impute_series(yv, wds, ov, hours_sale=hv)
            raw_list.append({'values': yv, 'dates': tr_dates, 'stockout_hours': ov})
            imp_list.append({'values': yv, 'recovered': rec, 'dates': tr_dates, 'stockout_hours': ov})

        # Fit pooled ML & DL forecasters strictly on 0..origin-1
        lgbm_raw = GlobalLightGBMQuantile(n_estimators=160, lr=0.05, use_recovered=False, seed=42).fit(raw_list, horizon=horizon)
        lgbm_imp_m = GlobalLightGBMQuantile(n_estimators=160, lr=0.05, use_recovered=True, seed=42).fit(imp_list, horizon=horizon)
        xgb_raw = GlobalXGBoostQuantile(n_estimators=140, lr=0.06, use_recovered=False, seed=42).fit(raw_list, horizon=horizon)
        dlinear = PyTorchDLinearQuantile(lookback=28, horizon=horizon, epochs=22, lr=2e-3, batch_size=256, seed=42).fit(raw_list)
        patchtst = PyTorchPatchTSTQuantile(lookback=28, horizon=horizon, epochs=22, lr=2e-3, batch_size=256, seed=42).fit(raw_list)
        gru = PyTorchGRUQuantile(lookback=28, horizon=horizon, epochs=22, lr=2e-3, batch_size=256, seed=42).fit(raw_list)

        # Validation ensemble weights on preceding week [origin-7 : origin] using pre-origin sub-fit at w_idx == 0 (fixed balanced weights or inverse pre-origin error)
        # To remain strictly zero-leakage and consistent across all windows, compute validation weights on last 14 days via holdout sub-split on origin=62
        if w_idx == 0:
            sub_train = [{'values': s['values'][:-7], 'dates': tr_dates[:-7]} for s in raw_list]
            sub_lgb = GlobalLightGBMQuantile(n_estimators=120, lr=0.05, seed=42).fit(sub_train, horizon=7)
            sub_dl = PyTorchDLinearQuantile(lookback=28, horizon=7, epochs=16, lr=2e-3, batch_size=256, seed=42).fit(sub_train)
            sub_xgb = GlobalXGBoostQuantile(n_estimators=100, lr=0.06, seed=42).fit(sub_train, horizon=7)
            e_lgb, e_dl, e_xgb = [], [], []
            for s in raw_list:
                y_sub = s['values'][:-7]
                y_val = s['values'][-7:]
                swd = tr_dates[-7].weekday()
                p_l, _, _ = sub_lgb.predict(y_sub, horizon=7, start_weekday=swd)
                p_d, _, _ = sub_dl.predict(y_sub, horizon=7)
                p_x, _, _ = sub_xgb.predict(y_sub, horizon=7, start_weekday=swd)
                e_lgb.append(float(np.mean(np.abs(y_val - p_l))))
                e_dl.append(float(np.mean(np.abs(y_val - p_d))))
                e_xgb.append(float(np.mean(np.abs(y_val - p_x))))
            inv = np.array([1.0 / (max(1e-6, np.mean(e_lgb)) ** 2),
                            1.0 / (max(1e-6, np.mean(e_dl)) ** 2),
                            1.0 / (max(1e-6, np.mean(e_xgb)) ** 2)])
            ens_weights = (inv / np.sum(inv)).tolist()
            print(f"  Causal pre-test ensemble weights [LGBM, DLinear, XGB]: {[round(w, 4) for w in ens_weights]}", flush=True)

        start_wd = all_dates[origin].weekday()
        for s_idx, k in enumerate(all_keys):
            yv = raw_list[s_idx]['values']
            rec_v = imp_list[s_idx]['recovered']
            y_ev = series_map[k]['y'][origin:origin + horizon]
            o_ev = series_map[k]['oos'][origin:origin + horizon]
            actual_mat[w_start:w_start + horizon, s_idx] = y_ev
            instock_mat[w_start:w_start + horizon, s_idx] = (o_ev <= 0.0)

            preds['naive_7d'][w_start:w_start + horizon, s_idx] = yv[-7:]
            preds['weekday_ma28'][w_start:w_start + horizon, s_idx] = np.mean(
                np.vstack([yv[-28:-21], yv[-21:-14], yv[-14:-7], yv[-7:]]), axis=0,
            )
            p_lgb, l_lgb, h_lgb = lgbm_raw.predict(yv, horizon=horizon, start_weekday=start_wd)
            p_imp, l_imp, h_imp = lgbm_imp_m.predict(rec_v, horizon=horizon, start_weekday=start_wd)
            p_xgb, l_xgb, h_xgb = xgb_raw.predict(yv, horizon=horizon, start_weekday=start_wd)
            p_dl, l_dl, h_dl = dlinear.predict(yv, horizon=horizon)
            p_pt, l_pt, h_pt = patchtst.predict(yv, horizon=horizon)
            p_gru, l_gru, h_gru = gru.predict(yv, horizon=horizon)

            for m_k, (pt, lo, hi) in [
                ('lgbm_raw', (p_lgb, l_lgb, h_lgb)),
                ('lgbm_imputed', (p_imp, l_imp, h_imp)),
                ('xgb_raw', (p_xgb, l_xgb, h_xgb)),
                ('dlinear_torch', (p_dl, l_dl, h_dl)),
                ('patchtst_torch', (p_pt, l_pt, h_pt)),
                ('gru_torch', (p_gru, l_gru, h_gru)),
            ]:
                preds[m_k][w_start:w_start + horizon, s_idx] = pt
                q_lo[m_k][w_start:w_start + horizon, s_idx] = lo
                q_hi[m_k][w_start:w_start + horizon, s_idx] = hi

            w0, w1, w2 = ens_weights
            preds['ml_dl_ensemble'][w_start:w_start + horizon, s_idx] = w0 * p_lgb + w1 * p_dl + w2 * p_xgb
            q_lo['ml_dl_ensemble'][w_start:w_start + horizon, s_idx] = w0 * l_lgb + w1 * l_dl + w2 * l_xgb
            q_hi['ml_dl_ensemble'][w_start:w_start + horizon, s_idx] = w0 * h_lgb + w1 * h_dl + w2 * h_xgb

        print(f"  Window {w_idx + 1}/5 (origin={all_dates[origin]}) completed in {time.perf_counter() - t0:.1f}s", flush=True)

    # Aggregate pooled & per-tier metrics + statistical tests
    key_to_col = {k: i for i, k in enumerate(all_keys)}
    slices = {'pooled_247': list(range(n_series))}
    for tname, tkeys in tier_keys.items():
        slices[tname] = [key_to_col[k] for k in tkeys]

    summary = {'ensemble_weights_lgbm_dlinear_xgb': [round(w, 4) for w in ens_weights], 'cohorts': {}}
    for cname, cols in slices.items():
        a_sub = actual_mat[:, cols]
        in_sub = instock_mat[:, cols]
        c_dict = {
            'n_series': len(cols),
            'n_eval_obs_all': int(a_sub.size),
            'n_eval_obs_instock': int(np.sum(in_sub)),
            'models': {},
            'stat_tests_vs_naive7d': {},
            'stat_tests_vs_weekday_ma28': {},
            'pairwise_vs_ml_dl_ensemble': {},
        }
        naive_sku_mae = np.mean(np.abs(a_sub - preds['naive_7d'][:, cols]), axis=0)
        ma28_sku_mae = np.mean(np.abs(a_sub - preds['weekday_ma28'][:, cols]), axis=0)
        ens_sku_mae = np.mean(np.abs(a_sub - preds['ml_dl_ensemble'][:, cols]), axis=0)
        pvals_raw = {}
        diffs_by_m = {}
        pvals_ma28 = {}
        diffs_ma28 = {}
        pvals_pair = {}
        diffs_pair = {}
        for m in model_names:
            p_sub = preds[m][:, cols]
            lo_sub = q_lo[m][:, cols] if m in q_lo else None
            hi_sub = q_hi[m][:, cols] if m in q_hi else None
            m_all = _metrics(
                a_sub.ravel(), p_sub.ravel(),
                lo_sub.ravel() if lo_sub is not None else None,
                hi_sub.ravel() if hi_sub is not None else None,
            )
            m_all['wape_day_block_bootstrap_95ci'] = _day_block_bootstrap_wape_ci(a_sub, p_sub)
            m_all['cross_series_residual_corr'] = _cross_series_corr(a_sub, p_sub)
            m_in = _metrics(
                a_sub[in_sub], p_sub[in_sub],
                lo_sub[in_sub] if lo_sub is not None else None,
                hi_sub[in_sub] if hi_sub is not None else None,
            )
            c_dict['models'][m] = {'all_days': m_all, 'instock_days': m_in}
            if m != 'naive_7d':
                m_sku_mae = np.mean(np.abs(a_sub - p_sub), axis=0)
                diff = naive_sku_mae - m_sku_mae  # >0 means m beats naive_7d
                _, pv = wilcoxon(diff) if np.any(diff != 0) else (0.0, 1.0)
                pvals_raw[m] = float(pv)
                diffs_by_m[m] = (diff, naive_sku_mae, m_sku_mae)
            if m not in ('naive_7d', 'weekday_ma28'):
                m_sku_mae = np.mean(np.abs(a_sub - p_sub), axis=0)
                diff28 = ma28_sku_mae - m_sku_mae
                _, pv28 = wilcoxon(diff28) if np.any(diff28 != 0) else (0.0, 1.0)
                pvals_ma28[m] = float(pv28)
                diffs_ma28[m] = (diff28, ma28_sku_mae, m_sku_mae)
            if m in ('weekday_ma28', 'lgbm_raw', 'dlinear_torch', 'gru_torch', 'xgb_raw', 'patchtst_torch'):
                m_sku_mae = np.mean(np.abs(a_sub - p_sub), axis=0)
                diff_p = m_sku_mae - ens_sku_mae  # >0 means ensemble beats m
                _, pvp = wilcoxon(diff_p) if np.any(diff_p != 0) else (0.0, 1.0)
                pvals_pair[m] = float(pvp)
                diffs_pair[m] = (diff_p, m_sku_mae, ens_sku_mae, p_sub)
        holm = _holm_adjust(pvals_raw)
        for m, (diff, n_mae, m_mae) in diffs_by_m.items():
            c_dict['stat_tests_vs_naive7d'][m] = {
                'mean_sku_mae_gain': round(float(np.mean(diff)), 4),
                'wilcoxon_p_raw': round(float(pvals_raw[m]), 6),
                'holm_p': holm[m],
                'cohens_dz': _cohens_dz(diff),
                'cliffs_delta': _cliffs_delta(n_mae, m_mae),
            }
        holm28 = _holm_adjust(pvals_ma28)
        for m, (diff28, base_mae, m_mae) in diffs_ma28.items():
            c_dict['stat_tests_vs_weekday_ma28'][m] = {
                'mean_sku_mae_gain': round(float(np.mean(diff28)), 4),
                'wilcoxon_p_raw': round(float(pvals_ma28[m]), 6),
                'holm_p': holm28[m],
                'cohens_dz': _cohens_dz(diff28),
                'cliffs_delta': _cliffs_delta(base_mae, m_mae),
            }
        holm_p = _holm_adjust(pvals_pair)
        ens_sub = preds['ml_dl_ensemble'][:, cols]
        ens_wape = c_dict['models']['ml_dl_ensemble']['all_days']['wape_pct']
        for m, (diff_p, m_mae, e_mae, p_sub) in diffs_pair.items():
            m_wape = c_dict['models'][m]['all_days']['wape_pct']
            c_dict['pairwise_vs_ml_dl_ensemble'][m] = {
                'wape_diff_pp_model_minus_ens': round(float(m_wape - ens_wape), 2),
                'wape_diff_day_block_95ci_pp': _day_block_bootstrap_wape_diff_ci(a_sub, p_sub, ens_sub),
                'mean_sku_mae_gain_ens': round(float(np.mean(diff_p)), 4),
                'wilcoxon_p_raw': round(float(pvals_pair[m]), 6),
                'holm_p': holm_p[m],
                'cohens_dz': _cohens_dz(diff_p),
            }
        summary['cohorts'][cname] = c_dict

    return summary


def main():
    t_start = time.perf_counter()
    tier_keys, series_map, all_dates = load_247_cohort()
    all_keys = [k for tname in ('high_regular_100', 'mid_regular_100', 'intermittent_sparse_47') for k in tier_keys[tname]]
    print(f'Loaded {len(all_keys)} series ({[len(tier_keys[t]) for t in tier_keys]}) over {len(all_dates)} days.', flush=True)

    part_a = run_part_a_imputation(all_keys, series_map, all_dates)
    lgbm_imp = part_a.pop('fitted_lgbm_imputer')
    part_b = run_part_b_forecasting(tier_keys, all_keys, series_map, all_dates, lgbm_imp)

    out_doc = {
        'benchmark': 'ML_DL_Forecasting_and_Causal_Imputation_FreshRetailNet_247',
        'dataset': 'FreshRetailNet-50K (247 stratified series: 100 high, 100 mid, 47 sparse)',
        'runtime_seconds': round(time.perf_counter() - t_start, 2),
        'part_a_censoring_imputation': part_a,
        'part_b_multi_sku_forecasting': part_b,
    }
    out_path = ROOT / 'docs' / 'EXPERIMENT-ML-DL-FORECAST-247.json'
    out_path.write_text(json.dumps(out_doc, ensure_ascii=False, indent=2), encoding='utf-8')
    print(f'Saved {out_path} in {out_doc["runtime_seconds"]}s', flush=True)


if __name__ == '__main__':
    main()
