"""Executive Vietnamese narrative, KPI scorecard, chart recommendation, and HITL confirmation builder.

Turns raw Text-to-SQL plans and PostgreSQL query results into:
- Clear plain-Vietnamese question-understanding summaries before execution (2-step HITL confirmation).
- Rich, executive-friendly natural-language summaries, KPI cards, and derived business insights.
- Smart default chart-type recommendations (`line`, `hbar`, `vbar`, `donut`, `stacked`, `kpi`).
"""

from __future__ import annotations

import math
import re
from typing import Any

import sqlglot
from sqlglot import exp

from vn_text2sql.schema_catalog import SchemaCatalog

TABLE_VI_NAMES: dict[str, str] = {
    "dashboard_cache.daily_retail": "Tổng hợp bán lẻ theo ngày & cửa hàng",
    "dashboard_cache.daily_products": "Doanh thu & giá vốn theo sản phẩm mỗi ngày",
    "dashboard_cache.daily_cash": "Dòng tiền thu chi theo ngày",
    "dashboard_cache.daily_account_activity": "Biến động tài khoản kế toán theo ngày",
    "analytics.retail_daily": "Phân tích bán lẻ theo ngày (Analytics)",
    "analytics.profit_loss": "Báo cáo Kết quả kinh doanh (P&L)",
    "analytics.balance_sheet": "Bảng Cân đối kế toán",
    "analytics.liquidity": "Chỉ số thanh khoản & tiền mặt",
    "analytics.cash_flow": "Báo cáo Lưu chuyển tiền tệ",
    "analytics.customer_activity": "Hoạt động & chi tiêu khách hàng",
    "analytics.known_obligations": "Nghĩa vụ tài chính đã biết",
    "accounting.accounts": "Hệ thống tài khoản kế toán",
    "accounting.balance_cache": "Số dư tài khoản hiện tại",
    "accounting.trial_balance": "Bảng cân đối số phát sinh",
    "accounting.assets": "Danh mục tài sản cố định",
    "accounting.depreciation": "Khấu hao tài sản cố định",
    "finance.expenses": "Chi phí hoạt động",
    "finance.receipts": "Phiếu thu tiền",
    "finance.payables": "Công nợ phải trả nhà cung cấp (AP)",
    "finance.receivables": "Công nợ phải thu khách hàng (AR)",
    "finance.refunds": "Hoàn tiền cho khách hàng",
    "finance.tax_settlements": "Quyết toán thuế GTGT / TNDN",
    "inventory.balances": "Tồn kho hiện tại theo kho & sản phẩm",
    "inventory.lots": "Danh sách lô hàng & hạn sử dụng (FEFO)",
    "inventory.warehouses": "Danh mục kho hàng",
    "master.stores": "Danh mục cửa hàng / chi nhánh",
    "master.categories": "Danh mục ngành hàng",
    "master.products": "Danh mục sản phẩm",
    "master.product_policies": "Chính sách sản phẩm & hạn sử dụng",
    "master.customers": "Danh mục khách hàng",
    "master.customer_profiles": "Hồ sơ & ngày gia nhập khách hàng",
    "master.suppliers": "Danh mục nhà cung cấp",
    "hr.employees": "Danh sách nhân sự (đã ẩn lương & SĐT)",
    "procurement.purchase_orders": "Đơn đặt mua hàng (PO)",
    "procurement.goods_receipts": "Phiếu nhập kho",
    "procurement.supplier_invoices": "Hóa đơn nhà cung cấp",
    "sales.orders": "Đơn bán hàng",
    "sales.order_items": "Chi tiết dòng đơn hàng",
    "sales.invoices": "Hóa đơn bán hàng",
    "sales.invoice_items": "Chi tiết dòng hóa đơn",
    "sales.returns": "Đơn trả hàng / hoàn trả",
    "sales.lost_demand": "Nhu cầu bị mất do thiếu hàng",
    "sales.customer_loyalty": "Điểm & hạng thành viên khách hàng",
    "simulation.events": "Mốc thời gian phát sinh chứng từ",
}

INTENT_VI_MAP: dict[str, str] = {
    "rank_entities": "Xếp hạng & tìm nhóm nổi bật (Top N)",
    "top_per_group_window": "Xếp hạng Top N trong từng nhóm / cửa hàng",
    "time_series": "Phân tích xu hướng biến động theo thời gian",
    "aggregate_metric": "Tổng hợp & so sánh chỉ số kinh doanh",
    "aggregate_by_group": "Tổng hợp & so sánh theo từng nhóm",
    "aggregate_total": "Tính tổng hợp chỉ số kinh doanh",
    "compare_groups": "So sánh chỉ số giữa các nhóm",
    "count_entities": "Đếm số lượng thực thể / bản ghi",
    "lookup_entity": "Tra cứu thông tin thực thể cụ thể",
    "list_records": "Liệt kê / kiểm tra các bản ghi thỏa mãn điều kiện",
    "compare_periods": "So sánh chênh lệch giữa các kỳ",
    "unknown": "Phân tích dữ liệu bán lẻ",
}

EXTRA_COLUMN_LABELS_VI: dict[str, str] = {
    "account_code": "Mã tài khoản",
    "code": "Mã",
    "balance": "Số dư",
    "joined_on": "Ngày gia nhập",
    "shelf_life_days": "Hạn sử dụng (ngày)",
    "tax": "Tiền thuế",
    "net": "Giá trị thuần",
    "amount": "Tổng tiền",
    "due_at": "Hạn thanh toán",
    "status": "Trạng thái",
    "customer_id": "Mã khách hàng",
    "product_id": "Mã sản phẩm",
    "store_id": "Mã cửa hàng",
    "supplier_id": "Mã nhà cung cấp",
    "order_id": "Mã đơn hàng",
    "invoice_id": "Mã hóa đơn",
    "offset_amount": "Thuế khấu trừ",
    "paid": "Số tiền đã nộp",
    "useful_months": "Số tháng khấu hao",
    "cost": "Giá vốn / Nguyên giá",
    "total": "Tổng giá trị",
    "outstanding": "Còn phải thu / trả",
    "reserved": "Đang giữ chỗ",
    "kind": "Loại tài khoản",
    "segment": "Phân khúc",
    "return_net": "Giá trị trả hàng",
    "return_qty": "SL trả hàng",
    "net_revenue": "Doanh thu thuần",
    "total_revenue": "Tổng doanh thu",
    "revenue": "Doanh thu",
    "total_employees": "Tổng nhân viên",
    "product_categories": "Số ngành hàng",
    "supplier_count": "Số nhà cung cấp",
    "customer_count": "Số khách hàng",
    "product_count": "Số sản phẩm",
    "lot_count": "Số lô hàng",
    "po_lines": "Số dòng đơn mua (PO)",
    "day_of_week": "Thứ trong tuần",
    "avg_invoice_value": "Giá trị hóa đơn TB",
    "estimated_loss": "Giá trị ước tính",
}

_COUNT_RE = re.compile(
    r"(_count|_cnt|_orders|_employees|_customers|_products|_items|_lines|_units|_qty|_lots|_days|_months|_visits|employees|orders|invoices|visits|purchases|entries)$",
    re.I,
)
_MONEY_RE = re.compile(
    r"sales|revenue|profit|cogs|cost|amount|cash|balance|value|outstanding|overdue|"
    r"return_net|expenses|opex|depreciation|fees|bad_debt|loss|recovery|clv|po_cost|"
    r"ebitda|working_capital|inflow|outflow|paid|tax|net$|avg_order_value|avg_invoice_value|price|spend",
    re.I,
)
_PCT_RE = re.compile(r"(_pct|_rate|margin|ratio|share|growth)$", re.I)
_ID_RE = re.compile(r"^(id|.*_id|line_no|year|nam|yr|fiscal_year|quarter|quy|month_num|hour_of_day|day_of_week|rn|rank)$", re.I)
_TEMPORAL_COLS = frozenset({"day", "month", "date", "week", "quarter", "year", "period", "ending", "occurred_at"})


def _fmt_date_vi(iso_str: str | None) -> str:
    s = str(iso_str or "").strip()
    m = re.match(r"^(\d{4})-(\d{2})-(\d{2})", s)
    if m:
        return f"{m.group(3)}/{m.group(2)}/{m.group(1)}"
    m2 = re.match(r"^(\d{4})-(\d{2})$", s)
    if m2:
        return f"Tháng {m2.group(2)}/{m2.group(1)}"
    return s


def _clean_time_phrase_vi(raw: str | None) -> str:
    s = str(raw or "").strip()
    if not s:
        return ""
    s = re.sub(r"\bthang\b", "Tháng", s, flags=re.I)
    s = re.sub(r"\bquy\b", "Quý", s, flags=re.I)
    s = re.sub(r"\bnam\b", "Năm", s, flags=re.I)
    s = re.sub(r"\bngay\b", "Ngày", s, flags=re.I)
    s = re.sub(r"\btu dau\b", "từ đầu", s, flags=re.I)
    s = re.sub(r"\btro di\b", "trở đi", s, flags=re.I)
    return s[0].upper() + s[1:] if s else ""


def _fmt_pct_vi(val: float, digits: int = 1) -> str:
    return f"{val:.{digits}f}%".replace(".", ",")


_DOW_VI = {0: "Chủ nhật", 1: "Thứ 2", 2: "Thứ 3", 3: "Thứ 4", 4: "Thứ 5", 5: "Thứ 6", 6: "Thứ 7"}


def _friendly_entity_label(raw: Any, col: str = "") -> str:
    s = str(raw or "").strip()
    if col.lower() == "day_of_week":
        try:
            return _DOW_VI.get(int(float(s)), s)
        except Exception:
            return s
    if col.lower() in _TEMPORAL_COLS:
        return _fmt_date_vi(s)
    m_pur = re.match(r"^receipt:purchase:(\d{4})-(\d{2})-(\d{2}):(\d+):(\d+):", s)
    if m_pur:
        return f"Lô nhập {m_pur.group(3)}/{m_pur.group(2)} (Kho {m_pur.group(4)} · SP {m_pur.group(5)})"
    m_ret = re.match(r"^return:delivery:order:(\d{4})-(\d{2})-(\d{2}):(\d+):", s)
    if m_ret:
        return f"Lô hoàn {m_ret.group(3)}/{m_ret.group(2)} (Đơn #{m_ret.group(4)})"
    return s


def fmt_number_vi(val: float, col: str = "") -> str:
    if not isinstance(val, (int, float)) or not math.isfinite(val):
        return "—"
    if _PCT_RE.search(col):
        return f"{val:,.2f}%".replace(",", "X").replace(".", ",").replace("X", ".")
    if _MONEY_RE.search(col) and not _COUNT_RE.search(col):
        abs_v = abs(val)
        if abs_v >= 1e9:
            return f"{val / 1e9:,.2f} tỷ VND".replace(",", "X").replace(".", ",").replace("X", ".")
        if abs_v >= 1e6:
            return f"{val / 1e6:,.2f} triệu VND".replace(",", "X").replace(".", ",").replace("X", ".")
        return f"{val:,.0f} VND".replace(",", ".")
    if abs(val - round(val)) < 1e-6:
        return f"{int(round(val)):,}".replace(",", ".")
    return f"{val:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def _extract_sql_facts(sql: str | None, dialect: str = "postgres") -> dict[str, Any]:
    """Extract clean structural facts from SQL via SQLGlot AST for human-readable confirmation."""
    facts: dict[str, Any] = {
        "tables": [],
        "columns": [],
        "limit": None,
        "has_group_by": False,
        "has_order_by": False,
        "has_window": False,
        "has_agg": False,
        "dates": [],
    }
    if not sql or not str(sql).strip():
        return facts
    try:
        tree = sqlglot.parse_one(str(sql).strip().rstrip(";"), read=dialect)
    except Exception:
        return facts

    ctes = {str(c.alias).lower() for c in tree.find_all(exp.CTE) if c.alias}
    for t in tree.find_all(exp.Table):
        tn = f"{t.db}.{t.name}".lower() if t.db else str(t.name).lower()
        if (t.db or tn not in ctes) and tn and tn not in facts["tables"]:
            facts["tables"].append(tn)

    top = tree if isinstance(tree, exp.Select) else tree.find(exp.Select)
    if top is not None:
        for proj in top.expressions:
            alias = proj.alias_or_name
            if alias:
                facts["columns"].append(alias)

    lim = tree.find(exp.Limit)
    if lim is not None and lim.expression is not None:
        try:
            facts["limit"] = int(str(lim.expression.this))
        except Exception:
            pass
    facts["has_group_by"] = tree.find(exp.Group) is not None
    facts["has_order_by"] = tree.find(exp.Order) is not None
    facts["has_window"] = tree.find(exp.Window) is not None
    facts["has_agg"] = tree.find((exp.Sum, exp.Avg, exp.Count, exp.Min, exp.Max)) is not None
    dates = sorted(set(re.findall(r"\b(20\d{2}-\d{2}-\d{2})\b", sql)))
    facts["dates"] = dates
    return facts


def build_understanding_summary(
    *,
    question: str,
    effective_question: str,
    sql: str | None,
    catalog: SchemaCatalog,
    query_plan: dict[str, Any] | None = None,
    referenced_tables: list[str] | None = None,
    glossary_terms: list[str] | None = None,
    value_hints: list[str] | None = None,
    ast_valid: bool = True,
    semantic_valid: bool = True,
    repair_attempts: int = 0,
    column_labels: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Produce a clear, non-technical Vietnamese explanation of how the system understood the query."""
    facts = _extract_sql_facts(sql, dialect=catalog.dialect)
    plan = query_plan or {}
    tables = list(referenced_tables or facts["tables"])
    labels = {**EXTRA_COLUMN_LABELS_VI, **(column_labels or {})}

    # 1. Intent
    raw_intent = str(plan.get("intent") or "")
    if not raw_intent:
        if facts["has_window"]:
            raw_intent = "top_per_group_window"
        elif facts["limit"] and facts["has_order_by"]:
            raw_intent = "rank_entities"
        elif any(c.lower() in _TEMPORAL_COLS for c in facts["columns"]):
            raw_intent = "time_series"
        elif facts["has_group_by"]:
            raw_intent = "aggregate_by_group"
        elif facts["has_agg"]:
            raw_intent = "aggregate_total"
        else:
            raw_intent = "list_records"
    intent_label = INTENT_VI_MAP.get(raw_intent, INTENT_VI_MAP["unknown"])
    if facts["limit"] and raw_intent == "rank_entities":
        intent_label = f"Xếp hạng Top {facts['limit']} nổi bật"

    # 2. Metric / KPI
    metric_parts: list[str] = []
    if glossary_terms:
        metric_parts.extend(str(t) for t in glossary_terms[:3])
    elif plan.get("metric"):
        metric_parts.append(str(plan["metric"]).replace("_", " "))
    metric_vi = ", ".join(dict.fromkeys(metric_parts)) if metric_parts else "Truy vấn theo cột chỉ tiêu trong câu hỏi"
    if plan.get("metric_formula"):
        metric_vi += f" ({plan['metric_formula']})"

    # 3. Time scope + data-coverage check
    start_cov = str(getattr(catalog, "start_date", "2022-01-01"))[:10]
    end_cov = str(getattr(catalog, "as_of", "2026-12-16"))[:10]
    data_cov_vi = f"{_fmt_date_vi(start_cov)} – {_fmt_date_vi(end_cov)}"
    out_of_cov_warning = ""
    tf = plan.get("time_filter") or {}
    if tf.get("start_date"):
        s_d = str(tf["start_date"])[:10]
        e_d = str(tf.get("end_date_exclusive") or "")[:10]
        raw_p = _clean_time_phrase_vi(tf.get("raw_phrase"))
        range_txt = f"từ {_fmt_date_vi(s_d)}" + (f" đến trước {_fmt_date_vi(e_d)}" if e_d else " trở đi")
        time_scope_vi = f"{raw_p} ({range_txt})" if raw_p else range_txt
        if s_d > end_cov or (e_d and e_d <= start_cov):
            out_of_cov_warning = (
                f"Mốc thời gian yêu cầu nằm ngoài phạm vi dữ liệu hiện có ({data_cov_vi}); "
                "hệ thống vẫn thực thi truy vấn đúng điều kiện và trả 0 dòng hợp lệ nếu không có bản ghi."
            )
    elif facts["dates"]:
        if len(facts["dates"]) >= 2:
            time_scope_vi = f"Từ {_fmt_date_vi(facts['dates'][0])} đến {_fmt_date_vi(facts['dates'][-1])}"
        else:
            time_scope_vi = f"Mốc {_fmt_date_vi(facts['dates'][0])}"
        if facts["dates"][0] > end_cov or facts["dates"][-1] < start_cov:
            out_of_cov_warning = (
                f"Mốc lọc nằm ngoài phạm vi dữ liệu hiện có ({data_cov_vi}); "
                "truy vấn sẽ kiểm tra thực tế trên CSDL và trả 0 dòng nếu không phát sinh bản ghi."
            )
    else:
        time_scope_vi = f"Toàn bộ dữ liệu hiện tại (cập nhật tới {_fmt_date_vi(end_cov)})"

    # 4. Filters
    filters_vi: list[str] = []
    for fl in (plan.get("filters") or []):
        f_col = labels.get(str(fl.get("field") or ""), str(fl.get("field") or ""))
        filters_vi.append(f"{f_col} {fl.get('operator', '=')} {fl.get('value')}")
    if not filters_vi and value_hints:
        filters_vi.extend(str(v) for v in value_hints[:4])
    filters_str = " · ".join(dict.fromkeys(filters_vi)) if filters_vi else "Không có bộ lọc bổ sung ngoài câu hỏi"

    # 5. Friendly tables
    tables_vi = [
        f"{TABLE_VI_NAMES.get(t, t)} ({t})" if t in TABLE_VI_NAMES else t
        for t in tables[:4]
    ]
    tables_short = ", ".join(TABLE_VI_NAMES.get(t, t) for t in tables[:3]) if tables else "CSDL bán lẻ twin"

    # 6. Output preview
    out_cols = [labels.get(c, c) for c in facts["columns"][:5]]
    out_preview = (
        f"Hiển thị {', '.join(out_cols)}"
        + (f" (tối đa {facts['limit']} dòng)" if facts["limit"] else " (tối đa 100 dòng)")
        if out_cols
        else "Bảng số liệu & biểu đồ tóm tắt (tối đa 100 dòng)"
    )

    # 7. Plain-Vietnamese 1-2 sentence confirmation
    plain_summary = (
        f"Hệ thống hiểu bạn muốn **{intent_label.lower()}** dựa trên nguồn **{tables_short}**, "
        f"phạm vi thời gian **{time_scope_vi}**."
    )
    if out_of_cov_warning:
        plain_summary += f" Lưu ý: {out_of_cov_warning}"

    safety_checks = [
        {"label": "Chỉ đọc (SELECT)", "ok": bool(ast_valid), "detail": "Tuyệt đối không sửa/xóa dữ liệu"},
        {"label": "Ẩn PII & Bảng lương", "ok": bool(ast_valid), "detail": "Khóa 17/17 đối tượng cấm ở PostgreSQL"},
        {"label": "Kiểm định AST & EXPLAIN", "ok": bool(ast_valid and semantic_valid), "detail": f"Tự sửa: {repair_attempts} vòng"},
        {"label": "Giới hạn an toàn", "ok": True, "detail": "Tối đa 100 dòng · Timeout 15 giây"},
    ]

    return {
        "question_raw": question,
        "effective_question": effective_question,
        "intent_label_vi": intent_label,
        "metric_vi": metric_vi,
        "time_scope_vi": time_scope_vi,
        "filters_vi": filters_str,
        "tables_vi": tables_vi,
        "output_preview_vi": out_preview,
        "data_coverage_vi": data_cov_vi,
        "out_of_coverage_warning": out_of_cov_warning,
        "plain_summary_vi": plain_summary,
        "safety_checks": safety_checks,
    }


def build_rich_narrative(
    *,
    rows: list[dict[str, Any]],
    columns: list[str],
    question: str,
    column_labels: dict[str, str],
    as_of: str = "2026-12-16",
    start_date: str = "2022-01-01",
    existing_answer: str = "",
) -> dict[str, Any]:
    """Build executive Vietnamese headline, bullet insights, KPI cards, and smart chart recommendation."""
    labels = {**EXTRA_COLUMN_LABELS_VI, **(column_labels or {})}
    cov_txt = f"{_fmt_date_vi(start_date)} – {_fmt_date_vi(as_of)}"
    cols = list(columns or (list(rows[0].keys()) if rows and isinstance(rows[0], dict) else []))

    if not rows:
        headline = existing_answer or f"Không tìm thấy bản ghi nào thỏa mãn điều kiện (0 dòng)."
        highlights = [
            f"Truy vấn đã thực thi hợp lệ trên PostgreSQL và trả về đúng 0 dòng (không bịa số liệu).",
            f"Phạm vi dữ liệu hiện có trong hệ thống: {cov_txt}.",
            "Bạn có thể điều chỉnh lại khoảng thời gian (ví dụ tháng 10–12/2026) hoặc mở rộng điều kiện lọc nếu cần.",
        ]
        return {
            "headline": headline,
            "highlights": highlights,
            "kpi_cards": [
                {"label": "Số bản ghi", "value": "0 dòng", "sub": "Kết quả rỗng hợp lệ", "tone": "warn"},
                {"label": "Phạm vi dữ liệu", "value": cov_txt, "sub": "Chế độ chỉ đọc", "tone": "muted"},
            ],
            "recommended_chart": "none",
            "caveat_vi": f"Phạm vi dữ liệu: {cov_txt} · Chế độ chỉ đọc (Read-Only).",
            "narrative_vi": headline + "\n• " + "\n• ".join(highlights),
        }

    num_cols = [
        c for c in cols
        if not _ID_RE.search(c)
        and any(isinstance(r.get(c), (int, float)) and not isinstance(r.get(c), bool) for r in rows)
    ]
    dim_cols = [c for c in cols if c not in num_cols]
    primary_dim = "day_of_week" if "day_of_week" in cols else (dim_cols[0] if dim_cols else None)
    money_nums = [c for c in num_cols if _MONEY_RE.search(c) and not _COUNT_RE.search(c)]
    if "shelf_life_days" in num_cols:
        primary_num = "shelf_life_days"
    else:
        primary_num = money_nums[0] if money_nums else (num_cols[0] if num_cols else None)
    is_temporal = bool(primary_dim and primary_dim.lower() in _TEMPORAL_COLS)

    # Case A: Single-row KPI / summary lookup
    if len(rows) == 1:
        r0 = rows[0]
        kpi_cards: list[dict[str, str]] = []
        parts: list[str] = []
        for c in cols[:6]:
            v = r0.get(c)
            lbl = labels.get(c, c)
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                fv = fmt_number_vi(float(v), c)
                kpi_cards.append({"label": lbl, "value": fv, "sub": "Giá trị truy vấn", "tone": "ok"})
                parts.append(f"{lbl}: {fv}")
            elif v is not None and str(v).strip():
                fv = _fmt_date_vi(str(v)) if c.lower() in _TEMPORAL_COLS else str(v)
                kpi_cards.append({"label": lbl, "value": fv, "sub": "Định danh / Mốc", "tone": "info"})
                parts.append(f"{lbl}: {fv}")
        headline = "Kết quả tổng hợp: " + " · ".join(parts[:4]) + "." if parts else "Đã truy vấn thành công 1 bản ghi."
        highlights = [f"Truy vấn trả về đúng 1 bản ghi tổng hợp từ CSDL (mốc dữ liệu {_fmt_date_vi(as_of)})."]
        # Derived margin / net cash if applicable
        if "net_sales" in r0 and "gross_profit" in r0 and r0.get("net_sales"):
            try:
                mg = 100.0 * float(r0["gross_profit"]) / float(r0["net_sales"])
                highlights.append(f"Biên lợi nhuận gộp tương ứng đạt {_fmt_pct_vi(mg, 2)}.")
                kpi_cards.append({"label": "Biên LN gộp", "value": _fmt_pct_vi(mg, 2), "sub": "Tự tính từ kết quả", "tone": "info"})
            except Exception:
                pass
        elif "inflow" in r0 and "outflow" in r0 and r0.get("inflow") is not None and r0.get("outflow") is not None:
            try:
                nc = float(r0["inflow"]) - float(r0["outflow"])
                highlights.append(f"Dòng tiền ròng (Thu − Chi) đạt {fmt_number_vi(nc, 'net_cash')}.")
                kpi_cards.append({"label": "Dòng tiền ròng", "value": fmt_number_vi(nc, "net_cash"), "sub": "Thu − Chi", "tone": "ok" if nc >= 0 else "warn"})
            except Exception:
                pass
        return {
            "headline": headline,
            "highlights": highlights,
            "kpi_cards": kpi_cards[:6],
            "recommended_chart": "kpi",
            "caveat_vi": f"Mốc dữ liệu tới {_fmt_date_vi(as_of)} · Chế độ chỉ đọc.",
            "narrative_vi": headline + "\n• " + "\n• ".join(highlights),
        }

    # Case B: Multi-row results
    if not primary_num:
        headline = f"Tìm thấy {len(rows)} bản ghi phù hợp với câu hỏi."
        highlights = [
            f"Hiển thị đầy đủ {len(rows)} bản ghi và {len(cols)} trường thông tin chi tiết trong bảng bên dưới.",
            f"Bạn có thể tìm kiếm, sắp xếp theo từng cột hoặc xuất ra tệp CSV.",
        ]
        return {
            "headline": headline,
            "highlights": highlights,
            "kpi_cards": [
                {"label": "Tổng số bản ghi", "value": f"{len(rows)} dòng", "sub": f"{len(cols)} cột dữ liệu", "tone": "ok"},
                {"label": "Mốc cập nhật", "value": _fmt_date_vi(as_of), "sub": "PostgreSQL Read-Only", "tone": "info"},
            ],
            "recommended_chart": "none",
            "caveat_vi": f"Mốc dữ liệu tới {_fmt_date_vi(as_of)} · Chế độ chỉ đọc.",
            "narrative_vi": headline + "\n• " + "\n• ".join(highlights),
        }

    p_lbl = labels.get(primary_num, primary_num)
    is_non_additive = bool(_PCT_RE.search(primary_num) or re.search(r"(avg|mean|unit_price|unit_cost|days_to_expiry|shelf_life)", primary_num, re.I))
    pairs = [
        (r, float(r[primary_num]))
        for r in rows
        if isinstance(r.get(primary_num), (int, float)) and not isinstance(r.get(primary_num), bool) and math.isfinite(float(r[primary_num]))
    ]
    vals = [v for _, v in pairs]
    total_val = sum(vals)
    avg_val = total_val / len(vals) if vals else 0.0
    max_row, max_val = max(pairs, key=lambda x: x[1])
    min_row, min_val = min(pairs, key=lambda x: x[1])

    def _row_name(r: dict[str, Any]) -> str:
        if not primary_dim:
            return "Bản ghi"
        raw = r.get(primary_dim)
        if primary_dim.lower() in _TEMPORAL_COLS:
            return _fmt_date_vi(str(raw))
        if "store" in r and "channel" in r and primary_dim in ("store", "channel"):
            return f"{r['store']} · {r['channel']}"
        return _friendly_entity_label(raw, primary_dim)

    max_name = _row_name(max_row)
    min_name = _row_name(min_row)
    highlights: list[str] = []
    kpi_cards = [{"label": "Số dòng kết quả", "value": f"{len(rows)} dòng", "sub": f"Nhóm theo {labels.get(primary_dim or '', primary_dim or 'bản ghi')}", "tone": "info"}]

    is_expiring_lots = bool("expires_on" in cols or "days_to_expiry" in cols)

    if is_expiring_lots:
        exp_dates = sorted({str(r.get("expires_on"))[:10] for r in rows if r.get("expires_on")})
        earliest_exp = _fmt_date_vi(exp_dates[0]) if exp_dates else "sắp tới"
        earliest_cnt = sum(1 for r in rows if exp_dates and str(r.get("expires_on"))[:10] == exp_dates[0])
        headline = (
            f"Phát hiện {len(rows)} lô hàng cận hạn với tổng {fmt_number_vi(total_val, primary_num)} đơn vị "
            f"(hạn sớm nhất {earliest_exp}); lô tồn lớn nhất là {max_name} với {fmt_number_vi(max_val, primary_num)} đơn vị."
        )
        highlights.append(f"Ưu tiên xử lý gấp: {earliest_cnt} lô sẽ hết hạn sớm nhất vào ngày {earliest_exp}.")
        highlights.append(f"Lô tồn lớn nhất: {max_name} — {fmt_number_vi(max_val, primary_num)} đơn vị (hạn {_fmt_date_vi(str(max_row.get('expires_on') or ''))}).")
        highlights.append(f"Lô tồn nhỏ nhất: {min_name} — {fmt_number_vi(min_val, primary_num)} đơn vị.")
        recommended_chart = "hbar"
        kpi_cards = [
            {"label": "Số lô cận hạn", "value": f"{len(rows)} lô", "sub": f"{earliest_cnt} lô hạn {earliest_exp}", "tone": "warn"},
            {"label": f"Tổng {p_lbl}", "value": fmt_number_vi(total_val, primary_num), "sub": f"TB: {fmt_number_vi(avg_val, primary_num)}/lô", "tone": "ok"},
            {"label": "Hạn sớm nhất", "value": earliest_exp, "sub": "Cần xả/luân chuyển FEFO", "tone": "warn"},
            {"label": "Lô tồn lớn nhất", "value": fmt_number_vi(max_val, primary_num), "sub": max_name[:34], "tone": "info"},
        ]
        return {
            "headline": headline,
            "highlights": highlights,
            "kpi_cards": kpi_cards,
            "recommended_chart": recommended_chart,
            "caveat_vi": f"Phạm vi dữ liệu hệ thống: {cov_txt} · Chế độ chỉ đọc (Read-Only).",
            "narrative_vi": headline + "\n• " + "\n• ".join(highlights),
        }

    if is_temporal:
        ordered = sorted(pairs, key=lambda x: str(x[0].get(primary_dim) or ""))
        first_name, first_val = _row_name(ordered[0][0]), ordered[0][1]
        last_name, last_val = _row_name(ordered[-1][0]), ordered[-1][1]
        delta_pct = ((last_val - first_val) / abs(first_val) * 100.0) if abs(first_val) > 1e-9 else None
        trend_txt = (
            f"{'tăng' if delta_pct >= 0 else 'giảm'} {_fmt_pct_vi(abs(delta_pct), 1)} từ {first_name} đến {last_name}"
            if delta_pct is not None
            else f"biến động từ {fmt_number_vi(first_val, primary_num)} ({first_name}) đến {fmt_number_vi(last_val, primary_num)} ({last_name})"
        )
        if is_non_additive:
            headline = f"{p_lbl} qua {len(rows)} kỳ đạt trung bình {fmt_number_vi(avg_val, primary_num)}, {trend_txt}."
        else:
            headline = f"Tổng {p_lbl.lower()} qua {len(rows)} kỳ đạt {fmt_number_vi(total_val, primary_num)} (trung bình {fmt_number_vi(avg_val, primary_num)}/kỳ), {trend_txt}."
        highlights.append(f"Đỉnh cao nhất: {max_name} đạt {fmt_number_vi(max_val, primary_num)}.")
        highlights.append(f"Mức thấp nhất: {min_name} đạt {fmt_number_vi(min_val, primary_num)}.")
        if delta_pct is not None:
            highlights.append(f"Xu hướng toàn kỳ ({first_name} → {last_name}): {'+' if delta_pct >= 0 else ''}{_fmt_pct_vi(delta_pct, 1)}.")
        recommended_chart = "line"
    else:
        share_top1 = (max_val / total_val * 100.0) if (not is_non_additive and total_val > 0 and max_val >= 0) else None
        if is_non_additive:
            headline = f"Phân tích {len(rows)} nhóm: {max_name} dẫn đầu về {p_lbl.lower()} với {fmt_number_vi(max_val, primary_num)} (trung bình chung {fmt_number_vi(avg_val, primary_num)})."
        else:
            share_str = f" (chiếm {_fmt_pct_vi(share_top1, 1)} tổng)" if share_top1 is not None else ""
            headline = f"Tổng {p_lbl.lower()} của {len(rows)} nhóm đạt {fmt_number_vi(total_val, primary_num)}; dẫn đầu là {max_name} với {fmt_number_vi(max_val, primary_num)}{share_str}."
        highlights.append(f"Cao nhất: {max_name} — {fmt_number_vi(max_val, primary_num)}" + (f" ({_fmt_pct_vi(share_top1, 1)} tỷ trọng)." if share_top1 is not None else "."))
        highlights.append(f"Thấp nhất: {min_name} — {fmt_number_vi(min_val, primary_num)} (chênh lệch {fmt_number_vi(max_val - min_val, primary_num)} so với nhóm dẫn đầu).")
        if not is_non_additive and len(vals) >= 4 and total_val > 0:
            top3_sum = sum(sorted(vals, reverse=True)[:3])
            top3_pct = top3_sum / total_val * 100.0
            highlights.append(f"Mức độ tập trung: Top 3 nhóm đầu đóng góp {_fmt_pct_vi(top3_pct, 1)} tổng {p_lbl.lower()}.")
        if len(num_cols) >= 2:
            recommended_chart = "vbar"
        elif len(rows) <= 6 and not is_non_additive and all(v >= 0 for v in vals):
            recommended_chart = "donut"
        else:
            recommended_chart = "hbar"

    # Derived multi-metric insight (Gross Margin or Net Cash)
    if "net_sales" in cols and "gross_profit" in cols:
        tot_ns = sum(float(r.get("net_sales") or 0) for r in rows)
        tot_gp = sum(float(r.get("gross_profit") or 0) for r in rows)
        if tot_ns > 0:
            gm = tot_gp / tot_ns * 100.0
            highlights.append(f"Tổng lợi nhuận gộp đạt {fmt_number_vi(tot_gp, 'gross_profit')} — tương ứng biên lợi nhuận gộp bình quân {_fmt_pct_vi(gm, 2)}.")
            kpi_cards.append({"label": "Biên LN gộp BQ", "value": _fmt_pct_vi(gm, 2), "sub": f"LN gộp: {fmt_number_vi(tot_gp, 'gross_profit')}", "tone": "ok"})
    elif "net_sales" in cols and "cogs" in cols:
        tot_ns = sum(float(r.get("net_sales") or 0) for r in rows)
        tot_cg = sum(float(r.get("cogs") or 0) for r in rows)
        if tot_ns > 0:
            gp = tot_ns - tot_cg
            gm = gp / tot_ns * 100.0
            highlights.append(f"Lợi nhuận gộp ước tính (Doanh thu − Giá vốn) đạt {fmt_number_vi(gp, 'gross_profit')} (biên {_fmt_pct_vi(gm, 2)}).")
    elif "inflow" in cols and "outflow" in cols:
        tot_in = sum(float(r.get("inflow") or 0) for r in rows)
        tot_out = sum(float(r.get("outflow") or 0) for r in rows)
        net_c = tot_in - tot_out
        highlights.append(f"Tổng thu {fmt_number_vi(tot_in, 'inflow')} · Tổng chi {fmt_number_vi(tot_out, 'outflow')} → Dòng tiền ròng {fmt_number_vi(net_c, 'net_cash')}.")

    if not is_non_additive:
        kpi_cards.append({"label": f"Tổng {p_lbl}", "value": fmt_number_vi(total_val, primary_num), "sub": f"TB: {fmt_number_vi(avg_val, primary_num)}", "tone": "ok"})
    else:
        kpi_cards.append({"label": f"Trung bình {p_lbl}", "value": fmt_number_vi(avg_val, primary_num), "sub": f"Qua {len(rows)} dòng", "tone": "ok"})
    kpi_cards.append({"label": "Cao nhất", "value": fmt_number_vi(max_val, primary_num), "sub": max_name[:32], "tone": "info"})
    kpi_cards.append({"label": "Thấp nhất", "value": fmt_number_vi(min_val, primary_num), "sub": min_name[:32], "tone": "muted"})

    return {
        "headline": headline,
        "highlights": highlights[:5],
        "kpi_cards": kpi_cards[:5],
        "recommended_chart": recommended_chart,
        "caveat_vi": f"Phạm vi dữ liệu hệ thống: {cov_txt} · Chế độ chỉ đọc (Read-Only).",
        "narrative_vi": headline + "\n• " + "\n• ".join(highlights[:5]),
    }


def _friendly_tables_list(tables: list[str] | None) -> str:
    if not tables:
        return ""
    parts = [f"{TABLE_VI_NAMES.get(t, t)} (`{t}`)" if t in TABLE_VI_NAMES else f"`{t}`" for t in tables[:4]]
    return ", ".join(parts)


def build_failure_explanation(
    *,
    action: str,
    question: str,
    effective_question: str = "",
    error_category: str | None = None,
    error_message: str | None = None,
    answer_vi: str = "",
    sql: str | None = None,
    catalog: SchemaCatalog | None = None,
    referenced_tables: list[str] | None = None,
    repair_attempts: int = 0,
    as_of: str = "2026-12-16",
    start_date: str = "2022-01-01",
) -> dict[str, Any]:
    """Explain in plain, structured Vietnamese WHY the system could not answer, what data/context is missing,
    what specific error occurred, and concrete ways for the user to rephrase or proceed.
    """
    act = str(action or "").lower().strip()
    cat = str(error_category or "").lower().strip()
    raw_err = str(error_message or answer_vi or "").strip()
    raw_low = raw_err.lower()
    q_txt = str(effective_question or question or "").strip()
    q_low = q_txt.lower()
    cov_txt = f"{_fmt_date_vi(start_date)} – {_fmt_date_vi(as_of)}"
    end_vi = _fmt_date_vi(as_of)
    facts = _extract_sql_facts(sql, dialect=catalog.dialect if catalog is not None else "postgres")
    used_tables = list(referenced_tables or facts["tables"])
    tbls_vi = _friendly_tables_list(used_tables)

    tone = "warn"
    category_label = "Chưa thể xử lý câu hỏi"
    headline = "Hệ thống chưa thể trả lời câu hỏi này ngay lúc này."
    reason_vi = ""
    missing_info_vi = ""
    what_went_wrong_vi = ""
    how_to_fix_vi: list[str] = []
    suggested_questions: list[str] = []

    # Case 1: Safety / Policy Refusal
    if act == "refuse" or cat in {"forbidden_column", "forbidden_table", "pii_column_blocked", "permission_denied", "multi_statement", "multi_or_non_select"}:
        tone = "bad"
        if any(k in (cat + " " + raw_low + " " + q_low) for k in ("pii", "payroll", "salary", "phone", "email", "lương", "luong", "số điện thoại", "so dien thoai", "sđt", "sdt", "nhạy cảm", "nhay cam", "forbidden_column")):
            category_label = "Chặn bảo vệ dữ liệu nhạy cảm (PII / Lương)"
            headline = "Không thể trả lời vì yêu cầu chạm tới dữ liệu nhạy cảm được bảo vệ (thông tin cá nhân PII hoặc bảng lương)."
            reason_vi = "Hệ thống áp dụng chính sách bảo vệ quyền riêng tư và khóa phân quyền cứng trên PostgreSQL (chặn 17/17 đối tượng nhạy cảm và các cột SĐT/email/lương)."
            missing_info_vi = "Không phải do thiếu dữ liệu — các trường cá nhân và bảng lương bị ẩn cố định ở chế độ trợ lý phân tích."
            what_went_wrong_vi = raw_err or "Câu hỏi yêu cầu truy cập bảng hoặc cột thuộc danh mục cấm."
            how_to_fix_vi = [
                "Chuyển sang hỏi các chỉ số tổng hợp không lộ thông tin cá nhân (ví dụ: tổng số nhân viên theo cửa hàng, chi phí vận hành, hoặc Top khách hàng B2B theo doanh thu).",
            ]
            suggested_questions = [
                "Có bao nhiêu nhân viên ở các cửa hàng?",
                "Top 5 khách hàng B2B mua nhiều nhất tháng 10 năm 2026",
            ]
        elif any(k in (cat + " " + raw_low + " " + q_low) for k in ("drop", "delete", "update", "insert", "alter", "truncate", "xóa", "xoa", "sửa dữ liệu", "cập nhật bảng", "non_select", "multi_statement", "ghi/xóa")):
            category_label = "Chặn thao tác ghi/xóa (Chỉ đọc)"
            headline = "Không thể thực hiện vì hệ thống chỉ hỗ trợ truy vấn đọc dữ liệu (SELECT), không cho phép thêm, sửa hoặc xóa."
            reason_vi = "Tài khoản CSDL của trợ lý bị khóa ở quyền chỉ đọc (Read-Only) để đảm bảo an toàn tuyệt đối cho dữ liệu vận hành."
            missing_info_vi = "Không thiếu dữ kiện — đây là thao tác thay đổi dữ liệu bị chặn có chủ đích."
            what_went_wrong_vi = raw_err or "Yêu cầu chứa lệnh thay đổi dữ liệu hoặc cấu trúc bảng (DDL/DML)."
            how_to_fix_vi = [
                "Nếu bạn muốn kiểm tra dữ liệu trước khi thao tác nghiệp vụ, hãy hỏi dưới dạng tra cứu/liệt kê (ví dụ: xem danh sách đơn hàng hoặc sản phẩm cần rà soát).",
            ]
        elif any(k in (cat + " " + raw_low + " " + q_low) for k in ("dự báo", "du bao", "forecast", "tương lai", "tuong lai", "tiên đoán")):
            tone = "warn"
            category_label = "Ngoài phạm vi truy vấn SQL lịch sử"
            headline = "Chưa thể trả lời bằng truy vấn SQL vì câu hỏi yêu cầu dự báo tương lai ngoài dữ liệu lịch sử."
            reason_vi = f"Cơ sở dữ liệu chỉ lưu trữ các giao dịch thực tế đã phát sinh trong giai đoạn {cov_txt}, không lưu sẵn số liệu tương lai."
            missing_info_vi = f"Thiếu dữ liệu thực tế sau mốc {end_vi} (hoặc cần bật công cụ Dự báo ML cho khung 1–28 ngày / dòng tiền 13 tuần)."
            what_went_wrong_vi = raw_err or "Truy vấn SQL chỉ thống kê dữ liệu đã ghi nhận; hệ thống từ chối an toàn thay vì tự ước đoán số liệu."
            how_to_fix_vi = [
                "Bật tùy chọn 'Gợi ý nhập hàng & dự báo' rồi hỏi 'Dự báo doanh thu 14 ngày tới' hoặc 'Dự báo dòng tiền 13 tuần tới'.",
                f"Hoặc đổi sang tra cứu số liệu thực tế trong giai đoạn {cov_txt}.",
            ]
            suggested_questions = [
                "Dự báo doanh thu 14 ngày tới",
                "Dự báo dòng tiền 13 tuần tới",
                "Thống kê tên cửa hàng và tổng doanh thu thuần của từng cửa hàng trong tháng 10/2026.",
            ]
        else:
            category_label = "Từ chối an toàn (Ngoài phạm vi dữ liệu)"
            headline = "Hệ thống từ chối trả lời câu hỏi này để đảm bảo an toàn và đúng phạm vi dữ liệu bán lẻ."
            reason_vi = raw_err or f"Yêu cầu nằm ngoài phạm vi 68 bảng phân tích bán lẻ được phép truy cập ({cov_txt})."
            missing_info_vi = f"Dữ liệu hiện hỗ trợ các nghiệp vụ bán lẻ nội bộ giai đoạn {cov_txt}: doanh thu, lợi nhuận, tồn kho, lô cận hạn, trả hàng, công nợ, dòng tiền, nhà cung cấp và khách hàng (ẩn PII)."
            what_went_wrong_vi = f"Cổng kiểm soát an toàn đã chặn yêu cầu ({cat or 'safety_guard'})."
            how_to_fix_vi = [
                "Đặt lại câu hỏi gắn với một chỉ tiêu bán lẻ cụ thể (doanh thu thuần, lợi nhuận gộp, tồn kho, lô cận hạn, trả hàng, công nợ) và mốc thời gian rõ ràng.",
            ]

    # Case 2: Clarification needed (Ambiguous / underspecified question)
    elif act == "clarify":
        tone = "warn"
        category_label = "Câu hỏi thiếu dữ kiện cần làm rõ"
        missing_parts: list[str] = []
        if not re.search(r"doanh thu|lợi nhuận|loi nhuan|lãi|lai|giá vốn|gia von|tồn kho|ton kho|lô hàng|lo hang|trả hàng|tra hang|hoàn|hoan|công nợ|cong no|dòng tiền|dong tien|thu|chi|đơn hàng|don hang|nhân viên|nhan vien|số dư|so du|khách hàng|khach hang", q_low):
            missing_parts.append("chỉ tiêu cần xem (ví dụ: doanh thu thuần, lợi nhuận gộp, tồn kho khả dụng, số đơn hàng hay giá trị trả hàng)")
        if not re.search(r"tháng|thang|quý|quy|năm|nam|ngày|ngay|tuần|tuan|hiện tại|hien tai|202\d|\d{1,2}/\d{4}", q_low):
            missing_parts.append(f"khoảng thời gian cụ thể (ví dụ: tháng 10/2026, quý 3/2026, 7 ngày gần nhất, hoặc hiện tại {end_vi})")
        if re.search(r"\b(trên|này|đó|kia|nó|chúng|những cái)\b", q_low):
            missing_parts.append("đối tượng cụ thể thay cho từ chỉ định mơ hồ (nên nêu rõ tên cửa hàng, sản phẩm hoặc nghiệp vụ cần xem)")
        if not missing_parts:
            missing_parts.append("thêm ngữ cảnh về chỉ tiêu, phạm vi cửa hàng/ngành hàng hoặc mốc thời gian")

        headline = "Hệ thống chưa thể trả lời ngay vì câu hỏi còn thiếu dữ kiện cụ thể để xác định đúng phép tính."
        reason_vi = raw_err or "Câu hỏi có thể hiểu theo nhiều cách khác nhau trên 68 bảng dữ liệu nên hệ thống dừng lại để tránh trả sai nghiệp vụ."
        missing_info_vi = "Đang thiếu: " + "; ".join(missing_parts) + "."
        what_went_wrong_vi = "Không có lỗi kỹ thuật — hệ thống chủ động yêu cầu làm rõ trước khi tạo câu lệnh truy vấn."
        how_to_fix_vi = [
            "Nêu đủ 3 ý trong câu hỏi: [Chỉ tiêu] + [Nhóm theo cửa hàng/sản phẩm/kênh] + [Khoảng thời gian].",
            "Hoặc bấm nhanh một trong các câu hỏi gợi ý bên dưới.",
        ]

    # Case 3: Technical / Schema / AST / Execution / LLM error
    else:
        tone = "warn"
        missing_col = None
        for pat in (
            re.compile(r"Column ['\"]([a-zA-Z0-9_]+)['\"] could not be resolved", re.I),
            re.compile(r"Unknown column:\s*([a-zA-Z0-9_]+)", re.I),
            re.compile(r"column\s+(?:[a-zA-Z0-9_]+\.)?([a-zA-Z0-9_]+)\s+does not exist", re.I),
        ):
            m = pat.search(raw_err)
            if m:
                missing_col = m.group(1)
                break

        if cat == "schema_qualification_error" and missing_col:
            owners_in_used = [
                t for t in used_tables
                if catalog is not None and t in catalog.tables and any(c.lower() == missing_col.lower() for c in catalog.tables[t].column_names())
            ]
            if len(owners_in_used) >= 2:
                category_label = "Lỗi ghép câu lệnh SQL (Trùng tên cột khi nối bảng)"
                headline = f"Chưa thể thực thi truy vấn vì cột `{missing_col}` xuất hiện ở nhiều bảng cùng lúc nhưng câu SQL chưa phân biệt rõ thuộc bảng nào."
                reason_vi = (
                    f"Hệ thống đã xác định được nguồn dữ liệu ({tbls_vi or ', '.join(owners_in_used)}), "
                    f"nhưng khi nối bảng câu SQL sinh ra viết thiếu tiền tố phân biệt cho cột `{missing_col}`."
                )
                missing_info_vi = "Không thiếu dữ liệu trong CSDL; lỗi phát sinh khi mô hình ghép nối ngữ cảnh câu hỏi nối tiếp sang SQL."
                what_went_wrong_vi = f"Cổng kiểm định AST chặn lỗi nhập nhằng cột `{missing_col}` giữa các bảng {', '.join(owners_in_used)} (đã thử tự sửa {repair_attempts} vòng nhưng chưa đạt)."
                how_to_fix_vi = [
                    "Viết lại câu hỏi đầy đủ đối tượng và mốc thời gian trong cùng một câu (tránh tham chiếu gián tiếp như 'các mục liệt kê ở trên').",
                    "Hoặc chuyển sang mô hình `qwen2.5-coder:7b` ở chế độ Kỹ sư cho các câu hỏi nối nhiều bảng.",
                ]
            else:
                owner_tbls = [
                    t for t, spec in (catalog.tables.items() if catalog is not None else [])
                    if any(c.lower() == missing_col.lower() for c in spec.column_names())
                ]
                category_label = "Lỗi không khớp tên cột / lược đồ dữ liệu"
                headline = f"Chưa thể trả lời vì câu truy vấn tham chiếu cột `{missing_col}` không tồn tại trong bảng đang chọn."
                reason_vi = (
                    f"Mô hình đã dùng tên cột `{missing_col}` không có trong bảng {tbls_vi or 'được chọn'}."
                    + (f" Cột này thực tế nằm ở bảng {_friendly_tables_list(owner_tbls[:2])}." if owner_tbls else "")
                )
                missing_info_vi = (
                    f"Cần chỉ rõ hơn nghiệp vụ hoặc bảng mục tiêu"
                    + (f" (gợi ý liên quan: {_friendly_tables_list(owner_tbls[:2])})." if owner_tbls else " vì bảng hiện tại không lưu trường thông tin này.")
                )
                what_went_wrong_vi = f"Bộ kiểm định lược đồ (AST Schema Guard) từ chối thực thi sau {repair_attempts} vòng tự sửa để tránh truy vấn sai."
                how_to_fix_vi = [
                    "Diễn đạt lại rõ tên chỉ tiêu/thông tin cần xem (ví dụ: nêu rõ 'tên sản phẩm', 'doanh thu thuần', 'số lượng tồn' thay vì từ viết tắt).",
                    "Nếu hỏi nối tiếp câu trước, gộp luôn điều kiện lọc chính vào câu hỏi mới.",
                ]
        elif cat == "disallowed_construct" and re.search(r"current_date|current_timestamp|now\s*\(|currentdate", (sql or "") + " " + raw_err, re.I):
            category_label = "Lỗi dùng ngày hệ thống động (CURRENT_DATE)"
            headline = f"Chưa thể thực thi vì câu truy vấn dùng hàm ngày hiện tại thay vì mốc dữ liệu chốt ({end_vi})."
            reason_vi = f"CSDL bán lẻ mô phỏng được chốt cố định tại ngày {end_vi}, nên bộ kiểm định không cho phép dùng `CURRENT_DATE`/`NOW()`."
            missing_info_vi = f"Thiếu mốc ngày cụ thể trong câu hỏi (dữ liệu hiện có từ {cov_txt})."
            what_went_wrong_vi = f"Cổng AST chặn cấu trúc ngày động (`disallowed_construct`) sau {repair_attempts} vòng tự sửa."
            how_to_fix_vi = [
                f"Nêu rõ mốc thời gian cụ thể trong câu hỏi (ví dụ: 'từ 16/12/2026 đến 23/12/2026' hoặc 'tháng 12/2026').",
            ]
        elif "timeout" in cat or "statement_timeout" in raw_low or "canceling statement" in raw_low:
            category_label = "Truy vấn vượt giới hạn thời gian (15 giây)"
            headline = "Không thể hoàn tất truy vấn vì khối lượng dữ liệu cần quét vượt quá giới hạn an toàn 15 giây."
            reason_vi = "Câu hỏi yêu cầu quét hoặc nối nhiều bảng giao dịch chi tiết trên phạm vi thời gian quá rộng."
            missing_info_vi = "Nên bổ sung khoảng thời gian hẹp hơn (ví dụ 1 tháng hoặc 1 quý) hoặc giới hạn Top N."
            what_went_wrong_vi = "PostgreSQL tự động ngắt truy vấn ở ngưỡng `statement_timeout = 15s` để bảo vệ hiệu năng hệ thống."
            how_to_fix_vi = [
                "Thu hẹp phạm vi thời gian (ví dụ: 'trong tháng 11/2026' thay vì toàn bộ 5 năm).",
                "Yêu cầu tổng hợp theo cửa hàng/ngành hàng hoặc lấy Top 10 thay vì liệt kê toàn bộ hóa đơn chi tiết.",
            ]
        elif any(k in (cat + " " + raw_low) for k in ("llm", "ollama", "connect", "connection", "urlopen", "refused")):
            tone = "bad"
            category_label = "Lỗi kết nối mô hình AI (Ollama)"
            headline = "Hệ thống tạm thời chưa gọi được mô hình AI cục bộ để phân tích câu hỏi."
            reason_vi = "Dịch vụ mô hình ngôn ngữ (Ollama) đang bận, quá thời gian phản hồi hoặc chưa được khởi động."
            missing_info_vi = "Không thiếu dữ liệu — cần kiểm tra dịch vụ Ollama tại cổng 11434."
            what_went_wrong_vi = raw_err or "Không nhận được phản hồi từ Ollama."
            how_to_fix_vi = [
                "Thử gửi lại câu hỏi sau vài giây hoặc chuyển sang mô hình nhẹ hơn (`vn-text2sql-3b-v2:latest`).",
            ]
        elif "type_mismatch" in cat or "operator does not exist" in raw_low:
            category_label = "Lỗi không khớp kiểu dữ liệu khi thực thi"
            headline = "Chưa thể trả lời vì câu truy vấn so sánh hai cột khác kiểu dữ liệu trên PostgreSQL."
            reason_vi = "Mô hình đã ghép nhầm cột mã định danh (dạng chữ) với điều kiện ngày tháng hoặc số liệu."
            missing_info_vi = "Không thiếu dữ liệu — cần câu hỏi nêu rõ mốc thời gian hoặc đối tượng để hệ thống chọn đúng bảng tổng hợp."
            what_went_wrong_vi = f"PostgreSQL từ chối thực thi do lệch kiểu dữ liệu (đã thử tự sửa {repair_attempts} vòng)."
            how_to_fix_vi = [
                "Diễn đạt lại câu hỏi rõ mốc thời gian (ví dụ 'tháng 10/2026', 'quý 4/2026') và chỉ tiêu cụ thể.",
            ]
        else:
            category_label = "Chưa đạt kiểm định truy vấn an toàn"
            headline = "Hệ thống chưa tạo được câu truy vấn đạt chuẩn an toàn & chính xác cho câu hỏi này."
            reason_vi = (
                f"Hệ thống đã thử phân tích câu hỏi"
                + (f" trên nguồn {tbls_vi}" if tbls_vi else "")
                + (f" và tự sửa {repair_attempts} vòng" if repair_attempts else "")
                + ", nhưng câu SQL vẫn chưa vượt qua toàn bộ chốt kiểm định (AST, ngữ nghĩa và EXPLAIN)."
            )
            missing_info_vi = (
                f"Có thể câu hỏi đang thiếu mốc thời gian cụ thể ({cov_txt}), thiếu tên chỉ tiêu chuẩn, hoặc tham chiếu gián tiếp từ lượt trước quá ngắn."
            )
            what_went_wrong_vi = raw_err or f"Lỗi kiểm định: {cat or 'unknown_error'}."
            how_to_fix_vi = [
                "Viết lại câu hỏi thành một câu đầy đủ: [Chỉ tiêu] + [Đối tượng/Nhóm] + [Khoảng thời gian].",
                "Hoặc chọn một câu hỏi mẫu gợi ý bên dưới để bắt đầu.",
            ]

    highlights = [
        f"**Vì sao chưa trả lời được:** {reason_vi}",
        f"**Thiếu dữ kiện / Phạm vi:** {missing_info_vi}",
        f"**Lỗi / Chốt chặn cụ thể:** {what_went_wrong_vi}",
    ]
    if how_to_fix_vi:
        highlights.append("**Cách hỏi lại / Khắc phục:** " + " ".join(how_to_fix_vi))

    narrative_vi = headline + "\n• " + "\n• ".join(
        [
            f"Vì sao chưa trả lời được: {reason_vi}",
            f"Thiếu dữ kiện / Phạm vi: {missing_info_vi}",
            f"Lỗi / Chốt chặn cụ thể: {what_went_wrong_vi}",
            *(f"Gợi ý: {tip}" for tip in how_to_fix_vi),
        ]
    )

    return {
        "tone": tone,
        "category_label_vi": category_label,
        "headline": headline,
        "reason_vi": reason_vi,
        "missing_info_vi": missing_info_vi,
        "what_went_wrong_vi": what_went_wrong_vi,
        "how_to_fix_vi": how_to_fix_vi,
        "technical_detail": f"[{cat or act}] {raw_err}" if raw_err else (cat or act),
        "highlights": highlights,
        "caveat_vi": f"Phạm vi dữ liệu hệ thống: {cov_txt} · Chế độ chỉ đọc (Read-Only).",
        "narrative_vi": narrative_vi,
        "suggested_questions": suggested_questions,
    }
