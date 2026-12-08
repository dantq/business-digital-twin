"""Deterministic experimental assumptions; not calibrated real business data."""
from dataclasses import dataclass, asdict
from datetime import date, datetime, time, timedelta
from decimal import Decimal, ROUND_HALF_UP
import hashlib
import random
from zoneinfo import ZoneInfo
from . import VERSION

TZ = ZoneInfo('Asia/Ho_Chi_Minh')
START = date(2022, 1, 1)
SCENARIOS = ('baseline', 'growth', 'payment_delay', 'supply_shock', 'slow_sales', 'demand_surge', 'cost_shock')
SHELF_LIFE_DAYS = (
    (540, 730, 365, 14, 365, 180),
    (365, 730, 540, 21, 540, 270),
    (540, 365, 365, 21, 540, 180),
    (365, 365, 730, 21, 365, 270),
    (540, 365, 365, 21, 365, 90),
    (365, 730, 365, 365, 365, 90),
    (540, 365, 270, 365, 365, 120),
    (365, 365, 270, 60, 365, 180),
    (365, 730, 270, 270, 365, 180),
    (365, 730, 270, 14, 365, 180),
)


@dataclass(frozen=True)
class Config:
    seed: int = 42
    scenario: str = 'baseline'
    products: int = 60
    customers: int = 20000
    stores: int = 10
    suppliers: int = 10
    # Realistic daily order volume: ~200 orders/store × 10 stores = 2000
    orders_per_day: int = 2000
    # Capital covers equipment (120M/store) + 3 months working capital
    initial_capital: int = 5000000000
    credit_line: int = 2000000000
    liquidity_floor: int = 200000000
    customer_credit_limit: int = 5000000
    annual_interest_bps: int = 1200
    card_fee_bps: int = 150
    card_settlement_days: int = 2
    adaptive_policy: bool = True
    # Annual demand erosion from competition (fraction, e.g. 0.02 = 2%/year)
    competition_erosion: float = 0.02

    def validate(self):
        if self.scenario not in SCENARIOS:
            raise ValueError('Unknown scenario')
        for name in ('products', 'customers', 'stores', 'suppliers', 'orders_per_day'):
            if not 1 <= getattr(self, name) <= 1000000:
                raise ValueError(f'{name} must be between 1 and 1000000')
        if self.products > 60 or self.stores > 10 or self.orders_per_day > 50000:
            raise ValueError('Validated catalog supports up to 60 products, 10 stores and 50000 orders/day')
        if self.initial_capital < 120000000*self.stores or self.credit_line < 0 or self.liquidity_floor < 0:
            raise ValueError('Capital must cover equipment; credit and liquidity floor must be nonnegative')
        if not 0 <= self.card_fee_bps < 10000 or not 1 <= self.card_settlement_days <= 30:
            raise ValueError('Invalid card settlement assumptions')
        if not 0 <= self.annual_interest_bps <= 10000 or self.customer_credit_limit <= 0:
            raise ValueError('Invalid credit assumptions')
        if not isinstance(self.adaptive_policy, bool):
            raise ValueError('adaptive_policy must be boolean')
        if not 0.0 <= self.competition_erosion <= 0.5:
            raise ValueError('competition_erosion must be between 0 and 0.5')
        return self

    def dict(self):
        return asdict(self)


def money(value):
    return int(Decimal(str(value)).quantize(Decimal('1'), rounding=ROUND_HALF_UP))


def rng_for(config, key):
    digest = hashlib.sha256(f'{VERSION}|{config.seed}|{config.scenario}|{key}'.encode()).digest()
    return random.Random(int.from_bytes(digest, 'big'))


def at(day, hour=0):
    return datetime.combine(day, time(hour), TZ)


def base_cost(product):
    # Wholesale costs in 2022 VND: explicit scenario assumptions per package.
    return (
        (85000,58000,32000,55000,22000,18000),
        (46000,23000,24000,65000,105000,65000),
        (78000,75000,14000,22000,24000,145000),
        (15000,255000,4500,24000,85000,165000),
        (17000,26000,19000,42000,24000,22000),
        (55000,95000,24000,14000,17000,45000),
        (18000,27000,18000,8000,12000,65000),
        (21000,39000,12000,20000,17000,18000),
        (42000,40000,23000,19000,35000,17000),
        (22000,44000,18000,43000,16000,55000),
    )[(product-1)//6][(product-1)%6]


def retail_price(product, day):
    markup = (Decimal('1.18'),Decimal('1.22'),Decimal('1.23'),Decimal('1.35'),Decimal('1.28'),Decimal('1.40'))[(product-1)%6]
    return money(Decimal(cost_on(product,day))*markup/1000)*1000


def cost_on(product, day):
    months = (day.year - 2022) * 12 + day.month - 1
    rate = (Decimal('.0025'),Decimal('.0018'),Decimal('.0022'),Decimal('.0014'),Decimal('.0017'),Decimal('.001'))[(product-1)%6]
    cycle = Decimal(str((product*7 + months//3*11)%13-6))/1000
    return money(Decimal(base_cost(product)) * (1 + Decimal(months)*rate + cycle))


def legacy_demand(config, day):
    rng = rng_for(config, f'demand:{day}')
    years_elapsed = (day.year - 2022) + (day.month - 1) / 12
    trend = 1 + years_elapsed * (0.10 if config.scenario == 'growth' else 0.02)
    # Competition erodes demand gradually year over year (realistic market pressure).
    competition = max(0.5, 1.0 - config.competition_erosion * years_elapsed)
    # Stronger seasonality: year-end peak realistic at 1.40x, mid-year trough.
    seasonal = 1.40 if day.month in (11, 12) else (0.88 if day.month in (5, 6) else 1.0)
    weekday = 1.25 if day.weekday() >= 5 else 1.0
    promotion = day.day in (10, 20)
    mean = config.orders_per_day * trend * competition * seasonal * weekday * (1.15 if promotion else 1.0)
    # Gamma-Poisson mixture gives overdispersed Negative Binomial counts.
    rate = rng.gammavariate(12, mean / 12)
    elapsed, count = 0.0, 0
    while True:
        elapsed += rng.expovariate(rate)
        if elapsed > 1:
            break
        count += 1
    result = []
    for number in range(count):
        hour = rng.choices(list(range(8,22)),weights=[2,3,3,4,5,3,2,3,4,6,7,6,4,2])[0]
        when = at(day,hour) + timedelta(seconds=rng.randrange(3600))
        pool = list(range(1,config.products+1))
        products = []
        # Realistic basket: 2–8 distinct SKUs per visit (was 1–4)
        for _ in range(rng.randint(min(2, config.products), min(8, config.products))):
            p = rng.choices(pool,weights=[(5,4,3,2,2,1)[(p-1)%6] for p in pool])[0]
            products.append(p)
            pool.remove(p)
        promo = day.day in (10, 20)  # Explicit experimental promotion calendar.
        lines = []
        for product in products:
            unit_price = retail_price(product,day)
            # Realistic qty per item: mostly 1-2, occasional multi-pack (1–5 units)
            qty = rng.choices([1,2,3,4,5], weights=[45,30,14,7,4])[0]
            gross = unit_price * qty
            discount = money(Decimal(gross) * Decimal('0.05')) if promo else 0
            lines.append(dict(product=product, qty=qty, unit_price=unit_price, discount=discount))
        channel = rng.choices(['POS','ONLINE','B2B'],weights=[75,20,5])[0]
        delay = (rng.randint(30,60) if config.scenario=='payment_delay' else 14) if channel=='B2B' else 0
        customer = rng.randint(1,config.customers)
        # Customer credit is restricted to the business segment (id divisible by 20).
        if channel=='B2B':
            if config.customers>=20:
                customer = 20*rng.randint(1,config.customers//20)
            else:
                channel,delay = 'POS',0
        result.append(dict(id=f'order:{day}:{number:05}', when=when.isoformat(),
                           customer=customer, store=rng.randint(1, config.stores),channel=channel,
                           payment_method=rng.choice(['CASH','CARD','TRANSFER']) if channel=='POS' else 'TRANSFER',
                           lines=lines, delay=delay, partial=channel=='B2B' and rng.random()<.3,
                           late_days=rng.randint(3,20) if channel=='B2B' and rng.random()<.15 else 0,
                           delivery_hours=0 if channel=='POS' else rng.randint(12,48),
                           cancel=channel=='ONLINE' and rng.random()<.04,
                           return_days=rng.randint(1,7) if rng.random()<.03 else 0,
                           return_damaged=rng.random()<.20))
    return sorted(result, key=lambda x: (x['when'], x['id']))


def demand(config, day):
    from .behavior import make_demand
    return make_demand(config, day, legacy_demand(config, day))
