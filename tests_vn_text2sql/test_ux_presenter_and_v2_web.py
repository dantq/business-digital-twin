"""Unit tests for the rich UX presenter, 2-step HITL confirmation, and V2 web presets."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from retail_app.ux_presenter import build_rich_narrative, build_understanding_summary


def _dummy_catalog() -> SimpleNamespace:
    return SimpleNamespace(
        dialect="postgres",
        start_date="2022-01-01",
        as_of="2026-12-16",
    )


def test_understanding_summary_with_out_of_coverage_warning() -> None:
    sql = (
        "SELECT s.name AS store, SUM(d.net_sales) AS net_sales "
        "FROM dashboard_cache.daily_retail d "
        "JOIN master.stores s ON s.id = d.store_id "
        "WHERE d.day >= DATE '2027-01-01' AND d.day < DATE '2027-02-01' "
        "GROUP BY s.id, s.name ORDER BY net_sales DESC LIMIT 10"
    )
    summary = build_understanding_summary(
        question="Liệt kê doanh thu thuần theo từng cửa hàng trong tháng 01/2027.",
        effective_question="Liệt kê doanh thu thuần theo từng cửa hàng trong tháng 01/2027.",
        sql=sql,
        catalog=_dummy_catalog(),
        query_plan={
            "intent": "aggregate_by_group",
            "metric": "net_sales",
            "time_filter": {
                "start_date": "2027-01-01",
                "end_date_exclusive": "2027-02-01",
                "raw_phrase": "tháng 01/2027",
            },
        },
        referenced_tables=["dashboard_cache.daily_retail", "master.stores"],
        glossary_terms=["doanh thu thuần"],
        ast_valid=True,
        semantic_valid=True,
        repair_attempts=0,
    )
    assert "tháng 01/2027" in summary["time_scope_vi"].lower()
    assert "01/01/2022" in summary["out_of_coverage_warning"]
    assert "16/12/2026" in summary["out_of_coverage_warning"]
    assert len(summary["safety_checks"]) == 4
    assert all(c["ok"] for c in summary["safety_checks"])
    assert any("Tổng hợp bán lẻ" in t for t in summary["tables_vi"])


def test_rich_narrative_zero_rows_and_single_row() -> None:
    z = build_rich_narrative(
        rows=[],
        columns=["store", "net_sales"],
        question="Doanh thu tháng 01/2027",
        column_labels={"store": "Cửa hàng", "net_sales": "Doanh thu thuần"},
    )
    assert z["recommended_chart"] == "none"
    assert len(z["kpi_cards"]) == 2
    assert any("01/01/2022" in h for h in z["highlights"])

    one = build_rich_narrative(
        rows=[{"net_sales": 12_500_000_000.0, "gross_profit": 3_125_000_000.0}],
        columns=["net_sales", "gross_profit"],
        question="Tổng doanh thu và lợi nhuận gộp tháng 10/2026",
        column_labels={"net_sales": "Doanh thu thuần", "gross_profit": "Lợi nhuận gộp"},
    )
    assert one["recommended_chart"] == "kpi"
    assert any("25,00%" in h for h in one["highlights"])
    assert any(c["label"] == "Biên LN gộp" for c in one["kpi_cards"])


def test_rich_narrative_categorical_and_temporal() -> None:
    cat_rows = [
        {"store": "CH Q.1", "net_sales": 5_000_000_000.0, "gross_profit": 1_200_000_000.0},
        {"store": "CH Q.3", "net_sales": 3_000_000_000.0, "gross_profit": 750_000_000.0},
        {"store": "CH Q.7", "net_sales": 2_000_000_000.0, "gross_profit": 450_000_000.0},
        {"store": "CH Thủ Đức", "net_sales": 1_000_000_000.0, "gross_profit": 200_000_000.0},
    ]
    cat = build_rich_narrative(
        rows=cat_rows,
        columns=["store", "net_sales", "gross_profit"],
        question="Doanh thu và lợi nhuận gộp từng cửa hàng",
        column_labels={"store": "Cửa hàng", "net_sales": "Doanh thu thuần", "gross_profit": "Lợi nhuận gộp"},
    )
    assert cat["recommended_chart"] == "vbar"
    assert "CH Q.1" in cat["headline"]
    assert any("Top 3" in h for h in cat["highlights"])
    assert any("Biên LN gộp" in c["label"] for c in cat["kpi_cards"])

    ts_rows = [
        {"month": "2026-08", "net_sales": 8_000_000_000.0},
        {"month": "2026-09", "net_sales": 9_000_000_000.0},
        {"month": "2026-10", "net_sales": 10_000_000_000.0},
    ]
    ts = build_rich_narrative(
        rows=ts_rows,
        columns=["month", "net_sales"],
        question="Xu hướng doanh thu theo tháng",
        column_labels={"month": "Tháng", "net_sales": "Doanh thu thuần"},
    )
    assert ts["recommended_chart"] == "line"
    assert "+25,0%" in " ".join(ts["highlights"])


def test_expiring_lots_narrative_and_context_aware_id_label() -> None:
    from retail_app.vn_text2sql_bridge import _merged_column_labels

    lot_labels = _merged_column_labels(["inventory.lots"])
    assert lot_labels["id"] == "Mã lô hàng"
    cust_labels = _merged_column_labels(["master.customers"])
    assert cust_labels["id"] == "Mã khách hàng"

    rows = [
        {"id": "receipt:purchase:2026-12-07:9:58:1:1", "warehouse_id": 9, "product_id": 58, "qty": 170, "expires_on": "2026-12-21"},
        {"id": "return:delivery:order:2026-12-10:00708:1", "warehouse_id": 8, "product_id": 58, "qty": 1, "expires_on": "2026-12-22"},
    ]
    nar = build_rich_narrative(
        rows=rows,
        columns=["id", "warehouse_id", "product_id", "qty", "expires_on"],
        question="Liệt kê các lô hàng sắp hết hạn trong 7 ngày tới.",
        column_labels=lot_labels,
    )
    assert "2 lô hàng cận hạn" in nar["headline"]
    assert "21/12/2026" in nar["headline"]
    assert "Lô nhập 07/12 (Kho 9 · SP 58)" in nar["headline"]
    assert any(c["label"] == "Số lô cận hạn" for c in nar["kpi_cards"])


def test_frontend_static_assets_contain_v2_ux_markers() -> None:
    root = Path(__file__).resolve().parents[1] / "src" / "retail_app" / "static"
    js_main = (root / "unified-text2sql.js").read_text(encoding="utf-8")
    js_chart = (root / "query-chart.js").read_text(encoding="utf-8")
    css = (root / "unified-text2sql.css").read_text(encoding="utf-8")

    assert 'value="V2_E6"' in js_main
    assert "mountRichResultTable" in js_main
    assert "mountInteractiveChart" in js_main
    assert "u-confirm-step" in js_main
    assert "u-safety-grid" in js_main
    assert "exportSvgAsPng" in js_chart
    assert "buildDonutSvg" in js_chart
    assert ".u-narrative-box" in css
    assert ".u-spark-bar" in css
    assert ".u-learn-item" in css
    assert "u-fb-save-ex" in js_main
    assert "/api/feedback/examples/export" in js_main


def test_verified_few_shot_memory_lifecycle_and_ast_guard(tmp_path: Path) -> None:
    import pytest
    from retail_app.feedback import (
        add_verified_example,
        delete_verified_example,
        export_verified_examples_jsonl,
        get_learning_summary,
        retrieve_verified_examples,
        submit_feedback,
        toggle_verified_example,
    )
    from vn_text2sql.config import METADATA_DIR
    from vn_text2sql.schema_catalog import SchemaCatalog, extract_postgres_catalog

    db = tmp_path / "fb.sqlite3"
    cache_path = METADATA_DIR / "schema_catalog.json"
    cat = SchemaCatalog.from_json(cache_path) if cache_path.exists() else extract_postgres_catalog()

    # 1. Submit pending feedback
    fid = submit_feedback({"rating": "needs_improvement", "comment": "Thiếu tên sản phẩm khi liệt kê lô cận hạn"}, db_path=db)
    summary0 = get_learning_summary(db_path=db)
    assert summary0["pending_count"] == 1

    # 2. Unsafe SQL must be rejected by Input Safety or AST Guard before saving
    with pytest.raises(ValueError, match="an toàn|AST"):
        add_verified_example(
            "Xem danh sách chi phí nhân sự tháng 10/2026",
            "SELECT employee_id, monthly_salary FROM hr.payroll_accruals LIMIT 5",
            catalog=cat,
            db_path=db,
        )
    with pytest.raises(ValueError, match="an toàn|AST"):
        add_verified_example(
            "Thống kê danh sách cửa hàng toàn chuỗi",
            "DROP TABLE master.stores",
            catalog=cat,
            db_path=db,
        )

    # 3. Valid read-only SQL saves cleanly and marks linked pending feedback as reviewed
    good_sql = (
        "SELECT l.id, p.name AS product, l.quantity, l.expires_on "
        "FROM inventory.lots l JOIN master.products p ON p.id = l.product_id "
        "WHERE l.quantity > 0 AND l.expires_on <= DATE '2026-12-23' "
        "ORDER BY l.expires_on ASC LIMIT 20"
    )
    saved = add_verified_example(
        "Liệt kê các lô hàng sắp hết hạn kèm tên sản phẩm trong 7 ngày tới",
        good_sql,
        note="Luôn JOIN master.products để hiện tên SP",
        source_feedback_id=fid,
        catalog=cat,
        db_path=db,
    )
    assert saved["enabled"] is True

    summary1 = get_learning_summary(db_path=db)
    assert summary1["pending_count"] == 0
    assert summary1["active_example_count"] == 1

    # 4. Retrieval matches similar Vietnamese question and increments hit_count
    hits = retrieve_verified_examples("Liệt kê lô hàng sắp hết hạn kèm tên sản phẩm", top_k=2, db_path=db)
    assert len(hits) == 1
    assert hits[0]["example_id"] == saved["example_id"]
    summary2 = get_learning_summary(db_path=db)
    assert summary2["verified_examples"][0]["hit_count"] == 1

    # 5. Export JSONL for QLoRA D2
    jsonl_bytes = export_verified_examples_jsonl(db_path=db)
    assert b"USER_VERIFIED_001" in jsonl_bytes
    assert b"inventory.lots" in jsonl_bytes

    # 6. Toggle off stops retrieval; delete removes cleanly
    toggle_verified_example(saved["example_id"], False, db_path=db)
    assert retrieve_verified_examples("Liệt kê lô hàng sắp hết hạn kèm tên sản phẩm", top_k=2, db_path=db) == []
    delete_verified_example(saved["example_id"], db_path=db)
    assert get_learning_summary(db_path=db)["active_example_count"] == 0


def test_store_scope_isolation_and_chain_exceptions() -> None:
    from retail_app.vn_text2sql_bridge import _apply_store_scope

    # Store manager Q.1 asking generic revenue -> auto-scoped to Q.1 (store_id=1)
    q_eff, ev, notice, refusal = _apply_store_scope(
        "Tổng doanh thu thuần tháng 10/2026 là bao nhiêu?",
        "Tổng doanh thu thuần tháng 10/2026 là bao nhiêu?",
        "Cửa hàng Q.1 — Bến Nghé",
        "store_mgr",
    )
    assert refusal is None
    assert "store_id = 1" in ev
    assert "Cửa hàng Q.1" in q_eff
    assert "Cửa hàng Q.1" in notice

    # Store manager Q.1 asking about Q.3 -> refused cleanly
    _, _, _, refusal2 = _apply_store_scope(
        "Doanh thu Cửa hàng Q.3 tháng 10/2026?",
        "Doanh thu Cửa hàng Q.3 tháng 10/2026?",
        "Cửa hàng Q.1 — Bến Nghé",
        "store_mgr",
    )
    assert refusal2 is not None
    assert refusal2["action"] == "refuse"
    assert refusal2["error_category"] == "store_scope_restricted"

    # Store manager Q.1 asking HQ corporate finance -> refused cleanly (CEO/CFO only)
    _, _, _, refusal_hq = _apply_store_scope(
        "Bảng cân đối kế toán hiện tại thế nào?",
        "Bảng cân đối kế toán hiện tại thế nào?",
        "Cửa hàng Q.1 — Bến Nghé",
        "store_mgr",
    )
    assert refusal_hq is not None
    assert refusal_hq["action"] == "refuse"
    assert refusal_hq["error_category"] == "store_scope_restricted"

    # Store manager Q.1 asking shared catalog / chain exception -> allowed with explicit notice
    _, ev3, notice3, refusal3 = _apply_store_scope(
        "Danh mục sản phẩm có hạn sử dụng ngắn nhất là gì?",
        "Danh mục sản phẩm có hạn sử dụng ngắn nhất là gì?",
        "Cửa hàng Q.1 — Bến Nghé",
        "store_mgr",
    )
    assert refusal3 is None
    assert ev3 == ""
    assert "Ngoại lệ phạm vi toàn chuỗi" in notice3

    # CEO filtering Q.1 asking HQ balance sheet -> allowed with explicit chain-exception notice
    _, ev4, notice4, refusal4 = _apply_store_scope(
        "Bảng cân đối kế toán hiện tại thế nào?",
        "Bảng cân đối kế toán hiện tại thế nào?",
        "Cửa hàng Q.1 — Bến Nghé",
        "ceo",
    )
    assert refusal4 is None
    assert ev4 == ""
    assert "Ngoại lệ phạm vi toàn chuỗi" in notice4
