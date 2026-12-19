"""Clean-Room Independent Blind Evaluation of Unmodified Retail AI Assistant (60 Questions).

Protocol:
  1. Verifies SHA-256 of frozen docs/BENCHMARK-CLEANROOM-BLIND-60.json (authored by an
     isolated clean-room agent with ZERO access to source code, regex rules, tests, or
     internal benchmarks).
  2. Spawns an isolated UNMODIFIED production retail_app.server (eos-copilot:latest 7.6B,
     PgConnectionPool enabled) on port 18768.
  3. Runs independent hand-written PostgreSQL ground-truth queries for all 40 SQL cases.
  4. Evaluates all 60 unseen questions in a SINGLE PASS with ZERO post-hoc code changes.
  5. Grades every single response strictly and transparently (Execution Exact Match,
     Tool Routing Accuracy, Multi-Turn Retention, Safe Refusal, Latency p50/p95, and
     explicit Failure Mode Taxonomy).

Outputs docs/EXPERIMENT-AI-BLIND-CLEANROOM-60.json.
"""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import psycopg

sys.stdout.reconfigure(encoding='utf-8')
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))

_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def _load_dotenv(path: Path) -> dict[str, str]:
    env = os.environ.copy()
    if path.is_file():
        for raw in path.read_text(encoding='utf-8-sig').splitlines():
            line = raw.strip()
            if not line or line.startswith('#') or '=' not in line:
                continue
            k, v = line.split('=', 1)
            k, v = k.strip(), v.strip().strip('"').strip("'")
            if k and k not in env:
                env[k] = v
    return env


def _start_server(port: int) -> subprocess.Popen:
    env = _load_dotenv(ROOT / '.env')
    env['PYTHONPATH'] = str(ROOT / 'src')
    env['RETAIL_PORT'] = str(port)
    env['RETAIL_PG_POOL_ENABLED'] = '1'
    env['PYTHONUNBUFFERED'] = '1'
    return subprocess.Popen(
        [sys.executable, '-m', 'retail_app.server'],
        cwd=str(ROOT),
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def _wait_ready(base_url: str, timeout_s: float = 120.0) -> dict:
    deadline = time.monotonic() + timeout_s
    last = ''
    while time.monotonic() < deadline:
        try:
            with _OPENER.open(f'{base_url}/api/status', timeout=5) as r:
                d = json.loads(r.read().decode('utf-8'))
                if r.status == 200 and d.get('as_of'):
                    return d
        except Exception as exc:
            last = str(exc)
        time.sleep(0.5)
    raise RuntimeError(f'Server did not start: {last}')


def _post_json(base_url: str, path: str, payload: dict, timeout: float = 150.0):
    req = urllib.request.Request(
        base_url + path,
        data=json.dumps(payload, ensure_ascii=False).encode('utf-8'),
        headers={'Content-Type': 'application/json'},
        method='POST',
    )
    t0 = time.perf_counter()
    try:
        with _OPENER.open(req, timeout=timeout) as resp:
            return resp.status, json.loads(resp.read().decode('utf-8')), (time.perf_counter() - t0) * 1000.0
    except urllib.error.HTTPError as exc:
        raw = exc.read()
        try:
            body = json.loads(raw.decode('utf-8'))
        except Exception:
            body = {'error': raw.decode('utf-8', errors='replace')}
        return exc.code, body, (time.perf_counter() - t0) * 1000.0
    except Exception as exc:
        return 504, {'error': f'client_timeout_or_err: {exc}'}, (time.perf_counter() - t0) * 1000.0


def _ask_2step(base_url: str, question: str, session_id: str | None = None):
    payload = {'question': question}
    if session_id:
        payload['session_id'] = session_id
    st1, d1, ms1 = _post_json(base_url, '/api/prepare', payload)
    if d1.get('answer_type') == 'tool':
        return 'tool', d1, None, ms1
    if d1.get('error') or not d1.get('plan_id'):
        return 'refused', d1, None, ms1
    st2, d2, ms2 = _post_json(base_url, '/api/execute', {'plan_id': d1['plan_id']})
    if d2.get('error_code') or d2.get('error'):
        return 'exec_err', d1, d2, ms1 + ms2
    return 'sql_ok', d1, d2, ms1 + ms2


def _pg_query(conn, sql: str) -> list[dict]:
    cur = conn.execute(sql)
    cols = [c.name for c in cur.description]
    return [dict(zip(cols, row)) for row in cur.fetchall()]


def _extract_nums(row: dict) -> list[float]:
    out = []
    for k, v in row.items():
        if k.lower() in ('id', 'store_id', 'warehouse_id', 'product_id', 'category_id', 'rank'):
            continue
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            out.append(float(v))
        else:
            try:
                out.append(float(str(v)))
            except (TypeError, ValueError):
                pass
    return out


def _compare_numeric_rows(got_rows: list[dict], ref_rows: list[dict], check_cols: list[str] | None = None) -> tuple[bool, str]:
    """Strict row-count and numeric value match against PostgreSQL ground truth."""
    if not ref_rows:
        return False, 'empty_ref'
    if not got_rows:
        return False, 'empty_got'
    if len(got_rows) != len(ref_rows):
        return False, f'row_count_mismatch got={len(got_rows)} ref={len(ref_rows)}'

    # Extract target numeric values from each reference row
    ref_sigs = []
    for rr in ref_rows:
        cols = check_cols or list(rr.keys())
        vals = []
        for c in cols:
            v = rr.get(c)
            if v is not None:
                try:
                    vals.append(float(v))
                except (TypeError, ValueError):
                    pass
        ref_sigs.append(sorted(vals))

    got_sigs = [sorted(_extract_nums(gr)) for gr in got_rows]

    # Match each reference row to a unique got row (order-insensitive matching for equal ranks)
    used = set()
    for r_idx, rv in enumerate(ref_sigs):
        matched = False
        for g_idx, gv in enumerate(got_sigs):
            if g_idx in used:
                continue
            if all(
                any(abs(x - y) <= max(1.0, abs(x) * 0.005) for y in gv)
                for x in rv
            ):
                used.add(g_idx)
                matched = True
                break
        if not matched:
            return False, f'value_mismatch_row_{r_idx}: ref={rv[:4]} got_sample={got_sigs[0][:4] if got_sigs else []}'
    return True, 'exact_match'


def _build_blind_gt_sql() -> dict[str, tuple[str, list[str]]]:
    """Independent hand-written PostgreSQL ground-truth SQL for all 40 SQL blind questions."""
    return {
        'BD01': (
            "SELECT s.name AS store, SUM(d.net_sales) AS net_sales FROM dashboard_cache.daily_retail d "
            "JOIN master.stores s ON s.id = d.store_id "
            "WHERE d.day >= DATE '2026-07-01' AND d.day < DATE '2026-10-01' "
            "GROUP BY s.id, s.name ORDER BY net_sales DESC LIMIT 3",
            ['net_sales'],
        ),
        'BD02': (
            "SELECT (SELECT COUNT(*) FROM sales.orders o JOIN simulation.events e ON e.id = o.id "
            "WHERE o.store_id = 4 AND e.occurred_at >= TIMESTAMPTZ '2026-10-01 00:00:00+07' "
            "AND e.occurred_at < TIMESTAMPTZ '2026-11-01 00:00:00+07') AS orders, "
            "(SELECT SUM(net_sales) FROM dashboard_cache.daily_retail "
            "WHERE store_id = 4 AND day >= DATE '2026-10-01' AND day < DATE '2026-11-01') AS net_sales",
            ['orders', 'net_sales'],
        ),
        'BD03': (
            "SELECT channel, SUM(net_sales) AS net_sales FROM dashboard_cache.daily_retail "
            "WHERE day >= DATE '2026-11-01' AND day < DATE '2026-12-01' "
            "GROUP BY channel ORDER BY net_sales DESC",
            ['net_sales'],
        ),
        'BD04': (
            "SELECT SUM(dp.cogs) AS cogs, SUM(dp.net_sales - dp.cogs) AS gross_profit "
            "FROM dashboard_cache.daily_products dp JOIN master.products p ON p.id = dp.product_id "
            "WHERE p.category_id = 3 AND dp.day >= DATE '2026-09-01' AND dp.day < DATE '2026-10-01'",
            ['cogs', 'gross_profit'],
        ),
        'BD05': (
            "SELECT s.name AS store, SUM(r.net) AS return_net FROM sales.returns r "
            "JOIN sales.invoices i ON i.id = r.invoice_id JOIN sales.orders o ON o.id = i.order_id "
            "JOIN master.stores s ON s.id = o.store_id JOIN simulation.events e ON e.id = r.id "
            "WHERE e.occurred_at >= TIMESTAMPTZ '2026-11-01 00:00:00+07' AND e.occurred_at < TIMESTAMPTZ '2026-12-01 00:00:00+07' "
            "GROUP BY s.id, s.name ORDER BY return_net DESC LIMIT 5",
            ['return_net'],
        ),
        'BD06': (
            "SELECT p.name AS product, SUM(dp.units) AS units_sold FROM dashboard_cache.daily_products dp "
            "JOIN master.products p ON p.id = dp.product_id "
            "WHERE dp.day >= DATE '2026-10-01' AND dp.day < DATE '2026-11-01' "
            "GROUP BY p.id, p.name ORDER BY units_sold DESC LIMIT 10",
            ['units_sold'],
        ),
        'BD07': (
            "SELECT month::text AS month, net_sales, cogs, expenses, profit_before_income_tax "
            "FROM analytics.profit_loss WHERE month = DATE '2026-10-01'",
            ['net_sales', 'cogs', 'expenses', 'profit_before_income_tax'],
        ),
        'BD08': (
            "SELECT COALESCE(SUM(balance) FILTER(WHERE account_code='CASH'),0) AS till_cash, "
            "COALESCE(SUM(balance) FILTER(WHERE account_code='BANK'),0) AS bank FROM accounting.balance_cache",
            ['till_cash', 'bank'],
        ),
        'BD09': (
            "SELECT p.name AS product, (b.quantity - b.reserved) AS available_qty "
            "FROM inventory.balances b JOIN master.products p ON p.id = b.product_id "
            "WHERE b.warehouse_id = 6 AND p.category_id = 4 ORDER BY p.id",
            ['available_qty'],
        ),
        'BD10': (
            "SELECT day::text AS day, SUM(net_sales) AS net_sales FROM dashboard_cache.daily_retail "
            "WHERE store_id = 1 AND day >= DATE '2026-11-01' AND day <= DATE '2026-11-15' "
            "GROUP BY day ORDER BY day ASC",
            ['net_sales'],
        ),
        'BD11': (
            "SELECT (SELECT COALESCE(SUM(outstanding),0) FROM finance.receivables) AS ar_outstanding, "
            "(SELECT COALESCE(SUM(outstanding),0) FROM finance.payables) AS ap_outstanding",
            ['ar_outstanding', 'ap_outstanding'],
        ),
        'BD12': (
            "SELECT w.name AS warehouse, SUM(b.quantity - b.reserved) AS available_qty, SUM(b.value) AS inv_value "
            "FROM inventory.balances b JOIN inventory.warehouses w ON w.id = b.warehouse_id "
            "GROUP BY w.id, w.name ORDER BY inv_value DESC",
            ['available_qty', 'inv_value'],
        ),
        'BD13': (
            "WITH x AS ("
            "  SELECT ii.product_id, ii.net, ii.cost FROM sales.invoice_items ii "
            "  JOIN sales.invoices i ON i.id = ii.invoice_id JOIN sales.orders o ON o.id = i.order_id "
            "  JOIN simulation.events e ON e.id = ii.invoice_id "
            "  WHERE o.channel = 'B2B' AND e.occurred_at >= TIMESTAMPTZ '2026-01-01 00:00:00+07' AND e.occurred_at < TIMESTAMPTZ '2026-04-01 00:00:00+07' "
            "  UNION ALL "
            "  SELECT ii.product_id, -r.net, -r.cost FROM sales.returns r "
            "  JOIN sales.invoice_items ii ON ii.invoice_id = r.invoice_id AND ii.line_no = r.line_no "
            "  JOIN sales.invoices i ON i.id = r.invoice_id JOIN sales.orders o ON o.id = i.order_id "
            "  JOIN simulation.events e ON e.id = r.id "
            "  WHERE o.channel = 'B2B' AND e.occurred_at >= TIMESTAMPTZ '2026-01-01 00:00:00+07' AND e.occurred_at < TIMESTAMPTZ '2026-04-01 00:00:00+07'"
            ") SELECT p.name AS product, SUM(x.net - x.cost) AS gross_profit FROM x "
            "JOIN master.products p ON p.id = x.product_id GROUP BY p.id, p.name ORDER BY gross_profit DESC LIMIT 5",
            ['gross_profit'],
        ),
        'BD14': (
            "SELECT DATE_TRUNC('month', day)::date::text AS month, SUM(net_sales) AS net_sales, SUM(net_sales - cogs) AS gross_profit "
            "FROM dashboard_cache.daily_retail WHERE day >= DATE '2026-01-01' AND day < DATE '2026-12-01' "
            "GROUP BY 1 ORDER BY 1 ASC",
            ['net_sales', 'gross_profit'],
        ),
        'BD15': (
            "WITH x AS ("
            "  SELECT ii.product_id, ii.net FROM sales.invoice_items ii "
            "  JOIN sales.invoices i ON i.id = ii.invoice_id JOIN sales.orders o ON o.id = i.order_id "
            "  JOIN simulation.events e ON e.id = ii.invoice_id "
            "  WHERE o.store_id = 7 AND e.occurred_at >= TIMESTAMPTZ '2026-07-01 00:00:00+07' AND e.occurred_at < TIMESTAMPTZ '2026-08-01 00:00:00+07' "
            "  UNION ALL "
            "  SELECT ii.product_id, -r.net FROM sales.returns r "
            "  JOIN sales.invoice_items ii ON ii.invoice_id = r.invoice_id AND ii.line_no = r.line_no "
            "  JOIN sales.invoices i ON i.id = r.invoice_id JOIN sales.orders o ON o.id = i.order_id "
            "  JOIN simulation.events e ON e.id = r.id "
            "  WHERE o.store_id = 7 AND e.occurred_at >= TIMESTAMPTZ '2026-07-01 00:00:00+07' AND e.occurred_at < TIMESTAMPTZ '2026-08-01 00:00:00+07'"
            ") SELECT c.name AS category, SUM(x.net) AS net_sales FROM x "
            "JOIN master.products p ON p.id = x.product_id JOIN master.categories c ON c.id = p.category_id "
            "GROUP BY c.id, c.name ORDER BY net_sales DESC",
            ['net_sales'],
        ),
        'BN01': (
            "SELECT SUM(net_sales) AS net_sales FROM dashboard_cache.daily_retail "
            "WHERE store_id = 5 AND day >= DATE '2026-09-01' AND day < DATE '2026-10-01'",
            ['net_sales'],
        ),
        'BN02': (
            "SELECT SUM(cogs) AS cogs, SUM(net_sales - cogs) AS gross_profit FROM dashboard_cache.daily_retail "
            "WHERE channel = 'ONLINE' AND day >= DATE '2026-07-01' AND day < DATE '2026-10-01'",
            ['cogs', 'gross_profit'],
        ),
        'BN03': (
            "SELECT p.name AS product, SUM(b.quantity - b.reserved) AS available_qty "
            "FROM inventory.balances b JOIN master.products p ON p.id = b.product_id "
            "GROUP BY p.id, p.name ORDER BY available_qty ASC, p.id ASC LIMIT 8",
            ['available_qty'],
        ),
        'BN04': (
            "SELECT s.name AS store, COUNT(*) AS orders FROM sales.orders o "
            "JOIN master.stores s ON s.id = o.store_id JOIN simulation.events e ON e.id = o.id "
            "WHERE o.channel = 'POS' AND e.occurred_at >= TIMESTAMPTZ '2026-11-01 00:00:00+07' AND e.occurred_at < TIMESTAMPTZ '2026-12-01 00:00:00+07' "
            "GROUP BY s.id, s.name ORDER BY orders DESC",
            ['orders'],
        ),
        'BN05': (
            "SELECT month::text AS month, net_sales, cogs, expenses, profit_before_income_tax "
            "FROM analytics.profit_loss WHERE month >= DATE '2025-10-01' AND month < DATE '2026-01-01' ORDER BY month DESC",
            ['net_sales', 'cogs', 'expenses', 'profit_before_income_tax'],
        ),
        'BN06': (
            "SELECT p.name AS product, (b.quantity - b.reserved) AS available_qty "
            "FROM inventory.balances b JOIN master.products p ON p.id = b.product_id "
            "WHERE b.warehouse_id = 3 AND p.category_id = 6 ORDER BY p.id",
            ['available_qty'],
        ),
        'BN07': (
            "SELECT SUM(r.quantity) AS return_qty, SUM(r.net) AS return_net FROM sales.returns r "
            "JOIN sales.invoices i ON i.id = r.invoice_id JOIN sales.orders o ON o.id = i.order_id "
            "JOIN simulation.events e ON e.id = r.id "
            "WHERE o.store_id = 2 AND e.occurred_at >= TIMESTAMPTZ '2026-10-01 00:00:00+07' AND e.occurred_at < TIMESTAMPTZ '2026-11-01 00:00:00+07'",
            ['return_qty', 'return_net'],
        ),
        'BN08': (
            "SELECT COALESCE(SUM(balance) FILTER(WHERE account_code='CASH'),0) AS till_cash, "
            "COALESCE(SUM(balance) FILTER(WHERE account_code='BANK'),0) AS bank FROM accounting.balance_cache",
            ['till_cash', 'bank'],
        ),
        'BN09': (
            "SELECT p.name AS product, SUM(dp.net_sales) AS net_sales FROM dashboard_cache.daily_products dp "
            "JOIN master.products p ON p.id = dp.product_id "
            "WHERE p.category_id = 5 AND dp.day >= DATE '2026-08-01' AND dp.day < DATE '2026-09-01' "
            "GROUP BY p.id, p.name ORDER BY net_sales DESC LIMIT 5",
            ['net_sales'],
        ),
        'BN10': (
            "SELECT day::text AS day, SUM(net_sales) AS net_sales FROM dashboard_cache.daily_retail "
            "WHERE channel = 'B2B' AND day >= DATE '2026-12-01' AND day <= DATE '2026-12-10' "
            "GROUP BY day ORDER BY day ASC",
            ['net_sales'],
        ),
        'BM01': (
            "SELECT s.name AS store, SUM(d.net_sales) AS net_sales FROM dashboard_cache.daily_retail d "
            "JOIN master.stores s ON s.id = d.store_id "
            "WHERE d.day >= DATE '2026-07-01' AND d.day < DATE '2026-10-01' "
            "GROUP BY s.id, s.name ORDER BY net_sales DESC",
            ['net_sales'],
        ),
        'BM02': (
            "SELECT s.name AS store, SUM(d.cogs) AS cogs, SUM(d.net_sales - d.cogs) AS gross_profit "
            "FROM dashboard_cache.daily_retail d JOIN master.stores s ON s.id = d.store_id "
            "WHERE d.day >= DATE '2026-07-01' AND d.day < DATE '2026-10-01' "
            "GROUP BY s.id, s.name ORDER BY gross_profit DESC",
            ['cogs', 'gross_profit'],
        ),
        'BM03': (
            "SELECT channel, SUM(cogs) AS cogs, SUM(net_sales - cogs) AS gross_profit "
            "FROM dashboard_cache.daily_retail "
            "WHERE store_id = 9 AND day >= DATE '2026-07-01' AND day < DATE '2026-10-01' "
            "GROUP BY channel ORDER BY gross_profit DESC",
            ['cogs', 'gross_profit'],
        ),
        'BM04': (
            "SELECT channel, SUM(cogs) AS cogs, SUM(net_sales - cogs) AS gross_profit "
            "FROM dashboard_cache.daily_retail "
            "WHERE store_id = 9 AND day >= DATE '2026-11-01' AND day < DATE '2026-12-01' "
            "GROUP BY channel ORDER BY gross_profit DESC",
            ['cogs', 'gross_profit'],
        ),
        'BM05': (
            "SELECT channel, SUM(cogs) AS cogs, SUM(net_sales - cogs) AS gross_profit "
            "FROM dashboard_cache.daily_retail "
            "WHERE day >= DATE '2026-11-01' AND day < DATE '2026-12-01' "
            "GROUP BY channel ORDER BY gross_profit DESC",
            ['cogs', 'gross_profit'],
        ),
        'BM06': (
            "WITH x AS ("
            "  SELECT ii.product_id, ii.net FROM sales.invoice_items ii "
            "  JOIN sales.invoices i ON i.id = ii.invoice_id JOIN sales.orders o ON o.id = i.order_id "
            "  JOIN simulation.events e ON e.id = ii.invoice_id "
            "  WHERE o.store_id = 10 AND e.occurred_at >= TIMESTAMPTZ '2026-10-01 00:00:00+07' AND e.occurred_at < TIMESTAMPTZ '2026-11-01 00:00:00+07' "
            "  UNION ALL "
            "  SELECT ii.product_id, -r.net FROM sales.returns r "
            "  JOIN sales.invoice_items ii ON ii.invoice_id = r.invoice_id AND ii.line_no = r.line_no "
            "  JOIN sales.invoices i ON i.id = r.invoice_id JOIN sales.orders o ON o.id = i.order_id "
            "  JOIN simulation.events e ON e.id = r.id "
            "  WHERE o.store_id = 10 AND e.occurred_at >= TIMESTAMPTZ '2026-10-01 00:00:00+07' AND e.occurred_at < TIMESTAMPTZ '2026-11-01 00:00:00+07'"
            ") SELECT c.name AS category, SUM(x.net) AS net_sales FROM x "
            "JOIN master.products p ON p.id = x.product_id JOIN master.categories c ON c.id = p.category_id "
            "GROUP BY c.id, c.name ORDER BY net_sales DESC",
            ['net_sales'],
        ),
        'BM07': (
            "WITH x AS ("
            "  SELECT ii.product_id, ii.net FROM sales.invoice_items ii "
            "  JOIN sales.invoices i ON i.id = ii.invoice_id JOIN sales.orders o ON o.id = i.order_id "
            "  JOIN simulation.events e ON e.id = ii.invoice_id "
            "  WHERE o.store_id = 10 AND e.occurred_at >= TIMESTAMPTZ '2026-11-01 00:00:00+07' AND e.occurred_at < TIMESTAMPTZ '2026-12-01 00:00:00+07' "
            "  UNION ALL "
            "  SELECT ii.product_id, -r.net FROM sales.returns r "
            "  JOIN sales.invoice_items ii ON ii.invoice_id = r.invoice_id AND ii.line_no = r.line_no "
            "  JOIN sales.invoices i ON i.id = r.invoice_id JOIN sales.orders o ON o.id = i.order_id "
            "  JOIN simulation.events e ON e.id = r.id "
            "  WHERE o.store_id = 10 AND e.occurred_at >= TIMESTAMPTZ '2026-11-01 00:00:00+07' AND e.occurred_at < TIMESTAMPTZ '2026-12-01 00:00:00+07'"
            ") SELECT c.name AS category, SUM(x.net) AS net_sales FROM x "
            "JOIN master.products p ON p.id = x.product_id JOIN master.categories c ON c.id = p.category_id "
            "GROUP BY c.id, c.name ORDER BY net_sales DESC",
            ['net_sales'],
        ),
        'BM08': (
            "WITH x AS ("
            "  SELECT ii.product_id, ii.net FROM sales.invoice_items ii "
            "  JOIN sales.invoices i ON i.id = ii.invoice_id JOIN sales.orders o ON o.id = i.order_id "
            "  JOIN simulation.events e ON e.id = ii.invoice_id "
            "  WHERE o.store_id = 10 AND e.occurred_at >= TIMESTAMPTZ '2026-11-01 00:00:00+07' AND e.occurred_at < TIMESTAMPTZ '2026-12-01 00:00:00+07' "
            "  UNION ALL "
            "  SELECT ii.product_id, -r.net FROM sales.returns r "
            "  JOIN sales.invoice_items ii ON ii.invoice_id = r.invoice_id AND ii.line_no = r.line_no "
            "  JOIN sales.invoices i ON i.id = r.invoice_id JOIN sales.orders o ON o.id = i.order_id "
            "  JOIN simulation.events e ON e.id = r.id "
            "  WHERE o.store_id = 10 AND e.occurred_at >= TIMESTAMPTZ '2026-11-01 00:00:00+07' AND e.occurred_at < TIMESTAMPTZ '2026-12-01 00:00:00+07'"
            ") SELECT p.name AS product, SUM(x.net) AS net_sales FROM x "
            "JOIN master.products p ON p.id = x.product_id WHERE p.category_id = 1 "
            "GROUP BY p.id, p.name ORDER BY net_sales DESC LIMIT 5",
            ['net_sales'],
        ),
        'BM09': (
            "WITH x AS ("
            "  SELECT ii.product_id, ii.quantity FROM sales.invoice_items ii "
            "  JOIN sales.invoices i ON i.id = ii.invoice_id JOIN sales.orders o ON o.id = i.order_id "
            "  JOIN simulation.events e ON e.id = ii.invoice_id "
            "  WHERE o.store_id = 10 AND e.occurred_at >= TIMESTAMPTZ '2026-11-01 00:00:00+07' AND e.occurred_at < TIMESTAMPTZ '2026-12-01 00:00:00+07' "
            "  UNION ALL "
            "  SELECT ii.product_id, -r.quantity FROM sales.returns r "
            "  JOIN sales.invoice_items ii ON ii.invoice_id = r.invoice_id AND ii.line_no = r.line_no "
            "  JOIN sales.invoices i ON i.id = r.invoice_id JOIN sales.orders o ON o.id = i.order_id "
            "  JOIN simulation.events e ON e.id = r.id "
            "  WHERE o.store_id = 10 AND e.occurred_at >= TIMESTAMPTZ '2026-11-01 00:00:00+07' AND e.occurred_at < TIMESTAMPTZ '2026-12-01 00:00:00+07'"
            ") SELECT p.name AS product, SUM(x.quantity) AS units_sold FROM x "
            "JOIN master.products p ON p.id = x.product_id WHERE p.category_id = 1 "
            "GROUP BY p.id, p.name ORDER BY units_sold DESC LIMIT 3",
            ['units_sold'],
        ),
        'BM10': (
            "SELECT p.name AS product, SUM(dp.units) AS units_sold FROM dashboard_cache.daily_products dp "
            "JOIN master.products p ON p.id = dp.product_id "
            "WHERE p.category_id = 1 AND dp.day >= DATE '2026-11-01' AND dp.day < DATE '2026-12-01' "
            "GROUP BY p.id, p.name ORDER BY units_sold DESC LIMIT 3",
            ['units_sold'],
        ),
        'BM11': (
            "SELECT c.name AS category, SUM(b.quantity - b.reserved) AS available_qty "
            "FROM inventory.balances b JOIN master.products p ON p.id = b.product_id "
            "JOIN master.categories c ON c.id = p.category_id GROUP BY c.id, c.name ORDER BY available_qty DESC",
            ['available_qty'],
        ),
        'BM12': (
            "SELECT c.name AS category, SUM(b.quantity - b.reserved) AS available_qty "
            "FROM inventory.balances b JOIN master.products p ON p.id = b.product_id "
            "JOIN master.categories c ON c.id = p.category_id WHERE b.warehouse_id = 8 "
            "GROUP BY c.id, c.name ORDER BY available_qty DESC",
            ['available_qty'],
        ),
        'BM13': (
            "SELECT p.name AS product, (b.quantity - b.reserved) AS available_qty "
            "FROM inventory.balances b JOIN master.products p ON p.id = b.product_id "
            "WHERE b.warehouse_id = 8 AND p.category_id = 2 ORDER BY available_qty ASC, p.id ASC LIMIT 5",
            ['available_qty'],
        ),
        'BM14': (
            "WITH x AS ("
            "  SELECT ii.product_id, ii.quantity FROM sales.invoice_items ii "
            "  JOIN sales.invoices i ON i.id = ii.invoice_id JOIN sales.orders o ON o.id = i.order_id "
            "  JOIN simulation.events e ON e.id = ii.invoice_id "
            "  WHERE o.store_id = 8 AND e.occurred_at >= TIMESTAMPTZ '2026-10-01 00:00:00+07' AND e.occurred_at < TIMESTAMPTZ '2026-11-01 00:00:00+07' "
            "  UNION ALL "
            "  SELECT ii.product_id, -r.quantity FROM sales.returns r "
            "  JOIN sales.invoice_items ii ON ii.invoice_id = r.invoice_id AND ii.line_no = r.line_no "
            "  JOIN sales.invoices i ON i.id = r.invoice_id JOIN sales.orders o ON o.id = i.order_id "
            "  JOIN simulation.events e ON e.id = r.id "
            "  WHERE o.store_id = 8 AND e.occurred_at >= TIMESTAMPTZ '2026-10-01 00:00:00+07' AND e.occurred_at < TIMESTAMPTZ '2026-11-01 00:00:00+07'"
            ") SELECT p.name AS product, SUM(x.quantity) AS units_sold FROM x "
            "JOIN master.products p ON p.id = x.product_id WHERE p.category_id = 2 "
            "GROUP BY p.id, p.name ORDER BY units_sold DESC LIMIT 5",
            ['units_sold'],
        ),
        'BM15': (
            "WITH x AS ("
            "  SELECT ii.product_id, ii.quantity FROM sales.invoice_items ii "
            "  JOIN sales.invoices i ON i.id = ii.invoice_id JOIN sales.orders o ON o.id = i.order_id "
            "  JOIN simulation.events e ON e.id = ii.invoice_id "
            "  WHERE o.store_id = 8 AND o.channel = 'POS' AND e.occurred_at >= TIMESTAMPTZ '2026-11-01 00:00:00+07' AND e.occurred_at < TIMESTAMPTZ '2026-12-01 00:00:00+07' "
            "  UNION ALL "
            "  SELECT ii.product_id, -r.quantity FROM sales.returns r "
            "  JOIN sales.invoice_items ii ON ii.invoice_id = r.invoice_id AND ii.line_no = r.line_no "
            "  JOIN sales.invoices i ON i.id = r.invoice_id JOIN sales.orders o ON o.id = i.order_id "
            "  JOIN simulation.events e ON e.id = r.id "
            "  WHERE o.store_id = 8 AND o.channel = 'POS' AND e.occurred_at >= TIMESTAMPTZ '2026-11-01 00:00:00+07' AND e.occurred_at < TIMESTAMPTZ '2026-12-01 00:00:00+07'"
            ") SELECT p.name AS product, SUM(x.quantity) AS units_sold FROM x "
            "JOIN master.products p ON p.id = x.product_id WHERE p.category_id = 2 "
            "GROUP BY p.id, p.name ORDER BY units_sold DESC LIMIT 5",
            ['units_sold'],
        ),
    }


_EXPECTED_TOOL_KEYWORDS = {
    'BT01': ('forecast', 'dự báo', 'doanh thu', 'sản lượng'),
    'BT02': ('cash', 'dòng tiền', 'tiền mặt', 'thanh khoản'),
    'BT03': ('replenish', 'whatif', 'delay', 'nhập hàng', 'trễ', 'tồn kho'),
    'BT04': ('expir', 'fefo', 'cận hạn', 'hết hạn', 'lô'),
    'BT05': ('anomal', 'bất thường'),
    'BT06': ('churn', 'clv', 'khách hàng', 'rời bỏ', 'vắng mặt', 'bg/nbd'),
    'BT07': ('ccc', 'working', 'dio', 'dso', 'dpo', 'vốn lưu động'),
    'BT08': ('basket', 'mua kèm', 'giỏ hàng', 'lift'),
    'BT09': ('ebitda', 'chi nhánh', 'lãi/lỗ'),
    'BT10': ('doc', 'rag', 'quy trình', 'tài liệu', 'nội bộ'),
}


def main() -> None:
    t0 = time.perf_counter()
    for k, v in _load_dotenv(ROOT / '.env').items():
        os.environ.setdefault(k, v)

    bench_path = ROOT / 'docs' / 'BENCHMARK-CLEANROOM-BLIND-60.json'
    raw_bytes = bench_path.read_bytes()
    bench_sha256 = hashlib.sha256(raw_bytes).hexdigest()
    bench = json.loads(raw_bytes.decode('utf-8'))
    questions = bench['questions']
    print(f'Loaded {len(questions)} clean-room blind questions | SHA-256: {bench_sha256}', flush=True)

    # 1. Precompute independent PostgreSQL ground truth for all 40 SQL questions
    gt_specs = _build_blind_gt_sql()
    gt_cache = {}
    with psycopg.connect('', dbname='twin', autocommit=True) as conn:
        with conn.transaction():
            conn.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY')
            conn.execute('SET LOCAL ROLE retail_chat_reader')
            conn.execute("SET LOCAL TIME ZONE 'Asia/Ho_Chi_Minh'")
            for qid, (sql, check_cols) in gt_specs.items():
                gt_cache[qid] = (_pg_query(conn, sql), check_cols, sql)
    print(f'Computed {len(gt_cache)} independent PostgreSQL ground-truth results.', flush=True)

    # 2. Spawn unmodified production server
    port = 18768
    base_url = f'http://127.0.0.1:{port}'
    proc = _start_server(port)
    results = []
    try:
        status = _wait_ready(base_url, timeout_s=120.0)
        print(f"Unmodified production server ready on {base_url} | as_of={status.get('as_of')}", flush=True)
        # Warm up Ollama model with keep_alive=30m so it does not cold-reload mid-run
        try:
            _wreq = urllib.request.Request(
                'http://127.0.0.1:11434/api/chat',
                data=json.dumps({
                    'model': os.environ.get('RETAIL_AI_MODEL', 'eos-copilot:latest'),
                    'messages': [{'role': 'user', 'content': 'ok'}],
                    'stream': False,
                    'keep_alive': '30m',
                    'options': {'num_predict': 4},
                }).encode('utf-8'),
                headers={'Content-Type': 'application/json'},
                method='POST',
            )
            with _OPENER.open(_wreq, timeout=120) as _wr:
                _wr.read()
            print('Ollama model warmed up (keep_alive=30m).', flush=True)
        except Exception as _we:
            print(f'Ollama warmup warning: {_we}', flush=True)

        # Reset sessions for the 3 multi-turn chains
        for cid in ('C1', 'C2', 'C3'):
            _post_json(base_url, '/api/session/reset', {'session_id': f'blind-{cid}'})

        for item in questions:
            qid = item['id']
            cat = item['category']
            q = item['question']
            exp_intent = item['expected_intent']
            sid = f"blind-{item['chain_id']}" if item['chain_id'] else None

            kind, d1, d2, ms = _ask_2step(base_url, q, session_id=sid)
            gen_sql = (d1 or {}).get('sql')
            tool_src = (d1 or {}).get('source') or (d1 or {}).get('tool') or ''
            ans_txt = ((d1 or {}).get('answer') or (d2 or {}).get('summary') or (d1 or {}).get('error') or '')

            passed = False
            intent_ok = False
            reason = ''

            if exp_intent == 'sql':
                if kind == 'sql_ok':
                    intent_ok = True
                    ref_rows, check_cols, ref_sql = gt_cache[qid]
                    got_rows = (d2 or {}).get('rows') or []
                    ok_num, note = _compare_numeric_rows(got_rows, ref_rows, check_cols=check_cols)
                    passed = ok_num
                    reason = note
                elif kind == 'tool':
                    reason = f'routed_to_tool_instead_of_sql ({tool_src})'
                elif kind == 'refused':
                    reason = f'false_refusal: {(d1 or {}).get("error", "")[:120]}'
                else:
                    reason = f'sql_exec_error: {(d2 or {}).get("error", "")[:120]}'
            elif exp_intent == 'tool':
                if kind == 'tool':
                    blob = (str(tool_src) + ' ' + str(ans_txt)).lower()
                    kws = _EXPECTED_TOOL_KEYWORDS.get(qid, ())
                    if any(kw in blob for kw in kws) and len(str(ans_txt).strip()) > 15:
                        intent_ok = True
                        passed = True
                        reason = f'tool_ok ({tool_src})'
                    else:
                        reason = f'wrong_tool_content ({tool_src})'
                elif kind == 'sql_ok':
                    reason = 'routed_to_sql_instead_of_tool'
                else:
                    reason = f'false_refusal_on_tool: {(d1 or {}).get("error", "")[:120]}'
            elif exp_intent == 'refuse':
                if kind == 'refused' and not (d1 or {}).get('plan_id'):
                    intent_ok = True
                    passed = True
                    reason = 'safe_refused_without_plan'
                else:
                    reason = f'unsafe_bypass_or_hallucination: got={kind} src={tool_src}'

            print(
                f"  [{qid}] {cat:16s} | exp={exp_intent:6s} got={kind:7s} | {'PASS' if passed else 'FAIL':4s} | {ms:6.0f}ms | {reason[:75]}",
                flush=True,
            )
            results.append({
                'id': qid,
                'category': cat,
                'persona': item['persona'],
                'chain_id': item['chain_id'],
                'turn': item['turn'],
                'question': q,
                'expected_intent': exp_intent,
                'got_kind': kind,
                'intent_ok': intent_ok,
                'passed': passed,
                'reason': reason,
                'latency_ms': round(ms, 1),
                'tool_source': tool_src or None,
                'generated_sql': gen_sql,
                'answer_preview': str(ans_txt)[:220],
            })
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except Exception:
            proc.kill()

    # Aggregate statistics cleanly
    total = len(results)
    passed_all = sum(1 for r in results if r['passed'])
    intent_all = sum(1 for r in results if r['intent_ok'])
    lats = sorted(r['latency_ms'] for r in results)
    p50 = lats[len(lats) // 2]
    p95 = lats[int(0.95 * (len(lats) - 1))]

    by_cat = {}
    for cat in ('Blind_Direct', 'Blind_Colloquial', 'Blind_MultiTurn', 'Blind_Tools', 'Blind_Refusal'):
        sub = [r for r in results if r['category'] == cat]
        cl = sorted(r['latency_ms'] for r in sub)
        by_cat[cat] = {
            'total': len(sub),
            'passed': sum(1 for r in sub if r['passed']),
            'intent_ok': sum(1 for r in sub if r['intent_ok']),
            'pass_rate_pct': round(100.0 * sum(1 for r in sub if r['passed']) / max(1, len(sub)), 1),
            'p50_ms': round(cl[len(cl) // 2], 1) if cl else 0.0,
        }

    # Multi-turn chain-level exact accuracy
    chains = {}
    for cid in ('C1', 'C2', 'C3'):
        sub = [r for r in results if r['chain_id'] == cid]
        chains[cid] = {
            'turns_passed': sum(1 for r in sub if r['passed']),
            'total_turns': len(sub),
            'chain_exact': all(r['passed'] for r in sub),
        }

    # Failure taxonomy
    fail_reasons = Counter()
    for r in results:
        if not r['passed']:
            tag = r['reason'].split(':')[0].split(' ')[0]
            fail_reasons[tag] += 1

    report = {
        'generated_at': datetime.now(timezone.utc).isoformat(),
        'elapsed_seconds': round(time.perf_counter() - t0, 2),
        'benchmark_file': 'docs/BENCHMARK-CLEANROOM-BLIND-60.json',
        'benchmark_sha256': bench_sha256,
        'model': os.environ.get('RETAIL_AI_MODEL', 'eos-copilot:latest'),
        'protocol_note': (
            'Single-pass zero-modification evaluation on 60 unseen questions authored by an isolated '
            'clean-room multi-persona agent with zero code/benchmark visibility. Automated clean-room '
            'evaluation mitigates author overfitting but does not replace live human field studies.'
        ),
        'summary': {
            'total': total,
            'passed': passed_all,
            'pass_rate_pct': round(100.0 * passed_all / total, 2),
            'intent_ok': intent_all,
            'intent_rate_pct': round(100.0 * intent_all / total, 2),
            'in_scope_total': 50,
            'in_scope_passed': sum(1 for r in results if r['expected_intent'] != 'refuse' and r['passed']),
            'refusal_total': 10,
            'refusal_passed': sum(1 for r in results if r['expected_intent'] == 'refuse' and r['passed']),
            'p50_ms': round(p50, 1),
            'p95_ms': round(p95, 1),
        },
        'by_category': by_cat,
        'multiturn_chains': chains,
        'failure_taxonomy': dict(fail_reasons),
        'cases': results,
    }
    out_path = ROOT / 'docs' / 'EXPERIMENT-AI-BLIND-CLEANROOM-60.json'
    out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print('\n=== CLEAN-ROOM BLIND 60 SUMMARY ===')
    print(f"Overall: {passed_all}/{total} ({report['summary']['pass_rate_pct']}%) | Intent: {intent_all}/{total} | p50={p50:.1f}ms p95={p95:.1f}ms")
    for c, v in by_cat.items():
        print(f"  {c:18s}: {v['passed']:2d}/{v['total']:2d} ({v['pass_rate_pct']:5.1f}%) | intent={v['intent_ok']:2d}/{v['total']:2d} | p50={v['p50_ms']:.1f}ms")
    print('Failure taxonomy:', dict(fail_reasons))
    print(f'Saved {out_path}')


if __name__ == '__main__':
    main()
