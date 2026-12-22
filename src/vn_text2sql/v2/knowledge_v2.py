"""Layer 2 Knowledge Retriever: Verified Business Concepts, Column Anti-Pitfalls, and Temporal Rules.

Every concept, column pitfall, and temporal rule carries an explicit `source` and `verified` flag.
Unverified concepts are never injected into retrieval outputs.
"""

from __future__ import annotations

import re
from typing import Iterable

import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

from ..glossary import BusinessGlossary, normalize_vi
from ..schema_catalog import SchemaCatalog
from .contracts import BusinessConceptV2, ColumnPitfallHint, TemporalRuleV2

# Verified column-level anti-pitfall hints grounded strictly in schema_catalog.json and val.json error taxonomy.
VERIFIED_COLUMN_PITFALLS: tuple[ColumnPitfallHint, ...] = (
    ColumnPitfallHint(
        hint_id="returns_net_no_double_mul",
        tables=["sales.returns"],
        columns=["net", "quantity"],
        trigger_keywords=["tra hang", "hoan hang", "gia tri tra", "tien tra hang", "tra lai"],
        rule_vi="Trong `sales.returns`, cột `net` ĐÃ LÀ thành tiền trả hàng sau giảm giá — dùng `SUM(r.net)`, KHÔNG nhân `r.quantity * r.net`.",
        wrong_pattern="SUM(r.quantity * r.net)",
        correct_pattern="SUM(r.net)",
    ),
    ColumnPitfallHint(
        hint_id="daily_products_sold_units_vs_units",
        tables=["dashboard_cache.daily_products"],
        columns=["sold_units", "units"],
        trigger_keywords=["so luong ban", "san pham ban", "ban chay", "luong ban", "don vi ban"],
        rule_vi="Trong `dashboard_cache.daily_products`, dùng `sold_units` cho số lượng bán ròng (đã trừ hàng trả), không nhầm với `units`.",
        wrong_pattern="SUM(dp.units)",
        correct_pattern="SUM(dp.sold_units)",
    ),
    ColumnPitfallHint(
        hint_id="daily_retail_vs_daily_products",
        tables=["dashboard_cache.daily_products", "dashboard_cache.daily_retail"],
        columns=["product_id", "store_id", "channel"],
        trigger_keywords=["san pham", "mat hang", "nganh hang", "danh muc", "nhom hang"],
        rule_vi="Phân tích doanh thu/giá vốn theo sản phẩm hoặc ngành hàng PHẢI dùng `dashboard_cache.daily_products` (có `product_id`), KHÔNG tìm `product_id` trên `dashboard_cache.daily_retail`.",
        wrong_pattern="daily_retail.product_id",
        correct_pattern="dashboard_cache.daily_products.product_id",
    ),
    ColumnPitfallHint(
        hint_id="daily_cash_already_daily_grain",
        tables=["dashboard_cache.daily_cash"],
        columns=["day", "inflow", "outflow"],
        trigger_keywords=["dong tien", "thu chi", "inflow", "outflow", "tien vao", "tien ra"],
        rule_vi="`dashboard_cache.daily_cash` có đúng 1 dòng cho mỗi `day`; khi truy vấn chi tiết theo từng ngày chọn trực tiếp `day, inflow, outflow`, chỉ `SUM` khi tổng hợp theo tháng/quý/năm.",
        wrong_pattern="SELECT day, SUM(inflow) FROM dashboard_cache.daily_cash GROUP BY day",
        correct_pattern="SELECT day, inflow, outflow FROM dashboard_cache.daily_cash",
    ),
    ColumnPitfallHint(
        hint_id="stores_vs_warehouses_name",
        tables=["master.stores", "inventory.warehouses"],
        columns=["store_id", "warehouse_id", "name"],
        trigger_keywords=["cua hang", "chi nhanh", "ten cua hang"],
        rule_vi="Khi câu hỏi yêu cầu tên cửa hàng/chi nhánh, nối tới `master.stores` (`s.name`), không thay thế bằng `inventory.warehouses` trừ khi hỏi rõ về kho.",
        wrong_pattern="JOIN inventory.warehouses w ON w.id = ...",
        correct_pattern="JOIN master.stores s ON s.id = ...",
    ),
    ColumnPitfallHint(
        hint_id="supplier_invoices_multihop_to_suppliers",
        tables=["procurement.supplier_invoices", "procurement.goods_receipts", "procurement.purchase_orders", "master.suppliers"],
        columns=["id", "purchase_id", "supplier_id"],
        trigger_keywords=["hoa don nha cung cap", "hoa don ncc", "cong no ncc", "nha cung cap"],
        rule_vi="`procurement.supplier_invoices` KHÔNG có cột `supplier_id`; phải nối qua `supplier_invoices.id = goods_receipts.id`, `goods_receipts.purchase_id = purchase_orders.id`, `purchase_orders.supplier_id = master.suppliers.id`.",
        wrong_pattern="si.supplier_id",
        correct_pattern="supplier_invoices si JOIN goods_receipts gr ON gr.id=si.id JOIN purchase_orders po ON po.id=gr.purchase_id JOIN master.suppliers s ON s.id=po.supplier_id",
    ),
    ColumnPitfallHint(
        hint_id="assets_vs_asset_components_no_extra_join",
        tables=["accounting.assets", "accounting.asset_components", "accounting.depreciation"],
        columns=["id", "cost", "store_id", "useful_months"],
        trigger_keywords=["tai san co dinh", "nguyen gia", "danh sach tai san", "so thang khau hao"],
        rule_vi="Bảng `accounting.assets` ĐÃ CÓ sẵn `(id, store_id, name, cost, useful_months)`; khi hỏi danh sách tài sản cố định, nguyên giá hoặc số tháng khấu hao thì truy vấn trực tiếp `accounting.assets`, KHÔNG JOIN `accounting.asset_components` hay `accounting.depreciation` (gây nhân bản dòng).",
        wrong_pattern="FROM accounting.assets a JOIN accounting.depreciation d",
        correct_pattern="SELECT id, store_id, name, cost, useful_months FROM accounting.assets",
    ),
    ColumnPitfallHint(
        hint_id="inventory_balances_available_reserved",
        tables=["inventory.balances"],
        columns=["quantity", "reserved", "value"],
        trigger_keywords=["ton kho", "ton kha dung", "dat giu", "gia tri ton"],
        rule_vi="Trong `inventory.balances`, tồn khả dụng là `quantity - reserved`; khi hỏi chi tiết tồn kho theo kho/sản phẩm, giữ đầy đủ `quantity, reserved, value` theo yêu cầu.",
        wrong_pattern="SUM(quantity) AS available_qty",
        correct_pattern="SUM(quantity - reserved) AS available_qty",
    ),
    ColumnPitfallHint(
        hint_id="balance_cache_include_account_code",
        tables=["accounting.balance_cache"],
        columns=["account_code", "balance"],
        trigger_keywords=["so du", "so du tai khoan", "tai khoan cash", "tai khoan bank", "tai khoan ar", "tai khoan ap", "balance_cache"],
        rule_vi="Số dư hiện tại của tài khoản nằm ở `accounting.balance_cache` với 2 cột `(account_code, balance)` (bảng `accounting.accounts` chỉ có `(code, name, kind)`, KHÔNG có cột `balance` hay `account_code`); luôn chiếu đủ `account_code, balance`.",
        wrong_pattern="SELECT balance FROM accounting.balance_cache WHERE account_code = 'CASH'",
        correct_pattern="SELECT account_code, balance FROM accounting.balance_cache WHERE account_code = 'CASH'",
    ),
    ColumnPitfallHint(
        hint_id="sales_invoices_cost_not_cogs",
        tables=["sales.invoices"],
        columns=["id", "order_id", "net", "tax", "cost"],
        trigger_keywords=["hoa don ban hang", "hoa don", "gia von ghi nhan"],
        rule_vi="Trong `sales.invoices`, khóa chính là `id` (KHÔNG phải `invoice_id`) và cột giá vốn là `cost` (KHÔNG phải `cogs`; chỉ các bảng `dashboard_cache.daily_retail`/`daily_products` mới có cột `cogs`).",
        wrong_pattern="SELECT i.invoice_id, i.cogs FROM sales.invoices i",
        correct_pattern="SELECT id, order_id, net, cost FROM sales.invoices",
    ),
    ColumnPitfallHint(
        hint_id="finance_payables_no_supplier_id",
        tables=["finance.payables"],
        columns=["id", "due_at", "total", "outstanding"],
        trigger_keywords=["cong no phai tra", "phai tra nha cung cap", "so tien con lai"],
        rule_vi="Bảng `finance.payables` chỉ có 4 cột `(id, due_at, total, outstanding)` và KHÔNG có cột `supplier_id`; nếu chỉ kiểm tra công nợ âm/quá hạn thì truy vấn trực tiếp `finance.payables`, không tự viết `fp.supplier_id`.",
        wrong_pattern="SELECT fp.id, fp.supplier_id, fp.outstanding FROM finance.payables fp",
        correct_pattern="SELECT id, total, outstanding FROM finance.payables",
    ),
    ColumnPitfallHint(
        hint_id="rollup_tables_no_simulation_events_join",
        tables=["dashboard_cache.daily_retail", "dashboard_cache.daily_products", "dashboard_cache.daily_cash", "analytics.retail_daily"],
        columns=["day", "net_sales", "cogs"],
        trigger_keywords=["doanh thu", "gia von", "loi nhuan", "theo tung thang", "theo thang", "theo quy"],
        rule_vi="Các bảng tổng hợp `dashboard_cache.daily_retail`, `daily_products`, `daily_cash`, `analytics.retail_daily` ĐÃ CÓ sẵn cột `day`; TUYỆT ĐỐI KHÔNG JOIN với `simulation.events` (gây tích Descartes/timeout).",
        wrong_pattern="FROM dashboard_cache.daily_retail JOIN simulation.events e",
        correct_pattern="FROM dashboard_cache.daily_retail WHERE day >= DATE '2023-01-01' AND day < DATE '2024-01-01'",
    ),
    ColumnPitfallHint(
        hint_id="sales_returns_to_category_via_invoice_items",
        tables=["sales.returns", "sales.invoice_items", "master.products", "master.categories"],
        columns=["invoice_id", "line_no", "product_id", "quantity", "net"],
        trigger_keywords=["tra hang", "hoan tra", "don hoan", "tra lai"],
        rule_vi="Để thống kê hàng hoàn trả theo sản phẩm/ngành hàng, nối `sales.returns r JOIN sales.invoice_items ii ON ii.invoice_id = r.invoice_id AND ii.line_no = r.line_no JOIN master.products p ON p.id = ii.product_id JOIN master.categories c ON c.id = p.category_id` và tính số lượng bằng `SUM(r.quantity)` (không dùng `COUNT(*)`).",
        wrong_pattern="FROM sales.returns r JOIN sales.invoices i ON i.id = r.invoice_id",
        correct_pattern="FROM sales.returns r JOIN sales.invoice_items ii ON ii.invoice_id = r.invoice_id AND ii.line_no = r.line_no JOIN master.products p ON p.id = ii.product_id JOIN master.categories c ON c.id = p.category_id",
    ),
    ColumnPitfallHint(
        hint_id="existence_check_list_rows",
        tables=["procurement.purchase_orders", "master.products", "master.product_policies", "finance.payables", "finance.tax_settlements"],
        columns=["id"],
        trigger_keywords=["co don", "co san pham nao", "co khoan", "co hoa don nao", "nao ghi", "nao bi", "khong?"],
        rule_vi="Với câu hỏi kiểm tra tồn tại dạng 'Có ... nào ... không?' (không hỏi 'bao nhiêu'/'số lượng'), viết `SELECT <cột định danh, ...> FROM ... WHERE ...` để liệt kê bản ghi khớp (trả 0 dòng nếu không có), KHÔNG dùng `SELECT COUNT(*)` hay `SELECT EXISTS(...)`.",
        wrong_pattern="SELECT COUNT(*) FROM procurement.purchase_orders WHERE quantity <= 0",
        correct_pattern="SELECT id, supplier_id, product_id, quantity FROM procurement.purchase_orders WHERE quantity <= 0 ORDER BY id",
    ),
    ColumnPitfallHint(
        hint_id="customer_profiles_joined_on",
        tables=["master.customer_profiles", "master.customers"],
        columns=["customer_id", "joined_on", "status"],
        trigger_keywords=["ngay gia nhap", "gia nhap", "joined_on", "khach hang moi"],
        rule_vi="Cột ngày gia nhập `joined_on` thuộc về `master.customer_profiles(customer_id, joined_on, status, segment)`, KHÔNG thuộc `master.customers`.",
        wrong_pattern="SELECT id, joined_on FROM master.customers",
        correct_pattern="SELECT customer_id, joined_on, status FROM master.customer_profiles",
    ),
    ColumnPitfallHint(
        hint_id="product_policies_shelf_life_days",
        tables=["master.product_policies", "master.products"],
        columns=["product_id", "shelf_life_days"],
        trigger_keywords=["han su dung", "shelf_life", "shelf_life_days"],
        rule_vi="Cột hạn sử dụng `shelf_life_days` thuộc về `master.product_policies(product_id, shelf_life_days, ...)`, KHÔNG thuộc `master.products`; cần JOIN `master.products p JOIN master.product_policies mp ON mp.product_id = p.id`.",
        wrong_pattern="SELECT id, name FROM master.products WHERE shelf_life_days > 730",
        correct_pattern="SELECT p.id, p.name, mp.shelf_life_days FROM master.products p JOIN master.product_policies mp ON mp.product_id = p.id WHERE mp.shelf_life_days > 730",
    ),
    ColumnPitfallHint(
        hint_id="inventory_lots_join_product_and_alias_id",
        tables=["inventory.lots", "master.products", "inventory.warehouses"],
        columns=["id", "warehouse_id", "product_id", "quantity", "expires_on", "name"],
        trigger_keywords=["lo hang", "can han", "het han", "sap het han", "fefo"],
        rule_vi="Khi liệt kê lô hàng cận hạn từ `inventory.lots l`, ưu tiên `JOIN master.products p ON p.id = l.product_id` (và `JOIN inventory.warehouses w ON w.id = l.warehouse_id`) để hiển thị rõ tên sản phẩm và tên kho; BẮT BUỘC gắn alias `l.id` (không viết `SELECT id` gây nhập nhằng với `p.id`).",
        wrong_pattern="SELECT id, product_id, quantity, expires_on FROM inventory.lots",
        correct_pattern="SELECT l.id, w.name AS warehouse, p.name AS product, l.quantity, l.expires_on FROM inventory.lots l JOIN master.products p ON p.id = l.product_id JOIN inventory.warehouses w ON w.id = l.warehouse_id WHERE l.quantity > 0 ORDER BY l.expires_on ASC, l.id",
    ),
    ColumnPitfallHint(
        hint_id="products_unit_price_in_price_history",
        tables=["reference.price_history", "master.products"],
        columns=["product_id", "valid_from", "unit_price", "base_cost"],
        trigger_keywords=["don gia ban", "gia ban niem yet", "gia ban", "unit_price", "bang gia"],
        rule_vi="Bảng `master.products` chỉ có `(id, category_id, name, base_cost)` — KHÔNG có `unit_price` hay `base_price`; đơn giá bán niêm yết nằm ở `reference.price_history(product_id, valid_from, unit_cost, unit_price)` (lấy bản ghi `valid_from` mới nhất theo mỗi `product_id`).",
        wrong_pattern="SELECT id, name, unit_price FROM master.products",
        correct_pattern="WITH latest_price AS (SELECT DISTINCT ON (product_id) product_id, unit_price FROM reference.price_history ORDER BY product_id, valid_from DESC) SELECT p.id, p.name, lp.unit_price FROM master.products p JOIN latest_price lp ON lp.product_id = p.id ORDER BY lp.unit_price DESC LIMIT 10",
    ),
    ColumnPitfallHint(
        hint_id="customers_no_status_or_net_sales",
        tables=["master.customers", "master.customer_profiles", "analytics.customer_activity"],
        columns=["id", "name", "segment", "status", "joined_on", "visits"],
        trigger_keywords=["khach hang", "luot mua", "phan khuc khach hang", "hoat dong khach hang", "chi tieu thuan"],
        rule_vi="`master.customers` chỉ có `(id, name, segment)` — KHÔNG có `status` hay `joined_on`. `analytics.customer_activity` có `(id, name, segment, joined_on, status, visits, last_purchase)` — KHÔNG có `net_sales`/`net_spend`; để tính chi tiêu thuần của khách hàng phải tổng hợp `SUM(i.net)` từ `sales.invoices i JOIN sales.orders o ON o.id = i.order_id` theo `o.customer_id`.",
        wrong_pattern="SELECT COUNT(*) FROM master.customers WHERE status = 'ACTIVE'",
        correct_pattern="SELECT COUNT(*) AS customer_count FROM master.customers",
    ),
    ColumnPitfallHint(
        hint_id="lost_demand_join_via_order_id",
        tables=["sales.lost_demand", "simulation.events", "master.products"],
        columns=["order_id", "product_id", "requested", "available"],
        trigger_keywords=["nhu cau bi mat", "mat doanh so", "thieu hang", "lost_demand", "short_units"],
        rule_vi="Bảng `sales.lost_demand` có cột `(order_id, product_id, requested, available, reason)` — KHÔNG có cột `id`; để lọc thời gian phải JOIN `simulation.events e ON e.id = d.order_id` và tính lượng thiếu bằng `SUM(d.requested - d.available)`.",
        wrong_pattern="JOIN simulation.events e ON e.id = d.id",
        correct_pattern="JOIN simulation.events e ON e.id = d.order_id",
    ),
    ColumnPitfallHint(
        hint_id="profit_loss_direct_analytics_table",
        tables=["dashboard_cache.daily_retail", "finance.expenses", "simulation.events"],
        columns=["day", "net_sales", "cogs", "amount", "occurred_at"],
        trigger_keywords=["bao cao lai lo", "lai lo", "loi nhuan truoc thue", "p&l", "ty le chi phi tren doanh thu"],
        rule_vi="View `analytics.profit_loss` quét 34 triệu dòng sổ cái rất chậm (dễ timeout 15s). Để tính báo cáo lãi lỗ (doanh thu thuần, giá vốn, chi phí, lợi nhuận trước thuế) theo tháng/quý, tách 2 CTE nhanh: `rev` từ `dashboard_cache.daily_retail` (`SUM(net_sales), SUM(cogs)`) và `exp` từ `finance.expenses JOIN simulation.events e ON e.id = fe.id` (`SUM(fe.amount)`), rồi JOIN theo tháng/quý.",
        wrong_pattern="FROM analytics.profit_loss WHERE occurred_at >= ...",
        correct_pattern="WITH rev AS (SELECT DATE_TRUNC('month', day)::date AS month, SUM(net_sales) AS net_sales, SUM(cogs) AS cogs FROM dashboard_cache.daily_retail WHERE day >= DATE '2026-07-01' AND day < DATE '2026-10-01' GROUP BY 1), ex AS (SELECT DATE_TRUNC('month', e.occurred_at AT TIME ZONE 'Asia/Ho_Chi_Minh')::date AS month, SUM(fe.amount) AS expenses FROM finance.expenses fe JOIN simulation.events e ON e.id = fe.id WHERE e.occurred_at >= DATE '2026-07-01' AND e.occurred_at < DATE '2026-10-01' GROUP BY 1) SELECT rev.month, rev.net_sales, rev.cogs, COALESCE(ex.expenses, 0) AS expenses, rev.net_sales - rev.cogs - COALESCE(ex.expenses, 0) AS profit_before_income_tax FROM rev LEFT JOIN ex ON ex.month = rev.month ORDER BY rev.month",
    ),
    ColumnPitfallHint(
        hint_id="cash_flow_by_activity_direct",
        tables=["dashboard_cache.daily_account_activity"],
        columns=["day", "account_code", "event_kind", "debit", "credit"],
        trigger_keywords=["nhom hoat dong", "luu chuyen tien te", "dong tien theo nhom", "operating", "investing", "financing"],
        rule_vi="View `analytics.cash_flow` rất chậm (dễ timeout 15s); hãy tính dòng tiền theo loại hoạt động nhanh bằng `dashboard_cache.daily_account_activity` lọc `account_code IN ('CASH', 'BANK')` và nhóm theo `event_kind` (`SUM(debit - credit)`).",
        wrong_pattern="FROM analytics.cash_flow",
        correct_pattern="SELECT event_kind, SUM(debit - credit) AS net_cash_flow FROM dashboard_cache.daily_account_activity WHERE account_code IN ('CASH', 'BANK') AND day >= DATE '2026-01-01' AND day < DATE '2027-01-01' GROUP BY event_kind ORDER BY net_cash_flow DESC",
    ),
    ColumnPitfallHint(
        hint_id="daily_products_no_store_id",
        tables=["dashboard_cache.daily_products", "sales.invoice_items", "sales.invoices", "sales.orders"],
        columns=["day", "product_id", "store_id", "net_sales"],
        trigger_keywords=["moi cua hang", "tung cua hang", "cap cua hang", "cua hang va nganh hang", "san pham.*cua hang"],
        rule_vi="Bảng `dashboard_cache.daily_products` chỉ có `(day, product_id, units, sold_units, net_sales, cogs)` — KHÔNG có `store_id`; khi cần phân tích sản phẩm hoặc ngành hàng THEO TỪNG CỬA HÀNG, dùng `sales.invoice_items ii JOIN sales.invoices i ON i.id = ii.invoice_id JOIN sales.orders o ON o.id = i.order_id JOIN simulation.events e ON e.id = i.id`.",
        wrong_pattern="JOIN master.stores s ON s.id = dp.store_id",
        correct_pattern="FROM sales.invoice_items ii JOIN sales.invoices i ON i.id = ii.invoice_id JOIN sales.orders o ON o.id = i.order_id JOIN master.stores s ON s.id = o.store_id JOIN simulation.events e ON e.id = i.id",
    ),
    ColumnPitfallHint(
        hint_id="trial_balance_and_account_category",
        tables=["dashboard_cache.daily_account_activity"],
        columns=["account_category", "debit", "credit"],
        trigger_keywords=["can doi so phat sinh", "trial balance", "loai tai khoan", "tong no", "tong co"],
        rule_vi="View `accounting.trial_balance` rất chậm (dễ timeout 15s); hãy tính bảng cân đối số phát sinh theo loại tài khoản trực tiếp trên `dashboard_cache.daily_account_activity` bằng cột `account_category` (KHÔNG phải `category`): `SELECT account_category, SUM(debit), SUM(credit), SUM(debit - credit) FROM dashboard_cache.daily_account_activity GROUP BY account_category`.",
        wrong_pattern="SELECT category FROM dashboard_cache.daily_account_activity",
        correct_pattern="SELECT account_category, SUM(debit) AS total_debit, SUM(credit) AS total_credit, SUM(debit - credit) AS net_change FROM dashboard_cache.daily_account_activity GROUP BY account_category ORDER BY account_category",
    ),
    ColumnPitfallHint(
        hint_id="text_id_never_compare_to_date_and_returns_store",
        tables=["finance.tax_settlements", "procurement.purchase_orders", "sales.returns", "simulation.events"],
        columns=["id", "occurred_at", "invoice_id", "order_id", "store_id"],
        trigger_keywords=["quyet toan thue", "don dat mua", "hoan tien", "tra hang.*cua hang", "gia tri hang tra lai.*cua hang"],
        rule_vi="Cột `id` của `finance.tax_settlements`, `procurement.purchase_orders`, `sales.returns` có kiểu TEXT — TUYỆT ĐỐI KHÔNG so sánh `id >= DATE ...` (phải `JOIN simulation.events e ON e.id = t.id` lọc `e.occurred_at`). Ngoài ra `sales.returns` KHÔNG có `store_id` (nối `sales.invoices i ON i.id = r.invoice_id JOIN sales.orders o ON o.id = i.order_id` để lấy `o.store_id`).",
        wrong_pattern="WHERE r.id >= DATE '2026-01-01'",
        correct_pattern="JOIN simulation.events e ON e.id = r.id WHERE e.occurred_at >= DATE '2026-01-01'",
    ),
    ColumnPitfallHint(
        hint_id="multi_fact_separate_ctes_anti_fanout",
        tables=["dashboard_cache.daily_retail", "dashboard_cache.daily_products", "sales.returns", "sales.lost_demand", "hr.employees"],
        columns=["store_id", "product_id", "net_sales", "net"],
        trigger_keywords=["ty le hoan tra", "ty le tra hang", "tranh nhan ban", "vua co doanh thu", "trung binh moi nhan vien", "ton cham", "30 ngay ban"],
        rule_vi="TUYỆT ĐỐI KHÔNG JOIN trực tiếp `dashboard_cache.daily_retail`/`daily_products` với `sales.returns`, `sales.lost_demand`, `inventory.balances` hoặc `hr.employees` trong cùng 1 SELECT (gây nhân bản dòng Fan-Out hàng nghìn lần). PHẢI tách thành 2 CTE tổng hợp độc lập theo `product_id`/`store_id` trước rồi mới JOIN hai CTE lại.",
        wrong_pattern="FROM sales.returns r JOIN dashboard_cache.daily_products dp ON dp.product_id = p.id",
        correct_pattern="WITH sales_cte AS (SELECT product_id, SUM(net_sales) AS net_sales FROM dashboard_cache.daily_products WHERE ... GROUP BY product_id), ret_cte AS (SELECT ii.product_id, SUM(r.net) AS return_net FROM sales.returns r JOIN sales.invoice_items ii ON ... GROUP BY ii.product_id) SELECT ... FROM sales_cte JOIN ret_cte ...",
    ),
)

VERIFIED_TEMPORAL_RULES: tuple[TemporalRuleV2, ...] = (
    TemporalRuleV2(
        rule_id="pg_date_trunc_for_period_grouping",
        trigger_keywords=["theo thang", "tung thang", "theo quy", "tung quy", "theo tuan", "tung tuan", "hang thang"],
        rule_vi="Gộp theo tuần/tháng/quý trên PostgreSQL dùng `DATE_TRUNC('month'|'week'|'quarter', col)::date`, KHÔNG dùng `EXTRACT(MONTH/WEEK ...)`.",
        sql_convention="DATE_TRUNC('month', day)::date",
    ),
    TemporalRuleV2(
        rule_id="pg_half_open_date_bounds",
        trigger_keywords=["thang ", "quy ", "nam 202", "q1/", "q2/", "q3/", "q4/", "t1/", "t10/", "t11/", "t12/"],
        rule_vi="Lọc khoảng tháng/quý/năm ưu tiên khoảng nửa mở `>= 'YYYY-MM-01' AND < 'YYYY-MM-01'` (Quý 1: 01-01..04-01, Quý 2: 04-01..07-01, Quý 3: 07-01..10-01, Quý 4: 10-01..năm sau-01-01).",
        sql_convention="day >= '2026-07-01' AND day < '2026-10-01'",
    ),
    TemporalRuleV2(
        rule_id="event_time_join_simulation_events",
        trigger_keywords=["don hang", "hoa don", "tra hang", "thieu hang", "nhap kho", "dieu chinh", "chi phi", "don mua", "don dat mua", "quyet toan thue", "thue"],
        rule_vi="Các bảng chứng từ (`sales.orders`, `sales.invoices`, `sales.returns`, `finance.expenses`, `finance.tax_settlements`, `procurement.purchase_orders`, `procurement.goods_receipts`, `inventory.adjustments`) không có cột ngày — phải JOIN `simulation.events e ON e.id = t.id` (riêng `sales.lost_demand d` nối bằng `e.id = d.order_id`) và lọc theo `e.occurred_at`.",
        sql_convention="JOIN simulation.events e ON e.id = o.id WHERE e.occurred_at >= ...",
    ),
)


class BusinessRetrieverV2:
    """Retrieves verified business concepts, column pitfalls, and temporal rules via lexical + TF-IDF cosine."""

    def __init__(
        self,
        glossary: BusinessGlossary,
        catalog: SchemaCatalog | None = None,
        *,
        extra_concepts: Iterable[BusinessConceptV2] = (),
        column_pitfalls: Iterable[ColumnPitfallHint] = VERIFIED_COLUMN_PITFALLS,
        temporal_rules: Iterable[TemporalRuleV2] = VERIFIED_TEMPORAL_RULES,
    ) -> None:
        self.glossary = glossary
        self.catalog = catalog
        allowed_tables = set(catalog.tables.keys()) if catalog is not None else None

        # Convert all v1 verified glossary entries into BusinessConceptV2
        concepts: list[BusinessConceptV2] = []
        for entry in glossary.entries:
            tables = [t for t in entry.tables if allowed_tables is None or t in allowed_tables]
            concepts.append(
                BusinessConceptV2(
                    concept_id=entry.term_id,
                    name=entry.canonical_vi,
                    synonyms=list(entry.synonyms),
                    definition=entry.business_rule,
                    formula=entry.sql_formula,
                    anti_pitfalls=entry.anti_pitfalls,
                    required_tables=tables,
                    required_columns=list(entry.columns),
                    source="vn_text2sql_v1_business_glossary",
                    verified=True,
                )
            )
        for c in extra_concepts:
            if c.verified:
                concepts.append(c)

        self.concepts: list[BusinessConceptV2] = [c for c in concepts if c.verified]
        self.column_pitfalls: list[ColumnPitfallHint] = [
            p
            for p in column_pitfalls
            if p.verified and (allowed_tables is None or any(t in allowed_tables for t in p.tables))
        ]
        self.temporal_rules: list[TemporalRuleV2] = [r for r in temporal_rules if r.verified]

        # Build TF-IDF index over verified business concepts for semantic/lexical scoring
        self._concept_docs = [
            normalize_vi(
                f"{c.name} {' '.join(c.synonyms)} {c.definition} {' '.join(c.required_tables)} {' '.join(c.required_columns)}"
            )
            for c in self.concepts
        ]
        self._vec = TfidfVectorizer(ngram_range=(1, 2), min_df=1)
        self._mat = self._vec.fit_transform(self._concept_docs) if self._concept_docs else None

    def retrieve_concepts(self, question_vi: str, *, top_k: int = 5) -> list[BusinessConceptV2]:
        """Return top-k verified business concepts matching the question."""
        if not self.concepts or top_k <= 0:
            return []
        q_norm = normalize_vi(question_vi)
        if not q_norm:
            return []

        # Combine exact/synonym match score from v1 BusinessGlossary + TF-IDF cosine over definitions
        v1_hits = {h["entry"].term_id: float(h["score"]) for h in self.glossary.match_terms(question_vi, top_k=len(self.concepts))}  # type: ignore[attr-defined]
        cos_scores = (
            cosine_similarity(self._vec.transform([q_norm]), self._mat).ravel()
            if self._mat is not None
            else np.zeros(len(self.concepts))
        )

        scored: list[tuple[float, BusinessConceptV2]] = []
        for idx, concept in enumerate(self.concepts):
            if not concept.verified:
                continue
            syn_score = v1_hits.get(concept.concept_id, 0.0)
            if syn_score == 0.0:
                # Check synonym hits for any extra verified concepts not in v1 glossary
                for syn in concept.synonyms:
                    sn = normalize_vi(syn)
                    if sn and re.search(rf"(?<![a-z0-9]){re.escape(sn)}(?![a-z0-9])", q_norm):
                        syn_score = max(syn_score, 1.0 + 0.05 * len(sn))
            sem_score = float(cos_scores[idx])
            total = syn_score + (0.85 * sem_score if sem_score >= 0.14 else 0.0)
            if total >= 0.25:
                scored.append((total, concept.model_copy(update={"relevance_score": round(total, 4)})))

        scored.sort(key=lambda pair: (-pair[0], pair[1].concept_id))
        return [c for _, c in scored[:top_k]]

    def retrieve_column_pitfalls(
        self,
        question_vi: str,
        candidate_tables: Iterable[str],
        *,
        top_k: int = 6,
    ) -> list[ColumnPitfallHint]:
        """Return verified column-level anti-pitfall hints relevant to the question and candidate tables."""
        if top_k <= 0:
            return []
        q_norm = normalize_vi(question_vi)
        tbl_set = set(candidate_tables)
        hits: list[tuple[int, ColumnPitfallHint]] = []
        for hint in self.column_pitfalls:
            if not hint.verified:
                continue
            tbl_overlap = sum(1 for t in hint.tables if t in tbl_set)
            kw_hits = sum(1 for kw in hint.trigger_keywords if normalize_vi(kw) in q_norm)
            if kw_hits > 0 or (tbl_overlap > 0 and tbl_overlap == len(hint.tables)):
                priority = kw_hits * 3 + tbl_overlap
                hits.append((priority, hint))
        hits.sort(key=lambda pair: (-pair[0], pair[1].hint_id))
        return [h for _, h in hits[:top_k]]

    def retrieve_temporal_rules(
        self,
        question_vi: str,
        candidate_tables: Iterable[str],
    ) -> list[TemporalRuleV2]:
        """Return verified PostgreSQL temporal conventions triggered by the question."""
        q_norm = normalize_vi(question_vi)
        tbl_set = set(candidate_tables)
        out: list[TemporalRuleV2] = []
        for rule in self.temporal_rules:
            if not rule.verified:
                continue
            kw_hit = any(normalize_vi(kw) in q_norm for kw in rule.trigger_keywords)
            if rule.rule_id == "event_time_join_simulation_events":
                # Only suggest simulation.events JOIN if at least one raw event-table is in candidates
                # (never suggest it when only daily rollup tables are targeted, preventing cross-join timeouts).
                has_event_tbl = any(
                    t.startswith(("sales.", "finance.", "procurement.")) or t == "inventory.adjustments"
                    for t in tbl_set
                )
                if has_event_tbl and (kw_hit or "simulation.events" in tbl_set):
                    out.append(rule)
            elif kw_hit:
                out.append(rule)
        return out
