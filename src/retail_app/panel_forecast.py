"""Global panel, horizon-aware, scale-invariant forecasting with stockout uncensoring and CQR."""
from datetime import timedelta
import math
import numpy as np
from sklearn.ensemble import HistGradientBoostingRegressor

from .calendar_signals import horizon_target_calendar
from .forecast_models import conformal_spread, forecast as stat_forecast, score as score_metrics


def uncensor_stockout_series(sales, dates, stockout_hours, open_hours=16.0):
    """Causally reconstruct latent demand on days affected by stockout censoring.

    Uses only strictly earlier (< t) in-stock observations of the same weekday
    as a Bayesian shrinkage prior blended with intraday open-hour scaling,
    guaranteeing uncensored_demand >= observed_sales and zero future leakage.
    """
    sales_arr = np.asarray(sales, dtype=float)
    oos_arr = np.asarray(stockout_hours, dtype=float)
    if len(sales_arr) != len(dates) or len(oos_arr) != len(dates):
        raise ValueError('sales, dates, and stockout_hours must have identical length')
    if np.any(sales_arr < 0) or np.any(~np.isfinite(sales_arr)):
        raise ValueError('sales must be finite and nonnegative')
    out = sales_arr.copy()
    in_stock_by_wd = {w: [] for w in range(7)}
    in_stock_all = []
    for t, (day, obs, oos) in enumerate(zip(dates, sales_arr, oos_arr)):
        wd = day.weekday()
        if oos > 0.0:
            open_frac = max(0.25, 1.0 - min(float(oos), open_hours) / max(open_hours, 1.0))
            scaled = obs / open_frac
            prior_hist = in_stock_by_wd[wd][-8:] or in_stock_all[-28:]
            if prior_hist:
                prior = float(np.median(prior_hist))
                if obs <= 0.0 or oos >= open_hours:
                    recon = prior
                else:
                    lam = min(0.85, float(oos) / max(open_hours, 1.0))
                    recon = (1.0 - lam) * scaled + lam * prior
            else:
                recon = scaled
            out[t] = max(obs, recon)
        else:
            in_stock_by_wd[wd].append(obs)
            in_stock_all.append(obs)
    return out


def _build_window_features(vals, dates, t, h, anchor_scale, stockout_flags=None):
    """Build strictly causal features at origin index t (observing 0..t-1) for target lead h >= 1."""
    L = anchor_scale
    w28 = vals[max(0, t - 28):t]
    w14 = vals[max(0, t - 14):t]
    w7 = vals[max(0, t - 7):t]
    mean_7 = float(np.mean(w7))
    mean_14 = float(np.mean(w14))
    mean_28 = float(np.mean(w28))
    std_7 = float(np.std(w7))
    std_28 = float(np.std(w28))
    zero_rate_28 = float(np.mean(w28 <= 0.0))

    # Lags strictly < t normalized by local causal scale L
    def lag(k):
        idx = t - k
        return float(vals[idx] / L) if idx >= 0 else 0.0

    # Most recent same-weekday indices strictly <= t-1 matching target index (t - 1 + h)
    wd_base = t - 7 + ((h - 1) % 7)
    wd_vals = [float(vals[wd_base - 7 * k]) for k in range(4) if (wd_base - 7 * k) >= 0]
    wd_last = wd_vals[0] / L if wd_vals else mean_7 / L
    wd_mean4 = float(np.mean(wd_vals)) / L if wd_vals else mean_28 / L
    if wd_vals:
        weights = np.asarray([0.55 ** i for i in range(len(wd_vals))], dtype=float)
        wd_weighted4 = float(np.sum(np.asarray(wd_vals) * weights) / np.sum(weights)) / L
    else:
        wd_weighted4 = mean_28 / L

    target_day = dates[t - 1] + timedelta(days=h)
    cal = horizon_target_calendar(target_day)
    momentum = (mean_7 - mean_28) / L
    oos_rate = float(np.mean(stockout_flags[max(0, t - 28):t] > 0.0)) if stockout_flags is not None else 0.0

    return [
        float(h),
        float((h - 1) // 7 + 1),
        math.log1p(L),
        mean_7 / L,
        mean_14 / L,
        mean_28 / L,
        std_7 / L,
        std_28 / L,
        momentum,
        zero_rate_28,
        lag(1),
        lag(2),
        lag(3),
        lag(7),
        lag(14),
        lag(21),
        lag(28),
        wd_last,
        wd_mean4,
        wd_weighted4,
        oos_rate,
        *cal,
    ]


class GlobalPanelForecaster:
    """Unified cross-series L1/Tweedie GBDT with causal scale normalization and CQR intervals."""

    def __init__(
        self,
        horizon=28,
        min_history=28,
        loss='absolute_error',
        max_iter=160,
        max_depth=6,
        learning_rate=0.05,
        min_samples_leaf=20,
        l2_regularization=1.0,
        max_origins_per_series=180,
        enable_cqr=True,
        strict_split_cqr=False,
        alpha=0.10,
        random_state=42,
    ):
        self.horizon = int(horizon)
        self.min_history = int(min_history)
        self.loss = loss
        self.max_iter = max_iter
        self.max_depth = max_depth
        self.learning_rate = learning_rate
        self.min_samples_leaf = min_samples_leaf
        self.l2_regularization = l2_regularization
        self.max_origins_per_series = max_origins_per_series
        self.enable_cqr = enable_cqr
        self.strict_split_cqr = bool(strict_split_cqr)
        self.alpha = float(alpha)
        self.random_state = int(random_state)
        self.point_model_ = None
        self.low_model_ = None
        self.high_model_ = None
        self.cqr_week_adjustments_ = {}

    def _causal_scale(self, vals, t):
        w28 = vals[max(0, t - 28):t]
        return max(float(np.mean(w28)), 0.5)

    def _collect_panel_rows(self, series_list):
        X_rows, y_ratio, weights, y_raw, lead_weeks, scales = [], [], [], [], [], []
        for item in series_list:
            vals = np.asarray(item['values'], dtype=float)
            dates = list(item['dates'])
            oos = np.asarray(item['stockout_hours'], dtype=float) if item.get('stockout_hours') is not None else None
            n = len(vals)
            if n < self.min_history + self.horizon:
                continue
            origins = list(range(self.min_history, n - self.horizon + 1))
            if len(origins) > self.max_origins_per_series:
                step = max(1, len(origins) // self.max_origins_per_series)
                origins = origins[::step]
                if origins[-1] != n - self.horizon:
                    origins.append(n - self.horizon)
            for t in origins:
                L = self._causal_scale(vals, t)
                for h in range(1, self.horizon + 1):
                    target_val = float(vals[t - 1 + h])
                    X_rows.append(_build_window_features(vals, dates, t, h, L, stockout_flags=oos))
                    y_ratio.append(target_val / L)
                    y_raw.append(target_val)
                    weights.append(L)
                    scales.append(L)
                    lead_weeks.append((h - 1) // 7 + 1)
        if not X_rows:
            raise ValueError('Insufficient panel history to construct any supervised origin')
        return (
            np.asarray(X_rows, dtype=np.float32),
            np.asarray(y_ratio, dtype=np.float32),
            np.asarray(weights, dtype=np.float32),
            np.asarray(y_raw, dtype=np.float32),
            np.asarray(lead_weeks, dtype=np.int32),
            np.asarray(scales, dtype=np.float32),
        )

    def _make_point_estimator(self):
        if self.loss == 'tweedie':
            from xgboost import XGBRegressor
            return XGBRegressor(
                objective='reg:tweedie',
                tweedie_variance_power=1.35,
                n_estimators=max(100, self.max_iter),
                max_depth=min(6, self.max_depth),
                learning_rate=self.learning_rate,
                reg_lambda=max(5.0, self.l2_regularization),
                subsample=0.85,
                colsample_bytree=0.85,
                tree_method='hist',
                n_jobs=2,
                random_state=self.random_state,
            )
        return HistGradientBoostingRegressor(
            loss='absolute_error' if self.loss not in ('squared_error', 'poisson') else self.loss,
            max_iter=self.max_iter,
            max_depth=self.max_depth,
            learning_rate=self.learning_rate,
            min_samples_leaf=self.min_samples_leaf,
            l2_regularization=self.l2_regularization,
            random_state=self.random_state,
        )

    def fit(self, series_list):
        """Fit global point forecaster (and optional CQR interval models) on series_list."""
        # Split strictly chronologically inside each series for CQR quantile calibration
        if self.enable_cqr:
            train_sub, cal_raw = [], []
            for item in series_list:
                vals = np.asarray(item['values'], dtype=float)
                dates = list(item['dates'])
                n = len(vals)
                if n >= self.min_history + 2 * self.horizon:
                    cut = n - self.horizon
                    train_sub.append({
                        'values': vals[:cut],
                        'dates': dates[:cut],
                        'stockout_hours': item['stockout_hours'][:cut] if item.get('stockout_hours') is not None else None,
                    })
                    cal_raw.append((item, cut))
                else:
                    train_sub.append(item)
            if cal_raw:
                Xc, yc_ratio, wc, _, _, _ = self._collect_panel_rows(train_sub)
                q_low_est = HistGradientBoostingRegressor(
                    loss='quantile', quantile=self.alpha / 2.0,
                    max_iter=min(120, self.max_iter), max_depth=self.max_depth,
                    learning_rate=self.learning_rate, min_samples_leaf=self.min_samples_leaf,
                    random_state=self.random_state,
                ).fit(Xc, yc_ratio, sample_weight=wc)
                q_high_est = HistGradientBoostingRegressor(
                    loss='quantile', quantile=1.0 - self.alpha / 2.0,
                    max_iter=min(120, self.max_iter), max_depth=self.max_depth,
                    learning_rate=self.learning_rate, min_samples_leaf=self.min_samples_leaf,
                    random_state=self.random_state,
                ).fit(Xc, yc_ratio, sample_weight=wc)
                scores_by_week = {}
                for item, cut in cal_raw:
                    vals = np.asarray(item['values'], dtype=float)
                    dates = list(item['dates'])
                    oos = np.asarray(item['stockout_hours'], dtype=float) if item.get('stockout_hours') is not None else None
                    L = self._causal_scale(vals, cut)
                    X_cal = np.asarray(
                        [_build_window_features(vals, dates, cut, h, L, stockout_flags=oos)
                         for h in range(1, self.horizon + 1)],
                        dtype=np.float32,
                    )
                    ql = q_low_est.predict(X_cal) * L
                    qh = q_high_est.predict(X_cal) * L
                    for h in range(1, self.horizon + 1):
                        y_true = float(vals[cut - 1 + h])
                        e = max(float(ql[h - 1]) - y_true, y_true - float(qh[h - 1]))
                        scores_by_week.setdefault((h - 1) // 7 + 1, []).append(e / L)
                self.cqr_week_adjustments_ = {}
                for wk, sc in sorted(scores_by_week.items()):
                    ordered = sorted(sc)
                    rank = min(len(ordered), max(1, math.ceil((len(ordered) + 1) * (1.0 - self.alpha))))
                    self.cqr_week_adjustments_[wk] = float(ordered[rank - 1])

        X, y_ratio, w, _, _, _ = self._collect_panel_rows(series_list)
        self.point_model_ = self._make_point_estimator()
        self.point_model_.fit(X, y_ratio, sample_weight=w)
        if self.enable_cqr:
            if self.strict_split_cqr and cal_raw:
                self.low_model_ = q_low_est
                self.high_model_ = q_high_est
            else:
                self.low_model_ = HistGradientBoostingRegressor(
                    loss='quantile', quantile=self.alpha / 2.0,
                    max_iter=min(120, self.max_iter), max_depth=self.max_depth,
                    learning_rate=self.learning_rate, min_samples_leaf=self.min_samples_leaf,
                    random_state=self.random_state,
                ).fit(X, y_ratio, sample_weight=w)
                self.high_model_ = HistGradientBoostingRegressor(
                    loss='quantile', quantile=1.0 - self.alpha / 2.0,
                    max_iter=min(120, self.max_iter), max_depth=self.max_depth,
                    learning_rate=self.learning_rate, min_samples_leaf=self.min_samples_leaf,
                    random_state=self.random_state,
                ).fit(X, y_ratio, sample_weight=w)
        return self

    def predict(self, values, dates, horizon=None, stockout_hours=None, return_intervals=False):
        """Predict next `horizon` days strictly from observed `values` and `dates`."""
        if self.point_model_ is None:
            raise RuntimeError('GlobalPanelForecaster must be fitted before predict()')
        vals = np.asarray(values, dtype=float)
        date_list = list(dates)
        oos = np.asarray(stockout_hours, dtype=float) if stockout_hours is not None else None
        hz = int(horizon or self.horizon)
        t = len(vals)
        L = self._causal_scale(vals, t)
        X_pred = np.asarray(
            [_build_window_features(vals, date_list, t, h, L, stockout_flags=oos)
             for h in range(1, hz + 1)],
            dtype=np.float32,
        )
        point = np.maximum(0.0, self.point_model_.predict(X_pred) * L)
        if not return_intervals:
            return point
        if self.low_model_ is not None and self.high_model_ is not None:
            low_raw = self.low_model_.predict(X_pred) * L
            high_raw = self.high_model_.predict(X_pred) * L
            low = np.empty(hz, dtype=float)
            high = np.empty(hz, dtype=float)
            for h in range(1, hz + 1):
                adj = self.cqr_week_adjustments_.get((h - 1) // 7 + 1, 0.0) * L
                lo = max(0.0, float(low_raw[h - 1]) - adj)
                hi = max(float(point[h - 1]), float(high_raw[h - 1]) + adj)
                low[h - 1] = min(lo, float(point[h - 1]))
                high[h - 1] = max(hi, float(point[h - 1]))
            return point, low, high
        return point, point.copy(), point.copy()


class HorizonAwareSingleSeriesForecaster:
    """Horizon-aware L1-GBDT + Auto-ETS validation-weighted blend for aggregate chain series."""

    def __init__(self, horizon=28, min_history=56, random_state=42):
        self.horizon = int(horizon)
        self.min_history = int(min_history)
        self.random_state = int(random_state)
        self.panel_ = GlobalPanelForecaster(
            horizon=self.horizon,
            min_history=self.min_history,
            loss='absolute_error',
            max_iter=180,
            max_depth=5,
            learning_rate=0.04,
            min_samples_leaf=25,
            max_origins_per_series=360,
            enable_cqr=True,
            random_state=self.random_state,
        )
        self.gbdt_weight_ = 0.5

    def fit(self, values, dates, validation_cuts=3):
        vals = np.asarray(values, dtype=float)
        dlist = list(dates)
        n = len(vals)
        if n >= self.min_history + (validation_cuts + 1) * self.horizon:
            gbdt_errs, ets_errs = [], []
            for k in range(validation_cuts, 0, -1):
                cut = n - k * self.horizon
                if cut < self.min_history + self.horizon:
                    continue
                sub_panel = GlobalPanelForecaster(
                    horizon=self.horizon, min_history=self.min_history,
                    loss='absolute_error', max_iter=140, max_depth=5,
                    learning_rate=0.04, min_samples_leaf=20,
                    max_origins_per_series=240, enable_cqr=False,
                    random_state=self.random_state,
                ).fit([{'values': vals[:cut], 'dates': dlist[:cut]}])
                p_gbdt = sub_panel.predict(vals[:cut], dlist[:cut], horizon=self.horizon)
                hist = list(zip(dlist[:cut], vals[:cut]))
                future_days = dlist[cut:cut + self.horizon]
                p_ets = np.asarray(stat_forecast(hist, future_days, 'auto_ets_damped'), dtype=float)
                obs = vals[cut:cut + self.horizon]
                gbdt_errs.append(float(np.mean(np.abs(obs - p_gbdt))))
                ets_errs.append(float(np.mean(np.abs(obs - p_ets))))
            if gbdt_errs and ets_errs:
                m_g = max(np.mean(gbdt_errs), 1e-6)
                m_e = max(np.mean(ets_errs), 1e-6)
                w_g = 1.0 / (m_g ** 2)
                w_e = 1.0 / (m_e ** 2)
                self.gbdt_weight_ = float(w_g / (w_g + w_e))
        self.panel_.fit([{'values': vals, 'dates': dlist}])
        return self

    def predict(self, values, dates, return_intervals=False):
        vals = np.asarray(values, dtype=float)
        dlist = list(dates)
        future_days = [dlist[-1] + timedelta(days=i) for i in range(1, self.horizon + 1)]
        p_gbdt, lo_gbdt, hi_gbdt = self.panel_.predict(vals, dlist, horizon=self.horizon, return_intervals=True)
        p_ets = np.asarray(stat_forecast(list(zip(dlist, vals)), future_days, 'auto_ets_damped'), dtype=float)
        blend = np.maximum(0.0, self.gbdt_weight_ * p_gbdt + (1.0 - self.gbdt_weight_) * p_ets)
        if not return_intervals:
            return blend
        shift = blend - p_gbdt
        return blend, np.maximum(0.0, lo_gbdt + shift), np.maximum(blend, hi_gbdt + shift)
