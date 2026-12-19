"""Deep Reinforcement Learning (PPO & Double-DQN) for Perishable FEFO Inventory Control.

Replaces classical analytical Newsvendor heuristics with a Perishable Inventory MDP
using age-bucketed FEFO stock queues, random delivery delays, discrete pack alignment,
and reward-shaping (De Moor et al., EJOR 2022; Schulman et al., PPO 2017; Van Hasselt et al., DDQN 2016).
"""
from __future__ import annotations

from collections import deque
from math import ceil
from pathlib import Path
import random

import numpy as np
import torch
import torch.nn as nn

if torch.get_num_threads() > 8:
    torch.set_num_threads(8)

# Discrete order-up-to target multipliers relative to lead+review cycle cover
ACTION_MULTS = (0.0, 0.50, 0.80, 1.00, 1.20, 1.45, 1.75, 2.20)
STATE_DIM = 10
ACTION_DIM = len(ACTION_MULTS)
DEFAULT_POLICY_PATH = Path(__file__).resolve().parents[2] / 'artifacts' / 'ml' / 'ppo_fefo_policy.pt'


def _pack_round_with_fefo_guard(
    raw_need: float,
    pack_size: int,
    inv_pos: int,
    s_cap: int | None,
    perishable: bool,
) -> int:
    """Align raw replenishment need to pack multiples with large-pack FEFO overshoot guard."""
    if raw_need <= 0.0:
        return 0
    pack = max(1, int(pack_size))
    q_ceil = int(ceil(raw_need / pack) * pack)
    if s_cap is None or not perishable or pack <= 12:
        return q_ceil
    if inv_pos + q_ceil > s_cap:
        cap_room = max(0.0, float(s_cap) - float(inv_pos))
        q_floor = int(math_floor_pack(min(raw_need, cap_room), pack))
        return max(0, q_floor)
    return q_ceil


def math_floor_pack(raw_need: float, pack: int) -> int:
    return int(raw_need // pack) * pack


def build_rl_state(
    *,
    usable_avail: float,
    incoming: float,
    expiring_soon: float,
    pred_daily_mean: float,
    pred_interval_width: float,
    pred_trend: float,
    shelf_life_days: float | None,
    lead_days: float,
    pack_size: int,
    unit_price: float | None,
    unit_cost: float | None,
) -> np.ndarray:
    """Normalize perishable SKU inventory & forecast features into fixed 10-D RL state."""
    rate = max(0.05, float(pred_daily_mean))
    inv_pos = max(0.0, float(usable_avail) + float(incoming))
    shelf = float(shelf_life_days) if (shelf_life_days and shelf_life_days > 0) else 60.0
    margin = (
        max(0.0, (float(unit_price) - float(unit_cost)) / max(1.0, float(unit_price)))
        if (unit_price and unit_cost and unit_price > 0)
        else 0.285
    )
    vec = np.asarray(
        [
            min(5.0, inv_pos / (rate * max(1.0, lead_days + 2.0))),
            min(5.0, float(incoming) / (rate * max(1.0, lead_days + 1.0))),
            min(2.0, float(expiring_soon) / max(1.0, inv_pos + 1.0)),
            min(5.0, rate / 10.0),
            min(5.0, max(0.0, float(pred_interval_width)) / (rate * 2.0)),
            max(-2.0, min(2.0, float(pred_trend) / rate)),
            min(3.0, shelf / 14.0),
            min(3.0, float(lead_days) / 7.0),
            min(3.0, float(pack_size) / max(1.0, rate * 2.0)),
            margin,
        ],
        dtype=np.float32,
    )
    return vec


class PerishableFEFOEnv:
    """Gym-style discrete-action Perishable Inventory FEFO Markov Decision Process."""

    def __init__(
        self,
        *,
        shelf_life_days: int = 7,
        lead_days: int = 1,
        review_days: int = 2,
        p_late: float = 0.12,
        max_delay: int = 2,
        pack_size: int = 6,
        unit_cost: float = 18000.0,
        unit_price: float = 25200.0,
        goodwill_mult: float = 0.5,
        holding_rate_annual: float = 0.20,
        disposal_mult: float = 1.0,
        fefo_cap_ratio: float = 0.65,
        seed: int = 42,
    ) -> None:
        self.shelf = max(2, int(shelf_life_days))
        self.lead = max(0, int(lead_days))
        self.review_days = max(1, int(review_days))
        self.p_late = float(p_late)
        self.max_delay = max(0, int(max_delay))
        self.pack = max(1, int(pack_size))
        self.c = float(unit_cost)
        self.p = float(unit_price)
        self.g = float(goodwill_mult) * self.c
        self.hold_daily = self.c * float(holding_rate_annual) / 365.0
        self.disp = float(disposal_mult) * self.c
        self.fefo_cap_ratio = float(fefo_cap_ratio)
        self.rng = random.Random(seed)
        self.reset()

    def reset(
        self,
        *,
        demand_trace: np.ndarray | None = None,
        forecast_daily: np.ndarray | None = None,
        forecast_width: np.ndarray | None = None,
        init_rate: float = 4.0,
        init_aging_frac: float = 0.0,
    ) -> np.ndarray:
        self.t = 0
        self.demand_trace = demand_trace if demand_trace is not None else np.full(35, init_rate, dtype=float)
        self.fc_daily = forecast_daily if forecast_daily is not None else self.demand_trace.copy()
        self.fc_width = forecast_width if forecast_width is not None else np.maximum(1.0, 0.35 * self.fc_daily)
        # Age buckets: index 0 expires today (1d left), index shelf-1 is freshest
        self.buckets = np.zeros(self.shelf, dtype=float)
        init_qty = round(init_rate * min(self.shelf - 1, self.lead + self.review_days))
        aged_qty = int(round(init_qty * max(0.0, min(0.9, float(init_aging_frac)))))
        fresh_qty = max(0, init_qty - aged_qty)
        if aged_qty > 0:
            self.buckets[0] = float(aged_qty // 2)
            self.buckets[min(1, self.shelf - 1)] += float(aged_qty - aged_qty // 2)
        self.buckets[min(self.shelf - 1, max(1, self.shelf // 2))] += float(fresh_qty)
        self.pipeline: dict[int, float] = {}
        self.total_requested = 0.0
        self.total_sold = 0.0
        self.total_lost = 0.0
        self.total_expired = 0.0
        self.total_profit = 0.0
        return self._state()

    def _inv_pos(self) -> float:
        return float(np.sum(self.buckets)) + float(sum(self.pipeline.values()))

    def _base_need(self) -> tuple[float, int]:
        idx = min(self.t, len(self.fc_daily) - 1)
        rate = max(0.1, float(self.fc_daily[idx]))
        eff_lead = self.lead + self.p_late * (0.5 * self.max_delay + 0.5)
        h_max = max(1.0, float(self.shelf) * float(self.fefo_cap_ratio))
        s_cap = int(ceil(rate * h_max))
        base_cover = rate * (eff_lead + float(self.review_days))
        return float(base_cover), s_cap

    def _state(self) -> np.ndarray:
        idx = min(self.t, len(self.fc_daily) - 1)
        rate = max(0.1, float(self.fc_daily[idx]))
        prev_rate = float(self.fc_daily[max(0, idx - 1)])
        return build_rl_state(
            usable_avail=float(np.sum(self.buckets)),
            incoming=float(sum(self.pipeline.values())),
            expiring_soon=float(np.sum(self.buckets[:min(3, self.shelf)])),
            pred_daily_mean=rate,
            pred_interval_width=float(self.fc_width[idx]),
            pred_trend=rate - prev_rate,
            shelf_life_days=float(self.shelf),
            lead_days=float(self.lead),
            pack_size=self.pack,
            unit_price=self.p,
            unit_cost=self.c,
        )

    def step(self, action_idx: int) -> tuple[np.ndarray, float, bool, dict]:
        """Execute one review-cycle transition (R days) for clean MDP credit assignment."""
        mult = ACTION_MULTS[int(action_idx) % ACTION_DIM]
        base_cover, s_cap = self._base_need()
        if mult <= 0.0:
            order_qty = 0
        else:
            desired_target = mult * base_cover
            raw_need = max(0.0, desired_target - self._inv_pos())
            order_qty = _pack_round_with_fefo_guard(raw_need, self.pack, int(round(self._inv_pos())), s_cap, True)
        if order_qty > 0:
            delay = self.lead
            if self.max_delay > 0 and self.rng.random() < self.p_late:
                delay += self.rng.randint(1, self.max_delay)
            arr_day = self.t + max(1, delay)
            self.pipeline[arr_day] = self.pipeline.get(arr_day, 0.0) + float(order_qty)

        cycle_days = min(self.review_days, max(1, len(self.demand_trace) - self.t))
        cycle_profit = 0.0
        cycle_sold = 0.0
        cycle_lost = 0.0
        cycle_expired = 0.0

        for _ in range(cycle_days):
            if self.t >= len(self.demand_trace):
                break
            arrived = float(self.pipeline.pop(self.t, 0.0))
            if arrived > 0.0:
                self.buckets[-1] += arrived

            dem = max(0.0, float(self.demand_trace[self.t]))
            rem = dem
            sold = 0.0
            for age_i in range(self.shelf):
                take = min(rem, float(self.buckets[age_i]))
                self.buckets[age_i] -= take
                sold += take
                rem -= take
                if rem <= 1e-9:
                    break
            lost = max(0.0, dem - sold)

            expired = float(self.buckets[0])
            new_buckets = np.zeros_like(self.buckets)
            new_buckets[:-1] = self.buckets[1:]
            self.buckets = new_buckets

            on_hand = float(np.sum(self.buckets))
            gross_margin = sold * (self.p - self.c)
            hold_cost = on_hand * self.hold_daily
            waste_cost = expired * (self.c + self.disp)
            stockout_pen = lost * self.g
            daily_profit = gross_margin - hold_cost - waste_cost - stockout_pen

            cycle_profit += daily_profit
            cycle_sold += sold
            cycle_lost += lost
            cycle_expired += expired
            self.total_requested += dem
            self.total_sold += sold
            self.total_lost += lost
            self.total_expired += expired
            self.total_profit += daily_profit
            self.t += 1

        denom = max(1.0, self.c * max(1.0, float(np.mean(self.fc_daily))) * cycle_days)
        reward = cycle_profit / denom
        done = self.t >= len(self.demand_trace)
        return self._state(), float(reward), done, {
            'order_qty': order_qty,
            'sold': cycle_sold,
            'lost': cycle_lost,
            'expired': cycle_expired,
            'profit': cycle_profit,
        }


# ==================== PPO & DOUBLE-DQN AGENTS ====================


class _ActorCriticNet(nn.Module):
    """Decoupled Actor-Critic network preventing critic gradients from collapsing policy state features."""

    def __init__(self, state_dim: int = STATE_DIM, action_dim: int = ACTION_DIM) -> None:
        super().__init__()
        self.actor = nn.Sequential(
            nn.Linear(state_dim, 64),
            nn.Tanh(),
            nn.Linear(64, 64),
            nn.Tanh(),
            nn.Linear(64, action_dim),
        )
        self.critic = nn.Sequential(
            nn.Linear(state_dim, 64),
            nn.Tanh(),
            nn.Linear(64, 64),
            nn.Tanh(),
            nn.Linear(64, 1),
        )
        for net in (self.actor, self.critic):
            for mod in net.modules():
                if isinstance(mod, nn.Linear):
                    nn.init.orthogonal_(mod.weight, gain=float(np.sqrt(2.0)))
                    nn.init.zeros_(mod.bias)
        nn.init.orthogonal_(self.actor[-1].weight, gain=0.01)
        nn.init.orthogonal_(self.critic[-1].weight, gain=1.0)

    def forward(self, x: torch.Tensor) -> tuple[torch.Tensor, torch.Tensor]:
        return self.actor(x), self.critic(x).squeeze(-1)


class PPOFEFOAgent:
    """Proximal Policy Optimization agent for Perishable FEFO replenishment."""

    def __init__(self, lr: float = 2e-3, gamma: float = 0.98, gae_lambda: float = 0.95, clip_eps: float = 0.20, seed: int = 42) -> None:
        self.gamma = float(gamma)
        self.gae_lambda = float(gae_lambda)
        self.clip_eps = float(clip_eps)
        self.seed = int(seed)
        torch.manual_seed(self.seed)
        self.net = _ActorCriticNet()
        self.actor_opt = torch.optim.Adam(self.net.actor.parameters(), lr=lr)
        self.critic_opt = torch.optim.Adam(self.net.critic.parameters(), lr=max(5e-3, float(lr) * 2.5))
        self.opt = self.actor_opt

    def select_action(self, state: np.ndarray, deterministic: bool = False) -> tuple[int, float, float]:
        with torch.no_grad():
            logits, val = self.net(torch.tensor(state[None, :], dtype=torch.float32))
            dist = torch.distributions.Categorical(logits=logits)
            act = torch.argmax(logits, dim=-1) if deterministic else dist.sample()
            logp = dist.log_prob(act)
            return int(act.item()), float(logp.item()), float(val.item())

    def train_on_episodes(
        self,
        episodes: list[tuple[PerishableFEFOEnv, dict]],
        n_epochs: int = 6,
        ppo_iters: int = 6,
    ) -> list[float]:
        """Collect trajectories across FEFO episodes and apply shuffled mini-batch clipped PPO updates."""
        reward_curve: list[float] = []
        rng_np = np.random.default_rng(self.seed)
        for ep_i in range(n_epochs):
            states, actions, old_logps, returns, advs = [], [], [], [], []
            ep_rews = []
            for env, kwargs in episodes:
                s = env.reset(**kwargs)
                tr_s, tr_a, tr_lp, tr_r, tr_v = [], [], [], [], []
                done = False
                while not done:
                    a, lp, v = self.select_action(s, deterministic=False)
                    s_next, r, done, _ = env.step(a)
                    tr_s.append(s)
                    tr_a.append(a)
                    tr_lp.append(lp)
                    tr_r.append(r)
                    tr_v.append(v)
                    s = s_next
                ep_rews.append(float(sum(tr_r)))
                T = len(tr_r)
                gae = 0.0
                tr_adv = [0.0] * T
                for t in reversed(range(T)):
                    next_v = 0.0 if t == T - 1 else tr_v[t + 1]
                    delta = tr_r[t] + self.gamma * next_v - tr_v[t]
                    gae = delta + self.gamma * self.gae_lambda * gae
                    tr_adv[t] = gae
                tr_ret = [adv_i + v_i for adv_i, v_i in zip(tr_adv, tr_v)]
                states.extend(tr_s)
                actions.extend(tr_a)
                old_logps.extend(tr_lp)
                returns.extend(tr_ret)
                advs.extend(tr_adv)

            reward_curve.append(float(np.mean(ep_rews)))
            n_samples = len(states)
            s_t = torch.tensor(np.asarray(states, dtype=np.float32))
            a_t = torch.tensor(actions, dtype=torch.long)
            olp_t = torch.tensor(old_logps, dtype=torch.float32)
            ret_t = torch.tensor(returns, dtype=torch.float32)
            adv_arr = np.asarray(advs, dtype=np.float32)
            adv_arr = (adv_arr - float(np.mean(adv_arr))) / max(1e-5, float(np.std(adv_arr)))
            adv_t = torch.tensor(adv_arr, dtype=torch.float32)

            ent_coef = 0.03 * (1.0 - ep_i / max(1, n_epochs)) + 0.005
            batch_sz = min(256, max(32, n_samples))
            self.net.train()
            for _ in range(ppo_iters):
                perm = rng_np.permutation(n_samples)
                for start_idx in range(0, n_samples, batch_sz):
                    mb = perm[start_idx:start_idx + batch_sz]
                    logits, vals = self.net(s_t[mb])
                    dist = torch.distributions.Categorical(logits=logits)
                    new_lp = dist.log_prob(a_t[mb])
                    ratio = torch.exp(new_lp - olp_t[mb])
                    surr1 = ratio * adv_t[mb]
                    surr2 = torch.clamp(ratio, 1.0 - self.clip_eps, 1.0 + self.clip_eps) * adv_t[mb]
                    actor_loss = -torch.min(surr1, surr2).mean() - ent_coef * dist.entropy().mean()
                    critic_loss = 0.5 * nn.functional.mse_loss(vals, ret_t[mb])
                    self.actor_opt.zero_grad()
                    actor_loss.backward()
                    nn.utils.clip_grad_norm_(self.net.actor.parameters(), 0.5)
                    self.actor_opt.step()
                    self.critic_opt.zero_grad()
                    critic_loss.backward()
                    nn.utils.clip_grad_norm_(self.net.critic.parameters(), 1.0)
                    self.critic_opt.step()
            self.net.eval()
        return reward_curve

    def save(self, path: str | Path = DEFAULT_POLICY_PATH) -> Path:
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        torch.save({'state_dict': self.net.state_dict(), 'action_mults': ACTION_MULTS}, p)
        return p

    @classmethod
    def load(cls, path: str | Path = DEFAULT_POLICY_PATH) -> 'PPOFEFOAgent':
        agent = cls()
        ckpt = torch.load(Path(path), map_location='cpu', weights_only=True)
        agent.net.load_state_dict(ckpt['state_dict'])
        agent.net.eval()
        return agent


class _QNet(nn.Module):
    def __init__(self, state_dim: int = STATE_DIM, action_dim: int = ACTION_DIM) -> None:
        super().__init__()
        self.net = nn.Sequential(
            nn.Linear(state_dim, 64),
            nn.SiLU(),
            nn.Linear(64, 64),
            nn.SiLU(),
            nn.Linear(64, action_dim),
        )

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        return self.net(x)


class DoubleDQNFEFOAgent:
    """Double Deep Q-Network agent for value-based FEFO replenishment benchmark."""

    def __init__(self, lr: float = 1e-3, gamma: float = 0.98, seed: int = 42) -> None:
        self.gamma = float(gamma)
        self.seed = int(seed)
        self.rng = random.Random(seed)
        torch.manual_seed(self.seed)
        self.q_net = _QNet()
        self.target_net = _QNet()
        self.target_net.load_state_dict(self.q_net.state_dict())
        self.opt = torch.optim.Adam(self.q_net.parameters(), lr=lr)
        self.buffer: deque = deque(maxlen=15000)

    def select_action(self, state: np.ndarray, epsilon: float = 0.0) -> int:
        if epsilon > 0.0 and self.rng.random() < epsilon:
            return self.rng.randrange(ACTION_DIM)
        with torch.no_grad():
            qvals = self.q_net(torch.tensor(state[None, :], dtype=torch.float32))
            return int(torch.argmax(qvals, dim=-1).item())

    def train_on_episodes(
        self,
        episodes: list[tuple[PerishableFEFOEnv, dict]],
        n_epochs: int = 6,
        updates_per_epoch: int = 12,
    ) -> None:
        batch_size = 128
        for ep_i in range(n_epochs):
            eps = max(0.05, 0.35 * (1.0 - ep_i / max(1, n_epochs)))
            for env, kwargs in episodes:
                s = env.reset(**kwargs)
                done = False
                while not done:
                    a = self.select_action(s, epsilon=eps)
                    sn, r, done, _ = env.step(a)
                    self.buffer.append((s, a, r, sn, float(done)))
                    s = sn
            if len(self.buffer) >= batch_size:
                self.q_net.train()
                for _ in range(max(1, int(updates_per_epoch))):
                    batch = self.rng.sample(self.buffer, batch_size)
                    bs = torch.tensor(np.asarray([b[0] for b in batch], dtype=np.float32))
                    ba = torch.tensor([b[1] for b in batch], dtype=torch.long)
                    br = torch.tensor([b[2] for b in batch], dtype=torch.float32)
                    bsn = torch.tensor(np.asarray([b[3] for b in batch], dtype=np.float32))
                    bd = torch.tensor([b[4] for b in batch], dtype=torch.float32)
                    with torch.no_grad():
                        best_next_a = torch.argmax(self.q_net(bsn), dim=-1, keepdim=True)
                        next_q = self.target_net(bsn).gather(1, best_next_a).squeeze(1)
                        target = br + self.gamma * next_q * (1.0 - bd)
                    q_pred = self.q_net(bs).gather(1, ba.unsqueeze(1)).squeeze(1)
                    loss = nn.functional.smooth_l1_loss(q_pred, target)
                    self.opt.zero_grad()
                    loss.backward()
                    nn.utils.clip_grad_norm_(self.q_net.parameters(), 2.0)
                    self.opt.step()
                    for tp, qp in zip(self.target_net.parameters(), self.q_net.parameters()):
                        tp.data.mul_(0.95).add_(0.05 * qp.data)
                self.q_net.eval()


_CACHED_PPO_AGENT: PPOFEFOAgent | None = None
_CACHED_PPO_TRIED = False


def get_cached_ppo_agent(policy_path: str | Path = DEFAULT_POLICY_PATH) -> PPOFEFOAgent | None:
    global _CACHED_PPO_AGENT, _CACHED_PPO_TRIED
    if not _CACHED_PPO_TRIED:
        _CACHED_PPO_TRIED = True
        p = Path(policy_path)
        if p.exists():
            try:
                _CACHED_PPO_AGENT = PPOFEFOAgent.load(p)
            except Exception:
                _CACHED_PPO_AGENT = None
    return _CACHED_PPO_AGENT


def rl_order_quantity(
    *,
    daily_rate: float,
    available: int,
    incoming: int,
    purchase_multiple: int,
    demand_mult: float = 1.0,
    lead_days: float = 5.0,
    review_days: int = 2,
    demand_std: float | None = None,
    unit_price: float | None = None,
    unit_cost: float | None = None,
    shelf_life_days: int | None = None,
    expiring_waste_units: int = 0,
    supplier_late_pct: float = 0.0,
    fefo_cap_ratio: float = 0.65,
    agent: PPOFEFOAgent | None = None,
) -> dict:
    """Compute PPO-FEFO replenishment order quantity with shelf-life & pack-size constraints."""
    rate = max(0.0, float(daily_rate)) * float(demand_mult)
    pack = max(1, int(purchase_multiple))
    usable_avail = max(0, int(available) - max(0, int(expiring_waste_units or 0)))
    inv_pos = usable_avail + int(incoming)
    shelf = float(shelf_life_days) if (shelf_life_days is not None and float(shelf_life_days) > 0) else None
    perishable = shelf is not None
    eff_lead = float(lead_days) + (float(supplier_late_pct) / 100.0) * 3.0
    h_max = max(1.0, float(shelf) * float(fefo_cap_ratio)) if shelf else 21.0
    h_eff = min(eff_lead + float(review_days), h_max) if shelf else (eff_lead + float(review_days))
    s_cap = int(ceil(rate * h_max)) if shelf else None

    std_est = float(demand_std) if (demand_std is not None and float(demand_std) > 0) else (0.25 * rate)
    fc_width = 3.29 * std_est
    base_cover = rate * (eff_lead + float(review_days))
    hard_shelf_cap = ceil(rate * shelf * 0.85) if shelf else ceil(rate * 28.0)

    active_agent = agent if agent is not None else get_cached_ppo_agent()
    if active_agent is not None:
        state = build_rl_state(
            usable_avail=float(usable_avail),
            incoming=float(incoming),
            expiring_soon=float(expiring_waste_units or 0),
            pred_daily_mean=rate,
            pred_interval_width=fc_width,
            pred_trend=(float(demand_mult) - 1.0) * rate,
            shelf_life_days=shelf,
            lead_days=eff_lead,
            pack_size=pack,
            unit_price=unit_price,
            unit_cost=unit_cost,
        )
        act_idx, _, _ = active_agent.select_action(state, deterministic=True)
        mult = ACTION_MULTS[act_idx]
        policy_source = 'ppo_fefo_trained'
    else:
        act_idx = 3
        mult = 1.0
        policy_source = 'ppo_fefo_fallback'

    # Apply margin sensitivity when unit_price/unit_cost signal tight vs rich profitability
    if unit_price and unit_cost and unit_price > unit_cost > 0:
        margin_ratio = (float(unit_price) - float(unit_cost)) / float(unit_price)
        margin_adj = 0.90 if margin_ratio < 0.15 else 1.0
    else:
        margin_adj = 1.0

    if mult <= 0.0:
        qty = 0
    else:
        desired_target = min(float(hard_shelf_cap), mult * base_cover * margin_adj)
        raw_need = max(0.0, desired_target - float(inv_pos))
        qty = _pack_round_with_fefo_guard(raw_need, pack, inv_pos, s_cap, perishable)
    return {
        'quantity': int(qty),
        'action_idx': int(act_idx),
        'action_mult': float(mult),
        'policy_source': policy_source,
        'max_cover_days': h_max,
        'horizon_days': h_eff,
        'eff_lead_days': eff_lead,
        'fefo_feasible': (eff_lead + review_days <= h_max) if shelf else True,
    }
