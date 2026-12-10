"""Generate docs/REPRODUCIBILITY-MANIFEST-V11.json for release tag thesis-v11-final-2026-12-10.

Preserves docs/REPRODUCIBILITY-MANIFEST-V6..V10.json, docs/BENCHMARK-MULTITURN-V7-LOCKED.json,
and docs/EXPERIMENT-MULTITURN-RIGOR-V7.json untouched while cross-verifying all V10 + V11
scientific & software-engineering artifacts:
  - V11-1: Leak-free NexCP validation-only rho selection (pre-test days 42..62 & online causal)
  - V11-2: 8-case integer-day FEFO boundary matrix (incl. 0 < H_max - L_eff < 1) & 500-scenario auto pack rounding
  - V11-3: Peak-hour re-censoring causality audit on strictly zero-overlap t >= 62 (N=984)
  - V11-4: Absolute vs. relative simulated economic profit decomposition (8 scenarios)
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
        return {
            "ollama_version": ver_data.get("version"),
            "installed_models": [m.get("name") for m in (tags_data.get("models") or [])],
        }
    except Exception as exc:
        return {"error": str(exc)}


def verify_v11_assertions() -> dict:
    v11 = json.loads((ROOT / "docs" / "EXPERIMENT-V11-RIGOR-VALIDATION.json").read_text(encoding="utf-8"))
    p1 = v11["part_1_nexcp_leakfree_validation"]
    p2 = v11["part_2_fefo_boundaries_and_pack_auto"]
    p3 = v11["part_3_recensoring_peak_causality_audit"]
    p4 = v11["part_4_economic_sensitivity_decomposition"]

    b4 = next(r for r in p2["fefo_boundary_cases"] if r["case_id"] == "B4_sub_day_margin_0_to_1_infeasible")
    p24 = p2["pack_rounding_500_scenarios"]["m_pack_24"]["auto"]
    p48 = p2["pack_rounding_500_scenarios"]["m_pack_48"]["auto"]
    s5_zero = p3["s5_causal_splits"]["strict_zero_overlap_t_ge_62"]
    cost20 = next(s for s in p4["scenarios"] if s["scenario"] == "cost_plus_20pct")

    prior_manifests = [
        "REPRODUCIBILITY-MANIFEST-V6.json",
        "REPRODUCIBILITY-MANIFEST-V7.json",
        "REPRODUCIBILITY-MANIFEST-V8.json",
        "REPRODUCIBILITY-MANIFEST-V9.json",
        "REPRODUCIBILITY-MANIFEST-V10.json",
        "EXPERIMENT-MULTITURN-RIGOR-V7.json",
    ]
    locked_v7_sha = sha256_file(ROOT / "docs" / "BENCHMARK-MULTITURN-V7-LOCKED.json")["sha256"]

    return {
        "v11_1_nexcp_leakfree_validation": {
            "selected_rho_pre_test_only": p1["selected_rho_pre_test_only"],
            "oos_frozen_cov_pct": p1["out_of_sample_W1_W5"]["nexcp_val_frozen_same_schedule"]["mean_cov_all_pct"],
            "oos_online_meta_cov_pct": p1["out_of_sample_W1_W5"]["nexcp_online_causal_meta"]["mean_cov_all_pct"],
            "verified": (
                p1["selected_rho_pre_test_only"] == 0.95
                and p1["out_of_sample_W1_W5"]["nexcp_val_frozen_same_schedule"]["mean_cov_all_pct"] >= 89.5
                and p1["out_of_sample_W1_W5"]["nexcp_online_causal_meta"]["mean_cov_all_pct"] >= 89.0
            ),
        },
        "v11_2_fefo_boundary_and_auto_pack_rounding": {
            "b4_sub_day_margin_feasible": b4["fefo_feasible"],
            "b4_status": b4["feasibility_status"],
            "m_pack_24_auto_overshoot_pct": p24["orders_exceeding_scap_pct"],
            "m_pack_48_auto_overshoot_pct": p48["orders_exceeding_scap_pct"],
            "m_pack_48_auto_cvar10": p48["cvar10_m_vnd"],
            "verified": (
                b4["fefo_feasible"] is False
                and b4["feasibility_status"] == "infeasible_sub_day_margin"
                and p24["orders_exceeding_scap_pct"] == 0.0
                and p48["orders_exceeding_scap_pct"] == 0.0
                and p48["cvar10_m_vnd"] > 14.0
            ),
        },
        "v11_3_s5_peak_causality_zero_overlap": {
            "n_stocked_days_t_ge_62": s5_zero["n_stocked_days"],
            "proposed_wape_pct": s5_zero["wape_pct"]["proposed_causal_shrinkage"],
            "linear_wape_pct": s5_zero["wape_pct"]["linear_hour_scaling"],
            "verified": (
                s5_zero["n_stocked_days"] == 984
                and s5_zero["wape_pct"]["proposed_causal_shrinkage"] < s5_zero["wape_pct"]["linear_hour_scaling"]
            ),
        },
        "v11_4_economic_abs_delta_decomposition": {
            "cost_plus_20pct_abs_delta_m_vnd": cost20["absolute_delta_m_vnd"],
            "cost_plus_20pct_base_stock_m_vnd": cost20["base_stock_m_vnd"],
            "cost_plus_20pct_rel_gain_pct": cost20["relative_gain_pct"],
            "verified": abs(cost20["absolute_delta_m_vnd"] - 13.35) < 0.05 and len(p4["scenarios"]) == 8,
        },
        "prior_manifests_and_frozen_history_preserved": {
            "locked_benchmark_sha256_match": locked_v7_sha == LOCKED_V7_SHA256,
            "all_prior_manifests_present": all((ROOT / "docs" / f).is_file() for f in prior_manifests),
            "verified": locked_v7_sha == LOCKED_V7_SHA256 and all((ROOT / "docs" / f).is_file() for f in prior_manifests),
        },
    }


def main() -> None:
    json_files = sorted(
        p for p in (ROOT / "docs").glob("*.json")
        if p.name != "REPRODUCIBILITY-MANIFEST-V11.json"
    )
    deliverables = [
        p for p in [
            ROOT / "Khoa-Luan-Tot-Nghiep.pdf",
            ROOT / "thesis-overleaf.zip",
            ROOT / "Slide-Bao-Ve-Khoa-Luan-HUET.pptx",
            ROOT / "README.md",
            ROOT / "thesis" / "README.md",
            ROOT / "docs" / "AUDIT_REPORT_V11.md",
            ROOT / "docs" / "EXTERNAL-BLIND-AI-EVAL-TEMPLATE.csv",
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
        "release_tag": "thesis-v11-final-2026-12-10",
        "preserved_baseline_tags": [
            "thesis-final-2026-12-09",
            "thesis-v7-multiturn-2026-12-09",
            "thesis-v8-final-2026-12-10",
            "thesis-v8.1-final-2026-12-10",
            "thesis-v9-final-2026-12-10",
            "thesis-v10-final-2026-12-10",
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
            "unit_tests": count_unit_tests(),
        },
        "cross_verification_assertions": verify_v11_assertions(),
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
        raise RuntimeError(f"V11 assertions failed: {manifest['cross_verification_assertions']}")

    out_path = ROOT / "docs" / "REPRODUCIBILITY-MANIFEST-V11.json"
    out_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    rs = manifest["report_artifacts_summary"]
    ut = manifest["codebase_invariants"]["unit_tests"]
    print(
        f"Wrote {out_path.name}: {rs['total_reports_including_self']} total reports "
        f"({rs['experiment_json_count']} experiment JSONs + {rs['manifest_json_count']} SHA-256 manifests), "
        f"{ut['total_test_methods']} unit tests across {ut['total_test_files']} files, all V11 assertions VERIFIED.",
        flush=True,
    )


if __name__ == "__main__":
    main()
