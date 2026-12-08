"""Resume the new, fixed V4 configuration through the invocation time."""
from pathlib import Path
from datetime import datetime
import json
import logging
import os
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
os.environ['PATH'] = r'C:\Program Files\PostgreSQL\18\bin' + os.pathsep + os.environ.get('PATH', '')
for line in (ROOT / '.env').read_text(encoding='utf-8-sig').splitlines():
    if line.strip() and not line.lstrip().startswith('#') and '=' in line:
        key, value = line.split('=', 1)
        os.environ[key.strip()] = value

import psycopg
from twin.model import Config, TZ
from twin.engine import run_until, validate_daily

DATABASE = 'twin'
logging.basicConfig(filename=ROOT / '.venv/v4-current.log', level=logging.INFO,
                    format='%(asctime)s %(message)s')
config = Config(**json.loads((ROOT / 'config.v4.json').read_text(encoding='utf-8-sig')))
target = datetime.now(TZ)
# Windows logon can precede PostgreSQL readiness.
for attempt in range(60):
    try:
        with psycopg.connect('', dbname='postgres', connect_timeout=5):
            pass
        break
    except psycopg.OperationalError:
        if attempt == 59:
            raise
        logging.info('Waiting for PostgreSQL readiness; retry in 10 seconds')
        time.sleep(10)
try:
    with psycopg.connect('', dbname='postgres', autocommit=True) as admin:
        if not admin.execute('SELECT 1 FROM pg_database WHERE datname=%s', (DATABASE,)).fetchone():
            admin.execute('CREATE DATABASE twin')
    logging.info('START database=%s target=%s', DATABASE, target.isoformat())
    with psycopg.connect('', dbname=DATABASE, autocommit=True) as conn:
        conn.execute("SET work_mem = '64MB'")
        conn.execute("SET synchronous_commit = off")
        if not conn.execute('SELECT pg_try_advisory_lock(731906)').fetchone()[0]:
            logging.info('Another continuous V4 runner is active; exiting duplicate')
            sys.exit(0)
        logging.info('CONTINUOUS mode enabled; polling every 60 seconds')
        while True:
            target=datetime.now(TZ)
            run_until(conn, config, target, validate_final=False)
            audit=validate_daily(conn,target)
            if audit:
                logging.info('DAILY VALIDATION completed through %s (%s invariants)',
                             audit['watermark'].isoformat(),audit['checks'])
            time.sleep(60)
except Exception:
    logging.exception('FAILED database=%s; committed checkpoints retained', DATABASE)
    raise
