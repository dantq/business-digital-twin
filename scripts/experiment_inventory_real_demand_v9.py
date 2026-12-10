"""V9-B Closed-Loop Real-Demand Perishable Inventory (FreshRetailNet-50K),
Strong Empirical Base-Stock Baselines, Deployment-Config (R=16, L0=5) FEFO Audit,
and Effect Sizes (Cohen's dz, Cliff's delta).

Addresses independent peer-review findings:
1. Connects real Panel-ETS point forecasts + strict Split-CQR quantiles directly to
   FEFO perishable ordering on 50 REAL FreshRetailNet-50K SKU-store demand series
   across 35 out-of-sample days (5 rolling 7-day windows = 1,750 store-SKU-days).
2. Evaluates against STRONG baselines: Empirical-Quantile Base-Stock (uncapped and
   shelf-life-capped) in addition to legacy Static-21d.
3. Directly compares FEFO cap sensitivity tau in {50..100%} under BOTH weekly
   review (R=7, L0=2) and deployment config (R=16, L0=5), reporting exact cap-binding
   rate (%) and incremental profit/spoilage contribution of FEFO cap vs Newsvendor.
4. Replaces bare simulation p-values with paired effect sizes (Cohen's dz, Cliff's
   delta, bootstrap 95% CI) and explicitly reconciles R=7 (-93.9% waste) vs R=14 (-61.6%).
"""
from __future__ import annotations

import json
import math
import sys
from collections import defaultdict
from datetime import date, datetime
from pathlib import Path
from statistics import NormalDist

import numpy as np
import pyarrow.parquet as pq

sys.stdout.reconfigure(encoding='utf-8')
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))

from retail_app.forecast_models import forecast as stat_forecast  # noqa: E402
from retail_app.panel_forecast import GlobalPanelForecaster  # noqa: E402

_STD_NORM = NormalDist(0.0, 1.0)


def cohens_dz(diff: np.ndarray) -> float:
    sd = float(np.std(diff, ddof=1))
    return float(np.mean(diff) / sd) if sd > 1e-12 else 0.0


def cliffs_delta(a: np.ndarray, b: np.ndarray) -> float:
    """Exact Cliff's delta for two samples a and b: ( #(a_i > b_j) - #(a_i < b_j) ) / (n*m)."""
    a_arr = np.asarray(a, dtype=float)[:, None]
    b_arr = np.asarray(b, dtype=float)[None, :]
    gt = float(np.sum(a_arr > b_arr))
    lt = float(np.sum(a_arr < b_arr))
    return (gt - lt) / max(float(len(a) * len(b)), 1.0)


def bootstrap_ci(values, n_boot: int = 2000, alpha: float = 0.05, seed: int = 42) -> tuple[float, float, float, float]:
    rng = np.random.default_rng(seed)
    arr = np.asarray(values, dtype=float)
    idx = rng.integers(0, len(arr), size=(n_boot, len(arr)))
    means = arr[idx].mean(axis=1)
    return (
        float(arr.mean()),
        float(arr.std(ddof=1)),
        float(np.percentile(means, 100.0 * alpha / 2.0)),
        float(np.percentile(means, 100.0 * (1.0 - alpha / 2.0))),
    )


def cvar_tail(values: np.ndarray, tail_frac: float = 0.10) -> float:
    arr = np.sort(np.asarray(values, dtype=float))
    k = max(1, int(math.ceil(len(arr) * tail_frac)))
    return float(np.mean(arr[:k]))


def load_frn_top50_rolling_forecasts() -> dict:
    """Load Top-50 (strictly ranked on days 1..62) real FreshRetailNet-50K series and
    generate causal 5-window rolling Panel-ETS point forecasts + strict Split-CQR intervals
    over the 35 out-of-sample days (days 63..97).
    """
    print('=== Loading FreshRetailNet-50K Top-50 (causal days 1..62 ranking) ===', flush=True)
    cols = ['store_id', 'product_id', 'dt', 'sale_amount', 'stock_hour6_22_cnt']
    tr = pq.read_table(ROOT / 'artifacts/external/freshretailnet-50k/train.parquet', columns=cols)
    ev = pq.read_table(ROOT / 'artifacts/external/freshretailnet-50k/eval.parquet', columns=cols)

    tr_s = tr['store_id'].to_pylist()
    tr_p = tr['product_id'].to_pylist()
    tr_dt = [date.fromisoformat(str(x)[:10]) for x in tr['dt'].to_pylist()]
    tr_y = tr['sale_amount'].to_pylist()
    tr_o = tr['stock_hour6_22_cnt'].to_pylist()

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

    ev_s = ev['store_id'].to_pylist()
    ev_p = ev['product_id'].to_pylist()
    ev_dt = [date.fromisoformat(str(x)[:10]) for x in ev['dt'].to_pylist()]
    ev_y = ev['sale_amount'].to_pylist()
    ev_o = ev['stock_hour6_22_cnt'].to_pylist()
    for s, p, d, y, o in zip(ev_s, ev_p, ev_dt, ev_y, ev_o):
        key = (int(s), int(p))
        if key in top_set:
            smap[key][d] = (float(y), float(o))

    all_dates = sorted(next(iter(smap.values())).keys())  # 97 days

    # Generate strictly causal 5-window forecasts (days 62..96 -> 35 eval days)
    origins = [62, 69, 76, 83, 90]
    series_fc = {
        k: {'hist_62': [smap[k][d][0] for d in all_dates[:62]],
            'eval_35': [smap[k][d][0] for d in all_dates[62:97]],
            'panel_ets_35': [],
            'cqr_lo_35': [],
            'cqr_hi_35': []}
        for k in top50
    }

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
        model = GlobalPanelForecaster(
            horizon=7, min_history=28, loss='absolute_error', max_iter=180,
            max_depth=5, learning_rate=0.05, enable_cqr=True, strict_split_cqr=True, random_state=42,
        ).fit(raw_series)

        for idx, k in enumerate(top50):
            tr_y_k = raw_series[idx]['values']
            tr_o_k = raw_series[idx]['stockout_hours']
            p_l1, lo_cqr, hi_cqr = model.predict(tr_y_k, tr_dates, horizon=7, stockout_hours=tr_o_k, return_intervals=True)
            p_ets = np.asarray([max(0.0, float(v)) for v in stat_forecast(list(zip(tr_dates, tr_y_k)), ev_dates, 'auto_ets_damped')])
            p_hyb = 0.55 * p_l1 + 0.45 * p_ets
            # Shift CQR half-width symmetrically around hybrid point forecast while preserving strict CQR residual band
            half_hi = np.maximum(0.0, hi_cqr - p_l1)
            half_lo = np.maximum(0.0, p_l1 - lo_cqr)
            series_fc[k]['panel_ets_35'].extend(p_hyb.tolist())
            series_fc[k]['cqr_lo_35'].extend(np.maximum(0.0, p_hyb - half_lo).tolist())
            series_fc[k]['cqr_hi_35'].extend((p_hyb + half_hi).tolist())
        print(f'  Generated causal forecasts for rolling window {w_i}/5 (days {tr_len+1}..{tr_len+7})', flush=True)

    return {'top50': top50, 'all_dates': all_dates, 'series_fc': series_fc}


def _simulate_fefo_single_series(
    hist_demand: list[float],
    eval_demand: list[float],
    fc_point: list[float],
    fc_cqr_hi: list[float],
    policy: str,
    shelf_life_days: int,
    review_days: int,
    lead_days: int,
    p_late: float,
    late_extra_days: int,
    unit_cost: float,
    unit_price: float,
    pack_size: int,
    rng: np.random.Generator,
    fefo_cap_ratio: float = 0.60,
    scale_units: float = 10.0,  # Scale FreshRetailNet unit index (~1.5-5) to realistic retail carton units (~15-50/day)
) -> dict:
    """Lot-tracked FEFO daily perishable inventory simulation on a REAL FreshRetailNet-50K demand path."""
    hist = [max(0.0, x * scale_units) for x in hist_demand]
    dem = [max(0.0, x * scale_units) for x in eval_demand]
    f_pt = [max(0.0, x * scale_units) for x in fc_point]
    f_hi = [max(0.0, x * scale_units) for x in fc_cqr_hi]

    mu_init = max(1.0, float(np.mean(hist[-28:])))
    # Start with clean initial FEFO lot equal to min(L+R, 0.6*shelf) days of demand
    init_cover = min(lead_days + review_days, max(2, int(round(0.6 * shelf_life_days))))
    init_qty = int(round(mu_init * init_cover))
    lots: list[list[int]] = [[init_qty, shelf_life_days]] if init_qty > 0 else []  # [qty, remaining_life_days]
    pipeline: list[list[int]] = []  # [arrival_day, qty]

    # Critical fractile economics (same as thesis Eq. 1.13-1.15)
    c_u = (unit_price - unit_cost) + 0.5 * unit_cost
    eff_lead = lead_days + p_late * late_extra_days
    sigma_lead = late_extra_days * math.sqrt(p_late * (1.0 - p_late))
    h_max = max(3.0, float(int(round(shelf_life_days * fefo_cap_ratio)))) if fefo_cap_ratio < 0.999 else float(eff_lead + review_days)

    h_eff = min(eff_lead + review_days, h_max)
    c_hold_per_unit = unit_cost * 0.20 * (h_eff / 365.0)
    c_exp_per_unit = unit_cost * (h_eff / max(1.0, float(shelf_life_days)))
    c_o = max(1.0, c_hold_per_unit + c_exp_per_unit)
    q_star = min(0.975, max(0.50, c_u / (c_u + c_o)))

    sold_tot = 0.0
    req_tot = 0.0
    lost_tot = 0.0
    expired_tot = 0.0
    holding_cost_tot = 0.0
    cap_bind_cnt = 0
    review_cnt = 0

    observed_hist = list(hist)
    n_days = len(dem)

    for t in range(n_days):
        # 1. Receive arriving orders at start of day
        still_pipe = []
        for arr_d, q_in in pipeline:
            if arr_d <= t:
                if q_in > 0:
                    lots.append([q_in, shelf_life_days])
            else:
                still_pipe.append([arr_d, q_in])
        pipeline = still_pipe

        # 2. Age & expire lots whose remaining_life <= 0
        alive_lots = []
        for lq, llife in lots:
            if llife <= 0:
                expired_tot += lq
            elif lq > 0:
                alive_lots.append([lq, llife])
        lots = alive_lots

        # 3. Review & place order every review_days
        if t % review_days == 0:
            review_cnt += 1
            on_hand = sum(lq for lq, _ in lots)
            on_order = sum(q_in for _, q_in in pipeline)
            inv_pos = on_hand + on_order

            recent_28 = observed_hist[-28:]
            mu_emp = max(0.5, float(np.mean(recent_28)))
            sd_emp = max(0.15 * mu_emp, float(np.std(recent_28, ddof=1)))

            # Causal forecast window mean & CQR upper over next h_eff days
            h_int = max(1, int(round(h_eff)))
            fc_slice = f_pt[t:min(n_days, t + h_int)]
            hi_slice = f_hi[t:min(n_days, t + h_int)]
            mu_fc = float(np.mean(fc_slice)) if fc_slice else mu_emp
            # Convert CQR 95th-percentile upper half-width (90% two-sided -> z_0.95 = 1.6449) to implied daily sigma
            cqr_half_daily = float(np.mean([max(0.0, hi - pt) for hi, pt in zip(hi_slice, fc_slice)])) if fc_slice else sd_emp * 1.6449
            sigma_cqr_daily = max(0.15 * mu_fc, cqr_half_daily / 1.6449)

            if policy == 'static_21d':
                target = math.ceil(mu_emp * 21.0)
            elif policy in ('base_stock_empirical_nocap', 'base_stock_empirical_fefo'):
                # STRONG NON-PARAMETRIC EMPIRICAL-QUANTILE BASE-STOCK:
                # Empirical rolling sum over exact horizon h_bs from last 56 observed days
                h_bs = int(round(h_eff)) if policy == 'base_stock_empirical_fefo' else int(round(eff_lead + review_days))
                h_bs = max(1, h_bs)
                win56 = observed_hist[-56:]
                if len(win56) >= h_bs + 5:
                    rolling_sums = [sum(win56[i:i + h_bs]) for i in range(len(win56) - h_bs + 1)]
                    s_emp = float(np.quantile(rolling_sums, q_star))
                else:
                    s_emp = mu_emp * h_bs + _STD_NORM.inv_cdf(q_star) * math.sqrt(h_bs) * sd_emp
                if policy == 'base_stock_empirical_fefo':
                    cap_u = math.ceil(mu_emp * h_max)
                    if s_emp > cap_u:
                        cap_bind_cnt += 1
                    target = min(math.ceil(s_emp), cap_u)
                else:
                    target = math.ceil(s_emp)
            elif policy in ('forecast_nv_nocap', 'forecast_nv_fefo'):
                h_use = h_eff if policy == 'forecast_nv_fefo' else (eff_lead + review_days)
                sig_h = math.sqrt(h_use * (sd_emp ** 2) + (mu_fc ** 2) * (sigma_lead ** 2))
                s_nv = math.ceil(mu_fc * h_use + _STD_NORM.inv_cdf(q_star) * sig_h)
                if policy == 'forecast_nv_fefo':
                    cap_u = math.ceil(mu_fc * h_max)
                    if s_nv > cap_u:
                        cap_bind_cnt += 1
                    target = min(s_nv, cap_u)
                else:
                    target = s_nv
            elif policy == 'cqr_conformal_fefo':
                # CLOSED-LOOP PANEL-ETS + STRICT SPLIT-CQR QUANTILE + FEFO CAP
                sig_h = math.sqrt(h_eff * (sigma_cqr_daily ** 2) + (mu_fc ** 2) * (sigma_lead ** 2))
                s_cqr = math.ceil(mu_fc * h_eff + _STD_NORM.inv_cdf(q_star) * sig_h)
                cap_u = math.ceil(mu_fc * h_max)
                if s_cqr > cap_u:
                    cap_bind_cnt += 1
                target = min(s_cqr, cap_u)
            else:
                raise ValueError(f'Unknown policy: {policy}')

            need = max(0, target - inv_pos)
            # Round to carton multiple (ceil if need >= 0.5 * pack else floor, or discrete min-cost)
            if need > 0:
                q_ord = int(math.ceil(need / pack_size) * pack_size)
                # Guard against overshoot above 0.85 * shelf_life for FEFO policies
                if 'fefo' in policy:
                    hard_ceil = math.ceil(mu_fc * max(3.0, 0.85 * shelf_life_days))
                    if inv_pos + q_ord > hard_ceil and q_ord >= pack_size:
                        q_ord = max(0, (max(0, hard_ceil - inv_pos) // pack_size) * pack_size)
                if q_ord > 0:
                    actual_lead = lead_days + (late_extra_days if rng.random() < p_late else 0)
                    pipeline.append([t + actual_lead, q_ord])

        # 4. Serve day t real demand using strict FEFO (shortest remaining life first)
        d_t = int(round(dem[t]))
        req_tot += d_t
        lots.sort(key=lambda x: x[1])
        rem_d = d_t
        for lot in lots:
            if rem_d <= 0:
                break
            take = min(lot[0], rem_d)
            lot[0] -= take
            rem_d -= take
            sold_tot += take
        lost_tot += rem_d
        observed_hist.append(float(d_t))

        # 5. End-of-day holding cost & age all remaining lots by 1 day
        eod_stock = sum(lq for lq, _ in lots)
        holding_cost_tot += eod_stock * (unit_cost * 0.20 / 365.0)
        for lot in lots:
            lot[1] -= 1

    # Economic net profit (VND): gross margin - holding - expiry - lost-sale goodwill
    profit_vnd = (
        sold_tot * (unit_price - unit_cost)
        - holding_cost_tot
        - expired_tot * unit_cost
        - lost_tot * (0.5 * unit_cost)
    )
    return {
        'profit_m_vnd': profit_vnd / 1e6,
        'sold_units': sold_tot,
        'requested_units': req_tot,
        'lost_units': lost_tot,
        'expired_units': expired_tot,
        'service_level_pct': (sold_tot / max(req_tot, 1.0)) * 100.0,
        'cap_bind_rate_pct': (cap_bind_cnt / max(review_cnt, 1)) * 100.0,
    }


def run_b1_real_demand_closed_loop(frn_data: dict) -> dict:
    print('=== Sub-Experiment B1: Closed-Loop Perishable Inventory on REAL FreshRetailNet-50K ===', flush=True)
    top50 = frn_data['top50']
    sfc = frn_data['series_fc']

    regimes = {
        'fresh_7d_short_review': {
            'description': 'Fresh produce 7-day shelf life, R=2d review, L0=1d lead (p_late=12%, +2d)',
            'shelf_life_days': 7, 'review_days': 2, 'lead_days': 1, 'p_late': 0.12, 'late_extra_days': 2,
            'unit_cost': 18000.0, 'unit_price': 25200.0, 'pack_size': 6,
        },
        'chilled_14d_weekly_review': {
            'description': 'Chilled dairy 14-day shelf life, R=7d review, L0=2d lead (p_late=12%, +3d)',
            'shelf_life_days': 14, 'review_days': 7, 'lead_days': 2, 'p_late': 0.12, 'late_extra_days': 3,
            'unit_cost': 18000.0, 'unit_price': 24500.0, 'pack_size': 6,
        },
        'chilled_14d_deploy_R16_L5': {
            'description': 'Deployed system config: 14-day shelf life, R=16d review, L0=5d lead (p_late=12%, +3d)',
            'shelf_life_days': 14, 'review_days': 16, 'lead_days': 5, 'p_late': 0.12, 'late_extra_days': 3,
            'unit_cost': 18000.0, 'unit_price': 24500.0, 'pack_size': 6,
        },
    }

    policies = [
        ('static_21d', 1.00),
        ('base_stock_empirical_nocap', 1.00),
        ('base_stock_empirical_fefo', 0.60),
        ('forecast_nv_nocap', 1.00),
        ('forecast_nv_fefo', 0.60),
        ('forecast_nv_fefo_65', 0.65),
        ('cqr_conformal_fefo', 0.60),
    ]

    results = {}
    for reg_name, cfg in regimes.items():
        pol_outputs = {}
        profit_vectors = {}
        for pol_label, cap_ratio in policies:
            pol_core = 'forecast_nv_fefo' if pol_label == 'forecast_nv_fefo_65' else pol_label
            per_series = []
            for idx, k in enumerate(top50):
                # Identical RNG seed per (regime, series) across ALL policies -> paired common random numbers!
                rng = np.random.default_rng(10000 + idx)
                res = _simulate_fefo_single_series(
                    hist_demand=sfc[k]['hist_62'],
                    eval_demand=sfc[k]['eval_35'],
                    fc_point=sfc[k]['panel_ets_35'],
                    fc_cqr_hi=sfc[k]['cqr_hi_35'],
                    policy=pol_core,
                    shelf_life_days=cfg['shelf_life_days'],
                    review_days=cfg['review_days'],
                    lead_days=cfg['lead_days'],
                    p_late=cfg['p_late'],
                    late_extra_days=cfg['late_extra_days'],
                    unit_cost=cfg['unit_cost'],
                    unit_price=cfg['unit_price'],
                    pack_size=cfg['pack_size'],
                    rng=rng,
                    fefo_cap_ratio=cap_ratio,
                )
                per_series.append(res)
            p_arr = np.asarray([x['profit_m_vnd'] for x in per_series], dtype=float)
            profit_vectors[pol_label] = p_arr
            pol_outputs[pol_label] = {
                'n_series': len(per_series),
                'profit_mean_m_vnd': round(float(np.mean(p_arr)), 3),
                'profit_sd_m_vnd': round(float(np.std(p_arr, ddof=1)), 3),
                'profit_total_m_vnd': round(float(np.sum(p_arr)), 2),
                'cvar10_m_vnd': round(cvar_tail(p_arr, 0.10), 3),
                'service_level_pct': round(
                    sum(x['sold_units'] for x in per_series) / max(sum(x['requested_units'] for x in per_series), 1.0) * 100.0, 2
                ),
                'mean_lost_units': round(float(np.mean([x['lost_units'] for x in per_series])), 2),
                'mean_expired_units': round(float(np.mean([x['expired_units'] for x in per_series])), 2),
                'cap_bind_rate_pct': round(float(np.mean([x['cap_bind_rate_pct'] for x in per_series])), 1),
            }

        # Paired effect sizes for cqr_conformal_fefo and forecast_nv_fefo vs strong baselines
        comparisons = {}
        for cand in ('cqr_conformal_fefo', 'forecast_nv_fefo'):
            for base in ('static_21d', 'base_stock_empirical_nocap', 'base_stock_empirical_fefo', 'forecast_nv_nocap'):
                diff = profit_vectors[cand] - profit_vectors[base]
                dm, dsd, dlo, dhi = bootstrap_ci(diff)
                comparisons[f'{cand}_vs_{base}'] = {
                    'paired_gain_mean_m_vnd': round(dm, 3),
                    'paired_gain_ci95_m_vnd': [round(dlo, 3), round(dhi, 3)],
                    'cohens_dz': round(cohens_dz(diff), 3),
                    'cliffs_delta': round(cliffs_delta(profit_vectors[cand], profit_vectors[base]), 3),
                    'win_series_of_50': int(np.sum(diff > 0)),
                }

        results[reg_name] = {
            'config': cfg,
            'policies': pol_outputs,
            'effect_sizes': comparisons,
        }
        print(
            f"  [{reg_name}] Static21={pol_outputs['static_21d']['profit_mean_m_vnd']:.2f} "
            f"| EmpBS(nocap)={pol_outputs['base_stock_empirical_nocap']['profit_mean_m_vnd']:.2f} "
            f"| EmpBS(FEFO60)={pol_outputs['base_stock_empirical_fefo']['profit_mean_m_vnd']:.2f} "
            f"| NV(nocap)={pol_outputs['forecast_nv_nocap']['profit_mean_m_vnd']:.2f} "
            f"| NV(FEFO60)={pol_outputs['forecast_nv_fefo']['profit_mean_m_vnd']:.2f} "
            f"| CQR+FEFO60={pol_outputs['cqr_conformal_fefo']['profit_mean_m_vnd']:.2f} "
            f"(cap_bind={pol_outputs['cqr_conformal_fefo']['cap_bind_rate_pct']}%)",
            flush=True,
        )
    return results


def run_b2_fefo_cap_deploy_vs_weekly(frn_data: dict) -> dict:
    """Directly compare FEFO cap sensitivity tau in {50%, 55%, 60%, 65%, 70%, 80%, 100%}
    under weekly review (R=7, L0=2) vs deployment config (R=16, L0=5) on real FreshRetailNet-50K demand.
    """
    print('=== Sub-Experiment B2: FEFO Cap Sensitivity (R=7, L0=2 vs Deployed R=16, L0=5) ===', flush=True)
    top50 = frn_data['top50']
    sfc = frn_data['series_fc']
    taus = [0.50, 0.55, 0.60, 0.65, 0.70, 0.80, 1.00]
    out = {}

    for label, review_days, lead_days in [('weekly_R7_L2', 7, 2), ('deployed_R16_L5', 16, 5)]:
        rows = []
        for tau in taus:
            pol_core = 'forecast_nv_nocap' if tau >= 0.999 else 'forecast_nv_fefo'
            per_s = []
            for idx, k in enumerate(top50):
                rng = np.random.default_rng(20000 + idx)
                per_s.append(_simulate_fefo_single_series(
                    hist_demand=sfc[k]['hist_62'],
                    eval_demand=sfc[k]['eval_35'],
                    fc_point=sfc[k]['panel_ets_35'],
                    fc_cqr_hi=sfc[k]['cqr_hi_35'],
                    policy=pol_core,
                    shelf_life_days=14,
                    review_days=review_days,
                    lead_days=lead_days,
                    p_late=0.12,
                    late_extra_days=3,
                    unit_cost=18000.0,
                    unit_price=24500.0,
                    pack_size=6,
                    rng=rng,
                    fefo_cap_ratio=tau,
                ))
            p_arr = np.asarray([x['profit_m_vnd'] for x in per_s], dtype=float)
            rows.append({
                'tau_pct': int(round(tau * 100)),
                'profit_mean_m_vnd': round(float(np.mean(p_arr)), 3),
                'cvar10_m_vnd': round(cvar_tail(p_arr, 0.10), 3),
                'service_level_pct': round(
                    sum(x['sold_units'] for x in per_s) / max(sum(x['requested_units'] for x in per_s), 1.0) * 100.0, 2
                ),
                'mean_lost_units': round(float(np.mean([x['lost_units'] for x in per_s])), 2),
                'mean_expired_units': round(float(np.mean([x['expired_units'] for x in per_s])), 2),
                'cap_bind_rate_pct': round(float(np.mean([x['cap_bind_rate_pct'] for x in per_s])), 1),
            })
        out[label] = rows
        print(f'  [{label}] ' + ' | '.join(f"tau={r['tau_pct']}%: P={r['profit_mean_m_vnd']:.2f}, exp={r['mean_expired_units']:.1f}, bind={r['cap_bind_rate_pct']}%" for r in rows), flush=True)
    return out


def run_b3_30seed_effect_sizes_and_reconciliation() -> dict:
    """Compute exact Cohen's dz and Cliff's delta on the 30-seed InventoryEnv benchmark
    at BOTH R=7 (matching Table 3.10 protocol) and R=14 (matching Table 3.11 protocol),
    plus comparison against Empirical Base-Stock on the exact same 30 seeds.
    """
    print('=== Sub-Experiment B3: 30-Seed Effect Sizes & R=7 vs R=14 Spoilage Reconciliation ===', flush=True)
    import importlib.util
    from retail_app.forecast import newsvendor_order_quantity
    from retail_app.inventory_rl import TARGET_COVER_DAYS

    rl_spec = importlib.util.spec_from_file_location('benchmark_inventory_rl', ROOT / 'scripts' / 'benchmark_inventory_rl.py')
    rl_mod = importlib.util.module_from_spec(rl_spec)
    rl_spec.loader.exec_module(rl_mod)

    def _act_for_days(tgt_days: float) -> int:
        return min(range(len(TARGET_COVER_DAYS)), key=lambda i: abs(TARGET_COVER_DAYS[i] - tgt_days))

    seeds = list(range(42, 72))
    out = {}
    for regime in ('baseline', 'demand_surge', 'supply_shock'):
        st_p, nv7_p, nv14_p, emp_p = [], [], [], []
        st_exp, nv7_exp, nv14_exp, emp_exp = [], [], [], []
        st_srv, nv7_srv, nv14_srv, emp_srv = [], [], [], []

        for s in seeds:
            ds = rl_mod.build_series(s, regime)
            e_st, e_nv7, e_nv14, e_emp = [], [], [], []
            for store in (1, 2):
                for prod in range(1, 13):
                    e_st.append(rl_mod.run_episode(ds, store, prod, agent=None))

                    # Newsvendor R=7 (Table 3.10 protocol) & R=14 (Table 3.11 protocol) & Empirical Base-Stock
                    for mode, bucket in [('nv7', e_nv7), ('nv14', e_nv14), ('emp_bs', e_emp)]:
                        env = rl_mod.make_env(ds, store, prod)
                        lead_days = 2 + env.supplier % 4
                        done = False
                        while not done:
                            rate = env.demand_rate
                            std_d = max(0.15 * rate, float(np.std(env.demand_history[-14:])))
                            if mode == 'nv7':
                                q_u = newsvendor_order_quantity(
                                    rate, env.on_hand, env.pipeline, env.purchase_multiple,
                                    lead_days=lead_days, review_days=7, demand_std=std_d,
                                    unit_price=env.unit_price, unit_cost=env.unit_cost,
                                    shelf_life_days=env.shelf_life_days,
                                )
                            elif mode == 'nv14':
                                expiring = sum(
                                    lot.quantity for lot in env.lots
                                    if lot.expires_on <= env.current_date + rl_mod.timedelta(days=7)
                                )
                                q_u = newsvendor_order_quantity(
                                    available=env.on_hand, incoming=env.pipeline, daily_rate=rate,
                                    purchase_multiple=env.purchase_multiple, lead_days=lead_days,
                                    review_days=14, unit_cost=env.unit_cost, unit_price=env.unit_price,
                                    demand_std=std_d, shelf_life_days=env.shelf_life_days,
                                    expiring_waste_units=expiring,
                                    supplier_late_pct=12.0 if regime != 'supply_shock' else 35.0,
                                )
                            else:
                                # Strong Empirical-Quantile Base-Stock (no FEFO cap, 85th pct over L+7)
                                h_bs = lead_days + 7
                                hist = env.demand_history[-56:]
                                rsums = [sum(hist[i:i + h_bs]) for i in range(max(1, len(hist) - h_bs + 1))]
                                tgt = math.ceil(float(np.quantile(rsums, 0.85))) if rsums else math.ceil(rate * h_bs)
                                q_u = max(0, tgt - env.inventory_position)
                            act = 0 if q_u <= 0 else _act_for_days((env.inventory_position + q_u) / max(rate, 0.1))
                            _, _, done, _ = env.step(act)
                        bucket.append(env.metrics())

            for lst_e, lp, le, ls in [
                (e_st, st_p, st_exp, st_srv),
                (e_nv7, nv7_p, nv7_exp, nv7_srv),
                (e_nv14, nv14_p, nv14_exp, nv14_srv),
                (e_emp, emp_p, emp_exp, emp_srv),
            ]:
                sm = rl_mod.summarize(lst_e)
                lp.append(sm['profit'] / 1e6)
                le.append(sm['expired_units'])
                ls.append(sm['service_level'] * 100.0)

        arrs = {
            'static_21d': np.asarray(st_p),
            'emp_base_stock_nocap': np.asarray(emp_p),
            'newsvendor_R7': np.asarray(nv7_p),
            'newsvendor_R14': np.asarray(nv14_p),
        }
        out[regime] = {
            'n_seeds': 30,
            'static_21d': {
                'profit_mean_m_vnd': round(float(np.mean(st_p)), 2),
                'profit_sd_m_vnd': round(float(np.std(st_p, ddof=1)), 2),
                'expired_mean': round(float(np.mean(st_exp)), 1),
                'service_pct': round(float(np.mean(st_srv)), 2),
            },
            'emp_base_stock_nocap': {
                'profit_mean_m_vnd': round(float(np.mean(emp_p)), 2),
                'profit_sd_m_vnd': round(float(np.std(emp_p, ddof=1)), 2),
                'expired_mean': round(float(np.mean(emp_exp)), 1),
                'service_pct': round(float(np.mean(emp_srv)), 2),
            },
            'newsvendor_R7': {
                'profit_mean_m_vnd': round(float(np.mean(nv7_p)), 2),
                'profit_sd_m_vnd': round(float(np.std(nv7_p, ddof=1)), 2),
                'expired_mean': round(float(np.mean(nv7_exp)), 1),
                'expired_reduction_vs_static_pct': round((1.0 - sum(nv7_exp) / max(sum(st_exp), 1.0)) * 100.0, 2),
                'service_pct': round(float(np.mean(nv7_srv)), 2),
            },
            'newsvendor_R14': {
                'profit_mean_m_vnd': round(float(np.mean(nv14_p)), 2),
                'profit_sd_m_vnd': round(float(np.std(nv14_p, ddof=1)), 2),
                'expired_mean': round(float(np.mean(nv14_exp)), 1),
                'expired_reduction_vs_static_pct': round((1.0 - sum(nv14_exp) / max(sum(st_exp), 1.0)) * 100.0, 2),
                'service_pct': round(float(np.mean(nv14_srv)), 2),
            },
            'effect_sizes': {
                'nv14_vs_static21d': {
                    'paired_gain_m_vnd': round(float(np.mean(arrs['newsvendor_R14'] - arrs['static_21d'])), 2),
                    'cohens_dz': round(cohens_dz(arrs['newsvendor_R14'] - arrs['static_21d']), 3),
                    'cliffs_delta': round(cliffs_delta(arrs['newsvendor_R14'], arrs['static_21d']), 3),
                },
                'nv7_vs_static21d': {
                    'paired_gain_m_vnd': round(float(np.mean(arrs['newsvendor_R7'] - arrs['static_21d'])), 2),
                    'cohens_dz': round(cohens_dz(arrs['newsvendor_R7'] - arrs['static_21d']), 3),
                    'cliffs_delta': round(cliffs_delta(arrs['newsvendor_R7'], arrs['static_21d']), 3),
                },
                'nv14_vs_emp_base_stock': {
                    'paired_gain_m_vnd': round(float(np.mean(arrs['newsvendor_R14'] - arrs['emp_base_stock_nocap'])), 2),
                    'cohens_dz': round(cohens_dz(arrs['newsvendor_R14'] - arrs['emp_base_stock_nocap']), 3),
                    'cliffs_delta': round(cliffs_delta(arrs['newsvendor_R14'], arrs['emp_base_stock_nocap']), 3),
                },
                'nv7_vs_emp_base_stock': {
                    'paired_gain_m_vnd': round(float(np.mean(arrs['newsvendor_R7'] - arrs['emp_base_stock_nocap'])), 2),
                    'cohens_dz': round(cohens_dz(arrs['newsvendor_R7'] - arrs['emp_base_stock_nocap']), 3),
                    'cliffs_delta': round(cliffs_delta(arrs['newsvendor_R7'], arrs['emp_base_stock_nocap']), 3),
                },
            },
        }
        print(
            f"  [30-seed {regime}] Static={out[regime]['static_21d']['profit_mean_m_vnd']} (exp={out[regime]['static_21d']['expired_mean']}) "
            f"| EmpBS={out[regime]['emp_base_stock_nocap']['profit_mean_m_vnd']} (exp={out[regime]['emp_base_stock_nocap']['expired_mean']}) "
            f"| NV-R7={out[regime]['newsvendor_R7']['profit_mean_m_vnd']} (exp={out[regime]['newsvendor_R7']['expired_mean']}, -{out[regime]['newsvendor_R7']['expired_reduction_vs_static_pct']}%) "
            f"| NV-R14={out[regime]['newsvendor_R14']['profit_mean_m_vnd']} (exp={out[regime]['newsvendor_R14']['expired_mean']}, -{out[regime]['newsvendor_R14']['expired_reduction_vs_static_pct']}%)",
            flush=True,
        )
    return out


def main() -> None:
    frn_data = load_frn_top50_rolling_forecasts()
    out = {
        'generated_at': datetime.now().isoformat(),
        'b1_real_demand_closed_loop_freshretailnet50k': run_b1_real_demand_closed_loop(frn_data),
        'b2_fefo_cap_sensitivity_weekly_vs_deployed': run_b2_fefo_cap_deploy_vs_weekly(frn_data),
        'b3_30seed_effect_sizes_and_r7_r14_reconciliation': run_b3_30seed_effect_sizes_and_reconciliation(),
    }
    out_path = ROOT / 'docs' / 'EXPERIMENT-INVENTORY-REAL-DEMAND-V9.json'
    out_path.write_text(json.dumps(out, indent=2, ensure_ascii=False), encoding='utf-8')
    print(f'Saved {out_path} ({out_path.stat().st_size} bytes)', flush=True)


if __name__ == '__main__':
    main()
