"""Reviewed SQL only; questions never become executable SQL."""
QUERIES = {
'balance_history': '''WITH m AS (SELECT date_trunc('month',e.occurred_at AT TIME ZONE 'Asia/Ho_Chi_Minh')::date AS month,
 sum(CASE WHEN l.account_code='STOCK' THEN l.debit-l.credit ELSE 0 END) stock,
 sum(CASE WHEN l.account_code='AR' THEN l.debit-l.credit ELSE 0 END) receivables,
 sum(CASE WHEN l.account_code='AP' THEN l.credit-l.debit ELSE 0 END) payables,
 sum(CASE WHEN l.account_code IN ('BANK','CASH') THEN l.debit-l.credit ELSE 0 END) cash
 FROM accounting.journal_lines l JOIN simulation.events e ON e.id=l.event_id GROUP BY 1)
 SELECT month,sum(stock) OVER(ORDER BY month) stock,sum(receivables) OVER(ORDER BY month) receivables,
 sum(payables) OVER(ORDER BY month) payables,sum(cash) OVER(ORDER BY month) cash FROM m ORDER BY month''',
'aging': '''WITH cutoff AS (SELECT processed_until::date AS as_of_day FROM simulation.dataset),
 uc AS (SELECT b.warehouse_id,b.product_id,
  CASE WHEN b.quantity>0 THEN round(b.value::numeric/b.quantity)::bigint ELSE p.base_cost END AS unit_cost
  FROM inventory.balances b JOIN master.products p ON p.id=b.product_id)
 SELECT s.name store,p.name product,sum(l.quantity) quantity,
  sum(CASE WHEN c.as_of_day-l.received_at::date>=60 THEN l.quantity ELSE 0 END) older_60d,
  sum(CASE WHEN l.expires_on<c.as_of_day THEN l.quantity ELSE 0 END) expired_units,
  sum(CASE WHEN l.expires_on>=c.as_of_day AND l.expires_on<=c.as_of_day+7 THEN l.quantity ELSE 0 END) expires_7d,
  sum(CASE WHEN l.expires_on>=c.as_of_day AND l.expires_on<=c.as_of_day+14 THEN l.quantity ELSE 0 END) expires_14d,
  sum(CASE WHEN l.expires_on<=c.as_of_day+30 THEN l.quantity ELSE 0 END) expires_30d,
  count(*) FILTER(WHERE l.expires_on<c.as_of_day) expired_lots,
  count(*) FILTER(WHERE l.expires_on>=c.as_of_day AND l.expires_on<=c.as_of_day+7) exp7_lots,
  count(*) FILTER(WHERE l.expires_on>=c.as_of_day AND l.expires_on<=c.as_of_day+30) exp30_lots,
  coalesce(max(u.unit_cost),p.base_cost) unit_cost,
  sum(CASE WHEN l.expires_on<=c.as_of_day+7 THEN l.quantity ELSE 0 END)*coalesce(max(u.unit_cost),p.base_cost) at_risk_7d_value,
  sum(CASE WHEN l.expires_on<=c.as_of_day+30 THEN l.quantity ELSE 0 END)*coalesce(max(u.unit_cost),p.base_cost) at_risk_30d_value
 FROM inventory.lots l JOIN master.stores s ON s.id=l.warehouse_id JOIN master.products p ON p.id=l.product_id
 LEFT JOIN uc u ON u.warehouse_id=l.warehouse_id AND u.product_id=l.product_id, cutoff c
 WHERE l.quantity>0 GROUP BY s.id,p.id ORDER BY at_risk_7d_value DESC,older_60d DESC,expires_30d DESC''',
'daily_units': '''SELECT (e.occurred_at AT TIME ZONE 'Asia/Ho_Chi_Minh')::date AS day,sum(l.quantity) units
 FROM sales.invoice_items l JOIN simulation.events e ON e.id=l.invoice_id GROUP BY 1 ORDER BY 1''',
'monthly': 'SELECT * FROM analytics.profit_loss ORDER BY month',
'liquidity': '''SELECT
 coalesce(sum(balance) FILTER(WHERE account_code='CASH'),0) till_cash,
 coalesce(sum(balance) FILTER(WHERE account_code='BANK'),0) bank,
 coalesce(sum(balance) FILTER(WHERE account_code='CLEARING'),0) pending_settlement,
 -coalesce(sum(balance) FILTER(WHERE account_code='LOAN'),0) loan_principal
 FROM accounting.balance_cache''',
'cashflow': 'SELECT * FROM analytics.cash_flow ORDER BY month,activity',
'daily': '''SELECT day,sum(net_sales) net_sales,sum(cogs) cogs FROM analytics.retail_daily GROUP BY day ORDER BY day''',
'stores': '''SELECT s.name,sum(d.net_sales) net_sales,sum(d.cogs) cogs,
 sum(d.net_sales-d.cogs) gross_profit FROM analytics.retail_daily d JOIN master.stores s ON s.id=d.store_id GROUP BY s.id ORDER BY net_sales DESC''',
'channels': '''SELECT channel,sum(net_sales) net_sales,sum(cogs) cogs,sum(net_sales-cogs) gross_profit
 FROM analytics.retail_daily GROUP BY channel ORDER BY net_sales DESC''',
'products': '''WITH x AS (
 SELECT product_id,quantity,net,cost FROM sales.invoice_items UNION ALL
 SELECT l.product_id,-r.quantity,-r.net,-r.cost FROM sales.returns r
 JOIN sales.invoice_items l ON l.invoice_id=r.invoice_id AND l.line_no=r.line_no)
 SELECT p.id,p.name,sum(x.quantity) units,sum(x.net) net_sales,sum(x.cost) cogs,
 sum(x.net-x.cost) gross_profit FROM x JOIN master.products p ON p.id=x.product_id
 GROUP BY p.id ORDER BY net_sales DESC''',
'customers': '''WITH cutoff AS (SELECT processed_until FROM simulation.dataset),
 ret AS (
  SELECT invoice_id,sum(net) net FROM sales.returns GROUP BY invoice_id
 ),
 agg AS (
  SELECT o.customer_id,
   count(i.id) purchases,
   sum(i.net-coalesce(r.net,0)) net_spend,
   count(DISTINCT (e.occurred_at AT TIME ZONE 'Asia/Ho_Chi_Minh')::date) distinct_order_days,
   max(e.occurred_at) last_purchase,
   min(e.occurred_at) first_purchase
  FROM sales.orders o
  JOIN sales.invoices i ON i.order_id=o.id
  JOIN simulation.events e ON e.id=i.id
  LEFT JOIN ret r ON r.invoice_id=i.id
  WHERE o.customer_id>0
  GROUP BY o.customer_id
 )
 SELECT c.id,c.name,c.segment,
  coalesce(a.purchases,0) purchases,
  coalesce(a.net_spend,0) net_spend,
  coalesce(a.distinct_order_days,0) distinct_order_days,
  a.last_purchase,
  extract(day FROM ((SELECT processed_until FROM cutoff)-a.last_purchase))::int recency_days,
  extract(day FROM ((SELECT processed_until FROM cutoff)-a.first_purchase))::int tenure_days,
  extract(day FROM (a.last_purchase-a.first_purchase))::int tx_days
 FROM master.customers c
 LEFT JOIN agg a ON a.customer_id=c.id
 WHERE c.id>0
 ORDER BY net_spend DESC,c.id''',
'inventory': '''WITH cutoff AS (SELECT processed_until,processed_until::date AS as_of_day FROM simulation.dataset),
 daily_sp AS (
  SELECT o.store_id,l.product_id,(e.occurred_at AT TIME ZONE 'Asia/Ho_Chi_Minh')::date AS day,
   sum(l.quantity) AS qty,sum(l.net) AS net
  FROM sales.invoices i JOIN simulation.events e ON e.id=i.id
  JOIN sales.orders o ON o.id=i.order_id JOIN sales.invoice_items l ON l.invoice_id=i.id,cutoff c
  WHERE i.id>='delivery:order:'||(c.as_of_day-30)::text
   AND e.occurred_at>c.processed_until-interval '28 days'
   AND (e.occurred_at AT TIME ZONE 'Asia/Ho_Chi_Minh')::date<c.as_of_day
  GROUP BY 1,2,3),
 sold AS (
  SELECT store_id,product_id,sum(qty) units,
   sum(qty) FILTER(WHERE day>=(SELECT as_of_day-7 FROM cutoff)) units_7d,
   round(sum(net)::numeric/nullif(sum(qty),0))::bigint unit_price,
   sqrt(greatest(0,(sum(qty::numeric*qty::numeric)-(sum(qty)::numeric*sum(qty)::numeric)/28.0)/27.0)) demand_std,
   json_object_agg(((SELECT as_of_day FROM cutoff)-1-day)::text, qty)
    FILTER(WHERE day>=(SELECT as_of_day-28 FROM cutoff)) daily_qty_offsets
  FROM daily_sp GROUP BY 1,2),
 pending AS (SELECT p.warehouse_id,p.product_id,sum(p.quantity-coalesce(r.qty,0)) incoming
  FROM procurement.purchase_orders p LEFT JOIN (SELECT purchase_id,sum(quantity) qty FROM procurement.goods_receipts GROUP BY 1) r ON r.purchase_id=p.id GROUP BY 1,2),
 sup_map AS (SELECT DISTINCT ON (p.product_id) p.product_id,s.name supplier_name
  FROM procurement.purchase_orders p JOIN master.suppliers s ON s.id=p.supplier_id ORDER BY p.product_id,p.id DESC),
 lot_exp AS (SELECT l.warehouse_id,l.product_id,
  sum(l.quantity) FILTER(WHERE l.expires_on<c.as_of_day) expired_qty,
  sum(l.quantity) FILTER(WHERE l.expires_on>=c.as_of_day AND l.expires_on<=c.as_of_day+3) exp_3d_qty,
  sum(l.quantity) FILTER(WHERE l.expires_on>=c.as_of_day AND l.expires_on<=c.as_of_day+7) exp_7d_qty
  FROM inventory.lots l,cutoff c WHERE l.quantity>0 AND l.expires_on IS NOT NULL GROUP BY 1,2)
 SELECT b.warehouse_id,s.name store,b.product_id,p.name product,b.quantity,b.reserved,b.value,
  b.quantity-b.reserved available,coalesce(d.units,0) sold_28d,coalesce(d.units_7d,0) sold_7d,
  coalesce(q.incoming,0) incoming,m.purchase_multiple,m.shelf_life_days,
  CASE WHEN b.quantity>0 THEN round(b.value::numeric/b.quantity)::bigint ELSE p.base_cost END unit_cost,
  coalesce(d.unit_price,round(p.base_cost*1.28)::bigint) unit_price,
  round(coalesce(d.demand_std,0)::numeric,3) demand_std,
  d.daily_qty_offsets,
  coalesce(le.expired_qty,0) expired_qty,coalesce(le.exp_3d_qty,0) exp_3d_qty,coalesce(le.exp_7d_qty,0) exp_7d_qty,
  coalesce(sm.supplier_name,'NCC Chuẩn') supplier_name
 FROM inventory.balances b JOIN master.stores s ON s.id=b.warehouse_id
 JOIN master.products p ON p.id=b.product_id JOIN master.product_policies m ON m.product_id=p.id
 LEFT JOIN sold d ON d.store_id=b.warehouse_id AND d.product_id=b.product_id
 LEFT JOIN pending q ON q.warehouse_id=b.warehouse_id AND q.product_id=b.product_id
 LEFT JOIN lot_exp le ON le.warehouse_id=b.warehouse_id AND le.product_id=b.product_id
 LEFT JOIN sup_map sm ON sm.product_id=b.product_id
 ORDER BY b.warehouse_id,b.product_id''',
'lots': '''WITH uc AS (SELECT b.warehouse_id,b.product_id,
  CASE WHEN b.quantity>0 THEN round(b.value::numeric/b.quantity)::bigint ELSE p.base_cost END unit_cost
  FROM inventory.balances b JOIN master.products p ON p.id=b.product_id)
 SELECT l.id,s.name store,p.name product,l.quantity,l.received_at,l.expires_on,
  ((SELECT processed_until::date FROM simulation.dataset)-l.received_at::date) age_days,
  l.expires_on-(SELECT processed_until::date FROM simulation.dataset) days_to_expiry,
  coalesce(u.unit_cost,p.base_cost) unit_cost,
  l.quantity*coalesce(u.unit_cost,p.base_cost) lot_value
 FROM inventory.lots l JOIN master.stores s ON s.id=l.warehouse_id JOIN master.products p ON p.id=l.product_id
 LEFT JOIN uc u ON u.warehouse_id=l.warehouse_id AND u.product_id=l.product_id
 WHERE l.quantity>0 ORDER BY l.expires_on NULLS LAST,l.received_at LIMIT 500''',
'lost': '''SELECT p.name,count(*) affected_order_lines,count(DISTINCT d.order_id) affected_orders,
 sum(d.requested-d.available) short_units FROM sales.lost_demand d JOIN master.products p ON p.id=d.product_id
 GROUP BY p.id ORDER BY short_units DESC''',
'suppliers': '''WITH r AS (SELECT g.purchase_id,count(*) receipts,sum(g.quantity) received,max(e.occurred_at) last_receipt
 FROM procurement.goods_receipts g JOIN simulation.events e ON e.id=g.id GROUP BY 1),
 debt AS (SELECT p.supplier_id,sum(f.outstanding) outstanding,
 sum(CASE WHEN f.due_at<(SELECT processed_until FROM simulation.dataset) THEN f.outstanding ELSE 0 END) overdue
 FROM finance.payables f JOIN procurement.goods_receipts g ON g.id=f.id
 JOIN procurement.purchase_orders p ON p.id=g.purchase_id GROUP BY 1)
 SELECT s.id,s.name,s.terms_days,count(p.id) purchase_lines,
 count(*) FILTER(WHERE r.received>=p.quantity) completed_lines,
 count(*) FILTER(WHERE r.received>=p.quantity AND r.last_receipt>p.expected_at) late_completed_lines,
 count(*) FILTER(WHERE coalesce(r.received,0)<p.quantity AND p.expected_at<(SELECT processed_until FROM simulation.dataset)) overdue_open_lines,
 count(*) FILTER(WHERE r.receipts>1) split_lines,
 coalesce(max(d.outstanding),0) outstanding,coalesce(max(d.overdue),0) overdue
 FROM master.suppliers s LEFT JOIN procurement.purchase_orders p ON p.supplier_id=s.id
 LEFT JOIN r ON r.purchase_id=p.id LEFT JOIN debt d ON d.supplier_id=s.id GROUP BY s.id ORDER BY outstanding DESC''',
'obligations': 'SELECT kind,id,due_at,outstanding FROM analytics.known_obligations ORDER BY due_at,id',
'cash_daily': '''WITH x AS (SELECT e.id,(e.occurred_at AT TIME ZONE 'Asia/Ho_Chi_Minh')::date AS day,
 sum(l.debit-l.credit) amount FROM accounting.journal_lines l JOIN simulation.events e ON e.id=l.event_id
 WHERE l.account_code IN ('CASH','BANK') AND e.kind NOT IN ('CAPITAL','LOAN_DRAW','LOAN_REPAY','ASSET_PURCHASE')
 GROUP BY e.id,e.occurred_at)
 SELECT day,sum(greatest(amount,0)) inflow,sum(greatest(-amount,0)) outflow FROM x GROUP BY day ORDER BY day''',
'invoices': '''SELECT i.id,e.occurred_at,s.name store,c.name customer,o.channel,i.net,i.tax,i.cost,
 i.net-i.cost gross_profit FROM sales.invoices i JOIN simulation.events e ON e.id=i.id
 JOIN sales.orders o ON o.id=i.order_id JOIN master.stores s ON s.id=o.store_id
 JOIN master.customers c ON c.id=o.customer_id ORDER BY e.occurred_at DESC,i.id LIMIT 100''',
'receivables': '''WITH paid AS MATERIALIZED (
 SELECT invoice_id,sum(amount) amount FROM finance.receipts GROUP BY invoice_id
), ret AS MATERIALIZED (
 SELECT invoice_id,sum(ar_credit) ar_credit FROM sales.returns GROUP BY invoice_id
), wo AS MATERIALIZED (
 SELECT invoice_id,sum(amount) amount FROM finance.writeoffs GROUP BY invoice_id
), open_invoices AS MATERIALIZED (
 SELECT i.id,i.order_id,i.due_at,
 i.net+i.tax-coalesce(p.amount,0)-coalesce(r.ar_credit,0)-coalesce(w.amount,0) outstanding
 FROM sales.invoices i LEFT JOIN paid p ON p.invoice_id=i.id
 LEFT JOIN ret r ON r.invoice_id=i.id
 LEFT JOIN wo w ON w.invoice_id=i.id
)
 SELECT i.id,c.name customer,i.due_at,i.outstanding FROM open_invoices i
 JOIN sales.orders o ON o.id=i.order_id JOIN master.customers c ON c.id=o.customer_id
 WHERE i.outstanding>0 ORDER BY i.due_at,i.id''',
'combos': '''WITH recent_inv AS MATERIALIZED (
 SELECT id AS invoice_id FROM sales.invoices ORDER BY id DESC LIMIT 6000
),
tot AS (SELECT count(*)::numeric AS n_orders FROM recent_inv),
items AS MATERIALIZED (
 SELECT DISTINCT l.invoice_id,l.product_id
 FROM sales.invoice_items l JOIN recent_inv r ON r.invoice_id=l.invoice_id
),
prod_cnt AS (SELECT product_id,count(*)::numeric AS cnt FROM items GROUP BY 1),
pairs AS (
 SELECT a.product_id AS p1,b.product_id AS p2,count(*)::numeric AS co_cnt
 FROM items a JOIN items b ON a.invoice_id=b.invoice_id AND a.product_id<b.product_id
 GROUP BY 1,2 HAVING count(*)>=15
)
SELECT pa.name AS product_a,pb.name AS product_b,pr.co_cnt::int AS co_orders,
 round(pr.co_cnt*100.0/nullif(t.n_orders,0),2) AS support_pct,
 round(pr.co_cnt*100.0/nullif(greatest(c1.cnt,1),0),1) AS confidence_pct,
 round((pr.co_cnt/nullif(t.n_orders,0))/nullif((c1.cnt/t.n_orders)*(c2.cnt/t.n_orders),0),2) AS lift_score
FROM pairs pr CROSS JOIN tot t
JOIN prod_cnt c1 ON c1.product_id=pr.p1 JOIN prod_cnt c2 ON c2.product_id=pr.p2
JOIN master.products pa ON pa.id=pr.p1 JOIN master.products pb ON pb.id=pr.p2
ORDER BY lift_score DESC,co_orders DESC LIMIT 20''',
}

# Read-only queries using the analytical read-only role on the exact same MVCC snapshot.
CHAT_ROLE_QUERIES = {
'store_pnl': '''WITH rev AS (
 SELECT d.store_id,SUM(d.net_sales) AS net_sales,SUM(d.cogs) AS cogs
 FROM dashboard_cache.daily_retail d GROUP BY d.store_id
),
opex AS (SELECT fe.store_id,SUM(fe.amount) AS opex FROM finance.expenses fe GROUP BY fe.store_id),
depr AS (SELECT a.store_id,SUM(dp.amount) AS depr FROM accounting.depreciation dp JOIN accounting.assets a ON a.id=dp.asset_id GROUP BY a.store_id),
fees AS (SELECT o.store_id,SUM(st.fee) AS fees FROM finance.settlements st JOIN finance.receipts rc ON rc.id=st.receipt_id JOIN sales.invoices i ON i.id=rc.invoice_id JOIN sales.orders o ON o.id=i.order_id GROUP BY o.store_id),
bd AS (SELECT o.store_id,SUM(w.amount) AS bad_debt FROM finance.writeoffs w JOIN sales.invoices i ON i.id=w.invoice_id JOIN sales.orders o ON o.id=i.order_id GROUP BY o.store_id),
adj AS (SELECT a.warehouse_id AS store_id,SUM(ABS(a.value)) AS shrink_loss FROM inventory.adjustments a GROUP BY a.warehouse_id)
SELECT s.name AS store,
 COALESCE(r.net_sales,0) AS net_sales,
 COALESCE(r.cogs,0) AS cogs,
 COALESCE(r.net_sales,0)-COALESCE(r.cogs,0) AS gross_profit,
 COALESCE(op.opex,0) AS opex,
 COALESCE(dp.depr,0) AS depreciation,
 COALESCE(f.fees,0) AS payment_fees,
 COALESCE(b.bad_debt,0) AS bad_debt,
 COALESCE(j.shrink_loss,0) AS shrink_loss,
 COALESCE(op.opex,0)+COALESCE(dp.depr,0)+COALESCE(f.fees,0)+COALESCE(b.bad_debt,0)+COALESCE(j.shrink_loss,0) AS expenses,
 (COALESCE(r.net_sales,0)-COALESCE(r.cogs,0))-(COALESCE(op.opex,0)+COALESCE(f.fees,0)+COALESCE(b.bad_debt,0)+COALESCE(j.shrink_loss,0)) AS ebitda,
 ROUND(((COALESCE(r.net_sales,0)-COALESCE(r.cogs,0))-(COALESCE(op.opex,0)+COALESCE(f.fees,0)+COALESCE(b.bad_debt,0)+COALESCE(j.shrink_loss,0)))*100.0/NULLIF(r.net_sales,0),2) AS ebitda_margin_pct,
 (COALESCE(r.net_sales,0)-COALESCE(r.cogs,0))-(COALESCE(op.opex,0)+COALESCE(dp.depr,0)+COALESCE(f.fees,0)+COALESCE(b.bad_debt,0)+COALESCE(j.shrink_loss,0)) AS profit_before_income_tax,
 ROUND(((COALESCE(r.net_sales,0)-COALESCE(r.cogs,0))-(COALESCE(op.opex,0)+COALESCE(dp.depr,0)+COALESCE(f.fees,0)+COALESCE(b.bad_debt,0)+COALESCE(j.shrink_loss,0)))*100.0/NULLIF(r.net_sales,0),2) AS net_margin_pct
FROM master.stores s
LEFT JOIN rev r ON r.store_id=s.id LEFT JOIN opex op ON op.store_id=s.id LEFT JOIN depr dp ON dp.store_id=s.id
LEFT JOIN fees f ON f.store_id=s.id LEFT JOIN bd b ON b.store_id=s.id LEFT JOIN adj j ON j.store_id=s.id
ORDER BY profit_before_income_tax DESC''',
'shrinkage': '''WITH rev AS (SELECT store_id,SUM(net_sales) AS net_sales FROM dashboard_cache.daily_retail GROUP BY 1),
adj AS (SELECT warehouse_id AS store_id,
 SUM(ABS(value)) FILTER(WHERE reason ILIKE '%EXPIR%') AS expiry_loss,
 SUM(ABS(value)) FILTER(WHERE reason NOT ILIKE '%EXPIR%') AS stocktake_loss,
 SUM(ABS(value)) AS total_shrink_loss
 FROM inventory.adjustments GROUP BY 1),
ret AS (SELECT o.store_id,COUNT(r.id) AS return_count,SUM(r.net) AS return_net
 FROM sales.returns r JOIN sales.invoices i ON i.id=r.invoice_id JOIN sales.orders o ON o.id=i.order_id GROUP BY 1)
SELECT s.name AS store,
 COALESCE(rv.net_sales,0) AS net_sales,
 COALESCE(a.expiry_loss,0) AS expiry_loss,
 COALESCE(a.stocktake_loss,0) AS stocktake_loss,
 COALESCE(a.total_shrink_loss,0) AS total_shrink_loss,
 COALESCE(rt.return_count,0) AS return_count,
 COALESCE(rt.return_net,0) AS return_net,
 ROUND(COALESCE(a.total_shrink_loss,0)*100.0/NULLIF(rv.net_sales,0),2) AS shrink_rate_pct,
 ROUND(COALESCE(rt.return_net,0)*100.0/NULLIF(rv.net_sales+COALESCE(rt.return_net,0),0),2) AS return_rate_pct
FROM master.stores s
LEFT JOIN rev rv ON rv.store_id=s.id LEFT JOIN adj a ON a.store_id=s.id LEFT JOIN ret rt ON rt.store_id=s.id
ORDER BY total_shrink_loss DESC''',
}

# Queries backed by exact, transactionally-maintained summaries in V4.
# The server uses these only when rollup_state.watermark equals the exported
# source snapshot; otherwise it keeps the direct-source queries above.
ROLLUP_QUERIES = {
 'balance_history': '''WITH monthly AS (
 SELECT date_trunc('month',r.day)::date AS month,
  sum(r.debit-r.credit) FILTER(WHERE r.account_code='STOCK') stock,
  sum(r.debit-r.credit) FILTER(WHERE r.account_code='AR') receivables,
  sum(r.credit-r.debit) FILTER(WHERE r.account_code='AP') payables,
  sum(r.debit-r.credit) FILTER(WHERE r.account_code IN ('BANK','CASH')) cash
 FROM dashboard_cache.daily_account_activity r GROUP BY 1)
 SELECT month,sum(stock) OVER(ORDER BY month) stock,sum(receivables) OVER(ORDER BY month) receivables,
  sum(payables) OVER(ORDER BY month) payables,sum(cash) OVER(ORDER BY month) cash
 FROM monthly ORDER BY month''',
 'daily_units': '''SELECT day,sum(sold_units) units FROM dashboard_cache.daily_products GROUP BY day ORDER BY day''',
 'monthly': '''SELECT date_trunc('month',r.day)::date AS month,
  sum(r.credit-r.debit) FILTER(WHERE r.account_code IN ('SALES','RETURNS')) net_sales,
  sum(r.debit-r.credit) FILTER(WHERE r.account_code='COGS') cogs,
  sum(r.debit-r.credit) FILTER(WHERE r.account_category='EXPENSE' AND r.account_code<>'COGS') expenses,
  sum(r.credit-r.debit) FILTER(WHERE r.account_category IN ('REVENUE','EXPENSE')) profit_before_income_tax
 FROM dashboard_cache.daily_account_activity r
 GROUP BY 1 ORDER BY 1''',
 'cashflow': '''SELECT date_trunc('month',r.day)::date AS month,
  CASE WHEN r.event_kind IN ('CAPITAL','LOAN_DRAW','LOAN_REPAY') THEN 'FINANCING'
       WHEN r.event_kind='ASSET_PURCHASE' THEN 'INVESTING' ELSE 'OPERATING' END activity,
  sum(r.debit-r.credit) amount
 FROM dashboard_cache.daily_account_activity r WHERE r.account_code IN ('CASH','BANK')
 GROUP BY 1,2 ORDER BY 1,2''',
 'daily': '''SELECT day,sum(net_sales) net_sales,sum(cogs) cogs
  FROM dashboard_cache.daily_retail GROUP BY day ORDER BY day''',
 'stores': '''SELECT s.name,sum(r.net_sales) net_sales,sum(r.cogs) cogs,
  sum(r.net_sales-r.cogs) gross_profit
  FROM dashboard_cache.daily_retail r JOIN master.stores s ON s.id=r.store_id
  GROUP BY s.id ORDER BY net_sales DESC''',
 'channels': '''SELECT channel,sum(net_sales) net_sales,sum(cogs) cogs,
  sum(net_sales-cogs) gross_profit FROM dashboard_cache.daily_retail
  GROUP BY channel ORDER BY net_sales DESC''',
 'products': '''SELECT p.id,p.name,sum(r.units) units,sum(r.net_sales) net_sales,sum(r.cogs) cogs,
  sum(r.net_sales-r.cogs) gross_profit FROM dashboard_cache.daily_products r
  JOIN master.products p ON p.id=r.product_id GROUP BY p.id ORDER BY net_sales DESC''',
 'cash_daily': '''SELECT day,inflow,outflow FROM dashboard_cache.daily_cash ORDER BY day''',
}

NOTES = {
 'balance_history':'Số dư lũy kế cuối từng tháng; tháng đang chạy là số dư tại checkpoint. Phải trả ở đây là công nợ nhà cung cấp (AP).',
 'aging':'Tổng hợp toàn bộ lô còn tồn không giới hạn dòng: định giá rủi ro hàng cận hạn ≤ 7 ngày / ≤ 30 ngày theo giá vốn để ưu tiên xả tồn hoặc điều chuyển.',
 'monthly':'Doanh thu thuần trừ trả hàng theo ngày phát sinh; lợi nhuận trước thuế thu nhập từ sổ kế toán. Tháng cuối có thể chưa đủ tháng.',
 'stores':'Lợi nhuận gộp = doanh thu thuần − giá vốn. Xem bảng Lãi/Lỗ ròng cửa hàng bên dưới để đối chiếu sau chi phí vận hành, khấu hao, phí thanh toán, nợ xấu và hao hụt.',
 'store_pnl':'Tách bạch EBITDA cửa hàng (trước khấu hao tài sản cố định đầu tư từ Hội sở — dùng đánh giá KPI Cửa hàng trưởng) và Lợi nhuận trước thuế (EBT = EBITDA − Khấu hao); khớp 100% sổ cái.',
 'supplier_po':'Gom đơn PO đề xuất theo Nhà cung cấp, kiểm tra ngưỡng đơn tối thiểu (MOV 15 triệu VND), tỷ lệ giao trễ lịch sử và cảnh báo nguy cơ bị giữ hàng (Credit Hold) nếu còn nợ quá hạn.',
 'working_capital':'Chu kỳ chuyển đổi tiền mặt CCC = DIO (số ngày tồn kho) + DSO (số ngày thu tiền) − DPO (số ngày trả chậm NCC) tính trên tốc độ doanh thu/giá vốn 90 ngày hoàn chỉnh gần nhất.',
 'model_health':'Giám sát SLA MLOps trên 4 mô hình dự báo vận hành: kiểm tra độ bao phủ thực nghiệm Pinball [q05, q95] so với mục tiêu 90%, độ chệch dự báo (Bias Drift) và khóa kiểm tra chống rò rỉ dữ liệu theo mốc thời gian.',
 'decision_ledger':'Sổ nhật ký kiểm toán khép kín: chống ghi trùng trên cùng mốc dữ liệu (Idempotent), tự động gộp PO khẩn cấp khi duyệt PO trọn gói theo NCC, và tách bạch Ngân sách Chi mua hàng (PO) với Giá trị Vốn/Doanh thu bảo vệ.',
 'shrinkage':'Theo dõi thất thoát tồn kho (hàng hủy hết hạn, lệch kiểm kê) và tỷ lệ trả hàng trên từng cửa hàng để kiểm soát gian lận/vận hành.',
 'combos':'Phân tích giỏ hàng từ 6.000 hóa đơn gần nhất kết hợp kiểm định độc lập Siêu bội (Hypergeometric 2×2) & hiệu chỉnh đa giả thuyết BH-FDR: chỉ xác lập combo khi Lift > 1,0 và q-value < 5%.',
 'channels':'Lợi nhuận gộp chưa trừ chi phí vận hành, phí và chi phí giao hàng.',
 'products':'Số lượng, doanh thu và giá vốn đã trừ trả hàng. Không gồm VAT.',
 'daily':'Tổng hợp doanh thu thuần, giá vốn và lợi nhuận gộp từ toàn bộ giao dịch bán lẻ phát sinh trong khoảng thời gian đã chọn.',
 'customers':'Loại khách vãng lai mã 0. Tích hợp xác suất còn hoạt động P(alive), số đơn dự kiến và CLV 90 ngày từ mô hình Học máy LightGBM-CLV.',
 'customer_groups':'Phân nhóm toàn bộ khách hàng định danh theo tần suất mua lặp lại và ngưỡng 60 ngày chưa phát sinh giao dịch mới.',
 'vip_at_risk':'Khách hàng thuộc nhóm 25% chi tiêu cao nhất (tối thiểu 3 đơn) có xác suất P(alive) suy giảm theo mô hình học máy LightGBM-CLV. Tách nhóm Nóng (ngưng 25–90 ngày) lên đầu để gọi giữ chân trực tiếp.',
 'expiry_rescue':'Phân tích các lô hạn ≤ 14 ngày vượt sức bán tự nhiên FEFO: chỉ đề xuất điều chuyển nội bộ khi giá trị thu hồi sau phí xe bảo ôn (180.000 VND/chuyến) cao hơn xả giảm giá tại chỗ.',
 'replenishment':'Gợi ý nhập hàng theo chính sách Học tăng cường Tồn kho Dễ hỏng (PPO–FEFO) có trần hạn dùng FEFO (tối đa 65% vòng đời), cộng dự phòng phương sai giao trễ của từng nhà cung cấp và làm tròn theo quy cách kiện.',
 'inventory':'Ảnh chụp tồn kho khả dụng, hàng đang đặt về, tốc độ bán 28 ngày và giá trị vốn tồn tại từng kho / cửa hàng ở mốc hiện tại.',
 'lots':'500 lô có hạn dùng gần nhất kèm giá trị vốn từng lô. Tổng hợp toàn chuỗi (không cắt 500 dòng) nằm ở bảng Tuổi tồn & Định giá rủi ro phía trên.',
 'lost':'Đếm dòng đơn thiếu hàng; số đơn giữa các sản phẩm có thể trùng. Số lượng thiếu (SL thiếu) phản ánh nhu cầu chưa đáp ứng theo dòng đơn, không phải doanh thu bị mất đã xác nhận.',
 'suppliers':'Đánh giá theo dòng đơn mua. Giao trễ = lần nhận đủ sau hạn giao cam kết; đơn chưa nhận đủ quá hạn được tách cột hiển thị riêng.',
 'obligations':'Số dương là phải chi, số âm là dự kiến thu; các khoản đã ghi nhận, không phải doanh số tương lai.',
 'cashflow':'Dòng tiền thực ở quỹ và ngân hàng; tiền mặt tại quầy cuối ngày được kết chuyển về tài khoản ngân hàng (Cash Sweep), loại khoản chờ đối soát khỏi tiền sẵn dùng.',
 'invoices':'100 hóa đơn mới nhất; số tiền trước điều chỉnh trả hàng để đối chiếu chứng từ gốc.',
}
