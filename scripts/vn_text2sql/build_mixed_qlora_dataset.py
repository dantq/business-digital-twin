"""Build leak-free Mixed-Domain QLoRA v2 dataset (VN-RetailSQL + Repair/FewShot/MultiTurn + MultiSpider-VI)."""

from __future__ import annotations

import json
import random
import re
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

from scripts.vn_text2sql.run_multispider_vi import eval_spider_hardness  # noqa: E402
from vn_text2sql.ast_guard import validate_sql_ast, validate_sql_semantics  # noqa: E402
from vn_text2sql.config import METADATA_DIR  # noqa: E402
from vn_text2sql.fk_graph import ForeignKeyGraph  # noqa: E402
from vn_text2sql.glossary import BusinessGlossary  # noqa: E402
from vn_text2sql.intent_analyzer import build_contextual_question, is_contextual_followup  # noqa: E402
from vn_text2sql.prompt_builder import PromptBuilder, PromptSpec  # noqa: E402
from vn_text2sql.public_benchmarks import load_vn_retailsql  # noqa: E402
from vn_text2sql.retriever import DynamicFewShotRetriever, HybridSchemaRetriever  # noqa: E402
from vn_text2sql.router import estimate_query_complexity  # noqa: E402
from vn_text2sql.schema_catalog import ColumnSpec, SchemaCatalog, TableSpec  # noqa: E402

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


def _synthesize_buggy_variants(
    gold_sql: str,
    question_vi: str,
    catalog: SchemaCatalog,
    fk_graph: ForeignKeyGraph | None = None,
) -> list[tuple[str, str, str]]:
    """Create realistic validator-checked (buggy_sql, err_cat, err_msg) pairs for Self-Repair SFT."""
    candidates: list[str] = []

    # 1. Single-day trap for full-month range filters
    m_month_rng = re.search(
        r"(\b\w+\.day|\bday)\s*>=\s*(?:DATE\s*'(\d{4}-\d{2}-01)'|CAST\('(\d{4}-\d{2}-01)' AS DATE\))\s*AND\s*(?:\w+\.day|day)\s*<\s*(?:DATE\s*'[^']+'|CAST\('[^']+' AS DATE\))",
        gold_sql,
        flags=re.IGNORECASE,
    )
    if m_month_rng:
        col_ref = m_month_rng.group(1)
        first_d = m_month_rng.group(2) or m_month_rng.group(3)
        candidates.append(
            gold_sql[: m_month_rng.start()] + f"{col_ref} = DATE '{first_d}'" + gold_sql[m_month_rng.end() :]
        )

    # 2. Multi-hop FK shortcut errors seen in 7B/3B errors
    if "finance.payables" in gold_sql and "procurement.goods_receipts" in gold_sql:
        candidates.append(
            "SELECT s.name AS supplier, SUM(fp.outstanding) AS ap_outstanding "
            "FROM finance.payables fp JOIN master.suppliers s ON s.id = fp.supplier_id "
            "WHERE fp.outstanding > 0 GROUP BY s.id, s.name ORDER BY ap_outstanding DESC"
        )
    if "dashboard_cache.daily_products" in gold_sql and "master.products" in gold_sql:
        candidates.append(
            "SELECT p.name AS product, SUM(dp.units) AS net_sales "
            "FROM dashboard_cache.daily_products dp JOIN master.products p ON p.id = dp.product_id "
            "GROUP BY p.id, p.name ORDER BY net_sales DESC"
        )
        candidates.append(
            "SELECT p.name AS product, SUM(i.net) AS net_sales "
            "FROM sales.invoice_items i JOIN master.products p ON p.id = i.product_id "
            "WHERE i.invoice_date >= DATE '2026-10-01' GROUP BY p.id, p.name"
        )

    # 3. Missing store dimension on per-store queries
    if "JOIN master.stores" in gold_sql and "dashboard_cache.daily_retail" in gold_sql:
        candidates.append(
            "SELECT CAST(DATE_TRUNC('MONTH', d.day) AS DATE) AS month, SUM(d.net_sales) AS net_sales "
            "FROM dashboard_cache.daily_retail d GROUP BY 1"
        )

    # 4. Near-expiry omitting quantity > 0
    if "inventory.lots" in gold_sql and "quantity > 0" in gold_sql:
        candidates.append(gold_sql.replace("quantity > 0 AND ", "").replace("l.quantity > 0 AND ", "").replace("quantity > 0", "expires_on >= DATE '2026-12-16'"))

    # 5. Uncast DATE_TRUNC returning TIMESTAMPTZ instead of DATE
    uncast_trunc = re.sub(r"(DATE_TRUNC\([^)]+\))::date\b", r"\1", gold_sql, count=1, flags=re.IGNORECASE)
    if uncast_trunc != gold_sql:
        candidates.append(uncast_trunc)
    uncast_trunc2 = re.sub(r"CAST\((DATE_TRUNC\([^)]+\))\s+AS\s+DATE\)", r"\1", gold_sql, count=1, flags=re.IGNORECASE)
    if uncast_trunc2 != gold_sql:
        candidates.append(uncast_trunc2)

    # 6. Event-table .event_id join typo instead of .id = e.id
    bad_ev = re.sub(
        r"(JOIN\s+simulation\.events\s+\w+\s+ON\s+\w+\.id\s*=\s*\w+\.)id\b",
        r"\1event_id",
        gold_sql,
        count=1,
        flags=re.IGNORECASE,
    )
    if bad_ev != gold_sql:
        candidates.append(bad_ev)

    # 7. Incomplete composite FK on sales.returns <-> sales.invoice_items
    if "sales.returns" in gold_sql and "sales.invoice_items" in gold_sql:
        bad_comp = re.sub(r"\s+AND\s+\w+\.line_no\s*=\s*\w+\.line_no", "", gold_sql, count=1, flags=re.IGNORECASE)
        if bad_comp != gold_sql:
            candidates.append(bad_comp)

    # 8. Unfiltered CTE ranking leak
    bad_rank = re.sub(r"\s+WHERE\s+rn\s*(?:<=|=)\s*\d+", "", gold_sql, count=1, flags=re.IGNORECASE)
    if bad_rank != gold_sql:
        candidates.append(bad_rank)

    # 9. Unqualified/wrong column & star projection fallbacks
    if "FROM " in gold_sql and "SELECT *" not in gold_sql:
        candidates.append(re.sub(r"^SELECT\s+.+?\s+FROM\s+", "SELECT * FROM ", gold_sql, count=1, flags=re.IGNORECASE | re.DOTALL))

    verified: list[tuple[str, str, str]] = []
    seen_bugs: set[str] = set()
    for buggy in candidates:
        b_clean = " ".join(buggy.split())
        if not b_clean or b_clean in seen_bugs or b_clean == " ".join(gold_sql.split()):
            continue
        seen_bugs.add(b_clean)
        ast_res = validate_sql_ast(buggy, catalog, enforce_limit=False)
        if not ast_res.valid:
            verified.append((buggy, ast_res.error_category or "ast_error", ast_res.error_message or "AST validation failed"))
            continue
        sem_res = validate_sql_semantics(ast_res.normalized_sql or buggy, question_vi, catalog, fk_graph=fk_graph)
        if not sem_res.valid:
            verified.append((ast_res.normalized_sql or buggy, sem_res.error_category or "semantic_ast", sem_res.error_message or "Semantic mismatch"))
    return verified


def build_mixed_qlora_datasets(
    *,
    max_msvi_train: int = 900,
    max_msvi_val: int = 120,
    retail_repeat: int = 2,
    schema_top_k: int = 8,
    fewshot_mix_ratio: float = 0.30,
    include_repair_aug: bool = True,
    max_repair_samples: int = 180,
    seed: int = 42,
) -> dict[str, Any]:
    """Export leak-free v2 train_mixed_qlora.jsonl and val_mixed_qlora.jsonl."""
    pg_catalog = SchemaCatalog.from_json(METADATA_DIR / "schema_catalog.json")
    pg_fk = ForeignKeyGraph.from_json(METADATA_DIR / "fk_graph.json")
    pg_glossary = BusinessGlossary.from_json(METADATA_DIR / "business_glossary.json")
    pg_ret = HybridSchemaRetriever(pg_catalog, pg_fk, pg_glossary)
    pg_pb = PromptBuilder(pg_catalog, pg_glossary)

    train_examples_raw = load_vn_retailsql(BENCH_DIR / "train.json")
    pg_fs = DynamicFewShotRetriever(train_examples_raw)

    test_ex = load_vn_retailsql(BENCH_DIR / "test.json")
    test_qids = {ex.question_id for ex in test_ex}
    test_fams = {ex.query_family for ex in test_ex}
    rng = random.Random(seed)

    def _build_retail_msgs(
        ex: Any,
        *,
        by_q: dict[str, Any],
        top_k: int,
        use_few_shots: bool,
        force_decomposed_plan: bool | None = None,
    ) -> tuple[list[dict[str, str]], dict[str, str], Any]:
        prev_pair: tuple[str, str] | None = None
        ret_query = ex.question_vi
        if is_contextual_followup(ex.question_vi, ex.history_questions) and ex.history_questions:
            prev_q = str(ex.history_questions[-1]).strip()
            prev_ex = by_q.get(prev_q)
            if prev_ex is not None and prev_ex.gold_sql:
                prev_pair = (prev_q, prev_ex.gold_sql)
                ret_query = f"{prev_q} {ex.question_vi}"
            else:
                ret_query = build_contextual_question(ex.question_vi, ex.history_questions)

        ret = pg_ret.retrieve(ret_query, top_k=top_k, use_fk_graph=True, use_glossary=True, use_value_linking=True)
        comp = estimate_query_complexity(ex.question_vi, linked_tables=ret.tables)
        use_plan = comp.use_decomposed_plan if force_decomposed_plan is None else bool(force_decomposed_plan)

        fshots = []
        if use_few_shots and prev_pair is None:
            pool = pg_fs.retrieve(ex.question_vi, top_k=6)
            fshots = [
                fex for fex in pool if fex.question_id != ex.question_id and fex.query_family != ex.query_family
            ][:2]

        spec = PromptSpec(
            use_schema_retrieval=True,
            use_fk_graph=True,
            use_glossary=True,
            use_value_linking=True,
            use_few_shots=bool(fshots),
            use_annotations=True,
            minimal_join_rules=True,
            use_decomposed_plan=use_plan,
        )
        msgs = pg_pb.build_generation_messages(
            ex.question_vi if prev_pair is not None else ret_query,
            spec=spec,
            retrieval=ret,
            few_shots=fshots or None,
            previous_turn=prev_pair,
        )
        target_obj: dict[str, str] = (
            {"plan": synthesize_concise_plan(ex.gold_sql, "postgres"), "sql": ex.gold_sql}
            if use_plan
            else {"sql": ex.gold_sql}
        )
        return msgs, target_obj, prev_pair

    def _format_retail(split_name: str, *, with_augmentations: bool) -> list[dict[str, Any]]:
        examples = [
            ex
            for ex in load_vn_retailsql(BENCH_DIR / f"{split_name}.json")
            if ex.expected_action == "execute_sql" and ex.gold_sql
        ]
        by_q = {ex.question_vi.strip(): ex for ex in examples}
        rows_pass1: list[dict[str, Any]] = []
        fs_candidates: list[Any] = []
        repair_pool: list[dict[str, Any]] = []
        hard_categories = {
            "temporal_queries",
            "subquery_cte_window",
            "aggregation_having",
            "vietnamese_business_rules",
            "multi_table_join",
            "multiturn_dialogue",
        }

        for ex in examples:
            assert ex.question_id not in test_qids
            assert ex.query_family not in test_fams
            msgs, target_obj, prev_pair = _build_retail_msgs(
                ex,
                by_q=by_q,
                top_k=schema_top_k,
                use_few_shots=False,
                force_decomposed_plan=None,
            )
            full_msgs = list(msgs) + [{"role": "assistant", "content": json.dumps(target_obj, ensure_ascii=False)}]
            # Keep every SFT example safely under 2048 tokens (~6200 Vietnamese chars)
            if sum(len(m["content"]) for m in full_msgs) > 6100 and schema_top_k > 6:
                msgs, target_obj, prev_pair = _build_retail_msgs(
                    ex, by_q=by_q, top_k=6, use_few_shots=False, force_decomposed_plan=None
                )
                full_msgs = list(msgs) + [{"role": "assistant", "content": json.dumps(target_obj, ensure_ascii=False)}]

            rows_pass1.append(
                {
                    "question_id": ex.question_id,
                    "source": "vn_retailsql_multiturn" if prev_pair is not None else "vn_retailsql",
                    "db_id": "twin",
                    "difficulty": ex.difficulty,
                    "split": split_name,
                    "messages": full_msgs,
                }
            )
            if with_augmentations:
                if prev_pair is None:
                    fs_candidates.append(ex)
                if include_repair_aug:
                    for b_idx, (buggy_sql, err_cat, err_msg) in enumerate(
                        _synthesize_buggy_variants(ex.gold_sql, ex.question_vi, pg_catalog, fk_graph=pg_fk)
                    ):
                        base_rep_msgs, rep_target, _ = _build_retail_msgs(
                            ex,
                            by_q=by_q,
                            top_k=min(7, schema_top_k),
                            use_few_shots=False,
                            force_decomposed_plan=False,
                        )
                        rep_msgs = pg_pb.build_repair_messages(base_rep_msgs, buggy_sql, err_cat, err_msg)
                        rep_msgs.append({"role": "assistant", "content": json.dumps({"sql": ex.gold_sql}, ensure_ascii=False)})
                        if sum(len(m["content"]) for m in rep_msgs) <= 6100:
                            repair_pool.append(
                                {
                                    "question_id": f"{ex.question_id}_REP{b_idx}",
                                    "source": "vn_retailsql_repair",
                                    "db_id": "twin",
                                    "difficulty": ex.difficulty,
                                    "split": split_name,
                                    "messages": rep_msgs,
                                }
                            )

        if not with_augmentations:
            return rows_pass1

        all_rows = list(rows_pass1)
        if retail_repeat >= 2:
            for ex in examples:
                msgs2, target2, prev_pair2 = _build_retail_msgs(
                    ex,
                    by_q=by_q,
                    top_k=min(7, schema_top_k),
                    use_few_shots=False,
                    force_decomposed_plan=False,
                )
                full_msgs2 = list(msgs2) + [{"role": "assistant", "content": json.dumps(target2, ensure_ascii=False)}]
                if sum(len(m["content"]) for m in full_msgs2) > 6100:
                    msgs2, target2, prev_pair2 = _build_retail_msgs(
                        ex, by_q=by_q, top_k=6, use_few_shots=False, force_decomposed_plan=False
                    )
                    full_msgs2 = list(msgs2) + [{"role": "assistant", "content": json.dumps(target2, ensure_ascii=False)}]
                all_rows.append(
                    {
                        "question_id": f"{ex.question_id}_R1",
                        "source": "vn_retailsql_multiturn" if prev_pair2 is not None else "vn_retailsql",
                        "db_id": "twin",
                        "difficulty": ex.difficulty,
                        "split": split_name,
                        "messages": full_msgs2,
                    }
                )

        if retail_repeat >= 3:
            for rep_i in range(2, retail_repeat):
                for h_idx, ex in enumerate(examples):
                    if ex.category not in hard_categories and not (ex.history_questions):
                        continue
                    force_mode = (h_idx % 2 == 0)
                    msgs_h, target_h, prev_h = _build_retail_msgs(
                        ex,
                        by_q=by_q,
                        top_k=min(7, schema_top_k),
                        use_few_shots=False,
                        force_decomposed_plan=force_mode,
                    )
                    full_h = list(msgs_h) + [{"role": "assistant", "content": json.dumps(target_h, ensure_ascii=False)}]
                    if sum(len(m["content"]) for m in full_h) <= 6100:
                        all_rows.append(
                            {
                                "question_id": f"{ex.question_id}_R{rep_i}",
                                "source": "vn_retailsql_multiturn" if prev_h is not None else "vn_retailsql",
                                "db_id": "twin",
                                "difficulty": ex.difficulty,
                                "split": split_name,
                                "messages": full_h,
                            }
                        )

        if fewshot_mix_ratio > 0 and fs_candidates:
            n_fs = min(len(fs_candidates), max(1, int(round(len(fs_candidates) * fewshot_mix_ratio))))
            rng.shuffle(fs_candidates)
            for fs_i, ex in enumerate(fs_candidates[:n_fs]):
                msgs_fs, target_fs, _ = _build_retail_msgs(
                    ex,
                    by_q=by_q,
                    top_k=min(6, schema_top_k),
                    use_few_shots=True,
                    force_decomposed_plan=(fs_i % 2 == 0),
                )
                full_fs = list(msgs_fs) + [{"role": "assistant", "content": json.dumps(target_fs, ensure_ascii=False)}]
                if sum(len(m["content"]) for m in full_fs) <= 6100:
                    all_rows.append(
                        {
                            "question_id": f"{ex.question_id}_FS",
                            "source": "vn_retailsql_fs",
                            "db_id": "twin",
                            "difficulty": ex.difficulty,
                            "split": split_name,
                            "messages": full_fs,
                        }
                    )

        if repair_pool:
            rng.shuffle(repair_pool)
            all_rows = all_rows + repair_pool[: max(0, int(max_repair_samples))]
        return all_rows

    retail_train = _format_retail("train", with_augmentations=True)
    retail_val = _format_retail("val", with_augmentations=False)

    # 2. Cross-domain MultiSpider-VI train_vi.json (strictly disjoint from ALL 20 dev_vi DBs)
    dev_raw = json.loads((MS_DIR / "dev_vi.json").read_text(encoding="utf-8"))
    dev_db_ids = {str(r["db_id"]) for r in dev_raw}
    train_raw = json.loads((MS_DIR / "train_vi.json").read_text(encoding="utf-8"))
    tables_vi_by_db = {
        str(entry["db_id"]): entry
        for entry in json.loads((MS_DIR / "tables_vi.json").read_text(encoding="utf-8"))
    }

    eligible_dbs = sorted(
        {str(r["db_id"]) for r in train_raw if str(r["db_id"]) not in dev_db_ids and str(r["db_id"]) in tables_vi_by_db}
    )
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
            ret = ret_eng.retrieve(
                q_str, top_k=min(5, len(cat.tables)), use_fk_graph=True, use_glossary=False, use_value_linking=True, use_cost_routing=False
            )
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

    mixed_train = list(retail_train) + list(ms_train)
    mixed_val = list(retail_val) + list(ms_val)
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

    train_chars = sorted(sum(len(m["content"]) for m in r["messages"]) for r in mixed_train)
    val_chars = sorted(sum(len(m["content"]) for m in r["messages"]) for r in mixed_val)

    manifest = {
        "dataset": "VN-Text2SQL-Mixed-Domain-QLoRA-v2",
        "zero_test_and_dev_leakage_verified": True,
        "excluded_multispider_dev_dbs": sorted(dev_db_ids),
        "schema_top_k": schema_top_k,
        "fewshot_mix_ratio": fewshot_mix_ratio,
        "include_repair_aug": include_repair_aug,
        "train": {
            "total": len(mixed_train),
            "by_source": dict(Counter(r["source"] for r in mixed_train)),
            "by_difficulty": dict(Counter(r["difficulty"] for r in mixed_train)),
            "multispider_train_dbs": len(train_ms_dbs),
            "chars_p50": train_chars[len(train_chars) // 2] if train_chars else 0,
            "chars_max": train_chars[-1] if train_chars else 0,
            "est_tokens_max": round(train_chars[-1] / 3.2) if train_chars else 0,
            "file": str(train_path),
        },
        "val": {
            "total": len(mixed_val),
            "by_source": dict(Counter(r["source"] for r in mixed_val)),
            "by_difficulty": dict(Counter(r["difficulty"] for r in mixed_val)),
            "multispider_val_dbs": len(val_ms_dbs),
            "chars_p50": val_chars[len(val_chars) // 2] if val_chars else 0,
            "chars_max": val_chars[-1] if val_chars else 0,
            "est_tokens_max": round(val_chars[-1] / 3.2) if val_chars else 0,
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

    ap = argparse.ArgumentParser(description="Build leak-free Mixed-Domain QLoRA v2 dataset.")
    ap.add_argument("--max-msvi-train", type=int, default=900)
    ap.add_argument("--max-msvi-val", type=int, default=120)
    ap.add_argument("--retail-repeat", type=int, default=2)
    ap.add_argument("--schema-top-k", type=int, default=8)
    ap.add_argument("--fewshot-mix-ratio", type=float, default=0.30)
    ap.add_argument("--max-repair-samples", type=int, default=180)
    ap.add_argument("--no-repair-aug", action="store_true")
    ap.add_argument("--seed", type=int, default=42)
    args = ap.parse_args()
    build_mixed_qlora_datasets(
        max_msvi_train=args.max_msvi_train,
        max_msvi_val=args.max_msvi_val,
        retail_repeat=args.retail_repeat,
        schema_top_k=args.schema_top_k,
        fewshot_mix_ratio=args.fewshot_mix_ratio,
        include_repair_aug=not args.no_repair_aug,
        max_repair_samples=args.max_repair_samples,
        seed=args.seed,
    )
