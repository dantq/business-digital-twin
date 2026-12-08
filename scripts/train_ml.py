"""Bounded chronological search, untouched rolling test, then final refit."""
import sys
import json
import hashlib
import argparse
import time
from pathlib import Path
from datetime import date, timedelta, datetime, timezone
from importlib.metadata import version
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'src'))
import numpy as np
from retail_app.ml_models import fit, predict, save, load, HORIZON
from retail_app.forecast_models import forecast, score, MODELS

SEARCH = {
    'random_forest': [dict(n_estimators=80, max_depth=8, min_samples_leaf=5),
                      dict(n_estimators=120, max_depth=12, min_samples_leaf=10)],
    'extra_trees': [dict(n_estimators=100, max_depth=8, min_samples_leaf=5),
                    dict(n_estimators=160, max_depth=12, min_samples_leaf=10)],
    'xgboost': [dict(n_estimators=80, max_depth=3, learning_rate=.05, reg_lambda=10),
                dict(n_estimators=140, max_depth=3, learning_rate=.03, reg_lambda=20)],
    'lstm': [dict(hidden=16, epochs=12, lr=.001), dict(hidden=32, epochs=24, lr=.001)],
    'gru': [dict(hidden=16, epochs=12, lr=.001), dict(hidden=32, epochs=24, lr=.001)],
}


def split_origins(n):
    if n < 365+6*HORIZON:
        raise ValueError('Need at least 533 complete days for this evaluation protocol')
    return ([n-k*HORIZON for k in (6, 5, 4)], [n-k*HORIZON for k in (3, 2, 1)])


def baseline(values, dates, cut, name, nonnegative):
    history = list(zip(dates[:cut], values[:cut]))
    days = [dates[cut-1]+timedelta(days=i) for i in range(1, HORIZON+1)]
    p = np.asarray(forecast(history, days, name))
    return np.maximum(p, 0) if nonnegative else p


def backtest(values, dates, cuts, kind, params, nonnegative):
    rows, elapsed = [], 0
    for cut in cuts:
        before = time.perf_counter()
        if kind in MODELS:
            predictions = baseline(values, dates, cut, kind, nonnegative)
        else:
            bundle = fit(values[:cut], dates[:cut], kind, params)
            predictions = predict(bundle, values[:cut], dates[:cut], nonnegative)
        elapsed += time.perf_counter()-before
        rows.extend(dict(day=str(dates[cut+i]), origin=str(dates[cut-1]), lead=i+1,
                         actual=float(values[cut+i]), prediction=float(p)) for i,p in enumerate(predictions))
    metrics = score([r['actual'] for r in rows], [r['prediction'] for r in rows])
    weekly = []
    for week in range(4):
        subset = [r for r in rows if week*7 < r['lead'] <= (week+1)*7]
        weekly.append(dict(week=week+1, **score([r['actual'] for r in subset], [r['prediction'] for r in subset])))
    return dict(metrics=metrics, weekly=weekly, rows=rows, seconds=round(elapsed, 3))


def atomic_json(path, value):
    temp = path.with_suffix('.tmp')
    temp.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False), encoding='utf-8')
    temp.replace(path)


def run(dataset_path, output, targets):
    raw = dataset_path.read_bytes()
    dataset = json.loads(raw)
    dates = [date.fromisoformat(r['day']) for r in dataset['rows']]
    if any(b-a != timedelta(days=1) for a,b in zip(dates,dates[1:])):
        raise ValueError('Daily dates must be contiguous and unique')
    if dates[-1] >= date.fromisoformat(dataset['as_of'][:10]):
        raise ValueError('Dataset contains incomplete/future days')
    validation, test = split_origins(len(dates))
    fingerprint = hashlib.sha256(raw).hexdigest()
    run_id = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')+'-'+fingerprint[:8]
    model_dir = ROOT/'artifacts/ml'/run_id
    model_dir.mkdir(parents=True)
    report = dict(run_id=run_id, as_of=dataset['as_of'], origin=dataset['origin'],
                  dataset_sha256=fingerprint, days=len(dates), train_end=str(dates[-1]),
                  packages={p:version(p) for p in ('numpy','scikit-learn','xgboost','torch')},
                  protocol=dict(horizon=28, lookback=56, seed=42, selection_metric='validation_mae',
                    validation_origins=[str(dates[i-1]) for i in validation],
                    test_origins=[str(dates[i-1]) for i in test],
                    test_policy='Parameters frozen before test; retrain at each origin on observed past only.'), targets={})
    for target in targets:
        print('TARGET '+target, flush=True)
        values = np.asarray([r[target] for r in dataset['rows']], dtype=float)
        nonnegative = target != 'revenue'
        tuning = []
        for kind, configs in SEARCH.items():
            for index, params in enumerate(configs):
                print(f'  validation {kind} config {index+1}', flush=True)
                result = backtest(values, dates, validation, kind, params, nonnegative)
                tuning.append(dict(model=kind, config=index, params=params, **result))
                print('    WAPE '+str(result['metrics']['wape']), flush=True)
        best = [min([r for r in tuning if r['model']==kind], key=lambda r:r['metrics']['mae']) for kind in SEARCH]
        for kind in MODELS:
            best.append(dict(model=kind, params={}, **backtest(values,dates,validation,kind,{},nonnegative)))
        # Freeze winner now, BEFORE looking at any final test results.
        winner = min(best, key=lambda r:r['metrics']['mae'])['model']
        evaluation, forecasts, artifacts = [], {}, {}
        for selected in best:
            kind, params = selected['model'], selected['params']
            print('  test and refit '+kind, flush=True)
            result = backtest(values, dates, test, kind, params, nonnegative)
            residuals = sorted(abs(r['actual']-r['prediction']) for r in selected['rows'])
            spread = residuals[min(len(residuals)-1, int(np.ceil(.9*len(residuals)))-1)]
            result['coverage_validation_band'] = sum(abs(r['actual']-r['prediction'])<=spread for r in result['rows'])/len(result['rows'])
            evaluation.append(dict(model=kind, params=params, validation=selected['metrics'], **result))
            if kind in MODELS:
                predictions = baseline(values,dates,len(values),kind,nonnegative)
            else:
                bundle = fit(values,dates,kind,params)
                predictions = predict(bundle,values,dates,nonnegative)
                path = model_dir/(target+'-'+kind+('.pt' if kind in {'lstm', 'gru'} else '.joblib'))
                save(bundle,path)
                restored = predict(load(path,kind),values,dates,nonnegative)
                if not np.allclose(predictions,restored,rtol=1e-6,atol=.01):
                    raise AssertionError('Saved model failed prediction round-trip')
                artifacts[kind] = dict(path=str(path.relative_to(ROOT)),sha256=hashlib.sha256(path.read_bytes()).hexdigest())
            forecasts[kind] = [dict(day=str(dates[-1]+timedelta(days=i+1)), prediction=float(p),
                                   low=max(0,float(p-spread)) if nonnegative else float(p-spread), high=float(p+spread))
                               for i,p in enumerate(predictions)]
        report['targets'][target] = dict(selected_model=winner,
            tuning=[{k:v for k,v in r.items() if k!='rows'} for r in tuning],
            evaluation=evaluation, forecasts=forecasts, artifacts=artifacts)
        atomic_json(model_dir/'progress.json',report)
    report['limitations'] = ['Simulated data; accuracy does not establish real-business performance.',
        'Only calendar and past target values; no promotion, holiday or stockout correction.',
        'Empirical bands use validation residuals; coverage is not guaranteed.',
        'All models are refit on full history after testing; selection uses validation only.']
    atomic_json(output,report)
    atomic_json(model_dir/'report.json',report)
    print('COMPLETE '+str(output),flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--dataset',type=Path)
    parser.add_argument('--output',type=Path,default=ROOT/'docs/ml-evaluation.json')
    parser.add_argument('--targets',nargs='+',choices=['revenue','units','orders'],default=['revenue','units','orders'])
    args = parser.parse_args()
    path = args.dataset or ROOT/'artifacts/ml'/(ROOT/'artifacts/ml/dataset-current.txt').read_text(encoding='utf-8').strip()
    run(path,args.output,args.targets)
