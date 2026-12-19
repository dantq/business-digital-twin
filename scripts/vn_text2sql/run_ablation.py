"""Reproducible ablation experiment runner for VN-RetailSQL (retrieval-only and B0..B5 LLM)."""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from vn_text2sql.config import METADATA_DIR  # noqa: E402
from vn_text2sql.evaluator import (  # noqa: E402
    compute_schema_linking_f1,
    evaluate_predictions,
    exact_mcnemar_test,
    paired_cluster_bootstrap_diff,
)
from vn_text2sql.executor import ReadOnlyExecutor  # noqa: E402
from vn_text2sql.fk_graph import ForeignKeyGraph  # noqa: E402
from vn_text2sql.glossary import BusinessGlossary  # noqa: E402
from vn_text2sql.llm_client import OllamaLLMClient, OpenAICompatibleLLMClient  # noqa: E402
from vn_text2sql.pipeline import Text2SQLPipeline, get_ablation_config  # noqa: E402
from vn_text2sql.prompt_builder import PromptBuilder, PromptSpec  # noqa: E402
from vn_text2sql.public_benchmarks import load_vn_retailsql  # noqa: E402
from vn_text2sql.retriever import HybridSchemaRetriever  # noqa: E402
from vn_text2sql.schema_catalog import SchemaCatalog  # noqa: E402

BENCH_DIR = ROOT / "benchmarks" / "vn_retailsql"
EXP_DIR = ROOT / "experiments" / "vn_retailsql"


def run_retrieval_ablation(split: str, top_k: int = 10) -> dict[str, Any]:
    """Measure Schema Linking Recall/Precision/F1 and prompt compression across retrieval ablations."""
    catalog = SchemaCatalog.from_json(METADATA_DIR / "schema_catalog.json")
    fk_graph = ForeignKeyGraph.from_json(METADATA_DIR / "fk_graph.json")
    glossary = BusinessGlossary.from_json(METADATA_DIR / "business_glossary.json")
    examples = [ex for ex in load_vn_retailsql(BENCH_DIR / f"{split}.json") if ex.expected_action == "execute_sql"]

    retriever = HybridSchemaRetriever(catalog, fk_graph, glossary)
    pb = PromptBuilder(catalog, glossary)

    full_schema_chars = len(
        pb.build_generation_messages(
            "Sample",
            spec=PromptSpec(
                use_schema_retrieval=False,
                use_fk_graph=False,
                use_glossary=False,
                use_value_linking=False,
                use_few_shots=False,
                use_annotations=False,
            ),
        )[0]["content"]
    )

    tiers: list[tuple[str, dict[str, Any]]] = [
        ("R0_full_schema_68", {"full": True}),
        ("R1_hybrid_bm25_tfidf_only", {"full": False, "use_fk_graph": False, "use_glossary": False, "use_value_linking": False}),
        ("R2_hybrid_plus_fk_graph", {"full": False, "use_fk_graph": True, "use_glossary": False, "use_value_linking": False}),
        ("R3_hybrid_fk_glossary", {"full": False, "use_fk_graph": True, "use_glossary": True, "use_value_linking": False}),
        ("R4_full_schema_linking", {"full": False, "use_fk_graph": True, "use_glossary": True, "use_value_linking": True}),
    ]

    summary: dict[str, Any] = {}
    for tier_name, opts in tiers:
        recalls: list[float] = []
        precs: list[float] = []
        f1s: list[float] = []
        full_hits = 0
        prompt_sizes: list[int] = []

        for ex in examples:
            gold_set = set(ex.relevant_tables)
            if opts.get("full"):
                linked = catalog.table_names()
                ret_res = None
                p_len = full_schema_chars
            else:
                ret_res = retriever.retrieve(
                    ex.question_vi,
                    top_k=top_k,
                    use_fk_graph=bool(opts["use_fk_graph"]),
                    use_glossary=bool(opts["use_glossary"]),
                    use_value_linking=bool(opts["use_value_linking"]),
                )
                linked = ret_res.tables
                msgs = pb.build_generation_messages(
                    ex.question_vi,
                    spec=PromptSpec(
                        use_schema_retrieval=True,
                        use_fk_graph=bool(opts["use_fk_graph"]),
                        use_glossary=bool(opts["use_glossary"]),
                        use_value_linking=bool(opts["use_value_linking"]),
                        use_few_shots=False,
                        use_annotations=True,
                    ),
                    retrieval=ret_res,
                )
                p_len = sum(len(m["content"]) for m in msgs)

            metrics = compute_schema_linking_f1(linked, gold_set)
            recalls.append(metrics["recall"])
            precs.append(metrics["precision"])
            f1s.append(metrics["f1"])
            if gold_set.issubset(set(linked)):
                full_hits += 1
            prompt_sizes.append(p_len)

        avg_p = round(sum(prompt_sizes) / max(1, len(prompt_sizes)), 1)
        summary[tier_name] = {
            "n_sql_examples": len(examples),
            "top_k": len(catalog.tables) if opts.get("full") else top_k,
            "table_recall": round(sum(recalls) / max(1, len(recalls)), 4),
            "table_precision": round(sum(precs) / max(1, len(precs)), 4),
            "table_f1": round(sum(f1s) / max(1, len(f1s)), 4),
            "exact_table_coverage_pct": round((full_hits / max(1, len(examples))) * 100.0, 2),
            "avg_prompt_chars": avg_p,
            "prompt_reduction_vs_full_pct": round((1.0 - avg_p / max(1, full_schema_chars)) * 100.0, 2),
        }

    report = {
        "experiment": "VN-RetailSQL Schema Retrieval & Linking Ablation",
        "split": split,
        "top_k": top_k,
        "results": summary,
    }
    EXP_DIR.mkdir(parents=True, exist_ok=True)
    out_path = EXP_DIR / f"retrieval_ablation_{split}.json"
    out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report


def _stratified_slice(eval_examples: list[Any], limit: int) -> list[Any]:
    """Pick a balanced stratified subset across categories & actions when --limit is set."""
    by_cat: dict[str, list[Any]] = {}
    for ex in eval_examples:
        by_cat.setdefault(ex.category, []).append(ex)
    chosen: list[Any] = []
    idx = 0
    cats = sorted(by_cat.keys())
    while len(chosen) < limit:
        added = False
        for cat in cats:
            bucket = by_cat[cat]
            if idx < len(bucket) and len(chosen) < limit:
                chosen.append(bucket[idx])
                added = True
        if not added:
            break
        idx += 1
    return chosen


def run_llm_ablation(
    *,
    split: str,
    configs: list[str],
    model: str,
    openai_base_url: str | None,
    limit: int | None,
    num_ctx: int = 4096,
    num_gpu: int | None = None,
    benchmark_file: Path | None = None,
    out_file: Path | None = None,
) -> dict[str, Any]:
    """Run selected B0..B5 pipeline configurations with a real LLM backend."""
    catalog = SchemaCatalog.from_json(METADATA_DIR / "schema_catalog.json")
    fk_graph = ForeignKeyGraph.from_json(METADATA_DIR / "fk_graph.json")
    glossary = BusinessGlossary.from_json(METADATA_DIR / "business_glossary.json")
    executor = ReadOnlyExecutor()
    train_examples = load_vn_retailsql(BENCH_DIR / "train.json")
    eval_path = benchmark_file if benchmark_file is not None else (BENCH_DIR / f"{split}.json")
    eval_examples = load_vn_retailsql(eval_path)
    if limit is not None and limit > 0:
        eval_examples = _stratified_slice(eval_examples, limit)

    if openai_base_url:
        llm = OpenAICompatibleLLMClient(model_name=model, base_url=openai_base_url)
    else:
        llm = OllamaLLMClient(model_name=model, num_ctx=num_ctx, num_gpu=num_gpu)

    pipeline = Text2SQLPipeline(
        catalog,
        fk_graph,
        glossary,
        llm,
        executor,
        train_examples=train_examples,
    )

    config_reports: dict[str, Any] = {}
    for cfg_name in configs:
        cfg = get_ablation_config(cfg_name)
        print(f"[ablation] Running {model} | config={cfg.name} | n={len(eval_examples)} ...", file=sys.stderr, flush=True)
        preds = {}
        pred_sql_by_q: dict[str, str] = {}
        for i, ex in enumerate(eval_examples, start=1):
            prev_sql: str | None = None
            if ex.history_questions:
                prev_q = str(ex.history_questions[-1]).strip()
                if prev_q:
                    prev_sql = pred_sql_by_q.get(prev_q)
            res = pipeline.run(
                ex.question_vi,
                question_id=ex.question_id,
                history_questions=ex.history_questions,
                previous_sql=prev_sql,
                execute=True,
                config=cfg,
            )
            preds[ex.question_id] = res.to_prediction_record()
            if res.sql and not res.error_category:
                pred_sql_by_q[ex.question_vi.strip()] = res.sql
            if i % 10 == 0 or i == len(eval_examples):
                print(f"  [{cfg.name}] progress {i}/{len(eval_examples)}", file=sys.stderr, flush=True)

        rep = evaluate_predictions(eval_examples, preds, catalog, executor, enforce_limit=False)
        config_reports[cfg.name] = rep
        print(
            f"  -> [{cfg.name}] overall={rep['overall']['overall_accuracy_pct']}% "
            f"EX={rep['sql_metrics']['execution_accuracy_pct']}% "
            f"valid={rep['sql_metrics']['valid_sql_rate_pct']}% "
            f"p50={rep['efficiency']['latency_p50_ms']}ms",
            file=sys.stderr,
            flush=True,
        )

    # Pairwise statistical tests against the first baseline configuration
    pairwise: dict[str, Any] = {}
    if len(configs) >= 2:
        base_name = get_ablation_config(configs[0]).name
        base_cases = config_reports[base_name]["per_case"]
        base_flags = [bool(c["passed"]) for c in base_cases]
        for other_name in configs[1:]:
            other_key = get_ablation_config(other_name).name
            other_cases = config_reports[other_key]["per_case"]
            other_flags = [bool(c["passed"]) for c in other_cases]
            pairwise[f"{base_name}_vs_{other_key}"] = {
                "mcnemar": exact_mcnemar_test(base_flags, other_flags),
                "cluster_bootstrap_diff_pp": paired_cluster_bootstrap_diff(
                    base_cases, other_cases, metric_key="passed"
                ),
            }

    safe_model = re.sub(r"[^a-zA-Z0-9_.-]+", "_", model)
    full_report = {
        "experiment": "VN-RetailSQL B0-B5 Ablation",
        "split": split,
        "benchmark_file": str(eval_path),
        "model": model,
        "n_examples": len(eval_examples),
        "configs": {
            k: {
                "overall": v["overall"],
                "sql_metrics": v["sql_metrics"],
                "safety_and_clarification": v["safety_and_clarification"],
                "efficiency": v["efficiency"],
                "by_category": v["by_category"],
                "error_taxonomy": v["error_taxonomy"],
                "per_case": v["per_case"],
            }
            for k, v in config_reports.items()
        },
        "pairwise_tests": pairwise,
    }
    EXP_DIR.mkdir(parents=True, exist_ok=True)
    out_path = out_file if out_file is not None else (EXP_DIR / f"ablation_{safe_model}_{split}.json")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(full_report, ensure_ascii=False, indent=2), encoding="utf-8")
    return full_report


def main() -> int:
    parser = argparse.ArgumentParser(description="Run VN-RetailSQL ablation experiments.")
    parser.add_argument("--split", choices=["val", "test", "holdout_unseen"], default="test")
    parser.add_argument("--benchmark-file", default=None)
    parser.add_argument("--out-file", default=None)
    parser.add_argument("--configs", nargs="+", default=["B0", "B1", "B2", "B3", "B4", "B5"])
    parser.add_argument("--model", default="qwen2.5:1.5b")
    parser.add_argument("--openai-base-url", default=None)
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--num-ctx", type=int, default=4096)
    parser.add_argument("--num-gpu", type=int, default=None)
    parser.add_argument("--retrieval-only", action="store_true")
    args = parser.parse_args()

    if args.retrieval_only:
        rep = run_retrieval_ablation(args.split)
    else:
        rep = run_llm_ablation(
            split=args.split,
            configs=args.configs,
            model=args.model,
            openai_base_url=args.openai_base_url,
            limit=args.limit,
            num_ctx=args.num_ctx,
            num_gpu=args.num_gpu,
            benchmark_file=Path(args.benchmark_file) if args.benchmark_file else None,
            out_file=Path(args.out_file) if args.out_file else None,
        )
    print(json.dumps(rep, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
