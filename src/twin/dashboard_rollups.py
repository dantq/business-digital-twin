"""Incremental, exact dashboard read models kept transactionally with V4 events.

These tables live in a separate schema so they do not alter the immutable V4
core schema hash. Install/backfill once with scripts/install_dashboard_rollups.py.
"""

from datetime import date, timedelta

from .model import START, TZ, at

VERSION = 2
LOCK = 731905

DDL = (
    "CREATE SCHEMA IF NOT EXISTS dashboard_cache",
    """CREATE TABLE IF NOT EXISTS dashboard_cache.rollup_state (
        id smallint PRIMARY KEY CHECK(id=1), version int NOT NULL,
        dataset_version text NOT NULL, watermark timestamptz NOT NULL)""",
    """CREATE TABLE IF NOT EXISTS dashboard_cache.daily_retail (
        day date NOT NULL, store_id int NOT NULL, channel text NOT NULL,
        net_sales bigint NOT NULL, cogs bigint NOT NULL,
        PRIMARY KEY(day,store_id,channel))""",
    """CREATE TABLE IF NOT EXISTS dashboard_cache.daily_products (
        day date NOT NULL, product_id int NOT NULL, units bigint NOT NULL,
        sold_units bigint NOT NULL, net_sales bigint NOT NULL, cogs bigint NOT NULL,
        PRIMARY KEY(day,product_id))""",
    """CREATE TABLE IF NOT EXISTS dashboard_cache.daily_account_activity (
        day date NOT NULL, account_code text NOT NULL, account_category text NOT NULL, event_kind text NOT NULL,
        debit bigint NOT NULL, credit bigint NOT NULL,
        PRIMARY KEY(day,account_code,event_kind))""",
    """CREATE TABLE IF NOT EXISTS dashboard_cache.daily_cash (
        day date PRIMARY KEY, inflow bigint NOT NULL, outflow bigint NOT NULL)""",
)

RETAIL_UPSERT = """INSERT INTO dashboard_cache.daily_retail(day,store_id,channel,net_sales,cogs)
WITH entries AS (
 SELECT (e.occurred_at AT TIME ZONE 'Asia/Ho_Chi_Minh')::date AS day,o.store_id,o.channel,i.net AS net_sales,i.cost AS cogs
 FROM sales.invoices i JOIN sales.orders o ON o.id=i.order_id JOIN simulation.events e ON e.id=i.id
 WHERE e.occurred_at >= %s AND e.occurred_at {op} %s
 UNION ALL
 SELECT (e.occurred_at AT TIME ZONE 'Asia/Ho_Chi_Minh')::date AS day,o.store_id,o.channel,-r.net,-r.cost
 FROM sales.returns r JOIN sales.invoices i ON i.id=r.invoice_id JOIN sales.orders o ON o.id=i.order_id
 JOIN simulation.events e ON e.id=r.id
 WHERE e.occurred_at >= %s AND e.occurred_at {op} %s
)
SELECT day,store_id,channel,sum(net_sales)::bigint,sum(cogs)::bigint
FROM entries GROUP BY day,store_id,channel"""

PRODUCT_UPSERT = """INSERT INTO dashboard_cache.daily_products(day,product_id,units,sold_units,net_sales,cogs)
WITH entries AS (
 SELECT (e.occurred_at AT TIME ZONE 'Asia/Ho_Chi_Minh')::date AS day,l.product_id,
        l.quantity::bigint units,l.quantity::bigint sold_units,l.net::bigint net_sales,l.cost::bigint cogs
 FROM sales.invoice_items l JOIN simulation.events e ON e.id=l.invoice_id
 WHERE e.occurred_at >= %s AND e.occurred_at {op} %s
 UNION ALL
 SELECT (e.occurred_at AT TIME ZONE 'Asia/Ho_Chi_Minh')::date AS day,l.product_id,
        -r.quantity::bigint,0::bigint,-r.net::bigint,-r.cost::bigint
 FROM sales.returns r JOIN sales.invoice_items l ON l.invoice_id=r.invoice_id AND l.line_no=r.line_no
 JOIN simulation.events e ON e.id=r.id
 WHERE e.occurred_at >= %s AND e.occurred_at {op} %s
)
SELECT day,product_id,sum(units)::bigint,sum(sold_units)::bigint,sum(net_sales)::bigint,sum(cogs)::bigint
FROM entries GROUP BY day,product_id"""

ACCOUNT_UPSERT = """INSERT INTO dashboard_cache.daily_account_activity(day,account_code,account_category,event_kind,debit,credit)
SELECT (e.occurred_at AT TIME ZONE 'Asia/Ho_Chi_Minh')::date AS day,l.account_code,a.category,e.kind,
       sum(l.debit)::bigint,sum(l.credit)::bigint
FROM accounting.journal_lines l JOIN simulation.events e ON e.id=l.event_id
JOIN accounting.accounts a ON a.code=l.account_code
WHERE e.occurred_at >= %s AND e.occurred_at {op} %s
GROUP BY day,l.account_code,a.category,e.kind"""

CASH_UPSERT = """INSERT INTO dashboard_cache.daily_cash(day,inflow,outflow)
WITH per_event AS (
 SELECT (e.occurred_at AT TIME ZONE 'Asia/Ho_Chi_Minh')::date AS day,e.id,
        sum(l.debit-l.credit)::bigint amount
 FROM accounting.journal_lines l JOIN simulation.events e ON e.id=l.event_id
 WHERE l.account_code IN ('CASH','BANK')
   AND e.kind NOT IN ('CAPITAL','LOAN_DRAW','LOAN_REPAY','ASSET_PURCHASE')
   AND e.occurred_at >= %s AND e.occurred_at {op} %s
 GROUP BY day,e.id
)
SELECT day,sum(greatest(amount,0))::bigint,sum(greatest(-amount,0))::bigint
FROM per_event GROUP BY day"""


def installed(conn):
    return conn.execute("SELECT to_regclass('dashboard_cache.rollup_state')").fetchone()[0] is not None


def state(conn, lock=False):
    suffix = ' FOR UPDATE' if lock else ''
    return conn.execute(
        'SELECT version,dataset_version,watermark FROM dashboard_cache.rollup_state WHERE id=1'+suffix
    ).fetchone()


def is_current(rollup_row, dataset_version, watermark):
    return rollup_row == (VERSION, dataset_version, watermark)


def assert_watermark(conn, watermark):
    current=state(conn,lock=True)
    dataset_version=conn.execute('SELECT version FROM simulation.dataset WHERE id=1').fetchone()[0]
    if not is_current(current,dataset_version,watermark):
        raise RuntimeError('Dashboard rollup watermark/version mismatch; rebuild dashboard rollups before continuing generator.')


def _grant_chat_reader(conn):
    if conn.execute("SELECT 1 FROM pg_roles WHERE rolname='retail_chat_reader'").fetchone():
        conn.execute('GRANT USAGE ON SCHEMA dashboard_cache TO retail_chat_reader')
        conn.execute('GRANT SELECT(day,account_code,account_category,event_kind,debit,credit) '
                     'ON dashboard_cache.daily_account_activity TO retail_chat_reader')
        conn.execute('GRANT SELECT(day,store_id,channel,net_sales,cogs) '
                     'ON dashboard_cache.daily_retail TO retail_chat_reader')
        conn.execute('GRANT SELECT(day,product_id,units,sold_units,net_sales,cogs) '
                     'ON dashboard_cache.daily_products TO retail_chat_reader')
        conn.execute('GRANT SELECT(day,inflow,outflow) '
                     'ON dashboard_cache.daily_cash TO retail_chat_reader')
        conn.execute('GRANT SELECT(id,version,dataset_version,watermark) '
                     'ON dashboard_cache.rollup_state TO retail_chat_reader')


def _refresh_one_day(conn, day, cutoff):
    lower=at(day)
    end_of_day=at(day+timedelta(days=1))
    inclusive=(day==cutoff.astimezone(lower.tzinfo).date())
    upper=cutoff if inclusive else end_of_day
    op='<=' if inclusive else '<'
    for table in ('daily_retail','daily_products','daily_account_activity','daily_cash'):
        conn.execute(f'DELETE FROM dashboard_cache.{table} WHERE day=%s',(day,))
    conn.execute(RETAIL_UPSERT.format(op=op),(lower,upper,lower,upper))
    conn.execute(PRODUCT_UPSERT.format(op=op),(lower,upper,lower,upper))
    conn.execute(ACCOUNT_UPSERT.format(op=op),(lower,upper))
    conn.execute(CASH_UPSERT.format(op=op),(lower,upper))


def refresh_through(conn, first_day, cutoff):
    last_day=cutoff.astimezone(TZ).date()
    day=first_day
    while day<=last_day:
        _refresh_one_day(conn,day,cutoff)
        day+=timedelta(days=1)
    conn.execute('UPDATE dashboard_cache.rollup_state SET watermark=%s WHERE id=1',(cutoff,))


def install(conn, force=False):
    """Create and backfill rollups once. Requires an autocommit connection."""
    if not conn.autocommit:
        raise ValueError('Install dashboard rollups using an autocommit connection')
    conn.execute('SELECT pg_advisory_lock(%s)',(LOCK,))
    try:
        with conn.transaction():
            for statement in DDL:
                conn.execute(statement)
            # Add a cached category to pre-existing v1 summaries. This avoids
            # granting the dashboard role direct access to the accounting chart.
            conn.execute('ALTER TABLE dashboard_cache.daily_account_activity ADD COLUMN IF NOT EXISTS account_category text')
            _grant_chat_reader(conn)
            stamp,dataset_version=conn.execute('SELECT processed_until,version FROM simulation.dataset WHERE id=1').fetchone()
            if stamp is None:
                raise ValueError('Generate V4 data before installing dashboard rollups')
            old=state(conn)
            if old and not force:
                if old[0]==VERSION and old[1]==dataset_version and old[2]==stamp:
                    return {'status':'current','watermark':stamp.isoformat()}
                if old[0]==1 and old[1]==dataset_version and old[2]==stamp:
                    conn.execute('''UPDATE dashboard_cache.daily_account_activity r
                                    SET account_category=a.category
                                    FROM accounting.accounts a
                                    WHERE a.code=r.account_code AND r.account_category IS DISTINCT FROM a.category''')
                    conn.execute('ALTER TABLE dashboard_cache.daily_account_activity ALTER COLUMN account_category SET NOT NULL')
                    conn.execute('UPDATE dashboard_cache.rollup_state SET version=%s WHERE id=1',(VERSION,))
                    conn.execute('GRANT USAGE ON SCHEMA dashboard_cache TO retail_dashboard_reader')
                    conn.execute('GRANT SELECT ON ALL TABLES IN SCHEMA dashboard_cache TO retail_dashboard_reader')
                    return {'status':'migrated','from_version':old[0],'to_version':VERSION,'watermark':stamp.isoformat()}
                raise RuntimeError('Dashboard rollups already exist but are stale; use --rebuild after review')
            role=conn.execute("SELECT 1 FROM pg_roles WHERE rolname='retail_dashboard_reader'").fetchone()
            if not role:
                raise RuntimeError('retail_dashboard_reader role is required before installing rollups')
            conn.execute('TRUNCATE dashboard_cache.daily_retail,dashboard_cache.daily_products,dashboard_cache.daily_account_activity,dashboard_cache.daily_cash,dashboard_cache.rollup_state')
            conn.execute(RETAIL_UPSERT.format(op='<='),(at(START),stamp,at(START),stamp))
            conn.execute(PRODUCT_UPSERT.format(op='<='),(at(START),stamp,at(START),stamp))
            conn.execute(ACCOUNT_UPSERT.format(op='<='),(at(START),stamp))
            conn.execute(CASH_UPSERT.format(op='<='),(at(START),stamp))
            conn.execute('INSERT INTO dashboard_cache.rollup_state VALUES(1,%s,%s,%s)',(VERSION,dataset_version,stamp))
            conn.execute('GRANT USAGE ON SCHEMA dashboard_cache TO retail_dashboard_reader')
            conn.execute('GRANT SELECT ON ALL TABLES IN SCHEMA dashboard_cache TO retail_dashboard_reader')
            counts={table:conn.execute(f'SELECT count(*) FROM dashboard_cache.{table}').fetchone()[0]
                    for table in ('daily_retail','daily_products','daily_account_activity','daily_cash')}
            return {'status':'rebuilt','watermark':stamp.isoformat(),'rows':counts}
    finally:
        conn.execute('SELECT pg_advisory_unlock(%s)',(LOCK,))
