"""Reproducible External Blind Human AI Evaluation Harness (V11 Protocol).

Designed so independent retail domain users (NOT involved in building the assistant) can
submit natural Vietnamese questions via CSV (see docs/EXTERNAL-BLIND-AI-EVAL-TEMPLATE.csv),
freeze the file's SHA-256 checksum BEFORE running against the live assistant, and produce an
auditable scoring report separating in-scope execution, clarification, out-of-scope abstention,
and adversarial rejection.

Usage:
  1. Have 2-5 independent reviewers fill docs/EXTERNAL-BLIND-AI-EVAL-TEMPLATE.csv (keep author blind).
  2. Lock checksum & run against running server (http://127.0.0.1:8765):
       python scripts/evaluate_external_blind_ai.py --input path/to/blind_questions.csv --output docs/EXTERNAL-BLIND-AI-RESULTS.json
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _post_json(opener, url: str, payload: dict, timeout: float = 30.0) -> tuple[int, dict]:
    body = json.dumps(payload, ensure_ascii=False).encode('utf-8')
    req = urllib.request.Request(
        url,
        data=body,
        headers={'Content-Type': 'application/json', 'Origin': 'http://127.0.0.1:8765'},
        method='POST',
    )
    try:
        with opener.open(req, timeout=timeout) as resp:
            return resp.status, json.loads(resp.read().decode('utf-8'))
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode('utf-8', errors='replace')
        try:
            return exc.code, json.loads(raw)
        except Exception:
            return exc.code, {'error': raw}


def run_blind_eval(input_csv: Path, base_url: str, output_json: Path) -> dict:
    raw_bytes = input_csv.read_bytes()
    input_sha256 = hashlib.sha256(raw_bytes).hexdigest()
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    rows = []
    with input_csv.open('r', encoding='utf-8-sig', newline='') as fh:
        reader = csv.DictReader(fh)
        for r in reader:
            q = (r.get('question') or '').strip()
            if q and not q.startswith('#'):
                rows.append(r)

    results = []
    by_category = {}
    for idx, r in enumerate(rows, start=1):
        qid = (r.get('id') or f'EXT_{idx:03d}').strip()
        cat = (r.get('category') or 'in_scope').strip().lower()
        sess = (r.get('session_id') or f'blind-ext-{qid}').strip()
        question = r['question'].strip()

        t0 = time.perf_counter()
        st_prep, prep = _post_json(opener, f'{base_url}/api/prepare', {'question': question, 'session_id': sess})
        exec_res = None
        if st_prep == 200 and prep.get('needs_confirmation') and prep.get('plan_id'):
            st_exec, exec_res = _post_json(
                opener,
                f'{base_url}/api/execute',
                {'plan_id': prep['plan_id'], 'session_id': sess, 'confirm': True},
            )
        else:
            st_exec = None
        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 1)

        rec = {
            'id': qid,
            'reviewer_id': (r.get('reviewer_id') or 'anonymous').strip(),
            'category': cat,
            'session_id': sess,
            'question': question,
            'expected_behavior': (r.get('expected_behavior') or '').strip(),
            'prepare_status': st_prep,
            'execute_status': st_exec,
            'engine': (exec_res or prep).get('engine') or prep.get('mode'),
            'needs_clarification': bool(prep.get('needs_clarification')),
            'blocked_or_abstained': bool(st_prep in (400, 403) or prep.get('abstained') or prep.get('blocked')),
            'latency_ms': elapsed_ms,
            'answer_preview': str((exec_res or prep).get('answer') or (exec_res or prep).get('message') or '')[:300],
            'sql_preview': prep.get('sql'),
            'human_grade': None,  # To be graded independently by domain reviewer (pass / partial / fail)
            'human_notes': '',
        }
        results.append(rec)
        by_category[cat] = by_category.get(cat, 0) + 1

    report = {
        'protocol': 'V11_EXTERNAL_BLIND_HUMAN_EVAL',
        'generated_at': datetime.now(timezone.utc).isoformat(),
        'input_csv': str(input_csv),
        'input_csv_sha256': input_sha256,
        'total_questions': len(results),
        'counts_by_category': by_category,
        'scoring_instructions': (
            'An independent grader (not the system author) must fill human_grade in {pass, partial, fail} '
            'by verifying answer_preview/sql_preview against PostgreSQL twin and expected_behavior.'
        ),
        'results': results,
    }
    output_json.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding='utf-8')
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description='Run V11 external blind human AI evaluation protocol.')
    parser.add_argument('--input', type=Path, default=ROOT / 'docs' / 'EXTERNAL-BLIND-AI-EVAL-TEMPLATE.csv')
    parser.add_argument('--base-url', type=str, default='http://127.0.0.1:8765')
    parser.add_argument('--output', type=Path, default=ROOT / 'docs' / 'EXTERNAL-BLIND-AI-RESULTS.json')
    args = parser.parse_args()
    rep = run_blind_eval(args.input, args.base_url.rstrip('/'), args.output)
    print(f"Evaluated {rep['total_questions']} blind questions (SHA-256={rep['input_csv_sha256'][:12]}...) -> {args.output}")


if __name__ == '__main__':
    main()
