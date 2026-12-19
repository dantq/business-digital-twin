"""Complete Inventory Component Decomposition & Tail-Risk (CVaR 10%) Evaluation.

Produces docs/EXPERIMENT-INVENTORY-FULL-DECOMPOSITION.json isolating the marginal
contribution of each inventory policy component under identical review cycles,
inputs, and cost assumptions:
  - Critical fractile q* calibration (legacy q=0.85 vs exact q*)
  - FEFO shelf-life cap H_max (without vs with cap)
  - Automatic cycle tiering (un-tiered R=16 vs tiered R_auto=3 on 14d chilled)
  - Point forecast accuracy (Empirical Base-Stock vs Panel-ETS + empirical sigma_d)
  - Conformal CQR radius increment (Panel-ETS + emp sigma_d vs Panel-ETS + CQR)
  - Autocorrelation variance adjustment (i.i.d. vs Newey-West vs H-day block variance)

Reports ALL 5 mandatory metrics for every policy & regime:
  1. Simulated Profit (M VND) with dependent 95% CI (calendar-day moving-block
     bootstrap b=3 jointly across all 50 stores on Part A; 30-seed bootstrap on Part B)
  2. Fill Rate (%)
  3. Lost Demand Units
  4. Expired Units
  5. Tail Risk CVaR_10% (worst 10% series / seeds)
"""
from __future__ import annotations

import importlib.util
import json
import math
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from statistics import NormalDist

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'src'))

for _ln in (ROOT / '.env').read_text(encoding='utf-8-sig').splitlines():
    if '=' in _ln and not _ln.strip().startswith('#'):
        _k, _v = _ln.split('=', 1)
        os.environ.setdefault(_k.strip(), _v.strip())

from retail_app.forecast import newsvendor_order_quantity, resolve_fefo_cycle_policy  # noqa: E402
from retail_app.forecast_models import forecast as stat_forecast  # noqa: E402
from retail_app.inventory_rl import TARGET_COVER_DAYS  # noqa: E402
from retail_app.panel_forecast import GlobalPanelForecaster  # noqa: E402

_STD_NORM = NormalDist(0.0, 1.0)


def _load_mod(name: str, rel_path: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / rel_path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _cvar10(values: np.ndarray) -> float:
    arr = np.sort(np.asarray(values, dtype=float))
    k = max(1, int(math.ceil(0.10 * len(arr))))
    return float(np.mean(arr[:k]))


def _bootstrap_ci(values: np.ndarray, *, n_boot: int = 4000, seed: int = 2026) -> list[float]:
    arr = np.asarray(values, dtype=float)
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, len(arr), size=(n_boot, len(arr)))
    means = np.mean(arr[idx], axis=1)
    lo, hi = np.percentile(means, [2.5, 97.5])
    return [round(float(lo), 2), round(float(hi), 2)]


def _day_block_bootstrap_profit_ci(
    daily_profit_mat: np.ndarray,
    *,
    block_len: int = 3,
    n_boot: int = 4000,
    seed: int = 2026,
) -> list[float]:
    """Calendar-day moving-block bootstrap across (T=35 days, S=50 stores) daily profit matrix.

    Resamples contiguous b-day blocks simultaneously across all 50 stores so both
    temporal autocorrelation and cross-store correlation (r_bar=0.378) are preserved.
    Returns 95% CI for total 35-day mean profit per series (M VND).
    """
    t_len = daily_profit_mat.shape[0]
    daily_store_mean = np.mean(daily_profit_mat, axis=1)  # mean M VND across 50 stores each day
    n_blocks = int(math.ceil(t_len / float(block_len)))
    max_start = t_len - block_len + 1
    rng = np.random.default_rng(seed)
    starts = rng.integers(0, max_start, size=(n_boot, n_blocks))
    offs = np.arange(block_len)
    idx = (starts[:, :, None] + offs[None, None, :]).reshape(n_boot, -1)[:, :t_len]
    totals = np.sum(daily_store_mean[idx], axis=1)
    lo, hi = np.percentile(totals, [2.5, 97.5])
    return [round(float(lo), 2), round(float(hi), 2)]


def _simulate_real_demand_detailed(
    v12_mod,
    hist_62: list[float],
    eval_35: list[float],
    fc_pt_35: list[float],
    fc_hi_35: list[float],
    *,
    policy: str,
    shelf_life_days: int,
    lead_days: int,
    review_days: int,
    p_late: float,
    late_extra: int,
    fefo_cap_ratio: float,
    rng: np.random.Generator,
    unit_cost: float = 18000.0,
    unit_price: float = 25200.0,
    scale_units: float = 10.0,
    pack_size: int = 6,
) -> dict:
    hist = [max(0.0, x * scale_units) for x in hist_62]
    dem = [max(0.0, x * scale_units) for x in eval_35]
    f_pt = [max(0.0, x * scale_units) for x in fc_pt_35]
    f_hi = [max(0.0, x * scale_units) for x in fc_hi_35]

    mu_init = max(1.0, float(np.mean(hist[-28:])))
    init_cover = min(lead_days + review_days, max(2, int(round(0.6 * shelf_life_days))))
    lots: list[list[int]] = [[int(round(mu_init * init_cover)), shelf_life_days]]
    pipeline: list[list[int]] = []

    eff_lead = lead_days + p_late * late_extra
    sigma_lead = late_extra * math.sqrt(p_late * (1.0 - p_late))
    if fefo_cap_ratio < 0.999:
        if shelf_life_days < 8:
            h_max = max(2.0, float(int(math.floor(shelf_life_days * fefo_cap_ratio))))
        else:
            h_max = max(5.0, float(int(math.floor(shelf_life_days * fefo_cap_ratio))))
    else:
        h_max = float(eff_lead + review_days)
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
    var_nw_ref = v12_mod._bartlett_newey_west_var(hist_res, h_int)
    var_blk_ref = v12_mod._empirical_block_var(hist_arr, h_int)
    nw_sd_ratio = math.sqrt(max(1e-6, var_nw_ref) / max(1e-6, var_iid_ref))

    sold_tot = req_tot = lost_tot = expired_tot = holding_cost_tot = 0.0
    cap_bind_cnt = review_cnt = 0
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
            if q_ord > 0 and 'fefo' in policy and fefo_cap_ratio < 0.999:
                hard_ceil = math.ceil(mu_fc * max(3.0, 0.85 * shelf_life_days))
                if inv_pos + q_ord > hard_ceil and q_ord >= pack_size:
                    q_ord = max(0, (max(0, hard_ceil - inv_pos) // pack_size) * pack_size)
            if q_ord > 0:
                delay = late_extra if rng.random() < p_late else 0
                pipeline.append([t + lead_days + delay, q_ord])

        d_t = int(round(dem[t]))
        req_tot += d_t
        lots.sort(key=lambda x: x[1])
        rem = d_t
        sold_today = 0.0
        for lot in lots:
            if rem <= 0:
                break
            take = min(lot[0], rem)
            lot[0] -= take
            rem -= take
            sold_today += take
        sold_tot += sold_today
        lost_today = float(rem)
        lost_tot += lost_today
        observed_hist.append(float(d_t))

        hold_today = 0.0
        for lot in lots:
            hold_today += lot[0] * (unit_cost * 0.20 / 365.0)
            lot[1] -= 1
        holding_cost_tot += hold_today
        p_today = (
            sold_today * (unit_price - unit_cost)
            - lost_today * (0.5 * unit_cost)
            - exp_today * unit_cost
            - hold_today
        )
        daily_profit.append(p_today / 1e6)

    return {
        'profit_m_vnd': float(sum(daily_profit)),
        'daily_profit_m_vnd': daily_profit,
        'sold_units': sold_tot,
        'requested_units': req_tot,
        'fill_rate_pct': 100.0 * sold_tot / max(req_tot, 1.0),
        'lost_units': lost_tot,
        'expired_units': expired_tot,
        'cap_bind_pct': 100.0 * cap_bind_cnt / max(review_cnt, 1),
        'q_star': round(q_star, 4),
    }


def main():
    t0 = time.perf_counter()
    v12 = _load_mod('v12_mod', 'scripts/experiment_v12_master_rigor.py')
    rl_mod = _load_mod('benchmark_inventory_rl', 'scripts/benchmark_inventory_rl.py')

    print('=== PART A: 50 Real FreshRetailNet-50K Series Factorial Decomposition (5 Metrics + CVaR 10% + Day-Block CI) ===', flush=True)
    all_dates, top50, smap = v12._load_frn_top50_with_oos()
    origins = [62, 69, 76, 83, 90]
    pred_pe = np.zeros((35, 50), dtype=float)
    cqr_hi = np.zeros((35, 50), dtype=float)

    for w_i, tr_len in enumerate(origins):
        tr_dates = all_dates[:tr_len]
        ev_dates = all_dates[tr_len:tr_len + 7]
        raw_series = [
            {'values': [smap[k][d][0] for d in tr_dates], 'dates': tr_dates, 'stockout_hours': [smap[k][d][1] for d in tr_dates]}
            for k in top50
        ]
        m_l1 = GlobalPanelForecaster(
            horizon=7, min_history=28, loss='absolute_error', max_iter=180,
            max_depth=5, learning_rate=0.05, enable_cqr=True, strict_split_cqr=True, random_state=42,
        ).fit(raw_series)
        r0 = w_i * 7
        for s_idx, k in enumerate(top50):
            tr_vals = raw_series[s_idx]['values']
            tr_oos = raw_series[s_idx]['stockout_hours']
            hist_pairs = list(zip(tr_dates, tr_vals))
            p_ets = np.asarray(stat_forecast(hist_pairs, ev_dates, 'auto_ets_damped'), dtype=float)
            p_l1, _, p_hi = m_l1.predict(
                np.asarray(tr_vals), tr_dates, horizon=7, stockout_hours=np.asarray(tr_oos), return_intervals=True
            )
            p_l1_a = np.asarray(p_l1, dtype=float)
            p_hyb = 0.55 * p_l1_a + 0.45 * np.maximum(0.0, p_ets)
            half_hi = np.maximum(0.0, np.asarray(p_hi, dtype=float) - p_l1_a)
            pred_pe[r0:r0 + 7, s_idx] = p_hyb
            cqr_hi[r0:r0 + 7, s_idx] = p_hyb + half_hi

    hist_obs, eval_obs, hist_unc, eval_unc = [], [], [], []
    for k in top50:
        vals97 = [smap[k][d][0] for d in all_dates]
        oos97 = [smap[k][d][1] for d in all_dates]
        unc97 = v12._uncensor_causal_series(vals97, oos97, all_dates)
        hist_obs.append(vals97[:62])
        eval_obs.append(vals97[62:97])
        hist_unc.append(unc97[:62])
        eval_unc.append(unc97[62:97])

    part_a = {}
    for dem_label, h_list, e_list in [
        ('observed_sales_35d', hist_obs, eval_obs),
        ('uncensored_demand_Dhat_35d', hist_unc, eval_unc),
    ]:
        for rlabel, rcfg, extra_untiered in [
            ('fresh_7d_L1_R2', dict(shelf_life_days=7, lead_days=1, review_days=2, p_late=0.12, late_extra=2, fefo_cap_ratio=0.65, unit_cost=18000.0, unit_price=25200.0), False),
            ('chilled_14d_L5_Rauto3', dict(shelf_life_days=14, lead_days=5, review_days=3, p_late=0.12, late_extra=3, fefo_cap_ratio=0.65, unit_cost=18000.0, unit_price=24500.0), True),
        ]:
            key = f'{dem_label}__{rlabel}'
            pol_specs = [
                ('base_stock_q85_nocap', rcfg),
                ('base_stock_qstar_nocap', rcfg),
                ('base_stock_qstar_fefo', rcfg),
            ]
            if extra_untiered:
                rcfg_r16 = dict(rcfg)
                rcfg_r16['review_days'] = 16
                pol_specs.append(('panel_ets_nv_fefo_R16_untiered', rcfg_r16))
            pol_specs.extend([
                ('panel_ets_nv_fefo_iid', rcfg),
                ('panel_ets_cqr_fefo_iid', rcfg),
                ('panel_ets_cqr_fefo_newey_west', rcfg),
                ('panel_ets_cqr_fefo_block_var', rcfg),
            ])

            prof_vecs = {}
            daily_mats = {}
            out_reg = {}
            for pname, cfg_use in pol_specs:
                sim_policy = 'panel_ets_nv_fefo_iid' if pname == 'panel_ets_nv_fefo_R16_untiered' else pname
                res_50 = [
                    _simulate_real_demand_detailed(
                        v12, h_list[i], e_list[i], pred_pe[:, i].tolist(), cqr_hi[:, i].tolist(),
                        policy=sim_policy, rng=np.random.default_rng(10000 + i), **cfg_use,
                    )
                    for i in range(50)
                ]
                pa = np.array([r['profit_m_vnd'] for r in res_50])
                dmat = np.column_stack([r['daily_profit_m_vnd'] for r in res_50])  # (35, 50)
                prof_vecs[pname] = pa
                daily_mats[pname] = dmat
                tot_sold = sum(r['sold_units'] for r in res_50)
                tot_req = sum(r['requested_units'] for r in res_50)
                out_reg[pname] = {
                    'profit_mean_m_vnd': round(float(np.mean(pa)), 2),
                    'profit_ci95_dayblock_b3': _day_block_bootstrap_profit_ci(dmat, block_len=3),
                    'fill_rate_pct': round(100.0 * tot_sold / max(tot_req, 1.0), 2),
                    'lost_mean_units': round(float(np.mean([r['lost_units'] for r in res_50])), 1),
                    'expired_mean_units': round(float(np.mean([r['expired_units'] for r in res_50])), 1),
                    'cvar10_profit_m_vnd': round(_cvar10(pa), 2),
                    'cap_bind_pct': round(float(np.mean([r['cap_bind_pct'] for r in res_50])), 1),
                    'q_star': res_50[0]['q_star'],
                }

            bs_ref = prof_vecs['base_stock_qstar_fefo']
            bs_dmat = daily_mats['base_stock_qstar_fefo']
            for pname in out_reg:
                if pname != 'base_stock_qstar_fefo':
                    diff = prof_vecs[pname] - bs_ref
                    sd_d = float(np.std(diff, ddof=1))
                    out_reg[pname]['delta_vs_bs_qstar_fefo_m_vnd'] = round(float(np.mean(diff)), 2)
                    out_reg[pname]['delta_ci95_dayblock_b3'] = _day_block_bootstrap_profit_ci(daily_mats[pname] - bs_dmat, block_len=3)
                    out_reg[pname]['cohens_dz_vs_bs_qstar_fefo'] = round(float(np.mean(diff) / sd_d) if sd_d > 1e-9 else 0.0, 3)
                    out_reg[pname]['wins_of_50'] = int(np.sum(diff > 0.0))

            cqr_inc = prof_vecs['panel_ets_cqr_fefo_iid'] - prof_vecs['panel_ets_nv_fefo_iid']
            out_reg['marginal_cqr_radius_vs_emp_sd'] = {
                'delta_m_vnd': round(float(np.mean(cqr_inc)), 2),
                'ci95_dayblock_b3': _day_block_bootstrap_profit_ci(
                    daily_mats['panel_ets_cqr_fefo_iid'] - daily_mats['panel_ets_nv_fefo_iid'], block_len=3
                ),
                'cohens_dz': round(float(np.mean(cqr_inc) / max(1e-9, float(np.std(cqr_inc, ddof=1)))), 3),
            }
            part_a[key] = out_reg
            print(f'\n  --- {key} ---', flush=True)
            for pname, row in out_reg.items():
                if pname == 'marginal_cqr_radius_vs_emp_sd':
                    print(f"    [Pure CQR radius delta vs emp sd]: {row['delta_m_vnd']:+.2f}M CI={row['ci95_dayblock_b3']} dz={row['cohens_dz']:.2f}", flush=True)
                else:
                    print(
                        f"    {pname:32s}: prof={row['profit_mean_m_vnd']:6.2f}M {row['profit_ci95_dayblock_b3']} "
                        f"| FR={row['fill_rate_pct']:5.2f}% | lost={row['lost_mean_units']:6.1f} | exp={row['expired_mean_units']:5.1f} "
                        f"| CVaR10={row['cvar10_profit_m_vnd']:6.2f}M",
                        flush=True,
                    )

    print('\n=== PART B: 30-Seed Multi-Regime Controlled Simulation (Same R=7, 5 Policies, 5 Metrics + CVaR 10%) ===', flush=True)

    def _act_for_days(tgt_days: float) -> int:
        return min(range(len(TARGET_COVER_DAYS)), key=lambda i: abs(TARGET_COVER_DAYS[i] - tgt_days))

    seeds = list(range(42, 72))
    part_b = {}
    modes = ('static_21d', 'bs_fixed85_nocap', 'bs_qstar_nocap', 'bs_qstar_fefo_cap', 'nv_fefo_r7')
    for regime in ('baseline', 'demand_surge', 'supply_shock'):
        buckets = {m: {'p': [], 'fr': [], 'lost': [], 'exp': []} for m in modes}
        for s in seeds:
            ds = rl_mod.build_series(s, regime)
            ep_res = {m: [] for m in modes}
            for store in (1, 2):
                for prod in range(1, 13):
                    for mode in modes:
                        env = rl_mod.make_env(ds, store, prod)
                        lead_days = 2 + env.supplier % 4
                        done = False
                        while not done:
                            rate = env.demand_rate
                            std_d = max(0.15 * rate, float(np.std(env.demand_history[-14:])))
                            if mode == 'static_21d':
                                act = env.heuristic_action()
                            elif mode == 'nv_fefo_r7':
                                q_u = newsvendor_order_quantity(
                                    rate, env.on_hand, env.pipeline, env.purchase_multiple,
                                    lead_days=lead_days, review_days=7, demand_std=std_d,
                                    unit_price=env.unit_price, unit_cost=env.unit_cost,
                                    shelf_life_days=env.shelf_life_days,
                                )
                                act = 0 if q_u <= 0 else _act_for_days((env.inventory_position + q_u) / max(rate, 0.1))
                            else:
                                h_bs = lead_days + 7
                                c_u = max(1e-6, env.unit_price - env.unit_cost)
                                c_o = max(1e-6, env.unit_cost * 0.20 * (h_bs / 365.0) + (env.unit_cost * h_bs / max(1.0, float(env.shelf_life_days))))
                                q_st = min(0.975, max(0.50, c_u / (c_u + c_o)))
                                q_use = 0.85 if mode == 'bs_fixed85_nocap' else q_st
                                hist = env.demand_history[-56:]
                                rsums = [sum(hist[i:i + h_bs]) for i in range(max(1, len(hist) - h_bs + 1))]
                                tgt = math.ceil(float(np.quantile(rsums, q_use))) if rsums else math.ceil(rate * h_bs)
                                if mode == 'bs_qstar_fefo_cap':
                                    h_max = max(5, int(math.floor(0.65 * env.shelf_life_days)))
                                    tgt = min(tgt, math.ceil(rate * h_max))
                                q_u = max(0, tgt - env.inventory_position)
                                act = 0 if q_u <= 0 else _act_for_days((env.inventory_position + q_u) / max(rate, 0.1))
                            _, _, done, _ = env.step(act)
                        ep_res[mode].append(env.metrics())
            for mode in modes:
                sm = rl_mod.summarize(ep_res[mode])
                buckets[mode]['p'].append(sm['profit'] / 1e6)
                buckets[mode]['fr'].append(sm['service_level'] * 100.0)
                buckets[mode]['lost'].append(float(sum(m['lost_units'] for m in ep_res[mode])))
                buckets[mode]['exp'].append(sm['expired_units'])

        nv_a = np.asarray(buckets['nv_fefo_r7']['p'])
        reg_out = {}
        for mode in modes:
            pa = np.asarray(buckets[mode]['p'])
            row = {
                'profit_mean_m_vnd': round(float(np.mean(pa)), 2),
                'profit_ci95_boot': _bootstrap_ci(pa),
                'fill_rate_pct': round(float(np.mean(buckets[mode]['fr'])), 2),
                'lost_mean_units': round(float(np.mean(buckets[mode]['lost'])), 1),
                'expired_mean_units': round(float(np.mean(buckets[mode]['exp'])), 1),
                'cvar10_profit_m_vnd': round(_cvar10(pa), 2),
            }
            if mode != 'nv_fefo_r7':
                diff = nv_a - pa
                sd_d = float(np.std(diff, ddof=1))
                row['nv_minus_mode_m_vnd'] = round(float(np.mean(diff)), 2)
                row['nv_minus_mode_ci95'] = _bootstrap_ci(diff)
                row['nv_cohens_dz'] = round(float(np.mean(diff) / sd_d) if sd_d > 1e-9 else 0.0, 2)
                row['nv_wins_of_30'] = int(np.sum(diff > 0.0))
            reg_out[mode] = row
        part_b[regime] = reg_out
        print(f'\n  --- 30-Seed Regime: {regime} ---', flush=True)
        for mode, row in reg_out.items():
            print(
                f"    {mode:20s}: prof={row['profit_mean_m_vnd']:6.2f}M {row['profit_ci95_boot']} "
                f"| FR={row['fill_rate_pct']:5.2f}% | lost={row['lost_mean_units']:7.1f} | exp={row['expired_mean_units']:5.1f} "
                f"| CVaR10={row['cvar10_profit_m_vnd']:6.2f}M",
                flush=True,
            )

    payload = {
        'generated_at': datetime.now(timezone.utc).isoformat(),
        'elapsed_seconds': round(time.perf_counter() - t0, 2),
        'description': 'Controlled inventory policy factorial decomposition reporting all 5 metrics (Profit+CI, Fill Rate, Lost Units, Expired Units, CVaR_10%)',
        'part_a_real_demand_50_series': part_a,
        'part_b_30seed_multiregime_R7': part_b,
    }
    out_path = ROOT / 'docs' / 'EXPERIMENT-INVENTORY-FULL-DECOMPOSITION.json'
    out_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding='utf-8')
    print(f'\nSaved {out_path} in {payload["elapsed_seconds"]}s', flush=True)


if __name__ == '__main__':
    main()
