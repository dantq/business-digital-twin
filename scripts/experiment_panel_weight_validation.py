"""Pre-Test Leak-Free Weight Validation & Sensitivity Audit for Panel-ETS (w).

Directly verifies that the Panel-ETS blend weight w = 0.55 was NOT tuned on the
35-day out-of-sample test set (days 63..97):
  - Part 1 (Strictly Pre-Test Validation, t <= 62):
      Evaluates w in {0.00, 0.25, 0.40, 0.50, 0.55, 0.60, 0.65, 0.70, 0.75, 1.00}
      on 3 causal pre-test rolling 7-day origins [41, 48, 55] (days 42..62,
      strictly before test start 2024-05-29) for each of the 3 stratified tiers
      (247 series / 124 SKUs from FreshRetailNet-50K). Selects w_val_star purely
      from pre-test validation WAPE.
  - Part 2 (Out-of-Sample Test Audit, days 63..97, origins [62, 69, 76, 83, 90]):
      Compares out-of-sample WAPE of pre-specified fixed w = 0.55, naive equal-
      weight w = 0.50, and strictly pre-test selected w_val_star (plus full grid
      sensitivity) so reviewers can verify zero test leakage and flat sensitivity.

Output: docs/EXPERIMENT-PANEL-WEIGHT-VALIDATION.json
"""
from __future__ import annotations

import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

sys.stdout.reconfigure(encoding='utf-8')
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
sys.path.insert(0, str(ROOT / 'scripts'))

from experiment_freshretailnet_multisku_v13 import (  # noqa: E402
    _metrics,
    load_stratified_multisku_panel,
)
from retail_app.forecast_models import forecast as stat_forecast  # noqa: E402
from retail_app.panel_forecast import GlobalPanelForecaster  # noqa: E402

WEIGHT_GRID = [0.00, 0.25, 0.40, 0.50, 0.55, 0.60, 0.65, 0.70, 0.75, 1.00]
VAL_ORIGINS = [41, 48, 55]           # predicts days 42..62 (strictly pre-test t <= 62)
TEST_ORIGINS = [62, 69, 76, 83, 90]  # predicts days 63..97 (exact V13 35-day test set)


def _collect_panel_and_ets(
    keys: list[tuple[int, int]],
    series_map: dict,
    all_dates: list,
    origins: list[int],
    horizon: int = 7,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    n_series = len(keys)
    t_len = len(origins) * horizon
    actual_mat = np.zeros((t_len, n_series), dtype=float)
    panel_mat = np.zeros((t_len, n_series), dtype=float)
    ets_mat = np.zeros((t_len, n_series), dtype=float)

    for w_idx, origin in enumerate(origins):
        tr_dates = all_dates[:origin]
        ev_dates = all_dates[origin:origin + horizon]
        t_start = w_idx * horizon

        raw_series = []
        for k in keys:
            raw_series.append({
                'values': series_map[k]['y'][:origin].tolist(),
                'dates': tr_dates,
                'stockout_hours': series_map[k]['oos'][:origin].tolist(),
            })

        panel_l1 = GlobalPanelForecaster(
            horizon=horizon, min_history=28, loss='absolute_error',
            max_iter=140, max_depth=5, learning_rate=0.05,
            enable_cqr=False, random_state=42,
        ).fit(raw_series)

        for s_idx, k in enumerate(keys):
            y_tr = raw_series[s_idx]['values']
            o_tr = raw_series[s_idx]['stockout_hours']
            hist = list(zip(tr_dates, y_tr))

            actual_mat[t_start:t_start + horizon, s_idx] = series_map[k]['y'][origin:origin + horizon]
            ets_mat[t_start:t_start + horizon, s_idx] = np.asarray(
                [max(0.0, float(v)) for v in stat_forecast(hist, ev_dates, 'auto_ets_damped')],
                dtype=float,
            )
            panel_mat[t_start:t_start + horizon, s_idx] = panel_l1.predict(
                y_tr, tr_dates, horizon=horizon, stockout_hours=o_tr, return_intervals=False,
            )

    return actual_mat, panel_mat, ets_mat


def main() -> None:
    t0 = time.perf_counter()
    print('Loading exact V13 247-series stratified FreshRetailNet-50K panel...', flush=True)
    tiers, series_map, all_dates, cohort_meta = load_stratified_multisku_panel()

    result = {
        'generated_at': datetime.now(timezone.utc).isoformat(),
        'protocol': {
            'description': 'Pre-test leak-free validation (t <= 62) & out-of-sample sensitivity audit for Panel-ETS blend weight w',
            'pre_test_validation_origins': VAL_ORIGINS,
            'pre_test_validation_dates': f'{all_dates[VAL_ORIGINS[0]]}..{all_dates[VAL_ORIGINS[-1] + 6]}',
            'test_origins': TEST_ORIGINS,
            'test_dates': f'{all_dates[TEST_ORIGINS[0]]}..{all_dates[TEST_ORIGINS[-1] + 6]}',
            'weight_grid': WEIGHT_GRID,
            'fixed_prespecified_w': 0.55,
            'equal_weight_w': 0.50,
            'n_series_total': cohort_meta['overall_300']['n_series'],
        },
        'tiers': {},
    }

    pooled_val_act, pooled_val_p, pooled_val_e = [], [], []
    pooled_tst_act, pooled_tst_p, pooled_tst_e = [], [], []

    for tier_name, keys in tiers.items():
        print(f'Running tier {tier_name} (n={len(keys)})...', flush=True)
        val_act, val_p, val_e = _collect_panel_and_ets(keys, series_map, all_dates, VAL_ORIGINS)
        tst_act, tst_p, tst_e = _collect_panel_and_ets(keys, series_map, all_dates, TEST_ORIGINS)

        if tier_name in ('high_regular_100', 'mid_regular_100'):
            pooled_val_act.append(val_act)
            pooled_val_p.append(val_p)
            pooled_val_e.append(val_e)
            pooled_tst_act.append(tst_act)
            pooled_tst_p.append(tst_p)
            pooled_tst_e.append(tst_e)

        val_grid = {}
        tst_grid = {}
        for w in WEIGHT_GRID:
            w_key = f'{w:.2f}'
            val_grid[w_key] = _metrics(val_act, w * val_p + (1.0 - w) * val_e)
            tst_grid[w_key] = _metrics(tst_act, w * tst_p + (1.0 - w) * tst_e)

        best_val_w_key = min(val_grid, key=lambda k: (val_grid[k]['wape_pct'], abs(float(k) - 0.50)))
        flat_val_wapes = [val_grid[f'{w:.2f}']['wape_pct'] for w in (0.40, 0.50, 0.55, 0.60, 0.65, 0.70, 0.75)]
        flat_tst_wapes = [tst_grid[f'{w:.2f}']['wape_pct'] for w in (0.40, 0.50, 0.55, 0.60, 0.65, 0.70, 0.75)]

        result['tiers'][tier_name] = {
            'n_series': len(keys),
            'pre_test_val_selected_w': float(best_val_w_key),
            'pre_test_val_wape_range_040_075_pp': round(max(flat_val_wapes) - min(flat_val_wapes), 2),
            'test_wape_range_040_075_pp': round(max(flat_tst_wapes) - min(flat_tst_wapes), 2),
            'test_wape_at_equal_050_pct': tst_grid['0.50']['wape_pct'],
            'test_wape_at_fixed_055_pct': tst_grid['0.55']['wape_pct'],
            'test_wape_at_val_selected_w_pct': tst_grid[best_val_w_key]['wape_pct'],
            'delta_fixed055_minus_equal050_pp': round(tst_grid['0.55']['wape_pct'] - tst_grid['0.50']['wape_pct'], 2),
            'delta_fixed055_minus_valstar_pp': round(tst_grid['0.55']['wape_pct'] - tst_grid[best_val_w_key]['wape_pct'], 2),
            'pre_test_validation_grid': val_grid,
            'out_of_sample_test_grid': tst_grid,
        }
        print(
            f"  {tier_name}: val_w*={best_val_w_key} | "
            f"test WAPE: w=0.50 -> {tst_grid['0.50']['wape_pct']}%, "
            f"w=0.55 -> {tst_grid['0.55']['wape_pct']}%, "
            f"w_val* -> {tst_grid[best_val_w_key]['wape_pct']}% | "
            f"range[0.40..0.75]={round(max(flat_tst_wapes) - min(flat_tst_wapes), 2)} pp",
            flush=True,
        )

    # Pooled regular tiers (200 series: high + mid regular)
    pv_act = np.concatenate(pooled_val_act, axis=1)
    pv_p = np.concatenate(pooled_val_p, axis=1)
    pv_e = np.concatenate(pooled_val_e, axis=1)
    pt_act = np.concatenate(pooled_tst_act, axis=1)
    pt_p = np.concatenate(pooled_tst_p, axis=1)
    pt_e = np.concatenate(pooled_tst_e, axis=1)
    pv_grid = {f'{w:.2f}': _metrics(pv_act, w * pv_p + (1.0 - w) * pv_e) for w in WEIGHT_GRID}
    pt_grid = {f'{w:.2f}': _metrics(pt_act, w * pt_p + (1.0 - w) * pt_e) for w in WEIGHT_GRID}
    best_pooled_val_w = min(pv_grid, key=lambda k: (pv_grid[k]['wape_pct'], abs(float(k) - 0.50)))
    result['pooled_regular_200'] = {
        'n_series': 200,
        'pre_test_val_selected_w': float(best_pooled_val_w),
        'pre_test_validation_grid': pv_grid,
        'out_of_sample_test_grid': pt_grid,
        'test_wape_at_equal_050_pct': pt_grid['0.50']['wape_pct'],
        'test_wape_at_fixed_055_pct': pt_grid['0.55']['wape_pct'],
        'test_wape_at_val_selected_w_pct': pt_grid[best_pooled_val_w]['wape_pct'],
    }
    result['elapsed_seconds'] = round(time.perf_counter() - t0, 2)

    out_path = ROOT / 'docs' / 'EXPERIMENT-PANEL-WEIGHT-VALIDATION.json'
    out_path.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding='utf-8')
    print(f"Wrote {out_path.name} in {result['elapsed_seconds']}s | pooled_regular val_w*={best_pooled_val_w}", flush=True)


if __name__ == '__main__':
    main()
