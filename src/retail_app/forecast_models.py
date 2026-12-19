"""ML & Deep Learning forecasting engine with Direct Pinball Quantile intervals."""
from datetime import timedelta
from math import ceil, isfinite, sqrt
from statistics import mean

from .ml_dl_forecast import (
    fit_predict_lgbm_quantile_bounds,
    fit_predict_ml_dl_single,
    pinball_loss,
    winkler_score,
)

MODELS = (
    'naive_7d',
    'lgbm_l1',
    'xgb_l1',
    'dlinear_torch',
    'gru_torch',
)


def _validated_history(history):
    try:
        rows = [(day, float(value)) for day, value in history]
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError('History must contain (day, finite numeric value) pairs') from exc
    if any(not hasattr(day, 'weekday') for day, _ in rows):
        raise ValueError('History days must be date-like')
    if any(not isfinite(value) for _, value in rows):
        raise ValueError('History contains a non-finite value')
    if any(right[0] <= left[0] for left, right in zip(rows, rows[1:])):
        raise ValueError('History days must be strictly increasing without duplicates')
    return rows


def forecast(history, days, model, nonnegative=True):
    """Forecast future `days` using a single ML, DL, or 7-day seasonal baseline model."""
    if model not in MODELS:
        raise ValueError(model)
    history = _validated_history(history)
    if not history:
        return [0.0 for _ in days]
    hist_vals = [v for _, v in history]
    weekdays = [d.weekday() for d, _ in history]
    future_weekdays = [d.weekday() for d in days]
    months = [getattr(d, 'month', 1) for d, _ in history]
    future_months = [getattr(d, 'month', 1) for d in days]
    return fit_predict_ml_dl_single(
        hist_vals,
        weekdays,
        future_weekdays,
        model_name=model,
        nonnegative=nonnegative,
        months=months,
        future_months=future_months,
    )


def score(actual, predicted):
    """Compute core deterministic point-forecast error metrics."""
    try:
        actual = [float(value) for value in actual]
        predicted = [float(value) for value in predicted]
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError('Actuals and predictions must be finite numeric sequences') from exc
    if not actual or len(actual) != len(predicted):
        raise ValueError('Actuals and predictions must be non-empty and have equal lengths')
    if not all(isfinite(value) for value in (*actual, *predicted)):
        raise ValueError('Actuals and predictions contain a non-finite value')
    errors = [abs(a - p) for a, p in zip(actual, predicted)]
    signed = [a - p for a, p in zip(actual, predicted)]
    denominator = sum(abs(a) for a in actual)
    smape_terms = [
        2.0 * abs(a - p) / (abs(a) + abs(p)) if (abs(a) + abs(p)) > 0 else 0.0
        for a, p in zip(actual, predicted)
    ]
    return dict(
        mae=mean(errors),
        rmse=sqrt(mean(e * e for e in errors)),
        wape=sum(errors) / denominator if denominator else None,
        smape=mean(smape_terms),
        bias_pct=(sum(signed) / denominator) * 100.0 if denominator else None,
    )


def _quantile_value(ordered_vals, q):
    n = len(ordered_vals)
    if n == 0:
        return 0.0
    if n == 1:
        return float(ordered_vals[0])
    pos = max(0.0, min(float(n - 1), q * (n - 1)))
    lo = int(pos)
    hi = min(n - 1, lo + 1)
    frac = pos - lo
    return float(ordered_vals[lo] * (1.0 - frac) + ordered_vals[hi] * frac)


def quantile_interval_offsets(signed_residuals, low_q=0.05, high_q=0.95):
    """Compute asymmetric (low, high) Pinball residual offsets at [q05, q95]."""
    if not signed_residuals:
        return None, None
    ordered = sorted(float(r) for r in signed_residuals)
    q_lo = _quantile_value(ordered, low_q)
    q_hi = _quantile_value(ordered, high_q)
    lower_offset = max(0.0, -q_lo)
    upper_offset = max(0.0, q_hi)
    return lower_offset, upper_offset


def monotonic_lead_spreads(spread_by_week):
    """Ensure predictive quantile half-widths/offsets are non-decreasing over horizon weeks."""
    out = []
    running = None
    for s in spread_by_week:
        if s is None:
            out.append(running)
        else:
            running = s if running is None else max(running, s)
            out.append(running)
    return out


def _ensemble_weights_from_ranking(ranking):
    """Build inverse-squared-MAE weights over top-3 base ML/DL models from validation."""
    top = sorted(ranking, key=lambda r: r['mae'])[:3]
    if not top:
        return []
    if top[0]['mae'] <= 1e-12:
        return [(top[0]['model'], 1.0)]
    raw = [(r['model'], 1.0 / ((r['mae'] + 1e-9) ** 2)) for r in top]
    total = sum(w for _, w in raw)
    return [(m, w / total) for m, w in raw]


def _predict_ensemble(history, days, weights, nonnegative):
    if not weights:
        return [0.0 for _ in days]
    out = [0.0 for _ in days]
    for model, weight in weights:
        vals = forecast(history, days, model, nonnegative=nonnegative)
        for i, v in enumerate(vals):
            clipped = max(0.0, v) if nonnegative else v
            out[i] += weight * clipped
    return out


def forecast_evaluated(history, days, evaluation_result, nonnegative=True):
    """Predict future days using the winner returned by evaluate() (single or ml_dl_ensemble)."""
    model = evaluation_result['model']
    if model == 'ml_dl_ensemble' and evaluation_result.get('ensemble_weights'):
        return _predict_ensemble(history, days, evaluation_result['ensemble_weights'], nonnegative)
    return forecast(history, days, model, nonnegative=nonnegative)


def evaluate(history, horizon=28, nonnegative=True):
    """Validate ML & DL forecasters on rolling historical folds, then test once on untouched holdout.

    Uncertainty intervals use Direct Pinball Quantile offsets ([q05, q95]) blended with
    LightGBM quantile regression bounds when validation residuals are non-degenerate, and
    scored by Winkler-90 and Pinball loss.
    """
    history = _validated_history(history)
    if not isinstance(horizon, int) or horizon < 1:
        raise ValueError('Horizon must be a positive integer')

    def run(train, days, model):
        return forecast(train, days, model, nonnegative=nonnegative)

    selected = 'naive_7d'
    ens_weights = []
    ranking = []
    validation_errors, validation_week_errors, validation_week_signed = {}, {}, {}
    errors = []
    predicted = []
    actual = []
    metrics = dict(
        training_days=len(history),
        holdout_days=0,
        mae=None,
        rmse=None,
        wape=None,
        naive_wape=None,
        selection_folds=0,
        status='insufficient_history',
        evaluation_horizon=horizon,
    )

    if len(history) >= 56 + 2 * horizon:
        development = history[:-horizon]
        base_cuts = [len(development) - i * horizon for i in range(1, 4)]
        if horizon == 28 and len(development) >= 400:
            base_cuts.extend([len(development) - 6 * horizon, len(development) - 364])
        cuts = sorted({c for c in base_cuts if c >= 56})
        fold_preds_by_model = {}
        fold_actual = []
        for cut in cuts:
            test_slice = development[cut:cut + horizon]
            fold_actual.extend(v for _, v in test_slice)

        for model in MODELS:
            predicted_folds = []
            weekly_errors = [[] for _ in range((horizon + 6) // 7)]
            weekly_signed = [[] for _ in range((horizon + 6) // 7)]
            for cut in cuts:
                test_slice = development[cut:cut + horizon]
                fold_predictions = run(development[:cut], [d for d, _ in test_slice], model)
                predicted_folds.extend(fold_predictions)
                for lead, ((_, observed), prediction) in enumerate(zip(test_slice, fold_predictions)):
                    weekly_errors[lead // 7].append(abs(observed - prediction))
                    weekly_signed[lead // 7].append(observed - prediction)
            fold_preds_by_model[model] = predicted_folds
            validation_errors[model] = [abs(a - p) for a, p in zip(fold_actual, predicted_folds)]
            validation_week_errors[model] = weekly_errors
            validation_week_signed[model] = weekly_signed
            ranking.append(dict(model=model, **score(fold_actual, predicted_folds)))

        ens_weights = _ensemble_weights_from_ranking(ranking)
        if len(ens_weights) > 1:
            ens_folds = [0.0] * len(fold_actual)
            for model, weight in ens_weights:
                for i, p in enumerate(fold_preds_by_model[model]):
                    ens_folds[i] += weight * p
            n_weeks = (horizon + 6) // 7
            ens_weekly_err = [[] for _ in range(n_weeks)]
            ens_weekly_sig = [[] for _ in range(n_weeks)]
            idx = 0
            for cut in cuts:
                test_len = len(development[cut:cut + horizon])
                for lead in range(test_len):
                    diff = fold_actual[idx] - ens_folds[idx]
                    ens_weekly_err[lead // 7].append(abs(diff))
                    ens_weekly_sig[lead // 7].append(diff)
                    idx += 1
            validation_errors['ml_dl_ensemble'] = [abs(a - p) for a, p in zip(fold_actual, ens_folds)]
            validation_week_errors['ml_dl_ensemble'] = ens_weekly_err
            validation_week_signed['ml_dl_ensemble'] = ens_weekly_sig
            ranking.append(dict(model='ml_dl_ensemble', **score(fold_actual, ens_folds)))

        ranking.sort(key=lambda r: r['mae'])
        selected = ranking[0]['model']
        train, test_slice = history[:-horizon], history[-horizon:]
        actual = [v for _, v in test_slice]
        days = [d for d, _ in test_slice]
        if selected == 'ml_dl_ensemble':
            predicted = _predict_ensemble(train, days, ens_weights, nonnegative)
        else:
            predicted = run(train, days, selected)
        errors = [abs(a - p) for a, p in zip(actual, predicted)]
        metrics.update(
            score(actual, predicted),
            holdout_days=horizon,
            naive_wape=score(actual, run(train, days, 'naive_7d'))['wape'],
            selection_folds=len(cuts),
            status='evaluated',
            holdout_start=str(days[0]),
            holdout_end=str(days[-1]),
            ensemble_components=[{'model': m, 'weight': round(w, 4)} for m, w in ens_weights],
        )

    metrics['selected_model'] = selected
    future = [history[-1][0] + timedelta(days=i) for i in range(1, horizon + 1)] if history else []

    calibration_errors = validation_errors.get(selected, [])
    calibration_week_errors = validation_week_errors.get(selected, [])
    calibration_week_signed = validation_week_signed.get(selected, [])

    alpha = 0.10
    n_weeks = (horizon + 6) // 7
    raw_asym = [quantile_interval_offsets(s_errs, low_q=0.05, high_q=0.95) for s_errs in calibration_week_signed]

    # Blend with direct LightGBM quantile regression offsets only when residuals are non-zero
    if (
        raw_asym
        and len(history) >= 56 + 2 * horizon
        and any(e > 1e-9 for e in calibration_errors)
    ):
        train_vals = [v for _, v in history[:-horizon]]
        train_wds = [d.weekday() for d, _ in history[:-horizon]]
        test_wds = [d.weekday() for d, _ in history[-horizon:]]
        lgbm_lo, lgbm_hi = fit_predict_lgbm_quantile_bounds(
            train_vals, train_wds, test_wds, predicted, nonnegative=nonnegative,
        )
        for wk in range(n_weeks):
            lo_w = raw_asym[wk][0] or 0.0
            hi_w = raw_asym[wk][1] or 0.0
            sl_lo = lgbm_lo[wk * 7:(wk + 1) * 7]
            sl_hi = lgbm_hi[wk * 7:(wk + 1) * 7]
            mean_lgbm_lo = mean(sl_lo) if sl_lo else lo_w
            mean_lgbm_hi = mean(sl_hi) if sl_hi else hi_w
            raw_asym[wk] = (
                0.5 * lo_w + 0.5 * mean_lgbm_lo,
                0.5 * hi_w + 0.5 * mean_lgbm_hi,
            )

    mono_low_by_week = monotonic_lead_spreads([pair[0] for pair in raw_asym]) if raw_asym else []
    mono_high_by_week = monotonic_lead_spreads([pair[1] for pair in raw_asym]) if raw_asym else []
    spread_by_week = [
        ((lo + hi) / 2.0 if (lo is not None and hi is not None) else None)
        for lo, hi in zip(mono_low_by_week, mono_high_by_week)
    ]
    overall_lo, overall_hi = quantile_interval_offsets(
        [sr for wk in calibration_week_signed for sr in wk],
        low_q=0.05,
        high_q=0.95,
    )
    spread = ((overall_lo + overall_hi) / 2.0) if (overall_lo is not None and overall_hi is not None) else None
    if spread_by_week and any(s is not None for s in spread_by_week):
        valid_wk = [s for s in spread_by_week if s is not None]
        spread = mean(valid_wk)

    lead_spreads = (
        [spread_by_week[lead // 7] for lead in range(horizon)]
        if spread_by_week else [spread] * horizon
    )
    lead_low_spreads = (
        [mono_low_by_week[lead // 7] for lead in range(horizon)]
        if mono_low_by_week else [spread] * horizon
    )
    lead_high_spreads = (
        [mono_high_by_week[lead // 7] for lead in range(horizon)]
        if mono_high_by_week else [spread] * horizon
    )

    signed_holdout = [a - p for a, p in zip(actual, predicted)]
    interval_by_week = []
    covered_asym = []
    pred_low_all = []
    pred_high_all = []
    for week_index, start in enumerate(range(0, horizon, 7)):
        week_spread = spread_by_week[week_index] if week_index < len(spread_by_week) else spread
        week_low = mono_low_by_week[week_index] if week_index < len(mono_low_by_week) else week_spread
        week_high = mono_high_by_week[week_index] if week_index < len(mono_high_by_week) else week_spread
        week_holdout_errors = errors[start:start + 7]
        week_signed = signed_holdout[start:start + 7]
        week_preds = predicted[start:start + 7]
        for p in week_preds:
            lo_val = p - (week_low or 0.0)
            if nonnegative:
                lo_val = max(0.0, lo_val)
            pred_low_all.append(lo_val)
            pred_high_all.append(p + (week_high or 0.0))
        asym_cov = (
            sum((-week_low) <= sr <= week_high for sr in week_signed) / len(week_signed)
            if week_low is not None and week_high is not None and week_signed else None
        )
        if asym_cov is not None:
            covered_asym.extend((-week_low) <= sr <= week_high for sr in week_signed)
        interval_by_week.append(dict(
            lead_week=week_index + 1,
            calibration_observations=len(calibration_week_errors[week_index])
            if week_index < len(calibration_week_errors) else 0,
            holdout_days=len(week_holdout_errors),
            half_width=week_spread,
            lower_offset=week_low,
            upper_offset=week_high,
            holdout_coverage=asym_cov,
            asym_holdout_coverage=asym_cov,
        ))

    q90_cov = sum(covered_asym) / len(covered_asym) if covered_asym else None
    p05_val = pinball_loss(actual, pred_low_all, 0.05) if actual and pred_low_all else None
    p95_val = pinball_loss(actual, pred_high_all, 0.95) if actual and pred_high_all else None
    w90_val = winkler_score(actual, pred_low_all, pred_high_all, alpha=alpha) if actual and pred_low_all else None
    metrics.update(
        interval_nominal_coverage=1.0 - alpha,
        interval_calibration_observations=len(calibration_errors),
        holdout_interval_coverage=q90_cov,
        asym_holdout_interval_coverage=q90_cov,
        quantile_coverage_90=q90_cov,
        pinball_q05=p05_val,
        pinball_q95=p95_val,
        mean_pinball_loss=((p05_val + p95_val) / 2.0) if (p05_val is not None and p95_val is not None) else None,
        winkler_90=w90_val,
        holdout_interval_days=len(covered_asym),
        interval_by_lead_week=interval_by_week,
    )

    if selected == 'ml_dl_ensemble':
        final_values = _predict_ensemble(history, future, ens_weights, nonnegative)
    else:
        final_values = run(history, future, selected)

    return dict(
        model=selected,
        metrics=metrics,
        candidates=ranking,
        spread=spread,
        spread_by_week=spread_by_week,
        lead_spreads=lead_spreads,
        lead_low_spreads=lead_low_spreads,
        lead_high_spreads=lead_high_spreads,
        ensemble_weights=ens_weights,
        values=final_values,
        days=future,
    )
