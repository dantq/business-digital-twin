"""Foreign-key and semantic join graph for Schema Linking and prompt join hints."""

from __future__ import annotations

import json
from collections import deque
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Iterable

from .schema_catalog import SchemaCatalog

# Event-backed tables that inherit occurred_at from simulation.events.
EVENT_BACKED_TABLES: tuple[str, ...] = (
    "sales.orders",
    "sales.invoices",
    "sales.returns",
    "sales.deliveries",
    "finance.expenses",
    "finance.expense_payments",
    "finance.receipts",
    "finance.settlements",
    "finance.writeoffs",
    "finance.supplier_payments",
    "finance.refunds",
    "finance.tax_settlements",
    "finance.loan_movements",
    "finance.interest_accruals",
    "finance.interest_payments",
    "procurement.purchase_orders",
    "procurement.goods_receipts",
    "procurement.supplier_invoices",
    "inventory.adjustments",
)

# Logical join edges for views / rollups lacking formal PostgreSQL FK constraints.
SEMANTIC_VIEW_EDGES: tuple[tuple[str, str, str, str, str], ...] = (
    ("analytics.retail_daily", "store_id", "master.stores", "id", "Nối cửa hàng với doanh thu ngày"),
    ("dashboard_cache.daily_retail", "store_id", "master.stores", "id", "Nối cửa hàng với bảng tổng hợp ngày"),
    ("dashboard_cache.daily_products", "product_id", "master.products", "id", "Nối sản phẩm với bảng tổng hợp sản phẩm ngày"),
    ("analytics.customer_activity", "id", "master.customers", "id", "Nối hồ sơ khách hàng với trạng thái hoạt động"),
    ("sales.customer_loyalty", "customer_id", "master.customers", "id", "Nối thành viên thân thiết với danh mục khách hàng"),
    ("sales.orders", "customer_id", "master.customers", "id", "Nối đơn hàng với khách hàng"),
    ("sales.orders", "store_id", "master.stores", "id", "Nối đơn hàng với cửa hàng"),
    ("sales.orders", "employee_id", "hr.employees", "id", "Nối đơn hàng với nhân viên được gán"),
    ("sales.invoices", "order_id", "sales.orders", "id", "Nối hóa đơn với đơn hàng"),
    ("sales.invoice_items", "invoice_id", "sales.invoices", "id", "Nối dòng hóa đơn với hóa đơn"),
    ("sales.invoice_items", "product_id", "master.products", "id", "Nối dòng hóa đơn với sản phẩm"),
    ("sales.returns", "invoice_id", "sales.invoices", "id", "Nối phiếu trả với hóa đơn gốc"),
    ("inventory.balances", "warehouse_id", "master.stores", "id", "Trong hệ thống warehouse_id tương ứng store_id"),
    ("inventory.balances", "product_id", "master.products", "id", "Nối tồn kho với sản phẩm"),
    ("inventory.lots", "warehouse_id", "master.stores", "id", "Nối lô hàng với cửa hàng/kho"),
    ("inventory.lots", "product_id", "master.products", "id", "Nối lô hàng với sản phẩm"),
    ("procurement.purchase_orders", "supplier_id", "master.suppliers", "id", "Nối đơn mua với nhà cung cấp"),
    ("procurement.purchase_orders", "warehouse_id", "master.stores", "id", "Nối đơn mua với cửa hàng/kho nhận"),
    ("procurement.purchase_orders", "product_id", "master.products", "id", "Nối đơn mua với sản phẩm"),
    ("procurement.purchase_units", "supplier_id", "master.suppliers", "id", "Nối quy đổi kiện mua với nhà cung cấp"),
    ("procurement.purchase_units", "product_id", "master.products", "id", "Nối quy đổi kiện mua với sản phẩm"),
    ("procurement.purchase_orders", "warehouse_id", "inventory.warehouses", "id", "Nối đơn mua với kho nhận"),
    ("finance.payables", "id", "procurement.goods_receipts", "id", "Nối công nợ phải trả với phiếu nhập hàng gốc (qua đó nối purchase_orders -> suppliers)"),
    ("finance.payables", "id", "procurement.supplier_invoices", "id", "Nối công nợ phải trả với hóa đơn nhà cung cấp"),
    ("finance.expense_payables", "id", "finance.expenses", "id", "Nối công nợ chi phí với chứng từ chi phí"),
    ("finance.refund_payables", "id", "sales.returns", "id", "Nối công nợ hoàn tiền với phiếu trả hàng"),
    ("finance.receivables", "id", "sales.invoices", "id", "Nối công nợ phải thu với hóa đơn bán hàng"),
    ("finance.supplier_payments", "invoice_id", "procurement.supplier_invoices", "id", "Nối thanh toán NCC với hóa đơn nhà cung cấp"),
    ("finance.writeoffs", "invoice_id", "sales.invoices", "id", "Nối xóa nợ với hóa đơn bán hàng"),
    ("accounting.balance_cache", "account_code", "accounting.accounts", "code", "Nối số dư tài khoản với danh mục tài khoản"),
    ("accounting.asset_details", "id", "accounting.assets", "id", "Nối chi tiết cấu phần với tài sản cố định"),
    ("accounting.asset_details", "store_id", "master.stores", "id", "Nối chi tiết tài sản với cửa hàng"),
    ("accounting.assets", "store_id", "master.stores", "id", "Nối tài sản cố định với cửa hàng"),
    ("dashboard_cache.daily_account_activity", "account_code", "accounting.accounts", "code", "Nối biến động ngày với danh mục tài khoản"),
    ("inventory.adjustments", "warehouse_id", "master.stores", "id", "Trong hệ thống warehouse_id tương ứng store_id"),
    ("inventory.adjustments", "product_id", "master.products", "id", "Nối điều chỉnh tồn kho với sản phẩm"),
    ("sales.lost_demand", "product_id", "master.products", "id", "Nối cầu bị mất với sản phẩm"),
    ("sales.order_items", "product_id", "master.products", "id", "Nối dòng đơn hàng với sản phẩm"),
    ("hr.employees", "store_id", "master.stores", "id", "Nối nhân viên với cửa hàng"),
    ("finance.expenses", "store_id", "master.stores", "id", "Nối chi phí với cửa hàng"),
    ("reference.price_history", "product_id", "master.products", "id", "Nối lịch sử giá với sản phẩm"),
    ("simulation.store_policy", "store_id", "master.stores", "id", "Nối chính sách tồn kho với cửa hàng"),
)


@dataclass(frozen=True)
class JoinEdge:
    """Directed join relationship between two database tables or views."""

    src_table: str
    src_col: str
    dst_table: str
    dst_col: str
    edge_type: str  # physical_fk | event_time_fk | semantic_view_fk
    note: str = ""


class ForeignKeyGraph:
    """Undirected-navigable join graph built from physical FKs, event links, and views."""

    def __init__(self, edges: Iterable[JoinEdge] = ()) -> None:
        seen: set[tuple[str, str, str, str]] = set()
        self.edges: list[JoinEdge] = []
        self._adj: dict[str, list[JoinEdge]] = {}
        for edge in edges:
            key = (edge.src_table, edge.src_col, edge.dst_table, edge.dst_col)
            if key in seen:
                continue
            seen.add(key)
            self.edges.append(edge)
            self._adj.setdefault(edge.src_table, []).append(edge)
            rev = JoinEdge(
                src_table=edge.dst_table,
                src_col=edge.dst_col,
                dst_table=edge.src_table,
                dst_col=edge.src_col,
                edge_type=edge.edge_type,
                note=edge.note,
            )
            self._adj.setdefault(edge.dst_table, []).append(rev)

    @classmethod
    def from_catalog(cls, catalog: SchemaCatalog) -> "ForeignKeyGraph":
        """Construct the join graph from a SchemaCatalog plus domain event/view edges."""
        edges: list[JoinEdge] = []
        valid_tables = catalog.tables

        # 1. Physical FK edges captured in SchemaCatalog (case-insensitive safe for SQLite)
        tbl_lower_map = {k.lower(): k for k in valid_tables}
        col_lower_map = {
            k: {c.name.lower(): c.name for c in spec.columns}
            for k, spec in valid_tables.items()
        }
        fk_note = "Khóa ngoại SQLite" if catalog.dialect == "sqlite" else "Khóa ngoại PostgreSQL"
        for src_tbl, spec in valid_tables.items():
            for col in spec.columns:
                if col.is_fk and col.fk_target:
                    if "." in col.fk_target:
                        raw_dst_tbl, raw_dst_col = col.fk_target.rsplit(".", 1)
                    else:
                        raw_dst_tbl, raw_dst_col = col.fk_target, ""
                    dst_tbl = raw_dst_tbl if raw_dst_tbl in valid_tables else tbl_lower_map.get(raw_dst_tbl.lower())
                    if not dst_tbl:
                        continue
                    dst_cols_map = col_lower_map[dst_tbl]
                    if raw_dst_col:
                        dst_col = dst_cols_map.get(raw_dst_col.lower())
                    else:
                        pks = [c.name for c in valid_tables[dst_tbl].columns if c.is_pk]
                        dst_col = pks[0] if pks else None
                    if dst_col:
                        edges.append(
                            JoinEdge(
                                src_table=src_tbl,
                                src_col=col.name,
                                dst_table=dst_tbl,
                                dst_col=dst_col,
                                edge_type="physical_fk",
                                note=fk_note,
                            )
                        )

        # 2. Event-time joins to simulation.events
        if "simulation.events" in valid_tables:
            for tbl in EVENT_BACKED_TABLES:
                spec = valid_tables.get(tbl)
                if spec and "id" in spec.column_names():
                    edges.append(
                        JoinEdge(
                            src_table=tbl,
                            src_col="id",
                            dst_table="simulation.events",
                            dst_col="id",
                            edge_type="event_time_fk",
                            note="Lấy mốc thời gian e.occurred_at (+07) từ simulation.events",
                        )
                    )

        # 3. Logical / view edges validated against actual columns
        for src_tbl, src_col, dst_tbl, dst_col, note in SEMANTIC_VIEW_EDGES:
            src_spec = valid_tables.get(src_tbl)
            dst_spec = valid_tables.get(dst_tbl)
            if (
                src_spec is not None
                and dst_spec is not None
                and src_col in src_spec.column_names()
                and dst_col in dst_spec.column_names()
            ):
                edges.append(
                    JoinEdge(
                        src_table=src_tbl,
                        src_col=src_col,
                        dst_table=dst_tbl,
                        dst_col=dst_col,
                        edge_type="semantic_view_fk",
                        note=note,
                    )
                )

        return cls(edges)

    def neighbors(
        self,
        table: str,
        edge_types: set[str] | None = None,
    ) -> list[JoinEdge]:
        """Return adjacent JoinEdges starting from `table`."""
        items = self._adj.get(table, [])
        if edge_types is None:
            return list(items)
        return [e for e in items if e.edge_type in edge_types]

    def expand_tables(
        self,
        seed_tables: Iterable[str],
        *,
        max_hops: int = 1,
        max_tables: int = 12,
        force_event_time: bool = True,
        skip_tables: set[str] | None = None,
    ) -> list[str]:
        """Expand retrieved tables over FK/semantic hops while staying bounded."""
        ordered: list[str] = []
        seen: set[str] = set()
        blocked = skip_tables or set()
        queue: deque[tuple[str, int]] = deque()
        for tbl in seed_tables:
            if tbl not in seen:
                seen.add(tbl)
                ordered.append(tbl)
                queue.append((tbl, 0))
            if len(ordered) >= max_tables:
                break

        if force_event_time and "simulation.events" not in seen:
            if any(t in EVENT_BACKED_TABLES for t in ordered):
                if len(ordered) < max_tables:
                    seen.add("simulation.events")
                    ordered.append("simulation.events")

        # Steiner-bridge priority: pull missing 2-3 hop join bridges between top retrieved seeds before broad 1-hop BFS
        top_seeds = [t for t in ordered[:5] if t != "simulation.events"]
        direct_neighbors = {
            t: {e.dst_table for e in self.neighbors(t)}
            for t in top_seeds
        }
        for i, src_t in enumerate(top_seeds):
            for dst_t in top_seeds[i + 1 :]:
                if len(ordered) >= max_tables:
                    break
                if dst_t in direct_neighbors.get(src_t, set()):
                    continue
                path = self.shortest_join_path(src_t, dst_t)
                if 2 <= len(path) <= 3:
                    for edge in path[:-1]:
                        bridge_tbl = edge.dst_table
                        if bridge_tbl in blocked or bridge_tbl in seen:
                            continue
                        seen.add(bridge_tbl)
                        ordered.append(bridge_tbl)
                        queue.append((bridge_tbl, 0))
                        if len(ordered) >= max_tables:
                            break

        while queue and len(ordered) < max_tables:
            cur, depth = queue.popleft()
            if depth >= max_hops:
                continue
            for edge in self.neighbors(cur):
                nxt = edge.dst_table
                if nxt not in seen and nxt not in blocked:
                    seen.add(nxt)
                    ordered.append(nxt)
                    queue.append((nxt, depth + 1))
                    if len(ordered) >= max_tables:
                        break
        return ordered

    def shortest_join_path(self, src_table: str, dst_table: str) -> list[JoinEdge]:
        """Find a shortest join path (list of directed JoinEdges) using BFS."""
        if src_table == dst_table:
            return []
        visited: set[str] = {src_table}
        parent: dict[str, tuple[str, JoinEdge]] = {}
        queue: deque[str] = deque([src_table])
        while queue:
            cur = queue.popleft()
            for edge in self.neighbors(cur):
                nxt = edge.dst_table
                if nxt in visited:
                    continue
                visited.add(nxt)
                parent[nxt] = (cur, edge)
                if nxt == dst_table:
                    path: list[JoinEdge] = []
                    node = dst_table
                    while node != src_table:
                        prev_node, used_edge = parent[node]
                        path.append(used_edge)
                        node = prev_node
                    path.reverse()
                    return path
                queue.append(nxt)
        return []

    def format_join_hints(self, selected_tables: Iterable[str]) -> str:
        """Render valid JOIN predicates connecting the selected table subset."""
        selected = set(selected_tables)
        hints: list[str] = []
        for edge in self.edges:
            if edge.src_table in selected and edge.dst_table in selected:
                line = f"{edge.src_table}.{edge.src_col} = {edge.dst_table}.{edge.dst_col}"
                if edge.note:
                    line += f"  -- {edge.note}"
                hints.append(line)
        if "sales.returns" in selected and "sales.invoice_items" in selected:
            hints.append(
                "sales.returns.(invoice_id, line_no) = sales.invoice_items.(invoice_id, line_no)  -- Composite FK: luôn nối đủ CẢ invoice_id VÀ line_no"
            )
        return "\n".join(hints)

    def summary(self) -> dict[str, object]:
        by_type: dict[str, int] = {}
        deg: dict[str, int] = {}
        for edge in self.edges:
            by_type[edge.edge_type] = by_type.get(edge.edge_type, 0) + 1
            deg[edge.src_table] = deg.get(edge.src_table, 0) + 1
            deg[edge.dst_table] = deg.get(edge.dst_table, 0) + 1
        top_hubs = sorted(deg.items(), key=lambda kv: (-kv[1], kv[0]))[:12]
        return {
            "total_edges": len(self.edges),
            "by_type": by_type,
            "top_hubs": [{"table": k, "degree": v} for k, v in top_hubs],
        }

    def to_dict(self) -> dict[str, object]:
        return {
            "summary": self.summary(),
            "edges": [asdict(e) for e in self.edges],
        }

    def to_json(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(self.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")

    @classmethod
    def from_json(cls, path: Path) -> "ForeignKeyGraph":
        raw = json.loads(path.read_text(encoding="utf-8"))
        edges = [JoinEdge(**item) for item in raw.get("edges", [])]
        return cls(edges)
