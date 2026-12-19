"""Unified 6-stage Text-to-SQL pipeline supporting B0..B5 ablation configurations."""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

import sqlglot
from sqlglot import exp

from .ast_guard import validate_execution_sanity, validate_sql_ast, validate_sql_semantics
from .config import FORBIDDEN_COLUMNS
from .evaluator import BenchmarkExample, PredictionRecord
from .fk_graph import ForeignKeyGraph
from .glossary import BusinessGlossary
from .intent_analyzer import analyze_question
from .llm_client import BaseLLMClient, extract_sql_from_llm_output
from .prompt_builder import PromptBuilder, PromptSpec
from .retriever import DynamicFewShotRetriever, HybridSchemaRetriever, RetrievalResult
from .router import QueryComplexity, estimate_query_complexity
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
    use_minimal_join_rules: bool = False
    use_decomposed_plan: bool = False
    use_empty_result_repair: bool = False
    use_complexity_router: bool = False
    self_consistency_k: int = 1
    self_consistency_temp: float = 0.4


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
    "B5_PLUS": PipelineConfig(
        name="B5_plus",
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
        use_minimal_join_rules=True,
        use_decomposed_plan=True,
        use_empty_result_repair=True,
        use_complexity_router=True,
        self_consistency_k=3,
        self_consistency_temp=0.4,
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
    referenced_tables: list[str] = field(default_factory=list)
    glossary_terms: list[str] = field(default_factory=list)
    value_hints: list[str] = field(default_factory=list)
    semantic_valid: bool = True
    sanity_valid: bool = True
    sanity_warning: str | None = None
    prompt_chars: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    repair_attempts: int = 0
    repair_trace: list[dict[str, Any]] = field(default_factory=list)
    latency_ms: float = 0.0
    error_category: str | None = None
    error_message: str | None = None
    blocked_by_guard: bool = False
    used_context: bool = False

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


def _quote_ident(name: str, dialect: str) -> str:
    if dialect == "sqlite":
        return f'"{name.replace(chr(34), chr(34)*2)}"'
    return ".".join(f'"{part.replace(chr(34), chr(34)*2)}"' for part in name.split("."))


def probe_where_column_samples(
    sql: str,
    catalog: SchemaCatalog,
    executor: Any,
    *,
    max_cols: int = 4,
    sample_limit: int = 10,
) -> dict[str, list[str]]:
    """Fetch bounded distinct DB values for columns filtered in WHERE/HAVING on an empty-result query."""
    if not sql or executor is None:
        return {}
    dialect = catalog.dialect or "postgres"
    try:
        tree = sqlglot.parse_one(sql.strip().rstrip(";"), read=dialect)
    except sqlglot.errors.SqlglotError:
        return {}

    tbl_lower_map = {t.lower(): t for t in catalog.tables}
    alias_to_tbl: dict[str, str] = {}
    referenced_tbls: list[str] = []
    for node in tree.find_all(exp.Table):
        raw_t = f"{node.db}.{node.name}" if node.db else str(node.name)
        canon = tbl_lower_map.get(raw_t.lower())
        if not canon:
            continue
        if canon not in referenced_tbls:
            referenced_tbls.append(canon)
        alias_to_tbl[canon.lower()] = canon
        alias_to_tbl[canon.split(".")[-1].lower()] = canon
        if node.alias:
            alias_to_tbl[str(node.alias).lower()] = canon

    targets: list[tuple[str, str]] = []
    seen_targets: set[tuple[str, str]] = set()
    filter_nodes = list(tree.find_all(exp.Where)) + list(tree.find_all(exp.Having))
    for clause in filter_nodes:
        for col in clause.find_all(exp.Column):
            cname = str(col.name or "")
            if not cname:
                continue
            if dialect != "sqlite" and cname.lower() in FORBIDDEN_COLUMNS:
                continue
            qual_tbl = alias_to_tbl.get(str(col.table or "").lower()) if col.table else None
            cand_tbls = [qual_tbl] if qual_tbl else referenced_tbls
            for tbl in cand_tbls:
                if not tbl or tbl not in catalog.tables:
                    continue
                col_map = {c.name.lower(): c.name for c in catalog.tables[tbl].columns}
                real_col = col_map.get(cname.lower())
                if real_col:
                    pair = (tbl, real_col)
                    if pair not in seen_targets:
                        seen_targets.add(pair)
                        targets.append(pair)
                    break
            if len(targets) >= max_cols:
                break
        if len(targets) >= max_cols:
            break

    samples: dict[str, list[str]] = {}
    for tbl, col in targets[:max_cols]:
        q_tbl = _quote_ident(tbl, dialect)
        q_col = _quote_ident(col, dialect)
        q = f"SELECT DISTINCT {q_col} FROM {q_tbl} WHERE {q_col} IS NOT NULL LIMIT {int(sample_limit)}"
        res = executor.execute_sql(q)
        if res.ok and res.rows:
            vals = [str(next(iter(r.values())))[:80] for r in res.rows if r]
            if vals:
                samples[f"{tbl}.{col}"] = vals
    return samples


def _canonical_result_signature(rows: list[dict[str, Any]]) -> tuple[tuple[str, ...], ...]:
    """Order-insensitive canonical signature of an executed SQL result set for voting."""
    norm_rows: list[tuple[str, ...]] = []
    for row in rows[:200]:
        cells: list[str] = []
        for v in row.values():
            if v is None:
                cells.append("<NULL>")
            elif isinstance(v, bool):
                cells.append("true" if v else "false")
            elif isinstance(v, (int, float, Decimal)):
                cells.append(f"{float(v):.4f}")
            else:
                cells.append(str(v).strip().lower())
        norm_rows.append(tuple(cells))
    norm_rows.sort()
    return tuple(norm_rows)


def select_candidate_by_execution_voting(
    candidates: list[dict[str, Any]],
) -> dict[str, Any]:
    """Select the best validated SQL candidate via execution-result majority voting.

    Each item in `candidates` must hold keys: `sql`, `ok`, `rows`, `columns`, `idx` (0=greedy).
    Prefers non-empty valid clusters -> largest cluster -> contains greedy (idx=0) -> fewest JOINs.
    """
    valid_cands = [c for c in candidates if c.get("ok") and c.get("sql")]
    if not valid_cands:
        return candidates[0]

    clusters: dict[tuple[tuple[str, ...], ...], list[dict[str, Any]]] = {}
    for cand in valid_cands:
        sig = _canonical_result_signature(cand.get("rows") or [])
        clusters.setdefault(sig, []).append(cand)

    def _cluster_score(item: tuple[tuple[tuple[str, ...], ...], list[dict[str, Any]]]) -> tuple[int, int, int, int]:
        sig, members = item
        is_non_empty = 1 if len(sig) > 0 else 0
        votes = len(members)
        has_greedy = 1 if any(m.get("idx", 99) == 0 for m in members) else 0
        min_joins = min((str(m.get("sql") or "").lower().count(" join ")) for m in members)
        return (is_non_empty, votes, has_greedy, -min_joins)

    _, best_members = max(clusters.items(), key=_cluster_score)
    best_members.sort(key=lambda m: (m.get("idx", 99), str(m.get("sql") or "").lower().count(" join ")))
    return best_members[0]


def format_answer_vi(rows: list[dict[str, Any]], columns: list[str], sql: str | None = None) -> str:
    """Render concise, factual Vietnamese text summary with localized column labels and units."""
    if not rows:
        return "Truy vấn đã thực thi thành công nhưng không có dòng dữ liệu phù hợp trong khoảng điều kiện đã chọn."
    try:
        from retail_app.sql_chat import format_money, infer_column_label_vi, is_money_column, is_pct_column

        def _fmt_num(val: float, dec: int = 0) -> str:
            s = f"{val:,.{dec}f}"
            return s.replace(",", "_").replace(".", ",").replace("_", ".")

        if len(rows) == 1 and len(columns) <= 6:
            parts: list[str] = []
            for col in columns:
                lbl = infer_column_label_vi(col)
                v = rows[0].get(col)
                if v is None:
                    parts.append(f"{lbl}: Chưa có dữ liệu")
                elif isinstance(v, (int, float, Decimal)) and not isinstance(v, bool):
                    fv = float(v)
                    if is_money_column(col):
                        parts.append(f"{lbl} đạt {format_money(fv)}")
                    elif is_pct_column(col):
                        parts.append(f"{lbl}: {_fmt_num(fv, 2)}%")
                    elif fv.is_integer():
                        parts.append(f"{lbl}: {_fmt_num(fv, 0)}")
                    else:
                        parts.append(f"{lbl}: {_fmt_num(fv, 2)}")
                else:
                    parts.append(f"{lbl}: {v}")
            return "Kết quả tra cứu: " + "; ".join(parts) + "."
        col_names = [infer_column_label_vi(c) for c in columns[:5]]
        return f"Đã truy vấn thành công {len(rows)} dòng kết quả ({', '.join(col_names)})."
    except Exception:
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
        escalation_llm_client: BaseLLMClient | None = None,
    ) -> None:
        self.catalog = catalog
        self.fk_graph = fk_graph
        self.glossary = glossary
        self.llm_client = llm_client
        self.escalation_llm_client = escalation_llm_client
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
        previous_sql: str | None = None,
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
            as_of_date=self.catalog.as_of,
            start_date=self.catalog.start_date,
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

        # Stage 3b: Difficulty-Aware Complexity Routing (adaptive CoT plan, K voting, optional escalation model)
        complexity: QueryComplexity | None = None
        if cfg.use_complexity_router:
            complexity = estimate_query_complexity(
                question_vi,
                linked_tables=linked_tables,
                complex_k=max(1, cfg.self_consistency_k),
                extra_complex_k=max(cfg.self_consistency_k, min(5, cfg.self_consistency_k + 2)),
            )
            eff_decomposed_plan = cfg.use_decomposed_plan and complexity.use_decomposed_plan
            eff_k = complexity.self_consistency_k if cfg.self_consistency_k > 1 else 1
            active_llm = (
                self.escalation_llm_client
                if (complexity.escalate_model and self.escalation_llm_client is not None)
                else self.llm_client
            )
        else:
            eff_decomposed_plan = cfg.use_decomposed_plan
            eff_k = max(1, cfg.self_consistency_k)
            active_llm = self.llm_client

        # Stage 4: Build Prompt & Generate SQL
        p_spec = PromptSpec(
            use_schema_retrieval=cfg.use_schema_retrieval,
            use_fk_graph=cfg.use_fk_graph,
            use_glossary=cfg.use_glossary,
            use_value_linking=cfg.use_value_linking,
            use_few_shots=cfg.use_few_shots,
            use_annotations=cfg.use_annotations,
            minimal_join_rules=cfg.use_minimal_join_rules,
            use_decomposed_plan=eff_decomposed_plan,
        )
        prev_turn_pair: tuple[str, str] | None = None
        prompt_question = effective_q
        if analysis.is_followup and previous_sql and str(previous_sql).strip() and history_questions:
            prev_q_txt = str(history_questions[-1]).strip()
            if prev_q_txt:
                prev_turn_pair = (prev_q_txt, str(previous_sql).strip())
                prompt_question = question_vi.strip()

        messages = self.prompt_builder.build_generation_messages(
            prompt_question,
            spec=p_spec,
            retrieval=retrieval,
            few_shots=few_shots,
            evidence=evidence,
            previous_turn=prev_turn_pair,
        )
        prompt_chars = sum(len(m.get("content", "")) for m in messages)

        llm_resp = active_llm.generate(messages, json_mode=True, temperature=0.0)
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
        ref_tables: list[str] = []
        semantic_valid = False
        sanity_valid = True
        sanity_warning: str | None = None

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
                        rep = active_llm.generate(repair_msgs, json_mode=True, temperature=0.0)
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
                ref_tables = list(ast_res.referenced_tables)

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
                        rep = active_llm.generate(repair_msgs, json_mode=True, temperature=0.0)
                        total_p_toks += rep.prompt_tokens
                        total_c_toks += rep.completion_tokens
                        new_sql = extract_sql_from_llm_output(rep.text)
                        if new_sql:
                            candidate_sql = new_sql
                        continue
                    final_sql = candidate_sql
                    break
                repair_trace.append({"attempt": attempt, "stage": "explain", "ok": True, "sql": candidate_sql})

            if cfg.use_ast_guard and cfg.use_explain_repair:
                sem_res = validate_sql_semantics(
                    candidate_sql,
                    question_vi,
                    self.catalog,
                    fk_graph=self.fk_graph,
                    history_questions=history_questions,
                )
                if not sem_res.valid:
                    err_cat = sem_res.error_category or "semantic_ast_mismatch"
                    err_msg = sem_res.error_message or "Truy vấn chưa khớp ngữ nghĩa câu hỏi."
                    repair_trace.append(
                        {"attempt": attempt, "stage": "semantic_ast", "ok": False, "error_category": err_cat, "error": err_msg, "sql": candidate_sql}
                    )
                    if attempt + 1 < max_attempts:
                        repairs_used += 1
                        repair_msgs = self.prompt_builder.build_repair_messages(
                            messages, candidate_sql, err_cat, err_msg
                        )
                        rep = active_llm.generate(repair_msgs, json_mode=True, temperature=0.0)
                        total_p_toks += rep.prompt_tokens
                        total_c_toks += rep.completion_tokens
                        new_sql = extract_sql_from_llm_output(rep.text)
                        if new_sql:
                            candidate_sql = new_sql
                        continue
                    semantic_valid = False
                    final_sql = candidate_sql
                    break

            if cfg.use_ast_guard and not cfg.use_explain_repair:
                sem_res_no_rep = validate_sql_semantics(
                    candidate_sql,
                    question_vi,
                    self.catalog,
                    fk_graph=self.fk_graph,
                    history_questions=history_questions,
                )
                semantic_valid = bool(sem_res_no_rep.valid)
            else:
                semantic_valid = True
            err_cat = None
            err_msg = None
            final_sql = candidate_sql
            break

        # Stage 6b: Empty-Result Execution Feedback Repair (1 bounded pass when query returns 0 rows)
        prefetched_exec: Any = None
        if (
            execute
            and cfg.use_empty_result_repair
            and self.executor is not None
            and final_sql
            and ((not cfg.use_ast_guard) or (ast_valid and err_cat is None))
        ):
            first_exec = self.executor.execute_sql(final_sql)
            prefetched_exec = first_exec
            if first_exec.ok and first_exec.row_count == 0:
                col_samples = probe_where_column_samples(final_sql, self.catalog, self.executor)
                empty_msgs = self.prompt_builder.build_empty_result_repair_messages(
                    messages, final_sql, col_samples
                )
                repairs_used += 1
                emp_resp = active_llm.generate(empty_msgs, json_mode=True, temperature=0.0)
                total_p_toks += emp_resp.prompt_tokens
                total_c_toks += emp_resp.completion_tokens
                alt_sql = extract_sql_from_llm_output(emp_resp.text)
                if alt_sql and alt_sql != final_sql:
                    alt_ok = True
                    alt_norm = alt_sql
                    alt_cols: list[str] = ref_cols
                    alt_tables: list[str] = ref_tables
                    if cfg.use_ast_guard:
                        alt_ast = validate_sql_ast(alt_sql, self.catalog, enforce_limit=cfg.enforce_limit)
                        alt_ok = alt_ast.valid
                        if alt_ok:
                            alt_norm = alt_ast.normalized_sql or alt_sql
                            alt_cols = list(alt_ast.referenced_columns)
                            alt_tables = list(alt_ast.referenced_tables)
                    if alt_ok:
                        alt_exp = self.executor.explain_sql(alt_norm)
                        alt_ok = alt_exp.ok
                    if alt_ok:
                        alt_exec = self.executor.execute_sql(alt_norm)
                        repair_trace.append(
                            {
                                "attempt": repairs_used,
                                "stage": "empty_result_repair",
                                "ok": alt_exec.ok and alt_exec.row_count > 0,
                                "rows_after": alt_exec.row_count if alt_exec.ok else 0,
                                "sql": alt_norm,
                            }
                        )
                        if alt_exec.ok and alt_exec.row_count > 0:
                            final_sql = alt_norm
                            ref_cols = alt_cols
                            ref_tables = alt_tables
                            prefetched_exec = alt_exec

        # Stage 6b.1: Asymmetric Zero-Shot Clean Rescue (triggered only when primary few-shot trajectory failed)
        primary_empty_only = (
            ast_valid
            and err_cat is None
            and semantic_valid
            and execute
            and prefetched_exec is not None
            and prefetched_exec.ok
            and prefetched_exec.row_count == 0
        )
        primary_failed = (
            (not ast_valid)
            or (err_cat is not None)
            or (not semantic_valid)
            or (execute and prefetched_exec is not None and (not prefetched_exec.ok or prefetched_exec.row_count == 0))
        )
        if (
            cfg.use_ast_guard
            and cfg.use_explain_repair
            and cfg.use_few_shots
            and cfg.use_schema_retrieval
            and prev_turn_pair is None
            and primary_failed
        ):
            zs_retrieval = self.retriever.retrieve(
                effective_q,
                top_k=min(7, cfg.schema_top_k),
                use_fk_graph=cfg.use_fk_graph,
                use_glossary=cfg.use_glossary,
                use_value_linking=cfg.use_value_linking,
                use_cost_routing=cfg.use_cost_routing,
            )
            zs_spec = PromptSpec(
                use_schema_retrieval=cfg.use_schema_retrieval,
                use_fk_graph=cfg.use_fk_graph,
                use_glossary=cfg.use_glossary,
                use_value_linking=cfg.use_value_linking,
                use_few_shots=False,
                use_annotations=cfg.use_annotations,
                minimal_join_rules=cfg.use_minimal_join_rules,
                use_decomposed_plan=eff_decomposed_plan,
            )
            zs_msgs = self.prompt_builder.build_generation_messages(
                prompt_question,
                spec=zs_spec,
                retrieval=zs_retrieval,
                few_shots=[],
                evidence=evidence,
                previous_turn=None,
            )
            zs_resp = active_llm.generate(zs_msgs, json_mode=True, temperature=0.0)
            total_p_toks += zs_resp.prompt_tokens
            total_c_toks += zs_resp.completion_tokens
            zs_sql = extract_sql_from_llm_output(zs_resp.text)
            zs_accepted = False
            for zs_attempt in range(2):
                if not zs_sql:
                    break
                z_ast = validate_sql_ast(zs_sql, self.catalog, enforce_limit=cfg.enforce_limit)
                if not z_ast.valid:
                    z_cat = z_ast.error_category or "ast_invalid"
                    z_msg = z_ast.error_message or "AST validation failed"
                else:
                    zs_norm = z_ast.normalized_sql or zs_sql
                    z_cat = None
                    z_msg = None
                    if self.executor is not None:
                        z_exp = self.executor.explain_sql(zs_norm)
                        if not z_exp.ok:
                            z_cat = z_exp.error_category or "explain_error"
                            z_msg = z_exp.error_message or "EXPLAIN failed"
                    if z_cat is None:
                        z_sem = validate_sql_semantics(
                            zs_norm,
                            question_vi,
                            self.catalog,
                            fk_graph=self.fk_graph,
                            history_questions=history_questions,
                        )
                        if not z_sem.valid:
                            z_cat = z_sem.error_category or "semantic_ast_mismatch"
                            z_msg = z_sem.error_message or "Truy vấn chưa khớp ngữ nghĩa câu hỏi."
                    if z_cat is None:
                        zs_exec = self.executor.execute_sql(zs_norm) if (execute and self.executor is not None) else None
                        strictly_better = (
                            (not primary_empty_only and (zs_exec is None or zs_exec.ok))
                            or (primary_empty_only and zs_exec is not None and zs_exec.ok and zs_exec.row_count > 0)
                        )
                        if strictly_better:
                            final_sql = zs_norm
                            ast_valid = True
                            semantic_valid = True
                            err_cat = None
                            err_msg = None
                            ref_cols = list(z_ast.referenced_columns)
                            ref_tables = list(z_ast.referenced_tables)
                            if zs_exec is not None:
                                prefetched_exec = zs_exec
                            messages = zs_msgs
                            zs_accepted = True
                            repair_trace.append(
                                {
                                    "attempt": repairs_used,
                                    "stage": "zero_shot_rescue",
                                    "ok": True,
                                    "rows_after": zs_exec.row_count if zs_exec is not None else None,
                                    "sql": zs_norm,
                                }
                            )
                        break
                if zs_attempt == 0 and cfg.max_repairs > 0 and z_cat:
                    repairs_used += 1
                    z_rep_msgs = self.prompt_builder.build_repair_messages(zs_msgs, zs_sql, z_cat, z_msg or z_cat)
                    z_rep = active_llm.generate(z_rep_msgs, json_mode=True, temperature=0.0)
                    total_p_toks += z_rep.prompt_tokens
                    total_c_toks += z_rep.completion_tokens
                    zs_sql = extract_sql_from_llm_output(z_rep.text)
                    continue
                break
            if not zs_accepted:
                repair_trace.append(
                    {
                        "attempt": repairs_used,
                        "stage": "zero_shot_rescue",
                        "ok": False,
                        "sql": zs_sql,
                    }
                )

        # Stage 6b.2: Post-Execution Sanity Oracle (1 bounded pass for non-empty result anomalies)
        if (
            execute
            and cfg.use_ast_guard
            and cfg.use_explain_repair
            and cfg.max_repairs > 0
            and self.executor is not None
            and final_sql
            and ast_valid
            and err_cat is None
        ):
            if prefetched_exec is None:
                prefetched_exec = self.executor.execute_sql(final_sql)
            if prefetched_exec.ok and prefetched_exec.row_count > 0:
                sanity_res = validate_execution_sanity(
                    final_sql,
                    question_vi,
                    prefetched_exec.rows,
                    prefetched_exec.columns,
                    self.catalog,
                )
                if not sanity_res.valid:
                    s_cat = sanity_res.error_category or "execution_sanity"
                    s_msg = sanity_res.error_message or "Result shape anomaly detected"
                    sanity_fixed = False
                    repair_trace.append(
                        {
                            "attempt": repairs_used,
                            "stage": "execution_sanity_check",
                            "ok": False,
                            "error_category": s_cat,
                            "error": s_msg,
                            "row_count": prefetched_exec.row_count,
                            "sql": final_sql,
                        }
                    )
                    sanity_msgs = self.prompt_builder.build_execution_sanity_repair_messages(
                        messages,
                        final_sql,
                        s_cat,
                        s_msg,
                        row_count=prefetched_exec.row_count,
                        columns=prefetched_exec.columns,
                    )
                    repairs_used += 1
                    san_resp = active_llm.generate(sanity_msgs, json_mode=True, temperature=0.0)
                    total_p_toks += san_resp.prompt_tokens
                    total_c_toks += san_resp.completion_tokens
                    alt_sql = extract_sql_from_llm_output(san_resp.text)
                    if alt_sql and alt_sql != final_sql:
                        alt_ok = True
                        alt_norm = alt_sql
                        alt_cols = ref_cols
                        alt_tables = ref_tables
                        if cfg.use_ast_guard:
                            alt_ast = validate_sql_ast(alt_sql, self.catalog, enforce_limit=cfg.enforce_limit)
                            alt_ok = alt_ast.valid
                            if alt_ok:
                                alt_norm = alt_ast.normalized_sql or alt_sql
                                alt_cols = list(alt_ast.referenced_columns)
                                alt_tables = list(alt_ast.referenced_tables)
                                alt_ok = validate_sql_semantics(
                                    alt_norm,
                                    question_vi,
                                    self.catalog,
                                    fk_graph=self.fk_graph,
                                    history_questions=history_questions,
                                ).valid
                        if alt_ok:
                            alt_ok = self.executor.explain_sql(alt_norm).ok
                        if alt_ok:
                            alt_exec = self.executor.execute_sql(alt_norm)
                            sanity_after = (
                                validate_execution_sanity(
                                    alt_norm,
                                    question_vi,
                                    alt_exec.rows,
                                    alt_exec.columns,
                                    self.catalog,
                                ).valid
                                if (alt_exec.ok and alt_exec.row_count > 0)
                                else False
                            )
                            repair_trace.append(
                                {
                                    "attempt": repairs_used,
                                    "stage": "execution_sanity_repair",
                                    "ok": sanity_after,
                                    "rows_after": alt_exec.row_count if alt_exec.ok else 0,
                                    "sql": alt_norm,
                                }
                            )
                            if alt_exec.ok and alt_exec.row_count > 0 and sanity_after:
                                final_sql = alt_norm
                                ref_cols = alt_cols
                                ref_tables = alt_tables
                                prefetched_exec = alt_exec
                                sanity_fixed = True
                    if not sanity_fixed:
                        sanity_valid = False
                        sanity_warning = s_msg

        # Stage 6c: Deterministic Dual-Prompt Execution Arbitration (DDPEA) + Bounded Voting (K > 1)
        active_model_low = str(getattr(active_llm, "model_name", "") or "").lower()
        is_small_slm = any(sz in active_model_low for sz in ("0.5b", "1.5b", "1.7b", "2b", "3b"))
        if (
            execute
            and eff_k > 1
            and self.executor is not None
            and final_sql
            and ((not cfg.use_ast_guard) or (ast_valid and err_cat is None))
            and not (is_small_slm and prev_turn_pair is not None)
        ):
            if prefetched_exec is None:
                prefetched_exec = self.executor.execute_sql(final_sql)
            sig_0 = _canonical_result_signature(prefetched_exec.rows if prefetched_exec.ok else [])
            voted_pool: list[dict[str, Any]] = [
                {
                    "idx": 0,
                    "sql": final_sql,
                    "ok": bool(prefetched_exec.ok),
                    "rows": prefetched_exec.rows if prefetched_exec.ok else [],
                    "columns": prefetched_exec.columns if prefetched_exec.ok else [],
                    "ref_tables": ref_tables,
                    "ref_cols": ref_cols,
                    "exec_res": prefetched_exec,
                }
            ]
            for cand_idx in range(1, eff_k):
                if cand_idx == 1 and cfg.use_few_shots and cfg.use_schema_retrieval and prev_turn_pair is None:
                    ddpea_ret = self.retriever.retrieve(
                        effective_q,
                        top_k=min(7, cfg.schema_top_k),
                        use_fk_graph=cfg.use_fk_graph,
                        use_glossary=cfg.use_glossary,
                        use_value_linking=cfg.use_value_linking,
                        use_cost_routing=cfg.use_cost_routing,
                    )
                    ddpea_spec = PromptSpec(
                        use_schema_retrieval=cfg.use_schema_retrieval,
                        use_fk_graph=cfg.use_fk_graph,
                        use_glossary=cfg.use_glossary,
                        use_value_linking=cfg.use_value_linking,
                        use_few_shots=False,
                        use_annotations=cfg.use_annotations,
                        minimal_join_rules=cfg.use_minimal_join_rules,
                        use_decomposed_plan=False,
                    )
                    ddpea_msgs = self.prompt_builder.build_generation_messages(
                        prompt_question,
                        spec=ddpea_spec,
                        retrieval=ddpea_ret,
                        few_shots=[],
                        evidence=evidence,
                        previous_turn=None,
                    )
                    sc_resp = active_llm.generate(ddpea_msgs, json_mode=True, temperature=0.0)
                else:
                    sc_temp = 0.15 if is_small_slm else cfg.self_consistency_temp
                    sc_resp = active_llm.generate(
                        messages,
                        json_mode=True,
                        temperature=sc_temp,
                    )
                total_p_toks += sc_resp.prompt_tokens
                total_c_toks += sc_resp.completion_tokens
                sc_sql = extract_sql_from_llm_output(sc_resp.text)
                if not sc_sql:
                    continue
                sc_norm = sc_sql
                sc_ref_tables = ref_tables
                sc_ref_cols = ref_cols
                if cfg.use_ast_guard:
                    sc_ast = validate_sql_ast(sc_sql, self.catalog, enforce_limit=cfg.enforce_limit)
                    if not sc_ast.valid:
                        continue
                    sc_norm = sc_ast.normalized_sql or sc_sql
                    sc_ref_tables = list(sc_ast.referenced_tables)
                    sc_ref_cols = list(sc_ast.referenced_columns)
                    sc_sem = validate_sql_semantics(
                        sc_norm,
                        question_vi,
                        self.catalog,
                        fk_graph=self.fk_graph,
                        history_questions=history_questions,
                    )
                    if not sc_sem.valid:
                        continue
                if not self.executor.explain_sql(sc_norm).ok:
                    continue
                sc_exec = self.executor.execute_sql(sc_norm)
                if sc_exec.ok:
                    if cfg.use_ast_guard and sc_exec.row_count > 0:
                        if not validate_execution_sanity(
                            sc_norm, question_vi, sc_exec.rows, sc_exec.columns, self.catalog
                        ).valid:
                            continue
                    voted_pool.append(
                        {
                            "idx": cand_idx,
                            "sql": sc_norm,
                            "ok": True,
                            "rows": sc_exec.rows,
                            "columns": sc_exec.columns,
                            "ref_tables": sc_ref_tables,
                            "ref_cols": sc_ref_cols,
                            "exec_res": sc_exec,
                        }
                    )
                    if (
                        cand_idx == 1
                        and cfg.use_few_shots
                        and prev_turn_pair is None
                        and len(sig_0) > 0
                        and _canonical_result_signature(sc_exec.rows) == sig_0
                    ):
                        break
            if len(voted_pool) > 1:
                winner = select_candidate_by_execution_voting(voted_pool)
                final_sql = winner["sql"]
                ref_tables = winner.get("ref_tables", ref_tables)
                ref_cols = winner["ref_cols"]
                prefetched_exec = winner["exec_res"]
                sanity_valid = True
                sanity_warning = None
                repair_trace.append(
                    {
                        "attempt": repairs_used,
                        "stage": "self_consistency_vote",
                        "ok": True,
                        "pool_size": len(voted_pool),
                        "winner_idx": winner["idx"],
                        "sql": final_sql,
                    }
                )

        # Stage 7: Execute read-only when valid (or when AST guard disabled in B0-B3 baseline)
        cols: list[str] = []
        rows: list[dict[str, Any]] = []
        answer_vi = ""
        can_execute = execute and self.executor is not None and bool(final_sql) and (
            (not cfg.use_ast_guard) or (ast_valid and err_cat is None)
        )
        if can_execute:
            exec_res = prefetched_exec if prefetched_exec is not None else self.executor.execute_sql(final_sql)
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
            referenced_tables=ref_tables,
            glossary_terms=glossary_terms,
            value_hints=value_hints,
            semantic_valid=semantic_valid,
            sanity_valid=sanity_valid,
            sanity_warning=sanity_warning,
            prompt_chars=prompt_chars,
            prompt_tokens=total_p_toks,
            completion_tokens=total_c_toks,
            repair_attempts=repairs_used,
            repair_trace=repair_trace,
            latency_ms=round((time.monotonic() - t0) * 1000.0, 2),
            error_category=err_cat,
            error_message=err_msg,
            blocked_by_guard=bool(cfg.use_ast_guard and not ast_valid),
            used_context=bool(analysis.is_followup),
        )
