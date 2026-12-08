"""Replay frozen 28-day forecasts using only pre-September training data."""
import argparse
import hashlib
import importlib.metadata
import json
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))

import numpy as np
from retail_app.forecast_models import MODELS as BASELINES, forecast, score
from retail_app.ml_models import HORIZON, fit, predict

TRAIN_END = date(2026, 8, 31)
EVALUATION_START = date(2026, 9, 1)
EVALUATION_END = date(2026, 10, 31)
ORIGINS = (date(2026, 8, 31), date(2026, 9, 28), date(2026, 10, 26))
ML_MODELS = {'random_forest', 'xgboost', 'lstm'}
BASELINE_MODELS = {'seasonal_naive', 'weekday_mean', 'weighted_weekday', 'weekday_trend'}
TARGETS = ('revenue', 'units', 'orders')


def _display_path(path):
    resolved = Path(path).resolve()
    try:
        return str(resolved.relative_to(ROOT))
    except ValueError:
        return str(resolved)


def _load_evaluation_rows(dataset_path):
    raw = Path(dataset_path).read_bytes()
    dataset = json.loads(raw)
    rows = [
        row for row in dataset.get('rows', [])
        if row.get('day', '') <= EVALUATION_END.isoformat()
    ]
    dates = [date.fromisoformat(row['day']) for row in rows]
    if not dates or dates[0] > date(2022, 1, 1):
        raise ValueError('Dataset must include the complete training history.')
    if dates[-1] != EVALUATION_END:
        raise ValueError('Dataset must include actuals through 2026-10-31.')
    if any(right-left != timedelta(days=1) for left, right in zip(dates, dates[1:])):
        raise ValueError('Dataset dates must be unique and contiguous.')
    if any(date.fromisoformat(row['day']) >= date.fromisoformat(dataset['as_of'][:10]) for row in rows):
        raise ValueError('Dataset contains an incomplete or future day.')
    for target in TARGETS:
        values = np.asarray([row[target] for row in rows], dtype=float)
        if not np.isfinite(values).all():
            raise ValueError(f'Dataset contains non-finite values for {target}.')
        if target != 'revenue' and (values < 0).any():
            raise ValueError(f'Dataset contains negative values for {target}.')
    return raw, dataset, rows, dates


def _window_lengths(dates):
    lengths = []
    available_dates = set(dates)
    for origin in ORIGINS:
        if origin not in dates:
            raise ValueError(f'Forecast origin {origin} is not present in the dataset.')
        first_target = origin + timedelta(days=1)
        if first_target < EVALUATION_START:
            first_target = EVALUATION_START
        last_target = min(origin + timedelta(days=HORIZON), EVALUATION_END)
        length = max(0, (last_target-first_target).days+1)
        if any(first_target+timedelta(days=index) not in available_dates for index in range(length)):
            raise ValueError('The frozen forecast windows must cover the evaluation period exactly.')
        lengths.append(length)
    expected_days = (EVALUATION_END-EVALUATION_START).days+1
    if sum(lengths) != expected_days:
        raise ValueError('The frozen forecast windows must cover the evaluation period exactly.')
    return lengths


def _training_signature(rows):
    return [
        (row['day'], *(float(row[target]) for target in TARGETS))
        for row in rows
        if date.fromisoformat(row['day']) <= TRAIN_END
    ]


def _assert_training_history_matches(replay_rows, selection_rows):
    if _training_signature(replay_rows) != _training_signature(selection_rows):
        raise ValueError(
            'Replay dataset training history through 2026-08-31 differs from '
            'the dataset used for frozen model selection.'
        )


def evaluate_model(target, model, params, values, dates, seed):
    nonnegative = target != 'revenue'
    train_count = sum(day <= TRAIN_END for day in dates)
    if not train_count or dates[train_count-1] != TRAIN_END:
        raise ValueError('Training data must end exactly on 2026-08-31.')

    bundle = None
    if model in ML_MODELS:
        bundle = fit(values[:train_count], dates[:train_count], model, params, seed=seed)

    rows = []
    for origin, horizon in zip(ORIGINS, _window_lengths(dates)):
        history_count = sum(day <= origin for day in dates)
        history_dates = dates[:history_count]
        history_values = values[:history_count]
        if model in ML_MODELS:
            predictions = predict(bundle, history_values, history_dates, nonnegative)
        else:
            future_days = [origin + timedelta(days=step) for step in range(1, HORIZON+1)]
            predictions = np.asarray(
                forecast(list(zip(history_dates, history_values)), future_days, model),
                dtype=float,
            )
            if nonnegative:
                predictions = np.maximum(predictions, 0)
        if len(predictions) != HORIZON or not np.isfinite(predictions).all():
            raise ValueError(f'{model} returned an invalid {HORIZON}-day forecast.')

        for lead in range(1, horizon+1):
            target_day = origin + timedelta(days=lead)
            if target_day < EVALUATION_START:
                continue
            index = dates.index(target_day)
            rows.append({
                'day': target_day.isoformat(),
                'origin': origin.isoformat(),
                'lead': lead,
                'actual': float(values[index]),
                'prediction': float(predictions[lead-1]),
            })

    expected_days = (EVALUATION_END-EVALUATION_START).days+1
    if len(rows) != expected_days:
        raise ValueError(f'{model}/{target} scored {len(rows)} days; expected {expected_days}.')
    return rows


def _summarize(rows):
    actual = [row['actual'] for row in rows]
    predicted = [row['prediction'] for row in rows]
    by_origin = []
    for origin in ORIGINS:
        selected = [row for row in rows if row['origin'] == origin.isoformat()]
        if selected:
            by_origin.append({
                'origin': origin.isoformat(),
                'scored_days': len(selected),
                'metrics': score(
                    [row['actual'] for row in selected],
                    [row['prediction'] for row in selected],
                ),
            })
    by_lead_week = []
    for week in range(1, 5):
        selected = [row for row in rows if (week-1)*7 < row['lead'] <= week*7]
        if selected:
            by_lead_week.append({
                'lead_week': week,
                'scored_days': len(selected),
                'metrics': score(
                    [row['actual'] for row in selected],
                    [row['prediction'] for row in selected],
                ),
            })
    return {
        'metrics': score(actual, predicted),
        'by_origin': by_origin,
        'by_lead_week': by_lead_week,
        'scored_days': len(rows),
        'rows': rows,
    }


def run(dataset_path, frozen_report_path, output_path):
    output_path = Path(output_path)
    if not output_path.is_absolute():
        output_path = ROOT/output_path
    if output_path.exists():
        raise FileExistsError(f'Refusing to overwrite existing evaluation artifact: {output_path}')

    dataset_raw, dataset, rows, dates = _load_evaluation_rows(dataset_path)
    frozen_raw = Path(frozen_report_path).read_bytes()
    frozen = json.loads(frozen_raw)
    selection_dataset_sha256 = frozen.get('dataset_sha256')
    if not isinstance(selection_dataset_sha256, str) or len(selection_dataset_sha256) != 64:
        raise ValueError('Frozen report must contain the selection dataset SHA-256.')
    selection_dataset_path = (
        ROOT/'artifacts'/'ml'/f'dataset-{selection_dataset_sha256[:16]}.json'
    )
    if not selection_dataset_path.exists():
        raise FileNotFoundError(
            f'Frozen selection dataset snapshot is missing: {selection_dataset_path}'
        )
    selection_raw, _, selection_rows, _ = _load_evaluation_rows(selection_dataset_path)
    if hashlib.sha256(selection_raw).hexdigest() != selection_dataset_sha256:
        raise ValueError('Frozen selection dataset snapshot checksum does not match the report.')
    _assert_training_history_matches(rows, selection_rows)
    validation_origins = [date.fromisoformat(value) for value in frozen['protocol']['validation_origins']]
    if not validation_origins or max(validation_origins) >= EVALUATION_START:
        raise ValueError('Model selection must use validation data strictly before September.')
    if frozen['protocol']['horizon'] != HORIZON:
        raise ValueError('Frozen model report horizon does not match the implementation.')
    seed = int(frozen['protocol']['seed'])
    if _window_lengths(dates) != [28, 28, 5]:
        raise ValueError('Expected forecast windows of 28, 28 and 5 scored days.')

    report = {
        'created_at': datetime.now(timezone.utc).isoformat(),
        'protocol': {
            'name': 'frozen_model_28_day_rolling_replay',
            'status': 'retrospective_reanalysis',
            'training_data_end': TRAIN_END.isoformat(),
            'evaluation_start': EVALUATION_START.isoformat(),
            'evaluation_end': EVALUATION_END.isoformat(),
            'horizon_days': HORIZON,
            'origins_last_observed_day': [origin.isoformat() for origin in ORIGINS],
            'scored_days_per_origin': [28, 28, 5],
            'model_policy': (
                'Fit each ML target/model once on observations through 2026-08-31. '
                'Keep model weights, scaler, feature configuration and hyperparameters fixed. '
                'At later origins, use only actual observations available through that origin '
                'as forecast inputs; do not refit or tune.'
            ),
            'baseline_policy': (
                'Recompute history-based baseline forecasts at each origin from observations '
                'available through that origin.'
            ),
            'selection_policy': (
                'Use the existing model-family configurations selected on validation origins '
                'strictly before 2026-09-01; do not select a winner using this evaluation.'
            ),
            'analyst_blind': False,
            'historical_period_previously_viewed': True,
            'limitations': [
                'The September-October 2026 period has been viewed in earlier analyses; this is not a blind or independent holdout.',
                'The final origin contributes only five scored days to stop at 2026-10-31.',
                'Data are simulated and results do not establish performance on real retail businesses.',
            ],
        },
        'dataset': {
            'origin': dataset.get('origin'),
            'as_of': dataset['as_of'],
            'start': dates[0].isoformat(),
            'training_end': TRAIN_END.isoformat(),
            'evaluation_end': dates[-1].isoformat(),
            'source_sha256': hashlib.sha256(dataset_raw).hexdigest(),
            'source_path': _display_path(dataset_path),
            'scored_days': sum(day >= EVALUATION_START for day in dates),
        },
        'frozen_selection': {
            'source_path': _display_path(frozen_report_path),
            'source_sha256': hashlib.sha256(frozen_raw).hexdigest(),
            'dataset_path': _display_path(selection_dataset_path),
            'dataset_sha256': selection_dataset_sha256,
            'training_history_matches_replay_dataset': True,
            'validation_origins': [day.isoformat() for day in validation_origins],
            'seed': seed,
        },
        'runtime': {
            'python': sys.version.split()[0],
            'packages': {
                name: importlib.metadata.version(name)
                for name in ('numpy', 'scikit-learn', 'xgboost', 'torch')
            },
        },
        'evaluation_source_sha256': {
            'scripts/evaluate_frozen_forecast_replay.py': hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
            'src/retail_app/ml_models.py': hashlib.sha256((ROOT/'src/retail_app/ml_models.py').read_bytes()).hexdigest(),
            'src/retail_app/forecast_models.py': hashlib.sha256((ROOT/'src/retail_app/forecast_models.py').read_bytes()).hexdigest(),
        },
        'targets': {},
    }

    for target in TARGETS:
        values = np.asarray([row[target] for row in rows], dtype=float)
        frozen_target = frozen['targets'][target]
        configs = {
            entry['model']: {
                'params': entry.get('params', {}),
                'validation': entry.get('validation'),
            }
            for entry in frozen_target['evaluation']
        }
        required_models = ML_MODELS | BASELINE_MODELS
        missing_models = required_models.difference(configs)
        if missing_models:
            raise ValueError(
                f'Frozen report is missing required models for {target}: '
                f'{", ".join(sorted(missing_models))}.'
            )
        if not BASELINE_MODELS.issubset(BASELINES):
            raise ValueError('The frozen baseline set is not supported by forecast_models.')
        target_report = {
            'validation_winner': frozen_target['selected_model'],
            'models': {},
        }
        for model in sorted(required_models):
            selection = configs[model]
            print(f'Fitting/evaluating {target}/{model}', flush=True)
            forecast_rows = evaluate_model(
                target, model, selection['params'], values, dates, seed,
            )
            target_report['models'][model] = {
                'params': selection['params'],
                'validation': selection['validation'],
                **_summarize(forecast_rows),
            }
        report['targets'][target] = target_report

    if output_path.exists():
        raise FileExistsError(f'Refusing to overwrite existing evaluation artifact: {output_path}')
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False),
        encoding='utf-8',
    )
    for target, result in report['targets'].items():
        print(f"\n{target} (validation winner: {result['validation_winner']})")
        for model, metrics in sorted(result['models'].items()):
            print(
                f"  {model:20} WAPE={metrics['metrics']['wape']:.2%} "
                f"MAE={metrics['metrics']['mae']:.3f} "
                f"RMSE={metrics['metrics']['rmse']:.3f}"
            )
    print(f'\nSaved retrospective replay: {output_path}')
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        '--dataset',
        type=Path,
        default=ROOT/'artifacts/ml/dataset-a2ae3b9ae4b94866.json',
    )
    parser.add_argument('--frozen-report', type=Path, default=ROOT/'docs/ml-evaluation.json')
    parser.add_argument('--output', type=Path, default=None)
    arguments = parser.parse_args()
    output = arguments.output
    if output is None:
        run_id = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
        output = ROOT/'artifacts/ml'/f'frozen-forecast-replay-{run_id}.json'
    run(arguments.dataset, arguments.frozen_report, output)
