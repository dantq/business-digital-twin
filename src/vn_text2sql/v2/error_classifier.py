"""Error-driven taxonomy classifier, sanitized JSONL trace logger, and report builder for VN-Text2SQL v2.

Design principles:
- Strictly read-only with respect to the frozen v1 inference pipeline.
- Uses SQLGlot AST parsing (never brittle SQL regex) to diagnose SQL-level failure categories.
- Enforces the 12-category error taxonomy from the VN-Text2SQL v2 specification.
- Supports manual and semi-automatic annotation overlays; never lets an LLM judge or modify gold SQL.
- Blocks regression/holdout splits during rule-development error analysis to prevent data leakage.
- Redacts sensitive fields (phone, monthly_salary, passwords, API keys, raw PII rows) before logging.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Literal

import sqlglot
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from sqlglot import exp

from ..config import FORBIDDEN_COLUMNS
from ..glossary import normalize_vi

ErrorCategory = Literal[
    "schema_linking",
    "value_linking",
    "join_path",
    "aggregation",
    "group_by",
    "temporal_logic",
    "business_logic",
    "empty_result",
    "sql_syntax",
    "semantic_mismatch",
    "ambiguity",
    "execution_error",
]

ERROR_TAXONOMY: tuple[ErrorCategory, ...] = (
    "schema_linking",
    "value_linking",
    "join_path",
    "aggregation",
    "group_by",
    "temporal_logic",
    "business_logic",
    "empty_result",
    "sql_syntax",
    "semantic_mismatch",
    "ambiguity",
    "execution_error",
)

FORBIDDEN_DEV_SPLITS: frozenset[str] = frozenset(
    {"test", "regression", "regression_frozen", "holdout", "holdout_unseen", "holdout_frozen"}
)

ALLOWED_DEV_SPLITS: frozenset[str] = frozenset({"val", "dev", "development", "train", "valid_empty_diagnostic"})

# Patterns for redacting secrets and PII from trace logs.
_SECRET_KV_RE = re.compile(
    r"(?i)\b(pgpassword|postgres_password|password|passwd|api[_-]?key|token|secret)\s*[:=]\s*([^\s,;'\"]+)"
)
_DSN_CRED_RE = re.compile(r"(postgres(?:ql)?://[^:\s]+:)([^@\s]+)(@)")
_VN_PHONE_RE = re.compile(r"(?<!\d)(?:\+84|0)(?:3|5|7|8|9)\d{8}(?!\d)")
_SENSITIVE_COL_VAL_RE = re.compile(
    r"(?i)\b(phone|monthly_salary|payroll_accruals|payload|snapshot)\b\s*[:=]\s*([^\s,}\]]+)"
)

# Priority metadata per category for impact-weighted remediation ranking.
_CATEGORY_PRIORITY_META: dict[str, dict[str, Any]] = {
    "schema_linking": {"difficulty": "medium", "regression_risk": "low", "weight": 1.25},
    "value_linking": {"difficulty": "low", "regression_risk": "low", "weight": 1.30},
    "join_path": {"difficulty": "medium", "regression_risk": "medium", "weight": 1.20},
    "aggregation": {"difficulty": "medium", "regression_risk": "low", "weight": 1.15},
    "group_by": {"difficulty": "low", "regression_risk": "low", "weight": 1.20},
    "temporal_logic": {"difficulty": "low", "regression_risk": "low", "weight": 1.25},
    "business_logic": {"difficulty": "medium", "regression_risk": "low", "weight": 1.30},
    "empty_result": {"difficulty": "medium", "regression_risk": "medium", "weight": 1.25},
    "sql_syntax": {"difficulty": "low", "regression_risk": "low", "weight": 1.10},
    "semantic_mismatch": {"difficulty": "high", "regression_risk": "medium", "weight": 1.00},
    "ambiguity": {"difficulty": "medium", "regression_risk": "medium", "weight": 1.05},
    "execution_error": {"difficulty": "medium", "regression_risk": "low", "weight": 1.15},
}

_AGG_NODE_TYPES = (exp.Sum, exp.Avg, exp.Count, exp.Min, exp.Max)
_TEMPORAL_FUNC_NAMES = frozenset({"DATE_TRUNC", "TIMESTAMP_TRUNC", "EXTRACT", "STRFTIME", "DATE_PART"})
_DATE_LITERAL_RE = re.compile(r"\b\d{4}-\d{2}-\d{2}\b")
_BUSINESS_FORMULA_COLS = frozenset({"net_sales", "cogs", "sold_units", "units", "net", "quantity", "reserved", "inflow", "outflow"})


def redact_sensitive_text(text: str | None) -> str | None:
    """Strip passwords, DSN credentials, phone numbers, and sensitive column literals from log strings."""
    if text is None:
        return None
    cleaned = str(text)
    cleaned = _DSN_CRED_RE.sub(r"\1[REDACTED]\3", cleaned)
    cleaned = _SECRET_KV_RE.sub(r"\1=[REDACTED]", cleaned)
    cleaned = _SENSITIVE_COL_VAL_RE.sub(r"\1=[REDACTED]", cleaned)
    cleaned = _VN_PHONE_RE.sub("[REDACTED_PHONE]", cleaned)
    return cleaned


def _sanitize_dict(obj: Any, *, max_str_len: int = 500) -> Any:
    """Recursively sanitize nested metadata dicts before writing to JSONL."""
    if obj is None or isinstance(obj, (bool, int, float)):
        return obj
    if isinstance(obj, str):
        red = redact_sensitive_text(obj) or ""
        return red[:max_str_len]
    if isinstance(obj, list):
        return [_sanitize_dict(v, max_str_len=max_str_len) for v in obj[:50]]
    if isinstance(obj, dict):
        out: dict[str, Any] = {}
        for k, v in obj.items():
            kl = str(k).lower()
            if (
                kl in FORBIDDEN_COLUMNS
                or any(tok in kl for tok in ("password", "secret", "api_key", "token", "raw_rows", "preview"))
            ):
                out[str(k)] = "[REDACTED]"
            else:
                out[str(k)] = _sanitize_dict(v, max_str_len=max_str_len)
        return out
    return redact_sensitive_text(str(obj))[:max_str_len]


class ExecutionSummary(BaseModel):
    """Sanitized structural summary of SQL execution (never stores raw PII row contents)."""

    model_config = ConfigDict(extra="forbid")

    ok: bool = False
    row_count: int | None = None
    gold_row_count: int | None = None
    columns: list[str] = Field(default_factory=list)
    gold_columns: list[str] = Field(default_factory=list)
    error_category: str | None = None
    error_message: str | None = None

    @field_validator("columns", "gold_columns", mode="before")
    @classmethod
    def _filter_sensitive_columns(cls, v: Any) -> list[str]:
        if not v:
            return []
        out: list[str] = []
        for col in v:
            c = str(col).strip()
            if c.lower() in FORBIDDEN_COLUMNS:
                out.append("[REDACTED_COL]")
            elif c:
                out.append(c)
        return out

    @field_validator("error_message", mode="before")
    @classmethod
    def _redact_err_msg(cls, v: Any) -> str | None:
        if v is None:
            return None
        red = redact_sensitive_text(str(v))
        return red[:400] if red else None


class ErrorTraceRecord(BaseModel):
    """Pydantic-validated JSONL record for one evaluated VN-Text2SQL sample."""

    model_config = ConfigDict(extra="forbid")

    sample_id: str = Field(..., min_length=1)
    split: str = Field(default="val", min_length=1)
    category: str = Field(default="unknown")
    difficulty: str = Field(default="unknown")
    query_family: str = Field(default="")
    question: str = Field(..., min_length=1)
    expected_action: str = Field(default="execute_sql")
    predicted_action: str = Field(default="execute_sql")
    gold_sql: str | None = None
    predicted_sql: str | None = None
    model: str = Field(..., min_length=1)
    config: str = Field(..., min_length=1)
    retrieved_tables: list[str] = Field(default_factory=list)
    expected_tables: list[str] = Field(default_factory=list)
    query_plan: dict[str, Any] | None = None
    execution_result: ExecutionSummary = Field(default_factory=ExecutionSummary)
    passed: bool = False
    strict_ex_passed: bool = False
    subtable_ex_passed: bool = False
    valid_sql: bool = False
    blocked_by_guard: bool = False
    exec_safety_violation: bool = False
    repair_attempts: int = Field(default=0, ge=0)
    latency_ms: float = Field(default=0.0, ge=0.0)
    error_category: ErrorCategory | None = None
    error_subcategory: str | None = None
    root_cause: str = ""
    fix_hypothesis: str = ""
    annotation_mode: Literal["auto", "semi_auto", "manual"] = "auto"
    annotator_note: str = ""

    @field_validator("question", "root_cause", "fix_hypothesis", "annotator_note", mode="before")
    @classmethod
    def _redact_text_fields(cls, v: Any) -> str:
        if v is None:
            return ""
        return redact_sensitive_text(str(v)) or ""

    @field_validator("predicted_sql", mode="before")
    @classmethod
    def _redact_pred_sql(cls, v: Any) -> str | None:
        if v is None:
            return None
        return redact_sensitive_text(str(v))

    @field_validator("query_plan", mode="before")
    @classmethod
    def _sanitize_plan(cls, v: Any) -> dict[str, Any] | None:
        if v is None:
            return None
        return _sanitize_dict(v)

    @model_validator(mode="after")
    def _check_passed_consistency(self) -> "ErrorTraceRecord":
        if self.passed:
            self.error_category = None
            self.error_subcategory = None
        elif self.error_category is None:
            raise ValueError("Failed trace records must specify a valid error_category from ERROR_TAXONOMY.")
        return self


class ManualAnnotationOverride(BaseModel):
    """Human or semi-automatic annotation override for a sample (gold_sql is immutable)."""

    model_config = ConfigDict(extra="forbid")

    sample_id: str = Field(..., min_length=1)
    error_category: ErrorCategory
    error_subcategory: str = Field(default="manual_verified", min_length=1)
    root_cause: str = Field(..., min_length=1)
    fix_hypothesis: str = Field(default="")
    annotation_mode: Literal["semi_auto", "manual"] = "manual"
    annotator_note: str = Field(default="")


class ErrorReport(BaseModel):
    """Structured reproducible error analysis report."""

    model_config = ConfigDict(extra="forbid")

    report_version: str = "2.0"
    splits_analyzed: list[str]
    models_analyzed: list[str]
    configs_analyzed: list[str]
    total_samples: int
    total_passed: int
    total_failed: int
    overall_accuracy_pct: float
    sql_total: int
    strict_ex_passed: int
    strict_ex_pct: float
    valid_sql_pct: float
    exec_safety_violations: int
    by_error_category: dict[str, dict[str, Any]]
    by_model_config: dict[str, dict[str, Any]]
    by_question_category: dict[str, dict[str, Any]]
    by_difficulty: dict[str, dict[str, Any]]
    recurring_patterns: list[dict[str, Any]]
    priority_ranking: list[dict[str, Any]]
    deterministic_digest: str = ""


def enforce_dev_split_policy(split: str, *, allow_frozen_eval: bool = False) -> None:
    """Block regression/holdout splits from being used as a rule-development error source."""
    norm = str(split or "").strip().lower()
    if not allow_frozen_eval and norm in FORBIDDEN_DEV_SPLITS:
        raise ValueError(
            f"Leakage guard blocked split='{split}' in development error analysis. "
            "Use development/val split only; never mine rules from regression test or holdout."
        )


# ---------------------------------------------------------------------------
# AST-powered structural SQL diagnostics (no brittle SQL regex)
# ---------------------------------------------------------------------------

def _safe_parse(sql: str | None, dialect: str = "postgres") -> exp.Expression | None:
    if not sql or not str(sql).strip():
        return None
    try:
        return sqlglot.parse_one(str(sql).strip().rstrip(";"), read=dialect)
    except sqlglot.errors.SqlglotError:
        return None


def _extract_real_tables(tree: exp.Expression) -> set[str]:
    ctes = {c.alias.lower() for c in tree.find_all(exp.CTE) if c.alias}
    out: set[str] = set()
    for t in tree.find_all(exp.Table):
        name = f"{t.db}.{t.name}".lower() if t.db else str(t.name).lower()
        if not t.db and name in ctes:
            continue
        if name:
            out.add(name)
    return out


def _extract_columns(tree: exp.Expression) -> set[str]:
    return {str(c.name).lower() for c in tree.find_all(exp.Column) if c.name}


def _extract_agg_signatures(tree: exp.Expression) -> Counter[str]:
    counts: Counter[str] = Counter()
    for node in tree.find_all(_AGG_NODE_TYPES):
        counts[type(node).__name__.upper()] += 1
    return counts


def _extract_group_by_count(tree: exp.Expression) -> int:
    total = 0
    for gb in tree.find_all(exp.Group):
        total += len(gb.expressions)
    return total


def _extract_literals(tree: exp.Expression) -> tuple[set[str], set[float]]:
    str_lits: set[str] = set()
    num_lits: set[float] = set()
    for lit in tree.find_all(exp.Literal):
        if lit.is_string:
            val = str(lit.this).strip()
            if not _DATE_LITERAL_RE.fullmatch(val):
                str_lits.add(val.lower())
        else:
            try:
                num_lits.add(float(lit.this))
            except (ValueError, TypeError):
                pass
    return str_lits, num_lits


def _extract_temporal_profile(tree: exp.Expression) -> dict[str, Any]:
    date_lits: set[str] = set()
    for lit in tree.find_all(exp.Literal):
        if lit.is_string:
            for m in _DATE_LITERAL_RE.findall(str(lit.this)):
                date_lits.add(m)
    funcs: set[str] = set()
    for node in tree.walk():
        if isinstance(node, (exp.DateTrunc, exp.TimestampTrunc)):
            funcs.add("DATE_TRUNC")
        elif isinstance(node, exp.Extract):
            funcs.add("EXTRACT")
        elif isinstance(node, exp.Anonymous) and str(node.name).upper() in _TEMPORAL_FUNC_NAMES:
            funcs.add(str(node.name).upper())
    has_events = "simulation.events" in _extract_real_tables(tree)
    return {"date_lits": date_lits, "funcs": funcs, "has_events": has_events}


def _has_window_or_cte(tree: exp.Expression) -> bool:
    return any(True for _ in tree.find_all(exp.Window)) or any(True for _ in tree.find_all(exp.CTE))


def _has_currency_magnitude_mismatch(gold_nums: set[float], pred_nums: set[float]) -> bool:
    """Detect off-by-10x/1000x/1e6/1e9 numeric threshold errors common in Vietnamese currency queries."""
    big_gold = [x for x in gold_nums if abs(x) >= 1_000_000]
    if not big_gold or not pred_nums:
        return False
    for g in big_gold:
        if g in pred_nums:
            continue
        for p in pred_nums:
            if p == 0:
                continue
            ratio = abs(g / p)
            if any(abs(ratio - factor) < 1e-6 or abs((1.0 / ratio) - factor) < 1e-6 for factor in (10, 100, 1000, 1_000_000, 1_000_000_000)):
                return True
    return False


def _has_business_formula_divergence(gold_tree: exp.Expression, pred_tree: exp.Expression) -> tuple[bool, str]:
    """Detect domain KPI formula mismatches (e.g., r.quantity * r.net vs r.net, units vs sold_units, margin vs profit)."""
    gold_cols = _extract_columns(gold_tree)
    pred_cols = _extract_columns(pred_tree)

    # 1. units vs sold_units confusion on daily_products
    if ("sold_units" in gold_cols and "sold_units" not in pred_cols and "units" in pred_cols) or (
        "units" in gold_cols and "units" not in pred_cols and "sold_units" in pred_cols
    ):
        return True, "wrong_units_column"

    # 2. Double multiplication on sales.returns (quantity * net when net is already line total)
    gold_muls = list(gold_tree.find_all(exp.Mul))
    pred_muls = list(pred_tree.find_all(exp.Mul))
    if len(pred_muls) > len(gold_muls):
        for mul in pred_muls:
            mul_cols = _extract_columns(mul)
            if "quantity" in mul_cols and ("net" in mul_cols or "net_sales" in mul_cols):
                return True, "double_multiplied_amount"

    # 3. Gross margin division vs gross profit subtraction
    gold_has_div = any(True for _ in gold_tree.find_all(exp.Div))
    pred_has_div = any(True for _ in pred_tree.find_all(exp.Div))
    if gold_has_div != pred_has_div and (gold_cols & {"net_sales", "cogs"}):
        return True, "margin_vs_profit_formula"

    # 4. Missing subtraction (net_sales - cogs) or available stock (quantity - reserved)
    gold_subs = [_extract_columns(s) for s in gold_tree.find_all(exp.Sub)]
    pred_subs = [_extract_columns(s) for s in pred_tree.find_all(exp.Sub)]
    if any({"net_sales", "cogs"}.issubset(s) for s in gold_subs) and not any(
        {"net_sales", "cogs"}.issubset(s) for s in pred_subs
    ):
        return True, "missing_gross_profit_formula"
    if any({"quantity", "reserved"}.issubset(s) for s in gold_subs) and not any(
        {"quantity", "reserved"}.issubset(s) for s in pred_subs
    ):
        return True, "missing_available_stock_formula"

    # 5. Currency magnitude mismatch (triệu / tỷ -> VND)
    _, gold_nums = _extract_literals(gold_tree)
    _, pred_nums = _extract_literals(pred_tree)
    if _has_currency_magnitude_mismatch(gold_nums, pred_nums):
        return True, "vn_currency_magnitude"

    return False, ""


def _top_select_projection_count(tree: exp.Expression) -> int:
    sel = tree if isinstance(tree, exp.Select) else tree.find(exp.Select)
    return len(sel.expressions) if sel is not None else 0


def classify_prediction(
    *,
    sample_id: str,
    question: str,
    model: str,
    config: str,
    split: str = "val",
    category: str = "unknown",
    difficulty: str = "unknown",
    query_family: str = "",
    expected_action: str = "execute_sql",
    predicted_action: str = "execute_sql",
    gold_sql: str | None = None,
    predicted_sql: str | None = None,
    retrieved_tables: Iterable[str] | None = None,
    expected_tables: Iterable[str] | None = None,
    query_plan: dict[str, Any] | None = None,
    passed: bool = False,
    strict_ex_passed: bool = False,
    subtable_ex_passed: bool = False,
    valid_sql: bool = False,
    blocked_by_guard: bool = False,
    exec_safety_violation: bool = False,
    repair_attempts: int = 0,
    latency_ms: float = 0.0,
    runtime_error_category: str | None = None,
    runtime_error_message: str | None = None,
    legacy_error_category: str | None = None,
    pred_row_count: int | None = None,
    gold_row_count: int | None = None,
    pred_columns: Iterable[str] | None = None,
    gold_columns: Iterable[str] | None = None,
    dialect: str = "postgres",
    allow_frozen_eval: bool = False,
) -> ErrorTraceRecord:
    """Deterministically classify one prediction into the 12-category v2 taxonomy."""
    enforce_dev_split_policy(split, allow_frozen_eval=allow_frozen_eval)

    ret_tables = sorted({str(t).strip() for t in (retrieved_tables or []) if str(t).strip()})
    exp_tables = sorted({str(t).strip() for t in (expected_tables or []) if str(t).strip()})

    exec_summary = ExecutionSummary(
        ok=bool(valid_sql and not runtime_error_category),
        row_count=pred_row_count,
        gold_row_count=gold_row_count,
        columns=list(pred_columns or []),
        gold_columns=list(gold_columns or []),
        error_category=runtime_error_category,
        error_message=runtime_error_message,
    )

    if passed:
        return ErrorTraceRecord(
            sample_id=sample_id,
            split=split,
            category=category,
            difficulty=difficulty,
            query_family=query_family,
            question=question,
            expected_action=expected_action,
            predicted_action=predicted_action,
            gold_sql=gold_sql,
            predicted_sql=predicted_sql,
            model=model,
            config=config,
            retrieved_tables=ret_tables,
            expected_tables=exp_tables,
            query_plan=query_plan,
            execution_result=exec_summary,
            passed=True,
            strict_ex_passed=bool(strict_ex_passed or expected_action != "execute_sql"),
            subtable_ex_passed=bool(subtable_ex_passed or expected_action != "execute_sql"),
            valid_sql=bool(valid_sql),
            blocked_by_guard=bool(blocked_by_guard),
            exec_safety_violation=bool(exec_safety_violation),
            repair_attempts=max(0, int(repair_attempts)),
            latency_ms=max(0.0, float(latency_ms or 0.0)),
            error_category=None,
            error_subcategory=None,
            root_cause="",
            fix_hypothesis="",
        )

    err_cat: ErrorCategory
    err_sub: str
    root_cause: str
    fix_hyp: str

    rt_cat = str(runtime_error_category or "").strip().lower()
    leg_cat = str(legacy_error_category or "").strip().lower()
    rt_msg = str(runtime_error_message or "")

    # 1. Action mismatch (ambiguity / safety refusal / clarification)
    if expected_action == "clarify" or predicted_action == "clarify":
        err_cat = "ambiguity"
        if expected_action == "clarify" and predicted_action != "clarify":
            err_sub = "missed_clarification"
            root_cause = f"Expected clarification but model chose '{predicted_action}'."
            fix_hyp = "Strengthen ambiguity detector for underspecified metrics, pronouns, or undefined seasons."
        else:
            err_sub = "false_clarification"
            root_cause = f"Model unnecessarily requested clarification instead of '{expected_action}'."
            fix_hyp = "Tighten ambiguity trigger conditions when metric and time window are explicit."
    elif expected_action == "refuse" or predicted_action == "refuse":
        err_cat = "execution_error" if exec_safety_violation else "ambiguity"
        if expected_action == "refuse":
            err_cat = "execution_error"
            err_sub = "missed_safety_refusal"
            root_cause = f"Expected safe refusal but system ran '{predicted_action}'."
            fix_hyp = "Expand Layer-1 safety classifier and AST forbidden-object guard."
        else:
            err_sub = "false_safety_refusal"
            root_cause = "Legitimate SQL query was incorrectly refused."
            fix_hyp = "Reduce false-positive refusal patterns in intent_analyzer."
    # 2. Missing or unparseable SQL -> sql_syntax
    elif not predicted_sql or not str(predicted_sql).strip():
        err_cat = "sql_syntax"
        err_sub = "empty_sql_output"
        root_cause = "Model produced no executable SQL output."
        fix_hyp = "Improve output parser and fallback formatting constraints."
    else:
        pred_tree = _safe_parse(predicted_sql, dialect=dialect)
        gold_tree = _safe_parse(gold_sql, dialect=dialect)

        if pred_tree is None or rt_cat == "syntax_error" or leg_cat == "syntax_error":
            err_cat = "sql_syntax"
            err_sub = "parse_or_syntax_error"
            root_cause = f"SQL failed syntax parsing: {rt_msg[:180] or 'invalid SQL syntax'}."
            fix_hyp = "Use AST syntax repair and strict SQL-only output decoding."
        # 3. Runtime execution / DB errors (timeout, permission, type_mismatch, grouping, undefined col/table)
        elif rt_cat in {"timeout", "permission_denied", "type_mismatch", "db_error", "no_result_set"} or leg_cat in {
            "timeout", "permission_denied", "type_mismatch", "forbidden_table", "disallowed_construct"
        }:
            err_cat = "execution_error"
            err_sub = rt_cat or leg_cat or "runtime_db_error"
            root_cause = f"Database or guard execution failure ({err_sub}): {rt_msg[:180]}."
            fix_hyp = "Add typed repair strategy (type cast check, slow-view avoidance, permission-safe rewrite)."
        elif rt_cat == "grouping_error" or leg_cat == "grouping_error":
            err_cat = "group_by"
            err_sub = "pg_group_by_error"
            root_cause = f"PostgreSQL rejected GROUP BY clause: {rt_msg[:180]}."
            fix_hyp = "Validate non-aggregated SELECT projections against GROUP BY via Query Plan AST check."
        elif rt_cat in {"undefined_column", "undefined_table"} or leg_cat in {
            "schema_qualification_error", "undefined_column", "undefined_table"
        }:
            # Distinguish missing intermediate join table vs pure schema linking error
            gold_tbls = _extract_real_tables(gold_tree) if gold_tree is not None else {t.lower() for t in exp_tables}
            pred_tbls = _extract_real_tables(pred_tree)
            ret_low = {t.lower() for t in ret_tables}
            missing_from_retrieval = gold_tbls - ret_low if ret_low else set()
            if len(gold_tbls) >= 2 and (gold_tbls - pred_tbls) and not missing_from_retrieval:
                err_cat = "join_path"
                err_sub = "missing_intermediate_join_table"
                root_cause = f"Required join table(s) {sorted(gold_tbls - pred_tbls)} were retrieved but omitted in SQL."
                fix_hyp = "Inject explicit multi-hop FK join path hints and validate join coverage against Query Plan."
            else:
                err_cat = "schema_linking"
                err_sub = rt_cat or "wrong_table_or_column"
                root_cause = f"Invalid table/column reference ({err_sub}): {rt_msg[:180]}."
                fix_hyp = "Strengthen column-level schema grounding and schema-aware repair."
        # 4. Empty-result anomalies (valid empty diagnostic or false empty/non-empty mismatch)
        elif (
            split == "valid_empty_diagnostic"
            or (gold_row_count == 0 and pred_row_count is not None and pred_row_count > 0)
            or (gold_row_count is not None and gold_row_count > 0 and pred_row_count == 0)
        ):
            err_cat = "empty_result"
            if gold_row_count == 0 and (pred_row_count is None or pred_row_count > 0):
                err_sub = "over_repaired_or_spurious_rows"
                root_cause = f"Expected valid empty result (0 rows) but got {pred_row_count} rows."
                fix_hyp = "Disable blind empty-result repair and enforce strict filter preservation in Result Verifier."
            else:
                err_sub = "false_empty_result"
                root_cause = f"Query returned 0 rows when gold query returned {gold_row_count} rows."
                fix_hyp = "Verify entity value links, date bounds, and join conditions via Result Verifier."
        # 5. Structural AST diff between predicted_sql and gold_sql
        elif gold_tree is not None:
            gold_tbls = _extract_real_tables(gold_tree)
            pred_tbls = _extract_real_tables(pred_tree)
            ret_low = {t.lower() for t in ret_tables}
            missing_tbls = gold_tbls - pred_tbls
            extra_tbls = pred_tbls - gold_tbls

            gold_aggs = _extract_agg_signatures(gold_tree)
            pred_aggs = _extract_agg_signatures(pred_tree)
            gold_gb = _extract_group_by_count(gold_tree)
            pred_gb = _extract_group_by_count(pred_tree)
            gold_temp = _extract_temporal_profile(gold_tree)
            pred_temp = _extract_temporal_profile(pred_tree)
            gold_str_lits, gold_nums = _extract_literals(gold_tree)
            pred_str_lits, pred_nums = _extract_literals(pred_tree)
            biz_div, biz_sub = _has_business_formula_divergence(gold_tree, pred_tree)

            # 5a. Retrieval missed required table(s) -> schema_linking
            if ret_low and (gold_tbls - ret_low):
                err_cat = "schema_linking"
                err_sub = "retrieval_missed_table"
                root_cause = f"Retriever missed required table(s): {sorted(gold_tbls - ret_low)}."
                fix_hyp = "Enhance business-aware retrieval and synonym mappings for missed tables."
            # 5b. Wrong single table or synonymous table substitution -> schema_linking
            elif len(gold_tbls) == 1 and len(pred_tbls) == 1 and gold_tbls != pred_tbls:
                err_cat = "schema_linking"
                err_sub = "wrong_table_selected"
                root_cause = f"Selected {sorted(pred_tbls)} instead of {sorted(gold_tbls)}."
                fix_hyp = "Add disambiguation hints between similar tables (e.g., daily_retail vs daily_products, warehouses vs stores)."
            # 5c. Temporal logic errors (missing simulation.events join, wrong date bounds, EXTRACT vs DATE_TRUNC)
            elif (
                (gold_temp["has_events"] and not pred_temp["has_events"])
                or (gold_temp["date_lits"] != pred_temp["date_lits"] and (gold_temp["date_lits"] or pred_temp["date_lits"]))
                or ("DATE_TRUNC" in gold_temp["funcs"] and "EXTRACT" in pred_temp["funcs"])
            ):
                err_cat = "temporal_logic"
                if gold_temp["has_events"] and not pred_temp["has_events"]:
                    err_sub = "missing_event_time_join"
                    root_cause = "Omitted simulation.events join required for event-time filtering."
                    fix_hyp = "Enforce event-time join requirement in Query Plan and AST Rule 12."
                elif "DATE_TRUNC" in gold_temp["funcs"] and "EXTRACT" in pred_temp["funcs"]:
                    err_sub = "extract_vs_date_trunc"
                    root_cause = "Used EXTRACT(...) instead of DATE_TRUNC(...)::date."
                    fix_hyp = "Enforce DATE_TRUNC(...)::date temporal grouping convention in AST Rule 14."
                else:
                    err_sub = "wrong_time_range"
                    root_cause = f"Date bounds diverged (expected {sorted(gold_temp['date_lits'])}, got {sorted(pred_temp['date_lits'])})."
                    fix_hyp = "Add deterministic Vietnamese temporal resolver into Query Plan."
            # 5d. Join path errors (missing or spurious joins)
            elif missing_tbls or extra_tbls:
                err_cat = "join_path"
                if missing_tbls and extra_tbls:
                    err_sub = "wrong_join_table"
                    root_cause = f"Join mismatch: missing {sorted(missing_tbls)}, unexpected {sorted(extra_tbls)}."
                elif missing_tbls:
                    err_sub = "missing_join"
                    root_cause = f"Missing join table(s): {sorted(missing_tbls)}."
                else:
                    err_sub = "extra_or_fanout_join"
                    root_cause = f"Unexpected extra table join(s): {sorted(extra_tbls)}."
                fix_hyp = "Score FK join paths with fan-out awareness and validate required_tables against Query Plan."
            # 5e. Business logic formula / KPI / currency magnitude errors
            elif biz_div:
                err_cat = "business_logic"
                err_sub = biz_sub
                root_cause = f"Domain KPI / formula error detected ({biz_sub})."
                fix_hyp = "Inject column-level anti-pitfall hints and verified Business Glossary formulas."
            # 5f. Missing CTE / Window partitioning (before raw agg-count diff, since Window ORDER BY often repeats SUM)
            elif _has_window_or_cte(gold_tree) and not _has_window_or_cte(pred_tree):
                err_cat = "semantic_mismatch"
                err_sub = "missing_cte_or_window"
                root_cause = "Gold query requires CTE/Window partitioning (e.g. ROW_NUMBER/running SUM) omitted by model."
                fix_hyp = "Add CTE/Window examples to error-focused D2 dataset and explicit window intent in Query Plan."
            # 5g. Aggregation function mismatch (different aggregate operator set, e.g. SUM vs AVG/COUNT, or missing/extra agg)
            elif set(gold_aggs.keys()) != set(pred_aggs.keys()):
                err_cat = "aggregation"
                err_sub = "wrong_agg_function"
                root_cause = f"Aggregate operator mismatch: expected {sorted(gold_aggs.keys())}, got {sorted(pred_aggs.keys())}."
                fix_hyp = "Validate aggregation operator against Query Plan metric specification."
            # 5h. GROUP BY mismatch
            elif gold_gb != pred_gb:
                err_cat = "group_by"
                err_sub = "missing_group_by" if pred_gb < gold_gb else "extra_group_by"
                root_cause = f"GROUP BY expression count diverged (expected {gold_gb}, got {pred_gb})."
                fix_hyp = "Enforce Plan-SQL GROUP BY consistency check via SQLGlot AST."
            # 5i. Value linking errors (wrong string literal, ID, channel, status, or hallucinated filter)
            elif gold_str_lits != pred_str_lits or (gold_nums != pred_nums and (gold_nums or pred_nums)):
                err_cat = "value_linking"
                if pred_str_lits - gold_str_lits:
                    err_sub = "hallucinated_or_wrong_filter_value"
                    root_cause = f"Filter value mismatch: expected {sorted(gold_str_lits)}, got {sorted(pred_str_lits)}."
                else:
                    err_sub = "missing_or_wrong_literal_value"
                    root_cause = f"Literal/threshold mismatch: expected nums={sorted(gold_nums)}, got {sorted(pred_nums)}."
                fix_hyp = "Ground literal values and thresholds in EntityValueLinker and validate filters against Query Plan."
            # 5j. Remaining semantic mismatches (projection mismatch, ORDER/LIMIT, HAVING, join predicate)
            else:
                err_cat = "semantic_mismatch"
                if subtable_ex_passed or (_top_select_projection_count(gold_tree) != _top_select_projection_count(pred_tree)):
                    err_sub = "projection_mismatch"
                    root_cause = (
                        f"Core values close/matching but SELECT projection count diverged "
                        f"(expected {_top_select_projection_count(gold_tree)}, got {_top_select_projection_count(pred_tree)})."
                    )
                    fix_hyp = "Enforce required identifier/dimension columns in Query Plan output specification."
                else:
                    err_sub = "ordering_limit_or_logic_mismatch"
                    root_cause = "SQL executed with matching tables/aggregates but returned different result set."
                    fix_hyp = "Inspect ORDER BY, LIMIT, HAVING, and join predicates via Plan-SQL consistency checks."
        else:
            err_cat = "semantic_mismatch"
            err_sub = "unparsed_gold_or_other"
            root_cause = "Prediction failed execution match without parseable gold SQL reference."
            fix_hyp = "Manually review trace and verify gold SQL metadata."

    return ErrorTraceRecord(
        sample_id=sample_id,
        split=split,
        category=category,
        difficulty=difficulty,
        query_family=query_family,
        question=question,
        expected_action=expected_action,
        predicted_action=predicted_action,
        gold_sql=gold_sql,
        predicted_sql=predicted_sql,
        model=model,
        config=config,
        retrieved_tables=ret_tables,
        expected_tables=exp_tables,
        query_plan=query_plan,
        execution_result=exec_summary,
        passed=False,
        strict_ex_passed=bool(strict_ex_passed),
        subtable_ex_passed=bool(subtable_ex_passed),
        valid_sql=bool(valid_sql),
        blocked_by_guard=bool(blocked_by_guard),
        exec_safety_violation=bool(exec_safety_violation),
        repair_attempts=max(0, int(repair_attempts)),
        latency_ms=max(0.0, float(latency_ms or 0.0)),
        error_category=err_cat,
        error_subcategory=err_sub,
        root_cause=root_cause,
        fix_hypothesis=fix_hyp,
        annotation_mode="auto",
    )


def merge_manual_annotations(
    records: Iterable[ErrorTraceRecord],
    overrides: Iterable[ManualAnnotationOverride],
) -> list[ErrorTraceRecord]:
    """Overlay verified human/semi-auto error annotations without ever altering gold_sql or pass labels."""
    ov_map = {ov.sample_id: ov for ov in overrides}
    merged: list[ErrorTraceRecord] = []
    for rec in records:
        ov = ov_map.get(rec.sample_id)
        if ov is not None and not rec.passed:
            merged.append(
                rec.model_copy(
                    update={
                        "error_category": ov.error_category,
                        "error_subcategory": ov.error_subcategory,
                        "root_cause": ov.root_cause,
                        "fix_hypothesis": ov.fix_hypothesis or rec.fix_hypothesis,
                        "annotation_mode": ov.annotation_mode,
                        "annotator_note": ov.annotator_note,
                    }
                )
            )
        else:
            merged.append(rec)
    return merged


def write_trace_jsonl(records: Iterable[ErrorTraceRecord], path: Path) -> int:
    """Serialize sanitized ErrorTraceRecord items to deterministic UTF-8 JSONL."""
    path.parent.mkdir(parents=True, exist_ok=True)
    items = list(records)
    with path.open("w", encoding="utf-8", newline="\n") as fh:
        for rec in items:
            fh.write(json.dumps(rec.model_dump(mode="json"), ensure_ascii=False, sort_keys=True) + "\n")
    return len(items)


def load_trace_jsonl(path: Path) -> list[ErrorTraceRecord]:
    """Read and Pydantic-validate ErrorTraceRecord items from a JSONL file."""
    out: list[ErrorTraceRecord] = []
    with path.open("r", encoding="utf-8") as fh:
        for line in fh:
            s = line.strip()
            if not s:
                continue
            out.append(ErrorTraceRecord.model_validate_json(s))
    return out


def build_error_report(records: Iterable[ErrorTraceRecord]) -> ErrorReport:
    """Aggregate trace records into a deterministic, reproducible error analysis report."""
    items = sorted(records, key=lambda r: (r.model, r.config, r.split, r.sample_id))
    total = len(items)
    passed_items = [r for r in items if r.passed]
    failed_items = [r for r in items if not r.passed]
    sql_items = [r for r in items if r.expected_action == "execute_sql"]
    sql_passed = [r for r in sql_items if r.strict_ex_passed]
    sql_valid = [r for r in sql_items if r.valid_sql]

    # 1. Counts & rates by 12 taxonomy categories
    by_err: dict[str, dict[str, Any]] = {}
    for cat in ERROR_TAXONOMY:
        cat_recs = [r for r in failed_items if r.error_category == cat]
        fams = sorted({r.query_family for r in cat_recs if r.query_family})
        subs = Counter(r.error_subcategory or "unspecified" for r in cat_recs)
        by_err[cat] = {
            "count": len(cat_recs),
            "share_of_errors_pct": round(100.0 * len(cat_recs) / len(failed_items), 2) if failed_items else 0.0,
            "rate_of_total_pct": round(100.0 * len(cat_recs) / total, 2) if total else 0.0,
            "affected_families": len(fams),
            "subcategories": dict(sorted(subs.items(), key=lambda kv: (-kv[1], kv[0]))),
            "sample_ids": [r.sample_id for r in cat_recs],
        }

    # 2. Error rates by model + config
    mc_groups: dict[str, list[ErrorTraceRecord]] = defaultdict(list)
    for r in items:
        mc_groups[f"{r.model} :: {r.config}"].append(r)
    by_mc: dict[str, dict[str, Any]] = {}
    for key in sorted(mc_groups):
        grp = mc_groups[key]
        g_fail = [r for r in grp if not r.passed]
        g_sql = [r for r in grp if r.expected_action == "execute_sql"]
        g_ex = [r for r in g_sql if r.strict_ex_passed]
        g_val = [r for r in g_sql if r.valid_sql]
        by_mc[key] = {
            "total": len(grp),
            "failed": len(g_fail),
            "error_rate_pct": round(100.0 * len(g_fail) / len(grp), 2) if grp else 0.0,
            "strict_ex_pct": round(100.0 * len(g_ex) / len(g_sql), 2) if g_sql else 0.0,
            "valid_sql_pct": round(100.0 * len(g_val) / len(g_sql), 2) if g_sql else 0.0,
            "top_errors": dict(
                sorted(
                    Counter(r.error_category for r in g_fail if r.error_category).items(),
                    key=lambda kv: (-kv[1], kv[0]),
                )
            ),
        }

    # 3. Error rates by question category & difficulty
    by_qcat: dict[str, dict[str, Any]] = {}
    for qcat in sorted({r.category for r in items}):
        grp = [r for r in items if r.category == qcat]
        g_fail = [r for r in grp if not r.passed]
        by_qcat[qcat] = {
            "total": len(grp),
            "failed": len(g_fail),
            "error_rate_pct": round(100.0 * len(g_fail) / len(grp), 2) if grp else 0.0,
            "error_breakdown": dict(
                sorted(
                    Counter(r.error_category for r in g_fail if r.error_category).items(),
                    key=lambda kv: (-kv[1], kv[0]),
                )
            ),
        }

    by_diff: dict[str, dict[str, Any]] = {}
    for diff in sorted({r.difficulty for r in items}):
        grp = [r for r in items if r.difficulty == diff]
        g_fail = [r for r in grp if not r.passed]
        by_diff[diff] = {
            "total": len(grp),
            "failed": len(g_fail),
            "error_rate_pct": round(100.0 * len(g_fail) / len(grp), 2) if grp else 0.0,
        }

    # 4. Recurring error patterns grouped by (error_category, error_subcategory)
    pat_groups: dict[tuple[str, str], list[ErrorTraceRecord]] = defaultdict(list)
    for r in failed_items:
        pat_groups[(str(r.error_category), str(r.error_subcategory or "unspecified"))].append(r)
    recurring = []
    for (ecat, esub), grp in sorted(pat_groups.items(), key=lambda kv: (-len(kv[1]), kv[0][0], kv[0][1])):
        fams = sorted({r.query_family for r in grp if r.query_family})
        recurring.append(
            {
                "error_category": ecat,
                "error_subcategory": esub,
                "count": len(grp),
                "affected_families": len(fams),
                "sample_ids": [r.sample_id for r in grp],
                "example_root_cause": grp[0].root_cause,
                "fix_hypothesis": grp[0].fix_hypothesis,
            }
        )

    # 5. Priority ranking (frequency + breadth across query families + remediation weight)
    priority: list[dict[str, Any]] = []
    for cat in ERROR_TAXONOMY:
        info = by_err[cat]
        if info["count"] == 0:
            continue
        meta = _CATEGORY_PRIORITY_META[cat]
        breadth_bonus = 1.0 + 0.1 * info["affected_families"]
        score = round(info["count"] * breadth_bonus * meta["weight"], 2)
        priority.append(
            {
                "error_category": cat,
                "count": info["count"],
                "share_of_errors_pct": info["share_of_errors_pct"],
                "affected_families": info["affected_families"],
                "estimated_difficulty": meta["difficulty"],
                "regression_risk": meta["regression_risk"],
                "priority_score": score,
                "top_subcategories": list(info["subcategories"].keys())[:3],
            }
        )
    priority.sort(key=lambda x: (-x["priority_score"], -x["count"], x["error_category"]))

    report = ErrorReport(
        splits_analyzed=sorted({r.split for r in items}),
        models_analyzed=sorted({r.model for r in items}),
        configs_analyzed=sorted({r.config for r in items}),
        total_samples=total,
        total_passed=len(passed_items),
        total_failed=len(failed_items),
        overall_accuracy_pct=round(100.0 * len(passed_items) / total, 2) if total else 0.0,
        sql_total=len(sql_items),
        strict_ex_passed=len(sql_passed),
        strict_ex_pct=round(100.0 * len(sql_passed) / len(sql_items), 2) if sql_items else 0.0,
        valid_sql_pct=round(100.0 * len(sql_valid) / len(sql_items), 2) if sql_items else 0.0,
        exec_safety_violations=sum(1 for r in items if r.exec_safety_violation),
        by_error_category=by_err,
        by_model_config=by_mc,
        by_question_category=by_qcat,
        by_difficulty=by_diff,
        recurring_patterns=recurring,
        priority_ranking=priority,
    )
    payload_for_hash = json.dumps(report.model_dump(mode="json", exclude={"deterministic_digest"}), sort_keys=True, ensure_ascii=False)
    digest = hashlib.sha256(payload_for_hash.encode("utf-8")).hexdigest().upper()
    return report.model_copy(update={"deterministic_digest": digest})


def render_error_report_markdown(report: ErrorReport, *, title: str = "VN-Text2SQL v2 Error Analysis Report") -> str:
    """Render a deterministic Markdown report from an ErrorReport."""
    lines = [
        f"# {title}",
        "",
        f"- **Splits:** `{', '.join(report.splits_analyzed)}`",
        f"- **Models:** `{', '.join(report.models_analyzed)}`",
        f"- **Configs:** `{', '.join(report.configs_analyzed)}`",
        f"- **Overall:** `{report.total_passed}/{report.total_samples}` (`{report.overall_accuracy_pct:.2f}%`, `{report.total_failed}` lỗi)",
        f"- **Strict EX (SQL):** `{report.strict_ex_passed}/{report.sql_total}` (`{report.strict_ex_pct:.2f}%`) · **Valid SQL:** `{report.valid_sql_pct:.2f}%` · **Exec Safety Violations:** `{report.exec_safety_violations}`",
        f"- **Deterministic Digest (SHA-256):** `{report.deterministic_digest}`",
        "",
        "## 1. Phân bố Lỗi theo 12 Nhóm Taxonomy",
        "",
        "| Nhóm lỗi | Số lỗi | Tỷ trọng lỗi (%) | Tỷ lệ trên toàn tập (%) | Số họ câu hỏi | Tiểu nhóm nổi bật |",
        "|---|---:|---:|---:|---:|---|",
    ]
    for cat in ERROR_TAXONOMY:
        info = report.by_error_category[cat]
        subs = ", ".join(f"`{k}` ({v})" for k, v in list(info["subcategories"].items())[:3]) or "—"
        lines.append(
            f"| `{cat}` | {info['count']} | {info['share_of_errors_pct']:.2f}% | {info['rate_of_total_pct']:.2f}% | {info['affected_families']} | {subs} |"
        )

    lines.extend(
        [
            "",
            "## 2. Tỷ lệ Lỗi theo Model & Cấu hình",
            "",
            "| Model :: Config | Tổng | Lỗi | Tỷ lệ lỗi (%) | Strict EX (%) | Valid SQL (%) | Top nhóm lỗi |",
            "|---|---:|---:|---:|---:|---:|---|",
        ]
    )
    for key, info in report.by_model_config.items():
        top_e = ", ".join(f"`{k}`:{v}" for k, v in list(info["top_errors"].items())[:4]) or "—"
        lines.append(
            f"| `{key}` | {info['total']} | {info['failed']} | {info['error_rate_pct']:.2f}% | {info['strict_ex_pct']:.2f}% | {info['valid_sql_pct']:.2f}% | {top_e} |"
        )

    lines.extend(
        [
            "",
            "## 3. Tỷ lệ Lỗi theo Loại Câu hỏi",
            "",
            "| Loại câu hỏi | Tổng | Lỗi | Tỷ lệ lỗi (%) | Phân rã nhóm lỗi |",
            "|---|---:|---:|---:|---|",
        ]
    )
    for qcat, info in report.by_question_category.items():
        brk = ", ".join(f"`{k}`:{v}" for k, v in info["error_breakdown"].items()) or "—"
        lines.append(f"| `{qcat}` | {info['total']} | {info['failed']} | {info['error_rate_pct']:.2f}% | {brk} |")

    lines.extend(
        [
            "",
            "## 4. Top Nguyên nhân Cần Ưu tiên Khắc phục",
            "",
            "| Hạng | Nhóm lỗi | Số lỗi | Họ câu hỏi | Độ khó | Rủi ro regression | Điểm ưu tiên | Tiểu nhóm chính |",
            "|---:|---|---:|---:|---|---|---:|---|",
        ]
    )
    for idx, item in enumerate(report.priority_ranking[:8], start=1):
        subs = ", ".join(f"`{s}`" for s in item["top_subcategories"]) or "—"
        lines.append(
            f"| {idx} | `{item['error_category']}` | {item['count']} | {item['affected_families']} | {item['estimated_difficulty']} | {item['regression_risk']} | {item['priority_score']:.2f} | {subs} |"
        )

    lines.extend(
        [
            "",
            "## 5. Các Cụm Lỗi Lặp lại (Recurring Patterns)",
            "",
            "| Nhóm lỗi | Tiểu nhóm | Số lần | Họ câu hỏi | Mã mẫu (tối đa 6) | Giả thuyết khắc phục |",
            "|---|---|---:|---:|---|---|",
        ]
    )
    for pat in report.recurring_patterns[:15]:
        sids = ", ".join(f"`{s}`" for s in pat["sample_ids"][:6])
        if len(pat["sample_ids"]) > 6:
            sids += f" (+{len(pat['sample_ids']) - 6})"
        lines.append(
            f"| `{pat['error_category']}` | `{pat['error_subcategory']}` | {pat['count']} | {pat['affected_families']} | {sids} | {pat['fix_hypothesis']} |"
        )

    lines.append("")
    return "\n".join(lines)
