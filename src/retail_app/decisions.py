"""Closed-loop executive decision audit ledger stored in local SQLite."""
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
import re
import sqlite3
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[2]
DECISION_DB = ROOT / '.venv' / 'decision_ledger.sqlite3'
ICT_TZ = timezone(timedelta(hours=7))
RETENTION_DAYS = 180
MAX_NOTE_CHARS = 300
MAX_SCOPE_CHARS = 120

DECISION_TYPES = {
    'po_urgent': 'Duyệt PO Khẩn cấp (≤ 7 ngày)',
    'po_supplier': 'Duyệt Trọn gói PO theo Nhà cung cấp',
    'expiry_transfer': 'Lệnh Luân chuyển & Xả hàng cận hạn',
    'vip_rescue': 'Chiến dịch Giữ chân Khách VIP Nóng',
}

DECISION_IMPACT = {
    'po_urgent': ('outflow', 'Chi mua hàng (PO)'),
    'po_supplier': ('outflow', 'Chi mua hàng (PO trọn gói)'),
    'expiry_transfer': ('protected', 'Thu hồi vốn cận hạn'),
    'vip_rescue': ('protected', 'Bảo vệ DT khách VIP (90N)'),
}

ACTOR_ROLES = {
    'owner': 'Chủ doanh nghiệp',
    'finance': 'CFO / Kế toán trưởng',
    'ops': 'Quản lý kho & Cung ứng',
    'store_mgr': 'Cửa hàng trưởng',
    'growth': 'Trưởng bộ phận Tăng trưởng',
}

DECISION_STATUSES = {
    'approved': 'Đã phê duyệt thực thi',
    'deferred': 'Tạm hoãn — Cần kiểm tra lại',
    'superseded': 'Đã gộp vào PO Trọn gói NCC',
    'revoked': 'Đã thu hồi phê duyệt',
}


def _fmt_ict(iso_str):
    if not iso_str:
        return '—'
    try:
        dt = datetime.fromisoformat(str(iso_str))
        if dt.tzinfo is not None:
            dt = dt.astimezone(ICT_TZ)
        return f'{dt:%d/%m/%Y %H:%M} ICT'
    except ValueError:
        return str(iso_str)[:16]


def _normalize_scope(scope):
    text = str(scope or 'Toàn chuỗi (10 CH)').strip()
    text = re.sub(r'^Toàn chuỗi\s*\((\d+)\s*cửa hàng\)$', r'Toàn chuỗi (\1 CH)', text, flags=re.IGNORECASE)
    return text


def _checkpoint_key(as_of):
    if not as_of:
        return ''
    return str(as_of).strip()[:16]


def _connect(db_path=None):
    path = Path(db_path or DECISION_DB)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), timeout=5)
    conn.row_factory = sqlite3.Row
    conn.execute('PRAGMA busy_timeout=5000')
    conn.execute(
        '''CREATE TABLE IF NOT EXISTS decision_audit_log (
            decision_id TEXT PRIMARY KEY,
            created_at TEXT NOT NULL,
            as_of TEXT NOT NULL DEFAULT '',
            decision_type TEXT NOT NULL,
            scope_target TEXT NOT NULL,
            actor_role TEXT NOT NULL,
            status TEXT NOT NULL,
            estimated_amount INTEGER NOT NULL DEFAULT 0,
            item_count INTEGER NOT NULL DEFAULT 0,
            note TEXT NOT NULL DEFAULT ''
        )'''
    )
    conn.execute(
        '''CREATE TABLE IF NOT EXISTS decision_execution_log (
            execution_id TEXT PRIMARY KEY,
            decision_uid TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            decision_type TEXT NOT NULL,
            scope_target TEXT NOT NULL,
            po_count INTEGER NOT NULL DEFAULT 0,
            gr_count INTEGER NOT NULL DEFAULT 0,
            lot_count INTEGER NOT NULL DEFAULT 0,
            total_units INTEGER NOT NULL DEFAULT 0,
            net_amount INTEGER NOT NULL DEFAULT 0,
            tax_amount INTEGER NOT NULL DEFAULT 0,
            gross_amount INTEGER NOT NULL DEFAULT 0,
            checks_passed INTEGER NOT NULL DEFAULT 0,
            checks_total INTEGER NOT NULL DEFAULT 0,
            debit_equals_credit INTEGER NOT NULL DEFAULT 0,
            fill_rate_before REAL NOT NULL DEFAULT 0.0,
            fill_rate_after REAL NOT NULL DEFAULT 0.0,
            cover_days_before REAL NOT NULL DEFAULT 0.0,
            cover_days_after REAL NOT NULL DEFAULT 0.0,
            spoilage_rate_after REAL NOT NULL DEFAULT 0.0,
            sandbox_rolled_back INTEGER NOT NULL DEFAULT 1
        )'''
    )
    return conn


def validate_decision_payload(payload):
    if not isinstance(payload, dict):
        raise ValueError('Dữ liệu quyết định phải là đối tượng JSON.')
    allowed_keys = {
        'decision_type', 'scope_target', 'actor_role', 'status',
        'estimated_amount', 'item_count', 'as_of', 'note',
    }
    if set(payload) - allowed_keys:
        raise ValueError('Có trường không được phép trong yêu cầu phê duyệt.')

    dtype = str(payload.get('decision_type') or '').strip()
    if dtype not in DECISION_TYPES:
        raise ValueError('Loại quyết định không hợp lệ.')

    actor = str(payload.get('actor_role') or 'owner').strip()
    if actor not in ACTOR_ROLES:
        actor = 'owner'

    status = str(payload.get('status') or 'approved').strip()
    if status not in ('approved', 'deferred'):
        raise ValueError('Trạng thái quyết định không hợp lệ.')

    scope = _normalize_scope(payload.get('scope_target') or 'Toàn chuỗi (10 CH)')
    if not scope or len(scope) > MAX_SCOPE_CHARS:
        raise ValueError('Phạm vi áp dụng không hợp lệ.')

    try:
        amount = int(round(float(payload.get('estimated_amount') or 0)))
        count = int(round(float(payload.get('item_count') or 0)))
    except (TypeError, ValueError) as exc:
        raise ValueError('Giá trị tài chính hoặc số dòng không hợp lệ.') from exc
    if amount < 0 or count < 0:
        raise ValueError('Giá trị tài chính và số lượng không được âm.')

    as_of = str(payload.get('as_of') or '').strip()[:64]
    note = str(payload.get('note') or '').strip()
    if len(note) > MAX_NOTE_CHARS:
        raise ValueError(f'Ghi chú không vượt quá {MAX_NOTE_CHARS} ký tự.')

    return {
        'decision_type': dtype,
        'scope_target': scope,
        'actor_role': actor,
        'status': status,
        'estimated_amount': amount,
        'item_count': count,
        'as_of': as_of,
        'note': note,
    }


def _serialize_row(row, already_approved=False, superseded_count=0):
    d = dict(row)
    dtype = d['decision_type']
    impact_group, impact_label = DECISION_IMPACT.get(dtype, ('outflow', 'Giá trị ước tính'))
    full_id = str(d['decision_id'])
    out = {
        'decision_uid': full_id,
        'decision_id': full_id[:8].upper(),
        'created_at': d['created_at'],
        'created_at_display': _fmt_ict(d['created_at']),
        'as_of': d.get('as_of') or '',
        'as_of_key': _checkpoint_key(d.get('as_of')),
        'as_of_display': _fmt_ict(d['as_of']) if d.get('as_of') else '—',
        'decision_type': dtype,
        'decision_type_label': DECISION_TYPES.get(dtype, dtype),
        'impact_group': impact_group,
        'impact_label': impact_label,
        'scope_target': _normalize_scope(d['scope_target']),
        'actor_role': d['actor_role'],
        'actor_label': ACTOR_ROLES.get(d['actor_role'], d['actor_role']),
        'status': d['status'],
        'status_label': DECISION_STATUSES.get(d['status'], d['status']),
        'estimated_amount': int(d['estimated_amount'] or 0),
        'item_count': int(d['item_count'] or 0),
        'note': d.get('note') or '—',
    }
    if already_approved:
        out['already_approved'] = True
    if superseded_count > 0:
        out['superseded_count'] = superseded_count
    return out


def record_decision(payload, db_path=None):
    clean = validate_decision_payload(payload)
    now = datetime.now(timezone.utc)
    cutoff = (now - timedelta(days=RETENTION_DAYS)).isoformat()
    ckpt_key = _checkpoint_key(clean['as_of'])

    with closing(_connect(db_path)) as conn:
        conn.execute('DELETE FROM decision_audit_log WHERE created_at < ?', (cutoff,))

        # Enforce idempotency for active approvals at the same (checkpoint, type, scope)
        if clean['status'] == 'approved':
            # If full-chain consolidated supplier PO is already approved for this checkpoint,
            # block duplicate urgent-PO cash commitment on full-chain scope
            if clean['decision_type'] == 'po_urgent' and clean['scope_target'].startswith('Toàn chuỗi'):
                sup_existing = conn.execute(
                    '''SELECT * FROM decision_audit_log
                       WHERE decision_type = 'po_supplier' AND status = 'approved'
                         AND substr(as_of, 1, 16) = ?
                       ORDER BY created_at DESC LIMIT 1''',
                    (ckpt_key,),
                ).fetchone()
                if sup_existing is not None:
                    conn.commit()
                    return _serialize_row(sup_existing, already_approved=True)

            existing = conn.execute(
                '''SELECT * FROM decision_audit_log
                   WHERE decision_type = ? AND status = 'approved'
                     AND substr(as_of, 1, 16) = ?
                     AND (scope_target = ? OR (? LIKE 'Toàn chuỗi%' AND scope_target LIKE 'Toàn chuỗi%'))
                   ORDER BY created_at DESC LIMIT 1''',
                (clean['decision_type'], ckpt_key, clean['scope_target'], clean['scope_target']),
            ).fetchone()
            if existing is not None:
                if clean['note'] and clean['note'] != existing['note']:
                    conn.execute(
                        '''UPDATE decision_audit_log
                           SET note = ?, actor_role = ?, estimated_amount = ?, item_count = ?, scope_target = ?
                           WHERE decision_id = ?''',
                        (
                            clean['note'],
                            clean['actor_role'],
                            clean['estimated_amount'],
                            clean['item_count'],
                            clean['scope_target'],
                            existing['decision_id'],
                        ),
                    )
                    conn.commit()
                    refreshed = conn.execute(
                        'SELECT * FROM decision_audit_log WHERE decision_id = ?',
                        (existing['decision_id'],),
                    ).fetchone()
                    return _serialize_row(refreshed, already_approved=True)
                conn.commit()
                return _serialize_row(existing, already_approved=True)

        superseded_cnt = 0
        if clean['decision_type'] == 'po_supplier' and clean['status'] == 'approved':
            # Full consolidated PO across 10 suppliers encompasses urgent PO lines -> supersede standalone po_urgent
            cur = conn.execute(
                '''UPDATE decision_audit_log
                   SET status = 'superseded'
                   WHERE decision_type = 'po_urgent' AND status = 'approved'
                     AND substr(as_of, 1, 16) = ?''',
                (ckpt_key,),
            )
            superseded_cnt = int(cur.rowcount or 0)

        decision_id = uuid4().hex
        conn.execute(
            '''INSERT INTO decision_audit_log (
                decision_id, created_at, as_of, decision_type, scope_target,
                actor_role, status, estimated_amount, item_count, note
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)''',
            (
                decision_id,
                now.isoformat(),
                clean['as_of'],
                clean['decision_type'],
                clean['scope_target'],
                clean['actor_role'],
                clean['status'],
                clean['estimated_amount'],
                clean['item_count'],
                clean['note'],
            ),
        )
        conn.commit()
        row = conn.execute(
            'SELECT * FROM decision_audit_log WHERE decision_id = ?',
            (decision_id,),
        ).fetchone()
    return _serialize_row(row, already_approved=False, superseded_count=superseded_cnt)


def manage_decision(payload, db_path=None):
    """Revoke a specific decision (immutable status transition) or clean inactive/test records."""
    if not isinstance(payload, dict):
        raise ValueError('Yêu cầu quản lý quyết định phải là đối tượng JSON.')
    action = str(payload.get('action') or '').strip()
    if action == 'revoke':
        target_id = str(payload.get('decision_id') or '').strip().lower()
        if not target_id or len(target_id) < 6 or not re.fullmatch(r'[0-9a-f]+', target_id):
            raise ValueError('Mã quyết định cần thu hồi không hợp lệ.')
        with closing(_connect(db_path)) as conn:
            row = conn.execute(
                'SELECT * FROM decision_audit_log WHERE lower(decision_id) LIKE ? ORDER BY created_at DESC LIMIT 1',
                (target_id + '%',),
            ).fetchone()
            if row is None:
                raise ValueError('Không tìm thấy bản ghi phê duyệt cần thu hồi.')
            conn.execute(
                "UPDATE decision_audit_log SET status = 'revoked' WHERE decision_id = ?",
                (row['decision_id'],),
            )
            conn.commit()
            updated = conn.execute(
                'SELECT * FROM decision_audit_log WHERE decision_id = ?',
                (row['decision_id'],),
            ).fetchone()
        return {'ok': True, 'action': 'revoke', 'decision': _serialize_row(updated)}

    if action == 'clear_history':
        keep_active = bool(payload.get('keep_active', False))
        with closing(_connect(db_path)) as conn:
            if keep_active:
                cur = conn.execute("DELETE FROM decision_audit_log WHERE status != 'approved'")
            else:
                cur = conn.execute('DELETE FROM decision_audit_log')
                conn.execute('DELETE FROM decision_execution_log')
            conn.commit()
            deleted = int(cur.rowcount or 0)
        return {'ok': True, 'action': 'clear_history', 'deleted': deleted}

    raise ValueError('Hành động không hợp lệ (chỉ hỗ trợ revoke hoặc clear_history).')


def record_execution_audit(sim_result, decision_uid='', db_path=None):
    """Persist closed-loop PostgreSQL sandbox execution metrics linked to an approval ID."""
    if not isinstance(sim_result, dict) or not sim_result.get('ok'):
        raise ValueError('Kết quả mô phỏng thực thi không hợp lệ.')
    now = datetime.now(timezone.utc)
    cutoff = (now - timedelta(days=RETENTION_DAYS)).isoformat()
    summary = sim_result.get('executed_summary') or {}
    rec = sim_result.get('ledger_reconciliation') or {}
    ev = sim_result.get('post_decision_evaluation') or {}
    exec_id = str(sim_result.get('execution_id') or uuid4().hex[:8].upper())[:32]
    uid = str(decision_uid or '').strip().lower()

    with closing(_connect(db_path)) as conn:
        conn.execute('DELETE FROM decision_execution_log WHERE created_at < ?', (cutoff,))
        conn.execute(
            '''INSERT OR REPLACE INTO decision_execution_log (
                execution_id, decision_uid, created_at, decision_type, scope_target,
                po_count, gr_count, lot_count, total_units, net_amount, tax_amount,
                gross_amount, checks_passed, checks_total, debit_equals_credit,
                fill_rate_before, fill_rate_after, cover_days_before, cover_days_after,
                spoilage_rate_after, sandbox_rolled_back
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)''',
            (
                exec_id,
                uid,
                now.isoformat(),
                str(sim_result.get('decision_type') or ''),
                _normalize_scope(sim_result.get('scope_target') or ''),
                int(summary.get('po_count') or 0),
                int(summary.get('gr_count') or 0),
                int(summary.get('lot_count') or 0),
                int(summary.get('total_units') or 0),
                int(summary.get('net_amount_vnd') or 0),
                int(summary.get('tax_amount_vnd') or 0),
                int(summary.get('gross_amount_vnd') or 0),
                int(rec.get('checks_passed') or 0),
                int(rec.get('checks_total') or 0),
                1 if rec.get('debit_equals_credit') else 0,
                float(ev.get('fill_rate_before_pct') or 0.0),
                float(ev.get('fill_rate_after_pct') or 0.0),
                float(ev.get('cover_days_before') or 0.0),
                float(ev.get('cover_days_after') or 0.0),
                float(ev.get('spoilage_rate_after_pct') or 0.0),
                1 if sim_result.get('sandbox_rolled_back', True) else 0,
            ),
        )
        conn.commit()
    return {'execution_id': exec_id, 'decision_uid': uid, 'checks_passed': int(rec.get('checks_passed') or 0)}


def list_decisions(limit=50, db_path=None):
    cap = max(1, min(200, int(limit or 50)))
    with closing(_connect(db_path)) as conn:
        total_in_db = conn.execute('SELECT count(*) FROM decision_audit_log').fetchone()[0]
        rows = conn.execute(
            'SELECT * FROM decision_audit_log ORDER BY created_at DESC LIMIT ?',
            (cap,),
        ).fetchall()
        exec_rows = conn.execute(
            'SELECT * FROM decision_execution_log ORDER BY created_at DESC LIMIT ?',
            (cap,),
        ).fetchall()
    serialized = [_serialize_row(r) for r in rows]
    exec_list = [dict(er) for er in exec_rows]
    by_uid = {}
    by_type = {}
    for er in exec_list:
        uid = (er.get('decision_uid') or '').lower()
        if uid and uid not in by_uid:
            by_uid[uid] = er
        dtype = er.get('decision_type') or ''
        if dtype and dtype not in by_type:
            by_type[dtype] = er
    for item in serialized:
        match = by_uid.get(item['decision_uid'].lower()) or by_type.get(item['decision_type'])
        if match and item['status'] == 'approved':
            item['latest_execution'] = match

    # Deduplicate active approved totals by (as_of_key, decision_type, scope_target) and prevent po_urgent + po_supplier overlap
    seen_active = set()
    sup_ckpts = {
        r['as_of_key']
        for r in serialized
        if r['status'] == 'approved' and r['decision_type'] == 'po_supplier'
    }
    po_outflow_total = 0
    protected_value_total = 0
    active_approved_count = 0
    for r in serialized:
        if r['status'] != 'approved':
            continue
        dedup_key = (r['as_of_key'], r['decision_type'], r['scope_target'])
        if dedup_key in seen_active:
            continue
        seen_active.add(dedup_key)
        if r['decision_type'] == 'po_urgent' and r['as_of_key'] in sup_ckpts:
            continue
        active_approved_count += 1
        if r['impact_group'] == 'outflow':
            po_outflow_total += r['estimated_amount']
        else:
            protected_value_total += r['estimated_amount']

    return {
        'decisions': serialized,
        'executions': exec_list,
        'total_logged': int(total_in_db),
        'approved_count': active_approved_count,
        'po_outflow_total': po_outflow_total,
        'protected_value_total': protected_value_total,
        'approved_amount_total': po_outflow_total,
    }
