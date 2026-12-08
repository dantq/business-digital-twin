"""Frozen external SKU-demand evaluation on UCI Online Retail II."""
import hashlib
import io
import json
import sys
import zipfile
from collections import defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))

from retail_app.forecast_models import MODELS as BASELINES, forecast, score
from retail_app.ml_models import fit, predict

sys.stdout.reconfigure(encoding='utf-8')

DATASET_URL = 'https://archive.ics.uci.edu/static/public/502/online+retail+ii.zip'
DATASET_PAGE = 'https://archive.ics.uci.edu/dataset/502/online+retail+ii'
ARCHIVE = ROOT / 'artifacts' / 'external' / 'online-retail-ii.zip'
HOLDOUT_DAYS = 84
SKU_LIMIT = 20
ML_CONFIGS = {
    'random_forest': {'n_estimators': 120, 'max_depth': 12, 'min_samples_leaf': 10},
    'xgboost': {'n_estimators': 140, 'max_depth': 3, 'learning_rate': 0.03, 'reg_lambda': 20},
    'gru': {'hidden': 16, 'epochs': 12, 'lr': 0.001},
}


def _column_index(headers, *names):
    normalized = {str(value).strip().lower(): i for i, value in enumerate(headers) if value is not None}
    for name in names:
        if name.lower() in normalized:
            return normalized[name.lower()]
    raise ValueError(f'Missing expected spreadsheet column: {names}')


def _as_day(value):
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    raise ValueError(f'Unexpected invoice date value: {value!r}')


def temporal_split(first_day, last_day, holdout_days=HOLDOUT_DAYS):
    if holdout_days < 1 or (last_day - first_day).days + 1 <= holdout_days:
        raise ValueError('Need at least one training day before the holdout')
    holdout_start = last_day - timedelta(days=holdout_days - 1)
    training_end = holdout_start - timedelta(days=1)
    dates = [first_day + timedelta(days=i) for i in range((last_day - first_day).days + 1)]
    train_dates = [day for day in dates if day <= training_end]
    holdout_dates = [day for day in dates if day >= holdout_start]
    if holdout_days % 28 or len(holdout_dates) != holdout_days:
        raise ValueError('Holdout must contain complete 28-day origins')
    return dates, train_dates, holdout_dates, training_end, holdout_start


def load_transactions(archive_path):
    """Aggregate valid positive sales by SKU/day without retaining customer data."""
    from openpyxl import load_workbook

    daily = defaultdict(float)
    positive_rows = 0
    cancelled_or_nonpositive_rows = 0
    min_day = max_day = None

    with zipfile.ZipFile(archive_path) as archive:
        workbook_name = next((name for name in archive.namelist() if name.lower().endswith('.xlsx')), None)
        if workbook_name is None:
            raise ValueError('UCI archive does not contain an .xlsx workbook')
        with io.BytesIO(archive.read(workbook_name)) as workbook_file:
            workbook = load_workbook(workbook_file, read_only=True, data_only=True)
            for sheet in workbook.worksheets:
                rows = sheet.iter_rows(values_only=True)
                headers = next(rows, None)
                if not headers:
                    continue
                invoice_idx = _column_index(headers, 'Invoice', 'InvoiceNo')
                sku_idx = _column_index(headers, 'StockCode')
                quantity_idx = _column_index(headers, 'Quantity')
                day_idx = _column_index(headers, 'InvoiceDate')
                price_idx = _column_index(headers, 'Price', 'UnitPrice')

                for row in rows:
                    if not row or row[sku_idx] is None or row[day_idx] is None:
                        continue
                    day = _as_day(row[day_idx])
                    sku = str(row[sku_idx]).strip()
                    if not sku:
                        continue
                    min_day = day if min_day is None else min(min_day, day)
                    max_day = day if max_day is None else max(max_day, day)
                    quantity = float(row[quantity_idx] or 0)
                    price = float(row[price_idx] or 0)
                    invoice = str(row[invoice_idx] or '').strip().upper()
                    if invoice.startswith('C') or quantity <= 0 or price <= 0:
                        cancelled_or_nonpositive_rows += 1
                        continue
                    daily[(sku, day)] += quantity
                    positive_rows += 1
            workbook.close()

    if min_day is None or max_day is None:
        raise ValueError('No dated product transactions found')
    return daily, min_day, max_day, positive_rows, cancelled_or_nonpositive_rows


def evaluate_skus(archive_path):
    daily, first_day, last_day, positive_rows, excluded_rows = load_transactions(archive_path)
    dates, train_dates, holdout_dates, training_end, holdout_start = temporal_split(first_day, last_day)
    training_volume = defaultdict(float)
    for (sku, day), quantity in daily.items():
        if day <= training_end:
            training_volume[sku] += quantity
    selected_skus = [
        sku for sku, _ in sorted(training_volume.items(), key=lambda item: (-item[1], item[0]))[:SKU_LIMIT]
    ]
    if len(holdout_dates) != HOLDOUT_DAYS or len(selected_skus) < 5:
        raise ValueError('Insufficient contiguous holdout or eligible SKUs for evaluation')

    all_actual = []
    predictions = {
        **{name: [] for name in BASELINES},
        **{name: [] for name in ML_CONFIGS},
    }
    per_sku = {}
    for sku in selected_skus:
        values = [daily.get((sku, day), 0.0) for day in dates]
        train_count = len(train_dates)
        train_values = values[:train_count]
        ml_bundles = {
            name: fit(train_values, train_dates, name, params, seed=42, feature_group='classic')
            for name, params in ML_CONFIGS.items()
        }
        sku_actual = []
        sku_predictions = {name: [] for name in predictions}
        for origin_offset in range(0, HOLDOUT_DAYS, 28):
            origin_index = train_count + origin_offset
            origin_dates = dates[:origin_index]
            origin_values = values[:origin_index]
            origin_history = list(zip(origin_dates, origin_values))
            forecast_dates = dates[origin_index:origin_index + 28]
            actual = values[origin_index:origin_index + 28]
            if len(forecast_dates) != 28:
                raise ValueError('Holdout did not divide into complete 28-day origins')
            for name in BASELINES:
                pred_values = [max(0.0, value) for value in forecast(origin_history, forecast_dates, name)]
                sku_predictions[name].extend(pred_values)
            for name, bundle in ml_bundles.items():
                pred_values = predict(bundle, origin_values, origin_dates, nonnegative=True)
                sku_predictions[name].extend(float(value) for value in pred_values)
            sku_actual.extend(actual)

        per_sku[sku] = {
            'training_units': round(training_volume[sku], 3),
            'holdout_units': round(sum(sku_actual), 3),
            'metrics': {name: score(sku_actual, values_) for name, values_ in sku_predictions.items()},
        }
        all_actual.extend(sku_actual)
        for name in predictions:
            predictions[name].extend(sku_predictions[name])

    return {
        'dataset': 'UCI Online Retail II',
        'source_url': DATASET_URL,
        'source_page': DATASET_PAGE,
        'license': 'CC BY 4.0',
        'attribution': 'Chen, D. (2012). Online Retail II [Dataset]. UCI Machine Learning Repository. https://doi.org/10.24432/C5CG6D.',
        'scope': 'One UK-based non-store online retailer; product/SKU-level transactions, not store-SKU panel data.',
        'target_definition': 'Daily sum of positive quantities on non-cancelled invoices with positive listed unit price; zero-filled on days with no observed sale.',
        'excluded_rows': 'Cancelled invoices, non-positive quantities, and rows with non-positive listed price are excluded from demand.',
        'transactions': {
            'valid_positive_sales_rows': positive_rows,
            'excluded_cancelled_or_nonpositive_rows': excluded_rows,
        },
        'date_range': {'start': str(first_day), 'end': str(last_day)},
        'training_end': str(training_end),
        'holdout': {'start': str(holdout_start), 'end': str(last_day), 'days': HOLDOUT_DAYS, 'origins': 3, 'horizon_days': 28},
        'sku_selection': f'Top {len(selected_skus)} products by positive training quantity only; no holdout-based selection.',
        'models': {
            'statistical_baselines': list(BASELINES),
            'frozen_ml_configurations': ML_CONFIGS,
            'ml_seed': 42,
            'ml_fit_policy': 'Each model is fit once per SKU on data through training_end; weights/scaler stay frozen. At later origins, only observed demand inputs are advanced.',
        },
        'aggregate_metrics': {name: score(all_actual, values_) for name, values_ in predictions.items()},
        'per_sku_metrics': per_sku,
        'limitations': [
            'This is one public online retailer, not a multi-store panel or a representative sample of businesses.',
            'Observed sales are not latent demand when stockouts occur; the dataset has no on-hand inventory or availability data.',
            'Listed UnitPrice/Price is transaction sale price, not unit cost; no verified margin, carrying rate, or capital cost is supplied.',
            'No economic policy effect or profit claim can be computed from this dataset alone.',
            'The 84-day holdout is a chronological external evaluation but is not a blind third-party test; the dataset is public.',
        ],
    }


def main():
    if not ARCHIVE.exists():
        raise FileNotFoundError(f'Download the UCI dataset to {ARCHIVE}; source: {DATASET_URL}')
    report = evaluate_skus(ARCHIVE)
    report['archive_sha256'] = hashlib.sha256(ARCHIVE.read_bytes()).hexdigest()
    report['evaluation_script_sha256'] = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    out = ROOT / 'docs' / 'EXPERIMENT-UCI-ONLINE-RETAIL-II.json'
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print(f"Dataset: {report['dataset']} | SKU={len(report['per_sku_metrics'])} | "
          f"holdout={report['holdout']['start']}..{report['holdout']['end']}")
    for name, metrics in sorted(report['aggregate_metrics'].items(), key=lambda row: row[1]['wape']):
        print(f"{name:<22} WAPE={metrics['wape']:.4f} | MAE={metrics['mae']:.3f} | RMSE={metrics['rmse']:.3f}")
    print(f'Wrote {out}')


if __name__ == '__main__':
    main()
