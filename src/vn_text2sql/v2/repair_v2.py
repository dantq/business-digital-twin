"""Task 4: Typed Execution-Guided Repair Engine (max 2 rounds, mandatory AST + Permission + Fan-Out re-check).

Security invariants:
- Every repair strategy is strictly bounded to read-only SELECT/WITH queries over the 68 allowed tables.
- Repair is NEVER allowed to drop security/business filters or bypass `validate_sql_ast` / `retail_chat_reader`.
- Repair is NEVER triggered solely because a valid query returned 0 rows.
"""

from __future__ import annotations

import re
from typing import Any

from ..ast_guard import validate_sql_ast, validate_sql_semantics
from ..fk_graph import ForeignKeyGraph
from ..llm_client import BaseLLMClient, extract_sql_from_llm_output
from ..schema_catalog import SchemaCatalog
from .contracts import QueryPlanV2, RepairStepTrace, RetrievalContextV2
from .fanout_guard import detect_fanout_traps
from .plan_sql_consistency import check_plan_sql_consistency

_UNKNOWN_COL_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"Unknown column:\s*([a-zA-Z0-9_]+)", re.I),
    re.compile(r"Column ['\"]([a-zA-Z0-9_]+)['\"] could not be resolved", re.I),
    re.compile(r"column\s+(?:[a-zA-Z0-9_]+\.)?([a-zA-Z0-9_]+)\s+does not exist", re.I),
)


def _tables_in_sql(sql: str, dialect: str = "postgres") -> list[str]:
    """Extract schema-qualified tables referenced in SQL via SQLGlot AST (fallback empty)."""
    try:
        import sqlglot
        from sqlglot import exp as sg_exp

        tree = sqlglot.parse_one(str(sql or "").strip().rstrip(";"), read=dialect)
        ctes = {str(c.alias).lower() for c in tree.find_all(sg_exp.CTE) if c.alias}
        out: list[str] = []
        for t in tree.find_all(sg_exp.Table):
            tn = f"{t.db}.{t.name}".lower() if t.db else str(t.name).lower()
            if (t.db or tn not in ctes) and tn and tn not in out:
                out.append(tn)
        return out
    except Exception:
        return []


def _table_aliases_in_sql(sql: str, dialect: str = "postgres") -> list[tuple[str, str]]:
    """Return `(table_name_lower, alias_or_name)` pairs in FROM/JOIN order."""
    try:
        import sqlglot
        from sqlglot import exp as sg_exp

        tree = sqlglot.parse_one(str(sql or "").strip().rstrip(";"), read=dialect)
        ctes = {str(c.alias).lower() for c in tree.find_all(sg_exp.CTE) if c.alias}
        out: list[tuple[str, str]] = []
        seen: set[tuple[str, str]] = set()
        for t in tree.find_all(sg_exp.Table):
            tn = f"{t.db}.{t.name}".lower() if t.db else str(t.name).lower()
            if not t.db and tn in ctes:
                continue
            alias = str(t.alias or t.name).strip()
            pair = (tn, alias)
            if tn and pair not in seen:
                seen.add(pair)
                out.append(pair)
        return out
    except Exception:
        return []


def _deterministic_ast_fix(
    sql: str,
    error_code: str | None,
    error_message: str | None,
    catalog: SchemaCatalog,
) -> tuple[str | None, str]:
    """Apply safe, read-only, deterministic SQLGlot AST fixes before spending an LLM repair call.

    Handles three high-frequency mechanical glitches:
    1. Replacing `CURRENT_DATE` / `CURRENT_TIMESTAMP` / `NOW()` with the dataset's pinned `catalog.as_of`.
    2. Auto-qualifying an unqualified allowed table name (e.g. `customer_profiles` -> `master.customer_profiles`)
       when it maps uniquely to a single allowed table in `catalog.tables` (never touches forbidden tables).
    3. Qualifying an ambiguous unqualified column (e.g. `id` present in both `inventory.lots l` and
       `master.products p`) to the primary `FROM` table's alias when that table owns the column.

    Returns `(fixed_sql_or_None, reason_tag)`. Every returned SQL is guaranteed to pass `validate_sql_ast`.
    """
    code = str(error_code or "").lower()
    err = str(error_message or "")
    raw_sql = str(sql or "").strip().rstrip(";")
    if not raw_sql:
        return None, ""

    try:
        import sqlglot
        from sqlglot import exp as sg_exp

        tree = sqlglot.parse_one(raw_sql, read=catalog.dialect)
    except Exception:
        return None, ""

    changed = False
    reason = ""
    as_of_date = str(getattr(catalog, "as_of", "2026-12-16"))[:10]

    # 1. Replace dynamic CURRENT_DATE / CURRENT_TIMESTAMP / NOW() with pinned catalog.as_of
    #    and normalize plural INTERVAL units (DAYS -> DAY, etc.) to match ALLOWED_TIME_UNITS
    _PLURAL_UNITS = {
        "DAYS": "DAY",
        "WEEKS": "WEEK",
        "MONTHS": "MONTH",
        "YEARS": "YEAR",
        "HOURS": "HOUR",
        "MINUTES": "MINUTE",
        "SECONDS": "SECOND",
        "QUARTERS": "QUARTER",
    }
    if code == "disallowed_construct" or re.search(r"\b(current_date|current_timestamp|now\s*\(\s*\)|interval)\b", raw_sql, re.I):
        for node in list(tree.find_all(sg_exp.CurrentDate)):
            node.replace(sg_exp.Cast(this=sg_exp.Literal.string(as_of_date), to=sg_exp.DataType.build("DATE")))
            changed = True
            reason = "pin_current_date"
        for node in list(tree.find_all(sg_exp.CurrentTimestamp)):
            node.replace(
                sg_exp.Cast(
                    this=sg_exp.Literal.string(f"{as_of_date} 23:59:59+07"),
                    to=sg_exp.DataType.build("TIMESTAMPTZ"),
                )
            )
            changed = True
            reason = reason or "pin_current_timestamp"
        for node in list(tree.find_all(sg_exp.Anonymous)):
            if str(node.name or "").lower() == "now" and not node.expressions:
                node.replace(
                    sg_exp.Cast(
                        this=sg_exp.Literal.string(f"{as_of_date} 23:59:59+07"),
                        to=sg_exp.DataType.build("TIMESTAMPTZ"),
                    )
                )
                changed = True
                reason = reason or "pin_now_timestamp"
        for node in list(tree.find_all(sg_exp.Interval)):
            unit_node = node.args.get("unit")
            if isinstance(unit_node, sg_exp.Var):
                sing = _PLURAL_UNITS.get(str(unit_node.name or "").upper())
                if sing:
                    unit_node.set("this", sing)
                    changed = True
                    reason = reason or "normalize_interval_unit"

    # 2. Auto-qualify unqualified allowed table names (only when unique in allowed catalog)
    if code in {"forbidden_table", "schema_qualification_error"}:
        ctes = {str(c.alias).lower() for c in tree.find_all(sg_exp.CTE) if c.alias}
        bare_to_full: dict[str, list[str]] = {}
        for full_t in catalog.tables:
            if "." in full_t:
                schema_part, bare_part = full_t.split(".", 1)
                bare_to_full.setdefault(bare_part.lower(), []).append(full_t)
        for tbl in list(tree.find_all(sg_exp.Table)):
            if not tbl.db and tbl.name:
                bname = str(tbl.name).lower()
                if bname in ctes:
                    continue
                matches = bare_to_full.get(bname, [])
                if len(matches) == 1:
                    sch, real_name = matches[0].split(".", 1)
                    tbl.set("db", sg_exp.to_identifier(sch))
                    tbl.set("this", sg_exp.to_identifier(real_name))
                    changed = True
                    reason = reason or "auto_qualify_table"

    # 3. Auto-qualify ambiguous unqualified column (e.g. `id` across joined tables) to primary FROM table alias
    if code == "schema_qualification_error":
        missing_col: str | None = None
        for pat in _UNKNOWN_COL_PATTERNS:
            m = pat.search(err)
            if m:
                missing_col = m.group(1).strip().lower()
                break
        if missing_col:
            for sel in list(tree.find_all(sg_exp.Select)):
                from_clause = sel.args.get("from") or sel.args.get("from_")
                if from_clause is None or not isinstance(from_clause.this, sg_exp.Table):
                    continue
                primary_tbl_node = from_clause.this
                primary_full = (
                    f"{primary_tbl_node.db}.{primary_tbl_node.name}".lower()
                    if primary_tbl_node.db
                    else str(primary_tbl_node.name).lower()
                )
                primary_alias = str(primary_tbl_node.alias or primary_tbl_node.name).strip()
                if not primary_alias or primary_full not in catalog.tables:
                    continue
                primary_cols = {c.lower() for c in catalog.tables[primary_full].column_names()}
                if missing_col not in primary_cols:
                    continue
                # Confirm at least one joined table in this SELECT also owns `missing_col`
                joined_owners = 0
                for j in sel.args.get("joins") or []:
                    if isinstance(j.this, sg_exp.Table):
                        jt = f"{j.this.db}.{j.this.name}".lower() if j.this.db else str(j.this.name).lower()
                        if jt in catalog.tables and any(c.lower() == missing_col for c in catalog.tables[jt].column_names()):
                            joined_owners += 1
                if joined_owners < 1:
                    continue
                # Qualify unqualified occurrences of `missing_col` belonging directly to this SELECT scope
                for col_node in list(sel.find_all(sg_exp.Column)):
                    if col_node.find_ancestor(sg_exp.Select) is not sel:
                        continue
                    if not col_node.table and str(col_node.name or "").lower() == missing_col:
                        col_node.set("table", sg_exp.to_identifier(primary_alias))
                        changed = True
                        reason = reason or f"disambiguate_column:{missing_col}"

    if not changed:
        return None, ""

    candidate_sql = tree.sql(dialect=catalog.dialect)
    ast_check = validate_sql_ast(candidate_sql, catalog, enforce_limit=False)
    if ast_check.valid:
        return ast_check.normalized_sql or candidate_sql, reason
    return None, ""


def _column_owner_hint(
    error_message: str,
    catalog: SchemaCatalog,
    *,
    failed_sql: str = "",
    fk_graph: ForeignKeyGraph | None = None,
) -> str:
    """Provide verified table-column ownership, ambiguous-alias, FK join, and date/text type hints for repair."""
    hints: list[str] = []
    err = str(error_message or "")
    used_tbls = _tables_in_sql(failed_sql, dialect=catalog.dialect) if failed_sql else []
    tbl_aliases = _table_aliases_in_sql(failed_sql, dialect=catalog.dialect) if failed_sql else []
    as_of_date = str(getattr(catalog, "as_of", "2026-12-16"))[:10]

    # 0. Dynamic CURRENT_DATE / NOW() hint
    if re.search(r"\b(current_date|current_timestamp|now\s*\(\s*\))\b", failed_sql or "", re.I) or "currentdate" in err.lower():
        hints.append(
            f"GỢI Ý NGÀY THAM CHIẾU: Không được dùng `CURRENT_DATE`/`NOW()`. "
            f"Mốc dữ liệu hệ thống chốt tại `{as_of_date}` — hãy thay bằng `CAST('{as_of_date}' AS DATE)` (hoặc `DATE '{as_of_date}'`)."
        )

    # 1. Type mismatch hint (e.g. comparing TEXT id against DATE/TIMESTAMP)
    if re.search(r"operator does not exist:\s*(?:text\s*[<>=]+\s*date|date\s*[<>=]+\s*text|timestamp.*text|text.*timestamp)", err, re.I):
        hints.append(
            "GỢI Ý KIỂU DỮ LIỆU: Cột `id` là mã định danh kiểu TEXT, KHÔNG phải ngày tháng. "
            "Nếu truy vấn trên bảng tổng hợp (`dashboard_cache.*`/`analytics.*`), dùng trực tiếp cột `day` và KHÔNG JOIN `simulation.events`. "
            "Nếu truy vấn trên bảng chứng từ (`finance.tax_settlements`, `procurement.purchase_orders`, ...), hãy `JOIN simulation.events e ON e.id = <bảng>.id` và lọc theo `e.occurred_at`."
        )

    # 2. Unknown / unresolved / ambiguous column hint
    missing_col: str | None = None
    for pat in _UNKNOWN_COL_PATTERNS:
        m = pat.search(err)
        if m:
            missing_col = m.group(1).strip().lower()
            break
    if not missing_col:
        return "\n".join(hints)

    # 2a. Check AMBIGUOUS COLUMN FIRST: column exists in >= 2 tables currently in FROM/JOIN!
    owners_in_used = [
        (tbl, alias)
        for tbl, alias in tbl_aliases
        if tbl in catalog.tables and any(c.lower() == missing_col for c in catalog.tables[tbl].column_names())
    ]
    if len(owners_in_used) >= 2:
        alias_desc = ", ".join(f"`{tbl}` (alias `{alias}`)" for tbl, alias in owners_in_used)
        example_pref = f"`{owners_in_used[0][1]}.{missing_col}`"
        hints.append(
            f"LỖI NHẬP NHẰNG CỘT (AMBIGUOUS COLUMN): Cột `{missing_col}` tồn tại ĐỒNG THỜI ở nhiều bảng đang JOIN: {alias_desc}. "
            f"BẮT BUỘC ghi rõ tiền tố alias bảng (ví dụ {example_pref}) tại MỌI vị trí `SELECT`, `WHERE`, `GROUP BY`, `ORDER BY`."
        )
        return "\n".join(hints)

    if used_tbls:
        real_cols = [
            f"{t}({', '.join(catalog.tables[t].column_names())})"
            for t in used_tbls
            if t in catalog.tables
        ]
        if real_cols:
            hints.append("Cột thực tế của bảng đang dùng trong SQL: " + "; ".join(real_cols) + ".")

    if missing_col == "occurred_at":
        hints.append(
            "GỢI Ý CỘT XÁC MINH: Cột `occurred_at` KHÔNG tồn tại ở bảng chứng từ mà CHỈ thuộc về bảng `simulation.events`. "
            "Hãy thêm `JOIN simulation.events e ON e.id = <bảng_chứng_từ>.id` và lọc theo `e.occurred_at`."
        )
        return "\n".join(hints)

    if missing_col == "name":
        hints.append(
            "GỢI Ý CỘT XÁC MINH: Bảng đang dùng KHÔNG có cột `name`. "
            "Hãy BỎ cột `name` khỏi mệnh đề `SELECT` (chỉ chọn các cột thực có như `id`, `total`, `outstanding`, `account_code`, `balance`), "
            "trừ khi câu hỏi yêu cầu rõ tên thực thể thì mới JOIN bảng danh mục qua khóa ngoại xác minh."
        )
        return "\n".join(hints)

    owner_tbls = [
        tbl
        for tbl, spec in sorted(catalog.tables.items())
        if any(c.lower() == missing_col for c in spec.column_names())
    ]
    if owner_tbls:
        owners_str = "; ".join(
            f"{tbl}({', '.join(catalog.tables[tbl].column_names()[:8])})"
            for tbl in owner_tbls[:5]
        )
        fk_note = ""
        if fk_graph is not None and used_tbls:
            cand_tables = list(dict.fromkeys(used_tbls + owner_tbls[:3]))
            fk_txt = fk_graph.format_join_hints(cand_tables)
            if fk_txt:
                fk_note = f" Đường nối FK liên quan: {fk_txt}"
        hints.append(
            f"GỢI Ý CỘT XÁC MINH: Cột `{missing_col}` KHÔNG thuộc bảng đang dùng mà thuộc về: {owners_str}. "
            f"Hãy truy vấn trực tiếp hoặc JOIN đúng bảng sở hữu cột `{missing_col}`.{fk_note}"
        )
    return "\n".join(hints)


def classify_repair_strategy(error_code: str) -> str:
    """Map an AST/EXPLAIN/Consistency error code to a targeted repair strategy."""
    code = str(error_code or "").lower()
    if "spurious_events_join_on_rollup" in code:
        return "rollup_repair"
    if "text_id_date_comparison" in code:
        return "join_repair"
    if "returns_category_fanout_join" in code:
        return "fanout_repair"
    if any(k in code for k in ("fanout", "sibling_multi_branch")):
        return "fanout_repair"
    if any(k in code for k in ("syntax", "parse", "empty_sql")):
        return "syntax_repair"
    if any(k in code for k in ("undefined_column", "undefined_table", "schema", "forbidden", "qualification")):
        return "schema_repair"
    if any(k in code for k in ("join", "event_time")):
        return "join_repair"
    if any(k in code for k in ("group_by", "grouping")):
        return "group_by_repair"
    if any(k in code for k in ("window", "cte", "rank")):
        return "window_repair"
    if any(k in code for k in ("month", "year", "quarter", "date", "temporal", "expired", "expiry")):
        return "temporal_repair"
    if any(k in code for k in ("filter", "hallucinated", "currency", "having", "value")):
        return "filter_repair"
    if any(k in code for k in ("projection", "limit", "order", "account_code", "existence_check")):
        return "projection_repair"
    if any(k in code for k in ("agg", "margin", "double_multiplied", "ratio")):
        return "aggregation_repair"
    return "execution_repair"


def build_typed_repair_messages(
    *,
    question_vi: str,
    failed_sql: str,
    error_code: str,
    error_message: str,
    context: RetrievalContextV2,
    plan: QueryPlanV2 | None,
    catalog: SchemaCatalog,
    fk_graph: ForeignKeyGraph | None = None,
) -> list[dict[str, str]]:
    """Build an evidence-backed, strategy-specific Vietnamese repair prompt."""
    strategy = classify_repair_strategy(error_code)

    strategy_guidance = {
        "rollup_repair": (
            "LỖI JOIN THỪA `simulation.events` VÀO BẢNG TỔNG HỢP: Xóa bỏ hoàn toàn `simulation.events` khỏi câu SQL. "
            "Chỉ truy vấn bảng tổng hợp (`dashboard_cache.daily_retail` / `daily_products` / `daily_cash` / `analytics.*`), "
            "dùng trực tiếp cột `day` cho `WHERE` và `DATE_TRUNC('month', day)::date`."
        ),
        "fanout_repair": (
            "LỖI FAN-OUT JOIN: Không tính SUM/AVG cột bảng cha khi JOIN trực tiếp bảng con 1-N. "
            "Hãy tách mỗi nhánh bảng con thành CTE đã GROUP BY trước rồi mới JOIN."
        ),
        "syntax_repair": "LỖI CÚ PHÁP SQL: Sửa cú pháp PostgreSQL 18 hợp lệ, chỉ trả về duy nhất 1 câu SELECT/WITH.",
        "schema_repair": (
            "LỖI BẢNG/CỘT: Chỉ dùng đúng tên bảng có schema (`schema.table`) và đúng tên cột liệt kê dưới đây. "
            "Tuyệt đối không dùng cột không tồn tại hoặc cột nhạy cảm."
        ),
        "join_repair": (
            "LỖI ĐƯỜNG NỐI JOIN: Chỉ sử dụng đúng các điều kiện khóa ngoại đã xác minh bên dưới "
            "(đặc biệt nối `simulation.events e ON e.id = ...` để lọc thời gian chứng từ)."
        ),
        "group_by_repair": "LỖI GROUP BY: Mọi cột không nằm trong hàm tổng hợp ở SELECT phải có trong GROUP BY.",
        "window_repair": (
            "LỖI CTE/WINDOW: Dùng CTE với `ROW_NUMBER() OVER (PARTITION BY ... ORDER BY ... DESC) AS rn` "
            "rồi lọc `WHERE rn <= N` ở truy vấn ngoài (hoặc `SUM(...) OVER (ORDER BY ...)` cho cộng dồn)."
        ),
        "temporal_repair": (
            "LỖI THỜI GIAN: Dùng khoảng nửa mở `>= 'YYYY-MM-01' AND < 'YYYY-MM-01'` và "
            "`DATE_TRUNC('month'|'week'|'quarter', col)::date` (không dùng `EXTRACT`)."
        ),
        "filter_repair": (
            "LỖI ĐIỀU KIỆN LỌC: Giữ chính xác giá trị thực thể, khoảng thời gian và đơn vị VND (`triệu = 1e6`, `tỷ = 1e9`) "
            "theo đúng câu hỏi; không bỏ điều kiện lọc bắt buộc và không chép lọc thừa."
        ),
        "projection_repair": (
            "LỖI CỘT CHIẾU / SẮP XẾP / LIMIT: Sửa trực tiếp mệnh đề `SELECT` theo đúng yêu cầu chi tiết ở dòng Mã lỗi "
            "(ví dụ thêm cột định danh `account_code` cùng `balance`, hoặc đổi `SELECT COUNT(*)`/`EXISTS(...)` sang liệt kê cột bản ghi), "
            "và bảo đảm có `ORDER BY` / `LIMIT` đúng kế hoạch."
        ),
        "aggregation_repair": (
            "LỖI HÀM TỔNG HỢP / CÔNG THỨC: Kiểm tra đúng công thức KPI từ Business Glossary "
            "(ví dụ `SUM(r.net)` thay vì `SUM(r.quantity * r.net)`, `SUM(net_sales - cogs)` cho lợi nhuận gộp)."
        ),
        "execution_repair": "LỖI THỰC THI POSTGRESQL: Kiểm tra kiểu dữ liệu (cast `::date` / `::numeric`), tránh view chậm và giữ quyền chỉ đọc.",
    }[strategy]

    # Compact schema snippet ONLY for retrieved tables
    schema_lines: list[str] = []
    for tbl in context.selected_tables[:10]:
        if tbl in catalog.tables:
            cols = ", ".join(catalog.tables[tbl].column_names())
            schema_lines.append(f"- {tbl}({cols})")

    full_fk_hints = fk_graph.format_join_hints(context.selected_tables) if fk_graph is not None else ""
    multihop_lines = [
        f"- {' -> '.join(jp.join_conditions)}"
        for jp in context.join_paths[:4]
        if jp.hops >= 2
    ]
    pitfall_lines = [f"- {p.rule_vi}" for p in context.column_pitfalls[:4]]

    sys_msg = (
        "Bạn là chuyên gia sửa lỗi SQL PostgreSQL chỉ đọc cho hệ thống VN-Text2SQL. "
        "Chỉ trả về JSON dạng {\"sql\": \"SELECT ...\"} chứa duy nhất 1 câu truy vấn SELECT/WITH an toàn. "
        "KHÔNG thay đổi phạm vi dữ liệu, KHÔNG dùng bảng/cột bị cấm, KHÔNG bỏ điều kiện lọc của câu hỏi."
    )
    user_parts = [
        f"Câu hỏi gốc: {question_vi}",
        f"Chiến lược sửa ({strategy}): {strategy_guidance}",
        f"Mã lỗi: {error_code} | Chi tiết: {error_message}",
        f"SQL bị lỗi:\n{failed_sql}",
    ]
    col_owner = _column_owner_hint(error_message, catalog, failed_sql=failed_sql, fk_graph=fk_graph)
    if col_owner:
        user_parts.append(col_owner)
    if plan is not None:
        user_parts.append(plan.render_compact_hint())
    if schema_lines:
        user_parts.append("Lược đồ được phép:\n" + "\n".join(schema_lines))
    if full_fk_hints or multihop_lines:
        fk_block = full_fk_hints
        if multihop_lines:
            fk_block = (fk_block + "\n" if fk_block else "") + "\n".join(multihop_lines)
        user_parts.append("Đường nối FK xác minh:\n" + fk_block)
    if pitfall_lines:
        user_parts.append("Lưu ý chống lỗi:\n" + "\n".join(pitfall_lines))

    return [
        {"role": "system", "content": sys_msg},
        {"role": "user", "content": "\n\n".join(user_parts)},
    ]


class TypedRepairEngine:
    """Bounded, security-preserving SQL repair engine (max 2 rounds)."""

    def __init__(
        self,
        catalog: SchemaCatalog,
        fk_graph: ForeignKeyGraph,
        llm_client: BaseLLMClient,
        executor: Any,
        *,
        max_repairs: int = 2,
    ) -> None:
        self.catalog = catalog
        self.fk_graph = fk_graph
        self.llm_client = llm_client
        self.executor = executor
        self.max_repairs = min(2, max(0, int(max_repairs)))

    def validate_candidate(
        self,
        sql: str,
        *,
        question_vi: str,
        plan: QueryPlanV2 | None,
        use_fanout_guard: bool = True,
        use_plan_consistency: bool = True,
        history_questions: list[str] | None = None,
        run_explain: bool = True,
    ) -> tuple[bool, str | None, str | None, str]:
        """Run full mandatory validation stack: AST P1 -> AST P2 -> Fan-Out -> Plan-SQL -> EXPLAIN.

        Returns `(ok, error_code, error_message, normalized_sql)`.
        """
        ast_res = validate_sql_ast(sql, self.catalog, enforce_limit=False)
        if not ast_res.valid:
            return False, ast_res.error_category or "ast_error", ast_res.error_message or "AST rejected", sql
        norm_sql = ast_res.normalized_sql or sql

        sem_res = validate_sql_semantics(
            norm_sql,
            question_vi,
            self.catalog,
            fk_graph=self.fk_graph,
            history_questions=history_questions,
        )
        if not sem_res.valid:
            return False, sem_res.error_category or "semantic_error", sem_res.error_message or "Semantic check failed", norm_sql

        if use_fanout_guard:
            col_to_tbls = {
                c.lower(): set()
                for tbl in self.catalog.tables.values()
                for c in tbl.column_names()
            }
            for tbl_name, spec in self.catalog.tables.items():
                for c in spec.column_names():
                    col_to_tbls[c.lower()].add(tbl_name.lower())
            fan_issues = detect_fanout_traps(norm_sql, dialect=self.catalog.dialect, column_to_tables=col_to_tbls)
            if fan_issues:
                return False, fan_issues[0].code, fan_issues[0].message_vi, norm_sql

        if use_plan_consistency and plan is not None:
            cons = check_plan_sql_consistency(
                plan,
                norm_sql,
                self.catalog,
                dialect=self.catalog.dialect,
                check_fanout=False,  # already checked above
            )
            if not cons.consistent:
                first_err = next((i for i in cons.issues if i.severity == "error"), cons.issues[0])
                return False, first_err.code, first_err.message_vi, norm_sql

        if run_explain and self.executor is not None:
            exp_res = self.executor.explain_sql(norm_sql)
            if not exp_res.ok:
                return False, exp_res.error_category or "explain_error", exp_res.error_message or "EXPLAIN failed", norm_sql

        return True, None, None, norm_sql

    def repair_if_needed(
        self,
        *,
        question_vi: str,
        initial_sql: str,
        context: RetrievalContextV2,
        plan: QueryPlanV2 | None,
        use_fanout_guard: bool = True,
        use_plan_consistency: bool = True,
        history_questions: list[str] | None = None,
        run_explain: bool = True,
        initial_error: tuple[str, str] | None = None,
    ) -> tuple[str, bool, str | None, str | None, list[RepairStepTrace], int, int]:
        """Validate and run up to `max_repairs` typed repair rounds with mandatory safety re-checks.

        Returns `(final_sql, is_valid, err_code, err_msg, traces, extra_prompt_tokens, extra_comp_tokens)`.
        """
        traces: list[RepairStepTrace] = []
        extra_pt = 0
        extra_ct = 0

        cur_sql = initial_sql
        cur_executable = False
        if initial_error is not None:
            ok, err_code, err_msg = False, initial_error[0], initial_error[1]
            cur_ast0 = validate_sql_ast(cur_sql, self.catalog, enforce_limit=False)
            cur_executable = bool(
                cur_ast0.valid and (not run_explain or self.executor is None or self.executor.explain_sql(cur_ast0.normalized_sql or cur_sql).ok)
            )
        else:
            ok, err_code, err_msg, cur_sql = self.validate_candidate(
                cur_sql,
                question_vi=question_vi,
                plan=plan,
                use_fanout_guard=use_fanout_guard,
                use_plan_consistency=use_plan_consistency,
                history_questions=history_questions,
                run_explain=run_explain,
            )
            cur_ast0 = validate_sql_ast(cur_sql, self.catalog, enforce_limit=False)
            cur_executable = bool(
                cur_ast0.valid and (not run_explain or self.executor is None or self.executor.explain_sql(cur_ast0.normalized_sql or cur_sql).ok)
            )

        if ok or self.max_repairs <= 0:
            return cur_sql, ok, err_code, err_msg, traces, extra_pt, extra_ct

        # Zero-latency deterministic AST fix (ambiguous column alias, CURRENT_DATE pinning, unique schema qualification)
        det_sql, det_reason = _deterministic_ast_fix(cur_sql, err_code, err_msg, self.catalog)
        if det_sql:
            det_ok, det_next_code, det_next_msg, det_norm = self.validate_candidate(
                det_sql,
                question_vi=question_vi,
                plan=plan,
                use_fanout_guard=use_fanout_guard,
                use_plan_consistency=use_plan_consistency,
                history_questions=history_questions,
                run_explain=run_explain,
            )
            det_explain_ok = bool(
                det_ok or (not run_explain or self.executor is None or self.executor.explain_sql(det_norm).ok)
            )
            traces.append(
                RepairStepTrace(
                    attempt=1,
                    repair_strategy=f"deterministic_ast_fix:{det_reason}",
                    trigger_code=str(err_code or "error"),
                    trigger_message=str(err_msg or "")[:240],
                    sql_before=cur_sql,
                    sql_after=det_norm,
                    ast_passed_after=True,
                    explain_passed_after=det_explain_ok,
                )
            )
            cur_sql = det_norm
            cur_executable = det_explain_ok
            ok, err_code, err_msg = det_ok, det_next_code, det_next_msg
            if ok:
                return cur_sql, ok, err_code, err_msg, traces, extra_pt, extra_ct

        start_attempt = len(traces) + 1
        for attempt in range(start_attempt, self.max_repairs + 1):
            strategy = classify_repair_strategy(err_code or "execution_error")
            # Never attempt repair on direct SQL injection / forbidden PII column / DML violations
            if str(err_code or "") in {
                "forbidden_column",
                "forbidden_table",
                "forbidden_statement",
                "forbidden_function",
                "permission_denied",
                "multi_statement",
            }:
                break

            msgs = build_typed_repair_messages(
                question_vi=question_vi,
                failed_sql=cur_sql,
                error_code=err_code or "error",
                error_message=err_msg or "",
                context=context,
                plan=plan,
                catalog=self.catalog,
                fk_graph=self.fk_graph,
            )
            resp = self.llm_client.generate(msgs, json_mode=True, temperature=0.0)
            extra_pt += resp.prompt_tokens
            extra_ct += resp.completion_tokens
            repaired_sql = extract_sql_from_llm_output(resp.text)

            if not repaired_sql:
                traces.append(
                    RepairStepTrace(
                        attempt=attempt,
                        repair_strategy=strategy,
                        trigger_code=str(err_code or "error"),
                        trigger_message=str(err_msg or "")[:240],
                        sql_before=cur_sql,
                        sql_after=None,
                        ast_passed_after=False,
                        explain_passed_after=False,
                    )
                )
                break

            # Mandatory security + AST + Fan-Out + Plan-SQL + EXPLAIN re-check on repaired SQL
            ast_check = validate_sql_ast(repaired_sql, self.catalog, enforce_limit=False)
            norm_cand = (ast_check.normalized_sql or repaired_sql) if ast_check.valid else repaired_sql
            explain_ok_after = bool(
                ast_check.valid
                and (not run_explain or self.executor is None or self.executor.explain_sql(norm_cand).ok)
            )
            ok_after, next_code, next_msg, norm_after = self.validate_candidate(
                repaired_sql,
                question_vi=question_vi,
                plan=plan,
                use_fanout_guard=use_fanout_guard,
                use_plan_consistency=use_plan_consistency,
                history_questions=history_questions,
                run_explain=run_explain,
            )
            traces.append(
                RepairStepTrace(
                    attempt=attempt,
                    repair_strategy=strategy,
                    trigger_code=str(err_code or "error"),
                    trigger_message=str(err_msg or "")[:240],
                    sql_before=cur_sql,
                    sql_after=norm_after,
                    ast_passed_after=bool(ast_check.valid),
                    explain_passed_after=explain_ok_after,
                )
            )
            # Never degrade an EXPLAIN-valid executable SQL into an unexecutable SQL!
            if ok_after or (ast_check.valid and (explain_ok_after or not cur_executable)):
                cur_sql = norm_after
                cur_executable = explain_ok_after
            ok, err_code, err_msg = ok_after, next_code, next_msg
            if ok:
                break

        return cur_sql, ok, err_code, err_msg, traces, extra_pt, extra_ct
