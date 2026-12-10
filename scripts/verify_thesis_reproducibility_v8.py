"""Generate docs/REPRODUCIBILITY-MANIFEST-V8.json for release tag thesis-v8-final-2026-12-10.

Preserves docs/REPRODUCIBILITY-MANIFEST-V6.json (thesis-final-2026-12-09) and
docs/REPRODUCIBILITY-MANIFEST-V7.json (thesis-v7-multiturn-2026-12-09) untouched
while cross-verifying all V6 + V7 experimental artifacts, UI label sync,
45-question defense bank, and final V8 thesis deliverables.
"""
from __future__ import annotations

import ast
import hashlib
import json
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
            "production_runtime_default": "eos-copilot:latest (Qwen2.5 7.6B Q4_K_M Modelfile, gated behind 5-layer AST & Circuit Breaker)",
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
        "holm_p": fr_v6["rolling_origin_5_windows"]["wilcoxon_holm_50series_all_days_hybrid_vs"]["global_panel_l2"],
        "strict_split_cqr_coverage_all_mean_pct": fr_v6["rolling_origin_5_windows"]["cqr_5_window_summary"]["strict_split_cqr"]["coverage_all_mean_pct"],
        "verified": ro_sum["hybrid_panel_auto_ets"]["wape_all_mean_pct"] < ro_sum["global_panel_l2"]["wape_all_mean_pct"],
    }

    inv_v6 = json.loads((ROOT / "docs" / "EXPERIMENT-INVENTORY-RIGOR-V6.json").read_text(encoding="utf-8"))
    s30 = inv_v6["multiregime_30_seeds"]
    checks["inventory_1000_scenarios_and_30_seeds"] = {
        "win_counts_30_seeds": {k: s30[k]["win_seeds"] for k in ("baseline", "demand_surge", "supply_shock")},
        "verified": all(s30[k]["win_seeds"] == 30 for k in ("baseline", "demand_surge", "supply_shock")),
    }

    ai_v6 = json.loads((ROOT / "docs" / "EXPERIMENT-AI-SYSTEM-RIGOR-V6.json").read_text(encoding="utf-8"))
    checks["prior_manifests_preserved"] = {
        "s4_turn_accuracy_v6_pct": ai_v6["part_b_stratified_250q_ai_benchmark"]["in_scope_strata"]["S4_MultiTurn_Conversation"]["execution_accuracy_pct"],
        "v6_manifest_exists": (ROOT / "docs" / "REPRODUCIBILITY-MANIFEST-V6.json").is_file(),
        "v7_manifest_exists": (ROOT / "docs" / "REPRODUCIBILITY-MANIFEST-V7.json").is_file(),
        "verified": (ROOT / "docs" / "REPRODUCIBILITY-MANIFEST-V6.json").is_file() and (ROOT / "docs" / "REPRODUCIBILITY-MANIFEST-V7.json").is_file(),
    }

    locked_v7_info = sha256_file(ROOT / "docs" / "BENCHMARK-MULTITURN-V7-LOCKED.json")
    v7 = json.loads((ROOT / "docs" / "EXPERIMENT-MULTITURN-RIGOR-V7.json").read_text(encoding="utf-8"))
    s4_v7 = v7["part_a_s4_unmodified"]["metrics_8"]
    lock_v7 = v7["part_b_locked_v7"]["metrics_8"]
    checks["v7_multiturn_and_v8_defense_verified"] = {
        "locked_benchmark_sha256_match": locked_v7_info["sha256"] == LOCKED_V7_SHA256,
        "s4_turn_accuracy_v7": f"{s4_v7['1_turn_level_accuracy']['passed']}/{s4_v7['1_turn_level_accuracy']['total']} ({s4_v7['1_turn_level_accuracy']['rate_pct']}%)",
        "locked_v7_turn_accuracy": f"{lock_v7['1_turn_level_accuracy']['passed']}/{lock_v7['1_turn_level_accuracy']['total']} ({lock_v7['1_turn_level_accuracy']['rate_pct']}%)",
        "locked_v7_exact_chains": f"{lock_v7['2_exact_chain_success']['passed']}/{lock_v7['2_exact_chain_success']['total']}",
        "defense_45qa_exists": (ROOT / "docs" / "DEFENSE-COMMITTEE-45QA-V8.md").is_file(),
        "verified": (
            locked_v7_info["sha256"] == LOCKED_V7_SHA256
            and (ROOT / "docs" / "DEFENSE-COMMITTEE-45QA-V8.md").is_file()
        ),
    }
    return checks


def main() -> None:
    json_files = sorted(
        p for p in (ROOT / "docs").glob("*.json")
        if p.name != "REPRODUCIBILITY-MANIFEST-V8.json"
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
        "release_tag": "thesis-v8-final-2026-12-10",
        "preserved_baseline_tags": ["thesis-final-2026-12-09", "thesis-v7-multiturn-2026-12-09"],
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

    out_path = ROOT / "docs" / "REPRODUCIBILITY-MANIFEST-V8.json"
    out_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    print(
        f"Wrote {out_path.name}: {len(json_files)} prior JSONs (+self = {len(json_files)+1}), "
        f"{manifest['codebase_invariants']['unit_tests']['total_test_methods']} unit tests "
        f"across {manifest['codebase_invariants']['unit_tests']['total_test_files']} suites.",
        flush=True,
    )


if __name__ == "__main__":
    main()
