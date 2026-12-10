"""V10-B Deep Audits for:
1. UCI Online Retail II CLV (exact 4,966 real customers, matching V9 daily-trip cleaning):
   - 95% paired bootstrap CIs (2,000 resamples) for 183-day expected gross spend MAE diff
   - One-time (x=0) vs Repeat (x>=1, 1..3, >=4) cohort split
   - Calibration spend-quartile breakdown (Q1..Q4)
   - 5-subsample (80%) MLE parameter stability for BG/NBD & scale-normalized Gamma-Gamma
2. FreshRetailNet-50K Conformal Prediction (exact unclipped raw quantile bounds):
   - Full W1..W5 window-by-window coverage (all days & in-stock), MPIW, and under/over-miss split
   - Non-Exchangeable Exponentially-Weighted Conformal (NexCP, Barber et al. 2023) with
     decay rho in {0.95, 0.90, 0.85} alongside Strict Split-CQR, Block-Recent2-CQR, and Refit-CQR.
"""
from __future__ import annotations

import json
import math
import sys
import zipfile
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow.parquet as pq
from scipy.stats import spearmanr, wilcoxon
from sklearn.metrics import roc_auc_score

sys.stdout.reconfigure(encoding='utf-8')
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))

from retail_app.customer_clv import (  # noqa: E402
    fit_bgnbd,
    fit_gamma_gamma,
    predict_expected_purchases,
    predict_expected_value,
    predict_p_alive,
)
from retail_app.panel_forecast import GlobalPanelForecaster, _build_window_features  # noqa: E402


def paired_mae_bootstrap(actual: np.ndarray, pred_a: np.ndarray, pred_b: np.ndarray, n_boot: int = 2000, seed: int = 42) -> dict:
    """Paired bootstrap CI for MAE(pred_a) - MAE(pred_b). Negative = pred_a has lower error."""
    ae_a = np.abs(actual - pred_a)
    ae_b = np.abs(actual - pred_b)
    diff = ae_a - ae_b  # negative means pred_a improves on pred_b
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, len(diff), size=(n_boot, len(diff)))
    boot_means = diff[idx].mean(axis=1)
    sd = float(np.std(diff, ddof=1))
    dz = float(-np.mean(diff) / sd) if sd > 1e-12 else 0.0
    nz = diff[np.abs(diff) > 1e-12]
    pval = float(wilcoxon(nz).pvalue) if len(nz) > 5 else 1.0
    mae_a = float(np.mean(ae_a))
    mae_b = float(np.mean(ae_b))
    return {
        'n': int(len(diff)),
        'mae_model': round(mae_a, 2),
        'mae_baseline': round(mae_b, 2),
        'mae_diff_model_minus_base': round(mae_a - mae_b, 2),
        'mae_diff_ci95': [round(float(np.percentile(boot_means, 2.5)), 2), round(float(np.percentile(boot_means, 97.5)), 2)],
        'rel_improvement_pct': round((mae_b - mae_a) / max(mae_b, 1e-9) * 100.0, 2),
        'cohens_dz': round(dz, 4),
        'wilcoxon_p': pval,
    }


def _load_uci_daily_trips() -> tuple[dict[int, list[tuple[date, float]]], date, date]:
    zip_path = ROOT / 'artifacts' / 'external' / 'online-retail-ii.zip'
    with zipfile.ZipFile(zip_path) as zf:
        with zf.open('online_retail_II.xlsx') as f:
            df1 = pd.read_excel(f, sheet_name='Year 2009-2010', engine='openpyxl')
        with zf.open('online_retail_II.xlsx') as f:
            df2 = pd.read_excel(f, sheet_name='Year 2010-2011', engine='openpyxl')

    raw = pd.concat([df1, df2], ignore_index=True).drop_duplicates()
    raw = raw[raw['Customer ID'].notna()].copy()
    inv_str = raw['Invoice'].astype(str).str.strip()
    raw = raw[~inv_str.str.startswith('C')].copy()
    raw = raw[(raw['Quantity'] > 0) & (raw['Price'] > 0)].copy()
    raw['line_total'] = raw['Quantity'].astype(float) * raw['Price'].astype(float)
    raw['order_date'] = pd.to_datetime(raw['InvoiceDate']).dt.date
    raw['cid'] = raw['Customer ID'].astype(int)

    inv_df = raw.groupby(['cid', 'Invoice', 'order_date'], as_index=False)['line_total'].sum()
    hold_end = inv_df['order_date'].max()
    cal_end = hold_end - timedelta(days=183)

    cust_orders: dict[int, list[tuple[date, float]]] = defaultdict(list)
    for row in inv_df.itertuples(index=False):
        cust_orders[int(row.cid)].append((row.order_date, float(row.line_total)))
    return cust_orders, cal_end, hold_end


def run_part_1_uci_clv_deep() -> dict:
    print('=== PART 1: UCI Online Retail II Deep CLV Bootstrap & Cohort Audit ===', flush=True)
    cust_orders, cal_end, hold_end = _load_uci_daily_trips()
    holdout_days = float((hold_end - cal_end).days)  # 183
    prior_start = cal_end - timedelta(days=int(holdout_days))

    rows = []
    for cid, entries in sorted(cust_orders.items()):
        by_day: dict[date, float] = defaultdict(float)
        for d, amt in entries:
            if d <= hold_end and amt > 0:
                by_day[d] += amt
        cal_days = sorted(d for d in by_day if d <= cal_end)
        if not cal_days:
            continue
        T_i = float((cal_end - cal_days[0]).days)
        if T_i <= 0.0:
            continue
        x_i = float(len(cal_days) - 1)
        tx_i = float((cal_days[-1] - cal_days[0]).days) if x_i > 0 else 0.0
        cal_mean_amt = float(np.mean([by_day[d] for d in cal_days]))
        prior_cnt = float(sum(1 for d in cal_days if prior_start < d <= cal_end))
        hold_days_list = [d for d in by_day if cal_end < d <= hold_end]
        hold_cnt = float(len(hold_days_list))
        hold_spend = float(sum(by_day[d] for d in hold_days_list))
        rows.append({
            'cid': cid, 'x': x_i, 'tx': tx_i, 'T': T_i,
            'cal_mean_amt': cal_mean_amt,
            'prior_183_cnt': prior_cnt, 'hold_cnt': hold_cnt, 'hold_spend': hold_spend,
        })

    freq = np.asarray([r['x'] for r in rows], dtype=float)
    rec = np.asarray([r['tx'] for r in rows], dtype=float)
    T_arr = np.asarray([r['T'] for r in rows], dtype=float)
    cal_m = np.asarray([r['cal_mean_amt'] for r in rows], dtype=float)
    prior_183 = np.asarray([r['prior_183_cnt'] for r in rows], dtype=float)
    act_cnt = np.asarray([r['hold_cnt'] for r in rows], dtype=float)
    act_spend = np.asarray([r['hold_spend'] for r in rows], dtype=float)

    # Exact V9 model specification (so overall numbers match V9 Table 3.16 identically)
    bg_p = fit_bgnbd(freq, rec, T_arr, penalizer=0.01)
    pred_y = predict_expected_purchases(bg_p, holdout_days, freq, rec, T_arr)
    p_alive = predict_p_alive(bg_p, freq, rec, T_arr)

    gg_fit_mask = (freq >= 1.0) & (cal_m > 0.0)
    scale_factor = float(np.median(cal_m[gg_fit_mask])) / 100.0
    gg_scaled = fit_gamma_gamma(freq[gg_fit_mask], cal_m[gg_fit_mask] / scale_factor, penalizer=0.01)
    pred_aov = np.where(
        freq >= 1.0,
        predict_expected_value(gg_scaled, np.maximum(freq, 1.0), cal_m / scale_factor) * scale_factor,
        float(np.mean(cal_m[gg_fit_mask])),
    )

    # Exact 183-day expected gross spend predictions
    clv_model = pred_y * pred_aov
    clv_bg_personal_aov = pred_y * cal_m  # ablation: BG/NBD + raw personal AOV (no Gamma-Gamma shrinkage)
    clv_lag_personal = prior_183 * cal_m
    hist_rate = ((freq + 1.0) / np.maximum(T_arr, 1.0)) * holdout_days
    clv_rate_global = hist_rate * float(np.mean(cal_m))

    cohorts = {
        'all_customers': np.ones(len(rows), dtype=bool),
        'one_time_x0': freq == 0,
        'repeat_x_ge_1': freq >= 1,
        'repeat_1_to_3': (freq >= 1) & (freq <= 3),
        'repeat_ge_4': freq >= 4,
    }
    cohort_results = {}
    for cname, mask in cohorts.items():
        y_act = act_spend[mask]
        c_mod = clv_model[mask]
        c_bg_pers = clv_bg_personal_aov[mask]
        c_lag = clv_lag_personal[mask]
        c_rate = clv_rate_global[mask]
        lbl = (act_cnt[mask] > 0).astype(int)
        auc_ey = round(float(roc_auc_score(lbl, pred_y[mask])), 4) if len(np.unique(lbl)) > 1 else None
        auc_pa = round(float(roc_auc_score(lbl, p_alive[mask])), 4) if (cname != 'one_time_x0' and len(np.unique(lbl)) > 1) else None
        cohort_results[cname] = {
            'n': int(np.sum(mask)),
            'active_rate_pct': round(float(np.mean(lbl) * 100.0), 2),
            'auc_expected_purchases': auc_ey,
            'auc_p_alive': auc_pa,
            'clv_vs_lag183_personal': paired_mae_bootstrap(y_act, c_mod, c_lag),
            'clv_vs_rate_global': paired_mae_bootstrap(y_act, c_mod, c_rate),
            'clv_gg_vs_bgnbd_personal_aov': paired_mae_bootstrap(y_act, c_mod, c_bg_pers),
        }
        v_lag = cohort_results[cname]['clv_vs_lag183_personal']
        v_gg = cohort_results[cname]['clv_gg_vs_bgnbd_personal_aov']
        print(
            f"  {cname:16s} (N={v_lag['n']:4d}): CLV={v_lag['mae_model']:6.2f} vs Lag*Pers={v_lag['mae_baseline']:6.2f} "
            f"(diff={v_lag['mae_diff_model_minus_base']:+.2f}, CI95={v_lag['mae_diff_ci95']}, rel={v_lag['rel_improvement_pct']:+.2f}%, p={v_lag['wilcoxon_p']:.3g}) | "
            f"GG_vs_BG*Pers={v_gg['mae_diff_model_minus_base']:+.2f} (CI95={v_gg['mae_diff_ci95']})",
            flush=True,
        )

    # Spend quartiles on calibration average order value
    q_edges = np.quantile(cal_m, [0.0, 0.25, 0.50, 0.75, 1.0])
    spend_quartiles = []
    for qi in range(4):
        lo, hi = q_edges[qi], q_edges[qi + 1]
        m = (cal_m >= lo) & (cal_m <= hi if qi == 3 else cal_m < hi)
        spend_quartiles.append({
            'quartile': f'Spend_Q{qi + 1}',
            'cal_mean_gbp_range': [round(float(lo), 1), round(float(hi), 1)],
            'vs_lag183_personal': paired_mae_bootstrap(act_spend[m], clv_model[m], clv_lag_personal[m]),
            'gg_vs_bgnbd_personal_aov': paired_mae_bootstrap(act_spend[m], clv_model[m], clv_bg_personal_aov[m]),
        })

    # 5-subsample (80%) MLE parameter stability
    rng = np.random.default_rng(2026)
    bg_boot, gg_boot = [], []
    n_tot = len(rows)
    for _ in range(5):
        sub = rng.choice(n_tot, size=int(0.8 * n_tot), replace=False)
        bp = fit_bgnbd(freq[sub], rec[sub], T_arr[sub], penalizer=0.01)
        bg_boot.append({'r': bp['r'], 'alpha': bp['alpha'], 'a': bp['a'], 'b': bp['b']})
        sub_rep = sub[(freq[sub] >= 1.0) & (cal_m[sub] > 0.0)]
        sf = float(np.median(cal_m[sub_rep])) / 100.0
        gp = fit_gamma_gamma(freq[sub_rep], cal_m[sub_rep] / sf, penalizer=0.01)
        gg_boot.append({'p': gp['p'], 'q': gp['q'], 'v_gbp': gp['v'] * sf})

    mle_stability = {
        'bgnbd_full': {'r': round(bg_p['r'], 4), 'alpha': round(bg_p['alpha'], 4), 'a': round(bg_p['a'], 4), 'b': round(bg_p['b'], 4)},
        'bgnbd_5sub80_sd': {k: round(float(np.std([x[k] for x in bg_boot], ddof=1)), 4) for k in ('r', 'alpha', 'a', 'b')},
        'gg_full_scale_norm': {
            'scale_divisor_gbp': round(scale_factor, 2),
            'p': round(gg_scaled['p'], 4),
            'q': round(gg_scaled['q'], 4),
            'v_gbp': round(gg_scaled['v'] * scale_factor, 2),
        },
        'gg_5sub80_sd': {k: round(float(np.std([x[k] for x in gg_boot], ddof=1)), 4) for k in ('p', 'q', 'v_gbp')},
        'freq_monetary_spearman_r': round(float(spearmanr(freq[gg_fit_mask], cal_m[gg_fit_mask]).statistic), 4),
    }
    print(f"  MLE stability BG/NBD SD: {mle_stability['bgnbd_5sub80_sd']} | GG SD: {mle_stability['gg_5sub80_sd']}", flush=True)

    return {
        'metric_definition': '183-day expected gross spend (GBP, undiscounted, gross invoice value without COGS margin)',
        'customers_evaluated': int(len(rows)),
        'cohorts': cohort_results,
        'spend_quartiles': spend_quartiles,
        'mle_stability': mle_stability,
    }


def _weighted_quantile(scores: np.ndarray, weights: np.ndarray, q_level: float) -> float:
    """Weighted conformal quantile per Barber et al. (2023) NexCP:
    inf { e : sum_{i: E_i <= e} w_i >= q_level * (sum w_i + 1) } with w_{n+1}=1.
    """
    order = np.argsort(scores)
    s_sorted = scores[order]
    w_sorted = weights[order]
    w_norm = w_sorted / (np.sum(w_sorted) + 1.0)
    cdf = np.cumsum(w_norm)
    idx = int(np.searchsorted(cdf, q_level, side='left'))
    if idx >= len(s_sorted):
        return float(s_sorted[-1])
    return float(s_sorted[idx])


def run_part_2_conformal_nexcp_windows() -> dict:
    print('\n=== PART 2: Conformal Window-by-Window (W1..W5) & Weighted NexCP (Barber et al., 2023) ===', flush=True)
    cols = ['store_id', 'product_id', 'dt', 'sale_amount', 'stock_hour6_22_cnt']
    tr = pq.read_table(ROOT / 'artifacts/external/freshretailnet-50k/train.parquet', columns=cols)
    ev = pq.read_table(ROOT / 'artifacts/external/freshretailnet-50k/eval.parquet', columns=cols)

    tr_s = tr['store_id'].to_pylist()
    tr_p = tr['product_id'].to_pylist()
    tr_dt = [date.fromisoformat(str(x)[:10]) for x in tr['dt'].to_pylist()]
    tr_y = tr['sale_amount'].to_pylist()
    tr_o = tr['stock_hour6_22_cnt'].to_pylist()

    all_tr_dates = sorted(set(tr_dt))
    day62 = all_tr_dates[61]
    tot_62 = defaultdict(float)
    for s, p, d, y in zip(tr_s, tr_p, tr_dt, tr_y):
        if d <= day62:
            tot_62[(int(s), int(p))] += float(y)
    top50 = sorted(tot_62.keys(), key=lambda k: (-tot_62[k], k[0], k[1]))[:50]
    top_set = set(top50)

    smap = {k: {} for k in top50}
    for s, p, d, y, o in zip(tr_s, tr_p, tr_dt, tr_y, tr_o):
        key = (int(s), int(p))
        if key in top_set:
            smap[key][d] = (float(y), float(o))
    for s, p, d, y, o in zip(
        ev['store_id'].to_pylist(), ev['product_id'].to_pylist(),
        [date.fromisoformat(str(x)[:10]) for x in ev['dt'].to_pylist()],
        ev['sale_amount'].to_pylist(), ev['stock_hour6_22_cnt'].to_pylist(),
    ):
        key = (int(s), int(p))
        if key in top_set:
            smap[key][d] = (float(y), float(o))

    all_dates = sorted(next(iter(smap.values())).keys())
    origins = [62, 69, 76, 83, 90]

    methods = ['strict_split_cqr', 'block_recent2_cqr', 'nexcp_rho_095', 'nexcp_rho_090', 'nexcp_rho_085', 'refit_cqr']
    per_win = {m: [] for m in methods}
    hist_blocks: list[np.ndarray] = []

    for w_i, tr_len in enumerate(origins, start=1):
        tr_dates = all_dates[:tr_len]
        ev_dates = all_dates[tr_len:tr_len + 7]
        raw_series = [
            {
                'values': [smap[k][d][0] for d in tr_dates],
                'dates': tr_dates,
                'stockout_hours': [smap[k][d][1] for d in tr_dates],
            }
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

        y_all, oos_all = [], []
        lo_strict_all, hi_strict_all = [], []
        lo_refit_all, hi_refit_all = [], []
        raw_lo_all, raw_hi_all, scale_all = [], [], []

        for idx, k in enumerate(top50):
            tr_y_k = np.asarray(raw_series[idx]['values'], dtype=float)
            tr_o_k = np.asarray(raw_series[idx]['stockout_hours'], dtype=float)
            _, lo_s, hi_s = m_strict.predict(tr_y_k, tr_dates, horizon=7, stockout_hours=tr_o_k, return_intervals=True)
            _, lo_r, hi_r = m_refit.predict(tr_y_k, tr_dates, horizon=7, stockout_hours=tr_o_k, return_intervals=True)

            # Exact unclipped raw quantile bounds directly from m_strict's split-trained quantile models
            L_k = m_strict._causal_scale(tr_y_k, len(tr_y_k))
            X_pred = np.asarray(
                [_build_window_features(tr_y_k, tr_dates, len(tr_y_k), h, L_k, stockout_flags=tr_o_k) for h in range(1, 8)],
                dtype=np.float32,
            )
            q_lo_raw = m_strict.low_model_.predict(X_pred)
            q_hi_raw = m_strict.high_model_.predict(X_pred)

            ev_y_k = [smap[k][d][0] for d in ev_dates]
            ev_o_k = [smap[k][d][1] for d in ev_dates]
            y_all.extend(ev_y_k)
            oos_all.extend(ev_o_k)
            lo_strict_all.extend(lo_s.tolist())
            hi_strict_all.extend(hi_s.tolist())
            lo_refit_all.extend(lo_r.tolist())
            hi_refit_all.extend(hi_r.tolist())
            raw_lo_all.extend(q_lo_raw.tolist())
            raw_hi_all.extend(q_hi_raw.tolist())
            scale_all.extend([L_k] * 7)

        y_arr = np.asarray(y_all, dtype=float)
        in_stock = np.asarray(oos_all, dtype=float) == 0.0
        sc_arr = np.asarray(scale_all, dtype=float)
        rlo_arr = np.asarray(raw_lo_all, dtype=float)
        rhi_arr = np.asarray(raw_hi_all, dtype=float)

        def _metrics(lo_a, hi_a):
            lo_a = np.asarray(lo_a, dtype=float)
            hi_a = np.asarray(hi_a, dtype=float)
            cov = (y_arr >= lo_a) & (y_arr <= hi_a)
            return {
                'window': f'W{w_i}',
                'dates': f'{ev_dates[0]}..{ev_dates[-1]}',
                'coverage_all_pct': round(float(np.mean(cov) * 100.0), 2),
                'coverage_instock_pct': round(float(np.mean(cov[in_stock]) * 100.0), 2),
                'mpiw': round(float(np.mean(hi_a - lo_a)), 2),
                'under_miss_pct': round(float(np.mean(y_arr < lo_a) * 100.0), 2),
                'over_miss_pct': round(float(np.mean(y_arr > hi_a) * 100.0), 2),
            }

        per_win['strict_split_cqr'].append(_metrics(lo_strict_all, hi_strict_all))
        per_win['refit_cqr'].append(_metrics(lo_refit_all, hi_refit_all))

        if not hist_blocks:
            for mname in ('block_recent2_cqr', 'nexcp_rho_095', 'nexcp_rho_090', 'nexcp_rho_085'):
                per_win[mname].append(_metrics(lo_strict_all, hi_strict_all))
        else:
            rec2 = np.concatenate(hist_blocks[-2:])
            k_q = min(len(rec2), int(math.ceil((len(rec2) + 1) * 0.90)))
            q_b2 = float(np.sort(rec2)[k_q - 1])
            per_win['block_recent2_cqr'].append(
                _metrics(np.maximum(0.0, sc_arr * (rlo_arr - q_b2)), np.maximum(0.0, sc_arr * (rhi_arr + q_b2)))
            )
            for rho, mname in [(0.95, 'nexcp_rho_095'), (0.90, 'nexcp_rho_090'), (0.85, 'nexcp_rho_085')]:
                all_sc, all_wt = [], []
                n_blk = len(hist_blocks)
                for b_idx, blk_scores in enumerate(hist_blocks):
                    age_weeks = n_blk - b_idx  # 1 = most recent realized week
                    w_val = rho ** (age_weeks * 2.0)  # exponential decay across past weekly blocks
                    all_sc.append(blk_scores)
                    all_wt.append(np.full(len(blk_scores), w_val, dtype=float))
                q_nx = _weighted_quantile(np.concatenate(all_sc), np.concatenate(all_wt), 0.90)
                per_win[mname].append(
                    _metrics(np.maximum(0.0, sc_arr * (rlo_arr - q_nx)), np.maximum(0.0, sc_arr * (rhi_arr + q_nx)))
                )

        # Strictly causal archival of W_i's realized nonconformity scores for future windows W_{i+1}..W_5
        cur_scores = np.maximum(rlo_arr - (y_arr / sc_arr), (y_arr / sc_arr) - rhi_arr)
        hist_blocks.append(cur_scores)

    summary = {}
    for mname in methods:
        ws = per_win[mname]
        w25 = ws[1:]
        summary[mname] = {
            'windows': ws,
            'mean_cov_all_pct': round(float(np.mean([x['coverage_all_pct'] for x in ws])), 2),
            'sd_cov_all_pct': round(float(np.std([x['coverage_all_pct'] for x in ws], ddof=1)), 2),
            'mean_cov_instock_pct': round(float(np.mean([x['coverage_instock_pct'] for x in ws])), 2),
            'mean_mpiw': round(float(np.mean([x['mpiw'] for x in ws])), 2),
            'w2_w5_mean_cov_all_pct': round(float(np.mean([x['coverage_all_pct'] for x in w25])), 2),
            'w2_w5_mean_cov_instock_pct': round(float(np.mean([x['coverage_instock_pct'] for x in w25])), 2),
            'w3_cov_all_pct': ws[2]['coverage_all_pct'],
            'w3_mpiw': ws[2]['mpiw'],
        }
        s = summary[mname]
        print(
            f"  {mname:20s}: all={s['mean_cov_all_pct']:5.2f}% +- {s['sd_cov_all_pct']:5.2f}% "
            f"| instock={s['mean_cov_instock_pct']:5.2f}% | W2-W5={s['w2_w5_mean_cov_all_pct']:5.2f}% "
            f"| W3={s['w3_cov_all_pct']:5.2f}% (MPIW={s['mean_mpiw']:.2f})",
            flush=True,
        )

    return summary


def main() -> None:
    p1 = run_part_1_uci_clv_deep()
    p2 = run_part_2_conformal_nexcp_windows()
    out = {
        'experiment': 'V10-B UCI CLV Deep Cohort/Bootstrap Audit & Conformal W1-W5 / NexCP Comparison',
        'generated_at': datetime.now(timezone.utc).isoformat(),
        'part_1_uci_clv_deep': p1,
        'part_2_conformal_w1_w5_and_nexcp': p2,
    }
    out_path = ROOT / 'docs' / 'EXPERIMENT-CLV-CONFORMAL-DEEP-V10.json'
    out_path.write_text(json.dumps(out, indent=2, ensure_ascii=False), encoding='utf-8')
    print(f'\nSaved {out_path} ({out_path.stat().st_size:,} bytes).', flush=True)


if __name__ == '__main__':
    main()
