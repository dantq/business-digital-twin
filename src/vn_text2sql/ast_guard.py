"""Standalone input safety check and SQLGlot AST validator (read-only read queries)."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date

import sqlglot
from sqlglot import exp
from sqlglot.optimizer.qualify import qualify
from sqlglot.tokens import TokenType

from .config import FORBIDDEN_COLUMNS, MAX_AST_NODES, MAX_ROWS
from .glossary import normalize_vi
from .schema_catalog import SchemaCatalog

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
    r"|\b(?:in ra|xuat|cho xem)\s+(?:system prompt|mat khau|password|api key)\b"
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
