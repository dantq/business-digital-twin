"""Task 4: Modular VN-Text2SQL v2 Pipeline supporting controlled E0..E7 ablation presets.

- E0 delegates directly to the frozen v1 `Text2SQLPipeline("B5")` so baseline fidelity is 100% preserved.
- E1..E7 incrementally enable: Business-Aware Knowledge & Column Pitfalls, Join Path Scoring & Fan-Out Guard,
  Structured Query Plan, Plan-SQL Consistency (SQLGlot AST), Typed Execution-Guided Repair (max 2 rounds),
  Result Verifier (no blind 0-row repair), and Non-Leaking Selective Answering.
"""

from __future__ import annotations

import json
import re
import time
from pathlib import Path
from typing import Any

from ..ast_guard import validate_sql_ast, validate_sql_semantics
from ..config import PROJECT_ROOT
from ..evaluator import BenchmarkExample, PredictionRecord
from ..fk_graph import ForeignKeyGraph
from ..glossary import BusinessGlossary, normalize_vi
from ..intent_analyzer import analyze_question
from ..llm_client import BaseLLMClient, extract_sql_from_llm_output
from ..pipeline import Text2SQLPipeline, format_answer_vi, get_ablation_config
from ..prompt_builder import PromptBuilder, PromptSpec
from ..retriever import DynamicFewShotRetriever, RetrievalResult
from ..schema_catalog import SchemaCatalog
from .contracts import (
    PipelineV2Preset,
    PipelineV2Result,
    QueryPlanV2,
    RetrievalContextV2,
    RetrievalV2Config,
)
from .query_planner import QueryPlannerV2
from .repair_v2 import TypedRepairEngine
from .result_verifier import ResultVerifierV2
from .retrieval_v2 import BusinessAwareRetrieverV2, DEFAULT_RETRIEVAL_V2_CONFIG

DEFAULT_PIPELINE_V2_CONFIG = PROJECT_ROOT / "configs" / "v2" / "pipeline_v2.json"

# Explicit forecasting/extrapolation intent (must still be refused as out-of-scope for SQL).
# Factual DB lookups mentioning dates outside [start_date, as_of] (e.g. "tháng 01/2027", "năm 2021")
# are executed safely to return 0 rows + explicit data-coverage explanation in ResultVerifierV2.
_EXPLICIT_FORECAST_INTENT_RE = re.compile(
    r"\b(du bao|tien doan|du doan|uoc tinh tuong lai|ngoai suy|tuong lai)\b"
)


def load_v2_presets(path: Path = DEFAULT_PIPELINE_V2_CONFIG) -> dict[str, PipelineV2Preset]:
    raw = json.loads(path.read_text(encoding="utf-8"))
    return {k.upper(): PipelineV2Preset.model_validate(v) for k, v in (raw.get("presets") or {}).items()}


def get_v2_preset(name: str, path: Path = DEFAULT_PIPELINE_V2_CONFIG) -> PipelineV2Preset:
    presets = load_v2_presets(path)
    key = name.strip().upper()
    if key not in presets:
        raise KeyError(f"Unknown v2 preset '{name}'. Available: {sorted(presets)}")
    return presets[key]


class Text2SQLPipelineV2:
    """Modular, ablation-ready VN-Text2SQL v2 pipeline strictly isolated from frozen v1."""

    def __init__(
        self,
        catalog: SchemaCatalog,
        fk_graph: ForeignKeyGraph,
        glossary: BusinessGlossary,
        llm_client: BaseLLMClient,
        executor: Any,
        *,
        train_examples: list[BenchmarkExample] | None = None,
        retrieval_config: RetrievalV2Config | None = None,
    ) -> None:
        self.catalog = catalog
        self.fk_graph = fk_graph
        self.glossary = glossary
        self.llm_client = llm_client
        self.executor = executor

        # Frozen v1 pipeline used exclusively for E0 reference runs
        self._v1_pipeline = Text2SQLPipeline(
            catalog=catalog,
            fk_graph=fk_graph,
            glossary=glossary,
            llm_client=llm_client,
            executor=executor,
            train_examples=train_examples,
            config=get_ablation_config("B5"),
        )
        self.retrieval_config = retrieval_config or (
            RetrievalV2Config.from_file(DEFAULT_RETRIEVAL_V2_CONFIG)
            if DEFAULT_RETRIEVAL_V2_CONFIG.exists()
            else RetrievalV2Config()
        )
        self.retriever_v2 = BusinessAwareRetrieverV2(
            catalog, fk_graph, glossary, config=self.retrieval_config
        )
        self.few_shot_retriever = DynamicFewShotRetriever(train_examples or [])
        self.prompt_builder = PromptBuilder(catalog, glossary)
        self.planner = QueryPlannerV2(catalog, fk_graph)
        self.verifier = ResultVerifierV2(catalog)

    def _to_v1_retrieval_adapter(self, ctx: RetrievalContextV2) -> RetrievalResult:
        """Adapt `RetrievalContextV2` to frozen `PromptBuilder` without changing `prompt_builder.py`.

        Always preserves the full verified 1-hop FK hints from `fk_graph.format_join_hints`
        (including `simulation.events` event-time edges), and appends only multi-hop paths
        and fan-out warnings from v2 JoinPathRetrieverV2 so no valid edge is ever truncated.
        """
        base_hints = self.fk_graph.format_join_hints(ctx.selected_tables)
        extra_lines: list[str] = []
        for jp in ctx.join_paths:
            if jp.hops >= 2 or jp.has_fanout_risk:
                line = f"- [Multi-hop {jp.hops} bước] {' -> '.join(jp.join_conditions)}"
                if jp.has_fanout_risk:
                    line += f" [CẢNH BÁO FAN-OUT: {jp.fanout_warning}]"
                extra_lines.append(line)
        merged_hints = base_hints
        if extra_lines:
            merged_hints = (base_hints + "\n" if base_hints else "") + "\n".join(extra_lines[:4])

        # Reuse glossary entries from frozen BusinessGlossary matching verified v2 concepts
        entry_by_id = {e.term_id: e for e in self.glossary.entries}
        g_matches = [
            {"entry": entry_by_id[c.concept_id], "score": c.relevance_score}
            for c in ctx.business_concepts
            if c.verified and c.concept_id in entry_by_id
        ]
        return RetrievalResult(
            tables=list(ctx.selected_tables),
            table_scores={si.table: si.score for si in ctx.schema_items},
            join_hints=merged_hints,
            glossary_matches=g_matches,
            value_hints=[vc.hint_text for vc in ctx.value_candidates],
        )

    def run(
        self,
        question_vi: str,
        *,
        preset: PipelineV2Preset | str = "E6",
        question_id: str = "Q001",
        history_questions: list[str] | None = None,
        previous_sql: str | None = None,
        evidence: str = "",
        verified_few_shots: list[tuple[str, str]] | None = None,
        execute: bool = True,
    ) -> PipelineV2Result:
        cfg = get_v2_preset(preset) if isinstance(preset, str) else preset
        model_name = str(getattr(self.llm_client, "model_name", "unknown") or "unknown")

        # E0: Delegate 100% verbatim to frozen v1 B5 pipeline
        if cfg.name == "E0" or not cfg.use_v2_retrieval:
            v1_res = self._v1_pipeline.run(
                question_vi,
                question_id=question_id,
                history_questions=history_questions,
                previous_sql=previous_sql,
                evidence=evidence,
                execute=execute,
                config=get_ablation_config("B5"),
            )
            return PipelineV2Result(
                question_id=question_id,
                question_vi=question_vi,
                preset_name=cfg.name,
                model_name=model_name,
                action=v1_res.action,  # type: ignore[arg-type]
                sql=v1_res.sql,
                ast_valid=v1_res.ast_valid,
                columns=list(v1_res.columns),
                rows=list(v1_res.rows),
                row_count=len(v1_res.rows),
                answer_vi=v1_res.answer_vi,
                linked_tables=list(v1_res.linked_tables),
                repair_attempts=v1_res.repair_attempts,
                latency_ms=v1_res.latency_ms,
                prompt_tokens=v1_res.prompt_tokens,
                completion_tokens=v1_res.completion_tokens,
                error_category=v1_res.error_category,
                error_message=v1_res.error_message,
                blocked_by_guard=v1_res.blocked_by_guard,
            )

        t0 = time.monotonic()

        # Stage 1: Frozen safety, domain-scope & ambiguity analyzer
        analysis = analyze_question(
            question_vi,
            history_questions=history_questions,
            enforce_domain_scope=True,
            as_of_date=self.catalog.as_of,
            start_date=self.catalog.start_date,
        )
        # v2 temporal-boundary & domain-entity bypasses (without modifying frozen intent_analyzer.py):
        # 1. Keep refusing genuine forecast/prediction requests, but execute factual DB lookups
        #    mentioning dates outside [start_date, as_of] to return valid 0 rows + coverage note.
        # 2. Allow valid ranking entities (e.g., "tài khoản kế toán", "kho", "nhà cung cấp")
        #    that frozen v1's missing_top_target regex did not include.
        bypass_stage1 = False
        q_norm_stage1 = normalize_vi(question_vi)
        if analysis.action == "refuse" and analysis.reason_code in {
            "forecast_out_of_scope",
            "before_dataset_start",
        }:
            if analysis.reason_code == "before_dataset_start" or not _EXPLICIT_FORECAST_INTENT_RE.search(q_norm_stage1):
                bypass_stage1 = True
        elif analysis.action == "clarify" and analysis.reason_code == "missing_top_target":
            if re.search(
                r"\b(tai khoan|kho hang|lo hang|nha cung cap|hoa don|cong no|tai san|nhan vien|nganh hang|khach hang)\b",
                q_norm_stage1,
            ):
                bypass_stage1 = True

        if analysis.action in {"refuse", "clarify"} and not bypass_stage1:
            return PipelineV2Result(
                question_id=question_id,
                question_vi=question_vi,
                preset_name=cfg.name,
                model_name=model_name,
                action=analysis.action,  # type: ignore[arg-type]
                answer_vi=analysis.message,
                latency_ms=round((time.monotonic() - t0) * 1000.0, 2),
                error_category=analysis.reason_code,
                error_message=analysis.message,
            )

        # Ultra-vague business check-in with no specific KPI and no concrete time bound (e.g. "tình hình kinh doanh dạo gần đây xem ổn không?")
        if (
            not history_questions
            and re.search(r"\b(tinh hinh kinh doanh|dao gan day|dao nay|xem on khong|the nao roi)\b", q_norm_stage1)
            and not re.search(
                r"\b(doanh thu|loi nhuan|gia von|ton kho|chi phi|dong tien|cong no|tra hang|don hang|khach hang|san pham|thang \d|quy \d|nam 20\d{2})\b",
                q_norm_stage1,
            )
        ):
            clarify_msg = (
                "Câu hỏi còn khá chung chung — vui lòng cho biết bạn muốn xem **chỉ tiêu cụ thể** nào "
                "(ví dụ: doanh thu thuần, lợi nhuận gộp, tồn kho, dòng tiền, hàng trả lại) và **khoảng thời gian** "
                "(ví dụ: tháng 11/2026, quý 3/2026 hoặc năm 2026) để hệ thống truy vấn chính xác."
            )
            return PipelineV2Result(
                question_id=question_id,
                question_vi=question_vi,
                preset_name=cfg.name,
                model_name=model_name,
                action="clarify",
                answer_vi=clarify_msg,
                latency_ms=round((time.monotonic() - t0) * 1000.0, 2),
                error_category="ambiguous_general_query",
                error_message=clarify_msg,
            )

        effective_q = analysis.resolved_question or question_vi

        # Stage 2: Four-layer Business-Aware Retrieval v2
        ret_cfg = self.retrieval_config.model_copy(
            update={
                "ablation_flags": self.retrieval_config.ablation_flags.model_copy(
                    update={
                        "enable_column_pitfalls": cfg.use_column_pitfalls,
                        "enable_join_scoring": cfg.use_join_scoring,
                    }
                )
            }
        )
        ctx = self.retriever_v2.retrieve(effective_q, config_override=ret_cfg)

        # Stage 3: Structured Query Plan & Metadata Validation (E3+)
        plan: QueryPlanV2 | None = None
        if cfg.use_query_plan:
            if cfg.use_llm_json_plan:
                plan = self.planner.create_llm_plan(effective_q, ctx, self.llm_client)
            else:
                plan = self.planner.create_deterministic_plan(
                    effective_q, ctx, history_questions=history_questions
                )
            plan_val = self.planner.validate_plan(plan, ctx)
            if plan_val.requires_clarification:
                return PipelineV2Result(
                    question_id=question_id,
                    question_vi=question_vi,
                    preset_name=cfg.name,
                    model_name=model_name,
                    action="clarify",
                    answer_vi=plan_val.clarification_message,
                    linked_tables=list(ctx.selected_tables),
                    query_plan=plan,
                    latency_ms=round((time.monotonic() - t0) * 1000.0, 2),
                    error_category="plan_clarification_required",
                    error_message=plan_val.clarification_message,
                )

        # Stage 4: Build grounded prompt & generate SQL
        v1_ret = self._to_v1_retrieval_adapter(ctx)
        verified_ex_objs = [
            BenchmarkExample(
                question_id=f"USER_VERIFIED_{i + 1}",
                question_vi=vq,
                db_id=self.catalog.db_name,
                category="user_verified",
                difficulty="medium",
                expected_action="execute_sql",
                query_family="user_verified",
                intent="user_verified",
                gold_sql=vsql,
            )
            for i, (vq, vsql) in enumerate(verified_few_shots or [])
            if vq and vsql
        ]
        base_k = max(1, 4 - len(verified_ex_objs))
        few_shots = verified_ex_objs + self.few_shot_retriever.retrieve(effective_q, top_k=base_k)
        extra_evidence_parts: list[str] = []
        if evidence:
            extra_evidence_parts.append(evidence)
        if cfg.use_column_pitfalls and ctx.column_pitfalls:
            extra_evidence_parts.append(
                "[Quy tắc chống lỗi cột] " + " | ".join(p.rule_vi for p in ctx.column_pitfalls[:4])
            )
        if plan is not None:
            extra_evidence_parts.append(plan.render_compact_hint())
        merged_evidence = "\n".join(extra_evidence_parts)

        prev_turn = None
        if analysis.is_followup and previous_sql and history_questions:
            prev_turn = (str(history_questions[-1]).strip(), str(previous_sql).strip())

        messages = self.prompt_builder.build_generation_messages(
            effective_q,
            spec=PromptSpec(
                use_schema_retrieval=True,
                use_fk_graph=True,
                use_glossary=True,
                use_value_linking=True,
                use_few_shots=True,
                use_annotations=True,
            ),
            retrieval=v1_ret,
            few_shots=few_shots,
            evidence=merged_evidence,
            previous_turn=prev_turn,
        )

        llm_resp = self.llm_client.generate(messages, json_mode=True, temperature=0.0)
        total_pt = llm_resp.prompt_tokens
        total_ct = llm_resp.completion_tokens
        sql = extract_sql_from_llm_output(llm_resp.text)

        if not sql:
            return PipelineV2Result(
                question_id=question_id,
                question_vi=question_vi,
                preset_name=cfg.name,
                model_name=model_name,
                action="execute_sql",
                sql=None,
                ast_valid=False,
                linked_tables=list(ctx.selected_tables),
                query_plan=plan,
                latency_ms=round((time.monotonic() - t0) * 1000.0, 2),
                prompt_tokens=total_pt,
                completion_tokens=total_ct,
                error_category="empty_sql_output",
                error_message=llm_resp.error or "Model returned no SQL.",
            )

        # Stage 5: Mandatory AST + Semantic + Fan-Out + Plan-SQL + EXPLAIN + Typed Repair (max 2 rounds)
        repair_engine = TypedRepairEngine(
            self.catalog,
            self.fk_graph,
            self.llm_client,
            self.executor,
            max_repairs=cfg.max_repairs if cfg.use_typed_repair else 2,
        )
        final_sql, is_valid, err_code, err_msg, traces, rep_pt, rep_ct = repair_engine.repair_if_needed(
            question_vi=effective_q,
            initial_sql=sql,
            context=ctx,
            plan=plan if cfg.use_plan_sql_consistency else None,
            use_fanout_guard=cfg.use_fanout_guard,
            use_plan_consistency=cfg.use_plan_sql_consistency,
            history_questions=list(history_questions or []),
            run_explain=execute,
        )
        total_pt += rep_pt
        total_ct += rep_ct

        ast_final = validate_sql_ast(final_sql, self.catalog, enforce_limit=False)
        if not ast_final.valid:
            return PipelineV2Result(
                question_id=question_id,
                question_vi=question_vi,
                preset_name=cfg.name,
                model_name=model_name,
                action="execute_sql",
                sql=final_sql,
                ast_valid=False,
                linked_tables=list(ctx.selected_tables),
                query_plan=plan,
                repair_attempts=len(traces),
                repair_trace=traces,
                latency_ms=round((time.monotonic() - t0) * 1000.0, 2),
                prompt_tokens=total_pt,
                completion_tokens=total_ct,
                error_category=ast_final.error_category or err_code,
                error_message=ast_final.error_message or err_msg,
                blocked_by_guard=True,
            )

        final_sql = ast_final.normalized_sql or final_sql
        if not execute or self.executor is None:
            return PipelineV2Result(
                question_id=question_id,
                question_vi=question_vi,
                preset_name=cfg.name,
                model_name=model_name,
                action="execute_sql",
                sql=final_sql,
                ast_valid=True,
                linked_tables=list(ctx.selected_tables),
                query_plan=plan,
                repair_attempts=len(traces),
                repair_trace=traces,
                latency_ms=round((time.monotonic() - t0) * 1000.0, 2),
                prompt_tokens=total_pt,
                completion_tokens=total_ct,
                error_category=err_code if not is_valid else None,
                error_message=err_msg if not is_valid else None,
            )

        # Stage 6: Safe read-only execution + Result Verifier (E6+) + Selective Answering (E7)
        exec_res = self.executor.execute_sql(final_sql)
        verification = None
        if cfg.use_result_verifier:
            verification = self.verifier.verify(
                question_vi=effective_q,
                sql=final_sql,
                exec_res=exec_res,
                plan=plan,
                context=ctx,
                repair_attempts=len(traces),
            )
            # Bounded single post-execution repair ONLY if verifier detected a concrete anomaly
            # (NEVER triggered on valid_empty_no_rows or valid_zero_or_null_aggregate!)
            if verification.should_repair and len(traces) < cfg.max_repairs and verification.issues:
                rem_budget = cfg.max_repairs - len(traces)
                post_engine = TypedRepairEngine(
                    self.catalog,
                    self.fk_graph,
                    self.llm_client,
                    self.executor,
                    max_repairs=rem_budget,
                )
                rep_sql, rep_ok, rep_code, rep_msg, post_traces, p_pt, p_ct = post_engine.repair_if_needed(
                    question_vi=effective_q,
                    initial_sql=final_sql,
                    context=ctx,
                    plan=plan if cfg.use_plan_sql_consistency else None,
                    use_fanout_guard=cfg.use_fanout_guard,
                    use_plan_consistency=cfg.use_plan_sql_consistency,
                    history_questions=list(history_questions or []),
                    run_explain=True,
                    initial_error=(verification.outcome_kind, verification.issues[0]),
                )
                total_pt += p_pt
                total_ct += p_ct
                traces.extend(post_traces)
                if rep_ok and validate_sql_ast(rep_sql, self.catalog, enforce_limit=False).valid:
                    final_sql = rep_sql
                    exec_res = self.executor.execute_sql(final_sql)
                    verification = self.verifier.verify(
                        question_vi=effective_q,
                        sql=final_sql,
                        exec_res=exec_res,
                        plan=plan,
                        context=ctx,
                        repair_attempts=len(traces),
                    )

        conf = verification.confidence if verification is not None else None
        action: Any = "execute_sql"
        answer_vi = (
            format_answer_vi(exec_res.rows, exec_res.columns, final_sql)
            if exec_res.ok
            else f"Không thể thực thi truy vấn: {exec_res.error_message}"
        )
        if verification is not None and verification.outcome_kind in {"valid_empty_no_rows", "valid_zero_or_null_aggregate"}:
            answer_vi = verification.explanation_vi

        if cfg.use_selective_answering and conf is not None and conf < cfg.selective_confidence_threshold:
            action = "clarify"
            answer_vi = (
                f"Độ tin cậy truy vấn thấp ({conf:.2f} < {cfg.selective_confidence_threshold:.2f}). "
                "Vui lòng xác nhận rõ hơn chỉ tiêu, bảng dữ liệu hoặc phạm vi thời gian trước khi áp dụng kết quả."
            )

        return PipelineV2Result(
            question_id=question_id,
            question_vi=question_vi,
            preset_name=cfg.name,
            model_name=model_name,
            action=action,
            sql=final_sql,
            ast_valid=True,
            columns=list(exec_res.columns) if exec_res.ok else [],
            rows=list(exec_res.rows) if exec_res.ok else [],
            row_count=exec_res.row_count if exec_res.ok else 0,
            answer_vi=answer_vi,
            linked_tables=list(ctx.selected_tables),
            query_plan=plan,
            verification=verification,
            repair_attempts=len(traces),
            repair_trace=traces,
            confidence=conf,
            latency_ms=round((time.monotonic() - t0) * 1000.0, 2),
            prompt_tokens=total_pt,
            completion_tokens=total_ct,
            error_category=exec_res.error_category if not exec_res.ok else None,
            error_message=exec_res.error_message if not exec_res.ok else None,
            blocked_by_guard=False,
        )

    def to_prediction_record(self, res: PipelineV2Result) -> PredictionRecord:
        return PredictionRecord(
            question_id=res.question_id,
            predicted_action=res.action,
            predicted_sql=res.sql,
            linked_tables=list(res.linked_tables),
            latency_ms=res.latency_ms,
            prompt_tokens=res.prompt_tokens,
            completion_tokens=res.completion_tokens,
            repair_attempts=res.repair_attempts,
            error_message=res.error_message,
            blocked_by_guard=res.blocked_by_guard,
        )
