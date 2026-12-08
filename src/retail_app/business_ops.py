"""Executive decision-support computations: live BG/NBD CLV, expiry rescue, and operational summaries."""
from datetime import date
import math
import numpy as np

from .customer_clv import (
    fit_bgnbd,
    fit_gamma_gamma,
    predict_expected_purchases,
    predict_expected_value,
    predict_p_alive,
)


def enrich_customer_clv(customers, as_of, start_date=None):
    """Annotate customer rows in-place with BG/NBD P(alive), 90d orders, CLV, and VIP churn radar."""
    if not customers:
        return {
            'vip_at_risk': [],
            'clv_summary': {
                'fitted': False,
                'total_identified': 0,
                'active_buyers': 0,
                'vip_at_risk_count': 0,
                'vip_revenue_at_risk': 0,
                'predicted_90d_clv_total': 0,
                'predicted_90d_orders_total': 0.0,
                'mean_p_alive_pct': 0.0,
            },
        }

    try:
        as_of_day = date.fromisoformat(str(as_of)[:10]) if as_of else date(2026, 12, 5)
    except ValueError:
        as_of_day = date(2026, 12, 5)
    try:
        start_day = date.fromisoformat(str(start_date)[:10]) if start_date else date(2022, 1, 1)
    except ValueError:
        start_day = date(2022, 1, 1)
    max_span = max(30.0, float((as_of_day - start_day).days))

    buyer_indices = []
    freq_list = []
    rec_tx_list = []
    tenure_list = []
    monetary_list = []

    for idx, row in enumerate(customers):
        purchases = int(row.get('purchases') or 0)
        net_spend = float(row.get('net_spend') or 0.0)
        if purchases <= 0:
            row['p_alive'] = 0.0
            row['pred_orders_90d'] = 0.0
            row['clv_90d'] = 0
            row['clv_segment'] = 'Chưa phát sinh mua'
            continue

        distinct_days = int(row.get('distinct_order_days') or purchases)
        freq = float(max(0, distinct_days - 1))
        recency_age = float(max(0, int(row.get('recency_days') or 0)))

        if row.get('tenure_days') is not None:
            T_val = float(max(1, int(row['tenure_days'])))
            if row.get('tx_days') is not None and freq > 0:
                tx_val = float(min(T_val, max(0, int(row['tx_days']))))
            else:
                tx_val = max(0.0, T_val - recency_age) if freq > 0 else 0.0
        else:
            # Deterministic fallback for snapshots without explicit first_purchase column
            est_span = min(max_span, max(recency_age + max(1.0, freq) * 18.0, recency_age + 1.0, 30.0))
            T_val = float(est_span)
            tx_val = max(0.0, T_val - recency_age) if freq > 0 else 0.0

        avg_order = max(1.0, net_spend / max(1, purchases))
        buyer_indices.append(idx)
        freq_list.append(freq)
        rec_tx_list.append(tx_val)
        tenure_list.append(T_val)
        monetary_list.append(avg_order)

    if len(buyer_indices) < 10:
        for idx in buyer_indices:
            row = customers[idx]
            rec = int(row.get('recency_days') or 0)
            p_al = 0.85 if rec < 30 else (0.55 if rec < 60 else 0.20)
            row['p_alive'] = round(p_al, 4)
            row['pred_orders_90d'] = round(p_al * 1.5, 2)
            avg_m = max(0.0, float(row.get('net_spend') or 0) / max(1, int(row.get('purchases') or 1)))
            row['clv_90d'] = round(row['pred_orders_90d'] * avg_m)
            row['clv_segment'] = 'Đang hoạt động' if rec < 60 else 'Ngủ đông / Rời bỏ'
        return {
            'vip_at_risk': [],
            'clv_summary': {
                'fitted': False,
                'total_identified': len(customers),
                'active_buyers': len(buyer_indices),
                'vip_at_risk_count': 0,
                'vip_revenue_at_risk': 0,
                'predicted_90d_clv_total': round(sum(float(c.get('clv_90d') or 0) for c in customers)),
                'predicted_90d_orders_total': round(sum(float(c.get('pred_orders_90d') or 0) for c in customers), 1),
                'mean_p_alive_pct': round(100.0 * sum(float(c.get('p_alive') or 0) for c in customers) / max(1, len(buyer_indices)), 1),
            },
        }

    freq_arr = np.asarray(freq_list, dtype=float)
    rec_arr = np.asarray(rec_tx_list, dtype=float)
    T_arr = np.asarray(tenure_list, dtype=float)
    mon_arr = np.asarray(monetary_list, dtype=float)

    # Fit on deterministic stride subsample (<= 4000 buyers) for < 80ms latency, predict on full 20,000
    n_buyers = len(freq_arr)
    stride = max(1, n_buyers // 4000)
    bg_params = fit_bgnbd(freq_arr[::stride], rec_arr[::stride], T_arr[::stride], penalizer=0.02)
    p_alive_arr = predict_p_alive(bg_params, freq_arr, rec_arr, T_arr)
    pred_90d_arr = predict_expected_purchases(bg_params, 90.0, freq_arr, rec_arr, T_arr)

    rep_mask = (freq_arr >= 1.0) & (mon_arr > 0.0)
    if int(np.sum(rep_mask)) >= 5:
        f_rep = freq_arr[rep_mask]
        m_rep = mon_arr[rep_mask]
        s_gg = max(1, len(f_rep) // 4000)
        gg_params = fit_gamma_gamma(f_rep[::s_gg], m_rep[::s_gg], penalizer=0.02)
        exp_val_arr = predict_expected_value(gg_params, freq_arr, mon_arr)
    else:
        gg_params = None
        exp_val_arr = mon_arr

    spends_all = np.asarray([float(customers[i].get('net_spend') or 0.0) for i in buyer_indices], dtype=float)
    vip_spend_threshold = float(np.percentile(spends_all, 75)) if len(spends_all) else 0.0

    vip_candidates = []
    total_clv_90d = 0.0
    total_orders_90d = 0.0
    active_prob_count = 0

    for pos, cust_idx in enumerate(buyer_indices):
        row = customers[cust_idx]
        p_al = float(p_alive_arr[pos])
        ord_90 = float(pred_90d_arr[pos])
        ev = max(0.0, float(exp_val_arr[pos]))
        clv_90 = max(0.0, ord_90 * ev)
        spend = float(row.get('net_spend') or 0.0)
        purchases = int(row.get('purchases') or 0)
        rec_days = int(row.get('recency_days') or 0)

        # Single-purchase customer long inactive: adjust naive BG/NBD x=0 prior conservatively
        if freq_arr[pos] == 0.0 and rec_days > 90:
            decay = math.exp(-max(0.0, rec_days - 60.0) / 120.0)
            p_al = min(p_al, round(0.55 * decay, 4))
            clv_90 *= p_al

        p_al_out = max(0.0001, round(p_al, 4)) if p_al > 0 else 0.0
        row['p_alive'] = p_al_out
        row['pred_orders_90d'] = round(ord_90, 2)
        row['clv_90d'] = round(clv_90)
        total_clv_90d += clv_90
        total_orders_90d += ord_90
        if p_al >= 0.50:
            active_prob_count += 1

        is_vip = spend >= vip_spend_threshold and purchases >= 3
        if is_vip and p_al >= 0.65:
            seg = 'VIP Trung thành'
        elif is_vip and p_al < 0.65:
            seg = 'VIP Nguy cơ rời bỏ'
        elif p_al >= 0.55:
            seg = 'Đang hoạt động'
        elif purchases == 1 and rec_days < 60:
            seg = 'Khách mới tiềm năng'
        else:
            seg = 'Ngủ đông / Rời bỏ'
        row['clv_segment'] = seg

        if is_vip and p_al < 0.68 and rec_days >= 25:
            # Expected quarterly baseline spend if retained vs current degraded state
            healthy_quarterly = max(clv_90, (spend / max(90.0, float(T_arr[pos]))) * 90.0)
            rev_at_risk = round(max(0.0, healthy_quarterly * (1.0 - p_al)))
            if rev_at_risk > 0:
                avg_cycle = round(float(rec_arr[pos]) / max(1.0, float(freq_arr[pos])), 1) if freq_arr[pos] >= 1.0 else None
                is_hot = rec_days <= 90
                risk_tier = '1. Nóng (25–90 ngày · Cứu ngay)' if is_hot else '2. Nguội (> 90 ngày · Win-back tự động)'
                cycle_str = f'{avg_cycle:g}'.replace('.', ',') if avg_cycle else ''
                cycle_txt = f' (chu kỳ cũ ~{cycle_str} ngày/đơn)' if cycle_str else ''
                if is_hot:
                    action = f'Gọi CSKH trong 48h & tặng ưu đãi riêng{cycle_txt}'
                else:
                    action = 'Chạy chiến dịch Win-back tự động (Zalo/Email)'
                vip_candidates.append({
                    'id': row.get('id'),
                    'name': row.get('name'),
                    'segment': row.get('segment'),
                    'risk_tier': risk_tier,
                    'purchases': purchases,
                    'avg_cycle_days': avg_cycle,
                    'recency_days': rec_days,
                    'net_spend': round(spend),
                    'p_alive': p_al_out,
                    'pred_orders_90d': round(ord_90, 2),
                    'clv_90d': round(clv_90),
                    'revenue_at_risk': rev_at_risk,
                    'recommended_action': action,
                    '_hot_rank': 0 if is_hot else 1,
                })

    vip_candidates.sort(key=lambda r: (r['_hot_rank'], -r['revenue_at_risk'], -r['net_spend']))
    hot_vips = [r for r in vip_candidates if r['_hot_rank'] == 0]
    for r in vip_candidates:
        r.pop('_hot_rank', None)
    total_vip_risk_vnd = sum(r['revenue_at_risk'] for r in vip_candidates)
    hot_vip_risk_vnd = sum(r['revenue_at_risk'] for r in hot_vips)
    top_vip_at_risk = vip_candidates[:60]

    return {
        'vip_at_risk': top_vip_at_risk,
        'clv_summary': {
            'fitted': bool(bg_params.get('converged', True)),
            'bgnbd_params': {k: round(float(bg_params[k]), 4) for k in ('r', 'alpha', 'a', 'b')},
            'gamma_gamma_fitted': bool(gg_params and gg_params.get('converged')),
            'total_identified': len(customers),
            'active_buyers': active_prob_count,
            'vip_at_risk_count': len(vip_candidates),
            'hot_vip_at_risk_count': len(hot_vips),
            'vip_revenue_at_risk': round(total_vip_risk_vnd),
            'hot_vip_revenue_at_risk': round(hot_vip_risk_vnd),
            'predicted_90d_clv_total': round(total_clv_90d),
            'predicted_90d_orders_total': round(total_orders_90d, 1),
            'mean_p_alive_pct': round(float(np.mean(p_alive_arr)) * 100.0, 1),
        },
    }


def build_expiry_rescue_plan(lots, aging, inventory, replenishment):
    """Compute full-chain VND expiry risk and actionable Inter-Store Transfer + Markdown rescue plan."""
    lots = lots or []
    aging = aging or []
    inventory = inventory or []
    replenishment = replenishment or []

    cost_by_sp = {}
    price_by_sp = {}
    for row in inventory:
        key = (row.get('store'), row.get('product'))
        qty = int(row.get('quantity') or 0)
        val = float(row.get('value') or 0.0)
        uc = float(row.get('unit_cost') or (val / qty if qty > 0 else 0.0))
        up = float(row.get('unit_price') or (uc * 1.28 if uc > 0 else 0.0))
        if uc > 0:
            cost_by_sp[key] = uc
            cost_by_sp.setdefault((None, row.get('product')), uc)
        if up > 0:
            price_by_sp[key] = up
            price_by_sp.setdefault((None, row.get('product')), up)

    rate_by_sp = {}
    shelf_cov_by_sp = {}
    stores_by_product = {}
    for row in replenishment:
        st = row.get('store')
        pr = row.get('product')
        rate = float(row.get('daily_units') or 0.0)
        avail = float(row.get('available') or 0.0)
        inc = float(row.get('incoming') or 0.0)
        # Use immediate on-shelf cover (plus 30% weight on in-transit incoming) for same-day city transfer matching
        shelf_cov = (avail + 0.3 * inc) / rate if rate > 0 else 999.0
        rate_by_sp[(st, pr)] = rate
        shelf_cov_by_sp[(st, pr)] = shelf_cov
        stores_by_product.setdefault(pr, []).append((st, rate, shelf_cov))

    # Annotate individual lot rows with unit_cost and lot_value if missing
    for lot in lots:
        key = (lot.get('store'), lot.get('product'))
        uc = float(lot.get('unit_cost') or cost_by_sp.get(key) or cost_by_sp.get((None, lot.get('product'))) or 0.0)
        qty = int(lot.get('quantity') or 0)
        if not lot.get('unit_cost') and uc > 0:
            lot['unit_cost'] = round(uc)
        if lot.get('lot_value') is None:
            lot['lot_value'] = round(qty * uc)

    # Full-population summary from aging when enriched columns exist, else fallback to lots/aging
    has_rich_aging = bool(aging and ('at_risk_7d_value' in aging[0] or 'exp7_lots' in aging[0]))
    if has_rich_aging:
        expired_units = sum(int(r.get('expired_units') or 0) for r in aging)
        exp7_units = sum(int(r.get('expires_7d') or 0) for r in aging)
        exp14_units = sum(int(r.get('expires_14d') or 0) for r in aging)
        exp30_units = sum(int(r.get('expires_30d') or 0) for r in aging)
        expired_lots = sum(int(r.get('expired_lots') or 0) for r in aging)
        exp7_lots = sum(int(r.get('exp7_lots') or 0) for r in aging)
        exp30_lots = sum(int(r.get('exp30_lots') or 0) for r in aging)
        at_risk_7d_val = sum(float(r.get('at_risk_7d_value') or 0.0) for r in aging)
        at_risk_30d_val = sum(float(r.get('at_risk_30d_value') or 0.0) for r in aging)
    else:
        valid_lots = [l for l in lots if l.get('days_to_expiry') is not None]
        expired_lots = sum(1 for l in valid_lots if int(l['days_to_expiry']) < 0)
        exp7_lots = sum(1 for l in valid_lots if 0 <= int(l['days_to_expiry']) <= 7)
        exp30_lots = sum(1 for l in valid_lots if 0 <= int(l['days_to_expiry']) <= 30)
        expired_units = sum(int(l.get('quantity') or 0) for l in valid_lots if int(l['days_to_expiry']) < 0)
        exp7_units = sum(int(l.get('quantity') or 0) for l in valid_lots if 0 <= int(l['days_to_expiry']) <= 7)
        exp14_units = sum(int(l.get('quantity') or 0) for l in valid_lots if 0 <= int(l['days_to_expiry']) <= 14)
        exp30_units = (
            sum(int(r.get('expires_30d') or 0) for r in aging)
            if aging else sum(int(l.get('quantity') or 0) for l in valid_lots if int(l['days_to_expiry']) <= 30)
        )
        at_risk_7d_val = sum(float(l.get('lot_value') or 0.0) for l in valid_lots if int(l['days_to_expiry']) <= 7)
        at_risk_30d_val = sum(float(l.get('lot_value') or 0.0) for l in valid_lots if int(l['days_to_expiry']) <= 30)

    # Track remaining receiver capacity across iterations so multiple lots don't overload one store
    receiver_gap = {}
    for pr, entries in stores_by_product.items():
        for st, rate, shelf_cov in entries:
            if shelf_cov < 10.5 and rate >= 3.0:
                receiver_gap[(st, pr)] = int(max(0.0, math.floor((11.0 - shelf_cov) * rate)))

    # Group urgent lots (days_to_expiry <= 14) by (store, product, days_to_expiry) to form clean rescue actions
    urgent_lots = sorted(
        [l for l in lots if l.get('days_to_expiry') is not None and int(l['days_to_expiry']) <= 14 and int(l.get('quantity') or 0) > 0],
        key=lambda l: (int(l['days_to_expiry']), -float(l.get('lot_value') or 0.0)),
    )

    # Track cumulative FEFO sales capacity already consumed by earlier-expiring lots at same (store, product)
    consumed_days_qty = {}
    rescue_rows = []

    for lot in urgent_lots:
        st = lot.get('store')
        pr = lot.get('product')
        qty = int(lot.get('quantity') or 0)
        dte = int(lot['days_to_expiry'])
        uc = float(lot.get('unit_cost') or cost_by_sp.get((st, pr)) or cost_by_sp.get((None, pr)) or 0.0)
        up = float(price_by_sp.get((st, pr)) or price_by_sp.get((None, pr)) or (uc * 1.28))
        rate = float(rate_by_sp.get((st, pr), 0.0))

        prior_used = consumed_days_qty.get((st, pr), 0)
        max_natural_sales = int(math.floor(rate * max(0, dte))) if dte > 0 else 0
        sellable_here = max(0, min(qty, max_natural_sales - prior_used))
        consumed_days_qty[(st, pr)] = prior_used + sellable_here
        surplus = qty - sellable_here
        if surplus <= 0:
            continue

        at_risk_val = round(surplus * uc)
        transfer_qty = 0
        transfer_target = '—'

        if dte >= 3:
            # Find best store with low cover that can sell the transferred units before expiry (minus 1d transit)
            candidates = []
            for cand_st, cand_rate, _cov in stores_by_product.get(pr, []):
                if cand_st == st:
                    continue
                gap = receiver_gap.get((cand_st, pr), 0)
                sell_cap = int(math.floor(cand_rate * max(1, dte - 1)))
                usable_gap = min(gap, sell_cap)
                if usable_gap >= 6:
                    candidates.append((usable_gap, cand_rate, cand_st))
            if candidates:
                candidates.sort(reverse=True)
                best_gap, _best_rate, best_st = candidates[0]
                transfer_qty = min(surplus, best_gap)
                receiver_gap[(best_st, pr)] = max(0, best_gap - transfer_qty)
                transfer_target = best_st

        COLD_CHAIN_TRIP_FEE = 180_000
        if dte < 0:
            md_pct = 100
            transfer_fee = 0
            action = 'Khoanh vùng & xuất hủy kiểm kê ngay'
            expected_rec = 0.0
        else:
            if dte <= 3:
                md_pct = 40
                sell_through = 0.82
            elif dte <= 7:
                md_pct = 25
                sell_through = 0.88
            else:
                md_pct = 15
                sell_through = 0.92
            md_unit_rev = up * (1.0 - md_pct / 100.0)
            if transfer_qty > 0:
                gross_transfer_rec = transfer_qty * uc * 0.98
                alt_local_md_rec = transfer_qty * min(uc, md_unit_rev) * sell_through
                # Only dispatch cold-chain van if net recovery after 180k VND freight beats local markdown
                if (gross_transfer_rec - COLD_CHAIN_TRIP_FEE) <= alt_local_md_rec or (gross_transfer_rec - COLD_CHAIN_TRIP_FEE) < 250_000:
                    receiver_gap[(transfer_target, pr)] = receiver_gap.get((transfer_target, pr), 0) + transfer_qty
                    transfer_qty = 0
                    transfer_target = '—'
            markdown_qty = surplus - transfer_qty
            transfer_fee = COLD_CHAIN_TRIP_FEE if transfer_qty > 0 else 0
            net_transfer_rec = max(0.0, transfer_qty * uc * 0.98 - transfer_fee) if transfer_qty > 0 else 0.0
            md_rec = markdown_qty * min(uc, md_unit_rev) * sell_through
            expected_rec = min(float(at_risk_val), net_transfer_rec + md_rec)
            parts = []
            if transfer_qty > 0:
                parts.append(f'Chuyển {transfer_qty} ĐV → {transfer_target} (phí bảo ôn 180k)')
            if markdown_qty > 0:
                parts.append(f'Xả cận date -{md_pct}% ({markdown_qty} ĐV)')
            action = ' + '.join(parts) if parts else f'Khuyến mãi -{md_pct}%'

        rescue_rows.append({
            'lot_id': lot.get('id'),
            'store': st,
            'product': pr,
            'days_to_expiry': dte,
            'quantity': qty,
            'surplus_units': surplus,
            'transfer_units': transfer_qty,
            'target_store': transfer_target,
            'transfer_fee': transfer_fee,
            'markdown_pct': md_pct,
            'at_risk_value': at_risk_val,
            'expected_recovery': round(expected_rec),
            'recommended_action': action,
        })

    rescue_rows.sort(key=lambda r: (-r['at_risk_value'], r['days_to_expiry']))
    total_surplus_risk = sum(r['at_risk_value'] for r in rescue_rows)
    total_expected_recovery = sum(r['expected_recovery'] for r in rescue_rows)
    total_transfer_fees = sum(r['transfer_fee'] for r in rescue_rows)
    transfer_routes_count = sum(1 for r in rescue_rows if r['transfer_units'] > 0)

    return {
        'expiry_summary': {
            'expired_lots': expired_lots,
            'exp7_lots': exp7_lots,
            'exp30_lots': exp30_lots,
            'expired_units': expired_units,
            'exp7_units': exp7_units,
            'exp14_units': exp14_units,
            'exp30_units': exp30_units,
            'at_risk_7d_value': round(at_risk_7d_val),
            'at_risk_30d_value': round(at_risk_30d_val),
            'unsold_surplus_risk_value': round(total_surplus_risk),
            'expected_rescue_recovery': round(total_expected_recovery),
            'total_transfer_fees': round(total_transfer_fees),
            'transfer_routes_count': transfer_routes_count,
            'rescue_action_count': len(rescue_rows),
        },
        'expiry_rescue': rescue_rows[:80],
    }


def enrich_market_basket_rules(combos_rows, sample_orders=6000):
    """Enrich Market Basket rules with exact 2x2 Hypergeometric z-scores and Benjamini-Hochberg FDR q-values."""
    rows = [dict(r) for r in (combos_rows or [])]
    if not rows:
        return []
    n_tot = max(100.0, float(sample_orders))
    raw_pvals = []
    for r in rows:
        co = float(r.get('co_orders') or 0.0)
        lift = float(r.get('lift_score') or 1.0)
        conf_pct = float(r.get('confidence_pct') or 0.0)
        supp_pct = float(r.get('support_pct') or (co * 100.0 / n_tot))
        expected = (co / lift) if lift > 0 else co
        p_a = min(0.99, max(1.0 / n_tot, (supp_pct / 100.0) / max(conf_pct / 100.0, 1e-6))) if conf_pct > 0 else (co / n_tot)
        p_b = min(0.99, max(1.0 / n_tot, (conf_pct / 100.0) / max(lift, 1e-6))) if lift > 0 else (co / n_tot)
        n_a = min(n_tot - 1.0, max(co, p_a * n_tot))
        n_b = min(n_tot - 1.0, max(co, p_b * n_tot))
        # Exact Hypergeometric variance of 2x2 contingency table under H0 independence
        var_h0 = max(1e-6, (n_a * n_b * (n_tot - n_a) * (n_tot - n_b)) / ((n_tot ** 2) * max(1.0, n_tot - 1.0)))
        z_stat = (co - expected) / math.sqrt(var_h0)
        p_val = min(1.0, max(0.0, math.erfc(abs(z_stat) / math.sqrt(2.0))))
        r['expected_co_orders'] = round(expected, 1)
        r['z_score'] = round(z_stat, 2)
        raw_pvals.append(p_val)

    # Benjamini-Hochberg step-up FDR adjustment across candidate rules
    m = len(rows)
    order = sorted(range(m), key=lambda idx: raw_pvals[idx])
    adj = [1.0] * m
    running = 1.0
    for rank in range(m - 1, -1, -1):
        orig_idx = order[rank]
        running = min(running, min(1.0, raw_pvals[orig_idx] * m / float(rank + 1)))
        adj[orig_idx] = running

    for idx, r in enumerate(rows):
        q = adj[idx]
        r['fdr_q_value'] = round(q, 6)
        r['significance'] = 'Có ý nghĩa cao (q < 1%)' if q < 0.01 else ('Đạt chuẩn FDR (q < 5%)' if q < 0.05 else 'Tín hiệu tham khảo')
    return rows


def enrich_store_pnl_ebitda(store_pnl_rows):
    """Ensure every store_pnl row exposes Store EBITDA (pre-depreciation) alongside EBT."""
    out = []
    for row in store_pnl_rows or []:
        r = dict(row)
        sales = float(r.get('net_sales') or 0.0)
        ebt = float(r.get('profit_before_income_tax') or 0.0)
        depr = float(r.get('depreciation') or 0.0)
        ebitda = float(r['ebitda']) if r.get('ebitda') is not None else (ebt + depr)
        r['ebitda'] = round(ebitda)
        r['ebitda_margin_pct'] = round(ebitda * 100.0 / sales, 2) if sales > 0 else 0.0
        out.append(r)
    return out


def build_supplier_po_plan(replenishment, suppliers, mov_threshold=15_000_000):
    """Consolidate SKU-store draft PO lines by supplier with MOV & overdue AP credit-hold checks."""
    sup_meta = {}
    for s in suppliers or []:
        name = s.get('name')
        if not name:
            continue
        comp = int(s.get('completed_lines') or 0)
        late = int(s.get('late_completed_lines') or 0)
        late_pct = round(late * 100.0 / comp, 1) if comp > 0 else float(s.get('late_rate_pct') or 0.0)
        sup_meta[name] = {
            'terms_days': int(s.get('terms_days') or 0),
            'late_rate_pct': late_pct,
            'outstanding_payable': round(float(s.get('outstanding') or 0.0)),
            'overdue_payable': round(float(s.get('overdue') or 0.0)),
            'overdue_open_lines': int(s.get('overdue_open_lines') or 0),
        }

    buckets = {}
    for row in replenishment or []:
        units = int(row.get('suggested_units') or 0)
        if units <= 0:
            continue
        sname = row.get('supplier_name') or 'Chưa gán nhà cung cấp'
        cost = float(row.get('estimated_po_cost') or 0.0)
        is_urgent = str(row.get('po_priority') or '').startswith(('1.', '2.'))
        b = buckets.setdefault(sname, {
            'supplier_name': sname,
            'sku_store_lines': 0,
            'urgent_lines': 0,
            'total_units': 0,
            'urgent_po_cost': 0.0,
            'total_po_cost': 0.0,
            'stores_set': set(),
        })
        b['sku_store_lines'] += 1
        if is_urgent:
            b['urgent_lines'] += 1
            b['urgent_po_cost'] += cost
        b['total_units'] += units
        b['total_po_cost'] += cost
        if row.get('store'):
            b['stores_set'].add(row['store'])

    rows = []
    credit_hold_count = 0
    below_mov_count = 0
    for sname, b in buckets.items():
        meta = sup_meta.get(sname, {})
        overdue_ap = int(meta.get('overdue_payable') or 0)
        overdue_lines = int(meta.get('overdue_open_lines') or 0)
        late_pct = float(meta.get('late_rate_pct') or 0.0)
        total_po = round(b['total_po_cost'])
        urgent_po = round(b['urgent_po_cost'])
        if overdue_ap > 0:
            credit_hold_count += 1
            status = '1. Cảnh báo giữ đơn — Cần tất toán nợ quá hạn trước'
        elif total_po < mov_threshold:
            below_mov_count += 1
            status = '2. Chưa đạt MOV (15 tr) — Gom thêm đơn định kỳ'
        elif late_pct >= 30.0 or overdue_lines >= 5:
            status = '3. NCC trễ hạn cao — Đặt sớm +2 ngày & chia đợt giao'
        else:
            status = '4. Đủ điều kiện phát hành PO ngay'
        rows.append({
            'supplier_name': sname,
            'store_count': len(b['stores_set']),
            'sku_store_lines': b['sku_store_lines'],
            'urgent_lines': b['urgent_lines'],
            'total_units': b['total_units'],
            'urgent_po_cost': urgent_po,
            'total_po_cost': total_po,
            'late_rate_pct': late_pct,
            'overdue_payable': overdue_ap,
            'terms_days': int(meta.get('terms_days') or 0),
            'procurement_status': status,
        })

    rows.sort(key=lambda r: (-r['urgent_po_cost'], -r['total_po_cost']))
    return {
        'supplier_po': rows,
        'supplier_po_summary': {
            'supplier_count': len(rows),
            'total_po_cost': sum(r['total_po_cost'] for r in rows),
            'urgent_po_cost': sum(r['urgent_po_cost'] for r in rows),
            'credit_hold_suppliers': credit_hold_count,
            'below_mov_suppliers': below_mov_count,
            'mov_threshold': mov_threshold,
        },
    }


def compute_working_capital_metrics(balance_history, daily_rows, as_of=None):
    """Compute CFO Working Capital KPIs: DIO, DSO, DPO, and Cash Conversion Cycle (CCC)."""
    bal_rows = balance_history or []
    daily = daily_rows or []
    if not bal_rows or not daily:
        return {
            'working_capital': None,
            'working_capital_history': [],
        }

    as_of_str = str(as_of)[:10] if as_of else ''
    complete_daily = [
        r for r in daily
        if str(r.get('day') or '')[:10] and (not as_of_str or str(r.get('day'))[:10] < as_of_str)
    ]
    if not complete_daily:
        complete_daily = list(daily)
    complete_daily.sort(key=lambda r: str(r.get('day'))[:10])
    window = complete_daily[-90:] if len(complete_daily) >= 30 else complete_daily
    n_days = max(1, len(window))
    daily_sales = sum(float(r.get('net_sales') or 0.0) for r in window) / n_days
    daily_cogs = sum(float(r.get('cogs') or 0.0) for r in window) / n_days
    if daily_cogs <= 0 and daily_sales > 0:
        daily_cogs = daily_sales * 0.78

    latest_bal = bal_rows[-1]
    stock = float(latest_bal.get('stock') or 0.0)
    receivables = float(latest_bal.get('receivables') or 0.0)
    payables = float(latest_bal.get('payables') or 0.0)
    cash = float(latest_bal.get('cash') or 0.0)

    dio = round(stock / daily_cogs, 1) if daily_cogs > 0 else 0.0
    dso = round(receivables / daily_sales, 1) if daily_sales > 0 else 0.0
    dpo = round(payables / daily_cogs, 1) if daily_cogs > 0 else 0.0
    ccc = round(dio + dso - dpo, 1)
    nwc = round(stock + receivables - payables)
    float_benefit = round(max(0.0, -ccc) * daily_cogs)

    if ccc < 0:
        status = 'Tự tài trợ vốn lưu động (CCC âm — Tối ưu chuỗi bán lẻ)'
    elif ccc <= 15.0:
        status = 'Chu kỳ vốn lưu động lành mạnh (≤ 15 ngày)'
    else:
        status = 'Cảnh báo đọng vốn lưu động — Cần tăng vòng quay tồn/thu nợ'

    # Build trailing up-to-12-month CCC trajectory
    sales_by_month = {}
    cogs_by_month = {}
    days_by_month = {}
    for r in complete_daily:
        ym = str(r.get('day'))[:7]
        sales_by_month[ym] = sales_by_month.get(ym, 0.0) + float(r.get('net_sales') or 0.0)
        cogs_by_month[ym] = cogs_by_month.get(ym, 0.0) + float(r.get('cogs') or 0.0)
        days_by_month[ym] = days_by_month.get(ym, 0) + 1

    history_rows = []
    for b in bal_rows[-12:]:
        m_str = str(b.get('month') or '')[:10]
        ym = m_str[:7]
        d_cnt = days_by_month.get(ym, 0)
        m_sales = (sales_by_month.get(ym, 0.0) / d_cnt) if d_cnt >= 5 else daily_sales
        m_cogs = (cogs_by_month.get(ym, 0.0) / d_cnt) if d_cnt >= 5 else daily_cogs
        if m_cogs <= 0 or m_sales <= 0:
            continue
        b_stock = float(b.get('stock') or 0.0)
        b_ar = float(b.get('receivables') or 0.0)
        b_ap = float(b.get('payables') or 0.0)
        m_dio = round(b_stock / m_cogs, 1)
        m_dso = round(b_ar / m_sales, 1)
        m_dpo = round(b_ap / m_cogs, 1)
        m_ccc = round(m_dio + m_dso - m_dpo, 1)
        history_rows.append({
            'month': m_str,
            'stock': round(b_stock),
            'receivables': round(b_ar),
            'payables': round(b_ap),
            'dio_days': m_dio,
            'dso_days': m_dso,
            'dpo_days': m_dpo,
            'ccc_days': m_ccc,
            'net_working_capital': round(b_stock + b_ar - b_ap),
        })

    return {
        'working_capital': {
            'stock': round(stock),
            'receivables': round(receivables),
            'payables': round(payables),
            'cash': round(cash),
            'daily_sales_90d': round(daily_sales),
            'daily_cogs_90d': round(daily_cogs),
            'dio_days': dio,
            'dso_days': dso,
            'dpo_days': dpo,
            'ccc_days': ccc,
            'net_working_capital': nwc,
            'supplier_float_benefit': float_benefit,
            'window_days': n_days,
            'status_label': status,
        },
        'working_capital_history': list(reversed(history_rows)),
    }


def compute_model_health_monitor(data, lock_ok=True, lock_cutoff=None):
    """Build MLOps Model Health, Calibration Coverage & Bias Drift SLA table."""
    fc = (data or {}).get('forecast') or {}
    models = fc.get('models') or {}
    model_vi = {
        'seasonal_naive': 'Lặp tuần trước',
        'weekday_mean': 'TB theo thứ',
        'weighted_weekday': 'TB thứ có trọng số',
        'weekday_trend': 'Xu hướng thứ giảm dần',
        'holt_winters_damped': 'Holt-Winters giảm dần',
        'seasonal_yoy_weekday': 'Thứ theo mùa vụ năm',
        'auto_ets_damped': 'Auto-ETS giảm dần',
        'croston_sba': 'Croston-SBA (ngắt quãng)',
        'monthday_hybrid': 'Lai ngày trong tháng',
        'adaptive_ensemble': 'Tổ hợp thích nghi',
    }
    target_names = [
        ('revenue', 'Doanh thu thuần chuỗi (28 ngày)'),
        ('units', 'Sản lượng bán toàn chuỗi (28 ngày)'),
        ('cash_in', 'Dòng tiền thu vào (91 ngày)'),
        ('cash_out', 'Dòng tiền chi ra (91 ngày)'),
    ]
    rows = []
    healthy = 0
    warnings = 0
    for key, label in target_names:
        m_obj = models.get(key) or {}
        met = m_obj.get('metrics') or {}
        if not met:
            continue
        wape = float(met.get('wape') or 0.0) * 100.0
        naive_wape = float(met.get('naive_wape') or 0.0) * 100.0
        skill_gain = round((1.0 - wape / naive_wape) * 100.0, 1) if naive_wape > 0 else 0.0
        bias = float(met.get('bias_pct') or 0.0)
        cqr_cov = met.get('holdout_interval_coverage')
        cqr_pct = round(float(cqr_cov) * 100.0, 1) if cqr_cov is not None else None
        aci_cov = met.get('aci_coverage')
        aci_pct = round(float(aci_cov) * 100.0, 1) if aci_cov is not None else None

        cov_ok = (cqr_pct is None or cqr_pct >= 84.0) and (aci_pct is None or aci_pct >= 82.0)
        if cov_ok and abs(bias) <= 10.0 and skill_gain >= 0:
            sla = 'Đạt SLA vận hành'
            healthy += 1
        elif cov_ok and abs(bias) <= 18.0 and skill_gain >= 0:
            sla = 'Đạt bao phủ · Theo dõi Bias nhẹ'
            healthy += 1
        else:
            reasons = []
            if not cov_ok:
                reasons.append('Tụt độ bao phủ')
            if abs(bias) > 18.0:
                reasons.append('Chệch Bias > 18%')
            if skill_gain < 0:
                reasons.append('Kém cơ sở Naive')
            sla = 'Cảnh báo: ' + ', '.join(reasons)
            warnings += 1

        raw_m = m_obj.get('model') or met.get('selected_model') or '—'
        rows.append({
            'pipeline_target': label,
            'selected_model': model_vi.get(raw_m, raw_m),
            'wape_pct': round(wape, 2),
            'naive_wape_pct': round(naive_wape, 2),
            'skill_gain_pct': skill_gain,
            'bias_pct': round(bias, 2),
            'cqr_coverage_pct': cqr_pct,
            'aci_coverage_pct': aci_pct,
            'sla_status': sla,
        })

    cutoff_vi = ''
    if lock_cutoff and len(str(lock_cutoff)) >= 10:
        s = str(lock_cutoff)[:10]
        cutoff_vi = f'{s[8:10]}/{s[5:7]}/{s[0:4]}'
    lock_label = (
        f'Nguyên vẹn SHA-256 (khóa mẫu {cutoff_vi})'
        if (lock_ok and cutoff_vi) else
        ('Nguyên vẹn SHA-256' if lock_ok else 'Lỗi kiểm tra khóa Holdout')
    )
    return {
        'model_health': rows,
        'model_health_summary': {
            'total_pipelines': len(rows),
            'healthy_pipelines': healthy,
            'warning_pipelines': warnings,
            'holdout_lock_status': lock_label,
            'overall_sla': 'Ổn định — Đạt chuẩn hiệu chuẩn' if warnings == 0 else f'Cần rà soát {warnings} luồng dự báo',
        },
    }
