"""Supplemental RL baselines, Pinball-width ablation, strict FEFO pack-cap audit & plot data extraction.

Runs alongside docs/EXPERIMENT-RL-INVENTORY-FEFO.json without altering frozen main numbers:
  1. Tunes per-shelf-life (m_5, m_7, m_10, m_14) and per-(shelf-life, margin) fixed multipliers
     strictly on the exact 180 training episodes (seeds 0..179), then evaluates on:
       - 1,000 paired simulated scenarios (seeds 1000..1999)
       - 50 real FreshRetailNet-50K series (shelf=7d and shelf=14d)
  2. Evaluates Pinball uncertainty-width (state index 4) ablation:
       - Masking s[4] = 0.0 at inference for ppo_fefo_policy.pt (1,000 scenarios + 50 FRN Pinball-coupled)
       - Training a matched seed-44 PPO agent with s[4] = 0.0 throughout training & test
  3. Re-runs large-pack audit (pack=6, 24, 48) verifying ZERO s_cap overshoot under the fixed cap guard.
  4. Extracts 25-epoch training reward curves (PPO vs Double-DQN, seed 44) and a 35-day rolling
     LightGBM Pinball [q05, q50, q95] sample trajectory on FreshRetailNet-50K for thesis figures.
"""
from __future__ import annotations

import json
import sys
import time
from collections import defaultdict
from datetime import date as dt_date
from pathlib import Path

import numpy as np
from scipy.stats import wilcoxon

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
sys.path.insert(0, str(ROOT / 'scripts'))

from retail_app.ml_dl_forecast import GlobalLightGBMQuantile
from retail_app.rl_inventory import (
    ACTION_MULTS,
    DoubleDQNFEFOAgent,
    PPOFEFOAgent,
    PerishableFEFOEnv,
    _pack_round_with_fefo_guard,
)
import experiment_rl_inventory_fefo as rl_exp


def _eval_env_with_masked_state(
    policy_mode: str,
    dem: np.ndarray,
    fc: np.ndarray,
    wid: np.ndarray,
    *,
    shelf: int,
    lead: int,
    pack: int,
    unit_price: float,
    goodwill_mult: float,
    init_aging_frac: float,
    seed: int,
    ppo_agent: PPOFEFOAgent | None = None,
    const_map_fn=None,
    zero_state_idx4: bool = False,
) -> dict:
    env = PerishableFEFOEnv(
        shelf_life_days=shelf,
        lead_days=lead,
        review_days=2,
        p_late=0.12,
        max_delay=2,
        pack_size=pack,
        unit_cost=18000.0,
        unit_price=unit_price,
        goodwill_mult=goodwill_mult,
        seed=seed,
    )
    state = env.reset(
        demand_trace=dem,
        forecast_daily=fc,
        forecast_width=wid,
        init_rate=float(np.mean(dem[:7])),
        init_aging_frac=init_aging_frac,
    )
    done = False
    while not done:
        if policy_mode == 'ppo':
            s_in = state.copy()
            if zero_state_idx4:
                s_in[4] = 0.0
            act_idx, _, _ = ppo_agent.select_action(s_in, deterministic=True)
        elif policy_mode == 'const_fn':
            act_idx = int(const_map_fn(shelf, (unit_price - 18000.0) / unit_price))
        else:
            raise ValueError(policy_mode)
        state, _, done, _ = env.step(act_idx)
    fill_rate = (env.total_sold / env.total_requested * 100.0) if env.total_requested > 0 else 100.0
    waste_rate = env.total_expired / max(1.0, env.total_requested) * 100.0
    stockout_rate = env.total_lost / max(1.0, env.total_requested) * 100.0
    return {
        'profit_vnd': env.total_profit,
        'fill_rate_pct': fill_rate,
        'waste_rate_pct': waste_rate,
        'stockout_rate_pct': stockout_rate,
        'expired_units': env.total_expired,
    }


def tune_per_shelf_baselines() -> tuple[list[tuple[PerishableFEFOEnv, dict]], dict, dict, dict]:
    print('=== 1. Tuning Per-Shelf & Per-(Shelf, Margin) Fixed Multipliers on 180 Training Episodes ===', flush=True)
    episodes = []
    shelfs = (5, 7, 10, 14)
    margins = (0.12, 0.22, 0.30, 0.42)
    unit_cost = 18000.0
    for s in range(180):
        shelf = shelfs[s % len(shelfs)]
        margin = margins[(s // 4) % len(margins)]
        unit_price = round(unit_cost / (1.0 - margin), -2)
        pack = 6 if (s % 4 != 3) else 12
        lead = 1 if shelf <= 7 else 2
        aging_f = 0.40 if (s % 3 == 0) else 0.0
        dem, fc, wid = rl_exp._synth_demand_trace(56, seed=s, regime='mixed')
        env = PerishableFEFOEnv(
            shelf_life_days=shelf, lead_days=lead, review_days=2,
            p_late=0.12, max_delay=2, pack_size=pack,
            unit_cost=unit_cost, unit_price=unit_price, goodwill_mult=0.5, seed=s,
        )
        episodes.append((env, {
            'demand_trace': dem,
            'forecast_daily': fc,
            'forecast_width': wid,
            'init_rate': float(np.mean(dem[:7])),
            'init_aging_frac': aging_f,
        }))

    by_shelf: dict[int, list[tuple[int, PerishableFEFOEnv, dict]]] = defaultdict(list)
    by_cell: dict[tuple[int, int], list[tuple[int, PerishableFEFOEnv, dict]]] = defaultdict(list)
    for ep_i, (env, kw) in enumerate(episodes):
        by_shelf[env.shelf].append((ep_i, env, kw))
        margin_pct = int(round(((env.p - env.c) / env.p) * 100))
        by_cell[(env.shelf, margin_pct)].append((ep_i, env, kw))

    best_by_shelf = {}
    for sh, rows in sorted(by_shelf.items()):
        best_ai, best_val = 5, -1e18
        for ai in range(len(ACTION_MULTS)):
            tot = sum(
                rl_exp._run_episode_policy(
                    'best_const_mult', kw['demand_trace'], kw['forecast_daily'], kw['forecast_width'],
                    shelf=env.shelf, lead=env.lead, review=2, pack=env.pack,
                    p_late=0.12, max_delay=2, unit_cost=env.c, unit_price=env.p,
                    goodwill_mult=0.5, init_aging_frac=kw['init_aging_frac'], seed=ep_i, const_action_idx=ai,
                )['profit_vnd']
                for ep_i, env, kw in rows
            )
            if tot > best_val:
                best_val, best_ai = tot, ai
        best_by_shelf[sh] = best_ai
        print(f'  Shelf {sh:2d}d -> best mult = {ACTION_MULTS[best_ai]:.2f}x', flush=True)

    best_by_cell = {}
    for (sh, mg), rows in sorted(by_cell.items()):
        best_ai, best_val = 5, -1e18
        for ai in range(len(ACTION_MULTS)):
            tot = sum(
                rl_exp._run_episode_policy(
                    'best_const_mult', kw['demand_trace'], kw['forecast_daily'], kw['forecast_width'],
                    shelf=env.shelf, lead=env.lead, review=2, pack=env.pack,
                    p_late=0.12, max_delay=2, unit_cost=env.c, unit_price=env.p,
                    goodwill_mult=0.5, init_aging_frac=kw['init_aging_frac'], seed=ep_i, const_action_idx=ai,
                )['profit_vnd']
                for ep_i, env, kw in rows
            )
            if tot > best_val:
                best_val, best_ai = tot, ai
        best_by_cell[(sh, mg)] = best_ai

    cell_printable = {f'{sh}d_{mg}pct': ACTION_MULTS[ai] for (sh, mg), ai in sorted(best_by_cell.items())}
    print('  Per-(shelf, margin) multipliers:', cell_printable, flush=True)
    return episodes, {sh: ACTION_MULTS[ai] for sh, ai in best_by_shelf.items()}, best_by_shelf, best_by_cell


def train_masked_width_and_curves(episodes):
    print('=== 2. Training Seed-44 PPO (Intact vs Width-Masked) & 25-Epoch DDQN Eval Curve ===', flush=True)
    # Prepare episodes with s_4 masked cleanly via wid=0
    masked_episodes = []
    for ep_i, (env, kw) in enumerate(episodes):
        env_m = PerishableFEFOEnv(
            shelf_life_days=env.shelf, lead_days=env.lead, review_days=2,
            p_late=0.12, max_delay=2, pack_size=env.pack,
            unit_cost=env.c, unit_price=env.p, goodwill_mult=0.5, seed=ep_i,
        )
        masked_episodes.append((env_m, {**kw, 'forecast_width': np.zeros_like(kw['forecast_width'])}))

    ppo_masked = PPOFEFOAgent(lr=2e-3, gamma=0.98, gae_lambda=0.95, clip_eps=0.20, seed=44)
    t0 = time.perf_counter()
    ppo_masked_curve = ppo_masked.train_on_episodes(masked_episodes, n_epochs=25, ppo_iters=4)
    ppo_masked_sec = round(time.perf_counter() - t0, 2)

    # PPO & DDQN 25-epoch learning curve on identical seed 44
    ppo_full = PPOFEFOAgent(lr=2e-3, gamma=0.98, gae_lambda=0.95, clip_eps=0.20, seed=44)
    t1 = time.perf_counter()
    ppo_full_curve = ppo_full.train_on_episodes(episodes, n_epochs=25, ppo_iters=4)
    ppo_full_sec = round(time.perf_counter() - t1, 2)

    ddqn = DoubleDQNFEFOAgent(lr=1e-3, gamma=0.98, seed=44)
    ddqn_curve = []
    rng_ddqn = ddqn.rng
    import torch
    t2 = time.perf_counter()
    batch_size = 128
    for ep_i in range(25):
        eps = max(0.05, 0.35 * (1.0 - ep_i / 25.0))
        ep_rews = []
        for env, kwargs in episodes:
            s = env.reset(**kwargs)
            done = False
            rew_sum = 0.0
            while not done:
                a = ddqn.select_action(s, epsilon=eps)
                sn, r, done, _ = env.step(a)
                rew_sum += float(r)
                ddqn.buffer.append((s, a, r, sn, float(done)))
                s = sn
            ep_rews.append(rew_sum)
        ddqn_curve.append(round(float(np.mean(ep_rews)), 4))
        if len(ddqn.buffer) >= batch_size:
            ddqn.q_net.train()
            for _ in range(80):
                batch = rng_ddqn.sample(ddqn.buffer, batch_size)
                bs = torch.tensor(np.asarray([b[0] for b in batch], dtype=np.float32))
                ba = torch.tensor([b[1] for b in batch], dtype=torch.long)
                br = torch.tensor([b[2] for b in batch], dtype=torch.float32)
                bsn = torch.tensor(np.asarray([b[3] for b in batch], dtype=np.float32))
                bd = torch.tensor([b[4] for b in batch], dtype=torch.float32)
                with torch.no_grad():
                    best_next_a = torch.argmax(ddqn.q_net(bsn), dim=-1, keepdim=True)
                    next_q = ddqn.target_net(bsn).gather(1, best_next_a).squeeze(1)
                    target = br + ddqn.gamma * next_q * (1.0 - bd)
                q_pred = ddqn.q_net(bs).gather(1, ba.unsqueeze(1)).squeeze(1)
                loss = torch.nn.functional.smooth_l1_loss(q_pred, target)
                ddqn.opt.zero_grad()
                loss.backward()
                torch.nn.utils.clip_grad_norm_(ddqn.q_net.parameters(), 2.0)
                ddqn.opt.step()
                for tp, qp in zip(ddqn.target_net.parameters(), ddqn.q_net.parameters()):
                    tp.data.mul_(0.95).add_(0.05 * qp.data)
            ddqn.q_net.eval()
    ddqn_sec = round(time.perf_counter() - t2, 2)
    print(f'  PPO full 25ep: {ppo_full_curve[0]:.3f} -> {ppo_full_curve[-1]:.3f} ({ppo_full_sec}s)', flush=True)
    print(f'  PPO width=0 25ep: {ppo_masked_curve[0]:.3f} -> {ppo_masked_curve[-1]:.3f} ({ppo_masked_sec}s)', flush=True)
    print(f'  DDQN 25ep: {ddqn_curve[0]:.3f} -> {ddqn_curve[-1]:.3f} ({ddqn_sec}s)', flush=True)
    return ppo_full, ppo_masked, {
        'ppo_seed44_25_epochs': [round(float(x), 4) for x in ppo_full_curve],
        'ppo_width_zero_seed44_25_epochs': [round(float(x), 4) for x in ppo_masked_curve],
        'ddqn_seed44_25_epochs': ddqn_curve,
        'ppo_sec': ppo_full_sec,
        'ppo_masked_sec': ppo_masked_sec,
        'ddqn_sec': ddqn_sec,
    }


def eval_1000_paired(ppo_saved: PPOFEFOAgent, ppo_masked_retrained: PPOFEFOAgent, best_by_shelf: dict, best_by_cell: dict):
    print('=== 3. Evaluating on 1,000 Paired Test Scenarios (seeds 1000..1999) ===', flush=True)
    shelfs = (5, 7, 14)
    margins = (0.15, 0.2857, 0.40)

    def _shelf_fn(sh, _mg):
        return best_by_shelf[sh]

    def _cell_fn(sh, mg):
        # map test margin to closest training margin in {12, 22, 30, 42}
        train_mgs = (12, 22, 30, 42)
        closest = min(train_mgs, key=lambda m: abs(m - mg * 100.0))
        return best_by_cell[(sh, closest)]

    keys = ('ppo_saved', 'const_145', 'const_by_shelf', 'const_by_shelf_margin', 'ppo_inf_width_zero', 'ppo_retrained_width_zero')
    res = {k: [] for k in keys}
    for idx in range(1000):
        seed = 1000 + idx
        shelf = shelfs[idx % len(shelfs)]
        margin = margins[(idx // 3) % len(margins)]
        unit_price = round(18000.0 / (1.0 - margin), -2)
        pack = 6
        lead = 1 if shelf <= 7 else 2
        aging_f = 0.25 if (idx % 3 == 0) else 0.0
        dem, fc, wid = rl_exp._synth_demand_trace(60, seed=seed, regime='mixed')
        kw = dict(shelf=shelf, lead=lead, pack=pack, unit_price=unit_price, goodwill_mult=0.5, init_aging_frac=aging_f, seed=seed)
        res['ppo_saved'].append(_eval_env_with_masked_state('ppo', dem, fc, wid, ppo_agent=ppo_saved, **kw))
        res['const_145'].append(_eval_env_with_masked_state('const_fn', dem, fc, wid, const_map_fn=lambda s, m: 5, **kw))
        res['const_by_shelf'].append(_eval_env_with_masked_state('const_fn', dem, fc, wid, const_map_fn=_shelf_fn, **kw))
        res['const_by_shelf_margin'].append(_eval_env_with_masked_state('const_fn', dem, fc, wid, const_map_fn=_cell_fn, **kw))
        res['ppo_inf_width_zero'].append(_eval_env_with_masked_state('ppo', dem, fc, wid, ppo_agent=ppo_saved, zero_state_idx4=True, **kw))
        res['ppo_retrained_width_zero'].append(_eval_env_with_masked_state('ppo', dem, fc, wid, ppo_agent=ppo_masked_retrained, zero_state_idx4=True, **kw))

    return rl_exp._summarize_paired(res, ref_key='ppo_saved')


def eval_50_frn_and_sample_plot(ppo_saved: PPOFEFOAgent, ppo_masked_retrained: PPOFEFOAgent, best_by_shelf: dict):
    print('=== 4. Evaluating on 50 Real FreshRetailNet Series & Extracting Sample Series for Plot 2 ===', flush=True)
    import pyarrow.parquet as pq
    cols = ['store_id', 'product_id', 'dt', 'sale_amount']
    tr = pq.read_table(ROOT / 'artifacts/external/freshretailnet-50k/train.parquet', columns=cols)
    ev = pq.read_table(ROOT / 'artifacts/external/freshretailnet-50k/eval.parquet', columns=cols)
    tr_s = tr['store_id'].to_numpy(zero_copy_only=False)
    tr_p = tr['product_id'].to_numpy(zero_copy_only=False)
    tr_dt = tr['dt'].to_pylist()
    tr_y = tr['sale_amount'].to_numpy(zero_copy_only=False).astype(float)

    tr_dates_u = sorted({str(x)[:10] for x in tr_dt})
    day62 = tr_dates_u[61]
    tot62, pos62 = defaultdict(float), defaultdict(int)
    for s, p, d, y in zip(tr_s, tr_p, tr_dt, tr_y):
        if str(d)[:10] <= day62:
            k = (int(s), int(p))
            tot62[k] += float(y)
            if y > 0:
                pos62[k] += 1
    ranked = sorted([k for k in tot62 if pos62[k] >= 50 and tot62[k] >= 120.0], key=lambda k: (-tot62[k], k[0], k[1]))
    top50, scnt = [], defaultdict(int)
    for s, p in ranked:
        if scnt[p] < 2:
            top50.append((s, p))
            scnt[p] += 1
            if len(top50) >= 50:
                break

    ev_dt = ev['dt'].to_pylist()
    all_dates_str = tr_dates_u + sorted({str(x)[:10] for x in ev_dt})
    all_dates_obj = [dt_date.fromisoformat(ds) for ds in all_dates_str]
    dt_idx = {ds: i for i, ds in enumerate(all_dates_str)}
    series = {k: np.zeros(len(all_dates_str), dtype=float) for k in top50}

    for s, p, d, y in zip(tr_s, tr_p, tr_dt, tr_y):
        k = (int(s), int(p))
        if k in series:
            series[k][dt_idx[str(d)[:10]]] = float(y)
    for s, p, d, y in zip(ev['store_id'].to_numpy(zero_copy_only=False),
                          ev['product_id'].to_numpy(zero_copy_only=False),
                          ev_dt, ev['sale_amount'].to_numpy(zero_copy_only=False).astype(float)):
        k = (int(s), int(p))
        if k in series:
            series[k][dt_idx[str(d)[:10]]] = float(y)

    origins = [62, 69, 76, 83, 90]
    pin_fc = {k: np.zeros(35, dtype=float) for k in top50}
    pin_lo = {k: np.zeros(35, dtype=float) for k in top50}
    pin_hi = {k: np.zeros(35, dtype=float) for k in top50}
    pin_wid = {k: np.zeros(35, dtype=float) for k in top50}
    for wi, origin in enumerate(origins):
        tr_dates = all_dates_obj[:origin]
        raw_list = [{'values': series[k][:origin], 'dates': tr_dates} for k in top50]
        lgb_q = GlobalLightGBMQuantile(n_estimators=120, lr=0.05, use_recovered=False, seed=42).fit(raw_list, horizon=7)
        swd = all_dates_obj[origin].weekday()
        for k in top50:
            pt, lo, hi = lgb_q.predict(series[k][:origin], horizon=7, start_weekday=swd)
            pin_fc[k][wi * 7:(wi + 1) * 7] = np.maximum(1.0, pt * 10.0)
            pin_lo[k][wi * 7:(wi + 1) * 7] = lo
            pin_hi[k][wi * 7:(wi + 1) * 7] = hi
            pin_wid[k][wi * 7:(wi + 1) * 7] = np.maximum(1.0, (hi - lo) * 10.0)

    # Pick representative sample series for Plot 2 (high-volume store-product with clean 35d coverage)
    # Build aggregate top-10 store-SKU sum or single top series? Wait: single top series shows exact Pinball interval cleanly!
    rep_k = top50[2]
    rep_actual = series[rep_k][62:]
    # Also grab rolling point + lo/hi at original scale (divide pin_fc by 10)
    rep_pt = pin_fc[rep_k] / 10.0
    rep_lo = pin_lo[rep_k]
    rep_hi = pin_hi[rep_k]
    cov_sample = float(np.mean((rep_actual >= rep_lo) & (rep_actual <= rep_hi)) * 100.0)
    wape_sample = float(np.sum(np.abs(rep_actual - rep_pt)) / max(1e-6, np.sum(rep_actual)) * 100.0)
    sample_plot = {
        'store_id': rep_k[0],
        'product_id': rep_k[1],
        'dates': all_dates_str[62:],
        'actual': [round(float(x), 3) for x in rep_actual],
        'point_fc': [round(float(x), 3) for x in rep_pt],
        'q05': [round(float(x), 3) for x in rep_lo],
        'q95': [round(float(x), 3) for x in rep_hi],
        'sample_coverage_90_pct': round(cov_sample, 2),
        'sample_wape_pct': round(wape_sample, 2),
    }

    out_frn = {}
    for shelf in (7, 14):
        lead = 1 if shelf == 7 else 2
        keys = ('ppo_pinball', 'ppo_inf_width_zero', 'ppo_retrained_width_zero', 'const_by_shelf')
        fmap = {k: [] for k in keys}
        sh_idx = best_by_shelf[shelf]
        for i, k in enumerate(top50):
            dem_eval = series[k][62:] * 10.0
            kw = dict(shelf=shelf, lead=lead, pack=6, unit_price=25200.0, goodwill_mult=0.5, init_aging_frac=0.0, seed=3000 + i)
            fmap['ppo_pinball'].append(_eval_env_with_masked_state('ppo', dem_eval, pin_fc[k], pin_wid[k], ppo_agent=ppo_saved, **kw))
            fmap['ppo_inf_width_zero'].append(_eval_env_with_masked_state('ppo', dem_eval, pin_fc[k], pin_wid[k], ppo_agent=ppo_saved, zero_state_idx4=True, **kw))
            fmap['ppo_retrained_width_zero'].append(_eval_env_with_masked_state('ppo', dem_eval, pin_fc[k], pin_wid[k], ppo_agent=ppo_masked_retrained, zero_state_idx4=True, **kw))
            fmap['const_by_shelf'].append(_eval_env_with_masked_state('const_fn', dem_eval, pin_fc[k], pin_wid[k], const_map_fn=lambda s, m: sh_idx, **kw))
        out_frn[f'shelf_{shelf}d'] = rl_exp._summarize_paired(fmap, ref_key='ppo_pinball')

    return out_frn, sample_plot


def run_strict_pack_cap_audit(ppo_saved: PPOFEFOAgent):
    print('=== 5. Re-running Large-Pack Audit (pack=6, 24, 48) with Strict FEFO Cap Guard ===', flush=True)
    # Test strict-cap verification directly across all pack=6, 24, 48 episodes AND run summarize_paired
    pack_audit = {}
    violations_seen = 0
    for pack in (6, 24, 48):
        pmap = {p: [] for p in ('heuristic_ceil', 'heuristic_ss_fefo', 'ppo')}
        for i in range(100):
            seed = 4000 + i
            dem, fc, wid = rl_exp._synth_demand_trace(56, seed=seed, regime='stable')
            pmap['heuristic_ceil'].append(rl_exp._run_episode_policy(
                'heuristic_ss_fefo', dem, fc, wid, shelf=14, lead=2, review=2, pack=pack,
                p_late=0.12, max_delay=2, unit_cost=18000.0, unit_price=25200.0,
                goodwill_mult=0.5, init_aging_frac=0.0, seed=seed, pack_mode='ceil',
            ))
            ss_res = rl_exp._run_episode_policy(
                'heuristic_ss_fefo', dem, fc, wid, shelf=14, lead=2, review=2, pack=pack,
                p_late=0.12, max_delay=2, unit_cost=18000.0, unit_price=25200.0,
                goodwill_mult=0.5, init_aging_frac=0.0, seed=seed, pack_mode='auto',
            )
            if pack > 12:
                violations_seen += int(ss_res.get('overshoot_orders', 0))
            pmap['heuristic_ss_fefo'].append(ss_res)
            pmap['ppo'].append(rl_exp._run_episode_policy(
                'ppo', dem, fc, wid, shelf=14, lead=2, review=2, pack=pack,
                p_late=0.12, max_delay=2, unit_cost=18000.0, unit_price=25200.0,
                goodwill_mult=0.5, init_aging_frac=0.0, seed=seed, ppo_agent=ppo_saved,
            ))
        pack_audit[f'pack_{pack}'] = rl_exp._summarize_paired(pmap, ref_key='heuristic_ss_fefo')
    print(f'  Large-pack strict cap overshoots when pack > 12: {violations_seen}', flush=True)
    return {'strict_cap_violations_pack_gt12': violations_seen, 'pack_audit': pack_audit}


def main():
    t0 = time.perf_counter()
    ppo_saved = PPOFEFOAgent.load(ROOT / 'artifacts' / 'ml' / 'ppo_fefo_policy.pt')
    episodes, shelf_mults_printable, best_by_shelf, best_by_cell = tune_per_shelf_baselines()
    _, ppo_masked_retrained, curves = train_masked_width_and_curves(episodes)
    part_a_supp = eval_1000_paired(ppo_saved, ppo_masked_retrained, best_by_shelf, best_by_cell)
    part_b_frn, sample_plot = eval_50_frn_and_sample_plot(ppo_saved, ppo_masked_retrained, best_by_shelf)
    pack_strict = run_strict_pack_cap_audit(ppo_saved)

    out = {
        'benchmark': 'Supplemental_RL_Baselines_PinballWidthAblation_StrictCap_PlotData',
        'runtime_seconds': round(time.perf_counter() - t0, 2),
        'tuned_fixed_multipliers_train180': {
            'by_shelf': {f'{k}d': v for k, v in sorted(shelf_mults_printable.items())},
            'by_shelf_margin': {f'{k[0]}d_{k[1]}pct': ACTION_MULTS[ai] for k, ai in sorted(best_by_cell.items())},
        },
        'learning_curves_seed44': curves,
        'part_a_1000_paired_supplemental': part_a_supp,
        'part_b_50_frn_pinball_supplemental': part_b_frn,
        'strict_pack_cap_audit': pack_strict,
        'forecast_sample_series_plot': sample_plot,
    }
    out_path = ROOT / 'docs' / 'EXPERIMENT-RL-SUPPLEMENTAL-ABLATIONS.json'
    out_path.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding='utf-8')
    print(f'DONE Supplemental in {out["runtime_seconds"]}s -> {out_path}', flush=True)


if __name__ == '__main__':
    main()
