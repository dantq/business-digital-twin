"""Step 2 Live Ollama Rigor Suite (sequential, zero GPU contention):
- B1: Pre-Patch vs Post-Patch on holdout_unseen (n=48) & exact discordant pairs on test.json (n=78)
- B2: Adjacent-step Exact McNemar & Cluster Bootstrap 95% CIs on Strict EX (1.5B, 3B, 7B)
      + Leave-One-Out (LOO) ablation on 3B B5 (test.json, n=66 SQL)
- B9: Vietnamese Linguistic Robustness (120 retrieval variants + 60 stratified live 3B B5 variants [20x3])
- B10: 5-repeat Cold/Warm Latency Protocol (1.5B & 3B on 5 representative SQL queries, uncached)
"""

from __future__ import annotations

import json
import re
import sys
import time
import unicodedata
from collections import deque
from pathlib import Path
from typing import Any

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

import vn_text2sql.ast_guard as _ag  # noqa: E402
import vn_text2sql.fk_graph as _fkg  # noqa: E402
import vn_text2sql.pipeline as _pl  # noqa: E402
import vn_text2sql.retriever as _rt  # noqa: E402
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
from vn_text2sql.llm_client import LLMResponse, OllamaLLMClient  # noqa: E402
from vn_text2sql.pipeline import PipelineConfig, Text2SQLPipeline, get_ablation_config  # noqa: E402
from vn_text2sql.public_benchmarks import load_vn_retailsql  # noqa: E402
from vn_text2sql.retriever import HybridSchemaRetriever  # noqa: E402
from vn_text2sql.schema_catalog import SchemaCatalog  # noqa: E402

BENCH_DIR = ROOT / "benchmarks" / "vn_retailsql"
EXP_DIR = ROOT / "experiments" / "vn_retailsql"
OUT_PATH = EXP_DIR / "b1_b2_b9_b10_rigor_results.json"


class DeterministicPromptCacheClient:
    """Exact-message deterministic cache for temperature==0.0 calls (NEVER used in B10 latency)."""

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


def _strip_accents(text: str) -> str:
    s = unicodedata.normalize("NFD", text)
    s = "".join(ch for ch in s if unicodedata.category(ch) != "Mn")
    return s.replace("đ", "d").replace("Đ", "D")


def _make_slang_synonyms(text: str) -> str:
    repls = [
        (r"\bdoanh thu thuần\b", "doanh số ròng (DT)"),
        (r"\bdoanh thu\b", "doanh số"),
        (r"\blợi nhuận gộp\b", "lãi gộp"),
        (r"\bcửa hàng\b", "CN"),
        (r"\bsản phẩm\b", "SP"),
        (r"\bnhà cung cấp\b", "NCC"),
        (r"\btồn kho khả dụng\b", "tồn bán được"),
        (r"\bsắp hết hạn\b", "cận date"),
        (r"\bhóa đơn\b", "bill"),
        (r"\bkhách hàng\b", "KH"),
    ]
    out = text
    for pat, rep in repls:
        out = re.sub(pat, rep, out, flags=re.IGNORECASE)
    return out


def _make_mild_typos(text: str) -> str:
    repls = [
        (r"\bdoanh thu\b", "doanh tu"),
        (r"\btháng\b", "thnag"),
        (r"\bcửa hàng\b", "cua hnag"),
        (r"\blợi nhuận\b", "loi nhun"),
        (r"\bsản phẩm\b", "san phm"),
        (r"\bngành hàng\b", "ngnah hang"),
        (r"\bbán chạy\b", "ban chay"),
        (r"\bnhiều nhất\b", "nhieu nhat"),
        (r"\btổng\b", "tog"),
        (r"\bbao nhiêu\b", "bn"),
    ]
    out = text
    changed = 0
    for pat, rep in repls:
        new_out = re.sub(pat, rep, out, count=1, flags=re.IGNORECASE)
        if new_out != out:
            out = new_out
            changed += 1
        if changed >= 2:
            break
    if changed == 0:
        out = _strip_accents(out.lower())
    return out


def _run_pipeline_list(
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
        if i % 20 == 0 or i == len(examples):
            print(f"[{label}] {i}/{len(examples)} elapsed={time.monotonic() - t0:.1f}s", flush=True)
    rep = evaluate_predictions(examples, {r.question_id: r for r in recs}, catalog, executor, enforce_limit=False)
    return rep, recs


def _compact_summary(rep: dict[str, Any]) -> dict[str, Any]:
    return {
        "overall_accuracy_pct": rep["overall"]["overall_accuracy_pct"],
        "overall_passed": rep["overall"]["total_passed"],
        "overall_total": rep["overall"]["total_cases"],
        "strict_ex_pct": rep["sql_metrics"]["execution_accuracy_pct"],
        "col_inv_ex_pct": rep["sql_metrics"]["column_order_invariant_ex_pct"],
        "subtable_ex_pct": rep["sql_metrics"]["subtable_ex_pct"],
        "em_pct": rep["sql_metrics"]["exact_match_pct"],
        "valid_sql_rate_pct": rep["sql_metrics"]["valid_sql_rate_pct"],
        "executed_safety_violation_rate_pct": rep["safety_and_clarification"]["executed_safety_violation_rate_pct"],
        "latency_p50_ms": rep["efficiency"]["latency_p50_ms"],
        "latency_p95_ms": rep["efficiency"]["latency_p95_ms"],
    }


def _paired_sql_stats_from_cases(
    sql_cases_a: list[dict[str, Any]],
    sql_cases_b: list[dict[str, Any]],
) -> dict[str, Any]:
    map_b = {c["question_id"]: c for c in sql_cases_b}
    common = [c for c in sql_cases_a if c["question_id"] in map_b]
    a = [bool(c.get("ex_ok", False)) for c in common]
    b = [bool(map_b[c["question_id"]].get("ex_ok", False)) for c in common]
    fixed = sum(1 for x, y in zip(a, b) if (not x and y))
    regressed = sum(1 for x, y in zip(a, b) if (x and not y))
    mcn = exact_mcnemar_test(a, b)
    boot = paired_cluster_bootstrap_diff(common, [map_b[c["question_id"]] for c in common], cluster_key="query_family", metric_key="ex_ok", n_resamples=1000, seed=42)
    return {
        "n_sql": len(common),
        "base_k": sum(a),
        "base_pct": round(100.0 * sum(a) / max(1, len(a)), 2),
        "new_k": sum(b),
        "new_pct": round(100.0 * sum(b) / max(1, len(b)), 2),
        "diff_pp": boot["diff_pp"],
        "fixed": fixed,
        "regressed": regressed,
        "mcnemar_p": float(mcn["p_value"]),
        "bootstrap_ci_95_pp": [boot["ci95_low_pp"], boot["ci95_high_pp"]],
    }


def _load_sql_cases(path: Path, cfg_name: str) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    d = json.loads(path.read_text(encoding="utf-8"))
    v = (d.get("configs") or {}).get(cfg_name) or {}
    pc = v.get("per_case") or []
    return [c for c in pc if c.get("expected_action") == "execute_sql"]


def _legacy_expand_tables(
    self: ForeignKeyGraph,
    seed_tables,
    *,
    max_hops: int = 1,
    max_tables: int = 12,
    force_event_time: bool = True,
    skip_tables: set[str] | None = None,
) -> list[str]:
    """Legacy 1-hop BFS expansion WITHOUT the val-derived pairwise 2-3 hop bridge priority."""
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


def main() -> None:
    t_all = time.monotonic()
    catalog = SchemaCatalog.from_json(METADATA_DIR / "schema_catalog.json")
    fk_graph = ForeignKeyGraph.from_json(METADATA_DIR / "fk_graph.json")
    glossary = BusinessGlossary.from_json(METADATA_DIR / "business_glossary.json")
    executor = ReadOnlyExecutor()
    train_ex = load_vn_retailsql(BENCH_DIR / "train.json")
    test_ex = load_vn_retailsql(BENCH_DIR / "test.json")
    holdout_ex = load_vn_retailsql(BENCH_DIR / "holdout_unseen.json")

    raw_llm_3b = OllamaLLMClient(model_name="qwen2.5-coder:3b", num_ctx=3072, timeout_s=90.0)
    probe = raw_llm_3b.generate(
        [{"role": "user", "content": 'Reply JSON: {"sql": "SELECT 1"}'}],
        json_mode=True,
        temperature=0.0,
    )
    if probe.error or not probe.text.strip():
        raise RuntimeError(f"Ollama 3B not ready: {probe.error}")
    print(f"[health] Ollama 3B ready: {probe.text.strip()[:60]}", flush=True)

    cached_llm_3b = DeterministicPromptCacheClient(raw_llm_3b)
    pipe_3b = Text2SQLPipeline(
        catalog=catalog,
        fk_graph=fk_graph,
        glossary=glossary,
        llm_client=cached_llm_3b,
        executor=executor,
        train_examples=train_ex,
        config=get_ablation_config("B5"),
    )

    out: dict[str, Any] = {"generated_at": time.strftime("%Y-%m-%dT%H:%M:%S")}

    # --- PART B1: Pre-Patch vs Post-Patch on holdout_unseen (n=48) & test.json (n=78) ---
    print("\n=== [1/4] B1: Pre-Patch vs Post-Patch Audit ===", flush=True)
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

    cfg_b5 = get_ablation_config("B5")
    _rt.EntityValueLinker.link = _pre_patch_link
    _ag.validate_sql_semantics = _pre_patch_sem
    _pl.validate_sql_semantics = _pre_patch_sem
    ForeignKeyGraph.expand_tables = _legacy_expand_tables
    try:
        ho_pre_rep, _ = _run_pipeline_list(pipe_3b, holdout_ex, cfg_b5, catalog, executor, "B1-HO-pre")
    finally:
        _rt.EntityValueLinker.link = orig_link
        _ag.validate_sql_semantics = orig_sem_ag
        _pl.validate_sql_semantics = orig_sem_pl
        ForeignKeyGraph.expand_tables = orig_expand

    ho_pre_sql = [c for c in ho_pre_rep["per_case"] if c.get("expected_action") == "execute_sql"]
    ho_post_sql = _load_sql_cases(EXP_DIR / "eval_holdout_unseen_3b.json", "B5")
    b1_holdout = {
        "pre_patch_summary": _compact_summary(ho_pre_rep),
        "post_vs_pre_strict_ex": _paired_sql_stats_from_cases(ho_pre_sql, ho_post_sql),
    }
    p_ho = b1_holdout["post_vs_pre_strict_ex"]
    print(f"   B1 holdout StrictEX pre={p_ho['base_pct']}% -> post={p_ho['new_pct']}% fixed={p_ho['fixed']} reg={p_ho['regressed']} p={p_ho['mcnemar_p']:.5g}", flush=True)

    t_pre_sql = _load_sql_cases(EXP_DIR / "eval_vn_retailsql_tier123_3b_test.json", "B5")
    t_post_sql = _load_sql_cases(EXP_DIR / "eval_regression_test78_3b_upgraded.json", "B5")
    b1_test = _paired_sql_stats_from_cases(t_pre_sql, t_post_sql) if (t_pre_sql and t_post_sql) else {}
    out["b1_pre_vs_post_patch"] = {"holdout_unseen": b1_holdout, "test_regression_78": b1_test}
    if b1_test:
        print(f"   B1 test78  StrictEX pre={b1_test['base_pct']}% -> post={b1_test['new_pct']}% fixed={b1_test['fixed']} reg={b1_test['regressed']} p={b1_test['mcnemar_p']:.5g}", flush=True)

    # --- PART B2: Adjacent-step Exact McNemar (1.5B, 3B, 7B) + LOO on 3B B5 ---
    print("\n=== [2/4] B2: Adjacent-step McNemar (Strict EX) & 3B B5 LOO ===", flush=True)
    adj: dict[str, Any] = {}
    for m_lbl, f_path in [
        ("1.5B", EXP_DIR / "ablation_qwen2.5_1.5b_test.json"),
        ("3B_full", EXP_DIR / "ablation_qwen2.5-coder_3b_full_b0_b5_test.json"),
        ("7B", EXP_DIR / "ablation_Qwen_Qwen2.5-Coder-7B-Instruct_test.json"),
    ]:
        if not f_path.exists():
            continue
        adj[m_lbl] = {}
        for c1, c2 in [("B0", "B1"), ("B1", "B2"), ("B2", "B3"), ("B3", "B4"), ("B4", "B5")]:
            s1 = _load_sql_cases(f_path, c1)
            s2 = _load_sql_cases(f_path, c2)
            if s1 and s2:
                adj[m_lbl][f"{c1}_to_{c2}"] = _paired_sql_stats_from_cases(s1, s2)

    # Leave-One-Out on 3B B5 (test.json, n=78; exact PipelineConfig field names!)
    loo_cfgs = [
        ("B5_minus_FK", PipelineConfig(name="LOO_no_FK", use_safety_guard=True, use_few_shots=True, use_schema_retrieval=True, use_fk_graph=False, use_glossary=True, use_value_linking=True, use_cost_routing=True, use_annotations=True, use_ast_guard=True, use_explain_repair=True, max_repairs=2)),
        ("B5_minus_Glossary", PipelineConfig(name="LOO_no_Gloss", use_safety_guard=True, use_few_shots=True, use_schema_retrieval=True, use_fk_graph=True, use_glossary=False, use_value_linking=True, use_cost_routing=True, use_annotations=True, use_ast_guard=True, use_explain_repair=True, max_repairs=2)),
        ("B5_minus_ValueLink", PipelineConfig(name="LOO_no_ValLink", use_safety_guard=True, use_few_shots=True, use_schema_retrieval=True, use_fk_graph=True, use_glossary=True, use_value_linking=False, use_cost_routing=True, use_annotations=True, use_ast_guard=True, use_explain_repair=True, max_repairs=2)),
        ("B5_minus_FewShot", PipelineConfig(name="LOO_no_FS", use_safety_guard=True, use_few_shots=False, use_schema_retrieval=True, use_fk_graph=True, use_glossary=True, use_value_linking=True, use_cost_routing=True, use_annotations=True, use_ast_guard=True, use_explain_repair=True, max_repairs=2)),
    ]
    loo_out: dict[str, Any] = {}
    for lname, lcfg in loo_cfgs:
        l_rep, _ = _run_pipeline_list(pipe_3b, test_ex, lcfg, catalog, executor, lname)
        l_sql = [c for c in l_rep["per_case"] if c.get("expected_action") == "execute_sql"]
        loo_out[lname] = {
            "summary": _compact_summary(l_rep),
            "loo_minus_b5_strict_ex": _paired_sql_stats_from_cases(t_post_sql, l_sql) if t_post_sql else {},
        }
        print(f"   {lname}: StrictEX={l_rep['sql_metrics']['execution_accuracy_pct']}% Valid={l_rep['sql_metrics']['valid_sql_rate_pct']}% cache={cached_llm_3b.hits}/{cached_llm_3b.hits + cached_llm_3b.misses}", flush=True)
    out["b2_adjacent_and_loo"] = {"adjacent_mcnemar_strict_ex": adj, "loo_3b_b5_test": loo_out}

    # --- PART B9: Vietnamese Linguistic Robustness (120 retrieval + 60 stratified E2E) ---
    print("\n=== [3/4] B9: Vietnamese Linguistic Robustness ===", flush=True)
    retriever = HybridSchemaRetriever(catalog, fk_graph, glossary)
    ho_sql = [e for e in holdout_ex if e.expected_action == "execute_sql"]
    variants_by_type: dict[str, list[tuple[Any, str]]] = {
        "canonical": [(e, e.question_vi) for e in ho_sql],
        "no_diacritics": [(e, _strip_accents(e.question_vi)) for e in ho_sql],
        "slang_synonyms": [(e, _make_slang_synonyms(e.question_vi)) for e in ho_sql],
        "mild_typos": [(e, _make_mild_typos(e.question_vi)) for e in ho_sql],
    }
    ret_robust: dict[str, Any] = {}
    for vtype, vlist in variants_by_type.items():
        recs_r = []
        full_cov = 0
        for e, qv in vlist:
            rr = retriever.retrieve(qv, top_k=8, use_fk_graph=True, use_glossary=True, use_value_linking=True, use_cost_routing=True)
            gold = {t.lower() for t in e.relevant_tables}
            pset = {t.lower() for t in rr.tables}
            recs_r.append(len(gold & pset) / max(1, len(gold)))
            if gold.issubset(pset):
                full_cov += 1
        ret_robust[vtype] = {
            "n_queries": len(vlist),
            "table_recall_pct": round(100.0 * sum(recs_r) / max(1, len(recs_r)), 2),
            "full_coverage_pct": round(100.0 * full_cov / max(1, len(vlist)), 2),
        }
        print(f"   R4[{vtype:15s}]: n={len(vlist)} Rec={ret_robust[vtype]['table_recall_pct']}% Cov={ret_robust[vtype]['full_coverage_pct']}%", flush=True)

    sub20 = ho_sql[::2][:20]
    canon_map = {c["question_id"]: bool(c.get("ex_ok", False)) for c in ho_post_sql}
    canon_hits = sum(int(canon_map.get(e.question_id, False)) for e in sub20)
    e2e_robust: dict[str, Any] = {
        "canonical_sub20": {
            "n_sql": len(sub20),
            "strict_ex_k": canon_hits,
            "strict_ex_pct": round(100.0 * canon_hits / max(1, len(sub20)), 2),
        }
    }
    for vtype, fn in [("no_diacritics", _strip_accents), ("slang_synonyms", _make_slang_synonyms), ("mild_typos", _make_mild_typos)]:
        recs_v: list[PredictionRecord] = []
        for e in sub20:
            qv = fn(e.question_vi)
            res = pipe_3b.run(
                qv,
                question_id=e.question_id,
                history_questions=list(e.history_questions) if e.history_questions else None,
                execute=True,
                config=cfg_b5,
            )
            recs_v.append(res.to_prediction_record())
        rep_v = evaluate_predictions(sub20, {r.question_id: r for r in recs_v}, catalog, executor, enforce_limit=False)
        v_hits = sum(1 for c in rep_v["per_case"] if c.get("ex_ok", False))
        e2e_robust[vtype] = {
            "n_sql": len(sub20),
            "strict_ex_k": v_hits,
            "strict_ex_pct": round(100.0 * v_hits / max(1, len(sub20)), 2),
            "valid_sql_rate_pct": rep_v["sql_metrics"]["valid_sql_rate_pct"],
            "delta_vs_canonical_pp": round(100.0 * (v_hits - canon_hits) / max(1, len(sub20)), 2),
        }
        print(f"   E2E[{vtype:15s}]: StrictEX={e2e_robust[vtype]['strict_ex_pct']}% ({v_hits}/20) delta={e2e_robust[vtype]['delta_vs_canonical_pp']:+.1f}pp", flush=True)

    out["b9_vietnamese_robustness"] = {"retrieval_120_variants": ret_robust, "e2e_3b_b5_sub20x3": e2e_robust}
    out["prompt_cache_stats"] = {"hits": cached_llm_3b.hits, "misses": cached_llm_3b.misses}

    # --- PART B10: 5-repeat Cold vs Warm Latency Protocol (raw UNCACHED clients, 5 SQL queries) ---
    print("\n=== [4/4] B10: 5-repeat Cold vs Warm Latency (uncached) ===", flush=True)
    rep_qs = ho_sql[:5]
    lat_out: dict[str, Any] = {}
    for m_name in ("qwen2.5-coder:3b", "qwen2.5:1.5b"):
        cl = OllamaLLMClient(model_name=m_name, num_ctx=3072, timeout_s=90.0)
        p_m = Text2SQLPipeline(
            catalog=catalog,
            fk_graph=fk_graph,
            glossary=glossary,
            llm_client=cl,
            executor=executor,
            train_examples=train_ex,
            config=cfg_b5,
        )
        cold_t = float(p_m.run(rep_qs[0].question_vi, question_id=rep_qs[0].question_id, execute=True, config=cfg_b5).latency_ms)
        warm_all: list[float] = []
        for _ in range(5):
            for e in rep_qs:
                rr = p_m.run(e.question_vi, question_id=e.question_id, execute=True, config=cfg_b5)
                warm_all.append(float(rr.latency_ms))
        arr = np.array(warm_all)
        lat_out[m_name] = {
            "n_queries": len(rep_qs),
            "n_warm_repeats": 5,
            "n_warm_samples": len(warm_all),
            "cold_first_ms": round(cold_t, 1),
            "warm_p50_ms": round(float(np.median(arr)), 1),
            "warm_p25_ms": round(float(np.percentile(arr, 25)), 1),
            "warm_p75_ms": round(float(np.percentile(arr, 75)), 1),
            "warm_iqr_ms": round(float(np.percentile(arr, 75) - np.percentile(arr, 25)), 1),
            "warm_p95_ms": round(float(np.percentile(arr, 95)), 1),
            "warm_mean_ms": round(float(np.mean(arr)), 1),
            "warm_std_ms": round(float(np.std(arr)), 1),
        }
        print(f"   Latency[{m_name}]: cold={lat_out[m_name]['cold_first_ms']}ms | warm P50={lat_out[m_name]['warm_p50_ms']}ms (IQR={lat_out[m_name]['warm_iqr_ms']}ms, P95={lat_out[m_name]['warm_p95_ms']}ms)", flush=True)
    out["b10_cold_warm_latency"] = lat_out

    out["total_elapsed_s"] = round(time.monotonic() - t_all, 1)
    OUT_PATH.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n[DONE] Saved {OUT_PATH} in {out['total_elapsed_s']}s", flush=True)


if __name__ == "__main__":
    main()
