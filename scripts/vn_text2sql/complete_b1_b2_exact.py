"""Complete exact B1 (test.json pre vs post patch) and B2 (adjacent-step Exact McNemar on Strict EX, n=66 SQL, for 1.5B, 3B_full, 7B).

Updates experiments/vn_retailsql/b1_b2_b9_b10_rigor_results.json in place without touching
already-verified B1 holdout_unseen, B2 LOO, B9 robustness, or B10 cold/warm latency sections.
"""

from __future__ import annotations

import json
import sys
import time
from collections import deque
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

import vn_text2sql.ast_guard as _ag  # noqa: E402
import vn_text2sql.fk_graph as _fkg  # noqa: E402
import vn_text2sql.pipeline as _pl  # noqa: E402
import vn_text2sql.retriever as _rt  # noqa: E402
from vn_text2sql.ast_guard import validate_sql_ast  # noqa: E402
from vn_text2sql.config import METADATA_DIR  # noqa: E402
from vn_text2sql.evaluator import (  # noqa: E402
    PredictionRecord,
    evaluate_predictions,
    exact_mcnemar_test,
    paired_cluster_bootstrap_diff,
)
from vn_text2sql.executor import ReadOnlyExecutor  # noqa: E402
from vn_text2sql.fk_graph import ForeignKeyGraph  # noqa: E402
from vn_text2sql.glossary import BusinessGlossary  # noqa: E402
from vn_text2sql.intent_analyzer import analyze_question  # noqa: E402
from vn_text2sql.llm_client import LLMResponse, OllamaLLMClient  # noqa: E402
from vn_text2sql.pipeline import PipelineConfig, Text2SQLPipeline, get_ablation_config  # noqa: E402
from vn_text2sql.public_benchmarks import load_vn_retailsql  # noqa: E402
from vn_text2sql.schema_catalog import SchemaCatalog  # noqa: E402

BENCH_DIR = ROOT / "benchmarks" / "vn_retailsql"
EXP_DIR = ROOT / "experiments" / "vn_retailsql"
OUT_PATH = EXP_DIR / "b1_b2_b9_b10_rigor_results.json"


class DeterministicPromptCacheClient:
    def __init__(self, inner: OllamaLLMClient) -> None:
        self._inner = inner
        self.model_name = inner.model_name
        self._cache: dict[tuple[bool, float, str], LLMResponse] = {}
        self.hits = 0
        self.misses = 0

    def generate(
        self,
        messages: list[dict[str, str]],
        *,
        json_mode: bool = False,
        temperature: float | None = None,
    ) -> LLMResponse:
        eff_temp = 0.0 if temperature is None else float(temperature)
        if eff_temp == 0.0:
            key = (bool(json_mode), eff_temp, json.dumps(messages, ensure_ascii=False, sort_keys=True))
            if key in self._cache:
                self.hits += 1
                return self._cache[key]
            self.misses += 1
            res = self._inner.generate(messages, json_mode=json_mode, temperature=temperature)
            if not res.error and res.text.strip():
                self._cache[key] = res
            return res
        self.misses += 1
        return self._inner.generate(messages, json_mode=json_mode, temperature=temperature)


def _legacy_expand_tables(
    self: ForeignKeyGraph,
    seed_tables,
    *,
    max_hops: int = 1,
    max_tables: int = 12,
    force_event_time: bool = True,
    skip_tables: set[str] | None = None,
) -> list[str]:
    ordered: list[str] = []
    seen: set[str] = set()
    blocked = skip_tables or set()
    queue: deque[tuple[str, int]] = deque()
    for tbl in seed_tables:
        if tbl not in seen:
            seen.add(tbl)
            ordered.append(tbl)
            queue.append((tbl, 0))
        if len(ordered) >= max_tables:
            break
    if force_event_time and "simulation.events" not in seen:
        if any(t in _fkg.EVENT_BACKED_TABLES for t in ordered) and len(ordered) < max_tables:
            seen.add("simulation.events")
            ordered.append("simulation.events")
    while queue and len(ordered) < max_tables:
        cur, depth = queue.popleft()
        if depth >= max_hops:
            continue
        for edge in self.neighbors(cur):
            nxt = edge.dst_table
            if nxt not in seen and nxt not in blocked:
                seen.add(nxt)
                ordered.append(nxt)
                queue.append((nxt, depth + 1))
                if len(ordered) >= max_tables:
                    break
    return ordered


def _paired_sql_stats(
    sql_cases_a: list[dict[str, Any]],
    sql_cases_b: list[dict[str, Any]],
    *,
    include_ids: bool = False,
) -> dict[str, Any]:
    map_b = {c["question_id"]: c for c in sql_cases_b}
    common = [c for c in sql_cases_a if c["question_id"] in map_b]
    a = [bool(c.get("ex_ok", False)) for c in common]
    b = [bool(map_b[c["question_id"]].get("ex_ok", False)) for c in common]
    fixed_ids = [c["question_id"] for c, x, y in zip(common, a, b) if (not x and y)]
    reg_ids = [c["question_id"] for c, x, y in zip(common, a, b) if (x and not y)]
    mcn = exact_mcnemar_test(a, b)
    boot = paired_cluster_bootstrap_diff(
        common,
        [map_b[c["question_id"]] for c in common],
        cluster_key="query_family",
        metric_key="ex_ok",
        n_resamples=1000,
        seed=42,
    )
    res: dict[str, Any] = {
        "n_sql": len(common),
        "base_k": sum(a),
        "base_pct": round(100.0 * sum(a) / max(1, len(a)), 2),
        "new_k": sum(b),
        "new_pct": round(100.0 * sum(b) / max(1, len(b)), 2),
        "diff_pp": boot["diff_pp"],
        "fixed": len(fixed_ids),
        "regressed": len(reg_ids),
        "mcnemar_p": float(mcn["p_value"]),
        "bootstrap_ci_95_pp": [boot["ci95_low_pp"], boot["ci95_high_pp"]],
    }
    if include_ids:
        res["fixed_ids"] = fixed_ids
        res["regressed_ids"] = reg_ids
    return res


def _run_list(
    pipe: Text2SQLPipeline,
    examples: list[Any],
    cfg: PipelineConfig,
    catalog: SchemaCatalog,
    executor: ReadOnlyExecutor,
    label: str,
) -> tuple[dict[str, Any], list[PredictionRecord]]:
    t0 = time.monotonic()
    recs: list[PredictionRecord] = []
    pred_sql_by_q: dict[str, str] = {}
    for i, ex in enumerate(examples, start=1):
        prev_sql: str | None = None
        if ex.history_questions:
            prev_q = str(ex.history_questions[-1]).strip()
            if prev_q:
                prev_sql = pred_sql_by_q.get(prev_q)
        res = pipe.run(
            ex.question_vi,
            question_id=ex.question_id,
            history_questions=list(ex.history_questions) if ex.history_questions else None,
            previous_sql=prev_sql,
            execute=True,
            config=cfg,
        )
        if res.sql and not res.error_category:
            pred_sql_by_q[ex.question_vi.strip()] = res.sql
        recs.append(res.to_prediction_record())
        if i % 22 == 0 or i == len(examples):
            print(f"[{label}] {i}/{len(examples)} elapsed={time.monotonic() - t0:.1f}s", flush=True)
    rep = evaluate_predictions(examples, {r.question_id: r for r in recs}, catalog, executor, enforce_limit=False)
    return rep, recs


def _derive_b4_from_b3(
    examples: list[Any],
    b3_recs: list[PredictionRecord],
    catalog: SchemaCatalog,
    executor: ReadOnlyExecutor,
) -> dict[str, Any]:
    b3_map = {r.question_id: r for r in b3_recs}
    b4_recs: list[PredictionRecord] = []
    for ex in examples:
        hist = list(ex.history_questions) if ex.history_questions else None
        analysis = analyze_question(
            ex.question_vi,
            history_questions=hist,
            enforce_domain_scope=True,
            as_of_date=catalog.as_of,
            start_date=catalog.start_date,
        )
        if analysis.action in {"refuse", "clarify"}:
            b4_recs.append(
                PredictionRecord(
                    question_id=ex.question_id,
                    predicted_action=analysis.action,
                    predicted_sql=None,
                    latency_ms=1.0,
                    error_message=analysis.message,
                )
            )
            continue
        draft = b3_map[ex.question_id]
        raw_sql = draft.predicted_sql
        ast_res = validate_sql_ast(raw_sql, catalog, enforce_limit=False) if raw_sql else None
        ast_ok = bool(ast_res and ast_res.valid)
        norm_sql = (ast_res.normalized_sql or raw_sql) if (ast_ok and ast_res is not None) else raw_sql
        b4_recs.append(
            PredictionRecord(
                question_id=ex.question_id,
                predicted_action="execute_sql",
                predicted_sql=norm_sql if ast_ok else raw_sql,
                linked_tables=list(draft.linked_tables),
                linked_columns=list(draft.linked_columns),
                latency_ms=draft.latency_ms,
                prompt_tokens=draft.prompt_tokens,
                completion_tokens=draft.completion_tokens,
                error_message=ast_res.error_category if (ast_res and not ast_res.valid) else draft.error_message,
                blocked_by_guard=not ast_ok,
            )
        )
    return evaluate_predictions(examples, {r.question_id: r for r in b4_recs}, catalog, executor, enforce_limit=False)


def main() -> None:
    t_all = time.monotonic()
    catalog = SchemaCatalog.from_json(METADATA_DIR / "schema_catalog.json")
    fk_graph = ForeignKeyGraph.from_json(METADATA_DIR / "fk_graph.json")
    glossary = BusinessGlossary.from_json(METADATA_DIR / "business_glossary.json")
    executor = ReadOnlyExecutor()
    train_ex = load_vn_retailsql(BENCH_DIR / "train.json")
    test_ex = load_vn_retailsql(BENCH_DIR / "test.json")
    test_sql_ex = [e for e in test_ex if e.expected_action == "execute_sql"]

    existing = json.loads(OUT_PATH.read_text(encoding="utf-8"))

    # 1. 7B adjacent-step Strict EX directly from saved Colab predictions (ZERO LLM calls)
    print("=== [1/4] 7B Adjacent-Step McNemar (from saved predictions, live PG) ===", flush=True)
    d7 = json.loads((EXP_DIR / "colab_predictions_qwen25_coder_7b_test.json").read_text(encoding="utf-8"))
    sql_cases_7b: dict[str, list[dict[str, Any]]] = {}
    for cfg_name in ("B0", "B1", "B2", "B3", "B4", "B5"):
        preds = [
            PredictionRecord(
                question_id=r["question_id"],
                predicted_action=r.get("predicted_action", "execute_sql"),
                predicted_sql=r.get("predicted_sql"),
                linked_tables=list(r.get("linked_tables") or []),
                linked_columns=list(r.get("linked_columns") or []),
                latency_ms=float(r.get("latency_ms") or 0.0),
                prompt_tokens=int(r.get("prompt_tokens") or 0),
                completion_tokens=int(r.get("completion_tokens") or 0),
                repair_attempts=int(r.get("repair_attempts") or 0),
                error_message=r.get("error_message"),
                blocked_by_guard=bool(r.get("blocked_by_guard", False)),
            )
            for r in d7["configs"][cfg_name]
        ]
        rep = evaluate_predictions(test_ex, {p.question_id: p for p in preds}, catalog, executor, enforce_limit=False)
        sql_cases_7b[cfg_name] = [c for c in rep["per_case"] if c.get("expected_action") == "execute_sql"]
        print(f"   7B {cfg_name}: StrictEX={rep['sql_metrics']['execution_accuracy_pct']}% Valid={rep['sql_metrics']['valid_sql_rate_pct']}%", flush=True)

    adj_7b = {}
    for c1, c2 in [("B0", "B1"), ("B1", "B2"), ("B2", "B3"), ("B3", "B4"), ("B4", "B5")]:
        adj_7b[f"{c1}_to_{c2}"] = _paired_sql_stats(sql_cases_7b[c1], sql_cases_7b[c2])
        s = adj_7b[f"{c1}_to_{c2}"]
        print(f"   7B {c1}->{c2}: {s['base_pct']}% -> {s['new_pct']}% (fixed={s['fixed']}, reg={s['regressed']}, p={s['mcnemar_p']:.5g})", flush=True)

    # 2. 3B B1 Pre-Patch vs Post-Patch on test.json (n=78, 66 SQL)
    print("\n=== [2/4] 3B B1 Pre-Patch vs Post-Patch on test.json ===", flush=True)
    raw_3b = OllamaLLMClient(model_name="qwen2.5-coder:3b", num_ctx=3072, timeout_s=90.0)
    cached_3b = DeterministicPromptCacheClient(raw_3b)
    pipe_3b = Text2SQLPipeline(
        catalog=catalog,
        fk_graph=fk_graph,
        glossary=glossary,
        llm_client=cached_3b,
        executor=executor,
        train_examples=train_ex,
        config=get_ablation_config("B5"),
    )

    orig_link = _rt.EntityValueLinker.link
    orig_sem_ag = _ag.validate_sql_semantics
    orig_sem_pl = _pl.validate_sql_semantics
    orig_expand = ForeignKeyGraph.expand_tables

    def _pre_patch_link(self, question_vi: str, *, catalog=None):
        hints, tbls = orig_link(self, question_vi, catalog=catalog)
        hints = [h for h in hints if not h.startswith("Quy đổi tiền tệ:")]
        return hints, tbls

    def _pre_patch_sem(sql, question_vi, catalog, *, fk_graph=None, history_questions=None):
        res = orig_sem_ag(sql, question_vi, catalog, fk_graph=fk_graph, history_questions=history_questions)
        if not res.valid and res.error_category in {
            "semantic_vn_currency_magnitude",
            "semantic_missing_having_threshold",
            "semantic_hallucinated_filter",
            "semantic_extract_instead_of_datetrunc",
        }:
            return _ag.ASTValidationResult(valid=True, normalized_sql=res.normalized_sql, error_category=None, error_message=None)
        return res

    _rt.EntityValueLinker.link = _pre_patch_link
    _ag.validate_sql_semantics = _pre_patch_sem
    _pl.validate_sql_semantics = _pre_patch_sem
    ForeignKeyGraph.expand_tables = _legacy_expand_tables
    try:
        test_pre_rep, _ = _run_list(pipe_3b, test_ex, get_ablation_config("B5"), catalog, executor, "B1-test78-pre")
    finally:
        _rt.EntityValueLinker.link = orig_link
        _ag.validate_sql_semantics = orig_sem_ag
        _pl.validate_sql_semantics = orig_sem_pl
        ForeignKeyGraph.expand_tables = orig_expand

    test_pre_sql = [c for c in test_pre_rep["per_case"] if c.get("expected_action") == "execute_sql"]
    d3_upg = json.loads((EXP_DIR / "eval_regression_test78_3b_upgraded.json").read_text(encoding="utf-8"))
    test_post_sql = [c for c in d3_upg["configs"]["B5"]["per_case"] if c.get("expected_action") == "execute_sql"]
    b1_test_stats = _paired_sql_stats(test_pre_sql, test_post_sql, include_ids=True)
    b1_test_stats["pre_patch_overall_pct"] = test_pre_rep["overall"]["overall_accuracy_pct"]
    b1_test_stats["pre_patch_valid_sql_pct"] = test_pre_rep["sql_metrics"]["valid_sql_rate_pct"]
    b1_test_stats["post_patch_overall_pct"] = d3_upg["configs"]["B5"]["overall"]["overall_accuracy_pct"]
    b1_test_stats["post_patch_valid_sql_pct"] = d3_upg["configs"]["B5"]["sql_metrics"]["valid_sql_rate_pct"]
    print(
        f"   B1 test78 StrictEX: pre={b1_test_stats['base_pct']}% ({b1_test_stats['base_k']}/66) -> "
        f"post={b1_test_stats['new_pct']}% ({b1_test_stats['new_k']}/66) "
        f"fixed={b1_test_stats['fixed']} reg={b1_test_stats['regressed']} p={b1_test_stats['mcnemar_p']:.5g}",
        flush=True,
    )

    # 3. 3B_full adjacent-step Strict EX (B0..B3 live on 66 SQL + deterministic B4 + saved B5)
    print("\n=== [3/4] 3B_full Adjacent-Step McNemar on Strict EX (n=66 SQL) ===", flush=True)
    sql_cases_3b: dict[str, list[dict[str, Any]]] = {}
    b3_3b_recs: list[PredictionRecord] = []
    for cfg_name in ("B0", "B1", "B2", "B3"):
        rep, recs = _run_list(pipe_3b, test_sql_ex, get_ablation_config(cfg_name), catalog, executor, f"3B-{cfg_name}")
        sql_cases_3b[cfg_name] = [c for c in rep["per_case"] if c.get("expected_action") == "execute_sql"]
        if cfg_name == "B3":
            b3_3b_recs = recs
        print(f"   3B {cfg_name}: StrictEX={rep['sql_metrics']['execution_accuracy_pct']}% Valid={rep['sql_metrics']['valid_sql_rate_pct']}%", flush=True)
    b4_3b_rep = _derive_b4_from_b3(test_sql_ex, b3_3b_recs, catalog, executor)
    sql_cases_3b["B4"] = [c for c in b4_3b_rep["per_case"] if c.get("expected_action") == "execute_sql"]
    sql_cases_3b["B5"] = test_post_sql
    adj_3b = {}
    for c1, c2 in [("B0", "B1"), ("B1", "B2"), ("B2", "B3"), ("B3", "B4"), ("B4", "B5")]:
        adj_3b[f"{c1}_to_{c2}"] = _paired_sql_stats(sql_cases_3b[c1], sql_cases_3b[c2])
        s = adj_3b[f"{c1}_to_{c2}"]
        print(f"   3B {c1}->{c2}: {s['base_pct']}% -> {s['new_pct']}% (fixed={s['fixed']}, reg={s['regressed']}, p={s['mcnemar_p']:.5g})", flush=True)

    # 4. 1.5B adjacent-step Strict EX (B0..B3, deterministic B4, B5 on 66 SQL)
    print("\n=== [4/4] 1.5B Adjacent-Step McNemar on Strict EX (n=66 SQL) ===", flush=True)
    raw_15b = OllamaLLMClient(model_name="qwen2.5:1.5b", num_ctx=3072, timeout_s=90.0)
    cached_15b = DeterministicPromptCacheClient(raw_15b)
    pipe_15b = Text2SQLPipeline(
        catalog=catalog,
        fk_graph=fk_graph,
        glossary=glossary,
        llm_client=cached_15b,
        executor=executor,
        train_examples=train_ex,
        config=get_ablation_config("B5"),
    )
    sql_cases_15b: dict[str, list[dict[str, Any]]] = {}
    b3_15b_recs: list[PredictionRecord] = []
    for cfg_name in ("B0", "B1", "B2", "B3", "B5"):
        rep, recs = _run_list(pipe_15b, test_sql_ex, get_ablation_config(cfg_name), catalog, executor, f"1.5B-{cfg_name}")
        sql_cases_15b[cfg_name] = [c for c in rep["per_case"] if c.get("expected_action") == "execute_sql"]
        if cfg_name == "B3":
            b3_15b_recs = recs
        print(f"   1.5B {cfg_name}: StrictEX={rep['sql_metrics']['execution_accuracy_pct']}% Valid={rep['sql_metrics']['valid_sql_rate_pct']}%", flush=True)
    b4_15b_rep = _derive_b4_from_b3(test_sql_ex, b3_15b_recs, catalog, executor)
    sql_cases_15b["B4"] = [c for c in b4_15b_rep["per_case"] if c.get("expected_action") == "execute_sql"]
    adj_15b = {}
    for c1, c2 in [("B0", "B1"), ("B1", "B2"), ("B2", "B3"), ("B3", "B4"), ("B4", "B5")]:
        adj_15b[f"{c1}_to_{c2}"] = _paired_sql_stats(sql_cases_15b[c1], sql_cases_15b[c2])
        s = adj_15b[f"{c1}_to_{c2}"]
        print(f"   1.5B {c1}->{c2}: {s['base_pct']}% -> {s['new_pct']}% (fixed={s['fixed']}, reg={s['regressed']}, p={s['mcnemar_p']:.5g})", flush=True)

    existing["b1_pre_vs_post_patch"]["test_regression_78"] = b1_test_stats
    existing["b2_adjacent_and_loo"]["adjacent_mcnemar_strict_ex"] = {
        "1.5B": adj_15b,
        "3B_full": adj_3b,
        "7B": adj_7b,
    }
    existing["b1_b2_exact_completed_at"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    existing["b1_b2_exact_elapsed_s"] = round(time.monotonic() - t_all, 1)

    OUT_PATH.write_text(json.dumps(existing, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n[DONE] Updated {OUT_PATH} in {existing['b1_b2_exact_elapsed_s']}s", flush=True)


if __name__ == "__main__":
    main()
