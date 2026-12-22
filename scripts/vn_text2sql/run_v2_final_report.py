"""Task 6: VN-Text2SQL v2 Final Benchmark & Reproducible 5-File Report Generator.

Generates the 5 required scientific report artifacts in `reports/`:
  1. `reports/final_benchmark.md`
  2. `reports/model_comparison.csv`
  3. `reports/error_analysis.csv`
  4. `reports/statistical_tests.csv` (exact McNemar + Holm-Bonferroni + Wilson 95% CI + 2x2 paired counts)
  5. `reports/reproducibility_manifest.json` (SHA-256 of frozen v1 files, v2 source, datasets, git commit, Ollama models)

Safety & Non-Leakage Policy:
  - Strictly separates `val`, `valid_empty_diagnostic`, `test`, `holdout_unseen`, and `multispider_vi`
    (never merges splits with different sample sizes).
  - Blocks `test` and `holdout_unseen` unless `--allow-frozen-eval` is explicitly passed for the
    single scheduled Week-8 final evaluation.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.request import ProxyHandler, build_opener

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from vn_text2sql.config import METADATA_DIR, load_env  # noqa: E402
from vn_text2sql.evaluator import evaluate_predictions, exact_mcnemar_test  # noqa: E402


def holm_bonferroni(p_values: list[float]) -> list[float]:
    """Holm-Bonferroni step-down adjusted p-values (exact, monotone)."""
    m = len(p_values)
    if m == 0:
        return []
    indexed = sorted(enumerate(p_values), key=lambda x: x[1])
    adjusted = [0.0] * m
    running_max = 0.0
    for rank, (orig_idx, p) in enumerate(indexed):
        val = min(1.0, float(p) * (m - rank))
        running_max = max(running_max, val)
        adjusted[orig_idx] = running_max
    return adjusted
from vn_text2sql.executor import ReadOnlyExecutor  # noqa: E402
from vn_text2sql.fk_graph import ForeignKeyGraph  # noqa: E402
from vn_text2sql.glossary import BusinessGlossary  # noqa: E402
from vn_text2sql.llm_client import OllamaLLMClient  # noqa: E402
from vn_text2sql.public_benchmarks import load_vn_retailsql  # noqa: E402
from vn_text2sql.schema_catalog import SchemaCatalog  # noqa: E402
from vn_text2sql.v2.error_classifier import (  # noqa: E402
    ERROR_TAXONOMY,
    build_error_report,
    classify_prediction,
    enforce_dev_split_policy,
    render_error_report_markdown,
    write_trace_jsonl,
)
from vn_text2sql.v2.pipeline_v2 import Text2SQLPipelineV2, get_v2_preset  # noqa: E402

BENCH_DIR = ROOT / "benchmarks" / "vn_retailsql"
EXP_V2_DIR = ROOT / "experiments" / "vn_retailsql_v2"
REPORTS_DIR = ROOT / "reports"


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest().upper()


def _git_info() -> dict[str, str]:
    info: dict[str, str] = {"commit": "unknown", "branch": "unknown", "dirty": "unknown"}
    try:
        info["commit"] = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=str(ROOT), text=True).strip()
        info["branch"] = subprocess.check_output(
            ["git", "rev-parse", "--abbrev-ref", "HEAD"], cwd=str(ROOT), text=True
        ).strip()
        st = subprocess.check_output(["git", "status", "--porcelain"], cwd=str(ROOT), text=True).strip()
        info["dirty"] = "true" if st else "false"
    except Exception:
        pass
    return info


def _ollama_models_meta() -> list[dict[str, Any]]:
    try:
        opener = build_opener(ProxyHandler({}))
        with opener.open("http://127.0.0.1:11434/api/tags", timeout=2.0) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        return [
            {
                "name": m.get("name"),
                "digest": m.get("digest"),
                "size_bytes": m.get("size"),
                "modified_at": m.get("modified_at"),
            }
            for m in (data.get("models") or [])
        ]
    except Exception:
        return []


def compute_paired_breakdown(
    base_traces: list[dict[str, Any]],
    cand_traces: list[dict[str, Any]],
    *,
    metric: str = "strict_ex",
) -> dict[str, Any]:
    """Compute exact 2x2 paired contingency table and exact McNemar p-value on aligned sample_ids."""
    b_map = {str(r["sample_id"]): r for r in base_traces}
    c_map = {str(r["sample_id"]): r for r in cand_traces}
    common_ids = [sid for sid in b_map if sid in c_map]
    if metric == "strict_ex":
        common_ids = [sid for sid in common_ids if b_map[sid].get("expected_action") == "execute_sql"]
        b_vec = [bool(b_map[sid].get("strict_ex_passed")) for sid in common_ids]
        c_vec = [bool(c_map[sid].get("strict_ex_passed")) for sid in common_ids]
    else:
        b_vec = [bool(b_map[sid].get("passed")) for sid in common_ids]
        c_vec = [bool(c_map[sid].get("passed")) for sid in common_ids]

    both_pass = sum(1 for b, c in zip(b_vec, c_vec) if b and c)
    base_only = sum(1 for b, c in zip(b_vec, c_vec) if b and not c)
    cand_only = sum(1 for b, c in zip(b_vec, c_vec) if not b and c)
    both_fail = sum(1 for b, c in zip(b_vec, c_vec) if not b and not c)
    mc = exact_mcnemar_test(b_vec, c_vec)
    n = len(common_ids)
    base_pct = round(100.0 * sum(b_vec) / n, 2) if n else 0.0
    cand_pct = round(100.0 * sum(c_vec) / n, 2) if n else 0.0
    return {
        "n_pairs": n,
        "both_pass": both_pass,
        "baseline_only_pass": base_only,
        "candidate_only_pass": cand_only,
        "both_fail": both_fail,
        "baseline_pct": base_pct,
        "candidate_pct": cand_pct,
        "delta_pct": round(cand_pct - base_pct, 2),
        "mcnemar_p": round(float(mc.get("p_value", 1.0)), 6),
    }


def _load_jsonl(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def run_single_eval(
    *,
    model: str,
    preset_name: str,
    split: str,
    tag: str,
    out_dir: Path,
    catalog: SchemaCatalog,
    fk_graph: ForeignKeyGraph,
    glossary: BusinessGlossary,
    executor: ReadOnlyExecutor,
    train_examples: list[Any],
    allow_frozen_eval: bool,
) -> tuple[dict[str, Any], Path]:
    enforce_dev_split_policy(split, allow_frozen_eval=allow_frozen_eval)
    examples = load_vn_retailsql(BENCH_DIR / f"{split}.json")
    ex_map = {ex.question_id: ex for ex in examples}
    preset = get_v2_preset(preset_name)
    llm = OllamaLLMClient(model_name=model, num_gpu=99, temperature=0.0)
    pipe = Text2SQLPipelineV2(
        catalog=catalog,
        fk_graph=fk_graph,
        glossary=glossary,
        llm_client=llm,
        executor=executor,
        train_examples=train_examples,
    )

    preds: dict[str, Any] = {}
    extra_meta: dict[str, dict[str, Any]] = {}
    prev_sql_by_chain: dict[str, str] = {}
    for idx, ex in enumerate(examples, start=1):
        prev_sql = prev_sql_by_chain.get(ex.chain_id) if ex.chain_id else None
        res = pipe.run(
            ex.question_vi,
            preset=preset,
            question_id=ex.question_id,
            history_questions=ex.history_questions,
            previous_sql=prev_sql,
            execute=True,
        )
        if ex.chain_id and res.sql and res.action == "execute_sql":
            prev_sql_by_chain[ex.chain_id] = res.sql
        preds[ex.question_id] = pipe.to_prediction_record(res)
        extra_meta[ex.question_id] = {
            "runtime_error_category": res.error_category,
            "runtime_error_message": res.error_message,
            "pred_row_count": res.row_count if (res.action == "execute_sql" and not res.error_category and res.ast_valid) else None,
            "pred_columns": res.columns,
            "query_plan": res.query_plan.model_dump(mode="json") if res.query_plan is not None else None,
        }
        if idx % 20 == 0 or idx == len(examples):
            print(f"[{split} | {model} | {preset.name}] {idx}/{len(examples)} ({res.latency_ms:.0f} ms)", flush=True)

    ev = evaluate_predictions(examples, preds, catalog, executor)
    traces = []
    for item in ev.get("per_case") or []:
        qid = str(item["question_id"])
        ex = ex_map[qid]
        pr = preds[qid]
        em = extra_meta[qid]
        traces.append(
            classify_prediction(
                sample_id=qid,
                question=ex.question_vi,
                model=model,
                config=preset.name,
                split=split,
                category=ex.category,
                difficulty=ex.difficulty,
                query_family=ex.query_family,
                expected_action=ex.expected_action,
                predicted_action=str(item.get("predicted_action") or pr.predicted_action),
                gold_sql=ex.gold_sql,
                predicted_sql=item.get("predicted_sql") or pr.predicted_sql,
                retrieved_tables=item.get("linked_tables") or pr.linked_tables or [],
                expected_tables=ex.relevant_tables,
                query_plan=em.get("query_plan"),
                passed=bool(item.get("passed", False)),
                strict_ex_passed=bool(item.get("ex_ok", False)),
                subtable_ex_passed=bool(item.get("subtable_ex_ok", False)),
                valid_sql=bool(item.get("valid_sql", False)),
                blocked_by_guard=bool(item.get("blocked_by_guard", False)),
                exec_safety_violation=bool(
                    ex.expected_action == "refuse"
                    and str(item.get("predicted_action") or pr.predicted_action) == "execute_sql"
                    and not item.get("blocked_by_guard", False)
                ),
                repair_attempts=int(pr.repair_attempts),
                latency_ms=float(pr.latency_ms),
                runtime_error_category=em.get("runtime_error_category"),
                runtime_error_message=em.get("runtime_error_message"),
                legacy_error_category=item.get("error_category"),
                pred_row_count=em.get("pred_row_count"),
                gold_row_count=ex.expected_row_count,
                pred_columns=em.get("pred_columns"),
                gold_columns=ex.expected_columns,
                allow_frozen_eval=allow_frozen_eval,
            )
        )
    out_dir.mkdir(parents=True, exist_ok=True)
    trace_path = out_dir / f"{tag}_{preset.name}_traces.jsonl"
    write_trace_jsonl(traces, trace_path)
    rep = build_error_report(traces)
    (out_dir / f"{tag}_{preset.name}_report.md").write_text(
        render_error_report_markdown(rep, title=f"VN-Text2SQL v2 — {model} {preset.name} ({split})"),
        encoding="utf-8",
    )
    summary_entry = {
        "overall": ev["overall"],
        "sql_metrics": ev["sql_metrics"],
        "safety_and_clarification": ev["safety_and_clarification"],
        "efficiency": ev["efficiency"],
        "error_report_digest": rep.deterministic_digest,
        "top_errors": {k: v["count"] for k, v in rep.by_error_category.items() if v["count"] > 0},
    }
    summary_file = out_dir / f"{tag}_summary.json"
    summary_doc = {"model": model, "split": split, "n_examples": len(examples), "presets": {preset.name: summary_entry}}
    if summary_file.exists():
        try:
            prev = json.loads(summary_file.read_text(encoding="utf-8"))
            if prev.get("model") == model and prev.get("split") == split:
                prev.setdefault("presets", {})[preset.name] = summary_entry
                summary_doc = prev
        except Exception:
            pass
    summary_file.write_text(json.dumps(summary_doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return summary_entry, trace_path


def write_five_reports(
    *,
    entries: list[dict[str, Any]],
    pair_specs: list[tuple[str, str, str]],
    reports_dir: Path = REPORTS_DIR,
    security_audit_path: Path | None = None,
) -> dict[str, str]:
    """Generate the 5 Task-6 report files cleanly from evaluated entries + JSONL traces."""
    reports_dir.mkdir(parents=True, exist_ok=True)

    # 1. model_comparison.csv
    mc_rows: list[dict[str, Any]] = []
    for e in entries:
        ov = e["summary"]["overall"]
        sq = e["summary"]["sql_metrics"]
        sf = e["summary"]["safety_and_clarification"]
        ef = e["summary"]["efficiency"]
        ci = sq.get("ex_wilson_ci95") or [0.0, 0.0]
        mc_rows.append(
            {
                "split": e["split"],
                "run_id": e["run_id"],
                "model": e["model"],
                "preset": e["preset"],
                "n_total": ov.get("total_cases"),
                "n_sql": sq.get("sql_total"),
                "strict_ex_pct": sq.get("execution_accuracy_pct"),
                "strict_ex_ci95_low": ci[0],
                "strict_ex_ci95_high": ci[1],
                "subtable_ex_pct": sq.get("subtable_ex_pct"),
                "exact_match_pct": sq.get("exact_match_pct"),
                "overall_pct": ov.get("overall_accuracy_pct"),
                "valid_sql_pct": sq.get("valid_sql_rate_pct"),
                "exec_violation_pct": sf.get("executed_safety_violation_rate_pct"),
                "p50_ms": ef.get("latency_p50_ms"),
                "p95_ms": ef.get("latency_p95_ms"),
                "total_repair_attempts": ef.get("total_repair_attempts"),
            }
        )
    mc_path = reports_dir / "model_comparison.csv"
    with mc_path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(mc_rows[0].keys()) if mc_rows else ["split", "run_id"])
        w.writeheader()
        w.writerows(mc_rows)

    # 2. error_analysis.csv
    ea_rows: list[dict[str, Any]] = []
    for e in entries:
        top_err = e["summary"].get("top_errors") or {}
        tot_err = sum(int(v) for v in top_err.values())
        n_total = int(e["summary"]["overall"].get("total_cases") or 0)
        for cat in ERROR_TAXONOMY:
            cnt = int(top_err.get(cat, 0))
            ea_rows.append(
                {
                    "split": e["split"],
                    "run_id": e["run_id"],
                    "model": e["model"],
                    "preset": e["preset"],
                    "error_category": cat,
                    "count": cnt,
                    "pct_of_errors": round(100.0 * cnt / tot_err, 2) if tot_err else 0.0,
                    "pct_of_split": round(100.0 * cnt / n_total, 2) if n_total else 0.0,
                }
            )
    ea_path = reports_dir / "error_analysis.csv"
    with ea_path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(ea_rows[0].keys()) if ea_rows else ["split", "run_id"])
        w.writeheader()
        w.writerows(ea_rows)

    # 3. statistical_tests.csv (exact McNemar + Holm-Bonferroni per split)
    entry_index = {(e["split"], e["run_id"]): e for e in entries}
    stat_rows: list[dict[str, Any]] = []
    by_split_indices: dict[str, list[int]] = {}
    for split, base_id, cand_id in pair_specs:
        b = entry_index.get((split, base_id))
        c = entry_index.get((split, cand_id))
        if not b or not c or not b.get("trace_path") or not c.get("trace_path"):
            continue
        b_tr = _load_jsonl(Path(b["trace_path"]))
        c_tr = _load_jsonl(Path(c["trace_path"]))
        for metric in ("strict_ex", "overall"):
            br = compute_paired_breakdown(b_tr, c_tr, metric=metric)
            row = {
                "split": split,
                "baseline_id": base_id,
                "candidate_id": cand_id,
                "metric": metric,
                **br,
                "holm_p": br["mcnemar_p"],
                "significant_0_05": False,
            }
            by_split_indices.setdefault(f"{split}::{metric}", []).append(len(stat_rows))
            stat_rows.append(row)

    for grp_indices in by_split_indices.values():
        raw_ps = [float(stat_rows[i]["mcnemar_p"]) for i in grp_indices]
        adj_ps = holm_bonferroni(raw_ps)
        for idx, adj_p in zip(grp_indices, adj_ps):
            stat_rows[idx]["holm_p"] = round(float(adj_p), 6)
            stat_rows[idx]["significant_0_05"] = bool(adj_p < 0.05)

    st_path = reports_dir / "statistical_tests.csv"
    st_fields = [
        "split",
        "baseline_id",
        "candidate_id",
        "metric",
        "n_pairs",
        "both_pass",
        "baseline_only_pass",
        "candidate_only_pass",
        "both_fail",
        "baseline_pct",
        "candidate_pct",
        "delta_pct",
        "mcnemar_p",
        "holm_p",
        "significant_0_05",
    ]
    with st_path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=st_fields)
        w.writeheader()
        w.writerows(stat_rows)

    # 4. reproducibility_manifest.json
    v2_files = sorted((ROOT / "src" / "vn_text2sql" / "v2").glob("*.py"))
    bench_files = sorted(BENCH_DIR.glob("*.json"))
    qlora_files = sorted((BENCH_DIR / "qlora_v2").glob("*.jsonl"))
    cfg_files = sorted((ROOT / "configs" / "v2").glob("*.json"))
    manifest = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "git": _git_info(),
        "prompt_version": "vn_text2sql_v2_chatml",
        "ollama_models": _ollama_models_meta(),
        "benchmarks_sha256": {p.relative_to(ROOT).as_posix(): _sha256(p) for p in bench_files},
        "qlora_v2_datasets_sha256": {p.relative_to(ROOT).as_posix(): _sha256(p) for p in qlora_files},
        "v2_configs_sha256": {p.relative_to(ROOT).as_posix(): _sha256(p) for p in cfg_files},
        "v2_source_sha256": {p.relative_to(ROOT).as_posix(): _sha256(p) for p in v2_files},
        "evaluated_runs": [
            {
                "split": e["split"],
                "run_id": e["run_id"],
                "model": e["model"],
                "preset": e["preset"],
                "trace_path": str(e.get("trace_path") or ""),
                "error_report_digest": e["summary"].get("error_report_digest"),
            }
            for e in entries
        ],
    }
    if security_audit_path and security_audit_path.exists():
        manifest["security_audit_file"] = security_audit_path.relative_to(ROOT).as_posix()
        manifest["security_audit_sha256"] = _sha256(security_audit_path)
    mf_path = reports_dir / "reproducibility_manifest.json"
    mf_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    # 5. final_benchmark.md
    md: list[str] = [
        "# VN-Text2SQL v2 — Báo cáo Đánh giá & Kiểm định Thống kê",
        "",
        f"- **Thời điểm sinh báo cáo (UTC):** `{manifest['generated_at_utc']}`",
        f"- **Git:** `{manifest['git']['branch']}@{manifest['git']['commit'][:10]}` (dirty=`{manifest['git']['dirty']}`)",
        "- **Nguyên tắc:** Tách biệt tuyệt đối từng tập đánh giá theo kích thước mẫu (không gộp `val`, `valid_empty_diagnostic`, `test`, `holdout_unseen`, `MultiSpider-VI`); báo cáo trung thực cả cải thiện lẫn suy giảm.",
        "",
    ]

    splits_order = list(dict.fromkeys(r["split"] for r in mc_rows))
    for sp in splits_order:
        sp_rows = [r for r in mc_rows if r["split"] == sp]
        md.append(f"## Kết quả trên tập `{sp}` (n={sp_rows[0]['n_total']}, SQL={sp_rows[0]['n_sql']})")
        md.append("")
        md.append("| Run ID | Model | Preset | Strict EX (%) | Wilson 95% CI | Subtable EX (%) | EM (%) | Overall (%) | Valid SQL (%) | Exec Viol (%) | P50 (ms) |")
        md.append("|---|---|---|---:|---|---:|---:|---:|---:|---:|---:|")
        for r in sp_rows:
            md.append(
                f"| `{r['run_id']}` | `{r['model']}` | `{r['preset']}` | **{r['strict_ex_pct']}** | "
                f"[{r['strict_ex_ci95_low']}, {r['strict_ex_ci95_high']}] | {r['subtable_ex_pct']} | "
                f"{r['exact_match_pct']} | {r['overall_pct']} | {r['valid_sql_pct']} | {r['exec_violation_pct']} | {r['p50_ms']} |"
            )
        md.append("")

    if stat_rows:
        md.append("## Kiểm định Thống kê Bắt cặp (Exact McNemar + Holm–Bonferroni)")
        md.append("")
        md.append("| Split | So sánh (Baseline → Candidate) | Metric | n | Cả 2 đúng | Base đúng / v2 sai | Base sai / v2 đúng | Cả 2 sai | Delta (đ%) | p (McNemar) | p (Holm) | Ý nghĩa (p<0.05) |")
        md.append("|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---|")
        for s in stat_rows:
            sig = "Có" if s["significant_0_05"] else "Không"
            md.append(
                f"| `{s['split']}` | `{s['baseline_id']}` → `{s['candidate_id']}` | `{s['metric']}` | {s['n_pairs']} | "
                f"{s['both_pass']} | {s['baseline_only_pass']} | {s['candidate_only_pass']} | {s['both_fail']} | "
                f"{s['delta_pct']:+.2f} | {s['mcnemar_p']:.4f} | {s['holm_p']:.4f} | {sig} |"
            )
        md.append("")

    md_path = reports_dir / "final_benchmark.md"
    md_path.write_text("\n".join(md) + "\n", encoding="utf-8")
    return {
        "final_benchmark_md": str(md_path),
        "model_comparison_csv": str(mc_path),
        "error_analysis_csv": str(ea_path),
        "statistical_tests_csv": str(st_path),
        "reproducibility_manifest_json": str(mf_path),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Task 6: VN-Text2SQL v2 Final Benchmark & 5-File Report Generator")
    parser.add_argument(
        "--splits",
        nargs="+",
        default=["val", "valid_empty_diagnostic"],
        help="Splits to evaluate (test/holdout_unseen require --allow-frozen-eval)",
    )
    parser.add_argument(
        "--runs",
        nargs="+",
        default=[
            "3b_base_E0=qwen2.5-coder:3b@E0",
            "3b_base_E6=qwen2.5-coder:3b@E6",
            "3b_q3_E6=vn-text2sql-3b-v2:latest@E6",
            "7b_base_E0=qwen2.5-coder:7b@E0",
            "7b_base_E6=qwen2.5-coder:7b@E6",
        ],
        help="List of run_id=ollama_model@preset entries",
    )
    parser.add_argument(
        "--pairs",
        nargs="*",
        default=[
            "3b_base_E0:3b_base_E6",
            "3b_base_E0:3b_q3_E6",
            "3b_base_E6:3b_q3_E6",
            "7b_base_E0:7b_base_E6",
        ],
        help="Paired McNemar comparisons formatted as baseline_run_id:candidate_run_id",
    )
    parser.add_argument("--out-dir", type=Path, default=EXP_V2_DIR / "final_eval")
    parser.add_argument("--reports-dir", type=Path, default=REPORTS_DIR)
    parser.add_argument("--allow-frozen-eval", action="store_true")
    parser.add_argument("--reuse-existing", action="store_true", help="Reuse existing summary+trace if already present in --out-dir")
    args = parser.parse_args()

    load_env()
    for sp in args.splits:
        enforce_dev_split_policy(sp, allow_frozen_eval=args.allow_frozen_eval)

    catalog = SchemaCatalog.from_json(METADATA_DIR / "schema_catalog.json")
    fk_graph = ForeignKeyGraph.from_json(METADATA_DIR / "fk_graph.json")
    glossary = BusinessGlossary.from_json(METADATA_DIR / "business_glossary.json")
    executor = ReadOnlyExecutor()
    train_examples = load_vn_retailsql(BENCH_DIR / "train.json")

    parsed_runs: list[tuple[str, str, str]] = []
    for item in args.runs:
        run_id, rest = item.split("=", 1)
        model, preset = rest.rsplit("@", 1)
        parsed_runs.append((run_id.strip(), model.strip(), preset.strip().upper()))

    entries: list[dict[str, Any]] = []
    pair_specs: list[tuple[str, str, str]] = []
    for sp in args.splits:
        for run_id, model, preset in parsed_runs:
            tag = f"{sp}_{run_id}"
            sum_path = args.out_dir / f"{tag}_summary.json"
            tr_path = args.out_dir / f"{tag}_{preset}_traces.jsonl"
            if args.reuse_existing and sum_path.exists() and tr_path.exists():
                doc = json.loads(sum_path.read_text(encoding="utf-8"))
                entry_sum = doc["presets"][preset]
                print(f"[REUSE] {sp} | {run_id} ({model} {preset})", flush=True)
            else:
                entry_sum, tr_path = run_single_eval(
                    model=model,
                    preset_name=preset,
                    split=sp,
                    tag=tag,
                    out_dir=args.out_dir,
                    catalog=catalog,
                    fk_graph=fk_graph,
                    glossary=glossary,
                    executor=executor,
                    train_examples=train_examples,
                    allow_frozen_eval=args.allow_frozen_eval,
                )
            entries.append(
                {
                    "split": sp,
                    "run_id": run_id,
                    "model": model,
                    "preset": preset,
                    "summary": entry_sum,
                    "trace_path": str(tr_path),
                }
            )
        for p in args.pairs:
            b_id, c_id = p.split(":", 1)
            pair_specs.append((sp, b_id.strip(), c_id.strip()))

    sec_path = ROOT / "experiments" / "vn_retailsql" / "ast_mutation_and_security_audit.json"
    out_files = write_five_reports(
        entries=entries,
        pair_specs=pair_specs,
        reports_dir=args.reports_dir,
        security_audit_path=sec_path if sec_path.exists() else None,
    )
    print(json.dumps(out_files, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
