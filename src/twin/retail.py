"""Retail operations with reservations, returns, accruals and period controls."""
import calendar
from datetime import date, datetime, timedelta
from decimal import Decimal
from psycopg.types.json import Jsonb
from .model import START,TZ,at,base_cost,cost_on,retail_price,money,rng_for
from .catalog import customer_name


def policy(config, product):
    weights = (5,4,3,2,2,1)
    weight_total = sum(weights[(p-1)%6] for p in range(1,config.products+1))
    expected = config.orders_per_day/config.stores*2.5*1.4*weights[(product-1)%6]/weight_total
    return max(5,round(expected*7)),max(15,round(expected*21))


def month_after(day):
    return date(day.year+1,1,1) if day.month==12 else date(day.year,day.month+1,1)


def daily_share(monthly,day):
    days = calendar.monthrange(day.year,day.month)[1]
    return monthly//days + (monthly%days if day.day==days else 0)


def bootstrap(conn,config):
    from .engine import record,journal,process
    accounts = [('RETURNS','Sales returns','REVENUE'),('REFUNDS','Refunds payable','LIABILITY'),
                ('EXP_PAY','Accrued operating expenses','LIABILITY'),('INPUT_TAX','Illustrative recoverable input tax','ASSET'),
                ('LOSS','Inventory losses','EXPENSE'),('ASSETS','Store equipment','ASSET'),
                ('ACC_DEPR','Accumulated depreciation','ASSET'),('DEPR','Depreciation expense','EXPENSE')]
    with conn.cursor() as cur:
        cur.executemany('INSERT INTO accounting.accounts VALUES(%s,%s,%s)',accounts)
        for store in range(1,config.stores+1):
            # Realistic staffing: ~12 people per store for 200 orders/day.
            # 1 manager, 1 deputy, 3 cashiers, 3 stock/warehouse, 3 sales floor, 1 security.
            staff = [
                ('Quản lý cửa hàng',         15000000),
                ('Phó quản lý',              12000000),
                ('Thu ngân ca sáng',          8000000),
                ('Thu ngân ca chiều',         8000000),
                ('Thu ngân ca tối',           8000000),
                ('Nhân viên kho 1',           7500000),
                ('Nhân viên kho 2',           7500000),
                ('Nhân viên kho 3',           7500000),
                ('Nhân viên bán hàng 1',      7000000),
                ('Nhân viên bán hàng 2',      7000000),
                ('Nhân viên bán hàng 3',      7000000),
                ('Bảo vệ',                    6000000),
            ]
            cur.executemany('INSERT INTO hr.employees VALUES(%s,%s,%s,%s,%s)',
                [(store*100+n, store, customer_name(5000+store*100+n), job, salary)
                 for n,(job,salary) in enumerate(staff,1)])
    for store in range(1,config.stores+1):
        key=f'asset:{store}'
        record(conn,key,at(START),'ASSET_PURCHASE','opening',{'amount':120000000})
        conn.execute('INSERT INTO accounting.assets VALUES(%s,%s,%s,%s,60)',(key,store,'Thiết bị cửa hàng mô phỏng',120000000))
        journal(conn,key,[('ASSETS',120000000,0),('CASH',0,120000000)])
        for product in range(1,config.products+1):
            _,target=policy(config,product)
            multiple=conn.execute('SELECT purchase_multiple FROM master.product_policies WHERE product_id=%s',(product,)).fetchone()[0]
            target=((target+multiple-1)//multiple)*multiple
            po=f'initial-purchase:{store}:{product}'
            record(conn,po,at(START),'PURCHASE_ORDER','opening',{'opening_stock':True})
            conn.execute('INSERT INTO procurement.purchase_orders VALUES(%s,%s,%s,%s,%s,%s,%s)',
                         (po,1+(product-1)%config.suppliers,store,product,target,base_cost(product),at(START)))
            process(conn,config,f'receipt:{po}',at(START),'GOODS_RECEIPT',po,{'purchase':po})
    conn.execute("INSERT INTO reference.sources VALUES('IAS2','IAS 2: cost and expense principles; not full compliance','EXTERNAL','https://www.ifrs.org/issued-standards/list-of-standards/ias-2-inventories/'),('IFRS15','Revenue transfer principles; not full compliance','EXTERNAL','https://www.ifrs.org/issued-standards/list-of-standards/ifrs-15-revenue-from-contracts-with-customers/')")


def plan_operations(conn,config,day):
    from .engine import queue
    if day.day==1:
        with conn.cursor() as cur:
            cur.executemany('INSERT INTO reference.price_history VALUES(%s,%s,%s,%s,%s)',
                [(p,day,cost_on(p,day),retail_price(p,day),'MODEL_V4') for p in range(1,config.products+1)])
    for store in range(1,config.stores+1):
        # Realistic operating costs for a minimart/specialty store in Vietnam 2022:
        # SALARY: computed from actual employee table (sum of monthly_salary per store).
        # RENT: 25M/month for ~200m2 urban storefront (Ho Chi Minh City).
        # UTILITIES: 8M/month (electricity POS+refrigeration+lighting, water).
        # SECURITY: 3M/month (1 security guard, outsourced).
        for category,total in [('SALARY',None),('RENT',25000000),('UTILITIES',8000000),('SECURITY',3000000)]:
            if category=='SALARY':
                # Dynamic: sum from hr.employees so it auto-scales with staffing changes.
                total_salary=conn.execute(
                    'SELECT coalesce(sum(monthly_salary),0) FROM hr.employees WHERE store_id=%s',(store,)
                ).fetchone()[0]
                amount=daily_share(int(total_salary),day)
            else:
                amount=daily_share(total,day)
            queue(conn,f'accrual:{day}:{store}:{category}',at(day,21),'EXPENSE',
                  {'store':store,'category':category,'amount':amount})
        if day.day==15:
            queue(conn,f'stocktake:{day}:{store}',at(day,7),'STOCKTAKE',{'store':store})
    if day.day==calendar.monthrange(day.year,day.month)[1]:
        for asset,amount,months in conn.execute('SELECT id,cost,useful_months FROM accounting.assets ORDER BY id').fetchall():
            n=(day.year-START.year)*12+day.month-START.month
            if n<months:
                amount = amount//months+(amount%months if n==months-1 else 0)
                queue(conn,f'depreciation:{day}:{asset}',at(day,22),'DEPRECIATION',{'asset':asset,'amount':amount,'period':day.isoformat()})
        queue(conn,f'zz-close:{day}',at(day+timedelta(days=1)),'CLOSE_PERIOD',{'end':day.isoformat()})


def handle(conn,config,key,when,kind,cause,p):
    from .engine import record,queue,journal,move
    from .enterprise import handle_enterprise
    if handle_enterprise(conn,config,key,when,kind,cause,p):
        return
    day=when.astimezone(TZ).date()
    if kind=='RESTOCK':
        if config.scenario=='supply_shock' and day.month in (6,7): return
        pending_map=dict(((r[0],r[1]),r[2]) for r in conn.execute('''
          SELECT p.warehouse_id,p.product_id,coalesce(sum(p.quantity),0)
          FROM procurement.purchase_orders p LEFT JOIN procurement.goods_receipts r ON r.purchase_id=p.id
          WHERE r.id IS NULL GROUP BY 1,2''').fetchall())
        for store,product,quantity,reserved in conn.execute('SELECT warehouse_id,product_id,quantity,reserved FROM inventory.balances ORDER BY 1,2').fetchall():
            point,target=policy(config,product)
            pending=pending_map.get((store,product),0)
            available=quantity-reserved+pending
            if available>=point: continue
            po=f'purchase:{day}:{store}:{product}'
            arrival=when+timedelta(days=rng_for(config,po).randint(2,5),hours=1)
            record(conn,po,when,'PURCHASE_ORDER',key,{})
            conn.execute('INSERT INTO procurement.purchase_orders VALUES(%s,%s,%s,%s,%s,%s,%s)',(po,1+(product-1)%config.suppliers,store,product,target-available,cost_on(product,day),arrival))
            queue(conn,f'receipt:{po}',arrival,'GOODS_RECEIPT',{'purchase':po},po)
    elif kind=='GOODS_RECEIPT':
        po=p['purchase']
        store,product,qty,cost,terms=conn.execute('''SELECT p.warehouse_id,p.product_id,p.quantity,p.unit_cost,s.terms_days FROM procurement.purchase_orders p JOIN master.suppliers s ON s.id=p.supplier_id WHERE p.id=%s''',(po,)).fetchone()
        net=qty*cost
        tax=money(Decimal(net)*Decimal('.10'))
        due=when+timedelta(days=terms)
        conn.execute('INSERT INTO procurement.goods_receipts VALUES(%s,%s)',(key,po))
        conn.execute('INSERT INTO procurement.supplier_invoices VALUES(%s,%s,%s,%s,%s)',(key,net+tax,due,net,tax))
        move(conn,key,1,store,product,qty,net)
        journal(conn,key,[('STOCK',net,0),('INPUT_TAX',tax,0),('AP',0,net+tax)])
        queue(conn,f'pay:{key}',due,'SUPPLIER_PAYMENT',{'invoice':key,'amount':net+tax},key)
    elif kind=='ORDER':
        conn.execute("""INSERT INTO sales.orders(id,customer_id,store_id,status,channel,payment_method,employee_id)
          VALUES(%s,%s,%s,'PLACED',%s,%s,%s)""",
          (key,p['customer'],p['store'],p['channel'],p['payment_method'],p['employee_id']))
        with conn.cursor() as cur:
            cur.executemany('INSERT INTO sales.order_items VALUES(%s,%s,%s,%s,%s,%s)',[(key,n,x['product'],x['qty'],x['unit_price'],x['discount']) for n,x in enumerate(p['lines'],1)])
        missing=[]
        for line in p['lines']:
            available=conn.execute('SELECT quantity-reserved FROM inventory.balances WHERE warehouse_id=%s AND product_id=%s FOR UPDATE',(p['store'],line['product'])).fetchone()[0]
            if available<line['qty']: missing.append((key,line['product'],line['qty'],available,'Insufficient available stock at order acceptance'))
        if missing:
            with conn.cursor() as cur: cur.executemany('INSERT INTO sales.lost_demand VALUES(%s,%s,%s,%s,%s)',missing)
            conn.execute("UPDATE sales.orders SET status='LOST' WHERE id=%s",(key,))
            return
        for n,line in enumerate(p['lines'],1):
            conn.execute("INSERT INTO inventory.reservations VALUES(%s,%s,%s,%s,%s,'ACTIVE')",(key,n,p['store'],line['product'],line['qty']))
            conn.execute('UPDATE inventory.balances SET reserved=reserved+%s WHERE warehouse_id=%s AND product_id=%s',(line['qty'],p['store'],line['product']))
        conn.execute("UPDATE sales.orders SET status='RESERVED' WHERE id=%s",(key,))
        if p['cancel']:
            queue(conn,f'cancel:{key}',when+timedelta(hours=1),'CANCEL',p,key)
        else:
            queue(conn,f'delivery:{key}',when+timedelta(hours=p['delivery_hours']),'DELIVERY',p,key)
    elif kind in ('DELIVERY','CANCEL'):
        order,store=p['id'],p['store']
        rows=conn.execute("SELECT line_no,product_id,quantity FROM inventory.reservations WHERE order_id=%s AND status='ACTIVE' ORDER BY line_no",(order,)).fetchall()
        if not rows: raise ValueError('Delivery/cancellation requires active reservations')
        for n,product,qty in rows:
            conn.execute('UPDATE inventory.balances SET reserved=reserved-%s WHERE warehouse_id=%s AND product_id=%s',(qty,store,product))
        conn.execute('UPDATE inventory.reservations SET status=%s WHERE order_id=%s',('RELEASED' if kind=='CANCEL' else 'FULFILLED',order))
        if kind=='CANCEL':
            conn.execute("UPDATE sales.orders SET status='CANCELLED' WHERE id=%s",(order,))
            return
        net=total_cost=0
        items=[]
        for n,line in enumerate(p['lines'],1):
            qty,value=conn.execute('SELECT quantity,value FROM inventory.balances WHERE warehouse_id=%s AND product_id=%s',(store,line['product'])).fetchone()
            cost=value if qty==line['qty'] else money(Decimal(value)*line['qty']/qty)
            move(conn,key,n,store,line['product'],-line['qty'],-cost)
            line_net=line['qty']*line['unit_price']-line['discount']
            items.append((n,line['product'],line['qty'],line_net,cost))
            net+=line_net
            total_cost+=cost
        tax=money(Decimal(net)*Decimal('.10'))
        conn.execute('INSERT INTO sales.deliveries VALUES(%s,%s)',(key,order))
        conn.execute('INSERT INTO sales.invoices VALUES(%s,%s,%s,%s,%s,%s,%s)',(key,order,'illustrative-10',net,tax,total_cost,when+timedelta(days=p['delay'])))
        allocated=0
        for index,(n,product,qty,line_net,cost) in enumerate(items):
            line_tax=tax-allocated if index==len(items)-1 else money(Decimal(line_net)*Decimal('.10'))
            allocated+=line_tax
            conn.execute('INSERT INTO sales.invoice_items VALUES(%s,%s,%s,%s,%s,%s,%s)',(key,n,product,qty,line_net,line_tax,cost))
        conn.execute("UPDATE sales.orders SET status='DELIVERED' WHERE id=%s",(order,))
        journal(conn,key,[('AR',net+tax,0),('SALES',0,net),('TAX',0,tax),('COGS',total_cost,0),('STOCK',0,total_cost)])
        total=net+tax
        if p['partial'] and not p.get('default',False):
            queue(conn,f'collect1:{key}',when,'CUSTOMER_PAYMENT',{'invoice':key,'amount':total//2,'method':p['payment_method']},key)
            total-=total//2
        if p.get('default',False):
            queue(conn,f'writeoff:{key}',when+timedelta(days=p['delay']+90),'WRITE_OFF',{'invoice':key},key)
        else:
            queue(conn,f'collect2:{key}',when+timedelta(days=p['delay']+p['late_days']),'CUSTOMER_PAYMENT',{'invoice':key,'amount':total,'method':p['payment_method']},key)
        if p['return_days']:
            queue(conn,f'return:{key}',when+timedelta(days=p['return_days']),'RETURN',{'invoice':key,'restock':not p['return_damaged'],'line':p.get('return_line',1),'qty':p.get('return_qty',1)},key)
        conn.execute('UPDATE master.customer_profiles SET visits=visits+1,last_purchase=%s WHERE customer_id=%s',(when,p['customer']))
        if p['channel']=='ONLINE':
            queue(conn,f'channel-cost:{key}',when,'EXPENSE',{'store':store,'category':'FULFILLMENT','amount':12000+money(net*.015)},key)
    elif kind=='CUSTOMER_PAYMENT':
        outstanding=conn.execute('SELECT outstanding FROM finance.receivables WHERE id=%s',(p['invoice'],)).fetchone()[0]
        amount=min(p['amount'],outstanding)
        if amount:
            conn.execute('INSERT INTO finance.receipts VALUES(%s,%s,%s,%s)',(key,p['invoice'],amount,p['method']))
            journal(conn,key,[('CASH',amount,0),('AR',0,amount)])
    elif kind=='RETURN':
        invoice=p['invoice']
        n,product,qty,net,tax,cost=conn.execute('SELECT line_no,product_id,quantity,net,tax,cost FROM sales.invoice_items WHERE invoice_id=%s AND line_no=%s',(invoice,p.get('line',1))).fetchone()
        returned=p.get('qty',1)
        if not 1<=returned<=qty: raise ValueError('Invalid return quantity')
        net,tax,cost=money(Decimal(net)*returned/qty),money(Decimal(tax)*returned/qty),money(Decimal(cost)*returned/qty)
        expiry=conn.execute('SELECT min(l.expires_on) FROM inventory.lot_movements m JOIN inventory.lots l ON l.id=m.lot_id WHERE m.event_id=%s AND m.line_no=%s',(invoice,n)).fetchone()[0]
        p['restock']=p['restock'] and (expiry is None or expiry>day)
        outstanding=conn.execute('SELECT outstanding FROM finance.receivables WHERE id=%s',(invoice,)).fetchone()[0]
        ar_credit=min(net+tax,int(outstanding))
        refund=net+tax-ar_credit
        conn.execute('INSERT INTO sales.returns VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)',(key,invoice,n,returned,net,tax,cost,p['restock'],ar_credit,refund))
        lines=[('RETURNS',net,0),('TAX',tax,0),('AR',0,ar_credit),('REFUNDS',0,refund),('COGS',0,cost)]
        if p['restock']:
            store=conn.execute('SELECT o.store_id FROM sales.invoices i JOIN sales.orders o ON o.id=i.order_id WHERE i.id=%s',(invoice,)).fetchone()[0]
            move(conn,key,1,store,product,returned,cost)
            lines.append(('STOCK',cost,0))
        else: lines.append(('LOSS',cost,0))
        journal(conn,key,lines)
        if refund: queue(conn,f'refund:{key}',when+timedelta(days=1),'REFUND',{'return':key,'amount':refund},key)
    elif kind=='REFUND':
        conn.execute('INSERT INTO finance.refunds VALUES(%s,%s,%s)',(key,p['return'],p['amount']))
        journal(conn,key,[('REFUNDS',p['amount'],0),('CASH',0,p['amount'])])
    elif kind=='SUPPLIER_PAYMENT':
        conn.execute('INSERT INTO finance.supplier_payments VALUES(%s,%s,%s)',(key,p['invoice'],p['amount']))
        journal(conn,key,[('AP',p['amount'],0),('CASH',0,p['amount'])])
    elif kind=='EXPENSE':
        amount=p['amount']
        payroll=[]
        if p['category']=='SALARY':
            payroll=[(key,i,daily_share(money(Decimal(salary)*Decimal('1.05')**(day.year-START.year)),day)) for i,salary in conn.execute('SELECT id,monthly_salary FROM hr.employees WHERE store_id=%s ORDER BY id',(p['store'],)).fetchall()]
            amount=sum(row[2] for row in payroll)
        conn.execute('INSERT INTO finance.expenses VALUES(%s,%s,%s,%s)',(key,p['store'],p['category'],amount))
        if payroll:
            with conn.cursor() as cur: cur.executemany('INSERT INTO hr.payroll_accruals VALUES(%s,%s,%s)',payroll)
        journal(conn,key,[('OPEX',amount,0),('EXP_PAY',0,amount)])
        due=at(month_after(day)+timedelta(days=4 if p['category']=='SALARY' else 2),9)
        queue(conn,f'pay-expense:{key}',due,'EXPENSE_PAYMENT',{'expense':key,'amount':amount},key)
    elif kind=='EXPENSE_PAYMENT':
        conn.execute('INSERT INTO finance.expense_payments VALUES(%s,%s,%s)',(key,p['expense'],p['amount']))
        journal(conn,key,[('EXP_PAY',p['amount'],0),('CASH',0,p['amount'])])
    elif kind=='STOCKTAKE':
        rng=rng_for(config,key)
        product=rng.randint(1,config.products)
        qty,value,reserved=conn.execute('SELECT quantity,value,reserved FROM inventory.balances WHERE warehouse_id=%s AND product_id=%s',(p['store'],product)).fetchone()
        if qty-reserved>0:
            cost=value if qty==1 else money(Decimal(value)/qty)
            conn.execute('INSERT INTO inventory.adjustments VALUES(%s,%s,%s,1,%s,%s)',(key,p['store'],product,cost,'Simulated stock-count shortage'))
            move(conn,key,1,p['store'],product,-1,-cost)
            journal(conn,key,[('LOSS',cost,0),('STOCK',0,cost)])
    elif kind=='DEPRECIATION':
        conn.execute('INSERT INTO accounting.depreciation VALUES(%s,%s,%s,%s)',(key,p['asset'],p['period'],p['amount']))
        journal(conn,key,[('DEPR',p['amount'],0),('ACC_DEPR',0,p['amount'])])
    elif kind=='CLOSE_PERIOD':
        end=date.fromisoformat(p['end'])
        rows=conn.execute('''SELECT l.account_code,sum(l.debit),sum(l.credit) FROM accounting.journal_lines l JOIN simulation.events e ON e.id=l.event_id WHERE e.occurred_at<%s GROUP BY l.account_code ORDER BY l.account_code''',(at(end+timedelta(days=1)),)).fetchall()
        snapshot={code:{'debit':int(debit),'credit':int(credit)} for code,debit,credit in rows}
        conn.execute('INSERT INTO accounting.fiscal_periods VALUES(%s,%s,%s)',(end,key,Jsonb(snapshot)))
        output=max(0,snapshot.get('TAX',{}).get('credit',0)-snapshot.get('TAX',{}).get('debit',0))
        inputs=max(0,snapshot.get('INPUT_TAX',{}).get('debit',0)-snapshot.get('INPUT_TAX',{}).get('credit',0))
        queue(conn,f'tax:{end}',when+timedelta(days=19,hours=9),'TAX_SETTLEMENT',{'offset':min(output,inputs),'paid':max(0,output-inputs)},key)
    elif kind=='TAX_SETTLEMENT':
        offset,paid=p['offset'],p['paid']
        output=offset+paid
        if output:
            conn.execute('INSERT INTO finance.tax_settlements VALUES(%s,%s,%s)',(key,offset,paid))
            journal(conn,key,[('TAX',output,0),('INPUT_TAX',0,offset),('CASH',0,paid)])
    else:
        raise ValueError(f'Unsupported retail event {kind}')
