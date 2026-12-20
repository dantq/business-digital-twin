"""Task 3: Pure SQLGlot AST Plan-SQL Consistency Checker (zero SQL regex).

Verifies that a generated SQL query structurally conforms to its validated `QueryPlanV2`:
- Fan-out JOIN traps (delegates to `fanout_guard.detect_fanout_traps`)
- Double-multiplied `sales.returns` (`quantity * net`)
- Required `LIMIT` on explicit `Top N` queries
- Required `ORDER BY` on ranking queries
- Required `GROUP BY` when aggregating with explicit dimensions
- Required `WINDOW` (`ROW_NUMBER`/`RANK`/`DENSE_RANK` + `PARTITION BY`) on top-per-group queries
- Required temporal filter presence when `QueryPlanV2.time_filter` has explicit date bounds
- Required grounded entity filter preservation (prevents dropped filters causing valid-empty failures)
- Required identifier projection on single-entity account balance lookups (`account_code`)
"""

from __future__ import annotations

import sqlglot
from sqlglot import exp

from ..schema_catalog import SchemaCatalog
from .contracts import ConsistencyIssue, PlanConsistencyResult, QueryPlanV2
from .fanout_guard import detect_fanout_traps

_TEMPORAL_COL_NAMES = frozenset(
    {
        "day",
        "month",
        "occurred_at",
        "expires_on",
        "due_at",
        "effective_from",
        "effective_to",
        "joined_on",
        "available_at",
        "period",
        "closed_at",
        "started_on",
        "ended_on",
    }
)


def _extract_tables(tree: exp.Expression) -> set[str]:
    ctes = {str(c.alias).lower() for c in tree.find_all(exp.CTE) if c.alias}
    out: set[str] = set()
    for t in tree.find_all(exp.Table):
        name = f"{t.db}.{t.name}".lower() if t.db else str(t.name).lower()
        if not t.db and name in ctes:
            continue
        if name:
            out.add(name)
    return out


def _extract_where_literals(tree: exp.Expression) -> tuple[set[str], set[str]]:
    """Return lowercase string literals and numeric literal strings found inside WHERE/HAVING/ON predicates."""
    str_vals: set[str] = set()
    num_vals: set[str] = set()
    for clause in list(tree.find_all(exp.Where)) + list(tree.find_all(exp.Having)):
        for lit in clause.find_all(exp.Literal):
            if lit.is_string:
                str_vals.add(str(lit.this).strip().lower())
            else:
                num_vals.add(str(lit.this).strip())
    return str_vals, num_vals


def _top_select(tree: exp.Expression) -> exp.Select | None:
    if isinstance(tree, exp.Select):
        return tree
    return tree.find(exp.Select)


def check_plan_sql_consistency(
    plan: QueryPlanV2,
    sql: str,
    catalog: SchemaCatalog | None = None,
    *,
    dialect: str = "postgres",
    check_fanout: bool = True,
) -> PlanConsistencyResult:
    """Validate SQL AST against QueryPlanV2 with high precision (zero regex SQL parsing)."""
    issues: list[ConsistencyIssue] = []
    if not sql or not str(sql).strip():
        return PlanConsistencyResult(
            consistent=False,
            issues=[
                ConsistencyIssue(
                    code="empty_sql",
                    severity="error",
                    repair_type="schema",
                    message_vi="SQL rỗng, không thể đối chiếu với kế hoạch truy vấn.",
                )
            ],
        )

    try:
        tree = sqlglot.parse_one(str(sql).strip().rstrip(";"), read=dialect)
    except sqlglot.errors.SqlglotError as exc:
        return PlanConsistencyResult(
            consistent=False,
            issues=[
                ConsistencyIssue(
                    code="sql_parse_error",
                    severity="error",
                    repair_type="schema",
                    message_vi=f"Không thể phân tích AST của SQL: {str(exc)[:180]}",
                )
            ],
        )

    col_to_tbls: dict[str, set[str]] | None = None
    if catalog is not None:
        col_to_tbls = {}
        for tbl, spec in catalog.tables.items():
            for c in spec.column_names():
                col_to_tbls.setdefault(c.lower(), set()).add(tbl.lower())

    # 1. Fan-out JOIN trap check (QH2)
    if check_fanout:
        for f_iss in detect_fanout_traps(sql, dialect=dialect, column_to_tables=col_to_tbls):
            issues.append(
                ConsistencyIssue(
                    code=f_iss.code,
                    severity="error",
                    repair_type="fanout",
                    message_vi=f_iss.message_vi,
                )
            )

    tables = _extract_tables(tree)

    # 2. Double-multiplied sales.returns.net check (VNR_MT_359)
    if "sales.returns" in tables:
        for mul in tree.find_all(exp.Mul):
            mul_cols = {str(c.name).lower() for c in mul.find_all(exp.Column) if c.name}
            if "quantity" in mul_cols and "net" in mul_cols:
                issues.append(
                    ConsistencyIssue(
                        code="double_multiplied_returns_net",
                        severity="error",
                        repair_type="aggregation",
                        message_vi="Trong `sales.returns`, cột `net` đã là thành tiền sau giảm giá — dùng `SUM(r.net)`, không nhân `r.quantity * r.net`.",
                    )
                )
                break

    # 3. Top-per-group window partitioning check (e.g. Top N mỗi cửa hàng)
    if plan.needs_window_or_cte and plan.intent == "top_per_group_window":
        has_window = any(True for _ in tree.find_all(exp.Window))
        if not has_window:
            issues.append(
                ConsistencyIssue(
                    code="missing_window_partition",
                    severity="error",
                    repair_type="window",
                    message_vi="Câu hỏi yêu cầu xếp hạng/cộng dồn theo từng nhóm (mỗi cửa hàng/kênh/tháng) — cần dùng CTE + Window Function (`ROW_NUMBER() OVER (PARTITION BY ...)` hoặc `SUM(...) OVER (ORDER BY ...)`) thay vì LIMIT toàn cục.",
                )
            )

    # 4. Explicit LIMIT check for `Top N` queries (when not window-partitioned)
    if plan.limit is not None and not plan.needs_window_or_cte:
        has_limit = any(True for _ in tree.find_all(exp.Limit))
        if not has_limit:
            issues.append(
                ConsistencyIssue(
                    code="missing_limit",
                    severity="error",
                    repair_type="projection",
                    message_vi=f"Kế hoạch yêu cầu `LIMIT {plan.limit}` (Top {plan.limit}), nhưng SQL đang thiếu mệnh đề `LIMIT`.",
                )
            )

    # 5. ORDER BY check for explicit ranking queries
    if plan.intent == "rank_entities" and plan.order_by:
        has_order = any(True for _ in tree.find_all(exp.Order))
        if not has_order:
            issues.append(
                ConsistencyIssue(
                    code="missing_order_by",
                    severity="error",
                    repair_type="projection",
                    message_vi="Câu hỏi xếp hạng (Top / cao nhất / thấp nhất) nhưng SQL thiếu mệnh đề `ORDER BY`.",
                )
            )

    # 6. GROUP BY check when aggregating across explicit dimensions (ignore already-aggregated daily_cash/balance_cache single-grain lookups)
    has_aggs = any(True for _ in tree.find_all((exp.Sum, exp.Avg, exp.Count, exp.Min, exp.Max)))
    has_group = any(True for _ in tree.find_all(exp.Group))
    if plan.group_by and has_aggs and not has_group and not any(True for _ in tree.find_all(exp.Window)):
        issues.append(
            ConsistencyIssue(
                code="missing_group_by",
                severity="error",
                repair_type="group_by",
                message_vi=f"Kế hoạch yêu cầu gộp nhóm theo `{', '.join(plan.group_by)}` kèm hàm tổng hợp, nhưng SQL thiếu `GROUP BY`.",
            )
        )

    # 7. Explicit temporal filter preservation (when plan resolved concrete start_date)
    if plan.time_filter and plan.time_filter.start_date:
        where_nodes = list(tree.find_all(exp.Where))
        has_temporal_col_in_where = any(
            str(c.name).lower() in _TEMPORAL_COL_NAMES
            for w in where_nodes
            for c in w.find_all(exp.Column)
            if c.name
        )
        if not has_temporal_col_in_where:
            issues.append(
                ConsistencyIssue(
                    code="missing_time_filter",
                    severity="error",
                    repair_type="temporal",
                    message_vi=(
                        f"Kế hoạch yêu cầu lọc thời gian `{plan.time_filter.raw_phrase}` "
                        f"({plan.time_filter.start_date}..{plan.time_filter.end_date_exclusive or ''}), "
                        "nhưng SQL không có điều kiện lọc cột thời gian trong `WHERE`."
                    ),
                )
            )

    # 8. Grounded entity filter preservation (critical for valid_empty & value linking!)
    if plan.filters:
        where_strs, where_nums = _extract_where_literals(tree)
        for fl in plan.filters:
            # Check strict string-code filters (channel, payment_method, account_code, segment)
            if fl.field.lower() in {"channel", "payment_method", "account_code", "segment"} and isinstance(fl.value, str):
                target_val = fl.value.strip().lower()
                if target_val and target_val not in where_strs:
                    issues.append(
                        ConsistencyIssue(
                            code="missing_grounded_filter",
                            severity="error",
                            repair_type="filter",
                            message_vi=f"Kế hoạch yêu cầu điều kiện lọc `{fl.field} = '{fl.value}'` nhưng SQL bị thiếu hoặc lọc sai giá trị.",
                        )
                    )

    # 9. Required identifier projection for `accounting.balance_cache` account lookups (fixes VNR_ST_033..036)
    if "accounting.balance_cache" in tables and "account_code" in plan.required_output_columns:
        top = _top_select(tree)
        if top is not None:
            proj_cols = {str(c.name).lower() for e in top.expressions for c in e.find_all(exp.Column) if c.name}
            has_star = any(isinstance(e, exp.Star) for e in top.expressions)
            if not has_star and "account_code" not in proj_cols:
                issues.append(
                    ConsistencyIssue(
                        code="missing_account_code_projection",
                        severity="warning",
                        repair_type="projection",
                        message_vi="Truy vấn số dư tài khoản trên `accounting.balance_cache` nên chiếu đủ `account_code, balance`.",
                    )
                )

    has_error = any(iss.severity == "error" for iss in issues)
    return PlanConsistencyResult(consistent=not has_error, issues=issues)
