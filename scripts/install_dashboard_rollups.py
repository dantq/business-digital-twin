"""Install/backfill exact incremental dashboard rollups for twin."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
os.environ['PATH']=r'C:\Program Files\PostgreSQL\18\bin'+os.pathsep+os.environ.get('PATH','')
for line in (ROOT/'.env').read_text(encoding='utf-8-sig').splitlines():
    if line.strip() and not line.lstrip().startswith('#') and '=' in line:
        key,value=line.split('=',1);os.environ[key.strip()]=value.strip()

import psycopg
from twin.dashboard_rollups import install


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--rebuild',action='store_true',help='recreate summary contents from source ledgers under the generator advisory lock')
    args=parser.parse_args()
    with psycopg.connect('',dbname='twin',autocommit=True,application_name='dashboard-rollup-backfill') as conn:
        result=install(conn,force=args.rebuild)
    print(json.dumps(result,indent=2,ensure_ascii=False))


if __name__=='__main__':
    main()
