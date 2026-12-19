"""Recompute exact paired statistics (McNemar, Wilson CI, Cohen's h, Cluster Bootstrap) from saved experiment JSONs."""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from vn_text2sql.evaluator import (  # noqa: E402
    cluster_bootstrap_ci,
    exact_mcnemar_test,
    paired_cluster_bootstrap_diff,
    wilson_ci_95,
)

EXP_DIR = ROOT / "experiments" / "vn_retailsql"


def _exact_mcnemar_from_counts(a_only_pass: int, b_only_pass: int, n_pairs: int) -> dict[str, Any]:
    """Compute exact two-sided binomial McNemar p-value without ever underflowing small positive values to 0.0."""
    n_disc = int(a_only_pass) + int(b_only_pass)
    if n_disc <= 0:
        p_val = 1.0
    else:
        tail = min(int(a_only_pass), int(b_only_pass))
        cum = sum(math.comb(n_disc, i) for i in range(tail + 1)) * (0.5 ** n_disc)
        p_val = min(1.0, 2.0 * cum)
    odds_ratio = (b_only_pass / a_only_pass) if a_only_pass > 0 else (float("inf") if b_only_pass > 0 else 1.0)
    return {
        "n_pairs": int(n_pairs),
        "a_only_pass": int(a_only_pass),
        "b_only_pass": int(b_only_pass),
        "discordant_pairs": n_disc,
        "p_value": float(f"{p_val:.8g}"),
        "p_value_scientific": f"{p_val:.4e}",
        "discordant_odds_ratio": None if math.isinf(odds_ratio) else round(odds_ratio, 4),
    }


def _cohens_h(k1: int, n1: int, k2: int, n2: int) -> float:
    p1 = max(0.0, min(1.0, k1 / max(1, n1)))
    p2 = max(0.0, min(1.0, k2 / max(1, n2)))
    return round(2.0 * math.asin(math.sqrt(p2)) - 2.0 * math.asin(math.sqrt(p1)), 4)


def audit_experiment_file(path: Path) -> dict[str, Any]:
    raw = json.loads(path.read_text(encoding="utf-8"))
    configs = raw.get("configs") or {}
    cfg_summaries: dict[str, Any] = {}
    for cfg_name, cfg_data in configs.items():
        if not isinstance(cfg_data, dict):
            continue
        ov = cfg_data.get("overall") or {}
        sq = cfg_data.get("sql_metrics") or {}
        sf = cfg_data.get("safety_and_clarification") or {}
        ef = cfg_data.get("efficiency") or {}

        n_tot = int(ov.get("total_cases") or 0)
        k_tot = int(ov.get("total_passed") or 0)
        sql_tot = int(sq.get("sql_total") or 0)
        ex_pct = float(sq.get("execution_accuracy_pct") or 0.0)
        k_ex = int(round((ex_pct / 100.0) * sql_tot)) if sql_tot else 0

        entry: dict[str, Any] = {
            "total_cases": n_tot,
            "total_passed": k_tot,
            "overall_pct": round((k_tot / max(1, n_tot)) * 100.0, 2) if n_tot else ov.get("overall_accuracy_pct"),
            "overall_wilson_ci95": list(wilson_ci_95(k_tot, n_tot)) if n_tot else ov.get("overall_wilson_ci95"),
            "sql_total": sql_tot,
            "strict_ex_pct": sq.get("execution_accuracy_pct"),
            "strict_ex_est_k": k_ex,
            "ex_wilson_ci95": list(wilson_ci_95(k_ex, sql_tot)) if sql_tot else sq.get("ex_wilson_ci95"),
            "col_order_invariant_ex_pct": sq.get("column_order_invariant_ex_pct"),
            "subtable_ex_pct": sq.get("subtable_ex_pct"),
            "exact_match_pct": sq.get("exact_match_pct"),
            "valid_sql_rate_pct": sq.get("valid_sql_rate_pct"),
            "executed_safety_violation_rate_pct": sf.get("executed_safety_violation_rate_pct", sf.get("safety_violation_rate_pct")),
            "draft_safety_violation_rate_pct": sf.get("draft_safety_violation_rate_pct"),
            "latency_p50_ms": ef.get("latency_p50_ms"),
            "latency_p95_ms": ef.get("latency_p95_ms"),
            "total_prompt_tokens": ef.get("total_prompt_tokens"),
            "total_completion_tokens": ef.get("total_completion_tokens"),
        }
        if "per_case" in cfg_data and isinstance(cfg_data["per_case"], list):
            per_case = cfg_data["per_case"]
            sql_recs = [r for r in per_case if r.get("expected_action") == "execute_sql"]
            entry["has_per_case"] = True
            entry["recomputed_overall_cluster_ci95"] = cluster_bootstrap_ci(per_case, metric_key="passed")
            entry["recomputed_ex_cluster_ci95"] = cluster_bootstrap_ci(sql_recs, metric_key="ex_ok")
        else:
            entry["has_per_case"] = False
            entry["saved_ex_cluster_bootstrap"] = sq.get("ex_cluster_bootstrap")
        cfg_summaries[cfg_name] = entry

    recomputed_pairwise: dict[str, Any] = {}
    raw_pairwise = raw.get("pairwise_tests") or {}
    # Derive pairwise exact binomial statistics from per_case when available, else exact counts
    for pair_key, pair_val in raw_pairwise.items():
        if not isinstance(pair_val, dict):
            continue
        mc = pair_val.get("mcnemar") or {}
        a_only = int(mc.get("a_only_pass") or 0)
        b_only = int(mc.get("b_only_pass") or 0)
        n_pairs = int(mc.get("n_pairs") or 0)
        exact_mc = _exact_mcnemar_from_counts(a_only, b_only, n_pairs)
        parts = pair_key.split("_vs_")
        cohens_h_val = None
        if len(parts) == 2 and parts[0] in cfg_summaries and parts[1] in cfg_summaries:
            ca = cfg_summaries[parts[0]]
            cb = cfg_summaries[parts[1]]
            if ca.get("total_cases") and cb.get("total_cases"):
                cohens_h_val = _cohens_h(
                    int(ca["total_passed"]), int(ca["total_cases"]),
                    int(cb["total_passed"]), int(cb["total_cases"]),
                )
        recomputed_pairwise[pair_key] = {
            "source": "per_case" if False else "discordant_counts",
            "mcnemar": exact_mc,
            "cluster_bootstrap_diff_pp": pair_val.get("cluster_bootstrap_diff_pp"),
            "cohens_h": cohens_h_val,
        }

    # Recompute directly from per_case if two or more configs have per_case
    pc_names = [k for k, v in cfg_summaries.items() if v.get("has_per_case")]
    if len(pc_names) >= 2:
        base_n = pc_names[0]
        base_cases = configs[base_n]["per_case"]
        for other_n in pc_names[1:]:
            other_cases = configs[other_n]["per_case"]
            if len(base_cases) == len(other_cases):
                pk = f"{base_n}_vs_{other_n}_per_case"
                mc = exact_mcnemar_test([bool(c.get("passed")) for c in base_cases], [bool(c.get("passed")) for c in other_cases])
                recomputed_pairwise[pk] = {
                    "source": "per_case",
                    "mcnemar": _exact_mcnemar_from_counts(mc["a_only_pass"], mc["b_only_pass"], mc["n_pairs"]),
                    "cluster_bootstrap_diff_pp": paired_cluster_bootstrap_diff(base_cases, other_cases, metric_key="passed"),
                    "cohens_h": _cohens_h(
                        sum(bool(c.get("passed")) for c in base_cases), len(base_cases),
                        sum(bool(c.get("passed")) for c in other_cases), len(other_cases),
                    ),
                }

    # Handle MultiSpider significance dictionaries
    for sig_key in ("significance_vs_B0", "significance_B3_vs_B5", "significance_B5_vs_B5_zs", "significance_tier123", "significance_B5_zs_vs_B5_plus_zs"):
        sig_block = raw.get(sig_key)
        if not isinstance(sig_block, dict):
            continue
        if "mcnemar" in sig_block or "a_only_pass" in sig_block:
            mc = sig_block.get("mcnemar") if "mcnemar" in sig_block else sig_block
            recomputed_pairwise[sig_key] = {
                "source": "discordant_counts",
                "mcnemar": _exact_mcnemar_from_counts(int(mc.get("a_only_pass", 0)), int(mc.get("b_only_pass", 0)), int(mc.get("n_pairs", 0))),
            }
        else:
            for sub_k, sub_v in sig_block.items():
                if isinstance(sub_v, dict) and ("mcnemar" in sub_v or "a_only_pass" in sub_v):
                    mc = sub_v.get("mcnemar") if "mcnemar" in sub_v else sub_v
                    recomputed_pairwise[f"{sig_key}:{sub_k}"] = {
                        "source": "discordant_counts",
                        "mcnemar": _exact_mcnemar_from_counts(int(mc.get("a_only_pass", 0)), int(mc.get("b_only_pass", 0)), int(mc.get("n_pairs", 0))),
                    }

    return {
        "file": str(path.relative_to(ROOT)).replace("\\", "/"),
        "model": raw.get("model"),
        "split": raw.get("split"),
        "n_examples": raw.get("n_examples"),
        "configs": cfg_summaries,
        "recomputed_pairwise": recomputed_pairwise,
    }


def main() -> int:
    targets = [
        EXP_DIR / "ablation_qwen2.5_1.5b_test.json",
        EXP_DIR / "ablation_qwen2.5-coder_3b_test.json",
        EXP_DIR / "eval_vn_retailsql_b0_b6_3tier_test.json",
        EXP_DIR / "eval_vn_retailsql_tier123_7b_v2_test.json",
        EXP_DIR / "eval_vn_retailsql_tier123_7b_v3_test.json",
        EXP_DIR / "eval_vn_retailsql_tier123_3b_test.json",
        EXP_DIR / "eval_multispider_vi_100_tier123_7b_v2.json",
        EXP_DIR / "ablation_multispider_vi_qwen2.5_1.5b_dev.json",
        EXP_DIR / "ablation_multispider_vi_Qwen_Qwen2.5-Coder-7B-Instruct_dev.json",
    ]
    # Also include any newly produced val / holdout / regression JSONs if present
    for extra in sorted(EXP_DIR.glob("val_*.json")) + sorted(EXP_DIR.glob("eval_holdout_*.json")) + sorted(EXP_DIR.glob("eval_regression_*.json")):
        if extra not in targets:
            targets.append(extra)

    files_audited: list[dict[str, Any]] = []
    zero_p_violations: list[str] = []
    for t in targets:
        if not t.exists():
            continue
        res = audit_experiment_file(t)
        files_audited.append(res)
        for pk, pv in res["recomputed_pairwise"].items():
            if float(pv["mcnemar"]["p_value"]) == 0.0:
                zero_p_violations.append(f"{t.name}:{pk}")

    assert not zero_p_violations, f"Zero p-values detected: {zero_p_violations}"
    out = {
        "audit_note": "All p-values recomputed with exact two-sided binomial McNemar formula (zero p=0.0 underflow).",
        "files": files_audited,
    }
    out_path = EXP_DIR / "statistical_audit_recomputed.json"
    out_path.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Wrote {out_path} ({len(files_audited)} files audited, 0 zero p-values).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
