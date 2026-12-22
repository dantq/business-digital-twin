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
        "expected_at",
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
            # Check strict string-code filters ONLY when the target table/column actually participates in the query
            fld_low = fl.field.lower()
            if fld_low in {"channel", "payment_method", "account_code", "segment"} and isinstance(fl.value, str):
                fl_tbl_low = (fl.table or "").strip().lower()
                if fl_tbl_low and fl_tbl_low not in tables:
                    continue
                if not fl_tbl_low and col_to_tbls is not None:
                    if not (col_to_tbls.get(fld_low, set()) & tables):
                        continue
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
            has_star = any(isinstance(e, exp.Star) for e in top.expressions)
            has_direct_acct_col = False
            for e in top.expressions:
                inner = e.this if isinstance(e, exp.Alias) else e
                if isinstance(inner, exp.Column) and str(inner.name or "").lower() == "account_code":
                    has_direct_acct_col = True
                    break
            if not has_star and not has_direct_acct_col:
                issues.append(
                    ConsistencyIssue(
                        code="missing_account_code_projection",
                        severity="error",
                        repair_type="projection",
                        message_vi=(
                            "Truy vấn số dư tài khoản trên `accounting.balance_cache` phải chiếu trực tiếp "
                            "`SELECT account_code, balance FROM accounting.balance_cache WHERE account_code = '...'` "
                            "(không gói vào `SUM(CASE WHEN ...)`)."
                        ),
                    )
                )

    # 10. Spurious `simulation.events` JOIN in the same SELECT scope as daily rollup tables (prevents Cartesian timeout)
    rollup_tables = {
        "dashboard_cache.daily_retail",
        "dashboard_cache.daily_products",
        "dashboard_cache.daily_cash",
        "analytics.retail_daily",
        "analytics.profit_loss",
        "analytics.cash_flow",
    }
    cte_names = {str(c.alias).lower() for c in tree.find_all(exp.CTE) if c.alias}
    for sel in tree.find_all(exp.Select):
        scope_tbls: set[str] = set()
        from_clause = sel.args.get("from_") or sel.args.get("from")
        if from_clause is not None and isinstance(from_clause.this, exp.Table):
            t = from_clause.this
            tn = f"{t.db}.{t.name}".lower() if t.db else str(t.name).lower()
            if t.db or tn not in cte_names:
                scope_tbls.add(tn)
        for j in sel.args.get("joins") or []:
            if isinstance(j.this, exp.Table):
                t = j.this
                tn = f"{t.db}.{t.name}".lower() if t.db else str(t.name).lower()
                if t.db or tn not in cte_names:
                    scope_tbls.add(tn)
        if "simulation.events" in scope_tbls and (scope_tbls & rollup_tables):
            issues.append(
                ConsistencyIssue(
                    code="spurious_events_join_on_rollup",
                    severity="error",
                    repair_type="join",
                    message_vi=(
                        "Các bảng tổng hợp `dashboard_cache.*`/`analytics.*` đã có sẵn cột ngày (`day`/`period`), "
                        "TUYỆT ĐỐI KHÔNG được JOIN với `simulation.events` (hay nối chéo qua `sales.orders` chỉ để lấy `e.occurred_at`). "
                        "Hãy chỉ dùng bảng tổng hợp và lọc/nhóm trực tiếp trên cột `day`."
                    ),
                )
            )
            break

    # 11. List-records / existence-check queries must return rows, not scalar COUNT(*) or EXISTS(...)
    if plan.intent == "list_records" and plan.aggregation == "none" and not has_group:
        top = _top_select(tree)
        if top is not None and len(top.expressions) == 1:
            sole_expr = top.expressions[0]
            inner_expr = sole_expr.this if isinstance(sole_expr, exp.Alias) else sole_expr
            if isinstance(inner_expr, (exp.Count, exp.Exists)):
                issues.append(
                    ConsistencyIssue(
                        code="existence_check_use_list_rows",
                        severity="error",
                        repair_type="projection",
                        message_vi=(
                            "Câu hỏi liệt kê / kiểm tra tồn tại ('Có ... nào ... không?') cần trả về danh sách các bản ghi thỏa mãn "
                            "(`SELECT id, ... FROM ... WHERE ...`, trả 0 dòng nếu không có), KHÔNG trả về `SELECT COUNT(*)` hay `SELECT EXISTS(...)`."
                        ),
                    )
                )

    # 12. Direct multi-fact / rollup-plus-transactional JOIN in the same SELECT scope (prevents 1000x Fan-Out!)
    transactional_fact_tables = {
        "sales.returns",
        "sales.lost_demand",
        "sales.orders",
        "sales.invoices",
        "sales.invoice_items",
        "finance.expenses",
        "hr.employees",
        "inventory.balances",
        "inventory.lots",
    }
    for sel in tree.find_all(exp.Select):
        scope_tbls2: set[str] = set()
        from_c = sel.args.get("from_") or sel.args.get("from")
        if from_c is not None and isinstance(from_c.this, exp.Table):
            t = from_c.this
            tn = f"{t.db}.{t.name}".lower() if t.db else str(t.name).lower()
            if t.db or tn not in cte_names:
                scope_tbls2.add(tn)
        for j in sel.args.get("joins") or []:
            if isinstance(j.this, exp.Table):
                t = j.this
                tn = f"{t.db}.{t.name}".lower() if t.db else str(t.name).lower()
                if t.db or tn not in cte_names:
                    scope_tbls2.add(tn)
        hit_rollup = scope_tbls2 & rollup_tables
        hit_tx = scope_tbls2 & transactional_fact_tables
        if hit_rollup and hit_tx:
            issues.append(
                ConsistencyIssue(
                    code="multi_fact_direct_fanout_join",
                    severity="error",
                    repair_type="fanout",
                    message_vi=(
                        f"Không được JOIN trực tiếp bảng tổng hợp `{sorted(hit_rollup)[0]}` với bảng chi tiết `{sorted(hit_tx)[0]}` "
                        "trong cùng một SELECT (gây nhân bản dòng Fan-Out và sai lệch số liệu). "
                        "Hãy tách thành 2 CTE tổng hợp riêng theo `store_id` hoặc `product_id` rồi mới JOIN 2 CTE."
                    ),
                )
            )
            break

    # 13. Gross margin formula guard: gross_margin_pct must reference cogs/cost, NOT revenue share over total
    for alias_node in tree.find_all(exp.Alias):
        if str(alias_node.alias or "").lower() in {"gross_margin_pct", "bien_loi_nhuan_gop"}:
            expr_cols = {str(c.name).lower() for c in alias_node.this.find_all(exp.Column) if c.name}
            has_win_inside = any(True for _ in alias_node.this.find_all(exp.Window))
            if has_win_inside or not (expr_cols & {"cogs", "cost", "gross_profit"}):
                issues.append(
                    ConsistencyIssue(
                        code="wrong_gross_margin_formula",
                        severity="error",
                        repair_type="aggregation",
                        message_vi=(
                            "Cột `gross_margin_pct` (biên lợi nhuận gộp %) PHẢI tính bằng "
                            "`ROUND(SUM(net_sales - cogs) * 100.0 / NULLIF(SUM(net_sales), 0), 2)`, "
                            "KHÔNG dùng tỷ trọng doanh thu `net_sales / SUM(net_sales) OVER ()`."
                        ),
                    )
                )
                break

    # 14. Never compare TEXT `id` column against DATE/TIMESTAMP literals (event tables must JOIN simulation.events)
    def _is_date_like_expr(node: exp.Expression | None) -> bool:
        if node is None:
            return False
        if isinstance(node, exp.Cast):
            to_str = str(node.to or "").upper()
            if any(k in to_str for k in ("DATE", "TIME")):
                return True
        if isinstance(node, (exp.Date, exp.Timestamp, exp.Time)):
            return True
        if isinstance(node, exp.Literal) and node.is_string:
            s = str(node.this or "").strip()
            if len(s) >= 10 and s[4:5] == "-" and s[7:8] == "-" and s[:4].isdigit():
                return True
        return False

    for cmp_node in tree.find_all((exp.GT, exp.GTE, exp.LT, exp.LTE, exp.EQ, exp.Between)):
        if isinstance(cmp_node, exp.Between):
            lhs = cmp_node.this
            rhs_list = [cmp_node.args.get("low"), cmp_node.args.get("high")]
        else:
            lhs = cmp_node.this
            rhs_list = [cmp_node.expression]
        is_id_lhs = isinstance(lhs, exp.Column) and str(lhs.name or "").lower() == "id"
        if is_id_lhs and any(_is_date_like_expr(r) for r in rhs_list):
            issues.append(
                ConsistencyIssue(
                    code="text_id_date_comparison",
                    severity="error",
                    repair_type="join",
                    message_vi=(
                        "Cột `id` là mã định danh kiểu `TEXT`, KHÔNG phải cột ngày tháng nên không thể so sánh với `DATE`/`TIMESTAMP`. "
                        "Hãy `JOIN simulation.events e ON e.id = <bảng_chứng_từ>.id` và lọc khoảng thời gian trên `e.occurred_at`."
                    ),
                )
            )
            break

    # 15. Returns-by-product/category must join via `sales.invoice_items (invoice_id, line_no)` and sum `r.quantity`
    if "sales.returns" in tables and ({"master.products", "master.categories"} & tables):
        has_ii = "sales.invoice_items" in tables
        has_inv_bridge = "sales.invoices" in tables
        has_sum_qty = any(
            any(str(c.name or "").lower() == "quantity" for c in s_node.find_all(exp.Column))
            for s_node in tree.find_all(exp.Sum)
        )
        has_count_star = any(
            isinstance(cnt.this, exp.Star) for cnt in tree.find_all(exp.Count)
        )
        if not has_ii or (has_inv_bridge and has_count_star and not has_sum_qty) or (has_count_star and not has_sum_qty):
            issues.append(
                ConsistencyIssue(
                    code="returns_category_fanout_join",
                    severity="error",
                    repair_type="fanout",
                    message_vi=(
                        "Thống kê hoàn trả theo sản phẩm/ngành hàng PHẢI nối trực tiếp "
                        "`sales.returns r JOIN sales.invoice_items ii ON ii.invoice_id = r.invoice_id AND ii.line_no = r.line_no "
                        "JOIN master.products p ON p.id = ii.product_id JOIN master.categories c ON c.id = p.category_id` "
                        "(KHÔNG nối vòng qua `sales.invoices` gây fan-out), và tính số lượng bằng `SUM(r.quantity)` thay vì `COUNT(*)`."
                    ),
                )
            )

    has_error = any(iss.severity == "error" for iss in issues)
    return PlanConsistencyResult(consistent=not has_error, issues=issues)
