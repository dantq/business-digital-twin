"""Cross-domain Vietnamese Text-to-SQL benchmark runner on MultiSpider-VI (20 unseen SQLite DBs)."""

from __future__ import annotations

import argparse
import json
import sys
import time
from collections import Counter
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import sqlglot
from sqlglot import exp

from src.vn_text2sql.ast_guard import validate_sql_ast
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
    wilson_ci_95,
)
from src.vn_text2sql.executor import SQLiteReadOnlyExecutor
from src.vn_text2sql.fk_graph import ForeignKeyGraph
from src.vn_text2sql.glossary import BusinessGlossary
from src.vn_text2sql.llm_client import MockLLMClient, OllamaLLMClient, OpenAICompatibleLLMClient
from src.vn_text2sql.pipeline import PipelineConfig, Text2SQLPipeline, get_ablation_config
from src.vn_text2sql.retriever import HybridSchemaRetriever
from src.vn_text2sql.schema_catalog import SchemaCatalog

MULTISPIDER_DIR = ROOT / "benchmarks" / "multispider_vi"
DEFAULT_STRATIFIED_1000_MANIFEST = MULTISPIDER_DIR / "stratified_1000_manifest.json"
DIFFICULTY_ORDER = ("easy", "medium", "hard", "extra")
LENGTH_BUCKET_ORDER = ("short", "medium", "long")


def _spider_has_agg(unit: Any) -> bool:
    return isinstance(unit, (list, tuple)) and len(unit) > 0 and unit[0] != 0


def _spider_count_agg(units: list[Any]) -> int:
    return sum(1 for u in units if _spider_has_agg(u))


def _spider_get_nested_sql(sql: dict[str, Any]) -> list[dict[str, Any]]:
    nested: list[dict[str, Any]] = []
    from_conds = (sql.get("from") or {}).get("conds") or []
    where_conds = sql.get("where") or []
    having_conds = sql.get("having") or []
    for cond_unit in list(from_conds[::2]) + list(where_conds[::2]) + list(having_conds[::2]):
        if isinstance(cond_unit, (list, tuple)):
            if len(cond_unit) > 3 and isinstance(cond_unit[3], dict):
                nested.append(cond_unit[3])
            if len(cond_unit) > 4 and isinstance(cond_unit[4], dict):
                nested.append(cond_unit[4])
    for op_key in ("intersect", "except", "union"):
        sub = sql.get(op_key)
        if isinstance(sub, dict):
            nested.append(sub)
    return nested


def _spider_count_component1(sql: dict[str, Any]) -> int:
    count = 0
    where_conds = sql.get("where") or []
    group_by = sql.get("groupBy") or []
    order_by = sql.get("orderBy") or []
    having_conds = sql.get("having") or []
    from_obj = sql.get("from") or {}
    table_units = from_obj.get("table_units") or []
    from_conds = from_obj.get("conds") or []

    if len(where_conds) > 0:
        count += 1
    if len(group_by) > 0:
        count += 1
    if len(order_by) > 0:
        count += 1
    if sql.get("limit") is not None:
        count += 1
    if len(table_units) > 0:
        count += len(table_units) - 1
    ao = list(from_conds[1::2]) + list(where_conds[1::2]) + list(having_conds[1::2])
    if any(token == "or" for token in ao):
        count += 1
    # Spider WHERE_OPS[9] == 'like'
    if any(isinstance(cu, (list, tuple)) and len(cu) > 1 and cu[1] == 9 for cu in where_conds[::2]):
        count += 1
    return count


def _spider_count_component2(sql: dict[str, Any]) -> int:
    return len(_spider_get_nested_sql(sql))


def _spider_count_others(sql: dict[str, Any]) -> int:
    count = 0
    select_spec = sql.get("select") or [False, []]
    select_items = select_spec[1] if len(select_spec) > 1 and isinstance(select_spec[1], list) else []
    where_conds = sql.get("where") or []
    group_by = sql.get("groupBy") or []
    order_by = sql.get("orderBy") or []

    agg_count = _spider_count_agg(select_items)
    agg_count += _spider_count_agg(where_conds[::2])
    agg_count += _spider_count_agg(group_by)
    if len(order_by) > 1 and isinstance(order_by[1], (list, tuple)):
        agg_count += _spider_count_agg(
            [unit[1] for unit in order_by[1] if isinstance(unit, (list, tuple)) and len(unit) > 1]
        )
    if agg_count > 1:
        count += 1
    if len(select_items) > 1:
        count += 1
    if len(where_conds) > 1:
        count += 1
    if len(group_by) > 1:
        count += 1
    return count


def eval_spider_hardness(sql_dict_or_query: dict[str, Any] | str | None) -> str:
    """Official Spider 4-level hardness (easy | medium | hard | extra) with AST fallback."""
    if isinstance(sql_dict_or_query, dict):
        count_comp1 = _spider_count_component1(sql_dict_or_query)
        count_comp2 = _spider_count_component2(sql_dict_or_query)
        count_other = _spider_count_others(sql_dict_or_query)
        if count_comp1 <= 1 and count_other == 0 and count_comp2 == 0:
            return "easy"
        if (count_other <= 2 and count_comp1 <= 1 and count_comp2 == 0) or (
            count_comp1 == 2 and count_other < 2 and count_comp2 == 0
        ):
            return "medium"
        if (
            (count_other > 2 and count_comp1 <= 2 and count_comp2 == 0)
            or (2 < count_comp1 <= 3 and count_other <= 2 and count_comp2 == 0)
            or (count_comp1 <= 1 and count_other == 0 and count_comp2 <= 1)
        ):
            return "hard"
        return "extra"
    if isinstance(sql_dict_or_query, str):
        return infer_spider_difficulty(sql_dict_or_query)
    return "medium"


def compute_length_bucket(question: str) -> str:
    """Bucket Vietnamese question word count into short (<=14), medium (15..20), long (>=21)."""
    w = len(str(question or "").strip().split())
    if w <= 14:
        return "short"
    if w <= 20:
        return "medium"
    return "long"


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
                difficulty=eval_spider_hardness(row.get("sql") if isinstance(row.get("sql"), dict) else sql),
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


def build_stratified_1000_manifest(
    base_dir: Path = MULTISPIDER_DIR,
    out_path: Path | None = DEFAULT_STRATIFIED_1000_MANIFEST,
    *,
    target_n: int = 1000,
) -> dict[str, Any]:
    """Deterministically sample 1,000 stratified questions across 4x3 (difficulty x length) cells."""
    dev_raw = json.loads((base_dir / "dev_vi.json").read_text(encoding="utf-8"))
    candidates: list[dict[str, Any]] = []
    by_cell: dict[tuple[str, str], list[dict[str, Any]]] = {
        (d, lb): [] for d in DIFFICULTY_ORDER for lb in LENGTH_BUCKET_ORDER
    }

    for idx, row in enumerate(dev_raw):
        question = str(row["question"]).strip()
        sql_obj = row.get("sql") if isinstance(row.get("sql"), dict) else str(row.get("query", "")).strip()
        diff = eval_spider_hardness(sql_obj)
        lb = compute_length_bucket(question)
        item = {
            "question_id": f"MSVI_{idx:04d}",
            "orig_idx": idx,
            "db_id": str(row["db_id"]),
            "difficulty": diff,
            "length_bucket": lb,
            "word_count": len(question.split()),
            "char_count": len(question),
        }
        candidates.append(item)
        by_cell[(diff, lb)].append(item)

    total_n = len(candidates)
    if target_n <= 0 or target_n >= total_n:
        selected = list(candidates)
    else:
        cell_keys = [(d, lb) for d in DIFFICULTY_ORDER for lb in LENGTH_BUCKET_ORDER]
        exact_quotas = {cell: (len(by_cell[cell]) * target_n) / max(1, total_n) for cell in cell_keys}
        alloc = {cell: min(len(by_cell[cell]), int(exact_quotas[cell])) for cell in cell_keys}
        remainder = target_n - sum(alloc.values())
        order_rank = {cell: i for i, cell in enumerate(cell_keys)}
        for cell in sorted(
            cell_keys,
            key=lambda c: (-(exact_quotas[c] - alloc[c]), order_rank[c]),
        ):
            if remainder <= 0:
                break
            if alloc[cell] < len(by_cell[cell]):
                alloc[cell] += 1
                remainder -= 1

        selected = []
        for cell in cell_keys:
            k_target = alloc[cell]
            if k_target <= 0:
                continue
            cell_items = sorted(by_cell[cell], key=lambda x: (x["db_id"], x["orig_idx"]))
            m = len(cell_items)
            if k_target >= m:
                selected.extend(cell_items)
                continue
            seen_pos: set[int] = set()
            chosen_pos: list[int] = []
            for k in range(k_target):
                pos = int(round(k * (m - 1) / max(1, k_target - 1)))
                init_pos = pos
                while pos in seen_pos and pos + 1 < m:
                    pos += 1
                if pos in seen_pos:
                    pos = init_pos
                    while pos in seen_pos and pos > 0:
                        pos -= 1
                seen_pos.add(pos)
                chosen_pos.append(pos)
            selected.extend(cell_items[p] for p in chosen_pos)

        selected.sort(key=lambda x: x["orig_idx"])

    diff_counts = Counter(item["difficulty"] for item in selected)
    len_counts = Counter(item["length_bucket"] for item in selected)
    cell_counts = Counter((item["difficulty"], item["length_bucket"]) for item in selected)
    db_counts = Counter(item["db_id"] for item in selected)

    manifest = {
        "version": "1.0",
        "benchmark": "MultiSpider-VI",
        "split": "dev_vi",
        "source_total": total_n,
        "n_examples": len(selected),
        "n_domains": len(db_counts),
        "difficulty_order": list(DIFFICULTY_ORDER),
        "length_bucket_order": list(LENGTH_BUCKET_ORDER),
        "counts_by_difficulty": {d: int(diff_counts.get(d, 0)) for d in DIFFICULTY_ORDER},
        "counts_by_length_bucket": {lb: int(len_counts.get(lb, 0)) for lb in LENGTH_BUCKET_ORDER},
        "counts_by_cell": {
            f"{d}__{lb}": int(cell_counts.get((d, lb), 0))
            for d in DIFFICULTY_ORDER
            for lb in LENGTH_BUCKET_ORDER
        },
        "counts_by_db_id": {db_id: int(db_counts[db_id]) for db_id in sorted(db_counts)},
        "items": selected,
    }
    if out_path is not None:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return manifest


def load_manifest_items(manifest_path: Path) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Load stratified manifest JSON and return (manifest_dict, items)."""
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    items = list(manifest.get("items") or [])
    if not items:
        raise ValueError(f"Manifest {manifest_path} contains no items.")
    return manifest, items


def build_cross_domain_config(name: str, *, schema_top_k: int = 5, few_shot_k: int = 3) -> PipelineConfig:
    """Adapt standard B0..B5_PLUS presets (plus zero-shot cross-domain variants) to SQLite benchmarks."""
    norm = name.strip().upper()
    if norm in {"B5_ZS", "B5_ZEROSHOT"}:
        base = get_ablation_config("B5")
        return replace(
            base,
            name="B5_zs",
            use_safety_guard=False,
            use_few_shots=False,
            use_glossary=False,
            use_cost_routing=False,
            schema_top_k=schema_top_k,
            few_shot_k=0,
            enforce_limit=False,
            enforce_domain_scope=False,
        )
    if norm in {"B5_PLUS_ZS", "B5_PLUS"}:
        base = get_ablation_config("B5_PLUS")
        return replace(
            base,
            name="B5_plus_zs",
            use_safety_guard=False,
            use_few_shots=False,
            use_glossary=False,
            use_cost_routing=False,
            schema_top_k=schema_top_k,
            few_shot_k=0,
            enforce_limit=False,
            enforce_domain_scope=False,
        )
    base = get_ablation_config(name)
    return replace(
        base,
        use_safety_guard=False,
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


def _aggregate_breakdown_group(records: list[dict[str, Any]]) -> dict[str, Any]:
    total = len(records)
    passed = sum(1 for r in records if r.get("passed"))
    em_hits = sum(1 for r in records if r.get("em_ok"))
    valid_hits = sum(1 for r in records if r.get("valid_sql"))
    repair_attempts = sum(int(r.get("repair_attempts") or 0) for r in records)
    repaired_passed = sum(1 for r in records if int(r.get("repair_attempts") or 0) > 0 and r.get("passed"))
    err_tax: Counter[str] = Counter()
    for r in records:
        if not r.get("passed") and r.get("error_category"):
            err_tax[str(r["error_category"])] += 1
    return {
        "total": total,
        "passed": passed,
        "ex_pct": round((passed / max(1, total)) * 100.0, 2) if total else 0.0,
        "em_pct": round((em_hits / max(1, total)) * 100.0, 2) if total else 0.0,
        "valid_sql_pct": round((valid_hits / max(1, total)) * 100.0, 2) if total else 0.0,
        "wilson_ci95": list(wilson_ci_95(passed, total)),
        "repair_attempts": repair_attempts,
        "repaired_passed": repaired_passed,
        "error_taxonomy": dict(sorted(err_tax.items(), key=lambda kv: (-kv[1], kv[0]))),
    }


def render_markdown_report(eval_report: dict[str, Any]) -> str:
    """Render a structured Markdown evaluation and failure-mode report from observed JSON."""
    sm = eval_report["sql_metrics"]
    eff = eval_report["efficiency"]
    cb = sm["ex_cluster_bootstrap"]
    wci = sm["ex_wilson_ci95"]

    lines: list[str] = [
        "# MultiSpider-VI Stratified 1,000-Question Evaluation Report",
        "",
        "## 1. Run & Environment Metadata",
        f"- **Benchmark**: `{eval_report.get('benchmark', 'MultiSpider-VI')}` (`{eval_report.get('split', 'dev_vi')}`, dialect `{eval_report.get('dialect', 'sqlite')}`)",
        f"- **Model**: `{eval_report.get('model', 'unknown')}` (`{eval_report.get('quantization', 'unknown')}`)",
        f"- **Pipeline Config**: `{eval_report.get('config', 'unknown')}`",
        f"- **GPU**: `{eval_report.get('gpu_name', 'unknown')}`",
        f"- **Examples / Domains**: `{eval_report.get('n_examples', 0)}` examples across `{eval_report.get('n_domains', 0)}` unseen SQLite databases",
        f"- **Generated At**: `{eval_report.get('generated_at', '')}`",
        f"- **Scored At**: `{eval_report.get('scored_at', '')}`",
        f"- **Source Predictions**: `{eval_report.get('source_predictions_file', '')}`",
        "",
        "## 2. Overall Live SQLite Execution Metrics",
        "| Metric | Value |",
        "| :--- | ---: |",
        f"| Execution Accuracy (EX) | **{sm['execution_accuracy_pct']}%** ({eval_report['overall']['total_passed']}/{eval_report['overall']['total_cases']}) |",
        f"| EX Wilson 95% CI | [{wci[0]}%, {wci[1]}%] |",
        f"| EX 20-DB Cluster Bootstrap 95% CI | [{cb['ci95_low_pct']}%, {cb['ci95_high_pct']}%] (n_clusters={cb['n_clusters']}) |",
        f"| Exact Match (EM) | {sm['exact_match_pct']}% |",
        f"| Valid SQL Rate (AST) | {sm['valid_sql_rate_pct']}% |",
        f"| SQL Table F1 / Column F1 | {sm['sql_table_f1']*100:.2f}% / {sm['sql_column_f1']*100:.2f}% |",
        f"| Total Repair Attempts | {eff['total_repair_attempts']} |",
        f"| Latency P50 / P95 (ms) | {eff['latency_p50_ms']} / {eff['latency_p95_ms']} |",
        f"| Prompt / Completion Tokens | {eff['total_prompt_tokens']} / {eff['total_completion_tokens']} |",
        "",
        "## 3. Accuracy & Repair Breakdown by Difficulty",
        "| Difficulty | Total | Passed | EX (%) | Wilson 95% CI | EM (%) | Valid SQL (%) | Repair Attempts | Repaired Passed |",
        "| :--- | ---: | ---: | ---: | :---: | ---: | ---: | ---: | ---: |",
    ]
    by_diff = eval_report["by_difficulty"]
    for d in DIFFICULTY_ORDER:
        g = by_diff.get(d, {})
        ci = g.get("wilson_ci95", [0.0, 0.0])
        lines.append(
            f"| {d} | {g.get('total', 0)} | {g.get('passed', 0)} | {g.get('ex_pct', 0.0)}% | "
            f"[{ci[0]}%, {ci[1]}%] | {g.get('em_pct', 0.0)}% | {g.get('valid_sql_pct', 0.0)}% | "
            f"{g.get('repair_attempts', 0)} | {g.get('repaired_passed', 0)} |"
        )

    lines.extend(
        [
            "",
            "## 4. Accuracy & Repair Breakdown by Question Length Bucket",
            "| Length Bucket | Total | Passed | EX (%) | Wilson 95% CI | EM (%) | Valid SQL (%) | Repair Attempts | Repaired Passed |",
            "| :--- | ---: | ---: | ---: | :---: | ---: | ---: | ---: | ---: |",
        ]
    )
    by_len = eval_report["by_length_bucket"]
    for lb in LENGTH_BUCKET_ORDER:
        g = by_len.get(lb, {})
        ci = g.get("wilson_ci95", [0.0, 0.0])
        lines.append(
            f"| {lb} | {g.get('total', 0)} | {g.get('passed', 0)} | {g.get('ex_pct', 0.0)}% | "
            f"[{ci[0]}%, {ci[1]}%] | {g.get('em_pct', 0.0)}% | {g.get('valid_sql_pct', 0.0)}% | "
            f"{g.get('repair_attempts', 0)} | {g.get('repaired_passed', 0)} |"
        )

    lines.extend(
        [
            "",
            "## 5. Difficulty x Question Length Matrix (EX%)",
            "| Difficulty \\ Length | short (w<=14) | medium (15<=w<=20) | long (w>=21) |",
            "| :--- | ---: | ---: | ---: |",
        ]
    )
    by_cell = eval_report["by_difficulty_x_length"]
    for d in DIFFICULTY_ORDER:
        row_cells = []
        for lb in LENGTH_BUCKET_ORDER:
            c = by_cell.get(f"{d}__{lb}", {})
            row_cells.append(f"{c.get('ex_pct', 0.0)}% ({c.get('passed', 0)}/{c.get('total', 0)})")
        lines.append(f"| {d} | {row_cells[0]} | {row_cells[1]} | {row_cells[2]} |")

    lines.extend(
        [
            "",
            "## 6. Overall & Stratified Error Taxonomy",
            "| Error Category | Count | Share of Failures (%) |",
            "| :--- | ---: | ---: |",
        ]
    )
    err_tax = eval_report.get("error_taxonomy", {})
    total_fail = max(1, eval_report["overall"]["total_cases"] - eval_report["overall"]["total_passed"])
    for cat, cnt in sorted(err_tax.items(), key=lambda kv: (-kv[1], kv[0])):
        lines.append(f"| `{cat}` | {cnt} | {round((cnt / total_fail) * 100.0, 2)}% |")

    lines.append("")
    lines.append("### Error Modes by Difficulty & Length Bucket")
    for d in DIFFICULTY_ORDER:
        et = by_diff.get(d, {}).get("error_taxonomy", {})
        lines.append(f"- **Difficulty `{d}`**: {json.dumps(et, ensure_ascii=False)}")
    for lb in LENGTH_BUCKET_ORDER:
        et = by_len.get(lb, {}).get("error_taxonomy", {})
        lines.append(f"- **Length `{lb}`**: {json.dumps(et, ensure_ascii=False)}")

    lines.extend(
        [
            "",
            "## 7. Per-Domain Accuracy (20 Unseen SQLite Databases)",
            "| Database | Total | Passed | Accuracy (%) |",
            "| :--- | ---: | ---: | ---: |",
        ]
    )
    for db_id, g in sorted(eval_report.get("by_domain", {}).items()):
        lines.append(f"| `{db_id}` | {g['total']} | {g['passed']} | {g['accuracy_pct']}% |")

    # Representative observed failures (up to 2 per top error category)
    failures = [r for r in eval_report.get("per_case", []) if not r.get("passed")]
    if failures:
        lines.extend(["", "## 8. Representative Observed Failure Examples"])
        seen_per_cat: Counter[str] = Counter()
        for r in failures:
            ec = str(r.get("error_category") or "unknown")
            if seen_per_cat[ec] >= 2:
                continue
            seen_per_cat[ec] += 1
            lines.extend(
                [
                    f"- **`{r['question_id']}`** (`{r['db_id']}`, `{r['difficulty']}` / `{r['length_bucket']}`, error=`{ec}`): {r['question_vi']}",
                    f"  - Gold SQL: `{r['gold_sql']}`",
                    f"  - Pred SQL: `{r['predicted_sql']}`",
                ]
            )
            if r.get("error_message"):
                lines.append(f"  - Error: `{r['error_message']}`")

    lines.append("")
    return "\n".join(lines)


def score_predictions_file(
    predictions_path: Path,
    *,
    manifest_path: Path = DEFAULT_STRATIFIED_1000_MANIFEST,
    base_dir: Path = MULTISPIDER_DIR,
    allow_partial: bool = False,
    eval_out: Path | None = None,
    report_out: Path | None = None,
    bundle: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Validate manifest coverage and score MultiSpider-VI predictions via live SQLite execution."""
    manifest, manifest_items = load_manifest_items(manifest_path)
    manifest_by_qid = {str(item["question_id"]): item for item in manifest_items}

    raw_payload = json.loads(predictions_path.read_text(encoding="utf-8"))
    if isinstance(raw_payload, dict):
        pred_rows = list(raw_payload.get("predictions") or [])
        meta = raw_payload
    elif isinstance(raw_payload, list):
        pred_rows = list(raw_payload)
        meta = {}
    else:
        raise ValueError(f"Unsupported predictions JSON root type in {predictions_path}: {type(raw_payload).__name__}")

    pred_by_qid: dict[str, dict[str, Any]] = {}
    duplicates: list[str] = []
    unknown_ids: list[str] = []
    for row in pred_rows:
        qid = str(row.get("question_id") or "").strip()
        if not qid:
            raise ValueError(f"Prediction row missing question_id in {predictions_path}")
        if qid in pred_by_qid:
            duplicates.append(qid)
            continue
        if qid not in manifest_by_qid:
            unknown_ids.append(qid)
            continue
        pred_by_qid[qid] = row

    if duplicates:
        raise ValueError(
            f"Duplicate question_id(s) in {predictions_path} ({len(duplicates)} duplicates, e.g. {duplicates[:5]})"
        )
    if unknown_ids:
        raise ValueError(
            f"Unknown question_id(s) in {predictions_path} not present in {manifest_path} "
            f"({len(unknown_ids)} unknown, e.g. {unknown_ids[:5]})"
        )

    missing_ids = [item["question_id"] for item in manifest_items if item["question_id"] not in pred_by_qid]
    if missing_ids and not allow_partial:
        raise ValueError(
            f"Strict manifest coverage check failed for {predictions_path}: "
            f"got {len(pred_by_qid)}/{len(manifest_items)} unique manifest question_ids "
            f"(missing {len(missing_ids)}, e.g. {missing_ids[:5]}). Pass --allow-partial to score partial inputs."
        )

    if bundle is None:
        bundle = load_multispider_vi_bundle(base_dir)

    ex_by_qid = {ex.question_id: ex for ex in bundle["examples"]}
    eval_examples: list[BenchmarkExample] = []
    preds_map: dict[str, PredictionRecord] = {}
    for item in manifest_items:
        qid = str(item["question_id"])
        if qid not in pred_by_qid:
            continue
        base_ex = ex_by_qid[qid]
        eval_examples.append(replace(base_ex, difficulty=str(item["difficulty"])))
        row = pred_by_qid[qid]
        preds_map[qid] = PredictionRecord(
            question_id=qid,
            predicted_action=str(row.get("predicted_action") or "execute_sql"),
            predicted_sql=row.get("predicted_sql"),
            linked_tables=list(row.get("linked_tables") or []),
            linked_columns=list(row.get("linked_columns") or []),
            latency_ms=float(row.get("latency_ms") or 0.0),
            prompt_tokens=int(row.get("prompt_tokens") or 0),
            completion_tokens=int(row.get("completion_tokens") or 0),
            repair_attempts=int(row.get("repair_attempts") or 0),
            error_message=row.get("error_message"),
            blocked_by_guard=bool(row.get("blocked_by_guard", False)),
        )

    if not eval_examples:
        raise ValueError(f"Zero matching manifest items found in {predictions_path}.")

    eval_res = evaluate_predictions(
        eval_examples,
        preds_map,
        bundle["catalogs"],
        bundle["executors"],
        dialect="sqlite",
        enforce_limit=False,
    )

    enriched_per_case: list[dict[str, Any]] = []
    for ex_item, rec in zip(eval_examples, eval_res["per_case"]):
        qid = ex_item.question_id
        m_item = manifest_by_qid[qid]
        pred_rec = preds_map[qid]
        err_msg = None
        if not rec.get("passed"):
            err_msg = pred_rec.error_message
            if not err_msg and not rec.get("valid_sql"):
                ast_check = validate_sql_ast(
                    pred_rec.predicted_sql or "",
                    bundle["catalogs"][ex_item.db_id],
                    dialect="sqlite",
                    enforce_limit=False,
                )
                err_msg = ast_check.error_message
        enriched = {
            **rec,
            "question_id": qid,
            "orig_idx": int(m_item["orig_idx"]),
            "db_id": ex_item.db_id,
            "difficulty": str(m_item["difficulty"]),
            "length_bucket": str(m_item["length_bucket"]),
            "word_count": int(m_item["word_count"]),
            "question_vi": ex_item.question_vi,
            "gold_sql": ex_item.gold_sql,
            "predicted_sql": pred_rec.predicted_sql,
            "valid_sql": bool(rec.get("valid_sql", False)),
            "em_ok": bool(rec.get("em_ok", False)),
            "ex_ok": bool(rec.get("ex_ok", False)),
            "passed": bool(rec.get("passed", False)),
            "repair_attempts": int(pred_rec.repair_attempts),
            "blocked_by_guard": bool(pred_rec.blocked_by_guard),
            "error_category": rec.get("error_category"),
            "error_message": err_msg,
            "latency_ms": float(pred_rec.latency_ms),
        }
        enriched_per_case.append(enriched)

    by_difficulty = {
        d: _aggregate_breakdown_group([r for r in enriched_per_case if r["difficulty"] == d])
        for d in DIFFICULTY_ORDER
    }
    by_length_bucket = {
        lb: _aggregate_breakdown_group([r for r in enriched_per_case if r["length_bucket"] == lb])
        for lb in LENGTH_BUCKET_ORDER
    }
    by_difficulty_x_length: dict[str, dict[str, Any]] = {}
    for d in DIFFICULTY_ORDER:
        for lb in LENGTH_BUCKET_ORDER:
            cell_recs = [r for r in enriched_per_case if r["difficulty"] == d and r["length_bucket"] == lb]
            t = len(cell_recs)
            p = sum(1 for r in cell_recs if r["passed"])
            by_difficulty_x_length[f"{d}__{lb}"] = {
                "difficulty": d,
                "length_bucket": lb,
                "total": t,
                "passed": p,
                "ex_pct": round((p / max(1, t)) * 100.0, 2) if t else 0.0,
            }

    by_domain: dict[str, dict[str, Any]] = {}
    for r in enriched_per_case:
        grp = by_domain.setdefault(r["db_id"], {"total": 0, "passed": 0})
        grp["total"] += 1
        if r["passed"]:
            grp["passed"] += 1
    for grp in by_domain.values():
        grp["accuracy_pct"] = round((grp["passed"] / max(1, grp["total"])) * 100.0, 2)
    by_domain = {k: by_domain[k] for k in sorted(by_domain)}

    report: dict[str, Any] = {
        "benchmark": "MultiSpider-VI",
        "dialect": "sqlite",
        "split": f"dev_vi_stratified_{manifest.get('n_examples', len(manifest_items))}",
        "model": meta.get("model", "unknown"),
        "quantization": meta.get("quantization", "unknown"),
        "config": meta.get("config", "B5_zs"),
        "n_examples": len(eval_examples),
        "n_domains": len(by_domain),
        "partial_evaluation": bool(missing_ids),
        "gpu_name": meta.get("gpu_name", "unknown"),
        "generated_at": meta.get("generated_at", ""),
        "scored_at": datetime.now(timezone.utc).isoformat(),
        "source_predictions_file": str(predictions_path),
        "manifest_file": str(manifest_path),
        "overall": eval_res["overall"],
        "sql_metrics": eval_res["sql_metrics"],
        "safety_and_clarification": eval_res["safety_and_clarification"],
        "efficiency": eval_res["efficiency"],
        "by_difficulty": by_difficulty,
        "by_length_bucket": by_length_bucket,
        "by_difficulty_x_length": by_difficulty_x_length,
        "by_domain": by_domain,
        "error_taxonomy": dict(sorted(eval_res["error_taxonomy"].items(), key=lambda kv: (-kv[1], kv[0]))),
        "per_case": enriched_per_case,
    }

    if eval_out is not None:
        eval_out.parent.mkdir(parents=True, exist_ok=True)
        eval_out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    if report_out is not None:
        report_out.parent.mkdir(parents=True, exist_ok=True)
        report_out.write_text(render_markdown_report(report), encoding="utf-8")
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
    manifest_path: Path | None = None,
) -> dict[str, Any]:
    """Run B0/B1/B3/B5 cross-domain ablation on MultiSpider-VI using live SQLite execution."""
    bundle = load_multispider_vi_bundle()
    all_examples: list[BenchmarkExample] = bundle["examples"]
    if manifest_path is not None:
        _, m_items = load_manifest_items(manifest_path)
        ex_by_qid = {ex.question_id: ex for ex in all_examples}
        examples = [
            replace(ex_by_qid[str(item["question_id"])], difficulty=str(item["difficulty"]))
            for item in m_items
        ]
    else:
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
    parser.add_argument("--build-stratified-1000", action="store_true", help="Build deterministic 1,000-question stratified manifest.")
    parser.add_argument("--manifest", type=Path, default=None, help="Path to stratified manifest JSON (defaults to benchmarks/multispider_vi/stratified_1000_manifest.json).")
    parser.add_argument("--score-predictions", type=Path, default=None, help="Score an existing predictions JSON live against the 20 SQLite DBs.")
    parser.add_argument("--allow-partial", action="store_true", help="Allow scoring partial predictions (<1,000 manifest items).")
    parser.add_argument("--eval-out", type=Path, default=None, help="Output path for evaluated JSON from --score-predictions.")
    parser.add_argument("--report-out", type=Path, default=None, help="Optional Markdown summary report output path for --score-predictions.")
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

    if args.build_stratified_1000:
        mf_out = args.manifest or DEFAULT_STRATIFIED_1000_MANIFEST
        manifest = build_stratified_1000_manifest(MULTISPIDER_DIR, out_path=mf_out)
        print(
            json.dumps(
                {
                    "manifest_path": str(mf_out),
                    "n_examples": manifest["n_examples"],
                    "n_domains": manifest["n_domains"],
                    "counts_by_difficulty": manifest["counts_by_difficulty"],
                    "counts_by_length_bucket": manifest["counts_by_length_bucket"],
                    "counts_by_cell": manifest["counts_by_cell"],
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return

    if args.score_predictions is not None:
        mf_path = args.manifest or DEFAULT_STRATIFIED_1000_MANIFEST
        eval_out = args.eval_out
        if eval_out is None:
            fname = args.score_predictions.name
            out_name = f"eval_{fname[len('preds_'):]}" if fname.startswith("preds_") else f"eval_{args.score_predictions.stem}.json"
            eval_out = EXPERIMENTS_DIR / out_name
        report = score_predictions_file(
            args.score_predictions,
            manifest_path=mf_path,
            allow_partial=args.allow_partial,
            eval_out=eval_out,
            report_out=args.report_out,
        )
        sm = report["sql_metrics"]
        print(
            f"Scored {report['n_examples']} examples across {report['n_domains']} DBs | "
            f"EX={sm['execution_accuracy_pct']}% | EM={sm['exact_match_pct']}% | "
            f"Valid={sm['valid_sql_rate_pct']}% -> {eval_out}"
        )
        if args.report_out is not None:
            print(f"Markdown report -> {args.report_out}")
        return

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
        manifest_path=args.manifest,
    )


if __name__ == "__main__":
    main()
