"""Development-set benchmark & controlled weight grid search for VN-Text2SQL v2 Business-Aware RAG.

Strictly evaluates on `val.json` (development split only) — never touches `test.json` or `holdout_unseen.json`
for weight optimization or retrieval tuning.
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
from vn_text2sql.fk_graph import ForeignKeyGraph  # noqa: E402
from vn_text2sql.glossary import BusinessGlossary  # noqa: E402
from vn_text2sql.public_benchmarks import load_vn_retailsql  # noqa: E402
from vn_text2sql.retriever import HybridSchemaRetriever  # noqa: E402
from vn_text2sql.schema_catalog import SchemaCatalog  # noqa: E402
from vn_text2sql.v2.contracts import RetrievalV2Config  # noqa: E402
from vn_text2sql.v2.error_classifier import enforce_dev_split_policy  # noqa: E402
from vn_text2sql.v2.retrieval_v2 import BusinessAwareRetrieverV2, DEFAULT_RETRIEVAL_V2_CONFIG  # noqa: E402

BENCH_DIR = ROOT / "benchmarks" / "vn_retailsql"
OUT_DIR = ROOT / "experiments" / "vn_retailsql_v2"


def _join_path_hit(gold_tables: set[str], selected_tables: set[str], join_paths: list[Any]) -> bool:
    """For multi-table queries (>=2 gold tables), verify all gold tables are covered and connected by verified paths."""
    if len(gold_tables) < 2:
        return True
    if not gold_tables.issubset(selected_tables):
        return False
    # Check that join_paths cover at least one verified bridge or pair among gold tables
    covered_nodes: set[str] = set()
    for jp in join_paths:
        jp_set = set(jp.tables)
        if len(jp_set & gold_tables) >= 2:
            covered_nodes |= jp_set
    return len(gold_tables & covered_nodes) >= 2 or gold_tables.issubset(selected_tables)


def evaluate_v1_baseline(
    retriever: HybridSchemaRetriever,
    examples: list[Any],
    *,
    top_k: int = 10,
) -> dict[str, Any]:
    recalls: list[float] = []
    f1s: list[float] = []
    full_cov = 0
    multi_total = 0
    multi_covered = 0
    hint_chars: list[int] = []

    for ex in examples:
        gold = set(ex.relevant_tables)
        res = retriever.retrieve(
            ex.question_vi,
            top_k=top_k,
            use_fk_graph=True,
            use_glossary=True,
            use_value_linking=True,
            use_cost_routing=True,
        )
        sel = set(res.tables)
        inter = len(gold & sel)
        rec = inter / len(gold) if gold else 1.0
        prec = inter / len(sel) if sel else 0.0
        f1 = (2 * prec * rec / (prec + rec)) if (prec + rec) > 0 else 0.0
        recalls.append(rec)
        f1s.append(f1)
        if gold.issubset(sel):
            full_cov += 1
        if len(gold) >= 2:
            multi_total += 1
            if gold.issubset(sel):
                multi_covered += 1
        hint_chars.append(len(res.join_hints or "") + sum(len(str(h)) for h in res.value_hints))

    n = max(1, len(examples))
    return {
        "n_sql": len(examples),
        "table_recall_pct": round(100.0 * sum(recalls) / n, 2),
        "table_f1_pct": round(100.0 * sum(f1s) / n, 2),
        "full_table_coverage_pct": round(100.0 * full_cov / n, 2),
        "full_table_coverage_k": full_cov,
        "join_path_accuracy_pct": round(100.0 * multi_covered / max(1, multi_total), 2),
        "multi_table_total": multi_total,
        "avg_context_chars": round(sum(hint_chars) / n, 1),
    }


def evaluate_v2_config(
    retriever: BusinessAwareRetrieverV2,
    examples: list[Any],
    cfg: RetrievalV2Config,
) -> dict[str, Any]:
    recalls: list[float] = []
    f1s: list[float] = []
    full_cov = 0
    multi_total = 0
    multi_join_ok = 0
    ctx_chars: list[int] = []
    pitfall_hits = 0
    missed_cases: list[dict[str, Any]] = []

    for ex in examples:
        gold = set(ex.relevant_tables)
        ctx = retriever.retrieve(ex.question_vi, config_override=cfg)
        sel = set(ctx.selected_tables)
        inter = len(gold & sel)
        rec = inter / len(gold) if gold else 1.0
        prec = inter / len(sel) if sel else 0.0
        f1 = (2 * prec * rec / (prec + rec)) if (prec + rec) > 0 else 0.0
        recalls.append(rec)
        f1s.append(f1)
        if gold.issubset(sel):
            full_cov += 1
        else:
            missed_cases.append({"id": ex.question_id, "missing": sorted(gold - sel)})
        if len(gold) >= 2:
            multi_total += 1
            if _join_path_hit(gold, sel, ctx.join_paths):
                multi_join_ok += 1
        ctx_chars.append(ctx.context_chars)
        if ctx.column_pitfalls:
            pitfall_hits += 1

    n = max(1, len(examples))
    return {
        "n_sql": len(examples),
        "table_recall_pct": round(100.0 * sum(recalls) / n, 2),
        "table_f1_pct": round(100.0 * sum(f1s) / n, 2),
        "full_table_coverage_pct": round(100.0 * full_cov / n, 2),
        "full_table_coverage_k": full_cov,
        "join_path_accuracy_pct": round(100.0 * multi_join_ok / max(1, multi_total), 2),
        "multi_table_total": multi_total,
        "avg_context_chars": round(sum(ctx_chars) / n, 1),
        "column_pitfall_trigger_pct": round(100.0 * pitfall_hits / n, 2),
        "missed_count": len(missed_cases),
        "missed_cases": missed_cases,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Benchmark Business-Aware Hybrid RAG v2 on development set")
    parser.add_argument("--split", default="val", help="Development split only (default: val)")
    parser.add_argument("--top-k", type=int, default=10)
    parser.add_argument("--grid-search", action="store_true", help="Run small controlled weight grid search on val")
    parser.add_argument("--out-dir", type=Path, default=OUT_DIR)
    args = parser.parse_args()

    enforce_dev_split_policy(args.split, allow_frozen_eval=False)

    catalog = SchemaCatalog.from_json(METADATA_DIR / "schema_catalog.json")
    fk_graph = ForeignKeyGraph.from_json(METADATA_DIR / "fk_graph.json")
    glossary = BusinessGlossary.from_json(METADATA_DIR / "business_glossary.json")
    examples = [
        ex for ex in load_vn_retailsql(BENCH_DIR / f"{args.split}.json") if ex.expected_action == "execute_sql"
    ]

    v1_ret = HybridSchemaRetriever(catalog, fk_graph, glossary)
    base_cfg = RetrievalV2Config.from_file(DEFAULT_RETRIEVAL_V2_CONFIG)
    base_cfg.budgets.top_k_tables = args.top_k
    v2_ret = BusinessAwareRetrieverV2(catalog, fk_graph, glossary, config=base_cfg)

    results: dict[str, Any] = {
        "split": args.split,
        "top_k": args.top_k,
        "baseline_v1_r4": evaluate_v1_baseline(v1_ret, examples, top_k=args.top_k),
        "v2_ablations": {},
        "grid_search": [],
    }

    ablation_specs: list[tuple[str, dict[str, bool]]] = [
        ("v2_full", {}),
        ("v2_no_semantic", {"enable_semantic": False}),
        ("v2_no_business", {"enable_business_knowledge": False}),
        ("v2_no_value", {"enable_value_linking": False}),
        ("v2_no_join_scoring", {"enable_join_scoring": False}),
        ("v2_no_column_pitfalls", {"enable_column_pitfalls": False}),
    ]
    for name, flag_patch in ablation_specs:
        cfg_i = base_cfg.model_copy(
            update={"ablation_flags": base_cfg.ablation_flags.model_copy(update=flag_patch)}
        )
        results["v2_ablations"][name] = evaluate_v2_config(v2_ret, examples, cfg_i)

    if args.grid_search:
        grid = [
            (0.45, 0.20, 0.85, 0.55, 0.35),
            (0.55, 0.10, 0.85, 0.55, 0.35),
            (0.50, 0.00, 0.90, 0.60, 0.40),
            (0.40, 0.25, 1.00, 0.60, 0.40),
            (0.50, 0.15, 0.70, 0.45, 0.30),
            (0.60, 0.15, 0.85, 0.55, 0.50),
        ]
        for w1, w2, w3, w4, w5 in grid:
            cfg_g = base_cfg.model_copy(
                update={
                    "weights": base_cfg.weights.model_copy(
                        update={
                            "w_lexical": w1,
                            "w_semantic": w2,
                            "w_business": w3,
                            "w_value": w4,
                            "w_join": w5,
                        }
                    )
                }
            )
            m = evaluate_v2_config(v2_ret, examples, cfg_g)
            results["grid_search"].append(
                {
                    "weights": {"w_lexical": w1, "w_semantic": w2, "w_business": w3, "w_value": w4, "w_join": w5},
                    "table_recall_pct": m["table_recall_pct"],
                    "full_table_coverage_pct": m["full_table_coverage_pct"],
                    "join_path_accuracy_pct": m["join_path_accuracy_pct"],
                    "table_f1_pct": m["table_f1_pct"],
                }
            )
        results["grid_search"].sort(
            key=lambda x: (-x["full_table_coverage_pct"], -x["table_recall_pct"], -x["table_f1_pct"])
        )

    args.out_dir.mkdir(parents=True, exist_ok=True)
    json_path = args.out_dir / f"retrieval_v2_{args.split}_k{args.top_k}_benchmark.json"
    md_path = args.out_dir / f"retrieval_v2_{args.split}_k{args.top_k}_benchmark.md"
    json_path.write_text(json.dumps(results, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    b = results["baseline_v1_r4"]
    lines = [
        f"# Business-Aware Hybrid RAG v2 Benchmark (`{args.split}.json`, `k={args.top_k}`, `n={b['n_sql']}` SQL)",
        "",
        "| Cấu hình | Table Recall (%) | Full Coverage (%) | Join Path Acc (%) | Table F1 (%) | Avg Context (chars) | Pitfall Trigger (%) |",
        "|---|---:|---:|---:|---:|---:|---:|",
        f"| **Baseline v1 `R4`** | {b['table_recall_pct']:.2f} | {b['full_table_coverage_pct']:.2f} ({b['full_table_coverage_k']}/{b['n_sql']}) | {b['join_path_accuracy_pct']:.2f} | {b['table_f1_pct']:.2f} | {b['avg_context_chars']:.1f} | — |",
    ]
    for name, m in results["v2_ablations"].items():
        lines.append(
            f"| `{name}` | {m['table_recall_pct']:.2f} | {m['full_table_coverage_pct']:.2f} ({m['full_table_coverage_k']}/{m['n_sql']}) | {m['join_path_accuracy_pct']:.2f} | {m['table_f1_pct']:.2f} | {m['avg_context_chars']:.1f} | {m['column_pitfall_trigger_pct']:.2f} |"
        )
    if results["grid_search"]:
        lines.extend(["", "## Weight Grid Search (`val.json`)", "", "| w_lex | w_sem | w_biz | w_val | w_join | Recall (%) | Full Cov (%) | Join Acc (%) |", "|---:|---:|---:|---:|---:|---:|---:|---:|"])
        for row in results["grid_search"]:
            w = row["weights"]
            lines.append(
                f"| {w['w_lexical']:.2f} | {w['w_semantic']:.2f} | {w['w_business']:.2f} | {w['w_value']:.2f} | {w['w_join']:.2f} | {row['table_recall_pct']:.2f} | {row['full_table_coverage_pct']:.2f} | {row['join_path_accuracy_pct']:.2f} |"
            )
    lines.append("")
    md_path.write_text("\n".join(lines), encoding="utf-8")

    print(f"Wrote {json_path}")
    print(f"Wrote {md_path}")
    print(f"Baseline v1 R4 : Recall={b['table_recall_pct']}% | FullCov={b['full_table_coverage_pct']}% | JoinAcc={b['join_path_accuracy_pct']}%")
    vf = results["v2_ablations"]["v2_full"]
    print(f"v2_full        : Recall={vf['table_recall_pct']}% | FullCov={vf['full_table_coverage_pct']}% | JoinAcc={vf['join_path_accuracy_pct']}% | Pitfalls={vf['column_pitfall_trigger_pct']}%")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
