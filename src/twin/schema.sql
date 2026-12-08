CREATE SCHEMA IF NOT EXISTS reference;
CREATE SCHEMA IF NOT EXISTS master;
CREATE SCHEMA IF NOT EXISTS sales;
CREATE SCHEMA IF NOT EXISTS inventory;
CREATE SCHEMA IF NOT EXISTS procurement;
CREATE SCHEMA IF NOT EXISTS finance;
CREATE SCHEMA IF NOT EXISTS accounting;
CREATE SCHEMA IF NOT EXISTS simulation;
CREATE SCHEMA IF NOT EXISTS audit;
CREATE SCHEMA IF NOT EXISTS analytics;

CREATE TABLE simulation.dataset (
 id int PRIMARY KEY CHECK(id=1), version text NOT NULL, config jsonb NOT NULL,
 origin text NOT NULL DEFAULT 'SIMULATED' CHECK(origin='SIMULATED'),
 start_date date NOT NULL, planned_through date, processed_until timestamptz,
 schema_hash text NOT NULL
);
CREATE TABLE reference.sources (id text PRIMARY KEY, title text NOT NULL, classification text NOT NULL CHECK(classification IN ('ASSUMPTION','EXTERNAL')), url text);
CREATE TABLE simulation.parameter_versions (
 id text PRIMARY KEY, source_id text NOT NULL REFERENCES reference.sources,
 effective_from date NOT NULL, effective_to date, assumption_version text NOT NULL,
 calibration_method text NOT NULL, scenario_id text NOT NULL, parameters jsonb NOT NULL,
 CHECK(effective_to IS NULL OR effective_to>effective_from)
);
CREATE TABLE reference.tax_rules (
 id text PRIMARY KEY, source_id text NOT NULL REFERENCES reference.sources,
 valid_from date NOT NULL, valid_to date, rate numeric(6,4) NOT NULL CHECK(rate>=0 AND rate<=1),
 CHECK(valid_to IS NULL OR valid_to>valid_from)
);
CREATE TABLE master.stores (id int PRIMARY KEY, name text NOT NULL);
CREATE TABLE master.categories (id int PRIMARY KEY, name text NOT NULL);
CREATE TABLE master.products (id int PRIMARY KEY, category_id int REFERENCES master.categories NOT NULL, name text NOT NULL, base_cost bigint NOT NULL CHECK(base_cost>0));
CREATE TABLE master.customers (id int PRIMARY KEY, name text NOT NULL, segment text NOT NULL);
CREATE TABLE master.suppliers (id int PRIMARY KEY, name text NOT NULL, terms_days int NOT NULL CHECK(terms_days>=0));
CREATE TABLE inventory.warehouses (id int PRIMARY KEY REFERENCES master.stores, name text NOT NULL);
CREATE TABLE simulation.events (
 id text PRIMARY KEY, occurred_at timestamptz NOT NULL, kind text NOT NULL,
 cause_id text REFERENCES simulation.events, parameter_version text NOT NULL REFERENCES simulation.parameter_versions,
 payload jsonb NOT NULL
);
CREATE INDEX events_time ON simulation.events(occurred_at,id);
CREATE TABLE simulation.queue (
 id text PRIMARY KEY, scheduled_at timestamptz NOT NULL, kind text NOT NULL,
 cause_id text REFERENCES simulation.events, payload jsonb NOT NULL,
 processed boolean NOT NULL DEFAULT false
);
CREATE INDEX queue_pending ON simulation.queue(scheduled_at,id) WHERE NOT processed;
CREATE TABLE accounting.accounts (code text PRIMARY KEY, name text NOT NULL, category text NOT NULL);
CREATE TABLE accounting.journal_entries (id text PRIMARY KEY REFERENCES simulation.events, memo text NOT NULL);
CREATE TABLE accounting.journal_lines (
 event_id text REFERENCES accounting.journal_entries NOT NULL, line_no int NOT NULL,
 account_code text REFERENCES accounting.accounts NOT NULL, debit bigint NOT NULL DEFAULT 0, credit bigint NOT NULL DEFAULT 0,
 PRIMARY KEY(event_id,line_no), CHECK((debit>0 AND credit=0) OR (credit>0 AND debit=0))
);
CREATE INDEX journal_account ON accounting.journal_lines(account_code);
CREATE TABLE sales.orders (
 id text PRIMARY KEY REFERENCES simulation.events, customer_id int REFERENCES master.customers NOT NULL,
 store_id int REFERENCES master.stores NOT NULL, status text NOT NULL CHECK(status IN ('PLACED','RESERVED','DELIVERED','LOST','CANCELLED'))
);
CREATE TABLE sales.order_items (
 order_id text REFERENCES sales.orders NOT NULL, line_no int NOT NULL,
 product_id int REFERENCES master.products NOT NULL, quantity int NOT NULL CHECK(quantity>0),
 unit_price bigint NOT NULL CHECK(unit_price>0), discount bigint NOT NULL CHECK(discount>=0),
 PRIMARY KEY(order_id,line_no), CHECK(discount<quantity*unit_price)
);
CREATE TABLE sales.deliveries (id text PRIMARY KEY REFERENCES simulation.events, order_id text REFERENCES sales.orders NOT NULL UNIQUE);
CREATE TABLE sales.invoices (
 id text PRIMARY KEY REFERENCES simulation.events, order_id text REFERENCES sales.orders NOT NULL UNIQUE,
 tax_rule text REFERENCES reference.tax_rules NOT NULL, net bigint NOT NULL CHECK(net>0),
 tax bigint NOT NULL CHECK(tax>=0), cost bigint NOT NULL CHECK(cost>=0), due_at timestamptz NOT NULL
);
CREATE TABLE sales.lost_demand (
 order_id text REFERENCES sales.orders, product_id int REFERENCES master.products,
 requested int NOT NULL, available int NOT NULL, reason text NOT NULL,
 PRIMARY KEY(order_id,product_id), CHECK(requested>available AND available>=0)
);
CREATE TABLE procurement.purchase_orders (
 id text PRIMARY KEY REFERENCES simulation.events, supplier_id int REFERENCES master.suppliers NOT NULL,
 warehouse_id int REFERENCES inventory.warehouses NOT NULL, product_id int REFERENCES master.products NOT NULL,
 quantity int NOT NULL CHECK(quantity>0), unit_cost bigint NOT NULL CHECK(unit_cost>0),
 expected_at timestamptz NOT NULL
);
CREATE TABLE procurement.goods_receipts (id text PRIMARY KEY REFERENCES simulation.events, purchase_id text REFERENCES procurement.purchase_orders UNIQUE NOT NULL);
CREATE TABLE procurement.supplier_invoices (
 id text PRIMARY KEY REFERENCES procurement.goods_receipts, amount bigint NOT NULL CHECK(amount>0), due_at timestamptz NOT NULL
);
CREATE TABLE inventory.stock_movements (
 event_id text REFERENCES simulation.events, line_no int NOT NULL,
 warehouse_id int REFERENCES inventory.warehouses NOT NULL, product_id int REFERENCES master.products NOT NULL,
 quantity int NOT NULL CHECK(quantity<>0), value bigint NOT NULL,
 PRIMARY KEY(event_id,line_no), CHECK((quantity>0 AND value>=0) OR (quantity<0 AND value<=0))
);
CREATE INDEX movement_stock ON inventory.stock_movements(warehouse_id,product_id);
CREATE TABLE inventory.balances (
 warehouse_id int REFERENCES inventory.warehouses, product_id int REFERENCES master.products,
 quantity int NOT NULL DEFAULT 0 CHECK(quantity>=0), value bigint NOT NULL DEFAULT 0 CHECK(value>=0),
 PRIMARY KEY(warehouse_id,product_id), CHECK(quantity<>0 OR value=0)
);
CREATE TABLE finance.receipts (id text PRIMARY KEY REFERENCES simulation.events, invoice_id text REFERENCES sales.invoices NOT NULL, amount bigint NOT NULL CHECK(amount>0));
CREATE INDEX receipt_invoice ON finance.receipts(invoice_id);
CREATE TABLE finance.supplier_payments (id text PRIMARY KEY REFERENCES simulation.events, invoice_id text REFERENCES procurement.supplier_invoices NOT NULL, amount bigint NOT NULL CHECK(amount>0));
CREATE INDEX supplier_payment_invoice ON finance.supplier_payments(invoice_id);
CREATE TABLE finance.expenses (id text PRIMARY KEY REFERENCES simulation.events, store_id int REFERENCES master.stores NOT NULL, category text NOT NULL, amount bigint NOT NULL CHECK(amount>0));
CREATE TABLE audit.validation_results (id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, checked_at timestamptz NOT NULL DEFAULT now(), watermark timestamptz, results jsonb NOT NULL);
CREATE TABLE audit.benchmark_cases (id text PRIMARY KEY, question text NOT NULL, sql text NOT NULL, expected jsonb NOT NULL, as_of timestamptz NOT NULL, dataset_version text NOT NULL);

CREATE VIEW inventory.stock_balance AS SELECT warehouse_id,product_id,sum(quantity) quantity,sum(value) value FROM inventory.stock_movements GROUP BY 1,2;
CREATE VIEW finance.receivables AS SELECT i.id,i.due_at,i.net+i.tax total,i.net+i.tax-coalesce(sum(r.amount),0) outstanding FROM sales.invoices i LEFT JOIN finance.receipts r ON r.invoice_id=i.id GROUP BY i.id;
CREATE VIEW finance.payables AS SELECT i.id,i.due_at,i.amount total,i.amount-coalesce(sum(p.amount),0) outstanding FROM procurement.supplier_invoices i LEFT JOIN finance.supplier_payments p ON p.invoice_id=i.id GROUP BY i.id;
CREATE VIEW accounting.trial_balance AS SELECT a.code,a.name,a.category,coalesce(sum(l.debit),0) debit,coalesce(sum(l.credit),0) credit FROM accounting.accounts a LEFT JOIN accounting.journal_lines l ON l.account_code=a.code GROUP BY a.code;
CREATE VIEW analytics.daily_sales AS SELECT (e.occurred_at AT TIME ZONE 'Asia/Ho_Chi_Minh')::date AS day,o.store_id,count(*) orders,sum(i.net) revenue,sum(i.tax) tax,sum(i.cost) cogs,sum(i.net-i.cost) gross_profit FROM sales.invoices i JOIN simulation.events e ON e.id=i.id JOIN sales.orders o ON o.id=i.order_id GROUP BY 1,2;
CREATE VIEW analytics.monthly_performance AS
 WITH s AS (SELECT date_trunc('month',day)::date AS month,sum(revenue) revenue,sum(cogs) cogs FROM analytics.daily_sales GROUP BY 1),
 x AS (SELECT date_trunc('month',e.occurred_at AT TIME ZONE 'Asia/Ho_Chi_Minh')::date AS month,sum(x.amount) expenses FROM finance.expenses x JOIN simulation.events e ON e.id=x.id GROUP BY 1)
 SELECT coalesce(s.month,x.month) AS month,coalesce(revenue,0) revenue,coalesce(cogs,0) cogs,coalesce(expenses,0) expenses,coalesce(revenue,0)-coalesce(cogs,0)-coalesce(expenses,0) operating_result FROM s FULL JOIN x USING(month);

CREATE FUNCTION accounting.ensure_balance() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE target text;
BEGIN
 IF TG_TABLE_NAME='journal_entries' THEN target:=NEW.id; ELSE target:=NEW.event_id; END IF;
 IF (SELECT count(*)<2 OR coalesce(sum(debit-credit),0)<>0 FROM accounting.journal_lines WHERE event_id=target) THEN
  RAISE EXCEPTION 'Unbalanced journal %',target;
 END IF;
 RETURN NULL;
END $$;
CREATE CONSTRAINT TRIGGER balanced_entry AFTER INSERT ON accounting.journal_entries DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION accounting.ensure_balance();
CREATE CONSTRAINT TRIGGER balanced_lines AFTER INSERT ON accounting.journal_lines DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION accounting.ensure_balance();
CREATE FUNCTION audit.immutable() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION 'Immutable posted record: %',TG_TABLE_NAME; END $$;
DO $$ DECLARE t text; BEGIN
 FOREACH t IN ARRAY ARRAY['simulation.events','accounting.journal_entries','accounting.journal_lines','sales.order_items','sales.deliveries','sales.invoices','sales.lost_demand','procurement.purchase_orders','procurement.goods_receipts','procurement.supplier_invoices','inventory.stock_movements','finance.receipts','finance.supplier_payments','finance.expenses','reference.tax_rules','simulation.parameter_versions'] LOOP
  EXECUTE format('CREATE TRIGGER immutable_record BEFORE UPDATE OR DELETE ON %s FOR EACH ROW EXECUTE FUNCTION audit.immutable()',t);
 END LOOP;
END $$;
