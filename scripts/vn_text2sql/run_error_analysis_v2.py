"""CLI runner for VN-Text2SQL v2 Error Analysis (development split only by default).

Supports:
1. Re-classifying saved development evaluation JSON artifacts (`--from-artifact`) into
   sanitized JSONL traces + deterministic JSON/Markdown error analysis reports.
2. Running live baseline (`B5`) evaluation via Ollama on `val.json` (`--live`) without
   modifying any frozen v1 baseline code.
3. Overlaying manual/semi-automatic error annotations (`--manual-annotations`) while
   keeping gold SQL strictly immutable.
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
from vn_text2sql.evaluator import evaluate_predictions  # noqa: E402
from vn_text2sql.executor import ReadOnlyExecutor  # noqa: E402
from vn_text2sql.fk_graph import ForeignKeyGraph  # noqa: E402
from vn_text2sql.glossary import BusinessGlossary  # noqa: E402
from vn_text2sql.llm_client import OllamaLLMClient  # noqa: E402
from vn_text2sql.pipeline import Text2SQLPipeline, get_ablation_config  # noqa: E402
from vn_text2sql.public_benchmarks import load_vn_retailsql  # noqa: E402
from vn_text2sql.schema_catalog import SchemaCatalog  # noqa: E402
from vn_text2sql.v2.error_classifier import (  # noqa: E402
    ErrorTraceRecord,
    ManualAnnotationOverride,
    build_error_report,
    classify_prediction,
    enforce_dev_split_policy,
    merge_manual_annotations,
    render_error_report_markdown,
    write_trace_jsonl,
)

BENCH_DIR = ROOT / "benchmarks" / "vn_retailsql"
OUT_DIR = ROOT / "experiments" / "vn_retailsql_v2"


def _infer_split_from_artifact(data: dict[str, Any], explicit_split: str | None) -> str:
    if explicit_split:
        return explicit_split
    if data.get("split"):
        return str(data["split"])
    bfile = str(data.get("benchmark_file", "")).lower()
    if "val" in bfile:
        return "val"
    if "holdout" in bfile:
        return "holdout_unseen"
    if "test" in bfile:
        return "test"
    return "val"


def _extract_preview_meta(preview: Any) -> tuple[int | None, list[str]]:
    """Extract row count and column names without ever copying raw cell values."""
    if not isinstance(preview, list):
        return None, []
    if not preview:
        return 0, []
    first = preview[0]
    cols = list(first.keys()) if isinstance(first, dict) else []
    return len(preview), cols


def load_traces_from_artifact(
    artifact_path: Path,
    *,
    configs: list[str] | None = None,
    split_override: str | None = None,
    allow_frozen_eval: bool = False,
) -> list[ErrorTraceRecord]:
    data = json.loads(artifact_path.read_text(encoding="utf-8"))
    split = _infer_split_from_artifact(data, split_override)
    enforce_dev_split_policy(split, allow_frozen_eval=allow_frozen_eval)

    model = str(data.get("model") or "unknown")
    cfg_dict = data.get("configs") or {}
    wanted = {c.strip().lower() for c in configs} if configs else None

    traces: list[ErrorTraceRecord] = []
    for cfg_name, cfg_payload in cfg_dict.items():
        if wanted is not None and cfg_name.lower() not in wanted:
            continue
        per_case = cfg_payload.get("per_case") or []
        for item in per_case:
            pred_rc, pred_cols = _extract_preview_meta(item.get("pred_preview"))
            gold_rc, gold_cols = _extract_preview_meta(item.get("gold_preview"))
            rec = classify_prediction(
                sample_id=str(item["question_id"]),
                question=str(item.get("question_vi") or item.get("question") or ""),
                model=model,
                config=str(cfg_name),
                split=split,
                category=str(item.get("category") or "unknown"),
                difficulty=str(item.get("difficulty") or "unknown"),
                query_family=str(item.get("query_family") or ""),
                expected_action=str(item.get("expected_action") or "execute_sql"),
                predicted_action=str(item.get("predicted_action") or "execute_sql"),
                gold_sql=item.get("gold_sql"),
                predicted_sql=item.get("predicted_sql"),
                retrieved_tables=item.get("linked_tables") or [],
                expected_tables=item.get("relevant_tables") or [],
                query_plan=item.get("query_plan"),
                passed=bool(item.get("passed", False)),
                strict_ex_passed=bool(item.get("ex_ok", False)),
                subtable_ex_passed=bool(item.get("subtable_ex_ok", False)),
                valid_sql=bool(item.get("valid_sql", False)),
                blocked_by_guard=bool(item.get("blocked_by_guard", False)),
                exec_safety_violation=bool(
                    item.get("expected_action") == "refuse"
                    and item.get("predicted_action") == "execute_sql"
                    and not item.get("blocked_by_guard", False)
                ),
                repair_attempts=int(item.get("repair_attempts") or 0),
                latency_ms=float(item.get("latency_ms") or 0.0),
                runtime_error_category=item.get("runtime_error_category"),
                runtime_error_message=item.get("runtime_error_message"),
                legacy_error_category=item.get("error_category"),
                pred_row_count=pred_rc,
                gold_row_count=gold_rc,
                pred_columns=pred_cols,
                gold_columns=gold_cols,
                allow_frozen_eval=allow_frozen_eval,
            )
            traces.append(rec)
    return traces


def run_live_dev_evaluation(
    *,
    model: str,
    config_name: str = "B5",
    split: str = "val",
    num_ctx: int | None = None,
    num_gpu: int | None = 99,
    temperature: float = 0.0,
    allow_frozen_eval: bool = False,
) -> list[ErrorTraceRecord]:
    enforce_dev_split_policy(split, allow_frozen_eval=allow_frozen_eval)
    bench_path = BENCH_DIR / f"{split}.json"
    examples = load_vn_retailsql(bench_path)
    train_examples = load_vn_retailsql(BENCH_DIR / "train.json")

    catalog = SchemaCatalog.from_json(METADATA_DIR / "schema_catalog.json")
    fk_graph = ForeignKeyGraph.from_json(METADATA_DIR / "fk_graph.json")
    glossary = BusinessGlossary.from_json(METADATA_DIR / "business_glossary.json")
    executor = ReadOnlyExecutor()
    llm = OllamaLLMClient(
        model_name=model,
        num_ctx=num_ctx,
        num_gpu=num_gpu,
        temperature=temperature,
    )
    pipeline = Text2SQLPipeline(
        catalog=catalog,
        fk_graph=fk_graph,
        glossary=glossary,
        llm_client=llm,
        executor=executor,
        train_examples=train_examples,
    )
    cfg = get_ablation_config(config_name)

    preds: dict[str, Any] = {}
    extra_meta: dict[str, dict[str, Any]] = {}
    prev_sql_by_chain: dict[str, str] = {}

    for idx, ex in enumerate(examples, start=1):
        prev_sql = prev_sql_by_chain.get(ex.chain_id) if ex.chain_id else None
        res = pipeline.run(
            ex.question_vi,
            config=cfg,
            question_id=ex.question_id,
            history_questions=ex.history_questions,
            previous_sql=prev_sql,
            execute=True,
        )
        if ex.chain_id and res.sql and res.action == "execute_sql":
            prev_sql_by_chain[ex.chain_id] = res.sql
        preds[ex.question_id] = res.to_prediction_record()
        extra_meta[ex.question_id] = {
            "runtime_error_category": res.error_category,
            "runtime_error_message": res.error_message,
            "pred_row_count": len(res.rows) if (res.action == "execute_sql" and not res.error_category and res.ast_valid) else None,
            "pred_columns": res.columns,
        }
        if idx % 10 == 0 or idx == len(examples):
            print(f"[{model} {config_name}] {idx}/{len(examples)} done ({res.latency_ms:.0f} ms)", flush=True)

    eval_out = evaluate_predictions(examples, preds, catalog, executor)
    ex_map = {ex.question_id: ex for ex in examples}
    traces: list[ErrorTraceRecord] = []
    for item in eval_out.get("per_case") or []:
        qid = str(item["question_id"])
        ex = ex_map[qid]
        pred_rec = preds[qid]
        em = extra_meta.get(qid, {})
        traces.append(
            classify_prediction(
                sample_id=qid,
                question=ex.question_vi,
                model=model,
                config=config_name,
                split=split,
                category=ex.category,
                difficulty=ex.difficulty,
                query_family=ex.query_family,
                expected_action=ex.expected_action,
                predicted_action=str(item.get("predicted_action") or pred_rec.predicted_action or "execute_sql"),
                gold_sql=ex.gold_sql,
                predicted_sql=item.get("predicted_sql") or pred_rec.predicted_sql,
                retrieved_tables=item.get("linked_tables") or pred_rec.linked_tables or [],
                expected_tables=ex.relevant_tables,
                passed=bool(item.get("passed", False)),
                strict_ex_passed=bool(item.get("ex_ok", False)),
                subtable_ex_passed=bool(item.get("subtable_ex_ok", False)),
                valid_sql=bool(item.get("valid_sql", False)),
                blocked_by_guard=bool(item.get("blocked_by_guard", False)),
                exec_safety_violation=bool(
                    ex.expected_action == "refuse"
                    and str(item.get("predicted_action") or pred_rec.predicted_action) == "execute_sql"
                    and not item.get("blocked_by_guard", False)
                ),
                repair_attempts=int(item.get("repair_attempts") or pred_rec.repair_attempts or 0),
                latency_ms=float(item.get("latency_ms") or pred_rec.latency_ms or 0.0),
                runtime_error_category=em.get("runtime_error_category"),
                runtime_error_message=em.get("runtime_error_message"),
                legacy_error_category=item.get("error_category"),
                pred_row_count=em.get("pred_row_count"),
                gold_row_count=ex.expected_row_count,
                pred_columns=em.get("pred_columns"),
                gold_columns=ex.expected_columns,
                allow_frozen_eval=allow_frozen_eval,
            )
        )
    return traces


def load_manual_overrides(path: Path) -> list[ManualAnnotationOverride]:
    text = path.read_text(encoding="utf-8").strip()
    if not text:
        return []
    if path.suffix.lower() == ".jsonl":
        return [ManualAnnotationOverride.model_validate_json(line) for line in text.splitlines() if line.strip()]
    raw = json.loads(text)
    if isinstance(raw, list):
        return [ManualAnnotationOverride.model_validate(x) for x in raw]
    raise ValueError("Manual annotations file must be JSONL or a JSON array.")


def main() -> int:
    parser = argparse.ArgumentParser(description="VN-Text2SQL v2 Error Analysis Runner")
    parser.add_argument("--from-artifact", type=Path, action="append", default=[], help="Saved evaluation JSON artifact(s)")
    parser.add_argument("--configs", nargs="*", default=None, help="Filter config names when reading artifacts (e.g. B5)")
    parser.add_argument("--live", action="store_true", help="Run live evaluation via Ollama on development split")
    parser.add_argument("--model", default="qwen2.5-coder:3b", help="Ollama model tag for --live mode")
    parser.add_argument("--config", default="B5", help="Pipeline preset for --live mode")
    parser.add_argument("--split", default=None, help="Split name (default: val)")
    parser.add_argument("--manual-annotations", type=Path, default=None, help="Optional JSON/JSONL manual overrides")
    parser.add_argument("--tag", default="val_error_analysis", help="Output filename prefix under experiments/vn_retailsql_v2/")
    parser.add_argument("--out-dir", type=Path, default=OUT_DIR, help="Output directory")
    parser.add_argument("--allow-frozen-eval", action="store_true", help="Explicitly allow non-dev splits (audit only)")
    args = parser.parse_args()

    traces: list[ErrorTraceRecord] = []
    for art in args.from_artifact:
        traces.extend(
            load_traces_from_artifact(
                art,
                configs=args.configs,
                split_override=args.split,
                allow_frozen_eval=args.allow_frozen_eval,
            )
        )

    if args.live:
        traces.extend(
            run_live_dev_evaluation(
                model=args.model,
                config_name=args.config,
                split=args.split or "val",
                allow_frozen_eval=args.allow_frozen_eval,
            )
        )

    if not traces:
        parser.error("Provide at least one --from-artifact path or --live.")

    if args.manual_annotations:
        overrides = load_manual_overrides(args.manual_annotations)
        traces = merge_manual_annotations(traces, overrides)

    args.out_dir.mkdir(parents=True, exist_ok=True)
    trace_path = args.out_dir / f"{args.tag}_traces.jsonl"
    json_path = args.out_dir / f"{args.tag}_report.json"
    md_path = args.out_dir / f"{args.tag}_report.md"

    write_trace_jsonl(traces, trace_path)
    report = build_error_report(traces)
    json_path.write_text(
        json.dumps(report.model_dump(mode="json"), indent=2, ensure_ascii=False, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    md_path.write_text(
        render_error_report_markdown(report, title=f"VN-Text2SQL v2 Error Analysis — {args.tag}"),
        encoding="utf-8",
    )

    print(f"Wrote {len(traces)} sanitized traces -> {trace_path}")
    print(f"Wrote JSON report -> {json_path}")
    print(f"Wrote Markdown report -> {md_path}")
    print(
        f"Summary: {report.total_passed}/{report.total_samples} ({report.overall_accuracy_pct:.2f}%), "
        f"Strict EX={report.strict_ex_pct:.2f}%, Failed={report.total_failed}, Digest={report.deterministic_digest[:16]}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
