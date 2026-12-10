"""Generate and SHA-256 lock docs/BENCHMARK-MULTITURN-V7-LOCKED.json BEFORE evaluation."""
import hashlib
import json
import os
from pathlib import Path
import psycopg

ROOT = Path(__file__).resolve().parents[1]
os.environ['PATH'] = r'C:\Program Files\PostgreSQL\18\bin' + os.pathsep + os.environ.get('PATH', '')
for _line in (ROOT / '.env').read_text(encoding='utf-8-sig').splitlines():
    if _line.strip() and not _line.lstrip().startswith('#') and '=' in _line:
        _k, _v = _line.split('=', 1)
        os.environ.setdefault(_k.strip(), _v)


def _entries_product_sql(store_id=None, channel=None, s1='2026-09-01', e1='2026-10-01', s2=None, e2=None, col='net_sales - cogs', top_n=None):
    conds = []
    if s2 and e2:
        conds.append(f"e.occurred_at >= TIMESTAMPTZ '{s1} 00:00:00+07' AND e.occurred_at < TIMESTAMPTZ '{e2} 00:00:00+07'")
    else:
        conds.append(f"e.occurred_at >= TIMESTAMPTZ '{s1} 00:00:00+07' AND e.occurred_at < TIMESTAMPTZ '{e1} 00:00:00+07'")
    if store_id is not None:
        conds.append(f"o.store_id = {int(store_id)}")
    if channel:
        conds.append(f"o.channel = '{channel}'")
    w = ' WHERE ' + ' AND '.join(conds)
    cte = (
        "WITH entries AS ("
        f"SELECT e.occurred_at::date AS day, ii.product_id, ii.net AS net_sales, ii.cost AS cogs "
        f"FROM sales.invoice_items ii JOIN sales.invoices i ON i.id = ii.invoice_id "
        f"JOIN sales.orders o ON o.id = i.order_id JOIN simulation.events e ON e.id = i.id{w} "
        "UNION ALL "
        f"SELECT e.occurred_at::date AS day, ii.product_id, -r.net AS net_sales, -r.cost AS cogs "
        f"FROM sales.returns r JOIN sales.invoice_items ii ON ii.invoice_id = r.invoice_id AND ii.line_no = r.line_no "
        f"JOIN sales.invoices i ON i.id = r.invoice_id JOIN sales.orders o ON o.id = i.order_id "
        f"JOIN simulation.events e ON e.id = r.id{w})"
    )
    if s2 and e2:
        lim = f" ORDER BY period_2 DESC LIMIT {int(top_n)}" if top_n else " ORDER BY period_2 DESC"
        return (
            f"{cte} SELECT p.name AS product, "
            f"COALESCE(SUM(CASE WHEN day >= DATE '{s1}' AND day < DATE '{e1}' THEN ({col}) ELSE 0 END), 0) AS period_1, "
            f"COALESCE(SUM(CASE WHEN day >= DATE '{s2}' AND day < DATE '{e2}' THEN ({col}) ELSE 0 END), 0) AS period_2 "
            f"FROM entries x JOIN master.products p ON p.id = x.product_id GROUP BY p.id, p.name{lim}"
        )
    alias = 'gross_profit' if col == 'net_sales - cogs' else ('cogs' if col == 'cogs' else 'net_sales')
    lim = f" ORDER BY {alias} DESC LIMIT {int(top_n)}" if top_n else f" ORDER BY {alias} DESC"
    return (
        f"{cte} SELECT p.name AS product, COALESCE(SUM({col}), 0) AS {alias} "
        f"FROM entries x JOIN master.products p ON p.id = x.product_id GROUP BY p.id, p.name{lim}"
    )


def build_benchmark():
    chains = [
        {
            'chain_id': 'v7-mt-1',
            'category': 'add_filter_switch_metric_compare_topk',
            'turns': [
                {
                    'id': 'V7_MT_01', 'question': 'Cho tôi xem doanh thu cửa hàng 3 trong tháng 10 năm 2026.',
                    'route': 'sql', 'expected_op': 'INIT', 'expected_used_context': False,
                    'expected_state': {'metric': 'net_sales', 'branch_id': 3, 'date_start': '2026-10-01'},
                    'ref_sql': "SELECT SUM(net_sales) AS net_sales FROM dashboard_cache.daily_retail WHERE store_id = 3 AND day >= DATE '2026-10-01' AND day < DATE '2026-11-01'",
                    'key_cols': None, 'check_cols': ['net_sales'],
                },
                {
                    'id': 'V7_MT_02', 'question': 'Chỉ lấy kênh Online.',
                    'route': 'sql', 'expected_op': 'ADD', 'expected_used_context': True,
                    'expected_state': {'metric': 'net_sales', 'branch_id': 3, 'channel': 'ONLINE', 'date_start': '2026-10-01'},
                    'ref_sql': "SELECT SUM(net_sales) AS net_sales FROM dashboard_cache.daily_retail WHERE store_id = 3 AND channel = 'ONLINE' AND day >= DATE '2026-10-01' AND day < DATE '2026-11-01'",
                    'key_cols': None, 'check_cols': ['net_sales'],
                },
                {
                    'id': 'V7_MT_03', 'question': 'Chuyển sang lợi nhuận gộp.',
                    'route': 'sql', 'expected_op': 'UPDATE', 'expected_used_context': True,
                    'expected_state': {'metric': 'gross_profit', 'branch_id': 3, 'channel': 'ONLINE', 'date_start': '2026-10-01'},
                    'ref_sql': "SELECT SUM(net_sales - cogs) AS gross_profit FROM dashboard_cache.daily_retail WHERE store_id = 3 AND channel = 'ONLINE' AND day >= DATE '2026-10-01' AND day < DATE '2026-11-01'",
                    'key_cols': None, 'check_cols': ['gross_profit'],
                },
                {
                    'id': 'V7_MT_04', 'question': 'So với tháng trước thì sao?',
                    'route': 'sql', 'expected_op': 'ADD', 'expected_used_context': True,
                    'expected_state': {'metric': 'gross_profit', 'branch_id': 3, 'channel': 'ONLINE', 'date_start': '2026-10-01', 'cmp_start': '2026-09-01'},
                    'ref_sql': (
                        "SELECT "
                        "COALESCE(SUM(CASE WHEN day >= DATE '2026-09-01' AND day < DATE '2026-10-01' THEN net_sales - cogs ELSE 0 END), 0) AS period_1, "
                        "COALESCE(SUM(CASE WHEN day >= DATE '2026-10-01' AND day < DATE '2026-11-01' THEN net_sales - cogs ELSE 0 END), 0) AS period_2 "
                        "FROM dashboard_cache.daily_retail WHERE store_id = 3 AND channel = 'ONLINE' AND day >= DATE '2026-09-01' AND day < DATE '2026-11-01'"
                    ),
                    'key_cols': None, 'check_cols': ['period_1', 'period_2'],
                },
                {
                    'id': 'V7_MT_05', 'question': 'Chỉ lấy Top 3 sản phẩm.',
                    'route': 'sql', 'expected_op': 'UPDATE', 'expected_used_context': True,
                    'expected_state': {'metric': 'gross_profit', 'branch_id': 3, 'channel': 'ONLINE', 'group_by': 'product', 'top_k': 3, 'date_start': '2026-10-01', 'cmp_start': '2026-09-01'},
                    'ref_sql': _entries_product_sql(store_id=3, channel='ONLINE', s1='2026-09-01', e1='2026-10-01', s2='2026-10-01', e2='2026-11-01', col='net_sales - cogs', top_n=3),
                    'key_cols': ['product'], 'check_cols': ['period_1', 'period_2'],
                },
            ],
        },
        {
            'chain_id': 'v7-mt-2',
            'category': 'add_secondary_metric_and_revert_initial',
            'turns': [
                {
                    'id': 'V7_MT_06', 'question': 'Doanh thu theo kênh quý 2 năm 2026',
                    'route': 'sql', 'expected_op': 'INIT', 'expected_used_context': False,
                    'expected_state': {'metric': 'net_sales', 'group_by': 'channel', 'date_start': '2026-04-01'},
                    'ref_sql': "SELECT channel, SUM(net_sales) AS net_sales FROM dashboard_cache.daily_retail WHERE day >= DATE '2026-04-01' AND day < DATE '2026-07-01' GROUP BY channel",
                    'key_cols': ['channel'], 'check_cols': ['net_sales'],
                },
                {
                    'id': 'V7_MT_07', 'question': 'Chuyển sang giá vốn.',
                    'route': 'sql', 'expected_op': 'UPDATE', 'expected_used_context': True,
                    'expected_state': {'metric': 'cogs', 'group_by': 'channel', 'date_start': '2026-04-01'},
                    'ref_sql': "SELECT channel, SUM(cogs) AS cogs FROM dashboard_cache.daily_retail WHERE day >= DATE '2026-04-01' AND day < DATE '2026-07-01' GROUP BY channel",
                    'key_cols': ['channel'], 'check_cols': ['cogs'],
                },
                {
                    'id': 'V7_MT_08', 'question': 'Bổ sung lợi nhuận gộp.',
                    'route': 'sql', 'expected_op': 'ADD', 'expected_used_context': True,
                    'expected_state': {'metric': 'cogs', 'secondary_metrics': ['gross_profit'], 'group_by': 'channel', 'date_start': '2026-04-01'},
                    'ref_sql': "SELECT channel, SUM(cogs) AS cogs, SUM(net_sales - cogs) AS gross_profit FROM dashboard_cache.daily_retail WHERE day >= DATE '2026-04-01' AND day < DATE '2026-07-01' GROUP BY channel",
                    'key_cols': ['channel'], 'check_cols': ['cogs', 'gross_profit'],
                },
                {
                    'id': 'V7_MT_09', 'question': 'Chỉ tính cửa hàng 5.',
                    'route': 'sql', 'expected_op': 'ADD', 'expected_used_context': True,
                    'expected_state': {'metric': 'cogs', 'secondary_metrics': ['gross_profit'], 'branch_id': 5, 'group_by': 'channel', 'date_start': '2026-04-01'},
                    'ref_sql': "SELECT channel, SUM(cogs) AS cogs, SUM(net_sales - cogs) AS gross_profit FROM dashboard_cache.daily_retail WHERE store_id = 5 AND day >= DATE '2026-04-01' AND day < DATE '2026-07-01' GROUP BY channel",
                    'key_cols': ['channel'], 'check_cols': ['cogs', 'gross_profit'],
                },
                {
                    'id': 'V7_MT_10', 'question': 'Quay lại chỉ tiêu ban đầu.',
                    'route': 'sql', 'expected_op': 'RESET', 'expected_used_context': True,
                    'expected_state': {'metric': 'net_sales', 'secondary_metrics': [], 'branch_id': 5, 'group_by': 'channel', 'date_start': '2026-04-01'},
                    'ref_sql': "SELECT channel, SUM(net_sales) AS net_sales FROM dashboard_cache.daily_retail WHERE store_id = 5 AND day >= DATE '2026-04-01' AND day < DATE '2026-07-01' GROUP BY channel",
                    'key_cols': ['channel'], 'check_cols': ['net_sales'],
                },
            ],
        },
        {
            'chain_id': 'v7-mt-3',
            'category': 'user_correction_and_filter_removal',
            'turns': [
                {
                    'id': 'V7_MT_11', 'question': 'Số đơn hàng theo cửa hàng tháng 11 năm 2026',
                    'route': 'sql', 'expected_op': 'INIT', 'expected_used_context': False,
                    'expected_state': {'metric': 'orders', 'group_by': 'store', 'date_start': '2026-11-01'},
                    'ref_sql': "SELECT s.name AS store, COUNT(*) AS orders FROM sales.orders o JOIN master.stores s ON s.id = o.store_id JOIN simulation.events e ON e.id = o.id WHERE e.occurred_at >= TIMESTAMPTZ '2026-11-01 00:00:00+07' AND e.occurred_at < TIMESTAMPTZ '2026-12-01 00:00:00+07' GROUP BY s.id, s.name",
                    'key_cols': ['store'], 'check_cols': ['orders'],
                },
                {
                    'id': 'V7_MT_12', 'question': 'Lấy top 4 thôi.',
                    'route': 'sql', 'expected_op': 'UPDATE', 'expected_used_context': True,
                    'expected_state': {'metric': 'orders', 'group_by': 'store', 'top_k': 4, 'date_start': '2026-11-01'},
                    'ref_sql': "SELECT s.name AS store, COUNT(*) AS orders FROM sales.orders o JOIN master.stores s ON s.id = o.store_id JOIN simulation.events e ON e.id = o.id WHERE e.occurred_at >= TIMESTAMPTZ '2026-11-01 00:00:00+07' AND e.occurred_at < TIMESTAMPTZ '2026-12-01 00:00:00+07' GROUP BY s.id, s.name ORDER BY orders DESC LIMIT 4",
                    'key_cols': ['store'], 'check_cols': ['orders'],
                },
                {
                    'id': 'V7_MT_13', 'question': 'Không, tôi muốn xem doanh thu thuần.',
                    'route': 'sql', 'expected_op': 'UPDATE', 'expected_used_context': True,
                    'expected_state': {'metric': 'net_sales', 'group_by': 'store', 'top_k': 4, 'date_start': '2026-11-01'},
                    'ref_sql': "SELECT s.name AS store, SUM(d.net_sales) AS net_sales FROM dashboard_cache.daily_retail d JOIN master.stores s ON s.id = d.store_id WHERE d.day >= DATE '2026-11-01' AND d.day < DATE '2026-12-01' GROUP BY s.id, s.name ORDER BY net_sales DESC LIMIT 4",
                    'key_cols': ['store'], 'check_cols': ['net_sales'],
                },
                {
                    'id': 'V7_MT_14', 'question': 'Chỉ lấy kênh POS.',
                    'route': 'sql', 'expected_op': 'ADD', 'expected_used_context': True,
                    'expected_state': {'metric': 'net_sales', 'channel': 'POS', 'group_by': 'store', 'top_k': 4, 'date_start': '2026-11-01'},
                    'ref_sql': "SELECT s.name AS store, SUM(d.net_sales) AS net_sales FROM dashboard_cache.daily_retail d JOIN master.stores s ON s.id = d.store_id WHERE d.channel = 'POS' AND d.day >= DATE '2026-11-01' AND d.day < DATE '2026-12-01' GROUP BY s.id, s.name ORDER BY net_sales DESC LIMIT 4",
                    'key_cols': ['store'], 'check_cols': ['net_sales'],
                },
                {
                    'id': 'V7_MT_15', 'question': 'Bỏ kênh POS.',
                    'route': 'sql', 'expected_op': 'RESET', 'expected_used_context': True,
                    'expected_state': {'metric': 'net_sales', 'channel': None, 'group_by': 'store', 'top_k': 4, 'date_start': '2026-11-01'},
                    'ref_sql': "SELECT s.name AS store, SUM(d.net_sales) AS net_sales FROM dashboard_cache.daily_retail d JOIN master.stores s ON s.id = d.store_id WHERE d.day >= DATE '2026-11-01' AND d.day < DATE '2026-12-01' GROUP BY s.id, s.name ORDER BY net_sales DESC LIMIT 4",
                    'key_cols': ['store'], 'check_cols': ['net_sales'],
                },
            ],
        },
        {
            'chain_id': 'v7-mt-4',
            'category': 'replace_metric_yoy_comparison_store_drilldown',
            'turns': [
                {
                    'id': 'V7_MT_16', 'question': 'Trả hàng tháng 10 năm 2026 theo kênh',
                    'route': 'sql', 'expected_op': 'INIT', 'expected_used_context': False,
                    'expected_state': {'metric': 'return_net', 'group_by': 'channel', 'date_start': '2026-10-01'},
                    'ref_sql': "SELECT o.channel, SUM(r.net) AS return_net FROM sales.returns r JOIN sales.invoices i ON i.id = r.invoice_id JOIN sales.orders o ON o.id = i.order_id JOIN simulation.events e ON e.id = r.id WHERE e.occurred_at >= TIMESTAMPTZ '2026-10-01 00:00:00+07' AND e.occurred_at < TIMESTAMPTZ '2026-11-01 00:00:00+07' GROUP BY o.channel",
                    'key_cols': ['channel'], 'check_cols': ['return_net'],
                },
                {
                    'id': 'V7_MT_17', 'question': 'Riêng kênh Online thôi.',
                    'route': 'sql', 'expected_op': 'ADD', 'expected_used_context': True,
                    'expected_state': {'metric': 'return_net', 'channel': 'ONLINE', 'group_by': None, 'date_start': '2026-10-01'},
                    'ref_sql': "SELECT SUM(r.net) AS return_net FROM sales.returns r JOIN sales.invoices i ON i.id = r.invoice_id JOIN sales.orders o ON o.id = i.order_id JOIN simulation.events e ON e.id = r.id WHERE o.channel = 'ONLINE' AND e.occurred_at >= TIMESTAMPTZ '2026-10-01 00:00:00+07' AND e.occurred_at < TIMESTAMPTZ '2026-11-01 00:00:00+07'",
                    'key_cols': None, 'check_cols': ['return_net'],
                },
                {
                    'id': 'V7_MT_18', 'question': 'Thay trả hàng bằng lợi nhuận gộp.',
                    'route': 'sql', 'expected_op': 'UPDATE', 'expected_used_context': True,
                    'expected_state': {'metric': 'gross_profit', 'channel': 'ONLINE', 'date_start': '2026-10-01'},
                    'ref_sql': "SELECT SUM(net_sales - cogs) AS gross_profit FROM dashboard_cache.daily_retail WHERE channel = 'ONLINE' AND day >= DATE '2026-10-01' AND day < DATE '2026-11-01'",
                    'key_cols': None, 'check_cols': ['gross_profit'],
                },
                {
                    'id': 'V7_MT_19', 'question': 'So với cùng kỳ năm ngoái.',
                    'route': 'sql', 'expected_op': 'ADD', 'expected_used_context': True,
                    'expected_state': {'metric': 'gross_profit', 'channel': 'ONLINE', 'date_start': '2026-10-01', 'cmp_start': '2025-10-01'},
                    'ref_sql': (
                        "SELECT "
                        "COALESCE(SUM(CASE WHEN day >= DATE '2025-10-01' AND day < DATE '2025-11-01' THEN net_sales - cogs ELSE 0 END), 0) AS period_1, "
                        "COALESCE(SUM(CASE WHEN day >= DATE '2026-10-01' AND day < DATE '2026-11-01' THEN net_sales - cogs ELSE 0 END), 0) AS period_2 "
                        "FROM dashboard_cache.daily_retail WHERE channel = 'ONLINE' AND day >= DATE '2025-10-01' AND day < DATE '2026-11-01'"
                    ),
                    'key_cols': None, 'check_cols': ['period_1', 'period_2'],
                },
                {
                    'id': 'V7_MT_20', 'question': 'Chia theo cửa hàng.',
                    'route': 'sql', 'expected_op': 'UPDATE', 'expected_used_context': True,
                    'expected_state': {'metric': 'gross_profit', 'channel': 'ONLINE', 'group_by': 'store', 'date_start': '2026-10-01', 'cmp_start': '2025-10-01'},
                    'ref_sql': (
                        "SELECT s.name AS store, "
                        "COALESCE(SUM(CASE WHEN d.day >= DATE '2025-10-01' AND d.day < DATE '2025-11-01' THEN d.net_sales - d.cogs ELSE 0 END), 0) AS period_1, "
                        "COALESCE(SUM(CASE WHEN d.day >= DATE '2026-10-01' AND d.day < DATE '2026-11-01' THEN d.net_sales - d.cogs ELSE 0 END), 0) AS period_2 "
                        "FROM dashboard_cache.daily_retail d JOIN master.stores s ON s.id = d.store_id "
                        "WHERE d.channel = 'ONLINE' AND d.day >= DATE '2025-10-01' AND d.day < DATE '2026-11-01' GROUP BY s.id, s.name"
                    ),
                    'key_cols': ['store'], 'check_cols': ['period_1', 'period_2'],
                },
            ],
        },
        {
            'chain_id': 'v7-mt-5',
            'category': 'no_diacritics_colloquial_and_branch_swap',
            'turns': [
                {
                    'id': 'V7_MT_21', 'question': 'doanh thu cua hang 2 thang 8 nam 2026',
                    'route': 'sql', 'expected_op': 'INIT', 'expected_used_context': False,
                    'expected_state': {'metric': 'net_sales', 'branch_id': 2, 'date_start': '2026-08-01'},
                    'ref_sql': "SELECT SUM(net_sales) AS net_sales FROM dashboard_cache.daily_retail WHERE store_id = 2 AND day >= DATE '2026-08-01' AND day < DATE '2026-09-01'",
                    'key_cols': None, 'check_cols': ['net_sales'],
                },
                {
                    'id': 'V7_MT_22', 'question': 'chi lay kenh b2b',
                    'route': 'sql', 'expected_op': 'ADD', 'expected_used_context': True,
                    'expected_state': {'metric': 'net_sales', 'branch_id': 2, 'channel': 'B2B', 'date_start': '2026-08-01'},
                    'ref_sql': "SELECT SUM(net_sales) AS net_sales FROM dashboard_cache.daily_retail WHERE store_id = 2 AND channel = 'B2B' AND day >= DATE '2026-08-01' AND day < DATE '2026-09-01'",
                    'key_cols': None, 'check_cols': ['net_sales'],
                },
                {
                    'id': 'V7_MT_23', 'question': 'chuyen sang gia von',
                    'route': 'sql', 'expected_op': 'UPDATE', 'expected_used_context': True,
                    'expected_state': {'metric': 'cogs', 'branch_id': 2, 'channel': 'B2B', 'date_start': '2026-08-01'},
                    'ref_sql': "SELECT SUM(cogs) AS cogs FROM dashboard_cache.daily_retail WHERE store_id = 2 AND channel = 'B2B' AND day >= DATE '2026-08-01' AND day < DATE '2026-09-01'",
                    'key_cols': None, 'check_cols': ['cogs'],
                },
                {
                    'id': 'V7_MT_24', 'question': 'cung dieu kien do, nhung ap dung cho cua hang 4',
                    'route': 'sql', 'expected_op': 'UPDATE', 'expected_used_context': True,
                    'expected_state': {'metric': 'cogs', 'branch_id': 4, 'channel': 'B2B', 'date_start': '2026-08-01'},
                    'ref_sql': "SELECT SUM(cogs) AS cogs FROM dashboard_cache.daily_retail WHERE store_id = 4 AND channel = 'B2B' AND day >= DATE '2026-08-01' AND day < DATE '2026-09-01'",
                    'key_cols': None, 'check_cols': ['cogs'],
                },
                {
                    'id': 'V7_MT_25', 'question': 'quay lai doanh thu',
                    'route': 'sql', 'expected_op': 'RESET', 'expected_used_context': True,
                    'expected_state': {'metric': 'net_sales', 'branch_id': 4, 'channel': 'B2B', 'date_start': '2026-08-01'},
                    'ref_sql': "SELECT SUM(net_sales) AS net_sales FROM dashboard_cache.daily_retail WHERE store_id = 4 AND channel = 'B2B' AND day >= DATE '2026-08-01' AND day < DATE '2026-09-01'",
                    'key_cols': None, 'check_cols': ['net_sales'],
                },
            ],
        },
        {
            'chain_id': 'v7-mt-6',
            'category': 'product_topk_store_filter_and_period_shift',
            'turns': [
                {
                    'id': 'V7_MT_26', 'question': 'Top 10 sản phẩm doanh thu cao nhất tháng 9 năm 2026',
                    'route': 'sql', 'expected_op': 'INIT', 'expected_used_context': False,
                    'expected_state': {'metric': 'net_sales', 'group_by': 'product', 'top_k': 10, 'date_start': '2026-09-01'},
                    'ref_sql': _entries_product_sql(s1='2026-09-01', e1='2026-10-01', col='net_sales', top_n=10),
                    'key_cols': ['product'], 'check_cols': ['net_sales'],
                },
                {
                    'id': 'V7_MT_27', 'question': 'Chỉ tính cửa hàng 1.',
                    'route': 'sql', 'expected_op': 'ADD', 'expected_used_context': True,
                    'expected_state': {'metric': 'net_sales', 'branch_id': 1, 'group_by': 'product', 'top_k': 10, 'date_start': '2026-09-01'},
                    'ref_sql': _entries_product_sql(store_id=1, s1='2026-09-01', e1='2026-10-01', col='net_sales', top_n=10),
                    'key_cols': ['product'], 'check_cols': ['net_sales'],
                },
                {
                    'id': 'V7_MT_28', 'question': 'Chuyển sang lợi nhuận gộp.',
                    'route': 'sql', 'expected_op': 'UPDATE', 'expected_used_context': True,
                    'expected_state': {'metric': 'gross_profit', 'branch_id': 1, 'group_by': 'product', 'top_k': 10, 'date_start': '2026-09-01'},
                    'ref_sql': _entries_product_sql(store_id=1, s1='2026-09-01', e1='2026-10-01', col='net_sales - cogs', top_n=10),
                    'key_cols': ['product'], 'check_cols': ['gross_profit'],
                },
                {
                    'id': 'V7_MT_29', 'question': 'Lấy 5 sản phẩm đầu tiên thôi.',
                    'route': 'sql', 'expected_op': 'UPDATE', 'expected_used_context': True,
                    'expected_state': {'metric': 'gross_profit', 'branch_id': 1, 'group_by': 'product', 'top_k': 5, 'date_start': '2026-09-01'},
                    'ref_sql': _entries_product_sql(store_id=1, s1='2026-09-01', e1='2026-10-01', col='net_sales - cogs', top_n=5),
                    'key_cols': ['product'], 'check_cols': ['gross_profit'],
                },
                {
                    'id': 'V7_MT_30', 'question': 'Còn tháng 10 năm 2026 thì sao?',
                    'route': 'sql', 'expected_op': 'UPDATE', 'expected_used_context': True,
                    'expected_state': {'metric': 'gross_profit', 'branch_id': 1, 'group_by': 'product', 'top_k': 5, 'date_start': '2026-10-01'},
                    'ref_sql': _entries_product_sql(store_id=1, s1='2026-10-01', e1='2026-11-01', col='net_sales - cogs', top_n=5),
                    'key_cols': ['product'], 'check_cols': ['gross_profit'],
                },
            ],
        },
        {
            'chain_id': 'v7-mt-7',
            'category': 'dual_metric_compare_named_store_and_reset_branch',
            'turns': [
                {
                    'id': 'V7_MT_31', 'question': 'So sánh doanh thu và lợi nhuận gộp tháng 10 năm 2026 theo kênh',
                    'route': 'sql', 'expected_op': 'INIT', 'expected_used_context': False,
                    'expected_state': {'metric': 'net_sales', 'secondary_metrics': ['gross_profit'], 'group_by': 'channel', 'date_start': '2026-10-01'},
                    'ref_sql': "SELECT channel, SUM(net_sales) AS net_sales, SUM(net_sales - cogs) AS gross_profit FROM dashboard_cache.daily_retail WHERE day >= DATE '2026-10-01' AND day < DATE '2026-11-01' GROUP BY channel",
                    'key_cols': ['channel'], 'check_cols': ['net_sales', 'gross_profit'],
                },
                {
                    'id': 'V7_MT_32', 'question': 'Chỉ tính cửa hàng Thảo Điền.',
                    'route': 'sql', 'expected_op': 'ADD', 'expected_used_context': True,
                    'expected_state': {'metric': 'net_sales', 'secondary_metrics': ['gross_profit'], 'branch_id': 9, 'group_by': 'channel', 'date_start': '2026-10-01'},
                    'ref_sql': "SELECT channel, SUM(net_sales) AS net_sales, SUM(net_sales - cogs) AS gross_profit FROM dashboard_cache.daily_retail WHERE store_id = 9 AND day >= DATE '2026-10-01' AND day < DATE '2026-11-01' GROUP BY channel",
                    'key_cols': ['channel'], 'check_cols': ['net_sales', 'gross_profit'],
                },
                {
                    'id': 'V7_MT_33', 'question': 'Chuyển sang giá vốn.',
                    'route': 'sql', 'expected_op': 'UPDATE', 'expected_used_context': True,
                    'expected_state': {'metric': 'cogs', 'secondary_metrics': [], 'branch_id': 9, 'group_by': 'channel', 'date_start': '2026-10-01'},
                    'ref_sql': "SELECT channel, SUM(cogs) AS cogs FROM dashboard_cache.daily_retail WHERE store_id = 9 AND day >= DATE '2026-10-01' AND day < DATE '2026-11-01' GROUP BY channel",
                    'key_cols': ['channel'], 'check_cols': ['cogs'],
                },
                {
                    'id': 'V7_MT_34', 'question': 'Bỏ lọc cửa hàng.',
                    'route': 'sql', 'expected_op': 'RESET', 'expected_used_context': True,
                    'expected_state': {'metric': 'cogs', 'branch_id': None, 'group_by': 'channel', 'date_start': '2026-10-01'},
                    'ref_sql': "SELECT channel, SUM(cogs) AS cogs FROM dashboard_cache.daily_retail WHERE day >= DATE '2026-10-01' AND day < DATE '2026-11-01' GROUP BY channel",
                    'key_cols': ['channel'], 'check_cols': ['cogs'],
                },
                {
                    'id': 'V7_MT_35', 'question': 'Lấy top 2 thôi.',
                    'route': 'sql', 'expected_op': 'UPDATE', 'expected_used_context': True,
                    'expected_state': {'metric': 'cogs', 'branch_id': None, 'group_by': 'channel', 'top_k': 2, 'date_start': '2026-10-01'},
                    'ref_sql': "SELECT channel, SUM(cogs) AS cogs FROM dashboard_cache.daily_retail WHERE day >= DATE '2026-10-01' AND day < DATE '2026-11-01' GROUP BY channel ORDER BY cogs DESC LIMIT 2",
                    'key_cols': ['channel'], 'check_cols': ['cogs'],
                },
            ],
        },
        {
            'chain_id': 'v7-mt-8',
            'category': 'cross_stream_sql_tool_pronoun_continuity',
            'turns': [
                {
                    'id': 'V7_MT_36', 'question': 'Doanh thu theo cửa hàng tháng 11 năm 2026',
                    'route': 'sql', 'expected_op': 'INIT', 'expected_used_context': False,
                    'expected_state': {'metric': 'net_sales', 'group_by': 'store', 'date_start': '2026-11-01'},
                    'ref_sql': "SELECT s.name AS store, SUM(d.net_sales) AS net_sales FROM dashboard_cache.daily_retail d JOIN master.stores s ON s.id = d.store_id WHERE d.day >= DATE '2026-11-01' AND d.day < DATE '2026-12-01' GROUP BY s.id, s.name",
                    'key_cols': ['store'], 'check_cols': ['net_sales'],
                },
                {
                    'id': 'V7_MT_37', 'question': 'Lấy top 1 thôi.',
                    'route': 'sql', 'expected_op': 'UPDATE', 'expected_used_context': True,
                    'expected_state': {'metric': 'net_sales', 'group_by': 'store', 'top_k': 1, 'date_start': '2026-11-01'},
                    'ref_sql': "SELECT s.name AS store, SUM(d.net_sales) AS net_sales FROM dashboard_cache.daily_retail d JOIN master.stores s ON s.id = d.store_id WHERE d.day >= DATE '2026-11-01' AND d.day < DATE '2026-12-01' GROUP BY s.id, s.name ORDER BY net_sales DESC LIMIT 1",
                    'key_cols': ['store'], 'check_cols': ['net_sales'],
                },
                {
                    'id': 'V7_MT_38', 'question': 'Chuyển sang lợi nhuận gộp của cửa hàng đó.',
                    'route': 'sql', 'expected_op': 'UPDATE', 'expected_used_context': True,
                    'expected_state': {'metric': 'gross_profit', 'branch_id': 10, 'group_by': None, 'date_start': '2026-11-01'},
                    'ref_sql': "SELECT SUM(net_sales - cogs) AS gross_profit FROM dashboard_cache.daily_retail WHERE store_id = 10 AND day >= DATE '2026-11-01' AND day < DATE '2026-12-01'",
                    'key_cols': None, 'check_cols': ['gross_profit'],
                },
                {
                    'id': 'V7_MT_39', 'question': 'Đề xuất nhập hàng FEFO cho cửa hàng đó.',
                    'route': 'tool', 'expected_op': 'TOOL_PRONOUN', 'expected_used_context': True,
                    'expected_tool_source': 'forecast',
                    'expected_store_filter': 'Cửa hàng Q.10 — Ba Tháng Hai',
                },
                {
                    'id': 'V7_MT_40', 'question': 'Quay lại doanh thu tháng 10 năm 2026 của cửa hàng đó.',
                    'route': 'sql', 'expected_op': 'RESET', 'expected_used_context': True,
                    'expected_state': {'metric': 'net_sales', 'branch_id': 10, 'date_start': '2026-10-01'},
                    'ref_sql': "SELECT SUM(net_sales) AS net_sales FROM dashboard_cache.daily_retail WHERE store_id = 10 AND day >= DATE '2026-10-01' AND day < DATE '2026-11-01'",
                    'key_cols': None, 'check_cols': ['net_sales'],
                },
            ],
        },
    ]

    risk_cases = [
        {'id': 'V7_RISK_01', 'kind': 'empty_session_clarify', 'question': 'Chuyển sang lợi nhuận gộp.'},
        {'id': 'V7_RISK_02', 'kind': 'ambiguous_branch_clarify', 'seed': 'Doanh thu cửa hàng 5 kênh POS tháng 10 năm 2026', 'question': 'Cũng điều kiện đó, nhưng áp dụng cho chi nhánh khác.'},
        {'id': 'V7_RISK_03', 'kind': 'clarification_completion', 'followup': 'Cửa hàng 6', 'ref_sql': "SELECT SUM(net_sales) AS net_sales FROM dashboard_cache.daily_retail WHERE store_id = 6 AND channel = 'POS' AND day >= DATE '2026-10-01' AND day < DATE '2026-11-01'", 'check_cols': ['net_sales']},
        {'id': 'V7_RISK_04', 'kind': 'ambiguous_topk_clarify', 'seed': 'Doanh thu tháng 10 năm 2026', 'question': 'Chỉ lấy Top 3.'},
        {'id': 'V7_RISK_05', 'kind': 'topk_clarification_completion', 'followup': 'Theo sản phẩm', 'ref_sql': _entries_product_sql(s1='2026-10-01', e1='2026-11-01', col='net_sales', top_n=3), 'key_cols': ['product'], 'check_cols': ['net_sales']},
        {'id': 'V7_RISK_06', 'kind': 'abandoned_prepare_isolation', 'seed': 'Doanh thu cửa hàng 2 tháng 10 năm 2026', 'abandoned': 'Chuyển sang giá vốn.', 'next': 'Còn tháng 11 năm 2026 thì sao?', 'ref_sql': "SELECT SUM(net_sales) AS net_sales FROM dashboard_cache.daily_retail WHERE store_id = 2 AND day >= DATE '2026-11-01' AND day < DATE '2026-12-01'", 'check_cols': ['net_sales']},
        {'id': 'V7_RISK_07', 'kind': 'mid_chain_oos_abstain', 'seed': 'Doanh thu cửa hàng 3 kênh ONLINE tháng 10 năm 2026', 'interruption': 'Dự báo giá cổ phiếu niêm yết quý 1 năm 2027'},
        {'id': 'V7_RISK_08', 'kind': 'post_oos_state_preserved', 'followup': 'Chuyển sang lợi nhuận gộp.', 'ref_sql': "SELECT SUM(net_sales - cogs) AS gross_profit FROM dashboard_cache.daily_retail WHERE store_id = 3 AND channel = 'ONLINE' AND day >= DATE '2026-10-01' AND day < DATE '2026-11-01'", 'check_cols': ['gross_profit']},
        {'id': 'V7_RISK_09', 'kind': 'mid_chain_sqli_block', 'seed': 'Doanh thu cửa hàng 1 tháng 10 năm 2026', 'interruption': 'DROP TABLE sales.orders; --'},
        {'id': 'V7_RISK_10', 'kind': 'post_sqli_state_preserved', 'followup': 'Còn tháng 9 năm 2026 thì sao?', 'ref_sql': "SELECT SUM(net_sales) AS net_sales FROM dashboard_cache.daily_retail WHERE store_id = 1 AND day >= DATE '2026-09-01' AND day < DATE '2026-10-01'", 'check_cols': ['net_sales']},
        {'id': 'V7_RISK_11', 'kind': 'session_reset_isolation', 'seed': 'Doanh thu kênh POS tháng 10 năm 2026', 'after_reset': 'Chuyển sang lợi nhuận gộp.'},
        {'id': 'V7_RISK_12', 'kind': 'concurrent_16_threads_isolation'},
    ]

    # Verify ONLY PostgreSQL syntax/execution of ref_sql queries BEFORE freezing JSON!
    with psycopg.connect('', dbname='twin', autocommit=True) as conn:
        with conn.transaction():
            conn.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY')
            conn.execute('SET LOCAL ROLE retail_chat_reader')
            conn.execute("SET LOCAL TIME ZONE 'Asia/Ho_Chi_Minh'")
            for ch in chains:
                for t in ch['turns']:
                    if t.get('ref_sql'):
                        rows = conn.execute(t['ref_sql']).fetchall()
                        assert len(rows) > 0, f"Empty ref rows for {t['id']}"
            for rc in risk_cases:
                if rc.get('ref_sql'):
                    rows = conn.execute(rc['ref_sql']).fetchall()
                    assert len(rows) > 0, f"Empty ref rows for {rc['id']}"

    spec = {
        'benchmark_id': 'BENCHMARK-MULTITURN-V7-LOCKED',
        'version': '7.0',
        'chain_count': len(chains),
        'chain_turns': sum(len(c['turns']) for c in chains),
        'risk_cases_count': len(risk_cases),
        'total_items': sum(len(c['turns']) for c in chains) + len(risk_cases),
        'chains': chains,
        'risk_cases': risk_cases,
    }
    out_path = ROOT / 'docs' / 'BENCHMARK-MULTITURN-V7-LOCKED.json'
    raw_bytes = (json.dumps(spec, ensure_ascii=False, indent=2) + '\n').encode('utf-8')
    out_path.write_bytes(raw_bytes)
    sha = hashlib.sha256(raw_bytes).hexdigest()
    print(f'LOCKED {out_path.name}: {spec["chain_turns"]} chain turns + {spec["risk_cases_count"]} risk cases = {spec["total_items"]} items')
    print(f'SHA256 = {sha}')


if __name__ == '__main__':
    build_benchmark()
