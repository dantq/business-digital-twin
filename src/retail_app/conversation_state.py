"""Structured, versioned, thread-safe Multi-Turn Conversation State Engine (V7).

Replaces fragile string-fragment concatenation with a typed analytical state frame:
- Monotonically versioned `ConversationState` (`state_version`, `last_transition`)
- Per-session `threading.RLock` preventing concurrent race overwrites
- Explicit operation classification: `INIT`, `UPDATE`, `ADD`, `RESET`, `NOOP_CLARIFY`, `NOOP_ABSTAIN`
- Metric history & initial metric tracking ("Quay lại chỉ tiêu ban đầu", "Quay lại doanh thu")
- Dual/secondary metric tracking ("Bổ sung lợi nhuận gộp", "So sánh doanh thu và lợi nhuận gộp")
- Period comparison vs period swap separation ("Còn tháng trước?" vs "So với tháng trước?")
- Anaphora / pronoun resolution using active constraints & `last_result_reference`
- Cross-stream continuity across SQL, Deterministic Snapshot Tools, and RAG/BM25
- Strict 3-way confidence gating (`CONFIDENT`, `AMBIGUOUS`, `OUT_OF_SCOPE`)
"""
from __future__ import annotations

import copy
import re
import threading
from datetime import date
from typing import Any


# ---------------------------------------------------------------------------
# Per-Session Reentrant Lock Registry (Thread-Safe Concurrency Isolation)
# ---------------------------------------------------------------------------
_LOCKS_GUARD = threading.Lock()
_SESSION_LOCKS: dict[str, threading.RLock] = {}


def get_session_lock(session_id: str | None) -> threading.RLock:
    """Return a deterministic per-session reentrant lock."""
    key = str(session_id or '__anon__')
    with _LOCKS_GUARD:
        lock = _SESSION_LOCKS.get(key)
        if lock is None:
            if len(_SESSION_LOCKS) > 2048:
                # Prune unlocked entries only when registry grows large
                for old_k in list(_SESSION_LOCKS.keys())[:512]:
                    _SESSION_LOCKS.pop(old_k, None)
            lock = threading.RLock()
            _SESSION_LOCKS[key] = lock
        return lock


# ---------------------------------------------------------------------------
# Metric, Grouping, and Vietnamese Semantic Lexicons
# ---------------------------------------------------------------------------
METRIC_SPECS: dict[str, dict[str, str]] = {
    'net_sales': {'phrase': 'doanh thu thuần', 'short': 'doanh thu'},
    'gross_profit': {'phrase': 'lợi nhuận gộp', 'short': 'lợi nhuận gộp'},
    'cogs': {'phrase': 'giá vốn', 'short': 'giá vốn'},
    'orders': {'phrase': 'số đơn hàng', 'short': 'số đơn hàng'},
    'return_net': {'phrase': 'trả hàng', 'short': 'trả hàng'},
    'gross_margin_pct': {'phrase': 'biên lợi nhuận gộp', 'short': 'biên lợi nhuận gộp'},
    'avg_order_value': {'phrase': 'giá trị đơn hàng trung bình', 'short': 'giá trị đơn hàng trung bình'},
    'units_sold': {'phrase': 'số lượng bán', 'short': 'số lượng bán'},
    'available_qty': {'phrase': 'tồn kho khả dụng', 'short': 'tồn kho khả dụng'},
    'inventory_value': {'phrase': 'giá trị tồn kho', 'short': 'giá trị tồn kho'},
    'pnl': {'phrase': 'lãi lỗ', 'short': 'lãi lỗ'},
    'expenses': {'phrase': 'chi phí hoạt động', 'short': 'chi phí hoạt động'},
    'share_pct': {'phrase': 'tỷ trọng doanh thu', 'short': 'tỷ trọng doanh thu'},
    'liquidity': {'phrase': 'tiền mặt và ngân hàng hiện tại', 'short': 'thanh khoản'},
    'employee_sales': {'phrase': 'doanh thu thuần nhân viên', 'short': 'doanh thu nhân viên'},
    'employee_count': {'phrase': 'số lượng nhân viên', 'short': 'số lượng nhân viên'},
}

_METRIC_PHRASE_MAP: list[tuple[str, str]] = [
    ('bien loi nhuan gop', 'gross_margin_pct'),
    ('bien loi nhuan rong', 'pnl'),
    ('bien loi nhuan truoc thue', 'pnl'),
    ('bien loi nhuan', 'gross_margin_pct'),
    ('ty trong doanh thu', 'share_pct'),
    ('ty trong', 'share_pct'),
    ('gia tri don hang trung binh', 'avg_order_value'),
    ('don hang trung binh', 'avg_order_value'),
    ('gia tri don trung binh', 'avg_order_value'),
    ('loi nhuan gop', 'gross_profit'),
    ('lai gop', 'gross_profit'),
    ('gia von hang ban', 'cogs'),
    ('gia von', 'cogs'),
    ('doanh thu thuan', 'net_sales'),
    ('doanh thu', 'net_sales'),
    ('doanh so', 'net_sales'),
    ('tra hang', 'return_net'),
    ('hoan tra', 'return_net'),
    ('lai lo', 'pnl'),
    ('loi nhuan truoc thue', 'pnl'),
    ('loi nhuan rong', 'pnl'),
    ('chi phi hoat dong', 'expenses'),
    ('gia tri ton kho', 'inventory_value'),
    ('gia tri ton', 'inventory_value'),
    ('ton kho kha dung', 'available_qty'),
    ('ton kha dung', 'available_qty'),
    ('ton kho', 'available_qty'),
    ('so don hang', 'orders'),
    ('so luong don', 'orders'),
    ('so don', 'orders'),
    ('don hang', 'orders'),
    ('bao nhieu nhan vien', 'employee_count'),
    ('so luong nhan vien', 'employee_count'),
    ('so nhan vien', 'employee_count'),
    ('so luong ban', 'units_sold'),
    ('san luong', 'units_sold'),
    ('luong ban', 'units_sold'),
    ('ban ra', 'units_sold'),
    ('ban chay', 'units_sold'),
    ('chi phi', 'expenses'),
]

SALES_COMPATIBLE_METRICS = {
    'net_sales', 'gross_profit', 'cogs', 'orders', 'return_net',
    'gross_margin_pct', 'avg_order_value', 'units_sold', 'share_pct',
}

_GROUP_PHRASES = {
    'store': 'theo cửa hàng',
    'channel': 'theo kênh',
    'store_channel': 'theo cửa hàng và kênh',
    'product': 'theo sản phẩm',
    'category': 'theo danh mục sản phẩm',
    'day': 'theo ngày',
    'month': 'theo tháng',
    'warehouse': 'theo kho',
    'employee': 'theo nhân viên',
}

_SPECIALIZED_DOMAIN_MARKERS = (
    'khach hang', 'nha cung cap', 'ncc', 'phan khuc', 'phuong thuc',
    'xoa no', 'no xau', 'phi thanh toan', 'co cau chi phi', 'khoan gi',
    'tinh hinh kinh doanh', 'ket qua kinh doanh', 'ebitda',
    'bao nhieu cua hang', 'bao nhieu chi nhanh', 'danh sach cua hang', 'danh sach cac cua hang',
    'bao nhieu san pham', 'bao nhieu mat hang', 'danh sach san pham', 'danh sach mat hang',
    'bao nhieu khach hang', 'co may cua hang', 'co may san pham', 'co may nhan vien',
    'bang gia', 'gia ban', 'lich su gia', 'vong doi', 'quy cach', 'han su dung', 'chinh sach',
    'can doi ke toan', 'tai san', 'von chu so huu', 'tai khoan ke toan', 'so du tai khoan', 'bien dong tai khoan',
    'luu chuyen tien', 'thu chi tien', 'ky ke toan', 'khoa so', 'dong so', 'khau hao',
    'thue suat', 'quyet toan thue', 'thue gtgt', 'hoan tien', 'chiet khau', 'giam gia',
    'phan tich abc', 'pareto', 'dat giu', 'reserved', 'thieu hang', 'dut ke', 'hao hut', 'that thoat', 'dieu chinh',
    'danh muc', 'nhom hang', 'nganh hang', 'hang thanh vien', 'diem tich luy', 'loyalty',
    'don mua', 'phieu nhap', 'thanh toan cho', 'theo tung gio', 'theo gio', 'gio vang',
    'co so du lieu', 'he thong co', 'du lieu gi', 'hoi nhung cau hoi nao', 'xin chao', 'hello',
    'thanh khoan', 'tien mat', 'ngan hang',
)


def empty_conversation_state(session_id: str | None = None) -> dict[str, Any]:
    """Create a fresh structured ConversationState dictionary."""
    return {
        'session_id': session_id,
        'active_route': None,
        'domain_kind': 'structured',
        'intent': None,
        'metric': None,
        'secondary_metrics': [],
        'initial_metric': None,
        'metric_history': [],
        'date_range': None,
        'comparison_period': None,
        'compare_text': None,
        'branch': None,
        'channel': None,
        'filters': {},
        'group_by': None,
        'sort_by': 'DESC',
        'top_k': None,
        'selected_entities': [],
        'last_tool': None,
        'last_result_reference': None,
        'pending_clarification': None,
        'raw_last_question': '',
        'state_version': 0,
        'last_transition': None,
    }


def _extract_metrics_in_text(q: str) -> list[str]:
    """Extract ordered unique canonical metric keys mentioned in normalized text."""
    hits: list[tuple[int, str]] = []
    occupied: list[tuple[int, int]] = []
    # Match longest phrases first so 'bien loi nhuan gop' is not split into 'loi nhuan gop'
    for phrase, mkey in _METRIC_PHRASE_MAP:
        start = 0
        while True:
            idx = q.find(phrase, start)
            if idx < 0:
                break
            end = idx + len(phrase)
            # Word-boundary guard
            left_ok = idx == 0 or not q[idx - 1].isalnum()
            right_ok = end == len(q) or not q[end].isalnum()
            overlaps = any(not (end <= s or idx >= e) for s, e in occupied)
            if left_ok and right_ok and not overlaps:
                hits.append((idx, mkey))
                occupied.append((idx, end))
            start = end
    # Fallback shorthand "lợi nhuận" when not matching "lợi nhuận trước thuế/ròng/biên"
    if not any(m in {'gross_profit', 'pnl', 'gross_margin_pct'} for _, m in hits):
        m = re.search(r'\bloi nhuan\b(?!\s+(?:truoc thue|rong|ca nhan))', q)
        if m:
            idx, end = m.start(), m.end()
            if not any(not (end <= s or idx >= e) for s, e in occupied):
                hits.append((idx, 'gross_profit'))
    hits.sort(key=lambda item: item[0])
    out: list[str] = []
    for _, mk in hits:
        if mk not in out:
            out.append(mk)
    return out


def _extract_date_range_info(raw_q: str, stamp_date: date) -> dict[str, Any] | None:
    """Parse explicit or standalone relative time expression into structured range dict."""
    from .sql_chat import _parse_single_date_expr, _canonicalize_relative_time, normalize

    q = normalize(raw_q)
    # Strip multi-metric / noise suffixes before parsing single date
    q_clean = re.sub(r'\b(?:theo tung ngay|theo ngay|tung ngay|moi ngay|theo tung thang|theo thang|tung thang|moi thang)\b', '', q)
    q_clean = ' '.join(q_clean.split())

    # Special explicit format like t10/2026 or 10/2026 or q3/2026
    m_t = re.search(r'\bt(\d{1,2})[/\s-]+(\d{4})\b', q_clean)
    if m_t:
        m_val, y_val = int(m_t[1]), int(m_t[2])
        if 1 <= m_val <= 12:
            s = date(y_val, m_val, 1)
            e = date(y_val + m_val // 12, m_val % 12 + 1, 1)
            return {'start': s.isoformat(), 'end_exclusive': e.isoformat(), 'text': f'tháng {m_val} năm {y_val}', 'kind': 'month'}

    m_my = re.search(r'(?<![\d/-])\b(0?[1-9]|1[0-2])/(\d{4})\b', q_clean)
    if m_my and not re.search(r'\b(?:quy|q)\s*[1-4]/\d{4}\b', q_clean):
        m_val, y_val = int(m_my[1]), int(m_my[2])
        s = date(y_val, m_val, 1)
        e = date(y_val + m_val // 12, m_val % 12 + 1, 1)
        return {'start': s.isoformat(), 'end_exclusive': e.isoformat(), 'text': f'tháng {m_val} năm {y_val}', 'kind': 'month'}

    m_q = re.search(r'\bq([1-4])[/\s-]+(\d{4})\b', q_clean)
    if m_q:
        qv, yv = int(m_q[1]), int(m_q[2])
        sm = (qv - 1) * 3 + 1
        em = sm + 3
        s = date(yv, sm, 1)
        e = date(yv + (1 if em > 12 else 0), ((em - 1) % 12) + 1, 1)
        return {'start': s.isoformat(), 'end_exclusive': e.isoformat(), 'text': f'quý {qv} năm {yv}', 'kind': 'quarter'}

    # Validate explicit invalid calendar dates via period() first if date numbers exist
    from .sql_chat import period
    if re.search(r'\b(?:tu|ngay|thang|quy|nam)\s+(?:-?\d|\d{1,2}[/-])', q_clean):
        # Allow period() to raise ValueError for invalid calendar dates (31/11, month 13, future 2029)
        try:
            period(raw_q, stamp_date.isoformat())
        except ValueError as exc:
            # Propagate invalid date errors except ambiguous missing period without numbers
            if any(k in str(exc).lower() for k in ('hợp lệ', 'không hỗ trợ dữ liệu tương lai', 'trước ngày', 'mùa', 'mỗi câu hỏi')):
                raise

    # Single expression parse
    # Strip trailing ranking/filter noise so trailing words do not confuse regex
    parsed = None
    try:
        parsed = _parse_single_date_expr(raw_q, stamp_date)
    except ValueError as exc:
        raise ValueError('Ngày hoặc tháng/năm không hợp lệ; vui lòng kiểm tra lại (ví dụ: ngày 2026-10-15 hoặc tháng 10/2026).') from exc

    if parsed is None:
        if 'hien tai' in _canonicalize_relative_time(q):
            return {'start': None, 'end_exclusive': None, 'text': 'hiện tại', 'kind': 'current'}
        return None

    s, e, _lbl = parsed
    q_norm_c = _canonicalize_relative_time(q_clean)
    if re.search(
        r'(?:tu|trong khoang|giai doan)\s+(?:\d{4}-\d{2}-\d{2}\s+den\s+\d{4}-\d{2}-\d{2}|\d{1,2}[/-]\d{1,2}(?:[/-]\d{4})?\s+den\s+(?:ngay\s+)?\d{1,2}[/-]\d{1,2}[/-]\d{4}|thang\s+\d{1,2}(?:[/\s-]+(?:nam\s+)?\d{4})?\s+den\s+(?:het\s+)?thang\s+\d{1,2})',
        q_norm_c,
    ):
        e_inc = date.fromordinal(e.toordinal() - 1)
        return {'start': s.isoformat(), 'end_exclusive': e.isoformat(), 'text': f'từ {s} đến {e_inc}', 'kind': 'range'}
    if re.search(r'\bthang\s+\d{1,2}\b', q_norm_c) or 'thang truoc' in q_norm_c or 'thang nay' in q_norm_c:
        kind = 'relative_month' if ('thang truoc' in q_norm_c and not re.search(r'\bthang\s+\d', q_norm_c)) else 'month'
        return {'start': s.isoformat(), 'end_exclusive': e.isoformat(), 'text': f'tháng {s.month} năm {s.year}', 'kind': kind}
    if re.search(r'\bquy\s*[1-4]\b', q_norm_c):
        qv = (s.month - 1) // 3 + 1
        return {'start': s.isoformat(), 'end_exclusive': e.isoformat(), 'text': f'quý {qv} năm {s.year}', 'kind': 'quarter'}
    if re.search(r'\bnam\s+\d{4}\b', q_norm_c) or 'nam ngoai' in q_norm_c or 'nam nay' in q_norm_c:
        return {'start': s.isoformat(), 'end_exclusive': e.isoformat(), 'text': f'năm {s.year}', 'kind': 'year'}
    if re.search(r'\b(\d+)\s+ngay\s+(?:qua|gan nhat|gan day)\b', q_norm_c):
        m_d = re.search(r'\b(\d+)\s+ngay\s+(?:qua|gan nhat|gan day)\b', q_norm_c)
        n_d = int(m_d.group(1))
        return {'start': s.isoformat(), 'end_exclusive': e.isoformat(), 'text': f'{n_d} ngày qua', 'kind': 'relative_days'}
    return {'start': s.isoformat(), 'end_exclusive': e.isoformat(), 'text': f'ngày {s.isoformat()}', 'kind': 'day'}


def _shift_month(year: int, month: int, delta_months: int) -> tuple[int, int]:
    total = year * 12 + (month - 1) + delta_months
    return total // 12, (total % 12) + 1


def _shift_date_range(dr: dict[str, Any], delta_steps: int, kind_hint: str) -> dict[str, Any] | None:
    """Shift an active structured date_range back by 1 month/quarter/year."""
    if not dr or not dr.get('start'):
        return None
    s = date.fromisoformat(dr['start'])
    if kind_hint == 'year' or dr.get('kind') == 'year':
        ny = s.year + delta_steps
        return {
            'start': date(ny, 1, 1).isoformat(),
            'end_exclusive': date(ny + 1, 1, 1).isoformat(),
            'text': f'năm {ny}',
            'kind': 'year',
        }
    if kind_hint == 'quarter' or dr.get('kind') == 'quarter':
        cur_q = (s.month - 1) // 3 + 1
        tot_q = s.year * 4 + (cur_q - 1) + delta_steps
        nq_year, nq = tot_q // 4, (tot_q % 4) + 1
        sm = (nq - 1) * 3 + 1
        ns = date(nq_year, sm, 1)
        em_y, em_m = _shift_month(nq_year, sm, 3)
        ne = date(em_y, em_m, 1)
        return {'start': ns.isoformat(), 'end_exclusive': ne.isoformat(), 'text': f'quý {nq} năm {nq_year}', 'kind': 'quarter'}
    if dr.get('kind') in ('month', 'relative_month'):
        ny, nm = _shift_month(s.year, s.month, delta_steps)
        ey, em = _shift_month(ny, nm, 1)
        return {
            'start': date(ny, nm, 1).isoformat(),
            'end_exclusive': date(ey, em, 1).isoformat(),
            'text': f'tháng {nm} năm {ny}',
            'kind': 'month',
        }
    return None


def _shift_yoy_range(dr: dict[str, Any]) -> dict[str, Any] | None:
    """Return exact same calendar period 1 year earlier."""
    if not dr or not dr.get('start') or not dr.get('end_exclusive'):
        return None
    s = date.fromisoformat(dr['start'])
    e = date.fromisoformat(dr['end_exclusive'])
    try:
        s_prev = s.replace(year=s.year - 1)
    except ValueError:
        s_prev = date(s.year - 1, 2, 28)
    try:
        e_prev = e.replace(year=e.year - 1)
    except ValueError:
        e_prev = date(e.year - 1, 2, 28)
    kind = dr.get('kind', 'range')
    if kind in ('month', 'relative_month'):
        lbl = f'tháng {s_prev.month} năm {s_prev.year}'
    elif kind == 'quarter':
        qv = (s_prev.month - 1) // 3 + 1
        lbl = f'quý {qv} năm {s_prev.year}'
    elif kind == 'year':
        lbl = f'năm {s_prev.year}'
    else:
        e_inc = date.fromordinal(e_prev.toordinal() - 1)
        lbl = f'từ {s_prev.isoformat()} đến {e_inc.isoformat()}'
    return {'start': s_prev.isoformat(), 'end_exclusive': e_prev.isoformat(), 'text': lbl, 'kind': kind}


def _extract_top_entity_from_rows(rows: list[dict[str, Any]] | None, catalog: dict[str, Any] | None) -> dict[str, Any] | None:
    """Capture the top entity from executed SQL/Tool rows for pronoun resolution."""
    if not rows or not isinstance(rows, list) or not isinstance(rows[0], dict):
        return None
    first = rows[0]
    info: dict[str, Any] = {}
    if first.get('store_id') is not None:
        info['store_id'] = int(first['store_id'])
    if first.get('store'):
        sname = str(first['store'])
        info['store_name'] = sname
        if 'store_id' not in info and catalog:
            for sid, cname in catalog.get('stores', []):
                if cname == sname or sname.lower() in cname.lower():
                    info['store_id'] = int(sid)
                    break
    if first.get('product_id') is not None:
        info['product_id'] = int(first['product_id'])
    if first.get('product'):
        pname = str(first['product'])
        info['product_name'] = pname
        if 'product_id' not in info and catalog:
            for pid, cpname in catalog.get('products', []):
                if cpname == pname:
                    info['product_id'] = int(pid)
                    break
    if first.get('channel'):
        info['channel'] = str(first['channel']).upper()
    return info or None


def _format_date_phrase(dr: dict[str, Any] | None) -> str:
    if not dr:
        return ''
    kind = dr.get('kind')
    if kind == 'current':
        return 'hiện tại'
    s_str = dr.get('start')
    e_str = dr.get('end_exclusive')
    if s_str and e_str:
        s = date.fromisoformat(s_str)
        e = date.fromisoformat(e_str)
        e_inc = date.fromordinal(e.toordinal() - 1)
        if kind in ('month', 'relative_month'):
            return f'tháng {s.month} năm {s.year}'
        if kind == 'quarter':
            qv = (s.month - 1) // 3 + 1
            return f'quý {qv} năm {s.year}'
        if kind == 'year':
            return f'năm {s.year}'
        if kind == 'day' and s == e_inc:
            return f'ngày {s.isoformat()}'
        return f'từ {s.isoformat()} đến {e_inc.isoformat()}'
    return str(dr.get('text') or '').strip()


def compile_state_to_canonical_question(state: dict[str, Any]) -> str:
    """Compile a structured ConversationState into an unambiguous canonical Vietnamese query."""
    metric = state.get('metric') or 'net_sales'
    secondary = [m for m in (state.get('secondary_metrics') or []) if m != metric]
    grp = state.get('group_by')
    branch = state.get('branch')
    channel = state.get('channel')
    filters = state.get('filters') or {}
    dr = state.get('date_range')
    cmp_dr = state.get('comparison_period')
    top_k = state.get('top_k')
    sort_by = state.get('sort_by') or 'DESC'

    # Secondary metrics scorecard (e.g. "Doanh thu thuần và lợi nhuận gộp ...")
    if secondary and not cmp_dr:
        all_metrics = [metric] + secondary
        m_phrase = ' và '.join(METRIC_SPECS.get(m, {}).get('phrase', m) for m in all_metrics)
    else:
        m_phrase = METRIC_SPECS.get(metric, {}).get('phrase', 'doanh thu thuần')

    parts: list[str] = []
    if cmp_dr and dr:
        parts.append('So sánh')
        parts.append(m_phrase)
    else:
        if top_k is not None:
            parts.append(f'Top {int(top_k)}')
            if grp:
                parts.append(_GROUP_PHRASES.get(grp, f'theo {grp}'))
            parts.append(m_phrase)
            if sort_by == 'ASC':
                parts.append('thap nhat')
            else:
                parts.append('cao nhat')
        else:
            parts.append(m_phrase)

    if grp and (top_k is None or bool(cmp_dr)):
        parts.append(_GROUP_PHRASES.get(grp, f'theo {grp}'))

    if branch and branch.get('store_id') is not None:
        parts.append(f"cửa hàng {int(branch['store_id'])}")
    if channel:
        if isinstance(channel, (list, tuple, set)):
            parts.append('kênh ' + ' '.join(sorted(str(c) for c in channel)))
        else:
            parts.append(f'kênh {channel}')
    if filters.get('product_name'):
        parts.append(f"sản phẩm {filters['product_name']}")
    if filters.get('category_name'):
        parts.append(f"nhóm hàng {filters['category_name']}")
    if filters.get('order_status'):
        status_vi = {'CANCELLED': 'đã hủy', 'DELIVERED': 'thành công', 'LOST': 'bị mất do thiếu hàng'}.get(filters['order_status'], '')
        if status_vi:
            parts.append(status_vi)

    if cmp_dr and dr and dr.get('start') and cmp_dr.get('start'):
        if state.get('compare_text') and not top_k:
            parts.append(str(state['compare_text']))
        else:
            s1 = date.fromisoformat(cmp_dr['start'])
            e1_inc = date.fromordinal(date.fromisoformat(cmp_dr['end_exclusive']).toordinal() - 1)
            s2 = date.fromisoformat(dr['start'])
            e2_inc = date.fromordinal(date.fromisoformat(dr['end_exclusive']).toordinal() - 1)
            parts.append(f'từ {s1.isoformat()} đến {e1_inc.isoformat()} và từ {s2.isoformat()} đến {e2_inc.isoformat()}')
        if top_k is not None:
            parts.append(f'top {int(top_k)}')
        if sort_by == 'ASC':
            parts.append('thap nhat')
    elif dr:
        t_txt = _format_date_phrase(dr)
        if t_txt:
            parts.append(t_txt)

    if top_k is None and sort_by == 'ASC' and not cmp_dr:
        parts.append('thap nhat')

    out = ' '.join(p for p in parts if p).strip()
    if out and not out.startswith(('Top ', 'So sánh ')):
        out = out[0].lower() + out[1:]
    return out


def _detect_reset_targets(q: str) -> dict[str, bool]:
    """Identify explicit constraint-removal phrases ('Bỏ kênh Online', 'Bỏ lọc cửa hàng', 'Toàn chuỗi')."""
    targets = {'channel': False, 'branch': False, 'category': False, 'top_k': False, 'comparison': False, 'secondary_metrics': False}
    if any(p in q for p in (
        'bo kenh', 'bo loc kenh', 'khong loc kenh', 'xoa loc kenh', 'tat ca kenh', 'tat ca cac kenh', 'ca 3 kenh', 'toan bo kenh',
    )) or re.search(r'\bbo\s+(?:loc\s+)?kenh\s+(?:pos|online|b2b)\b', q):
        targets['channel'] = True
    if any(p in q for p in (
        'bo cua hang', 'bo chi nhanh', 'bo loc cua hang', 'bo loc chi nhanh', 'khong loc cua hang', 'khong loc chi nhanh',
        'toan chuoi', 'ca chuoi', 'toan he thong', 'mo rong ra toan', 'mo rong toan',
        'thay vi chi cua hang', 'thay vi chi chi nhanh', 'khong chi cua hang',
        'toan bo cac cua hang', 'ca 10 cua hang',
    )):
        targets['branch'] = True
    if any(p in q for p in (
        'bo nhom hang', 'bo loc nhom', 'bo danh muc', 'tat ca nhom hang', 'tat ca nganh hang', 'tat ca danh muc', 'ca 6 nhom', 'ca 6 nganh',
    )):
        targets['category'] = True
    if any(p in q for p in ('bo top', 'bo gioi han top', 'khong gioi han top', 'tat ca khong gioi han')):
        targets['top_k'] = True
    if any(p in q for p in ('bo so sanh', 'khong so sanh', 'chi xem mot ky', 'chi xem ky nay')):
        targets['comparison'] = True
    return targets


def _parse_metric_switch_and_revert(q: str, prev_state: dict[str, Any]) -> tuple[str | None, list[str], str | None]:
    """Detect revert commands, replace-metric ('thay X bang Y'), add-metric ('bo sung Y'), or dual-metric compare."""
    # Revert to initial or named prior metric
    if any(p in q for p in ('quay lai chi tieu ban dau', 'tro lai chi tieu ban dau', 've chi tieu ban dau', 'chi tieu luc dau', 'chi tieu ban dau')):
        init_m = prev_state.get('initial_metric')
        if not init_m:
            return None, [], 'AMBIGUOUS_REVERT'
        return init_m, [], 'RESET'

    if any(p in q for p in ('quay lai chi tieu truoc', 'tro lai chi tieu truoc', 'chi tieu truoc do')):
        hist_m = list(prev_state.get('metric_history') or [])
        if len(hist_m) >= 2:
            return hist_m[-2], [], 'RESET'
        return None, [], 'AMBIGUOUS_REVERT'

    # Explicit "Thay X bằng Y" / "Đổi từ X sang Y"
    m_repl = re.search(r'\b(?:thay|doi tu)\s+(.+?)\s+(?:bang|thanh|sang)\s+(.+?)(?:\s*$|\s+(?:thang|quy|nam|kenh|cua hang))', q)
    if m_repl:
        target_metrics = _extract_metrics_in_text(m_repl.group(2))
        if target_metrics:
            return target_metrics[0], [], 'UPDATE'

    # Explicit "Quay lại <M>"
    if any(q.startswith(p) or (' ' + p) in q for p in ('quay lai ', 'tro lai ', 'quay ve ', 've lai ')):
        found = _extract_metrics_in_text(q)
        if found:
            return found[0], [], 'RESET'

    # Explicit "Bổ sung <M>" / "Thêm <M>" / "Kèm theo <M>"
    if any(p in q for p in ('bo sung ', 'them cot ', 'them chi tieu ', 'kem theo ', 'cong them ')) or (
        q.startswith('them ') and bool(_extract_metrics_in_text(q))
    ):
        found = _extract_metrics_in_text(q)
        if found and prev_state.get('metric'):
            prev_m = prev_state['metric']
            prev_sec = list(prev_state.get('secondary_metrics') or [])
            new_sec = list(prev_sec)
            for fm in found:
                if fm != prev_m and fm not in new_sec:
                    new_sec.append(fm)
            return prev_m, new_sec, 'ADD'

    return None, [], None


def _build_transition_record(
    prev_state: dict[str, Any],
    next_state: dict[str, Any],
    op_type: str,
    cleared: list[str] | None = None,
) -> dict[str, Any]:
    tracked = ('metric', 'secondary_metrics', 'date_range', 'comparison_period', 'branch', 'channel', 'filters', 'group_by', 'sort_by', 'top_k')
    changed, retained = [], []
    cleared_list = list(cleared or [])
    for k in tracked:
        if prev_state.get(k) != next_state.get(k):
            changed.append(k)
            if prev_state.get(k) and not next_state.get(k) and k not in cleared_list:
                cleared_list.append(k)
        elif next_state.get(k) is not None and next_state.get(k) != [] and next_state.get(k) != {}:
            retained.append(k)
    return {
        'version_before': int(prev_state.get('state_version') or 0),
        'version_after': int(next_state.get('state_version') or 0),
        'op_type': op_type,
        'changed_fields': changed,
        'retained_fields': retained,
        'cleared_fields': cleared_list,
    }


def _legacy_specialized_followup(question: str, raw_last_q: str, prev_slots: dict[str, Any], history: list[Any], catalog: dict[str, Any]) -> tuple[str, bool, list[Any]] | None:
    """Cleanly handle follow-ups on specialized SQL domains outside the 5-tuple sales/order/returns schema."""
    from .sql_chat import (
        COMPARISON_INTENT_RE,
        _channel_group_intent,
        _extract_turn_slots,
        _replace_store_in_question,
        _replace_time_in_question,
        _resolve_store_from_text,
        _store_group_intent,
        normalize,
    )

    q_raw = str(question or '').strip()
    q = normalize(q_raw)
    cur = _extract_turn_slots(question)

    # Pure comparison metric switch ("So sánh doanh thu tháng 9 và tháng 10/2026" -> "Còn lợi nhuận gộp thì sao?")
    if prev_slots.get('compare_frag') and cur['metric'] and not cur['time_frag'] and not COMPARISON_INTENT_RE.search(q):
        parts = ['So sánh', cur['metric'], prev_slots.get('group_frag', ''), prev_slots.get('filter_frag', ''), prev_slots['compare_frag'], cur['sort_frag'] or prev_slots.get('sort_frag', '')]
        res = ' '.join(p for p in parts if p).strip()
        return res, True, history

    # Pure time-swap on nested/cashflow/specialized queries
    if not cur['metric'] and not cur['group_frag'] and not cur['filter_frag'] and cur['time_frag'] and raw_last_q:
        new_t = cur['time_frag']
        if normalize(new_t) == 'thang truoc' and prev_slots.get('time_frag'):
            m_prev = re.search(r'thang\s+(\d{1,2})(?:[/\s-]+(?:nam\s+)?(\d{4}))?', normalize(prev_slots['time_frag']))
            if m_prev:
                pm, py = int(m_prev[1]), int(m_prev[2] or date.today().year)
                nm, ny = (12, py - 1) if pm == 1 else (pm - 1, py)
                new_t = f'tháng {nm} năm {ny}'
        swapped = _replace_time_in_question(raw_last_q, prev_slots.get('raw_time_span', ''), new_t)
        if swapped and swapped != raw_last_q:
            return swapped, True, history

    # Pure store swap
    if not cur['metric'] and not cur['time_frag'] and raw_last_q:
        if any(t in q for t in ('toan bo cac cua hang', 'tat ca cua hang', 'ca 10 cua hang', 'toan chuoi')):
            swapped = _replace_store_in_question(raw_last_q, 'theo cửa hàng')
            if swapped:
                return swapped, True, history
        try:
            st_res = _resolve_store_from_text(q_raw, catalog=catalog)
        except ValueError:
            st_res = None
        if st_res is not None and not _store_group_intent(q) and not _channel_group_intent(q):
            swapped = _replace_store_in_question(raw_last_q, f'cửa hàng {st_res[0]}')
            if swapped:
                return swapped, True, history
    return None


def resolve_turn_with_state(
    question: str,
    session: dict[str, Any] | None,
    stamp_iso: str | None = None,
    catalog: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Resolve user utterance against ConversationState without mutating `session` in place.

    Returns dict with keys:
      - confidence: 'CONFIDENT' | 'AMBIGUOUS' | 'OUT_OF_SCOPE'
      - op_type: 'INIT' | 'UPDATE' | 'ADD' | 'RESET' | 'NOOP_CLARIFY' | 'NOOP_ABSTAIN'
      - effective_question: str
      - used_context: bool
      - candidate_state: dict (next state to commit upon successful execution)
      - transition: dict (state diff audit log)
      - error_message: str | None (present when AMBIGUOUS or OUT_OF_SCOPE)
      - clarification_context: dict | None (for AMBIGUOUS)
      - history: list
    """
    from .sql_chat import (
        COMPARISON_INTENT_RE,
        FORBIDDEN_SQL_RE,
        FORECAST_INTENT_RE,
        SHARE_RATIO_INTENT_RE,
        WRITE_VERBS_RE,
        _canonicalize_natural_question,
        _channel_group_intent,
        _channel_intent,
        _day_group_intent,
        _extract_turn_slots,
        _is_aov_intent,
        _is_available_inventory_intent,
        _is_liquidity_intent,
        _is_order_count_intent,
        _month_group_intent,
        _order_status_intent,
        _parse_comparison_periods,
        _ranking_direction,
        _resolve_products_from_text,
        _resolve_store_from_text,
        _store_group_intent,
        _top_n_limit,
        detect_unsupported_construct,
        normalize,
    )

    sess = session or {}
    history = list(sess.get('history') or [])
    prev_state = copy.deepcopy(sess.get('conversation_state') or empty_conversation_state())
    has_active_state = bool(prev_state.get('state_version', 0) > 0 and prev_state.get('metric'))
    q_raw = str(question or '').strip()
    canonical = _canonicalize_natural_question(q_raw)
    q = normalize(canonical)
    today_date = date.fromisoformat(str(stamp_iso or date.today().isoformat())[:10])

    def _abstain(msg: str) -> dict[str, Any]:
        unchanged = copy.deepcopy(prev_state)
        trans = _build_transition_record(prev_state, unchanged, 'NOOP_ABSTAIN')
        return {
            'confidence': 'OUT_OF_SCOPE',
            'op_type': 'NOOP_ABSTAIN',
            'effective_question': q_raw,
            'used_context': False,
            'candidate_state': unchanged,
            'transition': trans,
            'error_message': msg,
            'clarification_context': None,
            'history': history,
        }

    def _clarify(msg: str, missing_slot: str, used_ctx: bool = False) -> dict[str, Any]:
        unchanged = copy.deepcopy(prev_state)
        clar_ctx = {
            'domain': 'sql_slot_v7',
            'missing': missing_slot,
            'original_question': q_raw,
            'preserved_state_version': int(prev_state.get('state_version') or 0),
        }
        unchanged['pending_clarification'] = clar_ctx
        trans = _build_transition_record(prev_state, unchanged, 'NOOP_CLARIFY')
        return {
            'confidence': 'AMBIGUOUS',
            'op_type': 'NOOP_CLARIFY',
            'effective_question': q_raw,
            'used_context': used_ctx,
            'candidate_state': unchanged,
            'transition': trans,
            'error_message': msg,
            'clarification_context': clar_ctx,
            'history': history,
        }

    # ------------------------------------------------------------------
    # Gate 1: Strict Security / Out-of-Scope Gate (Never mutate state)
    # ------------------------------------------------------------------
    if WRITE_VERBS_RE.search(q):
        return _abstain('Chatbot chỉ hỗ trợ đọc dữ liệu.')
    if FORBIDDEN_SQL_RE.search(q):
        return _abstain('Truy vấn chứa từ khóa hoặc bảng hệ thống không được phép.')
    unsup = detect_unsupported_construct(canonical)
    if unsup is not None:
        return _abstain(unsup['message'])
    if FORECAST_INTENT_RE.search(q):
        return _abstain('Chatbot chỉ truy vấn dữ liệu thực tế đã ghi nhận; hãy xem mục Dự báo trên dashboard.')

    # ------------------------------------------------------------------
    # Gate 2: Resolve Pending Clarification (short follow-up answer)
    # ------------------------------------------------------------------
    pending_clar = sess.get('pending_clarification') or prev_state.get('pending_clarification')
    if pending_clar and len(q.split()) <= 8:
        dom = pending_clar.get('domain')
        if dom == 'forecast':
            lbl = 'ngày mai' if pending_clar.get('tomorrow') else f"{pending_clar.get('days', 7)} ngày tới"
            if any(t in q for t in ('doanh thu', 'doanh so', 'tien ban')):
                eff = f'Dự báo doanh thu {lbl}'
                return {'confidence': 'CONFIDENT', 'op_type': 'UPDATE', 'effective_question': eff, 'used_context': True,
                        'candidate_state': prev_state, 'transition': _build_transition_record(prev_state, prev_state, 'UPDATE'),
                        'error_message': None, 'clarification_context': None, 'history': history}
            if any(t in q for t in ('san luong', 'luong ban', 'so luong')):
                eff = f'Dự báo lượng bán {lbl}'
                return {'confidence': 'CONFIDENT', 'op_type': 'UPDATE', 'effective_question': eff, 'used_context': True,
                        'candidate_state': prev_state, 'transition': _build_transition_record(prev_state, prev_state, 'UPDATE'),
                        'error_message': None, 'clarification_context': None, 'history': history}
            if any(t in q for t in ('dong tien', 'thanh khoan')):
                eff = 'Dự báo dòng tiền 13 tuần tới'
                return {'confidence': 'CONFIDENT', 'op_type': 'UPDATE', 'effective_question': eff, 'used_context': True,
                        'candidate_state': prev_state, 'transition': _build_transition_record(prev_state, prev_state, 'UPDATE'),
                        'error_message': None, 'clarification_context': None, 'history': history}
            if any(t in q for t in ('nhap hang', 'ton kho')):
                eff = 'Đề xuất nhập hàng tồn kho'
                return {'confidence': 'CONFIDENT', 'op_type': 'UPDATE', 'effective_question': eff, 'used_context': True,
                        'candidate_state': prev_state, 'transition': _build_transition_record(prev_state, prev_state, 'UPDATE'),
                        'error_message': None, 'clarification_context': None, 'history': history}
        elif dom == 'anomaly':
            days_h = pending_clar.get('days', 14)
            for kw, vn in [('doanh thu', 'doanh thu'), ('loi nhuan', 'lợi nhuận gộp'), ('gia von', 'giá vốn'), ('san luong', 'lượng bán'), ('luong ban', 'lượng bán'), ('so luong', 'lượng bán')]:
                if kw in q:
                    eff = f'Bất thường {vn} {days_h} ngày gần đây'
                    return {'confidence': 'CONFIDENT', 'op_type': 'UPDATE', 'effective_question': eff, 'used_context': True,
                            'candidate_state': prev_state, 'transition': _build_transition_record(prev_state, prev_state, 'UPDATE'),
                            'error_message': None, 'clarification_context': None, 'history': history}
        elif dom == 'sql_slot':
            cur_slot = _extract_turn_slots(question)
            if not (cur_slot['metric'] and cur_slot['time_frag']):
                missing = pending_clar.get('missing')
                if missing == 'period' and (cur_slot['time_frag'] or re.search(r'\b(thang|quy|nam|ngay|hom qua|hom nay|tuan)\b', q)):
                    base_q = str(pending_clar.get('base_question', '')).strip().rstrip('?.!')
                    if base_q:
                        eff = f'{base_q} {q_raw}'.strip()
                        return resolve_turn_with_state(eff, {'history': [], 'conversation_state': empty_conversation_state(prev_state.get('session_id'))}, stamp_iso=stamp_iso, catalog=catalog) | {'used_context': True}
                elif missing == 'share_dim':
                    m_pref = pending_clar.get('metric_prefix', 'Tỷ trọng doanh thu')
                    t_frag = pending_clar.get('time_frag', 'tháng 10/2026')
                    if 'kenh' in q:
                        eff = f'{m_pref} theo kênh {t_frag}'.strip()
                        return {'confidence': 'CONFIDENT', 'op_type': 'UPDATE', 'effective_question': eff, 'used_context': True,
                                'candidate_state': prev_state, 'transition': _build_transition_record(prev_state, prev_state, 'UPDATE'),
                                'error_message': None, 'clarification_context': None, 'history': history}
                    if 'cua hang' in q or 'chi nhanh' in q:
                        eff = f'{m_pref} theo cửa hàng {t_frag}'.strip()
                        return {'confidence': 'CONFIDENT', 'op_type': 'UPDATE', 'effective_question': eff, 'used_context': True,
                                'candidate_state': prev_state, 'transition': _build_transition_record(prev_state, prev_state, 'UPDATE'),
                                'error_message': None, 'clarification_context': None, 'history': history}
                    if 'tra hang' in q or 'hoan tra' in q:
                        eff = f'Tỷ lệ trả hàng theo kênh {t_frag}'.strip()
                        return {'confidence': 'CONFIDENT', 'op_type': 'UPDATE', 'effective_question': eff, 'used_context': True,
                                'candidate_state': prev_state, 'transition': _build_transition_record(prev_state, prev_state, 'UPDATE'),
                                'error_message': None, 'clarification_context': None, 'history': history}
                    if 'bien loi nhuan' in q or 'loi nhuan' in q:
                        eff = f'Biên lợi nhuận gộp theo cửa hàng {t_frag}'.strip()
                        return {'confidence': 'CONFIDENT', 'op_type': 'UPDATE', 'effective_question': eff, 'used_context': True,
                                'candidate_state': prev_state, 'transition': _build_transition_record(prev_state, prev_state, 'UPDATE'),
                                'error_message': None, 'clarification_context': None, 'history': history}
                elif missing == 'store':
                    try:
                        resolved_st = _resolve_store_from_text(q_raw, catalog=catalog)
                    except ValueError:
                        resolved_st = None
                    if resolved_st is not None or _store_group_intent(q):
                        m_phr = pending_clar.get('metric_phrase', 'Doanh thu')
                        t_frag = pending_clar.get('time_frag', 'tháng 10/2026')
                        eff = f'{m_phr} {q_raw} {t_frag}'.strip()
                        return {'confidence': 'CONFIDENT', 'op_type': 'UPDATE', 'effective_question': eff, 'used_context': True,
                                'candidate_state': prev_state, 'transition': _build_transition_record(prev_state, prev_state, 'UPDATE'),
                                'error_message': None, 'clarification_context': None, 'history': history}
        elif dom == 'sql_slot_v7' and has_active_state:
            # Complete missing branch, period, group_by, or metric requested in clarification
            miss = pending_clar.get('missing')
            if miss == 'branch':
                resolved_st = _resolve_store_from_text(q_raw, catalog=catalog)
                if resolved_st is not None:
                    nxt = copy.deepcopy(prev_state)
                    nxt['branch'] = {'store_id': int(resolved_st[0]), 'store_name': str(resolved_st[1])}
                    if nxt.get('group_by') == 'store':
                        nxt['group_by'] = None
                        nxt['top_k'] = None
                    elif nxt.get('group_by') == 'store_channel':
                        nxt['group_by'] = 'channel'
                        nxt['top_k'] = None
                    nxt['pending_clarification'] = None
                    nxt['state_version'] = int(prev_state.get('state_version') or 0) + 1
                    eff = compile_state_to_canonical_question(nxt)
                    return {'confidence': 'CONFIDENT', 'op_type': 'UPDATE', 'effective_question': eff, 'used_context': True,
                            'candidate_state': nxt, 'transition': _build_transition_record(prev_state, nxt, 'UPDATE'),
                            'error_message': None, 'clarification_context': None, 'history': history}
            elif miss == 'group_by':
                new_grp = 'store' if _store_group_intent(q) or 'cua hang' in q else ('channel' if _channel_group_intent(q) or 'kenh' in q else ('product' if 'san pham' in q else None))
                if new_grp:
                    nxt = copy.deepcopy(prev_state)
                    nxt['group_by'] = new_grp
                    top_orig = _top_n_limit(normalize(pending_clar.get('original_question', '')))
                    if top_orig is not None:
                        nxt['top_k'] = top_orig
                    nxt['pending_clarification'] = None
                    nxt['state_version'] = int(prev_state.get('state_version') or 0) + 1
                    eff = compile_state_to_canonical_question(nxt)
                    return {'confidence': 'CONFIDENT', 'op_type': 'UPDATE', 'effective_question': eff, 'used_context': True,
                            'candidate_state': nxt, 'transition': _build_transition_record(prev_state, nxt, 'UPDATE'),
                            'error_message': None, 'clarification_context': None, 'history': history}

    # ------------------------------------------------------------------
    # Gate 3: Under-specified Ambiguity Detection on Arbitrary Clauses
    # ------------------------------------------------------------------
    ambiguous_branch_ref = (
        any(p in q for p in ('chi nhanh khac', 'cua hang khac', 'chi nhanh nao khac', 'cua hang nao khac'))
        and _resolve_store_from_text(re.sub(r'\b(?:chi nhanh|cua hang)\s+(?:nao\s+)?khac\b', '', q), catalog=catalog) is None
    )
    if ambiguous_branch_ref:
        return _clarify(
            'Bạn muốn áp dụng các điều kiện hiện tại cho cửa hàng/chi nhánh nào (ví dụ: cửa hàng 1..10 hoặc tên quận/tuyến đường)?',
            missing_slot='branch',
            used_ctx=False,
        )

    if any(p in q for p in ('ky khac', 'thang khac', 'thoi gian khac', 'chi tieu khac')) and not _extract_metrics_in_text(q):
        return _clarify(
            'Bạn muốn chuyển sang khoảng thời gian hoặc chỉ tiêu cụ thể nào (ví dụ: tháng 9/2026 hoặc lợi nhuận gộp)?',
            missing_slot='period' if 'ky' in q or 'thang' in q or 'thoi gian' in q else 'metric',
            used_ctx=False,
        )

    # Pronoun detection with strict word boundaries & plural-vs-singular disambiguation
    # Plural ("các chi nhánh đó" / "những cửa hàng đó") retains GROUP BY store instead of narrowing to top-1!
    has_plural_store_pronoun = bool(re.search(r'\b(?:cac|nhung|tat ca)\s+(?:cua hang|chi nhanh|kho)\s+(?:do|nay)\b', q))
    has_store_pronoun = (
        not has_plural_store_pronoun
        and bool(re.search(r'\b(?:cua hang do|cua hang nay|chi nhanh do|chi nhanh nay|kho do|kho nay)\b', q))
    )
    has_prod_pronoun = bool(re.search(r'\b(?:san pham nay|san pham do|mat hang nay|mat hang do|loai nay|cua no)\b', q))
    has_cat_pronoun = bool(re.search(r'\b(?:nhom hang nay|nhom hang do|nhom nay|nhom do|nganh hang nay|nganh hang do|danh muc nay|danh muc do)\b', q))
    has_cond_pronoun = bool(re.search(r'\b(?:cung dieu kien do|dieu kien do|giu cac dieu kien cu|cac dieu kien cu|giu nguyen dieu kien)\b', q))

    # Bridge cues indicating conversational continuation
    followup_bridge_starts = (
        'con ', 'the ', 'vay ', 'rieng ', 'chi lay ', 'chi xem ', 'chi tinh ', 'chi loc ',
        'tach theo ', 'chia theo ', 'chia them ', 'nhom theo ', 'loc theo ', 'loc rieng ', 'lay top ', 'lay ',
        'chuyen sang ', 'doi sang ', 'thay ', 'bo sung ', 'them ', 'quay lai ', 'tro lai ',
        'bo ', 'khong loc ', 'so voi ', 'doi chieu voi ', 'xep theo ', 'sap xep theo ',
        'di sau vao ', 'rut gon ', 'mo rong ', 'trong nhom ',
        'khong,', 'khong ', 'y toi la ', 'cung dieu kien', 'giu cac dieu kien',
    )
    starts_with_bridge = any(q.startswith(p) for p in followup_bridge_starts)
    has_inline_bridge = (
        starts_with_bridge
        or 'thi sao' in q
        or has_cond_pronoun
        or has_store_pronoun
        or has_plural_store_pronoun
        or has_prod_pronoun
        or has_cat_pronoun
        or any(p in q for p in (
            'chuyen sang ', 'doi sang ', 'quay lai ', 'tro lai ', 'bo sung ',
            'chia theo ', 'chia them ', 'tach theo ', 'nhom theo ', 'loc theo ', 'loc rieng ',
            'chi lay ', 'chi xem ', 'chi tinh ', 'rieng ', 'lay top ', 'rut gon ', 'mo rong ', 'di sau vao ',
            'xep theo ', 'bo kenh ', 'bo loc ', 'so voi ', 'doi chieu ',
        ))
    )

    # Parse extracted cues from current utterance
    # Substitute explicit store/product pronouns first if deterministically resolvable
    q_for_parse = q_raw
    resolved_pronoun_store: tuple[int, str] | None = None
    resolved_pronoun_prod: tuple[int, str] | None = None
    if has_store_pronoun:
        ref_branch = prev_state.get('branch')
        last_ref = prev_state.get('last_result_reference') or {}
        ref_as_of = last_ref.get('as_of')
        stale_ref = bool(ref_as_of and stamp_iso and str(ref_as_of)[:10] != str(stamp_iso)[:10])
        top_ent = {} if stale_ref else (last_ref.get('top_entity') or {})
        if ref_branch and ref_branch.get('store_id') is not None:
            resolved_pronoun_store = (int(ref_branch['store_id']), str(ref_branch.get('store_name') or f"cửa hàng {ref_branch['store_id']}"))
        elif top_ent.get('store_id') is not None:
            resolved_pronoun_store = (int(top_ent['store_id']), str(top_ent.get('store_name') or f"cửa hàng {top_ent['store_id']}"))
        elif top_ent.get('store_name') and catalog:
            sname_low = str(top_ent['store_name']).lower()
            for csid, cname in catalog.get('stores', []):
                if cname.lower() == sname_low or sname_low in cname.lower():
                    resolved_pronoun_store = (int(csid), str(cname))
                    break
        if resolved_pronoun_store is None:
            return _clarify(
                'Chưa có cửa hàng cụ thể trong ngữ cảnh trước để tham chiếu "cửa hàng đó". Hãy nêu rõ mã hoặc tên cửa hàng (ví dụ: cửa hàng 1..10).',
                missing_slot='branch',
                used_ctx=False,
            )
        q_for_parse = re.sub(r'(?i)(?:cửa hàng đó|cua hang do|cửa hàng này|cua hang nay|chi nhánh đó|chi nhanh do|chi nhánh này|chi nhanh nay|kho đó|kho do|kho này|kho nay)', f"cửa hàng {resolved_pronoun_store[0]}", q_for_parse)

    if has_prod_pronoun:
        prev_prod_name = (prev_state.get('filters') or {}).get('product_name') or ''
        last_ref = prev_state.get('last_result_reference') or {}
        ref_as_of = last_ref.get('as_of')
        stale_ref = bool(ref_as_of and stamp_iso and str(ref_as_of)[:10] != str(stamp_iso)[:10])
        top_ent = {} if stale_ref else (last_ref.get('top_entity') or {})
        if not prev_prod_name and top_ent.get('product_name'):
            prev_prod_name = str(top_ent['product_name'])
        if prev_prod_name:
            resolved_pronoun_prod = (int(top_ent.get('product_id') or (prev_state.get('filters') or {}).get('product_id') or 0), prev_prod_name)
            q_for_parse = re.sub(r'(?i)(?:sản phẩm này|san pham nay|sản phẩm đó|san pham do|mặt hàng này|mat hang nay|mặt hàng đó|mat hang do|của nó|cua no|loại này|loai nay)', prev_prod_name, q_for_parse)
        elif not has_active_state:
            return _clarify(
                'Chưa có sản phẩm cụ thể trong lượt trước để tham chiếu. Hãy nêu rõ tên sản phẩm hoặc Top N sản phẩm.',
                missing_slot='product',
                used_ctx=False,
            )

    q_parsed_norm = normalize(_canonicalize_natural_question(q_for_parse))

    # Extract metrics, dates, channels, stores, grouping, top_k, sort_by from current utterance
    # Wait: if "Thay X bằng Y" appears, parse ONLY target Y for cur_metrics!
    repl_m, add_sec, m_op = _parse_metric_switch_and_revert(q_parsed_norm, prev_state)
    if m_op == 'AMBIGUOUS_REVERT':
        return _clarify(
            'Chưa có chỉ tiêu ban đầu trong phiên hiện tại để quay lại. Hãy nêu rõ chỉ tiêu muốn xem (ví dụ: Doanh thu thuần tháng 10/2026).',
            missing_slot='metric',
            used_ctx=False,
        )

    cur_metrics = _extract_metrics_in_text(q_parsed_norm)
    if _is_liquidity_intent(q_parsed_norm) and 'liquidity' not in cur_metrics:
        cur_metrics.append('liquidity')

    reset_targets = (
        _detect_reset_targets(q_parsed_norm)
        if has_active_state
        else {'channel': False, 'branch': False, 'category': False, 'top_k': False, 'comparison': False, 'secondary_metrics': False}
    )
    q_for_entity_extract = q_parsed_norm
    if reset_targets['channel']:
        q_for_entity_extract = re.sub(r'\bbo\s+(?:loc\s+)?kenh(?:\s+(?:pos|online|b2b))*\b', ' ', q_for_entity_extract)
    if reset_targets['branch']:
        q_for_entity_extract = re.sub(r'\bbo\s+(?:loc\s+)?(?:cua hang|chi nhanh|kho)(?:\s+\d+)?\b', ' ', q_for_entity_extract)
        q_for_entity_extract = re.sub(
            r'\bthay\s+vi\s+(?:chi\s+)?(?:cua hang|chi nhanh|kho)\b.*?(?=\bxem\b|\btinh\b|\blay\b|\btop\b|\btrong\b|\bthang\b|\bquy\b|\bnam\b|$)',
            ' ',
            q_for_entity_extract,
        )

    from .semantic_planner import _resolve_category_from_text
    cur_category = None if reset_targets['category'] else _resolve_category_from_text(q_parsed_norm, catalog)
    if cur_category is None and has_cat_pronoun and not reset_targets['category']:
        pf = prev_state.get('filters') or {}
        if pf.get('category_id') is not None and pf.get('category_name'):
            cur_category = (int(pf['category_id']), str(pf['category_name']))

    cur_channels = _channel_intent(q_for_entity_extract)
    cur_top = _top_n_limit(q_parsed_norm)
    cur_sort = _ranking_direction(q_parsed_norm)
    cur_store = resolved_pronoun_store
    if cur_store is None and not reset_targets['branch'] and not has_plural_store_pronoun:
        # Remove pronoun phrases temporarily when resolving store
        q_st_probe = re.sub(r'\b(?:cac|nhung|tat ca)?\s*(?:cua hang|chi nhanh|kho)\s+(?:do|nay)\b', '', q_for_entity_extract)
        # Validate explicit invalid store (e.g. store 99 or Đà Nẵng) immediately
        cur_store = _resolve_store_from_text(q_st_probe, catalog=catalog)

    cur_products: list[tuple[int, str]] = []
    if resolved_pronoun_prod is not None:
        cur_products = [resolved_pronoun_prod]
    elif ('san pham' in q_parsed_norm or 'mat hang' in q_parsed_norm) or not any(
        k in q_parsed_norm for k in ('cua hang', 'chi nhanh', 'kenh', 'don', 'lai lo', 'khach hang', 'nhan vien', 'chi phi', 'thanh khoan', 'ton kho')
    ):
        # Product resolution only if not general product group query
        if not any(p in q_parsed_norm for p in ('san pham nao', 'nhung san pham', 'dau la san pham')):
            cur_products = _resolve_products_from_text(q_for_parse, catalog=catalog)

    # Grouping dimension in current utterance (use q_for_entity_extract so stripped reset clauses like "thay vi chi cua hang" don't trigger store grouping)
    cur_group: str | None = None
    has_store_grp = _store_group_intent(q_for_entity_extract) and cur_store is None
    has_chan_grp = _channel_group_intent(q_for_entity_extract) and not cur_channels
    # Also handle explicit "Chia theo tất cả các kênh" even if previous channel was ONLINE
    if _channel_group_intent(q_for_entity_extract) and not cur_channels:
        has_chan_grp = True
    if has_store_grp and has_chan_grp:
        cur_group = 'store_channel'
    elif has_store_grp:
        cur_group = 'store'
    elif has_chan_grp:
        cur_group = 'channel'
    elif 'san pham' in q_parsed_norm or 'mat hang' in q_parsed_norm:
        if any(t in q_parsed_norm for t in ('theo san pham', 'tung san pham', 'moi san pham', 'ban chay', 'ban cham', 'san pham dau tien', 'san pham nao', 'mat hang nao')) or cur_top is not None or not cur_products:
            if not cur_products:
                cur_group = 'product'
    elif cur_category is None and any(t in q_parsed_norm for t in ('theo nhom hang', 'tung nhom hang', 'nhom hang', 'theo nganh hang', 'tung nganh hang', 'nganh hang', 'theo danh muc', 'tung danh muc')):
        cur_group = 'category'
    elif _day_group_intent(q_parsed_norm):
        cur_group = 'day'
    elif _month_group_intent(q_parsed_norm):
        cur_group = 'month'
    elif re.search(r'\bkho\b', q_parsed_norm.replace('ton kho', '')):
        cur_group = 'warehouse'
    elif 'nhan vien' in q_parsed_norm:
        cur_group = 'employee'

    # Comparison / dual-period / time extraction
    is_cmp_intent = bool(COMPARISON_INTENT_RE.search(q_parsed_norm))
    has_two_periods = False
    two_periods = None
    try:
        two_periods = _parse_comparison_periods(q_for_parse, today_date.isoformat())
        has_two_periods = True
    except ValueError:
        has_two_periods = False

    # Dual-metric "So sánh doanh thu và lợi nhuận gộp" (when NOT 2 periods / 2 stores / 2 channels)
    is_dual_metric_compare = (
        is_cmp_intent
        and not has_two_periods
        and len(cur_metrics) >= 2
        and cur_store is None
        and len(cur_channels) < 2
    )

    cur_date_range: dict[str, Any] | None = None
    if not has_two_periods and not is_cmp_intent:
        cur_date_range = _extract_date_range_info(q_for_parse, today_date)
    elif is_dual_metric_compare:
        cur_date_range = _extract_date_range_info(q_for_parse, today_date)

    # Check if this is a follow-up period comparison like "So với tháng trước thì sao?" or "So với cùng kỳ năm ngoái?"
    rel_cmp_mode: str | None = None
    explicit_cmp_target: dict[str, Any] | None = None
    if is_cmp_intent and not has_two_periods and not is_dual_metric_compare:
        if 'cung ky' in q_parsed_norm and any(t in q_parsed_norm for t in ('nam ngoai', 'nam truoc')):
            rel_cmp_mode = 'yoy'
        elif any(t in q_parsed_norm for t in ('thang truoc', 'ky truoc')):
            rel_cmp_mode = 'prev_period'
        elif 'quy truoc' in q_parsed_norm:
            rel_cmp_mode = 'prev_quarter'
        elif 'nam ngoai' in q_parsed_norm or 'nam truoc' in q_parsed_norm:
            rel_cmp_mode = 'prev_year'
        else:
            # e.g. "So với tháng 9/2026 thì sao?"
            tail_cmp = re.sub(r'(?i)^\s*(?:so\s+với|so\s+voi|đối\s+chiếu(?:\s+với)?|doi\s+chieu(?:\s+voi)?)\s+', '', q_for_parse)
            tail_cmp = re.sub(r'(?i)\s*(?:thì\s+sao|thi\s+sao)\s*\??\s*$', '', tail_cmp).strip()
            if tail_cmp:
                try:
                    explicit_cmp_target = _extract_date_range_info(tail_cmp, today_date)
                except ValueError:
                    explicit_cmp_target = None

    # ------------------------------------------------------------------
    # Gate 4: Empty Session Ambiguity Guard (No active prior state)
    # ------------------------------------------------------------------
    is_specialized_domain = any(t in q_parsed_norm for t in _SPECIALIZED_DOMAIN_MARKERS) or 'nhan vien' in q_parsed_norm or 'nhan su' in q_parsed_norm
    try:
        from .semantic_planner import parse_nested_entity_query
        from .advanced_analytics import parse_advanced_query
        if parse_nested_entity_query(q_for_parse) is not None:
            is_specialized_domain = True
        else:
            adv_hit = parse_advanced_query(q_for_parse)
            if adv_hit is not None and adv_hit.get('kind') != 'multi_metric':
                is_specialized_domain = True
    except ValueError:
        pass

    if not has_active_state and not sess.get('history'):
        # Detect incomplete follow-up sent on an empty session
        is_bare_followup = (
            starts_with_bridge
            or has_cond_pronoun
            or q_parsed_norm.endswith('thi sao')
            or bool(m_op)
            or (bool(cur_metrics) and not cur_date_range and not cur_store and not cur_channels and not cur_group and not has_two_periods and not is_specialized_domain and cur_metrics[0] in SALES_COMPATIBLE_METRICS and q_parsed_norm.startswith(('chuyen sang ', 'doi sang ', 'thay ', 'bo sung ', 'quay lai ')))
            or (not cur_metrics and not is_specialized_domain and (cur_date_range is not None or cur_top is not None or cur_group is not None or cur_store is not None or bool(cur_channels)))
        )
        if is_bare_followup and not is_specialized_domain and not (cur_metrics and (cur_date_range or cur_store or cur_channels or cur_group or has_two_periods)):
            return _clarify(
                'Phiên hội thoại hiện chưa có ngữ cảnh trước đó. Hãy nêu rõ chỉ tiêu và khoảng thời gian (ví dụ: "Doanh thu theo cửa hàng tháng 10/2026").',
                missing_slot='initial_context',
                used_ctx=False,
            )

    # ------------------------------------------------------------------
    # Gate 5: Strict Anti-Bleeding Standalone Check
    # ------------------------------------------------------------------
    has_explicit_reset = has_active_state and any(reset_targets.values())
    has_standalone_metric_and_scope = (
        bool(cur_metrics)
        and (bool(cur_date_range) or has_two_periods or cur_store is not None or bool(cur_channels) or cur_group is not None)
        and not starts_with_bridge
        and not has_inline_bridge
        and not has_explicit_reset
        and not resolved_pronoun_store
        and not resolved_pronoun_prod
        and not m_op
    )
    if (is_specialized_domain and not has_inline_bridge and not has_explicit_reset) or has_standalone_metric_and_scope:
        # Standalone turn -> initialize fresh state cleanly (ZERO carryover!)
        nxt = empty_conversation_state(prev_state.get('session_id'))
        nxt['state_version'] = int(prev_state.get('state_version') or 0) + 1
        nxt['raw_last_question'] = q_for_parse
        nxt['active_route'] = 'sql'

        if is_specialized_domain or (is_cmp_intent and not is_dual_metric_compare and not has_two_periods):
            # Specialized SQL query (P&L, balance sheet, nested entity, multi-store comparison, etc.)
            nxt['domain_kind'] = 'specialized'
            nxt['metric'] = cur_metrics[0] if cur_metrics else 'specialized'
            nxt['initial_metric'] = nxt['metric']
            nxt['metric_history'] = [nxt['metric']]
            nxt['date_range'] = cur_date_range
            nxt['branch'] = {'store_id': int(cur_store[0]), 'store_name': str(cur_store[1])} if cur_store else None
            nxt['channel'] = next(iter(cur_channels)) if len(cur_channels) == 1 else (sorted(cur_channels) if cur_channels else None)
            if cur_category is not None:
                nxt['filters'] = dict(nxt.get('filters') or {}, category_id=int(cur_category[0]), category_name=str(cur_category[1]))
            nxt['group_by'] = cur_group
            nxt['top_k'] = cur_top
            nxt['sort_by'] = cur_sort
            trans = _build_transition_record(prev_state, nxt, 'INIT')
            nxt['last_transition'] = trans
            eff = q_for_parse if not is_dual_metric_compare else compile_state_to_canonical_question(nxt)
            return {
                'confidence': 'CONFIDENT',
                'op_type': 'INIT',
                'effective_question': q_for_parse,
                'used_context': bool(resolved_pronoun_store or resolved_pronoun_prod),
                'candidate_state': nxt,
                'transition': trans,
                'error_message': None,
                'clarification_context': None,
                'history': history,
            }

        # Structured standalone turn
        nxt['domain_kind'] = 'structured'
        primary_m = cur_metrics[0] if cur_metrics else 'net_sales'
        nxt['metric'] = primary_m
        nxt['secondary_metrics'] = cur_metrics[1:] if is_dual_metric_compare or len(cur_metrics) > 1 else []
        nxt['initial_metric'] = primary_m
        nxt['metric_history'] = [primary_m]
        if has_two_periods and two_periods is not None:
            (s1, e1, l1), (s2, e2, l2) = two_periods
            nxt['comparison_period'] = {'start': s1.isoformat(), 'end_exclusive': e1.isoformat(), 'text': l1, 'kind': 'range'}
            nxt['date_range'] = {'start': s2.isoformat(), 'end_exclusive': e2.isoformat(), 'text': l2, 'kind': 'range'}
            cmp_slot = _extract_turn_slots(q_for_parse)
            if cmp_slot.get('compare_frag'):
                nxt['compare_text'] = cmp_slot['compare_frag']
        else:
            nxt['date_range'] = cur_date_range
            nxt['compare_text'] = None
        nxt['branch'] = {'store_id': int(cur_store[0]), 'store_name': str(cur_store[1])} if cur_store else None
        nxt['channel'] = next(iter(cur_channels)) if len(cur_channels) == 1 else (sorted(cur_channels) if cur_channels else None)
        if cur_products:
            nxt['filters'] = {'product_id': cur_products[0][0], 'product_name': cur_products[0][1]}
        if cur_category is not None:
            nxt['filters'] = dict(nxt.get('filters') or {}, category_id=int(cur_category[0]), category_name=str(cur_category[1]))
        nxt['group_by'] = cur_group
        nxt['top_k'] = cur_top
        nxt['sort_by'] = cur_sort
        trans = _build_transition_record(prev_state, nxt, 'INIT')
        nxt['last_transition'] = trans
        eff = f'{cur_metrics[0]}'.strip()  # Keep canonical or original standalone text cleanly
        if is_dual_metric_compare:
            eff = compile_state_to_canonical_question(nxt)
        else:
            eff = q_for_parse
        return {
            'confidence': 'CONFIDENT',
            'op_type': 'INIT',
            'effective_question': eff,
            'used_context': bool(resolved_pronoun_store or resolved_pronoun_prod),
            'candidate_state': nxt,
            'transition': trans,
            'error_message': None,
            'clarification_context': None,
            'history': history,
        }

    # ------------------------------------------------------------------
    # Gate 6: Follow-Up State Transition on Active ConversationState
    # ------------------------------------------------------------------
    if not has_active_state:
        # Handle fallback if previous turn happened right after tool or raw slots without state
        prev_slots = sess.get('last_slots') or {}
        if prev_slots.get('last_question'):
            legacy_hit = _legacy_specialized_followup(q_for_parse, prev_slots['last_question'], prev_slots, history, catalog or {})
            if legacy_hit is not None:
                eff, used, h = legacy_hit
                nxt = copy.deepcopy(prev_state)
                nxt['state_version'] = int(prev_state.get('state_version') or 0) + 1
                nxt['raw_last_question'] = eff
                return {
                    'confidence': 'CONFIDENT',
                    'op_type': 'UPDATE',
                    'effective_question': eff,
                    'used_context': used,
                    'candidate_state': nxt,
                    'transition': _build_transition_record(prev_state, nxt, 'UPDATE'),
                    'error_message': None,
                    'clarification_context': None,
                    'history': h,
                }
        return _clarify(
            'Chưa có ngữ cảnh phiên trước đó; hãy nêu rõ chỉ tiêu và khoảng thời gian (ví dụ: "Doanh thu tháng 10/2026 theo kênh").',
            missing_slot='initial_context',
            used_ctx=False,
        )

    # Specialized active domain follow-up delegation (e.g., nested_entity, cashflow, comparison pairs)
    if prev_state.get('domain_kind') == 'specialized' and not m_op and not cur_channels and not has_explicit_reset and not rel_cmp_mode and not cur_category and not has_cat_pronoun and not has_plural_store_pronoun and not cur_top:
        prev_slots = sess.get('last_slots') or {}
        legacy_hit = _legacy_specialized_followup(q_for_parse, prev_state.get('raw_last_question') or prev_slots.get('last_question', ''), prev_slots, history, catalog or {})
        if legacy_hit is not None:
            eff, used, h = legacy_hit
            nxt = copy.deepcopy(prev_state)
            nxt['state_version'] = int(prev_state.get('state_version') or 0) + 1
            nxt['raw_last_question'] = eff
            if cur_store is not None:
                nxt['branch'] = {'store_id': int(cur_store[0]), 'store_name': str(cur_store[1])}
            if cur_date_range is not None:
                nxt['date_range'] = cur_date_range
            return {
                'confidence': 'CONFIDENT',
                'op_type': 'UPDATE',
                'effective_question': eff,
                'used_context': used,
                'candidate_state': nxt,
                'transition': _build_transition_record(prev_state, nxt, 'UPDATE'),
                'error_message': None,
                'clarification_context': None,
                'history': h,
            }

    # Apply structured transition operator onto prev_state
    nxt = copy.deepcopy(prev_state)
    nxt['domain_kind'] = 'structured'
    nxt['pending_clarification'] = None
    op_kinds: list[str] = []
    cleared_fields: list[str] = []

    # 6A. Metric transitions (revert / replace / add / update)
    if m_op == 'RESET' and repl_m:
        nxt['metric'] = repl_m
        nxt['secondary_metrics'] = []
        nxt['metric_history'] = list(prev_state.get('metric_history') or []) + [repl_m]
        op_kinds.append('RESET')
    elif m_op == 'ADD' and repl_m:
        nxt['metric'] = repl_m
        nxt['secondary_metrics'] = add_sec
        op_kinds.append('ADD')
    elif m_op == 'UPDATE' and repl_m:
        nxt['metric'] = repl_m
        nxt['secondary_metrics'] = []
        nxt['metric_history'] = list(prev_state.get('metric_history') or []) + [repl_m]
        op_kinds.append('UPDATE')
    elif is_dual_metric_compare:
        nxt['metric'] = cur_metrics[0]
        nxt['secondary_metrics'] = cur_metrics[1:]
        op_kinds.append('ADD')
    elif cur_metrics:
        new_m = cur_metrics[0]
        if len(cur_metrics) > 1:
            nxt['metric'] = new_m
            nxt['secondary_metrics'] = cur_metrics[1:]
            op_kinds.append('ADD')
        else:
            # Switch metric cleanly (preserving filters, date_range, comparison_period, branch, channel, group_by, top_k!)
            nxt['metric'] = new_m
            nxt['secondary_metrics'] = []
            nxt['metric_history'] = list(prev_state.get('metric_history') or []) + [new_m]
            op_kinds.append('UPDATE')

    # Domain incompatibility check when switching into chain-wide liquidity or store-only inventory
    target_m = nxt.get('metric')
    if target_m == 'liquidity' and (nxt.get('branch') or nxt.get('channel')) and cur_metrics and cur_metrics[0] == 'liquidity':
        return _abstain('Số dư tiền mặt và thanh khoản chỉ theo dõi tổng hợp toàn chuỗi, chưa tách theo cửa hàng hoặc kênh.')
    if target_m in ('available_qty', 'inventory_value') and nxt.get('channel') and not reset_targets['channel'] and 'ton' in q_parsed_norm and not cur_channels:
        # Switching from sales channel query to inventory requires clearing channel or clarifying
        if prev_state.get('metric') not in ('available_qty', 'inventory_value'):
            return _abstain('Tồn kho được quản lý theo kho/cửa hàng và sản phẩm, không phân bổ theo kênh bán.')

    # 6B. Date range & Comparison period transitions
    if reset_targets['comparison']:
        nxt['comparison_period'] = None
        nxt['compare_text'] = None
        cleared_fields.append('comparison_period')
        op_kinds.append('RESET')

    if rel_cmp_mode:
        base_dr = nxt.get('date_range')
        if not base_dr or not base_dr.get('start'):
            return _clarify(
                'Hãy nêu rõ kỳ thời gian hiện tại (ví dụ: tháng 10/2026) trước khi so sánh với tháng trước hoặc cùng kỳ năm ngoái.',
                missing_slot='period',
                used_ctx=True,
            )
        if rel_cmp_mode == 'yoy':
            cmp_target = _shift_yoy_range(base_dr)
        elif rel_cmp_mode == 'prev_quarter':
            cmp_target = _shift_date_range(base_dr, -1, 'quarter')
        elif rel_cmp_mode == 'prev_year':
            cmp_target = _shift_date_range(base_dr, -1, 'year')
        else:
            cmp_target = _shift_date_range(base_dr, -1, base_dr.get('kind', 'month'))
        if cmp_target is None:
            return _clarify(
                'Không xác định được kỳ đối chiếu tự động từ khoảng ngày hiện tại; hãy nêu rõ hai khoảng thời gian cần so sánh.',
                missing_slot='period',
                used_ctx=True,
            )
        nxt['comparison_period'] = cmp_target
        nxt['compare_text'] = None
        nxt['secondary_metrics'] = []
        op_kinds.append('ADD')
    elif explicit_cmp_target is not None:
        if not nxt.get('date_range') or not nxt['date_range'].get('start'):
            return _clarify(
                'Hãy nêu rõ kỳ thời gian ban đầu hoặc hai khoảng thời gian cần so sánh.',
                missing_slot='period',
                used_ctx=True,
            )
        nxt['comparison_period'] = explicit_cmp_target
        nxt['compare_text'] = None
        nxt['secondary_metrics'] = []
        op_kinds.append('ADD')
    elif cur_date_range is not None:
        if cur_date_range.get('kind') == 'relative_month' and prev_state.get('date_range') and prev_state['date_range'].get('kind') in ('month', 'relative_month'):
            shifted = _shift_date_range(prev_state['date_range'], -1, 'month')
            if shifted is not None:
                cur_date_range = shifted
        nxt['date_range'] = cur_date_range
        nxt['comparison_period'] = None  # Pure time swap resets previous side-by-side comparison
        nxt['compare_text'] = None
        op_kinds.append('UPDATE')

    # 6C. Reset targeted filters ("Bỏ kênh Online", "Bỏ lọc cửa hàng", "Bỏ top")
    if reset_targets['channel']:
        nxt['channel'] = None
        cleared_fields.append('channel')
        if any(p in q_parsed_norm for p in ('tat ca kenh', 'tat ca cac kenh', 'ca 3 kenh', 'toan bo kenh')) and not cur_group:
            nxt['group_by'] = 'channel'
        op_kinds.append('RESET')
    if reset_targets['branch']:
        nxt['branch'] = None
        cleared_fields.append('branch')
        if any(p in q_parsed_norm for p in ('toan bo cac cua hang', 'ca 10 cua hang')) and not cur_group:
            nxt['group_by'] = 'store'
        op_kinds.append('RESET')
    if reset_targets['category']:
        nf = dict(nxt.get('filters') or {})
        nf.pop('category_id', None)
        nf.pop('category_name', None)
        nxt['filters'] = nf
        cleared_fields.append('category')
        op_kinds.append('RESET')
    if reset_targets['top_k']:
        nxt['top_k'] = None
        cleared_fields.append('top_k')
        op_kinds.append('RESET')

    if has_plural_store_pronoun and cur_group is None:
        nxt['group_by'] = 'store'
        nxt['branch'] = None
        op_kinds.append('UPDATE')

    # 6D. Explicit Grouping / Dimension changes
    if cur_group is not None:
        prev_grp = prev_state.get('group_by')
        # Handle "Chia thêm theo kênh" when previously grouped by store -> store_channel
        if 'chia them' in q_parsed_norm and prev_grp == 'store' and cur_group == 'channel':
            nxt['group_by'] = 'store_channel'
        elif 'chia them' in q_parsed_norm and prev_grp == 'channel' and cur_group == 'store':
            nxt['group_by'] = 'store_channel'
        else:
            nxt['group_by'] = cur_group

        # Changing primary grouping dimension drops stale entity-bound top_k unless newly specified (fixes S4_15!)
        if prev_grp and cur_group != prev_grp and cur_top is None:
            nxt['top_k'] = None
            cleared_fields.append('top_k')

        # Switching to breakdown by channel/store removes conflicting single-value filter of that dimension
        # EXCEPT if user specifically asked "Chia theo kênh" when a single STORE is filtered -> KEEP store!
        if cur_group in ('channel', 'store_channel') and not cur_channels and prev_state.get('channel'):
            if 'theo kenh' in q_parsed_norm or 'tung kenh' in q_parsed_norm or 'nhom theo kenh' in q_parsed_norm or 'chia theo kenh' in q_parsed_norm:
                nxt['channel'] = None
                cleared_fields.append('channel')
        if cur_group in ('store', 'store_channel') and cur_store is None and prev_state.get('branch') and not resolved_pronoun_store:
            if 'theo cua hang' in q_parsed_norm or 'chia theo cua hang' in q_parsed_norm or 'nhom theo cua hang' in q_parsed_norm or 'tat ca cua hang' in q_parsed_norm:
                nxt['branch'] = None
                cleared_fields.append('branch')
        op_kinds.append('UPDATE')

    # 6E. Branch & Channel filter refinement / narrowing ("Chỉ tính cửa hàng 5", "Riêng kênh B2B thôi")
    if cur_store is not None:
        nxt['branch'] = {'store_id': int(cur_store[0]), 'store_name': str(cur_store[1])}
        # Narrowing from GROUP BY store -> scalar single store clears store grouping & store top_k
        if cur_group is None:
            if nxt.get('group_by') == 'store':
                nxt['group_by'] = None
                nxt['top_k'] = None
                cleared_fields.extend(['group_by', 'top_k'])
            elif nxt.get('group_by') == 'store_channel':
                nxt['group_by'] = 'channel'
                nxt['top_k'] = None
        op_kinds.append('ADD' if prev_state.get('branch') is None else 'UPDATE')

    if cur_channels:
        new_ch: Any = next(iter(cur_channels)) if len(cur_channels) == 1 else sorted(cur_channels)
        nxt['channel'] = new_ch
        # Narrowing from GROUP BY channel -> scalar single channel (exact S4_10, S4_24, S4_40 semantics!)
        if len(cur_channels) == 1 and cur_group is None:
            if nxt.get('group_by') == 'channel':
                nxt['group_by'] = None
                nxt['top_k'] = None
                cleared_fields.extend(['group_by', 'top_k'])
            elif nxt.get('group_by') == 'store_channel':
                nxt['group_by'] = 'store'
                nxt['top_k'] = None
        op_kinds.append('ADD' if prev_state.get('channel') is None else 'UPDATE')

    if cur_products:
        nxt['filters'] = dict(nxt.get('filters') or {}, product_id=cur_products[0][0], product_name=cur_products[0][1])
        if nxt.get('group_by') == 'product':
            nxt['group_by'] = None
            nxt['top_k'] = None
        op_kinds.append('UPDATE')

    if cur_category is not None:
        nxt['filters'] = dict(nxt.get('filters') or {}, category_id=int(cur_category[0]), category_name=str(cur_category[1]))
        if cur_group is None and nxt.get('group_by') == 'category':
            if any(t in q_parsed_norm for t in ('san pham', 'mat hang')) or cur_top is not None:
                nxt['group_by'] = 'product'
            else:
                nxt['group_by'] = None
        op_kinds.append('UPDATE')

    # 6F. Top-K & Sort refinement
    if cur_top is not None:
        if nxt.get('group_by') is None:
            return _clarify(
                f'Bạn muốn lấy Top {cur_top} theo chiều nào (theo cửa hàng, theo kênh hay theo sản phẩm)?',
                missing_slot='group_by',
                used_ctx=True,
            )
        nxt['top_k'] = int(cur_top)
        op_kinds.append('UPDATE')

    if any(t in q_parsed_norm for t in ('thap nhat', 'it nhat', 'sap het', 'ban cham', 'ban e', 'tang dan')):
        nxt['sort_by'] = 'ASC'
        op_kinds.append('UPDATE')
    elif any(t in q_parsed_norm for t in ('cao nhat', 'nhieu nhat', 'ban chay', 'giam dan')):
        nxt['sort_by'] = 'DESC'
        op_kinds.append('UPDATE')

    # Ensure valid structural metric + transition
    if not op_kinds:
        return _clarify(
            'Chưa xác định được điều kiện thay đổi từ câu hỏi vừa rồi. Bạn muốn đổi chỉ tiêu, kỳ thời gian hay bộ lọc nào?',
            missing_slot='intent',
            used_ctx=True,
        )

    final_op = 'RESET' if 'RESET' in op_kinds else ('ADD' if op_kinds == ['ADD'] else ('UPDATE' if 'UPDATE' in op_kinds else op_kinds[0]))
    nxt['state_version'] = int(prev_state.get('state_version') or 0) + 1
    nxt['active_route'] = 'sql'
    eff = compile_state_to_canonical_question(nxt)
    nxt['raw_last_question'] = eff
    trans = _build_transition_record(prev_state, nxt, final_op, cleared=cleared_fields)
    nxt['last_transition'] = trans
    return {
        'confidence': 'CONFIDENT',
        'op_type': final_op,
        'effective_question': eff,
        'used_context': True,
        'candidate_state': nxt,
        'transition': trans,
        'error_message': None,
        'clarification_context': None,
        'history': history,
    }


def resolve_pronouns_for_tool(question: str, session: dict[str, Any] | None, catalog: dict[str, Any] | None = None) -> tuple[str, bool]:
    """Substitute active branch/product pronouns before routing into deterministic snapshot tools."""
    from .sql_chat import normalize

    q_raw = str(question or '').strip()
    q = normalize(q_raw)
    sess = session or {}
    state = sess.get('conversation_state') or {}
    has_store_p = bool(re.search(r'\b(?:cua hang do|cua hang nay|chi nhanh do|chi nhanh nay)\b', q))
    if not has_store_p:
        return q_raw, False
    ref_branch = state.get('branch')
    last_ref = state.get('last_result_reference') or {}
    ref_as_of = last_ref.get('as_of')
    # Guard tool pronoun resolution against snapshot day drift if stamp is known
    top_ent = last_ref.get('top_entity') or {}
    store_id = None
    if ref_branch and ref_branch.get('store_id') is not None:
        store_id = int(ref_branch['store_id'])
    elif top_ent.get('store_id') is not None:
        store_id = int(top_ent['store_id'])
    elif top_ent.get('store_name') and catalog:
        sname_low = str(top_ent['store_name']).lower()
        for csid, cname in catalog.get('stores', []):
            if cname.lower() == sname_low or sname_low in cname.lower():
                store_id = int(csid)
                break
    elif (sess.get('last_slots') or {}).get('store_id') is not None:
        store_id = int(sess['last_slots']['store_id'])
    if store_id is None:
        return q_raw, False
    substituted = re.sub(
        r'(?i)(?:cửa hàng đó|cua hang do|cửa hàng này|cua hang nay|chi nhánh đó|chi nhanh do|chi nhánh này|chi nhanh nay)',
        f'cửa hàng {store_id}',
        q_raw,
    )
    return substituted, (substituted != q_raw)


def is_sql_state_continuation(question: str, session: dict[str, Any] | None) -> bool:
    """Return True if an active SQL ConversationState exists and the utterance is a SQL refinement."""
    from .sql_chat import normalize

    sess = session or {}
    state = sess.get('conversation_state') or {}
    if not (state.get('state_version', 0) > 0 and state.get('active_route') == 'sql'):
        return False
    q = normalize(question or '')
    # Never treat explicit tool topics (forecast, anomaly, FEFO replenishment, expiry, VIP, CCC, EBITDA, RAG docs) as SQL refinement
    explicit_tool_cues = (
        'du bao', 'bat thuong', 'dot bien', 'nhap hang', 'fefo', 'can han', 'het han',
        'roi bo', 'p(alive)', 'mua kem', 'ebitda', 'chu ky tien mat', 'ccc',
        'quy trinh', 'tai lieu', 'chinh sach', 'giao tre', 'gom don', 'ban cham', 'dut ke',
    )
    if any(t in q for t in explicit_tool_cues):
        return False
    sql_delta_cues = (
        'chuyen sang ', 'doi sang ', 'thay ', 'bo sung ', 'quay lai ', 'tro lai ',
        'chi lay ', 'chi xem ', 'chi tinh ', 'rieng ', 'bo kenh ', 'bo loc ',
        'chia theo ', 'nhom theo ', 'tach theo ', 'lay top ', 'xep theo ', 'loc rieng ',
        'rut gon ', 'mo rong ', 'di sau vao ', 'nhom hang nay', 'kho do', 'cac chi nhanh do',
        'con thang ', 'con trong ', 'con quy ', 'con nam ', 'so voi ', 'cung dieu kien',
    )
    return any(t in q for t in sql_delta_cues) or q.endswith('thi sao') or q.endswith('thi sao?')


def sync_tool_turn_into_state(
    prev_state: dict[str, Any] | None,
    raw_question: str,
    effective_question: str,
    payload: dict[str, Any],
    catalog: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Update structured ConversationState after a deterministic tool turn while preserving SQL slots."""
    from .sql_chat import _resolve_store_from_text

    nxt = copy.deepcopy(prev_state or empty_conversation_state())
    nxt['last_tool'] = payload.get('tool_topic') or nxt.get('last_tool')
    nxt['pending_clarification'] = payload.get('clarification_context')
    try:
        resolved_st = _resolve_store_from_text(effective_question, catalog=catalog)
    except ValueError:
        resolved_st = None
    if resolved_st is not None:
        nxt['branch'] = {'store_id': int(resolved_st[0]), 'store_name': str(resolved_st[1])}
    top_ent = _extract_top_entity_from_rows(payload.get('rows'), catalog)
    if top_ent is not None or payload.get('rows') is not None:
        nxt['last_result_reference'] = {
            'as_of': payload.get('as_of'),
            'row_count': len(payload.get('rows') or []),
            'columns': list((payload.get('rows') or [{}])[0].keys()) if payload.get('rows') else [],
            'top_entity': top_ent,
        }
    if not nxt.get('state_version'):
        nxt['state_version'] = 1
    return nxt

