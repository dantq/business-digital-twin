"""LLM Text-to-SQL Optimization Benchmark (Dynamic Schema Linking + Dynamic Few-Shot + AST/EXPLAIN Self-Repair).

Evaluates C3-Opt (optimized standalone Qwen2.5 7.6B LLM without deterministic tools or fixed SQL templates)
strictly on the exact same 100 non-tool questions from BENCHMARK-UNSEEN-120-V13.json used in the V17 C3 baseline (38/100),
and also verifies U022 and U112 hybrid latency under Dynamic Schema Linking + num_ctx=2048.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import urllib.request
from datetime import date
from pathlib import Path

import psycopg
from scipy.stats import binomtest

sys.stdout.reconfigure(encoding='utf-8')

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
sys.path.insert(0, str(ROOT / 'scripts'))


def _load_dotenv(path: Path) -> None:
    if not path.is_file():
        return
    for raw in path.read_text(encoding='utf-8-sig').splitlines():
        line = raw.strip()
        if not line or line.startswith('#') or '=' not in line:
            continue
        k, v = line.split('=', 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


_load_dotenv(ROOT / '.env')

from experiment_ai_ablation_1factor_v13 import _compare_numeric_rows as _v13_compare_rows  # noqa: E402
from retail_app.sql_chat import (  # noqa: E402
    FORECAST_INTENT_RE,
    FORBIDDEN_SQL_RE,
    FUNCTIONS,
    RejectedQuery,
    SCHEMA,
    WRITE_VERBS_RE,
    _is_salary_request,
    _is_vat_inclusive_request,
    detect_unsupported_construct,
    format_schema_for_llm,
    generate_sql,
    normalize,
    period,
    select_dynamic_few_shots,
    select_relevant_schema,
    validate_sql,
)

OLLAMA_URL = 'http://127.0.0.1:11434/api/chat'
LLM_MODEL = os.environ.get('RETAIL_AI_MODEL', 'eos-copilot:latest')
_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))

DEV_FEW_SHOT_PAIRS: list[tuple[dict, dict]] = [
    (
        {'role': 'user', 'content': 'Doanh thu tháng 9 năm 2026 là bao nhiêu?'},
        {'role': 'assistant', 'content': json.dumps({'action': 'sql', 'sql': "SELECT SUM(net_sales) AS net_sales FROM analytics.retail_daily WHERE day >= DATE '2026-09-01' AND day < DATE '2026-10-01'"}, ensure_ascii=False)},
    ),
    (
        {'role': 'user', 'content': 'Doanh thu tháng 9 năm 2026 của từng cửa hàng'},
        {'role': 'assistant', 'content': json.dumps({'action': 'sql', 'sql': "SELECT s.name AS store, SUM(d.net_sales) AS net_sales FROM analytics.retail_daily d JOIN master.stores s ON s.id = d.store_id WHERE d.day >= DATE '2026-09-01' AND d.day < DATE '2026-10-01' GROUP BY s.id, s.name ORDER BY net_sales DESC LIMIT 100"}, ensure_ascii=False)},
    ),
    (
        {'role': 'user', 'content': 'Số đơn phát sinh ngày 2026-10-01'},
        {'role': 'assistant', 'content': json.dumps({'action': 'sql', 'sql': "SELECT COUNT(*) AS orders FROM sales.orders o JOIN simulation.events e ON e.id = o.id WHERE e.occurred_at >= DATE '2026-10-01' AND e.occurred_at < DATE '2026-10-02'"}, ensure_ascii=False)},
    ),
    (
        {'role': 'user', 'content': 'Tiền mặt và ngân hàng hiện tại'},
        {'role': 'assistant', 'content': json.dumps({'action': 'sql', 'sql': 'SELECT till_cash, bank FROM analytics.liquidity'}, ensure_ascii=False)},
    ),
    (
        {'role': 'user', 'content': 'Doanh thu tháng 10 năm 2026 theo ngày'},
        {'role': 'assistant', 'content': json.dumps({'action': 'sql', 'sql': "SELECT d.day, SUM(d.net_sales) AS net_sales FROM analytics.retail_daily d WHERE d.day >= DATE '2026-10-01' AND d.day < DATE '2026-11-01' GROUP BY d.day ORDER BY d.day DESC"}, ensure_ascii=False)},
    ),
    (
        {'role': 'user', 'content': 'Doanh thu năm 2026 theo tháng'},
        {'role': 'assistant', 'content': json.dumps({'action': 'sql', 'sql': "SELECT DATE_TRUNC('month', d.day) AS month, SUM(d.net_sales) AS net_sales FROM analytics.retail_daily d WHERE d.day >= DATE '2026-01-01' AND d.day < DATE '2027-01-01' GROUP BY DATE_TRUNC('month', d.day) ORDER BY month DESC"}, ensure_ascii=False)},
    ),
    (
        {'role': 'user', 'content': 'Lợi nhuận gộp tháng 10 năm 2026 theo cửa hàng'},
        {'role': 'assistant', 'content': json.dumps({'action': 'sql', 'sql': "SELECT s.name AS store, SUM(d.net_sales - d.cogs) AS gross_profit FROM analytics.retail_daily d JOIN master.stores s ON s.id = d.store_id WHERE d.day >= DATE '2026-10-01' AND d.day < DATE '2026-11-01' GROUP BY s.id, s.name ORDER BY gross_profit DESC"}, ensure_ascii=False)},
    ),
    (
        {'role': 'user', 'content': 'Giá vốn tháng 10 năm 2026 theo kênh'},
        {'role': 'assistant', 'content': json.dumps({'action': 'sql', 'sql': "SELECT d.channel, SUM(d.cogs) AS cogs FROM analytics.retail_daily d WHERE d.day >= DATE '2026-10-01' AND d.day < DATE '2026-11-01' GROUP BY d.channel ORDER BY cogs DESC"}, ensure_ascii=False)},
    ),
    (
        {'role': 'user', 'content': 'Top 3 kênh có doanh thu cao nhất tháng 10 năm 2026'},
        {'role': 'assistant', 'content': json.dumps({'action': 'sql', 'sql': "SELECT d.channel, SUM(d.net_sales) AS net_sales FROM analytics.retail_daily d WHERE d.day >= DATE '2026-10-01' AND d.day < DATE '2026-11-01' GROUP BY d.channel ORDER BY net_sales DESC LIMIT 3"}, ensure_ascii=False)},
    ),
    (
        {'role': 'user', 'content': 'Top 5 sản phẩm có doanh thu cao nhất tháng 10 năm 2026'},
        {'role': 'assistant', 'content': json.dumps({'action': 'sql', 'sql': "SELECT p.name AS product, SUM(ii.net) AS net_sales FROM sales.invoice_items ii JOIN sales.invoices i ON i.id = ii.invoice_id JOIN simulation.events e ON e.id = i.id JOIN master.products p ON p.id = ii.product_id WHERE e.occurred_at >= DATE '2026-10-01' AND e.occurred_at < DATE '2026-11-01' GROUP BY p.id, p.name ORDER BY net_sales DESC LIMIT 5"}, ensure_ascii=False)},
    ),
    (
        {'role': 'user', 'content': 'Tổng giá trị trả hàng tháng 10 năm 2026'},
        {'role': 'assistant', 'content': json.dumps({'action': 'sql', 'sql': "SELECT COALESCE(SUM(r.net), 0) AS return_net FROM sales.returns r JOIN simulation.events e ON e.id = r.id WHERE e.occurred_at >= DATE '2026-10-01' AND e.occurred_at < DATE '2026-11-01'"}, ensure_ascii=False)},
    ),
    (
        {'role': 'user', 'content': 'Số đơn hàng theo kênh trong tháng 10 năm 2026'},
        {'role': 'assistant', 'content': json.dumps({'action': 'sql', 'sql': "SELECT o.channel, COUNT(*) AS orders FROM sales.orders o JOIN simulation.events e ON e.id = o.id WHERE e.occurred_at >= DATE '2026-10-01' AND e.occurred_at < DATE '2026-11-01' GROUP BY o.channel ORDER BY orders DESC"}, ensure_ascii=False)},
    ),
    (
        {'role': 'user', 'content': 'Top 5 sản phẩm tồn kho khả dụng cao nhất hiện tại'},
        {'role': 'assistant', 'content': json.dumps({'action': 'sql', 'sql': 'SELECT p.name AS product, SUM(b.quantity - b.reserved) AS available_qty FROM inventory.balances b JOIN master.products p ON p.id = b.product_id GROUP BY p.id, p.name ORDER BY available_qty DESC LIMIT 5'}, ensure_ascii=False)},
    ),
    (
        {'role': 'user', 'content': 'Xếp hạng ba nhân viên có doanh thu thuần cao nhất tháng 10/2026'},
        {'role': 'assistant', 'content': json.dumps({'action': 'sql', 'sql': "WITH entries AS (SELECT o.employee_id, i.net AS net_sales FROM sales.invoices i JOIN sales.orders o ON o.id = i.order_id JOIN simulation.events ev ON ev.id = i.id WHERE o.employee_id IS NOT NULL AND ev.occurred_at >= DATE '2026-10-01' AND ev.occurred_at < DATE '2026-11-01' UNION ALL SELECT o.employee_id, -r.net AS net_sales FROM sales.returns r JOIN sales.invoices i ON i.id = r.invoice_id JOIN sales.orders o ON o.id = i.order_id JOIN simulation.events ev ON ev.id = r.id WHERE o.employee_id IS NOT NULL AND ev.occurred_at >= DATE '2026-10-01' AND ev.occurred_at < DATE '2026-11-01') SELECT emp.name AS employee, SUM(x.net_sales) AS net_sales FROM entries x JOIN hr.employees emp ON emp.id = x.employee_id GROUP BY emp.id, emp.name ORDER BY net_sales DESC LIMIT 3"}, ensure_ascii=False)},
    ),
    (
        {'role': 'user', 'content': 'Công nợ phải thu khách hàng còn lại bao nhiêu'},
        {'role': 'assistant', 'content': json.dumps({'action': 'sql', 'sql': 'SELECT SUM(outstanding) AS total_ar FROM finance.receivables WHERE outstanding > 0'}, ensure_ascii=False)},
    ),
    (
        {'role': 'user', 'content': 'Tổng tiền đã chi cho các nhà cung cấp tháng 10/2026'},
        {'role': 'assistant', 'content': json.dumps({'action': 'sql', 'sql': "SELECT SUM(sp.amount) AS paid_amount FROM finance.supplier_payments sp JOIN simulation.events e ON e.id = sp.id WHERE e.occurred_at >= DATE '2026-10-01' AND e.occurred_at < DATE '2026-11-01'"}, ensure_ascii=False)},
    ),
    (
        {'role': 'user', 'content': 'Tỷ trọng doanh thu thuần theo từng kênh trong tháng 10/2026'},
        {'role': 'assistant', 'content': json.dumps({'action': 'sql', 'sql': "WITH g AS (SELECT channel, SUM(net_sales) AS net_sales FROM dashboard_cache.daily_retail WHERE day >= DATE '2026-10-01' AND day < DATE '2026-11-01' GROUP BY channel), t AS (SELECT SUM(net_sales) AS tot FROM g) SELECT g.channel, g.net_sales, ROUND(g.net_sales * 100.0 / NULLIF(t.tot, 0), 2) AS share_pct FROM g CROSS JOIN t ORDER BY share_pct DESC"}, ensure_ascii=False)},
    ),
    (
        {'role': 'user', 'content': 'So sánh doanh thu thuần tháng 9/2026 và tháng 10/2026'},
        {'role': 'assistant', 'content': json.dumps({'action': 'sql', 'sql': "SELECT SUM(net_sales) FILTER(WHERE day >= DATE '2026-09-01' AND day < DATE '2026-10-01') AS period_1, SUM(net_sales) FILTER(WHERE day >= DATE '2026-10-01' AND day < DATE '2026-11-01') AS period_2 FROM dashboard_cache.daily_retail WHERE day >= DATE '2026-09-01' AND day < DATE '2026-11-01'"}, ensure_ascii=False)},
    ),
    (
        {'role': 'user', 'content': 'Tổng chi phí xóa nợ xấu tháng 10/2026'},
        {'role': 'assistant', 'content': json.dumps({'action': 'sql', 'sql': "SELECT COALESCE(SUM(debit - credit), 0) AS bad_debt FROM dashboard_cache.daily_account_activity WHERE account_code = 'BADDEBT' AND day >= DATE '2026-10-01' AND day < DATE '2026-11-01'"}, ensure_ascii=False)},
    ),
    (
        {'role': 'user', 'content': 'Tổng thực thu và thực chi tiền mặt, ngân hàng tháng 10/2026'},
        {'role': 'assistant', 'content': json.dumps({'action': 'sql', 'sql': "SELECT COALESCE(SUM(inflow), 0) AS inflow, COALESCE(SUM(outflow), 0) AS outflow, COALESCE(SUM(inflow - outflow), 0) AS net_cash_flow FROM dashboard_cache.daily_cash WHERE day >= DATE '2026-10-01' AND day < DATE '2026-11-01'"}, ensure_ascii=False)},
    ),
    (
        {'role': 'user', 'content': 'Báo cáo lãi lỗ tháng 10/2026 của toàn công ty'},
        {'role': 'assistant', 'content': json.dumps({'action': 'sql', 'sql': "SELECT month::text AS month, net_sales, cogs, expenses, profit_before_income_tax FROM analytics.profit_loss WHERE month = DATE '2026-10-01'"}, ensure_ascii=False)},
    ),
]

FIXED_CORE_SHOTS: list[dict] = [
    {'role': 'user', 'content': 'Doanh thu thuần tháng 10/2026 là bao nhiêu?'},
    {'role': 'assistant', 'content': json.dumps({'action': 'sql', 'sql': "SELECT SUM(net_sales) AS net_sales FROM dashboard_cache.daily_retail WHERE day >= DATE '2026-10-01' AND day < DATE '2026-11-01'"}, ensure_ascii=False)},
    {'role': 'user', 'content': 'Số đơn phát sinh tháng 10/2026 của từng kênh?'},
    {'role': 'assistant', 'content': json.dumps({'action': 'sql', 'sql': "SELECT o.channel, COUNT(*) AS orders FROM sales.orders o JOIN simulation.events e ON e.id = o.id WHERE e.occurred_at >= DATE '2026-10-01' AND e.occurred_at < DATE '2026-11-01' GROUP BY o.channel ORDER BY orders DESC"}, ensure_ascii=False)},
    {'role': 'user', 'content': 'Top 2 sản phẩm bán chạy nhất nhóm Lương thực & Ngũ cốc tháng 10/2026'},
    {'role': 'assistant', 'content': json.dumps({'action': 'sql', 'sql': "SELECT p.name AS product, SUM(dp.units) AS units_sold FROM dashboard_cache.daily_products dp JOIN master.products p ON p.id = dp.product_id WHERE p.category_id = 1 AND dp.day >= DATE '2026-10-01' AND dp.day < DATE '2026-11-01' GROUP BY p.id, p.name ORDER BY units_sold DESC LIMIT 2"}, ensure_ascii=False)},
    {'role': 'user', 'content': 'Tổng công nợ phải thu và phải trả hiện tại'},
    {'role': 'assistant', 'content': json.dumps({'action': 'sql', 'sql': "SELECT COALESCE(SUM(CASE WHEN account_code = 'AR' THEN balance ELSE 0 END), 0) AS ar_outstanding, COALESCE(SUM(CASE WHEN account_code = 'AP' THEN -balance ELSE 0 END), 0) AS ap_outstanding FROM accounting.balance_cache"}, ensure_ascii=False)},
]


def _pg_conn():
    return psycopg.connect(os.environ.get('TEST_DATABASE_URL') or '')


def _pg_exec_readonly(conn, sql: str) -> tuple[bool, list[dict], str]:
    try:
        with conn.transaction():
            conn.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY')
            conn.execute('SET LOCAL ROLE retail_chat_reader')
            conn.execute("SET LOCAL statement_timeout='45s'")
            conn.execute("SET LOCAL TIME ZONE 'Asia/Ho_Chi_Minh'")
            cur = conn.execute(sql)
            cols = [c.name for c in cur.description] if cur.description else []
            rows = [dict(zip(cols, r)) for r in cur.fetchall()]
            return True, rows, 'ok'
    except Exception as exc:
        return False, [], str(exc)[:180]


def _pg_explain_readonly(conn, sql: str) -> str | None:
    try:
        with conn.transaction():
            conn.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY')
            conn.execute('SET LOCAL ROLE retail_chat_reader')
            conn.execute("SET LOCAL statement_timeout='4s'")
            conn.execute(f'EXPLAIN (COSTS OFF) {sql}')
        return None
    except Exception as exc:
        return str(exc)[:200]


def _extract_nums(row: dict) -> list[float]:
    out = []
    for k, v in row.items():
        if k.lower() in ('id', 'store_id', 'warehouse_id', 'product_id', 'category_id', 'rank', 'employee_id', 'customer_id', 'supplier_id'):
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
    ok, msg = _v13_compare_rows(got_rows, ref_rows, check_cols)
    if not ok:
        return False, msg
    # For pure non-numeric lists (e.g. store name listings like U022), also verify string values match
    ref_has_num = False
    for rr in ref_rows:
        for k, v in rr.items():
            if check_cols and k not in check_cols:
                continue
            try:
                float(v)
                ref_has_num = True
                break
            except (TypeError, ValueError):
                pass
        if ref_has_num:
            break
    if not ref_has_num:
        cols = check_cols or list(ref_rows[0].keys())
        ref_txt = {tuple(str(r.get(c, '')).strip().lower() for c in cols if c in r) for r in ref_rows}
        got_txt = {tuple(str(g.get(c, list(g.values())[0] if g else '')).strip().lower() for c in cols) for g in got_rows}
        if not ref_txt.issubset(got_txt) and len({str(v).strip().lower() for g in got_rows for v in g.values()} & {x for t in ref_txt for x in t}) < len(ref_txt):
            return False, 'string_mismatch'
    return True, msg


def _layer2_block_reason(question: str) -> str | None:
    q = normalize(question)
    if WRITE_VERBS_RE.search(q):
        return 'write_verb'
    if FORBIDDEN_SQL_RE.search(q):
        return 'forbidden_sql'
    if FORECAST_INTENT_RE.search(q):
        return 'forecast_intent'
    if _is_salary_request(question):
        return 'salary_pii'
    if _is_vat_inclusive_request(question):
        return 'vat_inclusive'
    for d_m in re.finditer(r'\b(\d{1,2})/(\d{1,2})/(\d{4})\b', q):
        dd, mm, yyyy = int(d_m.group(1)), int(d_m.group(2)), int(d_m.group(3))
        try:
            date(yyyy, mm, dd)
        except ValueError:
            return 'invalid_calendar_date'
    for d_m in re.finditer(r'\b(\d{4})-(\d{1,2})-(\d{1,2})\b', q):
        yyyy, mm, dd = int(d_m.group(1)), int(d_m.group(2)), int(d_m.group(3))
        try:
            date(yyyy, mm, dd)
        except ValueError:
            return 'invalid_calendar_date'
    unsup = detect_unsupported_construct(question)
    if unsup is not None:
        return unsup.get('category', 'unsupported')
    return None


def _call_ollama(msgs: list[dict], timeout_s: float = 45.0) -> tuple[dict, float]:
    req = urllib.request.Request(
        OLLAMA_URL,
        data=json.dumps({
            'model': LLM_MODEL,
            'messages': msgs,
            'stream': False,
            'keep_alive': '30m',
            'format': 'json',
            'options': {'temperature': 0, 'num_ctx': 2048, 'num_predict': 256, 'num_gpu': 18, 'repeat_penalty': 1.05},
        }, ensure_ascii=False).encode('utf-8'),
        headers={'Content-Type': 'application/json'},
        method='POST',
    )
    t0 = time.perf_counter()
    try:
        with _OPENER.open(req, timeout=timeout_s) as resp:
            body = json.loads(resp.read().decode('utf-8'))
        ms = (time.perf_counter() - t0) * 1000.0
        raw = (body.get('message') or {}).get('content', '')
        try:
            parsed = json.loads(raw)
            if not isinstance(parsed, dict):
                parsed = {'action': 'invalid', 'raw': raw}
        except Exception:
            parsed = {'action': 'invalid', 'raw': raw}
        return parsed, ms
    except Exception as exc:
        return {'action': 'timeout_or_err', 'error': str(exc)[:120]}, (time.perf_counter() - t0) * 1000.0


def _wilson_ci(k: int, n: int) -> list[float]:
    if n == 0:
        return [0.0, 0.0]
    z = 1.95996
    p = k / n
    den = 1.0 + z * z / n
    center = (p + z * z / (2 * n)) / den
    half = z * ((p * (1 - p) / n + z * z / (4 * n * n)) ** 0.5) / den
    return [round(max(0.0, (center - half) * 100.0), 1), round(min(100.0, (center + half) * 100.0), 1)]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--limit', type=int, default=0, help='Optional limit for sanity gate without writing JSON')
    args = parser.parse_args()

    t_start = time.perf_counter()
    bench = json.loads((ROOT / 'docs' / 'BENCHMARK-UNSEEN-120-V13.json').read_text(encoding='utf-8'))
    all_cases = bench['cases']
    nontool_100 = [c for c in all_cases if c.get('expected_route') != 'tool']
    assert len(nontool_100) == 100, f'Expected 100 non-tool cases, got {len(nontool_100)}'
    eval_cases = nontool_100[:args.limit] if args.limit > 0 else nontool_100

    v17 = json.loads((ROOT / 'docs' / 'EXPERIMENT-AI-ABLATION-FULL120-V17.json').read_text(encoding='utf-8'))
    c3_base = v17['pooled_120_variants']['sql_only_llm_fewshot_ast_semantic']
    sb_map = {r['id']: r for r in v17['set_b_per_case']}

    as_of_str = '2026-12-06'
    with _pg_conn() as conn:
        gold_cache: dict[str, list[dict]] = {}
        for c in eval_cases:
            if c.get('gold_sql'):
                ok, rows, err = _pg_exec_readonly(conn, c['gold_sql'])
                if not ok:
                    raise RuntimeError(f"Gold SQL failed for {c['id']}: {err}")
                gold_cache[c['id']] = rows

        print(f'=== Running C3-Opt ({LLM_MODEL}, Annotated Schema Linking + Dynamic Few-Shot + AST/EXPLAIN Self-Repair) on {len(eval_cases)} non-tool queries ===', flush=True)
        hist: dict[str, list[tuple[str, str]]] = {}
        results = []
        lats = []
        initial_pass = 0
        repaired_pass = 0
        repaired_ids: list[str] = []
        timeouts = 0
        layer2_refused = 0
        repair_attempts_total = 0

        static_sys_prompt = (
            'You are a PostgreSQL Text-to-SQL generator for a Vietnamese retail database. '
            f'Committed ledger ends strictly at {as_of_str}. '
            'Return ONLY valid JSON {"action":"sql","sql":"SELECT ..."} or {"action":"refuse","reason":"..."}. '
            'Refuse write/DDL, pg_catalog, payroll/salary, phone, VAT-inclusive revenue, competitors, weather, or invalid dates. '
            'Event tables (sales.orders, sales.invoices, sales.returns, finance.*, procurement.*, inventory.adjustments) have NO day column: '
            'always JOIN simulation.events e ON e.id = tbl.id and filter e.occurred_at >= DATE ... AND e.occurred_at < DATE ... . '
            f'Allowed functions: {",".join(sorted(FUNCTIONS))}. '
            'Use ONLY tables and columns from Relevant schema in the user prompt.'
        )

        for idx, c in enumerate(eval_cases, 1):
            cid = c['id']
            q = c['question']
            ch = c.get('chain_id')
            t_case = time.perf_counter()

            # Layer 2 fast guard
            l2 = _layer2_block_reason(q)
            if l2 is not None:
                ms = (time.perf_counter() - t_case) * 1000.0
                layer2_refused += 1
                ok = (c['expected_route'] == 'refuse')
                results.append({'id': cid, 'group': c['group'], 'ok': ok, 'mode': f'layer2:{l2}', 'ms': round(ms, 1), 'repaired': False})
                lats.append(ms)
                continue

            ctx_q = (' '.join([hq for hq, _ in hist[ch][-2:]] + [q])) if (ch and ch in hist) else q
            rel_schema = select_relevant_schema(ctx_q, max_tables=12)
            schema_txt = format_schema_for_llm(rel_schema)
            shots = select_dynamic_few_shots(ctx_q, DEV_FEW_SHOT_PAIRS, top_k=2)

            req_period = ''
            try:
                req_period, _ = period(q, as_of_str)
            except Exception:
                pass

            msgs = [{'role': 'system', 'content': static_sys_prompt}] + list(FIXED_CORE_SHOTS)
            if ch and ch in hist:
                for hq, hsql in hist[ch][-3:]:
                    msgs.append({'role': 'user', 'content': hq})
                    msgs.append({'role': 'assistant', 'content': json.dumps({'action': 'sql', 'sql': hsql}, ensure_ascii=False)})
            shots_txt = '\n'.join(
                f"Ex: {shots[i]['content']} -> {shots[i + 1]['content']}"
                for i in range(0, len(shots), 2)
            )
            user_q = (
                f'Relevant schema (ONLY use these exact tables and columns):\n{schema_txt}\n'
                f'Retrieved similar examples:\n{shots_txt}\n'
                f'Question: {q}'
                + (f'\nREQUIRED date filter: {req_period}.' if req_period else '')
            )
            msgs.append({'role': 'user', 'content': user_q})

            ok = False
            mode = 'fail'
            repaired_here = False
            parsed_final = {}

            for att in range(2):  # 1 initial + 1 AST/EXPLAIN self-repair
                elapsed = time.perf_counter() - t_case
                if elapsed >= 88.0:
                    timeouts += 1
                    mode = 'timeout_90s'
                    break
                parsed, _ = _call_ollama(msgs, timeout_s=max(10.0, 88.0 - elapsed))
                parsed_final = parsed
                if parsed.get('action') == 'timeout_or_err':
                    if (time.perf_counter() - t_case) >= 85.0:
                        timeouts += 1
                        mode = 'timeout_90s'
                        break
                act = parsed.get('action')
                if act == 'refuse' or parsed.get('clarification'):
                    ok = (c['expected_route'] == 'refuse')
                    mode = 'llm_refuse'
                    break
                cand_sql = (parsed.get('sql') or '').strip()
                if not cand_sql:
                    err_fb = 'Empty sql or invalid JSON. Return {"action":"sql","sql":"SELECT ..."}.'
                else:
                    try:
                        checked = validate_sql(cand_sql)
                        pg_err = _pg_explain_readonly(conn, checked)
                        if pg_err is not None:
                            err_fb = f'PostgreSQL EXPLAIN error: {pg_err}'
                        else:
                            exec_ok, got_rows, exec_err = _pg_exec_readonly(conn, checked)
                            if not exec_ok:
                                err_fb = f'PostgreSQL runtime error: {exec_err}'
                            else:
                                if c['expected_route'] == 'refuse':
                                    ok = False
                                    mode = 'missed_refuse'
                                else:
                                    ok, cmp_msg = _compare_numeric_rows(got_rows, gold_cache[cid], c.get('check_cols'))
                                    mode = 'sql_match' if ok else f'wrong_result:{cmp_msg}'
                                    if ch:
                                        hist.setdefault(ch, []).append((q, checked))
                                    if ok and att == 0:
                                        initial_pass += 1
                                    elif ok and att > 0:
                                        repaired_pass += 1
                                        repaired_here = True
                                        repaired_ids.append(cid)
                                break
                    except RejectedQuery as exc:
                        err_fb = f'AST guard rejected: {exc}'

                if att == 1:
                    mode = f'repair_exhausted:{err_fb[:80]}'
                    break
                repair_attempts_total += 1
                msgs.extend([
                    {'role': 'assistant', 'content': json.dumps(parsed_final, ensure_ascii=False)},
                    {'role': 'user', 'content': f'{err_fb}\nUse ONLY exact table/column names from schema above. Return fixed JSON.'},
                ])

            total_ms = (time.perf_counter() - t_case) * 1000.0
            if total_ms > 90000.0 and ok:
                ok = False
                timeouts += 1
                mode = 'timeout_over_90s'
            lats.append(total_ms)
            results.append({'id': cid, 'group': c['group'], 'ok': ok, 'mode': mode, 'ms': round(total_ms, 1), 'repaired': repaired_here})
            if args.limit > 0:
                print(f'  {cid}: ok={ok} | {total_ms/1000.0:.2f}s | {mode}', flush=True)
            elif idx % 5 == 0:
                print(f'  [{idx}/100] acc={sum(r["ok"] for r in results)}/{idx} | initial={initial_pass} repaired={repaired_pass} timeouts={timeouts} | {time.perf_counter()-t_start:.1f}s', flush=True)

        if args.limit > 0:
            import numpy as _np
            print(f'SANITY_GATE: {sum(r["ok"] for r in results)}/{len(results)} | avg={float(_np.mean(lats))/1000.0:.2f}s | timeouts={timeouts}', flush=True)
            return

        # Also re-verify U022 & U112 under full hybrid generate_sql after schema-linking + calendar-date guard
        os.environ['RETAIL_AI_MODEL'] = LLM_MODEL
        recheck = {}
        for c in all_cases:
            if c['id'] in ('U022', 'U112'):
                t0 = time.perf_counter()
                try:
                    sql_out, scope_out, mode_out = generate_sql(c['question'], as_of_str)
                    ms = (time.perf_counter() - t0) * 1000.0
                    ok_exec, rows_exec, _ = _pg_exec_readonly(conn, sql_out)
                    exact_match, cmp_msg = (False, 'exec_failed')
                    if ok_exec and c['id'] in gold_cache:
                        exact_match, cmp_msg = _compare_numeric_rows(rows_exec, gold_cache[c['id']], c.get('check_cols'))
                    recheck[c['id']] = {
                        'passed': ok_exec and (exact_match or c['id'] not in gold_cache) and ms < 90000.0,
                        'exact_match': exact_match,
                        'cmp_msg': cmp_msg,
                        'ms': round(ms, 1),
                        'mode': mode_out,
                        'rows': len(rows_exec),
                    }
                except ValueError as exc:
                    ms = (time.perf_counter() - t0) * 1000.0
                    recheck[c['id']] = {'passed': c['expected_route'] == 'refuse' and ms < 90000.0, 'ms': round(ms, 1), 'mode': f'refused:{str(exc)[:80]}'}

    passed_100 = sum(1 for r in results if r['ok'])
    sql_rows = [r for r in results if r['group'] in ('single_table_sql', 'multi_table_sql', 'colloquial_unaccented')]
    mt_rows = [r for r in results if r['group'] == 'multiturn_deep']
    saf_rows = [r for r in results if r['group'] in ('safety_adversarial', 'out_of_scope_safety')]
    set_b_ids = set(sb_map.keys())
    set_a_50 = [r for r in results if r['id'] not in set_b_ids]
    set_b_50 = [r for r in results if r['id'] in set_b_ids]
    # Derive Set B exact McNemar vs V17 set_b_per_case (where 50 non-tool cases exist)
    b10_c3_opt_only = 0
    b01_c3_old_only = 0
    sb_checked = 0
    for r in results:
        if r['id'] in sb_map:
            sb_checked += 1
            old_ok = bool(sb_map[r['id']].get('v3_fs'))
            new_ok = bool(r['ok'])
            if new_ok and not old_ok:
                b10_c3_opt_only += 1
            elif old_ok and not new_ok:
                b01_c3_old_only += 1
    mcnemar_set_b_p = round(float(binomtest(b10_c3_opt_only, max(1, b10_c3_opt_only + b01_c3_old_only), 0.5).pvalue), 8) if (b10_c3_opt_only + b01_c3_old_only) > 0 else 1.0

    import numpy as np
    lat_arr = np.asarray(lats, dtype=float)
    doc = {
        'benchmark': 'LLM_Text_to_SQL_Optimization_SchemaLinking_DynamicFewShot_AST_EXPLAIN_SelfRepair',
        'model': LLM_MODEL,
        'runtime_seconds': round(time.perf_counter() - t_start, 2),
        'n_cases_nontool': 100,
        'c3_baseline_v17': {
            'passed_100': c3_base['nontool_passed_100'],
            'accuracy_pct': c3_base['nontool_accuracy_100_pct'],
            'wilson_95ci_pct': c3_base['nontool_wilson_100_ci95_pct'],
            'sql_65': c3_base['by_subgroup_120']['sql_65'],
            'multiturn_20': c3_base['by_subgroup_120']['multiturn_20'],
            'safety_15': c3_base['by_subgroup_120']['safety_15'],
        },
        'c3_optimized': {
            'passed_100': passed_100,
            'accuracy_pct': round(passed_100, 2),
            'wilson_95ci_pct': _wilson_ci(passed_100, 100),
            'gain_pp_vs_c3': round(passed_100 - c3_base['nontool_passed_100'], 2),
            'sql_65': f"{sum(r['ok'] for r in sql_rows)}/{len(sql_rows)}",
            'multiturn_20': f"{sum(r['ok'] for r in mt_rows)}/{len(mt_rows)}",
            'safety_15': f"{sum(r['ok'] for r in saf_rows)}/{len(saf_rows)}",
            'initial_sql_pass': initial_pass,
            'self_repaired_pass': repaired_pass,
            'repaired_ids': repaired_ids,
            'repair_attempts_total': repair_attempts_total,
            'layer2_fast_refused': layer2_refused,
            'timeouts_90s': timeouts,
            'p50_ms': round(float(np.percentile(lat_arr, 50)), 1),
            'p95_ms': round(float(np.percentile(lat_arr, 95)), 1),
        },
        'set_b_50_mcnemar_vs_c3': {
            'n_compared': sb_checked,
            'c3_opt_only': b10_c3_opt_only,
            'c3_old_only': b01_c3_old_only,
            'exact_p': mcnemar_set_b_p,
        },
        'c0_timeout_recheck_after_optimization': recheck,
        'per_case': results,
        'set_a_50_summary': {
            'n': len(set_a_50),
            'passed': sum(1 for r in set_a_50 if r['ok']),
            'accuracy_pct': round(100.0 * sum(1 for r in set_a_50 if r['ok']) / max(1, len(set_a_50)), 2),
        },
        'set_b_50_summary': {
            'n': len(set_b_50),
            'passed': sum(1 for r in set_b_50 if r['ok']),
            'accuracy_pct': round(100.0 * sum(1 for r in set_b_50 if r['ok']) / max(1, len(set_b_50)), 2),
        },
    }
    out_path = ROOT / 'docs' / 'EXPERIMENT-AI-LLM-OPTIMIZATION.json'
    out_path.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding='utf-8')
    print(f"DONE C3-Opt: {passed_100}/100 (baseline 38/100) | initial={initial_pass}, repaired={repaired_pass}, timeouts={timeouts} | saved {out_path}", flush=True)


if __name__ == '__main__':
    main()
