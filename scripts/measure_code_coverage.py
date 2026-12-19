"""Measure exact statement-level line coverage of core src/retail_app/ modules
while running the full unittest discovery suite.
Uses Python 3.12+ sys.monitoring (PEP 669) for near-zero-overhead exact line hits
combined with ast executable-statement counting (excluding docstrings).
"""

from __future__ import annotations

import ast
import json
import os
import sys
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path

sys.stdout.reconfigure(encoding='utf-8')
ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = ROOT / 'src'
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(SRC_DIR))


def _executable_lines(py_path: Path) -> set[int]:
    """Return set of line numbers belonging to executable statements in py_path (excluding docstrings)."""
    src = py_path.read_text(encoding='utf-8')
    tree = ast.parse(src, filename=str(py_path))
    lines: set[int] = set()

    docstring_nodes: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            if node.body and isinstance(node.body[0], ast.Expr):
                val = node.body[0].value
                if isinstance(val, ast.Constant) and isinstance(val.value, str):
                    docstring_nodes.add(id(node.body[0]))

    stmt_types = (
        ast.Assign, ast.AugAssign, ast.AnnAssign, ast.Return, ast.Delete,
        ast.Raise, ast.Assert, ast.Import, ast.ImportFrom, ast.Global, ast.Nonlocal,
        ast.Expr, ast.Pass, ast.Break, ast.Continue, ast.If, ast.For, ast.AsyncFor,
        ast.While, ast.With, ast.AsyncWith, ast.Try, ast.ExceptHandler,
        ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Yield, ast.YieldFrom,
    )
    for node in ast.walk(tree):
        if isinstance(node, stmt_types) and id(node) not in docstring_nodes:
            lineno = getattr(node, 'lineno', None)
            if lineno is not None:
                lines.add(int(lineno))
    return lines


def main() -> None:
    env_path = ROOT / '.env'
    if env_path.exists():
        for line in env_path.read_text(encoding='utf-8-sig').splitlines():
            if '=' in line and not line.strip().startswith('#'):
                k, v = line.split('=', 1)
                os.environ.setdefault(k.strip(), v.strip())
    os.environ['PYTHONPATH'] = f'{SRC_DIR}{os.pathsep}{ROOT}'
    os.environ.setdefault('TEST_DATABASE_URL', 'dbname=postgres')
    t0 = time.perf_counter()

    src_prefix = str(SRC_DIR.resolve()).lower()
    hit_by_file: dict[str, set[int]] = {}
    tool_id = sys.monitoring.COVERAGE_ID
    sys.monitoring.use_tool_id(tool_id, 'retail_app_coverage')

    def _on_line(code, line_number):
        fn = code.co_filename
        fn_low = fn.lower()
        if fn_low.startswith(src_prefix):
            s = hit_by_file.get(fn_low)
            if s is None:
                s = set()
                hit_by_file[fn_low] = s
            s.add(line_number)
        return sys.monitoring.DISABLE

    sys.monitoring.register_callback(tool_id, sys.monitoring.events.LINE, _on_line)
    sys.monitoring.set_events(tool_id, sys.monitoring.events.LINE)

    try:
        loader = unittest.TestLoader()
        suite = loader.discover(start_dir=str(ROOT / 'tests'), pattern='test_*.py')
        runner = unittest.TextTestRunner(verbosity=1, stream=sys.stdout)
        res = runner.run(suite)
    finally:
        sys.monitoring.set_events(tool_id, 0)
        sys.monitoring.free_tool_id(tool_id)

    suite_summary = {
        'test_files': len(sorted((ROOT / 'tests').glob('test_*.py'))),
        'tests_run': res.testsRun,
        'failures': len(res.failures),
        'errors': len(res.errors),
        'skipped': len(res.skipped),
        'was_successful': res.wasSuccessful(),
    }

    target_modules = [
        'src/retail_app/forecast.py',
        'src/retail_app/forecast_models.py',
        'src/retail_app/ml_dl_forecast.py',
        'src/retail_app/panel_forecast.py',
        'src/retail_app/rl_inventory.py',
        'src/retail_app/customer_clv.py',
        'src/retail_app/conversation_state.py',
        'src/retail_app/sql_chat.py',
        'src/retail_app/assistant.py',
        'src/retail_app/db_pool.py',
        'src/retail_app/server.py',
        'src/retail_app/queries.py',
    ]

    module_rows = []
    tot_exec = 0
    tot_hit = 0
    for rel in target_modules:
        p = (ROOT / rel).resolve()
        if not p.exists():
            continue
        exec_lines = _executable_lines(p)
        hit_lines = hit_by_file.get(str(p).lower(), set())
        covered = exec_lines & hit_lines
        n_exec = len(exec_lines)
        n_cov = len(covered)
        pct = round(n_cov / max(1, n_exec) * 100.0, 1)
        tot_exec += n_exec
        tot_hit += n_cov
        module_rows.append({
            'module': rel,
            'executable_statements': n_exec,
            'covered_statements': n_cov,
            'line_coverage_pct': pct,
        })

    all_retail_exec = 0
    all_retail_cov = 0
    for p in sorted((SRC_DIR / 'retail_app').glob('*.py')):
        if p.name == '__init__.py':
            continue
        el = _executable_lines(p.resolve())
        hl = hit_by_file.get(str(p.resolve()).lower(), set())
        all_retail_exec += len(el)
        all_retail_cov += len(el & hl)

    report = {
        'experiment': 'Statement-Level Code Coverage Measurement via Python 3.14 sys.monitoring + ast',
        'generated_at': datetime.now(timezone.utc).isoformat(),
        'runtime_seconds': round(time.perf_counter() - t0, 2),
        'test_suite': suite_summary,
        'core_modules_summary': {
            'n_modules': len(module_rows),
            'executable_statements': tot_exec,
            'covered_statements': tot_hit,
            'line_coverage_pct': round(tot_hit / max(1, tot_exec) * 100.0, 1),
        },
        'all_retail_app_summary': {
            'executable_statements': all_retail_exec,
            'covered_statements': all_retail_cov,
            'line_coverage_pct': round(all_retail_cov / max(1, all_retail_exec) * 100.0, 1),
        },
        'modules': module_rows,
        'methodology_note': (
            'Measured in a fresh Python 3.14 process running the complete unittest discovery suite '
            'using PEP 669 sys.monitoring LINE events (DISABLE per hit line for zero-overhead exact line tracking) '
            'cross-referenced against executable AST statement start lines (excluding docstrings).'
        ),
    }

    out_path = ROOT / 'docs' / 'EXPERIMENT-CODE-COVERAGE.json'
    out_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding='utf-8')
    print('\n=== CODE COVERAGE SUMMARY ===')
    for row in module_rows:
        print(f"  {row['module']:38s}: {row['covered_statements']:4d}/{row['executable_statements']:4d} ({row['line_coverage_pct']:5.1f}%)")
    print(f"  {'CORE TOTAL (12 modules)':38s}: {tot_hit:4d}/{tot_exec:4d} ({report['core_modules_summary']['line_coverage_pct']:5.1f}%)")
    print(f"  {'ALL src/retail_app/*.py':38s}: {all_retail_cov:4d}/{all_retail_exec:4d} ({report['all_retail_app_summary']['line_coverage_pct']:5.1f}%)")
    print(f"  Tests: {suite_summary} | Runtime: {report['runtime_seconds']}s")
    if not suite_summary['was_successful'] or suite_summary['skipped'] > 0:
        sys.exit(1)


if __name__ == '__main__':
    main()
