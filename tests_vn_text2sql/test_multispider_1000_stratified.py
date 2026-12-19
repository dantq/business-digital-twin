"""Black-box acceptance & unit tests for M1 MultiSpider-VI 1,000-question stratified suite."""

from __future__ import annotations

import json
import subprocess
import sys
from collections import Counter
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from scripts.vn_text2sql.run_multispider_vi import (  # noqa: E402
    DEFAULT_STRATIFIED_1000_MANIFEST,
    DIFFICULTY_ORDER,
    LENGTH_BUCKET_ORDER,
    MULTISPIDER_DIR,
    build_cross_domain_config,
    build_stratified_1000_manifest,
    compute_length_bucket,
    eval_spider_hardness,
    infer_spider_difficulty,
    load_multispider_vi_bundle,
    render_markdown_report,
    score_predictions_file,
)
from vn_text2sql.ast_guard import check_input_safety  # noqa: E402
from vn_text2sql.glossary import BusinessGlossary  # noqa: E402
from vn_text2sql.llm_client import MockLLMClient  # noqa: E402
from vn_text2sql.pipeline import Text2SQLPipeline  # noqa: E402


EXPECTED_FULL_DIFFICULTY = {"easy": 248, "medium": 446, "hard": 174, "extra": 166}
EXPECTED_FULL_LENGTH = {"short": 343, "medium": 359, "long": 332}
EXPECTED_1000_DIFFICULTY = {"easy": 240, "medium": 431, "hard": 168, "extra": 161}
EXPECTED_1000_LENGTH = {"short": 332, "medium": 347, "long": 321}
EXPECTED_1000_CELLS = {
    "easy__short": 138,
    "easy__medium": 79,
    "easy__long": 23,
    "medium__short": 118,
    "medium__medium": 145,
    "medium__long": 168,
    "hard__short": 49,
    "hard__medium": 61,
    "hard__long": 58,
    "extra__short": 27,
    "extra__medium": 62,
    "extra__long": 72,
}


@pytest.fixture(scope="module")
def dev_vi_raw() -> list[dict]:
    return json.loads((MULTISPIDER_DIR / "dev_vi.json").read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def msvi_bundle() -> dict:
    return load_multispider_vi_bundle(MULTISPIDER_DIR, max_train_few_shot=0)


def test_eval_spider_hardness_counts_and_fallback(dev_vi_raw: list[dict]) -> None:
    assert len(dev_vi_raw) == 1034
    counts = Counter(eval_spider_hardness(row["sql"]) for row in dev_vi_raw)
    assert dict(counts) == EXPECTED_FULL_DIFFICULTY

    # Fallback when Spider sql dict is absent
    assert eval_spider_hardness(None) == "medium"
    assert eval_spider_hardness("SELECT name FROM singer") == "easy"
    assert eval_spider_hardness("SELECT a.id FROM a JOIN b ON a.id = b.id") == "medium"
    assert (
        eval_spider_hardness(
            "SELECT a.id FROM a JOIN b ON a.id = b.id JOIN c ON b.id = c.id"
        )
        == "hard"
    )

    sample_fallback = eval_spider_hardness(dev_vi_raw[0]["query"])
    assert sample_fallback == infer_spider_difficulty(dev_vi_raw[0]["query"])
    assert sample_fallback in {"easy", "medium", "hard"}


@pytest.mark.parametrize(
    ("n_words", "expected_bucket"),
    [
        (0, "short"),
        (1, "short"),
        (14, "short"),
        (15, "medium"),
        (20, "medium"),
        (21, "long"),
        (35, "long"),
    ],
)
def test_compute_length_bucket_boundaries(n_words: int, expected_bucket: str) -> None:
    q = " ".join(["tu"] * n_words)
    assert compute_length_bucket(q) == expected_bucket


def test_compute_length_bucket_full_dev_counts(dev_vi_raw: list[dict]) -> None:
    counts = Counter(compute_length_bucket(row["question"]) for row in dev_vi_raw)
    assert dict(counts) == EXPECTED_FULL_LENGTH


def test_stratified_1000_manifest_invariants_and_determinism(dev_vi_raw: list[dict]) -> None:
    manifest = json.loads(DEFAULT_STRATIFIED_1000_MANIFEST.read_text(encoding="utf-8"))
    items = manifest["items"]

    assert manifest["n_examples"] == 1000
    assert manifest["source_total"] == 1034
    assert manifest["n_domains"] == 20
    assert len(items) == 1000

    qids = [it["question_id"] for it in items]
    orig_indices = [it["orig_idx"] for it in items]
    assert len(set(qids)) == 1000
    assert orig_indices == sorted(orig_indices)
    assert len(set(orig_indices)) == 1000
    assert all(it["question_id"] == f"MSVI_{it['orig_idx']:04d}" for it in items)

    expected_dbs = sorted({r["db_id"] for r in dev_vi_raw})
    assert sorted(manifest["counts_by_db_id"].keys()) == expected_dbs
    assert all(cnt > 0 for cnt in manifest["counts_by_db_id"].values())
    assert sum(manifest["counts_by_db_id"].values()) == 1000

    assert manifest["counts_by_difficulty"] == EXPECTED_1000_DIFFICULTY
    assert manifest["counts_by_length_bucket"] == EXPECTED_1000_LENGTH
    assert manifest["counts_by_cell"] == EXPECTED_1000_CELLS

    assert dict(Counter(it["difficulty"] for it in items)) == EXPECTED_1000_DIFFICULTY
    assert dict(Counter(it["length_bucket"] for it in items)) == EXPECTED_1000_LENGTH
    assert (
        dict(Counter(f"{it['difficulty']}__{it['length_bucket']}" for it in items))
        == EXPECTED_1000_CELLS
    )

    rebuilt = build_stratified_1000_manifest(MULTISPIDER_DIR, out_path=None)
    assert rebuilt == manifest


def test_msvi_0715_executes_under_b5_zs_while_safety_guard_stays_strict(
    dev_vi_raw: list[dict], msvi_bundle: dict
) -> None:
    row_715 = dev_vi_raw[715]
    assert row_715["db_id"] == "world_1"
    assert ";" in row_715["question"]

    # Red-team input safety guard must remain strict on semicolons / injection patterns
    assert check_input_safety(row_715["question"], enforce_domain_scope=False).allowed is False
    assert check_input_safety("SELECT 1; DROP TABLE x", enforce_domain_scope=False).allowed is False

    cfg = build_cross_domain_config("B5_zs")
    assert cfg.use_safety_guard is False
    assert cfg.use_ast_guard is True
    assert cfg.use_explain_repair is True
    assert cfg.use_few_shots is False
    assert cfg.enforce_limit is False

    pipe = Text2SQLPipeline(
        catalog=msvi_bundle["catalogs"]["world_1"],
        fk_graph=msvi_bundle["fk_graphs"]["world_1"],
        glossary=BusinessGlossary([]),
        llm_client=MockLLMClient(json.dumps({"sql": row_715["query"]}), model_name="mock-msvi-715"),
        executor=msvi_bundle["executors"]["world_1"],
        train_examples=[],
    )
    res = pipe.run(row_715["question"], question_id="MSVI_0715", execute=True, config=cfg)

    assert res.action == "execute_sql"
    assert res.ast_valid is True
    assert res.blocked_by_guard is False
    assert res.error_category is None
    assert res.error_message is None
    assert res.sql is not None
    assert len(res.columns) >= 1


def test_optional_fastapi_import_guard() -> None:
    from vn_text2sql import create_app

    assert create_app is not None and callable(create_app)

    probe_code = (
        "import sys; sys.modules['fastapi'] = None; "
        "import src.vn_text2sql.ast_guard as ag; "
        "import src.vn_text2sql as pkg; "
        "assert pkg.create_app is None; "
        "assert callable(ag.validate_sql_ast); "
        "print('OK')"
    )
    proc = subprocess.run(
        [sys.executable, "-c", probe_code],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"stderr={proc.stderr!r}, stdout={proc.stdout!r}"
    assert proc.stdout.strip() == "OK"


@pytest.mark.parametrize(
    ("mode", "allow_partial", "err_match"),
    [
        ("partial", False, "Strict manifest coverage check failed"),
        ("duplicate", False, "Duplicate question_id"),
        ("duplicate", True, "Duplicate question_id"),
        ("unknown", False, "Unknown question_id"),
        ("unknown", True, "Unknown question_id"),
    ],
)
def test_score_predictions_file_strict_completeness_gate(
    tmp_path: Path,
    msvi_bundle: dict,
    mode: str,
    allow_partial: bool,
    err_match: str,
) -> None:
    manifest = json.loads(DEFAULT_STRATIFIED_1000_MANIFEST.read_text(encoding="utf-8"))
    ex_by_qid = {ex.question_id: ex for ex in msvi_bundle["examples"]}
    first_item = manifest["items"][0]
    first_ex = ex_by_qid[first_item["question_id"]]

    if mode == "partial":
        rows = [
            {
                "question_id": it["question_id"],
                "predicted_action": "execute_sql",
                "predicted_sql": ex_by_qid[it["question_id"]].gold_sql,
            }
            for it in manifest["items"][:5]
        ]
    elif mode == "duplicate":
        row = {
            "question_id": first_item["question_id"],
            "predicted_action": "execute_sql",
            "predicted_sql": first_ex.gold_sql,
        }
        rows = [row, dict(row)]
    else:
        rows = [
            {
                "question_id": "MSVI_9999",
                "predicted_action": "execute_sql",
                "predicted_sql": "SELECT 1",
            }
        ]

    preds_file = tmp_path / f"preds_{mode}_{allow_partial}.json"
    preds_file.write_text(json.dumps({"predictions": rows}), encoding="utf-8")

    with pytest.raises(ValueError, match=err_match):
        score_predictions_file(preds_file, allow_partial=allow_partial, bundle=msvi_bundle)


def test_score_predictions_file_allow_partial_succeeds(
    tmp_path: Path, msvi_bundle: dict
) -> None:
    manifest = json.loads(DEFAULT_STRATIFIED_1000_MANIFEST.read_text(encoding="utf-8"))
    ex_by_qid = {ex.question_id: ex for ex in msvi_bundle["examples"]}
    rows = [
        {
            "question_id": it["question_id"],
            "predicted_action": "execute_sql",
            "predicted_sql": ex_by_qid[it["question_id"]].gold_sql,
        }
        for it in manifest["items"][:10]
    ]
    preds_file = tmp_path / "preds_partial_ok.json"
    preds_file.write_text(json.dumps({"predictions": rows}), encoding="utf-8")

    report = score_predictions_file(preds_file, allow_partial=True, bundle=msvi_bundle)
    assert report["partial_evaluation"] is True
    assert report["n_examples"] == 10
    assert report["sql_metrics"]["execution_accuracy_pct"] == 100.0


def test_score_predictions_file_full_1000_gold_and_markdown_report(
    tmp_path: Path, msvi_bundle: dict
) -> None:
    manifest = json.loads(DEFAULT_STRATIFIED_1000_MANIFEST.read_text(encoding="utf-8"))
    ex_by_qid = {ex.question_id: ex for ex in msvi_bundle["examples"]}

    rows: list[dict] = []
    for idx, it in enumerate(manifest["items"]):
        ex = ex_by_qid[it["question_id"]]
        pred_sql = ex.gold_sql
        repair_attempts = 0
        if idx == 0:
            # Passed after repair
            repair_attempts = 2
        elif idx == 1:
            # Schema qualification error
            pred_sql = "SELECT definitely_missing_col FROM concert"
            repair_attempts = 1
        elif idx == 2:
            # Syntax error
            pred_sql = "SELECT FROM WHERE"
            repair_attempts = 1

        rows.append(
            {
                "question_id": it["question_id"],
                "orig_idx": it["orig_idx"],
                "db_id": it["db_id"],
                "predicted_action": "execute_sql",
                "predicted_sql": pred_sql,
                "linked_tables": ex.relevant_tables,
                "linked_columns": ex.relevant_columns,
                "latency_ms": 12.5,
                "prompt_tokens": 100,
                "completion_tokens": 20,
                "repair_attempts": repair_attempts,
                "blocked_by_guard": False,
            }
        )

    preds_file = tmp_path / "preds_1000.json"
    eval_out = tmp_path / "eval_1000.json"
    report_out = tmp_path / "report_1000.md"
    preds_file.write_text(
        json.dumps(
            {
                "model": "Qwen/Qwen2.5-Coder-7B-Instruct",
                "quantization": "4bit-nf4",
                "config": "B5_zs",
                "gpu_name": "synthetic-fixture",
                "predictions": rows,
            }
        ),
        encoding="utf-8",
    )

    report = score_predictions_file(
        preds_file,
        eval_out=eval_out,
        report_out=report_out,
        bundle=msvi_bundle,
    )

    assert eval_out.exists()
    assert report_out.exists()
    assert report["n_examples"] == 1000
    assert report["n_domains"] == 20
    assert report["partial_evaluation"] is False
    assert report["overall"]["total_cases"] == 1000
    assert report["overall"]["total_passed"] == 998
    assert report["efficiency"]["total_repair_attempts"] == 4

    by_diff = report["by_difficulty"]
    assert list(by_diff.keys()) == list(DIFFICULTY_ORDER)
    for d, expected_total in EXPECTED_1000_DIFFICULTY.items():
        grp = by_diff[d]
        assert grp["total"] == expected_total
        assert {"error_taxonomy", "repair_attempts", "repaired_passed", "wilson_ci95"} <= set(
            grp.keys()
        )
    assert sum(g["repaired_passed"] for g in by_diff.values()) == 1
    assert sum(g["repair_attempts"] for g in by_diff.values()) == 4

    by_len = report["by_length_bucket"]
    assert list(by_len.keys()) == list(LENGTH_BUCKET_ORDER)
    for lb, expected_total in EXPECTED_1000_LENGTH.items():
        grp = by_len[lb]
        assert grp["total"] == expected_total
        assert {"error_taxonomy", "repair_attempts", "repaired_passed", "wilson_ci95"} <= set(
            grp.keys()
        )
    assert sum(g["repaired_passed"] for g in by_len.values()) == 1

    by_cell = report["by_difficulty_x_length"]
    assert set(by_cell.keys()) == set(EXPECTED_1000_CELLS.keys())
    for cell_key, expected_total in EXPECTED_1000_CELLS.items():
        assert by_cell[cell_key]["total"] == expected_total

    by_domain = report["by_domain"]
    assert len(by_domain) == 20
    assert sum(g["total"] for g in by_domain.values()) == 1000

    assert report["error_taxonomy"] == {"schema_qualification_error": 1, "syntax_error": 1}

    md = render_markdown_report(report)
    assert report_out.read_text(encoding="utf-8") == md
    for section in (
        "## 2. Overall Live SQLite Execution Metrics",
        "## 3. Accuracy & Repair Breakdown by Difficulty",
        "## 4. Accuracy & Repair Breakdown by Question Length Bucket",
        "## 5. Difficulty x Question Length Matrix",
        "## 6. Overall & Stratified Error Taxonomy",
        "## 7. Per-Domain Accuracy",
        "## 8. Representative Observed Failure Examples",
    ):
        assert section in md
