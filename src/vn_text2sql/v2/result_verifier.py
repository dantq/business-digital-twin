"""Task 4: Result Verifier, Empty-Result Checker, and Non-Leaking Confidence Estimator.

Core guarantee:
- NEVER flags a query as invalid or triggers repair merely because `row_count == 0`.
- Cleanly distinguishes:
  1. Valid empty result (0 rows, filters match QueryPlanV2)
  2. Valid zero-sum / NULL aggregate (1 row with 0 or NULL values)
  3. Suspicious empty result ONLY when Plan-SQL Consistency proves a filter/time bound contradicted the plan
  4. Post-execution anomalies (degenerate COUNT, unaggregated duplicate entities, fan-out)
"""

from __future__ import annotations

import re
from typing import Any

import sqlglot
from sqlglot import exp

from ..ast_guard import validate_execution_sanity
from ..executor import ExecutionResult
from ..schema_catalog import SchemaCatalog
from .contracts import QueryPlanV2, RetrievalContextV2, VerificationResultV2
from .fanout_guard import detect_fanout_traps
from .plan_sql_consistency import check_plan_sql_consistency

_ISO_DATE_LIT_RE = re.compile(r"\b(\d{4}-\d{2}-\d{2})\b")


def _fmt_iso_vi(iso_str: str | None, fallback: str) -> str:
    s = str(iso_str or "").strip()[:10]
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", s):
        y, m, d = s.split("-")
        return f"{d}/{m}/{y}"
    return fallback


def _out_of_coverage_note_vi(
    sql: str,
    plan: QueryPlanV2 | None,
    catalog: SchemaCatalog,
) -> str:
    """Return a Vietnamese data-coverage note when a valid empty query filters outside [start_date, as_of]."""
    start_iso = str(catalog.start_date or "2022-01-01").strip()[:10]
    as_of_iso = str(catalog.as_of or "2026-12-16").strip()[:10]
    if not (re.fullmatch(r"\d{4}-\d{2}-\d{2}", start_iso) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", as_of_iso)):
        return ""

    is_before_start = False
    is_after_as_of = False

    if plan is not None and plan.time_filter is not None:
        tf = plan.time_filter
        if tf.start_date and tf.start_date > as_of_iso:
            is_after_as_of = True
        if tf.end_date_exclusive and tf.end_date_exclusive <= start_iso:
            is_before_start = True
        elif tf.start_date and not tf.end_date_exclusive and tf.start_date < start_iso and tf.kind == "date":
            is_before_start = True

    if not (is_before_start or is_after_as_of):
        dates = _ISO_DATE_LIT_RE.findall(sql or "")
        if dates:
            if all(d > as_of_iso for d in dates):
                is_after_as_of = True
            elif all(d <= start_iso for d in dates) and any(d < start_iso for d in dates):
                is_before_start = True

    if not (is_before_start or is_after_as_of):
        return ""

    start_vi = _fmt_iso_vi(start_iso, "01/01/2022")
    as_of_vi = _fmt_iso_vi(as_of_iso, "16/12/2026")
    if is_after_as_of:
        return (
            f" Lưu ý: dữ liệu trong cơ sở dữ liệu hiện chỉ được ghi nhận từ {start_vi} đến {as_of_vi} "
            "(chưa phát sinh dữ liệu sau ngày chốt)."
        )
    return (
        f" Lưu ý: dữ liệu trong cơ sở dữ liệu hiện chỉ được ghi nhận từ {start_vi} đến {as_of_vi} "
        "(không có dữ liệu trước ngày bắt đầu)."
    )


def _is_aggregate_query(sql: str, dialect: str = "postgres") -> bool:
    try:
        tree = sqlglot.parse_one(sql.strip().rstrip(";"), read=dialect)
    except sqlglot.errors.SqlglotError:
        return False
    return any(True for _ in tree.find_all((exp.Sum, exp.Avg, exp.Count, exp.Min, exp.Max)))


class ResultVerifierV2:
    """Deterministic post-execution verifier and non-leaking confidence estimator."""

    def __init__(self, catalog: SchemaCatalog) -> None:
        self.catalog = catalog
        self._col_to_tbls: dict[str, set[str]] = {}
        for tbl_name, spec in catalog.tables.items():
            for c in spec.column_names():
                self._col_to_tbls.setdefault(c.lower(), set()).add(tbl_name.lower())

    def verify(
        self,
        *,
        question_vi: str,
        sql: str,
        exec_res: ExecutionResult,
        plan: QueryPlanV2 | None = None,
        context: RetrievalContextV2 | None = None,
        repair_attempts: int = 0,
    ) -> VerificationResultV2:
        """Verify execution outcome without ever doing blind empty-result rewriting."""
        checks: dict[str, bool] = {
            "executed_ok": bool(exec_res.ok),
            "no_fanout_trap": True,
            "plan_consistent": True,
            "sanity_ok": True,
            "filter_grounded_for_empty": True,
        }
        issues: list[str] = []

        if not exec_res.ok:
            return VerificationResultV2(
                valid=False,
                outcome_kind="execution_failed",
                strict_checks=checks,
                issues=[f"SQL execution failed ({exec_res.error_category}): {exec_res.error_message}"],
                should_repair=exec_res.error_category not in {"permission_denied", "timeout"},
                should_clarify=False,
                confidence=0.10,
                explanation_vi=f"Truy vấn thực thi thất bại ({exec_res.error_category}).",
            )

        # 1. Fan-out trap double-check
        fan_issues = detect_fanout_traps(sql, dialect=self.catalog.dialect, column_to_tables=self._col_to_tbls)
        if fan_issues:
            checks["no_fanout_trap"] = False
            issues.extend(f.message_vi for f in fan_issues)

        # 2. Plan-SQL consistency check
        cons_errors: list[str] = []
        filter_or_time_mismatch = False
        if plan is not None:
            cons = check_plan_sql_consistency(
                plan, sql, self.catalog, dialect=self.catalog.dialect, check_fanout=False
            )
            if not cons.consistent:
                checks["plan_consistent"] = False
                for iss in cons.issues:
                    if iss.severity == "error":
                        cons_errors.append(iss.message_vi)
                        if iss.repair_type in {"filter", "temporal"}:
                            filter_or_time_mismatch = True
                issues.extend(cons_errors)

        # 3. Empty-result & NULL/Zero-aggregate discrimination (NEVER blind-repair valid 0 rows!)
        if exec_res.row_count == 0:
            if filter_or_time_mismatch:
                checks["filter_grounded_for_empty"] = False
                return VerificationResultV2(
                    valid=False,
                    outcome_kind="suspicious_empty_filter_mismatch",
                    strict_checks=checks,
                    issues=issues,
                    should_repair=True,
                    should_clarify=False,
                    confidence=0.25,
                    explanation_vi=(
                        "Truy vấn trả về 0 dòng kèm sai lệch điều kiện lọc/thời gian so với kế hoạch truy vấn; "
                        "cần kiểm tra lại điều kiện WHERE theo Query Plan."
                    ),
                )
            # Valid empty result: filters are consistent with plan -> DO NOT REPAIR!
            conf = self._estimate_confidence(checks=checks, repair_attempts=repair_attempts, context=context, is_empty=True)
            scope_note = _out_of_coverage_note_vi(sql, plan, self.catalog)
            return VerificationResultV2(
                valid=True,
                outcome_kind="valid_empty_no_rows",
                strict_checks=checks,
                issues=[],
                should_repair=False,
                should_clarify=False,
                confidence=conf,
                explanation_vi=(
                    "Truy vấn hợp lệ và khớp điều kiện lọc, nhưng không có bản ghi nào thỏa mãn trong cơ sở dữ liệu (0 dòng)."
                    + scope_note
                ),
            )

        # 4. Single-row NULL or 0 aggregate discrimination
        if exec_res.row_count == 1 and exec_res.rows and _is_aggregate_query(sql, dialect=self.catalog.dialect):
            vals = list(exec_res.rows[0].values())
            all_null = all(v is None for v in vals)
            all_zero_or_null = all(v is None or (isinstance(v, (int, float)) and not isinstance(v, bool) and v == 0) for v in vals)
            if all_null or all_zero_or_null:
                if filter_or_time_mismatch:
                    checks["filter_grounded_for_empty"] = False
                    return VerificationResultV2(
                        valid=False,
                        outcome_kind="suspicious_empty_filter_mismatch",
                        strict_checks=checks,
                        issues=issues,
                        should_repair=True,
                        should_clarify=False,
                        confidence=0.25,
                        explanation_vi="Kết quả tổng hợp bằng NULL/0 kèm sai lệch điều kiện lọc so với kế hoạch truy vấn.",
                    )
                scope_note = _out_of_coverage_note_vi(sql, plan, self.catalog)
                expl = (
                    "Không có bản ghi thỏa mãn điều kiện lọc nên hàm tổng hợp trả về NULL."
                    if all_null
                    else "Truy vấn tổng hợp hợp lệ và trả về giá trị bằng 0 (không có phát sinh hoặc tổng triệt tiêu bằng 0)."
                ) + scope_note
                conf = self._estimate_confidence(checks=checks, repair_attempts=repair_attempts, context=context, is_empty=True)
                return VerificationResultV2(
                    valid=True,
                    outcome_kind="valid_zero_or_null_aggregate",
                    strict_checks=checks,
                    issues=[],
                    should_repair=False,
                    should_clarify=False,
                    confidence=conf,
                    explanation_vi=expl,
                )

        # 5. Post-execution sanity checks on non-empty results (degenerate count, duplicate unaggregated entities)
        sanity = validate_execution_sanity(sql, question_vi, exec_res.rows, exec_res.columns, self.catalog)
        if not sanity.valid:
            checks["sanity_ok"] = False
            issues.append(sanity.error_message or f"Execution sanity failed: {sanity.error_category}")

        if not checks["no_fanout_trap"] or not checks["sanity_ok"] or not checks["plan_consistent"]:
            conf = self._estimate_confidence(checks=checks, repair_attempts=repair_attempts, context=context, is_empty=False)
            return VerificationResultV2(
                valid=False,
                outcome_kind="suspicious_result_anomaly",
                strict_checks=checks,
                issues=issues,
                should_repair=True,
                should_clarify=False,
                confidence=conf,
                explanation_vi="; ".join(issues[:3]),
            )

        conf = self._estimate_confidence(checks=checks, repair_attempts=repair_attempts, context=context, is_empty=False)
        return VerificationResultV2(
            valid=True,
            outcome_kind="valid_non_empty",
            strict_checks=checks,
            issues=[],
            should_repair=False,
            should_clarify=False,
            confidence=conf,
            explanation_vi=f"Đã xác minh kết quả hợp lệ ({exec_res.row_count} dòng).",
        )

    def _estimate_confidence(
        self,
        *,
        checks: dict[str, bool],
        repair_attempts: int,
        context: RetrievalContextV2 | None,
        is_empty: bool,
    ) -> float:
        """Non-leaking confidence score calibrated strictly from runtime signals (no gold SQL access)."""
        score = 0.85
        if not checks.get("executed_ok", False):
            score -= 0.65
        if not checks.get("no_fanout_trap", True):
            score -= 0.35
        if not checks.get("plan_consistent", True):
            score -= 0.25
        if not checks.get("sanity_ok", True):
            score -= 0.25
        score -= 0.10 * min(3, max(0, repair_attempts))
        if context is not None and context.business_concepts:
            score += 0.05
        if context is not None and context.join_paths and any(jp.has_fanout_risk for jp in context.join_paths):
            score -= 0.05
        if is_empty:
            score -= 0.03
        return round(max(0.05, min(0.99, score)), 4)
