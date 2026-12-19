"""Schema metadata extraction, serialization, and prompt formatting."""

from __future__ import annotations

import json
import sqlite3
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

try:
    import psycopg
    from psycopg import sql as psql
except ImportError:  # pragma: no cover - optional on offline Colab/SQLite runtimes
    psycopg = None  # type: ignore[assignment]
    psql = None  # type: ignore[assignment]

from .config import (
    ALLOWED_SCHEMA_SET,
    CHAT_DB_ROLE,
    DEFAULT_DB_NAME,
    EXCLUDED_OBJECTS,
    FORBIDDEN_COLUMNS,
    load_env,
)

# Concise domain annotations and enum hints for PostgreSQL retail twin objects.
TABLE_ANNOTATIONS: dict[str, str] = {
    "analytics.retail_daily": (
        "Doanh thu thuần và giá vốn theo ngày, cửa hàng, kênh (chưa VAT, đã trừ trả hàng)."
    ),
    "analytics.profit_loss": (
        "Báo cáo lãi lỗ theo tháng (month là ngày đầu tháng): net_sales, cogs, expenses, profit_before_income_tax."
    ),
    "analytics.balance_sheet": (
        "Bảng cân đối kế toán tổng hợp hiện tại: assets, liabilities, contributed_equity, accumulated_result."
    ),
    "analytics.liquidity": (
        "Thanh khoản hiện tại (không lọc ngày): till_cash, bank, pending_settlement, loan_principal."
    ),
    "analytics.cash_flow": "Dòng tiền theo tháng và nhóm hoạt động (OPERATING/INVESTING/FINANCING).",
    "analytics.customer_activity": "Tổng hợp trạng thái hoạt động, số lượt mua, lần mua cuối của khách hàng.",
    "analytics.known_obligations": "Các khoản công nợ đến hạn còn phải trả hoặc xử lý.",
    "dashboard_cache.daily_retail": (
        "Bảng tổng hợp nhanh doanh thu thuần và giá vốn theo ngày, cửa hàng, kênh (tương đồng retail_daily)."
    ),
    "dashboard_cache.daily_products": "Bảng tổng hợp nhanh số lượng bán ròng, doanh thu thuần và giá vốn theo ngày và sản phẩm.",
    "dashboard_cache.daily_cash": "Dòng tiền vào (inflow) và ra (outflow) theo ngày từ tài khoản CASH/BANK.",
    "dashboard_cache.daily_account_activity": "Biến động Nợ/Có hàng ngày theo mã tài khoản kế toán.",
    "accounting.balance_cache": "Số dư hiện tại theo mã tài khoản kế toán (AP/LOAN/SALES mang số âm Có).",
    "accounting.trial_balance": "Bảng cân đối phát sinh tài khoản kế toán (debit, credit).",
    "inventory.balances": "Tồn kho hiện hành theo kho và sản phẩm; tồn khả dụng = quantity - reserved.",
    "inventory.lots": "Chi tiết lô tồn kho FEFO theo ngày nhập (received_at) và hạn dùng (expires_on).",
    "master.stores": (
        "10 cửa hàng (lọc bằng s.id hoặc tên đầy đủ / ILIKE): "
        "1='Cửa hàng Q.1 — Bến Nghé', 2='Cửa hàng Q.3 — Võ Thị Sáu', 3='Cửa hàng Q.5 — Chợ Lớn', "
        "4='Cửa hàng Q.7 — Phú Mỹ Hưng', 5='Cửa hàng Bình Thạnh — Hàng Xanh', "
        "6='Cửa hàng Phú Nhuận — Phan Xích Long', 7='Cửa hàng Tân Bình — Cộng Hòa', "
        "8='Cửa hàng Gò Vấp — Quang Trung', 9='Cửa hàng TP. Thủ Đức — Thảo Điền', "
        "10='Cửa hàng Q.10 — Ba Tháng Hai'."
    ),
    "master.categories": (
        "6 ngành hàng: 1=Lương thực & Ngũ cốc, 2=Thực phẩm khô & Đóng hộp, 3=Đồ uống & Trà cà phê, "
        "4=Sữa & Sản phẩm từ sữa, 5=Gia vị & Nấu nướng, 6=Bánh kẹo & Đồ ăn vặt."
    ),
    "master.products": "Danh mục 60 sản phẩm với category_id và giá gốc base_cost.",
    "master.product_policies": "Đơn vị bán, bội số đặt hàng (purchase_multiple) và hạn sử dụng (shelf_life_days).",
    "hr.employees": "Danh sách nhân viên theo cửa hàng và chức danh (đã ẩn thông tin lương).",
    "sales.orders": "Đơn hàng; cần nối simulation.events e ON e.id = orders.id để lọc ngày occurred_at.",
    "sales.invoices": "Hóa đơn bán nối order_id -> sales.orders.id và id -> simulation.events.id (KHÔNG có cột occurred_at trên invoices; lấy e.occurred_at từ simulation.events).",
    "sales.invoice_items": "Chi tiết dòng hóa đơn (không có order_id, nối qua invoice_id).",
    "sales.returns": "Hàng trả lại nối theo cặp (invoice_id, line_no) với invoice_items và id -> simulation.events.id (KHÔNG có cột occurred_at trên returns/invoices; bắt buộc JOIN simulation.events e ON e.id = r.id để lọc e.occurred_at).",
    "sales.lost_demand": "Nhu cầu mất do hết hàng tại quầy (requested > available).",
    "sales.customer_loyalty": "Xếp hạng thành viên, tổng chi tiêu, số lượt mua, điểm tích lũy (đã ẩn phone).",
    "simulation.events": "Bảng mốc thời gian occurred_at (+07) dùng chung cho sales.*, finance.*, procurement.*, inventory.adjustments.",
}

SAMPLE_VALUE_COLUMNS: frozenset[str] = frozenset(
    {
        "channel",
        "status",
        "payment_method",
        "segment",
        "member_tier",
        "account_code",
        "category",
        "account_category",
        "job",
        "reason",
        "activity",
        "kind",
        "event_kind",
        "allocation_basis",
        "origin",
    }
)


@dataclass
class ColumnSpec:
    """Metadata description of one database column."""

    name: str
    data_type: str
    is_pk: bool = False
    is_fk: bool = False
    fk_target: str | None = None
    sample_values: list[str] = field(default_factory=list)


@dataclass
class TableSpec:
    """Metadata description of one table or view."""

    name: str
    schema: str
    short_name: str
    table_type: str
    est_rows: int = 0
    description: str = ""
    columns: list[ColumnSpec] = field(default_factory=list)

    def column_names(self) -> list[str]:
        return [c.name for c in self.columns]


@dataclass
class SchemaCatalog:
    """Structured database schema catalog for retrieval, linking, and AST checks."""

    db_name: str
    dialect: str
    as_of: str | None
    start_date: str | None
    dataset_version: str | None
    audit_summary: dict[str, Any]
    tables: dict[str, TableSpec]

    def table_names(self) -> list[str]:
        return list(self.tables.keys())

    def all_column_names(self) -> set[str]:
        cols: set[str] = set()
        for tbl in self.tables.values():
            for col in tbl.columns:
                cols.add(col.name)
        return cols

    def to_sqlglot_schema(self) -> dict[str, Any]:
        """Build nested dict compatible with sqlglot.optimizer.qualify."""
        schema: dict[str, Any] = {}
        for fq_name, spec in self.tables.items():
            col_dict = {col.name: (col.data_type or "UNKNOWN").upper() for col in spec.columns}
            if "." in fq_name:
                ns, tbl = fq_name.split(".", 1)
                schema.setdefault(ns, {})[tbl] = col_dict
            else:
                schema[fq_name] = col_dict
        return schema

    def format_for_prompt(
        self,
        table_names: list[str] | None = None,
        *,
        include_types: bool = False,
        include_annotations: bool = True,
        include_samples: bool = True,
    ) -> str:
        """Render a concise schema block for LLM prompts."""
        chosen = table_names if table_names is not None else self.table_names()
        lines: list[str] = []
        for tbl_name in chosen:
            spec = self.tables.get(tbl_name)
            if spec is None:
                continue
            col_parts: list[str] = []
            for col in spec.columns:
                part = col.name
                tags: list[str] = []
                if col.is_pk:
                    tags.append("PK")
                if col.is_fk and col.fk_target:
                    tags.append(f"FK->{col.fk_target}")
                if include_types and col.data_type:
                    tags.append(col.data_type)
                if include_samples and col.sample_values:
                    max_s = 8 if self.dialect == "postgres" else 5
                    vals = "|".join(col.sample_values[:max_s])
                    tags.append(f"vals=[{vals}]")
                if tags:
                    part = f"{part} ({', '.join(tags)})"
                col_parts.append(part)
            header = f"{spec.name}({', '.join(col_parts)})"
            if include_annotations and spec.description:
                lines.append(f"{header} -- {spec.description}")
            else:
                lines.append(header)
        return "\n".join(lines)

    def to_dict(self) -> dict[str, Any]:
        return {
            "db_name": self.db_name,
            "dialect": self.dialect,
            "as_of": self.as_of,
            "start_date": self.start_date,
            "dataset_version": self.dataset_version,
            "audit_summary": self.audit_summary,
            "tables": {k: asdict(v) for k, v in self.tables.items()},
        }

    def to_json(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(self.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "SchemaCatalog":
        tables: dict[str, TableSpec] = {}
        is_twin = raw.get("db_name") == "twin"
        for k, tbl_raw in raw["tables"].items():
            cols = [ColumnSpec(**c) for c in tbl_raw.get("columns", [])]
            desc = (TABLE_ANNOTATIONS.get(k) or tbl_raw.get("description", "")) if is_twin else tbl_raw.get("description", "")
            tables[k] = TableSpec(
                name=tbl_raw["name"],
                schema=tbl_raw.get("schema", ""),
                short_name=tbl_raw.get("short_name", k.split(".")[-1]),
                table_type=tbl_raw.get("table_type", "BASE TABLE"),
                est_rows=int(tbl_raw.get("est_rows", 0)),
                description=desc,
                columns=cols,
            )
        return cls(
            db_name=raw["db_name"],
            dialect=raw.get("dialect", "postgres"),
            as_of=raw.get("as_of"),
            start_date=raw.get("start_date"),
            dataset_version=raw.get("dataset_version"),
            audit_summary=raw.get("audit_summary", {}),
            tables=tables,
        )

    @classmethod
    def from_json(cls, path: Path) -> "SchemaCatalog":
        return cls.from_dict(json.loads(path.read_text(encoding="utf-8")))

    @classmethod
    def from_sqlite(
        cls,
        db_path: Path,
        db_name: str | None = None,
        *,
        tables_vi_entry: dict[str, Any] | None = None,
        sample_values_per_col: int = 12,
        strip_forbidden: bool = False,
    ) -> "SchemaCatalog":
        """Extract a schema catalog from an unqualified SQLite database (BIRD/MultiSpider)."""
        # Build optional Vietnamese table/column annotation & FK maps from MultiSpider tables_vi.json
        vi_table_desc: dict[str, str] = {}
        vi_col_desc: dict[tuple[str, str], str] = {}
        extra_fks: dict[tuple[str, str], str] = {}
        if tables_vi_entry:
            orig_tbls = tables_vi_entry.get("table_names_original") or []
            vi_tbls = tables_vi_entry.get("table_names") or []
            for ot, vt in zip(orig_tbls, vi_tbls):
                if ot and vt:
                    vi_table_desc[str(ot).lower()] = str(vt)
            orig_cols = tables_vi_entry.get("column_names_original") or []
            vi_cols = tables_vi_entry.get("column_names") or []
            for (t_idx, o_col), (_, v_col) in zip(orig_cols, vi_cols):
                if isinstance(t_idx, int) and 0 <= t_idx < len(orig_tbls) and o_col != "*":
                    vi_col_desc[(str(orig_tbls[t_idx]).lower(), str(o_col).lower())] = str(v_col)
            for src_idx, dst_idx in tables_vi_entry.get("foreign_keys") or []:
                if (
                    isinstance(src_idx, int)
                    and isinstance(dst_idx, int)
                    and 0 <= src_idx < len(orig_cols)
                    and 0 <= dst_idx < len(orig_cols)
                ):
                    st_i, sc = orig_cols[src_idx]
                    dt_i, dc = orig_cols[dst_idx]
                    if 0 <= st_i < len(orig_tbls) and 0 <= dt_i < len(orig_tbls):
                        extra_fks[(str(orig_tbls[st_i]).lower(), str(sc).lower())] = (
                            f"{orig_tbls[dt_i]}.{dc}"
                        )

        uri = f"file:{db_path.resolve()}?mode=ro"
        with sqlite3.connect(uri, uri=True) as conn:
            conn.text_factory = lambda b: b.decode("utf-8", errors="replace")
            tbl_rows = conn.execute(
                "SELECT name, type FROM sqlite_master WHERE type IN ('table','view') AND name NOT LIKE 'sqlite_%' ORDER BY name"
            ).fetchall()
            tables: dict[str, TableSpec] = {}
            for tbl_name, tbl_type in tbl_rows:
                pragma_cols = conn.execute(f'PRAGMA table_info("{tbl_name}")').fetchall()
                pragma_fks = conn.execute(f'PRAGMA foreign_key_list("{tbl_name}")').fetchall()
                fk_by_col: dict[str, str] = {}
                for fk in pragma_fks:
                    src_c = str(fk[3])
                    dst_t = str(fk[2])
                    dst_c = str(fk[4]) if fk[4] else ""
                    fk_by_col[src_c.lower()] = f"{dst_t}.{dst_c}" if dst_c else dst_t
                col_specs: list[ColumnSpec] = []
                col_vi_hints: list[str] = []
                for col in pragma_cols:
                    cname = str(col[1])
                    if strip_forbidden and cname.lower() in FORBIDDEN_COLUMNS:
                        continue
                    ctype = str(col[2] or "TEXT")
                    fk_target = fk_by_col.get(cname.lower()) or extra_fks.get((tbl_name.lower(), cname.lower()))
                    samples: list[str] = []
                    if sample_values_per_col > 0 and any(
                        tok in ctype.upper() for tok in ("TEXT", "CHAR", "CLOB", "VARCHAR", "")
                    ):
                        # Only sample non-numeric / string values cleanly with bounded scan
                        if not any(num in ctype.upper() for num in ("INT", "REAL", "FLOA", "DOUB", "NUM", "DEC", "BOOL")):
                            try:
                                q_samp = (
                                    f'SELECT DISTINCT "{cname}" FROM ('
                                    f'SELECT "{cname}" FROM "{tbl_name}" WHERE "{cname}" IS NOT NULL LIMIT 500'
                                    f') LIMIT {int(sample_values_per_col)}'
                                )
                                raw_s = conn.execute(q_samp).fetchall()
                                for (sv,) in raw_s:
                                    s_txt = str(sv).strip()
                                    if s_txt and len(s_txt) <= 40:
                                        samples.append(s_txt)
                            except sqlite3.Error:
                                samples = []
                    v_cdesc = vi_col_desc.get((tbl_name.lower(), cname.lower()))
                    if v_cdesc:
                        col_vi_hints.append(f"{cname}={v_cdesc}")
                    col_specs.append(
                        ColumnSpec(
                            name=cname,
                            data_type=ctype,
                            is_pk=bool(col[5]),
                            is_fk=bool(fk_target),
                            fk_target=fk_target,
                            sample_values=samples,
                        )
                    )
                t_desc = vi_table_desc.get(tbl_name.lower(), "")
                if col_vi_hints:
                    t_desc = f"{t_desc} ({'; '.join(col_vi_hints)})" if t_desc else "; ".join(col_vi_hints)
                est_rows = 0
                try:
                    est_rows = int(conn.execute(f'SELECT COUNT(*) FROM "{tbl_name}"').fetchone()[0])
                except sqlite3.Error:
                    est_rows = 0
                tables[tbl_name] = TableSpec(
                    name=tbl_name,
                    schema="",
                    short_name=tbl_name,
                    table_type="VIEW" if tbl_type == "view" else "BASE TABLE",
                    est_rows=est_rows,
                    description=t_desc,
                    columns=col_specs,
                )
        return cls(
            db_name=db_name or db_path.stem,
            dialect="sqlite",
            as_of=None,
            start_date=None,
            dataset_version=None,
            audit_summary={"total_db_objects": len(tables), "allowed_objects": len(tables)},
            tables=tables,
        )


def _fetch_distinct_samples(
    conn: psycopg.Connection,
    schema_name: str,
    table_name: str,
    col_name: str,
    limit: int = 15,
    scan_cap: int = 10000,
) -> list[str]:
    """Read up to `limit` distinct non-null values from a bounded sample scan."""
    stmt = psql.SQL(
        "SELECT DISTINCT val FROM ("
        "SELECT {col}::text AS val FROM {sch}.{tbl} "
        "WHERE {col} IS NOT NULL LIMIT %s"
        ") sub ORDER BY 1 LIMIT %s"
    ).format(
        col=psql.Identifier(col_name),
        sch=psql.Identifier(schema_name),
        tbl=psql.Identifier(table_name),
    )
    try:
        with conn.transaction():
            rows = conn.execute(stmt, (scan_cap, limit)).fetchall()
        return [str(r[0]) for r in rows if r[0] is not None]
    except psycopg.Error:
        return []


def extract_postgres_catalog(dbname: str = DEFAULT_DB_NAME) -> SchemaCatalog:
    """Connect read-only to PostgreSQL `twin` and build the allowlisted SchemaCatalog."""
    load_env()
    with psycopg.connect("", dbname=dbname, autocommit=True) as conn:
        with conn.transaction():
            conn.execute("SET TRANSACTION READ ONLY")
            conn.execute("SET LOCAL TIME ZONE 'Asia/Ho_Chi_Minh'")
            conn.execute("SET LOCAL statement_timeout='5s'")

            as_of_row = conn.execute(
                "SELECT processed_until, start_date, version FROM simulation.dataset LIMIT 1"
            ).fetchone()

            raw_tables = conn.execute(
                """
                SELECT t.table_schema, t.table_name, t.table_type,
                       COALESCE(c.reltuples::bigint, 0) AS est_rows
                FROM information_schema.tables t
                LEFT JOIN pg_namespace n ON n.nspname = t.table_schema
                LEFT JOIN pg_class c ON c.relnamespace = n.oid AND c.relname = t.table_name
                WHERE t.table_schema NOT IN ('pg_catalog', 'information_schema')
                ORDER BY t.table_schema, t.table_name
                """
            ).fetchall()

            raw_cols = conn.execute(
                """
                SELECT table_schema, table_name, column_name, data_type
                FROM information_schema.columns
                WHERE table_schema NOT IN ('pg_catalog', 'information_schema')
                ORDER BY table_schema, table_name, ordinal_position
                """
            ).fetchall()

            pk_rows = conn.execute(
                """
                SELECT tc.table_schema || '.' || tc.table_name AS tbl, kcu.column_name
                FROM information_schema.table_constraints tc
                JOIN information_schema.key_column_usage kcu
                  ON tc.constraint_name = kcu.constraint_name
                 AND tc.table_schema = kcu.table_schema
                WHERE tc.constraint_type = 'PRIMARY KEY'
                  AND tc.table_schema NOT IN ('pg_catalog', 'information_schema')
                """
            ).fetchall()

            fk_rows = conn.execute(
                """
                SELECT tc.table_schema || '.' || tc.table_name AS src_tbl,
                       kcu.column_name AS src_col,
                       kcu2.table_schema || '.' || kcu2.table_name AS dst_tbl,
                       kcu2.column_name AS dst_col
                FROM information_schema.table_constraints tc
                JOIN information_schema.key_column_usage kcu
                  ON tc.constraint_name = kcu.constraint_name
                 AND tc.table_schema = kcu.table_schema
                JOIN information_schema.referential_constraints rc
                  ON rc.constraint_name = tc.constraint_name
                 AND rc.constraint_schema = tc.table_schema
                JOIN information_schema.key_column_usage kcu2
                  ON rc.unique_constraint_name = kcu2.constraint_name
                 AND rc.unique_constraint_schema = kcu2.table_schema
                 AND kcu.position_in_unique_constraint = kcu2.ordinal_position
                WHERE tc.constraint_type = 'FOREIGN KEY'
                  AND tc.table_schema NOT IN ('pg_catalog', 'information_schema')
                """
            ).fetchall()

    pk_map: dict[str, set[str]] = {}
    for tbl, col in pk_rows:
        pk_map.setdefault(tbl, set()).add(col)

    fk_map: dict[tuple[str, str], str] = {}
    for src_tbl, src_col, dst_tbl, dst_col in fk_rows:
        if src_tbl in ALLOWED_SCHEMA_SET and dst_tbl in ALLOWED_SCHEMA_SET:
            fk_map[(src_tbl, src_col)] = f"{dst_tbl}.{dst_col}"

    cols_by_tbl: dict[str, list[tuple[str, str]]] = {}
    stripped_cols: list[str] = []
    for sch, tbl, cname, dtype in raw_cols:
        fq = f"{sch}.{tbl}"
        if fq not in ALLOWED_SCHEMA_SET:
            continue
        if cname.lower() in FORBIDDEN_COLUMNS:
            stripped_cols.append(f"{fq}.{cname}")
            continue
        cols_by_tbl.setdefault(fq, []).append((cname, dtype))

    tables: dict[str, TableSpec] = {}
    all_db_fq: set[str] = set()
    # Read distinct sample values as retail_chat_reader to validate role access too.
    with psycopg.connect("", dbname=dbname, autocommit=True) as sconn:
        with sconn.transaction():
            sconn.execute("SET TRANSACTION READ ONLY")
            sconn.execute(psql.SQL("SET LOCAL ROLE {}").format(psql.Identifier(CHAT_DB_ROLE)))
            sconn.execute("SET LOCAL TIME ZONE 'Asia/Ho_Chi_Minh'")
            sconn.execute("SET LOCAL statement_timeout='2s'")

            for sch, tbl, ttype, est_rows in raw_tables:
                fq = f"{sch}.{tbl}"
                all_db_fq.add(fq)
                if fq not in ALLOWED_SCHEMA_SET:
                    continue
                col_specs: list[ColumnSpec] = []
                for cname, dtype in cols_by_tbl.get(fq, []):
                    samples: list[str] = []
                    if ttype == "BASE TABLE" and cname.lower() in SAMPLE_VALUE_COLUMNS:
                        samples = _fetch_distinct_samples(sconn, sch, tbl, cname, limit=15)
                    col_specs.append(
                        ColumnSpec(
                            name=cname,
                            data_type=dtype,
                            is_pk=(cname in pk_map.get(fq, set())),
                            is_fk=((fq, cname) in fk_map),
                            fk_target=fk_map.get((fq, cname)),
                            sample_values=samples,
                        )
                    )
                tables[fq] = TableSpec(
                    name=fq,
                    schema=sch,
                    short_name=tbl,
                    table_type=ttype,
                    est_rows=max(0, int(est_rows or 0)),
                    description=TABLE_ANNOTATIONS.get(fq, ""),
                    columns=col_specs,
                )

    excluded_found = sorted(all_db_fq - ALLOWED_SCHEMA_SET)
    audit_summary = {
        "total_db_objects": len(all_db_fq),
        "base_tables_total": sum(1 for _, _, t, _ in raw_tables if t == "BASE TABLE"),
        "views_total": sum(1 for _, _, t, _ in raw_tables if t == "VIEW"),
        "allowed_objects": len(tables),
        "excluded_objects": len(excluded_found),
        "excluded_breakdown": {
            reason: sorted(k for k, v in EXCLUDED_OBJECTS.items() if v == reason and k in all_db_fq)
            for reason in sorted(set(EXCLUDED_OBJECTS.values()))
        },
        "stripped_forbidden_columns": sorted(stripped_cols),
        "total_allowed_columns": sum(len(t.columns) for t in tables.values()),
    }

    return SchemaCatalog(
        db_name=dbname,
        dialect="postgres",
        as_of=str(as_of_row[0]) if as_of_row else None,
        start_date=str(as_of_row[1]) if as_of_row else None,
        dataset_version=str(as_of_row[2]) if as_of_row else None,
        audit_summary=audit_summary,
        tables=tables,
    )
