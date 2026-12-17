"""Build leak-free Mixed-Domain QLoRA dataset (VN-RetailSQL + MultiSpider-VI train_vi)."""

from __future__ import annotations

import json
import random
import sys
from collections import Counter
from pathlib import Path
from typing import Any

import sqlglot
from sqlglot import exp

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from scripts.vn_text2sql.run_multispider_vi import eval_spider_hardness
from vn_text2sql.config import METADATA_DIR
from vn_text2sql.fk_graph import ForeignKeyGraph
from vn_text2sql.glossary import BusinessGlossary
from vn_text2sql.intent_analyzer import build_contextual_question
from vn_text2sql.prompt_builder import PromptBuilder, PromptSpec
from vn_text2sql.public_benchmarks import load_vn_retailsql
from vn_text2sql.retriever import HybridSchemaRetriever
from vn_text2sql.router import estimate_query_complexity
from vn_text2sql.schema_catalog import ColumnSpec, SchemaCatalog, TableSpec

BENCH_DIR = ROOT / "benchmarks" / "vn_retailsql"
MS_DIR = ROOT / "benchmarks" / "multispider_vi"
QLORA_DIR = BENCH_DIR / "qlora"


def catalog_from_tables_vi_entry(entry: dict[str, Any]) -> SchemaCatalog:
    """Build a SQLite SchemaCatalog purely from a MultiSpider tables_vi.json entry."""
    db_id = str(entry["db_id"])
    orig_tbls = [str(t) for t in entry.get("table_names_original") or []]
    vi_tbls = [str(t) for t in entry.get("table_names") or []]
    orig_cols = entry.get("column_names_original") or []
    vi_cols = entry.get("column_names") or []
    col_types = entry.get("column_types") or []
    pk_set = {int(i) for i in (entry.get("primary_keys") or []) if isinstance(i, int)}

    fk_map: dict[int, str] = {}
    for pair in entry.get("foreign_keys") or []:
        if isinstance(pair, list) and len(pair) == 2:
            src_i, dst_i = int(pair[0]), int(pair[1])
            if 0 <= dst_i < len(orig_cols):
                dt_i, dcol = orig_cols[dst_i]
                if 0 <= dt_i < len(orig_tbls):
                    fk_map[src_i] = f"{orig_tbls[dt_i]}.{dcol}"

    cols_by_tbl: dict[int, list[ColumnSpec]] = {i: [] for i in range(len(orig_tbls))}
    vi_hints_by_tbl: dict[int, list[str]] = {i: [] for i in range(len(orig_tbls))}
    for idx, (t_i, cname) in enumerate(orig_cols):
        if not isinstance(t_i, int) or t_i < 0 or t_i >= len(orig_tbls) or cname == "*":
            continue
        ctype = str(col_types[idx]) if idx < len(col_types) else "TEXT"
        fk_target = fk_map.get(idx)
        cols_by_tbl[t_i].append(
            ColumnSpec(
                name=str(cname),
                data_type=ctype.upper(),
                is_pk=idx in pk_set,
                is_fk=fk_target is not None,
                fk_target=fk_target,
            )
        )
        if idx < len(vi_cols) and len(vi_cols[idx]) == 2:
            v_col = str(vi_cols[idx][1]).strip()
            if v_col:
                vi_hints_by_tbl[t_i].append(f"{cname}={v_col}")

    tables: dict[str, TableSpec] = {}
    for t_i, tname in enumerate(orig_tbls):
        v_tbl = vi_tbls[t_i] if t_i < len(vi_tbls) else ""
        desc_parts = [p for p in [v_tbl, ", ".join(vi_hints_by_tbl[t_i][:10])] if p]
        tables[tname] = TableSpec(
            name=tname,
            schema="",
            short_name=tname,
            table_type="BASE TABLE",
            est_rows=0,
            description=" | ".join(desc_parts),
            columns=cols_by_tbl[t_i],
        )

    return SchemaCatalog(
        db_name=db_id,
        dialect="sqlite",
        as_of=None,
        start_date=None,
        dataset_version="multispider_vi_train",
        audit_summary={"source": "tables_vi.json"},
        tables=tables,
    )


def synthesize_concise_plan(gold_sql: str, dialect: str) -> str:
    """Synthesize a deterministic concise 3-part reasoning plan directly from verified gold SQL."""
    try:
        tree = sqlglot.parse_one(gold_sql.strip().rstrip(";"), read=dialect)
    except sqlglot.errors.SqlglotError:
        return "1) chọn bảng tối thiểu; 2) lọc và gom nhóm đúng yêu cầu; 3) chiếu đúng cột."

    ctes = {c.alias for c in tree.find_all(exp.CTE) if c.alias}
    tbls: list[str] = []
    for t in tree.find_all(exp.Table):
        name = f"{t.db}.{t.name}" if t.db else str(t.name)
        if not t.db and name in ctes:
            continue
        if name not in tbls:
            tbls.append(name)

    ops: list[str] = []
    if any(isinstance(n, exp.Intersect) for n in tree.walk()):
        ops.append("INTERSECT")
    if any(isinstance(n, exp.Except) for n in tree.walk()):
        ops.append("EXCEPT")
    if any(isinstance(n, exp.Union) for n in tree.walk()):
        ops.append("UNION")
    if any(isinstance(n, exp.Subquery) for n in tree.walk()):
        ops.append("truy vấn lồng")
    if any(isinstance(n, exp.CTE) for n in tree.walk()):
        ops.append("CTE")
    if any(isinstance(n, exp.Group) for n in tree.walk()):
        ops.append("GROUP BY")
    if any(isinstance(n, exp.Having) for n in tree.walk()):
        ops.append("HAVING")
    if any(isinstance(n, exp.Order) for n in tree.walk()):
        ops.append("ORDER BY")
    op_txt = ", ".join(ops) if ops else "lọc trực tiếp"

    top_sel = tree if isinstance(tree, exp.Select) else tree.find(exp.Select)
    n_proj = len(top_sel.expressions) if top_sel is not None else 1
    return f"1) bảng tối thiểu: {', '.join(tbls[:5])}; 2) thao tác: {op_txt}; 3) chiếu {n_proj} cột."


def build_mixed_qlora_datasets(
    *,
    max_msvi_train: int = 1200,
    max_msvi_val: int = 120,
    retail_repeat: int = 2,
    seed: int = 42,
) -> dict[str, Any]:
    """Export leak-free train_mixed_qlora.jsonl and val_mixed_qlora.jsonl."""
    # 1. In-domain VN-RetailSQL (strictly train.json & val.json, zero test overlap)
    pg_catalog = SchemaCatalog.from_json(METADATA_DIR / "schema_catalog.json")
    pg_fk = ForeignKeyGraph.from_json(METADATA_DIR / "fk_graph.json")
    pg_glossary = BusinessGlossary.from_json(METADATA_DIR / "business_glossary.json")
    pg_ret = HybridSchemaRetriever(pg_catalog, pg_fk, pg_glossary)
    pg_pb = PromptBuilder(pg_catalog, pg_glossary)

    test_ex = load_vn_retailsql(BENCH_DIR / "test.json")
    test_qids = {ex.question_id for ex in test_ex}
    test_fams = {ex.query_family for ex in test_ex}

    def _format_retail(split_name: str) -> list[dict[str, Any]]:
        rows_out: list[dict[str, Any]] = []
        for ex in load_vn_retailsql(BENCH_DIR / f"{split_name}.json"):
            if ex.expected_action != "execute_sql" or not ex.gold_sql:
                continue
            assert ex.question_id not in test_qids
            assert ex.query_family not in test_fams
            q_ctx = build_contextual_question(ex.question_vi, ex.history_questions)
            ret = pg_ret.retrieve(q_ctx, top_k=10, use_fk_graph=True, use_glossary=True, use_value_linking=True)
            comp = estimate_query_complexity(ex.question_vi, linked_tables=ret.tables)
            spec = PromptSpec(
                use_schema_retrieval=True,
                use_fk_graph=True,
                use_glossary=True,
                use_value_linking=True,
                use_few_shots=False,
                use_annotations=True,
                minimal_join_rules=True,
                use_decomposed_plan=comp.use_decomposed_plan,
            )
            msgs = pg_pb.build_generation_messages(q_ctx, spec=spec, retrieval=ret, few_shots=None)
            target_obj: dict[str, str] = (
                {"plan": synthesize_concise_plan(ex.gold_sql, "postgres"), "sql": ex.gold_sql}
                if comp.use_decomposed_plan
                else {"sql": ex.gold_sql}
            )
            msgs.append({"role": "assistant", "content": json.dumps(target_obj, ensure_ascii=False)})
            rows_out.append(
                {
                    "question_id": ex.question_id,
                    "source": "vn_retailsql",
                    "db_id": "twin",
                    "difficulty": ex.difficulty,
                    "split": split_name,
                    "messages": msgs,
                }
            )
        return rows_out

    retail_train = _format_retail("train")
    retail_val = _format_retail("val")

    # 2. Cross-domain MultiSpider-VI train_vi.json (strictly disjoint from ALL 20 dev_vi DBs)
    dev_raw = json.loads((MS_DIR / "dev_vi.json").read_text(encoding="utf-8"))
    dev_db_ids = {str(r["db_id"]) for r in dev_raw}
    train_raw = json.loads((MS_DIR / "train_vi.json").read_text(encoding="utf-8"))
    tables_vi_by_db = {
        str(entry["db_id"]): entry
        for entry in json.loads((MS_DIR / "tables_vi.json").read_text(encoding="utf-8"))
    }

    rng = random.Random(seed)
    eligible_dbs = sorted({str(r["db_id"]) for r in train_raw if str(r["db_id"]) not in dev_db_ids and str(r["db_id"]) in tables_vi_by_db})
    rng.shuffle(eligible_dbs)
    val_ms_dbs = set(eligible_dbs[:10])
    train_ms_dbs = set(eligible_dbs[10:])
    assert train_ms_dbs.isdisjoint(dev_db_ids)
    assert val_ms_dbs.isdisjoint(dev_db_ids)
    assert train_ms_dbs.isdisjoint(val_ms_dbs)

    empty_glossary = BusinessGlossary([])
    ms_cache: dict[str, tuple[SchemaCatalog, HybridSchemaRetriever, PromptBuilder]] = {}

    def _get_ms_tools(db_id: str) -> tuple[SchemaCatalog, HybridSchemaRetriever, PromptBuilder]:
        if db_id not in ms_cache:
            cat = catalog_from_tables_vi_entry(tables_vi_by_db[db_id])
            fk = ForeignKeyGraph.from_catalog(cat)
            ms_cache[db_id] = (cat, HybridSchemaRetriever(cat, fk, empty_glossary), PromptBuilder(cat, empty_glossary))
        return ms_cache[db_id]

    def _collect_ms(allowed_dbs: set[str], limit: int, split_name: str) -> list[dict[str, Any]]:
        buckets: dict[str, list[tuple[int, dict[str, Any]]]] = {"extra": [], "hard": [], "medium": [], "easy": []}
        for idx, row in enumerate(train_raw):
            db_id = str(row["db_id"])
            if db_id not in allowed_dbs:
                continue
            sql_str = str(row.get("query") or "").strip()
            q_str = str(row.get("question") or "").strip()
            if not sql_str or not q_str:
                continue
            diff = eval_spider_hardness(row.get("sql") if isinstance(row.get("sql"), dict) else sql_str)
            buckets.setdefault(diff, []).append((idx, row))

        for b in buckets.values():
            rng.shuffle(b)

        # Target harder complexity distribution: 30% extra, 25% hard, 30% medium, 15% easy
        quotas = {
            "extra": int(round(limit * 0.30)),
            "hard": int(round(limit * 0.25)),
            "medium": int(round(limit * 0.30)),
            "easy": limit,
        }
        chosen: list[tuple[int, dict[str, Any], str]] = []
        used_idx: set[int] = set()
        for diff in ("extra", "hard", "medium", "easy"):
            take = min(quotas[diff], limit - len(chosen))
            for idx, row in buckets.get(diff, [])[:take]:
                if idx not in used_idx:
                    used_idx.add(idx)
                    chosen.append((idx, row, diff))
        if len(chosen) < limit:
            for diff in ("medium", "hard", "extra", "easy"):
                for idx, row in buckets.get(diff, []):
                    if len(chosen) >= limit:
                        break
                    if idx not in used_idx:
                        used_idx.add(idx)
                        chosen.append((idx, row, diff))

        rows_out: list[dict[str, Any]] = []
        for idx, row, diff in chosen:
            db_id = str(row["db_id"])
            q_str = str(row["question"]).strip()
            sql_str = str(row["query"]).strip()
            cat, ret_eng, pb = _get_ms_tools(db_id)
            ret = ret_eng.retrieve(q_str, top_k=min(5, len(cat.tables)), use_fk_graph=True, use_glossary=False, use_value_linking=True, use_cost_routing=False)
            comp = estimate_query_complexity(q_str, linked_tables=ret.tables)
            spec = PromptSpec(
                use_schema_retrieval=True,
                use_fk_graph=True,
                use_glossary=False,
                use_value_linking=True,
                use_few_shots=False,
                use_annotations=True,
                minimal_join_rules=True,
                use_decomposed_plan=comp.use_decomposed_plan,
            )
            msgs = pb.build_generation_messages(q_str, spec=spec, retrieval=ret, few_shots=None)
            target_obj: dict[str, str] = (
                {"plan": synthesize_concise_plan(sql_str, "sqlite"), "sql": sql_str}
                if comp.use_decomposed_plan
                else {"sql": sql_str}
            )
            msgs.append({"role": "assistant", "content": json.dumps(target_obj, ensure_ascii=False)})
            rows_out.append(
                {
                    "question_id": f"MSVI_TR_{idx:05d}",
                    "source": "multispider_vi_train",
                    "db_id": db_id,
                    "difficulty": diff,
                    "split": split_name,
                    "messages": msgs,
                }
            )
        return rows_out

    ms_train = _collect_ms(train_ms_dbs, max_msvi_train, "train")
    ms_val = _collect_ms(val_ms_dbs, max_msvi_val, "val")

    mixed_train = (retail_train * max(1, retail_repeat)) + ms_train
    mixed_val = retail_val + ms_val
    rng.shuffle(mixed_train)

    QLORA_DIR.mkdir(parents=True, exist_ok=True)
    train_path = QLORA_DIR / "train_mixed_qlora.jsonl"
    val_path = QLORA_DIR / "val_mixed_qlora.jsonl"
    with train_path.open("w", encoding="utf-8") as fh:
        for row in mixed_train:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
    with val_path.open("w", encoding="utf-8") as fh:
        for row in mixed_val:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")

    manifest = {
        "dataset": "VN-Text2SQL-Mixed-Domain-QLoRA",
        "zero_test_and_dev_leakage_verified": True,
        "excluded_multispider_dev_dbs": sorted(dev_db_ids),
        "train": {
            "total": len(mixed_train),
            "vn_retailsql_unique": len(retail_train),
            "vn_retailsql_repeat": retail_repeat,
            "multispider_vi_train": len(ms_train),
            "multispider_train_dbs": len(train_ms_dbs),
            "by_difficulty": dict(Counter(r["difficulty"] for r in mixed_train)),
            "file": str(train_path),
        },
        "val": {
            "total": len(mixed_val),
            "vn_retailsql": len(retail_val),
            "multispider_vi_val": len(ms_val),
            "multispider_val_dbs": len(val_ms_dbs),
            "by_difficulty": dict(Counter(r["difficulty"] for r in mixed_val)),
            "file": str(val_path),
        },
    }
    (QLORA_DIR / "mixed_qlora_manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(json.dumps(manifest, ensure_ascii=False, indent=2))
    return manifest


if __name__ == "__main__":
    import argparse

    ap = argparse.ArgumentParser(description="Build leak-free Mixed-Domain QLoRA dataset.")
    ap.add_argument("--max-msvi-train", type=int, default=1200)
    ap.add_argument("--max-msvi-val", type=int, default=120)
    ap.add_argument("--retail-repeat", type=int, default=2)
    ap.add_argument("--seed", type=int, default=42)
    args = ap.parse_args()
    build_mixed_qlora_datasets(
        max_msvi_train=args.max_msvi_train,
        max_msvi_val=args.max_msvi_val,
        retail_repeat=args.retail_repeat,
        seed=args.seed,
    )
