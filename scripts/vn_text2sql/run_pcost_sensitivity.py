"""P_cost sensitivity analysis and live PostgreSQL view-vs-cache latency audit."""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path
from typing import Any

import numpy as np
from sklearn.metrics.pairwise import cosine_similarity

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from vn_text2sql.config import METADATA_DIR  # noqa: E402
from vn_text2sql.evaluator import compute_schema_linking_f1  # noqa: E402
from vn_text2sql.executor import ReadOnlyExecutor  # noqa: E402
from vn_text2sql.fk_graph import ForeignKeyGraph  # noqa: E402
from vn_text2sql.glossary import BusinessGlossary, normalize_vi  # noqa: E402
from vn_text2sql.public_benchmarks import load_vn_retailsql  # noqa: E402
from vn_text2sql.retriever import SLOW_VIEW_PENALTIES, HybridSchemaRetriever, _tokenize_vi  # noqa: E402
from vn_text2sql.schema_catalog import SchemaCatalog  # noqa: E402

BENCH_DIR = ROOT / "benchmarks" / "vn_retailsql"
OUT_PATH = ROOT / "experiments" / "vn_retailsql" / "pcost_sensitivity_audit.json"


def retrieve_with_lambda(
    ret: HybridSchemaRetriever,
    question_vi: str,
    *,
    lam: float,
    skip_slow: bool,
    top_k: int = 10,
) -> list[str]:
    q_norm = normalize_vi(question_vi)
    q_tokens = _tokenize_vi(q_norm)
    bm25_raw = ret._bm25.score_all(q_tokens)
    bm25_norm = bm25_raw / max(1e-9, float(np.max(bm25_raw))) if np.max(bm25_raw) > 0 else bm25_raw
    w_sim = cosine_similarity(ret._word_vec.transform([q_norm]), ret._word_mat).ravel()
    c_sim = cosine_similarity(ret._char_vec.transform([q_norm]), ret._char_mat).ravel()
    scores = 0.45 * bm25_norm + 0.35 * w_sim + 0.20 * c_sim
    score_map = {tbl: float(scores[i]) for i, tbl in enumerate(ret.table_names)}

    glossary_hits = ret.glossary.match_terms(question_vi, top_k=5)
    for rank_idx, hit in enumerate(glossary_hits):
        entry = hit["entry"]
        weight = max(0.25, 0.85 - 0.12 * rank_idx)
        for pos, tbl in enumerate(entry.tables):  # type: ignore[attr-defined]
            if tbl in score_map:
                score_map[tbl] += weight * (0.9 ** pos)

    _, boosted_tbls = ret.value_linker.link(question_vi, catalog=ret.catalog)
    for pos, tbl in enumerate(boosted_tbls):
        if tbl in score_map:
            score_map[tbl] += max(0.18, 0.55 - 0.08 * pos)

    if lam > 0.0:
        for slow_tbl, penalty in SLOW_VIEW_PENALTIES.items():
            if slow_tbl in score_map:
                score_map[slow_tbl] += lam * penalty

    ranked = sorted(score_map.items(), key=lambda kv: (-kv[1], kv[0]))
    seed_cap = max(3, top_k - 3)
    seeds = [tbl for tbl, _ in ranked[:seed_cap]]
    skip_set = set(SLOW_VIEW_PENALTIES.keys()) if skip_slow else None
    return ret.fk_graph.expand_tables(
        seeds,
        max_hops=1,
        max_tables=top_k,
        force_event_time=True,
        skip_tables=skip_set,
    )


def main() -> int:
    catalog = SchemaCatalog.from_json(METADATA_DIR / "schema_catalog.json")
    fk_graph = ForeignKeyGraph.from_json(METADATA_DIR / "fk_graph.json")
    glossary = BusinessGlossary.from_json(METADATA_DIR / "business_glossary.json")
    ret = HybridSchemaRetriever(catalog, fk_graph, glossary)
    executor = ReadOnlyExecutor()

    slow_set = set(SLOW_VIEW_PENALTIES.keys())
    splits: dict[str, list[Any]] = {}
    for sp in ("val", "test", "holdout_unseen"):
        splits[sp] = [
            ex for ex in load_vn_retailsql(BENCH_DIR / f"{sp}.json") if ex.expected_action == "execute_sql"
        ]

    # 1. Measure live PostgreSQL latency on the 7 penalized views vs 4 fast cache alternatives
    view_targets = [
        ("analytics.retail_daily", "penalized_view", -5.0),
        ("analytics.profit_loss", "penalized_view", -4.0),
        ("analytics.liquidity", "penalized_view", -4.0),
        ("analytics.balance_sheet", "penalized_view", -4.0),
        ("analytics.cash_flow", "penalized_view", -4.0),
        ("sales.customer_loyalty", "penalized_view", -4.0),
        ("finance.receivables", "penalized_view", -3.0),
        ("dashboard_cache.daily_retail", "fast_cache", 0.0),
        ("dashboard_cache.daily_cash", "fast_cache", 0.0),
        ("accounting.balance_cache", "fast_cache", 0.0),
        ("analytics.known_obligations", "fast_view", 0.0),
    ]
    live_latencies: list[dict[str, Any]] = []
    for tbl, group, penalty in view_targets:
        t0 = time.perf_counter()
        res = executor.execute_sql(f"SELECT * FROM {tbl} LIMIT 3")
        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 1)
        live_latencies.append(
            {
                "table": tbl,
                "group": group,
                "p_cost": penalty,
                "ok": bool(res.ok),
                "latency_ms": elapsed_ms,
                "error_category": res.error_category,
                "error_message": res.error_message,
            }
        )
        print(f"[latency] {tbl}: {elapsed_ms} ms ok={res.ok} err={res.error_message}")

    # 2. Sensitivity sweep across lambda in {0.0, 0.10, 0.25, 0.50, 1.00}
    grid: list[tuple[float, bool, str]] = [
        (0.00, False, "lam=0.00, skip_slow=False"),
        (0.10, False, "lam=0.10, skip_slow=False"),
        (0.25, False, "lam=0.25, skip_slow=False"),
        (0.50, False, "lam=0.50, skip_slow=False"),
        (1.00, False, "lam=1.00, skip_slow=False"),
        (1.00, True, "lam=1.00, skip_slow=True (prod)"),
    ]
    sensitivity: dict[str, list[dict[str, Any]]] = {}
    for sp, exs in splits.items():
        rows: list[dict[str, Any]] = []
        for lam, skip_slow, label in grid:
            recalls, precs, f1s = [], [], []
            full_hits = 0
            slow_hits = 0
            for ex in exs:
                linked = retrieve_with_lambda(ret, ex.question_vi, lam=lam, skip_slow=skip_slow, top_k=10)
                gold = set(ex.relevant_tables)
                m = compute_schema_linking_f1(linked, gold)
                recalls.append(m["recall"])
                precs.append(m["precision"])
                f1s.append(m["f1"])
                if gold.issubset(set(linked)):
                    full_hits += 1
                if set(linked) & slow_set:
                    slow_hits += 1
            rows.append(
                {
                    "label": label,
                    "lambda": lam,
                    "skip_slow": skip_slow,
                    "n_sql": len(exs),
                    "table_recall": round(sum(recalls) / len(exs), 4),
                    "table_precision": round(sum(precs) / len(exs), 4),
                    "table_f1": round(sum(f1s) / len(exs), 4),
                    "exact_table_coverage_pct": round(100.0 * full_hits / len(exs), 2),
                    "slow_view_selected_count": slow_hits,
                    "slow_view_selected_pct": round(100.0 * slow_hits / len(exs), 2),
                }
            )
        sensitivity[sp] = rows

    # 3. Five financial glossary probe questions
    fin_probes = [
        ("loi_nhuan_truoc_thue", "Lợi nhuận trước thuế theo tháng năm 2026 là bao nhiêu?"),
        ("bang_can_doi", "Bảng cân đối kế toán hiện tại gồm tài sản và nợ phải trả bao nhiêu?"),
        ("thanh_khoan", "Tình hình thanh khoản tiền mặt, ngân hàng và dư nợ vay hiện tại là bao nhiêu?"),
        ("dong_tien", "Dòng tiền thu chi ròng theo từng tháng năm 2026 là bao nhiêu?"),
        ("cong_no_ar", "Tổng công nợ phải thu khách hàng quá hạn là bao nhiêu?"),
    ]
    probe_results: list[dict[str, Any]] = []
    for term_id, q in fin_probes:
        t_off = retrieve_with_lambda(ret, q, lam=0.0, skip_slow=False, top_k=10)
        t_on = retrieve_with_lambda(ret, q, lam=1.0, skip_slow=True, top_k=10)
        probe_results.append(
            {
                "term_id": term_id,
                "question_vi": q,
                "slow_views_when_off": sorted(set(t_off) & slow_set),
                "slow_views_when_on": sorted(set(t_on) & slow_set),
                "top3_when_off": t_off[:3],
                "top3_when_on": t_on[:3],
            }
        )

    # 4. Also count how many gold SQLs in all 410 verified queries reference any penalized view
    all_gold = [
        ex
        for sp in ("train", "val", "test", "holdout_unseen")
        for ex in load_vn_retailsql(BENCH_DIR / f"{sp}.json")
        if ex.expected_action == "execute_sql"
    ]
    gold_using_slow = [ex.question_id for ex in all_gold if set(ex.relevant_tables) & slow_set]

    payload = {
        "audit": "P_cost Routing Sensitivity & Live PostgreSQL View Latency",
        "penalties": SLOW_VIEW_PENALTIES,
        "gold_sqls_checked": len(all_gold),
        "gold_sqls_using_penalized_views": len(gold_using_slow),
        "live_latencies": live_latencies,
        "sensitivity": sensitivity,
        "financial_glossary_probes": probe_results,
    }
    OUT_PATH.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Saved {OUT_PATH}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
