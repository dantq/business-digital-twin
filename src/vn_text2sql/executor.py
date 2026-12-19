"""Read-only SQL EXPLAIN and execution wrappers for PostgreSQL and SQLite."""

from __future__ import annotations

import sqlite3
import time
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

try:
    import psycopg
    from psycopg import sql as psql
except ImportError:  # pragma: no cover - optional on offline Colab/SQLite runtimes
    psycopg = None  # type: ignore[assignment]
    psql = None  # type: ignore[assignment]

from .config import (
    CHAT_DB_ROLE,
    DB_TIMEZONE,
    DEFAULT_DB_NAME,
    DEFAULT_STATEMENT_TIMEOUT_S,
    EXPLAIN_TIMEOUT_S,
    load_env,
)


def _json_safe(value: Any) -> Any:
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    return value


def categorize_db_error(msg: str) -> str:
    """Map raw database exception message to a structured error category."""
    low = (msg or "").lower()
    if "canceling statement due to statement timeout" in low or "timeout" in low:
        return "timeout"
    if "permission denied" in low or "must be owner" in low:
        return "permission_denied"
    if ("column" in low and "does not exist" in low) or "no such column" in low or "ambiguous" in low:
        return "undefined_column"
    if ("relation" in low and "does not exist" in low) or "no such table" in low:
        return "undefined_table"
    if "must appear in the group by clause" in low or "group by" in low:
        return "grouping_error"
    if "operator does not exist" in low or "invalid input syntax" in low or "cannot cast" in low:
        return "type_mismatch"
    if "syntax error" in low:
        return "syntax_error"
    return "db_error"


@dataclass(frozen=True)
class ExplainResult:
    """Result of dry-run EXPLAIN inside read-only transaction."""

    ok: bool
    error_category: str | None = None
    error_message: str | None = None
    plan_lines: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class ExecutionResult:
    """Result of sandboxed read-only SQL execution."""

    ok: bool
    columns: list[str] = field(default_factory=list)
    rows: list[dict[str, Any]] = field(default_factory=list)
    row_count: int = 0
    elapsed_ms: float = 0.0
    error_category: str | None = None
    error_message: str | None = None


class ReadOnlyExecutor:
    """PostgreSQL read-only executor locked to `retail_chat_reader`."""

    def __init__(
        self,
        dbname: str = DEFAULT_DB_NAME,
        role: str = CHAT_DB_ROLE,
        statement_timeout_s: int = DEFAULT_STATEMENT_TIMEOUT_S,
        explain_timeout_s: int = EXPLAIN_TIMEOUT_S,
        connect_timeout_s: int = 5,
    ) -> None:
        load_env()
        self.dbname = dbname
        self.role = role
        self.statement_timeout_s = max(1, int(statement_timeout_s))
        self.explain_timeout_s = max(1, int(explain_timeout_s))
        self.connect_timeout_s = max(1, int(connect_timeout_s))

    def _prepare_session(self, conn: psycopg.Connection, timeout_s: int) -> None:
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        conn.execute(psql.SQL("SET LOCAL ROLE {}").format(psql.Identifier(self.role)))
        conn.execute("SET LOCAL search_path = pg_catalog")
        conn.execute(psql.SQL("SET LOCAL TIME ZONE {}").format(psql.Literal(DB_TIMEZONE)))
        conn.execute("SET LOCAL work_mem = '64MB'")
        conn.execute(psql.SQL("SET LOCAL statement_timeout = {}").format(psql.Literal(f"{timeout_s}s")))
        conn.execute("SET LOCAL lock_timeout = '2s'")

    def explain_sql(self, sql: str) -> ExplainResult:
        """Dry-run EXPLAIN (COSTS OFF) to catch column, join, type, and grouping errors."""
        try:
            with psycopg.connect(
                "",
                dbname=self.dbname,
                connect_timeout=self.connect_timeout_s,
                autocommit=True,
                application_name="vn-text2sql-explain",
            ) as conn:
                with conn.transaction():
                    self._prepare_session(conn, self.explain_timeout_s)
                    rows = conn.execute(f"EXPLAIN (COSTS OFF) {sql}").fetchall()
                    return ExplainResult(ok=True, plan_lines=[str(r[0]) for r in rows])
        except (psycopg.Error, OSError) as exc:
            msg = str(exc).strip()[:300]
            return ExplainResult(ok=False, error_category=categorize_db_error(msg), error_message=msg)

    def execute_sql(self, sql: str) -> ExecutionResult:
        """Execute a validated SELECT query in a read-only transaction and return JSON-safe rows."""
        started = time.monotonic()
        try:
            with psycopg.connect(
                "",
                dbname=self.dbname,
                connect_timeout=self.connect_timeout_s,
                autocommit=True,
                application_name="vn-text2sql-exec",
            ) as conn:
                with conn.transaction():
                    self._prepare_session(conn, self.statement_timeout_s)
                    cur = conn.execute(sql)
                    if cur.description is None:
                        return ExecutionResult(
                            ok=False,
                            elapsed_ms=round((time.monotonic() - started) * 1000, 2),
                            error_category="no_result_set",
                            error_message="Truy vấn không trả về tập kết quả.",
                        )
                    names = [c.name for c in cur.description]
                    raw_rows = cur.fetchall()
            rows = [
                {col: _json_safe(val) for col, val in zip(names, row)}
                for row in raw_rows
            ]
            return ExecutionResult(
                ok=True,
                columns=names,
                rows=rows,
                row_count=len(rows),
                elapsed_ms=round((time.monotonic() - started) * 1000, 2),
            )
        except (psycopg.Error, OSError) as exc:
            msg = str(exc).strip()[:300]
            return ExecutionResult(
                ok=False,
                elapsed_ms=round((time.monotonic() - started) * 1000, 2),
                error_category=categorize_db_error(msg),
                error_message=msg,
            )


class SQLiteReadOnlyExecutor:
    """Read-only SQLite executor for MultiSpider-VI and BIRD benchmarks."""

    def __init__(self, db_path: Path, timeout_s: float = 10.0) -> None:
        self.db_path = Path(db_path)
        self.timeout_s = float(timeout_s)

    def _connect(self) -> sqlite3.Connection:
        uri = f"file:{self.db_path.resolve()}?mode=ro"
        conn = sqlite3.connect(uri, uri=True, timeout=self.timeout_s)
        conn.text_factory = lambda b: b.decode("utf-8", errors="replace")
        return conn

    def explain_sql(self, sql: str) -> ExplainResult:
        try:
            with self._connect() as conn:
                rows = conn.execute(f"EXPLAIN QUERY PLAN {sql}").fetchall()
                return ExplainResult(ok=True, plan_lines=[str(r) for r in rows])
        except sqlite3.Error as exc:
            msg = str(exc).strip()[:300]
            return ExplainResult(ok=False, error_category=categorize_db_error(msg), error_message=msg)

    def execute_sql(self, sql: str) -> ExecutionResult:
        started = time.monotonic()
        deadline = started + self.timeout_s
        try:
            with self._connect() as conn:
                conn.set_progress_handler(
                    lambda: 1 if time.monotonic() > deadline else 0,
                    50000,
                )
                try:
                    cur = conn.execute(sql)
                    if cur.description is None:
                        return ExecutionResult(
                            ok=False,
                            elapsed_ms=round((time.monotonic() - started) * 1000, 2),
                            error_category="no_result_set",
                            error_message="Truy vấn SQLite không trả về kết quả.",
                        )
                    names = [c[0] for c in cur.description]
                    raw_rows = cur.fetchall()
                finally:
                    conn.set_progress_handler(None, 0)
            rows = [{col: _json_safe(val) for col, val in zip(names, row)} for row in raw_rows]
            return ExecutionResult(
                ok=True,
                columns=names,
                rows=rows,
                row_count=len(rows),
                elapsed_ms=round((time.monotonic() - started) * 1000, 2),
            )
        except sqlite3.Error as exc:
            msg = str(exc).strip()[:300]
            return ExecutionResult(
                ok=False,
                elapsed_ms=round((time.monotonic() - started) * 1000, 2),
                error_category=categorize_db_error(msg),
                error_message=msg,
            )
