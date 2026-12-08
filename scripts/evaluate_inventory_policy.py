"""Matched-seed evaluation of adaptive vs fixed V4 operating policies."""
from datetime import date, datetime, timezone
from hashlib import sha256
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
import json
import os
import sys
import uuid
from statistics import median

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
os.environ['PATH']=r'C:\Program Files\PostgreSQL\18\bin'+os.pathsep+os.environ.get('PATH','')
for line in (ROOT/'.env').read_text(encoding='utf-8-sig').splitlines():
    if line.strip() and not line.lstrip().startswith('#') and '=' in line:
        key,value=line.split('=',1);os.environ[key.strip()]=value

import psycopg
from psycopg import sql
from twin import VERSION
from twin.model import Config,at
from twin.engine import run_until

END=date(2022,9,1)
BASE=dict(products=12,customers=120,stores=2,suppliers=4,orders_per_day=16)
SEEDS=(7,42,73,99,2026)
STRESS=(('demand_surge',42),('supply_shock',42))
METRICS_SQL='''SELECT
 (SELECT count(*) FROM sales.orders WHERE status='LOST') lost_orders,
 (SELECT count(DISTINCT order_id) FROM sales.lost_demand) orders_with_shortage,
 (SELECT coalesce(sum(requested-available),0) FROM sales.lost_demand) unavailable_units,
 (SELECT count(*) FROM sales.orders) proposed_orders,
 (SELECT coalesce(sum(net_sales),0) FROM analytics.profit_loss) net_sales,
 (SELECT coalesce(sum(profit_before_income_tax),0) FROM analytics.profit_loss) profit_before_tax,
 (SELECT coalesce(sum(value),0) FROM inventory.balances) ending_inventory_value,
 (SELECT coalesce(sum(quantity),0) FROM inventory.balances) ending_inventory_units,
 (SELECT coalesce(sum(quantity*unit_cost),0) FROM procurement.purchase_orders
    WHERE id NOT LIKE 'initial-purchase:%') replenishment_purchase_value,
 (SELECT count(*) FROM finance.payment_deferrals) payment_deferrals'''


def run_one(admin,scenario,seed,adaptive):
    config=Config(**BASE,scenario=scenario,seed=seed,adaptive_policy=adaptive)
    database='twin_policy_'+uuid.uuid4().hex
    admin.execute(sql.SQL('CREATE DATABASE {}').format(sql.Identifier(database)))
    try:
        with psycopg.connect('',dbname=database,autocommit=True) as conn:
            run_until(conn,config,at(END))
            cursor=conn.execute(METRICS_SQL)
            row=cursor.fetchone()
            metrics=dict(zip([column.name for column in cursor.description],row))
            metrics={name:int(value or 0) for name,value in metrics.items()}
            return dict(config=config.dict(),through=at(END).isoformat(),metrics=metrics)
    finally:
        # Only the uniquely named scratch database created in this run is removed.
        admin.execute(sql.SQL('DROP DATABASE {}').format(sql.Identifier(database)))


def reduction(new,old):
    return (old-new)/old if old else None


def summarize_pair(scenario,seed,adaptive,fixed):
    a=adaptive['metrics'];f=fixed['metrics']
    return dict(scenario=scenario,seed=seed,adaptive=adaptive,fixed=fixed,
        difference=dict((key,a[key]-f[key]) for key in a),
        lost_order_reduction=reduction(a['lost_orders'],f['lost_orders']))


def summarize_paired_metric(pairs,field,direction=None):
    if direction not in (None,'lower','higher'):
        raise ValueError('direction must be lower, higher, or None')
    differences=[pair['difference'][field] for pair in pairs]
    if not differences:
        raise ValueError('at least one paired result is required')
    improved_count=None
    if direction=='lower':
        improved_count=sum(value<0 for value in differences)
    elif direction=='higher':
        improved_count=sum(value>0 for value in differences)
    return dict(n=len(differences),median=median(differences),minimum=min(differences),
                maximum=max(differences),improved_count=improved_count)


def source_hashes():
    names=('src/twin/model.py','src/twin/retail.py','src/twin/enterprise.py',
           'src/twin/engine.py','scripts/evaluate_inventory_policy.py')
    return {name:sha256((ROOT/name).read_bytes()).hexdigest() for name in names}


def package_version(name):
    try:return version(name)
    except PackageNotFoundError:return None


def render_report(result,path):
    pairs=result['baseline_pairs']
    fields=('lost_orders','unavailable_units','net_sales','profit_before_tax',
            'ending_inventory_value','replenishment_purchase_value')
    labels={'lost_orders':'Đơn mất do thiếu hàng','unavailable_units':'Đơn vị không đáp ứng',
            'net_sales':'Doanh thu thuần (VND)','profit_before_tax':'Lợi nhuận trước thuế (VND)',
            'ending_inventory_value':'Giá trị tồn cuối kỳ (VND)',
            'replenishment_purchase_value':'Giá trị nhập bổ sung (VND)'}
    lines=['# Đánh giá chính sách tồn kho trong mô phỏng V4','',
      f"Kỳ: 01/01/2022–31/08/2022; 12 SKU, 2 cửa hàng, 16 đơn đề xuất/ngày; {len(pairs)} cặp seed khớp.",
      'Mỗi cặp dùng cùng seed, lịch nhu cầu, cấu hình và chân trời; chỉ đổi cờ chính sách thích ứng. '
      'Chính sách thích ứng bao gồm mức đặt hàng dựa trên lượng bán, điều chỉnh theo thanh khoản và markdown; '
      'đối chứng giữ ngưỡng cố định. Vì nhiều thành phần thay đổi cùng lúc, đây là so sánh gói chính sách, '
      'không cô lập tác động riêng của công thức đặt hàng.','',
      '| Seed | Đơn mất: thích ứng | Đơn mất: cố định | Thay đổi đơn mất | Thiếu đơn vị: thích ứng | Thiếu đơn vị: cố định | Tồn cuối thích ứng (VND) | Tồn cuối cố định (VND) |',
      '|---:|---:|---:|---:|---:|---:|---:|---:|']
    for pair in pairs:
        a=pair['adaptive']['metrics'];f=pair['fixed']['metrics']
        lines.append(f"| {pair['seed']} | {a['lost_orders']:,} | {f['lost_orders']:,} | {a['lost_orders']-f['lost_orders']:+,} | {a['unavailable_units']:,} | {f['unavailable_units']:,} | {a['ending_inventory_value']:,} | {f['ending_inventory_value']:,} |")
    directions={'lost_orders':'lower','unavailable_units':'lower',
                 'net_sales':'higher','profit_before_tax':'higher'}
    lines+=['','## Chênh lệch ghép cặp (thích ứng − cố định)','',
      '| Chỉ tiêu | Trung vị Δ | Min..max Δ | Cặp seed tốt hơn |',
      '|---|---:|---:|---:|']
    for field in fields:
        stats=summarize_paired_metric(pairs,field,directions.get(field))
        improved=(f"{stats['improved_count']}/{stats['n']}"
                  if stats['improved_count'] is not None else 'Không áp dụng')
        lines.append(f"| {labels[field]} | {stats['median']:+,.1f} | "
                     f"{stats['minimum']:+,.1f} đến {stats['maximum']:+,.1f} | {improved} |")
    lines+=['','Cặp seed tốt hơn đếm chênh lệch nghiêm ngặt theo hướng mong muốn; không áp dụng cho tồn kho và giá trị nhập vì đây là đánh đổi, không phải mục tiêu đơn hướng. Trung vị và min..max là thống kê mô tả của 5 cặp, không phải khoảng tin cậy.',
      'Không diễn giải chênh lệch này là bằng chứng nhân quả của riêng một thành phần. '
      'Các seed là các lần chạy cùng một bộ sinh, không phải mẫu doanh nghiệp độc lập; không có kiểm định '
      'ý nghĩa hay khoảng tin cậy. Cấu hình 12 SKU/2 cửa hàng dùng để kiểm tra cơ chế, không đại diện '
      'quy mô chính 60 SKU. Kết quả không chứng minh hiệu quả trên dữ liệu bán lẻ thật.','',
      'Các cặp stress (`demand_surge`, `supply_shock`) chỉ là kiểm tra độ nhạy với một seed mỗi kịch bản; '
      'không gộp vào trung bình baseline và không dùng để tuyên bố tác động nhân quả.','',
      f"Chi tiết cấu hình, số liệu và checksum: [{path.name}](../{path.relative_to(ROOT).as_posix()}).",
      'Lệnh tái lập: `python scripts/evaluate_inventory_policy.py`.']
    return '\n'.join(lines)+'\n'


def main():
    started=datetime.now(timezone.utc)
    results={'generated_at':started.isoformat(),'v4_version':VERSION,'end_exclusive':at(END).isoformat(),
        'baseline_seed_pairs':list(SEEDS),'stress_scenarios':[dict(scenario=s,seed=n) for s,n in STRESS],
        'policy_comparison':'adaptive_policy=True vs False; paired by scenario and seed',
        'base_config':BASE,'baseline_pairs':[],'stress_pairs':[]}
    with psycopg.connect('',dbname='postgres',autocommit=True) as admin:
        for seed in SEEDS:
            adaptive=run_one(admin,'baseline',seed,True)
            fixed=run_one(admin,'baseline',seed,False)
            pair=summarize_pair('baseline',seed,adaptive,fixed)
            results['baseline_pairs'].append(pair)
            print(json.dumps(dict(scenario='baseline',seed=seed,adaptive_lost=adaptive['metrics']['lost_orders'],
                fixed_lost=fixed['metrics']['lost_orders'],adaptive_stock=adaptive['metrics']['ending_inventory_value'],
                fixed_stock=fixed['metrics']['ending_inventory_value'])),flush=True)
        for scenario,seed in STRESS:
            adaptive=run_one(admin,scenario,seed,True)
            fixed=run_one(admin,scenario,seed,False)
            results['stress_pairs'].append(summarize_pair(scenario,seed,adaptive,fixed))
            print(json.dumps(dict(scenario=scenario,seed=seed,adaptive_lost=adaptive['metrics']['lost_orders'],
                fixed_lost=fixed['metrics']['lost_orders'])),flush=True)
    results['source_sha256']=source_hashes()
    results['python_package_versions']={name:package_version(name) for name in ('psycopg','numpy')}
    run_id=started.strftime('%Y%m%dT%H%M%SZ')
    output=ROOT/'artifacts/operations'/f'inventory-policy-{run_id}.json'
    output.parent.mkdir(parents=True,exist_ok=True)
    output.write_text(json.dumps(results,ensure_ascii=False,indent=2,allow_nan=False)+'\n',encoding='utf-8')
    (ROOT/'docs/INVENTORY-POLICY-EVALUATION.md').write_text(render_report(results,output),encoding='utf-8')
    print(f'PASS: wrote {output.relative_to(ROOT)}',flush=True)


if __name__=='__main__':main()
