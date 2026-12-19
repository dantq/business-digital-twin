"""Universal read-only semantic SQL planner covering all Retail Twin business domains.

Every SQL query generated here is validated by `sql_chat.validate_sql` and
executes strictly under the column-scoped read-only `retail_chat_reader` role.
"""
import re


def _resolve_category_from_text(q, catalog):
    categories = (catalog or {}).get('categories') or []
    if not categories:
        return None
    matches = []
    from .sql_chat import normalize
    for cid, cname in categories:
        cnorm = normalize(cname)
        if cnorm in q:
            matches.append((len(cnorm), cid, cname))
            continue
        # Match meaningful sub-phrases (e.g., "luong thuc", "ngu coc", "thuc pham kho",
        # "do uong", "ca phe", "sua", "gia vi", "banh keo", "an vat")
        parts = [p.strip() for p in re.split(r'\s*&\s*', cnorm) if p.strip()]
        for part in parts:
            if len(part) >= 5 and re.search(rf'(?<!\w){re.escape(part)}(?!\w)', q):
                matches.append((len(part), cid, cname))
                break
        if any(tok == 'sua' for tok in re.findall(r'[a-z0-9]+', q)) and 'sua' in cnorm:
            if any(k in q for k in ('danh muc', 'nhom', 'nganh', 'mat hang sua', 'cac mat hang sua')):
                matches.append((4, cid, cname))
    if not matches:
        return None
    matches.sort(key=lambda item: (-item[0], item[1]))
    return matches[0][1], matches[0][2]


def _resolve_supplier_from_text(q, catalog):
    suppliers = (catalog or {}).get('suppliers') or []
    if not suppliers:
        return None
    from .sql_chat import normalize
    for sid, sname in suppliers:
        snorm = normalize(sname)
        short = re.sub(r'^cong ty\s+(?:phan phoi|thuc pham|thuong mai)\s+', '', snorm).strip()
        if snorm in q or (len(short) >= 4 and re.search(rf'(?<!\w){re.escape(short)}(?!\w)', q)):
            return sid, sname
    m = re.search(r'\b(?:nha cung cap|ncc)(?:\s+so)?\s+(\d+)\b', q)
    if m:
        sid = int(m.group(1))
        for cid, cname in suppliers:
            if cid == sid:
                return cid, cname
    return None


def _supplier_match_tokens_only(q, catalog):
    """If the user explicitly named 'nhà cung cấp XYZ' that doesn't exist, detect it."""
    if not ('nha cung cap' in q or re.search(r'\bncc\b', q)):
        return None
    if any(t in q for t in ('bao nhieu', 'danh sach', 'danh muc', 'nhung nha cung cap', 'cac nha cung cap', 'ky han thanh toan', 'cung cap nhom hang')):
        return None
    if _resolve_supplier_from_text(q, catalog) is not None:
        return None
    m = re.search(r'\b(?:nha cung cap|ncc)\s+([a-z0-9\s]{3,40})', q)
    if not m:
        return None
    tail = m.group(1).strip()
    stop_heads = ('nao', 'cao nhat', 'thap nhat', 'nhieu nhat', 'it nhat', 'top', 'co', 'da', 'giao', 'theo', 'trong', 'thang', 'quy', 'nam', 'hien', 'va', 'ky han')
    if any(tail.startswith(s) for s in stop_heads):
        return None
    return tail


_NESTED_HR_ROLES = (
    ('thu ngan ca sang', "emp.job = 'Thu ngân ca sáng'", 'Thu ngân ca sáng'),
    ('thu ngan ca chieu', "emp.job = 'Thu ngân ca chiều'", 'Thu ngân ca chiều'),
    ('thu ngan ca toi', "emp.job = 'Thu ngân ca tối'", 'Thu ngân ca tối'),
    ('thu ngan', "emp.job LIKE 'Thu ngân%'", 'Thu ngân'),
    ('pho quan ly', "emp.job = 'Phó quản lý'", 'Phó quản lý'),
    ('quan ly cua hang', "emp.job = 'Quản lý cửa hàng'", 'Quản lý cửa hàng'),
    ('bao ve', "emp.job = 'Bảo vệ'", 'Bảo vệ'),
    ('nhan vien ban hang 1', "emp.job = 'Nhân viên bán hàng 1'", 'Nhân viên bán hàng 1'),
    ('nhan vien ban hang 2', "emp.job = 'Nhân viên bán hàng 2'", 'Nhân viên bán hàng 2'),
    ('nhan vien ban hang 3', "emp.job = 'Nhân viên bán hàng 3'", 'Nhân viên bán hàng 3'),
    ('nhan vien ban hang', "emp.job LIKE 'Nhân viên bán hàng%'", 'Nhân viên bán hàng'),
    ('nhan vien kho 1', "emp.job = 'Nhân viên kho 1'", 'Nhân viên kho 1'),
    ('nhan vien kho 2', "emp.job = 'Nhân viên kho 2'", 'Nhân viên kho 2'),
    ('nhan vien kho 3', "emp.job = 'Nhân viên kho 3'", 'Nhân viên kho 3'),
    ('nhan vien kho', "emp.job LIKE 'Nhân viên kho%'", 'Nhân viên kho'),
)

_NESTED_SUPERLATIVE = (
    r'(?:cao nhat|thap nhat|nhieu nhat|it nhat|lon nhat|nho nhat'
    r'|ban chay nhat|ban tot nhat|ban cham nhat|ban e nhat'
    r'|dong nhan vien nhat|dong nhat|dat nhat|re nhat'
    r'|nhieu\s+(?:don hang|don|san pham|mat hang|nhan vien|ton kho)\s+nhat'
    r'|it\s+(?:don hang|don|san pham|mat hang|nhan vien|ton kho)\s+nhat'
    r'|tot nhat|kem nhat|hang dau)'
)
_NESTED_NUM_TOKEN = (
    r'(?:\d+|(?:mot|hai|ba|bon|tu|nam|sau|bay|tam|chin)\s+muoi'
    r'(?:\s+(?:mot|hai|ba|bon|tu|nam|lam|sau|bay|tam|chin))?'
    r'|muoi(?:\s+(?:mot|hai|ba|bon|tu|nam|lam|sau|bay|tam|chin))?'
    r'|mot|hai|ba|bon|tu|nam|lam|sau|bay|tam|chin)'
)
_NESTED_ENTITY_TOKEN_RE = re.compile(
    r'\b(cua hang|chi nhanh|san pham|mat hang|danh muc|nganh hang|nhom hang|nhom san pham)\b'
)
_NESTED_PREFIX_NUM_RE = re.compile(
    rf'(?:\b(?:top|hang dau)\s+)?(?:(?<![\d/-])\b({_NESTED_NUM_TOKEN})\s+)?$'
)
_NESTED_AFTER_SUPERLATIVE_RE = re.compile(
    rf'^([^?.!,;]*?\b{_NESTED_SUPERLATIVE}\b)'
)

_NESTED_RANK_LABELS = {
    'net_sales': 'doanh thu thuần',
    'gross_profit': 'lợi nhuận gộp',
    'orders': 'số đơn hàng',
    'inventory': 'tồn kho khả dụng',
    'inventory_value': 'giá trị tồn kho',
    'employees': 'số lượng nhân viên',
    'returns': 'giá trị trả hàng',
    'units_sold': 'số lượng bán thuần',
    'unit_price': 'giá bán niêm yết',
    'products': 'số lượng sản phẩm',
}

_NESTED_TARGET_LABELS = {
    'employees': 'Số lượng nhân viên',
    'employee_roster': 'Danh sách nhân viên',
    'inventory': 'Tồn kho khả dụng & giá trị tồn',
    'inventory_value': 'Giá trị tồn kho',
    'orders': 'Số đơn hàng',
    'net_sales': 'Doanh thu thuần',
    'gross_profit': 'Lợi nhuận gộp',
    'cogs': 'Giá vốn hàng bán',
    'returns': 'Trả hàng (chưa VAT)',
    'expenses': 'Chi phí hoạt động trực tiếp',
    'assets': 'Tài sản cố định',
    'depreciation': 'Chi phí khấu hao TSCĐ',
    'discounts': 'Chiết khấu bán hàng',
    'shrinkage': 'Hao hụt & điều chỉnh kho',
    'lost_demand': 'Đơn thiếu hàng / đứt kệ',
    'price_policy': 'Bảng giá niêm yết & quy cách/hạn sử dụng',
    'units_sold': 'Số lượng bán thuần',
    'products': 'Số lượng sản phẩm',
}

_NESTED_ENTITY_LABELS = {
    'store': 'cửa hàng',
    'product': 'sản phẩm',
    'category': 'danh mục',
}


def parse_nested_entity_query(question):
    """Parse nested cross-metric Top-N entity questions into a structured spec, or None.

    Examples:
    - "Số nhân viên của 2 cửa hàng có doanh thu cao nhất"
    - "Tồn kho của 5 sản phẩm bán chạy nhất tháng 10/2026"
    - "Doanh thu của 2 cửa hàng đông nhân viên nhất tháng 10/2026"
    - "Số đơn hàng của cửa hàng có doanh thu thấp nhất tháng 10/2026"
    - "Số sản phẩm của 3 danh mục có doanh thu cao nhất năm 2026"
    """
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
        _number_value,
        _store_id_intent,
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
        or SHARE_RATIO_INTENT_RE.search(q)
        or _is_salary_request(canonical)
        or _is_vat_inclusive_request(canonical)
    ):
        return None

    # Iterate over every entity noun occurrence so e.g. "số sản phẩm của 3 danh mục có doanh thu cao nhất"
    # skips the target noun "sản phẩm" and cleanly matches the ranked entity "3 danh mục có doanh thu cao nhất".
    matched_candidate = None
    for ent_m in _NESTED_ENTITY_TOKEN_RE.finditer(q):
        ent_tok = ent_m.group(1)
        sup_m = _NESTED_AFTER_SUPERLATIVE_RE.match(q[ent_m.end():])
        if not sup_m:
            continue
        rank_clause = sup_m.group(1)
        if len(rank_clause.split()) > 12:
            continue
        if ent_tok in ('cua hang', 'chi nhanh'):
            cand_entity = 'store'
            forbidden_inner = ('cua hang', 'chi nhanh', 'san pham', 'mat hang', 'danh muc', 'nganh hang')
        elif ent_tok in ('san pham', 'mat hang'):
            cand_entity = 'product'
            forbidden_inner = ('cua hang', 'chi nhanh', 'san pham', 'mat hang', 'danh muc', 'nganh hang')
        else:
            cand_entity = 'category'
            # Categories may rank by number of products ("có nhiều sản phẩm nhất"), so allow san pham/mat hang here.
            forbidden_inner = ('cua hang', 'chi nhanh', 'danh muc', 'nganh hang')
        if any(tok in rank_clause for tok in forbidden_inner):
            continue
        before_text = q[:ent_m.start()]
        pref_m = _NESTED_PREFIX_NUM_RE.search(before_text)
        num_tok = pref_m.group(1) if pref_m else None
        clause_start = pref_m.start() if pref_m else ent_m.start()
        clause_end = ent_m.end() + sup_m.end()
        matched_candidate = (cand_entity, num_tok, rank_clause, clause_start, clause_end)
        break

    if matched_candidate is None:
        return None

    entity, num_tok, rank_clause, clause_start, clause_end = matched_candidate

    if entity == 'store':
        # Do not hijack queries targeting a specific store ID (e.g. "cửa hàng 2").
        try:
            if _store_id_intent(q) is not None:
                return None
        except ValueError:
            return None

    if num_tok is not None:
        top_n = _number_value(num_tok)
        if top_n is None or not (1 <= top_n <= MAX_ROWS):
            raise ValueError(f'Số dòng yêu cầu phải nằm trong khoảng 1 đến {MAX_ROWS}.')
    else:
        top_n = 1

    direction = 'ASC' if any(
        w in rank_clause for w in (
            'thap nhat', 'it nhat', 'nho nhat', 'ban cham', 'ban e', 're nhat', 'kem nhat',
            'it don', 'it san pham', 'it mat hang', 'it nhan vien', 'it ton kho',
        )
    ) else 'DESC'

    # 1. Identify ranking metric inside rank_clause
    rank_metric = None
    if 'loi nhuan gop' in rank_clause:
        rank_metric = 'gross_profit'
    elif 'doanh thu' in rank_clause or 'doanh so' in rank_clause:
        rank_metric = 'net_sales'
    elif any(w in rank_clause for w in ('ton kho', 'ton kha dung')):
        rank_metric = 'inventory_value' if 'gia tri' in rank_clause else 'inventory'
    elif entity == 'store' and any(w in rank_clause for w in ('nhan vien', 'nhan su', 'dong nhat')):
        rank_metric = 'employees'
    elif entity == 'store' and any(w in rank_clause for w in ('don hang', 'so don', 'nhieu don', 'it don')):
        rank_metric = 'orders'
    elif any(w in rank_clause for w in ('tra hang', 'hoan tra')):
        rank_metric = 'returns'
    elif entity == 'product' and any(w in rank_clause for w in ('gia ban', 'don gia', 'gia', 'dat nhat', 're nhat')):
        rank_metric = 'unit_price'
    elif entity == 'category' and any(w in rank_clause for w in ('san pham', 'mat hang')):
        rank_metric = 'products'
    elif any(w in rank_clause for w in ('ban chay', 'ban tot', 'ban cham', 'ban e', 'so luong ban', 'san luong', 'ban ra')):
        rank_metric = 'units_sold' if entity in ('product', 'category') else 'net_sales'
    elif entity == 'store' and any(w in rank_clause for w in ('tot nhat', 'kem nhat')):
        rank_metric = 'net_sales'
    else:
        return None

    # 2. Identify distinct target metric in residual text (outside the ranked entity clause)
    residual = ' '.join((q[:clause_start] + ' ' + q[clause_end:]).split())
    if not residual:
        return None

    matched_hr_role = next(((cond, lbl) for tok, cond, lbl in _NESTED_HR_ROLES if tok in residual), None)
    by_job = any(t in residual for t in ('vi tri', 'chuc vu', 'bo phan', 'vai tro', 'co cau'))

    target_metric = None
    primary_col = None

    if entity == 'store' and any(t in residual for t in (
        'danh sach nhan vien', 'nhung nhan vien nao', 'gom nhung nhan vien', 'gom nhung ai', 'nhung ai lam', 'nhan vien nao lam',
    )):
        target_metric = 'employee_roster'
        primary_col = 'net_sales' if rank_metric == 'net_sales' else None
    elif entity == 'store' and (
        any(t in residual for t in (
            'so nhan vien', 'so luong nhan vien', 'tong so nhan vien', 'bao nhieu nhan vien',
            'co may nhan vien', 'nhan su', 'co cau nhan vien', 'co cau nhan su',
        ))
        or matched_hr_role is not None
    ):
        target_metric = 'employees'
        primary_col = 'employees'
    elif any(t in residual for t in ('ton kho', 'ton kha dung', 'co the ban', 'con ton')):
        if 'gia tri' in residual:
            target_metric = 'inventory_value'
            primary_col = 'inventory_value'
        else:
            target_metric = 'inventory'
            primary_col = 'available_qty'
    elif any(t in residual for t in ('tra hang', 'hoan tra')):
        target_metric = 'returns'
        primary_col = 'return_qty' if any(w in residual for w in ('so luong', 'bao nhieu')) and 'gia tri' not in residual and 'tien' not in residual else 'return_net'
    elif entity == 'store' and any(t in residual for t in ('chi phi', 'lai lo')):
        target_metric = 'expenses'
        primary_col = 'expenses'
    elif entity == 'store' and 'khau hao' in residual:
        target_metric = 'depreciation'
        primary_col = 'depreciation'
    elif entity == 'store' and any(t in residual for t in ('tai san co dinh', 'tai san', 'thiet bi')):
        target_metric = 'assets'
        primary_col = 'cost'
    elif entity == 'store' and any(t in residual for t in ('chiet khau', 'giam gia')):
        target_metric = 'discounts'
        primary_col = 'discount_amount'
    elif entity == 'store' and any(t in residual for t in ('hao hut', 'that thoat', 'dieu chinh kho', 'kiem ke')):
        target_metric = 'shrinkage'
        primary_col = 'shrink_loss'
    elif entity == 'store' and any(t in residual for t in ('thieu hang', 'dut ke', 'mat don')):
        target_metric = 'lost_demand'
        primary_col = 'short_units'
    elif entity == 'store' and (
        any(t in residual for t in ('so don', 'so luong don', 'bao nhieu don', 'tong don', 'tong so don', 'co may don', 'don hang'))
    ):
        target_metric = 'orders'
        primary_col = 'orders'
    elif entity == 'product' and any(t in residual for t in (
        'gia ban', 'bang gia', 'don gia', 'gia niem yet', 'han su dung', 'vong doi', 'quy cach', 'don vi ban', 'boi so',
    )):
        target_metric = 'price_policy'
        if any(t in residual for t in ('han su dung', 'vong doi')) and not any(t in residual for t in ('gia ban', 'bang gia', 'don gia', 'gia niem yet')):
            primary_col = 'shelf_life_days'
        else:
            primary_col = 'unit_price'
    elif entity == 'category' and any(t in residual for t in (
        'so san pham', 'bao nhieu san pham', 'so luong san pham', 'co may san pham',
        'so mat hang', 'bao nhieu mat hang', 'so luong mat hang', 'co may mat hang',
    )):
        target_metric = 'products'
        primary_col = 'products'
    elif 'loi nhuan gop' in residual:
        target_metric = 'gross_profit'
        primary_col = 'gross_profit'
    elif 'gia von' in residual:
        target_metric = 'cogs'
        primary_col = 'cogs'
    elif any(t in residual for t in ('doanh thu', 'doanh so', 'ban duoc')):
        target_metric = 'net_sales'
        primary_col = 'net_sales'
    elif entity in ('product', 'category') and any(t in residual for t in ('so luong ban', 'san luong', 'ban ra')):
        target_metric = 'units_sold'
        primary_col = 'units_sold'
    else:
        return None

    # Must be genuinely cross-metric (e.g., employees of top-revenue stores, inventory of top-selling products).
    rank_family = 'inventory' if rank_metric == 'inventory_value' else rank_metric
    target_family = 'inventory' if target_metric == 'inventory_value' else target_metric
    if rank_family == target_family:
        return None

    return {
        'entity': entity,
        'entity_label': _NESTED_ENTITY_LABELS[entity],
        'top_n': top_n,
        'direction': direction,
        'direction_label': 'thấp nhất' if direction == 'ASC' else 'cao nhất',
        'rank_metric': rank_metric,
        'rank_label': _NESTED_RANK_LABELS[rank_metric],
        'target_metric': target_metric,
        'target_label': _NESTED_TARGET_LABELS[target_metric],
        'primary_col': primary_col,
        'hr_role': matched_hr_role,
        'by_job': by_job,
    }


def plan_nested_entity_sql(question, stamp, where, scope, catalog=None):
    """Compile nested cross-metric Top-N entity queries into a fast, AST-validated read-only CTE."""
    spec = parse_nested_entity_query(question)
    if spec is None:
        return None

    from .sql_chat import (
        MAX_ROWS,
        _channel_intent,
        _entries_cte,
        _order_status_intent,
        _resolve_store_from_text,
        normalize,
        validate_sql,
    )

    q = normalize(question)
    entity = spec['entity']
    top_n = spec['top_n']
    direction = spec['direction']
    rank_metric = spec['rank_metric']
    target_metric = spec['target_metric']
    channels = _channel_intent(q)
    ch_vals = ', '.join("'" + c + "'" for c in sorted(channels))
    ch_r = ('r.channel = ' + ch_vals if len(channels) == 1 else 'r.channel IN (' + ch_vals + ')') if channels else ''
    ch_o = ('o.channel = ' + ch_vals if len(channels) == 1 else 'o.channel IN (' + ch_vals + ')') if channels else ''
    period_note = scope.rstrip('.')

    # ------------------------------------------------------------------
    # A. Store-ranked nested CTEs
    # ------------------------------------------------------------------
    if entity == 'store':
        r_conds = []
        if where:
            r_conds.append(where.replace('day', 'r.day'))
        if ch_r:
            r_conds.append(ch_r)
        and_r = (' AND ' + ' AND '.join('(' + c + ')' for c in r_conds)) if r_conds else ''

        if rank_metric == 'net_sales':
            rank_col = 'net_sales'
            rank_cte = (
                f"top_stores AS ("
                f"SELECT s.id AS store_id, s.name AS store, COALESCE(SUM(r.net_sales), 0) AS net_sales "
                f"FROM master.stores s LEFT JOIN dashboard_cache.daily_retail r ON r.store_id = s.id{and_r} "
                f"GROUP BY s.id, s.name ORDER BY net_sales {direction}, s.id ASC LIMIT {top_n})"
            )
        elif rank_metric == 'gross_profit':
            rank_col = 'gross_profit'
            rank_cte = (
                f"top_stores AS ("
                f"SELECT s.id AS store_id, s.name AS store, COALESCE(SUM(r.net_sales - r.cogs), 0) AS gross_profit "
                f"FROM master.stores s LEFT JOIN dashboard_cache.daily_retail r ON r.store_id = s.id{and_r} "
                f"GROUP BY s.id, s.name ORDER BY gross_profit {direction}, s.id ASC LIMIT {top_n})"
            )
        elif rank_metric == 'orders':
            rank_col = 'orders'
            o_conds = []
            if where:
                o_conds.append(where.replace('day', 'e.occurred_at'))
            if ch_o:
                o_conds.append(ch_o)
            ow = (' WHERE ' + ' AND '.join('(' + c + ')' for c in o_conds)) if o_conds else ''
            ev_o = ' JOIN simulation.events e ON e.id = o.id' if where else ''
            rank_cte = (
                f"store_orders AS (SELECT o.store_id, COUNT(*) AS orders FROM sales.orders o{ev_o}{ow} GROUP BY o.store_id), "
                f"top_stores AS (SELECT s.id AS store_id, s.name AS store, COALESCE(so.orders, 0) AS orders "
                f"FROM master.stores s LEFT JOIN store_orders so ON so.store_id = s.id "
                f"ORDER BY orders {direction}, s.id ASC LIMIT {top_n})"
            )
        elif rank_metric in ('inventory', 'inventory_value'):
            rank_col = 'inventory_value' if rank_metric == 'inventory_value' else 'available_qty'
            rank_cte = (
                f"top_stores AS ("
                f"SELECT s.id AS store_id, s.name AS store, "
                f"COALESCE(SUM(b.quantity - b.reserved), 0) AS available_qty, "
                f"COALESCE(SUM(b.value), 0) AS inventory_value "
                f"FROM master.stores s LEFT JOIN inventory.balances b ON b.warehouse_id = s.id "
                f"GROUP BY s.id, s.name ORDER BY {rank_col} {direction}, s.id ASC LIMIT {top_n})"
            )
        elif rank_metric == 'employees':
            rank_col = 'employees'
            rank_cte = (
                f"top_stores AS ("
                f"SELECT s.id AS store_id, s.name AS store, COUNT(emp.id) AS employees "
                f"FROM master.stores s LEFT JOIN hr.employees emp ON emp.store_id = s.id "
                f"GROUP BY s.id, s.name ORDER BY employees {direction}, s.id ASC LIMIT {top_n})"
            )
        elif rank_metric == 'returns':
            rank_col = 'return_net'
            rt_conds = []
            if where:
                rt_conds.append(where.replace('day', 'e.occurred_at'))
            if ch_o:
                rt_conds.append(ch_o)
            rw = (' WHERE ' + ' AND '.join('(' + c + ')' for c in rt_conds)) if rt_conds else ''
            ev_r = ' JOIN simulation.events e ON e.id = r.id' if where else ''
            rank_cte = (
                f"store_returns AS ("
                f"SELECT o.store_id, COALESCE(SUM(r.net), 0) AS return_net "
                f"FROM sales.returns r JOIN sales.invoices i ON i.id = r.invoice_id "
                f"JOIN sales.orders o ON o.id = i.order_id{ev_r}{rw} GROUP BY o.store_id), "
                f"top_stores AS (SELECT s.id AS store_id, s.name AS store, COALESCE(sr.return_net, 0) AS return_net "
                f"FROM master.stores s LEFT JOIN store_returns sr ON sr.store_id = s.id "
                f"ORDER BY return_net {direction}, s.id ASC LIMIT {top_n})"
            )
        else:
            return None

        rank_desc = f"Top {top_n} cửa hàng có {spec['rank_label']} {spec['direction_label']} ({period_note})"

        if target_metric == 'employees':
            hr_role = spec['hr_role']
            role_where = f" WHERE {hr_role[0]}" if hr_role is not None else ''
            role_note = f" ở vị trí {hr_role[1]}" if hr_role is not None else ''
            if spec['by_job']:
                sql = (
                    f"WITH {rank_cte} "
                    f"SELECT t.store, emp.job AS job, t.{rank_col}, COUNT(emp.id) AS employees "
                    f"FROM top_stores t JOIN hr.employees emp ON emp.store_id = t.store_id{role_where} "
                    f"GROUP BY t.store_id, t.store, t.{rank_col}, emp.job "
                    f"ORDER BY t.{rank_col} {direction}, t.store_id ASC, employees DESC LIMIT {MAX_ROWS}"
                )
                return validate_sql(sql), f"Xếp hạng {rank_desc}, sau đó phân tách cơ cấu số lượng nhân viên{role_note} theo vị trí từ hr.employees."
            sql = (
                f"WITH {rank_cte}, "
                f"emp_counts AS (SELECT emp.store_id, COUNT(emp.id) AS employees FROM hr.employees emp{role_where} GROUP BY emp.store_id) "
                f"SELECT t.store, t.{rank_col}, COALESCE(ec.employees, 0) AS employees "
                f"FROM top_stores t LEFT JOIN emp_counts ec ON ec.store_id = t.store_id "
                f"ORDER BY t.{rank_col} {direction}, t.store_id ASC"
            )
            return validate_sql(sql), f"Xếp hạng {rank_desc}, sau đó thống kê số lượng nhân viên{role_note} của từng cửa hàng từ hr.employees."

        if target_metric == 'employee_roster':
            hr_role = spec['hr_role']
            role_where = f" WHERE {hr_role[0]}" if hr_role is not None else ''
            role_note = f" (vị trí {hr_role[1]})" if hr_role is not None else ''
            sql = (
                f"WITH {rank_cte} "
                f"SELECT emp.id AS employee_id, emp.name AS employee, emp.job AS job, t.store, t.{rank_col} "
                f"FROM top_stores t JOIN hr.employees emp ON emp.store_id = t.store_id{role_where} "
                f"ORDER BY t.{rank_col} {direction}, t.store_id ASC, emp.id ASC LIMIT {MAX_ROWS}"
            )
            return validate_sql(sql), f"Xếp hạng {rank_desc}, sau đó liệt kê danh sách nhân viên{role_note} thuộc các cửa hàng này (không gồm thông tin lương)."

        if target_metric in ('inventory', 'inventory_value'):
            sql = (
                f"WITH {rank_cte}, "
                f"inv_agg AS (SELECT b.warehouse_id AS store_id, COALESCE(SUM(b.quantity - b.reserved), 0) AS available_qty, "
                f"COALESCE(SUM(b.value), 0) AS inventory_value FROM inventory.balances b JOIN top_stores ts ON ts.store_id = b.warehouse_id GROUP BY b.warehouse_id) "
                f"SELECT t.store, t.{rank_col}, COALESCE(ia.available_qty, 0) AS available_qty, COALESCE(ia.inventory_value, 0) AS inventory_value "
                f"FROM top_stores t LEFT JOIN inv_agg ia ON ia.store_id = t.store_id "
                f"ORDER BY t.{rank_col} {direction}, t.store_id ASC"
            )
            return validate_sql(sql), f"Xếp hạng {rank_desc}, sau đó lấy tồn kho khả dụng (quantity - reserved) và giá trị tồn hiện tại của từng cửa hàng từ inventory.balances."

        if target_metric == 'orders':
            o_conds = []
            if where:
                o_conds.append(where.replace('day', 'e.occurred_at'))
            if ch_o:
                o_conds.append(ch_o)
            st_status = _order_status_intent(q)
            if st_status:
                o_conds.append(f"o.status = '{st_status}'")
            ow = (' WHERE ' + ' AND '.join('(' + c + ')' for c in o_conds)) if o_conds else ''
            ev_o = ' JOIN simulation.events e ON e.id = o.id' if where else ''
            sql = (
                f"WITH {rank_cte}, "
                f"ord_agg AS (SELECT o.store_id, COUNT(*) AS orders FROM sales.orders o JOIN top_stores ts ON ts.store_id = o.store_id{ev_o}{ow} GROUP BY o.store_id) "
                f"SELECT t.store, t.{rank_col}, COALESCE(oa.orders, 0) AS orders "
                f"FROM top_stores t LEFT JOIN ord_agg oa ON oa.store_id = t.store_id "
                f"ORDER BY t.{rank_col} {direction}, t.store_id ASC"
            )
            return validate_sql(sql), f"Xếp hạng {rank_desc}, sau đó đếm tổng số đơn hàng phát sinh của từng cửa hàng trong cùng phạm vi."

        if target_metric in ('net_sales', 'gross_profit', 'cogs'):
            rw_list = []
            if where:
                rw_list.append(where.replace('day', 'r.day'))
            if ch_r:
                rw_list.append(ch_r)
            rw = (' WHERE ' + ' AND '.join('(' + c + ')' for c in rw_list)) if rw_list else ''
            sel_col = target_metric
            expr = 'COALESCE(SUM(r.net_sales - r.cogs), 0) AS gross_profit' if target_metric == 'gross_profit' else (
                'COALESCE(SUM(r.cogs), 0) AS cogs' if target_metric == 'cogs' else 'COALESCE(SUM(r.net_sales), 0) AS net_sales'
            )
            sql = (
                f"WITH {rank_cte}, "
                f"rev_agg AS (SELECT r.store_id, {expr} FROM dashboard_cache.daily_retail r JOIN top_stores ts ON ts.store_id = r.store_id{rw} GROUP BY r.store_id) "
                f"SELECT t.store, t.{rank_col}, COALESCE(ra.{sel_col}, 0) AS {sel_col} "
                f"FROM top_stores t LEFT JOIN rev_agg ra ON ra.store_id = t.store_id "
                f"ORDER BY t.{rank_col} {direction}, t.store_id ASC"
            )
            return validate_sql(sql), f"Xếp hạng {rank_desc}, sau đó tính {spec['target_label'].lower()} (không VAT, đã trừ trả hàng) của từng cửa hàng."

        if target_metric == 'returns':
            rt_conds = []
            if where:
                rt_conds.append(where.replace('day', 'e.occurred_at'))
            if ch_o:
                rt_conds.append(ch_o)
            rw = (' WHERE ' + ' AND '.join('(' + c + ')' for c in rt_conds)) if rt_conds else ''
            ev_r = ' JOIN simulation.events e ON e.id = r.id' if where else ''
            sql = (
                f"WITH {rank_cte}, "
                f"ret_agg AS (SELECT o.store_id, COUNT(*) AS return_lines, COALESCE(SUM(r.quantity), 0) AS return_qty, COALESCE(SUM(r.net), 0) AS return_net "
                f"FROM sales.returns r JOIN sales.invoices i ON i.id = r.invoice_id JOIN sales.orders o ON o.id = i.order_id "
                f"JOIN top_stores ts ON ts.store_id = o.store_id{ev_r}{rw} GROUP BY o.store_id) "
                f"SELECT t.store, t.{rank_col}, COALESCE(ra.return_lines, 0) AS return_lines, COALESCE(ra.return_qty, 0) AS return_qty, COALESCE(ra.return_net, 0) AS return_net "
                f"FROM top_stores t LEFT JOIN ret_agg ra ON ra.store_id = t.store_id "
                f"ORDER BY t.{rank_col} {direction}, t.store_id ASC"
            )
            return validate_sql(sql), f"Xếp hạng {rank_desc}, sau đó tổng hợp trả hàng (chưa VAT) của từng cửa hàng."

        if target_metric == 'expenses':
            e_conds = []
            if where:
                e_conds.append(where.replace('day', 'e.occurred_at'))
            ew = (' WHERE ' + ' AND '.join('(' + c + ')' for c in e_conds)) if e_conds else ''
            ev_e = ' JOIN simulation.events e ON e.id = fe.id' if where else ''
            sql = (
                f"WITH {rank_cte}, "
                f"exp_agg AS (SELECT fe.store_id, COALESCE(SUM(fe.amount), 0) AS expenses FROM finance.expenses fe "
                f"JOIN top_stores ts ON ts.store_id = fe.store_id{ev_e}{ew} GROUP BY fe.store_id) "
                f"SELECT t.store, t.{rank_col}, COALESCE(ea.expenses, 0) AS expenses "
                f"FROM top_stores t LEFT JOIN exp_agg ea ON ea.store_id = t.store_id "
                f"ORDER BY t.{rank_col} {direction}, t.store_id ASC"
            )
            return validate_sql(sql), f"Xếp hạng {rank_desc}, sau đó tổng hợp chi phí hoạt động trực tiếp của từng cửa hàng từ finance.expenses (không gồm chi phí chung toàn công ty)."

        if target_metric == 'assets':
            sql = (
                f"WITH {rank_cte}, "
                f"ast_agg AS (SELECT a.store_id, COALESCE(SUM(a.cost), 0) AS cost FROM accounting.assets a "
                f"JOIN top_stores ts ON ts.store_id = a.store_id GROUP BY a.store_id) "
                f"SELECT t.store, t.{rank_col}, COALESCE(aa.cost, 0) AS cost "
                f"FROM top_stores t LEFT JOIN ast_agg aa ON aa.store_id = t.store_id "
                f"ORDER BY t.{rank_col} {direction}, t.store_id ASC"
            )
            return validate_sql(sql), f"Xếp hạng {rank_desc}, sau đó tổng hợp nguyên giá tài sản cố định của từng cửa hàng từ accounting.assets."

        if target_metric == 'depreciation':
            dp_conds = []
            if where:
                dates = re.findall(r"DATE '(\d{4}-\d{2}-\d{2})'", where)
                if len(dates) == 2:
                    dp_conds.append(f"dp.period >= DATE '{dates[0]}' AND dp.period < DATE '{dates[1]}'")
            dw = (' WHERE ' + ' AND '.join('(' + c + ')' for c in dp_conds)) if dp_conds else ''
            sql = (
                f"WITH {rank_cte}, "
                f"dep_agg AS (SELECT a.store_id, COALESCE(SUM(dp.amount), 0) AS depreciation "
                f"FROM accounting.depreciation dp JOIN accounting.assets a ON a.id = dp.asset_id "
                f"JOIN top_stores ts ON ts.store_id = a.store_id{dw} GROUP BY a.store_id) "
                f"SELECT t.store, t.{rank_col}, COALESCE(da.depreciation, 0) AS depreciation "
                f"FROM top_stores t LEFT JOIN dep_agg da ON da.store_id = t.store_id "
                f"ORDER BY t.{rank_col} {direction}, t.store_id ASC"
            )
            return validate_sql(sql), f"Xếp hạng {rank_desc}, sau đó tổng hợp chi phí khấu hao TSCĐ của từng cửa hàng từ accounting.depreciation."

        if target_metric == 'discounts':
            d_conds = ['oi.discount > 0']
            if where:
                d_conds.append(where.replace('day', 'e.occurred_at'))
            if ch_o:
                d_conds.append(ch_o)
            dw = ' WHERE ' + ' AND '.join('(' + c + ')' for c in d_conds)
            ev_d = ' JOIN simulation.events e ON e.id = o.id' if where else ''
            sql = (
                f"WITH {rank_cte}, "
                f"disc_agg AS (SELECT o.store_id, COUNT(*) AS discounted_lines, COALESCE(SUM(oi.discount), 0) AS discount_amount "
                f"FROM sales.order_items oi JOIN sales.orders o ON o.id = oi.order_id "
                f"JOIN top_stores ts ON ts.store_id = o.store_id{ev_d}{dw} GROUP BY o.store_id) "
                f"SELECT t.store, t.{rank_col}, COALESCE(da.discounted_lines, 0) AS discounted_lines, COALESCE(da.discount_amount, 0) AS discount_amount "
                f"FROM top_stores t LEFT JOIN disc_agg da ON da.store_id = t.store_id "
                f"ORDER BY t.{rank_col} {direction}, t.store_id ASC"
            )
            return validate_sql(sql), f"Xếp hạng {rank_desc}, sau đó tổng hợp tiền chiết khấu bán hàng của từng cửa hàng từ sales.order_items."

        if target_metric == 'shrinkage':
            s_conds = []
            if where:
                s_conds.append(where.replace('day', 'e.occurred_at'))
            sw = (' WHERE ' + ' AND '.join('(' + c + ')' for c in s_conds)) if s_conds else ''
            ev_s = ' JOIN simulation.events e ON e.id = adj.id' if where else ''
            sql = (
                f"WITH {rank_cte}, "
                f"shr_agg AS (SELECT adj.warehouse_id AS store_id, COUNT(*) AS adjustments, "
                f"COALESCE(SUM(ABS(adj.quantity)), 0) AS lost_units, COALESCE(SUM(ABS(adj.value)), 0) AS shrink_loss "
                f"FROM inventory.adjustments adj JOIN top_stores ts ON ts.store_id = adj.warehouse_id{ev_s}{sw} GROUP BY adj.warehouse_id) "
                f"SELECT t.store, t.{rank_col}, COALESCE(sa.adjustments, 0) AS adjustments, COALESCE(sa.lost_units, 0) AS lost_units, COALESCE(sa.shrink_loss, 0) AS shrink_loss "
                f"FROM top_stores t LEFT JOIN shr_agg sa ON sa.store_id = t.store_id "
                f"ORDER BY t.{rank_col} {direction}, t.store_id ASC"
            )
            return validate_sql(sql), f"Xếp hạng {rank_desc}, sau đó tổng hợp hao hụt và điều chỉnh kho của từng cửa hàng từ inventory.adjustments."

        if target_metric == 'lost_demand':
            l_conds = []
            if where:
                l_conds.append(where.replace('day', 'e.occurred_at'))
            if ch_o:
                l_conds.append(ch_o)
            lw = (' WHERE ' + ' AND '.join('(' + c + ')' for c in l_conds)) if l_conds else ''
            ev_l = ' JOIN simulation.events e ON e.id = o.id' if where else ''
            sql = (
                f"WITH {rank_cte}, "
                f"ld_agg AS (SELECT o.store_id, COUNT(DISTINCT ld.order_id) AS affected_orders, "
                f"COALESCE(SUM(ld.requested - ld.available), 0) AS short_units "
                f"FROM sales.lost_demand ld JOIN sales.orders o ON o.id = ld.order_id "
                f"JOIN top_stores ts ON ts.store_id = o.store_id{ev_l}{lw} GROUP BY o.store_id) "
                f"SELECT t.store, t.{rank_col}, COALESCE(la.affected_orders, 0) AS affected_orders, COALESCE(la.short_units, 0) AS short_units "
                f"FROM top_stores t LEFT JOIN ld_agg la ON la.store_id = t.store_id "
                f"ORDER BY t.{rank_col} {direction}, t.store_id ASC"
            )
            return validate_sql(sql), f"Xếp hạng {rank_desc}, sau đó tổng hợp đơn thiếu hàng / đứt kệ của từng cửa hàng từ sales.lost_demand."

        return None

    # ------------------------------------------------------------------
    # B. Product-ranked nested CTEs
    # ------------------------------------------------------------------
    if entity == 'product':
        resolved_store = _resolve_store_from_text(q, catalog=catalog)
        use_fast_dp = (not channels and resolved_store is None)

        if rank_metric in ('net_sales', 'units_sold', 'gross_profit'):
            rank_col = rank_metric
            if use_fast_dp:
                dp_and = (' AND (' + where.replace('day', 'dp.day') + ')') if where else ''
                r_expr = (
                    'COALESCE(SUM(dp.units), 0) AS units_sold' if rank_metric == 'units_sold' else (
                        'COALESCE(SUM(dp.net_sales - dp.cogs), 0) AS gross_profit' if rank_metric == 'gross_profit' else
                        'COALESCE(SUM(dp.net_sales), 0) AS net_sales'
                    )
                )
                rank_cte = (
                    f"top_products AS ("
                    f"SELECT p.id AS product_id, p.name AS product, {r_expr} "
                    f"FROM master.products p LEFT JOIN dashboard_cache.daily_products dp ON dp.product_id = p.id{dp_and} "
                    f"GROUP BY p.id, p.name ORDER BY {rank_col} {direction}, p.id ASC LIMIT {top_n})"
                )
            else:
                e_filters = []
                if where:
                    e_filters.append(where.replace('day', 'e.occurred_at'))
                if ch_o:
                    e_filters.append(ch_o)
                if resolved_store is not None:
                    e_filters.append(f'o.store_id = {resolved_store[0]}')
                base_entries = _entries_cte(e_filters, with_products=True).removeprefix('WITH ')
                r_expr = (
                    'COALESCE(SUM(en.units_sold), 0) AS units_sold' if rank_metric == 'units_sold' else (
                        'COALESCE(SUM(en.net_sales - en.cogs), 0) AS gross_profit' if rank_metric == 'gross_profit' else
                        'COALESCE(SUM(en.net_sales), 0) AS net_sales'
                    )
                )
                rank_cte = (
                    f"{base_entries}, "
                    f"top_products AS (SELECT p.id AS product_id, p.name AS product, {r_expr} "
                    f"FROM master.products p LEFT JOIN entries en ON en.product_id = p.id "
                    f"GROUP BY p.id, p.name ORDER BY {rank_col} {direction}, p.id ASC LIMIT {top_n})"
                )
        elif rank_metric in ('inventory', 'inventory_value'):
            rank_col = 'inventory_value' if rank_metric == 'inventory_value' else 'available_qty'
            st_and = f' AND b.warehouse_id = {resolved_store[0]}' if resolved_store is not None else ''
            rank_cte = (
                f"top_products AS ("
                f"SELECT p.id AS product_id, p.name AS product, "
                f"COALESCE(SUM(b.quantity - b.reserved), 0) AS available_qty, "
                f"COALESCE(SUM(b.value), 0) AS inventory_value "
                f"FROM master.products p LEFT JOIN inventory.balances b ON b.product_id = p.id{st_and} "
                f"GROUP BY p.id, p.name ORDER BY {rank_col} {direction}, p.id ASC LIMIT {top_n})"
            )
        elif rank_metric == 'unit_price':
            rank_col = 'unit_price'
            rank_cte = (
                f"latest_price AS (SELECT product_id, MAX(valid_from) AS valid_from FROM reference.price_history GROUP BY product_id), "
                f"top_products AS ("
                f"SELECT p.id AS product_id, p.name AS product, ph.unit_price "
                f"FROM master.products p JOIN latest_price lp ON lp.product_id = p.id "
                f"JOIN reference.price_history ph ON ph.product_id = lp.product_id AND ph.valid_from = lp.valid_from "
                f"ORDER BY ph.unit_price {direction}, p.id ASC LIMIT {top_n})"
            )
        elif rank_metric == 'returns':
            rank_col = 'return_net'
            rt_conds = []
            if where:
                rt_conds.append(where.replace('day', 'e.occurred_at'))
            if ch_o:
                rt_conds.append(ch_o)
            if resolved_store is not None:
                rt_conds.append(f'o.store_id = {resolved_store[0]}')
            rw = (' WHERE ' + ' AND '.join('(' + c + ')' for c in rt_conds)) if rt_conds else ''
            ev_r = ' JOIN simulation.events e ON e.id = r.id' if where else ''
            rank_cte = (
                f"prod_returns AS ("
                f"SELECT ii.product_id, COALESCE(SUM(r.net), 0) AS return_net "
                f"FROM sales.returns r JOIN sales.invoice_items ii ON ii.invoice_id = r.invoice_id AND ii.line_no = r.line_no "
                f"JOIN sales.invoices i ON i.id = r.invoice_id JOIN sales.orders o ON o.id = i.order_id{ev_r}{rw} "
                f"GROUP BY ii.product_id), "
                f"top_products AS (SELECT p.id AS product_id, p.name AS product, COALESCE(pr.return_net, 0) AS return_net "
                f"FROM master.products p LEFT JOIN prod_returns pr ON pr.product_id = p.id "
                f"ORDER BY return_net {direction}, p.id ASC LIMIT {top_n})"
            )
        else:
            return None

        rank_desc = f"Top {top_n} sản phẩm có {spec['rank_label']} {spec['direction_label']} ({period_note})"

        if target_metric in ('inventory', 'inventory_value'):
            st_w = f' WHERE b.warehouse_id = {resolved_store[0]}' if resolved_store is not None else ''
            sql = (
                f"WITH {rank_cte}, "
                f"inv_agg AS (SELECT b.product_id, COALESCE(SUM(b.quantity - b.reserved), 0) AS available_qty, "
                f"COALESCE(SUM(b.value), 0) AS inventory_value FROM inventory.balances b "
                f"JOIN top_products tp ON tp.product_id = b.product_id{st_w} GROUP BY b.product_id) "
                f"SELECT t.product, t.{rank_col}, COALESCE(ia.available_qty, 0) AS available_qty, COALESCE(ia.inventory_value, 0) AS inventory_value "
                f"FROM top_products t LEFT JOIN inv_agg ia ON ia.product_id = t.product_id "
                f"ORDER BY t.{rank_col} {direction}, t.product_id ASC"
            )
            return validate_sql(sql), f"Xếp hạng {rank_desc}, sau đó lấy tồn kho khả dụng (quantity - reserved) và giá trị tồn hiện tại từ inventory.balances."

        if target_metric == 'price_policy':
            sql = (
                f"WITH {rank_cte}, "
                f"latest_p AS (SELECT product_id, MAX(valid_from) AS valid_from FROM reference.price_history GROUP BY product_id) "
                f"SELECT t.product, t.{rank_col}, ph.unit_price, ph.unit_cost, pp.selling_unit, pp.shelf_life_days "
                f"FROM top_products t "
                f"JOIN latest_p lp ON lp.product_id = t.product_id "
                f"JOIN reference.price_history ph ON ph.product_id = lp.product_id AND ph.valid_from = lp.valid_from "
                f"JOIN master.product_policies pp ON pp.product_id = t.product_id "
                f"ORDER BY t.{rank_col} {direction}, t.product_id ASC"
            )
            return validate_sql(sql), f"Xếp hạng {rank_desc}, sau đó tra cứu giá bán niêm yết hiện hành và quy cách/hạn sử dụng tiêu chuẩn."

        if target_metric in ('net_sales', 'units_sold', 'gross_profit', 'cogs'):
            sel_col = target_metric
            if use_fast_dp:
                dw = (' WHERE ' + where.replace('day', 'dp.day')) if where else ''
                t_expr = (
                    'COALESCE(SUM(dp.units), 0) AS units_sold' if target_metric == 'units_sold' else (
                        'COALESCE(SUM(dp.net_sales - dp.cogs), 0) AS gross_profit' if target_metric == 'gross_profit' else (
                            'COALESCE(SUM(dp.cogs), 0) AS cogs' if target_metric == 'cogs' else 'COALESCE(SUM(dp.net_sales), 0) AS net_sales'
                        )
                    )
                )
                sql = (
                    f"WITH {rank_cte}, "
                    f"sales_agg AS (SELECT dp.product_id, {t_expr} FROM dashboard_cache.daily_products dp "
                    f"JOIN top_products tp ON tp.product_id = dp.product_id{dw} GROUP BY dp.product_id) "
                    f"SELECT t.product, t.{rank_col}, COALESCE(sa.{sel_col}, 0) AS {sel_col} "
                    f"FROM top_products t LEFT JOIN sales_agg sa ON sa.product_id = t.product_id "
                    f"ORDER BY t.{rank_col} {direction}, t.product_id ASC"
                )
            else:
                e_filters = []
                if where:
                    e_filters.append(where.replace('day', 'e.occurred_at'))
                if ch_o:
                    e_filters.append(ch_o)
                if resolved_store is not None:
                    e_filters.append(f'o.store_id = {resolved_store[0]}')
                base_entries = _entries_cte(e_filters, with_products=True).removeprefix('WITH ')
                t_expr = (
                    'COALESCE(SUM(en.units_sold), 0) AS units_sold' if target_metric == 'units_sold' else (
                        'COALESCE(SUM(en.net_sales - en.cogs), 0) AS gross_profit' if target_metric == 'gross_profit' else (
                            'COALESCE(SUM(en.cogs), 0) AS cogs' if target_metric == 'cogs' else 'COALESCE(SUM(en.net_sales), 0) AS net_sales'
                        )
                    )
                )
                sql = (
                    f"WITH {rank_cte}, {base_entries}, "
                    f"sales_agg AS (SELECT en.product_id, {t_expr} FROM entries en JOIN top_products tp ON tp.product_id = en.product_id GROUP BY en.product_id) "
                    f"SELECT t.product, t.{rank_col}, COALESCE(sa.{sel_col}, 0) AS {sel_col} "
                    f"FROM top_products t LEFT JOIN sales_agg sa ON sa.product_id = t.product_id "
                    f"ORDER BY t.{rank_col} {direction}, t.product_id ASC"
                )
            return validate_sql(sql), f"Xếp hạng {rank_desc}, sau đó tính {spec['target_label'].lower()} (không VAT, đã trừ trả hàng) của từng sản phẩm."

        if target_metric == 'returns':
            rt_conds = []
            if where:
                rt_conds.append(where.replace('day', 'e.occurred_at'))
            if ch_o:
                rt_conds.append(ch_o)
            if resolved_store is not None:
                rt_conds.append(f'o.store_id = {resolved_store[0]}')
            rw = (' WHERE ' + ' AND '.join('(' + c + ')' for c in rt_conds)) if rt_conds else ''
            ev_r = ' JOIN simulation.events e ON e.id = r.id' if where else ''
            sql = (
                f"WITH {rank_cte}, "
                f"ret_agg AS (SELECT ii.product_id, COUNT(*) AS return_lines, COALESCE(SUM(r.quantity), 0) AS return_qty, COALESCE(SUM(r.net), 0) AS return_net "
                f"FROM sales.returns r JOIN sales.invoice_items ii ON ii.invoice_id = r.invoice_id AND ii.line_no = r.line_no "
                f"JOIN sales.invoices i ON i.id = r.invoice_id JOIN sales.orders o ON o.id = i.order_id "
                f"JOIN top_products tp ON tp.product_id = ii.product_id{ev_r}{rw} GROUP BY ii.product_id) "
                f"SELECT t.product, t.{rank_col}, COALESCE(ra.return_lines, 0) AS return_lines, COALESCE(ra.return_qty, 0) AS return_qty, COALESCE(ra.return_net, 0) AS return_net "
                f"FROM top_products t LEFT JOIN ret_agg ra ON ra.product_id = t.product_id "
                f"ORDER BY t.{rank_col} {direction}, t.product_id ASC"
            )
            return validate_sql(sql), f"Xếp hạng {rank_desc}, sau đó tổng hợp trả hàng (chưa VAT) của từng sản phẩm."

        return None

    # ------------------------------------------------------------------
    # C. Category-ranked nested CTEs
    # ------------------------------------------------------------------
    if entity == 'category':
        dp_and = (' AND (' + where.replace('day', 'dp.day') + ')') if where else ''
        if rank_metric in ('net_sales', 'gross_profit', 'units_sold'):
            rank_col = rank_metric
            r_expr = (
                'COALESCE(SUM(dp.units), 0) AS units_sold' if rank_metric == 'units_sold' else (
                    'COALESCE(SUM(dp.net_sales - dp.cogs), 0) AS gross_profit' if rank_metric == 'gross_profit' else
                    'COALESCE(SUM(dp.net_sales), 0) AS net_sales'
                )
            )
            rank_cte = (
                f"top_categories AS ("
                f"SELECT c.id AS category_id, c.name AS category, {r_expr} "
                f"FROM master.categories c LEFT JOIN master.products p ON p.category_id = c.id "
                f"LEFT JOIN dashboard_cache.daily_products dp ON dp.product_id = p.id{dp_and} "
                f"GROUP BY c.id, c.name ORDER BY {rank_col} {direction}, c.id ASC LIMIT {top_n})"
            )
        elif rank_metric == 'products':
            rank_col = 'products'
            rank_cte = (
                f"top_categories AS ("
                f"SELECT c.id AS category_id, c.name AS category, COUNT(p.id) AS products "
                f"FROM master.categories c LEFT JOIN master.products p ON p.category_id = c.id "
                f"GROUP BY c.id, c.name ORDER BY products {direction}, c.id ASC LIMIT {top_n})"
            )
        elif rank_metric in ('inventory', 'inventory_value'):
            rank_col = 'inventory_value' if rank_metric == 'inventory_value' else 'available_qty'
            rank_cte = (
                f"top_categories AS ("
                f"SELECT c.id AS category_id, c.name AS category, "
                f"COALESCE(SUM(b.quantity - b.reserved), 0) AS available_qty, COALESCE(SUM(b.value), 0) AS inventory_value "
                f"FROM master.categories c LEFT JOIN master.products p ON p.category_id = c.id "
                f"LEFT JOIN inventory.balances b ON b.product_id = p.id "
                f"GROUP BY c.id, c.name ORDER BY {rank_col} {direction}, c.id ASC LIMIT {top_n})"
            )
        else:
            return None

        rank_desc = f"Top {top_n} danh mục có {spec['rank_label']} {spec['direction_label']} ({period_note})"

        if target_metric == 'products':
            sql = (
                f"WITH {rank_cte}, "
                f"prod_cnt AS (SELECT p.category_id, COUNT(p.id) AS products FROM master.products p GROUP BY p.category_id) "
                f"SELECT t.category, t.{rank_col}, COALESCE(pc.products, 0) AS products "
                f"FROM top_categories t LEFT JOIN prod_cnt pc ON pc.category_id = t.category_id "
                f"ORDER BY t.{rank_col} {direction}, t.category_id ASC"
            )
            return validate_sql(sql), f"Xếp hạng {rank_desc}, sau đó đếm số lượng sản phẩm thuộc từng danh mục."

        if target_metric in ('inventory', 'inventory_value'):
            sql = (
                f"WITH {rank_cte}, "
                f"inv_agg AS (SELECT p.category_id, COALESCE(SUM(b.quantity - b.reserved), 0) AS available_qty, "
                f"COALESCE(SUM(b.value), 0) AS inventory_value FROM inventory.balances b "
                f"JOIN master.products p ON p.id = b.product_id JOIN top_categories tc ON tc.category_id = p.category_id "
                f"GROUP BY p.category_id) "
                f"SELECT t.category, t.{rank_col}, COALESCE(ia.available_qty, 0) AS available_qty, COALESCE(ia.inventory_value, 0) AS inventory_value "
                f"FROM top_categories t LEFT JOIN inv_agg ia ON ia.category_id = t.category_id "
                f"ORDER BY t.{rank_col} {direction}, t.category_id ASC"
            )
            return validate_sql(sql), f"Xếp hạng {rank_desc}, sau đó tính tồn kho khả dụng và giá trị tồn hiện tại của từng danh mục."

        if target_metric in ('net_sales', 'gross_profit', 'cogs', 'units_sold'):
            sel_col = target_metric
            dw = (' WHERE ' + where.replace('day', 'dp.day')) if where else ''
            t_expr = (
                'COALESCE(SUM(dp.units), 0) AS units_sold' if target_metric == 'units_sold' else (
                    'COALESCE(SUM(dp.net_sales - dp.cogs), 0) AS gross_profit' if target_metric == 'gross_profit' else (
                        'COALESCE(SUM(dp.cogs), 0) AS cogs' if target_metric == 'cogs' else 'COALESCE(SUM(dp.net_sales), 0) AS net_sales'
                    )
                )
            )
            sql = (
                f"WITH {rank_cte}, "
                f"cat_sales AS (SELECT p.category_id, {t_expr} FROM dashboard_cache.daily_products dp "
                f"JOIN master.products p ON p.id = dp.product_id JOIN top_categories tc ON tc.category_id = p.category_id{dw} "
                f"GROUP BY p.category_id) "
                f"SELECT t.category, t.{rank_col}, COALESCE(cs.{sel_col}, 0) AS {sel_col} "
                f"FROM top_categories t LEFT JOIN cat_sales cs ON cs.category_id = t.category_id "
                f"ORDER BY t.{rank_col} {direction}, t.category_id ASC"
            )
            return validate_sql(sql), f"Xếp hạng {rank_desc}, sau đó tính {spec['target_label'].lower()} của từng danh mục."

    return None


def plan_semantic_sql(question, stamp, where, scope, catalog=None):
    """Map natural Vietnamese queries across all database schemas to validated read-only SQL.

    Returns `(sql, scope)` if handled, or `None` to continue to other deterministic handlers / LLM.
    """
    from .sql_chat import (
        FORECAST_INTENT_RE,
        MAX_ROWS,
        _channel_group_intent,
        _channel_intent,
        _entries_cte,
        _is_available_inventory_intent,
        _month_group_intent,
        _order_status_intent,
        _ranking_direction,
        _resolve_products_from_text,
        _resolve_store_from_text,
        _store_group_intent,
        _top_n_limit,
        normalize,
        validate_sql,
    )

    q = normalize(question)
    top = _top_n_limit(q)
    limit = top
    if limit is not None and limit > MAX_ROWS:
        raise ValueError(f'Số dòng yêu cầu không được vượt quá {MAX_ROWS}.')
    direction = _ranking_direction(q)
    limit_sql = f' LIMIT {limit}' if limit is not None else ''
    channels = _channel_intent(q)
    ch_vals = ', '.join("'" + c + "'" for c in sorted(channels))
    ch_cond = ('o.channel = ' + ch_vals if len(channels) == 1 else 'o.channel IN (' + ch_vals + ')') if channels else ''

    def _safe_store():
        return _resolve_store_from_text(q, catalog=catalog)

    # ------------------------------------------------------------------
    # 1. Hourly breakdown (time-of-day sales / orders) — explicit period required
    # ------------------------------------------------------------------
    if any(t in q for t in ('theo tung gio', 'theo gio', 'moi gio', 'tung khung gio', 'theo khung gio', 'khung gio nao', 'gio vang')):
        if not where:
            raise ValueError(
                'Để phân tích theo từng giờ nhanh và chính xác, hãy nêu rõ ngày hoặc tháng cụ thể '
                '(ví dụ: "Doanh thu theo từng giờ trong ngày 10/10/2026").'
            )
        resolved_store = _safe_store()
        filters = [where.replace('day', 'e.occurred_at')]
        if ch_cond:
            filters.append(ch_cond)
        if resolved_store is not None:
            filters.append(f'o.store_id = {resolved_store[0]}')
        order_col = 'DESC' if (top is not None or any(w in q for w in ('cao nhat', 'thap nhat', 'dong nhat', 'dong don', 'it nhat', 'gio vang'))) else 'ASC'
        if re.search(r'\bdon\b', q) and any(w in q for w in ('bao nhieu', 'so don', 'dat', 'dong don', 'nhieu don')):
            ord_filters = ["e.kind = 'ORDER'"] + filters
            st_status = _order_status_intent(q)
            if st_status:
                ord_filters.append(f"o.status = '{st_status}'")
            wsql = ' WHERE ' + ' AND '.join('(' + f + ')' for f in ord_filters)
            ord_by = f'orders {direction}' if order_col == 'DESC' else 'hour_of_day ASC'
            sql = (
                f"SELECT CAST(EXTRACT(HOUR FROM e.occurred_at) AS INT) AS hour_of_day, COUNT(*) AS orders "
                f"FROM simulation.events e JOIN sales.orders o ON o.id = e.id{wsql} "
                f"GROUP BY CAST(EXTRACT(HOUR FROM e.occurred_at) AS INT) ORDER BY {ord_by}{limit_sql}"
            )
            return validate_sql(sql), scope + ' Số lượng đơn hàng phát sinh theo từng khung giờ (múi giờ Việt Nam Asia/Ho_Chi_Minh).'

        wsql = ' WHERE ' + ' AND '.join('(' + f + ')' for f in filters)
        metric_expr = 'COALESCE(SUM(net_sales - cogs), 0) AS gross_profit' if 'loi nhuan gop' in q else 'COALESCE(SUM(net_sales), 0) AS net_sales'
        metric_name = 'gross_profit' if 'loi nhuan gop' in q else 'net_sales'
        ord_by = f'{metric_name} {direction}' if order_col == 'DESC' else 'hour_of_day ASC'
        sql = f"""WITH hourly AS (
          SELECT CAST(EXTRACT(HOUR FROM e.occurred_at) AS INT) AS hour_of_day, i.net AS net_sales, i.cost AS cogs
          FROM sales.invoices i JOIN sales.orders o ON o.id = i.order_id JOIN simulation.events e ON e.id = i.id{wsql}
          UNION ALL
          SELECT CAST(EXTRACT(HOUR FROM e.occurred_at) AS INT) AS hour_of_day, -r.net AS net_sales, -r.cost AS cogs
          FROM sales.returns r JOIN sales.invoices i ON i.id = r.invoice_id JOIN sales.orders o ON o.id = i.order_id JOIN simulation.events e ON e.id = r.id{wsql}
        )
        SELECT hour_of_day, {metric_expr} FROM hourly GROUP BY hour_of_day ORDER BY {ord_by}{limit_sql}"""
        return validate_sql(sql), scope + ' Phân tích doanh thu thuần theo từng khung giờ trong ngày (múi giờ Asia/Ho_Chi_Minh, đã trừ trả hàng, chưa VAT).'

    # ------------------------------------------------------------------
    # 2. Accounting Statements: Balance Sheet, Trial Balance, Cash Flow, Fiscal Periods
    # ------------------------------------------------------------------
    if any(t in q for t in ('bang can doi ke toan', 'can doi ke toan', 'tong tai san', 'von chu so huu', 'loi nhuan tich luy')):
        sql = 'SELECT assets, liabilities, contributed_equity, accumulated_result FROM analytics.balance_sheet'
        return validate_sql(sql), 'Bảng cân đối kế toán lũy kế tại mốc dữ liệu hiện tại (đối chiếu 100% với Sổ cái kép).'

    _ACCOUNT_CODES = (
        'ACC_DEPR', 'INPUT_TAX', 'REFUND_PAY', 'WRITE_OFF', 'UTILITIES', 'CLEARING',
        'BADDEBT', 'PAYROLL', 'ASSETS', 'EQUITY', 'SHRINK', 'SALES', 'STOCK',
        'BANK', 'CASH', 'COGS', 'DEPR', 'LOAN', 'RENT', 'SHIP', 'MKT', 'TAX', 'AP', 'AR',
    )
    matched_acct = next((code for code in _ACCOUNT_CODES if re.search(rf'(?<!\w){code.lower()}(?!\w)', q)), None)

    if any(t in q for t in ('bien dong tai khoan', 'phat sinh tai khoan')) or (matched_acct is not None and 'tai khoan' in q and where):
        d_conds = []
        if matched_acct is not None:
            d_conds.append(f"r.account_code = '{matched_acct}'")
        if where:
            d_conds.append(where.replace('day', 'r.day'))
        dw = (' WHERE ' + ' AND '.join('(' + c + ')' for c in d_conds)) if d_conds else ''
        if matched_acct is not None:
            sql = f"""SELECT a.code AS account_code, a.name AS account_name,
              COALESCE(SUM(r.debit), 0) AS total_debit,
              COALESCE(SUM(r.credit), 0) AS total_credit,
              COALESCE(SUM(r.debit - r.credit), 0) AS net_change
            FROM accounting.accounts a
            LEFT JOIN dashboard_cache.daily_account_activity r ON r.account_code = a.code{(' AND (' + where.replace('day', 'r.day') + ')') if where else ''}
            WHERE a.code = '{matched_acct}'
            GROUP BY a.code, a.name"""
            return validate_sql(sql), scope + f' Phát sinh Nợ/Có và biến động ròng của tài khoản {matched_acct} từ sổ tổng hợp kế toán.'
        sql = f"""SELECT r.account_code, a.name AS account_name,
          COALESCE(SUM(r.debit), 0) AS total_debit,
          COALESCE(SUM(r.credit), 0) AS total_credit,
          COALESCE(SUM(r.debit - r.credit), 0) AS net_change
        FROM dashboard_cache.daily_account_activity r
        JOIN accounting.accounts a ON a.code = r.account_code{dw}
        GROUP BY r.account_code, a.name ORDER BY ABS(SUM(r.debit - r.credit)) DESC{limit_sql}"""
        return validate_sql(sql), scope + ' Phát sinh Nợ/Có và biến động ròng các tài khoản kế toán.'

    if any(t in q for t in ('bang can doi tai khoan', 'can doi thu', 'so du tai khoan', 'tai khoan ke toan', 'he thong tai khoan')):
        if matched_acct is not None and not any(t in q for t in ('24 tai khoan', 'cac tai khoan', 'bang can doi')):
            sql = f"""SELECT a.code AS account_code, a.name AS account_name, a.category AS account_category,
              COALESCE(b.balance, 0) AS balance
            FROM accounting.accounts a LEFT JOIN accounting.balance_cache b ON b.account_code = a.code
            WHERE a.code = '{matched_acct}'"""
            return validate_sql(sql), f'Số dư hiện tại của tài khoản {matched_acct} trên sổ cái kế toán.'
        sql = """SELECT a.code AS account_code, a.name AS account_name, a.category AS account_category,
          COALESCE(b.balance, 0) AS balance
        FROM accounting.accounts a LEFT JOIN accounting.balance_cache b ON b.account_code = a.code
        ORDER BY a.category, a.code"""
        return validate_sql(sql), 'Bảng cân đối số dư 24 tài khoản kế toán tại mốc dữ liệu hiện hành.'

    if not FORECAST_INTENT_RE.search(q) and (
        any(t in q for t in ('luu chuyen tien', 'dong tien hoat dong', 'dong tien thuc te', 'thu chi tien', 'vao ra tien'))
        or ('tong thu' in q and 'tong chi' in q)
    ):
        if any(t in q for t in ('theo ngay', 'theo tung ngay', 'tung ngay')):
            d_where = f" WHERE ({where})" if where else ''
            sql = (
                f"SELECT day, inflow, outflow, (inflow - outflow) AS net_cash_flow "
                f"FROM dashboard_cache.daily_cash{d_where} ORDER BY day DESC{limit_sql or f' LIMIT {MAX_ROWS}'}"
            )
            return validate_sql(sql), scope + ' Dòng tiền thực thu/chi (tiền mặt + ngân hàng) theo từng ngày (không gồm giao dịch vốn/vay/mua TSCĐ).'
        if ('tong thu' in q and 'tong chi' in q) and not _month_group_intent(q):
            d_where = f" WHERE ({where})" if where else ''
            sql = f"""SELECT COALESCE(SUM(inflow), 0) AS inflow, COALESCE(SUM(outflow), 0) AS outflow,
              COALESCE(SUM(inflow - outflow), 0) AS net_cash_flow
            FROM dashboard_cache.daily_cash{d_where}"""
            return validate_sql(sql), scope + ' Tổng thực thu, tổng thực chi và dòng tiền ròng (dashboard_cache.daily_cash).'
        if 'thu chi tien' in q and _month_group_intent(q):
            d_where = f" WHERE ({where})" if where else ''
            sql = f"""SELECT DATE_TRUNC('month', day)::date AS month,
              COALESCE(SUM(inflow), 0) AS inflow, COALESCE(SUM(outflow), 0) AS outflow,
              COALESCE(SUM(inflow - outflow), 0) AS net_cash_flow
            FROM dashboard_cache.daily_cash{d_where}
            GROUP BY DATE_TRUNC('month', day) ORDER BY month DESC{limit_sql}"""
            return validate_sql(sql), scope + ' Tổng hợp thực thu, thực chi và dòng tiền ròng theo từng tháng (dashboard_cache.daily_cash).'
        d_cond = (" AND (" + where.replace('day', 'r.day') + ")") if where else ''
        if _month_group_intent(q):
            sql = f"""SELECT DATE_TRUNC('month', r.day)::date AS month,
              CASE WHEN r.event_kind IN ('CAPITAL','LOAN_DRAW','LOAN_REPAY') THEN 'FINANCING'
                   WHEN r.event_kind = 'ASSET_PURCHASE' THEN 'INVESTING' ELSE 'OPERATING' END AS activity,
              COALESCE(SUM(r.debit - r.credit), 0) AS net_cash_flow
            FROM dashboard_cache.daily_account_activity r
            WHERE r.account_code IN ('CASH','BANK'){d_cond}
            GROUP BY DATE_TRUNC('month', r.day), CASE WHEN r.event_kind IN ('CAPITAL','LOAN_DRAW','LOAN_REPAY') THEN 'FINANCING' WHEN r.event_kind = 'ASSET_PURCHASE' THEN 'INVESTING' ELSE 'OPERATING' END
            ORDER BY month DESC, activity{limit_sql}"""
        else:
            sql = f"""SELECT
              CASE WHEN r.event_kind IN ('CAPITAL','LOAN_DRAW','LOAN_REPAY') THEN 'FINANCING'
                   WHEN r.event_kind = 'ASSET_PURCHASE' THEN 'INVESTING' ELSE 'OPERATING' END AS activity,
              COALESCE(SUM(r.debit - r.credit), 0) AS net_cash_flow
            FROM dashboard_cache.daily_account_activity r
            WHERE r.account_code IN ('CASH','BANK'){d_cond}
            GROUP BY CASE WHEN r.event_kind IN ('CAPITAL','LOAN_DRAW','LOAN_REPAY') THEN 'FINANCING' WHEN r.event_kind = 'ASSET_PURCHASE' THEN 'INVESTING' ELSE 'OPERATING' END
            ORDER BY net_cash_flow DESC"""
        return validate_sql(sql), scope + ' Báo cáo lưu chuyển tiền tệ theo nhóm hoạt động (Kinh doanh / Đầu tư / Tài chính) từ Sổ cái kế toán.'

    if any(t in q for t in ('ky ke toan', 'khoa so ke toan', 'dong so ke toan')):
        sql = 'SELECT MAX(period_end) AS latest_closed_period, COUNT(*) AS closed_months FROM accounting.fiscal_periods'
        return validate_sql(sql), 'Thông tin kỳ kế toán đã thực hiện khóa sổ (accounting.fiscal_periods).'

    # ------------------------------------------------------------------
    # 3. Fixed Assets & Store Equipment & Depreciation (check depreciation BEFORE asset directory!)
    # ------------------------------------------------------------------
    if 'khau hao' in q:
        resolved_store = _safe_store()
        dp_conds = []
        if where:
            dates = re.findall(r"DATE '(\d{4}-\d{2}-\d{2})'", where)
            if len(dates) == 2:
                dp_conds.append(f"dp.period >= DATE '{dates[0]}' AND dp.period < DATE '{dates[1]}'")
        if resolved_store is not None:
            dp_conds.append(f'a.store_id = {resolved_store[0]}')
        dw = (' WHERE ' + ' AND '.join(dp_conds)) if dp_conds else ''
        if _store_group_intent(q) and resolved_store is None:
            sql = f"""SELECT s.name AS store, COALESCE(SUM(dp.amount), 0) AS depreciation
            FROM accounting.depreciation dp JOIN accounting.assets a ON a.id = dp.asset_id
            JOIN master.stores s ON s.id = a.store_id{dw}
            GROUP BY s.id, s.name ORDER BY depreciation {direction}{limit_sql}"""
        elif _month_group_intent(q):
            sql = f"""SELECT DATE_TRUNC('month', dp.period)::date AS month, COALESCE(SUM(dp.amount), 0) AS depreciation
            FROM accounting.depreciation dp JOIN accounting.assets a ON a.id = dp.asset_id{dw}
            GROUP BY DATE_TRUNC('month', dp.period) ORDER BY month DESC{limit_sql}"""
        else:
            sql = f"""SELECT COALESCE(SUM(dp.amount), 0) AS depreciation, COUNT(*) AS depreciation_entries
            FROM accounting.depreciation dp JOIN accounting.assets a ON a.id = dp.asset_id{dw}"""
        return validate_sql(sql), scope + ' Chi phí khấu hao tài sản cố định (accounting.depreciation).'

    if any(t in q for t in ('gia han thanh toan', 'hoan thanh toan', 'payment deferral')):
        dw = (' WHERE ' + where.replace('day', 'e.occurred_at')) if where else ''
        lim_d = limit_sql or ' LIMIT 20'
        sql = f"""SELECT pd.id, e.occurred_at::date AS day, pd.obligation, pd.amount, pd.retry_at, pd.reason
        FROM finance.payment_deferrals pd JOIN simulation.events e ON e.id = pd.id{dw}
        ORDER BY e.occurred_at DESC, pd.id DESC{lim_d}"""
        return validate_sql(sql), scope + ' Danh sách các lần gia hạn / hoãn thanh toán nghĩa vụ tài chính (finance.payment_deferrals).'

    if any(t in q for t in ('rut von vay', 'tra goc vay', 'bien dong khoan vay', 'loan movement')):
        dw = (' WHERE ' + where.replace('day', 'e.occurred_at')) if where else ''
        lim_l = limit_sql or ' LIMIT 50'
        sql = f"""SELECT lm.id, e.occurred_at::date AS day,
          CASE WHEN lm.principal_change >= 0 THEN 'Rút vốn vay' ELSE 'Trả gốc vay' END AS group_name,
          lm.principal_change
        FROM finance.loan_movements lm JOIN simulation.events e ON e.id = lm.id{dw}
        ORDER BY e.occurred_at DESC, lm.id DESC{lim_l}"""
        return validate_sql(sql), scope + ' Lịch sử các giao dịch rút vốn vay và trả gốc vay (finance.loan_movements).'

    if any(t in q for t in ('chi phi con phai tra', 'chi phi dang con phai tra', 'chi phi phai tra', 'expense payable')):
        sql = 'SELECT COUNT(*) AS pending_expenses, COALESCE(SUM(outstanding), 0) AS outstanding FROM finance.expense_payables WHERE outstanding > 0'
        return validate_sql(sql), 'Tổng hợp các khoản chi phí hoạt động còn phải trả tại mốc dữ liệu hiện hành (finance.expense_payables).'

    if any(t in q for t in ('tai san co dinh', 'thiet bi cua hang', 'trang thiet bi', 'danh sach tai san', 'tai san nao', 'cau phan thiet bi')):
        m_asset_id = re.search(r'\btai san(?:\s+co dinh)?(?:\s+so)?\s+(\d+)\b', q)
        if m_asset_id:
            aid = int(m_asset_id.group(1))
            sql = f"""SELECT display_name, component, quantity, assumed_unit_cost, allocated_cost, useful_months, acquired_at
            FROM accounting.asset_details WHERE id = {aid} ORDER BY allocated_cost DESC{limit_sql}"""
            return validate_sql(sql), f'Chi tiết các cấu phần thiết bị của tài sản cố định số {aid} (từ accounting.asset_details).'
        resolved_store = _safe_store()
        if resolved_store is not None:
            st_f = f' WHERE store_id = {resolved_store[0]}'
            sql = f"""SELECT display_name, component, quantity, assumed_unit_cost, allocated_cost, useful_months, acquired_at
            FROM accounting.asset_details{st_f} ORDER BY allocated_cost DESC{limit_sql}"""
            return validate_sql(sql), f'Chi tiết cấu phần tài sản cố định tại {resolved_store[1]} (từ accounting.asset_details).'
        sql = f"""SELECT id AS asset_id, store_id, name AS asset_name, cost, useful_months
        FROM accounting.assets ORDER BY store_id{limit_sql}"""
        return validate_sql(sql), 'Danh mục tài sản cố định (thiết bị cửa hàng) và thời gian khấu hao.'

    # ------------------------------------------------------------------
    # 4. Tax Settlements, Tax Rules, Output/Input VAT & Customer Refunds
    # ------------------------------------------------------------------
    if any(t in q for t in ('thue suat', 'quy tac thue', 'muc thue')):
        sql = 'SELECT id AS tax_rule_id, valid_from, valid_to, ROUND(rate * 100, 2) AS tax_rate_pct FROM reference.tax_rules ORDER BY valid_from DESC'
        return validate_sql(sql), 'Quy tắc thuế suất GTGT tham chiếu trong hệ thống (reference.tax_rules).'

    if any(t in q for t in ('quyet toan thue', 'nop thue', 'thue da nop', 'da nop ngan sach', 'khau tru thue')) or ('thue gtgt' in q and 'da nop' in q):
        t_cond = (' WHERE ' + where.replace('day', 'e.occurred_at')) if where else ''
        ev_j = ' JOIN simulation.events e ON e.id = ts.id' if where else ''
        if _month_group_intent(q):
            sql = f"""SELECT DATE_TRUNC('month', e.occurred_at)::date AS month, COUNT(*) AS settlements,
              COALESCE(SUM(ts.offset_amount), 0) AS tax_offset, COALESCE(SUM(ts.paid), 0) AS tax_paid
            FROM finance.tax_settlements ts JOIN simulation.events e ON e.id = ts.id{t_cond}
            GROUP BY DATE_TRUNC('month', e.occurred_at) ORDER BY month DESC{limit_sql}"""
        else:
            sql = f"""SELECT COUNT(*) AS settlements, COALESCE(SUM(ts.offset_amount), 0) AS tax_offset,
              COALESCE(SUM(ts.paid), 0) AS tax_paid
            FROM finance.tax_settlements ts{ev_j}{t_cond}"""
        return validate_sql(sql), scope + ' Thống kê khấu trừ thuế GTGT đầu vào và số tiền thuế đã nộp ngân sách (finance.tax_settlements).'

    if any(t in q for t in ('thue gtgt', 'thue dau ra', 'thue dau vao', 'tien thue')) and 'doanh thu' not in q and 'vat' not in q:
        d_cond = (" AND (" + where.replace('day', 'r.day') + ")") if where else ''
        sql = f"""SELECT
          COALESCE(SUM(r.credit - r.debit) FILTER(WHERE r.account_code = 'TAX'), 0) AS output_tax,
          COALESCE(SUM(r.debit - r.credit) FILTER(WHERE r.account_code = 'INPUT_TAX'), 0) AS input_tax
        FROM dashboard_cache.daily_account_activity r
        WHERE r.account_code IN ('TAX','INPUT_TAX'){d_cond}"""
        return validate_sql(sql), scope + ' Thuế GTGT đầu ra và đầu vào phát sinh từ sổ tổng hợp kế toán.'

    if any(t in q for t in ('hoan tien', 'tien hoan tra', 'phai tra hoan tien')):
        if 'phai tra' in q or 'chua hoan' in q or 'ton dong' in q:
            sql = 'SELECT COUNT(*) AS pending_refunds, COALESCE(SUM(outstanding), 0) AS outstanding FROM finance.refund_payables WHERE outstanding > 0'
            return validate_sql(sql), 'Khoản hoàn tiền khách hàng đang chờ chi trả tại mốc dữ liệu hiện hành.'
        rw = (' WHERE ' + where.replace('day', 'e.occurred_at')) if where else ''
        ev_j = ' JOIN simulation.events e ON e.id = rf.id' if where else ''
        sql = f'SELECT COUNT(*) AS refunds, COALESCE(SUM(rf.amount), 0) AS refund_paid FROM finance.refunds rf{ev_j}{rw}'
        return validate_sql(sql), scope + ' Tổng giá trị đã chi hoàn tiền cho khách hàng (finance.refunds).'

    # ------------------------------------------------------------------
    # 5. Discounts / Promotions (sales.order_items.discount)
    # ------------------------------------------------------------------
    if any(t in q for t in ('chiet khau', 'giam gia', 'khuyen mai')) and 'can han' not in q and 'xa hang' not in q:
        resolved_store = _safe_store()
        conds = ['oi.discount > 0']
        if where:
            conds.append(where.replace('day', 'e.occurred_at'))
        if ch_cond:
            conds.append(ch_cond)
        if resolved_store is not None:
            conds.append(f'o.store_id = {resolved_store[0]}')
        wsql = ' WHERE ' + ' AND '.join('(' + c + ')' for c in conds)
        ev_j = ' JOIN simulation.events e ON e.id = o.id' if where else ''
        if _store_group_intent(q) and resolved_store is None:
            sql = f"""SELECT s.name AS store, COUNT(*) AS discounted_lines, COALESCE(SUM(oi.discount), 0) AS discount_amount
            FROM sales.order_items oi JOIN sales.orders o ON o.id = oi.order_id JOIN master.stores s ON s.id = o.store_id{ev_j}{wsql}
            GROUP BY s.id, s.name ORDER BY discount_amount {direction}{limit_sql}"""
        elif _channel_group_intent(q):
            sql = f"""SELECT o.channel, COUNT(*) AS discounted_lines, COALESCE(SUM(oi.discount), 0) AS discount_amount
            FROM sales.order_items oi JOIN sales.orders o ON o.id = oi.order_id{ev_j}{wsql}
            GROUP BY o.channel ORDER BY discount_amount {direction}{limit_sql}"""
        elif 'san pham' in q or 'mat hang' in q:
            lim_p = limit_sql or ' LIMIT 15'
            sql = f"""SELECT p.name AS product, COUNT(*) AS discounted_lines, COALESCE(SUM(oi.discount), 0) AS discount_amount
            FROM sales.order_items oi JOIN sales.orders o ON o.id = oi.order_id JOIN master.products p ON p.id = oi.product_id{ev_j}{wsql}
            GROUP BY p.id, p.name ORDER BY discount_amount {direction}{lim_p}"""
        else:
            sql = f"""SELECT COUNT(*) AS discounted_lines, COALESCE(SUM(oi.discount), 0) AS discount_amount
            FROM sales.order_items oi JOIN sales.orders o ON o.id = oi.order_id{ev_j}{wsql}"""
        return validate_sql(sql), scope + ' Tổng hợp chiết khấu / giảm giá theo dòng đơn hàng (sales.order_items.discount).'

    # ------------------------------------------------------------------
    # 6. ABC / Pareto Inventory Analysis & Reserved Stock & Store Policy
    # ------------------------------------------------------------------
    if _is_available_inventory_intent(q) and any(t in q for t in ('phan tich abc', 'phan loai abc', 'nhom abc', 'theo abc', 'pareto', '80/20', '80 20', 'quy tac 80')):
        resolved_store = _safe_store()
        bf = f' WHERE b.warehouse_id = {resolved_store[0]}' if resolved_store is not None else ''
        sql = f"""WITH prod AS (
          SELECT p.id AS pid, p.name AS product,
            SUM(b.quantity - b.reserved) AS available_qty,
            SUM(b.value) AS inventory_value
          FROM inventory.balances b JOIN master.products p ON p.id = b.product_id{bf}
          GROUP BY p.id, p.name
        ),
        tot AS (SELECT SUM(inventory_value) AS total_val FROM prod),
        ranked AS (
          SELECT p1.product, p1.available_qty, p1.inventory_value,
            ROUND(p1.inventory_value * 100.0 / NULLIF(tot.total_val, 0), 2) AS share_pct,
            ROUND((SELECT SUM(p2.inventory_value) FROM prod p2
                   WHERE p2.inventory_value > p1.inventory_value
                      OR (p2.inventory_value = p1.inventory_value AND p2.pid <= p1.pid)
                  ) * 100.0 / NULLIF(tot.total_val, 0), 2) AS cum_share_pct
          FROM prod p1 CROSS JOIN tot
        )
        SELECT product, available_qty, inventory_value, share_pct, cum_share_pct,
          CASE WHEN cum_share_pct <= 80 THEN 'Nhóm A (Chủ lực ≤80%)'
               WHEN cum_share_pct <= 95 THEN 'Nhóm B (Trung gian 80-95%)'
               ELSE 'Nhóm C (Đuôi dài >95%)' END AS abc_class
        FROM ranked ORDER BY inventory_value DESC{limit_sql}"""
        st_txt = f' tại {resolved_store[1]}' if resolved_store is not None else ' toàn chuỗi'
        return validate_sql(sql), f'Phân tích phân loại tồn kho ABC (Pareto){st_txt} theo giá trị tồn lũy kế (Nhóm A ≤80%, B 80–95%, C >95%).'

    if any(t in q for t in ('dat giu', 'reserved', 'reservations', 'dang giu hang', 'giu cho', 'chua xuat')) and not any(t in q for t in ('doanh thu', 'loi nhuan')):
        if 'trang thai' in q:
            sql = """SELECT status AS group_name, COUNT(*) AS reservation_lines, COALESCE(SUM(quantity), 0) AS reserved_qty
            FROM inventory.reservations GROUP BY status ORDER BY reserved_qty DESC"""
            return validate_sql(sql), 'Tổng hợp số dòng và số lượng hàng đặt giữ theo từng trạng thái (inventory.reservations).'
        resolved_store = _safe_store()
        rf = f'WHERE b.reserved > 0 AND b.warehouse_id = {resolved_store[0]}' if resolved_store is not None else 'WHERE b.reserved > 0'
        if _store_group_intent(q) and resolved_store is None:
            sql = f"""SELECT s.name AS store, SUM(b.reserved) AS reserved_qty
            FROM inventory.balances b JOIN master.stores s ON s.id = b.warehouse_id {rf}
            GROUP BY s.id, s.name ORDER BY reserved_qty DESC{limit_sql}"""
        else:
            sql = f"""SELECT p.name AS product, SUM(b.reserved) AS reserved_qty, SUM(b.quantity - b.reserved) AS available_qty
            FROM inventory.balances b JOIN master.products p ON p.id = b.product_id {rf}
            GROUP BY p.id, p.name ORDER BY reserved_qty DESC{limit_sql or ' LIMIT 20'}"""
        return validate_sql(sql), 'Tồn kho đang được đặt giữ cho các đơn chưa giao (inventory.balances.reserved).'

    if any(t in q for t in ('chinh sach ton kho', 'dinh muc ton kho', 'reorder days', 'target days', 'ngay dat hang lai', 'nguong dat hang lai', 'muc ton muc tieu', 'ton muc tieu')):
        resolved_store = _safe_store()
        sp_w = f' WHERE sp.store_id = {resolved_store[0]}' if resolved_store is not None else ''
        sql = f"""SELECT s.name AS store, sp.reorder_days, sp.target_days, sp.markdown_bps
        FROM simulation.store_policy sp JOIN master.stores s ON s.id = sp.store_id{sp_w} ORDER BY s.id{limit_sql}"""
        return validate_sql(sql), 'Chính sách đặt hàng lại và mục tiêu ngày tồn kho theo từng cửa hàng (simulation.store_policy).'

    if 'sap het hang' in q and ('san pham' in q or 'mat hang' in q):
        resolved_store = _safe_store()
        bf = f' WHERE b.warehouse_id = {resolved_store[0]}' if resolved_store is not None else ''
        sql = f"""SELECT p.name AS product, SUM(b.quantity - b.reserved) AS available_qty, SUM(b.value) AS inventory_value
        FROM inventory.balances b JOIN master.products p ON p.id = b.product_id{bf}
        GROUP BY p.id, p.name ORDER BY available_qty ASC{limit_sql or ' LIMIT 10'}"""
        st_note = f' tại {resolved_store[1]}' if resolved_store is not None else ' toàn chuỗi'
        return validate_sql(sql), f'Danh sách sản phẩm có tồn kho khả dụng thấp nhất (nguy cơ sắp hết hàng){st_note}.'

    # ------------------------------------------------------------------
    # 7. Historical Stockouts / Lost Demand (sales.lost_demand) & Adjustments (inventory.adjustments)
    # ------------------------------------------------------------------
    if any(t in q for t in ('thieu hang', 'dut ke', 'mat don do thieu', 'mat doanh thu do thieu', 'don mat')):
        resolved_store = _safe_store()
        conds = []
        if where:
            conds.append(where.replace('day', 'e.occurred_at'))
        if ch_cond:
            conds.append(ch_cond)
        if resolved_store is not None:
            conds.append(f'o.store_id = {resolved_store[0]}')
        wsql = (' WHERE ' + ' AND '.join('(' + c + ')' for c in conds)) if conds else ''
        ev_j = ' JOIN simulation.events e ON e.id = o.id' if where else ''
        if _store_group_intent(q) and resolved_store is None:
            sql = f"""SELECT s.name AS store, COUNT(DISTINCT ld.order_id) AS affected_orders,
              COALESCE(SUM(ld.requested - ld.available), 0) AS short_units
            FROM sales.lost_demand ld JOIN sales.orders o ON o.id = ld.order_id
            JOIN master.stores s ON s.id = o.store_id{ev_j}{wsql}
            GROUP BY s.id, s.name ORDER BY short_units {direction}{limit_sql}"""
        elif _channel_group_intent(q):
            sql = f"""SELECT o.channel, COUNT(DISTINCT ld.order_id) AS affected_orders,
              COALESCE(SUM(ld.requested - ld.available), 0) AS short_units
            FROM sales.lost_demand ld JOIN sales.orders o ON o.id = ld.order_id{ev_j}{wsql}
            GROUP BY o.channel ORDER BY short_units {direction}{limit_sql}"""
        else:
            lim_p = limit_sql or ' LIMIT 15'
            sql = f"""SELECT p.name AS product, COUNT(DISTINCT ld.order_id) AS affected_orders,
              COALESCE(SUM(ld.requested - ld.available), 0) AS short_units
            FROM sales.lost_demand ld JOIN sales.orders o ON o.id = ld.order_id
            JOIN master.products p ON p.id = ld.product_id{ev_j}{wsql}
            GROUP BY p.id, p.name ORDER BY short_units {direction}{lim_p}"""
        return validate_sql(sql), scope + ' Thống kê đơn hàng bị mất do thiếu tồn kho (sales.lost_demand).'

    if any(t in q for t in ('hao hut', 'that thoat', 'lech kiem ke', 'huy het han', 'huy hong', 'dieu chinh kho', 'dieu chinh ton kho', 'hang huy', 'hang hong')):
        if channels or _channel_group_intent(q):
            raise ValueError(
                'Hao hụt và điều chỉnh tồn kho (inventory.adjustments) được ghi nhận theo kho/cửa hàng, '
                'không phân theo kênh bán hàng; bạn có thể tra cứu theo cửa hàng, sản phẩm hoặc lý do điều chỉnh.'
            )
        resolved_store = _safe_store()
        conds = []
        if where:
            conds.append(where.replace('day', 'e.occurred_at'))
        if resolved_store is not None:
            conds.append(f'a.warehouse_id = {resolved_store[0]}')
        wsql = (' WHERE ' + ' AND '.join('(' + c + ')' for c in conds)) if conds else ''
        ev_j = ' JOIN simulation.events e ON e.id = a.id' if where else ''
        if any(t in q for t in ('nguyen nhan', 'ly do', 'theo loai', 'phan loai')):
            sql = f"""SELECT a.reason, COUNT(*) AS adjustments, COALESCE(SUM(ABS(a.quantity)), 0) AS lost_units,
              COALESCE(SUM(ABS(a.value)), 0) AS shrink_loss
            FROM inventory.adjustments a{ev_j}{wsql}
            GROUP BY a.reason ORDER BY shrink_loss DESC{limit_sql}"""
        elif 'san pham' in q or 'mat hang' in q:
            sql = f"""SELECT p.name AS product, COALESCE(SUM(ABS(a.quantity)), 0) AS lost_units,
              COALESCE(SUM(ABS(a.value)), 0) AS shrink_loss
            FROM inventory.adjustments a JOIN master.products p ON p.id = a.product_id{ev_j}{wsql}
            GROUP BY p.id, p.name ORDER BY shrink_loss {direction}{limit_sql or ' LIMIT 15'}"""
        elif _store_group_intent(q) and resolved_store is None:
            sql = f"""SELECT s.name AS store, COALESCE(SUM(ABS(a.quantity)), 0) AS lost_units,
              COALESCE(SUM(ABS(a.value)), 0) AS shrink_loss
            FROM inventory.adjustments a JOIN master.stores s ON s.id = a.warehouse_id{ev_j}{wsql}
            GROUP BY s.id, s.name ORDER BY shrink_loss {direction}{limit_sql}"""
        else:
            sql = f"""SELECT COUNT(*) AS adjustments, COALESCE(SUM(ABS(a.quantity)), 0) AS lost_units,
              COALESCE(SUM(ABS(a.value)), 0) AS shrink_loss
            FROM inventory.adjustments a{ev_j}{wsql}"""
        return validate_sql(sql), scope + ' Thống kê điều chỉnh/hao hụt tồn kho thực tế (inventory.adjustments).'

    # ------------------------------------------------------------------
    # 8. Product Price List, Price History & Packaging / Shelf-Life Policies
    # ------------------------------------------------------------------
    if any(t in q for t in ('lich su gia', 'bien dong gia', 'thay doi gia')):
        resolved_prods = _resolve_products_from_text(question, catalog=catalog)
        pw = (' WHERE ' + (f'ph.product_id = {resolved_prods[0][0]}' if len(resolved_prods) == 1 else 'ph.product_id IN (' + ','.join(str(pid) for pid, _ in resolved_prods) + ')')) if resolved_prods else ''
        if where:
            dates = re.findall(r"DATE '(\d{4}-\d{2}-\d{2})'", where)
            if len(dates) == 2:
                d_c = f"ph.valid_from >= DATE '{dates[0]}' AND ph.valid_from < DATE '{dates[1]}'"
                pw = (pw + ' AND ' + d_c) if pw else (' WHERE ' + d_c)
        lim_p = limit_sql or ' LIMIT 24'
        sql = f"""SELECT p.name AS product, ph.valid_from, ph.unit_cost, ph.unit_price
        FROM reference.price_history ph JOIN master.products p ON p.id = ph.product_id{pw}
        ORDER BY ph.valid_from DESC, p.id{lim_p}"""
        return validate_sql(sql), 'Lịch sử điều chỉnh giá vốn & giá bán niêm yết theo kỳ (reference.price_history).'

    if (
        any(t in q for t in ('bang gia', 'gia ban', 'don gia', 'gia niem yet'))
        or (('san pham' in q or 'mat hang' in q) and any(t in q for t in ('dat nhat', 're nhat')))
        or ('gia' in q and 'hien tai' in q and 'ton kho' not in q and 'tra hang' not in q)
    ) and not any(t in q for t in ('doanh thu', 'gia von', 'loi nhuan gop', 'don hang trung binh')):
        resolved_prods = _resolve_products_from_text(question, catalog=catalog)
        pw = (' WHERE ' + (f'p.id = {resolved_prods[0][0]}' if len(resolved_prods) == 1 else 'p.id IN (' + ','.join(str(pid) for pid, _ in resolved_prods) + ')')) if resolved_prods else ''
        price_dir = 'ASC' if ('re nhat' in q or direction == 'ASC') else 'DESC'
        price_lim = limit_sql or (' LIMIT 1' if any(t in q for t in ('dat nhat', 're nhat')) else '')
        sql = f"""WITH latest AS (
          SELECT product_id, MAX(valid_from) AS valid_from FROM reference.price_history GROUP BY product_id
        )
        SELECT p.name AS product, c.name AS category, ph.unit_cost, ph.unit_price,
          ROUND((ph.unit_price - ph.unit_cost) * 100.0 / NULLIF(ph.unit_price, 0), 2) AS gross_margin_pct
        FROM master.products p JOIN master.categories c ON c.id = p.category_id
        JOIN latest l ON l.product_id = p.id
        JOIN reference.price_history ph ON ph.product_id = l.product_id AND ph.valid_from = l.valid_from{pw}
        ORDER BY ph.unit_price {price_dir}{price_lim}"""
        return validate_sql(sql), 'Bảng giá bán & giá vốn niêm yết hiện hành theo từng sản phẩm (reference.price_history).'

    if any(t in q for t in (
        'vong doi san pham', 'han su dung chuan', 'shelf life', 'quy cach nhap', 'quy cach dat hang',
        'boi so dat hang', 'chinh sach san pham', 'don vi ban',
        'han su dung ngan nhat', 'han su dung dai nhat', 'han su dung cac mat hang', 'han su dung la bao nhieu',
    )) or ('han su dung' in q and any(t in q for t in ('bao nhieu ngay', 'ngan nhat', 'dai nhat', 'quy cach'))):
        matched_cat_pol = _resolve_category_from_text(q, catalog)
        resolved_prods = [] if matched_cat_pol is not None else _resolve_products_from_text(question, catalog=catalog)
        pol_conds = []
        if resolved_prods:
            pol_conds.append(f'p.id = {resolved_prods[0][0]}' if len(resolved_prods) == 1 else 'p.id IN (' + ','.join(str(pid) for pid, _ in resolved_prods) + ')')
        if matched_cat_pol is not None:
            pol_conds.append(f'p.category_id = {matched_cat_pol[0]}')
        pw = (' WHERE ' + ' AND '.join(pol_conds)) if pol_conds else ''
        ord_col = 'pp.shelf_life_days ASC' if (direction == 'ASC' or 'ngan' in q) else 'pp.shelf_life_days DESC'
        sql = f"""SELECT p.name AS product, c.name AS category, pp.selling_unit, pp.purchase_multiple, pp.shelf_life_days
        FROM master.product_policies pp JOIN master.products p ON p.id = pp.product_id
        JOIN master.categories c ON c.id = p.category_id{pw}
        ORDER BY {ord_col}{limit_sql}"""
        return validate_sql(sql), 'Quy cách đóng gói, bội số đặt hàng NCC và vòng đời hạn sử dụng tiêu chuẩn (master.product_policies).'

    # ------------------------------------------------------------------
    # 2b. Combined Accounts Receivable (AR) + Accounts Payable (AP) snapshot
    # ------------------------------------------------------------------
    if 'phai thu' in q and 'phai tra' in q and not FORECAST_INTENT_RE.search(q):
        sql = (
            "SELECT COALESCE(SUM(CASE WHEN account_code = 'AR' THEN balance ELSE 0 END), 0) AS ar_outstanding, "
            "COALESCE(SUM(CASE WHEN account_code = 'AP' THEN -balance ELSE 0 END), 0) AS ap_outstanding "
            "FROM accounting.balance_cache"
        )
        return validate_sql(sql), 'Tổng công nợ phải thu khách hàng (AR) và công nợ phải trả nhà cung cấp (AP) tại mốc hiện hành (từ sổ cái kép).'

    # ------------------------------------------------------------------
    # 9. Product Categories (master.categories) — listing, inventory, revenue/profit/units
    # ------------------------------------------------------------------
    matched_cat = _resolve_category_from_text(q, catalog)
    has_cat_keyword = any(t in q for t in ('danh muc', 'nhom hang', 'nhom san pham', 'nganh hang')) or (matched_cat is not None and 'nhom ' in q)
    if has_cat_keyword or matched_cat is not None:
        if any(t in q for t in (
            'bao nhieu danh muc', 'bao nhieu nganh hang', 'bao nhieu nhom hang',
            'danh sach danh muc', 'danh sach cac danh muc', 'nhung danh muc',
            'cac danh muc', 'cac nhom hang', 'danh sach nhom hang',
        )) and not any(t in q for t in ('doanh thu', 'loi nhuan', 'gia von', 'so luong ban', 'ban chay', 'ton kho')):
            sql = """SELECT c.id AS category_id, c.name AS category, COUNT(p.id) AS products
            FROM master.categories c LEFT JOIN master.products p ON p.category_id = c.id
            GROUP BY c.id, c.name ORDER BY c.id"""
            return validate_sql(sql), 'Danh mục 6 ngành hàng đang kinh doanh trong hệ thống (master.categories).'

        if matched_cat is not None and not any(t in q for t in ('doanh thu', 'loi nhuan', 'gia von', 'so luong ban', 'ban chay', 'ban ra', 'ton kho', 'bien loi nhuan')):
            sql = f"""SELECT p.id AS product_id, p.name AS product, p.base_cost
            FROM master.products p WHERE p.category_id = {matched_cat[0]} ORDER BY p.id{limit_sql}"""
            return validate_sql(sql), f'Danh sách sản phẩm thuộc nhóm "{matched_cat[1]}".'

        if _is_available_inventory_intent(q):
            resolved_store = _safe_store()
            inv_conds = []
            if resolved_store is not None:
                inv_conds.append(f'b.warehouse_id = {resolved_store[0]}')
            if matched_cat is not None:
                inv_conds.append(f'p.category_id = {matched_cat[0]}')
            iw = (' WHERE ' + ' AND '.join(inv_conds)) if inv_conds else ''
            order_c = 'inventory_value' if 'gia tri' in q else 'available_qty'
            if matched_cat is not None and ('san pham' in q or 'mat hang' in q):
                sql = f"""SELECT p.name AS product, SUM(b.quantity - b.reserved) AS available_qty, SUM(b.value) AS inventory_value
                FROM inventory.balances b JOIN master.products p ON p.id = b.product_id{iw}
                GROUP BY p.id, p.name ORDER BY {order_c} {direction}{limit_sql}"""
            else:
                sql = f"""SELECT c.name AS category, SUM(b.quantity - b.reserved) AS available_qty, SUM(b.value) AS inventory_value
                FROM inventory.balances b JOIN master.products p ON p.id = b.product_id JOIN master.categories c ON c.id = p.category_id{iw}
                GROUP BY c.id, c.name ORDER BY {order_c} {direction}{limit_sql}"""
            return validate_sql(sql), 'Tồn kho khả dụng hiện tại theo danh mục sản phẩm (inventory.balances).'

        if any(t in q for t in ('doanh thu', 'loi nhuan gop', 'gia von', 'so luong', 'san luong', 'ban ra', 'ban chay', 'bien loi nhuan')):
            resolved_store = _safe_store()
            by_qty = any(w in q for w in ('so luong', 'san luong', 'ban ra', 'ban chay', 'ban cham')) and not any(w in q for w in ('doanh thu', 'loi nhuan gop', 'gia von'))
            is_gm = 'bien loi nhuan' in q
            metric_col = 'gross_margin_pct' if is_gm else ('units_sold' if by_qty else ('gross_profit' if 'loi nhuan gop' in q else ('cogs' if 'gia von' in q else 'net_sales')))
            wants_product_list = matched_cat is not None and (
                any(t in q for t in ('san pham', 'mat hang'))
                or not has_cat_keyword
                or (top is not None and not any(t in q for t in ('danh muc', 'nganh hang')))
            )
            if not channels and resolved_store is None and not _store_group_intent(q) and not _channel_group_intent(q):
                dp_conds = []
                if where:
                    dp_conds.append(where.replace('day', 'dp.day'))
                if matched_cat is not None:
                    dp_conds.append(f'p.category_id = {matched_cat[0]}')
                dw = (' WHERE ' + ' AND '.join('(' + c + ')' for c in dp_conds)) if dp_conds else ''
                sel_metrics = (
                    "COALESCE(SUM(dp.units), 0) AS units_sold, COALESCE(SUM(dp.net_sales), 0) AS net_sales, "
                    "COALESCE(SUM(dp.cogs), 0) AS cogs, COALESCE(SUM(dp.net_sales - dp.cogs), 0) AS gross_profit, "
                    "ROUND(COALESCE(SUM(dp.net_sales - dp.cogs), 0) * 100.0 / NULLIF(SUM(dp.net_sales), 0), 2) AS gross_margin_pct"
                )
                if wants_product_list:
                    sql = f"""SELECT p.name AS product, {sel_metrics}
                    FROM dashboard_cache.daily_products dp JOIN master.products p ON p.id = dp.product_id{dw}
                    GROUP BY p.id, p.name ORDER BY {metric_col} {direction}{limit_sql}"""
                else:
                    sql = f"""SELECT c.name AS category, {sel_metrics}
                    FROM dashboard_cache.daily_products dp JOIN master.products p ON p.id = dp.product_id
                    JOIN master.categories c ON c.id = p.category_id{dw}
                    GROUP BY c.id, c.name ORDER BY {metric_col} {direction}{limit_sql}"""
                return validate_sql(sql), scope + ' Thống kê theo danh mục sản phẩm (không VAT, đã trừ trả hàng; khớp tổng hợp ngày).'

            filters = []
            if where:
                filters.append(where.replace('day', 'e.occurred_at'))
            if ch_cond:
                filters.append(ch_cond)
            if resolved_store is not None:
                filters.append(f'o.store_id = {resolved_store[0]}')
            cte = _entries_cte(filters, with_products=True)
            cat_w = f' WHERE p.category_id = {matched_cat[0]}' if matched_cat is not None else ''
            if wants_product_list:
                sql = f"""{cte}
                SELECT p.name AS product,
                  COALESCE(SUM(e.units_sold), 0) AS units_sold,
                  COALESCE(SUM(e.net_sales), 0) AS net_sales,
                  COALESCE(SUM(e.cogs), 0) AS cogs,
                  COALESCE(SUM(e.net_sales - e.cogs), 0) AS gross_profit,
                  ROUND(COALESCE(SUM(e.net_sales - e.cogs), 0) * 100.0 / NULLIF(SUM(e.net_sales), 0), 2) AS gross_margin_pct
                FROM entries e JOIN master.products p ON p.id = e.product_id{cat_w}
                GROUP BY p.id, p.name ORDER BY {metric_col} {direction}{limit_sql}"""
                return validate_sql(sql), scope + f' Xếp hạng sản phẩm thuộc nhóm "{matched_cat[1]}" (không VAT, đã trừ trả hàng).'
            sql = f"""{cte}
            SELECT c.name AS category,
              COALESCE(SUM(e.units_sold), 0) AS units_sold,
              COALESCE(SUM(e.net_sales), 0) AS net_sales,
              COALESCE(SUM(e.cogs), 0) AS cogs,
              COALESCE(SUM(e.net_sales - e.cogs), 0) AS gross_profit,
              ROUND(COALESCE(SUM(e.net_sales - e.cogs), 0) * 100.0 / NULLIF(SUM(e.net_sales), 0), 2) AS gross_margin_pct
            FROM entries e JOIN master.products p ON p.id = e.product_id
            JOIN master.categories c ON c.id = p.category_id{cat_w}
            GROUP BY c.id, c.name ORDER BY {metric_col} {direction}{limit_sql}"""
            return validate_sql(sql), scope + ' Thống kê theo danh mục sản phẩm (không VAT, đã trừ trả hàng).'

    # ------------------------------------------------------------------
    # 10. Customer Loyalty Tiers, Points & Activity Status (no phone column!)
    # ------------------------------------------------------------------
    if any(t in q for t in ('hang thanh vien', 'diem tich luy', 'tich diem', 'hang khach hang', 'kim cuong', 'khach vang', 'khach bac', 'loyalty')):
        if any(t in q for t in ('top', 'nhieu nhat', 'cao nhat', 'danh sach', 'khach hang nao')):
            lim_c = limit_sql or ' LIMIT 10'
            sql = f"""SELECT customer_id, name AS customer, segment AS group_name, member_tier, total_visits, points_earned, total_spending AS net_sales
            FROM sales.customer_loyalty ORDER BY points_earned {direction}{lim_c}"""
            return validate_sql(sql), 'Xếp hạng khách hàng thân thiết theo điểm tích lũy và tổng chi tiêu (sales.customer_loyalty).'
        sql = """SELECT member_tier AS group_name, COUNT(*) AS customers, COALESCE(SUM(total_spending), 0) AS net_sales,
          COALESCE(SUM(points_earned), 0) AS points_earned
        FROM sales.customer_loyalty GROUP BY member_tier ORDER BY net_sales DESC"""
        return validate_sql(sql), 'Phân bố hạng thành viên và điểm tích lũy khách hàng (Kim cương / Vàng / Bạc / Thành viên).'

    if 'khach hang' in q and any(t in q for t in ('trang thai khach', 'trang thai hoat dong', 'dang hoat dong', 'ngung hoat dong', 'ngung mua')):
        sql = """SELECT status AS group_name, COUNT(*) AS customers, COALESCE(SUM(visits), 0) AS total_visits
        FROM analytics.customer_activity WHERE id > 0 GROUP BY status ORDER BY customers DESC"""
        return validate_sql(sql), 'Thống kê trạng thái hoạt động tệp khách hàng định danh (analytics.customer_activity).'

    # ------------------------------------------------------------------
    # 11. Suppliers Directory, Historical Purchase Orders (PO), Goods Receipts & Payments
    # ------------------------------------------------------------------
    resolved_sup_early = _resolve_supplier_from_text(q, catalog)
    if (
        any(t in q for t in ('nha cung cap', 'ncc'))
        or resolved_sup_early is not None
        or any(t in q for t in ('don mua hang', 'don dat mua', 'don dat hang mua', 'dat mua hang', 'nhap kho thuc te', 'phieu nhap kho', 'thanh toan ncc', 'chi tra nha cung cap'))
        or bool(re.search(r'\bpo\b', q))
    ):
        unknown_sup = _supplier_match_tokens_only(q, catalog)
        if unknown_sup:
            raise ValueError(
                f'Không tìm thấy nhà cung cấp khớp với "{unknown_sup}". '
                'Hãy hỏi "Danh sách nhà cung cấp" để xem tên 10 nhà cung cấp hiện hành.'
            )
        resolved_sup = resolved_sup_early
        resolved_store = _safe_store()

        if any(t in q for t in (
            'bao nhieu nha cung cap', 'danh sach nha cung cap', 'danh muc nha cung cap',
            'nhung nha cung cap', 'ky han thanh toan', 'cung cap nhom hang', 'thong tin nha cung cap',
        )):
            sw = f' WHERE id = {resolved_sup[0]}' if resolved_sup is not None else ''
            ord_s = 'terms_days DESC, id' if any(t in q for t in ('dai nhat', 'cao nhat', 'lau nhat')) else ('terms_days ASC, id' if any(t in q for t in ('ngan nhat', 'thap nhat')) else 'id')
            sql = f"""SELECT id AS supplier_id, name AS supplier, terms_days, supplied_categories
            FROM procurement.supplier_directory{sw} ORDER BY {ord_s}{limit_sql}"""
            return validate_sql(sql), 'Danh mục nhà cung cấp, kỳ hạn thanh toán (ngày) và nhóm hàng cung ứng.'

        if any(t in q for t in ('thanh toan', 'chi tra', 'da tra')) and (any(t in q for t in ('nha cung cap', 'ncc')) or resolved_sup is not None):
            conds = []
            if where:
                conds.append(where.replace('day', 'e.occurred_at'))
            if resolved_sup is not None:
                conds.append(f'po.supplier_id = {resolved_sup[0]}')
            wsql = (' WHERE ' + ' AND '.join('(' + c + ')' for c in conds)) if conds else ''
            ev_j = ' JOIN simulation.events e ON e.id = sp.id' if where else ''
            if resolved_sup is not None or _store_group_intent(q) is False:
                sql = f"""SELECT s.name AS supplier, COUNT(*) AS payments, COALESCE(SUM(sp.amount), 0) AS paid_amount
                FROM finance.supplier_payments sp
                JOIN procurement.goods_receipts gr ON gr.id = sp.invoice_id
                JOIN procurement.purchase_orders po ON po.id = gr.purchase_id
                JOIN master.suppliers s ON s.id = po.supplier_id{ev_j}{wsql}
                GROUP BY s.id, s.name ORDER BY paid_amount {direction}{limit_sql}"""
                return validate_sql(sql), scope + ' Tổng hợp tiền đã thanh toán cho nhà cung cấp (finance.supplier_payments).'

        if any(t in q for t in ('phieu nhap', 'nhap kho thuc te', 'goods receipt')):
            conds = []
            if where:
                conds.append(where.replace('day', 'e.occurred_at'))
            if resolved_sup is not None:
                conds.append(f'po.supplier_id = {resolved_sup[0]}')
            if resolved_store is not None:
                conds.append(f'po.warehouse_id = {resolved_store[0]}')
            wsql = (' WHERE ' + ' AND '.join('(' + c + ')' for c in conds)) if conds else ''
            ev_j = ' JOIN simulation.events e ON e.id = gr.id' if where else ''
            if _store_group_intent(q) and resolved_store is None:
                sql = f"""SELECT st.name AS store, COUNT(*) AS receipts, COALESCE(SUM(gr.quantity), 0) AS units_received,
                  COALESCE(SUM(gr.quantity * po.unit_cost), 0) AS receipt_value
                FROM procurement.goods_receipts gr JOIN procurement.purchase_orders po ON po.id = gr.purchase_id
                JOIN master.stores st ON st.id = po.warehouse_id{ev_j}{wsql}
                GROUP BY st.id, st.name ORDER BY receipt_value {direction}{limit_sql}"""
                return validate_sql(sql), scope + ' Thống kê nhập kho thực tế theo cửa hàng (procurement.goods_receipts).'
            sql = f"""SELECT s.name AS supplier, COUNT(*) AS receipts, COALESCE(SUM(gr.quantity), 0) AS units_received,
              COALESCE(SUM(gr.quantity * po.unit_cost), 0) AS receipt_value
            FROM procurement.goods_receipts gr JOIN procurement.purchase_orders po ON po.id = gr.purchase_id
            JOIN master.suppliers s ON s.id = po.supplier_id{ev_j}{wsql}
            GROUP BY s.id, s.name ORDER BY receipt_value {direction}{limit_sql}"""
            return validate_sql(sql), scope + ' Thống kê nhập kho thực tế theo nhà cung cấp (procurement.goods_receipts).'

        if any(t in q for t in ('don mua', 'don dat mua', 'don dat hang mua', 'dat mua', 'don nhap', 'gia tri mua', 'tong mua', 'po ')) or re.search(r'\bpo\b', q):
            conds = []
            if where:
                conds.append(where.replace('day', 'e.occurred_at'))
            if resolved_sup is not None:
                conds.append(f'po.supplier_id = {resolved_sup[0]}')
            if resolved_store is not None:
                conds.append(f'po.warehouse_id = {resolved_store[0]}')
            wsql = (' WHERE ' + ' AND '.join('(' + c + ')' for c in conds)) if conds else ''
            ev_j = ' JOIN simulation.events e ON e.id = po.id' if where else ''
            if 'trang thai' in q:
                sql = f"""SELECT CASE WHEN gr.id IS NOT NULL THEN 'Đã nhập kho' ELSE 'Đang chờ giao' END AS group_name,
                  COUNT(DISTINCT po.id) AS po_count, COALESCE(SUM(po.quantity), 0) AS units_ordered,
                  COALESCE(SUM(po.quantity * po.unit_cost), 0) AS po_value
                FROM procurement.purchase_orders po
                LEFT JOIN procurement.goods_receipts gr ON gr.purchase_id = po.id{ev_j}{wsql}
                GROUP BY CASE WHEN gr.id IS NOT NULL THEN 'Đã nhập kho' ELSE 'Đang chờ giao' END
                ORDER BY po_count DESC"""
                return validate_sql(sql), scope + ' Thống kê đơn đặt mua hàng (PO) theo trạng thái đã nhập kho / đang chờ giao.'
            if _store_group_intent(q) and resolved_store is None:
                sql = f"""SELECT st.name AS store, COUNT(*) AS po_count, COALESCE(SUM(po.quantity), 0) AS units_ordered,
                  COALESCE(SUM(po.quantity * po.unit_cost), 0) AS po_value
                FROM procurement.purchase_orders po JOIN master.stores st ON st.id = po.warehouse_id{ev_j}{wsql}
                GROUP BY st.id, st.name ORDER BY po_value {direction}{limit_sql}"""
            elif 'san pham' in q or 'mat hang' in q:
                sql = f"""SELECT p.name AS product, COUNT(*) AS po_count, COALESCE(SUM(po.quantity), 0) AS units_ordered,
                  COALESCE(SUM(po.quantity * po.unit_cost), 0) AS po_value
                FROM procurement.purchase_orders po JOIN master.products p ON p.id = po.product_id{ev_j}{wsql}
                GROUP BY p.id, p.name ORDER BY po_value {direction}{limit_sql or ' LIMIT 15'}"""
            elif not any(t in q for t in ('nha cung cap', 'ncc')) and resolved_sup is None:
                sql = f"""SELECT COUNT(*) AS po_count, COALESCE(SUM(po.quantity), 0) AS units_ordered,
                  COALESCE(SUM(po.quantity * po.unit_cost), 0) AS po_value
                FROM procurement.purchase_orders po{ev_j}{wsql}"""
            else:
                sql = f"""SELECT s.name AS supplier, COUNT(*) AS po_count, COALESCE(SUM(po.quantity), 0) AS units_ordered,
                  COALESCE(SUM(po.quantity * po.unit_cost), 0) AS po_value
                FROM procurement.purchase_orders po JOIN master.suppliers s ON s.id = po.supplier_id{ev_j}{wsql}
                GROUP BY s.id, s.name ORDER BY po_value {direction}{limit_sql}"""
            return validate_sql(sql), scope + ' Thống kê đơn đặt mua hàng (PO) đã phát sinh theo giá vốn nhập.'

    return None


def plan_offline_fallback_sql(question, stamp, catalog=None):
    """Best-effort semantic resolver for valid bare historical queries when LLM is unavailable."""
    from .sql_chat import _channel_intent, _resolve_store_from_text, _store_group_intent, normalize, validate_sql

    q = normalize(question)
    # Only engage on explicit all-history or clear complete-intent queries without ambiguous relative periods.
    has_all_history = any(t in q for t in ('toan bo', 'tu truoc den nay', 'luy ke', 'tat ca', 'tong cong', 'tu dau'))
    if not has_all_history:
        raise ValueError('Chưa hiểu câu hỏi. Ví dụ: Doanh thu tháng 10/2026 theo cửa hàng; số đơn hôm qua; tiền sẵn dùng hiện tại.')

    if 'don' in q and ('bao nhieu' in q or 'so don' in q):
        return validate_sql('SELECT COUNT(*) AS orders FROM sales.orders'), 'Tổng số đơn hàng toàn hệ thống từ khi vận hành đến mốc dữ liệu.'
    if 'tra hang' in q or 'hoan tra' in q:
        return validate_sql('SELECT COUNT(*) AS return_lines, COALESCE(SUM(quantity), 0) AS return_qty, COALESCE(SUM(net), 0) AS return_net FROM sales.returns'), 'Tổng trả hàng toàn lịch sử (chưa VAT).'
    if any(t in q for t in ('doanh thu', 'loi nhuan gop', 'gia von')):
        if _store_group_intent(q):
            return validate_sql(
                'SELECT s.name AS store, COALESCE(SUM(d.net_sales), 0) AS net_sales, COALESCE(SUM(d.net_sales - d.cogs), 0) AS gross_profit '
                'FROM dashboard_cache.daily_retail d JOIN master.stores s ON s.id = d.store_id GROUP BY s.id, s.name ORDER BY net_sales DESC'
            ), 'Tổng hợp doanh thu thuần và lợi nhuận gộp toàn lịch sử theo cửa hàng.'
        channels = _channel_intent(q)
        resolved_store = _resolve_store_from_text(q, catalog=catalog)
        conds = []
        if channels:
            vals = ', '.join("'" + c + "'" for c in sorted(channels))
            conds.append('d.channel = ' + vals if len(channels) == 1 else 'd.channel IN (' + vals + ')')
        if resolved_store is not None:
            conds.append(f'd.store_id = {resolved_store[0]}')
        dw = (' WHERE ' + ' AND '.join(conds)) if conds else ''
        return validate_sql(
            f'SELECT COALESCE(SUM(d.net_sales), 0) AS net_sales, COALESCE(SUM(d.cogs), 0) AS cogs, '
            f'COALESCE(SUM(d.net_sales - d.cogs), 0) AS gross_profit FROM dashboard_cache.daily_retail d{dw}'
        ), 'Tổng hợp doanh thu thuần, giá vốn và lợi nhuận gộp toàn lịch sử (khớp sổ cái).'

    raise ValueError('Chưa hiểu câu hỏi. Ví dụ: Doanh thu tháng 10/2026 theo cửa hàng; số đơn hôm qua; tiền sẵn dùng hiện tại.')
