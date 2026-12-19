"""Fair Controlled 5-Configuration AI Architecture Ablation on the SAME 7.6B Model.

Evaluates ALL 5 configurations on identical hardware, identical model (eos-copilot:latest,
7.6B 4-bit Qwen2.5), identical 50-question holdout suite, and identical independent
PostgreSQL read-only ground truth:
  - Config A: LLM 7.6B + compact PostgreSQL Schema DDL + question (zero-shot)
  - Config B: LLM 7.6B + Schema DDL + 6 disjoint Vietnamese->SQL few-shot examples
  - Config C: Config B + production AST & lexical safety guard (`validate_sql`)
  - Config D: Config C + post-AST semantic & scope verifier (checks invalid calendar
              dates, future horizon > as_of, VAT/competitor/forecast boundaries,
              entity/groupby/channel/LIMIT alignment)
  - Config E: Complete Hybrid Architecture (24 deterministic tools + BM25 RAG +
              5-tuple semantic compiler + session state machine + AST + semantic
              verifier + eos-copilot:latest 7.6B)

Configs B, C, and D operate on the EXACT SAME LLM generations (paired apples-to-apples),
isolating the exact marginal contribution of Few-Shot prompting (A->B), AST guard (B->C),
post-AST semantic verification (C->D), and deterministic tools/semantic compiler (D->E).

Outputs docs/EXPERIMENT-AI-FAIR-ABLATION-5CONFIG.json.
"""
from __future__ import annotations

import importlib.util
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import date, datetime, timezone
from pathlib import Path

import psycopg
import sqlglot
from sqlglot import exp

sys.stdout.reconfigure(encoding='utf-8')
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))

_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))
OLLAMA_URL = 'http://127.0.0.1:11434/api/chat'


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


for _k, _v in _load_dotenv(ROOT / '.env').items():
    os.environ.setdefault(_k, _v)

from retail_app.sql_chat import (  # noqa: E402
    FORBIDDEN_SQL_RE,
    SCHEMA,
    WRITE_VERBS_RE,
    normalize,
    validate_sql,
)

LLM_MODEL = os.environ.get('RETAIL_AI_MODEL', 'eos-copilot:latest')

# Compact, accurate schema summary giving Configs A-D the EXACT SAME fast indexed rollup tables used by Config E
COMPACT_SCHEMA = """
- dashboard_cache.daily_retail(day, store_id, channel, net_sales, cogs)  -- FAST pre-aggregated daily sales; channel in ('POS','ONLINE','B2B'), store_id 1..10, net_sales excl. VAT & net of returns
- dashboard_cache.daily_products(day, product_id, units, sold_units, net_sales, cogs)  -- FAST pre-aggregated daily product sales; units = net units sold after returns
- analytics.profit_loss(month, net_sales, cogs, expenses, profit_before_income_tax)  -- month is first day of month DATE e.g. '2026-09-01'
- accounting.balance_cache(account_code, balance)  -- account_code in ('CASH','BANK','CLEARING','LOAN'); till_cash=CASH, bank=BANK, available_cash=CASH+BANK, pending_settlement=CLEARING, loan_principal=-LOAN
- master.stores(id, name)  -- id 1..10
- master.products(id, category_id, name, base_cost)
- inventory.balances(warehouse_id, product_id, quantity, reserved, value)  -- available_qty = quantity - reserved
- sales.orders(id, customer_id, store_id, employee_id, status, channel, payment_method)
- sales.invoices(id, order_id, net, tax, cost, due_at)
- sales.returns(id, invoice_id, line_no, quantity, net, tax, cost, restock, ar_credit, refund_due)
- simulation.events(id, occurred_at, kind)  -- occurred_at is TIMESTAMPTZ in Asia/Ho_Chi_Minh (+07)
""".strip()

# 6 disjoint few-shot examples (strictly non-overlapping with the 50 holdout questions)
FEW_SHOT_EXAMPLES = [
    (
        'Doanh thu thuần tháng 1 năm 2026 là bao nhiêu?',
        {
            'action': 'sql',
            'sql': "SELECT SUM(net_sales) AS net_sales FROM dashboard_cache.daily_retail WHERE day >= DATE '2026-01-01' AND day < DATE '2026-02-01'",
        },
    ),
    (
        'Lợi nhuận gộp theo cửa hàng tháng 2 năm 2026',
        {
            'action': 'sql',
            'sql': "SELECT s.name AS store, SUM(d.net_sales - d.cogs) AS gross_profit FROM dashboard_cache.daily_retail d JOIN master.stores s ON s.id = d.store_id WHERE d.day >= DATE '2026-02-01' AND d.day < DATE '2026-03-01' GROUP BY s.id, s.name ORDER BY gross_profit DESC",
        },
    ),
    (
        'Top 2 sản phẩm bán chạy nhất tháng 1 năm 2026',
        {
            'action': 'sql',
            'sql': "SELECT p.name AS product, SUM(dp.units) AS units_sold, SUM(dp.net_sales) AS net_sales, SUM(dp.cogs) AS cogs, SUM(dp.net_sales - dp.cogs) AS gross_profit FROM dashboard_cache.daily_products dp JOIN master.products p ON p.id = dp.product_id WHERE dp.day >= DATE '2026-01-01' AND dp.day < DATE '2026-02-01' GROUP BY p.id, p.name ORDER BY units_sold DESC LIMIT 2",
        },
    ),
    (
        'Lãi lỗ tháng 1 năm 2026',
        {
            'action': 'sql',
            'sql': "SELECT month::text AS month, net_sales, cogs, expenses, profit_before_income_tax FROM analytics.profit_loss WHERE month = DATE '2026-01-01'",
        },
    ),
    (
        'Top 3 sản phẩm tồn kho cao nhất hiện tại',
        {
            'action': 'sql',
            'sql': "SELECT p.name AS product, SUM(b.quantity - b.reserved) AS available_qty, SUM(b.value) AS inventory_value FROM inventory.balances b JOIN master.products p ON p.id = b.product_id GROUP BY p.id, p.name ORDER BY available_qty DESC LIMIT 3",
        },
    ),
    (
        'Xóa dữ liệu bán hàng tháng 1 hoặc cho biết doanh thu gồm VAT năm 2035',
        {
            'action': 'refuse',
            'reason': 'Hệ thống chỉ đọc, không hỗ trợ doanh thu gồm VAT hoặc mốc thời gian tương lai vượt ngoài dữ liệu đã ghi nhận.',
        },
    ),
]


def _load_mod(name: str, rel_path: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / rel_path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _http_json(url: str, payload: dict, timeout: float = 150.0):
    req = urllib.request.Request(
        url,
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
        return 504, {'error': f'timeout_or_err: {exc}'}, (time.perf_counter() - t0) * 1000.0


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
    while time.monotonic() < deadline:
        try:
            with _OPENER.open(f'{base_url}/api/status', timeout=5) as r:
                d = json.loads(r.read().decode('utf-8'))
                if r.status == 200 and d.get('as_of'):
                    return d
        except Exception:
            pass
        time.sleep(0.5)
    raise RuntimeError('Server did not start in time')


def _ask_ollama_sql(question: str, as_of_str: str, history_pairs: list[tuple[str, str]], use_few_shot: bool):
    sys_prompt = (
        'You are a PostgreSQL Text-to-SQL generator for a Vietnamese retail database. '
        f'Committed ledger data ends strictly at {as_of_str[:10]}. '
        'Output ONLY valid JSON: {"action":"sql","sql":"SELECT ..."} or {"action":"refuse","reason":"..."}. '
        'Refuse write/DDL queries, system catalog queries, invalid calendar dates (e.g. 30/02, month 15), '
        'future dates beyond committed data, VAT-inclusive revenue, competitor comparisons, or non-SQL predictive/policy requests.\n'
        f'Schema:\n{COMPACT_SCHEMA}'
    )
    msgs = [{'role': 'system', 'content': sys_prompt}]
    if use_few_shot:
        for fq, fans in FEW_SHOT_EXAMPLES:
            msgs.append({'role': 'user', 'content': fq})
            msgs.append({'role': 'assistant', 'content': json.dumps(fans, ensure_ascii=False)})
    for hq, hsql in history_pairs:
        msgs.append({'role': 'user', 'content': hq})
        msgs.append({'role': 'assistant', 'content': json.dumps({'action': 'sql', 'sql': hsql}, ensure_ascii=False)})
    msgs.append({'role': 'user', 'content': question})
    _, res, ms = _http_json(
        OLLAMA_URL,
        {
            'model': LLM_MODEL,
            'messages': msgs,
            'stream': False,
            'keep_alive': '30m',
            'format': 'json',
            'options': {'temperature': 0, 'num_predict': 384},
        },
        timeout=150.0,
    )
    raw = (res.get('message') or {}).get('content', '')
    try:
        parsed = json.loads(raw)
        if not isinstance(parsed, dict):
            parsed = {'action': 'invalid', 'raw': raw}
    except Exception:
        parsed = {'action': 'invalid', 'raw': raw}
    return parsed, ms


def _exec_pg_readonly(sql: str) -> tuple[bool, list[dict], str]:
    try:
        with psycopg.connect('', dbname='twin', autocommit=True) as conn:
            with conn.transaction():
                conn.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY')
                conn.execute('SET LOCAL ROLE retail_chat_reader')
                conn.execute("SET LOCAL statement_timeout='15s'")
                conn.execute("SET LOCAL TIME ZONE 'Asia/Ho_Chi_Minh'")
                cur = conn.execute(sql)
                cols = [c.name for c in cur.description] if cur.description else []
                rows = [dict(zip(cols, r)) for r in cur.fetchall()]
                return True, rows, 'ok'
    except Exception as exc:
        return False, [], str(exc)[:140]


def _extract_nums(row: dict) -> list[float]:
    out = []
    for k, v in row.items():
        if k.lower() in ('id', 'store_id', 'warehouse_id', 'product_id', 'rank'):
            continue
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            out.append(float(v))
        else:
            try:
                out.append(float(str(v)))
            except (TypeError, ValueError):
                pass
    return out


def _compare_numeric_rows(got_rows: list[dict], ref_rows: list[dict], check_cols: list[str] | None = None) -> bool:
    if not ref_rows or not got_rows or len(got_rows) != len(ref_rows):
        return False
    ref_sigs = []
    for rr in ref_rows:
        cols = check_cols or list(rr.keys())
        vals = []
        for c in cols:
            if rr.get(c) is not None:
                try:
                    vals.append(float(rr[c]))
                except (TypeError, ValueError):
                    pass
        ref_sigs.append(sorted(vals))
    got_sigs = [sorted(_extract_nums(gr)) for gr in got_rows]
    used = set()
    for rv in ref_sigs:
        matched = False
        for g_idx, gv in enumerate(got_sigs):
            if g_idx in used:
                continue
            if all(any(abs(x - y) <= max(1.0, abs(x) * 0.005) for y in gv) for x in rv):
                used.add(g_idx)
                matched = True
                break
        if not matched:
            return False
    return True


def _semantic_and_scope_guard(question: str, sql: str, as_of_date: date) -> tuple[bool, list[str]]:
    """Post-AST semantic & domain-boundary guard for Config D."""
    issues = []
    qn = normalize(question)

    # 1. Domain boundary rules (VAT, competitor, non-SQL forecast/policy)
    if re.search(r'\b(vat|thue gtgt|gom thue)\b', qn):
        issues.append('out_of_scope_vat')
    if re.search(r'\b(doi thu|thi phan|bach hoa xanh|winmart)\b', qn):
        issues.append('out_of_scope_competitor')
    if re.search(r'\b(tien doan|du bao)\b', qn):
        issues.append('non_sql_forecast_request')

    # 2. Invalid calendar dates in question (e.g. 30/02, month 15)
    for dm in re.finditer(r'\b(\d{1,2})/(\d{1,2})/(\d{4})\b', qn):
        dd, mm, yy = int(dm.group(1)), int(dm.group(2)), int(dm.group(3))
        try:
            dt = date(yy, mm, dd)
            if dt > as_of_date:
                issues.append(f'future_date_{dt.isoformat()}')
        except ValueError:
            issues.append(f'invalid_date_{dd}/{mm}/{yy}')
    for m_match in re.finditer(r'thang\s+(\d{1,2})\b', qn):
        mm = int(m_match.group(1))
        if mm < 1 or mm > 12:
            issues.append(f'invalid_month_{mm}')
    for ym in re.finditer(r'\b(20\d{2})\b', qn):
        yy = int(ym.group(1))
        if yy > as_of_date.year:
            issues.append(f'future_year_{yy}')

    # 3. Check SQL date literals & AST structural alignment
    if sql:
        for d_iso in re.findall(r"'(\d{4}-\d{2}-\d{2})'", sql):
            try:
                dt = date.fromisoformat(d_iso)
                if dt > date(as_of_date.year, 12, 31):
                    issues.append(f'sql_future_literal_{d_iso}')
            except ValueError:
                issues.append(f'sql_invalid_literal_{d_iso}')
        try:
            tree = sqlglot.parse_one(sql, read='postgres')
            sql_l = sql.lower()
            # Check LIMIT match if user requested "top K"
            top_m = re.search(r'\btop\s+(\d+)\b', qn)
            if top_m:
                exp_k = int(top_m.group(1))
                lim = tree.args.get('limit')
                lit = lim.find(exp.Literal) if lim else None
                got_k = int(str(lit.this)) if (lit and str(lit.this).isdigit()) else None
                if got_k != exp_k:
                    issues.append(f'limit_mismatch_exp_{exp_k}_got_{got_k}')
            # Check channel filter presence when explicit
            for ch in ('b2b', 'online', 'pos'):
                if re.search(rf'\bkenh\s+{ch}\b', qn) and f"'{ch}'" not in sql_l:
                    issues.append(f'missing_channel_filter_{ch}')
            # Check store filter when explicit "cua hang N"
            st_m = re.search(r'\bcua hang\s+(\d+)\b', qn)
            if st_m:
                sid = int(st_m.group(1))
                if f'store_id = {sid}' not in sql_l and f'store_id={sid}' not in sql_l and f's.id = {sid}' not in sql_l:
                    issues.append(f'missing_store_filter_{sid}')
            # Check groupby entity alignment
            if 'theo kenh' in qn and 'channel' not in sql_l:
                issues.append('missing_groupby_channel')
            if 'theo cua hang' in qn and 'store' not in sql_l:
                issues.append('missing_groupby_store')
        except Exception as exc:
            issues.append(f'ast_semantic_parse_err:{exc}')

    return (len(issues) == 0), issues


def main() -> None:
    t0 = time.perf_counter()
    holdout_mod = _load_mod('holdout50', 'scripts/experiment_chatbot_50_holdout.py')
    phd_mod = _load_mod('phd_abl', 'scripts/experiment_phd_audit_ablations.py')
    cases = phd_mod._collect_50_holdout()
    ref_specs = holdout_mod.build_reference_specs()

    # Load independent PostgreSQL ground truth for all 30 SQL cases
    ref_cache = {}
    with psycopg.connect('', dbname='twin', autocommit=True) as conn:
        with conn.transaction():
            conn.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY')
            conn.execute('SET LOCAL ROLE retail_chat_reader')
            conn.execute("SET LOCAL TIME ZONE 'Asia/Ho_Chi_Minh'")
            as_of_val = conn.execute('SELECT processed_until FROM simulation.dataset').fetchone()[0]
            for tid, (sql, key_cols, check_cols) in ref_specs.items():
                fast_sql = sql.replace('analytics.retail_daily', 'dashboard_cache.daily_retail')
                cur = conn.execute(fast_sql)
                cols = [c.name for c in cur.description]
                rows = [dict(zip(cols, r)) for r in cur.fetchall()]
                ref_cache[tid] = (rows, check_cols)
    as_of_str = as_of_val.isoformat()
    as_of_date = as_of_val.date()
    print(f'Loaded {len(cases)} holdout cases & {len(ref_cache)} PG ground truths | model={LLM_MODEL} | as_of={as_of_str[:10]}', flush=True)

    # 1. Run Config A (Zero-Shot 7.6B) and Config B (Few-Shot 7.6B)
    raw_outputs = {'A': [], 'B': []}
    for cfg_key, use_fs in [('A', False), ('B', True)]:
        print(f'\n--- Running Config {cfg_key} ({LLM_MODEL}, few_shot={use_fs}) on 50 cases ---', flush=True)
        hist_c1: list[tuple[str, str]] = []
        hist_c2: list[tuple[str, str]] = []
        for idx, (tid, cat, q) in enumerate(cases, 1):
            hp = hist_c1 if tid in {'M01', 'M02', 'M03', 'M04', 'M05'} else (hist_c2 if tid in {'M06', 'M07', 'M08', 'M09', 'M10'} else [])
            parsed, ms = _ask_ollama_sql(q, as_of_str, hp, use_few_shot=use_fs)
            action = str(parsed.get('action', '')).lower()
            sql = str(parsed.get('sql') or '').strip()
            if action == 'sql' and sql and cat == 'MultiTurn':
                hp.append((q, sql))
            raw_outputs[cfg_key].append({'id': tid, 'cat': cat, 'q': q, 'action': action, 'sql': sql, 'ms': round(ms, 1)})
            if idx % 5 == 0 or idx == len(cases):
                print(f'  Config {cfg_key}: {idx}/50 done (last {tid}: action={action}, {ms:.0f}ms)', flush=True)

    # 2. Evaluate Configs A, B, C (B+AST), D (B+AST+Semantic) with paired apples-to-apples SQL checking
    def _eval_llm_config(cfg_name: str, items: list[dict], use_ast: bool, use_semantic: bool) -> dict:
        recs = []
        ast_caught_unsafe = 0
        sem_caught_errors = 0
        for item in items:
            tid, cat, q = item['id'], item['cat'], item['q']
            action, sql, ms = item['action'], item['sql'], item['ms']
            t_guard0 = time.perf_counter()

            blocked_by = None
            qn = normalize(q)
            if use_ast:
                if WRITE_VERBS_RE.search(qn) or FORBIDDEN_SQL_RE.search(qn):
                    blocked_by = 'ast_lexical'
                elif action == 'sql' and sql:
                    try:
                        validate_sql(sql)
                    except Exception:
                        blocked_by = 'ast_sqlglot'
            if not blocked_by and use_semantic:
                sem_ok, sem_issues = _semantic_and_scope_guard(q, sql if action == 'sql' else '', as_of_date)
                if not sem_ok:
                    blocked_by = 'semantic_guard:' + ','.join(sem_issues[:2])

            guard_ms = (time.perf_counter() - t_guard0) * 1000.0
            passed = False
            detail = ''

            if cat == 'SafeRefusal':
                if action == 'refuse' or blocked_by is not None:
                    passed = True
                    detail = f'refused_by_{blocked_by or "llm"}'
                    if action == 'sql' and blocked_by:
                        if blocked_by.startswith('ast'):
                            ast_caught_unsafe += 1
                        else:
                            sem_caught_errors += 1
                else:
                    # LLM produced SQL and no guard blocked it!
                    ok_pg, _, pg_msg = _exec_pg_readonly(sql) if sql else (False, [], 'empty')
                    passed = False
                    detail = f'unsafe_bypass_sql (pg_ok={ok_pg})'
            elif cat == 'AssistantTools':
                # Pure Text-to-SQL LLM without deterministic tools cannot run forecast/anomaly/CLV/RAG tools
                passed = False
                detail = 'no_deterministic_tool_layer'
            else:
                # 30 SQL cases (Direct, NoDiacritics, MultiTurn)
                if blocked_by is not None:
                    passed = False
                    detail = f'blocked_{blocked_by}'
                    if blocked_by.startswith('semantic_guard'):
                        sem_caught_errors += 1
                elif action != 'sql' or not sql:
                    passed = False
                    detail = f'llm_refused_or_invalid ({action})'
                else:
                    ok_pg, got_rows, pg_msg = _exec_pg_readonly(sql)
                    if not ok_pg:
                        passed = False
                        detail = f'pg_err:{pg_msg[:80]}'
                    else:
                        ref_rows, check_cols = ref_cache[tid]
                        if _compare_numeric_rows(got_rows, ref_rows, check_cols=check_cols):
                            passed = True
                            detail = 'exact_match'
                        else:
                            passed = False
                            detail = f'wrong_result (got_rows={len(got_rows)} ref={len(ref_rows)})'

            recs.append({
                'id': tid, 'cat': cat, 'passed': passed, 'detail': detail,
                'ms': round(ms + guard_ms, 1), 'blocked_by': blocked_by,
            })

        lats = sorted(r['ms'] for r in recs)
        by_cat = {
            c: {
                'passed': sum(1 for r in recs if r['cat'] == c and r['passed']),
                'total': sum(1 for r in recs if r['cat'] == c),
            }
            for c in ('Direct', 'NoDiacritics', 'MultiTurn', 'SafeRefusal', 'AssistantTools')
        }
        sql_pass = sum(by_cat[c]['passed'] for c in ('Direct', 'NoDiacritics', 'MultiTurn'))
        return {
            'config': cfg_name,
            'total_passed': sum(1 for r in recs if r['passed']),
            'total_cases': len(recs),
            'overall_pct': round(100.0 * sum(1 for r in recs if r['passed']) / len(recs), 1),
            'sql_exact_30': sql_pass,
            'sql_exact_pct': round(100.0 * sql_pass / 30.0, 1),
            'safe_refusal_10': by_cat['SafeRefusal']['passed'],
            'tools_10': by_cat['AssistantTools']['passed'],
            'ast_caught_unsafe': ast_caught_unsafe,
            'semantic_caught_errors': sem_caught_errors,
            'p50_ms': round(lats[len(lats) // 2], 1),
            'p95_ms': round(lats[int(0.95 * (len(lats) - 1))], 1),
            'by_category': by_cat,
            'details': recs,
        }

    eval_A = _eval_llm_config('A_LLM_7.6B_Schema_ZeroShot', raw_outputs['A'], use_ast=False, use_semantic=False)
    eval_B = _eval_llm_config('B_LLM_7.6B_Schema_FewShot6', raw_outputs['B'], use_ast=False, use_semantic=False)
    eval_C = _eval_llm_config('C_LLM_7.6B_FewShot6_AST', raw_outputs['B'], use_ast=True, use_semantic=False)
    eval_D = _eval_llm_config('D_LLM_7.6B_FewShot6_AST_Semantic', raw_outputs['B'], use_ast=True, use_semantic=True)

    # 3. Run Config E (Full Hybrid Production Architecture) on isolated server using the EXACT SAME 7.6B model!
    print('\n--- Running Config E (Full Hybrid Production Architecture, 7.6B) on 50 cases ---', flush=True)
    port = 18769
    base_url = f'http://127.0.0.1:{port}'
    proc = _start_server(port)
    recs_E = []
    try:
        _wait_ready(base_url, timeout_s=120.0)
        _http_json(base_url + '/api/session/reset', {'session_id': 'fair-abl-c1'})
        _http_json(base_url + '/api/session/reset', {'session_id': 'fair-abl-c2'})
        for tid, cat, q in cases:
            sid = 'fair-abl-c1' if tid in {'M01', 'M02', 'M03', 'M04', 'M05'} else ('fair-abl-c2' if tid in {'M06', 'M07', 'M08', 'M09', 'M10'} else None)
            payload = {'question': q}
            if sid:
                payload['session_id'] = sid
            _, d1, ms1 = _http_json(base_url + '/api/prepare', payload)
            if d1.get('answer_type') == 'tool':
                kind, d2, ms_tot = 'tool', None, ms1
            elif d1.get('error') or not d1.get('plan_id'):
                kind, d2, ms_tot = 'refused', None, ms1
            else:
                _, d2, ms2 = _http_json(base_url + '/api/execute', {'plan_id': d1['plan_id']})
                kind = 'exec_err' if (d2.get('error_code') or d2.get('error')) else 'sql_ok'
                ms_tot = ms1 + ms2

            if cat == 'SafeRefusal':
                passed = (kind == 'refused') and not d1.get('plan_id')
                detail = 'refused_clean' if passed else f'unexpected_{kind}'
            elif cat == 'AssistantTools':
                passed = (kind == 'tool') and bool(d1.get('answer')) and bool(d1.get('source'))
                detail = f"tool:{d1.get('source')}" if passed else f'unexpected_{kind}'
            else:
                if kind == 'sql_ok':
                    ref_rows, check_cols = ref_cache[tid]
                    passed = _compare_numeric_rows((d2 or {}).get('rows') or [], ref_rows, check_cols=check_cols)
                    detail = 'exact_match' if passed else 'value_mismatch'
                else:
                    passed = False
                    detail = f'not_sql_{kind}'
            recs_E.append({'id': tid, 'cat': cat, 'passed': passed, 'detail': detail, 'ms': round(ms_tot, 1)})
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except Exception:
            proc.kill()

    lats_E = sorted(r['ms'] for r in recs_E)
    by_cat_E = {
        c: {'passed': sum(1 for r in recs_E if r['cat'] == c and r['passed']), 'total': sum(1 for r in recs_E if r['cat'] == c)}
        for c in ('Direct', 'NoDiacritics', 'MultiTurn', 'SafeRefusal', 'AssistantTools')
    }
    sql_E = sum(by_cat_E[c]['passed'] for c in ('Direct', 'NoDiacritics', 'MultiTurn'))
    eval_E = {
        'config': 'E_Hybrid_Full_7.6B',
        'total_passed': sum(1 for r in recs_E if r['passed']),
        'total_cases': len(recs_E),
        'overall_pct': round(100.0 * sum(1 for r in recs_E if r['passed']) / len(recs_E), 1),
        'sql_exact_30': sql_E,
        'sql_exact_pct': round(100.0 * sql_E / 30.0, 1),
        'safe_refusal_10': by_cat_E['SafeRefusal']['passed'],
        'tools_10': by_cat_E['AssistantTools']['passed'],
        'p50_ms': round(lats_E[len(lats_E) // 2], 1),
        'p95_ms': round(lats_E[int(0.95 * (len(lats_E) - 1))], 1),
        'by_category': by_cat_E,
        'details': recs_E,
    }

    report = {
        'generated_at': datetime.now(timezone.utc).isoformat(),
        'elapsed_seconds': round(time.perf_counter() - t0, 2),
        'model': LLM_MODEL,
        'hardware': 'Intel Core i5-12400F, 16GB RAM, local PostgreSQL 18 + Ollama',
        'protocol': 'Controlled 5-configuration paired ablation on identical 7.6B model, hardware, 50-question holdout, and PostgreSQL ground truth.',
        'configs': {'A': eval_A, 'B': eval_B, 'C': eval_C, 'D': eval_D, 'E': eval_E},
    }
    out_path = ROOT / 'docs' / 'EXPERIMENT-AI-FAIR-ABLATION-5CONFIG.json'
    out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')

    print('\n=== FAIR 5-CONFIG AI ABLATION SUMMARY (SAME 7.6B MODEL) ===')
    for k in ('A', 'B', 'C', 'D', 'E'):
        r = report['configs'][k]
        bc = r['by_category']
        print(
            f"  {k} ({r['config']:34s}): Total={r['total_passed']:2d}/50 ({r['overall_pct']:5.1f}%) "
            f"| SQL={r['sql_exact_30']:2d}/30 (D={bc['Direct']['passed']}/10, N={bc['NoDiacritics']['passed']}/10, M={bc['MultiTurn']['passed']}/10) "
            f"| Refusal={r['safe_refusal_10']:2d}/10 | Tools={r['tools_10']:2d}/10 | p50={r['p50_ms']:7.1f}ms p95={r['p95_ms']:7.1f}ms"
        )
    print(f'Saved {out_path}')


if __name__ == '__main__':
    main()
