"""ML & Deep Learning Customer Lifetime Value (CLV) & churn estimation."""
import math
from pathlib import Path
import pickle
import numpy as np
import torch
import torch.nn as nn
import lightgbm as lgb
import xgboost as xgb

DEFAULT_CLV_MODEL_PATH = Path(__file__).resolve().parents[2] / 'artifacts' / 'ml' / 'lgbm_clv_model.pkl'


def build_clv_features(frequency, recency, T, monetary_value=None, recent_orders=None):
    """Build strictly causal tabular RFMT + recent-window features for ML/DL CLV models.

    Parameters
    ----------
    frequency : array-like of shape (N,) -- repeat purchase count (total_orders - 1 >= 0)
    recency   : array-like of shape (N,) -- span between first and last calibration purchase (days)
    T         : array-like of shape (N,) -- customer tenure from first purchase to cutoff (days > 0)
    monetary_value : optional array-like of shape (N,) -- historical mean order value
    recent_orders  : optional array-like of shape (N,) -- trailing recent-window order count
    """
    x = np.maximum(0.0, np.asarray(frequency, dtype=float))
    tx = np.maximum(0.0, np.asarray(recency, dtype=float))
    T_arr = np.maximum(1.0, np.asarray(T, dtype=float))
    tx = np.minimum(tx, T_arr)

    inactive = np.maximum(0.0, T_arr - tx)
    rec_ratio = tx / T_arr
    rate = (x + 1.0) / T_arr
    avg_gap = np.where(x >= 1.0, tx / np.maximum(x, 1.0), T_arr)
    gap_ratio = inactive / np.maximum(avg_gap, 1.0)
    is_repeat = (x >= 1.0).astype(float)

    if monetary_value is None:
        mon = np.zeros_like(x)
    else:
        mon = np.maximum(0.0, np.asarray(monetary_value, dtype=float))

    if recent_orders is None:
        rec_ord = (x + 1.0) * np.minimum(1.0, 90.0 / T_arr) * np.exp(-inactive / 120.0)
    else:
        rec_ord = np.maximum(0.0, np.asarray(recent_orders, dtype=float))

    feats = np.column_stack([
        x,
        tx,
        T_arr,
        inactive,
        rec_ratio,
        rate,
        avg_gap,
        gap_ratio,
        is_repeat,
        np.log1p(x),
        np.log1p(T_arr),
        np.log1p(mon),
        rec_ord,
    ])
    return np.asarray(feats, dtype=np.float32)


class LightGBMCLV:
    """Two-stage LightGBM CLV estimator: binary churn/activity classifier + L1 orders & spend regressors."""

    def __init__(self, n_estimators=120, learning_rate=0.05, num_leaves=31, seed=42):
        self.n_estimators = int(n_estimators)
        self.learning_rate = float(learning_rate)
        self.num_leaves = int(num_leaves)
        self.seed = int(seed)
        self.clf_ = None
        self.ord_reg_ = None
        self.mon_reg_ = None
        self.spend_reg_ = None
        self.constant_prob_ = None

    def fit(self, X, y_orders, y_monetary=None, y_spend=None):
        X = np.asarray(X, dtype=np.float32)
        y_ord = np.maximum(0.0, np.asarray(y_orders, dtype=float))
        y_act = (y_ord > 0.0).astype(int)

        if len(np.unique(y_act)) < 2:
            self.constant_prob_ = float(np.mean(y_act))
            self.clf_ = None
        else:
            self.constant_prob_ = None
            self.clf_ = lgb.LGBMClassifier(
                n_estimators=self.n_estimators,
                learning_rate=self.learning_rate,
                num_leaves=self.num_leaves,
                min_child_samples=15,
                subsample=0.85,
                colsample_bytree=0.9,
                random_state=self.seed,
                n_jobs=2,
                verbose=-1,
            )
            self.clf_.fit(X, y_act)

        self.ord_reg_ = lgb.LGBMRegressor(
            objective='regression_l1',
            n_estimators=self.n_estimators,
            learning_rate=self.learning_rate,
            num_leaves=self.num_leaves,
            min_child_samples=15,
            subsample=0.85,
            colsample_bytree=0.9,
            random_state=self.seed,
            n_jobs=2,
            verbose=-1,
        )
        self.ord_reg_.fit(X, y_ord)

        if y_monetary is not None:
            y_m = np.maximum(0.0, np.asarray(y_monetary, dtype=float))
            mask = y_m > 0.0
            if int(np.sum(mask)) >= 10:
                self.mon_reg_ = lgb.LGBMRegressor(
                    objective='regression_l1',
                    n_estimators=self.n_estimators,
                    learning_rate=self.learning_rate,
                    num_leaves=min(23, self.num_leaves),
                    min_child_samples=10,
                    random_state=self.seed,
                    n_jobs=2,
                    verbose=-1,
                )
                self.mon_reg_.fit(X[mask], y_m[mask])
        if y_spend is not None:
            y_sp = np.maximum(0.0, np.asarray(y_spend, dtype=float))
            self.spend_reg_ = lgb.LGBMRegressor(
                objective='regression_l1',
                n_estimators=self.n_estimators,
                learning_rate=self.learning_rate,
                num_leaves=self.num_leaves,
                min_child_samples=15,
                subsample=0.85,
                colsample_bytree=0.9,
                random_state=self.seed,
                n_jobs=2,
                verbose=-1,
            ).fit(X, y_sp)
        return self

    def predict(self, X):
        X = np.asarray(X, dtype=np.float32)
        if self.clf_ is not None:
            p_act = np.clip(self.clf_.predict_proba(X)[:, 1], 0.0, 1.0)
        else:
            p_act = np.full(len(X), float(self.constant_prob_ or 0.5), dtype=float)
        pred_ord = np.maximum(0.0, self.ord_reg_.predict(X))
        if self.mon_reg_ is not None:
            pred_mon = np.maximum(0.0, self.mon_reg_.predict(X))
        else:
            pred_mon = np.expm1(np.maximum(0.0, X[:, 11].astype(float)))
        return p_act, pred_ord, pred_mon

    def predict_total_spend(self, X):
        X = np.asarray(X, dtype=np.float32)
        if self.spend_reg_ is not None:
            return np.maximum(0.0, self.spend_reg_.predict(X))
        _, pred_ord, pred_mon = self.predict(X)
        return np.maximum(0.0, pred_ord * pred_mon)


class XGBoostCLV:
    """Two-stage XGBoost CLV estimator with logistic activity classifier & L1 order/monetary regressors."""

    def __init__(self, n_estimators=120, learning_rate=0.05, max_depth=4, seed=42):
        self.n_estimators = int(n_estimators)
        self.learning_rate = float(learning_rate)
        self.max_depth = int(max_depth)
        self.seed = int(seed)
        self.clf_ = None
        self.ord_reg_ = None
        self.mon_reg_ = None
        self.spend_reg_ = None
        self.constant_prob_ = None

    def fit(self, X, y_orders, y_monetary=None, y_spend=None):
        X = np.asarray(X, dtype=np.float32)
        y_ord = np.maximum(0.0, np.asarray(y_orders, dtype=float))
        y_act = (y_ord > 0.0).astype(int)

        if len(np.unique(y_act)) < 2:
            self.constant_prob_ = float(np.mean(y_act))
            self.clf_ = None
        else:
            self.constant_prob_ = None
            self.clf_ = xgb.XGBClassifier(
                n_estimators=self.n_estimators,
                learning_rate=self.learning_rate,
                max_depth=self.max_depth,
                subsample=0.85,
                colsample_bytree=0.9,
                eval_metric='logloss',
                random_state=self.seed,
                n_jobs=2,
                verbosity=0,
            )
            self.clf_.fit(X, y_act)

        self.ord_reg_ = xgb.XGBRegressor(
            objective='reg:absoluteerror',
            n_estimators=self.n_estimators,
            learning_rate=self.learning_rate,
            max_depth=self.max_depth,
            subsample=0.85,
            colsample_bytree=0.9,
            random_state=self.seed,
            n_jobs=2,
            verbosity=0,
        )
        self.ord_reg_.fit(X, y_ord)

        if y_monetary is not None:
            y_m = np.maximum(0.0, np.asarray(y_monetary, dtype=float))
            mask = y_m > 0.0
            if int(np.sum(mask)) >= 10:
                self.mon_reg_ = xgb.XGBRegressor(
                    objective='reg:absoluteerror',
                    n_estimators=self.n_estimators,
                    learning_rate=self.learning_rate,
                    max_depth=min(4, self.max_depth),
                    random_state=self.seed,
                    n_jobs=2,
                    verbosity=0,
                )
                self.mon_reg_.fit(X[mask], y_m[mask])
        if y_spend is not None:
            y_sp = np.maximum(0.0, np.asarray(y_spend, dtype=float))
            self.spend_reg_ = xgb.XGBRegressor(
                objective='reg:absoluteerror',
                n_estimators=self.n_estimators,
                learning_rate=self.learning_rate,
                max_depth=self.max_depth,
                subsample=0.85,
                colsample_bytree=0.9,
                random_state=self.seed,
                n_jobs=2,
                verbosity=0,
            ).fit(X, y_sp)
        return self

    def predict(self, X):
        X = np.asarray(X, dtype=np.float32)
        if self.clf_ is not None:
            p_act = np.clip(self.clf_.predict_proba(X)[:, 1], 0.0, 1.0)
        else:
            p_act = np.full(len(X), float(self.constant_prob_ or 0.5), dtype=float)
        pred_ord = np.maximum(0.0, self.ord_reg_.predict(X))
        if self.mon_reg_ is not None:
            pred_mon = np.maximum(0.0, self.mon_reg_.predict(X))
        else:
            pred_mon = np.expm1(np.maximum(0.0, X[:, 11].astype(float)))
        return p_act, pred_ord, pred_mon

    def predict_total_spend(self, X):
        X = np.asarray(X, dtype=np.float32)
        if self.spend_reg_ is not None:
            return np.maximum(0.0, self.spend_reg_.predict(X))
        _, pred_ord, pred_mon = self.predict(X)
        return np.maximum(0.0, pred_ord * pred_mon)


class _TabularResNetCLV(nn.Module):
    """Residual Tabular MLP (LayerNorm + SiLU + Skip Connection) for joint CLV heads."""

    def __init__(self, in_dim: int, hidden: int = 64):
        super().__init__()
        self.stem = nn.Sequential(
            nn.Linear(in_dim, hidden),
            nn.LayerNorm(hidden),
            nn.SiLU(),
        )
        self.block1 = nn.Sequential(
            nn.Linear(hidden, hidden),
            nn.LayerNorm(hidden),
            nn.SiLU(),
            nn.Dropout(0.1),
            nn.Linear(hidden, hidden),
            nn.LayerNorm(hidden),
        )
        self.act = nn.SiLU()
        self.prob_head = nn.Linear(hidden, 1)
        self.ord_head = nn.Linear(hidden, 1)
        self.mon_head = nn.Linear(hidden, 1)
        self.spend_head = nn.Linear(hidden, 1)

    def forward(self, x):
        h = self.stem(x)
        h = self.act(h + self.block1(h))
        logits = self.prob_head(h).squeeze(-1)
        orders = nn.functional.softplus(self.ord_head(h).squeeze(-1))
        log_mon = self.mon_head(h).squeeze(-1)
        log_spend = self.spend_head(h).squeeze(-1)
        return logits, orders, log_mon, log_spend


class PyTorchResNetCLV:
    """Multi-task PyTorch Tabular ResNet for joint churn probability, orders, and spend."""

    def __init__(self, hidden=64, epochs=35, lr=3e-3, batch_size=256, seed=42):
        self.hidden = int(hidden)
        self.epochs = int(epochs)
        self.lr = float(lr)
        self.batch_size = int(batch_size)
        self.seed = int(seed)
        self.net_ = None
        self.mean_ = None
        self.std_ = None
        self.has_spend_head_ = False

    def fit(self, X, y_orders, y_monetary=None, y_spend=None):
        torch.manual_seed(self.seed)
        np.random.seed(self.seed)
        X_arr = np.asarray(X, dtype=np.float32)
        self.mean_ = np.mean(X_arr, axis=0, keepdims=True)
        self.std_ = np.maximum(np.std(X_arr, axis=0, keepdims=True), 1e-4)
        X_norm = (X_arr - self.mean_) / self.std_

        y_ord = np.maximum(0.0, np.asarray(y_orders, dtype=np.float32))
        y_act = (y_ord > 0.0).astype(np.float32)
        y_mon = (
            np.log1p(np.maximum(0.0, np.asarray(y_monetary, dtype=np.float32)))
            if y_monetary is not None else np.maximum(0.0, X_arr[:, 11])
        )
        has_mon = (y_monetary is not None) and np.any(y_monetary > 0.0)
        mon_mask = (np.asarray(y_monetary) > 0.0).astype(np.float32) if has_mon else np.zeros(len(X_arr), dtype=np.float32)
        self.has_spend_head_ = y_spend is not None
        y_sp_log = (
            np.log1p(np.maximum(0.0, np.asarray(y_spend, dtype=np.float32)))
            if y_spend is not None else np.zeros(len(X_arr), dtype=np.float32)
        )

        self.net_ = _TabularResNetCLV(X_arr.shape[1], hidden=self.hidden)
        opt = torch.optim.AdamW(self.net_.parameters(), lr=self.lr, weight_decay=1e-4)
        bce = nn.BCEWithLogitsLoss()
        l1 = nn.L1Loss()

        ds = torch.utils.data.TensorDataset(
            torch.from_numpy(X_norm),
            torch.from_numpy(y_act),
            torch.from_numpy(y_ord),
            torch.from_numpy(y_mon),
            torch.from_numpy(mon_mask),
            torch.from_numpy(y_sp_log),
        )
        dl = torch.utils.data.DataLoader(ds, batch_size=min(self.batch_size, max(32, len(X_arr))), shuffle=True)

        self.net_.train()
        for _ in range(self.epochs):
            for xb, ab, ob, mb, mmb, spb in dl:
                opt.zero_grad()
                logits, pred_o, pred_lm, pred_ls = self.net_(xb)
                loss = bce(logits, ab) + 0.5 * l1(pred_o, ob)
                if torch.sum(mmb) > 0:
                    loss = loss + 0.25 * torch.sum(torch.abs(pred_lm - mb) * mmb) / torch.sum(mmb)
                if self.has_spend_head_:
                    loss = loss + 0.35 * l1(pred_ls, spb)
                loss.backward()
                torch.nn.utils.clip_grad_norm_(self.net_.parameters(), 1.0)
                opt.step()
        return self

    def predict(self, X):
        X_arr = np.asarray(X, dtype=np.float32)
        X_norm = (X_arr - self.mean_) / self.std_
        self.net_.eval()
        with torch.no_grad():
            logits, pred_o, pred_lm, _ = self.net_(torch.from_numpy(X_norm))
            probs = torch.sigmoid(logits).cpu().numpy()
            orders = pred_o.cpu().numpy()
            mon = np.expm1(np.clip(pred_lm.cpu().numpy(), 0.0, 22.0))
        return probs, orders, mon

    def predict_total_spend(self, X):
        X_arr = np.asarray(X, dtype=np.float32)
        if not self.has_spend_head_:
            _, orders, mon = self.predict(X_arr)
            return np.maximum(0.0, orders * mon)
        X_norm = (X_arr - self.mean_) / self.std_
        self.net_.eval()
        with torch.no_grad():
            _, _, _, pred_ls = self.net_(torch.from_numpy(X_norm))
            return np.expm1(np.clip(pred_ls.cpu().numpy(), 0.0, 22.0))


def fit_predict_snapshot_clv(frequency, recency, T, monetary_value, horizon_days=90.0):
    """Fit LightGBM CLV estimator on a live customer snapshot without future leakage.

    Uses domain renewal survival cues to label clear active vs dormant cohort anchors
    on a subsample (<= 4000 buyers), fits a regularized LightGBM probability + monetary
    regressor, and scores all buyers in < 80 ms.
    """
    freq = np.maximum(0.0, np.asarray(frequency, dtype=float))
    rec = np.maximum(0.0, np.asarray(recency, dtype=float))
    T_arr = np.maximum(1.0, np.asarray(T, dtype=float))
    mon = np.maximum(1.0, np.asarray(monetary_value, dtype=float))

    X = build_clv_features(freq, rec, T_arr, mon)
    n = len(X)
    if n >= 200 and DEFAULT_CLV_MODEL_PATH.exists():
        try:
            with open(DEFAULT_CLV_MODEL_PATH, 'rb') as f:
                bundle = pickle.load(f)
            mdl = bundle['model']
            if X.shape[1] == 13:
                p_ml, ord_ml, mon_ml = mdl.predict(X)
                inactive_all = np.maximum(0.0, T_arr - rec)
                avg_gap_all = np.where(freq >= 1.0, np.maximum(7.0, rec / np.maximum(freq, 1.0)), np.maximum(30.0, T_arr * 0.5))
                hazard_all = inactive_all / np.maximum(avg_gap_all, 14.0)
                p_prior = np.where(
                    freq >= 1.0,
                    np.exp(-0.55 * np.maximum(0.0, hazard_all - 0.5)) * np.exp(-inactive_all / 180.0),
                    np.exp(-inactive_all / 75.0) * 0.72,
                )
                p_alive = np.clip(0.75 * p_ml + 0.25 * p_prior, 0.005, 0.995)
                scale_h = float(horizon_days) / float(bundle.get('horizon_days', 90.0))
                pred_orders = np.maximum(0.0, ord_ml * scale_h)
                exp_monetary = np.maximum(1.0, 0.65 * mon_ml + 0.35 * mon)
                return {
                    'fitted': True,
                    'model_family': 'LightGBM-CLV (Trained 90d)',
                    'p_alive': p_alive,
                    'pred_orders_90d': pred_orders,
                    'expected_monetary': exp_monetary,
                    'clv_90d': np.maximum(0.0, pred_orders * exp_monetary),
                    'n_train_subsample': int(n),
                }
        except Exception:
            pass

    stride = max(1, n // 4000)
    X_sub = X[::stride]
    f_sub = freq[::stride]
    tx_sub = rec[::stride]
    T_sub = T_arr[::stride]
    m_sub = mon[::stride]

    inactive_sub = np.maximum(0.0, T_sub - tx_sub)
    avg_gap_sub = np.where(f_sub >= 1.0, np.maximum(7.0, tx_sub / np.maximum(f_sub, 1.0)), np.maximum(30.0, T_sub * 0.5))
    # Smooth hazard score combining inactivity relative to personal purchase cadence & overall recency
    hazard_ratio = inactive_sub / np.maximum(avg_gap_sub, 14.0)
    target_prob = np.where(
        f_sub >= 1.0,
        np.exp(-0.55 * np.maximum(0.0, hazard_ratio - 0.5)) * np.exp(-inactive_sub / 180.0),
        np.exp(-inactive_sub / 75.0) * 0.72,
    )
    target_prob = np.clip(target_prob, 0.01, 0.99)
    pseudo_orders = target_prob * ((f_sub + 0.5) / np.maximum(T_sub, 30.0)) * float(horizon_days)

    clf = lgb.LGBMClassifier(
        n_estimators=80,
        learning_rate=0.06,
        num_leaves=15,
        min_child_samples=8,
        subsample=0.85,
        random_state=42,
        n_jobs=2,
        verbose=-1,
    )
    y_bin = (target_prob >= 0.50).astype(int)
    if len(np.unique(y_bin)) >= 2:
        clf.fit(X_sub, y_bin)
        p_ml = np.clip(clf.predict_proba(X)[:, 1], 0.01, 0.99)
    else:
        p_ml = None

    # Direct full-population smooth hazard score blended cleanly with LightGBM classifier
    inactive_all = np.maximum(0.0, T_arr - rec)
    avg_gap_all = np.where(freq >= 1.0, np.maximum(7.0, rec / np.maximum(freq, 1.0)), np.maximum(30.0, T_arr * 0.5))
    hazard_all = inactive_all / np.maximum(avg_gap_all, 14.0)
    p_prior = np.where(
        freq >= 1.0,
        np.exp(-0.55 * np.maximum(0.0, hazard_all - 0.5)) * np.exp(-inactive_all / 180.0),
        np.exp(-inactive_all / 75.0) * 0.72,
    )
    p_alive = np.clip(0.55 * p_ml + 0.45 * p_prior if p_ml is not None else p_prior, 0.005, 0.995)

    ord_reg = lgb.LGBMRegressor(
        objective='regression_l1',
        n_estimators=80,
        learning_rate=0.06,
        num_leaves=15,
        min_child_samples=8,
        random_state=42,
        n_jobs=2,
        verbose=-1,
    )
    ord_reg.fit(X_sub, pseudo_orders)
    pred_orders = np.maximum(0.0, 0.7 * ord_reg.predict(X) + 0.3 * (
        p_alive * ((freq + 0.5) / np.maximum(T_arr, 30.0)) * float(horizon_days)
    ))

    rep_mask = (f_sub >= 1.0) & (m_sub > 0.0)
    if int(np.sum(rep_mask)) >= 8:
        mon_reg = lgb.LGBMRegressor(
            objective='regression_l1',
            n_estimators=70,
            learning_rate=0.06,
            num_leaves=15,
            min_child_samples=5,
            random_state=42,
            n_jobs=2,
            verbose=-1,
        )
        mon_reg.fit(X_sub[rep_mask], m_sub[rep_mask])
        exp_monetary = np.maximum(1.0, 0.65 * mon_reg.predict(X) + 0.35 * mon)
    else:
        exp_monetary = mon

    return {
        'fitted': True,
        'model_family': 'LightGBM-CLV',
        'p_alive': p_alive,
        'pred_orders_90d': pred_orders,
        'expected_monetary': exp_monetary,
        'clv_90d': np.maximum(0.0, pred_orders * exp_monetary),
        'n_train_subsample': int(len(X_sub)),
    }


def validate_ml_clv_holdout(customer_order_days, calibration_end, holdout_end, model_type='lgbm'):
    """Chronologically train an ML/DL CLV model on an internal cal-split and test on untouched holdout."""
    holdout_days = float((holdout_end - calibration_end).days)
    if holdout_days <= 0:
        raise ValueError('holdout_end must be strictly after calibration_end')

    cal_freq, cal_rec, cal_T, act_holdout = [], [], [], []
    # Also construct an internal sub-calibration cut strictly <= calibration_end - holdout_days for supervised training
    mid_cut_delta = max(30, min(90, int(holdout_days // 2) or 45))
    from datetime import timedelta
    mid_end = calibration_end - timedelta(days=mid_cut_delta)
    tr_freq, tr_rec, tr_T, tr_y = [], [], [], []

    for days in customer_order_days:
        cal_days = sorted({d for d in days if d <= calibration_end})
        if cal_days:
            T_i = float((calibration_end - cal_days[0]).days)
            if T_i > 0.0:
                x_i = float(len(cal_days) - 1)
                tx_i = float((cal_days[-1] - cal_days[0]).days) if x_i > 0 else 0.0
                hold_cnt = float(len({d for d in days if calibration_end < d <= holdout_end}))
                cal_freq.append(x_i)
                cal_rec.append(tx_i)
                cal_T.append(T_i)
                act_holdout.append(hold_cnt)

        sub_days = [d for d in cal_days if d <= mid_end]
        if sub_days:
            Ts = float((mid_end - sub_days[0]).days)
            if Ts > 0.0:
                xs = float(len(sub_days) - 1)
                txs = float((sub_days[-1] - sub_days[0]).days) if xs > 0 else 0.0
                ycnt = float(len([d for d in cal_days if mid_end < d <= calibration_end])) * (holdout_days / float(mid_cut_delta))
                tr_freq.append(xs)
                tr_rec.append(txs)
                tr_T.append(Ts)
                tr_y.append(ycnt)

    X_tr = build_clv_features(tr_freq, tr_rec, tr_T)
    X_ev = build_clv_features(cal_freq, cal_rec, cal_T)
    actual = np.asarray(act_holdout, dtype=float)

    if model_type == 'xgb':
        model = XGBoostCLV().fit(X_tr, tr_y)
    elif model_type == 'resnet':
        model = PyTorchResNetCLV(epochs=25).fit(X_tr, tr_y)
    else:
        model = LightGBMCLV().fit(X_tr, tr_y)

    p_alive, pred, _ = model.predict(X_ev)
    corr = float(np.corrcoef(actual, pred)[0, 1]) if np.std(actual) > 0 and np.std(pred) > 0 else 0.0
    total_actual = float(np.sum(actual))
    total_pred = float(np.sum(pred))
    agg_bias_pct = ((total_actual - total_pred) / total_actual * 100.0) if total_actual > 0 else 0.0
    mae = float(np.mean(np.abs(actual - pred)))
    order_idx = np.argsort(p_alive)
    q_size = max(1, len(order_idx) // 4)
    return {
        'model': model_type,
        'customers_evaluated': int(len(actual)),
        'holdout_days': int(holdout_days),
        'mae_purchases_per_customer': round(mae, 4),
        'pearson_correlation': round(corr, 4),
        'total_actual_holdout_purchases': int(round(total_actual)),
        'total_predicted_holdout_purchases': round(total_pred, 1),
        'aggregate_bias_pct': round(agg_bias_pct, 2),
        'bottom_quartile_p_alive_actual_mean': round(float(np.mean(actual[order_idx[:q_size]])), 3),
        'top_quartile_p_alive_actual_mean': round(float(np.mean(actual[order_idx[-q_size:]])), 3),
    }
