"""V10 unit tests for thread-safe PostgreSQL connection pool lifecycle and safety."""
from __future__ import annotations

import os
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest import mock

import psycopg

from retail_app.db_pool import PgConnectionPool


class _FakeInfo:
    def __init__(self):
        self.transaction_status = psycopg.pq.TransactionStatus.IDLE


class _FakeConn:
    def __init__(self, cid: int):
        self.cid = cid
        self.closed = False
        self.broken = False
        self.autocommit = False
        self.info = _FakeInfo()
        self.rolled_back = 0
        self.executed = []

    def execute(self, sql):
        self.executed.append(sql)
        if not self.autocommit:
            self.info.transaction_status = psycopg.pq.TransactionStatus.INTRANS
        return self

    def rollback(self):
        self.rolled_back += 1
        self.info.transaction_status = psycopg.pq.TransactionStatus.IDLE

    def close(self):
        self.closed = True


class DbPoolV10Tests(unittest.TestCase):
    def test_pool_reuses_connections_and_resets_transaction_state(self):
        created = []

        def fake_connect(*args, **kwargs):
            c = _FakeConn(len(created) + 1)
            created.append(c)
            return c

        pool = PgConnectionPool(max_size=4)
        with mock.patch('retail_app.db_pool._ORIG_CONNECT', side_effect=fake_connect), \
             mock.patch.object(pool, '_is_enabled', return_value=True):
            with pool.connection('', dbname='twin') as c1:
                c1.execute('SET LOCAL ROLE retail_chat_reader')
                cid1 = c1.cid
            # Connection should have been rolled back cleanly and returned to pool
            self.assertEqual(created[0].rolled_back, 1)
            self.assertFalse(created[0].closed)

            with pool.connection('', dbname='twin') as c2:
                cid2 = c2.cid
            self.assertEqual(cid1, cid2)
            self.assertEqual(len(created), 1)
            st = pool.stats()
            self.assertEqual(st['checkouts'], 2)
            self.assertEqual(st['reused'], 1)
            self.assertEqual(st['created'], 1)

    def test_pool_discards_broken_connection_on_operational_error(self):
        created = []

        def fake_connect(*args, **kwargs):
            c = _FakeConn(len(created) + 1)
            created.append(c)
            return c

        pool = PgConnectionPool(max_size=4)
        with mock.patch('retail_app.db_pool._ORIG_CONNECT', side_effect=fake_connect), \
             mock.patch.object(pool, '_is_enabled', return_value=True):
            with self.assertRaises(psycopg.OperationalError):
                with pool.connection('', dbname='twin') as c1:
                    raise psycopg.OperationalError('simulated drop')
            self.assertTrue(created[0].closed)
            with pool.connection('', dbname='twin') as c2:
                self.assertEqual(c2.cid, 2)

    def test_pool_is_thread_safe_under_concurrency(self):
        created = []

        def fake_connect(*args, **kwargs):
            c = _FakeConn(len(created) + 1)
            created.append(c)
            return c

        pool = PgConnectionPool(max_size=8)
        with mock.patch('retail_app.db_pool._ORIG_CONNECT', side_effect=fake_connect), \
             mock.patch.object(pool, '_is_enabled', return_value=True):
            def worker(_):
                with pool.connection('', dbname='twin') as c:
                    c.execute('SELECT 1')
                    return c.cid

            with ThreadPoolExecutor(max_workers=16) as ex:
                res = list(ex.map(worker, range(64)))
            self.assertEqual(len(res), 64)
            st = pool.stats()
            self.assertEqual(st['checkouts'], 64)
            self.assertGreater(st['reused'], 0)
            pool.close_all()

    def test_pool_disabled_env_var_bypasses_pool(self):
        pool = PgConnectionPool(max_size=4)
        with mock.patch.dict(os.environ, {'RETAIL_PG_POOL_ENABLED': '0'}):
            self.assertFalse(pool._is_enabled())
        from retail_app import server as srv
        self.assertIn('key', srv._API_DATA_WIRE_CACHE)
        self.assertIn('gzip', srv._API_DATA_WIRE_CACHE)


if __name__ == '__main__':
    unittest.main()
