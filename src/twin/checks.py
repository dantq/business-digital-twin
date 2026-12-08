"""Cross-ledger checks. These complement, rather than replace, SQL constraints."""
from psycopg.types.json import Jsonb

CHECKS = {
 'journal_balance': '''SELECT e.id FROM accounting.journal_entries e LEFT JOIN accounting.journal_lines l ON l.event_id=e.id GROUP BY e.id HAVING count(l.line_no)<2 OR coalesce(sum(l.debit-l.credit),0)<>0''',
 'stock_cache': '''SELECT 1 FROM inventory.balances b FULL JOIN inventory.stock_balance s USING(warehouse_id,product_id) WHERE coalesce(b.quantity,0)<>coalesce(s.quantity,0) OR coalesce(b.value,0)<>coalesce(s.value,0)''',
 'stock_history': '''SELECT 1 FROM (SELECT sum(m.quantity) OVER(PARTITION BY warehouse_id,product_id ORDER BY e.occurred_at,m.event_id,m.line_no) q FROM inventory.stock_movements m JOIN simulation.events e ON e.id=m.event_id) t WHERE q<0''',
 'inventory_ledger': '''SELECT 1 WHERE (SELECT coalesce(sum(value),0) FROM inventory.stock_movements)<>(SELECT coalesce(sum(debit-credit),0) FROM accounting.journal_lines WHERE account_code='STOCK')''',
 'receivables_ledger': '''SELECT 1 WHERE (SELECT coalesce(sum(outstanding),0) FROM finance.receivables)<>(SELECT coalesce(sum(debit-credit),0) FROM accounting.journal_lines WHERE account_code='AR')''',
 'payables_ledger': '''SELECT 1 WHERE (SELECT coalesce(sum(outstanding),0) FROM finance.payables)<>(SELECT coalesce(sum(credit-debit),0) FROM accounting.journal_lines WHERE account_code='AP')''',
 'overpayments': '''SELECT id FROM finance.receivables WHERE outstanding<0 UNION ALL SELECT id FROM finance.payables WHERE outstanding<0''',
 'invoice_lines': '''SELECT i.id FROM sales.invoices i JOIN sales.order_items l ON l.order_id=i.order_id GROUP BY i.id HAVING i.net<>sum(l.quantity*l.unit_price-l.discount)''',
 'invoice_tax': '''SELECT i.id FROM sales.invoices i JOIN simulation.events e ON e.id=i.id JOIN reference.tax_rules r ON r.id=i.tax_rule WHERE i.tax<>round(i.net*r.rate) OR (e.occurred_at AT TIME ZONE 'Asia/Ho_Chi_Minh')::date<r.valid_from OR (r.valid_to IS NOT NULL AND (e.occurred_at AT TIME ZONE 'Asia/Ho_Chi_Minh')::date>=r.valid_to)''',
 'invoice_cost': '''SELECT i.id FROM sales.invoices i LEFT JOIN inventory.stock_movements m ON m.event_id=i.id GROUP BY i.id HAVING i.cost<>-coalesce(sum(m.value),0)''',
 'delivery_stock': '''SELECT i.id FROM sales.invoices i JOIN sales.order_items l ON l.order_id=i.order_id LEFT JOIN inventory.stock_movements m ON m.event_id=i.id AND m.line_no=l.line_no WHERE m.event_id IS NULL OR m.product_id<>l.product_id OR m.quantity<>-l.quantity''',
 'purchase_stock': '''SELECT r.id FROM procurement.goods_receipts r JOIN procurement.purchase_orders p ON p.id=r.purchase_id LEFT JOIN inventory.stock_movements m ON m.event_id=r.id WHERE m.event_id IS NULL OR m.product_id<>p.product_id OR m.warehouse_id<>p.warehouse_id OR m.quantity<>p.quantity OR m.value<>p.quantity*p.unit_cost''',
 'supplier_invoice': '''SELECT i.id FROM procurement.supplier_invoices i JOIN procurement.goods_receipts r ON r.id=i.id JOIN procurement.purchase_orders p ON p.id=r.purchase_id WHERE i.amount<>p.quantity*p.unit_cost''',
 'causality': '''SELECT e.id FROM simulation.events e JOIN simulation.events p ON p.id=e.cause_id WHERE e.occurred_at<p.occurred_at''',
 'no_future_postings': '''SELECT e.id FROM simulation.events e CROSS JOIN simulation.dataset d WHERE e.occurred_at>d.processed_until''',
 'queue_consistency': '''SELECT q.id FROM simulation.queue q LEFT JOIN simulation.events e ON e.id=q.id WHERE (q.processed AND e.id IS NULL) OR (NOT q.processed AND e.id IS NOT NULL)''',
 'due_events_processed': '''SELECT q.id FROM simulation.queue q CROSS JOIN simulation.dataset d WHERE NOT q.processed AND q.scheduled_at<=d.processed_until''',
 'order_state': '''SELECT o.id FROM sales.orders o LEFT JOIN sales.invoices i ON i.order_id=o.id WHERE (o.status='DELIVERED' AND i.id IS NULL) OR (o.status<>'DELIVERED' AND i.id IS NOT NULL) OR (o.status='LOST' AND NOT EXISTS(SELECT 1 FROM sales.lost_demand l WHERE l.order_id=o.id))''',
 'financial_event_journal': '''SELECT e.id FROM simulation.events e LEFT JOIN accounting.journal_entries j ON j.id=e.id WHERE (e.kind IN ('CAPITAL','GOODS_RECEIPT','CUSTOMER_PAYMENT','SUPPLIER_PAYMENT','EXPENSE') OR (e.kind='DELIVERY' AND EXISTS(SELECT 1 FROM sales.invoices i WHERE i.id=e.id))) AND j.id IS NULL''',
 'sales_ledger': '''SELECT 1 WHERE (SELECT coalesce(sum(net),0) FROM sales.invoices)<>(SELECT coalesce(sum(credit-debit),0) FROM accounting.journal_lines WHERE account_code='SALES')''',
 'expenses_ledger': '''SELECT 1 WHERE (SELECT coalesce(sum(amount),0) FROM finance.expenses)<>(SELECT coalesce(sum(debit-credit),0) FROM accounting.journal_lines WHERE account_code='OPEX')''',
 'tax_ledger': '''SELECT 1 WHERE (SELECT coalesce(sum(tax),0) FROM sales.invoices)<>(SELECT coalesce(sum(credit-debit),0) FROM accounting.journal_lines WHERE account_code='TAX')''',
 'cash_ledger': '''SELECT 1 WHERE (SELECT coalesce(sum(debit-credit),0) FROM accounting.journal_lines WHERE account_code='CASH') <> (SELECT coalesce(sum((payload->>'amount')::bigint),0) FROM simulation.events WHERE kind='CAPITAL')+(SELECT coalesce(sum(amount),0) FROM finance.receipts)-(SELECT coalesce(sum(amount),0) FROM finance.supplier_payments)-(SELECT coalesce(sum(amount),0) FROM finance.expenses)''',
}


def validate(conn, save=False):
    from .retail_checks import CHECKS as retail_checks
    from .enterprise_checks import CHECKS as enterprise_checks
    checks = {**CHECKS, **retail_checks, **enterprise_checks}
    results = {}
    for name,query in checks.items():
        bad = conn.execute(f'SELECT * FROM ({query}) check_rows LIMIT 1').fetchone()
        results[name] = bad is None
        if bad is not None:
            raise ValueError(f'Invariant failed: {name}: {bad}')
    if save:
        conn.execute('INSERT INTO audit.validation_results(watermark,results) SELECT processed_until,%s FROM simulation.dataset',(Jsonb(results),))
    return results


BENCHMARKS = [
 ('liquidity','Tiền tại quầy, ngân hàng, chờ đối soát và dư nợ vay?', 'SELECT * FROM analytics.liquidity'),
 ('cash_flow','Dòng tiền thực theo tháng và hoạt động?', 'SELECT * FROM analytics.cash_flow ORDER BY month,activity'),
 ('known_obligations','Các nghĩa vụ đã ghi nhận còn phải thu/chi?', 'SELECT * FROM analytics.known_obligations ORDER BY due_at,kind,id'),
 ('policy','Các quyết định tồn kho và giảm giá gần nhất?', 'SELECT p.* FROM simulation.policy_decisions p JOIN simulation.events e ON e.id=p.id ORDER BY e.occurred_at DESC,p.id LIMIT 20'),
 ('credit_rejected','Bao nhiêu đơn bị từ chối vì vượt hạn mức bán chịu?', "SELECT count(*) rejected FROM sales.order_decisions WHERE outcome='CREDIT_REJECTED'"),
 ('expiry','Bao nhiêu hàng bị loại do hết hạn?', "SELECT coalesce(sum(quantity),0) units,coalesce(sum(value),0) cost FROM inventory.adjustments WHERE reason='Expired lot: unsellable'"),
 ('revenue','Tổng doanh thu chưa thuế đã ghi nhận là bao nhiêu?', 'SELECT (SELECT coalesce(sum(net),0) FROM sales.invoices)-(SELECT coalesce(sum(net),0) FROM sales.returns) AS net_revenue'),
 ('receivables','Tổng công nợ khách hàng còn phải thu?', 'SELECT coalesce(sum(outstanding),0) AS outstanding FROM finance.receivables'),
 ('payables','Tổng tiền còn phải trả nhà cung cấp?', 'SELECT coalesce(sum(outstanding),0) AS outstanding FROM finance.payables'),
 ('inventory','Số lượng và giá trị tồn kho theo kho và sản phẩm?', 'SELECT * FROM inventory.stock_balance ORDER BY warehouse_id,product_id'),
 ('monthly','Doanh thu, giá vốn và chi phí theo tháng?', 'SELECT * FROM analytics.profit_loss ORDER BY month'),
 ('lost','Có bao nhiêu đơn bị mất do thiếu hàng?', "SELECT count(*) AS lost_orders FROM sales.orders WHERE status='LOST'"),
 ('overdue','Công nợ khách hàng quá hạn tại mốc dữ liệu?', 'SELECT coalesce(sum(outstanding),0) AS overdue FROM finance.receivables CROSS JOIN simulation.dataset WHERE due_at<processed_until AND outstanding>0'),
 ('partial','Có bao nhiêu hóa đơn đã nhận nhiều lần thanh toán?', 'SELECT count(*) AS invoices FROM (SELECT invoice_id FROM finance.receipts GROUP BY invoice_id HAVING count(*)>1) x'),
]


def benchmark(conn):
    import json
    watermark,version = conn.execute('SELECT processed_until,version FROM simulation.dataset').fetchone()
    if watermark is None:
        raise ValueError('Generate data before benchmarking')
    cases = BENCHMARKS + [
        ('returns','Bao nhiêu đơn trả hàng và tiền giảm trừ?', 'SELECT count(*) returns,coalesce(sum(net+tax),0) credit_amount FROM sales.returns'),
        ('refunds','Còn phải hoàn tiền bao nhiêu cho khách?', 'SELECT coalesce(sum(outstanding),0) refund_due FROM finance.refund_payables'),
        ('profit','Lợi nhuận trước thuế thu nhập theo tháng?', 'SELECT * FROM analytics.profit_loss ORDER BY month'),
        ('balance_sheet','Tài sản, nợ, vốn góp và kết quả tích lũy?', 'SELECT * FROM analytics.balance_sheet'),
    ]
    for key,question,query in cases:
        cur = conn.execute(query)
        columns = [c.name for c in cur.description]
        rows = [dict(zip(columns,r)) for r in cur.fetchall()]
        expected = json.loads(json.dumps(rows,default=str))
        conn.execute('''INSERT INTO audit.benchmark_cases VALUES(%s,%s,%s,%s,%s,%s)
           ON CONFLICT(id) DO UPDATE SET expected=excluded.expected,as_of=excluded.as_of,dataset_version=excluded.dataset_version''',
                     (key,question,query,Jsonb(expected),watermark,version))
    return len(cases)
