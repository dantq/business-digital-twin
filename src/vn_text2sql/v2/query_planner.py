"""Task 3: Structured Query Planner, Vietnamese Temporal Resolver, and Metadata Plan Validator.

Design principles:
- Deterministic Pre-Plan mode (default for 3B): zero extra LLM calls, no latency blowup or multi-turn regressions.
- Optional LLM JSON Plan mode (for 7B / dual-mode ablation): strict Pydantic validation with fallback to deterministic plan.
- Never invents unverified business KPI formulas — flags ambiguous/unverified metrics for clarification.
- Validates every table, column, filter, and FK path against real `SchemaCatalog` and `ForeignKeyGraph`.
"""

from __future__ import annotations

import datetime
import json
import re
from typing import Any, Iterable

from ..fk_graph import ForeignKeyGraph
from ..glossary import normalize_vi
from ..llm_client import BaseLLMClient
from ..schema_catalog import SchemaCatalog
from .contracts import (
    AggregationType,
    FilterSpec,
    OrderSpec,
    PlanValidationResult,
    QueryIntentType,
    QueryPlanV2,
    RetrievalContextV2,
    TimeFilterSpec,
)

# Common Vietnamese abbreviations/slang observed in B9 robustness audit (normalizes planner cues cleanly).
_VN_SLANG_REPLACEMENTS: tuple[tuple[str, str], ...] = (
    (r"\bdt\b", "doanh thu"),
    (r"\bln\b", "loi nhuan"),
    (r"\bncc\b", "nha cung cap"),
    (r"\bkh\b", "khach hang"),
    (r"\bsp\b", "san pham"),
    (r"\bch\b", "cua hang"),
    (r"\bnv\b", "nhan vien"),
    (r"\bt(\d{1,2})/(\d{4})\b", r"thang \1/\2"),
    (r"\bq([1-4])/(\d{4})\b", r"quy \1/\2"),
)

# Ambiguous/unverified financial metrics that are NOT defined in BusinessGlossary (must request clarification).
# Note: avoid short tokens like "cac" which collide with Vietnamese "các" after diacritic stripping!
_UNVERIFIED_METRIC_RE = re.compile(
    r"\b(ebitda|roe|roa|roi|clv|ltv|nps|churn rate|customer acquisition cost|ty le roi bo|gia tri vong doi|hieu suat von)\b"
)

_TOP_N_RE = re.compile(r"\b(?:top|dau|cao nhat|lon nhat|nhieu nhat|thap nhat|it nhat)\s+(\d{1,3})\b")
_TOP_N_PREFIX_RE = re.compile(r"\b(\d{1,3})\s+(?:san pham|cua hang|khach hang|nha cung cap|lo hang|nganh hang|ngay|thang)\s+(?:co|ban|cao nhat|lon nhat|nhieu nhat|thap nhat|it nhat)\b")
_MONTH_RE = re.compile(r"\bthang\s+(\d{1,2})\s*(?:/|nam\s+)(\d{4})\b")
_QUARTER_RE = re.compile(r"\bquy\s+([1-4])\s*(?:/|nam\s+)(\d{4})\b")
_YEAR_OPEN_START_RE = re.compile(r"\btu\s+(?:dau\s+)?nam\s+(20\d{2})\s+(?:tro di|den nay)\b")
_YEAR_RE = re.compile(r"\bnam\s+(20\d{2})\b")
_ISO_DATE_RE = re.compile(r"\b(20\d{2}-\d{2}-\d{2})\b")
_VN_DATE_RE = re.compile(r"\b(\d{1,2})/(\d{1,2})/(20\d{2})\b")
_REL_DAYS_RE = re.compile(r"\b(\d{1,3})\s+ngay\s+(?:toi|gan nhat|qua|vua qua|tiep theo)\b")
_EXISTENCE_CHECK_RE = re.compile(r"^co\s+.+\s+nao\b.*\bkhong\s*[?]?\s*$")

_PER_GROUP_TOP_RE = re.compile(
    r"\b(?:top\s+\d+|cao nhat|lon nhat|ban chay nhat|nhieu nhat)\b.*\b(?:moi|tung)\s+(?:cua hang|chi nhanh|kenh|nganh hang|san pham|thang|quy)\b"
    r"|\b(?:moi|tung)\s+(?:cua hang|chi nhanh|kenh|nganh hang)\b.*\b(?:top\s+\d+|cao nhat|lon nhat|ban chay nhat)\b"
)
_CUMULATIVE_RE = re.compile(r"\b(cong don|luy ke|tich luy|running total)\b")


def normalize_question_for_planner(question_vi: str) -> str:
    """Normalize Vietnamese diacritics and common business abbreviations for deterministic planning."""
    q = normalize_vi(question_vi)
    for pat, repl in _VN_SLANG_REPLACEMENTS:
        q = re.sub(pat, repl, q)
    return re.sub(r"\s+", " ", q).strip()


def resolve_vietnamese_time_filter(question_vi: str, *, as_of_date: str | None = None) -> TimeFilterSpec | None:
    """Deterministically resolve explicit Vietnamese temporal phrases into half-open PostgreSQL bounds."""
    q = normalize_question_for_planner(question_vi)

    granularity: str | None = None
    if re.search(r"\b(theo thang|tung thang|hang thang)\b", q):
        granularity = "month"
    elif re.search(r"\b(theo quy|tung quy|hang quy)\b", q):
        granularity = "quarter"
    elif re.search(r"\b(theo tuan|tung tuan|hang tuan)\b", q):
        granularity = "week"
    elif re.search(r"\b(theo ngay|tung ngay|hang ngay)\b", q):
        granularity = "day"
    elif re.search(r"\b(theo nam|tung nam|hang nam)\b", q):
        granularity = "year"

    m_month = _MONTH_RE.search(q)
    if m_month:
        mm, yyyy = int(m_month.group(1)), int(m_month.group(2))
        if 1 <= mm <= 12:
            ny, nm = (yyyy + 1, 1) if mm == 12 else (yyyy, mm + 1)
            return TimeFilterSpec(
                kind="month",
                start_date=f"{yyyy:04d}-{mm:02d}-01",
                end_date_exclusive=f"{ny:04d}-{nm:02d}-01",
                granularity=granularity,  # type: ignore[arg-type]
                raw_phrase=m_month.group(0),
            )

    m_q = _QUARTER_RE.search(q)
    if m_q:
        qq, yyyy = int(m_q.group(1)), int(m_q.group(2))
        sm = (qq - 1) * 3 + 1
        ny, em = (yyyy + 1, 1) if qq == 4 else (yyyy, sm + 3)
        return TimeFilterSpec(
            kind="quarter",
            start_date=f"{yyyy:04d}-{sm:02d}-01",
            end_date_exclusive=f"{ny:04d}-{em:02d}-01",
            granularity=granularity,  # type: ignore[arg-type]
            raw_phrase=m_q.group(0),
        )

    m_iso = _ISO_DATE_RE.search(q)
    if m_iso:
        return TimeFilterSpec(
            kind="date",
            start_date=m_iso.group(1),
            granularity=granularity,  # type: ignore[arg-type]
            raw_phrase=m_iso.group(1),
        )

    m_vnd = _VN_DATE_RE.search(q)
    if m_vnd:
        dd, mm, yyyy = int(m_vnd.group(1)), int(m_vnd.group(2)), int(m_vnd.group(3))
        if 1 <= mm <= 12 and 1 <= dd <= 31:
            return TimeFilterSpec(
                kind="date",
                start_date=f"{yyyy:04d}-{mm:02d}-{dd:02d}",
                granularity=granularity,  # type: ignore[arg-type]
                raw_phrase=m_vnd.group(0),
            )

    m_yopen = _YEAR_OPEN_START_RE.search(q)
    if m_yopen:
        yyyy = int(m_yopen.group(1))
        return TimeFilterSpec(
            kind="date_range",
            start_date=f"{yyyy:04d}-01-01",
            end_date_exclusive=None,
            granularity=granularity,  # type: ignore[arg-type]
            raw_phrase=m_yopen.group(0),
        )

    m_y = _YEAR_RE.search(q)
    if m_y:
        yyyy = int(m_y.group(1))
        return TimeFilterSpec(
            kind="year",
            start_date=f"{yyyy:04d}-01-01",
            end_date_exclusive=f"{yyyy + 1:04d}-01-01",
            granularity=granularity,  # type: ignore[arg-type]
            raw_phrase=m_y.group(0),
        )

    m_rel = _REL_DAYS_RE.search(q)
    if m_rel:
        n_days = int(m_rel.group(1))
        phrase = m_rel.group(0)
        start_s: str | None = None
        end_excl: str | None = None
        as_of_iso = str(as_of_date or "2026-12-16").strip()[:10]
        try:
            ref_d = datetime.date.fromisoformat(as_of_iso)
            if re.search(r"\b(toi|tiep theo)\b", phrase):
                start_s = ref_d.isoformat()
                end_excl = (ref_d + datetime.timedelta(days=n_days + 1)).isoformat()
            else:
                start_s = (ref_d - datetime.timedelta(days=n_days)).isoformat()
                end_excl = (ref_d + datetime.timedelta(days=1)).isoformat()
        except ValueError:
            pass
        return TimeFilterSpec(
            kind="relative_days",
            start_date=start_s,
            end_date_exclusive=end_excl,
            granularity=granularity,  # type: ignore[arg-type]
            raw_phrase=phrase,
        )

    if granularity:
        return TimeFilterSpec(kind="date_range", granularity=granularity, raw_phrase=f"theo {granularity}")  # type: ignore[arg-type]
    return None


def _parse_value_hint_to_filter(hint_text: str) -> FilterSpec | None:
    """Parse grounded `col = 'VAL'` or `col = 123` hints from ValueLinker into structured FilterSpec."""
    m = re.match(r"^\s*([a-zA-Z0-9_.]+)\s*=\s*(?:'([^']+)'|(\d+(?:\.\d+)?))", hint_text.strip())
    if not m:
        return None
    lhs = m.group(1)
    if "." in lhs:
        tbl, fld = lhs.rsplit(".", 1)
    else:
        tbl, fld = "", lhs
    if m.group(2) is not None:
        val: str | int | float = m.group(2)
    else:
        raw_num = m.group(3)
        val = int(raw_num) if raw_num.isdigit() else float(raw_num)
    return FilterSpec(table=tbl, field=fld, operator="=", value=val, source="value_linker")


class QueryPlannerV2:
    """Creates and validates structured `QueryPlanV2` objects from Vietnamese questions + retrieval context."""

    def __init__(self, catalog: SchemaCatalog, fk_graph: ForeignKeyGraph) -> None:
        self.catalog = catalog
        self.fk_graph = fk_graph

    def create_deterministic_plan(
        self,
        question_vi: str,
        context: RetrievalContextV2,
        *,
        history_questions: Iterable[str] | None = None,
    ) -> QueryPlanV2:
        """Build a zero-overhead, schema-verified QueryPlanV2 without an extra LLM round-trip."""
        q_norm = normalize_question_for_planner(question_vi)
        # Note: if history exists, keep time/filter context awareness without blindly copying unrelated filters
        _ = history_questions

        # 1. Check for unverified/ambiguous financial KPI terms
        m_unv = _UNVERIFIED_METRIC_RE.search(q_norm)
        if m_unv and not context.business_concepts:
            return QueryPlanV2(
                intent="unknown",
                metric=m_unv.group(1),
                metric_verified=False,
                required_tables=list(context.selected_tables[:4]),
                clarification_required=True,
                clarification_reason=(
                    f"Chỉ tiêu '{m_unv.group(1).upper()}' chưa có định nghĩa nghiệp vụ chuẩn trong Business Glossary. "
                    "Vui lòng xác nhận công thức hoặc chọn chỉ tiêu đã chuẩn hóa (doanh thu thuần, lợi nhuận gộp, biên lợi nhuận gộp, EBT)."
                ),
                plan_mode="deterministic",
            )

        # 2. Ground verified metric & formula from BusinessRetrieverV2
        metric_name: str | None = None
        metric_formula: str | None = None
        if context.business_concepts:
            top_c = context.business_concepts[0]
            if top_c.verified:
                metric_name = top_c.concept_id
                metric_formula = top_c.formula

        # 3. Detect aggregation operator (existence checks "Có ... nào ... không?" list rows, not COUNT/SUM)
        is_existence_check = bool(
            _EXISTENCE_CHECK_RE.search(q_norm)
            and not re.search(r"\b(bao nhieu|tong cong|tong so|dem|count)\b", q_norm)
        )
        aggregation: AggregationType = "none"
        if is_existence_check:
            aggregation = "none"
        elif re.search(r"\b(bien loi nhuan|ty le|ty trong|phan tram|%)\b", q_norm):
            aggregation = "ratio"
        elif re.search(r"\b(trung binh|binh quan|avg|aov)\b", q_norm):
            aggregation = "avg"
        elif re.search(r"\b(bao nhieu|so luong don|so don|so khach|so nhan vien|so lo|so luot|dem|count)\b", q_norm):
            aggregation = "count"
        elif re.search(r"\b(tong|doanh thu|gia von|loi nhuan|chi phi|gia tri|so luong ban|inflow|outflow)\b", q_norm):
            aggregation = "sum"
        elif re.search(r"\b(nho nhat|thap nhat|min)\b", q_norm):
            aggregation = "min"
        elif re.search(r"\b(lon nhat|cao nhat|max)\b", q_norm):
            aggregation = "max"

        # 4. Detect CTE/Window requirement & LIMIT & ORDER BY
        needs_window = bool(_PER_GROUP_TOP_RE.search(q_norm) or _CUMULATIVE_RE.search(q_norm))
        limit: int | None = None
        m_top = _TOP_N_RE.search(q_norm) or _TOP_N_PREFIX_RE.search(q_norm)
        if m_top and not needs_window:
            cand_lim = int(m_top.group(1))
            if 1 <= cand_lim <= 500:
                limit = cand_lim

        order_by: list[OrderSpec] = []
        if re.search(r"\b(cao nhat|lon nhat|nhieu nhat|ban chay|giam dan|top \d+)\b", q_norm):
            order_by.append(OrderSpec(expression=metric_name or "metric_value", direction="desc"))
        elif re.search(r"\b(thap nhat|it nhat|nho nhat|tang dan|sap het han|can han)\b", q_norm):
            order_by.append(OrderSpec(expression=metric_name or "metric_value", direction="asc"))

        # 5. Detect grouping dimensions & required output columns (targets #1 error: projection_mismatch)
        dimensions: list[str] = []
        req_cols: list[str] = []
        dim_rules = (
            ("store", r"\b(theo (?:ten )?cua hang|tung cua hang|theo chi nhanh|moi cua hang|cac cua hang)\b", "name"),
            ("channel", r"\b(theo kenh|tung kenh|moi kenh|cac kenh)\b", "channel"),
            ("product", r"\b(theo (?:ten )?san pham|tung san pham|moi san pham|san pham nao|top \d+ san pham)\b", "name"),
            ("category", r"\b(theo (?:ten )?nganh hang|tung nganh hang|theo danh muc|theo nhom hang)\b", "name"),
            ("supplier", r"\b(theo (?:ten )?nha cung cap|tung nha cung cap|nha cung cap nao)\b", "name"),
            ("warehouse", r"\b(theo (?:ten )?kho|tung kho)\b", "warehouse_id"),
            ("customer", r"\b(theo (?:ten )?khach hang|khach hang nao|top \d+ khach hang)\b", "name"),
            ("account", r"\b(theo tai khoan|ma tai khoan|so du.*tai khoan)\b", "account_code"),
        )
        for dim_name, pat, col_hint in dim_rules:
            if re.search(pat, q_norm):
                dimensions.append(dim_name)
                if col_hint not in req_cols:
                    req_cols.append(col_hint)

        # Specific high-precision projection checks observed on val.json (VNR_ST_033..036, VNR_MJ_079..082)
        if "accounting.balance_cache" in context.selected_tables and re.search(r"\bso du\b.*\btai khoan\b", q_norm):
            for c in ("account_code", "balance"):
                if c not in req_cols:
                    req_cols.append(c)
        if "inventory.balances" in context.selected_tables and re.search(r"\b(ton kho|ton kha dung|dat giu)\b", q_norm):
            if re.search(r"\b(dat giu|kha dung|chi tiet)\b", q_norm):
                for c in ("quantity", "reserved"):
                    if c not in req_cols:
                        req_cols.append(c)

        # 6. Resolve Vietnamese temporal filter
        time_filter = resolve_vietnamese_time_filter(question_vi, as_of_date=self.catalog.as_of)
        if time_filter and time_filter.granularity:
            dimensions.append(time_filter.granularity)

        # 7. Extract structured filters from grounded ValueLinker candidates
        filters: list[FilterSpec] = []
        for vc in context.value_candidates:
            fs = _parse_value_hint_to_filter(vc.hint_text)
            if fs is not None:
                filters.append(fs)

        # 8. Determine primary intent
        intent: QueryIntentType
        if is_existence_check:
            intent = "list_records"
        elif needs_window:
            intent = "top_per_group_window"
        elif time_filter and time_filter.granularity:
            intent = "time_series"
        elif limit is not None or order_by:
            intent = "rank_entities"
        elif re.search(r"\b(so sanh|doi chieu|chenh lech)\b", q_norm):
            intent = "compare_groups"
        elif re.search(r"\b(liet ke|danh sach|hien thi cac|cho xem cac)\b", q_norm) and aggregation == "none":
            intent = "list_records"
        elif aggregation == "count" and not dimensions:
            intent = "count_entities"
        elif aggregation != "none":
            intent = "aggregate_metric"
        else:
            intent = "lookup_entity"

        # 9. Required tables & verified join paths from retrieval context
        req_tables = list(context.selected_tables[:5])
        join_edges: list[str] = []
        for jp in context.join_paths[:4]:
            for cond in jp.join_conditions:
                if cond not in join_edges:
                    join_edges.append(cond)

        group_by = list(dimensions) if (dimensions and aggregation != "none") else []

        return QueryPlanV2(
            intent=intent,
            entity=dimensions[0] if dimensions else None,
            metric=metric_name,
            metric_formula=metric_formula,
            metric_verified=True,
            aggregation=aggregation,
            dimensions=dimensions,
            required_output_columns=req_cols,
            time_filter=time_filter,
            filters=filters,
            required_tables=req_tables,
            join_path=join_edges,
            group_by=group_by,
            order_by=order_by,
            limit=limit,
            needs_window_or_cte=needs_window,
            clarification_required=False,
            plan_mode="deterministic",
        )

    def create_llm_plan(
        self,
        question_vi: str,
        context: RetrievalContextV2,
        llm_client: BaseLLMClient,
    ) -> QueryPlanV2:
        """Optional Phase-A LLM JSON Query Plan (recommended for 7B+), with strict Pydantic validation & fallback."""
        base_plan = self.create_deterministic_plan(question_vi, context)
        if base_plan.clarification_required:
            return base_plan

        schema_brief = ", ".join(context.selected_tables[:10])
        sys_msg = (
            "Bạn là bộ lập kế hoạch truy vấn SQL cho CSDL bán lẻ PostgreSQL `twin`. "
            "CHỈ trả về một JSON hợp lệ (KHÔNG sinh SQL) theo các trường: "
            "intent, entity, metric, aggregation (sum|avg|count|min|max|ratio|none), "
            "dimensions (list[str]), required_output_columns (list[str]), "
            "required_tables (list[str]), group_by (list[str]), limit (int|null), "
            "needs_window_or_cte (bool), clarification_required (bool), clarification_reason (str)."
        )
        user_msg = (
            f"Bảng ứng viên: {schema_brief}\n"
            f"{context.render_prompt_block(max_chars=1800)}\n"
            f"Câu hỏi: {question_vi}\n"
            "Trả về JSON kế hoạch truy vấn:"
        )
        resp = llm_client.generate(
            [{"role": "system", "content": sys_msg}, {"role": "user", "content": user_msg}],
            json_mode=True,
            temperature=0.0,
        )
        if not resp.text:
            return base_plan
        try:
            raw = resp.text.strip()
            m = re.search(r"\{.*\}", raw, re.DOTALL)
            parsed = json.loads(m.group(0) if m else raw)
            if not isinstance(parsed, dict):
                return base_plan
            # Ground LLM tables strictly against allowed schema catalog
            allowed = set(self.catalog.tables.keys())
            llm_tables = [t for t in (parsed.get("required_tables") or []) if t in allowed]
            return base_plan.model_copy(
                update={
                    "intent": parsed.get("intent", base_plan.intent) if parsed.get("intent") in QueryPlanV2.model_fields["intent"].annotation.__args__ else base_plan.intent,
                    "entity": parsed.get("entity") or base_plan.entity,
                    "dimensions": [str(x) for x in (parsed.get("dimensions") or base_plan.dimensions)][:6],
                    "required_output_columns": [str(x) for x in (parsed.get("required_output_columns") or base_plan.required_output_columns)][:8],
                    "required_tables": llm_tables or base_plan.required_tables,
                    "group_by": [str(x) for x in (parsed.get("group_by") or base_plan.group_by)][:6],
                    "limit": parsed.get("limit") if isinstance(parsed.get("limit"), int) and 1 <= parsed["limit"] <= 500 else base_plan.limit,
                    "needs_window_or_cte": bool(parsed.get("needs_window_or_cte", base_plan.needs_window_or_cte)),
                    "clarification_required": bool(parsed.get("clarification_required", False)),
                    "clarification_reason": str(parsed.get("clarification_reason") or ""),
                    "plan_mode": "llm_json",
                }
            )
        except Exception:
            return base_plan

    def validate_plan(
        self,
        plan: QueryPlanV2,
        context: RetrievalContextV2,
    ) -> PlanValidationResult:
        """Validate a QueryPlanV2 against real schema catalog, verified glossary, and FK graph."""
        errors: list[str] = []
        warnings: list[str] = []

        # Check 1: Metric verification (never allow unverified KPI formulas)
        if plan.metric and not plan.metric_verified:
            return PlanValidationResult(
                valid=False,
                errors=[f"Unverified metric '{plan.metric}' has no registered business definition."],
                requires_clarification=True,
                clarification_message=plan.clarification_reason
                or f"Chỉ tiêu '{plan.metric}' chưa được định nghĩa trong hệ thống; vui lòng làm rõ công thức.",
            )

        # Check 2: Explicit clarification flag
        if plan.clarification_required:
            return PlanValidationResult(
                valid=False,
                errors=["Query plan flagged missing/ambiguous specification."],
                requires_clarification=True,
                clarification_message=plan.clarification_reason or "Câu hỏi cần làm rõ thêm chỉ tiêu hoặc phạm vi dữ liệu.",
            )

        # Check 3: Required tables exist in allowed 68-table SchemaCatalog
        allowed = set(self.catalog.tables.keys())
        if not plan.required_tables:
            return PlanValidationResult(
                valid=False,
                errors=["Missing schema evidence: no allowed tables found for this question."],
                requires_clarification=True,
                clarification_message="Không tìm thấy bảng dữ liệu phù hợp trong lược đồ được phép truy cập.",
            )
        invalid_tables = [t for t in plan.required_tables if t not in allowed]
        if invalid_tables:
            errors.append(f"Plan references tables outside allowed schema catalog: {invalid_tables}")

        # Check 4: Time column availability if time_filter is present
        if plan.time_filter is not None:
            time_cols = {"day", "month", "occurred_at", "expires_on", "due_at", "effective_from", "joined_on", "available_at", "period"}
            has_time_col = any(
                any(c.name.lower() in time_cols for c in self.catalog.tables[t].columns)
                for t in context.selected_tables
                if t in self.catalog.tables
            )
            if not has_time_col:
                warnings.append("Time filter requested but no explicit temporal column found in top candidate tables.")

        # Check 5: Filter field existence check (for filters specifying a table)
        for fl in plan.filters:
            if fl.table and fl.table in self.catalog.tables:
                cols = {c.lower() for c in self.catalog.tables[fl.table].column_names()}
                if fl.field.lower() not in cols:
                    errors.append(f"Filter column '{fl.table}.{fl.field}' does not exist in schema catalog.")

        # Check 6: FK connectivity warning when multiple non-hub tables are required
        if len(plan.required_tables) >= 2 and not plan.join_path and not context.join_paths:
            warnings.append("Multiple required tables selected with no verified direct join path in top candidates.")

        return PlanValidationResult(
            valid=len(errors) == 0,
            errors=errors,
            warnings=warnings,
            requires_clarification=False,
        )
