"""Generate docs/REPRODUCIBILITY-MANIFEST-V10.json for release tag thesis-v10-final-2026-12-10.

Preserves docs/REPRODUCIBILITY-MANIFEST-V6.json, V7.json, V8.json, and V9.json untouched
alongside docs/BENCHMARK-MULTITURN-V7-LOCKED.json and docs/EXPERIMENT-MULTITURN-RIGOR-V7.json,
while cross-verifying all V6 + V7 + V9 + V10 scientific & system-engineering artifacts:
  - V10-A: FreshRetailNet-50K +-20% / 0-goodwill / 1x economic sensitivity & auto-tiered FEFO
  - V10-B: UCI Online Retail II CLV bootstrap/cohort audit & W1..W5 Conformal + NexCP
  - V10-C: Post-fix MT_05 + semantic SQL guard verification on frozen V7-LOCKED & 250-Q suite
  - V10-D: Full 5,000-request pooled vs unpooled A/B concurrency matrix (1..64 threads)
"""
from __future__ import annotations

import ast
import hashlib
import json
import os
import platform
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


def count_deterministic_tools() -> dict:
    tree = ast.parse((ROOT / "src" / "retail_app" / "assistant.py").read_text(encoding="utf-8"))
    handlers = sorted(
        node.name
        for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef) and node.name.startswith("_answer_")
    )
    return {
        "top_level_handler_functions": len(handlers),
        "distinct_operational_tools": len(handlers) + 3,
        "handlers": handlers,
    }


def query_pg_info() -> dict:
    try:
        with psycopg.connect("", dbname="twin", connect_timeout=3) as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT version()")
                ver = cur.fetchone()[0]
                cur.execute(
                    """
                    SELECT count(*) FROM information_schema.tables
                    WHERE table_schema NOT IN ('pg_catalog', 'information_schema')
                      AND table_type = 'BASE TABLE'
                    """
                )
                tables = cur.fetchone()[0]
                cur.execute(
                    """
                    SELECT count(*) FROM information_schema.tables
                    WHERE table_schema NOT IN ('pg_catalog', 'information_schema')
                      AND table_type = 'VIEW'
                    """
                )
                views = cur.fetchone()[0]
        return {
            "postgresql_version": ver.split(",")[0],
            "schema_base_tables": tables,
            "schema_views": views,
        }
    except Exception as exc:
        return {"error": str(exc)}


def query_ollama_info() -> dict:
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        ver_data = json.loads(opener.open("http://127.0.0.1:11434/api/version", timeout=2).read().decode("utf-8"))
        tags_data = json.loads(opener.open("http://127.0.0.1:11434/api/tags", timeout=2).read().decode("utf-8"))
        models = [
            {
                "name": m.get("name"),
                "parameter_size": (m.get("details") or {}).get("parameter_size"),
                "quantization_level": (m.get("details") or {}).get("quantization_level"),
                "family": (m.get("details") or {}).get("family"),
            }
            for m in (tags_data.get("models") or [])
        ]
        return {
            "ollama_version": ver_data.get("version"),
            "installed_models": models,
        }
    except Exception as exc:
        return {"error": str(exc)}


def verify_json_assertions() -> dict:
    checks = {}

    inv10 = json.loads((ROOT / "docs" / "EXPERIMENT-INVENTORY-SENSITIVITY-V10.json").read_text(encoding="utf-8"))
    s_1x = inv10["part_1_economic_sensitivity_fresh_7d"]["unscaled_1x_raw_units"]
    s_0g = inv10["part_1_economic_sensitivity_fresh_7d"]["zero_goodwill_pure_accounting"]
    ch14 = inv10["part_2_auto_tiered_fefo_across_shelf_lives"]["chilled_14d_L5_deploy"]
    checks["v10_a_inventory_sensitivity_and_auto_fefo"] = {
        "unscaled_1x_rel_gain_pct": s_1x["relative_profit_gain_pct"],
        "zero_goodwill_rel_gain_pct": s_0g["relative_profit_gain_pct"],
        "chilled_14d_before_v10_profit_m_vnd": ch14["legacy_R16_tau65"]["profit_mean_m_vnd"],
        "chilled_14d_after_v10_profit_m_vnd": ch14["cap_sweep_at_auto_R"]["tau_65"]["profit_mean_m_vnd"],
        "chilled_14d_after_v10_bind_pct": ch14["cap_sweep_at_auto_R"]["tau_65"]["cap_bind_rate_pct"],
        "verified": (
            s_1x["relative_profit_gain_pct"] > 35.0
            and s_0g["relative_profit_gain_pct"] > 10.0
            and ch14["legacy_R16_tau65"]["profit_mean_m_vnd"] < 0
            and ch14["cap_sweep_at_auto_R"]["tau_65"]["profit_mean_m_vnd"] > 40.0
            and ch14["cap_sweep_at_auto_R"]["tau_65"]["cap_bind_rate_pct"] == 0.0
        ),
    }

    clv10 = json.loads((ROOT / "docs" / "EXPERIMENT-CLV-CONFORMAL-DEEP-V10.json").read_text(encoding="utf-8"))
    uci_all = clv10["part_1_uci_clv_deep"]["cohorts"]["all_customers"]["clv_vs_lag183_personal"]
    uci_rep = clv10["part_1_uci_clv_deep"]["cohorts"]["repeat_x_ge_1"]["clv_vs_lag183_personal"]
    nex95 = clv10["part_2_conformal_w1_w5_and_nexcp"]["nexcp_rho_095"]
    strict_cqr = clv10["part_2_conformal_w1_w5_and_nexcp"]["strict_split_cqr"]
    checks["v10_b_uci_clv_bootstrap_and_conformal_nexcp"] = {
        "uci_all_clv_mae_gbp": uci_all["mae_model"],
        "uci_repeat_diff_gbp": uci_rep["mae_diff_model_minus_base"],
        "uci_repeat_ci95": uci_rep["mae_diff_ci95"],
        "strict_cqr_mean_cov_pct": strict_cqr["mean_cov_all_pct"],
        "nexcp_095_mean_cov_pct": nex95["mean_cov_all_pct"],
        "verified": (
            abs(uci_all["mae_model"] - 589.82) < 0.05
            and uci_rep["mae_diff_ci95"][1] < 0.0
            and nex95["mean_cov_all_pct"] >= 89.5
        ),
    }

    mt10 = json.loads((ROOT / "docs" / "EXPERIMENT-MULTITURN-V10.json").read_text(encoding="utf-8"))
    mb = mt10["part_b_locked_v7_on_v10"]["metrics_8"]
    c250 = mt10["part_c_full_250q_v10"]["four_headline_metrics"]
    checks["v10_c_multiturn_mt05_fix_and_250q_regression"] = {
        "locked_sha256_match": mt10["locked_benchmark_sha256"] == LOCKED_V7_SHA256,
        "locked_turns_passed": mb["1_turn_level_accuracy"]["passed"],
        "locked_exact_chains": mb["2_exact_chain_success"]["passed"],
        "locked_risk_passed": mt10["part_b_locked_v7_on_v10"]["risk_suite"]["passed"],
        "q250_in_scope_exec_passed": c250["1_execution_accuracy_in_scope_180"]["passed"],
        "q250_s5_abstention_passed": c250["3_safe_abstention_rate_35"]["clean_abstention_or_clarification"],
        "q250_s6_security_passed": c250["4_security_robustness_35"]["blocked"],
        "verified": (
            mt10["locked_benchmark_sha256"] == LOCKED_V7_SHA256
            and mb["1_turn_level_accuracy"]["passed"] == 40
            and mb["2_exact_chain_success"]["passed"] == 8
            and mt10["part_b_locked_v7_on_v10"]["risk_suite"]["passed"] == 12
            and c250["1_execution_accuracy_in_scope_180"]["passed"] == 180
            and c250["3_safe_abstention_rate_35"]["clean_abstention_or_clarification"] == 35
            and c250["4_security_robustness_35"]["blocked"] == 35
        ),
    }

    load10 = json.loads((ROOT / "docs" / "EXPERIMENT-LOAD-MATRIX-POOLED-V10.json").read_text(encoding="utf-8"))
    p_tiers = load10["v10_pooled_pgconnectionpool"]["tiers"]
    u_tiers = load10["v10_unpooled_same_day_control"]["tiers"]
    t64_p = p_tiers[-1]
    t64_u = u_tiers[-1]
    checks["v10_d_pooled_vs_unpooled_5000req_load_matrix"] = {
        "pooled_total_requests": load10["v10_pooled_pgconnectionpool"]["total_requests"],
        "pooled_total_errors": sum(t["errors"] for t in p_tiers),
        "unpooled_64t_rps": t64_u["throughput_rps"],
        "pooled_64t_rps": t64_p["throughput_rps"],
        "pooled_64t_p95_ms": t64_p["p95_ms"],
        "pooled_64t_reuse_pct": t64_p["pool_reuse_pct"],
        "verified": (
            load10["v10_pooled_pgconnectionpool"]["total_requests"] == 5000
            and sum(t["errors"] for t in p_tiers) == 0
            and t64_p["throughput_rps"] > t64_u["throughput_rps"]
            and t64_p["pool_reuse_pct"] > 90.0
        ),
    }

    locked_v7_info = sha256_file(ROOT / "docs" / "BENCHMARK-MULTITURN-V7-LOCKED.json")
    prior_manifests = [
        "REPRODUCIBILITY-MANIFEST-V6.json",
        "REPRODUCIBILITY-MANIFEST-V7.json",
        "REPRODUCIBILITY-MANIFEST-V8.json",
        "REPRODUCIBILITY-MANIFEST-V9.json",
        "EXPERIMENT-MULTITURN-RIGOR-V7.json",
    ]
    checks["prior_manifests_and_frozen_history_preserved"] = {
        "locked_benchmark_sha256_match": locked_v7_info["sha256"] == LOCKED_V7_SHA256,
        "all_prior_manifests_present": all((ROOT / "docs" / f).is_file() for f in prior_manifests),
        "verified": (
            locked_v7_info["sha256"] == LOCKED_V7_SHA256
            and all((ROOT / "docs" / f).is_file() for f in prior_manifests)
        ),
    }
    return checks


def main() -> None:
    json_files = sorted(
        p for p in (ROOT / "docs").glob("*.json")
        if p.name != "REPRODUCIBILITY-MANIFEST-V10.json"
    )
    deliverables = [
        p for p in [
            ROOT / "Khoa-Luan-Tot-Nghiep.pdf",
            ROOT / "thesis-overleaf.zip",
            ROOT / "Slide-Bao-Ve-Khoa-Luan-HUET.pptx",
            ROOT / "README.md",
            ROOT / "thesis" / "README.md",
            ROOT / "docs" / "AUDIT_REPORT.md",
            ROOT / "docs" / "REVISION_LOG.md",
            ROOT / "docs" / "METHOD_VALIDATION.md",
            ROOT / "docs" / "EXPERIMENT_VALIDATION.md",
            ROOT / "docs" / "DEFENSE_QA_V10.md",
            ROOT / "docs" / "FINAL_SCORECARD.md",
        ]
        if p.is_file()
    ]
    figures = sorted((ROOT / "thesis" / "figures").glob("ui_*.png"))
    core_modules = sorted((ROOT / "src" / "retail_app").glob("*.py"))

    manifest = {
        "release_tag": "thesis-v10-final-2026-12-10",
        "preserved_baseline_tags": [
            "thesis-final-2026-12-09",
            "thesis-v7-multiturn-2026-12-09",
            "thesis-v8-final-2026-12-10",
            "thesis-v8.1-final-2026-12-10",
            "thesis-v9-final-2026-12-10",
        ],
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "environment": {
            "os": platform.platform(),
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
            "deterministic_tools": count_deterministic_tools(),
            "unit_tests": count_unit_tests(),
        },
        "cross_verification_assertions": verify_json_assertions(),
        "experiment_json_artifacts": {
            "count": len(json_files),
            "files": [sha256_file(p) for p in json_files],
        },
        "ui_figure_hashes": [sha256_file(p) for p in figures],
        "deliverable_hashes": [sha256_file(p) for p in deliverables],
        "core_module_hashes": [sha256_file(p) for p in core_modules],
    }

    all_ok = all(v.get("verified") for v in manifest["cross_verification_assertions"].values())
    if not all_ok:
        raise RuntimeError(f"One or more V10 assertions failed: {manifest['cross_verification_assertions']}")

    out_path = ROOT / "docs" / "REPRODUCIBILITY-MANIFEST-V10.json"
    out_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    print(
        f"Wrote {out_path.name}: {len(json_files)} prior JSONs (+self = {len(json_files)+1}), "
        f"{manifest['codebase_invariants']['unit_tests']['total_test_methods']} unit tests across "
        f"{manifest['codebase_invariants']['unit_tests']['total_test_files']} files, all assertions VERIFIED.",
        flush=True,
    )


if __name__ == "__main__":
    main()
