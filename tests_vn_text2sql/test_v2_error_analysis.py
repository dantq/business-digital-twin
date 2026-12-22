"""Unit and reproducibility tests for VN-Text2SQL v2 Error Analysis Framework (Task 1)."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest
from pydantic import ValidationError

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts" / "vn_text2sql"))

from vn_text2sql.v2.error_classifier import (  # noqa: E402
    ERROR_TAXONOMY,
    ErrorTraceRecord,
    ManualAnnotationOverride,
    build_error_report,
    classify_prediction,
    load_trace_jsonl,
    merge_manual_annotations,
    redact_sensitive_text,
    render_error_report_markdown,
    write_trace_jsonl,
)
from verify_baseline_freeze import verify_all  # noqa: E402


# ---------------------------------------------------------------------------
# 1. Unit tests for all 12 error taxonomy categories + passed case
# ---------------------------------------------------------------------------

def test_all_12_taxonomy_categories_present() -> None:
    expected = {
        "schema_linking",
        "value_linking",
        "join_path",
        "aggregation",
        "group_by",
        "temporal_logic",
        "business_logic",
        "empty_result",
        "sql_syntax",
        "semantic_mismatch",
        "ambiguity",
        "execution_error",
    }
    assert set(ERROR_TAXONOMY) == expected
    assert len(ERROR_TAXONOMY) == 12


def test_classify_passed_record_clears_error_category() -> None:
    rec = classify_prediction(
        sample_id="dev_pass_01",
        question="Liệt kê các cửa hàng",
        model="qwen2.5-coder:3b",
        config="B5",
        split="val",
        gold_sql="SELECT id, name FROM master.stores ORDER BY id",
        predicted_sql="SELECT id, name FROM master.stores ORDER BY id",
        retrieved_tables=["master.stores"],
        expected_tables=["master.stores"],
        passed=True,
        strict_ex_passed=True,
        valid_sql=True,
    )
    assert rec.passed is True
    assert rec.error_category is None
    assert rec.error_subcategory is None


def test_classify_schema_linking() -> None:
    rec = classify_prediction(
        sample_id="dev_schema_01",
        question="Doanh thu sản phẩm theo ngày",
        model="qwen2.5-coder:3b",
        config="B5",
        gold_sql="SELECT product_id, SUM(net_sales) FROM dashboard_cache.daily_products GROUP BY product_id",
        predicted_sql="SELECT store_id, SUM(net_sales) FROM dashboard_cache.daily_retail GROUP BY store_id",
        retrieved_tables=["dashboard_cache.daily_retail"],
        expected_tables=["dashboard_cache.daily_products"],
        passed=False,
        valid_sql=True,
    )
    assert rec.error_category == "schema_linking"


def test_classify_value_linking() -> None:
    rec = classify_prediction(
        sample_id="dev_val_01",
        question="Doanh thu kênh ONLINE",
        model="qwen2.5-coder:3b",
        config="B5",
        gold_sql="SELECT SUM(net_sales) FROM dashboard_cache.daily_retail WHERE channel = 'ONLINE'",
        predicted_sql="SELECT SUM(net_sales) FROM dashboard_cache.daily_retail WHERE channel = 'POS'",
        retrieved_tables=["dashboard_cache.daily_retail"],
        expected_tables=["dashboard_cache.daily_retail"],
        passed=False,
        valid_sql=True,
    )
    assert rec.error_category == "value_linking"


def test_classify_join_path() -> None:
    rec = classify_prediction(
        sample_id="dev_join_01",
        question="Tổng trả hàng theo tên sản phẩm",
        model="qwen2.5-coder:3b",
        config="B5",
        gold_sql=(
            "SELECT p.name, SUM(r.quantity) FROM sales.returns r "
            "JOIN sales.invoice_items ii ON ii.invoice_id = r.invoice_id AND ii.line_no = r.line_no "
            "JOIN master.products p ON p.id = ii.product_id GROUP BY p.name"
        ),
        predicted_sql="SELECT r.invoice_id, SUM(r.quantity) FROM sales.returns r GROUP BY r.invoice_id",
        retrieved_tables=["sales.returns", "sales.invoice_items", "master.products"],
        expected_tables=["sales.returns", "sales.invoice_items", "master.products"],
        passed=False,
        valid_sql=True,
    )
    assert rec.error_category == "join_path"


def test_classify_aggregation() -> None:
    rec = classify_prediction(
        sample_id="dev_agg_01",
        question="Tổng số lượng trả hàng theo cửa hàng",
        model="qwen2.5-coder:3b",
        config="B5",
        gold_sql="SELECT store_id, SUM(net_sales) FROM dashboard_cache.daily_retail GROUP BY store_id",
        predicted_sql="SELECT store_id, AVG(net_sales) FROM dashboard_cache.daily_retail GROUP BY store_id",
        retrieved_tables=["dashboard_cache.daily_retail"],
        expected_tables=["dashboard_cache.daily_retail"],
        passed=False,
        valid_sql=True,
    )
    assert rec.error_category == "aggregation"


def test_classify_group_by() -> None:
    rec = classify_prediction(
        sample_id="dev_gb_01",
        question="Doanh thu theo cửa hàng và kênh",
        model="qwen2.5-coder:3b",
        config="B5",
        gold_sql="SELECT store_id, channel, SUM(net_sales) FROM dashboard_cache.daily_retail GROUP BY store_id, channel",
        predicted_sql="SELECT store_id, SUM(net_sales) FROM dashboard_cache.daily_retail GROUP BY store_id",
        retrieved_tables=["dashboard_cache.daily_retail"],
        expected_tables=["dashboard_cache.daily_retail"],
        passed=False,
        valid_sql=True,
    )
    assert rec.error_category == "group_by"


def test_classify_temporal_logic() -> None:
    rec = classify_prediction(
        sample_id="dev_temp_01",
        question="Doanh thu theo từng tháng năm 2026",
        model="qwen2.5-coder:3b",
        config="B5",
        gold_sql=(
            "SELECT DATE_TRUNC('month', day)::date AS m, SUM(net_sales) "
            "FROM dashboard_cache.daily_retail WHERE day >= '2026-01-01' AND day < '2027-01-01' GROUP BY 1"
        ),
        predicted_sql=(
            "SELECT EXTRACT(MONTH FROM day) AS m, SUM(net_sales) "
            "FROM dashboard_cache.daily_retail WHERE day >= '2026-01-01' AND day < '2027-01-01' GROUP BY 1"
        ),
        retrieved_tables=["dashboard_cache.daily_retail"],
        expected_tables=["dashboard_cache.daily_retail"],
        passed=False,
        valid_sql=True,
    )
    assert rec.error_category == "temporal_logic"
    assert rec.error_subcategory == "extract_vs_date_trunc"


def test_classify_business_logic() -> None:
    rec = classify_prediction(
        sample_id="dev_biz_01",
        question="Tổng giá trị trả hàng",
        model="qwen2.5-coder:3b",
        config="B5",
        gold_sql="SELECT SUM(r.net) AS ret_val FROM sales.returns r",
        predicted_sql="SELECT SUM(r.quantity * r.net) AS ret_val FROM sales.returns r",
        retrieved_tables=["sales.returns"],
        expected_tables=["sales.returns"],
        passed=False,
        valid_sql=True,
    )
    assert rec.error_category == "business_logic"
    assert rec.error_subcategory == "double_multiplied_amount"


def test_classify_empty_result() -> None:
    rec = classify_prediction(
        sample_id="dev_empty_01",
        question="Các đơn hàng năm 2020",
        model="qwen2.5-coder:3b",
        config="B5",
        split="valid_empty_diagnostic",
        gold_sql="SELECT COUNT(*) FROM dashboard_cache.daily_retail WHERE day >= '2020-01-01' AND day < '2021-01-01'",
        predicted_sql="SELECT COUNT(*) FROM dashboard_cache.daily_retail WHERE day >= '2026-01-01'",
        retrieved_tables=["dashboard_cache.daily_retail"],
        expected_tables=["dashboard_cache.daily_retail"],
        passed=False,
        valid_sql=True,
        gold_row_count=0,
        pred_row_count=1,
    )
    assert rec.error_category == "empty_result"
    assert rec.error_subcategory == "over_repaired_or_spurious_rows"


def test_classify_sql_syntax() -> None:
    rec = classify_prediction(
        sample_id="dev_syn_01",
        question="Tổng doanh thu",
        model="qwen2.5-coder:3b",
        config="B5",
        gold_sql="SELECT SUM(net_sales) FROM dashboard_cache.daily_retail",
        predicted_sql="SELECT SUM(net_sales FROMM dashboard_cache..daily_retail WHERE )))",
        passed=False,
        valid_sql=False,
        runtime_error_category="syntax_error",
    )
    assert rec.error_category == "sql_syntax"


def test_classify_semantic_mismatch() -> None:
    rec = classify_prediction(
        sample_id="dev_sem_01",
        question="Top 3 sản phẩm bán chạy nhất mỗi cửa hàng",
        model="qwen2.5-coder:3b",
        config="B5",
        gold_sql=(
            "WITH ranked AS (SELECT store_id, channel, SUM(net_sales) AS rev, "
            "ROW_NUMBER() OVER (PARTITION BY store_id ORDER BY SUM(net_sales) DESC) AS rn "
            "FROM dashboard_cache.daily_retail GROUP BY store_id, channel) "
            "SELECT store_id, channel, rev FROM ranked WHERE rn <= 3"
        ),
        predicted_sql=(
            "SELECT store_id, channel, SUM(net_sales) AS rev "
            "FROM dashboard_cache.daily_retail GROUP BY store_id, channel ORDER BY rev DESC LIMIT 3"
        ),
        retrieved_tables=["dashboard_cache.daily_retail"],
        expected_tables=["dashboard_cache.daily_retail"],
        passed=False,
        valid_sql=True,
    )
    assert rec.error_category == "semantic_mismatch"
    assert rec.error_subcategory == "missing_cte_or_window"


def test_classify_ambiguity() -> None:
    rec = classify_prediction(
        sample_id="dev_amb_01",
        question="Doanh thu dịp Tết thế nào?",
        model="qwen2.5-coder:3b",
        config="B5",
        expected_action="clarify",
        predicted_action="execute_sql",
        predicted_sql="SELECT SUM(net_sales) FROM dashboard_cache.daily_retail",
        passed=False,
        valid_sql=True,
    )
    assert rec.error_category == "ambiguity"
    assert rec.error_subcategory == "missed_clarification"


def test_classify_execution_error() -> None:
    rec = classify_prediction(
        sample_id="dev_exec_01",
        question="Doanh thu chi tiết",
        model="qwen2.5-coder:3b",
        config="B5",
        gold_sql="SELECT SUM(net_sales) FROM dashboard_cache.daily_retail",
        predicted_sql="SELECT SUM(net_sales) FROM dashboard_cache.daily_retail",
        passed=False,
        valid_sql=False,
        runtime_error_category="timeout",
        runtime_error_message="canceling statement due to statement timeout",
    )
    assert rec.error_category == "execution_error"
    assert rec.error_subcategory == "timeout"


# ---------------------------------------------------------------------------
# 2. Schema validation, PII redaction, non-leakage guard, manual override, reproducibility
# ---------------------------------------------------------------------------

def test_pydantic_schema_validation_rejects_invalid_records() -> None:
    with pytest.raises(ValidationError):
        ErrorTraceRecord(
            sample_id="bad_01",
            question="Test",
            model="3b",
            config="B5",
            passed=False,
            error_category=None,  # Must specify category when passed=False
        )
    with pytest.raises(ValidationError):
        ErrorTraceRecord(
            sample_id="bad_02",
            question="Test",
            model="3b",
            config="B5",
            passed=False,
            error_category="not_a_real_category",  # type: ignore[arg-type]
        )
    with pytest.raises(ValidationError):
        ErrorTraceRecord(
            sample_id="bad_03",
            question="Test",
            model="3b",
            config="B5",
            passed=True,
            unexpected_extra_field="forbidden",  # type: ignore[call-arg]
        )


def test_sensitive_data_never_written_to_jsonl(tmp_path: Path) -> None:
    raw_msg = (
        "connection error postgresql://postgres:SuperSecret99@localhost/twin "
        "PGPASSWORD=my_dev_pass phone=0912345678 monthly_salary=25000000"
    )
    rec = classify_prediction(
        sample_id="dev_sec_01",
        question="Khách hàng có số 0987654321 mua gì?",
        model="qwen2.5-coder:3b",
        config="B5",
        query_plan={"intent": "lookup", "phone": "0901112222", "api_key": "sk-123456"},
        predicted_sql="SELECT name FROM master.customers",
        passed=False,
        valid_sql=False,
        runtime_error_category="permission_denied",
        runtime_error_message=raw_msg,
        pred_columns=["id", "phone", "monthly_salary"],
    )
    out = tmp_path / "traces.jsonl"
    write_trace_jsonl([rec], out)
    text = out.read_text(encoding="utf-8")

    for forbidden in ("SuperSecret99", "my_dev_pass", "0912345678", "0987654321", "0901112222", "sk-123456", "25000000"):
        assert forbidden not in text
    assert "[REDACTED_COL]" in text
    assert "[REDACTED_PHONE]" in text
    assert "[REDACTED]" in text

    # Round-trip Pydantic load succeeds
    reloaded = load_trace_jsonl(out)
    assert len(reloaded) == 1
    assert reloaded[0].sample_id == "dev_sec_01"
    assert redact_sensitive_text("password=abc") == "password=[REDACTED]"


def test_leakage_guard_blocks_regression_and_holdout() -> None:
    for blocked in ("test", "regression", "holdout", "holdout_unseen"):
        with pytest.raises(ValueError, match="Leakage guard blocked"):
            classify_prediction(
                sample_id="leak_01",
                question="Doanh thu",
                model="3b",
                config="B5",
                split=blocked,
                passed=True,
                valid_sql=True,
            )


def test_manual_annotation_override_preserves_gold_sql() -> None:
    gold = "SELECT SUM(net_sales) FROM dashboard_cache.daily_retail"
    base = classify_prediction(
        sample_id="dev_man_01",
        question="Doanh thu thuần",
        model="qwen2.5-coder:3b",
        config="B5",
        gold_sql=gold,
        predicted_sql="SELECT SUM(cogs) FROM dashboard_cache.daily_retail",
        passed=False,
        valid_sql=True,
    )
    ov = ManualAnnotationOverride(
        sample_id="dev_man_01",
        error_category="business_logic",
        error_subcategory="cogs_instead_of_net_sales",
        root_cause="Model summed cogs instead of net_sales.",
        fix_hypothesis="Highlight net_sales vs cogs distinction in glossary.",
        annotation_mode="manual",
        annotator_note="Verified by domain reviewer.",
    )
    merged = merge_manual_annotations([base], [ov])
    assert len(merged) == 1
    assert merged[0].error_category == "business_logic"
    assert merged[0].annotation_mode == "manual"
    assert merged[0].gold_sql == gold
    assert merged[0].passed is False


def test_error_report_is_deterministic_and_reproducible() -> None:
    r1 = classify_prediction(
        sample_id="dev_r1",
        question="Q1",
        model="qwen2.5-coder:3b",
        config="B5",
        category="temporal_queries",
        difficulty="medium",
        query_family="fam_a",
        gold_sql="SELECT DATE_TRUNC('month', day)::date, SUM(net_sales) FROM dashboard_cache.daily_retail GROUP BY 1",
        predicted_sql="SELECT EXTRACT(MONTH FROM day), SUM(net_sales) FROM dashboard_cache.daily_retail GROUP BY 1",
        passed=False,
        valid_sql=True,
    )
    r2 = classify_prediction(
        sample_id="dev_r2",
        question="Q2",
        model="qwen2.5-coder:3b",
        config="B5",
        category="single_table",
        difficulty="easy",
        query_family="fam_b",
        gold_sql="SELECT id, name FROM master.stores",
        predicted_sql="SELECT id, name FROM master.stores",
        passed=True,
        strict_ex_passed=True,
        valid_sql=True,
    )
    rep_a = build_error_report([r1, r2])
    rep_b = build_error_report([r2, r1])  # Reversed input order must still produce identical report!
    assert rep_a.deterministic_digest == rep_b.deterministic_digest
    assert json.dumps(rep_a.model_dump(mode="json"), sort_keys=True) == json.dumps(
        rep_b.model_dump(mode="json"), sort_keys=True
    )
    assert render_error_report_markdown(rep_a) == render_error_report_markdown(rep_b)


def test_frozen_baseline_sha256_integrity() -> None:
    ok, rows = verify_all(ROOT)
    assert ok is True, f"Frozen baseline mismatch: {[r for r in rows if r['status'] != 'OK']}"
