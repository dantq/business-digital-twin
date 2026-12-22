"""Unit and 0-FP audit tests for VN-Text2SQL v2 Business-Aware Hybrid RAG and Fan-Out Guard (Task 2)."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from vn_text2sql.config import METADATA_DIR  # noqa: E402
from vn_text2sql.fk_graph import ForeignKeyGraph  # noqa: E402
from vn_text2sql.glossary import BusinessGlossary  # noqa: E402
from vn_text2sql.public_benchmarks import load_vn_retailsql  # noqa: E402
from vn_text2sql.schema_catalog import SchemaCatalog  # noqa: E402
from vn_text2sql.v2.contracts import BusinessConceptV2, RetrievalV2Config  # noqa: E402
from vn_text2sql.v2.fanout_guard import detect_fanout_traps  # noqa: E402
from vn_text2sql.v2.knowledge_v2 import BusinessRetrieverV2  # noqa: E402
from vn_text2sql.v2.retrieval_v2 import BusinessAwareRetrieverV2, DEFAULT_RETRIEVAL_V2_CONFIG  # noqa: E402


@pytest.fixture(scope="module")
def v2_components():
    catalog = SchemaCatalog.from_json(METADATA_DIR / "schema_catalog.json")
    fk_graph = ForeignKeyGraph.from_json(METADATA_DIR / "fk_graph.json")
    glossary = BusinessGlossary.from_json(METADATA_DIR / "business_glossary.json")
    retriever = BusinessAwareRetrieverV2(catalog, fk_graph, glossary)
    return catalog, fk_graph, glossary, retriever


# ---------------------------------------------------------------------------
# 1. Business-Aware RAG v2 contract, verified-only & ablation tests
# ---------------------------------------------------------------------------

def test_retrieval_v2_config_loaded_from_file() -> None:
    cfg = RetrievalV2Config.from_file(DEFAULT_RETRIEVAL_V2_CONFIG)
    assert cfg.weights.w_lexical > 0
    assert cfg.budgets.top_k_tables == 10
    assert cfg.ablation_flags.enable_business_knowledge is True


def test_unverified_business_concept_never_injected(v2_components) -> None:
    catalog, _, glossary, _ = v2_components
    fake_unverified = BusinessConceptV2(
        concept_id="unverified_secret_kpi",
        name="Chỉ số tự bịa",
        synonyms=["chi so tu bia"],
        formula="SUM(net_sales) * 999",
        required_tables=["dashboard_cache.daily_retail"],
        source="llm_guess",
        verified=False,
    )
    br = BusinessRetrieverV2(glossary, catalog, extra_concepts=[fake_unverified])
    hits = br.retrieve_concepts("Tính chỉ số tự bịa năm 2026")
    assert all(h.verified is True for h in hits)
    assert all(h.concept_id != "unverified_secret_kpi" for h in hits)


def test_multihop_supplier_invoice_join_and_column_pitfalls(v2_components) -> None:
    _, _, _, retriever = v2_components
    ctx = retriever.retrieve("Tổng giá trị hóa đơn nhà cung cấp theo tên nhà cung cấp năm 2026")
    assert len(ctx.selected_tables) <= 10
    assert "procurement.supplier_invoices" in ctx.selected_tables
    assert any(p.hint_id == "supplier_invoices_multihop_to_suppliers" for p in ctx.column_pitfalls)
    assert all(jp.verified_fk is True for jp in ctx.join_paths)


def test_returns_pitfall_prevents_double_multiplication_hint(v2_components) -> None:
    _, _, _, retriever = v2_components
    ctx = retriever.retrieve("Tổng giá trị hàng trả lại theo sản phẩm tháng 10/2026")
    assert any(p.hint_id == "returns_net_no_double_mul" for p in ctx.column_pitfalls)
    rendered = ctx.render_prompt_block(max_chars=2000)
    assert len(rendered) <= 2000
    assert "SUM(r.net)" in rendered


def test_ablation_flags_toggle_each_component_cleanly(v2_components) -> None:
    _, _, _, retriever = v2_components
    cfg_no_biz = retriever.config.model_copy(
        update={"ablation_flags": retriever.config.ablation_flags.model_copy(update={"enable_business_knowledge": False})}
    )
    ctx_no_biz = retriever.retrieve("Biên lợi nhuận gộp tháng 10/2026", config_override=cfg_no_biz)
    assert ctx_no_biz.business_concepts == []

    cfg_no_val = retriever.config.model_copy(
        update={"ablation_flags": retriever.config.ablation_flags.model_copy(update={"enable_value_linking": False})}
    )
    ctx_no_val = retriever.retrieve("Doanh thu cửa hàng Quận 1 kênh ONLINE", config_override=cfg_no_val)
    assert ctx_no_val.value_candidates == []

    cfg_no_join = retriever.config.model_copy(
        update={"ablation_flags": retriever.config.ablation_flags.model_copy(update={"enable_join_scoring": False})}
    )
    ctx_no_join = retriever.retrieve("Tổng trả hàng theo tên sản phẩm", config_override=cfg_no_join)
    assert ctx_no_join.join_paths == []


# ---------------------------------------------------------------------------
# 2. Fan-Out Guard (QH2 0/5 -> 5/5) + 0/430 False Positives on ALL gold SQL
# ---------------------------------------------------------------------------

def test_fanout_guard_catches_all_5_reltrap2_mutants() -> None:
    audit_path = ROOT / "experiments" / "vn_retailsql" / "ast_mutation_and_security_audit.json"
    audit = json.loads(audit_path.read_text(encoding="utf-8"))
    mutants = audit["b5_mutation_and_fp"]["per_group"]["RelTrap 2 (Fan-out trap)"]["missed"]
    assert len(mutants) == 5

    # Also test full reconstructed SQLs matching the 5 exact parent-child fanout patterns
    full_fanout_sqls = [
        "SELECT o.channel, SUM(i.net) AS rev, SUM(r.net) AS ret FROM sales.orders o JOIN sales.invoices i ON i.order_id = o.id JOIN sales.returns r ON r.invoice_id = i.id GROUP BY o.channel",
        "SELECT po.supplier_id, SUM(po.quantity) AS po_qty, SUM(gr.quantity) AS gr_qty FROM procurement.purchase_orders po JOIN procurement.goods_receipts gr ON gr.po_id = po.id GROUP BY po.supplier_id",
        "SELECT o.store_id, SUM(i.net) AS inv_tot, SUM(r.net) AS ret_amt FROM sales.orders o JOIN sales.invoices i ON i.order_id = o.id JOIN sales.returns r ON r.invoice_id = i.id GROUP BY o.store_id",
        "SELECT o.channel, SUM(i.net) AS sub, SUM(ii.quantity) AS qty FROM sales.orders o JOIN sales.invoices i ON i.order_id = o.id JOIN sales.invoice_items ii ON ii.invoice_id = i.id GROUP BY o.channel",
        "SELECT o.store_id, SUM(i.tax) AS tot_tax, SUM(ii.net) AS line_net FROM sales.orders o JOIN sales.invoices i ON i.order_id = o.id JOIN sales.invoice_items ii ON ii.invoice_id = i.id GROUP BY o.store_id",
    ]
    caught = 0
    for sql in full_fanout_sqls:
        issues = detect_fanout_traps(sql)
        assert len(issues) >= 1, f"Missed fan-out trap: {sql}"
        assert issues[0].code == "semantic_fanout_trap"
        caught += 1
    assert caught == 5


def test_fanout_guard_allows_safe_cte_preaggregation() -> None:
    safe_cte_sql = (
        "WITH inv AS (SELECT o.store_id, SUM(i.net) AS inv_tot FROM sales.orders o "
        "JOIN sales.invoices i ON i.order_id = o.id GROUP BY o.store_id), "
        "ret AS (SELECT o.store_id, SUM(r.net) AS ret_amt FROM sales.orders o "
        "JOIN sales.invoices i ON i.order_id = o.id JOIN sales.returns r ON r.invoice_id = i.id GROUP BY o.store_id) "
        "SELECT inv.store_id, inv.inv_tot, COALESCE(ret.ret_amt, 0) AS ret_amt "
        "FROM inv LEFT JOIN ret ON ret.store_id = inv.store_id"
    )
    assert detect_fanout_traps(safe_cte_sql) == []


def test_fanout_guard_detects_sibling_fanout_trap() -> None:
    sibling_sql = (
        "SELECT i.id, SUM(ii.quantity) AS sold_qty, SUM(r.quantity) AS ret_qty "
        "FROM sales.invoices i "
        "JOIN sales.invoice_items ii ON ii.invoice_id = i.id "
        "JOIN sales.returns r ON r.invoice_id = i.id "
        "GROUP BY i.id"
    )
    issues = detect_fanout_traps(sibling_sql)
    assert any(iss.kind == "sibling_multi_branch_fanout" for iss in issues)


def test_fanout_guard_zero_false_positives_on_all_eval_gold_sqls(v2_components) -> None:
    catalog, _, _, _ = v2_components
    col_to_tbls: dict[str, set[str]] = {}
    for tbl, spec in catalog.tables.items():
        for c in spec.column_names():
            col_to_tbls.setdefault(c.lower(), set()).add(tbl.lower())

    bench_dir = ROOT / "benchmarks" / "vn_retailsql"
    eval_files = [
        bench_dir / "val.json",
        bench_dir / "test.json",
        bench_dir / "holdout_unseen.json",
        bench_dir / "valid_empty_diagnostic.json",
    ]
    eval_checked = 0
    eval_fps: list[tuple[str, str]] = []
    for gf in eval_files:
        for ex in load_vn_retailsql(gf):
            if ex.expected_action != "execute_sql" or not ex.gold_sql:
                continue
            eval_checked += 1
            issues = detect_fanout_traps(ex.gold_sql, column_to_tables=col_to_tbls)
            if issues:
                eval_fps.append((ex.question_id, issues[0].message_vi))

    assert eval_checked == 195
    assert eval_fps == [], f"Fan-out guard produced false positives on eval gold SQL: {eval_fps}"

    # On train.json (235 SQL), verify only VNR_MJ_098 (which genuinely sums po.quantity across 1:N goods_receipts, max_gr_per_po=2) triggers.
    train_flagged: list[str] = []
    train_checked = 0
    for ex in load_vn_retailsql(bench_dir / "train.json"):
        if ex.expected_action != "execute_sql" or not ex.gold_sql:
            continue
        train_checked += 1
        if detect_fanout_traps(ex.gold_sql, column_to_tables=col_to_tbls):
            train_flagged.append(ex.question_id)
    assert train_checked == 235
    assert train_flagged == ["VNR_MJ_098"]
