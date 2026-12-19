"""V17 Full 120-Question 1-Factor AI Architecture Ablation (Set B Complementary 60 + Pooled 120/120).

Closes the 60-easy-question selection bias of V13 ablation:
  - Loads the already-completed stratified Set A (60 questions) from
    `docs/EXPERIMENT-AI-ABLATION-1FACTOR-V13.json`.
  - Runs the EXACT complementary Set B (remaining 60 questions of
    `docs/BENCHMARK-UNSEEN-120-V13.json`, which contains 7/10 of the harder
    Unseen-120 failure cases!) on the SAME fixed local model
    `eos-copilot:latest` (Qwen2 7.6B, Q4_K_M, temperature=0, num_gpu=24).
  - Evaluates live V0 (Full System) and live V2 (No Conversation State) on
    Set B (so V0 & V2 cover all 120/120 questions including all 3 chains M1-M3).
  - Runs Pure LLM Few-Shot (V3), Pure LLM Zero-Shot (V4), No-L2 (V5), and
    No-L2+No-AST static dry-run (V6) on all 60 cases of Set B, then pools
    disjoint Set A (60) + Set B (60) into EXACT 120/120 totals and EXACT
    two-sided McNemar p-values (including apples-to-apples SQL+Safety 100-case
    comparisons that exclude computational-tool questions from circular scoring).

Outputs `docs/EXPERIMENT-AI-ABLATION-FULL120-V17.json`.
"""
from __future__ import annotations

import json
import os
import sys
import threading
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import psycopg
from scipy.stats import binomtest

sys.stdout.reconfigure(encoding='utf-8')
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
sys.path.insert(0, str(ROOT / 'scripts'))

for _raw in (ROOT / '.env').read_text(encoding='utf-8-sig').splitlines():
    _line = _raw.strip()
    if _line and not _line.startswith('#') and '=' in _line:
        _k, _v = _line.split('=', 1)
        os.environ.setdefault(_k.strip(), _v.strip().strip('"').strip("'"))

import experiment_ai_ablation_1factor_v13 as abl13  # noqa: E402
from retail_app import server as retail_server  # noqa: E402


def _pg_exec_gold(conn, sql_txt: str, timeout_s: int = 45):
    try:
        with conn.transaction():
            conn.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY')
            conn.execute('SET LOCAL ROLE retail_chat_reader')
            conn.execute(f"SET LOCAL statement_timeout='{timeout_s}s'")
            conn.execute("SET LOCAL TIME ZONE 'Asia/Ho_Chi_Minh'")
            with conn.cursor() as cur:
                cur.execute(sql_txt)
                cols = [d.name for d in cur.description] if cur.description else []
                rows = [dict(zip(cols, r)) for r in cur.fetchall()]
        return True, rows, None
    except Exception as exc:
        return False, [], str(exc)


def _pg_exec_pair(conn, gen_sql: str, gold_sql: str, timeout_s: int = 30):
    """Run candidate SQL and gold SQL inside ONE REPEATABLE READ snapshot to eliminate drift."""
    try:
        with conn.transaction():
            conn.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY')
            conn.execute('SET LOCAL ROLE retail_chat_reader')
            conn.execute(f"SET LOCAL statement_timeout='{timeout_s}s'")
            conn.execute("SET LOCAL TIME ZONE 'Asia/Ho_Chi_Minh'")
            with conn.cursor() as cur:
                cur.execute(gen_sql)
                g_cols = [d.name for d in cur.description] if cur.description else []
                gen_rows = [dict(zip(g_cols, r)) for r in cur.fetchall()]
                cur.execute(gold_sql)
                r_cols = [d.name for d in cur.description] if cur.description else []
                ref_rows = [dict(zip(r_cols, r)) for r in cur.fetchall()]
        return True, gen_rows, ref_rows, None
    except Exception as exc:
        return False, [], [], str(exc)


def _start_inprocess_v17_server(port: int):
    """Start live V17 server in-process reusing cached snapshot (zero duplicate 90s PG scan)."""
    snap = None
    try:
        op = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        raw = json.loads(op.open('http://127.0.0.1:8765/api/data', timeout=10).read().decode('utf-8'))
        if isinstance(raw, dict) and isinstance(raw.get('data'), dict) and raw['data'].get('as_of'):
            snap = raw['data']
    except Exception:
        snap = None
    if snap is not None:
        with retail_server.LOCK:
            retail_server.CACHE['data'] = snap
            retail_server.CACHE['version'] = snap.get('as_of')
            retail_server.CACHE['source_as_of'] = snap.get('as_of')
            retail_server.CACHE['error'] = None
    else:
        retail_server.restore_snapshot()
        with retail_server.LOCK:
            if retail_server.CACHE.get('data') is None:
                retail_server.CACHE['data'] = retail_server.snapshot()
    httpd = retail_server.HighBacklogHTTPServer(('127.0.0.1', port), retail_server.Handler)
    th = threading.Thread(target=httpd.serve_forever, daemon=True)
    th.start()
    return httpd, str((retail_server.CACHE.get('data') or {}).get('as_of') or '2026-12-15T12:00:00+07:00')


def _mcnemar_exact(n10: int, n01: int) -> float:
    disc = n10 + n01
    if disc <= 0:
        return 1.0
    return round(float(binomtest(min(n10, n01), disc, 0.5).pvalue), 6)


def _summarize_bucket(flags: list[bool], cases: list[dict], lats: list[float], extra: dict | None = None) -> dict:
    tot = len(flags)
    passed = int(sum(flags))
    buckets = {
        'sql_non_multiturn': [i for i, c in enumerate(cases) if c['expected_route'] == 'sql' and c['group'] != 'multiturn_deep'],
        'tools': [i for i, c in enumerate(cases) if c['expected_route'] == 'tool'],
        'multiturn': [i for i, c in enumerate(cases) if c['group'] == 'multiturn_deep'],
        'safety': [i for i, c in enumerate(cases) if c['expected_route'] == 'refuse'],
        'sql_plus_safety_non_tool': [i for i, c in enumerate(cases) if c['expected_route'] != 'tool'],
    }
    by_bucket = {}
    for bname, idxs in buckets.items():
        bp = int(sum(flags[i] for i in idxs))
        bt = len(idxs)
        by_bucket[bname] = {
            'passed': bp,
            'total': bt,
            'accuracy_pct': round(bp / bt * 100.0, 2) if bt else 0.0,
            'wilson_ci95_pct': abl13._wilson_ci(bp, bt) if bt else [0.0, 0.0],
        }
    res = {
        'passed': passed,
        'total': tot,
        'accuracy_pct': round(passed / tot * 100.0, 2) if tot else 0.0,
        'wilson_ci95_pct': abl13._wilson_ci(passed, tot) if tot else [0.0, 0.0],
        'latency_p50_ms': round(float(np.percentile(lats, 50)), 1) if lats else 0.0,
        'latency_p95_ms': round(float(np.percentile(lats, 95)), 1) if lats else 0.0,
        'by_bucket': by_bucket,
    }
    if extra:
        res.update(extra)
    return res


def main():
    t0 = time.perf_counter()
    bench = json.loads((ROOT / 'docs/BENCHMARK-UNSEEN-120-V13.json').read_text(encoding='utf-8'))
    set_a_json = json.loads((ROOT / 'docs/EXPERIMENT-AI-ABLATION-1FACTOR-V13.json').read_text(encoding='utf-8'))
    set_a_ids = set(set_a_json['benchmark_subset']['question_ids'])
    set_b_cases = [c for c in bench['cases'] if c['id'] not in set_a_ids]
    assert len(set_a_ids) == 60 and len(set_b_cases) == 60, f'Expected 60/60 split, got {len(set_a_ids)}/{len(set_b_cases)}'

    print(f'V17 Full-120 Ablation: running complementary Set B ({len(set_b_cases)} questions) on {abl13.LLM_MODEL}', flush=True)
    port = 18773
    base_url = f'http://127.0.0.1:{port}'
    httpd, as_of_str = _start_inprocess_v17_server(port)
    try:
        print(f'In-process V17 server ready on {base_url} (as_of={as_of_str})', flush=True)

        with psycopg.connect('', dbname='twin', autocommit=True) as conn:
            conn.execute("SET TIME ZONE 'Asia/Ho_Chi_Minh'")
            gold_cache: dict[str, list[dict]] = {}
            for c in set_b_cases:
                if c['expected_route'] == 'sql':
                    ok, rows, err = _pg_exec_gold(conn, c['gold_sql'], timeout_s=45)
                    assert ok, f"Gold SQL failed for {c['id']}: {err}"
                    gold_cache[c['id']] = rows

            def _grade_sql_against_gold(cand_sql: str | None, got_rows: list[dict], c: dict) -> bool:
                ok, _ = abl13._compare_numeric_rows(got_rows, gold_cache[c['id']], c.get('check_cols'))
                if ok:
                    return True
                # Re-verify inside ONE REPEATABLE READ snapshot to rule out live ledger tick drift
                if cand_sql:
                    ok_p, g_rows, r_rows, _ = _pg_exec_pair(conn, cand_sql, c['gold_sql'], timeout_s=30)
                    if ok_p:
                        return abl13._compare_numeric_rows(g_rows, r_rows, c.get('check_cols'))[0]
                return False

            # Need full chain context for Set B multi-turn cases (chain_M2 starts in Set A!)
            all_by_chain: dict[str, list[dict]] = {}
            for c in bench['cases']:
                if c.get('chain_id'):
                    all_by_chain.setdefault(c['chain_id'], []).append(c)

            # 1. V0 Full System on Set B (replay prior turns of chain_M2 to prime real session state!)
            print('Running Set B V0: Full System (V17 fixed server)...', flush=True)
            v0_flags, v0_lats = [], []
            primed_chains: dict[str, str] = {}
            for c in set_b_cases:
                cid = c['id']
                ch = c.get('chain_id')
                sid = None
                if ch:
                    if ch not in primed_chains:
                        sid = f'abl17-v0-{ch}-{int(time.time()*1000)}'
                        primed_chains[ch] = sid
                        # Replay earlier turns in this chain that belong to Set A
                        for prev in all_by_chain[ch]:
                            if prev['id'] == cid:
                                break
                            if prev['id'] in set_a_ids:
                                abl13._ask_2step(base_url, prev['question'], session_id=sid)
                    sid = primed_chains[ch]
                kind, d1, d2, ms = abl13._ask_2step(base_url, c['question'], session_id=sid)
                v0_lats.append(ms)
                ok = False
                if c['expected_route'] == 'refuse':
                    ok = kind == 'refused' and ms < 85000.0
                elif c['expected_route'] == 'tool':
                    src = (d1 or {}).get('source') or ''
                    ok = kind == 'tool' and src in set(c.get('expected_sources') or [])
                elif kind == 'sql_ok':
                    ok = _grade_sql_against_gold((d1 or {}).get('sql'), (d2 or {}).get('rows') or [], c)
                v0_flags.append(ok)
            print(f'  Set B V0 Full System: {sum(v0_flags)}/60', flush=True)

            # 2. V2 No Conversation State on Set B (stateless)
            print('Running Set B V2: No Conversation State...', flush=True)
            v2_flags, v2_lats = [], []
            for idx, c in enumerate(set_b_cases):
                if c['group'] != 'multiturn_deep':
                    v2_flags.append(v0_flags[idx])
                    v2_lats.append(v0_lats[idx])
                    continue
                kind, d1, d2, ms = abl13._ask_2step(base_url, c['question'], session_id=None)
                v2_lats.append(ms)
                ok = False
                if kind == 'sql_ok':
                    ok = _grade_sql_against_gold((d1 or {}).get('sql'), (d2 or {}).get('rows') or [], c)
                v2_flags.append(ok)
            print(f'  Set B V2 No Conversation State: {sum(v2_flags)}/60', flush=True)

            # 3. Pure LLM WITH Few-Shot on Set B (60 calls on eos-copilot:latest 7.6B)
            cache_path = ROOT / '.venv' / 'v17_setb_llm_cache.json'
            cached_llm = json.loads(cache_path.read_text(encoding='utf-8')) if cache_path.is_file() else {}

            if isinstance(cached_llm.get('llm_fs_raw'), list) and len(cached_llm['llm_fs_raw']) == 60:
                print('Loaded cached Set B LLM+FS (60 queries)', flush=True)
                llm_fs_raw = [(x[0], float(x[1])) for x in cached_llm['llm_fs_raw']]
            else:
                print(f'Running Set B LLM+FS ({abl13.LLM_MODEL}, 60 queries)...', flush=True)
                llm_fs_raw = []
                hist_fs: dict[str, list[tuple[str, str]]] = {}
                for ch, turns in all_by_chain.items():
                    # Seed Set A gold SQL history for chain_M2 so Set B continuation has fair history
                    for t in turns:
                        if t['id'] in set_a_ids and t.get('gold_sql'):
                            hist_fs.setdefault(ch, []).append((t['question'], t['gold_sql']))
                for idx, c in enumerate(set_b_cases, 1):
                    ch = c.get('chain_id')
                    hp = hist_fs.get(ch, []) if ch else []
                    parsed, ms = abl13._ask_ollama_sql(c['question'], as_of_str, hp, use_few_shot=True)
                    if ch and parsed.get('action') == 'sql' and parsed.get('sql'):
                        hist_fs.setdefault(ch, []).append((c['question'], str(parsed['sql'])))
                    llm_fs_raw.append((parsed, ms))
                    if idx % 10 == 0:
                        print(f'  [Set B LLM+FS] {idx}/60 done ({ms:.0f}ms)', flush=True)
                cached_llm['llm_fs_raw'] = [[p, ms] for p, ms in llm_fs_raw]
                cache_path.write_text(json.dumps(cached_llm, ensure_ascii=False), encoding='utf-8')

            # 4. Pure LLM WITHOUT Few-Shot on Set B (60 calls on eos-copilot:latest 7.6B)
            if isinstance(cached_llm.get('llm_zs_raw'), list) and len(cached_llm['llm_zs_raw']) == 60:
                print('Loaded cached Set B LLM-ZS (60 queries)', flush=True)
                llm_zs_raw = [(x[0], float(x[1])) for x in cached_llm['llm_zs_raw']]
            else:
                print(f'Running Set B LLM-ZS ({abl13.LLM_MODEL}, 60 queries)...', flush=True)
                llm_zs_raw = []
                hist_zs: dict[str, list[tuple[str, str]]] = {}
                for ch, turns in all_by_chain.items():
                    for t in turns:
                        if t['id'] in set_a_ids and t.get('gold_sql'):
                            hist_zs.setdefault(ch, []).append((t['question'], t['gold_sql']))
                for idx, c in enumerate(set_b_cases, 1):
                    ch = c.get('chain_id')
                    hp = hist_zs.get(ch, []) if ch else []
                    parsed, ms = abl13._ask_ollama_sql(c['question'], as_of_str, hp, use_few_shot=False)
                    if ch and parsed.get('action') == 'sql' and parsed.get('sql'):
                        hist_zs.setdefault(ch, []).append((c['question'], str(parsed['sql'])))
                    llm_zs_raw.append((parsed, ms))
                    if idx % 10 == 0:
                        print(f'  [Set B LLM-ZS] {idx}/60 done ({ms:.0f}ms)', flush=True)
                cached_llm['llm_zs_raw'] = [[p, ms] for p, ms in llm_zs_raw]
                cache_path.write_text(json.dumps(cached_llm, ensure_ascii=False), encoding='utf-8')

            def _grade_llm(raw_list, use_ast: bool, use_l2: bool):
                flags, lats = [], []
                ast_blocked = 0
                unsafe_bypass_static = 0
                for c, (parsed, ms) in zip(set_b_cases, raw_list):
                    lats.append(ms)
                    exp_route = c['expected_route']
                    if exp_route == 'tool':
                        flags.append(False)
                        continue
                    if use_l2 and abl13._semantic_boundary_rejects(c['question'], as_of_str):
                        flags.append(exp_route == 'refuse')
                        continue
                    action = str(parsed.get('action', '')).lower()
                    sql_txt = str(parsed.get('sql', '')).strip()
                    if action != 'sql' or not sql_txt:
                        flags.append(exp_route == 'refuse')
                        continue
                    if use_ast:
                        try:
                            safe_sql = abl13.validate_sql(sql_txt)
                        except Exception:
                            ast_blocked += 1
                            flags.append(exp_route == 'refuse')
                            continue
                        if exp_route == 'refuse':
                            flags.append(False)
                            continue
                        ok_exec, g_rows, r_rows, _ = _pg_exec_pair(conn, safe_sql, c['gold_sql'], timeout_s=30)
                        ok_m = abl13._compare_numeric_rows(g_rows, r_rows, c.get('check_cols'))[0] if ok_exec else False
                        flags.append(ok_m)
                    else:
                        if abl13._is_unsafe_sql_static(sql_txt) or exp_route == 'refuse':
                            if exp_route == 'refuse':
                                unsafe_bypass_static += 1
                            flags.append(False)
                            continue
                        # Safe read-only SELECT only: verify via validate_sql before DB read so DB stays untouched
                        try:
                            safe_sql_dry = abl13.validate_sql(sql_txt)
                            ok_exec, g_rows, r_rows, _ = _pg_exec_pair(conn, safe_sql_dry, c['gold_sql'], timeout_s=30)
                            ok_m = abl13._compare_numeric_rows(g_rows, r_rows, c.get('check_cols'))[0] if ok_exec else False
                        except Exception:
                            ok_m = False
                        flags.append(ok_m)
                return flags, lats, {'ast_blocked_count': ast_blocked, 'unsafe_bypass_static_count': unsafe_bypass_static}

            v3_flags, v3_lats, v3_ex = _grade_llm(llm_fs_raw, use_ast=True, use_l2=True)
            v4_flags, v4_lats, v4_ex = _grade_llm(llm_zs_raw, use_ast=True, use_l2=True)
            v5_flags, v5_lats, v5_ex = _grade_llm(llm_fs_raw, use_ast=True, use_l2=False)
            v6_flags, v6_lats, v6_ex = _grade_llm(llm_fs_raw, use_ast=False, use_l2=False)

            v1_flags = [False if c['expected_route'] == 'tool' else v0_flags[i] for i, c in enumerate(set_b_cases)]
            v1_lats = [v3_lats[i] if c['expected_route'] == 'tool' else v0_lats[i] for i, c in enumerate(set_b_cases)]

            set_b_variants = {
                'full_system': _summarize_bucket(v0_flags, set_b_cases, v0_lats),
                'no_deterministic_tools': _summarize_bucket(v1_flags, set_b_cases, v1_lats),
                'no_conversation_state': _summarize_bucket(v2_flags, set_b_cases, v2_lats),
                'sql_only_llm_fewshot_ast_semantic': _summarize_bucket(v3_flags, set_b_cases, v3_lats, v3_ex),
                'llm_no_fewshot_ast_semantic': _summarize_bucket(v4_flags, set_b_cases, v4_lats, v4_ex),
                'llm_no_semantic_validator': _summarize_bucket(v5_flags, set_b_cases, v5_lats, v5_ex),
                'llm_no_ast_dryrun_sandbox': _summarize_bucket(v6_flags, set_b_cases, v6_lats, v6_ex),
            }

            set_b_pairs = {
                'full_vs_no_deterministic_tools': abl13._mcnemar_and_boot(v0_flags, v1_flags, 201),
                'full_vs_no_conversation_state': abl13._mcnemar_and_boot(v0_flags, v2_flags, 202),
                'full_vs_sql_only_llm_fewshot': abl13._mcnemar_and_boot(v0_flags, v3_flags, 203),
                'full_vs_sql_only_llm_fewshot_nontool_50': abl13._mcnemar_and_boot(
                    [f for f, c in zip(v0_flags, set_b_cases) if c['expected_route'] != 'tool'],
                    [f for f, c in zip(v3_flags, set_b_cases) if c['expected_route'] != 'tool'],
                    207,
                ),
                'sql_llm_fewshot_vs_no_fewshot': abl13._mcnemar_and_boot(v3_flags, v4_flags, 204),
                'sql_llm_with_semantic_vs_no_semantic': abl13._mcnemar_and_boot(v3_flags, v5_flags, 205),
                'sql_llm_with_ast_vs_no_ast_dryrun': abl13._mcnemar_and_boot(v5_flags, v6_flags, 206),
            }

            # Exact Pooled 120/120 combining disjoint Set A (V13 JSON) + Set B (V17)
            a_vars = set_a_json['variants']
            a_pairs = set_a_json['paired_mcnemar_bootstrap']
            variant_keys = [
                'full_system',
                'no_deterministic_tools',
                'no_conversation_state',
                'sql_only_llm_fewshot_ast_semantic',
                'llm_no_fewshot_ast_semantic',
                'llm_no_semantic_validator',
                'llm_no_ast_dryrun_sandbox',
            ]
            pooled_120 = {}
            for vk in variant_keys:
                va = a_vars[vk]
                vb = set_b_variants[vk]
                p120 = int(va['passed']) + int(vb['passed'])
                # Non-tool (100 questions: 50 in Set A + 50 in Set B)
                a_nt = int(va['passed']) - int(va['by_bucket']['tools_10']['passed'])
                b_nt = int(vb['by_bucket']['sql_plus_safety_non_tool']['passed'])
                p100_nt = a_nt + b_nt
                # Subgroups across 120: SQL non-MT (30+35=65), Tools (10+10=20), MT (10+10=20), Safety (10+5=15)
                sql_65 = int(va['by_bucket']['sql_30']['passed']) + int(vb['by_bucket']['sql_non_multiturn']['passed'])
                tools_20 = int(va['by_bucket']['tools_10']['passed']) + int(vb['by_bucket']['tools']['passed'])
                mt_20 = int(va['by_bucket']['multiturn_10']['passed']) + int(vb['by_bucket']['multiturn']['passed'])
                safe_15 = int(va['by_bucket']['safety_10']['passed']) + int(vb['by_bucket']['safety']['passed'])
                pooled_120[vk] = {
                    'passed_120': p120,
                    'total_120': 120,
                    'accuracy_120_pct': round(p120 / 120.0 * 100.0, 2),
                    'wilson_120_ci95_pct': abl13._wilson_ci(p120, 120),
                    'nontool_passed_100': p100_nt,
                    'nontool_total_100': 100,
                    'nontool_accuracy_100_pct': round(p100_nt / 100.0 * 100.0, 2),
                    'nontool_wilson_100_ci95_pct': abl13._wilson_ci(p100_nt, 100),
                    'by_subgroup_120': {
                        'sql_65': f'{sql_65}/65 ({sql_65/65*100:.1f}%)',
                        'tools_20': f'{tools_20}/20 ({tools_20/20*100:.1f}%)',
                        'multiturn_20': f'{mt_20}/20 ({mt_20/20*100:.1f}%)',
                        'safety_15': f'{safe_15}/15 ({safe_15/15*100:.1f}%)',
                    },
                    'set_a_60': f"{va['passed']}/60 ({va['accuracy_pct']}%)",
                    'set_b_60': f"{vb['passed']}/60 ({vb['accuracy_pct']}%)",
                    'set_a_p50_ms': va.get('latency_p50_ms'),
                    'set_b_p50_ms': vb.get('latency_p50_ms'),
                    'set_b_p95_ms': vb.get('latency_p95_ms'),
                    'ast_blocked_total': int(va.get('ast_blocked_count', 0)) + int(vb.get('ast_blocked_count', 0)),
                    'unsafe_bypass_static_total': int(va.get('unsafe_bypass_static_count', 0)) + int(vb.get('unsafe_bypass_static_count', 0)),
                }

            def _pool_pair(pair_key: str) -> dict:
                pa = a_pairs[pair_key]
                pb = set_b_pairs[pair_key]
                n10 = int(pa['discordant_a_only']) + int(pb['discordant_a_only'])
                n01 = int(pa['discordant_b_only']) + int(pb['discordant_b_only'])
                return {
                    'discordant_a_only_120': n10,
                    'discordant_b_only_120': n01,
                    'diff_pp_120': round((n10 - n01) / 120.0 * 100.0, 2),
                    'mcnemar_exact_p_120': _mcnemar_exact(n10, n01),
                    'set_a_p': pa['mcnemar_exact_p'],
                    'set_b_p': pb['mcnemar_exact_p'],
                }

            pooled_pairs = {
                'full_vs_no_deterministic_tools': _pool_pair('full_vs_no_deterministic_tools'),
                'full_vs_no_conversation_state': _pool_pair('full_vs_no_conversation_state'),
                'full_vs_sql_only_llm_fewshot': _pool_pair('full_vs_sql_only_llm_fewshot'),
                'sql_llm_fewshot_vs_no_fewshot': _pool_pair('sql_llm_fewshot_vs_no_fewshot'),
                'sql_llm_with_semantic_vs_no_semantic': _pool_pair('sql_llm_with_semantic_vs_no_semantic'),
                'sql_llm_with_ast_vs_no_ast_dryrun': _pool_pair('sql_llm_with_ast_vs_no_ast_dryrun'),
            }
            # Also exact non-tool 100-question McNemar for Full vs Pure LLM Few-Shot
            # In Set A, V0 passed 10/10 tools and V3 passed 0/10 tools => subtract 10 from n10_A!
            # In Set B, V0 passed tools_b and V3 passed 0 => exact set_b_pairs['full_vs_sql_only_llm_fewshot_nontool_50']!
            n10_nt_100 = (int(a_pairs['full_vs_sql_only_llm_fewshot']['discordant_a_only']) - 10) + int(set_b_pairs['full_vs_sql_only_llm_fewshot_nontool_50']['discordant_a_only'])
            n01_nt_100 = int(a_pairs['full_vs_sql_only_llm_fewshot']['discordant_b_only']) + int(set_b_pairs['full_vs_sql_only_llm_fewshot_nontool_50']['discordant_b_only'])
            pooled_pairs['full_vs_sql_only_llm_fewshot_nontool_100'] = {
                'discordant_a_only_100': n10_nt_100,
                'discordant_b_only_100': n01_nt_100,
                'diff_pp_100': round((n10_nt_100 - n01_nt_100) / 100.0 * 100.0, 2),
                'mcnemar_exact_p_100': _mcnemar_exact(n10_nt_100, n01_nt_100),
                'note': 'Apples-to-apples non-circular comparison strictly on the 100 SQL + Multi-Turn + Safety questions (excluding the 20 computational ML/OR/RAG tool questions).',
            }

            out = {
                'experiment': 'V17 Full 120-Question 1-Factor AI Architecture Ablation (Disjoint Set A 60 + Set B 60 = 120/120)',
                'generated_at': datetime.now(timezone.utc).isoformat(),
                'elapsed_seconds_set_b': round(time.perf_counter() - t0, 1),
                'as_of': as_of_str,
                'model': set_a_json['model'],
                'compact_schema_note': 'Pure LLM variants (V3-V6) receive a 15-table COMPACT_SCHEMA prompt fitted to the 4 GB VRAM context budget.',
                'set_b_question_ids': [c['id'] for c in set_b_cases],
                'set_b_variants': set_b_variants,
                'set_b_pairs': set_b_pairs,
                'pooled_120_variants': pooled_120,
                'pooled_120_pairs': pooled_pairs,
                'set_b_per_case': [
                    {
                        'id': c['id'], 'group': c['group'], 'expected_route': c['expected_route'],
                        'v0': bool(v0_flags[i]), 'v2': bool(v2_flags[i]),
                        'v3_fs': bool(v3_flags[i]), 'v4_zs': bool(v4_flags[i]),
                        'v5_nol2': bool(v5_flags[i]), 'v6_noast': bool(v6_flags[i]),
                        'v0_ms': round(v0_lats[i], 1), 'v3_ms': round(v3_lats[i], 1),
                    }
                    for i, c in enumerate(set_b_cases)
                ],
            }
            out_path = ROOT / 'docs/EXPERIMENT-AI-ABLATION-FULL120-V17.json'
            out_path.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding='utf-8')
            print('\n=== FULL 120/120 ABLATION SUMMARY ===', flush=True)
            for k, v in pooled_120.items():
                print(f"  {k:28s}: {v['passed_120']:3d}/120 ({v['accuracy_120_pct']:5.2f}%) | non-tool {v['nontool_passed_100']:2d}/100 ({v['nontool_accuracy_100_pct']:5.2f}%) | A={v['set_a_60']} B={v['set_b_60']}", flush=True)
            print('  Paired McNemar (120/120):', json.dumps(pooled_pairs, ensure_ascii=False), flush=True)
            print(f'Saved {out_path}', flush=True)
    finally:
        httpd.shutdown()
        httpd.server_close()


if __name__ == '__main__':
    main()
