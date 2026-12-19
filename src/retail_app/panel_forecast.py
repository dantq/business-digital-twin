"""ML & Deep Learning global multi-SKU panel forecasting with causal censoring recovery."""
import math
import numpy as np
import lightgbm as lgb

from .ml_dl_forecast import (
    GlobalLightGBMQuantile,
    GlobalXGBoostQuantile,
    LightGBMCensoredImputer,
    PyTorchDLinearQuantile,
    PyTorchGRUQuantile,
    PyTorchMLPCensoredImputer,
    PyTorchPatchTSTQuantile,
    _causal_series_features,
    _impute_row_features,
)


def uncensor_stockout_series(sales, dates, stockout_hours, open_hours=16.0):
    """Causally reconstruct censored demand on stockout days via online LightGBM + prior.

    At day t with stockout_hours > 0, uses strictly past (0..t-1) in-stock clean
    observations to train a lightweight causal LightGBM imputer (falling back to
    causal same-weekday scaling on cold starts < 18 clean days). Guarantees
    recovered[t] >= observed[t], untouched clean days, and zero future leakage.
    """
    sales_arr = np.asarray(sales, dtype=float)
    oos_arr = np.asarray(stockout_hours, dtype=float)
    if len(sales_arr) != len(dates) or len(oos_arr) != len(dates):
        raise ValueError('sales, dates, and stockout_hours must have identical length')
    if np.any(sales_arr < 0) or np.any(~np.isfinite(sales_arr)):
        raise ValueError('sales must be finite and nonnegative')

    out = sales_arr.copy()
    clean_X = []
    clean_y = []
    in_stock_by_wd = {w: [] for w in range(7)}
    in_stock_all = []
    model_cache = None
    cached_clean_len = -1

    for t, (day, obs, oos) in enumerate(zip(dates, sales_arr, oos_arr)):
        wd = day.weekday()
        if oos > 0.0:
            open_frac = max(0.25, 1.0 - min(float(oos), open_hours) / max(open_hours, 1.0))
            scaled = obs / open_frac
            prior_hist = in_stock_by_wd[wd][-8:] or in_stock_all[-28:]
            prior = float(np.median(prior_hist)) if prior_hist else scaled

            if len(clean_y) >= 18:
                if model_cache is None or cached_clean_len != len(clean_y):
                    model_cache = lgb.LGBMRegressor(
                        objective='regression_l1',
                        n_estimators=30,
                        learning_rate=0.08,
                        num_leaves=10,
                        min_child_samples=4,
                        random_state=42,
                        n_jobs=1,
                        verbose=-1,
                    )
                    model_cache.fit(np.asarray(clean_X, dtype=float), np.asarray(clean_y, dtype=float))
                    cached_clean_len = len(clean_y)
                feat = _impute_row_features(out[:t], t, wd, obs, float(oos), open_hours=open_hours)
                ml_pred = float(model_cache.predict(np.asarray([feat], dtype=float))[0])
                out[t] = max(obs, ml_pred)
            else:
                if obs <= 0.0 or oos >= open_hours:
                    recon = prior
                else:
                    lam = min(0.85, float(oos) / max(open_hours, 1.0))
                    recon = (1.0 - lam) * scaled + lam * prior
                out[t] = max(obs, recon)
        else:
            if t >= 7:
                feat = _impute_row_features(out[:t], t, wd, obs, 0.0, open_hours=open_hours)
                clean_X.append(feat)
                clean_y.append(float(obs))
            in_stock_by_wd[wd].append(obs)
            in_stock_all.append(obs)
    return out


class GlobalPanelForecaster:
    """Unified multi-SKU panel wrapper dispatching to ML (LightGBM/XGBoost) or DL (PyTorch)."""

    def __init__(
        self,
        horizon=7,
        min_history=28,
        model_type='lgbm',
        use_recovered=False,
        imputer_type='lgbm',
        random_state=42,
    ):
        self.horizon = int(horizon)
        self.min_history = int(min_history)
        self.model_type = str(model_type)
        self.use_recovered = bool(use_recovered)
        self.imputer_type = str(imputer_type)
        self.random_state = int(random_state)
        self.imputer_ = None
        self.forecaster_ = self._make_forecaster()

    def _make_forecaster(self):
        if self.model_type == 'lgbm':
            return GlobalLightGBMQuantile(n_estimators=160, lr=0.05, use_recovered=self.use_recovered, seed=self.random_state)
        if self.model_type == 'xgb':
            return GlobalXGBoostQuantile(n_estimators=140, lr=0.06, use_recovered=self.use_recovered, seed=self.random_state)
        if self.model_type == 'dlinear':
            return PyTorchDLinearQuantile(lookback=self.min_history, horizon=self.horizon, epochs=24, seed=self.random_state)
        if self.model_type == 'patchtst':
            return PyTorchPatchTSTQuantile(lookback=self.min_history, horizon=self.horizon, epochs=24, seed=self.random_state)
        if self.model_type == 'gru':
            return PyTorchGRUQuantile(lookback=self.min_history, horizon=self.horizon, epochs=24, seed=self.random_state)
        raise ValueError(f'Unknown model_type: {self.model_type}')

    def _to_internal_series(self, series_list, fit_imputer=False):
        prepared = []
        for idx, s in enumerate(series_list):
            vals = np.asarray(s['values'], dtype=float)
            dates = list(s['dates'])
            wds = np.asarray([d.weekday() for d in dates], dtype=int)
            oos = np.asarray(s.get('stockout_hours') or np.zeros(len(vals)), dtype=float)
            rec = s.get('recovered_values')
            rec_arr = np.asarray(rec, dtype=float) if rec is not None else vals.copy()
            prepared.append({
                'series_id': s.get('series_id', f's_{idx}'),
                'values': vals,
                'recovered': rec_arr,
                'recovered_values': rec_arr,
                'weekdays': wds,
                'stockout_hours': oos,
                'dates': dates,
            })
        if self.use_recovered:
            if fit_imputer:
                self.imputer_ = (
                    PyTorchMLPCensoredImputer(seed=self.random_state)
                    if self.imputer_type == 'mlp'
                    else LightGBMCensoredImputer(seed=self.random_state)
                )
                self.imputer_.fit(prepared)
            if self.imputer_ is not None:
                for p in prepared:
                    imp = self.imputer_.impute_series(p['values'], p['weekdays'], p['stockout_hours'])
                    p['recovered'] = imp
                    p['recovered_values'] = imp
        return prepared

    def fit(self, series_list):
        prepared = self._to_internal_series(series_list, fit_imputer=self.use_recovered)
        if self.model_type in ('lgbm', 'xgb'):
            self.forecaster_.fit(prepared, horizon=self.horizon)
        else:
            self.forecaster_.fit(prepared, use_recovered=self.use_recovered)
        return self

    def predict(self, values, dates, horizon=None, stockout_hours=None, return_intervals=False):
        vals = np.asarray(values, dtype=float)
        oos = np.asarray(stockout_hours if stockout_hours is not None else np.zeros(len(vals)), dtype=float)
        wds = np.asarray([d.weekday() for d in dates], dtype=int)
        if self.use_recovered and self.imputer_ is not None:
            in_vals = self.imputer_.impute_series(vals, wds, oos)
        else:
            in_vals = vals
        hz = int(horizon or self.horizon)
        start_wd = (dates[-1].weekday() + 1) % 7
        if self.model_type in ('lgbm', 'xgb'):
            q50, q05, q95 = self.forecaster_.predict(in_vals, horizon=hz, start_weekday=start_wd)
        else:
            q50, q05, q95 = self.forecaster_.predict(in_vals, horizon=hz)
        if not return_intervals:
            return q50
        return q50, q05, q95


class HorizonAwareSingleSeriesForecaster:
    """Validation-weighted ML (LightGBM) + Deep Learning (PyTorch DLinear) blend."""

    def __init__(self, horizon=28, min_history=28, random_state=42):
        self.horizon = int(horizon)
        self.min_history = int(min_history)
        self.random_state = int(random_state)
        self.lgbm_ = GlobalPanelForecaster(
            horizon=self.horizon, min_history=self.min_history, model_type='lgbm', random_state=self.random_state,
        )
        self.dlinear_ = GlobalPanelForecaster(
            horizon=self.horizon, min_history=self.min_history, model_type='dlinear', random_state=self.random_state,
        )
        self.lgbm_weight_ = 0.5

    def fit(self, values, dates, validation_cuts=2):
        vals = np.asarray(values, dtype=float)
        dlist = list(dates)
        n = len(vals)
        if n >= self.min_history + (validation_cuts + 1) * self.horizon:
            lgb_errs, dl_errs = [], []
            for k in range(validation_cuts, 0, -1):
                cut = n - k * self.horizon
                if cut < self.min_history + self.horizon:
                    continue
                sub = [{'values': vals[:cut], 'dates': dlist[:cut]}]
                sub_l = GlobalPanelForecaster(
                    horizon=self.horizon, min_history=self.min_history, model_type='lgbm', random_state=self.random_state,
                ).fit(sub)
                sub_d = GlobalPanelForecaster(
                    horizon=self.horizon, min_history=self.min_history, model_type='dlinear', random_state=self.random_state,
                ).fit(sub)
                p_l = sub_l.predict(vals[:cut], dlist[:cut], horizon=self.horizon)
                p_d = sub_d.predict(vals[:cut], dlist[:cut], horizon=self.horizon)
                obs = vals[cut:cut + self.horizon]
                lgb_errs.append(float(np.mean(np.abs(obs - p_l))))
                dl_errs.append(float(np.mean(np.abs(obs - p_d))))
            if lgb_errs and dl_errs:
                ml = max(np.mean(lgb_errs), 1e-6)
                md = max(np.mean(dl_errs), 1e-6)
                wl = 1.0 / (ml ** 2)
                wd = 1.0 / (md ** 2)
                self.lgbm_weight_ = float(wl / (wl + wd))
        full = [{'values': vals, 'dates': dlist}]
        self.lgbm_.fit(full)
        self.dlinear_.fit(full)
        return self

    def predict(self, values, dates, return_intervals=False):
        vals = np.asarray(values, dtype=float)
        dlist = list(dates)
        p_l, lo_l, hi_l = self.lgbm_.predict(vals, dlist, horizon=self.horizon, return_intervals=True)
        p_d, lo_d, hi_d = self.dlinear_.predict(vals, dlist, horizon=self.horizon, return_intervals=True)
        w = self.lgbm_weight_
        blend = np.maximum(0.0, w * p_l + (1.0 - w) * p_d)
        if not return_intervals:
            return blend
        lo = np.minimum(blend, np.maximum(0.0, w * lo_l + (1.0 - w) * lo_d))
        hi = np.maximum(blend, w * hi_l + (1.0 - w) * hi_d)
        return blend, lo, hi
