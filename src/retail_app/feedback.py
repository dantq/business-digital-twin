"""Local, privacy-minimized feedback storage and governed synonym/intent learning."""
from datetime import datetime, timedelta, timezone
from pathlib import Path
import re
import sqlite3
import unicodedata
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[2]
FEEDBACK_DB = ROOT / '.venv' / 'chat_feedback.sqlite3'
MAX_COMMENT_CHARS = 500
MAX_RULE_CHARS = 80
RETENTION_DAYS = 90
_RATINGS = {'helpful', 'needs_improvement'}
_FEEDBACK_ID = re.compile(r'^[0-9a-f]{32}$')
_INTENT_KEY_RE = re.compile(r'^[a-z0-9_]{2,64}$')
_UNSAFE_RULE_RE = re.compile(
    r'(?:;|--|/\*|\*/|\b(?:drop|delete|update|insert|alter|truncate|grant|revoke|union|select|pg_catalog|information_schema|simulation\.queue|hr\.payroll_accruals|accounting\.journal_(?:entries|lines)|sales\.order_decisions|monthly_salary|phone)\b)',
    re.IGNORECASE,
)


def _normalize_text(text):
    return ''.join(
        ch for ch in unicodedata.normalize('NFD', text.lower().replace('đ', 'd'))
        if unicodedata.category(ch) != 'Mn'
    )


def validate_feedback(payload):
    if not isinstance(payload, dict) or set(payload) - {'rating', 'comment'}:
        raise ValueError('Chỉ chấp nhận rating và comment; không gửi nội dung hội thoại.')
    rating = payload.get('rating')
    comment = payload.get('comment', '')
    if not isinstance(rating, str) or rating not in _RATINGS:
        raise ValueError('rating không hợp lệ.')
    if not isinstance(comment, str):
        raise ValueError('comment phải là chuỗi.')
    comment = comment.strip()
    if len(comment) > MAX_COMMENT_CHARS:
        raise ValueError(f'comment không được vượt quá {MAX_COMMENT_CHARS} ký tự.')
    return rating, comment


def _connect(db_path):
    path = Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(str(path), timeout=5)
    connection.row_factory = sqlite3.Row
    connection.execute('PRAGMA busy_timeout=5000')
    connection.execute(
        '''CREATE TABLE IF NOT EXISTS chat_feedback (
            feedback_id TEXT PRIMARY KEY,
            created_at TEXT NOT NULL,
            rating TEXT NOT NULL CHECK (rating IN ('helpful', 'needs_improvement')),
            comment TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'reviewed')),
            reviewed_at TEXT
        )'''
    )
    connection.execute(
        '''CREATE TABLE IF NOT EXISTS learned_synonyms (
            rule_id TEXT PRIMARY KEY,
            source_phrase TEXT NOT NULL UNIQUE,
            source_norm TEXT NOT NULL,
            target_phrase TEXT NOT NULL,
            enabled INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL,
            source_feedback_id TEXT
        )'''
    )
    connection.execute(
        '''CREATE TABLE IF NOT EXISTS intent_feedback_stats (
            intent_key TEXT PRIMARY KEY,
            helpful_count INTEGER NOT NULL DEFAULT 0,
            needs_improvement_count INTEGER NOT NULL DEFAULT 0,
            updated_at TEXT NOT NULL
        )'''
    )
    connection.execute(
        '''CREATE TABLE IF NOT EXISTS verified_examples (
            example_id TEXT PRIMARY KEY,
            question_vi TEXT NOT NULL,
            question_norm TEXT NOT NULL,
            sql_text TEXT NOT NULL,
            note TEXT NOT NULL DEFAULT '',
            enabled INTEGER NOT NULL DEFAULT 1,
            hit_count INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL,
            source_feedback_id TEXT
        )'''
    )
    return connection


def _purge_expired(connection, now):
    cutoff = (now - timedelta(days=RETENTION_DAYS)).isoformat()
    connection.execute('DELETE FROM chat_feedback WHERE created_at < ?', (cutoff,))


def submit_feedback(payload, db_path=None):
    rating, comment = validate_feedback(payload)
    now = datetime.now(timezone.utc)
    feedback_id = uuid4().hex
    connection = _connect(db_path or FEEDBACK_DB)
    try:
        _purge_expired(connection, now)
        connection.execute(
            'INSERT INTO chat_feedback (feedback_id, created_at, rating, comment) VALUES (?, ?, ?, ?)',
            (feedback_id, now.isoformat(), rating, comment),
        )
        connection.commit()
    finally:
        connection.close()
    return feedback_id


def list_pending_feedback(db_path=None, limit=100):
    if type(limit) is not int or not 1 <= limit <= 500:
        raise ValueError('limit phải nằm trong khoảng 1 đến 500.')
    now = datetime.now(timezone.utc)
    connection = _connect(db_path or FEEDBACK_DB)
    try:
        _purge_expired(connection, now)
        rows = connection.execute(
            '''SELECT feedback_id, created_at, rating, comment
               FROM chat_feedback WHERE status='pending'
               ORDER BY created_at, feedback_id LIMIT ?''',
            (limit,),
        ).fetchall()
        connection.commit()
        return [dict(row) for row in rows]
    finally:
        connection.close()


def mark_feedback_reviewed(feedback_id, db_path=None):
    if not isinstance(feedback_id, str) or not _FEEDBACK_ID.fullmatch(feedback_id):
        raise ValueError('Mã phản hồi không hợp lệ.')
    now = datetime.now(timezone.utc)
    connection = _connect(db_path or FEEDBACK_DB)
    try:
        _purge_expired(connection, now)
        cursor = connection.execute(
            '''UPDATE chat_feedback SET status='reviewed', reviewed_at=?
               WHERE feedback_id=? AND status='pending' ''',
            (now.isoformat(), feedback_id),
        )
        if cursor.rowcount != 1:
            connection.rollback()
            raise ValueError('Không tìm thấy phản hồi đang chờ duyệt với mã này.')
        connection.commit()
    finally:
        connection.close()


def _validate_synonym_phrase(value, label):
    if not isinstance(value, str):
        raise ValueError(f'{label} phải là chuỗi.')
    cleaned = ' '.join(value.strip().split())
    if not 2 <= len(cleaned) <= MAX_RULE_CHARS:
        raise ValueError(f'{label} phải dài từ 2 đến {MAX_RULE_CHARS} ký tự.')
    if _UNSAFE_RULE_RE.search(_normalize_text(cleaned)):
        raise ValueError(f'{label} chứa từ khóa hoặc ký tự không được phép.')
    return cleaned


def add_synonym_rule(source_phrase, target_phrase, source_feedback_id=None, db_path=None):
    source_clean = _validate_synonym_phrase(source_phrase, 'Cụm từ gốc')
    target_clean = _validate_synonym_phrase(target_phrase, 'Cụm từ chuẩn hóa')
    source_norm = _normalize_text(source_clean)
    target_norm = _normalize_text(target_clean)
    if source_norm == target_norm:
        raise ValueError('Cụm từ gốc và cụm từ chuẩn hóa không được trùng nhau.')
    if source_feedback_id is not None:
        if not isinstance(source_feedback_id, str) or not _FEEDBACK_ID.fullmatch(source_feedback_id):
            raise ValueError('Mã phản hồi liên kết không hợp lệ.')
    now = datetime.now(timezone.utc).isoformat()
    connection = _connect(db_path or FEEDBACK_DB)
    try:
        existing = connection.execute(
            'SELECT rule_id FROM learned_synonyms WHERE source_norm = ?',
            (source_norm,),
        ).fetchone()
        if existing:
            rule_id = existing['rule_id']
            connection.execute(
                '''UPDATE learned_synonyms
                   SET source_phrase=?, target_phrase=?, enabled=1, created_at=?, source_feedback_id=?
                   WHERE rule_id=?''',
                (source_clean, target_clean, now, source_feedback_id, rule_id),
            )
        else:
            rule_id = uuid4().hex
            connection.execute(
                '''INSERT INTO learned_synonyms
                   (rule_id, source_phrase, source_norm, target_phrase, enabled, created_at, source_feedback_id)
                   VALUES (?, ?, ?, ?, 1, ?, ?)''',
                (rule_id, source_clean, source_norm, target_clean, now, source_feedback_id),
            )
        if source_feedback_id is not None:
            connection.execute(
                '''UPDATE chat_feedback SET status='reviewed', reviewed_at=?
                   WHERE feedback_id=? AND status='pending' ''',
                (now, source_feedback_id),
            )
        connection.commit()
        row = connection.execute(
            '''SELECT rule_id, source_phrase, target_phrase, enabled, created_at, source_feedback_id
               FROM learned_synonyms WHERE rule_id=?''',
            (rule_id,),
        ).fetchone()
        return {
            **dict(row),
            'enabled': bool(row['enabled']),
        }
    finally:
        connection.close()


def toggle_synonym_rule(rule_id, enabled, db_path=None):
    if not isinstance(rule_id, str) or not _FEEDBACK_ID.fullmatch(rule_id):
        raise ValueError('Mã quy tắc không hợp lệ.')
    if not isinstance(enabled, bool):
        raise ValueError('enabled phải là boolean.')
    connection = _connect(db_path or FEEDBACK_DB)
    try:
        cursor = connection.execute(
            'UPDATE learned_synonyms SET enabled=? WHERE rule_id=?',
            (1 if enabled else 0, rule_id),
        )
        if cursor.rowcount != 1:
            connection.rollback()
            raise ValueError('Không tìm thấy quy tắc đồng nghĩa này.')
        connection.commit()
    finally:
        connection.close()


def delete_synonym_rule(rule_id, db_path=None):
    if not isinstance(rule_id, str) or not _FEEDBACK_ID.fullmatch(rule_id):
        raise ValueError('Mã quy tắc không hợp lệ.')
    connection = _connect(db_path or FEEDBACK_DB)
    try:
        cursor = connection.execute('DELETE FROM learned_synonyms WHERE rule_id=?', (rule_id,))
        if cursor.rowcount != 1:
            connection.rollback()
            raise ValueError('Không tìm thấy quy tắc đồng nghĩa này.')
        connection.commit()
    finally:
        connection.close()


def list_synonym_rules(enabled_only=False, db_path=None):
    path = Path(db_path or FEEDBACK_DB)
    if not path.exists():
        return []
    connection = _connect(path)
    try:
        where = 'WHERE enabled=1 ' if enabled_only else ''
        rows = connection.execute(
            f'''SELECT rule_id, source_phrase, source_norm, target_phrase, enabled, created_at, source_feedback_id
                FROM learned_synonyms {where}ORDER BY LENGTH(source_norm) DESC, created_at DESC'''
        ).fetchall()
        return [
            {
                'rule_id': row['rule_id'],
                'source_phrase': row['source_phrase'],
                'source_norm': row['source_norm'],
                'target_phrase': row['target_phrase'],
                'enabled': bool(row['enabled']),
                'created_at': row['created_at'],
                'source_feedback_id': row['source_feedback_id'],
            }
            for row in rows
        ]
    finally:
        connection.close()


def apply_learned_synonyms(question, db_path=None):
    """Apply governed synonym rules to a normalized question without altering SQL safety."""
    if not isinstance(question, str) or not question.strip():
        return question, []
    rules = list_synonym_rules(enabled_only=True, db_path=db_path)
    if not rules:
        return question, []
    rewritten = _normalize_text(question)
    applied = []
    for rule in rules:
        src = rule['source_norm']
        tgt = _normalize_text(rule['target_phrase'])
        if not src or src == tgt:
            continue
        pattern = re.compile(rf'(?<!\w){re.escape(src)}(?!\w)')
        if pattern.search(rewritten):
            rewritten = pattern.sub(tgt, rewritten)
            applied.append({'source': rule['source_phrase'], 'target': rule['target_phrase']})
    return (rewritten, applied) if applied else (question, [])


def record_intent_signal(intent_key, rating, db_path=None):
    if not isinstance(intent_key, str) or not _INTENT_KEY_RE.fullmatch(intent_key):
        raise ValueError('intent_key không hợp lệ.')
    if not isinstance(rating, str) or rating not in _RATINGS:
        raise ValueError('rating không hợp lệ.')
    now = datetime.now(timezone.utc).isoformat()
    helpful_inc = 1 if rating == 'helpful' else 0
    needs_inc = 1 if rating == 'needs_improvement' else 0
    connection = _connect(db_path or FEEDBACK_DB)
    try:
        connection.execute(
            '''INSERT INTO intent_feedback_stats (intent_key, helpful_count, needs_improvement_count, updated_at)
               VALUES (?, ?, ?, ?)
               ON CONFLICT(intent_key) DO UPDATE SET
                 helpful_count = intent_feedback_stats.helpful_count + excluded.helpful_count,
                 needs_improvement_count = intent_feedback_stats.needs_improvement_count + excluded.needs_improvement_count,
                 updated_at = excluded.updated_at''',
            (intent_key, helpful_inc, needs_inc, now),
        )
        connection.commit()
    finally:
        connection.close()


def get_learning_summary(db_path=None):
    path = Path(db_path or FEEDBACK_DB)
    connection = _connect(path)
    try:
        now = datetime.now(timezone.utc)
        _purge_expired(connection, now)
        counts = connection.execute(
            '''SELECT
                 COALESCE(SUM(CASE WHEN rating='helpful' THEN 1 ELSE 0 END), 0) AS helpful_total,
                 COALESCE(SUM(CASE WHEN rating='needs_improvement' THEN 1 ELSE 0 END), 0) AS needs_total,
                 COALESCE(SUM(CASE WHEN status='pending' THEN 1 ELSE 0 END), 0) AS pending_count
               FROM chat_feedback'''
        ).fetchone()
        pending_rows = connection.execute(
            '''SELECT feedback_id, created_at, rating, comment
               FROM chat_feedback WHERE status='pending'
               ORDER BY created_at DESC LIMIT 50'''
        ).fetchall()
        synonym_rows = connection.execute(
            '''SELECT rule_id, source_phrase, target_phrase, enabled, created_at, source_feedback_id
               FROM learned_synonyms
               ORDER BY enabled DESC, created_at DESC'''
        ).fetchall()
        intent_rows = connection.execute(
            '''SELECT intent_key, helpful_count, needs_improvement_count, updated_at
               FROM intent_feedback_stats
               ORDER BY (helpful_count + needs_improvement_count) DESC, intent_key'''
        ).fetchall()
        example_rows = connection.execute(
            '''SELECT example_id, question_vi, sql_text, note, enabled, hit_count, created_at, source_feedback_id
               FROM verified_examples
               ORDER BY enabled DESC, hit_count DESC, created_at DESC'''
        ).fetchall()
        connection.commit()
    finally:
        connection.close()

    total_helpful = int(counts['helpful_total'] or 0)
    total_needs = int(counts['needs_total'] or 0)
    total_fb = total_helpful + total_needs
    helpful_rate = round(total_helpful / total_fb * 100, 1) if total_fb else None
    synonyms = [{**dict(r), 'enabled': bool(r['enabled'])} for r in synonym_rows]
    verified_examples = [{**dict(r), 'enabled': bool(r['enabled'])} for r in example_rows]
    intent_scores = []
    for r in intent_rows:
        h = int(r['helpful_count'])
        n = int(r['needs_improvement_count'])
        tot = h + n
        intent_scores.append({
            'intent_key': r['intent_key'],
            'helpful_count': h,
            'needs_improvement_count': n,
            'total': tot,
            'helpful_rate_pct': round(h / tot * 100, 1) if tot else None,
            'updated_at': r['updated_at'],
        })
    return {
        'total_helpful': total_helpful,
        'total_needs_improvement': total_needs,
        'helpful_rate_pct': helpful_rate,
        'pending_count': int(counts['pending_count'] or 0),
        'pending_items': [dict(r) for r in pending_rows],
        'synonyms': synonyms,
        'active_synonym_count': sum(1 for s in synonyms if s['enabled']),
        'verified_examples': verified_examples,
        'active_example_count': sum(1 for e in verified_examples if e['enabled']),
        'intent_scores': intent_scores,
    }


def _tokenize_vi(text):
    norm = _normalize_text(text or '')
    tokens = [t for t in re.findall(r'[a-z0-9_]+', norm) if len(t) >= 2]
    bigrams = [f'{tokens[i]}_{tokens[i + 1]}' for i in range(len(tokens) - 1)]
    return set(tokens), set(bigrams)


def add_verified_example(
    question_vi,
    sql_text,
    *,
    note='',
    source_feedback_id=None,
    catalog=None,
    db_path=None,
):
    """Store a human-approved (question -> read-only SQL) example after AST safety validation."""
    if not isinstance(question_vi, str):
        raise ValueError('Câu hỏi mẫu phải là chuỗi.')
    if not isinstance(sql_text, str):
        raise ValueError('Câu lệnh SQL mẫu phải là chuỗi.')
    q_clean = ' '.join(question_vi.strip().split())
    sql_clean = sql_text.strip().rstrip(';')
    note_clean = ' '.join(str(note or '').strip().split())[:240]
    if not 5 <= len(q_clean) <= 500:
        raise ValueError('Câu hỏi mẫu phải dài từ 5 đến 500 ký tự.')
    if not 10 <= len(sql_clean) <= 4000:
        raise ValueError('Câu lệnh SQL mẫu phải dài từ 10 đến 4000 ký tự.')
    if source_feedback_id is not None:
        if not isinstance(source_feedback_id, str) or not _FEEDBACK_ID.fullmatch(source_feedback_id):
            raise ValueError('Mã phản hồi liên kết không hợp lệ.')

    from vn_text2sql.ast_guard import check_input_safety, validate_sql_ast

    safety = check_input_safety(q_clean, enforce_domain_scope=True)
    if not safety.allowed:
        raise ValueError(f'Câu hỏi không đạt kiểm tra an toàn: {safety.message}')
    if catalog is None:
        from vn_text2sql.config import METADATA_DIR
        from vn_text2sql.schema_catalog import SchemaCatalog, extract_postgres_catalog

        cache_path = METADATA_DIR / "schema_catalog.json"
        catalog = SchemaCatalog.from_json(cache_path) if cache_path.exists() else extract_postgres_catalog()
    ast_res = validate_sql_ast(sql_clean, catalog, enforce_limit=False)
    if not ast_res.valid:
        raise ValueError(f'SQL mẫu không đạt kiểm định AST chỉ đọc [{ast_res.error_category}]: {ast_res.error_message}')

    q_norm = _normalize_text(q_clean)
    now = datetime.now(timezone.utc).isoformat()
    connection = _connect(db_path or FEEDBACK_DB)
    try:
        existing = connection.execute(
            'SELECT example_id FROM verified_examples WHERE question_norm = ?',
            (q_norm,),
        ).fetchone()
        if existing:
            example_id = existing['example_id']
            connection.execute(
                '''UPDATE verified_examples
                   SET question_vi=?, sql_text=?, note=?, enabled=1, created_at=?, source_feedback_id=COALESCE(?, source_feedback_id)
                   WHERE example_id=?''',
                (q_clean, sql_clean, note_clean, now, source_feedback_id, example_id),
            )
        else:
            example_id = uuid4().hex
            connection.execute(
                '''INSERT INTO verified_examples
                   (example_id, question_vi, question_norm, sql_text, note, enabled, hit_count, created_at, source_feedback_id)
                   VALUES (?, ?, ?, ?, ?, 1, 0, ?, ?)''',
                (example_id, q_clean, q_norm, sql_clean, note_clean, now, source_feedback_id),
            )
        if source_feedback_id is not None:
            connection.execute(
                '''UPDATE chat_feedback SET status='reviewed', reviewed_at=?
                   WHERE feedback_id=? AND status='pending' ''',
                (now, source_feedback_id),
            )
        connection.commit()
        row = connection.execute(
            '''SELECT example_id, question_vi, sql_text, note, enabled, hit_count, created_at, source_feedback_id
               FROM verified_examples WHERE example_id=?''',
            (example_id,),
        ).fetchone()
        return {**dict(row), 'enabled': bool(row['enabled'])}
    finally:
        connection.close()


def toggle_verified_example(example_id, enabled, db_path=None):
    if not isinstance(example_id, str) or not _FEEDBACK_ID.fullmatch(example_id):
        raise ValueError('Mã ví dụ mẫu không hợp lệ.')
    if not isinstance(enabled, bool):
        raise ValueError('enabled phải là boolean.')
    connection = _connect(db_path or FEEDBACK_DB)
    try:
        cursor = connection.execute(
            'UPDATE verified_examples SET enabled=? WHERE example_id=?',
            (1 if enabled else 0, example_id),
        )
        if cursor.rowcount != 1:
            connection.rollback()
            raise ValueError('Không tìm thấy ví dụ mẫu này.')
        connection.commit()
    finally:
        connection.close()


def delete_verified_example(example_id, db_path=None):
    if not isinstance(example_id, str) or not _FEEDBACK_ID.fullmatch(example_id):
        raise ValueError('Mã ví dụ mẫu không hợp lệ.')
    connection = _connect(db_path or FEEDBACK_DB)
    try:
        cursor = connection.execute('DELETE FROM verified_examples WHERE example_id=?', (example_id,))
        if cursor.rowcount != 1:
            connection.rollback()
            raise ValueError('Không tìm thấy ví dụ mẫu này.')
        connection.commit()
    finally:
        connection.close()


def list_verified_examples(enabled_only=False, db_path=None):
    path = Path(db_path or FEEDBACK_DB)
    if not path.exists():
        return []
    connection = _connect(path)
    try:
        where = 'WHERE enabled=1 ' if enabled_only else ''
        rows = connection.execute(
            f'''SELECT example_id, question_vi, question_norm, sql_text, note, enabled, hit_count, created_at, source_feedback_id
                FROM verified_examples {where}ORDER BY hit_count DESC, created_at DESC'''
        ).fetchall()
        return [{**dict(r), 'enabled': bool(r['enabled'])} for r in rows]
    finally:
        connection.close()


def retrieve_verified_examples(question_vi, *, top_k=2, min_score=0.22, db_path=None):
    """Retrieve the most relevant human-verified examples to guide RAG + LLM generation."""
    if not isinstance(question_vi, str) or not question_vi.strip():
        return []
    examples = list_verified_examples(enabled_only=True, db_path=db_path)
    if not examples:
        return []
    q_toks, q_bi = _tokenize_vi(question_vi)
    if not q_toks:
        return []
    scored = []
    for ex in examples:
        e_toks, e_bi = _tokenize_vi(ex['question_vi'])
        if not e_toks:
            continue
        uni_inter = len(q_toks & e_toks)
        uni_union = max(1, len(q_toks | e_toks))
        bi_inter = len(q_bi & e_bi)
        bi_union = max(1, len(q_bi | e_bi)) if (q_bi or e_bi) else 1
        score = 0.65 * (uni_inter / uni_union) + 0.35 * (bi_inter / bi_union)
        if score >= min_score:
            scored.append((score, ex))
    scored.sort(key=lambda pair: pair[0], reverse=True)
    picked = [{**ex, 'score': round(sc, 3)} for sc, ex in scored[:max(1, int(top_k))]]
    if picked:
        try:
            connection = _connect(db_path or FEEDBACK_DB)
            try:
                connection.executemany(
                    'UPDATE verified_examples SET hit_count = hit_count + 1 WHERE example_id = ?',
                    [(p['example_id'],) for p in picked],
                )
                connection.commit()
            finally:
                connection.close()
        except sqlite3.Error:
            pass
    return picked


def export_verified_examples_jsonl(db_path=None):
    """Export enabled verified examples as JSONL compatible with QLoRA D2_error_focused training."""
    import json

    examples = list_verified_examples(enabled_only=True, db_path=db_path)
    lines = []
    for idx, ex in enumerate(examples, start=1):
        rec = {
            'id': f'USER_VERIFIED_{idx:03d}',
            'question_vi': ex['question_vi'],
            'gold_sql': ex['sql_text'],
            'note': ex['note'],
            'source': 'human_verified_feedback',
            'created_at': ex['created_at'],
        }
        lines.append(json.dumps(rec, ensure_ascii=False))
    return ('\n'.join(lines) + ('\n' if lines else '')).encode('utf-8')
