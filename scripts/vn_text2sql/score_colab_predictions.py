"""Score Google Colab / Kaggle B0-B6 predictions live on PostgreSQL `twin`."""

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
    PredictionRecord,
    evaluate_predictions,
    exact_mcnemar_test,
    paired_cluster_bootstrap_diff,
)
from vn_text2sql.executor import ReadOnlyExecutor  # noqa: E402
from vn_text2sql.public_benchmarks import load_vn_retailsql  # noqa: E402
from vn_text2sql.schema_catalog import SchemaCatalog  # noqa: E402

BENCH_DIR = ROOT / "benchmarks" / "vn_retailsql"
EXP_DIR = ROOT / "experiments" / "vn_retailsql"


def score_predictions_file(
    pred_path: Path,
    *,
    split: str = "test",
    out_path: Path | None = None,
) -> dict[str, Any]:
    """Load saved Colab/Kaggle B0..B6 predictions JSON and evaluate live on PostgreSQL."""
    raw = json.loads(pred_path.read_text(encoding="utf-8"))
    model_name = str(raw.get("model") or "Qwen/Qwen2.5-Coder-7B-Instruct")
    configs_raw: dict[str, list[dict[str, Any]]] = raw.get("configs") or {}
    if not configs_raw:
        raise ValueError(f"No 'configs' dictionary found in {pred_path}")

    catalog = SchemaCatalog.from_json(METADATA_DIR / "schema_catalog.json")
    executor = ReadOnlyExecutor()
    all_examples = load_vn_retailsql(BENCH_DIR / f"{split}.json")
    ex_by_id = {ex.question_id: ex for ex in all_examples}

    ordered_cfgs = list(configs_raw.keys())
    config_reports: dict[str, Any] = {}
    eval_examples_ref = all_examples

    for cfg_name in ordered_cfgs:
        rec_list = configs_raw[cfg_name]
        preds: dict[str, PredictionRecord] = {}
        subset_ids: list[str] = []
        for item in rec_list:
            qid = str(item["question_id"])
            if qid not in ex_by_id:
                continue
            subset_ids.append(qid)
            preds[qid] = PredictionRecord(
                question_id=qid,
                predicted_action=str(item.get("predicted_action", "execute_sql")),
                predicted_sql=item.get("predicted_sql"),
                linked_tables=list(item.get("linked_tables") or []),
                linked_columns=list(item.get("linked_columns") or []),
                latency_ms=float(item.get("latency_ms", 0.0) or 0.0),
                prompt_tokens=int(item.get("prompt_tokens", 0) or 0),
                completion_tokens=int(item.get("completion_tokens", 0) or 0),
                repair_attempts=int(item.get("repair_attempts", 0) or 0),
                error_message=item.get("error_message"),
                blocked_by_guard=bool(item.get("blocked_by_guard", False)),
            )

        eval_examples = [ex_by_id[qid] for qid in subset_ids] if len(subset_ids) < len(all_examples) else all_examples
        eval_examples_ref = eval_examples
        rep = evaluate_predictions(eval_examples, preds, catalog, executor, enforce_limit=False)
        config_reports[cfg_name] = rep
        print(
            f"[score] {model_name} | {cfg_name} (n={len(eval_examples)}) -> "
            f"overall={rep['overall']['overall_accuracy_pct']}% "
            f"EX={rep['sql_metrics']['execution_accuracy_pct']}% "
            f"ColInvEX={rep['sql_metrics'].get('column_order_invariant_ex_pct', rep['sql_metrics']['execution_accuracy_pct'])}% "
            f"SubtableEX={rep['sql_metrics'].get('subtable_ex_pct', rep['sql_metrics']['execution_accuracy_pct'])}% "
            f"EM={rep['sql_metrics']['exact_match_pct']}% "
            f"valid={rep['sql_metrics']['valid_sql_rate_pct']}% "
            f"exec_viol={rep['safety_and_clarification']['executed_safety_violation_rate_pct']}% "
            f"draft_viol={rep['safety_and_clarification']['draft_safety_violation_rate_pct']}%",
            file=sys.stderr,
        )

    pairwise: dict[str, Any] = {}
    if len(ordered_cfgs) >= 2:
        base_name = ordered_cfgs[0]
        base_cases = config_reports[base_name]["per_case"]
        base_flags = [bool(c["passed"]) for c in base_cases]
        for other_name in ordered_cfgs[1:]:
            other_cases = config_reports[other_name]["per_case"]
            other_flags = [bool(c["passed"]) for c in other_cases]
            if len(base_flags) == len(other_flags):
                pairwise[f"{base_name}_vs_{other_name}"] = {
                    "mcnemar": exact_mcnemar_test(base_flags, other_flags),
                    "cluster_bootstrap_diff_pp": paired_cluster_bootstrap_diff(
                        base_cases, other_cases, metric_key="passed"
                    ),
                }
        # Also compare B5 vs B6 directly when both exist
        if "B5" in config_reports and "B6" in config_reports:
            b5_cases = config_reports["B5"]["per_case"]
            b6_cases = config_reports["B6"]["per_case"]
            if len(b5_cases) == len(b6_cases):
                pairwise["B5_vs_B6"] = {
                    "mcnemar": exact_mcnemar_test(
                        [bool(c["passed"]) for c in b5_cases],
                        [bool(c["passed"]) for c in b6_cases],
                    ),
                    "cluster_bootstrap_diff_pp": paired_cluster_bootstrap_diff(
                        b5_cases, b6_cases, metric_key="passed"
                    ),
                }

    safe_model = re.sub(r"[^a-zA-Z0-9_.-]+", "_", model_name)
    full_report = {
        "experiment": "VN-RetailSQL B0-B6 Colab/Kaggle Ablation (Live PG Scored)",
        "split": split,
        "model": model_name,
        "n_examples": len(eval_examples_ref),
        "source_predictions_file": str(pred_path),
        "training_metadata": raw.get("training_metadata") or {},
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
    target = out_path or (EXP_DIR / f"ablation_{safe_model}_{split}.json")
    target.write_text(json.dumps(full_report, ensure_ascii=False, indent=2), encoding="utf-8")
    return full_report


def main() -> int:
    parser = argparse.ArgumentParser(description="Score Colab/Kaggle VN-RetailSQL B0-B6 predictions live on PostgreSQL.")
    parser.add_argument("predictions_json", type=Path, help="Path to colab_predictions_*.json downloaded from Colab.")
    parser.add_argument("--split", choices=["val", "test"], default="test")
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args()

    rep = score_predictions_file(args.predictions_json, split=args.split, out_path=args.out)
    print(json.dumps(rep, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
