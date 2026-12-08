"""Freeze forecasts for a future 28-day test before reading its realized outcomes."""
import hashlib,json,sys
from pathlib import Path
from datetime import date,timedelta,datetime,timezone
from importlib.metadata import version
import numpy as np
from research_forecasts import ROOT,validate
from retail_app.ml_models import fit,predict,save
from retail_app.forecast_models import forecast,MODELS

TREE=ROOT/'artifacts/ml/tuning-20261111T142506588603Z/report.json'
LSTM=ROOT/'artifacts/ml/lstm-tuning-20261111T144653488938Z/report.json'
START=date(2026,11,15);END=date(2026,12,12);CUTOFF=START-timedelta(days=1)

def atomic(path,value):
 temp=path.with_suffix('.tmp');temp.write_text(json.dumps(value,indent=2,allow_nan=False),encoding='utf-8');temp.replace(path)

def run():
 if (ROOT/'artifacts/ml/future-test-current.json').exists():
  raise FileExistsError('A future-test forecast is already locked; do not replace it')
 dataset_path=ROOT/'artifacts/ml'/(ROOT/'artifacts/ml/dataset-current.txt').read_text().strip()
 raw=dataset_path.read_bytes();dataset=json.loads(raw);dates=validate(dataset['rows'],dataset['as_of'])
 cutoff_rows=[r for r in dataset['rows'] if r['day']<=str(CUTOFF)]
 train_dates=validate(cutoff_rows,dataset['as_of'])
 if train_dates[-1]!=CUTOFF:raise ValueError(f'Missing complete training day {CUTOFF}')
 if date.fromisoformat(dataset['as_of'][:10])<START:raise ValueError(f'Checkpoint must reach test start {START}')
 if not TREE.exists() or not LSTM.exists():raise FileNotFoundError('Selected tuning reports missing')
 tree=json.loads(TREE.read_text());lstm=json.loads(LSTM.read_text())
 folder=ROOT/'artifacts/ml'/('future-test-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ'));folder.mkdir()
 run=dict(protocol='pre-registered fixed horizon; no refit or selection after test starts',
  train_through=str(CUTOFF),test_start=str(START),test_end=str(END),horizon=28,
  trained_as_of=dataset['as_of'],origin=dataset['origin'],
  training_dataset_sha256=hashlib.sha256(raw).hexdigest(),
  selection_sources={str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest() for p in (TREE,LSTM)},
  source_sha256={p:hashlib.sha256((ROOT/p).read_bytes()).hexdigest() for p in ('scripts/lock_future_forecasts.py','src/retail_app/ml_models.py','src/retail_app/forecast_models.py')},
  packages={p:version(p) for p in ('numpy','scikit-learn','xgboost','torch')},
  candidates={},forecasts={})
 days=[START+timedelta(days=i) for i in range(28)]
 for target in ('revenue','units','orders'):
  values=np.array([r[target] for r in cutoff_rows],dtype=float);models=[]
  for family,report in (('random_forest',tree),('xgboost',tree),('lstm',lstm)):
   index=report['targets'][target]['selected'][family]
   candidate=next(c for c in report['targets'][target]['candidates'] if c['model']==family and c['config']==index)
   params=candidate['params'];seeds=report['protocol']['seeds'];models.append((family,params,seeds,candidate))
  run['forecasts'][target]={}
  for family,params,seeds,candidate in models:
   run['candidates'].setdefault(family,{})[target]=dict(params=params,config=candidate['config'],seeds=seeds,
    selection_report=str((TREE if family!='lstm' else LSTM).relative_to(ROOT)))
   run['forecasts'][target][family]={}
   for seed in seeds:
    print(target,family,seed,flush=True)
    bundle=fit(values,train_dates,family,params,seed=seed)
    prediction=predict(bundle,values,train_dates,target!='revenue')
    run['forecasts'][target][family][str(seed)]=[float(v) for v in prediction]
  for baseline in MODELS:
   p=forecast(list(zip(train_dates,values)),days,baseline)
   if target!='revenue':p=np.maximum(p,0)
   run['forecasts'][target][baseline]={'fixed':[float(v) for v in p]}
  run['candidates'].setdefault('baselines',{})[target]={b:{} for b in MODELS}
  atomic(folder/'progress.json',run)
 run['training_dataset']=str(dataset_path.relative_to(ROOT))
 atomic(folder/'forecast-lock.json',run)
 pointer={'folder':str(folder.relative_to(ROOT)),'lock_sha256':hashlib.sha256((folder/'forecast-lock.json').read_bytes()).hexdigest()}
 atomic(ROOT/'artifacts/ml/future-test-current.json',pointer)
 print('LOCKED',folder,flush=True)

if __name__=='__main__':run()
