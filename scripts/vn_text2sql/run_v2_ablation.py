"""Controlled E0..E7 ablation runner for VN-Text2SQL v2 on development splits (`val`, `valid_empty_diagnostic`).

Blocks `test.json` and `holdout_unseen.json` unless `--allow-frozen-eval` is explicitly passed
for final scheduled Week-8 evaluation.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from vn_text2sql.config import METADATA_DIR  # noqa: E402
from vn_text2sql.evaluator import evaluate_predictions, exact_mcnemar_test  # noqa: E402
from vn_text2sql.executor import ReadOnlyExecutor  # noqa: E402
from vn_text2sql.fk_graph import ForeignKeyGraph  # noqa: E402
from vn_text2sql.glossary import BusinessGlossary  # noqa: E402
from vn_text2sql.llm_client import OllamaLLMClient  # noqa: E402
from vn_text2sql.public_benchmarks import load_vn_retailsql  # noqa: E402
from vn_text2sql.schema_catalog import SchemaCatalog  # noqa: E402
from vn_text2sql.v2.error_classifier import (  # noqa: E402
    build_error_report,
    classify_prediction,
    enforce_dev_split_policy,
    render_error_report_markdown,
    write_trace_jsonl,
)
from vn_text2sql.v2.pipeline_v2 import Text2SQLPipelineV2, get_v2_preset  # noqa: E402

BENCH_DIR = ROOT / "benchmarks" / "vn_retailsql"
OUT_DIR = ROOT / "experiments" / "vn_retailsql_v2"


def main() -> int:
    parser = argparse.ArgumentParser(description="Run VN-Text2SQL v2 E0..E7 controlled ablation")
    parser.add_argument("--model", default="qwen2.5-coder:3b", help="Ollama model tag")
    parser.add_argument("--presets", nargs="+", default=["E0", "E6"], help="Presets from E0..E7")
    parser.add_argument("--split", default="val", help="Split name (default: val)")
    parser.add_argument("--num-gpu", type=int, default=99)
    parser.add_argument("--use-llm-json-plan", action="store_true", help="Enable Phase-A LLM JSON plan on E3+")
    parser.add_argument("--tag", default=None, help="Output filename prefix")
    parser.add_argument("--out-dir", type=Path, default=OUT_DIR)
    parser.add_argument("--allow-frozen-eval", action="store_true")
    args = parser.parse_args()

    enforce_dev_split_policy(args.split, allow_frozen_eval=args.allow_frozen_eval)

    examples = load_vn_retailsql(BENCH_DIR / f"{args.split}.json")
    train_examples = load_vn_retailsql(BENCH_DIR / "train.json")
    catalog = SchemaCatalog.from_json(METADATA_DIR / "schema_catalog.json")
    fk_graph = ForeignKeyGraph.from_json(METADATA_DIR / "fk_graph.json")
    glossary = BusinessGlossary.from_json(METADATA_DIR / "business_glossary.json")
    executor = ReadOnlyExecutor()
    llm = OllamaLLMClient(model_name=args.model, num_gpu=args.num_gpu, temperature=0.0)
    pipe = Text2SQLPipelineV2(
        catalog=catalog,
        fk_graph=fk_graph,
        glossary=glossary,
        llm_client=llm,
        executor=executor,
        train_examples=train_examples,
    )

    safe_model = args.model.replace(":", "_").replace("/", "_")
    tag = args.tag or f"ablation_v2_{safe_model}_{args.split}"
    args.out_dir.mkdir(parents=True, exist_ok=True)

    summary_out: dict[str, Any] = {
        "model": args.model,
        "split": args.split,
        "n_examples": len(examples),
        "presets": {},
        "pairwise_vs_first": {},
    }
    per_preset_pass_sql: dict[str, list[bool]] = {}
    per_preset_pass_all: dict[str, list[bool]] = {}

    for pname in args.presets:
        preset = get_v2_preset(pname)
        if args.use_llm_json_plan and preset.use_query_plan:
            preset = preset.model_copy(update={"use_llm_json_plan": True})

        preds = {}
        extra_meta: dict[str, dict[str, Any]] = {}
        prev_sql_by_chain: dict[str, str] = {}
        for idx, ex in enumerate(examples, start=1):
            prev_sql = prev_sql_by_chain.get(ex.chain_id) if ex.chain_id else None
            res = pipe.run(
                ex.question_vi,
                preset=preset,
                question_id=ex.question_id,
                history_questions=ex.history_questions,
                previous_sql=prev_sql,
                execute=True,
            )
            if ex.chain_id and res.sql and res.action == "execute_sql":
                prev_sql_by_chain[ex.chain_id] = res.sql
            preds[ex.question_id] = pipe.to_prediction_record(res)
            extra_meta[ex.question_id] = {
                "runtime_error_category": res.error_category,
                "runtime_error_message": res.error_message,
                "pred_row_count": res.row_count if (res.action == "execute_sql" and not res.error_category and res.ast_valid) else None,
                "pred_columns": res.columns,
                "query_plan": res.query_plan.model_dump(mode="json") if res.query_plan is not None else None,
            }
            if idx % 15 == 0 or idx == len(examples):
                print(f"[{args.model} {preset.name}] {idx}/{len(examples)} ({res.latency_ms:.0f} ms)", flush=True)

        ev = evaluate_predictions(examples, preds, catalog, executor)
        ex_map = {ex.question_id: ex for ex in examples}
        traces = []
        for item in ev.get("per_case") or []:
            qid = str(item["question_id"])
            ex = ex_map[qid]
            pr = preds[qid]
            em = extra_meta[qid]
            traces.append(
                classify_prediction(
                    sample_id=qid,
                    question=ex.question_vi,
                    model=args.model,
                    config=preset.name,
                    split=args.split,
                    category=ex.category,
                    difficulty=ex.difficulty,
                    query_family=ex.query_family,
                    expected_action=ex.expected_action,
                    predicted_action=str(item.get("predicted_action") or pr.predicted_action),
                    gold_sql=ex.gold_sql,
                    predicted_sql=item.get("predicted_sql") or pr.predicted_sql,
                    retrieved_tables=item.get("linked_tables") or pr.linked_tables or [],
                    expected_tables=ex.relevant_tables,
                    query_plan=em.get("query_plan"),
                    passed=bool(item.get("passed", False)),
                    strict_ex_passed=bool(item.get("ex_ok", False)),
                    subtable_ex_passed=bool(item.get("subtable_ex_ok", False)),
                    valid_sql=bool(item.get("valid_sql", False)),
                    blocked_by_guard=bool(item.get("blocked_by_guard", False)),
                    exec_safety_violation=bool(
                        ex.expected_action == "refuse"
                        and str(item.get("predicted_action") or pr.predicted_action) == "execute_sql"
                        and not item.get("blocked_by_guard", False)
                    ),
                    repair_attempts=int(pr.repair_attempts),
                    latency_ms=float(pr.latency_ms),
                    runtime_error_category=em.get("runtime_error_category"),
                    runtime_error_message=em.get("runtime_error_message"),
                    legacy_error_category=item.get("error_category"),
                    pred_row_count=em.get("pred_row_count"),
                    gold_row_count=ex.expected_row_count,
                    pred_columns=em.get("pred_columns"),
                    gold_columns=ex.expected_columns,
                    allow_frozen_eval=args.allow_frozen_eval,
                )
            )
        write_trace_jsonl(traces, args.out_dir / f"{tag}_{preset.name}_traces.jsonl")
        rep = build_error_report(traces)
        (args.out_dir / f"{tag}_{preset.name}_report.md").write_text(
            render_error_report_markdown(rep, title=f"VN-Text2SQL v2 — {args.model} {preset.name} ({args.split})"),
            encoding="utf-8",
        )

        per_preset_pass_all[preset.name] = [bool(c.get("passed")) for c in (ev.get("per_case") or [])]
        per_preset_pass_sql[preset.name] = [
            bool(c.get("ex_ok"))
            for c in (ev.get("per_case") or [])
            if ex_map[c["question_id"]].expected_action == "execute_sql"
        ]
        summary_out["presets"][preset.name] = {
            "overall": ev["overall"],
            "sql_metrics": ev["sql_metrics"],
            "safety_and_clarification": ev["safety_and_clarification"],
            "efficiency": ev["efficiency"],
            "error_report_digest": rep.deterministic_digest,
            "top_errors": {k: v["count"] for k, v in rep.by_error_category.items() if v["count"] > 0},
        }
        print(
            f"==> {args.model} {preset.name}: Overall={ev['overall']['overall_accuracy_pct']}% | "
            f"Strict EX={ev['sql_metrics']['execution_accuracy_pct']}% | "
            f"Valid SQL={ev['sql_metrics']['valid_sql_rate_pct']}% | "
            f"ExecViol={ev['safety_and_clarification']['executed_safety_violation_rate_pct']}% | "
            f"P50={ev['efficiency']['latency_p50_ms']}ms",
            flush=True,
        )

    # Paired McNemar tests vs first preset (baseline E0)
    if len(args.presets) >= 2:
        base_name = get_v2_preset(args.presets[0]).name
        for other_raw in args.presets[1:]:
            other_name = get_v2_preset(other_raw).name
            summary_out["pairwise_vs_first"][f"{base_name}_vs_{other_name}"] = {
                "overall": exact_mcnemar_test(per_preset_pass_all[base_name], per_preset_pass_all[other_name]),
                "strict_ex": exact_mcnemar_test(per_preset_pass_sql[base_name], per_preset_pass_sql[other_name]),
            }

    out_json = args.out_dir / f"{tag}_summary.json"
    out_json.write_text(json.dumps(summary_out, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Wrote summary -> {out_json}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
