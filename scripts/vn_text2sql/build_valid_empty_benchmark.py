"""Build and live-verify the 20-query Valid Empty-Result Diagnostic Benchmark on PostgreSQL twin."""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from vn_text2sql.ast_guard import validate_sql_ast, validate_sql_semantics  # noqa: E402
from vn_text2sql.config import METADATA_DIR  # noqa: E402
from vn_text2sql.evaluator import extract_tables_and_columns  # noqa: E402
from vn_text2sql.executor import ReadOnlyExecutor  # noqa: E402
from vn_text2sql.fk_graph import ForeignKeyGraph  # noqa: E402
from vn_text2sql.schema_catalog import SchemaCatalog  # noqa: E402

OUT_PATH = ROOT / "benchmarks" / "vn_retailsql" / "valid_empty_diagnostic.json"

CASES: list[dict[str, Any]] = [
    # 1. Accounting & physical invariants (4 queries)
    {
        "question_id": "VNR_VE_001",
        "category": "invariant_violation_check",
        "difficulty": "medium",
        "query_family": "ve_inv_reserved_gt_qty",
        "question_vi": "Liệt kê mã kho, mã sản phẩm và lượng tồn kho vật lý đối với các mặt hàng có lượng đặt giữ lớn hơn tồn kho vật lý.",
        "gold_sql": "SELECT warehouse_id, product_id, quantity, reserved FROM inventory.balances WHERE reserved > quantity ORDER BY warehouse_id, product_id",
    },
    {
        "question_id": "VNR_VE_002",
        "category": "invariant_violation_check",
        "difficulty": "medium",
        "query_family": "ve_inv_neg_cash_balance",
        "question_vi": "Cho biết các tài khoản tiền mặt hoặc ngân hàng hiện có số dư âm trong bảng số dư tài khoản.",
        "gold_sql": "SELECT account_code, balance FROM accounting.balance_cache WHERE account_code IN ('CASH', 'BANK', 'CLEARING') AND balance < 0 ORDER BY account_code",
    },
    {
        "question_id": "VNR_VE_003",
        "category": "invariant_violation_check",
        "difficulty": "medium",
        "query_family": "ve_inv_neg_payable",
        "question_vi": "Có khoản công nợ phải trả nhà cung cấp nào bị số tiền còn lại nhỏ hơn 0 không?",
        "gold_sql": "SELECT id, total, outstanding FROM finance.payables WHERE outstanding < 0 ORDER BY id",
    },
    {
        "question_id": "VNR_VE_004",
        "category": "invariant_violation_check",
        "difficulty": "hard",
        "query_family": "ve_inv_neg_lot_qty",
        "question_vi": "Liệt kê các lô hàng tồn kho có số lượng hiện tại nhỏ hơn 0.",
        "gold_sql": "SELECT id, warehouse_id, product_id, quantity FROM inventory.lots WHERE quantity < 0 ORDER BY id",
    },
    # 2. Extreme revenue / margin / cost thresholds (4 queries)
    {
        "question_id": "VNR_VE_005",
        "category": "extreme_threshold",
        "difficulty": "medium",
        "query_family": "ve_thr_daily_sales_5b",
        "question_vi": "Trong tháng 11/2026, có ngày và cửa hàng nào đạt doanh thu thuần một ngày vượt 5 tỷ đồng không?",
        "gold_sql": "SELECT day, store_id, SUM(net_sales) AS daily_net_sales FROM dashboard_cache.daily_retail WHERE day >= DATE '2026-11-01' AND day < DATE '2026-12-01' GROUP BY day, store_id HAVING SUM(net_sales) > 5000000000 ORDER BY daily_net_sales DESC",
    },
    {
        "question_id": "VNR_VE_006",
        "category": "extreme_threshold",
        "difficulty": "easy",
        "query_family": "ve_thr_product_cost_1m",
        "question_vi": "Liệt kê mã và tên các sản phẩm có giá vốn cơ bản lớn hơn 1 triệu đồng.",
        "gold_sql": "SELECT id, name, base_cost FROM master.products WHERE base_cost > 1000000 ORDER BY base_cost DESC",
    },
    {
        "question_id": "VNR_VE_007",
        "category": "extreme_threshold",
        "difficulty": "medium",
        "query_family": "ve_thr_neg_store_gp",
        "question_vi": "Trong tháng 10/2026, cửa hàng nào có tổng lợi nhuận gộp âm?",
        "gold_sql": "SELECT store_id, SUM(net_sales - cogs) AS gross_profit FROM dashboard_cache.daily_retail WHERE day >= DATE '2026-10-01' AND day < DATE '2026-11-01' GROUP BY store_id HAVING SUM(net_sales - cogs) < 0 ORDER BY gross_profit ASC",
    },
    {
        "question_id": "VNR_VE_008",
        "category": "extreme_threshold",
        "difficulty": "hard",
        "query_family": "ve_thr_high_rent_nov2026",
        "question_vi": "Tháng 11/2026 có cửa hàng nào phát sinh khoản chi thuê mặt bằng vượt quá 200 triệu đồng không?",
        "gold_sql": "SELECT fe.store_id, SUM(fe.amount) AS rent_amount FROM finance.expenses fe JOIN simulation.events e ON e.id = fe.id WHERE fe.category = 'RENT' AND e.occurred_at >= TIMESTAMP '2026-11-01 00:00:00+07' AND e.occurred_at < TIMESTAMP '2026-12-01 00:00:00+07' GROUP BY fe.store_id HAVING SUM(fe.amount) > 200000000 ORDER BY rent_amount DESC",
    },
    # 3. Out-of-range / pre-opening temporal windows (4 queries)
    {
        "question_id": "VNR_VE_009",
        "category": "temporal_boundary",
        "difficulty": "medium",
        "query_family": "ve_tmp_sales_jan2027",
        "question_vi": "Liệt kê doanh thu thuần theo từng cửa hàng trong tháng 01/2027.",
        "gold_sql": "SELECT store_id, SUM(net_sales) AS net_sales FROM dashboard_cache.daily_retail WHERE day >= DATE '2027-01-01' AND day < DATE '2027-02-01' GROUP BY store_id ORDER BY store_id",
    },
    {
        "question_id": "VNR_VE_010",
        "category": "temporal_boundary",
        "difficulty": "medium",
        "query_family": "ve_tmp_cash_dec2021",
        "question_vi": "Tổng tiền thu và tiền chi theo ngày trong tháng 12/2021 là bao nhiêu?",
        "gold_sql": "SELECT day, inflow, outflow FROM dashboard_cache.daily_cash WHERE day >= DATE '2021-12-01' AND day < DATE '2022-01-01' ORDER BY day",
    },
    {
        "question_id": "VNR_VE_011",
        "category": "temporal_boundary",
        "difficulty": "hard",
        "query_family": "ve_tmp_po_2021",
        "question_vi": "Danh sách các đơn đặt mua hàng phát sinh trong năm 2021 là những đơn nào?",
        "gold_sql": "SELECT po.id, po.supplier_id, po.quantity FROM procurement.purchase_orders po JOIN simulation.events e ON e.id = po.id WHERE e.occurred_at >= TIMESTAMP '2021-01-01 00:00:00+07' AND e.occurred_at < TIMESTAMP '2022-01-01 00:00:00+07' ORDER BY po.id",
    },
    {
        "question_id": "VNR_VE_012",
        "category": "temporal_boundary",
        "difficulty": "hard",
        "query_family": "ve_tmp_tax_q1_2027",
        "question_vi": "Có khoản quyết toán thuế nào phát sinh trong quý 1/2027 không?",
        "gold_sql": "SELECT ts.id, ts.offset_amount, ts.paid FROM finance.tax_settlements ts JOIN simulation.events e ON e.id = ts.id WHERE e.occurred_at >= TIMESTAMP '2027-01-01 00:00:00+07' AND e.occurred_at < TIMESTAMP '2027-04-01 00:00:00+07' ORDER BY ts.id",
    },
    # 4. Supplier & procurement boundaries (4 queries)
    {
        "question_id": "VNR_VE_013",
        "category": "procurement_boundary",
        "difficulty": "easy",
        "query_family": "ve_prc_terms_gt_60",
        "question_vi": "Liệt kê tên các nhà cung cấp có kỳ hạn thanh toán trên 60 ngày.",
        "gold_sql": "SELECT id, name, terms_days FROM master.suppliers WHERE terms_days > 60 ORDER BY terms_days DESC",
    },
    {
        "question_id": "VNR_VE_014",
        "category": "procurement_boundary",
        "difficulty": "medium",
        "query_family": "ve_prc_po_qty_le_0",
        "question_vi": "Có đơn đặt mua hàng nào ghi số lượng đặt nhỏ hơn hoặc bằng 0 không?",
        "gold_sql": "SELECT id, supplier_id, product_id, quantity FROM procurement.purchase_orders WHERE quantity <= 0 ORDER BY id",
    },
    {
        "question_id": "VNR_VE_015",
        "category": "procurement_boundary",
        "difficulty": "medium",
        "query_family": "ve_prc_sup_inv_tax_gt_net",
        "question_vi": "Tìm các hóa đơn nhà cung cấp có tiền thuế lớn hơn giá trị chưa thuế.",
        "gold_sql": "SELECT id, net, tax, amount FROM procurement.supplier_invoices WHERE tax > net ORDER BY id",
    },
    {
        "question_id": "VNR_VE_016",
        "category": "procurement_boundary",
        "difficulty": "medium",
        "query_family": "ve_prc_po_wh_gt_10",
        "question_vi": "Liệt kê các đơn đặt mua hàng gửi về mã kho lớn hơn 10.",
        "gold_sql": "SELECT id, warehouse_id, supplier_id, quantity FROM procurement.purchase_orders WHERE warehouse_id > 10 ORDER BY id",
    },
    # 5. Customer, sales & policy boundaries (4 queries)
    {
        "question_id": "VNR_VE_017",
        "category": "customer_policy_boundary",
        "difficulty": "easy",
        "query_family": "ve_cus_joined_2027",
        "question_vi": "Cho biết danh sách khách hàng có ngày gia nhập từ đầu năm 2027 trở đi.",
        "gold_sql": "SELECT customer_id, joined_on, status FROM master.customer_profiles WHERE joined_on >= DATE '2027-01-01' ORDER BY customer_id",
    },
    {
        "question_id": "VNR_VE_018",
        "category": "customer_policy_boundary",
        "difficulty": "medium",
        "query_family": "ve_pol_dairy_shelf_gt_730",
        "question_vi": "Có sản phẩm nào thuộc ngành Sữa và Sản phẩm từ sữa có hạn sử dụng trên 730 ngày không?",
        "gold_sql": "SELECT p.id, p.name, mp.shelf_life_days FROM master.products p JOIN master.product_policies mp ON mp.product_id = p.id WHERE p.category_id = 4 AND mp.shelf_life_days > 730 ORDER BY mp.shelf_life_days DESC",
    },
    {
        "question_id": "VNR_VE_019",
        "category": "customer_policy_boundary",
        "difficulty": "medium",
        "query_family": "ve_sls_inv_cost_neg",
        "question_vi": "Liệt kê các hóa đơn bán hàng có giá vốn ghi nhận âm.",
        "gold_sql": "SELECT id, order_id, net, cost FROM sales.invoices WHERE cost < 0 ORDER BY id",
    },
    {
        "question_id": "VNR_VE_020",
        "category": "customer_policy_boundary",
        "difficulty": "medium",
        "query_family": "ve_inv_adj_gt_100m",
        "question_vi": "Liệt kê các phiếu điều chỉnh tồn kho có giá trị hao hụt tuyệt đối lớn hơn 100 triệu đồng.",
        "gold_sql": "SELECT id, warehouse_id, product_id, value, reason FROM inventory.adjustments WHERE ABS(value) > 100000000 ORDER BY ABS(value) DESC",
    },
]


def main() -> int:
    catalog = SchemaCatalog.from_json(METADATA_DIR / "schema_catalog.json")
    fk_graph = ForeignKeyGraph.from_json(METADATA_DIR / "fk_graph.json")
    executor = ReadOnlyExecutor()

    examples: list[dict[str, Any]] = []
    for c in CASES:
        sql = c["gold_sql"]
        ast_res = validate_sql_ast(sql, catalog, enforce_limit=False)
        if not ast_res.valid:
            raise AssertionError(f"AST failed on {c['question_id']}: {ast_res.error_category} {ast_res.error_message}")
        norm_sql = ast_res.normalized_sql or sql
        sem_res = validate_sql_semantics(norm_sql, c["question_vi"], catalog, fk_graph=fk_graph)
        if not sem_res.valid:
            raise AssertionError(f"Semantic failed on {c['question_id']}: {sem_res.error_category} {sem_res.error_message}")
        exec_res = executor.execute_sql(norm_sql)
        if not exec_res.ok:
            raise AssertionError(f"Exec failed on {c['question_id']}: {exec_res.error_message}")
        if exec_res.row_count != 0:
            raise AssertionError(f"Expected 0 rows on {c['question_id']} but got {exec_res.row_count}!")

        tables, cols = extract_tables_and_columns(norm_sql, dialect="postgres")
        examples.append(
            {
                "question_id": c["question_id"],
                "question_vi": c["question_vi"],
                "db_id": "twin",
                "category": c["category"],
                "difficulty": c["difficulty"],
                "expected_action": "execute_sql",
                "query_family": c["query_family"],
                "intent": "valid_empty_diagnostic",
                "gold_sql": sql,
                "relevant_tables": sorted(tables),
                "relevant_columns": sorted(cols),
                "split": "valid_empty_diagnostic",
                "expected_row_count": 0,
            }
        )
        print(f"[OK 0-row] {c['question_id']} tables={sorted(tables)}")

    payload = {
        "dataset": "VN-RetailSQL Valid Empty-Result Diagnostic",
        "version": "1.0",
        "n_examples": len(examples),
        "all_verified_zero_rows": True,
        "all_ast_and_semantic_clean": True,
        "examples": examples,
    }
    OUT_PATH.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    sha = hashlib.sha256(OUT_PATH.read_bytes()).hexdigest().upper()
    print(f"Saved {OUT_PATH} ({len(examples)} cases, SHA-256={sha})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
