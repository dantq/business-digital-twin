"""Out-of-sample calibration, cohort error, and baseline comparison audit for BG/NBD and Gamma-Gamma.

Reproduces the exact 183-day holdout splits used in the thesis:
- BG/NBD: calibration <= 2026-05-31, holdout 2026-06-01..2026-11-30 (19,999 customers with T_i > 0)
- Gamma-Gamma: calibration <= 2026-06-07, holdout 2026-06-08..2026-12-07 (12,316 customers with holdout orders)

Computes MAE, RMSE, Bias (using thesis sign convention (y - y_hat) / y), quartile cohort calibration,
simple baselines (historical purchase rate, prior 183-day lag, personal mean, global mean),
and paired Wilcoxon signed-rank tests.
"""

from __future__ import annotations

import json
import os
import sys
from collections import defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path

import numpy as np
import psycopg
from scipy.stats import wilcoxon

sys.stdout.reconfigure(encoding='utf-8')
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))

for _line in (ROOT / '.env').read_text(encoding='utf-8-sig').splitlines():
    if _line.strip() and not _line.lstrip().startswith('#') and '=' in _line:
        _k, _v = _line.split('=', 1)
        os.environ.setdefault(_k.strip(), _v)

from retail_app.customer_clv import (  # noqa: E402
    fit_bgnbd,
    fit_gamma_gamma,
    predict_expected_purchases,
    predict_expected_value,
    predict_p_alive,
)


def _metrics(actual: np.ndarray, pred: np.ndarray) -> dict[str, float]:
    diff = actual - pred
    mae = float(np.mean(np.abs(diff)))
    rmse = float(np.sqrt(np.mean(diff ** 2)))
    sum_act = float(np.sum(actual))
    sum_pred = float(np.sum(pred))
    bias_pct = ((sum_act - sum_pred) / sum_act * 100.0) if sum_act > 0 else 0.0
    corr = float(np.corrcoef(actual, pred)[0, 1]) if np.std(actual) > 0 and np.std(pred) > 0 else 0.0
    return {
        'mae': round(mae, 4),
        'rmse': round(rmse, 4),
        'bias_pct': round(bias_pct, 2),
        'pearson_r': round(corr, 4),
        'mean_actual': round(float(np.mean(actual)), 4),
        'mean_pred': round(float(np.mean(pred)), 4),
        'sum_actual': round(sum_act, 2),
        'sum_pred': round(sum_pred, 2),
    }


def _wilcoxon_abs_err(actual: np.ndarray, pred_model: np.ndarray, pred_base: np.ndarray) -> dict[str, float]:
    err_diff = np.abs(actual - pred_base) - np.abs(actual - pred_model)
    nz = err_diff[np.abs(err_diff) > 1e-12]
    if len(nz) == 0:
        return {'p_value': 1.0, 'median_ae_reduction': 0.0, 'mean_ae_reduction': 0.0, 'win_rate_pct': 0.0}
    stat, pval = wilcoxon(nz)
    return {
        'statistic': float(stat),
        'p_value': float(pval),
        'median_ae_reduction': round(float(np.median(err_diff)), 4),
        'mean_ae_reduction': round(float(np.mean(err_diff)), 4),
        'win_rate_pct': round(float(np.mean(err_diff > 0) * 100.0), 2),
    }


def audit_bgnbd() -> dict:
    cal_end = date(2026, 5, 31)
    hold_end = date(2026, 11, 30)
    prior_start = cal_end - timedelta(days=183)
    holdout_days = float((hold_end - cal_end).days)  # 183.0

    with psycopg.connect('', dbname='twin', autocommit=True) as conn:
        with conn.transaction():
            conn.execute('SET TRANSACTION READ ONLY')
            conn.execute('SET LOCAL ROLE retail_dashboard_reader')
            conn.execute("SET LOCAL TIME ZONE 'Asia/Ho_Chi_Minh'")
            cust_rows = conn.execute(
                "SELECT o.customer_id, (e.occurred_at AT TIME ZONE 'Asia/Ho_Chi_Minh')::date AS d "
                "FROM sales.orders o JOIN sales.invoices i ON i.order_id = o.id JOIN simulation.events e ON e.id = i.id "
                "WHERE o.customer_id > 0"
            ).fetchall()

    by_cust: dict[int, list[date]] = defaultdict(list)
    for cid, d in cust_rows:
        if d <= hold_end:
            by_cust[int(cid)].append(d)

    cal_freq, cal_rec, cal_T, act_holdout, base_hist_rate, base_lag183 = [], [], [], [], [], []
    for days in by_cust.values():
        cal_days = sorted({d for d in days if d <= cal_end})
        if not cal_days:
            continue
        first_day = cal_days[0]
        last_cal = cal_days[-1]
        T_i = float((cal_end - first_day).days)
        if T_i <= 0.0:
            continue
        x_i = float(len(cal_days) - 1)
        tx_i = float((last_cal - first_day).days) if x_i > 0 else 0.0
        hold_cnt = float(len({d for d in days if cal_end < d <= hold_end}))
        prior_cnt = float(len({d for d in cal_days if prior_start < d <= cal_end}))
        cal_freq.append(x_i)
        cal_rec.append(tx_i)
        cal_T.append(T_i)
        act_holdout.append(hold_cnt)
        # Baseline 1: naive historical repeat-rate extrapolation (x_i / T_i) * 183
        base_hist_rate.append((x_i / T_i) * holdout_days)
        # Baseline 2: naive prior-183-day seasonal/lag persistence
        base_lag183.append(prior_cnt)

    freq = np.asarray(cal_freq, dtype=float)
    rec = np.asarray(cal_rec, dtype=float)
    T_arr = np.asarray(cal_T, dtype=float)
    actual = np.asarray(act_holdout, dtype=float)
    pred_hist = np.asarray(base_hist_rate, dtype=float)
    pred_lag = np.asarray(base_lag183, dtype=float)

    params = fit_bgnbd(freq, rec, T_arr, penalizer=0.01)
    pred_bg = predict_expected_purchases(params, holdout_days, freq, rec, T_arr)
    p_alive = predict_p_alive(params, freq, rec, T_arr)
    pred_global_mean = np.full_like(actual, float(np.mean(pred_lag)))

    # Cohort calibration by 4 equal quartiles of P(alive)
    order_idx = np.argsort(p_alive)
    splits = np.array_split(order_idx, 4)
    cohorts = []
    for qi, idxs in enumerate(splits, start=1):
        a_q = actual[idxs]
        p_q = pred_bg[idxs]
        h_q = pred_hist[idxs]
        l_q = pred_lag[idxs]
        cohorts.append({
            'quartile': f'Q{qi}',
            'n_customers': int(len(idxs)),
            'p_alive_mean': round(float(np.mean(p_alive[idxs])), 4),
            'bgnbd': _metrics(a_q, p_q),
            'naive_hist_rate_mae': round(float(np.mean(np.abs(a_q - h_q))), 4),
            'naive_lag183_mae': round(float(np.mean(np.abs(a_q - l_q))), 4),
        })

    return {
        'calibration_end': str(cal_end),
        'holdout_end': str(hold_end),
        'holdout_days': int(holdout_days),
        'customers_evaluated': int(len(actual)),
        'params': {k: round(float(v), 4) if isinstance(v, (int, float)) else v for k, v in params.items()},
        'models': {
            'bgnbd': _metrics(actual, pred_bg),
            'baseline_historical_rate': _metrics(actual, pred_hist),
            'baseline_prior_183d_lag': _metrics(actual, pred_lag),
            'baseline_global_mean': _metrics(actual, pred_global_mean),
        },
        'wilcoxon_bgnbd_vs_historical_rate': _wilcoxon_abs_err(actual, pred_bg, pred_hist),
        'wilcoxon_bgnbd_vs_prior_183d_lag': _wilcoxon_abs_err(actual, pred_bg, pred_lag),
        'cohorts_by_p_alive_quartile': cohorts,
    }


def audit_gamma_gamma() -> dict:
    cal_end = date(2026, 6, 7)
    hold_end = date(2026, 12, 7)

    with psycopg.connect('', dbname='twin', autocommit=True) as conn:
        with conn.transaction():
            conn.execute('SET TRANSACTION READ ONLY')
            conn.execute('SET LOCAL ROLE retail_dashboard_reader')
            conn.execute("SET LOCAL TIME ZONE 'Asia/Ho_Chi_Minh'")
            rows = conn.execute(
                """
                WITH inv AS (
                    SELECT o.customer_id,
                           (e.occurred_at AT TIME ZONE 'Asia/Ho_Chi_Minh')::date AS d,
                           (i.net - COALESCE(r.net, 0))::float8 AS spend
                    FROM sales.invoices i
                    JOIN sales.orders o ON o.id = i.order_id
                    JOIN simulation.events e ON e.id = i.id
                    LEFT JOIN (SELECT invoice_id, SUM(net) AS net FROM sales.returns GROUP BY invoice_id) r
                      ON r.invoice_id = i.id
                    WHERE o.customer_id IS NOT NULL AND o.customer_id > 0
                )
                SELECT customer_id,
                       COUNT(*) FILTER (WHERE d <= %s AND spend > 0) AS cal_cnt,
                       AVG(spend) FILTER (WHERE d <= %s AND spend > 0) AS cal_mean,
                       COUNT(*) FILTER (WHERE d > %s AND d <= %s AND spend > 0) AS hold_cnt,
                       AVG(spend) FILTER (WHERE d > %s AND d <= %s AND spend > 0) AS hold_mean
                FROM inv
                GROUP BY customer_id
                """,
                (cal_end, cal_end, cal_end, hold_end, cal_end, hold_end),
            ).fetchall()

    cal_f = np.array([r[1] for r in rows if r[1] >= 1 and r[2] is not None and r[2] > 0], dtype=float)
    cal_m = np.array([r[2] for r in rows if r[1] >= 1 and r[2] is not None and r[2] > 0], dtype=float)
    gg = fit_gamma_gamma(cal_f, cal_m, penalizer=0.01)

    eval_rows = [
        r for r in rows
        if r[1] >= 1 and r[2] is not None and r[2] > 0 and r[3] >= 1 and r[4] is not None and r[4] > 0
    ]
    ef = np.array([r[1] for r in eval_rows], dtype=float)
    em = np.array([r[2] for r in eval_rows], dtype=float)
    actual = np.array([r[4] for r in eval_rows], dtype=float)
    pred_gg = predict_expected_value(gg, ef, em)
    pop_mean = float(np.mean(cal_m))
    pred_global = np.full_like(actual, pop_mean)

    # Quartiles by calibration AOV
    order_idx = np.argsort(em)
    splits = np.array_split(order_idx, 4)
    cohorts_aov = []
    for qi, idxs in enumerate(splits, start=1):
        a_q = actual[idxs]
        p_q = pred_gg[idxs]
        m_q = em[idxs]
        cohorts_aov.append({
            'quartile': f'Q{qi}',
            'n_customers': int(len(idxs)),
            'cal_mean_aov_vnd': round(float(np.mean(m_q)), 2),
            'gamma_gamma': _metrics(a_q, p_q),
            'personal_mean_mae_vnd': round(float(np.mean(np.abs(a_q - m_q))), 2),
            'global_mean_mae_vnd': round(float(np.mean(np.abs(a_q - pop_mean))), 2),
        })

    # Frequency tiers
    tiers = []
    for label, mask in [
        ('low_freq_le_20', ef <= 20),
        ('mid_freq_21_60', (ef > 20) & (ef <= 60)),
        ('high_freq_gt_60', ef > 60),
    ]:
        if int(np.sum(mask)) == 0:
            continue
        a_t = actual[mask]
        p_t = pred_gg[mask]
        m_t = em[mask]
        tiers.append({
            'tier': label,
            'n_customers': int(np.sum(mask)),
            'median_cal_orders': round(float(np.median(ef[mask])), 1),
            'gg_mae_vnd': round(float(np.mean(np.abs(a_t - p_t))), 2),
            'personal_mean_mae_vnd': round(float(np.mean(np.abs(a_t - m_t))), 2),
            'mae_diff_vnd': round(float(np.mean(np.abs(a_t - m_t)) - np.mean(np.abs(a_t - p_t))), 2),
        })

    return {
        'calibration_end': str(cal_end),
        'holdout_end': str(hold_end),
        'holdout_days': 183,
        'customers_fitted': int(len(cal_f)),
        'customers_evaluated': int(len(actual)),
        'calibration_orders_quantiles': {
            'min': int(np.min(ef)),
            'p10': float(np.percentile(ef, 10)),
            'median': float(np.median(ef)),
            'p90': float(np.percentile(ef, 90)),
            'max': int(np.max(ef)),
        },
        'params': {
            'p': round(gg['p'], 4),
            'q': round(gg['q'], 4),
            'gamma': round(gg['v'], 2),
            'converged': gg['converged'],
        },
        'models': {
            'gamma_gamma': _metrics(actual, pred_gg),
            'baseline_personal_mean': _metrics(actual, em),
            'baseline_global_mean': _metrics(actual, pred_global),
        },
        'wilcoxon_gg_vs_personal_mean': _wilcoxon_abs_err(actual, pred_gg, em),
        'wilcoxon_gg_vs_global_mean': _wilcoxon_abs_err(actual, pred_gg, pred_global),
        'cohorts_by_aov_quartile': cohorts_aov,
        'cohorts_by_frequency_tier': tiers,
    }


def main() -> None:
    report = {
        'generated_at': datetime.now().isoformat(timespec='seconds'),
        'bgnbd_183d_calibration_audit': audit_bgnbd(),
        'gamma_gamma_183d_calibration_audit': audit_gamma_gamma(),
    }
    out_path = ROOT / 'docs' / 'EXPERIMENT-CLV-CALIBRATION-AUDIT.json'
    out_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding='utf-8')
    print(f'Wrote {out_path}')
    print(json.dumps(report, indent=2, ensure_ascii=False))


if __name__ == '__main__':
    main()
