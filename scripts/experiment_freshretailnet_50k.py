"""Frozen external Store-SKU + stockout-censoring evaluation on FreshRetailNet-50K."""
import hashlib
import json
import sys
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))

from retail_app.forecast_models import MODELS as BASELINES, forecast, score
from retail_app.ml_models import HORIZON, LOOKBACK, fit, predict

sys.stdout.reconfigure(encoding='utf-8')

DATASET_NAME = 'FreshRetailNet-50K'
DATASET_PAGE = 'https://huggingface.co/datasets/Dingdong-Inc/FreshRetailNet-50K'
TRAIN_URL = 'https://huggingface.co/datasets/Dingdong-Inc/FreshRetailNet-50K/resolve/main/data/train.parquet'
EVAL_URL = 'https://huggingface.co/datasets/Dingdong-Inc/FreshRetailNet-50K/resolve/main/data/eval.parquet'
DATA_DIR = ROOT / 'artifacts' / 'external' / 'freshretailnet-50k'
TRAIN_PATH = DATA_DIR / 'train.parquet'
EVAL_PATH = DATA_DIR / 'eval.parquet'
SERIES_LIMIT = 50
REQUIRED_COLUMNS = ['store_id', 'product_id', 'dt', 'sale_amount', 'stock_hour6_22_cnt']
ML_CONFIGS = {
    'random_forest': {'n_estimators': 120, 'max_depth': 12, 'min_samples_leaf': 10},
    'xgboost': {'n_estimators': 140, 'max_depth': 3, 'learning_rate': 0.03, 'reg_lambda': 20},
    'gru': {'hidden': 16, 'epochs': 12, 'lr': 0.001},
}


def _sha256_file(path):
    digest = hashlib.sha256()
    with Path(path).open('rb') as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


def _normalize_dates(series):
    import pandas as pd

    parsed = pd.to_datetime(series, errors='raise')
    return parsed.dt.date


def _assert_contiguous(dates, label):
    if not dates:
        raise ValueError(f'{label} dates must not be empty')
    if any(right - left != timedelta(days=1) for left, right in zip(dates, dates[1:])):
        raise ValueError(f'{label} dates must be strictly increasing and contiguous by day')


def validate_split_dates(train_dates, eval_dates):
    train_sorted = sorted(set(train_dates))
    eval_sorted = sorted(set(eval_dates))
    _assert_contiguous(train_sorted, 'Training')
    _assert_contiguous(eval_sorted, 'Evaluation')
    if train_sorted[-1] >= eval_sorted[0]:
        raise ValueError('Training and evaluation dates must be strictly disjoint')
    if train_sorted[-1] + timedelta(days=1) != eval_sorted[0]:
        raise ValueError('Evaluation split must immediately follow training split without gap')
    min_train_days = LOOKBACK + HORIZON
    if len(train_sorted) < min_train_days:
        raise ValueError(f'Need at least {min_train_days} contiguous training days for ML models')
    return train_sorted, eval_sorted


def select_top_store_skus(train_df, limit=SERIES_LIMIT):
    if limit < 1:
        raise ValueError('limit must be positive')
    grouped = (
        train_df.groupby(['store_id', 'product_id'], as_index=False)['sale_amount']
        .sum()
    )
    rows = [
        (int(row.store_id), int(row.product_id), float(row.sale_amount))
        for row in grouped.itertuples(index=False)
    ]
    rows.sort(key=lambda item: (-item[2], item[0], item[1]))
    selected = [(store_id, product_id) for store_id, product_id, _ in rows[:limit]]
    volumes = {(store_id, product_id): total for store_id, product_id, total in rows[:limit]}
    return selected, volumes


def compute_stockout_stats(df):
    rows = int(len(df))
    if rows == 0:
        return {
            'rows': 0,
            'stockout_days': 0,
            'in_stock_days': 0,
            'stockout_day_rate': None,
            'mean_sale_all': None,
            'mean_sale_in_stock': None,
            'mean_sale_stockout': None,
            'mean_stockout_hours_when_oos': None,
        }
    oos_mask = df['stock_hour6_22_cnt'] > 0
    stockout_days = int(oos_mask.sum())
    in_stock_days = int((~oos_mask).sum())
    in_stock_sales = df.loc[~oos_mask, 'sale_amount']
    stockout_sales = df.loc[oos_mask, 'sale_amount']
    stockout_hours = df.loc[oos_mask, 'stock_hour6_22_cnt']
    return {
        'rows': rows,
        'stockout_days': stockout_days,
        'in_stock_days': in_stock_days,
        'stockout_day_rate': float(stockout_days / rows),
        'mean_sale_all': float(df['sale_amount'].mean()),
        'mean_sale_in_stock': float(in_stock_sales.mean()) if in_stock_days else None,
        'mean_sale_stockout': float(stockout_sales.mean()) if stockout_days else None,
        'mean_stockout_hours_when_oos': float(stockout_hours.mean()) if stockout_days else None,
    }


def _extract_aligned_series(df_indexed, pair, expected_dates, split_label):
    if pair not in df_indexed.index:
        raise ValueError(f'Missing {split_label} records for Store-SKU {pair}')
    sub = df_indexed.loc[[pair]].sort_values('day')
    days = sub['day'].tolist()
    if days != expected_dates:
        raise ValueError(
            f'{split_label} dates mismatch for Store-SKU {pair}: '
            f'got {len(days)} rows vs expected {len(expected_dates)} contiguous days'
        )
    sales = [float(v) for v in sub['sale_amount'].tolist()]
    oos_flags = [bool(v > 0) for v in sub['stock_hour6_22_cnt'].tolist()]
    return sales, oos_flags


def _dataset_summary(train_df, eval_df, train_dates, eval_dates):
    train_pairs = int(train_df.groupby(['store_id', 'product_id']).ngroups)
    eval_pairs = int(eval_df.groupby(['store_id', 'product_id']).ngroups)
    return {
        'train_rows': int(len(train_df)),
        'eval_rows': int(len(eval_df)),
        'unique_stores_train': int(train_df['store_id'].nunique()),
        'unique_products_train': int(train_df['product_id'].nunique()),
        'unique_store_sku_pairs_train': train_pairs,
        'unique_stores_eval': int(eval_df['store_id'].nunique()),
        'unique_products_eval': int(eval_df['product_id'].nunique()),
        'unique_store_sku_pairs_eval': eval_pairs,
        'train_date_range': {'start': str(train_dates[0]), 'end': str(train_dates[-1]), 'days': len(train_dates)},
        'eval_date_range': {'start': str(eval_dates[0]), 'end': str(eval_dates[-1]), 'days': len(eval_dates)},
    }


def _score_subset(actual, predictions, mask, keep_value):
    indices = [idx for idx, flag in enumerate(mask) if flag is keep_value]
    if not indices:
        return {'n_obs': 0, 'metrics': None}
    sub_actual = [actual[idx] for idx in indices]
    return {
        'n_obs': len(indices),
        'metrics': {
            name: score(sub_actual, [values[idx] for idx in indices])
            for name, values in predictions.items()
        },
    }


def evaluate_freshretailnet(train_path, eval_path, series_limit=SERIES_LIMIT, include_ml=True):
    import pandas as pd

    train_df = pd.read_parquet(train_path, columns=REQUIRED_COLUMNS)
    eval_df = pd.read_parquet(eval_path, columns=REQUIRED_COLUMNS)
    train_df = train_df.copy()
    eval_df = eval_df.copy()
    train_df['day'] = _normalize_dates(train_df['dt'])
    eval_df['day'] = _normalize_dates(eval_df['dt'])

    train_dates, eval_dates = validate_split_dates(train_df['day'].tolist(), eval_df['day'].tolist())
    eval_horizon = len(eval_dates)

    summary = _dataset_summary(train_df, eval_df, train_dates, eval_dates)
    dataset_train_stockout = compute_stockout_stats(train_df)
    dataset_eval_stockout = compute_stockout_stats(eval_df)

    selected_pairs, train_volumes = select_top_store_skus(train_df, limit=series_limit)
    if not selected_pairs:
        raise ValueError('No Store-SKU pairs available for evaluation')

    selected_index = pd.MultiIndex.from_tuples(selected_pairs, names=['store_id', 'product_id'])
    train_indexed = train_df.set_index(['store_id', 'product_id'])
    eval_indexed = eval_df.set_index(['store_id', 'product_id'])

    selected_train_df = train_indexed.loc[train_indexed.index.isin(selected_index)].reset_index()
    selected_eval_df = eval_indexed.loc[eval_indexed.index.isin(selected_index)].reset_index()
    panel_train_stockout = compute_stockout_stats(selected_train_df)
    panel_eval_stockout = compute_stockout_stats(selected_eval_df)

    # Re-index only selected rows for fast exact lookup per Store-SKU.
    train_sel_indexed = selected_train_df.set_index(['store_id', 'product_id'])
    eval_sel_indexed = selected_eval_df.set_index(['store_id', 'product_id'])

    model_names = list(BASELINES) + (list(ML_CONFIGS) if include_ml else [])
    predictions = {name: [] for name in model_names}
    all_actual = []
    all_oos_flags = []
    per_series = {}

    for store_id, product_id in selected_pairs:
        pair = (store_id, product_id)
        train_values, train_oos = _extract_aligned_series(train_sel_indexed, pair, train_dates, 'training')
        eval_values, eval_oos = _extract_aligned_series(eval_sel_indexed, pair, eval_dates, 'evaluation')
        train_history = list(zip(train_dates, train_values))

        series_preds = {}
        for name in BASELINES:
            preds = [max(0.0, float(v)) for v in forecast(train_history, eval_dates, name)]
            series_preds[name] = preds

        if include_ml:
            for name, params in ML_CONFIGS.items():
                bundle = fit(train_values, train_dates, name, params, seed=42, feature_group='classic')
                ml_preds = predict(bundle, train_values, train_dates, nonnegative=True)
                series_preds[name] = [float(v) for v in ml_preds[:eval_horizon]]

        key = f'store_{store_id}__sku_{product_id}'
        per_series[key] = {
            'store_id': int(store_id),
            'product_id': int(product_id),
            'train_sale_sum': round(float(train_volumes[pair]), 4),
            'eval_sale_sum': round(float(sum(eval_values)), 4),
            'train_stockout_days': int(sum(train_oos)),
            'eval_stockout_days': int(sum(eval_oos)),
            'metrics': {name: score(eval_values, vals) for name, vals in series_preds.items()},
        }
        all_actual.extend(eval_values)
        all_oos_flags.extend(eval_oos)
        for name, vals in series_preds.items():
            predictions[name].extend(vals)

    aggregate_metrics = {name: score(all_actual, vals) for name, vals in predictions.items()}
    stratified_metrics = {
        'in_stock_only': _score_subset(all_actual, predictions, all_oos_flags, False),
        'stockout_days': _score_subset(all_actual, predictions, all_oos_flags, True),
    }

    ml_windows_per_series = len(train_dates) - LOOKBACK - HORIZON + 1
    return {
        'dataset': DATASET_NAME,
        'source_page': DATASET_PAGE,
        'source_urls': {'train': TRAIN_URL, 'eval': EVAL_URL},
        'license': 'CC BY 4.0',
        'attribution': 'Dingdong-Inc (2025). FreshRetailNet-50K [Dataset]. Hugging Face. https://huggingface.co/datasets/Dingdong-Inc/FreshRetailNet-50K',
        'scope': 'Real-world multi-store perishable grocery Store-SKU panel with explicit intraday stockout annotations (hours 06:00-22:00).',
        'target_definition': 'Daily normalized sale_amount per (store_id, product_id); stockout day indicator defined as stock_hour6_22_cnt > 0.',
        'dataset_summary': summary,
        'stockout_censoring_analysis': {
            'dataset_wide': {
                'train': dataset_train_stockout,
                'eval': dataset_eval_stockout,
            },
            'selected_top_panel': {
                'series_count': len(selected_pairs),
                'train': panel_train_stockout,
                'eval': panel_eval_stockout,
            },
        },
        'split': {
            'train_start': str(train_dates[0]),
            'train_end': str(train_dates[-1]),
            'train_days': len(train_dates),
            'eval_start': str(eval_dates[0]),
            'eval_end': str(eval_dates[-1]),
            'eval_days': eval_horizon,
            'horizon_days': eval_horizon,
            'n_eval_observations': len(all_actual),
            'ml_supervised_windows_per_series': ml_windows_per_series,
        },
        'series_selection': (
            f'Top {len(selected_pairs)} (store_id, product_id) pairs ranked strictly by total training '
            'sale_amount; tie-broken deterministically by (store_id, product_id); zero eval-based selection.'
        ),
        'models': {
            'statistical_baselines': list(BASELINES),
            'frozen_ml_configurations': ML_CONFIGS if include_ml else {},
            'ml_seed': 42,
            'ml_fit_policy': (
                f'Each frozen ML model (LOOKBACK={LOOKBACK}, HORIZON={HORIZON}) is fit once per Store-SKU on the '
                f'{len(train_dates)}-day training split ({ml_windows_per_series} supervised windows per series) with '
                'classic calendar features, predicting the 7-day official eval split via preds[:7]. '
                'Note: seasonal_yoy_weekday falls back to weekday_mean on histories shorter than 400 days.'
            ),
        },
        'aggregate_metrics': aggregate_metrics,
        'stratified_metrics': stratified_metrics,
        'per_series_metrics': per_series,
        'limitations': [
            'sale_amount is anonymized/normalized by the dataset publisher rather than raw unit or currency amounts.',
            'Training history is 90 contiguous days, which cannot evaluate multi-year/annual seasonality (seasonal_yoy_weekday falls back to weekday_mean) and provides only 7 supervised 28-day windows for frozen direct ML models.',
            'Observed sale_amount is censored downward during stockout hours (stock_hour6_22_cnt > 0); reported forecast error reflects observed sales rather than reconstructed latent demand.',
            'No unit cost, gross margin, holding rate, or working-capital rate is supplied; no economic profit or inventory policy ROI claim can be derived from this dataset.',
            'The official train/eval split is a chronological external evaluation on a public benchmark rather than a blind third-party holdout.',
        ],
    }


def main():
    if not TRAIN_PATH.exists() or not EVAL_PATH.exists():
        raise FileNotFoundError(
            f'Download train.parquet and eval.parquet into {DATA_DIR} from {TRAIN_URL} and {EVAL_URL}'
        )
    report = evaluate_freshretailnet(TRAIN_PATH, EVAL_PATH)
    report['train_parquet_sha256'] = _sha256_file(TRAIN_PATH)
    report['eval_parquet_sha256'] = _sha256_file(EVAL_PATH)
    report['evaluation_script_sha256'] = _sha256_file(__file__)

    out = ROOT / 'docs' / 'EXPERIMENT-FRESHRETAILNET-50K.json'
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')

    in_stock = report['stratified_metrics']['in_stock_only']['metrics'] or {}
    stockout = report['stratified_metrics']['stockout_days']['metrics'] or {}
    print(
        f"Dataset: {report['dataset']} | Store-SKU={len(report['per_series_metrics'])} | "
        f"train={report['split']['train_start']}..{report['split']['train_end']} | "
        f"eval={report['split']['eval_start']}..{report['split']['eval_end']}"
    )
    for name, metrics in sorted(report['aggregate_metrics'].items(), key=lambda row: row[1]['wape']):
        in_wape = in_stock[name]['wape'] if name in in_stock else float('nan')
        oos_wape = stockout[name]['wape'] if name in stockout else float('nan')
        print(
            f"{name:<22} WAPE={metrics['wape']:.4f} | MAE={metrics['mae']:.3f} | "
            f"RMSE={metrics['rmse']:.3f} | InStock_WAPE={in_wape:.4f} | Stockout_WAPE={oos_wape:.4f}"
        )
    print(f'Wrote {out}')


if __name__ == '__main__':
    main()
