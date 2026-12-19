"""Machine Learning & Deep Learning Forecasting + Causal Censored Imputation Engine.

Implements three-pillar quantitative replacements for legacy statistical models:
  - Causal Censored Demand Imputation: LightGBMCensoredImputer, PyTorchMLPCensoredImputer
    (trained via self-supervised historical clean-day hour masking without test leakage).
  - Gradient-Boosted Quantile Forecasting: GlobalLightGBMQuantile, GlobalXGBoostQuantile
    with direct Pinball loss (tau in {0.05, 0.50, 0.95}) and non-crossing enforcement.
  - Deep Learning Sequence Forecasting (PyTorch CPU):
    PyTorchDLinearQuantile (Zeng et al., AAAI 2023),
    PyTorchPatchTSTQuantile (Nie et al., ICLR 2023),
    PyTorchGRUQuantile (Cho et al., EMNLP 2014).
  - Probabilistic evaluation metrics: pinball_loss, winkler_score (Winkler 1972).
"""
from __future__ import annotations

import math
from typing import Iterable

import lightgbm as lgb
import numpy as np
import torch
import torch.nn as nn
import xgboost as xgb

if torch.get_num_threads() > 8:
    torch.set_num_threads(8)

QUANTILES = (0.05, 0.50, 0.95)


def pinball_loss(actual: Iterable[float], pred: Iterable[float], q: float) -> float:
    """Compute exact Pinball (quantile) loss at level q in (0, 1)."""
    y = np.asarray(actual, dtype=float)
    yhat = np.asarray(pred, dtype=float)
    if y.size == 0:
        return 0.0
    diff = y - yhat
    return float(np.mean(np.maximum(q * diff, (q - 1.0) * diff)))


def winkler_score(
    actual: Iterable[float],
    low: Iterable[float],
    high: Iterable[float],
    alpha: float = 0.10,
) -> float:
    """Compute Winkler interval score at nominal coverage 1 - alpha (lower is better)."""
    y = np.asarray(actual, dtype=float)
    lo = np.asarray(low, dtype=float)
    hi = np.asarray(high, dtype=float)
    if y.size == 0:
        return 0.0
    width = np.maximum(0.0, hi - lo)
    penalty_lo = np.where(y < lo, (2.0 / max(1e-6, alpha)) * (lo - y), 0.0)
    penalty_hi = np.where(y > hi, (2.0 / max(1e-6, alpha)) * (y - hi), 0.0)
    return float(np.mean(width + penalty_lo + penalty_hi))


def _impute_row_features(
    hist_vals: Iterable[float],
    idx: int,
    weekday_idx: int,
    obs_y: float,
    oos_hours: float,
    open_hours: float = 16.0,
    cum_profile: np.ndarray | None = None,
) -> list[float]:
    """Build exact 9-element feature vector matching causal self-supervised imputer training."""
    arr = np.asarray(list(hist_vals), dtype=float)[:idx]
    m7 = float(np.mean(arr[-7:])) if len(arr) >= 1 else float(obs_y)
    m28 = float(np.mean(arr[-28:])) if len(arr) >= 1 else m7
    s7 = float(np.std(arr[-7:])) if len(arr) >= 2 else 0.0
    ang = 2.0 * math.pi * float(weekday_idx % 7) / 7.0
    open_cnt = max(1, int(round(max(0.0, float(open_hours) - float(oos_hours)))))
    if cum_profile is not None and len(cum_profile) >= open_cnt:
        f_open = float(np.sum(cum_profile[:open_cnt]))
    else:
        f_open = max(0.20, 1.0 - min(float(oos_hours), float(open_hours)) / max(1.0, float(open_hours)))
    lin_est = float(obs_y) / max(0.20, f_open)
    return [
        float(obs_y),
        float(oos_hours),
        f_open,
        lin_est,
        m7,
        m28,
        s7,
        math.sin(ang),
        math.cos(ang),
    ]


def _causal_series_features(
    vals: np.ndarray,
    idx: int,
    weekday_idx: int,
    horizon_step: int = 1,
) -> list[float]:
    """Extract strictly causal lag & rolling statistics from vals[:idx]."""
    hist = vals[:idx]
    n = len(hist)
    last = float(hist[-1]) if n >= 1 else 0.0
    lag2 = float(hist[-2]) if n >= 2 else last
    lag3 = float(hist[-3]) if n >= 3 else lag2
    lag7 = float(hist[-7]) if n >= 7 else last
    lag14 = float(hist[-14]) if n >= 14 else lag7
    w7 = hist[-7:] if n >= 1 else np.array([0.0])
    w14 = hist[-14:] if n >= 1 else w7
    w28 = hist[-28:] if n >= 1 else w14
    m7 = float(np.mean(w7))
    s7 = float(np.std(w7, ddof=0))
    m14 = float(np.mean(w14))
    m28 = float(np.mean(w28))
    nz7 = float(np.mean(w7 <= 1e-9))
    ang = 2.0 * math.pi * float(weekday_idx % 7) / 7.0
    return [
        last,
        lag2,
        lag3,
        lag7,
        lag14,
        m7,
        s7,
        m14,
        m28,
        nz7,
        last - m7,
        m7 - m28,
        math.sin(ang),
        math.cos(ang),
        float(horizon_step),
    ]


# ==================== CAUSAL CENSORED DEMAND IMPUTATION (ML & DL) ====================


def _build_imputer_training_pairs(
    series_list: list[dict],
    seed: int = 42,
) -> tuple[np.ndarray, np.ndarray]:
    """Create strictly causal self-supervised hour-masking samples from clean in-stock history."""
    rng = np.random.default_rng(seed)
    X_rows: list[list[float]] = []
    y_rows: list[float] = []
    mask_hours_candidates = (1, 2, 4, 6, 8, 10, 12, 13)

    for s in series_list:
        vals = np.asarray(s['values'], dtype=float)
        oos = np.asarray(s.get('stockout_hours', np.zeros_like(vals)), dtype=float)
        hrs = s.get('hours_sale')  # shape (T, 24) when available
        dates = s.get('dates')
        T = len(vals)
        if hrs is None:
            continue
        hrs_arr = np.asarray(hrs, dtype=float)
        # Estimate incremental hourly share strictly causally from open 06:00..22:00 hours
        cum_profile = np.ones(16, dtype=float) / 16.0
        clean_seen = 0
        for t in range(T):
            wd = dates[t].weekday() if dates is not None else (t % 7)
            day_vec = np.maximum(0.0, hrs_arr[t, 6:22])
            true_open_sum = float(np.sum(day_vec))
            if t >= 7 and oos[t] == 0 and true_open_sum > 0.0:
                hist = vals[:t]
                m7 = float(np.mean(hist[-7:]))
                m28 = float(np.mean(hist[-28:]))
                s7 = float(np.std(hist[-7:]))
                ang = 2.0 * math.pi * float(wd) / 7.0
                chosen_ks = rng.choice(mask_hours_candidates, size=3, replace=False)
                for k in chosen_ks:
                    open_cnt = max(1, 16 - int(k))
                    obs_y = float(np.sum(day_vec[:open_cnt]))
                    f_open = float(np.sum(cum_profile[:open_cnt]))
                    lin_est = obs_y / max(0.20, f_open)
                    X_rows.append([
                        obs_y,
                        float(k),
                        f_open,
                        lin_est,
                        m7,
                        m28,
                        s7,
                        math.sin(ang),
                        math.cos(ang),
                    ])
                    y_rows.append(true_open_sum)
            if oos[t] == 0 and true_open_sum > 1e-6:
                clean_seen += 1
                share = day_vec / true_open_sum
                alpha_up = 1.0 / min(30, clean_seen + 2)
                cum_profile = (1.0 - alpha_up) * cum_profile + alpha_up * share
                cum_profile /= max(1e-9, float(np.sum(cum_profile)))

    if not X_rows:
        return np.zeros((0, 9), dtype=float), np.zeros((0,), dtype=float)
    return np.asarray(X_rows, dtype=float), np.asarray(y_rows, dtype=float)


class _HourlyMLPNet(nn.Module):
    def __init__(self, in_dim: int = 9) -> None:
        super().__init__()
        self.net = nn.Sequential(
            nn.Linear(in_dim, 32),
            nn.SiLU(),
            nn.Linear(32, 32),
            nn.SiLU(),
            nn.Linear(32, 1),
        )

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        return self.net(x).squeeze(-1)


class LightGBMCensoredImputer:
    """Supervised gradient-boosted imputer predicting true demand under hourly stockouts."""

    def __init__(self, n_estimators: int = 120, learning_rate: float = 0.05, seed: int = 42) -> None:
        self.n_estimators = int(n_estimators)
        self.learning_rate = float(learning_rate)
        self.seed = int(seed)
        self.model: lgb.LGBMRegressor | None = None

    def fit(self, series_list: list[dict]) -> 'LightGBMCensoredImputer':
        X, y = _build_imputer_training_pairs(series_list, seed=self.seed)
        if len(y) < 20:
            self.model = None
            return self
        self.model = lgb.LGBMRegressor(
            objective='regression_l1',
            n_estimators=self.n_estimators,
            learning_rate=self.learning_rate,
            num_leaves=31,
            min_child_samples=20,
            subsample=0.85,
            colsample_bytree=0.90,
            random_state=self.seed,
            n_jobs=4,
            verbose=-1,
        )
        self.model.fit(X, y)
        return self

    def impute_features(self, X: np.ndarray, obs_y: np.ndarray, oos_hours: np.ndarray) -> np.ndarray:
        """Predict uncensored demand; leaves clean days (oos==0) untouched and >= obs_y."""
        obs_arr = np.asarray(obs_y, dtype=float)
        oos_arr = np.asarray(oos_hours, dtype=float)
        if self.model is None or len(obs_arr) == 0:
            return obs_arr.copy()
        raw_pred = self.model.predict(X)
        out = np.where(oos_arr <= 0.0, obs_arr, np.maximum(obs_arr, raw_pred))
        return np.maximum(0.0, out)

    def impute_series(
        self,
        vals: Iterable[float],
        weekdays: Iterable[int],
        oos_hours: Iterable[float],
        hours_sale: np.ndarray | None = None,
        open_hours: float = 16.0,
    ) -> np.ndarray:
        """Strictly causal day-by-day imputation along a single series (zero future leakage)."""
        v_arr = np.asarray(list(vals), dtype=float)
        wds = list(weekdays)
        o_arr = np.asarray(list(oos_hours), dtype=float)
        out = v_arr.copy()
        cum_profile = np.ones(16, dtype=float) / 16.0
        clean_seen = 0
        for t in range(len(v_arr)):
            oos_t = float(o_arr[t])
            obs_t = float(v_arr[t])
            if oos_t > 0.0:
                if self.model is not None and t >= 1:
                    feat = _impute_row_features(
                        out[:t], t, wds[t], obs_t, oos_t, open_hours=open_hours, cum_profile=cum_profile,
                    )
                    pred = float(self.model.predict(np.asarray([feat], dtype=float))[0])
                    out[t] = max(obs_t, pred)
                else:
                    open_frac = max(0.25, 1.0 - min(oos_t, open_hours) / max(1.0, open_hours))
                    prior = float(np.median(out[max(0, t - 28):t])) if t > 0 else obs_t
                    out[t] = max(obs_t, 0.5 * (obs_t / open_frac) + 0.5 * prior)
            elif hours_sale is not None:
                day_vec = np.maximum(0.0, np.asarray(hours_sale[t, 6:22], dtype=float))
                tot = float(np.sum(day_vec))
                if tot > 1e-6:
                    clean_seen += 1
                    a_up = 1.0 / min(30, clean_seen + 2)
                    cum_profile = (1.0 - a_up) * cum_profile + a_up * (day_vec / tot)
                    cum_profile /= max(1e-9, float(np.sum(cum_profile)))
        return np.maximum(0.0, out)


class PyTorchMLPCensoredImputer:
    """Deep tabular MLP imputer with Huber objective for hourly censored demand recovery."""

    def __init__(self, epochs: int = 25, lr: float = 3e-3, seed: int = 42) -> None:
        self.epochs = int(epochs)
        self.lr = float(lr)
        self.seed = int(seed)
        self.net: _HourlyMLPNet | None = None
        self.x_mean: np.ndarray | None = None
        self.x_std: np.ndarray | None = None

    def fit(self, series_list: list[dict]) -> 'PyTorchMLPCensoredImputer':
        X, y = _build_imputer_training_pairs(series_list, seed=self.seed)
        if len(y) < 20:
            self.net = None
            return self
        torch.manual_seed(self.seed)
        self.x_mean = np.mean(X, axis=0)
        self.x_std = np.maximum(1e-5, np.std(X, axis=0))
        Xn = (X - self.x_mean) / self.x_std
        net = _HourlyMLPNet(in_dim=X.shape[1])
        opt = torch.optim.AdamW(net.parameters(), lr=self.lr, weight_decay=1e-4)
        loss_fn = nn.HuberLoss(delta=1.0)
        ds = torch.utils.data.TensorDataset(
            torch.tensor(Xn, dtype=torch.float32),
            torch.tensor(y, dtype=torch.float32),
        )
        loader = torch.utils.data.DataLoader(ds, batch_size=256, shuffle=True)
        net.train()
        for _ in range(self.epochs):
            for bx, by in loader:
                opt.zero_grad()
                pred = torch.relu(net(bx))
                loss = loss_fn(pred, by)
                loss.backward()
                nn.utils.clip_grad_norm_(net.parameters(), 2.0)
                opt.step()
        net.eval()
        self.net = net
        return self

    def impute_features(self, X: np.ndarray, obs_y: np.ndarray, oos_hours: np.ndarray) -> np.ndarray:
        obs_arr = np.asarray(obs_y, dtype=float)
        oos_arr = np.asarray(oos_hours, dtype=float)
        if self.net is None or self.x_mean is None or self.x_std is None or len(obs_arr) == 0:
            return obs_arr.copy()
        Xn = (X - self.x_mean) / self.x_std
        with torch.no_grad():
            raw_pred = torch.relu(self.net(torch.tensor(Xn, dtype=torch.float32))).numpy()
        out = np.where(oos_arr <= 0.0, obs_arr, np.maximum(obs_arr, raw_pred))
        return np.maximum(0.0, out)

    def impute_series(
        self,
        vals: Iterable[float],
        weekdays: Iterable[int],
        oos_hours: Iterable[float],
        hours_sale: np.ndarray | None = None,
        open_hours: float = 16.0,
    ) -> np.ndarray:
        """Strictly causal day-by-day PyTorch MLP imputation along a single series."""
        v_arr = np.asarray(list(vals), dtype=float)
        wds = list(weekdays)
        o_arr = np.asarray(list(oos_hours), dtype=float)
        out = v_arr.copy()
        cum_profile = np.ones(16, dtype=float) / 16.0
        clean_seen = 0
        for t in range(len(v_arr)):
            oos_t = float(o_arr[t])
            obs_t = float(v_arr[t])
            if oos_t > 0.0:
                if self.net is not None and self.x_mean is not None and self.x_std is not None and t >= 1:
                    feat = np.asarray(
                        [_impute_row_features(out[:t], t, wds[t], obs_t, oos_t, open_hours=open_hours, cum_profile=cum_profile)],
                        dtype=float,
                    )
                    Xn = (feat - self.x_mean) / self.x_std
                    with torch.no_grad():
                        pred = float(torch.relu(self.net(torch.tensor(Xn, dtype=torch.float32))).item())
                    out[t] = max(obs_t, pred)
                else:
                    open_frac = max(0.25, 1.0 - min(oos_t, open_hours) / max(1.0, open_hours))
                    prior = float(np.median(out[max(0, t - 28):t])) if t > 0 else obs_t
                    out[t] = max(obs_t, 0.5 * (obs_t / open_frac) + 0.5 * prior)
            elif hours_sale is not None:
                day_vec = np.maximum(0.0, np.asarray(hours_sale[t, 6:22], dtype=float))
                tot = float(np.sum(day_vec))
                if tot > 1e-6:
                    clean_seen += 1
                    a_up = 1.0 / min(30, clean_seen + 2)
                    cum_profile = (1.0 - a_up) * cum_profile + a_up * (day_vec / tot)
                    cum_profile /= max(1e-9, float(np.sum(cum_profile)))
        return np.maximum(0.0, out)


# ==================== GLOBAL MULTI-SERIES GBDT QUANTILE FORECASTERS ====================


def _build_global_tabular_dataset(
    series_list: list[dict],
    max_horizon: int = 7,
    use_recovered: bool = False,
) -> tuple[np.ndarray, np.ndarray]:
    X_rows: list[list[float]] = []
    y_rows: list[float] = []
    for s in series_list:
        rec_key = 'recovered' if 'recovered' in s else ('recovered_values' if 'recovered_values' in s else None)
        vals = np.asarray(s[rec_key] if (use_recovered and rec_key is not None) else s['values'], dtype=float)
        tgt_vals = np.asarray(s['values'], dtype=float) if not use_recovered else vals
        dates = s.get('dates')
        T = len(vals)
        for idx in range(14, T):
            for h in range(1, max_horizon + 1):
                if idx + h - 1 >= T:
                    break
                target_t = idx + h - 1
                wd = dates[target_t].weekday() if dates is not None else (target_t % 7)
                feats = _causal_series_features(vals, idx, wd, horizon_step=h)
                X_rows.append(feats)
                y_rows.append(float(tgt_vals[target_t]))
    if not X_rows:
        return np.zeros((0, 15), dtype=float), np.zeros((0,), dtype=float)
    return np.asarray(X_rows, dtype=float), np.asarray(y_rows, dtype=float)


class _BaseGlobalQuantileGBDT:
    def __init__(self, use_recovered: bool = False, seed: int = 42) -> None:
        self.use_recovered = bool(use_recovered)
        self.seed = int(seed)
        self.models: dict[float, object] = {}

    def _make_regressor(self, alpha: float):
        raise NotImplementedError

    def fit(self, series_list: list[dict], horizon: int = 7) -> '_BaseGlobalQuantileGBDT':
        X, y = _build_global_tabular_dataset(series_list, max_horizon=horizon, use_recovered=self.use_recovered)
        if len(y) < 30:
            self.models = {}
            return self
        self.models = {}
        for q in QUANTILES:
            reg = self._make_regressor(q)
            reg.fit(X, y)
            self.models[q] = reg
        return self

    def predict(
        self,
        history_vals: Iterable[float],
        horizon: int = 7,
        start_weekday: int = 0,
    ) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        vals = np.asarray(list(history_vals), dtype=float)
        if not self.models or len(vals) < 7:
            mean_v = max(0.0, float(np.mean(vals))) if len(vals) else 0.0
            sd_v = float(np.std(vals)) if len(vals) >= 2 else 0.2 * mean_v
            pt = np.full(horizon, mean_v, dtype=float)
            lo = np.maximum(0.0, pt - 1.645 * sd_v)
            hi = pt + 1.645 * sd_v
            return pt, lo, hi
        X_pred = np.asarray(
            [
                _causal_series_features(vals, len(vals), (start_weekday + h - 1) % 7, horizon_step=h)
                for h in range(1, horizon + 1)
            ],
            dtype=float,
        )
        q05 = np.maximum(0.0, self.models[0.05].predict(X_pred))
        q50 = np.maximum(0.0, self.models[0.50].predict(X_pred))
        q95 = np.maximum(0.0, self.models[0.95].predict(X_pred))
        q_stack = np.sort(np.vstack([q05, q50, q95]), axis=0)
        return q_stack[1], q_stack[0], q_stack[2]


class GlobalLightGBMQuantile(_BaseGlobalQuantileGBDT):
    """Multi-series LightGBM directly optimizing L1 / Pinball quantiles (0.05, 0.50, 0.95)."""

    def __init__(self, n_estimators: int = 160, lr: float = 0.05, use_recovered: bool = False, seed: int = 42) -> None:
        super().__init__(use_recovered=use_recovered, seed=seed)
        self.n_estimators = int(n_estimators)
        self.lr = float(lr)

    def _make_regressor(self, alpha: float):
        return lgb.LGBMRegressor(
            objective='quantile',
            alpha=float(alpha),
            n_estimators=self.n_estimators,
            learning_rate=self.lr,
            num_leaves=31,
            min_child_samples=20,
            subsample=0.85,
            colsample_bytree=0.90,
            random_state=self.seed,
            n_jobs=4,
            verbose=-1,
        )


class GlobalXGBoostQuantile(_BaseGlobalQuantileGBDT):
    """Multi-series XGBoost directly optimizing Pinball quantile loss."""

    def __init__(self, n_estimators: int = 140, lr: float = 0.06, use_recovered: bool = False, seed: int = 42) -> None:
        super().__init__(use_recovered=use_recovered, seed=seed)
        self.n_estimators = int(n_estimators)
        self.lr = float(lr)

    def _make_regressor(self, alpha: float):
        return xgb.XGBRegressor(
            objective='reg:quantileerror',
            quantile_alpha=float(alpha),
            n_estimators=self.n_estimators,
            learning_rate=self.lr,
            max_depth=5,
            subsample=0.85,
            colsample_bytree=0.90,
            random_state=self.seed,
            n_jobs=4,
            verbosity=0,
        )


# ==================== DEEP LEARNING SEQUENCE QUANTILE MODELS (PYTORCH) ====================


def _pinball_torch_loss(preds: torch.Tensor, target: torch.Tensor) -> torch.Tensor:
    """preds shape: (B, 3, H), target shape: (B, H)."""
    taus = torch.tensor([0.05, 0.50, 0.95], dtype=preds.dtype, device=preds.device).view(1, 3, 1)
    diff = target.unsqueeze(1) - preds
    loss = torch.maximum(taus * diff, (taus - 1.0) * diff)
    return loss.mean()


class _DLinearQuantileModule(nn.Module):
    def __init__(self, lookback: int = 28, horizon: int = 7) -> None:
        super().__init__()
        self.lookback = lookback
        self.horizon = horizon
        self.ma_pool = nn.AvgPool1d(kernel_size=7, stride=1, padding=3)
        self.linear_trend = nn.Linear(lookback, 3 * horizon)
        self.linear_seasonal = nn.Linear(lookback, 3 * horizon)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        # x: (B, L)
        trend_in = self.ma_pool(x.unsqueeze(1)).squeeze(1)
        seas_in = x - trend_in
        out = self.linear_trend(trend_in) + self.linear_seasonal(seas_in)
        return out.view(-1, 3, self.horizon)


class _PatchTSTQuantileModule(nn.Module):
    def __init__(self, lookback: int = 28, horizon: int = 7, patch_len: int = 7, stride: int = 4, d_model: int = 32) -> None:
        super().__init__()
        self.lookback = lookback
        self.horizon = horizon
        self.patch_len = patch_len
        self.stride = stride
        n_patches = (lookback - patch_len) // stride + 1
        self.patch_proj = nn.Linear(patch_len, d_model)
        self.pos_emb = nn.Parameter(torch.zeros(1, n_patches, d_model))
        enc_layer = nn.TransformerEncoderLayer(
            d_model=d_model,
            nhead=4,
            dim_feedforward=64,
            dropout=0.1,
            activation='gelu',
            batch_first=True,
        )
        self.encoder = nn.TransformerEncoder(enc_layer, num_layers=2)
        self.head = nn.Linear(n_patches * d_model, 3 * horizon)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        # RevIN instance norm
        mu = x.mean(dim=1, keepdim=True)
        sd = x.std(dim=1, keepdim=True, unbiased=False).clamp(min=1e-4)
        xn = (x - mu) / sd
        patches = xn.unfold(dimension=1, size=self.patch_len, step=self.stride)  # (B, P, patch_len)
        z = self.patch_proj(patches) + self.pos_emb
        z = self.encoder(z).reshape(x.shape[0], -1)
        out = self.head(z).view(-1, 3, self.horizon)
        return out * sd.unsqueeze(1) + mu.unsqueeze(1)


class _GRUQuantileModule(nn.Module):
    def __init__(self, horizon: int = 7, hidden_size: int = 48) -> None:
        super().__init__()
        self.horizon = horizon
        self.gru = nn.GRU(input_size=1, hidden_size=hidden_size, num_layers=2, batch_first=True, dropout=0.1)
        self.head = nn.Linear(hidden_size, 3 * horizon)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        mu = x.mean(dim=1, keepdim=True)
        sd = x.std(dim=1, keepdim=True, unbiased=False).clamp(min=1e-4)
        xn = ((x - mu) / sd).unsqueeze(-1)
        _, h_n = self.gru(xn)
        out = self.head(h_n[-1]).view(-1, 3, self.horizon)
        return out * sd.unsqueeze(1) + mu.unsqueeze(1)


class _BaseTorchSeqForecaster:
    def __init__(
        self,
        lookback: int = 28,
        horizon: int = 7,
        epochs: int = 24,
        lr: float = 2e-3,
        batch_size: int = 128,
        seed: int = 42,
    ) -> None:
        self.lookback = int(lookback)
        self.horizon = int(horizon)
        self.epochs = int(epochs)
        self.lr = float(lr)
        self.batch_size = int(batch_size)
        self.seed = int(seed)
        self.net: nn.Module | None = None

    def _build_net(self) -> nn.Module:
        raise NotImplementedError

    def fit(self, series_list: list[dict], use_recovered: bool = False) -> '_BaseTorchSeqForecaster':
        X_wins: list[np.ndarray] = []
        y_wins: list[np.ndarray] = []
        L, H = self.lookback, self.horizon
        for s in series_list:
            rec_key = 'recovered' if 'recovered' in s else ('recovered_values' if 'recovered_values' in s else None)
            vals = np.asarray(s[rec_key] if (use_recovered and rec_key is not None) else s['values'], dtype=float)
            if len(vals) < L + H:
                continue
            for idx in range(L, len(vals) - H + 1):
                X_wins.append(vals[idx - L:idx])
                y_wins.append(vals[idx:idx + H])
        if len(X_wins) < 8:
            self.net = None
            return self
        torch.manual_seed(self.seed)
        np.random.seed(self.seed)
        X_t = torch.tensor(np.asarray(X_wins, dtype=np.float32))
        y_t = torch.tensor(np.asarray(y_wins, dtype=np.float32))
        net = self._build_net()
        opt = torch.optim.AdamW(net.parameters(), lr=self.lr, weight_decay=1e-4)
        ds = torch.utils.data.TensorDataset(X_t, y_t)
        loader = torch.utils.data.DataLoader(ds, batch_size=min(self.batch_size, len(ds)), shuffle=True)
        net.train()
        for _ in range(self.epochs):
            for bx, by in loader:
                opt.zero_grad()
                preds = net(bx)
                loss = _pinball_torch_loss(preds, by)
                loss.backward()
                nn.utils.clip_grad_norm_(net.parameters(), 2.0)
                opt.step()
        net.eval()
        self.net = net
        return self

    def predict(self, history_vals: Iterable[float], horizon: int | None = None) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        H_req = int(horizon or self.horizon)
        vals = np.asarray(list(history_vals), dtype=float)
        if self.net is None or len(vals) == 0:
            base = float(np.mean(vals)) if len(vals) else 0.0
            pt = np.full(H_req, max(0.0, base), dtype=float)
            return pt, np.maximum(0.0, pt * 0.8), pt * 1.2
        if len(vals) < self.lookback:
            pad = np.full(self.lookback - len(vals), float(np.mean(vals)), dtype=float)
            buf = np.concatenate([pad, vals])
        else:
            buf = vals.copy()
        q50_all, q05_all, q95_all = [], [], []
        with torch.no_grad():
            while len(q50_all) < H_req:
                win = buf[-self.lookback:]
                raw = self.net(torch.tensor(win[None, :], dtype=torch.float32)).squeeze(0).numpy()
                raw = np.maximum(0.0, raw)
                q_sorted = np.sort(raw, axis=0)
                q05_all.extend(q_sorted[0].tolist())
                q50_all.extend(q_sorted[1].tolist())
                q95_all.extend(q_sorted[2].tolist())
                buf = np.concatenate([buf, q_sorted[1]])
        return (
            np.asarray(q50_all[:H_req], dtype=float),
            np.asarray(q05_all[:H_req], dtype=float),
            np.asarray(q95_all[:H_req], dtype=float),
        )


class PyTorchDLinearQuantile(_BaseTorchSeqForecaster):
    """DLinear decomposition network predicting multi-quantile intervals."""

    def _build_net(self) -> nn.Module:
        return _DLinearQuantileModule(lookback=self.lookback, horizon=self.horizon)


class PyTorchPatchTSTQuantile(_BaseTorchSeqForecaster):
    """Channel-independent Patched Transformer with RevIN & Pinball quantile outputs."""

    def _build_net(self) -> nn.Module:
        return _PatchTSTQuantileModule(lookback=self.lookback, horizon=self.horizon)


class PyTorchGRUQuantile(_BaseTorchSeqForecaster):
    """2-layer GRU sequence model with RevIN & Pinball quantile outputs."""

    def _build_net(self) -> nn.Module:
        return _GRUQuantileModule(horizon=self.horizon)


# ==================== FAST SINGLE-SERIES HELPERS (WEB & UNIT TESTS) ====================


def fit_predict_ml_dl_single(
    history_vals: list[float],
    weekdays: list[int],
    future_weekdays: list[int],
    model_name: str,
    nonnegative: bool = True,
    months: list[int] | None = None,
    future_months: list[int] | None = None,
) -> list[float]:
    """Train and predict a single time series with ML (LightGBM/XGBoost) or DL (DLinear/GRU)."""
    vals = np.asarray(history_vals, dtype=float)
    horizon = len(future_weekdays)
    if len(vals) == 0 or horizon == 0:
        return [0.0] * horizon

    # Constant or zero fast path avoids spurious variance on exact flat signals
    if float(np.ptp(vals)) <= 1e-12:
        c = max(0.0, float(vals[-1])) if nonnegative else float(vals[-1])
        return [c] * horizon

    if model_name == 'naive_7d':
        out = [float(vals[-7 + (i % 7)]) if len(vals) >= 7 else float(vals[-1]) for i in range(horizon)]
        return [max(0.0, v) if nonnegative else v for v in out]

    if len(vals) < 21:
        base = float(np.mean(vals[-7:]))
        return [max(0.0, base) if nonnegative else base] * horizon

    # Handle shift for negative series when needed
    shift = float(min(0.0, np.min(vals)))
    s_vals = vals - shift

    if model_name in ('lgbm_l1', 'xgb_l1'):
        X_rows, y_rows = [], []
        use_month = months is not None and future_months is not None and len(months) == len(s_vals)
        for idx in range(7, len(s_vals)):
            feats = _causal_series_features(s_vals, idx, weekdays[idx], horizon_step=1)
            if use_month:
                m_ang = 2.0 * math.pi * float(months[idx]) / 12.0
                feats = [*feats, math.sin(m_ang), math.cos(m_ang), float(months[idx])]
            X_rows.append(feats)
            y_rows.append(float(s_vals[idx]))
        X = np.asarray(X_rows, dtype=float)
        y = np.asarray(y_rows, dtype=float)
        if model_name == 'lgbm_l1':
            reg = lgb.LGBMRegressor(
                objective='regression_l1',
                n_estimators=75,
                learning_rate=0.15,
                num_leaves=15,
                min_child_samples=3,
                random_state=42,
                n_jobs=1,
                verbose=-1,
            )
        else:
            reg = xgb.XGBRegressor(
                objective='reg:absoluteerror',
                n_estimators=75,
                learning_rate=0.15,
                max_depth=4,
                random_state=42,
                n_jobs=1,
                verbosity=0,
            )
        reg.fit(X, y)
        buf = list(s_vals)
        preds = []
        for step, wd in enumerate(future_weekdays, 1):
            feats = _causal_series_features(np.asarray(buf, dtype=float), len(buf), wd, horizon_step=1)
            if use_month:
                fm = future_months[step - 1]
                m_ang = 2.0 * math.pi * float(fm) / 12.0
                feats = [*feats, math.sin(m_ang), math.cos(m_ang), float(fm)]
            yhat = max(0.0, float(reg.predict(np.asarray([feats], dtype=float))[0]))
            preds.append(yhat)
            buf.append(yhat)
        return [max(0.0, v + shift) if nonnegative else (v + shift) for v in preds]

    if model_name in ('dlinear_torch', 'gru_torch'):
        lookback = min(28, max(7, len(s_vals) // 2))
        block_h = min(14, horizon)
        cls = PyTorchDLinearQuantile if model_name == 'dlinear_torch' else PyTorchGRUQuantile
        mdl = cls(lookback=lookback, horizon=block_h, epochs=8, lr=8e-3, batch_size=64, seed=42)
        mdl.fit([{'values': s_vals}])
        buf = list(s_vals)
        preds: list[float] = []
        while len(preds) < horizon:
            pt, _, _ = mdl.predict(buf, horizon=block_h)
            preds.extend(pt.tolist())
            buf.extend(pt.tolist())
        preds = preds[:horizon]
        return [max(0.0, v + shift) if nonnegative else (v + shift) for v in preds]

    raise ValueError(f'Unknown ML/DL model: {model_name!r}')


def fit_predict_lgbm_quantile_bounds(
    history_vals: list[float],
    weekdays: list[int],
    future_weekdays: list[int],
    point_preds: list[float],
    nonnegative: bool = True,
) -> tuple[list[float], list[float]]:
    """Direct LightGBM Quantile Regression (tau=0.05, 0.95) for interval offsets."""
    vals = np.asarray(history_vals, dtype=float)
    horizon = len(future_weekdays)
    if len(vals) < 21 or float(np.ptp(vals)) <= 1e-12:
        sd = float(np.std(vals)) if len(vals) >= 2 else 0.0
        half = 1.645 * sd
        return [half] * horizon, [half] * horizon

    X_rows, y_rows = [], []
    for idx in range(7, len(vals)):
        X_rows.append(_causal_series_features(vals, idx, weekdays[idx], horizon_step=1))
        y_rows.append(float(vals[idx]))
    X = np.asarray(X_rows, dtype=float)
    y = np.asarray(y_rows, dtype=float)
    X_fut = []
    buf = list(vals)
    for step, wd in enumerate(future_weekdays):
        X_fut.append(_causal_series_features(np.asarray(buf, dtype=float), len(buf), wd, horizon_step=1))
        buf.append(float(point_preds[step]))
    X_fut_arr = np.asarray(X_fut, dtype=float)

    q_lo = lgb.LGBMRegressor(
        objective='quantile', alpha=0.05, n_estimators=25, learning_rate=0.10,
        num_leaves=12, min_child_samples=5, random_state=42, n_jobs=1, verbose=-1,
    ).fit(X, y).predict(X_fut_arr)
    q_hi = lgb.LGBMRegressor(
        objective='quantile', alpha=0.95, n_estimators=25, learning_rate=0.10,
        num_leaves=12, min_child_samples=5, random_state=42, n_jobs=1, verbose=-1,
    ).fit(X, y).predict(X_fut_arr)

    low_offsets = [max(0.0, float(p - lo)) for p, lo in zip(point_preds, q_lo)]
    high_offsets = [max(0.0, float(hi - p)) for p, hi in zip(point_preds, q_hi)]
    if nonnegative:
        low_offsets = [min(float(max(0.0, p)), lo_o) for p, lo_o in zip(point_preds, low_offsets)]
    return low_offsets, high_offsets
