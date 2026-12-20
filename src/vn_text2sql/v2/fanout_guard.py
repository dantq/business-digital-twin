"""SQLGlot AST 1-to-Many Parent–Child & Sibling Fan-Out Trap Detector (closes QH2 0/5 gap).

Pure AST analysis (no SQL regex):
- Evaluates each `SELECT` scope independently (does not falsely flag queries that pre-aggregate
  child tables inside a CTE or derived subquery before joining).
- Detects parent-measure SUM/AVG fan-out when a parent (1-side) table is joined directly
  with a child (many-side) table in the same SELECT block.
- Detects sibling multi-branch fan-out when two distinct 1:N child tables of the same parent
  are joined simultaneously in the same SELECT block and aggregated with SUM/COUNT.
"""

from __future__ import annotations

from collections import deque
from typing import Iterable

import sqlglot
from sqlglot import exp

from .contracts import FanoutIssue

# Verified 1-to-many (parent -> many-side child) foreign-key relationships in PostgreSQL `twin`.
# Derived strictly from twin_schema_only.sql PRIMARY KEY / FOREIGN KEY constraints.
ONE_TO_MANY_PARENT_TO_CHILDREN: dict[str, frozenset[str]] = {
    "sales.orders": frozenset(
        {
            "sales.order_items",
            "sales.invoices",
            "sales.deliveries",
            "inventory.reservations",
        }
    ),
    "sales.invoices": frozenset(
        {
            "sales.invoice_items",
            "sales.returns",
            "finance.receipts",
        }
    ),
    "procurement.purchase_orders": frozenset(
        {
            "procurement.goods_receipts",
        }
    ),
    "procurement.goods_receipts": frozenset(
        {
            "procurement.supplier_invoices",
        }
    ),
    "accounting.assets": frozenset(
        {
            "accounting.asset_components",
            "accounting.depreciation",
        }
    ),
    "finance.expenses": frozenset(
        {
            "finance.expense_payments",
        }
    ),
    "inventory.lots": frozenset(
        {
            "inventory.lot_movements",
        }
    ),
    "master.stores": frozenset(
        {
            "sales.orders",
            "sales.lost_demand",
            "dashboard_cache.daily_retail",
            "finance.expenses",
            "hr.employees",
            "accounting.assets",
        }
    ),
    "master.products": frozenset(
        {
            "sales.order_items",
            "sales.invoice_items",
            "sales.lost_demand",
            "dashboard_cache.daily_products",
            "inventory.balances",
            "inventory.lots",
            "inventory.stock_movements",
            "procurement.purchase_orders",
            "reference.price_history",
        }
    ),
    "master.customers": frozenset(
        {
            "sales.orders",
        }
    ),
    "master.suppliers": frozenset(
        {
            "procurement.purchase_orders",
            "finance.supplier_payments",
        }
    ),
    "master.categories": frozenset(
        {
            "master.products",
        }
    ),
    "inventory.warehouses": frozenset(
        {
            "inventory.balances",
            "inventory.lots",
            "inventory.reservations",
            "inventory.stock_movements",
            "inventory.adjustments",
        }
    ),
}

# Tables whose numeric columns represent parent-level document/header totals susceptible to fan-out multiplication.
# (Master dimension tables rarely hold additive transaction totals, except e.g. products.base_cost or assets.cost.)
_TRANSITIVE_DESCENDANTS_CACHE: dict[str, frozenset[str]] = {}


def get_many_side_descendants(parent_table: str) -> frozenset[str]:
    """Return all transitive 1:N descendant tables of `parent_table`."""
    p = parent_table.lower()
    if p in _TRANSITIVE_DESCENDANTS_CACHE:
        return _TRANSITIVE_DESCENDANTS_CACHE[p]
    visited: set[str] = set()
    queue: deque[str] = deque(ONE_TO_MANY_PARENT_TO_CHILDREN.get(p, ()))
    while queue:
        cur = queue.popleft()
        if cur in visited:
            continue
        visited.add(cur)
        for nxt in ONE_TO_MANY_PARENT_TO_CHILDREN.get(cur, ()):
            if nxt not in visited:
                queue.append(nxt)
    res = frozenset(visited)
    _TRANSITIVE_DESCENDANTS_CACHE[p] = res
    return res


def has_fanout_risk_between_tables(tables: Iterable[str]) -> tuple[bool, str]:
    """Static table-set check used by JoinPathRetrieverV2 to score/warn about 1:N join risk."""
    low = {str(t).strip().lower() for t in tables if str(t).strip()}
    # Check transactional parent+child pairs (highest risk when both have additive measures)
    risky_pairs = (
        ("sales.invoices", "sales.invoice_items"),
        ("sales.invoices", "sales.returns"),
        ("sales.orders", "sales.order_items"),
        ("procurement.purchase_orders", "procurement.goods_receipts"),
        ("accounting.assets", "accounting.asset_components"),
        ("accounting.assets", "accounting.depreciation"),
    )
    hits: list[str] = []
    for parent, child in risky_pairs:
        if parent in low and child in low:
            hits.append(f"{parent} (1) -> {child} (N)")
    if hits:
        return True, "Không SUM cột bảng cha khi JOIN trực tiếp bảng con (" + "; ".join(hits) + "); cần tách CTE."
    return False, ""


def _direct_scope_tables(select_node: exp.Select, cte_names: set[str]) -> tuple[dict[str, str], set[str]]:
    """Collect alias -> canonical table mapping ONLY for direct FROM / JOIN sources of `select_node`."""
    alias_map: dict[str, str] = {}
    real_tables: set[str] = set()

    def _register_source(src: exp.Expression | None) -> None:
        if src is None:
            return
        if isinstance(src, exp.Table):
            canon = f"{src.db}.{src.name}".lower() if src.db else str(src.name).lower()
            if not src.db and canon in cte_names:
                return
            real_tables.add(canon)
            alias_map[canon] = canon
            alias_map[str(src.name).lower()] = canon
            if src.alias:
                alias_map[str(src.alias).lower()] = canon

    from_clause = select_node.args.get("from_")
    if from_clause is not None:
        _register_source(from_clause.this)
        for expr in from_clause.expressions:
            _register_source(expr)
    for join in select_node.args.get("joins") or []:
        _register_source(join.this)
    return alias_map, real_tables


def _iter_scope_aggregates(select_node: exp.Select) -> list[exp.Expression]:
    """Return SUM/AVG/COUNT nodes belonging directly to `select_node` (excluding nested subqueries)."""
    aggs: list[exp.Expression] = []

    def _walk(node: exp.Expression) -> None:
        if node is not select_node and isinstance(node, (exp.Select, exp.Subquery, exp.Union)):
            return
        if isinstance(node, (exp.Sum, exp.Avg, exp.Count)):
            aggs.append(node)
        for child in node.iter_expressions():
            _walk(child)

    _walk(select_node)
    return aggs


def _is_distinct_agg(agg_node: exp.Expression) -> bool:
    return isinstance(agg_node.this, exp.Distinct)


def detect_fanout_traps(
    sql: str,
    *,
    dialect: str = "postgres",
    column_to_tables: dict[str, set[str]] | None = None,
) -> list[FanoutIssue]:
    """Inspect SQL via SQLGlot AST for 1-to-many parent–child or sibling fan-out aggregation traps."""
    if not sql or not str(sql).strip():
        return []
    try:
        tree = sqlglot.parse_one(str(sql).strip().rstrip(";"), read=dialect)
    except sqlglot.errors.SqlglotError:
        return []

    cte_names = {str(c.alias).lower() for c in tree.find_all(exp.CTE) if c.alias}
    issues: list[FanoutIssue] = []
    seen_keys: set[tuple[str, str, tuple[str, ...]]] = set()

    for sel in tree.find_all(exp.Select):
        alias_map, scope_tables = _direct_scope_tables(sel, cte_names)
        if len(scope_tables) < 2:
            continue

        aggs = _iter_scope_aggregates(sel)
        if not aggs:
            continue

        # Map each non-DISTINCT SUM/AVG aggregated column back to its table in this SELECT scope
        parent_agg_cols: dict[str, set[str]] = {}
        for agg in aggs:
            if not isinstance(agg, (exp.Sum, exp.Avg)):
                continue
            if _is_distinct_agg(agg):
                continue
            for col in agg.find_all(exp.Column):
                cname = str(col.name).lower()
                if not cname:
                    continue
                t_alias = str(col.table).lower() if col.table else ""
                resolved_tbl: str | None = None
                if t_alias and t_alias in alias_map:
                    resolved_tbl = alias_map[t_alias]
                elif not t_alias and column_to_tables:
                    candidates = [t for t in scope_tables if t in column_to_tables.get(cname, set())]
                    if len(candidates) == 1:
                        resolved_tbl = candidates[0]
                if resolved_tbl:
                    parent_agg_cols.setdefault(resolved_tbl, set()).add(f"{resolved_tbl}.{cname}")

        # Rule A: Parent (1-side) measure aggregated with SUM/AVG while a 1:N descendant child is joined in same SELECT
        for parent_tbl, agg_cols in sorted(parent_agg_cols.items()):
            descendants = get_many_side_descendants(parent_tbl)
            joined_children = sorted(scope_tables & descendants)
            if not joined_children:
                continue
            # Ignore safe dimension lookups where the aggregated column is NOT a parent header duplicated by child?
            # Actually, ANY non-DISTINCT SUM/AVG of a parent table column when joined to a 1:N child table multiplies
            # every parent row by the child cardinality (even master.products.base_cost joined with sales.invoice_items!).
            # Exception: `base_cost * child.quantity` inside the same SUM is intentional line COGS calculation!
            unsafe_cols: list[str] = []
            for agg in aggs:
                if not isinstance(agg, (exp.Sum, exp.Avg)) or _is_distinct_agg(agg):
                    continue
                cols_in_agg = list(agg.find_all(exp.Column))
                tbls_in_agg: set[str] = set()
                p_cols_here: list[str] = []
                for col in cols_in_agg:
                    cname = str(col.name).lower()
                    t_alias = str(col.table).lower() if col.table else ""
                    rt = alias_map.get(t_alias) if t_alias else None
                    if rt is None and not t_alias and column_to_tables:
                        cands = [t for t in scope_tables if t in column_to_tables.get(cname, set())]
                        if len(cands) == 1:
                            rt = cands[0]
                    if rt:
                        tbls_in_agg.add(rt)
                        if rt == parent_tbl:
                            p_cols_here.append(f"{rt}.{cname}")
                if not p_cols_here:
                    continue
                # If the aggregate expression combines parent column with a child column (e.g. SUM(ii.quantity * p.base_cost)),
                # the aggregation grain is the child row, which is legitimate — NOT parent-row fan-out!
                if tbls_in_agg & set(joined_children):
                    continue
                unsafe_cols.extend(p_cols_here)

            unsafe_sorted = sorted(set(unsafe_cols))
            if not unsafe_sorted:
                continue
            key = ("parent_child_sum_fanout", parent_tbl, tuple(joined_children))
            if key in seen_keys:
                continue
            seen_keys.add(key)
            issues.append(
                FanoutIssue(
                    code="semantic_fanout_trap",
                    kind="parent_child_sum_fanout",
                    parent_table=parent_tbl,
                    child_tables=joined_children,
                    aggregated_columns=unsafe_sorted,
                    message_vi=(
                        f"Bẫy nhân bản dòng (Fan-out JOIN): đang tính SUM/AVG trên cột bảng cha "
                        f"{', '.join(unsafe_sorted)} trong khi JOIN trực tiếp với bảng con nhiều dòng "
                        f"{', '.join(joined_children)}. Hãy gom nhóm riêng bảng con trong CTE trước khi JOIN."
                    ),
                )
            )

        # Rule B: Two distinct 1:N child tables of the same parent joined simultaneously and aggregated
        for parent_tbl, direct_children in ONE_TO_MANY_PARENT_TO_CHILDREN.items():
            if parent_tbl not in scope_tables:
                continue
            # Only check transactional sibling fan-out (e.g. orders joined with BOTH order_items AND invoices/deliveries,
            # or invoices joined with BOTH invoice_items AND returns/receipts)
            if parent_tbl.startswith("master.") or parent_tbl == "inventory.warehouses":
                continue
            present_children = sorted(scope_tables & direct_children)
            if len(present_children) >= 2:
                agg_children = sorted(t for t in present_children if t in parent_agg_cols)
                if len(agg_children) >= 2:
                    key = ("sibling_multi_branch_fanout", parent_tbl, tuple(present_children))
                    if key in seen_keys:
                        continue
                    seen_keys.add(key)
                    issues.append(
                        FanoutIssue(
                            code="semantic_fanout_trap",
                            kind="sibling_multi_branch_fanout",
                            parent_table=parent_tbl,
                            child_tables=present_children,
                            aggregated_columns=sorted(c for t in agg_children for c in parent_agg_cols[t]),
                            message_vi=(
                                f"Bẫy tích Đề-các hai nhánh con (Sibling Fan-out): bảng `{parent_tbl}` đang JOIN đồng thời "
                                f"nhiều bảng con 1-N ({', '.join(present_children)}) trước khi tổng hợp. Hãy tách mỗi nhánh thành một CTE riêng."
                            ),
                        )
                    )

    return issues
