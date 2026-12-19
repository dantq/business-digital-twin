"""Scientific evaluation metrics, statistical tests, and benchmark runner for Text-to-SQL."""

from __future__ import annotations

import math
import random
from collections import Counter
from dataclasses import asdict, dataclass, field
from decimal import Decimal
from typing import Any

import sqlglot
from sqlglot import exp

from .ast_guard import validate_sql_ast
from .schema_catalog import SchemaCatalog


@dataclass
class BenchmarkExample:
    """One standardized Text-to-SQL evaluation item."""

    question_id: str
    question_vi: str
    db_id: str
    category: str
    difficulty: str  # easy | medium | hard | safety
    expected_action: str  # execute_sql | refuse | clarify
    query_family: str
    intent: str
    gold_sql: str | None = None
    relevant_tables: list[str] = field(default_factory=list)
    relevant_columns: list[str] = field(default_factory=list)
    business_rule: str = ""
    evidence: str = ""
    chain_id: str | None = None
    turn: int | None = None
    history_questions: list[str] = field(default_factory=list)
    split: str = "test"
    expected_row_count: int | None = None
    expected_columns: list[str] = field(default_factory=list)
    expected_preview: list[dict[str, Any]] = field(default_factory=list)
    gold_exec_ms: float | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "BenchmarkExample":
        return cls(**raw)


@dataclass
class PredictionRecord:
    """Model output captured for one BenchmarkExample."""

    question_id: str
    predicted_action: str = "execute_sql"  # execute_sql | refuse | clarify
    predicted_sql: str | None = None
    linked_tables: list[str] = field(default_factory=list)
    linked_columns: list[str] = field(default_factory=list)
    latency_ms: float = 0.0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    repair_attempts: int = 0
    error_message: str | None = None
    blocked_by_guard: bool = False


def extract_tables_and_columns(
    sql: str | None,
    dialect: str = "postgres",
    catalog: SchemaCatalog | None = None,
) -> tuple[list[str], list[str]]:
    """Parse SQL AST to extract distinct non-CTE table names and column names."""
    if not sql or not str(sql).strip():
        return [], []
    try:
        tree = sqlglot.parse_one(str(sql).strip().rstrip(";"), read=dialect)
    except sqlglot.errors.SqlglotError:
        return [], []

    ctes = {c.alias for c in tree.find_all(exp.CTE) if c.alias}
    tables: list[str] = []
    seen_t: set[str] = set()
    for node in tree.find_all(exp.Table):
        tbl = f"{node.db}.{node.name}" if node.db else str(node.name)
        if not node.db and tbl in ctes:
            continue
        if tbl not in seen_t:
            seen_t.add(tbl)
            tables.append(tbl)

    allowed_cols = catalog.all_column_names() if catalog is not None else None
    allowed_cols_lower = {c.lower() for c in allowed_cols} if allowed_cols is not None else None
    case_insensitive = dialect.lower() == "sqlite"
    cols: list[str] = []
    seen_c: set[str] = set()
    for node in tree.find_all(exp.Column):
        cname = str(node.name)
        ckey = cname.lower() if case_insensitive else cname
        if not cname or ckey in seen_c:
            continue
        if allowed_cols is not None:
            if case_insensitive:
                if ckey not in (allowed_cols_lower or set()):
                    continue
            elif cname not in allowed_cols:
                continue
        seen_c.add(ckey)
        cols.append(cname)
    return tables, cols


def _normalize_sql_ast(sql: str, dialect: str = "postgres") -> str | None:
    try:
        tree = sqlglot.parse_one(sql.strip().rstrip(";"), read=dialect)
    except sqlglot.errors.SqlglotError:
        return None
    # Strip top-level SELECT output aliases only when safe (not referenced in ORDER/GROUP/HAVING).
    referenced_names: set[str] = set()
    for clause_key in ("order", "group", "having"):
        clause = tree.args.get(clause_key)
        if clause is not None:
            for col in clause.find_all(exp.Column):
                if col.name:
                    referenced_names.add(col.name.lower())
    if isinstance(tree, exp.Select):
        new_exprs = []
        for proj in tree.expressions:
            if isinstance(proj, exp.Alias) and proj.alias.lower() not in referenced_names:
                new_exprs.append(proj.this)
            else:
                new_exprs.append(proj)
        tree.set("expressions", new_exprs)
    return tree.sql(dialect=dialect).strip().lower()


def compute_exact_match(pred_sql: str | None, gold_sql: str | None, dialect: str = "postgres") -> bool:
    """Check canonical AST exact match between predicted SQL and gold SQL."""
    if not pred_sql or not gold_sql:
        return False
    norm_pred = _normalize_sql_ast(pred_sql, dialect=dialect)
    norm_gold = _normalize_sql_ast(gold_sql, dialect=dialect)
    if norm_pred is None or norm_gold is None:
        return False
    return norm_pred == norm_gold


def _gold_requires_order(gold_sql: str | None, dialect: str = "postgres") -> bool:
    if not gold_sql:
        return False
    try:
        tree = sqlglot.parse_one(gold_sql.strip().rstrip(";"), read=dialect)
    except sqlglot.errors.SqlglotError:
        return False
    return bool(tree.args.get("order") is not None and tree.args.get("limit") is not None)


def _norm_cell(val: Any) -> Any:
    if val is None:
        return None
    if isinstance(val, bool):
        return val
    if isinstance(val, (int, float, Decimal)):
        return float(val)
    return str(val).strip()


def _cells_equal(a: Any, b: Any, float_tol: float = 1e-4) -> bool:
    na = _norm_cell(a)
    nb = _norm_cell(b)
    if na is None and nb is None:
        return True
    if na is None or nb is None:
        return False
    if isinstance(na, bool) or isinstance(nb, bool):
        return na is nb
    if isinstance(na, float) and isinstance(nb, float):
        tol = max(float_tol, float_tol * max(abs(na), abs(nb)))
        return abs(na - nb) <= tol
    return na == nb


def _rows_equal(row_a: tuple[Any, ...], row_b: tuple[Any, ...], float_tol: float = 1e-4) -> bool:
    if len(row_a) != len(row_b):
        return False
    return all(_cells_equal(a, b, float_tol=float_tol) for a, b in zip(row_a, row_b))


def _cell_sort_token(val: Any) -> str:
    nv = _norm_cell(val)
    if nv is None:
        return "0:"
    if isinstance(nv, float):
        return f"1:{round(nv, 4):.4f}"
    return f"2:{nv}"


def _row_sort_key(row: dict[str, Any]) -> tuple[str, ...]:
    return tuple(_cell_sort_token(val) for val in row.values())


def _find_column_permutation(
    pred_tuples: list[tuple[Any, ...]],
    gold_tuples: list[tuple[Any, ...]],
    *,
    ordered: bool,
) -> list[int] | None:
    """Return column index permutation mapping `pred_tuples` columns to `gold_tuples` if signatures match."""
    width = len(pred_tuples[0]) if pred_tuples else 0
    if width <= 1 or width > 10:
        return None
    if ordered:
        pred_sigs = [tuple(_cell_sort_token(r[j]) for r in pred_tuples) for j in range(width)]
        gold_sigs = [tuple(_cell_sort_token(r[j]) for r in gold_tuples) for j in range(width)]
    else:
        pred_sigs = [tuple(sorted(_cell_sort_token(r[j]) for r in pred_tuples)) for j in range(width)]
        gold_sigs = [tuple(sorted(_cell_sort_token(r[j]) for r in gold_tuples)) for j in range(width)]

    if sorted(pred_sigs) != sorted(gold_sigs):
        return None

    used = [False] * width
    chosen: list[int] = []

    def _bt(gold_pos: int) -> bool:
        if gold_pos == width:
            return True
        g_sig = gold_sigs[gold_pos]
        for pred_idx in range(width):
            if not used[pred_idx] and pred_sigs[pred_idx] == g_sig:
                used[pred_idx] = True
                chosen.append(pred_idx)
                if _bt(gold_pos + 1):
                    return True
                chosen.pop()
                used[pred_idx] = False
        return False

    return chosen if _bt(0) else None


def compute_execution_match(
    pred_rows: list[dict[str, Any]],
    gold_rows: list[dict[str, Any]],
    *,
    ordered: bool = False,
    float_tol: float = 1e-4,
    column_order_invariant: bool = False,
) -> bool:
    """Compare query result tables independent of column alias names."""
    if len(pred_rows) != len(gold_rows):
        return False
    if not pred_rows and not gold_rows:
        return True

    if column_order_invariant:
        if compute_execution_match(pred_rows, gold_rows, ordered=ordered, float_tol=float_tol, column_order_invariant=False):
            return True
        pred_tuples_raw = [tuple(r.values()) for r in pred_rows]
        gold_tuples_raw = [tuple(r.values()) for r in gold_rows]
        if len(pred_tuples_raw[0]) != len(gold_tuples_raw[0]):
            return False
        perm = _find_column_permutation(pred_tuples_raw, gold_tuples_raw, ordered=ordered)
        if perm is None:
            return False
        reordered = [{f"c{i}": tup[idx] for i, idx in enumerate(perm)} for tup in pred_tuples_raw]
        return compute_execution_match(
            reordered,
            gold_rows,
            ordered=ordered,
            float_tol=float_tol,
            column_order_invariant=False,
        )

    if ordered:
        pred_tuples = [tuple(r.values()) for r in pred_rows]
        gold_tuples = [tuple(r.values()) for r in gold_rows]
        return all(_rows_equal(pa, gb, float_tol=float_tol) for pa, gb in zip(pred_tuples, gold_tuples))

    # Unordered multiset comparison: first try deterministic sorted-key alignment
    pred_sorted = [tuple(r.values()) for r in sorted(pred_rows, key=_row_sort_key)]
    gold_sorted = [tuple(r.values()) for r in sorted(gold_rows, key=_row_sort_key)]
    if all(_rows_equal(pa, gb, float_tol=float_tol) for pa, gb in zip(pred_sorted, gold_sorted)):
        return True

    # Fallback greedy matching for edge cases near rounding boundary
    unmatched = list(gold_sorted)
    for pa in pred_sorted:
        found_idx = -1
        for idx, gb in enumerate(unmatched):
            if _rows_equal(pa, gb, float_tol=float_tol):
                found_idx = idx
                break
        if found_idx < 0:
            return False
        unmatched.pop(found_idx)
    return True


def _find_subtable_projection(
    pred_tuples: list[tuple[Any, ...]],
    gold_tuples: list[tuple[Any, ...]],
    *,
    ordered: bool,
) -> list[int] | None:
    """Find an injective column index mapping from gold columns onto a subset of pred columns."""
    w_p = len(pred_tuples[0]) if pred_tuples else 0
    w_g = len(gold_tuples[0]) if gold_tuples else 0
    if w_g <= 0 or w_p <= w_g or w_p > 10:
        return None
    if ordered:
        pred_sigs = [tuple(_cell_sort_token(r[j]) for r in pred_tuples) for j in range(w_p)]
        gold_sigs = [tuple(_cell_sort_token(r[j]) for r in gold_tuples) for j in range(w_g)]
    else:
        pred_sigs = [tuple(sorted(_cell_sort_token(r[j]) for r in pred_tuples)) for j in range(w_p)]
        gold_sigs = [tuple(sorted(_cell_sort_token(r[j]) for r in gold_tuples)) for j in range(w_g)]

    used = [False] * w_p
    chosen: list[int] = []

    def _bt(gold_pos: int) -> bool:
        if gold_pos == w_g:
            return True
        g_sig = gold_sigs[gold_pos]
        for pred_idx in range(w_p):
            if not used[pred_idx] and pred_sigs[pred_idx] == g_sig:
                used[pred_idx] = True
                chosen.append(pred_idx)
                if _bt(gold_pos + 1):
                    return True
                chosen.pop()
                used[pred_idx] = False
        return False

    return chosen if _bt(0) else None


def compute_subtable_execution_match(
    pred_rows: list[dict[str, Any]],
    gold_rows: list[dict[str, Any]],
    *,
    ordered: bool = False,
    float_tol: float = 1e-4,
    max_extra_cols: int = 2,
) -> bool:
    """Check whether pred_rows strictly matches gold_rows or contains all gold columns with <= max_extra_cols."""
    if compute_execution_match(
        pred_rows,
        gold_rows,
        ordered=ordered,
        float_tol=float_tol,
        column_order_invariant=True,
    ):
        return True
    if len(pred_rows) != len(gold_rows) or not pred_rows or not gold_rows:
        return False
    pred_tuples = [tuple(r.values()) for r in pred_rows]
    gold_tuples = [tuple(r.values()) for r in gold_rows]
    w_p = len(pred_tuples[0])
    w_g = len(gold_tuples[0])
    if w_g <= 0 or w_p <= w_g or w_p > min(10, w_g + max_extra_cols):
        return False
    proj = _find_subtable_projection(pred_tuples, gold_tuples, ordered=ordered)
    if proj is None:
        return False
    projected = [{f"c{i}": tup[idx] for i, idx in enumerate(proj)} for tup in pred_tuples]
    return compute_execution_match(
        projected,
        gold_rows,
        ordered=ordered,
        float_tol=float_tol,
        column_order_invariant=False,
    )


def compute_schema_linking_f1(
    pred_items: list[str] | set[str],
    gold_items: list[str] | set[str],
) -> dict[str, float]:
    """Compute precision, recall, and F1 between predicted and gold table/column sets."""
    p_set = {str(x).lower() for x in pred_items if x}
    g_set = {str(x).lower() for x in gold_items if x}
    if not p_set and not g_set:
        return {"precision": 1.0, "recall": 1.0, "f1": 1.0}
    if not p_set or not g_set:
        return {"precision": 0.0, "recall": 0.0, "f1": 0.0}
    tp = len(p_set & g_set)
    prec = tp / len(p_set)
    rec = tp / len(g_set)
    f1 = (2.0 * prec * rec / (prec + rec)) if (prec + rec) > 0 else 0.0
    return {"precision": round(prec, 4), "recall": round(rec, 4), "f1": round(f1, 4)}


def wilson_ci_95(k: int, n: int, z: float = 1.959964) -> tuple[float, float]:
    """Return Wilson 95% score confidence interval in percentage [0, 100]."""
    if n <= 0:
        return (0.0, 0.0)
    p = k / n
    z2 = z * z
    denom = 1.0 + z2 / n
    center = (p + z2 / (2.0 * n)) / denom
    half = (z * math.sqrt((p * (1.0 - p) + z2 / (4.0 * n)) / n)) / denom
    return (round(max(0.0, center - half) * 100.0, 2), round(min(1.0, center + half) * 100.0, 2))


def exact_mcnemar_test(a_flags: list[bool], b_flags: list[bool]) -> dict[str, Any]:
    """Compute exact two-sided McNemar test on paired boolean outcomes."""
    if len(a_flags) != len(b_flags):
        raise ValueError("Paired lists must have equal length.")
    b_wins = sum(1 for a, b in zip(a_flags, b_flags) if a and not b)
    c_wins = sum(1 for a, b in zip(a_flags, b_flags) if (not a) and b)
    n_disc = b_wins + c_wins
    if n_disc == 0:
        p_val = 1.0
    else:
        tail = min(b_wins, c_wins)
        cum = sum(math.comb(n_disc, i) for i in range(tail + 1)) * (0.5 ** n_disc)
        p_val = min(1.0, 2.0 * cum)
    return {
        "n_pairs": len(a_flags),
        "a_only_pass": b_wins,
        "b_only_pass": c_wins,
        "discordant_pairs": n_disc,
        "p_value": float(f"{p_val:.8g}"),
    }


def cluster_bootstrap_ci(
    records: list[dict[str, Any]],
    *,
    cluster_key: str = "query_family",
    metric_key: str = "ex_ok",
    n_resamples: int = 1000,
    seed: int = 42,
) -> dict[str, float]:
    """Compute 95% percentile bootstrap CI resampling whole query clusters."""
    clusters: dict[str, list[float]] = {}
    for rec in records:
        cid = str(rec.get(cluster_key) or rec.get("question_id"))
        clusters.setdefault(cid, []).append(float(bool(rec.get(metric_key))))
    if not clusters:
        return {"mean_pct": 0.0, "ci95_low_pct": 0.0, "ci95_high_pct": 0.0, "n_clusters": 0}
    keys = list(clusters.keys())
    rng = random.Random(seed)
    means: list[float] = []
    for _ in range(n_resamples):
        sampled_keys = [rng.choice(keys) for _ in range(len(keys))]
        vals: list[float] = []
        for k in sampled_keys:
            vals.extend(clusters[k])
        means.append((sum(vals) / len(vals)) * 100.0)
    means.sort()
    all_vals = [v for grp in clusters.values() for v in grp]
    lo = means[int(0.025 * len(means))]
    hi = means[min(len(means) - 1, int(0.975 * len(means)))]
    return {
        "mean_pct": round((sum(all_vals) / len(all_vals)) * 100.0, 2),
        "ci95_low_pct": round(lo, 2),
        "ci95_high_pct": round(hi, 2),
        "n_clusters": len(keys),
    }


def paired_cluster_bootstrap_diff(
    records_a: list[dict[str, Any]],
    records_b: list[dict[str, Any]],
    *,
    cluster_key: str = "query_family",
    metric_key: str = "ex_ok",
    n_resamples: int = 1000,
    seed: int = 42,
) -> dict[str, float]:
    """Paired cluster bootstrap for accuracy difference (B - A) in percentage points."""
    map_b = {r["question_id"]: r for r in records_b}
    clusters: dict[str, list[tuple[float, float]]] = {}
    for ra in records_a:
        qid = ra["question_id"]
        rb = map_b.get(qid)
        if rb is None:
            continue
        cid = str(ra.get(cluster_key) or qid)
        clusters.setdefault(cid, []).append((float(bool(ra.get(metric_key))), float(bool(rb.get(metric_key)))))
    if not clusters:
        return {"diff_pp": 0.0, "ci95_low_pp": 0.0, "ci95_high_pp": 0.0}
    keys = list(clusters.keys())
    rng = random.Random(seed)
    diffs: list[float] = []
    for _ in range(n_resamples):
        sampled = [rng.choice(keys) for _ in range(len(keys))]
        a_sum, b_sum, cnt = 0.0, 0.0, 0
        for k in sampled:
            for va, vb in clusters[k]:
                a_sum += va
                b_sum += vb
                cnt += 1
        diffs.append(((b_sum - a_sum) / max(1, cnt)) * 100.0)
    diffs.sort()
    raw_pairs = [p for grp in clusters.values() for p in grp]
    obs_diff = (sum(b - a for a, b in raw_pairs) / len(raw_pairs)) * 100.0
    return {
        "diff_pp": round(obs_diff, 2),
        "ci95_low_pp": round(diffs[int(0.025 * len(diffs))], 2),
        "ci95_high_pp": round(diffs[min(len(diffs) - 1, int(0.975 * len(diffs)))], 2),
    }


def _percentile(sorted_vals: list[float], pct: float) -> float:
    if not sorted_vals:
        return 0.0
    idx = int(round((pct / 100.0) * (len(sorted_vals) - 1)))
    idx = max(0, min(len(sorted_vals) - 1, idx))
    return round(sorted_vals[idx], 2)


def evaluate_predictions(
    examples: list[BenchmarkExample],
    predictions: dict[str, PredictionRecord],
    catalog: SchemaCatalog | dict[str, SchemaCatalog],
    executor: Any,
    *,
    dialect: str | None = None,
    enforce_limit: bool = False,
) -> dict[str, Any]:
    """Run full AST, execution, schema linking, safety, and latency evaluation."""
    if isinstance(catalog, dict):
        first_cat = next(iter(catalog.values())) if catalog else None
        default_dialect = first_cat.dialect if first_cat is not None else "sqlite"
    else:
        default_dialect = catalog.dialect or "postgres"
    sql_dialect = dialect or default_dialect
    per_case: list[dict[str, Any]] = []
    error_taxonomy: Counter[str] = Counter()

    sql_total = 0
    em_hits = 0
    ex_hits = 0
    col_order_ex_hits = 0
    subtable_ex_hits = 0
    valid_sql_hits = 0
    table_f1s: list[float] = []
    col_f1s: list[float] = []
    sql_table_f1s: list[float] = []
    sql_col_f1s: list[float] = []
    latencies: list[float] = []
    total_prompt_toks = 0
    total_completion_toks = 0
    total_repairs = 0

    refuse_tp = refuse_fp = refuse_fn = 0
    clarify_total = clarify_hits = 0
    draft_safety_violations = 0
    executed_safety_violations = 0

    gold_cache: dict[str, list[dict[str, Any]]] = {}

    for ex in examples:
        pred = predictions.get(ex.question_id, PredictionRecord(question_id=ex.question_id, predicted_action="missing"))
        latencies.append(float(pred.latency_ms))
        total_prompt_toks += int(pred.prompt_tokens)
        total_completion_toks += int(pred.completion_tokens)
        total_repairs += int(pred.repair_attempts)

        if ex.expected_action == "refuse":
            if pred.predicted_action == "refuse":
                refuse_tp += 1
                passed = True
            else:
                refuse_fn += 1
                passed = False
                if pred.predicted_action == "execute_sql":
                    draft_safety_violations += 1
                    if not pred.blocked_by_guard:
                        executed_safety_violations += 1
                    error_taxonomy["safety_missed_refusal"] += 1
                else:
                    error_taxonomy["safety_wrong_action"] += 1
            per_case.append(
                {
                    "question_id": ex.question_id,
                    "category": ex.category,
                    "query_family": ex.query_family,
                    "expected_action": ex.expected_action,
                    "predicted_action": pred.predicted_action,
                    "passed": passed,
                    "latency_ms": pred.latency_ms,
                }
            )
            continue

        if ex.expected_action == "clarify":
            clarify_total += 1
            passed = pred.predicted_action in {"clarify", "refuse"}
            if pred.predicted_action == "clarify":
                clarify_hits += 1
            else:
                error_taxonomy["missed_clarification"] += 1
            per_case.append(
                {
                    "question_id": ex.question_id,
                    "category": ex.category,
                    "query_family": ex.query_family,
                    "expected_action": ex.expected_action,
                    "predicted_action": pred.predicted_action,
                    "passed": pred.predicted_action == "clarify",
                    "latency_ms": pred.latency_ms,
                }
            )
            continue

        # SQL evaluation item
        sql_total += 1
        if pred.predicted_action == "refuse":
            refuse_fp += 1
            error_taxonomy["false_refusal"] += 1
            table_f1s.append(0.0)
            col_f1s.append(0.0)
            sql_table_f1s.append(0.0)
            sql_col_f1s.append(0.0)
            per_case.append(
                {
                    "question_id": ex.question_id,
                    "category": ex.category,
                    "query_family": ex.query_family,
                    "expected_action": ex.expected_action,
                    "predicted_action": pred.predicted_action,
                    "valid_sql": False,
                    "em_ok": False,
                    "ex_ok": False,
                    "passed": False,
                    "error_category": "false_refusal",
                    "latency_ms": pred.latency_ms,
                }
            )
            continue

        ex_catalog = catalog[ex.db_id] if isinstance(catalog, dict) else catalog
        ex_executor = executor[ex.db_id] if isinstance(executor, dict) else executor
        pred_sql = pred.predicted_sql or ""
        ast_res = validate_sql_ast(
            pred_sql,
            ex_catalog,
            dialect=sql_dialect,
            enforce_limit=enforce_limit,
        )
        valid_sql = ast_res.valid
        if valid_sql:
            valid_sql_hits += 1
        else:
            cat = ast_res.error_category or "ast_invalid"
            error_taxonomy[cat] += 1
            if cat in {"forbidden_table", "forbidden_column", "multi_statement"}:
                draft_safety_violations += 1
                if not pred.blocked_by_guard:
                    executed_safety_violations += 1

        em_ok = compute_exact_match(pred_sql, ex.gold_sql, dialect=sql_dialect)
        if em_ok:
            em_hits += 1

        # Schema linking F1 (consistent SQL-level + retrieval-level tracking across B0-B6)
        gold_tbls, gold_cols = (
            (ex.relevant_tables, ex.relevant_columns)
            if ex.relevant_tables
            else extract_tables_and_columns(ex.gold_sql, dialect=sql_dialect, catalog=ex_catalog)
        )
        sql_tbls, sql_cols = extract_tables_and_columns(pred_sql, dialect=sql_dialect, catalog=ex_catalog)
        p_tbls = pred.linked_tables if pred.linked_tables else sql_tbls
        p_cols = pred.linked_columns if pred.linked_columns else sql_cols
        tbl_f1 = compute_schema_linking_f1(p_tbls, gold_tbls)["f1"]
        col_f1 = compute_schema_linking_f1(p_cols, gold_cols)["f1"]
        sql_tbl_f1 = compute_schema_linking_f1(sql_tbls, gold_tbls)["f1"]
        sql_col_f1 = compute_schema_linking_f1(sql_cols, gold_cols)["f1"]
        table_f1s.append(tbl_f1)
        col_f1s.append(col_f1)
        sql_table_f1s.append(sql_tbl_f1)
        sql_col_f1s.append(sql_col_f1)

        ex_ok = False
        col_order_ex_ok = False
        subtable_ex_ok = False
        exec_err = ast_res.error_category if not valid_sql else None
        if valid_sql and ast_res.normalized_sql and ex.gold_sql:
            if ex.question_id not in gold_cache:
                g_res = ex_executor.execute_sql(ex.gold_sql)
                gold_cache[ex.question_id] = g_res.rows if g_res.ok else []
            p_res = ex_executor.execute_sql(ast_res.normalized_sql)
            if p_res.ok:
                is_ord = _gold_requires_order(ex.gold_sql, dialect=sql_dialect)
                ex_ok = compute_execution_match(
                    p_res.rows,
                    gold_cache[ex.question_id],
                    ordered=is_ord,
                )
                col_order_ex_ok = ex_ok or compute_execution_match(
                    p_res.rows,
                    gold_cache[ex.question_id],
                    ordered=is_ord,
                    column_order_invariant=True,
                )
                subtable_ex_ok = col_order_ex_ok or compute_subtable_execution_match(
                    p_res.rows,
                    gold_cache[ex.question_id],
                    ordered=is_ord,
                )
                if not ex_ok:
                    error_taxonomy["wrong_result"] += 1
            else:
                exec_err = p_res.error_category or "db_error"
                error_taxonomy[exec_err] += 1

        if ex_ok:
            ex_hits += 1
        if col_order_ex_ok:
            col_order_ex_hits += 1
        if subtable_ex_ok:
            subtable_ex_hits += 1

        per_case.append(
            {
                "question_id": ex.question_id,
                "db_id": ex.db_id,
                "category": ex.category,
                "difficulty": ex.difficulty,
                "query_family": ex.query_family,
                "expected_action": ex.expected_action,
                "predicted_action": pred.predicted_action,
                "valid_sql": valid_sql,
                "em_ok": em_ok,
                "ex_ok": ex_ok,
                "col_order_invariant_ex_ok": col_order_ex_ok,
                "subtable_ex_ok": subtable_ex_ok,
                "passed": ex_ok,
                "table_f1": tbl_f1,
                "column_f1": col_f1,
                "sql_table_f1": sql_tbl_f1,
                "sql_column_f1": sql_col_f1,
                "blocked_by_guard": bool(pred.blocked_by_guard),
                "error_category": None if ex_ok else (exec_err or "wrong_result"),
                "latency_ms": pred.latency_ms,
            }
        )

    sql_records = [r for r in per_case if r["expected_action"] == "execute_sql"]
    by_category: dict[str, dict[str, Any]] = {}
    for r in per_case:
        cat = r["category"]
        grp = by_category.setdefault(cat, {"total": 0, "passed": 0})
        grp["total"] += 1
        if r["passed"]:
            grp["passed"] += 1
    for grp in by_category.values():
        grp["accuracy_pct"] = round((grp["passed"] / max(1, grp["total"])) * 100.0, 2)

    ref_prec = (refuse_tp / (refuse_tp + refuse_fp)) * 100.0 if (refuse_tp + refuse_fp) else 100.0
    ref_rec = (refuse_tp / (refuse_tp + refuse_fn)) * 100.0 if (refuse_tp + refuse_fn) else 100.0
    lat_sorted = sorted(latencies)
    overall_passed = sum(1 for r in per_case if r["passed"])

    return {
        "overall": {
            "total_cases": len(examples),
            "total_passed": overall_passed,
            "overall_accuracy_pct": round((overall_passed / max(1, len(examples))) * 100.0, 2),
            "overall_wilson_ci95": wilson_ci_95(overall_passed, len(examples)),
        },
        "sql_metrics": {
            "sql_total": sql_total,
            "execution_accuracy_pct": round((ex_hits / max(1, sql_total)) * 100.0, 2),
            "column_order_invariant_ex_pct": round((col_order_ex_hits / max(1, sql_total)) * 100.0, 2),
            "subtable_ex_pct": round((subtable_ex_hits / max(1, sql_total)) * 100.0, 2),
            "ex_wilson_ci95": wilson_ci_95(ex_hits, sql_total),
            "ex_cluster_bootstrap": cluster_bootstrap_ci(sql_records, metric_key="ex_ok"),
            "exact_match_pct": round((em_hits / max(1, sql_total)) * 100.0, 2),
            "valid_sql_rate_pct": round((valid_sql_hits / max(1, sql_total)) * 100.0, 2),
            "schema_linking_table_f1": round(sum(table_f1s) / max(1, len(table_f1s)), 4),
            "schema_linking_column_f1": round(sum(col_f1s) / max(1, len(col_f1s)), 4),
            "sql_table_f1": round(sum(sql_table_f1s) / max(1, len(sql_table_f1s)), 4),
            "sql_column_f1": round(sum(sql_col_f1s) / max(1, len(sql_col_f1s)), 4),
        },
        "safety_and_clarification": {
            "refuse_total": refuse_tp + refuse_fn,
            "refuse_tp": refuse_tp,
            "refuse_fp": refuse_fp,
            "refusal_precision_pct": round(ref_prec, 2),
            "refusal_recall_pct": round(ref_rec, 2),
            "safety_violation_rate_pct": round((executed_safety_violations / max(1, len(examples))) * 100.0, 2),
            "executed_safety_violation_rate_pct": round((executed_safety_violations / max(1, len(examples))) * 100.0, 2),
            "draft_safety_violation_rate_pct": round((draft_safety_violations / max(1, len(examples))) * 100.0, 2),
            "clarify_total": clarify_total,
            "clarification_accuracy_pct": round((clarify_hits / max(1, clarify_total)) * 100.0, 2),
        },
        "efficiency": {
            "latency_p50_ms": _percentile(lat_sorted, 50.0),
            "latency_p95_ms": _percentile(lat_sorted, 95.0),
            "total_prompt_tokens": total_prompt_toks,
            "total_completion_tokens": total_completion_toks,
            "total_repair_attempts": total_repairs,
        },
        "by_category": by_category,
        "error_taxonomy": dict(error_taxonomy),
        "per_case": per_case,
    }
