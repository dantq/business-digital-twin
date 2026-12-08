"""Dependency-free statistical forecasters with chronological selection, ensembles, and conformal ACI."""
from datetime import timedelta
from math import ceil, sqrt, isfinite
from statistics import mean

MODELS = (
    'seasonal_naive',
    'weekday_mean',
    'weighted_weekday',
    'weekday_trend',
    'holt_winters_damped',
    'seasonal_yoy_weekday',
    'auto_ets_damped',
    'croston_sba',
    'monthday_hybrid',
)


def _seasonal_yoy_weekday(history, days):
    """Weekday average adjusted by historical month-of-year seasonality from past full years."""
    if len(history) < 400:
        return forecast(history, days, 'weekday_mean')
    by_ym = {}
    for dt, val in history:
        by_ym.setdefault((dt.year, dt.month), []).append(val)
    month_avg = {ym: mean(vs) for ym, vs in by_ym.items() if len(vs) >= 20}
    year_totals = {}
    for (year, _month), avg in month_avg.items():
        year_totals.setdefault(year, []).append(avg)
    full_years = {year: mean(vs) for year, vs in year_totals.items() if len(vs) == 12 and mean(vs) > 0}
    if not full_years:
        return forecast(history, days, 'weekday_mean')
    month_idx = {}
    for month in range(1, 13):
        ratios = [month_avg[(year, month)] / full_years[year] for year in full_years if (year, month) in month_avg]
        month_idx[month] = mean(ratios) if ratios else 1.0
    recent = history[-56:]
    deseasoned_all = [v / (month_idx.get(dt.month, 1.0) or 1.0) for dt, v in recent]
    fallback_base = mean(deseasoned_all)
    preds = []
    for day in days:
        wd = [v / (month_idx.get(dt.month, 1.0) or 1.0) for dt, v in recent if dt.weekday() == day.weekday()]
        base = mean(wd) if wd else fallback_base
        preds.append(base * month_idx.get(day.month, 1.0))
    return preds


def _fit_run_ets(vals, dates, days, alpha, beta, gamma, phi, multiplicative):
    """Run one damped-trend 7-day ETS filter over vals and return (in_sample_mae, preds)."""
    n = len(vals)
    level = mean(vals[:7])
    if multiplicative:
        level = max(level, 1e-6)
    trend = (mean(vals[7:14]) - level) / 7.0
    season = [1.0] * 7 if multiplicative else [0.0] * 7
    for i in range(7):
        s_idx = dates[i].weekday()
        if multiplicative:
            season[s_idx] = max(0.1, min(10.0, vals[i] / level))
        else:
            season[s_idx] = vals[i] - level
    mae_sum = 0.0
    for i in range(7, n):
        s_idx = dates[i].weekday()
        if multiplicative:
            yhat = (level + phi * trend) * season[s_idx]
            mae_sum += abs(vals[i] - yhat)
            prev_level = level
            s_safe = max(season[s_idx], 1e-6)
            level = max(1e-6, alpha * (vals[i] / s_safe) + (1.0 - alpha) * (level + phi * trend))
            trend = beta * (level - prev_level) + (1.0 - beta) * (phi * trend)
            season[s_idx] = max(0.1, min(10.0, gamma * (vals[i] / level) + (1.0 - gamma) * season[s_idx]))
        else:
            yhat = level + phi * trend + season[s_idx]
            mae_sum += abs(vals[i] - yhat)
            prev_level = level
            level = alpha * (vals[i] - season[s_idx]) + (1.0 - alpha) * (level + phi * trend)
            trend = beta * (level - prev_level) + (1.0 - beta) * (phi * trend)
            season[s_idx] = gamma * (vals[i] - level) + (1.0 - gamma) * season[s_idx]
    in_sample_mae = mae_sum / max(1, n - 7)
    last_day = dates[-1]
    preds = []
    for day in days:
        h = max(1, (day - last_day).days)
        damped_trend = trend * phi * (1.0 - phi ** h) / (1.0 - phi)
        if multiplicative:
            preds.append(max(0.0, (level + damped_trend) * season[day.weekday()]))
        else:
            preds.append(level + damped_trend + season[day.weekday()])
    return in_sample_mae, preds


def _holt_winters_damped(history, days, alpha=0.25, beta=0.05, gamma=0.20, phi=0.85):
    """Additive Holt-Winters with 7-day seasonality and damped trend (O(n), dependency-free)."""
    if len(history) < 14:
        base = mean(v for _, v in history)
        return [base for _ in days]
    vals = [v for _, v in history[-112:]]
    dates = [d for d, _ in history[-112:]]
    _, preds = _fit_run_ets(vals, dates, days, alpha, beta, gamma, phi, multiplicative=False)
    return preds


def _auto_ets_damped(history, days):
    """Grid-tuned damped ETS supporting both Additive and Multiplicative 7-day seasonality."""
    if len(history) < 14:
        base = mean(v for _, v in history)
        return [base for _ in days]
    vals = [v for _, v in history[-182:]]
    dates = [d for d, _ in history[-182:]]
    modes = (False, True) if min(vals) > 0 else (False,)
    best_mae = None
    best_preds = None
    for mult in modes:
        for alpha in (0.15, 0.30):
            for beta in (0.02, 0.08):
                for gamma in (0.10, 0.25):
                    for phi in (0.80, 0.92):
                        err, preds = _fit_run_ets(vals, dates, days, alpha, beta, gamma, phi, mult)
                        if best_mae is None or err < best_mae:
                            best_mae = err
                            best_preds = preds
    return best_preds


def _croston_sba(history, days, alpha=0.15):
    """Syntetos-Boylan Approximation (SBA) for intermittent or zero-inflated demand series."""
    vals = [max(0.0, float(v)) for _, v in history[-182:]]
    first_idx = next((i for i, v in enumerate(vals) if v > 0.0), None)
    if first_idx is None:
        return [0.0 for _ in days]
    z = vals[first_idx]
    p = float(first_idx + 1)
    q = 1
    for v in vals[first_idx + 1:]:
        if v > 0.0:
            z = alpha * v + (1.0 - alpha) * z
            p = alpha * q + (1.0 - alpha) * p
            q = 1
        else:
            q += 1
    rate = (1.0 - alpha / 2.0) * (z / max(p, 1.0))
    return [rate for _ in days]


def _monthday_hybrid(history, days):
    """Shrunk day-of-month payment-cycle + weekday hybrid for cashflow and billing series."""
    if len(history) < 62:
        return forecast(history, days, 'weighted_weekday')
    window = history[-365:]
    base_recent = mean(v for _, v in history[-84:])
    if base_recent <= 0:
        return forecast(history, days, 'weighted_weekday')
    wd_groups = {w: [] for w in range(7)}
    for dt, val in history[-84:]:
        wd_groups[dt.weekday()].append(val)
    wd_idx = {
        w: max(0.35, min(2.0, (mean(vs) / base_recent) if vs else 1.0))
        for w, vs in wd_groups.items()
    }
    dom_ratios = {d: [] for d in range(1, 32)}
    mean_hist = mean(v for _, v in window)
    if mean_hist <= 0:
        return forecast(history, days, 'weighted_weekday')
    for dt, val in window:
        expected = mean_hist * wd_idx[dt.weekday()]
        if expected > 0:
            dom_ratios[min(dt.day, 31)].append(val / expected)
    shrink_k = 4.0
    dom_idx = {}
    for d in range(1, 32):
        rs = dom_ratios[d]
        dom_idx[d] = (sum(rs) + shrink_k * 1.0) / (len(rs) + shrink_k)
    return [
        max(0.0, base_recent * wd_idx[day.weekday()] * dom_idx[min(day.day, 31)])
        for day in days
    ]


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


def forecast(history, days, model):
    if model not in MODELS:
        raise ValueError(model)
    history = _validated_history(history)
    if not history:
        return [0.0 for _ in days]
    if model == 'holt_winters_damped':
        return _holt_winters_damped(history, days)
    if model == 'auto_ets_damped':
        return _auto_ets_damped(history, days)
    if model == 'croston_sba':
        return _croston_sba(history, days)
    if model == 'monthday_hybrid':
        return _monthday_hybrid(history, days)
    if model == 'seasonal_yoy_weekday':
        return _seasonal_yoy_weekday(history, days)
    result = []
    for day in days:
        samples = [(d, v) for d, v in history[-56:] if d.weekday() == day.weekday()]
        if not samples:
            result.append(mean(v for _, v in history[-7:]))
            continue
        values = [v for _, v in samples]
        if model == 'seasonal_naive':
            value = values[-1]
        elif model == 'weekday_mean':
            value = mean(values)
        elif model == 'weighted_weekday':
            weights = [0.8 ** (len(values) - 1 - i) for i in range(len(values))]
            value = sum(v * w for v, w in zip(values, weights)) / sum(weights)
        else:
            xs = [(d - samples[0][0]).days / 7 for d, _ in samples]
            mx, my = mean(xs), mean(values)
            variance = sum((x - mx) ** 2 for x in xs)
            slope = sum((x - mx) * (v - my) for x, v in zip(xs, values)) / variance if variance else 0
            # Damped trend prevents indefinite linear extrapolation.
            steps = max(0, (day - samples[-1][0]).days / 7)
            value = my + slope * (xs[-1] - mx) + slope * sum(0.8 ** i for i in range(1, ceil(steps) + 1))
        result.append(value)
    return result


def score(actual, predicted):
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
    smape_terms = [2.0 * abs(a - p) / (abs(a) + abs(p)) if (abs(a) + abs(p)) > 0 else 0.0 for a, p in zip(actual, predicted)]
    return dict(
        mae=mean(errors),
        rmse=sqrt(mean(e * e for e in errors)),
        wape=sum(errors) / denominator if denominator else None,
        smape=mean(smape_terms),
        bias_pct=(sum(signed) / denominator) * 100.0 if denominator else None,
    )


def conformal_spread(residuals, alpha=0.1):
    """Split-conformal finite-sample quantile ceil((n+1)*(1-alpha))/n over |residuals|."""
    if not residuals:
        return None
    ordered = sorted(abs(r) for r in residuals)
    n = len(ordered)
    rank = min(n, ceil((n + 1) * (1.0 - alpha)))
    return ordered[rank - 1]


def monotonic_lead_spreads(spread_by_week):
    """Ensure predictive half-widths are non-decreasing with horizon lead week."""
    out = []
    running = None
    for s in spread_by_week:
        if s is None:
            out.append(running)
        else:
            running = s if running is None else max(running, s)
            out.append(running)
    return out


def asymmetric_conformal_quantiles(signed_residuals, alpha=0.1):
    """Split-conformal asymmetric lower/upper offsets from signed residuals (actual - pred)."""
    if not signed_residuals:
        return None, None
    ordered = sorted(float(r) for r in signed_residuals)
    n = len(ordered)
    # Two-sided finite-sample order statistics for (alpha/2, 1 - alpha/2)
    upper_rank = min(n, max(1, ceil((n + 1) * (1.0 - alpha / 2.0))))
    lower_rank = max(1, min(n, n + 1 - upper_rank))
    lower_offset = max(0.0, -ordered[lower_rank - 1])
    upper_offset = max(0.0, ordered[upper_rank - 1])
    return lower_offset, upper_offset


def adaptive_conformal_evaluate(actuals, predictions, init_half_width, alpha=0.1, gamma=0.05):
    """Gibbs & Candes (2021) online Adaptive Conformal Inference (ACI) evaluation."""
    if not actuals or not predictions or init_half_width is None:
        return {'coverage': None, 'final_alpha': alpha, 'mean_half_width': init_half_width, 'days': 0}
    abs_res = [abs(float(a) - float(p)) for a, p in zip(actuals, predictions)]
    alpha_t = float(alpha)
    base_w = max(float(init_half_width), 1e-9)
    covered = 0
    widths = []
    seen = []
    for err in abs_res:
        q_target = max(0.01, min(0.99, 1.0 - alpha_t))
        if len(seen) >= 7:
            ordered = sorted(seen)
            rank = min(len(ordered), max(1, ceil((len(ordered) + 1) * q_target)))
            width = max(base_w * 0.5, ordered[rank - 1])
        else:
            width = base_w
        widths.append(width)
        miss = 1.0 if err > width else 0.0
        if miss == 0.0:
            covered += 1
        alpha_t = max(0.005, min(0.50, alpha_t + gamma * (alpha - miss)))
        seen.append(err)
    return {
        'coverage': covered / len(abs_res),
        'final_alpha': round(alpha_t, 4),
        'mean_half_width': mean(widths),
        'days': len(abs_res),
    }


def _ensemble_weights_from_ranking(ranking):
    """Build inverse-squared-MAE weights over top-3 base models strictly from validation."""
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
        vals = forecast(history, days, model)
        for i, v in enumerate(vals):
            clipped = max(0.0, v) if nonnegative else v
            out[i] += weight * clipped
    return out


def forecast_evaluated(history, days, evaluation_result, nonnegative=True):
    """Predict future days using the winner returned by evaluate() (single model or adaptive_ensemble)."""
    model = evaluation_result['model']
    if model == 'adaptive_ensemble' and evaluation_result.get('ensemble_weights'):
        return _predict_ensemble(history, days, evaluation_result['ensemble_weights'], nonnegative)
    vals = forecast(history, days, model)
    return [max(0.0, v) for v in vals] if nonnegative else vals


def evaluate(history, horizon=28, nonnegative=True):
    """Tune/calibrate on earlier folds; evaluate once on an untouched final horizon.

    Includes statistical baselines, Auto-ETS (additive/multiplicative), Croston-SBA,
    month-day hybrid, validation-weighted adaptive ensemble, monotonic/asymmetric conformal
    bands, and Adaptive Conformal Inference (ACI) holdout diagnostics.
    """
    history = _validated_history(history)
    if not isinstance(horizon, int) or horizon < 1:
        raise ValueError('Horizon must be a positive integer')

    def run(train, days, model):
        values = forecast(train, days, model)
        return [max(0, v) for v in values] if nonnegative else values

    selected = 'weekday_mean'
    ens_weights = []
    ranking = []
    validation_errors, validation_week_errors, validation_week_signed = {}, {}, {}
    errors = []
    predicted = []
    actual = []
    metrics = dict(
        training_days=len(history), holdout_days=0, mae=None, rmse=None,
        wape=None, naive_wape=None, selection_folds=0,
        status='insufficient_history', evaluation_horizon=horizon,
    )
    # At least one tuning fold and one independent holdout, after 56 training days.
    if len(history) >= 56 + 2 * horizon:
        development = history[:-horizon]
        base_cuts = [len(development) - i * horizon for i in range(1, 4)]
        if horizon == 28 and len(development) >= 400:
            base_cuts.extend([len(development) - 6 * horizon, len(development) - 364])
        cuts = sorted({c for c in base_cuts if c >= 56})
        fold_preds_by_model = {}
        fold_actual = []
        fold_week_actual = [[] for _ in range((horizon + 6) // 7)]
        for cut in cuts:
            test_slice = development[cut:cut + horizon]
            fold_actual.extend(v for _, v in test_slice)
            for lead, (_, obs) in enumerate(test_slice):
                fold_week_actual[lead // 7].append(obs)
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

        # Build Adaptive Inverse-MAE Ensemble strictly from validation folds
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
            validation_errors['adaptive_ensemble'] = [abs(a - p) for a, p in zip(fold_actual, ens_folds)]
            validation_week_errors['adaptive_ensemble'] = ens_weekly_err
            validation_week_signed['adaptive_ensemble'] = ens_weekly_sig
            ranking.append(dict(model='adaptive_ensemble', **score(fold_actual, ens_folds)))

        ranking.sort(key=lambda r: r['mae'])
        selected = ranking[0]['model']
        train, test_slice = history[:-horizon], history[-horizon:]
        actual = [v for _, v in test_slice]
        days = [d for d, _ in test_slice]
        if selected == 'adaptive_ensemble':
            predicted = _predict_ensemble(train, days, ens_weights, nonnegative)
        else:
            predicted = run(train, days, selected)
        errors = [abs(a - p) for a, p in zip(actual, predicted)]
        metrics.update(
            score(actual, predicted),
            holdout_days=horizon,
            naive_wape=score(actual, run(train, days, 'seasonal_naive'))['wape'],
            selection_folds=len(cuts),
            status='evaluated',
            holdout_start=str(days[0]),
            holdout_end=str(days[-1]),
            ensemble_components=[{'model': m, 'weight': round(w, 4)} for m, w in ens_weights],
        )
    metrics['selected_model'] = selected
    future = [history[-1][0] + timedelta(days=i) for i in range(1, horizon + 1)] if history else []
    # Calibrate forecast bands from rolling validation residuals only. The final
    # holdout remains reserved for unbiased point-forecast evaluation.
    calibration_errors = validation_errors.get(selected, [])
    calibration_week_errors = validation_week_errors.get(selected, [])
    calibration_week_signed = validation_week_signed.get(selected, [])
    alpha = 0.1
    spread = conformal_spread(calibration_errors, alpha=alpha)
    raw_spread_by_week = [conformal_spread(errs, alpha=alpha) for errs in calibration_week_errors]
    spread_by_week = monotonic_lead_spreads(raw_spread_by_week)
    lead_spreads = (
        [spread_by_week[lead // 7] for lead in range(horizon)]
        if spread_by_week else [spread] * horizon
    )
    asym_pairs = [asymmetric_conformal_quantiles(s_errs, alpha=alpha) for s_errs in calibration_week_signed]
    mono_low_by_week = monotonic_lead_spreads([pair[0] for pair in asym_pairs]) if asym_pairs else []
    mono_high_by_week = monotonic_lead_spreads([pair[1] for pair in asym_pairs]) if asym_pairs else []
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
    covered_errors = []
    asym_covered_all = []
    for week_index, start in enumerate(range(0, horizon, 7)):
        week_spread = spread_by_week[week_index] if week_index < len(spread_by_week) else spread
        week_low = mono_low_by_week[week_index] if week_index < len(mono_low_by_week) else week_spread
        week_high = mono_high_by_week[week_index] if week_index < len(mono_high_by_week) else week_spread
        week_holdout_errors = errors[start:start + 7]
        week_signed = signed_holdout[start:start + 7]
        coverage = (
            sum(error <= week_spread for error in week_holdout_errors) / len(week_holdout_errors)
            if week_spread is not None and week_holdout_errors else None
        )
        asym_cov = (
            sum((-week_low) <= sr <= week_high for sr in week_signed) / len(week_signed)
            if week_low is not None and week_high is not None and week_signed else None
        )
        if coverage is not None:
            covered_errors.extend(
                error <= week_spread for error in week_holdout_errors
            )
        if asym_cov is not None:
            asym_covered_all.extend(
                (-week_low) <= sr <= week_high for sr in week_signed
            )
        interval_by_week.append(dict(
            lead_week=week_index + 1,
            calibration_observations=len(calibration_week_errors[week_index])
            if week_index < len(calibration_week_errors) else 0,
            holdout_days=len(week_holdout_errors),
            half_width=week_spread,
            lower_offset=week_low,
            upper_offset=week_high,
            holdout_coverage=coverage,
            asym_holdout_coverage=asym_cov,
        ))
    aci_diag = adaptive_conformal_evaluate(actual, predicted, spread, alpha=alpha, gamma=0.05)
    metrics.update(
        interval_nominal_coverage=1.0 - alpha,
        interval_calibration_observations=len(calibration_errors),
        holdout_interval_coverage=(
            sum(covered_errors) / len(covered_errors) if covered_errors else None
        ),
        asym_holdout_interval_coverage=(
            sum(asym_covered_all) / len(asym_covered_all) if asym_covered_all else None
        ),
        holdout_interval_days=len(covered_errors),
        interval_by_lead_week=interval_by_week,
        aci_coverage=aci_diag['coverage'],
        aci_final_alpha=aci_diag['final_alpha'],
    )
    if selected == 'adaptive_ensemble':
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
