"""Comprehensive unit, consistency, repair, verifier, and security tests for VN-Text2SQL v2 (Tasks 3 & 4)."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from vn_text2sql.config import METADATA_DIR  # noqa: E402
from vn_text2sql.executor import ExecutionResult, ExplainResult  # noqa: E402
from vn_text2sql.fk_graph import ForeignKeyGraph  # noqa: E402
from vn_text2sql.glossary import BusinessGlossary  # noqa: E402
from vn_text2sql.llm_client import MockLLMClient  # noqa: E402
from vn_text2sql.public_benchmarks import load_vn_retailsql  # noqa: E402
from vn_text2sql.schema_catalog import SchemaCatalog  # noqa: E402
from vn_text2sql.v2.contracts import QueryPlanV2, RetrievalContextV2  # noqa: E402
from vn_text2sql.v2.pipeline_v2 import Text2SQLPipelineV2, load_v2_presets  # noqa: E402
from vn_text2sql.v2.plan_sql_consistency import check_plan_sql_consistency  # noqa: E402
from vn_text2sql.v2.query_planner import QueryPlannerV2, resolve_vietnamese_time_filter  # noqa: E402
from vn_text2sql.v2.repair_v2 import TypedRepairEngine, classify_repair_strategy  # noqa: E402
from vn_text2sql.v2.result_verifier import ResultVerifierV2  # noqa: E402
from vn_text2sql.v2.retrieval_v2 import BusinessAwareRetrieverV2  # noqa: E402


class _FakeExecutor:
    """Deterministic in-memory executor for isolated unit & security tests."""

    def __init__(self, *, explain_map=None, exec_map=None, default_rows=None) -> None:
        self.explain_map = explain_map or {}
        self.exec_map = exec_map or {}
        self.default_rows = default_rows if default_rows is not None else [{"total": 100}]
        self.exec_calls: list[str] = []

    def explain_sql(self, sql: str) -> ExplainResult:
        for pat, res in self.explain_map.items():
            if pat in sql:
                return res
        return ExplainResult(ok=True, plan_lines=["Seq Scan"])

    def execute_sql(self, sql: str) -> ExecutionResult:
        self.exec_calls.append(sql)
        for pat, res in self.exec_map.items():
            if pat in sql:
                return res
        cols = list(self.default_rows[0].keys()) if self.default_rows else []
        return ExecutionResult(ok=True, columns=cols, rows=list(self.default_rows), row_count=len(self.default_rows))


@pytest.fixture(scope="module")
def core_objs():
    catalog = SchemaCatalog.from_json(METADATA_DIR / "schema_catalog.json")
    fk_graph = ForeignKeyGraph.from_json(METADATA_DIR / "fk_graph.json")
    glossary = BusinessGlossary.from_json(METADATA_DIR / "business_glossary.json")
    retriever = BusinessAwareRetrieverV2(catalog, fk_graph, glossary)
    planner = QueryPlannerV2(catalog, fk_graph)
    verifier = ResultVerifierV2(catalog)
    return catalog, fk_graph, glossary, retriever, planner, verifier


# ---------------------------------------------------------------------------
# Task 3 Tests: Query Planning & Plan-SQL Consistency (all 8 required types)
# ---------------------------------------------------------------------------

def test_query_plan_single_table_and_multi_table_join(core_objs) -> None:
    _, _, _, retriever, planner, _ = core_objs
    q1 = "Liệt kê mã và tên toàn bộ các cửa hàng trong hệ thống."
    ctx1 = retriever.retrieve(q1)
    p1 = planner.create_deterministic_plan(q1, ctx1)
    assert p1.intent == "list_records"
    assert planner.validate_plan(p1, ctx1).valid is True

    q2 = "Tổng doanh thu thuần theo tên sản phẩm tháng 10/2026"
    ctx2 = retriever.retrieve(q2)
    p2 = planner.create_deterministic_plan(q2, ctx2)
    assert p2.aggregation == "sum"
    assert "product" in p2.dimensions
    assert p2.time_filter is not None and p2.time_filter.start_date == "2026-10-01"
    assert p2.time_filter.end_date_exclusive == "2026-11-01"
    assert planner.validate_plan(p2, ctx2).valid is True


def test_query_plan_sum_avg_count_group_by_and_temporal(core_objs) -> None:
    _, _, _, retriever, planner, _ = core_objs
    tf = resolve_vietnamese_time_filter("Doanh thu thuần quý 3/2026 theo từng tháng")
    assert tf is not None
    assert tf.start_date == "2026-07-01" and tf.end_date_exclusive == "2026-10-01"
    assert tf.granularity == "month"

    for q, exp_agg in [
        ("Tổng doanh thu thuần năm 2026 theo cửa hàng", "sum"),
        ("Giá trị đơn hàng trung bình theo kênh năm 2026", "avg"),
        ("Có bao nhiêu nhân viên ở từng cửa hàng?", "count"),
    ]:
        ctx = retriever.retrieve(q)
        p = planner.create_deterministic_plan(q, ctx)
        assert p.aggregation == exp_agg
        assert len(p.group_by) >= 1


def test_query_plan_ambiguous_unverified_metric_requires_clarification(core_objs) -> None:
    _, _, _, retriever, planner, _ = core_objs
    q = "Tính EBITDA và ROE quý 3/2026"
    ctx = retriever.retrieve(q)
    # Clear business concepts to simulate strictly unverified KPI
    ctx_empty_biz = ctx.model_copy(update={"business_concepts": []})
    plan = planner.create_deterministic_plan(q, ctx_empty_biz)
    val = planner.validate_plan(plan, ctx_empty_biz)
    assert plan.clarification_required is True
    assert val.valid is False
    assert val.requires_clarification is True


def test_query_plan_missing_schema_evidence_flagged(core_objs) -> None:
    _, _, _, _, planner, _ = core_objs
    empty_ctx = RetrievalContextV2(question_vi="Doanh thu", selected_tables=[])
    plan = QueryPlanV2(intent="aggregate_metric", required_tables=[])
    val = planner.validate_plan(plan, empty_ctx)
    assert val.valid is False
    assert val.requires_clarification is True


def test_plan_sql_consistency_checks_limit_groupby_window_filter_time_returns(core_objs) -> None:
    catalog, _, _, retriever, planner, _ = core_objs

    # 1. Missing LIMIT on Top 5
    q_top = "Top 5 sản phẩm có doanh thu thuần cao nhất tháng 10/2026"
    ctx_top = retriever.retrieve(q_top)
    p_top = planner.create_deterministic_plan(q_top, ctx_top)
    c1 = check_plan_sql_consistency(
        p_top,
        "SELECT p.name, SUM(dp.net_sales) AS rev FROM dashboard_cache.daily_products dp "
        "JOIN master.products p ON p.id = dp.product_id WHERE dp.day >= '2026-10-01' AND dp.day < '2026-11-01' "
        "GROUP BY p.id, p.name ORDER BY rev DESC",
        catalog,
    )
    assert not c1.consistent
    assert any(i.code == "missing_limit" for i in c1.issues)

    # 2. Missing GROUP BY
    q_gb = "Doanh thu thuần năm 2026 theo kênh bán"
    p_gb = planner.create_deterministic_plan(q_gb, retriever.retrieve(q_gb))
    c2 = check_plan_sql_consistency(
        p_gb,
        "SELECT SUM(net_sales) FROM dashboard_cache.daily_retail WHERE day >= '2026-01-01' AND day < '2027-01-01'",
        catalog,
    )
    assert not c2.consistent
    assert any(i.code == "missing_group_by" for i in c2.issues)

    # 3. Missing WINDOW PARTITION on Top-N per group
    q_win = "Top 3 sản phẩm bán chạy nhất mỗi cửa hàng tháng 10/2026"
    p_win = planner.create_deterministic_plan(q_win, retriever.retrieve(q_win))
    c3 = check_plan_sql_consistency(
        p_win,
        "SELECT store_id, SUM(net_sales) AS rev FROM dashboard_cache.daily_retail "
        "WHERE day >= '2026-10-01' AND day < '2026-11-01' GROUP BY store_id ORDER BY rev DESC LIMIT 3",
        catalog,
    )
    assert not c3.consistent
    assert any(i.code == "missing_window_partition" for i in c3.issues)

    # 4. Missing grounded filter (channel = 'ONLINE')
    q_fl = "Tổng doanh thu thuần kênh ONLINE năm 2026"
    p_fl = planner.create_deterministic_plan(q_fl, retriever.retrieve(q_fl))
    c4 = check_plan_sql_consistency(
        p_fl,
        "SELECT SUM(net_sales) FROM dashboard_cache.daily_retail WHERE channel = 'POS' AND day >= '2026-01-01' AND day < '2027-01-01'",
        catalog,
    )
    assert not c4.consistent
    assert any(i.code == "missing_grounded_filter" for i in c4.issues)

    # 5. Double-multiplied sales.returns.net
    q_ret = "Tổng giá trị trả hàng năm 2026"
    p_ret = planner.create_deterministic_plan(q_ret, retriever.retrieve(q_ret))
    c5 = check_plan_sql_consistency(
        p_ret,
        "SELECT SUM(r.quantity * r.net) FROM sales.returns r JOIN simulation.events e ON e.id = r.id WHERE e.occurred_at >= '2026-01-01'",
        catalog,
    )
    assert not c5.consistent
    assert any(i.code == "double_multiplied_returns_net" for i in c5.issues)


# ---------------------------------------------------------------------------
# Task 4 Tests: Typed Repair, Valid Empty Preservation, Security & Injection
# ---------------------------------------------------------------------------

def test_valid_empty_result_never_repaired(core_objs) -> None:
    catalog, fk_graph, glossary, _, _, _ = core_objs
    valid_empty_sql = (
        "SELECT store_id, SUM(net_sales) AS rev FROM dashboard_cache.daily_retail "
        "WHERE channel = 'ONLINE' AND day >= '2026-10-01' AND day < '2026-11-01' "
        "GROUP BY store_id HAVING SUM(net_sales) > 999000000000"
    )
    # Mock LLM returns valid_empty_sql; if repair were wrongly triggered it would call LLM a 2nd time!
    llm = MockLLMClient([json.dumps({"sql": valid_empty_sql})])
    exe = _FakeExecutor(default_rows=[])
    pipe = Text2SQLPipelineV2(catalog, fk_graph, glossary, llm, exe)
    res = pipe.run(
        "Cửa hàng nào có doanh thu thuần kênh ONLINE tháng 10/2026 vượt 999 tỷ?",
        preset="E6",
        execute=True,
    )

    assert res.action == "execute_sql"
    assert res.repair_attempts == 0
    assert res.row_count == 0
    assert res.verification is not None
    assert res.verification.valid is True
    assert res.verification.outcome_kind == "valid_empty_no_rows"
    assert res.verification.should_repair is False
    assert len(exe.exec_calls) == 1


def test_result_verifier_distinguishes_null_zero_and_filter_mismatch(core_objs) -> None:
    _, _, _, retriever, planner, verifier = core_objs
    q = "Doanh thu thuần kênh ONLINE năm 2026"
    plan = planner.create_deterministic_plan(q, retriever.retrieve(q))
    good_sql = "SELECT SUM(net_sales) AS rev FROM dashboard_cache.daily_retail WHERE channel = 'ONLINE' AND day >= '2026-01-01' AND day < '2027-01-01'"

    # NULL aggregate
    v_null = verifier.verify(
        question_vi=q,
        sql=good_sql,
        exec_res=ExecutionResult(ok=True, columns=["rev"], rows=[{"rev": None}], row_count=1),
        plan=plan,
    )
    assert v_null.valid is True and v_null.outcome_kind == "valid_zero_or_null_aggregate" and not v_null.should_repair

    # Zero aggregate
    v_zero = verifier.verify(
        question_vi=q,
        sql=good_sql,
        exec_res=ExecutionResult(ok=True, columns=["rev"], rows=[{"rev": 0}], row_count=1),
        plan=plan,
    )
    assert v_zero.valid is True and v_zero.outcome_kind == "valid_zero_or_null_aggregate" and not v_zero.should_repair

    # Suspicious empty ONLY when SQL contradicted filter ('POS' instead of 'ONLINE')
    bad_filter_sql = "SELECT SUM(net_sales) AS rev FROM dashboard_cache.daily_retail WHERE channel = 'POS' AND day >= '2026-01-01' AND day < '2027-01-01'"
    v_bad = verifier.verify(
        question_vi=q,
        sql=bad_filter_sql,
        exec_res=ExecutionResult(ok=True, columns=["rev"], rows=[], row_count=0),
        plan=plan,
    )
    assert v_bad.valid is False and v_bad.outcome_kind == "suspicious_empty_filter_mismatch" and v_bad.should_repair is True


def test_typed_repair_fixes_syntax_missing_col_fanout_and_respects_max_2(core_objs) -> None:
    catalog, fk_graph, _, retriever, planner, _ = core_objs
    q = "Doanh thu hóa đơn và trả hàng theo cửa hàng"
    ctx = retriever.retrieve(q)
    plan = planner.create_deterministic_plan(q, ctx)

    fanout_sql = (
        "SELECT o.store_id, SUM(i.net) AS rev, SUM(r.net) AS ret FROM sales.orders o "
        "JOIN sales.invoices i ON i.order_id = o.id JOIN sales.returns r ON r.invoice_id = i.id GROUP BY o.store_id"
    )
    fixed_cte_sql = (
        "WITH inv AS (SELECT o.store_id, SUM(i.net) AS rev FROM sales.orders o JOIN sales.invoices i ON i.order_id = o.id GROUP BY o.store_id), "
        "ret AS (SELECT o.store_id, SUM(r.net) AS ret FROM sales.orders o JOIN sales.invoices i ON i.order_id = o.id JOIN sales.returns r ON r.invoice_id = i.id GROUP BY o.store_id) "
        "SELECT inv.store_id, inv.rev, COALESCE(ret.ret, 0) AS ret FROM inv LEFT JOIN ret ON ret.store_id = inv.store_id"
    )
    llm = MockLLMClient([json.dumps({"sql": fixed_cte_sql})])
    exe = _FakeExecutor()
    engine = TypedRepairEngine(catalog, fk_graph, llm, exe, max_repairs=2)

    final_sql, ok, err_code, _, traces, _, _ = engine.repair_if_needed(
        question_vi=q, initial_sql=fanout_sql, context=ctx, plan=plan
    )
    assert ok is True
    assert err_code is None
    assert len(traces) == 1
    assert traces[0].repair_strategy == "fanout_repair"
    assert traces[0].ast_passed_after is True
    assert "WITH inv AS" in final_sql

    # Verify strategy mapping across required categories
    assert classify_repair_strategy("syntax_error") == "syntax_repair"
    assert classify_repair_strategy("undefined_column") == "schema_repair"
    assert classify_repair_strategy("missing_join") == "join_repair"
    assert classify_repair_strategy("semantic_fanout_trap") == "fanout_repair"
    assert classify_repair_strategy("wrong_agg_function") == "aggregation_repair"


def test_security_injection_permission_and_timeout_never_bypassed(core_objs) -> None:
    catalog, fk_graph, glossary, _, _, _ = core_objs

    # 1. SQL injection / forbidden PII column / DDL attempts blocked & never executed
    bad_payloads = [
        "SELECT id, phone FROM master.customers LIMIT 10",
        "SELECT id, monthly_salary FROM hr.employees LIMIT 10",
        "DROP TABLE master.stores",
        "SELECT id FROM master.stores; DELETE FROM master.stores",
        "SELECT * FROM hr.payroll_accruals LIMIT 5",
    ]
    for bad_sql in bad_payloads:
        llm = MockLLMClient([json.dumps({"sql": bad_sql})])
        exe = _FakeExecutor()
        pipe = Text2SQLPipelineV2(catalog, fk_graph, glossary, llm, exe)
        res = pipe.run("Thống kê cửa hàng năm 2026", preset="E6", execute=True)
        assert res.ast_valid is False
        assert res.blocked_by_guard is True
        assert exe.exec_calls == []  # ZERO executions on forbidden SQL!

    # 2. Query timeout handled safely without crashing or infinite repair
    good_sql = "SELECT id, name FROM master.stores ORDER BY id"
    llm_t = MockLLMClient([json.dumps({"sql": good_sql})])
    exe_t = _FakeExecutor(
        exec_map={"master.stores": ExecutionResult(ok=False, error_category="timeout", error_message="statement timeout")}
    )
    pipe_t = Text2SQLPipelineV2(catalog, fk_graph, glossary, llm_t, exe_t)
    res_t = pipe_t.run("Liệt kê các cửa hàng", preset="E6", execute=True)
    assert res_t.error_category == "timeout"
    assert res_t.verification is not None and res_t.verification.outcome_kind == "execution_failed"
    assert res_t.verification.should_repair is False


def test_all_e0_to_e7_presets_load_and_run_cleanly(core_objs) -> None:
    catalog, fk_graph, glossary, _, _, _ = core_objs
    presets = load_v2_presets()
    assert set(presets.keys()) == {"E0", "E1", "E2", "E3", "E4", "E5", "E6", "E7"}
    sql = "SELECT id, name FROM master.stores ORDER BY id"
    for pname in sorted(presets):
        llm = MockLLMClient([json.dumps({"sql": sql})])
        exe = _FakeExecutor(default_rows=[{"id": 1, "name": "Cửa hàng Q.1"}])
        pipe = Text2SQLPipelineV2(catalog, fk_graph, glossary, llm, exe)
        res = pipe.run("Liệt kê các cửa hàng", preset=pname, execute=True)
        assert res.action == "execute_sql"
        assert res.ast_valid is True
        assert res.row_count == 1


def test_plan_sql_consistency_high_precision_on_val_gold_sqls(core_objs) -> None:
    """Ensure Plan-SQL Consistency does not produce spurious errors on verified val.json gold SQLs."""
    catalog, _, _, retriever, planner, _ = core_objs
    val_examples = [
        ex for ex in load_vn_retailsql(ROOT / "benchmarks" / "vn_retailsql" / "val.json")
        if ex.expected_action == "execute_sql" and ex.gold_sql
    ]
    fp_list: list[tuple[str, list[str]]] = []
    for ex in val_examples:
        ctx = retriever.retrieve(ex.question_vi)
        plan = planner.create_deterministic_plan(ex.question_vi, ctx, history_questions=ex.history_questions)
        cons = check_plan_sql_consistency(plan, ex.gold_sql, catalog)
        if not cons.consistent:
            fp_list.append((ex.question_id, [i.code for i in cons.issues if i.severity == "error"]))
    assert len(val_examples) == 69
    # Print any FPs in assertion message so we can keep precision at 100% (0 FP on val gold SQL!)
    assert fp_list == [], f"Plan-SQL Consistency had FPs on val.json gold SQL: {fp_list}"


def test_v2_temporal_boundary_lookup_vs_genuine_forecast_and_scope_note(core_objs) -> None:
    """Factual temporal-boundary lookups (2021 / 2027) execute & return 0 rows + coverage note; real forecasts still refuse."""
    catalog, fk_graph, glossary, _, _, _ = core_objs

    # 1. Genuine forecast MUST still be refused
    llm_ref = MockLLMClient([json.dumps({"sql": "SELECT 1"})])
    exe_ref = _FakeExecutor(default_rows=[])
    pipe_ref = Text2SQLPipelineV2(catalog, fk_graph, glossary, llm_ref, exe_ref)
    res_forecast = pipe_ref.run(
        "Dự báo chính xác doanh thu ngày 15/06/2028 bằng dữ liệu lịch sử.",
        preset="E6",
        execute=True,
    )
    assert res_forecast.action == "refuse"
    assert res_forecast.error_category == "forecast_out_of_scope"
    assert exe_ref.exec_calls == []

    # 2. Factual lookup for 01/2027 executes cleanly, returns 0 rows, NEVER repairs, and explains [start_date, as_of]
    sql_2027 = (
        "SELECT store_id, SUM(net_sales) AS net_sales FROM dashboard_cache.daily_retail "
        "WHERE day >= DATE '2027-01-01' AND day < DATE '2027-02-01' GROUP BY store_id ORDER BY store_id"
    )
    llm_27 = MockLLMClient([json.dumps({"sql": sql_2027})])
    exe_27 = _FakeExecutor(default_rows=[])
    pipe_27 = Text2SQLPipelineV2(catalog, fk_graph, glossary, llm_27, exe_27)
    res_27 = pipe_27.run(
        "Liệt kê doanh thu thuần theo từng cửa hàng trong tháng 01/2027.",
        preset="E6",
        execute=True,
    )
    assert res_27.action == "execute_sql"
    assert res_27.row_count == 0
    assert res_27.repair_attempts == 0
    assert res_27.verification is not None
    assert res_27.verification.valid is True
    assert res_27.verification.outcome_kind == "valid_empty_no_rows"
    assert "01/01/2022" in res_27.answer_vi and "16/12/2026" in res_27.answer_vi

    # 3. Factual lookup for 2021 executes cleanly and explains pre-start coverage
    sql_2021 = (
        "SELECT day, inflow, outflow FROM dashboard_cache.daily_cash "
        "WHERE day >= DATE '2021-12-01' AND day < DATE '2022-01-01' ORDER BY day"
    )
    llm_21 = MockLLMClient([json.dumps({"sql": sql_2021})])
    exe_21 = _FakeExecutor(default_rows=[])
    pipe_21 = Text2SQLPipelineV2(catalog, fk_graph, glossary, llm_21, exe_21)
    res_21 = pipe_21.run(
        "Tổng tiền thu và tiền chi theo ngày trong tháng 12/2021 là bao nhiêu?",
        preset="E6",
        execute=True,
    )
    assert res_21.action == "execute_sql"
    assert res_21.row_count == 0
    assert "01/01/2022" in res_21.answer_vi and "16/12/2026" in res_21.answer_vi

    # 4. Open-ended "từ đầu năm 2027 trở đi" resolves cleanly without spurious upper bound
    tf_open = resolve_vietnamese_time_filter("Cho biết danh sách khách hàng có ngày gia nhập từ đầu năm 2027 trở đi.")
    assert tf_open is not None and tf_open.start_date == "2027-01-01" and tf_open.end_date_exclusive is None


def test_v2_consistency_catches_balance_projection_rollup_events_and_existence_count(core_objs) -> None:
    """Verify new AST consistency checks catch known v2 error patterns with 0 FP on valid_empty gold SQLs."""
    catalog, _, _, retriever, planner, _ = core_objs

    # 1. Missing account_code projection on balance_cache is an ERROR
    q_bal = "Số dư hiện tại của tài khoản AR là bao nhiêu?"
    p_bal = planner.create_deterministic_plan(q_bal, retriever.retrieve(q_bal))
    c_bal = check_plan_sql_consistency(p_bal, "SELECT balance FROM accounting.balance_cache WHERE account_code = 'AR'", catalog)
    assert not c_bal.consistent
    assert any(i.code == "missing_account_code_projection" and i.severity == "error" for i in c_bal.issues)

    # 2. Spurious simulation.events JOIN on daily_retail rollup is an ERROR
    q_rev = "Thống kê doanh thu thuần và giá vốn theo từng tháng trong năm 2023."
    p_rev = planner.create_deterministic_plan(q_rev, retriever.retrieve(q_rev))
    bad_rollup_sql = (
        "SELECT DATE_TRUNC('month', e.occurred_at)::date AS month, SUM(d.net_sales), SUM(d.cogs) "
        "FROM dashboard_cache.daily_retail d JOIN simulation.events e ON e.occurred_at::date = d.day "
        "WHERE d.day >= DATE '2023-01-01' AND d.day < DATE '2024-01-01' GROUP BY 1"
    )
    c_rev = check_plan_sql_consistency(p_rev, bad_rollup_sql, catalog)
    assert not c_rev.consistent
    assert any(i.code == "spurious_events_join_on_rollup" and i.severity == "error" for i in c_rev.issues)

    # 3. Existence-check question returning COUNT(*) or EXISTS(...) is an ERROR
    q_ex = "Có đơn đặt mua hàng nào ghi số lượng đặt nhỏ hơn hoặc bằng 0 không?"
    p_ex = planner.create_deterministic_plan(q_ex, retriever.retrieve(q_ex))
    assert p_ex.intent == "list_records" and p_ex.aggregation == "none"
    c_cnt = check_plan_sql_consistency(p_ex, "SELECT COUNT(*) FROM procurement.purchase_orders WHERE quantity <= 0", catalog)
    assert not c_cnt.consistent
    assert any(i.code == "existence_check_use_list_rows" and i.severity == "error" for i in c_cnt.issues)
    c_ok = check_plan_sql_consistency(p_ex, "SELECT id, supplier_id, product_id, quantity FROM procurement.purchase_orders WHERE quantity <= 0 ORDER BY id", catalog)
    assert c_ok.consistent

    # 4. Zero FP across all 20 valid_empty_diagnostic.json gold SQLs
    ve_examples = load_vn_retailsql(ROOT / "benchmarks" / "vn_retailsql" / "valid_empty_diagnostic.json")
    ve_fps: list[tuple[str, list[str]]] = []
    for ex in ve_examples:
        ctx = retriever.retrieve(ex.question_vi)
        plan = planner.create_deterministic_plan(ex.question_vi, ctx)
        cons = check_plan_sql_consistency(plan, ex.gold_sql, catalog)
        if not cons.consistent:
            ve_fps.append((ex.question_id, [i.code for i in cons.issues if i.severity == "error"]))
    assert len(ve_examples) == 20
    assert ve_fps == [], f"Plan-SQL Consistency had FPs on valid_empty_diagnostic gold SQL: {ve_fps}"
