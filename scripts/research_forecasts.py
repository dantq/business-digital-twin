"""Development-only EDA and seeded feature ablation. Never evaluates the old test."""
import hashlib,json,sys,time
from pathlib import Path
from datetime import date,datetime,timezone,timedelta
import numpy as np
from importlib.metadata import version
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
from retail_app.ml_models import fit,predict
from retail_app.forecast_models import forecast,score

def validate(rows,as_of):
    if not rows:raise ValueError('Empty dataset')
    dates=[date.fromisoformat(r['day']) for r in rows]
    if any(b-a!=timedelta(days=1) for a,b in zip(dates,dates[1:])):
        raise ValueError('Missing, duplicate or unordered dates')
    if dates[-1]>=date.fromisoformat(as_of[:10]):raise ValueError('Incomplete day')
    for target in ('revenue','units','orders'):
        values=np.array([r[target] for r in rows],dtype=float)
        if not np.isfinite(values).all():raise ValueError('Nonfinite values')
        if target!='revenue' and (values<0).any():raise ValueError('Negative count')
    return dates

def describe(values,dates):
    q1,q3=np.quantile(values,[.25,.75]);iqr=q3-q1
    return dict(count=len(values),mean=float(values.mean()),std=float(values.std()),
        minimum=float(values.min()),maximum=float(values.max()),
        quantiles={str(q):float(np.quantile(values,q)) for q in (.05,.25,.5,.75,.95)},
        zeros=int((values==0).sum()),negatives=int((values<0).sum()),
        iqr_flags=int(((values<q1-1.5*iqr)|(values>q3+1.5*iqr)).sum()),
        weekday_mean={str(w):float(np.mean([v for v,d in zip(values,dates) if d.weekday()==w])) for w in range(7)},
        lag_correlations={str(lag):float(np.corrcoef(values[lag:],values[:-lag])[0,1]) if values[lag:].std()>0 and values[:-lag].std()>0 else None for lag in (1,7,28)})

def run():
    path=ROOT/'artifacts/ml'/(ROOT/'artifacts/ml/dataset-current.txt').read_text().strip()
    raw=path.read_bytes();dataset=json.loads(raw)
    validate(dataset['rows'],dataset['as_of'])
    # Freeze the exact development boundary used before the previously inspected test.
    rows=[r for r in dataset['rows'] if r['day']<='2026-08-09']
    dates=validate(rows,dataset['as_of']);n=len(rows)
    cuts=[n-84,n-56,n-28]
    if min(cuts)<365:raise ValueError('Insufficient development history')
    run_id=datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    folder=ROOT/'artifacts/ml'/('research-'+run_id);folder.mkdir()
    report=dict(run_id=run_id,dataset_sha256=hashlib.sha256(raw).hexdigest(),
        packages={p:version(p) for p in ('numpy','scikit-learn')},
        phase='development_only',development_end=str(dates[-1]),
        excluded_old_test='2026-08-10 through 2026-11-01',
        protocol=dict(horizon=28,seeds=[17,42,73],cuts=[str(dates[c]) for c in cuts],
        model='random_forest',params=dict(n_estimators=80,max_depth=8,min_samples_leaf=5)),targets={})
    for target in ('revenue','units','orders'):
        values=np.array([r[target] for r in rows],dtype=float)
        results=[]
        variants=[(g,s) for g in ('all','no_calendar','no_rolling','lags_only') for s in (17,42,73)]
        variants += [('weighted_weekday',None),('seasonal_naive',None)]
        for group,seed in variants:
            print(target,group,seed,flush=True);predictions=[];started=time.perf_counter()
            for cut in cuts:
                if seed is None:
                    p=np.array(forecast(list(zip(dates[:cut],values[:cut])),dates[cut:cut+28],group))
                    if target!='revenue':p=np.maximum(p,0)
                else:
                    bundle=fit(values[:cut],dates[:cut],'random_forest',report['protocol']['params'],seed=seed,feature_group=group)
                    p=predict(bundle,values[:cut],dates[:cut],target!='revenue')
                predictions.extend(dict(day=str(dates[cut+i]),origin=str(dates[cut-1]),lead=i+1,actual=float(values[cut+i]),prediction=float(v)) for i,v in enumerate(p))
            results.append(dict(variant=group,seed=seed,seconds=time.perf_counter()-started,
                metrics=score([r['actual'] for r in predictions],[r['prediction'] for r in predictions]),rows=predictions))
        summary=[]
        for group in dict.fromkeys(r['variant'] for r in results):
            subset=[r for r in results if r['variant']==group]
            summary.append(dict(variant=group,runs=len(subset),
                mae_mean=float(np.mean([r['metrics']['mae'] for r in subset])),
                mae_seed_std=float(np.std([r['metrics']['mae'] for r in subset])),
                wape_mean=float(np.mean([r['metrics']['wape'] for r in subset]))))
        report['targets'][target]=dict(eda=describe(values,dates),summary=summary,experiments=results)
        (folder/'progress.json').write_text(json.dumps(report,indent=2,allow_nan=False),encoding='utf-8')
    report['limitations']=['Same simulated dataset; model seeds do not measure generator uncertainty.',
        'Development results only. Old test is already inspected and is not a fresh final test.',
        'Ablation measures retrained feature-group utility, not causal effects.',
        'IQR flags are descriptive and do not automatically remove observations.']
    (folder/'report.json').write_text(json.dumps(report,indent=2,allow_nan=False),encoding='utf-8')
    lines=['# Nghiên cứu dự báo — vòng phát triển','',
        'Dữ liệu phân tích đến 09/08/2026. Không dùng tập test cũ để chọn cấu hình.',
        'Seed 17/42/73 là seed mô hình, không phải ba bộ dữ liệu độc lập.','']
    for target,result in report['targets'].items():
        lines += ['## '+target,'','| Biến thể | MAE trung bình | Độ lệch MAE giữa seed | WAPE trung bình |','|---|---:|---:|---:|']
        for r in result['summary']:lines.append(f"| {r['variant']} | {r['mae_mean']:.2f} | {r['mae_seed_std']:.2f} | {r['wape_mean']:.2%} |")
        lines += ['']
    lines += ['Đây là đánh giá phát triển, chưa phải kết quả kiểm chứng độc lập.',
              f"[Báo cáo chi tiết](../{(folder/'report.json').relative_to(ROOT).as_posix()})"]
    (ROOT/'docs/RESEARCH-RESULTS.md').write_text('\n'.join(lines),encoding='utf-8')
    print('COMPLETE',folder,flush=True)

if __name__=='__main__':run()
