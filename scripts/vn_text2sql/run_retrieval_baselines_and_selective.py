"""Step 1 Audit: B4/F2/H6 Retrieval Baselines (R0..R4 + BM25 + TF-IDF + SVD Dense + RRF + +-20% Sensitivity),
B11 Selective Answering / Risk-Coverage Curve & AURC,
C2/C3 Corpus Linguistic Statistics & Multi-Slice Test-Suite Gold SQL Audit,
B8 MultiSpider-VI Exact McNemar & Sampling Verification.
"""

from __future__ import annotations

import json
import math
import re
import sys
import time
from collections import Counter
from pathlib import Path
from typing import Any

import numpy as np
from sklearn.decomposition import TruncatedSVD
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from vn_text2sql.config import METADATA_DIR  # noqa: E402
from vn_text2sql.evaluator import exact_mcnemar_test, wilson_ci_95  # noqa: E402
from vn_text2sql.executor import ReadOnlyExecutor  # noqa: E402
from vn_text2sql.fk_graph import ForeignKeyGraph  # noqa: E402
from vn_text2sql.glossary import BusinessGlossary, normalize_vi  # noqa: E402
from vn_text2sql.public_benchmarks import load_vn_retailsql  # noqa: E402
from vn_text2sql.retriever import (  # noqa: E402
    HybridSchemaRetriever,
    SLOW_VIEW_PENALTIES,
    _BM25Index,
    _tokenize_vi,
)
from vn_text2sql.schema_catalog import SchemaCatalog  # noqa: E402

BENCH_DIR = ROOT / "benchmarks" / "vn_retailsql"
EXP_DIR = ROOT / "experiments" / "vn_retailsql"
OUT_PATH = EXP_DIR / "rq1_baselines_and_selective_answering.json"


def _load_sql_examples(fname: str) -> list[dict[str, Any]]:
    raw = json.loads((BENCH_DIR / fname).read_text(encoding="utf-8"))
    items = raw["examples"] if isinstance(raw, dict) else raw
    return [
        x for x in items
        if (x.get("expected_action") or x.get("action") or "execute_sql") == "execute_sql"
        and (x.get("relevant_tables") or x.get("gold_tables"))
    ]


def _eval_ranked_tables(examples: list[dict[str, Any]], get_tables_fn, top_k: int = 8) -> dict[str, Any]:
    recalls = []
    f1s = []
    full_cov = 0
    lens = []
    for ex in examples:
        gold = {t.lower() for t in (ex.get("relevant_tables") or ex.get("gold_tables") or [])}
        pred = [t.lower() for t in get_tables_fn(ex["question_vi"])[:top_k]]
        pset = set(pred)
        inter = len(gold & pset)
        rec = inter / max(1, len(gold))
        prec = inter / max(1, len(pset))
        f1 = (2 * prec * rec / (prec + rec)) if (prec + rec) > 0 else 0.0
        recalls.append(rec)
        f1s.append(f1)
        if gold.issubset(pset):
            full_cov += 1
        lens.append(len(pset))
    n = max(1, len(examples))
    return {
        "n_sql": len(examples),
        "table_recall_pct": round(100.0 * sum(recalls) / n, 2),
        "table_f1_pct": round(100.0 * sum(f1s) / n, 2),
        "full_coverage_pct": round(100.0 * full_cov / n, 2),
        "full_coverage_k": full_cov,
        "avg_tables": round(sum(lens) / n, 2),
    }


def run_b4_retrieval_baselines(
    catalog: SchemaCatalog,
    fk_graph: ForeignKeyGraph,
    glossary: BusinessGlossary,
) -> dict[str, Any]:
    ret = HybridSchemaRetriever(catalog, fk_graph, glossary)
    t_names = ret.table_names
    docs = ret.table_docs

    # Build SVD/LSA Dense Semantic Index (max components bounded by n_docs-1)
    svd_word_vec = TfidfVectorizer(ngram_range=(1, 2), min_df=1)
    tfidf_mat = svd_word_vec.fit_transform(docs)
    n_comp = min(48, tfidf_mat.shape[0] - 1, tfidf_mat.shape[1] - 1)
    svd = TruncatedSVD(n_components=n_comp, random_state=42)
    lsa_mat = svd.fit_transform(tfidf_mat)

    def _cost_mask(tbl: str) -> float:
        return SLOW_VIEW_PENALTIES.get(tbl, 0.0)

    def _rank_bm25(q: str) -> list[str]:
        s = ret._bm25.score_all(_tokenize_vi(normalize_vi(q)))
        order = np.argsort([-(s[i] + _cost_mask(t_names[i])) for i in range(len(t_names))])
        return [t_names[i] for i in order]

    def _rank_tfidf(q: str) -> list[str]:
        qn = normalize_vi(q)
        ws = cosine_similarity(ret._word_vec.transform([qn]), ret._word_mat).ravel()
        order = np.argsort([-(ws[i] + _cost_mask(t_names[i])) for i in range(len(t_names))])
        return [t_names[i] for i in order]

    def _rank_svd_dense(q: str) -> list[str]:
        qn = normalize_vi(q)
        qv = svd.transform(svd_word_vec.transform([qn]))
        ds = cosine_similarity(qv, lsa_mat).ravel()
        order = np.argsort([-(ds[i] + _cost_mask(t_names[i])) for i in range(len(t_names))])
        return [t_names[i] for i in order]

    def _rank_bm25_svd_rrf(q: str, k_rrf: int = 60) -> list[str]:
        r_b = _rank_bm25(q)
        r_d = _rank_svd_dense(q)
        pos_b = {t: i + 1 for i, t in enumerate(r_b)}
        pos_d = {t: i + 1 for i, t in enumerate(r_d)}
        scored = [(1.0 / (k_rrf + pos_b[t]) + 1.0 / (k_rrf + pos_d[t]), t) for t in t_names]
        scored.sort(key=lambda x: -x[0])
        return [t for _, t in scored]

    methods = {
        "R0_full_68": lambda q: t_names,
        "BM25_only_cost": _rank_bm25,
        "TFIDF_word_only_cost": _rank_tfidf,
        "SVD_LSA_dense_48d_cost": _rank_svd_dense,
        "BM25_plus_SVD_RRF60": _rank_bm25_svd_rrf,
        "R1_lex_hybrid": lambda q: ret.retrieve(q, top_k=8, use_fk_graph=False, use_glossary=False, use_value_linking=False, use_cost_routing=True).tables,
        "R2_plus_FK_BFS": lambda q: ret.retrieve(q, top_k=8, use_fk_graph=True, use_glossary=False, use_value_linking=False, use_cost_routing=True).tables,
        "R3_plus_Glossary": lambda q: ret.retrieve(q, top_k=8, use_fk_graph=True, use_glossary=True, use_value_linking=False, use_cost_routing=True).tables,
        "R4_plus_ValueLink": lambda q: ret.retrieve(q, top_k=8, use_fk_graph=True, use_glossary=True, use_value_linking=True, use_cost_routing=True).tables,
    }

    splits = {
        "val": _load_sql_examples("val.json"),
        "test": _load_sql_examples("test.json"),
        "holdout_unseen": _load_sql_examples("holdout_unseen.json"),
    }

    results: dict[str, Any] = {}
    for m_name, fn in methods.items():
        tk = 68 if m_name == "R0_full_68" else 8
        results[m_name] = {
            s_name: _eval_ranked_tables(s_ex, fn, top_k=tk)
            for s_name, s_ex in splits.items()
        }

    # H6: +-20% Sensitivity Analysis on lexical weights (0.45, 0.35, 0.20) & glossary decay
    sens_configs = [
        ("baseline_45_35_20", 0.45, 0.35, 0.20, 0.85),
        ("bm25_minus20_36_40_24", 0.36, 0.40, 0.24, 0.85),
        ("bm25_plus20_54_29_17", 0.54, 0.29, 0.17, 0.85),
        ("word_plus20_40_42_18", 0.40, 0.42, 0.18, 0.85),
        ("char_plus20_42_34_24", 0.42, 0.34, 0.24, 0.85),
        ("glossary_minus20_0.68", 0.45, 0.35, 0.20, 0.68),
        ("glossary_plus20_1.02", 0.45, 0.35, 0.20, 1.02),
    ]
    sensitivity: dict[str, Any] = {}
    for cname, wb, ww, wc, g_base in sens_configs:
        def _rank_custom(q: str, wb=wb, ww=ww, wc=wc, g_base=g_base) -> list[str]:
            qn = normalize_vi(q)
            qt = _tokenize_vi(qn)
            br = ret._bm25.score_all(qt)
            bn = br / max(1e-9, float(np.max(br))) if np.max(br) > 0 else br
            ws = cosine_similarity(ret._word_vec.transform([qn]), ret._word_mat).ravel()
            cs = cosine_similarity(ret._char_vec.transform([qn]), ret._char_mat).ravel()
            smap = {t_names[i]: float(wb * bn[i] + ww * ws[i] + wc * cs[i]) for i in range(len(t_names))}
            for rank_i, hit in enumerate(glossary.match_terms(q)):
                bonus = max(0.35, g_base - 0.12 * rank_i)
                for tbl in hit.get("tables", ()):
                    if tbl in smap:
                        smap[tbl] += bonus
            for tbl, pen in SLOW_VIEW_PENALTIES.items():
                if tbl in smap:
                    smap[tbl] += pen
            ranked = sorted(smap.items(), key=lambda kv: -kv[1])
            top = [t for t, _ in ranked[:6]]
            bridged = fk_graph.expand_tables(top, max_hops=2, max_tables=8)
            out = list(dict.fromkeys(top + [t for t in bridged if t in smap]))
            return out[:8]

        sensitivity[cname] = {
            s_name: _eval_ranked_tables(s_ex, _rank_custom, top_k=8)
            for s_name, s_ex in splits.items()
        }

    return {"baselines": results, "weight_sensitivity_pm20": sensitivity, "svd_components": n_comp}


def _compute_risk_coverage(items: list[tuple[float, int]]) -> dict[str, Any]:
    """Given (confidence, correct_0_1), compute selective accuracy vs coverage and AURC."""
    if not items:
        return {}
    # Sort descending by confidence (break ties deterministically)
    sorted_items = sorted(items, key=lambda x: -x[0])
    n = len(sorted_items)
    cum_correct = 0
    risks = []
    curve_points = {}
    targets = [100, 90, 80, 70, 60, 50, 40]
    for k, (_, corr) in enumerate(sorted_items, start=1):
        cum_correct += corr
        cov = k / n
        acc = cum_correct / k
        risk = 1.0 - acc
        risks.append(risk)
        pct = round(100.0 * cov)
        for tgt in targets:
            if tgt not in curve_points and abs(100.0 * cov - tgt) <= max(2.0, 100.0 / n):
                curve_points[tgt] = {
                    "coverage_pct": round(100.0 * cov, 1),
                    "answered": k,
                    "correct": cum_correct,
                    "strict_ex_pct": round(100.0 * acc, 2),
                    "risk_silent_err_pct": round(100.0 * risk, 2),
                }
    # Always ensure exact 100% point
    curve_points[100] = {
        "coverage_pct": 100.0,
        "answered": n,
        "correct": sum(c for _, c in sorted_items),
        "strict_ex_pct": round(100.0 * sum(c for _, c in sorted_items) / n, 2),
        "risk_silent_err_pct": round(100.0 * (1.0 - sum(c for _, c in sorted_items) / n), 2),
    }
    aurc = float(sum(risks) / n)
    # Random baseline AURC = overall risk
    base_acc = sum(c for _, c in sorted_items) / n
    return {
        "n_sql": n,
        "base_strict_ex_pct": round(100.0 * base_acc, 2),
        "base_risk_pct": round(100.0 * (1.0 - base_acc), 2),
        "aurc": round(aurc, 4),
        "random_aurc": round(1.0 - base_acc, 4),
        "aurc_gain": round((1.0 - base_acc) - aurc, 4),
        "curve": {str(k): curve_points[k] for k in sorted(curve_points.keys(), reverse=True)},
    }


def _extract_per_case_map(obj: dict[str, Any], preferred_keys: tuple[str, ...]) -> list[dict[str, Any]]:
    # Handle various saved JSON schemas gracefully
    if "per_case" in obj and isinstance(obj["per_case"], list):
        return obj["per_case"]
    if "cases" in obj and isinstance(obj["cases"], list):
        return obj["cases"]
    if "results" in obj and isinstance(obj["results"], dict):
        for k in preferred_keys:
            if k in obj["results"] and isinstance(obj["results"][k], dict):
                v = obj["results"][k]
                if "per_case" in v:
                    return v["per_case"]
                if "cases" in v:
                    return v["cases"]
    if "configs" in obj and isinstance(obj["configs"], dict):
        for k in preferred_keys:
            if k in obj["configs"] and isinstance(obj["configs"][k], dict):
                v = obj["configs"][k]
                if "per_case" in v:
                    return v["per_case"]
    for k in preferred_keys:
        if k in obj and isinstance(obj[k], dict):
            if "per_case" in obj[k]:
                return obj[k]["per_case"]
            if "cases" in obj[k]:
                return obj[k]["cases"]
    return []


def run_b11_selective_answering() -> dict[str, Any]:
    """Compute Risk-Coverage curve from non-leaky runtime diagnostic signals (AST, repairs, agreement, complexity)."""
    out: dict[str, Any] = {}

    def _score_from_case(c: dict[str, Any], agree_bonus: float | None = None) -> float:
        """STRICTLY zero-leakage runtime confidence score (NO gold/evaluator labels!)."""
        score = 0.65
        # Only runtime signals genuinely observable BEFORE seeing any gold answer:
        if c.get("blocked_by_guard"):
            score -= 0.45
        if c.get("runtime_error_category"):
            score -= 0.40
        if not bool(c.get("valid_sql", True)):
            score -= 0.35
        repairs = int(c.get("repair_attempts", 0) or 0)
        score -= 0.14 * min(repairs, 3)
        # Structural SQL complexity uncertainty penalty (from predicted SQL only)
        psql = (c.get("predicted_sql") or "").upper()
        n_joins = psql.count(" JOIN ")
        score -= 0.06 * min(n_joins, 4)
        if " WITH " in f" {psql} " or "OVER (" in psql or "OVER(" in psql:
            score -= 0.10
        if psql.count("SELECT ") >= 2:
            score -= 0.06
        if not c.get("predicted_sql"):
            score = 0.0
        # Empty-row caution (mild penalty since retail queries sometimes return 0 rows erroneously)
        pp = c.get("pred_preview")
        if isinstance(pp, list) and len(pp) == 0 and not c.get("blocked_by_guard") and c.get("predicted_sql"):
            score -= 0.15
        if agree_bonus is not None:
            score += agree_bonus
        return max(0.0, min(1.0, score))

    # 1. val_error_analysis_3b_improved.json (n=69 SQL)
    val_p = EXP_DIR / "val_error_analysis_3b_improved.json"
    if val_p.exists():
        vd = json.loads(val_p.read_text(encoding="utf-8"))
        vc = [c for c in _extract_per_case_map(vd, ("B5",)) if (c.get("expected_action") or c.get("gold_action") or "execute_sql") == "execute_sql"]
        items = [(_score_from_case(c), int(bool(c.get("ex_ok", c.get("execution_match", c.get("strict_ex", False)))))) for c in vc]
        if items:
            out["val_3b_b5_improved"] = _compute_risk_coverage(items)

    # 2. eval_regression_test78_3b_upgraded.json (n=66 SQL)
    reg_p = EXP_DIR / "eval_regression_test78_3b_upgraded.json"
    if reg_p.exists():
        rd = json.loads(reg_p.read_text(encoding="utf-8"))
        rc = [c for c in _extract_per_case_map(rd, ("B5", "B5_upgraded")) if (c.get("expected_action") or c.get("gold_action") or "execute_sql") == "execute_sql"]
        agree_map: dict[str, str] = {}
        b5p_cases = _extract_per_case_map(rd, ("B5_plus",))
        for bc in b5p_cases:
            qid = bc.get("question_id")
            if qid and bc.get("predicted_sql"):
                agree_map[qid] = " ".join(str(bc["predicted_sql"]).lower().split())
        items_single = []
        items_dual = []
        for c in rc:
            corr = int(bool(c.get("ex_ok", c.get("execution_match", c.get("strict_ex", False)))))
            items_single.append((_score_from_case(c), corr))
            qid = c.get("question_id")
            ps = " ".join(str(c.get("predicted_sql") or "").lower().split())
            if qid in agree_map and ps:
                same_tbls = set(re.findall(r"\b(?:from|join)\s+([a-z0-9_.]+)", ps)) == set(re.findall(r"\b(?:from|join)\s+([a-z0-9_.]+)", agree_map[qid]))
                bonus = 0.18 if same_tbls else -0.18
            else:
                bonus = 0.0
            items_dual.append((_score_from_case(c, agree_bonus=bonus), corr))
        if items_single:
            out["test_3b_b5_single"] = _compute_risk_coverage(items_single)
            out["test_3b_b5_plus_tbl_agree"] = _compute_risk_coverage(items_dual)

    # 3. eval_holdout_unseen_3b.json (n=40 SQL)
    ho_p = EXP_DIR / "eval_holdout_unseen_3b.json"
    if ho_p.exists():
        hd = json.loads(ho_p.read_text(encoding="utf-8"))
        hc = [c for c in _extract_per_case_map(hd, ("B5",)) if (c.get("expected_action") or c.get("gold_action") or "execute_sql") == "execute_sql"]
        items = [(_score_from_case(c), int(bool(c.get("ex_ok", c.get("execution_match", c.get("strict_ex", False)))))) for c in hc]
        if items:
            out["holdout_3b_b5"] = _compute_risk_coverage(items)

    # 4. MultiSpider-VI n=1000 7B predictions
    ms_cands = list(EXP_DIR.glob("preds_multispider_vi_1000*.json"))
    if ms_cands:
        md = json.loads(ms_cands[0].read_text(encoding="utf-8"))
        mc = md if isinstance(md, list) else _extract_per_case_map(md, ("B5_zs", "predictions", "B5"))
        if mc and isinstance(mc[0], dict):
            items = [(_score_from_case(c), int(bool(c.get("ex_ok", c.get("execution_match", c.get("ex", False)))))) for c in mc]
            if items:
                out["multispider_vi_1000_7b"] = _compute_risk_coverage(items)

    # Also record key keys of eval_holdout_unseen_3b.json for debugging if empty
    return out


def run_c2_c3_corpus_and_gold_audit(executor: ReadOnlyExecutor) -> dict[str, Any]:
    """C3 linguistic/SQL statistics + C2 automated determinism & sanity audit on all 430 gold SQLs."""
    files = [
        ("train", "train.json"),
        ("val", "val.json"),
        ("test", "test.json"),
        ("holdout_unseen", "holdout_unseen.json"),
        ("valid_empty_diagnostic", "valid_empty_diagnostic.json"),
    ]
    stats: dict[str, Any] = {}
    gold_audit: dict[str, Any] = {}
    store_pat = re.compile(r"\b(q\.?\s*[1357]|q\.?\s*10|quan\s*[1357]|quan\s*10|binh thanh|phu nhuan|tan binh|go vap|thu duc|thao dien|ben nghe|cho lon|phu my hung|hang xanh|cong hoa|quang trung|ba thang hai)\b")
    money_pat = re.compile(r"\b(\d+(?:[.,]\d+)?\s*(?:ty|trieu|nghin|vnd|dong)|doanh thu tren|lon hon\s*\d|vuot\s*\d)\b")
    time_pat = re.compile(r"\b(thang|quy|nam\s*202\d|ngay\s*\d|tuan|202[2-6])\b")
    channel_pat = re.compile(r"\b(pos|online|b2b|tai quay|truc tuyen|ban si|kenh)\b")

    for name, fname in files:
        raw_d = json.loads((BENCH_DIR / fname).read_text(encoding="utf-8"))
        data = raw_d["examples"] if isinstance(raw_d, dict) else raw_d
        words_lens = []
        char_lens = []
        vocab: set[str] = set()
        fam_counts: Counter[str] = Counter()
        sql_items = []
        n_time = n_money = n_store = n_channel = 0
        join_hist: Counter[str] = Counter()
        n_gb = n_hav = n_cte = n_win = 0
        n_refuse = n_clarify = 0

        for x in data:
            q = str(x.get("question_vi") or "")
            qn = normalize_vi(q)
            ws = re.findall(r"[a-z0-9]+", qn)
            words_lens.append(len(ws))
            char_lens.append(len(q))
            vocab.update(ws)
            fam = str(x.get("query_family") or x.get("family") or x.get("question_id"))
            fam_counts[fam] += 1
            if time_pat.search(qn):
                n_time += 1
            if money_pat.search(qn):
                n_money += 1
            if store_pat.search(qn):
                n_store += 1
            if channel_pat.search(qn):
                n_channel += 1
            act = x.get("expected_action") or x.get("action") or "execute_sql"
            if act == "refuse":
                n_refuse += 1
            elif act == "clarify":
                n_clarify += 1
            elif x.get("gold_sql"):
                sql_items.append(x)
                su = str(x["gold_sql"]).upper()
                nj = len(re.findall(r"\bJOIN\b", su))
                join_hist["0" if nj == 0 else ("1" if nj == 1 else ("2" if nj == 2 else "3+"))] += 1
                if "GROUP BY" in su:
                    n_gb += 1
                if "HAVING" in su:
                    n_hav += 1
                if re.search(r"\bWITH\b", su):
                    n_cte += 1
                if "OVER (" in su or "OVER(" in su:
                    n_win += 1

        n = max(1, len(data))
        ns = max(1, len(sql_items))
        fvals = list(fam_counts.values())
        stats[name] = {
            "total": len(data),
            "n_sql": len(sql_items),
            "n_refuse": n_refuse,
            "n_clarify": n_clarify,
            "n_families": len(fam_counts),
            "variants_per_family_mean": round(len(data) / max(1, len(fam_counts)), 2),
            "variants_per_family_min": min(fvals) if fvals else 0,
            "variants_per_family_max": max(fvals) if fvals else 0,
            "words_mean": round(float(np.mean(words_lens)), 2),
            "words_median": round(float(np.median(words_lens)), 1),
            "words_iqr": round(float(np.percentile(words_lens, 75) - np.percentile(words_lens, 25)), 1),
            "chars_mean": round(float(np.mean(char_lens)), 1),
            "unique_vocab": len(vocab),
            "pct_temporal": round(100.0 * n_time / n, 1),
            "pct_monetary_threshold": round(100.0 * n_money / n, 1),
            "pct_store_mention": round(100.0 * n_store / n, 1),
            "pct_channel_mention": round(100.0 * n_channel / n, 1),
            "join_distribution": dict(sorted(join_hist.items())),
            "pct_group_by": round(100.0 * n_gb / ns, 1),
            "pct_having": round(100.0 * n_hav / ns, 1),
            "pct_cte": round(100.0 * n_cte / ns, 1),
            "pct_window": round(100.0 * n_win / ns, 1),
        }

        # Automated gold SQL determinism & sanity check on live PostgreSQL
        ok_cnt = empty_cnt = all_null_col_cnt = non_det_cnt = 0
        fail_samples = []
        for idx, x in enumerate(sql_items):
            sql = x["gold_sql"]
            r1 = executor.execute_sql(sql)
            if not r1.ok:
                fail_samples.append({"id": x.get("question_id"), "err": r1.error_category, "msg": r1.error_message})
                continue
            ok_cnt += 1
            if r1.row_count == 0:
                empty_cnt += 1
            elif r1.rows and any(all(row.get(c) is None for row in r1.rows) for c in r1.columns):
                all_null_col_cnt += 1
            # Re-run every 5th query (or all holdout/valid_empty) to check determinism
            if name in {"holdout_unseen", "valid_empty_diagnostic"} or idx % 5 == 0:
                r2 = executor.execute_sql(sql)
                if (not r2.ok) or (r2.rows != r1.rows):
                    non_det_cnt += 1
        gold_audit[name] = {
            "n_sql": len(sql_items),
            "executed_ok": ok_cnt,
            "zero_rows": empty_cnt,
            "has_all_null_col": all_null_col_cnt,
            "non_deterministic_count": non_det_cnt,
            "fail_samples": fail_samples,
        }

    return {"corpus_stats": stats, "gold_sql_live_audit": gold_audit}


def run_b8_multispider_stats() -> dict[str, Any]:
    """Extract MultiSpider-VI n=100 & n=1000 summaries and compute Exact McNemar p-values."""
    out: dict[str, Any] = {}
    p100_v2 = EXP_DIR / "eval_multispider_vi_100_tier123_7b_v2.json"
    p100_v1 = EXP_DIR / "eval_multispider_vi_100_tier123_7b.json"
    p1000 = list(EXP_DIR.glob("eval_multispider_vi_1000*.json"))
    p_base = EXP_DIR / "ablation_multispider_vi_Qwen_Qwen2.5-Coder-7B-Instruct_dev.json"
    if not p_base.exists():
        p_base = list(EXP_DIR.glob("ablation_multispider_vi_*7B*.json"))[0] if list(EXP_DIR.glob("ablation_multispider_vi_*7B*.json")) else p_base

    if p100_v2.exists():
        d = json.loads(p100_v2.read_text(encoding="utf-8"))
        out["msvi_100_v2_keys"] = list(d.keys())[:15]
        # Extract per-config summaries
        cfgs = d.get("configs") or d.get("results") or d.get("summary") or {}
        if isinstance(cfgs, dict):
            out["msvi_100_v2_summary"] = {
                k: {
                    sk: sv for sk, sv in v.items()
                    if isinstance(sv, (int, float, str, bool))
                }
                for k, v in cfgs.items() if isinstance(v, dict)
            }
            # Try Exact McNemar between pairs
            preds_by_cfg = {}
            for k, v in cfgs.items():
                if isinstance(v, dict):
                    pc = v.get("per_case") or v.get("cases") or []
                    if pc:
                        preds_by_cfg[k] = {c["question_id"]: bool(c.get("execution_match", c.get("ex", c.get("correct", False)))) for c in pc if "question_id" in c}
            if len(preds_by_cfg) >= 2:
                names = list(preds_by_cfg.keys())
                mcn = {}
                for i in range(len(names)):
                    for j in range(i + 1, len(names)):
                        a, b = names[i], names[j]
                        common = sorted(set(preds_by_cfg[a]) & set(preds_by_cfg[b]))
                        if len(common) >= 50:
                            la = [preds_by_cfg[a][q] for q in common]
                            lb = [preds_by_cfg[b][q] for q in common]
                            res = exact_mcnemar_test(la, lb)
                            mcn[f"{a}_vs_{b}"] = res
                out["msvi_100_v2_mcnemar"] = mcn
    if p1000:
        d1k = json.loads(p1000[0].read_text(encoding="utf-8"))
        out["msvi_1000_summary"] = {k: v for k, v in d1k.items() if isinstance(v, (int, float, str, bool))}
    return out


def main() -> None:
    t0 = time.monotonic()
    catalog = SchemaCatalog.from_json(METADATA_DIR / "schema_catalog.json")
    fk_graph = ForeignKeyGraph.from_json(METADATA_DIR / "fk_graph.json")
    glossary = BusinessGlossary.from_json(METADATA_DIR / "business_glossary.json")
    executor = ReadOnlyExecutor()

    print("[1/4] Running B4/F2/H6 Retrieval Baselines & +-20% Sensitivity...")
    b4 = run_b4_retrieval_baselines(catalog, fk_graph, glossary)
    for m_name, sp in b4["baselines"].items():
        print(f"      {m_name:24s} | val Rec={sp['val']['table_recall_pct']:5.2f}% Cov={sp['val']['full_coverage_pct']:5.2f}% | test Rec={sp['test']['table_recall_pct']:5.2f}% | holdout Rec={sp['holdout_unseen']['table_recall_pct']:5.2f}% Cov={sp['holdout_unseen']['full_coverage_pct']:5.2f}%")

    print("[2/4] Running B11 Selective Answering Risk-Coverage curves...")
    b11 = run_b11_selective_answering()
    for k, v in b11.items():
        print(f"      {k}: n={v.get('n_sql')} baseEX={v.get('base_strict_ex_pct')}% AURC={v.get('aurc')} (rand={v.get('random_aurc')}, gain={v.get('aurc_gain')})")

    print("[3/4] Running C2/C3 Corpus Stats & Live Gold SQL Determinism Audit...")
    c23 = run_c2_c3_corpus_and_gold_audit(executor)
    for s, st in c23["corpus_stats"].items():
        au = c23["gold_sql_live_audit"][s]
        print(f"      {s:22s}: total={st['total']:3d} sql={st['n_sql']:3d} fam={st['n_families']:3d} words_med={st['words_median']} vocab={st['unique_vocab']} | pg_ok={au['executed_ok']}/{au['n_sql']} zero={au['zero_rows']} nondet={au['non_deterministic_count']}")

    print("[4/4] Running B8 MultiSpider-VI Exact McNemar & Metadata Audit...")
    b8 = run_b8_multispider_stats()
    print(f"      msvi_100_v2 keys={b8.get('msvi_100_v2_keys')} | mcnemar_pairs={list((b8.get('msvi_100_v2_mcnemar') or {}).keys())}")

    out = {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "elapsed_s": round(time.monotonic() - t0, 2),
        "b4_f2_h6_retrieval": b4,
        "b11_selective_answering": b11,
        "c2_c3_corpus_and_gold_audit": c23,
        "b8_multispider_stats": b8,
    }
    OUT_PATH.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[DONE] Saved {OUT_PATH} in {out['elapsed_s']}s")


if __name__ == "__main__":
    main()
