import os
import unittest
import uuid
from dataclasses import replace
from datetime import date,timedelta
from unittest.mock import patch
import psycopg
from psycopg import sql
from twin.model import Config,at,demand
from twin.behavior import profiles
from twin.engine import initialize,queue,record,run_until
from twin.checks import validate,benchmark
from twin.dashboard_rollups import install as install_dashboard_rollups
from retail_app.queries import QUERIES as DASHBOARD_SOURCE_QUERIES, ROLLUP_QUERIES as DASHBOARD_ROLLUP_QUERIES


class BehaviorV4Tests(unittest.TestCase):
    def test_reproducible_and_lifecycle(self):
        config=Config(); day=date(2024,5,10)
        orders=demand(config,day)
        self.assertEqual(orders,demand(config,day))
        active={p['id'] for p in profiles(config) if p['joined']<=day and (p['left'] is None or p['left']>day)}
        self.assertTrue(all(p['customer']==0 or p['customer'] in active for p in orders))
        self.assertTrue(any(p['customer']==0 for p in orders))
        self.assertTrue(all(1<=p['return_qty']<=p['lines'][p['return_line']-1]['qty'] for p in orders))
        with self.assertRaises(ValueError): Config(credit_line=-1).validate()


@unittest.skipUnless(os.getenv('TEST_DATABASE_URL'),'Set test admin connection')
class EnterpriseV4Tests(unittest.TestCase):
    def setUp(self):
        self.admin=psycopg.connect(os.environ['TEST_DATABASE_URL'],autocommit=True)
        self.database='twin_test_'+uuid.uuid4().hex
        self.admin.execute(sql.SQL('CREATE DATABASE {}').format(sql.Identifier(self.database)))
        self.conn=psycopg.connect(os.environ['TEST_DATABASE_URL'],dbname=self.database,autocommit=True)
        self.config=Config(products=6,customers=80,stores=1,suppliers=2,orders_per_day=1)

    def tearDown(self):
        self.conn.close()
        self.admin.execute(sql.SQL('DROP DATABASE {}').format(sql.Identifier(self.database)))
        self.admin.close()

    def order(self,key,**changes):
        when=at(date(2022,1,2),10)
        p=dict(id=key,when=when.isoformat(),customer=20,store=1,channel='POS',payment_method='CARD',
          lines=[dict(product=1,qty=2,unit_price=100000,discount=0)],delay=0,
          partial=False,late_days=0,delivery_hours=0,cancel=False,return_days=0,return_damaged=False,price_sensitivity=0)
        p.update(changes); queue(self.conn,key,when,'ORDER',p)

    def test_settlement_return_and_reconciliation(self):
        initialize(self.conn,self.config)
        self.order('card-return',return_days=1,return_qty=2)
        run_until(self.conn,self.config,at(date(2022,1,2),12))
        self.assertEqual(self.conn.execute("SELECT outstanding FROM finance.receivables WHERE id='delivery:card-return'").fetchone()[0],0)
        self.assertEqual(self.conn.execute("SELECT gross,fee,settled_by FROM finance.settlements WHERE receipt_id='collect2:delivery:card-return'").fetchone(),(220000,3300,None))
        run_until(self.conn,self.config,at(date(2022,1,5)))
        self.assertEqual(self.conn.execute("SELECT quantity,refund_due FROM sales.returns WHERE invoice_id='delivery:card-return'").fetchone(),(2,220000))
        self.assertIsNotNone(self.conn.execute("SELECT settled_by FROM finance.settlements WHERE receipt_id='collect2:delivery:card-return'").fetchone()[0])
        employee=self.conn.execute("""SELECT e.job FROM sales.orders o JOIN hr.employees e
          ON e.id=o.employee_id AND e.store_id=o.store_id WHERE o.id='card-return'""").fetchone()
        self.assertTrue(employee[0].startswith('Thu ngân'))
        from retail_app.sql_chat import generate_sql,validate_sql
        sql,_,_=generate_sql('Doanh thu theo nhân viên từ 2022-01-02 đến 2022-01-03','2022-01-05')
        validate_sql(sql)
        self.assertGreater(len(validate(self.conn)),55)
        self.assertEqual(benchmark(self.conn),18)

    def test_employee_ranking_subtracts_returns_by_return_date(self):
        initialize(self.conn,self.config)
        self.order('employee-net-return',return_days=1,return_qty=2)
        with patch('twin.engine.demand',return_value=[]):
            run_until(self.conn,self.config,at(date(2022,1,5)))
        employee_id=self.conn.execute("SELECT employee_id FROM sales.orders WHERE id='employee-net-return'").fetchone()[0]
        self.assertIsNotNone(employee_id)
        from retail_app.sql_chat import generate_sql,validate_sql
        sql,_,_=generate_sql('Doanh thu theo nhân viên từ 2022-01-02 đến 2022-01-03','2022-01-05')
        validate_sql(sql)
        rows=self.conn.execute(sql).fetchall()
        employee=next(row for row in rows if row[0]==employee_id)
        self.assertEqual(employee[-1],0)

    def test_v4_employee_migration_preserves_historical_nulls(self):
        from twin.engine import PRE_EMPLOYEE_ATTRIBUTION_SCHEMA_HASH
        initialize(self.conn,self.config)
        record(self.conn,'historical-unassigned',at(date(2022,1,1)),'ORDER',None,{})
        self.conn.execute("""INSERT INTO sales.orders
          (id,customer_id,store_id,status,channel,payment_method)
          VALUES('historical-unassigned',20,1,'CANCELLED','POS','CARD')""")
        self.conn.execute('ALTER TABLE sales.orders DROP CONSTRAINT sales_orders_employee_store_fkey')
        self.conn.execute('ALTER TABLE sales.orders DROP COLUMN employee_id')
        self.conn.execute('ALTER TABLE hr.employees DROP CONSTRAINT hr_employees_id_store_unique')
        self.conn.execute('UPDATE simulation.dataset SET schema_hash=%s WHERE id=1',(PRE_EMPLOYEE_ATTRIBUTION_SCHEMA_HASH,))
        initialize(self.conn,self.config)
        self.assertIsNone(self.conn.execute(
            "SELECT employee_id FROM sales.orders WHERE id='historical-unassigned'").fetchone()[0])

    def test_partial_receipts_and_overreceipt_rejection(self):
        initialize(self.conn,self.config)
        with self.conn.transaction():
            record(self.conn,'test-po',at(date(2022,1,1)),'PURCHASE_ORDER',None,{})
            self.conn.execute("INSERT INTO procurement.purchase_orders VALUES('test-po',1,1,1,12,85000,%s)",(at(date(2022,1,2)),))
            queue(self.conn,'receipt-a',at(date(2022,1,2),8),'GOODS_RECEIPT',{'purchase':'test-po','qty':6},'test-po')
            queue(self.conn,'receipt-b',at(date(2022,1,4),8),'GOODS_RECEIPT',{'purchase':'test-po','qty':6},'test-po')
        run_until(self.conn,self.config,at(date(2022,1,3)))
        self.assertEqual(self.conn.execute("SELECT sum(quantity) FROM procurement.goods_receipts WHERE purchase_id='test-po'").fetchone()[0],6)
        run_until(self.conn,self.config,at(date(2022,1,5)))
        self.assertEqual(self.conn.execute("SELECT count(*),sum(quantity) FROM procurement.goods_receipts WHERE purchase_id='test-po'").fetchone(),(2,12))
        from twin.engine import process
        with self.assertRaises(ValueError):
            with self.conn.transaction(): process(self.conn,self.config,'receipt-over',at(date(2022,1,5),8),'GOODS_RECEIPT','test-po',{'purchase':'test-po','qty':1})
        validate(self.conn)

    def test_expiry_cancels_reservations(self):
        initialize(self.conn,self.config)
        self.conn.execute("UPDATE inventory.lots SET expires_on='2022-01-03' WHERE product_id=1")
        self.order('expiring',channel='ONLINE',delivery_hours=48)
        self.order('expiring-at-night',channel='ONLINE',delivery_hours=15)
        run_until(self.conn,self.config,at(date(2022,1,2),12))
        self.assertEqual(self.conn.execute("SELECT status FROM sales.orders WHERE id='expiring'").fetchone()[0],'RESERVED')
        run_until(self.conn,self.config,at(date(2022,1,5)))
        self.assertEqual(self.conn.execute("SELECT status FROM sales.orders WHERE id='expiring'").fetchone()[0],'CANCELLED')
        self.assertEqual(self.conn.execute("SELECT status FROM sales.orders WHERE id='expiring-at-night'").fetchone()[0],'CANCELLED')
        self.assertEqual(self.conn.execute("SELECT count(*) FROM sales.invoices WHERE order_id='expiring-at-night'").fetchone()[0],0)
        self.assertGreater(self.conn.execute("SELECT count(*) FROM inventory.adjustments WHERE reason='Expired lot: unsellable'").fetchone()[0],0)
        validate(self.conn)

    def test_credit_limit_and_writeoff(self):
        self.config=replace(self.config,customer_credit_limit=300000)
        initialize(self.conn,self.config)
        self.order('a-credit',channel='B2B',delivery_hours=24,delay=14,default=True)
        self.order('b-credit',channel='B2B',delivery_hours=24,delay=14)
        run_until(self.conn,self.config,at(date(2022,1,2),12))
        self.assertEqual(self.conn.execute("SELECT outcome FROM sales.order_decisions WHERE order_id='b-credit'").fetchone()[0],'CREDIT_REJECTED')
        run_until(self.conn,self.config,at(date(2022,4,20)))
        self.assertEqual(self.conn.execute("SELECT amount FROM finance.writeoffs WHERE invoice_id='delivery:a-credit'").fetchone()[0],220000)
        employee_job=self.conn.execute("""SELECT e.job FROM sales.orders o JOIN hr.employees e
          ON e.id=o.employee_id AND e.store_id=o.store_id WHERE o.id='b-credit'""").fetchone()[0]
        self.assertTrue(employee_job.startswith('Nhân viên bán hàng'))
        validate(self.conn)

    def test_liquidity_limit_deferral_and_interest(self):
        self.config=replace(self.config,initial_capital=120000000,credit_line=200000)
        run_until(self.conn,self.config,at(date(2022,1,25)))
        till,bank,pending,loan=self.conn.execute('SELECT * FROM analytics.liquidity').fetchone()
        self.assertGreaterEqual(till,0); self.assertGreaterEqual(bank,0); self.assertLessEqual(loan,200000)
        self.assertGreater(self.conn.execute('SELECT count(*) FROM finance.payment_deferrals').fetchone()[0],0)
        self.assertGreater(self.conn.execute('SELECT count(*) FROM finance.interest_accruals').fetchone()[0],0)
        validate(self.conn)

    def test_replay_split_run_and_rollback(self):
        end=at(date(2022,2,8))
        run_until(self.conn,self.config,at(date(2022,1,12),12))
        run_until(self.conn,self.config,end)
        query="SELECT md5(string_agg(row_to_json(l)::text,'' ORDER BY event_id,line_no)) FROM accounting.journal_lines l"
        expected=self.conn.execute(query).fetchone()[0]
        run_until(self.conn,self.config,end)
        self.assertEqual(expected,self.conn.execute(query).fetchone()[0])
        from twin.engine import process
        def crash(*args):
            process(*args); raise RuntimeError('injected crash')
        with patch('twin.engine.process',crash):
            with self.assertRaises(RuntimeError): run_until(self.conn,self.config,end+timedelta(days=1))
        self.assertEqual(expected,self.conn.execute(query).fetchone()[0])
        other='twin_test_'+uuid.uuid4().hex
        self.admin.execute(sql.SQL('CREATE DATABASE {}').format(sql.Identifier(other)))
        try:
            with psycopg.connect(os.environ['TEST_DATABASE_URL'],dbname=other,autocommit=True) as conn:
                run_until(conn,self.config,end)
                self.assertEqual(expected,conn.execute(query).fetchone()[0])
        finally:
            self.admin.execute(sql.SQL('DROP DATABASE {}').format(sql.Identifier(other)))
        validate(self.conn)

    def test_dashboard_rollups_backfill_match_sources_and_advance_atomically(self):
        initialize(self.conn,self.config)
        run_until(self.conn,self.config,at(date(2022,1,3),12))
        installed=install_dashboard_rollups(self.conn)
        self.assertEqual(installed['status'],'rebuilt')
        keys=tuple(DASHBOARD_ROLLUP_QUERIES)

        def compare_rollups():
            self.assertEqual(self.conn.execute('SELECT watermark FROM dashboard_cache.rollup_state WHERE id=1').fetchone()[0],
                             self.conn.execute('SELECT processed_until FROM simulation.dataset WHERE id=1').fetchone()[0])
            for key in keys:
                source=self.conn.execute(DASHBOARD_SOURCE_QUERIES[key]).fetchall()
                summarized=self.conn.execute(DASHBOARD_ROLLUP_QUERIES[key]).fetchall()
                with self.subTest(section=key):self.assertEqual(summarized,source)

        compare_rollups()
        self.conn.execute('ALTER TABLE dashboard_cache.daily_account_activity DROP COLUMN account_category')
        self.conn.execute('UPDATE dashboard_cache.rollup_state SET version=1 WHERE id=1')
        migrated=install_dashboard_rollups(self.conn)
        self.assertEqual(migrated['status'],'migrated')
        compare_rollups()
        run_until(self.conn,self.config,at(date(2022,1,6)))
        compare_rollups()

    def test_continuous_checkpoint_can_defer_full_audit_but_one_shot_keeps_it(self):
        initialize(self.conn,self.config)
        self.order('audit-cadence')
        with patch('twin.checks.validate') as full_audit:
            run_until(self.conn,self.config,at(date(2022,1,2),12),validate_final=False)
            full_audit.assert_not_called()
        with patch('twin.checks.validate',return_value={'example':True}) as full_audit:
            run_until(self.conn,self.config,at(date(2022,1,3),12))
            full_audit.assert_called_once_with(self.conn,save=True)


if __name__=='__main__': unittest.main()
