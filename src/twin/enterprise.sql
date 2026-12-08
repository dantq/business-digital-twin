CREATE TABLE accounting.balance_cache (account_code text PRIMARY KEY REFERENCES accounting.accounts, balance bigint NOT NULL);
CREATE INDEX order_customer ON sales.orders(customer_id);
CREATE TABLE master.customer_profiles (
 customer_id int PRIMARY KEY REFERENCES master.customers, joined_on date NOT NULL,
 preferred_category int NOT NULL REFERENCES master.categories, status text NOT NULL CHECK(status IN ('ACTIVE','INACTIVE')),
 visits int NOT NULL DEFAULT 0, last_purchase timestamptz
);
CREATE TABLE master.product_policies (
 product_id int PRIMARY KEY REFERENCES master.products, selling_unit text NOT NULL,
 purchase_multiple int NOT NULL CHECK(purchase_multiple>0), shelf_life_days int CHECK(shelf_life_days>0)
);
CREATE TABLE procurement.purchase_batches (
 id text PRIMARY KEY REFERENCES simulation.events, supplier_id int REFERENCES master.suppliers NOT NULL,
 warehouse_id int REFERENCES inventory.warehouses NOT NULL
);
CREATE TABLE procurement.purchase_batch_lines (
 purchase_id text PRIMARY KEY REFERENCES procurement.purchase_orders,
 batch_id text NOT NULL REFERENCES procurement.purchase_batches
);
ALTER TABLE procurement.goods_receipts DROP CONSTRAINT goods_receipts_purchase_id_key;
ALTER TABLE procurement.goods_receipts ADD COLUMN quantity int NOT NULL CHECK(quantity>0);
CREATE INDEX receipt_purchase ON procurement.goods_receipts(purchase_id);
CREATE TABLE inventory.lots (
 id text PRIMARY KEY, warehouse_id int REFERENCES inventory.warehouses NOT NULL,
 product_id int REFERENCES master.products NOT NULL, received_at timestamptz NOT NULL,
 expires_on date, quantity int NOT NULL CHECK(quantity>=0)
);
CREATE INDEX lot_available ON inventory.lots(warehouse_id,product_id,expires_on) WHERE quantity>0;
CREATE TABLE inventory.lot_movements (
 event_id text, line_no int, lot_id text REFERENCES inventory.lots, quantity int NOT NULL CHECK(quantity<>0),
 PRIMARY KEY(event_id,line_no,lot_id), FOREIGN KEY(event_id,line_no) REFERENCES inventory.stock_movements
);
CREATE TABLE finance.settlements (
 receipt_id text PRIMARY KEY REFERENCES finance.receipts, available_at timestamptz NOT NULL,
 gross bigint NOT NULL CHECK(gross>0), fee bigint NOT NULL CHECK(fee>=0 AND fee<gross),
 settled_by text UNIQUE REFERENCES simulation.events
);
CREATE TABLE finance.loan_movements (
 id text PRIMARY KEY REFERENCES simulation.events, principal_change bigint NOT NULL CHECK(principal_change<>0)
);
CREATE TABLE finance.writeoffs (
 id text PRIMARY KEY REFERENCES simulation.events, invoice_id text UNIQUE REFERENCES sales.invoices NOT NULL,
 amount bigint NOT NULL CHECK(amount>0)
);
CREATE TABLE finance.interest_accruals (id text PRIMARY KEY REFERENCES simulation.events, amount bigint NOT NULL CHECK(amount>0));
CREATE TABLE finance.interest_payments (id text PRIMARY KEY REFERENCES simulation.events, accrual_id text UNIQUE REFERENCES finance.interest_accruals, amount bigint NOT NULL CHECK(amount>0));
CREATE TABLE finance.payment_deferrals (
 id text PRIMARY KEY REFERENCES simulation.events, obligation text NOT NULL, amount bigint NOT NULL CHECK(amount>0),
 retry_at timestamptz NOT NULL, reason text NOT NULL
);
CREATE TABLE sales.order_decisions (
 order_id text PRIMARY KEY REFERENCES simulation.events, outcome text NOT NULL,
 reason text NOT NULL, requested jsonb NOT NULL, accepted jsonb NOT NULL
);
CREATE TABLE simulation.policy_decisions (
 id text PRIMARY KEY REFERENCES simulation.events, store_id int REFERENCES master.stores NOT NULL,
 observed_units numeric NOT NULL, reorder_days int NOT NULL, target_days int NOT NULL,
 markdown_bps int NOT NULL CHECK(markdown_bps BETWEEN 0 AND 2000), liquidity bigint NOT NULL,
 reason text NOT NULL
);
CREATE TABLE simulation.store_policy (
 store_id int PRIMARY KEY REFERENCES master.stores, decision_id text REFERENCES simulation.policy_decisions,
 reorder_days int NOT NULL DEFAULT 7, target_days int NOT NULL DEFAULT 21,
 markdown_bps int NOT NULL DEFAULT 0
);
CREATE OR REPLACE VIEW finance.receivables AS
SELECT i.id,i.due_at,i.net+i.tax AS total,i.net+i.tax-
 coalesce((SELECT sum(amount) FROM finance.receipts p WHERE p.invoice_id=i.id),0)-
 coalesce((SELECT sum(ar_credit) FROM sales.returns r WHERE r.invoice_id=i.id),0)-
 coalesce((SELECT sum(amount) FROM finance.writeoffs w WHERE w.invoice_id=i.id),0) AS outstanding
FROM sales.invoices i;
CREATE VIEW analytics.liquidity AS
SELECT coalesce(sum(debit-credit) FILTER(WHERE code='CASH'),0) till_cash,
 coalesce(sum(debit-credit) FILTER(WHERE code='BANK'),0) bank,
 coalesce(sum(debit-credit) FILTER(WHERE code='CLEARING'),0) pending_settlement,
 coalesce(sum(credit-debit) FILTER(WHERE code='LOAN'),0) loan_principal
FROM accounting.trial_balance;
CREATE VIEW analytics.cash_flow AS
SELECT date_trunc('month',e.occurred_at AT TIME ZONE 'Asia/Ho_Chi_Minh')::date AS month,
 CASE WHEN e.kind IN ('CAPITAL','LOAN_DRAW','LOAN_REPAY') THEN 'FINANCING'
      WHEN e.kind='ASSET_PURCHASE' THEN 'INVESTING' ELSE 'OPERATING' END activity,
 sum(l.debit-l.credit) amount
FROM accounting.journal_lines l JOIN simulation.events e ON e.id=l.event_id
WHERE l.account_code IN ('CASH','BANK') GROUP BY 1,2;
CREATE VIEW analytics.known_obligations AS
SELECT 'SUPPLIER' kind,p.id,p.due_at,p.outstanding FROM finance.payables p WHERE p.outstanding>0
UNION ALL
SELECT 'CUSTOMER',r.id,r.due_at,-r.outstanding FROM finance.receivables r WHERE r.outstanding>0
UNION ALL
SELECT 'EXPENSE',x.id,
 (date_trunc('month',e.occurred_at AT TIME ZONE 'Asia/Ho_Chi_Minh')+interval '1 month'+
 CASE WHEN f.category='SALARY' THEN interval '4 days 9 hours' ELSE interval '2 days 9 hours' END) AT TIME ZONE 'Asia/Ho_Chi_Minh',x.outstanding
FROM finance.expense_payables x JOIN finance.expenses f ON f.id=x.id JOIN simulation.events e ON e.id=x.id WHERE x.outstanding>0
UNION ALL
SELECT 'REFUND',x.id,e.occurred_at+interval '1 day',x.outstanding
FROM finance.refund_payables x JOIN simulation.events e ON e.id=x.id WHERE x.outstanding>0
UNION ALL
SELECT 'INTEREST',a.id,e.occurred_at,a.amount-coalesce(p.amount,0)
FROM finance.interest_accruals a JOIN simulation.events e ON e.id=a.id LEFT JOIN finance.interest_payments p ON p.accrual_id=a.id WHERE a.amount>coalesce(p.amount,0)
UNION ALL
SELECT 'SETTLEMENT',s.receipt_id,s.available_at,-(s.gross-s.fee) FROM finance.settlements s WHERE s.settled_by IS NULL;
CREATE VIEW procurement.purchase_units AS
SELECT p.id,p.supplier_id,p.warehouse_id,p.product_id,p.quantity AS selling_units,
 m.purchase_multiple AS selling_units_per_purchase_pack,p.quantity/m.purchase_multiple AS purchase_packs,
 p.unit_cost AS cost_per_selling_unit,p.expected_at FROM procurement.purchase_orders p JOIN master.product_policies m ON m.product_id=p.product_id;
CREATE VIEW analytics.customer_activity AS
SELECT c.id,c.name,c.segment,p.joined_on,p.status,p.visits,p.last_purchase
FROM master.customers c JOIN master.customer_profiles p ON p.customer_id=c.id;
CREATE OR REPLACE VIEW analytics.profit_loss AS
SELECT date_trunc('month',e.occurred_at AT TIME ZONE 'Asia/Ho_Chi_Minh')::date AS month,
 sum(CASE WHEN l.account_code IN ('SALES','RETURNS') THEN l.credit-l.debit ELSE 0 END) net_sales,
 sum(CASE WHEN l.account_code='COGS' THEN l.debit-l.credit ELSE 0 END) cogs,
 sum(CASE WHEN a.category='EXPENSE' AND l.account_code<>'COGS' THEN l.debit-l.credit ELSE 0 END) expenses,
 sum(CASE WHEN a.category IN ('REVENUE','EXPENSE') THEN l.credit-l.debit ELSE 0 END) profit_before_income_tax
FROM accounting.journal_lines l JOIN accounting.accounts a ON a.code=l.account_code JOIN simulation.events e ON e.id=l.event_id GROUP BY 1;
DO $$ DECLARE t text; BEGIN
 FOREACH t IN ARRAY ARRAY['master.product_policies','procurement.purchase_batches','procurement.purchase_batch_lines','inventory.lot_movements','finance.loan_movements','finance.writeoffs','finance.interest_accruals','finance.interest_payments','finance.payment_deferrals','sales.order_decisions','simulation.policy_decisions'] LOOP
  EXECUTE format('CREATE TRIGGER immutable_record BEFORE UPDATE OR DELETE ON %s FOR EACH ROW EXECUTE FUNCTION audit.immutable()',t);
 END LOOP;
END $$;
