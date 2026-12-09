"""Rigorous FEFO Perishable Inventory Optimization Experiments (V6):
1. 1,000-Scenario Paired Risk & Tail-CVaR Benchmark (CVaR10% over 100 worst, CVaR3% over 30 worst)
   comparing Static-21d, Seasonal-Naive, YoY-Weekday, Conformal-Forecast, and Discrete-Pack Newsvendor.
2. 6-Level (+ Uncapped) FEFO Shelf-Life Cap Sensitivity (50%, 55%, 60%, 65%, 70%, 80%, 100%) across 1,000 paired scenarios.
3. Discrete Pack-Size Optimization Q in {0, m_pack, 2*m_pack, ...} vs Ceiling, Floor, and Hard-Cap-Guarded Ceiling
   across carton sizes m_pack in {6, 12, 24, 48}, quantifying exact S_cap overshoot, waste, stockouts, and net profit.
4. 30-Seed Multi-Regime Validation (baseline, demand_surge, supply_shock; seeds 42..71 = 720 episodes/regime).
"""

from __future__ import annotations

import importlib.util
import json
import math
import random
import sys
from datetime import date
from pathlib import Path
from statistics import NormalDist, mean

import numpy as np
from scipy import stats

sys.stdout.reconfigure(encoding='utf-8')
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))

from retail_app.forecast import newsvendor_order_quantity  # noqa: E402
from retail_app.forecast_models import evaluate, forecast  # noqa: E402
from retail_app.inventory_rl import InventoryEnv, TARGET_COVER_DAYS  # noqa: E402

_STD_NORM = NormalDist(0.0, 1.0)


def _normal_loss(z: float) -> float:
    """Standard Normal loss function L(z) = E[max(0, Z - z)] = phi(z) - z * (1 - Phi(z))."""
    if z > 8.0:
        return 0.0
    if z < -8.0:
        return -z
    return _STD_NORM.pdf(z) - z * (1.0 - _STD_NORM.cdf(z))


def discrete_pack_expected_cost_order(
    inv_pos: int,
    mu_d: float,
    sigma_d: float,
    lead_days: float,
    review_days: float,
    unit_cost: float,
    unit_price: float,
    shelf_life_days: int,
    pack_size: int,
    fefo_cap_ratio: float = 0.65,
    p_late: float = 0.12,
) -> tuple[int, int]:
    """Select Q in {0, m_pack, 2*m_pack, ...} minimizing expected shortage + holding/expiry + physical shelf-life penalty.

    Returns (optimal_Q, s_cap_target).
    """
    pack = max(1, int(pack_size))
    mu_d = max(0.1, float(mu_d))
    sigma_d = max(0.05 * mu_d, float(sigma_d))
    delay_days = 3.0
    eff_lead = float(lead_days) + p_late * delay_days
    sigma_lead = delay_days * math.sqrt(p_late * (1.0 - p_late))

    h_max = max(5.0, float(int(shelf_life_days * fefo_cap_ratio)))
    h_eff = min(eff_lead + float(review_days), h_max)

    c_u = max(1.0, float(unit_price - unit_cost) + 0.5 * float(unit_cost))
    c_hold = float(unit_cost) * 0.20 * (h_eff / 365.0)
    c_exp_rate = float(unit_cost) * (h_eff / max(1.0, float(shelf_life_days)))
    c_o = max(1.0, c_hold + c_exp_rate)

    q_star = min(0.975, max(0.50, c_u / (c_u + c_o)))
    sigma_h = max(0.5, math.sqrt(h_eff * (sigma_d ** 2) + (mu_d ** 2) * (sigma_lead ** 2)))
    mu_h = mu_d * h_eff
    s_nv = math.ceil(mu_h + _STD_NORM.inv_cdf(q_star) * sigma_h)
    s_cap = min(s_nv, math.ceil(mu_d * h_max))

    if inv_pos >= s_cap:
        return 0, s_cap

    hard_shelf_ceiling = mu_d * max(5.0, 0.85 * float(shelf_life_days))
    max_k = max(2, math.ceil((s_cap - inv_pos) / pack) + 1)
    best_q = 0
    best_cost = float('inf')
    for k in range(max_k + 1):
        q = k * pack
        s_after = inv_pos + q
        z = (s_after - mu_h) / sigma_h
        exp_short = sigma_h * _normal_loss(z)
        exp_over = (s_after - mu_h) + exp_short
        # Explicit penalty for exceeding physical shelf-life consumption capacity before expiration
        physical_excess = max(0.0, s_after - hard_shelf_ceiling)
        total_cost = c_u * exp_short + c_o * exp_over + float(unit_cost) * physical_excess
        if total_cost < best_cost:
            best_cost = total_cost
            best_q = q
    return best_q, s_cap


def bootstrap_ci(values, n_boot=2000, alpha=0.05, seed=42):
    rng = np.random.default_rng(seed)
    arr = np.asarray(values, dtype=float)
    idx = rng.integers(0, len(arr), size=(n_boot, len(arr)))
    means = arr[idx].mean(axis=1)
    return (
        float(arr.mean()),
        float(arr.std(ddof=1)),
        float(np.percentile(means, 100 * (alpha / 2))),
        float(np.percentile(means, 100 * (1 - alpha / 2))),
    )


def holm_adjust(p_values: dict[str, float]) -> dict[str, float]:
    ordered = sorted(p_values.items(), key=lambda item: item[1])
    adjusted = {}
    running_max = 0.0
    for rank, (name, pv) in enumerate(ordered):
        running_max = max(running_max, min(1.0, (len(ordered) - rank) * pv))
        adjusted[name] = running_max
    return adjusted


def _action_for_target_days(target_days):
    return min(range(len(TARGET_COVER_DAYS)), key=lambda i: abs(TARGET_COVER_DAYS[i] - target_days))


def generate_demand_scenario(history, days, scale, rng):
    recent = history[-364:]
    weekday_means = {
        wd: mean(val for day, val in recent if day.weekday() == wd)
        for wd in range(7)
    }
    kind = rng.choice(('stable', 'demand_surge', 'demand_drop', 'volatile', 'intermittent'))
    trend = rng.uniform(-0.15, 0.15)
    shock_start = rng.randint(14, 35)
    shock_duration = rng.randint(7, 28)
    shock_mult = (
        rng.uniform(1.25, 1.7) if kind == 'demand_surge'
        else rng.uniform(0.45, 0.8) if kind == 'demand_drop'
        else 1.0
    )
    vol = 0.4 if kind == 'volatile' else 0.18
    demand = []
    for idx, day in enumerate(days):
        base = weekday_means[day.weekday()] * scale
        tr_m = 1.0 + trend * idx / max(1, len(days) - 1)
        reg_m = shock_mult if (shock_start <= idx < shock_start + shock_duration) else 1.0
        if kind == 'intermittent' and rng.random() < 0.3:
            demand.append(0)
            continue
        noise = rng.lognormvariate(-0.5 * vol ** 2, vol)
        int_m = 1.0 / 0.7 if kind == 'intermittent' else 1.0
        demand.append(max(0, int(round(base * tr_m * reg_m * int_m * noise))))
    return demand


def _load_chain_train_and_forecasts():
    ml_dir = ROOT / 'artifacts' / 'ml'
    for p in sorted(ml_dir.glob('dataset-*.json'), key=lambda p: p.stat().st_mtime, reverse=True):
        obj = json.loads(p.read_text(encoding='utf-8'))
        if obj.get('end_date') == '2026-10-31':
            rows = obj['rows']
            train_rows = [r for r in rows if r['day'] <= '2026-08-31']
            test_rows = [r for r in rows if '2026-09-01' <= r['day'] <= '2026-10-31']
            chain_train_hist = [(date.fromisoformat(r['day']), float(r['units'])) for r in train_rows]
            test_dates = [date.fromisoformat(r['day']) for r in test_rows]
            naive_f = forecast(chain_train_hist, test_dates, 'seasonal_naive')
            yoy_eval = evaluate(chain_train_hist, horizon=28, nonnegative=True)
            yoy_f = forecast(chain_train_hist, test_dates, 'seasonal_yoy_weekday')
            conf_hw = float(yoy_eval.get('spread') or 0.0)
            return chain_train_hist, test_dates, naive_f, yoy_f, conf_hw
    raise RuntimeError('Dataset through 2026-10-31 not found in artifacts/ml')


def run_discrete_or_pack_episode(
    demands, history, start_day, sku_cfg, policy_name, seed, f_series, conf_hw,
    fefo_cap_ratio=0.65, pack_mode='discrete_expected_cost',
):
    env = InventoryEnv(
        demands=demands,
        history=history,
        start_date=start_day,
        unit_cost=sku_cfg['unit_cost'],
        unit_price=sku_cfg['unit_price'],
        shelf_life_days=sku_cfg['shelf_life_days'],
        purchase_multiple=sku_cfg['purchase_multiple'],
        supplier=sku_cfg['supplier'],
        seed=seed,
        scenario='baseline',
    )
    lead_days = 2 + sku_cfg['supplier'] % 4
    pack = sku_cfg['purchase_multiple']
    shelf = sku_cfg['shelf_life_days']

    orders_placed = 0
    overshoot_orders = 0
    overshoot_units_list = []

    for day_idx in range(len(demands)):
        if policy_name in ('Static-21d', 'Seasonal-Naive-Policy', 'YoY-Weekday-Policy', 'Conformal-Forecast-Policy'):
            max_safe_cover = max(7, int(shelf * 0.65))
            if policy_name == 'Static-21d':
                action = env.heuristic_action()
            else:
                horizon_end = min(len(f_series), day_idx + lead_days + 7)
                fw = f_series[day_idx:horizon_end]
                daily_f = mean(fw) if fw else env.demand_rate
                if policy_name == 'Seasonal-Naive-Policy':
                    target_days = min(14, max_safe_cover)
                    reorder_pt = daily_f * (lead_days + 3)
                elif policy_name == 'YoY-Weekday-Policy':
                    target_days = min(14, max_safe_cover)
                    reorder_pt = daily_f * (lead_days + 4)
                else:
                    safety_u = (conf_hw / max(daily_f, 1.0)) * 0.5
                    target_days = min(max_safe_cover, max(7, int(round(lead_days + 7 + safety_u))))
                    reorder_pt = daily_f * (lead_days + 4) + conf_hw * 0.35
                action = _action_for_target_days(target_days) if env.inventory_position < reorder_pt else 0
            env.step(action)
        else:
            # Continuous/pack-multiple Newsvendor policy via step_units
            horizon_end = min(len(f_series), day_idx + lead_days + 7)
            fw = f_series[day_idx:horizon_end]
            mu_d = max(0.1, mean(fw) if fw else env.demand_rate)
            sigma_d = max(0.15 * mu_d, float(np.std(env.demand_history[-14:])) if len(env.demand_history) >= 7 else 0.25 * mu_d)
            # Incorporate conformal half-width into demand uncertainty when available
            sigma_eff = max(sigma_d, conf_hw / 1.645) if conf_hw > 0 else sigma_d
            reorder_trigger = mu_d * (lead_days + 4) + 0.25 * sigma_eff * math.sqrt(lead_days + 4)

            if env.inventory_position >= reorder_trigger:
                q_order = 0
                s_cap = int(math.ceil(mu_d * max(5, int(shelf * fefo_cap_ratio))))
            else:
                q_opt, s_cap = discrete_pack_expected_cost_order(
                    inv_pos=env.inventory_position,
                    mu_d=mu_d,
                    sigma_d=sigma_eff,
                    lead_days=lead_days,
                    review_days=7.0,
                    unit_cost=sku_cfg['unit_cost'],
                    unit_price=sku_cfg['unit_price'],
                    shelf_life_days=shelf,
                    pack_size=pack,
                    fefo_cap_ratio=fefo_cap_ratio,
                )
                need = max(0, s_cap - env.inventory_position)
                if pack_mode == 'floor':
                    q_order = (need // pack) * pack
                elif pack_mode == 'ceiling':
                    q_order = int(math.ceil(need / pack) * pack) if need > 0 else 0
                elif pack_mode == 'guarded_ceiling':
                    q_ceil = int(math.ceil(need / pack) * pack) if need > 0 else 0
                    hard_lim = math.ceil(mu_d * max(5.0, 0.85 * shelf))
                    q_order = q_ceil if (env.inventory_position + q_ceil <= hard_lim) else (need // pack) * pack
                else:  # discrete_expected_cost
                    q_order = q_opt

            if q_order > 0:
                orders_placed += 1
                if env.inventory_position + q_order > s_cap:
                    overshoot_orders += 1
                    overshoot_units_list.append(int(env.inventory_position + q_order - s_cap))
            env.step_units(q_order)

    cap_cost = env.initial_capital * 0.12 * (len(demands) / 365.0)
    net_val = env.total_profit - cap_cost
    return {
        'net_value_m': net_val / 1e6,
        'requested': env.total_requested,
        'sold': env.total_sold,
        'lost': env.total_lost,
        'expired': env.total_expired,
        'orders_placed': orders_placed,
        'overshoot_orders': overshoot_orders,
        'overshoot_units_sum': sum(overshoot_units_list),
    }


def run_1000_paired_and_fefo_sensitivity(chain_train_hist, test_dates, naive_f, yoy_f, conf_hw) -> tuple[dict, dict, dict]:
    print('=== Running 1,000-Scenario Paired CVaR Benchmark & FEFO Cap Sensitivity ===', flush=True)
    skus = [
        dict(name='Fresh-Dairy-14d', unit_cost=18000, unit_price=24500, shelf_life_days=14, purchase_multiple=6, supplier=1, share=1.0 / 500.0),
        dict(name='Chilled-Yogurt-21d', unit_cost=12000, unit_price=16500, shelf_life_days=21, purchase_multiple=12, supplier=2, share=1.0 / 550.0),
        dict(name='Dry-Snack-120d', unit_cost=25000, unit_price=34000, shelf_life_days=120, purchase_multiple=10, supplier=3, share=1.0 / 600.0),
    ]
    policies = [
        'Static-21d', 'Seasonal-Naive-Policy', 'YoY-Weekday-Policy',
        'Conformal-Forecast-Policy', 'Discrete-Pack-Newsvendor-FEFO',
    ]
    cap_levels = [0.50, 0.55, 0.60, 0.65, 0.70, 0.80, 1.00]

    pol_res = {p: [] for p in policies}
    cap_res = {c: [] for c in cap_levels}

    # Pre-generate 1,000 paired scenario inputs (seeds 100..1099) so all policies & cap levels share identical demand paths!
    scenarios_data = []
    for seed in range(100, 1100):
        rng = random.Random(seed)
        sku_items = []
        for sku in skus:
            scale = sku['share'] * rng.uniform(0.85, 1.15)
            hist_rng = random.Random(seed * 1000 + sku['supplier'])
            hist_u = [
                max(0, int(round(v * scale * hist_rng.lognormvariate(-0.5 * 0.12 ** 2, 0.12))))
                for _, v in chain_train_hist[-56:]
            ]
            dem_rng = random.Random(seed * 10000 + sku['supplier'])
            dem_u = generate_demand_scenario(chain_train_hist, test_dates, scale, dem_rng)
            sku_items.append((sku, hist_u, dem_u, [max(0.1, v * scale) for v in naive_f], [max(0.1, v * scale) for v in yoy_f], conf_hw * scale))
        scenarios_data.append((seed, sku_items))

    # 1. Evaluate 5 policies across all 1,000 paired scenarios
    for seed, sku_items in scenarios_data:
        for p in policies:
            tot = dict(net_value_m=0.0, requested=0, sold=0, lost=0, expired=0)
            for sku, hist_u, dem_u, nf, yf, hw in sku_items:
                fs = nf if p == 'Seasonal-Naive-Policy' else yf
                ep = run_discrete_or_pack_episode(dem_u, hist_u, date(2026, 9, 1), sku, p, seed, fs, hw, fefo_cap_ratio=0.65, pack_mode='discrete_expected_cost')
                for k in tot:
                    tot[k] += ep[k]
            pol_res[p].append(tot)

        # 2. Evaluate FEFO cap sensitivity (50%..100%) on perishable items (14d dairy + 21d yogurt) across all 1,000 scenarios
        for cap in cap_levels:
            tot_c = dict(net_value_m=0.0, requested=0, sold=0, lost=0, expired=0)
            for sku, hist_u, dem_u, _, yf, hw in sku_items[:2]:  # strictly perishable SKUs (14d & 21d)
                ep = run_discrete_or_pack_episode(dem_u, hist_u, date(2026, 9, 1), sku, 'Newsvendor-Cap', seed, yf, hw, fefo_cap_ratio=cap, pack_mode='discrete_expected_cost')
                for k in tot_c:
                    tot_c[k] += ep[k]
            cap_res[cap].append(tot_c)

    # Summarize 1,000-scenario policies
    base_net = np.asarray([r['net_value_m'] for r in pol_res['Static-21d']], dtype=float)
    raw_pvals = {}
    pol_summary = {}
    for p in policies:
        vals = np.asarray([r['net_value_m'] for r in pol_res[p]], dtype=float)
        sv = np.sort(vals)
        m, sd, lo, hi = bootstrap_ci(vals)
        req_s = sum(r['requested'] for r in pol_res[p])
        sold_s = sum(r['sold'] for r in pol_res[p])
        if p != 'Static-21d':
            delta = vals - base_net
            dm, _, dlo, dhi = bootstrap_ci(delta, seed=99)
            _, pv = stats.wilcoxon(delta)
            raw_pvals[p] = float(pv)
        else:
            dm, dlo, dhi = 0.0, 0.0, 0.0
        pol_summary[p] = {
            'n_scenarios': 1000,
            'mean_net_m_vnd': round(m, 2),
            'sd_net_m_vnd': round(sd, 2),
            'ci95_net_m_vnd': [round(lo, 2), round(hi, 2)],
            'paired_delta_vs_static_m_vnd': round(dm, 2),
            'paired_delta_ci95_m_vnd': [round(dlo, 2), round(dhi, 2)],
            'cvar_10pct_worst100_m_vnd': round(float(np.mean(sv[:100])), 2),
            'cvar_3pct_worst30_m_vnd': round(float(np.mean(sv[:30])), 2),
            'service_level_pct': round(sold_s / max(req_s, 1) * 100.0, 2),
            'mean_lost_units': round(float(np.mean([r['lost'] for r in pol_res[p]])), 1),
            'mean_expired_units': round(float(np.mean([r['expired'] for r in pol_res[p]])), 1),
        }
    adj_p = holm_adjust(raw_pvals)
    for p, ap in adj_p.items():
        pol_summary[p]['wilcoxon_holm_p_vs_static'] = ap

    # Summarize FEFO cap sensitivity (perishable 14d + 21d SKUs, 1,000 scenarios)
    cap_summary = {}
    for cap in cap_levels:
        vals = np.asarray([r['net_value_m'] for r in cap_res[cap]], dtype=float)
        sv = np.sort(vals)
        m, sd, lo, hi = bootstrap_ci(vals)
        req_s = sum(r['requested'] for r in cap_res[cap])
        sold_s = sum(r['sold'] for r in cap_res[cap])
        cap_summary[f'{int(round(cap * 100))}pct'] = {
            'fefo_cap_ratio': cap,
            'mean_net_m_vnd': round(m, 2),
            'sd_net_m_vnd': round(sd, 2),
            'ci95_net_m_vnd': [round(lo, 2), round(hi, 2)],
            'cvar_10pct_m_vnd': round(float(np.mean(sv[:100])), 2),
            'cvar_3pct_m_vnd': round(float(np.mean(sv[:30])), 2),
            'service_level_pct': round(sold_s / max(req_s, 1) * 100.0, 2),
            'mean_lost_units': round(float(np.mean([r['lost'] for r in cap_res[cap]])), 1),
            'mean_expired_units': round(float(np.mean([r['expired'] for r in cap_res[cap]])), 1),
        }

    # 3. Discrete Pack-Size Rounding Analysis across m_pack in {6, 12, 24, 48} on 500 paired perishable scenarios
    print('=== Running Discrete Pack-Size Optimization vs Ceiling / Floor / Guarded-Ceiling ===', flush=True)
    pack_sizes = [6, 12, 24, 48]
    pack_modes = ('floor', 'ceiling', 'guarded_ceiling', 'discrete_expected_cost')
    pack_report = {}
    for mp in pack_sizes:
        mode_stats = {}
        for mode in pack_modes:
            nets, losts, exps, reqs, solds = [], [], [], 0, 0
            tot_orders, tot_overshoot_orders, tot_overshoot_units = 0, 0, 0
            for seed, sku_items in scenarios_data[:500]:
                sn, sl, se = 0.0, 0, 0
                for sku, hist_u, dem_u, _, yf, hw in sku_items[:2]:
                    sku_mod = {**sku, 'purchase_multiple': mp}
                    ep = run_discrete_or_pack_episode(dem_u, hist_u, date(2026, 9, 1), sku_mod, 'Pack-Test', seed, yf, hw, fefo_cap_ratio=0.65, pack_mode=mode)
                    sn += ep['net_value_m']
                    sl += ep['lost']
                    se += ep['expired']
                    reqs += ep['requested']
                    solds += ep['sold']
                    tot_orders += ep['orders_placed']
                    tot_overshoot_orders += ep['overshoot_orders']
                    tot_overshoot_units += ep['overshoot_units_sum']
                nets.append(sn)
                losts.append(sl)
                exps.append(se)
            arr = np.asarray(nets, dtype=float)
            sv = np.sort(arr)
            mode_stats[mode] = {
                'mean_net_m_vnd': round(float(np.mean(arr)), 2),
                'cvar_10pct_m_vnd': round(float(np.mean(sv[:50])), 2),
                'service_level_pct': round(solds / max(reqs, 1) * 100.0, 2),
                'mean_lost_units': round(float(np.mean(losts)), 1),
                'mean_expired_units': round(float(np.mean(exps)), 1),
                'orders_exceeding_scap_pct': round(tot_overshoot_orders / max(tot_orders, 1) * 100.0, 2),
                'mean_overshoot_units_when_exceeding': round(tot_overshoot_units / max(tot_overshoot_orders, 1), 2),
            }
        pack_report[f'pack_{mp}'] = mode_stats

    return pol_summary, cap_summary, pack_report


def run_30seed_multiregime() -> dict:
    """30-seed multi-regime validation (seeds 42..71, 2 stores x 12 SKUs = 720 episodes/regime) comparing Newsvendor+FEFO vs Static-21d."""
    print('=== Running 30-Seed Multi-Regime Validation (720 episodes/regime) ===', flush=True)
    rl_spec = importlib.util.spec_from_file_location('benchmark_inventory_rl', ROOT / 'scripts' / 'benchmark_inventory_rl.py')
    rl_mod = importlib.util.module_from_spec(rl_spec)
    rl_spec.loader.exec_module(rl_mod)

    seeds = list(range(42, 72))
    out = {}
    for regime in ('baseline', 'demand_surge', 'supply_shock'):
        nv_profits, st_profits = [], []
        nv_exp, st_exp = [], []
        nv_srv, st_srv = [], []
        for s in seeds:
            ds = rl_mod.build_series(s, regime)
            st_ep, nv_ep = [], []
            for store in (1, 2):
                for prod in range(1, 13):
                    # Static-21d
                    st_ep.append(rl_mod.run_episode(ds, store, prod, agent=None))
                    # Newsvendor + FEFO mapped to discrete env actions (fair exact comparison with Table 3.7)
                    env = rl_mod.make_env(ds, store, prod)
                    lead_days = 2 + env.supplier % 4
                    done = False
                    while not done:
                        rate = env.demand_rate
                        std_d = max(0.15 * rate, float(np.std(env.demand_history[-14:])))
                        expiring = sum(
                            lot.quantity for lot in env.lots
                            if lot.expires_on <= env.current_date + rl_mod.timedelta(days=7)
                        )
                        q_units = newsvendor_order_quantity(
                            available=env.on_hand,
                            incoming=env.pipeline,
                            daily_rate=rate,
                            purchase_multiple=env.purchase_multiple,
                            lead_days=lead_days,
                            review_days=14,
                            unit_cost=env.unit_cost,
                            unit_price=env.unit_price,
                            demand_std=std_d,
                            shelf_life_days=env.shelf_life_days,
                            expiring_waste_units=expiring,
                            supplier_late_pct=12.0 if regime != 'supply_shock' else 35.0,
                        )
                        if q_units <= 0:
                            act = 0
                        else:
                            tgt_days = (env.inventory_position + q_units) / max(rate, 0.1)
                            act = _action_for_target_days(tgt_days)
                        _, _, done, _ = env.step(act)
                    nv_ep.append(env.metrics())
            st_sum = rl_mod.summarize(st_ep)
            nv_sum = rl_mod.summarize(nv_ep)
            st_profits.append(st_sum['profit'] / 1e6)
            nv_profits.append(nv_sum['profit'] / 1e6)
            st_exp.append(st_sum['expired_units'])
            nv_exp.append(nv_sum['expired_units'])
            st_srv.append(st_sum['service_level'] * 100.0)
            nv_srv.append(nv_sum['service_level'] * 100.0)

        nv_arr = np.asarray(nv_profits)
        st_arr = np.asarray(st_profits)
        diff = nv_arr - st_arr
        _, pv = stats.wilcoxon(diff)
        dm, dsd, dlo, dhi = bootstrap_ci(diff)
        out[regime] = {
            'n_seeds': len(seeds),
            'episodes_per_seed': 24,
            'total_episodes': len(seeds) * 24,
            'newsvendor_profit_mean_m_vnd': round(float(np.mean(nv_arr)), 2),
            'newsvendor_profit_sd_m_vnd': round(float(np.std(nv_arr, ddof=1)), 2),
            'static21d_profit_mean_m_vnd': round(float(np.mean(st_arr)), 2),
            'static21d_profit_sd_m_vnd': round(float(np.std(st_arr, ddof=1)), 2),
            'paired_gain_mean_m_vnd': round(dm, 2),
            'paired_gain_ci95_m_vnd': [round(dlo, 2), round(dhi, 2)],
            'win_seeds': int(np.sum(diff > 0)),
            'wilcoxon_p': float(pv),
            'newsvendor_expired_mean': round(float(np.mean(nv_exp)), 1),
            'static21d_expired_mean': round(float(np.mean(st_exp)), 1),
            'expired_reduction_pct': round((1.0 - float(np.sum(nv_exp)) / max(float(np.sum(st_exp)), 1.0)) * 100.0, 2),
            'newsvendor_service_pct': round(float(np.mean(nv_srv)), 2),
            'static21d_service_pct': round(float(np.mean(st_srv)), 2),
        }
    return out


def main() -> None:
    from datetime import datetime
    chain_train_hist, test_dates, naive_f, yoy_f, conf_hw = _load_chain_train_and_forecasts()
    pol_1000, cap_sens, pack_opt = run_1000_paired_and_fefo_sensitivity(chain_train_hist, test_dates, naive_f, yoy_f, conf_hw)
    regimes_30 = run_30seed_multiregime()

    report = {
        'generated_at': datetime.now().isoformat(timespec='seconds'),
        'paired_1000_scenarios': pol_1000,
        'fefo_cap_sensitivity_1000_scenarios': cap_sens,
        'discrete_pack_rounding_500_scenarios': pack_opt,
        'multiregime_30_seeds': regimes_30,
    }
    out_path = ROOT / 'docs' / 'EXPERIMENT-INVENTORY-RIGOR-V6.json'
    out_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding='utf-8')
    print(f'Wrote {out_path}')


if __name__ == '__main__':
    main()
