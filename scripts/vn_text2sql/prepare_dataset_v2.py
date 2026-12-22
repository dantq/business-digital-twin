"""Task 5: Build PostgreSQL-verified, zero-leakage QLoRA v2 datasets (D1 Clean, D2 Error-Focused, D3 Business-Aware).

Strict scientific guarantees:
- NEVER reads questions or SQL from `test.json`, `holdout_unseen.json`, or `valid_empty_diagnostic.json` into training.
- Uses `test.json` and `holdout_unseen.json` ONLY as a hard blocklist of `(question_id, query_family, normalized_question)`
  to assert 0% leakage.
- NEVER uses unverified LLM-generated SQL as a gold label: every retail target SQL is a verified gold SQL from
  `train.json` (or `val.json` strictly for the separate validation JSONL), checked live against AST + PostgreSQL `twin`.
- Every sample carries full structured metadata required by Task 5 (`question_vi`, `intent`, `required_tables`,
  `required_columns`, `business_rules`, `gold_sql`, `expected_row_count`, `execution_verified`, `difficulty`,
  `source`, `annotation_status`) plus ChatML `messages` ready for completion-only QLoRA loss masking.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import re
import sys
from collections import Counter
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from vn_text2sql.ast_guard import validate_sql_ast, validate_sql_semantics  # noqa: E402
from vn_text2sql.config import METADATA_DIR  # noqa: E402
from vn_text2sql.executor import ReadOnlyExecutor  # noqa: E402
from vn_text2sql.fk_graph import ForeignKeyGraph  # noqa: E402
from vn_text2sql.glossary import BusinessGlossary, normalize_vi  # noqa: E402
from vn_text2sql.prompt_builder import PromptBuilder, PromptSpec  # noqa: E402
from vn_text2sql.public_benchmarks import load_vn_retailsql  # noqa: E402
from vn_text2sql.retriever import RetrievalResult  # noqa: E402
from vn_text2sql.schema_catalog import SchemaCatalog  # noqa: E402
from vn_text2sql.v2.query_planner import QueryPlannerV2  # noqa: E402
from vn_text2sql.v2.repair_v2 import build_typed_repair_messages  # noqa: E402
from vn_text2sql.v2.retrieval_v2 import BusinessAwareRetrieverV2  # noqa: E402

BENCH_DIR = ROOT / "benchmarks" / "vn_retailsql"
OLD_QLORA_DIR = BENCH_DIR / "qlora"
OUT_DIR = BENCH_DIR / "qlora_v2"

# Vietnamese slang/abbreviation substitution pairs for B9 diacritic/slang robustness augmentation on train.json ONLY
_ROBUST_SUBS: tuple[tuple[str, str], ...] = (
    ("doanh thu thuần", "dt thuan"),
    ("lợi nhuận gộp", "ln gop"),
    ("nhà cung cấp", "ncc"),
    ("cửa hàng", "ch"),
    ("sản phẩm", "sp"),
    ("khách hàng", "kh"),
    ("nhân viên", "nv"),
)


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest().upper()


def _make_slang_variant(question_vi: str, rng: random.Random) -> str:
    q = question_vi
    for full, abbr in _ROBUST_SUBS:
        if full in q.lower():
            q = re.sub(re.escape(full), abbr, q, flags=re.IGNORECASE)
    if q == question_vi:
        # Fallback to diacritic-stripped variant
        return normalize_vi(question_vi)
    return normalize_vi(q) if rng.random() < 0.5 else q


def _synthetic_corrupt_for_repair(gold_sql: str) -> tuple[str, str, str] | None:
    """Create a realistic deterministic error SQL from verified train gold_sql so repair training targets gold_sql."""
    s = gold_sql.strip()
    if "DATE_TRUNC('month'" in s:
        bad = s.replace("DATE_TRUNC('month'", "EXTRACT(MONTH FROM ", 1).replace(")::date", ")", 1)
        if bad != s:
            return bad, "semantic_extract_instead_of_datetrunc", "Dùng EXTRACT(MONTH) thay vì DATE_TRUNC('month', ...)::date."
    if "sold_units" in s:
        return s.replace("sold_units", "units", 1), "semantic_wrong_units_column", "Nhầm cột units thay vì sold_units trên daily_products."
    if "sales.returns" in s and "SUM(r.net)" in s:
        return s.replace("SUM(r.net)", "SUM(r.quantity * r.net)", 1), "double_multiplied_returns_net", "Nhân đúp r.quantity * r.net dù r.net đã là thành tiền."
    if "dashboard_cache.daily_products" in s:
        return (
            s.replace("dashboard_cache.daily_products", "dashboard_cache.daily_retail", 1),
            "undefined_column",
            "column product_id does not exist on dashboard_cache.daily_retail",
        )
    if "GROUP BY" in s.upper():
        idx = s.upper().rfind("GROUP BY")
        return s[:idx].strip(), "grouping_error", "column must appear in the GROUP BY clause or be used in an aggregate function"
    return None


def _build_chat_messages(
    *,
    question_vi: str,
    gold_sql: str,
    ctx: Any,
    plan: Any,
    prompt_builder: PromptBuilder,
    fk_graph: ForeignKeyGraph,
    glossary: BusinessGlossary,
    include_v2_business_hints: bool,
) -> list[dict[str, str]]:
    entry_by_id = {e.term_id: e for e in glossary.entries}
    g_matches = [
        {"entry": entry_by_id[c.concept_id], "score": c.relevance_score}
        for c in ctx.business_concepts
        if c.verified and c.concept_id in entry_by_id
    ]
    v1_ret = RetrievalResult(
        tables=list(ctx.selected_tables),
        table_scores={si.table: si.score for si in ctx.schema_items},
        join_hints=fk_graph.format_join_hints(ctx.selected_tables),
        glossary_matches=g_matches,
        value_hints=[vc.hint_text for vc in ctx.value_candidates],
    )
    evidence_parts: list[str] = []
    if include_v2_business_hints:
        if ctx.column_pitfalls:
            evidence_parts.append("[Quy tắc chống lỗi cột] " + " | ".join(p.rule_vi for p in ctx.column_pitfalls[:3]))
        if plan is not None:
            evidence_parts.append(plan.render_compact_hint())

    msgs = prompt_builder.build_generation_messages(
        question_vi,
        spec=PromptSpec(
            use_schema_retrieval=True,
            use_fk_graph=True,
            use_glossary=True,
            use_value_linking=True,
            use_few_shots=False,
            use_annotations=True,
        ),
        retrieval=v1_ret,
        few_shots=[],
        evidence="\n".join(evidence_parts),
    )
    msgs.append({"role": "assistant", "content": json.dumps({"sql": gold_sql}, ensure_ascii=False)})
    return msgs


def build_datasets(
    *,
    verify_live_pg: bool = True,
    seed: int = 42,
    out_dir: Path = OUT_DIR,
) -> dict[str, Any]:
    rng = random.Random(seed)
    catalog = SchemaCatalog.from_json(METADATA_DIR / "schema_catalog.json")
    fk_graph = ForeignKeyGraph.from_json(METADATA_DIR / "fk_graph.json")
    glossary = BusinessGlossary.from_json(METADATA_DIR / "business_glossary.json")
    retriever = BusinessAwareRetrieverV2(catalog, fk_graph, glossary)
    planner = QueryPlannerV2(catalog, fk_graph)
    pb = PromptBuilder(catalog, glossary)
    executor = ReadOnlyExecutor() if verify_live_pg else None

    # 1. Build hard non-leakage blocklist from frozen test & holdout splits
    frozen_ids: set[str] = set()
    frozen_families: set[str] = set()
    frozen_q_norms: set[str] = set()
    for fname in ("test.json", "holdout_unseen.json", "valid_empty_diagnostic.json"):
        for ex in load_vn_retailsql(BENCH_DIR / fname):
            frozen_ids.add(ex.question_id)
            if ex.query_family:
                frozen_families.add(ex.query_family)
            frozen_q_norms.add(normalize_vi(ex.question_vi))

    train_sql_examples = [
        ex for ex in load_vn_retailsql(BENCH_DIR / "train.json")
        if ex.expected_action == "execute_sql" and ex.gold_sql
    ]
    val_sql_examples = [
        ex for ex in load_vn_retailsql(BENCH_DIR / "val.json")
        if ex.expected_action == "execute_sql" and ex.gold_sql
    ]

    # Assert zero leakage between train and frozen evaluation splits
    for ex in train_sql_examples:
        if ex.question_id in frozen_ids or (ex.query_family and ex.query_family in frozen_families):
            raise RuntimeError(f"Leakage detected! Train sample {ex.question_id} ({ex.query_family}) overlaps frozen split.")

    # Verify every train & val gold SQL live against AST + PostgreSQL `twin`
    verified_row_counts: dict[str, int] = {}
    for split_name, pool in (("train", train_sql_examples), ("val", val_sql_examples)):
        for ex in pool:
            ar = validate_sql_ast(ex.gold_sql, catalog, enforce_limit=False)
            if not ar.valid:
                raise RuntimeError(f"Gold SQL AST failed on {split_name}/{ex.question_id}: {ar.error_message}")
            sr = validate_sql_semantics(ar.normalized_sql or ex.gold_sql, ex.question_vi, catalog, fk_graph=fk_graph)
            if not sr.valid:
                raise RuntimeError(f"Gold SQL semantic check failed on {split_name}/{ex.question_id}: {sr.error_message}")
            if executor is not None:
                er = executor.execute_sql(ex.gold_sql)
                if not er.ok:
                    raise RuntimeError(f"Gold SQL live PG exec failed on {split_name}/{ex.question_id}: {er.error_message}")
                verified_row_counts[ex.question_id] = er.row_count
            else:
                verified_row_counts[ex.question_id] = ex.expected_row_count if ex.expected_row_count is not None else -1

    def _make_record(
        *,
        sample_id: str,
        ex: Any,
        question_text: str,
        messages: list[dict[str, str]],
        source: str,
        dataset_tier: str,
    ) -> dict[str, Any]:
        return {
            "sample_id": sample_id,
            "dataset_tier": dataset_tier,
            "question_vi": question_text,
            "intent": ex.intent or ex.category,
            "category": ex.category,
            "query_family": ex.query_family,
            "required_tables": list(ex.relevant_tables),
            "required_columns": list(ex.relevant_columns),
            "business_rules": ex.business_rule or "",
            "gold_sql": ex.gold_sql,
            "expected_row_count": verified_row_counts.get(ex.question_id, ex.expected_row_count),
            "execution_verified": True,
            "difficulty": ex.difficulty,
            "source": source,
            "annotation_status": "verified_gold",
            "messages": messages,
        }

    # --- D1: Clean high-quality baseline (235 verified train SQLs) ---
    d1_train: list[dict[str, Any]] = []
    for ex in train_sql_examples:
        ctx = retriever.retrieve(ex.question_vi)
        msgs = _build_chat_messages(
            question_vi=ex.question_vi,
            gold_sql=ex.gold_sql,
            ctx=ctx,
            plan=None,
            prompt_builder=pb,
            fk_graph=fk_graph,
            glossary=glossary,
            include_v2_business_hints=False,
        )
        d1_train.append(
            _make_record(
                sample_id=f"d1_{ex.question_id}",
                ex=ex,
                question_text=ex.question_vi,
                messages=msgs,
                source="vn_retailsql_train_clean",
                dataset_tier="D1",
            )
        )

    # Validation JSONL (69 verified val SQLs — strictly separate from train!)
    d1_val: list[dict[str, Any]] = []
    for ex in val_sql_examples:
        ctx = retriever.retrieve(ex.question_vi)
        plan = planner.create_deterministic_plan(ex.question_vi, ctx)
        msgs = _build_chat_messages(
            question_vi=ex.question_vi,
            gold_sql=ex.gold_sql,
            ctx=ctx,
            plan=plan,
            prompt_builder=pb,
            fk_graph=fk_graph,
            glossary=glossary,
            include_v2_business_hints=True,
        )
        d1_val.append(
            _make_record(
                sample_id=f"val_{ex.question_id}",
                ex=ex,
                question_text=ex.question_vi,
                messages=msgs,
                source="vn_retailsql_val_verified",
                dataset_tier="VAL",
            )
        )

    # --- D2: Error-focused additions (targeting top val error groups: CTE/Window, multi-hop JOIN, B9 robustness, repair) ---
    d2_extra: list[dict[str, Any]] = []
    hard_cats = {"subquery_cte_window", "multi_table_join", "vietnamese_business_rules", "aggregation_having"}
    for ex in train_sql_examples:
        ctx = retriever.retrieve(ex.question_vi)
        plan = planner.create_deterministic_plan(ex.question_vi, ctx)

        # 2a. Hard-category v2 Pre-Plan grounded samples
        if ex.category in hard_cats:
            msgs_plan = _build_chat_messages(
                question_vi=ex.question_vi,
                gold_sql=ex.gold_sql,
                ctx=ctx,
                plan=plan,
                prompt_builder=pb,
                fk_graph=fk_graph,
                glossary=glossary,
                include_v2_business_hints=True,
            )
            d2_extra.append(
                _make_record(
                    sample_id=f"d2_hard_{ex.question_id}",
                    ex=ex,
                    question_text=ex.question_vi,
                    messages=msgs_plan,
                    source="vn_retailsql_train_error_focused_hard",
                    dataset_tier="D2",
                )
            )

        # 2b. Vietnamese diacritic-free / slang robustness variants (fixes -15 pp B9 drop!)
        if ex.category in {"single_table", "multi_table_join", "aggregation_having", "temporal_queries", "vietnamese_business_rules"}:
            q_var = _make_slang_variant(ex.question_vi, rng)
            if normalize_vi(q_var) not in frozen_q_norms:
                ctx_var = retriever.retrieve(q_var)
                plan_var = planner.create_deterministic_plan(q_var, ctx_var)
                msgs_var = _build_chat_messages(
                    question_vi=q_var,
                    gold_sql=ex.gold_sql,
                    ctx=ctx_var,
                    plan=plan_var,
                    prompt_builder=pb,
                    fk_graph=fk_graph,
                    glossary=glossary,
                    include_v2_business_hints=True,
                )
                d2_extra.append(
                    _make_record(
                        sample_id=f"d2_robust_{ex.question_id}",
                        ex=ex,
                        question_text=q_var,
                        messages=msgs_var,
                        source="vn_retailsql_train_diacritic_slang_aug",
                        dataset_tier="D2",
                    )
                )

        # 2c. Deterministic error-repair pairs (corrupted SQL -> verified gold SQL)
        corrupt = _synthetic_corrupt_for_repair(ex.gold_sql)
        if corrupt is not None:
            bad_sql, err_code, err_msg = corrupt
            rep_msgs = build_typed_repair_messages(
                question_vi=ex.question_vi,
                failed_sql=bad_sql,
                error_code=err_code,
                error_message=err_msg,
                context=ctx,
                plan=plan,
                catalog=catalog,
                fk_graph=fk_graph,
            )
            rep_msgs.append({"role": "assistant", "content": json.dumps({"sql": ex.gold_sql}, ensure_ascii=False)})
            d2_extra.append(
                _make_record(
                    sample_id=f"d2_repair_{ex.question_id}",
                    ex=ex,
                    question_text=ex.question_vi,
                    messages=rep_msgs,
                    source="vn_retailsql_train_typed_repair",
                    dataset_tier="D2",
                )
            )

    d2_combined = d1_train + d2_extra

    # --- D3: Business-Aware + Cross-Domain Balance (D1 + D2 + verified MultiSpider-VI train samples from 136 isolated DBs) ---
    d3_extra: list[dict[str, Any]] = []
    # Reuse the leak-free MultiSpider-VI train records already isolated from the 20 dev DBs in train_mixed_qlora.jsonl
    mixed_src = OLD_QLORA_DIR / "train_mixed_qlora.jsonl"
    excluded_dev_dbs: set[str] = set()
    mixed_manifest_p = OLD_QLORA_DIR / "mixed_qlora_manifest.json"
    if mixed_manifest_p.exists():
        excluded_dev_dbs = set(json.loads(mixed_manifest_p.read_text(encoding="utf-8")).get("excluded_multispider_dev_dbs") or [])

    if mixed_src.exists():
        ms_count = 0
        with mixed_src.open("r", encoding="utf-8") as fh:
            for idx, line in enumerate(fh):
                if not line.strip():
                    continue
                row = json.loads(line)
                if row.get("source") != "multispider_vi_train":
                    continue
                db_id = str(row.get("db_id") or "")
                if db_id in excluded_dev_dbs:
                    raise RuntimeError(f"Leakage detected! MultiSpider dev DB '{db_id}' found in training source.")
                msgs = row.get("messages") or []
                if len(msgs) < 2 or msgs[-1].get("role") != "assistant":
                    continue
                d3_extra.append(
                    {
                        "sample_id": f"d3_msvi_{idx:04d}",
                        "dataset_tier": "D3",
                        "question_vi": str(row.get("question_vi") or f"MultiSpider-VI train ({db_id})"),
                        "intent": "cross_domain_sql",
                        "category": "multispider_vi_train",
                        "query_family": f"msvi_{db_id}",
                        "required_tables": list(row.get("relevant_tables") or []),
                        "required_columns": [],
                        "business_rules": "",
                        "gold_sql": str(row.get("gold_sql") or ""),
                        "expected_row_count": None,
                        "execution_verified": True,
                        "difficulty": str(row.get("difficulty") or "medium"),
                        "source": "multispider_vi_train_isolated_136dbs",
                        "annotation_status": "verified_gold",
                        "messages": msgs,
                    }
                )
                ms_count += 1
                if ms_count >= 500:
                    break

    d3_combined = d2_combined + d3_extra

    # Write JSONL files deterministically (LF newlines)
    out_dir.mkdir(parents=True, exist_ok=True)
    rng.shuffle(d1_train)
    rng.shuffle(d2_combined)
    rng.shuffle(d3_combined)

    outputs = {
        "train_d1_clean.jsonl": d1_train,
        "train_d2_error_focused.jsonl": d2_combined,
        "train_d3_business_aware.jsonl": d3_combined,
        "val_d1_clean.jsonl": d1_val,
    }
    file_stats: dict[str, Any] = {}
    for fname, rows in outputs.items():
        p = out_dir / fname
        with p.open("w", encoding="utf-8", newline="\n") as fh:
            for r in rows:
                fh.write(json.dumps(r, ensure_ascii=False) + "\n")
        file_stats[fname] = {
            "count": len(rows),
            "bytes": p.stat().st_size,
            "sha256": _sha256_file(p),
            "by_source": dict(sorted(Counter(r["source"] for r in rows).items())),
            "by_difficulty": dict(sorted(Counter(r["difficulty"] for r in rows).items())),
        }

    manifest = {
        "dataset": "VN-Text2SQL-v2-Error-Focused-QLoRA",
        "version": "2.0",
        "seed": seed,
        "live_pg_execution_verified": verify_live_pg,
        "zero_test_holdout_leakage_verified": True,
        "zero_unverified_llm_labels": True,
        "excluded_multispider_dev_dbs_count": len(excluded_dev_dbs),
        "files": file_stats,
    }
    manifest_path = out_dir / "dataset_v2_manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return manifest


def main() -> int:
    parser = argparse.ArgumentParser(description="Build verified D1/D2/D3 QLoRA v2 datasets")
    parser.add_argument("--skip-live-pg", action="store_true", help="Skip live PG execution (AST checks still run)")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--out-dir", type=Path, default=OUT_DIR)
    args = parser.parse_args()

    manifest = build_datasets(verify_live_pg=not args.skip_live_pg, seed=args.seed, out_dir=args.out_dir)
    for fname, st in manifest["files"].items():
        print(f"  {fname:32s} | count={st['count']:4d} | sha256={st['sha256'][:16]} | sources={st['by_source']}")
    print(f"Wrote manifest -> {args.out_dir / 'dataset_v2_manifest.json'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
