"""Vietnamese display labels, independent of financial simulation and RNG.

All identities and product descriptions are fictional. Prices remain the existing
experimental assumptions, not observed market prices for these descriptions.
"""
import json
import os
import psycopg

CATEGORIES = (
    'Lương thực & Ngũ cốc',
    'Thực phẩm khô & Đóng hộp',
    'Đồ uống & Trà cà phê',
    'Sữa & Sản phẩm từ sữa',
    'Gia vị & Nấu nướng',
    'Bánh kẹo & Đồ ăn vặt'
)
# Rows are interleaved to preserve the product-to-category mapping (product - 1) % 6.
PRODUCTS = (
    ('Gạo thơm ST25 túi 5 kg', 'Mì ăn liền tôm chua cay thùng 30 gói', 'Nước khoáng thiên nhiên thùng 24 chai 500 ml', 'Sữa tươi tiệt trùng thùng 12 hộp 1 lít', 'Dầu ăn thực vật chai 1 lít', 'Bánh quy bơ hộp thiếc 400 g'),
    ('Gạo lứt huyết rồng túi 2 kg', 'Phở bò ăn liền thùng 30 gói', 'Trà xanh túi lọc hộp 25 túi', 'Sữa chua uống lốc 4 hộp 180 ml', 'Nước mắm cá cơm chai 500 ml', 'Kẹo mềm trái cây gói 300 g'),
    ('Nếp cái hoa vàng túi 2 kg', 'Bún gạo khô gói 500 g', 'Cà phê rang xay nguyên chất gói 500 g', 'Sữa đậu nành nguyên chất thùng 24 hộp 200 ml', 'Nước tương đậu nành chai 500 ml', 'Bánh xốp socola gói 200 g'),
    ('Yến mạch nguyên chất túi 1 kg', 'Hủ tiếu Nam Vang khô gói 500 g', 'Trà ô long thượng hạng hộp 200 g', 'Sữa chua lên men tự nhiên lốc 4 hộp 100 g', 'Đường tinh luyện túi 1 kg', 'Hạt điều rang muối hộp 250 g'),
    ('Đậu xanh bóc vỏ túi 500 g', 'Miến dong sợi dai gói 500 g', 'Nước cam ép nguyên chất hộp 1 lít', 'Sữa hạt óc chó lốc 4 hộp 180 ml', 'Hạt nêm thịt thăn gói 400 g', 'Rong biển sấy giòn gói 40 g'),
    ('Đậu đỏ hạt nhỏ túi 500 g', 'Nấm hương khô chọn lọc gói 100 g', 'Nước dừa xiêm đóng hộp 1 lít', 'Sữa đặc có đường hộp 380 g', 'Muối biển tinh khiết i-ốt gói 500 g', 'Snack khoai tây chiên lon 110 g'),
    ('Đậu đen xanh lòng túi 500 g', 'Bánh tráng cuốn chả giò gói 300 g', 'Trà đào hòa tan hộp 16 gói', 'Bột sữa lúa mạch hộp 400 g', 'Tương ớt chua cay chai 500 g', 'Bánh bông lan kem bơ gói 12 cái'),
    ('Đậu phộng hạt túi 500 g', 'Nui xoắn dinh dưỡng gói 400 g', 'Cà phê hòa tan 3in1 hộp 20 gói', 'Phô mai lát béo ngậy gói 8 lát', 'Giấm gạo lên men chai 500 ml', 'Kẹo dẻo hương nho gói 150 g'),
    ('Hạt chia hữu cơ túi 250 g', 'Cá nục sốt cà đóng hộp 155 g', 'Nước tăng lực thùng 24 lon 250 ml', 'Bột ca cao dinh dưỡng hộp 250 g', 'Tiêu đen xay Phú Quốc hũ 100 g', 'Bánh quy kem vani gói 137 g'),
    ('Ngũ cốc dinh dưỡng túi 500 g', 'Thịt heo hầm đóng hộp 175 g', 'Nước sâm thảo mộc lốc 6 lon 330 ml', 'Váng sữa vani lốc 4 hộp 55 g', 'Tương đen ăn phở chai 500 ml', 'Hạnh nhân rang bơ hộp 200 g'),
)
SURNAMES = ('Nguyễn','Trần','Lê','Phạm','Hoàng','Huỳnh','Phan','Vũ','Võ','Đặng',
            'Bùi','Đỗ','Hồ','Ngô','Dương','Lý','Đinh','Trịnh','Đoàn','Mai')
MIDDLES = ('Minh','Thanh','Ngọc','Quỳnh','Gia','Hoài','Khánh','Bảo','Anh','Hải')
GIVEN = ('An','Bình','Châu','Dương','Giang','Hà','Hân','Huy','Khôi','Lan',
         'Linh','Long','Mai','Nam','Ngân','Phúc','Quân','Thảo','Trang','Vy')


STORES = (
    'Cửa hàng Q.1 — Bến Nghé',
    'Cửa hàng Q.3 — Võ Thị Sáu',
    'Cửa hàng Q.5 — Chợ Lớn',
    'Cửa hàng Q.7 — Phú Mỹ Hưng',
    'Cửa hàng Bình Thạnh — Hàng Xanh',
    'Cửa hàng Phú Nhuận — Phan Xích Long',
    'Cửa hàng Tân Bình — Cộng Hòa',
    'Cửa hàng Gò Vấp — Quang Trung',
    'Cửa hàng TP. Thủ Đức — Thảo Điền',
    'Cửa hàng Q.10 — Ba Tháng Hai'
)


def customer_name(identifier):
    if identifier == 0:
        return 'Khách vãng lai không định danh'
    n = identifier - 1
    # A fixed permutation spreads names across family names and given names.
    n = (n * 137 + 53) % (len(SURNAMES)*len(MIDDLES)*len(GIVEN))
    return f'{SURNAMES[n % 20]} {MIDDLES[(n // 20) % 10]} {GIVEN[n // 200]}'


def customer_phone(identifier):
    if identifier == 0:
        return None
    prefixes = ('090', '091', '098', '097', '093', '086', '077', '038', '039', '083')
    prefix = prefixes[identifier % len(prefixes)]
    suffix = f"{(identifier * 739 + 12345) % 10000000:07d}"
    return f"{prefix}{suffix}"


def product_name(identifier):
    n = identifier - 1
    label = PRODUCTS[(n // 6) % len(PRODUCTS)][n % 6]
    return label if n < 60 else f'{label} — mẫu {1+n//60:03}'


def store_name(identifier):
    if 1 <= identifier <= len(STORES):
        return STORES[identifier - 1]
    return f'Cửa hàng Chi nhánh {identifier:02}'


def warehouse_name(identifier):
    return f'Kho {store_name(identifier)}'


def apply_catalog(conn, force=True):
    """Rename labels, updating to specialized Food & Beverage industry."""
    from .engine import LOCK
    with conn.transaction():
        conn.execute('SELECT pg_advisory_xact_lock(%s)',(LOCK,))
        result = {}
        for schema, table, naming, default in (
            ('master', 'customers', customer_name, lambda i: f'Simulated customer {i:06}'),
            ('master', 'products', product_name, lambda i: f'Simulated product {i:04}'),
            ('master', 'categories', lambda i: CATEGORIES[i-1], lambda i: f'Category {i}'),
            ('master', 'stores', store_name, lambda i: f'Store {i}'),
            ('inventory', 'warehouses', warehouse_name, lambda i: f'Warehouse {i}'),
        ):
            rows = conn.execute(f'SELECT id,name FROM {schema}.{table} ORDER BY id').fetchall()
            changed = 0
            for identifier, previous in rows:
                label = naming(identifier)
                if force or previous == default(identifier) or previous != label:
                    conn.execute(f'UPDATE {schema}.{table} SET name=%s WHERE id=%s', (label, identifier))
                    changed += 1
            result[f'{schema}.{table}'] = changed
        conn.execute("ALTER TABLE master.customers ADD COLUMN IF NOT EXISTS phone text")
        p_rows = conn.execute("SELECT id FROM master.customers WHERE id > 0 AND (phone IS NULL OR phone = '')").fetchall()
        if p_rows:
            with conn.cursor() as cur:
                cur.executemany("UPDATE master.customers SET phone = %s WHERE id = %s",
                    [(customer_phone(r[0]), r[0]) for r in p_rows])
            result['customers_phone'] = len(p_rows)
        conn.execute("""
            CREATE OR REPLACE VIEW sales.customer_loyalty AS
            SELECT 
                c.id AS customer_id,
                c.phone,
                c.name,
                c.segment,
                coalesce(sum(i.net), 0) AS total_spending,
                count(i.id) AS total_visits,
                floor(coalesce(sum(i.net), 0) * 0.01)::bigint AS points_earned,
                CASE 
                    WHEN coalesce(sum(i.net), 0) >= 15000000 THEN 'KIM CƯƠNG (VIP)'
                    WHEN coalesce(sum(i.net), 0) >= 8000000 THEN 'VÀNG (GOLD)'
                    WHEN coalesce(sum(i.net), 0) >= 3000000 THEN 'BẠC (SILVER)'
                    ELSE 'THÀNH VIÊN (MEMBER)'
                END AS member_tier,
                max(e.occurred_at) AS last_purchase_at
            FROM master.customers c
            LEFT JOIN sales.orders o ON o.customer_id = c.id
            LEFT JOIN sales.invoices i ON i.order_id = o.id
            LEFT JOIN simulation.events e ON e.id = i.id
            WHERE c.id > 0
            GROUP BY c.id, c.phone, c.name, c.segment
        """)
        conn.execute('''INSERT INTO reference.sources(id,title,classification,url)
          VALUES('CATALOG_FNB_V1','Fictional Vietnamese packaged food and beverage product labels; prices remain uncalibrated simulation assumptions','ASSUMPTION',NULL)
          ON CONFLICT(id) DO NOTHING''')
        return result


if __name__ == '__main__':
    with psycopg.connect(os.getenv('DATABASE_URL',''),autocommit=True) as connection:
        print(json.dumps(apply_catalog(connection)))
