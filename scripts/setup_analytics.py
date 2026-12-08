"""Install the dashboard reader and a column-scoped chatbot reader."""
from pathlib import Path
import os,sys,re
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
os.environ['PATH']=r'C:\Program Files\PostgreSQL\18\bin'+os.pathsep+os.environ.get('PATH','')
for line in (ROOT/'.env').read_text(encoding='utf-8-sig').splitlines():
    if line.strip() and not line.lstrip().startswith('#') and '=' in line:
        k,v=line.split('=',1);os.environ[k.strip()]=v
import psycopg
from psycopg import sql
from retail_app.queries import QUERIES
from retail_app.sql_chat import SCHEMA
with psycopg.connect('',dbname='twin') as conn:
    conn.execute('''DO $$ BEGIN IF NOT EXISTS(SELECT 1 FROM pg_roles WHERE rolname='retail_dashboard_reader')
      THEN CREATE ROLE retail_dashboard_reader NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE;
      END IF; END $$''')
    dashboard_role=conn.execute("SELECT rolsuper,rolcanlogin,rolcreatedb,rolcreaterole FROM pg_roles WHERE rolname='retail_dashboard_reader'").fetchone()
    if dashboard_role[0] or dashboard_role[2] or dashboard_role[3]:
        raise RuntimeError('Unexpected elevated privileges on retail_dashboard_reader')
    if dashboard_role[1]:
        print('Existing dashboard reader is login-enabled; preserving its current setting.')
    conn.execute('''DO $$ BEGIN IF NOT EXISTS(SELECT 1 FROM pg_roles WHERE rolname='retail_chat_reader')
      THEN CREATE ROLE retail_chat_reader NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE;
      END IF; END $$''')
    chat_role=conn.execute("SELECT rolsuper,rolcanlogin,rolcreatedb,rolcreaterole FROM pg_roles WHERE rolname='retail_chat_reader'").fetchone()
    if any(chat_role):raise RuntimeError('Unexpected privileges on retail_chat_reader')
    conn.execute('GRANT USAGE ON SCHEMA analytics,accounting,master,sales,simulation,finance,inventory,procurement,reference TO retail_dashboard_reader')
    conn.execute('GRANT USAGE ON SCHEMA analytics,accounting,master,sales,simulation,finance,inventory,procurement,hr,dashboard_cache,reference TO retail_chat_reader')
    dashboard_tables=set(re.findall(r'\b(?:FROM|JOIN)\s+([a-z_]+\.[a-z_]+)', '\n'.join(QUERIES.values()),re.I))
    dashboard_tables.add('simulation.dataset')
    dashboard_tables.add('accounting.balance_cache')
    dashboard_tables.add('sales.orders')
    for table in sorted(dashboard_tables-{'simulation.events'}):
        conn.execute(sql.SQL('GRANT SELECT ON {} TO retail_dashboard_reader').format(sql.Identifier(*table.split('.'))))
    conn.execute('GRANT SELECT(id,occurred_at,kind) ON simulation.events TO retail_dashboard_reader')
    for table,fields in sorted(SCHEMA.items()):
        if conn.execute("SELECT to_regclass(%s)", (table,)).fetchone()[0] is None:
            continue
        if table=='simulation.events':
            conn.execute('GRANT SELECT(id,occurred_at,kind) ON simulation.events TO retail_chat_reader')
        else:
            columns=sql.SQL(',').join(sql.Identifier(column) for column in fields.split())
            conn.execute(sql.SQL('GRANT SELECT ({}) ON {} TO retail_chat_reader').format(
                columns,sql.Identifier(*table.split('.'))))
    if conn.execute("SELECT to_regclass('dashboard_cache.rollup_state')").fetchone()[0]:
        conn.execute('GRANT SELECT(id,version,dataset_version,watermark) '
                    'ON dashboard_cache.rollup_state TO retail_chat_reader')
    conn.execute('GRANT SELECT(id,processed_until,version) ON simulation.dataset TO retail_chat_reader')
    conn.execute('SET LOCAL ROLE retail_dashboard_reader')
    assert not conn.execute("SELECT has_table_privilege(current_user,'simulation.queue','SELECT')").fetchone()[0]
    assert not conn.execute("SELECT has_column_privilege(current_user,'simulation.events','payload','SELECT')").fetchone()[0]
    assert not conn.execute("SELECT has_table_privilege(current_user,'sales.orders','UPDATE')").fetchone()[0]
    conn.execute('SET LOCAL ROLE retail_chat_reader')
    assert not conn.execute("SELECT has_table_privilege(current_user,'simulation.queue','SELECT')").fetchone()[0]
    assert not conn.execute("SELECT has_column_privilege(current_user,'simulation.events','payload','SELECT')").fetchone()[0]
    assert not conn.execute("SELECT has_column_privilege(current_user,'hr.employees','monthly_salary','SELECT')").fetchone()[0]
    assert not conn.execute("SELECT has_table_privilege(current_user,'hr.payroll_accruals','SELECT')").fetchone()[0]
    if conn.execute("SELECT 1 FROM information_schema.columns WHERE table_schema='master' AND table_name='customers' AND column_name='phone'").fetchone():
        assert not conn.execute("SELECT has_column_privilege(current_user,'master.customers','phone','SELECT')").fetchone()[0]
    if conn.execute("SELECT to_regclass('sales.customer_loyalty')").fetchone()[0]:
        assert not conn.execute("SELECT has_column_privilege(current_user,'sales.customer_loyalty','phone','SELECT')").fetchone()[0]
    assert not conn.execute("SELECT has_column_privilege(current_user,'accounting.fiscal_periods','snapshot','SELECT')").fetchone()[0]
    assert conn.execute("SELECT has_column_privilege(current_user,'simulation.dataset','id','SELECT')").fetchone()[0]
    assert conn.execute("SELECT has_column_privilege(current_user,'sales.orders','employee_id','SELECT')").fetchone()[0]
    assert conn.execute("SELECT has_column_privilege(current_user,'simulation.dataset','version','SELECT')").fetchone()[0]
    if conn.execute("SELECT to_regclass('dashboard_cache.rollup_state')").fetchone()[0]:
        assert conn.execute("SELECT has_column_privilege(current_user,'dashboard_cache.daily_account_activity','day','SELECT')").fetchone()[0]
        assert conn.execute("SELECT has_column_privilege(current_user,'dashboard_cache.rollup_state','watermark','SELECT')").fetchone()[0]
    for write_op in ('INSERT','UPDATE','DELETE'):
        assert not conn.execute("SELECT has_table_privilege(current_user,'sales.orders',%s)",(write_op,)).fetchone()[0]
print('Read-only analytics and chatbot roles installed; queue, event payloads, phones, salaries, and writes denied.')
