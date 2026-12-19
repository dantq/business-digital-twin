"""Regression tests covering all P0/P1/P2 fixes from the 1,000-scenario Web & Chatbot UX audit."""

from __future__ import annotations

import http.client
import json
import sys
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import retail_app.server as legacy_server  # noqa: E402
from retail_app.sql_chat import clear_session, format_business_answer, record_tool_turn  # noqa: E402
from retail_app.vn_text2sql_bridge import _suggest_followups, _try_non_sql_analytical_tool  # noqa: E402
from vn_text2sql.ast_guard import validate_sql_semantics  # noqa: E402
from vn_text2sql.config import METADATA_DIR  # noqa: E402
from vn_text2sql.fk_graph import ForeignKeyGraph  # noqa: E402
from vn_text2sql.intent_analyzer import analyze_question, is_contextual_followup  # noqa: E402
from vn_text2sql.pipeline import format_answer_vi  # noqa: E402
from vn_text2sql.schema_catalog import SchemaCatalog  # noqa: E402


def test_composite_fk_metadata_and_gold_sql_zero_false_positives() -> None:
    cat = SchemaCatalog.from_json(METADATA_DIR / "schema_catalog.json")
    fkg = ForeignKeyGraph.from_json(METADATA_DIR / "fk_graph.json")
    assert len(fkg.edges) == 86
    edge = [e for e in fkg.edges if e.src_table == "sales.returns" and e.src_col == "invoice_id"][0]
    assert edge.dst_table == "sales.invoice_items"
    assert edge.dst_col == "invoice_id"
    ret_inv = [c for c in cat.tables["sales.returns"].columns if c.name == "invoice_id"][0]
    assert ret_inv.fk_target == "sales.invoice_items.invoice_id"

    for split in ("train.json", "val.json", "test.json"):
        rows = json.loads((ROOT / "benchmarks" / "vn_retailsql" / split).read_text(encoding="utf-8"))["examples"]
        for row in rows:
            sql = row.get("gold_sql") or ""
            if not sql:
                continue
            res = validate_sql_semantics(sql, row["question_vi"], cat, fk_graph=fkg)
            assert res.valid, f"False positive on {split}/{row['question_id']}: {res.error_category} - {res.error_message}"


def test_multi_period_comparison_guard_and_store_abbrev_rule3() -> None:
    cat = SchemaCatalog.from_json(METADATA_DIR / "schema_catalog.json")
    fkg = ForeignKeyGraph.from_json(METADATA_DIR / "fk_graph.json")

    bad_cmp = (
        "SELECT d.channel, SUM(d.net_sales) AS net_sales "
        "FROM dashboard_cache.daily_retail d "
        "WHERE d.day >= DATE '2026-10-01' AND d.day < DATE '2026-11-01' "
        "GROUP BY d.channel"
    )
    res_bad = validate_sql_semantics(bad_cmp, "So sánh doanh thu T10 và T11 theo kênh", cat, fk_graph=fkg)
    assert not res_bad.valid
    assert res_bad.error_category == "semantic_missing_comparison_period"

    good_cmp = (
        "SELECT d.channel, "
        "SUM(CASE WHEN d.day >= DATE '2026-10-01' AND d.day < DATE '2026-11-01' THEN d.net_sales ELSE 0 END) AS rev_t10, "
        "SUM(CASE WHEN d.day >= DATE '2026-11-01' AND d.day < DATE '2026-12-01' THEN d.net_sales ELSE 0 END) AS rev_t11 "
        "FROM dashboard_cache.daily_retail d "
        "WHERE d.day >= DATE '2026-10-01' AND d.day < DATE '2026-12-01' "
        "GROUP BY d.channel"
    )
    assert validate_sql_semantics(good_cmp, "So sánh doanh thu T10 và T11 theo kênh", cat, fk_graph=fkg).valid

    no_store = (
        "SELECT SUM(d.net_sales) AS net_sales FROM dashboard_cache.daily_retail d "
        "WHERE d.day >= DATE '2026-10-01' AND d.day < DATE '2026-11-01'"
    )
    r_ch = validate_sql_semantics(no_store, "Doanh thu tháng 10/2026 theo ch", cat, fk_graph=fkg)
    assert not r_ch.valid and r_ch.error_category == "semantic_missing_dimension"

    # Must NOT false-trigger on words starting with 'ch' like 'theo chiều' or 'theo chu kỳ'
    by_channel = (
        "SELECT d.channel, SUM(d.net_sales) AS net_sales FROM dashboard_cache.daily_retail d "
        "WHERE d.day >= DATE '2026-10-01' AND d.day < DATE '2026-11-01' GROUP BY d.channel"
    )
    assert validate_sql_semantics(by_channel, "Doanh thu tháng 10/2026 theo chiều kênh bán", cat, fk_graph=fkg).valid


def test_http_400_caught_as_guidance_and_chat_html_redirect() -> None:
    sid = "sess-400-guard"
    clear_session(sid)
    try:
        record_tool_turn(sid, "Tồn kho cửa hàng Q.1", "Tồn kho cửa hàng Q.1", {"tool_topic": "inventory", "answer": "ok"})
        with patch.object(legacy_server, "CACHE", {**legacy_server.CACHE, "data": {"as_of": "2026-12-16T00:00:00+07:00"}}):
            httpd = ThreadingHTTPServer(("127.0.0.1", 0), legacy_server.Handler)
            t = threading.Thread(target=httpd.serve_forever, daemon=True)
            t.start()
            try:
                conn = http.client.HTTPConnection("127.0.0.1", httpd.server_address[1], timeout=10)
                # /chat.html -> 302 Location: /chat
                conn.request("GET", "/chat.html")
                r_redir = conn.getresponse()
                r_redir.read()
                assert r_redir.status == 302
                assert r_redir.getheader("Location") == "/chat"

                # Unrecognized store inside active session returns HTTP 200 guidance, never HTTP 400
                with patch("retail_app.sql_chat.resolve_followup_question", side_effect=ValueError("Không nhận diện được tên cửa hàng.")):
                    for ep in ("/api/ask", "/api/prepare"):
                        conn.request(
                            "POST",
                            ep,
                            body=json.dumps({"question": "Cửa hàng Sao Hỏa thì sao?", "session_id": sid}),
                            headers={"Content-Type": "application/json"},
                        )
                        resp = conn.getresponse()
                        body = json.loads(resp.read().decode("utf-8"))
                        assert resp.status == 200, f"{ep} returned {resp.status}: {body}"
                        assert body.get("guidance") is not None
                conn.close()
            finally:
                httpd.shutdown()
                httpd.server_close()
                t.join(timeout=2)
    finally:
        clear_session(sid)


def test_prose_alias_localization_is_lowest_and_dynamic_followups() -> None:
    prose, stats = format_business_answer(
        [{"store": "Cửa hàng Q.1", "net_profit": 150_000_000}, {"store": "Cửa hàng Q.3", "net_profit": -20_000_000}],
        "",
        None,
        "Cửa hàng nào kém hiệu quả nhất tháng 10/2026?",
    )
    assert "Lợi nhuận ròng" in prose or "lợi nhuận ròng" in prose
    assert "VND" in prose
    assert "Thấp nhất là Cửa hàng Q.3" in prose
    assert stats["is_lowest"] is True

    single = format_answer_vi([{"total_net_sales": 1_500_000_000, "total_sold_units": 320}], ["total_net_sales", "total_sold_units"])
    assert "Tổng doanh thu thuần" in single
    assert "VND" in single
    assert "Tổng số lượng bán" in single

    sugg_nov = _suggest_followups({
        "action": "execute_sql",
        "question": "Top 3 sản phẩm hoàn trả tháng 11/2026",
        "sql": "SELECT product FROM sales.returns WHERE occurred_at >= '2026-11-01' LIMIT 3",
        "columns": ["product", "return_net"],
        "rows": [{"product": "A", "return_net": 100}, {"product": "B", "return_net": 50}],
        "row_count": 2,
    })
    assert all("3 dòng đầu tiên" not in s for s in sugg_nov)
    assert all("Còn tháng 11/2026" not in s for s in sugg_nov)

    # PPO-FEFO internal columns are trimmed by default
    snap = {
        "as_of": "2026-12-16T21:00:00+07:00",
        "forecast": {
            "replenishment": [
                {
                    "po_priority": "1. Khẩn",
                    "store": "CH1",
                    "product": "Sữa",
                    "available": 10,
                    "cover_days": 2.0,
                    "suggested_units": 40,
                    "estimated_po_cost": 1_200_000,
                    "supplier_name": "NCC A",
                    "policy_mode": "PPO-FEFO (Học tăng cường)",
                    "daily_units": 5,
                    "shelf_life_days": 14,
                    "expiring_waste_units": 0,
                    "variance_mode": "sqrt_sum",
                    "fefo_max_cover_days": 9,
                }
            ]
        },
    }
    tool = _try_non_sql_analytical_tool("Đề xuất nhập hàng tồn kho", "Đề xuất nhập hàng tồn kho", snap, [])
    assert tool is not None
    assert "variance_mode" not in tool["columns"]
    assert "fefo_max_cover_days" not in tool["columns"]
    assert "suggested_units" in tool["columns"]


def test_short_standalone_isolation_and_pre2022_guidance_and_ui_defaults() -> None:
    prior = ["Doanh thu tháng 10 năm 2026 theo cửa hàng"]
    assert is_contextual_followup("Tồn kho hiện tại?", prior) is False
    assert is_contextual_followup("Tình hình kinh doanh dạo này thế nào?", prior) is False
    assert is_contextual_followup("Bảng cân đối kế toán?", prior) is False
    assert is_contextual_followup("Còn tháng 11/2026 thì sao?", prior) is True

    pre = analyze_question("Doanh thu năm 2020 theo cửa hàng", as_of_date="2026-12-16", start_date="2022-01-01")
    assert pre.action == "refuse" and pre.reason_code == "before_dataset_start"
    assert "01/01/2022" in pre.message

    # Numeric quantity '2000 triệu đồng' (VNR_AG_160) must NOT false-trigger pre-dataset year refusal
    ok_2000 = analyze_question("Những nhà cung cấp nào có công nợ phải trả còn lại trên 2000 triệu đồng?", as_of_date="2026-12-16", start_date="2022-01-01")
    assert ok_2000.action == "execute_sql"

    app_js = (ROOT / "src" / "retail_app" / "static" / "app.js").read_text(encoding="utf-8")
    assert '"overview"' in app_js
    assert "toggleEngineerMode" in app_js

    ujs = (ROOT / "src" / "retail_app" / "static" / "unified-text2sql.js").read_text(encoding="utf-8")
    assert "SUM(d.net_sales - d.cogs) AS gross_profit" in ujs
    assert "SELECT *" not in ujs
    assert "AbortController" in ujs
