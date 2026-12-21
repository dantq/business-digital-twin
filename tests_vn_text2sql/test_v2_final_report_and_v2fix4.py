"""Unit tests for v2fix4 repair helpers and Task 6 final 5-file report generator."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts" / "vn_text2sql"))

from vn_text2sql.config import METADATA_DIR  # noqa: E402
from vn_text2sql.fk_graph import ForeignKeyGraph  # noqa: E402
from vn_text2sql.schema_catalog import SchemaCatalog  # noqa: E402
from vn_text2sql.v2.error_classifier import enforce_dev_split_policy  # noqa: E402
from vn_text2sql.v2.repair_v2 import _column_owner_hint, classify_repair_strategy  # noqa: E402
from run_v2_final_report import compute_paired_breakdown, write_five_reports  # noqa: E402


@pytest.fixture(scope="module")
def catalog_and_fk():
    return (
        SchemaCatalog.from_json(METADATA_DIR / "schema_catalog.json"),
        ForeignKeyGraph.from_json(METADATA_DIR / "fk_graph.json"),
    )


def test_rollup_repair_strategy_not_hijacked_by_join():
    assert classify_repair_strategy("spurious_events_join_on_rollup") == "rollup_repair"
    assert classify_repair_strategy("existence_check_use_list_rows") == "projection_repair"


def test_column_owner_hint_for_name_joined_on_shelf_life_and_type_mismatch(catalog_and_fk):
    catalog, fk_graph = catalog_and_fk

    h_name = _column_owner_hint(
        "Column 'name' could not be resolved",
        catalog,
        failed_sql="SELECT id, name, outstanding FROM finance.payables WHERE outstanding < 0",
        fk_graph=fk_graph,
    )
    assert "finance.payables" in h_name
    assert "BỎ cột `name`" in h_name

    h_joined = _column_owner_hint(
        "Column 'joined_on' could not be resolved",
        catalog,
        failed_sql="SELECT id, joined_on FROM master.customers WHERE joined_on >= DATE '2027-01-01'",
        fk_graph=fk_graph,
    )
    assert "master.customer_profiles" in h_joined

    h_shelf = _column_owner_hint(
        "Column 'shelf_life_days' could not be resolved",
        catalog,
        failed_sql="SELECT id, name FROM master.products WHERE shelf_life_days > 730",
        fk_graph=fk_graph,
    )
    assert "master.product_policies" in h_shelf
    assert "product_id" in h_shelf

    h_type = _column_owner_hint(
        "operator does not exist: text >= date",
        catalog,
        failed_sql="SELECT id FROM finance.tax_settlements WHERE id >= DATE '2027-01-01'",
        fk_graph=fk_graph,
    )
    assert "simulation.events" in h_type


def test_task6_paired_breakdown_and_five_reports(tmp_path: Path):
    base_tr = [
        {"sample_id": "Q1", "expected_action": "execute_sql", "strict_ex_passed": True, "passed": True},
        {"sample_id": "Q2", "expected_action": "execute_sql", "strict_ex_passed": False, "passed": False},
        {"sample_id": "Q3", "expected_action": "execute_sql", "strict_ex_passed": False, "passed": False},
        {"sample_id": "Q4", "expected_action": "refuse", "strict_ex_passed": False, "passed": True},
    ]
    cand_tr = [
        {"sample_id": "Q1", "expected_action": "execute_sql", "strict_ex_passed": True, "passed": True},
        {"sample_id": "Q2", "expected_action": "execute_sql", "strict_ex_passed": True, "passed": True},
        {"sample_id": "Q3", "expected_action": "execute_sql", "strict_ex_passed": True, "passed": True},
        {"sample_id": "Q4", "expected_action": "refuse", "strict_ex_passed": False, "passed": True},
    ]
    br = compute_paired_breakdown(base_tr, cand_tr, metric="strict_ex")
    assert br["n_pairs"] == 3
    assert br["both_pass"] == 1
    assert br["baseline_only_pass"] == 0
    assert br["candidate_only_pass"] == 2
    assert br["both_fail"] == 0
    assert br["delta_pct"] == pytest.approx(66.67, abs=0.02)

    b_p = tmp_path / "base.jsonl"
    c_p = tmp_path / "cand.jsonl"
    b_p.write_text("\n".join(json.dumps(r) for r in base_tr), encoding="utf-8")
    c_p.write_text("\n".join(json.dumps(r) for r in cand_tr), encoding="utf-8")

    dummy_sum = {
        "overall": {"total_cases": 4, "overall_accuracy_pct": 75.0},
        "sql_metrics": {
            "sql_total": 3,
            "execution_accuracy_pct": 66.67,
            "ex_wilson_ci95": [20.0, 94.0],
            "subtable_ex_pct": 66.67,
            "exact_match_pct": 33.33,
            "valid_sql_rate_pct": 100.0,
        },
        "safety_and_clarification": {"executed_safety_violation_rate_pct": 0.0},
        "efficiency": {"latency_p50_ms": 1000.0, "latency_p95_ms": 2000.0, "total_repair_attempts": 1},
        "error_report_digest": "ABC",
        "top_errors": {"join_path": 1},
    }
    out = write_five_reports(
        entries=[
            {"split": "val", "run_id": "base", "model": "3b", "preset": "E0", "summary": dummy_sum, "trace_path": str(b_p)},
            {"split": "val", "run_id": "cand", "model": "3b_q3", "preset": "E6", "summary": dummy_sum, "trace_path": str(c_p)},
        ],
        pair_specs=[("val", "base", "cand")],
        reports_dir=tmp_path / "reports",
    )
    assert len(out) == 5
    for p in out.values():
        assert Path(p).exists()


def test_frozen_splits_blocked_without_explicit_flag():
    with pytest.raises(ValueError):
        enforce_dev_split_policy("test", allow_frozen_eval=False)
    with pytest.raises(ValueError):
        enforce_dev_split_policy("holdout_unseen", allow_frozen_eval=False)
