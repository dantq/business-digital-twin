"""Explicit, uncalibrated customer/price assumptions, deterministic per seed."""
from datetime import timedelta
from functools import lru_cache
from .model import START, rng_for, money, retail_price
from .calendar import TET_DATES


@lru_cache(maxsize=32)
def profiles(config):
    result = []
    for customer in range(1, config.customers+1):
        rng = rng_for(config, f'profile:{customer}')
        joined = START + timedelta(days=0 if customer <= max(1,config.customers//3) else rng.randint(1,1460))
        left = joined + timedelta(days=rng.randint(180,1500)) if rng.random()<.55 else None
        result.append(dict(id=customer,joined=joined,left=left,category=rng.randint(1,6),
                           frequency=rng.uniform(.3,2.5),sensitivity=rng.uniform(.5,2.0)))
    return tuple(result)


def make_demand(config, day, proposals):
    rng = rng_for(config, f'behavior:{day}')
    active = [p for p in profiles(config) if p['joined']<=day and (p['left'] is None or day<p['left'])]
    # Explicit calendar assumptions for the supported historical span.
    tet=TET_DATES.get(day.year)
    distance=(tet-day).days if tet else 999
    # Realistic Tet effect: strong pre-Tet buying surge, sharp post-Tet slump.
    if 1 <= distance <= 7:
        factor = 1.55   # Final week before Tet: heaviest buying
    elif 8 <= distance <= 14:
        factor = 1.35   # 2 weeks out: early stock-up
    elif -3 <= distance <= 0:
        factor = 0.50   # Tet holiday itself + day after: stores quiet
    else:
        factor = 1.0
    if config.scenario=='slow_sales': factor*=.55
    if config.scenario=='demand_surge': factor*=1.6
    pool=list(proposals)
    if factor>1:
        pool += [dict(p,id=p['id']+':extra',lines=[dict(x) for x in p['lines']]) for p in proposals if rng.random()<factor-1]
    result=[]
    for order in pool:
        if factor<1 and rng.random()>factor: continue
        p=dict(order)
        candidates=[x for x in active if x['id']%20==0] if p['channel']=='B2B' else active
        if p['channel']=='B2B' and not candidates: p['channel']='POS'; p['delay']=0
        candidates=candidates or active
        customer=rng.choices(candidates,weights=[x['frequency'] for x in candidates])[0] if candidates else None
        anonymous=p['channel']=='POS' and (customer is None or rng.random()<.45)
        p['customer']=0 if anonymous or customer is None else customer['id']
        p['price_sensitivity']=customer['sensitivity'] if customer else 1.2
        preferred=customer['category'] if customer else rng.randint(1,6)
        pool_products=list(range(1,config.products+1)); lines=[]
        # Basket complements for Food & Beverage categories:
        complements={1:(2,5),2:(1,5),3:(4,6),4:(1,6),5:(1,2),6:(3,4)}
        for index in range(len(order['lines'])):
            weights=[(4 if (x-1)%6+1==preferred else 1)*(2 if index and (x-1)%6+1 in complements[preferred] else 1) for x in pool_products]
            product=rng.choices(pool_products,weights=weights)[0]; pool_products.remove(product)
            qty=rng.randint(4,15) if p['channel']=='B2B' else rng.choices([1,2,3,4],weights=[50,28,14,8])[0]
            price=retail_price(product,day)
            discount=money(price*qty*.05) if day.day in (10,20) else 0
            if p['customer']>0 and p['customer']%5==0 and p['customer']%20!=0:
                discount+=money(price*qty*.03)
            lines.append(dict(product=product,qty=qty,unit_price=price,discount=discount))
        p['lines']=lines
        p['return_days']=rng.randint(1,10) if rng.random()<({'POS':.015,'ONLINE':.065,'B2B':.02}[p['channel']]) else 0
        p['return_line']=rng.randint(1,len(lines)); p['return_qty']=rng.randint(1,lines[p['return_line']-1]['qty'])
        # Default is an explicit latent outcome, never exposed in analyst views.
        p['default']=p['channel']=='B2B' and rng.random()<(.10 if config.scenario=='payment_delay' else .02)
        p['cancel']=p['channel']=='ONLINE' and rng.random()<.04
        if p['channel']=='POS': p['delivery_hours']=0; p['partial']=False; p['late_days']=0
        else: p['delivery_hours']=rng.choice([16, 20, 24, 28])
        result.append(p)
    return sorted(result,key=lambda x:(x['when'],x['id']))
