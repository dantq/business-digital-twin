"""Generate docs/REPRODUCIBILITY-MANIFEST-V9.json for release tag thesis-v9-final-2026-12-10.

Preserves docs/REPRODUCIBILITY-MANIFEST-V6.json, V7.json, and V8.json untouched
while cross-verifying all V6 + V7 + V8 + V9 real-data experimental artifacts
(UCI Online Retail II real CLV, FreshRetailNet-50K closed-loop perishable inventory,
Conformal autocorrelation/Block-Conformal/W3 diagnosis & concurrency profiling).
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

    fr_v6 = json.loads((ROOT / "docs" / "EXPERIMENT-FRESHRETAILNET-RIGOR-V6.json").read_text(encoding="utf-8"))
    ro_sum = fr_v6["rolling_origin_5_windows"]["summary_across_5_windows"]
    checks["freshretailnet_5window_hybrid_beats_l2"] = {
        "hybrid_mean_wape_pct": ro_sum["hybrid_panel_auto_ets"]["wape_all_mean_pct"],
        "panel_l2_mean_wape_pct": ro_sum["global_panel_l2"]["wape_all_mean_pct"],
        "verified": ro_sum["hybrid_panel_auto_ets"]["wape_all_mean_pct"] < ro_sum["global_panel_l2"]["wape_all_mean_pct"],
    }

    clv_v9 = json.loads((ROOT / "docs" / "EXPERIMENT-CLV-UCI-V9.json").read_text(encoding="utf-8"))
    uci_clv = clv_v9["uci_online_retail_ii_real_clv"]
    int_clv = clv_v9["internal_twin_unified_clv"]
    checks["v9_real_uci_clv_and_unified_internal_cutoff"] = {
        "uci_customers_bgnbd": uci_clv["customers_evaluated_bgnbd"],
        "uci_customers_gg": uci_clv["customers_evaluated_gamma_gamma"],
        "uci_combined_clv_mae_gbp": uci_clv["combined_clv_183d"]["bgnbd_gamma_gamma"]["mae"],
        "internal_unified_cutoff": int_clv["calibration_end"],
        "internal_gg_unreg_p": int_clv["gamma_gamma"]["params_unregularized_mle"]["p"],
        "verified": (
            uci_clv["customers_evaluated_bgnbd"] > 4000
            and int_clv["calibration_end"] == "2026-05-31"
            and int_clv["holdout_end"] == "2026-11-30"
        ),
    }

    inv_v9 = json.loads((ROOT / "docs" / "EXPERIMENT-INVENTORY-REAL-DEMAND-V9.json").read_text(encoding="utf-8"))
    b1_7d = inv_v9["b1_real_demand_closed_loop_freshretailnet50k"]["fresh_7d_short_review"]
    b3_base = inv_v9["b3_30seed_effect_sizes_and_r7_r14_reconciliation"]["baseline"]
    checks["v9_real_demand_closed_loop_and_strong_baselines"] = {
        "frn_7d_cqr_profit_m_vnd": b1_7d["policies"]["cqr_conformal_fefo"]["profit_mean_m_vnd"],
        "frn_7d_emp_bs_profit_m_vnd": b1_7d["policies"]["base_stock_empirical_nocap"]["profit_mean_m_vnd"],
        "frn_7d_cohens_dz_vs_emp_bs": b1_7d["effect_sizes"]["cqr_conformal_fefo_vs_base_stock_empirical_nocap"]["cohens_dz"],
        "s30_nv14_cohens_dz_vs_emp_bs": b3_base["effect_sizes"]["nv14_vs_emp_base_stock"]["cohens_dz"],
        "verified": (
            b1_7d["policies"]["cqr_conformal_fefo"]["profit_mean_m_vnd"]
            > b1_7d["policies"]["base_stock_empirical_nocap"]["profit_mean_m_vnd"]
            and b3_base["effect_sizes"]["nv14_vs_emp_base_stock"]["cohens_dz"] > 0.5
        ),
    }

    diag_v9 = json.loads((ROOT / "docs" / "EXPERIMENT-CONFORMAL-DIAGNOSTICS-V9.json").read_text(encoding="utf-8"))
    c2_u = diag_v9["c2_operational_4stream_reconciliation"]["unified_2026_12_04"]
    checks["v9_conformal_diagnostics_cashflow_reconciliation_and_profiling"] = {
        "w3_refit_mpiw": diag_v9["c1_freshretailnet_conformal_diagnostics"]["windows"][2]["refit_mpiw"],
        "unified_cash_in_wape_pct": c2_u["cash_in"]["wape_pct"],
        "unified_cash_out_wape_pct": c2_u["cash_out"]["wape_pct"],
        "threads_32_connect_share_pct": diag_v9["c3_concurrency_profiling"]["thread_scaling"]["threads_32"]["connect_share_pct"],
        "verified": (
            c2_u["cash_in"]["wape_pct"] == 19.48
            and c2_u["cash_out"]["wape_pct"] == 20.88
        ),
    }

    locked_v7_info = sha256_file(ROOT / "docs" / "BENCHMARK-MULTITURN-V7-LOCKED.json")
    checks["prior_manifests_and_locked_v7_preserved"] = {
        "locked_benchmark_sha256_match": locked_v7_info["sha256"] == LOCKED_V7_SHA256,
        "v6_exists": (ROOT / "docs" / "REPRODUCIBILITY-MANIFEST-V6.json").is_file(),
        "v7_exists": (ROOT / "docs" / "REPRODUCIBILITY-MANIFEST-V7.json").is_file(),
        "v8_exists": (ROOT / "docs" / "REPRODUCIBILITY-MANIFEST-V8.json").is_file(),
        "verified": (
            locked_v7_info["sha256"] == LOCKED_V7_SHA256
            and (ROOT / "docs" / "REPRODUCIBILITY-MANIFEST-V6.json").is_file()
            and (ROOT / "docs" / "REPRODUCIBILITY-MANIFEST-V7.json").is_file()
            and (ROOT / "docs" / "REPRODUCIBILITY-MANIFEST-V8.json").is_file()
        ),
    }
    return checks


def main() -> None:
    json_files = sorted(
        p for p in (ROOT / "docs").glob("*.json")
        if p.name != "REPRODUCIBILITY-MANIFEST-V9.json"
    )
    deliverables = [
        p for p in [
            ROOT / "Khoa-Luan-Tot-Nghiep.pdf",
            ROOT / "thesis-overleaf.zip",
            ROOT / "Slide-Bao-Ve-Khoa-Luan-HUET.pptx",
            ROOT / "README.md",
            ROOT / "docs" / "DEFENSE-COMMITTEE-45QA-V8.md",
        ]
        if p.is_file()
    ]
    figures = sorted((ROOT / "thesis" / "figures").glob("ui_*.png"))
    core_modules = sorted((ROOT / "src" / "retail_app").glob("*.py"))

    manifest = {
        "release_tag": "thesis-v9-final-2026-12-10",
        "preserved_baseline_tags": [
            "thesis-final-2026-12-09",
            "thesis-v7-multiturn-2026-12-09",
            "thesis-v8-final-2026-12-10",
            "thesis-v8.1-final-2026-12-10",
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

    out_path = ROOT / "docs" / "REPRODUCIBILITY-MANIFEST-V9.json"
    out_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    print(
        f"Wrote {out_path.name}: {len(json_files)} prior JSONs (+self = {len(json_files)+1}), "
        f"{manifest['codebase_invariants']['unit_tests']['total_test_methods']} unit tests.",
        flush=True,
    )


if __name__ == "__main__":
    main()
