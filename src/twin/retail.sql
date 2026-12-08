CREATE SCHEMA hr;
ALTER TABLE sales.orders ADD COLUMN channel text NOT NULL DEFAULT 'POS' CHECK(channel IN ('POS','ONLINE','B2B'));
ALTER TABLE sales.orders ADD COLUMN payment_method text NOT NULL DEFAULT 'CASH' CHECK(payment_method IN ('CASH','CARD','TRANSFER'));
ALTER TABLE inventory.balances ADD COLUMN reserved int NOT NULL DEFAULT 0 CHECK(reserved>=0 AND reserved<=quantity);
ALTER TABLE finance.receipts ADD COLUMN method text NOT NULL DEFAULT 'CASH';
ALTER TABLE procurement.supplier_invoices ADD COLUMN net bigint NOT NULL DEFAULT 0;
ALTER TABLE procurement.supplier_invoices ADD COLUMN tax bigint NOT NULL DEFAULT 0;
ALTER TABLE procurement.supplier_invoices ADD CONSTRAINT supplier_total CHECK(amount=net+tax AND net>0 AND tax>=0);
CREATE INDEX purchase_pending_stock ON procurement.purchase_orders(warehouse_id,product_id);
CREATE TABLE inventory.reservations (
 order_id text REFERENCES sales.orders, line_no int, warehouse_id int REFERENCES inventory.warehouses,
 product_id int REFERENCES master.products, quantity int NOT NULL CHECK(quantity>0),
 status text NOT NULL CHECK(status IN ('ACTIVE','FULFILLED','RELEASED')),
 PRIMARY KEY(order_id,line_no), FOREIGN KEY(order_id,line_no) REFERENCES sales.order_items
);
CREATE TABLE sales.invoice_items (
 invoice_id text REFERENCES sales.invoices, line_no int, product_id int REFERENCES master.products,
 quantity int NOT NULL CHECK(quantity>0), net bigint NOT NULL CHECK(net>0), tax bigint NOT NULL CHECK(tax>=0),
 cost bigint NOT NULL CHECK(cost>=0), PRIMARY KEY(invoice_id,line_no)
);
CREATE TABLE sales.returns (
 id text PRIMARY KEY REFERENCES simulation.events, invoice_id text NOT NULL REFERENCES sales.invoices UNIQUE,
 line_no int NOT NULL, quantity int NOT NULL CHECK(quantity>0), net bigint NOT NULL CHECK(net>0),
 tax bigint NOT NULL CHECK(tax>=0), cost bigint NOT NULL CHECK(cost>=0), restock boolean NOT NULL,
 ar_credit bigint NOT NULL CHECK(ar_credit>=0), refund_due bigint NOT NULL CHECK(refund_due>=0),
 FOREIGN KEY(invoice_id,line_no) REFERENCES sales.invoice_items, CHECK(net+tax=ar_credit+refund_due)
);
CREATE TABLE finance.refunds (id text PRIMARY KEY REFERENCES simulation.events, return_id text NOT NULL REFERENCES sales.returns UNIQUE, amount bigint NOT NULL CHECK(amount>0));
CREATE TABLE inventory.adjustments (id text PRIMARY KEY REFERENCES simulation.events, warehouse_id int REFERENCES inventory.warehouses, product_id int REFERENCES master.products, quantity int NOT NULL CHECK(quantity>0), value bigint NOT NULL CHECK(value>=0), reason text NOT NULL);
CREATE TABLE hr.employees (id int PRIMARY KEY, store_id int REFERENCES master.stores NOT NULL, name text NOT NULL, job text NOT NULL, monthly_salary bigint NOT NULL CHECK(monthly_salary>0));
ALTER TABLE hr.employees ADD CONSTRAINT hr_employees_id_store_unique UNIQUE (id,store_id);
ALTER TABLE sales.orders ADD COLUMN employee_id int;
ALTER TABLE sales.orders ADD CONSTRAINT sales_orders_employee_store_fkey
 FOREIGN KEY (employee_id,store_id) REFERENCES hr.employees(id,store_id);
CREATE TABLE hr.payroll_accruals (event_id text REFERENCES finance.expenses, employee_id int REFERENCES hr.employees, amount bigint NOT NULL CHECK(amount>0), PRIMARY KEY(event_id,employee_id));
CREATE TABLE finance.expense_payments (id text PRIMARY KEY REFERENCES simulation.events, expense_id text REFERENCES finance.expenses UNIQUE NOT NULL, amount bigint NOT NULL CHECK(amount>0));
CREATE TABLE accounting.assets (id text PRIMARY KEY REFERENCES simulation.events, store_id int REFERENCES master.stores, name text NOT NULL, cost bigint NOT NULL CHECK(cost>0), useful_months int NOT NULL CHECK(useful_months>0));
CREATE TABLE accounting.depreciation (id text PRIMARY KEY REFERENCES simulation.events, asset_id text REFERENCES accounting.assets, period date NOT NULL, amount bigint NOT NULL CHECK(amount>0), UNIQUE(asset_id,period));
CREATE TABLE finance.tax_settlements (id text PRIMARY KEY REFERENCES simulation.events, offset_amount bigint NOT NULL CHECK(offset_amount>=0), paid bigint NOT NULL CHECK(paid>=0), CHECK(offset_amount+paid>0));
CREATE TABLE accounting.fiscal_periods (period_end date PRIMARY KEY, closed_by text NOT NULL REFERENCES simulation.events, snapshot jsonb NOT NULL);
CREATE TABLE reference.price_history (product_id int REFERENCES master.products, valid_from date NOT NULL, unit_cost bigint NOT NULL, unit_price bigint NOT NULL, source_id text REFERENCES reference.sources, PRIMARY KEY(product_id,valid_from));
CREATE INDEX reservation_active_stock ON inventory.reservations(warehouse_id,product_id) WHERE status='ACTIVE';
CREATE INDEX expense_payment_expense ON finance.expense_payments(expense_id);

CREATE OR REPLACE VIEW finance.receivables AS
SELECT i.id,i.due_at,i.net+i.tax AS total,i.net+i.tax-
 coalesce((SELECT sum(amount) FROM finance.receipts p WHERE p.invoice_id=i.id),0)-
 coalesce((SELECT sum(ar_credit) FROM sales.returns r WHERE r.invoice_id=i.id),0) AS outstanding
FROM sales.invoices i;
CREATE VIEW finance.refund_payables AS SELECT r.id,r.refund_due-coalesce(f.amount,0) outstanding FROM sales.returns r LEFT JOIN finance.refunds f ON f.return_id=r.id;
CREATE VIEW finance.expense_payables AS SELECT e.id,e.amount-coalesce(p.amount,0) outstanding FROM finance.expenses e LEFT JOIN finance.expense_payments p ON p.expense_id=e.id;
CREATE VIEW analytics.retail_daily AS
WITH entries AS (
 SELECT (e.occurred_at AT TIME ZONE 'Asia/Ho_Chi_Minh')::date AS day,o.store_id,o.channel,i.net AS net_sales,i.cost AS cogs
 FROM sales.invoices i JOIN sales.orders o ON o.id=i.order_id JOIN simulation.events e ON e.id=i.id
 UNION ALL
 SELECT (e.occurred_at AT TIME ZONE 'Asia/Ho_Chi_Minh')::date,o.store_id,o.channel,-r.net,-r.cost
 FROM sales.returns r JOIN sales.invoices i ON i.id=r.invoice_id JOIN sales.orders o ON o.id=i.order_id JOIN simulation.events e ON e.id=r.id)
SELECT day,store_id,channel,sum(net_sales) net_sales,sum(cogs) cogs FROM entries GROUP BY 1,2,3;
CREATE VIEW analytics.profit_loss AS
SELECT date_trunc('month',e.occurred_at AT TIME ZONE 'Asia/Ho_Chi_Minh')::date AS month,
 sum(CASE WHEN l.account_code IN ('SALES','RETURNS') THEN l.credit-l.debit ELSE 0 END) net_sales,
 sum(CASE WHEN l.account_code='COGS' THEN l.debit-l.credit ELSE 0 END) cogs,
 sum(CASE WHEN l.account_code IN ('OPEX','LOSS','DEPR') THEN l.debit-l.credit ELSE 0 END) expenses,
 sum(CASE WHEN a.category IN ('REVENUE','EXPENSE') THEN l.credit-l.debit ELSE 0 END) profit_before_income_tax
FROM accounting.journal_lines l JOIN accounting.accounts a ON a.code=l.account_code JOIN simulation.events e ON e.id=l.event_id GROUP BY 1;
CREATE VIEW analytics.balance_sheet AS
SELECT sum(CASE WHEN category='ASSET' THEN debit-credit ELSE 0 END) assets,
 sum(CASE WHEN category='LIABILITY' THEN credit-debit ELSE 0 END) liabilities,
 sum(CASE WHEN category='EQUITY' THEN credit-debit ELSE 0 END) contributed_equity,
 sum(CASE WHEN category IN ('REVENUE','EXPENSE') THEN credit-debit ELSE 0 END) accumulated_result
FROM accounting.trial_balance;
CREATE OR REPLACE VIEW analytics.monthly_performance AS
SELECT month,net_sales AS revenue,cogs,expenses,profit_before_income_tax AS operating_result FROM analytics.profit_loss;

CREATE FUNCTION accounting.guard_closed_period() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE key text; posting_day date;
BEGIN
 IF TG_TABLE_NAME='journal_entries' THEN key:=NEW.id; ELSE key:=NEW.event_id; END IF;
 SELECT (occurred_at AT TIME ZONE 'Asia/Ho_Chi_Minh')::date INTO posting_day FROM simulation.events WHERE id=key;
 IF posting_day<=(SELECT max(period_end) FROM accounting.fiscal_periods) THEN RAISE EXCEPTION 'Period closed for %',key; END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER guard_period_entry BEFORE INSERT ON accounting.journal_entries FOR EACH ROW EXECUTE FUNCTION accounting.guard_closed_period();
CREATE TRIGGER guard_period_line BEFORE INSERT ON accounting.journal_lines FOR EACH ROW EXECUTE FUNCTION accounting.guard_closed_period();
DO $$ DECLARE t text; BEGIN
 FOREACH t IN ARRAY ARRAY['sales.invoice_items','sales.returns','finance.refunds','inventory.adjustments','hr.payroll_accruals','finance.expense_payments','accounting.assets','accounting.depreciation','finance.tax_settlements','accounting.fiscal_periods','reference.price_history'] LOOP
  EXECUTE format('CREATE TRIGGER immutable_record BEFORE UPDATE OR DELETE ON %s FOR EACH ROW EXECUTE FUNCTION audit.immutable()',t);
 END LOOP;
END $$;
