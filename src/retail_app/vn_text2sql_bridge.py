"""In-process bridge mounting unified VN-Text2SQL inside Retail Observatory (port 8765).

Combines VN-Text2SQL (Hybrid RAG 68 tables + 68-edge FK Graph + 22 Vietnamese retail terms +
SQLGlot AST Guard + B5/B5+ Self-Correction + Safety/Clarification Gates) with the best
business-owner UX strengths of the legacy chatbot:
- 2-step SQL preview & confirmation (prepare -> execute)
- Approved synonym learning (retail_app.feedback) applied before RAG + LLM
- Business KPI summary strip & Vietnamese column labels (format_business_answer)
- Contextual follow-up chips & feedback intent keys
- Seamless handoff to non-SQL ML/Forecast/Briefing tools when allow_tools=True
"""

from __future__ import annotations

import logging
import re
import sqlite3
import threading
import unicodedata
from typing import Any

from vn_text2sql.ast_guard import check_input_safety
from vn_text2sql.service import WEB_DIR, VNText2SQLService

_LOCK = threading.Lock()
_SERVICE: VNText2SQLService | None = None

_BACK_NAV_SNIPPET = """
      <div class="legacy-nav-box" style="display:flex;flex-direction:column;gap:6px;padding:10px;border-radius:10px;background:#1e293b;border:1px solid #334155;font-size:0.82rem;">
        <div style="color:#94a3b8;font-weight:600;letter-spacing:.3px;font-size:0.74rem;text-transform:uppercase;">Điều hướng Retail Observatory</div>
        <a href="/" style="color:#d6e8b7;text-decoration:none;font-weight:600;">← Trung tâm Điều hành (/)</a>
        <a href="/chat" style="color:#99f6e4;text-decoration:none;font-weight:500;">← Trợ lý Text-to-SQL (/chat)</a>
      </div>
"""

_DEFAULT_FOLLOWUPS_SALES = [
    "Chỉ hiển thị 3 dòng đầu tiên thôi.",
    "Còn tháng 11/2026 thì sao?",
    "Chia thêm theo từng kênh bán thì sao?",
    "Thế còn lợi nhuận gộp theo từng cửa hàng?",
]
_DEFAULT_FOLLOWUPS_INV = [
    "Top 5 sản phẩm có tồn kho khả dụng cao nhất tại Cửa hàng Q.1 — Bến Nghé hiện tại.",
    "Liệt kê các lô hàng sắp hết hạn trong 7 ngày tới.",
    "Đề xuất nhập hàng tồn kho",
    "Kế hoạch luân chuyển và xả hàng cận hạn",
]
_DEFAULT_FOLLOWUPS_CLARIFY = [
    "Thống kê tên cửa hàng và tổng doanh thu thuần của từng cửa hàng trong tháng 10/2026.",
    "Top 5 sản phẩm có tồn kho khả dụng cao nhất tại Cửa hàng Q.1 — Bến Nghé hiện tại.",
    "Top 5 sản phẩm bị khách trả lại nhiều nhất về giá trị trong tháng 11/2026.",
    "Thống kê lợi nhuận gộp của từng cửa hàng trong tháng 10/2026.",
]


def get_service() -> VNText2SQLService:
    """Return a lazily initialized singleton VNText2SQLService."""
    global _SERVICE
    if _SERVICE is None:
        with _LOCK:
            if _SERVICE is None:
                _SERVICE = VNText2SQLService()
    return _SERVICE


def set_service(service: VNText2SQLService | None) -> None:
    """Override or reset the singleton service (intended for automated tests)."""
    global _SERVICE
    with _LOCK:
        _SERVICE = service


def render_studio_html() -> bytes:
    """Serve web_text2sql/index.html adapted for mounting under /text2sql on port 8765."""
    index_path = WEB_DIR / "index.html"
    html = index_path.read_text(encoding="utf-8")
    html = html.replace('href="/static/style.css"', 'href="/text2sql/static/style.css"')
    html = html.replace(
        '<script src="/static/app.js"></script>',
        '<script>window.VN_TEXT2SQL_API_BASE="/api/vn-text2sql";</script>\n  <script src="/query-chart.js"></script>\n  <script src="/text2sql/static/app.js"></script>',
    )
    anchor = '<div class="status-card" id="healthCard">'
    if anchor in html:
        html = html.replace(anchor, _BACK_NAV_SNIPPET + "      " + anchor, 1)
    return html.encode("utf-8")


def read_studio_asset(filename: str) -> tuple[bytes, str] | None:
    """Read an allow-listed static asset from web_text2sql/."""
    allowed = {
        "style.css": "text/css; charset=utf-8",
        "app.js": "text/javascript; charset=utf-8",
    }
    ctype = allowed.get(filename)
    if not ctype:
        return None
    target = WEB_DIR / filename
    if not target.exists():
        return None
    return target.read_bytes(), ctype


def _normalize_with_spans(text: str) -> tuple[str, list[tuple[int, int]]]:
    """Normalize Vietnamese text to lowercase ASCII while tracking exact original character spans."""
    norm_chars: list[str] = []
    spans: list[tuple[int, int]] = []
    for idx, ch in enumerate(text):
        lowered = ch.lower().replace("đ", "d")
        decomposed = unicodedata.normalize("NFD", lowered)
        for dch in decomposed:
            if unicodedata.category(dch) != "Mn":
                norm_chars.append(dch)
                spans.append((idx, idx + 1))
    return "".join(norm_chars), spans


def _apply_synonyms(question: str) -> tuple[str, list[dict[str, str]]]:
    """Apply user-approved synonym rules while preserving Vietnamese diacritics for RAG + LLM."""
    q_clean = str(question or "").strip()
    if not q_clean:
        return q_clean, []
    try:
        from .feedback import list_synonym_rules

        rules = list_synonym_rules(enabled_only=True)
    except (sqlite3.Error, ImportError, OSError):
        logging.debug("Learned synonym lookup skipped")
        return q_clean, []
    if not rules:
        return q_clean, []

    rewritten = q_clean
    applied: list[dict[str, str]] = []
    for rule in rules:
        src_norm = str(rule.get("source_norm") or "").strip()
        tgt_phrase = str(rule.get("target_phrase") or "").strip()
        if not src_norm or not tgt_phrase:
            continue
        tgt_norm, _ = _normalize_with_spans(tgt_phrase)
        if src_norm == tgt_norm:
            continue
        norm_text, spans = _normalize_with_spans(rewritten)
        pattern = re.compile(rf"(?<!\w){re.escape(src_norm)}(?!\w)")
        matches = list(pattern.finditer(norm_text))
        if not matches:
            continue
        parts: list[str] = []
        cursor = 0
        for m in matches:
            orig_start = spans[m.start()][0]
            orig_end = spans[m.end() - 1][1]
            parts.append(rewritten[cursor:orig_start])
            parts.append(tgt_phrase)
            cursor = orig_end
        parts.append(rewritten[cursor:])
        rewritten = "".join(parts)
        applied.append({"source": str(rule["source_phrase"]), "target": tgt_phrase})
    return rewritten, applied


_TABLE_ID_LABELS_VI: dict[str, str] = {
    "inventory.lots": "Mã lô hàng",
    "master.products": "Mã sản phẩm",
    "master.stores": "Mã cửa hàng",
    "master.suppliers": "Mã nhà cung cấp",
    "master.customers": "Mã khách hàng",
    "sales.orders": "Mã đơn hàng",
    "sales.invoices": "Mã hóa đơn",
    "sales.returns": "Mã đơn trả hàng",
    "procurement.purchase_orders": "Mã đơn mua (PO)",
    "procurement.goods_receipts": "Mã phiếu nhập",
    "finance.tax_settlements": "Mã quyết toán thuế",
    "finance.expenses": "Mã chi phí",
    "finance.payables": "Mã công nợ phải trả",
    "finance.receivables": "Mã công nợ phải thu",
    "accounting.assets": "Mã tài sản",
    "hr.employees": "Mã nhân sự",
}


def _merged_column_labels(referenced_tables: list[str] | None = None) -> dict[str, str]:
    try:
        from .assistant import _TOOL_COLUMN_LABELS
        from .sql_chat import COLUMN_LABELS
        from .ux_presenter import EXTRA_COLUMN_LABELS_VI

        merged = {**EXTRA_COLUMN_LABELS_VI, **_TOOL_COLUMN_LABELS, **COLUMN_LABELS}
    except Exception:
        merged = {}
    id_label = "Mã định danh"
    for tbl in referenced_tables or []:
        if tbl in _TABLE_ID_LABELS_VI:
            id_label = _TABLE_ID_LABELS_VI[tbl]
            break
    merged["id"] = id_label
    return merged


def _try_non_sql_analytical_tool(
    question_raw: str,
    effective_question: str,
    snapshot_data: dict[str, Any] | None,
    learned_rules: list[dict[str, str]],
) -> dict[str, Any] | None:
    """Route strictly non-SQL ML/Forecast/Briefing/Document questions to specialized tools.

    Safety Guard runs FIRST so PII/salary/write/DDL queries are NEVER routed to tools.
    All regular PostgreSQL analytics questions return None here so VN-Text2SQL handles them 100%.
    """
    if not check_input_safety(question_raw, enforce_domain_scope=True).allowed:
        return None
    if effective_question != question_raw:
        if not check_input_safety(effective_question, enforce_domain_scope=True).allowed:
            return None

    from . import assistant as asst

    q = effective_question
    data = snapshot_data or {}

    if asst._is_capabilities_question(q):
        return {
            "requires_confirmation": False,
            "plan_id": None,
            "action": "tool",
            "answer_type": "tool",
            "source": "capabilities_guide",
            "mode": "Trợ lý Text-to-SQL (RAG 68 bảng + AST) & Công cụ Dự báo",
            "answer": (
                "Tôi là Trợ lý Text-to-SQL Tiếng Việt của Retail Observatory (RAG 68 bảng/view · 86 cạnh khóa ngoại · "
                "22 thuật ngữ nghiệp vụ bán lẻ · Xác thực AST chỉ đọc · Tự sửa lỗi B5/B5+).\n\n"
                "Bạn có thể hỏi trực tiếp bằng tiếng Việt tự nhiên về:\n"
                "1. Truy vấn CSDL bán lẻ (VN-Text2SQL): doanh thu thuần, lợi nhuận gộp, giá vốn, trả hàng, tồn kho khả dụng, "
                "lô hàng cận hạn, công nợ phải thu/phải trả, bảng cân đối, đơn hàng theo cửa hàng/kênh/nhóm sản phẩm.\n"
                "2. Công cụ mô hình chuyên sâu: dự báo doanh thu & lượng bán 1–28 ngày, dự báo dòng tiền 13 tuần, "
                "đề xuất nhập hàng PPO-FEFO, kế hoạch xả hàng cận hạn, khách VIP nguy cơ rời bỏ (CLV), dò bất thường BH-FDR, "
                "giả lập trễ giao hàng What-If và tra cứu tài liệu nội bộ.\n"
                "3. Bảo vệ an toàn tự động: chặn tuyệt đối câu lệnh ghi/xóa (DDL/DML), bảng lương nhân sự và thông tin nhạy cảm (SĐT/email)."
            ),
            "answer_vi": (
                "Tôi là Trợ lý Text-to-SQL Tiếng Việt của Retail Observatory (RAG 68 bảng/view · 86 cạnh khóa ngoại · "
                "22 thuật ngữ nghiệp vụ bán lẻ · Xác thực AST chỉ đọc · Tự sửa lỗi B5/B5+).\n\n"
                "Bạn có thể hỏi trực tiếp bằng tiếng Việt tự nhiên về doanh thu thuần, lợi nhuận gộp, trả hàng, tồn kho khả dụng, "
                "nhà cung cấp, khách hàng, hoặc chạy các công cụ dự báo, kế hoạch nhập hàng PPO-FEFO và tra cứu quy trình nội bộ."
            ),
            "as_of": data.get("as_of") or get_service().catalog.as_of,
            "rows": [],
            "columns": [],
            "row_count": 0,
            "sql": None,
            "ast_valid": False,
            "learned_rules": learned_rules,
            "effective_question": effective_question,
            "suggestions": list(_DEFAULT_FOLLOWUPS_CLARIFY),
            "intent_key": "capabilities_guide",
        }

    tool_ans: dict[str, Any] | None = None
    if asst._is_document_question(q):
        tool_ans = asst._answer_document(q, data, asst.KNOWLEDGE_ROOT)
    elif asst._is_whatif_leadtime_question(q):
        tool_ans = asst._answer_whatif_leadtime(q, data)
    elif asst._is_vip_clv_question(q):
        tool_ans = asst._answer_vip_clv(q, data)
    elif asst._is_working_capital_question(q):
        tool_ans = asst._answer_working_capital(q, data)
    elif asst._is_model_health_question(q):
        tool_ans = asst._answer_model_health(q, data)
    elif asst._is_supplier_po_question(q):
        tool_ans = asst._answer_supplier_po(q, data)
    elif asst._is_anomaly_question(q):
        tool_ans = asst._answer_anomaly(q, data)
    elif asst._is_expiry_rescue_question(q):
        tool_ans = asst._answer_expiry_rescue(q, data)
    elif asst._is_market_basket_question(q):
        tool_ans = asst._answer_market_basket(q, data)
    elif asst._is_forecast_question(q):
        tool_ans = asst._answer_forecast(q, data)
    else:
        near_future = asst._extract_near_future_forecast_dates(q, data)
        if near_future is not None:
            kind, rows = near_future
            tool_ans = asst._answer_near_future_dates(q, data, kind, rows)

    if tool_ans is None:
        return None

    rows = list(tool_ans.get("rows") or [])
    raw_cols = list(rows[0].keys()) if rows and isinstance(rows[0], dict) else []
    cols = list(raw_cols)
    # Trim internal ML/policy flags on PPO-FEFO replenishment tables for business readability
    _BIZ_REPLENISHMENT_COLS = [
        "po_priority",
        "store",
        "product",
        "available",
        "cover_days",
        "suggested_units",
        "estimated_po_cost",
        "supplier_name",
    ]
    if rows and {"variance_mode", "fefo_max_cover_days", "pack_rounding_policy"} & set(raw_cols):
        trimmed = [c for c in _BIZ_REPLENISHMENT_COLS if c in raw_cols]
        if trimmed:
            cols = trimmed
    elif rows and {"policy_mode", "daily_units", "shelf_life_days", "expiring_waste_units"} <= set(raw_cols):
        trimmed = [c for c in _BIZ_REPLENISHMENT_COLS if c in raw_cols]
        if trimmed:
            cols = trimmed
    enriched = dict(tool_ans)
    enriched.update(
        {
            "requires_confirmation": False,
            "plan_id": None,
            "action": "tool",
            "answer_type": "tool",
            "answer_vi": tool_ans.get("answer") or "",
            "columns": cols,
            "technical_columns": raw_cols,
            "rows": rows,
            "row_count": len(rows),
            "sql": None,
            "ast_valid": False,
            "config": "ML_TOOL",
            "model": "deterministic",
            "learned_rules": learned_rules,
            "effective_question": effective_question,
            "question": question_raw,
            "column_labels": {**_merged_column_labels(), **(tool_ans.get("column_labels") or {})},
            "intent_key": str(tool_ans.get("intent_key") or tool_ans.get("source") or "specialized_tool"),
            "latency_ms": 0.0,
        }
    )
    return enriched


def _suggest_followups(res: dict[str, Any]) -> list[str]:
    from vn_text2sql.glossary import normalize_vi

    action = res.get("action")
    q_cur_raw = str(res.get("effective_question") or res.get("question") or "")
    q_cur = normalize_vi(q_cur_raw).rstrip("?.! ")
    sql_low = str(res.get("sql") or "").lower()
    rows = res.get("rows") or []
    row_count = int(res.get("row_count") if res.get("row_count") is not None else len(rows))

    if action in ("refuse", "clarify"):
        cands = list(_DEFAULT_FOLLOWUPS_CLARIFY)
    else:
        cols = {str(c).lower() for c in (res.get("columns") or [])}
        in_nov = ("2026-11" in sql_low) or ("thang 11" in q_cur) or ("11/2026" in q_cur) or ("t11" in q_cur)
        in_oct = ("2026-10" in sql_low) or ("thang 10" in q_cur) or ("10/2026" in q_cur) or ("t10" in q_cur)
        has_channel = ("channel" in cols) or ("channel" in sql_low) or ("theo kenh" in q_cur)
        has_store = ("store" in cols) or ("master.stores" in sql_low) or ("cua hang" in q_cur)
        cands = []
        if row_count > 5 and "top 3" not in q_cur and "3 dong" not in q_cur:
            cands.append("Chỉ hiển thị 3 dòng đầu tiên thôi.")
        if cols & {"return_net", "return_qty", "return_lines", "return_rate_pct"} or "sales.returns" in sql_low:
            if not has_store:
                cands.append("Tách hàng trả lại theo từng cửa hàng thì sao?")
            if not has_channel:
                cands.append("Tỷ lệ trả hàng theo từng kênh bán thì sao?")
            cands.append("Top 5 sản phẩm doanh thu thuần cao nhất tháng 11/2026" if in_nov else "Top 5 sản phẩm bị trả lại nhiều nhất tháng 11/2026")
        elif cols & {"available_qty", "on_hand_qty", "inventory_value", "expires_on", "days_to_expiry"} or "inventory." in sql_low:
            cands.extend([
                "Liệt kê các lô hàng sắp hết hạn trong 7 ngày tới.",
                "Đề xuất nhập hàng tồn kho",
                "Top 5 sản phẩm thiếu hàng mất cơ hội bán nhiều nhất",
            ])
        elif cols & {"till_cash", "bank", "outstanding", "assets", "liabilities", "inflow", "outflow", "balance"}:
            cands.extend([
                "Công nợ quá hạn theo từng nhà cung cấp hiện tại",
                "Dòng tiền thu chi theo tháng năm 2026",
                "Doanh thu và lợi nhuận trước thuế từng tháng năm 2026",
            ])
        else:
            if in_nov and not in_oct:
                cands.append("So sánh với tháng 10/2026 thì sao?")
            elif not in_nov:
                cands.append("Còn tháng 11/2026 thì sao?")
            else:
                cands.append("Còn cả năm 2026 theo từng tháng thì sao?")
            if not has_channel:
                cands.append("Chia thêm theo từng kênh bán thì sao?")
            elif not has_store:
                cands.append("Tách thêm theo từng cửa hàng thì sao?")
            if "gross_profit" not in cols and "loi nhuan gop" not in q_cur:
                cands.append("Thế còn lợi nhuận gộp theo từng cửa hàng?")
            else:
                cands.append("Top 5 sản phẩm bán chạy nhất tháng 10/2026")
        if len(cands) < 3:
            cands.extend(_DEFAULT_FOLLOWUPS_SALES)

    filtered: list[str] = []
    seen_norm: set[str] = set()
    for item in cands:
        n_item = normalize_vi(item).rstrip("?.! ")
        if not n_item or n_item == q_cur or n_item in seen_norm:
            continue
        if row_count <= 3 and ("3 dong" in n_item or "top 3" in n_item):
            continue
        if ("2026-11" in sql_low or "thang 11" in q_cur or "11/2026" in q_cur) and "con thang 11/2026" in n_item:
            continue
        seen_norm.add(n_item)
        filtered.append(item)
        if len(filtered) >= 4:
            break
    return filtered


def _enrich_sql_response(res: dict[str, Any]) -> dict[str, Any]:
    """Attach rich business-owner KPI stats, Vietnamese prose, labels, and follow-up suggestions."""
    out = dict(res)
    action = str(out.get("action") or "")
    rows = out.get("rows") or []
    labels = _merged_column_labels(out.get("referenced_tables"))
    col_keys = list(out.get("columns") or [])
    if not col_keys and rows and isinstance(rows[0], dict):
        col_keys = list(rows[0].keys())
    try:
        from .sql_chat import infer_column_label_vi

        for c in col_keys:
            if c not in labels:
                labels[c] = infer_column_label_vi(c)
    except Exception:
        pass
    out["column_labels"] = labels
    svc = get_service()
    out.setdefault("as_of", svc.catalog.as_of)
    out.setdefault("start_date", getattr(svc.catalog, "start_date", "2022-01-01"))
    out["mode"] = f"VN-Text2SQL ({out.get('config', 'B5')} · {out.get('model', 'LLM')}) — RAG 68 bảng · Xác thực AST"

    if action == "execute_sql" and not out.get("error_category"):
        try:
            from .ux_presenter import build_rich_narrative, build_understanding_summary

            narrative = build_rich_narrative(
                rows=rows,
                columns=col_keys,
                question=str(out.get("effective_question") or out.get("question") or ""),
                column_labels=labels,
                as_of=str(out.get("as_of") or svc.catalog.as_of),
                start_date=str(out.get("start_date") or "2022-01-01"),
                existing_answer=str(out.get("answer_vi") or out.get("answer") or ""),
            )
            out["narrative"] = narrative
            out["kpi_cards"] = narrative.get("kpi_cards") or []
            out["recommended_chart"] = narrative.get("recommended_chart") or "hbar"
            out["understanding_summary"] = build_understanding_summary(
                question=str(out.get("question") or ""),
                effective_question=str(out.get("effective_question") or out.get("question") or ""),
                sql=out.get("sql"),
                catalog=svc.catalog,
                query_plan=out.get("query_plan"),
                referenced_tables=out.get("referenced_tables"),
                glossary_terms=out.get("glossary_terms"),
                value_hints=out.get("value_hints"),
                ast_valid=bool(out.get("ast_valid", True)),
                semantic_valid=bool(out.get("semantic_valid", True)),
                repair_attempts=int(out.get("repair_attempts") or 0),
                column_labels=labels,
            )
            if rows:
                try:
                    from .sql_chat import format_business_answer

                    _, stats = format_business_answer(
                        rows,
                        "",
                        None,
                        str(out.get("effective_question") or out.get("question") or ""),
                    )
                    out["stats"] = stats
                except Exception:
                    out["stats"] = {"total_rows": len(rows)}
            else:
                out["stats"] = {"total_rows": 0}
            if narrative.get("narrative_vi"):
                out["answer_vi"] = narrative["narrative_vi"]
                out["answer"] = narrative["narrative_vi"]
        except Exception:
            out.setdefault("answer", out.get("answer_vi") or "")
            out.setdefault("stats", {"total_rows": len(rows)} if rows else None)
    else:
        try:
            from .ux_presenter import build_failure_explanation

            diag = build_failure_explanation(
                action=action,
                question=str(out.get("question") or ""),
                effective_question=str(out.get("effective_question") or out.get("question") or ""),
                error_category=out.get("error_category"),
                error_message=out.get("error_message"),
                answer_vi=str(out.get("answer_vi") or out.get("answer") or ""),
                sql=out.get("sql"),
                catalog=svc.catalog,
                referenced_tables=out.get("referenced_tables"),
                repair_attempts=int(out.get("repair_attempts") or 0),
                as_of=str(out.get("as_of") or svc.catalog.as_of),
                start_date=str(out.get("start_date") or "2022-01-01"),
            )
            out["failure_diagnosis"] = diag
            out["narrative"] = {
                "headline": diag["headline"],
                "highlights": diag["highlights"],
                "caveat_vi": diag["caveat_vi"],
                "narrative_vi": diag["narrative_vi"],
            }
            if diag.get("narrative_vi"):
                out["answer_vi"] = diag["narrative_vi"]
                out["answer"] = diag["narrative_vi"]
        except Exception:
            out.setdefault("answer", out.get("answer_vi") or out.get("error_message") or "")
        out.setdefault("stats", {"total_rows": len(rows)} if rows else None)

    diag_suggs = (out.get("failure_diagnosis") or {}).get("suggested_questions") or []
    base_suggs = _suggest_followups(out)
    merged_suggs: list[str] = []
    for s in [*diag_suggs, *base_suggs]:
        if s and s not in merged_suggs:
            merged_suggs.append(s)
        if len(merged_suggs) >= 4:
            break
    out["suggestions"] = merged_suggs
    out["intent_key"] = (
        "vn_text2sql_sql"
        if action == "execute_sql"
        else "vn_text2sql_refuse"
        if action == "refuse"
        else "vn_text2sql_clarify"
        if action == "clarify"
        else "vn_text2sql"
    )
    return out


_STORE_SCOPE_MAP: dict[int, tuple[str, tuple[str, ...]]] = {
    1: ("Cửa hàng Q.1 — Bến Nghé", ("q.1", "q1", "quan 1", "ben nghe")),
    2: ("Cửa hàng Q.3 — Võ Thị Sáu", ("q.3", "q3", "quan 3", "vo thi sau")),
    3: ("Cửa hàng Q.5 — Chợ Lớn", ("q.5", "q5", "quan 5", "cho lon")),
    4: ("Cửa hàng Q.7 — Phú Mỹ Hưng", ("q.7", "q7", "quan 7", "phu my hung")),
    5: ("Cửa hàng Bình Thạnh — Hàng Xanh", ("binh thanh", "hang xanh")),
    6: ("Cửa hàng Phú Nhuận — Phan Xích Long", ("phu nhuan", "phan xich long")),
    7: ("Cửa hàng Tân Bình — Cộng Hòa", ("tan binh", "cong hoa")),
    8: ("Cửa hàng Gò Vấp — Quang Trung", ("go vap", "quang trung")),
    9: ("Cửa hàng TP. Thủ Đức — Thảo Điền", ("thu duc", "thao dien")),
    10: ("Cửa hàng Q.10 — Ba Tháng Hai", ("q.10", "q10", "quan 10", "ba thang hai")),
}

_PLAN_SCOPE_META: dict[str, tuple[str | None, str | None]] = {}

_HQ_FINANCE_RESTRICTED_RE = re.compile(
    r"\b(bang can doi ke toan|tai san va no|thanh khoan|tien gui ngan hang|so du ngan hang|"
    r"du no vay|khoan vay|can doi so phat sinh|quyet toan thue|von luu dong|chu ky chuyen doi tien mat|\bccc\b)\b"
)

_CROSS_STORE_COMPARE_RE = re.compile(
    r"\b(toan chuoi|tat ca (cac )?(cua hang|chi nhanh)|so sanh (giua )?(cac )?(cua hang|chi nhanh)|"
    r"cua hang nao cao nhat|cua hang nao thap nhat|chi nhanh nao cao nhat|chi nhanh nao thap nhat)\b"
)

_CHAIN_ONLY_EXCEPTION_RE = re.compile(
    r"\b(bang can doi ke toan|tai san va no|thanh khoan|tien gui ngan hang|can doi so phat sinh|"
    r"nha cung cap|nganh hang|danh muc san pham|gia ban niem yet|han su dung ngan nhat|"
    r"quyet toan thue|hang thanh vien|khach hang b2b|lien chi nhanh|dieu chuyen)\b"
)


def _resolve_store_id(store_name: str | None) -> tuple[int | None, str]:
    s = str(store_name or "").strip()
    if not s:
        return None, ""
    s_norm, _ = _normalize_with_spans(s)
    for sid, (canon, aliases) in _STORE_SCOPE_MAP.items():
        c_norm, _ = _normalize_with_spans(canon)
        if s_norm == c_norm or any(a in s_norm for a in aliases):
            return sid, canon
    return None, s


def _detect_mentioned_stores(q_norm: str) -> set[int]:
    found: set[int] = set()
    for sid, (_, aliases) in _STORE_SCOPE_MAP.items():
        for a in aliases:
            if re.search(rf"(?<!\w){re.escape(a)}(?!\w)", q_norm):
                found.add(sid)
                break
    return found


def _apply_store_scope(
    q_raw: str,
    q_eff: str,
    scope_store: str | None,
    scope_role: str | None,
) -> tuple[str, str, str, dict[str, Any] | None]:
    """Enforce store-level data scope when viewing a single store (while keeping chain exceptions explicit).

    Returns `(scoped_q_eff, scope_evidence, scope_notice_vi, refusal_payload_or_None)`.
    """
    sid, canon_store = _resolve_store_id(scope_store)
    if sid is None:
        return q_eff, "", "", None

    q_norm, _ = _normalize_with_spans(q_eff)
    mentioned = _detect_mentioned_stores(q_norm)
    is_store_mgr = str(scope_role or "").strip().lower() == "store_mgr"

    # Cross-store isolation for Store Manager when explicitly asking about another store or chain-wide HQ finance
    other_stores = mentioned - {sid}
    if is_store_mgr and other_stores:
        other_names = ", ".join(_STORE_SCOPE_MAP[o][0] for o in sorted(other_stores))
        msg = (
            f"Bạn đang ở **Góc nhìn Cửa hàng trưởng — {canon_store}**, chỉ được xem dữ liệu của chi nhánh mình "
            f"(không bao gồm {other_names}). Để xem chi nhánh khác hoặc so sánh toàn chuỗi, vui lòng chuyển sang "
            "**Góc nhìn Chủ doanh nghiệp (Toàn chuỗi)** ở thanh trên cùng."
        )
        return q_eff, "", "", {
            "requires_confirmation": False,
            "plan_id": None,
            "action": "refuse",
            "question": q_raw,
            "effective_question": q_eff,
            "answer_vi": msg,
            "answer": msg,
            "ast_valid": False,
            "rows": [],
            "columns": [],
            "row_count": 0,
            "error_category": "store_scope_restricted",
            "error_message": msg,
            "scope_store": canon_store,
            "scope_notice_vi": f"Giới hạn phạm vi chi nhánh: chỉ hiển thị dữ liệu của {canon_store}.",
            "suggestions": [
                f"Tổng doanh thu thuần và lợi nhuận gộp của {canon_store} trong tháng 11/2026.",
                f"Top 5 sản phẩm có tồn kho khả dụng cao nhất tại {canon_store} hiện tại.",
                f"Liệt kê các lô hàng sắp hết hạn trong 7 ngày tới tại {canon_store}.",
            ],
            "intent_key": "vn_text2sql_refuse",
        }

    if is_store_mgr and _HQ_FINANCE_RESTRICTED_RE.search(q_norm) and not mentioned:
        msg = (
            f"Bạn đang ở **Góc nhìn Cửa hàng trưởng — {canon_store}**. Số dư ngân hàng tập trung, bảng cân đối kế toán, "
            "khoản vay và quyết toán thuế toàn doanh nghiệp thuộc quyền quản trị cấp **Chủ doanh nghiệp / CFO**. "
            f"Bạn có thể hỏi doanh thu, lợi nhuận gộp, chi phí vận hành hoặc tồn kho riêng của **{canon_store}**."
        )
        return q_eff, "", "", {
            "requires_confirmation": False,
            "plan_id": None,
            "action": "refuse",
            "question": q_raw,
            "effective_question": q_eff,
            "answer_vi": msg,
            "answer": msg,
            "ast_valid": False,
            "rows": [],
            "columns": [],
            "row_count": 0,
            "error_category": "store_scope_restricted",
            "error_message": msg,
            "scope_store": canon_store,
            "scope_notice_vi": f"Bảo mật phân quyền chi nhánh: ẩn tài chính tập trung Hội sở đối với {canon_store}.",
            "suggestions": [
                f"Tổng chi phí hoạt động của {canon_store} trong tháng 11/2026 là bao nhiêu?",
                f"Tổng doanh thu thuần và lợi nhuận gộp của {canon_store} trong tháng 11/2026.",
                f"Top 5 sản phẩm bị khách trả lại nhiều nhất tại {canon_store} trong tháng 11/2026.",
            ],
            "intent_key": "vn_text2sql_refuse",
        }

    if is_store_mgr and _CROSS_STORE_COMPARE_RE.search(q_norm) and sid not in mentioned:
        msg = (
            f"Bạn đang ở **Góc nhìn Cửa hàng trưởng — {canon_store}**, không hỗ trợ xếp hạng hay so sánh chéo các chi nhánh khác. "
            "Để so sánh toàn chuỗi 10 cửa hàng, vui lòng chuyển sang **Góc nhìn Chủ doanh nghiệp (Toàn chuỗi)**."
        )
        return q_eff, "", "", {
            "requires_confirmation": False,
            "plan_id": None,
            "action": "refuse",
            "question": q_raw,
            "effective_question": q_eff,
            "answer_vi": msg,
            "answer": msg,
            "ast_valid": False,
            "rows": [],
            "columns": [],
            "row_count": 0,
            "error_category": "store_scope_restricted",
            "error_message": msg,
            "scope_store": canon_store,
            "scope_notice_vi": f"Giới hạn phạm vi chi nhánh: chỉ hiển thị dữ liệu của {canon_store}.",
            "suggestions": [
                f"Tổng doanh thu thuần của {canon_store} theo từng kênh bán trong tháng 11/2026.",
                f"Top 5 sản phẩm có tồn kho khả dụng cao nhất tại {canon_store} hiện tại.",
                f"Liệt kê các lô hàng sắp hết hạn trong 7 ngày tới tại {canon_store}.",
            ],
            "intent_key": "vn_text2sql_refuse",
        }

    # Chain-only exception entities (no store_id column in DB) -> allow cleanly with explicit notice
    if _CHAIN_ONLY_EXCEPTION_RE.search(q_norm) and not mentioned:
        notice = (
            f"Ngoại lệ phạm vi toàn chuỗi: câu hỏi này thuộc dữ liệu dùng chung toàn hệ thống "
            f"(không tách riêng theo từng chi nhánh ngoài {canon_store})."
        )
        return q_eff, "", notice, None

    # Store-scoped query: inject exact store_id/warehouse_id constraint into prompt & question
    scope_evidence = (
        f"[PHẠM VI CHI NHÁNH BẮT BUỘC] Người dùng đang chọn phạm vi riêng của '{canon_store}' "
        f"(store_id = {sid}, warehouse_id = {sid}). Mọi truy vấn trên bảng có `store_id` hoặc `warehouse_id` "
        f"PHẢI lọc đúng `store_id = {sid}` (hoặc `warehouse_id = {sid}`); không gộp các chi nhánh khác."
    )
    scoped_q = q_eff
    if sid not in mentioned and not re.search(r"\b(tung cua hang|theo cua hang|toan chuoi|cac cua hang)\b", q_norm):
        scoped_q = q_eff.rstrip("?.! ") + f" tại {canon_store}"
    notice = f"Phạm vi chi nhánh đang bật: chỉ hiển thị dữ liệu của {canon_store}."
    return scoped_q, scope_evidence, notice, None


def _filter_tool_rows_by_store(tool_res: dict[str, Any], scope_store: str | None) -> dict[str, Any]:
    sid, canon_store = _resolve_store_id(scope_store)
    if sid is None or not isinstance(tool_res, dict):
        return tool_res
    rows = tool_res.get("rows")
    if isinstance(rows, list) and rows and isinstance(rows[0], dict) and "store" in rows[0]:
        filtered = [
            r for r in rows
            if r.get("store") == canon_store or r.get("target_store") == canon_store
        ]
        tool_res["rows"] = filtered
        tool_res["row_count"] = len(filtered)
        tool_res["scope_store"] = canon_store
        tool_res["scope_notice_vi"] = (
            f"Phạm vi chi nhánh: đã lọc kết quả công cụ riêng cho {canon_store} "
            "(giữ lại các dòng luân chuyển liên chi nhánh có liên quan)."
        )
    elif canon_store:
        tool_res["scope_store"] = canon_store
        tool_res["scope_notice_vi"] = (
            f"Ngoại lệ phạm vi toàn chuỗi: mô hình dự báo / công cụ này tính trên toàn hệ thống "
            f"(không tách riêng cho {canon_store})."
        )
    return tool_res


def _retrieve_verified_memory(question: str) -> tuple[str, list[tuple[str, str]], list[dict[str, Any]]]:
    """Fetch top-2 human-verified few-shot examples from local SQLite to guide SQL generation."""
    try:
        from .feedback import retrieve_verified_examples

        picked = retrieve_verified_examples(question, top_k=2, min_score=0.18)
    except (sqlite3.Error, ImportError, OSError):
        return "", [], []
    if not picked:
        return "", [], []
    lines = ["[Ví dụ chuẩn đã được quản trị viên xác thực — ưu tiên tuân thủ cấu trúc SQL mẫu]"]
    pairs: list[tuple[str, str]] = []
    meta: list[dict[str, Any]] = []
    for ex in picked:
        lines.append(f"- Mẫu: {ex['question_vi']} => SQL: {ex['sql_text']}")
        pairs.append((str(ex["question_vi"]), str(ex["sql_text"])))
        meta.append({"example_id": ex["example_id"], "question_vi": ex["question_vi"], "score": ex["score"]})
    return "\n".join(lines), pairs, meta


def handle_chat_payload(
    payload: dict[str, Any],
    *,
    snapshot_data: dict[str, Any] | None = None,
) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise ValueError("Yêu cầu chat phải là đối tượng JSON.")
    q_raw = str(payload.get("question") or "").strip()
    if not q_raw:
        raise ValueError("Câu hỏi không được để trống.")

    scope_store = str(payload.get("scope_store") or "").strip() or None
    scope_role = str(payload.get("scope_role") or "").strip() or None

    q_eff, learned_rules = _apply_synonyms(q_raw)
    q_eff, scope_evidence, scope_notice, refusal = _apply_store_scope(q_raw, q_eff, scope_store, scope_role)
    if refusal is not None:
        return refusal

    if bool(payload.get("allow_tools", False)):
        tool_res = _try_non_sql_analytical_tool(q_raw, q_eff, snapshot_data, learned_rules)
        if tool_res is not None:
            tool_res = _filter_tool_rows_by_store(tool_res, scope_store)
            sid = payload.get("session_id")
            if sid:
                tool_res["history_turns"] = get_service().record_external_turn(sid, q_eff)
            return tool_res

    mem_evidence, mem_pairs, mem_meta = _retrieve_verified_memory(q_eff)
    combined_evidence = "\n".join(x for x in (scope_evidence, mem_evidence) if x)
    res = get_service().chat(
        question=q_raw,
        effective_question=q_eff,
        learned_rules=learned_rules,
        extra_evidence=combined_evidence,
        verified_few_shots=mem_pairs,
        session_id=payload.get("session_id"),
        config=str(payload.get("config") or "B5"),
        model=payload.get("model"),
        top_k=int(payload.get("top_k", 10)),
        few_shot_k=int(payload.get("few_shot_k", 4)),
        reset_session=bool(payload.get("reset_session", False)),
    )
    res["learned_examples_used"] = mem_meta
    if scope_store:
        res["scope_store"] = scope_store
    if scope_notice:
        res["scope_notice_vi"] = scope_notice
    return _enrich_sql_response(res)


def handle_prepare_payload(
    payload: dict[str, Any],
    *,
    snapshot_data: dict[str, Any] | None = None,
) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise ValueError("Yêu cầu chuẩn bị truy vấn phải là đối tượng JSON.")
    q_raw = str(payload.get("question") or "").strip()
    if not q_raw:
        raise ValueError("Câu hỏi không được để trống.")

    scope_store = str(payload.get("scope_store") or "").strip() or None
    scope_role = str(payload.get("scope_role") or "").strip() or None

    q_eff, learned_rules = _apply_synonyms(q_raw)
    q_eff, scope_evidence, scope_notice, refusal = _apply_store_scope(q_raw, q_eff, scope_store, scope_role)
    if refusal is not None:
        return refusal

    if bool(payload.get("allow_tools", False)):
        tool_res = _try_non_sql_analytical_tool(q_raw, q_eff, snapshot_data, learned_rules)
        if tool_res is not None:
            tool_res = _filter_tool_rows_by_store(tool_res, scope_store)
            sid = payload.get("session_id")
            if sid:
                tool_res["history_turns"] = get_service().record_external_turn(sid, q_eff)
            return tool_res

    mem_evidence, mem_pairs, mem_meta = _retrieve_verified_memory(q_eff)
    combined_evidence = "\n".join(x for x in (scope_evidence, mem_evidence) if x)
    res = get_service().prepare(
        question=q_raw,
        effective_question=q_eff,
        learned_rules=learned_rules,
        extra_evidence=combined_evidence,
        verified_few_shots=mem_pairs,
        session_id=payload.get("session_id"),
        config=str(payload.get("config") or "B5"),
        model=payload.get("model"),
        top_k=int(payload.get("top_k", 10)),
        few_shot_k=int(payload.get("few_shot_k", 4)),
        reset_session=bool(payload.get("reset_session", False)),
    )
    res["learned_examples_used"] = mem_meta
    if scope_store:
        res["scope_store"] = scope_store
    if scope_notice:
        res["scope_notice_vi"] = scope_notice
    if res.get("requires_confirmation") and res.get("plan_id") and (scope_store or scope_notice):
        if len(_PLAN_SCOPE_META) > 200:
            _PLAN_SCOPE_META.clear()
        _PLAN_SCOPE_META[str(res["plan_id"])] = (scope_store, scope_notice)
    if not res.get("requires_confirmation"):
        return _enrich_sql_response(res)
    labels = _merged_column_labels(res.get("referenced_tables"))
    res["column_labels"] = labels
    res["mode"] = f"VN-Text2SQL ({res.get('config', 'B5')} · {res.get('model', 'LLM')}) — RAG 68 bảng · Xác thực AST"
    try:
        from .ux_presenter import build_understanding_summary

        res["understanding_summary"] = build_understanding_summary(
            question=str(res.get("question") or q_raw),
            effective_question=str(res.get("effective_question") or q_eff),
            sql=res.get("sql"),
            catalog=get_service().catalog,
            query_plan=res.get("query_plan"),
            referenced_tables=res.get("referenced_tables"),
            glossary_terms=res.get("glossary_terms"),
            value_hints=res.get("value_hints"),
            ast_valid=bool(res.get("ast_valid", True)),
            semantic_valid=bool(res.get("semantic_valid", True)),
            repair_attempts=int(res.get("repair_attempts") or 0),
            column_labels=labels,
        )
    except Exception:
        pass
    return res


def handle_execute_payload(payload: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(payload, dict) or not isinstance(payload.get("plan_id"), str):
        raise ValueError("plan_id không hợp lệ.")
    pid = payload["plan_id"]
    res = get_service().execute_plan(pid)
    scoped = _PLAN_SCOPE_META.pop(pid, None)
    if scoped:
        if scoped[0]:
            res["scope_store"] = scoped[0]
        if scoped[1]:
            res["scope_notice_vi"] = scoped[1]
    return _enrich_sql_response(res)


def handle_reset_session_payload(payload: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise ValueError("Payload không hợp lệ.")
    sid = payload.get("session_id")
    if sid is not None and not isinstance(sid, str):
        raise ValueError("session_id không hợp lệ.")
    cleared = get_service().reset_session(sid)
    return {"ok": True, "cleared": cleared}


def handle_sql_run_payload(payload: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise ValueError("Yêu cầu chạy SQL phải là đối tượng JSON.")
    q_raw = payload.get("question")
    return get_service().run_sql(
        sql=str(payload.get("sql") or ""),
        enforce_limit=bool(payload.get("enforce_limit", True)),
        question=str(q_raw).strip() if isinstance(q_raw, str) and q_raw.strip() else None,
    )
