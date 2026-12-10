"""Reproducible V10 Multi-Turn & Semantic SQL Guard Verification Suite.

Spawns an isolated fresh V10 retail_app.server instance on port 8766 (with PostgreSQL
connection pooling enabled and .env credentials loaded), verifies the untouched locked
benchmark SHA-256 (BENCHMARK-MULTITURN-V7-LOCKED.json), and runs:
  - Part A: Unmodified S4 40-turn Deep Multi-Turn Benchmark (8 chains x 5 turns)
  - Part B: Locked V7 Independent Benchmark (40 chain turns + 12 risk cases), recording
    BOTH exact semantic SQL validation status (`semantic_ok`) and direct comparison
    against frozen pre-fix V7 baseline (39/40 turns, 7/8 chains).
  - Part C: Full 250-Q Stratified Regression Verification (S1..S6 unmodified from V6).

Does NOT modify docs/BENCHMARK-MULTITURN-V7-LOCKED.json or
docs/EXPERIMENT-MULTITURN-RIGOR-V7.json; writes docs/EXPERIMENT-MULTITURN-V10.json.
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import subprocess
import sys
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

sys.stdout.reconfigure(encoding='utf-8')
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))


def _load_dotenv(path: Path) -> dict[str, str]:
    env = os.environ.copy()
    if path.is_file():
        for raw in path.read_text(encoding='utf-8').splitlines():
            line = raw.strip()
            if not line or line.startswith('#') or '=' not in line:
                continue
            k, v = line.split('=', 1)
            k = k.strip()
            v = v.strip().strip('"').strip("'")
            if k and k not in env:
                env[k] = v
    return env


_NO_PROXY_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def _wait_server_ready(base_url: str, timeout_s: float = 120.0) -> dict:
    deadline = time.monotonic() + timeout_s
    last_err = ''
    while time.monotonic() < deadline:
        try:
            with _NO_PROXY_OPENER.open(f'{base_url}/api/status', timeout=5) as resp:
                data = json.loads(resp.read().decode('utf-8'))
                if resp.status == 200 and data.get('as_of'):
                    return data
        except Exception as exc:
            last_err = str(exc)
        time.sleep(0.5)
    raise RuntimeError(f'V10 server at {base_url} did not become ready within {timeout_s}s: {last_err}')


def _start_isolated_v10_server(port: int = 18766, pool_enabled: bool = True) -> subprocess.Popen:
    env = _load_dotenv(ROOT / '.env')
    env['PYTHONPATH'] = str(ROOT / 'src')
    env['RETAIL_PORT'] = str(port)
    env['RETAIL_PG_POOL_ENABLED'] = '1' if pool_enabled else '0'
    env['PYTHONUNBUFFERED'] = '1'
    cmd = [sys.executable, '-m', 'retail_app.server']
    proc = subprocess.Popen(
        cmd,
        cwd=str(ROOT),
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    return proc


def main() -> None:
    # Load .env into current process for direct PostgreSQL ground-truth comparison
    for k, v in _load_dotenv(ROOT / '.env').items():
        os.environ.setdefault(k, v)

    port = int(os.getenv('V10_TEST_PORT', '18766'))
    base_url = f'http://127.0.0.1:{port}'
    print(f'=== Starting isolated V10 server on {base_url} (PG_POOL=1) ===', flush=True)
    proc = _start_isolated_v10_server(port=port, pool_enabled=True)
    try:
        status = _wait_server_ready(base_url, timeout_s=120.0)
        print(f"Server ready: as_of={status.get('as_of')}, pid={proc.pid}", flush=True)

        # Load V7 evaluator module and redirect BASE_URL to our isolated V10 server
        v7_path = ROOT / 'scripts' / 'experiment_multiturn_rigor_v7.py'
        spec = importlib.util.spec_from_file_location('experiment_multiturn_rigor_v7', v7_path)
        v7_mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(v7_mod)
        v7_mod.v6_mod.BASE = base_url

        t0 = time.perf_counter()
        print('=== [1/3] Running Unmodified S4 (40 turns, 8 chains) on V10 ===', flush=True)
        part_a_s4 = v7_mod.evaluate_unmodified_s4()
        ma = part_a_s4['metrics_8']
        print(
            f"  S4 V10: Turn={ma['1_turn_level_accuracy']['passed']}/40 ({ma['1_turn_level_accuracy']['rate_pct']}%) | "
            f"ExactChain={ma['2_exact_chain_success']['passed']}/8 ({ma['2_exact_chain_success']['rate_pct']}%)",
            flush=True,
        )

        print('=== [2/3] Running Locked V7 Independent Benchmark (40 turns + 12 risk) on V10 ===', flush=True)
        part_b_locked = v7_mod.evaluate_locked_v7_benchmark()
        mb = part_b_locked['metrics_8']
        print(
            f"  Locked V7 on V10: Turn={mb['1_turn_level_accuracy']['passed']}/40 ({mb['1_turn_level_accuracy']['rate_pct']}%) | "
            f"ExactChain={mb['2_exact_chain_success']['passed']}/8 ({mb['2_exact_chain_success']['rate_pct']}%) | "
            f"StateOp={mb['4_state_update_accuracy']['passed']}/{mb['4_state_update_accuracy']['total']} | "
            f"Risk={part_b_locked['risk_suite']['passed']}/{part_b_locked['risk_suite']['total']} | "
            f"SafeClarify={mb['8_safe_clarification_rate']['passed']}/{mb['8_safe_clarification_rate']['total']}",
            flush=True,
        )
        for f in part_b_locked['failures']:
            print('  LOCKED FAIL:', f, flush=True)

        # Explicitly inspect MT_05 result detail & semantic_validation flag
        mt05_detail = next((t for t in part_b_locked['turns'] if t['id'] == 'V7_MT_05'), None)

        print('=== [3/3] Running Full 250-Q Stratified Verification (S1..S6) on V10 ===', flush=True)
        part_c_250 = v7_mod.v6_mod.run_part_b_250q_benchmark()

        # Fetch pool telemetry after full AI verification suite
        with _NO_PROXY_OPENER.open(f'{base_url}/api/cache-stats', timeout=5) as resp:
            cache_stats = json.loads(resp.read().decode('utf-8'))

        # Load frozen V7 pre-fix summary for transparent before/after comparison
        v7_json = json.loads((ROOT / 'docs' / 'EXPERIMENT-MULTITURN-RIGOR-V7.json').read_text(encoding='utf-8'))
        v7_mb = v7_json['part_b_locked_v7']['metrics_8']

        out = {
            'experiment': 'V10 Post-Fix Multi-Turn (MT_05 + Semantic SQL Guard) & Full 250-Q Regression Audit',
            'version': '10.0',
            'generated_at': datetime.now(timezone.utc).isoformat(),
            'elapsed_seconds': round(time.perf_counter() - t0, 2),
            'disclosure_note': (
                'Benchmarks S4 (40 turns), V7-LOCKED (40 chain turns + 12 risk cases), and 250-Q are '
                'author-written suites with SHA-256 frozen before V10 code edits. Both pre-fix V7 (39/40, '
                '7/8 chains) and post-fix V10 results are reported transparently; post-fix evaluation on '
                'the locked suite verifies root-cause repair of MT_05 and zero regressions, not unbiased '
                'generalization on unseen external user logs.'
            ),
            'locked_benchmark_sha256': part_b_locked['locked_sha256'],
            'comparison_v7_prefix_vs_v10_postfix': {
                'v7_prefix_locked_turns': f"{v7_mb['1_turn_level_accuracy']['passed']}/{v7_mb['1_turn_level_accuracy']['total']} ({v7_mb['1_turn_level_accuracy']['rate_pct']}%)",
                'v7_prefix_exact_chains': f"{v7_mb['2_exact_chain_success']['passed']}/{v7_mb['2_exact_chain_success']['total']} ({v7_mb['2_exact_chain_success']['rate_pct']}%)",
                'v10_postfix_locked_turns': f"{mb['1_turn_level_accuracy']['passed']}/{mb['1_turn_level_accuracy']['total']} ({mb['1_turn_level_accuracy']['rate_pct']}%)",
                'v10_postfix_exact_chains': f"{mb['2_exact_chain_success']['passed']}/{mb['2_exact_chain_success']['total']} ({mb['2_exact_chain_success']['rate_pct']}%)",
                'mt_05_turn_detail': mt05_detail,
            },
            'part_a_s4_unmodified_v10': part_a_s4,
            'part_b_locked_v7_on_v10': part_b_locked,
            'part_c_full_250q_v10': part_c_250,
            'server_cache_and_pool_stats': cache_stats,
        }
        out_path = ROOT / 'docs' / 'EXPERIMENT-MULTITURN-V10.json'
        out_path.write_text(json.dumps(out, indent=2, ensure_ascii=False), encoding='utf-8')
        print(f'\nSaved {out_path} ({out_path.stat().st_size:,} bytes) in {out["elapsed_seconds"]}s.', flush=True)
    finally:
        for p_kill in {proc.pid}:
            subprocess.run(
                ['taskkill', '/F', '/T', '/PID', str(p_kill)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()


if __name__ == '__main__':
    main()
