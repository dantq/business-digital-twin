"""V10-A Real-Demand Inventory Economic Sensitivity (+-20%, 0-goodwill, unscaled 1x)
and V10 Auto-Tiered FEFO Feasibility Verification across 7d, 14d, 21d, 120d shelf lives
and FEFO caps {60%, 65%, 70%, 80%, 100%} on 50 REAL FreshRetailNet-50K demand series.
"""
from __future__ import annotations

import json
import math
import sys
from datetime import datetime, timezone
from pathlib import Path
from statistics import NormalDist

import numpy as np

sys.stdout.reconfigure(encoding='utf-8')
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
sys.path.insert(0, str(ROOT / 'scripts'))

from retail_app.forecast import resolve_fefo_cycle_policy  # noqa: E402
from experiment_inventory_real_demand_v9 import (  # noqa: E402
    bootstrap_ci,
    cliffs_delta,
    cohens_dz,
    cvar_tail,
    load_frn_top50_rolling_forecasts,
)

_STD_NORM = NormalDist(0.0, 1.0)


def simulate_fefo_parametric(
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
    scale_units: float = 10.0,
    goodwill_mult: float = 0.5,
    spoilage_mult: float = 1.0,
    holding_rate_annual: float = 0.20,
) -> dict:
    """Lot-tracked FEFO simulation with explicit, configurable economic parameters."""
    hist = [max(0.0, x * scale_units) for x in hist_demand]
    dem = [max(0.0, x * scale_units) for x in eval_demand]
    f_pt = [max(0.0, x * scale_units) for x in fc_point]
    f_hi = [max(0.0, x * scale_units) for x in fc_cqr_hi]

    mu_init = max(1.0, float(np.mean(hist[-28:])))
    init_cover = min(lead_days + review_days, max(2, int(round(0.6 * shelf_life_days))))
    init_qty = int(round(mu_init * init_cover))
    lots: list[list[int]] = [[init_qty, shelf_life_days]] if init_qty > 0 else []
    pipeline: list[list[int]] = []

    c_u = max(1.0, (unit_price - unit_cost) + goodwill_mult * unit_cost)
    eff_lead = lead_days + p_late * late_extra_days
    sigma_lead = late_extra_days * math.sqrt(p_late * (1.0 - p_late))
    if fefo_cap_ratio < 0.999:
        if shelf_life_days < 8:
            h_max = max(2.0, float(int(math.floor(shelf_life_days * fefo_cap_ratio))))
        else:
            h_max = max(5.0, float(int(math.floor(shelf_life_days * fefo_cap_ratio))))
    else:
        h_max = float(eff_lead + review_days)

    h_eff = min(eff_lead + review_days, h_max)
    c_hold_per_unit = unit_cost * holding_rate_annual * (h_eff / 365.0)
    c_exp_per_unit = unit_cost * spoilage_mult * (h_eff / max(1.0, float(shelf_life_days)))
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
        still_pipe = []
        for arr_d, q_in in pipeline:
            if arr_d <= t:
                if q_in > 0:
                    lots.append([q_in, shelf_life_days])
            else:
                still_pipe.append([arr_d, q_in])
        pipeline = still_pipe

        alive_lots = []
        for lq, llife in lots:
            if llife <= 0:
                expired_tot += lq
            elif lq > 0:
                alive_lots.append([lq, llife])
        lots = alive_lots

        if t % review_days == 0:
            review_cnt += 1
            on_hand = sum(lq for lq, _ in lots)
            on_order = sum(q_in for _, q_in in pipeline)
            inv_pos = on_hand + on_order

            recent_28 = observed_hist[-28:]
            mu_emp = max(0.5, float(np.mean(recent_28)))
            sd_emp = max(0.15 * mu_emp, float(np.std(recent_28, ddof=1)))

            h_int = max(1, int(round(h_eff)))
            fc_slice = f_pt[t:min(n_days, t + h_int)]
            hi_slice = f_hi[t:min(n_days, t + h_int)]
            mu_fc = float(np.mean(fc_slice)) if fc_slice else mu_emp
            cqr_half_daily = (
                float(np.mean([max(0.0, hi - pt) for hi, pt in zip(hi_slice, fc_slice)]))
                if fc_slice else sd_emp * 1.6449
            )
            sigma_cqr_daily = max(0.15 * mu_fc, cqr_half_daily / 1.6449)

            if policy == 'base_stock_empirical_nocap':
                h_bs = max(1, int(round(eff_lead + review_days)))
                win56 = observed_hist[-56:]
                if len(win56) >= h_bs + 5:
                    rolling_sums = [sum(win56[i:i + h_bs]) for i in range(len(win56) - h_bs + 1)]
                    s_emp = float(np.quantile(rolling_sums, q_star))
                else:
                    s_emp = mu_emp * h_bs + _STD_NORM.inv_cdf(q_star) * math.sqrt(h_bs) * sd_emp
                target = math.ceil(s_emp)
            elif policy == 'forecast_nv_fefo':
                sig_h = math.sqrt(h_eff * (sd_emp ** 2) + (mu_fc ** 2) * (sigma_lead ** 2))
                s_nv = math.ceil(mu_fc * h_eff + _STD_NORM.inv_cdf(q_star) * sig_h)
                cap_u = math.ceil(mu_fc * h_max)
                if fefo_cap_ratio < 0.999 and s_nv > cap_u:
                    cap_bind_cnt += 1
                target = min(s_nv, cap_u) if fefo_cap_ratio < 0.999 else s_nv
            elif policy == 'cqr_conformal_fefo':
                sig_h = math.sqrt(h_eff * (sigma_cqr_daily ** 2) + (mu_fc ** 2) * (sigma_lead ** 2))
                s_cqr = math.ceil(mu_fc * h_eff + _STD_NORM.inv_cdf(q_star) * sig_h)
                cap_u = math.ceil(mu_fc * h_max)
                if fefo_cap_ratio < 0.999 and s_cqr > cap_u:
                    cap_bind_cnt += 1
                target = min(s_cqr, cap_u) if fefo_cap_ratio < 0.999 else s_cqr
            else:
                raise ValueError(f'Unknown policy: {policy}')

            need = max(0, target - inv_pos)
            if need > 0:
                q_ord = int(math.ceil(need / pack_size) * pack_size)
                if 'fefo' in policy and fefo_cap_ratio < 0.999:
                    hard_ceil = math.ceil(mu_fc * max(3.0, 0.85 * shelf_life_days))
                    if inv_pos + q_ord > hard_ceil and q_ord >= pack_size:
                        q_ord = max(0, (max(0, hard_ceil - inv_pos) // pack_size) * pack_size)
                if q_ord > 0:
                    actual_lead = lead_days + (late_extra_days if rng.random() < p_late else 0)
                    pipeline.append([t + actual_lead, q_ord])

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

        eod_stock = sum(lq for lq, _ in lots)
        holding_cost_tot += eod_stock * (unit_cost * holding_rate_annual / 365.0)
        for lot in lots:
            lot[1] -= 1

    profit_vnd = (
        sold_tot * (unit_price - unit_cost)
        - holding_cost_tot
        - expired_tot * (unit_cost * spoilage_mult)
        - lost_tot * (goodwill_mult * unit_cost)
    )
    return {
        'profit_m_vnd': profit_vnd / 1e6,
        'sold_units': sold_tot,
        'requested_units': req_tot,
        'lost_units': lost_tot,
        'expired_units': expired_tot,
        'service_level_pct': (sold_tot / max(req_tot, 1.0)) * 100.0,
        'lost_sales_pct': (lost_tot / max(req_tot, 1.0)) * 100.0,
        'spoilage_pct': (expired_tot / max(sold_tot + expired_tot, 1.0)) * 100.0,
        'cap_bind_rate_pct': (cap_bind_cnt / max(review_cnt, 1)) * 100.0,
    }


def eval_policy_over_50(frn_data: dict, policy: str, **kwargs) -> tuple[np.ndarray, dict]:
    top50 = frn_data['top50']
    sfc = frn_data['series_fc']
    rows = []
    for idx, k in enumerate(top50):
        rng = np.random.default_rng(10000 + idx)
        rows.append(
            simulate_fefo_parametric(
                hist_demand=sfc[k]['hist_62'],
                eval_demand=sfc[k]['eval_35'],
                fc_point=sfc[k]['panel_ets_35'],
                fc_cqr_hi=sfc[k]['cqr_hi_35'],
                policy=policy,
                rng=rng,
                **kwargs,
            )
        )
    p_arr = np.asarray([r['profit_m_vnd'] for r in rows], dtype=float)
    tot_sold = sum(r['sold_units'] for r in rows)
    tot_req = sum(r['requested_units'] for r in rows)
    tot_lost = sum(r['lost_units'] for r in rows)
    tot_exp = sum(r['expired_units'] for r in rows)
    return p_arr, {
        'profit_mean_m_vnd': round(float(np.mean(p_arr)), 3),
        'cvar10_m_vnd': round(cvar_tail(p_arr, 0.10), 3),
        'service_level_pct': round(100.0 * tot_sold / max(tot_req, 1.0), 2),
        'lost_sales_pct': round(100.0 * tot_lost / max(tot_req, 1.0), 2),
        'spoilage_pct': round(100.0 * tot_exp / max(tot_sold + tot_exp, 1.0), 3),
        'mean_expired_units': round(float(np.mean([r['expired_units'] for r in rows])), 2),
        'cap_bind_rate_pct': round(float(np.mean([r['cap_bind_rate_pct'] for r in rows])), 1),
    }


def main() -> None:
    frn_data = load_frn_top50_rolling_forecasts()

    # PART 1: Economic Sensitivity Matrix (+-20% price/cost, 0 goodwill, +20% disposal, 1x unscaled)
    print('\n=== PART 1: Economic Sensitivity on Fresh 7d (R=2, L0=1, 50 real series) ===', flush=True)
    econ_scenarios = [
        ('baseline_10x', dict(unit_cost=18000.0, unit_price=25200.0, scale_units=10.0, goodwill_mult=0.5, spoilage_mult=1.0, pack_size=6)),
        ('unscaled_1x_raw_units', dict(unit_cost=18000.0, unit_price=25200.0, scale_units=1.0, goodwill_mult=0.5, spoilage_mult=1.0, pack_size=1)),
        ('price_minus_20pct', dict(unit_cost=18000.0, unit_price=20160.0, scale_units=10.0, goodwill_mult=0.5, spoilage_mult=1.0, pack_size=6)),
        ('price_plus_20pct', dict(unit_cost=18000.0, unit_price=30240.0, scale_units=10.0, goodwill_mult=0.5, spoilage_mult=1.0, pack_size=6)),
        ('cost_plus_20pct', dict(unit_cost=21600.0, unit_price=25200.0, scale_units=10.0, goodwill_mult=0.5, spoilage_mult=1.0, pack_size=6)),
        ('cost_minus_20pct', dict(unit_cost=14400.0, unit_price=25200.0, scale_units=10.0, goodwill_mult=0.5, spoilage_mult=1.0, pack_size=6)),
        ('zero_goodwill_pure_accounting', dict(unit_cost=18000.0, unit_price=25200.0, scale_units=10.0, goodwill_mult=0.0, spoilage_mult=1.0, pack_size=6)),
        ('disposal_fee_plus_20pct', dict(unit_cost=18000.0, unit_price=25200.0, scale_units=10.0, goodwill_mult=0.5, spoilage_mult=1.2, pack_size=6)),
    ]

    econ_results = {}
    for name, cfg in econ_scenarios:
        common = dict(shelf_life_days=7, review_days=2, lead_days=1, p_late=0.12, late_extra_days=2, **cfg)
        bs_arr, bs_m = eval_policy_over_50(frn_data, 'base_stock_empirical_nocap', fefo_cap_ratio=1.0, **common)
        cqr_arr, cqr_m = eval_policy_over_50(frn_data, 'cqr_conformal_fefo', fefo_cap_ratio=0.65, **common)
        diff = cqr_arr - bs_arr
        dm, _, dlo, dhi = bootstrap_ci(diff)
        rel_pct = (dm / abs(bs_m['profit_mean_m_vnd']) * 100.0) if abs(bs_m['profit_mean_m_vnd']) > 1e-6 else None
        econ_results[name] = {
            'params': cfg,
            'gross_margin_pct': round((cfg['unit_price'] - cfg['unit_cost']) / cfg['unit_price'] * 100.0, 2),
            'base_stock': bs_m,
            'closed_loop_cqr_fefo': cqr_m,
            'paired_gain_m_vnd': round(dm, 3),
            'paired_gain_ci95_m_vnd': [round(dlo, 3), round(dhi, 3)],
            'relative_profit_gain_pct': round(rel_pct, 2) if rel_pct is not None else None,
            'service_level_gain_pp': round(cqr_m['service_level_pct'] - bs_m['service_level_pct'], 2),
            'cohens_dz': round(cohens_dz(diff), 3),
            'cliffs_delta': round(cliffs_delta(cqr_arr, bs_arr), 3),
            'higher_profit_series_of_50': int(np.sum(diff > 0)),
        }
        print(
            f"  {name:30s}: BS={bs_m['profit_mean_m_vnd']:6.2f} -> CQR={cqr_m['profit_mean_m_vnd']:6.2f} "
            f"(+{dm:.2f}, {rel_pct:+.1f}%, dz={econ_results[name]['cohens_dz']:.2f}, "
            f"svc {bs_m['service_level_pct']:.1f}%->{cqr_m['service_level_pct']:.1f}%, {int(np.sum(diff > 0))}/50)",
            flush=True,
        )

    # PART 2: V10 Auto-Tiered FEFO vs Old Deployed R=16 across 7d, 14d, 21d, 120d and caps {60..100%}
    print('\n=== PART 2: V10 Auto-Tiered FEFO Feasibility & Cap Sweep (7d, 14d, 21d, 120d) ===', flush=True)
    shelf_configs = [
        ('fresh_7d_L1', dict(shelf_life_days=7, lead_days=1, p_late=0.12, late_extra_days=2, unit_cost=18000.0, unit_price=25200.0, pack_size=6)),
        ('chilled_14d_L5_deploy', dict(shelf_life_days=14, lead_days=5, p_late=0.12, late_extra_days=3, unit_cost=18000.0, unit_price=24500.0, pack_size=6)),
        ('chilled_21d_L5_deploy', dict(shelf_life_days=21, lead_days=5, p_late=0.12, late_extra_days=3, unit_cost=12000.0, unit_price=16500.0, pack_size=12)),
        ('ambient_120d_L5_deploy', dict(shelf_life_days=120, lead_days=5, p_late=0.12, late_extra_days=3, unit_cost=25000.0, unit_price=34000.0, pack_size=10)),
    ]
    cap_grid = [0.60, 0.65, 0.70, 0.80, 1.00]
    tier_results = {}
    for label, scfg in shelf_configs:
        pol_auto = resolve_fefo_cycle_policy(
            shelf_life_days=scfg['shelf_life_days'],
            lead_days=scfg['lead_days'],
            review_days=None,
            supplier_late_pct=scfg['p_late'] * 100.0,
            fefo_cap_ratio=0.65,
            auto_tier=True,
        )
        r_auto = int(round(pol_auto['effective_review_days']))
        # Compare legacy R=16 (when shelf >= 14) vs auto-tiered R_auto
        legacy_row = None
        if scfg['shelf_life_days'] == 14:
            _, legacy_row = eval_policy_over_50(
                frn_data, 'forecast_nv_fefo', review_days=16, fefo_cap_ratio=0.65, scale_units=10.0, **scfg,
            )
        bs_arr, bs_row = eval_policy_over_50(
            frn_data, 'base_stock_empirical_nocap', review_days=r_auto, fefo_cap_ratio=1.0, scale_units=10.0, **scfg,
        )
        cap_rows = {}
        for cap in cap_grid:
            c_arr, c_row = eval_policy_over_50(
                frn_data, 'cqr_conformal_fefo', review_days=r_auto, fefo_cap_ratio=cap, scale_units=10.0, **scfg,
            )
            diff = c_arr - bs_arr
            c_row['cohens_dz_vs_bs'] = round(cohens_dz(diff), 3)
            c_row['higher_profit_series_of_50'] = int(np.sum(diff > 0))
            cap_rows[f'tau_{int(cap*100)}'] = c_row
        tier_results[label] = {
            'policy_meta': pol_auto,
            'auto_review_days': r_auto,
            'legacy_R16_tau65': legacy_row,
            'base_stock_at_auto_R': bs_row,
            'cap_sweep_at_auto_R': cap_rows,
        }
        r65 = cap_rows['tau_65']
        print(
            f"  {label:24s} (R_auto={r_auto:2d}, feasible={pol_auto['fefo_feasible']}): "
            f"BS={bs_row['profit_mean_m_vnd']:6.2f} | CQR@65%={r65['profit_mean_m_vnd']:6.2f} "
            f"(svc={r65['service_level_pct']:.2f}%, exp={r65['mean_expired_units']:.1f}, bind={r65['cap_bind_rate_pct']:.1f}%)",
            flush=True,
        )
        if legacy_row:
            print(
                f"    -> BEFORE V10 FIX (R=16, tau=65%): profit={legacy_row['profit_mean_m_vnd']:.2f}, "
                f"svc={legacy_row['service_level_pct']:.2f}%, bind={legacy_row['cap_bind_rate_pct']:.1f}%",
                flush=True,
            )

    out = {
        'experiment': 'V10-A Economic Sensitivity (+-20%, 0-goodwill, unscaled 1x) & Auto-Tiered FEFO Verification',
        'generated_at': datetime.now(timezone.utc).isoformat(),
        'explicit_economic_assumptions': {
            'demand_source': 'FreshRetailNet-50K Top-50 SKU-store series (35 rolling OOS days = 1,750 store-SKU-days)',
            'scale_factor_note': 'FreshRetailNet-50K reports normalized daily sales index (~1.5-5.0); baseline uses 10x carton scaling; unscaled_1x_raw_units verifies scale invariance of % gains, fill rate, and effect sizes.',
            'holding_rate_annual': 0.20,
            'default_goodwill_penalty_mult': 0.50,
            'default_spoilage_cost_mult': 1.00,
            'transport_cost_vnd': 0.0,
        },
        'part_1_economic_sensitivity_fresh_7d': econ_results,
        'part_2_auto_tiered_fefo_across_shelf_lives': tier_results,
    }
    out_path = ROOT / 'docs' / 'EXPERIMENT-INVENTORY-SENSITIVITY-V10.json'
    out_path.write_text(json.dumps(out, indent=2, ensure_ascii=False), encoding='utf-8')
    print(f'\nSaved {out_path} ({out_path.stat().st_size:,} bytes).', flush=True)


if __name__ == '__main__':
    main()
