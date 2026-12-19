"""ML & Deep Learning CLV Benchmark on Real UCI Online Retail II & Internal Twin Ledger.

Evaluates strictly without temporal leakage:
  - Inner training cut: inner_cal_end = cal_end - 183d -> cal_end (labels strictly <= cal_end)
  - Untouched holdout:  (cal_end, hold_end] = 183 days
Models compared:
  - Heuristic Baseline (recency rule + prior-183d count + personal historical mean AOV)
  - Linear Baseline (L2 Logistic Classifier + Ridge Regressor)
  - LightGBMCLV (Tree-based Churn Classifier + L1 Order/Spend Regressors)
  - XGBoostCLV (XGBoost Churn Classifier + L1 Order/Spend Regressors)
  - PyTorchResNetCLV (Tabular Residual Network with LayerNorm + SiLU)

Also fits & exports 90-day LightGBMCLV (`artifacts/ml/lgbm_clv_model.pkl`) for production snapshots.
"""
from __future__ import annotations

import json
import os
import pickle
import sys
import time
import zipfile
from collections import defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
import psycopg
import torch
from scipy.stats import spearmanr, wilcoxon
from sklearn.linear_model import LogisticRegression, Ridge
from sklearn.metrics import average_precision_score, brier_score_loss, roc_auc_score
from sklearn.preprocessing import StandardScaler

torch.set_num_threads(min(8, torch.get_num_threads() or 8))
sys.stdout.reconfigure(encoding='utf-8')

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))

for _line in (ROOT / '.env').read_text(encoding='utf-8-sig').splitlines():
    if '=' in _line and not _line.strip().startswith('#'):
        _k, _v = _line.split('=', 1)
        os.environ.setdefault(_k.strip(), _v.strip())

from retail_app.customer_clv import (  # noqa: E402
    LightGBMCLV,
    PyTorchResNetCLV,
    XGBoostCLV,
    build_clv_features,
)


def _cohens_dz(diff: np.ndarray) -> float:
    sd = float(np.std(diff, ddof=1))
    return round(float(np.mean(diff) / sd), 4) if sd > 1e-12 else 0.0


def _holm_adjust(pvals: dict[str, float]) -> dict[str, float]:
    items = sorted(pvals.items(), key=lambda kv: kv[1])
    m = len(items)
    out = {}
    rmax = 0.0
    for r, (k, p) in enumerate(items):
        rmax = max(rmax, min(1.0, p * (m - r)))
        out[k] = round(float(rmax), 6)
    return out


def _reg_metrics(y_true: np.ndarray, y_pred: np.ndarray) -> dict:
    diff = y_true - y_pred
    sp = spearmanr(y_true, y_pred).statistic
    sp_val = float(sp) if (sp is not None and np.isfinite(sp)) else 0.0
    return {
        'mae': round(float(np.mean(np.abs(diff))), 4),
        'rmse': round(float(np.sqrt(np.mean(diff ** 2))), 4),
        'bias_pct': round(float(np.sum(diff) / max(1e-9, np.sum(y_true)) * 100.0), 2),
        'spearman_r': round(sp_val, 4),
    }


def _cls_metrics(y_bin: np.ndarray, probs: np.ndarray, *, with_ci: bool = False, n_boot: int = 1000, seed: int = 42) -> dict:
    p_clip = np.clip(probs, 1e-6, 1.0 - 1e-6)
    auc = float(roc_auc_score(y_bin, p_clip)) if len(np.unique(y_bin)) >= 2 else 0.5
    pr_auc = float(average_precision_score(y_bin, p_clip)) if len(np.unique(y_bin)) >= 2 else float(np.mean(y_bin))
    brier = float(brier_score_loss(y_bin, p_clip))
    out = {
        'roc_auc': round(auc, 4),
        'pr_auc': round(pr_auc, 4),
        'brier_score': round(brier, 4),
    }
    if with_ci and len(y_bin) >= 20 and len(np.unique(y_bin)) >= 2:
        rng = np.random.default_rng(seed)
        n = len(y_bin)
        aucs, prs, brs = [], [], []
        for _ in range(n_boot):
            idx = rng.integers(0, n, size=n)
            yb = y_bin[idx]
            if len(np.unique(yb)) < 2:
                continue
            pb = p_clip[idx]
            aucs.append(float(roc_auc_score(yb, pb)))
            prs.append(float(average_precision_score(yb, pb)))
            brs.append(float(brier_score_loss(yb, pb)))
        if aucs:
            out['roc_auc_95ci'] = [round(float(x), 4) for x in np.percentile(aucs, [2.5, 97.5])]
            out['pr_auc_95ci'] = [round(float(x), 4) for x in np.percentile(prs, [2.5, 97.5])]
            out['brier_95ci'] = [round(float(x), 4) for x in np.percentile(brs, [2.5, 97.5])]
    return out


def _paired_auc_diff_ci(y_bin: np.ndarray, p_a: np.ndarray, p_b: np.ndarray, n_boot: int = 1000, seed: int = 42) -> dict:
    """Paired bootstrap CI and two-sided p-value for AUC(a) - AUC(b)."""
    pa = np.clip(p_a, 1e-6, 1.0 - 1e-6)
    pb = np.clip(p_b, 1e-6, 1.0 - 1e-6)
    diff_obs = float(roc_auc_score(y_bin, pa) - roc_auc_score(y_bin, pb))
    rng = np.random.default_rng(seed)
    n = len(y_bin)
    diffs = []
    for _ in range(n_boot):
        idx = rng.integers(0, n, size=n)
        yb = y_bin[idx]
        if len(np.unique(yb)) < 2:
            continue
        diffs.append(float(roc_auc_score(yb, pa[idx]) - roc_auc_score(yb, pb[idx])))
    arr = np.asarray(diffs, dtype=float)
    lo, hi = np.percentile(arr, [2.5, 97.5])
    p_boot = 2.0 * min(float(np.mean(arr <= 0.0)), float(np.mean(arr >= 0.0)))
    return {
        'auc_diff': round(diff_obs, 4),
        'ci95': [round(float(lo), 4), round(float(hi), 4)],
        'bootstrap_p': round(min(1.0, p_boot), 4),
    }


def _eval_ml_dl_clv(
    cust_orders: dict[int, list[tuple[date, float]]],
    cal_end: date,
    hold_end: date,
    currency: str,
) -> dict:
    hold_days = int((hold_end - cal_end).days)
    inner_end = cal_end - timedelta(days=hold_days)

    tr_f, tr_tx, tr_T, tr_m, tr_rec_ord, tr_y_ord, tr_y_mon, tr_y_spend = [], [], [], [], [], [], [], []
    ev_f, ev_tx, ev_T, ev_m, ev_prior_ord, ev_gap = [], [], [], [], [], []
    ev_y_ord, ev_y_mon, ev_y_spend = [], [], []
    inner_prior_start = inner_end - timedelta(days=hold_days)

    for cid, entries in sorted(cust_orders.items()):
        by_day: dict[date, float] = defaultdict(float)
        for d, amt in entries:
            if d <= hold_end and amt > 0:
                by_day[d] += float(amt)
        if not by_day:
            continue

        # Inner supervised training row strictly <= cal_end
        in_cal = sorted(d for d in by_day if d <= inner_end)
        if in_cal:
            Ts = float((inner_end - in_cal[0]).days)
            if Ts > 0.0:
                xs = float(len(in_cal) - 1)
                txs = float((in_cal[-1] - in_cal[0]).days) if xs > 0 else 0.0
                ms = float(np.mean([by_day[d] for d in in_cal]))
                in_hold = sorted(d for d in by_day if inner_end < d <= cal_end)
                in_prior = float(sum(1 for d in in_cal if inner_prior_start < d <= inner_end))
                y_ord = float(len(in_hold))
                y_sp = float(sum(by_day[d] for d in in_hold))
                y_mn = float(y_sp / y_ord) if y_ord > 0 else 0.0
                tr_f.append(xs)
                tr_tx.append(txs)
                tr_T.append(Ts)
                tr_m.append(ms)
                tr_rec_ord.append(in_prior)
                tr_y_ord.append(y_ord)
                tr_y_mon.append(y_mn)
                tr_y_spend.append(y_sp)

        # Evaluation row at cal_end -> hold_end
        cal_days = sorted(d for d in by_day if d <= cal_end)
        if cal_days:
            T_i = float((cal_end - cal_days[0]).days)
            if T_i > 0.0:
                x_i = float(len(cal_days) - 1)
                tx_i = float((cal_days[-1] - cal_days[0]).days) if x_i > 0 else 0.0
                m_i = float(np.mean([by_day[d] for d in cal_days]))
                gap_i = float((cal_end - cal_days[-1]).days)
                prior_cnt = float(sum(1 for d in cal_days if inner_end < d <= cal_end))
                hold_days_list = sorted(d for d in by_day if cal_end < d <= hold_end)
                h_ord = float(len(hold_days_list))
                h_sp = float(sum(by_day[d] for d in hold_days_list))
                h_mn = float(h_sp / h_ord) if h_ord > 0 else 0.0
                ev_f.append(x_i)
                ev_tx.append(tx_i)
                ev_T.append(T_i)
                ev_m.append(m_i)
                ev_prior_ord.append(prior_cnt)
                ev_gap.append(gap_i)
                ev_y_ord.append(h_ord)
                ev_y_mon.append(h_mn)
                ev_y_spend.append(h_sp)

    X_tr = build_clv_features(tr_f, tr_tx, tr_T, tr_m, recent_orders=tr_rec_ord)
    X_ev = build_clv_features(ev_f, ev_tx, ev_T, ev_m, recent_orders=ev_prior_ord)
    y_tr_o = np.asarray(tr_y_ord, dtype=float)
    y_tr_m = np.asarray(tr_y_mon, dtype=float)
    y_tr_s = np.asarray(tr_y_spend, dtype=float)
    y_tr_act = (y_tr_o > 0.0).astype(int)

    y_ev_o = np.asarray(ev_y_ord, dtype=float)
    y_ev_m = np.asarray(ev_y_mon, dtype=float)
    y_ev_s = np.asarray(ev_y_spend, dtype=float)
    y_ev_act = (y_ev_o > 0.0).astype(int)
    ev_f_arr = np.asarray(ev_f, dtype=float)
    ev_m_arr = np.asarray(ev_m, dtype=float)

    rep_mask = ev_f_arr >= 1.0
    once_mask = ev_f_arr == 0.0
    active_ev_mask = y_ev_o > 0.0

    # 1. Heuristic baseline (no learning)
    gap_arr = np.asarray(ev_gap, dtype=float)
    heur_p = np.exp(-gap_arr / 120.0)
    heur_o = np.asarray(ev_prior_ord, dtype=float)
    heur_m = ev_m_arr.copy()
    heur_s = heur_o * heur_m

    # 2. Linear baseline (L2 Logistic + Ridge)
    scaler = StandardScaler()
    X_tr_sc = scaler.fit_transform(X_tr)
    X_ev_sc = scaler.transform(X_ev)
    lr_cls = LogisticRegression(C=1.0, max_iter=500, random_state=42).fit(X_tr_sc, y_tr_act)
    lin_p = lr_cls.predict_proba(X_ev_sc)[:, 1]
    rd_ord = Ridge(alpha=10.0, random_state=42).fit(X_tr_sc, y_tr_o)
    lin_o = np.maximum(0.0, rd_ord.predict(X_ev_sc))
    mon_tr_mask = y_tr_m > 0.0
    rd_mon = Ridge(alpha=10.0, random_state=42).fit(X_tr_sc[mon_tr_mask], y_tr_m[mon_tr_mask])
    lin_m = np.maximum(0.0, rd_mon.predict(X_ev_sc))
    lin_s = lin_o * lin_m

    # 3. ML + DL models
    lgb_m = LightGBMCLV(n_estimators=120, learning_rate=0.05, num_leaves=31, seed=42).fit(X_tr, y_tr_o, y_tr_m, y_spend=y_tr_s)
    xgb_m = XGBoostCLV(n_estimators=120, learning_rate=0.05, max_depth=4, seed=42).fit(X_tr, y_tr_o, y_tr_m, y_spend=y_tr_s)
    res_m = PyTorchResNetCLV(hidden=64, epochs=30, lr=3e-3, batch_size=256, seed=42).fit(X_tr, y_tr_o, y_tr_m, y_spend=y_tr_s)

    lgb_p, lgb_o, lgb_mon = lgb_m.predict(X_ev)
    xgb_p, xgb_o, xgb_mon = xgb_m.predict(X_ev)
    res_p, res_o, res_mon = res_m.predict(X_ev)

    preds = {
        'heuristic_baseline': (heur_p, heur_o, heur_m, heur_s),
        'linear_logistic_ridge': (lin_p, lin_o, lin_m, lin_s),
        'lightgbm_clv': (lgb_p, lgb_o, lgb_mon, lgb_m.predict_total_spend(X_ev)),
        'xgboost_clv': (xgb_p, xgb_o, xgb_mon, xgb_m.predict_total_spend(X_ev)),
        'pytorch_resnet_clv': (res_p, res_o, res_mon, res_m.predict_total_spend(X_ev)),
    }

    model_reports = {}
    pvals_orders_vs_heur = {}
    pvals_spend_vs_heur = {}
    heur_ord_err = np.abs(y_ev_o - heur_o)
    heur_sp_err = np.abs(y_ev_s - heur_s)

    for mname, (pm, om, mm, sm) in preds.items():
        # Repeat-buyer MAE on historical repeat buyers who also purchased in holdout (or all holdout buyers)
        rep_act_mask = rep_mask & active_ev_mask
        rep_mae_pers = float(np.mean(np.abs(y_ev_m[rep_act_mask] - ev_m_arr[rep_act_mask]))) if np.any(rep_act_mask) else None
        rep_mae_mod = float(np.mean(np.abs(y_ev_m[rep_act_mask] - mm[rep_act_mask]))) if np.any(rep_act_mask) else None

        entry = {
            'churn_all': _cls_metrics(y_ev_act, pm, with_ci=True, n_boot=1000, seed=42),
            'churn_repeat_buyers': _cls_metrics(y_ev_act[rep_mask], pm[rep_mask]) if np.any(rep_mask) else None,
            'churn_one_time_buyers': _cls_metrics(y_ev_act[once_mask], pm[once_mask]) if np.any(once_mask) else None,
            'orders_183d_all': _reg_metrics(y_ev_o, om),
            'orders_183d_one_time': _reg_metrics(y_ev_o[once_mask], om[once_mask]) if np.any(once_mask) else None,
            'orders_183d_repeat': _reg_metrics(y_ev_o[rep_mask], om[rep_mask]) if np.any(rep_mask) else None,
            'monetary_active_repeat_mae': round(rep_mae_mod, 4) if rep_mae_mod is not None else None,
            'monetary_personal_mean_ref_mae': round(rep_mae_pers, 4) if rep_mae_pers is not None else None,
            'total_spend_183d_clv': _reg_metrics(y_ev_s, sm),
        }
        if mname != 'heuristic_baseline':
            diff_o = heur_ord_err - np.abs(y_ev_o - om)
            diff_s = heur_sp_err - np.abs(y_ev_s - sm)
            _, pv_o = wilcoxon(diff_o) if np.any(diff_o != 0) else (0.0, 1.0)
            _, pv_s = wilcoxon(diff_s) if np.any(diff_s != 0) else (0.0, 1.0)
            pvals_orders_vs_heur[mname] = float(pv_o)
            pvals_spend_vs_heur[mname] = float(pv_s)
            entry['orders_dz_vs_heuristic'] = _cohens_dz(diff_o)
            entry['clv_spend_dz_vs_heuristic'] = _cohens_dz(diff_s)
        model_reports[mname] = entry

    holm_o = _holm_adjust(pvals_orders_vs_heur)
    holm_s = _holm_adjust(pvals_spend_vs_heur)
    for mname in holm_o:
        model_reports[mname]['orders_holm_p_vs_heuristic'] = holm_o[mname]
        model_reports[mname]['clv_spend_holm_p_vs_heuristic'] = holm_s[mname]

    paired_auc = {
        'resnet_vs_logistic': _paired_auc_diff_ci(y_ev_act, res_p, lin_p),
        'resnet_vs_lightgbm': _paired_auc_diff_ci(y_ev_act, res_p, lgb_p),
        'lightgbm_vs_logistic': _paired_auc_diff_ci(y_ev_act, lgb_p, lin_p),
        'resnet_vs_heuristic': _paired_auc_diff_ci(y_ev_act, res_p, heur_p),
    }

    return {
        'currency': currency,
        'cal_end': str(cal_end),
        'hold_end': str(hold_end),
        'inner_train_end': str(inner_end),
        'n_train_customers': int(len(X_tr)),
        'n_eval_customers': int(len(X_ev)),
        'n_eval_one_time': int(np.sum(once_mask)),
        'n_eval_repeat': int(np.sum(rep_mask)),
        'holdout_active_rate_pct': round(float(np.mean(y_ev_act) * 100.0), 2),
        'paired_auc_comparisons': paired_auc,
        'models': model_reports,
    }


def run_uci():
    print('=== Part 1: Real UCI Online Retail II (ML & DL CLV) ===', flush=True)
    zip_path = ROOT / 'artifacts' / 'external' / 'online-retail-ii.zip'
    with zipfile.ZipFile(zip_path) as zf:
        with zf.open('online_retail_II.xlsx') as f:
            df1 = pd.read_excel(f, sheet_name='Year 2009-2010', engine='openpyxl')
        with zf.open('online_retail_II.xlsx') as f:
            df2 = pd.read_excel(f, sheet_name='Year 2010-2011', engine='openpyxl')
    raw = pd.concat([df1, df2], ignore_index=True).drop_duplicates()
    raw = raw[raw['Customer ID'].notna()].copy()
    inv_str = raw['Invoice'].astype(str).str.strip()
    raw = raw[(~inv_str.str.startswith('C')) & (raw['Quantity'] > 0) & (raw['Price'] > 0)].copy()
    raw['line_total'] = raw['Quantity'].astype(float) * raw['Price'].astype(float)
    raw['order_date'] = pd.to_datetime(raw['InvoiceDate']).dt.date
    raw['cid'] = raw['Customer ID'].astype(int)
    inv_df = raw.groupby(['cid', 'Invoice', 'order_date'], as_index=False)['line_total'].sum()
    hold_end = inv_df['order_date'].max()
    cal_end = hold_end - timedelta(days=183)
    cust_orders = defaultdict(list)
    for row in inv_df.itertuples(index=False):
        cust_orders[int(row.cid)].append((row.order_date, float(row.line_total)))
    res = _eval_ml_dl_clv(cust_orders, cal_end, hold_end, currency='GBP')
    for m, r in res['models'].items():
        print(f"  UCI {m:22s}: AUC={r['churn_all']['roc_auc']} | Ord MAE={r['orders_183d_all']['mae']} | Spend MAE={r['total_spend_183d_clv']['mae']}", flush=True)
    return res


def run_internal_and_save_model():
    print('=== Part 2: Internal Twin PostgreSQL Ledger (ML & DL CLV) ===', flush=True)
    hold_end = date(2026, 11, 30)
    cal_end = date(2026, 5, 31)
    try:
        with psycopg.connect('', dbname='twin') as conn:
            rows = conn.execute(
                """
                SELECT o.customer_id,
                       (e.occurred_at AT TIME ZONE 'Asia/Ho_Chi_Minh')::date AS d,
                       i.net::float8 AS net_vnd
                FROM sales.orders o
                JOIN sales.invoices i ON i.order_id = o.id
                JOIN simulation.events e ON e.id = i.id
                WHERE o.customer_id > 0
                  AND (e.occurred_at AT TIME ZONE 'Asia/Ho_Chi_Minh')::date <= %s
                """,
                (hold_end,),
            ).fetchall()
    except Exception as exc:
        print(f'  WARNING: PostgreSQL ledger unavailable ({exc})', flush=True)
        return {'status': 'db_unavailable', 'error': str(exc)}

    cust_orders = defaultdict(list)
    for cid, d, net_vnd in rows:
        cust_orders[int(cid)].append((d, float(net_vnd)))

    res = _eval_ml_dl_clv(cust_orders, cal_end, hold_end, currency='VND')
    for m, r in res['models'].items():
        print(f"  Twin {m:21s}: AUC={r['churn_all']['roc_auc']} | Ord MAE={r['orders_183d_all']['mae']} | Spend MAE={r['total_spend_183d_clv']['mae']}", flush=True)

    # Also train & save dedicated 90-day LightGBMCLV (<= 2026-08-31 -> 2026-09-01..2026-11-30) for web snapshot inference
    cal90 = date(2026, 8, 31)
    tr_f, tr_tx, tr_T, tr_m, tr_yo, tr_ym = [], [], [], [], [], []
    for cid, entries in sorted(cust_orders.items()):
        by_d = defaultdict(float)
        for d, amt in entries:
            if amt > 0:
                by_d[d] += float(amt)
        cd = sorted(d for d in by_d if d <= cal90)
        if not cd:
            continue
        T_i = float((cal90 - cd[0]).days)
        if T_i <= 0.0:
            continue
        x_i = float(len(cd) - 1)
        tx_i = float((cd[-1] - cd[0]).days) if x_i > 0 else 0.0
        m_i = float(np.mean([by_d[d] for d in cd]))
        hd = [d for d in by_d if cal90 < d <= hold_end]
        yo = float(len(hd))
        ym = float(sum(by_d[d] for d in hd) / yo) if yo > 0 else 0.0
        tr_f.append(x_i)
        tr_tx.append(tx_i)
        tr_T.append(T_i)
        tr_m.append(m_i)
        tr_yo.append(yo)
        tr_ym.append(ym)

    X_90 = build_clv_features(tr_f, tr_tx, tr_T, tr_m)
    clv90 = LightGBMCLV(n_estimators=120, learning_rate=0.05, num_leaves=31, seed=42).fit(
        X_90, np.asarray(tr_yo, dtype=float), np.asarray(tr_ym, dtype=float),
    )
    pkl_path = ROOT / 'artifacts' / 'ml' / 'lgbm_clv_model.pkl'
    pkl_path.parent.mkdir(parents=True, exist_ok=True)
    with open(pkl_path, 'wb') as f:
        pickle.dump({'model': clv90, 'horizon_days': 90, 'trained_cutoff': str(cal90)}, f)
    print(f'  Saved 90-day production LightGBMCLV artifact -> {pkl_path}', flush=True)
    res['production_90d_artifact'] = str(pkl_path.relative_to(ROOT))
    return res


def main():
    t0 = time.perf_counter()
    uci_res = run_uci()
    twin_res = run_internal_and_save_model()
    doc = {
        'benchmark': 'ML_DL_CLV_Chronological_Evaluation',
        'generated_at': datetime.now().isoformat(),
        'runtime_seconds': round(time.perf_counter() - t0, 2),
        'uci_online_retail_ii': uci_res,
        'internal_twin_ledger': twin_res,
    }
    out_path = ROOT / 'docs' / 'EXPERIMENT-ML-DL-CLV-UCI.json'
    out_path.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding='utf-8')
    print(f'Saved {out_path} in {doc["runtime_seconds"]}s', flush=True)


if __name__ == '__main__':
    main()
