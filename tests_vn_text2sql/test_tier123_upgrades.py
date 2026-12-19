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


class _FakeChatTokenizer:
    """Deterministic fake ChatML tokenizer for CPU unit tests of completion-only masking."""

    def __init__(self, *, boundary_shift: bool = False) -> None:
        self.boundary_shift = boundary_shift
        self._vocab: dict[str, int] = {}

    def _id(self, tok: str) -> int:
        if tok not in self._vocab:
            self._vocab[tok] = len(self._vocab) + 10
        return self._vocab[tok]

    def apply_chat_template(
        self,
        conversation: list[dict[str, str]],
        *,
        tokenize: bool = False,
        add_generation_prompt: bool = False,
    ) -> str:
        assert tokenize is False
        parts = [f"<|{m['role']}|> {m['content']} <|end|>" for m in conversation]
        if add_generation_prompt:
            parts.append("<|assistant|>")
        return " ".join(parts)

    def __call__(self, text: str, *, add_special_tokens: bool = False) -> dict[str, list[int]]:
        assert add_special_tokens is False
        if self.boundary_shift:
            # Simulate BPE merging trailing '<|assistant|> SELECT' slightly differently than standalone '<|assistant|>'
            text = text.replace("<|assistant|> SELECT", "<|assistant|_SELECT")
        return {"input_ids": [self._id(t) for t in text.split()]}


def test_qlora_completion_only_masking_and_summary() -> None:
    from vn_text2sql.qlora_utils import encode_completion_only_example, summarize_masked_dataset

    tok = _FakeChatTokenizer(boundary_shift=False)
    msgs = [
        {"role": "system", "content": "schema tables"},
        {"role": "user", "content": "tổng doanh thu"},
        {"role": "assistant", "content": "SELECT SUM(net_revenue) FROM daily_retail;"},
    ]
    rec = encode_completion_only_example(msgs, tok, max_seq_len=256)
    assert rec["truncated"] is False
    assert rec["prompt_tokens"] > 0
    assert rec["supervised_tokens"] > 0
    assert rec["total_tokens"] == len(rec["input_ids"]) == len(rec["labels"])
    assert all(x == -100 for x in rec["labels"][: rec["prompt_tokens"]])
    assert rec["labels"][rec["prompt_tokens"] :] == rec["input_ids"][rec["prompt_tokens"] :]

    # Multi-turn 5-message ChatML must mask prior user AND assistant turns
    mt_msgs = [
        {"role": "system", "content": "schema tables"},
        {"role": "user", "content": "tổng doanh thu"},
        {"role": "assistant", "content": "SELECT SUM(net_revenue) FROM daily_retail;"},
        {"role": "user", "content": "chia theo cửa hàng"},
        {"role": "assistant", "content": "SELECT store_id, SUM(net_revenue) FROM daily_retail GROUP BY store_id;"},
    ]
    mt_rec = encode_completion_only_example(mt_msgs, tok, max_seq_len=256)
    assert all(x == -100 for x in mt_rec["labels"][: mt_rec["prompt_tokens"]])
    assert mt_rec["labels"][mt_rec["prompt_tokens"] :] == mt_rec["input_ids"][mt_rec["prompt_tokens"] :]
    assert mt_rec["prompt_tokens"] > rec["total_tokens"]

    # Boundary-shift BPE fallback must still mask up to LCP without failing
    bpe_tok = _FakeChatTokenizer(boundary_shift=True)
    bpe_rec = encode_completion_only_example(msgs, bpe_tok, max_seq_len=256)
    assert bpe_rec["prompt_tokens"] > 0
    assert bpe_rec["supervised_tokens"] >= 1
    assert all(x == -100 for x in bpe_rec["labels"][: bpe_rec["prompt_tokens"]])

    # Over-budget truncation marks truncated=True while keeping at least 1 supervised token
    trunc_rec = encode_completion_only_example(msgs, tok, max_seq_len=8)
    assert trunc_rec["truncated"] is True
    assert trunc_rec["total_tokens"] == 8
    assert trunc_rec["supervised_tokens"] >= 1

    stats = summarize_masked_dataset([rec, mt_rec, trunc_rec])
    assert stats["count"] == 3
    assert stats["truncated_count"] == 1
    assert stats["zero_supervised_count"] == 0
    assert stats["total_tokens_max"] == mt_rec["total_tokens"]
    assert stats["supervised_ratio_pct"] > 0.0


def test_mixed_qlora_v2_manifest_leakage_and_repair_validity() -> None:
    import json
    import re
    from pathlib import Path
    from vn_text2sql.ast_guard import validate_sql_ast, validate_sql_semantics
    from vn_text2sql.llm_client import extract_sql_from_llm_output
    from vn_text2sql.public_benchmarks import load_vn_retailsql
    from vn_text2sql.schema_catalog import SchemaCatalog

    root = Path(__file__).resolve().parents[1]
    qlora_dir = root / "benchmarks" / "vn_retailsql" / "qlora"
    mf_path = qlora_dir / "mixed_qlora_manifest.json"
    if not mf_path.exists():
        return

    mf = json.loads(mf_path.read_text(encoding="utf-8"))
    assert mf["zero_test_and_dev_leakage_verified"] is True
    assert mf["train"]["est_tokens_max"] <= 2048
    assert mf["val"]["est_tokens_max"] <= 2048
    assert mf["train"]["total"] >= 1000
    assert mf["val"]["total"] >= 100

    test_examples = load_vn_retailsql(root / "benchmarks" / "vn_retailsql" / "test.json")
    test_ids = {str(ex.question_id) for ex in test_examples}
    excluded_dbs = set(mf["excluded_multispider_dev_dbs"])
    cat = SchemaCatalog.from_json(root / "src" / "vn_text2sql" / "metadata" / "schema_catalog.json")

    seen_msvi = 0
    seen_retail = 0
    seen_fs = 0
    seen_repair = 0
    seen_multiturn = 0
    for split_name in ("train_mixed_qlora.jsonl", "val_mixed_qlora.jsonl"):
        p = qlora_dir / split_name
        assert p.exists()
        for line in p.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            row = json.loads(line)
            msgs = row["messages"]
            assert msgs[-1]["role"] == "assistant"
            total_chars = sum(len(m["content"]) for m in msgs)
            assert total_chars / 3.2 <= 2048, f"Row {row.get('question_id')} exceeds 2048 est tokens"

            qid = str(row["question_id"])
            assert qid
            base_qid = qid
            while True:
                stripped = re.sub(r"(_R\d+|_FS|_REP\d+)$", "", base_qid)
                if stripped == base_qid:
                    break
                base_qid = stripped
            assert base_qid not in test_ids, f"Leaked test question_id: {qid}"

            src = str(row.get("source", ""))
            if src.startswith("multispider_vi"):
                seen_msvi += 1
                assert str(row.get("db_id", "")) not in excluded_dbs
            elif src == "vn_retailsql":
                seen_retail += 1
            elif src == "vn_retailsql_fs":
                seen_fs += 1
            elif src == "vn_retailsql_multiturn":
                seen_multiturn += 1
                assert len(msgs) >= 5
            elif src == "vn_retailsql_repair":
                seen_repair += 1
                assert len(msgs) >= 5
                assert msgs[-2]["role"] == "user"
                assert "lỗi" in msgs[-2]["content"].lower()
                sql_target = extract_sql_from_llm_output(msgs[-1]["content"])
                assert sql_target
                ar = validate_sql_ast(sql_target, cat, enforce_limit=False)
                assert ar.valid, f"Repair target failed AST: {ar.error_message}"
                sr = validate_sql_semantics(ar.normalized_sql or sql_target, msgs[1]["content"], cat)
                assert sr.valid, f"Repair target failed semantics: {sr.error_message}"

    assert seen_msvi > 0
    assert seen_retail > 0
    assert seen_fs > 0
    assert seen_repair > 0
    assert seen_multiturn > 0


def test_qlora_v2_scripts_compile_and_notebook_parity() -> None:
    import json
    import py_compile
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    for rel in (
        "src/vn_text2sql/qlora_utils.py",
        "scripts/vn_text2sql/build_mixed_qlora_dataset.py",
        "scripts/vn_text2sql/run_tier123_gpu.py",
    ):
        py_compile.compile(str(root / rel), doraise=True)

    gpu_src = (root / "scripts" / "vn_text2sql" / "run_tier123_gpu.py").read_text(encoding="utf-8")
    nb_path = root / "notebooks_vn_text2sql" / "VN_Text2SQL_Tier123_Upgrade_Colab.ipynb"
    nb = json.loads(nb_path.read_text(encoding="utf-8"))
    assert nb["nbformat"] == 4
    assert len(nb["cells"]) == 5
    full_src = "\n".join("".join(c["source"]) for c in nb["cells"])
    assert "scripts/vn_text2sql/run_tier123_gpu.py" in full_src
    assert "b6_mixed_adapter.zip" in full_src
    assert "tier123_colab_outputs.zip" in full_src
    for flag in (
        "--out-dir",
        "--base-model",
        "--epochs",
        "--lr",
        "--max-seq-len",
        "--retail-repeat",
        "--max-msvi-train",
        "--schema-top-k",
        "--eval-steps",
        "--skip-stage1",
        "--reuse-adapter-dir",
        "--msvi-mode",
        "--eval-only-adapter",
    ):
        assert flag in gpu_src, f"Notebook flag missing in run_tier123_gpu.py: {flag}"


def test_tier4_entity_join_fanout_and_accounting_guards() -> None:
    from vn_text2sql.ast_guard import validate_sql_ast, validate_sql_semantics
    from vn_text2sql.config import METADATA_DIR
    from vn_text2sql.fk_graph import ForeignKeyGraph
    from vn_text2sql.public_benchmarks import load_vn_retailsql
    from vn_text2sql.schema_catalog import SchemaCatalog

    cat = SchemaCatalog.from_json(METADATA_DIR / "schema_catalog.json")
    fk = ForeignKeyGraph.from_json(METADATA_DIR / "fk_graph.json")

    # 1. Zero false positives on all 66 test gold SQLs
    test_ex = [
        ex
        for ex in load_vn_retailsql(ROOT / "benchmarks" / "vn_retailsql" / "test.json")
        if ex.expected_action == "execute_sql" and ex.gold_sql
    ]
    for ex in test_ex:
        ar = validate_sql_ast(ex.gold_sql or "", cat, enforce_limit=False)
        assert ar.valid, f"Gold AST invalid for {ex.question_id}: {ar.error_message}"
        sr = validate_sql_semantics(ar.normalized_sql or ex.gold_sql or "", ex.question_vi, cat, fk_graph=fk)
        assert sr.valid, f"Gold semantic FP on {ex.question_id}: [{sr.error_category}] {sr.error_message}"

    # 2. Invalid join type + entity domain mismatch with shortest FK hint
    r_type = validate_sql_semantics(
        "SELECT sup.name, SUM(fp.outstanding) FROM master.suppliers sup JOIN finance.payables fp ON fp.id = sup.id GROUP BY sup.id, sup.name",
        "Công nợ nhà cung cấp",
        cat,
        fk_graph=fk,
    )
    assert not r_type.valid and r_type.error_category == "semantic_invalid_join_key"
    assert "procurement.goods_receipts" in (r_type.error_message or "")

    r_ent = validate_sql_semantics(
        "SELECT s.name, COUNT(*) FROM sales.returns r JOIN sales.invoices i ON i.id = r.id JOIN sales.orders o ON o.id = i.order_id JOIN master.stores s ON s.id = o.store_id GROUP BY s.name",
        "Trả hàng theo cửa hàng",
        cat,
        fk_graph=fk,
    )
    assert not r_ent.valid and r_ent.error_category == "semantic_entity_join_mismatch"
    assert "sales.returns.invoice_id" in (r_ent.error_message or "") and "sales.invoices.id" in (r_ent.error_message or "")

    # Event-time FK join must still be allowed
    r_evt = validate_sql_semantics(
        "SELECT SUM(r.net) FROM sales.returns r JOIN simulation.events e ON e.id = r.id WHERE e.occurred_at >= DATE '2026-10-01'",
        "Giá trị trả hàng tháng 10/2026",
        cat,
        fk_graph=fk,
    )
    assert r_evt.valid

    # 3. Chasm-trap fan-out blocked vs CTE-aggregated version accepted
    r_fan = validate_sql_semantics(
        "SELECT p.name, SUM(d.requested), SUM(b.quantity - b.reserved) FROM sales.lost_demand d JOIN master.products p ON p.id = d.product_id JOIN inventory.balances b ON b.product_id = p.id GROUP BY p.id, p.name",
        "Đối chiếu thiếu hàng và tồn kho khả dụng",
        cat,
        fk_graph=fk,
    )
    assert not r_fan.valid and r_fan.error_category == "semantic_fanout_trap"

    r_cte = validate_sql_semantics(
        "WITH ld AS (SELECT product_id, SUM(requested - available) AS s FROM sales.lost_demand GROUP BY product_id), inv AS (SELECT product_id, SUM(quantity - reserved) AS a FROM inventory.balances GROUP BY product_id) SELECT p.name, ld.s, inv.a FROM ld JOIN master.products p ON p.id = ld.product_id LEFT JOIN inv ON inv.product_id = ld.product_id",
        "Đối chiếu thiếu hàng và tồn kho khả dụng",
        cat,
        fk_graph=fk,
    )
    assert r_cte.valid

    # 4. Accounting & temporal invariants
    assert validate_sql_semantics(
        "SELECT p.name, b.quantity, b.value FROM inventory.balances b JOIN master.products p ON p.id = b.product_id WHERE b.warehouse_id = 1",
        "Top 5 sản phẩm có tồn kho khả dụng cao nhất tại Q.1",
        cat,
        fk_graph=fk,
    ).error_category == "semantic_available_qty_formula"

    assert validate_sql_semantics(
        "SELECT DATE_TRUNC('QUARTER', day)::date AS q, SUM(net_sales) FROM dashboard_cache.daily_retail GROUP BY 1",
        "Doanh thu thuần từng quý năm 2026",
        cat,
        fk_graph=fk,
    ).error_category == "semantic_quarter_extract"

    assert validate_sql_semantics(
        "SELECT s.name, SUM(l.quantity) FROM inventory.lots l JOIN master.stores s ON s.id = l.warehouse_id WHERE l.quantity > 0 AND l.expires_on >= DATE '2026-12-16' GROUP BY s.name",
        "Hàng đã hết hạn quá ngày 16/12/2026 nhưng còn tồn",
        cat,
        fk_graph=fk,
    ).error_category == "semantic_expired_direction"

    assert validate_sql_semantics(
        "SELECT c.name, SUM(dp.net_sales) AS net_sales, SUM(dp.units) AS qty FROM dashboard_cache.daily_products dp JOIN master.products p ON p.id = dp.product_id JOIN master.categories c ON c.id = p.category_id GROUP BY c.id, c.name",
        "Doanh thu thuần và số lượng bán ròng theo ngành hàng",
        cat,
        fk_graph=fk,
    ).error_category == "semantic_net_units_col"

    assert validate_sql_semantics(
        "SELECT c.name, SUM(dp.net_sales) AS ns, ROUND(SUM(dp.net_sales - dp.cogs) * 100.0 / NULLIF(SUM(dp.net_sales), 0), 2) AS margin_pct FROM dashboard_cache.daily_products dp JOIN master.products p ON p.id = dp.product_id JOIN master.categories c ON c.id = p.category_id GROUP BY c.id, c.name",
        "Lãi gộp và biên lãi gộp (%) của nhóm Gia vị",
        cat,
        fk_graph=fk,
    ).error_category == "semantic_margin_instead_of_profit"


def test_column_order_invariant_ex_and_adapter_reuse_helpers(tmp_path: Path) -> None:
    import zipfile
    from vn_text2sql.evaluator import compute_execution_match
    from vn_text2sql.qlora_utils import resolve_reused_adapter_dir, select_ast_consensus_candidate

    # Column-order invariance matches swapped columns cleanly without accepting extra cols or wrong numbers
    gold = [{"category": "A", "units": 10, "sales": 500.0}, {"category": "B", "units": 5, "sales": 200.0}]
    swapped = [{"category": "B", "sales": 200.0, "units": 5}, {"category": "A", "sales": 500.0, "units": 10}]
    extra_col = [{"id": 1, "category": "A", "units": 10, "sales": 500.0}, {"id": 2, "category": "B", "units": 5, "sales": 200.0}]
    wrong_val = [{"category": "B", "sales": 200.0, "units": 999}, {"category": "A", "sales": 500.0, "units": 10}]

    assert compute_execution_match(swapped, gold, ordered=False, column_order_invariant=False) is False
    assert compute_execution_match(swapped, gold, ordered=False, column_order_invariant=True) is True
    assert compute_execution_match(extra_col, gold, ordered=False, column_order_invariant=True) is False
    assert compute_execution_match(wrong_val, gold, ordered=False, column_order_invariant=True) is False

    # Adapter auto-discovery picks nested adapter zip cleanly and ignores checkpoint-* dirs
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    proj = tmp_path / "proj"
    proj.mkdir()
    k_in = tmp_path / "kaggle_input"
    ckpt = k_in / "b6_mixed_v2_ckpt" / "checkpoint-105"
    ckpt.mkdir(parents=True)
    (ckpt / "adapter_config.json").write_text("{}", encoding="utf-8")

    zpath = tmp_path / "src_adapter.zip"
    with zipfile.ZipFile(zpath, "w") as zf:
        zf.writestr("adapter_config.json", '{"peft_type": "LORA"}')
    zip_holder = k_in / "ds1"
    zip_holder.mkdir(parents=True)
    (zip_holder / "b6_mixed_adapter.zip").write_bytes(zpath.read_bytes())

    resolved = resolve_reused_adapter_dir("auto", out_dir=out_dir, project_root=proj, kaggle_input_dir=k_in)
    assert resolved is not None and (resolved / "adapter_config.json").exists()
    assert "checkpoint-" not in str(resolved)

    # AST consensus picks minority-vs-majority (>=2 matching valid schemas)
    cands = [
        {"idx": 0, "valid": True, "sql": "SELECT bad", "ref_tables": ["a"], "ref_cols": ["x"]},
        {"idx": 1, "valid": True, "sql": "SELECT good1", "ref_tables": ["b"], "ref_cols": ["y"]},
        {"idx": 2, "valid": True, "sql": "SELECT good2", "ref_tables": ["b"], "ref_cols": ["y"]},
    ]
    assert select_ast_consensus_candidate(cands)["sql"] == "SELECT good1"
    assert select_ast_consensus_candidate([cands[0], cands[1]])["sql"] == "SELECT bad"


def test_two_phase_ratio_attrition_and_post_execution_sanity() -> None:
    import json
    from types import SimpleNamespace
    from vn_text2sql.ast_guard import validate_execution_sanity, validate_sql_ast, validate_sql_semantics
    from vn_text2sql.config import METADATA_DIR
    from vn_text2sql.executor import ExecutionResult, ExplainResult, ReadOnlyExecutor
    from vn_text2sql.fk_graph import ForeignKeyGraph
    from vn_text2sql.glossary import BusinessGlossary
    from vn_text2sql.llm_client import MockLLMClient
    from vn_text2sql.pipeline import Text2SQLPipeline, get_ablation_config
    from vn_text2sql.public_benchmarks import load_vn_retailsql
    from vn_text2sql.schema_catalog import SchemaCatalog

    cat = SchemaCatalog.from_json(METADATA_DIR / "schema_catalog.json")
    fk = ForeignKeyGraph.from_json(METADATA_DIR / "fk_graph.json")
    gl = BusinessGlossary.from_json(METADATA_DIR / "business_glossary.json")

    # 1. Ratio denominator-attrition detector catches sparse INNER JOIN division while accepting CTE LEFT JOIN
    bad_ratio_sql = (
        "SELECT s.name AS store, ROUND(SUM(r.net) * 100.0 / NULLIF(SUM(i.net), 0), 2) AS return_rate_pct "
        "FROM sales.returns r JOIN sales.invoices i ON i.id = r.invoice_id "
        "JOIN sales.orders o ON o.id = i.order_id JOIN master.stores s ON s.id = o.store_id "
        "GROUP BY s.id, s.name"
    )
    r_rat = validate_sql_semantics(bad_ratio_sql, "Tỷ lệ trả hàng theo cửa hàng", cat, fk_graph=fk)
    assert not r_rat.valid and r_rat.error_category == "semantic_ratio_denominator_attrition"

    good_ratio_sql = (
        "WITH ret AS (SELECT o.store_id, SUM(r.net) AS rn FROM sales.returns r JOIN sales.invoices i ON i.id = r.invoice_id "
        "JOIN sales.orders o ON o.id = i.order_id GROUP BY o.store_id), "
        "sl AS (SELECT store_id, SUM(net_sales) AS ns FROM dashboard_cache.daily_retail GROUP BY store_id) "
        "SELECT s.name, ROUND(COALESCE(ret.rn, 0) * 100.0 / NULLIF(sl.ns + COALESCE(ret.rn, 0), 0), 2) "
        "FROM master.stores s JOIN sl ON sl.store_id = s.id LEFT JOIN ret ON ret.store_id = s.id"
    )
    assert validate_sql_semantics(good_ratio_sql, "Tỷ lệ trả hàng theo cửa hàng", cat, fk_graph=fk).valid

    # 2. Post-execution sanity checks catch all 3 anomaly modes deterministically
    degen_sql = "SELECT COUNT(*) AS category_count, STRING_AGG(name, ', ') AS categories FROM master.categories GROUP BY name"
    degen_rows = [{"category_count": 1, "categories": f"Cat {i}"} for i in range(6)]
    assert (
        validate_execution_sanity(degen_sql, "Danh sách ngành hàng", degen_rows, ["category_count", "categories"], cat).error_category
        == "execution_degenerate_count"
    )
    assert (
        validate_execution_sanity(
            degen_sql,
            "Hệ thống hiện đang kinh doanh bao nhiêu ngành hàng?",
            degen_rows,
            ["category_count", "categories"],
            cat,
        ).error_category
        == "execution_scalar_count_grouped"
    )

    dup_sql = (
        "SELECT p.name AS product, dp.sold_units FROM dashboard_cache.daily_products dp "
        "JOIN master.products p ON p.id = dp.product_id"
    )
    dup_rows = [{"product": "Gạo ST25", "sold_units": 10}, {"product": "Gạo ST25", "sold_units": 12}]
    assert (
        validate_execution_sanity(
            dup_sql,
            "Tìm các sản phẩm có doanh thu vượt mức bình quân",
            dup_rows,
            ["product", "sold_units"],
            cat,
        ).error_category
        == "execution_unaggregated_duplicate_entities"
    )

    # 3. Live PostgreSQL zero-false-positive sweep across all 370 gold queries (when twin DB is available)
    exe = ReadOnlyExecutor()
    probe = exe.execute_sql("SELECT COUNT(*) AS c FROM master.categories")
    if probe.ok:
        for split in ("train", "val", "test"):
            for ex in load_vn_retailsql(ROOT / "benchmarks" / "vn_retailsql" / f"{split}.json"):
                if ex.expected_action != "execute_sql" or not ex.gold_sql:
                    continue
                ar = validate_sql_ast(ex.gold_sql, cat, enforce_limit=False)
                assert ar.valid, f"Gold AST invalid {split}/{ex.question_id}: {ar.error_message}"
                assert validate_sql_semantics(ar.normalized_sql or ex.gold_sql, ex.question_vi, cat, fk_graph=fk).valid, (
                    f"Gold semantic FP {split}/{ex.question_id}"
                )
                gres = exe.execute_sql(ex.gold_sql)
                assert gres.ok
                sres = validate_execution_sanity(ex.gold_sql, ex.question_vi, gres.rows, gres.columns, cat)
                assert sres.valid, f"Gold execution sanity FP {split}/{ex.question_id}: [{sres.error_category}] {sres.error_message}"

    # 4. Pipeline execution_sanity_repair loop fixes grouped scalar count on 1st bounded retry
    class _FakeSanityExec:
        def explain_sql(self, sql: str) -> ExplainResult:
            return ExplainResult(ok=True)

        def execute_sql(self, sql: str) -> ExecutionResult:
            if "GROUP BY" in sql.upper():
                rows = [{"category_count": 1, "name": f"C{i}"} for i in range(6)]
                return ExecutionResult(ok=True, columns=["category_count", "name"], rows=rows, row_count=6)
            return ExecutionResult(ok=True, columns=["category_count"], rows=[{"category_count": 6}], row_count=1)

    train_ex = load_vn_retailsql(ROOT / "benchmarks" / "vn_retailsql" / "train.json")
    mock = MockLLMClient(
        [
            json.dumps({"sql": "SELECT COUNT(*) AS category_count, name FROM master.categories GROUP BY name"}),
            json.dumps({"sql": "SELECT COUNT(*) AS category_count FROM master.categories"}),
        ]
    )
    pipe = Text2SQLPipeline(cat, fk, gl, mock, _FakeSanityExec(), train_examples=train_ex)
    res = pipe.run(
        "Hệ thống hiện đang kinh doanh bao nhiêu ngành hàng?",
        config=get_ablation_config("B5_PLUS"),
        execute=True,
    )
    assert res.sql is not None and "GROUP BY" not in res.sql.upper()
    assert len(res.rows) == 1
    assert res.repair_attempts >= 1
    assert any(t.get("stage") == "execution_sanity_repair" and t.get("ok") for t in res.repair_trace)


def test_subtable_business_ex_metric() -> None:
    from vn_text2sql.evaluator import compute_execution_match, compute_subtable_execution_match

    gold = [
        {"channel": "POS", "period_1": 100.0, "period_2": 120.0},
        {"channel": "ONLINE", "period_1": 50.0, "period_2": 60.0},
    ]
    with_pct = [
        {"channel": "ONLINE", "pct_change": 20.0, "period_1": 50.0, "period_2": 60.0},
        {"channel": "POS", "pct_change": 20.0, "period_1": 100.0, "period_2": 120.0},
    ]
    too_many_extra = [
        {"c1": "x", "c2": "y", "c3": "z", "channel": "ONLINE", "period_1": 50.0, "period_2": 60.0},
        {"c1": "x2", "c2": "y2", "c3": "z2", "channel": "POS", "period_1": 100.0, "period_2": 120.0},
    ]
    missing_col = [
        {"channel": "ONLINE", "period_2": 60.0},
        {"channel": "POS", "period_2": 120.0},
    ]
    wrong_num = [
        {"channel": "ONLINE", "pct_change": 20.0, "period_1": 50.0, "period_2": 999.0},
        {"channel": "POS", "pct_change": 20.0, "period_1": 100.0, "period_2": 120.0},
    ]

    assert compute_execution_match(with_pct, gold, ordered=False, column_order_invariant=True) is False
    assert compute_subtable_execution_match(with_pct, gold, ordered=False, max_extra_cols=2) is True
    assert compute_subtable_execution_match(too_many_extra, gold, ordered=False, max_extra_cols=2) is False
    assert compute_subtable_execution_match(missing_col, gold, ordered=False, max_extra_cols=2) is False
    assert compute_subtable_execution_match(wrong_num, gold, ordered=False, max_extra_cols=2) is False


def test_exact_mcnemar_precision_never_underflows_to_zero() -> None:
    from vn_text2sql.evaluator import exact_mcnemar_test

    res_33_0 = exact_mcnemar_test([False] * 33, [True] * 33)
    assert res_33_0["discordant_pairs"] == 33
    assert 0.0 < res_33_0["p_value"] < 1e-9
    assert abs(res_33_0["p_value"] - (2.0 * (0.5 ** 33))) < 1e-16

    res_13_4 = exact_mcnemar_test([True] * 4 + [False] * 13, [False] * 4 + [True] * 13)
    assert res_13_4["a_only_pass"] == 4
    assert res_13_4["b_only_pass"] == 13
    assert abs(res_13_4["p_value"] - 0.049041748) < 1e-7


def test_val_driven_steiner_monetary_and_semantic_subrules() -> None:
    from vn_text2sql.ast_guard import validate_sql_semantics
    from vn_text2sql.config import METADATA_DIR
    from vn_text2sql.retriever import EntityValueLinker

    cat = SchemaCatalog.from_json(METADATA_DIR / "schema_catalog.json")
    fk = ForeignKeyGraph.from_json(METADATA_DIR / "fk_graph.json")
    gl = BusinessGlossary.from_json(METADATA_DIR / "business_glossary.json")

    # 1. Steiner bridge pulls sales.invoice_items for returns + products query
    ret = HybridSchemaRetriever(cat, fk, gl).retrieve(
        "Top 5 sản phẩm có giá trị hàng trả lại cao nhất trong tháng 10/2026.",
        top_k=10,
        use_fk_graph=True,
        use_glossary=True,
        use_value_linking=True,
    )
    assert "sales.invoice_items" in ret.tables, f"Expected sales.invoice_items Steiner bridge in {ret.tables}"

    # 2. VND monetary normalization hint
    hints, _ = EntityValueLinker().link("Sản phẩm có doanh thu vượt 1000 triệu đồng và cửa hàng dưới 11 tỷ?", catalog=cat)
    assert any("1000000000" in h for h in hints), hints
    assert any("11000000000" in h for h in hints), hints

    # 3. Rule 1d wrong quarter start date
    r1d = validate_sql_semantics(
        "SELECT SUM(net_sales) FROM dashboard_cache.daily_retail WHERE day >= DATE '2026-04-01' AND day < DATE '2026-07-01'",
        "Doanh thu thuần quý 3/2026 là bao nhiêu?",
        cat,
        fk_graph=fk,
    )
    assert not r1d.valid and r1d.error_category == "semantic_wrong_quarter_range"

    # 4. Rule 3b currency magnitude & hallucinated filter & Rule 9 & Rule 14b
    r3_mag = validate_sql_semantics(
        "SELECT s.name, SUM(d.net_sales) FROM dashboard_cache.daily_retail d JOIN master.stores s ON s.id = d.store_id GROUP BY s.id, s.name HAVING SUM(d.net_sales) < 1200000000",
        "Những cửa hàng nào đạt doanh thu thuần dưới 12 tỷ đồng?",
        cat,
        fk_graph=fk,
    )
    assert not r3_mag.valid and r3_mag.error_category == "semantic_vn_currency_magnitude"

    r3_hal = validate_sql_semantics(
        "SELECT COUNT(*) FROM sales.orders WHERE channel = 'ONLINE'",
        "Tổng số đơn phát sinh của toàn chuỗi là bao nhiêu?",
        cat,
        fk_graph=fk,
    )
    assert not r3_hal.valid and r3_hal.error_category == "semantic_hallucinated_filter"

    # Multi-turn history mentioning ONLINE keeps it valid
    r3_mt = validate_sql_semantics(
        "SELECT COUNT(*) FROM sales.orders o JOIN simulation.events e ON e.id = o.id WHERE o.channel = 'ONLINE' AND e.occurred_at >= DATE '2026-11-01' AND e.occurred_at < DATE '2026-12-01'",
        "Thế còn riêng tháng 11/2026?",
        cat,
        fk_graph=fk,
        history_questions=["Tổng số đơn hàng kênh ONLINE tháng 10/2026?"],
    )
    assert r3_mt.valid

    r9 = validate_sql_semantics(
        "SELECT SUM(units) FROM dashboard_cache.daily_products",
        "Tổng số lượng bán của sản phẩm là bao nhiêu?",
        cat,
        fk_graph=fk,
    )
    assert not r9.valid and r9.error_category == "semantic_net_units_col"

    r14b = validate_sql_semantics(
        "SELECT EXTRACT(MONTH FROM day) AS month, SUM(net_sales) FROM dashboard_cache.daily_retail GROUP BY 1",
        "Doanh thu thuần theo từng tháng năm 2026.",
        cat,
        fk_graph=fk,
    )
    assert not r14b.valid and r14b.error_category == "semantic_extract_instead_of_datetrunc"





