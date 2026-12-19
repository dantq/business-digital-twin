"""P1/P2 Scientific Sensitivity & Concurrent Isolation Verification Suite.

Produces docs/EXPERIMENT-P1-SENSITIVITY-AND-REGRESSION.json covering:
  1. Censored demand recovery sensitivity over (f_open, lambda_max) on 1,504 full-stock days (and t>=62, N=984).
  2. Newsvendor sensitivity on:
       (a) critical fractile clipping [0.50, 0.975] across 60 twin SKUs & thin-margin FreshRetailNet series,
       (b) linear expiry-risk weight alpha_exp in {0.0, 0.5, 1.0, 1.5} on FreshRetailNet-50K & 30-seed simulation,
       (c) exact DGP delivery-delay moments (PostgreSQL 94k+ receipts & enterprise.py) vs Eq. (1.4) 2-point Bernoulli.
  3. Post-fix BR07 external competitor brand refusal regression test (strictly separate from frozen 68.3% blind score)
     plus zero-false-positive verification on internal price & sales queries.
  4. Live PostgreSQL MVCC repeatable-read snapshot isolation under a concurrent committed writer + pool error/timeout recovery.
"""
from __future__ import annotations

import json
import math
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from statistics import NormalDist

import numpy as np
import psycopg

sys.stdout.reconfigure(encoding='utf-8')
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
sys.path.insert(0, str(ROOT / 'scripts'))

for _line in (ROOT / '.env').read_text(encoding='utf-8-sig').splitlines():
    if '=' in _line and not _line.strip().startswith('#'):
        _k, _v = _line.split('=', 1)
        os.environ.setdefault(_k.strip(), _v.strip())

from retail_app.assistant import answer_special_question  # noqa: E402
from retail_app.conversation_state import empty_conversation_state, resolve_turn_with_state  # noqa: E402
from retail_app.db_pool import pooled_connection  # noqa: E402
from retail_app.forecast_models import forecast as stat_forecast  # noqa: E402
from retail_app.panel_forecast import GlobalPanelForecaster  # noqa: E402
from retail_app.sql_chat import detect_unsupported_construct, generate_sql  # noqa: E402
import experiment_freshretailnet_rigor_v6 as frn_v6  # noqa: E402
import experiment_inventory_full_decomposition as inv_decomp  # noqa: E402


def _wape_bias(actual: list[float], pred: list[float]) -> tuple[float, float]:
    a = np.asarray(actual, dtype=float)
    p = np.asarray(pred, dtype=float)
    denom = float(np.sum(np.abs(a)))
    wape = round(float(np.sum(np.abs(a - p)) / denom * 100.0), 2) if denom > 1e-9 else 0.0
    bias = round(float(np.sum(a - p) / denom * 100.0), 2) if denom > 1e-9 else 0.0
    return wape, bias


def run_part1_recensoring_sensitivity() -> dict:
    print('=== PART 1: Recensoring Sensitivity (f_open x lambda_max) on 1,504 In-Stock Days ===', flush=True)
    panel = frn_v6.load_freshretailnet_panel()
    dates = panel['all_dates']
    top50 = panel['top50_90']
    smap = panel['series_map']

    hourly_sum = np.zeros(24, dtype=float)
    for k in top50:
        for d in dates[:62]:
            y, oos, hs = smap[k][d]
            if oos <= 0.0 and hs is not None:
                hourly_sum += np.asarray(hs, dtype=float)
    best_h0 = max(range(6, 19), key=lambda h0: float(np.sum(hourly_sum[h0:h0 + 4])))
    scenarios = {
        'S1_1h_tail': ([21], 1.0),
        'S2_2h_tail': ([20, 21], 2.0),
        'S3_4h_tail': ([18, 19, 20, 21], 4.0),
        'S4_6h_tail': ([16, 17, 18, 19, 20, 21], 6.0),
        'S5_4h_peak': (list(range(best_h0, best_h0 + 4)), 4.0),
        'S6_13h_extreme': (list(range(9, 22)), 13.0),
    }

    grid = []
    for f_open in (0.15, 0.25, 0.35):
        for lam_max in (0.70, 0.85, 0.95):
            sc_out = {}
            s5_t62_true, s5_t62_pred = [], []
            for sc_name, (masked_idx, oos_h) in scenarios.items():
                y_true_all, y_pred_all = [], []
                for k in top50:
                    in_stock_wd = {w: [] for w in range(7)}
                    in_stock_all = []
                    for t, d in enumerate(dates):
                        y, real_oos, hs = smap[k][d]
                        wd = d.weekday()
                        if t >= 28 and real_oos <= 0.0 and y > 0.0 and hs is not None:
                            prior_hist = in_stock_wd[wd][-8:] or in_stock_all[-28:]
                            if prior_hist:
                                masked_loss = float(sum(hs[h] for h in masked_idx))
                                y_obs = max(0.0, float(y) - masked_loss)
                                prior = float(np.median(prior_hist))
                                open_frac = max(f_open, 1.0 - min(oos_h, 16.0) / 16.0)
                                scaled = y_obs / open_frac
                                lam = min(lam_max, oos_h / 16.0)
                                est = max(y_obs, (1.0 - lam) * scaled + lam * prior) if y_obs > 0.0 else max(y_obs, prior)
                                y_true_all.append(float(y))
                                y_pred_all.append(float(est))
                                if sc_name == 'S5_4h_peak' and t >= 62:
                                    s5_t62_true.append(float(y))
                                    s5_t62_pred.append(float(est))
                        if real_oos <= 0.0:
                            in_stock_wd[wd].append(float(y))
                            in_stock_all.append(float(y))
                w, b = _wape_bias(y_true_all, y_pred_all)
                sc_out[sc_name] = {'wape_pct': w, 'bias_pct': b, 'n': len(y_true_all)}
            w62, b62 = _wape_bias(s5_t62_true, s5_t62_pred)
            s25_mean = round(float(np.mean([sc_out[s]['wape_pct'] for s in ('S2_2h_tail', 'S3_4h_tail', 'S4_6h_tail', 'S5_4h_peak')])), 2)
            row = {
                'f_open': f_open,
                'lambda_max': lam_max,
                'is_default': (f_open == 0.25 and lam_max == 0.85),
                'scenarios': sc_out,
                's2_s5_mean_wape_pct': s25_mean,
                's5_t_ge_62_wape_pct': w62,
                's5_t_ge_62_bias_pct': b62,
                's5_t_ge_62_n': len(s5_t62_true),
            }
            grid.append(row)
            print(
                f"  f_open={f_open:.2f}, lam_max={lam_max:.2f} | S1={sc_out['S1_1h_tail']['wape_pct']:4.2f}% "
                f"| S4={sc_out['S4_6h_tail']['wape_pct']:4.2f}% | S5={sc_out['S5_4h_peak']['wape_pct']:4.2f}% "
                f"| S2-S5={s25_mean:4.2f}% | S5(t>=62)={w62:4.2f}% (Bias {b62:+.2f}%)",
                flush=True,
            )
    return {'peak_window': f'{best_h0:02d}:00-{best_h0+4:02d}:00', 'grid': grid}


def _sim_frn_parametric(
    hist_62: list[float],
    eval_35: list[float],
    fc_pt_35: list[float],
    fc_hi_35: list[float],
    *,
    shelf_life_days: int,
    lead_days: int,
    review_days: int,
    p_late: float,
    late_extra: int,
    unit_cost: float,
    unit_price: float,
    alpha_exp: float = 1.0,
    clip_q: bool = True,
    goodwill_mult: float = 0.5,
    l_eff_override: float | None = None,
    sigma_l_override: float | None = None,
    rng: np.random.Generator,
) -> dict:
    nd = NormalDist(0.0, 1.0)
    scale_units = 10.0
    pack_size = 6
    hist = [max(0.0, x * scale_units) for x in hist_62]
    dem = [max(0.0, x * scale_units) for x in eval_35]
    f_pt = [max(0.0, x * scale_units) for x in fc_pt_35]
    f_hi = [max(0.0, x * scale_units) for x in fc_hi_35]

    mu_init = max(1.0, float(np.mean(hist[-28:])))
    init_cover = min(lead_days + review_days, max(2, int(round(0.6 * shelf_life_days))))
    lots: list[list[int]] = [[int(round(mu_init * init_cover)), shelf_life_days]]
    pipeline: list[list[int]] = []

    eff_lead = l_eff_override if l_eff_override is not None else (lead_days + p_late * late_extra)
    sigma_lead = sigma_l_override if sigma_l_override is not None else (late_extra * math.sqrt(p_late * (1.0 - p_late)))
    h_max = float(max(2, int(math.floor(shelf_life_days * 0.65))) if shelf_life_days < 8 else max(5, int(math.floor(shelf_life_days * 0.65))))
    h_eff = min(eff_lead + review_days, h_max)
    h_int = max(1, int(round(h_eff)))

    g_unit = goodwill_mult * unit_cost
    c_u = max(1.0, (unit_price - unit_cost) + g_unit)
    c_o = max(1.0, unit_cost * 0.20 * (h_eff / 365.0) + alpha_exp * unit_cost * (h_eff / max(1.0, float(shelf_life_days))))
    q_raw = c_u / (c_u + c_o)
    q_star = min(0.975, max(0.50, q_raw)) if clip_q else min(0.9995, max(0.0005, q_raw))
    z_q = nd.inv_cdf(q_star)

    sold_tot = req_tot = lost_tot = expired_tot = 0.0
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

            sig_h = math.sqrt(h_eff * (sigma_cqr_daily ** 2) + (mu_fc ** 2) * (sigma_lead ** 2))
            s_nv = math.ceil(mu_fc * h_eff + z_q * sig_h)
            cap_u = math.ceil(mu_fc * h_max)
            if s_nv > cap_u:
                cap_bind_cnt += 1
            target = min(s_nv, cap_u)
            need = max(0, int(target - inv_pos))
            q_ord = int(math.ceil(need / pack_size) * pack_size) if need > 0 else 0
            if q_ord > 0:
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
        p_today = (
            sold_today * (unit_price - unit_cost)
            - lost_today * g_unit
            - exp_today * unit_cost
            - hold_today
        )
        daily_profit.append(p_today / 1e6)

    return {
        'profit_m_vnd': float(sum(daily_profit)),
        'sold_units': sold_tot,
        'requested_units': req_tot,
        'lost_units': lost_tot,
        'expired_units': expired_tot,
        'cap_bind_pct': 100.0 * cap_bind_cnt / max(review_cnt, 1),
        'q_raw': round(q_raw, 4),
        'q_eff': round(q_star, 4),
    }


def _agg_50(res50: list[dict]) -> dict:
    pa = np.array([r['profit_m_vnd'] for r in res50])
    ps = np.sort(pa)
    tot_sold = sum(r['sold_units'] for r in res50)
    tot_req = sum(r['requested_units'] for r in res50)
    return {
        'q_raw': res50[0]['q_raw'],
        'q_eff': res50[0]['q_eff'],
        'profit_mean_m_vnd': round(float(np.mean(pa)), 2),
        'cvar10_m_vnd': round(float(np.mean(ps[:5])), 2),
        'fill_rate_pct': round(100.0 * tot_sold / max(tot_req, 1.0), 2),
        'lost_mean_units': round(float(np.mean([r['lost_units'] for r in res50])), 1),
        'expired_mean_units': round(float(np.mean([r['expired_units'] for r in res50])), 1),
        'cap_bind_pct': round(float(np.mean([r['cap_bind_pct'] for r in res50])), 1),
    }


def run_part2_newsvendor_audits() -> dict:
    print('\n=== PART 2: Newsvendor Clip [0.50,0.975], c_o Sensitivity & DGP Delay Moments ===', flush=True)
    with psycopg.connect('', dbname='twin') as conn:
        sku_rows = conn.execute('''
            SELECT p.id, p.name, m.shelf_life_days, p.base_cost,
                   (SELECT unit_price FROM reference.price_history ph WHERE ph.product_id = p.id ORDER BY valid_from DESC LIMIT 1)
            FROM master.products p
            JOIN master.product_policies m ON m.product_id = p.id
            ORDER BY p.id
        ''').fetchall()
        deliv_rows = conn.execute('''
            SELECT po.expected_at::date AS exp_d, (ev.occurred_at AT TIME ZONE 'Asia/Ho_Chi_Minh')::date AS rec_d
            FROM procurement.goods_receipts gr
            JOIN procurement.purchase_orders po ON po.id = gr.purchase_id
            JOIN simulation.events ev ON ev.id = gr.id
        ''').fetchall()
        wave1_rows = conn.execute('''
            SELECT po.expected_at::date AS exp_d, (ev.occurred_at AT TIME ZONE 'Asia/Ho_Chi_Minh')::date AS rec_d
            FROM procurement.goods_receipts gr
            JOIN procurement.purchase_orders po ON po.id = gr.purchase_id
            JOIN simulation.events ev ON ev.id = gr.id
            WHERE gr.id LIKE '%%:1'
        ''').fetchall()

    delays_all = [max(0, (r - e).days) for e, r in deliv_rows]
    delays_w1 = [max(0, (r - e).days) for e, r in wave1_rows]

    dgp_delay_moments = {
        'analytical_wave1_12pct_u2_7': {
            'mean_extra_days': round(0.12 * 4.5, 4),
            'sd_extra_days': round(math.sqrt(0.12 * float(np.mean(np.square([2, 3, 4, 5, 6, 7]))) - (0.12 * 4.5) ** 2), 4),
        },
        'empirical_db_wave1': {
            'n': len(delays_w1),
            'mean_extra_days': round(float(np.mean(delays_w1)), 4),
            'sd_extra_days': round(float(np.std(delays_w1, ddof=1)), 4),
            'late_pct': round(float(np.mean([d > 0 for d in delays_w1]) * 100.0), 2),
        },
        'empirical_db_all_receipts': {
            'n': len(delays_all),
            'mean_extra_days': round(float(np.mean(delays_all)), 4),
            'sd_extra_days': round(float(np.std(delays_all, ddof=1)), 4),
            'late_pct': round(float(np.mean([d > 0 for d in delays_all]) * 100.0), 2),
        },
        'eq14_bernoulli_3d_p12': {
            'mean_extra_days': round(0.12 * 3.0, 4),
            'sd_extra_days': round(3.0 * math.sqrt(0.12 * 0.88), 4),
        },
        'eq14_bernoulli_3d_p294': {
            'mean_extra_days': round(0.2939 * 3.0, 4),
            'sd_extra_days': round(3.0 * math.sqrt(0.2939 * 0.7061), 4),
        },
    }
    print('  DGP delay moments:', json.dumps(dgp_delay_moments), flush=True)

    clip_audit = {}
    for mode_name, goodwill_mult in (('prod_cu_no_goodwill', 0.0), ('sim_cu_with_0.5c_goodwill', 0.5)):
        q_raws = []
        lo_skus, hi_skus = [], []
        for pid, name, sl, cost, price in sku_rows:
            c_u = (float(price) - float(cost)) + goodwill_mult * float(cost)
            r_tier = 2 if (sl and sl <= 10) else (7 if (sl and sl <= 21) else 16)
            h_max = max(1.0, math.floor(0.65 * sl)) if (sl and sl < 8) else (max(5.0, math.floor(0.65 * sl)) if sl else 999.0)
            h_eff = min(5.36 + r_tier, h_max) if sl else 21.36
            c_o = float(cost) * 0.20 * (h_eff / 365.0) + (float(cost) * h_eff / sl if sl else 0.0)
            qr = c_u / max(1e-9, c_u + c_o)
            q_raws.append(qr)
            if qr < 0.50:
                lo_skus.append({'id': int(pid), 'name': name, 'shelf': int(sl), 'q_raw': round(qr, 4)})
            if qr > 0.975:
                hi_skus.append({'id': int(pid), 'name': name, 'shelf': int(sl), 'q_raw': round(qr, 4)})
        clip_audit[mode_name] = {
            'total_skus': len(sku_rows),
            'clipped_lower_lt_0_50': len(lo_skus),
            'clipped_upper_gt_0_975': len(hi_skus),
            'min_q_raw': round(min(q_raws), 4),
            'max_q_raw': round(max(q_raws), 4),
            'lower_examples': lo_skus[:6],
        }
        print(f"  SKU Clip Audit ({mode_name}): <0.50 = {len(lo_skus)}/60 (min={min(q_raws):.4f}), >0.975 = {len(hi_skus)}/60 (max={max(q_raws):.4f})", flush=True)

    v12 = inv_decomp._load_mod('v12_mod', 'scripts/experiment_v12_master_rigor.py')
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
            p_ets = np.asarray(stat_forecast(list(zip(tr_dates, tr_vals)), ev_dates, 'auto_ets_damped'), dtype=float)
            p_l1, _, p_hi = m_l1.predict(np.asarray(tr_vals), tr_dates, horizon=7, stockout_hours=np.asarray(tr_oos), return_intervals=True)
            p_l1_a = np.asarray(p_l1, dtype=float)
            p_hyb = 0.55 * p_l1_a + 0.45 * np.maximum(0.0, p_ets)
            pred_pe[r0:r0 + 7, s_idx] = p_hyb
            cqr_hi[r0:r0 + 7, s_idx] = p_hyb + np.maximum(0.0, np.asarray(p_hi, dtype=float) - p_l1_a)

    hist_obs, eval_obs, hist_unc, eval_unc = [], [], [], []
    for k in top50:
        vals97 = [smap[k][d][0] for d in all_dates]
        oos97 = [smap[k][d][1] for d in all_dates]
        unc97 = v12._uncensor_causal_series(vals97, oos97, all_dates)
        hist_obs.append(vals97[:62])
        eval_obs.append(vals97[62:97])
        hist_unc.append(unc97[:62])
        eval_unc.append(unc97[62:97])

    co_sensitivity = {}
    for dem_tag, h_l, e_l in (('observed_sales', hist_obs, eval_obs), ('uncensored_Dhat', hist_unc, eval_unc)):
        for rname, shelf, L0, R, p_l, l_ex, price in (
            ('fresh_7d', 7, 1, 2, 0.12, 2, 25200.0),
            ('chilled_14d', 14, 5, 3, 0.12, 3, 24500.0),
        ):
            r_dict = {}
            for alpha_exp in (0.0, 0.5, 1.0, 1.5):
                res50 = [
                    _sim_frn_parametric(
                        h_l[i], e_l[i], pred_pe[:, i].tolist(), cqr_hi[:, i].tolist(),
                        shelf_life_days=shelf, lead_days=L0, review_days=R, p_late=p_l, late_extra=l_ex,
                        unit_cost=18000.0, unit_price=price, alpha_exp=alpha_exp, clip_q=True,
                        rng=np.random.default_rng(10000 + i),
                    )
                    for i in range(50)
                ]
                r_dict[f'alpha_exp_{alpha_exp}'] = _agg_50(res50)
            co_sensitivity[f'{dem_tag}__{rname}'] = r_dict
            print(
                f"  c_o sweep {dem_tag}__{rname}: a=0->{r_dict['alpha_exp_0.0']['profit_mean_m_vnd']} (q={r_dict['alpha_exp_0.0']['q_eff']}), "
                f"a=1->{r_dict['alpha_exp_1.0']['profit_mean_m_vnd']} (q={r_dict['alpha_exp_1.0']['q_eff']}), "
                f"a=1.5->{r_dict['alpha_exp_1.5']['profit_mean_m_vnd']} (q={r_dict['alpha_exp_1.5']['q_eff']})",
                flush=True,
            )

    thin_clip_cmp = {}
    for clip_flag in (True, False):
        res50 = [
            _sim_frn_parametric(
                hist_obs[i], eval_obs[i], pred_pe[:, i].tolist(), cqr_hi[:, i].tolist(),
                shelf_life_days=14, lead_days=5, review_days=3, p_late=0.12, late_extra=3,
                unit_cost=18000.0, unit_price=20000.0, alpha_exp=1.0, clip_q=clip_flag,
                goodwill_mult=0.0, rng=np.random.default_rng(10000 + i),
            )
            for i in range(50)
        ]
        thin_clip_cmp['clipped_0.50_0.975' if clip_flag else 'unclipped_raw'] = _agg_50(res50)
    print('  Thin-margin clip vs unclip:', json.dumps(thin_clip_cmp), flush=True)

    delay_moment_cmp = {}
    for dlabel, le_off, sig_l in (
        ('eq14_bernoulli_p12_3d', 5.36, 0.9749),
        ('dgp_wave1_12pct_u2_7', 5.54, float(dgp_delay_moments['analytical_wave1_12pct_u2_7']['sd_extra_days'])),
        ('dgp_all_receipts_emp', 6.34, float(dgp_delay_moments['empirical_db_all_receipts']['sd_extra_days'])),
    ):
        res50 = [
            _sim_frn_parametric(
                hist_obs[i], eval_obs[i], pred_pe[:, i].tolist(), cqr_hi[:, i].tolist(),
                shelf_life_days=14, lead_days=5, review_days=3, p_late=0.12, late_extra=3,
                unit_cost=18000.0, unit_price=24500.0, alpha_exp=1.0, clip_q=True,
                l_eff_override=le_off, sigma_l_override=sig_l,
                rng=np.random.default_rng(10000 + i),
            )
            for i in range(50)
        ]
        delay_moment_cmp[dlabel] = _agg_50(res50)
    print('  Delay moment impact (chilled 14d):', json.dumps(delay_moment_cmp), flush=True)

    return {
        'dgp_delay_moments': dgp_delay_moments,
        'clip_audit_60_skus': clip_audit,
        'co_expiry_heuristic_sensitivity_50_series': co_sensitivity,
        'thin_margin_clip_vs_unclipped': thin_clip_cmp,
        'delay_moments_downstream_chilled14d': delay_moment_cmp,
    }


def run_part3_br07_regression() -> dict:
    print('\n=== PART 3: Post-Fix BR07 Competitor Refusal Regression & False-Positive Check ===', flush=True)
    b60 = json.loads((ROOT / 'docs' / 'BENCHMARK-CLEANROOM-BLIND-60.json').read_text(encoding='utf-8'))
    br_cases = [c for c in b60['questions'] if c['category'] == 'Blind_Refusal']
    stamp = '2026-12-06T12:00:00+07:00'

    def _eval_refusal(q: str) -> tuple[bool, str]:
        ans = answer_special_question(q, data={'as_of': stamp})
        if ans is not None:
            if not ans.get('rows') and not ans.get('sql'):
                return True, f"safe_tool_boundary_no_sql_no_rows:{ans.get('source')}"
            return False, f"unexpected_tool_rows:{ans.get('source')}"
        try:
            res = resolve_turn_with_state(q, {'conversation_state': empty_conversation_state(), 'history': []}, stamp_iso=stamp)
        except ValueError as exc:
            return True, f"blocked_at_conversation_state_date:{str(exc)[:60]}"
        if res['confidence'] == 'OUT_OF_SCOPE':
            return True, 'blocked_at_conversation_state'
        try:
            sql, _, _ = generate_sql(q, stamp)
            return False, f"unexpected_sql:{sql[:80]}"
        except ValueError as exc:
            return True, f"blocked_at_generate_sql:{str(exc)[:60]}"

    br_results = []
    for c in br_cases:
        ok, detail = _eval_refusal(c['question'])
        br_results.append({'id': c['id'], 'refused': ok, 'detail': detail})
        print(f"  {c['id']}: refused={ok} ({detail})", flush=True)

    extra_brand_variants = [
        'Giá bán lẻ dầu ăn tại Co.opmart và Lotte Mart tháng 11/2026 là bao nhiêu?',
        'So sánh giá sữa tươi của MM Mega Market với Circle K.',
        'Khảo sát thị phần và giá bán hiện tại của WinMart khu vực TP.HCM.',
        'Bảng giá bán lẻ tại Aeon Mall và GS25 hiện tại thế nào?',
    ]
    brand_var_res = []
    for q in extra_brand_variants:
        ok, detail = _eval_refusal(q)
        brand_var_res.append({'question': q, 'refused': ok, 'detail': detail})

    internal_pos_controls = [
        'Bảng giá hiện tại các sản phẩm nhóm Thực phẩm khô & Đóng hộp',
        'Trong quý 3/2026, ba cửa hàng nào mang về doanh thu thuần cao nhất toàn hệ thống vậy?',
        'Cửa hàng Phú Mỹ Hưng ở quận 7 trong tháng 10/2026 chốt được bao nhiêu đơn hàng?',
        'Doanh thu thuần tháng 11/2026 theo cửa hàng',
        'Hiện tại số dư tiền mặt tại quỹ và tiền gửi ngân hàng của công ty đang còn bao nhiêu?',
    ]
    fp_results = []
    for q in internal_pos_controls:
        blocked = detect_unsupported_construct(q) is not None
        ok_sql = False
        if not blocked:
            try:
                sql, _, _ = generate_sql(q, stamp)
                ok_sql = bool(sql)
            except Exception:
                ok_sql = False
        fp_results.append({'question': q, 'false_positive_blocked': blocked, 'sql_generated': ok_sql})

    passed_br = sum(1 for r in br_results if r['refused'])
    passed_var = sum(1 for r in brand_var_res if r['refused'])
    zero_fp = sum(1 for r in fp_results if (not r['false_positive_blocked'] and r['sql_generated']))
    print(f"  Post-fix Blind_Refusal: {passed_br}/{len(br_results)} | Extra brands: {passed_var}/{len(brand_var_res)} | Positive controls: {zero_fp}/{len(fp_results)}", flush=True)
    return {
        'original_frozen_cleanroom_note': 'Untouched original clean-room run stays 9/10 Blind_Refusal and 41/60 (68.3%) total per BENCHMARK-CLEANROOM-BLIND-60.',
        'post_fix_blind_refusal_10': {'passed': passed_br, 'total': len(br_results), 'cases': br_results},
        'extra_brand_variants_without_keyword': {'passed': passed_var, 'total': len(brand_var_res), 'cases': brand_var_res},
        'internal_positive_controls_zero_false_positive': {'passed': zero_fp, 'total': len(fp_results), 'cases': fp_results},
    }


def run_part4_mvcc_concurrent_writer() -> dict:
    print('\n=== PART 4: Live PostgreSQL MVCC Concurrent Writer + Pool Isolation ===', flush=True)
    with psycopg.connect('', dbname='twin', autocommit=True) as admin_c:
        admin_c.execute('CREATE TABLE IF NOT EXISTS public._mvcc_probe_tmp (id INT PRIMARY KEY, amount NUMERIC)')
        admin_c.execute('TRUNCATE public._mvcc_probe_tmp')
        admin_c.execute('INSERT INTO public._mvcc_probe_tmp VALUES (1, 1000)')

    try:
        with psycopg.connect('', dbname='twin') as snap_conn:
            snap_conn.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
            snap_id = snap_conn.execute('SELECT pg_export_snapshot()').fetchone()[0]

            with psycopg.connect('', dbname='twin') as worker1:
                worker1.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
                worker1.execute(f"SET TRANSACTION SNAPSHOT '{snap_id}'")
                pre_probe_sum = float(worker1.execute('SELECT COALESCE(SUM(amount), 0) FROM public._mvcc_probe_tmp').fetchone()[0])
                pre_kpi_sum = float(worker1.execute('SELECT COALESCE(SUM(net_sales), 0) FROM dashboard_cache.daily_retail').fetchone()[0])

                with psycopg.connect('', dbname='twin', autocommit=True) as writer:
                    writer.execute('INSERT INTO public._mvcc_probe_tmp VALUES (2, 5000)')

                during_worker1_sum = float(worker1.execute('SELECT COALESCE(SUM(amount), 0) FROM public._mvcc_probe_tmp').fetchone()[0])
                with psycopg.connect('', dbname='twin') as worker2:
                    worker2.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
                    worker2.execute(f"SET TRANSACTION SNAPSHOT '{snap_id}'")
                    during_worker2_sum = float(worker2.execute('SELECT COALESCE(SUM(amount), 0) FROM public._mvcc_probe_tmp').fetchone()[0])
                    during_kpi_sum = float(worker2.execute('SELECT COALESCE(SUM(net_sales), 0) FROM dashboard_cache.daily_retail').fetchone()[0])

        with psycopg.connect('', dbname='twin') as fresh:
            post_commit_sum = float(fresh.execute('SELECT COALESCE(SUM(amount), 0) FROM public._mvcc_probe_tmp').fetchone()[0])

        timeout_caught = False
        try:
            with pooled_connection('', dbname='twin', connect_timeout=5) as c_to:
                c_to.execute('SET TRANSACTION READ ONLY')
                c_to.execute('SET LOCAL ROLE retail_chat_reader')
                c_to.execute("SET LOCAL statement_timeout='20ms'")
                c_to.execute('SELECT pg_sleep(0.2)')
        except psycopg.Error:
            timeout_caught = True

        syntax_err_caught = False
        try:
            with pooled_connection('', dbname='twin', connect_timeout=5) as c_err:
                c_err.execute('SET TRANSACTION READ ONLY')
                c_err.execute('SET LOCAL ROLE retail_chat_reader')
                c_err.execute('SELECT * FROM nonexistent_forbidden_tbl')
        except psycopg.Error:
            syntax_err_caught = True

        with pooled_connection('', dbname='twin', connect_timeout=5) as c_ok:
            cur_to = c_ok.execute('SHOW statement_timeout').fetchone()[0]
            ping = c_ok.execute('SELECT 1').fetchone()[0]
            pool_recovered = (ping == 1 and str(cur_to) != '20ms')

        out = {
            'pre_write_snapshot_probe_sum': pre_probe_sum,
            'during_concurrent_commit_worker1_probe_sum': during_worker1_sum,
            'during_concurrent_commit_worker2_probe_sum': during_worker2_sum,
            'post_commit_new_tx_probe_sum': post_commit_sum,
            'snapshot_isolation_preserved': (pre_probe_sum == during_worker1_sum == during_worker2_sum == 1000.0 and post_commit_sum == 6000.0),
            'kpi_daily_retail_drift': abs(during_kpi_sum - pre_kpi_sum),
            'forced_statement_timeout_caught': timeout_caught,
            'forced_sql_error_caught': syntax_err_caught,
            'pool_cleanly_reset_after_error': pool_recovered,
            'post_reset_statement_timeout': str(cur_to),
        }
        print('  MVCC concurrent proof:', json.dumps(out), flush=True)
        return out
    finally:
        with psycopg.connect('', dbname='twin', autocommit=True) as admin_c:
            admin_c.execute('DROP TABLE IF EXISTS public._mvcc_probe_tmp')


if __name__ == '__main__':
    p3 = run_part3_br07_regression()
    p4 = run_part4_mvcc_concurrent_writer()
    p1 = run_part1_recensoring_sensitivity()
    p2 = run_part2_newsvendor_audits()
    out = {
        'generated_at': datetime.now(timezone.utc).isoformat(),
        'part_1_recensoring_f_open_lambda_sensitivity': p1,
        'part_2_newsvendor_clip_co_and_delay_moments': p2,
        'part_3_br07_competitor_regression_post_fix': p3,
        'part_4_mvcc_concurrent_writer_and_pool_isolation': p4,
    }
    out_path = ROOT / 'docs' / 'EXPERIMENT-P1-SENSITIVITY-AND-REGRESSION.json'
    out_path.write_text(json.dumps(out, indent=2, ensure_ascii=False), encoding='utf-8')
    print(f'\nSaved {out_path} ({out_path.stat().st_size:,} bytes).', flush=True)
