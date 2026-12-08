"""Probabilistic non-contractual customer behavior: BG/NBD + Gamma-Gamma CLV."""
import math
import numpy as np
from scipy.optimize import minimize
from scipy.special import gammaln, hyp2f1


def _bgnbd_neg_log_likelihood(log_params, frequency, recency, T, penalizer):
    r, alpha, a, b = np.exp(np.clip(log_params, -15.0, 15.0))
    x = frequency
    tx = recency
    ln1 = (
        gammaln(r + x) - gammaln(r) + r * math.log(alpha)
        + gammaln(a + b) + gammaln(b + x) - gammaln(b) - gammaln(a + b + x)
        - (r + x) * np.log(alpha + T)
    )
    has_rep = x > 0
    safe_b_term = np.where(has_rep, b + np.maximum(x, 1.0) - 1.0, 1.0)
    ln2 = np.where(
        has_rep,
        gammaln(r + x) - gammaln(r) + r * math.log(alpha)
        + gammaln(a + b) + math.log(a) + gammaln(safe_b_term) - gammaln(b) - gammaln(a + b + x)
        - (r + x) * np.log(alpha + tx),
        -np.inf,
    )
    ll = np.where(has_rep, np.logaddexp(ln1, ln2), ln1)
    nll = -float(np.mean(ll))
    if penalizer > 0.0:
        nll += float(penalizer) * float(np.sum(np.square(log_params)))
    return nll


def fit_bgnbd(frequency, recency, T, penalizer=0.01):
    """Fit Fader-Hardie-Lee (2005) BG/NBD parameters via penalized MLE."""
    freq = np.asarray(frequency, dtype=float)
    rec = np.asarray(recency, dtype=float)
    t_arr = np.asarray(T, dtype=float)
    if not (len(freq) == len(rec) == len(t_arr)) or len(freq) == 0:
        raise ValueError('frequency, recency, and T must be non-empty equal-length sequences')
    if np.any(freq < 0) or np.any(rec < 0) or np.any(t_arr <= 0) or np.any(rec > t_arr + 1e-9):
        raise ValueError('Invalid RFM inputs: require frequency>=0, 0<=recency<=T, T>0')
    res = minimize(
        _bgnbd_neg_log_likelihood,
        x0=np.zeros(4, dtype=float),
        args=(freq, rec, t_arr, penalizer),
        method='L-BFGS-B',
        bounds=[(-10.0, 10.0)] * 4,
    )
    r, alpha, a, b = [float(v) for v in np.exp(np.clip(res.x, -10.0, 10.0))]
    return {
        'r': r,
        'alpha': alpha,
        'a': a,
        'b': b,
        'converged': bool(res.success),
        'nll': float(res.fun),
    }


def predict_p_alive(params, frequency, recency, T):
    """Compute exact BG/NBD posterior P(customer is active at T | x, t_x, T)."""
    r = float(params['r'])
    alpha = float(params['alpha'])
    a = float(params['a'])
    b = float(params['b'])
    x = np.asarray(frequency, dtype=float)
    tx = np.asarray(recency, dtype=float)
    t_arr = np.asarray(T, dtype=float)

    has_rep = x > 0
    denom_b = np.where(has_rep, b + np.maximum(x, 1.0) - 1.0, 1.0)
    log_odds = np.where(
        has_rep,
        math.log(a) - np.log(denom_b) + (r + x) * (np.log(alpha + t_arr) - np.log(alpha + tx)),
        -np.inf,
    )
    # 1 / (1 + exp(log_odds)) numerically stabilized
    p_alive = np.where(has_rep, 1.0 / (1.0 + np.exp(np.clip(log_odds, -60.0, 60.0))), 1.0)
    return np.clip(p_alive, 0.0, 1.0)


def predict_expected_purchases(params, t_future, frequency, recency, T):
    """Compute E[Y(t_future) | x, t_x, T] repeat transactions over the next t_future days."""
    if t_future < 0:
        raise ValueError('t_future must be nonnegative')
    r = float(params['r'])
    alpha = float(params['alpha'])
    a = float(params['a'])
    b = float(params['b'])
    if abs(a - 1.0) < 1e-6:
        a = 1.0 + 1e-5
    x = np.asarray(frequency, dtype=float)
    tx = np.asarray(recency, dtype=float)
    t_arr = np.asarray(T, dtype=float)
    t_val = float(t_future)
    if t_val == 0.0:
        return np.zeros_like(x, dtype=float)

    z = t_val / (alpha + t_arr + t_val)
    hyp = hyp2f1(r + x, b + x, a + b + x - 1.0, z)
    ratio = np.power((alpha + t_arr) / (alpha + t_arr + t_val), r + x)
    numerator = ((a + b + x - 1.0) / (a - 1.0)) * (1.0 - ratio * hyp)

    has_rep = x > 0
    denom_b = np.where(has_rep, b + np.maximum(x, 1.0) - 1.0, 1.0)
    log_odds = np.where(
        has_rep,
        math.log(a) - np.log(denom_b) + (r + x) * (np.log(alpha + t_arr) - np.log(alpha + tx)),
        -np.inf,
    )
    denom = np.where(has_rep, 1.0 + np.exp(np.clip(log_odds, -60.0, 60.0)), 1.0)
    return np.maximum(0.0, numerator / denom)


def _gg_neg_log_likelihood(log_params, frequency, monetary, penalizer):
    """Exact Fader-Hardie (2013) Gamma-Gamma marginal negative log-likelihood.

    Parameterization: Z_j | nu ~ Gamma(p, nu), nu ~ Gamma(q, v) with rate v (= gamma).
    Marginal density: f(m_x | p, q, v, x) = [Gamma(px+q) / (Gamma(px)Gamma(q))]
        * v^q * x^(px) * m_x^(px-1) / (x * m_x + v)^(px+q).
    """
    p = float(np.exp(np.clip(log_params[0], -10.0, 10.0)))
    # Enforce q > 1.01 so finite-mean E[M] = p * v / (q - 1) is well-defined
    q = 1.01 + float(np.exp(np.clip(log_params[1], -10.0, 10.0)))
    v = float(np.exp(np.clip(log_params[2], -10.0, 22.0)))
    x = frequency
    mx = monetary
    ll = (
        gammaln(p * x + q) - gammaln(p * x) - gammaln(q)
        + q * math.log(v) + (p * x - 1.0) * np.log(mx) + (p * x) * np.log(x)
        - (p * x + q) * np.log(x * mx + v)
    )
    nll = -float(np.mean(ll))
    if penalizer > 0.0:
        nll += float(penalizer) * float(np.sum(np.square(log_params)))
    return nll


def fit_gamma_gamma(frequency, monetary_value, penalizer=0.01):
    """Fit Fader-Hardie (2013) Gamma-Gamma monetary value model on repeat buyers (freq >= 1)."""
    freq = np.asarray(frequency, dtype=float)
    mon = np.asarray(monetary_value, dtype=float)
    mask = (freq >= 1.0) & (mon > 0.0)
    if not np.any(mask):
        raise ValueError('Need at least one customer with frequency >= 1 and monetary_value > 0')
    f_sub = freq[mask]
    m_sub = mon[mask]
    init_v = max(float(np.median(m_sub)), 1.0)
    res = minimize(
        _gg_neg_log_likelihood,
        x0=np.array([0.0, 0.0, math.log(init_v)], dtype=float),
        args=(f_sub, m_sub, penalizer),
        method='L-BFGS-B',
        bounds=[(-8.0, 8.0), (-8.0, 8.0), (-5.0, 20.0)],
    )
    p = float(np.exp(np.clip(res.x[0], -8.0, 8.0)))
    q = 1.01 + float(np.exp(np.clip(res.x[1], -8.0, 8.0)))
    v = float(np.exp(np.clip(res.x[2], -5.0, 20.0)))
    return {'p': p, 'q': q, 'v': v, 'converged': bool(res.success)}


def predict_expected_value(gg_params, frequency, monetary_value):
    """Predict exact Fader-Hardie (2013) posterior expected average order value E[M | x, m_x].

    E[M | p, q, v, x, m_x] = p * (v + x * m_x) / (p * x + q - 1)
                           = ((q - 1) / (p * x + q - 1)) * (p * v / (q - 1))
                             + ((p * x) / (p * x + q - 1)) * m_x.
    """
    p = float(gg_params['p'])
    q = float(gg_params['q'])
    v = float(gg_params['v'])
    x = np.asarray(frequency, dtype=float)
    mx = np.asarray(monetary_value, dtype=float)
    return (p * v + p * x * mx) / np.maximum(p * x + q - 1.0, 1e-6)


def validate_bgnbd_holdout(customer_order_days, calibration_end, holdout_end, penalizer=0.01):
    """Chronologically fit BG/NBD on calibration period and evaluate against untouched holdout."""
    holdout_days = float((holdout_end - calibration_end).days)
    if holdout_days <= 0:
        raise ValueError('holdout_end must be strictly after calibration_end')
    cal_freq, cal_rec, cal_T, act_holdout = [], [], [], []
    for days in customer_order_days:
        cal_days = sorted({d for d in days if d <= calibration_end})
        if not cal_days:
            continue
        first_day = cal_days[0]
        last_cal = cal_days[-1]
        T_i = float((calibration_end - first_day).days)
        if T_i <= 0.0:
            continue
        x_i = float(len(cal_days) - 1)
        tx_i = float((last_cal - first_day).days) if x_i > 0 else 0.0
        hold_cnt = float(len({d for d in days if calibration_end < d <= holdout_end}))
        cal_freq.append(x_i)
        cal_rec.append(tx_i)
        cal_T.append(T_i)
        act_holdout.append(hold_cnt)

    freq = np.asarray(cal_freq, dtype=float)
    rec = np.asarray(cal_rec, dtype=float)
    T_arr = np.asarray(cal_T, dtype=float)
    actual = np.asarray(act_holdout, dtype=float)
    params = fit_bgnbd(freq, rec, T_arr, penalizer=penalizer)
    pred = predict_expected_purchases(params, holdout_days, freq, rec, T_arr)
    p_alive = predict_p_alive(params, freq, rec, T_arr)

    corr = float(np.corrcoef(actual, pred)[0, 1]) if np.std(actual) > 0 and np.std(pred) > 0 else 0.0
    total_actual = float(np.sum(actual))
    total_pred = float(np.sum(pred))
    agg_bias_pct = ((total_actual - total_pred) / total_actual * 100.0) if total_actual > 0 else 0.0
    mae = float(np.mean(np.abs(actual - pred)))
    # Check active-buyer discrimination: mean holdout purchases in top vs bottom P(alive) quartiles
    order_idx = np.argsort(p_alive)
    q_size = max(1, len(order_idx) // 4)
    low_alive_actual = float(np.mean(actual[order_idx[:q_size]]))
    high_alive_actual = float(np.mean(actual[order_idx[-q_size:]]))
    return {
        'customers_evaluated': int(len(actual)),
        'holdout_days': int(holdout_days),
        'params': params,
        'mae_purchases_per_customer': round(mae, 4),
        'pearson_correlation': round(corr, 4),
        'total_actual_holdout_purchases': int(round(total_actual)),
        'total_predicted_holdout_purchases': round(total_pred, 1),
        'aggregate_bias_pct': round(agg_bias_pct, 2),
        'bottom_quartile_p_alive_actual_mean': round(low_alive_actual, 3),
        'top_quartile_p_alive_actual_mean': round(high_alive_actual, 3),
    }
