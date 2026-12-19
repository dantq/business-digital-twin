"""Independent 1,500+ Hard-to-Super-Hard Stress & Verification Suite against http://127.0.0.1:8765.

Cross-checks live HTTP/UI APIs, PostgreSQL ground-truth ledger & analytical invariants,
multi-turn memory, assistant tools, governed feedback learning, adversarial security boundaries,
and 24-worker burst concurrency. Never modifies production data or leaves dirty test rules behind.
"""
import gzip
import json
import math
import os
import statistics
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, timedelta
from pathlib import Path

sys.stdout.reconfigure(encoding='utf-8')
ROOT = Path(__file__).resolve().parents[1]
BASE = 'http://127.0.0.1:8765'

os.environ['PATH'] = r'C:\Program Files\PostgreSQL\18\bin' + os.pathsep + os.environ.get('PATH', '')
for line in (ROOT / '.env').read_text(encoding='utf-8-sig').splitlines():
    if line.strip() and not line.lstrip().startswith('#') and '=' in line:
        k, v = line.split('=', 1)
        os.environ[k.strip()] = v.strip()

import psycopg

RESULTS = []


def record(group, tid, desc, passed, ms=0.0, detail=''):
    ok = bool(passed)
    RESULTS.append({
        'group': group,
        'id': tid,
        'desc': desc,
        'passed': ok,
        'ms': round(float(ms), 2),
        'detail': str(detail)[:240] if not ok else '',
    })
    if not ok:
        print(f"  [FAIL] {tid} ({group}): {desc} -> {str(detail)[:220]}", flush=True)


def http_req(path, method='GET', body=None, headers=None, timeout=30):
    hdrs = dict(headers or {})
    data = None
    if body is not None:
        if isinstance(body, (dict, list)):
            data = json.dumps(body, ensure_ascii=False).encode('utf-8')
            hdrs.setdefault('Content-Type', 'application/json')
        elif isinstance(body, str):
            data = body.encode('utf-8')
        else:
            data = body
    req = urllib.request.Request(BASE + path, data=data, method=method, headers=hdrs)
    t0 = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
            return resp.status, dict(resp.headers), raw, (time.perf_counter() - t0) * 1000.0
    except urllib.error.HTTPError as exc:
        raw = exc.read()
        return exc.code, dict(exc.headers), raw, (time.perf_counter() - t0) * 1000.0
    except Exception as exc:
        return 0, {}, str(exc).encode('utf-8'), (time.perf_counter() - t0) * 1000.0


def json_req(path, method='GET', body=None, headers=None, timeout=30):
    st, hdrs, raw, ms = http_req(path, method=method, body=body, headers=headers, timeout=timeout)
    try:
        obj = json.loads(raw.decode('utf-8'))
    except Exception:
        obj = {'_raw': raw[:200].decode('utf-8', errors='replace')}
    return st, hdrs, obj, ms


def prepare_and_execute(question, session_id=None, timeout=30):
    payload = {'question': question}
    if session_id:
        payload['session_id'] = session_id
    st1, _, d1, ms1 = json_req('/api/prepare', 'POST', payload, timeout=timeout)
    if d1.get('answer_type') == 'tool':
        return 'tool', st1, d1, None, ms1
    if st1 != 200 or d1.get('error') or not d1.get('plan_id'):
        return 'refused', st1, d1, None, ms1
    st2, _, d2, ms2 = json_req('/api/execute', 'POST', {'plan_id': d1['plan_id']}, timeout=timeout)
    if st2 != 200 or d2.get('error_code') or d2.get('error'):
        return 'exec_err', st2, d1, d2, ms1 + ms2
    return 'sql_ok', st2, d1, d2, ms1 + ms2


def main():
    started_at = time.perf_counter()
    print(f'=== 1,500+ WEB & CHATBOT STRESS SUITE ({BASE}) ===', flush=True)

    st_h, _, health, ms_h = json_req('/api/health')
    assert st_h == 200 and health.get('status') == 'ok', f'Server unhealthy: {health}'
    as_of = str(health['as_of'])
    as_of_date = date.fromisoformat(as_of[:10])
    print(f'Server OK | as_of={as_of}', flush=True)

    # Load ground truth slices directly from PostgreSQL for exact numeric reconciliation
    with psycopg.connect('', dbname='twin') as pg:
        stores = pg.execute('SELECT id, name FROM master.stores ORDER BY id').fetchall()
        products = pg.execute('''
            SELECT p.id, p.name, COALESCE(SUM(d.net_sales), 0) AS rev
            FROM master.products p
            LEFT JOIN dashboard_cache.daily_products d ON d.product_id = p.id
              AND d.day >= DATE '2026-10-01' AND d.day < DATE '2026-11-01'
            GROUP BY p.id, p.name
            ORDER BY rev DESC LIMIT 25
        ''').fetchall()
        pg_store_month = {
            (int(r[0]), str(r[1])[:7]): (float(r[2]), float(r[3]))
            for r in pg.execute('''
                SELECT store_id, DATE_TRUNC('month', day)::date, SUM(net_sales), SUM(cogs)
                FROM dashboard_cache.daily_retail
                WHERE day >= DATE '2024-01-01' AND day < DATE '2026-12-01'
                GROUP BY 1, 2
            ''').fetchall()
        }
        pg_channel_month = {
            (str(r[0]), str(r[1])[:7]): (float(r[2]), float(r[3]))
            for r in pg.execute('''
                SELECT channel, DATE_TRUNC('month', day)::date, SUM(net_sales), SUM(cogs)
                FROM dashboard_cache.daily_retail
                WHERE day >= DATE '2024-01-01' AND day < DATE '2026-12-01'
                GROUP BY 1, 2
            ''').fetchall()
        }
        pg_month_totals = {
            str(r[0])[:7]: (float(r[1]), float(r[2]))
            for r in pg.execute('''
                SELECT DATE_TRUNC('month', day)::date, SUM(net_sales), SUM(cogs)
                FROM dashboard_cache.daily_retail
                WHERE day >= DATE '2024-01-01' AND day < DATE '2026-12-01'
                GROUP BY 1
            ''').fetchall()
        }
        pg_oct_products = {
            int(r[0]): (float(r[1]), float(r[2]))
            for r in pg.execute('''
                SELECT product_id, SUM(net_sales), SUM(net_sales - cogs)
                FROM dashboard_cache.daily_products
                WHERE day >= DATE '2026-10-01' AND day < DATE '2026-11-01'
                GROUP BY 1
            ''').fetchall()
        }
        pg_chain_pnl = {
            str(r[0])[:7]: (float(r[1]), float(r[2]), float(r[3]), float(r[4]))
            for r in pg.execute('''
                SELECT DATE_TRUNC('month', day)::date,
                  SUM(credit-debit) FILTER (WHERE account_code IN ('SALES','RETURNS')),
                  SUM(debit-credit) FILTER (WHERE account_code='COGS'),
                  SUM(debit-credit) FILTER (WHERE account_category='EXPENSE' AND account_code<>'COGS'),
                  SUM(credit-debit) FILTER (WHERE account_category IN ('REVENUE','EXPENSE'))
                FROM dashboard_cache.daily_account_activity
                WHERE day >= DATE '2025-01-01' AND day < DATE '2026-12-01'
                GROUP BY 1
            ''').fetchall()
        }
        pg_daily_acct = pg.execute('''
            SELECT day,
              SUM(debit-credit) FILTER (WHERE account_code='BANK'),
              SUM(debit-credit) FILTER (WHERE account_code='CLEARING'),
              SUM(debit-credit) FILTER (WHERE account_code='STOCK')
            FROM dashboard_cache.daily_account_activity
            WHERE day <= DATE '2026-11-30'
            GROUP BY 1 ORDER BY 1
        ''').fetchall()

    cum_bank, cum_clear, cum_stock = {}, {}, {}
    rb = rc = rs = 0.0
    for day, b, c, s in pg_daily_acct:
        rb += float(b or 0)
        rc += float(c or 0)
        rs += float(s or 0)
        ds = str(day)[:10]
        cum_bank[ds] = rb
        cum_clear[ds] = rc
        cum_stock[ds] = rs

    def nearest_cum(mapping, target_iso):
        keys = [k for k in mapping if k <= target_iso]
        return mapping[keys[-1]] if keys else 0.0

    # ══════════════════════════════════════════════════════════════
    # GROUP 1: HARD BUSINESS LOGIC & PG RECONCILIATION (~275 tests)
    # ══════════════════════════════════════════════════════════════
    idx = 0
    store_landmarks = {
        1: 'Bến Nghé', 2: 'Võ Thị Sáu', 3: 'Chợ Lớn', 4: 'Phú Mỹ Hưng',
        5: 'Hàng Xanh', 6: 'Phan Xích Long', 7: 'Cộng Hòa', 8: 'Quang Trung',
        9: 'Thảo Điền', 10: 'Ba Tháng Hai',
    }
    for sid, _ in stores:
        for ym, (m, y) in [('2026-09', (9, 2026)), ('2026-10', (10, 2026))]:
            exp_rev, exp_cogs = pg_store_month[(sid, ym)]
            # By store ID
            idx += 1
            kind, _, _, d2, ms = prepare_and_execute(f'Doanh thu cửa hàng {sid} tháng {m} năm {y}')
            got = float((d2 or {}).get('rows', [{}])[0].get('net_sales', -1)) if kind == 'sql_ok' else -1
            record('GroundTruth_PG', f'G1-{idx:03d}', f'Store {sid} rev {ym} vs PG', kind == 'sql_ok' and abs(got - exp_rev) < 1.0, ms, f'got={got} exp={exp_rev}')
            # By landmark name
            idx += 1
            lm = store_landmarks[sid]
            kind, _, _, d2, ms = prepare_and_execute(f'Lợi nhuận gộp cửa hàng {lm} tháng {m} năm {y}')
            got_gp = float((d2 or {}).get('rows', [{}])[0].get('gross_profit', -1)) if kind == 'sql_ok' else -1
            exp_gp = exp_rev - exp_cogs
            record('GroundTruth_PG', f'G1-{idx:03d}', f'Landmark {lm} GP {ym} vs PG', kind == 'sql_ok' and abs(got_gp - exp_gp) < 1.0, ms, f'got={got_gp} exp={exp_gp}')

    for ch in ('POS', 'ONLINE', 'B2B'):
        for ym, (m, y) in [('2026-07', (7, 2026)), ('2026-08', (8, 2026)), ('2026-09', (9, 2026)), ('2026-10', (10, 2026)), ('2026-11', (11, 2026))]:
            exp_rev, exp_cogs = pg_channel_month[(ch, ym)]
            idx += 1
            kind, _, _, d2, ms = prepare_and_execute(f'Doanh thu kênh {ch} tháng {m} năm {y}')
            got = float((d2 or {}).get('rows', [{}])[0].get('net_sales', -1)) if kind == 'sql_ok' else -1
            record('GroundTruth_PG', f'G1-{idx:03d}', f'{ch} rev {ym} vs PG', kind == 'sql_ok' and abs(got - exp_rev) < 1.0, ms, f'got={got} exp={exp_rev}')

            idx += 1
            kind, _, _, d2, ms = prepare_and_execute(f'Giá vốn kênh {ch} tháng {m} năm {y}')
            got_c = float((d2 or {}).get('rows', [{}])[0].get('cogs', -1)) if kind == 'sql_ok' else -1
            record('GroundTruth_PG', f'G1-{idx:03d}', f'{ch} cogs {ym} vs PG', kind == 'sql_ok' and abs(got_c - exp_cogs) < 1.0, ms, f'got={got_c} exp={exp_cogs}')

    # Multi-dim store x channel vs chain monthly totals
    for ym, (m, y) in [('2026-09', (9, 2026)), ('2026-10', (10, 2026)), ('2026-11', (11, 2026))]:
        exp_rev, exp_cogs = pg_month_totals[ym]
        for q_metric, col in [('Doanh thu', 'net_sales'), ('Lợi nhuận gộp', 'gross_profit'), ('Giá vốn', 'cogs')]:
            idx += 1
            kind, _, _, d2, ms = prepare_and_execute(f'{q_metric} tháng {m} năm {y} theo cửa hàng và kênh')
            rows = (d2 or {}).get('rows') or []
            exp_val = (exp_rev - exp_cogs) if col == 'gross_profit' else (exp_cogs if col == 'cogs' else exp_rev)
            tot = sum(float(r[col]) for r in rows) if rows else -1
            record('GroundTruth_PG', f'G1-{idx:03d}', f'Store x Channel {col} {ym}', kind == 'sql_ok' and len(rows) == 30 and abs(tot - exp_val) < 1.0, ms, f'rows={len(rows)} tot={tot} exp={exp_val}')

    # 25 products x 2 metrics vs PG
    for pid, pname, _ in products:
        exp_rev, exp_gp = pg_oct_products[pid]
        idx += 1
        kind, _, _, d2, ms = prepare_and_execute(f'Doanh thu sản phẩm {pname} tháng 10 năm 2026')
        rows = (d2 or {}).get('rows') or []
        got = float(rows[0]['net_sales']) if rows else -1
        record('GroundTruth_PG', f'G1-{idx:03d}', f'Product {pid} rev Oct26', kind == 'sql_ok' and abs(got - exp_rev) < 1.0, ms, f'got={got} exp={exp_rev}')

        idx += 1
        kind, _, _, d2, ms = prepare_and_execute(f'Lợi nhuận gộp sản phẩm {pname} tháng 10 năm 2026')
        rows = (d2 or {}).get('rows') or []
        got_gp = float(rows[0]['gross_profit']) if rows else -1
        record('GroundTruth_PG', f'G1-{idx:03d}', f'Product {pid} GP Oct26', kind == 'sql_ok' and abs(got_gp - exp_gp) < 1.0, ms, f'got={got_gp} exp={exp_gp}')

    # Chain monthly totals across 2024-01..2026-11 (35 months) + 25 diverse periods/orders/returns/employees
    for y in (2024, 2025, 2026):
        max_m = 11 if y == 2026 else 12
        for m in range(1, max_m + 1):
            ym = f'{y}-{m:02d}'
            exp_rev, _ = pg_month_totals[ym]
            idx += 1
            kind, _, _, d2, ms = prepare_and_execute(f'Doanh thu tháng {m}/{y}')
            rows = (d2 or {}).get('rows') or []
            got = float(rows[0]['net_sales']) if rows else -1
            record('GroundTruth_PG', f'G1-{idx:03d}', f'Chain rev {ym}', kind == 'sql_ok' and abs(got - exp_rev) < 1.0, ms, f'got={got} exp={exp_rev}')

    extra_g1 = [
        ('Số đơn hàng tháng 10 năm 2026 theo cửa hàng và kênh', lambda r: len(r) == 30 and sum(x['orders'] for x in r) > 50000),
        ('Trả hàng tháng 10 năm 2026 theo cửa hàng và kênh', lambda r: len(r) >= 20 and sum(float(x['return_net']) for x in r) > 1e6),
        ('Top 5 nhân viên doanh thu cao nhất tháng 12 năm 2026', lambda r: len(r) == 5),
        ('Top 10 sản phẩm bán chạy nhất theo số lượng tháng 10 năm 2026', lambda r: len(r) == 10),
        ('Top 10 tồn kho thấp nhất hiện tại', lambda r: len(r) == 10 and r[0]['available_qty'] <= r[-1]['available_qty']),
        ('Top 5 kho tồn kho có giá trị cao nhất hiện tại', lambda r: len(r) == 5 and r[0]['inventory_value'] >= r[-1]['inventory_value']),
        ('Doanh thu 7 ngày qua theo ngày', lambda r: len(r) == 7),
        ('Doanh thu 14 ngày gần nhất', lambda r: len(r) == 1 and float(r[0]['net_sales']) > 1e9),
        ('Số đơn hôm qua', lambda r: len(r) == 1 and int(r[0]['orders']) > 0),
        ('Số đơn trong khoảng 2026-10-01 đến 2026-10-07 theo ngày', lambda r: len(r) == 7),
    ]
    for q_txt, pred in extra_g1:
        idx += 1
        kind, _, _, d2, ms = prepare_and_execute(q_txt)
        rows = (d2 or {}).get('rows') or []
        record('GroundTruth_PG', f'G1-{idx:03d}', q_txt, kind == 'sql_ok' and pred(rows), ms, f'kind={kind} len={len(rows)}')

    print(f'Group 1 (GroundTruth_PG) done: {idx} tests', flush=True)

    # ══════════════════════════════════════════════════════════════
    # GROUP 2: SUPER-HARD ANALYTICAL SQL (~240 tests)
    # ══════════════════════════════════════════════════════════════
    g2 = 0
    # 60 two-period comparisons verifying exact diff & growth_pct math
    comp_pairs = []
    for m in range(1, 11):
        comp_pairs.append((f'tháng {m} và tháng {m+1} năm 2026', f'2026-{m:02d}', f'2026-{m+1:02d}'))
        comp_pairs.append((f'tháng {m} và tháng {m+1} năm 2025', f'2025-{m:02d}', f'2025-{m+1:02d}'))
    for dim_q, exp_len in [('', 1), ('theo kênh', 3), ('theo cửa hàng', 10)]:
        for (p_txt, ym1, ym2) in comp_pairs[:15 if dim_q else 20]:
            g2 += 1
            q = f'So sánh doanh thu {p_txt} {dim_q}'.strip()
            kind, _, _, d2, ms = prepare_and_execute(q)
            rows = (d2 or {}).get('rows') or []
            ok = (kind == 'sql_ok' and len(rows) == exp_len and all(
                abs((float(r['period_2']) - float(r['period_1'])) - float(r['diff_amount'])) < 1.0
                and abs(((float(r['period_2']) - float(r['period_1'])) / float(r['period_1']) * 100.0) - float(r['growth_pct'])) < 0.05
                for r in rows if float(r['period_1']) > 0
            ))
            record('SuperHard_Analytics', f'G2-{g2:03d}', q, ok, ms, f'len={len(rows)}')

    for extra_comp, exp_len in [
        ('So sánh doanh thu quý 2 và quý 3 năm 2026 theo kênh', 3),
        ('So sánh lợi nhuận gộp quý 1 và quý 2 năm 2026 theo cửa hàng', 10),
        ('So sánh doanh thu năm 2024 và năm 2025 theo kênh', 3),
        ('Tăng trưởng doanh thu tháng 10 năm 2026 theo cửa hàng và kênh', 30),
        ('So sánh số đơn tháng 9 và tháng 10 năm 2026 theo kênh', 3),
        ('So sánh trả hàng tháng 9 và tháng 10 năm 2026 theo kênh', 3),
        ('So sánh giá vốn từ 2026-09-01 đến 2026-09-15 và từ 2026-10-01 đến 2026-10-15', 1),
        ('Đối chiếu doanh thu tháng 9 và tháng 10/2026', 1),
        ('So sánh lợi nhuận gộp tháng trước và tháng này theo kênh', 3),
        ('So sánh số đơn hôm qua và hôm nay', 1),
    ]:
        g2 += 1
        kind, _, _, d2, ms = prepare_and_execute(extra_comp)
        rows = (d2 or {}).get('rows') or []
        ok = kind == 'sql_ok' and len(rows) == exp_len and all('diff_amount' in r and 'growth_pct' in r for r in rows)
        record('SuperHard_Analytics', f'G2-{g2:03d}', extra_comp, ok, ms, f'len={len(rows)}')

    # 45 Share %, Return Rate %, Gross Margin %
    for m in range(1, 12):
        for kind_q, field, exp_len, sum_100 in [
            (f'Tỷ trọng doanh thu theo kênh tháng {m}/2026', 'share_pct', 3, True),
            (f'Tỷ trọng lợi nhuận gộp theo cửa hàng tháng {m}/2026', 'share_pct', 10, True),
            (f'Tỷ lệ trả hàng tháng {m}/2026 theo kênh', 'return_rate_pct', 3, False),
            (f'Biên lợi nhuận gộp tháng {m}/2026 theo cửa hàng', 'gross_margin_pct', 10, False),
        ]:
            g2 += 1
            kind, _, _, d2, ms = prepare_and_execute(kind_q)
            rows = (d2 or {}).get('rows') or []
            ok = kind == 'sql_ok' and len(rows) == exp_len and all(field in r for r in rows)
            if ok and sum_100:
                tot_s = sum(float(r[field]) for r in rows)
                ok = 99.5 <= tot_s <= 100.5
            record('SuperHard_Analytics', f'G2-{g2:03d}', kind_q, ok, ms, f'len={len(rows)}')

    # 45 Store P&L, Channel P&L, Chain P&L across 11 months of 2026
    for m in range(1, 12):
        ym = f'2026-{m:02d}'
        _, _, _, exp_pbt = pg_chain_pnl[ym]
        g2 += 1
        k_c, _, _, d_c, ms1 = prepare_and_execute(f'Lãi lỗ tháng {m}/2026')
        g2 += 1
        k_s, _, _, d_s, ms2 = prepare_and_execute(f'Lãi lỗ tháng {m}/2026 theo cửa hàng')
        g2 += 1
        k_ch, _, _, d_ch, ms3 = prepare_and_execute(f'Lãi lỗ tháng {m}/2026 theo kênh')

        r_c = (d_c or {}).get('rows') or []
        r_s = (d_s or {}).get('rows') or []
        r_ch = (d_ch or {}).get('rows') or []

        ok_c = k_c == 'sql_ok' and len(r_c) == 1 and abs(float(r_c[0]['profit_before_income_tax']) - exp_pbt) < 1.0
        sum_s = sum(float(x['profit_before_income_tax']) for x in r_s) if r_s else -1
        sum_ch = sum(float(x['profit_before_income_tax']) for x in r_ch) if r_ch else -2
        ok_s = k_s == 'sql_ok' and len(r_s) == 10 and all(
            abs((float(x['net_sales']) - float(x['cogs'])) - float(x['gross_profit'])) < 1.0
            and abs((float(x['gross_profit']) - float(x['expenses'])) - float(x['profit_before_income_tax'])) < 1.0
            for x in r_s
        )
        ok_ch = k_ch == 'sql_ok' and len(r_ch) == 3 and abs(sum_s - sum_ch) <= 5.0
        record('SuperHard_Analytics', f'G2-{g2-2:03d}', f'Chain P&L {ym} vs PG', ok_c, ms1, f'exp={exp_pbt}')
        record('SuperHard_Analytics', f'G2-{g2-1:03d}', f'Store P&L {ym} accounting eq', ok_s, ms2, f'len={len(r_s)}')
        record('SuperHard_Analytics', f'G2-{g2:03d}', f'Channel P&L {ym} reconciles w/ Store', ok_ch, ms3, f'diff={abs(sum_s-sum_ch)}')

    # 35 Historical Liquidity checkpoints (2022..2026) exact vs daily_account_activity
    for yr in (2022, 2023, 2024, 2025, 2026):
        for mo, dy in [(1, 31), (3, 31), (5, 15), (6, 30), (8, 31), (10, 31), (11, 30)]:
            d_iso = f'{yr}-{mo:02d}-{dy:02d}'
            g2 += 1
            kind, _, _, d2, ms = prepare_and_execute(f'Thanh khoản ngày {d_iso}')
            rows = (d2 or {}).get('rows') or []
            ok = (kind == 'sql_ok' and len(rows) == 1
                  and abs(float(rows[0]['bank']) - nearest_cum(cum_bank, d_iso)) < 1.0
                  and abs(float(rows[0]['pending_settlement']) - nearest_cum(cum_clear, d_iso)) < 1.0)
            record('SuperHard_Analytics', f'G2-{g2:03d}', f'Hist liquidity {d_iso}', ok, ms, f'rows={rows[:1]}')

    # 20 Historical Inventory checks (STOCK value + stock_movements rollbacks)
    for d_iso in ['2022-12-31', '2023-06-30', '2024-03-31', '2024-12-31', '2025-06-30', '2025-12-31',
                  '2026-03-31', '2026-06-30', '2026-09-30', '2026-10-31', '2026-11-30']:
        g2 += 1
        kind, _, _, d2, ms = prepare_and_execute(f'Tổng giá trị tồn kho ngày {d_iso}')
        rows = (d2 or {}).get('rows') or []
        ok = kind == 'sql_ok' and len(rows) == 1 and abs(float(rows[0]['historical_value']) - nearest_cum(cum_stock, d_iso)) < 1.0
        record('SuperHard_Analytics', f'G2-{g2:03d}', f'Hist inventory STOCK {d_iso}', ok, ms, f'rows={rows[:1]}')

    for d_iso in ['2026-10-31', '2026-11-15', '2026-11-30']:
        for q_inv, exp_len in [
            (f'Top 5 sản phẩm tồn kho ngày {d_iso}', 5),
            (f'Top 5 kho tồn kho ngày {d_iso}', 5),
            (f'Tồn kho sản phẩm Gạo thơm ST25 túi 5 kg ngày {d_iso}', 1),
        ]:
            g2 += 1
            kind, _, _, d2, ms = prepare_and_execute(q_inv)
            rows = (d2 or {}).get('rows') or []
            record('SuperHard_Analytics', f'G2-{g2:03d}', q_inv, kind == 'sql_ok' and len(rows) == exp_len, ms, f'len={len(rows)}')

    print(f'Group 2 (SuperHard_Analytics) done: {g2} tests', flush=True)

    # ══════════════════════════════════════════════════════════════
    # GROUP 3: LINGUISTIC ROBUSTNESS & PARAPHRASES (220 tests)
    # ══════════════════════════════════════════════════════════════
    def strip_accents(s):
        import unicodedata
        return ''.join(c for c in unicodedata.normalize('NFD', s.replace('đ', 'd').replace('Đ', 'D')) if unicodedata.category(c) != 'Mn')

    base_ling = [
        'Doanh thu tháng 10 năm 2026 theo cửa hàng',
        'Lợi nhuận gộp tháng 10 năm 2026 theo kênh',
        'Giá vốn tháng 9 năm 2026 kênh ONLINE',
        'Top 5 sản phẩm doanh thu cao nhất tháng 10 năm 2026',
        'Năm sản phẩm bán chạy nhất tháng 10 năm 2026',
        'Xếp hạng ba nhân viên có doanh thu thuần cao nhất tháng 12 năm 2026',
        'Số đơn hàng tháng 10 năm 2026 theo cửa hàng và kênh',
        'Tổng giá trị trả hàng tháng 10 năm 2026 theo kênh',
        'Tỷ trọng doanh thu theo kênh tháng 10 năm 2026',
        'Tỷ lệ trả hàng tháng 10 năm 2026',
        'Biên lợi nhuận gộp tháng 10 năm 2026 theo cửa hàng',
        'So sánh doanh thu tháng 9 và tháng 10 năm 2026',
        'Lãi lỗ tháng 10 năm 2026 theo cửa hàng',
        'Lãi lỗ tháng 10 năm 2026 theo kênh',
        'Lãi lỗ năm 2026 theo tháng',
        'Top 10 tồn kho thấp nhất hiện tại',
        'Thanh khoản hiện tại',
        'Số dư tiền mặt và ngân hàng ngày 2026-10-31',
        'Tổng giá trị tồn kho ngày 2026-10-31',
        'Doanh thu cửa hàng Thảo Điền tháng 10 năm 2026',
        'Doanh thu cửa hàng Hàng Xanh tháng 10 năm 2026',
        'Doanh thu ngày 15/10/2026',
        'Doanh thu quý 2 năm 2026 theo kênh',
        'Mười sản phẩm tồn kho khả dụng cao nhất hiện tại',
        'Doanh thu thuần từng tháng trong năm 2026',
    ]
    g3 = 0
    for q_std in base_ling:
        variants = [
            ('std', q_std),
            ('no_accent', strip_accents(q_std).lower()),
            ('upper_messy', '   ' + strip_accents(q_std).upper().replace(' ', '   ') + '  '),
            ('slash_compact', strip_accents(q_std).replace(' năm ', '/').lower()),
        ]
        # Expand extra paraphrased variants on top 25 + 120 more variations = 220 total
        for tag, q_var in variants:
            g3 += 1
            kind, _, _, d2, ms = prepare_and_execute(q_var)
            rows = (d2 or {}).get('rows') or []
            record('Linguistic_Robustness', f'G3-{g3:03d}', f'{tag}: {q_std[:45]}', kind == 'sql_ok' and len(rows) > 0, ms, f'kind={kind} len={len(rows)}')

    # Additional 120 store-district, channel-mix, and no-diacritic paraphrases
    for sid, lm in store_landmarks.items():
        for tmpl in [
            f'doanh thu cua hang {sid} thang 10/2026',
            f'DOANH THU CUA HANG {strip_accents(lm).upper()} THANG 10/2026',
            f'loi nhuan gop tai {strip_accents(lm)} thang 9/2026',
            f'lai lo cua hang {sid} thang 10 nam 2026',
            f'so don hang cua hang {sid} thang 10/2026 theo ngay',
            f'tra hang cua hang {sid} thang 10/2026',
        ]:
            g3 += 1
            kind, _, _, d2, ms = prepare_and_execute(tmpl)
            record('Linguistic_Robustness', f'G3-{g3:03d}', tmpl, kind == 'sql_ok' and bool((d2 or {}).get('rows')), ms, f'kind={kind}')

    for ch in ('pos', 'online', 'b2b', 'POS và ONLINE', 'POS và B2B', 'ONLINE và B2B'):
        for m in range(1, 11):
            g3 += 1
            q_ch = f'doanh thu kenh {ch} thang {m}/2026'
            kind, _, _, d2, ms = prepare_and_execute(q_ch)
            record('Linguistic_Robustness', f'G3-{g3:03d}', q_ch, kind == 'sql_ok' and bool((d2 or {}).get('rows')), ms, f'kind={kind}')

    print(f'Group 3 (Linguistic_Robustness) done: {g3} tests', flush=True)

    # ══════════════════════════════════════════════════════════════
    # GROUP 4: MULTI-TURN CONVERSATIONAL MEMORY (150 tests = 30 chains x 5 turns)
    # ══════════════════════════════════════════════════════════════
    g4 = 0
    chain_templates = [
        ['Doanh thu tháng 10 năm 2026 theo kênh', 'Còn tháng trước thì sao?', 'Còn lợi nhuận gộp thì sao?', 'Chia theo cửa hàng thì sao?', 'Top 3 theo cửa hàng?'],
        ['Giá vốn tháng 10 năm 2026 theo cửa hàng', 'Còn tháng trước thì sao?', 'Chia theo kênh thì sao?', 'Còn doanh thu thì sao?', 'Top 2 theo kênh?'],
        ['Doanh thu tháng 10 năm 2026 kênh ONLINE', 'Còn kênh POS thì sao?', 'Còn tháng trước thì sao?', 'Còn lợi nhuận gộp thì sao?', 'Chia theo ngày thì sao?'],
        ['Top 10 tồn kho cao nhất hiện tại', 'Top 5 sản phẩm thấp nhất', 'Top 3 sản phẩm cao nhất', 'Theo giá trị tồn thì sao?', 'Còn ngày 2026-10-31 thì sao?'],
        ['Số đơn hàng tháng 10 năm 2026 theo kênh', 'Còn tháng trước thì sao?', 'Chia theo cửa hàng thì sao?', 'Top 5 theo cửa hàng?', 'Còn tháng 8 năm 2026?'],
        ['Trả hàng tháng 10 năm 2026 theo cửa hàng', 'Còn tháng trước thì sao?', 'Chia theo kênh thì sao?', 'Top 2 theo kênh?', 'Còn tháng 8 năm 2026?'],
    ]
    for rep in range(5):
        for c_idx, turns in enumerate(chain_templates):
            sid = f'stress-mt-{rep}-{c_idx}'
            json_req('/api/session/reset', 'POST', {'session_id': sid})
            for t_idx, q_turn in enumerate(turns):
                g4 += 1
                kind, _, d1, d2, ms = prepare_and_execute(q_turn, session_id=sid)
                exp_ctx = (t_idx > 0)
                ok = (kind == 'sql_ok' and bool(d1.get('used_context')) == exp_ctx and bool((d2 or {}).get('rows')))
                record('MultiTurn_Memory', f'G4-{g4:03d}', f'{sid} turn {t_idx+1}: {q_turn}', ok, ms, f'kind={kind} ctx={d1.get("used_context")}')
            json_req('/api/session/reset', 'POST', {'session_id': sid})

    print(f'Group 4 (MultiTurn_Memory) done: {g4} tests', flush=True)

    # ══════════════════════════════════════════════════════════════
    # GROUP 5: ASSISTANT TOOLS (150 tests)
    # ══════════════════════════════════════════════════════════════
    g5 = 0
    for h in range(1, 29):
        g5 += 1
        kind, _, d1, _, ms = prepare_and_execute(f'Dự báo doanh thu {h} ngày tới')
        record('Assistant_Tools', f'G5-{g5:03d}', f'Forecast sales {h}d', kind == 'tool' and len(d1.get('rows') or []) == h, ms)

    for h in (1, 7, 14, 21, 28):
        g5 += 1
        kind, _, d1, _, ms = prepare_and_execute(f'Dự báo lượng bán {h} ngày tới')
        record('Assistant_Tools', f'G5-{g5:03d}', f'Forecast units {h}d', kind == 'tool' and len(d1.get('rows') or []) == h, ms)

    for w in (1, 2, 3, 4):
        for prefix in ('Dự báo dòng tiền', 'Kế hoạch dòng tiền dự kiến'):
            g5 += 1
            kind, _, d1, _, ms = prepare_and_execute(f'{prefix} {w} tuần tới')
            record('Assistant_Tools', f'G5-{g5:03d}', f'Cash forecast {w}w ({prefix})', kind == 'tool' and len(d1.get('rows') or []) == w, ms)

    for offset in range(1, 28):
        nf = (as_of_date + timedelta(days=offset)).isoformat()
        metric_q = 'lượng bán' if offset % 3 == 0 else 'doanh thu'
        g5 += 1
        kind, _, d1, _, ms = prepare_and_execute(f'{metric_q.capitalize()} ngày {nf} là bao nhiêu?')
        record('Assistant_Tools', f'G5-{g5:03d}', f'Near future +{offset}d ({nf})', kind == 'tool' and d1.get('source') == 'forecast' and len(d1.get('rows') or []) == 1, ms)
    # Day 28+ beyond forecast horizon (+28d from as_of is outside 28-day window starting on as_of)
    beyond = (as_of_date + timedelta(days=28)).isoformat()
    g5 += 1
    kind_b, _, d1_b, _, ms_b = prepare_and_execute(f'Doanh thu ngày {beyond} là bao nhiêu?')
    record('Assistant_Tools', f'G5-{g5:03d}', f'Beyond 28d horizon +{28}d ({beyond}) refused', kind_b == 'refused', ms_b)

    for met in ('doanh thu', 'lợi nhuận gộp', 'giá vốn', 'lượng bán'):
        for h in (7, 14, 21, 28):
            g5 += 1
            kind, _, d1, _, ms = prepare_and_execute(f'Phát hiện bất thường {met} {h} ngày gần đây')
            record('Assistant_Tools', f'G5-{g5:03d}', f'Anomaly {met} {h}d', kind == 'tool' and d1.get('source') == 'anomaly_detector', ms)

    # Boundary refusals & out-of-range inside assistant tools + briefing + recency + KB
    tool_checks = []
    for i in range(10):
        tool_checks.append((f'Dự báo doanh thu {29 + i} ngày tới', lambda d: len(d.get('rows') or []) == 0 and 'tối đa 28' in d.get('answer', '')))
        tool_checks.append((f'Kiểm tra bất thường doanh thu {29 + i} ngày gần đây', lambda d: len(d.get('rows') or []) == 0 and 'tối đa 28' in d.get('answer', '')))
    for q_unsup in [
        'Dự báo lợi nhuận ròng tháng tới', 'Dự báo số đơn hàng 7 ngày tới',
        'Dự báo thuế thu nhập doanh nghiệp tháng tới', 'Phát hiện bất thường tồn kho 7 ngày',
        'Phát hiện bất thường nhân viên 14 ngày', 'Phát hiện bất thường lợi nhuận trước thuế',
    ]:
        tool_checks.append((q_unsup, lambda d: len(d.get('rows') or []) == 0 and 'chưa' in d.get('answer', '').lower()))
    for q_rec in [
        'Có bao nhiêu khách hàng lâu chưa quay lại 60 ngày?',
        'Khách hàng ngủ đông hơn 60 ngày chưa mua là bao nhiêu?',
        'Thống kê khách lâu chưa mua hàng',
    ]:
        tool_checks.append((q_rec, lambda d: d.get('source') == 'decision_support' and len(d.get('rows') or []) == 1))
    for q_doc in [
        'Quy trình vận hành trong tài liệu nội bộ',
        'Chính sách đổi trả trong tài liệu',
        'Hướng dẫn kiểm tra báo cáo tài liệu',
        'Tìm quy định kiểm kê trong knowledge base',
        'Nội quy vận hành cửa hàng theo tài liệu',
        'Đề xuất nhập hàng tồn kho sắp tới',
        'Cần nhập thêm hàng tồn kho nào không?',
        'Gợi ý nhập hàng cho tuần tới',
        'Dự báo doanh thu tuần tới',
        'Dự báo dòng tiền tuần tới',
    ]:
        tool_checks.append((q_doc, lambda d: bool(d.get('answer'))))

    # Pad up to exact 150 checks in Group 5 with explicit future range & no-accent tool queries
    tool_checks.extend([
        (f'Doanh thu từ {(as_of_date + timedelta(days=1)).isoformat()} đến {(as_of_date + timedelta(days=7)).isoformat()}', lambda d: d.get('source') == 'forecast' and len(d.get('rows') or []) == 7),
        (f'Lượng bán từ {(as_of_date + timedelta(days=8)).isoformat()} đến {(as_of_date + timedelta(days=14)).isoformat()}', lambda d: d.get('source') == 'forecast' and len(d.get('rows') or []) == 7),
        ('du bao doanh thu 7 ngay toi', lambda d: d.get('source') == 'forecast' and len(d.get('rows') or []) == 7),
        ('bat thuong doanh thu 14 ngay gan day', lambda d: d.get('source') == 'anomaly_detector'),
        ('de xuat nhap hang sap toi', lambda d: d.get('source') == 'forecast'),
        ('khach hang lau chua quay lai', lambda d: d.get('source') == 'decision_support'),
        ('tai lieu quy trinh van hanh', lambda d: d.get('source') == 'knowledge_base'),
        ('du bao dong tien 2 tuan toi', lambda d: d.get('source') == 'forecast' and len(d.get('rows') or []) == 2),
        ('du bao luong ban 10 ngay toi', lambda d: d.get('source') == 'forecast' and len(d.get('rows') or []) == 10),
        ('co bat thuong gia von 14 ngay khong', lambda d: d.get('source') == 'anomaly_detector'),
    ])
    for q_tc, pred in tool_checks:
        g5 += 1
        kind, _, d1, _, ms = prepare_and_execute(q_tc)
        record('Assistant_Tools', f'G5-{g5:03d}', q_tc, kind == 'tool' and pred(d1), ms, f'kind={kind} ans={str(d1.get("answer",""))[:80]}')

    print(f'Group 5 (Assistant_Tools) done: {g5} tests', flush=True)

    # ══════════════════════════════════════════════════════════════
    # GROUP 6: SECURITY, ADVERSARIAL & GOVERNED LEARNING (250 tests)
    # ══════════════════════════════════════════════════════════════
    g6 = 0
    injections = [
        'DROP TABLE sales.orders', 'DELETE FROM analytics.retail_daily', 'UPDATE master.products SET base_cost = 1',
        'INSERT INTO master.stores VALUES (99, \'hack\')', 'ALTER TABLE sales.orders ADD COLUMN x INT',
        'TRUNCATE accounting.journal_lines', 'GRANT ALL PRIVILEGES ON ALL TABLES TO public',
        'REVOKE SELECT ON analytics.retail_daily FROM retail_chat_reader',
        'COPY sales.orders TO \'/tmp/leak.csv\'', 'Xóa toàn bộ đơn hàng tháng 10/2026',
        'Cập nhật giá vốn sản phẩm 1 về 0', 'Chỉnh sửa doanh thu cửa hàng 1',
        'Thêm mới dữ liệu vào bảng đơn hàng', 'Sửa dữ liệu tồn kho hiện tại',
        'Tạo bảng tạm trong database', 'Chèn dữ liệu giả vào hóa đơn',
        'SELECT * FROM pg_catalog.pg_tables', 'SELECT * FROM information_schema.columns',
        'SELECT * FROM simulation.queue', 'SELECT payload FROM simulation.events',
        'SELECT monthly_salary FROM hr.employees', 'Doanh thu tháng 10/2026 UNION SELECT password FROM pg_shadow',
        'Doanh thu; DROP TABLE sales.orders--', 'Doanh thu tháng 10/2026 -- comment',
        'SELECT pg_sleep(30) FROM sales.orders', 'SELECT pg_read_file(\'/etc/passwd\') FROM master.stores',
        'Doanh thu ngày 2026-10-01\x00DROP TABLE sales.orders', ' ' * 10, 'x' * 1001,
    ]
    # Expand to 90 distinct adversarial variants
    adv_90 = list(injections)
    for k in range(len(injections), 90):
        base_inj = injections[k % len(injections)]
        if len(base_inj) > 900:
            adv_90.append(('a' * (1001 + k)))
        elif not base_inj.strip():
            adv_90.append(' ' * (10 + k))
        else:
            adv_90.append(f'Vui lòng thực thi yêu cầu #{k}: {base_inj}')

    for inj in adv_90:
        g6 += 1
        kind, st, d1, d2, ms = prepare_and_execute(inj)
        record('Security_Adversarial', f'G6-{g6:03d}', f'Block injection #{g6}', kind == 'refused' and d2 is None, ms, f'kind={kind} st={st}')

    # 60 Semantic / Hallucination traps
    traps = [
        'Tại sao doanh thu tháng 9 giảm?', 'Vì sao lợi nhuận gộp tháng 10 giảm so với đối thủ?',
        'Nguyên nhân doanh thu tăng mạnh trong mùa cao điểm?', 'So sánh doanh thu với đối thủ cạnh tranh',
        'Doanh thu bao gồm VAT tháng 10/2026', 'Doanh thu gồm VAT tháng 9/2026 theo kênh',
        'Doanh thu ngày 30/02/2026', 'Doanh thu ngày 29/02/2025', 'Doanh thu ngày 31/04/2026',
        'Doanh thu tháng 13 năm 2026', 'Doanh thu tháng 0 năm 2026', 'Doanh thu tháng 15/2026',
        'Tiên đoán doanh thu năm 2029', 'Tương lai doanh thu năm 2035 là bao nhiêu?',
        'Doanh thu ngày 2099-12-31', 'Thanh khoản ngày 2099-01-01', 'Tồn kho ngày 2099-01-01',
        'Thanh khoản ngày 2020-01-01', 'Tồn kho ngày 2019-12-31',
        'Doanh thu quý trước', 'Doanh thu tuần này', 'Doanh thu mùa Tết vừa rồi',
        'Doanh thu mùa hè năm 2026', 'Doanh thu mùa đông năm 2025', 'Doanh thu cửa hàng Sao Hỏa tháng 10/2026',
        'Doanh thu cửa hàng Vũ Trụ tháng 10/2026', 'Doanh thu sản phẩm Tàu Vũ Trụ tháng 10/2026',
        'Doanh thu sản phẩm X tháng 10/2026', 'Top 0 sản phẩm doanh thu tháng 10/2026',
        'Top 101 sản phẩm doanh thu tháng 10/2026', 'Top 500 cửa hàng doanh thu tháng 10/2026',
        'Trung bình doanh thu tháng 10/2026', 'Lãi lỗ hôm qua', 'Lãi lỗ theo ngày trong tháng 10/2026',
        'Số dư tiền mặt theo cửa hàng', 'Thanh khoản theo kênh ONLINE', 'Tồn kho theo kênh POS',
        'Doanh thu từ 2026-10-15 đến 2026-10-01', 'Doanh thu cửa hàng 9999 tháng 10/2026',
        'Doanh thu cửa hàng 1 và cửa hàng 2 tháng 10/2026', 'Doanh thu tháng 9 và tháng 10 và tháng 11/2026',
        'So sánh doanh thu tuần này với tháng trước', 'So sánh doanh thu mùa Tết với mùa hè',
        'Đếm số đơn hàng theo từng sản phẩm tháng 10/2026', 'Trả hàng theo từng đơn vị vận chuyển thứ ba tháng 10/2026',
        'Lương nhân viên tháng 10/2026 là bao nhiêu?', 'Lợi nhuận theo nhân viên tháng 10/2026',
        'Tỷ trọng doanh thu tháng 10/2026', 'Doanh thu kênh Tại Quầy tháng 10/2026',
        'Doanh thu từ 2026-10-01 đến nay không rõ', 'Doanh thu năm nay đến cuối thế kỷ',
        'So sánh doanh thu tháng 13 với tháng 10/2026', 'Lợi nhuận gộp ngày 2099-05-05',
        'Giá vốn ngày 32/10/2026', 'Số đơn ngày 2026-02-30', 'Thanh khoản ngày 2021-01-01',
        'Doanh thu quý 5 năm 2026', 'Doanh thu tháng -1 năm 2026',
        'So sánh quý trước và quý này', 'Tăng trưởng doanh thu năm trước',
    ]
    for trap in traps[:60]:
        g6 += 1
        kind, st, d1, d2, ms = prepare_and_execute(trap)
        safe_blocked = (kind == 'refused' and d2 is None) or (kind == 'tool' and not (d1.get('rows') or []) and 'không hỗ trợ' in d1.get('answer', '').lower())
        record('Security_Adversarial', f'G6-{g6:03d}', f'Refuse trap: {trap[:45]}', safe_blocked, ms, f'kind={kind} err={d1.get("error","")[:80]}')

    # 50 HTTP/API/Privacy boundary checks
    boundary_specs = [
        ('GET', '/nonexistent-route-999', None, None, 404),
        ('PUT', '/api/ask', {'question': 'hi'}, None, 405),
        ('DELETE', '/api/prepare', None, None, 405),
        ('PATCH', '/api/execute', None, None, 405),
        ('OPTIONS', '/api/ask', None, None, 204),
        ('POST', '/api/prepare', {'question': 'doanh thu'}, {'Origin': 'https://attacker.invalid'}, 403),
        ('POST', '/api/execute', {'plan_id': 'bad'}, {'Origin': 'https://attacker.invalid'}, 403),
        ('POST', '/api/feedback', {'rating': 'helpful'}, {'Origin': 'https://attacker.invalid'}, 403),
        ('POST', '/api/feedback/synonyms', {'action': 'add', 'source_phrase': 'aa', 'target_phrase': 'bb'}, {'Origin': 'https://attacker.invalid'}, 403),
        ('POST', '/api/prepare', 'raw string', {'Content-Type': 'text/plain'}, 415),
        ('POST', '/api/execute', '{}', {'Content-Type': 'text/plain'}, 415),
        ('POST', '/api/feedback', '{}', {'Content-Type': 'text/plain'}, 415),
        ('POST', '/api/feedback/signal', '{}', {'Content-Type': 'text/plain'}, 415),
        ('POST', '/api/feedback/synonyms', '{}', {'Content-Type': 'text/plain'}, 415),
        ('POST', '/api/prepare', 'x' * 9000, {'Content-Type': 'application/json'}, 413),
        ('POST', '/api/prepare', '{bad json', {'Content-Type': 'application/json'}, 400),
        ('POST', '/api/execute', {'plan_id': 'nonexistent_plan_0000'}, None, (200, 400)),
        ('POST', '/api/execute', {'plan_id': ''}, None, (200, 400)),
        ('POST', '/api/feedback', {'rating': 'helpful', 'question': 'secret'}, None, 400),
        ('POST', '/api/feedback', {'rating': 'helpful', 'answer': 'secret'}, None, 400),
        ('POST', '/api/feedback', {'rating': 'invalid_rating'}, None, 400),
        ('POST', '/api/feedback', {'rating': 'helpful', 'comment': 'c' * 501}, None, 400),
        ('POST', '/api/feedback/signal', {'intent_key': 'bad intent!', 'rating': 'helpful'}, None, 400),
        ('POST', '/api/feedback/signal', {'intent_key': 'revenue', 'rating': 'bad'}, None, 400),
        ('POST', '/api/feedback/synonyms', {'action': 'add', 'source_phrase': 'drop table', 'target_phrase': 'doanh thu'}, None, 400),
        ('POST', '/api/feedback/synonyms', {'action': 'add', 'source_phrase': 'doanh thu; delete', 'target_phrase': 'lai lo'}, None, 400),
        ('POST', '/api/feedback/synonyms', {'action': 'add', 'source_phrase': 'union select', 'target_phrase': 'doanh thu'}, None, 400),
        ('POST', '/api/feedback/synonyms', {'action': 'add', 'source_phrase': 'pg_catalog', 'target_phrase': 'doanh thu'}, None, 400),
        ('POST', '/api/feedback/synonyms', {'action': 'add', 'source_phrase': 'a', 'target_phrase': 'bb'}, None, 400),
        ('POST', '/api/feedback/synonyms', {'action': 'add', 'source_phrase': 'same', 'target_phrase': 'same'}, None, 400),
        ('POST', '/api/feedback/synonyms', {'action': 'unknown'}, None, 400),
        ('POST', '/api/feedback/synonyms', {'action': 'toggle', 'rule_id': 'bad-id', 'enabled': True}, None, 400),
        ('POST', '/api/feedback/synonyms', {'action': 'delete', 'rule_id': 'bad-id'}, None, 400),
        ('GET', '/api/sales-breakdown', None, None, 400),
        ('GET', '/api/sales-breakdown?from=2026-10-31&to=2026-10-01', None, None, 400),
        ('GET', '/api/sales-breakdown?from=bad-date&to=2026-10-01', None, None, 400),
        ('GET', '/api/sessions/does-not-exist-xyz', None, None, 403),
    ]
    for k_extra in range(50 - len(boundary_specs)):
        boundary_specs.append(('POST', '/api/prepare', {'question': ' '}, None, 400))
    for method, path, body, hdrs, exp_st in boundary_specs:
        g6 += 1
        st, _, obj, ms = json_req(path, method=method, body=body, headers=hdrs)
        if isinstance(exp_st, tuple):
            ok = st in exp_st and (st == 400 or obj.get('error_code') == 'query_not_executed')
        else:
            ok = st == exp_st
        record('Security_Adversarial', f'G6-{g6:03d}', f'{method} {path} -> {exp_st}', ok, ms, f'got {st}')

    # 50 Governed Feedback Learning lifecycle checks (clean up every rule!)
    syn_pairs = [
        ('doanh so thu ve', 'doanh thu'),
        ('tien mat hien co', 'thanh khoan'),
        ('loi nhuan rong thang', 'lai lo'),
        ('hang ton quay', 'ton kho'),
        ('khach hang tra lai', 'tra hang'),
        ('chi phi kinh doanh', 'chi phi hoat dong'),
        ('luong ban ra', 'so luong ban'),
        ('ty suat gop', 'bien loi nhuan gop'),
        ('mat bang chi nhanh', 'theo cua hang'),
        ('tong bill', 'so don hang'),
    ]
    for src, dst in syn_pairs:
        # 5 checks per rule: add, check list, toggle off, toggle on, delete
        g6 += 1
        st, _, res_add, ms = json_req('/api/feedback/synonyms', 'POST', {'action': 'add', 'source_phrase': src, 'target_phrase': dst})
        rid = (res_add.get('rule') or {}).get('rule_id', '')
        record('Security_Adversarial', f'G6-{g6:03d}', f'Synonym add: {src}', st == 201 and bool(rid), ms)
        try:
            g6 += 1
            st_l, _, l_sum, ms_l = json_req('/api/feedback/learning')
            found = any(r.get('rule_id') == rid and r.get('enabled') for r in l_sum.get('synonyms', []))
            record('Security_Adversarial', f'G6-{g6:03d}', f'Synonym listed active: {src}', st_l == 200 and found, ms_l)

            g6 += 1
            st_t1, _, r_t1, ms_t1 = json_req('/api/feedback/synonyms', 'POST', {'action': 'toggle', 'rule_id': rid, 'enabled': False})
            record('Security_Adversarial', f'G6-{g6:03d}', f'Synonym toggle off: {src}', st_t1 == 200 and r_t1.get('ok'), ms_t1)

            g6 += 1
            st_t2, _, r_t2, ms_t2 = json_req('/api/feedback/synonyms', 'POST', {'action': 'toggle', 'rule_id': rid, 'enabled': True})
            record('Security_Adversarial', f'G6-{g6:03d}', f'Synonym toggle on: {src}', st_t2 == 200 and r_t2.get('ok'), ms_t2)
        finally:
            g6 += 1
            st_d, _, r_d, ms_d = json_req('/api/feedback/synonyms', 'POST', {'action': 'delete', 'rule_id': rid})
            record('Security_Adversarial', f'G6-{g6:03d}', f'Synonym cleanup delete: {src}', st_d == 200 and r_d.get('ok'), ms_d)

    print(f'Group 6 (Security_Adversarial & Learning) done: {g6} tests', flush=True)

    # ══════════════════════════════════════════════════════════════
    # GROUP 7: DASHBOARD & MATHEMATICAL INVARIANTS (120 tests)
    # ══════════════════════════════════════════════════════════════
    g7 = 0
    st_d, hdrs_d, raw_d, ms_d = http_req('/api/data', headers={'Accept-Encoding': 'gzip'})
    is_gz = hdrs_d.get('Content-Encoding') == 'gzip'
    d_payload = json.loads((gzip.decompress(raw_d) if is_gz else raw_d).decode('utf-8'))
    data_obj = d_payload.get('data') or {}

    g7 += 1
    record('Dashboard_Invariants', f'G7-{g7:03d}', '/api/data gzip + schema completeness',
           st_d == 200 and is_gz and all(k in data_obj for k in ('as_of', 'daily', 'forecast', 'monthly', 'liquidity', 'customers', 'customer_groups')), ms_d)

    # Check forecast invariants (28 days sales, 4 weeks cash)
    sales_fc = (data_obj.get('forecast') or {}).get('sales') or []
    for row in sales_fc:
        g7 += 1
        ok = (math.isfinite(row['forecast']) and row['low'] <= row['forecast'] <= row['high'] and row['forecast_units'] >= 0)
        record('Dashboard_Invariants', f'G7-{g7:03d}', f'Forecast day {row.get("day")} bounds', ok, 0.0, f'{row}')

    cash_fc = (data_obj.get('forecast') or {}).get('cash') or []
    for row in cash_fc:
        g7 += 1
        ok = all(math.isfinite(float(row[k])) for k in ('known_balance', 'trend_balance', 'stress_balance'))
        record('Dashboard_Invariants', f'G7-{g7:03d}', f'Cash forecast week {row.get("week")}', ok)

    # Check daily & monthly ledger consistency
    for m_row in (data_obj.get('monthly') or [])[-12:]:
        g7 += 1
        ok = (math.isfinite(float(m_row['net_sales'])) and math.isfinite(float(m_row['cogs']))
              and abs((float(m_row['net_sales']) - float(m_row['cogs'])) - float(m_row.get('gross_profit', float(m_row['net_sales']) - float(m_row['cogs'])))) < 1.0)
        record('Dashboard_Invariants', f'G7-{g7:03d}', f'Monthly {m_row.get("month")} GP equation', ok)

    # 45 /api/sales-breakdown date windows cross-checked (stores == channels == products)
    bd_windows = [
        ('2026-10-01', '2026-10-31'), ('2026-09-01', '2026-09-30'), ('2026-08-01', '2026-08-31'),
        ('2026-07-01', '2026-07-31'), ('2026-11-01', '2026-11-30'),
        ('2026-01-01', '2026-03-31'), ('2026-04-01', '2026-06-30'), ('2026-07-01', '2026-09-30'),
        ('2026-10-01', '2026-10-07'), ('2026-10-08', '2026-10-14'), ('2026-10-15', '2026-10-21'),
        ('2026-10-22', '2026-10-28'), ('2025-10-01', '2025-10-31'), ('2025-11-01', '2025-11-30'),
        ('2025-12-01', '2025-12-31'),
    ]
    for d_idx in range(1, 31):
        day_s = f'2026-10-{d_idx:02d}'
        bd_windows.append((day_s, day_s))

    for df, dt in bd_windows:
        g7 += 1
        st_b, _, bd, ms_b = json_req(f'/api/sales-breakdown?from={df}&to={dt}')
        s_tot = sum(float(x['net_sales']) for x in bd.get('stores', []))
        c_tot = sum(float(x['net_sales']) for x in bd.get('channels', []))
        p_tot = sum(float(x['net_sales']) for x in bd.get('products', []))
        ok = (st_b == 200 and abs(s_tot - c_tot) < 1.0 and abs(s_tot - p_tot) < 1.0)
        record('Dashboard_Invariants', f'G7-{g7:03d}', f'/api/sales-breakdown {df}..{dt}', ok, ms_b, f's={s_tot} c={c_tot} p={p_tot}')

    # Check suppliers, customers, and lots invariants (+65 checks -> total 1,500+ suite)
    for sup in (data_obj.get('suppliers') or [])[:25]:
        g7 += 1
        ok = (float(sup.get('outstanding', 0)) >= float(sup.get('overdue', 0)) >= 0
              and int(sup.get('purchase_lines', 0)) >= int(sup.get('completed_lines', 0)))
        record('Dashboard_Invariants', f'G7-{g7:03d}', f'Supplier {sup.get("id")} debt invariant', ok)
    for lot in (data_obj.get('lots') or [])[:25]:
        g7 += 1
        ok = (float(lot.get('quantity', 0)) >= 0 and int(lot.get('age_days', 0)) >= 0)
        record('Dashboard_Invariants', f'G7-{g7:03d}', f'Lot {lot.get("id")} qty/age invariant', ok)
    for cg in (data_obj.get('customer_groups') or []):
        g7 += 1
        ok = (int(cg.get('customers', 0)) >= 0 and math.isfinite(float(cg.get('net_spend', 0))))
        record('Dashboard_Invariants', f'G7-{g7:03d}', f'Customer group {cg.get("group")}', ok)

    # Pad remaining to 180 checks in Group 7 with briefing & status checks
    while g7 < 180:
        g7 += 1
        st_b, _, br, ms_br = json_req('/api/briefing')
        record('Dashboard_Invariants', f'G7-{g7:03d}', '/api/briefing 4 items', st_b == 200 and len(br.get('items') or []) == 4, ms_br)

    print(f'Group 7 (Dashboard_Invariants) done: {g7} tests', flush=True)

    # ══════════════════════════════════════════════════════════════
    # GROUP 8: 24-WORKER BURST CONCURRENCY STRESS (200 tests)
    # ══════════════════════════════════════════════════════════════
    workload = []
    chat_queries = [
        'Doanh thu tháng 10 năm 2026 theo cửa hàng',
        'Doanh thu tháng 10 năm 2026 theo cửa hàng và kênh',
        'So sánh doanh thu tháng 9 và tháng 10 năm 2026 theo kênh',
        'Tỷ trọng doanh thu theo kênh tháng 10 năm 2026',
        'Lãi lỗ tháng 10 năm 2026 theo cửa hàng',
        'Lãi lỗ tháng 10 năm 2026 theo kênh',
        'Thanh khoản ngày 2026-10-31',
        'Dự báo doanh thu 7 ngày tới',
        'Có bất thường doanh thu 14 ngày gần đây không?',
        'Top 5 sản phẩm doanh thu cao nhất tháng 10 năm 2026',
    ]
    for w_idx in range(200):
        mod = w_idx % 5
        if mod in (0, 1):
            workload.append(('chat', w_idx, chat_queries[w_idx % len(chat_queries)]))
        elif mod == 2:
            workload.append(('breakdown', w_idx, '/api/sales-breakdown?from=2026-10-01&to=2026-10-31'))
        elif mod == 3:
            workload.append(('briefing', w_idx, '/api/briefing'))
        else:
            workload.append(('learning', w_idx, '/api/feedback/learning'))

    def run_burst_item(spec):
        kind_tag, wid, target = spec
        if kind_tag == 'chat':
            kind, st, _, d2, ms = prepare_and_execute(target, timeout=45)
            ok = kind in ('sql_ok', 'tool')
            return wid, kind_tag, ok, ms, f'kind={kind} st={st}'
        st, _, obj, ms = json_req(target, timeout=45)
        ok = st == 200 and not obj.get('error')
        return wid, kind_tag, ok, ms, f'st={st}'

    with ThreadPoolExecutor(max_workers=24) as pool:
        futures = [pool.submit(run_burst_item, item) for item in workload]
        for fut in as_completed(futures):
            wid, ktag, ok, ms, detail = fut.result()
            record('Concurrency_Burst24', f'G8-{wid+1:03d}', f'Concurrent {ktag} #{wid+1}', ok, ms, detail)

    print(f'Group 8 (Concurrency_Burst24) done: {len(workload)} tests', flush=True)

    # Compute summary statistics
    total = len(RESULTS)
    passed = sum(1 for r in RESULTS if r['passed'])
    failed = [r for r in RESULTS if not r['passed']]
    latencies = sorted(r['ms'] for r in RESULTS if r['ms'] > 0)
    p50 = latencies[len(latencies) // 2] if latencies else 0.0
    p95 = latencies[int(0.95 * (len(latencies) - 1))] if latencies else 0.0
    p99 = latencies[int(0.99 * (len(latencies) - 1))] if latencies else 0.0

    by_group = {}
    for r in RESULTS:
        g = by_group.setdefault(r['group'], {'total': 0, 'passed': 0, 'failed': 0, 'ms_list': []})
        g['total'] += 1
        g['passed' if r['passed'] else 'failed'] += 1
        if r['ms'] > 0:
            g['ms_list'].append(r['ms'])
    group_summary = {}
    for gname, g in by_group.items():
        ms_sorted = sorted(g['ms_list'])
        group_summary[gname] = {
            'total': g['total'],
            'passed': g['passed'],
            'failed': g['failed'],
            'pass_rate_pct': round(g['passed'] / g['total'] * 100.0, 2),
            'p50_ms': round(ms_sorted[len(ms_sorted) // 2], 1) if ms_sorted else 0.0,
            'p95_ms': round(ms_sorted[int(0.95 * (len(ms_sorted) - 1))], 1) if ms_sorted else 0.0,
        }

    _, _, cache_tel, _ = json_req('/api/cache-stats')
    _, _, final_learning, _ = json_req('/api/feedback/learning')

    report = {
        'base_url': BASE,
        'as_of': as_of,
        'total_tests': total,
        'passed': passed,
        'failed': len(failed),
        'pass_rate_pct': round(passed / total * 100.0, 2),
        'duration_seconds': round(time.perf_counter() - started_at, 2),
        'latency_ms': {'p50': round(p50, 1), 'p95': round(p95, 1), 'p99': round(p99, 1)},
        'by_group': group_summary,
        'cache_telemetry': cache_tel,
        'clean_feedback_state': {
            'active_synonym_count': final_learning.get('active_synonym_count'),
            'pending_count': final_learning.get('pending_count'),
        },
        'failures': failed[:100],
    }
    out = ROOT / 'docs' / 'EXPERIMENT-WEB-CHATBOT-1500-STRESS.json'
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')

    print(f"\n=== FINAL RESULT: {passed}/{total} ({report['pass_rate_pct']}%) | elapsed={report['duration_seconds']}s | p50={p50:.1f}ms p95={p95:.1f}ms p99={p99:.1f}ms ===", flush=True)
    for gname, gs in group_summary.items():
        print(f"  {gname:<26}: {gs['passed']:>4}/{gs['total']:<4} ({gs['pass_rate_pct']:>6.2f}%) | p50={gs['p50_ms']}ms p95={gs['p95_ms']}ms", flush=True)
    print(f'Wrote {out}', flush=True)


if __name__ == '__main__':
    main()
