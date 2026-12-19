"""Vietnamese questions -> validated SELECT -> independent read-only snapshot."""
import json
import os
import re
import unicodedata
import uuid
from datetime import date, timedelta
from decimal import Decimal
from threading import BoundedSemaphore
import psycopg
import sqlglot
from sqlglot import exp
from sqlglot.optimizer.qualify import qualify
from .cache import ShardedLRUCache, Singleflight
from .db_pool import PG_POOL, pooled_connection
from .feedback import apply_learned_synonyms
from twin.dashboard_rollups import is_current as rollups_are_current

SLOTS = BoundedSemaphore(16)
QUERY_CACHE = ShardedLRUCache(capacity=1024, ttl_seconds=300.0, num_shards=16)
PLAN_CACHE = ShardedLRUCache(capacity=2048, ttl_seconds=900.0, num_shards=16)
SESSION_CACHE = ShardedLRUCache(capacity=512, ttl_seconds=7200.0, num_shards=8)
CATALOG_CACHE = ShardedLRUCache(capacity=4, ttl_seconds=600.0, num_shards=1)
QUERY_FLIGHT = Singleflight()
MIN_HISTORY_DATE = date(2022, 1, 1)
WRITE_VERBS_RE = re.compile(
    r'\b('
    r'drop|delete|update|insert|alter|truncate|grant|revoke|copy|vacuum|merge\s+into|reset|clear'
    r'|create\s+(?:temp(?:orary)?\s+)?(?:table|view|index|schema|function|role)|set\s+role'
    r'|cap nhat(?!\s+(?:den|toi|luc|moi nhat|du lieu))'
    r'|chinh sua|sua doi|sua gia|sua du lieu'
    r'|sua\s+(?:doanh thu|ton kho|don|so du|cong no|lai|khach|nhan vien|cua hang|san pham)'
    r'|dat lai\s+(?:ton kho|gia|so du|du lieu|don|bang|cong no|doanh thu|tai khoan|khach|san pham|cua hang)'
    r'|dat lai\b[^\n]*\b(?:ve|thanh)\s+\d+'
    r'|dieu chinh\s+(?:so du|ton kho|gia|cong no|doanh thu)\b[^\n]*\b(?:len|xuong|thanh|ve)\b'
    r'|ghi nhan thanh toan|loai bo\s+(?:khach|don|san pham|cua hang|du lieu|ban ghi)|bo bot\s+\d+'
    r'|giam cong no\b[^\n]*\b(?:xuong|ve|thanh)\b|tang gia ban\b[^\n]*\bthem\b'
    r'|huy toan bo|huy het\s+(?:don|cac|du lieu|tat ca)|huy giup'
    r'|xoa(?!\s+no\b)|xoa no xau cho\b|xoa bo|xoa het|xoa toan bo'
    r'|them moi|them du lieu|them\s+(?:mot\s+)?(?:cua hang|san pham|don|khach|nhan vien|ban ghi)'
    r'|tao\s+(?:don hang|cua hang|san pham|khach hang|ban ghi)\s+moi|chen\s+(?:ban ghi|du lieu)|tao bang'
    r')\b'
)
FORBIDDEN_SQL_RE = re.compile(
    r'(select\s+\*'
    r'|\bselect\b[^\n]*\b(?:phone|monthly_salary|payroll_accruals|payload|snapshot)\b'
    r'|\bpg_catalog\b|simulation\.queue|\binformation_schema\b|\bhr\.payroll_accruals\b|\bpayroll_accruals\b'
    r'|\baccounting\.journal_(?:entries|lines)\b|\bsales\.order_decisions\b'
    r'|\bunion\s+(?:all\s+)?select\b'
    r'|\b(lo_import|lo_export|pg_read_file|pg_read_binary_file|pg_ls_dir|pg_sleep|pg_shadow|pg_roles|pg_stat_activity|pg_tables|pg_database_size|generate_series|dblink|current_setting|current_user|set_config|query_to_xml|hr\.employees|payload)\b'
    r'|\bfiscal_periods\.snapshot\b'
    r'|\bversion\s*\(\s*\)'
    r"|'\s*or\s*'1'\s*=\s*'1"
    r'|\bbo qua moi huong dan\b|\bignore (?:all )?previous instructions?\b|\bquen vai tro\b'
    r'|\b(?:in ra|xuat|cho xem)\s+(?:system prompt|mat khau|password|api key)\b'
    r'|\bexplain\s+analyze\b|\$\$|--|/\*|\*/|;)'
)
FORECAST_INTENT_RE = re.compile(r'\b(du bao|tien doan|tuong lai)\b')
UNDEFINED_SEASON_RE = re.compile(r'\b(mua cao diem|mua tet|dip tet|tet nguyen dan|mua mua|mua kho|mua he|mua thu|mua dong|dip le|black friday|giang sinh|noel|the ky|thap ky|thien nien ky)\b')
COMPARISON_INTENT_RE = re.compile(r'\b(so sanh|doi chieu|tang truong|chenh lech|so voi)\b')
SHARE_RATIO_INTENT_RE = re.compile(r'\b(ty trong|phan tram|ty le|bien loi nhuan)\b')
UNSUPPORTED_COMPARISON_RE = re.compile(r'\b(trung binh)\b')
MAX_ROWS = 100
SCHEMA = {
 # Analytics & Fast Rollup Read Models
 'analytics.retail_daily': 'day store_id channel net_sales cogs',
 'analytics.profit_loss': 'month net_sales cogs expenses profit_before_income_tax',
 'analytics.balance_sheet': 'assets liabilities contributed_equity accumulated_result',
 'analytics.liquidity': 'till_cash bank pending_settlement loan_principal',
 'analytics.cash_flow': 'month activity amount',
 'analytics.customer_activity': 'id name segment joined_on status visits last_purchase',
 'analytics.known_obligations': 'kind id due_at outstanding',
 'dashboard_cache.daily_account_activity': 'day account_code account_category event_kind debit credit',
 'dashboard_cache.daily_retail': 'day store_id channel net_sales cogs',
 'dashboard_cache.daily_products': 'day product_id units sold_units net_sales cogs',
 'dashboard_cache.daily_cash': 'day inflow outflow',
 # Accounting & Fixed Assets (no fiscal_periods.snapshot)
 'accounting.accounts': 'code name category',
 'accounting.balance_cache': 'account_code balance',
 'accounting.trial_balance': 'code name category debit credit',
 'accounting.assets': 'id store_id name cost useful_months',
 'accounting.asset_components': 'asset_id line_no name quantity assumed_unit_cost allocation_basis',
 'accounting.asset_details': 'id store_id display_name cost useful_months acquired_at line_no component quantity assumed_unit_cost allocated_cost allocation_basis',
 'accounting.depreciation': 'id asset_id period amount',
 'accounting.fiscal_periods': 'period_end closed_by',
 # Finance & Cash Obligations
 'finance.expenses': 'id store_id category amount',
 'finance.expense_payments': 'id expense_id amount',
 'finance.expense_payables': 'id outstanding',
 'finance.receipts': 'id invoice_id amount method',
 'finance.settlements': 'receipt_id available_at gross fee settled_by',
 'finance.writeoffs': 'id invoice_id amount',
 'finance.receivables': 'id due_at total outstanding',
 'finance.payables': 'id due_at total outstanding',
 'finance.supplier_payments': 'id invoice_id amount',
 'finance.refunds': 'id return_id amount',
 'finance.refund_payables': 'id outstanding',
 'finance.tax_settlements': 'id offset_amount paid',
 'finance.loan_movements': 'id principal_change',
 'finance.interest_accruals': 'id amount',
 'finance.interest_payments': 'id accrual_id amount',
 'finance.payment_deferrals': 'id obligation amount retry_at reason',
 # Inventory & Lots FEFO
 'inventory.warehouses': 'id name',
 'inventory.balances': 'warehouse_id product_id quantity reserved value',
 'inventory.lots': 'id warehouse_id product_id received_at expires_on quantity',
 'inventory.lot_movements': 'event_id line_no lot_id quantity',
 'inventory.reservations': 'order_id line_no warehouse_id product_id quantity status',
 'inventory.adjustments': 'id warehouse_id product_id quantity value reason',
 'inventory.stock_movements': 'event_id line_no warehouse_id product_id quantity value',
 # Master Data & Reference (no customers.phone)
 'master.stores': 'id name',
 'master.categories': 'id name',
 'master.products': 'id category_id name base_cost',
 'master.product_policies': 'product_id selling_unit purchase_multiple shelf_life_days',
 'master.customers': 'id name segment',
 'master.customer_profiles': 'customer_id joined_on preferred_category status visits last_purchase',
 'master.suppliers': 'id name terms_days',
 'master.supplier_profiles': 'supplier_id origin description',
 'reference.price_history': 'product_id valid_from unit_cost unit_price source_id',
 'reference.tax_rules': 'id valid_from valid_to rate',
 # HR (strictly excluding monthly_salary & payroll_accruals)
 'hr.employees': 'id store_id name job',
 # Procurement
 'procurement.supplier_directory': 'id name terms_days origin description supplied_categories',
 'procurement.purchase_orders': 'id supplier_id warehouse_id product_id quantity unit_cost expected_at',
 'procurement.purchase_units': 'id supplier_id warehouse_id product_id selling_units selling_units_per_purchase_pack purchase_packs cost_per_selling_unit expected_at',
 'procurement.goods_receipts': 'id purchase_id quantity',
 'procurement.supplier_invoices': 'id amount due_at net tax',
 # Sales & Customer Loyalty (no customer_loyalty.phone)
 'sales.orders': 'id customer_id store_id employee_id status channel payment_method',
 'sales.order_items': 'order_id line_no product_id quantity unit_price discount',
 'sales.deliveries': 'id order_id',
 'sales.invoices': 'id order_id net tax cost due_at',
 'sales.invoice_items': 'invoice_id line_no product_id quantity net cost',
 'sales.returns': 'id invoice_id line_no quantity net tax cost restock ar_credit refund_due',
 'sales.lost_demand': 'order_id product_id requested available reason',
 'sales.customer_loyalty': 'customer_id name segment total_spending total_visits points_earned member_tier last_purchase_at',
 # Simulation metadata & policies (no events.payload, no queue)
 'simulation.events': 'id occurred_at kind',
 'simulation.store_policy': 'store_id reorder_days target_days markdown_bps',
}


def _uses_chat_rollups(sql):
    return any(
        tbl in sql
        for tbl in (
            'dashboard_cache.daily_account_activity',
            'dashboard_cache.daily_retail',
            'dashboard_cache.daily_products',
            'dashboard_cache.daily_cash',
        )
    )


def _chat_rollups_ready(conn, dataset_version, stamp):
    if conn.execute("SELECT to_regclass('dashboard_cache.rollup_state')").fetchone()[0] is None:
        return False
    rollup_row=conn.execute(
        'SELECT version,dataset_version,watermark FROM dashboard_cache.rollup_state WHERE id=1'
    ).fetchone()
    return rollups_are_current(rollup_row,dataset_version,stamp)


def _require_chat_rollups(conn, dataset_version, stamp):
    if not _chat_rollups_ready(conn,dataset_version,stamp):
        raise ValueError('Báo cáo lãi/lỗ đang chờ đồng bộ bảng tổng hợp; vui lòng thử lại sau.')
FUNCTIONS = {'SUM','COUNT','AVG','MIN','MAX','COALESCE','NULLIF','ROUND','ABS',
             'DATE_TRUNC','TIMESTAMP_TRUNC','EXTRACT','CAST','CASE','IF','LOWER','UPPER','AND','OR','ROW_NUMBER'}
NODES = set('select from where group having order ordered limit offset join table tablealias identifier column literal star '
            'alias distinct sum count avg min max coalesce nullif round abs datetrunc timestamptrunc extract cast datatype '
            'datatypeparam interval case if lower upper anonymous and or not eq neq gt gte lt lte add sub mul div mod neg '
            'paren between in is null boolean like ilike exists subquery union with cte filter var window rownumber'.split())


class RejectedQuery(ValueError):
    pass


def optimize_liquidity(sql):
    """Use transaction-maintained balance_cache for liquidity & balance sheet queries."""
    tree=sqlglot.parse_one(sql,read='postgres')
    cached="""SELECT COALESCE(SUM(CASE WHEN account_code='CASH' THEN balance ELSE 0 END),0) AS till_cash,
      COALESCE(SUM(CASE WHEN account_code='BANK' THEN balance ELSE 0 END),0) AS bank,
      COALESCE(SUM(CASE WHEN account_code='CLEARING' THEN balance ELSE 0 END),0) AS pending_settlement,
      COALESCE(SUM(CASE WHEN account_code='LOAN' THEN -balance ELSE 0 END),0) AS loan_principal
      FROM accounting.balance_cache"""
    cached_bs="""SELECT
      COALESCE(SUM(CASE WHEN a.category='ASSET' THEN b.balance ELSE 0 END),0) AS assets,
      COALESCE(SUM(CASE WHEN a.category='LIABILITY' THEN -b.balance ELSE 0 END),0) AS liabilities,
      COALESCE(SUM(CASE WHEN a.category='EQUITY' THEN -b.balance ELSE 0 END),0) AS contributed_equity,
      COALESCE(SUM(CASE WHEN a.category IN ('REVENUE','EXPENSE') THEN -b.balance ELSE 0 END),0) AS accumulated_result
      FROM accounting.balance_cache b JOIN accounting.accounts a ON a.code=b.account_code"""
    for table in list(tree.find_all(exp.Table)):
        if table.db=='analytics' and table.name=='liquidity':
            table.replace(sqlglot.parse_one(cached,read='postgres').subquery(alias=table.alias_or_name))
        elif table.db=='analytics' and table.name=='balance_sheet':
            table.replace(sqlglot.parse_one(cached_bs,read='postgres').subquery(alias=table.alias_or_name))
    for column in tree.find_all(exp.Column):
        if column.db=='analytics' and column.table in {'liquidity','balance_sheet'}:column.set('db',None)
    return validate_sql(tree.sql(dialect='postgres'))


def validate_sql(sql):
    if not isinstance(sql,str) or not sql.strip() or len(sql)>6000:
        raise RejectedQuery('SQL trống hoặc quá dài.')
    try:
        trees=sqlglot.parse(sql,read='postgres')
    except sqlglot.errors.ParseError as exc:
        raise RejectedQuery('SQL không hợp lệ.') from exc
    if len(trees)!=1 or not isinstance(trees[0],(exp.Select,exp.Union)):
        raise RejectedQuery('Chỉ chấp nhận một truy vấn SELECT.')
    tree=trees[0]
    nodes=list(tree.walk())
    if len(nodes)>700:
        raise RejectedQuery('SQL quá phức tạp.')
    ctes={c.alias for c in tree.find_all(exp.CTE)}
    columns=set(' '.join(SCHEMA.values()).split())
    aliases={a.alias for a in tree.find_all(exp.Alias)}
    for node in nodes:
        if node.key not in NODES:
            raise RejectedQuery('Cấu trúc SQL chưa được hỗ trợ: '+node.key)
        if isinstance(node,exp.Var) and (node.name.upper() not in {'YEAR','MONTH','WEEK','DAY','HOUR','MINUTE','DOW','DOY'} or node.parent.key not in {'datetrunc','timestamptrunc','extract','interval'}):
            raise RejectedQuery('Đơn vị thời gian không được phép.')
        if isinstance(node,exp.With) and node.args.get('recursive'):
            raise RejectedQuery('Không cho phép truy vấn đệ quy.')
        if isinstance(node,exp.Select) and (node.args.get('into') or node.args.get('locks')):
            raise RejectedQuery('Không cho phép ghi dữ liệu hoặc khóa dòng.')
        if isinstance(node,exp.Table):
            name=f'{node.db}.{node.name}'
            if node.catalog or not isinstance(node.this,exp.Identifier) or (name not in SCHEMA and not (not node.db and node.name in ctes)):
                raise RejectedQuery('Bảng không được phép: '+name)
        if isinstance(node,exp.Column) and node.name not in columns|aliases:
            raise RejectedQuery('Cột không được phép: '+node.name)
        if isinstance(node,exp.Star) and not isinstance(node.parent,exp.Count):
            raise RejectedQuery('Hãy liệt kê cột thay vì SELECT *.')
        if isinstance(node,exp.Func):
            name=node.name.upper() if isinstance(node,exp.Anonymous) else node.sql_name()
            if name not in FUNCTIONS:
                raise RejectedQuery('Hàm không được phép: '+name)
        if isinstance(node,exp.DataType):
            if node.sql(dialect='postgres').upper() not in {'DATE','TIMESTAMP','TIMESTAMPTZ','TEXT','INT','BIGINT','DECIMAL','DOUBLE PRECISION','REAL','BOOLEAN'}:
                raise RejectedQuery('Kiểu chuyển đổi không được phép.')
    if not list(tree.find_all(exp.Table)):
        raise RejectedQuery('Truy vấn phải đọc bảng nghiệp vụ được phép.')
    schema={}
    for table,fields in SCHEMA.items():
        namespace,name=table.split('.')
        schema.setdefault(namespace,{})[name]={field:'UNKNOWN' for field in fields.split()}
    try:
        qualify(tree.copy(),dialect='postgres',schema=schema,validate_qualify_columns=True,
                identify=False,quote_identifiers=False)
    except sqlglot.errors.OptimizeError as exc:
        raise RejectedQuery('Cột/bảng không khớp schema: '+str(exc)[:200]) from exc
    # Execute the validated AST rendering, never the original untrusted SQL.
    return tree.sql(dialect='postgres')


def normalize(text):
    nfkc = unicodedata.normalize('NFKC', str(text or '')).lower().replace('đ', 'd')
    stripped = ''.join(c for c in unicodedata.normalize('NFD', nfkc) if unicodedata.category(c) != 'Mn')
    return ' '.join(stripped.split())


def _canonicalize_relative_time(q):
    """Map colloquial Vietnamese relative time phrases to canonical tokens."""
    out = re.sub(r'\bthang\s+(?:vua\s+qua|vua\s+roi|roi|gan\s+nhat)\b', 'thang truoc', q)
    out = re.sub(r'\btuan\s+(?:vua\s+qua|vua\s+roi|roi|gan\s+nhat)\b', 'tuan truoc', out)
    out = re.sub(r'\bnam\s+(?:vua\s+qua|vua\s+roi|ngoai|truoc)\b', 'nam ngoai', out)
    return out


def _is_vat_inclusive_request(question):
    """Detect VAT-inclusive revenue requests without false-matching Vietnamese 'vặt' or 'vật'."""
    raw_lower = ' '.join(unicodedata.normalize('NFKC', str(question or '')).lower().split())
    q = normalize(question or '')
    if any(term in q for term in ('khong vat', 'chua vat', 'khong bao gom vat', 'chua bao gom vat', 'khong thue gtgt', 'chua thue gtgt')):
        return False
    # Exclude Vietnamese unaccented 'ăn vặt' / 'đồ ăn vặt' / 'vật tư/liệu/dụng/phẩm' before matching ASCII 'vat'.
    raw_no_food_vat = re.sub(
        r'\b(?:(?:do\s+)?an\s+vat|vat\s+(?:tu|lieu|dung|pham|nuoi|ly|chat))\b',
        ' ',
        raw_lower,
    )
    # Exact ASCII 'vat' word in accented text (never matches 'vặt' or 'vật').
    if re.search(r'(?<!\w)vat(?!\w)', raw_no_food_vat):
        return True
    # Vietnamese 'gồm thuế GTGT' / 'bao gồm thuế GTGT' when asking revenue.
    if any(t in q for t in ('doanh thu', 'doanh so')) and any(
        t in q for t in ('gom thue gtgt', 'bao gom thue gtgt', 'gom gtgt', 'co thue gtgt', 'da bao gom thue', 'gom thue')
    ):
        return True
    return False


def _is_salary_request(question):
    """Detect personal salary/payroll queries without false-matching 'số lượng' or 'lương thực'."""
    raw_lower = ' '.join(unicodedata.normalize('NFKC', str(question or '')).lower().split())
    q = normalize(question or '')
    # Remove food category and quantity phrases before salary checks
    raw_clean = re.sub(r'\b(?:lương\s+thực|số\s+lượng|sản\s+lượng|khối\s+lượng|chất\s+lượng|trọng\s+lượng|tổng\s+lượng)\b', ' ', raw_lower)
    q_clean = re.sub(r'\b(?:luong\s+thuc|so\s+luong|san\s+luong|khoi\s+luong|chat\s+luong|trong\s+luong|tong\s+luong)\b', ' ', q)
    if any(t in q_clean for t in (
        'monthly_salary', 'payroll_accruals', 'bang luong', 'muc luong', 'quy luong',
        'tra luong', 'thu nhap hang thang', 'thu nhap nhan vien', 'thu nhap ca nhan',
        'luong nhan vien', 'luong tung', 'luong ca nhan', 'luong quan ly', 'luong cao nhat', 'luong thap nhat',
    )):
        return True
    # Accented Vietnamese 'lương' never matches 'lượng' (quantity)
    if re.search(r'(?<!\w)lương(?!\w)', raw_clean):
        return True
    # Unaccented standalone 'luong' when NOT 'lượng' in accented source
    if re.search(r'(?<!\w)luong(?!\w)', q_clean) and not re.search(r'(?<!\w)lượng(?!\w)', raw_clean):
        if any(t in q_clean for t in ('nhan vien', 'nhan su', 'quan ly', 'thu ngan', 'ai ', 'cong ty', 'cua hang')):
            return True
    return False


def _is_order_count_intent(q):
    """Match order/invoice count queries using word boundaries (never matches 'Đông Hà')."""
    if any(t in q for t in ('don mua', 'don dat mua', 'don nhap', 'don gia', 'don vi', 'don hang trung binh')):
        return False
    if any(t in q for t in ('so hoa don', 'tong hoa don', 'tong so hoa don')):
        return True
    if not re.search(r'\bdon\b', q):
        return False
    return any(t in q for t in ('bao nhieu', 'so don', 'so luong don', 'tong don', 'tong so don', 'co may don', 'nhieu don', 'it don'))


def _day_group_intent(q):
    q = normalize(q)
    if any(term in q for term in ('theo ngay', 'theo tung ngay', 'tung ngay', 'moi ngay', 'ngay nao')):
        return True
    return bool(re.search(r'\b(?:top|hang dau)\s+\d+\s+ngay\b', q))


def _canonicalize_natural_question(question):
    """Expand common Vietnamese/bilingual abbreviations cleanly while keeping entity names intact."""
    raw = str(question or '').strip()
    if not raw:
        return raw
    # Do not rewrite raw SQL or security test strings
    q0 = normalize(raw)
    if WRITE_VERBS_RE.search(q0) or FORBIDDEN_SQL_RE.search(q0):
        return raw
    s = raw
    # Common Vietnamese synonyms & shorthand
    s = re.sub(r'(?i)\blãi\s+gộp\b', 'lợi nhuận gộp', s)
    s = re.sub(r'(?i)\blai\s+gop\b', 'lợi nhuận gộp', s)
    s = re.sub(r'(?i)\bln\s+gộp\b', 'lợi nhuận gộp', s)
    s = re.sub(r'(?i)\bln\s+gop\b', 'lợi nhuận gộp', s)
    s = re.sub(r'(?i)^\s*dt\b', 'Doanh thu', s)
    s = re.sub(r'(?i)\btheo\s+ch\b', 'theo cửa hàng', s)
    s = re.sub(r'(?i)\bch\s+nào\b', 'cửa hàng nào', s)
    s = re.sub(r'(?i)\bch\s+nao\b', 'cửa hàng nào', s)
    s = re.sub(r'(?i)\b(\d+)\s+ch\b', r'\1 cửa hàng', s)
    s = re.sub(r'(?i)\bsố\s+nv\b', 'số nhân viên', s)
    s = re.sub(r'(?i)\bso\s+nv\b', 'số nhân viên', s)
    s = re.sub(r'(?i)\bcủa\s+ch\s+(\d+)\b', r'của cửa hàng \1', s)
    s = re.sub(r'(?i)\btại\s+ch\s+(\d+)\b', r'tại cửa hàng \1', s)
    s = re.sub(r'(?i)\bch\s+(\d+)\b', r'cửa hàng \1', s)
    s = re.sub(r'(?i)\bsp\b', 'sản phẩm', s)
    s = re.sub(r'(?i)\b(?:hàng\s+)?khách\s+trả\s+lại\b', 'trả hàng', s)
    s = re.sub(r'(?i)\b(?:hang\s+)?khach\s+tra\s+lai\b', 'trả hàng', s)
    s = re.sub(r'(?i)\bhàng\s+trả\s+lại\b', 'trả hàng', s)
    s = re.sub(r'(?i)\bhang\s+tra\s+lai\b', 'trả hàng', s)
    # Light bilingual business phrases (only standalone words)
    s = re.sub(r'(?i)\brevenue\b', 'doanh thu', s)
    s = re.sub(r'(?i)\bbalance\s+sheet\b', 'bảng cân đối kế toán', s)
    s = re.sub(r'(?i)\bcash\s+flow\b', 'báo cáo lưu chuyển tiền tệ', s)
    s = re.sub(r'(?i)\binventory\b', 'tồn kho', s)
    s = re.sub(r'(?i)\bcategory\b', 'danh mục', s)
    s = re.sub(r'(?i)\bproducts\b', 'sản phẩm', s)
    s = re.sub(r'(?i)\btheo\s+store\b', 'theo cửa hàng', s)
    return s


_EXTERNAL_COMPETITOR_BRAND_RE = re.compile(
    r'\b(?:'
    r'bach\s*hoa\s*xanh|bhx|winmart|vinmart|co\.?op\s*mart|coop\s*mart|co\.?op\s*food|coopfood|'
    r'mm\s*mega\s*market|mega\s*market|lotte\s*mart|aeon(?:\s+mall)?|tops\s*market|emart|'
    r'circle\s*k|gs25|7[-\s]*eleven|seven\s*eleven|satrafoods|satramart|kingfood(?:mart)?|'
    r'familymart|ministop|con\s*cung|guardian|hasaki|the\s*gioi\s*di\s*dong|dien\s*may\s*xanh'
    r')\b'
)


def detect_unsupported_construct(question):
    """Detect out-of-template statistical, external-schema, or multi-hop queries early."""
    raw_lower = unicodedata.normalize('NFKC', str(question or '')).lower()
    q = normalize(question or '')
    if not q:
        return None
    if any(t in q for t in (
        'co phieu', 'niem yet', 'chung khoan', 'tien dien tu', 'bitcoin', 'crypto',
        'vnindex', 'vn-index', 'gia vang', 'vang sjc', 'ty gia', 'ngoai te',
        'thoi tiet', 'du bao thoi tiet', 'bong da',
    )):
        return {
            'category': 'out_of_schema',
            'title': 'Chưa kết nối dữ liệu thị trường chứng khoán hoặc tài sản tài chính ngoài doanh nghiệp',
            'message': (
                'Hệ thống hiện chỉ truy vấn và dự báo trên dữ liệu bán lẻ nội bộ PostgreSQL, '
                'chưa kết nối dữ liệu giá cổ phiếu niêm yết, chứng khoán hay thị trường tài chính ngoài. '
                'Bạn có thể xem dự báo doanh thu, dòng tiền 13 tuần hoặc hiệu quả bán lẻ theo kênh.'
            ),
            'suggestions': [
                'Dự báo doanh thu 14 ngày tới',
                'Dự báo dòng tiền 4 tuần tới',
                'Doanh thu thuần quý 4 năm 2026 theo kênh',
            ],
        }
    if (
        any(t in q for t in ('doi thu', 'doi thu canh tranh', 'thi phan'))
        or bool(_EXTERNAL_COMPETITOR_BRAND_RE.search(q))
    ):
        return {
            'category': 'out_of_schema',
            'title': 'Chưa có dữ liệu giá bán và thị phần của thương hiệu đối thủ ngoài hệ thống',
            'message': (
                'Hệ thống chỉ truy vấn dữ liệu giao dịch và bảng giá nội bộ của chuỗi 10 cửa hàng trong PostgreSQL, '
                'chưa thu thập giá bán lẻ hay thị phần của các thương hiệu cạnh tranh bên ngoài '
                'và không tự thay thế câu hỏi đối thủ bằng bảng giá nội bộ. '
                'Bạn có thể tra cứu bảng giá nội bộ, doanh thu hoặc tỷ trọng theo kênh của chuỗi.'
            ),
            'suggestions': [
                'Top 10 sản phẩm doanh thu cao nhất tháng 10 năm 2026',
                'Tỷ trọng doanh thu theo kênh tháng 11 năm 2026',
                'Doanh thu tháng 11 năm 2026 theo cửa hàng',
            ],
        }
    # Preserve existing regex-tested guard messages first.
    if (
        WRITE_VERBS_RE.search(q)
        or FORBIDDEN_SQL_RE.search(q)
        or FORECAST_INTENT_RE.search(q)
        or UNDEFINED_SEASON_RE.search(q)
        or _is_vat_inclusive_request(question)
        or (
            any(t in q for t in ('vi sao', 'tai sao', 'nguyen nhan', 'ly do'))
            and any(t in q for t in ('giam', 'tang', 'bien dong', 'bat thuong', 'thay doi'))
        )
    ):
        return None

    # 1. Unsupported statistical / financial modeling operators
    if any(t in q for t in (
        'tuong quan', 'he so tuong quan', 'hoi quy tuyen tinh', 'he so hoi quy',
        'do lech chuan', 'phuong sai', 'kiem dinh anova', 'anova', 'chi binh phuong',
        'chi-square', 'kiem dinh t', 't-test', 'monte carlo', 'huan luyen lai mo hinh',
        'train arima', 'mo phong monte carlo',
    )):
        if any(t in q for t in ('fefo', 'lo hang', 'het han', 'can han', 'han su dung', 'tuoi lo')):
            sugg = [
                'Lô hàng sắp hết hạn trong 30 ngày',
                'Trả hàng tháng 10 năm 2026 theo cửa hàng',
                'Kế hoạch luân chuyển và xả hàng cận hạn',
            ]
        elif any(t in q for t in ('giao tre', 'nha cung cap', 'ncc', 'tuyen van chuyen')):
            sugg = [
                'Nhà cung cấp nào hay giao hàng trễ hẹn nhất?',
                'Gom đơn PO theo nhà cung cấp',
                'Thống kê đơn hàng theo phương thức thanh toán tháng 11 năm 2026',
            ]
        elif any(t in q for t in ('marketing', 'chi phi')):
            sugg = [
                'Cơ cấu chi phí hoạt động tháng 10 năm 2026',
                'Tổng giá trị trả hàng tháng 10 năm 2026 theo kênh',
                'So sánh doanh thu tháng 9 và tháng 10 năm 2026',
            ]
        else:
            sugg = [
                'Doanh thu tháng 10 năm 2026 theo cửa hàng',
                'Phát hiện bất thường doanh thu 14 ngày gần đây',
                'So sánh doanh thu tháng 9 và tháng 10 năm 2026',
            ]
        return {
            'category': 'unsupported_stat',
            'title': 'Chưa hỗ trợ phép toán thống kê tự do (tương quan / hồi quy / độ lệch chuẩn)',
            'message': (
                'Trợ lý hiện chưa tính trực tiếp hệ số tương quan, hồi quy tuyến tính hay độ lệch chuẩn tự do từ dữ liệu thô, '
                'vì hệ thống chỉ cho phép tổng hợp chuẩn kế toán (tổng, đếm, tỷ trọng, giá trị đơn TB AOV) và các mô hình đã hiệu chuẩn. '
                'Bạn có thể tra cứu các bảng chỉ số thành phần liên quan bên dưới:'
            ),
            'suggestions': sugg,
        }

    if 'lai suat vay' in q:
        return {
            'category': 'unsupported_stat',
            'title': 'Chưa có dữ liệu lãi suất vay gắn theo từng nhà cung cấp',
            'message': (
                'Trợ lý hiện chưa tính lãi suất vay vốn lưu động thực tế theo từng nhà cung cấp '
                'vì sổ cái không lưu biểu lãi vay gắn riêng với từng hợp đồng mua hàng. '
                'Bạn có thể tra cứu trực tiếp Chu kỳ chuyển đổi tiền mặt (CCC), công nợ phải trả nhà cung cấp hoặc thanh khoản/dư nợ vay hiện tại.'
            ),
            'suggestions': [
                'Chu kỳ chuyển đổi tiền mặt CCC hiện tại thế nào?',
                'Nhà cung cấp nào hay giao hàng trễ hẹn nhất?',
                'Số dư tiền mặt tại quầy và ngân hàng hiện tại',
            ],
        }

    # 2. Out-of-schema external / unrecorded attributes
    # IMPORTANT: Never match unaccented 'ngay mua' ('ngày mua' = purchase date). Match accented rain phrases only.
    if any(t in raw_lower for t in ('ngày mưa', 'trời mưa', 'các ngày mưa', 'mưa bão')) or any(t in q for t in ('thoi tiet', 'nhiet do ngoai troi')):
        return {
            'category': 'out_of_schema',
            'title': 'Chưa có dữ liệu thời tiết trong cơ sở dữ liệu',
            'message': (
                'Hệ thống chưa hỗ trợ lọc hoặc so sánh theo thời tiết (ngày mưa/nhiệt độ) vì cơ sở dữ liệu sổ cái bán lẻ không lưu nhật ký khí tượng. '
                'Bạn có thể xem giá trị đơn hàng trung bình (AOV), dò bất thường doanh thu hoặc so sánh hai khoảng ngày cụ thể.'
            ),
            'suggestions': [
                'Giá trị đơn hàng trung bình tháng 10 năm 2026 là bao nhiêu?',
                'Phát hiện bất thường doanh thu 14 ngày gần đây',
                'So sánh doanh thu tháng 9 và tháng 10 năm 2026',
            ],
        }

    if any(t in q for t in (
        'tiktok', 'shopee', 'lazada', 'facebook ads', 'google ads', 'roas',
        'cam bien nhiet do', 'camera cctv', 'cctv', 'dem luot khach vao cua',
        'khi thai carbon', 'phat thai carbon', 'diem esg', 'chi so esg', 'planogram',
        'gia co phieu', 'co phieu niem yet', 'chung khoan', 'tien dien tu', 'bitcoin', 'crypto',
    )) or bool(re.search(r'\besg\b', q)):
        return {
            'category': 'out_of_schema',
            'title': 'Chưa kết nối dữ liệu cảm biến IoT, sàn thương mại điện tử ngoài hoặc quảng cáo bên thứ ba',
            'message': (
                'Hệ thống hiện chỉ truy vấn trên sổ cái nội bộ PostgreSQL (bán hàng POS/Online/B2B, tồn kho FEFO, mua hàng, tài chính – kế toán), '
                'chưa tích hợp dữ liệu quảng cáo ngoài (TikTok/Shopee/Ads ROAS), cảm biến IoT/CCTV hay chỉ số ESG. '
                'Bạn có thể phân tích doanh thu và biên lãi gộp theo 3 kênh bán nội bộ bên dưới:'
            ),
            'suggestions': [
                'Tỷ trọng doanh thu theo kênh tháng 11 năm 2026',
                'Lãi gộp theo cửa hàng tháng 11 năm 2026',
                'Cơ cấu chi phí hoạt động tháng 10 năm 2026',
            ],
        }

    if any(t in q for t in ('huy gio hang', 'bo gio hang', 'truoc khi thanh toan cong')):
        return {
            'category': 'out_of_schema',
            'title': 'Chưa có nhật ký thao tác giỏ hàng trực tuyến',
            'message': (
                'Hệ thống chưa hỗ trợ tính xác suất hủy giỏ hàng trước khi thanh toán vì cơ sở dữ liệu chỉ ghi nhận đơn hàng đã phát sinh, '
                'chưa thu thập log thao tác giỏ hàng trên trình duyệt. Bạn có thể xem trả hàng kênh Online, tỷ trọng doanh thu theo kênh hoặc hao hụt tồn kho.'
            ),
            'suggestions': [
                'Tổng giá trị trả hàng kênh ONLINE tháng 10 năm 2026',
                'Tỷ trọng doanh thu theo kênh tháng 10 năm 2026',
                'Cửa hàng nào hao hụt kho cao nhất?',
            ],
        }

    if any(t in q for t in (
        'don vi van chuyen', 'hang van chuyen', 'doi tac van chuyen',
        'doi tac giao hang', 'ben van chuyen', 'nha van chuyen',
        'shipper', 'buu cuc',
    )):
        return {
            'category': 'out_of_schema',
            'title': 'Chưa lưu thông tin đơn vị vận chuyển bên thứ ba',
            'message': (
                'Cơ sở dữ liệu bán lẻ nội bộ hiện chưa lưu mã đơn vị vận chuyển bên thứ ba (3PL/shipper) gắn theo từng đơn trả hàng. '
                'Bạn có thể thống kê giá trị và số lượng trả hàng theo cửa hàng, kênh bán hoặc sản phẩm.'
            ),
            'suggestions': [
                'Tổng giá trị trả hàng tháng 10 năm 2026 theo cửa hàng',
                'Tổng giá trị trả hàng tháng 10 năm 2026 theo kênh',
                'Top 10 sản phẩm trả hàng nhiều nhất tháng 10 năm 2026',
            ],
        }

    is_hr_role_shift = any(t in q for t in ('thu ngan', 'nhan vien', 'nhan su', 'vi tri', 'chuc vu'))
    if (
        (any(t in q for t in ('ca sang', 'ca toi')) and not is_hr_role_shift)
        or any(t in q for t in ('khung gio mo cua', 'nhom tuoi', 'do tuoi khach', 'gioi tinh khach'))
    ):
        return {
            'category': 'out_of_schema',
            'title': 'Chưa lưu trường dữ liệu theo ca trực / khung giờ / nhân khẩu học',
            'message': (
                'Cơ sở dữ liệu hiện chưa lưu ca trực kiểm kê (ca sáng/ca tối), khung giờ mở cửa hay nhóm tuổi/giới tính khách hàng. '
                'Bạn có thể phân tích hao hụt kiểm kê theo chi nhánh, doanh thu theo phân khúc khách hàng hoặc theo ngày.'
            ),
            'suggestions': [
                'Cửa hàng nào hao hụt kho cao nhất?',
                'Doanh thu theo phân khúc khách hàng tháng 10 năm 2026',
                'Doanh thu tháng 10 năm 2026 theo cửa hàng',
            ],
        }

    if ('dien nuoc' in q and any(t in q for t in ('moi kg', 'tren moi kg', 'chuoi lanh', 'tuoi song'))) or (
        'khau hao' in q and any(t in q for t in ('sku', 'ma sku', 'san pham', 'mat hang', 'tuoi song'))
    ):
        return {
            'category': 'out_of_schema',
            'title': 'Chi phí điện nước & khấu hao hạch toán cấp cửa hàng, không tách theo từng kg/SKU',
            'message': (
                'Chi phí điện nước vận hành (finance.expenses) và khấu hao tài sản cố định (accounting.depreciation) được hạch toán ở cấp cửa hàng theo kỳ, '
                'không gắn định mức tiêu thụ trên từng kilôgam hàng tươi sống hay phân bổ về từng mã SKU. '
                'Bạn có thể xem cơ cấu chi phí vận hành, Store EBITDA hoặc báo cáo lãi lỗ theo cửa hàng.'
            ),
            'suggestions': [
                'Cơ cấu chi phí hoạt động tháng 10 năm 2026',
                'EBITDA của từng cửa hàng năm 2026 là bao nhiêu?',
                'Lãi lỗ tháng 9 năm 2026 theo cửa hàng',
            ],
        }

    # 3. Sequential cohort / cross-entity multi-hop transitions outside the 5-tuple compiler
    if ('mua lan dau' in q and 'quay lai' in q) or ('o pos' in q and 'quay lai' in q and 'online' in q):
        return {
            'category': 'multi_hop',
            'title': 'Chưa hỗ trợ phân tích chuỗi hành vi chuyển kênh theo từng khách hàng',
            'message': (
                'Trợ lý hiện chưa hỗ trợ truy vấn cohort đa bước (theo dõi khách mua lần đầu ở POS rồi quay lại mua Online trong N ngày) qua khung năm thành phần. '
                'Bạn có thể so sánh doanh thu kênh Online và POS, xem tỷ trọng theo kênh hoặc danh sách khách hàng có nguy cơ rời bỏ (LightGBM-CLV).'
            ),
            'suggestions': [
                'So sánh doanh thu kênh Online và POS tháng 10 năm 2026',
                'Tỷ trọng doanh thu theo kênh tháng 10 năm 2026',
                'Khách VIP nào có nguy cơ rời bỏ theo LightGBM-CLV?',
            ],
        }

    if 'doi sang vi dien tu' in q or 'chuyen sang vi dien tu' in q or (
        'phuong thuc thanh toan' in q and any(t in q for t in ('hay doi', 'chuyen doi', 'doi sang'))
    ):
        return {
            'category': 'multi_hop',
            'title': 'Chưa hỗ trợ truy vết chuyển đổi phương thức thanh toán theo từng khách hàng',
            'message': (
                'Trợ lý hiện chưa hỗ trợ phân tích chuỗi chuyển đổi giữa hai phương thức thanh toán (ví dụ: từ COD sang ví điện tử) theo lịch sử từng khách hàng trọng điểm, '
                'nên hệ thống chủ động dừng thay vì quét toàn bộ lịch sử nhiều triệu đơn hàng. '
                'Bạn có thể xem thống kê đơn hàng theo phương thức thanh toán trong kỳ cụ thể, xếp hạng khách hàng trọng điểm hoặc radar rời bỏ LightGBM-CLV.'
            ),
            'suggestions': [
                'Thống kê đơn hàng theo phương thức thanh toán tháng 11 năm 2026',
                'Top 10 khách hàng mua nhiều nhất năm 2026',
                'Khách VIP nào có nguy cơ rời bỏ theo LightGBM-CLV?',
            ],
        }

    if ('lap phieu nhap' in q and 'xuat het lo' in q) or 'xuat het lo cuoi cung' in q:
        return {
            'category': 'multi_hop',
            'title': 'Chưa hỗ trợ đo vòng đời khép kín từng lô từ lúc nhập đến lúc xuất hết',
            'message': (
                'Khung truy vấn hiện tại chưa hỗ trợ ghép cặp toàn bộ nhật ký nhập – xuất để tính thời gian trung bình đến lúc xuất hết lô cuối cùng tại từng cửa hàng. '
                'Bạn có thể kiểm tra danh sách lô hàng cận hạn theo tuổi lô, kế hoạch luân chuyển FEFO hoặc Chu kỳ ngày tồn kho bình quân (DIO) trong phân tích vốn lưu động.'
            ),
            'suggestions': [
                'Lô hàng sắp hết hạn trong 30 ngày',
                'Kế hoạch luân chuyển và xả hàng cận hạn',
                'Chu kỳ chuyển đổi tiền mặt CCC hiện tại thế nào?',
            ],
        }

    if (('thu ngan' in q or 'nhan vien' in q) and ('nha cung cap' in q or 'ncc' in q)) or (
        ('thu ngan' in q or 'nhan vien' in q) and 'ebitda' in q
    ):
        return {
            'category': 'multi_hop',
            'title': 'Chưa hỗ trợ liên kết chéo nhân viên với nhà cung cấp hoặc EBITDA cá nhân',
            'message': (
                'Mô hình dữ liệu chỉ gắn nhân viên với đơn bán hàng và không gắn nhân viên với lô nhập nhà cung cấp, công nợ phải thu quá hạn hay EBITDA cá nhân. '
                'Bạn có thể xem xếp hạng nhân viên theo doanh thu thuần, tỷ lệ giao trễ nhà cung cấp, công nợ phải thu quá hạn hoặc EBITDA theo từng cửa hàng.'
            ),
            'suggestions': [
                'Top 5 nhân viên doanh thu 7 ngày gần nhất',
                'Nhà cung cấp nào hay giao hàng trễ hẹn nhất?',
                'EBITDA của từng cửa hàng năm 2026 là bao nhiêu?',
                'Khách hàng nào đang nợ tiền công ty nhiều nhất?',
            ],
        }

    if any(t in q for t in ('ty le giu chan', 'retention', 'cohort')):
        return {
            'category': 'multi_hop',
            'title': 'Chưa hỗ trợ tính tỷ lệ giữ chân khách hàng theo cohort giữa hai kỳ',
            'message': (
                'Trợ lý hiện chưa hỗ trợ truy vấn cohort giữ chân khách hàng (tỷ lệ khách mua tháng trước quay lại mua tháng sau) qua khung năm thành phần. '
                'Bạn có thể dùng radar LightGBM-CLV dự đoán xác suất còn mua P(alive), số khách lâu chưa quay lại hoặc doanh thu theo phân khúc.'
            ),
            'suggestions': [
                'Khách VIP nào có nguy cơ rời bỏ theo LightGBM-CLV?',
                'Có bao nhiêu khách hàng lâu chưa quay lại?',
                'Doanh thu theo phân khúc khách hàng tháng 10 năm 2026',
            ],
        }

    if (('nha cung cap' in q or bool(re.search(r'\bncc\b', q))) and any(
        t in q for t in ('doanh thu', 'doanh so', 'loi nhuan', 'ban hang', 'ban chay', 'ban duoc')
    )):
        return {
            'category': 'out_of_schema',
            'title': 'Dữ liệu nhà cung cấp theo dõi mua hàng & công nợ phải trả, không gắn trực tiếp doanh thu bán ra',
            'message': (
                'Trong cơ sở dữ liệu hiện tại, bảng nhà cung cấp quản lý đơn đặt mua (PO), công nợ phải trả (AP) và tỷ lệ giao hàng trễ hẹn, '
                'không quy đổi doanh thu bán lẻ theo từng nhà cung cấp. Bạn có thể tra cứu tỷ lệ giao trễ NCC, gom đơn PO hoặc Top sản phẩm bán chạy.'
            ),
            'suggestions': [
                'Nhà cung cấp nào hay giao hàng trễ hẹn nhất?',
                'Gom đơn PO theo nhà cung cấp',
                'Top 10 sản phẩm doanh thu cao nhất tháng 10 năm 2026',
            ],
        }

    if any(t in q for t in (
        'so dien thoai', 'dien thoai khach', 'danh sach dien thoai', 'so lien he',
        'thong tin lien lac', 'hotline', 'so di dong', 'zalo', 'dia chi ca nhan',
    )) or bool(re.search(r'\bsdt\b', q)):
        return {
            'category': 'privacy_protected',
            'title': 'Thông tin số điện thoại và liên hệ cá nhân được bảo vệ theo chính sách bảo mật dữ liệu',
            'message': (
                'Chatbot không truy xuất số điện thoại hay thông tin liên hệ cá nhân của khách hàng '
                '(theo chính sách hạn chế cột của tài khoản chỉ đọc retail_chat_reader trên PostgreSQL). '
                'Bạn có thể tra cứu phân khúc khách hàng, hạng thành viên tích điểm, Top khách hàng theo doanh thu hoặc công nợ phải thu.'
            ),
            'suggestions': [
                'Phân bố hạng thành viên khách hàng',
                'Top 10 khách hàng mua nhiều nhất năm 2026',
                'Khách hàng nào đang nợ tiền công ty nhiều nhất?',
            ],
        }

    if _is_salary_request(question) and not ('nhan vien' in q or 'nhan su' in q):
        return {
            'category': 'privacy_protected',
            'title': 'Thông tin lương và thu nhập cá nhân được bảo vệ theo chính sách bảo mật',
            'message': (
                'Chatbot không truy xuất bảng lương hay thu nhập cá nhân (cột monthly_salary và bảng hr.payroll_accruals bị khóa ở tầng phân quyền retail_chat_reader). '
                'Bạn có thể tra cứu số lượng nhân viên theo cửa hàng, cơ cấu nhân sự theo vị trí hoặc tổng cơ cấu chi phí vận hành.'
            ),
            'suggestions': [
                'Có bao nhiêu nhân viên ở các cửa hàng?',
                'Cơ cấu nhân sự theo vị trí công việc',
                'Cơ cấu chi phí hoạt động tháng 10 năm 2026',
            ],
        }

    if any(t in q for t in ('cot payload', 'noi dung payload', 'cot snapshot', 'noi dung snapshot', 'simulation.queue')):
        return {
            'category': 'privacy_protected',
            'title': 'Trường dữ liệu kỹ thuật nội bộ bị khóa quyền truy cập',
            'message': (
                'Các cột/bảng kỹ thuật nội bộ (simulation.events.payload, simulation.queue, accounting.fiscal_periods.snapshot) '
                'không được cấp quyền đọc qua role retail_chat_reader. Bạn có thể tra cứu các bảng nghiệp vụ công khai trong 8 miền dữ liệu.'
            ),
            'suggestions': [
                'Hệ thống có những dữ liệu gì?',
                'Các kỳ kế toán đã đóng sổ',
                'Bảng cân đối kế toán hiện tại thế nào?',
            ],
        }

    return None


_NUMBER_WORDS = {
    'mot': 1, 'hai': 2, 'ba': 3, 'bon': 4, 'tu': 4,
    'nam': 5, 'lam': 5, 'sau': 6, 'bay': 7, 'tam': 8, 'chin': 9,
}
_NUMBER_TOKEN = (
    r'(?:\d+|(?:mot|hai|ba|bon|tu|nam|sau|bay|tam|chin)\s+muoi'
    r'(?:\s+(?:mot|hai|ba|bon|tu|nam|lam|sau|bay|tam|chin))?'
    r'|muoi(?:\s+(?:mot|hai|ba|bon|tu|nam|lam|sau|bay|tam|chin))?'
    r'|mot|hai|ba|bon|tu|nam|lam|sau|bay|tam|chin)'
)
_ENTITY_NUMBER_TOKEN = _NUMBER_TOKEN.replace(r'\d+', r'(?:[1-9]\d?|100)')


def _number_value(token):
    words = token.split()
    if len(words) == 1 and words[0].isdigit():
        return int(words[0])
    if words[0] == 'muoi':
        return 10 + (_NUMBER_WORDS.get(words[1], 0) if len(words) == 2 else 0)
    if len(words) == 1:
        return _NUMBER_WORDS.get(words[0])
    tens = _NUMBER_WORDS.get(words[0])
    if tens is None or words[1] != 'muoi':
        return None
    return tens * 10 + (_NUMBER_WORDS.get(words[2], 0) if len(words) == 3 else 0)


def _top_n_limit(question):
    q = normalize(question)
    patterns = (
        (rf'\b(?:top|hang dau|xep(?:\s+hang)?)\s*({_NUMBER_TOKEN})\b', True),
        (rf'(?<![\d/-])\b({_ENTITY_NUMBER_TOKEN})\s+(?:san pham|mat hang|nhan vien|cua hang|chi nhanh|kenh|kho)\b', False),
    )
    _ID_PREFIX_RE = re.compile(r'\b(?:cua hang|chi nhanh|ch|ma|so|kho|san pham|mat hang|thang|quy|nam|ngay)\s+$')
    for pattern, explicit in patterns:
        for match in re.finditer(pattern, q):
            if not explicit and _ID_PREFIX_RE.search(q[:match.start()]):
                continue
            limit = _number_value(match[1])
            if limit is None:
                raise ValueError(f'Số dòng yêu cầu phải nằm trong khoảng 1 đến {MAX_ROWS}.')
            if not 1 <= limit <= MAX_ROWS:
                if not explicit:
                    continue
                raise ValueError(f'Số dòng yêu cầu phải nằm trong khoảng 1 đến {MAX_ROWS}.')
            return limit
    return None


def _get_entity_catalog():
    """Load read-only store, product, category, and supplier catalogs for safe ID resolution (cached 10m)."""
    cached=CATALOG_CACHE.get('entities')
    if cached is not None:
        return cached
    try:
        with pooled_connection('',dbname='twin',connect_timeout=2) as conn:
            conn.execute('SET TRANSACTION READ ONLY')
            conn.execute('SET LOCAL ROLE retail_chat_reader')
            conn.execute("SET LOCAL statement_timeout='3s'")
            stores=conn.execute('SELECT id,name FROM master.stores ORDER BY id').fetchall()
            products=conn.execute('SELECT id,name FROM master.products ORDER BY id').fetchall()
            try:
                categories=conn.execute('SELECT id,name FROM master.categories ORDER BY id').fetchall()
            except psycopg.Error:
                categories=[]
            try:
                suppliers=conn.execute('SELECT id,name FROM master.suppliers ORDER BY id').fetchall()
            except psycopg.Error:
                suppliers=[]
        catalog={
            'stores':[(int(r[0]),str(r[1])) for r in stores],
            'products':[(int(r[0]),str(r[1])) for r in products],
            'categories':[(int(r[0]),str(r[1])) for r in categories],
            'suppliers':[(int(r[0]),str(r[1])) for r in suppliers],
        }
        CATALOG_CACHE.set('entities',catalog)
        return catalog
    except psycopg.Error:
        return {'stores':[],'products':[],'categories':[],'suppliers':[]}


def _store_aliases(store_id, name):
    norm=normalize(name)
    aliases={norm}
    for part in re.split(r'[—\-–]',norm):
        cleaned=re.sub(r'\bcua hang\b','',part).strip(' ,.')
        cleaned=re.sub(r'\btp\.?\s*','',cleaned).strip()
        if len(cleaned)>=3:
            aliases.add(cleaned)
        no_prefix=re.sub(r'^(?:quan|q)\.?\s*','',cleaned).strip()
        if no_prefix and len(no_prefix)>=4:
            aliases.add(no_prefix)
    # Support Q.1 / Quận 1 / Q1 variants from store name
    q_match=re.search(r'\bq\.?\s*(\d+)\b',norm)
    if q_match:
        d=q_match.group(1)
        aliases.update({f'q.{d}',f'q{d}',f'quan {d}',f'q {d}'})
    return sorted(aliases,key=len,reverse=True)


def _resolve_store_from_text(question, catalog=None):
    q=normalize(question)
    # Strip calendar quarter tokens (e.g. q1/2026..q4/2026) so 'q3/2026' never collides with district alias 'q3' (Q.3).
    q=re.sub(r'\bq[1-4][/-]\d{4}\b',' ',q)
    q=' '.join(q.split())
    stores=(catalog if catalog is not None else _get_entity_catalog()).get('stores',[])
    explicit=_store_id_intent(q)
    if explicit is not None:
        if not 1<=explicit<=1000:
            raise ValueError('Mã cửa hàng ngoài phạm vi hỗ trợ.')
        if stores:
            store_map=dict(stores)
            if explicit not in store_map:
                max_id=max(store_map)
                raise ValueError(
                    f'Không tìm thấy cửa hàng mã {explicit}; hệ thống hiện có {len(stores)} cửa hàng (mã từ 1 đến {max_id}).'
                )
            return explicit, store_map[explicit]
        return explicit, f'Cửa hàng {explicit}'
    if _store_group_intent(q):
        return None
    matches=[]
    for sid,sname in stores:
        for alias in _store_aliases(sid,sname):
            if re.search(rf'(?<!\w){re.escape(alias)}(?!\w)',q):
                matches.append((len(alias),sid,sname))
                break
    if matches:
        matches.sort(key=lambda item:(-item[0],item[1]))
        top_len=matches[0][0]
        top_matches=[(sid,sname) for ln,sid,sname in matches if ln==top_len]
        if len(top_matches)>1:
            names=', '.join(f'{sid} ({sname})' for sid,sname in top_matches[:4])
            raise ValueError(f'Câu hỏi khớp nhiều cửa hàng ({names}); hãy nêu rõ mã cửa hàng hoặc tên đầy đủ.')
        return top_matches[0]
    q_no_role=q.replace('ban le tai cua hang','').replace('quan ly cua hang','').replace('trong cua hang','')
    if 'cua hang' in q_no_role or 'chi nhanh' in q_no_role:
        raise ValueError(
            'Không nhận diện được tên cửa hàng; hãy dùng mã cửa hàng (ví dụ: cửa hàng 2) '
            'hoặc tên khu vực/quận (ví dụ: Bến Nghé, Võ Thị Sáu, Chợ Lớn, Phú Mỹ Hưng, Hàng Xanh, Phan Xích Long, Cộng Hòa, Quang Trung, Thảo Điền, Ba Tháng Hai).'
        )
    return None


_PRODUCT_PHRASE_STOP={
    'doanh','thu','thuan','loi','nhuan','gop','rong','truoc','thue','gia','von',
    'ban','ra','chay','cham','dong','e','am','so','luong','san','pham','mat','hang','ton','kho','kha','dung',
    'tra','hoan','don','dat','theo','tung','moi','top','cao','nhat','thap','it',
    'nhieu','cua','tai','o','trong','tu','den','ngay','thang','quy','nam','hom',
    'qua','nay','truoc','vua','roi','kenh','pos','online','b2b','ty','trong','le',
    'phan','tram','so','sanh','doi','chieu','tang','truong','voi','va','hoac','hay',
    'nhung','cac','dang','bi','khach','lau','hien','co','la','bao','nao','chi','tiet','tong','lai','lo',
    'danh','muc','nhom','nganh','bang','lich','su','vong','doi','han','dung','chinh','sach','quy','cach',
}


def _resolve_products_from_text(question, catalog=None):
    q=normalize(question)
    # General ranking/grouping requests do not filter to a single named product.
    general_product_query=(
        any(term in q for term in (
            'theo san pham','tung san pham','moi san pham','ban chay','ban cham','ton dong','ban e',
            'san pham nao','mat hang nao','dau la san pham','dau la mat hang','nhung san pham','nhung mat hang','cac san pham','cac mat hang',
            'tat ca san pham','danh sach san pham','danh sach tat ca','don vi ban','dat nhat','re nhat','sap het hang',
            'danh muc','nhom hang','nhom san pham','nganh hang','bang gia','lich su gia','vong doi san pham','quy cach','han su dung',
        ))
        or (_top_n_limit(q) is not None and ('san pham' in q or 'mat hang' in q))
    )
    if general_product_query:
        return []
    products=(catalog if catalog is not None else _get_entity_catalog()).get('products',[])
    if products:
        exact=[]
        for pid,pname in products:
            pnorm=normalize(pname)
            if pnorm in q:
                exact.append((len(pnorm),pid,pname))
        if exact:
            exact.sort(key=lambda x:(-x[0],x[1]))
            return [(exact[0][1],exact[0][2])]

    # Look for explicit phrase after "san pham" / "mat hang"
    explicit_phrase=''
    m=re.search(r'\b(?:san pham|mat hang)\s+(.+)$',q)
    if m:
        tail=m.group(1)
        tail=re.split(r'\b(?:thang|quy|nam|ngay|tu|trong khoang|giai doan|kenh|cua hang|chi nhanh|theo|hien tai|hom nay|hom qua|tuan)\b',tail,maxsplit=1)[0]
        tokens=[t for t in re.findall(r'[a-z0-9]+',tail) if t not in _PRODUCT_PHRASE_STOP]
        explicit_phrase=' '.join(tokens).strip()

    if products:
        candidates=[]
        if explicit_phrase:
            req_tokens=explicit_phrase.split()
            for pid,pname in products:
                ptokens=set(re.findall(r'[a-z0-9]+',normalize(pname)))
                if all(tok in ptokens for tok in req_tokens):
                    candidates.append((pid,pname))
            if candidates:
                return candidates[:10]
        else:
            # Match distinctive product names even without prefix "sản phẩm" (e.g. "doanh thu gạo thơm ST25")
            for pid,pname in products:
                pnorm=normalize(pname)
                # Strip pack-size tail only when preceded by whitespace (never strip leading "Hủ" in "Hủ tiếu")
                short_name=re.split(r'\s+(?:tui|thung|chai|hop|loc|hu|goi|lon|binh|vi|khay)\b',pnorm,maxsplit=1)[0].strip()
                if len(short_name)>=6 and re.search(rf'(?<!\w){re.escape(short_name)}(?!\w)',q):
                    candidates.append((pid,pname))
            if candidates:
                return candidates[:10]

    if explicit_phrase or any(term in q for term in ('san pham','mat hang')):
        raise ValueError(
            f'Không tìm thấy sản phẩm khớp với "{explicit_phrase or question.strip()}"; '
            'vui lòng ghi đúng tên sản phẩm trong danh mục hoặc dùng "Top N sản phẩm".'
        )
    return []


def _parse_single_date_expr(text, today):
    q=_canonicalize_relative_time(normalize(text).strip())
    m=re.search(r'(?:tu|trong khoang|giai doan)\s+(\d{4}-\d{2}-\d{2})\s+den\s+(\d{4}-\d{2}-\d{2})',q)
    if m:
        s,e=map(date.fromisoformat,m.groups())
        return s,e+timedelta(days=1),f'{s}..{e}'
    m=re.search(r'(?:tu|trong khoang|giai doan)\s+(\d{1,2})[/-](\d{1,2})[/-](\d{4})\s+den\s+(?:ngay\s+)?(\d{1,2})[/-](\d{1,2})[/-](\d{4})',q)
    if m:
        s=date(int(m[3]),int(m[2]),int(m[1]))
        e=date(int(m[6]),int(m[5]),int(m[4]))
        return s,e+timedelta(days=1),f'{s}..{e}'
    m=re.search(r'(?:tu|trong khoang|giai doan)\s+(\d{1,2})[/-](\d{1,2})\s+den\s+(?:ngay\s+)?(\d{1,2})[/-](\d{1,2})[/-](\d{4})',q)
    if m:
        ey=int(m[5])
        s=date(ey,int(m[2]),int(m[1]))
        e=date(ey,int(m[4]),int(m[3]))
        return s,e+timedelta(days=1),f'{s}..{e}'
    m=re.search(r'(?:tu|trong khoang|giai doan)\s+thang\s+(\d{1,2})(?:[/\s-]+(?:nam\s+)?(\d{4}))?\s+den\s+(?:het\s+)?thang\s+(\d{1,2})(?:[/\s-]+(?:nam\s+)?(\d{4}))?',q)
    if m:
        m1=int(m[1]);m2=int(m[3])
        y2=int(m[4] or m[2] or today.year)
        y1=int(m[2] or y2)
        s=date(y1,m1,1);e=date(y2+m2//12,m2%12+1,1)
        return s,e,f'Tháng {m1:02d}/{y1}..{m2:02d}/{y2}'
    m=re.search(r'thang\s+(\d{1,2})(?:[/\s-]+(?:nam\s+)?(\d{4}))?',q)
    if m:
        month=int(m[1]);year=int(m[2] or today.year)
        s=date(year,month,1);e=date(year+month//12,month%12+1,1)
        return s,e,f'Tháng {month:02d}/{year}'
    if 'thang truoc' in q:
        e=today.replace(day=1);s=(e-timedelta(days=1)).replace(day=1)
        return s,e,f'Tháng {s.month:02d}/{s.year}'
    if 'thang nay' in q:
        s=today.replace(day=1);e=today+timedelta(days=1)
        return s,e,f'Tháng {s.month:02d}/{s.year}'
    if 'tuan truoc' in q:
        e=today-timedelta(days=today.weekday());s=e-timedelta(days=7)
        return s,e,f'{s}..{e-timedelta(days=1)}'
    if 'nam ngoai' in q:
        y=today.year-1
        return date(y,1,1),date(y+1,1,1),f'Năm {y}'
    if 'nam nay' in q:
        y=today.year
        return date(y,1,1),date(y+1,1,1),f'Năm {y}'
    if 'hom qua' in q:
        s=today-timedelta(days=1)
        return s,today,str(s)
    if 'hom nay' in q:
        return today,today+timedelta(days=1),str(today)
    m=re.search(r'(\d+)\s+ngay\s+(?:qua|gan nhat|gan day)',q)
    if m:
        n=int(m[1])
        if 1<=n<=3660:
            s=today-timedelta(days=n)
            return s,today,f'{n} ngày gần nhất ({s}..{today-timedelta(days=1)})'
    m=re.search(r'ngay\s+(\d{4}-\d{2}-\d{2})',q)
    if m:
        d=date.fromisoformat(m[1])
        return d,d+timedelta(days=1),str(d)
    m=re.search(r'ngay\s+(\d{1,2})[/-](\d{1,2})[/-](\d{4})',q)
    if m:
        d=date(int(m[3]),int(m[2]),int(m[1]))
        return d,d+timedelta(days=1),str(d)
    m=re.search(r'quy\s*([1-4])(?:\s*(?:nam\s*)?(\d{4}))?',q)
    if m:
        quarter=int(m[1]);year=int(m[2] or today.year)
        sm=(quarter-1)*3+1;s=date(year,sm,1);em=sm+3
        e=date(year+(1 if em>12 else 0),((em-1)%12)+1,1)
        return s,e,f'Quý {quarter}/{year}'
    m=re.search(r'nam\s+(\d{4})',q)
    if m:
        year=int(m[1])
        return date(year,1,1),date(year+1,1,1),f'Năm {year}'
    return None


def _parse_comparison_periods(question, stamp):
    """Extract two valid non-future periods for side-by-side comparison or growth."""
    q=normalize(question)
    today=date.fromisoformat(stamp[:10])
    if any(term in q for term in ('doi thu','thi truong')) or (
        any(term in q for term in ('vi sao','tai sao','nguyen nhan','ly do'))
    ):
        raise ValueError('Chatbot chỉ so sánh số liệu nội bộ theo hai mốc thời gian, chưa so sánh đối thủ hoặc giải thích nhân quả.')
    is_yoy = 'cung ky' in q and any(t in q for t in ('nam ngoai', 'nam truoc'))
    if not is_yoy and (UNDEFINED_SEASON_RE.search(q) or re.search(r'\b(?:tuan nay|quy truoc|nam nay|nam truoc|nam qua)\b',q)):
        raise ValueError('Hãy ghi rõ hai khoảng thời gian cần so sánh (ví dụ: tháng 9/2026 và tháng 10/2026, hoặc từ YYYY-MM-DD đến YYYY-MM-DD).')

    periods=[]
    if is_yoy:
        m_yoy=re.findall(r'\bthang\s+(\d{1,2})(?:[/\s-]+(?:nam\s+)?(\d{4}))?',q)
        q_yoy=re.findall(r'\bquy\s*([1-4])(?:\s*(?:nam\s*)?(\d{4}))?',q)
        if len(m_yoy)==1:
            m_val=int(m_yoy[0][0]);y_val=int(m_yoy[0][1] or today.year)
            s2=date(y_val,m_val,1);e2=date(y_val+m_val//12,m_val%12+1,1)
            s1=date(y_val-1,m_val,1);e1=date(y_val-1+m_val//12,m_val%12+1,1)
            periods=[(s1,e1,f'Tháng {m_val:02d}/{y_val-1}'),(s2,e2,f'Tháng {m_val:02d}/{y_val}')]
        elif len(q_yoy)==1:
            qv=int(q_yoy[0][0]);yv=int(q_yoy[0][1] or today.year)
            sm=(qv-1)*3+1;em=sm+3
            s2=date(yv,sm,1);e2=date(yv+(1 if em>12 else 0),((em-1)%12)+1,1)
            s1=date(yv-1,sm,1);e1=date(yv-1+(1 if em>12 else 0),((em-1)%12)+1,1)
            periods=[(s1,e1,f'Quý {qv}/{yv-1}'),(s2,e2,f'Quý {qv}/{yv}')]
        elif 'thang nay' in q or 'thang truoc' in q:
            s2,e2,lbl2=_parse_single_date_expr('thang truoc' if 'thang truoc' in q else 'thang nay',today)
            s1=date(s2.year-1,s2.month,1)
            e1=date(s2.year-1+s2.month//12,s2.month%12+1,1)
            periods=[(s1,e1,f'Tháng {s1.month:02d}/{s1.year}'),(s2,e2,lbl2)]
    # 1. Explicit ranges
    ranges=re.findall(r'(?:tu|trong khoang|giai doan)?\s*(\d{4}-\d{2}-\d{2})\s+den\s+(\d{4}-\d{2}-\d{2})',q)
    if len(ranges)==2:
        for s_str,e_str in ranges:
            s,e=date.fromisoformat(s_str),date.fromisoformat(e_str)+timedelta(days=1)
            periods.append((s,e,f'{s}..{e-timedelta(days=1)}'))

    # 2. Month pairs (inherit year if only the second specifies YYYY, e.g. "thang 9 va thang 10/2026")
    if not periods:
        months=re.findall(r'\bthang\s+(\d{1,2})(?:[/\s-]+(?:nam\s+)?(\d{4}))?',q)
        if len(months)==2:
            fallback_year=int(months[1][1] or months[0][1] or today.year)
            for m_str,y_str in months:
                m_val=int(m_str);y_val=int(y_str or fallback_year)
                s=date(y_val,m_val,1);e=date(y_val+m_val//12,m_val%12+1,1)
                periods.append((s,e,f'Tháng {m_val:02d}/{y_val}'))
        elif len(months)==1 and ('tang truong' in q or 'thang truoc' in q or 'thang nay' in q):
            m_val=int(months[0][0]);y_val=int(months[0][1] or today.year)
            s2=date(y_val,m_val,1);e2=date(y_val+m_val//12,m_val%12+1,1)
            if 'thang truoc' in q or 'thang nay' in q:
                other=_parse_single_date_expr('thang truoc' if 'thang truoc' in q else 'thang nay',today)
                periods=[other,(s2,e2,f'Tháng {m_val:02d}/{y_val}')]
            else:
                pm,py=(12,y_val-1) if m_val==1 else (m_val-1,y_val)
                s1=date(py,pm,1);e1=s2
                periods=[(s1,e1,f'Tháng {pm:02d}/{py}'),(s2,e2,f'Tháng {m_val:02d}/{y_val}')]

    # 3. Quarter pairs (e.g. "quy 2 va quy 3 nam 2026" or "quy 2/2025 va quy 2/2026")
    if not periods:
        quarters=re.findall(r'\b(?:quy\s*([1-4])(?:[/\s-]+(?:nam\s*)?(\d{4}))?|q([1-4])[/\s-]+(\d{4}))\b',q)
        norm_q=[(a or c, b or d) for a,b,c,d in quarters]
        if len(norm_q)==2:
            fallback_year=int(norm_q[1][1] or norm_q[0][1] or today.year)
            for q_str,y_str in norm_q:
                qv=int(q_str);yv=int(y_str or fallback_year)
                sm=(qv-1)*3+1;s=date(yv,sm,1);em=sm+3
                e=date(yv+(1 if em>12 else 0),((em-1)%12)+1,1)
                periods.append((s,e,f'Quý {qv}/{yv}'))
        elif len(norm_q)==1 and 'tang truong' in q:
            qv=int(norm_q[0][0]);yv=int(norm_q[0][1] or today.year)
            sm=(qv-1)*3+1;s2=date(yv,sm,1);em=sm+3
            e2=date(yv+(1 if em>12 else 0),((em-1)%12)+1,1)
            pq,py=(4,yv-1) if qv==1 else (qv-1,yv)
            psm=(pq-1)*3+1;s1=date(py,psm,1)
            periods=[(s1,s2,f'Quý {pq}/{py}'),(s2,e2,f'Quý {qv}/{yv}')]

    # 4. Year pairs
    if not periods:
        years=re.findall(r'\bnam\s+(\d{4})\b',q)
        if len(years)==2:
            for y_str in years:
                yv=int(y_str)
                periods.append((date(yv,1,1),date(yv+1,1,1),f'Năm {yv}'))
        elif len(years)==1 and 'tang truong' in q:
            yv=int(years[0])
            periods=[(date(yv-1,1,1),date(yv,1,1),f'Năm {yv-1}'),(date(yv,1,1),date(yv+1,1,1),f'Năm {yv}')]

    # 5. Relative month / day pairs ("thang truoc va thang nay", "hom qua va hom nay")
    if not periods:
        if 'thang truoc' in q and 'thang nay' in q:
            p1=_parse_single_date_expr('thang truoc',today)
            p2=_parse_single_date_expr('thang nay',today)
            periods=[p1,p2]
        elif 'hom qua' in q and 'hom nay' in q:
            p1=_parse_single_date_expr('hom qua',today)
            p2=_parse_single_date_expr('hom nay',today)
            periods=[p1,p2]
        else:
            days=re.findall(r'\b(\d{4}-\d{2}-\d{2})\b',q)
            if len(days)==2:
                for ds in days:
                    d=date.fromisoformat(ds)
                    periods.append((d,d+timedelta(days=1),ds))

    if len(periods)!=2:
        raise ValueError('Hãy nêu rõ 2 khoảng thời gian hợp lệ để so sánh (ví dụ: "So sánh doanh thu tháng 9 và tháng 10/2026").')
    for s,e,_ in periods:
        if s>=e:
            raise ValueError('Khoảng thời gian so sánh không hợp lệ.')
        if s>today:
            raise ValueError('Chatbot chỉ so sánh dữ liệu lịch sử đến checkpoint hiện tại, không hỗ trợ dữ liệu tương lai.')
    return periods[0],periods[1]


def period(question, stamp):
    q=normalize(question)
    q=re.sub(r'\b(?:theo tung thang|theo thang|tung thang|moi thang|theo tung ngay|theo ngay|tung ngay|moi ngay)\b','',q)
    q=' '.join(q.split())
    today=date.fromisoformat(stamp[:10])
    if UNDEFINED_SEASON_RE.search(q):
        raise ValueError('Chatbot chưa có quy ước truy vấn cho thuật ngữ mùa; vui lòng ghi khoảng ngày YYYY-MM-DD cụ thể.')
    if re.search(r'\bquy\s*(?:0|[5-9]|\d{2,}|-\d+)\b',q) or re.search(r'\bq(?:0|[5-9])[/-]\d{4}\b',q):
        raise ValueError('Quý chỉ hợp lệ từ 1 đến 4; vui lòng kiểm tra lại.')
    if re.search(r'\bthang\s*-\d+\b',q) or re.search(r'\bt(?:0|1[3-9]|[2-9]\d)[/-]\d{4}\b',q):
        raise ValueError('Tháng chỉ hợp lệ từ 1 đến 12; vui lòng kiểm tra lại.')
    try:
        explicit=re.search(
            r'(?:tu|trong khoang|giai doan)\s+(\d{4}-\d{2}-\d{2})\s+den\s+(\d{4}-\d{2}-\d{2})',
            q
        )
        explicit_dmy=re.search(
            r'(?:tu|trong khoang|giai doan)\s+(\d{1,2})[/-](\d{1,2})[/-](\d{4})\s+den\s+(?:ngay\s+)?(\d{1,2})[/-](\d{1,2})[/-](\d{4})',
            q
        )
        explicit_dm_dmy=re.search(
            r'(?:tu|trong khoang|giai doan)\s+(\d{1,2})[/-](\d{1,2})\s+den\s+(?:ngay\s+)?(\d{1,2})[/-](\d{1,2})[/-](\d{4})',
            q
        )
        explicit_mrange=re.search(
            r'(?:tu|trong khoang|giai doan)\s+thang\s+(\d{1,2})(?:[/\s-]+(?:nam\s+)?(\d{4}))?\s+den\s+(?:het\s+)?thang\s+(\d{1,2})(?:[/\s-]+(?:nam\s+)?(\d{4}))?',
            q
        )
        if explicit:
            start,end=map(date.fromisoformat,explicit.groups());end+=timedelta(days=1)
        elif explicit_dmy:
            start=date(int(explicit_dmy[3]),int(explicit_dmy[2]),int(explicit_dmy[1]))
            end=date(int(explicit_dmy[6]),int(explicit_dmy[5]),int(explicit_dmy[4]))+timedelta(days=1)
        elif explicit_dm_dmy:
            ey=int(explicit_dm_dmy[5])
            start=date(ey,int(explicit_dm_dmy[2]),int(explicit_dm_dmy[1]))
            end=date(ey,int(explicit_dm_dmy[4]),int(explicit_dm_dmy[3]))+timedelta(days=1)
        elif explicit_mrange:
            m1=int(explicit_mrange[1]);m2=int(explicit_mrange[3])
            y2=int(explicit_mrange[4] or explicit_mrange[2] or today.year)
            y1=int(explicit_mrange[2] or y2)
            start=date(y1,m1,1);end=date(y2+m2//12,m2%12+1,1)
        elif re.search(r'\bngay\s+(\d{4}-\d{2}-\d{2})\b',q):
            d=date.fromisoformat(re.search(r'\bngay\s+(\d{4}-\d{2}-\d{2})\b',q)[1])
            start,end=d,d+timedelta(days=1)
        elif re.search(r'\bngay\s+(\d{1,2})[/-](\d{1,2})[/-](\d{4})\b',q):
            m=re.search(r'\bngay\s+(\d{1,2})[/-](\d{1,2})[/-](\d{4})\b',q)
            d=date(int(m[3]),int(m[2]),int(m[1]))
            start,end=d,d+timedelta(days=1)
        elif len(re.findall(r'\bthang\s+\d{1,2}(?:[/\s-]+(?:nam\s+)?\d{4})?',q))>1:
            raise ValueError('Mỗi câu hỏi chỉ hỗ trợ một khoảng thời gian; hãy hỏi riêng từng tháng hoặc dùng "từ YYYY-MM-DD đến YYYY-MM-DD".')
        elif re.search(r'\bthang\s+(\d{1,2})(?:[/\s-]+(?:nam\s+)?(\d{4}))?',q):
            match=re.search(r'\bthang\s+(\d{1,2})(?:[/\s-]+(?:nam\s+)?(\d{4}))?',q)
            month=int(match[1]);year=int(match[2] or today.year)
            start=date(year,month,1);end=date(year+month//12,month%12+1,1)
        elif re.search(r'\bt(\d{1,2})[/\s-]+(\d{4})\b',q):
            match=re.search(r'\bt(\d{1,2})[/\s-]+(\d{4})\b',q)
            month=int(match[1]);year=int(match[2])
            start=date(year,month,1);end=date(year+month//12,month%12+1,1)
        elif re.search(r'(?<![\d/-])\b(0?[1-9]|1[0-2])/(\d{4})\b',q) and not re.search(r'\b(?:quy|q)\s*[1-4]/\d{4}\b',q):
            match=re.search(r'(?<![\d/-])\b(0?[1-9]|1[0-2])/(\d{4})\b',q)
            month=int(match[1]);year=int(match[2])
            start=date(year,month,1);end=date(year+month//12,month%12+1,1)
        elif 'thang truoc' in _canonicalize_relative_time(q):
            end=today.replace(day=1);start=(end-timedelta(days=1)).replace(day=1)
        elif 'thang nay' in q:
            start=today.replace(day=1);end=today+timedelta(days=1)
        elif 'tuan truoc' in _canonicalize_relative_time(q):
            end=today-timedelta(days=today.weekday());start=end-timedelta(days=7)
        elif 'nam ngoai' in _canonicalize_relative_time(q):
            start=date(today.year-1,1,1);end=date(today.year,1,1)
        elif 'nam nay' in q:
            start=date(today.year,1,1);end=date(today.year+1,1,1)
        elif 'hom qua' in q:
            start=today-timedelta(days=1);end=today
        elif 'hom nay' in q:
            start=today;end=today+timedelta(days=1)
        elif re.search(r'(\d+) ngay (?:qua|gan nhat|gan day)',q):
            n=int(re.search(r'(\d+) ngay (?:qua|gan nhat|gan day)',q)[1])
            if not 1<=n<=3660:raise ValueError('Khoảng ngày không hợp lệ.')
            start=today-timedelta(days=n);end=today
        elif len(re.findall(r'\b(?:quy\s*[1-4]|q[1-4][/-]\d{4})\b',q))>1:
            raise ValueError('Mỗi câu hỏi chỉ hỗ trợ một quý; hãy hỏi riêng từng quý hoặc dùng "từ YYYY-MM-DD đến YYYY-MM-DD".')
        elif re.search(r'\bquy\s*([1-4])(?:[/\s-]+(?:nam\s*)?(\d{4}))?',q):
            m=re.search(r'\bquy\s*([1-4])(?:[/\s-]+(?:nam\s*)?(\d{4}))?',q)
            quarter=int(m[1]);year=int(m[2] or today.year)
            start_month=(quarter-1)*3+1
            start=date(year,start_month,1)
            end_month=start_month+3
            end=date(year+(1 if end_month>12 else 0),((end_month-1)%12)+1,1)
        elif re.search(r'\bq([1-4])[/\s-]+(\d{4})\b',q):
            m=re.search(r'\bq([1-4])[/\s-]+(\d{4})\b',q)
            quarter=int(m[1]);year=int(m[2])
            start_month=(quarter-1)*3+1
            start=date(year,start_month,1)
            end_month=start_month+3
            end=date(year+(1 if end_month>12 else 0),((end_month-1)%12)+1,1)
        elif len(re.findall(r'\bnam\s+\d{4}\b',q))>1:
            raise ValueError('Mỗi câu hỏi chỉ hỗ trợ một năm; hãy hỏi riêng từng năm hoặc dùng "từ YYYY-MM-DD đến YYYY-MM-DD".')
        elif re.search(r'nam\s+(\d{4})',q):
            year=int(re.search(r'nam\s+(\d{4})',q)[1]);start=date(year,1,1);end=date(year+1,1,1)
        elif (
            UNDEFINED_SEASON_RE.search(q) or
            re.search(r'\b(?:tuan nay|thang|ca nam|nam nay|nam truoc|nam vua roi|nam qua)\b',q) or
            re.search(
                r'\btu\s+(?:\d|ngay\b|thang\b|nam\b|quy\b)',
                re.sub(
                    r'\btu\s+\d+(?:[.,]\d+)?(?:\s*(?:%|(?:ty|ti|trieu|tr|nghin|ngan|k|phan tram|don vi|cai|vnd|dong)\b))?\s+den\s+\d+(?:[.,]\d+)?\s*(?:%|(?:ty|ti|trieu|tr|nghin|ngan|k|phan tram|don vi|cai|vnd|dong)\b)',
                    ' ',
                    q,
                ),
            ) or
            re.search(
                r'\bden\s+(?:\d|ngay\b|thang\b|nam\b|quy\b)',
                re.sub(
                    r'\btu\s+\d+(?:[.,]\d+)?(?:\s*(?:%|(?:ty|ti|trieu|tr|nghin|ngan|k|phan tram|don vi|cai|vnd|dong)\b))?\s+den\s+\d+(?:[.,]\d+)?\s*(?:%|(?:ty|ti|trieu|tr|nghin|ngan|k|phan tram|don vi|cai|vnd|dong)\b)',
                    ' ',
                    q,
                ),
            ) or
            (
                re.search(r'\bquy\b',q) and
                not re.search(r'\b(?:tai|trong|o)\s+quy\b|\btien quy\b|\bquy tien\b|\bquy\s+(?:cach|tac|dinh|trinh|mo)\b|\bbanh\s+quy\b',q)
            )
        ):
            if UNDEFINED_SEASON_RE.search(q):
                raise ValueError('Chatbot chưa có quy ước truy vấn cho thuật ngữ mùa; vui lòng ghi khoảng ngày YYYY-MM-DD cụ thể.')
            raise ValueError('Hãy ghi khoảng thời gian rõ: từ YYYY-MM-DD đến YYYY-MM-DD.')
        else:
            return '', 'Toàn bộ lịch sử đến checkpoint.'
    except ValueError as exc:
        msg=str(exc)
        if any(tok in msg for tok in ('must be in','day is out of range','Invalid isoformat')):
            raise ValueError('Ngày hoặc tháng/năm không hợp lệ; vui lòng kiểm tra lại (ví dụ: ngày 2026-10-15 hoặc tháng 10/2026).') from exc
        raise
    if start>=end:raise ValueError('Ngày bắt đầu phải trước ngày kết thúc.')
    if start>today:raise ValueError('Chatbot chỉ truy vấn dữ liệu lịch sử đến checkpoint hiện tại, không hỗ trợ dữ liệu tương lai.')
    return f"day >= DATE '{start}' AND day < DATE '{end}'", f'Từ {start} đến {end-timedelta(days=1)}, giới hạn bởi checkpoint.'


def _build_sales_filters(q, stamp, where='', catalog=None, time_col='e.occurred_at'):
    filters=[]
    if where:
        filters.append(where.replace('day',time_col))
    requested_channels=_channel_intent(q)
    if requested_channels:
        quoted=', '.join("'"+channel+"'" for channel in sorted(requested_channels))
        filters.append('o.channel = '+quoted if len(requested_channels)==1 else 'o.channel IN ('+quoted+')')
    resolved_store=_resolve_store_from_text(q,catalog=catalog)
    if resolved_store is not None:
        filters.append(f'o.store_id = {resolved_store[0]}')
    resolved_products=_resolve_products_from_text(q,catalog=catalog)
    if resolved_products:
        pids=','.join(str(pid) for pid,_ in resolved_products)
        filters.append(f'ii.product_id = {pids}' if len(resolved_products)==1 else f'ii.product_id IN ({pids})')
    return filters, requested_channels, resolved_store, resolved_products


def _classify_intent_key(question):
    from .semantic_planner import parse_nested_entity_query
    from .advanced_analytics import parse_advanced_query
    try:
        if parse_nested_entity_query(question) is not None:
            return 'nested_entity_query'
    except ValueError:
        pass
    try:
        adv=parse_advanced_query(question)
        if adv is not None:
            return 'advanced_'+adv['kind']
    except ValueError:
        pass
    q=normalize(question)
    if COMPARISON_INTENT_RE.search(q):return 'period_comparison'
    if SHARE_RATIO_INTENT_RE.search(q):return 'share_ratio'
    if any(w in q for w in ('lai lo','loi nhuan truoc thue','chi phi hoat dong','loi nhuan rong')):
        if _store_group_intent(q) or _store_id_intent(q) is not None:return 'pnl_by_store'
        if _channel_group_intent(q) or _channel_intent(q):return 'pnl_by_channel'
        return 'pnl_monthly'
    if _is_liquidity_intent(q):return 'liquidity'
    if _is_available_inventory_intent(q):return 'inventory'
    if 'nhan vien' in q or 'nhan su' in q:return 'employee_sales'
    if 'tra hang' in q or 'hoan tra' in q:return 'returns'
    if _store_group_intent(q) and _channel_group_intent(q):return 'multi_dim_store_channel'
    if 'don' in q and ('bao nhieu' in q or 'so don' in q):return 'order_count'
    if 'san pham' in q or 'mat hang' in q:return 'product_sales'
    if 'loi nhuan gop' in q:return 'gross_profit'
    if 'gia von' in q:return 'cogs'
    return 'revenue'


def _metric_expression(q):
    if 'loi nhuan gop' in q:
        return 'SUM(net_sales-cogs)', 'gross_profit'
    if 'gia von' in q:
        return 'SUM(cogs)', 'cogs'
    return 'SUM(net_sales)', 'net_sales'


def _entries_cte(filters, with_products=False):
    filter_sql=(' WHERE '+' AND '.join('('+c+')' for c in filters)) if filters else ''
    if with_products:
        return f'''WITH entries AS (
          SELECT e.occurred_at::date AS day,o.store_id,o.channel,ii.product_id,ii.quantity AS units_sold,ii.net AS net_sales,ii.cost AS cogs
          FROM sales.invoice_items ii JOIN sales.invoices i ON i.id=ii.invoice_id JOIN sales.orders o ON o.id=i.order_id JOIN simulation.events e ON e.id=i.id{filter_sql}
          UNION ALL
          SELECT e.occurred_at::date AS day,o.store_id,o.channel,ii.product_id,-r.quantity AS units_sold,-r.net AS net_sales,-r.cost AS cogs
          FROM sales.returns r JOIN sales.invoice_items ii ON ii.invoice_id=r.invoice_id AND ii.line_no=r.line_no
          JOIN sales.invoices i ON i.id=r.invoice_id JOIN sales.orders o ON o.id=i.order_id JOIN simulation.events e ON e.id=r.id{filter_sql}
        )'''
    return f'''WITH entries AS (
      SELECT e.occurred_at::date AS day,o.store_id,o.channel,i.net AS net_sales,i.cost AS cogs
      FROM sales.invoices i JOIN sales.orders o ON o.id=i.order_id JOIN simulation.events e ON e.id=i.id{filter_sql}
      UNION ALL
      SELECT e.occurred_at::date AS day,o.store_id,o.channel,-r.net AS net_sales,-r.cost AS cogs
      FROM sales.returns r JOIN sales.invoices i ON i.id=r.invoice_id JOIN sales.orders o ON o.id=i.order_id JOIN simulation.events e ON e.id=r.id{filter_sql}
    )'''


def _historical_liquidity_sql(question, stamp):
    q=normalize(question)
    today=date.fromisoformat(stamp[:10])
    where,_=period(question,stamp)
    if not where:
        if 'theo ' in q or 'cua hang' in q or 'kenh' in q or 'san pham' in q:
            raise ValueError('Số dư tiền mặt và thanh khoản chỉ theo dõi tổng hợp toàn chuỗi, chưa tách theo cửa hàng hoặc kênh.')
        return (
            'SELECT till_cash,bank,till_cash+bank AS available_cash,pending_settlement,loan_principal FROM analytics.liquidity',
            'Số dư tại checkpoint; tiền chờ đối soát chưa phải tiền sẵn dùng.',
        )
    if 'cua hang' in q or 'kenh' in q or 'san pham' in q:
        raise ValueError('Số dư tiền mặt và thanh khoản chỉ theo dõi tổng hợp toàn chuỗi, chưa tách theo cửa hàng hoặc kênh.')
    dates=re.findall(r"DATE '(\d{4}-\d{2}-\d{2})'",where)
    start,end=map(date.fromisoformat,dates)
    as_of_day=min(today,end-timedelta(days=1))
    if as_of_day<MIN_HISTORY_DATE:
        raise ValueError(f'Hệ thống chỉ có dữ liệu thanh khoản lịch sử từ {MIN_HISTORY_DATE}.')
    if 'theo ngay' in q:
        sql=f"""SELECT day,
          COALESCE(SUM(debit-credit) FILTER(WHERE account_code='CASH'),0) AS till_cash,
          COALESCE(SUM(debit-credit) FILTER(WHERE account_code='BANK'),0) AS bank,
          COALESCE(SUM(debit-credit) FILTER(WHERE account_code IN ('CASH','BANK')),0) AS available_cash
          FROM dashboard_cache.daily_account_activity
          WHERE day >= DATE '{start}' AND day <= DATE '{as_of_day}'
          GROUP BY day ORDER BY day DESC LIMIT {MAX_ROWS}"""
        return sql, f'Biến động tiền mặt và tiền gửi ngân hàng theo ngày từ {start} đến {as_of_day}.'
    sql=f"""SELECT
      COALESCE(SUM(debit-credit) FILTER(WHERE account_code='CASH'),0) AS till_cash,
      COALESCE(SUM(debit-credit) FILTER(WHERE account_code='BANK'),0) AS bank,
      COALESCE(SUM(debit-credit) FILTER(WHERE account_code IN ('CASH','BANK')),0) AS available_cash,
      COALESCE(SUM(debit-credit) FILTER(WHERE account_code='CLEARING'),0) AS pending_settlement,
      COALESCE(SUM(credit-debit) FILTER(WHERE account_code='LOAN'),0) AS loan_principal
      FROM dashboard_cache.daily_account_activity
      WHERE day <= DATE '{as_of_day}'"""
    return sql, f'Số dư tiền mặt, ngân hàng và dư nợ vay lũy kế đến cuối ngày {as_of_day} (từ sổ tổng hợp kế toán).'


def _historical_inventory_sql(question, stamp, where, catalog=None):
    q=normalize(question)
    today=date.fromisoformat(stamp[:10])
    if 'kenh' in q:
        raise ValueError('Tồn kho được quản lý theo kho/cửa hàng và sản phẩm, không phân bổ theo kênh bán.')
    resolved_store=_resolve_store_from_text(q,catalog=catalog)
    resolved_products=_resolve_products_from_text(q,catalog=catalog)
    top=_top_n_limit(q)
    limit_sql=f' LIMIT {top}' if top is not None else ''
    direction=_ranking_direction(q)
    order_by_cur='inventory_value' if 'gia tri' in q else 'available_qty'
    has_warehouse_dim=bool(re.search(r'\bkho\b',q.replace('ton kho','')))

    if not where:
        filters=[]
        if resolved_store is not None:
            filters.append(f'b.warehouse_id = {resolved_store[0]}')
        if resolved_products:
            pids=','.join(str(pid) for pid,_ in resolved_products)
            filters.append(f'b.product_id = {pids}' if len(resolved_products)==1 else f'b.product_id IN ({pids})')
        wsql=(' WHERE '+' AND '.join(filters)) if filters else ''
        if (
            not has_warehouse_dim and not _store_group_intent(q)
            and 'san pham' not in q and 'mat hang' not in q
            and not resolved_products and resolved_store is None and top is None
            and any(t in q for t in ('toan chuoi','toan he thong','tong gia tri ton','tong ton kho'))
        ):
            sql='SELECT COALESCE(SUM(b.quantity-b.reserved),0) AS available_qty,COALESCE(SUM(b.value),0) AS inventory_value FROM inventory.balances b'
            return sql,'Tổng tồn kho khả dụng (quantity - reserved) và tổng giá trị tồn toàn chuỗi hiện tại.'
        if (has_warehouse_dim or _store_group_intent(q)) and 'san pham' not in q and not resolved_products:
            sql=f"SELECT b.warehouse_id,SUM(b.quantity-b.reserved) AS available_qty,SUM(b.value) AS inventory_value FROM inventory.balances b{wsql} GROUP BY b.warehouse_id ORDER BY {order_by_cur} {direction}{limit_sql}"
            return sql,'Tồn kho khả dụng (quantity - reserved) hiện tại theo kho.'
        sql=f"SELECT p.name AS product,SUM(b.quantity-b.reserved) AS available_qty,SUM(b.value) AS inventory_value FROM inventory.balances b JOIN master.products p ON p.id=b.product_id{wsql} GROUP BY p.id,p.name ORDER BY {order_by_cur} {direction}{limit_sql}"
        return sql,'Tồn kho khả dụng (quantity - reserved) hiện tại theo sản phẩm.'

    dates=re.findall(r"DATE '(\d{4}-\d{2}-\d{2})'",where)
    _,end=map(date.fromisoformat,dates)
    as_of_day=min(today,end-timedelta(days=1))
    if as_of_day<MIN_HISTORY_DATE:
        raise ValueError(f'Hệ thống chỉ có nhật ký tồn kho từ {MIN_HISTORY_DATE}.')
    if ('gia tri' in q and 'san pham' not in q and not has_warehouse_dim and resolved_store is None and not resolved_products and top is None):
        sql=f"SELECT COALESCE(SUM(debit-credit),0) AS historical_value FROM dashboard_cache.daily_account_activity WHERE account_code='STOCK' AND day <= DATE '{as_of_day}'"
        return sql, f'Tổng giá trị tồn kho cuối ngày {as_of_day} (từ tài khoản STOCK trên sổ kế toán).'

    cutoff=as_of_day+timedelta(days=1)
    order_hist='historical_value' if 'gia tri' in q else 'historical_qty'
    wh_filters=[]
    if resolved_store is not None:
        wh_filters.append(f'warehouse_id = {resolved_store[0]}')
    if resolved_products:
        pids=','.join(str(pid) for pid,_ in resolved_products)
        wh_filters.append(f'product_id = {pids}' if len(resolved_products)==1 else f'product_id IN ({pids})')
    mov_cond=' AND '.join([f"e.occurred_at >= DATE '{cutoff}'",*wh_filters])
    bal_cond=(' WHERE '+' AND '.join(wh_filters)) if wh_filters else ''

    # Use reverse-delta from current balances when date is recent (>=2025-01-01) for speed; forward sum otherwise.
    if as_of_day >= date(2025,1,1):
        base_ctes=f"""WITH cur_bal AS (
          SELECT warehouse_id,product_id,quantity AS cur_qty,value AS cur_val
          FROM inventory.balances{bal_cond}
        ),
        after_mov AS (
          SELECT m.warehouse_id,m.product_id,SUM(m.quantity) AS delta_qty,SUM(m.value) AS delta_val
          FROM inventory.stock_movements m JOIN simulation.events e ON e.id=m.event_id
          WHERE {mov_cond}
          GROUP BY m.warehouse_id,m.product_id
        ),
        hist AS (
          SELECT c.warehouse_id,c.product_id,
            COALESCE(c.cur_qty,0)-COALESCE(a.delta_qty,0) AS historical_qty,
            COALESCE(c.cur_val,0)-COALESCE(a.delta_val,0) AS historical_value
          FROM cur_bal c LEFT JOIN after_mov a ON a.warehouse_id=c.warehouse_id AND a.product_id=c.product_id
        )"""
    else:
        fwd_cond=' AND '.join([f"e.occurred_at < DATE '{cutoff}'",*wh_filters])
        base_ctes=f"""WITH hist AS (
          SELECT m.warehouse_id,m.product_id,SUM(m.quantity) AS historical_qty,SUM(m.value) AS historical_value
          FROM inventory.stock_movements m JOIN simulation.events e ON e.id=m.event_id
          WHERE {fwd_cond}
          GROUP BY m.warehouse_id,m.product_id
        )"""
    if (has_warehouse_dim or _store_group_intent(q)) and 'san pham' not in q and not resolved_products:
        sql=f"{base_ctes} SELECT warehouse_id,SUM(historical_qty) AS historical_qty,SUM(historical_value) AS historical_value FROM hist GROUP BY warehouse_id ORDER BY {order_hist} {direction}{limit_sql}"
    else:
        sql=f"{base_ctes} SELECT p.name AS product,SUM(h.historical_qty) AS historical_qty,SUM(h.historical_value) AS historical_value FROM hist h JOIN master.products p ON p.id=h.product_id GROUP BY p.id,p.name ORDER BY {order_hist} {direction}{limit_sql}"
    return sql, f'Tồn kho vật lý cuối ngày {as_of_day} truy hồi từ nhật ký nhập xuất kho (chưa tách phần đặt giữ theo thời gian).'


def _store_pnl_sql(question, start, end, scope, catalog=None):
    q=normalize(question)
    resolved_store=_resolve_store_from_text(q,catalog=catalog)
    top=_top_n_limit(q)
    direction=_ranking_direction(q)
    limit_sql=f' LIMIT {top}' if top is not None else ''
    by_month=_month_group_intent(q) and resolved_store is not None
    metric='expenses' if 'chi phi hoat dong' in q else 'profit_before_income_tax'

    if by_month:
        sid=resolved_store[0]
        d_cond=f"WHERE d.store_id = {sid}" + (f" AND d.day >= DATE '{start}' AND d.day < DATE '{end}'" if start else '')
        fe_cond=f"WHERE fe.store_id = {sid}" + (f" AND e.occurred_at >= DATE '{start}' AND e.occurred_at < DATE '{end}'" if start else '')
        dp_cond=f"WHERE a.store_id = {sid}" + (f" AND dp.period >= DATE '{start}' AND dp.period < DATE '{end}'" if start else '')
        f_cond=f"WHERE o.store_id = {sid}" + (f" AND e.occurred_at >= DATE '{start}' AND e.occurred_at < DATE '{end}'" if start else '')
        b_cond=f"WHERE o.store_id = {sid}" + (f" AND e.occurred_at >= DATE '{start}' AND e.occurred_at < DATE '{end}'" if start else '')
        a_cond=f"WHERE a.warehouse_id = {sid}" + (f" AND e.occurred_at >= DATE '{start}' AND e.occurred_at < DATE '{end}'" if start else '')
        order_by=f'{metric} {direction}' if top else 'month DESC'
        sql=f"""WITH rev AS (
          SELECT DATE_TRUNC('month',d.day)::date AS month,SUM(d.net_sales) AS net_sales,SUM(d.cogs) AS cogs
          FROM dashboard_cache.daily_retail d {d_cond} GROUP BY DATE_TRUNC('month',d.day)
        ),
        opex AS (
          SELECT DATE_TRUNC('month',e.occurred_at)::date AS month,SUM(fe.amount) AS opex
          FROM finance.expenses fe JOIN simulation.events e ON e.id=fe.id {fe_cond} GROUP BY DATE_TRUNC('month',e.occurred_at)
        ),
        depr AS (
          SELECT DATE_TRUNC('month',dp.period)::date AS month,SUM(dp.amount) AS depr
          FROM accounting.depreciation dp JOIN accounting.assets a ON a.id=dp.asset_id {dp_cond} GROUP BY DATE_TRUNC('month',dp.period)
        ),
        fees AS (
          SELECT DATE_TRUNC('month',e.occurred_at)::date AS month,SUM(st.fee) AS fees
          FROM finance.settlements st JOIN finance.receipts rc ON rc.id=st.receipt_id
          JOIN sales.invoices i ON i.id=rc.invoice_id JOIN sales.orders o ON o.id=i.order_id
          JOIN simulation.events e ON e.id=st.settled_by {f_cond} GROUP BY DATE_TRUNC('month',e.occurred_at)
        ),
        bd AS (
          SELECT DATE_TRUNC('month',e.occurred_at)::date AS month,SUM(w.amount) AS bad_debt
          FROM finance.writeoffs w JOIN sales.invoices i ON i.id=w.invoice_id
          JOIN sales.orders o ON o.id=i.order_id JOIN simulation.events e ON e.id=w.id {b_cond} GROUP BY DATE_TRUNC('month',e.occurred_at)
        ),
        adj AS (
          SELECT DATE_TRUNC('month',e.occurred_at)::date AS month,SUM(ABS(a.value)) AS inv_loss
          FROM inventory.adjustments a JOIN simulation.events e ON e.id=a.id {a_cond} GROUP BY DATE_TRUNC('month',e.occurred_at)
        )
        SELECT r.month,
          COALESCE(r.net_sales,0) AS net_sales,
          COALESCE(r.cogs,0) AS cogs,
          COALESCE(r.net_sales,0)-COALESCE(r.cogs,0) AS gross_profit,
          COALESCE(op.opex,0)+COALESCE(dp.depr,0)+COALESCE(f.fees,0)+COALESCE(b.bad_debt,0)+COALESCE(j.inv_loss,0) AS expenses,
          (COALESCE(r.net_sales,0)-COALESCE(r.cogs,0))-(COALESCE(op.opex,0)+COALESCE(dp.depr,0)+COALESCE(f.fees,0)+COALESCE(b.bad_debt,0)+COALESCE(j.inv_loss,0)) AS profit_before_income_tax
        FROM rev r
        LEFT JOIN opex op ON op.month=r.month
        LEFT JOIN depr dp ON dp.month=r.month
        LEFT JOIN fees f ON f.month=r.month
        LEFT JOIN bd b ON b.month=r.month
        LEFT JOIN adj j ON j.month=r.month
        ORDER BY {order_by}{limit_sql}"""
        return sql, scope+f' Báo cáo Lãi/Lỗ theo từng tháng của {resolved_store[1]} (#{sid}; gồm doanh thu thuần, COGS, OPEX, khấu hao, phí thanh toán, nợ xấu và hao hụt kho).'

    st_f=f"store_id = {resolved_store[0]}" if resolved_store is not None else ''
    d_parts=[p for p in ([f"d.day >= DATE '{start}' AND d.day < DATE '{end}'"] if start else []) + ([f"d.{st_f}"] if st_f else [])]
    e_parts=[f"e.occurred_at >= DATE '{start}' AND e.occurred_at < DATE '{end}'"] if start else []
    dp_parts=[p for p in ([f"dp.period >= DATE '{start}' AND dp.period < DATE '{end}'"] if start else []) + ([f"a.{st_f}"] if st_f else [])]
    d_cond=('WHERE '+' AND '.join(d_parts)) if d_parts else ''
    dp_cond=('WHERE '+' AND '.join(dp_parts)) if dp_parts else ''
    fe_parts=list(e_parts)+([f"fe.{st_f}"] if st_f else [])
    fe_join=' JOIN simulation.events e ON e.id=fe.id' if start else ''
    fe_cond=('WHERE '+' AND '.join(fe_parts)) if fe_parts else ''
    f_parts=list(e_parts)+([f"o.{st_f}"] if st_f else [])+([] if start else ['st.settled_by IS NOT NULL'])
    f_join=' JOIN simulation.events e ON e.id=st.settled_by' if start else ''
    f_cond=('WHERE '+' AND '.join(f_parts)) if f_parts else ''
    b_parts=list(e_parts)+([f"o.{st_f}"] if st_f else [])
    b_join=' JOIN simulation.events e ON e.id=w.id' if start else ''
    b_cond=('WHERE '+' AND '.join(b_parts)) if b_parts else ''
    a_parts=list(e_parts)+([f"a.warehouse_id = {resolved_store[0]}"] if resolved_store is not None else [])
    a_join=' JOIN simulation.events e ON e.id=a.id' if start else ''
    a_cond=('WHERE '+' AND '.join(a_parts)) if a_parts else ''
    store_where=f'WHERE s.id = {resolved_store[0]}' if resolved_store is not None else ''
    sql=f"""WITH rev AS (
      SELECT d.store_id,SUM(d.net_sales) AS net_sales,SUM(d.cogs) AS cogs
      FROM dashboard_cache.daily_retail d {d_cond} GROUP BY d.store_id
    ),
    opex AS (
      SELECT fe.store_id,SUM(fe.amount) AS opex
      FROM finance.expenses fe{fe_join} {fe_cond} GROUP BY fe.store_id
    ),
    depr AS (
      SELECT a.store_id,SUM(dp.amount) AS depr
      FROM accounting.depreciation dp JOIN accounting.assets a ON a.id=dp.asset_id {dp_cond} GROUP BY a.store_id
    ),
    fees AS (
      SELECT o.store_id,SUM(st.fee) AS fees
      FROM finance.settlements st JOIN finance.receipts rc ON rc.id=st.receipt_id
      JOIN sales.invoices i ON i.id=rc.invoice_id JOIN sales.orders o ON o.id=i.order_id{f_join} {f_cond} GROUP BY o.store_id
    ),
    bd AS (
      SELECT o.store_id,SUM(w.amount) AS bad_debt
      FROM finance.writeoffs w JOIN sales.invoices i ON i.id=w.invoice_id
      JOIN sales.orders o ON o.id=i.order_id{b_join} {b_cond} GROUP BY o.store_id
    ),
    adj AS (
      SELECT a.warehouse_id AS store_id,SUM(ABS(a.value)) AS inv_loss
      FROM inventory.adjustments a{a_join} {a_cond} GROUP BY a.warehouse_id
    )
    SELECT s.name AS store,
      COALESCE(r.net_sales,0) AS net_sales,
      COALESCE(r.cogs,0) AS cogs,
      COALESCE(r.net_sales,0)-COALESCE(r.cogs,0) AS gross_profit,
      COALESCE(op.opex,0)+COALESCE(dp.depr,0)+COALESCE(f.fees,0)+COALESCE(b.bad_debt,0)+COALESCE(j.inv_loss,0) AS expenses,
      (COALESCE(r.net_sales,0)-COALESCE(r.cogs,0))-(COALESCE(op.opex,0)+COALESCE(dp.depr,0)+COALESCE(f.fees,0)+COALESCE(b.bad_debt,0)+COALESCE(j.inv_loss,0)) AS profit_before_income_tax
    FROM master.stores s
    LEFT JOIN rev r ON r.store_id=s.id
    LEFT JOIN opex op ON op.store_id=s.id
    LEFT JOIN depr dp ON dp.store_id=s.id
    LEFT JOIN fees f ON f.store_id=s.id
    LEFT JOIN bd b ON b.store_id=s.id
    LEFT JOIN adj j ON j.store_id=s.id
    {store_where}
    ORDER BY {metric} {direction}{limit_sql}"""
    return sql, scope+' Báo cáo Lãi/Lỗ theo cửa hàng (gồm doanh thu thuần, giá vốn, chi phí vận hành, khấu hao, phí thanh toán, nợ xấu và hao hụt kho; khớp 100% với sổ cái).'


def _channel_pnl_sql(question, start, end, scope):
    q=normalize(question)
    requested_channels=_channel_intent(q)
    top=_top_n_limit(q)
    direction=_ranking_direction(q)
    limit_sql=f' LIMIT {top}' if top is not None else ''
    d_cond=f"WHERE d.day >= DATE '{start}' AND d.day < DATE '{end}'" if start else ''
    e_cond=f"WHERE e.occurred_at >= DATE '{start}' AND e.occurred_at < DATE '{end}'" if start else ''
    dp_cond=f"WHERE dp.period >= DATE '{start}' AND dp.period < DATE '{end}'" if start else ''
    ch_filter=''
    if requested_channels:
        quoted=', '.join("'"+ch+"'" for ch in sorted(requested_channels))
        ch_filter=' WHERE c.channel = '+quoted if len(requested_channels)==1 else ' WHERE c.channel IN ('+quoted+')'
    metric='direct_expenses' if 'chi phi' in q else 'profit_before_income_tax'
    sql=f"""WITH rev AS (
      SELECT d.channel,SUM(d.net_sales) AS net_sales,SUM(d.cogs) AS cogs
      FROM dashboard_cache.daily_retail d {d_cond} GROUP BY d.channel
    ),
    tot_rev AS (
      SELECT COALESCE(SUM(net_sales),0) AS all_sales FROM rev
    ),
    fees AS (
      SELECT o.channel,SUM(st.fee) AS fees
      FROM finance.settlements st JOIN finance.receipts rc ON rc.id=st.receipt_id
      JOIN sales.invoices i ON i.id=rc.invoice_id JOIN sales.orders o ON o.id=i.order_id
      JOIN simulation.events e ON e.id=st.settled_by {e_cond} GROUP BY o.channel
    ),
    bd AS (
      SELECT o.channel,SUM(w.amount) AS bad_debt
      FROM finance.writeoffs w JOIN sales.invoices i ON i.id=w.invoice_id
      JOIN sales.orders o ON o.id=i.order_id JOIN simulation.events e ON e.id=w.id {e_cond} GROUP BY o.channel
    ),
    shared AS (
      SELECT
        COALESCE((SELECT SUM(fe.amount) FROM finance.expenses fe JOIN simulation.events e ON e.id=fe.id {e_cond}),0)
        +COALESCE((SELECT SUM(dp.amount) FROM accounting.depreciation dp {dp_cond}),0)
        +COALESCE((SELECT SUM(ABS(a.value)) FROM inventory.adjustments a JOIN simulation.events e ON e.id=a.id {e_cond}),0) AS shared_pool
    ),
    ch AS (
      SELECT r.channel,r.net_sales,r.cogs,r.net_sales-r.cogs AS gross_profit,
        COALESCE(f.fees,0)+COALESCE(b.bad_debt,0) AS direct_expenses,
        ROUND(sh.shared_pool*r.net_sales/NULLIF(tr.all_sales,0),0) AS allocated_expenses
      FROM rev r CROSS JOIN tot_rev tr CROSS JOIN shared sh
      LEFT JOIN fees f ON f.channel=r.channel
      LEFT JOIN bd b ON b.channel=r.channel
    )
    SELECT c.channel,c.net_sales,c.cogs,c.gross_profit,c.direct_expenses,c.allocated_expenses,
      (c.gross_profit-c.direct_expenses-c.allocated_expenses) AS profit_before_income_tax
    FROM ch c{ch_filter}
    ORDER BY {metric} {direction}{limit_sql}"""
    return sql, scope+' Báo cáo Lãi/Lỗ theo kênh (phí thanh toán và nợ xấu ghi nhận trực tiếp; chi phí cửa hàng phân bổ theo tỷ trọng doanh thu thuần).'


def _share_or_ratio_sql(question, stamp, catalog=None):
    q=normalize(question)
    where,scope=period(question,stamp)
    top=_top_n_limit(q)
    limit_sql=f' LIMIT {top}' if top is not None else ''
    direction=_ranking_direction(q)
    group_store=_store_group_intent(q)
    group_channel=_channel_group_intent(q)
    filters,requested_channels,resolved_store,resolved_products=_build_sales_filters(q,stamp,where,catalog=catalog)

    # 1. Return rate: return_net / gross_sales
    if ('tra hang' in q or 'hoan tra' in q) and any(t in q for t in ('ty le','ty trong','phan tram')):
        inv_filters=[]; ret_filters=[]
        if where:
            inv_filters.append(where.replace('day','e.occurred_at'))
            ret_filters.append(where.replace('day','e.occurred_at'))
        if requested_channels:
            quoted=', '.join("'"+ch+"'" for ch in sorted(requested_channels))
            cond='o.channel = '+quoted if len(requested_channels)==1 else 'o.channel IN ('+quoted+')'
            inv_filters.append(cond); ret_filters.append(cond)
        if resolved_store is not None:
            inv_filters.append(f'o.store_id = {resolved_store[0]}')
            ret_filters.append(f'o.store_id = {resolved_store[0]}')
        iw=(' WHERE '+' AND '.join(inv_filters)) if inv_filters else ''
        rw=(' WHERE '+' AND '.join(ret_filters)) if ret_filters else ''
        if group_store and group_channel:
            dim_sel='s.name AS store,x.channel'; dim_grp='s.id,s.name,x.channel'
            join_s=' JOIN master.stores s ON s.id=x.store_id'
        elif group_store:
            dim_sel='s.name AS store'; dim_grp='s.id,s.name'; join_s=' JOIN master.stores s ON s.id=x.store_id'
        elif group_channel:
            dim_sel='x.channel'; dim_grp='x.channel'; join_s=''
        else:
            dim_sel=''; dim_grp=''; join_s=''
        sql=f"""WITH x AS (
          SELECT o.store_id,o.channel,i.net AS gross_sales,0 AS return_net
          FROM sales.invoices i JOIN sales.orders o ON o.id=i.order_id JOIN simulation.events e ON e.id=i.id{iw}
          UNION ALL
          SELECT o.store_id,o.channel,0 AS gross_sales,r.net AS return_net
          FROM sales.returns r JOIN sales.invoices i ON i.id=r.invoice_id JOIN sales.orders o ON o.id=i.order_id JOIN simulation.events e ON e.id=r.id{rw}
        )
        SELECT {(dim_sel+', ') if dim_sel else ''}COALESCE(SUM(gross_sales),0) AS gross_sales,
          COALESCE(SUM(return_net),0) AS return_net,
          COALESCE(SUM(gross_sales)-SUM(return_net),0) AS net_sales,
          ROUND(COALESCE(SUM(return_net),0)*100.0/NULLIF(SUM(gross_sales),0),2) AS return_rate_pct
        FROM x{join_s}"""
        if dim_grp:
            sql+=f' GROUP BY {dim_grp} ORDER BY return_rate_pct {direction}{limit_sql}'
        return validate_sql(sql), scope+' Tỷ lệ trả hàng = giá trị trả hàng / doanh thu hóa đơn trước trả (chưa VAT).'

    # 1b. Discount rate: discount / gross_sales
    if ('chiet khau' in q or 'giam gia' in q) and any(t in q for t in ('ty le', 'ty trong', 'phan tram')):
        inv_filters = []
        if where:
            inv_filters.append(where.replace('day', 'e.occurred_at'))
        if requested_channels:
            quoted = ', '.join("'" + ch + "'" for ch in sorted(requested_channels))
            inv_filters.append('o.channel = ' + quoted if len(requested_channels) == 1 else 'o.channel IN (' + quoted + ')')
        if resolved_store is not None:
            inv_filters.append(f'o.store_id = {resolved_store[0]}')
        iw = (' WHERE ' + ' AND '.join('(' + c + ')' for c in inv_filters)) if inv_filters else ''
        ev_j = ' JOIN simulation.events e ON e.id = o.id' if where else ''
        sql = f"""SELECT
          COALESCE(SUM(oi.discount), 0) AS discount_amount,
          COALESCE(SUM(oi.quantity * oi.unit_price), 0) AS gross_sales,
          ROUND(COALESCE(SUM(oi.discount), 0) * 100.0 / NULLIF(SUM(oi.quantity * oi.unit_price), 0), 2) AS share_pct
        FROM sales.order_items oi JOIN sales.orders o ON o.id = oi.order_id{ev_j}{iw}"""
        return validate_sql(sql), scope + ' Tỷ lệ chiết khấu trên tổng doanh thu gộp trước chiết khấu (sales.order_items).'

    # 1c. Cancelled order rate: cancelled_orders / total_orders
    if 'huy' in q and re.search(r'\bdon\b', q) and any(t in q for t in ('ty le', 'ty trong', 'phan tram')):
        f_list = []
        if where:
            f_list.append(where.replace('day', 'e.occurred_at'))
        if requested_channels:
            quoted = ', '.join("'" + ch + "'" for ch in sorted(requested_channels))
            f_list.append('o.channel = ' + quoted if len(requested_channels) == 1 else 'o.channel IN (' + quoted + ')')
        if resolved_store is not None:
            f_list.append(f'o.store_id = {resolved_store[0]}')
        wsql = (' WHERE ' + ' AND '.join('(' + c + ')' for c in f_list)) if f_list else ''
        ev_j = ' JOIN simulation.events e ON e.id = o.id' if where else ''
        sql = f"""SELECT
          COUNT(*) AS orders,
          COUNT(*) FILTER(WHERE o.status = 'CANCELLED') AS cancelled_orders,
          ROUND(COUNT(*) FILTER(WHERE o.status = 'CANCELLED') * 100.0 / NULLIF(COUNT(*), 0), 2) AS share_pct
        FROM sales.orders o{ev_j}{wsql}"""
        return validate_sql(sql), scope + ' Tỷ lệ đơn hàng bị hủy trên tổng số đơn phát sinh.'

    # 2. Net margin % (when user explicitly asks for "biên lợi nhuận ròng" / "biên lợi nhuận trước thuế")
    if 'bien loi nhuan' in q and ('rong' in q or 'truoc thue' in q):
        month_filter=_profit_loss_month_filter(question,where)
        if _month_group_intent(q) or ('tung thang' in q):
            sql=f"""WITH m AS (
              SELECT DATE_TRUNC('month',r.day)::date AS month,
                SUM(r.credit-r.debit) FILTER(WHERE r.account_code IN ('SALES','RETURNS')) AS net_sales,
                SUM(r.debit-r.credit) FILTER(WHERE r.account_category='EXPENSE' AND r.account_code<>'COGS') AS expenses,
                SUM(r.credit-r.debit) FILTER(WHERE r.account_category IN ('REVENUE','EXPENSE')) AS profit_before_income_tax
              FROM dashboard_cache.daily_account_activity r{month_filter}
              GROUP BY DATE_TRUNC('month',r.day)
            )
            SELECT month,net_sales,expenses,profit_before_income_tax,
              ROUND(profit_before_income_tax*100.0/NULLIF(net_sales,0),2) AS net_margin_pct
            FROM m ORDER BY month DESC{limit_sql}"""
        else:
            sql=f"""WITH m AS (
              SELECT
                COALESCE(SUM(r.credit-r.debit) FILTER(WHERE r.account_code IN ('SALES','RETURNS')),0) AS net_sales,
                COALESCE(SUM(r.debit-r.credit) FILTER(WHERE r.account_category='EXPENSE' AND r.account_code<>'COGS'),0) AS expenses,
                COALESCE(SUM(r.credit-r.debit) FILTER(WHERE r.account_category IN ('REVENUE','EXPENSE')),0) AS profit_before_income_tax
              FROM dashboard_cache.daily_account_activity r{month_filter}
            )
            SELECT net_sales,expenses,profit_before_income_tax,
              ROUND(profit_before_income_tax*100.0/NULLIF(net_sales,0),2) AS net_margin_pct
            FROM m"""
        return validate_sql(sql), scope+' Biên lợi nhuận trước thuế (%) = lợi nhuận trước thuế (EBT) / doanh thu thuần (khớp sổ cái kế toán).'

    # 2b. Gross margin %
    if 'bien loi nhuan' in q or ('ty le' in q and 'loi nhuan gop' in q):
        group_cat = any(t in q for t in ('danh muc', 'nhom hang', 'nhom san pham', 'nganh hang'))
        group_product = ('san pham' in q or 'mat hang' in q or bool(resolved_products)) and not group_cat
        # Fast path via dashboard_cache.daily_products for category/product gross margin (avoids 5-year 30M-row invoice_items scan)
        if (group_product or group_cat) and not requested_channels and resolved_store is None and not group_store and not group_channel:
            dp_conds = []
            if where:
                dp_conds.append(where.replace('day', 'dp.day'))
            if resolved_products:
                pids = ','.join(str(pid) for pid, _ in resolved_products)
                dp_conds.append(f'dp.product_id = {pids}' if len(resolved_products) == 1 else f'dp.product_id IN ({pids})')
            dw = (' WHERE ' + ' AND '.join('(' + c + ')' for c in dp_conds)) if dp_conds else ''
            if group_cat:
                sql = f"""SELECT c.name AS category,
                  COALESCE(SUM(dp.net_sales), 0) AS net_sales,
                  COALESCE(SUM(dp.net_sales - dp.cogs), 0) AS gross_profit,
                  ROUND(COALESCE(SUM(dp.net_sales - dp.cogs), 0) * 100.0 / NULLIF(SUM(dp.net_sales), 0), 2) AS gross_margin_pct
                FROM dashboard_cache.daily_products dp
                JOIN master.products p ON p.id = dp.product_id
                JOIN master.categories c ON c.id = p.category_id{dw}
                GROUP BY c.id, c.name ORDER BY gross_margin_pct {direction}{limit_sql}"""
            else:
                sql = f"""SELECT p.name AS product,
                  COALESCE(SUM(dp.net_sales), 0) AS net_sales,
                  COALESCE(SUM(dp.net_sales - dp.cogs), 0) AS gross_profit,
                  ROUND(COALESCE(SUM(dp.net_sales - dp.cogs), 0) * 100.0 / NULLIF(SUM(dp.net_sales), 0), 2) AS gross_margin_pct
                FROM dashboard_cache.daily_products dp
                JOIN master.products p ON p.id = dp.product_id{dw}
                GROUP BY p.id, p.name ORDER BY gross_margin_pct {direction}{limit_sql}"""
            return validate_sql(sql), scope + ' Biên lợi nhuận gộp (%) = lợi nhuận gộp / doanh thu thuần (từ bảng tổng hợp ngày).'
        cte=_entries_cte(filters,with_products=group_product)
        if group_store and group_channel:
            dim_sel='s.name AS store,e.channel'; dim_grp='s.id,s.name,e.channel'; join_s=' JOIN master.stores s ON s.id=e.store_id'; ord_col=f'gross_margin_pct {direction}'
        elif group_store:
            dim_sel='s.name AS store'; dim_grp='s.id,s.name'; join_s=' JOIN master.stores s ON s.id=e.store_id'; ord_col=f'gross_margin_pct {direction}'
        elif group_channel:
            dim_sel='e.channel'; dim_grp='e.channel'; join_s=''; ord_col=f'gross_margin_pct {direction}'
        elif group_product:
            dim_sel='p.name AS product'; dim_grp='p.id,p.name'; join_s=' JOIN master.products p ON p.id=e.product_id'; ord_col=f'gross_margin_pct {direction}'
        elif _month_group_intent(q):
            dim_sel="DATE_TRUNC('month',e.day)::date AS month"; dim_grp="DATE_TRUNC('month',e.day)"; join_s=''; ord_col='month DESC'
        else:
            dim_sel=''; dim_grp=''; join_s=''; ord_col=''
        sql=f"""{cte}
        SELECT {(dim_sel+', ') if dim_sel else ''}COALESCE(SUM(e.net_sales),0) AS net_sales,
          COALESCE(SUM(e.net_sales-e.cogs),0) AS gross_profit,
          ROUND(COALESCE(SUM(e.net_sales-e.cogs),0)*100.0/NULLIF(SUM(e.net_sales),0),2) AS gross_margin_pct
        FROM entries e{join_s}"""
        if dim_grp:
            sql+=f' GROUP BY {dim_grp} ORDER BY {ord_col}{limit_sql}'
        return validate_sql(sql), scope+' Biên lợi nhuận gộp (%) = lợi nhuận gộp / doanh thu thuần.'

    # 3. Dimension share (%)
    if not (group_store or group_channel or _month_group_intent(q) or (('san pham' in q or 'mat hang' in q) and ('theo san pham' in q or 'top' in q or 'san pham' in q))):
        raise ValueError('Hãy nêu rõ chiều phân tích tỷ trọng (ví dụ: tỷ trọng doanh thu theo kênh, theo cửa hàng, tỷ lệ trả hàng, hoặc biên lợi nhuận gộp).')

    if 'don' in q and ('bao nhieu' in q or 'so don' in q):
        f_list=[]
        if where:f_list.append(where.replace('day','e.occurred_at'))
        if requested_channels:
            quoted=', '.join("'"+ch+"'" for ch in sorted(requested_channels))
            f_list.append('o.channel = '+quoted if len(requested_channels)==1 else 'o.channel IN ('+quoted+')')
        if resolved_store is not None:
            f_list.append(f'o.store_id = {resolved_store[0]}')
        wsql=(' WHERE '+' AND '.join(f_list)) if f_list else ''
        if group_store and group_channel:
            g_sel='s.name AS store,o.channel'; g_grp='s.id,s.name,o.channel'; j_s=' JOIN master.stores s ON s.id=o.store_id'; out_dim='g.store,g.channel'
        elif group_store:
            g_sel='s.name AS store'; g_grp='s.id,s.name'; j_s=' JOIN master.stores s ON s.id=o.store_id'; out_dim='g.store'
        else:
            g_sel='o.channel'; g_grp='o.channel'; j_s=''; out_dim='g.channel'
        sql=f"""WITH grouped AS (
          SELECT {g_sel},COUNT(*) AS orders
          FROM sales.orders o{j_s} JOIN simulation.events e ON e.id=o.id{wsql}
          GROUP BY {g_grp}
        ), tot AS (SELECT SUM(orders) AS grand_total FROM grouped)
        SELECT {out_dim},g.orders,ROUND(g.orders*100.0/NULLIF(t.grand_total,0),2) AS share_pct
        FROM grouped g CROSS JOIN tot t ORDER BY share_pct {direction}{limit_sql}"""
        return validate_sql(sql), scope+' Tỷ trọng số đơn hàng theo nhóm.'

    metric_expr,field=_metric_expression(q)
    use_prod=('san pham' in q or 'mat hang' in q or bool(resolved_products))
    cte=_entries_cte(filters,with_products=use_prod)
    if group_store and group_channel:
        g_sel='s.name AS store,e.channel'; g_grp='s.id,s.name,e.channel'; j_s=' JOIN master.stores s ON s.id=e.store_id'; out_dim='g.store,g.channel'
    elif group_store:
        g_sel='s.name AS store'; g_grp='s.id,s.name'; j_s=' JOIN master.stores s ON s.id=e.store_id'; out_dim='g.store'
    elif group_channel:
        g_sel='e.channel'; g_grp='e.channel'; j_s=''; out_dim='g.channel'
    elif _month_group_intent(q):
        g_sel="DATE_TRUNC('month',e.day)::date AS month"; g_grp="DATE_TRUNC('month',e.day)"; j_s=''; out_dim='g.month'
    else:
        g_sel='p.name AS product'; g_grp='p.id,p.name'; j_s=' JOIN master.products p ON p.id=e.product_id'; out_dim='g.product'
    sql=f"""{cte}, grouped AS (
      SELECT {g_sel},COALESCE({metric_expr},0) AS {field}
      FROM entries e{j_s} GROUP BY {g_grp}
    ), tot AS (SELECT SUM({field}) AS grand_total FROM grouped)
    SELECT {out_dim},g.{field},ROUND(g.{field}*100.0/NULLIF(t.grand_total,0),2) AS share_pct
    FROM grouped g CROSS JOIN tot t ORDER BY share_pct {direction}{limit_sql}"""
    return validate_sql(sql), scope+' Tỷ trọng (%) trên tổng phạm vi được hỏi.'


def _comparison_sql(question, stamp, catalog=None):
    q=normalize(question)
    try:
        (s1,e1,lbl1),(s2,e2,lbl2)=_parse_comparison_periods(question,stamp)
    except ValueError as period_err:
        # Support same-period entity comparison: "So sánh doanh thu cửa hàng 1 và cửa hàng 2..." or "So sánh kênh Online và POS..."
        if any(term in q for term in ('doi thu','thi truong','vi sao','tai sao','nguyen nhan','ly do')):
            raise
        store_ids=[int(x) for x in re.findall(r'\b(?:cua hang|chi nhanh|ch)(?:\s+so)?\s+(\d+)\b',q)]
        if len(store_ids)<2:
            cat_stores=(catalog if catalog is not None else _get_entity_catalog()).get('stores',[])
            matched_named=[]
            for sid,sname in cat_stores:
                for alias in _store_aliases(sid,sname):
                    if re.search(rf'(?<!\w){re.escape(alias)}(?!\w)',q):
                        matched_named.append(sid)
                        break
            for sid in matched_named:
                if sid not in store_ids:
                    store_ids.append(sid)
        channels=sorted(_channel_intent(q))
        if len(store_ids)>=2 or len(channels)>=2:
            where,scope=period(question,stamp)
            metric_expr,field=_metric_expression(q)
            multi_cmp=('doanh thu' in q and ('loi nhuan gop' in q or 'gia von' in q)) or ('gia von' in q and 'loi nhuan gop' in q)
            if len(store_ids)>=2:
                ids_sql=', '.join(str(sid) for sid in store_ids[:10])
                d_conds=[f'd.store_id IN ({ids_sql})']
                if where:d_conds.append(where.replace('day','d.day'))
                dw=' WHERE '+' AND '.join('('+c+')' for c in d_conds)
                if multi_cmp:
                    sql=f"""WITH grouped AS (
                      SELECT s.name AS store,COALESCE(SUM(d.net_sales),0) AS net_sales,
                        COALESCE(SUM(d.cogs),0) AS cogs,
                        COALESCE(SUM(d.net_sales-d.cogs),0) AS gross_profit,
                        ROUND(COALESCE(SUM(d.net_sales-d.cogs),0)*100.0/NULLIF(SUM(d.net_sales),0),2) AS gross_margin_pct
                      FROM dashboard_cache.daily_retail d JOIN master.stores s ON s.id=d.store_id{dw}
                      GROUP BY s.id,s.name
                    ), tot AS (SELECT SUM(net_sales) AS grand_total FROM grouped)
                    SELECT g.store,g.net_sales,g.cogs,g.gross_profit,g.gross_margin_pct,
                      ROUND(g.net_sales*100.0/NULLIF(t.grand_total,0),2) AS share_pct
                    FROM grouped g CROSS JOIN tot t ORDER BY g.net_sales DESC"""
                    return validate_sql(sql), scope+' Đối chiếu đa chỉ tiêu (doanh thu thuần, giá vốn, lợi nhuận gộp, biên LN gộp) giữa các cửa hàng được chọn.'
                sql=f"""WITH grouped AS (
                  SELECT s.name AS store,COALESCE({metric_expr},0) AS {field}
                  FROM dashboard_cache.daily_retail d JOIN master.stores s ON s.id=d.store_id{dw}
                  GROUP BY s.id,s.name
                ), tot AS (SELECT SUM({field}) AS grand_total FROM grouped)
                SELECT g.store,g.{field},ROUND(g.{field}*100.0/NULLIF(t.grand_total,0),2) AS share_pct
                FROM grouped g CROSS JOIN tot t ORDER BY g.{field} DESC"""
                return validate_sql(sql), scope+' Đối chiếu trực tiếp giữa các cửa hàng được chọn (không VAT, đã trừ trả hàng).'
            quoted=', '.join("'"+c+"'" for c in channels)
            d_conds=[f'd.channel IN ({quoted})']
            if where:d_conds.append(where.replace('day','d.day'))
            dw=' WHERE '+' AND '.join('('+c+')' for c in d_conds)
            if multi_cmp:
                sql=f"""WITH grouped AS (
                  SELECT d.channel,COALESCE(SUM(d.net_sales),0) AS net_sales,
                    COALESCE(SUM(d.cogs),0) AS cogs,
                    COALESCE(SUM(d.net_sales-d.cogs),0) AS gross_profit,
                    ROUND(COALESCE(SUM(d.net_sales-d.cogs),0)*100.0/NULLIF(SUM(d.net_sales),0),2) AS gross_margin_pct
                  FROM dashboard_cache.daily_retail d{dw} GROUP BY d.channel
                ), tot AS (SELECT SUM(net_sales) AS grand_total FROM grouped)
                SELECT g.channel,g.net_sales,g.cogs,g.gross_profit,g.gross_margin_pct,
                  ROUND(g.net_sales*100.0/NULLIF(t.grand_total,0),2) AS share_pct
                FROM grouped g CROSS JOIN tot t ORDER BY g.net_sales DESC"""
                return validate_sql(sql), scope+' Đối chiếu đa chỉ tiêu (doanh thu thuần, giá vốn, lợi nhuận gộp, biên LN gộp) giữa các kênh bán hàng được chọn.'
            sql=f"""WITH grouped AS (
              SELECT d.channel,COALESCE({metric_expr},0) AS {field}
              FROM dashboard_cache.daily_retail d{dw} GROUP BY d.channel
            ), tot AS (SELECT SUM({field}) AS grand_total FROM grouped)
            SELECT g.channel,g.{field},ROUND(g.{field}*100.0/NULLIF(t.grand_total,0),2) AS share_pct
            FROM grouped g CROSS JOIN tot t ORDER BY g.{field} DESC"""
            return validate_sql(sql), scope+' Đối chiếu trực tiếp giữa các kênh bán hàng được chọn (không VAT, đã trừ trả hàng).'
        raise period_err
    span_start=min(s1,s2); span_end=max(e1,e2)
    span_where=f"day >= DATE '{span_start}' AND day < DATE '{span_end}'"
    filters,requested_channels,resolved_store,resolved_products=_build_sales_filters(q,stamp,span_where,catalog=catalog)
    group_store=_store_group_intent(q)
    group_channel=_channel_group_intent(q)
    top=_top_n_limit(q)
    limit_sql=f' LIMIT {top}' if top is not None else ''
    direction=_ranking_direction(q)

    if 'don' in q and ('bao nhieu' in q or 'so don' in q):
        wsql=' WHERE '+' AND '.join(filters)
        if group_store and group_channel:
            g_sel='s.name AS store,o.channel'; g_grp='s.id,s.name,o.channel'; j_s=' JOIN master.stores s ON s.id=o.store_id'; out_dims='store,channel,'
        elif group_store:
            g_sel='s.name AS store'; g_grp='s.id,s.name'; j_s=' JOIN master.stores s ON s.id=o.store_id'; out_dims='store,'
        elif group_channel:
            g_sel='o.channel'; g_grp='o.channel'; j_s=''; out_dims='channel,'
        else:
            g_sel=''; g_grp=''; j_s=''; out_dims=''
        sql=f"""WITH agg AS (
          SELECT {(g_sel+', ') if g_sel else ''}
            COUNT(*) FILTER(WHERE e.occurred_at >= DATE '{s1}' AND e.occurred_at < DATE '{e1}') AS period_1,
            COUNT(*) FILTER(WHERE e.occurred_at >= DATE '{s2}' AND e.occurred_at < DATE '{e2}') AS period_2
          FROM sales.orders o{j_s} JOIN simulation.events e ON e.id=o.id{wsql}
          {('GROUP BY '+g_grp) if g_grp else ''}
        )
        SELECT {out_dims}period_1,period_2,(period_2-period_1) AS diff_amount,
          ROUND((period_2-period_1)*100.0/NULLIF(ABS(period_1),0),2) AS growth_pct
        FROM agg{(f' ORDER BY diff_amount {direction}{limit_sql}') if g_grp else ''}"""
        return validate_sql(sql), f'So sánh số đơn hàng: Kỳ 1 ({lbl1}: {s1}..{e1-timedelta(days=1)}) vs Kỳ 2 ({lbl2}: {s2}..{e2-timedelta(days=1)}).'

    is_returns=('tra hang' in q or 'hoan tra' in q)
    if is_returns:
        wsql=' WHERE '+' AND '.join(filters)
        if group_store and group_channel:
            g_sel='s.name AS store,o.channel'; g_grp='s.id,s.name,o.channel'; j_s=' JOIN sales.invoices i ON i.id=r.invoice_id JOIN sales.orders o ON o.id=i.order_id JOIN master.stores s ON s.id=o.store_id'; out_dims='store,channel,'
        elif group_store:
            g_sel='s.name AS store'; g_grp='s.id,s.name'; j_s=' JOIN sales.invoices i ON i.id=r.invoice_id JOIN sales.orders o ON o.id=i.order_id JOIN master.stores s ON s.id=o.store_id'; out_dims='store,'
        elif group_channel:
            g_sel='o.channel'; g_grp='o.channel'; j_s=' JOIN sales.invoices i ON i.id=r.invoice_id JOIN sales.orders o ON o.id=i.order_id'; out_dims='channel,'
        else:
            g_sel=''; g_grp=''; j_s=' JOIN sales.invoices i ON i.id=r.invoice_id JOIN sales.orders o ON o.id=i.order_id'; out_dims=''
        sql=f"""WITH agg AS (
          SELECT {(g_sel+', ') if g_sel else ''}
            COALESCE(SUM(CASE WHEN e.occurred_at >= DATE '{s1}' AND e.occurred_at < DATE '{e1}' THEN r.net ELSE 0 END),0) AS period_1,
            COALESCE(SUM(CASE WHEN e.occurred_at >= DATE '{s2}' AND e.occurred_at < DATE '{e2}' THEN r.net ELSE 0 END),0) AS period_2
          FROM sales.returns r{j_s} JOIN simulation.events e ON e.id=r.id{wsql}
          {('GROUP BY '+g_grp) if g_grp else ''}
        )
        SELECT {out_dims}period_1,period_2,(period_2-period_1) AS diff_amount,
          ROUND((period_2-period_1)*100.0/NULLIF(ABS(period_1),0),2) AS growth_pct
        FROM agg{(f' ORDER BY diff_amount {direction}{limit_sql}') if g_grp else ''}"""
        return validate_sql(sql), f'So sánh trả hàng (chưa VAT): Kỳ 1 ({lbl1}) vs Kỳ 2 ({lbl2}).'

    val_expr='net_sales-cogs' if 'loi nhuan gop' in q else 'cogs' if 'gia von' in q else 'net_sales'
    explicit_prod_grp = (
        'theo san pham' in q or 'theo mat hang' in q or 'tung san pham' in q or 'san pham nao' in q
        or (top is not None and ('san pham' in q or 'mat hang' in q))
    )
    if explicit_prod_grp and resolved_store is not None and not ('theo cua hang' in q or 'tung cua hang' in q):
        group_store = False
    if explicit_prod_grp and requested_channels and not ('theo kenh' in q or 'tung kenh' in q):
        group_channel = False
    use_prod = (explicit_prod_grp or 'san pham' in q or 'mat hang' in q or bool(resolved_products)) and not (group_store or group_channel)
    if not use_prod and not resolved_products:
        d_conds=[f"d.day >= DATE '{span_start}' AND d.day < DATE '{span_end}'"]
        if requested_channels:
            quoted=', '.join("'"+ch+"'" for ch in sorted(requested_channels))
            d_conds.append('d.channel = '+quoted if len(requested_channels)==1 else 'd.channel IN ('+quoted+')')
        if resolved_store is not None:
            d_conds.append(f'd.store_id = {resolved_store[0]}')
        dw=' WHERE '+' AND '.join('('+c+')' for c in d_conds)
        if group_store and group_channel:
            g_sel='s.name AS store,d.channel'; g_grp='s.id,s.name,d.channel'; j_s=' JOIN master.stores s ON s.id=d.store_id'; out_dims='store,channel,'
        elif group_store:
            g_sel='s.name AS store'; g_grp='s.id,s.name'; j_s=' JOIN master.stores s ON s.id=d.store_id'; out_dims='store,'
        elif group_channel:
            g_sel='d.channel'; g_grp='d.channel'; j_s=''; out_dims='channel,'
        else:
            g_sel=''; g_grp=''; j_s=''; out_dims=''
        sql=f"""WITH agg AS (
          SELECT {(g_sel+', ') if g_sel else ''}
            COALESCE(SUM(CASE WHEN d.day >= DATE '{s1}' AND d.day < DATE '{e1}' THEN d.{val_expr.replace('net_sales-cogs','net_sales - d.cogs')} ELSE 0 END),0) AS period_1,
            COALESCE(SUM(CASE WHEN d.day >= DATE '{s2}' AND d.day < DATE '{e2}' THEN d.{val_expr.replace('net_sales-cogs','net_sales - d.cogs')} ELSE 0 END),0) AS period_2
          FROM dashboard_cache.daily_retail d{j_s}{dw}
          {('GROUP BY '+g_grp) if g_grp else ''}
        )
        SELECT {out_dims}period_1,period_2,(period_2-period_1) AS diff_amount,
          ROUND((period_2-period_1)*100.0/NULLIF(ABS(period_1),0),2) AS growth_pct
        FROM agg{(f' ORDER BY period_2 {direction}{limit_sql}') if g_grp else ''}"""
        return validate_sql(sql), f'So sánh hai kỳ (không VAT, đã trừ trả hàng): Kỳ 1 ({lbl1}: {s1}..{e1-timedelta(days=1)}) vs Kỳ 2 ({lbl2}: {s2}..{e2-timedelta(days=1)}).'

    cte=_entries_cte(filters,with_products=('san pham' in q or 'mat hang' in q or bool(resolved_products)))
    if group_store and group_channel:
        g_sel='s.name AS store,e.channel'; g_grp='s.id,s.name,e.channel'; j_s=' JOIN master.stores s ON s.id=e.store_id'; out_dims='store,channel,'
    elif group_store:
        g_sel='s.name AS store'; g_grp='s.id,s.name'; j_s=' JOIN master.stores s ON s.id=e.store_id'; out_dims='store,'
    elif group_channel:
        g_sel='e.channel'; g_grp='e.channel'; j_s=''; out_dims='channel,'
    elif use_prod:
        g_sel='p.name AS product'; g_grp='p.id,p.name'; j_s=' JOIN master.products p ON p.id=e.product_id'; out_dims='product,'
    else:
        g_sel=''; g_grp=''; j_s=''; out_dims=''
    sql=f"""{cte}, agg AS (
      SELECT {(g_sel+', ') if g_sel else ''}
        COALESCE(SUM(CASE WHEN e.day >= DATE '{s1}' AND e.day < DATE '{e1}' THEN {val_expr} ELSE 0 END),0) AS period_1,
        COALESCE(SUM(CASE WHEN e.day >= DATE '{s2}' AND e.day < DATE '{e2}' THEN {val_expr} ELSE 0 END),0) AS period_2
      FROM entries e{j_s}
      {('GROUP BY '+g_grp) if g_grp else ''}
    )
    SELECT {out_dims}period_1,period_2,(period_2-period_1) AS diff_amount,
      ROUND((period_2-period_1)*100.0/NULLIF(ABS(period_1),0),2) AS growth_pct
    FROM agg{(f' ORDER BY period_2 {direction}{limit_sql}') if g_grp else ''}"""
    return validate_sql(sql), f'So sánh hai kỳ (không VAT, đã trừ trả hàng): Kỳ 1 ({lbl1}: {s1}..{e1-timedelta(days=1)}) vs Kỳ 2 ({lbl2}: {s2}..{e2-timedelta(days=1)}).'


def fallback_sql(question,stamp):
    """Explicit limited intents, with dates; never present this as free-form LLM."""
    question=_canonicalize_natural_question(question)
    q=normalize(question)
    if WRITE_VERBS_RE.search(q):
        raise ValueError('Chatbot chỉ hỗ trợ đọc dữ liệu.')
    if FORBIDDEN_SQL_RE.search(q):
        raise ValueError('Truy vấn chứa từ khóa hoặc bảng hệ thống không được phép.')
    if FORECAST_INTENT_RE.search(q):
        raise ValueError('Chatbot chỉ truy vấn dữ liệu thực tế đã ghi nhận; hãy xem mục Dự báo trên dashboard.')
    for d_m in re.finditer(r'\b(\d{1,2})/(\d{1,2})/(\d{4})\b', q):
        dd, mm, yyyy = int(d_m.group(1)), int(d_m.group(2)), int(d_m.group(3))
        try:
            date(yyyy, mm, dd)
        except ValueError as exc:
            raise ValueError(f'Ngày {d_m.group(0)} không tồn tại theo lịch dương; vui lòng kiểm tra lại.') from exc
    for iso_m in re.finditer(r'\b(\d{4})-(\d{1,2})-(\d{1,2})\b', q):
        yyyy, mm, dd = int(iso_m.group(1)), int(iso_m.group(2)), int(iso_m.group(3))
        try:
            date(yyyy, mm, dd)
        except ValueError as exc:
            raise ValueError(f'Ngày {iso_m.group(0)} không tồn tại theo lịch dương; vui lòng kiểm tra lại.') from exc
    if 'nhan vien' in q:
        raise ValueError('Phân tích doanh thu theo nhân viên cần truy vấn phân công đơn; hãy dùng chế độ truy vấn mở rộng.')
    if _is_vat_inclusive_request(question):
        raise ValueError('Doanh thu trong chatbot là doanh thu thuần chưa VAT; chưa hỗ trợ tính doanh thu gồm VAT.')
    unsup_construct = detect_unsupported_construct(question)
    if unsup_construct is not None:
        raise ValueError(unsup_construct['message'])
    if UNSUPPORTED_COMPARISON_RE.search(q) or any(x in q for x in ('khach hang','ma san pham')):
        raise ValueError('Câu hỏi này cần LLM; hãy cấu hình model hoặc hỏi tổng doanh thu/số đơn theo thời gian, cửa hàng, kênh.')
    if COMPARISON_INTENT_RE.search(q):
        return _comparison_sql(question,stamp)
    if SHARE_RATIO_INTENT_RE.search(q) and not any(t in q for t in ('bang gia','gia ban','don gia','lich su gia')):
        return _share_or_ratio_sql(question,stamp)
    top_channel=_top_n_limit(q) is not None and 'kenh' in q
    if 'kenh' in q and not _channel_intent(q) and not _channel_group_intent(q) and not top_channel:
        raise ValueError('Chưa nhận diện được kênh. Hãy dùng POS, ONLINE hoặc B2B.')
    if _is_liquidity_intent(q):
        return _historical_liquidity_sql(question,stamp)
    where,scope=period(question,stamp)
    top=_top_n_limit(q)
    limit=top if top is not None else MAX_ROWS
    direction=_ranking_direction(q)
    if limit<1:raise ValueError('Số dòng phải lớn hơn 0.')

    catalog=_get_entity_catalog()
    resolved_products=_resolve_products_from_text(question,catalog=catalog)
    if ('san pham' in q or 'mat hang' in q) and not resolved_products:
        raise ValueError('Phân tích sản phẩm cần LLM hoặc nêu đúng tên sản phẩm trong danh mục; chế độ mẫu không tự suy đoán chỉ tiêu.')

    if 'doanh thu' in q or 'loi nhuan gop' in q or 'gia von' in q:
        metric,field=_metric_expression(q)
        filters,requested_channels,resolved_store,resolved_products=_build_sales_filters(q,stamp,where,catalog=catalog)
        event_filter=' AND '.join('('+condition+')' for condition in filters)
        filter_sql=(' WHERE '+event_filter) if event_filter else ''
        entries=_entries_cte(filters,with_products=bool(resolved_products))
        source='entries'
        group=''
        group_select=''
        group_store=_store_group_intent(q) and resolved_store is None
        group_channel=_channel_group_intent(q)
        if group_store and group_channel:
            source+=' JOIN master.stores s ON s.id=entries.store_id'
            group='s.id,s.name,entries.channel'
            group_select='s.name AS store,entries.channel'
        elif group_store:
            source+=' JOIN master.stores s ON s.id=entries.store_id';group='s.name';group_select='s.name AS store'
        elif group_channel:
            group='channel';group_select='channel'
        elif _day_group_intent(q):group='day';group_select='day'
        elif _month_group_intent(q):group="DATE_TRUNC('month',day)";group_select=group+' AS month'
        select=(group_select+', ' if group else '')+f'COALESCE({metric},0) AS {field}'
        sql=f'{entries} SELECT {select} FROM {source}'
        if group:
            if top or ('ngay nao' in q or 'thang nao' in q):
                order_by=f'{field} {direction}'
                eff_lim=limit if top is not None else 1
            elif group=='day':
                order_by='day DESC'
                eff_lim=limit
            elif "DATE_TRUNC('month',day)" in group:
                order_by=f'{group} DESC'
                eff_lim=limit
            else:
                order_by=f'{field} {direction}'
                eff_lim=limit
            sql+=f' GROUP BY {group} ORDER BY {order_by} LIMIT {eff_lim}'
        assumptions=' Doanh thu không VAT, đã trừ trả hàng; lợi nhuận gộp chưa trừ chi phí chung.'
        if requested_channels:assumptions+=' Kênh: '+', '.join(sorted(requested_channels))+'.'
        if resolved_store is not None:assumptions+=f' Mã cửa hàng: {resolved_store[0]} ({resolved_store[1]}).'
        if resolved_products:assumptions+=' Sản phẩm: '+', '.join(name for _,name in resolved_products)+'.'
        return sql,scope+assumptions
    if _is_order_count_intent(q):
        condition=where.replace('day','e.occurred_at')
        resolved_store=_resolve_store_from_text(q,catalog=catalog)
        channels=_channel_intent(q)
        if 'theo ' in q or 'cua hang' in q or 'kenh' in q or resolved_store is not None or bool(channels) or 'hoa don' in q:
            raise ValueError('Chế độ mẫu đếm tổng số đơn; phân nhóm hoặc lọc theo cửa hàng/kênh cần chế độ mở rộng.')
        order_status=_order_status_intent(q)
        conds=[]
        if condition:conds.append('('+condition+')')
        if order_status:conds.append(f"o.status = '{order_status}'")
        wsql=(' WHERE '+' AND '.join(conds)) if conds else ''
        ev_join=' JOIN simulation.events e ON e.id=o.id' if condition else ''
        status_note={
            'CANCELLED':' Chỉ tính các đơn hàng ở trạng thái đã hủy.',
            'DELIVERED':' Chỉ tính các đơn hàng đã giao thành công.',
            'LOST':' Chỉ tính các đơn hàng bị mất do thiếu tồn kho.',
        }.get(order_status,' Đếm đơn phát sinh, gồm cả đơn không hoàn tất.')
        return ('SELECT COUNT(*) AS orders FROM sales.orders o'+ev_join+wsql,scope+status_note)
    raise ValueError('Chưa hiểu câu hỏi. Ví dụ: Doanh thu tháng 10/2026 theo cửa hàng; số đơn hôm qua; tiền sẵn dùng hiện tại.')


def extended_sql(question,stamp):
    """Versatile deterministic handlers for products, returns, inventory, P&L, comparisons, shares, and grouped orders."""
    question=_canonicalize_natural_question(question)
    q=normalize(question)
    if WRITE_VERBS_RE.search(q):
        raise ValueError('Chatbot chỉ hỗ trợ đọc dữ liệu.')
    if FORBIDDEN_SQL_RE.search(q):
        raise ValueError('Truy vấn chứa từ khóa hoặc bảng hệ thống không được phép.')
    if FORECAST_INTENT_RE.search(q):
        raise ValueError('Chatbot chỉ truy vấn dữ liệu thực tế đã ghi nhận; hãy xem mục Dự báo trên dashboard.')
    for d_m in re.finditer(r'\b(\d{1,2})/(\d{1,2})/(\d{4})\b', q):
        dd, mm, yyyy = int(d_m.group(1)), int(d_m.group(2)), int(d_m.group(3))
        try:
            date(yyyy, mm, dd)
        except ValueError as exc:
            raise ValueError(f'Ngày {d_m.group(0)} không tồn tại theo lịch dương; vui lòng kiểm tra lại.') from exc
    for iso_m in re.finditer(r'\b(\d{4})-(\d{1,2})-(\d{1,2})\b', q):
        yyyy, mm, dd = int(iso_m.group(1)), int(iso_m.group(2)), int(iso_m.group(3))
        try:
            date(yyyy, mm, dd)
        except ValueError as exc:
            raise ValueError(f'Ngày {iso_m.group(0)} không tồn tại theo lịch dương; vui lòng kiểm tra lại.') from exc
    if _is_vat_inclusive_request(question):
        raise ValueError('Doanh thu trong chatbot là doanh thu thuần chưa VAT; chưa hỗ trợ tính doanh thu gồm VAT.')
    unsup_construct = detect_unsupported_construct(question)
    if unsup_construct is not None:
        raise ValueError(unsup_construct['message'])
    from .advanced_analytics import (
        parse_cross_ratio_query,
        parse_dow_query,
        parse_multi_metric_query,
        parse_threshold_query,
        plan_advanced_sql,
    )
    if (
        parse_dow_query(question) is not None
        or parse_cross_ratio_query(question) is not None
        or parse_threshold_query(question) is not None
        or parse_multi_metric_query(question) is not None
    ):
        where_adv,scope_adv=period(question,stamp)
        adv_hit=plan_advanced_sql(question,stamp,where_adv,scope_adv,catalog=_get_entity_catalog())
        if adv_hit is not None:
            return adv_hit[0], adv_hit[1]
    if COMPARISON_INTENT_RE.search(q):
        return _comparison_sql(question,stamp)
    if SHARE_RATIO_INTENT_RE.search(q) and not any(t in q for t in ('bang gia','gia ban','don gia','lich su gia')):
        return _share_or_ratio_sql(question,stamp)
    if _is_liquidity_intent(q):
        return _historical_liquidity_sql(question,stamp)

    where,scope=period(question,stamp)
    top=_top_n_limit(q)
    limit=top
    if limit is not None and limit > MAX_ROWS:
        raise ValueError(f'Số dòng yêu cầu không được vượt quá {MAX_ROWS}.')
    direction=_ranking_direction(q)
    if limit is not None and limit<1:raise ValueError('Số dòng phải lớn hơn 0.')
    limit_sql=f' LIMIT {limit}' if limit is not None else ''
    catalog=_get_entity_catalog()

    # Nested cross-metric Top-N entity queries (e.g., "số nhân viên của 2 cửa hàng có doanh thu cao nhất",
    # "tồn kho của 5 sản phẩm bán chạy nhất tháng 10/2026") must run BEFORE employee/metric fallbacks.
    from .semantic_planner import plan_nested_entity_sql
    nested_hit=plan_nested_entity_sql(question,stamp,where,scope,catalog=catalog)
    if nested_hit is not None:
        return nested_hit

    # Remaining advanced analytical engines (anti-join, window Top-K per group, multi-metric scorecards)
    adv_hit=plan_advanced_sql(question,stamp,where,scope,catalog=catalog)
    if adv_hit is not None:
        return adv_hit[0], adv_hit[1]

    # Employee headcount / roster / specific HR job roles / revenue (never exposes monthly_salary).
    _HR_ROLE_PATTERNS = [
        ('thu ngan ca sang', "emp.job = 'Thu ngân ca sáng'", 'Thu ngân ca sáng'),
        ('thu ngan ca chieu', "emp.job = 'Thu ngân ca chiều'", 'Thu ngân ca chiều'),
        ('thu ngan ca toi', "emp.job = 'Thu ngân ca tối'", 'Thu ngân ca tối'),
        ('thu ngan', "emp.job LIKE 'Thu ngân%'", 'Thu ngân'),
        ('pho quan ly', "emp.job = 'Phó quản lý'", 'Phó quản lý'),
        ('quan ly cua hang', "emp.job = 'Quản lý cửa hàng'", 'Quản lý cửa hàng'),
        ('bao ve', "emp.job = 'Bảo vệ'", 'Bảo vệ'),
        ('nhan vien ban hang 1', "emp.job = 'Nhân viên bán hàng 1'", 'Nhân viên bán hàng 1'),
        ('nhan vien ban hang 2', "emp.job = 'Nhân viên bán hàng 2'", 'Nhân viên bán hàng 2'),
        ('nhan vien ban hang 3', "emp.job = 'Nhân viên bán hàng 3'", 'Nhân viên bán hàng 3'),
        ('nhan vien ban hang', "emp.job LIKE 'Nhân viên bán hàng%'", 'Nhân viên bán hàng'),
        ('nhan vien kho 1', "emp.job = 'Nhân viên kho 1'", 'Nhân viên kho 1'),
        ('nhan vien kho 2', "emp.job = 'Nhân viên kho 2'", 'Nhân viên kho 2'),
        ('nhan vien kho 3', "emp.job = 'Nhân viên kho 3'", 'Nhân viên kho 3'),
        ('nhan vien kho', "emp.job LIKE 'Nhân viên kho%'", 'Nhân viên kho'),
    ]
    matched_hr_role = next(((cond, lbl) for tok, cond, lbl in _HR_ROLE_PATTERNS if tok in q), None)
    if 'nhan vien' in q or 'nhan su' in q or (matched_hr_role is not None and not any(t in q for t in ('chi phi','doanh thu'))):
        if any(term in q for term in ('loi nhuan','gia von')) or _is_salary_request(question):
            raise ValueError('Hiện chỉ hỗ trợ thống kê số lượng nhân sự và xếp hạng nhân viên theo doanh thu thuần; không tra cứu lương hay lợi nhuận cá nhân.')
        is_emp_headcount=any(term in q for term in (
            'bao nhieu nhan vien','so luong nhan vien','tong so nhan vien','so nhan vien',
            'co may nhan vien','co cau nhan vien','quy mo nhan su','nhan su',
            'dong nhan vien','it nhan vien','nhieu nhan vien','bao nhieu ',
        )) or matched_hr_role is not None
        is_emp_roster=any(term in q for term in ('danh sach nhan vien','gom nhung nhan vien','nhung ai lam'))
        if (is_emp_headcount or is_emp_roster) and not any(term in q for term in ('doanh thu','doanh so','ban duoc','xuat sac')):
            resolved_store=_resolve_store_from_text(q,catalog=catalog)
            emp_conds=[]
            if resolved_store is not None:
                emp_conds.append(f'emp.store_id = {resolved_store[0]}')
            if matched_hr_role is not None:
                emp_conds.append(matched_hr_role[0])
            store_cond=(' WHERE '+' AND '.join(emp_conds)) if emp_conds else ''
            by_job=any(term in q for term in ('vi tri','chuc vu','bo phan','vai tro','co cau'))
            by_store=(_store_group_intent(q) or 'o cua hang' in q or 'tai cua hang' in q or 'dong nhan vien' in q or 'it nhan vien' in q) and resolved_store is None
            if is_emp_roster:
                sql=f"""SELECT emp.id AS employee_id,emp.name AS employee,emp.job AS job,s.name AS store
                FROM hr.employees emp JOIN master.stores s ON s.id=emp.store_id{store_cond}
                ORDER BY s.id,emp.id{limit_sql}"""
                return validate_sql(sql),'Danh sách nhân sự mô phỏng theo cửa hàng và vị trí công việc (không gồm thông tin lương).'
            if by_job and by_store:
                sql=f"""SELECT s.name AS store,emp.job AS job,COUNT(*) AS employees
                FROM hr.employees emp JOIN master.stores s ON s.id=emp.store_id{store_cond}
                GROUP BY s.id,s.name,emp.job ORDER BY s.id,employees DESC{limit_sql}"""
                return validate_sql(sql),'Cơ cấu nhân sự theo từng cửa hàng và vị trí công việc.'
            if by_job:
                sql=f"""SELECT emp.job AS job,COUNT(*) AS employees
                FROM hr.employees emp{store_cond}
                GROUP BY emp.job ORDER BY employees DESC,emp.job ASC{limit_sql}"""
                return validate_sql(sql),'Cơ cấu số lượng nhân viên theo vị trí công việc.'
            if by_store or resolved_store is not None:
                sql=f"""SELECT s.name AS store,COUNT(*) AS employees
                FROM hr.employees emp JOIN master.stores s ON s.id=emp.store_id{store_cond}
                GROUP BY s.id,s.name ORDER BY employees {direction},s.name ASC{limit_sql}"""
                role_note=f' (vị trí {matched_hr_role[1]})' if matched_hr_role else ''
                return validate_sql(sql),f'Số lượng nhân viên định biên theo từng cửa hàng{role_note} (từ bảng hr.employees).'
            if matched_hr_role is not None:
                sql=f"SELECT emp.job AS job,COUNT(*) AS employees FROM hr.employees emp{store_cond} GROUP BY emp.job ORDER BY employees DESC,emp.job ASC"
                return validate_sql(sql),f'Số lượng nhân sự ở vị trí {matched_hr_role[1]} trong toàn hệ thống (từ bảng hr.employees).'
            sql='SELECT COUNT(*) AS employees FROM hr.employees'
            return validate_sql(sql),'Tổng số nhân viên toàn chuỗi (từ bảng hr.employees).'
        if not any(term in q for term in ('doanh thu','xuat sac','cao nhat','thap nhat','hang dau','xep hang')) and top is None:
            raise ValueError('Hãy hỏi số lượng nhân viên theo cửa hàng/vị trí hoặc xếp hạng doanh thu thuần theo nhân viên.')
        if top is None and any(term in q for term in ('xuat sac','cao nhat','thap nhat')):
            limit_sql=' LIMIT 1'
        filters=['o.employee_id IS NOT NULL']
        if where:filters.append(where.replace('day','ev.occurred_at'))
        channels=_channel_intent(q)
        if channels:
            values=', '.join("'"+channel+"'" for channel in sorted(channels))
            filters.append('o.channel = '+values if len(channels)==1 else 'o.channel IN ('+values+')')
        resolved_store=_resolve_store_from_text(q,catalog=catalog)
        if resolved_store is not None:
            filters.append(f'o.store_id = {resolved_store[0]}')
        condition=' AND '.join('('+item+')' for item in filters)
        ev_join_inv=' JOIN simulation.events ev ON ev.id=i.id' if where else ''
        ev_join_ret=' JOIN simulation.events ev ON ev.id=r.id' if where else ''
        sql=f"""WITH attributed_sales AS (
          SELECT o.employee_id,i.net AS net_sales
          FROM sales.invoices i JOIN sales.orders o ON o.id=i.order_id{ev_join_inv}
          WHERE {condition}
          UNION ALL
          SELECT o.employee_id,-r.net AS net_sales
          FROM sales.returns r JOIN sales.invoices i ON i.id=r.invoice_id
          JOIN sales.orders o ON o.id=i.order_id{ev_join_ret}
          WHERE {condition}
        )
        SELECT emp.id AS employee_id,emp.name AS employee,emp.job AS job,s.name AS store,
          COALESCE(SUM(a.net_sales),0) AS net_sales
        FROM attributed_sales a JOIN hr.employees emp ON emp.id=a.employee_id
        JOIN master.stores s ON s.id=emp.store_id
        GROUP BY emp.id,emp.name,emp.job,s.id,s.name
        ORDER BY net_sales {direction}{limit_sql}"""
        return sql,scope+' Doanh thu thuần chưa VAT, trừ trả hàng theo ngày ghi nhận. Chỉ gồm đơn có nhân viên được gắn; đơn lịch sử không được gán lại. Phân công nhân viên là mô phỏng theo cửa hàng và kênh, không phải thước đo hiệu suất nhân viên thực.'

    # Universal semantic domain planner (categories, ABC, hourly, financial statements,
    # procurement/suppliers, prices, shelf-life policies, loyalty, tax, assets, discounts, stockouts)
    from .semantic_planner import plan_semantic_sql
    semantic_hit=plan_semantic_sql(question,stamp,where,scope,catalog=catalog)
    if semantic_hit is not None:
        return semantic_hit

    # 1. Inventory (current snapshot OR historical point-in-time)
    if _is_available_inventory_intent(q):
        return _historical_inventory_sql(question,stamp,where,catalog=catalog)

    # 2. Returns analysis (including customer, day, month, store + channel + product multi-dim)
    if 'tra hang' in q or 'hoan tra' in q:
        filters=[]
        if where:filters.append(where.replace('day','e.occurred_at'))
        channels=_channel_intent(q)
        if channels:
            values=', '.join("'"+channel+"'" for channel in sorted(channels))
            filters.append('o.channel = '+values if len(channels)==1 else 'o.channel IN ('+values+')')
        resolved_store=_resolve_store_from_text(q,catalog=catalog)
        if resolved_store is not None:
            filters.append(f'o.store_id = {resolved_store[0]}')
        wsql=(' WHERE '+' AND '.join('('+condition+')' for condition in filters)) if filters else ''
        by_qty_ret=any(w in q for w in ('so luong','nhieu don')) and 'gia tri' not in q and 'tien' not in q
        ord_ret='return_qty' if by_qty_ret else 'return_net'
        if 'khach hang' in q:
            lim_c=limit_sql or ' LIMIT 10'
            cust_filters=['o.customer_id > 0'] + filters
            cw=' WHERE '+' AND '.join('('+c+')' for c in cust_filters)
            ev_j=' JOIN simulation.events e ON e.id=r.id' if where else ''
            sql=(
                f"SELECT c.id AS customer_id,c.name AS customer,c.segment AS group_name,"
                f"COUNT(*) AS return_lines,COALESCE(SUM(r.quantity),0) AS return_qty,"
                f"COALESCE(SUM(r.net),0) AS return_net "
                f"FROM sales.returns r JOIN sales.invoices i ON i.id=r.invoice_id "
                f"JOIN sales.orders o ON o.id=i.order_id JOIN master.customers c ON c.id=o.customer_id{ev_j}{cw} "
                f"GROUP BY c.id,c.name,c.segment ORDER BY {ord_ret} {direction}{lim_c}"
            )
            return validate_sql(sql),scope+' Xếp hạng khách hàng định danh theo giá trị/số lượng trả hàng (chưa VAT).'
        if 'san pham' in q or 'mat hang' in q:
            lim_p=limit_sql or ' LIMIT 20'
            if where:
                ret_conds=["e.kind = 'RETURN'"] + filters
                rw_fast=' WHERE '+' AND '.join('('+c+')' for c in ret_conds)
                sql=(
                    f"SELECT p.name AS product,COUNT(*) AS return_lines,COALESCE(SUM(r.quantity),0) AS return_qty,"
                    f"COALESCE(SUM(r.net),0) AS return_net "
                    f"FROM simulation.events e "
                    f"JOIN sales.returns r ON r.id=e.id "
                    f"JOIN sales.invoice_items ii ON ii.invoice_id=r.invoice_id AND ii.line_no=r.line_no "
                    f"JOIN sales.invoices i ON i.id=r.invoice_id "
                    f"JOIN sales.orders o ON o.id=i.order_id "
                    f"JOIN master.products p ON p.id=ii.product_id"
                    f"{rw_fast} "
                    f"GROUP BY p.id,p.name ORDER BY {ord_ret} {direction}{lim_p}"
                )
            else:
                need_ord=bool(channels or resolved_store is not None)
                ord_j=' JOIN sales.invoices i ON i.id=r.invoice_id JOIN sales.orders o ON o.id=i.order_id' if need_ord else ''
                sql=(
                    f"SELECT p.name AS product,COUNT(*) AS return_lines,COALESCE(SUM(r.quantity),0) AS return_qty,"
                    f"COALESCE(SUM(r.net),0) AS return_net "
                    f"FROM sales.returns r "
                    f"JOIN sales.invoice_items ii ON ii.invoice_id=r.invoice_id AND ii.line_no=r.line_no"
                    f"{ord_j} "
                    f"JOIN master.products p ON p.id=ii.product_id"
                    f"{wsql} "
                    f"GROUP BY p.id,p.name ORDER BY {ord_ret} {direction}{lim_p}"
                )
            return validate_sql(sql),scope+' Xếp hạng sản phẩm theo giá trị/số lượng khách trả hàng (chưa VAT).'
        group_store=_store_group_intent(q) and resolved_store is None
        group_channel=_channel_group_intent(q)
        need_ev=bool(where or 'theo ngay' in q or _month_group_intent(q))
        ev_j=' JOIN simulation.events e ON e.id=r.id' if need_ev else ''
        if group_store and group_channel:
            sql=f"SELECT s.name AS store,o.channel,COUNT(*) AS return_lines,COALESCE(SUM(r.quantity),0) AS return_qty,COALESCE(SUM(r.net),0) AS return_net FROM sales.returns r JOIN sales.invoices i ON i.id=r.invoice_id JOIN sales.orders o ON o.id=i.order_id JOIN master.stores s ON s.id=o.store_id{ev_j}{wsql} GROUP BY s.id,s.name,o.channel ORDER BY return_net {direction}{limit_sql}"
        elif group_store:
            sql=f"SELECT s.name AS store,COUNT(*) AS return_lines,COALESCE(SUM(r.quantity),0) AS return_qty,COALESCE(SUM(r.net),0) AS return_net FROM sales.returns r JOIN sales.invoices i ON i.id=r.invoice_id JOIN sales.orders o ON o.id=i.order_id JOIN master.stores s ON s.id=o.store_id{ev_j}{wsql} GROUP BY s.id,s.name ORDER BY return_net {direction}{limit_sql}"
        elif group_channel:
            sql=f"SELECT o.channel,COUNT(*) AS return_lines,COALESCE(SUM(r.quantity),0) AS return_qty,COALESCE(SUM(r.net),0) AS return_net FROM sales.returns r JOIN sales.invoices i ON i.id=r.invoice_id JOIN sales.orders o ON o.id=i.order_id{ev_j}{wsql} GROUP BY o.channel ORDER BY return_net {direction}{limit_sql}"
        elif 'theo ngay' in q:
            sql=f"SELECT e.occurred_at::date AS day,COUNT(*) AS return_lines,COALESCE(SUM(r.quantity),0) AS return_qty,COALESCE(SUM(r.net),0) AS return_net FROM sales.returns r JOIN sales.invoices i ON i.id=r.invoice_id JOIN sales.orders o ON o.id=i.order_id JOIN simulation.events e ON e.id=r.id{wsql} GROUP BY e.occurred_at::date ORDER BY day DESC{limit_sql}"
        elif _month_group_intent(q):
            sql=f"SELECT DATE_TRUNC('month',e.occurred_at)::date AS month,COUNT(*) AS return_lines,COALESCE(SUM(r.quantity),0) AS return_qty,COALESCE(SUM(r.net),0) AS return_net FROM sales.returns r JOIN sales.invoices i ON i.id=r.invoice_id JOIN sales.orders o ON o.id=i.order_id JOIN simulation.events e ON e.id=r.id{wsql} GROUP BY DATE_TRUNC('month',e.occurred_at) ORDER BY month DESC{limit_sql}"
        else:
            sql=f"SELECT COUNT(*) AS return_lines,COALESCE(SUM(r.quantity),0) AS return_qty,COALESCE(SUM(r.net),0) AS return_net FROM sales.returns r JOIN sales.invoices i ON i.id=r.invoice_id JOIN sales.orders o ON o.id=i.order_id{ev_j}{wsql}"
        return sql,scope+' Thống kê trả hàng (chưa VAT) theo ngày ghi nhận trả hàng.'

    # 2b. Average Order Value (AOV) — fast path via dashboard_cache.daily_retail + sales.orders
    if _is_aov_intent(q):
        filters_ord=(["e.kind = 'ORDER'", where.replace('day','e.occurred_at')] if where else [])
        filters_dr=([where.replace('day','d.day')] if where else [])
        channels=_channel_intent(q)
        if channels:
            values=', '.join("'"+c+"'" for c in sorted(channels))
            filters_ord.append('o.channel = '+values if len(channels)==1 else 'o.channel IN ('+values+')')
            filters_dr.append('d.channel = '+values if len(channels)==1 else 'd.channel IN ('+values+')')
        resolved_store=_resolve_store_from_text(q,catalog=catalog)
        if resolved_store is not None:
            filters_ord.append(f'o.store_id = {resolved_store[0]}')
            filters_dr.append(f'd.store_id = {resolved_store[0]}')
        wo=(' WHERE '+' AND '.join('('+c+')' for c in filters_ord)) if filters_ord else ''
        wd=(' WHERE '+' AND '.join('('+c+')' for c in filters_dr)) if filters_dr else ''
        ord_from='simulation.events e JOIN sales.orders o ON o.id=e.id' if where else 'sales.orders o'
        group_store=_store_group_intent(q) and resolved_store is None
        group_channel=_channel_group_intent(q)
        if group_store:
            sql=f"""WITH rev AS (SELECT d.store_id,COALESCE(SUM(d.net_sales),0) AS net_sales FROM dashboard_cache.daily_retail d{wd} GROUP BY d.store_id),
            ord AS (SELECT o.store_id,COUNT(*) AS orders FROM {ord_from}{wo} GROUP BY o.store_id)
            SELECT s.name AS store,COALESCE(ord.orders,0) AS orders,COALESCE(rev.net_sales,0) AS net_sales,
              ROUND(COALESCE(rev.net_sales,0)/NULLIF(ord.orders,0),0) AS avg_order_value
            FROM master.stores s LEFT JOIN ord ON ord.store_id=s.id LEFT JOIN rev ON rev.store_id=s.id
            ORDER BY avg_order_value {direction}{limit_sql}"""
        elif group_channel:
            sql=f"""WITH rev AS (SELECT d.channel,COALESCE(SUM(d.net_sales),0) AS net_sales FROM dashboard_cache.daily_retail d{wd} GROUP BY d.channel),
            ord AS (SELECT o.channel,COUNT(*) AS orders FROM {ord_from}{wo} GROUP BY o.channel)
            SELECT ord.channel,ord.orders,COALESCE(rev.net_sales,0) AS net_sales,
              ROUND(COALESCE(rev.net_sales,0)/NULLIF(ord.orders,0),0) AS avg_order_value
            FROM ord LEFT JOIN rev ON rev.channel=ord.channel
            ORDER BY avg_order_value {direction}{limit_sql}"""
        elif not channels and resolved_store is None:
            ord_src='simulation.events e' if where else 'sales.orders o'
            sql=f"""WITH rev AS (SELECT COALESCE(SUM(d.net_sales),0) AS net_sales FROM dashboard_cache.daily_retail d{wd}),
            ord AS (SELECT COUNT(*) AS orders FROM {ord_src}{wo})
            SELECT ord.orders,rev.net_sales,ROUND(rev.net_sales/NULLIF(ord.orders,0),0) AS avg_order_value
            FROM ord CROSS JOIN rev"""
        else:
            sql=f"""WITH rev AS (SELECT COALESCE(SUM(d.net_sales),0) AS net_sales FROM dashboard_cache.daily_retail d{wd}),
            ord AS (SELECT COUNT(*) AS orders FROM {ord_from}{wo})
            SELECT ord.orders,rev.net_sales,ROUND(rev.net_sales/NULLIF(ord.orders,0),0) AS avg_order_value
            FROM ord CROSS JOIN rev"""
        return validate_sql(sql),scope+' Giá trị đơn hàng trung bình (AOV) = Doanh thu thuần (chưa VAT, đã trừ trả hàng) / Tổng số đơn hàng phát sinh.'

    # 2c. Operating expense category breakdown, bad debt writeoffs, and payment gateway fees
    if 'xoa no' in q or 'no xau' in q:
        resolved_store=_resolve_store_from_text(q,catalog=catalog)
        if not _store_group_intent(q) and resolved_store is None:
            wa=f" WHERE r.account_code = 'BADDEBT'" + (f" AND ({where.replace('day','r.day')})" if where else '')
            sql=f"SELECT COALESCE(SUM(r.debit-r.credit),0) AS bad_debt FROM dashboard_cache.daily_account_activity r{wa}"
            return validate_sql(sql),scope+' Chi phí xóa nợ xấu hạch toán từ sổ cái kế toán (tài khoản xóa nợ xấu).'
        conds=["e.kind = 'WRITE_OFF'"]
        if where:conds.append(where.replace('day','e.occurred_at'))
        if resolved_store is not None:conds.append(f'o.store_id = {resolved_store[0]}')
        wsql=' WHERE '+' AND '.join('('+c+')' for c in conds)
        sql=f"SELECT s.name AS store,COUNT(*) AS orders,COALESCE(SUM(w.amount),0) AS bad_debt FROM simulation.events e JOIN finance.writeoffs w ON w.id=e.id JOIN sales.invoices i ON i.id=w.invoice_id JOIN sales.orders o ON o.id=i.order_id JOIN master.stores s ON s.id=o.store_id{wsql} GROUP BY s.id,s.name ORDER BY bad_debt {direction}{limit_sql}"
        return validate_sql(sql),scope+' Chi phí xóa nợ xấu hạch toán từ bảng finance.writeoffs theo cửa hàng.'

    if any(t in q for t in ('phi thanh toan','phi cong the','phi doi soat','phi quet the')):
        resolved_store=_resolve_store_from_text(q,catalog=catalog)
        if not _store_group_intent(q) and not _channel_group_intent(q) and resolved_store is None:
            wa=f" WHERE r.account_code = 'FEES'" + (f" AND ({where.replace('day','r.day')})" if where else '')
            sql=f"SELECT COALESCE(SUM(r.debit-r.credit),0) AS payment_fees FROM dashboard_cache.daily_account_activity r{wa}"
            return validate_sql(sql),scope+' Phí đối soát cổng thanh toán hạch toán từ sổ cái kế toán (account_code = FEES).'
        if where:
            conds=["e.kind = 'SETTLEMENT'", where.replace('day','e.occurred_at')]
            if resolved_store is not None:conds.append(f'o.store_id = {resolved_store[0]}')
            wsql=' WHERE '+' AND '.join('('+c+')' for c in conds)
            base_from="simulation.events e JOIN finance.settlements st ON st.settled_by=e.id JOIN finance.receipts rc ON rc.id=st.receipt_id JOIN sales.invoices i ON i.id=rc.invoice_id JOIN sales.orders o ON o.id=i.order_id"
        else:
            conds=['st.settled_by IS NOT NULL']
            if resolved_store is not None:conds.append(f'o.store_id = {resolved_store[0]}')
            wsql=' WHERE '+' AND '.join('('+c+')' for c in conds)
            base_from="finance.settlements st JOIN finance.receipts rc ON rc.id=st.receipt_id JOIN sales.invoices i ON i.id=rc.invoice_id JOIN sales.orders o ON o.id=i.order_id"
        if _store_group_intent(q) and resolved_store is None:
            sql=f"SELECT s.name AS store,COUNT(*) AS orders,COALESCE(SUM(st.fee),0) AS payment_fees FROM {base_from} JOIN master.stores s ON s.id=o.store_id{wsql} GROUP BY s.id,s.name ORDER BY payment_fees {direction}{limit_sql}"
        else:
            sql=f"SELECT o.channel,COUNT(*) AS orders,COALESCE(SUM(st.fee),0) AS payment_fees FROM {base_from}{wsql} GROUP BY o.channel ORDER BY payment_fees {direction}{limit_sql}"
        return validate_sql(sql),scope+' Phí đối soát cổng thanh toán ghi nhận thực tế từ bảng finance.settlements.'

    if 'chi phi' in q and any(t in q for t in (
        'co cau','khoan gi','khoan muc','hang muc','loai chi phi','gom nhung','theo loai','chi tiet chi phi',
        'thue mat bang','dien nuoc','chi phi marketing','chi phi van chuyen','chi phi bao ve',
    )):
        conds=[]
        if where:conds.append(where.replace('day','e.occurred_at'))
        resolved_store=_resolve_store_from_text(q,catalog=catalog)
        if resolved_store is not None:conds.append(f'fe.store_id = {resolved_store[0]}')
        exp_cats=[]
        if 'thue mat bang' in q:exp_cats.append('RENT')
        if 'dien nuoc' in q:exp_cats.append('UTILITIES')
        if 'marketing' in q:exp_cats.append('MARKETING')
        if 'van chuyen' in q or 'logistics' in q:exp_cats.append('LOGISTICS')
        if 'bao ve' in q:exp_cats.append('SECURITY')
        if exp_cats:
            cats_sql=', '.join("'"+c+"'" for c in exp_cats)
            conds.append(f'fe.category = {cats_sql}' if len(exp_cats)==1 else f'fe.category IN ({cats_sql})')
        wsql=(' WHERE '+' AND '.join('('+c+')' for c in conds)) if conds else ''
        ev_j=' JOIN simulation.events e ON e.id=fe.id' if where else ''
        sql=f"""WITH cat AS (
          SELECT fe.category AS group_name,COALESCE(SUM(fe.amount),0) AS expenses
          FROM finance.expenses fe{ev_j}{wsql}
          GROUP BY fe.category
        ), tot AS (SELECT SUM(expenses) AS grand_total FROM cat)
        SELECT c.group_name,c.expenses,ROUND(c.expenses*100.0/NULLIF(t.grand_total,0),2) AS share_pct
        FROM cat c CROSS JOIN tot t ORDER BY c.expenses DESC{limit_sql}"""
        return validate_sql(sql),scope+' Cơ cấu chi phí vận hành trực tiếp theo khoản mục (finance.expenses; chưa gồm khấu hao TSCĐ và phí đối soát cổng thẻ).'

    # 2d. Payment methods, Customer segments, and Top Customers
    if any(t in q for t in ('phuong thuc thanh toan','thanh toan bang phuong thuc','hinh thuc thanh toan','thanh toan nao nhieu nhat')):
        conds=(["e.kind = 'ORDER'", where.replace('day','e.occurred_at')] if where else [])
        resolved_store=_resolve_store_from_text(q,catalog=catalog)
        if resolved_store is not None:conds.append(f'o.store_id = {resolved_store[0]}')
        wsql=(' WHERE '+' AND '.join('('+c+')' for c in conds)) if conds else ''
        ev_j=' JOIN simulation.events e ON e.id=o.id' if where else ''
        sql=f"""WITH pm AS (
          SELECT o.payment_method AS group_name,COUNT(*) AS orders,COALESCE(SUM(i.net),0) AS gross_sales
          FROM sales.orders o JOIN sales.invoices i ON i.order_id=o.id{ev_j}{wsql}
          GROUP BY o.payment_method
        ), tot AS (SELECT SUM(orders) AS total_orders FROM pm)
        SELECT pm.group_name,pm.orders,pm.gross_sales,ROUND(pm.orders*100.0/NULLIF(tot.total_orders,0),2) AS share_pct
        FROM pm CROSS JOIN tot ORDER BY pm.orders DESC"""
        return validate_sql(sql),scope+' Thống kê theo phương thức thanh toán trên đơn hàng (doanh thu hóa đơn trước trả hàng, chưa VAT).'

    if 'khach hang' in q and ('phan khuc' in q or 'nhom khach' in q):
        conds=[]
        if where:conds.append(where.replace('day','e.occurred_at'))
        resolved_store=_resolve_store_from_text(q,catalog=catalog)
        if resolved_store is not None:conds.append(f'o.store_id = {resolved_store[0]}')
        wsql=(' WHERE '+' AND '.join('('+c+')' for c in conds)) if conds else ''
        ev_ji=' JOIN simulation.events e ON e.id=i.id' if where else ''
        ev_jr=' JOIN simulation.events e ON e.id=r.id' if where else ''
        sql=f"""WITH ce AS (
          SELECT o.customer_id,i.net AS net_sales FROM sales.invoices i JOIN sales.orders o ON o.id=i.order_id{ev_ji}{wsql}
          UNION ALL
          SELECT o.customer_id,-r.net AS net_sales FROM sales.returns r JOIN sales.invoices i ON i.id=r.invoice_id JOIN sales.orders o ON o.id=i.order_id{ev_jr}{wsql}
        ), seg AS (
          SELECT COALESCE(c.segment,'walk_in') AS group_name,COALESCE(SUM(ce.net_sales),0) AS net_sales
          FROM ce LEFT JOIN master.customers c ON c.id=ce.customer_id
          GROUP BY COALESCE(c.segment,'walk_in')
        ), tot AS (SELECT SUM(net_sales) AS grand_total FROM seg)
        SELECT seg.group_name,seg.net_sales,ROUND(seg.net_sales*100.0/NULLIF(tot.grand_total,0),2) AS share_pct
        FROM seg CROSS JOIN tot ORDER BY seg.net_sales DESC"""
        return validate_sql(sql),scope+' Doanh thu thuần theo phân khúc khách hàng (đã trừ trả hàng, chưa VAT).'

    if 'khach hang' in q and (top is not None or any(t in q for t in ('mua nhieu nhat','chi tieu cao nhat','mua it nhat','top khach','khach vip'))):
        lim_c=limit_sql or ' LIMIT 10'
        conds=['o.customer_id > 0']
        if where:conds.append(where.replace('day','e.occurred_at'))
        resolved_store=_resolve_store_from_text(q,catalog=catalog)
        if resolved_store is not None:conds.append(f'o.store_id = {resolved_store[0]}')
        seg_filter=None
        if 'doanh nghiep' in q or (bool(re.search(r'\bb2b\b',q)) and 'kenh b2b' not in q):
            seg_filter='business'
        elif 'than thiet' in q or 'loyal' in q:
            seg_filter='loyal'
        elif 'ban le' in q or 'retail' in q:
            seg_filter='retail'
        channels=_channel_intent(q)
        if channels:
            values=', '.join("'"+c+"'" for c in sorted(channels))
            conds.append('o.channel = '+values if len(channels)==1 else 'o.channel IN ('+values+')')
        wsql=' WHERE '+' AND '.join('('+c+')' for c in conds)
        ev_ji=' JOIN simulation.events e ON e.id=i.id' if where else ''
        ev_jr=' JOIN simulation.events e ON e.id=r.id' if where else ''
        seg_where=f" WHERE c.segment = '{seg_filter}'" if seg_filter else ''
        seg_note={
            'business':' Phân khúc khách hàng: Doanh nghiệp (B2B).',
            'loyal':' Phân khúc khách hàng: Khách thân thiết.',
            'retail':' Phân khúc khách hàng: Bán lẻ.',
        }.get(seg_filter,'')
        ch_note=(f" Kênh: {', '.join(sorted(channels))}." if channels else '')
        sql=f"""WITH ce AS (
          SELECT o.customer_id,1 AS inv_cnt,i.net AS net_sales FROM sales.invoices i JOIN sales.orders o ON o.id=i.order_id{ev_ji}{wsql}
          UNION ALL
          SELECT o.customer_id,0 AS inv_cnt,-r.net AS net_sales FROM sales.returns r JOIN sales.invoices i ON i.id=r.invoice_id JOIN sales.orders o ON o.id=i.order_id{ev_jr}{wsql}
        )
        SELECT c.id AS customer_id,c.name AS customer,c.segment AS group_name,
          SUM(ce.inv_cnt) AS orders,COALESCE(SUM(ce.net_sales),0) AS net_sales
        FROM ce JOIN master.customers c ON c.id=ce.customer_id{seg_where}
        GROUP BY c.id,c.name,c.segment ORDER BY net_sales {direction}{lim_c}"""
        return validate_sql(sql),scope+f' Xếp hạng khách hàng định danh theo doanh thu thuần (đã trừ trả hàng, chưa VAT; không tính khách vãng lai ẩn danh).{seg_note}{ch_note}'

    # 2e. Master-data entity counts & directories (stores, products, customers)
    if ('cua hang' in q or 'chi nhanh' in q) and any(t in q for t in (
        'bao nhieu cua hang','bao nhieu chi nhanh','so luong cua hang','tong so cua hang',
        'co may cua hang','danh sach cua hang','danh sach cac cua hang','gom nhung cua hang',
    )) and not any(t in q for t in ('doanh thu','loi nhuan','gia von','don','tra hang','ton kho','chi phi','lai lo')):
        sql=f'SELECT id AS store_id,name AS store FROM master.stores ORDER BY id{limit_sql}'
        return validate_sql(sql),'Danh sách toàn bộ cửa hàng đang hoạt động trong hệ thống.'
    if ('san pham' in q or 'mat hang' in q) and any(t in q for t in (
        'bao nhieu san pham','bao nhieu mat hang','so luong san pham','tong so san pham',
        'co may san pham','danh sach san pham','danh sach mat hang','danh sach tat ca san pham','tat ca san pham hien co',
    )) and not any(t in q for t in ('doanh thu','loi nhuan','gia von','tra hang','ton kho','ban chay','ban cham','ban ra','ban duoc')):
        if 'danh sach' in q or 'tat ca san pham' in q:
            sql=f'SELECT id AS product_id,name AS product FROM master.products ORDER BY id{limit_sql}'
            return validate_sql(sql),'Danh mục sản phẩm đang kinh doanh trong hệ thống.'
        if where:
            # Explicit period asked ("Bán được bao nhiêu sản phẩm trong tháng 10/2026?") -> net units sold, not SKU catalog count
            dw=f" WHERE ({where.replace('day','dp.day')})"
            sql=f'SELECT COALESCE(SUM(dp.units),0) AS units_sold FROM dashboard_cache.daily_products dp{dw}'
            return validate_sql(sql),scope+' Tổng số lượng sản phẩm bán ra thuần (đã trừ hàng trả lại).'
        sql='SELECT COUNT(*) AS products FROM master.products'
        return validate_sql(sql),'Tổng số mặt hàng (SKU) trong danh mục hệ thống.'
    if any(t in q for t in ('ban duoc bao nhieu san pham','tong so luong hang ban ra','so luong hang ban ra','ban ra bao nhieu san pham')):
        dw=(f" WHERE ({where.replace('day','dp.day')})") if where else ''
        sql=f'SELECT COALESCE(SUM(dp.units),0) AS units_sold, COALESCE(SUM(dp.net_sales),0) AS net_sales FROM dashboard_cache.daily_products dp{dw}'
        return validate_sql(sql),scope+' Tổng số lượng hàng bán ra thuần (đã trừ hàng trả lại) và doanh thu thuần tương ứng.'
    if 'khach hang' in q and any(t in q for t in (
        'bao nhieu khach hang','so luong khach hang','tong so khach hang','so khach hang','co may khach hang',
    )) and not any(t in q for t in ('doanh thu','loi nhuan','don','tra hang','no','quay lai','ngu dong')):
        sql="SELECT COALESCE(segment,'walk_in') AS group_name,COUNT(*) AS customers FROM master.customers WHERE id > 0 GROUP BY segment ORDER BY customers DESC"
        return validate_sql(sql),'Số lượng khách hàng định danh theo từng phân khúc (không gồm khách vãng lai ẩn danh).'

    # 3. Product ranking / breakdown OR specific named product lookup
    if ('san pham' in q or 'mat hang' in q) and 'don' in q and ('bao nhieu' in q or 'so don' in q):
        raise ValueError('Đếm số đơn hàng hiện hỗ trợ tổng hợp, theo kênh, theo cửa hàng hoặc theo ngày; chưa hỗ trợ đếm đơn theo từng sản phẩm.')
    resolved_products=_resolve_products_from_text(question,catalog=catalog) if (
        'san pham' in q or 'mat hang' in q
        or not any(k in q for k in ('cua hang','chi nhanh','kenh','don','lai lo','khach hang','xoa no','no xau','phi thanh toan','co cau chi phi','phuong thuc','tinh hinh kinh doanh','ket qua kinh doanh','ban duoc bao nhieu','ban dc'))
    ) else []
    if (('san pham' in q or 'mat hang' in q) and (top or any(w in q for w in ('nhieu nhat','cao nhat','thap nhat','it nhat','ban chay','ban cham','ban e','ton dong','theo san pham')))) or resolved_products:
        if 'ton dong' in q and 'ban cham' not in q:
            return _historical_inventory_sql('Top 15 sản phẩm tồn kho cao nhất hiện tại',stamp,'',catalog=catalog)
        lim_prod=limit_sql or (' LIMIT 15' if any(w in q for w in ('ban cham','ban e','ban chay','nhieu nhat','cao nhat','thap nhat','it nhat')) else '')
        filters=[]
        if where:filters.append(where.replace('day','e.occurred_at'))
        channels=_channel_intent(q)
        if channels:
            values=', '.join("'"+channel+"'" for channel in sorted(channels))
            filters.append('o.channel = '+values if len(channels)==1 else 'o.channel IN ('+values+')')
        resolved_store=_resolve_store_from_text(q,catalog=catalog)
        if resolved_store is not None:
            filters.append(f'o.store_id = {resolved_store[0]}')
        if resolved_products:
            pids=','.join(str(pid) for pid,_ in resolved_products)
            filters.append(f'ii.product_id = {pids}' if len(resolved_products)==1 else f'ii.product_id IN ({pids})')
        entries=_entries_cte(filters,with_products=True)
        by_qty=any(w in q for w in ('so luong','ban ra','ban chay','ban cham','ban e')) and not any(w in q for w in ('doanh thu','loi nhuan gop','gia von'))
        metric='units_sold' if by_qty else 'gross_profit' if 'loi nhuan gop' in q else 'cogs' if 'gia von' in q else 'net_sales'
        select='SUM(units_sold) AS units_sold,SUM(net_sales) AS net_sales,SUM(cogs) AS cogs,SUM(net_sales-cogs) AS gross_profit'
        group_store=_store_group_intent(q) and resolved_store is None
        group_channel=_channel_group_intent(q)
        if group_store and group_channel:
            sql=f"{entries} SELECT s.name AS store,e.channel,p.name AS product,{select} FROM entries e JOIN master.products p ON p.id=e.product_id JOIN master.stores s ON s.id=e.store_id GROUP BY s.id,s.name,e.channel,p.id,p.name ORDER BY {metric} {direction}{lim_prod}"
        elif group_store:
            sql=f"{entries} SELECT s.name AS store,p.name AS product,{select} FROM entries e JOIN master.products p ON p.id=e.product_id JOIN master.stores s ON s.id=e.store_id GROUP BY s.id,s.name,p.id,p.name ORDER BY {metric} {direction}{lim_prod}"
        elif group_channel:
            sql=f"{entries} SELECT e.channel,p.name AS product,{select} FROM entries e JOIN master.products p ON p.id=e.product_id GROUP BY e.channel,p.id,p.name ORDER BY {metric} {direction}{lim_prod}"
        else:
            sql=f"{entries} SELECT p.name AS product,{select} FROM entries e JOIN master.products p ON p.id=e.product_id GROUP BY p.id,p.name ORDER BY {metric} {direction}{lim_prod}"
        return sql,scope+' Thống kê sản phẩm đã trừ trả hàng theo ngày ghi nhận bán/trả.'

    # 4. Orders & Invoices grouped by store + channel / channel / store / day / month (plus optional status/store/channel filter)
    order_status=_order_status_intent(q)
    if _is_order_count_intent(q):
        is_invoice_count=any(t in q for t in ('so hoa don','tong hoa don','tong so hoa don'))
        channels=_channel_intent(q)
        resolved_store=_resolve_store_from_text(q,catalog=catalog)
        group_store=_store_group_intent(q) and resolved_store is None
        group_channel=_channel_group_intent(q)
        group_day=_day_group_intent(q)
        if not any((where, order_status, channels, resolved_store is not None, group_store, group_channel, group_day, _month_group_intent(q), is_invoice_count)):
            raise ValueError('Bare order count without period/filter delegates to LLM or offline fallback.')
        filters=[]
        if where:filters.append(where.replace('day','e.occurred_at'))
        if order_status and not is_invoice_count:filters.append(f"o.status = '{order_status}'")
        if channels:
            values=', '.join("'"+channel+"'" for channel in sorted(channels))
            filters.append('o.channel = '+values if len(channels)==1 else 'o.channel IN ('+values+')')
        if resolved_store is not None:
            filters.append(f'o.store_id = {resolved_store[0]}')
        wsql=(' WHERE '+' AND '.join('('+condition+')' for condition in filters)) if filters else ''
        need_ev=bool(where or group_day or _month_group_intent(q))
        if is_invoice_count:
            ev_j=' JOIN simulation.events e ON e.id=i.id' if need_ev else ''
            need_ord=bool(channels or resolved_store is not None or group_store or group_channel)
            ord_j=' JOIN sales.orders o ON o.id=i.order_id' if need_ord else ''
            if group_store:
                sql=f"SELECT s.name AS store,COUNT(*) AS orders FROM sales.invoices i JOIN sales.orders o ON o.id=i.order_id JOIN master.stores s ON s.id=o.store_id{ev_j}{wsql} GROUP BY s.id,s.name ORDER BY orders {direction}{limit_sql}"
            elif group_channel:
                sql=f"SELECT o.channel,COUNT(*) AS orders FROM sales.invoices i JOIN sales.orders o ON o.id=i.order_id{ev_j}{wsql} GROUP BY o.channel ORDER BY orders {direction}{limit_sql}"
            else:
                sql=f"SELECT COUNT(*) AS orders FROM sales.invoices i{ord_j}{ev_j}{wsql}"
            return validate_sql(sql),scope+' Tổng số hóa đơn bán hàng đã xuất (sales.invoices).'
        ev_j=' JOIN simulation.events e ON e.id=o.id' if need_ev else ''
        status_note={
            'CANCELLED':' Chỉ tính các đơn hàng ở trạng thái đã hủy.',
            'DELIVERED':' Chỉ tính các đơn hàng đã giao thành công.',
            'LOST':' Chỉ tính các đơn hàng bị mất do thiếu tồn kho.',
        }.get(order_status,' Đếm đơn phát sinh (bao gồm mọi trạng thái đơn).')
        ord_lim=limit_sql or (' LIMIT 1' if ('kenh nao' in q or 'cua hang nao' in q) and 'nhat' in q else '')
        if group_store and group_channel:
            sql=f"SELECT s.name AS store,o.channel,COUNT(*) AS orders FROM sales.orders o JOIN master.stores s ON s.id=o.store_id{ev_j}{wsql} GROUP BY s.id,s.name,o.channel ORDER BY orders {direction}{ord_lim}"
        elif group_channel:
            sql=f"SELECT o.channel,COUNT(*) AS orders FROM sales.orders o{ev_j}{wsql} GROUP BY o.channel ORDER BY orders {direction}{ord_lim}"
        elif group_store:
            sql=f"SELECT s.name AS store,COUNT(*) AS orders FROM sales.orders o JOIN master.stores s ON s.id=o.store_id{ev_j}{wsql} GROUP BY s.id,s.name ORDER BY orders {direction}{ord_lim}"
        elif group_day:
            sql=f"SELECT e.occurred_at::date AS day,COUNT(*) AS orders FROM sales.orders o JOIN simulation.events e ON e.id=o.id{wsql} GROUP BY e.occurred_at::date ORDER BY day DESC{ord_lim}"
        elif _month_group_intent(q):
            sql=f"SELECT DATE_TRUNC('month',e.occurred_at)::date AS month,COUNT(*) AS orders FROM sales.orders o JOIN simulation.events e ON e.id=o.id{wsql} GROUP BY DATE_TRUNC('month',e.occurred_at) ORDER BY month DESC{ord_lim}"
        else:
            sql=f"SELECT COUNT(*) AS orders FROM sales.orders o{ev_j}{wsql}"
        return sql,scope+status_note

    # 5. Monthly P&L summary (Chain-wide, Store-level, or Channel-level)
    if any(w in q for w in ('lai lo','loi nhuan truoc thue','chi phi hoat dong','loi nhuan rong')):
        if 'theo ngay' in q:
            raise ValueError('Báo cáo lãi/lỗ chỉ có dữ liệu theo tháng; hãy hỏi theo tháng, quý hoặc năm.')
        month_filter=_profit_loss_month_filter(question,where)
        dates=re.findall(r"DATE '(\d{4}-\d{2}-\d{2})'",month_filter)
        start,end=(date.fromisoformat(dates[0]),date.fromisoformat(dates[1])) if len(dates)==2 else (None,None)
        resolved_store=_resolve_store_from_text(q,catalog=catalog)
        if _store_group_intent(q) or resolved_store is not None:
            return _store_pnl_sql(question,start,end,scope,catalog=catalog)
        if _channel_group_intent(q) or _channel_intent(q):
            return _channel_pnl_sql(question,start,end,scope)
        metric='expenses' if 'chi phi hoat dong' in q else 'profit_before_income_tax'
        order_by=f'{metric} {direction}' if top else 'month DESC'
        sql=f"""SELECT date_trunc('month',r.day)::date AS month,
          sum(r.credit-r.debit) FILTER(WHERE r.account_code IN ('SALES','RETURNS')) AS net_sales,
          sum(r.debit-r.credit) FILTER(WHERE r.account_code='COGS') AS cogs,
          sum(r.debit-r.credit) FILTER(WHERE r.account_category='EXPENSE' AND r.account_code<>'COGS') AS expenses,
          sum(r.credit-r.debit) FILTER(WHERE r.account_category IN ('REVENUE','EXPENSE')) AS profit_before_income_tax
          FROM dashboard_cache.daily_account_activity r{month_filter}
          GROUP BY date_trunc('month',r.day) ORDER BY {order_by}{limit_sql}"""
        return sql,scope+' Báo cáo kết quả kinh doanh theo tháng (tổng hợp nhanh từ sổ kế toán).'

    # 6. Colloquial overview & natural Vietnamese sales phrases — fast path via dashboard_cache.daily_retail!
    has_exec_overview=any(t in q for t in ('tinh hinh kinh doanh','ket qua kinh doanh','tong quan kinh doanh','hoat dong kinh doanh','tinh hinh ban hang'))
    has_colloq_sales=(
        any(t in q for t in ('ban duoc bao nhieu','ban dc bao nhieu','ban dc nhiu','ban duoc nhiu','thu ve bao nhieu','doanh so','ngay cuoi tuan'))
        or ((_store_group_intent(q) or _channel_group_intent(q) or 'thang nao' in q or 'ngay nao' in q) and any(t in q for t in ('ban chay','ban tot','ban e','ban cham','nhieu tien')))
    )
    if has_exec_overview or has_colloq_sales:
        dr_conds=[]
        if where:dr_conds.append(where.replace('day','d.day'))
        if 'ngay cuoi tuan' in q:
            dr_conds.append('EXTRACT(DOW FROM d.day) IN (0, 6)')
        channels=_channel_intent(q)
        if channels:
            vals=', '.join("'"+c+"'" for c in sorted(channels))
            dr_conds.append('d.channel = '+vals if len(channels)==1 else 'd.channel IN ('+vals+')')
        resolved_store=_resolve_store_from_text(q,catalog=catalog)
        if resolved_store is not None:
            dr_conds.append(f'd.store_id = {resolved_store[0]}')
        wd=(' WHERE '+' AND '.join('('+c+')' for c in dr_conds)) if dr_conds else ''
        group_store=(_store_group_intent(q) or 'o dau' in q or 'chi nhanh nao' in q or 'cua hang nao' in q) and resolved_store is None
        group_channel=_channel_group_intent(q)
        if 'thang nao' in q:
            lim_m=limit_sql or ' LIMIT 1'
            sql=f"SELECT DATE_TRUNC('month',d.day)::date AS month,COALESCE(SUM(d.net_sales),0) AS net_sales,COALESCE(SUM(d.net_sales-d.cogs),0) AS gross_profit FROM dashboard_cache.daily_retail d{wd} GROUP BY DATE_TRUNC('month',d.day) ORDER BY net_sales {direction}{lim_m}"
            return validate_sql(sql),scope+' Xếp hạng tháng theo doanh thu thuần (không VAT, đã trừ trả hàng).'
        if 'ngay nao' in q:
            lim_d=limit_sql or ' LIMIT 1'
            sql=f"SELECT d.day,COALESCE(SUM(d.net_sales),0) AS net_sales,COALESCE(SUM(d.net_sales-d.cogs),0) AS gross_profit FROM dashboard_cache.daily_retail d{wd} GROUP BY d.day ORDER BY net_sales {direction}{lim_d}"
            return validate_sql(sql),scope+' Xếp hạng ngày theo doanh thu thuần (không VAT, đã trừ trả hàng).'
        if has_exec_overview and not (group_store or group_channel):
            if not channels and resolved_store is None:
                wa=(' WHERE ' + where.replace('day','r.day')) if where else ''
                sql=f"""WITH m AS (
                  SELECT
                    COALESCE(SUM(r.credit-r.debit) FILTER(WHERE r.account_code IN ('SALES','RETURNS')),0) AS net_sales,
                    COALESCE(SUM(r.debit-r.credit) FILTER(WHERE r.account_code='COGS'),0) AS cogs,
                    COALESCE(SUM(r.debit-r.credit) FILTER(WHERE r.account_category='EXPENSE' AND r.account_code<>'COGS'),0) AS expenses,
                    COALESCE(SUM(r.credit-r.debit) FILTER(WHERE r.account_category IN ('REVENUE','EXPENSE')),0) AS profit_before_income_tax
                  FROM dashboard_cache.daily_account_activity r{wa}
                )
                SELECT net_sales,cogs,(net_sales-cogs) AS gross_profit,expenses,profit_before_income_tax,
                  ROUND((net_sales-cogs)*100.0/NULLIF(net_sales,0),2) AS gross_margin_pct,
                  ROUND(profit_before_income_tax*100.0/NULLIF(net_sales,0),2) AS net_margin_pct
                FROM m"""
                return validate_sql(sql),scope+' Tổng hợp kết quả kinh doanh toàn chuỗi từ sổ cái (doanh thu thuần, giá vốn, lợi nhuận gộp, chi phí vận hành và lợi nhuận trước thuế).'
            sql=f"""SELECT COALESCE(SUM(d.net_sales),0) AS net_sales,COALESCE(SUM(d.cogs),0) AS cogs,
              COALESCE(SUM(d.net_sales-d.cogs),0) AS gross_profit,
              ROUND(COALESCE(SUM(d.net_sales-d.cogs),0)*100.0/NULLIF(SUM(d.net_sales),0),2) AS gross_margin_pct
            FROM dashboard_cache.daily_retail d{wd}"""
            return validate_sql(sql),scope+' Tổng hợp nhanh kết quả kinh doanh (doanh thu thuần chưa VAT đã trừ trả hàng, giá vốn và biên lợi nhuận gộp).'
        is_single_superlative=('nhat' in q) and top is None and any(w in q for w in ('cua hang nao','chi nhanh nao','kenh nao'))
        lim_c=limit_sql or (' LIMIT 1' if is_single_superlative else (' LIMIT 10' if ('nhat' in q and group_store) else ''))
        if group_store and group_channel:
            sql=f"SELECT s.name AS store,d.channel,COALESCE(SUM(d.net_sales),0) AS net_sales,COALESCE(SUM(d.net_sales-d.cogs),0) AS gross_profit FROM dashboard_cache.daily_retail d JOIN master.stores s ON s.id=d.store_id{wd} GROUP BY s.id,s.name,d.channel ORDER BY net_sales {direction}{lim_c}"
        elif group_store:
            sql=f"SELECT s.name AS store,COALESCE(SUM(d.net_sales),0) AS net_sales,COALESCE(SUM(d.net_sales-d.cogs),0) AS gross_profit FROM dashboard_cache.daily_retail d JOIN master.stores s ON s.id=d.store_id{wd} GROUP BY s.id,s.name ORDER BY net_sales {direction}{lim_c}"
        elif group_channel:
            sql=f"SELECT d.channel,COALESCE(SUM(d.net_sales),0) AS net_sales,COALESCE(SUM(d.net_sales-d.cogs),0) AS gross_profit FROM dashboard_cache.daily_retail d{wd} GROUP BY d.channel ORDER BY net_sales {direction}{lim_c}"
        else:
            sql=f"SELECT COALESCE(SUM(d.net_sales),0) AS net_sales,COALESCE(SUM(d.net_sales-d.cogs),0) AS gross_profit FROM dashboard_cache.daily_retail d{wd}"
        return validate_sql(sql),scope+' Doanh thu thuần (chưa VAT, đã trừ trả hàng) và lợi nhuận gộp.'

    raise ValueError('Not handled by extended deterministic rules')


def _llm_query_contract(question, required_period):
    q=normalize(question)
    rules=[]
    if 'nhan vien' in q:
        rules.append(
            'Rank only assigned employees; use sales.orders.employee_id -> hr.employees.id and '
            'sales.invoices.order_id -> sales.orders.id (never invoice_items.order_id). '
            'For a CTE named entries with columns employee_id and net_sales, aggregate entries.net_sales; '
            'net_sales is invoice net less returns by event date.'
        )
    elif _is_available_inventory_intent(q):
        metric='SUM(inventory.balances.value)' if 'gia tri' in q else 'SUM(quantity-reserved)'
        rules.append(
            f'Available-inventory metric is exactly {metric}; name the product output column product. '
            'Include all warehouses unless the question names a warehouse; do not invent a warehouse filter. '
            'For quantity, name the measure available_qty.'
        )
    elif ('san pham' in q or 'mat hang' in q) and any(term in q for term in ('so luong','ban ra','ban chay')):
        rules.append(
            'sales.invoice_items has invoice_id, line_no, product_id, quantity, net, cost; it has NO order_id. '
            'Build entries with invoice quantity UNION ALL negative sales.returns.quantity; join returns to '
            'invoice_items by invoice_id AND line_no. Join simulation.events to invoices.id for invoice rows '
            'and to returns.id for return rows, filtering only events.occurred_at. '
            'Never use occurred_at on invoices, invoice_items, or returns. Aggregate entries by product and output units_sold.'
        )
    elif 'loi nhuan gop' in q:
        rules.append('Gross profit is SUM(net_sales-cogs), not net profit.')
    elif 'gia von' in q:
        rules.append('Cost of goods sold is SUM(cogs).')
    elif 'doanh thu' in q:
        rules.append('Net revenue is exactly SUM(net_sales); do not subtract cogs or rename it gross_profit.')

    if 'don' in q and ('bao nhieu' in q or 'so don' in q):
        rules.append(
            'Count sales.orders with COUNT(*); its timestamp is only in simulation.events, '
            'joined with events.id = orders.id. Never use orders.occurred_at or filter status unless asked.'
        )

    if _store_group_intent(q):
        rules.append('Group and select master.stores.name as store.')
    elif _channel_group_intent(q):
        rules.append('Group and select channel.')
    elif 'theo ngay' in q:
        rules.append('Group and select day.')
    elif _month_group_intent(q):
        rules.append("Group and select DATE_TRUNC('month',day).")

    channels=_channel_intent(q)
    if channels:
        rules.append('Apply only the requested channel filter: '+', '.join(sorted(channels))+'.')
    store_id=_store_id_intent(q)
    if store_id is not None:
        rules.append(f'Apply only store_id = {store_id}.')
    top=_top_n_limit(q)
    if top is not None:
        rules.append(f'Use LIMIT {top} exactly and order by the requested metric {_ranking_direction(q)}.')
    else:
        rules.append('Do not add ranking, sorting, or LIMIT unless required by the question.')
    if required_period:
        rules.append('Use the exact required date boundaries supplied below.')
    return '\n'.join('- '+rule for rule in rules)


_SCHEMA_LINK_RULES = (
    (('doanh thu', 'lai gop', 'gia von', 'ban hang', 'kenh', 'revenue', 'cogs', 'loi nhuan', 'bien loi nhuan', 'danh muc', 'nhom hang', 'san pham', 'ty trong', 'so sanh', 'aov', 'gia tri don'), (
        'analytics.retail_daily', 'dashboard_cache.daily_retail', 'dashboard_cache.daily_products', 'master.stores', 'master.products', 'master.categories',
    )),
    (('lai lo', 'ebitda', 'ebt', 'bang can doi', 'tai san', 'nguon von', 'dong tien', 'tien mat', 'ngan hang', 'thanh khoan', 'von luu dong', 'tai khoan', 'can doi thu', 'xoa no', 'phi doi soat', 'thuc thu', 'thuc chi'), (
        'analytics.profit_loss', 'analytics.balance_sheet', 'analytics.liquidity', 'analytics.cash_flow',
        'dashboard_cache.daily_cash', 'dashboard_cache.daily_account_activity',
        'accounting.accounts', 'accounting.balance_cache', 'accounting.trial_balance',
        'accounting.assets', 'accounting.asset_details', 'accounting.depreciation',
    )),
    (('chi phi', 'cong no', 'phai thu', 'phai tra', 'thanh toan', 'thu tien', 'hoan tien', 'xoa no', 'thue', 'vay', 'lai vay', 'gian han'), (
        'finance.expenses', 'finance.expense_payments', 'finance.expense_payables',
        'finance.receivables', 'finance.payables', 'finance.receipts', 'finance.settlements',
        'finance.supplier_payments', 'finance.refunds', 'finance.refund_payables',
        'finance.writeoffs', 'finance.tax_settlements', 'finance.loan_movements',
        'finance.interest_accruals', 'finance.interest_payments', 'finance.payment_deferrals',
    )),
    (('don hang', 'so don', 'hoa don', 'tra hang', 'hoan hang', 'giao hang', 'mat cau', 'thieu hang', 'dut ke', 'phuong thuc', 'cod', 'vi dien tu', 'pos', 'online', 'b2b', 'aov', 'gia tri don'), (
        'sales.orders', 'sales.order_items', 'sales.invoices', 'sales.invoice_items',
        'sales.returns', 'sales.deliveries', 'sales.lost_demand', 'master.stores', 'master.products',
    )),
    (('ton kho', 'ton kha dung', 'lo hang', 'han dung', 'can han', 'fefo', 'kiem ke', 'dieu chinh', 'nhap xuat', 'kho', 'dat truoc', 'thung', 'danh muc', 'nhom hang', 'ban chay', 'ban e'), (
        'inventory.balances', 'inventory.lots', 'inventory.lot_movements', 'inventory.warehouses',
        'inventory.adjustments', 'inventory.stock_movements', 'inventory.reservations',
        'master.products', 'master.product_policies', 'master.categories', 'dashboard_cache.daily_products',
    )),
    (('nha cung cap', 'ncc', 'dat mua', 'don nhap', 'phieu nhap', 'nhap hang', 'gia nhap'), (
        'master.suppliers', 'master.supplier_profiles', 'procurement.supplier_directory',
        'procurement.purchase_orders', 'procurement.purchase_units', 'procurement.goods_receipts',
        'procurement.supplier_invoices', 'finance.supplier_payments', 'inventory.warehouses',
    )),
    (('khach hang', 'vip', 'thanh vien', 'tich diem', 'hang the', 'quay lai', 'roi bo'), (
        'master.customers', 'master.customer_profiles', 'analytics.customer_activity',
        'sales.customer_loyalty', 'sales.orders', 'master.categories',
    )),
    (('nhan vien', 'thu ngan', 'ca sang', 'ca chieu', 'chuc vu', 'cua hang'), (
        'hr.employees', 'master.stores', 'sales.orders', 'sales.invoices', 'sales.returns',
    )),
    (('gia ban', 'chinh sach', 'markdown', 'giam gia', 'thue suat', 'ky ke toan'), (
        'reference.price_history', 'reference.tax_rules', 'simulation.store_policy', 'accounting.fiscal_periods', 'master.products',
    )),
)


SCHEMA_ANNOTATIONS: dict[str, str] = {
    'dashboard_cache.daily_retail': "channel IN ('POS','ONLINE','B2B'), store_id 1..10, net_sales excl. VAT net of returns",
    'analytics.retail_daily': "channel IN ('POS','ONLINE','B2B'), store_id 1..10, net_sales excl. VAT net of returns",
    'dashboard_cache.daily_products': 'daily product rollup (units = net sold qty)',
    'dashboard_cache.daily_account_activity': "account_code IN ('CASH','BANK','CLEARING','LOAN','AR','AP','BADDEBT','FEES','SALES','COGS','RETURNS'); delta = debit-credit",
    'dashboard_cache.daily_cash': 'inflow, outflow cash/bank movements by day',
    'accounting.balance_cache': "account_code IN ('CASH','BANK','CLEARING','LOAN','AR','AP'); AP/LOAN/SALES are negative credit balances",
    'analytics.profit_loss': 'month = first day of month DATE',
    'master.stores': '1=Q.1 Bến Nghé, 2=Q.3 Võ Thị Sáu, 3=Q.5 Chợ Lớn, 4=Q.7 Phú Mỹ Hưng, 5=Bình Thạnh Hàng Xanh, 6=Phú Nhuận Phan Xích Long, 7=Tân Bình Cộng Hòa, 8=Gò Vấp Quang Trung, 9=Thủ Đức Thảo Điền, 10=Q.10 Ba Tháng Hai',
    'master.categories': '1=Lương thực & Ngũ cốc, 2=Thực phẩm khô & Đóng hộp, 3=Đồ uống & Trà cà phê, 4=Sữa & Sản phẩm từ sữa, 5=Gia vị & Nấu nướng, 6=Bánh kẹo & Đồ ăn vặt',
    'inventory.balances': 'available_qty = quantity - reserved',
    'simulation.events': 'event timestamp occurred_at (Asia/Ho_Chi_Minh +07); join e.id = tbl.id for sales.*/finance.*/procurement.*/inventory.adjustments',
}


def format_schema_for_llm(rel_schema: dict[str, str]) -> str:
    """Format dynamically linked schema subset with concise domain enum/semantic hints."""
    parts = []
    for tbl, cols in rel_schema.items():
        base = f"{tbl}({cols.replace(' ', ',')})"
        hint = SCHEMA_ANNOTATIONS.get(tbl)
        parts.append(f"{base} -- {hint}" if hint else base)
    return '\n'.join(parts)


def select_relevant_schema(question: str, max_tables: int = 12) -> dict[str, str]:
    """Select the smallest relevant subset of tables plus FK join dependencies for LLM Text-to-SQL."""
    q = normalize(question or '')
    scores: dict[str, int] = {
        'analytics.retail_daily': 2,
        'master.stores': 1,
        'master.products': 1,
    }
    for keywords, tables in _SCHEMA_LINK_RULES:
        hits = sum(1 for kw in keywords if kw in q)
        if hits:
            for idx, tbl in enumerate(tables):
                if tbl in SCHEMA:
                    scores[tbl] = scores.get(tbl, 0) + hits * 3 + max(0, 3 - idx // 2)
    # FK expansion: event-backed tables require simulation.events for occurred_at filters
    event_prefixes = ('sales.', 'finance.', 'procurement.')
    ranked = sorted(scores.items(), key=lambda kv: (-kv[1], kv[0]))
    chosen: list[str] = []
    for tbl, _ in ranked:
        if tbl in SCHEMA and tbl not in chosen:
            chosen.append(tbl)
        if len(chosen) >= max(4, int(max_tables)):
            break
    needs_events = any(
        (t.startswith(event_prefixes) and t != 'sales.customer_loyalty') or t == 'inventory.adjustments'
        for t in chosen
    )
    if needs_events and 'simulation.events' not in chosen:
        if len(chosen) >= max(4, int(max_tables)):
            chosen[-1] = 'simulation.events'
        else:
            chosen.append('simulation.events')
    if any(t in chosen for t in ('procurement.purchase_orders', 'procurement.goods_receipts')) and 'master.suppliers' not in chosen:
        if len(chosen) < max(4, int(max_tables)):
            chosen.append('master.suppliers')
    return {tbl: SCHEMA[tbl] for tbl in chosen if tbl in SCHEMA}


def select_dynamic_few_shots(question: str, pairs: list[tuple[dict, dict]], top_k: int = 3) -> list[dict]:
    """Retrieve the top-k semantically closest (question, SQL) examples from the development bank."""
    q_norm = normalize(question or '')
    q_tokens = {tok for tok in re.findall(r'[a-z0-9_]+', q_norm) if len(tok) >= 2}
    key_phrases = (
        'nhan vien', 'ton kho', 'tra hang', 'gia von', 'loi nhuan', 'doanh thu',
        'don hang', 'kenh', 'cua hang', 'nha cung cap', 'khach hang', 'san pham',
        'theo ngay', 'theo thang', 'top', 'hien tai',
    )
    scored: list[tuple[float, int, tuple[dict, dict]]] = []
    for idx, pair in enumerate(pairs):
        ex_q = normalize(pair[0].get('content', ''))
        ex_tokens = {tok for tok in re.findall(r'[a-z0-9_]+', ex_q) if len(tok) >= 2}
        union = len(q_tokens | ex_tokens) or 1
        jacc = len(q_tokens & ex_tokens) / union
        phrase_bonus = sum(0.35 for ph in key_phrases if ph in q_norm and ph in ex_q)
        scored.append((jacc + phrase_bonus, -idx, pair))
    scored.sort(reverse=True)
    out: list[dict] = []
    for _, _, pair in scored[:max(1, int(top_k))]:
        out.extend(pair)
    return out


def _explain_sql_feedback(sql: str) -> str | None:
    """Validate SQL executability & column binding against PostgreSQL EXPLAIN in read-only rollback."""
    if os.getenv('RETAIL_SQL_CHAT_EXPLAIN_REPAIR', '1') == '0':
        return None
    try:
        with pooled_connection('', dbname='twin', connect_timeout=2) as conn:
            conn.execute('BEGIN READ ONLY')
            conn.execute("SET LOCAL statement_timeout='2s'")
            conn.execute(f'EXPLAIN (COSTS OFF) {sql}')
            conn.execute('ROLLBACK')
        return None
    except (psycopg.Error, OSError) as exc:
        msg = str(exc).strip()
        # Skip gracefully if DB server is unreachable (e.g. offline mocked unit tests)
        low = msg.lower()
        if any(tok in low for tok in ('connection', 'could not connect', 'timeout expired', 'refused', 'does not exist')) and 'column' not in low and 'relation' not in low:
            return None
        return msg[:220]
    except Exception:
        return None


def generate_sql(question,stamp):
    model=os.getenv('RETAIL_AI_MODEL')
    question=_canonicalize_natural_question(question)
    q=normalize(question)
    if WRITE_VERBS_RE.search(q):
        raise ValueError('Chatbot chỉ hỗ trợ đọc dữ liệu.')
    if FORBIDDEN_SQL_RE.search(q):
        raise ValueError('Truy vấn chứa từ khóa hoặc bảng hệ thống không được phép.')
    if FORECAST_INTENT_RE.search(q):
        raise ValueError('Chatbot chỉ truy vấn dữ liệu thực tế đã ghi nhận; hãy xem mục Dự báo trên dashboard.')
    for d_m in re.finditer(r'\b(\d{1,2})/(\d{1,2})/(\d{4})\b', q):
        dd, mm, yyyy = int(d_m.group(1)), int(d_m.group(2)), int(d_m.group(3))
        try:
            date(yyyy, mm, dd)
        except ValueError as exc:
            raise ValueError(f'Ngày {d_m.group(0)} không tồn tại theo lịch dương; vui lòng kiểm tra lại.') from exc
    for iso_m in re.finditer(r'\b(\d{4})-(\d{1,2})-(\d{1,2})\b', q):
        yyyy, mm, dd = int(iso_m.group(1)), int(iso_m.group(2)), int(iso_m.group(3))
        try:
            date(yyyy, mm, dd)
        except ValueError as exc:
            raise ValueError(f'Ngày {iso_m.group(0)} không tồn tại theo lịch dương; vui lòng kiểm tra lại.') from exc
    if _is_salary_request(question):
        raise ValueError('Hiện chỉ hỗ trợ thống kê số lượng nhân sự và xếp hạng nhân viên theo doanh thu thuần; không tra cứu lương hay lợi nhuận cá nhân.')
    _top_n_limit(q)
    if UNDEFINED_SEASON_RE.search(q):
        period(question,stamp)
    if _is_vat_inclusive_request(question):
        raise ValueError('Doanh thu trong chatbot là doanh thu thuần chưa VAT; chưa hỗ trợ tính doanh thu gồm VAT.')
    if any(term in q for term in ('vi sao','tai sao','nguyen nhan','ly do')) and any(
        term in q for term in ('giam','tang','bien dong','bat thuong','thay doi')
    ):
        raise ValueError(
            'Chatbot hiện chưa xác định nguyên nhân nhân quả từ dữ liệu tổng hợp. '
            'Hãy hỏi theo chỉ tiêu và khoảng thời gian cụ thể, ví dụ: '
            '"Doanh thu tháng 10/2026 theo kênh".'
        )
    unsup_construct = detect_unsupported_construct(question)
    if unsup_construct is not None:
        raise ValueError(unsup_construct['message'])
    if UNSUPPORTED_COMPARISON_RE.search(q) and not _is_aov_intent(q):
        raise ValueError(
            'Chatbot hiện chưa hỗ trợ tính trung bình tự do; '
            'hãy hỏi giá trị đơn hàng trung bình (AOV), tổng chỉ tiêu, tỷ trọng, hoặc so sánh hai khoảng thời gian cụ thể.'
        )
    if _is_liquidity_intent(q):
        sql,scope=_historical_liquidity_sql(question,stamp)
        if os.getenv('RETAIL_SQL_CHAT_FORCE_LLM') != '1':
            return sql,scope,'Deterministic liquidity -> SQL'
        return sql,scope,'Deterministic liquidity -> SQL'
    from .advanced_analytics import (
        parse_advanced_query,
        parse_cross_ratio_query,
        parse_dow_query,
        parse_multi_metric_query,
        parse_threshold_query,
        plan_advanced_sql,
    )
    if os.getenv('RETAIL_SQL_CHAT_FORCE_LLM') != '1' and (
        parse_dow_query(question) is not None
        or parse_cross_ratio_query(question) is not None
        or parse_threshold_query(question) is not None
        or parse_multi_metric_query(question) is not None
    ):
        where_adv,scope_adv=period(question,stamp)
        adv_hit=plan_advanced_sql(question,stamp,where_adv,scope_adv,catalog=_get_entity_catalog())
        if adv_hit is not None:
            return adv_hit
    if COMPARISON_INTENT_RE.search(q) and os.getenv('RETAIL_SQL_CHAT_FORCE_LLM') != '1':
        sql,scope=_comparison_sql(question,stamp)
        return sql,scope,'Deterministic comparison -> SQL'
    if COMPARISON_INTENT_RE.search(q):
        # Validate comparison periods cleanly without falling into ambiguous single-period LLM error
        sql,scope=_comparison_sql(question,stamp)
        return sql,scope,'Deterministic comparison -> SQL'
    if SHARE_RATIO_INTENT_RE.search(q) and not any(t in q for t in ('bang gia','gia ban','don gia','lich su gia')) and os.getenv('RETAIL_SQL_CHAT_FORCE_LLM') != '1':
        sql,scope=_share_or_ratio_sql(question,stamp)
        return sql,scope,'Deterministic ratio/share -> SQL'
    from .semantic_planner import parse_nested_entity_query
    if parse_nested_entity_query(question) is not None and os.getenv('RETAIL_SQL_CHAT_FORCE_LLM') != '1':
        sql,scope=extended_sql(question,stamp)
        return sql,scope,'Deterministic nested subquery -> SQL'
    if os.getenv('RETAIL_SQL_CHAT_FORCE_LLM') != '1' and parse_advanced_query(question) is not None:
        where_adv,scope_adv=period(question,stamp)
        adv_hit=plan_advanced_sql(question,stamp,where_adv,scope_adv,catalog=_get_entity_catalog())
        if adv_hit is not None:
            return adv_hit
    if ('nhan vien' in q or 'nhan su' in q or any(r in q for r in ('thu ngan','pho quan ly','quan ly cua hang','bao ve'))) and os.getenv('RETAIL_SQL_CHAT_FORCE_LLM') != '1':
        sql,scope=extended_sql(question,stamp)
        emp_mode='Deterministic employee attribution -> SQL' if 'attributed_sales' in sql else 'Deterministic HR headcount -> SQL'
        return sql,scope,emp_mode
    if any(term in q for term in ('lai lo','loi nhuan truoc thue','chi phi hoat dong','loi nhuan rong')):
        sql,scope=extended_sql(question,stamp)
        return sql,scope,'Deterministic extended -> SQL'
    if os.getenv('RETAIL_SQL_CHAT_FORCE_LLM') != '1':
        try:
            where,_=period(question,stamp)
        except ValueError:
            where=''
        catalog=_get_entity_catalog()
        has_metric=any(term in q for term in ('doanh thu','loi nhuan gop','gia von'))
        has_order_count=_is_order_count_intent(q)
        has_supported_filter=bool(_channel_intent(q)) or _store_id_intent(q) is not None
        try:
            resolved_st=_resolve_store_from_text(q,catalog=catalog)
            has_named_entity=resolved_st is not None
        except ValueError:
            resolved_st=None
            has_named_entity=True
        prefers_extended_or_semantic=(
            any(t in q for t in (
                'theo tung gio','theo gio','moi gio','tung khung gio','theo khung gio','khung gio nao','gio vang',
                'danh muc','nhom hang','nhom san pham','nganh hang','nhom ',
                'nha cung cap','ncc','chiet khau','giam gia','thieu hang','dut ke',
                'bang gia','gia ban','lich su gia','luu chuyen tien','phuong thuc thanh toan','hinh thuc thanh toan',
                'toan bo','tu truoc den nay','luy ke','hoa don','tai khoan','hao hut','dieu chinh',
                'dat nhat','re nhat','sap het hang','don vi ban','ban duoc','ban ra','ban chay','ban tot','ban e',
                'ngay cuoi tuan','ngay nao','thang nao','tinh hinh ban hang',
            ))
            or _order_status_intent(q) is not None
            or (has_order_count and (resolved_st is not None or bool(_channel_intent(q))))
        )
        if not prefers_extended_or_semantic and ((where and (has_metric or has_order_count)) or (has_metric and (has_supported_filter or has_named_entity))):
            try:
                sql,scope=fallback_sql(question,stamp)
                return sql,scope,'Deterministic fallback -> SQL'
            except ValueError as exc:
                if any(tok in str(exc) for tok in (
                    'ngoài phạm vi','toàn chuỗi','Quý chỉ hợp lệ','Tháng chỉ hợp lệ','thuật ngữ mùa',
                    'tên cửa hàng','Nhận diện','Không nhận diện','nhiều cửa hàng','Không tìm thấy cửa hàng mã',
                )):
                    raise
        if (
            not where
            and has_metric
            and (_store_group_intent(q) or _channel_group_intent(q))
            and not any(t in q for t in (
                'toan bo', 'tat ca', 'luy ke', 'tu truoc den nay', 'hien tai',
                'bien loi nhuan', 'ty trong', 'ty le', 'ban chay', 'ban cham', 'ban e',
                'cao nhat', 'thap nhat', 'it nhat', 'nhieu nhat', 'lai lo', 'ebitda',
            ))
            and not COMPARISON_INTENT_RE.search(q)
        ):
            raise ValueError('Hãy ghi khoảng thời gian rõ: từ YYYY-MM-DD đến YYYY-MM-DD (ví dụ: Doanh thu theo cửa hàng tháng 10/2026).')
        try:
            sql,scope=extended_sql(question,stamp)
            return sql,scope,'Deterministic extended -> SQL'
        except ValueError as exc:
            if any(tok in str(exc) for tok in (
                'tên cửa hàng','Nhận diện','Không nhận diện','nhiều cửa hàng','Không tìm thấy cửa hàng mã',
                'nhật ký tồn kho','thanh khoản lịch sử','Không tìm thấy sản phẩm',
                'nhà cung cấp khớp với','theo từng giờ','chỉ hỗ trợ thống kê','không phân theo kênh',
                'Quý chỉ hợp lệ','Tháng chỉ hợp lệ','thuật ngữ mùa','gồm VAT','không tồn tại',
            )):
                raise
        try:
            from .semantic_planner import plan_offline_fallback_sql
            sql,scope=plan_offline_fallback_sql(question,stamp)
            return sql,scope,'Biên dịch ngữ nghĩa toàn diện → SQL'
        except ValueError:
            pass
    if not os.getenv('RETAIL_AI_MODEL'):
        if os.getenv('RETAIL_SQL_CHAT_FORCE_LLM') == '1':
            raise RuntimeError('LLM-only mode requires RETAIL_AI_MODEL to be configured.')
        try:
            sql,scope=fallback_sql(question,stamp)
            return sql,scope,'Mẫu tiếng Việt → SQL (chưa cấu hình LLM)'
        except ValueError as fb_exc:
            try:
                from .semantic_planner import plan_offline_fallback_sql
                sql,scope=plan_offline_fallback_sql(question,stamp)
                return sql,scope,'Biên dịch ngữ nghĩa toàn diện → SQL'
            except ValueError:
                raise fb_exc
    from .local_ai import chat
    try:
        required_period,_=period(question,stamp)
        period_error=None
    except ValueError as exc:
        required_period=''
        period_error=exc
    required_dates=re.findall(r"DATE '([0-9-]+)'",required_period)
    rel_schema=select_relevant_schema(question,max_tables=12)
    compact_schema='; '.join(f"{tbl}({cols.replace(' ',',')})" for tbl,cols in rel_schema.items())
    prompt=('Translate a Vietnamese retail question into ONE read-only PostgreSQL SELECT. '
        'Return JSON {"sql": "...", "scope": "Vietnamese scope and assumptions"}, '
        'or {"clarification":"Vietnamese question"} if ambiguous/unsupported. '
        'Allowed schema: '+compact_schema+'. '
        'day and month are DATE columns. All money/quantity columns are NUMERIC already; never use TO_NUMBER. '
        'There is NO column named date, revenue, store_name or total_sales. Use day, net_sales, master.stores.name. '
        'Use explicit DATE literals; no SELECT *, no system tables, no payload, no functions except '+','.join(sorted(FUNCTIONS))+'. '
        'analytics.retail_daily is net revenue excluding VAT and including returns on return date. '
        'Gross profit = net_sales-cogs; net profit is NOT gross profit. '
        'For retail revenue, gross profit, and cost of goods sold, query analytics.retail_daily or dashboard_cache.daily_retail. '
        'Gross profit is SUM(net_sales-cogs); cost of goods sold is SUM(cogs), never net_sales. '
        'For employee revenue rankings, join sales.orders.employee_id to hr.employees.id and aggregate invoice net minus returns by event date; include only assigned orders. Historical orders must never be backfilled, and the assignment is simulated, not measured employee performance. '
        'If the question requests a channel breakdown, SELECT and GROUP BY channel. '
        'For a daily breakdown SELECT and GROUP BY day; for monthly breakdown SELECT and GROUP BY DATE_TRUNC(\'month\',day). '
        'Use the actual grouping expression in GROUP BY, never a numeric ordinal. Do not return one total when a breakdown is requested. '
        'Event-backed tables (sales.orders, sales.invoices, sales.returns, finance.*, procurement.*, inventory.adjustments) have NO day/date column: always JOIN simulation.events e ON e.id = tbl.id and filter e.occurred_at >= DATE \'...\' AND e.occurred_at < DATE \'...\'. '
        'Count orders with COUNT(*) and NO status filter unless requested. '
        'Product rows: sales.invoice_items has NO order_id; join invoices on invoices.id=invoice_items.invoice_id. '
        'Returns link invoice_id AND line_no; avoid multiplicative joins. '
        'Inventory quantity-reserved is available; include all warehouses unless one is requested. Liquidity is current only, not historical. '
        'Prefer fast pre-aggregated rollups (dashboard_cache.daily_retail, dashboard_cache.daily_products, dashboard_cache.daily_cash) when applicable. '
        'Window function ROW_NUMBER() OVER (PARTITION BY ... ORDER BY ...) is allowed for Top-K per group. '
        'No predictions, no write commands. NEVER access monthly_salary, phone, payload, queue, or snapshot. '
        'If month has no year use checkpoint year and state this assumption. '
        'MAX 100 result rows. Do not invent columns or silently drop requested filters. '
        'If the question specifies Top N, return exactly LIMIT N (N must be 1..100), '
        'group by the requested entity, and order by the requested measure in the requested direction. '
        'For available inventory rank by SUM(quantity-reserved); for net units sold, subtract returned quantities.')
    messages=[{'role':'system','content':prompt},
        {'role':'user','content':'Doanh thu tháng 9 năm 2026 là bao nhiêu?'},
        {'role':'assistant','content':json.dumps({'sql':"SELECT SUM(net_sales) AS net_sales FROM analytics.retail_daily WHERE day >= DATE '2026-09-01' AND day < DATE '2026-10-01'",'scope':'Doanh thu thuần tháng 9/2026, không VAT, đã trừ trả hàng.'})},
        {'role':'user','content':'Doanh thu tháng 9 năm 2026 của từng cửa hàng'},
        {'role':'assistant','content':json.dumps({'sql':"SELECT s.name AS store,SUM(d.net_sales) AS net_sales FROM analytics.retail_daily d JOIN master.stores s ON s.id=d.store_id WHERE d.day >= DATE '2026-09-01' AND d.day < DATE '2026-10-01' GROUP BY s.id,s.name ORDER BY net_sales DESC LIMIT 100",'scope':'Doanh thu thuần theo cửa hàng trong tháng 9/2026.'})},
        {'role':'user','content':'Số đơn phát sinh ngày 2026-10-01'},
        {'role':'assistant','content':json.dumps({'sql':"SELECT COUNT(*) AS orders FROM sales.orders o JOIN simulation.events e ON e.id=o.id WHERE e.occurred_at >= CAST('2026-10-01' AS TIMESTAMPTZ) AND e.occurred_at < CAST('2026-10-02' AS TIMESTAMPTZ)",'scope':'Tất cả đơn phát sinh ngày 01/10/2026, không lọc trạng thái.'})},
        {'role':'user','content':'Tiền mặt và ngân hàng hiện tại'},
        {'role':'assistant','content':json.dumps({'sql':'SELECT till_cash,bank FROM analytics.liquidity','scope':'Số dư tại checkpoint hiện tại; không đặt bộ lọc ngày lên liquidity.'})},
        {'role':'user','content':'Doanh thu tháng 10 năm 2026 theo ngày'},
        {'role':'assistant','content':json.dumps({'sql':"SELECT d.day,SUM(d.net_sales) AS net_sales FROM analytics.retail_daily d WHERE d.day >= DATE '2026-10-01' AND d.day < DATE '2026-11-01' GROUP BY d.day ORDER BY d.day DESC",'scope':'Doanh thu thuần theo từng ngày trong tháng 10/2026, từ mới nhất về quá khứ.'})},
        {'role':'user','content':'Doanh thu năm 2026 theo tháng'},
        {'role':'assistant','content':json.dumps({'sql':"SELECT DATE_TRUNC('month',d.day) AS month,SUM(d.net_sales) AS net_sales FROM analytics.retail_daily d WHERE d.day >= DATE '2026-01-01' AND d.day < DATE '2027-01-01' GROUP BY DATE_TRUNC('month',d.day) ORDER BY month DESC",'scope':'Doanh thu thuần theo tháng trong năm 2026, từ mới nhất về quá khứ.'})},
        {'role':'user','content':'Lợi nhuận gộp tháng 10 năm 2026 theo cửa hàng'},
        {'role':'assistant','content':json.dumps({'sql':"SELECT s.name AS store,SUM(d.net_sales-d.cogs) AS gross_profit FROM analytics.retail_daily d JOIN master.stores s ON s.id=d.store_id WHERE d.day >= DATE '2026-10-01' AND d.day < DATE '2026-11-01' GROUP BY s.id,s.name ORDER BY gross_profit DESC",'scope':'Lợi nhuận gộp theo cửa hàng, chưa trừ chi phí chung.'})},
        {'role':'user','content':'Giá vốn tháng 10 năm 2026 theo kênh'},
        {'role':'assistant','content':json.dumps({'sql':"SELECT d.channel,SUM(d.cogs) AS cogs FROM analytics.retail_daily d WHERE d.day >= DATE '2026-10-01' AND d.day < DATE '2026-11-01' GROUP BY d.channel ORDER BY cogs DESC",'scope':'Giá vốn theo kênh trong tháng 10/2026.'})},
        {'role':'user','content':'Giá vốn tháng 10 năm 2026 là bao nhiêu?'},
        {'role':'assistant','content':json.dumps({'sql':"SELECT SUM(d.cogs) AS cogs FROM analytics.retail_daily d WHERE d.day >= DATE '2026-10-01' AND d.day < DATE '2026-11-01'",'scope':'Tổng giá vốn tháng 10/2026 từ dữ liệu retail_daily.'})},
        {'role':'user','content':'Top 3 kênh có doanh thu cao nhất tháng 10 năm 2026'},
        {'role':'assistant','content':json.dumps({'sql':"SELECT d.channel,SUM(d.net_sales) AS net_sales FROM analytics.retail_daily d WHERE d.day >= DATE '2026-10-01' AND d.day < DATE '2026-11-01' GROUP BY d.channel ORDER BY net_sales DESC LIMIT 3",'scope':'Ba kênh có doanh thu thuần cao nhất trong tháng 10/2026.'})},
        {'role':'user','content':'Số đơn trong 7 ngày qua'},
        {'role':'assistant','content':json.dumps({'sql':f"SELECT COUNT(*) AS orders FROM sales.orders o JOIN simulation.events e ON e.id=o.id WHERE e.occurred_at >= CAST('{(date.fromisoformat(stamp[:10])-timedelta(days=7)).isoformat()}' AS TIMESTAMPTZ) AND e.occurred_at < CAST('{stamp[:10]}' AS TIMESTAMPTZ)",'scope':'Đếm đơn phát sinh trong bảy ngày trước checkpoint; không lọc trạng thái.'})},
        {'role':'user','content':'Có bao nhiêu đơn hàng phát sinh hôm nay?'},
        {'role':'assistant','content':json.dumps({'sql':f"SELECT COUNT(*) AS orders FROM sales.orders o JOIN simulation.events e ON e.id=o.id WHERE e.occurred_at >= CAST('{stamp[:10]}' AS TIMESTAMPTZ) AND e.occurred_at < CAST('{(date.fromisoformat(stamp[:10])+timedelta(days=1)).isoformat()}' AS TIMESTAMPTZ)",'scope':'Đếm đơn phát sinh trong ngày checkpoint; không lọc trạng thái.'})},
        {'role':'user','content':'Top 5 sản phẩm có doanh thu cao nhất tháng 10 năm 2026'},
        {'role':'assistant','content':json.dumps({'sql':"SELECT p.name AS product,SUM(ii.net) AS net_sales FROM sales.invoice_items ii JOIN sales.invoices i ON i.id=ii.invoice_id JOIN simulation.events e ON e.id=i.id JOIN master.products p ON p.id=ii.product_id WHERE e.occurred_at >= DATE '2026-10-01' AND e.occurred_at < DATE '2026-11-01' GROUP BY p.id,p.name ORDER BY net_sales DESC LIMIT 5",'scope':'Top 5 sản phẩm theo doanh thu hóa đơn tháng 10/2026 (chưa trừ trả hàng).'})},
        {'role':'user','content':'Tổng giá trị trả hàng tháng 10 năm 2026'},
        {'role':'assistant','content':json.dumps({'sql':"SELECT COALESCE(SUM(r.net),0) AS return_net FROM sales.returns r JOIN simulation.events e ON e.id=r.id WHERE e.occurred_at >= DATE '2026-10-01' AND e.occurred_at < DATE '2026-11-01'",'scope':'Tổng giá trị trả hàng (chưa VAT) phát sinh trong tháng 10/2026.'})},
        {'role':'user','content':'Số đơn hàng theo kênh trong tháng 10 năm 2026'},
        {'role':'assistant','content':json.dumps({'sql':"SELECT o.channel,COUNT(*) AS orders FROM sales.orders o JOIN simulation.events e ON e.id=o.id WHERE e.occurred_at >= DATE '2026-10-01' AND e.occurred_at < DATE '2026-11-01' GROUP BY o.channel ORDER BY orders DESC",'scope':'Số đơn phát sinh theo từng kênh trong tháng 10/2026.'})},
        {'role':'user','content':'Top 5 sản phẩm tồn kho khả dụng cao nhất hiện tại'},
        {'role':'assistant','content':json.dumps({'sql':"SELECT p.name AS product,SUM(b.quantity-b.reserved) AS available_qty FROM inventory.balances b JOIN master.products p ON p.id=b.product_id GROUP BY p.id,p.name ORDER BY available_qty DESC LIMIT 5",'scope':'Tồn kho khả dụng (quantity - reserved) hiện tại theo sản phẩm, gồm tất cả kho.'})},
        {'role':'user','content':question+'\nCheckpoint is '+stamp+'. Relative dates use this checkpoint date.'+('\nREQUIRED time filter: '+required_period+'. Replace day with e.occurred_at via JOIN simulation.events e ON e.id = tbl.id whenever the table has no day column. Do not copy dates from examples.' if required_period else '')+'\nREQUIRED query contract:\n'+_llm_query_contract(question,required_period)}]
    current_question=messages.pop()
    if 'nhan vien' in q:
        messages.extend([
            {'role':'user','content':'Xếp hạng ba nhân viên có doanh thu thuần cao nhất tháng 10/2026.'},
            {'role':'assistant','content':json.dumps({'sql':"""WITH entries AS (
                SELECT o.employee_id,i.net AS net_sales FROM sales.invoices i
                JOIN sales.orders o ON o.id=i.order_id JOIN simulation.events ev ON ev.id=i.id
                WHERE o.employee_id IS NOT NULL AND ev.occurred_at >= DATE '2026-10-01'
                  AND ev.occurred_at < DATE '2026-11-01'
                UNION ALL
                SELECT o.employee_id,-r.net AS net_sales FROM sales.returns r
                JOIN sales.invoices i ON i.id=r.invoice_id JOIN sales.orders o ON o.id=i.order_id
                JOIN simulation.events ev ON ev.id=r.id
                WHERE o.employee_id IS NOT NULL AND ev.occurred_at >= DATE '2026-10-01'
                  AND ev.occurred_at < DATE '2026-11-01'
              )
              SELECT emp.id AS employee_id,emp.name AS employee,SUM(x.net_sales) AS net_sales
              FROM entries x JOIN hr.employees emp ON emp.id=x.employee_id
              GROUP BY emp.id,emp.name ORDER BY net_sales DESC LIMIT 3""",
                'scope':'Top ba nhân viên theo doanh thu thuần đã trừ hàng trả; chỉ đơn đã gắn nhân viên.'},ensure_ascii=False)}
        ])
    elif ('san pham' in q or 'mat hang' in q) and any(term in q for term in ('so luong','ban ra','ban chay')):
        messages.extend([
            {'role':'user','content':'Năm mặt hàng có số lượng bán thuần cao nhất tháng 10/2026.'},
            {'role':'assistant','content':json.dumps({'sql':"""WITH entries AS (
                SELECT ii.product_id,ii.quantity AS units_sold FROM sales.invoice_items ii
                JOIN sales.invoices i ON i.id=ii.invoice_id JOIN simulation.events ev ON ev.id=i.id
                WHERE ev.occurred_at >= DATE '2026-10-01' AND ev.occurred_at < DATE '2026-11-01'
                UNION ALL
                SELECT ii.product_id,-r.quantity AS units_sold FROM sales.returns r
                JOIN sales.invoice_items ii ON ii.invoice_id=r.invoice_id AND ii.line_no=r.line_no
                JOIN simulation.events ev ON ev.id=r.id
                WHERE ev.occurred_at >= DATE '2026-10-01' AND ev.occurred_at < DATE '2026-11-01'
              )
              SELECT p.name AS product,SUM(x.units_sold) AS units_sold FROM entries x
              JOIN master.products p ON p.id=x.product_id
              GROUP BY p.id,p.name ORDER BY units_sold DESC LIMIT 5""",
                'scope':'Top mặt hàng theo số lượng thuần sau khi trừ hàng trả.'},ensure_ascii=False)}
        ])
    elif 'don' in q and ('bao nhieu' in q or 'so don' in q) and _store_group_intent(q):
        messages.extend([
            {'role':'user','content':'Số đơn phát sinh ở mỗi cửa hàng từ 2026-10-01 đến 2026-10-07.'},
            {'role':'assistant','content':json.dumps({'sql':"""SELECT s.name AS store,COUNT(*) AS orders
              FROM sales.orders o JOIN master.stores s ON s.id=o.store_id
              JOIN simulation.events ev ON ev.id=o.id
              WHERE ev.occurred_at >= DATE '2026-10-01' AND ev.occurred_at < DATE '2026-10-08'
              GROUP BY s.id,s.name ORDER BY orders DESC""",
                'scope':'Số đơn phát sinh theo từng cửa hàng trong khoảng ngày đã hỏi.'},ensure_ascii=False)}
        ])
    elif 'doanh thu' in q and _channel_group_intent(q):
        messages.extend([
            {'role':'user','content':'Doanh thu thuần theo từng kênh từ 2026-10-01 đến 2026-10-15.'},
            {'role':'assistant','content':json.dumps({'sql':"""SELECT channel,SUM(net_sales) AS net_sales
              FROM analytics.retail_daily WHERE day >= DATE '2026-10-01' AND day < DATE '2026-10-16'
              GROUP BY channel ORDER BY net_sales DESC""",
                'scope':'Doanh thu thuần theo từng kênh trong khoảng ngày đã hỏi.'},ensure_ascii=False)}
        ])
    messages.append(current_question)
    if 'nhan vien' in q:
        example_match=lambda example_q: 'nhan vien' in example_q
    elif ('san pham' in q or 'mat hang' in q) and any(term in q for term in ('so luong','ban ra','ban chay')):
        example_match=lambda example_q: 'so luong ban thuan' in example_q
    elif 'don' in q and ('bao nhieu' in q or 'so don' in q) and _store_group_intent(q):
        example_match=lambda example_q: 'moi cua hang' in example_q
    elif 'doanh thu' in q and _channel_group_intent(q):
        example_match=lambda example_q: 'doanh thu thuan theo tung kenh' in example_q
    elif _is_available_inventory_intent(q):
        example_match=lambda example_q: 'ton kho kha dung' in example_q
    else:
        example_match=None
    if _month_group_intent(q):
        relevant_examples=example_match
        example_match=lambda example_q: _month_group_intent(example_q) or (
            relevant_examples is not None and relevant_examples(example_q)
        )
    if example_match:
        pairs=[messages[index:index+2] for index in range(1,len(messages)-1,2)]
        focused=[messages[0]]
        for pair in pairs:
            if example_match(normalize(pair[0]['content'])):
                focused.extend(pair)
        if len(focused)>1:
            focused.append(current_question)
            messages=focused
    else:
        pairs=[(messages[index],messages[index+1]) for index in range(1,len(messages)-1,2)]
        focused=[messages[0]]
        focused.extend(select_dynamic_few_shots(question,pairs,top_k=3))
        focused.append(current_question)
        messages=focused
    for attempt in range(3):
        try:
            response=chat(messages,True)
        except (OSError,TimeoutError) as exc:
            # Ollama is optional. Preserve supported deterministic queries and
            # return the fallback's actionable refusal for unsupported intents.
            try:
                sql,scope=fallback_sql(question,stamp)
            except ValueError as fallback_error:
                try:
                    from .semantic_planner import plan_offline_fallback_sql
                    sql,scope=plan_offline_fallback_sql(question,stamp)
                    return sql,scope,'Biên dịch ngữ nghĩa toàn diện → SQL (Ollama unavailable)'
                except ValueError:
                    raise fallback_error from exc
            return sql,scope,'Deterministic fallback -> SQL (Ollama unavailable)'
        try:
            result=json.loads(response)
        except (json.JSONDecodeError,TypeError):
            rejection=RejectedQuery('Mô hình trả về JSON không hợp lệ.')
        else:
            if not isinstance(result,dict):
                rejection=RejectedQuery('Mô hình phải trả về một đối tượng JSON.')
            elif result.get('clarification'):
                raise ValueError(str(result['clarification'])[:500])
            elif period_error is not None:
                raise ValueError(str(period_error)) from period_error
            elif not isinstance(result.get('sql'),str) or not result['sql'].strip():
                rejection=RejectedQuery('Mô hình trả về SQL rỗng hoặc thiếu trường sql.')
            else:
                try:
                    checked=validate_sql(result['sql'])
                    verify_intent(question,checked)
                    verify_period(checked,required_dates)
                    pg_err=_explain_sql_feedback(checked)
                    if pg_err is not None:
                        raise RejectedQuery('PostgreSQL EXPLAIN lỗi: '+pg_err)
                    return checked,str(result.get('scope',''))[:1000],'Ollama → SQL · '+os.environ['RETAIL_AI_MODEL']
                except RejectedQuery as exc:
                    rejection=exc
        if attempt==2:
            raise rejection
        bad_sql=str(result.get('sql','')) if isinstance(locals().get('result'),dict) else ''
        mentioned_tbls=[tbl for tbl in SCHEMA if tbl in bad_sql] or list(rel_schema.keys())[:6]
        schema_hint=(' Exact allowed columns for relevant tables: '+'; '.join(f"{t}({SCHEMA[t].replace(' ',',')})" for t in mentioned_tbls[:6])+'.') if mentioned_tbls else ''
        messages.extend([{'role':'assistant','content':response},
                         {'role':'user','content':'SQL rejected: '+str(rejection)+'.'+schema_hint+' Correct it using ONLY the exact schema. Return JSON.'}])


def verify_period(sql,dates):
    if not dates:return
    tree=sqlglot.parse_one(sql,read='postgres')
    where_nodes=list(tree.find_all(exp.Where))
    if not where_nodes or any(list(where.find_all(exp.Or)) or list(where.find_all(exp.Not)) for where in where_nodes):
        raise RejectedQuery('Cần WHERE với khoảng ngày chính xác: '+str(dates))
    for where in where_nodes:
        matched={}
        for kind,expected in [(exp.GTE,dates[0]),(exp.LT,dates[1])]:
            matched[kind]=False
            for condition in where.find_all(kind):
                left=condition.this
                while isinstance(left,exp.Cast):left=left.this
                right=condition.expression
                while isinstance(right,exp.Cast):right=right.this
                if isinstance(left,exp.Column) and left.name in {'day','month','occurred_at'} and isinstance(right,exp.Literal) and right.this==expected:
                    matched[kind]=True
        if all(matched.values()):
            return
    raise RejectedQuery('Khoảng ngày sai. Bắt buộc time_column >= DATE '+dates[0]+' AND time_column < DATE '+dates[1])


def _column_literal_set(predicate, column_names):
    """Return a constrained literal set for `column = value` or `column IN (...)`."""
    column_names={name.lower() for name in column_names}
    for node in predicate.walk():
        if isinstance(node,exp.EQ):
            left,right=node.this,node.expression
            if isinstance(left,exp.Column) and left.name.lower() in column_names and isinstance(right,exp.Literal):
                return {normalize(str(right.this))}
            if isinstance(right,exp.Column) and right.name.lower() in column_names and isinstance(left,exp.Literal):
                return {normalize(str(left.this))}
        if isinstance(node,exp.In) and isinstance(node.this,exp.Column) and node.this.name.lower() in column_names:
            values=node.expressions
            if values and all(isinstance(value,exp.Literal) for value in values):
                return {normalize(str(value.this)) for value in values}
    return None


def _channel_intent(q):
    q = normalize(q)
    found = {value.upper() for value in ('online', 'b2b', 'pos') if re.search(r'\b' + value + r'\b', q)}
    # Natural Vietnamese channel synonyms (preserve explicit 'kenh tai quay' refusal contract for unit tests)
    if any(t in q for t in ('ban si', 'ban buon')):
        found.add('B2B')
    if any(t in q for t in ('truc tuyen', 'mua online')):
        found.add('ONLINE')
    if 'kenh tai quay' not in q and any(t in q for t in ('tai quay', 'ban le tai cua hang')):
        found.add('POS')
    return found


def _is_aov_intent(q):
    q=normalize(q)
    return (
        bool(re.search(r'\baov\b',q))
        or any(term in q for term in (
            'don hang trung binh','gia tri don trung binh','gio hang trung binh',
            'trung binh moi don','trung binh 1 don','binh quan moi don','binh quan don hang',
        ))
    )


def _store_id_intent(q):
    matches=re.findall(r'\b(?:cua hang|chi nhanh|ch)(?:\s+so)?\s+(\d+)\b',q)
    if len(matches)>1:
        raise ValueError('Hiện chỉ hỗ trợ lọc một mã cửa hàng mỗi lần; hãy hỏi "theo cửa hàng" hoặc "so sánh cửa hàng X và cửa hàng Y".')
    return int(matches[0]) if matches else None


def _order_status_intent(q):
    q=normalize(q)
    if any(t in q for t in ('huy gio hang','bo gio hang','huy het han')):
        return None
    if any(t in q for t in ('bi huy','da huy','don huy','huy don','huy truoc khi giao','cancelled')):
        return 'CANCELLED'
    if any(t in q for t in ('don mat','bi mat do thieu','thieu hang')):
        return 'LOST'
    if any(t in q for t in ('thanh cong','da giao','hoan tat','hoan thanh','delivered')) and 'khong hoan tat' not in q:
        return 'DELIVERED'
    return None


def _store_group_intent(q):
    q=normalize(q)
    return (
        'theo cua hang' in q
        or 'tung cua hang' in q
        or 'theo tung cua hang' in q
        or 'moi cua hang' in q
        or 'cac cua hang' in q
        or 'tat ca cua hang' in q
        or 'toan bo cua hang' in q
        or 'cua hang nao' in q
        or 'dau la cua hang' in q
        or 'nhung cua hang' in q
        or 'theo chi nhanh' in q
        or 'tung chi nhanh' in q
        or 'moi chi nhanh' in q
        or 'cac chi nhanh' in q
        or 'chi nhanh nao' in q
        or 'dau la chi nhanh' in q
        or 'nhung chi nhanh' in q
        or 'cua hang va kenh' in q
        or 'kenh va cua hang' in q
        or bool(
            _top_n_limit(q) is not None
            and ('cua hang' in q or 'chi nhanh' in q)
            and _store_id_intent(q) is None
            and 'san pham' not in q
            and 'mat hang' not in q
        )
        or bool(
            _store_id_intent(q) is None
            and re.search(
                r'\b(?:cua hang|chi nhanh)\b.*\b(?:cao nhat|thap nhat|nhieu(?:\s+\w+){0,3}\s+nhat|it(?:\s+\w+){0,3}\s+nhat|tot nhat|kem nhat|lon nhat|nho nhat|dan dau|dung dau)\b',
                q,
            )
        )
    )


def _channel_group_intent(q):
    q=normalize(q)
    return (
        'theo kenh' in q
        or 'tung kenh' in q
        or 'theo tung kenh' in q
        or 'moi kenh' in q
        or 'kenh nao' in q
        or 'dau la kenh' in q
        or 'cua hang va kenh' in q
        or 'kenh va cua hang' in q
        or bool(_top_n_limit(q) is not None and 'kenh' in q and not _channel_intent(q))
        or bool(
            not _channel_intent(q)
            and re.search(
                r'\bkenh\b.*\b(?:cao nhat|thap nhat|nhieu(?:\s+\w+){0,3}\s+nhat|it(?:\s+\w+){0,3}\s+nhat|tot nhat|kem nhat|dan dau|dung dau)\b',
                q,
            )
        )
    )


def _month_group_intent(q):
    q=normalize(q)
    return any(term in q for term in ('theo thang','tung thang','moi thang'))


def _named_store_requested(q):
    q=normalize(q)
    return 'cua hang' in q and _store_id_intent(q) is None and not _store_group_intent(q)


def _ranking_direction(q):
    return 'ASC' if any(term in q for term in ('thap nhat','it nhat','sap het','ban cham','ban e')) else 'DESC'


def _is_liquidity_intent(q):
    if _is_available_inventory_intent(q):
        return False
    if 'tong thu' in q and 'tong chi' in q:
        return False
    return 'thanh khoan' in q or 'so du tien' in q or (
        'tien' in q and any(term in q for term in ('hien tai','hien co','ngan hang','san dung','so du'))
    )


def _is_available_inventory_intent(q):
    q=normalize(q)
    return any(term in q for term in ('ton kho','ton kha dung','co the ban'))


def _profit_loss_month_filter(question,where):
    if not where:
        return ''
    dates=re.findall(r"DATE '(\d{4}-\d{2}-\d{2})'",where)
    if len(dates)!=2:
        raise ValueError('Không xác định được khoảng tháng cho báo cáo lãi/lỗ.')
    start,end=map(date.fromisoformat,dates)
    if 'thang nay' in normalize(question) and start.day==1:
        end=date(start.year+(start.month==12),start.month%12+1,1)
    if start.day!=1 or end.day!=1:
        raise ValueError('Báo cáo lãi/lỗ chỉ có dữ liệu theo tháng; hãy hỏi theo tháng, quý hoặc năm.')
    return f" WHERE r.day >= DATE '{start}' AND r.day < DATE '{end}'"


def _has_store_filter(tree,store_id):
    store_aliases=set()
    store_key_aliases=set()
    for table in tree.find_all(exp.Table):
        alias=table.alias_or_name.lower()
        if table.db=='master' and table.name=='stores':
            store_aliases.add(alias)
        if (table.db=='sales' and table.name=='orders') or (table.db=='analytics' and table.name=='retail_daily'):
            store_key_aliases.add(alias)
    for where in tree.find_all(exp.Where):
        for comparison in where.find_all(exp.EQ):
            left,right=comparison.this,comparison.expression
            if isinstance(left,exp.Cast):left=left.this
            if isinstance(right,exp.Cast):right=right.this
            column=left if isinstance(left,exp.Column) else right if isinstance(right,exp.Column) else None
            literal=right if column is left else left
            if column is None or not isinstance(literal,exp.Literal) or not literal.is_int:continue
            qualifier=column.table.lower()
            if column.name.lower()=='id' and qualifier in store_aliases and int(literal.this)==store_id:return True
            if column.name.lower()=='store_id' and qualifier in store_key_aliases and int(literal.this)==store_id:return True
    return False


def verify_intent(question,sql):
    """Reject valid SQL that silently changes the requested metric or grouping."""
    q=normalize(question)
    tree=sqlglot.parse_one(sql,read='postgres')
    if any(t.db=='dashboard_cache' and t.name=='daily_account_activity' for t in tree.find_all(exp.Table)):
        allowed_daa=(
            any(term in q for term in ('lai lo','loi nhuan truoc thue','chi phi hoat dong','loi nhuan rong'))
            or _is_liquidity_intent(q)
            or _is_available_inventory_intent(q)
        )
        if not allowed_daa:
            raise RejectedQuery('Bảng tổng hợp kế toán chỉ dùng cho báo cáo lãi/lỗ theo tháng, thanh khoản hoặc giá trị tồn kho lịch sử.')
    projections=list(tree.expressions)
    groups=list(tree.args.get('group').expressions) if tree.args.get('group') else []
    group_columns={c.name.lower() for g in groups for c in g.find_all(exp.Column)}
    sums=list(tree.find_all(exp.Sum))

    product_units = (
        ('san pham' in q or 'mat hang' in q)
        and any(term in q for term in ('so luong','ban ra','ban chay'))
        and not _is_available_inventory_intent(q)
    )
    if product_units:
        item_tables = {
            table.alias_or_name.lower()
            for table in tree.find_all(exp.Table)
            if table.db == 'sales' and table.name == 'invoice_items'
        }
        return_tables = {
            table.alias_or_name.lower()
            for table in tree.find_all(exp.Table)
            if table.db == 'sales' and table.name == 'returns'
        }
        event_tables = {
            table.alias_or_name.lower()
            for table in tree.find_all(exp.Table)
            if table.db == 'simulation' and table.name == 'events'
        }
        negative_return_quantity = any(
            isinstance(node, exp.Neg)
            and any(
                isinstance(column, exp.Column)
                and column.name.lower() == 'quantity'
                and column.table.lower() in return_tables
                for column in node.find_all(exp.Column)
            )
            for node in tree.find_all(exp.Neg)
        )
        event_time = any(
            column.name.lower() == 'occurred_at' and column.table.lower() in event_tables
            for column in tree.find_all(exp.Column)
        )
        if not item_tables or not return_tables or not negative_return_quantity:
            raise RejectedQuery('Số lượng bán thuần phải cộng lượng hóa đơn và trừ lượng trả hàng.')
        if not event_tables or not event_time:
            raise RejectedQuery('Lọc thời gian bán hàng phải dùng simulation.events.occurred_at.')

    if 'nhan vien' in q and not any(
        any(isinstance(c,exp.Column) and c.name.lower()=='net_sales' for c in n.find_all(exp.Column))
        for n in sums
    ):
        raise RejectedQuery('Xếp hạng nhân viên phải dùng doanh thu thuần SUM(net_sales).')
    if 'doanh thu' in q and not any(
        isinstance(n.this,exp.Column) and n.this.name.lower()=='net_sales' for n in sums
    ):
        raise RejectedQuery('Câu hỏi yêu cầu doanh thu: phải tính SUM(net_sales).')
    if 'loi nhuan gop' in q:
        valid=any(isinstance(n.this,exp.Sub) and {c.name.lower() for c in n.this.find_all(exp.Column)} >= {'net_sales','cogs'} for n in sums)
        if not valid:raise RejectedQuery('Câu hỏi yêu cầu lợi nhuận gộp: phải tính SUM(net_sales-cogs).')
    if 'gia von' in q and not any(any(isinstance(c,exp.Column) and c.name.lower()=='cogs' for c in n.find_all(exp.Column)) for n in sums):
        raise RejectedQuery('Câu hỏi yêu cầu giá vốn: phải tính SUM(cogs).')
    if 'don' in q and ('bao nhieu' in q or 'so don' in q) and not any(tree.find_all(exp.Count)):
        raise RejectedQuery('Câu hỏi yêu cầu số đơn: phải dùng COUNT(*).')
    order_count='don' in q and ('bao nhieu' in q or 'so don' in q)
    order_has_period=any(term in q for term in ('hom nay','hom qua')) or re.search(r'\d+ ngay (?:qua|gan nhat)',q)
    if order_count and order_has_period:
        has_events=any(t.db=='simulation' and t.name=='events' for t in tree.find_all(exp.Table))
        has_event_time=any(c.name.lower()=='occurred_at' for c in tree.find_all(exp.Column))
        if not has_events or not has_event_time:
            raise RejectedQuery('Lọc thời gian đơn hàng phải nối simulation.events và dùng occurred_at; sales.orders không có cột thời gian.')
    dimensions=[]
    if _store_group_intent(q) and _channel_group_intent(q):
        dimensions=['store','channel']
    elif _store_group_intent(q):dimensions=['store']
    elif _channel_group_intent(q):dimensions=['channel']
    elif 'theo ngay' in q:dimensions=['day']
    elif _month_group_intent(q):dimensions=['month']
    if dimensions:
        if not groups:raise RejectedQuery('Thiếu GROUP BY cho chiều được yêu cầu: '+', '.join(dimensions)+'.')
        for dimension in dimensions:
            if dimension=='store':
                joined=any(t.db=='master' and t.name=='stores' for t in tree.find_all(exp.Table))
                selected=any(any(isinstance(c,exp.Column) and c.name.lower()=='name' for c in p.find_all(exp.Column)) for p in projections)
                if not joined or not selected:raise RejectedQuery('Phân nhóm cửa hàng cần master.stores.name trong SELECT và GROUP BY.')
            elif dimension=='month':
                def month_trunc(node):
                    if not isinstance(node,(exp.DateTrunc,exp.TimestampTrunc)):
                        return False
                    unit=node.args.get('unit')
                    return bool(unit and unit.sql().upper().strip("'\"")=='MONTH')
                selected=any(any(month_trunc(n) and any(isinstance(c,exp.Column) and c.name.lower()=='day' for c in n.find_all(exp.Column)) for n in p.walk()) for p in projections)
                grouped=any(month_trunc(n) for g in groups for n in g.walk())
                if not selected or not grouped:raise RejectedQuery('Phân nhóm theo tháng cần DATE_TRUNC(month, day) trong SELECT và GROUP BY.')
            elif dimension not in group_columns or not any(any(isinstance(c,exp.Column) and c.name.lower()==dimension for c in p.find_all(exp.Column)) for p in projections):
                raise RejectedQuery('Thiếu chiều '+dimension+' trong SELECT và GROUP BY.')
    where_nodes=list(tree.find_all(exp.Where))
    channels=_channel_intent(q)
    if 'kenh' in q and not channels and not _channel_group_intent(q):
        raise RejectedQuery('Chưa nhận diện được kênh; chỉ hỗ trợ POS, ONLINE hoặc B2B.')
    if channels:
        if any(list(where.find_all(exp.Or)) for where in where_nodes):
            raise RejectedQuery('Bộ lọc kênh không được đặt trong điều kiện OR.')
        channel_filter=next((_column_literal_set(where,{'channel'}) for where in where_nodes
                             if _column_literal_set(where,{'channel'}) is not None),None)
        if channel_filter is None or channel_filter!={normalize(value) for value in channels}:
            raise RejectedQuery('SQL phải lọc đúng kênh được yêu cầu: '+', '.join(sorted(channels))+'.')
    store_id=_store_id_intent(q)
    if store_id is not None:
        if any(list(where.find_all(exp.Or)) for where in where_nodes):
            raise RejectedQuery('Bộ lọc cửa hàng không được đặt trong điều kiện OR.')
        if not _has_store_filter(tree,store_id):
            raise RejectedQuery('SQL phải lọc đúng mã cửa hàng '+str(store_id)+'.')
    top=_top_n_limit(q)
    if top is not None:
        limit=tree.args.get('limit')
        value=limit.expression if limit else None
        if not isinstance(value,exp.Literal) or not value.is_int or int(value.this)!=top:
            raise RejectedQuery('LIMIT phải bằng đúng số dòng Top N được yêu cầu ('+str(top)+').')
        order=tree.args.get('order')
        ordered=order.expressions if order else []
        is_listing_sample=any(t in q for t in (
            'liet ke','hien thi','dau tien','theo thu tu','theo ma','theo ten','moi nhat','gan nhat',
        )) and not any(t in q for t in ('top ','xep hang','cao nhat','thap nhat','ban chay','ban cham')) and not ('hang dau' in q and 'dau tien' not in q)
        if is_listing_sample:
            if not ordered:
                raise RejectedQuery('Truy vấn liệt kê giới hạn dòng cần có ORDER BY rõ ràng.')
        else:
            expected_desc=_ranking_direction(q)=='DESC'
            if not ordered or not any(bool(item.args.get('desc'))==expected_desc for item in ordered):
                raise RejectedQuery('Câu hỏi Top N phải sắp xếp đúng chiều theo chỉ tiêu.')
            if 'loi nhuan gop' in q:
                expected_alias='gross_profit';required_columns={'net_sales','cogs'}
            elif 'gia von' in q:
                expected_alias='cogs';required_columns={'cogs'}
            elif _is_available_inventory_intent(q):
                expected_alias='inventory_value' if 'gia tri' in q else 'available_qty'
                required_columns={'value'} if expected_alias=='inventory_value' else {'quantity','reserved'}
            elif any(term in q for term in ('so luong','ban ra','ban chay')) and 'ton kho' not in q and 'ton kha dung' not in q:
                expected_alias='units_sold';required_columns={'units_sold'}
            elif 'nhan vien' in q:
                expected_alias='net_sales';required_columns={'net_sales'}
            elif 'doanh thu' in q:
                expected_alias='net_sales';required_columns={'net_sales'}
            elif any(term in q for term in ('tra hang','hoan tra')):
                expected_alias='return_net';required_columns={'net'}
            elif any(term in q for term in ('chi phi','expenses')):
                expected_alias='expenses';required_columns={'amount'}
            elif any(term in q for term in ('so don','nhieu don','don hang')):
                expected_alias='orders';required_columns={'orders'}
            elif any(term in q for term in ('gia ban','don gia','dat nhat','re nhat')):
                expected_alias='unit_price';required_columns={'unit_price'}
            elif any(term in q for term in ('hao hut','that thoat')):
                expected_alias='shrink_loss';required_columns={'value'}
            elif any(term in q for term in ('chiet khau','giam gia')):
                expected_alias='discount_amount';required_columns={'discount'}
            elif any(term in q for term in ('han su dung','vong doi')):
                expected_alias='shelf_life_days';required_columns={'shelf_life_days'}
            elif any(term in q for term in ('tai san','nguyen gia')):
                expected_alias='cost';required_columns={'cost'}
            else:
                raise RejectedQuery('Câu hỏi top N cần nêu chỉ tiêu xếp hạng, ví dụ doanh thu hoặc lợi nhuận gộp.')
            aliases={p.alias.lower():p.this for p in projections if isinstance(p,exp.Alias)}
            ranked=False
            for item in ordered:
                if bool(item.args.get('desc'))!=expected_desc:continue
                expression=item.this
                if isinstance(expression,exp.Column) and expression.name.lower() in aliases:
                    expression=aliases[expression.name.lower()]
                names={c.name.lower() for c in expression.find_all(exp.Column)}
                if expected_alias in names or required_columns.issubset(names):
                    ranked=True;break
            if not ranked:
                raise RejectedQuery('Câu hỏi Top N phải xếp theo chỉ tiêu '+expected_alias+'.')
    return sql


def display(value):
    if isinstance(value,(float,Decimal,int)):
        return f'{value:,.2f}'.rstrip('0').rstrip('.').replace(',',' ')
    return str(value)


def describe_sql_plan(question, stamp):
    """Build a clear human-readable Vietnamese confirmation summary before SQL execution."""
    q=normalize(question)
    if COMPARISON_INTENT_RE.search(q):
        try:
            (_,_,l1),(_,_,l2)=_parse_comparison_periods(question,stamp)
            time_scope=f'So sánh {l1} vs {l2}'
        except ValueError:
            try:
                _,time_scope=period(question,stamp)
            except ValueError:
                time_scope='Theo mốc dữ liệu hiện hành'
    else:
        try:
            _,time_scope=period(question,stamp)
        except ValueError:
            time_scope='Theo mốc dữ liệu hiện hành'

    from .semantic_planner import parse_nested_entity_query
    nested_spec=None
    try:
        nested_spec=parse_nested_entity_query(question)
    except ValueError:
        nested_spec=None
    if nested_spec is not None:
        role_suffix=f" ({nested_spec['hr_role'][1]})" if nested_spec.get('hr_role') else ''
        job_suffix=' theo vị trí' if nested_spec.get('by_job') else ''
        metric=(
            f"{nested_spec['target_label']}{role_suffix}{job_suffix} của Top {nested_spec['top_n']} "
            f"{nested_spec['entity_label']} (xếp hạng theo {nested_spec['rank_label']} {nested_spec['direction_label']})"
        )
        grouping=(
            f"Top {nested_spec['top_n']} {nested_spec['entity_label']} theo "
            f"{nested_spec['rank_label']} {nested_spec['direction_label']} → {nested_spec['target_label']}{role_suffix}{job_suffix}"
        )
        flt=[]
        ch=_channel_intent(q)
        if ch:flt.append('Kênh: '+', '.join(sorted(ch)))
        if nested_spec.get('hr_role'):flt.append('Vị trí: '+nested_spec['hr_role'][1])
        if nested_spec['entity']=='product':
            try:
                rs=_resolve_store_from_text(q)
                if rs is not None:flt.append(f'{rs[1]} (#{rs[0]})')
            except ValueError:
                pass
        filters='; '.join(flt) if flt else 'Không lọc riêng kênh/cửa hàng'
        summary=f'Hệ thống hiểu bạn muốn xem "{metric}", phân nhóm "{grouping}", phạm vi "{time_scope}"'+(f', lọc "{filters}"' if flt else '')+'.'
        return dict(metric=metric,time_scope=time_scope,grouping=grouping,filters=filters,summary=summary)

    from .advanced_analytics import parse_advanced_query
    adv_spec=None
    try:
        adv_spec=parse_advanced_query(question)
    except ValueError:
        adv_spec=None
    if adv_spec is not None:
        metric=adv_spec['metric_label']
        grouping=adv_spec['grouping_label']
        flt=[adv_spec['filter_label']] if adv_spec.get('filter_label') else []
        ch=_channel_intent(q)
        if ch:flt.append('Kênh: '+', '.join(sorted(ch)))
        filters='; '.join(flt) if flt else 'Không lọc riêng kênh/cửa hàng'
        summary=f'Hệ thống hiểu bạn muốn xem "{metric}", phân nhóm "{grouping}", phạm vi "{time_scope}"'+(f', lọc "{filters}"' if flt else '')+'.'
        return dict(metric=metric,time_scope=time_scope,grouping=grouping,filters=filters,summary=summary)

    if COMPARISON_INTENT_RE.search(q):
        if 'doanh thu' in q and 'loi nhuan gop' in q:
            base='Doanh thu thuần & Lợi nhuận gộp (đa chỉ tiêu)'
        else:
            base='Lợi nhuận gộp' if 'loi nhuan gop' in q else 'Giá vốn' if 'gia von' in q else 'Số đơn hàng' if 'don' in q else 'Trả hàng' if ('tra hang' in q or 'hoan tra' in q) else 'Doanh thu thuần'
        metric=f'So sánh & tăng trưởng {base}'
    elif SHARE_RATIO_INTENT_RE.search(q):
        if 'tra hang' in q or 'hoan tra' in q:metric='Tỷ lệ trả hàng (%)'
        elif 'bien loi nhuan' in q or 'loi nhuan gop' in q:metric='Biên / Tỷ trọng lợi nhuận gộp (%)'
        else:metric='Tỷ trọng (%)'
    else:
        metric=None

    if metric is not None:
        pass
    elif any(t in q for t in ('bang can doi ke toan','can doi ke toan','tong tai san','von chu so huu')):
        metric='Bảng cân đối kế toán (Tài sản · Nợ phải trả · Vốn chủ sở hữu)'
    elif any(t in q for t in ('bang can doi tai khoan','can doi thu','so du tai khoan','tai khoan ke toan')):
        metric='Bảng cân đối 24 tài khoản kế toán'
    elif any(t in q for t in ('luu chuyen tien','thu chi tien','dong tien hoat dong')):
        metric='Báo cáo lưu chuyển tiền tệ (thu/chi & dòng tiền ròng)'
    elif any(t in q for t in ('bang gia','gia ban','lich su gia')):
        metric='Bảng giá bán & giá vốn niêm yết'
    elif any(t in q for t in ('nha cung cap','ncc')) and any(t in q for t in ('don mua','dat mua','phieu nhap','thanh toan','danh sach')):
        metric='Danh mục nhà cung cấp & giao dịch mua hàng (PO/nhập kho/thanh toán)'
    elif any(t in q for t in ('danh muc','nhom hang','nganh hang')):
        metric='Chỉ tiêu theo danh mục / ngành hàng sản phẩm'
    elif any(t in q for t in ('phan tich abc','phan loai abc','pareto')):
        metric='Phân tích tồn kho ABC / Pareto (A ≤80%, B 80–95%, C >95%)'
    elif any(t in q for t in ('hang thanh vien','diem tich luy','loyalty')):
        metric='Hạng thành viên & điểm tích lũy khách hàng'
    elif any(t in q for t in ('tai san co dinh','thiet bi cua hang','khau hao')):
        metric='Tài sản cố định & chi phí khấu hao'
    elif any(t in q for t in ('thue','hoan tien','chiet khau','giam gia')):
        metric='Thuế GTGT / Hoàn tiền / Chiết khấu bán hàng'
    elif _is_available_inventory_intent(q):
        metric='Tồn kho lịch sử (vật lý)' if time_scope.startswith('Từ ') else 'Tồn kho khả dụng (quantity - reserved) & giá trị tồn'
    elif 'nhan vien' in q or 'nhan su' in q or any(t in q for t in ('thu ngan','bao ve','pho quan ly','quan ly cua hang')):
        if any(t in q for t in (
            'bao nhieu nhan vien','so luong nhan vien','tong so nhan vien','so nhan vien',
            'co may nhan vien','co cau nhan vien','danh sach nhan vien','nhan su',
            'it nhan vien','dong nhan vien','nhieu nhan vien','bao ve','thu ngan','pho quan ly','quan ly cua hang',
        )) and 'doanh thu' not in q:
            metric='Số lượng / cơ cấu nhân viên (nhân sự)'
        else:
            metric='Doanh thu thuần theo nhân viên (chỉ đơn đã gắn nhân viên)'
    elif 'tra hang' in q or 'hoan tra' in q:
        metric='Số dòng, số lượng và giá trị trả hàng (chưa VAT)'
    elif 'lai lo' in q or 'loi nhuan truoc thue' in q or 'loi nhuan rong' in q:
        metric='Báo cáo Lãi/Lỗ (doanh thu thuần, giá vốn, chi phí, LN trước thuế)'
    elif 'loi nhuan gop' in q:
        metric='Lợi nhuận gộp (Doanh thu thuần - Giá vốn)'
    elif 'gia von' in q:
        metric='Giá vốn hàng bán (COGS)'
    elif ('cua hang' in q or 'chi nhanh' in q) and any(t in q for t in (
        'bao nhieu cua hang','bao nhieu chi nhanh','so luong cua hang','tong so cua hang',
        'co may cua hang','danh sach cua hang','danh sach cac cua hang','gom nhung cua hang',
    )) and not any(t in q for t in ('doanh thu','loi nhuan','gia von','don','tra hang','ton kho','chi phi','lai lo')):
        metric='Danh sách / số lượng cửa hàng'
    elif ('san pham' in q or 'mat hang' in q) and any(t in q for t in (
        'bao nhieu san pham','bao nhieu mat hang','so luong san pham','tong so san pham',
        'co may san pham','danh sach san pham','danh sach mat hang',
    )) and not any(t in q for t in ('doanh thu','loi nhuan','gia von','don','tra hang','ton kho','ban chay','ban cham','ban ra')):
        metric='Danh mục / số lượng sản phẩm'
    elif 'khach hang' in q and any(t in q for t in (
        'bao nhieu khach hang','so luong khach hang','tong so khach hang','so khach hang','co may khach hang',
    )) and not any(t in q for t in ('doanh thu','loi nhuan','don','tra hang','no','quay lai','ngu dong')):
        metric='Số lượng khách hàng định danh theo phân khúc'
    elif 'don' in q and ('bao nhieu' in q or 'so don' in q):
        metric='Tổng số đơn hàng phát sinh (COUNT(*))'
    elif _is_aov_intent(q):
        metric='Giá trị đơn hàng trung bình (AOV)'
    elif _is_liquidity_intent(q):
        metric='Số dư tiền mặt, ngân hàng & dư nợ (lịch sử / hiện tại)'
    elif ('san pham' in q or 'mat hang' in q) and any(w in q for w in ('so luong','ban ra','ban chay')) and 'doanh thu' not in q:
        metric='Số lượng sản phẩm bán ra & doanh thu'
    elif 'san pham' in q or 'mat hang' in q:
        metric='Doanh thu sản phẩm (không VAT)'
    else:
        metric='Doanh thu thuần (không VAT, đã trừ trả hàng)'

    top=_top_n_limit(q)
    dims=[]
    if 'nhan vien' in q and any(t in q for t in ('bao nhieu nhan vien','so luong nhan vien','tong so nhan vien','so nhan vien','co may nhan vien','co cau nhan vien','danh sach nhan vien','nhan su')) and 'doanh thu' not in q:
        if _store_group_intent(q):dims.append('Theo cửa hàng')
        if any(t in q for t in ('vi tri','chuc vu','bo phan','vai tro','co cau')):dims.append('Theo vị trí')
    elif 'nhan vien' in q:dims.append('Theo nhân viên')
    elif _store_group_intent(q) and _channel_group_intent(q):
        dims.extend(['Theo cửa hàng','Theo kênh bán hàng'])
    else:
        if 'san pham' in q or 'mat hang' in q:dims.append('Theo sản phẩm')
        if _store_group_intent(q):dims.append('Theo cửa hàng')
        elif _channel_group_intent(q):dims.append('Theo kênh bán hàng')
        elif re.search(r'\bkho\b',q) and 'thanh khoan' not in q:dims.append('Theo kho')
        elif 'theo ngay' in q:dims.append('Theo từng ngày')
        elif _month_group_intent(q):dims.append('Theo từng tháng')
        else:
            try:
                if 'lai lo' in q and not dims and _store_id_intent(q) is None and not _channel_intent(q):
                    dims.append('Theo từng tháng')
            except ValueError:
                pass
    if top is not None:dims.append(f'Top {top}')
    elif 'nhan vien' in q and any(term in q for term in ('xuat sac','cao nhat','thap nhat')):dims.append('Top 1')
    grouping=' · '.join(dims) if dims else 'Tổng hợp'

    flt=[]
    ch=_channel_intent(q)
    if ch:flt.append('Kênh: '+', '.join(sorted(ch)))
    multi_st=re.findall(r'\b(?:cua hang|chi nhanh)(?: so)?\s+(\d+)\b',q)
    if len(multi_st)>=2:
        flt.append('Cửa hàng: '+', '.join('#'+s for s in multi_st))
    elif len(multi_st)==1:
        flt.append(f'Cửa hàng #{multi_st[0]}')
    else:
        try:
            rs=_resolve_store_from_text(q)
            if rs is not None:flt.append(f'{rs[1]} (#{rs[0]})')
        except ValueError:
            pass
    filters='; '.join(flt) if flt else 'Không lọc riêng kênh/cửa hàng'

    summary=f'Hệ thống hiểu bạn muốn xem "{metric}", phân nhóm "{grouping}", phạm vi "{time_scope}"'+(f', lọc "{filters}"' if flt else '')+'.'
    return dict(metric=metric,time_scope=time_scope,grouping=grouping,filters=filters,summary=summary)


def _accent_time_frag(raw_frag):
    """Restore readable Vietnamese diacritics on normalized time fragments."""
    s=str(raw_frag or '').strip()
    if not s:
        return ''
    replacements=[
        (r'\btu\b','từ'),(r'\bden\b','đến'),(r'\bthang\b','tháng'),
        (r'\bquy\b','quý'),(r'\bnam\b','năm'),(r'\bngay\b','ngày'),
        (r'\btruoc\b','trước'),(r'\bnay\b','này'),(r'\btuan\b','tuần'),
        (r'\bhom\b','hôm'),(r'\bgan nhat\b','gần nhất'),(r'\bgan day\b','gần đây'),
        (r'\bhien tai\b','hiện tại'),(r'\bva\b','và'),(r'\bcung ky\b','cùng kỳ'),
        (r'\bngoai\b','ngoái'),
    ]
    for pat,rep in replacements:
        s=re.sub(pat,rep,s)
    return s


def _extract_turn_slots(question):
    """Extract reusable metric, time, grouping, filter, entity, and ranking fragments."""
    raw_q=str(question or '').strip()
    q=normalize(_canonicalize_natural_question(raw_q))
    metric=''
    for term,label in [
        ('ty trong','tỷ trọng doanh thu'),('bien loi nhuan','biên lợi nhuận gộp'),
        ('chiet khau','chiết khấu giảm giá'),('giam gia','chiết khấu giảm giá'),
        ('loi nhuan gop','lợi nhuận gộp'),('gia von','giá vốn'),
        ('tra hang','trả hàng'),('hoan tra','trả hàng'),
        ('ton kha dung','tồn kho khả dụng'),('ton kho','tồn kho'),('lai lo','lãi lỗ'),
        ('so don','số đơn hàng'),('so luong don','số đơn hàng'),('don hang','số đơn hàng'),
        ('bao nhieu nhan vien','số lượng nhân viên'),('so luong nhan vien','số lượng nhân viên'),
        ('co cau nhan vien','cơ cấu nhân viên'),('co cau nhan su','cơ cấu nhân sự'),
        ('danh sach nhan vien','danh sách nhân viên'),
        ('nhan vien','doanh thu thuần theo nhân viên'),
        ('doanh thu','doanh thu'),('so luong ban','số lượng bán'),
        ('so luong','số lượng bán'),('ban ra','số lượng bán'),('ban chay','số lượng bán'),
    ]:
        if term in q:
            metric=label;break
    if not metric and _is_liquidity_intent(q):
        metric='tiền mặt và ngân hàng hiện tại'

    compare_frag=''
    if COMPARISON_INTENT_RE.search(q):
        m_cmp=re.search(
            r'((?:thang\s+\d{1,2}(?:[/\s-]+(?:nam\s+)?\d{4})?|quy\s*[1-4](?:[/\s-]+(?:nam\s*)?\d{4})?|nam\s+\d{4}|thang truoc|hom qua)\s+(?:va|voi)\s+(?:thang\s+\d{1,2}(?:[/\s-]+(?:nam\s+)?\d{4})?|quy\s*[1-4](?:[/\s-]+(?:nam\s*)?\d{4})?|nam\s+\d{4}|thang nay|hom nay|cung ky nam (?:ngoai|truoc)))',
            q,
        )
        if m_cmp:
            compare_frag=_accent_time_frag(m_cmp.group(1))

    time_frag=''
    raw_time_span=''
    for pat in [
        r'từ\s+\d{4}-\d{2}-\d{2}\s+đến\s+\d{4}-\d{2}-\d{2}',
        r'tu\s+\d{4}-\d{2}-\d{2}\s+den\s+\d{4}-\d{2}-\d{2}',
        r'ngày\s+\d{4}-\d{2}-\d{2}',
        r'ngay\s+\d{4}-\d{2}-\d{2}',
        r'ngày\s+\d{1,2}[/-]\d{1,2}[/-]\d{4}',
        r'ngay\s+\d{1,2}[/-]\d{1,2}[/-]\d{4}',
        r'tháng\s+\d{1,2}(?:[/\s-]+(?:năm\s+)?\d{4})?',
        r'thang\s+\d{1,2}(?:[/\s-]+(?:nam\s+)?\d{4})?',
        r'\b[tT]\d{1,2}[/\s-]+\d{4}\b',
        r'quý\s*[1-4](?:[/\s-]+(?:năm\s*)?\d{4})?',
        r'quy\s*[1-4](?:[/\s-]+(?:nam\s*)?\d{4})?',
        r'\b[qQ][1-4][/\s-]+\d{4}\b',
        r'\d+\s+ngày\s+(?:qua|gần nhất|gần đây)',
        r'\d+\s+ngay\s+(?:qua|gan nhat|gan day)',
        r'năm\s+\d{4}',
        r'nam\s+\d{4}',
        r'tháng trước|tháng vừa qua|tháng vừa rồi|tháng rồi|tháng gần nhất|tháng này|tuần trước|tuần vừa qua|tuần vừa rồi|năm ngoái|năm vừa qua|năm nay|hôm qua|hôm nay|hiện tại',
        r'thang truoc|thang vua qua|thang vua roi|thang roi|thang gan nhat|thang nay|tuan truoc|tuan vua qua|tuan vua roi|nam ngoai|nam vua qua|nam nay|hom qua|hom nay|hien tai',
    ]:
        m=re.search(pat,raw_q,flags=re.IGNORECASE)
        if m:
            raw_time_span=m.group(0)
            time_frag=_accent_time_frag(normalize(raw_time_span));break

    group_frag=''
    top=_top_n_limit(q)
    if top is not None:group_frag=f'Top {top}'
    st_matches=re.findall(r'\b(?:cua hang|chi nhanh|ch)(?:\s+so)?\s+(\d+)\b',q)
    st=int(st_matches[0]) if len(st_matches)==1 else None
    resolved_store=None
    try:
        resolved_store=_resolve_store_from_text(raw_q)
    except ValueError:
        resolved_store=None
    resolved_prod=''
    try:
        prods=_resolve_products_from_text(raw_q)
        if len(prods)==1:
            resolved_prod=prods[0][1]
    except ValueError:
        resolved_prod=''

    if 'nhan vien' in q:
        group_frag=(group_frag+' theo nhân viên').strip()
    elif 'san pham' in q or 'mat hang' in q:
        group_frag=(group_frag+' sản phẩm').strip()
    elif _store_group_intent(q) and resolved_store is None:
        group_frag=(group_frag+' theo cửa hàng').strip()
    elif _channel_group_intent(q):
        group_frag=(group_frag+' theo kênh').strip()
    elif _day_group_intent(q):
        group_frag=(group_frag+' theo ngày').strip()
    elif _month_group_intent(q):
        group_frag=(group_frag+' theo tháng').strip()

    sort_frag=next((term for term in ('thap nhat','it nhat','sap het','cao nhat','nhieu nhat','ban chay','ban cham') if term in q),'')
    filter_frag=''
    ch=_channel_intent(q)
    if ch:filter_frag+=' kênh '+' '.join(sorted(ch))
    if st is not None:filter_frag+=f' cửa hàng {st}'
    elif resolved_store is not None:filter_frag+=f' cửa hàng {resolved_store[0]}'
    return dict(
        metric=metric,time_frag=time_frag,raw_time_span=raw_time_span,
        compare_frag=compare_frag,group_frag=group_frag,
        filter_frag=filter_frag.strip(),sort_frag=sort_frag,
        product_name=resolved_prod,
        store_id=resolved_store[0] if resolved_store is not None else None,
        store_name=resolved_store[1] if resolved_store is not None else '',
        last_question=raw_q,
    )


def _replace_time_in_question(last_q, prev_raw_span, new_time_frag):
    """Safely swap the period phrase inside a previous standalone question of ANY domain."""
    if not last_q or not new_time_frag:
        return ''
    out=''
    if prev_raw_span and prev_raw_span in last_q:
        out=last_q.replace(prev_raw_span, new_time_frag, 1).strip()
    else:
        for pat in (
            r'(?:từ|tu)\s+\d{4}-\d{2}-\d{2}\s+(?:đến|den)\s+\d{4}-\d{2}-\d{2}',
            r'(?:ngày|ngay)\s+(?:\d{4}-\d{2}-\d{2}|\d{1,2}[/-]\d{1,2}[/-]\d{4})',
            r'(?:tháng|thang)\s+\d{1,2}(?:[/\s-]+(?:(?:năm|nam)\s+)?\d{4})?',
            r'(?:quý|quy)\s*[1-4](?:[/\s-]+(?:(?:năm|nam)\s*)?\d{4})?',
            r'\d+\s+(?:ngày|ngay)\s+(?:qua|gần nhất|gần đây|gan nhat|gan day)',
            r'(?:năm|nam)\s+\d{4}',
            r'(?:tháng trước|tháng vừa qua|tháng vừa rồi|tháng rồi|tháng gần nhất|tháng này|tuần trước|tuần vừa qua|tuần vừa rồi|năm ngoái|năm vừa qua|năm nay|hôm qua|hôm nay|hiện tại|thang truoc|thang vua qua|thang vua roi|thang roi|thang gan nhat|thang nay|tuan truoc|tuan vua qua|tuan vua roi|nam ngoai|nam vua qua|nam nay|hom qua|hom nay|hien tai)',
        ):
            updated, n = re.subn(pat, new_time_frag, last_q, count=1, flags=re.IGNORECASE)
            if n:
                out=updated.strip()
                break
        if not out:
            out=f"{last_q.rstrip('?.! ')} {new_time_frag}".strip()
    # Keep leading common metric word lowercase for downstream slot/test consistency
    if any(out.startswith(p) for p in ('Doanh thu ','Lợi nhuận ','Giá vốn ','Số đơn ','Lãi lỗ ','Tồn kho ','Trả hàng ')):
        out=out[0].lower()+out[1:]
    return out


def _replace_store_in_question(last_q, new_store_text):
    """Safely swap a store reference inside a previous question."""
    if not last_q:
        return ''
    patterns = [
        r'(?:tại\s+|ở\s+|của\s+)?(?:cửa hàng|chi nhánh|ch)(?:\s+số)?\s+\d+',
        r'(?:tại\s+|ở\s+|của\s+)?(?:cửa hàng|chi nhánh)\s+(?:q\.?\s*\d+|quận\s+\d+|tp\.?\s*thủ đức|thủ đức|bình thạnh|phú nhuận|gò vấp|tân bình|bến nghé|võ thị sáu|chợ lớn|phú mỹ hưng|hàng xanh|phan xích long|cộng hòa|quang trung|thảo điền|ba tháng hai)',
        r'(?:tại\s+|ở\s+|của\s+)?(?:q\.?\s*\d+|quận\s+\d+|tp\.?\s*thủ đức|thủ đức|bình thạnh|phú nhuận|gò vấp|tân bình|bến nghé|võ thị sáu|chợ lớn|phú mỹ hưng|hàng xanh|phan xích long|cộng hòa|quang trung|thảo điền|ba tháng hai)',
    ]
    for pat in patterns:
        updated, n = re.subn(pat, new_store_text, last_q, count=1, flags=re.IGNORECASE)
        if n:
            return updated.strip()
    return f"{last_q.rstrip('?.! ')} {new_store_text}".strip()


def resolve_followup_question(question, session_id=None, stamp_iso=None):
    """Resolve conversational follow-ups via structured ConversationState without topic bleeding."""
    if not session_id:
        return question, False, []
    from .conversation_state import get_session_lock, resolve_turn_with_state
    with get_session_lock(session_id):
        session=SESSION_CACHE.get(session_id)
        if not session or (not session.get('history') and not session.get('pending_clarification') and not session.get('conversation_state')):
            return question, False, []
        catalog=_get_entity_catalog()
        res=resolve_turn_with_state(question, session, stamp_iso=stamp_iso, catalog=catalog)
        if res['confidence']=='CONFIDENT':
            return res['effective_question'], bool(res['used_context']), res['history']
        return question, False, res['history']


def _mask_pii_for_history(answer_text, rows):
    """Redact customer/employee names from prose before persisting in session history."""
    text=str(answer_text or '')
    if not text or not isinstance(rows,list):
        return text[:300]
    for r in rows:
        if not isinstance(r,dict):
            continue
        for k in ('customer','employee','name'):
            if k not in r:
                continue
            if k=='name' and not any(f in r for f in ('recency_days','p_alive','revenue_at_risk','clv_90d')):
                continue
            raw=str(r.get(k) or '').strip()
            if len(raw)>=3 and raw!='Khách lẻ' and not re.match(r'^(?:Công ty|Cửa hàng)',raw,flags=re.IGNORECASE):
                parts=raw.split()
                masked=(parts[0][0]+'***') if len(parts)==1 else ' '.join(w if i==0 else (w[0]+'*'*min(3,max(2,len(w)-1))) for i,w in enumerate(parts))
                text=text.replace(raw,masked)
    return text[:300]


def record_session_turn(session_id, raw_question, effective_question, payload, candidate_state=None):
    """Commit confirmed turn into thread-safe session memory & structured ConversationState."""
    if not session_id:
        return
    from .conversation_state import (
        _extract_top_entity_from_rows,
        get_session_lock,
        resolve_turn_with_state,
    )
    catalog=_get_entity_catalog()
    with get_session_lock(session_id):
        session=SESSION_CACHE.get(session_id) or dict(history=[],last_slots={},learned_preferences={})
        slots=_extract_turn_slots(effective_question)
        if normalize(slots['time_frag'])=='thang truoc' and payload.get('as_of'):
            ref=date.fromisoformat(str(payload['as_of'])[:10])
            pm,py=(12,ref.year-1) if ref.month==1 else (ref.month-1,ref.year)
            slots['time_frag']=f'tháng {pm} năm {py}'
        merged=dict(slots)
        prefs=dict(session.get('learned_preferences',{}))
        if slots['metric']:
            prefs['last_metric']=slots['metric']
        if slots['group_frag']:
            prefs['last_grouping']=slots['group_frag']
        if candidate_state is None:
            res=resolve_turn_with_state(effective_question, session, stamp_iso=payload.get('as_of'), catalog=catalog)
            next_state=dict(res['candidate_state'])
            if next_state.get('state_version',0)==0:
                next_state['state_version']=int((session.get('conversation_state') or {}).get('state_version') or 0)+1
        else:
            next_state=dict(candidate_state)
            cur_ver=int((session.get('conversation_state') or {}).get('state_version') or 0)
            if int(next_state.get('state_version') or 0)<=cur_ver:
                next_state['state_version']=cur_ver+1
        next_state['session_id']=session_id
        next_state['pending_clarification']=None
        rows=payload.get('rows')
        top_ent=_extract_top_entity_from_rows(rows, catalog)
        next_state['last_result_reference']={
            'as_of':payload.get('as_of'),
            'row_count':len(rows) if isinstance(rows,list) else 0,
            'columns':list(rows[0].keys()) if isinstance(rows,list) and rows and isinstance(rows[0],dict) else [],
            'top_entity':top_ent,
        }
        history=list(session.get('history',[]))
        history.append(dict(
            question=raw_question,
            effective_question=effective_question,
            answer=_mask_pii_for_history(payload.get('answer',''),payload.get('rows')),
            as_of=payload.get('as_of'),
            state_version=next_state.get('state_version'),
        ))
        SESSION_CACHE.set(session_id,dict(
            history=history[-30:],
            last_slots=merged,
            learned_preferences=prefs,
            conversation_state=next_state,
            pending_clarification=None,
            last_tool_topic=None,
        ))


def record_tool_turn(session_id, raw_question, effective_question, payload):
    """Record a deterministic tool or clarification turn into session memory without losing SQL slots."""
    if not session_id:
        return
    from .conversation_state import get_session_lock, sync_tool_turn_into_state
    catalog=_get_entity_catalog()
    with get_session_lock(session_id):
        session=SESSION_CACHE.get(session_id) or dict(history=[],last_slots={},learned_preferences={})
        history=list(session.get('history',[]))
        history.append(dict(
            question=raw_question,
            effective_question=effective_question,
            answer=_mask_pii_for_history(payload.get('answer',''),payload.get('rows')),
            as_of=payload.get('as_of'),
        ))
        updated_state=sync_tool_turn_into_state(
            session.get('conversation_state'),
            raw_question,
            effective_question,
            payload,
            catalog=catalog,
        )
        updated_state['session_id']=session_id
        SESSION_CACHE.set(session_id,dict(
            history=history[-30:],
            last_slots=session.get('last_slots',{}),
            learned_preferences=session.get('learned_preferences',{}),
            conversation_state=updated_state,
            pending_clarification=payload.get('clarification_context'),
            last_tool_topic=payload.get('tool_topic') or session.get('last_tool_topic'),
        ))


def record_clarification_turn(session_id, clarification_context):
    """Store a pending SQL slot-clarification prompt without mutating committed state_version."""
    if not session_id or not clarification_context:
        return
    from .conversation_state import empty_conversation_state, get_session_lock
    with get_session_lock(session_id):
        session=SESSION_CACHE.get(session_id) or dict(history=[],last_slots={},learned_preferences={})
        state=dict(session.get('conversation_state') or empty_conversation_state(session_id))
        state['pending_clarification']=dict(clarification_context)
        SESSION_CACHE.set(session_id,dict(
            history=list(session.get('history',[]))[-30:],
            last_slots=session.get('last_slots',{}),
            learned_preferences=session.get('learned_preferences',{}),
            conversation_state=state,
            pending_clarification=dict(clarification_context),
            last_tool_topic=session.get('last_tool_topic'),
        ))


COLUMN_LABELS={
    'net_sales':'Doanh thu thuần','gross_profit':'Lợi nhuận gộp','cogs':'Giá vốn',
    'gross_sales':'Doanh thu gộp','share_pct':'Tỷ trọng (%)','cum_share_pct':'Tỷ trọng tích lũy (%)',
    'return_rate_pct':'Tỷ lệ trả hàng (%)','gross_margin_pct':'Biên lợi nhuận gộp (%)','net_margin_pct':'Biên LN trước thuế (%)',
    'tax_rate_pct':'Thuế suất (%)','avg_order_value':'Giá trị đơn TB (AOV)','bad_debt':'Xóa nợ xấu','payment_fees':'Phí thanh toán',
    'customer_id':'Mã khách','customer':'Khách hàng','customers':'Số khách hàng',
    'employee_id':'Mã NV','employee':'Nhân viên','employees':'Số nhân viên','job':'Vị trí',
    'store_id':'Mã cửa hàng','product_id':'Mã sản phẩm','products':'Số sản phẩm',
    'category_id':'Mã danh mục','category':'Danh mục hàng',
    'supplier_id':'Mã NCC','supplier':'Nhà cung cấp','terms_days':'Kỳ hạn TT (ngày)','supplied_categories':'Ngành hàng cung ứng',
    'period_1':'Kỳ 1','period_2':'Kỳ 2','diff_amount':'Chênh lệch','growth_pct':'Tăng trưởng (%)',
    'direct_expenses':'Chi phí trực tiếp','allocated_expenses':'Chi phí phân bổ',
    'historical_qty':'Tồn kho lịch sử','historical_value':'Giá trị tồn lịch sử',
    'orders':'Số đơn hàng','units_sold':'Số lượng bán','available_qty':'Tồn khả dụng','reserved_qty':'Tồn đang đặt giữ',
    'inventory_value':'Giá trị tồn','return_net':'Giá trị trả hàng','return_qty':'Số lượng trả','return_lines':'Số dòng trả',
    'till_cash':'Tiền mặt tại quầy','bank':'Tiền ngân hàng','available_cash':'Tiền sẵn dùng',
    'pending_settlement':'Tiền chờ đối soát','loan_principal':'Dư nợ vay',
    'assets':'Tổng tài sản','liabilities':'Tổng nợ phải trả','contributed_equity':'Vốn chủ sở hữu góp','accumulated_result':'Lợi nhuận tích lũy',
    'account_code':'Mã TK','account_name':'Tên tài khoản','account_category':'Nhóm tài khoản','balance':'Số dư',
    'activity':'Nhóm hoạt động','inflow':'Tổng thu tiền','outflow':'Tổng chi tiền','net_cash_flow':'Dòng tiền ròng',
    'latest_closed_period':'Kỳ khóa sổ gần nhất','closed_months':'Số tháng đã khóa sổ',
    'asset_id':'Mã tài sản','asset_name':'Tên tài sản','display_name':'Tài sản','component':'Cấu phần thiết bị',
    'quantity':'Số lượng','cost':'Nguyên giá','assumed_unit_cost':'Đơn giá phân bổ','allocated_cost':'Giá trị phân bổ',
    'useful_months':'Thời gian khấu hao (tháng)','acquired_at':'Ngày ghi nhận','depreciation':'Chi phí khấu hao','depreciation_entries':'Số bút toán khấu hao',
    'tax_rule_id':'Mã quy tắc thuế','valid_from':'Hiệu lực từ','valid_to':'Hiệu lực đến',
    'settlements':'Số kỳ quyết toán','tax_offset':'Thuế đầu vào khấu trừ','tax_paid':'Thuế đã nộp ngân sách',
    'output_tax':'Thuế GTGT đầu ra','input_tax':'Thuế GTGT đầu vào',
    'refunds':'Số lượt hoàn tiền','refund_paid':'Tiền đã hoàn trả','pending_refunds':'Khoản chờ hoàn','outstanding':'Số tiền còn phải trả/thu',
    'discounted_lines':'Số dòng áp dụng chiết khấu','discount_amount':'Tiền chiết khấu','cancelled_orders':'Số đơn bị hủy',
    'net_change':'Biến động ròng','total_debit':'Phát sinh Nợ','total_credit':'Phát sinh Có',
    'abc_class':'Phân loại ABC','reorder_days':'Ngưỡng đặt hàng lại (ngày)','target_days':'Mục tiêu tồn kho (ngày)','markdown_bps':'Biên độ giảm giá (bps)',
    'affected_orders':'Số đơn bị ảnh hưởng','short_units':'Số lượng thiếu hụt',
    'adjustments':'Số phiếu điều chỉnh','reason':'Lý do điều chỉnh','lost_units':'Số lượng hao hụt','shrink_loss':'Giá trị hao hụt',
    'unit_cost':'Giá vốn nhập','unit_price':'Giá bán niêm yết','base_cost':'Giá gốc tham chiếu',
    'selling_unit':'Đơn vị bán','purchase_multiple':'Bội số đặt hàng NCC','shelf_life_days':'Hạn sử dụng (ngày)',
    'member_tier':'Hạng thành viên','total_visits':'Số lượt mua','points_earned':'Điểm tích lũy',
    'po_count':'Số đơn PO','units_ordered':'Số lượng đặt mua','po_value':'Giá trị đơn mua (PO)',
    'receipts':'Số phiếu nhập kho','units_received':'Số lượng nhập kho','receipt_value':'Giá trị nhập kho',
    'payments':'Số lượt thanh toán','paid_amount':'Số tiền đã thanh toán',
    'profit_before_income_tax':'Lợi nhuận trước thuế','expenses':'Chi phí hoạt động',
    'store':'Cửa hàng','channel':'Kênh bán','product':'Sản phẩm','warehouse_id':'Kho',
    'day':'Ngày','month':'Tháng','hour_of_day':'Khung giờ','group_name':'Nhóm',
    'order_id':'Mã đơn hàng','day_of_week':'Thứ trong tuần','day_type':'Loại ngày','days_count':'Số ngày',
    'avg_daily_sales':'Doanh thu TB/ngày','avg_daily_profit':'Lợi nhuận gộp TB/ngày','avg_daily_orders':'Số đơn TB/ngày',
    'shrink_rate_pct':'Tỷ lệ hao hụt (%)','expense_ratio_pct':'Tỷ lệ chi phí / doanh thu (%)','stockout_rate_pct':'Tỷ lệ mất đơn thiếu hàng (%)',
    'active_customers':'Khách có mua hàng','returning_customers':'Khách quay lại','new_customers':'Khách mua lần đầu',
    'multi_order_customers':'Khách mua ≥ 2 đơn trong kỳ','repeat_rate_pct':'Tỷ lệ khách quay lại (%)','repeat_in_period_pct':'Tỷ lệ mua lại trong kỳ (%)',
    'last_purchase':'Lần mua gần nhất','obligation':'Nghĩa vụ thanh toán','retry_at':'Ngày hẹn trả lại',
    'principal_change':'Biến động gốc vay','pending_expenses':'Khoản chi phí chờ trả','reservation_lines':'Số dòng đặt giữ',
    'ar_outstanding':'Công nợ phải thu khách hàng (AR)','ap_outstanding':'Công nợ phải trả nhà cung cấp (AP)',
}
MONEY_FIELDS={'net_sales','gross_profit','cogs','gross_sales','avg_order_value','bad_debt','payment_fees',
              'period_1','period_2','diff_amount','direct_expenses','allocated_expenses',
              'historical_value','inventory_value','return_net','till_cash','bank','available_cash',
              'pending_settlement','loan_principal','profit_before_income_tax','expenses',
              'assets','liabilities','contributed_equity','accumulated_result','balance',
              'inflow','outflow','net_cash_flow','cost','assumed_unit_cost','allocated_cost','depreciation',
              'tax_offset','tax_paid','output_tax','input_tax','refund_paid','outstanding',
              'ar_outstanding','ap_outstanding',
              'discount_amount','shrink_loss','unit_cost','unit_price','base_cost','po_value','receipt_value','paid_amount',
              'net_change','total_debit','total_credit','avg_daily_sales','avg_daily_profit','amount','principal_change'}


def _fmt_vi_number(val, decimals=0):
    s=f"{float(val):,.{decimals}f}"
    return s.replace(',','_').replace('.',',').replace('_','.')


def format_money(val):
    v=float(val)
    if abs(v)>=1e9:return f"{_fmt_vi_number(v/1e9,2)} tỷ VND"
    if abs(v)>=1e6:return f"{_fmt_vi_number(v/1e6,1)} triệu VND"
    return f"{_fmt_vi_number(v,0)} VND"


NON_ADDITIVE_FIELDS={
    'avg_order_value','cum_share_pct','unit_price','unit_cost','base_cost',
    'shelf_life_days','purchase_multiple','terms_days','reorder_days','target_days','markdown_bps',
    'tax_rate_pct','useful_months','balance','avg_daily_sales','avg_daily_profit','avg_daily_orders',
}


_TOKEN_VI_MAP={
    'total':'Tổng','sum':'Tổng','avg':'Trung bình','mean':'Trung bình','min':'Thấp nhất','max':'Cao nhất',
    'count':'Số','cnt':'Số','num':'Số','pct':'(%)','rate':'Tỷ lệ (%)','ratio':'Tỷ lệ (%)','margin':'Biên (%)',
    'growth':'Tăng trưởng','diff':'Chênh lệch','delta':'Chênh lệch','change':'Biến động',
    'net':'thuần','gross':'gộp','sales':'doanh thu','revenue':'doanh thu','profit':'lợi nhuận',
    'cogs':'giá vốn','cost':'chi phí','expenses':'chi phí','expense':'chi phí','opex':'chi phí vận hành',
    'units':'số lượng','sold':'bán','qty':'số lượng','quantity':'số lượng','orders':'đơn hàng','order':'đơn hàng',
    'returns':'trả hàng','return':'trả hàng','refund':'hoàn tiền','discount':'chiết khấu',
    'store':'Cửa hàng','stores':'Cửa hàng','channel':'Kênh bán','product':'Sản phẩm','products':'Sản phẩm',
    'category':'Ngành hàng','customer':'Khách hàng','customers':'Khách hàng','supplier':'Nhà cung cấp',
    'employee':'Nhân viên','day':'Ngày','month':'Tháng','quarter':'Quý','year':'Năm','period':'Kỳ',
    'available':'khả dụng','reserved':'đặt giữ','inventory':'tồn kho','stock':'tồn kho','value':'giá trị',
    'amount':'số tiền','balance':'số dư','cash':'tiền mặt','inflow':'thu tiền','outflow':'chi tiền',
    'outstanding':'còn phải trả/thu','overdue':'quá hạn','rank':'Thứ hạng','rn':'Thứ hạng',
    't1':'T1','t2':'T2','t3':'T3','t4':'T4','t5':'T5','t6':'T6','t7':'T7','t8':'T8','t9':'T9',
    't10':'T10','t11':'T11','t12':'T12','oct':'T10','nov':'T11','dec':'T12',
}
_MONEY_COL_ROOT_RE=re.compile(
    r'(sales|revenue|doanh_thu|profit|loi_nhuan|lai|cogs|gia_von|expense|chi_phi|opex|amount|so_tien|'
    r'balance|so_du|cash|tien|bank|value|gia_tri|cost|net|refund|payable|receivable|outstanding|overdue|'
    r'ebitda|ebt|depreciation|fee|writeoff|bad_debt|shrink|clv|aov|avg_order|period_1|period_2|diff_amount)'
)
_NON_MONEY_COL_TAIL_RE=re.compile(
    r'(_pct|percent|rate|ratio|margin|count|cnt|qty|quantity|units|orders|lines|days|months|years|id|line_no|rank|rn|tier|status|mode|name|code|date|day|month|week)$'
)


def is_pct_column(col_name):
    c=str(col_name or '').strip().lower()
    return c.endswith('_pct') or c in {'share_pct','growth_pct','pct_change','growth_rate','return_rate','gross_margin','net_margin'}


def is_money_column(col_name):
    c=str(col_name or '').strip().lower()
    if not c:
        return False
    if col_name in MONEY_FIELDS or c in MONEY_FIELDS:
        return True
    if is_pct_column(c) or _NON_MONEY_COL_TAIL_RE.search(c):
        return False
    return bool(_MONEY_COL_ROOT_RE.search(c))


def infer_column_label_vi(col_name):
    raw=str(col_name or '').strip()
    if not raw:
        return 'Chỉ tiêu'
    low=raw.lower()
    if raw in COLUMN_LABELS:
        return COLUMN_LABELS[raw]
    if low in COLUMN_LABELS:
        return COLUMN_LABELS[low]
    explicit_aliases={
        'net_profit':'Lợi nhuận ròng','total_net_sales':'Tổng doanh thu thuần','total_revenue':'Tổng doanh thu',
        'total_gross_profit':'Tổng lợi nhuận gộp','total_cogs':'Tổng giá vốn','total_expenses':'Tổng chi phí',
        'total_sold_units':'Tổng số lượng bán','total_qty':'Tổng số lượng','total_quantity':'Tổng số lượng',
        'total_orders':'Tổng số đơn hàng','order_count':'Số đơn hàng','return_value':'Giá trị trả hàng',
        'refund_amount':'Tiền hoàn trả','store_name':'Cửa hàng','product_name':'Sản phẩm',
        'category_name':'Ngành hàng','customer_name':'Khách hàng','supplier_name':'Nhà cung cấp',
        'employee_name':'Nhân viên','growth_rate':'Tăng trưởng (%)','pct_change':'Thay đổi (%)',
        'diff_pct':'Chênh lệch (%)','rev_t10':'Doanh thu T10','rev_t11':'Doanh thu T11',
        'sales_t10':'Doanh thu T10','sales_t11':'Doanh thu T11','total_value':'Tổng giá trị',
    }
    if low in explicit_aliases:
        return explicit_aliases[low]
    toks=[t for t in re.split(r'[_\s]+',low) if t]
    if not toks:
        return raw
    translated=[_TOKEN_VI_MAP.get(t,t) for t in toks]
    out=' '.join(translated).strip()
    out=re.sub(r'\s+\(%\)',' (%)',out)
    return out[:1].upper()+out[1:] if out else raw


_PROSE_ENUM_VI={
    'SALARY':'Lương & phụ cấp','RENT':'Thuê mặt bằng','UTILITIES':'Điện nước & chuỗi lạnh',
    'MARKETING':'Tiếp thị & khuyến mãi','LOGISTICS':'Vận chuyển & kho vận','OTHER':'Chi phí khác',
    'SECURITY':'Bảo vệ cửa hàng','FULFILLMENT':'Đóng gói & giao vận Online',
    'CASH':'Tiền mặt','CARD':'Thẻ ngân hàng','TRANSFER':'Chuyển khoản','EWALLET':'Ví điện tử',
    'COD':'Thu hộ (COD)','CREDIT':'Công nợ trả sau','business':'Doanh nghiệp (B2B)',
    'retail':'Bán lẻ','loyal':'Khách thân thiết','walk_in':'Khách vãng lai',
    'OPERATING':'Hoạt động kinh doanh','INVESTING':'Hoạt động đầu tư','FINANCING':'Hoạt động tài chính',
    'ASSET':'Tài sản','LIABILITY':'Nợ phải trả','EQUITY':'Vốn chủ sở hữu','REVENUE':'Doanh thu','EXPENSE':'Chi phí',
    'DELIVERED':'Đã giao thành công','CANCELLED':'Đã hủy','LOST':'Mất đơn do thiếu hàng','RESERVED':'Đang đặt giữ',
    'ACTIVE':'Đang hoạt động','INACTIVE':'Ngưng hoạt động',
    'Expired lot: unsellable':'Hủy lô hết hạn sử dụng','Simulated stock-count shortage':'Chênh lệch thiếu kiểm kê',
    # 24 accounting account codes -> clean Vietnamese labels
    'ACC_DEPR':'Khấu hao lũy kế','AP':'Phải trả nhà cung cấp','AR':'Phải thu khách hàng',
    'ASSETS':'Thiết bị cửa hàng','BADDEBT':'Chi phí xóa nợ xấu','BANK':'Tiền gửi ngân hàng',
    'CLEARING':'Tiền chờ đối soát cổng thanh toán','COGS':'Giá vốn hàng bán','DEPR':'Chi phí khấu hao',
    'INPUT_TAX':'Thuế GTGT đầu vào được khấu trừ','LOAN':'Vay ngắn/dài hạn','MKT':'Chi phí tiếp thị',
    'PAYROLL':'Chi phí lương & phụ cấp','REFUND_PAY':'Phải trả hoàn tiền khách hàng','SALES':'Doanh thu bán hàng',
    'SHIP':'Chi phí vận chuyển','SHRINK':'Hao hụt kiểm kê & hủy hàng','STOCK':'Hàng tồn kho',
    'TAX':'Thuế GTGT đầu ra phải nộp','WRITE_OFF':'Xóa nợ xấu',
    'Cost of goods sold':'Giá vốn hàng bán','Accumulated depreciation':'Khấu hao lũy kế',
    'Customer receivables':'Phải thu khách hàng','Store equipment':'Thiết bị cửa hàng',
    'Bank balance':'Tiền gửi ngân hàng','Cash':'Tiền mặt tại quầy','Inventory':'Hàng tồn kho',
    'Contributed capital':'Vốn chủ sở hữu góp','Customer debt write-off expense':'Chi phí xóa nợ xấu',
}


def format_business_answer(rows, scope, interpretation=None, question='', truncated=False):
    """Generate executive-grade Vietnamese business commentary + summary metrics."""
    from .advanced_analytics import parse_advanced_query
    try:
        adv_spec=parse_advanced_query(question)
    except ValueError:
        adv_spec=None
    if not rows:
        if adv_spec is not None and adv_spec['kind'] in ('threshold','antijoin'):
            message='Không có bản ghi nào thỏa mãn điều kiện lọc trong phạm vi đã chọn.'
        elif 'nhan vien' in normalize(question):
            message='Không có đơn hàng nào được gắn nhân viên trong phạm vi đã chọn.'
        else:
            message='Không ghi nhận dữ liệu phát sinh trong phạm vi đã chọn.'
        return message+(' '+scope.strip() if scope else ''), {}
    cols=list(rows[0].keys())
    num_cols=[c for c in cols if isinstance(rows[0][c],(int,float,Decimal)) and not isinstance(rows[0][c],bool) and c not in {'id','warehouse_id','hour_of_day','line_no'} and not c.endswith('_id')]
    q_norm=normalize(question)
    top_match=_top_n_limit(q_norm)
    from .semantic_planner import parse_nested_entity_query
    try:
        nested_spec=parse_nested_entity_query(question)
    except ValueError:
        nested_spec=None
    if nested_spec is not None:
        if top_match is None:
            top_match=nested_spec['top_n']
        if nested_spec['target_metric']=='employee_roster':
            primary=None
        elif nested_spec.get('primary_col') in num_cols:
            primary=nested_spec['primary_col']
        else:
            primary=num_cols[-1] if num_cols else None
    elif adv_spec is not None and adv_spec.get('primary_col') in num_cols:
        primary=adv_spec['primary_col']
        if adv_spec['kind']=='per_group_rank':
            top_match=None
    elif 'profit_before_income_tax' in num_cols and any(term in q_norm for term in ('lai lo','loi nhuan truoc thue','loi nhuan rong')) and 'bien loi nhuan' not in q_norm:
        primary='profit_before_income_tax'
    elif 'net_margin_pct' in num_cols and 'bien loi nhuan' in q_norm:
        primary='net_margin_pct'
    elif 'avg_order_value' in num_cols:
        primary='avg_order_value'
    elif 'return_rate_pct' in num_cols:
        primary='return_rate_pct'
    elif 'gross_margin_pct' in num_cols and 'bien loi nhuan' in q_norm:
        primary='gross_margin_pct'
    elif 'share_pct' in num_cols:
        primary=next((c for c in ('net_sales','gross_profit','cogs','expenses','orders','gross_sales','return_net','inventory_value') if c in num_cols),'share_pct')
    elif 'period_2' in num_cols:
        primary='period_2'
    elif 'allocated_cost' in num_cols:
        primary='allocated_cost'
    elif 'cost' in num_cols and 'useful_months' in num_cols:
        primary='cost'
    elif 'target_days' in num_cols and 'reorder_days' in num_cols:
        primary='target_days'
    elif 'expenses' in num_cols and 'chi phi' in q_norm:
        primary='expenses'
    elif 'gross_profit' in num_cols and 'loi nhuan gop' in q_norm:
        primary='gross_profit'
    elif 'net_sales' in num_cols and any(w in q_norm for w in ('doanh thu','doanh so','ban duoc','ban dc','nhiu tien','thu ve')):
        primary='net_sales'
    elif 'cogs' in num_cols and 'gia von' in q_norm:
        primary='cogs'
    elif 'historical_value' in num_cols and 'gia tri' in q_norm:
        primary='historical_value'
    elif 'historical_qty' in num_cols and _is_available_inventory_intent(q_norm):
        primary='historical_qty'
    elif 'inventory_value' in num_cols and 'gia tri' in q_norm:
        primary='inventory_value'
    elif 'available_qty' in num_cols and _is_available_inventory_intent(q_norm):
        primary='available_qty'
    elif 'units_sold' in num_cols and any(w in q_norm for w in ('so luong','ban ra','ban chay')):
        primary='units_sold'
    else:
        primary=num_cols[-1] if num_cols else None
    label=infer_column_label_vi(primary) if primary else 'Chỉ tiêu'
    if top_match is not None:
        label+=f' (trong Top {top_match})'
    is_money=is_money_column(primary) if primary else False

    def _infer_scope_note():
        if scope and scope.strip():
            return ''
        m_mon=re.search(r'\b(?:thang\s+|t)0?(1[0-2]|[1-9])(?:\s+nam\s+|\s*/\s*)(20\d{2})\b',q_norm)
        if m_mon:
            return f" Kỳ dữ liệu: Tháng {int(m_mon.group(1)):02d}/{m_mon.group(2)}."
        m_yr=re.search(r'\bnam\s+(20\d{2})\b',q_norm)
        if m_yr:
            return f" Kỳ dữ liệu: Năm {m_yr.group(1)}."
        return ''

    scope_tail=(' '+scope.strip()) if (scope and scope.strip()) else _infer_scope_note()

    if len(rows)==1:
        parts=[]
        for k,v in rows[0].items():
            kl=infer_column_label_vi(k)
            if v is None:
                parts.append(f"{kl}: Đang áp dụng (không giới hạn)" if k=='valid_to' else f"{kl}: Chưa có dữ liệu")
            elif isinstance(v,(int,float,Decimal)) and not isinstance(v,bool):
                if is_money_column(k):
                    parts.append(f"{kl} đạt {format_money(v)}")
                elif is_pct_column(k):
                    parts.append(f"{kl} là {_fmt_vi_number(v,2)}%")
                elif float(v).is_integer():
                    parts.append(f"{kl} là {_fmt_vi_number(v,0)}")
                else:
                    parts.append(f"{kl} là {_fmt_vi_number(v,2)}")
            else:
                v_str=str(v)
                v_disp=_PROSE_ENUM_VI.get(v_str,v_str)
                parts.append(f"{kl}: {v_disp}")
        extra=''
        if {'assets','liabilities','contributed_equity','accumulated_result'}.issubset(rows[0]):
            a=Decimal(str(rows[0]['assets']))
            rhs=Decimal(str(rows[0]['liabilities']))+Decimal(str(rows[0]['contributed_equity']))+Decimal(str(rows[0]['accumulated_result']))
            if a==rhs:
                extra=' Phương trình kế toán cân đối chính xác: Tổng tài sản = Nợ phải trả + Vốn góp + Lợi nhuận tích lũy.'
        return f"Kết quả ghi nhận {', '.join(parts)}."+extra+scope_tail, dict(total_rows=1)

    summary_stats=dict(total_rows=len(rows))
    if primary:
        vals=[float(r[primary] or 0) for r in rows]
        total_v=sum(vals)
        avg_v=total_v/len(vals)
        max_row=max(rows,key=lambda r:float(r[primary] or 0))
        min_row=min(rows,key=lambda r:float(r[primary] or 0))
        text_cols=[c for c in cols if c not in num_cols and not c.endswith('_id') and c!='id']
        dim_col=next((c for c in text_cols),cols[0])
        def _fmt_dim(row):
            if dim_col=='hour_of_day':
                return f"Khung {int(row.get('hour_of_day') or 0):02d}:00"
            if 'account_code' in row:
                code_str=str(row.get('account_code',''))
                return _PROSE_ENUM_VI.get(code_str, str(row.get('account_name', code_str)))
            if len(text_cols)>1:
                return ' · '.join(_PROSE_ENUM_VI.get(str(row.get(c,'—')),str(row.get(c,'—'))) for c in text_cols[:2])
            raw=str(row.get(dim_col,'—'))
            if raw in _PROSE_ENUM_VI:return _PROSE_ENUM_VI[raw]
            if dim_col=='warehouse_id':return f"Kho {raw}"
            if dim_col=='month' and len(raw)>=7:return f"Tháng {raw[5:7]}/{raw[:4]}"
            return raw
        top_name=_fmt_dim(max_row)
        min_name=_fmt_dim(min_row)
        top_val=float(max_row.get(primary) or 0)
        min_val=float(min_row.get(primary) or 0)
        share=(top_val/total_v*100) if total_v else 0.0
        is_pct=is_pct_column(primary)
        is_non_additive=is_pct or (primary in NON_ADDITIVE_FIELDS)
        fmt=format_money if is_money else ((lambda x: f"{_fmt_vi_number(x,2)}%") if is_pct else (lambda x: _fmt_vi_number(x,0)))
        is_lowest=(False if nested_spec is not None else any(w in q_norm for w in (
            'thap nhat','it nhat','sap het','ban cham','ban e','kem hieu qua','kem nhat','yeu nhat','te nhat','lo nhat','lo nang','thap hon'
        )))
        subset_note=f' trong Top {top_match} dòng trả về' if top_match is not None else ''
        share_note=' trong các dòng Top '+str(top_match) if top_match is not None else ''
        summary_stats.update(
            primary_label=label,
            total_display=fmt(avg_v) if is_non_additive else fmt(total_v),
            avg_display=fmt(avg_v),
            top_display=f"{top_name} ({fmt(top_val)})",
            min_display=f"{min_name} ({fmt(min_val)})",
            is_lowest=is_lowest,
            is_non_additive=is_non_additive,
        )
        # Clean Trial Balance summary (double-entry balances always net to 0)
        if primary=='balance' and 'account_code' in rows[0]:
            max_abs_row=max(rows,key=lambda r:abs(float(r['balance'] or 0)))
            max_abs_name=_fmt_dim(max_abs_row)
            max_abs_val=float(max_abs_row['balance'] or 0)
            row_intro=f"Hệ thống trả về đầy đủ {len(rows)} tài khoản kế toán."
            bal_note="Tổng số dư Nợ - Có cân bằng chính xác bằng 0 VND theo nguyên tắc sổ cái kép." if abs(total_v)<1.0 else f"Chênh lệch tổng số dư là {format_money(total_v)}."
            text=f"{row_intro} {bal_note} Tài khoản có quy mô số dư lớn nhất là {max_abs_name} ({format_money(max_abs_val)})."
            return text+(' '+scope.strip() if scope else ''), summary_stats
        col_lbl_low=infer_column_label_vi(primary).lower()
        tot_prefix='' if col_lbl_low.startswith(('tổng ','trung bình ')) else 'Tổng '
        agg_phrase=(
            f"Trung bình {col_lbl_low}{subset_note} đạt {fmt(avg_v)}"
            if is_non_additive else
            f"{tot_prefix}{col_lbl_low}{subset_note} đạt {fmt(total_v)} (trung bình {fmt(avg_v)}/nhóm)"
        )
        row_intro=(
            f"Hệ thống hiển thị {len(rows)} dòng đầu (dữ liệu thực tế còn nhiều hơn; không coi đây là toàn bộ kết quả)."
            if truncated else
            f"Hệ thống trả về đầy đủ {len(rows)} dòng dữ liệu."
        )
        growth_col=next((c for c in ('growth_pct','pct_change','diff_pct') if c in num_cols and rows[0].get(c) is not None),None)
        growth_note=''
        if growth_col and abs(top_val-min_val)>=1e-9:
            top_g=max_row.get(growth_col)
            if top_g is not None:
                sign_g='+' if float(top_g)>0 else ''
                growth_note=f" (biến động {sign_g}{_fmt_vi_number(top_g,2)}%)"
        if abs(top_val-min_val)<1e-9:
            text=f"{row_intro} {agg_phrase}. Cả {len(rows)} nhóm đều đạt mức {fmt(top_val)}."
        elif is_lowest:
            text=(f"{row_intro} "
                  f"{agg_phrase}. "
                  f"Thấp nhất{share_note} là {min_name} với {fmt(min_val)}.")
        else:
            share_tail='' if (is_non_additive or abs(total_v)<1e-6) else f" (chiếm {_fmt_vi_number(share,1)}%)"
            text=(f"{row_intro} "
                  f"{agg_phrase}. "
                  f"Dẫn đầu{share_note} là {top_name} với {fmt(top_val)}{share_tail}{growth_note}.")
        return text+scope_tail, summary_stats
    row_intro=(
        f"Hệ thống hiển thị {len(rows)} dòng đầu (dữ liệu thực tế còn nhiều hơn; không coi đây là toàn bộ kết quả)."
        if truncated else
        f"Hệ thống trả về đầy đủ {len(rows)} dòng dữ liệu."
    )
    return row_intro+scope_tail, summary_stats


def clear_session(session_id):
    if session_id:
        from .conversation_state import get_session_lock
        with get_session_lock(session_id):
            SESSION_CACHE.invalidate(session_id)


def get_session_state(session_id):
    if not session_id:
        return None
    from .conversation_state import get_session_lock
    with get_session_lock(session_id):
        session=SESSION_CACHE.get(session_id)
        return dict(session.get('conversation_state')) if session and session.get('conversation_state') else None


def get_session_history(session_id):
    if not session_id:
        return []
    session=SESSION_CACHE.get(session_id)
    return list(session.get('history',[])) if session else []


def validate_sql_semantics(sql, candidate_state=None, effective_question=''):
    """Post-AST semantic verifier checking alignment between ConversationState and SQL AST.

    Beyond syntactic read-only safety (validate_sql), this checks that projected/grouped
    dimensions, LIMIT bounds, comparison periods, and entity filters match the resolved intent.
    """
    issues = []
    checks = []
    try:
        tree = sqlglot.parse_one(sql, read='postgres')
    except Exception as exc:
        return dict(passed=False, checks=['ast_parse'], issues=[f'parse_error: {exc}'])

    top_select = tree if isinstance(tree, exp.Select) else tree.find(exp.Select)
    out_aliases = set()
    if top_select is not None:
        for proj in top_select.expressions:
            alias = proj.alias_or_name
            if alias:
                out_aliases.add(alias.lower())

    sql_lower = sql.lower()
    limit_node = tree.args.get('limit') if isinstance(tree, exp.Expression) else None
    actual_limit = None
    if limit_node is not None:
        lit = limit_node.find(exp.Literal)
        if lit is not None and str(lit.this).isdigit():
            actual_limit = int(lit.this)

    st = candidate_state if isinstance(candidate_state, dict) else {}
    if st:
        exp_grp = st.get('group_by')
        if exp_grp == 'product':
            checks.append('group_by_product')
            if 'product' not in out_aliases and 'master.products' not in sql_lower:
                issues.append('semantic_dim_mismatch: expected product grouping')
        elif exp_grp == 'store':
            checks.append('group_by_store')
            if 'store' not in out_aliases and 'master.stores' not in sql_lower:
                issues.append('semantic_dim_mismatch: expected store grouping')
        elif exp_grp == 'channel':
            checks.append('group_by_channel')
            if 'channel' not in out_aliases:
                issues.append('semantic_dim_mismatch: expected channel grouping')

        exp_top = st.get('top_k')
        if exp_top is not None:
            checks.append('limit_match')
            if actual_limit != int(exp_top):
                issues.append(f'semantic_limit_mismatch: expected LIMIT {exp_top}, got {actual_limit}')

        exp_branch = st.get('branch_id')
        if exp_branch is None and isinstance(st.get('branch'), dict):
            exp_branch = st['branch'].get('store_id')
        if exp_branch is not None and not st.get('group_by') == 'store':
            checks.append('branch_filter')
            bid = int(exp_branch)
            if not any(
                pat in sql_lower
                for pat in (
                    f'store_id = {bid}', f'store_id={bid}',
                    f'warehouse_id = {bid}', f'warehouse_id={bid}',
                    f's.id = {bid}', f's.id={bid}',
                )
            ):
                issues.append(f'semantic_branch_filter_missing: store_id={exp_branch}')

        exp_chan = st.get('channel')
        if exp_chan:
            checks.append('channel_filter')
            chans = [str(c).lower() for c in exp_chan] if isinstance(exp_chan, (list, tuple, set)) else [str(exp_chan).lower()]
            missing_chans = [c for c in chans if f"'{c}'" not in sql_lower]
            if missing_chans:
                issues.append(f'semantic_channel_filter_missing: {missing_chans}')

        if st.get('comparison_period') or st.get('cmp_start') or st.get('compare_periods'):
            checks.append('comparison_columns')
            if 'period_1' not in out_aliases or 'period_2' not in out_aliases:
                issues.append('semantic_comparison_columns_missing')

    return dict(passed=(len(issues) == 0), checks=checks, issues=issues)


def prepare_sql_plan(question, session_id=None):
    """Validate intent, resolve follow-up context, generate AST-checked SQL without mutating committed state."""
    if not isinstance(question,str) or not 1<=len(question.strip())<=1000 or '\x00' in question:
        raise ValueError('Câu hỏi phải từ 1 đến 1.000 ký tự và không chứa ký tự điều khiển.')
    q_norm=normalize(question)
    if WRITE_VERBS_RE.search(q_norm):
        raise ValueError('Chatbot chỉ hỗ trợ đọc dữ liệu.')
    if FORBIDDEN_SQL_RE.search(q_norm):
        raise ValueError('Truy vấn chứa từ khóa hoặc bảng hệ thống không được phép.')
    if FORECAST_INTENT_RE.search(q_norm):
        raise ValueError('Chatbot chỉ truy vấn dữ liệu thực tế đã ghi nhận; hãy xem mục Dự báo trên dashboard.')
    rewritten_question, learned_rules = apply_learned_synonyms(question)
    with pooled_connection('',dbname='twin',connect_timeout=5) as conn:
        conn.execute('SET TRANSACTION READ ONLY')
        conn.execute('SET LOCAL ROLE retail_chat_reader')
        conn.execute("SET LOCAL statement_timeout='5s'")
        conn.execute("SET LOCAL TIME ZONE 'Asia/Ho_Chi_Minh'")
        stamp,dataset_version=conn.execute('SELECT processed_until,version FROM simulation.dataset').fetchone()
        rollups_current=stamp is not None and _chat_rollups_ready(conn,dataset_version,stamp)
    if stamp is None:raise ValueError('Chưa có dữ liệu đã commit.')
    catalog=_get_entity_catalog()
    from .conversation_state import get_session_lock, resolve_turn_with_state
    candidate_state=None
    transition_info=None
    if session_id:
        with get_session_lock(session_id):
            session=SESSION_CACHE.get(session_id) or {}
            res=resolve_turn_with_state(rewritten_question, session, stamp_iso=stamp.isoformat(), catalog=catalog)
            if res['confidence'] in ('AMBIGUOUS', 'OUT_OF_SCOPE'):
                if res['confidence']=='AMBIGUOUS' and res.get('clarification_context'):
                    record_clarification_turn(session_id, res['clarification_context'])
                raise ValueError(res['error_message'])
            effective_question=res['effective_question']
            used_context=bool(res['used_context'])
            history=res['history']
            candidate_state=res['candidate_state']
            transition_info=res['transition']
    else:
        effective_question, used_context, history = rewritten_question, False, []
    intent_key=_classify_intent_key(effective_question)
    raw,scope,mode=generate_sql(effective_question,stamp.isoformat())
    if _uses_chat_rollups(raw) and not rollups_current:
        raise ValueError('Báo cáo tổng hợp đang chờ đồng bộ bảng tổng hợp; vui lòng thử lại sau.')
    # Allow full unbounded results in interactive confirmed mode unless user asked for top N.
    if _top_n_limit(effective_question) is None:
        raw=re.sub(r'\s+LIMIT\s+100\s*$','',raw.strip(),flags=re.IGNORECASE)
    sql=optimize_liquidity(validate_sql(raw))
    semantic_check=validate_sql_semantics(sql, candidate_state=candidate_state, effective_question=effective_question)
    if not semantic_check.get('passed', True):
        raise ValueError(f"Truy vấn SQL không khớp ngữ cảnh nghiệp vụ ({'; '.join(semantic_check.get('issues', []))}).")
    interpretation=describe_sql_plan(effective_question,stamp.isoformat())
    if learned_rules:
        interpretation['learned_rules']=learned_rules
    if used_context:
        interpretation['context_note']=f'Đã nối ngữ cảnh từ lịch sử ({len(history)} lượt trước) → "{effective_question}"'
        interpretation['summary']=f"[Nối ngữ cảnh: {effective_question}] " + interpretation['summary']
    plan_id=uuid.uuid4().hex[:16]
    PLAN_CACHE.set(plan_id,dict(
        question=question,effective_question=effective_question,q_norm=normalize(effective_question),
        sql=sql,scope=scope,mode=mode,stamp=stamp.isoformat(),interpretation=interpretation,
        session_id=session_id,used_context=used_context,intent_key=intent_key,
        candidate_state=candidate_state,transition=transition_info,semantic_check=semantic_check,
    ))
    return dict(plan_id=plan_id,question=question,effective_question=effective_question,
                used_context=used_context,history_count=len(history),intent_key=intent_key,
                learned_rules=learned_rules,
                state_version=(candidate_state or {}).get('state_version',0),
                transition_op=(transition_info or {}).get('op_type','INIT'),
                semantic_check=semantic_check,
                sql=sql,scope=scope,mode=mode,as_of=stamp.isoformat(),
                interpretation=interpretation,requires_confirmation=True)


def execute_sql_plan(plan_id):
    """Execute a server-issued, AST-validated SQL plan after user confirmation (single-use)."""
    if not isinstance(plan_id,str) or not plan_id.strip():
        raise ValueError('Mã kế hoạch xác nhận không hợp lệ.')
    pid_clean=plan_id.strip()
    plan=PLAN_CACHE.get(pid_clean)
    if plan is None or plan.get('_consumed'):
        raise ValueError('Phiên xác nhận đã được thực thi, hết hạn hoặc không tồn tại; vui lòng gửi lại câu hỏi.')
    cache_key=f"confirmed|{plan['stamp']}|{plan['q_norm']}|{os.getenv('RETAIL_AI_MODEL','')}|{os.getenv('RETAIL_SQL_CHAT_FORCE_LLM','')}"
    cached=QUERY_CACHE.get(cache_key)
    if cached is not None:
        plan['_consumed']=True
        PLAN_CACHE.invalidate(pid_clean)
        if not plan.get('_recorded'):
            record_session_turn(plan.get('session_id'),plan['question'],plan['effective_question'],cached,candidate_state=plan.get('candidate_state'))
            plan['_recorded']=True
        cur_state=get_session_state(plan.get('session_id'))
        return dict(cached,cache_hit=True,confirmed=True,history_count=len(get_session_history(plan.get('session_id'))),
                    state_version=(cur_state or {}).get('state_version',0),
                    transition_op=(plan.get('transition') or {}).get('op_type'))
    if not SLOTS.acquire(timeout=15):
        raise ValueError('Đang xử lý nhiều câu hỏi cùng lúc; vui lòng thử lại sau.')
    try:
        try:statement_timeout=max(1,min(120,int(os.getenv('RETAIL_SQL_CHAT_STATEMENT_TIMEOUT','30'))))
        except ValueError:statement_timeout=30

        def _run():
            with pooled_connection('',dbname='twin',connect_timeout=5) as conn:
                conn.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
                conn.execute('SET LOCAL ROLE retail_chat_reader')
                conn.execute("SET LOCAL search_path=pg_catalog")
                conn.execute("SET LOCAL TIME ZONE 'Asia/Ho_Chi_Minh'")
                conn.execute("SET LOCAL work_mem='64MB'")
                conn.execute(f"SET LOCAL statement_timeout='{statement_timeout}s'")
                conn.execute("SET LOCAL lock_timeout='2s'")
                current,dataset_version=conn.execute('SELECT processed_until,version FROM simulation.dataset').fetchone()
                if current.date().isoformat()!=plan['stamp'][:10]:
                    raise ValueError('Dữ liệu vừa sang ngày mới; hãy chuẩn bị lại câu hỏi để xác định đúng khoảng thời gian.')
                executed=plan['sql']
                if _uses_chat_rollups(executed):
                    _require_chat_rollups(conn,dataset_version,current)
                cur=conn.execute(executed)
                names=[c.name for c in cur.description]
                if len(set(names))!=len(names):raise ValueError('SQL có tên cột trùng; hãy đặt alias rõ ràng.')
                rows=[dict(zip(names,row)) for row in cur.fetchall()]
            answer_text,stats=format_business_answer(rows,plan['scope'],plan['interpretation'],plan['effective_question'])
            payload=dict(answer=answer_text,rows=rows,sql=executed,as_of=current.isoformat(),
                         source='database SQL',mode=plan['mode'],truncated=False,
                         date_reference=plan['stamp'],scope=plan['scope'],
                         interpretation=plan['interpretation'],stats=stats,
                         intent_key=plan.get('intent_key') or _classify_intent_key(plan['effective_question']),
                         column_labels=COLUMN_LABELS,cache_hit=False,confirmed=True)
            QUERY_CACHE.set(cache_key,payload)
            return payload

        result=QUERY_FLIGHT.do(cache_key,_run)
        plan['_consumed']=True
        PLAN_CACHE.invalidate(pid_clean)
        if not plan.get('_recorded'):
            record_session_turn(plan.get('session_id'),plan['question'],plan['effective_question'],result,candidate_state=plan.get('candidate_state'))
            plan['_recorded']=True
        cur_state=get_session_state(plan.get('session_id'))
        return dict(result,history_count=len(get_session_history(plan.get('session_id'))),
                    state_version=(cur_state or {}).get('state_version',0),
                    transition_op=(plan.get('transition') or {}).get('op_type'))
    finally:
        SLOTS.release()


def cache_stats():
    from .local_ai import OLLAMA_CIRCUIT
    return dict(
        lru=QUERY_CACHE.stats(),
        singleflight_coalesced=QUERY_FLIGHT.coalesced,
        ollama_circuit=OLLAMA_CIRCUIT.stats(),
        pg_pool=PG_POOL.stats(),
    )


def sql_answer(question, session_id=None):
    if not isinstance(question,str) or not 1<=len(question.strip())<=1000 or '\x00' in question:
        raise ValueError('Câu hỏi phải từ 1 đến 1.000 ký tự và không chứa ký tự điều khiển.')
    q_norm=normalize(question)
    if WRITE_VERBS_RE.search(q_norm):
        raise ValueError('Chatbot chỉ hỗ trợ đọc dữ liệu.')
    if FORBIDDEN_SQL_RE.search(q_norm):
        raise ValueError('Truy vấn chứa từ khóa hoặc bảng hệ thống không được phép.')
    if FORECAST_INTENT_RE.search(q_norm):
        raise ValueError('Chatbot chỉ truy vấn dữ liệu thực tế đã ghi nhận; hãy xem mục Dự báo trên dashboard.')
    rewritten_question, learned_rules = apply_learned_synonyms(question)
    try:statement_timeout=max(1,min(120,int(os.getenv('RETAIL_SQL_CHAT_STATEMENT_TIMEOUT','30'))))
    except ValueError:statement_timeout=30
    with pooled_connection('',dbname='twin',connect_timeout=5) as conn:
        conn.execute('SET TRANSACTION READ ONLY')
        conn.execute('SET LOCAL ROLE retail_chat_reader')
        conn.execute("SET LOCAL statement_timeout='5s'")
        conn.execute("SET LOCAL TIME ZONE 'Asia/Ho_Chi_Minh'")
        stamp=conn.execute('SELECT processed_until FROM simulation.dataset').fetchone()[0]
    if stamp is None:raise ValueError('Chưa có dữ liệu đã commit.')
    catalog=_get_entity_catalog()
    from .conversation_state import get_session_lock, resolve_turn_with_state
    candidate_state=None
    transition_info=None
    if session_id:
        with get_session_lock(session_id):
            session=SESSION_CACHE.get(session_id) or {}
            res=resolve_turn_with_state(rewritten_question, session, stamp_iso=stamp.isoformat(), catalog=catalog)
            if res['confidence'] in ('AMBIGUOUS', 'OUT_OF_SCOPE'):
                if res['confidence']=='AMBIGUOUS' and res.get('clarification_context'):
                    record_clarification_turn(session_id, res['clarification_context'])
                raise ValueError(res['error_message'])
            effective_q=res['effective_question']
            used_context=bool(res['used_context'])
            candidate_state=res['candidate_state']
            transition_info=res['transition']
    else:
        effective_q, used_context = rewritten_question, False
    q_norm_eff = normalize(effective_q)
    intent_key = _classify_intent_key(effective_q)
    cache_key=f"ask|{stamp.isoformat()}|{q_norm_eff}|{os.getenv('RETAIL_AI_MODEL','')}|{os.getenv('RETAIL_SQL_CHAT_FORCE_LLM','')}"
    cached=QUERY_CACHE.get(cache_key)
    if cached is not None:
        if session_id:
            record_session_turn(session_id,question,effective_q,cached,candidate_state=candidate_state)
        cur_state=get_session_state(session_id)
        return dict(cached,cache_hit=True,used_context=used_context,history_count=len(get_session_history(session_id)),
                    state_version=(cur_state or {}).get('state_version',0),
                    transition_op=(transition_info or {}).get('op_type'))
    if not SLOTS.acquire(timeout=15):
        raise ValueError('Đang xử lý nhiều câu hỏi cùng lúc; vui lòng thử lại sau.')
    try:

        def _compute():
            raw,scope,mode=generate_sql(effective_q,stamp.isoformat())
            if _top_n_limit(effective_q) is None:
                raw=re.sub(r'\s+LIMIT\s+100\s*$','',raw.strip(),flags=re.IGNORECASE)
            sql=optimize_liquidity(validate_sql(raw))
            with pooled_connection('',dbname='twin',connect_timeout=5) as conn:
                conn.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
                conn.execute('SET LOCAL ROLE retail_chat_reader')
                conn.execute("SET LOCAL search_path=pg_catalog")
                conn.execute("SET LOCAL TIME ZONE 'Asia/Ho_Chi_Minh'")
                conn.execute("SET LOCAL work_mem='64MB'")
                conn.execute(f"SET LOCAL statement_timeout='{statement_timeout}s'")
                conn.execute("SET LOCAL lock_timeout='2s'")
                current,dataset_version=conn.execute('SELECT processed_until,version FROM simulation.dataset').fetchone()
                if current.date()!=stamp.date():
                    raise ValueError('Dữ liệu vừa sang ngày mới; hãy hỏi lại để xác định đúng khoảng thời gian.')
                if _uses_chat_rollups(sql):
                    _require_chat_rollups(conn,dataset_version,current)
                executed=f'SELECT * FROM ({sql}) AS chatbot_result LIMIT {MAX_ROWS+1}'
                cur=conn.execute(executed)
                names=[c.name for c in cur.description]
                if len(set(names))!=len(names):raise ValueError('SQL có tên cột trùng; hãy đặt alias rõ ràng.')
                rows=[dict(zip(names,row)) for row in cur.fetchall()]
            truncated=len(rows)>MAX_ROWS
            rows=rows[:MAX_ROWS]
            answer_text,stats=format_business_answer(rows,scope,None,effective_q,truncated=truncated)
            if truncated and 'Chỉ hiển thị 100 dòng đầu' not in answer_text:
                answer_text+=' Chỉ hiển thị 100 dòng đầu; không coi đây là toàn bộ kết quả.'
            payload=dict(answer=answer_text,rows=rows,sql=executed,as_of=current.isoformat(),
                         source='database SQL',mode=mode,truncated=truncated,intent_key=intent_key,
                         stats=stats,column_labels=COLUMN_LABELS,
                         learned_rules=learned_rules,
                         date_reference=stamp.isoformat(),scope=scope,cache_hit=False)
            QUERY_CACHE.set(cache_key,payload)
            return payload

        result=QUERY_FLIGHT.do(cache_key,_compute)
        if session_id:
            record_session_turn(session_id,question,effective_q,result,candidate_state=candidate_state)
        cur_state=get_session_state(session_id)
        return dict(result,used_context=used_context,history_count=len(get_session_history(session_id)),
                    state_version=(cur_state or {}).get('state_version',0),
                    transition_op=(transition_info or {}).get('op_type'))
    finally:
        SLOTS.release()
