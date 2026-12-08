"""Fictional descriptive metadata; never rewrites posted accounting records."""
SUPPLIERS = (
    'Công ty Phân phối An Hòa', 'Công ty Thực phẩm Minh Phúc',
    'Công ty Thương mại Nam Khánh', 'Công ty Phân phối Bình An',
    'Công ty Thực phẩm Gia Hưng', 'Công ty Thương mại Phú Lâm',
    'Công ty Phân phối Đông Hà', 'Công ty Thực phẩm Hòa Phát',
    'Công ty Thương mại Tân Lộc', 'Công ty Phân phối Việt Khang',
)
# Assumed allocation of the existing 120M store equipment bundle, not invoices.
COMPONENTS = (
    ('Tủ mát trưng bày', 2, 18000000),
    ('Tủ đông bảo quản', 1, 12000000),
    ('Kệ trưng bày hàng hóa', 10, 3000000),
    ('Bộ máy bán hàng POS', 2, 8000000),
    ('Hệ thống camera', 1, 8000000),
    ('Máy điều hòa', 2, 7000000),
    ('Bàn quầy thu ngân', 2, 2000000),
)

def apply(conn):
    from .engine import LOCK
    with conn.transaction():
        conn.execute('SELECT pg_advisory_xact_lock(%s)', (LOCK,))
        conn.execute('''CREATE TABLE IF NOT EXISTS master.supplier_profiles (
            supplier_id int PRIMARY KEY REFERENCES master.suppliers,
            origin text NOT NULL CHECK(origin='SIMULATED'),
            description text NOT NULL)''')
        conn.execute('''CREATE TABLE IF NOT EXISTS accounting.asset_components (
            asset_id text REFERENCES accounting.assets, line_no int,
            name text NOT NULL, quantity int NOT NULL CHECK(quantity>0),
            assumed_unit_cost bigint NOT NULL CHECK(assumed_unit_cost>0),
            allocation_basis text NOT NULL,
            PRIMARY KEY(asset_id,line_no))''')
        for (identifier,) in conn.execute('SELECT id FROM master.suppliers').fetchall():
            name = SUPPLIERS[(identifier-1) % len(SUPPLIERS)]
            if identifier > len(SUPPLIERS):
                name += f' — chi nhánh {identifier}'
            conn.execute('UPDATE master.suppliers SET name=%s WHERE id=%s', (name, identifier))
            conn.execute('''INSERT INTO master.supplier_profiles VALUES(%s,'SIMULATED',%s)
                ON CONFLICT DO NOTHING''', (identifier,
                'Tên hư cấu cho đồ án; không xác nhận doanh nghiệp thật. Nhóm hàng lấy từ giao dịch mua; điều khoản thanh toán giữ nguyên.'))
        for asset, cost in conn.execute('SELECT id,cost FROM accounting.assets').fetchall():
            if cost == sum(q*p for _,q,p in COMPONENTS):
                for n,(name,qty,price) in enumerate(COMPONENTS,1):
                    conn.execute('''INSERT INTO accounting.asset_components VALUES(%s,%s,%s,%s,%s,%s)
                        ON CONFLICT DO NOTHING''', (asset,n,name,qty,price,
                        'MODEL_ALLOCATION_V1: phân bổ giả định từ gói 120 triệu; không phải chứng từ mua riêng'))
        conn.execute('''CREATE OR REPLACE VIEW accounting.asset_details AS
            SELECT a.id,a.store_id,'Gói thiết bị — '||s.name AS display_name,
              a.cost,a.useful_months,e.occurred_at AS acquired_at,
              c.line_no,c.name AS component,c.quantity,c.assumed_unit_cost,
              c.quantity*c.assumed_unit_cost AS allocated_cost,c.allocation_basis
            FROM accounting.assets a JOIN master.stores s ON s.id=a.store_id
            JOIN simulation.events e ON e.id=a.id
            LEFT JOIN accounting.asset_components c ON c.asset_id=a.id''')
        conn.execute('''CREATE OR REPLACE VIEW procurement.supplier_directory AS
            SELECT s.id,s.name,s.terms_days,p.origin,p.description,
              string_agg(DISTINCT c.name,', ' ORDER BY c.name) AS supplied_categories
            FROM master.suppliers s JOIN master.supplier_profiles p ON p.supplier_id=s.id
            LEFT JOIN procurement.purchase_orders po ON po.supplier_id=s.id
            LEFT JOIN master.products pr ON pr.id=po.product_id
            LEFT JOIN master.categories c ON c.id=pr.category_id
            GROUP BY s.id,p.origin,p.description''')
        mismatch=conn.execute('''SELECT a.id FROM accounting.assets a
            JOIN accounting.asset_components c ON c.asset_id=a.id
            GROUP BY a.id HAVING sum(c.quantity*c.assumed_unit_cost)<>a.cost''').fetchall()
        if mismatch:
            raise ValueError('Asset allocation does not reconcile')
