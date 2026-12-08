"""Export a reproducible, read-only daily snapshot; no future queue/payload access."""
import os
import sys
import json
import hashlib
import argparse
from pathlib import Path
from datetime import date, timedelta

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'src'))
os.environ['PATH'] = r'C:\Program Files\PostgreSQL\18\bin'+os.pathsep+os.environ.get('PATH', '')
for line in (ROOT/'.env').read_text(encoding='utf-8-sig').splitlines():
    if line.strip() and not line.lstrip().startswith('#') and '=' in line:
        key, value = line.split('=', 1)
        os.environ[key.strip()] = value
import psycopg
from retail_app.queries import QUERIES

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--through', type=date.fromisoformat,
                        help='export only through this complete local simulation day')
    parser.add_argument('--no-current-pointer', action='store_true',
                        help='save the content-addressed dataset without changing dataset-current.txt')
    args = parser.parse_args()

    with psycopg.connect('', dbname='twin', connect_timeout=10) as conn:
        conn.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
        conn.execute('SET ROLE retail_dashboard_reader')
        conn.execute("SET LOCAL statement_timeout='180s'")
        conn.execute("SET LOCAL TIME ZONE 'Asia/Ho_Chi_Minh'")
        stamp, start, config = conn.execute('SELECT processed_until,start_date,config FROM simulation.dataset').fetchone()
        end = stamp.date()-timedelta(days=1)
        if args.through:
            if args.through < start:
                raise ValueError('Requested export end is before the dataset start')
            if args.through > end:
                raise ValueError(f'Requested end {args.through} is not complete; latest complete day is {end}')
            end = args.through
        queries = {'revenue': QUERIES['daily'], 'units': QUERIES['daily_units'],
                   'orders': "SELECT e.occurred_at::date AS day,count(*) FROM sales.orders o JOIN simulation.events e ON e.id=o.id GROUP BY 1 ORDER BY 1"}
        series = {}
        for name, query in queries.items():
            print('Reading '+name, flush=True)
            series[name] = {str(row[0]): float(row[1]) for row in conn.execute(query)}
    rows = []
    for i in range((end-start).days+1):
        day = str(start+timedelta(days=i))
        rows.append(dict(day=day, **{name: values.get(day, 0.0) for name, values in series.items()}))
    payload = dict(as_of=stamp.isoformat(), origin='SIMULATED', database='twin',
                   config=config, start_date=str(start), end_date=str(end), rows=rows)
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True).encode('utf-8')
    folder = ROOT/'artifacts/ml'
    folder.mkdir(parents=True, exist_ok=True)
    path = folder/('dataset-'+hashlib.sha256(raw).hexdigest()[:16]+'.json')
    if path.exists() and path.read_bytes() != raw:
        raise RuntimeError(f'Content-addressed dataset path has unexpected content: {path}')
    if not path.exists():
        path.write_bytes(raw)
    if not args.no_current_pointer:
        (folder/'dataset-current.txt').write_text(path.name, encoding='utf-8')
    print(json.dumps(dict(path=str(path), days=len(rows), as_of=payload['as_of'],
                          end_date=rows[-1]['day'] if rows else None,
                          current_pointer_updated=not args.no_current_pointer)), flush=True)

if __name__ == '__main__':
    main()
