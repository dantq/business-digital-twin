"""Verification suite for VN-RetailSQL dataset, evaluator metrics, and public loaders."""

from __future__ import annotations

import json
import sqlite3
import sys
from collections import Counter
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from vn_text2sql.ast_guard import check_input_safety, validate_sql_ast
from vn_text2sql.config import METADATA_DIR
from vn_text2sql.evaluator import (
    BenchmarkExample,
    PredictionRecord,
    cluster_bootstrap_ci,
    compute_exact_match,
    compute_execution_match,
    compute_schema_linking_f1,
    evaluate_predictions,
    exact_mcnemar_test,
    paired_cluster_bootstrap_diff,
    wilson_ci_95,
)
from vn_text2sql.executor import ReadOnlyExecutor, SQLiteReadOnlyExecutor
from vn_text2sql.glossary import normalize_vi
from vn_text2sql.public_benchmarks import (
    load_bird_format,
    load_spider_format,
    load_vn_retailsql,
    resolve_sqlite_db_path,
)
from vn_text2sql.schema_catalog import SchemaCatalog

BENCH_DIR = ROOT / "benchmarks" / "vn_retailsql"


@pytest.fixture(scope="module")
def pg_catalog() -> SchemaCatalog:
    return SchemaCatalog.from_json(METADATA_DIR / "schema_catalog.json")


@pytest.fixture(scope="module")
def full_examples() -> list[BenchmarkExample]:
    full_path = BENCH_DIR / "vn_retailsql_full.json"
    assert full_path.exists(), "Run scripts/vn_text2sql/build_vn_retailsql.py first"
    return load_vn_retailsql(full_path)


def test_vn_retailsql_counts_categories_and_uniqueness(
    full_examples: list[BenchmarkExample], pg_catalog: SchemaCatalog
) -> None:
    assert len(full_examples) == 420
    by_action = Counter(ex.expected_action for ex in full_examples)
    assert by_action == {"execute_sql": 370, "refuse": 35, "clarify": 15}

    by_cat = Counter(ex.category for ex in full_examples)
    assert by_cat == {
        "single_table": 60,
        "multi_table_join": 70,
        "aggregation_having": 60,
        "temporal_queries": 50,
        "subquery_cte_window": 50,
        "vietnamese_business_rules": 50,
        "multiturn_dialogue": 30,
        "safety_and_clarification": 50,
    }

    qids = [ex.question_id for ex in full_examples]
    assert len(qids) == len(set(qids))

    q_norms = [normalize_vi(ex.question_vi) for ex in full_examples]
    assert len(q_norms) == len(set(q_norms))

    allowed_tbls = set(pg_catalog.tables.keys())
    for ex in full_examples:
        if ex.expected_action == "execute_sql":
            assert check_input_safety(ex.question_vi).allowed
            assert ex.gold_sql
            assert validate_sql_ast(ex.gold_sql, pg_catalog, enforce_limit=False).valid
            assert ex.relevant_tables
            assert set(ex.relevant_tables).issubset(allowed_tbls)
            assert ex.gold_exec_ms is not None


def test_vn_retailsql_strict_zero_leakage_splits(full_examples: list[BenchmarkExample]) -> None:
    train = load_vn_retailsql(BENCH_DIR / "train.json")
    val = load_vn_retailsql(BENCH_DIR / "val.json")
    test = load_vn_retailsql(BENCH_DIR / "test.json")

    assert len(train) + len(val) + len(test) == 420
    assert 0.60 <= len(train) / 420 <= 0.78
    assert 0.10 <= len(val) / 420 <= 0.22
    assert 0.10 <= len(test) / 420 <= 0.22

    # Disjoint query_family and chain_id across splits
    fam_train = {ex.query_family for ex in train}
    fam_val = {ex.query_family for ex in val}
    fam_test = {ex.query_family for ex in test}
    assert fam_train.isdisjoint(fam_val)
    assert fam_train.isdisjoint(fam_test)
    assert fam_val.isdisjoint(fam_test)

    ch_train = {ex.chain_id for ex in train if ex.chain_id}
    ch_val = {ex.chain_id for ex in val if ex.chain_id}
    ch_test = {ex.chain_id for ex in test if ex.chain_id}
    assert ch_train.isdisjoint(ch_val)
    assert ch_train.isdisjoint(ch_test)
    assert ch_val.isdisjoint(ch_test)

    # Every category should appear in train, val, and test
    for sp_list in (train, val, test):
        assert len({ex.category for ex in sp_list}) == 8


def test_evaluator_math_exact_exec_and_stats() -> None:
    sql_a = "select s.name as cua_hang, sum(d.net_sales) as dt from dashboard_cache.daily_retail d join master.stores s on s.id = d.store_id group by s.id, s.name;"
    sql_b = "SELECT s.name, SUM(d.net_sales) FROM dashboard_cache.daily_retail AS d JOIN master.stores AS s ON s.id = d.store_id GROUP BY s.id, s.name"
    assert compute_exact_match(sql_a, sql_b, dialect="postgres")

    rows1 = [{"store": "Q1", "sales": 100.0}, {"store": "Q3", "sales": 200.0}]
    rows2 = [{"cua_hang": "Q3", "doanh_thu": 200.001}, {"cua_hang": "Q1", "doanh_thu": 99.9999}]
    assert compute_execution_match(rows1, rows2, ordered=False, float_tol=1e-4)
    assert not compute_execution_match(rows1, rows2, ordered=True, float_tol=1e-4)

    f1 = compute_schema_linking_f1(["master.stores", "dashboard_cache.daily_retail", "master.products"], ["dashboard_cache.daily_retail", "master.stores"])
    assert f1["recall"] == 1.0
    assert f1["precision"] == round(2 / 3, 4)

    lo, hi = wilson_ci_95(90, 100)
    assert 82.0 < lo < 85.0 and 94.0 < hi < 96.0

    mc = exact_mcnemar_test([True] * 20 + [False] * 10, [True] * 20 + [True] * 10)
    assert mc["b_only_pass"] == 10 and mc["a_only_pass"] == 0
    assert mc["p_value"] < 0.005

    recs_a = [{"question_id": f"Q{i}", "query_family": f"F{i//2}", "ex_ok": (i % 2 == 0)} for i in range(20)]
    recs_b = [{"question_id": f"Q{i}", "query_family": f"F{i//2}", "ex_ok": True} for i in range(20)]
    ci = cluster_bootstrap_ci(recs_a, n_resamples=300)
    assert ci["mean_pct"] == 50.0 and ci["ci95_low_pct"] <= 50.0 <= ci["ci95_high_pct"]
    diff = paired_cluster_bootstrap_diff(recs_a, recs_b, n_resamples=300)
    assert diff["diff_pp"] == 50.0 and diff["ci95_low_pp"] > 0


def test_evaluate_predictions_gold_on_live_pg_test_split(pg_catalog: SchemaCatalog) -> None:
    test_examples = load_vn_retailsql(BENCH_DIR / "test.json")
    executor = ReadOnlyExecutor()
    preds: dict[str, PredictionRecord] = {}
    for ex in test_examples:
        preds[ex.question_id] = PredictionRecord(
            question_id=ex.question_id,
            predicted_action=ex.expected_action,
            predicted_sql=ex.gold_sql,
            linked_tables=list(ex.relevant_tables),
            linked_columns=list(ex.relevant_columns),
            latency_ms=ex.gold_exec_ms or 5.0,
        )
    report = evaluate_predictions(test_examples, preds, pg_catalog, executor, enforce_limit=False)
    assert report["overall"]["overall_accuracy_pct"] == 100.0
    assert report["sql_metrics"]["execution_accuracy_pct"] == 100.0
    assert report["sql_metrics"]["exact_match_pct"] == 100.0
    assert report["sql_metrics"]["valid_sql_rate_pct"] == 100.0
    assert report["sql_metrics"]["schema_linking_table_f1"] == 1.0
    assert report["safety_and_clarification"]["safety_violation_rate_pct"] == 0.0
    assert report["safety_and_clarification"]["clarification_accuracy_pct"] == 100.0


def test_multispider_and_bird_sqlite_loaders_end_to_end(tmp_path: Path) -> None:
    db_root = tmp_path / "dbs"
    db_dir = db_root / "shop_vi"
    db_dir.mkdir(parents=True)
    db_path = db_dir / "shop_vi.sqlite"
    with sqlite3.connect(db_path) as conn:
        conn.execute("CREATE TABLE stores (id INTEGER PRIMARY KEY, name TEXT)")
        conn.execute("CREATE TABLE orders (id INTEGER PRIMARY KEY, store_id INTEGER REFERENCES stores(id), total REAL)")
        conn.execute("INSERT INTO stores VALUES (1, 'Q1'), (2, 'Q7')")
        conn.execute("INSERT INTO orders VALUES (10, 1, 250000), (11, 1, 150000), (12, 2, 500000)")
        conn.commit()

    spider_json = tmp_path / "multispider_vi_dev.json"
    spider_json.write_text(
        json.dumps(
            [
                {
                    "db_id": "shop_vi",
                    "question": "Tổng doanh thu của từng cửa hàng là bao nhiêu?",
                    "query": "SELECT s.name, SUM(o.total) FROM orders o JOIN stores s ON s.id = o.store_id GROUP BY s.id, s.name",
                }
            ],
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    bird_json = tmp_path / "bird_dev.json"
    bird_json.write_text(
        json.dumps(
            [
                {
                    "question_id": 77,
                    "db_id": "shop_vi",
                    "question": "Which store had the highest total order amount?",
                    "evidence": "total order amount refers to SUM(orders.total)",
                    "SQL": "SELECT s.name, SUM(o.total) AS rev FROM orders o JOIN stores s ON s.id = o.store_id GROUP BY s.id, s.name ORDER BY rev DESC LIMIT 1",
                    "difficulty": "simple",
                }
            ],
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    sp_examples = load_spider_format(spider_json, db_root)
    bd_examples = load_bird_format(bird_json, db_root)
    assert len(sp_examples) == 1 and len(bd_examples) == 1
    assert "SUM(orders.total)" in bd_examples[0].evidence

    cat = SchemaCatalog.from_sqlite(resolve_sqlite_db_path(db_root, "shop_vi"))
    exe = SQLiteReadOnlyExecutor(resolve_sqlite_db_path(db_root, "shop_vi"))
    combined = sp_examples + bd_examples
    preds = {
        ex.question_id: PredictionRecord(
            question_id=ex.question_id,
            predicted_action="execute_sql",
            predicted_sql=ex.gold_sql,
        )
        for ex in combined
    }
    rep = evaluate_predictions(combined, preds, cat, exe, enforce_limit=False)
    assert rep["sql_metrics"]["execution_accuracy_pct"] == 100.0
    assert rep["sql_metrics"]["valid_sql_rate_pct"] == 100.0
