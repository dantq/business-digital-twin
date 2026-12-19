"""Advanced read-only analytical SQL planners for hard business questions.

Covers 6 hard analytical classes cleanly with zero silent filter dropping:
1. Numeric thresholds & HAVING / WHERE comparisons (`> / >= / < / <= / BETWEEN`).
2. Anti-join / negation queries (`không bán được`, `không mua hàng`, `không trả hàng`).
3. Top-K per group window ranking (`ROW_NUMBER() OVER (PARTITION BY ...)`).
4. Day-of-week (`EXTRACT(DOW)`) & Weekend vs Weekday analysis with fair daily averages.
5. Cross-domain business ratios (shrinkage rate, opex/revenue ratio, customer repeat rate, stockout rate).
6. Multi-metric scorecards (2+ metrics side-by-side in a single SQL query).

Every generated query is validated by `sql_chat.validate_sql` and executes strictly
under the column-scoped read-only `retail_chat_reader` role.
"""
import re


# ---------------------------------------------------------------------------
# 1. Numeric Threshold / HAVING Parser & SQL Engine
# ---------------------------------------------------------------------------
_UNIT_MULT = {
    'ty': 1_000_000_000,
    'ti': 1_000_000_000,
    'trieu': 1_000_000,
    'tr': 1_000_000,
    'nghin': 1_000,
    'ngan': 1_000,
    'k': 1_000,
}

_NUM_EXPR = r'(\d+(?:[.,]\d+)?)\s*(%|(?:ty|ti|trieu|tr|nghin|ngan|k|phan tram|don vi|cai|san pham|don|ngay|vnd|dong)\b)?'

_BETWEEN_THRESH_RE = re.compile(
    rf'\btu\s+{_NUM_EXPR}\s+den\s+{_NUM_EXPR}'
)
_COMP_THRESH_RE = re.compile(
    rf'(?:(?P<op_sym>>=|<=|>|<)\s*|'
    rf'\b(?P<op_word>tu|tren|lon hon|cao hon|vuot muc|vuot qua|vuot|nhieu hon|'
    rf'duoi|nho hon|thap hon|it hon|khong qua|toi da|toi thieu|it nhat)\s+)'
    rf'(?P<num>\d+(?:[.,]\d+)?)\s*'
    rf'(?P<unit>ty|ti|trieu|tr|nghin|ngan|k|%|phan tram|don vi|cai|don|ngay|vnd|dong)?\b'
    rf'(?P<tail>\s+tro\s+(?:len|xuong))?'
)


def _parse_num_and_unit(num_str, unit_str):
    val = float(num_str.replace(',', '.'))
    u = (unit_str or '').strip()
    if u in _UNIT_MULT:
        return val * _UNIT_MULT[u], 'money'
    if u in ('%', 'phan tram'):
        return val, 'pct'
    if u in ('vnd', 'dong'):
        return val, 'money'
    if u == 'ngay':
        return val, 'days'
    return val, 'count'


def _fmt_thresh_vi(val, kind):
    if kind == 'pct':
        s = f'{val:g}'.replace('.', ',')
        return f'{s}%'
    if kind == 'money':
        if val >= 1_000_000_000:
            s = f'{val / 1_000_000_000:g}'.replace('.', ',')
            return f'{s} tỷ VND'
        if val >= 1_000_000:
            s = f'{val / 1_000_000:g}'.replace('.', ',')
            return f'{s} triệu VND'
        if val >= 1_000:
            s = f'{val / 1_000:g}'.replace('.', ',')
            return f'{s} nghìn VND'
        return f'{int(round(val)):,} VND'.replace(',', '.')
    if kind == 'days':
        return f'{val:g} ngày'.replace('.', ',')
    return f'{int(round(val)):,}'.replace(',', '.') if float(val).is_integer() else f'{val:g}'.replace('.', ',')


def _extract_threshold(q):
    """Extract a numeric threshold comparison `(op, low, high, kind, label)` or None.

    Carefully ignores date ranges (`từ 2026-10-01 đến 2026-10-31`) and relative windows (`7 ngày qua`).
    """
    # Strip ISO dates & Vietnamese dates so numbers inside dates never match
    clean = re.sub(r'\b\d{4}-\d{2}-\d{2}\b', ' ', q)
    clean = re.sub(r'\b\d{1,2}[/-]\d{1,2}[/-]\d{4}\b', ' ', clean)
    clean = re.sub(r'\b(?:thang|quy|nam|ngay|cua hang|chi nhanh|ch|top)\s+\d+(?:[/\s-]+\d+)?\b', ' ', clean)
    clean = re.sub(r'\b\d+\s+ngay\s+(?:qua|gan nhat|gan day|toi)\b', ' ', clean)
    # Handle explicit percentage symbol (normalize keeps '%' intact!)
    m_bet = _BETWEEN_THRESH_RE.search(clean)
    if m_bet:
        n1, u1, n2, u2 = m_bet.group(1), m_bet.group(2), m_bet.group(3), m_bet.group(4)
        # Must carry a meaningful unit on at least one end (prevents matching bare non-threshold ranges)
        if u1 or u2:
            eff_u1 = u1 or u2
            eff_u2 = u2 or u1
            v1, k1 = _parse_num_and_unit(n1, eff_u1)
            v2, k2 = _parse_num_and_unit(n2, eff_u2)
            if v1 <= v2:
                return {
                    'op': 'BETWEEN',
                    'low': v1,
                    'high': v2,
                    'kind': k1,
                    'label': f'từ {_fmt_thresh_vi(v1, k1)} đến {_fmt_thresh_vi(v2, k2)}',
                }

    # Explicit `%` directly after number (note `\b` fails after `%`, so check `%` explicitly!)
    m_pct = re.search(
        r'(?:(>=|<=|>|<)\s*|\b(tren|lon hon|cao hon|vuot muc|vuot qua|vuot|nhieu hon|duoi|nho hon|thap hon|it hon|khong qua|toi da|toi thieu|it nhat)\s+)'
        r'(\d+(?:[.,]\d+)?)\s*%',
        clean,
    )
    if m_pct:
        op_sym, op_word, num_s = m_pct.group(1), m_pct.group(2), m_pct.group(3)
        val = float(num_s.replace(',', '.'))
        if op_sym:
            op = op_sym
        elif op_word in ('toi thieu', 'it nhat'):
            op = '>='
        elif op_word in ('khong qua', 'toi da'):
            op = '<='
        elif op_word in ('duoi', 'nho hon', 'thap hon', 'it hon'):
            op = '<'
        else:
            op = '>'
        op_vi = {'>': 'trên', '>=': 'từ trở lên ≥', '<': 'dưới', '<=': 'tối đa ≤'}[op]
        return {
            'op': op,
            'low': val,
            'high': None,
            'kind': 'pct',
            'label': f'{op_vi} {_fmt_thresh_vi(val, "pct")}',
        }

    for m in _COMP_THRESH_RE.finditer(clean):
        op_sym = m.group('op_sym')
        op_word = m.group('op_word')
        num_s = m.group('num')
        unit_s = m.group('unit')
        tail = (m.group('tail') or '').strip()
        if op_word == 'tu' and not tail:
            # Bare "từ 5" without "trở lên / trở xuống" is not a threshold
            continue
        if op_word == 'it nhat' and not unit_s and 'don' not in clean and 'ton' not in clean:
            # Avoid false trigger on superlative "ít nhất" unless followed by a number
            pass
        val, kind = _parse_num_and_unit(num_s, unit_s)
        if op_sym:
            op = op_sym
        elif tail == 'tro len' or op_word in ('toi thieu', 'it nhat'):
            op = '>='
        elif tail == 'tro xuong' or op_word in ('khong qua', 'toi da'):
            op = '<='
        elif op_word in ('duoi', 'nho hon', 'thap hon', 'it hon'):
            op = '<'
        else:
            op = '>'
        op_vi = {'>': 'trên', '>=': 'từ trở lên ≥', '<': 'dưới', '<=': 'tối đa ≤'}[op]
        return {
            'op': op,
            'low': val,
            'high': None,
            'kind': kind,
            'label': f'{op_vi} {_fmt_thresh_vi(val, kind)}',
        }
    return None


def _sql_cond_for_threshold(expr, thresh):
    def _num_lit(v):
        return str(int(round(v))) if float(v).is_integer() else f'{v:.4f}'.rstrip('0').rstrip('.')
    if thresh['op'] == 'BETWEEN':
        return f"{expr} >= {_num_lit(thresh['low'])} AND {expr} <= {_num_lit(thresh['high'])}"
    return f"{expr} {thresh['op']} {_num_lit(thresh['low'])}"


def parse_threshold_query(question):
    """Detect natural Vietnamese queries with numeric threshold filters (`> / < / BETWEEN`)."""
    from .sql_chat import (
        COMPARISON_INTENT_RE,
        FORBIDDEN_SQL_RE,
        FORECAST_INTENT_RE,
        WRITE_VERBS_RE,
        _canonicalize_natural_question,
        _is_salary_request,
        _is_vat_inclusive_request,
        normalize,
    )

    canonical = _canonicalize_natural_question(question)
    q = normalize(canonical)
    if not q:
        return None
    if (
        WRITE_VERBS_RE.search(q)
        or FORBIDDEN_SQL_RE.search(q)
        or FORECAST_INTENT_RE.search(q)
        or COMPARISON_INTENT_RE.search(q)
        or _is_salary_request(canonical)
        or _is_vat_inclusive_request(canonical)
    ):
        return None
    # Do not hijack expiry horizon ("sắp hết hạn trong 30 ngày") or what-if leadtime ("giao trễ thêm 3 ngày")
    if any(t in q for t in ('sap het han', 'can han', 'giao tre them', 'what-if', 'what if', 'du bao')):
        return None

    thresh = _extract_threshold(q)
    if thresh is None:
        return None

    # Determine entity
    if any(t in q for t in ('cac don hang', 'nhung don hang', 'don hang co gia tri', 'hoa don co gia tri', 'don hang gia tri', 'don co gia tri')) or (
        re.search(r'\b(?:don hang|hoa don)\b', q)
        and not any(t in q for t in ('cua hang', 'chi nhanh', 'san pham', 'mat hang', 'khach hang', 'danh muc', 'nganh hang'))
    ):
        entity = 'order'
    elif any(t in q for t in ('cua hang', 'chi nhanh')) and not any(t in q for t in ('san pham', 'mat hang', 'khach hang')):
        entity = 'store'
    elif any(t in q for t in ('san pham', 'mat hang')):
        entity = 'product'
    elif 'khach hang' in q:
        entity = 'customer'
    elif any(t in q for t in ('danh muc', 'nganh hang', 'nhom hang')):
        entity = 'category'
    elif any(t in q for t in ('nhung ngay', 'ngay nao', 'cac ngay')):
        entity = 'day'
    else:
        return None

    # Determine metric
    if entity == 'order':
        metric = 'order_value'
        primary_col = 'net_sales'
        metric_label = 'Đơn hàng / hóa đơn theo giá trị thuần'
    elif 'bien loi nhuan' in q or (thresh['kind'] == 'pct' and 'loi nhuan' in q):
        metric = 'gross_margin_pct'
        primary_col = 'gross_margin_pct'
        metric_label = 'Biên lợi nhuận gộp (%)'
    elif ('tra hang' in q or 'hoan tra' in q) and (thresh['kind'] == 'pct' or 'ty le' in q):
        metric = 'return_rate_pct'
        primary_col = 'return_rate_pct'
        metric_label = 'Tỷ lệ trả hàng (%)'
    elif 'tra hang' in q or 'hoan tra' in q:
        metric = 'return_net'
        primary_col = 'return_net'
        metric_label = 'Giá trị trả hàng (chưa VAT)'
    elif any(t in q for t in ('ton kho', 'ton kha dung', 'co the ban')):
        if 'gia tri' in q or thresh['kind'] == 'money':
            metric = 'inventory_value'
            primary_col = 'inventory_value'
            metric_label = 'Giá trị tồn kho'
        else:
            metric = 'available_qty'
            primary_col = 'available_qty'
            metric_label = 'Tồn kho khả dụng'
    elif any(t in q for t in ('han su dung', 'vong doi')):
        metric = 'shelf_life_days'
        primary_col = 'shelf_life_days'
        metric_label = 'Hạn sử dụng tiêu chuẩn (ngày)'
    elif any(t in q for t in ('gia ban', 'don gia', 'gia niem yet')) or (entity == 'product' and 'gia ' in q and 'gia von' not in q):
        metric = 'unit_price'
        primary_col = 'unit_price'
        metric_label = 'Giá bán niêm yết'
    elif 'loi nhuan gop' in q:
        metric = 'gross_profit'
        primary_col = 'gross_profit'
        metric_label = 'Lợi nhuận gộp'
    elif 'gia von' in q:
        metric = 'cogs'
        primary_col = 'cogs'
        metric_label = 'Giá vốn hàng bán'
    elif 'chi phi' in q:
        metric = 'expenses'
        primary_col = 'expenses'
        metric_label = 'Chi phí hoạt động'
    elif 'hao hut' in q or 'that thoat' in q:
        metric = 'shrink_loss'
        primary_col = 'shrink_loss'
        metric_label = 'Giá trị hao hụt kho'
    elif any(t in q for t in ('so don', 'so luong don', 'nhieu don', 'tong don')) or (
        re.search(r'\bdon\b', q) and not any(t in q for t in ('don vi', 'don gia', 'don mua'))
    ):
        metric = 'orders'
        primary_col = 'orders'
        metric_label = 'Số đơn hàng'
    elif any(t in q for t in ('so luong ban', 'ban duoc', 'ban ra', 'san luong')) and thresh['kind'] != 'money':
        metric = 'units_sold'
        primary_col = 'units_sold'
        metric_label = 'Số lượng bán thuần'
    elif any(t in q for t in ('doanh thu', 'doanh so', 'mua', 'chi tieu')) or thresh['kind'] == 'money':
        metric = 'net_sales'
        primary_col = 'net_sales'
        metric_label = 'Doanh thu thuần (chưa VAT)'
    else:
        return None

    ent_vi = {
        'store': 'Cửa hàng', 'product': 'Sản phẩm', 'order': 'Đơn hàng',
        'customer': 'Khách hàng', 'category': 'Danh mục', 'day': 'Ngày',
    }[entity]
    ask_count = any(t in q for t in ('bao nhieu don', 'co may don', 'dem so don', 'tong so don')) and entity == 'order'
    return {
        'kind': 'threshold',
        'entity': entity,
        'metric': metric,
        'primary_col': 'orders' if ask_count else primary_col,
        'threshold': thresh,
        'ask_count': ask_count,
        'metric_label': f"{metric_label} (lọc điều kiện {thresh['label']})",
        'grouping_label': f"{ent_vi} thỏa điều kiện {thresh['label']}",
        'filter_label': f"Điều kiện ngưỡng: {thresh['label']}",
    }


def plan_threshold_sql(question, stamp, where, scope, catalog=None):
    spec = parse_threshold_query(question)
    if spec is None:
        return None
    from .sql_chat import MAX_ROWS, _channel_intent, _top_n_limit, normalize, validate_sql

    q = normalize(question)
    entity = spec['entity']
    metric = spec['metric']
    thresh = spec['threshold']
    top = _top_n_limit(q)
    limit_sql = f' LIMIT {top}' if top is not None else f' LIMIT {MAX_ROWS}'
    channels = _channel_intent(q)
    ch_vals = ', '.join("'" + c + "'" for c in sorted(channels))
    ch_r = ('r.channel = ' + ch_vals if len(channels) == 1 else 'r.channel IN (' + ch_vals + ')') if channels else ''
    ch_o = ('o.channel = ' + ch_vals if len(channels) == 1 else 'o.channel IN (' + ch_vals + ')') if channels else ''
    order_dir = 'ASC' if thresh['op'] in ('<', '<=') else 'DESC'

    # 1. Individual orders filtered by invoice net value
    if entity == 'order':
        conds = [_sql_cond_for_threshold('i.net', thresh)]
        if where:
            conds.append(where.replace('day', 'e.occurred_at'))
        if ch_o:
            conds.append(ch_o)
        wsql = ' WHERE ' + ' AND '.join('(' + c + ')' for c in conds)
        if spec['ask_count']:
            sql = (
                f"SELECT COUNT(*) AS orders, COALESCE(SUM(i.net), 0) AS net_sales "
                f"FROM sales.invoices i JOIN sales.orders o ON o.id = i.order_id "
                f"JOIN simulation.events e ON e.id = i.id{wsql}"
            )
            return validate_sql(sql), scope + f" Đếm số đơn hàng có giá trị hóa đơn thuần chưa VAT {thresh['label']}."
        sql = (
            f"SELECT o.id AS order_id, e.occurred_at::date AS day, s.name AS store, o.channel, i.net AS net_sales "
            f"FROM sales.invoices i JOIN sales.orders o ON o.id = i.order_id "
            f"JOIN master.stores s ON s.id = o.store_id JOIN simulation.events e ON e.id = i.id{wsql} "
            f"ORDER BY i.net {order_dir}, o.id DESC{limit_sql}"
        )
        return validate_sql(sql), scope + f" Danh sách đơn hàng có giá trị hóa đơn thuần chưa VAT {thresh['label']} (tối đa {top or MAX_ROWS} dòng)."

    # 2. Store threshold queries
    if entity == 'store':
        if metric in ('net_sales', 'gross_profit', 'cogs', 'gross_margin_pct'):
            conds = []
            if where:
                conds.append(where.replace('day', 'r.day'))
            if ch_r:
                conds.append(ch_r)
            and_r = (' AND ' + ' AND '.join('(' + c + ')' for c in conds)) if conds else ''
            having_expr = {
                'net_sales': 'COALESCE(SUM(r.net_sales), 0)',
                'gross_profit': 'COALESCE(SUM(r.net_sales - r.cogs), 0)',
                'cogs': 'COALESCE(SUM(r.cogs), 0)',
                'gross_margin_pct': 'ROUND(COALESCE(SUM(r.net_sales - r.cogs), 0) * 100.0 / NULLIF(SUM(r.net_sales), 0), 2)',
            }[metric]
            hsql = _sql_cond_for_threshold(having_expr, thresh)
            sql = (
                f"SELECT s.name AS store, COALESCE(SUM(r.net_sales), 0) AS net_sales, "
                f"COALESCE(SUM(r.net_sales - r.cogs), 0) AS gross_profit, "
                f"ROUND(COALESCE(SUM(r.net_sales - r.cogs), 0) * 100.0 / NULLIF(SUM(r.net_sales), 0), 2) AS gross_margin_pct "
                f"FROM master.stores s LEFT JOIN dashboard_cache.daily_retail r ON r.store_id = s.id{and_r} "
                f"GROUP BY s.id, s.name HAVING {hsql} ORDER BY {metric} {order_dir}, s.id ASC{limit_sql}"
            )
            return validate_sql(sql), scope + f" Lọc các cửa hàng thỏa điều kiện {spec['metric_label']} (không VAT, đã trừ trả hàng)."

        if metric in ('available_qty', 'inventory_value'):
            having_expr = 'COALESCE(SUM(b.value), 0)' if metric == 'inventory_value' else 'COALESCE(SUM(b.quantity - b.reserved), 0)'
            hsql = _sql_cond_for_threshold(having_expr, thresh)
            sql = (
                f"SELECT s.name AS store, COALESCE(SUM(b.quantity - b.reserved), 0) AS available_qty, "
                f"COALESCE(SUM(b.value), 0) AS inventory_value "
                f"FROM master.stores s LEFT JOIN inventory.balances b ON b.warehouse_id = s.id "
                f"GROUP BY s.id, s.name HAVING {hsql} ORDER BY {metric} {order_dir}, s.id ASC{limit_sql}"
            )
            return validate_sql(sql), f"Lọc các cửa hàng có {spec['metric_label']} hiện tại (inventory.balances)."

        if metric == 'orders':
            conds = []
            if where:
                conds.append(where.replace('day', 'e.occurred_at'))
            if ch_o:
                conds.append(ch_o)
            ow = (' WHERE ' + ' AND '.join('(' + c + ')' for c in conds)) if conds else ''
            ev_o = ' JOIN simulation.events e ON e.id = o.id' if where else ''
            hsql = _sql_cond_for_threshold('COALESCE(so.orders, 0)', thresh)
            sql = (
                f"WITH store_orders AS (SELECT o.store_id, COUNT(*) AS orders FROM sales.orders o{ev_o}{ow} GROUP BY o.store_id) "
                f"SELECT s.name AS store, COALESCE(so.orders, 0) AS orders "
                f"FROM master.stores s LEFT JOIN store_orders so ON so.store_id = s.id "
                f"WHERE {hsql} ORDER BY orders {order_dir}, s.id ASC{limit_sql}"
            )
            return validate_sql(sql), scope + f" Lọc các cửa hàng có số đơn hàng phát sinh {thresh['label']}."

        if metric == 'expenses':
            conds = []
            if where:
                conds.append(where.replace('day', 'e.occurred_at'))
            ew = (' WHERE ' + ' AND '.join('(' + c + ')' for c in conds)) if conds else ''
            ev_e = ' JOIN simulation.events e ON e.id = fe.id' if where else ''
            hsql = _sql_cond_for_threshold('COALESCE(ea.expenses, 0)', thresh)
            sql = (
                f"WITH exp_agg AS (SELECT fe.store_id, COALESCE(SUM(fe.amount), 0) AS expenses FROM finance.expenses fe{ev_e}{ew} GROUP BY fe.store_id) "
                f"SELECT s.name AS store, COALESCE(ea.expenses, 0) AS expenses "
                f"FROM master.stores s LEFT JOIN exp_agg ea ON ea.store_id = s.id "
                f"WHERE {hsql} ORDER BY expenses {order_dir}, s.id ASC{limit_sql}"
            )
            return validate_sql(sql), scope + f" Lọc các cửa hàng có chi phí hoạt động trực tiếp {thresh['label']}."

    # 3. Product threshold queries
    if entity == 'product':
        if metric in ('available_qty', 'inventory_value'):
            having_expr = 'COALESCE(SUM(b.value), 0)' if metric == 'inventory_value' else 'COALESCE(SUM(b.quantity - b.reserved), 0)'
            hsql = _sql_cond_for_threshold(having_expr, thresh)
            sql = (
                f"SELECT p.name AS product, COALESCE(SUM(b.quantity - b.reserved), 0) AS available_qty, "
                f"COALESCE(SUM(b.value), 0) AS inventory_value "
                f"FROM master.products p LEFT JOIN inventory.balances b ON b.product_id = p.id "
                f"GROUP BY p.id, p.name HAVING {hsql} ORDER BY {metric} {order_dir}, p.id ASC{limit_sql}"
            )
            return validate_sql(sql), f"Lọc sản phẩm có {spec['metric_label']} hiện tại toàn chuỗi (inventory.balances)."

        if metric in ('gross_margin_pct', 'net_sales', 'gross_profit', 'cogs', 'units_sold'):
            dp_and = (' AND (' + where.replace('day', 'dp.day') + ')') if where else ''
            having_expr = {
                'net_sales': 'COALESCE(SUM(dp.net_sales), 0)',
                'gross_profit': 'COALESCE(SUM(dp.net_sales - dp.cogs), 0)',
                'cogs': 'COALESCE(SUM(dp.cogs), 0)',
                'units_sold': 'COALESCE(SUM(dp.units), 0)',
                'gross_margin_pct': 'ROUND(COALESCE(SUM(dp.net_sales - dp.cogs), 0) * 100.0 / NULLIF(SUM(dp.net_sales), 0), 2)',
            }[metric]
            hsql = _sql_cond_for_threshold(having_expr, thresh)
            sql = (
                f"SELECT p.name AS product, COALESCE(SUM(dp.units), 0) AS units_sold, "
                f"COALESCE(SUM(dp.net_sales), 0) AS net_sales, "
                f"COALESCE(SUM(dp.net_sales - dp.cogs), 0) AS gross_profit, "
                f"ROUND(COALESCE(SUM(dp.net_sales - dp.cogs), 0) * 100.0 / NULLIF(SUM(dp.net_sales), 0), 2) AS gross_margin_pct "
                f"FROM master.products p LEFT JOIN dashboard_cache.daily_products dp ON dp.product_id = p.id{dp_and} "
                f"GROUP BY p.id, p.name HAVING {hsql} ORDER BY {metric} {order_dir}, p.id ASC{limit_sql}"
            )
            return validate_sql(sql), scope + f" Lọc sản phẩm thỏa điều kiện {spec['metric_label']} (khớp tổng hợp ngày, đã trừ trả hàng)."

        if metric == 'unit_price':
            wcond = _sql_cond_for_threshold('ph.unit_price', thresh)
            sql = (
                f"WITH latest AS (SELECT product_id, MAX(valid_from) AS valid_from FROM reference.price_history GROUP BY product_id) "
                f"SELECT p.name AS product, c.name AS category, ph.unit_cost, ph.unit_price "
                f"FROM master.products p JOIN master.categories c ON c.id = p.category_id "
                f"JOIN latest l ON l.product_id = p.id "
                f"JOIN reference.price_history ph ON ph.product_id = l.product_id AND ph.valid_from = l.valid_from "
                f"WHERE {wcond} ORDER BY ph.unit_price {order_dir}, p.id ASC{limit_sql}"
            )
            return validate_sql(sql), f"Lọc sản phẩm có giá bán niêm yết hiện hành {thresh['label']} (reference.price_history)."

        if metric == 'shelf_life_days':
            wcond = _sql_cond_for_threshold('pp.shelf_life_days', thresh)
            sql = (
                f"SELECT p.name AS product, c.name AS category, pp.selling_unit, pp.shelf_life_days "
                f"FROM master.product_policies pp JOIN master.products p ON p.id = pp.product_id "
                f"JOIN master.categories c ON c.id = p.category_id "
                f"WHERE {wcond} ORDER BY pp.shelf_life_days {order_dir}, p.id ASC{limit_sql}"
            )
            return validate_sql(sql), f"Lọc sản phẩm có hạn sử dụng tiêu chuẩn {thresh['label']} (master.product_policies)."

    # 4. Category threshold queries
    if entity == 'category':
        dp_and = (' AND (' + where.replace('day', 'dp.day') + ')') if where else ''
        having_expr = {
            'net_sales': 'COALESCE(SUM(dp.net_sales), 0)',
            'gross_profit': 'COALESCE(SUM(dp.net_sales - dp.cogs), 0)',
            'cogs': 'COALESCE(SUM(dp.cogs), 0)',
            'units_sold': 'COALESCE(SUM(dp.units), 0)',
            'gross_margin_pct': 'ROUND(COALESCE(SUM(dp.net_sales - dp.cogs), 0) * 100.0 / NULLIF(SUM(dp.net_sales), 0), 2)',
        }.get(metric, 'COALESCE(SUM(dp.net_sales), 0)')
        ord_c = metric if metric in ('net_sales', 'gross_profit', 'cogs', 'units_sold', 'gross_margin_pct') else 'net_sales'
        hsql = _sql_cond_for_threshold(having_expr, thresh)
        sql = (
            f"SELECT c.name AS category, COALESCE(SUM(dp.net_sales), 0) AS net_sales, "
            f"COALESCE(SUM(dp.net_sales - dp.cogs), 0) AS gross_profit, "
            f"ROUND(COALESCE(SUM(dp.net_sales - dp.cogs), 0) * 100.0 / NULLIF(SUM(dp.net_sales), 0), 2) AS gross_margin_pct "
            f"FROM master.categories c LEFT JOIN master.products p ON p.category_id = c.id "
            f"LEFT JOIN dashboard_cache.daily_products dp ON dp.product_id = p.id{dp_and} "
            f"GROUP BY c.id, c.name HAVING {hsql} ORDER BY {ord_c} {order_dir}, c.id ASC{limit_sql}"
        )
        return validate_sql(sql), scope + f" Lọc danh mục sản phẩm thỏa điều kiện {spec['metric_label']}."

    # 5. Customer threshold queries
    if entity == 'customer':
        conds = ['o.customer_id > 0']
        if where:
            conds.append(where.replace('day', 'e.occurred_at'))
        if ch_o:
            conds.append(ch_o)
        wsql = ' WHERE ' + ' AND '.join('(' + c + ')' for c in conds)
        ev_j = ' JOIN simulation.events e ON e.id = i.id' if where else ''
        having_expr = 'COUNT(DISTINCT o.id)' if metric == 'orders' else 'COALESCE(SUM(i.net), 0)'
        ord_c = 'orders' if metric == 'orders' else 'net_sales'
        hsql = _sql_cond_for_threshold(having_expr, thresh)
        sql = (
            f"SELECT c.id AS customer_id, c.name AS customer, c.segment AS group_name, "
            f"COUNT(DISTINCT o.id) AS orders, COALESCE(SUM(i.net), 0) AS net_sales "
            f"FROM sales.invoices i JOIN sales.orders o ON o.id = i.order_id "
            f"JOIN master.customers c ON c.id = o.customer_id{ev_j}{wsql} "
            f"GROUP BY c.id, c.name, c.segment HAVING {hsql} ORDER BY {ord_c} {order_dir}, c.id ASC{limit_sql}"
        )
        return validate_sql(sql), scope + f" Lọc khách hàng định danh thỏa điều kiện {spec['metric_label']} (tối đa {top or MAX_ROWS} dòng)."

    # 6. Day threshold queries
    if entity == 'day':
        conds = []
        if where:
            conds.append(where.replace('day', 'r.day'))
        if ch_r:
            conds.append(ch_r)
        dw = (' WHERE ' + ' AND '.join('(' + c + ')' for c in conds)) if conds else ''
        having_expr = 'COALESCE(SUM(r.net_sales - r.cogs), 0)' if metric == 'gross_profit' else 'COALESCE(SUM(r.net_sales), 0)'
        ord_c = 'gross_profit' if metric == 'gross_profit' else 'net_sales'
        hsql = _sql_cond_for_threshold(having_expr, thresh)
        sql = (
            f"SELECT r.day, COALESCE(SUM(r.net_sales), 0) AS net_sales, "
            f"COALESCE(SUM(r.net_sales - r.cogs), 0) AS gross_profit "
            f"FROM dashboard_cache.daily_retail r{dw} "
            f"GROUP BY r.day HAVING {hsql} ORDER BY {ord_c} {order_dir}, r.day DESC{limit_sql}"
        )
        return validate_sql(sql), scope + f" Lọc các ngày có {spec['metric_label']}."

    return None


# ---------------------------------------------------------------------------
# 2. Anti-Join / Negation Engine (Zero-Sales, Silent VIP/Customers, Zero-Returns)
# ---------------------------------------------------------------------------
_NEGATION_RE = re.compile(
    r'\b(?:khong ban duoc|chua ban duoc|khong co doanh thu|khong phat sinh don|'
    r'khong co don|khong ban ra|khong mua hang|chua mua hang|khong dat hang|'
    r'khong phat sinh giao dich|khong bi tra hang|khong co tra hang|khong tra hang)\b'
)


def parse_antijoin_query(question):
    """Detect zero-activity / negation queries (`không bán được`, `không mua hàng`, `không trả hàng`)."""
    from .sql_chat import (
        FORBIDDEN_SQL_RE,
        FORECAST_INTENT_RE,
        WRITE_VERBS_RE,
        _canonicalize_natural_question,
        _is_salary_request,
        normalize,
    )

    canonical = _canonicalize_natural_question(question)
    q = normalize(canonical)
    if not q or WRITE_VERBS_RE.search(q) or FORBIDDEN_SQL_RE.search(q) or FORECAST_INTENT_RE.search(q) or _is_salary_request(canonical):
        return None
    if not _NEGATION_RE.search(q):
        return None

    if any(t in q for t in ('san pham', 'mat hang')):
        if any(t in q for t in ('tra hang', 'hoan tra')):
            return {
                'kind': 'antijoin',
                'entity': 'product',
                'neg_target': 'returns',
                'primary_col': 'available_qty',
                'metric_label': 'Sản phẩm không phát sinh trả hàng trong kỳ',
                'grouping_label': 'Theo sản phẩm (chưa có trả hàng)',
                'filter_label': 'Lọc phủ định: số lần trả hàng = 0',
            }
        return {
            'kind': 'antijoin',
            'entity': 'product',
            'neg_target': 'sales',
            'primary_col': 'available_qty',
            'metric_label': 'Sản phẩm không bán được đơn nào trong kỳ',
            'grouping_label': 'Theo sản phẩm (doanh số = 0)',
            'filter_label': 'Lọc phủ định: không phát sinh bán hàng',
        }

    if 'khach hang' in q or 'khach vip' in q or 'khach b2b' in q or 'khach than thiet' in q:
        tier_filter = None
        tier_label = 'tất cả khách hàng định danh'
        if 'vip' in q or 'kim cuong' in q or 'than thiet' in q:
            tier_filter = "c.segment IN ('loyal', 'business')"
            tier_label = 'khách hàng VIP / thân thiết & B2B'
        elif 'b2b' in q or 'doanh nghiep' in q:
            tier_filter = "c.segment = 'business'"
            tier_label = 'khách hàng doanh nghiệp (B2B)'
        elif 'ban le' in q:
            tier_filter = "c.segment = 'retail'"
            tier_label = 'khách hàng bán lẻ'
        return {
            'kind': 'antijoin',
            'entity': 'customer',
            'neg_target': 'orders',
            'tier_filter': tier_filter,
            'tier_label': tier_label,
            'primary_col': 'total_visits',
            'metric_label': f'Danh sách {tier_label} không mua hàng trong kỳ',
            'grouping_label': 'Theo khách hàng định danh (số đơn trong kỳ = 0)',
            'filter_label': f'Phân khúc: {tier_label}; không phát sinh mua hàng trong kỳ',
        }

    return None


def plan_antijoin_sql(question, stamp, where, scope, catalog=None):
    spec = parse_antijoin_query(question)
    if spec is None:
        return None
    from .sql_chat import MAX_ROWS, _channel_intent, _resolve_store_from_text, _top_n_limit, normalize, validate_sql

    q = normalize(question)
    top = _top_n_limit(q)
    lim = top or MAX_ROWS
    channels = _channel_intent(q)
    ch_vals = ', '.join("'" + c + "'" for c in sorted(channels))
    ch_o = ('o.channel = ' + ch_vals if len(channels) == 1 else 'o.channel IN (' + ch_vals + ')') if channels else ''
    resolved_store = _resolve_store_from_text(q, catalog=catalog)

    if spec['entity'] == 'product' and spec['neg_target'] == 'sales':
        if not channels and resolved_store is None:
            dw = (' WHERE ' + where.replace('day', 'dp.day')) if where else ''
            sql = (
                f"WITH active_products AS ("
                f"SELECT dp.product_id, COALESCE(SUM(dp.sold_units), 0) AS sold_u "
                f"FROM dashboard_cache.daily_products dp{dw} GROUP BY dp.product_id) "
                f"SELECT p.id AS product_id, p.name AS product, c.name AS category, "
                f"COALESCE(SUM(b.quantity - b.reserved), 0) AS available_qty "
                f"FROM master.products p JOIN master.categories c ON c.id = p.category_id "
                f"LEFT JOIN active_products ap ON ap.product_id = p.id "
                f"LEFT JOIN inventory.balances b ON b.product_id = p.id "
                f"WHERE COALESCE(ap.sold_u, 0) <= 0 "
                f"GROUP BY p.id, p.name, c.name ORDER BY available_qty DESC, p.id ASC LIMIT {lim}"
            )
            return validate_sql(sql), scope + ' Lọc các sản phẩm không phát sinh lượt bán nào trong kỳ (kèm tồn kho khả dụng hiện tại). Nếu kết quả trống nghĩa là toàn bộ 60 sản phẩm đều có phát sinh bán hàng trong kỳ.'
        conds = []
        if where:
            conds.append(where.replace('day', 'e.occurred_at'))
        if ch_o:
            conds.append(ch_o)
        if resolved_store is not None:
            conds.append(f'o.store_id = {resolved_store[0]}')
        wsql = (' WHERE ' + ' AND '.join('(' + c + ')' for c in conds)) if conds else ''
        ev_j = ' JOIN simulation.events e ON e.id = i.id' if where else ''
        sql = (
            f"WITH active_products AS ("
            f"SELECT DISTINCT ii.product_id FROM sales.invoice_items ii "
            f"JOIN sales.invoices i ON i.id = ii.invoice_id JOIN sales.orders o ON o.id = i.order_id{ev_j}{wsql}) "
            f"SELECT p.id AS product_id, p.name AS product, c.name AS category, "
            f"COALESCE(SUM(b.quantity - b.reserved), 0) AS available_qty "
            f"FROM master.products p JOIN master.categories c ON c.id = p.category_id "
            f"LEFT JOIN active_products ap ON ap.product_id = p.id "
            f"LEFT JOIN inventory.balances b ON b.product_id = p.id "
            f"WHERE ap.product_id IS NULL "
            f"GROUP BY p.id, p.name, c.name ORDER BY available_qty DESC, p.id ASC LIMIT {lim}"
        )
        return validate_sql(sql), scope + ' Lọc các sản phẩm không bán được đơn nào trong phạm vi lọc đã chọn.'

    if spec['entity'] == 'product' and spec['neg_target'] == 'returns':
        conds = []
        if where:
            conds.append(where.replace('day', 'e.occurred_at'))
        if ch_o:
            conds.append(ch_o)
        if resolved_store is not None:
            conds.append(f'o.store_id = {resolved_store[0]}')
        wsql = (' WHERE ' + ' AND '.join('(' + c + ')' for c in conds)) if conds else ''
        ev_j = ' JOIN simulation.events e ON e.id = r.id' if where else ''
        sql = (
            f"WITH returned_products AS ("
            f"SELECT DISTINCT ii.product_id FROM sales.returns r "
            f"JOIN sales.invoice_items ii ON ii.invoice_id = r.invoice_id AND ii.line_no = r.line_no "
            f"JOIN sales.invoices i ON i.id = r.invoice_id JOIN sales.orders o ON o.id = i.order_id{ev_j}{wsql}) "
            f"SELECT p.id AS product_id, p.name AS product, c.name AS category, "
            f"COALESCE(SUM(b.quantity - b.reserved), 0) AS available_qty "
            f"FROM master.products p JOIN master.categories c ON c.id = p.category_id "
            f"LEFT JOIN returned_products rp ON rp.product_id = p.id "
            f"LEFT JOIN inventory.balances b ON b.product_id = p.id "
            f"WHERE rp.product_id IS NULL "
            f"GROUP BY p.id, p.name, c.name ORDER BY available_qty DESC, p.id ASC LIMIT {lim}"
        )
        return validate_sql(sql), scope + ' Lọc các sản phẩm không phát sinh trả hàng trong kỳ.'

    if spec['entity'] == 'customer':
        conds = ['o.customer_id > 0']
        if where:
            conds.append(where.replace('day', 'e.occurred_at'))
        if ch_o:
            conds.append(ch_o)
        if resolved_store is not None:
            conds.append(f'o.store_id = {resolved_store[0]}')
        wsql = ' WHERE ' + ' AND '.join('(' + c + ')' for c in conds)
        ev_j = ' JOIN simulation.events e ON e.id = o.id' if where else ''
        extra_c = f" AND {spec['tier_filter']}" if spec.get('tier_filter') else ''
        sql = (
            f"WITH active_in_period AS ("
            f"SELECT DISTINCT o.customer_id FROM sales.orders o{ev_j}{wsql}) "
            f"SELECT c.id AS customer_id, c.name AS customer, c.segment AS group_name, "
            f"cp.visits AS total_visits, cp.last_purchase "
            f"FROM master.customers c JOIN master.customer_profiles cp ON cp.customer_id = c.id "
            f"LEFT JOIN active_in_period a ON a.customer_id = c.id "
            f"WHERE c.id > 0 AND a.customer_id IS NULL{extra_c} "
            f"ORDER BY cp.visits DESC, c.id ASC LIMIT {lim}"
        )
        return validate_sql(sql), scope + f" Danh sách {spec['tier_label']} không phát sinh đơn mua hàng trong kỳ (xếp ưu tiên theo lịch sử số lượt mua cao nhất, tối đa {lim} khách)."

    return None


# ---------------------------------------------------------------------------
# 3. Top-K Per Group Window Function Engine (`ROW_NUMBER() OVER (PARTITION BY ...)`)
# ---------------------------------------------------------------------------
_PER_GROUP_RE = re.compile(
    r'\b(?:cua|tai|o|trong|theo)\s+(?:tung|moi)\s+(cua hang|chi nhanh|danh muc|nganh hang|kenh|thang)\b'
)
_PER_GROUP_RANK_CUE_RE = re.compile(
    r'\b(?:cao nhat|thap nhat|nhieu nhat|it nhat|ban chay nhat|ban cham nhat|ban e nhat|tot nhat|lon nhat|top\s+\d+)\b'
)


def parse_per_group_rank_query(question):
    """Detect Top-K-per-group questions (`Sản phẩm bán chạy nhất của từng cửa hàng`, `Tháng cao nhất của từng cửa hàng`)."""
    from .sql_chat import (
        COMPARISON_INTENT_RE,
        FORBIDDEN_SQL_RE,
        FORECAST_INTENT_RE,
        MAX_ROWS,
        SHARE_RATIO_INTENT_RE,
        WRITE_VERBS_RE,
        _canonicalize_natural_question,
        _is_salary_request,
        _is_vat_inclusive_request,
        _top_n_limit,
        normalize,
    )

    canonical = _canonicalize_natural_question(question)
    q = normalize(canonical)
    if not q or WRITE_VERBS_RE.search(q) or FORBIDDEN_SQL_RE.search(q) or FORECAST_INTENT_RE.search(q):
        return None
    if COMPARISON_INTENT_RE.search(q) or SHARE_RATIO_INTENT_RE.search(q) or _is_salary_request(canonical) or _is_vat_inclusive_request(canonical):
        return None
    if not _PER_GROUP_RANK_CUE_RE.search(q):
        return None

    m_grp = _PER_GROUP_RE.search(q)
    if not m_grp:
        return None
    grp_tok = m_grp.group(1)
    before_grp = q[:m_grp.start()]
    after_grp = q[m_grp.end():]
    other = (before_grp + ' ' + after_grp).strip()

    if grp_tok in ('cua hang', 'chi nhanh'):
        partition = 'store'
    elif grp_tok in ('danh muc', 'nganh hang'):
        partition = 'category'
    elif grp_tok == 'kenh':
        partition = 'channel'
    elif grp_tok == 'thang':
        partition = 'month'
    else:
        return None

    # Determine ranked item within each partition (must differ from partition!)
    item = None
    if any(t in other for t in ('san pham', 'mat hang')) and partition in ('store', 'category'):
        item = 'product'
    elif 'thang nao' in before_grp or (re.search(r'\bthang\b', before_grp) and partition == 'store'):
        item = 'month'
    elif ('kenh nao' in before_grp or 'kenh ban' in before_grp) and partition == 'store':
        item = 'channel'
    elif ('cua hang nao' in before_grp or 'chi nhanh nao' in before_grp) and partition == 'channel':
        item = 'store'
    elif ('ngay nao' in before_grp) and partition == 'month':
        item = 'day'
    else:
        return None

    # Top K per group (default K = 1; capped at 5 per group so total rows stay compact)
    k = 1
    m_k = re.search(r'\btop\s+(\d+)\b', before_grp)
    if m_k:
        k = int(m_k.group(1))
        if not (1 <= k <= 10):
            raise ValueError('Xếp hạng trong từng nhóm chỉ hỗ trợ từ Top 1 đến Top 10 mỗi nhóm.')

    direction = 'ASC' if any(w in q for w in ('thap nhat', 'it nhat', 'ban cham', 'ban e')) else 'DESC'

    if any(t in q for t in ('ton kho', 'ton kha dung')) and item == 'product' and partition == 'store':
        metric = 'available_qty'
    elif 'loi nhuan gop' in q:
        metric = 'gross_profit'
    elif 'gia von' in q:
        metric = 'cogs'
    elif item == 'product' and any(w in q for w in ('ban chay', 'ban cham', 'ban e', 'so luong', 'ban ra')) and 'doanh thu' not in q:
        metric = 'units_sold'
    else:
        metric = 'net_sales'

    part_vi = {'store': 'từng cửa hàng', 'category': 'từng danh mục', 'channel': 'từng kênh', 'month': 'từng tháng'}[partition]
    item_vi = {'product': 'Sản phẩm', 'month': 'Tháng', 'channel': 'Kênh bán', 'store': 'Cửa hàng', 'day': 'Ngày'}[item]
    m_vi = {'net_sales': 'doanh thu thuần', 'gross_profit': 'lợi nhuận gộp', 'cogs': 'giá vốn', 'units_sold': 'số lượng bán thuần', 'available_qty': 'tồn kho khả dụng'}[metric]
    dir_vi = 'thấp nhất' if direction == 'ASC' else 'cao nhất'

    return {
        'kind': 'per_group_rank',
        'partition': partition,
        'item': item,
        'k': k,
        'direction': direction,
        'metric': metric,
        'primary_col': metric,
        'metric_label': f"Top {k} {item_vi.lower()} có {m_vi} {dir_vi} của {part_vi}",
        'grouping_label': f"Phân vùng theo {part_vi} → Top {k} {item_vi.lower()} theo {m_vi}",
        'filter_label': f"Xếp hạng độc lập trong {part_vi} (ROW_NUMBER PARTITION BY)",
    }


def plan_per_group_rank_sql(question, stamp, where, scope, catalog=None):
    spec = parse_per_group_rank_query(question)
    if spec is None:
        return None
    from .sql_chat import _channel_intent, normalize, validate_sql

    q = normalize(question)
    part = spec['partition']
    item = spec['item']
    k = spec['k']
    direction = spec['direction']
    metric = spec['metric']
    channels = _channel_intent(q)
    ch_vals = ', '.join("'" + c + "'" for c in sorted(channels))
    ch_r = ('r.channel = ' + ch_vals if len(channels) == 1 else 'r.channel IN (' + ch_vals + ')') if channels else ''
    ch_o = ('o.channel = ' + ch_vals if len(channels) == 1 else 'o.channel IN (' + ch_vals + ')') if channels else ''

    # 1. Top K Product per Store
    if part == 'store' and item == 'product':
        if metric == 'available_qty':
            sql = (
                f"WITH ranked AS ("
                f"SELECT s.id AS store_id, s.name AS store, p.name AS product, "
                f"COALESCE(SUM(b.quantity - b.reserved), 0) AS available_qty, COALESCE(SUM(b.value), 0) AS inventory_value, "
                f"ROW_NUMBER() OVER (PARTITION BY s.id ORDER BY COALESCE(SUM(b.quantity - b.reserved), 0) {direction}, p.id ASC) AS rn "
                f"FROM inventory.balances b JOIN master.stores s ON s.id = b.warehouse_id JOIN master.products p ON p.id = b.product_id "
                f"GROUP BY s.id, s.name, p.id, p.name) "
                f"SELECT store, product, available_qty, inventory_value FROM ranked WHERE rn <= {k} ORDER BY store_id ASC, rn ASC"
            )
            return validate_sql(sql), f"Top {k} sản phẩm có tồn kho khả dụng {'thấp nhất' if direction == 'ASC' else 'cao nhất'} tại từng cửa hàng."

        if not where:
            raise ValueError(
                'Để tìm sản phẩm đứng đầu của từng cửa hàng nhanh và chính xác, hãy nêu rõ tháng hoặc quý cụ thể '
                '(ví dụ: "Sản phẩm bán chạy nhất của từng cửa hàng tháng 10/2026").'
            )
        conds = [where.replace('day', 'e.occurred_at')]
        if ch_o:
            conds.append(ch_o)
        wsql = ' WHERE ' + ' AND '.join('(' + c + ')' for c in conds)
        ord_expr = {
            'units_sold': 'SUM(ps.units_sold)',
            'gross_profit': 'SUM(ps.net_sales - ps.cogs)',
            'cogs': 'SUM(ps.cogs)',
        }.get(metric, 'SUM(ps.net_sales)')
        sql = (
            f"WITH prod_store AS ("
            f"SELECT o.store_id, ii.product_id, ii.quantity AS units_sold, ii.net AS net_sales, ii.cost AS cogs "
            f"FROM sales.invoice_items ii JOIN sales.invoices i ON i.id = ii.invoice_id "
            f"JOIN sales.orders o ON o.id = i.order_id JOIN simulation.events e ON e.id = i.id{wsql} "
            f"UNION ALL "
            f"SELECT o.store_id, ii.product_id, -r.quantity AS units_sold, -r.net AS net_sales, -r.cost AS cogs "
            f"FROM sales.returns r JOIN sales.invoice_items ii ON ii.invoice_id = r.invoice_id AND ii.line_no = r.line_no "
            f"JOIN sales.invoices i ON i.id = r.invoice_id JOIN sales.orders o ON o.id = i.order_id "
            f"JOIN simulation.events e ON e.id = r.id{wsql}), "
            f"ranked AS ("
            f"SELECT s.id AS store_id, s.name AS store, p.name AS product, "
            f"COALESCE(SUM(ps.units_sold), 0) AS units_sold, COALESCE(SUM(ps.net_sales), 0) AS net_sales, "
            f"COALESCE(SUM(ps.net_sales - ps.cogs), 0) AS gross_profit, "
            f"ROW_NUMBER() OVER (PARTITION BY s.id ORDER BY {ord_expr} {direction}, p.id ASC) AS rn "
            f"FROM prod_store ps JOIN master.stores s ON s.id = ps.store_id JOIN master.products p ON p.id = ps.product_id "
            f"GROUP BY s.id, s.name, p.id, p.name) "
            f"SELECT store, product, units_sold, net_sales, gross_profit FROM ranked WHERE rn <= {k} ORDER BY store_id ASC, rn ASC"
        )
        return validate_sql(sql), scope + f" {spec['metric_label']} (đã trừ hàng trả, mỗi cửa hàng lấy đúng Top {k})."

    # 2. Top K Month per Store
    if part == 'store' and item == 'month':
        conds = []
        if where:
            conds.append(where.replace('day', 'r.day'))
        if ch_r:
            conds.append(ch_r)
        dw = (' WHERE ' + ' AND '.join('(' + c + ')' for c in conds)) if conds else ''
        ord_expr = 'SUM(r.net_sales - r.cogs)' if metric == 'gross_profit' else ('SUM(r.cogs)' if metric == 'cogs' else 'SUM(r.net_sales)')
        sql = (
            f"WITH ranked AS ("
            f"SELECT s.id AS store_id, s.name AS store, DATE_TRUNC('month', r.day)::date AS month, "
            f"COALESCE(SUM(r.net_sales), 0) AS net_sales, COALESCE(SUM(r.net_sales - r.cogs), 0) AS gross_profit, "
            f"ROW_NUMBER() OVER (PARTITION BY s.id ORDER BY {ord_expr} {direction}, DATE_TRUNC('month', r.day) DESC) AS rn "
            f"FROM dashboard_cache.daily_retail r JOIN master.stores s ON s.id = r.store_id{dw} "
            f"GROUP BY s.id, s.name, DATE_TRUNC('month', r.day)) "
            f"SELECT store, month, net_sales, gross_profit FROM ranked WHERE rn <= {k} ORDER BY store_id ASC, rn ASC"
        )
        return validate_sql(sql), scope + f" {spec['metric_label']} (mỗi cửa hàng 1 tháng nổi bật nhất, không VAT, đã trừ trả hàng)."

    # 3. Top K Channel per Store
    if part == 'store' and item == 'channel':
        dw = (' WHERE ' + where.replace('day', 'r.day')) if where else ''
        ord_expr = 'SUM(r.net_sales - r.cogs)' if metric == 'gross_profit' else 'SUM(r.net_sales)'
        sql = (
            f"WITH ranked AS ("
            f"SELECT s.id AS store_id, s.name AS store, r.channel, "
            f"COALESCE(SUM(r.net_sales), 0) AS net_sales, COALESCE(SUM(r.net_sales - r.cogs), 0) AS gross_profit, "
            f"ROW_NUMBER() OVER (PARTITION BY s.id ORDER BY {ord_expr} {direction}, r.channel ASC) AS rn "
            f"FROM dashboard_cache.daily_retail r JOIN master.stores s ON s.id = r.store_id{dw} "
            f"GROUP BY s.id, s.name, r.channel) "
            f"SELECT store, channel, net_sales, gross_profit FROM ranked WHERE rn <= {k} ORDER BY store_id ASC, rn ASC"
        )
        return validate_sql(sql), scope + f" {spec['metric_label']}."

    # 4. Top K Product per Category
    if part == 'category' and item == 'product':
        dw = (' WHERE ' + where.replace('day', 'dp.day')) if where else ''
        ord_expr = 'SUM(dp.units)' if metric == 'units_sold' else ('SUM(dp.net_sales - dp.cogs)' if metric == 'gross_profit' else 'SUM(dp.net_sales)')
        sql = (
            f"WITH ranked AS ("
            f"SELECT c.id AS category_id, c.name AS category, p.name AS product, "
            f"COALESCE(SUM(dp.units), 0) AS units_sold, COALESCE(SUM(dp.net_sales), 0) AS net_sales, "
            f"COALESCE(SUM(dp.net_sales - dp.cogs), 0) AS gross_profit, "
            f"ROW_NUMBER() OVER (PARTITION BY c.id ORDER BY {ord_expr} {direction}, p.id ASC) AS rn "
            f"FROM dashboard_cache.daily_products dp JOIN master.products p ON p.id = dp.product_id "
            f"JOIN master.categories c ON c.id = p.category_id{dw} "
            f"GROUP BY c.id, c.name, p.id, p.name) "
            f"SELECT category, product, units_sold, net_sales, gross_profit FROM ranked WHERE rn <= {k} ORDER BY category_id ASC, rn ASC"
        )
        return validate_sql(sql), scope + f" {spec['metric_label']} (khớp tổng hợp ngày, đã trừ trả hàng)."

    # 5. Top K Store per Channel
    if part == 'channel' and item == 'store':
        dw = (' WHERE ' + where.replace('day', 'r.day')) if where else ''
        ord_expr = 'SUM(r.net_sales - r.cogs)' if metric == 'gross_profit' else 'SUM(r.net_sales)'
        sql = (
            f"WITH ranked AS ("
            f"SELECT r.channel, s.name AS store, "
            f"COALESCE(SUM(r.net_sales), 0) AS net_sales, COALESCE(SUM(r.net_sales - r.cogs), 0) AS gross_profit, "
            f"ROW_NUMBER() OVER (PARTITION BY r.channel ORDER BY {ord_expr} {direction}, s.id ASC) AS rn "
            f"FROM dashboard_cache.daily_retail r JOIN master.stores s ON s.id = r.store_id{dw} "
            f"GROUP BY r.channel, s.id, s.name) "
            f"SELECT channel, store, net_sales, gross_profit FROM ranked WHERE rn <= {k} ORDER BY channel ASC, rn ASC"
        )
        return validate_sql(sql), scope + f" {spec['metric_label']}."

    # 6. Top K Day per Month
    if part == 'month' and item == 'day':
        conds = []
        if where:
            conds.append(where.replace('day', 'r.day'))
        if ch_r:
            conds.append(ch_r)
        dw = (' WHERE ' + ' AND '.join('(' + c + ')' for c in conds)) if conds else ''
        ord_expr = 'SUM(r.net_sales - r.cogs)' if metric == 'gross_profit' else 'SUM(r.net_sales)'
        sql = (
            f"WITH ranked AS ("
            f"SELECT DATE_TRUNC('month', r.day)::date AS month, r.day, "
            f"COALESCE(SUM(r.net_sales), 0) AS net_sales, COALESCE(SUM(r.net_sales - r.cogs), 0) AS gross_profit, "
            f"ROW_NUMBER() OVER (PARTITION BY DATE_TRUNC('month', r.day) ORDER BY {ord_expr} {direction}, r.day DESC) AS rn "
            f"FROM dashboard_cache.daily_retail r{dw} "
            f"GROUP BY DATE_TRUNC('month', r.day), r.day) "
            f"SELECT month, day, net_sales, gross_profit FROM ranked WHERE rn <= {k} ORDER BY month DESC, rn ASC"
        )
        return validate_sql(sql), scope + f" {spec['metric_label']}."

    return None


# ---------------------------------------------------------------------------
# 4. Day-of-Week (`EXTRACT(DOW)`) & Weekend vs Weekday Engine
# ---------------------------------------------------------------------------
def parse_dow_query(question):
    """Detect day-of-week (`theo thứ trong tuần`) and Weekend vs Weekday (`cuối tuần hay ngày thường`) queries."""
    from .sql_chat import (
        FORBIDDEN_SQL_RE,
        FORECAST_INTENT_RE,
        WRITE_VERBS_RE,
        _canonicalize_natural_question,
        _is_order_count_intent,
        _is_salary_request,
        _is_vat_inclusive_request,
        normalize,
    )

    canonical = _canonicalize_natural_question(question)
    q = normalize(canonical)
    if not q or WRITE_VERBS_RE.search(q) or FORBIDDEN_SQL_RE.search(q) or FORECAST_INTENT_RE.search(q):
        return None
    if _is_salary_request(canonical) or _is_vat_inclusive_request(canonical):
        return None

    is_wknd_vs_wkdy = (
        ('cuoi tuan' in q and ('ngay thuong' in q or 'trong tuan' in q))
        or ('cuoi tuan' in q and any(w in q for w in ('hay ', 'so voi', 'so sanh', 'ban chay hon', 'cao hon', 'nhieu hon')))
    )
    is_by_dow = any(t in q for t in (
        'theo thu trong tuan', 'theo tung thu', 'tung thu trong tuan', 'thu trong tuan',
        'thu may ban chay', 'thu may doanh thu', 'thu nao ban chay', 'thu nao doanh thu',
        'cac ngay trong tuan',
    ))
    if not (is_wknd_vs_wkdy or is_by_dow):
        return None

    if _is_order_count_intent(q):
        metric = 'orders'
        primary_col = 'avg_daily_orders'
        m_vi = 'Số đơn hàng'
    elif 'loi nhuan gop' in q:
        metric = 'gross_profit'
        primary_col = 'avg_daily_profit'
        m_vi = 'Lợi nhuận gộp'
    else:
        metric = 'net_sales'
        primary_col = 'avg_daily_sales'
        m_vi = 'Doanh thu thuần'

    if is_wknd_vs_wkdy:
        return {
            'kind': 'dow',
            'mode': 'weekend_vs_weekday',
            'metric': metric,
            'primary_col': primary_col,
            'metric_label': f'So sánh {m_vi.lower()} Cuối tuần (T7–CN) vs Ngày thường (T2–T6)',
            'grouping_label': 'Cuối tuần vs Ngày thường (kèm bình quân/ngày)',
            'filter_label': 'Phân tách Thứ 7–Chủ nhật so với Thứ 2–Thứ 6',
        }
    return {
        'kind': 'dow',
        'mode': 'by_dow',
        'metric': metric,
        'primary_col': primary_col,
        'metric_label': f'{m_vi} theo từng thứ trong tuần (kèm bình quân/ngày)',
        'grouping_label': 'Theo thứ trong tuần (Thứ 2 → Chủ nhật)',
        'filter_label': 'Nhóm theo ngày trong tuần (EXTRACT DOW)',
    }


def plan_dow_sql(question, stamp, where, scope, catalog=None):
    spec = parse_dow_query(question)
    if spec is None:
        return None
    from .sql_chat import _channel_intent, _resolve_store_from_text, normalize, validate_sql

    q = normalize(question)
    channels = _channel_intent(q)
    ch_vals = ', '.join("'" + c + "'" for c in sorted(channels))
    ch_r = ('r.channel = ' + ch_vals if len(channels) == 1 else 'r.channel IN (' + ch_vals + ')') if channels else ''
    ch_o = ('o.channel = ' + ch_vals if len(channels) == 1 else 'o.channel IN (' + ch_vals + ')') if channels else ''
    resolved_store = _resolve_store_from_text(q, catalog=catalog)

    if spec['metric'] == 'orders':
        conds = []
        if where:
            conds.append(where.replace('day', 'e.occurred_at'))
        if ch_o:
            conds.append(ch_o)
        if resolved_store is not None:
            conds.append(f'o.store_id = {resolved_store[0]}')
        wsql = (' WHERE ' + ' AND '.join('(' + c + ')' for c in conds)) if conds else ''
        if spec['mode'] == 'weekend_vs_weekday':
            sql = (
                f"WITH daily AS ("
                f"SELECT e.occurred_at::date AS day, COUNT(*) AS orders "
                f"FROM sales.orders o JOIN simulation.events e ON e.id = o.id{wsql} "
                f"GROUP BY e.occurred_at::date) "
                f"SELECT CASE WHEN CAST(EXTRACT(DOW FROM day) AS INT) IN (0, 6) THEN 'Cuối tuần (T7–CN)' ELSE 'Ngày thường (T2–T6)' END AS day_type, "
                f"COUNT(*) AS days_count, COALESCE(SUM(orders), 0) AS orders, "
                f"ROUND(COALESCE(SUM(orders), 0) * 1.0 / NULLIF(COUNT(*), 0), 1) AS avg_daily_orders "
                f"FROM daily GROUP BY CASE WHEN CAST(EXTRACT(DOW FROM day) AS INT) IN (0, 6) THEN 'Cuối tuần (T7–CN)' ELSE 'Ngày thường (T2–T6)' END "
                f"ORDER BY avg_daily_orders DESC"
            )
            return validate_sql(sql), scope + ' So sánh tổng số đơn hàng và số đơn bình quân/ngày giữa Cuối tuần (T7–CN) và Ngày thường (T2–T6).'
        sql = (
            f"WITH daily AS ("
            f"SELECT e.occurred_at::date AS day, COUNT(*) AS orders "
            f"FROM sales.orders o JOIN simulation.events e ON e.id = o.id{wsql} "
            f"GROUP BY e.occurred_at::date), "
            f"dow_agg AS ("
            f"SELECT CAST(EXTRACT(DOW FROM day) AS INT) AS dow_num, COUNT(*) AS days_count, "
            f"COALESCE(SUM(orders), 0) AS orders, ROUND(COALESCE(SUM(orders), 0) * 1.0 / NULLIF(COUNT(*), 0), 1) AS avg_daily_orders "
            f"FROM daily GROUP BY CAST(EXTRACT(DOW FROM day) AS INT)) "
            f"SELECT CASE dow_num WHEN 1 THEN 'Thứ 2' WHEN 2 THEN 'Thứ 3' WHEN 3 THEN 'Thứ 4' WHEN 4 THEN 'Thứ 5' "
            f"WHEN 5 THEN 'Thứ 6' WHEN 6 THEN 'Thứ 7' ELSE 'Chủ nhật' END AS day_of_week, "
            f"days_count, orders, avg_daily_orders "
            f"FROM dow_agg ORDER BY avg_daily_orders DESC"
        )
        return validate_sql(sql), scope + ' Phân tích số đơn hàng và số đơn bình quân/ngày theo từng thứ trong tuần.'

    # Revenue or Gross profit from fast dashboard_cache.daily_retail
    conds = []
    if where:
        conds.append(where.replace('day', 'r.day'))
    if ch_r:
        conds.append(ch_r)
    if resolved_store is not None:
        conds.append(f'r.store_id = {resolved_store[0]}')
    dw = (' WHERE ' + ' AND '.join('(' + c + ')' for c in conds)) if conds else ''

    if spec['mode'] == 'weekend_vs_weekday':
        sql = (
            f"WITH daily AS ("
            f"SELECT r.day, COALESCE(SUM(r.net_sales), 0) AS net_sales, COALESCE(SUM(r.net_sales - r.cogs), 0) AS gross_profit "
            f"FROM dashboard_cache.daily_retail r{dw} GROUP BY r.day) "
            f"SELECT CASE WHEN CAST(EXTRACT(DOW FROM day) AS INT) IN (0, 6) THEN 'Cuối tuần (T7–CN)' ELSE 'Ngày thường (T2–T6)' END AS day_type, "
            f"COUNT(*) AS days_count, COALESCE(SUM(net_sales), 0) AS net_sales, "
            f"ROUND(COALESCE(SUM(net_sales), 0) * 1.0 / NULLIF(COUNT(*), 0), 0) AS avg_daily_sales, "
            f"COALESCE(SUM(gross_profit), 0) AS gross_profit, "
            f"ROUND(COALESCE(SUM(gross_profit), 0) * 1.0 / NULLIF(COUNT(*), 0), 0) AS avg_daily_profit "
            f"FROM daily GROUP BY CASE WHEN CAST(EXTRACT(DOW FROM day) AS INT) IN (0, 6) THEN 'Cuối tuần (T7–CN)' ELSE 'Ngày thường (T2–T6)' END "
            f"ORDER BY {spec['primary_col']} DESC"
        )
        return validate_sql(sql), scope + ' So sánh tổng và bình quân mỗi ngày giữa Cuối tuần (T7–CN) và Ngày thường (T2–T6) để đánh giá công bằng dù số ngày khác nhau (không VAT, đã trừ trả hàng).'

    sql = (
        f"WITH daily AS ("
        f"SELECT r.day, COALESCE(SUM(r.net_sales), 0) AS net_sales, COALESCE(SUM(r.net_sales - r.cogs), 0) AS gross_profit "
        f"FROM dashboard_cache.daily_retail r{dw} GROUP BY r.day), "
        f"dow_agg AS ("
        f"SELECT CAST(EXTRACT(DOW FROM day) AS INT) AS dow_num, COUNT(*) AS days_count, "
        f"COALESCE(SUM(net_sales), 0) AS net_sales, ROUND(COALESCE(SUM(net_sales), 0) * 1.0 / NULLIF(COUNT(*), 0), 0) AS avg_daily_sales, "
        f"COALESCE(SUM(gross_profit), 0) AS gross_profit, ROUND(COALESCE(SUM(gross_profit), 0) * 1.0 / NULLIF(COUNT(*), 0), 0) AS avg_daily_profit "
        f"FROM daily GROUP BY CAST(EXTRACT(DOW FROM day) AS INT)) "
        f"SELECT CASE dow_num WHEN 1 THEN 'Thứ 2' WHEN 2 THEN 'Thứ 3' WHEN 3 THEN 'Thứ 4' WHEN 4 THEN 'Thứ 5' "
        f"WHEN 5 THEN 'Thứ 6' WHEN 6 THEN 'Thứ 7' ELSE 'Chủ nhật' END AS day_of_week, "
        f"days_count, net_sales, avg_daily_sales, gross_profit, avg_daily_profit "
        f"FROM dow_agg ORDER BY {spec['primary_col']} DESC"
    )
    return validate_sql(sql), scope + ' Phân tích doanh thu thuần, lợi nhuận gộp và bình quân/ngày theo từng thứ trong tuần (không VAT, đã trừ trả hàng).'


# ---------------------------------------------------------------------------
# 5. Cross-Domain Ratio Engine (Shrinkage Rate, Expense/Rev Ratio, Repeat Rate, Stockout Rate)
# ---------------------------------------------------------------------------
def parse_cross_ratio_query(question):
    """Detect cross-domain percentage ratios that require joining two distinct business domains."""
    from .sql_chat import (
        FORBIDDEN_SQL_RE,
        FORECAST_INTENT_RE,
        WRITE_VERBS_RE,
        _canonicalize_natural_question,
        _is_salary_request,
        _store_group_intent,
        normalize,
    )

    canonical = _canonicalize_natural_question(question)
    q = normalize(canonical)
    if not q or WRITE_VERBS_RE.search(q) or FORBIDDEN_SQL_RE.search(q) or FORECAST_INTENT_RE.search(q):
        return None
    if _is_salary_request(canonical):
        return None

    has_ratio = any(t in q for t in ('ty le', 'ty trong', 'phan tram', 'bao nhieu %', 'chiem bao nhieu')) or '%' in q
    if not has_ratio:
        return None

    # 5a. Shrinkage Rate = shrink_loss / net_sales
    if any(t in q for t in ('hao hut', 'that thoat', 'huy hang', 'dieu chinh kho')):
        by_store = _store_group_intent(q) or 'cua hang' in q or 'chi nhanh' in q
        return {
            'kind': 'cross_ratio',
            'ratio_type': 'shrink_rate',
            'by_store': by_store,
            'primary_col': 'shrink_rate_pct',
            'metric_label': 'Tỷ lệ hao hụt kho trên doanh thu thuần (%)',
            'grouping_label': 'Theo cửa hàng' if by_store else 'Toàn chuỗi',
            'filter_label': 'Công thức: Giá trị hao hụt kho / Doanh thu thuần × 100%',
        }

    # 5b. Operating Expense Ratio = opex / net_sales
    if any(t in q for t in ('chi phi van hanh', 'chi phi hoat dong', 'chi phi')) and 'doanh thu' in q:
        by_store = _store_group_intent(q) or 'cua hang' in q or 'chi nhanh' in q
        return {
            'kind': 'cross_ratio',
            'ratio_type': 'expense_ratio',
            'by_store': by_store,
            'primary_col': 'expense_ratio_pct',
            'metric_label': 'Tỷ lệ chi phí hoạt động trên doanh thu thuần (%)',
            'grouping_label': 'Theo cửa hàng' if by_store else 'Toàn chuỗi (khớp sổ cái)',
            'filter_label': 'Công thức: Chi phí hoạt động / Doanh thu thuần × 100%',
        }

    # 5c. Repeat / Returning Customer Rate
    if any(t in q for t in ('khach hang quay lai', 'khach quay lai', 'mua lap lai', 'quay lai mua', 'giu chan khach', 'retention')):
        by_store = _store_group_intent(q) or 'cua hang' in q or 'chi nhanh' in q
        return {
            'kind': 'cross_ratio',
            'ratio_type': 'repeat_rate',
            'by_store': by_store,
            'primary_col': 'repeat_rate_pct',
            'metric_label': 'Tỷ lệ khách hàng quay lại & mua lặp lại (%)',
            'grouping_label': 'Theo cửa hàng' if by_store else 'Toàn chuỗi (khách định danh)',
            'filter_label': 'Phân tách khách từng mua trước kỳ và khách mua ≥ 2 đơn trong kỳ',
        }

    # 5d. Stockout / Lost-Demand Order Rate
    if any(t in q for t in ('thieu hang', 'dut ke', 'mat don')):
        by_store = _store_group_intent(q) or 'cua hang' in q or 'chi nhanh' in q
        return {
            'kind': 'cross_ratio',
            'ratio_type': 'stockout_rate',
            'by_store': by_store,
            'primary_col': 'stockout_rate_pct',
            'metric_label': 'Tỷ lệ đơn hàng bị ảnh hưởng thiếu hàng / đứt kệ (%)',
            'grouping_label': 'Theo cửa hàng' if by_store else 'Toàn chuỗi',
            'filter_label': 'Công thức: Số đơn thiếu hàng / Tổng số đơn phát sinh × 100%',
        }

    return None


def plan_cross_ratio_sql(question, stamp, where, scope, catalog=None):
    spec = parse_cross_ratio_query(question)
    if spec is None:
        return None
    from .sql_chat import _channel_intent, _ranking_direction, _resolve_store_from_text, _top_n_limit, normalize, validate_sql

    q = normalize(question)
    top = _top_n_limit(q)
    limit_sql = f' LIMIT {top}' if top is not None else ''
    direction = _ranking_direction(q)
    resolved_store = _resolve_store_from_text(q, catalog=catalog) if not spec['by_store'] else None
    rt = spec['ratio_type']

    if rt == 'shrink_rate':
        r_conds = []
        a_conds = []
        if where:
            r_conds.append(where.replace('day', 'r.day'))
            a_conds.append(where.replace('day', 'e.occurred_at'))
        if resolved_store is not None:
            r_conds.append(f'r.store_id = {resolved_store[0]}')
            a_conds.append(f'a.warehouse_id = {resolved_store[0]}')
        rw = (' WHERE ' + ' AND '.join('(' + c + ')' for c in r_conds)) if r_conds else ''
        aw = (' WHERE ' + ' AND '.join('(' + c + ')' for c in a_conds)) if a_conds else ''
        ev_a = ' JOIN simulation.events e ON e.id = a.id' if where else ''
        if spec['by_store'] and resolved_store is None:
            sql = (
                f"WITH rev AS (SELECT r.store_id, COALESCE(SUM(r.net_sales), 0) AS net_sales FROM dashboard_cache.daily_retail r{rw} GROUP BY r.store_id), "
                f"shr AS (SELECT a.warehouse_id AS store_id, COALESCE(SUM(ABS(a.value)), 0) AS shrink_loss FROM inventory.adjustments a{ev_a}{aw} GROUP BY a.warehouse_id) "
                f"SELECT s.name AS store, COALESCE(rv.net_sales, 0) AS net_sales, COALESCE(sh.shrink_loss, 0) AS shrink_loss, "
                f"ROUND(COALESCE(sh.shrink_loss, 0) * 100.0 / NULLIF(rv.net_sales, 0), 2) AS shrink_rate_pct "
                f"FROM master.stores s LEFT JOIN rev rv ON rv.store_id = s.id LEFT JOIN shr sh ON sh.store_id = s.id "
                f"ORDER BY shrink_rate_pct {direction}, s.id ASC{limit_sql}"
            )
        else:
            sql = (
                f"WITH rev AS (SELECT COALESCE(SUM(r.net_sales), 0) AS net_sales FROM dashboard_cache.daily_retail r{rw}), "
                f"shr AS (SELECT COALESCE(SUM(ABS(a.value)), 0) AS shrink_loss FROM inventory.adjustments a{ev_a}{aw}) "
                f"SELECT rev.net_sales, shr.shrink_loss, "
                f"ROUND(shr.shrink_loss * 100.0 / NULLIF(rev.net_sales, 0), 2) AS shrink_rate_pct "
                f"FROM rev CROSS JOIN shr"
            )
        return validate_sql(sql), scope + ' Tỷ lệ hao hụt kho (%) = Giá trị điều chỉnh/hao hụt kho (inventory.adjustments) / Doanh thu thuần (chưa VAT).'

    if rt == 'expense_ratio':
        if spec['by_store'] or resolved_store is not None:
            r_conds, e_conds = [], []
            if where:
                r_conds.append(where.replace('day', 'r.day'))
                e_conds.append(where.replace('day', 'e.occurred_at'))
            if resolved_store is not None:
                r_conds.append(f'r.store_id = {resolved_store[0]}')
                e_conds.append(f'fe.store_id = {resolved_store[0]}')
            rw = (' WHERE ' + ' AND '.join('(' + c + ')' for c in r_conds)) if r_conds else ''
            ew = (' WHERE ' + ' AND '.join('(' + c + ')' for c in e_conds)) if e_conds else ''
            ev_e = ' JOIN simulation.events e ON e.id = fe.id' if where else ''
            st_w = f' WHERE s.id = {resolved_store[0]}' if resolved_store is not None else ''
            sql = (
                f"WITH rev AS (SELECT r.store_id, COALESCE(SUM(r.net_sales), 0) AS net_sales FROM dashboard_cache.daily_retail r{rw} GROUP BY r.store_id), "
                f"exp AS (SELECT fe.store_id, COALESCE(SUM(fe.amount), 0) AS expenses FROM finance.expenses fe{ev_e}{ew} GROUP BY fe.store_id) "
                f"SELECT s.name AS store, COALESCE(rv.net_sales, 0) AS net_sales, COALESCE(ex.expenses, 0) AS expenses, "
                f"ROUND(COALESCE(ex.expenses, 0) * 100.0 / NULLIF(rv.net_sales, 0), 2) AS expense_ratio_pct "
                f"FROM master.stores s LEFT JOIN rev rv ON rv.store_id = s.id LEFT JOIN exp ex ON ex.store_id = s.id{st_w} "
                f"ORDER BY expense_ratio_pct {direction}, s.id ASC{limit_sql}"
            )
            return validate_sql(sql), scope + ' Tỷ lệ chi phí hoạt động trực tiếp tại cửa hàng (finance.expenses) trên doanh thu thuần (không gồm chi phí chung toàn chuỗi).'
        dw = (' WHERE ' + where.replace('day', 'r.day')) if where else ''
        sql = (
            f"WITH gl AS ("
            f"SELECT COALESCE(SUM(r.credit - r.debit) FILTER(WHERE r.account_code IN ('SALES', 'RETURNS')), 0) AS net_sales, "
            f"COALESCE(SUM(r.debit - r.credit) FILTER(WHERE r.account_category = 'EXPENSE' AND r.account_code <> 'COGS'), 0) AS expenses "
            f"FROM dashboard_cache.daily_account_activity r{dw}) "
            f"SELECT net_sales, expenses, ROUND(expenses * 100.0 / NULLIF(net_sales, 0), 2) AS expense_ratio_pct FROM gl"
        )
        return validate_sql(sql), scope + ' Tỷ lệ tổng chi phí hoạt động (không gồm giá vốn COGS) trên doanh thu thuần, khớp 100% với Sổ cái kế toán.'

    if rt == 'repeat_rate':
        dates = re.findall(r"DATE '(\d{4}-\d{2}-\d{2})'", where or '')
        start_lit = dates[0] if dates else None
        o_conds = ['o.customer_id > 0']
        if where:
            o_conds.append(where.replace('day', 'e.occurred_at'))
        if resolved_store is not None:
            o_conds.append(f'o.store_id = {resolved_store[0]}')
        ow = ' WHERE ' + ' AND '.join('(' + c + ')' for c in o_conds)
        ev_o = ' JOIN simulation.events e ON e.id = o.id' if where else ''
        ret_cond = (f"cp.joined_on < DATE '{start_lit}' OR c.orders_in_period >= 2") if start_lit else 'c.orders_in_period >= 2'
        new_cond = (f"cp.joined_on >= DATE '{start_lit}' AND c.orders_in_period = 1") if start_lit else 'c.orders_in_period = 1'
        if spec['by_store'] and resolved_store is None:
            sql = (
                f"WITH cur_cust AS ("
                f"SELECT o.store_id, o.customer_id, COUNT(*) AS orders_in_period "
                f"FROM sales.orders o{ev_o}{ow} GROUP BY o.store_id, o.customer_id) "
                f"SELECT s.name AS store, COUNT(*) AS active_customers, "
                f"COUNT(*) FILTER(WHERE {ret_cond}) AS returning_customers, "
                f"COUNT(*) FILTER(WHERE c.orders_in_period >= 2) AS multi_order_customers, "
                f"ROUND(COUNT(*) FILTER(WHERE {ret_cond}) * 100.0 / NULLIF(COUNT(*), 0), 2) AS repeat_rate_pct, "
                f"ROUND(COUNT(*) FILTER(WHERE c.orders_in_period >= 2) * 100.0 / NULLIF(COUNT(*), 0), 2) AS repeat_in_period_pct "
                f"FROM cur_cust c JOIN master.customer_profiles cp ON cp.customer_id = c.customer_id "
                f"JOIN master.stores s ON s.id = c.store_id "
                f"GROUP BY s.id, s.name ORDER BY repeat_in_period_pct {direction}, s.id ASC{limit_sql}"
            )
        else:
            sql = (
                f"WITH cur_cust AS ("
                f"SELECT o.customer_id, COUNT(*) AS orders_in_period "
                f"FROM sales.orders o{ev_o}{ow} GROUP BY o.customer_id) "
                f"SELECT COUNT(*) AS active_customers, "
                f"COUNT(*) FILTER(WHERE {ret_cond}) AS returning_customers, "
                f"COUNT(*) FILTER(WHERE {new_cond}) AS new_customers, "
                f"COUNT(*) FILTER(WHERE c.orders_in_period >= 2) AS multi_order_customers, "
                f"ROUND(COUNT(*) FILTER(WHERE {ret_cond}) * 100.0 / NULLIF(COUNT(*), 0), 2) AS repeat_rate_pct, "
                f"ROUND(COUNT(*) FILTER(WHERE c.orders_in_period >= 2) * 100.0 / NULLIF(COUNT(*), 0), 2) AS repeat_in_period_pct "
                f"FROM cur_cust c JOIN master.customer_profiles cp ON cp.customer_id = c.customer_id"
            )
        return validate_sql(sql), scope + ' Thống kê khách định danh mua trong kỳ: khách quay lại (đã từng mua trước kỳ hoặc ≥ 2 đơn trong kỳ) và tỷ lệ mua lặp lại ≥ 2 đơn ngay trong kỳ.'

    if rt == 'stockout_rate':
        o_conds = []
        if where:
            o_conds.append(where.replace('day', 'e.occurred_at'))
        channels = _channel_intent(q)
        if channels:
            vals = ', '.join("'" + c + "'" for c in sorted(channels))
            o_conds.append('o.channel = ' + vals if len(channels) == 1 else 'o.channel IN (' + vals + ')')
        if resolved_store is not None:
            o_conds.append(f'o.store_id = {resolved_store[0]}')
        ow = (' WHERE ' + ' AND '.join('(' + c + ')' for c in o_conds)) if o_conds else ''
        ev_o = ' JOIN simulation.events e ON e.id = o.id' if where else ''
        if spec['by_store'] and resolved_store is None:
            sql = (
                f"WITH ord AS (SELECT o.store_id, COUNT(*) AS orders FROM sales.orders o{ev_o}{ow} GROUP BY o.store_id), "
                f"ld AS (SELECT o.store_id, COUNT(DISTINCT l.order_id) AS affected_orders FROM sales.lost_demand l JOIN sales.orders o ON o.id = l.order_id{ev_o}{ow} GROUP BY o.store_id) "
                f"SELECT s.name AS store, COALESCE(ord.orders, 0) AS orders, COALESCE(ld.affected_orders, 0) AS affected_orders, "
                f"ROUND(COALESCE(ld.affected_orders, 0) * 100.0 / NULLIF(ord.orders, 0), 2) AS stockout_rate_pct "
                f"FROM master.stores s LEFT JOIN ord ON ord.store_id = s.id LEFT JOIN ld ON ld.store_id = s.id "
                f"ORDER BY stockout_rate_pct {direction}, s.id ASC{limit_sql}"
            )
        else:
            sql = (
                f"WITH ord AS (SELECT COUNT(*) AS orders FROM sales.orders o{ev_o}{ow}), "
                f"ld AS (SELECT COUNT(DISTINCT l.order_id) AS affected_orders FROM sales.lost_demand l JOIN sales.orders o ON o.id = l.order_id{ev_o}{ow}) "
                f"SELECT ord.orders, ld.affected_orders, "
                f"ROUND(ld.affected_orders * 100.0 / NULLIF(ord.orders, 0), 2) AS stockout_rate_pct "
                f"FROM ord CROSS JOIN ld"
            )
        return validate_sql(sql), scope + ' Tỷ lệ đơn hàng bị ảnh hưởng thiếu hàng / đứt kệ (sales.lost_demand) trên tổng số đơn phát sinh.'

    return None


# ---------------------------------------------------------------------------
# 6. Multi-Metric Scorecard Engine (2+ Distinct Metrics in One Query)
# ---------------------------------------------------------------------------
def parse_multi_metric_query(question):
    """Detect questions requesting >= 2 distinct core business metrics side-by-side."""
    from .sql_chat import (
        COMPARISON_INTENT_RE,
        FORBIDDEN_SQL_RE,
        FORECAST_INTENT_RE,
        WRITE_VERBS_RE,
        _canonicalize_natural_question,
        _is_aov_intent,
        _is_available_inventory_intent,
        _is_order_count_intent,
        _is_salary_request,
        _is_vat_inclusive_request,
        normalize,
    )

    canonical = _canonicalize_natural_question(question)
    q = normalize(canonical)
    if not q or WRITE_VERBS_RE.search(q) or FORBIDDEN_SQL_RE.search(q) or FORECAST_INTENT_RE.search(q):
        return None
    if COMPARISON_INTENT_RE.search(q) or _is_salary_request(canonical) or _is_vat_inclusive_request(canonical):
        return None
    from .semantic_planner import parse_nested_entity_query
    try:
        if parse_nested_entity_query(question) is not None:
            return None
    except ValueError:
        return None
    # P&L, liquidity, HR, and inventory queries already have dedicated multi-column handlers
    if any(t in q for t in ('lai lo', 'loi nhuan truoc thue', 'loi nhuan rong', 'chi phi hoat dong', 'nhan vien', 'nhan su', 'can doi ke toan', 'luu chuyen tien')):
        return None
    if _is_available_inventory_intent(q):
        return None
    # Skip if share/ratio is requested WITHOUT explicitly combining another distinct metric (e.g. "biên lợi nhuận gộp" alone)
    if any(t in q for t in ('ty trong', 'phan tram')):
        return None

    metrics = []
    if any(t in q for t in ('doanh thu', 'doanh so')):
        metrics.append('net_sales')
    if 'gia von' in q:
        metrics.append('cogs')
    if 'loi nhuan gop' in q:
        metrics.append('gross_profit')
    if 'bien loi nhuan' in q:
        metrics.append('gross_margin_pct')
    if _is_order_count_intent(q) or 'so don hang' in q:
        metrics.append('orders')
    if _is_aov_intent(q):
        metrics.append('avg_order_value')
    if 'tra hang' in q or 'hoan tra' in q:
        metrics.append('return_net')
    if any(t in q for t in ('so luong ban', 'san luong')):
        metrics.append('units_sold')

    # Must request >= 2 truly distinct metrics (note: "biên lợi nhuận gộp" contains "lợi nhuận gộp", so dedupe!)
    if 'bien loi nhuan gop' in q and 'gross_profit' in metrics and q.count('loi nhuan gop') == q.count('bien loi nhuan gop'):
        metrics.remove('gross_profit')
    if len(metrics) < 2:
        return None
    # Product handler in extended_sql already returns (units_sold, net_sales, gross_profit) with exact returns deduction
    if set(metrics).issubset({'net_sales', 'gross_profit', 'units_sold'}) and any(t in q for t in ('san pham', 'mat hang')) and not any(t in q for t in ('danh muc', 'nganh hang', 'nhom hang')):
        return None

    labels = {
        'net_sales': 'Doanh thu thuần',
        'cogs': 'Giá vốn',
        'gross_profit': 'Lợi nhuận gộp',
        'gross_margin_pct': 'Biên LN gộp (%)',
        'orders': 'Số đơn hàng',
        'avg_order_value': 'Giá trị đơn TB (AOV)',
        'return_net': 'Trả hàng',
        'units_sold': 'Số lượng bán',
    }
    return {
        'kind': 'multi_metric',
        'metrics': metrics,
        'primary_col': metrics[0],
        'metric_label': 'Tổng hợp đa chỉ tiêu: ' + ' · '.join(labels[m] for m in metrics),
        'grouping_label': 'Bảng đa chỉ tiêu hợp nhất',
        'filter_label': f'Gồm {len(metrics)} chỉ tiêu trong cùng một bảng',
    }


def plan_multi_metric_sql(question, stamp, where, scope, catalog=None):
    spec = parse_multi_metric_query(question)
    if spec is None:
        return None
    from .sql_chat import (
        _channel_group_intent,
        _channel_intent,
        _day_group_intent,
        _month_group_intent,
        _ranking_direction,
        _resolve_store_from_text,
        _store_group_intent,
        _top_n_limit,
        normalize,
        validate_sql,
    )

    q = normalize(question)
    metrics = spec['metrics']
    top = _top_n_limit(q)
    limit_sql = f' LIMIT {top}' if top is not None else ''
    direction = _ranking_direction(q)
    channels = _channel_intent(q)
    ch_vals = ', '.join("'" + c + "'" for c in sorted(channels))
    ch_r = ('r.channel = ' + ch_vals if len(channels) == 1 else 'r.channel IN (' + ch_vals + ')') if channels else ''
    ch_o = ('o.channel = ' + ch_vals if len(channels) == 1 else 'o.channel IN (' + ch_vals + ')') if channels else ''
    resolved_store = _resolve_store_from_text(q, catalog=catalog)

    from .semantic_planner import _resolve_category_from_text
    matched_cat = _resolve_category_from_text(q, catalog)
    g_store = _store_group_intent(q) and resolved_store is None
    g_chan = _channel_group_intent(q)
    g_month = _month_group_intent(q)
    g_day = _day_group_intent(q)
    g_cat = any(t in q for t in ('danh muc', 'nganh hang', 'nhom hang', 'nhom san pham')) or matched_cat is not None
    g_prod = ('san pham' in q or 'mat hang' in q) and (matched_cat is not None or not g_cat)

    # Product / Category multi-metric from fast daily_products when no orders/returns/store/channel split needed
    if (g_prod or g_cat) and not any(m in metrics for m in ('orders', 'avg_order_value', 'return_net')) and not channels and resolved_store is None:
        dp_conds = []
        if where:
            dp_conds.append(where.replace('day', 'dp.day'))
        if matched_cat is not None:
            dp_conds.append(f'p.category_id = {matched_cat[0]}')
        dw = (' WHERE ' + ' AND '.join('(' + c + ')' for c in dp_conds)) if dp_conds else ''
        sel = []
        if 'units_sold' in metrics:
            sel.append('COALESCE(SUM(dp.units), 0) AS units_sold')
        if 'net_sales' in metrics:
            sel.append('COALESCE(SUM(dp.net_sales), 0) AS net_sales')
        if 'cogs' in metrics:
            sel.append('COALESCE(SUM(dp.cogs), 0) AS cogs')
        if 'gross_profit' in metrics:
            sel.append('COALESCE(SUM(dp.net_sales - dp.cogs), 0) AS gross_profit')
        if 'gross_margin_pct' in metrics:
            sel.append('ROUND(COALESCE(SUM(dp.net_sales - dp.cogs), 0) * 100.0 / NULLIF(SUM(dp.net_sales), 0), 2) AS gross_margin_pct')
        ord_col = metrics[0]
        if g_prod:
            sql = (
                f"SELECT p.name AS product, {', '.join(sel)} "
                f"FROM dashboard_cache.daily_products dp JOIN master.products p ON p.id = dp.product_id{dw} "
                f"GROUP BY p.id, p.name ORDER BY {ord_col} {direction}{limit_sql}"
            )
        else:
            sql = (
                f"SELECT c.name AS category, {', '.join(sel)} "
                f"FROM dashboard_cache.daily_products dp JOIN master.products p ON p.id = dp.product_id "
                f"JOIN master.categories c ON c.id = p.category_id{dw} "
                f"GROUP BY c.id, c.name ORDER BY {ord_col} {direction}{limit_sql}"
            )
        return validate_sql(sql), scope + f" {spec['metric_label']} (không VAT, đã trừ trả hàng)."

    # Store / Channel / Month / Day / Overall multi-metric joining daily_retail + optional orders + optional returns
    need_orders = any(m in metrics for m in ('orders', 'avg_order_value'))
    need_returns = 'return_net' in metrics

    r_conds, o_conds = [], []
    if where:
        r_conds.append(where.replace('day', 'r.day'))
        o_conds.append(where.replace('day', 'e.occurred_at'))
    if ch_r:
        r_conds.append(ch_r)
        o_conds.append(ch_o)
    if resolved_store is not None:
        r_conds.append(f'r.store_id = {resolved_store[0]}')
        o_conds.append(f'o.store_id = {resolved_store[0]}')
    rw = (' WHERE ' + ' AND '.join('(' + c + ')' for c in r_conds)) if r_conds else ''
    ow = (' WHERE ' + ' AND '.join('(' + c + ')' for c in o_conds)) if o_conds else ''
    ev_o = ' JOIN simulation.events e ON e.id = o.id' if where else ''
    ev_r = ' JOIN simulation.events e ON e.id = r.id' if where else ''

    if g_store and g_chan:
        key_r, grp_r = 'r.store_id, r.channel', 'r.store_id, r.channel'
        key_o, grp_o = 'o.store_id, o.channel', 'o.store_id, o.channel'
        out_dim = 's.name AS store, rv.channel'
        from_base = 'rev rv JOIN master.stores s ON s.id = rv.store_id'
        join_o = 'LEFT JOIN ord oa ON oa.store_id = rv.store_id AND oa.channel = rv.channel'
        join_rt = 'LEFT JOIN ret rt ON rt.store_id = rv.store_id AND rt.channel = rv.channel'
        ord_by = f'{metrics[0]} {direction}'
    elif g_store:
        key_r, grp_r = 'r.store_id', 'r.store_id'
        key_o, grp_o = 'o.store_id', 'o.store_id'
        out_dim = 's.name AS store'
        from_base = 'master.stores s LEFT JOIN rev rv ON rv.store_id = s.id'
        join_o = 'LEFT JOIN ord oa ON oa.store_id = s.id'
        join_rt = 'LEFT JOIN ret rt ON rt.store_id = s.id'
        ord_by = f'{metrics[0]} {direction}, s.id ASC'
    elif g_chan:
        key_r, grp_r = 'r.channel', 'r.channel'
        key_o, grp_o = 'o.channel', 'o.channel'
        out_dim = 'rv.channel'
        from_base = 'rev rv'
        join_o = 'LEFT JOIN ord oa ON oa.channel = rv.channel'
        join_rt = 'LEFT JOIN ret rt ON rt.channel = rv.channel'
        ord_by = f'{metrics[0]} {direction}'
    elif g_month:
        key_r, grp_r = "DATE_TRUNC('month', r.day)::date AS month", "DATE_TRUNC('month', r.day)"
        key_o, grp_o = "DATE_TRUNC('month', e.occurred_at)::date AS month", "DATE_TRUNC('month', e.occurred_at)"
        ev_o = ' JOIN simulation.events e ON e.id = o.id'
        ev_r = ' JOIN simulation.events e ON e.id = r.id'
        out_dim = 'rv.month'
        from_base = 'rev rv'
        join_o = 'LEFT JOIN ord oa ON oa.month = rv.month'
        join_rt = 'LEFT JOIN ret rt ON rt.month = rv.month'
        ord_by = 'rv.month DESC'
    elif g_day:
        key_r, grp_r = 'r.day', 'r.day'
        key_o, grp_o = 'e.occurred_at::date AS day', 'e.occurred_at::date'
        ev_o = ' JOIN simulation.events e ON e.id = o.id'
        ev_r = ' JOIN simulation.events e ON e.id = r.id'
        out_dim = 'rv.day'
        from_base = 'rev rv'
        join_o = 'LEFT JOIN ord oa ON oa.day = rv.day'
        join_rt = 'LEFT JOIN ret rt ON rt.day = rv.day'
        ord_by = 'rv.day DESC'
    else:
        key_r, grp_r = '', ''
        key_o, grp_o = '', ''
        out_dim = ''
        from_base = 'rev rv'
        join_o = 'CROSS JOIN ord oa'
        join_rt = 'CROSS JOIN ret rt'
        ord_by = ''

    ctes = [
        f"rev AS (SELECT {(key_r + ', ') if key_r else ''}COALESCE(SUM(r.net_sales), 0) AS net_sales, "
        f"COALESCE(SUM(r.cogs), 0) AS cogs, COALESCE(SUM(r.net_sales - r.cogs), 0) AS gross_profit "
        f"FROM dashboard_cache.daily_retail r{rw}{(' GROUP BY ' + grp_r) if grp_r else ''})"
    ]
    if need_orders:
        ctes.append(
            f"ord AS (SELECT {(key_o + ', ') if key_o else ''}COUNT(*) AS orders "
            f"FROM sales.orders o{ev_o}{ow}{(' GROUP BY ' + grp_o) if grp_o else ''})"
        )
    if need_returns:
        ctes.append(
            f"ret AS (SELECT {(key_o + ', ') if key_o else ''}COALESCE(SUM(r.net), 0) AS return_net "
            f"FROM sales.returns r JOIN sales.invoices i ON i.id = r.invoice_id "
            f"JOIN sales.orders o ON o.id = i.order_id{ev_r}{ow}{(' GROUP BY ' + grp_o) if grp_o else ''})"
        )

    sel_cols = [out_dim] if out_dim else []
    if 'net_sales' in metrics:
        sel_cols.append('COALESCE(rv.net_sales, 0) AS net_sales')
    if 'cogs' in metrics:
        sel_cols.append('COALESCE(rv.cogs, 0) AS cogs')
    if 'gross_profit' in metrics:
        sel_cols.append('COALESCE(rv.gross_profit, 0) AS gross_profit')
    if 'gross_margin_pct' in metrics:
        sel_cols.append('ROUND(COALESCE(rv.gross_profit, 0) * 100.0 / NULLIF(rv.net_sales, 0), 2) AS gross_margin_pct')
    if 'orders' in metrics:
        sel_cols.append('COALESCE(oa.orders, 0) AS orders')
    if 'avg_order_value' in metrics:
        sel_cols.append('ROUND(COALESCE(rv.net_sales, 0) * 1.0 / NULLIF(oa.orders, 0), 0) AS avg_order_value')
    if 'return_net' in metrics:
        sel_cols.append('COALESCE(rt.return_net, 0) AS return_net')

    joins = []
    if need_orders:
        joins.append(join_o)
    if need_returns:
        joins.append(join_rt)

    sql = (
        f"WITH {', '.join(ctes)} "
        f"SELECT {', '.join(sel_cols)} FROM {from_base}"
        + ((' ' + ' '.join(joins)) if joins else '')
        + (f' ORDER BY {ord_by}{limit_sql}' if ord_by else '')
    )
    return validate_sql(sql), scope + f" {spec['metric_label']} (không VAT, đã trừ trả hàng)."


# ---------------------------------------------------------------------------
# Unified Dispatcher
# ---------------------------------------------------------------------------
def parse_advanced_query(question):
    """Return structured metadata for whichever advanced analytical engine matches, or None."""
    for parser in (
        parse_dow_query,
        parse_cross_ratio_query,
        parse_antijoin_query,
        parse_per_group_rank_query,
        parse_threshold_query,
        parse_multi_metric_query,
    ):
        hit = parser(question)
        if hit is not None:
            return hit
    return None


def plan_advanced_sql(question, stamp, where, scope, catalog=None):
    """Compile any of the 6 advanced analytical question classes into `(sql, scope, mode)` or None."""
    for planner, mode in (
        (plan_dow_sql, 'Deterministic day-of-week -> SQL'),
        (plan_cross_ratio_sql, 'Deterministic cross-domain ratio -> SQL'),
        (plan_antijoin_sql, 'Deterministic anti-join -> SQL'),
        (plan_per_group_rank_sql, 'Deterministic window ranking -> SQL'),
        (plan_threshold_sql, 'Deterministic threshold filter -> SQL'),
        (plan_multi_metric_sql, 'Deterministic multi-metric -> SQL'),
    ):
        hit = planner(question, stamp, where, scope, catalog=catalog)
        if hit is not None:
            sql, eff_scope = hit
            return sql, eff_scope, mode
    return None
