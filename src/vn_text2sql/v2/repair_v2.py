"""Task 4: Typed Execution-Guided Repair Engine (max 2 rounds, mandatory AST + Permission + Fan-Out re-check).

Security invariants:
- Every repair strategy is strictly bounded to read-only SELECT/WITH queries over the 68 allowed tables.
- Repair is NEVER allowed to drop security/business filters or bypass `validate_sql_ast` / `retail_chat_reader`.
- Repair is NEVER triggered solely because a valid query returned 0 rows.
"""

from __future__ import annotations

from typing import Any

from ..ast_guard import validate_sql_ast, validate_sql_semantics
from ..fk_graph import ForeignKeyGraph
from ..llm_client import BaseLLMClient, extract_sql_from_llm_output
from ..schema_catalog import SchemaCatalog
from .contracts import QueryPlanV2, RepairStepTrace, RetrievalContextV2
from .fanout_guard import detect_fanout_traps
from .plan_sql_consistency import check_plan_sql_consistency


def classify_repair_strategy(error_code: str) -> str:
    """Map an AST/EXPLAIN/Consistency error code to a targeted repair strategy."""
    code = str(error_code or "").lower()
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
    if any(k in code for k in ("projection", "limit", "order", "account_code")):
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
            "LỖI CỘT CHIẾU / SẮP XẾP / LIMIT: Chiếu đủ cột định danh được yêu cầu và bảo đảm có `ORDER BY` / `LIMIT` đúng kế hoạch."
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

        for attempt in range(1, self.max_repairs + 1):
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
