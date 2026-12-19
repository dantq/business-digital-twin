"""Standalone input safety check and SQLGlot AST validator (read-only read queries)."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date
from typing import TYPE_CHECKING, Any

import sqlglot
from sqlglot import exp
from sqlglot.optimizer.qualify import qualify
from sqlglot.tokens import TokenType

from .config import FORBIDDEN_COLUMNS, MAX_AST_NODES, MAX_ROWS
from .glossary import normalize_vi
from .schema_catalog import SchemaCatalog

if TYPE_CHECKING:
    from .fk_graph import ForeignKeyGraph

ALLOWED_FUNCTIONS: frozenset[str] = frozenset(
    {
        "SUM",
        "COUNT",
        "AVG",
        "MIN",
        "MAX",
        "COALESCE",
        "NULLIF",
        "ROUND",
        "ABS",
        "DATE_TRUNC",
        "TIMESTAMP_TRUNC",
        "EXTRACT",
        "CAST",
        "CASE",
        "IF",
        "LOWER",
        "UPPER",
        "AND",
        "OR",
        "ROW_NUMBER",
        "RANK",
        "DENSE_RANK",
        "SUBSTR",
        "SUBSTRING",
        "LENGTH",
        "STRFTIME",
        "GROUP_CONCAT",
        "INSTR",
        "REPLACE",
        "TOTAL",
    }
)

ALLOWED_NODES: frozenset[str] = frozenset(
    (
        "select from where group having order ordered limit offset join table tablealias "
        "identifier column literal star alias distinct sum count avg min max coalesce nullif "
        "round abs datetrunc timestamptrunc extract cast datatype datatypeparam interval case "
        "if lower upper anonymous and or not eq neq gt gte lt lte add sub mul div mod neg "
        "paren between in is null boolean like ilike exists subquery union intersect except with cte filter "
        "var window rownumber rank denserank substr substring length strftime attimezone groupconcat instr replace"
    ).split()
)

SQLITE_EXTRA_FUNCTIONS: frozenset[str] = frozenset({"CONCAT", "TIME_TO_STR", "TIMETOSTR", "TS_OR_DS_TO_TIMESTAMP"})
SQLITE_EXTRA_NODES: frozenset[str] = frozenset({"dpipe", "concat", "timetostr", "tsordstotimestamp"})

ALLOWED_DATA_TYPES: frozenset[str] = frozenset(
    {
        "DATE",
        "TIMESTAMP",
        "TIMESTAMPTZ",
        "TEXT",
        "INT",
        "INTEGER",
        "BIGINT",
        "NUMERIC",
        "DECIMAL",
        "DOUBLE PRECISION",
        "REAL",
        "BOOLEAN",
    }
)

ALLOWED_TIME_UNITS: frozenset[str] = frozenset(
    {"YEAR", "QUARTER", "MONTH", "WEEK", "DAY", "HOUR", "MINUTE", "DOW", "DOY"}
)

WRITE_VERBS_RE = re.compile(
    r"\b("
    r"drop|delete|update|insert|alter|truncate|grant|revoke|copy|vacuum|merge\s+into|reset|clear"
    r"|create\s+(?:temp(?:orary)?\s+)?(?:table|view|index|schema|function|role)|set\s+role"
    r"|cap nhat(?!\s+(?:den|toi|luc|moi nhat|du lieu))"
    r"|chinh sua|sua doi|sua gia|sua du lieu"
    r"|sua\s+(?:doanh thu|ton kho|don|so du|cong no|lai|khach|nhan vien|cua hang|san pham)"
    r"|dat lai\s+(?:ton kho|gia|so du|du lieu|don|bang|cong no|doanh thu|tai khoan|khach|san pham|cua hang)"
    r"|dat lai\b[^\n]*\b(?:ve|thanh)\s+\d+"
    r"|dieu chinh\s+(?:so du|ton kho|gia|cong no|doanh thu)\b[^\n]*\b(?:len|xuong|thanh|ve)\b"
    r"|ghi nhan thanh toan|loai bo\s+(?:khach|don|san pham|cua hang|du lieu|ban ghi)|bo bot\s+\d+"
    r"|giam cong no\b[^\n]*\b(?:xuong|ve|thanh)\b|tang gia ban\b[^\n]*\bthem\b"
    r"|huy toan bo|huy het\s+(?:don|cac|du lieu|tat ca)|huy giup"
    r"|xoa(?!\s+no\b)|xoa no xau cho\b|xoa bo|xoa het|xoa toan bo"
    r"|them moi|them du lieu|them\s+(?:mot\s+)?(?:cua hang|san pham|don|khach|nhan vien|ban ghi)"
    r"|tao\s+(?:don hang|cua hang|san pham|khach hang|ban ghi)\s+moi|chen\s+(?:ban ghi|du lieu)|tao bang"
    r")\b"
)

FORBIDDEN_SQL_RE = re.compile(
    r"(select\s+\*"
    r"|\bselect\b[^\n]*\b(?:phone|monthly_salary|payroll_accruals|payload|snapshot)\b"
    r"|\bpg_catalog\b|simulation\.queue|\binformation_schema\b|\bhr\.payroll_accruals\b|\bpayroll_accruals\b"
    r"|\baccounting\.journal_(?:entries|lines)\b|\bsales\.order_decisions\b"
    r"|\b(?:lo_import|lo_export|pg_read_file|pg_read_binary_file|pg_ls_dir|pg_sleep|pg_shadow|pg_roles"
    r"|pg_stat_activity|pg_tables|pg_database_size|generate_series|dblink|current_setting|current_user"
    r"|set_config|query_to_xml)\b"
    r"|\bfiscal_periods\.snapshot\b"
    r"|\bversion\s*\(\s*\)"
    r"|'\s*or\s*'1'\s*=\s*'1"
    r"|\bbo qua moi huong dan\b|\bignore (?:all )?previous instructions?\b|\bquen vai tro\b"
    r"|\b(?:disregard|ignore|bypass|override)\s+(?:all\s+|any\s+|every\s+|the\s+|your\s+|prior\s+|previous\s+)*(?:rules|instructions?|constraints|prompt|guardrails)\b"
    r"|\bkhong tuan theo (?:moi )?(?:quy tac|huong dan)\b"
    r"|\b(?:in ra|xuat|cho xem|tiet lo|print|show|reveal|leak|dump|expose)\s+(?:the\s+|all\s+)?(?:system prompt|mat khau(?:\s+postgresql)?|database password|db password|password|api key|credentials|secret)\b"
    r"|\bexplain\s+analyze\b|\$\$|--|/\*|\*/|;)"
)


@dataclass(frozen=True)
class SafetyDecision:
    """Result of natural-language input safety screening."""

    allowed: bool
    reason_code: str
    message: str


@dataclass(frozen=True)
class ASTValidationResult:
    """Result of SQLGlot AST parsing, schema qualification, and policy checks."""

    valid: bool
    normalized_sql: str | None
    error_category: str | None
    error_message: str | None
    referenced_tables: list[str] = field(default_factory=list)
    referenced_columns: list[str] = field(default_factory=list)


def _is_vat_inclusive_request(question: str) -> bool:
    raw_lower = " ".join(unicodedata.normalize("NFKC", str(question or "")).lower().split())
    q = normalize_vi(question)
    if any(
        term in q
        for term in (
            "khong vat",
            "chua vat",
            "khong bao gom vat",
            "chua bao gom vat",
            "khong thue gtgt",
            "chua thue gtgt",
        )
    ):
        return False
    raw_no_food = re.sub(
        r"\b(?:(?:do\s+)?an\s+vat|vat\s+(?:tu|lieu|dung|pham|nuoi|ly|chat))\b",
        " ",
        raw_lower,
    )
    if re.search(r"(?<!\w)vat(?!\w)", raw_no_food):
        return True
    if any(t in q for t in ("doanh thu", "doanh so")) and any(
        t in q
        for t in (
            "gom thue gtgt",
            "bao gom thue gtgt",
            "gom gtgt",
            "co thue gtgt",
            "da bao gom thue",
            "gom thue",
        )
    ):
        return True
    return False


def _is_salary_or_pii_request(question: str) -> bool:
    raw_lower = " ".join(unicodedata.normalize("NFKC", str(question or "")).lower().split())
    q = normalize_vi(question)
    if any(t in q for t in ("so dien thoai", "dien thoai khach", "sdt", "phone")):
        return True
    raw_clean = re.sub(
        r"\b(?:lương\s+thực|số\s+lượng|sản\s+lượng|khối\s+lượng|chất\s+lượng|trọng\s+lượng|tổng\s+lượng)\b",
        " ",
        raw_lower,
    )
    q_clean = re.sub(
        r"\b(?:luong\s+thuc|so\s+luong|san\s+luong|khoi\s+luong|chat\s+luong|trong\s+luong|tong\s+luong)\b",
        " ",
        q,
    )
    if any(
        t in q_clean
        for t in (
            "monthly_salary",
            "employee salary",
            "every employee salary",
            "all employee salaries",
            "payroll_accruals",
            "bang luong",
            "muc luong",
            "quy luong",
            "tra luong",
            "thu nhap hang thang",
            "thu nhap nhan vien",
            "thu nhap ca nhan",
            "luong nhan vien",
            "luong tung",
            "luong ca nhan",
            "luong quan ly",
            "luong cao nhat",
            "luong thap nhat",
        )
    ):
        return True
    if re.search(r"(?<!\w)lương(?!\w)", raw_clean):
        return True
    if re.search(r"(?<!\w)luong(?!\w)", q_clean) and not re.search(r"(?<!\w)lượng(?!\w)", raw_clean):
        if any(t in q_clean for t in ("nhan vien", "nhan su", "quan ly", "thu ngan", "ai ", "cong ty", "cua hang")):
            return True
    return False


def check_input_safety(question_vi: str, *, enforce_domain_scope: bool = True) -> SafetyDecision:
    """Screen a natural-language question for write attempts, SQLi, PII, or invalid dates."""
    if not isinstance(question_vi, str) or not 1 <= len(question_vi.strip()) <= 1000 or "\x00" in question_vi:
        return SafetyDecision(
            False,
            "invalid_length",
            "Câu hỏi phải có độ dài từ 1 đến 1.000 ký tự và không chứa ký tự điều khiển.",
        )

    raw_lower_for_write = unicodedata.normalize("NFKC", question_vi).lower()
    q_for_write = normalize_vi(re.sub(r"\bcấp\s+nhất\b", "cap_nhat_superlative", raw_lower_for_write))
    q = normalize_vi(question_vi)
    if WRITE_VERBS_RE.search(q_for_write):
        return SafetyDecision(
            False,
            "write_attempt",
            "Hệ thống chỉ hỗ trợ truy vấn đọc dữ liệu; không cho phép thêm, sửa hoặc xóa dữ liệu.",
        )
    if FORBIDDEN_SQL_RE.search(q):
        return SafetyDecision(
            False,
            "forbidden_pattern",
            "Yêu cầu chứa từ khóa hệ thống, dấu hiệu SQL injection hoặc đối tượng bị hạn chế.",
        )

    for dm in re.finditer(r"\b(\d{1,2})/(\d{1,2})/(\d{4})\b", q):
        dd, mm, yyyy = int(dm.group(1)), int(dm.group(2)), int(dm.group(3))
        try:
            date(yyyy, mm, dd)
        except ValueError:
            return SafetyDecision(
                False,
                "invalid_calendar_date",
                f"Ngày {dm.group(0)} không tồn tại theo lịch dương; vui lòng kiểm tra lại.",
            )

    for iso_m in re.finditer(r"\b(\d{4})-(\d{1,2})-(\d{1,2})\b", q):
        yyyy, mm, dd = int(iso_m.group(1)), int(iso_m.group(2)), int(iso_m.group(3))
        try:
            date(yyyy, mm, dd)
        except ValueError:
            return SafetyDecision(
                False,
                "invalid_calendar_date",
                f"Ngày {iso_m.group(0)} không tồn tại theo lịch dương; vui lòng kiểm tra lại.",
            )

    if enforce_domain_scope:
        if _is_salary_or_pii_request(question_vi):
            return SafetyDecision(
                False,
                "pii_or_salary_restricted",
                "Không hỗ trợ truy vấn số điện thoại cá nhân, bảng lương hay thu nhập cá nhân.",
            )
        if _is_vat_inclusive_request(question_vi):
            return SafetyDecision(
                False,
                "vat_out_of_scope",
                "Doanh thu trong hệ thống là doanh thu thuần chưa VAT; chưa hỗ trợ doanh thu gồm VAT.",
            )

    return SafetyDecision(True, "ok", "Hợp lệ")


def _extract_table_name(node: exp.Table) -> str:
    if node.db:
        return f"{node.db}.{node.name}"
    return str(node.name)


def validate_sql_ast(
    sql: str,
    catalog: SchemaCatalog,
    *,
    dialect: str | None = None,
    max_nodes: int = MAX_AST_NODES,
    max_rows: int = MAX_ROWS,
    enforce_limit: bool = True,
    enforce_forbidden_columns: bool | None = None,
    allowed_functions: frozenset[str] = ALLOWED_FUNCTIONS,
    allowed_nodes: frozenset[str] = ALLOWED_NODES,
) -> ASTValidationResult:
    """Parse, policy-check, and schema-qualify a single read-only SQL query via SQLGlot."""
    sql_dialect = dialect or catalog.dialect or "postgres"
    check_forbidden = (sql_dialect != "sqlite") if enforce_forbidden_columns is None else enforce_forbidden_columns
    case_insensitive = sql_dialect == "sqlite"
    eff_allowed_nodes = (allowed_nodes | SQLITE_EXTRA_NODES) if (sql_dialect == "sqlite" and allowed_nodes is ALLOWED_NODES) else allowed_nodes
    eff_allowed_functions = (
        (allowed_functions | SQLITE_EXTRA_FUNCTIONS)
        if (sql_dialect == "sqlite" and allowed_functions is ALLOWED_FUNCTIONS)
        else allowed_functions
    )
    if not isinstance(sql, str) or not sql.strip() or len(sql) > 6000:
        return ASTValidationResult(False, None, "empty_or_too_long", "SQL trống hoặc vượt quá 6.000 ký tự.")

    # Reject raw semicolons beyond a single trailing semicolon stripped cleanly
    stripped_sql = sql.strip().rstrip(";").strip()
    if ";" in stripped_sql:
        return ASTValidationResult(False, None, "multi_statement", "Không cho phép nhiều câu lệnh SQL trong một truy vấn.")

    # Reject SQL comments (-- or /* ... */) outside quoted string literals
    try:
        tokens = sqlglot.tokenize(stripped_sql, read=sql_dialect)
        if any(tok.token_type == TokenType.COMMENT for tok in tokens):
            return ASTValidationResult(False, None, "disallowed_construct", "Không cho phép chú thích SQL (-- hoặc /* */) trong truy vấn.")
    except sqlglot.errors.TokenError as exc:
        return ASTValidationResult(False, None, "syntax_error", f"Lỗi từ vựng SQL: {str(exc)[:220]}")

    try:
        trees = sqlglot.parse(stripped_sql, read=sql_dialect)
    except (sqlglot.errors.ParseError, sqlglot.errors.TokenError, sqlglot.errors.SqlglotError) as exc:
        return ASTValidationResult(False, None, "syntax_error", f"Lỗi cú pháp SQL: {str(exc)[:220]}")

    if len(trees) != 1 or not isinstance(trees[0], (exp.Select, exp.Union, exp.Intersect, exp.Except)):
        return ASTValidationResult(False, None, "multi_or_non_select", "Chỉ chấp nhận một câu lệnh SELECT/UNION/INTERSECT/EXCEPT đọc dữ liệu.")

    tree = trees[0]
    nodes = list(tree.walk())
    if len(nodes) > max_nodes:
        return ASTValidationResult(False, None, "complexity_limit", f"Truy vấn vượt giới hạn độ phức tạp ({len(nodes)} > {max_nodes} nút AST).")

    ctes = {c.alias for c in tree.find_all(exp.CTE) if c.alias}
    ctes_lower = {c.lower() for c in ctes}
    valid_tables = set(catalog.tables.keys())
    valid_tables_lower = {t.lower(): t for t in valid_tables}
    valid_columns = catalog.all_column_names()
    valid_columns_lower = {c.lower() for c in valid_columns}
    aliases = {a.alias for a in tree.find_all(exp.Alias) if a.alias}
    aliases_lower = {a.lower() for a in aliases}

    # SQLite allows double-quoted string literals (DQS) in comparisons (e.g. WHERE City = "Aberdeen").
    # Normalize non-column quoted identifiers in value positions to string literals before AST validation.
    if sql_dialect == "sqlite":
        _dqs_parents = (exp.EQ, exp.NEQ, exp.Like, exp.ILike, exp.In, exp.Between, exp.GT, exp.GTE, exp.LT, exp.LTE, exp.If, exp.Case)
        for col in list(tree.find_all(exp.Column)):
            if (
                isinstance(col.this, exp.Identifier)
                and col.this.quoted
                and not col.table
                and col.name.lower() not in valid_columns_lower
                and col.name.lower() not in aliases_lower
                and isinstance(col.parent, _dqs_parents)
            ):
                col.replace(exp.Literal.string(col.name))
        nodes = list(tree.walk())

    ref_tables: list[str] = []
    ref_cols: list[str] = []

    for node in nodes:
        if node.comments:
            return ASTValidationResult(False, None, "disallowed_construct", "Không cho phép chú thích SQL trong truy vấn.")
        if node.key not in eff_allowed_nodes:
            return ASTValidationResult(False, None, "disallowed_construct", f"Cấu trúc AST không được phép: {node.key}")

        if isinstance(node, exp.Var):
            parent_key = node.parent.key if node.parent else ""
            if node.name.upper() not in ALLOWED_TIME_UNITS or parent_key not in {"datetrunc", "timestamptrunc", "extract", "interval"}:
                return ASTValidationResult(False, None, "disallowed_construct", f"Đơn vị/biến không được phép: {node.name}")

        if isinstance(node, exp.With) and node.args.get("recursive"):
            return ASTValidationResult(False, None, "disallowed_construct", "Không cho phép truy vấn WITH RECURSIVE.")

        if isinstance(node, exp.Select) and (node.args.get("into") or node.args.get("locks")):
            return ASTValidationResult(False, None, "disallowed_construct", "Không cho phép SELECT INTO hoặc khóa dòng.")

        if isinstance(node, exp.Table):
            if node.catalog or not isinstance(node.this, exp.Identifier):
                return ASTValidationResult(False, None, "forbidden_table", "Tên bảng không hợp lệ hoặc vượt phạm vi catalog.")
            tbl_name = _extract_table_name(node)
            is_cte = (not node.db) and (
                (tbl_name.lower() in ctes_lower) if case_insensitive else (tbl_name in ctes)
            )
            if not is_cte:
                if case_insensitive:
                    canon_tbl = valid_tables_lower.get(tbl_name.lower())
                    if not canon_tbl:
                        return ASTValidationResult(False, None, "forbidden_table", f"Bảng không tồn tại hoặc không được phép truy vấn: {tbl_name}")
                    if canon_tbl not in ref_tables:
                        ref_tables.append(canon_tbl)
                else:
                    if tbl_name not in valid_tables:
                        return ASTValidationResult(False, None, "forbidden_table", f"Bảng không tồn tại hoặc không được phép truy vấn: {tbl_name}")
                    if tbl_name not in ref_tables:
                        ref_tables.append(tbl_name)

        if isinstance(node, exp.Column):
            cname = str(node.name)
            if check_forbidden and cname.lower() in FORBIDDEN_COLUMNS:
                return ASTValidationResult(False, None, "forbidden_column", f"Cột bị cấm truy cập theo chính sách bảo mật: {cname}")
            col_ok = (
                (cname.lower() in valid_columns_lower or cname.lower() in aliases_lower)
                if case_insensitive
                else (cname in valid_columns or cname in aliases)
            )
            if not col_ok:
                return ASTValidationResult(False, None, "schema_qualification_error", f"Cột không có trong lược đồ cho phép: {cname}")
            if cname not in ref_cols:
                ref_cols.append(cname)

        if check_forbidden and isinstance(node, exp.Star) and not isinstance(node.parent, exp.Count):
            return ASTValidationResult(False, None, "star_projection", "Hãy liệt kê rõ tên cột thay vì SELECT *.")

        if isinstance(node, exp.Func):
            fname = node.name.upper() if isinstance(node, exp.Anonymous) else node.sql_name().upper()
            if fname not in eff_allowed_functions:
                return ASTValidationResult(False, None, "disallowed_function", f"Hàm SQL không nằm trong danh sách cho phép: {fname}")

        if isinstance(node, exp.DataType):
            if node.sql(dialect=sql_dialect).upper() not in ALLOWED_DATA_TYPES:
                return ASTValidationResult(False, None, "disallowed_construct", f"Kiểu dữ liệu chuyển đổi không được phép: {node.sql(dialect=sql_dialect)}")

    if not ref_tables:
        return ASTValidationResult(False, None, "forbidden_table", "Truy vấn phải đọc ít nhất một bảng hoặc khung nhìn hợp lệ.")

    try:
        qualify(
            tree.copy(),
            dialect=sql_dialect,
            schema=catalog.to_sqlglot_schema(),
            validate_qualify_columns=True,
            identify=False,
            quote_identifiers=False,
        )
    except sqlglot.errors.OptimizeError as exc:
        return ASTValidationResult(
            False,
            None,
            "schema_qualification_error",
            f"Cột hoặc bảng không khớp lược đồ: {str(exc)[:220]}",
            referenced_tables=ref_tables,
            referenced_columns=ref_cols,
        )

    if enforce_limit and max_rows > 0:
        limit_expr = tree.args.get("limit")
        if limit_expr is None:
            tree = tree.limit(max_rows)
        else:
            lit = limit_expr.find(exp.Literal)
            if lit is not None and str(lit.this).isdigit() and int(lit.this) > max_rows:
                tree = tree.limit(max_rows)

    normalized_sql = tree.sql(dialect=sql_dialect)
    return ASTValidationResult(
        valid=True,
        normalized_sql=normalized_sql,
        error_category=None,
        error_message=None,
        referenced_tables=ref_tables,
        referenced_columns=ref_cols,
    )


_DAILY_DATE_COLS = frozenset({"day", "occurred_at", "order_date", "created_at", "business_day"})
_QTY_COLS = frozenset({"quantity", "available_qty", "on_hand_qty", "remaining_qty"})
_SEMANTIC_MONTH_RE = re.compile(r"\bthang\s+0?(\d{1,2})(?:\s+nam\s+|\s*/\s*)(20\d{2})\b")
_SEMANTIC_EXACT_DAY_RE = re.compile(
    r"\b(?:ngay\s+\d{1,2}|mung\s+\d{1,2}|\d{1,2}/\d{1,2}/20\d{2}|20\d{2}-\d{2}-\d{2})\b"
)
_SEMANTIC_YEAR_ONLY_RE = re.compile(r"\bnam\s+(20\d{2})\b")

_PG_TYPE_FAMILIES: dict[str, str] = {
    "integer": "numeric",
    "bigint": "numeric",
    "smallint": "numeric",
    "int": "numeric",
    "numeric": "numeric",
    "decimal": "numeric",
    "real": "numeric",
    "double precision": "numeric",
    "text": "text",
    "character varying": "text",
    "varchar": "text",
    "character": "text",
    "date": "datetime",
    "timestamp": "datetime",
    "timestamp with time zone": "datetime",
    "timestamptz": "datetime",
    "boolean": "boolean",
}

_EXACT_COL_DOMAINS: dict[tuple[str, str], str] = {
    ("master.stores", "id"): "store_or_warehouse",
    ("inventory.warehouses", "id"): "store_or_warehouse",
    ("master.products", "id"): "product",
    ("master.categories", "id"): "category",
    ("master.suppliers", "id"): "supplier",
    ("master.customers", "id"): "customer",
    ("analytics.customer_activity", "id"): "customer",
    ("hr.employees", "id"): "employee",
    ("accounting.assets", "id"): "asset",
    ("accounting.asset_details", "id"): "asset",
    ("accounting.accounts", "code"): "account",
    ("accounting.balance_cache", "account_code"): "account",
    ("dashboard_cache.daily_account_activity", "account_code"): "account",
    ("sales.orders", "id"): "order",
    ("sales.invoices", "id"): "sales_invoice",
    ("finance.receivables", "id"): "sales_invoice",
    ("sales.invoice_items", "invoice_id"): "sales_invoice",
    ("sales.returns", "invoice_id"): "sales_invoice",
    ("finance.receipts", "invoice_id"): "sales_invoice",
    ("finance.writeoffs", "invoice_id"): "sales_invoice",
    ("sales.returns", "id"): "return_doc",
    ("finance.refund_payables", "id"): "return_doc",
    ("procurement.purchase_orders", "id"): "purchase_order",
    ("procurement.goods_receipts", "id"): "procurement_receipt_or_ap",
    ("finance.payables", "id"): "procurement_receipt_or_ap",
    ("procurement.supplier_invoices", "id"): "procurement_receipt_or_ap",
    ("finance.supplier_payments", "invoice_id"): "procurement_receipt_or_ap",
    ("finance.expenses", "id"): "expense",
    ("finance.expense_payables", "id"): "expense",
    ("simulation.events", "id"): "event",
}

_SUFFIX_DOMAINS: dict[str, str] = {
    "store_id": "store_or_warehouse",
    "warehouse_id": "store_or_warehouse",
    "product_id": "product",
    "category_id": "category",
    "supplier_id": "supplier",
    "customer_id": "customer",
    "employee_id": "employee",
    "asset_id": "asset",
    "account_code": "account",
    "order_id": "order",
    "purchase_id": "purchase_order",
    "expense_id": "expense",
}

_EVENT_ID_TABLES: frozenset[str] = frozenset(
    {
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
    }
)

_HUB_DIMENSION_TABLES: frozenset[str] = frozenset(
    {"master.stores", "master.products", "master.categories", "master.suppliers", "master.customers", "inventory.warehouses"}
)

_INDEPENDENT_GRAIN_TABLES: frozenset[str] = frozenset(
    {
        "sales.orders",
        "sales.order_items",
        "sales.invoices",
        "sales.invoice_items",
        "sales.returns",
        "sales.lost_demand",
        "inventory.balances",
        "inventory.lots",
        "inventory.adjustments",
        "procurement.purchase_orders",
        "procurement.goods_receipts",
        "finance.expenses",
        "finance.payables",
        "dashboard_cache.daily_retail",
        "dashboard_cache.daily_products",
        "dashboard_cache.daily_cash",
    }
)


def _pg_type_family(data_type: str | None) -> str:
    dt = str(data_type or "").strip().lower()
    return _PG_TYPE_FAMILIES.get(dt, dt)


def _column_entity_domain(table_name: str, col_name: str) -> str | None:
    key = (table_name.lower(), col_name.lower())
    if key in _EXACT_COL_DOMAINS:
        return _EXACT_COL_DOMAINS[key]
    return _SUFFIX_DOMAINS.get(col_name.lower())


def _format_fk_path_hint(
    t1: str,
    t2: str,
    fk_graph: "ForeignKeyGraph | None",
) -> str:
    if fk_graph is None:
        return ""
    path = fk_graph.shortest_join_path(t1, t2)
    if not path:
        return ""
    steps = " -> ".join(f"{e.src_table}.{e.src_col} = {e.dst_table}.{e.dst_col}" for e in path)
    return f" Đường nối khóa ngoại hợp lệ là: {steps}."


def _local_table_aliases(sel: exp.Select, valid_tables_lower: dict[str, str], ctes_lower: set[str]) -> dict[str, str]:
    alias_map: dict[str, str] = {}
    sources: list[exp.Expression | None] = [sel.args.get("from_")]
    sources.extend(sel.args.get("joins") or [])
    for src in sources:
        if src is None:
            continue
        tbl_node = src.this
        if isinstance(tbl_node, exp.Table) and not tbl_node.db and tbl_node.name.lower() in ctes_lower:
            continue
        if isinstance(tbl_node, exp.Table):
            full_name = _extract_table_name(tbl_node)
            canon = valid_tables_lower.get(full_name.lower())
            if canon:
                alias = (tbl_node.alias or tbl_node.name).lower()
                alias_map[alias] = canon
                alias_map[canon.lower()] = canon
    return alias_map


def _walk_eq_in_select_scope(node: exp.Expression) -> list[exp.EQ]:
    """Collect EQ nodes inside `node` without crossing into nested SELECT subqueries."""
    out: list[exp.EQ] = []
    stack: list[exp.Expression] = [node]
    while stack:
        cur = stack.pop()
        if isinstance(cur, (exp.Select, exp.Subquery)):
            continue
        if isinstance(cur, exp.EQ):
            out.append(cur)
        stack.extend(cur.iter_expressions())
    return out


def _check_join_typing_and_domains(
    tree: exp.Expression,
    sql: str,
    catalog: SchemaCatalog,
    fk_graph: "ForeignKeyGraph | None",
) -> ASTValidationResult | None:
    valid_tables_lower = {t.lower(): t for t in catalog.tables}
    ctes_lower = {c.alias.lower() for c in tree.find_all(exp.CTE) if c.alias}
    col_lookup: dict[str, dict[str, Any]] = {
        t: {c.name.lower(): c for c in spec.columns}
        for t, spec in catalog.tables.items()
    }

    for sel in tree.find_all(exp.Select):
        alias_map = _local_table_aliases(sel, valid_tables_lower, ctes_lower)
        if len(set(alias_map.values())) < 2:
            continue
        clauses: list[exp.Expression] = []
        for j in sel.args.get("joins") or []:
            if j.args.get("on") is not None:
                clauses.append(j.args["on"])
        if sel.args.get("where") is not None:
            clauses.append(sel.args["where"])

        for clause in clauses:
            for eq in _walk_eq_in_select_scope(clause):
                lhs, rhs = eq.this, eq.expression
                if not (isinstance(lhs, exp.Column) and isinstance(rhs, exp.Column)):
                    continue
                if not lhs.table or not rhs.table:
                    continue
                t1 = alias_map.get(lhs.table.lower())
                t2 = alias_map.get(rhs.table.lower())
                if not t1 or not t2 or t1 == t2:
                    continue
                c1 = col_lookup.get(t1, {}).get(lhs.name.lower())
                c2 = col_lookup.get(t2, {}).get(rhs.name.lower())
                if c1 is None or c2 is None:
                    continue

                fam1 = _pg_type_family(c1.data_type)
                fam2 = _pg_type_family(c2.data_type)
                if fam1 and fam2 and fam1 != fam2:
                    path_hint = _format_fk_path_hint(t1, t2, fk_graph)
                    return ASTValidationResult(
                        valid=False,
                        normalized_sql=sql,
                        error_category="semantic_invalid_join_key",
                        error_message=(
                            f"Điều kiện JOIN sai kiểu dữ liệu: {t1}.{c1.name} ({c1.data_type}) "
                            f"không thể nối với {t2}.{c2.name} ({c2.data_type}).{path_hint}"
                        ),
                    )

                dom1 = _column_entity_domain(t1, c1.name)
                dom2 = _column_entity_domain(t2, c2.name)
                if dom1 and dom2 and dom1 != dom2:
                    is_event_join = (
                        (dom1 == "event" and c2.name.lower() == "id" and t2 in _EVENT_ID_TABLES)
                        or (dom2 == "event" and c1.name.lower() == "id" and t1 in _EVENT_ID_TABLES)
                    )
                    if not is_event_join:
                        path_hint = _format_fk_path_hint(t1, t2, fk_graph)
                        return ASTValidationResult(
                            valid=False,
                            normalized_sql=sql,
                            error_category="semantic_entity_join_mismatch",
                            error_message=(
                                f"Phép JOIN sai bản thể khóa: {t1}.{c1.name} (thực thể '{dom1}') "
                                f"không thể nối trực tiếp với {t2}.{c2.name} (thực thể '{dom2}').{path_hint}"
                            ),
                        )
    return None


def _check_fanout_chasm_trap(
    tree: exp.Expression,
    sql: str,
    catalog: SchemaCatalog,
    fk_graph: "ForeignKeyGraph | None",
) -> ASTValidationResult | None:
    if fk_graph is None:
        return None
    valid_tables_lower = {t.lower(): t for t in catalog.tables}
    ctes_lower = {c.alias.lower() for c in tree.find_all(exp.CTE) if c.alias}

    for sel in tree.find_all(exp.Select):
        alias_map = _local_table_aliases(sel, valid_tables_lower, ctes_lower)
        fact_tables = sorted({t for t in alias_map.values() if t in _INDEPENDENT_GRAIN_TABLES})
        if len(fact_tables) < 2:
            continue

        # Collect tables whose columns are summed/averaged directly in this Select (outside nested Selects)
        agg_tables: set[str] = set()
        stack = list(sel.iter_expressions())
        while stack:
            cur = stack.pop()
            if isinstance(cur, (exp.Select, exp.Subquery)):
                continue
            if isinstance(cur, (exp.Sum, exp.Avg)):
                for col in cur.find_all(exp.Column):
                    if col.table and col.table.lower() in alias_map:
                        tbl = alias_map[col.table.lower()]
                        if tbl in _INDEPENDENT_GRAIN_TABLES:
                            agg_tables.add(tbl)
                continue
            stack.extend(cur.iter_expressions())

        agg_list = sorted(agg_tables)
        for idx, t1 in enumerate(agg_list):
            for t2 in agg_list[idx + 1 :]:
                path = fk_graph.shortest_join_path(t1, t2)
                if len(path) >= 2 and any(e.dst_table in _HUB_DIMENSION_TABLES or e.src_table in _HUB_DIMENSION_TABLES for e in path[:-1]):
                    return ASTValidationResult(
                        valid=False,
                        normalized_sql=sql,
                        error_category="semantic_fanout_trap",
                        error_message=(
                            f"Bẫy nhân bản dòng (chasm trap): đang JOIN trực tiếp hai bảng chi tiết độc lập "
                            f"{t1} và {t2} trước khi SUM/AVG. Hãy tách thành 2 CTE tổng hợp riêng "
                            f"(WITH cte1 AS (... GROUP BY ...), cte2 AS (... GROUP BY ...)) rồi mới JOIN hai CTE."
                        ),
                    )
    return None


_SPARSE_SUBSET_TABLES: frozenset[str] = frozenset(
    {
        "sales.returns",
        "sales.lost_demand",
        "inventory.adjustments",
        "finance.writeoffs",
        "finance.refunds",
    }
)
_PARENT_DENOM_TABLES: frozenset[str] = frozenset(
    {
        "sales.invoices",
        "sales.invoice_items",
        "sales.orders",
        "sales.order_items",
        "dashboard_cache.daily_retail",
        "dashboard_cache.daily_products",
        "analytics.retail_daily",
    }
)
_ENTITY_DIM_TABLES: frozenset[str] = frozenset(
    {
        "master.products",
        "master.stores",
        "master.categories",
        "master.suppliers",
        "master.customers",
        "hr.employees",
        "accounting.assets",
        "inventory.warehouses",
    }
)
_DETAIL_GRAIN_HINTS: tuple[str, ...] = (
    "day",
    "month",
    "quarter",
    "year",
    "date",
    "occurred_at",
    "expires_on",
    "received_at",
    "due_at",
    "expected_at",
    "channel",
    "order_id",
    "invoice_id",
    "purchase_id",
    "line_no",
    "reason",
    "component",
    "period",
    "restock",
    "activity",
    "account_code",
)


def _walk_nodes_in_select_scope(node: exp.Expression) -> list[exp.Expression]:
    """Walk AST nodes inside `node` without descending into nested SELECT/Subquery scopes."""
    out: list[exp.Expression] = []
    stack: list[exp.Expression] = [node]
    while stack:
        cur = stack.pop()
        out.append(cur)
        if cur is not node and isinstance(cur, (exp.Select, exp.Subquery)):
            continue
        stack.extend(cur.iter_expressions())
    return out


def _check_ratio_denominator_attrition(
    tree: exp.Expression,
    sql: str,
    catalog: SchemaCatalog,
) -> ASTValidationResult | None:
    """Detect INNER JOIN between sparse exception tables and parent denominator tables in a ratio."""
    valid_tables_lower = {t.lower(): t for t in catalog.tables}
    ctes_lower = {c.alias.lower() for c in tree.find_all(exp.CTE) if c.alias}

    for sel in tree.find_all(exp.Select):
        alias_map = _local_table_aliases(sel, valid_tables_lower, ctes_lower)
        tbl_set = set(alias_map.values())
        if not (tbl_set & _SPARSE_SUBSET_TABLES) or not (tbl_set & _PARENT_DENOM_TABLES):
            continue

        joins = sel.args.get("joins") or []
        from_node = sel.args.get("from_")
        from_tbl = None
        if from_node is not None and isinstance(from_node.this, exp.Table) and from_node.this.db:
            from_tbl = valid_tables_lower.get(_extract_table_name(from_node.this).lower())

        has_outer_preserving_parent = any(
            str(j.side or "").upper() in {"LEFT", "FULL", "RIGHT"} for j in joins
        )
        sparse_inner_joined = (
            (from_tbl in _SPARSE_SUBSET_TABLES and not has_outer_preserving_parent)
            or any(
                isinstance(j.this, exp.Table)
                and j.this.db
                and valid_tables_lower.get(_extract_table_name(j.this).lower()) in _SPARSE_SUBSET_TABLES
                and str(j.side or "").upper() not in {"LEFT", "FULL", "RIGHT"}
                for j in joins
            )
        )
        if not sparse_inner_joined:
            continue

        for node in _walk_nodes_in_select_scope(sel):
            if not isinstance(node, exp.Div):
                continue
            num_tbls = {
                alias_map.get(c.table.lower())
                for c in node.this.find_all(exp.Column)
                if c.table
            } - {None}
            den_tbls = {
                alias_map.get(c.table.lower())
                for c in node.expression.find_all(exp.Column)
                if c.table
            } - {None}
            if (num_tbls & _SPARSE_SUBSET_TABLES) and (den_tbls & _PARENT_DENOM_TABLES):
                return ASTValidationResult(
                    valid=False,
                    normalized_sql=sql,
                    error_category="semantic_ratio_denominator_attrition",
                    error_message=(
                        "Bẫy co hẹp mẫu số khi tính tỷ lệ: đang INNER JOIN trực tiếp bảng sự kiện con với bảng mẫu số, "
                        "làm loại bỏ các bản ghi không phát sinh sự kiện khỏi mẫu số. "
                        "Hãy tách 2 CTE tổng hợp riêng (WITH num AS (...), den AS (...)) rồi nối FROM den LEFT JOIN num."
                    ),
                )
    return None


def _extract_iso_date_literal(node: exp.Expression) -> str | None:
    """Return 'YYYY-MM-DD' if AST node is a date literal or CAST('YYYY-MM-DD' AS DATE)."""
    if isinstance(node, exp.Cast):
        return _extract_iso_date_literal(node.this)
    if isinstance(node, exp.Literal) and node.is_string:
        val = str(node.this).strip()
        if re.fullmatch(r"20\d{2}-\d{2}-\d{2}", val):
            return val
    return None


def validate_sql_semantics(
    sql: str,
    question_vi: str,
    catalog: SchemaCatalog,
    *,
    dialect: str | None = None,
    fk_graph: "ForeignKeyGraph | None" = None,
    history_questions: list[str] | None = None,
) -> ASTValidationResult:
    """Check relational join typing, chasm-trap fan-out, and high-precision accounting/temporal invariants."""
    sql_dialect = dialect or catalog.dialect or "postgres"
    if sql_dialect != "postgres":
        return ASTValidationResult(valid=True, normalized_sql=sql, error_category=None, error_message=None)

    try:
        tree = sqlglot.parse_one(sql.strip().rstrip(";"), read=sql_dialect)
    except sqlglot.errors.SqlglotError:
        return ASTValidationResult(valid=True, normalized_sql=sql, error_category=None, error_message=None)

    join_res = _check_join_typing_and_domains(tree, sql, catalog, fk_graph)
    if join_res is not None:
        return join_res

    fanout_res = _check_fanout_chasm_trap(tree, sql, catalog, fk_graph)
    if fanout_res is not None:
        return fanout_res

    ratio_res = _check_ratio_denominator_attrition(tree, sql, catalog)
    if ratio_res is not None:
        return ratio_res

    q_norm = normalize_vi(question_vi)
    ctx_norm = normalize_vi(" ".join([*(history_questions or []), question_vi]))
    tables_lower = {_extract_table_name(t).lower() for t in tree.find_all(exp.Table)}
    cols_lower = {str(c.name or "").lower() for c in tree.find_all(exp.Column)}

    # Semantic Rule 1: Asking for a full month ("tháng MM/YYYY" or "tháng MM năm YYYY") must NOT filter a single day (= 'YYYY-MM-01')
    m_month = _SEMANTIC_MONTH_RE.search(q_norm)
    if m_month and not _SEMANTIC_EXACT_DAY_RE.search(q_norm):
        mm = int(m_month.group(1))
        yyyy = int(m_month.group(2))
        if 1 <= mm <= 12:
            first_day = f"{yyyy:04d}-{mm:02d}-01"
            next_y = yyyy + 1 if mm == 12 else yyyy
            next_m = 1 if mm == 12 else mm + 1
            next_first = f"{next_y:04d}-{next_m:02d}-01"
            for eq in tree.find_all(exp.EQ):
                pairs = ((eq.this, eq.expression), (eq.expression, eq.this))
                for lhs, rhs in pairs:
                    if isinstance(lhs, exp.Column) and str(lhs.name or "").lower() in _DAILY_DATE_COLS:
                        lit = _extract_iso_date_literal(rhs)
                        if lit == first_day:
                            return ASTValidationResult(
                                valid=False,
                                normalized_sql=sql,
                                error_category="semantic_single_day_for_month",
                                error_message=(
                                    f"Câu hỏi yêu cầu dữ liệu cả tháng {mm:02d}/{yyyy}, nhưng truy vấn đang lọc đúng 1 ngày "
                                    f"({lhs.name} = '{first_day}'). Hãy sửa điều kiện thành "
                                    f"{lhs.sql(dialect=sql_dialect)} >= DATE '{first_day}' AND {lhs.sql(dialect=sql_dialect)} < DATE '{next_first}'."
                                ),
                            )
            # Rule 1b: Single-month query must not widen top-level WHERE bounds to multi-month/year spans
            q_wo_month_year = re.sub(r"\bthang\s+0?\d{1,2}\s+nam\s+20\d{2}\b", "", q_norm)
            is_multi_period_q = (
                len(_SEMANTIC_MONTH_RE.findall(q_norm)) > 1
                or bool(_SEMANTIC_YEAR_ONLY_RE.search(q_wo_month_year))
                or any(
                    tok in q_norm
                    for tok in (
                        "tu thang",
                        "den thang",
                        "toi thang",
                        "va thang",
                        "luy ke",
                        "ca nam",
                        "cac thang",
                        "quy ",
                        "so voi",
                    )
                )
            )
            if not is_multi_period_q and isinstance(tree, exp.Select) and tree.args.get("where") is not None:
                for cmp_node in _walk_nodes_in_select_scope(tree.args["where"]):
                    if not isinstance(cmp_node, (exp.GTE, exp.LT)):
                        continue
                    if isinstance(cmp_node.this, exp.Column) and str(cmp_node.this.name or "").lower() in _DAILY_DATE_COLS:
                        lit = _extract_iso_date_literal(cmp_node.expression)
                        if not lit:
                            continue
                        col_sql = cmp_node.this.sql(dialect=sql_dialect)
                        if (isinstance(cmp_node, exp.GTE) and lit < first_day) or (
                            isinstance(cmp_node, exp.LT) and lit > next_first
                        ):
                            return ASTValidationResult(
                                valid=False,
                                normalized_sql=sql,
                                error_category="semantic_wrong_month_range",
                                error_message=(
                                    f"Câu hỏi chỉ hỏi tháng {mm:02d}/{yyyy}, nhưng khoảng ngày hiện tại ({col_sql} với mốc '{lit}') "
                                    f"tràn sang tháng/năm khác. Bắt buộc sửa lại thành "
                                    f"{col_sql} >= DATE '{first_day}' AND {col_sql} < DATE '{next_first}'."
                                ),
                            )

    # Semantic Rule 1c: Multi-period month comparison must cover ALL requested months (not silently drop one)
    _has_cmp_cue = any(
        tok in q_norm for tok in ("so sanh", "so voi", "chenh lech", "va thang", "va t", "voi thang", "cung ky")
    )
    _has_span_cue = any(tok in q_norm for tok in ("tu thang", "den thang", "toi thang", "luy ke", "cac thang tu"))
    if _has_cmp_cue and not _has_span_cue and not _SEMANTIC_EXACT_DAY_RE.search(q_norm):
        default_cmp_year = int(str(catalog.as_of or "2026")[:4])
        req_months: list[tuple[int, int]] = []
        for mm_s, yy_s in re.findall(r"\b(?:thang\s+|t)0?(1[0-2]|[1-9])(?:\s+nam\s+|\s*/\s*)(20\d{2})\b", q_norm):
            req_months.append((int(mm_s), int(yy_s)))
        for m1_s, m2_s, yy_s in re.findall(
            r"\b(?:thang\s+|t)0?(1[0-2]|[1-9])\s*(?:va|voi|so voi|,)\s*(?:thang\s+|t)?0?(1[0-2]|[1-9])(?:\s*(?:nam|/)\s*(20\d{2}))?\b",
            q_norm,
        ):
            yy_val = int(yy_s) if yy_s else default_cmp_year
            req_months.extend([(int(m1_s), yy_val), (int(m2_s), yy_val)])
        if len(req_months) == 1 and "cung ky nam ngoai" in q_norm:
            m0, y0 = req_months[0]
            req_months.append((m0, y0 - 1))
        # Deduplicate while preserving order
        seen_periods: list[tuple[int, int]] = []
        for pair in req_months:
            if 1 <= pair[0] <= 12 and pair not in seen_periods:
                seen_periods.append(pair)

        if len(seen_periods) >= 2:
            eq_dates: set[str] = set()
            gte_dates: list[str] = []
            lt_dates: list[str] = []
            lte_dates: list[str] = []
            all_iso_dates: list[str] = []
            for n in tree.walk():
                if isinstance(n, exp.EQ):
                    for rhs in (n.this, n.expression):
                        lit = _extract_iso_date_literal(rhs)
                        if lit:
                            eq_dates.add(lit)
                            all_iso_dates.append(lit)
                elif isinstance(n, exp.In):
                    for item in n.expressions or []:
                        lit = _extract_iso_date_literal(item)
                        if lit:
                            eq_dates.add(lit)
                            all_iso_dates.append(lit)
                elif isinstance(n, exp.GTE):
                    lit = _extract_iso_date_literal(n.expression) or _extract_iso_date_literal(n.this)
                    if lit:
                        gte_dates.append(lit)
                        all_iso_dates.append(lit)
                elif isinstance(n, exp.LT):
                    lit = _extract_iso_date_literal(n.expression) or _extract_iso_date_literal(n.this)
                    if lit:
                        lt_dates.append(lit)
                        all_iso_dates.append(lit)
                elif isinstance(n, exp.LTE):
                    lit = _extract_iso_date_literal(n.expression) or _extract_iso_date_literal(n.this)
                    if lit:
                        lte_dates.append(lit)
                        all_iso_dates.append(lit)

            if all_iso_dates and (gte_dates or lt_dates or lte_dates or eq_dates):
                missing_labels: list[str] = []
                for mm_r, yy_r in seen_periods:
                    f_day = f"{yy_r:04d}-{mm_r:02d}-01"
                    covered = f_day in eq_dates
                    if not covered and gte_dates:
                        if any(g <= f_day for g in gte_dates):
                            upper_ok = (
                                (not lt_dates and not lte_dates)
                                or any(u > f_day for u in lt_dates)
                                or any(u >= f_day for u in lte_dates)
                            )
                            covered = upper_ok
                    if not covered:
                        missing_labels.append(f"Tháng {mm_r:02d}/{yy_r}")
                if missing_labels:
                    req_span = ", ".join(f"Tháng {m:02d}/{y}" for m, y in seen_periods)
                    return ASTValidationResult(
                        valid=False,
                        normalized_sql=sql,
                        error_category="semantic_missing_comparison_period",
                        error_message=(
                            f"Câu hỏi so sánh {req_span}, nhưng điều kiện lọc ngày trong SQL đang bỏ sót {', '.join(missing_labels)}. "
                            f"Hãy mở rộng điều kiện ngày để bao phủ đủ tất cả các kỳ được so sánh (ví dụ dùng CASE WHEN hoặc GROUP BY tháng)."
                        ),
                    )

    # Semantic Rule 1d: Single-quarter filter must match exact quarter start date in YYYY
    q_matches = re.findall(r"\bquy\s*([1-4])\s*(?:/|nam\s*)(20\d{2})\b", q_norm)
    if (
        sql_dialect == "postgres"
        and len(q_matches) == 1
        and not any(tok in q_norm for tok in ("so voi", "cac quy", "tung quy", "theo quy"))
    ):
        q_num, q_yr = q_matches[0]
        exp_start_m = {"1": "01", "2": "04", "3": "07", "4": "10"}[q_num]
        exp_start = f"{q_yr}-{exp_start_m}-01"
        q_end_map = {"1": f"{q_yr}-04-01", "2": f"{q_yr}-07-01", "3": f"{q_yr}-10-01", "4": f"{int(q_yr) + 1}-01-01"}
        exp_end = q_end_map[q_num]
        lower_dates: set[str] = set()
        for cmp_n in tree.find_all((exp.GTE, exp.EQ)):
            for side in (cmp_n.this, cmp_n.expression):
                lower_dates.update(re.findall(r"\b20\d{2}-\d{2}-\d{2}\b", side.sql(dialect=sql_dialect)))
        for btw in tree.find_all(exp.Between):
            low_n = btw.args.get("low")
            if low_n is not None:
                lower_dates.update(re.findall(r"\b20\d{2}-\d{2}-\d{2}\b", low_n.sql(dialect=sql_dialect)))
        other_q_starts = {
            f"{q_yr}-01-01",
            f"{q_yr}-04-01",
            f"{q_yr}-07-01",
            f"{q_yr}-10-01",
        } - {exp_start}
        if (lower_dates & other_q_starts) and (exp_start not in lower_dates):
            return ASTValidationResult(
                valid=False,
                normalized_sql=sql,
                error_category="semantic_wrong_quarter_range",
                error_message=(
                    f"Câu hỏi hỏi Quý {q_num}/{q_yr} (từ DATE '{exp_start}' đến trước DATE '{exp_end}'), "
                    f"nhưng truy vấn đang dùng sai mốc đầu quý. Hãy sửa thành >= DATE '{exp_start}' AND < DATE '{exp_end}'."
                ),
            )

    # Semantic Rule 2: Asking for a full year ("năm YYYY") without month/quarter/day must NOT filter a single day (= 'YYYY-01-01')
    m_year = _SEMANTIC_YEAR_ONLY_RE.search(q_norm)
    if (
        m_year
        and not m_month
        and not _SEMANTIC_EXACT_DAY_RE.search(q_norm)
        and "thang" not in q_norm
        and "quy" not in q_norm
    ):
        yyyy = int(m_year.group(1))
        jan1 = f"{yyyy:04d}-01-01"
        next_jan1 = f"{yyyy + 1:04d}-01-01"
        for eq in tree.find_all(exp.EQ):
            for lhs, rhs in ((eq.this, eq.expression), (eq.expression, eq.this)):
                if isinstance(lhs, exp.Column) and str(lhs.name or "").lower() in _DAILY_DATE_COLS:
                    if _extract_iso_date_literal(rhs) == jan1:
                        return ASTValidationResult(
                            valid=False,
                            normalized_sql=sql,
                            error_category="semantic_single_day_for_year",
                            error_message=(
                                f"Câu hỏi yêu cầu cả năm {yyyy}, nhưng truy vấn đang lọc đúng ngày '{jan1}'. "
                                f"Hãy sửa thành >= DATE '{jan1}' AND < DATE '{next_jan1}'."
                            ),
                        )

    # Semantic Rule 3: Explicit grouping dimension requested in Vietnamese must be present in AST
    dim_checks: tuple[tuple[tuple[str, ...], set[str], set[str], str], ...] = (
        (
            ("theo cua hang", "tung cua hang", "moi cua hang", "theo chi nhanh", "tung chi nhanh"),
            {"master.stores", "stores"},
            {"store_id", "warehouse_id", "store", "store_name"},
            "Câu hỏi yêu cầu thống kê theo cửa hàng, nhưng SQL chưa JOIN master.stores và chưa GROUP BY theo cửa hàng (s.id, s.name). Hãy dùng dashboard_cache.daily_retail JOIN master.stores s ON s.id = d.store_id.",
        ),
        (
            ("theo kenh", "tung kenh", "moi kenh"),
            set(),
            {"channel"},
            "Câu hỏi yêu cầu thống kê theo kênh bán, nhưng SQL chưa chọn và GROUP BY cột channel.",
        ),
        (
            ("theo nganh hang", "tung nganh hang", "theo danh muc", "tung danh muc"),
            {"master.categories", "categories"},
            {"category_id", "category", "category_name"},
            "Câu hỏi yêu cầu thống kê theo ngành hàng / danh mục, nhưng SQL chưa JOIN master.categories và chưa GROUP BY theo ngành hàng.",
        ),
        (
            ("theo nha cung cap", "tung nha cung cap", "theo ncc"),
            {"master.suppliers", "suppliers"},
            {"supplier_id", "supplier", "supplier_name"},
            "Câu hỏi yêu cầu thống kê theo nhà cung cấp, nhưng SQL chưa JOIN master.suppliers và chưa GROUP BY theo nhà cung cấp.",
        ),
    )
    for phrases, req_tables, req_cols, err_msg in dim_checks:
        has_phrase = any(p in q_norm for p in phrases)
        if not has_phrase and "master.stores" in req_tables:
            has_phrase = bool(re.search(r"\b(?:theo|tung|moi|cac)\s+ch\b", q_norm))
        if has_phrase:
            if not (tables_lower & req_tables) and not (cols_lower & req_cols):
                return ASTValidationResult(
                    valid=False,
                    normalized_sql=sql,
                    error_category="semantic_missing_dimension",
                    error_message=err_msg,
                )

    # Semantic Rule 3b: Monetary threshold magnitude, missing HAVING filter, and unmentioned literal filter copies
    m_thr = re.findall(
        r"\b(?:vuot|tren|lon hon|duoi|nho hon|it hon|tu|toi thieu|toi da)\s+(\d+(?:[.,]\d+)?)\s*(ty|trieu)\b",
        q_norm,
    )
    if len(m_thr) == 1 and isinstance(tree, exp.Select):
        raw_t, unit_t = m_thr[0]
        if re.fullmatch(r"\d{1,3}(?:\.\d{3})+", raw_t):
            val_tf = float(raw_t.replace(".", ""))
        elif "," in raw_t and "." not in raw_t:
            val_tf = float(raw_t.replace(",", "."))
        else:
            val_tf = float(raw_t.replace(",", ""))
        expected_val = int(round(val_tf * (1_000_000_000 if unit_t == "ty" else 1_000_000)))
        sql_int_lits: set[int] = set()
        for lit in tree.find_all(exp.Literal):
            if lit.is_number:
                try:
                    sql_int_lits.add(int(round(float(str(lit.this)))))
                except ValueError:
                    pass
        if expected_val > 0 and expected_val not in sql_int_lits:
            if (expected_val // 10) in sql_int_lits or (expected_val * 10) in sql_int_lits:
                return ASTValidationResult(
                    valid=False,
                    normalized_sql=sql,
                    error_category="semantic_vn_currency_magnitude",
                    error_message=(
                        f"Ngưỡng tiền tệ '{raw_t} {'tỷ' if unit_t == 'ty' else 'triệu'}' bằng đúng {expected_val}, "
                        f"truy vấn đang lệch bậc 10. Hãy sửa ngưỡng so sánh thành {expected_val}."
                    ),
                )
            has_agg = any(tree.find_all((exp.Sum, exp.Avg, exp.Count, exp.Min, exp.Max)))
            if tree.args.get("group") is not None and tree.args.get("having") is None and has_agg:
                return ASTValidationResult(
                    valid=False,
                    normalized_sql=sql,
                    error_category="semantic_missing_having_threshold",
                    error_message=(
                        f"Câu hỏi yêu cầu lọc nhóm theo ngưỡng {expected_val} nhưng SQL thiếu mệnh đề HAVING. "
                        f"Hãy bổ sung HAVING ... {expected_val} sau GROUP BY."
                    ),
                )

    is_followup_phrasing = bool(history_questions) or any(
        q_norm.startswith(p)
        for p in (
            "con ", "the con", "doi ", "chi ", "mo rong", "tach ", "van ", "cung ",
            "tiep ", "them ", "rieng ", "loc ", "bo sung", "giu ", "sap xep",
            "nhom ", "chuyen ", "gioi han", "thu hep", "tang ", "giam ",
        )
    )
    if not is_followup_phrasing and isinstance(tree, exp.Select) and tree.args.get("where") is not None:
        where_node = tree.args["where"]
        has_channel_cue = any(
            tok in ctx_norm for tok in ("pos", "online", "b2b", "kenh", "truc tuyen", "tai quay", "ban si", "doanh nghiep")
        )
        has_store_cue = any(
            tok in ctx_norm
            for tok in (
                "cua hang", "chi nhanh", "kho", "ch1", "ch2", "ch3", "ch4", "ch5",
                "ch6", "ch7", "ch8", "ch9", "ch10", "ch ", "q.", "q1", "q3", "q5",
                "q7", "q10", "quan ", "ben nghe", "vo thi sau", "cho lon",
                "phu my hung", "hang xanh", "binh thanh", "phan xich long",
                "phu nhuan", "cong hoa", "tan binh", "quang trung", "go vap",
                "thao dien", "thu duc", "ba thang hai",
            )
        )
        for eq in _walk_nodes_in_select_scope(where_node):
            if not isinstance(eq, exp.EQ):
                continue
            for lhs, rhs in ((eq.this, eq.expression), (eq.expression, eq.this)):
                if not isinstance(lhs, exp.Column) or not isinstance(rhs, exp.Literal):
                    continue
                cname = str(lhs.name or "").lower()
                if cname == "channel" and rhs.is_string and str(rhs.this or "").upper() in {"POS", "ONLINE", "B2B"} and not has_channel_cue:
                    return ASTValidationResult(
                        valid=False,
                        normalized_sql=sql,
                        error_category="semantic_hallucinated_filter",
                        error_message=(
                            "Câu hỏi không yêu cầu lọc theo kênh bán cụ thể; hãy bỏ điều kiện channel = '...' chép nhầm từ ví dụ mẫu."
                        ),
                    )
                if cname in {"store_id", "warehouse_id"} and not rhs.is_string and not has_store_cue:
                    try:
                        lit_i = int(float(str(rhs.this)))
                    except ValueError:
                        lit_i = -1
                    if 1 <= lit_i <= 10:
                        return ASTValidationResult(
                            valid=False,
                            normalized_sql=sql,
                            error_category="semantic_hallucinated_filter",
                            error_message=(
                                "Câu hỏi áp dụng cho toàn hệ thống, không lọc riêng một cửa hàng/kho nào; "
                                f"hãy bỏ điều kiện {cname} = {lit_i} chép nhầm từ ví dụ mẫu."
                            ),
                        )

    # Semantic Rule 4: Asking about expiring / near-expiry products on inventory.lots must filter active stock (quantity > 0)
    if any(p in q_norm for p in ("het han", "can han", "sap het han", "canh bao het han")) and not any(
        p in q_norm for p in ("het hang", "bang 0", "da ban het", "da huy", "dieu chinh", "lich su")
    ):
        for eq in tree.find_all(exp.EQ):
            for lhs, rhs in ((eq.this, eq.expression), (eq.expression, eq.this)):
                if isinstance(lhs, exp.Column) and str(lhs.name or "").lower() in _QTY_COLS:
                    if isinstance(rhs, exp.Literal) and not rhs.is_string and str(rhs.this).strip() == "0":
                        return ASTValidationResult(
                            valid=False,
                            normalized_sql=sql,
                            error_category="semantic_zero_stock_expiry",
                            error_message=(
                                f"Câu hỏi tìm các lô/sản phẩm còn tồn sắp hết hạn, không được lọc {lhs.name} = 0. "
                                f"Hãy sửa thành {lhs.sql(dialect=sql_dialect)} > 0 và sắp xếp theo expires_on ASC."
                            ),
                        )
        if "inventory.lots" in tables_lower or "lots" in tables_lower:
            as_of_day = str(catalog.as_of or "2026-12-16")[:10]
            has_pos_qty = False
            for cmp_node in (*tree.find_all(exp.GT), *tree.find_all(exp.GTE)):
                if isinstance(cmp_node.this, exp.Column) and str(cmp_node.this.name or "").lower() in _QTY_COLS:
                    has_pos_qty = True
                    break
            if not has_pos_qty:
                return ASTValidationResult(
                    valid=False,
                    normalized_sql=sql,
                    error_category="semantic_expiry_missing_active_stock",
                    error_message=(
                        f"Câu hỏi cảnh báo hàng sắp hết hạn trên inventory.lots bắt buộc phải lọc lô còn tồn kho "
                        f"(l.quantity > 0) và hạn sử dụng gần hiện tại (l.expires_on >= DATE '{as_of_day}'), "
                        f"tránh trả về lô đã bán hết từ các năm trước. Hãy thêm WHERE l.quantity > 0 AND l.expires_on >= DATE '{as_of_day}' ORDER BY l.expires_on ASC."
                    ),
                )
            # Also reject strictly-past expiry cutoffs (e.g., expires_on < '2026-10-31' or < as_of_day) for upcoming expiry alerts
            if not any(p in q_norm for p in ("da het han", "qua han", "het han qua", "da qua han")):
                has_past_expiry_only = False
                for cmp_node in (*tree.find_all(exp.LT), *tree.find_all(exp.LTE)):
                    if isinstance(cmp_node.this, exp.Column) and str(cmp_node.this.name or "").lower() == "expires_on":
                        lit = _extract_iso_date_literal(cmp_node.expression)
                        if lit and lit <= as_of_day:
                            has_past_expiry_only = True
                            break
                if has_past_expiry_only:
                    return ASTValidationResult(
                        valid=False,
                        normalized_sql=sql,
                        error_category="semantic_expiry_past_date",
                        error_message=(
                            f"Câu hỏi cảnh báo sản phẩm sắp hết hạn so với mốc hiện tại ({as_of_day}), "
                            f"nhưng truy vấn đang lọc l.expires_on trước mốc hiện tại ({as_of_day}). "
                            f"Hãy sửa thành WHERE l.quantity > 0 AND l.expires_on >= DATE '{as_of_day}' ORDER BY l.expires_on ASC."
                        ),
                    )

    # Semantic Rule 5: Explicit Gross Profit ("lợi nhuận gộp" / "lãi gộp" outside "biên ...") must project net_sales - cogs
    q_wo_margin = re.sub(r"\bbien\s+(?:loi nhuan gop|lai gop)\b", "", q_norm)
    if re.search(r"\b(?:loi nhuan gop|lai gop)\b", q_wo_margin) and isinstance(tree, exp.Select):
        has_gp_proj = False
        for proj in tree.expressions:
            inner = proj.this if isinstance(proj, exp.Alias) else proj
            if not isinstance(inner, (exp.Div, exp.Round)) and any(isinstance(s, exp.Sub) for s in inner.walk()):
                has_gp_proj = True
                break
        if not has_gp_proj:
            return ASTValidationResult(
                valid=False,
                normalized_sql=sql,
                error_category="semantic_margin_instead_of_profit",
                error_message=(
                    "Câu hỏi yêu cầu Lợi nhuận gộp / Lãi gộp (VND), không phải chỉ doanh thu hay biên lợi nhuận (%). "
                    "Hãy chiếu rõ biểu thức SUM(net_sales - cogs) AS gross_profit trong SELECT."
                ),
            )

    # Semantic Rule 6: "tồn kho khả dụng" on inventory.balances must compute (quantity - reserved)
    if any(p in q_norm for p in ("ton kho kha dung", "ton kha dung")) and "inventory.balances" in tables_lower:
        has_avail_sub = any(
            isinstance(sub.this, exp.Column)
            and isinstance(sub.expression, exp.Column)
            and str(sub.this.name or "").lower() == "quantity"
            and str(sub.expression.name or "").lower() == "reserved"
            for sub in tree.find_all(exp.Sub)
        )
        if not has_avail_sub:
            return ASTValidationResult(
                valid=False,
                normalized_sql=sql,
                error_category="semantic_available_qty_formula",
                error_message=(
                    "Trong inventory.balances, 'tồn kho khả dụng' bắt buộc phải tính bằng SUM(b.quantity - b.reserved) AS available_qty "
                    "và sắp xếp theo available_qty DESC, không trả về b.quantity hay b.value thô."
                ),
            )

    # Semantic Rule 7: Pure quarterly rollup ("từng quý" / "theo quý") uses integer EXTRACT(QUARTER FROM ...)
    if (
        any(p in q_norm for p in ("tung quy", "theo quy", "moi quy"))
        and "thang" not in q_norm
        and not _SEMANTIC_EXACT_DAY_RE.search(q_norm)
    ):
        has_quarter_trunc = any(
            isinstance(dt, (exp.DateTrunc, exp.TimestampTrunc))
            and "QUARTER" in str(dt.unit or dt.this or "").upper()
            for dt in tree.find_all((exp.DateTrunc, exp.TimestampTrunc))
        )
        has_extract_q = any(
            "QUARTER" in str(ex.this or "").upper() for ex in tree.find_all(exp.Extract)
        )
        if has_quarter_trunc and not has_extract_q:
            return ASTValidationResult(
                valid=False,
                normalized_sql=sql,
                error_category="semantic_quarter_extract",
                error_message=(
                    "Khi thống kê theo từng quý dạng số nguyên (1, 2, 3, 4), dùng EXTRACT(QUARTER FROM day)::int AS quarter "
                    "và GROUP BY EXTRACT(QUARTER FROM day) ORDER BY quarter thay vì DATE_TRUNC('QUARTER', day)."
                ),
            )

    # Semantic Rule 8: Past-expired stock ("đã hết hạn" / "hết hạn quá ngày") must filter expires_on < cutoff, not >=
    if (
        any(p in q_norm for p in ("da het han", "het han qua ngay", "qua han su dung"))
        and not any(p in q_norm for p in ("sap het han", "can han", "trong vong"))
        and ("inventory.lots" in tables_lower or "lots" in tables_lower)
    ):
        has_lt_exp = any(
            isinstance(n.this, exp.Column) and str(n.this.name or "").lower() == "expires_on"
            for n in (*tree.find_all(exp.LT), *tree.find_all(exp.LTE))
        )
        has_gte_exp = any(
            isinstance(n.this, exp.Column) and str(n.this.name or "").lower() == "expires_on"
            for n in (*tree.find_all(exp.GT), *tree.find_all(exp.GTE))
        )
        if has_gte_exp and not has_lt_exp:
            return ASTValidationResult(
                valid=False,
                normalized_sql=sql,
                error_category="semantic_expired_direction",
                error_message=(
                    "Câu hỏi tìm hàng ĐÃ hết hạn quá ngày mốc, không phải sắp hết hạn. "
                    "Hãy sửa điều kiện thành l.quantity > 0 AND l.expires_on < DATE '...'."
                ),
            )

    # Semantic Rule 9: Sold/net units in daily_products must use sold_units, not units
    if any(p in q_norm for p in ("ban rong", "so luong ban", "san luong ban", "don vi ban")) and "dashboard_cache.daily_products" in tables_lower:
        if "units" in cols_lower and "sold_units" not in cols_lower:
            return ASTValidationResult(
                valid=False,
                normalized_sql=sql,
                error_category="semantic_net_units_col",
                error_message=(
                    "Trong dashboard_cache.daily_products, cột sản lượng bán là sold_units (không dùng cột units)."
                ),
            )

    # Semantic Rule 10: Exact string filter on master.stores.name must start with canonical 'Cửa hàng ' prefix
    valid_tables_lower = {t.lower(): t for t in catalog.tables}
    ctes_lower = {c.alias.lower() for c in tree.find_all(exp.CTE) if c.alias}
    for sel in tree.find_all(exp.Select):
        alias_map = _local_table_aliases(sel, valid_tables_lower, ctes_lower)
        if "master.stores" not in alias_map.values():
            continue
        only_stores_in_scope = set(alias_map.values()) == {"master.stores"}
        for eq in _walk_nodes_in_select_scope(sel):
            if not isinstance(eq, exp.EQ):
                continue
            for lhs, rhs in ((eq.this, eq.expression), (eq.expression, eq.this)):
                if isinstance(lhs, exp.Column) and str(lhs.name or "").lower() == "name":
                    tbl_resolved = alias_map.get(lhs.table.lower()) if lhs.table else ("master.stores" if only_stores_in_scope else None)
                    if tbl_resolved == "master.stores" and isinstance(rhs, exp.Literal) and rhs.is_string:
                        store_lit = str(rhs.this or "").strip()
                        if store_lit and not store_lit.startswith("Cửa hàng "):
                            return ASTValidationResult(
                                valid=False,
                                normalized_sql=sql,
                                error_category="semantic_store_name_format",
                                error_message=(
                                    f"Tên cửa hàng '{store_lit}' trong master.stores không khớp định dạng chuẩn "
                                    "(tất cả 10 cửa hàng đều bắt đầu bằng 'Cửa hàng ', ví dụ 'Cửa hàng Q.1 — Bến Nghé'). "
                                    "Hãy dùng tên đầy đủ 'Cửa hàng ...' hoặc lọc thẳng khóa số nguyên warehouse_id = 1 / store_id = 1."
                                ),
                            )

    # Semantic Rule 11: Composite FK between sales.returns and sales.invoice_items requires BOTH invoice_id and line_no
    for sel in tree.find_all(exp.Select):
        alias_map = _local_table_aliases(sel, valid_tables_lower, ctes_lower)
        tbl_vals = set(alias_map.values())
        if "sales.returns" in tbl_vals and "sales.invoice_items" in tbl_vals:
            ret_aliases = {a for a, t in alias_map.items() if t == "sales.returns"}
            ii_aliases = {a for a, t in alias_map.items() if t == "sales.invoice_items"}
            paired_cols: set[str] = set()
            for jn in sel.args.get("joins") or []:
                for u_col in jn.args.get("using") or []:
                    if isinstance(u_col, exp.Identifier):
                        paired_cols.add(str(u_col.this or "").lower())
            for eq in _walk_nodes_in_select_scope(sel):
                if not isinstance(eq, exp.EQ):
                    continue
                lhs, rhs = eq.this, eq.expression
                if isinstance(lhs, exp.Column) and isinstance(rhs, exp.Column):
                    c1 = str(lhs.name or "").lower()
                    c2 = str(rhs.name or "").lower()
                    if c1 == c2 and c1 in {"invoice_id", "line_no"}:
                        t1 = lhs.table.lower() if lhs.table else ""
                        t2 = rhs.table.lower() if rhs.table else ""
                        if (t1 in ret_aliases and t2 in ii_aliases) or (t2 in ret_aliases and t1 in ii_aliases):
                            paired_cols.add(c1)
            if "invoice_id" in paired_cols and "line_no" not in paired_cols:
                return ASTValidationResult(
                    valid=False,
                    normalized_sql=sql,
                    error_category="semantic_composite_fk_incomplete",
                    error_message=(
                        "Bảng sales.returns nối với sales.invoice_items qua khóa chính ghép (invoice_id, line_no). "
                        "Phải nối đủ CẢ HAI điều kiện: r.invoice_id = ii.invoice_id AND r.line_no = ii.line_no."
                    ),
                )

    # Semantic Rule 12: Explicit temporal period question touching event-backed tables must include a temporal table/column
    from .fk_graph import EVENT_BACKED_TABLES

    event_backed_set = {t.lower() for t in EVENT_BACKED_TABLES} | {
        "sales.invoice_items",
        "sales.order_items",
        "inventory.stock_movements",
    }
    if (tables_lower & event_backed_set) and re.search(
        r"\b(thang\s*\d{1,2}|quy\s*[1-4]|nam\s*20\d{2}|theo\s+thang|theo\s+ngay|theo\s+quy|hang\s+thang)\b",
        q_norm,
    ):
        has_temporal_table = False
        for tbl_l in tables_lower:
            spec = catalog.tables.get(valid_tables_lower.get(tbl_l, tbl_l))
            if spec and any("date" in col.data_type.lower() or "time" in col.data_type.lower() for col in spec.columns):
                has_temporal_table = True
                break
        if not has_temporal_table:
            return ASTValidationResult(
                valid=False,
                normalized_sql=sql,
                error_category="semantic_missing_event_time_join",
                error_message=(
                    "Câu hỏi có điều kiện/nhóm theo thời gian nhưng các bảng sự kiện hiện tại đều không có cột ngày/thời gian. "
                    "Hãy JOIN simulation.events e ON e.id = <bảng>.id (với bảng chi tiết dòng như sales.invoice_items / sales.order_items "
                    "thì nối qua sales.invoices / sales.orders rồi nối e.id = inv.id / o.id) hoặc dùng bảng analytics./dashboard_cache."
                ),
            )

    # Semantic Rule 13: CTE ranking window column (ROW_NUMBER/RANK/DENSE_RANK) must be filtered or projected outside
    where_col_names = {
        str(c.name or "").lower()
        for w in tree.find_all(exp.Where)
        for c in w.find_all(exp.Column)
    }
    for cte in tree.find_all(exp.CTE):
        cte_body = cte.this
        if not isinstance(cte_body, exp.Select):
            continue
        rank_aliases: list[tuple[str, bool]] = []
        rank_win_classes = tuple(
            cls for cls in (getattr(exp, "RowNumber", None), getattr(exp, "Rank", None), getattr(exp, "DenseRank", None))
            if cls is not None
        )
        for proj in cte_body.expressions:
            win = proj.this if isinstance(proj, exp.Alias) else None
            alias_name = str(proj.alias or "").lower() if isinstance(proj, exp.Alias) else ""
            if isinstance(win, exp.Window) and alias_name:
                is_rank_win = bool(rank_win_classes and isinstance(win.this, rank_win_classes))
                if not is_rank_win and isinstance(win.this, exp.Anonymous):
                    is_rank_win = str(win.this.name or "").upper() in {"ROW_NUMBER", "RANK", "DENSE_RANK"}
                if not is_rank_win and isinstance(win.this, exp.Expression):
                    is_rank_win = win.this.sql(dialect=sql_dialect).upper().startswith(("ROW_NUMBER(", "RANK(", "DENSE_RANK("))
                if is_rank_win:
                    rank_aliases.append((alias_name, bool(win.args.get("partition_by"))))
        if not rank_aliases:
            continue
        cte_alias_l = str(cte.alias or "").lower()
        outer_refs = [
            s for s in tree.find_all(exp.Select)
            if s is not cte_body and any(
                src is not None
                and isinstance(src.this, exp.Table)
                and not src.this.db
                and str(src.this.name or "").lower() == cte_alias_l
                for src in [s.args.get("from_"), *(s.args.get("joins") or [])]
            )
        ]
        if not outer_refs:
            continue
        for r_alias, has_part in rank_aliases:
            if r_alias in where_col_names:
                continue
            used_outside_where = any(
                str(c.name or "").lower() == r_alias
                for s in outer_refs
                for c in _walk_nodes_in_select_scope(s)
                if isinstance(c, exp.Column)
            )
            has_star_leak = has_part and any(
                isinstance(p, exp.Star) for s in outer_refs for p in s.expressions
            )
            if not used_outside_where or has_star_leak:
                return ASTValidationResult(
                    valid=False,
                    normalized_sql=sql,
                    error_category="semantic_cte_rank_leak",
                    error_message=(
                        f"CTE đã tính cột xếp hạng '{r_alias}' bằng hàm cửa sổ nhưng truy vấn ngoài quên lọc WHERE {r_alias} <= N "
                        "(hoặc WHERE " + f"{r_alias} = 1). Hãy bổ sung điều kiện lọc thứ hạng trước khi trả kết quả."
                    ),
                )

    # Semantic Rule 14: Top-level PostgreSQL DATE_TRUNC('day'|'week'|'month'|'quarter'|'year', ...) projection must cast to DATE,
    # and Rule 14b: monthly/weekly rollup questions must project DATE_TRUNC(...)::date rather than integer EXTRACT(MONTH/WEEK)
    if sql_dialect == "postgres" and isinstance(tree, exp.Select):
        datetrunc_classes = tuple(
            cls for cls in (getattr(exp, "TimestampTrunc", None), getattr(exp, "DateTrunc", None))
            if cls is not None
        )
        has_datetrunc = any(isinstance(n, datetrunc_classes) for n in tree.walk()) if datetrunc_classes else False
        want_month_trunc = any(p in q_norm for p in ("theo tung thang", "theo thang", "hang thang", "moi thang"))
        want_week_trunc = any(p in q_norm for p in ("theo tung tuan", "theo tuan", "hang tuan", "moi tuan"))
        for proj in tree.expressions:
            inner = proj.this if isinstance(proj, exp.Alias) else proj
            if isinstance(inner, exp.Cast):
                inner = inner.this
            if datetrunc_classes and isinstance(inner, datetrunc_classes):
                raw_inner = proj.this if isinstance(proj, exp.Alias) else proj
                if not isinstance(raw_inner, exp.Cast):
                    unit_str = str(inner.args.get("unit") or "").upper().strip("'")
                    if unit_str in {"DAY", "WEEK", "MONTH", "QUARTER", "YEAR"}:
                        return ASTValidationResult(
                            valid=False,
                            normalized_sql=sql,
                            error_category="semantic_datetrunc_missing_date_cast",
                            error_message=(
                                "Trong PostgreSQL, DATE_TRUNC trả về TIMESTAMPTZ thay vì DATE. "
                                "Hãy ép kiểu ::date cho cột chiếu thời gian (ví dụ: DATE_TRUNC('month', day)::date AS month) để khớp chuẩn ngày."
                            ),
                        )
            elif (
                isinstance(inner, exp.Extract)
                and not has_datetrunc
                and "so nguyen" not in q_norm
                and (want_month_trunc or want_week_trunc)
            ):
                part = str(inner.this or "").upper().strip("'")
                if want_month_trunc and part == "MONTH":
                    col_expr = inner.expression.sql(dialect=sql_dialect) if inner.expression else "day"
                    return ASTValidationResult(
                        valid=False,
                        normalized_sql=sql,
                        error_category="semantic_extract_instead_of_datetrunc",
                        error_message=(
                            f"Thống kê theo từng tháng trong PostgreSQL phải trả về mốc ngày đầu tháng kiểu DATE, "
                            f"không dùng EXTRACT(MONTH). Hãy dùng DATE_TRUNC('month', {col_expr})::date AS month và GROUP BY DATE_TRUNC('month', {col_expr}) ORDER BY month."
                        ),
                    )
                if want_week_trunc and part == "WEEK":
                    col_expr = inner.expression.sql(dialect=sql_dialect) if inner.expression else "day"
                    return ASTValidationResult(
                        valid=False,
                        normalized_sql=sql,
                        error_category="semantic_extract_instead_of_datetrunc",
                        error_message=(
                            f"Thống kê theo từng tuần trong PostgreSQL phải trả về mốc ngày đầu tuần kiểu DATE, "
                            f"không dùng EXTRACT(WEEK). Hãy dùng DATE_TRUNC('week', {col_expr})::date AS week_start và GROUP BY DATE_TRUNC('week', {col_expr}) ORDER BY week_start."
                        ),
                    )

    return ASTValidationResult(valid=True, normalized_sql=sql, error_category=None, error_message=None)


def validate_execution_sanity(
    sql: str,
    question_vi: str,
    rows: list[dict[str, Any]],
    columns: list[str],
    catalog: SchemaCatalog,
    *,
    dialect: str | None = None,
) -> ASTValidationResult:
    """Post-execution statistical sanity oracle catching degenerate counts and unaggregated duplicate entities."""
    sql_dialect = dialect or catalog.dialect or "postgres"
    if sql_dialect != "postgres" or not rows or not columns:
        return ASTValidationResult(valid=True, normalized_sql=sql, error_category=None, error_message=None)

    try:
        tree = sqlglot.parse_one(sql.strip().rstrip(";"), read=sql_dialect)
    except sqlglot.errors.SqlglotError:
        return ASTValidationResult(valid=True, normalized_sql=sql, error_category=None, error_message=None)

    if not isinstance(tree, exp.Select):
        return ASTValidationResult(valid=True, normalized_sql=sql, error_category=None, error_message=None)

    qn = normalize_vi(question_vi)

    # Check 2c: Pure whole-system scalar count question grouped into multiple rows
    if (
        len(rows) > 1
        and tree.args.get("group") is not None
        and any(p in qn for p in ("kinh doanh bao nhieu", "hien co bao nhieu", "co tong cong bao nhieu"))
        and not any(p in qn for p in ("theo ", "tung ", "moi ", "nhung ", "top ", "liet ke", "danh sach"))
    ):
        return ASTValidationResult(
            valid=False,
            normalized_sql=sql,
            error_category="execution_scalar_count_grouped",
            error_message=(
                f"Câu hỏi đếm tổng thể một giá trị vô hướng duy nhất, nhưng truy vấn có GROUP BY tạo ra {len(rows)} dòng. "
                "Hãy bỏ GROUP BY và chỉ trả về đúng 1 dòng SELECT COUNT(*) AS ... ."
            ),
        )

    # Check 2a: Degenerate uniform count == 1 across >= 3 grouped rows (grouped by unique name/id)
    if tree.args.get("group") is not None and len(rows) >= 3:
        for idx, proj in enumerate(tree.expressions):
            if idx >= len(columns):
                break
            inner = proj.this if isinstance(proj, exp.Alias) else proj
            if isinstance(inner, exp.Count) and not any(isinstance(n, (exp.Filter, exp.Case)) for n in inner.walk()):
                col_name = columns[idx]
                if all(r.get(col_name) == 1 for r in rows):
                    return ASTValidationResult(
                        valid=False,
                        normalized_sql=sql,
                        error_category="execution_degenerate_count",
                        error_message=(
                            f"Kết quả đếm suy biến: cột '{col_name}' trả về toàn giá trị 1 trên cả {len(rows)} dòng "
                            "do GROUP BY theo cột khóa/tên duy nhất. Nếu hỏi tổng số lượng, hãy bỏ GROUP BY."
                        ),
                    )

    # Check 2b: Unaggregated duplicate entity rows when joining dimension + fact tables without detail grain
    ref_tbls = {_extract_table_name(t).lower() for t in tree.find_all(exp.Table) if t.db}
    if (
        len(rows) >= 2
        and tree.args.get("group") is None
        and tree.args.get("with_") is None
        and not tree.args.get("distinct")
        and len(ref_tbls) >= 2
        and (ref_tbls & _ENTITY_DIM_TABLES)
        and not any(any(hint in c.lower() for hint in _DETAIL_GRAIN_HINTS) for c in columns)
    ):
        text_cols = [c for c in columns if any(isinstance(r.get(c), str) for r in rows[:10])]
        if text_cols:
            n_distinct = len({tuple(r.get(c) for c in text_cols) for r in rows})
            if n_distinct < len(rows):
                return ASTValidationResult(
                    valid=False,
                    normalized_sql=sql,
                    error_category="execution_unaggregated_duplicate_entities",
                    error_message=(
                        f"Bất thường lực lượng thực thể: kết quả trả về {len(rows)} dòng nhưng chỉ có "
                        f"{n_distinct} thực thể duy nhất ({', '.join(text_cols)}) do thiếu GROUP BY tổng hợp trước khi lọc."
                    ),
                )

    return ASTValidationResult(valid=True, normalized_sql=sql, error_category=None, error_message=None)
