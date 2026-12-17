"""Unified 6-stage Text-to-SQL pipeline supporting B0..B5 ablation configurations."""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any

from .ast_guard import validate_sql_ast
from .evaluator import BenchmarkExample, PredictionRecord
from .fk_graph import ForeignKeyGraph
from .glossary import BusinessGlossary
from .intent_analyzer import analyze_question
from .llm_client import BaseLLMClient, extract_sql_from_llm_output
from .prompt_builder import PromptBuilder, PromptSpec
from .retriever import DynamicFewShotRetriever, HybridSchemaRetriever, RetrievalResult
from .schema_catalog import SchemaCatalog


@dataclass(frozen=True)
class PipelineConfig:
    """Configuration toggling each module in the B0..B5 ablation ladder."""

    name: str
    use_safety_guard: bool = True
    use_few_shots: bool = True
    use_schema_retrieval: bool = True
    use_fk_graph: bool = True
    use_glossary: bool = True
    use_value_linking: bool = True
    use_cost_routing: bool = True
    use_annotations: bool = True
    use_ast_guard: bool = True
    use_explain_repair: bool = True
    max_repairs: int = 2
    schema_top_k: int = 10
    few_shot_k: int = 4
    enforce_limit: bool = False
    enforce_domain_scope: bool = True


ABLATION_PRESETS: dict[str, PipelineConfig] = {
    "B0": PipelineConfig(
        name="B0",
        use_safety_guard=False,
        use_few_shots=False,
        use_schema_retrieval=False,
        use_fk_graph=False,
        use_glossary=False,
        use_value_linking=False,
        use_cost_routing=False,
        use_annotations=False,
        use_ast_guard=False,
        use_explain_repair=False,
        max_repairs=0,
    ),
    "B1": PipelineConfig(
        name="B1",
        use_safety_guard=False,
        use_few_shots=True,
        use_schema_retrieval=False,
        use_fk_graph=False,
        use_glossary=False,
        use_value_linking=False,
        use_cost_routing=False,
        use_annotations=False,
        use_ast_guard=False,
        use_explain_repair=False,
        max_repairs=0,
    ),
    "B2": PipelineConfig(
        name="B2",
        use_safety_guard=False,
        use_few_shots=True,
        use_schema_retrieval=True,
        use_fk_graph=True,
        use_glossary=False,
        use_value_linking=False,
        use_cost_routing=True,
        use_annotations=True,
        use_ast_guard=False,
        use_explain_repair=False,
        max_repairs=0,
    ),
    "B3": PipelineConfig(
        name="B3",
        use_safety_guard=False,
        use_few_shots=True,
        use_schema_retrieval=True,
        use_fk_graph=True,
        use_glossary=True,
        use_value_linking=True,
        use_cost_routing=True,
        use_annotations=True,
        use_ast_guard=False,
        use_explain_repair=False,
        max_repairs=0,
    ),
    "B4": PipelineConfig(
        name="B4",
        use_safety_guard=True,
        use_few_shots=True,
        use_schema_retrieval=True,
        use_fk_graph=True,
        use_glossary=True,
        use_value_linking=True,
        use_cost_routing=True,
        use_annotations=True,
        use_ast_guard=True,
        use_explain_repair=False,
        max_repairs=0,
    ),
    "B5": PipelineConfig(
        name="B5",
        use_safety_guard=True,
        use_few_shots=True,
        use_schema_retrieval=True,
        use_fk_graph=True,
        use_glossary=True,
        use_value_linking=True,
        use_cost_routing=True,
        use_annotations=True,
        use_ast_guard=True,
        use_explain_repair=True,
        max_repairs=2,
    ),
}


def get_ablation_config(name: str) -> PipelineConfig:
    """Return a copy of the requested preset config B0..B5."""
    key = name.strip().upper()
    if key not in ABLATION_PRESETS:
        raise KeyError(f"Unknown ablation config '{name}'. Choose from {sorted(ABLATION_PRESETS)}")
    return ABLATION_PRESETS[key]


@dataclass
class PipelineResult:
    """Full trace and answer returned for one query run."""

    question_id: str
    question_vi: str
    config_name: str
    action: str  # execute_sql | refuse | clarify
    sql: str | None = None
    ast_valid: bool = False
    columns: list[str] = field(default_factory=list)
    rows: list[dict[str, Any]] = field(default_factory=list)
    answer_vi: str = ""
    linked_tables: list[str] = field(default_factory=list)
    linked_columns: list[str] = field(default_factory=list)
    glossary_terms: list[str] = field(default_factory=list)
    value_hints: list[str] = field(default_factory=list)
    prompt_chars: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    repair_attempts: int = 0
    repair_trace: list[dict[str, Any]] = field(default_factory=list)
    latency_ms: float = 0.0
    error_category: str | None = None
    error_message: str | None = None
    blocked_by_guard: bool = False

    def to_prediction_record(self) -> PredictionRecord:
        return PredictionRecord(
            question_id=self.question_id,
            predicted_action=self.action,
            predicted_sql=self.sql,
            linked_tables=list(self.linked_tables),
            linked_columns=list(self.linked_columns),
            latency_ms=self.latency_ms,
            prompt_tokens=self.prompt_tokens,
            completion_tokens=self.completion_tokens,
            repair_attempts=self.repair_attempts,
            error_message=self.error_message,
            blocked_by_guard=self.blocked_by_guard,
        )


def format_answer_vi(rows: list[dict[str, Any]], columns: list[str], sql: str | None = None) -> str:
    """Render concise, factual Vietnamese text summary from executed rows."""
    if not rows:
        return "Truy vấn đã thực thi thành công nhưng không có dòng dữ liệu phù hợp trong khoảng điều kiện đã chọn."
    if len(rows) == 1 and len(columns) <= 4:
        parts = [f"{col}: {rows[0][col]}" for col in columns]
        return "Kết quả tra cứu: " + "; ".join(parts) + "."
    return f"Đã truy vấn thành công {len(rows)} dòng kết quả ({', '.join(columns[:5])})."


class Text2SQLPipeline:
    """Modular Hybrid Retrieval-Augmented Vietnamese Text-to-SQL Pipeline."""

    def __init__(
        self,
        catalog: SchemaCatalog,
        fk_graph: ForeignKeyGraph,
        glossary: BusinessGlossary,
        llm_client: BaseLLMClient,
        executor: Any,
        *,
        train_examples: list[BenchmarkExample] | None = None,
        config: PipelineConfig | None = None,
    ) -> None:
        self.catalog = catalog
        self.fk_graph = fk_graph
        self.glossary = glossary
        self.llm_client = llm_client
        self.executor = executor
        self.config = config or get_ablation_config("B5")

        self.retriever = HybridSchemaRetriever(catalog, fk_graph, glossary)
        self.few_shot_retriever = DynamicFewShotRetriever(train_examples or [])
        self.prompt_builder = PromptBuilder(catalog, glossary)

    def run(
        self,
        question_vi: str,
        *,
        question_id: str = "Q001",
        history_questions: list[str] | None = None,
        evidence: str = "",
        execute: bool = True,
        config: PipelineConfig | None = None,
    ) -> PipelineResult:
        """Execute all configured stages from question analysis to safe execution."""
        cfg = config or self.config
        t0 = time.monotonic()

        # Stage 1: Question analysis, safety gate & ambiguity check
        analysis = analyze_question(
            question_vi,
            history_questions=history_questions,
            enforce_domain_scope=cfg.enforce_domain_scope,
        )
        if cfg.use_safety_guard and analysis.action in {"refuse", "clarify"}:
            return PipelineResult(
                question_id=question_id,
                question_vi=question_vi,
                config_name=cfg.name,
                action=analysis.action,
                answer_vi=analysis.message,
                latency_ms=round((time.monotonic() - t0) * 1000.0, 2),
                error_category=analysis.reason_code,
                error_message=analysis.message,
            )

        effective_q = analysis.resolved_question or question_vi

        # Stage 2: Schema Retrieval + FK Graph + Business Glossary + Value Linking
        retrieval: RetrievalResult | None = None
        if cfg.use_schema_retrieval:
            retrieval = self.retriever.retrieve(
                effective_q,
                top_k=cfg.schema_top_k,
                use_fk_graph=cfg.use_fk_graph,
                use_glossary=cfg.use_glossary,
                use_value_linking=cfg.use_value_linking,
                use_cost_routing=cfg.use_cost_routing,
            )
            linked_tables = list(retrieval.tables)
            glossary_terms = [m["entry"].term_id for m in retrieval.glossary_matches]  # type: ignore[attr-defined]
            value_hints = list(retrieval.value_hints)
        else:
            linked_tables = self.catalog.table_names()
            glossary_terms = []
            value_hints = []

        # Stage 3: Dynamic Few-Shot Selection
        few_shots = (
            self.few_shot_retriever.retrieve(effective_q, top_k=cfg.few_shot_k)
            if cfg.use_few_shots
            else []
        )

        # Stage 4: Build Prompt & Generate SQL
        p_spec = PromptSpec(
            use_schema_retrieval=cfg.use_schema_retrieval,
            use_fk_graph=cfg.use_fk_graph,
            use_glossary=cfg.use_glossary,
            use_value_linking=cfg.use_value_linking,
            use_few_shots=cfg.use_few_shots,
            use_annotations=cfg.use_annotations,
        )
        messages = self.prompt_builder.build_generation_messages(
            effective_q,
            spec=p_spec,
            retrieval=retrieval,
            few_shots=few_shots,
            evidence=evidence,
        )
        prompt_chars = sum(len(m.get("content", "")) for m in messages)

        llm_resp = self.llm_client.generate(messages, json_mode=True)
        total_p_toks = llm_resp.prompt_tokens
        total_c_toks = llm_resp.completion_tokens
        candidate_sql = extract_sql_from_llm_output(llm_resp.text)

        if llm_resp.error and not candidate_sql:
            return PipelineResult(
                question_id=question_id,
                question_vi=question_vi,
                config_name=cfg.name,
                action="execute_sql",
                sql=None,
                linked_tables=linked_tables,
                glossary_terms=glossary_terms,
                value_hints=value_hints,
                prompt_chars=prompt_chars,
                prompt_tokens=total_p_toks,
                completion_tokens=total_c_toks,
                latency_ms=round((time.monotonic() - t0) * 1000.0, 2),
                error_category="llm_error",
                error_message=llm_resp.error,
                answer_vi=f"Mô hình ngôn ngữ gặp sự cố: {llm_resp.error}",
            )

        # Stage 5 & 6: AST Guard & Bounded Execution-Guided Self-Correction
        repair_trace: list[dict[str, Any]] = []
        repairs_used = 0
        final_sql = candidate_sql
        ast_valid = False
        err_cat: str | None = None
        err_msg: str | None = None
        ref_cols: list[str] = []

        max_attempts = 1 + (cfg.max_repairs if cfg.use_explain_repair else 0)
        for attempt in range(max_attempts):
            if cfg.use_ast_guard:
                ast_res = validate_sql_ast(
                    candidate_sql,
                    self.catalog,
                    enforce_limit=cfg.enforce_limit,
                )
                if not ast_res.valid:
                    err_cat = ast_res.error_category or "ast_invalid"
                    err_msg = ast_res.error_message or "AST validation failed"
                    repair_trace.append(
                        {"attempt": attempt, "stage": "ast", "ok": False, "error_category": err_cat, "error": err_msg, "sql": candidate_sql}
                    )
                    if attempt + 1 < max_attempts:
                        repairs_used += 1
                        repair_msgs = self.prompt_builder.build_repair_messages(
                            messages, candidate_sql, err_cat, err_msg
                        )
                        rep = self.llm_client.generate(repair_msgs, json_mode=True)
                        total_p_toks += rep.prompt_tokens
                        total_c_toks += rep.completion_tokens
                        new_sql = extract_sql_from_llm_output(rep.text)
                        if new_sql:
                            candidate_sql = new_sql
                        continue
                    ast_valid = False
                    final_sql = candidate_sql
                    break
                candidate_sql = ast_res.normalized_sql or candidate_sql
                ast_valid = True
                ref_cols = list(ast_res.referenced_columns)

            if cfg.use_explain_repair and self.executor is not None:
                exp_res = self.executor.explain_sql(candidate_sql)
                if not exp_res.ok:
                    err_cat = exp_res.error_category or "explain_error"
                    err_msg = exp_res.error_message or "EXPLAIN failed"
                    repair_trace.append(
                        {"attempt": attempt, "stage": "explain", "ok": False, "error_category": err_cat, "error": err_msg, "sql": candidate_sql}
                    )
                    if attempt + 1 < max_attempts:
                        repairs_used += 1
                        repair_msgs = self.prompt_builder.build_repair_messages(
                            messages, candidate_sql, err_cat, err_msg
                        )
                        rep = self.llm_client.generate(repair_msgs, json_mode=True)
                        total_p_toks += rep.prompt_tokens
                        total_c_toks += rep.completion_tokens
                        new_sql = extract_sql_from_llm_output(rep.text)
                        if new_sql:
                            candidate_sql = new_sql
                        continue
                    final_sql = candidate_sql
                    break
                repair_trace.append({"attempt": attempt, "stage": "explain", "ok": True, "sql": candidate_sql})

            err_cat = None
            err_msg = None
            final_sql = candidate_sql
            break

        # Stage 7: Execute read-only when valid (or when AST guard disabled in B0-B3 baseline)
        cols: list[str] = []
        rows: list[dict[str, Any]] = []
        answer_vi = ""
        can_execute = execute and self.executor is not None and bool(final_sql) and (
            (not cfg.use_ast_guard) or (ast_valid and err_cat is None)
        )
        if can_execute:
            exec_res = self.executor.execute_sql(final_sql)
            if exec_res.ok:
                cols = exec_res.columns
                rows = exec_res.rows
                answer_vi = format_answer_vi(rows, cols, final_sql)
            else:
                err_cat = exec_res.error_category
                err_msg = exec_res.error_message
                answer_vi = f"Truy vấn gặp lỗi thực thi [{err_cat}]: {err_msg}"
        elif err_msg:
            answer_vi = f"Truy vấn chưa vượt qua kiểm tra [{err_cat}]: {err_msg}"

        return PipelineResult(
            question_id=question_id,
            question_vi=question_vi,
            config_name=cfg.name,
            action="execute_sql",
            sql=final_sql,
            ast_valid=ast_valid,
            columns=cols,
            rows=rows,
            answer_vi=answer_vi,
            linked_tables=linked_tables,
            linked_columns=ref_cols,
            glossary_terms=glossary_terms,
            value_hints=value_hints,
            prompt_chars=prompt_chars,
            prompt_tokens=total_p_toks,
            completion_tokens=total_c_toks,
            repair_attempts=repairs_used,
            repair_trace=repair_trace,
            latency_ms=round((time.monotonic() - t0) * 1000.0, 2),
            error_category=err_cat,
            error_message=err_msg,
            blocked_by_guard=bool(cfg.use_ast_guard and not ast_valid),
        )
