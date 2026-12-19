### 1. VNR_ST_033 | cat=single_table | err=wrong_result | valid=True | colinv=False | sub=False
- Q: Số dư hiện tại của tài khoản CASH là bao nhiêu?
- Gold: SELECT account_code, balance FROM accounting.balance_cache WHERE account_code = 'CASH'
- Pred: SELECT balance FROM accounting.balance_cache WHERE account_code = 'CASH'
- ErrMsg: None
- Linked: ['accounting.balance_cache', 'accounting.accounts', 'dashboard_cache.daily_cash', 'dashboard_cache.daily_account_activity', 'accounting.trial_balance', 'master.stores', 'finance.expenses', 'simulation.events', 'dashboard_cache.daily_retail', 'sales.orders']
- G: [{'account_code': 'CASH', 'balance': 377324893}] | P: [{'balance': 258784251}]

### 2. VNR_ST_034 | cat=single_table | err=wrong_result | valid=True | colinv=False | sub=False
- Q: Số dư hiện tại của tài khoản BANK là bao nhiêu?
- Gold: SELECT account_code, balance FROM accounting.balance_cache WHERE account_code = 'BANK'
- Pred: SELECT balance FROM accounting.balance_cache WHERE account_code = 'BANK'
- ErrMsg: None
- Linked: ['accounting.balance_cache', 'accounting.accounts', 'dashboard_cache.daily_cash', 'dashboard_cache.daily_account_activity', 'accounting.trial_balance', 'master.stores', 'finance.expenses', 'simulation.events', 'dashboard_cache.daily_retail', 'sales.orders']
- G: [{'account_code': 'BANK', 'balance': 285603786801}] | P: [{'balance': 285329441503}]

### 3. VNR_ST_035 | cat=single_table | err=wrong_result | valid=True | colinv=False | sub=False
- Q: Số dư hiện tại của tài khoản AR là bao nhiêu?
- Gold: SELECT account_code, balance FROM accounting.balance_cache WHERE account_code = 'AR'
- Pred: SELECT SUM(balance) AS ar_balance FROM accounting.balance_cache WHERE account_code = 'AR'
- ErrMsg: None
- Linked: ['accounting.balance_cache', 'analytics.known_obligations', 'accounting.accounts', 'dashboard_cache.daily_account_activity', 'master.stores', 'accounting.trial_balance', 'dashboard_cache.daily_cash', 'dashboard_cache.daily_retail', 'sales.orders', 'inventory.balances']
- G: [{'account_code': 'AR', 'balance': 1321771363}] | P: [{'ar_balance': 1309481613.0}]

### 4. VNR_ST_036 | cat=single_table | err=wrong_result | valid=True | colinv=False | sub=False
- Q: Số dư hiện tại của tài khoản AP là bao nhiêu?
- Gold: SELECT account_code, balance FROM accounting.balance_cache WHERE account_code = 'AP'
- Pred: SELECT balance FROM accounting.balance_cache WHERE account_code = 'AP'
- ErrMsg: None
- Linked: ['finance.payables', 'procurement.purchase_orders', 'procurement.goods_receipts', 'accounting.balance_cache', 'master.suppliers', 'accounting.accounts', 'dashboard_cache.daily_account_activity', 'simulation.events', 'procurement.supplier_invoices', 'master.stores']
- G: [{'account_code': 'AP', 'balance': -14758257432}] | P: [{'balance': -14628883271}]

### 5. VNR_ST_038 | cat=single_table | err=wrong_result | valid=True | colinv=False | sub=False
- Q: Danh sách tài sản cố định, nguyên giá và số tháng khấu hao của các cửa hàng.
- Gold: SELECT id, store_id, name, cost, useful_months FROM accounting.assets ORDER BY id
- Pred: SELECT a.name AS asset_name, ac.quantity, ac.assumed_unit_cost, ac.allocation_basis, a.cost, a.useful_months FROM accounting.assets AS a JOIN accounting.asset_components AS ac ON a.id = ac.asset_id JOIN master.stores AS s ON a.store_id = s.id WHERE s.name IN ('Cửa hàng Q.1 — Bến Nghé', 'Cửa hàng Q.3 — Võ Thị Sáu', 'Cửa hàng Q.5 — Chợ Lớn', 'Cửa hàng Q.7 — Phú Mỹ Hưng', 'Cửa hàng Bình Thạnh — Hàng Xanh', 'Cửa hàng Phú Nhuận — Phan Xích Long', 'Cửa hàng Tân Bình — Cộng Hòa', 'Cửa hàng Gò Vấp — Quang Trung', 'Cửa hàng TP. Thủ Đức — Thảo Điền', 'Cửa hàng Q.10 — Ba Tháng Hai') ORDER BY a.name
- ErrMsg: None
- Linked: ['accounting.balance_cache', 'accounting.trial_balance', 'accounting.accounts', 'accounting.assets', 'accounting.depreciation', 'master.stores', 'dashboard_cache.daily_retail', 'dashboard_cache.daily_account_activity', 'accounting.asset_components', 'accounting.asset_details']
- G: [{'id': 'asset:1', 'store_id': 1, 'name': 'Thiết bị cửa hàng mô phỏng', 'cost': 120000000, 'useful_months': 60}, {'id': 'asset:10', 'store_id': 10, 'name': 'Thiết bị cửa hàng mô phỏng', 'cost': 120000000, 'useful_months': 60}] | P: [{'asset_name': 'Thiết bị cửa hàng mô phỏng', 'quantity': 2, 'assumed_unit_cost': 18000000, 'allocation_basis': 'MODEL_ALLOCATION_V1: phân bổ giả định từ gói 120 triệu; không phải chứng từ mua riêng', 'cost': 120000000, 'useful_months': 60}, {'asset_name': 'Thiết bị cửa hàng mô phỏng', 'quantity': 1, 'assumed_unit_cost': 12000000, 'allocation_basis': 'MODEL_ALLOCATION_V1: phân bổ giả định từ gói 120 triệu; không phải chứng từ mua riêng', 'cost': 120000000, 'useful_months': 60}]

### 6. VNR_ST_045 | cat=single_table | err=wrong_result | valid=True | colinv=False | sub=False
- Q: Xem 10 ngày có tổng tiền thu vào lớn nhất trong bảng dòng tiền ngày.
- Gold: SELECT day, inflow, outflow FROM dashboard_cache.daily_cash ORDER BY inflow DESC, day LIMIT 10
- Pred: SELECT day, SUM(inflow) AS total_inflow FROM dashboard_cache.daily_cash GROUP BY day ORDER BY total_inflow DESC LIMIT 10
- ErrMsg: None
- Linked: ['dashboard_cache.daily_cash', 'dashboard_cache.daily_retail', 'dashboard_cache.daily_products', 'master.stores', 'finance.refund_payables', 'dashboard_cache.daily_account_activity', 'sales.invoice_items', 'master.products', 'sales.orders', 'inventory.balances']
- G: [{'day': '2023-12-24', 'inflow': 2683543569, 'outflow': 1110718119}, {'day': '2025-01-25', 'inflow': 2662888336, 'outflow': 503606420}] | P: [{'day': '2023-12-24', 'total_inflow': 2683543569.0}, {'day': '2025-01-25', 'total_inflow': 2662888336.0}]

### 7. VNR_MJ_079 | cat=multi_table_join | err=wrong_result | valid=True | colinv=False | sub=False
- Q: Kiểm tra tên sản phẩm, số lượng tồn và giá trị tồn kho hiện tại tại cửa hàng Q.1 Bến Nghé.
- Gold: SELECT p.name AS product, b.quantity, b.reserved, b.value FROM inventory.balances b JOIN master.stores s ON s.id = b.warehouse_id JOIN master.products p ON p.id = b.product_id WHERE s.id = 1 ORDER BY b.value DESC, p.id
- Pred: SELECT p.name AS product, b.quantity AS quantity, b.value AS value FROM inventory.balances AS b JOIN master.products AS p ON p.id = b.product_id JOIN master.stores AS s ON s.id = b.warehouse_id WHERE s.name = 'Cửa hàng Q.1 — Bến Nghé'
- ErrMsg: None
- Linked: ['inventory.balances', 'master.stores', 'master.products', 'dashboard_cache.daily_retail', 'sales.orders', 'dashboard_cache.daily_products', 'master.categories', 'simulation.events', 'inventory.warehouses', 'inventory.lots']
- G: [{'product': 'Hạt điều rang muối hộp 250 g', 'quantity': 644, 'reserved': 4, 'value': 111871089}, {'product': 'Bánh xốp socola gói 200 g', 'quantity': 433, 'reserved': 12, 'value': 66722746}] | P: [{'product': 'Gạo thơm ST25 túi 5 kg', 'quantity': 157, 'value': 15306479}, {'product': 'Mì ăn liền tôm chua cay thùng 30 gói', 'quantity': 188, 'value': 12014280}]

### 8. VNR_MJ_080 | cat=multi_table_join | err=wrong_result | valid=True | colinv=False | sub=False
- Q: Kiểm tra tên sản phẩm, số lượng tồn và giá trị tồn kho hiện tại tại cửa hàng Q.5 Chợ Lớn.
- Gold: SELECT p.name AS product, b.quantity, b.reserved, b.value FROM inventory.balances b JOIN master.stores s ON s.id = b.warehouse_id JOIN master.products p ON p.id = b.product_id WHERE s.id = 3 ORDER BY b.value DESC, p.id
- Pred: SELECT p.name AS product, b.quantity AS quantity, b.value AS value FROM inventory.balances AS b JOIN master.products AS p ON p.id = b.product_id JOIN master.stores AS s ON s.id = b.warehouse_id WHERE s.name = 'Cửa hàng Q.5 — Chợ Lớn'
- ErrMsg: None
- Linked: ['master.stores', 'inventory.balances', 'master.products', 'dashboard_cache.daily_retail', 'dashboard_cache.daily_products', 'master.categories', 'accounting.balance_cache', 'sales.orders', 'inventory.lots', 'procurement.purchase_orders']
- G: [{'product': 'Hạt điều rang muối hộp 250 g', 'quantity': 280, 'reserved': 12, 'value': 48642770}, {'product': 'Nếp cái hoa vàng túi 2 kg', 'quantity': 511, 'reserved': 7, 'value': 45533940}] | P: [{'product': 'Gạo thơm ST25 túi 5 kg', 'quantity': 343, 'value': 33497101}, {'product': 'Mì ăn liền tôm chua cay thùng 30 gói', 'quantity': 105, 'value': 6701415}]

### 9. VNR_MJ_081 | cat=multi_table_join | err=wrong_result | valid=True | colinv=False | sub=False
- Q: Kiểm tra tên sản phẩm, số lượng tồn và giá trị tồn kho hiện tại tại cửa hàng Hàng Xanh.
- Gold: SELECT p.name AS product, b.quantity, b.reserved, b.value FROM inventory.balances b JOIN master.stores s ON s.id = b.warehouse_id JOIN master.products p ON p.id = b.product_id WHERE s.id = 5 ORDER BY b.value DESC, p.id
- Pred: SELECT p.name AS product, b.quantity AS quantity, b.value AS value FROM inventory.balances AS b JOIN master.products AS p ON p.id = b.product_id WHERE b.warehouse_id = (SELECT id FROM master.stores WHERE name = 'Cửa hàng Bình Thạnh — Hàng Xanh')
- ErrMsg: None
- Linked: ['master.stores', 'inventory.balances', 'master.products', 'dashboard_cache.daily_retail', 'dashboard_cache.daily_products', 'master.categories', 'accounting.balance_cache', 'sales.orders', 'inventory.lots', 'procurement.purchase_orders']
- G: [{'product': 'Hủ tiếu Nam Vang khô gói 500 g', 'quantity': 353, 'reserved': 4, 'value': 99992805}, {'product': 'Bánh xốp socola gói 200 g', 'quantity': 345, 'reserved': 12, 'value': 53162602}] | P: [{'product': 'Gạo thơm ST25 túi 5 kg', 'quantity': 90, 'value': 8774526}, {'product': 'Mì ăn liền tôm chua cay thùng 30 gói', 'quantity': 275, 'value': 17551276}]

### 10. VNR_MJ_082 | cat=multi_table_join | err=wrong_result | valid=True | colinv=False | sub=False
- Q: Kiểm tra tên sản phẩm, số lượng tồn và giá trị tồn kho hiện tại tại cửa hàng Phan Xích Long.
- Gold: SELECT p.name AS product, b.quantity, b.reserved, b.value FROM inventory.balances b JOIN master.stores s ON s.id = b.warehouse_id JOIN master.products p ON p.id = b.product_id WHERE s.id = 6 ORDER BY b.value DESC, p.id
- Pred: SELECT p.name AS product, b.quantity AS quantity, b.value AS value FROM inventory.balances AS b JOIN master.products AS p ON p.id = b.product_id JOIN master.stores AS s ON s.id = b.warehouse_id WHERE s.name = 'Cửa hàng Phú Nhuận — Phan Xích Long'
- ErrMsg: None
- Linked: ['master.stores', 'inventory.balances', 'master.products', 'dashboard_cache.daily_retail', 'inventory.lots', 'dashboard_cache.daily_products', 'master.categories', 'sales.orders', 'procurement.purchase_orders', 'accounting.asset_details']
- G: [{'product': 'Hạt điều rang muối hộp 250 g', 'quantity': 574, 'reserved': 12, 'value': 99725752}, {'product': 'Bánh xốp socola gói 200 g', 'quantity': 617, 'reserved': 13, 'value': 95082168}] | P: [{'product': 'Gạo thơm ST25 túi 5 kg', 'quantity': 230, 'value': 22462835}, {'product': 'Mì ăn liền tôm chua cay thùng 30 gói', 'quantity': 107, 'value': 6829056}]

### 11. VNR_MJ_089 | cat=multi_table_join | err=wrong_result | valid=True | colinv=False | sub=False
- Q: Thống kê số phiếu điều chỉnh kho và tổng giá trị hao hụt theo tên cửa hàng.
- Gold: SELECT s.name AS store, COUNT(*) AS adjustments, SUM(a.value) AS total_value FROM inventory.adjustments a JOIN master.stores s ON s.id = a.warehouse_id GROUP BY s.id, s.name ORDER BY adjustments DESC
- Pred: SELECT w.name AS warehouse, COUNT(a.id) AS adjustment_count, SUM(a.value) AS total_loss FROM inventory.adjustments AS a JOIN inventory.warehouses AS w ON a.warehouse_id = w.id GROUP BY w.id, w.name ORDER BY total_loss DESC
- ErrMsg: None
- Linked: ['inventory.adjustments', 'inventory.balances', 'hr.employees', 'master.stores', 'dashboard_cache.daily_products', 'inventory.warehouses', 'dashboard_cache.daily_retail', 'simulation.events', 'master.products', 'sales.orders']
- G: [{'store': 'Cửa hàng Q.7 — Phú Mỹ Hưng', 'adjustments': 315, 'total_value': 1319758817.0}, {'store': 'Cửa hàng Q.1 — Bến Nghé', 'adjustments': 312, 'total_value': 1467103913.0}] | P: [{'warehouse': 'Kho Cửa hàng TP. Thủ Đức — Thảo Điền', 'adjustment_count': 313, 'total_loss': 1507836142.0}, {'warehouse': 'Kho Cửa hàng Phú Nhuận — Phan Xích Long', 'adjustment_count': 301, 'total_loss': 1485840726.0}]

### 12. VNR_MJ_100 | cat=multi_table_join | err=schema_qualification_error | valid=False | colinv=False | sub=False
- Q: Tổng giá trị hóa đơn nhà cung cấp kèm kỳ hạn thanh toán của từng nhà cung cấp.
- Gold: SELECT sup.name AS supplier, sup.terms_days, COUNT(*) AS inv_count, SUM(si.amount) AS total_amount FROM procurement.supplier_invoices si JOIN procurement.goods_receipts gr ON gr.id = si.id JOIN procurement.purchase_orders po ON po.id = gr.purchase_id JOIN master.suppliers sup ON sup.id = po.supplier_id GROUP BY sup.id, sup.name, sup.terms_days ORDER BY total_amount DESC
- Pred: SELECT sup.name AS supplier, SUM(si.amount) AS si_amount, sup.terms_days FROM procurement.supplier_invoices si JOIN master.suppliers sup ON sup.id = si.supplier_id GROUP BY sup.id, sup.name ORDER BY si_amount DESC
- ErrMsg: Cột hoặc bảng không khớp lược đồ: Unknown column: supplier_id
- Linked: ['master.suppliers', 'procurement.supplier_directory', 'procurement.purchase_orders', 'procurement.goods_receipts', 'simulation.events', 'procurement.supplier_invoices', 'finance.payables', 'master.supplier_profiles', 'procurement.purchase_units', 'master.stores']
- G: [{'supplier': 'Công ty Phân phối Việt Khang', 'terms_days': 14, 'inv_count': 9468, 'total_amount': 279407307751.0}, {'supplier': 'Công ty Phân phối Bình An', 'terms_days': 14, 'inv_count': 9778, 'total_amount': 244825098283.0}] | P: []

### 13. VNR_AG_132 | cat=aggregation_having | err=wrong_result | valid=True | colinv=False | sub=False
- Q: Những cửa hàng nào đạt doanh thu thuần quý 3/2026 dưới 11 tỷ đồng?
- Gold: SELECT s.name AS store, SUM(d.net_sales) AS net_sales FROM dashboard_cache.daily_retail d JOIN master.stores s ON s.id = d.store_id WHERE d.day >= DATE '2026-07-01' AND d.day < DATE '2026-10-01' GROUP BY s.id, s.name HAVING SUM(d.net_sales) < 11000000000 ORDER BY net_sales ASC
- Pred: SELECT s.name AS store FROM dashboard_cache.daily_retail AS d JOIN master.stores AS s ON s.id = d.store_id WHERE d.day >= CAST('2026-07-01' AS DATE) AND d.day < CAST('2026-10-01' AS DATE) GROUP BY s.id, s.name HAVING SUM(d.net_sales) < 11000000000
- ErrMsg: None
- Linked: ['dashboard_cache.daily_retail', 'dashboard_cache.daily_products', 'master.stores', 'hr.employees', 'analytics.customer_activity', 'finance.expenses', 'master.product_policies', 'simulation.events', 'master.products', 'sales.orders']
- G: [{'store': 'Cửa hàng Q.7 — Phú Mỹ Hưng', 'net_sales': 8686062600.0}, {'store': 'Cửa hàng Phú Nhuận — Phan Xích Long', 'net_sales': 8797255220.0}] | P: [{'store': 'Cửa hàng Q.10 — Ba Tháng Hai'}, {'store': 'Cửa hàng Q.3 — Võ Thị Sáu'}]

### 14. VNR_AG_134 | cat=aggregation_having | err=wrong_result | valid=True | colinv=False | sub=False
- Q: Những cửa hàng nào đạt doanh thu thuần quý 3/2026 dưới 12 tỷ đồng?
- Gold: SELECT s.name AS store, SUM(d.net_sales) AS net_sales FROM dashboard_cache.daily_retail d JOIN master.stores s ON s.id = d.store_id WHERE d.day >= DATE '2026-07-01' AND d.day < DATE '2026-10-01' GROUP BY s.id, s.name HAVING SUM(d.net_sales) < 12000000000 ORDER BY net_sales ASC
- Pred: SELECT s.name AS store, SUM(d.net_sales) AS net_sales FROM dashboard_cache.daily_retail AS d JOIN master.stores AS s ON s.id = d.store_id WHERE d.day >= CAST('2026-04-01' AS DATE) AND d.day < CAST('2026-07-01' AS DATE) GROUP BY s.id, s.name HAVING SUM(d.net_sales) < 1200000000
- ErrMsg: None
- Linked: ['dashboard_cache.daily_retail', 'dashboard_cache.daily_products', 'master.stores', 'hr.employees', 'analytics.customer_activity', 'finance.expenses', 'master.product_policies', 'simulation.events', 'master.products', 'sales.orders']
- G: [{'store': 'Cửa hàng Q.7 — Phú Mỹ Hưng', 'net_sales': 8686062600.0}, {'store': 'Cửa hàng Phú Nhuận — Phan Xích Long', 'net_sales': 8797255220.0}] | P: []

### 15. VNR_AG_136 | cat=aggregation_having | err=wrong_result | valid=True | colinv=False | sub=False
- Q: Những cửa hàng nào đạt doanh thu thuần quý 3/2026 dưới 13 tỷ đồng?
- Gold: SELECT s.name AS store, SUM(d.net_sales) AS net_sales FROM dashboard_cache.daily_retail d JOIN master.stores s ON s.id = d.store_id WHERE d.day >= DATE '2026-07-01' AND d.day < DATE '2026-10-01' GROUP BY s.id, s.name HAVING SUM(d.net_sales) < 13000000000 ORDER BY net_sales ASC
- Pred: SELECT s.name AS store, SUM(d.net_sales) AS net_sales FROM dashboard_cache.daily_retail AS d JOIN master.stores AS s ON s.id = d.store_id WHERE d.day >= CAST('2026-04-01' AS DATE) AND d.day < CAST('2026-07-01' AS DATE) GROUP BY s.id, s.name HAVING SUM(d.net_sales) < 1300000000
- ErrMsg: None
- Linked: ['dashboard_cache.daily_retail', 'dashboard_cache.daily_products', 'master.stores', 'hr.employees', 'analytics.customer_activity', 'finance.expenses', 'master.product_policies', 'simulation.events', 'master.products', 'sales.orders']
- G: [{'store': 'Cửa hàng Q.7 — Phú Mỹ Hưng', 'net_sales': 8686062600.0}, {'store': 'Cửa hàng Phú Nhuận — Phan Xích Long', 'net_sales': 8797255220.0}] | P: []

### 16. VNR_AG_141 | cat=aggregation_having | err=schema_qualification_error | valid=False | colinv=False | sub=False
- Q: Những sản phẩm nào có doanh thu thuần tháng 11/2026 vượt 200 triệu đồng?
- Gold: SELECT p.name AS product, SUM(dp.net_sales) AS net_sales FROM dashboard_cache.daily_products dp JOIN master.products p ON p.id = dp.product_id WHERE dp.day >= DATE '2026-11-01' AND dp.day < DATE '2026-12-01' GROUP BY p.id, p.name HAVING SUM(dp.net_sales) > 200000000 ORDER BY net_sales DESC
- Pred: SELECT p.name AS product, SUM(d.net_sales) AS total_net_sales FROM dashboard_cache.daily_retail d JOIN master.products p ON p.id = d.product_id WHERE d.day >= DATE '2026-11-01' AND d.day < DATE '2026-12-01' GROUP BY p.id, p.name HAVING SUM(d.net_sales) > 200000000 ORDER BY total_net_sales DESC
- ErrMsg: Cột hoặc bảng không khớp lược đồ: Unknown column: product_id
- Linked: ['dashboard_cache.daily_products', 'dashboard_cache.daily_retail', 'sales.invoice_items', 'master.products', 'master.categories', 'accounting.assets', 'sales.invoices', 'simulation.events', 'master.stores', 'sales.returns']
- G: [{'product': 'Hủ tiếu Nam Vang khô gói 500 g', 'net_sales': 3503085150.0}, {'product': 'Hạt điều rang muối hộp 250 g', 'net_sales': 2596243590.0}] | P: []

### 17. VNR_AG_142 | cat=aggregation_having | err=wrong_result | valid=True | colinv=False | sub=False
- Q: Những sản phẩm nào có doanh thu thuần tháng 11/2026 vượt 500 triệu đồng?
- Gold: SELECT p.name AS product, SUM(dp.net_sales) AS net_sales FROM dashboard_cache.daily_products dp JOIN master.products p ON p.id = dp.product_id WHERE dp.day >= DATE '2026-11-01' AND dp.day < DATE '2026-12-01' GROUP BY p.id, p.name HAVING SUM(dp.net_sales) > 500000000 ORDER BY net_sales DESC
- Pred: SELECT p.name AS product, SUM(dp.sold_units) AS sold_units FROM dashboard_cache.daily_products AS dp JOIN master.products AS p ON p.id = dp.product_id WHERE dp.day >= CAST('2026-11-01' AS DATE) AND dp.day < CAST('2026-12-01' AS DATE) GROUP BY p.id, p.name HAVING SUM(dp.sold_units) >= 500 ORDER BY sold_units DESC
- ErrMsg: None
- Linked: ['dashboard_cache.daily_products', 'dashboard_cache.daily_retail', 'sales.invoice_items', 'master.products', 'master.categories', 'accounting.assets', 'sales.invoices', 'simulation.events', 'master.stores', 'sales.returns']
- G: [{'product': 'Hủ tiếu Nam Vang khô gói 500 g', 'net_sales': 3503085150.0}, {'product': 'Hạt điều rang muối hộp 250 g', 'net_sales': 2596243590.0}] | P: [{'product': 'Gạo thơm ST25 túi 5 kg', 'sold_units': 13627.0}, {'product': 'Dầu ăn thực vật chai 1 lít', 'sold_units': 12785.0}]

### 18. VNR_AG_143 | cat=aggregation_having | err=wrong_result | valid=True | colinv=False | sub=False
- Q: Những sản phẩm nào có doanh thu thuần tháng 11/2026 vượt 800 triệu đồng?
- Gold: SELECT p.name AS product, SUM(dp.net_sales) AS net_sales FROM dashboard_cache.daily_products dp JOIN master.products p ON p.id = dp.product_id WHERE dp.day >= DATE '2026-11-01' AND dp.day < DATE '2026-12-01' GROUP BY p.id, p.name HAVING SUM(dp.net_sales) > 800000000 ORDER BY net_sales DESC
- Pred: SELECT p.name AS product, SUM(dp.net_sales) AS net_sales FROM dashboard_cache.daily_products AS dp JOIN master.products AS p ON p.id = dp.product_id WHERE dp.day >= CAST('2026-11-01' AS DATE) AND dp.day < CAST('2026-12-01' AS DATE) GROUP BY p.id, p.name ORDER BY net_sales DESC
- ErrMsg: None
- Linked: ['dashboard_cache.daily_products', 'dashboard_cache.daily_retail', 'sales.invoice_items', 'master.products', 'master.categories', 'accounting.assets', 'sales.invoices', 'simulation.events', 'master.stores', 'sales.returns']
- G: [{'product': 'Hủ tiếu Nam Vang khô gói 500 g', 'net_sales': 3503085150.0}, {'product': 'Hạt điều rang muối hộp 250 g', 'net_sales': 2596243590.0}] | P: [{'product': 'Hủ tiếu Nam Vang khô gói 500 g', 'net_sales': 3503085150.0}, {'product': 'Hạt điều rang muối hộp 250 g', 'net_sales': 2596243590.0}]

### 19. VNR_AG_144 | cat=aggregation_having | err=wrong_result | valid=True | colinv=False | sub=False
- Q: Những sản phẩm nào có doanh thu thuần tháng 11/2026 vượt 1000 triệu đồng?
- Gold: SELECT p.name AS product, SUM(dp.net_sales) AS net_sales FROM dashboard_cache.daily_products dp JOIN master.products p ON p.id = dp.product_id WHERE dp.day >= DATE '2026-11-01' AND dp.day < DATE '2026-12-01' GROUP BY p.id, p.name HAVING SUM(dp.net_sales) > 1000000000 ORDER BY net_sales DESC
- Pred: SELECT p.name AS product, SUM(dp.net_sales) AS net_sales FROM dashboard_cache.daily_products AS dp JOIN master.products AS p ON p.id = dp.product_id WHERE dp.day >= CAST('2026-11-01' AS DATE) AND dp.day < CAST('2026-12-01' AS DATE) GROUP BY p.id, p.name HAVING SUM(dp.net_sales) > 100000000 ORDER BY net_sales DESC
- ErrMsg: None
- Linked: ['dashboard_cache.daily_products', 'dashboard_cache.daily_retail', 'sales.invoice_items', 'master.products', 'master.categories', 'accounting.assets', 'sales.invoices', 'simulation.events', 'master.stores', 'sales.returns']
- G: [{'product': 'Hủ tiếu Nam Vang khô gói 500 g', 'net_sales': 3503085150.0}, {'product': 'Hạt điều rang muối hộp 250 g', 'net_sales': 2596243590.0}] | P: [{'product': 'Hủ tiếu Nam Vang khô gói 500 g', 'net_sales': 3503085150.0}, {'product': 'Hạt điều rang muối hộp 250 g', 'net_sales': 2596243590.0}]

### 20. VNR_AG_170 | cat=aggregation_having | err=wrong_result | valid=True | colinv=False | sub=False
- Q: Những cặp cửa hàng và kênh bán nào đạt doanh thu thuần tháng 10/2026 vượt 2 tỷ đồng?
- Gold: SELECT s.name AS store, d.channel, SUM(d.net_sales) AS net_sales FROM dashboard_cache.daily_retail d JOIN master.stores s ON s.id = d.store_id WHERE d.day >= DATE '2026-10-01' AND d.day < DATE '2026-11-01' GROUP BY s.id, s.name, d.channel HAVING SUM(d.net_sales) > 2000000000 ORDER BY net_sales DESC
- Pred: SELECT s.name AS store1, d.channel, SUM(d.net_sales) AS net_sales FROM dashboard_cache.daily_retail AS d JOIN master.stores AS s ON s.id = d.store_id WHERE d.day >= CAST('2026-10-01' AS DATE) AND d.day < CAST('2026-11-01' AS DATE) GROUP BY s.name, d.channel HAVING SUM(d.net_sales) > 200000000 ORDER BY net_sales DESC
- ErrMsg: None
- Linked: ['dashboard_cache.daily_retail', 'dashboard_cache.daily_products', 'sales.orders', 'master.stores', 'hr.employees', 'master.product_policies', 'sales.invoices', 'simulation.events', 'master.products', 'sales.deliveries']
- G: [{'store': 'Cửa hàng TP. Thủ Đức — Thảo Điền', 'channel': 'POS', 'net_sales': 2381716780.0}, {'store': 'Cửa hàng Q.3 — Võ Thị Sáu', 'channel': 'POS', 'net_sales': 2326765600.0}] | P: [{'store1': 'Cửa hàng TP. Thủ Đức — Thảo Điền', 'channel': 'POS', 'net_sales': 2381716780.0}, {'store1': 'Cửa hàng Q.3 — Võ Thị Sáu', 'channel': 'POS', 'net_sales': 2326765600.0}]

### 21. VNR_TP_195 | cat=temporal_queries | err=wrong_result | valid=True | colinv=False | sub=False
- Q: Doanh thu thuần theo từng tháng năm 2026 riêng cho kênh POS.
- Gold: SELECT DATE_TRUNC('month', day)::date AS month, SUM(net_sales) AS net_sales FROM dashboard_cache.daily_retail WHERE channel = 'POS' AND day >= DATE '2026-01-01' AND day < DATE '2027-01-01' GROUP BY DATE_TRUNC('month', day) ORDER BY month
- Pred: SELECT EXTRACT(MONTH FROM day) AS month, SUM(net_sales) AS net_sales FROM dashboard_cache.daily_retail WHERE channel = 'POS' AND day >= CAST('2026-01-01' AS DATE) AND day < CAST('2027-01-01' AS DATE) GROUP BY month ORDER BY month
- ErrMsg: None
- Linked: ['dashboard_cache.daily_retail', 'sales.orders', 'dashboard_cache.daily_products', 'finance.refund_payables', 'hr.employees', 'accounting.asset_components', 'sales.invoices', 'simulation.events', 'master.stores', 'sales.deliveries']
- G: [{'month': '2026-01-01', 'net_sales': 23189158510.0}, {'month': '2026-02-01', 'net_sales': 23879787050.0}] | P: [{'month': 1.0, 'net_sales': 23189158510.0}, {'month': 2.0, 'net_sales': 23879787050.0}]

### 22. VNR_TP_196 | cat=temporal_queries | err=wrong_result | valid=True | colinv=False | sub=False
- Q: Doanh thu thuần theo từng tháng năm 2026 riêng cho kênh ONLINE.
- Gold: SELECT DATE_TRUNC('month', day)::date AS month, SUM(net_sales) AS net_sales FROM dashboard_cache.daily_retail WHERE channel = 'ONLINE' AND day >= DATE '2026-01-01' AND day < DATE '2027-01-01' GROUP BY DATE_TRUNC('month', day) ORDER BY month
- Pred: SELECT EXTRACT(YEAR FROM day) AS year, EXTRACT(MONTH FROM day) AS month, SUM(net_sales) AS net_sales FROM dashboard_cache.daily_retail WHERE channel = 'ONLINE' AND day >= CAST('2026-01-01' AS DATE) AND day < CAST('2027-01-01' AS DATE) GROUP BY 1, 2 ORDER BY year, month
- ErrMsg: None
- Linked: ['dashboard_cache.daily_retail', 'sales.orders', 'dashboard_cache.daily_products', 'finance.refund_payables', 'hr.employees', 'accounting.asset_components', 'sales.invoices', 'simulation.events', 'master.stores', 'sales.deliveries']
- G: [{'month': '2026-01-01', 'net_sales': 5827541840.0}, {'month': '2026-02-01', 'net_sales': 6175432620.0}] | P: [{'year': 2026.0, 'month': 1.0, 'net_sales': 5827541840.0}, {'year': 2026.0, 'month': 2.0, 'net_sales': 6175432620.0}]

### 23. VNR_TP_197 | cat=temporal_queries | err=wrong_result | valid=True | colinv=False | sub=False
- Q: Doanh thu thuần theo từng tháng năm 2026 riêng cho kênh B2B.
- Gold: SELECT DATE_TRUNC('month', day)::date AS month, SUM(net_sales) AS net_sales FROM dashboard_cache.daily_retail WHERE channel = 'B2B' AND day >= DATE '2026-01-01' AND day < DATE '2027-01-01' GROUP BY DATE_TRUNC('month', day) ORDER BY month
- Pred: SELECT EXTRACT(MONTH FROM day) AS month, SUM(net_sales) AS net_sales FROM dashboard_cache.daily_retail WHERE channel = 'B2B' AND day >= CAST('2026-01-01' AS DATE) AND day < CAST('2027-01-01' AS DATE) GROUP BY EXTRACT(MONTH FROM day) ORDER BY month
- ErrMsg: None
- Linked: ['dashboard_cache.daily_retail', 'sales.orders', 'dashboard_cache.daily_products', 'finance.refund_payables', 'hr.employees', 'accounting.asset_components', 'sales.invoices', 'simulation.events', 'master.stores', 'sales.deliveries']
- G: [{'month': '2026-01-01', 'net_sales': 2272085100.0}, {'month': '2026-02-01', 'net_sales': 2222862300.0}] | P: [{'month': 1.0, 'net_sales': 2272085100.0}, {'month': 2.0, 'net_sales': 2222862300.0}]

### 24. VNR_TP_213 | cat=temporal_queries | err=wrong_result | valid=True | colinv=False | sub=False
- Q: Doanh thu thuần theo từng tuần trong quý 4/2026 (từ 01/10/2026 đến 16/12/2026).
- Gold: SELECT DATE_TRUNC('week', day)::date AS week_start, SUM(net_sales) AS net_sales FROM dashboard_cache.daily_retail WHERE day >= DATE '2026-10-01' AND day <= DATE '2026-12-16' GROUP BY DATE_TRUNC('week', day) ORDER BY week_start
- Pred: SELECT EXTRACT(WEEK FROM day) AS week, SUM(net_sales) AS net_sales FROM dashboard_cache.daily_retail WHERE day >= CAST('2026-10-01' AS DATE) AND day < CAST('2026-12-17' AS DATE) GROUP BY EXTRACT(WEEK FROM day) ORDER BY week
- ErrMsg: None
- Linked: ['dashboard_cache.daily_retail', 'dashboard_cache.daily_products', 'master.stores', 'sales.invoices', 'dashboard_cache.daily_cash', 'analytics.known_obligations', 'hr.employees', 'simulation.events', 'master.products', 'sales.orders']
- G: [{'week_start': '2026-09-28', 'net_sales': 4489424780.0}, {'week_start': '2026-10-05', 'net_sales': 6758487930.0}] | P: [{'week': 40.0, 'net_sales': 4489424780.0}, {'week': 41.0, 'net_sales': 6758487930.0}]

### 25. VNR_TP_229 | cat=temporal_queries | err=wrong_result | valid=True | colinv=False | sub=False
- Q: Tổng số lượng bán và doanh thu thuần của Sữa tươi tiệt trùng thùng 12 hộp 1 lít theo tháng trong năm 2026.
- Gold: SELECT DATE_TRUNC('month', dp.day)::date AS month, SUM(dp.sold_units) AS units_sold, SUM(dp.net_sales) AS net_sales FROM dashboard_cache.daily_products dp WHERE dp.product_id = 4 AND dp.day >= DATE '2026-01-01' AND dp.day < DATE '2027-01-01' GROUP BY 1 ORDER BY month
- Pred: SELECT CAST(DATE_TRUNC('MONTH', dp.day) AS DATE) AS month, SUM(dp.units) AS units_sold, SUM(dp.net_sales) AS net_sales FROM dashboard_cache.daily_products AS dp JOIN master.products AS p ON p.id = dp.product_id WHERE p.name = 'Sữa tươi tiệt trùng thùng 12 hộp 1 lít' AND dp.day >= CAST('2026-01-01' AS DATE) AND dp.day < CAST('2027-01-01' AS DATE) GROUP BY DATE_TRUNC('MONTH', dp.day) ORDER BY month
- ErrMsg: None
- Linked: ['dashboard_cache.daily_products', 'dashboard_cache.daily_retail', 'master.products', 'hr.employees', 'master.stores', 'master.product_policies', 'master.categories', 'sales.invoice_items', 'inventory.balances', 'inventory.lots']
- G: [{'month': '2026-01-01', 'units_sold': 9252.0, 'net_sales': 724442610.0}, {'month': '2026-02-01', 'units_sold': 9807.0, 'net_sales': 774876810.0}] | P: [{'month': '2026-01-01', 'units_sold': 9225.0, 'net_sales': 724442610.0}, {'month': '2026-02-01', 'units_sold': 9743.0, 'net_sales': 774876810.0}]

### 26. VNR_TP_240 | cat=temporal_queries | err=wrong_result | valid=True | colinv=False | sub=False
- Q: Tổng số đơn phát sinh theo từng ngày của toàn chuỗi từ 10/12/2026 đến 16/12/2026.
- Gold: SELECT (e.occurred_at AT TIME ZONE 'Asia/Ho_Chi_Minh')::date AS day, COUNT(*) AS orders FROM sales.orders o JOIN simulation.events e ON e.id = o.id WHERE e.occurred_at >= DATE '2026-12-10' AND e.occurred_at < DATE '2026-12-17' GROUP BY 1 ORDER BY day
- Pred: SELECT o.status, COUNT(*) AS orders FROM sales.orders AS o JOIN simulation.events AS e ON e.id = o.id WHERE o.channel = 'ONLINE' AND e.occurred_at >= CAST('2026-12-01' AS DATE) AND e.occurred_at < CAST('2026-12-11' AS DATE) GROUP BY o.status ORDER BY orders DESC
- ErrMsg: None
- Linked: ['sales.orders', 'master.stores', 'simulation.events', 'accounting.trial_balance', 'dashboard_cache.daily_retail', 'dashboard_cache.daily_account_activity', 'analytics.customer_activity', 'sales.deliveries', 'sales.invoices', 'sales.lost_demand']
- G: [{'day': '2026-12-10', 'orders': 2703}, {'day': '2026-12-11', 'orders': 2038}] | P: [{'status': 'DELIVERED', 'orders': 3901}, {'status': 'CANCELLED', 'orders': 681}]

### 27. VNR_CW_254 | cat=subquery_cte_window | err=wrong_result | valid=True | colinv=False | sub=False
- Q: Tại mỗi cửa hàng, chọn 1 sản phẩm có giá trị tồn kho hiện tại cao nhất.
- Gold: WITH ranked AS (SELECT s.name AS store, p.name AS product, b.value AS inventory_value, ROW_NUMBER() OVER (PARTITION BY s.id ORDER BY b.value DESC) AS rn FROM inventory.balances b JOIN master.stores s ON s.id = b.warehouse_id JOIN master.products p ON p.id = b.product_id) SELECT store, product, inventory_value FROM ranked WHERE rn <= 1 ORDER BY store, inventory_value DESC
- Pred: SELECT s.name AS store, p.name AS product, SUM(b.quantity * b.value) AS total_value FROM inventory.balances AS b JOIN master.products AS p ON p.id = b.product_id JOIN master.stores AS s ON s.id = b.warehouse_id GROUP BY s.id, s.name, p.id, p.name ORDER BY total_value DESC LIMIT 10
- ErrMsg: None
- Linked: ['inventory.balances', 'master.products', 'master.stores', 'master.categories', 'accounting.balance_cache', 'accounting.asset_details', 'accounting.assets', 'inventory.warehouses', 'master.product_policies', 'dashboard_cache.daily_products']
- G: [{'store': 'Cửa hàng Bình Thạnh — Hàng Xanh', 'product': 'Hủ tiếu Nam Vang khô gói 500 g', 'inventory_value': 99992805}, {'store': 'Cửa hàng Gò Vấp — Quang Trung', 'product': 'Hạt điều rang muối hộp 250 g', 'inventory_value': 61144964}] | P: [{'store': 'Cửa hàng Gò Vấp — Quang Trung', 'product': 'Hủ tiếu Nam Vang khô gói 500 g', 'total_value': 79880953140.0}, {'store': 'Cửa hàng Q.10 — Ba Tháng Hai', 'product': 'Bánh xốp socola gói 200 g', 'total_value': 65915900706.0}]

### 28. VNR_CW_255 | cat=subquery_cte_window | err=wrong_result | valid=True | colinv=False | sub=False
- Q: Tại mỗi cửa hàng, chọn 2 sản phẩm có giá trị tồn kho hiện tại cao nhất.
- Gold: WITH ranked AS (SELECT s.name AS store, p.name AS product, b.value AS inventory_value, ROW_NUMBER() OVER (PARTITION BY s.id ORDER BY b.value DESC) AS rn FROM inventory.balances b JOIN master.stores s ON s.id = b.warehouse_id JOIN master.products p ON p.id = b.product_id) SELECT store, product, inventory_value FROM ranked WHERE rn <= 2 ORDER BY store, inventory_value DESC
- Pred: SELECT s.name AS store_name, p.name AS product_name, b.value AS value, b.quantity AS quantity, b.reserved AS reserved FROM inventory.balances AS b JOIN master.products AS p ON b.product_id = p.id JOIN master.stores AS s ON b.warehouse_id = s.id ORDER BY s.name, p.name DESC LIMIT 2
- ErrMsg: None
- Linked: ['inventory.balances', 'master.products', 'master.stores', 'master.categories', 'accounting.balance_cache', 'accounting.asset_details', 'accounting.assets', 'inventory.warehouses', 'master.product_policies', 'dashboard_cache.daily_products']
- G: [{'store': 'Cửa hàng Bình Thạnh — Hàng Xanh', 'product': 'Hủ tiếu Nam Vang khô gói 500 g', 'inventory_value': 99992805}, {'store': 'Cửa hàng Bình Thạnh — Hàng Xanh', 'product': 'Bánh xốp socola gói 200 g', 'inventory_value': 53162602}] | P: [{'store_name': 'Cửa hàng Bình Thạnh — Hàng Xanh', 'product_name': 'Yến mạch nguyên chất túi 1 kg', 'value': 7659244, 'quantity': 446, 'reserved': 25}, {'store_name': 'Cửa hàng Bình Thạnh — Hàng Xanh', 'product_name': 'Váng sữa vani lốc 4 hộp 55 g', 'value': 8686060, 'quantity': 187, 'reserved': 0}]

### 29. VNR_CW_267 | cat=subquery_cte_window | err=wrong_result | valid=True | colinv=False | sub=False
- Q: Liệt kê các sản phẩm có tổng tồn kho lớn hơn mức tồn trung bình của một sản phẩm trên toàn hệ thống.
- Gold: WITH p_inv AS (SELECT p.name AS product, SUM(b.quantity) AS total_qty FROM inventory.balances b JOIN master.products p ON p.id = b.product_id GROUP BY p.id, p.name) SELECT product, total_qty FROM p_inv WHERE total_qty > (SELECT AVG(total_qty) FROM p_inv) ORDER BY total_qty DESC
- Pred: WITH avg_balance AS (SELECT AVG(quantity) AS avg_balance FROM inventory.balances) SELECT p.name AS product, SUM(b.quantity) AS total_qty FROM inventory.balances AS b JOIN master.products AS p ON p.id = b.product_id JOIN avg_balance AS ab ON ab.avg_balance > 0 WHERE b.quantity > ab.avg_balance GROUP BY p.id, p.name ORDER BY total_qty DESC
- ErrMsg: None
- Linked: ['inventory.balances', 'master.products', 'master.stores', 'master.categories', 'dashboard_cache.daily_products', 'accounting.accounts', 'sales.invoice_items', 'inventory.warehouses', 'master.product_policies', 'inventory.lots']
- G: [{'product': 'Dầu ăn thực vật chai 1 lít', 'total_qty': 4635}, {'product': 'Phở bò ăn liền thùng 30 gói', 'total_qty': 4422}] | P: [{'product': 'Dầu ăn thực vật chai 1 lít', 'total_qty': 4087}, {'product': 'Phở bò ăn liền thùng 30 gói', 'total_qty': 3975}]

### 30. VNR_CW_277 | cat=subquery_cte_window | err=wrong_result | valid=True | colinv=False | sub=False
- Q: Tính doanh thu thuần cộng dồn qua từng tháng trong năm 2026 (running total).
- Gold: WITH m AS (SELECT DATE_TRUNC('month', day)::date AS month, SUM(net_sales) AS net_sales FROM dashboard_cache.daily_retail WHERE day >= DATE '2026-01-01' AND day < DATE '2027-01-01' GROUP BY 1) SELECT month, net_sales, SUM(net_sales) OVER (ORDER BY month) AS cumulative_sales FROM m ORDER BY month
- Pred: SELECT CAST(DATE_TRUNC('MONTH', day) AS DATE) AS month, SUM(net_sales) AS running_total FROM dashboard_cache.daily_retail WHERE day >= CAST('2026-01-01' AS DATE) AND day < CAST('2027-01-01' AS DATE) GROUP BY DATE_TRUNC('MONTH', day) ORDER BY month
- ErrMsg: None
- Linked: ['dashboard_cache.daily_retail', 'dashboard_cache.daily_products', 'finance.payables', 'sales.invoices', 'sales.invoice_items', 'procurement.supplier_invoices', 'master.stores', 'simulation.events', 'master.products', 'procurement.goods_receipts']
- G: [{'month': '2026-01-01', 'net_sales': 31288785450.0, 'cumulative_sales': 31288785450.0}, {'month': '2026-02-01', 'net_sales': 32278081970.0, 'cumulative_sales': 63566867420.0}] | P: [{'month': '2026-01-01', 'running_total': 31288785450.0}, {'month': '2026-02-01', 'running_total': 32278081970.0}]

### 31. VNR_CW_284 | cat=subquery_cte_window | err=wrong_result | valid=True | colinv=False | sub=False
- Q: Top 5 ngành hàng đóng góp doanh thu thuần lớn nhất riêng ở kênh POS tháng 10/2026?
- Gold: WITH d AS (SELECT s.name AS store, d.day, d.net_sales, ROW_NUMBER() OVER (PARTITION BY s.id ORDER BY d.net_sales DESC) AS rn FROM dashboard_cache.daily_retail d JOIN master.stores s ON s.id = d.store_id WHERE d.channel = 'POS' AND d.day >= DATE '2026-10-01' AND d.day < DATE '2026-11-01') SELECT store, day, net_sales FROM d WHERE rn = 1 ORDER BY net_sales DESC LIMIT 5
- Pred: WITH ranked AS (SELECT c.name AS category, p.name AS product, SUM(dp.net_sales) AS net_sales, ROW_NUMBER() OVER (PARTITION BY c.id ORDER BY SUM(dp.net_sales) DESC) AS rn FROM dashboard_cache.daily_products AS dp JOIN master.products AS p ON p.id = dp.product_id JOIN master.categories AS c ON c.id = p.category_id WHERE dp.day >= CAST('2026-10-01' AS DATE) AND dp.day < CAST('2026-11-01' AS DATE) GROUP BY c.id, c.name, p.id, p.name) SELECT category, product, net_sales FROM ranked WHERE rn <= 3 ORDER BY category, net_sales DESC
- ErrMsg: None
- Linked: ['dashboard_cache.daily_retail', 'sales.orders', 'dashboard_cache.daily_products', 'master.stores', 'master.categories', 'hr.employees', 'procurement.supplier_directory', 'simulation.events', 'sales.deliveries', 'sales.invoices']
- G: [{'store': 'Cửa hàng Phú Nhuận — Phan Xích Long', 'day': '2026-10-20', 'net_sales': 117203270}, {'store': 'Cửa hàng Q.10 — Ba Tháng Hai', 'day': '2026-10-03', 'net_sales': 113553460}] | P: [{'category': 'Bánh kẹo & Đồ ăn vặt', 'product': 'Hạt điều rang muối hộp 250 g', 'net_sales': 2012457960.0}, {'category': 'Bánh kẹo & Đồ ăn vặt', 'product': 'Bánh xốp socola gói 200 g', 'net_sales': 1823358150.0}]

### 32. VNR_CW_285 | cat=subquery_cte_window | err=wrong_result | valid=True | colinv=False | sub=False
- Q: Top 5 ngành hàng đóng góp doanh thu thuần lớn nhất riêng ở kênh ONLINE tháng 10/2026?
- Gold: WITH d AS (SELECT s.name AS store, d.day, d.net_sales, ROW_NUMBER() OVER (PARTITION BY s.id ORDER BY d.net_sales DESC) AS rn FROM dashboard_cache.daily_retail d JOIN master.stores s ON s.id = d.store_id WHERE d.channel = 'ONLINE' AND d.day >= DATE '2026-10-01' AND d.day < DATE '2026-11-01') SELECT store, day, net_sales FROM d WHERE rn = 1 ORDER BY net_sales DESC LIMIT 5
- Pred: WITH ranked AS (SELECT d.channel, s.name AS store, SUM(d.net_sales) AS net_sales, ROW_NUMBER() OVER (PARTITION BY d.channel ORDER BY SUM(d.net_sales) DESC) AS rn FROM dashboard_cache.daily_retail AS d JOIN master.stores AS s ON s.id = d.store_id WHERE d.day >= CAST('2026-10-01' AS DATE) AND d.day < CAST('2026-11-01' AS DATE) GROUP BY d.channel, s.id, s.name) SELECT channel, store, net_sales FROM ranked WHERE rn <= 5 ORDER BY channel, net_sales DESC
- ErrMsg: None
- Linked: ['dashboard_cache.daily_retail', 'sales.orders', 'dashboard_cache.daily_products', 'master.stores', 'master.categories', 'hr.employees', 'procurement.supplier_directory', 'simulation.events', 'sales.deliveries', 'sales.invoices']
- G: [{'store': 'Cửa hàng Bình Thạnh — Hàng Xanh', 'day': '2026-10-01', 'net_sales': 40841200}, {'store': 'Cửa hàng Tân Bình — Cộng Hòa', 'day': '2026-10-01', 'net_sales': 39589680}] | P: [{'channel': 'B2B', 'store': 'Cửa hàng Bình Thạnh — Hàng Xanh', 'net_sales': 270616450.0}, {'channel': 'B2B', 'store': 'Cửa hàng Gò Vấp — Quang Trung', 'net_sales': 249396100.0}]

### 33. VNR_CW_286 | cat=subquery_cte_window | err=wrong_result | valid=True | colinv=False | sub=False
- Q: Top 5 ngành hàng đóng góp doanh thu thuần lớn nhất riêng ở kênh B2B tháng 10/2026?
- Gold: WITH d AS (SELECT s.name AS store, d.day, d.net_sales, ROW_NUMBER() OVER (PARTITION BY s.id ORDER BY d.net_sales DESC) AS rn FROM dashboard_cache.daily_retail d JOIN master.stores s ON s.id = d.store_id WHERE d.channel = 'B2B' AND d.day >= DATE '2026-10-01' AND d.day < DATE '2026-11-01') SELECT store, day, net_sales FROM d WHERE rn = 1 ORDER BY net_sales DESC LIMIT 5
- Pred: WITH ranked AS (SELECT c.name AS category, p.name AS product, SUM(dp.net_sales) AS net_sales, ROW_NUMBER() OVER (PARTITION BY c.id ORDER BY SUM(dp.net_sales) DESC) AS rn FROM dashboard_cache.daily_products AS dp JOIN master.products AS p ON p.id = dp.product_id JOIN master.categories AS c ON c.id = p.category_id WHERE dp.day >= CAST('2026-10-01' AS DATE) AND dp.day < CAST('2026-11-01' AS DATE) GROUP BY c.id, c.name, p.id, p.name) SELECT category, product, net_sales FROM ranked WHERE rn <= 3 ORDER BY category, net_sales DESC
- ErrMsg: None
- Linked: ['dashboard_cache.daily_retail', 'sales.orders', 'dashboard_cache.daily_products', 'master.stores', 'master.categories', 'hr.employees', 'procurement.supplier_directory', 'simulation.events', 'sales.deliveries', 'sales.invoices']
- G: [{'store': 'Cửa hàng Bình Thạnh — Hàng Xanh', 'day': '2026-10-01', 'net_sales': 27284000}, {'store': 'Cửa hàng TP. Thủ Đức — Thảo Điền', 'day': '2026-10-01', 'net_sales': 27145000}] | P: [{'category': 'Bánh kẹo & Đồ ăn vặt', 'product': 'Hạt điều rang muối hộp 250 g', 'net_sales': 2012457960.0}, {'category': 'Bánh kẹo & Đồ ăn vặt', 'product': 'Bánh xốp socola gói 200 g', 'net_sales': 1823358150.0}]

### 34. VNR_BR_307 | cat=vietnamese_business_rules | err=wrong_result | valid=True | colinv=False | sub=False
- Q: Lai gop va gia von hang ban t11/2026 cua cua hang Hang Xanh la bao nhieu?
- Gold: SELECT s.name AS store, SUM(d.cogs) AS cogs, SUM(d.net_sales - d.cogs) AS gross_profit FROM dashboard_cache.daily_retail d JOIN master.stores s ON s.id = d.store_id WHERE s.id = 5 AND d.day >= DATE '2026-11-01' AND d.day < DATE '2026-12-01' GROUP BY s.id, s.name
- Pred: SELECT SUM(d.net_sales - d.cogs) AS gross_profit, SUM(d.cogs) AS cost_of_goods_sold FROM dashboard_cache.daily_retail AS d JOIN master.stores AS s ON s.id = d.store_id WHERE s.name = 'Cửa hàng Bình Thạnh — Hàng Xanh' AND d.day >= CAST('2026-11-01' AS DATE) AND d.day < CAST('2026-12-01' AS DATE)
- ErrMsg: None
- Linked: ['dashboard_cache.daily_retail', 'dashboard_cache.daily_products', 'master.stores', 'hr.employees', 'finance.expenses', 'reference.price_history', 'sales.returns', 'simulation.events', 'master.products', 'sales.orders']
- G: [{'store': 'Cửa hàng Bình Thạnh — Hàng Xanh', 'cogs': 3153928689.0, 'gross_profit': 858040691.0}] | P: [{'gross_profit': 858040691.0, 'cost_of_goods_sold': 3153928689.0}]

### 35. VNR_BR_308 | cat=vietnamese_business_rules | err=wrong_result | valid=True | colinv=False | sub=False
- Q: Thống kê số lượng và giá trị đơn hoàn trả lại theo từng ngành hàng trong tháng 09/2026.
- Gold: SELECT c.name AS category, SUM(r.quantity) AS return_qty, SUM(r.net) AS return_net FROM sales.returns r JOIN sales.invoice_items ii ON ii.invoice_id = r.invoice_id AND ii.line_no = r.line_no JOIN master.products p ON p.id = ii.product_id JOIN master.categories c ON c.id = p.category_id JOIN simulation.events e ON e.id = r.id WHERE e.occurred_at >= DATE '2026-09-01' AND e.occurred_at < DATE '2026-10-01' GROUP BY c.id, c.name ORDER BY return_net DESC
- Pred: SELECT c.name AS category, SUM(r.quantity) AS return_quantity, COALESCE(SUM(r.net), 0) AS return_net FROM sales.returns AS r JOIN sales.invoices AS i ON i.id = r.invoice_id JOIN sales.orders AS o ON o.id = i.order_id JOIN sales.invoice_items AS ii ON ii.invoice_id = r.invoice_id AND ii.line_no = r.line_no JOIN master.products AS p ON p.id = ii.product_id JOIN master.categories AS c ON c.id = p.category_id JOIN simulation.events AS e ON e.id = r.id WHERE o.store_id = 5 AND e.occurred_at >= CAST('2026-09-01' AS DATE) AND e.occurred_at < CAST('2026-10-01' AS DATE) GROUP BY c.id, c.name ORDER BY return_quantity DESC
- ErrMsg: None
- Linked: ['sales.returns', 'sales.invoices', 'sales.invoice_items', 'simulation.events', 'dashboard_cache.daily_products', 'master.categories', 'master.product_policies', 'finance.refund_payables', 'sales.orders', 'finance.writeoffs']
- G: [{'category': 'Bánh kẹo & Đồ ăn vặt', 'return_qty': 308, 'return_net': 27869480.0}, {'category': 'Thực phẩm khô & Đóng hộp', 'return_qty': 300, 'return_net': 24732900.0}] | P: [{'category': 'Gia vị & Nấu nướng', 'return_quantity': 43, 'return_net': 2651850.0}, {'category': 'Lương thực & Ngũ cốc', 'return_quantity': 40, 'return_net': 2065000.0}]

### 36. VNR_BR_310 | cat=vietnamese_business_rules | err=wrong_result | valid=True | colinv=False | sub=False
- Q: Thống kê số lượng và giá trị đơn hoàn trả lại theo từng ngành hàng trong tháng 11/2026.
- Gold: SELECT c.name AS category, SUM(r.quantity) AS return_qty, SUM(r.net) AS return_net FROM sales.returns r JOIN sales.invoice_items ii ON ii.invoice_id = r.invoice_id AND ii.line_no = r.line_no JOIN master.products p ON p.id = ii.product_id JOIN master.categories c ON c.id = p.category_id JOIN simulation.events e ON e.id = r.id WHERE e.occurred_at >= DATE '2026-11-01' AND e.occurred_at < DATE '2026-12-01' GROUP BY c.id, c.name ORDER BY return_net DESC
- Pred: SELECT c.name AS category, SUM(r.quantity) AS return_quantity, COALESCE(SUM(r.net), 0) AS return_net FROM sales.returns AS r JOIN sales.invoices AS i ON i.id = r.invoice_id JOIN sales.orders AS o ON o.id = i.order_id JOIN sales.invoice_items AS ii ON ii.invoice_id = r.invoice_id AND ii.line_no = r.line_no JOIN master.products AS p ON p.id = ii.product_id JOIN master.categories AS c ON c.id = p.category_id JOIN simulation.events AS e ON e.id = r.id WHERE o.store_id = 5 AND e.occurred_at >= CAST('2026-11-01' AS DATE) AND e.occurred_at < CAST('2026-12-01' AS DATE) GROUP BY c.id, c.name ORDER BY return_quantity DESC
- ErrMsg: None
- Linked: ['sales.returns', 'sales.invoices', 'sales.invoice_items', 'simulation.events', 'dashboard_cache.daily_products', 'master.categories', 'master.product_policies', 'finance.refund_payables', 'sales.orders', 'finance.writeoffs']
- G: [{'category': 'Thực phẩm khô & Đóng hộp', 'return_qty': 422, 'return_net': 41127050.0}, {'category': 'Bánh kẹo & Đồ ăn vặt', 'return_qty': 385, 'return_net': 33970220.0}] | P: [{'category': 'Đồ uống & Trà cà phê', 'return_quantity': 45, 'return_net': 1142680.0}, {'category': 'Bánh kẹo & Đồ ăn vặt', 'return_quantity': 44, 'return_net': 4774840.0}]

### 37. VNR_BR_324 | cat=vietnamese_business_rules | err=wrong_result | valid=True | colinv=False | sub=False
- Q: Tổng cộng chi phí chờ thanh toán trong bảng finance.expense_payables hiện tại là bao nhiêu?
- Gold: SELECT COUNT(*) AS pending_expenses, COALESCE(SUM(outstanding), 0) AS outstanding FROM finance.expense_payables WHERE outstanding > 0
- Pred: SELECT SUM(outstanding) AS total_outstanding FROM finance.expense_payables
- ErrMsg: None
- Linked: ['finance.expense_payables', 'finance.refund_payables', 'finance.expenses', 'accounting.balance_cache', 'accounting.depreciation', 'dashboard_cache.daily_account_activity', 'finance.payables', 'simulation.events', 'sales.returns', 'finance.expense_payments']
- G: [{'pending_expenses': 7606, 'outstanding': 987931753.0}] | P: [{'total_outstanding': 1057102720.0}]

### 38. VNR_BR_334 | cat=vietnamese_business_rules | err=wrong_result | valid=True | colinv=False | sub=False
- Q: Đơn vị thiếu hàng (lost demand) trung bình mỗi đơn bị ảnh hưởng tại từng cửa hàng từ 01/12 đến 16/12/2026 là bao nhiêu?
- Gold: SELECT s.name AS store, COUNT(DISTINCT d.order_id) AS affected_orders, SUM(d.requested - d.available) AS short_units FROM sales.lost_demand d JOIN sales.orders o ON o.id = d.order_id JOIN master.stores s ON s.id = o.store_id JOIN simulation.events e ON e.id = o.id WHERE e.occurred_at >= DATE '2026-12-01' AND e.occurred_at < DATE '2026-12-17' GROUP BY s.id, s.name ORDER BY short_units DESC
- Pred: SELECT s.name AS store, AVG(d.requested - d.available) AS avg_lost_demand_per_order FROM sales.lost_demand AS d JOIN sales.orders AS o ON o.id = d.order_id JOIN master.stores AS s ON s.id = o.store_id JOIN simulation.events AS e ON e.id = o.id WHERE e.occurred_at >= CAST('2026-12-01' AS DATE) AND e.occurred_at < CAST('2026-12-17' AS DATE) GROUP BY s.id, s.name ORDER BY avg_lost_demand_per_order DESC
- ErrMsg: None
- Linked: ['sales.orders', 'sales.lost_demand', 'simulation.events', 'sales.invoices', 'master.products', 'master.stores', 'master.product_policies', 'sales.deliveries', 'sales.order_items', 'master.customers']
- G: [{'store': 'Cửa hàng Q.5 — Chợ Lớn', 'affected_orders': 261, 'short_units': 519}, {'store': 'Cửa hàng Q.1 — Bến Nghé', 'affected_orders': 253, 'short_units': 497}] | P: [{'store': 'Cửa hàng Phú Nhuận — Phan Xích Long', 'avg_lost_demand_per_order': 2.3783783783783785}, {'store': 'Cửa hàng Q.7 — Phú Mỹ Hưng', 'avg_lost_demand_per_order': 2.064748201438849}]

### 39. VNR_MT_359 | cat=multiturn_dialogue | err=schema_qualification_error | valid=False | colinv=False | sub=False
- Q: Top 5 sản phẩm có giá trị hàng trả lại cao nhất trong tháng 10/2026.
- Gold: SELECT p.name AS product, SUM(r.net) AS return_net FROM sales.returns r JOIN sales.invoice_items ii ON ii.invoice_id = r.invoice_id AND ii.line_no = r.line_no JOIN master.products p ON p.id = ii.product_id JOIN simulation.events e ON e.id = r.id WHERE e.occurred_at >= DATE '2026-10-01' AND e.occurred_at < DATE '2026-11-01' GROUP BY p.id, p.name ORDER BY return_net DESC LIMIT 5
- Pred: SELECT p.name AS product, SUM(r.quantity) AS return_qty, SUM(r.net) AS return_net FROM sales.returns r JOIN master.products p ON p.id = r.product_id JOIN simulation.events e ON e.id = r.id WHERE e.occurred_at >= DATE '2026-10-01' AND e.occurred_at < DATE '2026-11-01' GROUP BY p.id, p.name ORDER BY return_net DESC LIMIT 5
- ErrMsg: Cột hoặc bảng không khớp lược đồ: Unknown column: product_id
- Linked: ['master.categories', 'master.products', 'sales.returns', 'accounting.assets', 'master.stores', 'dashboard_cache.daily_products', 'accounting.asset_details', 'simulation.events', 'master.customer_profiles', 'master.product_policies']
- G: [{'product': 'Hủ tiếu Nam Vang khô gói 500 g', 'return_net': 18088220.0}, {'product': 'Hạt điều rang muối hộp 250 g', 'return_net': 11829240.0}] | P: []

### 40. VNR_MT_360 | cat=multiturn_dialogue | err=wrong_result | valid=True | colinv=False | sub=True
- Q: Mở rộng thành top 10 sản phẩm.
- Gold: SELECT p.name AS product, SUM(r.net) AS return_net FROM sales.returns r JOIN sales.invoice_items ii ON ii.invoice_id = r.invoice_id AND ii.line_no = r.line_no JOIN master.products p ON p.id = ii.product_id JOIN simulation.events e ON e.id = r.id WHERE e.occurred_at >= DATE '2026-10-01' AND e.occurred_at < DATE '2026-11-01' GROUP BY p.id, p.name ORDER BY return_net DESC LIMIT 10
- Pred: SELECT p.name AS product, SUM(r.quantity) AS return_qty, SUM(r.net) AS return_net FROM sales.returns AS r JOIN sales.invoice_items AS ii ON ii.invoice_id = r.invoice_id AND ii.line_no = r.line_no JOIN master.products AS p ON p.id = ii.product_id JOIN simulation.events AS e ON e.id = r.id WHERE e.occurred_at >= CAST('2026-10-01' AS DATE) AND e.occurred_at < CAST('2026-11-01' AS DATE) GROUP BY p.id, p.name ORDER BY return_net DESC LIMIT 10
- ErrMsg: None
- Linked: ['master.categories', 'master.products', 'dashboard_cache.daily_products', 'master.stores', 'accounting.asset_details', 'inventory.balances', 'accounting.assets', 'master.customer_profiles', 'master.product_policies', 'sales.invoice_items']
- G: [{'product': 'Hủ tiếu Nam Vang khô gói 500 g', 'return_net': 18088220.0}, {'product': 'Hạt điều rang muối hộp 250 g', 'return_net': 11829240.0}] | P: [{'product': 'Hủ tiếu Nam Vang khô gói 500 g', 'return_qty': 53, 'return_net': 18088220.0}, {'product': 'Hạt điều rang muối hộp 250 g', 'return_qty': 49, 'return_net': 11829240.0}]

### 41. VNR_MT_361 | cat=multiturn_dialogue | err=wrong_result | valid=True | colinv=False | sub=True
- Q: Đổi khoảng thời gian sang tháng 11/2026.
- Gold: SELECT p.name AS product, SUM(r.net) AS return_net FROM sales.returns r JOIN sales.invoice_items ii ON ii.invoice_id = r.invoice_id AND ii.line_no = r.line_no JOIN master.products p ON p.id = ii.product_id JOIN simulation.events e ON e.id = r.id WHERE e.occurred_at >= DATE '2026-11-01' AND e.occurred_at < DATE '2026-12-01' GROUP BY p.id, p.name ORDER BY return_net DESC LIMIT 10
- Pred: SELECT p.name AS product, SUM(r.quantity) AS return_qty, SUM(r.net) AS return_net FROM sales.returns AS r JOIN sales.invoice_items AS ii ON ii.invoice_id = r.invoice_id AND ii.line_no = r.line_no JOIN master.products AS p ON p.id = ii.product_id JOIN simulation.events AS e ON e.id = r.id WHERE e.occurred_at >= CAST('2026-11-01' AS DATE) AND e.occurred_at < CAST('2026-12-01' AS DATE) GROUP BY p.id, p.name ORDER BY return_net DESC LIMIT 10
- ErrMsg: None
- Linked: ['master.categories', 'master.products', 'dashboard_cache.daily_products', 'master.stores', 'accounting.assets', 'accounting.asset_details', 'inventory.balances', 'master.customer_profiles', 'master.product_policies', 'sales.invoice_items']
- G: [{'product': 'Hủ tiếu Nam Vang khô gói 500 g', 'return_net': 17401800.0}, {'product': 'Gạo thơm ST25 túi 5 kg', 'return_net': 9159750.0}] | P: [{'product': 'Hủ tiếu Nam Vang khô gói 500 g', 'return_qty': 51, 'return_net': 17401800.0}, {'product': 'Gạo thơm ST25 túi 5 kg', 'return_qty': 80, 'return_net': 9159750.0}]
