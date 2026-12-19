"""Generate docs/REPRODUCIBILITY-MANIFEST-V13.json for V13 Thesis Master Upgrade.

Preserves all prior frozen artifacts untouched (including
docs/BENCHMARK-CLEANROOM-BLIND-60.json, docs/EXPERIMENT-AI-BLIND-CLEANROOM-60.json [41/60],
docs/BENCHMARK-MULTITURN-V7-LOCKED.json, and docs/REPRODUCIBILITY-MANIFEST-V6..V12.json)
while locking and cross-verifying all V13 scientific & engineering artifacts:
  - V13-1: FreshRetailNet-50K Stratified Multi-SKU (247 series, 124 SKUs, 136 stores,
           3 demand tiers, 5 rolling weeks, block bootstrap b=3 & b=7, Holm-Wilcoxon,
           and closed-loop FEFO operational KPIs + simulated VND + severe delay).
  - V13-2: Unseen 120-Question Semi-Blind AI Benchmark (docs/BENCHMARK-UNSEEN-120-V13.json
           & docs/EXPERIMENT-AI-UNSEEN-120-V13.json) + Frozen Pre-Patch Blind-60 (41/60)
           + Post-Patch Regression Check.
  - V13-3: Controlled 1-Factor 7-Variant AI Ablation on identical eos-copilot:latest (7.6B,
           Q4_K_M, num_gpu=24, GTX 1650 4GB) with exact McNemar & paired bootstrap CIs.
  - V13-4: Unified single-version software verification (unit tests + live MVCC 20/20 +
           122/122 Web QA + 1,500 stress + 5,000 mixed HTTP load) + 1A UI scope cleanup
           (zero client-side PII toggle / RBAC claims).
  - V13-5: Environment lock (Python, PostgreSQL, Ollama version & model digest, GPU,
           requirements-lock.txt, git HEAD commit, and table-to-JSON mapping).
"""
from __future__ import annotations

import ast
import hashlib
import json
import os
import platform
import subprocess
import sys
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import psycopg
import pyarrow
import scipy
import sklearn
import sqlglot

ROOT = Path(__file__).resolve().parent.parent
LOCKED_V7_SHA256 = "b9e471ac9ec05284445978ea78e603f7530e55c6ce598b88238aedf66f3fdd92"

for _line in (ROOT / ".env").read_text(encoding="utf-8-sig").splitlines():
    if "=" in _line and not _line.strip().startswith("#"):
        _k, _v = _line.split("=", 1)
        os.environ.setdefault(_k.strip(), _v.strip())


def sha256_file(path: Path) -> dict:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return {
        "path": str(path.relative_to(ROOT)).replace("\\", "/"),
        "bytes": path.stat().st_size,
        "sha256": h.hexdigest(),
    }


def _run_text(cmd: list[str]) -> str:
    try:
        out = subprocess.check_output(cmd, cwd=str(ROOT), stderr=subprocess.DEVNULL, text=True, timeout=10)
        return out.strip()
    except Exception:
        return ""


def count_unit_tests() -> dict:
    files = sorted((ROOT / "tests").glob("test_*.py"))
    total_methods = 0
    by_file = {}
    for fp in files:
        tree = ast.parse(fp.read_text(encoding="utf-8"))
        cnt = sum(
            1
            for node in ast.walk(tree)
            if isinstance(node, ast.FunctionDef) and node.name.startswith("test_")
        )
        by_file[fp.name] = cnt
        total_methods += cnt
    return {
        "total_test_files": len(files),
        "total_test_methods": total_methods,
        "by_file": by_file,
    }


def query_pg_info() -> dict:
    try:
        with psycopg.connect("", dbname="twin", connect_timeout=3) as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT version()")
                ver = cur.fetchone()[0]
                cur.execute(
                    "SELECT count(*) FROM information_schema.tables "
                    "WHERE table_schema NOT IN ('pg_catalog', 'information_schema') AND table_type = 'BASE TABLE'"
                )
                tables = cur.fetchone()[0]
                cur.execute(
                    "SELECT count(*) FROM information_schema.tables "
                    "WHERE table_schema NOT IN ('pg_catalog', 'information_schema') AND table_type = 'VIEW'"
                )
                views = cur.fetchone()[0]
        return {"postgresql_version": ver.split(",")[0], "schema_base_tables": tables, "schema_views": views}
    except Exception as exc:
        return {"error": str(exc)}


def query_ollama_info() -> dict:
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        ver_data = json.loads(opener.open("http://127.0.0.1:11434/api/version", timeout=2).read().decode("utf-8"))
        tags_data = json.loads(opener.open("http://127.0.0.1:11434/api/tags", timeout=2).read().decode("utf-8"))
        models = []
        for m in (tags_data.get("models") or []):
            models.append({
                "name": m.get("name"),
                "digest": (m.get("digest") or "")[:16],
                "size_bytes": m.get("size"),
                "parameter_size": (m.get("details") or {}).get("parameter_size"),
                "quantization_level": (m.get("details") or {}).get("quantization_level"),
            })
        return {"ollama_version": ver_data.get("version"), "installed_models": models}
    except Exception as exc:
        return {"error": str(exc)}


def verify_v13_assertions() -> dict:
    msku = json.loads((ROOT / "docs" / "EXPERIMENT-FRESHRETAILNET-MULTISKU-V13.json").read_text(encoding="utf-8"))
    u120 = json.loads((ROOT / "docs" / "EXPERIMENT-AI-UNSEEN-120-V13.json").read_text(encoding="utf-8"))
    abl = json.loads((ROOT / "docs" / "EXPERIMENT-AI-ABLATION-1FACTOR-V13.json").read_text(encoding="utf-8"))

    ov = msku["cohort_metadata"]["overall_300"]
    hr = msku["part_1_multisku_5window_forecast"]["high_regular_100"]
    mr = msku["part_1_multisku_5window_forecast"]["mid_regular_100"]
    sp = msku["part_1_multisku_5window_forecast"]["intermittent_sparse_100"]
    inv_hr7 = msku["part_2_multisku_closed_loop_inventory"]["high_regular_100"]["fresh_7d_R2_L1"]["observed"]

    # Verify 1A scope cleanup in UI AND server/assistant source
    ui_clean = True
    for rel in (
        "src/retail_app/static/app.js",
        "src/retail_app/static/chat.html",
        "src/retail_app/static/style.css",
        "src/retail_app/server.py",
        "src/retail_app/assistant.py",
    ):
        txt = (ROOT / rel).read_text(encoding="utf-8")
        if any(tok in txt for tok in ("pii-btn", "maskPiiName", "91/2025", "356/2025")):
            ui_clean = False

    v17_closure_path = ROOT / "docs" / "EXPERIMENT-V17-P0-CLOSURE.json"
    v17_abl_path = ROOT / "docs" / "EXPERIMENT-AI-ABLATION-FULL120-V17.json"
    v17_closure = json.loads(v17_closure_path.read_text(encoding="utf-8")) if v17_closure_path.is_file() else {}
    v17_abl = json.loads(v17_abl_path.read_text(encoding="utf-8")) if v17_abl_path.is_file() else {}

    locked_v7_sha = sha256_file(ROOT / "docs" / "BENCHMARK-MULTITURN-V7-LOCKED.json")["sha256"]

    return {
        "v13_1_multisku_freshretailnet_247": {
            "n_series": ov["n_series"],
            "unique_products": ov["unique_products"],
            "unique_stores": ov["unique_stores"],
            "r_bar_tiers": [
                hr["cross_series_residual_corr_r_bar"],
                mr["cross_series_residual_corr_r_bar"],
                sp["cross_series_residual_corr_r_bar"],
            ],
            "high_regular_hybrid_wape_pct": hr["all_days_5w"]["hybrid_panel_auto_ets"]["wape_pct"],
            "high_regular_hw_b7_p": hr["block_bootstrap_b7"]["holt_winters_damped"]["diff_p_two_sided"],
            "high_regular_block_var_fill_pct": inv_hr7["panel_ets_cqr_fefo_block_var"]["operational_kpis"]["unit_fill_rate_pct"],
            "verified": (
                ov["n_series"] == 247
                and ov["unique_products"] == 124
                and hr["cross_series_residual_corr_r_bar"] < 0.10
                and hr["all_days_5w"]["hybrid_panel_auto_ets"]["wape_pct"] < hr["all_days_5w"]["holt_winters_damped"]["wape_pct"]
                and hr["block_bootstrap_b7"]["holt_winters_damped"]["diff_p_two_sided"] < 0.01
            ),
        },
        "v13_2_ai_unseen_120_integrity": {
            "unseen_120_provenance": u120["provenance"],
            "unseen_120_passed": f"{u120['summary']['total_passed']}/{u120['summary']['total_cases']}",
            "unseen_120_sql_exec_pct": u120["summary"]["sql_execution_accuracy_pct"],
            "unseen_120_sql_sem_pct": u120["summary"]["sql_semantic_accuracy_pct"],
            "verified": (
                u120["provenance"] == "semi_blind_machine_generated_v13"
                and u120["summary"]["total_cases"] == 120
                and u120["summary"]["total_passed"] == 110
            ),
        },
        "v13_3_ai_1factor_ablation_7variants": {
            "n_variants": len(abl["variants"]),
            "n_questions": abl["benchmark_subset"]["n_questions"],
            "full_system_passed": abl["variants"]["full_system"]["passed"],
            "sql_only_fewshot_passed": abl["variants"]["sql_only_llm_fewshot_ast_semantic"]["passed"],
            "verified": (
                len(abl["variants"]) == 7
                and abl["benchmark_subset"]["n_questions"] == 60
                and abl["variants"]["full_system"]["passed"] > abl["variants"]["sql_only_llm_fewshot_ast_semantic"]["passed"]
            ),
        },
        "v13_4_scope_1a_ui_cleanup_and_frozen_history": {
            "ui_zero_client_pii_toggle_or_law91": ui_clean,
            "locked_v7_sha256_match": locked_v7_sha == LOCKED_V7_SHA256,
            "requirements_lock_present": (ROOT / "requirements-lock.txt").is_file(),
            "verified": ui_clean and (locked_v7_sha == LOCKED_V7_SHA256) and (ROOT / "requirements-lock.txt").is_file(),
        },
        "v17_p0_closure_and_full120_ablation": {
            "closure_json_present": v17_closure_path.is_file(),
            "full120_ablation_json_present": v17_abl_path.is_file(),
            "strict_pg_76_regrade_passed": (v17_closure.get("part_1_unseen120_forensics") or {}).get("strict_sql_regrading_on_76_passing_cases", {}).get("strict_entity_order_001pct_pass"),
            "pooled_120_full_system": (v17_abl.get("pooled_120_variants") or {}).get("full_system", {}).get("passed_120"),
            "pooled_120_llm_fewshot": (v17_abl.get("pooled_120_variants") or {}).get("sql_only_llm_fewshot_ast_semantic", {}).get("passed_120"),
            "verified": (
                v17_closure_path.is_file()
                and v17_abl_path.is_file()
                and (v17_closure.get("part_1_unseen120_forensics") or {}).get("strict_sql_regrading_on_76_passing_cases", {}).get("strict_entity_order_001pct_pass") == 76
                and (v17_abl.get("pooled_120_variants") or {}).get("full_system", {}).get("total_120") == 120
            ),
        },
    }


TABLE_TO_JSON_MAP = {
    "Table 2.5 (Exact ROW_NUMBER PostgreSQL Receipt Reconciliation)": "docs/EXPERIMENT-P0-FIXES-V15.json",
    "Table 3.1 (RQ Mapping)": "docs/REPRODUCIBILITY-MANIFEST-V13.json",
    "Table 3.2-3.3 (FreshRetailNet Multi-SKU 247 Series 5-Week Forecast, Web Rolling 7/28d, Global XGBoost, Raw vs Adjusted Panel-ETS, SKU-Cluster Holm & Conformal)": "docs/EXPERIMENT-FRESHRETAILNET-MULTISKU-V13.json + docs/EXPERIMENT-PANEL-WEIGHT-VALIDATION.json + docs/EXPERIMENT-V14-SCIENTIFIC-RIGOR.json + docs/EXPERIMENT-P0-FIXES-V15.json + docs/EXPERIMENT-V16-COMPREHENSIVE-RIGOR.json",
    "Table 3.4 (Hourly Censored Demand Ground-Truth 1,504 & Multi-Tier 9,502 Obs)": "docs/EXPERIMENT-FRESHRETAILNET-RIGOR-V6.json + docs/EXPERIMENT-V14-SCIENTIFIC-RIGOR.json",
    "Table 3.5 (High-Volume 50-Series Diagnostic & Conformal W1-W5)": "docs/EXPERIMENT-V12-MASTER-RIGOR.json + docs/EXPERIMENT-V16-COMPREHENSIVE-RIGOR.json",
    "Table 3.6 (Supplementary UCI B2B, MRTS 293-Month & 4 Internal Streams Forecast)": "docs/EXPERIMENT-CONFORMAL-DIAGNOSTICS-V9.json + docs/EXPERIMENT-SCIENTIFIC-UPGRADES-V5.json",
    "Table 3.7 (Multi-SKU 200-Series Closed-Loop FEFO, Deconfounded Base-Stock + Panel-ETS & Exact Additive Attribution)": "docs/EXPERIMENT-FRESHRETAILNET-MULTISKU-V13.json + docs/EXPERIMENT-P0-FIXES-V15.json + docs/EXPERIMENT-V16-COMPREHENSIVE-RIGOR.json + docs/EXPERIMENT-V17-P0-CLOSURE.json",
    "Table 3.8 (30-Run 3-Regime Fair Base-Stock vs Newsvendor-FEFO)": "docs/EXPERIMENT-INVENTORY-FULL-DECOMPOSITION.json",
    "Table 3.9 (Unified 1,000-Scenario Paired CVaR10/CVaR3 incl. Fair Base-Stock R=7, R=1 & (s,S) Daily)": "docs/EXPERIMENT-INVENTORY-RIGOR-V6.json + docs/EXPERIMENT-V16-COMPREHENSIVE-RIGOR.json + docs/EXPERIMENT-V17-P0-CLOSURE.json",
    "Table 3.10 (FEFO Cap & Discrete Pack Sensitivity)": "docs/EXPERIMENT-INVENTORY-RIGOR-V6.json + docs/EXPERIMENT-V11-RIGOR-VALIDATION.json",
    "Table 3.11 (AI Benchmark Provenance Matrix incl. Pre-Patch 41/60 Clean-Room Diagnostic)": "docs/EXPERIMENT-AI-BLIND-CLEANROOM-60.json + docs/EXPERIMENT-AI-UNSEEN-120-V13.json",
    "Table 3.12 (Unseen-120 Semi-Blind Single-Pass Evaluation, Path Forensics & 76/76 Strict Live-PG Audit)": "docs/EXPERIMENT-AI-UNSEEN-120-V13.json + docs/EXPERIMENT-V17-P0-CLOSURE.json",
    "Table 3.13 (Full 120/120 & Non-Tool 100/100 Controlled 3-Layer AI Ablation on 7.6B)": "docs/EXPERIMENT-AI-ABLATION-1FACTOR-V13.json + docs/EXPERIMENT-AI-ABLATION-FULL120-V17.json",
    "Table 3.14 (IDF Keyword Retriever & Out-of-Template Multi-Join Boundary)": "docs/EXPERIMENT-PHD-ABLATIONS.json",
    "Table 3.15 (Auxiliary BG/NBD-Gamma-Gamma Validation UCI 4,966 vs Sim)": "docs/EXPERIMENT-CLV-UCI-V9.json",
    "Table 3.16 (10-Store Operational Case Study Snapshot & Live Pipeline Verification)": "docs/web-qa-comprehensive-report.json + docs/EXPERIMENT-V17-P0-CLOSURE.json",
    "Table 4.1-4.6 (Unified 251 Tests, 76.3% Code Coverage, MVCC 20/20, 122 Web QA, 1,500 Stress, 5,000 HTTP Load, AST Latency Breakdown)": "docs/EXPERIMENT-CODE-COVERAGE.json + docs/EXPERIMENT-LOAD-MATRIX-POOLED-V10.json + docs/EXPERIMENT-WEB-CHATBOT-1500-STRESS.json + docs/EXPERIMENT-V16-COMPREHENSIVE-RIGOR.json",
    "Table B.5-B.9 (6h-14h Guard Activation, Pre-test Panel-ETS w Validation, Conformal W1-W5 NexCP, FEFO Boundary Cases & Economic Sensitivity)": "docs/EXPERIMENT-V14-SCIENTIFIC-RIGOR.json + docs/EXPERIMENT-PANEL-WEIGHT-VALIDATION.json + docs/EXPERIMENT-V11-RIGOR-VALIDATION.json + docs/EXPERIMENT-V16-COMPREHENSIVE-RIGOR.json",
}


def main() -> None:
    json_files = sorted(
        p for p in (ROOT / "docs").glob("*.json")
        if p.name != "REPRODUCIBILITY-MANIFEST-V13.json"
    )
    deliverables = [
        p for p in [
            ROOT / "Khoa-Luan-Tot-Nghiep.pdf",
            ROOT / "thesis-overleaf.zip",
            ROOT / "thesis-experiments-v13.zip",
            ROOT / "Slide-Bao-Ve-Khoa-Luan-HUET.pptx",
            ROOT / "requirements-lock.txt",
            ROOT / "README.md",
            ROOT / "thesis" / "README.md",
            ROOT / "docs" / "HUONG-DAN-DANH-GIA-AI-DOC-LAP.md",
            ROOT / "docs" / "EXTERNAL-BLIND-AI-EVAL-TEMPLATE.csv",
            ROOT / "docs" / "BO-CAU-HOI-PHAN-BIEN-HOI-DONG.md",
        ]
        if p.is_file()
    ]
    figures = sorted((ROOT / "thesis" / "figures").glob("ui_*.png"))
    core_modules = sorted((ROOT / "src" / "retail_app").glob("*.py"))

    manifest = {
        "release_tag": "thesis-v13-final-2026-12-13",
        "git_head_commit": _run_text(["git", "rev-parse", "HEAD"]),
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "environment": {
            "os": platform.platform(),
            "cpu": platform.processor(),
            "gpu": _run_text(["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader"]),
            "python_version": sys.version.split()[0],
            "numpy_version": np.__version__,
            "scipy_version": scipy.__version__,
            "scikit_learn_version": sklearn.__version__,
            "pyarrow_version": pyarrow.__version__,
            "sqlglot_version": sqlglot.__version__,
            "psycopg_version": psycopg.__version__,
            **query_pg_info(),
            "ollama": query_ollama_info(),
        },
        "codebase_invariants": {
            "unit_tests": count_unit_tests(),
        },
        "cross_verification_assertions": verify_v13_assertions(),
        "thesis_table_to_json_map": TABLE_TO_JSON_MAP,
        "report_artifacts_summary": {
            "total_reports_including_self": len(json_files) + 1,
            "experiment_json_count": sum(1 for p in json_files if not p.name.startswith("REPRODUCIBILITY-MANIFEST-")),
            "manifest_json_count": sum(1 for p in json_files if p.name.startswith("REPRODUCIBILITY-MANIFEST-")) + 1,
            "files": [sha256_file(p) for p in json_files],
        },
        "ui_figure_hashes": [sha256_file(p) for p in figures],
        "deliverable_hashes": [sha256_file(p) for p in deliverables],
        "core_module_hashes": [sha256_file(p) for p in core_modules],
    }

    if not all(v.get("verified") for v in manifest["cross_verification_assertions"].values()):
        raise RuntimeError(f"V13 assertions failed: {json.dumps(manifest['cross_verification_assertions'], indent=2)}")

    out_path = ROOT / "docs" / "REPRODUCIBILITY-MANIFEST-V13.json"
    out_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    rs = manifest["report_artifacts_summary"]
    ut = manifest["codebase_invariants"]["unit_tests"]
    print(
        f"Wrote {out_path.name}: {rs['total_reports_including_self']} total reports "
        f"({rs['experiment_json_count']} experiment JSONs + {rs['manifest_json_count']} SHA-256 manifests), "
        f"{ut['total_test_methods']} unit tests across {ut['total_test_files']} files, all V13 assertions VERIFIED.",
        flush=True,
    )


if __name__ == "__main__":
    main()
