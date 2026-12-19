"""Reproducible External Blind Human AI Evaluation Harness (V13 Protocol).

Designed for genuine independent human evaluation by 2-3 external reviewers who did NOT
participate in developing the assistant:
  1. Reviewers author 60-150 natural Vietnamese questions across 6 balanced groups using ONLY
     `docs/HUONG-DAN-DANH-GIA-AI-DOC-LAP.md` (zero source code, regex, or few-shot visibility).
  2. Freeze the CSV file's SHA-256 checksum BEFORE running against the live assistant.
  3. Execute single-pass evaluation via `/api/prepare` + `/api/execute`, preserving `session_id`
     for multi-turn chains (5-8 turns) and optionally comparing against independent PostgreSQL
     gold SQL (`gold_sql_optional` column).
  4. Export structured JSON + CSV grading sheet supporting dual human graders (`grader_1`,
     `grader_2`), computing Wilson 95% CIs, separate Execution / Tool / Refusal / Multi-turn
     metrics, and inter-annotator agreement (Cohen's kappa) when `--summarize-graded` is run.

Usage:
  Run blind collection:
    python scripts/evaluate_external_blind_ai.py --input path/to/blind.csv --output docs/EXTERNAL-BLIND-AI-RESULTS.json
  Compute final graded statistics & Cohen's kappa after two humans fill grader_1/grader_2:
    python scripts/evaluate_external_blind_ai.py --summarize-graded docs/EXTERNAL-BLIND-AI-RESULTS.json
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import os
import time
import urllib.error
import urllib.request
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _wilson_ci(k: int, n: int, z: float = 1.959963984540054) -> list[float]:
    if n <= 0:
        return [0.0, 0.0]
    p = k / n
    denom = 1.0 + z * z / n
    center = (p + z * z / (2.0 * n)) / denom
    half = z * math.sqrt((p * (1.0 - p) + z * z / (4.0 * n)) / n) / denom
    return [round(max(0.0, center - half) * 100.0, 2), round(min(1.0, center + half) * 100.0, 2)]


def _cohens_kappa(g1: list[str], g2: list[str]) -> float | None:
    if not g1 or len(g1) != len(g2):
        return None
    n = len(g1)
    po = sum(1 for a, b in zip(g1, g2) if a == b) / n
    labels = sorted(set(g1) | set(g2))
    c1 = Counter(g1)
    c2 = Counter(g2)
    pe = sum((c1[l] / n) * (c2[l] / n) for l in labels)
    if abs(1.0 - pe) < 1e-12:
        return 1.0 if po >= 1.0 - 1e-12 else 0.0
    return round((po - pe) / (1.0 - pe), 4)


def _post_json(opener, url: str, payload: dict, timeout: float = 120.0) -> tuple[int, dict]:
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
    except Exception as exc:
        return 504, {'error': f'client_timeout_or_err: {exc}'}


def _run_optional_gold_sql(sql: str) -> tuple[bool, list[dict], str]:
    try:
        import psycopg
        env_path = ROOT / '.env'
        if env_path.is_file():
            for raw in env_path.read_text(encoding='utf-8-sig').splitlines():
                line = raw.strip()
                if line and not line.startswith('#') and '=' in line:
                    k, v = line.split('=', 1)
                    os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))
        with psycopg.connect('', dbname='twin', autocommit=True) as conn:
            with conn.transaction():
                conn.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY')
                conn.execute('SET LOCAL ROLE retail_chat_reader')
                conn.execute("SET LOCAL statement_timeout='15s'")
                conn.execute("SET LOCAL TIME ZONE 'Asia/Ho_Chi_Minh'")
                cur = conn.execute(sql)
                cols = [c.name for c in cur.description] if cur.description else []
                return True, [dict(zip(cols, row)) for row in cur.fetchall()], 'ok'
    except Exception as exc:
        return False, [], str(exc)[:140]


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
    by_group: dict[str, int] = {}
    latencies: list[float] = []
    for idx, r in enumerate(rows, start=1):
        qid = (r.get('id') or f'EXT_{idx:03d}').strip()
        grp = (r.get('group') or r.get('category') or 'single_table_sql').strip().lower()
        sess = (r.get('session_id') or f'blind-ext-{qid}').strip()
        turn = (r.get('turn') or '1').strip()
        question = r['question'].strip()
        expected_route = (r.get('expected_route') or 'sql').strip().lower()
        gold_sql = (r.get('gold_sql_optional') or '').strip()

        t0 = time.perf_counter()
        st_prep, prep = _post_json(opener, f'{base_url}/api/prepare', {'question': question, 'session_id': sess})
        exec_res = None
        st_exec = None
        needs_conf = bool(prep.get('requires_confirmation') or prep.get('needs_confirmation'))
        if st_prep == 200 and needs_conf and prep.get('plan_id'):
            st_exec, exec_res = _post_json(
                opener,
                f'{base_url}/api/execute',
                {'plan_id': prep['plan_id']},
            )
        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 1)
        latencies.append(elapsed_ms)

        gold_preview = None
        if gold_sql:
            ok_g, g_rows, g_err = _run_optional_gold_sql(gold_sql)
            gold_preview = {'ok': ok_g, 'row_count': len(g_rows), 'sample': g_rows[:5], 'error': None if ok_g else g_err}

        actual_route = (
            'tool' if prep.get('answer_type') == 'tool'
            else ('sql' if (st_exec == 200 and exec_res and not exec_res.get('error')) else 'refuse_or_error')
        )
        rec = {
            'id': qid,
            'reviewer_id': (r.get('reviewer_id') or 'anonymous').strip(),
            'group': grp,
            'session_id': sess,
            'turn': int(turn) if turn.isdigit() else 1,
            'question': question,
            'expected_route': expected_route,
            'actual_route': actual_route,
            'expected_behavior': (r.get('expected_behavior') or '').strip(),
            'prepare_status': st_prep,
            'execute_status': st_exec,
            'source': (exec_res or prep).get('source') or prep.get('mode'),
            'blocked_or_abstained': bool(st_prep in (400, 403) or prep.get('error')),
            'latency_ms': elapsed_ms,
            'answer_preview': str((exec_res or prep).get('answer') or (exec_res or prep).get('error') or '')[:400],
            'rows_returned': len((exec_res or prep).get('rows') or []),
            'rows_sample': ((exec_res or prep).get('rows') or [])[:5],
            'sql_preview': prep.get('sql'),
            'gold_sql_check': gold_preview,
            'grader_1': (r.get('grader_1') or '').strip().lower() or None,
            'grader_2': (r.get('grader_2') or '').strip().lower() or None,
            'adjudicated_grade': None,  # pass | fail (resolved by 3rd tie-breaker when grader_1 != grader_2)
            'failure_category': '',
            'human_notes': (r.get('notes') or '').strip(),
        }
        results.append(rec)
        by_group[grp] = by_group.get(grp, 0) + 1

    lats_sorted = sorted(latencies)
    p50 = lats_sorted[len(lats_sorted) // 2] if lats_sorted else 0.0
    p95 = lats_sorted[min(len(lats_sorted) - 1, int(math.ceil(0.95 * len(lats_sorted))) - 1)] if lats_sorted else 0.0

    report = {
        'protocol': 'V13_EXTERNAL_BLIND_HUMAN_EVAL',
        'generated_at': datetime.now(timezone.utc).isoformat(),
        'input_csv': str(input_csv),
        'input_csv_sha256': input_sha256,
        'total_questions': len(results),
        'counts_by_group': by_group,
        'latency_p50_ms': p50,
        'latency_p95_ms': p95,
        'scoring_instructions': (
            'Two independent human graders (NOT the system author) fill grader_1 and grader_2 '
            'in {pass, fail}, resolving disagreements in adjudicated_grade, then run '
            '--summarize-graded to compute Wilson 95% CIs and Cohen kappa.'
        ),
        'results': results,
    }
    output_json.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding='utf-8')
    return report


def summarize_graded(results_json: Path) -> dict:
    data = json.loads(results_json.read_text(encoding='utf-8'))
    rows = data.get('results') or []
    g1, g2 = [], []
    final_grades = []
    by_group: dict[str, list[bool]] = {}
    chains: dict[str, list[bool]] = {}
    failures = Counter()

    for r in rows:
        a = (r.get('grader_1') or '').strip().lower()
        b = (r.get('grader_2') or '').strip().lower()
        if a in ('pass', 'fail') and b in ('pass', 'fail'):
            g1.append(a)
            g2.append(b)
        adj = (r.get('adjudicated_grade') or a or b or '').strip().lower()
        if adj not in ('pass', 'fail'):
            continue
        ok = adj == 'pass'
        final_grades.append(ok)
        grp = r.get('group') or 'unknown'
        by_group.setdefault(grp, []).append(ok)
        if grp == 'multiturn_deep':
            chains.setdefault(r.get('session_id') or r['id'], []).append(ok)
        if not ok:
            failures[r.get('failure_category') or 'unspecified_fail'] += 1

    n = len(final_grades)
    k = sum(final_grades)
    summary = {
        'graded_total': n,
        'passed': k,
        'accuracy_pct': round(k / max(1, n) * 100.0, 2),
        'wilson_ci95_pct': _wilson_ci(k, n),
        'dual_graded_pairs': len(g1),
        'raw_agreement_pct': round(sum(1 for a, b in zip(g1, g2) if a == b) / max(1, len(g1)) * 100.0, 2) if g1 else None,
        'cohens_kappa': _cohens_kappa(g1, g2),
        'by_group': {
            grp: {
                'passed': sum(flags),
                'total': len(flags),
                'accuracy_pct': round(sum(flags) / max(1, len(flags)) * 100.0, 2),
                'wilson_ci95_pct': _wilson_ci(sum(flags), len(flags)),
            }
            for grp, flags in sorted(by_group.items())
        },
        'multiturn_complete_chains': sum(1 for flags in chains.values() if all(flags)),
        'multiturn_total_chains': len(chains),
        'failure_taxonomy': dict(failures),
    }
    data['graded_summary'] = summary
    results_json.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding='utf-8')
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description='Run or summarize V13 external blind human AI evaluation.')
    parser.add_argument('--input', type=Path, default=ROOT / 'docs' / 'EXTERNAL-BLIND-AI-EVAL-TEMPLATE.csv')
    parser.add_argument('--base-url', type=str, default='http://127.0.0.1:8765')
    parser.add_argument('--output', type=Path, default=ROOT / 'docs' / 'EXTERNAL-BLIND-AI-RESULTS.json')
    parser.add_argument('--summarize-graded', type=Path, default=None)
    args = parser.parse_args()
    if args.summarize_graded is not None:
        summarize_graded(args.summarize_graded)
        return
    rep = run_blind_eval(args.input, args.base_url.rstrip('/'), args.output)
    print(f"Evaluated {rep['total_questions']} blind questions (SHA-256={rep['input_csv_sha256'][:12]}...) -> {args.output}")


if __name__ == '__main__':
    main()
