"""Pydantic v2 contracts for VN-Text2SQL v2 retrieval, planning, repair, verification, and pipeline."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class RetrievalWeights(BaseModel):
    model_config = ConfigDict(extra="forbid")

    w_lexical: float = Field(default=0.45, ge=0.0, le=5.0)
    w_semantic: float = Field(default=0.20, ge=0.0, le=5.0)
    w_business: float = Field(default=0.85, ge=0.0, le=5.0)
    w_value: float = Field(default=0.55, ge=0.0, le=5.0)
    w_join: float = Field(default=0.35, ge=0.0, le=5.0)


class RetrievalAblationFlags(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enable_lexical: bool = True
    enable_semantic: bool = True
    enable_business_knowledge: bool = True
    enable_value_linking: bool = True
    enable_join_scoring: bool = True
    enable_column_pitfalls: bool = True
    enable_temporal_rules: bool = True
    enable_slow_view_penalties: bool = True
    allow_fast_receivables_view: bool = False


class RetrievalBudgets(BaseModel):
    model_config = ConfigDict(extra="forbid")

    top_k_tables: int = Field(default=10, ge=1, le=68)
    seed_tables: int = Field(default=7, ge=1, le=30)
    max_business_concepts: int = Field(default=5, ge=0, le=20)
    max_column_pitfalls: int = Field(default=6, ge=0, le=20)
    max_value_candidates: int = Field(default=10, ge=0, le=30)
    max_join_paths: int = Field(default=6, ge=0, le=20)
    max_join_hops: int = Field(default=4, ge=1, le=6)
    max_context_chars: int = Field(default=6500, ge=500, le=40000)


class JoinScoringParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    hop_penalty: float = Field(default=0.22, ge=0.0, le=2.0)
    fanout_risk_penalty: float = Field(default=0.35, ge=0.0, le=2.0)
    intent_bridge_bonus: float = Field(default=0.30, ge=0.0, le=2.0)
    verified_fk_bonus: float = Field(default=0.25, ge=0.0, le=2.0)


class RetrievalV2Config(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: str = "2.0"
    description: str = ""
    weights: RetrievalWeights = Field(default_factory=RetrievalWeights)
    ablation_flags: RetrievalAblationFlags = Field(default_factory=RetrievalAblationFlags)
    budgets: RetrievalBudgets = Field(default_factory=RetrievalBudgets)
    join_scoring: JoinScoringParams = Field(default_factory=JoinScoringParams)

    @classmethod
    def from_file(cls, path: Path) -> "RetrievalV2Config":
        raw_text = path.read_text(encoding="utf-8")
        if path.suffix.lower() in {".yaml", ".yml"}:
            import yaml

            data = yaml.safe_load(raw_text)
        else:
            data = json.loads(raw_text)
        return cls.model_validate(data)


class SchemaItemV2(BaseModel):
    model_config = ConfigDict(extra="forbid")

    table: str
    description: str = ""
    columns: list[str] = Field(default_factory=list)
    score: float = 0.0
    score_components: dict[str, float] = Field(default_factory=dict)


class BusinessConceptV2(BaseModel):
    """Verified business KPI/rule definition (never inferred ad-hoc by an LLM)."""

    model_config = ConfigDict(extra="forbid")

    concept_id: str
    name: str
    synonyms: list[str] = Field(default_factory=list)
    definition: str = ""
    formula: str = ""
    anti_pitfalls: str = ""
    required_tables: list[str] = Field(default_factory=list)
    required_columns: list[str] = Field(default_factory=list)
    filters: list[str] = Field(default_factory=list)
    time_field: str | None = None
    source: str = "vn_text2sql_v1_business_glossary"
    verified: bool = True
    relevance_score: float = 0.0


class ColumnPitfallHint(BaseModel):
    """Verified column-level disambiguation or anti-pitfall rule grounded in schema_catalog."""

    model_config = ConfigDict(extra="forbid")

    hint_id: str
    tables: list[str]
    columns: list[str] = Field(default_factory=list)
    trigger_keywords: list[str] = Field(default_factory=list)
    rule_vi: str
    wrong_pattern: str = ""
    correct_pattern: str = ""
    source: str = "schema_catalog_and_val_error_analysis"
    verified: bool = True


class TemporalRuleV2(BaseModel):
    """Verified Vietnamese temporal convention for PostgreSQL twin queries."""

    model_config = ConfigDict(extra="forbid")

    rule_id: str
    trigger_keywords: list[str] = Field(default_factory=list)
    rule_vi: str
    sql_convention: str
    source: str = "vn_text2sql_temporal_conventions"
    verified: bool = True


class ValueCandidateV2(BaseModel):
    """Grounded literal value, entity ID, status code, or VN currency conversion."""

    model_config = ConfigDict(extra="forbid")

    hint_text: str
    table: str = ""
    column: str = ""
    boost_tables: list[str] = Field(default_factory=list)
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)
    source: str = "entity_value_linker"


class JoinPathCandidateV2(BaseModel):
    """Verified multi-hop FK path scored for hop cost, intent relevance, and fan-out risk."""

    model_config = ConfigDict(extra="forbid")

    src: str
    dst: str
    hops: int = Field(..., ge=1)
    tables: list[str] = Field(default_factory=list)
    join_conditions: list[str] = Field(default_factory=list)
    score: float = 0.0
    has_fanout_risk: bool = False
    fanout_warning: str = ""
    verified_fk: bool = True


class RetrievalContextV2(BaseModel):
    """Unified four-layer retrieval context passed to Query Planner and SQL Generator."""

    model_config = ConfigDict(extra="forbid")

    question_vi: str
    selected_tables: list[str] = Field(default_factory=list)
    schema_items: list[SchemaItemV2] = Field(default_factory=list)
    business_concepts: list[BusinessConceptV2] = Field(default_factory=list)
    column_pitfalls: list[ColumnPitfallHint] = Field(default_factory=list)
    temporal_rules: list[TemporalRuleV2] = Field(default_factory=list)
    value_candidates: list[ValueCandidateV2] = Field(default_factory=list)
    join_paths: list[JoinPathCandidateV2] = Field(default_factory=list)
    context_chars: int = 0
    weights_used: dict[str, float] = Field(default_factory=dict)
    ablation_flags: dict[str, bool] = Field(default_factory=dict)

    def render_prompt_block(self, max_chars: int | None = None) -> str:
        """Render a compact, budget-bounded Vietnamese context block for downstream prompting."""
        sections: list[str] = []
        if self.business_concepts:
            lines = ["[Tri thức nghiệp vụ đã xác minh]"]
            for c in self.business_concepts:
                if not c.verified:
                    continue
                extra = f" | Tránh lỗi: {c.anti_pitfalls}" if c.anti_pitfalls else ""
                lines.append(f"- {c.name}: `{c.formula}` ({c.definition}){extra}")
            sections.append("\n".join(lines))

        if self.column_pitfalls:
            lines = ["[Quy tắc cột & chống nhầm công thức]"]
            for p in self.column_pitfalls:
                if not p.verified:
                    continue
                lines.append(f"- {p.rule_vi}")
            sections.append("\n".join(lines))

        if self.temporal_rules:
            lines = ["[Quy tắc thời gian PostgreSQL]"]
            for tr in self.temporal_rules:
                if not tr.verified:
                    continue
                lines.append(f"- {tr.rule_vi} (`{tr.sql_convention}`)")
            sections.append("\n".join(lines))

        if self.value_candidates:
            lines = ["[Ánh xạ giá trị thực thể]"]
            for vc in self.value_candidates:
                lines.append(f"- {vc.hint_text}")
            sections.append("\n".join(lines))

        if self.join_paths:
            lines = ["[Đường nối khóa ngoại đã xác minh]"]
            for jp in self.join_paths:
                conds = " -> ".join(jp.join_conditions)
                warn = f" [CẢNH BÁO FAN-OUT: {jp.fanout_warning}]" if jp.has_fanout_risk else ""
                lines.append(f"- {jp.src} -> {jp.dst} ({jp.hops} bước): {conds}{warn}")
            sections.append("\n".join(lines))

        rendered = "\n\n".join(sections)
        if max_chars is not None and len(rendered) > max_chars:
            return rendered[: max(0, max_chars - 3)] + "..."
        return rendered


class FanoutIssue(BaseModel):
    """Structured AST diagnostic for a 1-to-many parent–child or sibling fan-out aggregation trap."""

    model_config = ConfigDict(extra="forbid")

    code: str = "semantic_fanout_trap"
    kind: str
    parent_table: str
    child_tables: list[str]
    aggregated_columns: list[str]
    message_vi: str


# ---------------------------------------------------------------------------
# Task 3: Structured Query Plan & Plan-SQL Consistency Contracts
# ---------------------------------------------------------------------------

QueryIntentType = Literal[
    "aggregate_metric",
    "rank_entities",
    "time_series",
    "list_records",
    "lookup_entity",
    "count_entities",
    "compare_groups",
    "top_per_group_window",
    "unknown",
]

AggregationType = Literal["sum", "avg", "count", "min", "max", "ratio", "none"]


class TimeFilterSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["month", "quarter", "year", "date", "date_range", "relative_days", "rolling_window"]
    start_date: str | None = None
    end_date_exclusive: str | None = None
    granularity: Literal["day", "week", "month", "quarter", "year"] | None = None
    field: str | None = None
    raw_phrase: str = ""


class FilterSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    table: str = ""
    field: str
    operator: Literal["=", "!=", ">", ">=", "<", "<=", "in", "not_in", "exclude", "ilike"] = "="
    value: str | int | float | list[str | int | float]
    source: str = "value_linker"


class OrderSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expression: str
    direction: Literal["asc", "desc"] = "desc"


class QueryPlanV2(BaseModel):
    """Intermediate structured query plan validated against real PostgreSQL metadata."""

    model_config = ConfigDict(extra="forbid")

    intent: QueryIntentType = "aggregate_metric"
    entity: str | None = None
    metric: str | None = None
    metric_formula: str | None = None
    metric_verified: bool = True
    aggregation: AggregationType = "none"
    dimensions: list[str] = Field(default_factory=list)
    required_output_columns: list[str] = Field(default_factory=list)
    time_filter: TimeFilterSpec | None = None
    filters: list[FilterSpec] = Field(default_factory=list)
    required_tables: list[str] = Field(default_factory=list)
    join_path: list[str] = Field(default_factory=list)
    group_by: list[str] = Field(default_factory=list)
    order_by: list[OrderSpec] = Field(default_factory=list)
    limit: int | None = Field(default=None, ge=1, le=1000)
    needs_window_or_cte: bool = False
    clarification_required: bool = False
    clarification_reason: str = ""
    plan_mode: Literal["deterministic", "llm_json"] = "deterministic"

    def render_compact_hint(self) -> str:
        """Render a concise Vietnamese plan hint suitable for 3B and 7B prompts without token bloat."""
        parts: list[str] = [f"Ý định={self.intent}"]
        if self.metric and self.metric_verified:
            f_txt = f" (`{self.metric_formula}`)" if self.metric_formula else ""
            parts.append(f"Chỉ tiêu={self.metric}{f_txt}")
        if self.dimensions:
            parts.append(f"Chiều gộp={', '.join(self.dimensions)}")
        if self.required_output_columns:
            parts.append(f"Cột cần chiếu={', '.join(self.required_output_columns)}")
        if self.time_filter:
            tf = self.time_filter
            if tf.start_date and tf.end_date_exclusive:
                parts.append(f"Thời gian=[{tf.start_date}, {tf.end_date_exclusive})")
            elif tf.raw_phrase:
                parts.append(f"Thời gian={tf.raw_phrase}")
            if tf.granularity:
                parts.append(f"Nhóm thời gian=DATE_TRUNC('{tf.granularity}', ...)::date")
        if self.filters:
            f_strs = [f"{fl.field} {fl.operator} {fl.value}" for fl in self.filters[:5]]
            parts.append("Lọc=" + "; ".join(f_strs))
        if self.order_by:
            o_strs = [f"{o.expression} {o.direction.upper()}" for o in self.order_by[:2]]
            parts.append("Sắp xếp=" + ", ".join(o_strs))
        if self.limit is not None:
            parts.append(f"LIMIT={self.limit}")
        if self.needs_window_or_cte:
            parts.append("Cấu trúc=CTE + Window Function (ROW_NUMBER/SUM OVER PARTITION BY)")
        return "[Kế hoạch truy vấn chuẩn] " + " | ".join(parts)


class PlanValidationResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    valid: bool
    errors: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    requires_clarification: bool = False
    clarification_message: str = ""


class ConsistencyIssue(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: str
    severity: Literal["error", "warning"] = "error"
    repair_type: Literal["schema", "join", "fanout", "aggregation", "group_by", "temporal", "filter", "projection", "window"]
    message_vi: str


class PlanConsistencyResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    consistent: bool
    issues: list[ConsistencyIssue] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Task 4: Typed Repair, Result Verification & Pipeline v2 Contracts
# ---------------------------------------------------------------------------

class RepairStepTrace(BaseModel):
    model_config = ConfigDict(extra="forbid")

    attempt: int = Field(..., ge=1)
    repair_strategy: str
    trigger_code: str
    trigger_message: str
    sql_before: str | None = None
    sql_after: str | None = None
    ast_passed_after: bool = False
    explain_passed_after: bool = False


class VerificationResultV2(BaseModel):
    model_config = ConfigDict(extra="forbid")

    valid: bool
    outcome_kind: Literal[
        "valid_non_empty",
        "valid_empty_no_rows",
        "valid_zero_or_null_aggregate",
        "suspicious_empty_filter_mismatch",
        "suspicious_result_anomaly",
        "execution_failed",
    ]
    strict_checks: dict[str, bool] = Field(default_factory=dict)
    issues: list[str] = Field(default_factory=list)
    should_repair: bool = False
    should_clarify: bool = False
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)
    explanation_vi: str = ""


class PipelineV2Preset(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    description: str = ""
    use_v2_retrieval: bool = True
    use_column_pitfalls: bool = True
    use_join_scoring: bool = True
    use_fanout_guard: bool = True
    use_query_plan: bool = True
    use_llm_json_plan: bool = False
    use_plan_sql_consistency: bool = True
    use_typed_repair: bool = True
    use_result_verifier: bool = True
    use_selective_answering: bool = False
    selective_confidence_threshold: float = Field(default=0.45, ge=0.0, le=1.0)
    max_repairs: int = Field(default=2, ge=0, le=2)


class PipelineV2Result(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question_id: str
    question_vi: str
    preset_name: str
    model_name: str
    action: Literal["execute_sql", "refuse", "clarify"]
    sql: str | None = None
    ast_valid: bool = False
    columns: list[str] = Field(default_factory=list)
    rows: list[dict[str, Any]] = Field(default_factory=list)
    row_count: int = 0
    answer_vi: str = ""
    linked_tables: list[str] = Field(default_factory=list)
    query_plan: QueryPlanV2 | None = None
    verification: VerificationResultV2 | None = None
    repair_attempts: int = 0
    repair_trace: list[RepairStepTrace] = Field(default_factory=list)
    confidence: float | None = None
    latency_ms: float = 0.0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    error_category: str | None = None
    error_message: str | None = None
    blocked_by_guard: bool = False
