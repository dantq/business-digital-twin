"""Unit tests for deterministic AST repair fixes and natural-language failure diagnostics."""

from __future__ import annotations

import pytest

from retail_app.ux_presenter import build_failure_explanation
from vn_text2sql.service import VNText2SQLService
from vn_text2sql.v2.repair_v2 import _column_owner_hint, _deterministic_ast_fix


@pytest.fixture(scope="module")
def catalog():
    return VNText2SQLService().catalog


def test_deterministic_ast_fix_disambiguates_joined_id(catalog) -> None:
    bad_sql = (
        "SELECT id, warehouse_id, product_id, quantity, expires_on, p.name AS product "
        "FROM inventory.lots l "
        "JOIN master.products p ON p.id = l.product_id "
        "WHERE quantity > 0 AND expires_on >= CAST('2026-12-16' AS DATE) "
        "AND expires_on <= CAST('2026-12-23' AS DATE) "
        "ORDER BY expires_on ASC, id"
    )
    fixed, reason = _deterministic_ast_fix(
        bad_sql,
        "schema_qualification_error",
        "Cột hoặc bảng không khớp lược đồ: Column 'id' could not be resolved. Line: 1, Col: 9",
        catalog,
    )
    assert fixed is not None
    assert reason == "disambiguate_column:id"
    assert "l.id" in fixed.lower()

    # Also verify TypedRepairEngine.repair_if_needed executes deterministic fix cleanly with 0 LLM calls
    from vn_text2sql.fk_graph import ForeignKeyGraph
    from vn_text2sql.v2.contracts import RetrievalContextV2
    from vn_text2sql.v2.repair_v2 import TypedRepairEngine

    class _NeverCallLLM:
        def generate(self, *args, **kwargs):
            raise AssertionError("LLM should not be called when deterministic AST fix succeeds")

    eng = TypedRepairEngine(
        catalog,
        ForeignKeyGraph.from_catalog(catalog),
        _NeverCallLLM(),  # type: ignore[arg-type]
        executor=None,
        max_repairs=2,
    )
    ctx = RetrievalContextV2(
        question_vi="những sản phẩm liệt kê trên tên là gì",
        selected_tables=["inventory.lots", "master.products"],
    )
    final_sql, ok, err_c, err_m, traces, pt, ct = eng.repair_if_needed(
        question_vi="những sản phẩm liệt kê trên tên là gì",
        initial_sql=bad_sql,
        context=ctx,
        plan=None,
        run_explain=False,
    )
    assert ok is True, f"Expected deterministic repair success, got {err_c}: {err_m}"
    assert "l.id" in final_sql.lower()
    assert len(traces) == 1 and traces[0].attempt == 1 and pt == 0 and ct == 0


def test_deterministic_ast_fix_pins_current_date(catalog) -> None:
    bad_sql = (
        "SELECT id, warehouse_id, product_id, quantity, expires_on "
        "FROM inventory.lots "
        "WHERE quantity > 0 AND expires_on BETWEEN CURRENT_DATE AND CURRENT_DATE + INTERVAL '7 days' "
        "ORDER BY expires_on ASC"
    )
    fixed, reason = _deterministic_ast_fix(
        bad_sql,
        "disallowed_construct",
        "Cấu trúc AST không được phép: currentdate",
        catalog,
    )
    assert fixed is not None
    assert reason == "pin_current_date"
    assert "current_date" not in fixed.lower()
    assert str(catalog.as_of)[:10] in fixed


def test_deterministic_ast_fix_qualifies_unique_allowed_table_and_blocks_pii(catalog) -> None:
    unqual_sql = "SELECT customer_id, joined_on FROM customer_profiles WHERE joined_on >= DATE '2027-01-01'"
    fixed, reason = _deterministic_ast_fix(
        unqual_sql,
        "forbidden_table",
        "Bảng không tồn tại hoặc không được phép truy vấn: customer_profiles",
        catalog,
    )
    assert fixed is not None
    assert reason == "auto_qualify_table"
    assert "master.customer_profiles" in fixed.lower()

    # Forbidden payroll table must NEVER be auto-fixed
    pii_sql = "SELECT employee_id, monthly_salary FROM payroll_accruals LIMIT 5"
    fixed_pii, _ = _deterministic_ast_fix(pii_sql, "forbidden_table", "Bảng không được phép", catalog)
    assert fixed_pii is None


def test_column_owner_hint_reports_ambiguous_column_not_missing(catalog) -> None:
    bad_sql = (
        "SELECT id, p.name FROM inventory.lots l "
        "JOIN master.products p ON p.id = l.product_id ORDER BY id"
    )
    hint = _column_owner_hint(
        "Column 'id' could not be resolved. Line: 1, Col: 9",
        catalog,
        failed_sql=bad_sql,
    )
    assert "NHẬP NHẰNG" in hint or "AMBIGUOUS" in hint
    assert "inventory.lots" in hint and "master.products" in hint
    assert "KHÔNG thuộc bảng đang dùng" not in hint


def test_failure_explanation_natural_vietnamese_for_all_modes(catalog) -> None:
    # 1. Ambiguous column AST failure
    d_amb = build_failure_explanation(
        action="execute_sql",
        question="những sản phẩm liệt kê trên tên là gì",
        error_category="schema_qualification_error",
        error_message="Column 'id' could not be resolved. Line: 1, Col: 9",
        sql="SELECT id, p.name FROM inventory.lots l JOIN master.products p ON p.id = l.product_id",
        catalog=catalog,
        referenced_tables=["inventory.lots", "master.products"],
        repair_attempts=2,
    )
    assert d_amb["tone"] == "warn"
    assert "id" in d_amb["headline"]
    assert d_amb["reason_vi"] and d_amb["missing_info_vi"] and d_amb["what_went_wrong_vi"]
    assert d_amb["how_to_fix_vi"]

    # 2. PII Refusal
    d_pii = build_failure_explanation(
        action="refuse",
        question="Xem số điện thoại khách hàng VIP",
        error_category="pii_column_blocked",
        error_message="Không cho phép truy cập số điện thoại",
        catalog=catalog,
    )
    assert d_pii["tone"] == "bad"
    assert "nhạy cảm" in d_pii["headline"].lower() or "pii" in d_pii["headline"].lower()

    # 3. Clarification (missing metric + time)
    d_cl = build_failure_explanation(
        action="clarify",
        question="Xem số liệu cửa hàng Q.1",
        answer_vi="Bạn muốn xem chỉ tiêu nào?",
        catalog=catalog,
    )
    assert d_cl["tone"] == "warn"
    assert "chỉ tiêu" in d_cl["missing_info_vi"].lower()
    assert "thời gian" in d_cl["missing_info_vi"].lower()


def test_three_general_consistency_guards_and_zero_gold_fp(catalog) -> None:
    from vn_text2sql.public_benchmarks import load_vn_retailsql
    from vn_text2sql.v2.contracts import QueryPlanV2, RetrievalContextV2
    from vn_text2sql.v2.plan_sql_consistency import check_plan_sql_consistency
    from vn_text2sql.v2.query_planner import QueryPlannerV2

    # 1. text_id_date_comparison
    p_ev = QueryPlanV2(intent="list_records", aggregation="none")
    bad_ev = "SELECT id FROM procurement.purchase_orders WHERE id >= CAST('2021-01-01' AS DATE)"
    res_ev = check_plan_sql_consistency(p_ev, bad_ev, catalog)
    assert not res_ev.consistent
    assert any(i.code == "text_id_date_comparison" for i in res_ev.issues)

    # 2. returns_category_fanout_join
    p_ret = QueryPlanV2(intent="aggregate_metric", aggregation="sum")
    bad_ret = (
        "SELECT c.name AS category, COUNT(*) AS return_lines, COALESCE(SUM(r.net), 0) AS return_net "
        "FROM sales.returns AS r "
        "JOIN sales.invoices AS i ON i.id = r.invoice_id "
        "JOIN sales.invoice_items AS ii ON ii.invoice_id = i.id AND ii.line_no = r.line_no "
        "JOIN master.products AS p ON p.id = ii.product_id "
        "JOIN master.categories AS c ON c.id = p.category_id "
        "GROUP BY c.id, c.name"
    )
    res_ret = check_plan_sql_consistency(p_ret, bad_ret, catalog)
    assert not res_ret.consistent
    assert any(i.code == "returns_category_fanout_join" for i in res_ret.issues)

    # 3. missing_account_code_projection inside SUM(CASE WHEN account_code = ...)
    p_acc = QueryPlanV2(intent="lookup_entity", required_output_columns=["account_code", "balance"])
    bad_acc = "SELECT COALESCE(SUM(CASE WHEN account_code = 'CASH' THEN balance ELSE 0 END), 0) AS till_cash FROM accounting.balance_cache"
    res_acc = check_plan_sql_consistency(p_acc, bad_acc, catalog)
    assert not res_acc.consistent
    assert any(i.code == "missing_account_code_projection" for i in res_acc.issues)

    # 4. Zero FP across ALL gold SQLs in val.json and valid_empty_diagnostic.json
    from vn_text2sql.fk_graph import ForeignKeyGraph

    planner = QueryPlannerV2(catalog, ForeignKeyGraph.from_catalog(catalog))
    for split_file in ("val.json", "valid_empty_diagnostic.json"):
        exs = load_vn_retailsql(f"benchmarks/vn_retailsql/{split_file}")
        for ex in exs:
            if ex.expected_action != "execute_sql" or not ex.gold_sql:
                continue
            ctx = RetrievalContextV2(question_vi=ex.question_vi, selected_tables=list(getattr(ex, "required_tables", None) or []))
            plan = planner.create_deterministic_plan(ex.question_vi, ctx)
            chk = check_plan_sql_consistency(plan, ex.gold_sql, catalog)
            new_codes = {i.code for i in chk.issues} & {
                "text_id_date_comparison",
                "returns_category_fanout_join",
                "missing_account_code_projection",
            }
            assert not new_codes, f"FP on {split_file} {ex.question_id}: {new_codes}"

