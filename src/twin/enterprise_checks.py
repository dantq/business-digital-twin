"""Independent SQL reconciliations for the stateful enterprise extension."""
CHECKS = {
 'account_cache': '''SELECT a.code FROM accounting.trial_balance a LEFT JOIN accounting.balance_cache c ON c.account_code=a.code WHERE a.debit-a.credit<>coalesce(c.balance,0)''',
 'purchase_pack_units': '''SELECT p.id FROM procurement.purchase_orders p JOIN master.product_policies m ON m.product_id=p.product_id WHERE p.quantity%m.purchase_multiple<>0''',
 'supplier_invoice': '''SELECT i.id FROM procurement.supplier_invoices i JOIN procurement.goods_receipts r ON r.id=i.id JOIN procurement.purchase_orders p ON p.id=r.purchase_id WHERE i.net<>r.quantity*p.unit_cost OR i.amount<>i.net+i.tax OR i.tax<>round(i.net*.10)''',
 'purchase_stock': '''SELECT r.id FROM procurement.goods_receipts r JOIN procurement.purchase_orders p ON p.id=r.purchase_id LEFT JOIN inventory.stock_movements m ON m.event_id=r.id WHERE m.event_id IS NULL OR m.product_id<>p.product_id OR m.warehouse_id<>p.warehouse_id OR m.quantity<>r.quantity OR m.value<>r.quantity*p.unit_cost''',
 'purchase_limits': '''SELECT p.id FROM procurement.purchase_orders p JOIN procurement.goods_receipts r ON r.purchase_id=p.id GROUP BY p.id HAVING sum(r.quantity)>p.quantity''',
 'cash_nonnegative': '''SELECT code FROM accounting.trial_balance WHERE code IN ('CASH','BANK','CLEARING') AND debit-credit<0''',
 'cash_ledger': '''SELECT 1 WHERE
 (SELECT coalesce(sum(debit-credit),0) FROM accounting.journal_lines WHERE account_code IN ('CASH','BANK','CLEARING')) <>
 (SELECT coalesce(sum((payload->>'amount')::bigint),0) FROM simulation.events WHERE kind='CAPITAL')+
 (SELECT coalesce(sum(amount),0) FROM finance.receipts)+(SELECT coalesce(sum(principal_change),0) FROM finance.loan_movements)-
 (SELECT coalesce(sum(amount),0) FROM finance.supplier_payments)-(SELECT coalesce(sum(amount),0) FROM finance.expense_payments)-
 (SELECT coalesce(sum(amount),0) FROM finance.refunds)-(SELECT coalesce(sum(cost),0) FROM accounting.assets)-
 (SELECT coalesce(sum(paid),0) FROM finance.tax_settlements)-(SELECT coalesce(sum(fee),0) FROM finance.settlements WHERE settled_by IS NOT NULL)-
 (SELECT coalesce(sum(amount),0) FROM finance.interest_payments)''',
 'clearing_ledger': '''SELECT 1 WHERE (SELECT coalesce(sum(gross),0) FROM finance.settlements WHERE settled_by IS NULL)<>(SELECT coalesce(sum(debit-credit),0) FROM accounting.journal_lines WHERE account_code='CLEARING')''',
 'fees_ledger': '''SELECT 1 WHERE (SELECT coalesce(sum(fee),0) FROM finance.settlements WHERE settled_by IS NOT NULL)<>(SELECT coalesce(sum(debit-credit),0) FROM accounting.journal_lines WHERE account_code='FEES')''',
 'settlement_amount': '''SELECT s.receipt_id FROM finance.settlements s JOIN finance.receipts r ON r.id=s.receipt_id WHERE s.gross<>r.amount''',
 'settlement_time': '''SELECT s.receipt_id FROM finance.settlements s JOIN simulation.events e ON e.id=s.settled_by WHERE e.occurred_at<s.available_at''',
 'loan_ledger': '''SELECT 1 WHERE (SELECT coalesce(sum(principal_change),0) FROM finance.loan_movements)<>(SELECT coalesce(sum(credit-debit),0) FROM accounting.journal_lines WHERE account_code='LOAN')''',
 'loan_limit': '''SELECT 1 FROM analytics.liquidity CROSS JOIN simulation.dataset WHERE loan_principal<0 OR loan_principal>(config->>'credit_line')::bigint''',
 'writeoff_ledger': '''SELECT 1 WHERE (SELECT coalesce(sum(amount),0) FROM finance.writeoffs)<>(SELECT coalesce(sum(debit-credit),0) FROM accounting.journal_lines WHERE account_code='BADDEBT')''',
 'interest_ledger': '''SELECT 1 WHERE (SELECT coalesce(sum(amount),0) FROM finance.interest_accruals)<>(SELECT coalesce(sum(debit-credit),0) FROM accounting.journal_lines WHERE account_code='INTEREST')''',
 'interest_payable': '''SELECT 1 WHERE (SELECT coalesce(sum(amount),0) FROM finance.interest_accruals)-(SELECT coalesce(sum(amount),0) FROM finance.interest_payments)<>(SELECT coalesce(sum(credit-debit),0) FROM accounting.journal_lines WHERE account_code='INTEREST_PAY')''',
 'lot_stock': '''SELECT b.warehouse_id,b.product_id FROM inventory.balances b LEFT JOIN inventory.lots l USING(warehouse_id,product_id) GROUP BY b.warehouse_id,b.product_id HAVING b.quantity<>coalesce(sum(l.quantity),0)''',
 'lot_cache': '''SELECT l.id FROM inventory.lots l LEFT JOIN inventory.lot_movements m ON m.lot_id=l.id GROUP BY l.id HAVING l.quantity<>coalesce(sum(m.quantity),0)''',
 'lot_movement': '''SELECT s.event_id,s.line_no FROM inventory.stock_movements s LEFT JOIN inventory.lot_movements m USING(event_id,line_no) GROUP BY s.event_id,s.line_no HAVING s.quantity<>coalesce(sum(m.quantity),0)''',
 'lot_identity': '''SELECT m.event_id FROM inventory.lot_movements m JOIN inventory.lots l ON l.id=m.lot_id JOIN inventory.stock_movements s USING(event_id,line_no) WHERE l.warehouse_id<>s.warehouse_id OR l.product_id<>s.product_id OR sign(m.quantity)<>sign(s.quantity)''',
 'no_expired_sales': '''SELECT m.event_id FROM inventory.lot_movements m JOIN inventory.lots l ON l.id=m.lot_id JOIN simulation.events e ON e.id=m.event_id WHERE e.kind='DELIVERY' AND l.expires_on<=(e.occurred_at AT TIME ZONE 'Asia/Ho_Chi_Minh')::date''',
 'customer_join_before_order': '''SELECT o.id FROM sales.orders o JOIN simulation.events e ON e.id=o.id LEFT JOIN master.customer_profiles p ON p.customer_id=o.customer_id WHERE o.customer_id<>0 AND (p.customer_id IS NULL OR p.joined_on>(e.occurred_at AT TIME ZONE 'Asia/Ho_Chi_Minh')::date)''',
 'policy_no_future': '''SELECT p.id FROM simulation.policy_decisions p JOIN simulation.events e ON e.id=p.id CROSS JOIN simulation.dataset d WHERE e.occurred_at>d.processed_until''',
 'cash_flow_total': '''SELECT 1 WHERE (SELECT coalesce(sum(amount),0) FROM analytics.cash_flow)<>(SELECT coalesce(sum(debit-credit),0) FROM accounting.journal_lines WHERE account_code IN ('CASH','BANK'))''',
 'financial_event_journal': '''SELECT e.id FROM simulation.events e LEFT JOIN accounting.journal_entries j ON j.id=e.id
 WHERE (e.kind IN ('CAPITAL','GOODS_RECEIPT','EXPENSE','ASSET_PURCHASE','DEPRECIATION','RETURN','SETTLEMENT','LOAN_DRAW','LOAN_REPAY','CASH_SWEEP','INTEREST_ACCRUAL')
 OR EXISTS(SELECT 1 FROM finance.supplier_payments x WHERE x.id=e.id) OR EXISTS(SELECT 1 FROM finance.expense_payments x WHERE x.id=e.id)
 OR EXISTS(SELECT 1 FROM finance.refunds x WHERE x.id=e.id) OR EXISTS(SELECT 1 FROM finance.writeoffs x WHERE x.id=e.id)
 OR EXISTS(SELECT 1 FROM finance.interest_payments x WHERE x.id=e.id) OR EXISTS(SELECT 1 FROM sales.invoices x WHERE x.id=e.id)
 OR EXISTS(SELECT 1 FROM finance.receipts x WHERE x.id=e.id) OR EXISTS(SELECT 1 FROM inventory.adjustments x WHERE x.id=e.id AND x.value>0)
 OR EXISTS(SELECT 1 FROM finance.tax_settlements x WHERE x.id=e.id)) AND j.id IS NULL''',
}
