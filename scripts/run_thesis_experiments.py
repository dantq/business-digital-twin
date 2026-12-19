"""Clean stage-based entrypoint to reproduce all thesis experiments and tests.

Organizes the verified experiment runners by thesis chapter without renaming or
modifying the underlying script files or frozen SHA-256 JSON artifact paths:
  - forecast  : Chapter 3.2 ML/DL forecasting, causal imputation & Pinball intervals
  - inventory : Chapter 3.3 Deep RL (PPO / Double-DQN) FEFO perishable inventory & CVaR
  - ai        : Chapter 3.4 hybrid AI assistant, 120-question ablation & fairness audit
  - aux       : Chapter 3.5 LightGBM/XGBoost/PyTorch ResNet CLV benchmark (UCI + Ledger)
  - system    : Chapter 4 integrity, load matrix, sensitivity, coverage & full tests
  - all       : Full sequential suite across all stages

Usage:
  python scripts/run_thesis_experiments.py --list
  python scripts/run_thesis_experiments.py --stage forecast
  python scripts/run_thesis_experiments.py --stage all
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

STAGES: dict[str, list[tuple[str, str]]] = {
    'forecast': [
        ('scripts/experiment_ml_dl_forecast_247.py', '247-series ML/DL forecast, causal imputation & Pinball/Winkler (5 weeks)'),
    ],
    'inventory': [
        ('scripts/experiment_rl_inventory_fefo.py', 'PPO vs Double-DQN vs heuristic FEFO across 1,000 scenarios & 50 real series'),
        ('scripts/experiment_rl_supplemental_ablations.py', 'Per-shelf-life baselines, Pinball-width ablation & strict-cap large-pack audit'),
        ('scripts/experiment_closed_loop_pipeline.py', 'Closed-loop PO -> GR -> FEFO -> double-entry journal sandbox verification'),
    ],
    'ai': [
        ('scripts/experiment_ai_unseen_120_v13.py', 'Single-pass 120-question evaluation (6 capability groups)'),
        ('scripts/experiment_ai_ablation_1factor_v13.py', 'Stratified Set A (60 questions, 7 variants, 7.6B LLM)'),
        ('scripts/experiment_v17_ablation_full120.py', 'Complementary Set B (60 questions) & pooled 120/120 ablation'),
        ('scripts/experiment_ai_llm_optimization.py', 'C3-Opt 7.6B LLM schema linking, dynamic few-shot & EXPLAIN repair (100 non-tool)'),
        ('scripts/experiment_ai_fairness_audit.py', 'V0-no-LLM (120/120), 85 in-schema & 24-table fairness audit'),
        ('scripts/experiment_phd_audit_ablations.py', '20-doc structured IDF ranking & 15 open multi-table stress'),
    ],
    'aux': [
        ('scripts/experiment_ml_dl_clv_uci.py', 'LightGBM, XGBoost & PyTorch ResNet CLV on UCI (4,966) and Ledger (19,999)'),
    ],
    'system': [
        ('scripts/experiment_load_matrix_pooled_v10.py', 'HTTP mixed load 5,000 requests (1-64 threads, pooled+gzip)'),
        ('scripts/measure_code_coverage.py', 'Full unittest discovery (33 files) & Python 3.14 sys.monitoring statement coverage'),
    ],
}


def main() -> int:
    parser = argparse.ArgumentParser(description='Run organized thesis experiment stages.')
    parser.add_argument('--stage', choices=[*STAGES.keys(), 'all'], default='all')
    parser.add_argument('--list', action='store_true', help='Print commands per stage without executing.')
    args = parser.parse_args()

    selected = list(STAGES.keys()) if args.stage == 'all' else [args.stage]
    if args.list:
        for st in selected:
            print(f'[{st}]')
            for script_rel, desc in STAGES[st]:
                print(f'  {sys.executable} {script_rel}  # {desc}')
        return 0

    env = os.environ.copy()
    env.setdefault('PYTHONPATH', str(ROOT / 'src'))
    env.setdefault('TEST_DATABASE_URL', 'dbname=twin')

    for st in selected:
        print(f'=== STAGE: {st} ===', flush=True)
        for script_rel, desc in STAGES[st]:
            print(f'-> Running {script_rel} ({desc})...', flush=True)
            rc = subprocess.call([sys.executable, str(ROOT / script_rel)], cwd=str(ROOT), env=env)
            if rc != 0:
                print(f'FAILED ({rc}): {script_rel}', file=sys.stderr, flush=True)
                return rc
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
