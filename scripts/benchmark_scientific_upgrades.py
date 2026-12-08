"""Comprehensive multi-dataset V5 scientific benchmark across 4 real & simulated suites."""
import csv
import json
import math
import os
import subprocess
import sys
import tempfile
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pyarrow.parquet as pq
import psycopg

ROOT = Path(__file__).resolve().parents[1]
if (ROOT / '.env').is_file():
    for _line in (ROOT / '.env').read_text(encoding='utf-8-sig').splitlines():
        if _line.strip() and not _line.lstrip().startswith('#') and '=' in _line:
            _k, _v = _line.split('=', 1)
            os.environ[_k.strip()] = _v
sys.path.insert(0, str(ROOT / 'src'))
sys.stdout.reconfigure(encoding='utf-8')

from retail_app.customer_clv import validate_bgnbd_holdout
from retail_app.forecast import newsvendor_order_quantity
from retail_app.forecast_models import (
    adaptive_conformal_evaluate,
    evaluate as evaluate_stat,
    forecast as stat_forecast,
    score as score_metrics,
)
from retail_app.inventory_rl import InventoryEnv
from retail_app.panel_forecast import (
    GlobalPanelForecaster,
    HorizonAwareSingleSeriesForecaster,
    uncensor_stockout_series,
)


def _metric_dict(m):
    return {
        'mae': round(float(m['mae']), 4),
        'rmse': round(float(m['rmse']), 4),
        'wape_pct': round(float(m['wape']) * 100.0, 2) if m['wape'] is not None else None,
        'smape_pct': round(float(m['smape']) * 100.0, 2) if m['smape'] is not None else None,
        'bias_pct': round(float(m['bias_pct']), 2) if m['bias_pct'] is not None else None,
    }


def benchmark_freshretailnet():
    print('=== 1/4: FreshRetailNet-50K (Top 50 Store-SKUs) ===', flush=True)
    cols = ['store_id', 'product_id', 'dt', 'sale_amount', 'stock_hour6_22_cnt']
    tr = pq.read_table(ROOT / 'artifacts/external/freshretailnet-50k/train.parquet', columns=cols)
    ev = pq.read_table(ROOT / 'artifacts/external/freshretailnet-50k/eval.parquet', columns=cols)

    # Rank top 50 (store_id, product_id) pairs strictly on training sales
    totals = defaultdict(float)
    tr_s = tr['store_id'].to_pylist()
    tr_p = tr['product_id'].to_pylist()
    tr_dt = tr['dt'].to_pylist()
    tr_y = tr['sale_amount'].to_pylist()
    tr_oos = tr['stock_hour6_22_cnt'].to_pylist()
    for s, p, y in zip(tr_s, tr_p, tr_y):
        totals[(s, p)] += float(y)
    top50 = [k for k, _ in sorted(totals.items(), key=lambda kv: (-kv[1], kv[0][0], kv[0][1]))[:50]]
    top_set = set(top50)

    train_map = {k: {} for k in top50}
    for s, p, dt_s, y, oos in zip(tr_s, tr_p, tr_dt, tr_y, tr_oos):
        key = (s, p)
        if key in top_set:
            train_map[key][date.fromisoformat(str(dt_s)[:10])] = (float(y), float(oos))

    ev_s = ev['store_id'].to_pylist()
    ev_p = ev['product_id'].to_pylist()
    ev_dt = ev['dt'].to_pylist()
    ev_y = ev['sale_amount'].to_pylist()
    ev_oos = ev['stock_hour6_22_cnt'].to_pylist()
    eval_map = {k: {} for k in top50}
    for s, p, dt_s, y, oos in zip(ev_s, ev_p, ev_dt, ev_y, ev_oos):
        key = (s, p)
        if key in top_set:
            eval_map[key][date.fromisoformat(str(dt_s)[:10])] = (float(y), float(oos))

    tr_dates = sorted(next(iter(train_map.values())).keys())
    ev_dates = sorted(next(iter(eval_map.values())).keys())

    raw_series, uncensored_series, eval_truth, eval_instock_mask = [], [], [], []
    for k in top50:
        tr_vals = [train_map[k][d][0] for d in tr_dates]
        tr_o = [train_map[k][d][1] for d in tr_dates]
        tr_unc = uncensor_stockout_series(tr_vals, tr_dates, tr_o, open_hours=16.0)
        raw_series.append({'values': tr_vals, 'dates': tr_dates, 'stockout_hours': tr_o})
        uncensored_series.append({'values': tr_unc, 'dates': tr_dates, 'stockout_hours': tr_o})
        ev_vals = [eval_map[k][d][0] for d in ev_dates]
        ev_o = [eval_map[k][d][1] for d in ev_dates]
        eval_truth.append(ev_vals)
        eval_instock_mask.append([o <= 0.0 for o in ev_o])

    panel_raw = GlobalPanelForecaster(
        horizon=7, min_history=28, loss='absolute_error', max_iter=180, max_depth=5, learning_rate=0.05, enable_cqr=True
    ).fit(raw_series)
    panel_unc = GlobalPanelForecaster(
        horizon=7, min_history=28, loss='absolute_error', max_iter=180, max_depth=5, learning_rate=0.05, enable_cqr=True
    ).fit(uncensored_series)

    all_actual = [y for seq in eval_truth for y in seq]
    in_mask = [m for mask in eval_instock_mask for m in mask]
    model_names = [
        'seasonal_naive', 'weekday_mean', 'holt_winters_damped', 'auto_ets_damped',
        'croston_sba', 'global_panel_l1', 'global_panel_uncensored', 'hybrid_panel_auto_ets',
    ]
    preds_by_model = {m: [] for m in model_names}
    cqr_covered_all, cqr_covered_instock = 0, 0

    for idx, k in enumerate(top50):
        tr_vals = raw_series[idx]['values']
        tr_unc = uncensored_series[idx]['values']
        tr_o = raw_series[idx]['stockout_hours']
        hist = list(zip(tr_dates, tr_vals))
        for m in ('seasonal_naive', 'weekday_mean', 'holt_winters_damped', 'auto_ets_damped', 'croston_sba'):
            preds_by_model[m].extend([max(0.0, float(v)) for v in stat_forecast(hist, ev_dates, m)])
        p_raw, lo_raw, hi_raw = panel_raw.predict(tr_vals, tr_dates, horizon=7, stockout_hours=tr_o, return_intervals=True)
        p_unc = panel_unc.predict(tr_unc, tr_dates, horizon=7, stockout_hours=tr_o, return_intervals=False)
        p_ets = np.asarray([max(0.0, float(v)) for v in stat_forecast(hist, ev_dates, 'auto_ets_damped')])
        p_hyb = 0.55 * p_raw + 0.45 * p_ets
        preds_by_model['global_panel_l1'].extend(p_raw.tolist())
        preds_by_model['global_panel_uncensored'].extend(p_unc.tolist())
        preds_by_model['hybrid_panel_auto_ets'].extend(p_hyb.tolist())
        for j, actual_y in enumerate(eval_truth[idx]):
            is_cov = int(lo_raw[j] <= actual_y <= hi_raw[j])
            cqr_covered_all += is_cov
            if eval_instock_mask[idx][j]:
                cqr_covered_instock += is_cov

    results_all = {m: _metric_dict(score_metrics(all_actual, preds_by_model[m])) for m in model_names}
    in_actual = [y for y, flag in zip(all_actual, in_mask) if flag]
    results_instock = {
        m: _metric_dict(score_metrics(in_actual, [p for p, flag in zip(preds_by_model[m], in_mask) if flag]))
        for m in model_names
    }
    return {
        'series_count': 50,
        'all_eval_days': {'n_obs': len(all_actual), 'metrics': results_all},
        'in_stock_only': {'n_obs': len(in_actual), 'metrics': results_instock},
        'cqr_90_coverage': {
            'all_eval_pct': round(cqr_covered_all / len(all_actual) * 100.0, 2),
            'in_stock_pct': round(cqr_covered_instock / len(in_actual) * 100.0, 2),
        },
        'legacy_reference_wape_pct': {'random_forest': 20.85, 'xgboost': 21.53, 'gru': 31.74},
    }


def _dump_uci_daily_via_venv_ml():
    ml_py = ROOT / '.venv-ml' / 'Scripts' / 'python.exe'
    if not ml_py.exists():
        ml_py = Path(sys.executable)
    tmp_json = Path(tempfile.gettempdir()) / 'uci_top20_daily_v5.json'
    code = (
        "import json, sys; sys.path.insert(0, 'scripts'); "
        "import experiment_uci_online_retail_ii as u; "
        "from collections import defaultdict; "
        "daily, first_d, last_d, pos, exc = u.load_transactions(u.ARCHIVE); "
        "dates, tr_d, ho_d, tr_end, ho_start = u.temporal_split(first_d, last_d); "
        "vol = defaultdict(float); "
        "[vol.__setitem__(s, vol[s]+q) for (s,d),q in daily.items() if d<=tr_end]; "
        "skus = [s for s,_ in sorted(vol.items(), key=lambda x:(-x[1], x[0]))[:20]]; "
        "out = {'dates':[str(d) for d in dates],'training_end':str(tr_end),'holdout_start':str(ho_start),"
        "'series':{s:[float(daily.get((s,d),0.0)) for d in dates] for s in skus}}; "
        f"open(r'{tmp_json}', 'w', encoding='utf-8').write(json.dumps(out))"
    )
    subprocess.run([str(ml_py), '-c', code], cwd=str(ROOT), check=True)
    data = json.loads(tmp_json.read_text(encoding='utf-8'))
    try:
        tmp_json.unlink()
    except OSError:
        pass
    return data


def benchmark_uci_online_retail():
    print('=== 2/4: UCI Online Retail II (Top 20 SKUs, 84-day holdout) ===', flush=True)
    uci = _dump_uci_daily_via_venv_ml()
    dates = [date.fromisoformat(s) for s in uci['dates']]
    tr_end = date.fromisoformat(uci['training_end'])
    cutoff = next(i + 1 for i, d in enumerate(dates) if d == tr_end)

    tr_panel = [{'values': vals[:cutoff], 'dates': dates[:cutoff]} for vals in uci['series'].values()]
    panel_l1 = GlobalPanelForecaster(
        horizon=28, min_history=28, loss='absolute_error', max_iter=160, max_depth=5, learning_rate=0.05, enable_cqr=True
    ).fit(tr_panel)
    panel_tw = GlobalPanelForecaster(
        horizon=28, min_history=28, loss='tweedie', max_iter=160, max_depth=4, learning_rate=0.04, enable_cqr=False
    ).fit(tr_panel)

    origins = [cutoff, cutoff + 28, cutoff + 56]
    all_actual = []
    model_names = [
        'seasonal_naive', 'weekday_mean', 'auto_ets_damped', 'croston_sba',
        'global_panel_l1', 'global_panel_tweedie', 'hybrid_l1_stat',
    ]
    preds = {m: [] for m in model_names}
    cqr_covered, cqr_total = 0, 0
    for sku, vals in uci['series'].items():
        for cut in origins:
            obs = vals[cut:cut + 28]
            all_actual.extend(obs)
            hist_vals = vals[:cut]
            hist_dates = dates[:cut]
            future_dates = dates[cut:cut + 28]
            hist_pairs = list(zip(hist_dates, hist_vals))
            p_wd = [max(0.0, float(v)) for v in stat_forecast(hist_pairs, future_dates, 'weekday_mean')]
            p_sn = [max(0.0, float(v)) for v in stat_forecast(hist_pairs, future_dates, 'seasonal_naive')]
            p_ets = [max(0.0, float(v)) for v in stat_forecast(hist_pairs, future_dates, 'auto_ets_damped')]
            p_cro = [max(0.0, float(v)) for v in stat_forecast(hist_pairs, future_dates, 'croston_sba')]
            p_l1, lo_l1, hi_l1 = panel_l1.predict(hist_vals, hist_dates, horizon=28, return_intervals=True)
            p_tw = panel_tw.predict(hist_vals, hist_dates, horizon=28, return_intervals=False)
            p_hyb = 0.45 * p_l1 + 0.35 * np.asarray(p_wd) + 0.20 * np.asarray(p_cro)
            preds['seasonal_naive'].extend(p_sn)
            preds['weekday_mean'].extend(p_wd)
            preds['auto_ets_damped'].extend(p_ets)
            preds['croston_sba'].extend(p_cro)
            preds['global_panel_l1'].extend(p_l1.tolist())
            preds['global_panel_tweedie'].extend(p_tw.tolist())
            preds['hybrid_l1_stat'].extend(p_hyb.tolist())
            for j, ay in enumerate(obs):
                cqr_total += 1
                if lo_l1[j] <= ay <= hi_l1[j]:
                    cqr_covered += 1

    return {
        'sku_count': len(uci['series']),
        'n_obs': len(all_actual),
        'metrics': {m: _metric_dict(score_metrics(all_actual, preds[m])) for m in model_names},
        'cqr_90_coverage_pct': round(cqr_covered / cqr_total * 100.0, 2),
        'legacy_reference_wape_pct': {'random_forest': 122.88, 'xgboost': 118.14, 'gru': 122.11, 'weekday_mean': 93.01},
    }


def benchmark_external_monthly():
    print('=== 3/4: External Monthly Retail Series (us_retail_sales.csv) ===', flush=True)
    rows = []
    with (ROOT / 'artifacts/external/us_retail_sales.csv').open('r', encoding='utf-8') as f:
        for r in csv.DictReader(f):
            rows.append((date.fromisoformat(r['ds']), float(r['y'])))
    res = evaluate_stat(rows, horizon=12, nonnegative=True)
    return {
        'observations': len(rows),
        'selected_model': res['model'],
        'holdout_metrics': _metric_dict(res['metrics']),
        'holdout_interval_coverage_pct': round(res['metrics']['holdout_interval_coverage'] * 100.0, 2),
        'aci_coverage_pct': round(res['metrics']['aci_coverage'] * 100.0, 2),
        'candidates_top4': [
            {'model': c['model'], **_metric_dict(c)}
            for c in res['candidates'][:4]
        ],
    }


def benchmark_simulated_enterprise():
    print('=== 4/4: Simulated Enterprise (Demand, Cashflow, BG/NBD CLV, Newsvendor) ===', flush=True)
    with psycopg.connect('', dbname='twin') as conn:
        daily_rows = conn.execute(
            'SELECT day, SUM(net_sales) AS rev, SUM(cogs) AS cogs FROM dashboard_cache.daily_retail GROUP BY day ORDER BY day'
        ).fetchall()
        unit_rows = conn.execute(
            'SELECT day, SUM(sold_units) AS units FROM dashboard_cache.daily_products GROUP BY day ORDER BY day'
        ).fetchall()
        cash_rows = conn.execute(
            'SELECT day, inflow, outflow FROM dashboard_cache.daily_cash ORDER BY day'
        ).fetchall()
        cust_rows = conn.execute(
            "SELECT o.customer_id, (e.occurred_at AT TIME ZONE 'Asia/Ho_Chi_Minh')::date AS d "
            "FROM sales.orders o JOIN sales.invoices i ON i.order_id = o.id JOIN simulation.events e ON e.id = i.id "
            "WHERE o.customer_id > 0"
        ).fetchall()

    # Keep strictly complete days <= 2026-12-04
    max_day = date(2026, 12, 4)
    start_d = daily_rows[0][0]
    n_days = (max_day - start_d).days + 1
    dates = [start_d + timedelta(days=i) for i in range(n_days)]
    rev_map = {d: float(v) for d, v, _ in daily_rows if d <= max_day}
    unit_map = {d: float(u) for d, u in unit_rows if d <= max_day}
    in_map = {d: float(i) for d, i, _ in cash_rows if d <= max_day}
    out_map = {d: float(o) for d, _, o in cash_rows if d <= max_day}

    rev_vals = [rev_map.get(d, 0.0) for d in dates]
    unit_vals = [unit_map.get(d, 0.0) for d in dates]
    in_hist = [(d, in_map.get(d, 0.0)) for d in dates]
    out_hist = [(d, out_map.get(d, 0.0)) for d in dates]

    # A. Rolling-origin 3x28 holdout for chain Revenue & Units: Statistical Ensemble vs Horizon-Aware L1-GBDT+ETS
    origins = [n_days - 84, n_days - 56, n_days - 28]
    agg_out = {}
    for label, vals in (('revenue', rev_vals), ('units', unit_vals)):
        obs_all = []
        preds = {m: [] for m in ('seasonal_naive', 'weighted_weekday', 'auto_ets_damped', 'horizon_aware_gbdt_ets')}
        cqr_cov, sym_cov = [], []
        for cut in origins:
            obs = vals[cut:cut + 28]
            obs_all.extend(obs)
            hist_pairs = list(zip(dates[:cut], vals[:cut]))
            f_days = dates[cut:cut + 28]
            for bm in ('seasonal_naive', 'weighted_weekday', 'auto_ets_damped'):
                preds[bm].extend([max(0.0, float(v)) for v in stat_forecast(hist_pairs, f_days, bm)])
            ha = HorizonAwareSingleSeriesForecaster(horizon=28, min_history=56).fit(vals[:cut], dates[:cut])
            p_ha, lo_ha, hi_ha = ha.predict(vals[:cut], dates[:cut], return_intervals=True)
            preds['horizon_aware_gbdt_ets'].extend(p_ha.tolist())
            for j, ay in enumerate(obs):
                cqr_cov.append(int(lo_ha[j] <= ay <= hi_ha[j]))
        ev_stat = evaluate_stat(list(zip(dates, vals)), horizon=28, nonnegative=True)
        agg_out[label] = {
            'rolling_3x28_origins': {m: _metric_dict(score_metrics(obs_all, preds[m])) for m in preds},
            'horizon_aware_cqr_90_coverage_pct': round(sum(cqr_cov) / len(cqr_cov) * 100.0, 2),
            'stat_last_28d_selected': ev_stat['model'],
            'stat_last_28d_holdout_coverage_pct': round(ev_stat['metrics']['holdout_interval_coverage'] * 100.0, 2),
            'stat_last_28d_aci_coverage_pct': round(ev_stat['metrics']['aci_coverage'] * 100.0, 2),
        }

    # B. Cashflow 91-day evaluation
    cash_eval = {}
    for cname, chist in (('cash_in', in_hist), ('cash_out', out_hist)):
        ev_c = evaluate_stat(chist, horizon=91, nonnegative=True)
        cash_eval[cname] = {
            'selected_model': ev_c['model'],
            'holdout_metrics': _metric_dict(ev_c['metrics']),
            'top3_candidates': [{'model': c['model'], **_metric_dict(c)} for c in ev_c['candidates'][:3]],
        }

    # C. BG/NBD Customer holdout validation (calibrate <= 2026-05-31, validate 2026-06-01..2026-11-30)
    by_cust = defaultdict(list)
    for cid, d in cust_rows:
        if d <= date(2026, 11, 30):
            by_cust[int(cid)].append(d)
    bgnbd_val = validate_bgnbd_holdout(
        list(by_cust.values()),
        calibration_end=date(2026, 5, 31),
        holdout_end=date(2026, 11, 30),
        penalizer=0.01,
    )

    # D. Perishable Newsvendor vs Heuristic-21d on InventoryEnv (baseline, demand_surge, supply_shock)
    # Use the exact twin 12-product benchmark scenario protocol
    nv_bench = _benchmark_newsvendor_vs_heuristic()

    return {
        'chain_demand': agg_out,
        'cashflow_91d': cash_eval,
        'customer_bgnbd_holdout': bgnbd_val,
        'inventory_newsvendor_vs_heuristic': nv_bench,
    }


def _benchmark_newsvendor_vs_heuristic():
    import importlib.util
    rl_spec = importlib.util.spec_from_file_location('benchmark_inventory_rl', ROOT / 'scripts' / 'benchmark_inventory_rl.py')
    rl_mod = importlib.util.module_from_spec(rl_spec)
    rl_spec.loader.exec_module(rl_mod)
    dqn_ref = json.loads((ROOT / 'artifacts' / 'operations' / 'inventory-rl-offline-current.json').read_text(encoding='utf-8'))['results']

    def run_policy(scenario, seeds, policy_name):
        agg = {'profit': 0.0, 'sold': 0, 'requested': 0, 'lost': 0, 'expired': 0, 'holding_cost': 0.0, 'episodes': 0}
        for seed in seeds:
            ds = rl_mod.build_series(seed, scenario)
            for store in (1, 2):
                for prod in range(1, 13):
                    env = rl_mod.make_env(ds, store, prod)
                    env.reset()
                    done = False
                    while not done:
                        if policy_name == 'heuristic_21d':
                            action = env.heuristic_action()
                        else:
                            hist_recent = env.demand_history[-28:]
                            rate = float(np.mean(hist_recent))
                            d_std = float(np.std(hist_recent))
                            lead = 2 + env.supplier % 4
                            qty_nv = newsvendor_order_quantity(
                                rate,
                                env.on_hand,
                                env.pipeline,
                                env.purchase_multiple,
                                lead_days=lead,
                                review_days=7,
                                demand_std=d_std,
                                unit_price=env.unit_price,
                                unit_cost=env.unit_cost,
                                shelf_life_days=env.shelf_life_days,
                            )
                            if qty_nv <= 0:
                                action = 0
                            else:
                                needed_cover = (env.inventory_position + qty_nv) / max(env.demand_rate, 0.1)
                                choices = (0, 7, 14, 21)
                                action = min(range(len(choices)), key=lambda i: abs(choices[i] - needed_cover))
                        _, _, done, _ = env.step(action)
                    m = env.metrics()
                    agg['profit'] += m['profit']
                    agg['sold'] += m['sold_units']
                    agg['requested'] += m['requested_units']
                    agg['lost'] += m['lost_units']
                    agg['expired'] += m['expired_units']
                    agg['holding_cost'] += m['holding_cost']
                    agg['episodes'] += 1
        agg['service_level_pct'] = round(agg['sold'] / max(1, agg['requested']) * 100.0, 2)
        agg['profit'] = round(agg['profit'])
        agg['holding_cost'] = round(agg['holding_cost'])
        return agg

    out = {}
    for sc, sds in (('baseline', (42, 99, 303)), ('demand_surge', (42,)), ('supply_shock', (42,))):
        out[sc] = {
            'newsvendor': run_policy(sc, sds, 'newsvendor'),
            'heuristic_21d': run_policy(sc, sds, 'heuristic_21d'),
            'dqn_offline_reference': {
                'profit': round(float(dqn_ref[sc]['dqn']['profit'])),
                'service_level_pct': round(float(dqn_ref[sc]['dqn']['service_level']) * 100.0, 2),
                'lost': int(dqn_ref[sc]['dqn']['lost_units']),
                'expired': int(dqn_ref[sc]['dqn']['expired_units']),
            },
        }
    return out


def main():
    report = {
        'freshretailnet_50k': benchmark_freshretailnet(),
        'uci_online_retail_ii': benchmark_uci_online_retail(),
        'external_monthly_prophet': benchmark_external_monthly(),
        'simulated_enterprise_v4': benchmark_simulated_enterprise(),
    }
    out_path = ROOT / 'docs' / 'EXPERIMENT-SCIENTIFIC-UPGRADES-V5.json'
    out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print(f'\nWrote {out_path}')
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
