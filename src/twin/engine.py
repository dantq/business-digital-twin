from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path
import hashlib
import logging
import psycopg
from psycopg.types.json import Jsonb
from . import VERSION
from .model import Config, START, TZ, at, base_cost, cost_on, demand, money, rng_for
from .catalog import CATEGORIES, customer_name, product_name, apply_catalog

LOCK = 731905
PRE_EMPLOYEE_ATTRIBUTION_SCHEMA_HASH = 'c05c17976a0291f2a6d7a5d141acc72feae1fb03909bd534f5ecd21c1b312922'


def initialize(conn, config):
    config.validate()
    schema = Path(__file__).with_name('schema.sql').read_text(encoding='utf-8')
    schema += '\n' + Path(__file__).with_name('retail.sql').read_text(encoding='utf-8')
    schema += '\n' + Path(__file__).with_name('enterprise.sql').read_text(encoding='utf-8')
    digest = hashlib.sha256(schema.encode()).hexdigest()
    with conn.transaction():
        conn.execute('SELECT pg_advisory_xact_lock(%s)', (LOCK,))
        if conn.execute("SELECT to_regclass('simulation.dataset')").fetchone()[0]:
            row = conn.execute('SELECT version,config,schema_hash FROM simulation.dataset WHERE id=1').fetchone()
            if row[:2] != (VERSION, config.dict()):
                raise ValueError('Existing V4 configuration/schema differs; use a new database.')
            if row[2] != digest:
                if row[2] != PRE_EMPLOYEE_ATTRIBUTION_SCHEMA_HASH:
                    raise ValueError('Existing V4 configuration/schema differs; use a new database.')
                conn.execute('ALTER TABLE hr.employees ADD CONSTRAINT hr_employees_id_store_unique UNIQUE (id,store_id)')
                conn.execute('ALTER TABLE sales.orders ADD COLUMN employee_id int')
                conn.execute('''ALTER TABLE sales.orders ADD CONSTRAINT sales_orders_employee_store_fkey
                  FOREIGN KEY (employee_id,store_id) REFERENCES hr.employees(id,store_id)''')
                conn.execute('UPDATE simulation.dataset SET schema_hash=%s WHERE id=1', (digest,))
            conn.execute(Path(__file__).with_name('performance.sql').read_text(encoding='utf-8'))
            return
        if conn.execute("SELECT to_regclass('public.dataset')").fetchone()[0]:
            raise ValueError('V1 database detected. V4 requires a separate database.')
        conn.execute(schema)
        conn.execute(Path(__file__).with_name('performance.sql').read_text(encoding='utf-8'))
        conn.execute('INSERT INTO simulation.dataset(id,version,config,start_date,schema_hash) VALUES(1,%s,%s,%s,%s)',
                     (VERSION, Jsonb(config.dict()), START, digest))
        conn.execute("INSERT INTO reference.sources VALUES('MODEL_V4','Experimental retail assumptions; no legal compliance or external calibration claim','ASSUMPTION',NULL)")
        conn.execute('INSERT INTO simulation.parameter_versions VALUES(%s,%s,%s,NULL,%s,%s,%s,%s)',
                     ('model-v4','MODEL_V4',START,VERSION,'Uncalibrated controlled experiment',config.scenario,
                      Jsonb(dict(**config.dict(), demand_dispersion=12, weekend_factor=1.25, year_end_factor=1.40,
                                 tet_final_week_factor=1.55, tet_two_weeks_out_factor=1.35, post_tet_slump=0.50,
                                 mid_year_trough_factor=0.88, competition_erosion_pct_year=config.competition_erosion,
                                 monthly_cost_growth_by_category=[.0025,.0018,.0022,.0014,.0017,.001], b2b_partial_probability=.30, b2b_late_probability=.15,
                                 stock_policy='Trailing 28-day demand; weekly liquidity review; FEFO physical flow and moving-average valuation', supplier_lead_days=[2,5],
                                 pricing='SKU-level 2022 package cost assumptions',channels={'POS':.75,'ONLINE':.20,'B2B':.05},
                                 # Staffing: 12 employees per store (manager, deputy, 3 cashiers, 3 stock, 3 floor, 1 security).
                                 # Dynamic salary from hr.employees; non-salary fixed costs per store/month:
                                 monthly_rent_per_store=25000000, monthly_utilities_per_store=8000000, monthly_security_per_store=3000000,
                                 annual_expense_growth={'SALARY':.05,'RENT':.04,'UTILITIES':.06},
                                 basket_skus_per_visit_range=[2,8], basket_qty_per_sku_weights={'1':45,'2':30,'3':14,'4':7,'5':4},
                                 return_probability_by_channel={'POS':.015,'ONLINE':.065,'B2B':.02},
                                 supplier_partial_probability=.25,supplier_late_probability=.12,
                                 customer_model='Acquisition/churn, preference-weighted complementary baskets, price response; see docs/V4.md',
                                 cancellation_online=.04,tax_assumption=.10))))
        conn.execute("INSERT INTO reference.tax_rules VALUES('illustrative-10','MODEL_V4','2022-01-01',NULL,.10)")
        accounts = [('CASH','Cash','ASSET'),('AR','Customer receivables','ASSET'),('STOCK','Inventory','ASSET'),
                    ('AP','Supplier payables','LIABILITY'),('TAX','Illustrative output tax','LIABILITY'),
                    ('EQUITY','Contributed capital','EQUITY'),('SALES','Revenue','REVENUE'),
                    ('COGS','Cost of goods sold','EXPENSE'),('OPEX','Operating expenses','EXPENSE')]
        with conn.cursor() as cur:
            cur.executemany('INSERT INTO accounting.accounts VALUES(%s,%s,%s)', accounts)
            cur.executemany('INSERT INTO master.categories VALUES(%s,%s)', list(enumerate(CATEGORIES,1)))
            cur.executemany('INSERT INTO master.products VALUES(%s,%s,%s,%s)', [(i,1+(i-1)%6,product_name(i),base_cost(i)) for i in range(1,config.products+1)])
            cur.executemany('INSERT INTO master.customers VALUES(%s,%s,%s)', [(i,customer_name(i),'business' if i%20==0 else ('loyal' if i%5==0 else 'retail')) for i in range(1,config.customers+1)])
            cur.executemany('INSERT INTO master.suppliers VALUES(%s,%s,%s)', [(i,f'Nhà cung cấp mô phỏng {i:03}',7+(i%3)*7) for i in range(1,config.suppliers+1)])
            cur.executemany('INSERT INTO master.stores VALUES(%s,%s)', [(i,f'Store {i}') for i in range(1,config.stores+1)])
            cur.executemany('INSERT INTO inventory.warehouses VALUES(%s,%s)', [(i,f'Warehouse {i}') for i in range(1,config.stores+1)])
            cur.executemany('INSERT INTO inventory.balances(warehouse_id,product_id) VALUES(%s,%s)', [(s,p) for s in range(1,config.stores+1) for p in range(1,config.products+1)])
        apply_catalog(conn)
        # Opening capital is explicit and fixed for each experiment.
        from .enterprise import bootstrap as enterprise_bootstrap
        enterprise_bootstrap(conn,config)
        capital = config.initial_capital
        record(conn,'opening',at(START),'CAPITAL',None,{'amount':capital})
        journal(conn,'opening',[('CASH',capital,0),('EQUITY',0,capital)])
        from .retail import bootstrap
        bootstrap(conn,config)
        from .descriptive_catalog import apply as enrich_catalog
        enrich_catalog(conn)


def record(conn, key, when, kind, cause, payload):
    conn.execute('INSERT INTO simulation.events VALUES(%s,%s,%s,%s,%s,%s)', (key,when,kind,cause,'model-v4',Jsonb(payload)))


def queue(conn, key, when, kind, payload, cause=None):
    conn.execute('INSERT INTO simulation.queue(id,scheduled_at,kind,cause_id,payload) VALUES(%s,%s,%s,%s,%s)',
                 (key,when,kind,cause,Jsonb(payload)))


def journal(conn, key, lines):
    conn.execute('INSERT INTO accounting.journal_entries VALUES(%s,%s)', (key,f'SIMULATED {key}'))
    normalized=[(key,n,('BANK' if code=='CASH' else 'CASH' if code=='TILL' else code),int(debit),int(credit)) for n,(code,debit,credit) in enumerate(lines,1) if debit or credit]
    with conn.cursor() as cur:
        cur.executemany('INSERT INTO accounting.journal_lines VALUES(%s,%s,%s,%s,%s)',
                        normalized)
        cur.executemany('''INSERT INTO accounting.balance_cache VALUES(%s,%s)
           ON CONFLICT(account_code) DO UPDATE SET balance=accounting.balance_cache.balance+excluded.balance''',
           [(code,debit-credit) for _,_,code,debit,credit in normalized])


def move(conn, key, line, store, product, qty, value):
    conn.execute('INSERT INTO inventory.stock_movements VALUES(%s,%s,%s,%s,%s,%s)', (key,line,store,product,qty,value))
    conn.execute('UPDATE inventory.balances SET quantity=quantity+%s,value=value+%s WHERE warehouse_id=%s AND product_id=%s', (qty,value,store,product))
    from .enterprise import move_lots
    move_lots(conn,key,line,store,product,qty)


def plan(conn, config, day):
    from .retail import plan_operations
    from .enterprise import plan_enterprise
    plan_enterprise(conn,config,day)
    queue(conn,f'restock:{day}',at(day,6),'RESTOCK',{})
    for order in demand(config,day):
        queue(conn,order['id'],datetime.fromisoformat(order['when']),'ORDER',order)
    plan_operations(conn,config,day)
    conn.execute('UPDATE simulation.dataset SET planned_through=%s WHERE id=1',(day,))


def process(conn, config, key, when, kind, cause, payload):
    from .retail import handle
    record(conn,key,when,kind,cause,payload)
    handle(conn,config,key,when,kind,cause,payload)


def run_until(conn, config, target, validate_final=True):
    from .checks import validate
    from .dashboard_rollups import assert_watermark, installed, refresh_through
    if target.tzinfo is None:
        raise ValueError('Timezone-aware target required')
    if target < at(START) or target > datetime.now(TZ):
        raise ValueError('Target must be between 2022-01-01 and now')
    initialize(conn,config)
    rollups_installed=installed(conn)
    while True:
        with conn.transaction():
            conn.execute('SELECT pg_advisory_xact_lock(%s)',(LOCK,))
            planned,watermark = conn.execute('SELECT planned_through,processed_until FROM simulation.dataset WHERE id=1 FOR UPDATE').fetchone()
            if rollups_installed:assert_watermark(conn,watermark)
            if watermark and watermark>=target:
                return
            day = watermark.astimezone(TZ).date() if watermark else START
            cutoff = min(target,at(day+timedelta(days=1)))
            if planned is None or planned<day:
                plan(conn,config,day)
            processed_count = 0
            while True:
                rows = conn.execute('''SELECT id,scheduled_at,kind,cause_id,payload FROM simulation.queue
                   WHERE NOT processed AND scheduled_at<=%s ORDER BY scheduled_at,id LIMIT 1''',(cutoff,)).fetchall()
                if not rows:
                    break
                with conn.pipeline():
                    process(conn,config,*rows[0])
                    conn.execute('UPDATE simulation.queue SET processed=true WHERE id=%s',(rows[0][0],))
                processed_count += 1
            conn.execute('UPDATE simulation.dataset SET processed_until=%s WHERE id=1',(cutoff,))
            if rollups_installed:refresh_through(conn,day,cutoff)
            if validate_final and cutoff == target and processed_count:
                validate(conn,save=True)
        if processed_count:
            logging.info('SIMULATED V4 committed through %s (%s queued events)',cutoff.isoformat(),processed_count)
        if cutoff == target:
            return


def validate_daily(conn, target=None):
    """Run the full expensive cross-ledger audit at most once per local day.

    Continuous runners call this after advancing their checkpoint. Individual
    event/day transactions still retain their database constraints and atomic
    rollback; manual `check` and one-shot runs still perform full validation.
    """
    from .checks import validate
    target=(target or datetime.now(TZ)).astimezone(TZ)
    with conn.transaction():
        conn.execute('SELECT pg_advisory_xact_lock(%s)',(LOCK,))
        watermark=conn.execute('SELECT processed_until FROM simulation.dataset WHERE id=1').fetchone()[0]
        if watermark is None:return None
        last=conn.execute('SELECT max(checked_at) FROM audit.validation_results').fetchone()[0]
        if last is not None and last.astimezone(TZ).date()>=target.date():
            return None
        results=validate(conn,save=True)
        return dict(watermark=watermark,checks=len(results))
