"""Generate docs/REPRODUCIBILITY-MANIFEST-V12.json for release tag thesis-v12-final-2026-12-10.

Preserves docs/REPRODUCIBILITY-MANIFEST-V6..V11.json, docs/BENCHMARK-MULTITURN-V7-LOCKED.json,
and docs/EXPERIMENT-MULTITURN-RIGOR-V7.json untouched while cross-verifying all V12 scientific
and engineering assertions from docs/EXPERIMENT-V12-MASTER-RIGOR.json:
  - V12-1: Full 10-model 5-window rolling-origin + calendar-day moving-block bootstrap CI (b=3, 7)
  - V12-2: Real-demand inventory observed vs uncensored D_hat + Newey-West / block-sum variance
  - V12-3: 30-seed multi-regime fair q*-matched Base-Stock benchmark (with & without FEFO cap)
  - V12-4: PostgreSQL late-delivery reconciliation (12.12% 1st + 99.95% 2nd split = 29.39%) & 20/20 live MVCC
  - V12-5: UCI BG/NBD vs Logistic paired bootstrap AUC CI (+0.0105, p=0.002) & 8-subgroup Holm adjustment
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


def verify_v12_assertions() -> dict:
    v12 = json.loads((ROOT / "docs" / "EXPERIMENT-V12-MASTER-RIGOR.json").read_text(encoding="utf-8"))
    p1a = v12["part_1a_real_demand_obs_vs_uncensored_and_newey_west"]
    p1b = v12["part_1b_30seed_fair_qstar_basestock"]
    p2 = v12["part_2_rolling_origin_10models_day_block_bootstrap"]
    p3 = v12["part_3_late_delivery_and_mvcc_consistency"]
    p4 = v12["part_4_uci_auc_bootstrap_and_holm_subgroups"]

    obs7 = p1a["regimes"]["observed_sales_35d__fresh_7d_L1_R2"]
    unc14 = p1a["regimes"]["uncensored_demand_Dhat_35d__chilled_14d_L5_Rauto3"]
    late = p3["late_delivery_reconciliation"]
    mvcc = p3["snapshot_mvcc_consistency_audit"]
    auc = p4["auc_paired_bootstrap"]
    holm = p4["clv_subgroups_holm_8"]

    prior_manifests = [
        "REPRODUCIBILITY-MANIFEST-V6.json",
        "REPRODUCIBILITY-MANIFEST-V7.json",
        "REPRODUCIBILITY-MANIFEST-V8.json",
        "REPRODUCIBILITY-MANIFEST-V9.json",
        "REPRODUCIBILITY-MANIFEST-V10.json",
        "REPRODUCIBILITY-MANIFEST-V11.json",
        "EXPERIMENT-MULTITURN-RIGOR-V7.json",
    ]
    locked_v7_sha = sha256_file(ROOT / "docs" / "BENCHMARK-MULTITURN-V7-LOCKED.json")["sha256"]

    return {
        "v12_1_rolling_origin_10models_day_block_bootstrap": {
            "n_models": len(p2),
            "panel_ets_wape_pct": p2["panel_ets"]["mean_wape_all_pct"],
            "holt_winters_wape_pct": p2["holt_winters_damped"]["mean_wape_all_pct"],
            "adaptive_ensemble_wape_pct": p2["adaptive_ensemble"]["mean_wape_all_pct"],
            "hw_b3_ci95_excludes_zero": p2["holt_winters_damped"]["day_block_boot_b3_vs_panel_ets"]["excludes_zero"],
            "panel_l2_b3_ci95_excludes_zero": p2["panel_l2"]["day_block_boot_b3_vs_panel_ets"]["excludes_zero"],
            "verified": (
                len(p2) == 10
                and abs(p2["panel_ets"]["mean_wape_all_pct"] - 11.85) < 0.02
                and p2["panel_l2"]["day_block_boot_b3_vs_panel_ets"]["excludes_zero"] is True
                and p2["holt_winters_damped"]["day_block_boot_b3_vs_panel_ets"]["excludes_zero"] is False
            ),
        },
        "v12_2_real_demand_obs_vs_uncensored_and_newey_west": {
            "eval_stockout_days_of_1750": p1a["eval_stockout_days_of_1750"],
            "obs7_nw_gain_m_vnd": obs7["panel_ets_cqr_fefo_newey_west"]["delta_vs_iid_m_vnd"],
            "obs7_blk_gain_m_vnd": obs7["panel_ets_cqr_fefo_block_var"]["delta_vs_iid_m_vnd"],
            "unc14_nw_sd_ratio": unc14["panel_ets_cqr_fefo_newey_west"]["mean_nw_sd_ratio"],
            "verified": (
                p1a["eval_stockout_days_of_1750"] == 755
                and obs7["panel_ets_cqr_fefo_newey_west"]["delta_vs_iid_m_vnd"] > 0.0
                and obs7["panel_ets_cqr_fefo_block_var"]["delta_vs_iid_m_vnd"] > 0.0
                and unc14["panel_ets_cqr_fefo_newey_west"]["mean_nw_sd_ratio"] > 1.8
            ),
        },
        "v12_3_30seed_fair_qstar_basestock": {
            "baseline_nv_vs_bs_qstar_fefo_dz": p1b["baseline"]["bs_qstar_fefo_cap"]["nv_cohens_dz"],
            "demand_surge_nv_vs_bs_qstar_fefo_dz": p1b["demand_surge"]["bs_qstar_fefo_cap"]["nv_cohens_dz"],
            "supply_shock_bs_qstar_nocap_m_vnd": p1b["supply_shock"]["bs_qstar_nocap"]["profit_mean_m_vnd"],
            "verified": (
                set(p1b.keys()) == {"baseline", "demand_surge", "supply_shock"}
                and p1b["supply_shock"]["bs_qstar_nocap"]["profit_mean_m_vnd"] > p1b["supply_shock"]["nv_fefo_r7"]["profit_mean_m_vnd"]
            ),
        },
        "v12_4_late_delivery_reconciliation_and_live_mvcc": {
            "first_receipts_late_pct": late["first_receipts_late_pct"],
            "second_split_late_pct": late["second_split_receipts_late_pct"],
            "all_receipts_late_pct": late["receipts_late_pct"],
            "max_delay_days": late["max_delay_days"],
            "mvcc_exact_matches": f"{mvcc['checks_exact_match']}/{mvcc['checks_total']}",
            "mvcc_drift_pct": mvcc["drift_pct"],
            "verified": (
                11.0 <= late["first_receipts_late_pct"] <= 13.5
                and late["second_split_receipts_late_pct"] >= 99.0
                and abs(late["max_delay_days"] - 13.0) < 0.05
                and mvcc["checks_exact_match"] == 20
                and mvcc["checks_total"] == 20
                and mvcc["drift_pct"] == 0.0
            ),
        },
        "v12_5_uci_auc_paired_bootstrap_and_holm_8": {
            "auc_diff": auc["auc_diff_bg_minus_log"],
            "auc_diff_ci95": auc["auc_diff_ci95"],
            "auc_p_two_sided": auc["paired_bootstrap_p_two_sided"],
            "repeat_x_ge_1_p_holm": holm["repeat_x_ge_1"]["holm_adjusted_p_8_subgroups"],
            "spend_q4_p_holm": holm["Spend_Q4"]["holm_adjusted_p_8_subgroups"],
            "verified": (
                auc["auc_diff_ci95"][0] > 0.0
                and auc["paired_bootstrap_p_two_sided"] < 0.01
                and holm["repeat_x_ge_1"]["holm_adjusted_p_8_subgroups"] > 0.05
                and holm["Spend_Q4"]["holm_adjusted_p_8_subgroups"] > 0.05
            ),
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
        if p.name != "REPRODUCIBILITY-MANIFEST-V12.json"
    )
    deliverables = [
        p for p in [
            ROOT / "Khoa-Luan-Tot-Nghiep.pdf",
            ROOT / "thesis-overleaf.zip",
            ROOT / "Slide-Bao-Ve-Khoa-Luan-HUET.pptx",
            ROOT / "README.md",
            ROOT / "thesis" / "README.md",
            ROOT / "docs" / "EXTERNAL-BLIND-AI-EVAL-TEMPLATE.csv",
            ROOT / "docs" / "AUDIT_REPORT_V11.md",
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
        "release_tag": "thesis-v12-final-2026-12-10",
        "preserved_baseline_tags": [
            "thesis-final-2026-12-09",
            "thesis-v7-multiturn-2026-12-09",
            "thesis-v8-final-2026-12-10",
            "thesis-v8.1-final-2026-12-10",
            "thesis-v9-final-2026-12-10",
            "thesis-v10-final-2026-12-10",
            "thesis-v11-final-2026-12-10",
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
        "cross_verification_assertions": verify_v12_assertions(),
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
        raise RuntimeError(f"V12 assertions failed: {manifest['cross_verification_assertions']}")

    out_path = ROOT / "docs" / "REPRODUCIBILITY-MANIFEST-V12.json"
    out_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    rs = manifest["report_artifacts_summary"]
    ut = manifest["codebase_invariants"]["unit_tests"]
    print(
        f"Wrote {out_path.name}: {rs['total_reports_including_self']} total reports "
        f"({rs['experiment_json_count']} experiment JSONs + {rs['manifest_json_count']} SHA-256 manifests), "
        f"{ut['total_test_methods']} unit tests across {ut['total_test_files']} files, all V12 assertions VERIFIED.",
        flush=True,
    )


if __name__ == "__main__":
    main()
