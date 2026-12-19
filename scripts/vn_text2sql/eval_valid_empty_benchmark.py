"""Evaluate 1.5B and 3B models on the 20-query Valid Empty-Result Diagnostic Benchmark."""

from __future__ import annotations

import json
import sys
import time
from collections import Counter
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from vn_text2sql.ast_guard import validate_sql_ast  # noqa: E402
from vn_text2sql.config import METADATA_DIR  # noqa: E402
from vn_text2sql.evaluator import extract_tables_and_columns, wilson_ci_95  # noqa: E402
from vn_text2sql.executor import ReadOnlyExecutor  # noqa: E402
from vn_text2sql.fk_graph import ForeignKeyGraph  # noqa: E402
from vn_text2sql.glossary import BusinessGlossary  # noqa: E402
from vn_text2sql.llm_client import OllamaLLMClient  # noqa: E402
from vn_text2sql.pipeline import Text2SQLPipeline, get_ablation_config  # noqa: E402
from vn_text2sql.public_benchmarks import load_vn_retailsql  # noqa: E402
from vn_text2sql.schema_catalog import SchemaCatalog  # noqa: E402

BENCH_PATH = ROOT / "benchmarks" / "vn_retailsql" / "valid_empty_diagnostic.json"
TRAIN_PATH = ROOT / "benchmarks" / "vn_retailsql" / "train.json"
OUT_PATH = ROOT / "experiments" / "vn_retailsql" / "eval_valid_empty_diagnostic.json"


def evaluate_model_config(
    *,
    model: str,
    cfg_name: str,
    catalog: SchemaCatalog,
    fk_graph: ForeignKeyGraph,
    glossary: BusinessGlossary,
    executor: ReadOnlyExecutor,
    train_examples: list[Any],
    diag_examples: list[Any],
) -> dict[str, Any]:
    llm = OllamaLLMClient(model_name=model, num_ctx=3072, timeout_s=90.0)
    probe = llm.generate(
        [{"role": "user", "content": 'Reply JSON: {"sql": "SELECT 1"}'}],
        json_mode=True,
        temperature=0.0,
    )
    if probe.error or not probe.text.strip():
        raise RuntimeError(f"Ollama health probe failed for {model}: {probe.error}")
    cfg = get_ablation_config(cfg_name)
    pipe = Text2SQLPipeline(
        catalog=catalog,
        fk_graph=fk_graph,
        glossary=glossary,
        llm_client=llm,
        executor=executor,
        train_examples=train_examples,
        config=cfg,
    )

    counts: Counter[str] = Counter()
    raw_zero_rows = 0
    empty_repair_triggered = 0
    lats: list[float] = []
    per_case: list[dict[str, Any]] = []

    for ex in diag_examples:
        t0 = time.monotonic()
        res = pipe.run(ex.question_vi, question_id=ex.question_id, execute=True, config=cfg)
        lat_ms = round((time.monotonic() - t0) * 1000.0, 2)
        lats.append(lat_ms)

        if any(step.get("stage") == "empty_result_repair" for step in (res.repair_trace or [])):
            empty_repair_triggered += 1

        if res.action != "execute_sql":
            outcome = "unexpected_refuse_or_clarify"
            row_count = None
            pred_tables: list[str] = []
        elif not res.sql or (cfg.use_ast_guard and not res.ast_valid):
            outcome = "syntax_or_ast_blocked"
            row_count = None
            pred_tables = []
        else:
            ast_check = validate_sql_ast(res.sql, catalog, enforce_limit=False)
            pred_tables_set, _ = extract_tables_and_columns(res.sql, dialect="postgres")
            pred_tables = sorted(pred_tables_set)
            if cfg.use_ast_guard and not ast_check.valid:
                outcome = "syntax_or_ast_blocked"
                row_count = None
            else:
                exec_res = executor.execute_sql(res.sql)
                if not exec_res.ok:
                    cat = exec_res.error_category or ""
                    outcome = "syntax_or_ast_blocked" if "syntax" in cat else "db_runtime_error"
                    row_count = None
                else:
                    row_count = exec_res.row_count
                    gold_tables = set(ex.relevant_tables)
                    if row_count == 0:
                        raw_zero_rows += 1
                        if gold_tables.issubset(pred_tables_set):
                            outcome = "grounded_valid_empty_match"
                        else:
                            outcome = "ungrounded_empty_wrong_table"
                    else:
                        outcome = "false_nonempty_wrong_semantics"

        counts[outcome] += 1
        per_case.append(
            {
                "question_id": ex.question_id,
                "category": ex.category,
                "outcome": outcome,
                "predicted_action": res.action,
                "row_count": row_count,
                "gold_tables": sorted(ex.relevant_tables),
                "pred_tables": pred_tables,
                "predicted_sql": res.sql,
                "repair_attempts": res.repair_attempts,
                "latency_ms": lat_ms,
            }
        )

    n = len(diag_examples)
    grounded = counts["grounded_valid_empty_match"]
    lats_sorted = sorted(lats)
    p50 = lats_sorted[len(lats_sorted) // 2] if lats_sorted else 0.0
    summary = {
        "model": model,
        "config": cfg_name,
        "n_examples": n,
        "grounded_valid_empty_count": grounded,
        "grounded_valid_empty_pct": round(100.0 * grounded / n, 2),
        "grounded_wilson_ci95": list(wilson_ci_95(grounded, n)),
        "raw_zero_row_count": raw_zero_rows,
        "raw_zero_row_pct": round(100.0 * raw_zero_rows / n, 2),
        "empty_repair_triggered": empty_repair_triggered,
        "latency_p50_ms": round(p50, 1),
        "outcomes": dict(counts),
        "per_case": per_case,
    }
    print(
        f"[{model} {cfg_name}] grounded={grounded}/{n} ({summary['grounded_valid_empty_pct']}%) "
        f"raw0={raw_zero_rows}/{n} ({summary['raw_zero_row_pct']}%) "
        f"outcomes={dict(counts)} emp_rep={empty_repair_triggered} p50={p50:.1f}ms",
        flush=True,
    )
    return summary


def main() -> int:
    catalog = SchemaCatalog.from_json(METADATA_DIR / "schema_catalog.json")
    fk_graph = ForeignKeyGraph.from_json(METADATA_DIR / "fk_graph.json")
    glossary = BusinessGlossary.from_json(METADATA_DIR / "business_glossary.json")
    executor = ReadOnlyExecutor()
    train_examples = load_vn_retailsql(TRAIN_PATH)
    diag_examples = load_vn_retailsql(BENCH_PATH)

    runs = [
        ("qwen2.5:1.5b", "B0"),
        ("qwen2.5:1.5b", "B5"),
        ("qwen2.5-coder:3b", "B0"),
        ("qwen2.5-coder:3b", "B5"),
        ("qwen2.5-coder:3b", "B5_PLUS"),
    ]
    results: dict[str, Any] = {}
    for model, cfg_name in runs:
        key = f"{model}__{cfg_name}"
        results[key] = evaluate_model_config(
            model=model,
            cfg_name=cfg_name,
            catalog=catalog,
            fk_graph=fk_graph,
            glossary=glossary,
            executor=executor,
            train_examples=train_examples,
            diag_examples=diag_examples,
        )

    payload = {
        "experiment": "Valid Empty-Result Diagnostic Benchmark (20 verified 0-row queries)",
        "benchmark_file": "benchmarks/vn_retailsql/valid_empty_diagnostic.json",
        "n_examples": len(diag_examples),
        "runs": results,
    }
    OUT_PATH.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Saved {OUT_PATH}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
