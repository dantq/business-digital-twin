import argparse
from datetime import datetime
import json
import logging
import os
import time
import psycopg
from .model import Config, TZ
from .engine import initialize, run_until, validate_daily, LOCK
from .checks import validate, benchmark


def main():
    parser = argparse.ArgumentParser(description='SIMULATED enterprise dataset V4')
    parser.add_argument('command',choices=['init','run','check','summary','benchmark'])
    parser.add_argument('--until',type=datetime.fromisoformat,help='ISO timestamp including timezone; never future')
    parser.add_argument('--continuous',action='store_true')
    parser.add_argument('--poll-seconds',type=int,default=5)
    parser.add_argument('--config',help='JSON configuration; fixed at initialization')
    args = parser.parse_args()
    if args.poll_seconds<1 or (args.continuous and args.until):
        parser.error('Positive poll required; --until cannot be combined with --continuous')
    logging.basicConfig(level=logging.INFO,format='%(asctime)s %(levelname)s %(message)s')
    with psycopg.connect(os.getenv('DATABASE_URL',''),autocommit=True) as conn:
        if args.config:
            from pathlib import Path
            config = Config(**json.loads(Path(args.config).read_text(encoding='utf-8-sig')))
        elif conn.execute("SELECT to_regclass('simulation.dataset')").fetchone()[0]:
            config = Config(**conn.execute('SELECT config FROM simulation.dataset').fetchone()[0])
        else:
            config = Config()
        initialize(conn,config)
        if args.command=='run':
            while True:
                target=args.until or datetime.now(TZ)
                run_until(conn,config,target,validate_final=not args.continuous)
                if not args.continuous:
                    break
                audit=validate_daily(conn,target)
                if audit:logging.info('DAILY VALIDATION through %s (%s invariants)',audit['watermark'].isoformat(),audit['checks'])
                time.sleep(args.poll_seconds)
        elif args.command in ('check','benchmark'):
            with conn.transaction():
                conn.execute('SELECT pg_advisory_xact_lock(%s)',(LOCK,))
                print(json.dumps(validate(conn,True) if args.command=='check' else {'benchmark_cases':benchmark(conn)},indent=2))
        elif args.command=='summary':
            with conn.transaction():
                conn.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY')
                cur = conn.execute('''SELECT processed_until,config,
                  (SELECT count(*) FROM sales.orders) orders,
                  (SELECT count(*) FROM sales.invoices) invoices,
                  (SELECT coalesce(sum(net),0) FROM sales.invoices)-(SELECT coalesce(sum(net),0) FROM sales.returns) net_revenue,
                  (SELECT count(*) FROM sales.returns) returns,
                  (SELECT row_to_json(l) FROM analytics.liquidity l) liquidity,
                  (SELECT count(*) FROM master.customer_profiles WHERE status='ACTIVE') active_customers,
                  (SELECT count(*) FROM finance.payment_deferrals) payment_deferrals,
                  (SELECT count(*) FROM sales.order_decisions WHERE outcome='CREDIT_REJECTED') credit_rejected_orders,
                  (SELECT count(*) FROM accounting.fiscal_periods) closed_periods,
                  (SELECT coalesce(sum(profit_before_income_tax),0) FROM analytics.profit_loss) profit_before_income_tax,
                  (SELECT coalesce(sum(outstanding),0) FROM finance.receivables) receivables,
                  (SELECT coalesce(sum(outstanding),0) FROM finance.payables) payables
                  FROM simulation.dataset''')
                print(json.dumps(dict(zip([x.name for x in cur.description],cur.fetchone())),default=str,indent=2))


if __name__=='__main__':
    main()
