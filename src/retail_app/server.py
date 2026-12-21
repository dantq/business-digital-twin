from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from pathlib import Path
from datetime import date, datetime
from decimal import Decimal
import gzip, json, re, threading, time, unicodedata, logging, os
import sqlite3
from urllib.parse import parse_qs, urlparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import psycopg
from psycopg import sql as psql
from .cache import ShardedLRUCache, Singleflight
from .db_pool import pooled_connection
from .queries import QUERIES, CHAT_ROLE_QUERIES, ROLLUP_QUERIES, NOTES
from .forecast import build, locked_evaluation_end
from .business_ops import (
    enrich_customer_clv,
    build_expiry_rescue_plan,
    enrich_market_basket_rules,
    enrich_store_pnl_ebitda,
    build_supplier_po_plan,
    compute_working_capital_metrics,
    compute_model_health_monitor,
)
from .ml_report import read_report
from .decision_briefing import build_daily_briefing
from twin.dashboard_rollups import VERSION as ROLLUP_VERSION, is_current as rollups_are_current

ROOT=Path(__file__).resolve().parents[2]
CACHE={'data':None,'error':None,'refreshing':False,'last_refresh_seconds':None,
       'source_as_of':None,'refresh_started_at':None,'last_refresh_at':None}
LOCK=threading.Lock()
_API_DATA_WIRE_CACHE={'key':None,'raw':None,'gzip':None}
_API_DATA_WIRE_LOCK=threading.Lock()
BREAKDOWN_CACHE=ShardedLRUCache(capacity=256,ttl_seconds=300.0,num_shards=8)
BREAKDOWN_FLIGHT=Singleflight()
_PRIMARY_STORE_CACHE={'as_of':None,'by_customer':None}
_PRIMARY_STORE_LOCK=threading.Lock()
SNAPSHOT_FILE=ROOT/'.venv/dashboard-snapshot.json'
SNAPSHOT_WORKERS=3
CORE_SNAPSHOT_KEYS=(
    'balance_history','aging','daily_units','monthly','liquidity','cashflow','daily',
    'stores','channels','products','customers','inventory','lots','lost','suppliers',
    'obligations','cash_daily','invoices','receivables',
    'as_of','generated_at','forecast','customer_groups',
)

def _enrich_business_snapshot(data):
    """Compute forecast, LightGBM-CLV, expiry rescue, supplier PO, CCC, and MLOps SLA."""
    data.setdefault('combos', [])
    data.setdefault('store_pnl', [])
    data.setdefault('shrinkage', [])
    data['combos'] = enrich_market_basket_rules(data.get('combos') or [], sample_orders=6000)
    data['store_pnl'] = enrich_store_pnl_ebitda(data.get('store_pnl') or [])
    data['forecast'] = build(data)
    groups = {}
    for row in data.get('customers') or []:
        row['behavior_group'] = (
            'Chưa mua' if not row.get('purchases')
            else 'Lâu chưa quay lại' if int(row.get('recency_days') or 0) >= 60
            else 'Mua lặp lại' if int(row.get('purchases') or 0) >= 2
            else 'Mua một lần'
        )
        group = groups.setdefault(
            row['behavior_group'],
            dict(group=row['behavior_group'], customers=0, net_spend=0, purchases=0),
        )
        group['customers'] += 1
        group['net_spend'] += row.get('net_spend') or 0
        group['purchases'] += row.get('purchases') or 0
    data['customer_groups'] = list(groups.values())

    clv_info = enrich_customer_clv(
        data.get('customers') or [],
        data.get('as_of'),
        data.get('start_date'),
    )
    data['vip_at_risk'] = clv_info['vip_at_risk']
    data['clv_summary'] = clv_info['clv_summary']

    rescue_info = build_expiry_rescue_plan(
        data.get('lots') or [],
        data.get('aging') or [],
        data.get('inventory') or [],
        data['forecast'].get('replenishment') or [],
    )
    data['expiry_summary'] = rescue_info['expiry_summary']
    data['expiry_rescue'] = rescue_info['expiry_rescue']

    sup_po = build_supplier_po_plan(
        data['forecast'].get('replenishment') or [],
        data.get('suppliers') or [],
    )
    data['supplier_po'] = sup_po['supplier_po']
    data['supplier_po_summary'] = sup_po['supplier_po_summary']

    wc = compute_working_capital_metrics(
        data.get('balance_history') or [],
        data.get('daily') or [],
        data.get('as_of'),
    )
    data['working_capital'] = wc['working_capital']
    data['working_capital_history'] = wc['working_capital_history']

    lock_ok = True
    lock_cutoff = None
    try:
        lc = locked_evaluation_end(ROOT)
        lock_cutoff = str(lc) if lc else None
    except RuntimeError:
        lock_ok = False
    mh = compute_model_health_monitor(data, lock_ok=lock_ok, lock_cutoff=lock_cutoff)
    data['model_health'] = mh['model_health']
    data['model_health_summary'] = mh['model_health_summary']

    data.setdefault('notes', NOTES)
    return data

def save_snapshot(data):
    temporary=SNAPSHOT_FILE.with_suffix('.tmp')
    temporary.write_text(json.dumps(data,ensure_ascii=False,default=encode),encoding='utf-8')
    temporary.replace(SNAPSHOT_FILE)

def restore_snapshot():
    try:
        data=json.loads(SNAPSHOT_FILE.read_text(encoding='utf-8'))
        if not all(k in data for k in CORE_SNAPSHOT_KEYS):
            return
        data.setdefault('read_model','source_tables')
        data['notes'] = {**NOTES, **(data.get('notes') or {})}
        data['ai_mode']='Ollama: '+os.environ['RETAIL_AI_MODEL'] if os.getenv('RETAIL_AI_MODEL') else 'Chatbot SQL theo mẫu (chưa cấu hình LLM)'
        # Recompute metrics & executive enrichments under current code and holdout cutoff.
        _enrich_business_snapshot(data)
        duration=data.get('refresh_duration_seconds')
        if duration is None:
            try:
                duration=max(0.0,(datetime.fromtimestamp(SNAPSHOT_FILE.stat().st_mtime)-datetime.fromisoformat(data['generated_at'])).total_seconds())
            except (OSError,ValueError,TypeError):
                duration=None
        with LOCK:
            CACHE['data']=data
            CACHE['source_as_of']=data['as_of']
            CACHE['last_refresh_at']=data['generated_at']
            CACHE['last_refresh_seconds']=duration
    except (OSError,ValueError,TypeError):
        logging.info('No usable saved dashboard snapshot')

def encode(value):
    if isinstance(value,Decimal):return float(value)
    if hasattr(value,'isoformat'):return value.isoformat()
    raise TypeError(type(value).__name__)

def _rollups_ready(rollup_row,dataset_version,stamp):
    return rollups_are_current(rollup_row,dataset_version,stamp)

def parse_question_payload(raw):
    """Parse a strict JSON question payload without coercing arbitrary values."""
    try:
        payload=json.loads(raw.decode('utf-8'))
    except (UnicodeDecodeError,json.JSONDecodeError) as exc:
        raise ValueError('Nội dung phải là JSON UTF-8 hợp lệ.') from exc
    if not isinstance(payload,dict):
        raise ValueError('JSON phải là một đối tượng có trường question.')
    question=payload.get('question')
    if not isinstance(question,str) or not 1<=len(question.strip())<=1000:
        raise ValueError('question phải là chuỗi từ 1 đến 1.000 ký tự.')
    return question

def snapshot():
    data={}
    # Keep one exporting transaction open while bounded workers import exactly
    # the same MVCC snapshot. This cuts wall time without mixing checkpoints.
    with psycopg.connect('',dbname='twin',autocommit=True,application_name='dashboard-snapshot-coordinator') as coordinator:
        with coordinator.transaction():
            coordinator.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY')
            coordinator.execute('SET LOCAL ROLE retail_dashboard_reader')
            coordinator.execute("SET LOCAL statement_timeout='5s'")
            coordinator.execute("SET LOCAL TIME ZONE 'Asia/Ho_Chi_Minh'")
            stamp,start,config,dataset_version=coordinator.execute('SELECT processed_until,start_date,config,version FROM simulation.dataset').fetchone()
            if stamp is None:raise ValueError('Chưa có checkpoint hoàn chỉnh')
            with LOCK:CACHE['source_as_of']=stamp.isoformat()
            snapshot_id=coordinator.execute('SELECT pg_export_snapshot()').fetchone()[0]
            active_queries=dict(QUERIES)
            rollup_state=coordinator.execute("SELECT to_regclass('dashboard_cache.rollup_state')").fetchone()[0]
            rollup_row=coordinator.execute('SELECT version,dataset_version,watermark FROM dashboard_cache.rollup_state WHERE id=1').fetchone() if rollup_state else None
            read_model='source_tables'
            if _rollups_ready(rollup_row,dataset_version,stamp):
                active_queries.update(ROLLUP_QUERIES)
                read_model='incremental_rollups'
            data.update(as_of=stamp.isoformat(),start_date=str(start),config=config,generated_at=datetime.now().isoformat(),read_model=read_model)
            with ThreadPoolExecutor(max_workers=SNAPSHOT_WORKERS,thread_name_prefix='dashboard-query') as pool:
                futures={pool.submit(_read_snapshot_query,key,query,snapshot_id,'retail_dashboard_reader'):key for key,query in active_queries.items()}
                if read_model=='incremental_rollups':
                    for key,query in CHAT_ROLE_QUERIES.items():
                        futures[pool.submit(_read_snapshot_query,key,query,snapshot_id,'retail_chat_reader',True)]=key
                for future in as_completed(futures):
                    key=futures[future]
                    try:
                        data[key]=future.result()
                    except psycopg.errors.QueryCanceled as exc:
                        raise RuntimeError(f'Báo cáo {key} vượt giới hạn 90 giây. Hệ thống sẽ thử lại.') from exc
    data=json.loads(json.dumps(data,default=encode))
    data['ml_forecast']=read_report(ROOT/'docs/ml-evaluation.json',data['as_of'])
    data['notes']=dict(NOTES)
    data.setdefault('read_model','source_tables')
    all_sources = dict(active_queries)
    if read_model == 'incremental_rollups':
        all_sources.update(CHAT_ROLE_QUERIES)
    data['sources']=all_sources
    data['ai_mode']='Ollama: '+os.environ['RETAIL_AI_MODEL'] if os.getenv('RETAIL_AI_MODEL') else 'Chatbot SQL theo mẫu (chưa cấu hình LLM)'
    _enrich_business_snapshot(data)
    return data

def _read_snapshot_query(key,query,snapshot_id,role_name='retail_dashboard_reader',optional=False):
    started=time.monotonic()
    logging.info('Snapshot query started: %s',key)
    try:
        with psycopg.connect('',dbname='twin',autocommit=True,application_name='dashboard-'+key) as conn:
            with conn.transaction():
                conn.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY')
                conn.execute(psql.SQL('SET TRANSACTION SNAPSHOT {}').format(psql.Literal(snapshot_id)))
                conn.execute(psql.SQL('SET LOCAL ROLE {}').format(psql.Identifier(role_name)))
                conn.execute("SET LOCAL statement_timeout='90s'")
                conn.execute("SET LOCAL work_mem='64MB'")
                conn.execute("SET LOCAL TIME ZONE 'Asia/Ho_Chi_Minh'")
                if key=='obligations':
                    conn.execute("SET LOCAL enable_mergejoin=off")
                cur=conn.execute(query)
                rows=[dict(zip([c.name for c in cur.description],row)) for row in cur.fetchall()]
        logging.info('Snapshot query complete: %s (%.1fs)',key,time.monotonic()-started)
        return rows
    except psycopg.Error:
        if optional:
            logging.warning('Optional snapshot query skipped (%s)', key)
            return []
        raise

def refresh():
    with LOCK:
        if CACHE['refreshing']:return
        CACHE['refreshing']=True
        CACHE['refresh_started_at']=datetime.now().isoformat()
        CACHE['error']=None
    _refresh_claimed()

def _refresh_claimed():
    started=time.monotonic()
    try:
        result=snapshot()
        result['generated_at']=datetime.now().isoformat()
        elapsed=round(time.monotonic()-started,1)
        result['refresh_duration_seconds']=elapsed
        with LOCK:CACHE.update(data=result,error=None,last_refresh_seconds=elapsed,
                               source_as_of=result['as_of'],last_refresh_at=result['generated_at'])
        logging.info('Dashboard snapshot ready at %s in %.1fs (%d report sections; %d workers; read_model=%s)',
                     result['as_of'],elapsed,len(QUERIES),SNAPSHOT_WORKERS,result.get('read_model','source_tables'))
        try:save_snapshot(result)
        except OSError:logging.exception('Could not persist dashboard snapshot')
    except Exception as exc:
        logging.exception('Snapshot failed')
        with LOCK:CACHE.update(error=str(exc),last_refresh_seconds=round(time.monotonic()-started,1))
    finally:
        with LOCK:
            CACHE['refreshing']=False
            CACHE['refresh_started_at']=None

def request_refresh():
    with LOCK:
        if CACHE['refreshing']:return False
        CACHE['refreshing']=True
        CACHE['refresh_started_at']=datetime.now().isoformat()
        CACHE['error']=None
    threading.Thread(target=_refresh_claimed,name='dashboard-manual-refresh',daemon=True).start()
    return True

def normalize(text):
    return ''.join(c for c in unicodedata.normalize('NFD',text.lower().replace('đ','d')) if unicodedata.category(c)!='Mn')

TOPICS=[('suppliers',['nha cung cap','giao cham','giao tre']),('receivables',['phai thu','no khach','khach no']),
 ('customers',['khach hang','khach','quay lai']),('lots',['het han','han su dung','lo hang']),
 ('lost',['thieu hang','mat co hoi']),('inventory',['ton kho','nhap hang','ton lau']),
 ('channels',['kenh','online','b2b','pos']),('stores',['cua hang','chi nhanh']),
 ('products',['san pham','mat hang']),('cashflow',['dong tien','luu chuyen']),
 ('liquidity',['tien','ngan hang','thanh khoan']),('monthly',['doanh thu','loi nhuan','kinh doanh']),
 ('invoices',['hoa don','chung tu'])]

def _build_proactive_guidance(question, message):
    from .sql_chat import _extract_turn_slots, detect_unsupported_construct

    unsup = detect_unsupported_construct(question)
    if unsup is not None:
        return {
            'guidance': {
                'category': unsup['category'],
                'title': unsup['title'],
                'how_to_fix': '💡 Chọn ngay một câu hỏi chuẩn gần nhất bên dưới (hoặc bấm "Sửa lại câu vừa gõ"):',
                'can_reply_short': False,
            },
            'suggestions': list(unsup['suggestions']),
            'clarification_context': None,
        }

    msg = normalize(str(message or ''))
    slots = _extract_turn_slots(question or '')
    base_m = slots.get('metric') or 'Doanh thu'
    grp = (' ' + slots['group_frag']) if slots.get('group_frag') else ' theo cửa hàng'
    flt = (' ' + slots['filter_frag']) if slots.get('filter_frag') else ''

    # 1. Free-form average refusal (must run BEFORE missing_period because error text mentions "khoảng thời gian")
    if 'trung binh tu do' in msg:
        return {
            'guidance': {
                'category': 'unsupported_stat',
                'title': 'Chưa hỗ trợ tính trung bình tự do',
                'how_to_fix': '💡 Hệ thống hỗ trợ Giá trị đơn hàng trung bình (AOV), tổng chỉ tiêu, tỷ trọng hoặc so sánh hai kỳ. Chọn mẫu chuẩn:',
                'can_reply_short': False,
            },
            'suggestions': [
                'Giá trị đơn hàng trung bình tháng 10 năm 2026 theo cửa hàng',
                'Giá trị đơn hàng trung bình tháng 10 năm 2026 theo kênh',
                'Doanh thu tháng 10 năm 2026 theo ngày',
                'So sánh doanh thu tháng 9 và tháng 10/2026',
            ],
            'clarification_context': None,
        }

    # 2. Comparison missing 2 valid intervals / causal question (must run BEFORE missing_period!)
    if 'nhan qua' in msg or 'so sanh' in msg or 'hai khoang' in msg or '2 khoang' in msg:
        m_low = base_m.lower()
        return {
            'guidance': {
                'category': 'comparison_format',
                'title': 'Cần nêu rõ hai mốc thời gian hoặc hai đối tượng để so sánh',
                'how_to_fix': '💡 Mẫu chuẩn: "So sánh [chỉ tiêu] [mốc 1] và [mốc 2]" hoặc "Bất thường doanh thu 14 ngày gần đây":',
                'can_reply_short': False,
            },
            'suggestions': [
                f'So sánh {m_low} tháng 10 và tháng 11/2026',
                f'So sánh {m_low} tháng 11/2026 với cùng kỳ năm ngoái',
                'So sánh doanh thu kênh Online và POS tháng 11/2026',
                'Bất thường doanh thu 14 ngày gần đây',
            ],
            'clarification_context': None,
        }

    # 3. Missing or ambiguous time period -> slot-preserving quick chips + 1-turn short reply
    if any(k in msg for k in ('khoang thoi gian', 'thang nao', 'quy nao', 'chua co quy uoc', 'tuan nay', 'nam cu the')):
        m_cap = base_m[0].upper() + base_m[1:]
        is_pnl = 'lai lo' in normalize(base_m)
        sugg = [
            f'{m_cap}{grp}{flt} tháng 11/2026',
            f'{m_cap}{grp}{flt} tháng 10/2026',
            f'{m_cap}{flt} quý 3 năm 2026',
            f'{m_cap}{flt} năm 2026 theo tháng' if is_pnl else f'{m_cap}{flt} 7 ngày gần nhất',
        ]
        slot_parts = [m_cap, (slots.get('group_frag') or '').strip(), (slots.get('filter_frag') or '').strip()]
        clean_base = ' '.join(p for p in slot_parts if p).strip() or str(question or '').strip().rstrip('?.!')
        return {
            'guidance': {
                'category': 'missing_period',
                'title': 'Cần bổ sung mốc thời gian cụ thể',
                'how_to_fix': '💬 Bạn có thể gõ trả lời ngắn mốc thời gian ngay bên dưới (ví dụ: "tháng 10/2026" hoặc "quý 3/2026"), hoặc bấm câu hoàn chỉnh:',
                'can_reply_short': True,
            },
            'suggestions': sugg,
            'clarification_context': {
                'domain': 'sql_slot',
                'missing': 'period',
                'base_question': clean_base,
            },
        }

    # 4. Missing share/ratio breakdown dimension
    if 'chieu phan tich ty trong' in msg:
        t_frag = slots.get('time_frag') or 'tháng 10/2026'
        return {
            'guidance': {
                'category': 'missing_dimension',
                'title': 'Cần nêu rõ chiều phân tích tỷ trọng',
                'how_to_fix': '💬 Gõ tiếp chiều muốn chia (ví dụ: "theo kênh" hoặc "theo cửa hàng"), hoặc bấm chọn nhanh:',
                'can_reply_short': True,
            },
            'suggestions': [
                f'Tỷ trọng doanh thu theo kênh {t_frag}',
                f'Tỷ trọng doanh thu theo cửa hàng {t_frag}',
                f'Tỷ lệ trả hàng theo kênh {t_frag}',
                f'Biên lợi nhuận gộp theo cửa hàng {t_frag}',
            ],
            'clarification_context': {
                'domain': 'sql_slot',
                'missing': 'share_dim',
                'metric_prefix': 'Tỷ trọng doanh thu',
                'time_frag': t_frag,
            },
        }

    # 4. Unrecognized or ambiguous store / channel
    if any(k in msg for k in ('ten cua hang', 'nhieu cua hang', 'ma cua hang', 'nhan dien duoc kenh')):
        t_frag = slots.get('time_frag') or 'tháng 10/2026'
        m_cap = base_m[0].upper() + base_m[1:]
        is_channel_err = 'kenh' in msg
        return {
            'guidance': {
                'category': 'invalid_entity',
                'title': 'Chưa xác định được kênh bán hợp lệ' if is_channel_err else 'Chưa xác định rõ cửa hàng / chi nhánh',
                'how_to_fix': (
                    '💡 Hệ thống hỗ trợ 3 kênh: POS, ONLINE, B2B. Chọn mẫu bên dưới:'
                    if is_channel_err else
                    '💬 Bạn có thể gõ tên/mã cửa hàng (ví dụ: "cửa hàng 1" hoặc "theo cửa hàng"), hoặc bấm mẫu:'
                ),
                'can_reply_short': not is_channel_err,
            },
            'suggestions': (
                [
                    f'{m_cap} kênh ONLINE {t_frag}',
                    f'{m_cap} kênh POS {t_frag}',
                    f'{m_cap} theo kênh {t_frag}',
                    f'{m_cap} kênh B2B {t_frag}',
                ]
                if is_channel_err else
                [
                    f'{m_cap} theo cửa hàng {t_frag}',
                    f'{m_cap} cửa hàng 1 {t_frag}',
                    f'{m_cap} cửa hàng Thảo Điền {t_frag}',
                    f'{m_cap} cửa hàng Võ Thị Sáu {t_frag}',
                ]
            ),
            'clarification_context': None if is_channel_err else {
                'domain': 'sql_slot',
                'missing': 'store',
                'metric_phrase': m_cap,
                'time_frag': t_frag,
            },
        }

    # 5. P&L daily granularity limitation
    if 'chi co du lieu theo thang' in msg:
        return {
            'guidance': {
                'category': 'granularity_limit',
                'title': 'Báo cáo lãi/lỗ tổng hợp theo tháng, quý hoặc năm',
                'how_to_fix': '💡 Để xem chi tiết theo ngày hãy hỏi Doanh thu / Lợi nhuận gộp theo ngày, hoặc chọn báo cáo P&L theo tháng bên dưới:',
                'can_reply_short': False,
            },
            'suggestions': [
                'Lãi lỗ tháng 10 năm 2026 theo cửa hàng',
                'Lãi lỗ năm 2026 theo tháng',
                'EBITDA của từng cửa hàng năm 2026 là bao nhiêu?',
                'Doanh thu tháng 10 năm 2026 theo ngày',
            ],
            'clarification_context': None,
        }

    # 6. VAT exclusion
    if 'vat' in msg:
        return {
            'guidance': {
                'category': 'vat_policy',
                'title': 'Hệ thống thống kê theo doanh thu thuần chưa VAT',
                'how_to_fix': '💡 Toàn bộ sổ cái bán lẻ ghi nhận doanh thu thuần chưa VAT và đã trừ hàng trả; hãy chọn mẫu chuẩn:',
                'can_reply_short': False,
            },
            'suggestions': [
                'Doanh thu thuần tháng 11 năm 2026 theo cửa hàng',
                'Lãi lỗ năm 2026 theo tháng',
            ],
            'clarification_context': None,
        }

    # 6b. Employee-scope refusal (e.g. salary / attendance not supported)
    if 'nhan vien' in msg:
        return {
            'guidance': {
                'category': 'out_of_schema',
                'title': 'Phạm vi dữ liệu nhân sự được hỗ trợ',
                'how_to_fix': '💡 Bạn có thể tra cứu số lượng nhân viên theo cửa hàng/vị trí hoặc xếp hạng doanh thu thuần nhân viên (không tra cứu lương cá nhân):',
                'can_reply_short': False,
            },
            'suggestions': [
                'Có bao nhiêu nhân viên ở các cửa hàng?',
                'Cơ cấu nhân viên theo vị trí',
                'Top 5 nhân viên doanh thu 7 ngày gần nhất',
                'Danh sách nhân viên cửa hàng 1',
            ],
            'clarification_context': None,
        }

    # 7. Free-form average unsupported (AOV supported)
    if 'trung binh' in msg:
        return {
            'guidance': {
                'category': 'unsupported_average',
                'title': 'Hỗ trợ giá trị đơn hàng trung bình (AOV) & tổng chỉ tiêu',
                'how_to_fix': '💡 Thử hỏi theo AOV, tỷ trọng hoặc so sánh hai kỳ:',
                'can_reply_short': False,
            },
            'suggestions': [
                'Giá trị đơn hàng trung bình tháng 11 năm 2026 là bao nhiêu?',
                'Doanh thu tháng 11 năm 2026 theo kênh',
                'Tỷ trọng doanh thu theo kênh tháng 11 năm 2026',
            ],
            'clarification_context': None,
        }

    # 8. Read-only / security guard
    if 'chi ho tro doc' in msg or 'khong duoc phep' in msg:
        return {
            'guidance': {
                'category': 'security_readonly',
                'title': 'Chế độ bảo vệ sổ cái chỉ đọc',
                'how_to_fix': '🔒 Trợ lý chỉ đọc dữ liệu qua role retail_chat_reader và không thực thi câu lệnh ghi/bảng hệ thống. Bạn có thể hỏi các chỉ tiêu điều hành:',
                'can_reply_short': False,
            },
            'suggestions': [
                'Tình hình kinh doanh hôm nay thế nào?',
                'EBITDA của từng cửa hàng năm 2026 là bao nhiêu?',
                'Chu kỳ chuyển đổi tiền mặt CCC hiện tại thế nào?',
                'Đề xuất nhập hàng tồn kho',
            ],
            'clarification_context': None,
        }

    # 9. Generic fallback coaching
    return {
        'guidance': {
            'category': 'generic_guidance',
            'title': 'Chưa nhận diện được chỉ tiêu phù hợp trong câu hỏi',
            'how_to_fix': '💡 Công thức hỏi chuẩn: [Chỉ tiêu: Doanh thu / Lợi nhuận gộp / Tồn kho / Dự báo] + [Theo cửa hàng / kênh / sản phẩm] + [Tháng MM/2026]',
            'can_reply_short': False,
        },
        'suggestions': [
            'Tôi có thể hỏi những câu hỏi nào?',
            'Tình hình kinh doanh hôm nay thế nào?',
            'EBITDA của từng cửa hàng năm 2026 là bao nhiêu?',
            'Đề xuất nhập hàng tồn kho',
        ],
        'clarification_context': None,
    }


def _error_suggestions(question, message):
    return _build_proactive_guidance(question, message)['suggestions']


def _route_tool_with_session(question, data=None, session_id=None):
    from .assistant import answer_special_question
    effective_q = question
    used_ctx = False
    if session_id:
        from .conversation_state import (
            get_session_lock,
            is_sql_state_continuation,
            resolve_pronouns_for_tool,
        )
        from .feedback import apply_learned_synonyms
        from .sql_chat import (
            SESSION_CACHE,
            get_session_history,
            get_session_state,
            record_tool_turn,
            resolve_followup_question,
        )
        rewritten_q, _ = apply_learned_synonyms(question)
        with get_session_lock(session_id):
            sess = SESSION_CACHE.get(session_id) or {}
            # Never hijack an active SQL follow-up into an unrelated snapshot tool
            if is_sql_state_continuation(rewritten_q, sess):
                return None
            # Substitute active branch/entity pronouns before tool execution
            pron_q, pron_used = resolve_pronouns_for_tool(rewritten_q, sess)
            if pron_used:
                effective_q, used_ctx = pron_q, True
            elif sess.get('pending_clarification') or sess.get('last_tool_topic'):
                cand_q, cand_used, _ = resolve_followup_question(rewritten_q, session_id)
                if cand_used:
                    effective_q, used_ctx = cand_q, True
        tool_ans = answer_special_question(effective_q, data)
        if tool_ans is not None:
            record_tool_turn(session_id, question, effective_q, tool_ans)
            cur_state = get_session_state(session_id)
            out = dict(
                tool_ans,
                history_count=len(get_session_history(session_id)),
                state_version=(cur_state or {}).get('state_version', 0),
            )
            if used_ctx:
                out['used_context'] = True
                out['effective_question'] = effective_q
            return out
        return None
    return answer_special_question(question, data)


def answer(question,data=None,session_id=None):
    from .sql_chat import record_clarification_turn, sql_answer
    try:
        tool_answer=_route_tool_with_session(question,data,session_id=session_id)
        if tool_answer is not None:return tool_answer
        return sql_answer(question,session_id=session_id) if session_id else sql_answer(question)
    except ValueError as exc:
        message=str(exc)
    except psycopg.errors.QueryCanceled:
        message='Truy vấn vượt quá 30 giây. Hãy thu hẹp khoảng thời gian hoặc chỉ tiêu.'
    except psycopg.Error:
        logging.exception('SQL chatbot database error')
        message='Không thực hiện được truy vấn. Hãy thử câu hỏi cụ thể hơn hoặc kiểm tra kết nối database.'
    except Exception:
        logging.exception('SQL chatbot model error')
        message='Không nhận được SQL hợp lệ từ mô hình. Hãy kiểm tra Ollama và RETAIL_AI_MODEL.'
    proactive = _build_proactive_guidance(question, message)
    if session_id and proactive.get('clarification_context'):
        record_clarification_turn(session_id, proactive['clarification_context'])
    return dict(answer=message,rows=[],sql='',as_of=(data or {}).get('as_of'),
                mode='Chatbot SQL — chưa có kết quả',source='',error_code='query_not_executed',
                suggestions=proactive['suggestions'],guidance=proactive['guidance'])

def prepare_answer(question,data=None,session_id=None):
    from .sql_chat import prepare_sql_plan, record_clarification_turn
    try:
        tool_answer=_route_tool_with_session(question,data,session_id=session_id)
        if tool_answer is not None:return tool_answer
        return prepare_sql_plan(question,session_id=session_id)
    except ValueError as exc:
        message=str(exc)
    except psycopg.Error:
        logging.exception('SQL chatbot prepare DB error')
        message='Không kết nối được database để xác định mốc dữ liệu.'
    except Exception:
        logging.exception('SQL chatbot prepare error')
        message='Không phân tích được câu hỏi; hãy diễn đạt rõ chỉ tiêu và thời gian hơn.'
    proactive = _build_proactive_guidance(question, message)
    if session_id and proactive.get('clarification_context'):
        record_clarification_turn(session_id, proactive['clarification_context'])
    return dict(error=message,as_of=(data or {}).get('as_of'),requires_confirmation=False,
                suggestions=proactive['suggestions'],guidance=proactive['guidance'])

def execute_answer(plan_id,data=None):
    from .sql_chat import execute_sql_plan
    try:
        return execute_sql_plan(plan_id)
    except ValueError as exc:
        message=str(exc)
    except psycopg.errors.QueryCanceled:
        message='Truy vấn vượt quá 30 giây. Hãy thu hẹp khoảng thời gian hoặc chỉ tiêu.'
    except psycopg.Error:
        logging.exception('SQL chatbot execute DB error')
        message='Không thực hiện được truy vấn.'
    except Exception:
        logging.exception('SQL chatbot execute error')
        message='Lỗi thực thi kế hoạch truy vấn.'
    return dict(answer=message,rows=[],sql='',as_of=(data or {}).get('as_of'),
                mode='Chatbot SQL — chưa có kết quả',source='',error_code='query_not_executed')

def refresh_if_changed():
    with pooled_connection('',dbname='twin',connect_timeout=5) as conn:
        conn.execute('SET TRANSACTION READ ONLY')
        conn.execute('SET LOCAL ROLE retail_dashboard_reader')
        conn.execute("SET LOCAL statement_timeout='5s'")
        stamp,dataset_version=conn.execute('SELECT processed_until,version FROM simulation.dataset').fetchone()
        if conn.execute("SELECT to_regclass('dashboard_cache.rollup_state')").fetchone()[0]:
            rollup=conn.execute('SELECT version,dataset_version,watermark FROM dashboard_cache.rollup_state WHERE id=1').fetchone()
            desired_model='incremental_rollups' if _rollups_ready(rollup,dataset_version,stamp) else 'source_tables'
        else:
            desired_model='source_tables'
    with LOCK:
        previous=CACHE['data']
        needed=(previous is None or (stamp is not None and stamp.isoformat()!=previous['as_of'])
                or previous.get('read_model','source_tables')!=desired_model)
        CACHE['source_as_of']=stamp.isoformat() if stamp else None
    if needed:refresh()

def auto_refresh():
    while True:
        try:refresh_if_changed()
        except Exception as exc:
            logging.exception('Automatic refresh failed')
            with LOCK:CACHE['error']=str(exc)
        time.sleep(60)

def sales_breakdown(date_from, date_to, store_name=None):
    """Return store, channel, product, store P&L, and optional per-store daily series bounded to a date range."""
    try:
        start=date.fromisoformat(date_from)
        end=date.fromisoformat(date_to)
    except ValueError as exc:
        raise ValueError('Ngày không hợp lệ; vui lòng dùng định dạng YYYY-MM-DD hợp lệ.') from exc
    if start>end:
        raise ValueError('Ngày bắt đầu phải trước hoặc bằng ngày kết thúc.')
    scoped_store=(store_name or '').strip() or None
    with LOCK:
        snap=CACHE.get('data') or {}
        snapshot_as_of=snap.get('as_of') or ''
        full_start=str(snap.get('start_date') or '')[:10]
        full_end=str(snap.get('as_of') or '')[:10]
    if not scoped_store and snap and full_start and full_end and str(start)==full_start and str(end)==full_end:
        return dict(
            date_from=str(start),date_to=str(end),as_of=snap.get('as_of'),
            read_model=snap.get('read_model','incremental_rollups'),
            stores=list(snap.get('stores') or []),
            channels=list(snap.get('channels') or []),
            products=list(snap.get('products') or []),
            store_pnl=list(snap.get('store_pnl') or []),
            store_pnl_error=False,
            cache_hit=True,
        )
    cache_key=f'{snapshot_as_of}|{start}|{end}|{scoped_store or ""}'
    cached=BREAKDOWN_CACHE.get(cache_key)
    if cached is not None:
        return dict(cached,cache_hit=True)

    def _compute():
        store_pnl = []
        store_daily = []
        with pooled_connection('',dbname='twin',connect_timeout=5) as conn:
            conn.execute('SET TRANSACTION READ ONLY')
            conn.execute('SET LOCAL ROLE retail_dashboard_reader')
            conn.execute("SET LOCAL statement_timeout='15s'")
            conn.execute("SET LOCAL TIME ZONE 'Asia/Ho_Chi_Minh'")
            stamp,dataset_version=conn.execute('SELECT processed_until,version FROM simulation.dataset').fetchone()
            rollup_state=conn.execute("SELECT to_regclass('dashboard_cache.rollup_state')").fetchone()[0]
            rollup_row=conn.execute('SELECT version,dataset_version,watermark FROM dashboard_cache.rollup_state WHERE id=1').fetchone() if rollup_state else None
            use_rollups=stamp is not None and _rollups_ready(rollup_row,dataset_version,stamp)
            def _fetch(sql,params):
                cur=conn.execute(sql,params)
                cols=[c.name for c in cur.description]
                return [dict(zip(cols,row)) for row in cur.fetchall()]
            if use_rollups:
                if scoped_store:
                    stores=_fetch('''SELECT s.name,COALESCE(SUM(d.net_sales),0) AS net_sales,COALESCE(SUM(d.cogs),0) AS cogs,
                        COALESCE(SUM(d.net_sales-d.cogs),0) AS gross_profit
                        FROM dashboard_cache.daily_retail d JOIN master.stores s ON s.id=d.store_id
                        WHERE s.name = %s AND d.day >= %s AND d.day <= %s GROUP BY s.id,s.name ORDER BY net_sales DESC''',(scoped_store,start,end))
                    channels=_fetch('''SELECT d.channel,COALESCE(SUM(d.net_sales),0) AS net_sales,COALESCE(SUM(d.cogs),0) AS cogs,
                        COALESCE(SUM(d.net_sales-d.cogs),0) AS gross_profit
                        FROM dashboard_cache.daily_retail d JOIN master.stores s ON s.id=d.store_id
                        WHERE s.name = %s AND d.day >= %s AND d.day <= %s GROUP BY d.channel ORDER BY net_sales DESC''',(scoped_store,start,end))
                    store_daily=_fetch('''SELECT d.day,COALESCE(SUM(d.net_sales),0) AS net_sales,COALESCE(SUM(d.cogs),0) AS cogs,
                        COALESCE(SUM(d.net_sales-d.cogs),0) AS gross_profit
                        FROM dashboard_cache.daily_retail d JOIN master.stores s ON s.id=d.store_id
                        WHERE s.name = %s AND d.day >= %s AND d.day <= %s GROUP BY d.day ORDER BY d.day''',(scoped_store,start,end))
                    products=[]
                else:
                    stores=_fetch('''SELECT s.name,COALESCE(SUM(d.net_sales),0) AS net_sales,COALESCE(SUM(d.cogs),0) AS cogs,
                        COALESCE(SUM(d.net_sales-d.cogs),0) AS gross_profit
                        FROM dashboard_cache.daily_retail d JOIN master.stores s ON s.id=d.store_id
                        WHERE d.day >= %s AND d.day <= %s GROUP BY s.id,s.name ORDER BY net_sales DESC''',(start,end))
                    channels=_fetch('''SELECT d.channel,COALESCE(SUM(d.net_sales),0) AS net_sales,COALESCE(SUM(d.cogs),0) AS cogs,
                        COALESCE(SUM(d.net_sales-d.cogs),0) AS gross_profit
                        FROM dashboard_cache.daily_retail d
                        WHERE d.day >= %s AND d.day <= %s GROUP BY d.channel ORDER BY net_sales DESC''',(start,end))
                    products=_fetch('''SELECT p.id,p.name,COALESCE(SUM(d.units),0) AS units,COALESCE(SUM(d.net_sales),0) AS net_sales,
                        COALESCE(SUM(d.cogs),0) AS cogs,COALESCE(SUM(d.net_sales-d.cogs),0) AS gross_profit
                        FROM dashboard_cache.daily_products d JOIN master.products p ON p.id=d.product_id
                        WHERE d.day >= %s AND d.day <= %s GROUP BY p.id,p.name ORDER BY net_sales DESC''',(start,end))
            else:
                if scoped_store:
                    stores=_fetch('''SELECT s.name,COALESCE(SUM(d.net_sales),0) AS net_sales,COALESCE(SUM(d.cogs),0) AS cogs,
                        COALESCE(SUM(d.net_sales-d.cogs),0) AS gross_profit
                        FROM analytics.retail_daily d JOIN master.stores s ON s.id=d.store_id
                        WHERE s.name = %s AND d.day >= %s AND d.day <= %s GROUP BY s.id,s.name ORDER BY net_sales DESC''',(scoped_store,start,end))
                    channels=_fetch('''SELECT d.channel,COALESCE(SUM(d.net_sales),0) AS net_sales,COALESCE(SUM(d.cogs),0) AS cogs,
                        COALESCE(SUM(d.net_sales-d.cogs),0) AS gross_profit
                        FROM analytics.retail_daily d JOIN master.stores s ON s.id=d.store_id
                        WHERE s.name = %s AND d.day >= %s AND d.day <= %s GROUP BY d.channel ORDER BY net_sales DESC''',(scoped_store,start,end))
                    store_daily=_fetch('''SELECT d.day,COALESCE(SUM(d.net_sales),0) AS net_sales,COALESCE(SUM(d.cogs),0) AS cogs,
                        COALESCE(SUM(d.net_sales-d.cogs),0) AS gross_profit
                        FROM analytics.retail_daily d JOIN master.stores s ON s.id=d.store_id
                        WHERE s.name = %s AND d.day >= %s AND d.day <= %s GROUP BY d.day ORDER BY d.day''',(scoped_store,start,end))
                    products=[]
                else:
                    stores=_fetch('''SELECT s.name,COALESCE(SUM(d.net_sales),0) AS net_sales,COALESCE(SUM(d.cogs),0) AS cogs,
                        COALESCE(SUM(d.net_sales-d.cogs),0) AS gross_profit
                        FROM analytics.retail_daily d JOIN master.stores s ON s.id=d.store_id
                        WHERE d.day >= %s AND d.day <= %s GROUP BY s.id,s.name ORDER BY net_sales DESC''',(start,end))
                    channels=_fetch('''SELECT d.channel,COALESCE(SUM(d.net_sales),0) AS net_sales,COALESCE(SUM(d.cogs),0) AS cogs,
                        COALESCE(SUM(d.net_sales-d.cogs),0) AS gross_profit
                        FROM analytics.retail_daily d
                        WHERE d.day >= %s AND d.day <= %s GROUP BY d.channel ORDER BY net_sales DESC''',(start,end))
                    products=_fetch('''WITH x AS (
                        SELECT l.product_id,l.quantity,l.net,l.cost
                        FROM sales.invoice_items l JOIN simulation.events e ON e.id=l.invoice_id
                        WHERE e.occurred_at >= %s::date AND e.occurred_at < (%s::date + INTERVAL '1 day')
                        UNION ALL
                        SELECT l.product_id,-r.quantity,-r.net,-r.cost
                        FROM sales.returns r JOIN sales.invoice_items l ON l.invoice_id=r.invoice_id AND l.line_no=r.line_no
                        JOIN simulation.events e ON e.id=r.id
                        WHERE e.occurred_at >= %s::date AND e.occurred_at < (%s::date + INTERVAL '1 day'))
                        SELECT p.id,p.name,COALESCE(SUM(x.quantity),0) AS units,COALESCE(SUM(x.net),0) AS net_sales,
                        COALESCE(SUM(x.cost),0) AS cogs,COALESCE(SUM(x.net-x.cost),0) AS gross_profit
                        FROM x JOIN master.products p ON p.id=x.product_id GROUP BY p.id,p.name ORDER BY net_sales DESC''',(start,end,start,end))
        store_pnl_failed = False
        if scoped_store and snap and full_start and full_end and str(start)==full_start and str(end)==full_end:
            store_pnl = [r for r in (snap.get('store_pnl') or []) if r.get('store') == scoped_store]
        elif use_rollups:
            try:
                with pooled_connection('',dbname='twin',connect_timeout=5) as c2:
                    c2.execute('SET TRANSACTION READ ONLY')
                    c2.execute('SET LOCAL ROLE retail_chat_reader')
                    c2.execute("SET LOCAL work_mem='64MB'")
                    c2.execute("SET LOCAL statement_timeout='45s'")
                    c2.execute("SET LOCAL TIME ZONE 'Asia/Ho_Chi_Minh'")
                    cur=c2.execute('''WITH rev AS (
                        SELECT d.store_id,SUM(d.net_sales) AS net_sales,SUM(d.cogs) AS cogs
                        FROM dashboard_cache.daily_retail d WHERE d.day >= %s AND d.day <= %s GROUP BY d.store_id),
                        ev AS MATERIALIZED (SELECT id FROM simulation.events WHERE occurred_at >= %s::date AND occurred_at < (%s::date + INTERVAL '1 day')),
                        opex AS (SELECT fe.store_id,SUM(fe.amount) AS opex FROM finance.expenses fe JOIN ev ON ev.id=fe.id GROUP BY fe.store_id),
                        depr AS (SELECT a.store_id,SUM(dp.amount) AS depr FROM accounting.depreciation dp JOIN accounting.assets a ON a.id=dp.asset_id WHERE dp.period >= %s AND dp.period <= %s GROUP BY a.store_id),
                        fees AS (SELECT o.store_id,SUM(st.fee) AS fees FROM finance.settlements st JOIN ev ON ev.id=st.settled_by JOIN finance.receipts rc ON rc.id=st.receipt_id JOIN sales.invoices i ON i.id=rc.invoice_id JOIN sales.orders o ON o.id=i.order_id GROUP BY o.store_id),
                        bd AS (SELECT o.store_id,SUM(w.amount) AS bad_debt FROM finance.writeoffs w JOIN ev ON ev.id=w.id JOIN sales.invoices i ON i.id=w.invoice_id JOIN sales.orders o ON o.id=i.order_id GROUP BY o.store_id),
                        adj AS (SELECT a.warehouse_id AS store_id,SUM(ABS(a.value)) AS shrink_loss FROM inventory.adjustments a JOIN ev ON ev.id=a.id GROUP BY a.warehouse_id)
                        SELECT s.name AS store,COALESCE(r.net_sales,0) AS net_sales,COALESCE(r.cogs,0) AS cogs,
                            COALESCE(r.net_sales,0)-COALESCE(r.cogs,0) AS gross_profit,
                            COALESCE(op.opex,0) AS opex,COALESCE(dp.depr,0) AS depreciation,
                            COALESCE(f.fees,0) AS payment_fees,COALESCE(b.bad_debt,0) AS bad_debt,COALESCE(j.shrink_loss,0) AS shrink_loss,
                            COALESCE(op.opex,0)+COALESCE(dp.depr,0)+COALESCE(f.fees,0)+COALESCE(b.bad_debt,0)+COALESCE(j.shrink_loss,0) AS expenses,
                            (COALESCE(r.net_sales,0)-COALESCE(r.cogs,0))-(COALESCE(op.opex,0)+COALESCE(f.fees,0)+COALESCE(b.bad_debt,0)+COALESCE(j.shrink_loss,0)) AS ebitda,
                            ROUND(((COALESCE(r.net_sales,0)-COALESCE(r.cogs,0))-(COALESCE(op.opex,0)+COALESCE(f.fees,0)+COALESCE(b.bad_debt,0)+COALESCE(j.shrink_loss,0)))*100.0/NULLIF(r.net_sales,0),2) AS ebitda_margin_pct,
                            (COALESCE(r.net_sales,0)-COALESCE(r.cogs,0))-(COALESCE(op.opex,0)+COALESCE(dp.depr,0)+COALESCE(f.fees,0)+COALESCE(b.bad_debt,0)+COALESCE(j.shrink_loss,0)) AS profit_before_income_tax,
                            ROUND(((COALESCE(r.net_sales,0)-COALESCE(r.cogs,0))-(COALESCE(op.opex,0)+COALESCE(dp.depr,0)+COALESCE(f.fees,0)+COALESCE(b.bad_debt,0)+COALESCE(j.shrink_loss,0)))*100.0/NULLIF(r.net_sales,0),2) AS net_margin_pct
                        FROM master.stores s LEFT JOIN rev r ON r.store_id=s.id LEFT JOIN opex op ON op.store_id=s.id LEFT JOIN depr dp ON dp.store_id=s.id
                        LEFT JOIN fees f ON f.store_id=s.id LEFT JOIN bd b ON b.store_id=s.id LEFT JOIN adj j ON j.store_id=s.id
                        ORDER BY profit_before_income_tax DESC''',(start,end,start,end,start,end))
                    cols=[c.name for c in cur.description]
                    all_pnl=enrich_store_pnl_ebitda([dict(zip(cols,row)) for row in cur.fetchall()])
                    store_pnl=[r for r in all_pnl if r.get('store') == scoped_store] if scoped_store else all_pnl
            except psycopg.Error:
                logging.warning('sales_breakdown store_pnl query failed for %s..%s', start, end)
                store_pnl=[]
                store_pnl_failed=True
        res=json.loads(json.dumps(dict(
            date_from=str(start),date_to=str(end),as_of=stamp.isoformat() if stamp else None,
            read_model='incremental_rollups' if use_rollups else 'source_tables',
            store=scoped_store,
            daily=store_daily,
            stores=stores,channels=channels,products=products,store_pnl=store_pnl,
            store_pnl_error=store_pnl_failed,
        ),default=encode))
        if not store_pnl_failed:
            BREAKDOWN_CACHE.set(cache_key,res)
        return dict(res,cache_hit=False)

    return BREAKDOWN_FLIGHT.do(cache_key,_compute)


def _get_primary_store_map(snapshot_as_of):
    with _PRIMARY_STORE_LOCK:
        if _PRIMARY_STORE_CACHE['as_of'] == snapshot_as_of and _PRIMARY_STORE_CACHE['by_customer'] is not None:
            return _PRIMARY_STORE_CACHE['by_customer']
    with pooled_connection('', dbname='twin', connect_timeout=5) as conn:
        conn.execute('SET TRANSACTION READ ONLY')
        conn.execute('SET LOCAL ROLE retail_dashboard_reader')
        conn.execute("SET LOCAL work_mem='64MB'")
        conn.execute("SET LOCAL statement_timeout='30s'")
        store_names = {
            int(sid): str(sname)
            for sid, sname in conn.execute('SELECT id, name FROM master.stores').fetchall()
        }
        rows = conn.execute(
            '''WITH cnt AS (
                SELECT customer_id, store_id, COUNT(*) AS orders_cnt,
                       ROW_NUMBER() OVER (PARTITION BY customer_id ORDER BY COUNT(*) DESC, store_id ASC) AS rn
                FROM sales.orders
                WHERE customer_id IS NOT NULL
                GROUP BY customer_id, store_id
            )
            SELECT customer_id, store_id FROM cnt WHERE rn = 1'''
        ).fetchall()
    mapping = {int(cid): store_names.get(int(sid), '') for cid, sid in rows}
    with _PRIMARY_STORE_LOCK:
        _PRIMARY_STORE_CACHE['as_of'] = snapshot_as_of
        _PRIMARY_STORE_CACHE['by_customer'] = mapping
    return mapping


def store_customers(store_name):
    """Return customers primarily affiliated with a specific store plus their spend/orders at that store."""
    scoped_store = (store_name or '').strip()
    if not scoped_store:
        raise ValueError('Thiếu tham số store.')
    with LOCK:
        snap = CACHE.get('data') or {}
    if not snap:
        raise RuntimeError('Snapshot chưa sẵn sàng.')
    snapshot_as_of = snap.get('as_of') or ''
    cache_key = f'store_customers|{snapshot_as_of}|{scoped_store}'
    cached = BREAKDOWN_CACHE.get(cache_key)
    if cached is not None:
        return dict(cached, cache_hit=True)

    def _compute():
        primary_map = _get_primary_store_map(snapshot_as_of)
        with pooled_connection('', dbname='twin', connect_timeout=5) as conn:
            conn.execute('SET TRANSACTION READ ONLY')
            conn.execute('SET LOCAL ROLE retail_dashboard_reader')
            conn.execute("SET LOCAL work_mem='64MB'")
            conn.execute("SET LOCAL statement_timeout='30s'")
            sid_row = conn.execute('SELECT id FROM master.stores WHERE name = %s', (scoped_store,)).fetchone()
            if not sid_row:
                raise ValueError(f'Không tìm thấy cửa hàng: {scoped_store}')
            sid = int(sid_row[0])
            inv_rows = conn.execute(
                '''SELECT o.customer_id,
                          COUNT(*) AS store_purchases,
                          COALESCE(SUM(i.net), 0) AS store_net_spend
                   FROM sales.orders o
                   JOIN sales.invoices i ON i.order_id = o.id
                   WHERE o.store_id = %s AND o.customer_id IS NOT NULL
                   GROUP BY o.customer_id''',
                (sid,),
            ).fetchall()
        store_stats = {int(cid): (int(cnt), float(spend or 0)) for cid, cnt, spend in inv_rows}
        visiting_count = len(store_stats)

        scoped_customers = []
        groups = {}
        for row in snap.get('customers') or []:
            cid = int(row.get('id') or 0)
            if primary_map.get(cid) != scoped_store:
                continue
            st_cnt, st_spend = store_stats.get(cid, (0, 0.0))
            enriched = dict(row)
            enriched['store_purchases'] = st_cnt
            enriched['store_net_spend'] = round(st_spend)
            scoped_customers.append(enriched)
            bg = enriched.get('behavior_group') or 'Khác'
            g = groups.setdefault(bg, dict(group=bg, customers=0, net_spend=0.0, purchases=0))
            g['customers'] += 1
            g['net_spend'] += st_spend
            g['purchases'] += st_cnt
        scoped_customers.sort(key=lambda r: float(r.get('store_net_spend') or 0), reverse=True)

        scoped_vip = []
        for row in snap.get('vip_at_risk') or []:
            cid = int(row.get('id') or 0)
            if primary_map.get(cid) != scoped_store:
                continue
            st_cnt, st_spend = store_stats.get(cid, (0, 0.0))
            ev = dict(row)
            ev['store_purchases'] = st_cnt
            ev['store_net_spend'] = round(st_spend)
            scoped_vip.append(ev)

        hot_vip = [r for r in scoped_vip if 25 <= int(r.get('recency_days') or 0) <= 90]
        base_clv = snap.get('clv_summary') or {}
        n_cust = len(scoped_customers)
        clv_summary = {
            'model_family': base_clv.get('model_family') or 'LightGBM-CLV',
            'n_train_subsample': base_clv.get('n_train_subsample') or 0,
            'mean_p_alive_pct': round(sum(float(r.get('p_alive') or 0) for r in scoped_customers) * 100.0 / n_cust, 1) if n_cust else 0.0,
            'predicted_90d_clv_total': round(sum(float(r.get('clv_90d') or 0) for r in scoped_customers)),
            'predicted_90d_orders_total': round(sum(float(r.get('pred_orders_90d') or 0) for r in scoped_customers), 1),
            'vip_at_risk_count': len(scoped_vip),
            'vip_revenue_at_risk': round(sum(float(r.get('revenue_at_risk') or 0) for r in scoped_vip)),
            'hot_vip_at_risk_count': len(hot_vip),
            'hot_vip_revenue_at_risk': round(sum(float(r.get('revenue_at_risk') or 0) for r in hot_vip)),
        }
        res = json.loads(json.dumps({
            'store': scoped_store,
            'as_of': snapshot_as_of,
            'primary_customer_count': n_cust,
            'visiting_customer_count': visiting_count,
            'store_customer_net_spend': round(sum(float(r.get('store_net_spend') or 0) for r in scoped_customers)),
            'customers': scoped_customers,
            'customer_groups': list(groups.values()),
            'vip_at_risk': scoped_vip,
            'clv_summary': clv_summary,
        }, default=encode))
        BREAKDOWN_CACHE.set(cache_key, res)
        return dict(res, cache_hit=False)

    return BREAKDOWN_FLIGHT.do(cache_key, _compute)

class Handler(BaseHTTPRequestHandler):
    def _send_security_headers(self,is_html=False):
        self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('X-Frame-Options','DENY')
        self.send_header('Referrer-Policy','no-referrer')
        if is_html:
            self.send_header(
                'Content-Security-Policy',
                "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; "
                "img-src 'self' data: blob:; connect-src 'self'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'",
            )
        else:
            self.send_header('Content-Security-Policy',"default-src 'none'; frame-ancestors 'none'")
    def send_json(self,obj,status=200):
        body=json.dumps(obj,ensure_ascii=False,default=encode).encode()
        accept_enc=(self.headers.get('Accept-Encoding') or '').lower()
        use_gzip='gzip' in accept_enc and len(body)>=1024
        if use_gzip:
            body=gzip.compress(body,compresslevel=6)
        try:
            self.send_response(status)
            self.send_header('Content-Type','application/json; charset=utf-8')
            self.send_header('Cache-Control','no-store')
            self.send_header('Vary','Accept-Encoding')
            self._send_security_headers(is_html=False)
            if use_gzip:
                self.send_header('Content-Encoding','gzip')
            self.send_header('Content-Length',str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        except (BrokenPipeError,ConnectionAbortedError,ConnectionResetError):
            logging.debug('Client disconnected while receiving response')
    def do_GET(self):
        parsed=urlparse(self.path)
        path=parsed.path
        if path=='/api/status':
            with LOCK:
                data=CACHE['data']
                now=datetime.now()
                try:
                    snapshot_age_seconds=max(0,int((now-datetime.fromisoformat(data['generated_at'])).total_seconds())) if data else None
                except (TypeError,ValueError):
                    snapshot_age_seconds=None
                result=dict(version=data['generated_at'] if data else None,
                    as_of=data['as_of'] if data else None,error=CACHE['error'],
                    refreshing=CACHE['refreshing'],auto_refresh_seconds=60,
                    last_refresh_seconds=CACHE['last_refresh_seconds'],
                    source_as_of=CACHE['source_as_of'],
                    snapshot_age_seconds=snapshot_age_seconds,
                    refresh_started_at=CACHE['refresh_started_at'],
                    last_refresh_at=CACHE['last_refresh_at'],
                    read_model=data.get('read_model') if data else None)
            self.send_json(result);return
        if path=='/api/health':
            with LOCK:
                data=CACHE['data']
                error=CACHE['error']
            self.send_json({
                'status':'ok' if data and not error else 'degraded',
                'as_of':data.get('as_of') if data else None,
                'error':error,
            },200 if data and not error else 503);return
        if path=='/api/sessions':
            self.send_json(
                {'error':'Không cho phép liệt kê chéo danh sách phiên hội thoại để bảo vệ cô lập phiên cục bộ.'},
                403,
            );return
        if path.startswith('/api/sessions/'):
            session_id=path.rsplit('/',1)[-1].strip()
            if not session_id or not re.fullmatch(r'[A-Za-z0-9_.:-]{1,128}',session_id):
                self.send_json({'error':'Session id không hợp lệ.'},400);return
            header_sid=(self.headers.get('X-Session-Id') or '').strip()
            if header_sid!=session_id:
                self.send_json({'error':'Thiếu hoặc sai X-Session-Id để truy cập phiên này.'},403);return
            from .sql_chat import get_session_history
            history=get_session_history(session_id)
            if not history:
                self.send_json({'error':'Session không tồn tại.'},404);return
            self.send_json({
                'id':session_id,
                'created_at':None,
                'updated_at':None,
                'messages':[{
                    'id':f'{session_id}-{index}',
                    'role':'assistant',
                    'content':turn.get('answer',''),
                    'timestamp':turn.get('as_of'),
                    'sessionId':session_id,
                } for index,turn in enumerate(history)],
            });return
        if path=='/api/cache-stats':
            from .sql_chat import cache_stats
            self.send_json(cache_stats());return
        if path=='/api/decisions':
            from .decisions import list_decisions
            try:
                self.send_json(list_decisions())
            except sqlite3.Error:
                logging.exception('Unable to read decision audit ledger')
                self.send_json({'error':'Không đọc được sổ nhật ký quyết định cục bộ.'},500)
            return
        if path=='/api/feedback/learning':
            from .feedback import get_learning_summary
            try:
                self.send_json(get_learning_summary())
            except sqlite3.Error:
                logging.exception('Unable to read feedback learning summary')
                self.send_json({'error':'Không đọc được dữ liệu học phản hồi cục bộ.'},500)
            return
        if path=='/api/sales-breakdown':
            qs=parse_qs(parsed.query)
            date_from=(qs.get('from') or [''])[0].strip()
            date_to=(qs.get('to') or [''])[0].strip()
            store_param=(qs.get('store') or [''])[0].strip() or None
            if not date_from or not date_to:
                self.send_json({'error':'Thiếu tham số from hoặc to (YYYY-MM-DD).'},400);return
            try:
                self.send_json(sales_breakdown(date_from,date_to,store_name=store_param))
            except ValueError as exc:
                self.send_json({'error':str(exc)},400)
            except psycopg.Error:
                logging.exception('Unable to compute sales breakdown')
                self.send_json({'error':'Không truy vấn được chi tiết bán hàng theo khoảng ngày.'},503)
            return
        if path=='/api/store-customers':
            qs=parse_qs(parsed.query)
            store_param=(qs.get('store') or [''])[0].strip()
            if not store_param:
                self.send_json({'error':'Thiếu tham số store.'},400);return
            try:
                self.send_json(store_customers(store_param))
            except ValueError as exc:
                self.send_json({'error':str(exc)},400)
            except RuntimeError as exc:
                self.send_json({'error':str(exc)},503)
            except psycopg.Error:
                logging.exception('Unable to compute store customers')
                self.send_json({'error':'Không truy vấn được khách hàng theo cửa hàng.'},503)
            return
        if path=='/api/briefing':
            with LOCK:data=CACHE['data']
            if not data:
                self.send_json({'error':'Bản tin chưa sẵn sàng; chưa có snapshot dữ liệu hoàn chỉnh.'},503)
                return
            try:
                qs=parse_qs(parsed.query)
                store_param=(qs.get('store') or [''])[0].strip() or None
                role_param=(qs.get('role') or [''])[0].strip() or None
                self.send_json(build_daily_briefing(data,store_name=store_param,role=role_param))
            except (KeyError,TypeError,ValueError):
                logging.exception('Unable to build daily decision-support briefing')
                self.send_json({'error':'Không tạo được bản tin từ snapshot hiện tại.'},503)
            return
        if path=='/api/data':
            with LOCK:
                result=dict(CACHE)
                wire_key=(id(result.get('data')),result.get('error'),result.get('refreshing'),
                          result.get('last_refresh_at'),result.get('source_as_of'),result.get('refresh_started_at'))
            if os.environ.get('RETAIL_SNAPSHOT_PREENCODE','1').strip().lower() not in ('0','false','no','off'):
                with _API_DATA_WIRE_LOCK:
                    if _API_DATA_WIRE_CACHE['key']!=wire_key:
                        raw_bytes=json.dumps(result,ensure_ascii=False,default=encode).encode()
                        gz_bytes=gzip.compress(raw_bytes,compresslevel=6) if len(raw_bytes)>=1024 else None
                        _API_DATA_WIRE_CACHE.update(key=wire_key,raw=raw_bytes,gzip=gz_bytes)
                    raw_bytes=_API_DATA_WIRE_CACHE['raw']
                    gz_bytes=_API_DATA_WIRE_CACHE['gzip']
                accept_enc=(self.headers.get('Accept-Encoding') or '').lower()
                use_gzip=('gzip' in accept_enc) and (gz_bytes is not None)
                body=gz_bytes if use_gzip else raw_bytes
                try:
                    self.send_response(200)
                    self.send_header('Content-Type','application/json; charset=utf-8')
                    self.send_header('Cache-Control','no-store')
                    self.send_header('Vary','Accept-Encoding')
                    self._send_security_headers(is_html=False)
                    if use_gzip:
                        self.send_header('Content-Encoding','gzip')
                    self.send_header('Content-Length',str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                except (BrokenPipeError,ConnectionAbortedError,ConnectionResetError):
                    logging.debug('Client disconnected while receiving pre-encoded /api/data')
                return
            self.send_json(result);return
        if path=='/favicon.ico':
            self.send_response(204);self._send_security_headers(is_html=False);self.send_header('Content-Length','0');self.end_headers();return
        if path=='/api/feedback/examples/export':
            from .feedback import export_verified_examples_jsonl
            try:
                content=export_verified_examples_jsonl()
                self.send_response(200)
                self.send_header('Content-Type','application/x-ndjson; charset=utf-8')
                self.send_header('Content-Disposition','attachment; filename="verified_examples_d2.jsonl"')
                self.send_header('Cache-Control','no-store')
                self._send_security_headers(is_html=False)
                self.send_header('Content-Length',str(len(content)))
                self.end_headers()
                self.wfile.write(content)
            except sqlite3.Error:
                logging.exception('Unable to export verified examples')
                self.send_json({'error':'Không xuất được danh sách ví dụ mẫu.'},500)
            return
        if path=='/api/vn-text2sql/health':
            from .vn_text2sql_bridge import get_service
            try:
                self.send_json(get_service().health())
            except Exception:
                logging.exception('Unable to query VN-Text2SQL health')
                self.send_json({'error':'Không kiểm tra được trạng thái VN-Text2SQL.'},503)
            return
        if path=='/api/vn-text2sql/schema':
            from .vn_text2sql_bridge import get_service
            try:
                self.send_json(get_service().schema())
            except Exception:
                logging.exception('Unable to read VN-Text2SQL schema')
                self.send_json({'error':'Không tải được lược đồ VN-Text2SQL.'},500)
            return
        if path=='/api/vn-text2sql/schema/join-path':
            from .vn_text2sql_bridge import get_service
            qs=parse_qs(parsed.query)
            src=(qs.get('src') or [''])[0].strip()
            dst=(qs.get('dst') or [''])[0].strip()
            if not src or not dst:
                self.send_json({'error':'Thiếu tham số src hoặc dst.'},400);return
            try:
                self.send_json(get_service().join_path(src,dst))
            except LookupError as exc:
                self.send_json({'error':str(exc)},404)
            except Exception:
                logging.exception('Unable to compute VN-Text2SQL join path')
                self.send_json({'error':'Không tìm được đường nối FK.'},500)
            return
        if path=='/api/vn-text2sql/history':
            from .vn_text2sql_bridge import get_service
            qs=parse_qs(parsed.query)
            raw_lim=(qs.get('limit') or ['40'])[0]
            try:
                lim=max(1,min(200,int(raw_lim)))
                self.send_json(get_service().history(limit=lim))
            except ValueError:
                self.send_json({'error':'Tham số limit không hợp lệ.'},400)
            except Exception:
                logging.exception('Unable to read VN-Text2SQL query history')
                self.send_json({'error':'Không tải được lịch sử truy vấn VN-Text2SQL.'},500)
            return
        if path=='/api/vn-text2sql/eval/summary':
            from .vn_text2sql_bridge import get_service
            try:
                self.send_json(get_service().eval_summary())
            except Exception:
                logging.exception('Unable to read VN-Text2SQL evaluation summary')
                self.send_json({'error':'Không tải được báo cáo đánh giá VN-Text2SQL.'},500)
            return
        if path in ('/text2sql','/text2sql/'):
            from .vn_text2sql_bridge import render_studio_html
            try:
                content=render_studio_html()
                self.send_response(200);self.send_header('Content-Type','text/html; charset=utf-8');self.send_header('Cache-Control','no-store');self._send_security_headers(is_html=True);self.send_header('Content-Length',str(len(content)));self.end_headers();self.wfile.write(content)
            except FileNotFoundError:
                self.send_json({'error':'Không tìm thấy giao diện VN-Text2SQL.'},404)
            return
        if path.startswith('/text2sql/static/'):
            from .vn_text2sql_bridge import read_studio_asset
            asset_name=path.rsplit('/',1)[-1]
            asset=read_studio_asset(asset_name)
            if asset is None:
                self.send_json({'error':'Not found'},404);return
            content,ctype=asset
            self.send_response(200);self.send_header('Content-Type',ctype);self.send_header('Cache-Control','no-store');self._send_security_headers(is_html=False);self.send_header('Content-Length',str(len(content)));self.end_headers();self.wfile.write(content);return
        if path=='/chat.html':
            self.send_response(302);self.send_header('Location','/chat');self._send_security_headers(is_html=False);self.send_header('Content-Length','0');self.end_headers();return
        if path in ('/','/chat','/app.js','/style.css','/query-chart.js','/unified-text2sql.js','/unified-text2sql.css'):
            filename={'/':'index.html','/chat':'chat.html','/app.js':'app.js','/style.css':'style.css','/query-chart.js':'query-chart.js','/unified-text2sql.js':'unified-text2sql.js','/unified-text2sql.css':'unified-text2sql.css'}[path]
            content=(ROOT/'src/retail_app/static'/filename).read_bytes()
            self.send_response(200);self.send_header('Content-Type',{'/':'text/html; charset=utf-8','/chat':'text/html; charset=utf-8','/app.js':'text/javascript; charset=utf-8','/query-chart.js':'text/javascript; charset=utf-8','/unified-text2sql.js':'text/javascript; charset=utf-8','/style.css':'text/css; charset=utf-8','/unified-text2sql.css':'text/css; charset=utf-8'}[path]);self.send_header('Cache-Control','no-store');self._send_security_headers(is_html=path in ('/','/chat'));self.send_header('Content-Length',str(len(content)));self.end_headers();self.wfile.write(content);return
        self.send_json({'error':'Not found'},404)
    def do_OPTIONS(self):
        self.send_response(204);self.send_header('Content-Length','0');self.end_headers()
    def do_PUT(self):
        self.send_json({'error':'Method not allowed'},405)
    def _origin_allowed(self):
        origin=self.headers.get('Origin')
        if origin in (None,'http://127.0.0.1:8765','http://localhost:8765'):
            return True
        extra={o.strip().rstrip('/') for o in os.environ.get('RETAIL_ALLOWED_ORIGINS','').split(',') if o.strip()}
        if origin.rstrip('/') in extra:
            return True
        if os.environ.get('RETAIL_ALLOW_TUNNEL_SAME_ORIGIN','').strip().lower() in ('1','true','yes'):
            req_host=(self.headers.get('X-Forwarded-Host') or self.headers.get('Host') or '').split(',')[0].strip().lower()
            tunnel_suffixes=('.trycloudflare.com','.lhr.life','.localhost.run','.serveo.net','.serveousercontent.com','.ngrok-free.app','.ngrok-free.dev')
            if any(req_host.endswith(suf) for suf in tunnel_suffixes) and origin.rstrip('/').lower()==f'https://{req_host}':
                return True
        return False
    def do_DELETE(self):
        if not self._origin_allowed():
            self.send_json({'error':'Origin denied'},403);return
        parsed=urlparse(self.path)
        path=parsed.path
        if path.startswith('/api/sessions/'):
            session_id=path.rsplit('/',1)[-1].strip()
            if not session_id or not re.fullmatch(r'[A-Za-z0-9_.:-]{1,128}',session_id):
                self.send_json({'error':'Session id không hợp lệ.'},400);return
            header_sid=(self.headers.get('X-Session-Id') or '').strip()
            if header_sid!=session_id:
                self.send_json({'error':'Thiếu hoặc sai X-Session-Id để xóa phiên này.'},403);return
            from .sql_chat import clear_session
            clear_session(session_id)
            self.send_json({'ok':True});return
        self.send_json({'error':'Method not allowed'},405)
    def do_PATCH(self):
        self.send_json({'error':'Method not allowed'},405)
    def do_POST(self):
        # Local interface only; reject requests from foreign browser origins (same-origin Cloudflare tunnel allowed only when explicitly enabled).
        if not self._origin_allowed():
            self.send_json({'error':'Origin denied'},403);return
        try:size=int(self.headers.get('Content-Length','0'))
        except ValueError:self.send_json({'error':'Content-Length không hợp lệ.'},400);return
        if size<0:self.send_json({'error':'Content-Length không hợp lệ.'},400);return
        if size>8192:self.send_json({'error':'Request too large'},413);return
        if self.path=='/api/refresh':
            started=request_refresh()
            self.send_json({'accepted':started,'refreshing':True,
                            'message':'Đã bắt đầu làm mới.' if started else 'Một lượt làm mới đang chạy.'})
            return
        if self.path=='/api/decisions':
            content_type=self.headers.get('Content-Type','').split(';',1)[0].strip().lower()
            if content_type!='application/json':
                self.send_json({'error':'Content-Type phải là application/json.'},415);return
            try:
                if size<1:raise ValueError('Kích thước request không hợp lệ.')
                payload=json.loads(self.rfile.read(size).decode('utf-8'))
                from .decisions import record_decision
                entry=record_decision(payload)
                self.send_json({'ok':True,'decision':entry},200 if entry.get('already_approved') else 201)
            except (ValueError,TypeError,UnicodeDecodeError,json.JSONDecodeError) as exc:
                self.send_json({'error':str(exc)},400)
            except sqlite3.Error:
                logging.exception('Unable to write decision audit ledger')
                self.send_json({'error':'Không lưu được quyết định vào sổ kiểm toán cục bộ.'},500)
            return
        if self.path=='/api/decisions/manage':
            content_type=self.headers.get('Content-Type','').split(';',1)[0].strip().lower()
            if content_type!='application/json':
                self.send_json({'error':'Content-Type phải là application/json.'},415);return
            try:
                if size<1:raise ValueError('Kích thước request không hợp lệ.')
                payload=json.loads(self.rfile.read(size).decode('utf-8'))
                from .decisions import manage_decision
                out=manage_decision(payload)
                self.send_json(out,200)
            except (ValueError,TypeError,UnicodeDecodeError,json.JSONDecodeError) as exc:
                self.send_json({'error':str(exc)},400)
            except sqlite3.Error:
                logging.exception('Unable to manage decision audit ledger')
                self.send_json({'error':'Không cập nhật được sổ kiểm toán cục bộ.'},500)
            return
        if self.path=='/api/decisions/simulate-execution':
            content_type=self.headers.get('Content-Type','').split(';',1)[0].strip().lower()
            if content_type!='application/json':
                self.send_json({'error':'Content-Type phải là application/json.'},415);return
            try:
                if size<1:raise ValueError('Kích thước request không hợp lệ.')
                payload=json.loads(self.rfile.read(size).decode('utf-8'))
                if not isinstance(payload,dict):
                    raise ValueError('Yêu cầu mô phỏng thực thi phải là đối tượng JSON.')
                dtype=str(payload.get('decision_type') or '').strip()
                scope_target=str(payload.get('scope_target') or '').strip()
                decision_uid=str(payload.get('decision_uid') or '').strip()
                late_days=max(0,min(14,int(payload.get('late_days') or 0)))
                run_full=bool(payload.get('run_full_checks',False))
                snap=CACHE.get('data') or {}
                rep=((snap.get('forecast') or {}).get('replenishment') or [])
                if not rep:
                    self.send_json({'error':'Chưa có bản chụp đề xuất đặt hàng trên máy chủ.'},503);return
                from .closed_loop_sim import simulate_decision_execution
                from .decisions import record_execution_audit
                res=simulate_decision_execution(
                    dtype,rep,scope_target=scope_target,late_days=late_days,
                    run_full_checks=run_full,decision_id=decision_uid or None,
                )
                record_execution_audit(res,decision_uid=decision_uid)
                self.send_json(res,200)
            except (ValueError,TypeError,UnicodeDecodeError,json.JSONDecodeError) as exc:
                self.send_json({'error':str(exc)},400)
            except (psycopg.Error,sqlite3.Error):
                logging.exception('Unable to run closed-loop execution simulation')
                self.send_json({'error':'Không thực thi được mô phỏng ghi sổ trên PostgreSQL.'},500)
            return
        if self.path=='/api/feedback':
            content_type=self.headers.get('Content-Type','').split(';',1)[0].strip().lower()
            if content_type!='application/json':
                self.send_json({'error':'Content-Type phải là application/json.'},415);return
            try:
                if size<1:raise ValueError('Kích thước request không hợp lệ.')
                payload=json.loads(self.rfile.read(size).decode('utf-8'))
                from .feedback import submit_feedback
                submit_feedback(payload)
                self.send_json({'ok':True},201)
            except (ValueError,TypeError,UnicodeDecodeError,json.JSONDecodeError) as exc:
                self.send_json({'error':str(exc)},400)
            except sqlite3.Error:
                logging.exception('Unable to persist local chat feedback')
                self.send_json({'error':'Không lưu được phản hồi trên máy này.'},500)
            return
        if self.path=='/api/feedback/signal':
            content_type=self.headers.get('Content-Type','').split(';',1)[0].strip().lower()
            if content_type!='application/json':
                self.send_json({'error':'Content-Type phải là application/json.'},415);return
            try:
                if size<1:raise ValueError('Kích thước request không hợp lệ.')
                payload=json.loads(self.rfile.read(size).decode('utf-8'))
                if not isinstance(payload,dict):raise ValueError('Payload không hợp lệ.')
                from .feedback import record_intent_signal
                record_intent_signal(payload.get('intent_key',''),payload.get('rating',''))
                self.send_json({'ok':True},201)
            except (ValueError,TypeError,UnicodeDecodeError,json.JSONDecodeError) as exc:
                self.send_json({'error':str(exc)},400)
            except sqlite3.Error:
                logging.exception('Unable to record intent feedback signal')
                self.send_json({'error':'Không ghi nhận được tín hiệu phản hồi.'},500)
            return
        if self.path=='/api/feedback/synonyms':
            content_type=self.headers.get('Content-Type','').split(';',1)[0].strip().lower()
            if content_type!='application/json':
                self.send_json({'error':'Content-Type phải là application/json.'},415);return
            try:
                if size<1:raise ValueError('Kích thước request không hợp lệ.')
                payload=json.loads(self.rfile.read(size).decode('utf-8'))
                if not isinstance(payload,dict):raise ValueError('Payload không hợp lệ.')
                from .feedback import add_synonym_rule,delete_synonym_rule,toggle_synonym_rule
                from .sql_chat import QUERY_CACHE
                action=payload.get('action','add')
                if action=='add':
                    rule=add_synonym_rule(
                        payload.get('source_phrase',''),
                        payload.get('target_phrase',''),
                        source_feedback_id=payload.get('source_feedback_id') or None,
                    )
                    QUERY_CACHE.invalidate()
                    self.send_json({'ok':True,'rule':rule},201)
                elif action=='toggle':
                    toggle_synonym_rule(payload.get('rule_id',''),payload.get('enabled'))
                    QUERY_CACHE.invalidate()
                    self.send_json({'ok':True})
                elif action=='delete':
                    delete_synonym_rule(payload.get('rule_id',''))
                    QUERY_CACHE.invalidate()
                    self.send_json({'ok':True})
                else:
                    raise ValueError('action phải là add, toggle hoặc delete.')
            except (ValueError,TypeError,UnicodeDecodeError,json.JSONDecodeError) as exc:
                self.send_json({'error':str(exc)},400)
            except sqlite3.Error:
                logging.exception('Unable to manage learned synonym rules')
                self.send_json({'error':'Không cập nhật được quy tắc học từ phản hồi.'},500)
            return
        if self.path=='/api/feedback/review':
            content_type=self.headers.get('Content-Type','').split(';',1)[0].strip().lower()
            if content_type!='application/json':
                self.send_json({'error':'Content-Type phải là application/json.'},415);return
            try:
                if size<1:raise ValueError('Kích thước request không hợp lệ.')
                payload=json.loads(self.rfile.read(size).decode('utf-8'))
                if not isinstance(payload,dict):raise ValueError('Payload không hợp lệ.')
                from .feedback import mark_feedback_reviewed
                mark_feedback_reviewed(payload.get('feedback_id',''))
                self.send_json({'ok':True})
            except (ValueError,TypeError,UnicodeDecodeError,json.JSONDecodeError) as exc:
                self.send_json({'error':str(exc)},400)
            except sqlite3.Error:
                logging.exception('Unable to mark feedback reviewed')
                self.send_json({'error':'Không cập nhật được trạng thái phản hồi.'},500)
            return
        if self.path=='/api/feedback/examples':
            content_type=self.headers.get('Content-Type','').split(';',1)[0].strip().lower()
            if content_type!='application/json':
                self.send_json({'error':'Content-Type phải là application/json.'},415);return
            try:
                if size<1:raise ValueError('Kích thước request không hợp lệ.')
                payload=json.loads(self.rfile.read(size).decode('utf-8'))
                if not isinstance(payload,dict):raise ValueError('Payload không hợp lệ.')
                from .feedback import add_verified_example,delete_verified_example,toggle_verified_example
                from .vn_text2sql_bridge import get_service
                action=payload.get('action','add')
                if action=='add':
                    ex=add_verified_example(
                        payload.get('question_vi',''),
                        payload.get('sql_text',''),
                        note=payload.get('note',''),
                        source_feedback_id=payload.get('source_feedback_id') or None,
                        catalog=get_service().catalog,
                    )
                    self.send_json({'ok':True,'example':ex},201)
                elif action=='toggle':
                    toggle_verified_example(payload.get('example_id',''),payload.get('enabled'))
                    self.send_json({'ok':True})
                elif action=='delete':
                    delete_verified_example(payload.get('example_id',''))
                    self.send_json({'ok':True})
                else:
                    raise ValueError('action phải là add, toggle hoặc delete.')
            except (ValueError,TypeError,UnicodeDecodeError,json.JSONDecodeError) as exc:
                self.send_json({'error':str(exc)},400)
            except sqlite3.Error:
                logging.exception('Unable to manage verified few-shot examples')
                self.send_json({'error':'Không cập nhật được ví dụ mẫu đã xác thực.'},500)
            return
        if self.path=='/api/prepare':
            content_type=self.headers.get('Content-Type','').split(';',1)[0].strip().lower()
            if content_type!='application/json':
                self.send_json({'error':'Content-Type phải là application/json.'},415);return
            try:
                if size<1:raise ValueError('Kích thước request không hợp lệ.')
                raw_bytes=self.rfile.read(size)
                question=parse_question_payload(raw_bytes)
                payload=json.loads(raw_bytes.decode('utf-8'))
                raw_sid=payload.get('session_id')
                if raw_sid is None or raw_sid=='':
                    session_id=None
                elif isinstance(raw_sid,str) and re.fullmatch(r'[A-Za-z0-9_.:-]{1,128}',raw_sid.strip()):
                    session_id=raw_sid.strip()
                else:
                    raise ValueError('session_id không hợp lệ.')
                with LOCK:data=CACHE['data']
                self.send_json(prepare_answer(question,data,session_id=session_id))
            except (ValueError,TypeError):self.send_json({'error':'Yêu cầu câu hỏi không hợp lệ.'},400)
            return
        if self.path=='/api/session/reset':
            from .sql_chat import clear_session
            try:
                raw_bytes=self.rfile.read(size) if size>0 else b'{}'
                payload=json.loads(raw_bytes.decode('utf-8'))
                if not isinstance(payload,dict):raise ValueError('Payload không hợp lệ.')
                raw_sid=payload.get('session_id')
                if raw_sid is not None and raw_sid!='':
                    if not isinstance(raw_sid,str) or not re.fullmatch(r'[A-Za-z0-9_.:-]{1,128}',raw_sid.strip()):
                        raise ValueError('session_id không hợp lệ.')
                    clear_session(raw_sid.strip())
                self.send_json({'ok':True})
            except (ValueError,UnicodeDecodeError,json.JSONDecodeError):
                self.send_json({'error':'Yêu cầu không hợp lệ.'},400)
            return
        if self.path=='/api/execute':
            content_type=self.headers.get('Content-Type','').split(';',1)[0].strip().lower()
            if content_type!='application/json':
                self.send_json({'error':'Content-Type phải là application/json.'},415);return
            try:
                if size<1:raise ValueError('Kích thước request không hợp lệ.')
                payload=json.loads(self.rfile.read(size).decode('utf-8'))
                if not isinstance(payload,dict) or not isinstance(payload.get('plan_id'),str):
                    raise ValueError('plan_id không hợp lệ.')
                with LOCK:data=CACHE['data']
                self.send_json(execute_answer(payload['plan_id'],data))
            except (ValueError,TypeError,UnicodeDecodeError,json.JSONDecodeError):
                self.send_json({'error':'Yêu cầu xác nhận không hợp lệ.'},400)
            return
        if self.path=='/api/ask':
            content_type=self.headers.get('Content-Type','').split(';',1)[0].strip().lower()
            if content_type!='application/json':
                self.send_json({'error':'Content-Type phải là application/json.'},415);return
            try:
                if size<1:raise ValueError('Kích thước request không hợp lệ.')
                raw_bytes=self.rfile.read(size)
                question=parse_question_payload(raw_bytes)
                payload=json.loads(raw_bytes.decode('utf-8'))
                raw_sid=payload.get('session_id')
                if raw_sid is None or raw_sid=='':
                    session_id=None
                elif isinstance(raw_sid,str) and re.fullmatch(r'[A-Za-z0-9_.:-]{1,128}',raw_sid.strip()):
                    session_id=raw_sid.strip()
                else:
                    raise ValueError('session_id không hợp lệ.')
                with LOCK:data=CACHE['data']
                # SQL chatbot reads an independent snapshot, even while dashboard is loading.
                self.send_json(answer(question,data,session_id=session_id) if session_id else answer(question,data))
            except (ValueError,TypeError):self.send_json({'error':'Yêu cầu câu hỏi không hợp lệ.'},400)
            return
        if self.path=='/api/vn-text2sql/chat':
            content_type=self.headers.get('Content-Type','').split(';',1)[0].strip().lower()
            if content_type!='application/json':
                self.send_json({'error':'Content-Type phải là application/json.'},415);return
            try:
                if size<1:raise ValueError('Kích thước request không hợp lệ.')
                payload=json.loads(self.rfile.read(size).decode('utf-8'))
                from .vn_text2sql_bridge import handle_chat_payload
                with LOCK:snap=CACHE['data']
                self.send_json(handle_chat_payload(payload,snapshot_data=snap))
            except (ValueError,TypeError,UnicodeDecodeError,json.JSONDecodeError) as exc:
                self.send_json({'error':str(exc)},400)
            except Exception:
                logging.exception('Unable to execute VN-Text2SQL chat')
                self.send_json({'error':'Không xử lý được câu hỏi VN-Text2SQL.'},500)
            return
        if self.path=='/api/vn-text2sql/prepare':
            content_type=self.headers.get('Content-Type','').split(';',1)[0].strip().lower()
            if content_type!='application/json':
                self.send_json({'error':'Content-Type phải là application/json.'},415);return
            try:
                if size<1:raise ValueError('Kích thước request không hợp lệ.')
                payload=json.loads(self.rfile.read(size).decode('utf-8'))
                from .vn_text2sql_bridge import handle_prepare_payload
                with LOCK:snap=CACHE['data']
                self.send_json(handle_prepare_payload(payload,snapshot_data=snap))
            except (ValueError,TypeError,UnicodeDecodeError,json.JSONDecodeError) as exc:
                self.send_json({'error':str(exc)},400)
            except Exception:
                logging.exception('Unable to prepare VN-Text2SQL plan')
                self.send_json({'error':'Không phân tích được câu hỏi VN-Text2SQL.'},500)
            return
        if self.path=='/api/vn-text2sql/execute':
            content_type=self.headers.get('Content-Type','').split(';',1)[0].strip().lower()
            if content_type!='application/json':
                self.send_json({'error':'Content-Type phải là application/json.'},415);return
            try:
                if size<1:raise ValueError('Kích thước request không hợp lệ.')
                payload=json.loads(self.rfile.read(size).decode('utf-8'))
                from .vn_text2sql_bridge import handle_execute_payload
                self.send_json(handle_execute_payload(payload))
            except (ValueError,TypeError,UnicodeDecodeError,json.JSONDecodeError) as exc:
                self.send_json({'error':str(exc)},400)
            except Exception:
                logging.exception('Unable to execute confirmed VN-Text2SQL plan')
                self.send_json({'error':'Không thực thi được truy vấn VN-Text2SQL đã xác nhận.'},500)
            return
        if self.path=='/api/vn-text2sql/session/reset':
            try:
                raw_bytes=self.rfile.read(size) if size>0 else b'{}'
                payload=json.loads(raw_bytes.decode('utf-8'))
                from .vn_text2sql_bridge import handle_reset_session_payload
                self.send_json(handle_reset_session_payload(payload))
            except (ValueError,TypeError,UnicodeDecodeError,json.JSONDecodeError) as exc:
                self.send_json({'error':str(exc)},400)
            return
        if self.path=='/api/vn-text2sql/sql/run':
            content_type=self.headers.get('Content-Type','').split(';',1)[0].strip().lower()
            if content_type!='application/json':
                self.send_json({'error':'Content-Type phải là application/json.'},415);return
            try:
                if size<1:raise ValueError('Kích thước request không hợp lệ.')
                payload=json.loads(self.rfile.read(size).decode('utf-8'))
                from .vn_text2sql_bridge import handle_sql_run_payload
                self.send_json(handle_sql_run_payload(payload))
            except (ValueError,TypeError,UnicodeDecodeError,json.JSONDecodeError) as exc:
                self.send_json({'error':str(exc)},400)
            except Exception:
                logging.exception('Unable to execute VN-Text2SQL SQL viewer query')
                self.send_json({'error':'Không thực thi được câu lệnh SQL.'},500)
            return
        self.send_json({'error':'Not found'},404)

class HighBacklogHTTPServer(ThreadingHTTPServer):
    request_queue_size=128
    daemon_threads=True

def main():
    port=int(os.environ.get('RETAIL_PORT','8765'))
    logging.basicConfig(filename=ROOT/'.venv/analytics.log',level=logging.INFO)
    server=HighBacklogHTTPServer(('127.0.0.1',port),Handler)
    def _boot_bg():
        restore_snapshot()
        auto_refresh()
    threading.Thread(target=_boot_bg,daemon=True).start()
    print(f'Analytics: http://127.0.0.1:{port}',flush=True)
    server.serve_forever()


if __name__=='__main__':
    main()
