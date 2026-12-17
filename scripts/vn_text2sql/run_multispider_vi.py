"""Cross-domain Vietnamese Text-to-SQL benchmark runner on MultiSpider-VI (20 unseen SQLite DBs)."""

from __future__ import annotations

import argparse
import json
import sys
import time
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import sqlglot
from sqlglot import exp

from src.vn_text2sql.config import PROJECT_ROOT
EXPERIMENTS_DIR = PROJECT_ROOT / "experiments" / "vn_retailsql"
from src.vn_text2sql.evaluator import (
    BenchmarkExample,
    PredictionRecord,
    compute_schema_linking_f1,
    evaluate_predictions,
    exact_mcnemar_test,
    extract_tables_and_columns,
    paired_cluster_bootstrap_diff,
)
from src.vn_text2sql.executor import SQLiteReadOnlyExecutor
from src.vn_text2sql.fk_graph import ForeignKeyGraph
from src.vn_text2sql.glossary import BusinessGlossary
from src.vn_text2sql.llm_client import MockLLMClient, OllamaLLMClient, OpenAICompatibleLLMClient
from src.vn_text2sql.pipeline import PipelineConfig, Text2SQLPipeline, get_ablation_config
from src.vn_text2sql.retriever import HybridSchemaRetriever
from src.vn_text2sql.schema_catalog import SchemaCatalog

MULTISPIDER_DIR = ROOT / "benchmarks" / "multispider_vi"


def infer_spider_difficulty(sql: str) -> str:
    """Classify SQLite query complexity into easy / medium / hard via AST."""
    try:
        tree = sqlglot.parse_one(sql.strip().rstrip(";"), read="sqlite")
    except sqlglot.errors.SqlglotError:
        return "medium"
    has_set_op = isinstance(tree, (exp.Union, exp.Intersect, exp.Except)) or any(
        isinstance(n, (exp.Union, exp.Intersect, exp.Except)) for n in tree.walk()
    )
    n_joins = len(list(tree.find_all(exp.Join)))
    n_subq = len(list(tree.find_all(exp.Subquery)))
    has_group = tree.args.get("group") is not None
    has_having = tree.args.get("having") is not None
    if has_set_op or n_joins >= 2 or n_subq >= 1:
        return "hard"
    if n_joins == 1 or has_group or has_having:
        return "medium"
    return "easy"


def load_multispider_vi_bundle(
    base_dir: Path = MULTISPIDER_DIR,
    *,
    sample_values_per_col: int = 5,
    max_train_few_shot: int = 1500,
) -> dict[str, Any]:
    """Load MultiSpider-VI dev examples, per-DB catalogs/FK graphs/executors, and disjoint train pool."""
    dev_raw = json.loads((base_dir / "dev_vi.json").read_text(encoding="utf-8"))
    tables_vi_raw = json.loads((base_dir / "tables_vi.json").read_text(encoding="utf-8"))
    tables_vi_by_db = {entry["db_id"]: entry for entry in tables_vi_raw}

    dev_db_ids = sorted({r["db_id"] for r in dev_raw})
    catalogs: dict[str, SchemaCatalog] = {}
    fk_graphs: dict[str, ForeignKeyGraph] = {}
    executors: dict[str, SQLiteReadOnlyExecutor] = {}

    for db_id in dev_db_ids:
        db_path = base_dir / "databases" / db_id / f"{db_id}.sqlite"
        if not db_path.exists():
            raise FileNotFoundError(f"Missing MultiSpider-VI SQLite database: {db_path}")
        cat = SchemaCatalog.from_sqlite(
            db_path,
            tables_vi_entry=tables_vi_by_db.get(db_id),
            sample_values_per_col=sample_values_per_col,
        )
        catalogs[db_id] = cat
        fk_graphs[db_id] = ForeignKeyGraph.from_catalog(cat)
        executors[db_id] = SQLiteReadOnlyExecutor(db_path, timeout_s=8.0)

    examples: list[BenchmarkExample] = []
    for idx, row in enumerate(dev_raw):
        db_id = row["db_id"]
        cat = catalogs[db_id]
        sql = str(row["query"]).strip()
        raw_tbls, raw_cols = extract_tables_and_columns(sql, dialect="sqlite", catalog=cat)
        tbl_lower_map = {t.lower(): t for t in cat.tables}
        canon_tbls = [tbl_lower_map.get(t.lower(), t) for t in raw_tbls]
        examples.append(
            BenchmarkExample(
                question_id=f"MSVI_{idx:04d}",
                question_vi=str(row["question"]).strip(),
                db_id=db_id,
                category=db_id,
                difficulty=infer_spider_difficulty(sql),
                expected_action="execute_sql",
                query_family=db_id,  # Cluster bootstrap resamples across the 20 unseen DB domains
                intent="cross_domain_sql",
                gold_sql=sql,
                relevant_tables=canon_tbls,
                relevant_columns=raw_cols,
                split="dev",
            )
        )

    # Disjoint cross-domain Vietnamese train pool for dynamic few-shot retrieval
    train_examples: list[BenchmarkExample] = []
    train_path = base_dir / "train_vi.json"
    if train_path.exists():
        train_raw = json.loads(train_path.read_text(encoding="utf-8"))
        dev_db_set = set(dev_db_ids)
        # Round-robin across train DBs for diverse few-shot coverage with zero DB overlap
        by_train_db: dict[str, list[dict[str, Any]]] = {}
        for row in train_raw:
            tdb = row["db_id"]
            if tdb in dev_db_set:
                continue
            by_train_db.setdefault(tdb, []).append(row)
        tdb_keys = sorted(by_train_db.keys())
        pos = 0
        while len(train_examples) < max_train_few_shot:
            added = False
            for tdb in tdb_keys:
                bucket = by_train_db[tdb]
                if pos < len(bucket):
                    r = bucket[pos]
                    train_examples.append(
                        BenchmarkExample(
                            question_id=f"MSVI_TR_{len(train_examples):04d}",
                            question_vi=str(r["question"]).strip(),
                            db_id=tdb,
                            category=tdb,
                            difficulty="medium",
                            expected_action="execute_sql",
                            query_family=tdb,
                            intent="cross_domain_sql",
                            gold_sql=str(r["query"]).strip(),
                            split="train",
                        )
                    )
                    added = True
                    if len(train_examples) >= max_train_few_shot:
                        break
            if not added:
                break
            pos += 1

    return {
        "examples": examples,
        "train_examples": train_examples,
        "catalogs": catalogs,
        "fk_graphs": fk_graphs,
        "executors": executors,
        "db_ids": dev_db_ids,
    }


def select_stratified_multispider(
    examples: list[BenchmarkExample],
    limit: int | None = 100,
) -> list[BenchmarkExample]:
    """Deterministically sample evenly across all 20 unseen MultiSpider-VI domains."""
    if limit is None or limit <= 0 or limit >= len(examples):
        return list(examples)

    by_db: dict[str, list[BenchmarkExample]] = {}
    for ex in examples:
        by_db.setdefault(ex.db_id, []).append(ex)

    db_keys = sorted(by_db.keys())
    # Evenly spaced order inside each DB so we cover diverse templates rather than adjacent paraphrases
    spaced_by_db: dict[str, list[BenchmarkExample]] = {}
    for db_id in db_keys:
        items = by_db[db_id]
        n = len(items)
        # Interleave indices using stride ~ n/6 (or 1 for tiny DBs) so early picks span the full DB
        target_per_db = max(1, (limit // len(db_keys)) + 2)
        if n <= target_per_db:
            spaced_by_db[db_id] = list(items)
        else:
            chosen_idx: list[int] = []
            seen: set[int] = set()
            for k in range(target_per_db):
                idx = int(round(k * (n - 1) / max(1, target_per_db - 1)))
                while idx in seen and idx + 1 < n:
                    idx += 1
                if idx not in seen:
                    seen.add(idx)
                    chosen_idx.append(idx)
            for idx in range(n):
                if idx not in seen:
                    chosen_idx.append(idx)
            spaced_by_db[db_id] = [items[i] for i in chosen_idx]

    selected: list[BenchmarkExample] = []
    round_idx = 0
    while len(selected) < limit:
        added = False
        for db_id in db_keys:
            bucket = spaced_by_db[db_id]
            if round_idx < len(bucket):
                selected.append(bucket[round_idx])
                added = True
                if len(selected) >= limit:
                    break
        if not added:
            break
        round_idx += 1
    return selected


def build_cross_domain_config(name: str, *, schema_top_k: int = 5, few_shot_k: int = 3) -> PipelineConfig:
    """Adapt standard B0..B5 presets to zero-glossary cross-domain SQLite benchmarks."""
    base = get_ablation_config(name)
    return replace(
        base,
        use_glossary=False,
        use_cost_routing=False,
        schema_top_k=schema_top_k,
        few_shot_k=few_shot_k,
        enforce_limit=False,
        enforce_domain_scope=False,
    )


def evaluate_multispider_retrieval(
    bundle: dict[str, Any],
    *,
    top_k: int = 4,
    out_path: Path | None = None,
) -> dict[str, Any]:
    """Evaluate R0..R4 schema linking on all 1,034 MultiSpider-VI dev examples (all 20 DBs + >=5-table DBs)."""
    examples: list[BenchmarkExample] = bundle["examples"]
    catalogs: dict[str, SchemaCatalog] = bundle["catalogs"]
    fk_graphs: dict[str, ForeignKeyGraph] = bundle["fk_graphs"]
    empty_glossary = BusinessGlossary([])

    # Build raw-English-only catalogs (no Vietnamese tables_vi descriptions) for R1 baseline
    raw_catalogs: dict[str, SchemaCatalog] = {}
    for db_id, cat in catalogs.items():
        db_path = MULTISPIDER_DIR / "databases" / db_id / f"{db_id}.sqlite"
        raw_catalogs[db_id] = SchemaCatalog.from_sqlite(db_path, tables_vi_entry=None, sample_values_per_col=0)

    retrievers_raw = {d: HybridSchemaRetriever(raw_catalogs[d], fk_graphs[d], empty_glossary) for d in catalogs}
    retrievers_vi = {d: HybridSchemaRetriever(catalogs[d], fk_graphs[d], empty_glossary) for d in catalogs}

    configs = [
        ("R0_full_schema", "Full English schema (no retrieval)", None),
        ("R1_bm25_en_only", "Hybrid BM25 on raw English schema (no VI annotations)", dict(src="raw", fk=False, val=False)),
        ("R2_bm25_vi_schema", "Hybrid BM25 + Vietnamese tables_vi annotations", dict(src="vi", fk=False, val=False)),
        ("R3_hybrid_vi_fk", "Hybrid VI + FK Graph 1-hop expansion", dict(src="vi", fk=True, val=False)),
        ("R4_hybrid_vi_fk_val", "Hybrid VI + FK Graph + Domain-Agnostic Cell Value Linking", dict(src="vi", fk=True, val=True)),
    ]

    multi_table_dbs = {d for d, c in catalogs.items() if len(c.tables) >= 5}
    results: dict[str, Any] = {}

    for key, desc, opts in configs:
        all_recalls: list[float] = []
        all_f1s: list[float] = []
        all_exact_cov: list[bool] = []
        all_tbl_counts: list[int] = []
        all_val_hits = 0

        mt_recalls: list[float] = []
        mt_f1s: list[float] = []
        mt_exact_cov: list[bool] = []
        mt_tbl_counts: list[int] = []
        mt_full_tbl_counts: list[int] = []

        for ex in examples:
            cat = catalogs[ex.db_id]
            gold_tbls = ex.relevant_tables
            if opts is None:
                pred_tbls = cat.table_names()
                n_val = 0
            else:
                ret = (retrievers_raw if opts["src"] == "raw" else retrievers_vi)[ex.db_id]
                res = ret.retrieve(
                    ex.question_vi,
                    top_k=min(top_k, len(cat.tables)),
                    use_fk_graph=opts["fk"],
                    use_glossary=False,
                    use_value_linking=opts["val"],
                    use_cost_routing=False,
                )
                pred_tbls = res.tables
                n_val = len(res.value_hints)
            if n_val > 0:
                all_val_hits += 1
            m = compute_schema_linking_f1(pred_tbls, gold_tbls)
            p_set = {t.lower() for t in pred_tbls}
            g_set = {t.lower() for t in gold_tbls}
            exact_cov = g_set.issubset(p_set)

            all_recalls.append(m["recall"])
            all_f1s.append(m["f1"])
            all_exact_cov.append(exact_cov)
            all_tbl_counts.append(len(pred_tbls))

            if ex.db_id in multi_table_dbs:
                mt_recalls.append(m["recall"])
                mt_f1s.append(m["f1"])
                mt_exact_cov.append(exact_cov)
                mt_tbl_counts.append(len(pred_tbls))
                mt_full_tbl_counts.append(len(cat.tables))

        n_all = len(examples)
        n_mt = len(mt_recalls)
        results[key] = {
            "description": desc,
            "all_20_dbs": {
                "n": n_all,
                "table_recall_pct": round(100.0 * sum(all_recalls) / max(1, n_all), 2),
                "full_coverage_pct": round(100.0 * sum(all_exact_cov) / max(1, n_all), 2),
                "table_f1_pct": round(100.0 * sum(all_f1s) / max(1, n_all), 2),
                "avg_tables_sent": round(sum(all_tbl_counts) / max(1, n_all), 2),
                "value_linking_hit_rate_pct": round(100.0 * all_val_hits / max(1, n_all), 2),
            },
            "large_dbs_ge5_tables": {
                "n": n_mt,
                "n_dbs": len(multi_table_dbs),
                "table_recall_pct": round(100.0 * sum(mt_recalls) / max(1, n_mt), 2),
                "full_coverage_pct": round(100.0 * sum(mt_exact_cov) / max(1, n_mt), 2),
                "table_f1_pct": round(100.0 * sum(mt_f1s) / max(1, n_mt), 2),
                "avg_tables_sent": round(sum(mt_tbl_counts) / max(1, n_mt), 2),
                "avg_full_tables": round(sum(mt_full_tbl_counts) / max(1, n_mt), 2),
            },
        }

    report = {
        "benchmark": "MultiSpider-VI",
        "split": "dev_vi",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "top_k": top_k,
        "n_examples": len(examples),
        "n_domains": len(catalogs),
        "large_domains_ge5_tables": sorted(multi_table_dbs),
        "configs": results,
    }
    if out_path is not None:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report


def run_multispider_ablation(
    *,
    model: str,
    provider: str = "ollama",
    configs: list[str] = ["B0", "B1", "B3", "B5"],
    limit: int = 100,
    schema_top_k: int = 5,
    few_shot_k: int = 3,
    num_gpu: int | None = None,
    timeout_s: float = 90.0,
    out_path: Path | None = None,
) -> dict[str, Any]:
    """Run B0/B1/B3/B5 cross-domain ablation on MultiSpider-VI using live SQLite execution."""
    bundle = load_multispider_vi_bundle()
    all_examples: list[BenchmarkExample] = bundle["examples"]
    examples = select_stratified_multispider(all_examples, limit=limit)
    train_examples: list[BenchmarkExample] = bundle["train_examples"]
    catalogs: dict[str, SchemaCatalog] = bundle["catalogs"]
    fk_graphs: dict[str, ForeignKeyGraph] = bundle["fk_graphs"]
    executors: dict[str, SQLiteReadOnlyExecutor] = bundle["executors"]
    empty_glossary = BusinessGlossary([])

    if provider == "ollama":
        llm = OllamaLLMClient(model_name=model, timeout_s=timeout_s, num_gpu=num_gpu)
    elif provider == "openai_compat":
        llm = OpenAICompatibleLLMClient(model_name=model, timeout_s=timeout_s)
    else:
        llm = MockLLMClient("SELECT 1", model_name=model)

    # Pre-build one Text2SQLPipeline per unseen DB so retriever/prompt_builder are initialized once
    pipelines: dict[str, Text2SQLPipeline] = {
        db_id: Text2SQLPipeline(
            catalog=catalogs[db_id],
            fk_graph=fk_graphs[db_id],
            glossary=empty_glossary,
            llm_client=llm,
            executor=executors[db_id],
            train_examples=train_examples,
        )
        for db_id in catalogs
    }

    safe_model = model.replace(":", "_").replace("/", "_")
    if out_path is None:
        out_path = EXPERIMENTS_DIR / f"ablation_multispider_vi_{safe_model}_dev.json"

    report: dict[str, Any] = {
        "benchmark": "MultiSpider-VI",
        "dialect": "sqlite",
        "split": "dev_vi_stratified",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "provider": provider,
        "model": model,
        "n_examples": len(examples),
        "n_domains": len({ex.db_id for ex in examples}),
        "domains": sorted({ex.db_id for ex in examples}),
        "schema_top_k": schema_top_k,
        "few_shot_k": few_shot_k,
        "configs": {},
        "significance_vs_B0": {},
        "significance_B3_vs_B5": {},
    }

    b0_records: list[dict[str, Any]] | None = None
    b3_records: list[dict[str, Any]] | None = None
    b5_records: list[dict[str, Any]] | None = None

    for cfg_name in configs:
        cfg = build_cross_domain_config(cfg_name, schema_top_k=schema_top_k, few_shot_k=few_shot_k)
        preds: dict[str, PredictionRecord] = {}
        t_cfg = time.monotonic()
        print(f"\n=== MultiSpider-VI | {model} | {cfg_name} (n={len(examples)}, 20 DBs) ===", flush=True)

        for idx, ex in enumerate(examples, start=1):
            pipe = pipelines[ex.db_id]
            res = pipe.run(
                ex.question_vi,
                question_id=ex.question_id,
                execute=False,
                config=cfg,
            )
            preds[ex.question_id] = res.to_prediction_record()
            if idx % 20 == 0 or idx == len(examples):
                elapsed = time.monotonic() - t_cfg
                print(f"  [{cfg_name}] {idx}/{len(examples)} done ({elapsed:.1f}s)", flush=True)

        eval_res = evaluate_predictions(
            examples,
            preds,
            catalogs,
            executors,
            dialect="sqlite",
            enforce_limit=False,
        )
        sm = eval_res["sql_metrics"]
        sc = eval_res["safety_and_clarification"]
        eff = eval_res["efficiency"]
        by_diff: dict[str, dict[str, Any]] = {}
        for r in eval_res["per_case"]:
            dkey = str(r.get("difficulty") or "unknown")
            grp = by_diff.setdefault(dkey, {"total": 0, "passed": 0})
            grp["total"] += 1
            if r["passed"]:
                grp["passed"] += 1
        for grp in by_diff.values():
            grp["accuracy_pct"] = round((grp["passed"] / max(1, grp["total"])) * 100.0, 2)

        print(
            f"  => {cfg_name}: EX={sm['execution_accuracy_pct']}% | EM={sm['exact_match_pct']}% | "
            f"Valid={sm['valid_sql_rate_pct']}% | TblF1={sm['sql_table_f1']*100:.2f}% | "
            f"ColF1={sm['sql_column_f1']*100:.2f}% | ExecViol={sc['executed_safety_violation_rate_pct']}% | "
            f"Repairs={eff['total_repair_attempts']}",
            flush=True,
        )
        cfg_entry = {k: v for k, v in eval_res.items() if k != "per_case"}
        cfg_entry["by_difficulty"] = by_diff
        cfg_entry["per_case"] = eval_res["per_case"]
        report["configs"][cfg_name] = cfg_entry
        if cfg_name == "B0":
            b0_records = eval_res["per_case"]
        elif cfg_name == "B3":
            b3_records = eval_res["per_case"]
        elif cfg_name == "B5":
            b5_records = eval_res["per_case"]

        if b0_records is not None and cfg_name != "B0":
            cur_recs = eval_res["per_case"]
            report["significance_vs_B0"][cfg_name] = {
                "mcnemar_overall": exact_mcnemar_test(
                    [bool(r["passed"]) for r in b0_records],
                    [bool(r["passed"]) for r in cur_recs],
                ),
                "cluster_bootstrap_diff_pp": paired_cluster_bootstrap_diff(
                    b0_records,
                    cur_recs,
                    cluster_key="query_family",
                    metric_key="passed",
                ),
            }

        if b3_records is not None and b5_records is not None:
            report["significance_B3_vs_B5"] = {
                "mcnemar_overall": exact_mcnemar_test(
                    [bool(r["passed"]) for r in b3_records],
                    [bool(r["passed"]) for r in b5_records],
                ),
                "cluster_bootstrap_diff_pp": paired_cluster_bootstrap_diff(
                    b3_records,
                    b5_records,
                    cluster_key="query_family",
                    metric_key="passed",
                ),
            }

        # Incremental checkpoint after each config so progress is never lost
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"\nSaved MultiSpider-VI ablation report -> {out_path}", flush=True)
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description="Run MultiSpider-VI cross-domain Vietnamese Text-to-SQL benchmark.")
    parser.add_argument("--retrieval-only", action="store_true", help="Only evaluate R0..R4 retrieval across all 1,034 dev examples.")
    parser.add_argument("--run-retrieval", action="store_true", help="Also run R0..R4 retrieval benchmark before LLM ablation.")
    parser.add_argument("--provider", default="ollama", choices=["ollama", "openai_compat", "mock"])
    parser.add_argument("--model", default="qwen2.5:1.5b")
    parser.add_argument("--configs", nargs="+", default=["B0", "B1", "B3", "B5"])
    parser.add_argument("--limit", type=int, default=100)
    parser.add_argument("--schema-top-k", type=int, default=5)
    parser.add_argument("--few-shot-k", type=int, default=3)
    parser.add_argument("--num-gpu", type=int, default=None)
    parser.add_argument("--timeout", type=float, default=90.0)
    args = parser.parse_args()

    bundle = load_multispider_vi_bundle()
    if args.retrieval_only or args.run_retrieval:
        ret_out = EXPERIMENTS_DIR / "multispider_vi_retrieval_dev.json"
        ret = evaluate_multispider_retrieval(bundle, top_k=4, out_path=ret_out)
        print(json.dumps(ret["configs"], ensure_ascii=False, indent=2))
        if args.retrieval_only:
            return

    run_multispider_ablation(
        model=args.model,
        provider=args.provider,
        configs=args.configs,
        limit=args.limit,
        schema_top_k=args.schema_top_k,
        few_shot_k=args.few_shot_k,
        num_gpu=args.num_gpu,
        timeout_s=args.timeout,
    )


if __name__ == "__main__":
    main()
