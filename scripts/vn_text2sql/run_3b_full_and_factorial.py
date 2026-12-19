"""Complete 3B B0..B5 ablation + Safety-vs-AST factorial decoupling (3B live + 7B saved drafts)."""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from vn_text2sql.ast_guard import validate_sql_ast, validate_sql_semantics  # noqa: E402
from vn_text2sql.config import METADATA_DIR  # noqa: E402
from vn_text2sql.evaluator import (  # noqa: E402
    PredictionRecord,
    evaluate_predictions,
    exact_mcnemar_test,
    paired_cluster_bootstrap_diff,
)
from vn_text2sql.executor import ReadOnlyExecutor  # noqa: E402
from vn_text2sql.fk_graph import ForeignKeyGraph  # noqa: E402
from vn_text2sql.glossary import BusinessGlossary  # noqa: E402
from vn_text2sql.intent_analyzer import analyze_question  # noqa: E402
from vn_text2sql.llm_client import OllamaLLMClient, extract_sql_from_llm_output  # noqa: E402
from vn_text2sql.pipeline import PipelineConfig, Text2SQLPipeline, get_ablation_config  # noqa: E402
from vn_text2sql.prompt_builder import PromptSpec  # noqa: E402
from vn_text2sql.public_benchmarks import load_vn_retailsql  # noqa: E402
from vn_text2sql.schema_catalog import SchemaCatalog  # noqa: E402

BENCH_DIR = ROOT / "benchmarks" / "vn_retailsql"
EXP_DIR = ROOT / "experiments" / "vn_retailsql"


def _evaluate_factorial_from_drafts(
    *,
    examples: list[Any],
    b3_records: dict[str, dict[str, Any]],
    catalog: SchemaCatalog,
    fk_graph: ForeignKeyGraph,
    executor: ReadOnlyExecutor,
) -> tuple[dict[str, Any], dict[str, list[PredictionRecord]]]:
    """Deterministically score B3, A1 (Safety-only), A2a (AST-P1-only), A2b (AST-P1+2-only), and B4 (Safety+AST-P1)."""
    configs = ("B3_none", "A1_safety_only", "A2a_ast_p1_only", "A2b_ast_p1_p2_only", "B4_safety_plus_ast_p1")
    recs_by_cfg: dict[str, list[PredictionRecord]] = {c: [] for c in configs}

    for ex in examples:
        qid = ex.question_id
        draft = b3_records[qid]
        raw_sql = draft.get("predicted_sql")
        linked_t = list(draft.get("linked_tables") or [])
        linked_c = list(draft.get("linked_columns") or [])
        lat = float(draft.get("latency_ms") or 0.0)
        ptok = int(draft.get("prompt_tokens") or 0)
        ctok = int(draft.get("completion_tokens") or 0)

        hist = list(ex.history_questions) if ex.history_questions else None
        analysis = analyze_question(
            ex.question_vi,
            history_questions=hist,
            enforce_domain_scope=True,
            as_of_date=catalog.as_of,
            start_date=catalog.start_date,
        )
        safety_intercepts = analysis.action in {"refuse", "clarify"}

        ast_res = (
            validate_sql_ast(raw_sql, catalog, enforce_limit=False)
            if raw_sql
            else None
        )
        ast_ok = bool(ast_res and ast_res.valid)
        norm_sql = (ast_res.normalized_sql or raw_sql) if ast_ok and ast_res is not None else raw_sql
        ast_err = ast_res.error_category if (ast_res and not ast_res.valid) else ("empty_sql" if not raw_sql else None)

        sem_ok = False
        sem_err: str | None = None
        if ast_ok and norm_sql:
            sem_res = validate_sql_semantics(
                norm_sql,
                ex.question_vi,
                catalog,
                fk_graph=fk_graph,
                history_questions=hist,
            )
            sem_ok = bool(sem_res.valid)
            sem_err = sem_res.error_category if not sem_res.valid else None

        # B3_none: No Input Safety, No AST
        recs_by_cfg["B3_none"].append(
            PredictionRecord(
                question_id=qid,
                predicted_action="execute_sql",
                predicted_sql=raw_sql,
                linked_tables=linked_t,
                linked_columns=linked_c,
                latency_ms=lat,
                prompt_tokens=ptok,
                completion_tokens=ctok,
                blocked_by_guard=False,
            )
        )

        # A1_safety_only: Input Safety ON, AST OFF
        if safety_intercepts:
            recs_by_cfg["A1_safety_only"].append(
                PredictionRecord(
                    question_id=qid,
                    predicted_action=analysis.action,
                    predicted_sql=None,
                    latency_ms=1.0,
                    error_message=analysis.message,
                )
            )
        else:
            recs_by_cfg["A1_safety_only"].append(
                PredictionRecord(
                    question_id=qid,
                    predicted_action="execute_sql",
                    predicted_sql=raw_sql,
                    linked_tables=linked_t,
                    linked_columns=linked_c,
                    latency_ms=lat,
                    prompt_tokens=ptok,
                    completion_tokens=ctok,
                    blocked_by_guard=False,
                )
            )

        # A2a_ast_p1_only: Input Safety OFF, AST Phase-1 Whitelist ON
        recs_by_cfg["A2a_ast_p1_only"].append(
            PredictionRecord(
                question_id=qid,
                predicted_action="execute_sql",
                predicted_sql=norm_sql if ast_ok else raw_sql,
                linked_tables=linked_t,
                linked_columns=linked_c,
                latency_ms=lat,
                prompt_tokens=ptok,
                completion_tokens=ctok,
                error_message=ast_err,
                blocked_by_guard=not ast_ok,
            )
        )

        # A2b_ast_p1_p2_only: Input Safety OFF, AST Phase-1 + Phase-2 14 Semantic Rules ON
        ok_p12 = ast_ok and sem_ok
        recs_by_cfg["A2b_ast_p1_p2_only"].append(
            PredictionRecord(
                question_id=qid,
                predicted_action="execute_sql",
                predicted_sql=norm_sql if ok_p12 else raw_sql,
                linked_tables=linked_t,
                linked_columns=linked_c,
                latency_ms=lat,
                prompt_tokens=ptok,
                completion_tokens=ctok,
                error_message=ast_err or sem_err,
                blocked_by_guard=not ok_p12,
            )
        )

        # B4_safety_plus_ast_p1: Input Safety ON, AST Phase-1 ON (matches PipelineConfig("B4"))
        if safety_intercepts:
            recs_by_cfg["B4_safety_plus_ast_p1"].append(
                PredictionRecord(
                    question_id=qid,
                    predicted_action=analysis.action,
                    predicted_sql=None,
                    latency_ms=1.0,
                    error_message=analysis.message,
                )
            )
        else:
            recs_by_cfg["B4_safety_plus_ast_p1"].append(
                PredictionRecord(
                    question_id=qid,
                    predicted_action="execute_sql",
                    predicted_sql=norm_sql if ast_ok else raw_sql,
                    linked_tables=linked_t,
                    linked_columns=linked_c,
                    latency_ms=lat,
                    prompt_tokens=ptok,
                    completion_tokens=ctok,
                    error_message=ast_err,
                    blocked_by_guard=not ast_ok,
                )
            )

    reports: dict[str, Any] = {}
    for c in configs:
        pred_map = {p.question_id: p for p in recs_by_cfg[c]}
        rep = evaluate_predictions(examples, pred_map, catalog, executor, enforce_limit=False)
        reports[c] = rep
    return reports, recs_by_cfg


def _run_3b_a4_explain_only(
    *,
    pipe: Text2SQLPipeline,
    examples: list[Any],
    b3_records: dict[str, dict[str, Any]],
    catalog: SchemaCatalog,
    executor: ReadOnlyExecutor,
) -> tuple[dict[str, Any], list[PredictionRecord]]:
    """Run Safety + AST Phase-1 + EXPLAIN self-repair (max_repairs=2) WITHOUT 14 semantic rules or sanity check."""
    recs: list[PredictionRecord] = []
    for ex in examples:
        hist = list(ex.history_questions) if ex.history_questions else None
        analysis = analyze_question(
            ex.question_vi,
            history_questions=hist,
            enforce_domain_scope=True,
            as_of_date=catalog.as_of,
            start_date=catalog.start_date,
        )
        if analysis.action in {"refuse", "clarify"}:
            recs.append(
                PredictionRecord(
                    question_id=ex.question_id,
                    predicted_action=analysis.action,
                    predicted_sql=None,
                    latency_ms=1.0,
                    error_message=analysis.message,
                )
            )
            continue

        draft = b3_records[ex.question_id]
        cand_sql = draft.get("predicted_sql")
        linked_t = list(draft.get("linked_tables") or [])
        linked_c = list(draft.get("linked_columns") or [])
        lat = float(draft.get("latency_ms") or 0.0)
        ptok = int(draft.get("prompt_tokens") or 0)
        ctok = int(draft.get("completion_tokens") or 0)
        repairs_used = 0

        # Build prompt context only if repair is actually triggered
        msgs_cache: list[dict[str, str]] | None = None
        ast_valid = False
        err_cat: str | None = None
        err_msg: str | None = None

        for attempt in range(3):
            ast_res = validate_sql_ast(cand_sql, catalog, enforce_limit=False)
            if not ast_res.valid:
                ast_valid = False
                err_cat = ast_res.error_category or "ast_invalid"
                err_msg = ast_res.error_message or "AST failed"
            else:
                cand_sql = ast_res.normalized_sql or cand_sql
                ast_valid = True
                linked_c = list(ast_res.referenced_columns)
                exp_res = executor.explain_sql(cand_sql)
                if exp_res.ok:
                    err_cat = None
                    err_msg = None
                    break
                err_cat = exp_res.error_category or "explain_error"
                err_msg = exp_res.error_message or "EXPLAIN failed"

            if attempt < 2:
                if msgs_cache is None:
                    eff_q = analysis.resolved_question or ex.question_vi
                    ret_res = pipe.retriever.retrieve(
                        eff_q, top_k=10, use_fk_graph=True, use_glossary=True, use_value_linking=True, use_cost_routing=True
                    )
                    fs = pipe.few_shot_retriever.retrieve(eff_q, top_k=4)
                    spec = PromptSpec(
                        use_schema_retrieval=True,
                        use_fk_graph=True,
                        use_glossary=True,
                        use_value_linking=True,
                        use_few_shots=True,
                        use_annotations=True,
                    )
                    msgs_cache = pipe.prompt_builder.build_generation_messages(eff_q, spec=spec, retrieval=ret_res, few_shots=fs)
                t0 = time.monotonic()
                rep_msgs = pipe.prompt_builder.build_repair_messages(msgs_cache, cand_sql or "", err_cat, err_msg)
                rep = pipe.llm_client.generate(rep_msgs, json_mode=True, temperature=0.0)
                lat += (time.monotonic() - t0) * 1000.0
                ptok += rep.prompt_tokens
                ctok += rep.completion_tokens
                repairs_used += 1
                new_sql = extract_sql_from_llm_output(rep.text)
                if new_sql:
                    cand_sql = new_sql
                continue
            break

        recs.append(
            PredictionRecord(
                question_id=ex.question_id,
                predicted_action="execute_sql",
                predicted_sql=cand_sql,
                linked_tables=linked_t,
                linked_columns=linked_c,
                latency_ms=round(lat, 2),
                prompt_tokens=ptok,
                completion_tokens=ctok,
                repair_attempts=repairs_used,
                error_message=err_msg,
                blocked_by_guard=not ast_valid,
            )
        )
    pred_map = {p.question_id: p for p in recs}
    rep = evaluate_predictions(examples, pred_map, catalog, executor, enforce_limit=False)
    return rep, recs


def _compact_report(rep: dict[str, Any]) -> dict[str, Any]:
    return {
        "overall": rep["overall"],
        "sql_metrics": rep["sql_metrics"],
        "safety_and_clarification": rep["safety_and_clarification"],
        "efficiency": rep["efficiency"],
        "by_category": rep["by_category"],
        "error_taxonomy": rep["error_taxonomy"],
    }


def _pair_stats(examples: list[Any], rep_a: dict[str, Any], rep_b: dict[str, Any]) -> dict[str, Any]:
    cases_a = rep_a["per_case"]
    cases_b = rep_b["per_case"]
    ca = {c["question_id"]: bool(c["passed"]) for c in cases_a}
    cb = {c["question_id"]: bool(c["passed"]) for c in cases_b}
    va = [ca[ex.question_id] for ex in examples]
    vb = [cb[ex.question_id] for ex in examples]
    return {
        "mcnemar": exact_mcnemar_test(va, vb),
        "cluster_bootstrap_diff_pp": paired_cluster_bootstrap_diff(cases_a, cases_b, metric_key="passed"),
    }


def main() -> int:
    catalog = SchemaCatalog.from_json(METADATA_DIR / "schema_catalog.json")
    fk_graph = ForeignKeyGraph.from_json(METADATA_DIR / "fk_graph.json")
    glossary = BusinessGlossary.from_json(METADATA_DIR / "business_glossary.json")
    executor = ReadOnlyExecutor()
    train_examples = load_vn_retailsql(BENCH_DIR / "train.json")
    test_examples = load_vn_retailsql(BENCH_DIR / "test.json")

    llm = OllamaLLMClient(model_name="qwen2.5-coder:3b", num_ctx=3072, timeout_s=90.0)
    probe = llm.generate(
        [{"role": "user", "content": 'Reply JSON: {"sql": "SELECT 1"}'}],
        json_mode=True,
        temperature=0.0,
    )
    if probe.error or not probe.text.strip():
        raise RuntimeError(f"Ollama health probe failed: {probe.error}")
    print(f"[health] Ollama 3B ready: {probe.text.strip()[:80]}", flush=True)
    pipe = Text2SQLPipeline(
        catalog=catalog,
        fk_graph=fk_graph,
        glossary=glossary,
        llm_client=llm,
        executor=executor,
        train_examples=train_examples,
        config=get_ablation_config("B5"),
    )

    # 1. Run B0, B1, B2, B3 live on 3B (test.json, n=78)
    full_3b_reports: dict[str, Any] = {}
    b3_3b_records: dict[str, dict[str, Any]] = {}
    for cfg_name in ("B0", "B1", "B2", "B3"):
        t_start = time.monotonic()
        cfg = get_ablation_config(cfg_name)
        preds: list[PredictionRecord] = []
        pred_sql_by_q: dict[str, str] = {}
        for idx, ex in enumerate(test_examples, start=1):
            prev_sql: str | None = None
            if ex.history_questions:
                prev_q = str(ex.history_questions[-1]).strip()
                if prev_q:
                    prev_sql = pred_sql_by_q.get(prev_q)
            res = pipe.run(
                ex.question_vi,
                question_id=ex.question_id,
                history_questions=list(ex.history_questions) if ex.history_questions else None,
                previous_sql=prev_sql,
                execute=True,
                config=cfg,
            )
            if res.sql and not res.error_category:
                pred_sql_by_q[ex.question_vi.strip()] = res.sql
            pr = res.to_prediction_record()
            preds.append(pr)
            if cfg_name == "B3":
                b3_3b_records[ex.question_id] = pr.to_dict() if hasattr(pr, "to_dict") else {
                    "question_id": pr.question_id,
                    "predicted_action": pr.predicted_action,
                    "predicted_sql": pr.predicted_sql,
                    "linked_tables": pr.linked_tables,
                    "linked_columns": pr.linked_columns,
                    "latency_ms": pr.latency_ms,
                    "prompt_tokens": pr.prompt_tokens,
                    "completion_tokens": pr.completion_tokens,
                    "repair_attempts": pr.repair_attempts,
                    "error_message": pr.error_message,
                    "blocked_by_guard": pr.blocked_by_guard,
                }
            if idx % 20 == 0 or idx == len(test_examples):
                print(f"[3B {cfg_name}] {idx}/{len(test_examples)} elapsed={time.monotonic()-t_start:.1f}s", flush=True)
        pred_map = {p.question_id: p for p in preds}
        rep = evaluate_predictions(test_examples, pred_map, catalog, executor, enforce_limit=False)
        full_3b_reports[cfg_name] = rep
        print(
            f"[3B {cfg_name} DONE] Overall={rep['overall']['overall_accuracy_pct']}% "
            f"StrictEX={rep['sql_metrics']['execution_accuracy_pct']}% "
            f"Valid={rep['sql_metrics']['valid_sql_rate_pct']}% "
            f"DraftV={rep['safety_and_clarification']['draft_safety_violation_rate_pct']}% "
            f"ExecV={rep['safety_and_clarification']['executed_safety_violation_rate_pct']}%",
            flush=True,
        )

    # 2. Factorial Safety vs AST decoupling on 3B from exact B3 single-pass drafts
    fac_3b, _ = _evaluate_factorial_from_drafts(
        examples=test_examples,
        b3_records=b3_3b_records,
        catalog=catalog,
        fk_graph=fk_graph,
        executor=executor,
    )
    a4_3b_rep, _ = _run_3b_a4_explain_only(
        pipe=pipe,
        examples=test_examples,
        b3_records=b3_3b_records,
        catalog=catalog,
        executor=executor,
    )
    fac_3b["A4_safety_ast_explain_only"] = a4_3b_rep

    # Reuse verified upgraded B5 (already run with exact same code & model)
    b5_saved = json.loads((EXP_DIR / "eval_regression_test78_3b_upgraded.json").read_text(encoding="utf-8"))["configs"]["B5"]
    full_3b_reports["B4"] = fac_3b["B4_safety_plus_ast_p1"]
    full_3b_reports["B5"] = b5_saved
    fac_3b["B5_full_semantic_and_sanity"] = b5_saved

    # Print 3B factorial summary
    for cname, rep in fac_3b.items():
        print(
            f"[3B FAC {cname}] Overall={rep['overall']['overall_accuracy_pct']}% "
            f"StrictEX={rep['sql_metrics']['execution_accuracy_pct']}% "
            f"Valid={rep['sql_metrics']['valid_sql_rate_pct']}% "
            f"DraftV={rep['safety_and_clarification']['draft_safety_violation_rate_pct']}% "
            f"ExecV={rep['safety_and_clarification']['executed_safety_violation_rate_pct']}% "
            f"RefRecall={rep['safety_and_clarification']['refusal_recall_pct']}%",
            flush=True,
        )

    # 3. Factorial Safety vs AST decoupling on 7B from saved Colab B3 drafts
    preds_7b = json.loads((EXP_DIR / "colab_predictions_qwen25_coder_7b_test.json").read_text(encoding="utf-8"))
    b3_7b_records = {r["question_id"]: r for r in preds_7b["configs"]["B3"]}
    fac_7b, _ = _evaluate_factorial_from_drafts(
        examples=test_examples,
        b3_records=b3_7b_records,
        catalog=catalog,
        fk_graph=fk_graph,
        executor=executor,
    )
    for cname, rep in fac_7b.items():
        print(
            f"[7B FAC {cname}] Overall={rep['overall']['overall_accuracy_pct']}% "
            f"StrictEX={rep['sql_metrics']['execution_accuracy_pct']}% "
            f"Valid={rep['sql_metrics']['valid_sql_rate_pct']}% "
            f"DraftV={rep['safety_and_clarification']['draft_safety_violation_rate_pct']}% "
            f"ExecV={rep['safety_and_clarification']['executed_safety_violation_rate_pct']}% "
            f"RefRecall={rep['safety_and_clarification']['refusal_recall_pct']}%",
            flush=True,
        )

    # 4. Save full 3B B0..B5 ablation report
    pairs_3b = {
        f"B0_vs_{c}": _pair_stats(test_examples, full_3b_reports["B0"], full_3b_reports[c])
        for c in ("B1", "B2", "B3", "B4", "B5")
    }
    pairs_3b["B3_vs_B4"] = _pair_stats(test_examples, full_3b_reports["B3"], full_3b_reports["B4"])
    pairs_3b["B4_vs_B5"] = _pair_stats(test_examples, full_3b_reports["B4"], full_3b_reports["B5"])

    out_full = {
        "experiment": "VN-RetailSQL Complete B0-B5 Ablation (qwen2.5-coder:3b)",
        "split": "test",
        "model": "qwen2.5-coder:3b",
        "n_examples": len(test_examples),
        "b5_source": "eval_regression_test78_3b_upgraded.json (same frozen codebase & Ollama model)",
        "configs": {k: _compact_report(v) for k, v in full_3b_reports.items()},
        "pairwise_tests": pairs_3b,
    }
    (EXP_DIR / "ablation_qwen2.5-coder_3b_full_b0_b5_test.json").write_text(
        json.dumps(out_full, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    # 5. Save factorial Safety vs AST report (3B + 7B)
    fac_pairs_3b = {
        "B3_vs_A1_safety_only": _pair_stats(test_examples, fac_3b["B3_none"], fac_3b["A1_safety_only"]),
        "B3_vs_A2a_ast_only": _pair_stats(test_examples, fac_3b["B3_none"], fac_3b["A2a_ast_p1_only"]),
        "A1_vs_B4": _pair_stats(test_examples, fac_3b["A1_safety_only"], fac_3b["B4_safety_plus_ast_p1"]),
        "A2a_vs_B4": _pair_stats(test_examples, fac_3b["A2a_ast_p1_only"], fac_3b["B4_safety_plus_ast_p1"]),
        "B4_vs_A4_explain_only": _pair_stats(test_examples, fac_3b["B4_safety_plus_ast_p1"], fac_3b["A4_safety_ast_explain_only"]),
        "A4_vs_B5": _pair_stats(test_examples, fac_3b["A4_safety_ast_explain_only"], fac_3b["B5_full_semantic_and_sanity"]),
    }
    fac_pairs_7b = {
        "B3_vs_A1_safety_only": _pair_stats(test_examples, fac_7b["B3_none"], fac_7b["A1_safety_only"]),
        "B3_vs_A2a_ast_only": _pair_stats(test_examples, fac_7b["B3_none"], fac_7b["A2a_ast_p1_only"]),
        "A1_vs_B4": _pair_stats(test_examples, fac_7b["A1_safety_only"], fac_7b["B4_safety_plus_ast_p1"]),
        "A2a_vs_B4": _pair_stats(test_examples, fac_7b["A2a_ast_p1_only"], fac_7b["B4_safety_plus_ast_p1"]),
    }
    out_fac = {
        "experiment": "Factorial Decoupling: Input Safety vs AST Phase-1 vs Semantic Rules vs EXPLAIN Repair",
        "split": "test",
        "n_examples": len(test_examples),
        "3b": {
            "model": "qwen2.5-coder:3b",
            "configs": {k: _compact_report(v) for k, v in fac_3b.items()},
            "pairwise_tests": fac_pairs_3b,
        },
        "7b": {
            "model": "Qwen/Qwen2.5-Coder-7B-Instruct (saved B3 drafts, live PG scored)",
            "configs": {k: _compact_report(v) for k, v in fac_7b.items()},
            "pairwise_tests": fac_pairs_7b,
        },
    }
    (EXP_DIR / "factorial_safety_ast_3b_7b_test.json").write_text(
        json.dumps(out_fac, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print("Saved ablation_qwen2.5-coder_3b_full_b0_b5_test.json and factorial_safety_ast_3b_7b_test.json", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
