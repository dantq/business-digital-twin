"""Stateful enterprise operations. All rates are experimental assumptions."""
from datetime import timedelta
from decimal import Decimal
import math
from psycopg.types.json import Jsonb
from .model import START, TZ, SHELF_LIFE_DAYS, at, money, rng_for, cost_on, retail_price
from .behavior import profiles


def bootstrap(conn, config):
    with conn.cursor() as cur:
        cur.executemany('INSERT INTO accounting.accounts VALUES(%s,%s,%s)',[
            ('BANK','Bank balance','ASSET'),('CLEARING','Payment processor receivable','ASSET'),
            ('LOAN','Revolving credit principal','LIABILITY'),('INTEREST_PAY','Accrued interest','LIABILITY'),
            ('INTEREST','Borrowing expense','EXPENSE'),('FEES','Payment processing fees','EXPENSE'),
            ('BADDEBT','Customer debt write-off expense','EXPENSE')])
        cur.executemany('INSERT INTO master.product_policies VALUES(%s,%s,%s,%s)',[
            (p,'PACKAGED_SELLING_UNIT',1 if p%3==0 else 4,
             SHELF_LIFE_DAYS[(p-1)//6][(p-1)%6])
            for p in range(1,config.products+1)])
        cur.executemany('INSERT INTO simulation.store_policy(store_id) VALUES(%s)',[(s,) for s in range(1,config.stores+1)])
    conn.execute("INSERT INTO master.customers VALUES(0,'Khách vãng lai không định danh','anonymous')")


def plan_enterprise(conn, config, day):
    from .engine import queue
    for p in profiles(config):
        if p['joined']==day:
            queue(conn,f"join:{p['id']}",at(day),'CUSTOMER_JOIN',{'customer':p['id'],'category':p['category']})
        if p['left']==day:
            queue(conn,f"leave:{p['id']}",at(day),'CUSTOMER_LEAVE',{'customer':p['id']})
    queue(conn,f'expiry:{day}',at(day,5),'EXPIRE',{})
    if day.weekday()==0 or day==START:
        for store in range(1,config.stores+1):
            queue(conn,f'policy:{day}:{store}',at(day,5)+timedelta(minutes=30),'POLICY_REVIEW',{'store':store})
    queue(conn,f'treasury:{day}',at(day,23),'TREASURY',{})


def move_lots(conn, key, line, store, product, qty):
    when,kind,payload=conn.execute('SELECT occurred_at,kind,payload FROM simulation.events WHERE id=%s',(key,)).fetchone()
    day=when.astimezone(TZ).date()
    if qty>0:
        shelf=conn.execute('SELECT shelf_life_days FROM master.product_policies WHERE product_id=%s',(product,)).fetchone()[0]
        expiry=day+timedelta(days=shelf) if shelf else None
        if kind=='RETURN':
            expiry=conn.execute('''SELECT min(l.expires_on) FROM sales.returns r JOIN inventory.lot_movements m
              ON m.event_id=r.invoice_id AND m.line_no=r.line_no JOIN inventory.lots l ON l.id=m.lot_id WHERE r.id=%s''',(key,)).fetchone()[0]
        lot=f'{key}:{line}'
        conn.execute('INSERT INTO inventory.lots VALUES(%s,%s,%s,%s,%s,%s)',(lot,store,product,when,expiry,qty))
        conn.execute('INSERT INTO inventory.lot_movements VALUES(%s,%s,%s,%s)',(key,line,lot,qty))
        return
    remaining=-qty
    rows=conn.execute('''SELECT id,quantity,expires_on FROM inventory.lots WHERE warehouse_id=%s AND product_id=%s AND quantity>0
      ORDER BY expires_on NULLS LAST,received_at,id FOR UPDATE''',(store,product)).fetchall()
    for lot,available,expiry in rows:
        if kind=='DELIVERY' and expiry is not None and expiry<=day: continue
        take=min(remaining,available)
        conn.execute('UPDATE inventory.lots SET quantity=quantity-%s WHERE id=%s',(take,lot))
        conn.execute('INSERT INTO inventory.lot_movements VALUES(%s,%s,%s,%s)',(key,line,lot,-take))
        remaining-=take
        if not remaining: break
    if remaining: raise ValueError('Insufficient eligible lot quantity')


def balances(conn):
    values=dict(conn.execute("SELECT account_code,balance FROM accounting.balance_cache WHERE account_code IN ('CASH','BANK','CLEARING','LOAN')").fetchall())
    return values.get('CASH',0),values.get('BANK',0),values.get('CLEARING',0),-values.get('LOAN',0)


def fund(conn, config, key, when, amount):
    """Sweep tills, then draw only available credit. Never manufacture cash."""
    from .engine import record,journal
    till,bank,_,loan=balances(conn)
    if bank<amount and till:
        transfer=min(till,amount-bank)
        sweep=f'sweep:{key}'
        record(conn,sweep,when,'CASH_SWEEP',key,{'amount':transfer})
        journal(conn,sweep,[('CASH',transfer,0),('TILL',0,transfer)])
        bank+=transfer
    if bank<amount and loan<config.credit_line:
        draw=min(config.credit_line-loan,amount-bank)
        event=f'loan:{key}'
        record(conn,event,when,'LOAN_DRAW',key,{'amount':draw})
        conn.execute('INSERT INTO finance.loan_movements VALUES(%s,%s)',(event,draw))
        journal(conn,event,[('CASH',draw,0),('LOAN',0,draw)])
        bank+=draw
    return bank>=amount


def defer(conn,key,when,kind,cause,p,amount):
    from .engine import queue
    retry=when+timedelta(days=7)
    root=p.get('_obligation',key)
    payload=dict(p,_obligation=root)
    conn.execute('INSERT INTO finance.payment_deferrals VALUES(%s,%s,%s,%s,%s)',
        (key,root,amount,retry,'Insufficient liquid funds and exhausted configured credit line'))
    queue(conn,f'retry:{root}:{retry.isoformat()}',retry,kind,payload,cause)


def review_policy(conn,config,key,when,p):
    store=p['store']; since=when-timedelta(days=28)
    units=conn.execute('''SELECT coalesce(sum(l.quantity),0) FROM sales.invoice_items l JOIN sales.invoices i ON i.id=l.invoice_id
       JOIN sales.orders o ON o.id=i.order_id JOIN simulation.events e ON e.id=i.id WHERE o.store_id=%s AND e.occurred_at>=%s AND e.occurred_at<%s''',(store,since,when)).fetchone()[0]
    stock=conn.execute('SELECT sum(quantity-reserved) FROM inventory.balances WHERE warehouse_id=%s',(store,)).fetchone()[0]
    till,bank,_,_=balances(conn); liquid=till+bank
    low=liquid<config.liquidity_floor
    markdown=500 if units>0 and stock>float(units)/28*35 else 0
    point,target=(4,10) if low else (7,21)
    if not config.adaptive_policy: point,target,markdown=7,21,0
    reason='Liquidity conservation: reduce purchasing target' if low else 'Trailing 28-day sales and available inventory'
    if markdown: reason+='; excess coverage: 5% markdown'
    if not config.adaptive_policy: reason='Fixed-policy control scenario'
    conn.execute('INSERT INTO simulation.policy_decisions VALUES(%s,%s,%s,%s,%s,%s,%s,%s)',(key,store,units,point,target,markdown,liquid,reason))
    conn.execute('UPDATE simulation.store_policy SET decision_id=%s,reorder_days=%s,target_days=%s,markdown_bps=%s WHERE store_id=%s',(key,point,target,markdown,store))


def restock(conn,config,key,when):
    from .engine import record,queue
    from .retail import policy
    day=when.astimezone(TZ).date()
    rows=conn.execute('''SELECT b.warehouse_id,b.product_id,b.quantity,b.reserved,s.reorder_days,s.target_days,m.purchase_multiple
      FROM inventory.balances b JOIN simulation.store_policy s ON s.store_id=b.warehouse_id
      JOIN master.product_policies m ON m.product_id=b.product_id ORDER BY 1,2''').fetchall()
    observed=dict(((s,p),float(q)) for s,p,q in conn.execute('''SELECT o.store_id,l.product_id,sum(l.quantity)::numeric/28
      FROM sales.invoice_items l JOIN sales.invoices i ON i.id=l.invoice_id JOIN sales.orders o ON o.id=i.order_id
      JOIN simulation.events e ON e.id=i.id WHERE e.occurred_at>=%s AND e.occurred_at<%s GROUP BY 1,2''',(when-timedelta(days=28),when)).fetchall())
    pending_map=dict(((r[0],r[1]),r[2]) for r in conn.execute('''
      WITH r AS (SELECT purchase_id,sum(quantity) qty FROM procurement.goods_receipts GROUP BY 1)
      SELECT p.warehouse_id,p.product_id,coalesce(sum(p.quantity-coalesce(r.qty,0)),0)
      FROM procurement.purchase_orders p
      LEFT JOIN r ON r.purchase_id=p.id
      GROUP BY 1,2''').fetchall())
    batches=set()
    for store,product,quantity,reserved,reorder_days,target_days,multiple in rows:
        point,target=policy(config,product)
        if config.adaptive_policy and day>=START+timedelta(days=28):
            rate=max(.15,observed.get((store,product),0))
            point=max(multiple,math.ceil(rate*reorder_days)); target=max(point+multiple,math.ceil(rate*target_days))
        elif config.adaptive_policy:
            point=max(multiple,round(point*reorder_days/7)); target=max(point+multiple,round(target*target_days/21))
        pending=pending_map.get((store,product),0)
        available=quantity-reserved+pending
        if available>=point: continue
        supplier=1+(product-1)%config.suppliers; batch=f'purchase-batch:{day}:{store}:{supplier}'
        if batch not in batches:
            record(conn,batch,when,'PURCHASE_BATCH',key,{'store':store,'supplier':supplier})
            conn.execute('INSERT INTO procurement.purchase_batches VALUES(%s,%s,%s)',(batch,supplier,store)); batches.add(batch)
        po=f'purchase:{day}:{store}:{product}'; rng=rng_for(config,po)
        lead=2+supplier%4; late=rng.randint(2,7) if rng.random()<.12 else 0
        if config.scenario=='supply_shock' and day.month in (6,7): late+=14
        expected=when+timedelta(days=lead,hours=1); arrival=expected+timedelta(days=late)
        qty=math.ceil((target-available)/multiple)*multiple
        cost=cost_on(product,day)
        if config.scenario=='cost_shock' and day>=START+timedelta(days=60): cost=money(cost*Decimal('1.25'))
        record(conn,po,when,'PURCHASE_ORDER',batch,{'quantity':qty})
        conn.execute('INSERT INTO procurement.purchase_orders VALUES(%s,%s,%s,%s,%s,%s,%s)',(po,supplier,store,product,qty,cost,expected))
        conn.execute('INSERT INTO procurement.purchase_batch_lines VALUES(%s,%s)',(po,batch))
        first=max(1,qty*3//5) if rng.random()<.25 and qty>1 else qty
        queue(conn,f'receipt:{po}:1',arrival,'GOODS_RECEIPT',{'purchase':po,'qty':first},po)
        if first<qty: queue(conn,f'receipt:{po}:2',arrival+timedelta(days=rng.randint(2,6)),'GOODS_RECEIPT',{'purchase':po,'qty':qty-first},po)


def receive(conn,config,key,when,p):
    from .engine import move,journal,queue
    po=p['purchase']
    store,product,ordered,cost,terms=conn.execute('''SELECT p.warehouse_id,p.product_id,p.quantity,p.unit_cost,s.terms_days
      FROM procurement.purchase_orders p JOIN master.suppliers s ON s.id=p.supplier_id WHERE p.id=%s''',(po,)).fetchone()
    prior=conn.execute('SELECT coalesce(sum(quantity),0) FROM procurement.goods_receipts WHERE purchase_id=%s',(po,)).fetchone()[0]
    qty=p.get('qty',ordered)
    if qty<=0 or prior+qty>ordered: raise ValueError('Receipt exceeds purchase order')
    net=qty*cost; tax=money(Decimal(net)*Decimal('.10')); due=when+timedelta(days=terms)
    conn.execute('INSERT INTO procurement.goods_receipts VALUES(%s,%s,%s)',(key,po,qty))
    conn.execute('INSERT INTO procurement.supplier_invoices VALUES(%s,%s,%s,%s,%s)',(key,net+tax,due,net,tax))
    move(conn,key,1,store,product,qty,net)
    journal(conn,key,[('STOCK',net,0),('INPUT_TAX',tax,0),('AP',0,net+tax)])
    queue(conn,f'pay:{key}',due,'SUPPLIER_PAYMENT',{'invoice':key,'amount':net+tax},key)


def order_decision(conn,config,key,when,p):
    """Mutate accepted proposal before immutable order lines and reservations."""
    employee_role='Thu ngân' if p['channel']=='POS' else 'Nhân viên bán hàng'
    employees=[row[0] for row in conn.execute(
        'SELECT id FROM hr.employees WHERE store_id=%s AND job LIKE %s ORDER BY id',
        (p['store'],employee_role+'%')).fetchall()]
    if not employees:
        raise ValueError(f'No eligible {employee_role} employee for store {p["store"]}.')
    if p.get('employee_id') is None:
        p['employee_id']=rng_for(config,f'employee-assignment:{key}').choice(employees)
    elif p['employee_id'] not in employees:
        raise ValueError('Order employee must match its store and sales channel.')
    requested=[dict(x) for x in p['lines']]; day=when.astimezone(TZ).date()
    rng=rng_for(config,f'decision:{key}')
    markdown=conn.execute('SELECT markdown_bps FROM simulation.store_policy WHERE store_id=%s',(p['store'],)).fetchone()[0]
    used={x['product'] for x in p['lines']}; reason=[]
    for line in p['lines']:
        available=conn.execute('SELECT quantity-reserved FROM inventory.balances WHERE warehouse_id=%s AND product_id=%s',(p['store'],line['product'])).fetchone()[0]
        if available<line['qty'] and rng.random()<.6:
            candidate=conn.execute('''SELECT b.product_id FROM inventory.balances b JOIN master.products m ON m.id=b.product_id
              WHERE b.warehouse_id=%s AND m.category_id=%s AND b.quantity-b.reserved>=%s AND NOT(b.product_id=ANY(%s)) ORDER BY b.product_id LIMIT 1''',
              (p['store'],(line['product']-1)%6+1,line['qty'],list(used))).fetchone()
            if candidate:
                used.add(candidate[0]); line['product']=candidate[0]; line['unit_price']=retail_price(candidate[0],day)
                line['discount']=0; reason.append('Accepted same-category substitute')
        if markdown:
            line['discount']=min(line['qty']*line['unit_price']-1,line['discount']+money(Decimal(line['qty']*line['unit_price'])*markdown/10000))
    total=sum(x['qty']*x['unit_price']-x['discount'] for x in p['lines'])
    if p['channel']=='B2B':
        exposure=conn.execute('''SELECT coalesce(sum(r.outstanding),0) FROM finance.receivables r JOIN sales.invoices i ON i.id=r.id
          JOIN sales.orders o ON o.id=i.order_id WHERE o.customer_id=%s''',(p['customer'],)).fetchone()[0]
        reserved=conn.execute('''SELECT coalesce(sum(l.quantity*l.unit_price-l.discount),0) FROM sales.orders o
          JOIN sales.order_items l ON l.order_id=o.id WHERE o.customer_id=%s AND o.status='RESERVED' ''',(p['customer'],)).fetchone()[0]
        if exposure+money(Decimal(reserved)*Decimal('1.10'))+money(Decimal(total)*Decimal('1.10'))>config.customer_credit_limit:
            conn.execute("""INSERT INTO sales.orders(id,customer_id,store_id,status,channel,payment_method,employee_id)
              VALUES(%s,%s,%s,'CANCELLED',%s,%s,%s)""",
              (key,p['customer'],p['store'],p['channel'],p['payment_method'],p['employee_id']))
            conn.execute('INSERT INTO sales.order_decisions VALUES(%s,%s,%s,%s,%s)',(key,'CREDIT_REJECTED','Outstanding and reserved exposure exceeds credit limit',Jsonb(requested),Jsonb([])))
            return True
    # Price response is a declared elasticity model; not a measured causal effect.
    reference=sum(retail_price(x['product'],START)*x['qty'] for x in p['lines'])
    acceptance=min(1,(max(1,total)/reference)**(-p.get('price_sensitivity',1.2)))
    if rng.random()>acceptance:
        conn.execute("""INSERT INTO sales.orders(id,customer_id,store_id,status,channel,payment_method,employee_id)
          VALUES(%s,%s,%s,'CANCELLED',%s,%s,%s)""",
          (key,p['customer'],p['store'],p['channel'],p['payment_method'],p['employee_id']))
        conn.execute('INSERT INTO sales.order_decisions VALUES(%s,%s,%s,%s,%s)',(key,'PRICE_REJECTED','Price relative to customer reference basket',Jsonb(requested),Jsonb([])))
        return True
    conn.execute('INSERT INTO sales.order_decisions VALUES(%s,%s,%s,%s,%s)',(key,'PROPOSED', '; '.join(reason) or 'Subject to available stock',Jsonb(requested),Jsonb(p['lines'])))
    return False


def expire(conn,config,key,when):
    from .engine import record,move,journal
    from .retail import handle
    day=when.astimezone(TZ).date()
    rows=conn.execute('''SELECT warehouse_id,product_id,sum(quantity) FROM inventory.lots
      WHERE quantity>0 AND expires_on<=%s GROUP BY 1,2 ORDER BY 1,2''',(day,)).fetchall()
    for store,product,expired in rows:
        # Conservative cancellation releases entire orders touching an expired SKU.
        pending=conn.execute('''SELECT DISTINCT r.order_id FROM inventory.reservations r
          WHERE r.warehouse_id=%s AND r.product_id=%s AND r.status='ACTIVE' ORDER BY 1''',(store,product)).fetchall()
        for (order,) in pending:
            cancel=f'expiry-cancel:{order}'; p={'id':order,'store':store}
            record(conn,cancel,when,'CANCEL',key,p); handle(conn,config,cancel,when,'CANCEL',key,p)
        qty,value=conn.execute('SELECT quantity,value FROM inventory.balances WHERE warehouse_id=%s AND product_id=%s',(store,product)).fetchone()
        cost=value if expired==qty else money(Decimal(value)*expired/qty)
        event=f'{key}:{store}:{product}'
        record(conn,event,when,'EXPIRY_LOSS',key,{'quantity':expired})
        conn.execute('INSERT INTO inventory.adjustments VALUES(%s,%s,%s,%s,%s,%s)',(event,store,product,expired,cost,'Expired lot: unsellable'))
        move(conn,event,1,store,product,-expired,-cost)
        if cost: journal(conn,event,[('LOSS',cost,0),('STOCK',0,cost)])


def handle_enterprise(conn,config,key,when,kind,cause,p):
    from .engine import record,queue,journal
    day=when.astimezone(TZ).date()
    if kind=='CUSTOMER_JOIN':
        conn.execute("INSERT INTO master.customer_profiles VALUES(%s,%s,%s,'ACTIVE',0,NULL)",(p['customer'],day,p['category']))
    elif kind=='CUSTOMER_LEAVE':
        conn.execute("UPDATE master.customer_profiles SET status='INACTIVE' WHERE customer_id=%s",(p['customer'],))
    elif kind=='POLICY_REVIEW': review_policy(conn,config,key,when,p)
    elif kind=='RESTOCK': restock(conn,config,key,when)
    elif kind=='GOODS_RECEIPT': receive(conn,config,key,when,p)
    elif kind=='EXPIRE': expire(conn,config,key,when)
    elif kind=='ORDER': return order_decision(conn,config,key,when,p)
    elif kind in ('DELIVERY','CANCEL'):
        row=conn.execute('SELECT status FROM sales.orders WHERE id=%s',(p['id'],)).fetchone()
        if row and row[0]=='CANCELLED': return True
        if kind=='DELIVERY':
            # A lot expires at local midnight, before the scheduled 05:00 sweep.
            # Online deliveries can occur overnight. Cancel before releasing stock
            # rather than letting FEFO valuation fail midway through a delivery.
            shortages=conn.execute('''SELECT r.product_id FROM inventory.reservations r
              WHERE r.order_id=%s AND r.status='ACTIVE' AND r.quantity>(SELECT coalesce(sum(l.quantity),0)
              FROM inventory.lots l WHERE l.warehouse_id=r.warehouse_id AND l.product_id=r.product_id AND l.quantity>0
              AND (l.expires_on IS NULL OR l.expires_on>%s)) LIMIT 1''',(p['id'],day)).fetchone()
            if shortages:
                cancel=f'expired-at-delivery:{key}'
                payload={'id':p['id'],'store':p['store'],'reason':'Insufficient unexpired stock at delivery time'}
                record(conn,cancel,when,'CANCEL',key,payload)
                from .retail import handle
                handle(conn,config,cancel,when,'CANCEL',key,payload)
                return True
        return False
    elif kind=='CUSTOMER_PAYMENT':
        outstanding=conn.execute('SELECT outstanding FROM finance.receivables WHERE id=%s',(p['invoice'],)).fetchone()[0]
        amount=min(p['amount'],int(outstanding))
        if not amount: return True
        channel=conn.execute('SELECT o.channel FROM sales.invoices i JOIN sales.orders o ON o.id=i.order_id WHERE i.id=%s',(p['invoice'],)).fetchone()[0]
        clearing=p['method']=='CARD' or channel=='ONLINE'
        conn.execute('INSERT INTO finance.receipts VALUES(%s,%s,%s,%s)',(key,p['invoice'],amount,p['method']))
        account='CLEARING' if clearing else ('TILL' if p['method']=='CASH' else 'CASH')
        journal(conn,key,[(account,amount,0),('AR',0,amount)])
        if clearing:
            due=when+timedelta(days=config.card_settlement_days)
            fee=money(Decimal(amount)*config.card_fee_bps/10000)
            conn.execute('INSERT INTO finance.settlements VALUES(%s,%s,%s,%s,NULL)',(key,due,amount,fee))
            queue(conn,f'settle:{key}',due,'SETTLEMENT',{'receipt':key},key)
    elif kind=='SETTLEMENT':
        gross,fee,posted=conn.execute('SELECT gross,fee,settled_by FROM finance.settlements WHERE receipt_id=%s FOR UPDATE',(p['receipt'],)).fetchone()
        if posted: raise ValueError('Duplicate settlement')
        journal(conn,key,[('CASH',gross-fee,0),('FEES',fee,0),('CLEARING',0,gross)])
        conn.execute('UPDATE finance.settlements SET settled_by=%s WHERE receipt_id=%s',(key,p['receipt']))
    elif kind=='WRITE_OFF':
        amount=int(conn.execute('SELECT outstanding FROM finance.receivables WHERE id=%s',(p['invoice'],)).fetchone()[0])
        if amount:
            conn.execute('INSERT INTO finance.writeoffs VALUES(%s,%s,%s)',(key,p['invoice'],amount))
            journal(conn,key,[('BADDEBT',amount,0),('AR',0,amount)])
    elif kind=='TREASURY':
        till,bank,_,loan=balances(conn)
        if till:
            event=f'till-sweep:{key}'; record(conn,event,when,'CASH_SWEEP',key,{'amount':till})
            journal(conn,event,[('CASH',till,0),('TILL',0,till)]); bank+=till
        interest=money(Decimal(loan)*config.annual_interest_bps/10000/365)
        if interest:
            event=f'interest:{key}'; record(conn,event,when,'INTEREST_ACCRUAL',key,{'amount':interest})
            conn.execute('INSERT INTO finance.interest_accruals VALUES(%s,%s)',(event,interest))
            journal(conn,event,[('INTEREST',interest,0),('INTEREST_PAY',0,interest)])
            queue(conn,f'pay:{event}',when,'INTEREST_PAYMENT',{'accrual':event,'amount':interest},event)
        # Reserve cash for known 7-day liabilities before repaying principal.
        due=int(conn.execute("SELECT coalesce(sum(outstanding),0) FROM analytics.known_obligations WHERE kind IN ('SUPPLIER','EXPENSE','REFUND','INTEREST') AND outstanding>0 AND due_at<=%s",(when+timedelta(days=7),)).fetchone()[0])
        repay=min(loan,max(0,bank-config.liquidity_floor-due-interest))
        if repay:
            event=f'repay:{key}'; record(conn,event,when,'LOAN_REPAY',key,{'amount':repay})
            conn.execute('INSERT INTO finance.loan_movements VALUES(%s,%s)',(event,-repay))
            journal(conn,event,[('LOAN',repay,0),('CASH',0,repay)])
    elif kind in ('SUPPLIER_PAYMENT','EXPENSE_PAYMENT','REFUND','TAX_SETTLEMENT','INTEREST_PAYMENT'):
        if kind=='TAX_SETTLEMENT':
            output=max(0,int(conn.execute("SELECT credit-debit FROM accounting.trial_balance WHERE code='TAX'").fetchone()[0]))
            inputs=max(0,int(conn.execute("SELECT debit-credit FROM accounting.trial_balance WHERE code='INPUT_TAX'").fetchone()[0]))
            p['offset']=min(p['offset'],inputs,output)
            p['paid']=min(p['paid'],max(0,output-p['offset']))
        amount=p.get('paid',0) if kind=='TAX_SETTLEMENT' else p['amount']
        if amount and not fund(conn,config,key,when,amount):
            defer(conn,key,when,kind,cause,p,amount); return True
        if kind=='INTEREST_PAYMENT':
            conn.execute('INSERT INTO finance.interest_payments VALUES(%s,%s,%s)',(key,p['accrual'],amount))
            journal(conn,key,[('INTEREST_PAY',amount,0),('CASH',0,amount)])
        else: return False
    elif kind=='EXPENSE':
        if p['category'] in ('RENT','UTILITIES'):
            growth=Decimal('1.04') if p['category']=='RENT' else Decimal('1.06')
            p['amount']=money(Decimal(p['amount'])*growth**(day.year-START.year))
        return False
    else: return False
    return True
