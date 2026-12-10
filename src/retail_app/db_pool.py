"""Thread-safe PostgreSQL connection pool for single-process retail_app HTTP server.

Uses a bounded LIFO queue around psycopg3 connections with strict transaction
rollback / state reset on return so SET LOCAL ROLE, search_path, work_mem,
and statement_timeout never leak across requests. Automatically falls back to
direct psycopg.connect when RETAIL_PG_POOL_ENABLED=0 or when psycopg.connect is
monkey-patched in unit tests.
"""
from __future__ import annotations

import atexit
import os
import queue
import threading
import time
from contextlib import contextmanager
from typing import Iterator

import psycopg

_ORIG_CONNECT = psycopg.connect


class PgConnectionPool:
    """Bounded, thread-safe PostgreSQL connection pool with health checking."""

    def __init__(self, max_size: int = 32, max_idle_seconds: float = 300.0) -> None:
        self._max_size = max(2, int(max_size))
        self._max_idle_seconds = float(max_idle_seconds)
        self._pools: dict[tuple[str, str], queue.LifoQueue] = {}
        self._lock = threading.Lock()
        self._stats = {
            'checkouts': 0,
            'reused': 0,
            'created': 0,
            'discarded': 0,
            'pool_hits_pct': 0.0,
        }

    def _get_queue(self, dsn: str, dbname: str) -> queue.LifoQueue:
        key = (dsn, dbname)
        q = self._pools.get(key)
        if q is None:
            with self._lock:
                q = self._pools.get(key)
                if q is None:
                    q = queue.LifoQueue(maxsize=self._max_size)
                    self._pools[key] = q
        return q

    def _is_enabled(self) -> bool:
        if os.getenv('RETAIL_PG_POOL_ENABLED', '1').strip().lower() in ('0', 'false', 'no', 'off'):
            return False
        # Respect unit-test monkeypatching of psycopg.connect
        if psycopg.connect is not _ORIG_CONNECT:
            return False
        return True

    @contextmanager
    def connection(
        self,
        dsn: str = '',
        *,
        dbname: str = 'twin',
        connect_timeout: int = 5,
        autocommit: bool = False,
        application_name: str | None = None,
    ) -> Iterator[psycopg.Connection]:
        if not self._is_enabled():
            kwargs = dict(dbname=dbname, connect_timeout=connect_timeout, autocommit=autocommit)
            if application_name:
                kwargs['application_name'] = application_name
            with psycopg.connect(dsn, **kwargs) as conn:
                yield conn
            return

        q = self._get_queue(dsn, dbname)
        conn = None
        reused = False
        now = time.monotonic()

        while True:
            try:
                cand, last_used = q.get_nowait()
            except queue.Empty:
                break
            if cand.closed or getattr(cand, 'broken', False) or (now - last_used) > self._max_idle_seconds:
                try:
                    cand.close()
                except Exception:
                    pass
                with self._lock:
                    self._stats['discarded'] += 1
                continue
            conn = cand
            reused = True
            break

        if conn is None:
            conn = _ORIG_CONNECT(dsn, dbname=dbname, connect_timeout=connect_timeout, autocommit=False)
            with self._lock:
                self._stats['created'] += 1

        with self._lock:
            self._stats['checkouts'] += 1
            if reused:
                self._stats['reused'] += 1
            if self._stats['checkouts'] > 0:
                self._stats['pool_hits_pct'] = round(
                    100.0 * self._stats['reused'] / self._stats['checkouts'], 2
                )

        discard = False
        try:
            # Ensure clean idle transaction state before switching autocommit mode
            if conn.info.transaction_status != psycopg.pq.TransactionStatus.IDLE:
                conn.rollback()
            if conn.autocommit != autocommit:
                conn.autocommit = autocommit
            yield conn
            if not autocommit and not conn.closed:
                # Read-only endpoints use rollback/commit cleanly so SET LOCAL resets
                if conn.info.transaction_status != psycopg.pq.TransactionStatus.IDLE:
                    conn.rollback()
        except psycopg.OperationalError:
            discard = True
            raise
        except Exception:
            if not conn.closed:
                try:
                    if not conn.autocommit and conn.info.transaction_status != psycopg.pq.TransactionStatus.IDLE:
                        conn.rollback()
                except Exception:
                    discard = True
            raise
        finally:
            if conn.closed or getattr(conn, 'broken', False):
                discard = True
            if not discard and autocommit:
                # Reset any session-level settings if autocommit was used
                try:
                    conn.execute('RESET ALL')
                    conn.autocommit = False
                except Exception:
                    discard = True
            if discard:
                try:
                    conn.close()
                except Exception:
                    pass
                with self._lock:
                    self._stats['discarded'] += 1
            else:
                try:
                    q.put_nowait((conn, time.monotonic()))
                except queue.Full:
                    try:
                        conn.close()
                    except Exception:
                        pass
                    with self._lock:
                        self._stats['discarded'] += 1

    def stats(self) -> dict:
        with self._lock:
            idle_total = sum(q.qsize() for q in self._pools.values())
            return dict(self._stats, idle_connections=idle_total, max_size=self._max_size, enabled=self._is_enabled())

    def close_all(self) -> None:
        with self._lock:
            for q in self._pools.values():
                while True:
                    try:
                        conn, _ = q.get_nowait()
                        conn.close()
                    except queue.Empty:
                        break
                    except Exception:
                        pass


_POOL_MAX = max(4, min(64, int(os.getenv('RETAIL_PG_POOL_MAX', '32'))))
PG_POOL = PgConnectionPool(max_size=_POOL_MAX)
atexit.register(PG_POOL.close_all)


def pooled_connection(
    dsn: str = '',
    *,
    dbname: str = 'twin',
    connect_timeout: int = 5,
    autocommit: bool = False,
    application_name: str | None = None,
):
    return PG_POOL.connection(
        dsn,
        dbname=dbname,
        connect_timeout=connect_timeout,
        autocommit=autocommit,
        application_name=application_name,
    )
