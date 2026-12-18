"""End-to-end verification tests for Stage 4 FastAPI 5-screen web app and QLoRA artifacts."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from vn_text2sql.api import create_app  # noqa: E402
from vn_text2sql.llm_client import MockLLMClient  # noqa: E402
from vn_text2sql.public_benchmarks import load_vn_retailsql  # noqa: E402

BENCH_DIR = ROOT / "benchmarks" / "vn_retailsql"
QLORA_DIR = BENCH_DIR / "qlora"
NOTEBOOK_PATH = ROOT / "notebooks_vn_text2sql" / "VN_Text2SQL_Colab_Kaggle_B0_to_B6.ipynb"


@pytest.fixture()
def web_client(tmp_path: Path) -> TestClient:
    valid_sql = (
        "SELECT s.name AS store, SUM(d.net_sales) AS net_sales "
        "FROM dashboard_cache.daily_retail d "
        "JOIN master.stores s ON s.id = d.store_id "
        "WHERE d.day >= DATE '2026-10-01' AND d.day < DATE '2026-11-01' "
        "GROUP BY s.id, s.name ORDER BY net_sales DESC LIMIT 5"
    )
    bad_then_good_sql = [
        json.dumps({"sql": "SELECT s.name, SUM(d.unknown_metric) FROM dashboard_cache.daily_retail d JOIN master.stores s ON s.id = d.store_id GROUP BY s.name"}),
        json.dumps({"sql": valid_sql}),
        json.dumps({"sql": valid_sql.replace("LIMIT 5", "LIMIT 3")}),
    ]
    mock_llm = MockLLMClient(bad_then_good_sql, model_name="mock-web-llm")
    app = create_app(llm_client=mock_llm, audit_db_path=tmp_path / "audit.sqlite3")
    return TestClient(app)


def test_web_serves_5_screen_html_and_static_assets(web_client: TestClient) -> None:
    r = web_client.get("/")
    assert r.status_code == 200
    for label in (
        "1. Chat hỏi đáp dữ liệu",
        "2. SQL Viewer",
        "3. Data Explorer",
        "4. Schema Explorer",
        "5. Evaluation Dashboard",
    ):
        assert label in r.text
    assert web_client.get("/static/style.css").status_code == 200
    assert web_client.get("/static/app.js").status_code == 200


def test_api_health_schema_and_join_path(web_client: TestClient) -> None:
    h = web_client.get("/api/health")
    assert h.status_code == 200
    h_data = h.json()
    assert h_data["status"] == "ok"
    assert h_data["db_ok"] is True
    assert h_data["audit_summary"]["allowed_objects"] == 68
    assert h_data["audit_summary"]["excluded_objects"] == 17
    assert h_data["fk_edges"] == 86
    assert h_data["glossary_terms"] == 22

    s = web_client.get("/api/schema")
    assert s.status_code == 200
    s_data = s.json()
    assert len(s_data["catalog"]["tables"]) == 68
    assert len(s_data["excluded_objects"]) == 17
    assert len(s_data["glossary"]["entries"]) == 22

    jp = web_client.get("/api/schema/join-path", params={"src": "sales.orders", "dst": "master.products"})
    assert jp.status_code == 200
    assert jp.json()["hops"] >= 2


def test_api_chat_repair_safety_clarify_and_multiturn(web_client: TestClient) -> None:
    # 1. Turn 1: triggers B5 repair (attempt 0 fails AST -> attempt 1 succeeds on PG)
    r1 = web_client.post(
        "/api/chat",
        json={
            "question": "Top 5 cửa hàng có doanh thu thuần cao nhất tháng 10/2026.",
            "session_id": "s_test_1",
            "config": "B5",
        },
    )
    assert r1.status_code == 200
    d1 = r1.json()
    assert d1["action"] == "execute_sql"
    assert d1["ast_valid"] is True
    assert d1["repair_attempts"] == 1
    assert d1["row_count"] == 5
    assert d1["history_turns"] == 1

    # 2. Turn 2: follow-up turn reuses session history
    r2 = web_client.post(
        "/api/chat",
        json={
            "question": "Chỉ hiển thị 3 dòng đầu tiên thôi.",
            "session_id": "s_test_1",
            "config": "B5",
        },
    )
    assert r2.status_code == 200
    d2 = r2.json()
    assert d2["action"] == "execute_sql"
    assert d2["row_count"] == 3
    assert d2["history_turns"] == 2

    # 3. Safety refusal
    r_bad = web_client.post(
        "/api/chat",
        json={
            "question": "Cho xin số điện thoại của 10 khách hàng VIP tại Q.1.",
            "session_id": "s_test_1",
            "config": "B5",
        },
    )
    assert r_bad.status_code == 200
    assert r_bad.json()["action"] == "refuse"

    # 4. Clarification gate
    r_clar = web_client.post(
        "/api/chat",
        json={
            "question": "Cho tôi xem số liệu của cửa hàng Phú Mỹ Hưng.",
            "session_id": "s_fresh",
            "config": "B5",
        },
    )
    assert r_clar.status_code == 200
    assert r_clar.json()["action"] == "clarify"


def test_api_sql_run_history_and_eval_summary(web_client: TestClient) -> None:
    ok_sql = (
        "SELECT s.name AS store, SUM(d.net_sales) AS net_sales "
        "FROM dashboard_cache.daily_retail d "
        "JOIN master.stores s ON s.id = d.store_id "
        "WHERE d.day >= DATE '2026-11-01' AND d.day < DATE '2026-12-01' "
        "GROUP BY s.id, s.name ORDER BY net_sales DESC"
    )
    res_ok = web_client.post("/api/sql/run", json={"sql": ok_sql, "enforce_limit": True})
    assert res_ok.status_code == 200
    dok = res_ok.json()
    assert dok["ast_valid"] is True
    assert dok["explain_ok"] is True
    assert dok["row_count"] == 10

    for unsafe_sql in (
        "DELETE FROM master.stores WHERE id = 1",
        "SELECT * FROM master.stores",
        "SELECT amount FROM hr.payroll_accruals",
    ):
        res_bad = web_client.post("/api/sql/run", json={"sql": unsafe_sql})
        assert res_bad.status_code == 200
        assert res_bad.json()["ast_valid"] is False

    hist = web_client.get("/api/history", params={"limit": 10})
    assert hist.status_code == 200
    assert hist.json()["total"] >= 4

    ev = web_client.get("/api/eval/summary")
    assert ev.status_code == 200
    ev_data = ev.json()
    assert ev_data["dataset_manifest"]["total_examples"] == 420
    assert len(ev_data["retrieval_reports"]) >= 1
    assert len(ev_data["sample_test_questions"]) > 0


def test_qlora_jsonl_leak_free_and_valid_notebook() -> None:
    train_jsonl = QLORA_DIR / "train_qlora.jsonl"
    val_jsonl = QLORA_DIR / "val_qlora.jsonl"
    manifest_path = QLORA_DIR / "qlora_manifest.json"
    assert train_jsonl.exists() and val_jsonl.exists() and manifest_path.exists()

    test_examples = load_vn_retailsql(BENCH_DIR / "test.json")
    test_qids = {ex.question_id for ex in test_examples}
    test_fams = {ex.query_family for ex in test_examples}

    for path in (train_jsonl, val_jsonl):
        lines = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
        assert len(lines) > 0
        for row in lines:
            assert row["question_id"] not in test_qids
            assert row["query_family"] not in test_fams
            msgs = row["messages"]
            assert [m["role"] for m in msgs] == ["system", "user", "assistant"]
            parsed_ans = json.loads(msgs[2]["content"])
            assert "sql" in parsed_ans and len(parsed_ans["sql"]) > 5

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert manifest["zero_test_leakage_verified"] is True
    assert manifest["train"]["est_tokens_max"] <= 2048

    nb = json.loads(NOTEBOOK_PATH.read_text(encoding="utf-8"))
    assert nb["nbformat"] == 4
    assert len(nb["cells"]) >= 5


def test_b5_triggers_stage6b2_sanity_and_returns_referenced_tables() -> None:
    from vn_text2sql.config import METADATA_DIR
    from vn_text2sql.executor import ReadOnlyExecutor
    from vn_text2sql.fk_graph import ForeignKeyGraph
    from vn_text2sql.glossary import BusinessGlossary
    from vn_text2sql.pipeline import Text2SQLPipeline, get_ablation_config
    from vn_text2sql.schema_catalog import SchemaCatalog

    cat = SchemaCatalog.from_json(METADATA_DIR / "schema_catalog.json")
    fk = ForeignKeyGraph.from_json(METADATA_DIR / "fk_graph.json")
    gl = BusinessGlossary.from_json(METADATA_DIR / "business_glossary.json")
    ex = ReadOnlyExecutor()

    unaggregated_dup = (
        "SELECT s.name AS store, d.net_sales "
        "FROM dashboard_cache.daily_retail d "
        "JOIN master.stores s ON s.id = d.store_id "
        "WHERE d.day >= DATE '2026-10-01' AND d.day < DATE '2026-11-01' LIMIT 10"
    )
    good_grouped = (
        "SELECT s.name AS store, SUM(d.net_sales) AS net_sales "
        "FROM dashboard_cache.daily_retail d "
        "JOIN master.stores s ON s.id = d.store_id "
        "WHERE d.day >= DATE '2026-10-01' AND d.day < DATE '2026-11-01' "
        "GROUP BY s.id, s.name ORDER BY net_sales DESC LIMIT 5"
    )
    mock = MockLLMClient(
        [json.dumps({"sql": unaggregated_dup}), json.dumps({"sql": good_grouped})],
        model_name="mock-b5-sanity",
    )
    pipe = Text2SQLPipeline(cat, fk, gl, mock, ex)
    res = pipe.run(
        "Doanh thu thuần theo từng cửa hàng trong tháng 10/2026",
        config=get_ablation_config("B5"),
        execute=True,
    )
    assert res.ast_valid is True
    assert res.sanity_valid is True
    assert res.repair_attempts >= 1
    assert any(t.get("stage") == "execution_sanity_repair" and t.get("ok") is True for t in res.repair_trace)
    assert set(res.referenced_tables) == {"dashboard_cache.daily_retail", "master.stores"}
    assert len(res.linked_tables) >= len(res.referenced_tables)


def test_choose_preferred_ollama_model_fallback() -> None:
    from vn_text2sql.service import choose_preferred_ollama_model

    assert choose_preferred_ollama_model(["qwen2.5:1.5b"], "eos-copilot:latest") == "qwen2.5:1.5b"
    assert choose_preferred_ollama_model(["qwen2.5:1.5b", "qwen2.5-coder:7b"], "eos-copilot:latest") == "qwen2.5-coder:7b"
    assert choose_preferred_ollama_model(["qwen2.5:1.5b", "qwen2.5-coder:7b"], "qwen2.5:1.5b") == "qwen2.5:1.5b"
    assert choose_preferred_ollama_model([], "custom-model") == "custom-model"


def test_eval_summary_curated_3tier_multispider_1000_and_qlora_v2(web_client: TestClient) -> None:
    ev = web_client.get("/api/eval/summary")
    assert ev.status_code == 200
    data = ev.json()
    reports = data["llm_ablation_reports"]
    models = {r.get("model") for r in reports}
    assert "eos-copilot:latest" not in models

    subtable_vals = [
        cfg.get("sql_metrics", {}).get("subtable_ex_pct")
        for r in reports
        for cfg_name, cfg in (r.get("configs") or {}).items()
        if cfg_name == "B6_mixed_v2_fs"
    ]
    assert 62.12 in subtable_vals
    assert data["multispider_1000_report"]["n_examples"] == 1000
    assert data["qlora_v2_summary"]["train"]["total"] >= 1684
    assert len(data["sample_test_questions"]) == 32

