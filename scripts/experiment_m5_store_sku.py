"""Temporal store-SKU evaluation for the official Kaggle M5 files."""
import csv
import hashlib
import heapq
import json
import re
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))

from retail_app.forecast_models import MODELS as BASELINES, forecast, score
from retail_app.ml_models import fit, predict

sys.stdout.reconfigure(encoding='utf-8')

DATA_DIR = ROOT / 'artifacts' / 'external' / 'm5'
SALES_FILE = 'sales_train_validation.csv'
CALENDAR_FILE = 'calendar.csv'
PRICES_FILE = 'sell_prices.csv'
DATA_PAGE = 'https://www.kaggle.com/competitions/m5-forecasting-accuracy/data'
PARTICIPANTS_GUIDE = 'https://www.unic.ac.cy/iff/research/forecasting/m-competitions/m5/'
HORIZON = 28
FOLDS = 3
SKU_LIMIT = 20
ML_CONFIGS = {
    'random_forest': {'n_estimators': 120, 'max_depth': 12, 'min_samples_leaf': 10},
    'xgboost': {'n_estimators': 140, 'max_depth': 3, 'learning_rate': 0.03, 'reg_lambda': 20},
    'gru': {'hidden': 16, 'epochs': 12, 'lr': 0.001},
}


def day_columns(headers):
    pairs = []
    for column in headers:
        match = re.fullmatch(r'd_(\d+)', column or '')
        if match:
            pairs.append((int(match.group(1)), column))
    pairs.sort()
    if not pairs or [number for number, _ in pairs] != list(range(1, len(pairs) + 1)):
        raise ValueError('M5 sales file must contain contiguous d_1..d_N columns')
    return [column for _, column in pairs]


def temporal_origins(day_count, horizon=HORIZON, folds=FOLDS):
    holdout_days = horizon * folds
    if day_count <= holdout_days:
        raise ValueError('M5 history must be longer than the complete temporal holdout')
    first_test_index = day_count - holdout_days
    return [
        (first_test_index + fold * horizon, first_test_index + (fold + 1) * horizon)
        for fold in range(folds)
    ]


def _read_calendar(path, sales_days):
    mapping = {}
    with Path(path).open('r', encoding='utf-8-sig', newline='') as stream:
        reader = csv.DictReader(stream)
        if not reader.fieldnames or not {'d', 'date', 'wm_yr_wk'}.issubset(reader.fieldnames):
            raise ValueError('M5 calendar.csv must have d, date and wm_yr_wk columns')
        for row in reader:
            if row['d'] in sales_days:
                mapping[row['d']] = {
                    'date': date.fromisoformat(row['date']),
                    'wm_yr_wk': row['wm_yr_wk'],
                }
    if set(mapping) != set(sales_days):
        raise ValueError('Calendar dates do not align with sales day columns')
    return mapping


def _select_top_series(sales_path, day_count, cutoff_index, limit=SKU_LIMIT):
    heap = []
    with Path(sales_path).open('r', encoding='utf-8-sig', newline='') as stream:
        reader = csv.DictReader(stream)
        expected = {'item_id', 'dept_id', 'cat_id', 'store_id', 'state_id'}
        if not reader.fieldnames or not expected.issubset(reader.fieldnames):
            raise ValueError('M5 sales file is missing required store/item metadata columns')
        days = day_columns(reader.fieldnames)
        if len(days) != day_count:
            raise ValueError('M5 day columns changed while selecting series')
        for row in reader:
            values = [int(row[column] or 0) for column in days]
            if any(value < 0 for value in values):
                raise ValueError('M5 unit sales must be nonnegative')
            training_volume = sum(values[:cutoff_index])
            # Retain only top training-period series; future values do not affect selection.
            identity = (row['store_id'], row['item_id'])
            entry = (training_volume, identity, {
                'item_id': row['item_id'],
                'dept_id': row['dept_id'],
                'cat_id': row['cat_id'],
                'store_id': row['store_id'],
                'state_id': row['state_id'],
                'sales': values,
            })
            if len(heap) < limit:
                heapq.heappush(heap, entry)
            elif entry[:2] > heap[0][:2]:
                heapq.heapreplace(heap, entry)
    return [entry[2] for entry in sorted(heap, key=lambda value: (-value[0], value[1]))]


def _price_coverage(prices_path, calendar, selected_series):
    combinations = {(row['store_id'], row['item_id']) for row in selected_series}
    weeks = {value['wm_yr_wk'] for value in calendar.values()}
    observations = {key: 0 for key in combinations}
    positive_prices = 0
    with Path(prices_path).open('r', encoding='utf-8-sig', newline='') as stream:
        reader = csv.DictReader(stream)
        required = {'store_id', 'item_id', 'wm_yr_wk', 'sell_price'}
        if not reader.fieldnames or not required.issubset(reader.fieldnames):
            raise ValueError('M5 sell_prices.csv is missing expected columns')
        for row in reader:
            key = (row['store_id'], row['item_id'])
            if key in combinations and row['wm_yr_wk'] in weeks and row['sell_price']:
                value = float(row['sell_price'])
                if value > 0:
                    observations[key] += 1
                    positive_prices += 1
    return {
        'series_with_any_price': sum(count > 0 for count in observations.values()),
        'selected_series': len(selected_series),
        'positive_price_records_for_selected_series': positive_prices,
        'price_is_sale_price_not_unit_cost': True,
    }


def evaluate_files(data_dir=DATA_DIR):
    data_dir = Path(data_dir)
    sales_path = data_dir / SALES_FILE
    calendar_path = data_dir / CALENDAR_FILE
    prices_path = data_dir / PRICES_FILE
    missing = [path.name for path in (sales_path, calendar_path, prices_path) if not path.is_file()]
    if missing:
        raise FileNotFoundError(
            'Missing official M5 files: ' + ', '.join(missing)
            + f'. Download after accepting the Kaggle Competition Rules and place them in {data_dir}.'
        )

    with sales_path.open('r', encoding='utf-8-sig', newline='') as stream:
        headers = next(csv.reader(stream), None)
    if not headers:
        raise ValueError('M5 sales file is empty')
    days = day_columns(headers)
    origins = temporal_origins(len(days))
    first_cutoff, _ = origins[0]
    series = _select_top_series(sales_path, len(days), first_cutoff)
    if len(series) < 5:
        raise ValueError('At least five eligible store-item series are required')
    calendar = _read_calendar(calendar_path, days)
    price_coverage = _price_coverage(prices_path, calendar, series)

    all_actual = []
    predictions = {
        **{name: [] for name in BASELINES},
        **{name: [] for name in ML_CONFIGS},
    }
    per_series = {}
    for item in series:
        values = item['sales']
        training_values = values[:first_cutoff]
        training_dates = [calendar[column]['date'] for column in days[:first_cutoff]]
        if any((right - left).days != 1 for left, right in zip(training_dates, training_dates[1:])):
            raise ValueError('M5 calendar sales dates must be contiguous daily dates')
        bundles = {
            name: fit(training_values, training_dates, name, params, seed=42, feature_group='classic')
            for name, params in ML_CONFIGS.items()
        }
        series_actual = []
        series_predictions = {name: [] for name in predictions}
        for start_index, end_index in origins:
            observed_values = values[:start_index]
            observed_dates = [calendar[column]['date'] for column in days[:start_index]]
            target_days = [calendar[column]['date'] for column in days[start_index:end_index]]
            actual = values[start_index:end_index]
            for name in BASELINES:
                forecast_history = list(zip(observed_dates, observed_values))
                predicted = [max(0.0, value) for value in forecast(forecast_history, target_days, name)]
                series_predictions[name].extend(predicted)
            for name, bundle in bundles.items():
                predicted = predict(bundle, observed_values, observed_dates, nonnegative=True)
                series_predictions[name].extend(float(value) for value in predicted)
            series_actual.extend(actual)
        key = f"{item['store_id']}::{item['item_id']}"
        per_series[key] = {
            'store_id': item['store_id'],
            'item_id': item['item_id'],
            'department': item['dept_id'],
            'category': item['cat_id'],
            'state': item['state_id'],
            'training_units': sum(training_values),
            'holdout_units': sum(series_actual),
            'metrics': {name: score(series_actual, values_) for name, values_ in series_predictions.items()},
        }
        all_actual.extend(series_actual)
        for name in predictions:
            predictions[name].extend(series_predictions[name])

    return {
        'dataset': 'M5 Forecasting - Accuracy (official Kaggle competition files)',
        'source_url': DATA_PAGE,
        'participants_guide': PARTICIPANTS_GUIDE,
        'source_attribution': 'Walmart item-level sales aggregated across stores; M5 organizers describe 42,840 hierarchical series and explanatory price/calendar variables.',
        'access_and_license': 'Kaggle page marks data as Subject to Competition Rules; user must sign in and accept the current rules. Not an open CC license. Do not redistribute raw files or assume reuse rights beyond the rules.',
        'target_definition': 'Daily unit sales for one store-item series; missing/zero sales in the wide Kaggle series are treated as zero.',
        'selection': f'Top {len(series)} store-item series by units before first holdout origin; no holdout-based ranking.',
        'temporal_protocol': {
            'day_columns': len(days),
            'training_cutoff_column': days[first_cutoff - 1],
            'origins': [
                {
                    'train_through_column': days[start_index - 1],
                    'test_start_column': days[start_index],
                    'test_end_column': days[end_index - 1],
                    'test_start_date': str(calendar[days[start_index]]['date']),
                    'test_end_date': str(calendar[days[end_index - 1]]['date']),
                    'days': end_index - start_index,
                }
                for start_index, end_index in origins
            ],
            'ml_fit_policy': 'Each frozen ML model is fit once per selected store-item using history before the first holdout origin; later origins advance actual inputs only. No refit or tuning on holdout.',
            'baseline_policy': 'Statistical baselines are recomputed from observed history at each origin.',
        },
        'frozen_ml_configurations': ML_CONFIGS,
        'ml_seed': 42,
        'price_coverage': price_coverage,
        'aggregate_metrics': {name: score(all_actual, values_) for name, values_ in predictions.items()},
        'per_series_metrics': per_series,
        'limitations': [
            'Public competition holdout dates and labels are historically published; this is not a blind test against the project author.',
            'M5 includes sales and listed retail sell prices, but no unit acquisition cost, verified margin, inventory-on-hand, stockout flag or capital cost.',
            'Sales are not latent demand when availability is constrained; real inventory policy profit cannot be calculated from these files.',
            'This is one retailer and a selected subset of high-volume store-item series; results do not prove general business performance.',
            'Only the three official files required by this evaluation are used; competition rules govern access and permitted use.',
        ],
    }


def main():
    report = evaluate_files()
    source_files = (DATA_DIR / SALES_FILE, DATA_DIR / CALENDAR_FILE, DATA_DIR / PRICES_FILE)
    report['source_file_sha256'] = {
        path.name: hashlib.sha256(path.read_bytes()).hexdigest()
        for path in source_files
    }
    report['evaluation_script_sha256'] = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    output = ROOT / 'docs' / 'EXPERIMENT-M5-STORE-SKU.json'
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print(f"M5 series={len(report['per_series_metrics'])}; "
          f"origins={len(report['temporal_protocol']['origins'])}; "
          f"price series={report['price_coverage']['series_with_any_price']}")
    for name, metrics in sorted(report['aggregate_metrics'].items(), key=lambda row: row[1]['wape']):
        print(f'{name:<22} WAPE={metrics["wape"]:.4f} | MAE={metrics["mae"]:.3f}')
    print(f'Wrote {output}')


if __name__ == '__main__':
    main()
