"""Local, evidence-grounded tools for forecast, anomaly, and document questions."""
import logging
import math
import re
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from statistics import median

from .calendar_signals import known_calendar_event
from .sql_chat import format_money, normalize

ROOT = Path(__file__).resolve().parents[2]
KNOWLEDGE_ROOT = ROOT / 'knowledge_base'
_SUPPORTED_DOCUMENTS = {'.md', '.txt'}
_MAX_DOCUMENTS = 200
_MAX_FILE_BYTES = 2 * 1024 * 1024
_MAX_TOTAL_BYTES = 20 * 1024 * 1024
_CHUNK_CHARS = 1400
_STOPWORDS = {
    'bao', 'bi', 'cac', 'cai', 'cho', 'co', 'cua', 'cung',
    'da', 'dang', 'de', 'den', 'gi', 'giua', 'hay', 'la', 'lam', 'len',
    'lieu', 'ma', 'mot', 'nao', 'nay', 'nhu', 'nhung', 'o', 'sao', 'the',
    'thi', 'toi', 'trong', 'tu', 've', 'voi', 'va', 'vay',
}
_TOOL_COLUMN_LABELS = {
    'day': 'Ngày',
    'week': 'Tuần',
    'ending': 'Đến ngày',
    'metric': 'Chỉ tiêu',
    'actual': 'Thực tế',
    'baseline': 'Mức nền',
    'change_pct': 'Thay đổi (%)',
    'robust_score': 'Độ lệch robust',
    'fdr_adjusted_p': 'p-value hiệu chỉnh FDR',
    'calendar_context': 'Bối cảnh lịch / sự kiện',
    'forecast': 'Dự báo doanh thu',
    'forecast_units': 'Lượng bán dự báo',
    'interval_half_width': 'Nửa độ rộng dải',
    'low': 'Dải dưới',
    'high': 'Dải trên',
    'asymmetric_low': 'Dải dưới bất đối xứng',
    'asymmetric_high': 'Dải trên bất đối xứng',
    'known_in': 'Thu đã biết',
    'known_out': 'Chi đã biết',
    'known_balance': 'Số dư theo nghĩa vụ',
    'trend_balance': 'Số dư theo xu hướng',
    'stress_balance': 'Số dư kịch bản căng thẳng',
    'store': 'Cửa hàng',
    'product': 'Sản phẩm',
    'daily_units': 'Lượng bán/ngày',
    'cover_days': 'Số ngày đủ hàng',
    'suggested_units': 'Gợi ý nhập',
    'available': 'Khả dụng',
    'incoming': 'Đang đặt',
    'group': 'Nhóm khách hàng',
    'customers': 'Số khách hàng',
    'recency_threshold_days': 'Ngưỡng lâu chưa mua (ngày)',
    'net_spend': 'Chi tiêu ròng lịch sử',
    'purchases': 'Số hóa đơn',
    'source': 'Tệp nguồn',
    'section': 'Mục',
    'excerpt': 'Trích đoạn',
    'quantity': 'Số lượng',
    'expires_on': 'Hạn sử dụng',
    'days_to_expiry': 'Ngày tới hết hạn',
    'age_days': 'Tuổi lô (ngày)',
    'name': 'Nhà cung cấp',
    'outstanding': 'Công nợ phải trả',
    'overdue': 'Công nợ quá hạn',
    'late_rate_pct': 'Tỷ lệ giao trễ (%)',
    'overdue_open_lines': 'Dòng mở quá hạn',
    'completed_lines': 'Dòng đã nhận đủ',
    'terms_days': 'Hạn thanh toán (ngày)',
    'lot_id': 'Mã lô',
    'lot_value': 'Giá trị lô (VND)',
    'unit_cost': 'Giá vốn ĐV',
    'shelf_life_days': 'Vòng đời (ngày)',
    'expiring_waste_units': 'SL cận hạn khó bán kịp',
    'estimated_po_cost': 'Chi phí PO dự kiến',
    'supplier_name': 'Nhà cung cấp gợi ý',
    'policy_mode': 'Chính sách tồn kho',
    'po_priority': 'Mức ưu tiên PO',
    'supplier_late_pct': 'Tỷ lệ NCC giao trễ (%)',
    'risk_tier': 'Nhóm hành động CSKH',
    'avg_cycle_days': 'Chu kỳ mua cũ (ngày)',
    'surplus_units': 'SL dư nguy cơ hủy',
    'transfer_units': 'SL điều chuyển',
    'target_store': 'Cửa hàng nhận',
    'transfer_fee': 'Phí xe bảo ôn (VND)',
    'markdown_pct': 'Mức giảm giá (%)',
    'at_risk_value': 'Giá trị vốn rủi ro',
    'expected_recovery': 'Thu hồi ròng dự kiến',
    'recommended_action': 'Hành động đề xuất',
    'store_count': 'Số cửa hàng nhận',
    'sku_store_lines': 'Số dòng SKU–kho',
    'urgent_lines': 'Dòng khẩn cấp (≤ 7d)',
    'total_units': 'Tổng SL đặt',
    'urgent_po_cost': 'Ngân sách PO khẩn cấp',
    'total_po_cost': 'Tổng giá trị PO',
    'overdue_payable': 'Nợ quá hạn đang treo',
    'procurement_status': 'Trạng thái phát hành PO',
    'month': 'Tháng',
    'stock': 'Tồn kho cuối kỳ',
    'receivables': 'Phải thu khách hàng',
    'payables': 'Phải trả nhà cung cấp',
    'dio_days': 'DIO — Ngày tồn kho',
    'dso_days': 'DSO — Ngày thu tiền',
    'dpo_days': 'DPO — Ngày trả chậm NCC',
    'ccc_days': 'CCC — Chu kỳ tiền mặt (ngày)',
    'net_working_capital': 'Vốn lưu động ròng (VND)',
    'pipeline_target': 'Luồng dự báo vận hành',
    'selected_model': 'Mô hình đang chọn',
    'wape_pct': 'WAPE thực nghiệm (%)',
    'naive_wape_pct': 'WAPE cơ sở Naive (%)',
    'skill_gain_pct': 'Cải thiện so với Naive (%)',
    'bias_pct': 'Độ chệch Bias (%)',
    'quantile_coverage_90_pct': 'Độ bao phủ phân vị 90% (%)',
    'winkler_90': 'Điểm Winkler (90%)',
    'sla_status': 'Trạng thái SLA MLOps',
    'id': 'Mã khách',
    'segment': 'Phân khúc',
    'recency_days': 'Ngày chưa mua',
    'p_alive': 'Xác suất còn mua P(alive)',
    'pred_orders_90d': 'Đơn dự kiến 90 ngày',
    'clv_90d': 'CLV 90 ngày (VND)',
    'revenue_at_risk': 'Doanh thu rủi ro 90 ngày',
    'clv_segment': 'Nhóm CLV',
    'net_sales': 'Doanh thu thuần',
    'expiry_loss': 'Hủy hàng hết hạn',
    'stocktake_loss': 'Lệch kiểm kê',
    'total_shrink_loss': 'Tổng hao hụt kho',
    'shrink_rate_pct': 'Tỷ lệ hao hụt (%)',
    'return_count': 'Số phiếu trả',
    'return_net': 'Giá trị trả hàng',
    'return_rate_pct': 'Tỷ lệ trả hàng (%)',
    'product_a': 'Sản phẩm A',
    'product_b': 'Sản phẩm B',
    'co_orders': 'Số hóa đơn mua chung',
    'expected_co_orders': 'Kỳ vọng độc lập (H₀)',
    'support_pct': 'Tỷ lệ xuất hiện (%)',
    'confidence_pct': 'Xác suất mua kèm (%)',
    'lift_score': 'Hệ số kết hợp (Lift)',
    'z_score': 'Độ lệch chuẩn (z)',
    'fdr_q_value': 'q-value (BH-FDR)',
    'significance': 'Kiểm định thống kê',
    'asym_holdout_coverage': 'Bao phủ dải bất đối xứng',
    'affected_orders': 'Số đơn bị thiếu',
    'affected_order_lines': 'Số dòng đơn bị thiếu',
    'short_units': 'SL thiếu hụt (đơn vị)',
    'ebitda': 'EBITDA cửa hàng',
    'ebitda_margin_pct': 'Biên EBITDA (%)',
    'net_margin_pct': 'Biên LN trước thuế (%)',
    'opex': 'Chi phí vận hành',
    'depreciation': 'Khấu hao TSCĐ',
    'payment_fees': 'Phí thanh toán',
    'bad_debt': 'Xóa nợ xấu',
    'shrink_loss': 'Hao hụt kho',
    'expenses': 'Tổng chi phí',
    'profit_before_income_tax': 'LN trước thuế (EBT)',
    'gross_profit': 'Lợi nhuận gộp',
    'cogs': 'Giá vốn',
    'customer': 'Khách hàng',
    'invoice_count': 'Số hóa đơn nợ',
    'overdue_amount': 'Quá hạn (VND)',
    'earliest_due': 'Hạn thanh toán sớm nhất',
    'base_units': 'Gợi ý gốc (ĐV)',
    'sim_units': 'Gợi ý khi trễ (ĐV)',
    'delta_units': 'Tăng thêm (ĐV)',
    'delta_po_cost': 'Ngân sách tăng thêm (VND)',
    'fefo_capped': 'Chạm trần FEFO 65%',
}


_ICT_TZ = timezone(timedelta(hours=7))


def _fmt_int_vi(value):
    return f'{int(round(float(value))):,}'.replace(',', '.')


def _fmt_dec_vi(value, decimals=1, signed=False):
    val = float(value)
    rounded = round(val, decimals)
    if abs(rounded) == 0:
        sign = ''
        abs_str = f'{0.0:,.{decimals}f}'
    else:
        sign = '+' if (signed and rounded > 0) else ('-' if rounded < 0 else '')
        abs_str = f'{abs(rounded):,.{decimals}f}'
    return sign + abs_str.replace(',', '_').replace('.', ',').replace('_', '.')


def _format_as_of_vi(as_of):
    if not as_of:
        return '—'
    text = str(as_of)
    if 'T' not in text and ' ' not in text:
        try:
            return date.fromisoformat(text[:10]).strftime('%d/%m/%Y')
        except ValueError:
            return text
    try:
        dt = datetime.fromisoformat(text)
        if dt.tzinfo is not None:
            dt = dt.astimezone(_ICT_TZ)
        return f'{dt:%d/%m/%Y %H:%M} ICT'
    except ValueError:
        return text


def _result(
    answer,
    data,
    mode,
    source,
    rows=None,
    sources=None,
    chart_rows=None,
    total_available_rows=None,
    suggestions=None,
    clarification_context=None,
    tool_topic=None,
):
    result = {
        'answer_type': 'tool',
        'answer': answer,
        'rows': rows or [],
        'sources': sources or [],
        'column_labels': _TOOL_COLUMN_LABELS,
        'sql': '',
        'as_of': (data or {}).get('as_of'),
        'mode': mode,
        'source': source,
    }
    if chart_rows is not None:
        result['chart_rows'] = chart_rows
    if total_available_rows is not None:
        result['total_available_rows'] = int(total_available_rows)
    if suggestions:
        result['suggestions'] = list(suggestions)
    if clarification_context:
        result['clarification_context'] = dict(clarification_context)
    if tool_topic:
        result['tool_topic'] = str(tool_topic)
    return result


def _is_anomaly_question(question):
    normalized = normalize(question)
    return any(term in normalized for term in ('bat thuong', 'dot bien', 'bien dong bat thuong'))


def _is_forecast_question(question):
    normalized = normalize(question)
    return any(term in normalized for term in (
        'du bao', 'du kien', 'sap toi', 'tuong lai', 'tuan toi', 'thang toi',
        'can nhap', 'nen nhap', 'nhap them', 'nhap hang gi', 'de xuat nhap', 'goi y nhap',
    ))


def _is_document_question(question):
    normalized = normalize(question)
    if not any(doc_kw in normalized for doc_kw in (
        'tai lieu', 'quy trinh', 'huong dan', 'noi quy', 'knowledge base', 'van ban',
    )) and any(db_pol in normalized for db_pol in (
        'chinh sach ton kho', 'chinh sach dat hang', 'chinh sach nhap hang',
        'chinh sach cua hang', 'chinh sach san pham',
    )):
        return False
    return any(term in normalized for term in (
        'tai lieu', 'quy trinh', 'chinh sach', 'huong dan', 'quy dinh',
        'noi quy', 'knowledge base',
    ))


def _is_customer_recency_question(question):
    normalized = normalize(question)
    return 'khach' in normalized and any(term in normalized for term in (
        'lau chua quay lai', 'lau chua mua', 'ngu dong', '60 ngay',
    ))


def _answer_customer_recency(data):
    group = next(
        (row for row in data.get('customer_groups') or []
         if row.get('group') == 'Lâu chưa quay lại'),
        None,
    )
    if group is None:
        rows = [
            row for row in data.get('customers') or []
            if int(row.get('id') or 0) > 0 and int(row.get('recency_days') or 0) >= 60
        ]
        customer_count = len(rows)
        net_spend = sum(float(row.get('net_spend') or 0) for row in rows)
        purchases = sum(int(row.get('purchases') or 0) for row in rows)
    else:
        customer_count = int(group.get('customers') or 0)
        net_spend = float(group.get('net_spend') or 0)
        purchases = int(group.get('purchases') or 0)
    answer = (
        f"Có {_fmt_int_vi(customer_count)} khách hàng định danh trong nhóm không mua ít nhất "
        f"60 ngày tính đến checkpoint {_format_as_of_vi(data.get('as_of'))}. Tổng chi tiêu ròng lịch sử "
        f"của nhóm là {format_money(round(net_spend))}. Mốc 60 ngày là quy tắc phân nhóm, "
        "không phải xác nhận khách đã rời bỏ hoặc dự báo churn."
    )
    return _result(
        answer,
        data,
        'Tóm tắt nhóm khách hàng tại checkpoint',
        'decision_support',
        [{
            'group': 'Lâu chưa quay lại',
            'customers': customer_count,
            'recency_threshold_days': 60,
            'net_spend': net_spend,
            'purchases': purchases,
        }],
    )


def _is_expiry_lots_question(question):
    normalized = normalize(question)
    if any(term in normalized for term in (
        'du bao', 'bat thuong', 'dot bien', 'tai lieu', 'quy trinh', 'chinh sach', 'huong dan',
        'that thoat', 'hao hut', 'lech kiem ke', 'huy het han', 'huy hong', 'bi huy', 'hang huy',
        'vong doi', 'quy cach', 'han su dung ngan nhat', 'han su dung dai nhat',
        'han su dung cac mat hang', 'han su dung la bao nhieu', 'bao nhieu ngay',
    )):
        return False
    if re.search(r'\b(?:nam\s+20\d{2}|thang\s+\d{1,2}|quy\s*[1-4])\b', normalized):
        return False
    return bool(re.search(r'\bhet han\b', normalized)) or any(term in normalized for term in (
        'can han', 'can date', 'han su dung', 'lo hang', 'tuoi ton',
    ))


def _resolve_tool_store(question, store_names):
    """Resolve either numeric store ID ('cửa hàng 1', 'chi nhánh 2') or district/street name."""
    normalized_q = normalize(question)
    try:
        from .sql_chat import _get_entity_catalog, _resolve_store_from_text
        cat = _get_entity_catalog()
        resolved = _resolve_store_from_text(normalized_q.replace('chi nhanh', 'cua hang'), catalog=cat)
        if resolved is not None:
            sid, sname = resolved
            if sname in store_names:
                return sname
            real_name = dict(cat.get('stores') or []).get(sid)
            if real_name in store_names:
                return real_name
    except Exception:
        pass
    return _match_store_in_question(normalized_q.replace('chi nhanh', 'cua hang'), store_names)


def _match_store_in_question(normalized_q, store_names):
    candidates = []
    for store in store_names:
        if not store:
            continue
        ns = normalize(store).replace('cua hang ', '').strip()
        parts = [p.strip() for p in re.split(r'\s*[—-]\s*', ns) if p.strip()]
        tokens = set(parts)
        for p in parts:
            m_q = re.fullmatch(r'q\.?(\d+)', p)
            if m_q:
                num = m_q.group(1)
                tokens.update({f'q.{num}', f'q{num}', f'quan {num}'})
        for tok in tokens:
            candidates.append((len(tok), tok, store))
    for _length, tok, store in sorted(candidates, reverse=True):
        if re.search(rf'(?<!\w){re.escape(tok)}(?!\w|\d)', normalized_q):
            return store
    return None


def _answer_expiry_lots(question, data):
    lots = (data or {}).get('lots') or []
    aging = (data or {}).get('aging') or []
    if not lots and not aging:
        return _result(
            'Snapshot hiện chưa có dữ liệu lô hàng và hạn sử dụng.',
            data,
            'Tóm tắt lô hàng & hạn sử dụng tại checkpoint',
            'decision_support',
            [],
        )

    normalized = normalize(question)
    valid_lots = [row for row in lots if row.get('days_to_expiry') is not None]
    matched_store = _resolve_tool_store(question, {row.get('store') for row in valid_lots})
    scoped = [row for row in valid_lots if not matched_store or row.get('store') == matched_store]

    only_expired = any(t in normalized for t in ('da het han', 'qua han', 'het han roi'))
    only_today = 'hom nay' in normalized
    req_days = re.search(r'\b(\d+)\s*ngay\b', normalized)
    horizon = max(1, min(365, int(req_days.group(1)))) if req_days else 30

    if only_expired:
        matched = [row for row in scoped if int(row['days_to_expiry']) < 0]
        scope_label = 'đã quá hạn'
    elif only_today:
        matched = [row for row in scoped if int(row['days_to_expiry']) == 0]
        scope_label = 'hết hạn hôm nay'
    else:
        matched = [row for row in scoped if int(row['days_to_expiry']) <= horizon]
        scope_label = f'hết hạn trong vòng {horizon} ngày'

    matched.sort(key=lambda row: (int(row['days_to_expiry']), -int(row.get('quantity') or 0)))
    req_top = re.search(r'\btop\s+(\d+)\b', normalized)
    limit = max(1, min(50, int(req_top.group(1)))) if req_top else 15

    rows = [
        {
            'store': row.get('store'),
            'product': row.get('product'),
            'quantity': int(row.get('quantity') or 0),
            'expires_on': row.get('expires_on'),
            'days_to_expiry': int(row['days_to_expiry']),
            'age_days': row.get('age_days'),
            **(
                {'lot_value': round(float(row['lot_value']))}
                if row.get('lot_value') is not None else {}
            ),
        }
        for row in matched[:limit]
    ]
    total_units = sum(int(row.get('quantity') or 0) for row in matched)
    total_val = sum(float(row.get('lot_value') or 0) for row in matched)
    exp7_count = sum(1 for row in scoped if 0 <= int(row['days_to_expiry']) <= 7)
    store_note = f' tại {matched_store}' if matched_store else ''
    val_note = f', tổng giá trị vốn ước tính {format_money(round(total_val))}' if total_val > 0 else ''

    by_product = {}
    for row in matched:
        prod = row.get('product') or '—'
        by_product[prod] = by_product.get(prod, 0) + int(row.get('quantity') or 0)
    top_chart = [
        {'product': prod, 'quantity': qty}
        for prod, qty in sorted(by_product.items(), key=lambda kv: -kv[1])[:8]
    ]
    chart_rows = top_chart if len(top_chart) >= 2 else []

    total_fmt = f'{total_units:,}'.replace(',', '.')
    answer = (
        f"Có {len(matched)} lô {scope_label}{store_note} (tổng {total_fmt} đơn vị{val_note}; "
        f"trong đó {exp7_count} lô còn ≤ 7 ngày) tại checkpoint {_format_as_of_vi(data.get('as_of'))}. "
        "Số liệu lô chi tiết trích từ tối đa 500 lô ưu tiên tại checkpoint; cần đối chiếu thực tế "
        "tại kho trước khi luân chuyển, xả hàng hoặc hủy."
    )
    return _result(
        answer,
        data,
        'Tóm tắt lô hàng & hạn sử dụng tại checkpoint',
        'decision_support',
        rows,
        chart_rows=chart_rows,
        total_available_rows=len(matched),
        tool_topic='lô hàng sắp hết hạn sử dụng',
    )


def _is_supplier_performance_question(question):
    normalized = normalize(question)
    if any(term in normalized for term in (
        'du bao', 'bat thuong', 'dot bien', 'tai lieu', 'quy trinh',
        'chinh sach', 'huong dan', 'khach hang', 'phai thu',
        'doanh thu', 'doanh so', 'loi nhuan', 'ban hang', 'ban chay', 'ban duoc',
    )):
        return False
    wants_late_or_ap = any(term in normalized for term in (
        'giao tre', 'giao cham', 'tre hen', 'cong no', 'phai tra', 'qua han',
    ))
    if not wants_late_or_ap and (
        bool(re.search(r'\bpo\b', normalized))
        or any(term in normalized for term in (
            'danh sach', 'ky han thanh toan', 'ky han', 'bao nhieu nha cung cap', 'thong tin nha cung cap',
            'don mua', 'don dat mua', 'don dat hang mua', 'phieu nhap', 'nhap kho',
            'thanh toan cho', 'thanh toan nha cung cap', 'lich su thanh toan', 'da thanh toan',
        ))
    ):
        return False
    return (
        bool(re.search(r'\bncc\b', normalized))
        or any(term in normalized for term in (
            'nha cung cap', 'giao tre', 'giao cham', 'phai tra ncc', 'cong no phai tra',
        ))
    )


def _answer_supplier_performance(question, data):
    suppliers = (data or {}).get('suppliers') or []
    if not suppliers:
        return _result(
            'Snapshot hiện chưa có dữ liệu nhà cung cấp.',
            data,
            'Tóm tắt công nợ & giao hàng nhà cung cấp tại checkpoint',
            'decision_support',
            [],
        )

    normalized = normalize(question)
    ask_late = (
        any(t in normalized for t in ('giao tre', 'giao cham', 'giao hang tre', 'giao hang cham', 'tre hen', 'ty le', 'hieu suat', 'dung han'))
        or bool(re.search(r'\bgiao\s+(?:hang\s+)?(?:tre|cham)\b', normalized))
    )
    ask_overdue = any(t in normalized for t in ('qua han', 'don mo'))

    enriched = []
    total_completed = 0
    total_late = 0
    total_outstanding = 0.0
    total_overdue = 0.0
    total_open_late = 0
    overdue_suppliers = 0

    for row in suppliers:
        comp = int(row.get('completed_lines') or 0)
        late = int(row.get('late_completed_lines') or 0)
        out_amt = float(row.get('outstanding') or 0)
        ovd_amt = float(row.get('overdue') or 0)
        open_late = int(row.get('overdue_open_lines') or 0)
        rate = round(late / comp * 100, 1) if comp > 0 else 0.0
        total_completed += comp
        total_late += late
        total_outstanding += out_amt
        total_overdue += ovd_amt
        total_open_late += open_late
        if ovd_amt > 0:
            overdue_suppliers += 1
        enriched.append({
            'name': row.get('name'),
            'outstanding': round(out_amt),
            'overdue': round(ovd_amt),
            'late_rate_pct': rate,
            'overdue_open_lines': open_late,
            'completed_lines': comp,
            'terms_days': row.get('terms_days'),
        })

    if ask_late:
        enriched.sort(key=lambda r: (-r['late_rate_pct'], -r['overdue_open_lines'], -r['outstanding']))
    elif ask_overdue:
        enriched.sort(key=lambda r: (-r['overdue'], -r['overdue_open_lines'], -r['late_rate_pct']))
    else:
        enriched.sort(key=lambda r: (-r['outstanding'], -r['overdue'], -r['late_rate_pct']))

    req_top = re.search(r'\btop\s+(\d+)\b', normalized)
    limit = max(1, min(20, int(req_top.group(1)))) if req_top else 20
    rows = enriched[:limit]

    weighted_late = round(total_late / total_completed * 100, 1) if total_completed > 0 else 0.0
    lead = rows[0] if rows else {}
    lead_note = ''
    if lead:
        if ask_late:
            lead_note = f" Cao nhất về tỷ lệ giao trễ là {lead['name']} ({_fmt_dec_vi(lead['late_rate_pct'], 1)}%)."
        else:
            lead_note = f" Dư nợ phải trả lớn nhất là {lead['name']} ({format_money(lead['outstanding'])})."

    answer = (
        f"Tổng hợp {len(suppliers)} nhà cung cấp tại checkpoint {_format_as_of_vi(data.get('as_of'))}: "
        f"tổng công nợ phải trả {format_money(round(total_outstanding))}, "
        f"quá hạn {format_money(round(total_overdue))} ({overdue_suppliers} NCC), "
        f"tỷ lệ giao trễ tích lũy {_fmt_dec_vi(weighted_late, 1)}% và {_fmt_int_vi(total_open_late)} dòng đơn mở quá hạn."
        f"{lead_note}"
    )
    chart_rows = (
        [{'name': r['name'], 'late_rate_pct': r['late_rate_pct']} for r in rows[:10]]
        if (ask_late and len(rows) >= 2)
        else [{'name': r['name'], 'outstanding': r['outstanding']} for r in rows[:10]]
        if len(rows) >= 2 else []
    )
    return _result(
        answer,
        data,
        'Tóm tắt công nợ & giao hàng nhà cung cấp tại checkpoint',
        'decision_support',
        rows,
        chart_rows=chart_rows,
        total_available_rows=len(enriched),
        tool_topic='hiệu suất và công nợ nhà cung cấp',
    )


def _anomaly_metric(question):
    normalized = normalize(question)
    if 'loi nhuan gop' in normalized:
        return 'gross_profit', 'Lợi nhuận gộp'
    if 'gia von' in normalized:
        return 'cogs', 'Giá vốn'
    if any(term in normalized for term in ('luong ban', 'so luong', 'san luong')):
        return 'units', 'Số lượng bán'
    return 'net_sales', 'Doanh thu thuần'


def _anomaly_rows(question, data, horizon):
    metric, label = _anomaly_metric(question)
    source_key = 'daily_units' if metric == 'units' else 'daily'
    source_rows = (data or {}).get(source_key) or []
    value_by_day = {}
    for row in source_rows:
        day = date.fromisoformat(str(row['day'])[:10])
        if metric == 'gross_profit':
            value = float(row.get('net_sales') or 0) - float(row.get('cogs') or 0)
        else:
            column = 'units' if metric == 'units' else metric
            value = float(row.get(column) or 0)
        value_by_day[day] = value
    if not value_by_day or not (data or {}).get('as_of'):
        return metric, label, [], 0

    last_complete = date.fromisoformat(str(data['as_of'])[:10]) - timedelta(days=1)
    start_date = date.fromisoformat(str(data.get('start_date') or min(value_by_day))[:10])
    candidates = []
    comparable_days = 0
    for offset in range(horizon - 1, -1, -1):
        day = last_complete - timedelta(days=offset)
        comparison = [
            value_by_day.get(comparison_day, 0.0)
            for week in range(1, 9)
            for comparison_day in [day - timedelta(days=week * 7)]
            if comparison_day >= start_date
        ]
        if len(comparison) < 4:
            continue
        comparable_days += 1
        baseline = median(comparison)
        spread = median([abs(value - baseline) for value in comparison])
        actual = value_by_day.get(day, 0.0)
        deviation = actual - baseline
        threshold = max(3 * 1.4826 * spread, 0.2 * max(abs(baseline), 1.0))
        scale = max(1.4826 * spread, 0.08 * max(abs(baseline), 1.0))
        z_stat = abs(deviation) / scale
        p_val = math.erfc(z_stat / math.sqrt(2.0))
        candidates.append({
            'day_obj': day,
            'day': str(day),
            'metric': label,
            'actual': round(actual, 2),
            'baseline': round(baseline, 2),
            'change_pct': round(deviation / abs(baseline) * 100, 1) if baseline else None,
            'robust_score': round(abs(deviation) / threshold, 2),
            'p_val': p_val,
            'passes_threshold': abs(deviation) >= threshold,
        })
    rows = []
    if comparable_days > 0 and candidates:
        ranked = sorted(candidates, key=lambda item: item['p_val'])
        m = comparable_days
        fdr_q = 0.05
        max_k = -1
        running_adj = 1.0
        adj_p = [1.0] * len(ranked)
        for idx in range(len(ranked) - 1, -1, -1):
            bh_val = min(1.0, ranked[idx]['p_val'] * m / float(idx + 1))
            running_adj = min(running_adj, bh_val)
            adj_p[idx] = running_adj
            if max_k == -1 and ranked[idx]['p_val'] <= ((idx + 1) / float(m)) * fdr_q:
                max_k = idx
        for idx, item in enumerate(ranked):
            if idx <= max_k and item['passes_threshold']:
                rows.append({
                    'day': item['day'],
                    'metric': item['metric'],
                    'actual': item['actual'],
                    'baseline': item['baseline'],
                    'change_pct': item['change_pct'],
                    'robust_score': item['robust_score'],
                    'fdr_adjusted_p': round(adj_p[idx], 6),
                    'calendar_context': known_calendar_event(item['day_obj']) or 'Không trùng sự kiện lịch đã biết',
                })
    rows.sort(key=lambda row: row['day'], reverse=True)
    return metric, label, rows[:10], comparable_days


def _answer_anomaly(question, data):
    normalized = normalize(question)
    if any(term in normalized for term in (
        'ton kho', 'don hang', 'so don', 'nhan vien', 'cong no', 'dong tien',
        'loi nhuan truoc thue', 'khach hang',
    )):
        return _result(
            'Phân tích biến động hiện chỉ hỗ trợ doanh thu thuần, giá vốn, lợi nhuận gộp và lượng bán theo ngày; '
            'chưa có chuỗi lịch sử phù hợp cho chỉ tiêu được hỏi.',
            data, 'Phát hiện bất thường · Chưa hỗ trợ chỉ tiêu', 'anomaly_detector', [],
        )
    if 'loi nhuan' in normalized and 'loi nhuan gop' not in normalized:
        return _result(
            'Phân tích hiện hỗ trợ lợi nhuận gộp theo ngày, không có chuỗi lợi nhuận ròng/lợi nhuận trước thuế.',
            data, 'Phát hiện bất thường · Chưa hỗ trợ chỉ tiêu', 'anomaly_detector', [],
        )
    if not any(term in normalized for term in ('doanh thu', 'doanh so', 'ban duoc', 'gia von', 'loi nhuan gop', 'luong ban', 'so luong', 'san luong')):
        requested_h = re.search(r'\b(\d+)\s*ngay\b', normalized)
        h_hint = int(requested_h.group(1)) if requested_h else 14
        return _result(
            'Bạn muốn kiểm tra biến động bất thường cho doanh thu thuần, giá vốn, lợi nhuận gộp hay lượng bán?',
            data,
            'Phát hiện bất thường · Cần làm rõ',
            'anomaly_detector',
            [],
            suggestions=[
                f'Bất thường doanh thu {h_hint} ngày gần đây',
                f'Bất thường lợi nhuận gộp {h_hint} ngày gần đây',
                f'Bất thường lượng bán {h_hint} ngày gần đây',
                f'Bất thường giá vốn {h_hint} ngày gần đây',
            ],
            clarification_context={'domain': 'anomaly', 'days': h_hint},
        )
    requested = re.search(r'\b(\d+)\s*ngay\b', normalized)
    horizon = int(requested.group(1)) if requested else 14
    if horizon < 1:
        return _result('Khoảng kiểm tra phải từ 1 ngày trở lên.', data, 'Phát hiện bất thường', 'anomaly_detector', [])
    if horizon > 28:
        return _result(
            'Công cụ hiện hỗ trợ tối đa 28 ngày gần nhất cho một lượt kiểm tra.',
            data, 'Phát hiện bất thường', 'anomaly_detector', [],
        )
    metric, label, rows, comparable_days = _anomaly_rows(question, data, horizon)
    if rows:
        fallback = (
            f'Đã rà soát {horizon} ngày hoàn chỉnh gần nhất cho {label}; '
            f'có {len(rows)} ngày vượt ngưỡng biến động so với trung vị '
            'cùng thứ trong tối đa 8 tuần trước. Đây là tín hiệu cần kiểm tra, '
            'không xác định nguyên nhân.'
        )
    elif comparable_days:
        fallback = (
            f'Không phát hiện ngày vượt ngưỡng biến động cho {label} trong '
            f'{horizon} ngày hoàn chỉnh gần nhất. Phương pháp cần tối thiểu 4 ngày '
            'cùng thứ làm baseline; kết quả không chứng minh rằng không có '
            'vấn đề kinh doanh.'
        )
    else:
        fallback = (
            f'Chưa đủ dữ liệu lịch sử để kiểm tra {label}; cần tối thiểu 4 '
            'ngày so sánh cùng thứ trong 8 tuần trước.'
        )
    return _result(
        fallback,
        data,
        'Phân tích xác định cục bộ · Baseline cùng thứ + BH-FDR',
        'anomaly_detector',
        rows,
        chart_rows=[],
    )


def _forecast_kind(question):
    normalized = normalize(question)
    if any(term in normalized for term in ('ton kho', 'can nhap', 'nen nhap', 'nhap them', 'nhap hang gi', 'de xuat nhap', 'goi y nhap')):
        return 'inventory'
    if any(term in normalized for term in ('tien', 'dong tien', 'thanh khoan', 'ngan sach')):
        return 'cash'
    if any(term in normalized for term in ('luong ban', 'so luong', 'san luong')):
        return 'units'
    return 'sales'


def _answer_forecast(question, data):
    forecast_data = (data or {}).get('forecast') or {}
    if not forecast_data:
        return _result(
            'Chưa có snapshot dự báo sẵn sàng; hãy làm mới dashboard rồi thử lại.',
            data, 'Dự báo cục bộ', 'forecast', [],
        )
    normalized = normalize(question)
    if any(term in normalized for term in (
        'loi nhuan', 'gia von', 'don hang', 'so don', 'khach hang',
        'nhan vien', 'nha cung cap', 'cong no', 'thue', 'chi phi',
        'co phieu', 'chung khoan', 'gia vang', 'ty gia', 'bitcoin', 'bat dong san', 'thoi tiet',
    )):
        return _result(
            'Dự báo hiện có doanh thu thuần, lượng bán, các kịch bản dòng tiền và gợi ý nhập hàng; '
            'chưa có mô hình cho chỉ tiêu được hỏi.',
            data, 'Dự báo cục bộ · Chưa hỗ trợ chỉ tiêu', 'forecast', [],
        )
    kind = _forecast_kind(question)
    total_available_rows = None
    tool_topic = None
    if kind == 'inventory':
        inventory_forecast = forecast_data.get('replenishment') or []
        if not inventory_forecast:
            return _result(
                'Snapshot hiện không có dữ liệu gợi ý nhập hàng.',
                data, 'Dự báo cục bộ', 'forecast', [],
            )
        matched_store = _resolve_tool_store(question, {r.get('store') for r in inventory_forecast})
        scoped_inv = [
            row for row in inventory_forecast
            if int(row.get('suggested_units') or 0) > 0 and (not matched_store or row.get('store') == matched_store)
        ]
        req_top = re.search(r'\btop\s+(\d+)\b', normalized)
        limit = max(1, min(50, int(req_top.group(1)))) if req_top else 10
        rows = scoped_inv[:limit]
        if not rows:
            store_empty = f' tại {matched_store}' if matched_store else ''
            answer = f'Chưa có gợi ý bổ sung hàng{store_empty} trong dữ liệu dự báo hiện tại.'
            return _result(answer, data, 'Dự báo cục bộ', 'forecast', [])
        all_pos = scoped_inv
        total_available_rows = len(all_pos)
        tool_topic = 'đề xuất nhập hàng tồn kho'
        urgent_pos = [row for row in all_pos if str(row.get('po_priority') or '').startswith(('1.', '2.'))]
        total_po = sum(float(r.get('estimated_po_cost') or 0) for r in all_pos)
        urgent_po = sum(float(r.get('estimated_po_cost') or 0) for r in urgent_pos)
        has_rl = any(r.get('policy_mode') in ('PPO-FEFO (Học tăng cường)', 'Newsvendor + Trần FEFO') for r in rows)
        store_scope_txt = f' tại {matched_store}' if matched_store else ' toàn chuỗi'
        if has_rl:
            po_txt = (
                f' (cần chi ngay {format_money(round(urgent_po))} cho {len(urgent_pos)} dòng Khẩn cấp/Ưu tiên ≤ 7 ngày; '
                f'tổng PO gồm cả lấp đầy định kỳ là {format_money(round(total_po))})'
                if total_po > 0 else ''
            )
            unit_lbl = 'mặt hàng (SKU)' if matched_store else 'cặp SKU–cửa hàng'
            fallback = (
                f'Có {_fmt_int_vi(len(all_pos))} {unit_lbl}{store_scope_txt} có gợi ý đặt hàng theo tác nhân Học tăng cường PPO-FEFO '
                f'(trần tối đa 65% vòng đời sản phẩm, đã trừ lượng tồn cận hạn không kịp bán){po_txt}; '
                f'bảng dưới hiển thị {len(rows)} dòng ưu tiên cao nhất.'
            )
        else:
            fallback = (
                'Đây là gợi ý nhập dựa trên tốc độ bán 28 ngày và mục tiêu tồn '
                '21 ngày; không phải đơn mua đã được phê duyệt.'
            )
    elif kind == 'cash':
        cash = forecast_data.get('cash') or []
        requested = re.search(r'\b(\d+)\s*tuan\b', normalized)
        horizon = int(requested.group(1)) if requested else (1 if 'tuan toi' in normalized else (len(cash) if 'thieu hut' in normalized else 4))
        if horizon < 1:
            return _result('Khoảng dự báo phải từ 1 tuần trở lên.', data, 'Dự báo cục bộ', 'forecast', [])
        if not cash:
            return _result('Snapshot hiện không có dữ liệu kế hoạch dòng tiền.', data, 'Dự báo cục bộ', 'forecast', [])
        if horizon > len(cash):
            return _result(
                f'Dữ liệu kế hoạch tiền hiện có tối đa {len(cash)} tuần.',
                data, 'Dự báo cục bộ', 'forecast', [],
            )
        rows = cash[:horizon]
        tool_topic = f'dự báo dòng tiền {len(rows)} tuần tới'
        last_w = rows[-1]
        end_lbl = _format_as_of_vi(last_w.get('ending'))
        trend_end = float(last_w.get('trend_balance') or 0)
        known_end = float(last_w.get('known_balance') or 0)
        stress_end = float(last_w.get('stress_balance') or 0)
        min_stress = min(float(r.get('stress_balance') or 0) for r in rows)
        deficit_weeks = [r.get('week') for r in rows if float(r.get('stress_balance') or 0) < 0]
        risk_txt = (
            f'cảnh báo thiếu hụt thanh khoản ở tuần {", ".join(map(str, deficit_weeks))} trong kịch bản căng thẳng (thấp nhất {format_money(round(min_stress))})'
            if deficit_weeks
            else f'không phát sinh nguy cơ âm quỹ ngay cả ở kịch bản căng thẳng (mức thấp nhất {format_money(round(min_stress))})'
        )
        fallback = (
            f'Dự báo dòng tiền {len(rows)} tuần tới (đến {end_lbl}): số dư cuối kỳ ước đạt {format_money(round(trend_end))} '
            f'theo xu hướng lịch sử, {format_money(round(known_end))} theo nghĩa vụ đã biết và {format_money(round(stress_end))} '
            f'trong kịch bản căng thẳng ({risk_txt}). Các cột nghĩa vụ đã biết, ngoại suy lịch sử và kịch bản căng thẳng '
            'là các kịch bản riêng; không cộng chúng với nhau.'
        )
    else:
        sales = forecast_data.get('sales') or []
        has_sales_cue = any(term in normalized for term in (
            'doanh thu', 'doanh so', 'ban hang', 'ban duoc', 'luong ban', 'so luong', 'san luong',
        ))
        if not has_sales_cue:
            req_d = re.search(r'\b(\d+)\s*ngay\b', normalized)
            d_hint = int(req_d.group(1)) if req_d else (1 if 'ngay mai' in normalized else 7)
            lbl_hint = 'ngày mai' if 'ngay mai' in normalized else f'{d_hint} ngày tới'
            return _result(
                'Bạn muốn dự báo doanh thu, lượng bán, dòng tiền hay gợi ý nhập hàng?',
                data,
                'Dự báo cục bộ · Cần làm rõ',
                'forecast',
                [],
                suggestions=[
                    f'Dự báo doanh thu {lbl_hint}',
                    f'Dự báo lượng bán {lbl_hint}',
                    'Dự báo dòng tiền 13 tuần tới',
                    'Đề xuất nhập hàng tồn kho',
                ],
                clarification_context={'domain': 'forecast', 'days': d_hint, 'tomorrow': 'ngay mai' in normalized},
            )
        if not sales:
            return _result('Snapshot hiện không có dữ liệu dự báo doanh thu/lượng bán.', data, 'Dự báo cục bộ', 'forecast', [])
        matched_store = _resolve_tool_store(question, {r.get('name') for r in ((data or {}).get('stores') or [])})
        if matched_store:
            return _result(
                f'Mô hình chuỗi thời gian 28 ngày hiện dự báo ở cấp toàn chuỗi (10 cửa hàng) để giữ độ ổn định khoảng phân vị Pinball 90%; '
                f'nếu cần kế hoạch riêng cho {matched_store}, hãy hỏi "Đề xuất nhập hàng {matched_store}" hoặc xem doanh thu thực tế của {matched_store}.',
                data,
                'Dự báo cục bộ · Phạm vi toàn chuỗi',
                'forecast',
                [],
                suggestions=[
                    f'Đề xuất nhập hàng {matched_store}',
                    f'Lô hàng sắp hết hạn tại {matched_store}',
                    'Dự báo doanh thu 7 ngày tới',
                ],
            )
        product_names = {r.get('name') for r in ((data or {}).get('products') or []) if r.get('name')}
        matched_product = None
        if product_names:
            for pname in sorted(product_names, key=len, reverse=True):
                short_p = re.split(r'\b(?:tui|thung|chai|hop|loc|hu|goi)\b', normalize(pname), maxsplit=1)[0].strip()
                if len(short_p) >= 6 and re.search(rf'(?<!\w){re.escape(short_p)}(?!\w)', normalized):
                    matched_product = pname
                    break
        if matched_product or any(t in normalized for t in ('san pham', 'mat hang', 'tung sku', 'ma sku')):
            prod_label = f'"{matched_product}"' if matched_product else 'từng sản phẩm riêng lẻ'
            return _result(
                f'Mô hình chuỗi thời gian 28 ngày hiện dự báo ở cấp toàn chuỗi (tổng 60 SKU trên 10 cửa hàng) để đảm bảo độ bao phủ phân vị 90%, '
                f'chưa xuất dự báo doanh thu riêng cho {prod_label}. '
                'Để lập kế hoạch theo từng SKU hãy xem "Đề xuất nhập hàng tồn kho" hoặc tra cứu doanh thu thực tế của sản phẩm.',
                data,
                'Dự báo cục bộ · Phạm vi toàn chuỗi',
                'forecast',
                [],
                suggestions=[
                    'Đề xuất nhập hàng tồn kho',
                    'Dự báo doanh thu 7 ngày tới',
                    'Top 10 sản phẩm doanh thu cao nhất tháng 10 năm 2026',
                ],
            )
        year_m = re.search(r'\bnam\s+(\d{4})\b', normalized)
        max_fc_day = str(sales[-1].get('day', ''))[:10]
        if year_m and max_fc_day and int(year_m.group(1)) > int(max_fc_day[:4]):
            return _result(
                f'Dữ liệu dự báo chỉ có tối đa {len(sales)} ngày (đến {_format_as_of_vi(max_fc_day)}), '
                f'không hỗ trợ dự báo cho năm {year_m.group(1)}.',
                data, 'Dự báo cục bộ · Vượt chân trời', 'forecast', [],
            )
        month_m = re.search(r'\b(\d+)\s*thang\b', normalized)
        week_m = re.search(r'\b(\d+)\s*tuan\b', normalized)
        requested = re.search(r'\b(\d+)\s*ngay\b', normalized)
        if month_m:
            horizon = int(month_m.group(1)) * 30
        elif week_m:
            horizon = int(week_m.group(1)) * 7
        elif requested:
            horizon = int(requested.group(1))
        elif 'ngay mai' in normalized:
            horizon = 1
        elif 'tuan toi' in normalized:
            horizon = 7
        else:
            horizon = 28
        if horizon < 1:
            return _result('Khoảng dự báo phải từ 1 ngày trở lên.', data, 'Dự báo cục bộ', 'forecast', [])
        if horizon > len(sales):
            return _result(
                f'Dữ liệu dự báo doanh thu và lượng bán chỉ có tối đa {len(sales)} ngày (đến {_format_as_of_vi(max_fc_day)}), '
                f'chưa hỗ trợ tầm nhìn {horizon} ngày.',
                data, 'Dự báo cục bộ · Vượt chân trời', 'forecast', [],
            )
        rows = sales[:horizon]
        field = 'forecast_units' if kind == 'units' else 'forecast'
        total = sum(float(row.get(field) or 0) for row in rows)
        metric_label = 'lượng bán' if kind == 'units' else 'doanh thu thuần'
        tool_topic = f'dự báo {metric_label} {len(rows)} ngày tới'
        total_display = format_money(total) if kind == 'sales' else f'{total:,.0f}'.replace(',', '.') + ' đơn vị'
        if len(rows) == 1:
            r0 = rows[0]
            d0 = _format_as_of_vi(r0.get('day'))
            band_txt = (
                f' (dải phân vị Pinball [q05, q95]: {format_money(r0.get("asymmetric_low", r0.get("low", 0)))} – {format_money(r0.get("asymmetric_high", r0.get("high", 0)))})'
                if kind == 'sales' and r0.get('low') is not None else ''
            )
            fallback = (
                f'Dự báo {metric_label} ngày {d0} đạt {total_display}{band_txt}. '
                'Đây là baseline ngoại suy toàn chuỗi, không phải cam kết kết quả.'
            )
        else:
            fallback = (
                f'Tổng {metric_label} dự báo trong {len(rows)} ngày tới là '
                f'{total_display}. Đây là baseline ngoại suy, không phải cam kết kết quả.'
            )
    if kind == 'sales':
        chart_rows = [
            {key: row.get(key) for key in ('day', 'forecast', 'low', 'high')}
            for row in rows
        ]
    elif kind == 'units':
        chart_rows = [
            {'day': row.get('day'), 'forecast_units': row.get('forecast_units')}
            for row in rows
        ]
    elif kind == 'cash':
        chart_rows = [
            {key: row.get(key) for key in ('ending', 'known_balance', 'trend_balance', 'stress_balance')}
            for row in rows
        ]
    else:
        chart_rows = []
    return _result(
        fallback + '\n\nDự báo là ước lượng; xem giả định và sai số trong dashboard.',
        data,
        'Dự báo xác định từ snapshot dashboard',
        'forecast',
        rows,
        chart_rows=chart_rows,
        total_available_rows=total_available_rows,
        tool_topic=tool_topic,
    )


def _tokens(text):
    return {
        token for token in re.findall(r'[^\W_]+', normalize(text), flags=re.UNICODE)
        if len(token) >= 3 and token not in _STOPWORDS
    }


def _document_chunks(root):
    root = Path(root)
    if not root.exists():
        return [], []
    root = root.resolve()
    chunks = []
    warnings = []
    total_bytes = 0
    paths = sorted(path for path in root.rglob('*') if path.is_file() and path.suffix.lower() in _SUPPORTED_DOCUMENTS)
    for path in paths[:_MAX_DOCUMENTS]:
        try:
            resolved = path.resolve()
            if root not in resolved.parents:
                continue
            size = resolved.stat().st_size
            if size > _MAX_FILE_BYTES or total_bytes + size > _MAX_TOTAL_BYTES:
                warnings.append(f'{path.name}: vượt giới hạn kích thước, đã bỏ qua')
                continue
            text = resolved.read_bytes().decode('utf-8-sig')
        except (OSError, UnicodeDecodeError) as exc:
            warnings.append(f'{path.name}: không đọc được ({type(exc).__name__})')
            logging.warning('Unable to index local knowledge file %s: %s', path.name, exc)
            continue
        total_bytes += size
        section = path.stem
        buffer = []
        for line in text.splitlines():
            heading = re.match(r'^\s{0,3}#{1,6}\s+(.+?)\s*#*\s*$', line)
            if heading:
                if buffer:
                    chunks.append({
                        'source': path.relative_to(root).as_posix(),
                        'section': section,
                        'text': '\n'.join(buffer).strip(),
                    })
                    buffer = []
                section = heading.group(1).strip()[:120]
                continue
            if not line.strip():
                if buffer:
                    chunks.append({
                        'source': path.relative_to(root).as_posix(),
                        'section': section,
                        'text': '\n'.join(buffer).strip(),
                    })
                    buffer = []
                continue
            parts = [line[i:i + _CHUNK_CHARS] for i in range(0, len(line), _CHUNK_CHARS)]
            for part in parts:
                current = '\n'.join(buffer)
                if current and len(current) + len(part) + 1 > _CHUNK_CHARS:
                    chunks.append({
                        'source': path.relative_to(root).as_posix(),
                        'section': section,
                        'text': current.strip(),
                    })
                    buffer = []
                buffer.append(part)
        if buffer:
            chunks.append({
                'source': path.relative_to(root).as_posix(),
                'section': section,
                'text': '\n'.join(buffer).strip(),
            })
    if len(paths) > _MAX_DOCUMENTS:
        warnings.append(f'Đã giới hạn lập chỉ mục ở {_MAX_DOCUMENTS} tệp.')
    return chunks, warnings


_DOC_META_WORDS = {
    'tai', 'lieu', 'quy', 'trinh', 'chinh', 'sach', 'huong', 'dan',
    'dinh', 'noi', 'tham', 'khao', 'knowledge', 'base', 'theo', 'xem',
}


def _retrieve_documents(question, root):
    query = _tokens(question)
    if not query:
        return [], []
    chunks, warnings = _document_chunks(root)
    if not chunks:
        return [], warnings
    document_frequency = Counter()
    chunk_tokens = []
    heading_tokens = []
    for chunk in chunks:
        t_body = _tokens(chunk['text'])
        t_head = _tokens(chunk['section'])
        combined = t_body | t_head
        chunk_tokens.append(combined)
        heading_tokens.append(t_head)
        document_frequency.update(combined)
    ranked = []
    count = len(chunks)
    for chunk, tokens, h_tokens in zip(chunks, chunk_tokens, heading_tokens):
        overlap = query & tokens
        if not overlap:
            continue
        score = 0.0
        for token in overlap:
            idf = math.log(1 + (count - document_frequency[token] + 0.5) / (document_frequency[token] + 0.5))
            weight = 0.18 if token in _DOC_META_WORDS else 1.0
            if token in h_tokens:
                weight *= 1.75
            score += idf * weight
        score /= math.sqrt(max(4, len(tokens)))
        if chunk['source'].lower().endswith('readme.md'):
            score *= 0.35
        ranked.append((score, chunk))
    ranked.sort(key=lambda item: (-item[0], item[1]['source'], item[1]['section']))
    selected = []
    seen = set()
    for score, chunk in ranked:
        key = (chunk['source'], chunk['section'])
        if key in seen:
            continue
        selected.append((score, chunk))
        seen.add(key)
        if len(selected) == 4:
            break
    return selected, warnings


def _answer_document(question, data, root):
    matches, warnings = _retrieve_documents(question, root)
    if not matches:
        answer = 'Không tìm thấy đoạn tài liệu phù hợp trong knowledge_base/. Hãy thêm tệp .md hoặc .txt có nội dung liên quan.'
        if warnings:
            answer += '\n' + '; '.join(warnings)
        return _result(answer, data, 'Tra cứu tài liệu cục bộ', 'knowledge_base', [])
    rows = [{
        'source': chunk['source'],
        'section': chunk['section'],
        'excerpt': chunk['text'][:600],
    } for _, chunk in matches]
    citations = '\n'.join(
        f"[{row['source']} · {row['section']}] {row['excerpt']}"
        for row in rows
    )
    answer = (
        'Trích đoạn liên quan tìm thấy trong tài liệu nội bộ '
        '(nguyên văn; chưa suy diễn ngoài nội dung tài liệu):\n' + citations
    )
    if warnings:
        answer += '\n\nMột số tệp không được lập chỉ mục: ' + '; '.join(warnings)
    return _result(
        answer,
        data,
        'Tra cứu từ khóa cục bộ · RAG có trích dẫn',
        'knowledge_base',
        rows,
        [{'source': row['source'], 'section': row['section']} for row in rows],
    )


def _extract_near_future_forecast_dates(question, data):
    """If question asks sales/units on explicit dates within the 28-day forecast horizon, match them."""
    forecast_data = (data or {}).get('forecast') or {}
    sales_rows = forecast_data.get('sales') or []
    as_of = (data or {}).get('as_of')
    if not sales_rows or not isinstance(as_of, str) or len(as_of) < 10:
        return None
    normalized = normalize(question)
    if any(term in normalized for term in (
        'loi nhuan', 'gia von', 'don hang', 'so don', 'khach hang',
        'nhan vien', 'tra hang', 'hoan tra', 'thanh khoan', 'ton kho', 'lai lo',
    )):
        return None
    if not any(term in normalized for term in ('doanh thu', 'doanh so', 'luong ban', 'so luong', 'san luong')):
        return None
    try:
        checkpoint_day = date.fromisoformat(as_of[:10])
    except ValueError:
        return None
    forecast_by_day = {str(row.get('day', ''))[:10]: row for row in sales_rows if row.get('day')}
    if not forecast_by_day:
        return None

    m_range = re.search(
        r'(?:tu|trong khoang|giai doan)\s+(\d{4}-\d{2}-\d{2})\s+den\s+(\d{4}-\d{2}-\d{2})',
        normalized,
    )
    target_days = []
    if m_range:
        try:
            s_day, e_day = map(date.fromisoformat, m_range.groups())
        except ValueError:
            return None
        if s_day > checkpoint_day and e_day >= s_day:
            cur = s_day
            while cur <= e_day:
                target_days.append(cur.isoformat())
                cur += timedelta(days=1)
    else:
        for iso in re.findall(r'\bngay\s+(\d{4}-\d{2}-\d{2})\b', normalized):
            try:
                d = date.fromisoformat(iso)
            except ValueError:
                return None
            if d > checkpoint_day:
                target_days.append(d.isoformat())
        for d_s, m_s, y_s in re.findall(r'\bngay\s+(\d{1,2})[/-](\d{1,2})[/-](\d{4})\b', normalized):
            try:
                d = date(int(y_s), int(m_s), int(d_s))
            except ValueError:
                return None
            if d > checkpoint_day:
                target_days.append(d.isoformat())

    if not target_days:
        return None
    if not all(day in forecast_by_day for day in target_days):
        return None
    kind = 'units' if any(t in normalized for t in ('luong ban', 'so luong', 'san luong')) else 'sales'
    return kind, [forecast_by_day[day] for day in target_days]


def _answer_near_future_dates(question, data, kind, rows):
    field = 'forecast_units' if kind == 'units' else 'forecast'
    total = sum(float(row.get(field) or 0) for row in rows)
    metric_label = 'lượng bán dự báo' if kind == 'units' else 'doanh thu thuần dự báo'
    total_display = format_money(total) if kind == 'sales' else f'{total:,.0f}'.replace(',', '.')
    period_label = (
        _format_as_of_vi(rows[0]['day'])
        if len(rows) == 1
        else f"{_format_as_of_vi(rows[0]['day'])} đến {_format_as_of_vi(rows[-1]['day'])}"
    )
    answer = (
        f"Ngày {period_label} vượt mốc dữ liệu thực tế ({_format_as_of_vi(data.get('as_of'))}), hệ thống chuyển sang "
        f"chế độ dự báo: tổng {metric_label} là {total_display} (ước lượng từ mô hình dự báo, "
        "không phải giao dịch SQL đã ghi nhận)."
    )
    chart_rows = (
        [{'day': r.get('day'), 'forecast_units': r.get('forecast_units')} for r in rows]
        if kind == 'units'
        else [{k: r.get(k) for k in ('day', 'forecast', 'low', 'high')} for r in rows]
    )
    return _result(
        answer,
        data,
        'Định tuyến ngày tương lai gần → Mô hình dự báo',
        'forecast',
        rows,
        chart_rows=chart_rows,
    )


def _is_expiry_rescue_question(question):
    normalized = normalize(question)
    # Never hijack general store/warehouse inventory balance queries that only mention
    # "điều chuyển" as operational rationale without expiry/near-expiry context.
    if (
        ('ton kho' in normalized or 'gia tri ton' in normalized)
        and not any(t in normalized for t in ('can han', 'het han', 'can date', 'lo hang', 'xa hang', 'xa ton', 'fefo', 'khuyen mai can', 'giam gia can'))
    ):
        return False
    return any(term in normalized for term in (
        'luan chuyen', 'dieu chuyen', 'xa hang', 'xa ton', 'cuu hang can',
        'khuyen mai can', 'giam gia can', 'xu ly hang can', 'xu ly lo can',
    ))


def _answer_expiry_rescue(question, data):
    rescue = (data or {}).get('expiry_rescue') or []
    summary = (data or {}).get('expiry_summary') or {}
    if not rescue:
        return _result(
            'Hiện chưa phát sinh lô cận hạn ≤ 14 ngày vượt quá sức bán tự nhiên cần điều chuyển hoặc xả giảm giá.',
            data,
            'Kế hoạch cứu hàng cận hạn (Luân chuyển & Markdown)',
            'decision_support',
            [],
        )
    normalized = normalize(question)
    matched_store = _resolve_tool_store(question, {r.get('store') for r in rescue})
    scoped = [r for r in rescue if not matched_store or r.get('store') == matched_store]
    req_top = re.search(r'\btop\s+(\d+)\b', normalized)
    limit = max(1, min(30, int(req_top.group(1)))) if req_top else 12
    rows = scoped[:limit]
    risk_vnd = sum(float(r.get('at_risk_value') or 0) for r in scoped)
    rec_vnd = sum(float(r.get('expected_recovery') or 0) for r in scoped)
    fee_vnd = sum(float(r.get('transfer_fee') or 0) for r in scoped)
    transfer_cnt = sum(1 for r in scoped if int(r.get('transfer_units') or 0) > 0)
    store_note = f' tại {matched_store}' if matched_store else ' toàn chuỗi'
    fee_note = f' (đã trừ {format_money(round(fee_vnd))} chi phí xe bảo ôn nội thành)' if fee_vnd > 0 else ''
    answer = (
        f"Phát hiện {len(scoped)} lô cận hạn ≤ 14 ngày{store_note} vượt quá tốc độ tiêu thụ tự nhiên "
        f"(tổng giá vốn rủi ro {format_money(round(risk_vnd))}) tại checkpoint {_format_as_of_vi(data.get('as_of'))}. "
        f"Kế hoạch đề xuất gồm {transfer_cnt} tuyến điều chuyển nội bộ sang cửa hàng thiếu kệ kết hợp xả giảm giá 15%–40%, "
        f"dự kiến thu hồi ròng {format_money(round(rec_vnd))}{fee_note}. Cần quản lý cửa hàng kiểm đếm thực tế trước khi thực hiện."
    )
    chart_rows = (
        [{'product': r['product'], 'at_risk_value': r['at_risk_value'], 'expected_recovery': r['expected_recovery']} for r in rows[:8]]
        if len(rows) >= 2 else []
    )
    return _result(
        answer,
        data,
        'Tối ưu xử lý hàng cận hạn · Luân chuyển FEFO & Markdown',
        'decision_support',
        rows,
        chart_rows=chart_rows,
        total_available_rows=len(scoped),
        tool_topic='kế hoạch luân chuyển và xả hàng cận hạn',
    )


def _is_vip_clv_question(question):
    normalized = normalize(question)
    if any(term in normalized for term in ('ty le giu chan', 'retention', 'cohort')):
        return False
    return any(term in normalized for term in (
        'bg/nbd', 'bgnbd', 'gamma-gamma', 'p(alive)', 'xac suat con mua',
        'xac suat roi bo', 'nguy co roi bo', 'vip nguy co', 'giu chan khach',
        'vong doi khach', 'gia tri vong doi', 'du bao clv', 'khach vip can cham soc',
    )) or ('clv' in re.findall(r'[a-z0-9]+', normalized))


def _answer_vip_clv(question, data):
    vip_rows = (data or {}).get('vip_at_risk') or []
    clv_sum = (data or {}).get('clv_summary') or {}
    if not vip_rows and not clv_sum:
        return _result(
            'Snapshot hiện chưa có kết quả phân tích mô hình LightGBM-CLV & rủi ro khách hàng.',
            data,
            'Phân tích vòng đời khách hàng LightGBM-CLV',
            'decision_support',
            [],
        )
    normalized = normalize(question)
    req_top = re.search(r'\btop\s+(\d+)\b', normalized)
    limit = max(1, min(30, int(req_top.group(1)))) if req_top else 12
    rows = vip_rows[:limit]
    vip_cnt = int(clv_sum.get('vip_at_risk_count') or len(vip_rows))
    hot_cnt = int(clv_sum.get('hot_vip_at_risk_count') or 0)
    risk_vnd = float(clv_sum.get('vip_revenue_at_risk') or sum(r.get('revenue_at_risk', 0) for r in vip_rows))
    hot_vnd = float(clv_sum.get('hot_vip_revenue_at_risk') or 0)
    clv_tot = float(clv_sum.get('predicted_90d_clv_total') or 0)
    hot_fmt = f'{hot_cnt:,}'.replace(',', '.')
    vip_fmt = f'{vip_cnt:,}'.replace(',', '.')
    hot_note = (
        f" — trong đó có {hot_fmt} khách VIP thuộc nhóm NÓNG (vừa ngưng mua 25–90 ngày, rủi ro {format_money(round(hot_vnd))}) cần gọi điện giữ chân ngay"
        if hot_cnt > 0 else ''
    )
    answer = (
        f"Mô hình LightGBM-CLV tại checkpoint {_format_as_of_vi(data.get('as_of'))} ước tính "
        f"tổng CLV 90 ngày toàn tệp đạt {format_money(round(clv_tot))}, phát hiện "
        f"{vip_fmt} khách VIP suy giảm xác suất còn mua P(alive) (tổng doanh thu rủi ro {format_money(round(risk_vnd))}){hot_note}. "
        "Danh sách ưu tiên nhóm Nóng (25–90 ngày) lên đầu để đội CSKH xử lý trước."
    )
    chart_rows = (
        [{'name': r['name'], 'revenue_at_risk': r['revenue_at_risk'], 'clv_90d': r['clv_90d']} for r in rows[:10]]
        if len(rows) >= 2 else []
    )
    return _result(
        answer,
        data,
        'Mô hình LightGBM-CLV · Radar giữ chân khách VIP',
        'decision_support',
        rows,
        chart_rows=chart_rows,
    )


def _is_shrinkage_radar_question(question):
    normalized = normalize(question)
    if re.search(r'\b(thang|quy|nam)\s+\d', normalized) or re.search(r'\d{4}-\d{2}', normalized):
        return False
    if any(t in normalized for t in ('huy gio hang', 'bo gio hang', 'san pham', 'mat hang', 'nguyen nhan', 'ly do')):
        return False
    return bool(re.search(r'(?<!khach )\bhang huy\b', normalized)) or any(term in normalized for term in (
        'that thoat', 'hao hut', 'lech kiem ke', 'huy het han', 'radar hao hut',
    ))


def _answer_shrinkage_radar(question, data):
    shrink_rows = (data or {}).get('shrinkage') or []
    if not shrink_rows:
        return _result(
            'Snapshot hiện chưa có báo cáo chi tiết hao hụt & kiểm kê theo cửa hàng.',
            data,
            'Radar kiểm soát hao hụt kho & trả hàng',
            'decision_support',
            [],
        )
    matched_store = _resolve_tool_store(question, {r.get('store') for r in shrink_rows})
    scoped = [r for r in shrink_rows if not matched_store or r.get('store') == matched_store]
    total_shrink = sum(float(r.get('total_shrink_loss') or 0) for r in scoped)
    total_exp_loss = sum(float(r.get('expiry_loss') or 0) for r in scoped)
    total_st_loss = sum(float(r.get('stocktake_loss') or 0) for r in scoped)
    lead = scoped[0]
    if matched_store:
        answer = (
            f"Tại {matched_store} tính đến checkpoint {_format_as_of_vi(data.get('as_of'))}: tổng hao hụt kho lũy kế là "
            f"{format_money(round(total_shrink))} (hủy hết hạn {format_money(round(total_exp_loss))}, lệch kiểm kê {format_money(round(total_st_loss))}, "
            f"chiếm {_fmt_dec_vi(lead.get('shrink_rate_pct') or 0, 2)}% doanh thu thuần)."
        )
    else:
        answer = (
            f"Tổng hao hụt tồn kho lũy kế trên {len(scoped)} cửa hàng tại checkpoint {_format_as_of_vi(data.get('as_of'))} "
            f"là {format_money(round(total_shrink))} (gồm hủy hàng hết hạn {format_money(round(total_exp_loss))} "
            f"và lệch kiểm kê {format_money(round(total_st_loss))}). "
            f"Cửa hàng có giá trị hao hụt cao nhất là {lead.get('store')} ({format_money(round(float(lead.get('total_shrink_loss') or 0)))}, "
            f"tỷ lệ {_fmt_dec_vi(lead.get('shrink_rate_pct') or 0, 2)}% doanh thu)."
        )
    chart_rows = [
        {'store': r['store'], 'expiry_loss': float(r.get('expiry_loss') or 0), 'stocktake_loss': float(r.get('stocktake_loss') or 0)}
        for r in scoped[:10]
    ]
    return _result(
        answer,
        data,
        'Radar kiểm soát hao hụt tồn kho & trả hàng theo cửa hàng',
        'decision_support',
        scoped,
        chart_rows=chart_rows if len(chart_rows) >= 2 else [],
        tool_topic='hao hụt tồn kho theo cửa hàng',
    )


def _is_market_basket_question(question):
    normalized = normalize(question)
    return any(term in normalized for term in (
        'mua kem', 'mua chung', 'gio hang', 'ban cheo', 'cross sell', 'cross-sell', 'combo san pham', 'goi y combo',
    ))


def _answer_market_basket(question, data):
    combos = (data or {}).get('combos') or []
    if not combos:
        return _result(
            'Snapshot hiện chưa có dữ liệu phân tích cặp sản phẩm mua kèm.',
            data,
            'Phân tích giỏ hàng & gợi ý bán kèm (Market Basket)',
            'decision_support',
            [],
        )
    normalized = normalize(question)
    req_top = re.search(r'\btop\s+(\d+)\b', normalized)
    limit = max(1, min(20, int(req_top.group(1)))) if req_top else 10
    rows = combos[:limit]
    top_pair = rows[0]
    z_note = f", z = {_fmt_dec_vi(top_pair['z_score'], 2)}" if top_pair.get('z_score') is not None else ''
    answer = (
        f"Phân tích giỏ hàng trên 6.000 hóa đơn gần nhất tại checkpoint {_format_as_of_vi(data.get('as_of'))}: "
        f"cặp mua kèm mạnh nhất là \"{top_pair['product_a']}\" + \"{top_pair['product_b']}\" "
        f"(Lift = {_fmt_dec_vi(top_pair['lift_score'], 2)}, xác suất mua kèm {_fmt_dec_vi(top_pair['confidence_pct'], 1)}%, "
        f"{_fmt_int_vi(top_pair['co_orders'])} hóa đơn chung{z_note}). "
        "Các cặp đều được kiểm định độc lập Siêu bội 2×2 và hiệu chỉnh đa giả thuyết BH-FDR trước khi đề xuất xếp kệ/combo."
    )
    chart_rows = [
        {
            'name': f"{str(r['product_a'])[:14]} + {str(r['product_b'])[:14]}",
            'lift_score': float(r.get('lift_score') or 0),
            'confidence_pct': float(r.get('confidence_pct') or 0),
        }
        for r in rows[:8]
    ] if len(rows) >= 2 else []
    return _result(
        answer,
        data,
        'Phân tích giỏ hàng & gợi ý combo bán kèm (Market Basket · BH-FDR)',
        'decision_support',
        rows,
        chart_rows=chart_rows,
    )


def _is_supplier_po_question(question):
    normalized = normalize(question)
    if any(t in normalized for t in ('thong ke', 'lich su', 'da dat', 'da mua')) or bool(
        re.search(r'\b(?:nam\s+20\d{2}|thang\s+\d{1,2}|quy\s*[1-4]|\d{4}-\d{2}-\d{2})\b', normalized)
    ):
        return False
    has_po = any(t in normalized for t in ('gom don', 'gom po', 'tong hop po', 'po theo nha cung cap', 'po theo ncc', 'dat hang theo nha cung cap', 'dat hang theo ncc', 'giu don', 'credit hold', 'mov'))
    return has_po


def _answer_supplier_po(question, data):
    rows = (data or {}).get('supplier_po') or []
    summary = (data or {}).get('supplier_po_summary') or {}
    if not rows:
        return _result(
            'Hiện chưa có đề xuất đơn mua hàng gom theo nhà cung cấp trong snapshot.',
            data,
            'Tổng hợp PO theo Nhà cung cấp · Kiểm tra MOV & Credit Hold',
            'decision_support',
            [],
        )
    tot_cost = float(summary.get('total_po_cost') or sum(r.get('total_po_cost', 0) for r in rows))
    urg_cost = float(summary.get('urgent_po_cost') or sum(r.get('urgent_po_cost', 0) for r in rows))
    hold_cnt = int(summary.get('credit_hold_suppliers') or 0)
    hold_note = (
        f"; cảnh báo {hold_cnt} nhà cung cấp đang có công nợ quá hạn dễ bị giữ đơn (Credit Hold), cần kế toán thanh toán trước khi gửi PO"
        if hold_cnt > 0 else '; tất cả nhà cung cấp đều không vướng nợ quá hạn'
    )
    answer = (
        f"Tổng hợp đơn mua hàng (PO) trên {len(rows)} nhà cung cấp tại checkpoint {_format_as_of_vi(data.get('as_of'))}: "
        f"ngân sách PO khẩn cấp/ưu tiên (≤ 7 ngày) là {format_money(round(urg_cost))} trên tổng đề xuất định kỳ {format_money(round(tot_cost))}"
        f"{hold_note}."
    )
    chart_rows = [
        {'supplier_name': r['supplier_name'], 'urgent_po_cost': r['urgent_po_cost'], 'total_po_cost': r['total_po_cost']}
        for r in rows[:10]
    ]
    return _result(
        answer,
        data,
        'Gom đơn PO theo Nhà cung cấp · Kiểm tra MOV & Công nợ quá hạn',
        'decision_support',
        rows,
        chart_rows=chart_rows if len(chart_rows) >= 2 else [],
    )


def _is_working_capital_question(question):
    normalized = normalize(question)
    tokens = set(re.findall(r'[a-z0-9]+', normalized))
    return (
        any(k in tokens for k in ('ccc', 'dio', 'dso', 'dpo'))
        or any(term in normalized for term in (
            'chu ky chuyen doi tien', 'chu ky tien mat', 'von luu dong', 'vong quay von',
            'ngay ton kho binh quan', 'ngay thu tien', 'chiem dung von',
        ))
    )


def _answer_working_capital(question, data):
    wc = (data or {}).get('working_capital')
    hist = (data or {}).get('working_capital_history') or []
    if not wc:
        return _result(
            'Snapshot hiện chưa đủ lịch sử sổ cái để tính chu kỳ chuyển đổi tiền mặt (CCC = DIO + DSO − DPO).',
            data,
            'Quản trị Vốn lưu động & Chu kỳ tiền mặt (CCC)',
            'decision_support',
            [],
        )
    ccc = wc.get('ccc_days')
    dio = wc.get('dio_days')
    dso = wc.get('dso_days')
    dpo = wc.get('dpo_days')
    nwc = wc.get('net_working_capital')
    flt = wc.get('supplier_float_benefit') or 0
    ccc_txt = _fmt_dec_vi(ccc, 1, signed=True) if ccc is not None else '—'
    flt_note = (
        f" Nhờ CCC âm ({ccc_txt} ngày), chuỗi đang thu tiền bán lẻ trước hạn phải trả nhà cung cấp, tạo nguồn vốn lưu động tự tài trợ khoảng {format_money(round(flt))}."
        if ccc is not None and ccc < 0 else ''
    )
    answer = (
        f"Phân tích vốn lưu động tại checkpoint {_format_as_of_vi(data.get('as_of'))}: "
        f"DIO = {_fmt_dec_vi(dio or 0, 1)} ngày (tồn kho {format_money(wc['stock'])}), "
        f"DSO = {_fmt_dec_vi(dso or 0, 1)} ngày (phải thu {format_money(wc['receivables'])}), "
        f"DPO = {_fmt_dec_vi(dpo or 0, 1)} ngày (phải trả NCC {format_money(wc['payables'])}) "
        f"→ Chu kỳ chuyển đổi tiền mặt CCC = {ccc_txt} ngày ({wc.get('status_label')}; vốn lưu động ròng {format_money(nwc)})."
        f"{flt_note}"
    )
    chart_rows = [
        {
            'month': str(r.get('month', ''))[:7],
            'dio_days': float(r.get('dio_days') or 0),
            'dpo_days': float(r.get('dpo_days') or 0),
            'ccc_days': float(r.get('ccc_days') or 0),
        }
        for r in reversed(hist[:12])
    ] if len(hist) >= 2 else []
    return _result(
        answer,
        data,
        'Quản trị Vốn lưu động CFO · CCC = DIO + DSO − DPO',
        'decision_support',
        hist[:12],
        chart_rows=chart_rows,
    )


def _is_model_health_question(question):
    normalized = normalize(question)
    if ('suc khoe' in normalized or 'sla' in normalized or 'hieu chuan' in normalized) and (
        'mo hinh' in normalized or 'du bao' in normalized or 'mlops' in normalized
    ):
        return True
    return any(term in normalized for term in (
        'suc khoe mo hinh', 'truot mo hinh', 'model health', 'drift monitor',
        'bias drift', 'sla mo hinh', 'giam sat mlops', 'do bao phu hieu chuan',
    ))


def _is_capabilities_question(question):
    normalized = normalize(question)
    tokens = re.findall(r'[a-z0-9]+', normalized)
    if any(t in normalized for t in ('tai lieu', 'quy trinh', 'chinh sach', 'noi quy', 'knowledge base')):
        return False
    has_explicit_period = bool(
        re.search(r'\b(?:thang|quy)\s+\d|\bnam\s+20\d{2}\b|\b(?:hom nay|hom qua|tuan nay|tuan truoc|thang truoc)\b', normalized)
    )
    if not has_explicit_period and any(term in normalized for term in (
        'toi co the hoi gi', 'toi co the hoi nhung', 'toi hoi duoc gi', 'hoi duoc nhung gi',
        'hoi nhung cau hoi nao', 'hoi nhu the nao', 'cach dat cau hoi',
        'dat cau hoi dung', 'ho tro nhung cau hoi nao', 'tra loi nhung loai cau hoi', 'tra loi nhung cau hoi',
        'danh muc chi tieu', 'goi y cau hoi',
        'ban co the giup gi', 'ban lam duoc gi', 'co the lam gi',
        'huong dan su dung tro ly', 'gioi thieu chuc nang', 'giup gi cho toi',
    )):
        return True
    if any(k in normalized for k in (
        'doanh thu', 'loi nhuan', 'gia von', 'ton kho', 'khach', 'nha cung cap',
        'du bao', 'ccc', 'ebitda', 'lai lo', 'don hang', 'san pham', 'thang ', 'nam ',
    )):
        return False
    return (
        normalized in {'xin chao', 'chao ban', 'hello', 'hi', 'help', 'tro giup', 'huong dan'}
        or (len(tokens) <= 5 and any(t in tokens for t in ('chao', 'hello', 'help')))
    )


def _answer_capabilities_guide(data):
    answer = (
        f"Xin chào! Tôi là Trợ lý Điều hành Bản sao Số Bán lẻ (mốc dữ liệu {_format_as_of_vi((data or {}).get('as_of'))}). "
        "Tôi hỗ trợ 6 nhóm phân tích chuẩn kế toán & vận trù học:\n"
        "• Kinh doanh & Lãi/Lỗ (Text-to-SQL): doanh thu thuần, lợi nhuận gộp, Store EBITDA, P&L theo tháng/chi nhánh/kênh, so sánh 2 kỳ & cùng kỳ năm ngoái, AOV.\n"
        "• Dự báo định lượng bất định: doanh thu & sản lượng 28 ngày bằng Học máy & Học sâu (LightGBM, XGBoost, PyTorch DLinear/GRU + Pinball Quantile 90%), dòng tiền 13 tuần (3 kịch bản).\n"
        "• Tồn kho chuỗi lạnh & Mua hàng: đặt hàng Học tăng cường PPO-FEFO (trần 65% vòng đời), gom PO theo nhà cung cấp (MOV & Credit Hold), cứu hàng cận hạn.\n"
        "• Khách hàng & Giỏ hàng: radar VIP Nóng rời bỏ (LightGBM-CLV + PyTorch ResNet CLV), công nợ phải thu, combo mua kèm (Siêu bội 2×2 + BH-FDR).\n"
        "• Kiểm soát CFO & MLOps: chu kỳ tiền mặt CCC, hao hụt kiểm kê, dò bất thường BH-FDR, giám sát SLA mô hình & tra cứu quy trình nội bộ.\n"
        "• Công thức đặt câu hỏi chuẩn: [Chỉ tiêu] + [Phân nhóm / Top N] + [Kênh / Cửa hàng] + [Khoảng thời gian] (ví dụ: \"Top 5 sản phẩm doanh thu tháng 10/2026 kênh Online\")."
    )
    return _result(
        answer,
        data,
        'Hướng dẫn năng lực Trợ lý Điều hành V5',
        'decision_support',
        [],
        suggestions=[
            'Tình hình kinh doanh hôm nay thế nào?',
            'EBITDA của từng cửa hàng năm 2026 là bao nhiêu?',
            'Chu kỳ chuyển đổi tiền mặt CCC hiện tại thế nào?',
            'Gom đơn đặt hàng PO theo nhà cung cấp',
            'Khách VIP nào có nguy cơ rời bỏ cần gọi điện ngay?',
            'Dự báo dòng tiền 13 tuần tới có nguy cơ thiếu hụt tiền không?',
        ],
    )


def _is_whatif_leadtime_question(question):
    normalized = normalize(question)
    has_cond = any(t in normalized for t in ('neu ', 'gia su', 'gia dinh', 'kich ban', 'what if', 'what-if'))
    has_delay = bool(re.search(r'(?:giao\s+(?:hang\s+)?(?:tre|cham)|lead\s*time|thoi gian giao).*?\b(\d+)\s*ngay\b', normalized))
    return has_delay and (has_cond or 'them' in normalized or 'anh huong' in normalized)


def _answer_whatif_leadtime(question, data):
    normalized = normalize(question)
    m = re.search(r'\b(\d+)\s*ngay\b', normalized)
    delta_days = max(0, min(30, int(m.group(1)))) if m else 3
    repl = ((data or {}).get('forecast') or {}).get('replenishment') or []
    if not repl:
        return _result('Snapshot hiện chưa có dữ liệu chính sách tồn kho để mô phỏng What-If.', data, 'Mô phỏng What-If Lead-time', 'decision_support', [])
    matched_store = _resolve_tool_store(question, {r.get('store') for r in repl})
    scoped = [r for r in repl if not matched_store or r.get('store') == matched_store]
    sim_rows = []
    base_po = 0.0
    sim_po = 0.0
    capped_cnt = 0
    l0_plus_r = 21.0  # base lead (5d) + review cycle (16d), synchronized with forecast.py & app.js
    scale_sigma = math.sqrt((l0_plus_r + delta_days) / l0_plus_r)
    for r in scoped:
        daily = float(r.get('daily_units') or 0)
        base_u = int(r.get('suggested_units') or 0)
        avail = int(r.get('available') or 0) + int(r.get('incoming') or 0) - int(r.get('expiring_waste_units') or 0)
        shelf = int(r.get('shelf_life_days') or 0)
        ucost = float(r.get('unit_cost') or 0)
        item_review = float(r.get('review_days_policy') or 16.0)
        item_horizon = max(2.0, 5.0 + item_review)
        item_scale = math.sqrt((item_horizon + delta_days) / item_horizon)
        # Additional cycle demand + pooled lead-time safety stock, bounded by FEFO shelf-life ceiling
        raw_extra = int(round(daily * delta_days + daily * 1.28 * (item_scale - 1.0) * math.sqrt(item_horizon)))
        uncapped_u = base_u + max(0, raw_extra)
        if shelf > 0:
            max_cover = float(r.get('fefo_max_cover_days') or (max(2, int(shelf * 0.65)) if shelf < 8 else max(5, int(shelf * 0.65))))
            fefo_cap_units = max(0, math.ceil(daily * max_cover) - max(0, avail))
            if uncapped_u > max(base_u, fefo_cap_units):
                sim_u = max(base_u, fefo_cap_units)
                is_capped = True
                capped_cnt += 1
            else:
                sim_u = uncapped_u
                is_capped = False
        else:
            sim_u = uncapped_u
            is_capped = False
        du = max(0, sim_u - base_u)
        d_cost = round(du * ucost)
        base_po += base_u * ucost
        sim_po += sim_u * ucost
        if du > 0 or base_u > 0:
            sim_rows.append({
                'store': r.get('store'),
                'product': r.get('product'),
                'shelf_life_days': shelf,
                'base_units': base_u,
                'sim_units': sim_u,
                'delta_units': du,
                'delta_po_cost': d_cost,
                'fefo_capped': 'Có (khóa trần)' if is_capped else 'Không',
            })
    sim_rows.sort(key=lambda x: (-x['delta_po_cost'], -x['sim_units']))
    delta_po = sim_po - base_po
    store_txt = f' tại {matched_store}' if matched_store else ' toàn chuỗi'
    answer = (
        f"Mô phỏng What-If khi nhà cung cấp giao trễ thêm +{delta_days} ngày{store_txt} "
        f"(hệ số gộp phương sai độ bất định cung ứng ×{_fmt_dec_vi(scale_sigma, 2)}): "
        f"tổng ngân sách PO đề xuất tăng từ {format_money(round(base_po))} lên {format_money(round(sim_po))} "
        f"(tăng thêm +{format_money(round(delta_po))}). Đặc biệt, trần hạn dùng FEFO 65% đã tự động khóa "
        f"{_fmt_int_vi(capped_cnt)} dòng hàng tươi sống/ngắn ngày để ngăn nhập bù quá tay gây hủy hàng hết hạn."
    )
    chart_rows = [
        {'product': r['product'], 'delta_po_cost': r['delta_po_cost']}
        for r in sim_rows[:8] if r['delta_po_cost'] > 0
    ]
    return _result(
        answer,
        data,
        f'Mô phỏng What-If Chuỗi cung ứng (+{delta_days} ngày giao trễ · Trần FEFO 65%)',
        'decision_support',
        sim_rows[:12],
        chart_rows=chart_rows if len(chart_rows) >= 2 else [],
        total_available_rows=len(sim_rows),
        tool_topic=f'mô phỏng giao trễ +{delta_days} ngày',
    )


def _is_slow_movers_question(question):
    normalized = normalize(question)
    if (
        re.search(r'\b(thang|quy|nam)\s+\d', normalized)
        or re.search(r'\b[tq]\d{1,2}[/-]\d{4}\b', normalized)
        or re.search(r'\d{4}-\d{2}', normalized)
        or any(t in normalized for t in ('cua hang', 'chi nhanh', 'ch nao'))
    ):
        return False
    return any(term in normalized for term in (
        'ban cham', 'ban e', 'ton dong', 'ton lau', 'cham luan chuyen',
    ))


def _answer_slow_movers(question, data):
    prods = (data or {}).get('products') or []
    inv = (data or {}).get('inventory') or []
    if not prods and not inv:
        return _result('Snapshot hiện chưa có dữ liệu tốc độ tiêu thụ và tồn kho sản phẩm.', data, 'Phân tích hàng bán chậm & tồn đọng', 'decision_support', [])
    inv_by_prod = {}
    val_by_prod = {}
    for r in inv:
        pn = r.get('product') or r.get('name')
        if pn:
            inv_by_prod[pn] = inv_by_prod.get(pn, 0) + int(r.get('available') or 0)
            val_by_prod[pn] = val_by_prod.get(pn, 0.0) + float(r.get('value') or 0.0)
    normalized = normalize(question)
    by_overstock = 'ton dong' in normalized or 'ton lau' in normalized
    enriched = []
    for p in prods:
        pname = p.get('name') or '—'
        units = int(p.get('units') or 0)
        ns = float(p.get('net_sales') or 0)
        avail = inv_by_prod.get(pname, 0)
        ival = round(val_by_prod.get(pname, 0.0))
        enriched.append({
            'product': pname,
            'units': units,
            'net_sales': round(ns),
            'available': avail,
            'lot_value': ival,
        })
    if by_overstock and any(r['available'] > 0 for r in enriched):
        enriched.sort(key=lambda r: (-r['available'], r['units']))
        mode_lbl = 'tồn đọng cao / tiêu thụ chậm'
    else:
        enriched.sort(key=lambda r: (r['units'], r['net_sales']))
        mode_lbl = 'sản lượng bán chậm nhất'
    req_top = re.search(r'\btop\s+(\d+)\b', normalized)
    limit = max(1, min(30, int(req_top.group(1)))) if req_top else 12
    rows = enriched[:limit]
    lead = rows[0] if rows else {}
    answer = (
        f"Phân tích {len(enriched)} mặt hàng toàn chuỗi theo tiêu chí {mode_lbl} tại checkpoint {_format_as_of_vi((data or {}).get('as_of'))}: "
        f"đứng đầu danh sách cần rà soát là \"{lead.get('product', '—')}\" "
        f"(tổng tiêu thụ lũy kế {_fmt_int_vi(lead.get('units', 0))} đơn vị, doanh thu {format_money(lead.get('net_sales', 0))}, "
        f"tồn khả dụng hiện tại {_fmt_int_vi(lead.get('available', 0))} đơn vị — vốn tồn {format_money(lead.get('lot_value', 0))}). "
        "Gợi ý kết hợp khuyến mãi gói combo (Market Basket) hoặc giảm tần suất đặt hàng bổ sung."
    )
    chart_rows = [{'product': r['product'], 'available': r['available'], 'units': r['units']} for r in rows[:10]] if len(rows) >= 2 else []
    return _result(
        answer,
        data,
        'Kiểm soát Danh mục SKU Bán chậm & Tồn đọng vốn',
        'decision_support',
        rows,
        chart_rows=chart_rows,
        total_available_rows=len(enriched),
        tool_topic='sản phẩm bán chậm và tồn đọng',
    )


def _is_data_catalog_question(question):
    normalized = normalize(question)
    return any(term in normalized for term in (
        'du lieu cua toi', 'he thong co nhung du lieu', 'co nhung du lieu gi',
        'co so du lieu gom', 'co so du lieu co bao nhieu bang', 'bao nhieu bang',
        'mien nghiep vu', 'gom nhung bang nao', 'tong quan du lieu',
        'du lieu gi', 'truy van duoc nhung du lieu', 'truy van duoc het',
        'moc cap nhat du lieu', 'cap nhat du lieu moi nhat',
    ))


def _answer_data_catalog_overview(data):
    stores_cnt = len((data or {}).get('stores') or []) or 10
    prods_cnt = len((data or {}).get('products') or []) or 60
    sup_cnt = len((data or {}).get('suppliers') or []) or 10
    rows = [
        {'domain': '1. Cửa hàng & Nhân sự', 'scope': f'{stores_cnt} chi nhánh TP.HCM · 120 nhân viên (đã ẩn lương cá nhân)', 'example_query': 'Có bao nhiêu nhân viên ở các cửa hàng?'},
        {'domain': '2. Danh mục, Giá & Hạn dùng', 'scope': f'6 ngành hàng · {prods_cnt} SKU · lịch sử giá & quy cách FEFO', 'example_query': 'Doanh thu theo danh mục sản phẩm tháng 10 năm 2026'},
        {'domain': '3. Bán hàng & Giờ cao điểm', 'scope': '4,15 triệu đơn POS / Online / B2B · chiết khấu · trả hàng · thiếu kệ', 'example_query': 'Doanh thu theo từng giờ trong ngày 10/10/2026'},
        {'domain': '4. Tồn kho FEFO & ABC', 'scope': 'Tồn khả dụng, đặt giữ, phân loại Pareto ABC, lô cận hạn & hao hụt', 'example_query': 'Phân tích ABC tồn kho hiện tại'},
        {'domain': '5. Khách hàng & Điểm tích lũy', 'scope': '20.000 khách định danh (4 hạng loyalty, LightGBM/ResNet CLV, AR công nợ, đã ẩn SĐT)', 'example_query': 'Phân bố hạng thành viên khách hàng'},
        {'domain': '6. Nhà cung cấp & Mua hàng (PO)', 'scope': f'{sup_cnt} NCC · đơn mua PO · phiếu nhập kho · thanh toán & giao trễ', 'example_query': 'Danh sách nhà cung cấp và kỳ hạn thanh toán'},
        {'domain': '7. BCTC & Sổ cái Kế toán kép', 'scope': 'Bảng CĐKT, 24 tài khoản, P&L, Store EBITDA, Lưu chuyển tiền tệ, TSCĐ & Thuế', 'example_query': 'Bảng cân đối kế toán hiện tại thế nào?'},
        {'domain': '8. Dự báo AI & Mô phỏng What-If', 'scope': 'Doanh thu/sản lượng 28 ngày (ML+DL & Pinball 90%), dòng tiền 13 tuần, PPO-FEFO & What-If', 'example_query': 'Dự báo doanh thu 7 ngày tới'},
    ]
    answer = (
        f"Bản sao Số Bán lẻ tại mốc {_format_as_of_vi((data or {}).get('as_of'))} đang kết nối trực tiếp toàn bộ 8 miền dữ liệu nghiệp vụ "
        f"(chỉ đọc qua role retail_chat_reader; tự động chặn ghi/xóa và chặn truy vấn trực tiếp các trường nhạy cảm SĐT/lương cá nhân):\n"
        f"• Quy mô vận hành: {stores_cnt} cửa hàng, {prods_cnt} sản phẩm thuộc 6 danh mục, {sup_cnt} nhà cung cấp, 120 nhân viên và 20.000 khách hàng định danh.\n"
        "• Tài chính – Kế toán – Điều hành: Bảng cân đối kế toán, 24 tài khoản sổ cái, P&L & Store EBITDA, lưu chuyển tiền tệ, khấu hao TSCĐ, quyết toán thuế GTGT, phân tích ABC và doanh thu từng khung giờ.\n"
        "Bạn có thể hỏi tự nhiên bằng tiếng Việt hoặc bấm nhanh các câu mẫu dưới đây."
    )
    return _result(
        answer,
        data,
        'Bản đồ Dữ liệu & Miền nghiệp vụ Bản sao Số (Read-Only)',
        'decision_support',
        rows,
        suggestions=[
            'Bảng cân đối kế toán hiện tại thế nào?',
            'Doanh thu theo danh mục sản phẩm tháng 10 năm 2026',
            'Phân tích ABC tồn kho hiện tại',
            'Có bao nhiêu nhân viên ở các cửa hàng?',
            'Phân bố hạng thành viên khách hàng',
        ],
    )


def _is_lost_demand_question(question):
    normalized = normalize(question)
    if re.search(r'\b(thang|quy|nam)\s+\d', normalized) or re.search(r'\d{4}-\d{2}', normalized):
        return False
    if any(t in normalized for t in ('kenh', 'cua hang', 'chi nhanh')):
        return False
    if re.search(r'\bhet han\b', normalized) or any(t in normalized for t in ('can han', 'can date', 'han su dung')):
        return False
    return any(term in normalized for term in (
        'thieu hang', 'dut ke', 'mat doanh thu do thieu', 'mat co hoi', 'khong du hang',
        'dang het hang', 'bi het hang', 'san pham het hang', 'mat hang het hang',
    ))


def _answer_lost_demand(question, data):
    lost = (data or {}).get('lost') or []
    inv = (data or {}).get('inventory') or []
    zero_stock = [r for r in inv if int(r.get('available') or 0) <= 0]
    if not lost and not zero_stock:
        return _result('Snapshot hiện không ghi nhận mặt hàng đứt kệ hoặc nhu cầu bị mất do thiếu tồn kho.', data, 'Phân tích đứt kệ & nhu cầu bị mất', 'decision_support', [])
    normalized = normalize(question)
    req_top = re.search(r'\btop\s+(\d+)\b', normalized)
    limit = max(1, min(30, int(req_top.group(1)))) if req_top else 12
    rows = [
        {
            'product': r.get('name'),
            'affected_orders': int(r.get('affected_orders') or 0),
            'short_units': int(r.get('short_units') or 0),
        }
        for r in lost[:limit]
    ]
    tot_short = sum(int(r.get('short_units') or 0) for r in lost)
    tot_ord = sum(int(r.get('affected_orders') or 0) for r in lost)
    lead = rows[0] if rows else {}
    zero_note = (
        f' Tại đúng thời điểm snapshot hiện tại có {len(zero_stock)} vị trí SKU–kho đang có tồn khả dụng bằng 0.'
        if zero_stock else ' Tại thời điểm snapshot hiện tại tất cả vị trí kệ đã được bổ sung tồn dương (> 0).'
    )
    answer = (
        f"Thống kê nhu cầu bị mất do thiếu hàng lũy kế trên {len(lost)} sản phẩm tại checkpoint {_format_as_of_vi((data or {}).get('as_of'))}: "
        f"tổng lượng thiếu hụt {_fmt_int_vi(tot_short)} đơn vị trên {_fmt_int_vi(tot_ord)} lượt đơn bị ảnh hưởng "
        f"(cao nhất là \"{lead.get('product', '—')}\" với {_fmt_int_vi(lead.get('short_units', 0))} đơn vị thiếu)."
        f"{zero_note}"
    )
    chart_rows = [{'product': r['product'], 'short_units': r['short_units']} for r in rows[:10]] if len(rows) >= 2 else []
    return _result(
        answer,
        data,
        'Phân tích Đứt kệ & Nhu cầu bị mất (Lost Demand)',
        'decision_support',
        rows,
        chart_rows=chart_rows,
        total_available_rows=len(lost),
        tool_topic='mặt hàng thiếu hàng và đứt kệ',
    )


def _is_receivables_question(question):
    normalized = normalize(question)
    if any(t in normalized for t in ('nha cung cap', 'ncc', 'phai tra')):
        return False
    return any(term in normalized for term in (
        'phai thu', 'khach no', 'no tien cong ty', 'khach hang nao dang no',
        'khach hang no', 'cong no khach', 'thu hoi no',
        'no qua han cua khach', 'tong no qua han', 'no qua han khach',
    ))


def _answer_receivables(question, data):
    recs = (data or {}).get('receivables') or []
    if not recs:
        return _result('Hiện không có khoản công nợ phải thu khách hàng nào đang mở tại checkpoint.', data, 'Quản trị Công nợ Phải thu (AR)', 'decision_support', [])
    as_of_str = str((data or {}).get('as_of') or '')[:10]
    try:
        ref_day = date.fromisoformat(as_of_str)
    except ValueError:
        ref_day = date.today()
    by_cust = {}
    total_ar = 0.0
    total_ovd = 0.0
    for r in recs:
        cust = r.get('customer') or 'Khách lẻ'
        amt = float(r.get('outstanding') or 0)
        due_s = str(r.get('due_at') or '')[:10]
        is_ovd = False
        if len(due_s) == 10:
            try:
                is_ovd = date.fromisoformat(due_s) < ref_day
            except ValueError:
                is_ovd = False
        total_ar += amt
        if is_ovd:
            total_ovd += amt
        agg = by_cust.setdefault(cust, {'customer': cust, 'invoice_count': 0, 'outstanding': 0.0, 'overdue_amount': 0.0, 'earliest_due': due_s or '—'})
        agg['invoice_count'] += 1
        agg['outstanding'] += amt
        if is_ovd:
            agg['overdue_amount'] += amt
        if due_s and (agg['earliest_due'] == '—' or due_s < agg['earliest_due']):
            agg['earliest_due'] = due_s
    ranked = sorted(by_cust.values(), key=lambda x: (-x['outstanding'], -x['overdue_amount']))
    for item in ranked:
        item['outstanding'] = round(item['outstanding'])
        item['overdue_amount'] = round(item['overdue_amount'])
    normalized = normalize(question)
    req_top = re.search(r'\btop\s+(\d+)\b', normalized)
    limit = max(1, min(50, int(req_top.group(1)))) if req_top else 15
    rows = ranked[:limit]
    lead = rows[0]
    answer = (
        f"Tổng công nợ phải thu khách hàng đang mở tại checkpoint {_format_as_of_vi((data or {}).get('as_of'))} là "
        f"{format_money(round(total_ar))} trên {_fmt_int_vi(len(recs))} hóa đơn của {_fmt_int_vi(len(ranked))} khách hàng "
        f"(trong đó quá hạn thanh toán {format_money(round(total_ovd))}). "
        f"Khách hàng có dư nợ cao nhất là {lead['customer']} ({format_money(lead['outstanding'])}, {lead['invoice_count']} hóa đơn)."
    )
    chart_rows = [{'customer': r['customer'], 'outstanding': r['outstanding'], 'overdue_amount': r['overdue_amount']} for r in rows[:10]] if len(rows) >= 2 else []
    return _result(
        answer,
        data,
        'Quản trị Công nợ Phải thu Khách hàng (Accounts Receivable)',
        'decision_support',
        rows,
        chart_rows=chart_rows,
        total_available_rows=len(ranked),
        tool_topic='công nợ phải thu khách hàng',
    )


def _is_store_ebitda_question(question):
    normalized = normalize(question)
    has_store_ref = any(t in normalized for t in ('cua hang', 'chi nhanh'))
    if 'ebitda' in normalized:
        return True
    # Prevent "trả lại cao nhất" / "hàng trả lại" from false-matching "lãi cao nhất"
    if any(t in normalized for t in ('tra lai', 'tra hang', 'hoan tra')):
        return False
    if has_store_ref and any(t in normalized for t in (
        'bi lo', 'dang lo', 'thua lo', 'hieu qua nhat', 'lam an hieu qua', 'lai cao nhat', 'lai thap nhat',
    )):
        return True
    return False


def _answer_store_ebitda(question, data):
    normalized = normalize(question)
    as_of_str = str((data or {}).get('as_of') or '')[:10]
    period_label = 'lũy kế toàn kỳ đến checkpoint'
    rows_src = (data or {}).get('store_pnl') or []
    explicit_period_label = None
    # Support explicit period filter (e.g. "năm 2026", "tháng 11/2026", "quý 3/2026") via server.sales_breakdown!
    try:
        from .sql_chat import _parse_single_date_expr
        from .server import sales_breakdown
        if as_of_str:
            ref_today = date.fromisoformat(as_of_str)
            parsed = _parse_single_date_expr(question, ref_today)
            if parsed is not None:
                s_day, e_excl, p_lbl = parsed
                explicit_period_label = p_lbl
                e_incl = min(ref_today, e_excl - timedelta(days=1))
                if s_day <= e_incl:
                    bd = sales_breakdown(s_day.isoformat(), e_incl.isoformat())
                    if bd.get('store_pnl'):
                        rows_src = bd['store_pnl']
                        period_label = f'trong {p_lbl}'
                    else:
                        rows_src = []
                else:
                    rows_src = []
    except Exception:
        if explicit_period_label is not None:
            rows_src = []
    if explicit_period_label is not None and not rows_src:
        return _result(
            f'Không thể tổng hợp Store EBITDA riêng cho {explicit_period_label} (truy vấn sổ cái quá giới hạn hoặc chưa có phát sinh trong kỳ). '
            'Hệ thống chủ động dừng thay vì trả nhầm số lũy kế toàn kỳ; hãy thử thu hẹp theo từng tháng/quý hoặc xem báo cáo Lãi/Lỗ theo cửa hàng.',
            data,
            'Hiệu quả Cửa hàng · Chưa tổng hợp được kỳ yêu cầu',
            'decision_support',
            [],
            suggestions=[
                'EBITDA của từng cửa hàng tháng 10 năm 2026',
                'Lãi lỗ tháng 10 năm 2026 theo cửa hàng',
                'EBITDA lũy kế từng cửa hàng hiện tại',
            ],
        )
    if not rows_src:
        return _result('Snapshot hiện chưa có báo cáo Store EBITDA & Lãi/Lỗ chi tiết theo cửa hàng.', data, 'Hiệu quả Cửa hàng · EBITDA & Lợi nhuận trước thuế', 'decision_support', [])
    matched_store = _resolve_tool_store(question, {r.get('store') for r in rows_src})
    scoped = [dict(r) for r in rows_src if not matched_store or r.get('store') == matched_store]
    ask_loss = any(t in normalized for t in ('bi lo', 'dang lo', 'thua lo', 'thap nhat', 'kem nhat'))
    sort_col = 'ebitda' if 'ebitda' in normalized else 'profit_before_income_tax'
    scoped.sort(key=lambda r: float(r.get(sort_col) or 0), reverse=not ask_loss)
    loss_stores = [r for r in scoped if float(r.get('profit_before_income_tax') or 0) < 0]
    tot_ebitda = sum(float(r.get('ebitda') or 0) for r in scoped)
    tot_ebt = sum(float(r.get('profit_before_income_tax') or 0) for r in scoped)
    best = max(scoped, key=lambda r: float(r.get(sort_col) or 0))
    worst = min(scoped, key=lambda r: float(r.get(sort_col) or 0))
    if ask_loss:
        if loss_stores:
            loss_txt = f"Phát hiện {len(loss_stores)}/{len(scoped)} cửa hàng đang lỗ trước thuế ({period_label}), lỗ nặng nhất là {worst['store']} ({format_money(round(float(worst['profit_before_income_tax'])))})."
        else:
            loss_txt = (
                f"Không có cửa hàng nào bị lỗ ({period_label}): cả {len(scoped)}/10 chi nhánh đều có EBITDA và lợi nhuận trước thuế dương! "
                f"Chi nhánh có thặng dư mỏng nhất là {worst['store']} (EBITDA {format_money(round(float(worst['ebitda'])))}, "
                f"LN trước thuế {format_money(round(float(worst['profit_before_income_tax'])))}, biên ròng {_fmt_dec_vi(worst.get('net_margin_pct') or 0, 2)}%)."
            )
        answer = f"{loss_txt} Tổng EBITDA toàn phạm vi đạt {format_money(round(tot_ebitda))} (tổng LN trước thuế {format_money(round(tot_ebt))})."
    else:
        answer = (
            f"Báo cáo hiệu quả chi nhánh ({period_label}, tính đến {_format_as_of_vi((data or {}).get('as_of'))}): "
            f"tổng EBITDA cửa hàng đạt {format_money(round(tot_ebitda))} và lợi nhuận trước thuế (EBT) đạt {format_money(round(tot_ebt))} "
            f"({len(loss_stores)} cửa hàng lỗ). Dẫn đầu là {best['store']} với EBITDA {format_money(round(float(best['ebitda'])))} "
            f"(biên EBITDA {_fmt_dec_vi(best.get('ebitda_margin_pct') or 0, 2)}%, EBT {format_money(round(float(best['profit_before_income_tax'])))})."
        )
    display_cols = ('store', 'net_sales', 'gross_profit', 'opex', 'shrink_loss', 'ebitda', 'ebitda_margin_pct', 'depreciation', 'profit_before_income_tax', 'net_margin_pct')
    clean_rows = [{k: r.get(k) for k in display_cols if k in r} for r in scoped]
    chart_rows = [{'store': r['store'], 'ebitda': float(r.get('ebitda') or 0), 'profit_before_income_tax': float(r.get('profit_before_income_tax') or 0)} for r in clean_rows[:10]] if len(clean_rows) >= 2 else []
    return _result(
        answer,
        data,
        'Quản trị Hiệu quả Chi nhánh · Tách bạch Store EBITDA & EBT',
        'decision_support',
        clean_rows,
        chart_rows=chart_rows,
        tool_topic=f'EBITDA và lãi lỗ theo cửa hàng ({period_label})',
    )


def _answer_model_health(question, data):
    rows = (data or {}).get('model_health') or []
    summary = (data or {}).get('model_health_summary') or {}
    if not rows:
        return _result(
            'Snapshot hiện chưa có bảng giám sát SLA sức khỏe mô hình dự báo.',
            data,
            'Giám sát MLOps · Sức khỏe & Hiệu chuẩn Mô hình',
            'decision_support',
            [],
        )
    healthy = summary.get('healthy_pipelines', 0)
    total = summary.get('total_pipelines', len(rows))
    lock_st = summary.get('holdout_lock_status', '—')
    answer = (
        f"Giám sát MLOps tại checkpoint {_format_as_of_vi(data.get('as_of'))}: "
        f"{healthy}/{total} luồng dự báo vận hành đạt chuẩn SLA hiệu chuẩn ({summary.get('overall_sla')}); "
        f"trạng thái khóa kiểm chứng ngoài mẫu: {lock_st}."
    )
    chart_rows = [
        {
            'name': str(r.get('pipeline_target', '')).split(' (')[0],
            'wape_pct': float(r.get('wape_pct') or 0),
            'naive_wape_pct': float(r.get('naive_wape_pct') or 0),
        }
        for r in rows
    ] if len(rows) >= 2 else []
    return _result(
        answer,
        data,
        'Giám sát MLOps · Độ bao phủ Pinball 90% & Bias Drift',
        'decision_support',
        rows,
        chart_rows=chart_rows,
    )


def answer_special_question(question, data=None, knowledge_root=None):
    """Return a local tool answer, or None when the question belongs to SQL chat."""
    from .sql_chat import FORBIDDEN_SQL_RE, WRITE_VERBS_RE, detect_unsupported_construct
    q_norm = normalize(question or '')
    if WRITE_VERBS_RE.search(q_norm) or FORBIDDEN_SQL_RE.search(q_norm):
        return None
    if _is_capabilities_question(question):
        return _answer_capabilities_guide(data or {})
    if _is_data_catalog_question(question):
        return _answer_data_catalog_overview(data or {})
    if _is_document_question(question):
        return _answer_document(question, data, knowledge_root or KNOWLEDGE_ROOT)
    if detect_unsupported_construct(question) is not None:
        return None
    from .semantic_planner import parse_nested_entity_query
    from .advanced_analytics import parse_advanced_query
    try:
        if parse_nested_entity_query(question) is not None or parse_advanced_query(question) is not None:
            return None
    except ValueError:
        return None
    if _is_whatif_leadtime_question(question):
        return _answer_whatif_leadtime(question, data or {})
    if _is_customer_recency_question(question):
        return _answer_customer_recency(data or {})
    if _is_vip_clv_question(question):
        return _answer_vip_clv(question, data or {})
    if _is_receivables_question(question):
        return _answer_receivables(question, data or {})
    if _is_working_capital_question(question):
        return _answer_working_capital(question, data or {})
    if _is_model_health_question(question):
        return _answer_model_health(question, data or {})
    if _is_supplier_po_question(question):
        return _answer_supplier_po(question, data or {})
    if _is_store_ebitda_question(question):
        return _answer_store_ebitda(question, data or {})
    if _is_anomaly_question(question):
        return _answer_anomaly(question, data or {})
    if _is_shrinkage_radar_question(question):
        return _answer_shrinkage_radar(question, data or {})
    if _is_slow_movers_question(question):
        return _answer_slow_movers(question, data or {})
    if _is_lost_demand_question(question):
        return _answer_lost_demand(question, data or {})
    if _is_expiry_rescue_question(question):
        return _answer_expiry_rescue(question, data or {})
    if _is_expiry_lots_question(question):
        return _answer_expiry_lots(question, data or {})
    if _is_market_basket_question(question):
        return _answer_market_basket(question, data or {})
    if _is_forecast_question(question):
        return _answer_forecast(question, data or {})
    if _is_supplier_performance_question(question):
        return _answer_supplier_performance(question, data or {})
    near_future = _extract_near_future_forecast_dates(question, data or {})
    if near_future is not None:
        kind, rows = near_future
        return _answer_near_future_dates(question, data or {}, kind, rows)
    return None
