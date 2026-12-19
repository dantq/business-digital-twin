"""Detailed per-question benchmark & error-analysis runner using VN-Text2SQL pipeline."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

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
from vn_text2sql.llm_client import OllamaLLMClient, OpenAICompatibleLLMClient  # noqa: E402
from vn_text2sql.pipeline import Text2SQLPipeline, get_ablation_config  # noqa: E402
from vn_text2sql.public_benchmarks import load_vn_retailsql  # noqa: E402
from vn_text2sql.retriever import HybridSchemaRetriever  # noqa: E402
from vn_text2sql.schema_catalog import SchemaCatalog  # noqa: E402


def _safe_preview(rows: list[dict[str, Any]], limit: int = 3) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for r in rows[:limit]:
        out.append({str(k): (str(v) if not isinstance(v, (int, float, bool, type(None))) else v) for k, v in r.items()})
    return out


def run_detailed_eval(
    *,
    benchmark_path: Path,
    out_path: Path,
    model: str,
    configs: list[str],
    num_ctx: int = 3072,
    num_gpu: int | None = None,
    seed: int = 42,
    temperature: float = 0.0,
    openai_base_url: str | None = None,
    limit: int | None = None,
) -> dict[str, Any]:
    catalog = SchemaCatalog.from_json(METADATA_DIR / "schema_catalog.json")
    fk_graph = ForeignKeyGraph.from_json(METADATA_DIR / "fk_graph.json")
    glossary = BusinessGlossary.from_json(METADATA_DIR / "business_glossary.json")
    executor = ReadOnlyExecutor()
    train_examples = load_vn_retailsql(ROOT / "benchmarks" / "vn_retailsql" / "train.json")
    eval_examples = load_vn_retailsql(benchmark_path)
    if limit is not None and limit > 0:
        eval_examples = eval_examples[:limit]

    if openai_base_url:
        llm = OpenAICompatibleLLMClient(model_name=model, base_url=openai_base_url, temperature=temperature)
    else:
        llm = OllamaLLMClient(model_name=model, num_ctx=num_ctx, num_gpu=num_gpu, temperature=temperature)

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
        print(f"[detailed_eval] Running {model} | {cfg.name} on {benchmark_path.name} (n={len(eval_examples)})", file=sys.stderr, flush=True)
        preds: dict[str, PredictionRecord] = {}
        raw_results: dict[str, Any] = {}
        pred_sql_by_q: dict[str, str] = {}
        for idx, ex in enumerate(eval_examples, start=1):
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
            raw_results[ex.question_id] = res
            if res.sql and not res.error_category:
                pred_sql_by_q[ex.question_vi.strip()] = res.sql
            if idx % 10 == 0 or idx == len(eval_examples):
                print(f"  [{cfg.name}] {idx}/{len(eval_examples)}", file=sys.stderr, flush=True)

        rep = evaluate_predictions(eval_examples, preds, catalog, executor, enforce_limit=False)
        ex_by_id = {ex.question_id: ex for ex in eval_examples}
        detailed_cases: list[dict[str, Any]] = []
        for pc in rep["per_case"]:
            qid = pc["question_id"]
            ex = ex_by_id[qid]
            r = raw_results[qid]
            item = dict(pc)
            item["question_vi"] = ex.question_vi
            item["business_rule"] = ex.business_rule
            item["relevant_tables"] = ex.relevant_tables
            item["gold_sql"] = ex.gold_sql
            item["predicted_sql"] = r.sql
            item["linked_tables"] = r.linked_tables
            item["linked_columns"] = r.linked_columns
            item["repair_attempts"] = r.repair_attempts
            item["repair_trace"] = r.repair_trace
            item["runtime_error_message"] = r.error_message
            item["runtime_error_category"] = r.error_category
            item["gold_preview"] = ex.expected_preview[:2] if ex.expected_preview else []
            item["pred_preview"] = _safe_preview(r.rows, limit=2)
            detailed_cases.append(item)

        config_reports[cfg.name] = {
            "overall": rep["overall"],
            "sql_metrics": rep["sql_metrics"],
            "safety_and_clarification": rep["safety_and_clarification"],
            "efficiency": rep["efficiency"],
            "by_category": rep["by_category"],
            "error_taxonomy": rep["error_taxonomy"],
            "per_case": detailed_cases,
        }
        print(
            f"  -> [{cfg.name}] overall={rep['overall']['overall_accuracy_pct']}% "
            f"EX={rep['sql_metrics']['execution_accuracy_pct']}% "
            f"SubEX={rep['sql_metrics']['subtable_ex_pct']}% "
            f"valid={rep['sql_metrics']['valid_sql_rate_pct']}% "
            f"p50={rep['efficiency']['latency_p50_ms']}ms",
            file=sys.stderr,
            flush=True,
        )

    pairwise: dict[str, Any] = {}
    if len(configs) >= 2:
        base_k = get_ablation_config(configs[0]).name
        base_cases = config_reports[base_k]["per_case"]
        base_flags = [bool(c["passed"]) for c in base_cases]
        for other in configs[1:]:
            ok = get_ablation_config(other).name
            oc = config_reports[ok]["per_case"]
            of = [bool(c["passed"]) for c in oc]
            pairwise[f"{base_k}_vs_{ok}"] = {
                "mcnemar": exact_mcnemar_test(base_flags, of),
                "cluster_bootstrap_diff_pp": paired_cluster_bootstrap_diff(base_cases, oc, metric_key="passed"),
            }

    payload = {
        "experiment": f"Detailed Evaluation ({benchmark_path.name})",
        "benchmark_file": str(benchmark_path.relative_to(ROOT)).replace("\\", "/"),
        "model": model,
        "num_ctx": num_ctx,
        "seed": seed,
        "temperature": temperature,
        "n_examples": len(eval_examples),
        "configs": config_reports,
        "pairwise_tests": pairwise,
    }
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return payload


def main() -> int:
    p = argparse.ArgumentParser(description="Run detailed VN-Text2SQL benchmark evaluation.")
    p.add_argument("--benchmark", required=True, type=Path)
    p.add_argument("--out", required=True, type=Path)
    p.add_argument("--model", default="qwen2.5-coder:3b")
    p.add_argument("--configs", nargs="+", default=["B5"])
    p.add_argument("--num-ctx", type=int, default=3072)
    p.add_argument("--num-gpu", type=int, default=None)
    p.add_argument("--seed", type=int, default=42)
    p.add_argument("--temperature", type=float, default=0.0)
    p.add_argument("--openai-base-url", default=None)
    p.add_argument("--limit", type=int, default=None)
    args = p.parse_args()

    rep = run_detailed_eval(
        benchmark_path=args.benchmark if args.benchmark.is_absolute() else (ROOT / args.benchmark),
        out_path=args.out if args.out.is_absolute() else (ROOT / args.out),
        model=args.model,
        configs=args.configs,
        num_ctx=args.num_ctx,
        num_gpu=args.num_gpu,
        seed=args.seed,
        temperature=args.temperature,
        openai_base_url=args.openai_base_url,
        limit=args.limit,
    )
    print(json.dumps({k: v["overall"] for k, v in rep["configs"].items()}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
