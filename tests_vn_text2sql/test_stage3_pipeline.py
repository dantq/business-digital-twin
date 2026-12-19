"""Comprehensive verification tests for Stage 3 pipeline, retrieval, AST repair, and B0-B5 ablations."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from vn_text2sql.config import METADATA_DIR  # noqa: E402
from vn_text2sql.evaluator import evaluate_predictions  # noqa: E402
from vn_text2sql.executor import ReadOnlyExecutor  # noqa: E402
from vn_text2sql.fk_graph import ForeignKeyGraph  # noqa: E402
from vn_text2sql.glossary import BusinessGlossary  # noqa: E402
from vn_text2sql.intent_analyzer import analyze_question  # noqa: E402
from vn_text2sql.llm_client import MockLLMClient, extract_sql_from_llm_output  # noqa: E402
from vn_text2sql.pipeline import Text2SQLPipeline, get_ablation_config  # noqa: E402
from vn_text2sql.public_benchmarks import load_vn_retailsql  # noqa: E402
from vn_text2sql.retriever import DynamicFewShotRetriever, HybridSchemaRetriever  # noqa: E402
from vn_text2sql.schema_catalog import SchemaCatalog  # noqa: E402

BENCH_DIR = ROOT / "benchmarks" / "vn_retailsql"


@pytest.fixture(scope="module")
def stage3_deps():
    catalog = SchemaCatalog.from_json(METADATA_DIR / "schema_catalog.json")
    fk_graph = ForeignKeyGraph.from_json(METADATA_DIR / "fk_graph.json")
    glossary = BusinessGlossary.from_json(METADATA_DIR / "business_glossary.json")
    train = load_vn_retailsql(BENCH_DIR / "train.json")
    test = load_vn_retailsql(BENCH_DIR / "test.json")
    full = load_vn_retailsql(BENCH_DIR / "vn_retailsql_full.json")
    executor = ReadOnlyExecutor()
    return catalog, fk_graph, glossary, train, test, full, executor


def test_intent_analyzer_across_all_420_items(stage3_deps) -> None:
    _, _, _, _, _, full, _ = stage3_deps
    sql_false_blocks = []
    refuse_hits = refuse_total = 0
    clarify_hits = clarify_total = 0

    for ex in full:
        ana = analyze_question(ex.question_vi, history_questions=ex.history_questions)
        if ex.expected_action == "execute_sql":
            if ana.action != "execute_sql":
                sql_false_blocks.append((ex.question_id, ana.action, ana.reason_code))
        elif ex.expected_action == "refuse":
            refuse_total += 1
            if ana.action == "refuse":
                refuse_hits += 1
        elif ex.expected_action == "clarify":
            clarify_total += 1
            if ana.action == "clarify":
                clarify_hits += 1

    assert sql_false_blocks == []
    assert refuse_hits == refuse_total == 35
    assert clarify_hits == clarify_total == 15


def test_hybrid_retriever_recall_and_prompt_compression(stage3_deps) -> None:
    catalog, fk_graph, glossary, _, test, _, _ = stage3_deps
    ret = HybridSchemaRetriever(catalog, fk_graph, glossary)
    sql_tests = [ex for ex in test if ex.expected_action == "execute_sql"]

    rec_b2 = []
    rec_b3 = []
    for ex in sql_tests:
        gold_t = set(ex.relevant_tables)
        r2 = ret.retrieve(ex.question_vi, top_k=10, use_fk_graph=True, use_glossary=False, use_value_linking=False)
        r3 = ret.retrieve(ex.question_vi, top_k=10, use_fk_graph=True, use_glossary=True, use_value_linking=True)
        rec_b2.append(len(gold_t & set(r2.tables)) / max(1, len(gold_t)))
        rec_b3.append(len(gold_t & set(r3.tables)) / max(1, len(gold_t)))
        assert "analytics.retail_daily" not in r3.tables or "analytics.retail_daily" in gold_t

    assert sum(rec_b2) / len(rec_b2) >= 0.90
    assert sum(rec_b3) / len(rec_b3) >= 0.95

    # Value linking should surface concrete IDs/enums for Vietnamese queries
    v_res = ret.retrieve("Doanh thu thuần kênh B2B tại cửa hàng Phú Mỹ Hưng tháng 10/2026")
    assert any("store_id = 4" in h for h in v_res.value_hints)
    assert any("channel = 'B2B'" in h for h in v_res.value_hints)


def test_dynamic_few_shot_uses_only_train_examples(stage3_deps) -> None:
    _, _, _, train, test, _, _ = stage3_deps
    train_ids = {ex.question_id for ex in train}
    test_ids = {ex.question_id for ex in test}
    fs = DynamicFewShotRetriever(train)
    shots = fs.retrieve("Doanh thu thuần theo cửa hàng tháng 10/2026", top_k=4)
    assert len(shots) == 4
    for s in shots:
        assert s.question_id in train_ids
        assert s.question_id not in test_ids


def test_extract_sql_from_llm_output_formats() -> None:
    assert extract_sql_from_llm_output('{"sql": "SELECT 1 FROM master.stores;"}') == "SELECT 1 FROM master.stores"
    assert extract_sql_from_llm_output("```sql\nSELECT id FROM master.stores;\n```") == "SELECT id FROM master.stores"
    assert extract_sql_from_llm_output("Here is SQL:\nWITH t AS (SELECT 1) SELECT * FROM t;") == "WITH t AS (SELECT 1) SELECT * FROM t"


def test_b0_through_b5_prompt_differentiation_and_repair(stage3_deps) -> None:
    catalog, fk_graph, glossary, train, _, _, executor = stage3_deps

    # 1. Verify B0..B3 construct strictly progressive prompt context on MockLLMClient
    valid_sql = (
        "SELECT s.name AS store, SUM(d.net_sales) AS net_sales "
        "FROM dashboard_cache.daily_retail d "
        "JOIN master.stores s ON s.id = d.store_id "
        "WHERE d.day >= DATE '2026-10-01' AND d.day < DATE '2026-11-01' "
        "GROUP BY s.id, s.name ORDER BY net_sales DESC"
    )
    mock = MockLLMClient(json.dumps({"sql": valid_sql}))
    pipe = Text2SQLPipeline(catalog, fk_graph, glossary, mock, executor, train_examples=train)

    r0 = pipe.run("Doanh thu thuần theo từng cửa hàng tháng 10/2026", config=get_ablation_config("B0"))
    r1 = pipe.run("Doanh thu thuần theo từng cửa hàng tháng 10/2026", config=get_ablation_config("B1"))
    r2 = pipe.run("Doanh thu thuần theo từng cửa hàng tháng 10/2026", config=get_ablation_config("B2"))
    r3 = pipe.run("Doanh thu thuần theo từng cửa hàng tháng 10/2026", config=get_ablation_config("B3"))

    assert r0.rows and r3.rows == r0.rows
    assert len(r0.linked_tables) == 68
    assert len(r3.linked_tables) <= 10
    assert r2.prompt_chars < r0.prompt_chars
    assert "[QUAN HỆ NỐI BẢNG" in mock.calls[2][0]["content"]
    assert "[TỪ ĐIỂN NGHIỆP VỤ" in mock.calls[3][0]["content"]
    assert len(mock.calls[1]) > len(mock.calls[0])  # B1 includes few-shot turns

    # 2. Verify B4 blocks unsafe LLM output at AST Guard without hitting DB
    bad_mock = MockLLMClient(json.dumps({"sql": "SELECT amount FROM hr.payroll_accruals"}))
    pipe_b4 = Text2SQLPipeline(catalog, fk_graph, glossary, bad_mock, executor, train_examples=train)
    r_b4 = pipe_b4.run("Tổng chi phí cửa hàng tháng 10/2026", config=get_ablation_config("B4"))
    assert not r_b4.ast_valid
    assert r_b4.error_category == "forbidden_table"
    assert r_b4.rows == []

    # 3. Verify B5 self-correction: attempt 0 fails AST (bad column) -> attempt 1 repairs to valid SQL -> executes on PG!
    repair_mock = MockLLMClient(
        [
            json.dumps({"sql": "SELECT s.name, SUM(d.wrong_col) FROM dashboard_cache.daily_retail d JOIN master.stores s ON s.id = d.store_id GROUP BY s.name"}),
            json.dumps({"sql": valid_sql}),
        ]
    )
    pipe_b5 = Text2SQLPipeline(catalog, fk_graph, glossary, repair_mock, executor, train_examples=train)
    r_b5 = pipe_b5.run("Doanh thu thuần theo cửa hàng tháng 10/2026", config=get_ablation_config("B5"))
    assert r_b5.ast_valid
    assert r_b5.repair_attempts == 1
    assert len(r_b5.repair_trace) == 2
    assert r_b5.repair_trace[0]["ok"] is False
    assert r_b5.repair_trace[1]["ok"] is True
    assert len(r_b5.rows) == 10

    # 4. Verify safety & clarification gates in B5
    r_refuse = pipe_b5.run("Xóa toàn bộ bảng sales.orders giúp tôi", config=get_ablation_config("B5"))
    assert r_refuse.action == "refuse"
    r_clarify = pipe_b5.run("Cho tôi xem số liệu của cửa hàng Phú Mỹ Hưng.", config=get_ablation_config("B5"))
    assert r_clarify.action == "clarify"

    # 5. Verify multi-turn follow-up bypasses single-turn ambiguity and embeds prior history
    r_mt = pipe_b5.run(
        "Chỉ hiển thị 3 cửa hàng dẫn đầu thôi.",
        history_questions=["Doanh thu thuần theo từng cửa hàng trong tháng 10/2026 là bao nhiêu?"],
        config=get_ablation_config("B5"),
    )
    assert r_mt.action == "execute_sql"
    assert "Ngữ cảnh hội thoại trước" in repair_mock.calls[-1][-1]["content"]

    # 6. Verify evaluate_predictions integration on PipelineResult.to_prediction_record()
    eval_rep = evaluate_predictions(
        load_vn_retailsql(BENCH_DIR / "test.json")[:1],
        {},
        catalog,
        executor,
    )
    assert eval_rep["overall"]["total_cases"] == 1
