"""Unit and integration tests for Tier 1, Tier 2, and Tier 3 VN-Text2SQL upgrades."""

from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from vn_text2sql.ast_guard import validate_sql_ast
from vn_text2sql.executor import SQLiteReadOnlyExecutor
from vn_text2sql.fk_graph import ForeignKeyGraph
from vn_text2sql.glossary import BusinessGlossary
from vn_text2sql.llm_client import MockLLMClient, extract_sql_from_llm_output
from vn_text2sql.pipeline import (
    ABLATION_PRESETS,
    PipelineConfig,
    Text2SQLPipeline,
    get_ablation_config,
    probe_where_column_samples,
    select_candidate_by_execution_voting,
)
from vn_text2sql.prompt_builder import PromptBuilder, PromptSpec
from vn_text2sql.retriever import HybridSchemaRetriever
from vn_text2sql.router import estimate_query_complexity
from vn_text2sql.schema_catalog import SchemaCatalog


def _build_mini_car_db(tmp_path: Path) -> tuple[SchemaCatalog, ForeignKeyGraph, SQLiteReadOnlyExecutor]:
    db_file = tmp_path / "mini_cars.sqlite"
    with sqlite3.connect(db_file) as conn:
        conn.execute("CREATE TABLE car_names (MakeId INTEGER PRIMARY KEY, Model TEXT, Make TEXT)")
        conn.execute("CREATE TABLE cars_data (Id INTEGER PRIMARY KEY, Edispl REAL, Year INTEGER, FOREIGN KEY(Id) REFERENCES car_names(MakeId))")
        conn.execute("CREATE TABLE players (player_id INTEGER PRIMARY KEY, first_name TEXT, last_name TEXT, hand TEXT, birth_date TEXT)")
        conn.execute("INSERT INTO car_names VALUES (1, 'volvo', 'volvo 240'), (2, 'fiat', 'fiat 128')")
        conn.execute("INSERT INTO cars_data VALUES (1, 121.0, 1975), (2, 90.0, 1973)")
        conn.execute("INSERT INTO players VALUES (10, 'Rafael', 'Nadal', 'L', '1986-06-03'), (11, 'Roger', 'Federer', 'R', '1981-08-08')")
    cat = SchemaCatalog.from_sqlite(db_file, sample_values_per_col=12)
    fk = ForeignKeyGraph.from_catalog(cat)
    ex = SQLiteReadOnlyExecutor(db_file)
    return cat, fk, ex


def test_tier1_json_tail_extraction_and_sqlite_dialect_ast(tmp_path: Path) -> None:
    # 1. Malformed JSON with stray `"}}` tail and inner quotes must clean to pure SQL
    raw_bad = 'SELECT AVG(cars_data.Edispl) FROM cars_data JOIN car_names ON cars_data.Id = car_names.MakeId WHERE car_names.Model = \'volvo\'"}}'
    cleaned = extract_sql_from_llm_output(raw_bad)
    assert cleaned.endswith("'volvo'")
    assert "}}" not in cleaned

    raw_plan_json = json.dumps(
        {
            "plan": "1) bảng: car_names, cars_data; 2) lọc Model='volvo'; 3) chiếu AVG(Edispl)",
            "sql": "SELECT AVG(T2.Edispl) FROM car_names AS T1 JOIN cars_data AS T2 ON T1.MakeId = T2.Id WHERE T1.Model = 'volvo';",
        },
        ensure_ascii=False,
    )
    assert extract_sql_from_llm_output(raw_plan_json).startswith("SELECT AVG(T2.Edispl)")

    # 2. SQLite allows dpipe (||), CONCAT, and STRFTIME (TIME_TO_STR) while Postgres stays strict
    cat, _, _ = _build_mini_car_db(tmp_path)
    for q in (
        "SELECT first_name || ' ' || last_name AS full_name FROM players ORDER BY birth_date",
        "SELECT CONCAT(first_name, ' ', last_name) AS full_name FROM players",
        "SELECT STRFTIME('%Y', birth_date) FROM players",
    ):
        res = validate_sql_ast(q, cat, enforce_limit=False)
        assert res.valid is True, f"Expected SQLite valid for {q}, got {res.error_category}: {res.error_message}"

    pg_cat = SchemaCatalog.from_json(ROOT / "src" / "vn_text2sql" / "metadata" / "schema_catalog.json")
    pg_res = validate_sql_ast("SELECT name || code FROM master.stores LIMIT 5", pg_cat, enforce_limit=True)
    assert pg_res.valid is False
    assert pg_res.error_category == "disallowed_construct"


def test_tier2_fuzzy_value_linking_and_empty_result_feedback_repair(tmp_path: Path) -> None:
    cat, fk, ex = _build_mini_car_db(tmp_path)
    empty_gl = BusinessGlossary([])
    ret = HybridSchemaRetriever(cat, fk, empty_gl).retrieve(
        "Tìm edispl trung bình cho tất cả xe của hãng volvos?",
        top_k=3,
        use_fk_graph=True,
        use_glossary=False,
        use_value_linking=True,
    )
    assert any("volvo" in h.lower() for h in ret.value_hints), f"Expected fuzzy match 'volvo' in {ret.value_hints}"

    # Verify probe_where_column_samples fetches real values on empty query
    samples = probe_where_column_samples(
        "SELECT first_name FROM players WHERE hand = 'Left'",
        cat,
        ex,
    )
    assert "players.hand" in samples
    assert "L" in samples["players.hand"]

    # End-to-end Empty-Result Feedback repair: first SQL returns 0 rows ('Left'), repair fixes to 'L'
    llm = MockLLMClient(
        [
            '{"sql": "SELECT first_name FROM players WHERE hand = \'Left\'"}',
            '{"sql": "SELECT first_name FROM players WHERE hand = \'L\'"}',
        ]
    )
    cfg = PipelineConfig(
        name="B5_plus_test",
        use_safety_guard=False,
        use_few_shots=False,
        use_schema_retrieval=True,
        use_fk_graph=True,
        use_glossary=False,
        use_value_linking=True,
        use_cost_routing=False,
        use_annotations=True,
        use_ast_guard=True,
        use_explain_repair=True,
        max_repairs=1,
        enforce_limit=False,
        enforce_domain_scope=False,
        use_minimal_join_rules=True,
        use_decomposed_plan=False,
        use_empty_result_repair=True,
        use_complexity_router=False,
        self_consistency_k=1,
    )
    pipe = Text2SQLPipeline(cat, fk, empty_gl, llm, ex, config=cfg)
    out = pipe.run("Tên người chơi thuận tay trái?", question_id="T_EMP", execute=True)
    assert out.ast_valid is True
    assert out.repair_attempts == 1
    assert len(out.rows) == 1
    assert out.rows[0]["first_name"] == "Rafael"
    assert any(tr.get("stage") == "empty_result_repair" and tr.get("ok") for tr in out.repair_trace)


def test_tier2_execution_guided_self_consistency_voting(tmp_path: Path) -> None:
    cat, fk, ex = _build_mini_car_db(tmp_path)
    # Candidate 0 returns empty (wrong filter), Candidates 1 & 2 agree on Rafael (2 votes, non-empty)
    winner = select_candidate_by_execution_voting(
        [
            {"idx": 0, "sql": "SELECT first_name FROM players WHERE hand = 'X'", "ok": True, "rows": [], "columns": ["first_name"]},
            {"idx": 1, "sql": "SELECT first_name FROM players WHERE hand = 'L'", "ok": True, "rows": [{"first_name": "Rafael"}], "columns": ["first_name"]},
            {"idx": 2, "sql": "SELECT p.first_name FROM players AS p WHERE p.hand = 'L'", "ok": True, "rows": [{"first_name": "Rafael"}], "columns": ["first_name"]},
        ]
    )
    assert winner["idx"] == 1
    assert winner["rows"][0]["first_name"] == "Rafael"

    # Full pipeline voting check with K=3
    llm = MockLLMClient(
        [
            '{"plan": "1) players", "sql": "SELECT first_name FROM players WHERE hand = \'R\'"}',
            '{"plan": "1) players", "sql": "SELECT first_name FROM players WHERE hand = \'L\'"}',
            '{"plan": "1) players", "sql": "SELECT first_name FROM players WHERE hand = \'L\'"}',
        ]
    )
    cfg = PipelineConfig(
        name="B5_plus_vote",
        use_safety_guard=False,
        use_few_shots=False,
        use_schema_retrieval=True,
        use_fk_graph=True,
        use_glossary=False,
        use_value_linking=True,
        use_cost_routing=False,
        use_annotations=True,
        use_ast_guard=True,
        use_explain_repair=True,
        max_repairs=0,
        enforce_limit=False,
        enforce_domain_scope=False,
        use_minimal_join_rules=True,
        use_decomposed_plan=True,
        use_empty_result_repair=False,
        use_complexity_router=False,
        self_consistency_k=3,
        self_consistency_temp=0.4,
    )
    pipe = Text2SQLPipeline(cat, fk, BusinessGlossary([]), llm, ex, config=cfg)
    out = pipe.run("Cho biết tên tất cả người chơi thuận tay trái nhưng không thuận tay phải?", execute=True)
    assert out.rows == [{"first_name": "Rafael"}]
    assert any(tr.get("stage") == "self_consistency_vote" and tr.get("pool_size") == 3 for tr in out.repair_trace)


def test_tier3_complexity_router_escalation_and_mixed_qlora_manifest(tmp_path: Path) -> None:
    c_simple = estimate_query_complexity("Có bao nhiêu cầu thủ?", linked_tables=["players"])
    assert c_simple.level == "simple"
    assert c_simple.self_consistency_k == 1
    assert c_simple.escalate_model is False

    c_complex = estimate_query_complexity(
        "Liệt kê tên những người chơi có tuổi lớn hơn trung bình nhưng không thắng trận nào trong năm 2015?",
        linked_tables=["players", "matches"],
    )
    assert c_complex.level == "complex"
    assert c_complex.use_decomposed_plan is True
    assert c_complex.self_consistency_k == 5
    assert c_complex.escalate_model is True

    # Verify escalation_llm_client is invoked ONLY for complex questions under complexity router
    cat, fk, ex = _build_mini_car_db(tmp_path)
    fast_llm = MockLLMClient('{"sql": "SELECT first_name FROM players WHERE hand = \'R\'"}', model_name="fast-7b")
    big_llm = MockLLMClient('{"plan": "1) players", "sql": "SELECT first_name FROM players WHERE hand = \'L\'"}', model_name="big-14b")
    cfg = PipelineConfig(
        name="B5_plus_route",
        use_safety_guard=False,
        use_few_shots=False,
        use_schema_retrieval=True,
        use_fk_graph=True,
        use_glossary=False,
        use_value_linking=True,
        use_cost_routing=False,
        use_annotations=True,
        use_ast_guard=True,
        use_explain_repair=True,
        max_repairs=0,
        enforce_limit=False,
        enforce_domain_scope=False,
        use_minimal_join_rules=True,
        use_decomposed_plan=True,
        use_empty_result_repair=False,
        use_complexity_router=True,
        self_consistency_k=1,
    )
    pipe = Text2SQLPipeline(cat, fk, BusinessGlossary([]), fast_llm, ex, config=cfg, escalation_llm_client=big_llm)
    r_simple = pipe.run("Tên người chơi?", execute=True)
    r_complex = pipe.run("Tên người chơi thuận tay trái nhưng không thuận tay phải?", execute=True)
    assert len(fast_llm.calls) == 1
    assert len(big_llm.calls) == 1
    assert r_simple.rows == [{"first_name": "Roger"}]
    assert r_complex.rows == [{"first_name": "Rafael"}]

    assert "B5_PLUS" in ABLATION_PRESETS
    assert get_ablation_config("B5_plus").use_complexity_router is True

    # Verify PromptBuilder injects minimal-join rules and decomposed plan JSON instruction
    pb = PromptBuilder(cat, BusinessGlossary([]))
    msgs = pb.build_generation_messages(
        "test",
        spec=PromptSpec(minimal_join_rules=True, use_decomposed_plan=True, use_schema_retrieval=False),
    )
    assert '"plan"' in msgs[0]["content"]
    assert "Chỉ JOIN bảng khác" in msgs[0]["content"]

    # Verify leak-free mixed QLoRA dataset manifest if generated
    mf_path = ROOT / "benchmarks" / "vn_retailsql" / "qlora" / "mixed_qlora_manifest.json"
    if mf_path.exists():
        mf = json.loads(mf_path.read_text(encoding="utf-8"))
        assert mf["zero_test_and_dev_leakage_verified"] is True
        assert mf["train"]["total"] >= 1000
        assert len(mf["excluded_multispider_dev_dbs"]) == 20
