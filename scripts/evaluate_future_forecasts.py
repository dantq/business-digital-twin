"""One-shot scoring of a locked 28-day future evaluation window."""
import hashlib,json
from pathlib import Path
from datetime import date
import numpy as np
from research_forecasts import ROOT,validate
from retail_app.forecast_models import score

def run():
 pointer=json.loads((ROOT/'artifacts/ml/future-test-current.json').read_text())
 folder=ROOT/pointer['folder'];lock_path=folder/'forecast-lock.json'
 if (folder/'evaluation.json').exists():raise FileExistsError('This locked test has already been scored; do not peek/re-score')
 if hashlib.sha256(lock_path.read_bytes()).hexdigest()!=pointer['lock_sha256']:raise ValueError('Forecast lock changed; refusing evaluation')
 lock=json.loads(lock_path.read_text());start=date.fromisoformat(lock['test_start']);end=date.fromisoformat(lock['test_end'])
 dataset_path=ROOT/'artifacts/ml'/(ROOT/'artifacts/ml/dataset-current.txt').read_text().strip()
 raw=dataset_path.read_bytes();dataset=json.loads(raw);dates=validate(dataset['rows'],dataset['as_of'])
 required=[str(start.fromordinal(start.toordinal()+i)) for i in range(lock['horizon'])]
 if required[-1]!=str(end):raise ValueError('Locked dates/horizon inconsistent')
 actuals={r['day']:r for r in dataset['rows']}
 missing=[d for d in required if d not in actuals]
 if missing:raise RuntimeError(f"Test is not complete. Missing {len(missing)} days; last missing {missing[-1]}")
 if dates[-1]<end:raise RuntimeError('Checkpoint does not yet contain a complete test window')
 if dataset['as_of'][:10]<=str(end):raise RuntimeError('Checkpoint must be after the final test day')
 if dataset['origin']!=lock['origin']:raise ValueError('Data origin changed')
 results={'lock_sha256':pointer['lock_sha256'],'evaluation_dataset_sha256':hashlib.sha256(raw).hexdigest(),
  'evaluation_as_of':dataset['as_of'],'train_through':lock['train_through'],
  'test_start':str(start),'test_end':str(end),'targets':{}}
 lines=['# Đánh giá dự báo tương lai — tập khóa','',
  f"Huấn luyện đến {lock['train_through']}; test {start}–{end}; snapshot đánh giá đến {dataset['as_of']}.",
  'Cấu hình và dự báo đã khóa trước khi chấm. Không tinh chỉnh lại trên tập này.','',
  '| Chỉ tiêu | Mô hình | MAE | RMSE | WAPE |','|---|---|---:|---:|---:|']
 for target,by_model in lock['forecasts'].items():
  actual=[actuals[d][target] for d in required];results['targets'][target]={}
  for model,seeds in by_model.items():
   if 'fixed' in seeds:
    pred=seeds['fixed'];metric=score(actual,pred);weekly=[]
    for w in range(4):weekly.append(score(actual[w*7:(w+1)*7],pred[w*7:(w+1)*7]))
    details={'metrics':metric,'weekly':weekly,'seeds':None}
    lines.append(f"| {target} | {model} | {metric['mae']:.2f} | {metric['rmse']:.2f} | {metric['wape']:.2%} |")
   else:
    seed_results={};all_actual=[];all_pred=[];weekly=[]
    for seed,pred in seeds.items():
     if len(pred)!=28:raise ValueError('Forecast length mismatch')
     seed_results[seed]=score(actual,pred);all_actual.extend(actual);all_pred.extend(pred)
    overall=score(all_actual,all_pred)
    for w in range(4):
     a=[];p=[]
     for pred in seeds.values():a.extend(actual[w*7:(w+1)*7]);p.extend(pred[w*7:(w+1)*7])
     weekly.append(score(a,p))
    details={'metrics':overall,'weekly':weekly,'seeds':seed_results}
    lines.append(f"| {target} | {model} (gom dự báo từng seed để chấm) | {overall['mae']:.2f} | {overall['rmse']:.2f} | {overall['wape']:.2%} |")
   results['targets'][target][model]=details
 results['test_used_for_tuning']=False
 (folder/'evaluation.json').write_text(json.dumps(results,indent=2,allow_nan=False),encoding='utf-8')
 lines+=['','Đây là một khoảng thời gian trong cùng dữ liệu mô phỏng, không phải xác nhận trên doanh nghiệp độc lập.',
  f"[Chi tiết kết quả](../{(folder/'evaluation.json').relative_to(ROOT).as_posix()})"]
 (ROOT/'docs/FUTURE-TEST-RESULTS.md').write_text('\n'.join(lines),encoding='utf-8')
 print('PASS: locked 28-day test evaluated once; '+str(folder),flush=True)

if __name__=='__main__':run()
