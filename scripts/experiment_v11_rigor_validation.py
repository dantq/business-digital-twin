"""V11 Rigorous Leakage-Free Validation Experiments.

Produces docs/EXPERIMENT-V11-RIGOR-VALIDATION.json verifying:
  1. Part 1 — Strictly causal, validation-only selection of NexCP decay parameter rho
              (both pre-test validation inside days 1..62 and online rolling meta-selection
               using strictly prior realized windows; ZERO test-window leakage).
  2. Part 2 — Complete 8-case integer-day FEFO boundary audit (explicitly including
              0 < H_max - L_eff < 1) & 500-scenario verification of integrated adaptive
              case-pack rounding ('auto': m_pack <= 12 -> ceil; perishable m_pack > 12 -> cap-guarded floor).
  3. Part 3 — Peak-hour re-censoring causality audit on FreshRetailNet-50K
              (comparing strictly pre-burn-in days 1..28 peak selection vs days 1..62,
               plus strictly post-day-62 holdout S5 verification).
  4. Part 4 — Absolute vs. relative simulated economic profit decomposition across all 8
              FreshRetailNet-50K sensitivity scenarios (explaining the +205.2% COGS base effect).
"""
from __future__ import annotations

import json
import math
import sys
from collections import defaultdict
from datetime import date, datetime, timezone
from pathlib import Path

import numpy as np
import pyarrow.parquet as pq

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'src'))

from retail_app.forecast import (  # noqa: E402
    SMALL_PACK_CEIL_THRESHOLD,
    newsvendor_order_quantity,
    resolve_fefo_cycle_policy,
    select_pack_rounded_order,
)
from retail_app.panel_forecast import GlobalPanelForecaster, _build_window_features  # noqa: E402
from retail_app.inventory_rl import InventoryEnv  # noqa: E402


def _weighted_quantile(scores: np.ndarray, weights: np.ndarray, q_level: float) -> float:
    """Barber et al. (2023) weighted conformal quantile with w_{n+1} = 1."""
    order = np.argsort(scores)
    s_sorted = scores[order]
    w_sorted = weights[order]
    w_norm = w_sorted / (np.sum(w_sorted) + 1.0)
    cdf = np.cumsum(w_norm)
    idx = int(np.searchsorted(cdf, q_level, side='left'))
    if idx >= len(s_sorted):
        return float(s_sorted[-1])
    return float(s_sorted[idx])


def _load_freshretailnet_top50():
    cols = ['store_id', 'product_id', 'dt', 'sale_amount', 'stock_hour6_22_cnt', 'hours_sale']
    tr = pq.read_table(ROOT / 'artifacts/external/freshretailnet-50k/train.parquet', columns=cols)
    ev = pq.read_table(ROOT / 'artifacts/external/freshretailnet-50k/eval.parquet', columns=cols)

    tr_s = tr['store_id'].to_pylist()
    tr_p = tr['product_id'].to_pylist()
    tr_dt = [date.fromisoformat(str(x)[:10]) for x in tr['dt'].to_pylist()]
    tr_y = tr['sale_amount'].to_pylist()
    tr_o = tr['stock_hour6_22_cnt'].to_pylist()
    tr_hs = tr['hours_sale']

    all_tr_dates = sorted(set(tr_dt))
    day62 = all_tr_dates[61]
    tot_62 = defaultdict(float)
    tot_90 = defaultdict(float)
    for s, p, d, y in zip(tr_s, tr_p, tr_dt, tr_y):
        k = (int(s), int(p))
        fy = float(y)
        tot_90[k] += fy
        if d <= day62:
            tot_62[k] += fy

    top50_62 = sorted(tot_62.keys(), key=lambda k: (-tot_62[k], k[0], k[1]))[:50]
    top50_90 = sorted(tot_90.keys(), key=lambda k: (-tot_90[k], k[0], k[1]))[:50]
    need = set(top50_62) | set(top50_90)

    smap = {k: {} for k in need}
    for idx, (s, p, d, y, o) in enumerate(zip(tr_s, tr_p, tr_dt, tr_y, tr_o)):
        k = (int(s), int(p))
        if k in need:
            smap[k][d] = (float(y), float(o), tr_hs[idx].as_py())

    ev_s = ev['store_id'].to_pylist()
    ev_p = ev['product_id'].to_pylist()
    ev_dt = [date.fromisoformat(str(x)[:10]) for x in ev['dt'].to_pylist()]
    ev_y = ev['sale_amount'].to_pylist()
    ev_o = ev['stock_hour6_22_cnt'].to_pylist()
    ev_hs = ev['hours_sale']
    for idx, (s, p, d, y, o) in enumerate(zip(ev_s, ev_p, ev_dt, ev_y, ev_o)):
        k = (int(s), int(p))
        if k in need:
            smap[k][d] = (float(y), float(o), ev_hs[idx].as_py())

    all_dates = sorted(next(iter(smap.values())).keys())
    return all_dates, top50_62, top50_90, smap


def _eval_origin(all_dates, top50, smap, tr_len: int):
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

    y_all, oos_all, lo_s_all, hi_s_all, rlo_all, rhi_all, sc_all = [], [], [], [], [], [], []
    for idx, k in enumerate(top50):
        tr_y_k = np.asarray(raw_series[idx]['values'], dtype=float)
        tr_o_k = np.asarray(raw_series[idx]['stockout_hours'], dtype=float)
        _, lo_s, hi_s = m_strict.predict(tr_y_k, tr_dates, horizon=7, stockout_hours=tr_o_k, return_intervals=True)
        L_k = m_strict._causal_scale(tr_y_k, len(tr_y_k))
        X_pred = np.asarray(
            [_build_window_features(tr_y_k, tr_dates, len(tr_y_k), h, L_k, stockout_flags=tr_o_k) for h in range(1, 8)],
            dtype=np.float32,
        )
        q_lo_raw = m_strict.low_model_.predict(X_pred)
        q_hi_raw = m_strict.high_model_.predict(X_pred)
        y_all.extend([smap[k][d][0] for d in ev_dates])
        oos_all.extend([smap[k][d][1] for d in ev_dates])
        lo_s_all.extend(lo_s.tolist())
        hi_s_all.extend(hi_s.tolist())
        rlo_all.extend(q_lo_raw.tolist())
        rhi_all.extend(q_hi_raw.tolist())
        sc_all.extend([L_k] * 7)

    return (
        ev_dates,
        np.asarray(y_all, dtype=float),
        np.asarray(oos_all, dtype=float) == 0.0,
        np.asarray(lo_s_all, dtype=float),
        np.asarray(hi_s_all, dtype=float),
        np.asarray(rlo_all, dtype=float),
        np.asarray(rhi_all, dtype=float),
        np.asarray(sc_all, dtype=float),
    )


def _nexcp_quantile(hist_blocks: list[np.ndarray], rho: float, alpha: float = 0.10) -> float:
    all_sc, all_wt = [], []
    n_blk = len(hist_blocks)
    for b_idx, blk_scores in enumerate(hist_blocks):
        age_weeks = n_blk - b_idx  # 1 = most recent realized week
        w_val = rho ** (age_weeks * 2.0)
        all_sc.append(blk_scores)
        all_wt.append(np.full(len(blk_scores), w_val, dtype=float))
    return _weighted_quantile(np.concatenate(all_sc), np.concatenate(all_wt), 1.0 - alpha)


def _window_metrics(label: str, ev_dates, y_arr, in_stock, lo_a, hi_a) -> dict:
    cov = (y_arr >= lo_a) & (y_arr <= hi_a)
    return {
        'window': label,
        'dates': f'{ev_dates[0]}..{ev_dates[-1]}',
        'coverage_all_pct': round(float(np.mean(cov) * 100.0), 2),
        'coverage_instock_pct': round(float(np.mean(cov[in_stock]) * 100.0), 2),
        'mpiw': round(float(np.mean(hi_a - lo_a)), 2),
    }


def run_part_1_nexcp_leakfree_validation(all_dates, top50_62, smap) -> dict:
    print('=== PART 1: Strictly Causal Validation-Only NexCP rho Selection (ZERO Test Leakage) ===', flush=True)
    rho_grid = [0.80, 0.85, 0.90, 0.95, 0.98]

    # Step 1A: Pre-test temporal validation STRICTLY inside days 1..62 (before W1 starts at day 63!)
    # Origins [41, 48, 55] produce realized blocks covering days 42..48 (V0), 49..55 (V1), 56..62 (V2).
    # All validation targets have dates <= all_dates[61] (zero overlap with W1..W5!).
    pre_origins = [41, 48, 55]
    val_hist_blocks: list[np.ndarray] = []
    val_scores_by_rho = {rho: [] for rho in rho_grid}

    for v_i, tr_len in enumerate(pre_origins):
        ev_dates, y_arr, in_stock, lo_s, hi_s, rlo, rhi, sc = _eval_origin(all_dates, top50_62, smap, tr_len)
        assert ev_dates[-1] <= all_dates[61], 'Leakage guard: validation must end <= day 62!'
        if val_hist_blocks:
            for rho in rho_grid:
                q_nx = _nexcp_quantile(val_hist_blocks, rho)
                lo_nx = np.maximum(0.0, sc * (rlo - q_nx))
                hi_nx = np.maximum(0.0, sc * (rhi + q_nx))
                val_scores_by_rho[rho].append(_window_metrics(f'V{v_i}', ev_dates, y_arr, in_stock, lo_nx, hi_nx))
        val_hist_blocks.append(np.maximum(rlo - (y_arr / sc), (y_arr / sc) - rhi))

    val_summary = {}
    for rho in rho_grid:
        ws = val_scores_by_rho[rho]
        mean_cov = float(np.mean([w['coverage_all_pct'] for w in ws]))
        mean_mpiw = float(np.mean([w['mpiw'] for w in ws]))
        val_summary[str(rho)] = {
            'rho': rho,
            'val_windows': ws,
            'val_mean_cov_all_pct': round(mean_cov, 2),
            'val_abs_err_from_90_pct': round(abs(mean_cov - 90.0), 2),
            'val_mean_mpiw': round(mean_mpiw, 2),
        }

    # Select rho*_pre strictly minimizing |cov - 90%| on pre-test validation V1..V2 (tie-break: lower MPIW)
    best_rho_pre = min(
        rho_grid,
        key=lambda r: (val_summary[str(r)]['val_abs_err_from_90_pct'], val_summary[str(r)]['val_mean_mpiw']),
    )
    print(f'  Pre-test validation (days 42..62) selected rho*_pre = {best_rho_pre}', flush=True)
    for r in rho_grid:
        vs = val_summary[str(r)]
        print(f"    rho={r:.2f}: val_cov={vs['val_mean_cov_all_pct']:5.2f}% (|err|={vs['val_abs_err_from_90_pct']:4.2f}), val_mpiw={vs['val_mean_mpiw']:5.2f}", flush=True)

    # Step 1B: Evaluate strictly out-of-sample on W1..W5 (origins [62, 69, 76, 83, 90])
    # Compare:
    #   - strict_split_cqr
    #   - nexcp_val_frozen_rho (using frozen rho*_pre chosen purely on days 42..62; starts from W1 using V0..V2!)
    #   - nexcp_val_frozen_no_pre_blocks (using frozen rho*_pre, exact V10 block schedule: W1=split, W2..W5=NexCP)
    #   - nexcp_online_causal_meta (at each window W_w, picks rho*_w strictly from realized windows strictly < W_w!)
    test_origins = [62, 69, 76, 83, 90]
    hist_blocks_v10: list[np.ndarray] = []
    hist_blocks_with_pre: list[np.ndarray] = list(val_hist_blocks)
    # Track per-rho realized coverage on strictly past windows (starting with V1..V2) for online meta-selection
    realized_cov_by_rho = {rho: [w['coverage_all_pct'] for w in val_scores_by_rho[rho]] for rho in rho_grid}
    realized_mpiw_by_rho = {rho: [w['mpiw'] for w in val_scores_by_rho[rho]] for rho in rho_grid}

    out = {
        'strict_split_cqr': [],
        'nexcp_val_frozen_same_schedule': [],
        'nexcp_val_frozen_with_pre_blocks': [],
        'nexcp_online_causal_meta': [],
    }
    online_chosen_rhos = []

    for w_i, tr_len in enumerate(test_origins, start=1):
        ev_dates, y_arr, in_stock, lo_s, hi_s, rlo, rhi, sc = _eval_origin(all_dates, top50_62, smap, tr_len)
        m_split = _window_metrics(f'W{w_i}', ev_dates, y_arr, in_stock, lo_s, hi_s)
        out['strict_split_cqr'].append(m_split)

        # (a) Frozen rho*_pre with pre-test blocks already seeded (warm-started from V0..V2 -> applies even to W1!)
        q_warm = _nexcp_quantile(hist_blocks_with_pre, best_rho_pre)
        out['nexcp_val_frozen_with_pre_blocks'].append(
            _window_metrics(
                f'W{w_i}', ev_dates, y_arr, in_stock,
                np.maximum(0.0, sc * (rlo - q_warm)), np.maximum(0.0, sc * (rhi + q_warm)),
            )
        )

        # (b) Frozen rho*_pre on exact V10 schedule (W1=Split-CQR, W2..W5=NexCP on realized test blocks)
        if not hist_blocks_v10:
            out['nexcp_val_frozen_same_schedule'].append(m_split)
            out['nexcp_online_causal_meta'].append({**m_split, 'chosen_rho': None})
            online_chosen_rhos.append({'window': f'W{w_i}', 'chosen_rho': None, 'note': 'W1 fallback to Strict Split-CQR'})
        else:
            q_same = _nexcp_quantile(hist_blocks_v10, best_rho_pre)
            out['nexcp_val_frozen_same_schedule'].append(
                _window_metrics(
                    f'W{w_i}', ev_dates, y_arr, in_stock,
                    np.maximum(0.0, sc * (rlo - q_same)), np.maximum(0.0, sc * (rhi + q_same)),
                )
            )
            # (c) Online causal meta-selection: choose rho*_w strictly from realized history strictly < W_i!
            rho_w = min(
                rho_grid,
                key=lambda r: (
                    abs(float(np.mean(realized_cov_by_rho[r])) - 90.0),
                    float(np.mean(realized_mpiw_by_rho[r])),
                ),
            )
            q_meta = _nexcp_quantile(hist_blocks_v10, rho_w)
            m_meta = _window_metrics(
                f'W{w_i}', ev_dates, y_arr, in_stock,
                np.maximum(0.0, sc * (rlo - q_meta)), np.maximum(0.0, sc * (rhi + q_meta)),
            )
            m_meta['chosen_rho'] = rho_w
            out['nexcp_online_causal_meta'].append(m_meta)
            online_chosen_rhos.append({
                'window': f'W{w_i}',
                'chosen_rho': rho_w,
                'prior_mean_cov_of_chosen_pct': round(float(np.mean(realized_cov_by_rho[rho_w])), 2),
            })
            # After W_i is realized, archive candidate rhos' realized coverage for FUTURE windows W_{i+1}..
            for r in rho_grid:
                qr = _nexcp_quantile(hist_blocks_v10, r)
                mr = _window_metrics(
                    f'W{w_i}', ev_dates, y_arr, in_stock,
                    np.maximum(0.0, sc * (rlo - qr)), np.maximum(0.0, sc * (rhi + qr)),
                )
                realized_cov_by_rho[r].append(mr['coverage_all_pct'])
                realized_mpiw_by_rho[r].append(mr['mpiw'])

        cur_scores = np.maximum(rlo - (y_arr / sc), (y_arr / sc) - rhi)
        hist_blocks_v10.append(cur_scores)
        hist_blocks_with_pre.append(cur_scores)

    def _agg(ws):
        w25 = ws[1:]
        return {
            'windows': ws,
            'mean_cov_all_pct': round(float(np.mean([x['coverage_all_pct'] for x in ws])), 2),
            'sd_cov_all_pct': round(float(np.std([x['coverage_all_pct'] for x in ws], ddof=1)), 2),
            'mean_cov_instock_pct': round(float(np.mean([x['coverage_instock_pct'] for x in ws])), 2),
            'mean_mpiw': round(float(np.mean([x['mpiw'] for x in ws])), 2),
            'w2_w5_mean_cov_all_pct': round(float(np.mean([x['coverage_all_pct'] for x in w25])), 2),
            'w3_cov_all_pct': ws[2]['coverage_all_pct'],
        }

    res = {
        'candidate_rho_grid': rho_grid,
        'pre_test_validation_origins': pre_origins,
        'pre_test_validation_end_date': str(all_dates[61]),
        'pre_test_validation_by_rho': val_summary,
        'selected_rho_pre_test_only': best_rho_pre,
        'online_causal_meta_rho_trace': online_chosen_rhos,
        'out_of_sample_W1_W5': {k: _agg(v) for k, v in out.items()},
    }
    for k, v in res['out_of_sample_W1_W5'].items():
        print(
            f"  [OOS W1..W5] {k:34s}: cov_all={v['mean_cov_all_pct']:5.2f}% +- {v['sd_cov_all_pct']:4.2f}%, "
            f"instock={v['mean_cov_instock_pct']:5.2f}%, W2..W5={v['w2_w5_mean_cov_all_pct']:5.2f}%, "
            f"W3={v['w3_cov_all_pct']:5.2f}%, MPIW={v['mean_mpiw']:5.2f}",
            flush=True,
        )
    return res


def run_part_2_fefo_boundaries_and_pack_auto() -> dict:
    print('\n=== PART 2: 8-Case FEFO Integer-Day Boundary Table & Integrated Adaptive Pack Rounding ===', flush=True)
    cases = [
        ('B1_ultra_fresh_feasible', dict(shelf_life_days=7, lead_days=1.0, supplier_late_pct=0.0, fefo_cap_ratio=0.65, auto_tier=True)),
        ('B2_chilled_14d_auto_shortened', dict(shelf_life_days=14, lead_days=5.0, supplier_late_pct=12.0, fefo_cap_ratio=0.65, auto_tier=True)),
        ('B3_exact_1d_margin_feasible', dict(shelf_life_days=10, lead_days=5.0, supplier_late_pct=0.0, fefo_cap_ratio=0.65, auto_tier=True)),
        ('B4_sub_day_margin_0_to_1_infeasible', dict(shelf_life_days=10, lead_days=5.0, supplier_late_pct=12.0, fefo_cap_ratio=0.65, auto_tier=True)),
        ('B5_exact_0d_margin_infeasible', dict(shelf_life_days=10, lead_days=6.0, supplier_late_pct=0.0, fefo_cap_ratio=0.65, auto_tier=True)),
        ('B6_lead_exceeds_cap_infeasible', dict(shelf_life_days=7, lead_days=5.0, supplier_late_pct=12.0, fefo_cap_ratio=0.65, auto_tier=True)),
        ('B7_ultra_short_3d_floor_1d', dict(shelf_life_days=3, lead_days=1.0, supplier_late_pct=0.0, fefo_cap_ratio=0.65, auto_tier=True)),
        ('B8_manual_R16_chilled_14d_violation', dict(shelf_life_days=14, lead_days=5.0, review_days=16.0, supplier_late_pct=12.0, fefo_cap_ratio=0.65, auto_tier=False)),
    ]
    boundary_rows = []
    for cid, kw in cases:
        pol = resolve_fefo_cycle_policy(**kw)
        raw_margin = round(pol['max_cover_days'] - pol['eff_lead_days'], 2)
        boundary_rows.append({
            'case_id': cid,
            'inputs': kw,
            'shelf_tier': pol['shelf_tier'],
            'H_max': pol['max_cover_days'],
            'L_eff': pol['eff_lead_days'],
            'raw_margin_H_minus_L': raw_margin,
            'max_integer_R': pol['max_integer_review_days'],
            'R_eff': pol['effective_review_days'],
            'fefo_feasible': pol['fefo_feasible'],
            'feasibility_status': pol['feasibility_status'],
            'warning': pol['feasibility_warning'],
        })
        print(
            f"  {cid:38s}: H_max={pol['max_cover_days']:4.1f}, L_eff={pol['eff_lead_days']:4.2f}, "
            f"margin={raw_margin:+5.2f}, R_max_int={pol['max_integer_review_days']}, R_eff={pol['effective_review_days']:4.1f}, "
            f"feasible={pol['fefo_feasible']} ({pol['feasibility_status']})",
            flush=True,
        )

    # 500 exact paired perishable scenarios matching Table 3.15 (seeds 100..599 from experiment_inventory_rigor_v6.py)
    import importlib.util
    import random as _py_random
    v6_spec = importlib.util.spec_from_file_location('exp_inv_v6', ROOT / 'scripts' / 'experiment_inventory_rigor_v6.py')
    v6_mod = importlib.util.module_from_spec(v6_spec)
    v6_spec.loader.exec_module(v6_mod)
    chain_train_hist, test_dates, _naive_f, yoy_f, conf_hw = v6_mod._load_chain_train_and_forecasts()
    skus = [
        dict(name='Fresh-Dairy-14d', unit_cost=18000, unit_price=24500, shelf_life_days=14, purchase_multiple=6, supplier=1, share=1.0 / 500.0),
        dict(name='Chilled-Yogurt-21d', unit_cost=12000, unit_price=16500, shelf_life_days=21, purchase_multiple=12, supplier=2, share=1.0 / 550.0),
        dict(name='Dry-Snack-120d', unit_cost=25000, unit_price=34000, shelf_life_days=120, purchase_multiple=10, supplier=3, share=1.0 / 600.0),
    ]
    scenarios_500 = []
    for seed in range(100, 600):
        rng = _py_random.Random(seed)
        sku_items = []
        for sku in skus:
            scale = sku['share'] * rng.uniform(0.85, 1.15)
            hist_rng = _py_random.Random(seed * 1000 + sku['supplier'])
            hist_u = [
                max(0, int(round(v * scale * hist_rng.lognormvariate(-0.5 * 0.12 ** 2, 0.12))))
                for _, v in chain_train_hist[-56:]
            ]
            dem_rng = _py_random.Random(seed * 10000 + sku['supplier'])
            dem_u = v6_mod.generate_demand_scenario(chain_train_hist, test_dates, scale, dem_rng)
            sku_items.append((sku, hist_u, dem_u, [max(0.1, v * scale) for v in yoy_f], conf_hw * scale))
        scenarios_500.append((seed, sku_items[:2]))

    pack_eval = {}
    for pack in (6, 12, 24, 48):
        mode_stats = {}
        for mode in ('ceil', 'floor', 'auto'):
            nets, exps, reqs, solds = [], [], 0, 0
            tot_orders, tot_ov_orders, tot_ov_units = 0, 0, 0
            for seed, sku_items in scenarios_500:
                sn, se = 0.0, 0
                for sku, hist_u, dem_u, yf, hw in sku_items:
                    sku_mod = {**sku, 'purchase_multiple': pack}
                    env = InventoryEnv(
                        demands=dem_u,
                        history=hist_u,
                        start_date=date(2026, 9, 1),
                        unit_cost=sku_mod['unit_cost'],
                        unit_price=sku_mod['unit_price'],
                        shelf_life_days=sku_mod['shelf_life_days'],
                        purchase_multiple=pack,
                        supplier=sku_mod['supplier'],
                        seed=seed,
                        scenario='baseline',
                    )
                    lead_days = 2 + sku_mod['supplier'] % 4
                    shelf = sku_mod['shelf_life_days']
                    for day_idx in range(len(dem_u)):
                        fw = yf[day_idx:min(len(yf), day_idx + lead_days + 7)]
                        mu_d = max(0.1, float(np.mean(fw)) if fw else env.demand_rate)
                        sigma_d = max(0.15 * mu_d, float(np.std(env.demand_history[-14:])) if len(env.demand_history) >= 7 else 0.25 * mu_d)
                        sigma_eff = max(sigma_d, hw / 1.645) if hw > 0 else sigma_d
                        reorder_trigger = mu_d * (lead_days + 4) + 0.25 * sigma_eff * math.sqrt(lead_days + 4)
                        if env.inventory_position >= reorder_trigger:
                            q_ord = 0
                            s_cap = int(math.ceil(mu_d * max(5, int(shelf * 0.65))))
                        else:
                            _, s_cap = v6_mod.discrete_pack_expected_cost_order(
                                inv_pos=env.inventory_position, mu_d=mu_d, sigma_d=sigma_eff,
                                lead_days=lead_days, review_days=7.0,
                                unit_cost=sku_mod['unit_cost'], unit_price=sku_mod['unit_price'],
                                shelf_life_days=shelf, pack_size=pack, fefo_cap_ratio=0.65,
                            )
                            need = max(0, s_cap - env.inventory_position)
                            sel = select_pack_rounded_order(
                                need, pack, inv_pos=env.inventory_position, s_cap=s_cap,
                                shelf_life_days=shelf, mode=mode,
                            )
                            q_ord = sel['quantity']
                        if q_ord > 0:
                            tot_orders += 1
                            if env.inventory_position + q_ord > s_cap:
                                tot_ov_orders += 1
                                tot_ov_units += int(env.inventory_position + q_ord - s_cap)
                        env.step_units(q_ord)
                    cap_cost = env.initial_capital * 0.12 * (len(dem_u) / 365.0)
                    sn += (env.total_profit - cap_cost) / 1e6
                    se += env.total_expired
                    reqs += env.total_requested
                    solds += env.total_sold
                nets.append(sn)
                exps.append(se)

            arr = np.asarray(nets, dtype=float)
            sv = np.sort(arr)
            mode_stats[mode] = {
                'mean_net_m_vnd': round(float(np.mean(arr)), 2),
                'cvar10_m_vnd': round(float(np.mean(sv[:50])), 2),
                'service_level_pct': round(solds / max(reqs, 1) * 100.0, 2),
                'mean_expired_units': round(float(np.mean(exps)), 2),
                'orders_exceeding_scap_pct': round(100.0 * tot_ov_orders / max(tot_orders, 1), 2),
                'mean_overshoot_units_when_exceeding': round(tot_ov_units / max(tot_ov_orders, 1), 2),
            }
        pack_eval[f'm_pack_{pack}'] = mode_stats
        a, c, f = mode_stats['auto'], mode_stats['ceil'], mode_stats['floor']
        print(
            f"  m_pack={pack:2d} | auto: profit={a['mean_net_m_vnd']:5.2f}M CVaR10={a['cvar10_m_vnd']:+5.2f}M ov={a['orders_exceeding_scap_pct']:5.1f}% ({a['mean_overshoot_units_when_exceeding']:5.2f}u) "
            f"| ceil: {c['mean_net_m_vnd']:5.2f}M CVaR10={c['cvar10_m_vnd']:+5.2f}M ({c['mean_overshoot_units_when_exceeding']:5.2f}u) "
            f"| floor: {f['mean_net_m_vnd']:5.2f}M CVaR10={f['cvar10_m_vnd']:+5.2f}M",
            flush=True,
        )

    return {
        'small_pack_ceil_threshold': SMALL_PACK_CEIL_THRESHOLD,
        'fefo_boundary_cases': boundary_rows,
        'pack_rounding_500_scenarios': pack_eval,
    }


def run_part_3_recensoring_peak_causality_audit(all_dates, top50_90, smap) -> dict:
    print('\n=== PART 3: Peak-Hour Re-Censoring Causality Audit (days 1..28 vs 1..62 & Holdout t >= 62) ===', flush=True)

    def _peak_block(date_slice):
        hs_sum = np.zeros(24, dtype=float)
        for k in top50_90:
            for d in date_slice:
                y, oos, hs = smap[k][d]
                if oos <= 0.0 and hs is not None:
                    hs_sum += np.asarray(hs, dtype=float)
        best_h0 = max(range(6, 19), key=lambda h0: float(np.sum(hs_sum[h0:h0 + 4])))
        open_tot = float(np.sum(hs_sum[6:22]))
        return best_h0, list(range(best_h0, best_h0 + 4)), round(100.0 * float(np.sum(hs_sum[best_h0:best_h0 + 4])) / max(open_tot, 1e-9), 2)

    h0_28, hrs_28, share_28 = _peak_block(all_dates[:28])
    h0_62, hrs_62, share_62 = _peak_block(all_dates[:62])
    stocked_1_28 = sum(1 for k in top50_90 for d in all_dates[:28] if smap[k][d][1] <= 0.0)
    stocked_1_62 = sum(1 for k in top50_90 for d in all_dates[:62] if smap[k][d][1] <= 0.0)
    print(
        f'  Stocked days in top50: days 1..28 = {stocked_1_28}, days 1..62 = {stocked_1_62}. '
        f'Peak 4h on days 1..62: {h0_62:02d}:00-{h0_62+4:02d}:00 ({share_62}% of open-hour volume).',
        flush=True,
    )

    # Evaluate S5 (using peak window hrs_62 determined strictly on days 1..62) on:
    #   (a) Full V6 set t >= 28 (1,504 stocked days; overlaps days 29..62 with peak-hour identification)
    #   (b) Strictly zero-overlap causal holdout t >= 62 (stocked days strictly AFTER day 62!)
    eval_splits = {}
    for split_name, t_min in [('all_post_burnin_t_ge_28', 28), ('strict_zero_overlap_t_ge_62', 62)]:
        true_full = []
        est_map = {m: [] for m in ('observed_censored', 'linear_hour_scaling', 'same_weekday_median', 'proposed_causal_shrinkage')}
        for k in top50_90:
            in_stock_by_wd = {w: [] for w in range(7)}
            in_stock_all = []
            for t, d in enumerate(all_dates):
                y, real_oos, hs = smap[k][d]
                wd = d.weekday()
                if t >= t_min and real_oos <= 0.0 and y > 0.0 and hs is not None:
                    prior_hist = in_stock_by_wd[wd][-8:] or in_stock_all[-28:]
                    if prior_hist:
                        masked_loss = float(sum(hs[h] for h in hrs_62))
                        y_obs = max(0.0, float(y) - masked_loss)
                        prior = float(np.median(prior_hist))
                        open_frac = 1.0 - 4.0 / 16.0
                        scaled = y_obs / open_frac
                        lam = 4.0 / 16.0
                        shrink = max(y_obs, (1.0 - lam) * scaled + lam * prior) if y_obs > 0.0 else max(y_obs, prior)
                        true_full.append(float(y))
                        est_map['observed_censored'].append(y_obs)
                        est_map['linear_hour_scaling'].append(max(y_obs, scaled))
                        est_map['same_weekday_median'].append(max(y_obs, prior))
                        est_map['proposed_causal_shrinkage'].append(shrink)
                if real_oos <= 0.0:
                    in_stock_by_wd[wd].append(float(y))
                    in_stock_all.append(float(y))
        y_t = np.asarray(true_full, dtype=float)
        denom = float(np.sum(np.abs(y_t)))
        eval_splits[split_name] = {
            'n_stocked_days': int(len(y_t)),
            'wape_pct': {
                m: round(100.0 * float(np.sum(np.abs(y_t - np.asarray(v)))) / max(denom, 1e-9), 2)
                for m, v in est_map.items()
            },
            'bias_pct': {
                m: round(100.0 * float(np.sum(np.asarray(v) - y_t)) / max(denom, 1e-9), 2)
                for m, v in est_map.items()
            },
        }
        print(f"  [{split_name}] N={len(y_t)} | WAPE={eval_splits[split_name]['wape_pct']} | Bias={eval_splits[split_name]['bias_pct']}", flush=True)

    return {
        'stocked_days_top50_days_1_28': stocked_1_28,
        'stocked_days_top50_days_1_62': stocked_1_62,
        'peak_window_days_1_62': {'start_hour': h0_62, 'hours': hrs_62, 'volume_share_pct': share_62},
        'causality_note': (
            'Top-50 series have 0 fully stocked days in days 1..28 and 552 in days 29..62; thus days 1..62 peak identification '
            '(14:00-18:00, 32.42% volume) partially overlaps evaluation days 29..62 in the full N=1,504 set, but is 100% strictly '
            'causal (zero overlap) on the post-day-62 holdout split (t >= 62, N=984 stocked days).'
        ),
        's5_causal_splits': eval_splits,
    }


def run_part_4_economic_sensitivity_decomposition() -> dict:
    print('\n=== PART 4: Absolute vs. Relative Simulated Economic Profit Decomposition (8 Scenarios) ===', flush=True)
    v10_inv = json.loads((ROOT / 'docs' / 'EXPERIMENT-INVENTORY-SENSITIVITY-V10.json').read_text(encoding='utf-8'))
    part1 = v10_inv['part_1_economic_sensitivity_fresh_7d']
    rows = []
    for name, d in part1.items():
        bs = float(d['base_stock']['profit_mean_m_vnd'])
        pr = float(d['closed_loop_cqr_fefo']['profit_mean_m_vnd'])
        abs_delta = round(float(d['paired_gain_m_vnd']), 2)
        rows.append({
            'scenario': name,
            'gross_margin_pct': d['gross_margin_pct'],
            'base_stock_m_vnd': round(bs, 2),
            'proposed_m_vnd': round(pr, 2),
            'absolute_delta_m_vnd': abs_delta,
            'absolute_delta_ci95_m_vnd': [round(float(x), 2) for x in d['paired_gain_ci95_m_vnd']],
            'relative_gain_pct': d['relative_profit_gain_pct'],
            'cohens_dz': d['cohens_dz'],
            'wins_out_of_50': d['higher_profit_series_of_50'],
            'fill_rate_bs_pct': d['base_stock']['service_level_pct'],
            'fill_rate_proposed_pct': d['closed_loop_cqr_fefo']['service_level_pct'],
        })
        print(
            f"  {name:30s}: BS={bs:6.2f}M -> Prop={pr:6.2f}M | abs_delta={abs_delta:+6.2f}M (CI={[round(float(x), 2) for x in d['paired_gain_ci95_m_vnd']]}) "
            f"| rel={str(d['relative_profit_gain_pct']):>6s}% | dz={d['cohens_dz']:.3f}",
            flush=True,
        )
    return {
        'note': (
            'All VND figures are simulated scenario profits evaluated on 50 real FreshRetailNet-50K demand series. '
            'In cost_plus_20pct, relative gain (+205.2%) is amplified by denominator compression (Base-Stock collapses to 6.50M VND under a 14.3% margin), '
            'whereas the absolute improvement (+13.35M VND/series) is consistent with and slightly smaller than baseline (+14.36M VND/series).'
        ),
        'scenarios': rows,
    }


def main() -> None:
    all_dates, top50_62, top50_90, smap = _load_freshretailnet_top50()
    result = {
        'generated_at': datetime.now(timezone.utc).isoformat(),
        'release_tag': 'thesis-v11-final-2026-12-10',
        'part_1_nexcp_leakfree_validation': run_part_1_nexcp_leakfree_validation(all_dates, top50_62, smap),
        'part_2_fefo_boundaries_and_pack_auto': run_part_2_fefo_boundaries_and_pack_auto(),
        'part_3_recensoring_peak_causality_audit': run_part_3_recensoring_peak_causality_audit(all_dates, top50_90, smap),
        'part_4_economic_sensitivity_decomposition': run_part_4_economic_sensitivity_decomposition(),
    }
    out_path = ROOT / 'docs' / 'EXPERIMENT-V11-RIGOR-VALIDATION.json'
    out_path.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding='utf-8')
    print(f'\nSaved {out_path} ({out_path.stat().st_size} bytes).', flush=True)


if __name__ == '__main__':
    main()
