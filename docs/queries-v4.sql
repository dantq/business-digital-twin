-- Connect to twin. Read-only queries; all identities/transactions are simulated.
SELECT version,origin,start_date,processed_until,config FROM simulation.dataset;
SELECT table_schema,count(*) AS tables FROM information_schema.tables
WHERE table_type='BASE TABLE' AND table_schema NOT IN ('pg_catalog','information_schema') GROUP BY 1 ORDER BY 1;

-- Customers that have joined, including current activity and readable names.
SELECT * FROM analytics.customer_activity ORDER BY id LIMIT 100;
SELECT o.id,e.occurred_at,c.name AS customer,o.channel,o.status,p.name AS product,
 l.quantity,l.unit_price,l.discount
FROM sales.orders o JOIN simulation.events e ON e.id=o.id JOIN master.customers c ON c.id=o.customer_id
JOIN sales.order_items l ON l.order_id=o.id JOIN master.products p ON p.id=l.product_id
ORDER BY e.occurred_at DESC,o.id,l.line_no LIMIT 100;

SELECT * FROM analytics.liquidity;
SELECT * FROM analytics.balance_sheet;
SELECT * FROM analytics.profit_loss ORDER BY month;
SELECT * FROM analytics.cash_flow ORDER BY month,activity;
SELECT * FROM analytics.known_obligations ORDER BY due_at,kind LIMIT 100;

-- Known obligations by week; overdue is kept separate. This is not a sales forecast.
SELECT CASE WHEN o.due_at<d.processed_until THEN 'OVERDUE'
 ELSE to_char(date_trunc('week',o.due_at AT TIME ZONE 'Asia/Ho_Chi_Minh'),'YYYY-MM-DD') END AS bucket,
 sum(greatest(outstanding,0)) AS to_pay,sum(greatest(-outstanding,0)) AS expected_collection
FROM analytics.known_obligations o CROSS JOIN simulation.dataset d
WHERE o.due_at<=d.processed_until+interval '13 weeks' GROUP BY 1 ORDER BY 1;

SELECT b.warehouse_id,p.name,b.quantity,b.reserved,b.quantity-b.reserved AS available,b.value
FROM inventory.balances b JOIN master.products p ON p.id=b.product_id ORDER BY 1,2;
SELECT l.id,l.warehouse_id,p.name,l.quantity,l.expires_on FROM inventory.lots l
JOIN master.products p ON p.id=l.product_id WHERE l.quantity>0 ORDER BY l.expires_on NULLS LAST LIMIT 100;

SELECT * FROM procurement.purchase_units ORDER BY expected_at DESC LIMIT 100;
SELECT p.id,p.quantity AS ordered,coalesce(sum(r.quantity),0) AS received,p.expected_at
FROM procurement.purchase_orders p LEFT JOIN procurement.goods_receipts r ON r.purchase_id=p.id
GROUP BY p.id HAVING coalesce(sum(r.quantity),0)<p.quantity ORDER BY p.expected_at LIMIT 100;

SELECT e.occurred_at,d.* FROM simulation.policy_decisions d JOIN simulation.events e ON e.id=d.id
ORDER BY e.occurred_at DESC,d.store_id LIMIT 30;
SELECT outcome,count(*) FROM sales.order_decisions GROUP BY 1 ORDER BY 1;
SELECT d.* FROM sales.order_decisions d WHERE outcome IN ('CREDIT_REJECTED','PRICE_REJECTED') LIMIT 30;
SELECT * FROM finance.settlements WHERE settled_by IS NULL ORDER BY available_at LIMIT 30;
SELECT * FROM finance.payment_deferrals ORDER BY retry_at DESC LIMIT 30;
SELECT * FROM finance.writeoffs LIMIT 30;
SELECT * FROM audit.validation_results ORDER BY id DESC LIMIT 1;
