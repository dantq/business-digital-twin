"""Build a checkpoint-bound, read-only daily decision-support briefing."""
from datetime import date, datetime, timedelta, timezone
import math

from .assistant import _anomaly_rows

ICT_TZ = timezone(timedelta(hours=7))

SEVERITY_LABELS = {
    'critical': 'Khẩn cấp',
    'warning': 'Cần theo dõi',
    'ok': 'Ổn định',
    'info': 'Thông tin',
}

SEVERITY_RANK = {
    'critical': 0,
    'warning': 1,
    'info': 2,
    'ok': 3,
}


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
    formatted = abs_str.replace(',', '_').replace('.', ',').replace('_', '.')
    return f'{sign}{formatted}'


def _fmt_vnd_compact(amount):
    val = float(amount)
    abs_val = abs(val)
    if abs_val >= 100e9:
        return f'{_fmt_dec_vi(val / 1e9, 1)} tỷ VND'
    if abs_val >= 1e9:
        return f'{_fmt_dec_vi(val / 1e9, 2)} tỷ VND'
    if abs_val >= 1e6:
        return f'{_fmt_dec_vi(val / 1e6, 1)} triệu VND'
    return f'{_fmt_int_vi(round(val))} VND'


def _fmt_date_vi(value):
    if not value:
        return '—'
    try:
        parsed = date.fromisoformat(str(value)[:10])
        return parsed.strftime('%d/%m/%Y')
    except ValueError:
        return str(value)


def _fmt_short_span_vi(start_d, end_d):
    if start_d.year == end_d.year:
        return f'{start_d:%d/%m}–{end_d:%d/%m/%Y}'
    return f'{start_d:%d/%m/%Y}–{end_d:%d/%m/%Y}'


def _fmt_as_of_vi(as_of):
    if not as_of:
        return '—'
    try:
        dt = datetime.fromisoformat(str(as_of))
        if dt.tzinfo is not None:
            dt = dt.astimezone(ICT_TZ)
        return f'{dt:%d/%m/%Y %H:%M} ICT'
    except ValueError:
        return _fmt_date_vi(str(as_of)[:10])


def _item_base(item_id, title, summary, severity, kpi_value, kpi_sublabel,
               target_tab, target_tab_label, action_question=None, **extra):
    payload = {
        'id': item_id,
        'title': title,
        'summary': summary,
        'severity': severity,
        'severity_label': SEVERITY_LABELS.get(severity, 'Thông tin'),
        'kpi_value': kpi_value,
        'kpi_sublabel': kpi_sublabel,
        'target_tab': target_tab,
        'target_tab_label': target_tab_label,
        'action_question': action_question,
    }
    payload.update(extra)
    return payload


def _build_inventory_item(replenishment):
    total_sku_stores = len(replenishment)
    enriched = []
    stockout_no_incoming_count = 0
    stockout_with_incoming_count = 0
    low_effective_cover_count = 0

    for row in replenishment:
        available = float(row.get('available') or 0)
        exp_waste = float(row.get('expiring_waste_units') or 0)
        usable_avail = max(0.0, available - exp_waste)
        incoming = float(row.get('incoming') or 0)
        daily_units = float(row.get('daily_units') or 0)
        suggested_units = int(row.get('suggested_units') or 0)
        cover_days = row.get('cover_days')
        effective_cover_days = (
            round((usable_avail + incoming) / daily_units, 1)
            if daily_units > 0 else cover_days
        )
        if usable_avail <= 0 and incoming <= 0 and suggested_units > 0:
            stockout_no_incoming_count += 1
        elif usable_avail <= 0 and incoming > 0:
            stockout_with_incoming_count += 1
        if (
            effective_cover_days is not None
            and float(effective_cover_days) <= 7.0
            and suggested_units > 0
        ):
            low_effective_cover_count += 1
        if suggested_units > 0:
            enriched.append((row, usable_avail, incoming, daily_units, suggested_units, cover_days, effective_cover_days))

    enriched.sort(key=lambda item: (
        not (item[1] <= 0 and item[2] <= 0),
        item[6] is None,
        float(item[6]) if item[6] is not None else math.inf,
        item[5] is None,
        float(item[5]) if item[5] is not None else math.inf,
        -item[4],
    ))

    total_suggested_count = len(enriched)
    total_po_value = sum(float(item[0].get('estimated_po_cost') or 0) for item in enriched)
    has_nv_active = any(item[0].get('policy_mode') in ('PPO-FEFO (Học tăng cường)', 'Newsvendor + Trần FEFO') for item in enriched)
    po_note = f', ngân sách PO ước tính {_fmt_vnd_compact(total_po_value)}' if total_po_value > 0 else ''
    policy_desc = (
        'theo tác nhân Học tăng cường PPO-FEFO có trần hạn dùng (tối đa 65% vòng đời, đã trừ tồn cận hạn)'
        if has_nv_active else
        'theo mô hình PPO-FEFO giới hạn hạn dùng, mặc định an toàn 21 ngày'
    )
    if stockout_no_incoming_count > 0:
        inv_severity = 'critical'
        inv_kpi = f'{_fmt_int_vi(stockout_no_incoming_count)} SKU–kho'
        inv_sublabel = 'Hết tồn & chưa có hàng về'
    elif low_effective_cover_count > 0 or stockout_with_incoming_count > 0:
        inv_severity = 'warning'
        if low_effective_cover_count > 0:
            inv_kpi = f'{_fmt_int_vi(low_effective_cover_count)} / {_fmt_int_vi(total_sku_stores)}'
            inv_sublabel = 'Độ phủ hiệu dụng ≤ 7 ngày' + (f' · PO {_fmt_vnd_compact(total_po_value)}' if total_po_value > 0 else '')
        else:
            inv_kpi = f'{_fmt_int_vi(stockout_with_incoming_count)} SKU–kho'
            inv_sublabel = 'Hết tồn quầy (đã có hàng đang về)'
    elif total_suggested_count > 0:
        inv_severity = 'ok'
        inv_kpi = f'{_fmt_int_vi(total_suggested_count)} / {_fmt_int_vi(total_sku_stores)}'
        inv_sublabel = 'Gợi ý bổ sung định kỳ' + (f' · PO {_fmt_vnd_compact(total_po_value)}' if total_po_value > 0 else ' (ổn định)')
    else:
        inv_severity = 'ok'
        inv_kpi = '0 SKU–kho'
        inv_sublabel = 'Chưa phát sinh nhu cầu bổ sung'

    if total_suggested_count > 0:
        inventory_summary = (
            f'{_fmt_int_vi(stockout_no_incoming_count)} SKU–kho hết tồn và chưa có hàng về; '
            f'{_fmt_int_vi(stockout_with_incoming_count)} hết tại quầy (đã có hàng về); '
            f'{_fmt_int_vi(low_effective_cover_count)} có độ phủ hiệu dụng ≤ 7 ngày '
            f'(trong tổng {_fmt_int_vi(total_suggested_count)}/{_fmt_int_vi(total_sku_stores)} '
            f'cặp có gợi ý bổ sung {policy_desc}{po_note}). '
            'Đây là danh sách để rà soát, không phải lệnh mua.'
        )
    else:
        inventory_summary = (
            'Không có lượng bổ sung dương theo chính sách PPO-FEFO giới hạn hạn dùng '
            '(mặc định an toàn 21 ngày) trong snapshot này; vẫn cần đối chiếu nhu cầu và lead time.'
        )

    inventory_details = [
        {
            'store': row.get('store'),
            'product': row.get('product'),
            'cover_days': cover_days,
            'effective_cover_days': effective_cover_days,
            'daily_units': round(daily_units, 2) if daily_units > 0 else row.get('daily_units'),
            'available': row.get('available'),
            'incoming': row.get('incoming'),
            'suggested_units': suggested_units,
        }
        for row, _avail, _inc, daily_units, suggested_units, cover_days, effective_cover_days in enriched[:3]
    ]

    return _item_base(
        'inventory',
        'Tồn kho cần rà soát',
        inventory_summary,
        inv_severity,
        inv_kpi,
        inv_sublabel,
        'inventory',
        'Quản trị tồn kho',
        'Đề xuất nhập hàng tồn kho',
        details=inventory_details,
        stockout_no_incoming_count=stockout_no_incoming_count,
        stockout_with_incoming_count=stockout_with_incoming_count,
        low_effective_cover_count=low_effective_cover_count,
        total_suggested_count=total_suggested_count,
        total_sku_stores=total_sku_stores,
    )


def _build_sales_item(daily_rows, last_complete_day):
    daily_sales = {}
    daily_cogs = {}
    has_cogs = False
    for row in daily_rows:
        day = date.fromisoformat(str(row['day'])[:10])
        if day <= last_complete_day:
            daily_sales[day] = daily_sales.get(day, 0.0) + float(row.get('net_sales') or 0)
            if row.get('cogs') is not None:
                has_cogs = True
                daily_cogs[day] = daily_cogs.get(day, 0.0) + float(row.get('cogs') or 0)

    current_days = [last_complete_day - timedelta(days=offset) for offset in range(6, -1, -1)]
    previous_days = [last_complete_day - timedelta(days=offset) for offset in range(13, 6, -1)]
    window_current = _fmt_short_span_vi(current_days[0], current_days[-1])
    window_previous = _fmt_short_span_vi(previous_days[0], previous_days[-1])

    first_day = min(daily_sales) if daily_sales else None
    enough_history = first_day is not None and first_day <= previous_days[0]
    current_total = sum(daily_sales.get(day, 0.0) for day in current_days)
    previous_total = sum(daily_sales.get(day, 0.0) for day in previous_days)
    current_cogs = sum(daily_cogs.get(day, 0.0) for day in current_days) if has_cogs else 0.0
    previous_cogs = sum(daily_cogs.get(day, 0.0) for day in previous_days) if has_cogs else 0.0

    gross_profit_7d = (current_total - current_cogs) if (has_cogs and current_cogs > 0) else None
    gross_margin_7d_pct = (
        round(gross_profit_7d / current_total * 100, 1)
        if (gross_profit_7d is not None and current_total > 0) else None
    )
    prev_gross_margin_pct = (
        round((previous_total - previous_cogs) / previous_total * 100, 1)
        if (has_cogs and previous_cogs > 0 and previous_total > 0) else None
    )

    margin_note = ''
    if gross_margin_7d_pct is not None:
        margin_note = f' Biên lãi gộp đạt {_fmt_dec_vi(gross_margin_7d_pct, 1)}%'
        if prev_gross_margin_pct is not None:
            margin_note += f' (kỳ trước {_fmt_dec_vi(prev_gross_margin_pct, 1)}%).'
        else:
            margin_note += '.'

    if not enough_history:
        change_pct = None
        sales_severity = 'info'
        sales_kpi = 'Chưa đủ dữ liệu'
        sales_sublabel = f'Cần tối thiểu 14 ngày hoàn chỉnh đến {_fmt_date_vi(last_complete_day)}'
        sales_summary = 'Chưa đủ 14 ngày dữ liệu hoàn chỉnh để so sánh xu hướng doanh thu.'
    elif previous_total > 0:
        change_pct = (current_total / previous_total - 1) * 100
        if change_pct <= -15.0:
            sales_severity = 'critical'
        elif change_pct <= -5.0 or change_pct >= 15.0:
            sales_severity = 'warning'
        else:
            sales_severity = 'ok'
        sales_kpi = _fmt_vnd_compact(current_total)
        sales_sublabel = f'{_fmt_dec_vi(change_pct, 1, signed=True)}% so với {window_previous}'
        if gross_margin_7d_pct is not None:
            sales_sublabel += f' · Biên gộp {_fmt_dec_vi(gross_margin_7d_pct, 1)}%'
        sales_summary = (
            f'Doanh thu thuần 7 ngày hoàn chỉnh ({window_current}) đạt {_fmt_vnd_compact(current_total)}, '
            f'{_fmt_dec_vi(change_pct, 1, signed=True)}% so với kỳ trước ({window_previous}).'
            f'{margin_note} Đây là so sánh mô tả, không xác định nguyên nhân biến động.'
        )
    else:
        change_pct = None
        sales_severity = 'info'
        sales_kpi = _fmt_vnd_compact(current_total)
        sales_sublabel = f'{window_current} · kỳ trước không phát sinh'
        sales_summary = (
            f'Doanh thu thuần 7 ngày gần nhất ({window_current}) là {_fmt_vnd_compact(current_total)}; '
            f'kỳ đối chiếu ({window_previous}) không có doanh thu nên không tính phần trăm thay đổi.'
            f'{margin_note}'
        )

    return _item_base(
        'sales',
        'Diễn biến doanh thu & lãi gộp',
        sales_summary,
        sales_severity,
        sales_kpi,
        sales_sublabel,
        'sales',
        'Phân tích bán hàng',
        'Doanh thu 7 ngày gần nhất theo cửa hàng',
        current_7d=current_total,
        previous_7d=previous_total,
        change_pct=change_pct,
        gross_profit_7d=gross_profit_7d,
        gross_margin_7d_pct=gross_margin_7d_pct,
        prev_gross_margin_pct=prev_gross_margin_pct,
        window_current=window_current,
        window_previous=window_previous,
    ), window_current


def _build_customers_item(data):
    groups = data.get('customer_groups') or []
    lapsed = next((row for row in groups if row.get('group') == 'Lâu chưa quay lại'), None)
    if lapsed is None:
        lapsed_count = sum(
            1 for row in data.get('customers') or []
            if int(row.get('id') or 0) > 0 and int(row.get('recency_days') or 0) >= 60
        )
        lapsed_spend = sum(
            float(row.get('net_spend') or 0) for row in data.get('customers') or []
            if int(row.get('id') or 0) > 0 and int(row.get('recency_days') or 0) >= 60
        )
    else:
        lapsed_count = int(lapsed.get('customers') or 0)
        lapsed_spend = float(lapsed.get('net_spend') or 0)

    total_identified = sum(int(row.get('customers') or 0) for row in groups)
    if total_identified <= 0:
        total_identified = sum(
            1 for row in data.get('customers') or []
            if int(row.get('id') or 0) > 0
        )
    lapsed_share_pct = round(lapsed_count / total_identified * 100, 1) if total_identified > 0 else None

    if lapsed_share_pct is not None:
        if lapsed_share_pct >= 60.0:
            cust_severity = 'critical'
        elif lapsed_share_pct >= 40.0:
            cust_severity = 'warning'
        else:
            cust_severity = 'ok'
        share_text = f' (chiếm {_fmt_dec_vi(lapsed_share_pct, 1)}% tổng {_fmt_int_vi(total_identified)} khách định danh)'
        cust_sublabel = f'Chiếm {_fmt_dec_vi(lapsed_share_pct, 1)}% · {_fmt_vnd_compact(lapsed_spend)}'
    else:
        cust_severity = 'warning' if lapsed_count > 0 else 'ok'
        share_text = ''
        cust_sublabel = f'Chi tiêu lịch sử {_fmt_vnd_compact(lapsed_spend)}'

    clv_sum = data.get('clv_summary') or {}
    vip_risk_cnt = int(clv_sum.get('vip_at_risk_count') or 0)
    hot_vip_cnt = int(clv_sum.get('hot_vip_at_risk_count') or 0)
    vip_risk_vnd = float(clv_sum.get('vip_revenue_at_risk') or 0)
    hot_vip_vnd = float(clv_sum.get('hot_vip_revenue_at_risk') or 0)
    if hot_vip_cnt > 0:
        vip_note = (
            f' Mô hình BG/NBD phát hiện {_fmt_int_vi(hot_vip_cnt)} khách VIP Nóng (ngưng mua 25–90 ngày, '
            f'rủi ro {_fmt_vnd_compact(hot_vip_vnd)}) cần gọi giữ chân ngay trên tổng {_fmt_int_vi(vip_risk_cnt)} VIP suy giảm '
            f'({_fmt_vnd_compact(vip_risk_vnd)}).'
        )
        cust_sublabel = f'{_fmt_int_vi(hot_vip_cnt)} VIP Nóng ({_fmt_vnd_compact(hot_vip_vnd)}) · {cust_sublabel}'
    elif vip_risk_cnt > 0:
        vip_note = (
            f' Mô hình xác suất BG/NBD ghi nhận {_fmt_int_vi(vip_risk_cnt)} khách VIP có nguy cơ rời bỏ '
            f'(doanh thu rủi ro 90 ngày {_fmt_vnd_compact(vip_risk_vnd)}).'
        )
    else:
        vip_note = ''

    vip_details = [
        {
            'name': r.get('name'),
            'risk_tier': r.get('risk_tier'),
            'recency_days': r.get('recency_days'),
            'avg_cycle_days': r.get('avg_cycle_days'),
            'revenue_at_risk': r.get('revenue_at_risk'),
        }
        for r in (data.get('vip_at_risk') or [])[:3]
    ]

    customer_summary = (
        f'{_fmt_int_vi(lapsed_count)} khách hàng định danh{share_text} chưa mua ít nhất 60 ngày '
        f'tính đến checkpoint; tổng chi tiêu ròng lịch sử của nhóm là {_fmt_vnd_compact(lapsed_spend)}.'
        f'{vip_note} '
        'Mốc 60 ngày là quy tắc phân nhóm, không phải dự báo khách đã rời bỏ.'
    )

    return _item_base(
        'customers',
        'Khách hàng & Cảnh báo VIP Nóng' if hot_vip_cnt > 0 else 'Khách lâu chưa quay lại',
        customer_summary,
        cust_severity,
        f'{_fmt_int_vi(lapsed_count)} khách',
        cust_sublabel,
        'customers',
        'Khách hàng',
        'Khách VIP nào có nguy cơ rời bỏ theo BG/NBD?' if hot_vip_cnt > 0 else 'Có bao nhiêu khách lâu chưa quay lại?',
        details=vip_details,
        customers=lapsed_count,
        hot_vip_at_risk_count=hot_vip_cnt,
        total_identified_customers=total_identified,
        lapsed_share_pct=lapsed_share_pct,
        recency_threshold_days=60,
        net_spend=lapsed_spend,
    )


def _build_cash_item(cash_rows, liquidity_rows, working_capital=None):
    opening_cash = None
    if liquidity_rows:
        liq = liquidity_rows[0]
        opening_cash = float(liq.get('bank') or 0) + float(liq.get('till_cash') or 0)

    if cash_rows:
        lowest_cash = min(cash_rows, key=lambda row: float(row.get('stress_balance') or 0))
        stress_balance = float(lowest_cash.get('stress_balance') or 0)
        ending_vi = _fmt_date_vi(lowest_cash.get('ending'))
        warn_threshold = max(5e9, 0.5 * opening_cash) if opening_cash is not None else 5e9
        if stress_balance < 0:
            cash_severity = 'critical'
            cash_summary = (
                f'Kịch bản căng thẳng mô phỏng có số dư thấp nhất {_fmt_vnd_compact(stress_balance)} '
                f'vào tuần kết thúc {ending_vi}. Cần rà soát nghĩa vụ; '
                'đây không phải dự báo dòng tiền đã được kiểm định.'
            )
        elif stress_balance < warn_threshold:
            cash_severity = 'warning'
            cash_summary = (
                f'Kịch bản căng thẳng mô phỏng có số dư thấp nhất {_fmt_vnd_compact(stress_balance)} '
                f'vào tuần kết thúc {ending_vi}; cần theo dõi lịch chi; '
                'đây không phải dự báo dòng tiền đã được kiểm định.'
            )
        else:
            cash_severity = 'ok'
            cash_summary = (
                f'Kịch bản căng thẳng mô phỏng có số dư thấp nhất {_fmt_vnd_compact(stress_balance)} '
                f'vào tuần kết thúc {ending_vi} (vùng đệm thanh khoản an toàn); '
                'đây không phải dự báo dòng tiền đã được kiểm định.'
            )
        cash_kpi = _fmt_vnd_compact(stress_balance)
        ccc_val = (working_capital or {}).get('ccc_days')
        if ccc_val is not None:
            ccc_txt = _fmt_dec_vi(ccc_val, 1, signed=True)
            cash_sublabel = f'Đáy tuần {ending_vi} · CCC {ccc_txt} ngày'
            cash_summary += f' Chu kỳ chuyển đổi tiền mặt CCC hiện đạt {ccc_txt} ngày.'
        else:
            cash_sublabel = f'Đáy tuần {ending_vi}'
    else:
        lowest_cash = None
        stress_balance = None
        cash_severity = 'info'
        cash_kpi = 'Chưa có dữ liệu'
        cash_sublabel = 'Kịch bản 13 tuần chưa khả dụng'
        cash_summary = 'Snapshot chưa có kịch bản dòng tiền để hiển thị.'

    return _item_base(
        'cash',
        'Dòng tiền kịch bản căng thẳng',
        cash_summary,
        cash_severity,
        cash_kpi,
        cash_sublabel,
        'forecast',
        'Dự báo & kế hoạch',
        'Dự báo dòng tiền tuần tới',
        week=lowest_cash.get('week') if lowest_cash else None,
        ending=lowest_cash.get('ending') if lowest_cash else None,
        stress_balance=stress_balance,
        known_balance=lowest_cash.get('known_balance') if lowest_cash else None,
    )


def _build_expiry_risk_item(lots_rows, aging_rows, expiry_summary=None):
    if not lots_rows and not aging_rows:
        return None
    valid_lots = [row for row in lots_rows if row.get('days_to_expiry') is not None]
    if expiry_summary and expiry_summary.get('exp30_lots') is not None:
        expired_count = int(expiry_summary.get('expired_lots') or 0)
        exp7_count = int(expiry_summary.get('exp7_lots') or 0)
        exp30_count = int(expiry_summary.get('exp30_lots') or 0)
        expires_30d_units = int(expiry_summary.get('exp30_units') or 0)
        risk_7d_val = float(expiry_summary.get('at_risk_7d_value') or 0)
        risk_30d_val = float(expiry_summary.get('at_risk_30d_value') or 0)
        rescue_cnt = int(expiry_summary.get('rescue_action_count') or 0)
        full_pop = True
    else:
        expired_count = sum(1 for row in valid_lots if int(row['days_to_expiry']) < 0)
        exp7_count = sum(1 for row in valid_lots if 0 <= int(row['days_to_expiry']) <= 7)
        exp30_count = sum(1 for row in valid_lots if 0 <= int(row['days_to_expiry']) <= 30)
        if aging_rows:
            expires_30d_units = sum(int(row.get('expires_30d') or 0) for row in aging_rows)
            risk_7d_val = sum(float(row.get('at_risk_7d_value') or 0) for row in aging_rows)
            risk_30d_val = sum(float(row.get('at_risk_30d_value') or 0) for row in aging_rows)
            full_pop = any('exp7_lots' in r for r in aging_rows)
        else:
            expires_30d_units = sum(
                int(row.get('quantity') or 0) for row in valid_lots if int(row['days_to_expiry']) <= 30
            )
            risk_7d_val = sum(float(row.get('lot_value') or 0) for row in valid_lots if int(row['days_to_expiry']) <= 7)
            risk_30d_val = sum(float(row.get('lot_value') or 0) for row in valid_lots if int(row['days_to_expiry']) <= 30)
            full_pop = False
        rescue_cnt = 0

    if expired_count > 0 or exp7_count > 0:
        severity = 'critical'
        kpi_value = _fmt_vnd_compact(risk_7d_val) if risk_7d_val > 0 else f'{_fmt_int_vi(expired_count + exp7_count)} lô'
        kpi_sublabel = (
            f'{_fmt_int_vi(expired_count + exp7_count)} lô hết hạn hoặc còn ≤ 7 ngày'
            if risk_7d_val > 0 else 'Hết hạn hoặc còn ≤ 7 ngày'
        )
    elif exp30_count > 0 or expires_30d_units > 0:
        severity = 'warning'
        kpi_value = _fmt_vnd_compact(risk_30d_val) if risk_30d_val > 0 else f'{_fmt_int_vi(exp30_count)} lô'
        kpi_sublabel = f'{_fmt_int_vi(expires_30d_units)} đơn vị hạn ≤ 30 ngày'
    else:
        severity = 'ok'
        kpi_value = '0 lô cận hạn'
        kpi_sublabel = 'Không có lô hết hạn ≤ 30 ngày'

    sorted_lots = sorted(
        valid_lots,
        key=lambda row: (int(row['days_to_expiry']), -float(row.get('lot_value') or row.get('quantity') or 0)),
    )
    details = [
        {
            'store': row.get('store'),
            'product': row.get('product'),
            'quantity': int(row.get('quantity') or 0),
            'lot_value': float(row.get('lot_value') or 0),
            'days_to_expiry': int(row['days_to_expiry']),
            'expires_on': row.get('expires_on'),
            'expires_on_display': _fmt_date_vi(row.get('expires_on')),
        }
        for row in sorted_lots[:3]
    ]

    val_note = (
        f' (giá vốn rủi ro ≤ 7 ngày: {_fmt_vnd_compact(risk_7d_val)}, ≤ 30 ngày: {_fmt_vnd_compact(risk_30d_val)})'
        if risk_30d_val > 0 else ''
    )
    rescue_note = (
        f'; hệ thống đã lập {_fmt_int_vi(rescue_cnt)} phương án luân chuyển nội bộ / xả hàng giữ vốn'
        if rescue_cnt > 0 else ''
    )
    scope_txt = 'toàn chuỗi' if full_pop else 'trong tối đa 500 lô ưu tiên'
    summary = (
        f'Có {_fmt_int_vi(exp7_count)} lô sắp hết hạn trong 7 ngày'
        + (f' (và {_fmt_int_vi(expired_count)} lô đã quá hạn)' if expired_count > 0 else '')
        + f', {_fmt_int_vi(exp30_count)} lô hết hạn trong 30 ngày ({scope_txt}){val_note}; '
        f'tổng {_fmt_int_vi(expires_30d_units)} đơn vị cận hạn ≤ 30 ngày{rescue_note} '
        'cần ưu tiên xuất bán, luân chuyển hoặc khuyến mãi giải phóng tồn.'
    )

    return _item_base(
        'expiry',
        'Hàng cận hạn sử dụng',
        summary,
        severity,
        kpi_value,
        kpi_sublabel,
        'inventory',
        'Quản trị tồn kho',
        'Lô hàng nào sắp hết hạn trong 30 ngày?',
        details=details,
        expired_count=expired_count,
        exp7_count=exp7_count,
        exp30_count=exp30_count,
        expires_30d_units=expires_30d_units,
        at_risk_7d_value=risk_7d_val,
        at_risk_30d_value=risk_30d_val,
    )


def _build_suppliers_risk_item(supplier_rows):
    if not supplier_rows:
        return None
    total_overdue = sum(float(row.get('overdue') or 0) for row in supplier_rows)
    overdue_supplier_count = sum(1 for row in supplier_rows if float(row.get('overdue') or 0) > 0)
    overdue_open_lines = sum(int(row.get('overdue_open_lines') or 0) for row in supplier_rows)
    completed_lines = sum(int(row.get('completed_lines') or 0) for row in supplier_rows)
    late_completed_lines = sum(int(row.get('late_completed_lines') or 0) for row in supplier_rows)
    late_rate_pct = round(late_completed_lines / completed_lines * 100, 1) if completed_lines > 0 else 0.0

    if total_overdue > 0:
        severity = 'critical'
        kpi_value = _fmt_vnd_compact(total_overdue)
        kpi_sublabel = f'{_fmt_int_vi(overdue_supplier_count)} NCC có công nợ quá hạn'
    elif overdue_open_lines > 0 or late_rate_pct >= 25.0:
        severity = 'warning'
        kpi_value = f'{_fmt_dec_vi(late_rate_pct, 1)}%'
        kpi_sublabel = f'{_fmt_int_vi(overdue_open_lines)} dòng đơn mở trễ hạn'
    else:
        severity = 'ok'
        kpi_value = f'{_fmt_dec_vi(late_rate_pct, 1)}%'
        kpi_sublabel = 'Công nợ quá hạn: 0 VND'

    def _sup_sort_key(row):
        comp = int(row.get('completed_lines') or 0)
        late = int(row.get('late_completed_lines') or 0)
        rate = (late / comp * 100) if comp > 0 else 0.0
        overdue = float(row.get('overdue') or 0)
        open_late = int(row.get('overdue_open_lines') or 0)
        return (overdue > 0, overdue, open_late, rate)

    top_suppliers = sorted(supplier_rows, key=_sup_sort_key, reverse=True)[:3]
    details = []
    for row in top_suppliers:
        comp = int(row.get('completed_lines') or 0)
        late = int(row.get('late_completed_lines') or 0)
        details.append({
            'name': row.get('name'),
            'overdue': float(row.get('overdue') or 0),
            'overdue_open_lines': int(row.get('overdue_open_lines') or 0),
            'late_rate_pct': round(late / comp * 100, 1) if comp > 0 else 0.0,
            'outstanding': float(row.get('outstanding') or 0),
        })

    summary = (
        f'Công nợ quá hạn toàn chuỗi là {_fmt_vnd_compact(total_overdue)}'
        f' ({_fmt_int_vi(overdue_supplier_count)} nhà cung cấp); '
        f'tỷ lệ giao trễ tích lũy {_fmt_dec_vi(late_rate_pct, 1)}% và đang có '
        f'{_fmt_int_vi(overdue_open_lines)} dòng đơn mở quá hạn giao.'
    )

    return _item_base(
        'suppliers',
        'Nhà cung cấp & giao hàng',
        summary,
        severity,
        kpi_value,
        kpi_sublabel,
        'suppliers',
        'Nhà cung cấp',
        'Công nợ và tỷ lệ giao hàng trễ theo nhà cung cấp',
        details=details,
        total_overdue=total_overdue,
        overdue_supplier_count=overdue_supplier_count,
        overdue_open_lines=overdue_open_lines,
        late_rate_pct=late_rate_pct,
    )


def _build_anomalies_risk_item(data):
    if not (data.get('daily') or []):
        return None
    _metric, _label, rows, comparable_days = _anomaly_rows(
        'Bất thường doanh thu 14 ngày gần đây',
        data,
        14,
    )
    if comparable_days <= 0:
        return None

    ranked = sorted(
        rows,
        key=lambda row: abs(float(row.get('change_pct') or 0)),
        reverse=True,
    )
    has_severe_drop = any(
        row.get('change_pct') is not None and float(row['change_pct']) <= -25.0
        for row in rows
    )
    has_drop = any(
        row.get('change_pct') is not None and float(row['change_pct']) < 0
        for row in rows
    )

    if has_severe_drop:
        severity = 'critical'
    elif has_drop:
        severity = 'warning'
    elif rows:
        severity = 'info'
    else:
        severity = 'ok'

    if rows:
        kpi_value = f'{_fmt_int_vi(len(rows))} ngày'
        kpi_sublabel = f'Trong {comparable_days} ngày kiểm định BH-FDR'
        top_day = ranked[0]
        chg_text = (
            f'{_fmt_dec_vi(top_day["change_pct"], 1, signed=True)}%'
            if top_day.get('change_pct') is not None else 'biến động mạnh'
        )
        summary = (
            f'Phát hiện {_fmt_int_vi(len(rows))} ngày vượt ngưỡng BH-FDR trong 14 ngày gần nhất '
            f'(nổi bật nhất ngày {_fmt_date_vi(top_day["day"])}: {chg_text} so với trung vị cùng thứ). '
            'Đây là tín hiệu thống kê cần kiểm tra, không xác định nguyên nhân.'
        )
    else:
        kpi_value = '0 ngày'
        kpi_sublabel = f'Đã quét {comparable_days} ngày (BH-FDR)'
        summary = (
            f'Không phát hiện ngày doanh thu bất thường (BH-FDR, ngưỡng 3×MAD) trong '
            f'{comparable_days} ngày hoàn chỉnh gần nhất so với baseline cùng thứ 8 tuần.'
        )

    details = [
        {
            'day': row.get('day'),
            'day_display': _fmt_date_vi(row.get('day')),
            'actual': float(row.get('actual') or 0),
            'baseline': float(row.get('baseline') or 0),
            'change_pct': row.get('change_pct'),
            'fdr_adjusted_p': row.get('fdr_adjusted_p'),
            'calendar_context': row.get('calendar_context'),
        }
        for row in ranked[:3]
    ]

    return _item_base(
        'anomalies',
        'Bất thường thống kê 14 ngày',
        summary,
        severity,
        kpi_value,
        kpi_sublabel,
        'sales',
        'Phân tích bán hàng',
        'Có bất thường doanh thu 14 ngày gần đây không?',
        details=details,
        anomaly_count=len(rows),
        comparable_days=comparable_days,
    )


def _build_store_sales_item(data, store_name):
    pnl_row = next((r for r in (data.get('store_pnl') or []) if r.get('store') == store_name), None)
    st_row = next((r for r in (data.get('stores') or []) if r.get('name') == store_name), None)
    net_sales = float((pnl_row or st_row or {}).get('net_sales') or 0)
    gross_profit = float((pnl_row or st_row or {}).get('gross_profit') or 0)
    ebitda = float(pnl_row.get('ebitda') or 0) if pnl_row else gross_profit
    ebitda_pct = float(pnl_row.get('ebitda_margin_pct') or 0) if pnl_row else (gross_profit / net_sales * 100.0 if net_sales > 0 else 0.0)
    gm_pct = (gross_profit / net_sales * 100.0) if net_sales > 0 else 0.0
    sev = 'critical' if ebitda < 0 else ('warning' if gm_pct < 18.0 else 'ok')
    summary = (
        f"Riêng {store_name}: doanh thu thuần đạt {_fmt_vnd_compact(net_sales)}, "
        f"lãi gộp {_fmt_vnd_compact(gross_profit)} (biên {gm_pct:.1f}%), "
        f"Store EBITDA {_fmt_vnd_compact(ebitda)} ({ebitda_pct:.1f}%)."
    )
    return _item_base(
        'sales',
        f'Hiệu quả kinh doanh · {store_name}',
        summary,
        sev,
        _fmt_vnd_compact(net_sales),
        f'EBITDA {_fmt_vnd_compact(ebitda)} · Biên gộp {gm_pct:.1f}%',
        'sales',
        'Mở Doanh thu & P&L',
        action_question=f'Thống kê doanh thu thuần và lợi nhuận gộp của {store_name} trong tháng 11/2026.',
        scope='store',
    )


def _build_store_shrinkage_item(data, store_name):
    row = next((r for r in (data.get('shrinkage') or []) if r.get('store') == store_name), None)
    if not row:
        return None
    total_shrink = float(row.get('total_shrink_loss') or 0)
    exp_loss = float(row.get('expiry_loss') or 0)
    ret_net = float(row.get('return_net') or 0)
    shrink_pct = float(row.get('shrink_rate_pct') or 0)
    ret_pct = float(row.get('return_rate_pct') or 0)
    sev = 'critical' if shrink_pct >= 2.0 else ('warning' if (shrink_pct >= 0.8 or ret_pct >= 1.5) else 'ok')
    summary = (
        f"Hao hụt riêng {store_name}: {_fmt_vnd_compact(total_shrink)} ({shrink_pct:.2f}% doanh thu, "
        f"trong đó hủy cận hạn {_fmt_vnd_compact(exp_loss)}); hàng khách trả lại {_fmt_vnd_compact(ret_net)} ({ret_pct:.2f}%)."
    )
    return _item_base(
        'shrinkage',
        f'Hao hụt & Trả hàng · {store_name}',
        summary,
        sev,
        f'{shrink_pct:.2f}%',
        f'Hao hụt {_fmt_vnd_compact(total_shrink)} · Trả hàng {_fmt_vnd_compact(ret_net)}',
        'inventory',
        'Mở Tồn kho & Hao hụt',
        action_question=f'Top 5 sản phẩm bị khách trả lại nhiều nhất tại {store_name} trong tháng 11/2026.',
        scope='store',
    )


def _build_inter_branch_rescue_item(data, store_name):
    rescue = data.get('expiry_rescue') or []
    outbound = [r for r in rescue if r.get('store') == store_name and float(r.get('transfer_units') or 0) > 0]
    inbound = [r for r in rescue if r.get('target_store') == store_name and float(r.get('transfer_units') or 0) > 0]
    if not outbound and not inbound:
        return None
    out_units = int(sum(float(r.get('transfer_units') or 0) for r in outbound))
    in_units = int(sum(float(r.get('transfer_units') or 0) for r in inbound))
    partners = sorted({
        *(str(r.get('target_store')) for r in outbound if r.get('target_store')),
        *(str(r.get('store')) for r in inbound if r.get('store')),
    })
    parts = []
    if outbound:
        parts.append(f"cần điều chuyển đi {out_units:,} đv ({len(outbound)} lô cận hạn)".replace(',', '.'))
    if inbound:
        parts.append(f"có thể nhận hỗ trợ {in_units:,} đv ({len(inbound)} lô)".replace(',', '.'))
    partner_txt = f" Liên quan chi nhánh khác: {', '.join(partners[:3])}." if partners else ''
    return _item_base(
        'inter_branch_rescue',
        '[Ngoại lệ liên chi nhánh] Điều chuyển cứu hàng cận hạn',
        f"Luân chuyển giữa {store_name} và chi nhánh khác: {'; '.join(parts)}.{partner_txt}",
        'warning' if outbound else 'info',
        f'{len(outbound) + len(inbound)} lô',
        f'Chuyển đi {out_units} · Nhận về {in_units}',
        'inventory',
        'Mở Kế hoạch Cứu cận hạn',
        action_question='Kế hoạch luân chuyển và xả hàng cận hạn',
        scope='cross_store_exception',
        details=[
            {
                'direction': 'Chuyển đi' if r.get('store') == store_name else 'Nhận về',
                'product': r.get('product'),
                'from_store': r.get('store'),
                'to_store': r.get('target_store'),
                'transfer_units': int(float(r.get('transfer_units') or 0)),
                'days_to_expiry': r.get('days_to_expiry'),
                'expected_recovery': float(r.get('expected_recovery') or 0),
            }
            for r in (outbound + inbound)[:4]
        ],
    )


def _build_store_cash_item(data, store_name, rep_store):
    pnl_row = next((r for r in (data.get('store_pnl') or []) if r.get('store') == store_name), None)
    net_sales = float((pnl_row or {}).get('net_sales') or 0)
    ebitda = float((pnl_row or {}).get('ebitda') or 0)
    opex = float((pnl_row or {}).get('opex') or 0) + float((pnl_row or {}).get('payment_fees') or 0)
    shrink_loss = float((pnl_row or {}).get('shrink_loss') or 0)
    po_cost = sum(float(r.get('estimated_po_cost') or 0) for r in rep_store if float(r.get('suggested_units') or 0) > 0)
    urg_po_cost = sum(
        float(r.get('estimated_po_cost') or 0)
        for r in rep_store
        if float(r.get('suggested_units') or 0) > 0
        and (str(r.get('po_priority') or '').startswith('1.') or str(r.get('po_priority') or '').startswith('2.'))
    )
    sev = 'critical' if ebitda < 0 else ('warning' if po_cost > max(1.0, ebitda * 0.25) else 'ok')
    summary = (
        f"Dòng tiền vận hành riêng {store_name}: Store EBITDA đạt {_fmt_vnd_compact(ebitda)} "
        f"(doanh thu {_fmt_vnd_compact(net_sales)}, chi vận hành & phí {_fmt_vnd_compact(opex)}); "
        f"dự chi nhập hàng (PO) tuần này riêng kho {store_name} ước tính {_fmt_vnd_compact(po_cost)} "
        f"(trong đó PO khẩn cấp ≤ 7 ngày: {_fmt_vnd_compact(urg_po_cost)}). "
        "(Quỹ tiền gửi ngân hàng chung được quản lý tập trung ở cấp toàn chuỗi)."
    )
    return _item_base(
        'cash',
        f'Dòng tiền vận hành · {store_name}',
        summary,
        sev,
        _fmt_vnd_compact(ebitda),
        f'Dự chi PO tuần này: {_fmt_vnd_compact(po_cost)}',
        'cash',
        'Mở Dòng tiền chi nhánh',
        action_question=f'Tổng chi phí hoạt động của {store_name} trong tháng 11/2026 là bao nhiêu?',
        scope='store',
        details=[
            {'label': 'Doanh thu thuần chi nhánh', 'value': _fmt_vnd_compact(net_sales)},
            {'label': 'Chi vận hành & phí thanh toán', 'value': _fmt_vnd_compact(opex)},
            {'label': 'Hao hụt kho chi nhánh', 'value': _fmt_vnd_compact(shrink_loss)},
            {'label': 'Store EBITDA (dòng tiền vận hành)', 'value': _fmt_vnd_compact(ebitda)},
            {'label': 'Dự chi nhập hàng PO tuần này (riêng kho)', 'value': _fmt_vnd_compact(po_cost)},
        ],
    )


def _build_store_suppliers_item(data, store_name, rep_store):
    sup_meta = {str(s.get('name')): s for s in (data.get('suppliers') or []) if s.get('name')}
    by_sup = {}
    for r in rep_store:
        sname = str(r.get('supplier_name') or '').strip()
        if not sname:
            continue
        cur = by_sup.setdefault(sname, {'skus': 0, 'po_skus': 0, 'po_cost': 0.0, 'late_pct': float(r.get('supplier_late_pct') or 0)})
        cur['skus'] += 1
        if float(r.get('suggested_units') or 0) > 0:
            cur['po_skus'] += 1
            cur['po_cost'] += float(r.get('estimated_po_cost') or 0)
    if not by_sup:
        return None

    ranked = []
    for sname, st in by_sup.items():
        m = sup_meta.get(sname) or {}
        comp = float(m.get('completed_lines') or 0)
        late = float(m.get('late_completed_lines') or 0)
        late_pct = (late / comp * 100.0) if comp > 0 else st['late_pct']
        overdue_open = int(m.get('overdue_open_lines') or 0)
        ranked.append((late_pct, st['po_cost'], sname, st['po_skus'], st['skus'], overdue_open))
    ranked.sort(key=lambda x: (-x[0], -x[1]))

    top_late_pct, top_po, top_name, top_po_skus, _, top_overdue = ranked[0]
    total_po_cost = sum(x[1] for x in ranked)
    high_risk_cnt = sum(1 for x in ranked if x[0] >= 25.0)
    sev = 'critical' if top_late_pct >= 35.0 else ('warning' if top_late_pct >= 20.0 else 'ok')
    summary = (
        f"Có {len(ranked)} nhà cung cấp giao hàng trực tiếp cho kho {store_name} "
        f"(tổng dự chi PO {_fmt_vnd_compact(total_po_cost)}). "
        f"Rủi ro trễ giao cao nhất tại {store_name}: {top_name} (trễ {top_late_pct:.1f}%, "
        f"đang cần đặt {top_po_skus} mã hàng · {_fmt_vnd_compact(top_po)}, {top_overdue} dòng PO mở quá hạn toàn NCC)."
    )
    return _item_base(
        'suppliers',
        f'Nhà cung cấp giao hàng · {store_name}',
        summary,
        sev,
        f'{high_risk_cnt}/{len(ranked)} NCC trễ',
        f'Cao nhất: {top_name[:26]} ({top_late_pct:.1f}%)',
        'suppliers',
        'Mở Nhà cung cấp chi nhánh',
        action_question=f'Thống kê tổng giá trị đơn đặt mua hàng theo từng nhà cung cấp tại {store_name} trong tháng 10/2026.',
        scope='store',
        details=[
            {
                'name': sname,
                'store': store_name,
                'po_skus': po_skus,
                'po_cost': po_cost,
                'overdue_open_lines': ovd_open,
                'late_rate_pct': round(late_pct, 1),
            }
            for late_pct, po_cost, sname, po_skus, _skus, ovd_open in ranked[:4]
        ],
    )


def _build_store_anomaly_item(data, store_name, rep_store, lots_store):
    all_shrink = data.get('shrinkage') or []
    all_pnl = data.get('store_pnl') or []
    st_sh = next((r for r in all_shrink if r.get('store') == store_name), None)
    st_pnl = next((r for r in all_pnl if r.get('store') == store_name), None)

    avg_sh = sum(float(r.get('shrink_rate_pct') or 0) for r in all_shrink) / max(1, len(all_shrink)) if all_shrink else 0.0
    avg_ret = sum(float(r.get('return_rate_pct') or 0) for r in all_shrink) / max(1, len(all_shrink)) if all_shrink else 0.0
    avg_ebitda = sum(float(r.get('ebitda_margin_pct') or 0) for r in all_pnl) / max(1, len(all_pnl)) if all_pnl else 0.0

    stockouts = [r for r in rep_store if float(r.get('available') or 0) <= 0 and float(r.get('incoming') or 0) <= 0 and float(r.get('suggested_units') or 0) > 0]
    exp7 = [l for l in lots_store if l.get('days_to_expiry') is not None and float(l.get('days_to_expiry')) <= 7 and float(l.get('quantity') or 0) > 0]

    signals = []
    signal_details = []
    if stockouts:
        top_so = ', '.join(str(r.get('product'))[:28] for r in stockouts[:2])
        txt = f'{len(stockouts)} mã hết tồn chưa có PO về ({top_so})'
        signals.append(txt)
        signal_details.append({'signal': 'Hết tồn chưa có PO về', 'detail': txt})
    if exp7:
        exp_qty = int(sum(float(l.get('quantity') or 0) for l in exp7))
        txt = f'{len(exp7)} lô cận hạn ≤ 7 ngày ({exp_qty} đv)'
        signals.append(txt)
        signal_details.append({'signal': 'Hàng cận hạn ≤ 7 ngày', 'detail': txt})
    if st_sh and float(st_sh.get('shrink_rate_pct') or 0) > avg_sh * 1.15:
        txt = f"tỷ lệ hao hụt {float(st_sh['shrink_rate_pct']):.2f}% cao hơn TB chuỗi ({avg_sh:.2f}%)"
        signals.append(txt)
        signal_details.append({'signal': 'Hao hụt vượt chuẩn', 'detail': txt})
    if st_sh and float(st_sh.get('return_rate_pct') or 0) > avg_ret * 1.15:
        txt = f"tỷ lệ trả hàng {float(st_sh['return_rate_pct']):.2f}% cao hơn TB chuỗi ({avg_ret:.2f}%)"
        signals.append(txt)
        signal_details.append({'signal': 'Trả hàng vượt chuẩn', 'detail': txt})
    if st_pnl and float(st_pnl.get('ebitda_margin_pct') or 0) < avg_ebitda - 0.5:
        txt = f"biên EBITDA {float(st_pnl['ebitda_margin_pct']):.2f}% thấp hơn TB chuỗi ({avg_ebitda:.2f}%)"
        signals.append(txt)
        signal_details.append({'signal': 'Biên EBITDA thấp hơn TB chuỗi', 'detail': txt})

    sev = 'critical' if len(stockouts) >= 3 or len(signals) >= 3 else ('warning' if signals else 'ok')
    summary = (
        f"Điểm bất thường phát hiện riêng tại {store_name}: " + '; '.join(signals) + '.'
        if signals
        else f"Không phát hiện bất thường nổi bật riêng tại {store_name} (hết tồn, cận hạn, hao hụt & biên EBITDA đều nằm trong ngưỡng ổn định so với toàn chuỗi)."
    )
    return _item_base(
        'anomalies',
        f'Bất thường vận hành · {store_name}',
        summary,
        sev,
        f'{len(signals)} tín hiệu',
        f'Riêng {store_name}',
        'inventory',
        'Kiểm tra chi tiết chi nhánh',
        action_question=f'Top 5 sản phẩm bị mất doanh số nhiều nhất tại {store_name} trong tháng 11/2026.',
        scope='store',
        details=signal_details,
    )


def build_daily_briefing(data, store_name=None, role=None):
    as_of = data.get('as_of')
    if not isinstance(as_of, str) or len(as_of) < 10:
        raise ValueError('Snapshot is missing a valid checkpoint')
    checkpoint_day = date.fromisoformat(as_of[:10])
    last_complete_day = checkpoint_day - timedelta(days=1)
    forecast = data.get('forecast')
    if not isinstance(forecast, dict):
        raise ValueError('Snapshot is missing forecast data')

    scoped_store = str(store_name or '').strip()
    scoped_role = str(role or '').strip().lower()

    if scoped_store:
        rep_store = [r for r in (forecast.get('replenishment') or []) if r.get('store') == scoped_store]
        lots_store = [r for r in (data.get('lots') or []) if r.get('store') == scoped_store]
        inv_item = _build_inventory_item(rep_store)
        inv_item['title'] = f'Tồn kho & Nhập hàng · {scoped_store}'
        inv_item['action_question'] = f'Top 5 sản phẩm có tồn kho khả dụng thấp nhất tại {scoped_store} hiện tại.'
        inv_item['scope'] = 'store'

        sales_item = _build_store_sales_item(data, scoped_store)
        cash_item = _build_store_cash_item(data, scoped_store, rep_store)
        shrink_item = _build_store_shrinkage_item(data, scoped_store)
        window_label = f'Riêng {scoped_store}'

        items = [inv_item, sales_item, cash_item]
        if shrink_item is not None:
            items.append(shrink_item)

        exp_item = _build_expiry_risk_item(lots_store, [], None)
        if exp_item is not None:
            exp_item['title'] = f'Hàng cận hạn · {scoped_store}'
            exp_item['action_question'] = f'Liệt kê các lô hàng sắp hết hạn trong 7 ngày tới tại {scoped_store}.'
            exp_item['scope'] = 'store'
        sup_item = _build_store_suppliers_item(data, scoped_store, rep_store)
        anom_item = _build_store_anomaly_item(data, scoped_store, rep_store, lots_store)
        rescue_item = _build_inter_branch_rescue_item(data, scoped_store)

        risk_items = [x for x in (exp_item, sup_item, anom_item, rescue_item) if x is not None]
        scope_label = f'Chi nhánh: {scoped_store}' + (' (Cửa hàng trưởng)' if scoped_role == 'store_mgr' else '')
        data_note = (
            f'Toàn bộ cảnh báo tồn kho, dòng tiền vận hành, nhà cung cấp giao hàng và bất thường đều lọc riêng cho {scoped_store}. '
            'Chỉ các mục gắn [Ngoại lệ liên chi nhánh] mới có liên kết với chi nhánh khác.'
        )
    else:
        inv_item = _build_inventory_item(forecast.get('replenishment') or [])
        sales_item, window_label = _build_sales_item(data.get('daily') or [], last_complete_day)
        cust_item = _build_customers_item(data)
        cash_item = _build_cash_item(forecast.get('cash') or [], data.get('liquidity') or [], data.get('working_capital'))

        items = [inv_item, sales_item, cust_item, cash_item]
        sup_chain = _build_suppliers_risk_item(data.get('suppliers') or [])
        if sup_chain is not None:
            # Annotate which stores receive deliveries from each top supplier
            rep_all = forecast.get('replenishment') or []
            for drow in sup_chain.get('details') or []:
                sname = drow.get('name')
                if not sname:
                    continue
                t_stores = sorted({
                    str(r.get('store'))
                    for r in rep_all
                    if r.get('supplier_name') == sname and float(r.get('suggested_units') or 0) > 0
                })
                if t_stores:
                    drow['delivery_stores'] = ', '.join(
                        s.replace('Cửa hàng ', '') for s in t_stores[:4]
                    ) + (f' (+{len(t_stores) - 4} CH)' if len(t_stores) > 4 else '')
            top_sup_name = (sup_chain.get('details') or [{}])[0].get('name') if sup_chain.get('details') else None
            if top_sup_name:
                target_stores = sorted({str(r.get('store')) for r in rep_all if r.get('supplier_name') == top_sup_name and float(r.get('suggested_units') or 0) > 0})
                if target_stores:
                    short_st = ', '.join(s.replace('Cửa hàng ', '') for s in target_stores[:4]) + (f' (+{len(target_stores)-4} CH)' if len(target_stores) > 4 else '')
                    sup_chain['summary'] = str(sup_chain.get('summary') or '') + f' NCC ưu tiên ({top_sup_name}) đang có đơn cần giao tới: {short_st}.'
        anom_chain = _build_anomalies_risk_item(data)
        if anom_chain is not None and (data.get('shrinkage') or []):
            worst_sh = max(data['shrinkage'], key=lambda r: float(r.get('shrink_rate_pct') or 0))
            anom_chain['summary'] = (
                str(anom_chain.get('summary') or '')
                + f" Chi nhánh hao hụt cao nhất chuỗi: {worst_sh.get('store')} ({float(worst_sh.get('shrink_rate_pct') or 0):.2f}%)."
            )
        risk_items = [
            item for item in (
                _build_expiry_risk_item(data.get('lots') or [], data.get('aging') or [], data.get('expiry_summary')),
                sup_chain,
                anom_chain,
            )
            if item is not None
        ]
        scope_label = 'Toàn chuỗi (10 cửa hàng)'
        data_note = 'Chế độ Chủ doanh nghiệp (Toàn chuỗi 10 cửa hàng): hiển thị đầy đủ cảnh báo mọi chi nhánh.'

    all_cards = items + risk_items
    counts = {'critical': 0, 'warning': 0, 'ok': 0, 'info': 0}
    for card in all_cards:
        sev = card.get('severity', 'info')
        counts[sev] = counts.get(sev, 0) + 1

    if counts['critical'] > 0:
        overall_sev = 'critical'
    elif counts['warning'] > 0:
        overall_sev = 'warning'
    elif counts['ok'] > 0:
        overall_sev = 'ok'
    else:
        overall_sev = 'info'

    overall_headline = (
        f"{scope_label} · {counts['critical']} mục khẩn cấp · {counts['warning']} mục cần theo dõi · "
        f"{counts['ok']} mục ổn định"
        if scoped_store
        else f"{counts['critical']} mục khẩn cấp · {counts['warning']} mục cần theo dõi · {counts['ok']} mục ổn định"
    )

    question_labels = {
        'inventory': f'Tồn kho {scoped_store}' if scoped_store else 'Rà soát gợi ý nhập hàng',
        'sales': f'Doanh thu {scoped_store}' if scoped_store else 'Doanh thu 7 ngày theo cửa hàng',
        'shrinkage': f'Hao hụt & trả hàng {scoped_store}' if scoped_store else 'Hao hụt & trả hàng',
        'customers': 'Xem nhóm khách quay lại',
        'cash': 'Xem dự báo dòng tiền',
        'expiry': f'Lô cận hạn {scoped_store}' if scoped_store else 'Xem lô hàng sắp hết hạn',
        'inter_branch_rescue': 'Điều chuyển cứu hàng liên chi nhánh',
        'suppliers': 'Xem công nợ & giao trễ NCC',
        'anomalies': 'Kiểm tra bất thường 14 ngày',
    }
    prioritized = sorted(
        [card for card in all_cards if card.get('action_question')],
        key=lambda card: SEVERITY_RANK.get(card.get('severity', 'info'), 9),
    )
    questions = []
    seen_q = set()
    for card in prioritized:
        q = card['action_question']
        if q in seen_q:
            continue
        seen_q.add(q)
        questions.append({
            'label': question_labels.get(card['id'], card['title']),
            'question': q,
        })
        if len(questions) >= 5:
            break

    if not scoped_store:
        customer_q = 'Có bao nhiêu khách lâu chưa quay lại?'
        if customer_q not in seen_q:
            questions = (questions[:4] if len(questions) >= 5 else questions) + [{
                'label': 'Xem nhóm khách quay lại',
                'question': customer_q,
            }]

    return {
        'as_of': as_of,
        'as_of_display': _fmt_as_of_vi(as_of),
        'window_label': window_label,
        'scope_store': scoped_store or None,
        'scope_label': scope_label,
        'generated_at': data.get('generated_at'),
        'data_note': data_note,
        'overall_status': {
            'severity': overall_sev,
            'label': SEVERITY_LABELS.get(overall_sev, 'Thông tin'),
            'headline': overall_headline,
            'counts': counts,
        },
        'items': items,
        'risk_items': risk_items,
        'questions': questions,
    }
