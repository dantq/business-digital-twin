"""Deep Reinforcement Learning (PPO & Double-DQN) Perishable FEFO Inventory Benchmark.

Trains PPOFEFOAgent and DoubleDQNFEFOAgent strictly on historical pre-cutoff data
(diverse heterogeneous margins, shelf lives, pack sizes, demand volatility, and initial
near-expiry aging), saves `artifacts/ml/ppo_fefo_policy.pt`, and evaluates without leakage on:
  Part A: 1,000-scenario paired risk & tail-CVaR benchmark (seeds 1000..1999) spanning
          margins {15%, 28.6%, 40%}, shelf {5d, 7d, 14d}, and mixed volatility/shocks.
  Part B: 50 real FreshRetailNet perishable SKU-store series (Days 63..97, 7d & 14d shelf lives).
  Part C: Multi-regime stress test (Baseline, Demand Surge +40%, Supply Delay 35%).
  Part D: Discrete pack-size overshoot guard audit (m_pack in {6, 12, 24, 48}) & goodwill sensitivity.
"""
from __future__ import annotations

import json
import math
import random
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np
import pyarrow.parquet as pq
import torch
from scipy.stats import wilcoxon

torch.set_num_threads(min(8, torch.get_num_threads() or 8))
sys.stdout.reconfigure(encoding='utf-8')

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))

from retail_app.forecast import newsvendor_order_quantity  # noqa: E402
from retail_app.ml_dl_forecast import GlobalLightGBMQuantile  # noqa: E402
from retail_app.rl_inventory import (  # noqa: E402
    ACTION_DIM,
    ACTION_MULTS,
    DoubleDQNFEFOAgent,
    PPOFEFOAgent,
    PerishableFEFOEnv,
    _pack_round_with_fefo_guard,
)


def _cvar(vals: np.ndarray, q: float = 0.10) -> float:
    k = max(1, int(round(len(vals) * q)))
    return float(np.mean(np.sort(vals)[:k]))


def _bootstrap_ci(vals: np.ndarray, n_boot: int = 2000, seed: int = 42) -> list[float]:
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, len(vals), size=(n_boot, len(vals)))
    means = vals[idx].mean(axis=1)
    lo, hi = np.percentile(means, [2.5, 97.5])
    return [round(float(lo), 2), round(float(hi), 2)]


def _cohens_dz(diff: np.ndarray) -> float:
    sd = float(np.std(diff, ddof=1))
    return round(float(np.mean(diff) / sd), 4) if sd > 1e-12 else 0.0


def _holm_adjust(pvals: dict[str, float]) -> dict[str, float]:
    items = sorted(pvals.items(), key=lambda kv: kv[1])
    m = len(items)
    out = {}
    rmax = 0.0
    for r, (k, p) in enumerate(items):
        rmax = max(rmax, min(1.0, p * (m - r)))
        out[k] = round(float(rmax), 6)
    return out


def _synth_demand_trace(n_days: int, seed: int, regime: str = 'mixed') -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    rng = random.Random(seed)
    base = rng.uniform(5.0, 18.0)
    kind = rng.choice(('stable', 'surge', 'drop', 'volatile')) if regime == 'mixed' else regime
    vol = 0.42 if kind == 'volatile' else 0.18
    trend = rng.uniform(-0.14, 0.14)
    wd_mult = [0.92, 0.88, 0.90, 0.96, 1.05, 1.18, 1.11]
    demands = np.zeros(n_days, dtype=float)
    shock_s = rng.randint(12, max(13, n_days // 2))
    for t in range(n_days):
        sh = 1.45 if (kind == 'surge' and shock_s <= t < shock_s + 14) else (0.55 if (kind == 'drop' and shock_s <= t < shock_s + 14) else 1.0)
        mu_t = base * wd_mult[t % 7] * (1.0 + trend * t / max(1, n_days - 1)) * sh
        noise = rng.lognormvariate(-0.5 * vol * vol, vol)
        demands[t] = max(0.0, float(round(mu_t * noise)))

    fc = np.zeros(n_days, dtype=float)
    width = np.zeros(n_days, dtype=float)
    for t in range(n_days):
        if t < 7:
            fc[t] = base * wd_mult[t % 7]
            width[t] = 0.65 * fc[t]
        else:
            hist_w = demands[max(0, t - 21):t]
            m_t = float(np.mean(hist_w))
            s_t = float(np.std(hist_w))
            fc[t] = max(0.5, m_t * wd_mult[t % 7] / float(np.mean(wd_mult)))
            width[t] = max(1.0, 2.5 * s_t)
    return demands, fc, width


def train_rl_agents(seeds: tuple[int, ...] = (42, 43, 44, 45, 46)):
    print('=== Training 5-Seed Equal-Epoch PPO-FEFO & Double-DQN Agents ===', flush=True)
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
        dem, fc, wid = _synth_demand_trace(56, seed=s, regime='mixed')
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

    ppo_agents: list[tuple[int, PPOFEFOAgent]] = []
    ddqn_agents: list[tuple[int, DoubleDQNFEFOAgent]] = []
    ppo_times, ddqn_times, curves = [], [], []
    for sd in seeds:
        ppo = PPOFEFOAgent(lr=2e-3, gamma=0.98, gae_lambda=0.95, clip_eps=0.20, seed=sd)
        t0 = time.perf_counter()
        rc = ppo.train_on_episodes(episodes, n_epochs=25, ppo_iters=4)
        ppo_times.append(round(time.perf_counter() - t0, 2))
        curves.append(rc)
        ppo_agents.append((sd, ppo))

        ddqn = DoubleDQNFEFOAgent(lr=1e-3, gamma=0.98, seed=sd)
        t1 = time.perf_counter()
        ddqn.train_on_episodes(episodes, n_epochs=25, updates_per_epoch=80)
        ddqn_times.append(round(time.perf_counter() - t1, 2))
        ddqn_agents.append((sd, ddqn))
        print(f'  Seed {sd}: PPO {ppo_times[-1]}s (reward {round(rc[0],2)}->{round(rc[-1],2)}) | DDQN {ddqn_times[-1]}s', flush=True)

    return episodes, ppo_agents, ddqn_agents, curves, ppo_times, ddqn_times


def fit_tuned_base_stock_params(episodes: list[tuple[PerishableFEFOEnv, dict]]) -> dict[tuple[bool, bool], tuple[float, float]]:
    """Grid-search (z_val, cap_ratio) per (short_shelf, low_margin) bucket strictly on the 180 training episodes."""
    print('=== Fitting Tuned Base-Stock + FEFO Cap strictly on 180 Training Episodes ===', flush=True)
    buckets: dict[tuple[bool, bool], list[tuple[PerishableFEFOEnv, dict]]] = defaultdict(list)
    for env, kw in episodes:
        margin = (env.p - env.c) / max(1e-6, env.p)
        buckets[(env.shelf <= 7, margin < 0.25)].append((env, kw))

    fitted: dict[tuple[bool, bool], tuple[float, float]] = {}
    for b_key, b_eps in buckets.items():
        best_score = -1e18
        best_cfg = (0.6, 0.75)
        for z_val in (-0.2, 0.2, 0.6, 1.0, 1.4, 1.8):
            for cap_r in (0.55, 0.65, 0.75, 0.85):
                tot = 0.0
                for ep_i, (env, kw) in enumerate(b_eps):
                    res = _run_episode_policy(
                        'tuned_base_stock_fefo', kw['demand_trace'], kw['forecast_daily'], kw['forecast_width'],
                        shelf=env.shelf, lead=env.lead, review=env.review_days, pack=env.pack,
                        p_late=env.p_late, max_delay=env.max_delay, unit_cost=env.c, unit_price=env.p,
                        goodwill_mult=env.g / max(1e-6, env.c), init_aging_frac=kw['init_aging_frac'],
                        seed=ep_i, tuned_params={b_key: (z_val, cap_r)},
                    )
                    tot += res['profit_vnd']
                if tot > best_score:
                    best_score = tot
                    best_cfg = (z_val, cap_r)
        fitted[b_key] = best_cfg
        print(f'  Bucket shelf<=7:{b_key[0]} margin<25%:{b_key[1]} ({len(b_eps)} eps) -> z={best_cfg[0]}, cap={best_cfg[1]}', flush=True)
    return fitted


def fit_best_constant_multiplier(episodes: list[tuple[PerishableFEFOEnv, dict]]) -> tuple[int, float, dict]:
    """Select the single best fixed cover multiplier strictly on the 180 training episodes (zero leakage)."""
    print('=== Fitting Best Fixed Cover Multiplier strictly on 180 Training Episodes ===', flush=True)
    by_mult: dict[str, float] = {}
    best_idx = 5
    best_prof = -1e18
    for ai, mult in enumerate(ACTION_MULTS):
        profs = []
        for ep_i, (env, kw) in enumerate(episodes):
            res = _run_episode_policy(
                'best_const_mult', kw['demand_trace'], kw['forecast_daily'], kw['forecast_width'],
                shelf=env.shelf, lead=env.lead, review=env.review_days, pack=env.pack,
                p_late=env.p_late, max_delay=env.max_delay, unit_cost=env.c, unit_price=env.p,
                goodwill_mult=env.g / max(1e-6, env.c), init_aging_frac=kw['init_aging_frac'],
                seed=ep_i, const_action_idx=ai,
            )
            profs.append(res['profit_vnd'])
        mp = float(np.mean(profs))
        by_mult[f'{mult:.2f}x'] = round(mp, 1)
        if mp > best_prof:
            best_prof = mp
            best_idx = ai
    print(f'  Best constant multiplier on train: {ACTION_MULTS[best_idx]:.2f}x (mean {best_prof:,.1f} VND)', flush=True)
    return best_idx, float(ACTION_MULTS[best_idx]), by_mult


def _run_episode_policy(
    policy: str,
    dem: np.ndarray,
    fc: np.ndarray,
    wid: np.ndarray,
    *,
    shelf: int,
    lead: int,
    review: int,
    pack: int,
    p_late: float,
    max_delay: int,
    unit_cost: float,
    unit_price: float,
    goodwill_mult: float,
    init_aging_frac: float,
    seed: int,
    ppo_agent: PPOFEFOAgent | None = None,
    ddqn_agent: DoubleDQNFEFOAgent | None = None,
    pack_mode: str = 'auto',
    action_counter: Counter | None = None,
    tuned_params: dict[tuple[bool, bool], tuple[float, float]] | None = None,
    const_action_idx: int = 5,
) -> dict:
    env = PerishableFEFOEnv(
        shelf_life_days=shelf, lead_days=lead, review_days=review,
        p_late=p_late, max_delay=max_delay, pack_size=pack,
        unit_cost=unit_cost, unit_price=unit_price, goodwill_mult=goodwill_mult, seed=seed,
    )
    state = env.reset(
        demand_trace=dem, forecast_daily=fc, forecast_width=wid,
        init_rate=float(np.mean(dem[:7])), init_aging_frac=init_aging_frac,
    )
    done = False
    overshoot_cnt = 0
    order_cnt = 0
    while not done:
        if policy == 'ppo':
            act_idx, _, _ = ppo_agent.select_action(state, deterministic=True)
            if action_counter is not None:
                action_counter[int(act_idx)] += 1
            state, _, done, _ = env.step(act_idx)
        elif policy == 'ddqn':
            act_idx = ddqn_agent.select_action(state, epsilon=0.0)
            state, _, done, _ = env.step(act_idx)
        elif policy == 'best_const_mult':
            state, _, done, _ = env.step(const_action_idx)
        else:
            idx = min(env.t, len(fc) - 1)
            rate = max(0.1, float(fc[idx]))
            sd = max(0.2, float(wid[idx]) / 3.29)
            inv_pos = int(round(env._inv_pos()))
            usable = int(round(float(np.sum(env.buckets))))
            inc = int(round(float(sum(env.pipeline.values()))))
            h_max = max(1.0, float(shelf) * 0.65)
            s_cap = int(math.ceil(rate * h_max))
            if policy == 'static_21d':
                target = int(math.ceil(rate * 21.0))
                need = max(0, target - inv_pos)
                q = int(math.ceil(need / pack) * pack) if need > 0 else 0
            elif policy == 'heuristic_ss_fefo':
                q = newsvendor_order_quantity(
                    daily_rate=rate, available=usable, incoming=inc, purchase_multiple=pack,
                    lead_days=float(lead), review_days=float(review), demand_std=sd,
                    unit_price=unit_price, unit_cost=unit_cost, shelf_life_days=shelf,
                    supplier_late_pct=p_late * 100.0, fefo_cap_ratio=0.65,
                    auto_tier_review=False, pack_rounding_mode=pack_mode, variance_mode='iid',
                )
            elif policy == 'tuned_base_stock_fefo':
                margin_here = (unit_price - unit_cost) / max(1e-6, unit_price)
                b_key = (shelf <= 7, margin_here < 0.25)
                z_val, cap_r = (tuned_params or {}).get(b_key, (0.6, 0.75))
                s_cap_tuned = max(1, int(math.ceil(rate * float(shelf) * cap_r)))
                eff_lead = float(lead) + float(p_late) * (0.5 * float(max_delay) + 0.5)
                cov_days = eff_lead + float(review)
                desired = rate * cov_days + z_val * math.sqrt(max(1.0, cov_days)) * sd
                need = max(0.0, desired - env._inv_pos())
                q = _pack_round_with_fefo_guard(need, pack, inv_pos, s_cap_tuned, True)
            else:
                raise ValueError(policy)

            if q > 0 and inv_pos + q > s_cap:
                overshoot_cnt += 1
            if q > 0:
                order_cnt += 1
                delay = lead
                if max_delay > 0 and env.rng.random() < p_late:
                    delay += env.rng.randint(1, max_delay)
                arr_d = env.t + max(1, delay)
                env.pipeline[arr_d] = env.pipeline.get(arr_d, 0.0) + float(q)

            cycle_days = min(review, max(1, len(dem) - env.t))
            for _ in range(cycle_days):
                if env.t >= len(dem):
                    break
                arrived = float(env.pipeline.pop(env.t, 0.0))
                if arrived > 0.0:
                    env.buckets[-1] += arrived
                d_val = max(0.0, float(dem[env.t]))
                rem = d_val
                sold = 0.0
                for ai in range(env.shelf):
                    take = min(rem, float(env.buckets[ai]))
                    env.buckets[ai] -= take
                    sold += take
                    rem -= take
                    if rem <= 1e-9:
                        break
                lost = max(0.0, d_val - sold)
                expired = float(env.buckets[0])
                nb = np.zeros_like(env.buckets)
                nb[:-1] = env.buckets[1:]
                env.buckets = nb
                on_h = float(np.sum(env.buckets))
                prof = sold * (env.p - env.c) - on_h * env.hold_daily - expired * (env.c + env.disp) - lost * env.g
                env.total_requested += d_val
                env.total_sold += sold
                env.total_lost += lost
                env.total_expired += expired
                env.total_profit += prof
                env.t += 1
            done = env.t >= len(dem)

    fill_rate = (env.total_sold / env.total_requested * 100.0) if env.total_requested > 0 else 100.0
    waste_rate = (env.total_expired / max(1.0, env.total_requested) * 100.0)
    stockout_rate = (env.total_lost / max(1.0, env.total_requested) * 100.0)
    return {
        'profit_vnd': env.total_profit,
        'fill_rate_pct': fill_rate,
        'waste_rate_pct': waste_rate,
        'stockout_rate_pct': stockout_rate,
        'expired_units': env.total_expired,
        'overshoot_orders': overshoot_cnt,
        'orders_placed': order_cnt,
    }


def _summarize_paired(res_by_pol: dict[str, list[dict]], ref_key: str = 'heuristic_ss_fefo') -> dict:
    out = {}
    ref_profs = np.array([r['profit_vnd'] for r in res_by_pol[ref_key]], dtype=float)
    pvals = {}
    for pol, rows in res_by_pol.items():
        profs = np.array([r['profit_vnd'] for r in rows], dtype=float)
        fills = np.array([r['fill_rate_pct'] for r in rows], dtype=float)
        wastes = np.array([r['waste_rate_pct'] for r in rows], dtype=float)
        outs = np.array([r['stockout_rate_pct'] for r in rows], dtype=float)
        entry = {
            'mean_profit_vnd': round(float(np.mean(profs)), 1),
            'profit_95ci_vnd': _bootstrap_ci(profs),
            'cvar_10_vnd': round(_cvar(profs, 0.10), 1),
            'cvar_3_vnd': round(_cvar(profs, 0.03), 1),
            'fill_rate_pct': round(float(np.mean(fills)), 2),
            'waste_rate_pct': round(float(np.mean(wastes)), 2),
            'stockout_rate_pct': round(float(np.mean(outs)), 2),
        }
        if pol != ref_key:
            d = profs - ref_profs
            _, pv = wilcoxon(d) if np.any(d != 0) else (0.0, 1.0)
            pvals[pol] = float(pv)
            entry['delta_profit_vs_heuristic_vnd'] = round(float(np.mean(d)), 1)
            entry['delta_profit_95ci_vnd'] = _bootstrap_ci(d)
            entry['cohens_dz_vs_heuristic'] = _cohens_dz(d)
        out[pol] = entry
    holm = _holm_adjust(pvals)
    for pol, hp in holm.items():
        out[pol]['wilcoxon_p_vs_heuristic'] = round(pvals[pol], 6)
        out[pol]['holm_p_vs_heuristic'] = hp
    return out


def run_part_a_1000_paired(
    ppo_agents: list[tuple[int, PPOFEFOAgent]],
    ddqn_agents: list[tuple[int, DoubleDQNFEFOAgent]],
    tuned_params: dict[tuple[bool, bool], tuple[float, float]],
    best_const_idx: int,
):
    print('=== Part A: 1,000-Scenario Multi-Margin & 3-Shelf-Life Paired Benchmark (5 Training Seeds) ===', flush=True)
    base_policies = ('static_21d', 'heuristic_ss_fefo', 'tuned_base_stock_fefo', 'best_const_mult')
    margins_eval = (0.15, 0.2857, 0.40)
    shelfs_eval = (5, 7, 14)
    unit_cost = 18000.0

    by_pol_base = {p: [] for p in base_policies}
    by_shelf_base = {sh: {p: [] for p in base_policies} for sh in shelfs_eval}
    by_margin_base = {m: {p: [] for p in base_policies} for m in margins_eval}

    scenarios = []
    for idx in range(1000):
        seed = 1000 + idx
        shelf = shelfs_eval[idx % 3]
        lead = 1 if shelf <= 7 else 2
        margin = margins_eval[(idx // 3) % 3]
        unit_price = round(unit_cost / (1.0 - margin), -2)
        aging_f = 0.25 if (idx % 3 == 0) else 0.0
        dem, fc, wid = _synth_demand_trace(60, seed=seed, regime='mixed')
        scenarios.append((idx, seed, shelf, lead, margin, unit_price, aging_f, dem, fc, wid))
        for pol in base_policies:
            res = _run_episode_policy(
                pol, dem, fc, wid,
                shelf=shelf, lead=lead, review=2, pack=6, p_late=0.12, max_delay=2,
                unit_cost=unit_cost, unit_price=unit_price, goodwill_mult=0.5,
                init_aging_frac=aging_f, seed=seed, tuned_params=tuned_params,
                const_action_idx=best_const_idx,
            )
            by_pol_base[pol].append(res)
            by_shelf_base[shelf][pol].append(res)
            by_margin_base[margin][pol].append(res)

    def _agg_seed_stats(per_seed_summaries: list[dict], pol_key: str) -> dict:
        keys = ('mean_profit_vnd', 'cvar_10_vnd', 'cvar_3_vnd', 'fill_rate_pct', 'waste_rate_pct', 'cohens_dz_vs_heuristic')
        out = {}
        for k in keys:
            arr = np.array([d[pol_key][k] for d in per_seed_summaries], dtype=float)
            out[k] = {
                'mean': round(float(np.mean(arr)), 4 if 'dz' in k else 2),
                'sd': round(float(np.std(arr, ddof=1)), 4 if 'dz' in k else 2),
                'min': round(float(np.min(arr)), 4 if 'dz' in k else 2),
                'max': round(float(np.max(arr)), 4 if 'dz' in k else 2),
            }
        return out

    ppo_seed_pooled, ppo_seed_5d, ppo_seed_7d, ppo_seed_14d = [], [], [], []
    ppo_seed_rows_all, ddqn_seed_rows_all = [], []
    ppo_seed_by_shelf = {sh: [] for sh in shelfs_eval}
    ddqn_seed_by_shelf = {sh: [] for sh in shelfs_eval}
    ppo_seed_rows_margin = {m: [] for m in margins_eval}
    ddqn_seed_rows_margin = {m: [] for m in margins_eval}
    per_seed_shelf_acts = [{sh: Counter() for sh in shelfs_eval} for _ in ppo_agents]
    per_seed_margin_acts = [{m: Counter() for m in margins_eval} for _ in ppo_agents]
    per_seed_total_acts = [Counter() for _ in ppo_agents]

    for s_idx, (sd, ppo_ag) in enumerate(ppo_agents):
        _, ddqn_ag = ddqn_agents[s_idx]
        pr_all, dr_all = [], []
        ps_map = {sh: [] for sh in shelfs_eval}
        ds_map = {sh: [] for sh in shelfs_eval}
        pm_map = {m: [] for m in margins_eval}
        dm_map = {m: [] for m in margins_eval}
        for idx, seed, shelf, lead, margin, unit_price, aging_f, dem, fc, wid in scenarios:
            ep_cnt = Counter()
            rp = _run_episode_policy(
                'ppo', dem, fc, wid, shelf=shelf, lead=lead, review=2, pack=6,
                p_late=0.12, max_delay=2, unit_cost=unit_cost, unit_price=unit_price,
                goodwill_mult=0.5, init_aging_frac=aging_f, seed=seed,
                ppo_agent=ppo_ag, action_counter=ep_cnt,
            )
            per_seed_shelf_acts[s_idx][shelf].update(ep_cnt)
            per_seed_margin_acts[s_idx][margin].update(ep_cnt)
            per_seed_total_acts[s_idx].update(ep_cnt)
            rd = _run_episode_policy(
                'ddqn', dem, fc, wid, shelf=shelf, lead=lead, review=2, pack=6,
                p_late=0.12, max_delay=2, unit_cost=unit_cost, unit_price=unit_price,
                goodwill_mult=0.5, init_aging_frac=aging_f, seed=seed, ddqn_agent=ddqn_ag,
            )
            pr_all.append(rp); dr_all.append(rd)
            ps_map[shelf].append(rp); ds_map[shelf].append(rd)
            pm_map[margin].append(rp); dm_map[margin].append(rd)
        ppo_seed_rows_all.append(pr_all); ddqn_seed_rows_all.append(dr_all)
        for sh in shelfs_eval:
            ppo_seed_by_shelf[sh].append(ps_map[sh])
            ddqn_seed_by_shelf[sh].append(ds_map[sh])
        for m in margins_eval:
            ppo_seed_rows_margin[m].append(pm_map[m])
            ddqn_seed_rows_margin[m].append(dm_map[m])
        ppo_seed_pooled.append(_summarize_paired({**by_pol_base, 'ppo': pr_all, 'ddqn': dr_all}))
        ppo_seed_5d.append(_summarize_paired({**by_shelf_base[5], 'ppo': ps_map[5], 'ddqn': ds_map[5]}))
        ppo_seed_7d.append(_summarize_paired({**by_shelf_base[7], 'ppo': ps_map[7], 'ddqn': ds_map[7]}))
        ppo_seed_14d.append(_summarize_paired({**by_shelf_base[14], 'ppo': ps_map[14], 'ddqn': ds_map[14]}))

    ppo_means = [float(np.mean([r['profit_vnd'] for r in rows])) for rows in ppo_seed_rows_all]
    ddqn_means = [float(np.mean([r['profit_vnd'] for r in rows])) for rows in ddqn_seed_rows_all]
    med_idx = int(np.argsort(ppo_means)[len(ppo_means) // 2])
    med_ddqn_idx = int(np.argsort(ddqn_means)[len(ddqn_means) // 2])
    med_seed, med_ppo = ppo_agents[med_idx]
    med_ddqn_seed, med_ddqn = ddqn_agents[med_ddqn_idx]
    saved_path = med_ppo.save(ROOT / 'artifacts' / 'ml' / 'ppo_fefo_policy.pt')
    print(f'  Selected median PPO seed={med_seed} (5-seed profits={[round(x/1e6,3) for x in ppo_means]}M) | DDQN median seed={med_ddqn_seed} ({[round(x/1e6,3) for x in ddqn_means]}M) -> saved {saved_path}', flush=True)

    pooled_med = _summarize_paired({**by_pol_base, 'ppo': ppo_seed_rows_all[med_idx], 'ddqn': ddqn_seed_rows_all[med_ddqn_idx]})
    s5_med = _summarize_paired({**by_shelf_base[5], 'ppo': ppo_seed_by_shelf[5][med_idx], 'ddqn': ddqn_seed_by_shelf[5][med_ddqn_idx]})
    s7_med = _summarize_paired({**by_shelf_base[7], 'ppo': ppo_seed_by_shelf[7][med_idx], 'ddqn': ddqn_seed_by_shelf[7][med_ddqn_idx]})
    s14_med = _summarize_paired({**by_shelf_base[14], 'ppo': ppo_seed_by_shelf[14][med_idx], 'ddqn': ddqn_seed_by_shelf[14][med_ddqn_idx]})
    by_margin_med = {
        f'margin_{int(round(m * 100))}pct': _summarize_paired({**by_margin_base[m], 'ppo': ppo_seed_rows_margin[m][med_idx], 'ddqn': ddqn_seed_rows_margin[m][med_ddqn_idx]})
        for m in margins_eval
    }

    # Direct paired comparison: PPO vs best_const_mult (median seed & 5-seed mean delta)
    ppo_vs_const_diffs = []
    ppo_vs_const_pvals = []
    const_profs = np.array([r['profit_vnd'] for r in by_pol_base['best_const_mult']], dtype=float)
    for rows in ppo_seed_rows_all:
        p_arr = np.array([r['profit_vnd'] for r in rows], dtype=float)
        diff = p_arr - const_profs
        _, pv = wilcoxon(diff) if np.any(diff != 0) else (0.0, 1.0)
        ppo_vs_const_diffs.append(diff)
        ppo_vs_const_pvals.append(float(pv))
    med_diff_const = ppo_vs_const_diffs[med_idx]
    ppo_vs_best_const = {
        'const_multiplier': float(ACTION_MULTS[best_const_idx]),
        'median_seed_delta_vnd': round(float(np.mean(med_diff_const)), 1),
        'median_seed_delta_95ci_vnd': _bootstrap_ci(med_diff_const),
        'median_seed_cohens_dz': _cohens_dz(med_diff_const),
        'median_seed_wilcoxon_p': round(float(ppo_vs_const_pvals[med_idx]), 6),
        'five_seed_delta_mean_vnd': round(float(np.mean([np.mean(d) for d in ppo_vs_const_diffs])), 1),
        'five_seed_delta_sd_vnd': round(float(np.std([np.mean(d) for d in ppo_vs_const_diffs], ddof=1)), 1),
        'five_seed_all_beats_const': all(float(np.mean(d)) > 0.0 and pv < 0.05 for d, pv in zip(ppo_vs_const_diffs, ppo_vs_const_pvals)),
    }

    def _fmt_act_dist(cnt: Counter) -> dict:
        tot = max(1, sum(cnt.values()))
        return {
            'total_steps': int(sum(cnt.values())),
            'counts': {f'{ACTION_MULTS[i]:.2f}x': int(cnt.get(i, 0)) for i in range(ACTION_DIM) if cnt.get(i, 0) > 0},
            'pct': {f'{ACTION_MULTS[i]:.2f}x': round(100.0 * cnt.get(i, 0) / tot, 2) for i in range(ACTION_DIM) if cnt.get(i, 0) > 0},
        }

    med_acts_by_state = {
        'pooled': _fmt_act_dist(per_seed_total_acts[med_idx]),
        'by_shelf': {f'shelf_{sh}d': _fmt_act_dist(per_seed_shelf_acts[med_idx][sh]) for sh in shelfs_eval},
        'by_margin': {f'margin_{int(round(m * 100))}pct': _fmt_act_dist(per_seed_margin_acts[med_idx][m]) for m in margins_eval},
    }
    action_dist = {f'{ACTION_MULTS[i]:.2f}x': int(per_seed_total_acts[med_idx].get(i, 0)) for i in range(ACTION_DIM)}

    return med_idx, med_ddqn_idx, med_seed, med_ddqn_seed, med_ppo, med_ddqn, {
        'n_scenarios': 1000,
        'n_training_seeds': len(ppo_agents),
        'median_ppo_seed': med_seed,
        'median_ddqn_seed': med_ddqn_seed,
        'ppo_seed_profits_vnd': [round(x, 1) for x in ppo_means],
        'ddqn_seed_profits_vnd': [round(x, 1) for x in ddqn_means],
        'ppo_action_distribution_median_seed': action_dist,
        'ppo_action_by_state_median_seed': med_acts_by_state,
        'ppo_vs_best_const_mult': ppo_vs_best_const,
        'pooled_1000_median_seed': pooled_med,
        'shelf_5d_334_median_seed': s5_med,
        'shelf_7d_333_median_seed': s7_med,
        'shelf_14d_333_median_seed': s14_med,
        'by_gross_margin_median_seed': by_margin_med,
        'multiseed_5_summary': {
            'pooled_1000': {'ppo': _agg_seed_stats(ppo_seed_pooled, 'ppo'), 'ddqn': _agg_seed_stats(ppo_seed_pooled, 'ddqn')},
            'shelf_5d_334': {'ppo': _agg_seed_stats(ppo_seed_5d, 'ppo'), 'ddqn': _agg_seed_stats(ppo_seed_5d, 'ddqn')},
            'shelf_7d_333': {'ppo': _agg_seed_stats(ppo_seed_7d, 'ppo'), 'ddqn': _agg_seed_stats(ppo_seed_7d, 'ddqn')},
            'shelf_14d_333': {'ppo': _agg_seed_stats(ppo_seed_14d, 'ppo'), 'ddqn': _agg_seed_stats(ppo_seed_14d, 'ddqn')},
        },
    }


def run_part_b_real_freshretailnet(
    ppo_agents: list[tuple[int, PPOFEFOAgent]],
    ddqn_agents: list[tuple[int, DoubleDQNFEFOAgent]],
    med_idx: int,
    med_ddqn_idx: int,
    tuned_params: dict[tuple[bool, bool], tuple[float, float]],
    best_const_idx: int,
):
    print('=== Part B: Real FreshRetailNet Perishable Replay (50 Series, Days 63..97, 5-Seed + 5-Seed Pinball->PPO) ===', flush=True)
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
    from datetime import date as dt_date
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

    # Causal weekly GlobalLightGBMQuantile forecasts (Days 63..97) for Pinball -> PPO end-to-end verification
    origins = [62, 69, 76, 83, 90]
    pin_fc = {k: np.zeros(35, dtype=float) for k in top50}
    pin_wid = {k: np.zeros(35, dtype=float) for k in top50}
    for wi, origin in enumerate(origins):
        tr_dates = all_dates_obj[:origin]
        raw_list = [{'values': series[k][:origin], 'dates': tr_dates} for k in top50]
        lgb_q = GlobalLightGBMQuantile(n_estimators=120, lr=0.05, use_recovered=False, seed=42).fit(raw_list, horizon=7)
        swd = all_dates_obj[origin].weekday()
        for k in top50:
            pt, lo, hi = lgb_q.predict(series[k][:origin], horizon=7, start_weekday=swd)
            pin_fc[k][wi * 7:(wi + 1) * 7] = np.maximum(1.0, pt * 10.0)
            pin_wid[k][wi * 7:(wi + 1) * 7] = np.maximum(1.0, (hi - lo) * 10.0)

    base_policies = ('static_21d', 'heuristic_ss_fefo', 'tuned_base_stock_fefo', 'best_const_mult')
    out_real = {}
    pinball_vs_ma28 = {}
    def _ms(arr_dicts, k):
        vals = np.array([d[k] for d in arr_dicts], dtype=float)
        return {'mean': round(float(np.mean(vals)), 4 if 'dz' in k else 2), 'sd': round(float(np.std(vals, ddof=1)), 4 if 'dz' in k else 2)}

    for shelf in (7, 14):
        lead = 1 if shelf == 7 else 2
        res_base = {p: [] for p in base_policies}
        for i, k in enumerate(top50):
            raw = series[k] * 10.0
            dem_eval = raw[62:]
            fc_eval = np.array([max(1.0, float(np.mean(raw[max(0, 62 + t - 28):62 + t]))) for t in range(len(dem_eval))])
            wid_eval = np.array([max(1.0, 2.5 * float(np.std(raw[max(0, 62 + t - 28):62 + t]))) for t in range(len(dem_eval))])
            for pol in base_policies:
                res_base[pol].append(_run_episode_policy(
                    pol, dem_eval, fc_eval, wid_eval,
                    shelf=shelf, lead=lead, review=2, pack=6, p_late=0.12, max_delay=2,
                    unit_cost=18000.0, unit_price=25200.0, goodwill_mult=0.5,
                    init_aging_frac=0.0, seed=3000 + i, tuned_params=tuned_params,
                    const_action_idx=best_const_idx,
                ))

        # 5 seeds PPO and DDQN on 50 real series
        ppo_5_sum, ddqn_5_sum = [], []
        ppo_rows_seeds, ddqn_rows_seeds = [], []
        for s_idx, (_, ppo_ag) in enumerate(ppo_agents):
            _, ddqn_ag = ddqn_agents[s_idx]
            p_rows, d_rows = [], []
            for i, k in enumerate(top50):
                raw = series[k] * 10.0
                dem_eval = raw[62:]
                fc_eval = np.array([max(1.0, float(np.mean(raw[max(0, 62 + t - 28):62 + t]))) for t in range(len(dem_eval))])
                wid_eval = np.array([max(1.0, 2.5 * float(np.std(raw[max(0, 62 + t - 28):62 + t]))) for t in range(len(dem_eval))])
                p_rows.append(_run_episode_policy(
                    'ppo', dem_eval, fc_eval, wid_eval, shelf=shelf, lead=lead, review=2, pack=6,
                    p_late=0.12, max_delay=2, unit_cost=18000.0, unit_price=25200.0,
                    goodwill_mult=0.5, init_aging_frac=0.0, seed=3000 + i, ppo_agent=ppo_ag,
                ))
                d_rows.append(_run_episode_policy(
                    'ddqn', dem_eval, fc_eval, wid_eval, shelf=shelf, lead=lead, review=2, pack=6,
                    p_late=0.12, max_delay=2, unit_cost=18000.0, unit_price=25200.0,
                    goodwill_mult=0.5, init_aging_frac=0.0, seed=3000 + i, ddqn_agent=ddqn_ag,
                ))
            ppo_rows_seeds.append(p_rows); ddqn_rows_seeds.append(d_rows)
            sm = _summarize_paired({**res_base, 'ppo': p_rows, 'ddqn': d_rows})
            ppo_5_sum.append(sm['ppo']); ddqn_5_sum.append(sm['ddqn'])

        # End-to-end Pinball Forecast -> ALL 5 PPO seeds vs tuned_bs_pinball & best_const_mult_pinball
        tuned_pin_rows, const_pin_rows = [], []
        for i, k in enumerate(top50):
            dem_eval = series[k][62:] * 10.0
            tuned_pin_rows.append(_run_episode_policy(
                'tuned_base_stock_fefo', dem_eval, pin_fc[k], pin_wid[k], shelf=shelf, lead=lead, review=2, pack=6,
                p_late=0.12, max_delay=2, unit_cost=18000.0, unit_price=25200.0,
                goodwill_mult=0.5, init_aging_frac=0.0, seed=3000 + i, tuned_params=tuned_params,
            ))
            const_pin_rows.append(_run_episode_policy(
                'best_const_mult', dem_eval, pin_fc[k], pin_wid[k], shelf=shelf, lead=lead, review=2, pack=6,
                p_late=0.12, max_delay=2, unit_cost=18000.0, unit_price=25200.0,
                goodwill_mult=0.5, init_aging_frac=0.0, seed=3000 + i, const_action_idx=best_const_idx,
            ))
        ppo_pin_5_sum, ppo_pin_rows_seeds = [], []
        for _, ppo_ag in ppo_agents:
            pr_pin = []
            for i, k in enumerate(top50):
                dem_eval = series[k][62:] * 10.0
                pr_pin.append(_run_episode_policy(
                    'ppo', dem_eval, pin_fc[k], pin_wid[k], shelf=shelf, lead=lead, review=2, pack=6,
                    p_late=0.12, max_delay=2, unit_cost=18000.0, unit_price=25200.0,
                    goodwill_mult=0.5, init_aging_frac=0.0, seed=3000 + i, ppo_agent=ppo_ag,
                ))
            ppo_pin_rows_seeds.append(pr_pin)
            sm_pin = _summarize_paired({
                'heuristic_ss_fefo': res_base['heuristic_ss_fefo'],
                'best_const_mult_pinball': const_pin_rows,
                'tuned_bs_pinball': tuned_pin_rows,
                'ppo_pinball': pr_pin,
            })
            ppo_pin_5_sum.append(sm_pin['ppo_pinball'])

        pin_entry = _summarize_paired({
            'heuristic_ss_fefo': res_base['heuristic_ss_fefo'],
            'best_const_mult_pinball': const_pin_rows,
            'tuned_bs_pinball': tuned_pin_rows,
            'ppo_ma28d': ppo_rows_seeds[med_idx],
            'ppo_pinball': ppo_pin_rows_seeds[med_idx],
        })
        pin_entry['ppo_pinball_5seed_summary'] = {
            m: _ms(ppo_pin_5_sum, m) for m in ('mean_profit_vnd', 'cvar_10_vnd', 'fill_rate_pct', 'waste_rate_pct', 'cohens_dz_vs_heuristic')
        }
        pinball_vs_ma28[f'shelf_{shelf}d'] = pin_entry

        med_table = _summarize_paired({**res_base, 'ppo': ppo_rows_seeds[med_idx], 'ddqn': ddqn_rows_seeds[med_ddqn_idx]})
        med_table['multiseed_5_summary'] = {
            pol: {m: _ms(lst, m) for m in ('mean_profit_vnd', 'cvar_10_vnd', 'fill_rate_pct', 'waste_rate_pct', 'cohens_dz_vs_heuristic')}
            for pol, lst in (('ppo', ppo_5_sum), ('ddqn', ddqn_5_sum))
        }
        out_real[f'shelf_{shelf}d'] = med_table
    out_real['end_to_end_pinball_ppo'] = pinball_vs_ma28
    return out_real


def run_part_cd_regimes_and_sensitivity(
    ppo: PPOFEFOAgent,
    ddqn: DoubleDQNFEFOAgent,
    tuned_params: dict[tuple[bool, bool], tuple[float, float]],
    best_const_idx: int,
):
    print('=== Part C & D: Multi-Regime Stress, Pack Guard & Goodwill Sensitivity ===', flush=True)
    policies = ('static_21d', 'heuristic_ss_fefo', 'tuned_base_stock_fefo', 'best_const_mult', 'ddqn', 'ppo')
    regimes = {}
    for rname, dem_kind, plate, max_del in [
        ('baseline', 'stable', 0.12, 2),
        ('demand_surge_40pct', 'surge', 0.12, 2),
        ('supply_delay_35pct', 'stable', 0.35, 4),
    ]:
        rmap = {p: [] for p in policies}
        for i in range(150):
            seed = 2000 + i
            dem, fc, wid = _synth_demand_trace(56, seed=seed, regime=dem_kind)
            for pol in policies:
                rmap[pol].append(_run_episode_policy(
                    pol, dem, fc, wid, shelf=7, lead=1, review=2, pack=6,
                    p_late=plate, max_delay=max_del, unit_cost=18000.0, unit_price=25200.0,
                    goodwill_mult=0.5, init_aging_frac=0.0, seed=seed,
                    ppo_agent=ppo, ddqn_agent=ddqn, tuned_params=tuned_params,
                    const_action_idx=best_const_idx,
                ))
        regimes[rname] = _summarize_paired(rmap)

    pack_audit = {}
    for pack in (6, 12, 24, 48):
        pmap = {p: [] for p in ('heuristic_ceil', 'heuristic_ss_fefo', 'ppo')}
        for i in range(100):
            seed = 4000 + i
            dem, fc, wid = _synth_demand_trace(56, seed=seed, regime='stable')
            pmap['heuristic_ceil'].append(_run_episode_policy(
                'heuristic_ss_fefo', dem, fc, wid, shelf=14, lead=2, review=2, pack=pack,
                p_late=0.12, max_delay=2, unit_cost=18000.0, unit_price=25200.0,
                goodwill_mult=0.5, init_aging_frac=0.0, seed=seed, pack_mode='ceil',
            ))
            pmap['heuristic_ss_fefo'].append(_run_episode_policy(
                'heuristic_ss_fefo', dem, fc, wid, shelf=14, lead=2, review=2, pack=pack,
                p_late=0.12, max_delay=2, unit_cost=18000.0, unit_price=25200.0,
                goodwill_mult=0.5, init_aging_frac=0.0, seed=seed, pack_mode='auto',
            ))
            pmap['ppo'].append(_run_episode_policy(
                'ppo', dem, fc, wid, shelf=14, lead=2, review=2, pack=pack,
                p_late=0.12, max_delay=2, unit_cost=18000.0, unit_price=25200.0,
                goodwill_mult=0.5, init_aging_frac=0.0, seed=seed, ppo_agent=ppo,
            ))
        pack_audit[f'pack_{pack}'] = _summarize_paired(pmap, ref_key='heuristic_ss_fefo')

    gw_sens = {}
    for gw in (0.0, 0.25, 0.50, 1.0):
        gmap = {p: [] for p in ('static_21d', 'heuristic_ss_fefo', 'ppo')}
        for i in range(150):
            seed = 5000 + i
            dem, fc, wid = _synth_demand_trace(56, seed=seed, regime='mixed')
            for pol in ('static_21d', 'heuristic_ss_fefo', 'ppo'):
                gmap[pol].append(_run_episode_policy(
                    pol, dem, fc, wid, shelf=7, lead=1, review=2, pack=6,
                    p_late=0.12, max_delay=2, unit_cost=18000.0, unit_price=25200.0,
                    goodwill_mult=gw, init_aging_frac=0.0, seed=seed, ppo_agent=ppo,
                ))
        gw_sens[f'goodwill_{gw:.2f}'] = _summarize_paired(gmap)

    return {'regimes': regimes, 'pack_size_audit': pack_audit, 'goodwill_sensitivity': gw_sens}


def main():
    t0 = time.perf_counter()
    seeds = (42, 43, 44, 45, 46)
    episodes, ppo_agents, ddqn_agents, curves, ppo_times, ddqn_times = train_rl_agents(seeds)
    tuned_params = fit_tuned_base_stock_params(episodes)
    best_const_idx, best_const_mult, const_train_profits = fit_best_constant_multiplier(episodes)
    med_idx, med_ddqn_idx, med_seed, med_ddqn_seed, med_ppo, med_ddqn, part_a = run_part_a_1000_paired(ppo_agents, ddqn_agents, tuned_params, best_const_idx)
    part_b = run_part_b_real_freshretailnet(ppo_agents, ddqn_agents, med_idx, med_ddqn_idx, tuned_params, best_const_idx)
    part_cd = run_part_cd_regimes_and_sensitivity(med_ppo, med_ddqn, tuned_params, best_const_idx)

    med_curve = curves[med_idx]
    tuned_serialized = {
        f"shelf_{'le7' if k[0] else 'gt7'}_margin_{'lt25' if k[1] else 'ge25'}": {'z_val': v[0], 'cap_ratio': v[1]}
        for k, v in tuned_params.items()
    }
    doc = {
        'benchmark': 'Deep_RL_PPO_DoubleDQN_Perishable_FEFO_Inventory_5Seed_Fair',
        'policy_artifact': 'artifacts/ml/ppo_fefo_policy.pt',
        'waste_rate_definition': 'expired_units / total_requested_demand * 100%',
        'runtime_seconds': round(time.perf_counter() - t0, 2),
        'training_summary': {
            'seeds': list(seeds),
            'median_ppo_seed': med_seed,
            'median_ddqn_seed': med_ddqn_seed,
            'ppo_architecture': 'Decoupled Actor-Critic (2x64 Tanh + orthogonal init, separate Adam & grad clipping)',
            'ppo_schedule': 'n_epochs=25, ppo_iters=4 (2,000 mini-batch updates)',
            'ddqn_schedule': 'n_epochs=25, updates_per_epoch=80 (2,000 mini-batch updates)',
            'ppo_updates_per_seed': 2000,
            'ddqn_updates_per_seed': 2000,
            'tuned_base_stock_params': tuned_serialized,
            'best_constant_multiplier': {
                'selected_idx': best_const_idx,
                'selected_mult': best_const_mult,
                'train_mean_profits_vnd': const_train_profits,
            },
            'ppo_train_seconds_per_seed': ppo_times,
            'ddqn_train_seconds_per_seed': ddqn_times,
            'ppo_train_seconds_mean': round(float(np.mean(ppo_times)), 2),
            'ddqn_train_seconds_mean': round(float(np.mean(ddqn_times)), 2),
            'n_training_episodes': 180,
            'ppo_reward_curve_median_seed': [
                round(med_curve[0], 4),
                round(med_curve[len(med_curve) // 2], 4),
                round(med_curve[-1], 4),
            ],
            'action_multipliers': list(ACTION_MULTS),
        },
        'part_a_1000_paired_scenarios': part_a,
        'part_b_freshretailnet_50_real_series': part_b,
        'part_c_d_regimes_pack_and_sensitivity': part_cd,
    }
    out_path = ROOT / 'docs' / 'EXPERIMENT-RL-INVENTORY-FEFO.json'
    out_path.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding='utf-8')
    print(f'Saved {out_path} in {doc["runtime_seconds"]}s', flush=True)


if __name__ == '__main__':
    main()
