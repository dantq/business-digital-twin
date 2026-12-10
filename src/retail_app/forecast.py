"""Transparent baselines with chronological holdout; no future simulation data."""
import hashlib
import json
from datetime import date, timedelta
from pathlib import Path
from statistics import NormalDist, mean
from math import ceil, floor, sqrt
from .forecast_models import evaluate, forecast, forecast_evaluated

_AUTO_CUTOFF = object()


def locked_evaluation_end(root=None):
    """Return the day before the registered future holdout while that holdout is still pending."""
    root = Path(root) if root is not None else Path(__file__).resolve().parents[2]
    pointer_path = root/'artifacts/ml/future-test-current.json'
    if not pointer_path.exists():
        return None
    pointer = json.loads(pointer_path.read_text(encoding='utf-8'))
    folder = root/pointer['folder']
    lock_path = folder/'forecast-lock.json'
    raw = lock_path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != pointer['lock_sha256']:
        raise RuntimeError('Future holdout lock checksum mismatch; refusing to score dashboard holdout')
    if (folder/'evaluation.json').exists():
        return None
    lock = json.loads(raw)
    return date.fromisoformat(lock['test_start'])-timedelta(days=1)

def series(rows, field, start, end):
    mapping={str(r['day'])[:10]:float(r[field] or 0) for r in rows}
    return [(start+timedelta(days=n),mapping.get(str(start+timedelta(days=n)),0.0))
            for n in range(max(0,(end-start).days+1))]

def predict(history, days):
    recent=history[-56:]
    return [max(0,mean([v for d,v in recent if d.weekday()==day.weekday()] or [v for _,v in recent] or [0])) for day in days]

def estimate_expiring_waste(daily_rate, demand_mult, expired_qty=0, exp_3d_qty=0, exp_7d_qty=0):
    """Estimate units currently in stock that will expire before they can be sold under FEFO."""
    rate = max(0.0, float(daily_rate) * float(demand_mult))
    exp0 = max(0, int(expired_qty or 0))
    q3 = max(0, int(exp_3d_qty or 0))
    q7 = max(q3, int(exp_7d_qty or 0))
    cap3 = int(floor(rate * 3.0))
    waste3 = max(0, q3 - cap3)
    sold_in_3d = min(q3, cap3)
    rem_3_to_7 = max(0, q7 - q3)
    cap_3_to_7 = max(0, int(floor(rate * 7.0)) - sold_in_3d)
    waste_4_to_7 = max(0, rem_3_to_7 - cap_3_to_7)
    return exp0 + waste3 + waste_4_to_7

def resolve_fefo_cycle_policy(
    shelf_life_days,
    lead_days=5.0,
    review_days=None,
    supplier_late_pct=0.0,
    fefo_cap_ratio=0.65,
    auto_tier=True,
):
    """Resolve shelf-life-tiered review cycle and verify FEFO policy feasibility (H_max >= L_eff + R).

    Addresses the structural stockout failure mode when a single long review cycle (e.g. R=16d)
    is applied blindly to short-shelf-life perishables (e.g. 7-14d).
    """
    shelf = float(shelf_life_days) if (shelf_life_days is not None and float(shelf_life_days) > 0) else None
    p_late = min(1.0, max(0.0, float(supplier_late_pct or 0.0) / 100.0))
    delay_days = 3.0
    eff_lead = float(lead_days) + p_late * delay_days
    sigma_lead = delay_days * sqrt(p_late * (1.0 - p_late))
    cap_ratio = min(1.0, max(0.20, float(fefo_cap_ratio)))

    if shelf is None:
        eff_review = float(review_days if review_days is not None else 16.0)
        return dict(
            shelf_tier='non_perishable',
            shelf_life_days=None,
            eff_lead_days=round(eff_lead, 2),
            sigma_lead_days=round(sigma_lead, 2),
            max_cover_days=round(eff_lead + eff_review, 2),
            effective_review_days=round(eff_review, 2),
            horizon_days=round(eff_lead + eff_review, 2),
            fefo_feasible=True,
            feasibility_warning=None,
            max_allowed_review_days=None,
        )

    # For ultra-fresh produce (< 8 days), avoid forcing an artificial 5-day floor that violates cap_ratio.
    if shelf < 8.0:
        max_cover_days = max(2.0, float(int(floor(shelf * cap_ratio))))
    else:
        max_cover_days = max(5.0, float(int(shelf * cap_ratio)))

    if shelf <= 10.0:
        tier = 'ultra_fresh'
        default_tier_review = 2.0
    elif shelf <= 21.0:
        tier = 'chilled_perishable'
        default_tier_review = 7.0
    else:
        tier = 'ambient_dry'
        default_tier_review = 16.0

    max_allowed_review = max(0.0, max_cover_days - eff_lead)

    if auto_tier and review_days is None:
        if max_allowed_review >= 1.0:
            eff_review = min(default_tier_review, float(int(floor(max_allowed_review))))
            eff_review = max(1.0, eff_review)
        else:
            eff_review = default_tier_review
    else:
        requested_review = float(review_days if review_days is not None else 16.0)
        if auto_tier and max_allowed_review >= 1.0 and (eff_lead + requested_review) > max_cover_days:
            eff_review = max(1.0, min(requested_review, default_tier_review, float(int(floor(max_allowed_review)))))
        else:
            eff_review = requested_review

    feasible = (eff_lead + eff_review) <= (max_cover_days + 1e-9)
    warning = None
    if not feasible:
        if max_allowed_review < 1.0:
            warning = (
                f'Bất khả thi FEFO: L_eff={eff_lead:.2f}N >= trần H_max={max_cover_days:.1f}N '
                f'(hạn {int(shelf)}N, trần {int(round(cap_ratio * 100))}%). Cần rút ngắn thời gian giao hàng < {max_cover_days - 1.0:.1f}N.'
            )
        else:
            warning = (
                f'Chu kỳ rà soát R={eff_review:.1f}N vượt giới hạn khả thi R_max={int(floor(max_allowed_review))}N '
                f'với H_max={max_cover_days:.1f}N và L_eff={eff_lead:.2f}N.'
            )

    horizon_days = min(eff_lead + eff_review, max_cover_days)
    return dict(
        shelf_tier=tier,
        shelf_life_days=int(shelf),
        eff_lead_days=round(eff_lead, 2),
        sigma_lead_days=round(sigma_lead, 2),
        max_cover_days=round(max_cover_days, 2),
        effective_review_days=round(eff_review, 2),
        horizon_days=round(horizon_days, 2),
        fefo_feasible=bool(feasible),
        feasibility_warning=warning,
        max_allowed_review_days=round(max_allowed_review, 2),
    )


def newsvendor_order_quantity(
    daily_rate,
    available,
    incoming,
    purchase_multiple,
    demand_mult=1.0,
    lead_days=5,
    review_days=None,
    demand_std=None,
    unit_price=None,
    unit_cost=None,
    shelf_life_days=None,
    holding_rate_annual=0.20,
    expiring_waste_units=0,
    supplier_late_pct=0.0,
    fefo_cap_ratio=0.65,
    auto_tier_review=True,
    strict_feasibility=False,
):
    """Compute perishable Newsvendor safety-stock order quantity with shelf-life-tiered FEFO feasibility."""
    rate = max(0.0, float(daily_rate))
    pack = max(1, int(purchase_multiple))
    usable_avail = max(0, int(available) - max(0, int(expiring_waste_units or 0)))
    inv_pos = usable_avail + int(incoming)
    pol = resolve_fefo_cycle_policy(
        shelf_life_days=shelf_life_days,
        lead_days=lead_days,
        review_days=review_days,
        supplier_late_pct=supplier_late_pct,
        fefo_cap_ratio=fefo_cap_ratio,
        auto_tier=auto_tier_review,
    )
    if strict_feasibility and not pol['fefo_feasible']:
        raise ValueError(pol['feasibility_warning'] or 'Cấu hình trần FEFO không khả thi (H_max < L_eff + R).')
    shelf = float(shelf_life_days) if (shelf_life_days is not None and float(shelf_life_days) > 0) else None
    eff_lead = pol['eff_lead_days']
    sigma_lead = pol['sigma_lead_days']
    max_cover_days = pol['max_cover_days']
    horizon_days = pol['horizon_days']
    mean_daily = rate * float(demand_mult)
    if (
        unit_price is not None and unit_cost is not None
        and float(unit_price) > float(unit_cost) > 0
        and demand_std is not None and float(demand_std) > 0
    ):
        price = float(unit_price)
        cost = float(unit_cost)
        underage = max(1e-6, price - cost)
        hold_cost = cost * float(holding_rate_annual) * (horizon_days / 365.0)
        expiry_cost = (cost * horizon_days / max(1.0, shelf)) if shelf else 0.0
        overage = max(1e-6, hold_cost + expiry_cost)
        p_star = min(0.975, max(0.50, underage / (underage + overage)))
        z = NormalDist().inv_cdf(p_star)
        combined_std = sqrt(horizon_days * (float(demand_std) ** 2) + (mean_daily ** 2) * (sigma_lead ** 2))
        target_level = ceil(mean_daily * horizon_days + z * combined_std)
        if shelf:
            # Strict FEFO shelf-life cap bound on target order-up-to level
            max_perishable = ceil(mean_daily * max_cover_days)
            target_level = min(target_level, max_perishable)
    else:
        base_cover = ceil(eff_lead + pol['effective_review_days'])
        target_cover = min(base_cover, int(round(max_cover_days))) if shelf else base_cover
        target_level = ceil(mean_daily * target_cover)
    need = max(0, target_level - inv_pos)
    return ceil(need / pack) * pack


def build(data, evaluation_cutoff=_AUTO_CUTOFF):
    # Only complete days enter training, even if the checkpoint is mid-day.
    end=date.fromisoformat(data['as_of'][:10])-timedelta(days=1)
    start=date.fromisoformat(data['start_date'])
    history=series(data['daily'],'net_sales',start,end)
    if evaluation_cutoff is _AUTO_CUTOFF:
        evaluation_cutoff=locked_evaluation_end()
    elif evaluation_cutoff is not None and not isinstance(evaluation_cutoff,date):
        evaluation_cutoff=date.fromisoformat(str(evaluation_cutoff)[:10])
    eval_end=min(end,evaluation_cutoff) if evaluation_cutoff else end
    eval_count=max(0,min(len(history),(eval_end-start).days+1))
    evaluation_history=history[:eval_count]
    future=[end+timedelta(days=i) for i in range(1,29)]
    revenue_model=evaluate(evaluation_history, nonnegative=False)
    units_model=evaluate(series(data.get('daily_units',[]),'units',start,eval_end))
    values=forecast_evaluated(history,future,revenue_model,nonnegative=False)
    unit_history=series(data.get('daily_units',[]),'units',start,end)
    units=forecast_evaluated(unit_history,future,units_model,nonnegative=True)
    metrics=revenue_model['metrics']
    metrics['evaluation_cutoff']=str(eval_end)
    spread=revenue_model['spread']
    lead_spreads=revenue_model['lead_spreads']
    lead_low_spreads=revenue_model.get('lead_low_spreads') or lead_spreads
    lead_high_spreads=revenue_model.get('lead_high_spreads') or lead_spreads
    if len(lead_spreads) != len(values):
        lead_spreads=[spread]*len(values)
    if len(lead_low_spreads) != len(values):
        lead_low_spreads=lead_spreads
    if len(lead_high_spreads) != len(values):
        lead_high_spreads=lead_spreads
    sales=[dict(day=str(d),forecast=round(v),forecast_units=round(u),
                interval_half_width=round(width) if width is not None else None,
                low=round(v-width) if width is not None else None,
                high=round(v+width) if width is not None else None,
                asymmetric_low=round(max(0.0, v-lo_w)) if lo_w is not None else None,
                asymmetric_high=round(v+hi_w) if hi_w is not None else None)
           for d,v,u,width,lo_w,hi_w in zip(future,values,units,lead_spreads,lead_low_spreads,lead_high_spreads)]
    exposure=max(1,min(28,len(history)))
    trailing_28_rev=sum(v for _,v in history[-28:]) if history else 0.0
    forecast_28_rev=sum(values) if values else 0.0
    chain_mult=max(0.8,min(1.3,forecast_28_rev/trailing_28_rev)) if trailing_28_rev>0 and forecast_28_rev>0 else 1.0
    sup_late_map = {}
    for sup in data.get('suppliers') or []:
        sname = sup.get('name')
        if not sname:
            continue
        comp = int(sup.get('completed_lines') or 0)
        late = int(sup.get('late_completed_lines') or 0)
        sup_late_map[sname] = round(late * 100.0 / comp, 1) if comp > 0 else float(sup.get('late_rate_pct') or 0.0)
    reorder=[]
    for row in data['inventory']:
        rate=float(row['sold_28d'])/exposure
        shelf_life=row.get('shelf_life_days')
        pack=int(row['purchase_multiple'])
        sup_name = row.get('supplier_name')
        sup_late_pct = sup_late_map.get(sup_name, 0.0) if sup_name else 0.0
        # Blend local SKU-store 7d/28d momentum with chain seasonal trend when available
        if row.get('sold_7d') is not None and exposure >= 14 and rate > 0:
            rate_7d = float(row['sold_7d']) / 7.0
            local_ratio = max(0.75, min(1.35, rate_7d / rate))
            sku_mult = max(0.80, min(1.30, 0.60 * local_ratio + 0.40 * chain_mult))
        else:
            sku_mult = chain_mult
        exp_waste = estimate_expiring_waste(
            rate,
            sku_mult,
            expired_qty=row.get('expired_qty', 0),
            exp_3d_qty=row.get('exp_3d_qty', 0),
            exp_7d_qty=row.get('exp_7d_qty', 0),
        )
        unit_cost = row.get('unit_cost')
        unit_price = row.get('unit_price')
        demand_std = row.get('demand_std')
        is_nv = bool(
            unit_price is not None and unit_cost is not None
            and float(unit_price) > float(unit_cost) > 0
            and demand_std is not None and float(demand_std) > 0
        )
        fefo_policy = resolve_fefo_cycle_policy(
            shelf_life_days=shelf_life,
            lead_days=5.0,
            review_days=None,
            supplier_late_pct=sup_late_pct,
            fefo_cap_ratio=0.65,
            auto_tier=True,
        )
        suggested = newsvendor_order_quantity(
            rate,
            row['available'],
            row['incoming'],
            pack,
            demand_mult=sku_mult,
            lead_days=5.0,
            review_days=fefo_policy['effective_review_days'],
            demand_std=demand_std,
            unit_price=unit_price,
            unit_cost=unit_cost,
            shelf_life_days=shelf_life,
            expiring_waste_units=exp_waste,
            supplier_late_pct=sup_late_pct,
            auto_tier_review=True,
        )
        usable_avail = max(0, int(row['available']) - exp_waste)
        est_cost = round(suggested * float(unit_cost)) if (unit_cost is not None and float(unit_cost) > 0) else None
        eff_days = (usable_avail + float(row['incoming'])) / rate if rate > 0 else None
        if suggested <= 0:
            po_priority = '4. Đủ tồn / Trần FEFO'
            prio_rank = 4
        elif usable_avail <= 0 and float(row['incoming']) <= 0:
            po_priority = '1. Khẩn cấp — Hết hàng'
            prio_rank = 0
        elif eff_days is not None and eff_days <= 3.5:
            po_priority = '1. Khẩn cấp (≤ 3,5 ngày)'
            prio_rank = 1
        elif eff_days is not None and eff_days <= 7.0:
            po_priority = '2. Ưu tiên (≤ 7 ngày)'
            prio_rank = 2
        else:
            po_priority = '3. Bổ sung định kỳ'
            prio_rank = 3
        item = dict(
            store=row['store'],
            product=row['product'],
            daily_units=round(rate, 2),
            cover_days=round(float(usable_avail)/rate, 1) if rate else None,
            suggested_units=suggested,
            available=row['available'],
            incoming=row['incoming'],
            po_priority=po_priority,
            _prio_rank=prio_rank,
        )
        if shelf_life is not None:
            item['shelf_life_days'] = int(shelf_life)
        if exp_waste > 0:
            item['expiring_waste_units'] = int(exp_waste)
        if unit_cost is not None:
            item['unit_cost'] = round(float(unit_cost))
        if est_cost is not None:
            item['estimated_po_cost'] = est_cost
        if sup_name:
            item['supplier_name'] = sup_name
            if sup_name in sup_late_map:
                item['supplier_late_pct'] = sup_late_pct
        item['policy_mode'] = 'Newsvendor + Trần FEFO' if is_nv else ('Trần FEFO' if shelf_life else 'Mục tiêu 21 ngày')
        item['shelf_tier'] = fefo_policy['shelf_tier']
        item['review_days_policy'] = fefo_policy['effective_review_days']
        item['fefo_max_cover_days'] = fefo_policy['max_cover_days']
        item['fefo_feasible'] = fefo_policy['fefo_feasible']
        if fefo_policy['feasibility_warning']:
            item['feasibility_warning'] = fefo_policy['feasibility_warning']
        reorder.append(item)
    liquid=data['liquidity'][0]
    opening=float(liquid['bank'])+float(liquid['till_cash'])
    cash_in=series(data['cash_daily'],'inflow',start,end)
    cash_out=series(data['cash_daily'],'outflow',start,end)
    # Opening balance already includes the partial checkpoint day. Start cash
    # planning tomorrow to avoid counting that day's receipts/payments twice.
    days=[end+timedelta(days=i) for i in range(2,93)]
    in_model=evaluate(cash_in, horizon=91)
    out_model=evaluate(cash_out, horizon=91)
    ins=forecast_evaluated(cash_in,days,in_model,nonnegative=True)
    outs=forecast_evaluated(cash_out,days,out_model,nonnegative=True)
    trend=opening; stressed=opening; contractual=opening; weeks=[]
    for w in range(13):
        week=days[w*7:(w+1)*7]
        incoming=outgoing=0
        for row in data['obligations']:
            due=date.fromisoformat(str(row['due_at'])[:10])
            if week[0]<=due<=week[-1] or (w==0 and due<week[0]):
                amount=float(row['outstanding'])
                incoming+=max(0,-amount);outgoing+=max(0,amount)
        contractual+=incoming-outgoing
        ti=sum(ins[w*7:(w+1)*7]);to=sum(outs[w*7:(w+1)*7])
        trend+=ti-to
        stressed+=ti*.7-max(to*1.15,outgoing)
        weeks.append(dict(week=w+1,ending=str(week[-1]),known_in=incoming,known_out=outgoing,
            known_balance=round(contractual),trend_balance=round(trend),stress_balance=round(stressed)))
    models={name:{k:v for k,v in model.items()
                  if k not in ('values','days','spread','spread_by_week','lead_spreads','lead_low_spreads','lead_high_spreads','ensemble_weights')}
            for name,model in [('revenue',revenue_model),('units',units_model),('cash_in',in_model),('cash_out',out_model)]}
    reorder_sorted = sorted(
        reorder,
        key=lambda r: (
            r.get('_prio_rank', 9),
            -float(r.get('estimated_po_cost') if r.get('estimated_po_cost') is not None else r['suggested_units']),
            -r['suggested_units'],
        ),
    )
    for r in reorder_sorted:
        r.pop('_prio_rank', None)
    return dict(sales=sales,metrics=metrics,models=models,replenishment=reorder_sorted,
        cash=weeks,notes=[
        'Chín mô hình thống kê (lặp tuần trước, trung bình theo thứ, trung bình có trọng số, xu hướng theo thứ có giảm dần, Holt-Winters giảm dần, thứ theo mùa vụ năm, Auto-ETS cộng/nhân giảm dần, Croston-SBA, lai ngày trong tháng) và tổ hợp thích nghi theo nghịch đảo bình phương MAE validation. Chọn trên tối đa 5 cửa sổ quá khứ, đánh giá riêng trên giai đoạn cuối chưa dùng để chọn mô hình.',
        'Doanh thu và lượng bán: dự báo 28 ngày. Thu và chi: kiểm định 91 ngày. MAE/RMSE theo đơn vị chỉ tiêu; WAPE càng thấp càng tốt. Dải doanh thu theo từng tuần chân trời dùng residual walk-forward validation; độ bao phủ holdout được báo cáo riêng, chỉ là kết quả thực nghiệm, không phải bảo đảm.',
        'Lượng bán là lượng đã giao, không phải nhu cầu chưa bị giới hạn bởi thiếu hàng. Gợi ý nhập áp dụng công thức Newsvendor có kiểm soát trần hạn dùng FEFO (tối đa 65% vòng đời sản phẩm), kết hợp xu hướng cục bộ 7/28 ngày của từng SKU–cửa hàng và khấu trừ lượng tồn sắp hết hạn không kịp bán; mặc định an toàn khi thiếu tham số chi phí là 21 ngày.',
        'Ba kịch bản tiền độc lập: nghĩa vụ đã biết (chỉ tính AR/AP trên sổ, giả định không phát sinh bán mới), ngoại suy lịch sử, và kịch bản căng thẳng (kinh doanh tiếp diễn nhưng giảm thu 30%, tăng chi 15% và chi tối thiểu bằng nghĩa vụ phải trả đến hạn từng tuần). Không cộng nghĩa vụ vào ngoại suy.',
        'Chỉ huấn luyện trên ngày hoàn chỉnh. Kế hoạch tiền bắt đầu ngày sau checkpoint; bỏ qua phần còn lại của ngày checkpoint vì số dư mở đầu đã gồm giao dịch trong ngày. Nghĩa vụ còn tồn đến trước kế hoạch được đưa vào tuần đầu.'])
