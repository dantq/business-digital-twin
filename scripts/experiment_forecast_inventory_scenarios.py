"""100-scenario paired simulation connecting forecasts to the FEFO inventory policy.

Uses training-only demand history to generate independent synthetic demand paths for 61 days.
The economic inputs are assumptions, not measured business costs or margins.
"""
import json
import hashlib
import random
import sys
from datetime import date
from pathlib import Path
from statistics import mean, median

import numpy as np
from scipy import stats

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))

from retail_app.forecast_models import forecast, evaluate
from retail_app.inventory_rl import InventoryEnv, TARGET_COVER_DAYS

sys.stdout.reconfigure(encoding='utf-8')


def bootstrap_ci(values, n_boot=2000, alpha=0.05, seed=42):
    rng = np.random.default_rng(seed)
    arr = np.asarray(values, dtype=float)
    means = [float(rng.choice(arr, size=len(arr), replace=True).mean()) for _ in range(n_boot)]
    lo = float(np.percentile(means, 100 * (alpha / 2)))
    hi = float(np.percentile(means, 100 * (1 - alpha / 2)))
    return float(arr.mean()), lo, hi


def holm_adjust(p_values):
    ordered = sorted(p_values.items(), key=lambda item: item[1])
    adjusted = {}
    running_max = 0.0
    for rank, (name, p_value) in enumerate(ordered):
        running_max = max(running_max, min(1.0, (len(ordered) - rank) * p_value))
        adjusted[name] = running_max
    return adjusted


def _action_for_target_days(target_days):
    best_idx = 0
    best_diff = float('inf')
    for idx, cov in enumerate(TARGET_COVER_DAYS):
        diff = abs(cov - target_days)
        if diff < best_diff:
            best_diff = diff
            best_idx = idx
    return best_idx


def generate_demand_scenario(history, days, scale, rng):
    """Generate an independent train-conditioned demand path for one paired scenario."""
    recent = history[-364:]
    weekday_means = {
        weekday: mean(value for day, value in recent if day.weekday() == weekday)
        for weekday in range(7)
    }
    kind = rng.choice(('stable', 'demand_surge', 'demand_drop', 'volatile', 'intermittent'))
    trend = rng.uniform(-0.15, 0.15)
    shock_start = rng.randint(14, 35)
    shock_duration = rng.randint(7, 28)
    shock_multiplier = (
        rng.uniform(1.25, 1.7) if kind == 'demand_surge'
        else rng.uniform(0.45, 0.8) if kind == 'demand_drop'
        else 1.0
    )
    volatility = 0.4 if kind == 'volatile' else 0.18
    demand = []
    for index, day in enumerate(days):
        baseline = weekday_means[day.weekday()] * scale
        trend_multiplier = 1.0 + trend * index / max(1, len(days) - 1)
        in_shock = shock_start <= index < shock_start + shock_duration
        regime_multiplier = shock_multiplier if in_shock else 1.0
        if kind == 'intermittent' and rng.random() < 0.3:
            demand.append(0)
            continue
        noise = rng.lognormvariate(-0.5 * volatility**2, volatility)
        intermittent_scale = 1.0 / 0.7 if kind == 'intermittent' else 1.0
        demand.append(max(0, int(round(
            baseline * trend_multiplier * regime_multiplier * intermittent_scale * noise
        ))))
    return demand, dict(
        kind=kind,
        trend_pct=round(trend * 100, 2),
        shock_start=shock_start if kind in {'demand_surge', 'demand_drop'} else None,
        shock_duration=shock_duration if kind in {'demand_surge', 'demand_drop'} else None,
        shock_multiplier=round(shock_multiplier, 3) if kind in {'demand_surge', 'demand_drop'} else None,
    )


def run_episode(demands, history, start_day, sku_cfg, policy_name, seed, forecast_series, conformal_half_width):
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
    max_safe_cover = max(7, int(sku_cfg['shelf_life_days'] * 0.65))
    for day_idx in range(len(demands)):
        if policy_name == 'Static-21d':
            action = env.heuristic_action()
        else:
            # Look ahead over lead_days + review window (7 days)
            horizon_end = min(len(forecast_series), day_idx + lead_days + 7)
            f_window = forecast_series[day_idx:horizon_end]
            daily_f = mean(f_window) if f_window else env.demand_rate
            if policy_name == 'Seasonal-Naive-Policy':
                target_days = min(14, max_safe_cover)
                reorder_pt = daily_f * (lead_days + 3)
            elif policy_name == 'YoY-Weekday-Policy':
                target_days = min(14, max_safe_cover)
                reorder_pt = daily_f * (lead_days + 4)
            else:  # Conformal-Forecast-Policy
                # Add conformal safety stock scaled to lead time, capped by shelf life
                safety_units = (conformal_half_width / max(daily_f, 1.0)) * 0.5
                desired_cover = min(max_safe_cover, max(7, int(round(lead_days + 7 + safety_units))))
                target_days = desired_cover
                reorder_pt = daily_f * (lead_days + 4) + conformal_half_width * 0.35
            action = _action_for_target_days(target_days) if env.inventory_position < reorder_pt else 0
        env.step(action)

    # Capital cost: 12% p.a. over 61 days on initial capital
    capital_cost = env.initial_capital * 0.12 * (len(demands) / 365.0)
    net_economic_value = env.total_profit - capital_cost
    return dict(
        net_economic_value=net_economic_value,
        total_profit=env.total_profit,
        holding_cost=env.total_holding_cost,
        shortage_penalty=env.total_shortage_penalty,
        lost_units=env.total_lost,
        expired_units=env.total_expired,
        sold_units=env.total_sold,
        capital_cost=capital_cost,
    )


def main():
    # Find latest dataset <= 2026-10-31
    ml_dir = ROOT / 'artifacts' / 'ml'
    candidates = sorted(ml_dir.glob('dataset-*.json'), key=lambda p: p.stat().st_mtime, reverse=True)
    eval_ds = None
    eval_ds_path = None
    for p in candidates:
        obj = json.loads(p.read_text(encoding='utf-8'))
        if obj.get('end_date') == '2026-10-31':
            eval_ds = obj
            eval_ds_path = p
            break
    if eval_ds is None:
        raise RuntimeError('Dataset through 2026-10-31 not found; run export_ml_data.py --through 2026-10-31 first.')

    rows = eval_ds['rows']
    train_rows = [r for r in rows if r['day'] <= '2026-08-31']
    test_rows = [r for r in rows if '2026-09-01' <= r['day'] <= '2026-10-31']
    assert len(test_rows) == 61, f'Expected 61 calendar dates in Sep-Oct 2026, got {len(test_rows)}'

    # Use training history only to condition simulated scenarios; held-out actuals are not sampled.
    chain_train_hist = [(date.fromisoformat(r['day']), float(r['units'])) for r in train_rows]
    test_dates = [date.fromisoformat(r['day']) for r in test_rows]

    # Precompute chain-level forecasts strictly from <= 2026-08-31
    naive_chain_f = forecast(chain_train_hist, test_dates, 'seasonal_naive')
    yoy_eval = evaluate(chain_train_hist, horizon=28, nonnegative=True)
    yoy_chain_f = forecast(chain_train_hist, test_dates, 'seasonal_yoy_weekday')
    conformal_chain_hw = float(yoy_eval.get('spread') or 0.0)

    sku_archetypes = [
        dict(name='Fresh-Dairy-14d', unit_cost=18000, unit_price=24500, shelf_life_days=14, purchase_multiple=6, supplier=1, share=1.0 / 500.0),
        dict(name='Chilled-Yogurt-21d', unit_cost=12000, unit_price=16500, shelf_life_days=21, purchase_multiple=12, supplier=2, share=1.0 / 550.0),
        dict(name='Dry-Snack-120d', unit_cost=25000, unit_price=34000, shelf_life_days=120, purchase_multiple=10, supplier=3, share=1.0 / 600.0),
    ]

    policies = ['Static-21d', 'Seasonal-Naive-Policy', 'YoY-Weekday-Policy', 'Conformal-Forecast-Policy']
    results = {p: [] for p in policies}
    scenario_manifest = []

    for seed in range(100, 200):
        rng = random.Random(seed)
        seed_totals = {p: dict(net_economic_value=0.0, lost_units=0, expired_units=0, holding_cost=0.0) for p in policies}
        seed_scenarios = {}
        for sku in sku_archetypes:
            scale = sku['share'] * rng.uniform(0.85, 1.15)
            hist_rng = random.Random(seed * 1000 + sku['supplier'])
            hist_u = [
                max(0, int(round(v * scale * hist_rng.lognormvariate(-0.5 * 0.12**2, 0.12))))
                for _, v in chain_train_hist[-56:]
            ]
            demand_rng = random.Random(seed * 10000 + sku['supplier'])
            dem_u, scenario = generate_demand_scenario(
                chain_train_hist, test_dates, scale, demand_rng,
            )
            nf = [max(0.1, v * scale) for v in naive_chain_f]
            yf = [max(0.1, v * scale) for v in yoy_chain_f]
            hw = conformal_chain_hw * scale
            input_bytes = json.dumps(
                {'history': hist_u, 'demand': dem_u}, separators=(',', ':')
            ).encode('ascii')
            seed_scenarios[sku['name']] = {
                **scenario,
                'paired_policy_input_sha256': hashlib.sha256(input_bytes).hexdigest(),
            }

            for p in policies:
                f_series = nf if p == 'Seasonal-Naive-Policy' else yf
                ep = run_episode(dem_u, hist_u, date(2026, 9, 1), sku, p, seed, f_series, hw)
                seed_totals[p]['net_economic_value'] += ep['net_economic_value']
                seed_totals[p]['lost_units'] += ep['lost_units']
                seed_totals[p]['expired_units'] += ep['expired_units']
                seed_totals[p]['holding_cost'] += ep['holding_cost']

        for p in policies:
            results[p].append(seed_totals[p])
        scenario_manifest.append(dict(seed=seed, sku_scenarios=seed_scenarios))

    base_vals = [r['net_economic_value'] for r in results['Static-21d']]
    base_waste = [r['lost_units'] + r['expired_units'] for r in results['Static-21d']]
    base_expired = [r['expired_units'] for r in results['Static-21d']]
    summary = {}
    for p in policies:
        vals = [r['net_economic_value'] for r in results[p]]
        wastes = [r['lost_units'] + r['expired_units'] for r in results[p]]
        expireds = [r['expired_units'] for r in results[p]]
        sorted_vals = sorted(vals)
        worst_10 = sorted_vals[:10]
        worst_3 = sorted_vals[:3]
        m, lo, hi = bootstrap_ci(vals)
        p_val = None
        p_waste = None
        p_expired = None
        paired_delta = None
        if p != 'Static-21d':
            paired_delta = [value - base for value, base in zip(vals, base_vals)]
            _, p_val = stats.wilcoxon(paired_delta)
            _, p_waste = stats.wilcoxon(wastes, base_waste)
            _, p_expired = stats.wilcoxon(expireds, base_expired)
            p_val = float(p_val)
            p_waste = float(p_waste)
            p_expired = float(p_expired)
            delta_mean, delta_low, delta_high = bootstrap_ci(
                paired_delta, seed=42 + policies.index(p),
            )
        else:
            delta_mean, delta_low, delta_high = 0.0, 0.0, 0.0
        summary[p] = dict(
            scenario_replicates=100,
            mean_net_value=round(m, 2),
            ci95_low=round(lo, 2),
            ci95_high=round(hi, 2),
            cvar10_net_value=round(mean(worst_10), 2),
            cvar03_net_value=round(mean(worst_3), 2),
            std_net_value=round(float(np.std(vals, ddof=1)), 2),
            median_net_value=round(median(vals), 2),
            mean_lost_units=round(mean(r['lost_units'] for r in results[p]), 1),
            mean_expired_units=round(mean(r['expired_units'] for r in results[p]), 1),
            mean_holding_cost=round(mean(r['holding_cost'] for r in results[p]), 1),
            delta_vs_static=round(delta_mean, 2),
            paired_delta_ci95_low=round(delta_low, 2),
            paired_delta_ci95_high=round(delta_high, 2),
            wilcoxon_p_vs_static=p_val,
            wilcoxon_p_waste_vs_static=p_waste,
            wilcoxon_p_expired_vs_static=p_expired,
        )
    adjusted_p = holm_adjust({
        name: values['wilcoxon_p_vs_static']
        for name, values in summary.items()
        if values['wilcoxon_p_vs_static'] is not None
    })
    for name, p_value in adjusted_p.items():
        summary[name]['wilcoxon_p_holm_vs_static'] = p_value

    out_json = ROOT / 'docs' / 'EXPERIMENT-FORECAST-INVENTORY-100SCENARIOS.json'
    training_data = json.dumps(train_rows, sort_keys=True, separators=(',', ':')).encode('utf-8')
    out_json.write_text(json.dumps(dict(
        train_cutoff='2026-08-31',
        eval_window='2026-09-01..2026-10-31',
        source_dataset_sha256=hashlib.sha256(eval_ds_path.read_bytes()).hexdigest(),
        training_rows_sha256=hashlib.sha256(training_data).hexdigest(),
        evaluation_script_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        scenario_replicates=100,
        scenario_design={
            'source': 'Synthetic scenarios conditioned on training-period weekday demand only; evaluation-period actual demand values are not sampled.',
            'replicates': '100 independent random-generator seeds; each seed has three SKU archetypes and five demand regimes.',
            'pairing': 'All policies receive the same generated history and demand path per seed and SKU archetype.',
            'demand_regimes': ['stable', 'demand_surge', 'demand_drop', 'volatile', 'intermittent'],
        },
        economic_assumptions={
            'status': 'simulated assumptions, not measured business inputs',
            'sku_archetypes': sku_archetypes,
            'holding_rate_annual': 0.20,
            'capital_rate_annual': 0.12,
            'shortage_penalty': 'lost unit incurs unit margin plus 50% of unit cost',
            'source': 'InventoryEnv simulator constants and this experiment script',
        },
        summary=summary,
        scenario_manifest=scenario_manifest,
    ), ensure_ascii=False, indent=2), encoding='utf-8')

    print("=== 100-SCENARIO FORECAST -> INVENTORY SIMULATION (2026-09-01..2026-10-31) ===")
    for p, s in summary.items():
        p_str = f"p_waste={s['wilcoxon_p_waste_vs_static']:.4g}" if s['wilcoxon_p_waste_vs_static'] is not None else "baseline"
        print(f"  {p:<26} NetVal={s['mean_net_value']:>12,.0f} CVaR10={s['cvar10_net_value']:>12,.0f} | Lost={s['mean_lost_units']:>5.1f} | Exp={s['mean_expired_units']:>5.1f} | {p_str}")


if __name__ == '__main__':
    main()
