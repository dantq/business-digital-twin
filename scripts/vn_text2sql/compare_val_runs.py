"""Compare baseline vs improved detailed evaluation JSONs with paired McNemar statistics and failure diff."""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from vn_text2sql.evaluator import exact_mcnemar_test, paired_cluster_bootstrap_diff  # noqa: E402


def _extract_metrics(cfg: dict[str, Any]) -> dict[str, Any]:
    ov = cfg.get("overall") or {}
    sq = cfg.get("sql_metrics") or {}
    sf = cfg.get("safety_and_clarification") or {}
    ef = cfg.get("efficiency") or {}
    return {
        "total_cases": ov.get("total_cases"),
        "total_passed": ov.get("total_passed"),
        "overall_pct": ov.get("overall_accuracy_pct"),
        "overall_ci95": ov.get("overall_wilson_ci95"),
        "sql_total": sq.get("sql_total"),
        "strict_ex_pct": sq.get("execution_accuracy_pct"),
        "col_inv_ex_pct": sq.get("column_order_invariant_ex_pct"),
        "subtable_ex_pct": sq.get("subtable_ex_pct"),
        "exact_match_pct": sq.get("exact_match_pct"),
        "valid_sql_pct": sq.get("valid_sql_rate_pct"),
        "exec_safety_viol_pct": sf.get("executed_safety_violation_rate_pct"),
        "draft_safety_viol_pct": sf.get("draft_safety_violation_rate_pct"),
        "latency_p50_ms": ef.get("latency_p50_ms"),
        "latency_p95_ms": ef.get("latency_p95_ms"),
        "repair_attempts": ef.get("total_repair_attempts"),
        "error_taxonomy": cfg.get("error_taxonomy") or {},
        "by_category": cfg.get("by_category") or {},
    }


def _paired_diff(base_cases: list[dict[str, Any]], new_cases: list[dict[str, Any]]) -> dict[str, Any]:
    b_map = {str(c["question_id"]): c for c in base_cases}
    n_map = {str(c["question_id"]): c for c in new_cases}
    shared_ids = [qid for qid in b_map if qid in n_map]

    b_pass = [bool(b_map[q]["passed"]) for q in shared_ids]
    n_pass = [bool(n_map[q]["passed"]) for q in shared_ids]
    mc_all = exact_mcnemar_test(b_pass, n_pass)

    sql_ids = [q for q in shared_ids if b_map[q].get("expected_action") == "execute_sql"]
    b_ex = [bool(b_map[q]["ex_ok"]) for q in sql_ids]
    n_ex = [bool(n_map[q]["ex_ok"]) for q in sql_ids]
    mc_sql = exact_mcnemar_test(b_ex, n_ex)

    cboot_all = paired_cluster_bootstrap_diff(
        [b_map[q] for q in shared_ids],
        [n_map[q] for q in shared_ids],
        metric_key="passed",
    )
    cboot_sql = paired_cluster_bootstrap_diff(
        [b_map[q] for q in sql_ids],
        [n_map[q] for q in sql_ids],
        metric_key="ex_ok",
    )

    fixed = [
        {
            "question_id": q,
            "category": n_map[q].get("category"),
            "question_vi": n_map[q].get("question_vi"),
            "base_err": b_map[q].get("error_category"),
            "repair_attempts": n_map[q].get("repair_attempts"),
        }
        for q in shared_ids
        if (not b_map[q].get("passed")) and n_map[q].get("passed")
    ]
    regressed = [
        {
            "question_id": q,
            "category": n_map[q].get("category"),
            "question_vi": n_map[q].get("question_vi"),
            "new_err": n_map[q].get("error_category"),
            "repair_attempts": n_map[q].get("repair_attempts"),
        }
        for q in shared_ids
        if b_map[q].get("passed") and (not n_map[q].get("passed"))
    ]
    remaining_failures = [
        {
            "question_id": q,
            "category": n_map[q].get("category"),
            "difficulty": n_map[q].get("difficulty"),
            "error_category": n_map[q].get("error_category"),
            "question_vi": n_map[q].get("question_vi"),
            "gold_sql": n_map[q].get("gold_sql"),
            "predicted_sql": n_map[q].get("predicted_sql"),
            "repair_attempts": n_map[q].get("repair_attempts"),
        }
        for q in shared_ids
        if not n_map[q].get("passed")
    ]

    return {
        "n_shared": len(shared_ids),
        "n_sql": len(sql_ids),
        "mcnemar_overall": mc_all,
        "mcnemar_strict_ex": mc_sql,
        "cluster_bootstrap_overall_pp": cboot_all,
        "cluster_bootstrap_strict_ex_pp": cboot_sql,
        "fixed_count": len(fixed),
        "regressed_count": len(regressed),
        "fixed_cases": fixed,
        "regressed_cases": regressed,
        "remaining_failure_count": len(remaining_failures),
        "remaining_by_category": dict(Counter(str(r.get("category")) for r in remaining_failures)),
        "remaining_by_error": dict(Counter(str(r.get("error_category")) for r in remaining_failures)),
        "remaining_failures": remaining_failures,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Compare baseline vs improved val JSON files.")
    ap.add_argument("--baseline", default="experiments/vn_retailsql/val_error_analysis_3b_baseline.json")
    ap.add_argument("--improved", default="experiments/vn_retailsql/val_error_analysis_3b_improved.json")
    ap.add_argument("--base-config", default="B5")
    ap.add_argument("--out", default="experiments/vn_retailsql/val_comparison_summary.json")
    args = ap.parse_args()

    base_raw = json.loads(Path(args.baseline).read_text(encoding="utf-8"))
    imp_raw = json.loads(Path(args.improved).read_text(encoding="utf-8"))

    base_cfg = (base_raw.get("configs") or {})[args.base_config]
    base_cases = base_cfg.get("per_case") or []

    comparisons: dict[str, Any] = {}
    for cfg_name, imp_cfg in (imp_raw.get("configs") or {}).items():
        imp_cases = imp_cfg.get("per_case") or []
        comparisons[cfg_name] = {
            "improved_metrics": _extract_metrics(imp_cfg),
            "paired_vs_baseline": _paired_diff(base_cases, imp_cases),
        }

    report = {
        "baseline_file": args.baseline,
        "baseline_config": args.base_config,
        "baseline_metrics": _extract_metrics(base_cfg),
        "improved_file": args.improved,
        "comparisons": comparisons,
    }
    out_path = Path(args.out)
    out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    print("=== VALIDATION COMPARISON SUMMARY ===")
    bm = report["baseline_metrics"]
    print(
        f"Baseline ({args.base_config}): Overall={bm['total_passed']}/{bm['total_cases']} ({bm['overall_pct']}%) "
        f"| StrictEX={bm['strict_ex_pct']}% | ValidSQL={bm['valid_sql_pct']}% | P50={bm['latency_p50_ms']}ms"
    )
    for cfg_name, comp in comparisons.items():
        im = comp["improved_metrics"]
        pd = comp["paired_vs_baseline"]
        mc = pd["mcnemar_overall"]
        mcs = pd["mcnemar_strict_ex"]
        print(
            f"Improved ({cfg_name}): Overall={im['total_passed']}/{im['total_cases']} ({im['overall_pct']}%) "
            f"| StrictEX={im['strict_ex_pct']}% | ColInvEX={im['col_inv_ex_pct']}% | SubEX={im['subtable_ex_pct']}% "
            f"| ValidSQL={im['valid_sql_pct']}% | P50={im['latency_p50_ms']}ms"
        )
        print(
            f"  Paired Overall: fixed={pd['fixed_count']}, regressed={pd['regressed_count']}, "
            f"McNemar p={mc['p_value']} | StrictEX McNemar: a_only={mcs['a_only_pass']}, b_only={mcs['b_only_pass']}, p={mcs['p_value']}"
        )
    print(f"Saved: {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
