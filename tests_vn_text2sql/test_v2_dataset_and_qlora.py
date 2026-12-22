"""Unit and non-leakage integrity tests for Task 5 (D1/D2/D3 datasets, QLoRA Q0-Q7 manifests, GGUF Modelfile)."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts" / "vn_text2sql"))

from export_qlora_gguf import generate_ollama_modelfile  # noqa: E402
from train_qlora_v2 import run_experiment  # noqa: E402
from vn_text2sql.glossary import normalize_vi  # noqa: E402
from vn_text2sql.public_benchmarks import load_vn_retailsql  # noqa: E402

QLORA_V2_DIR = ROOT / "benchmarks" / "vn_retailsql" / "qlora_v2"
BENCH_DIR = ROOT / "benchmarks" / "vn_retailsql"


def test_qlora_experiments_q0_to_q7_config_valid() -> None:
    cfg = json.loads((ROOT / "configs" / "v2" / "qlora_experiments.json").read_text(encoding="utf-8"))
    exps = cfg["experiments"]
    assert set(exps.keys()) == {"Q0", "Q1", "Q2", "Q3", "Q4", "Q5", "Q6", "Q7"}
    # Multi-seed verification configured for final Q3 (3B) and Q7 (7B)
    assert len(exps["Q3"]["seeds"]) >= 2
    assert len(exps["Q7"]["seeds"]) >= 2
    assert cfg["fixed_training_hyperparams"]["completion_only_loss"] is True


def test_d1_d2_d3_schema_verified_and_zero_leakage() -> None:
    manifest_path = QLORA_V2_DIR / "dataset_v2_manifest.json"
    assert manifest_path.exists(), "Run scripts/vn_text2sql/prepare_dataset_v2.py first."
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert manifest["zero_test_holdout_leakage_verified"] is True
    assert manifest["zero_unverified_llm_labels"] is True

    # Build frozen blocklist from test.json and holdout_unseen.json
    frozen_fams: set[str] = set()
    frozen_qs: set[str] = set()
    for fn in ("test.json", "holdout_unseen.json"):
        for ex in load_vn_retailsql(BENCH_DIR / fn):
            if ex.query_family:
                frozen_fams.add(ex.query_family)
            frozen_qs.add(normalize_vi(ex.question_vi))

    required_keys = {
        "sample_id",
        "question_vi",
        "intent",
        "required_tables",
        "required_columns",
        "business_rules",
        "gold_sql",
        "execution_verified",
        "difficulty",
        "source",
        "annotation_status",
        "messages",
    }
    for fname in ("train_d1_clean.jsonl", "train_d2_error_focused.jsonl", "train_d3_business_aware.jsonl"):
        rows = [json.loads(l) for l in (QLORA_V2_DIR / fname).read_text(encoding="utf-8").splitlines() if l.strip()]
        assert len(rows) >= 235
        for r in rows:
            assert required_keys.issubset(r.keys())
            assert r["annotation_status"] == "verified_gold"
            assert r["execution_verified"] is True
            assert r.get("query_family") not in frozen_fams
            assert normalize_vi(r["question_vi"]) not in frozen_qs


def test_train_qlora_v2_dry_run_generates_manifest_and_model_card(tmp_path: Path) -> None:
    manifest = run_experiment(exp_id="Q3", seed=42, output_root=tmp_path, dry_run=True)
    assert manifest["status"] == "dry_run_validated"
    assert manifest["experiment_id"] == "Q3"
    assert manifest["seed"] == 42
    run_dir = tmp_path / "q3_3b_seed42"
    assert (run_dir / "experiment_manifest.json").exists()
    assert (run_dir / "MODEL_CARD.md").exists()


def test_gguf_exporter_generates_clean_qwen_modelfile(tmp_path: Path) -> None:
    fake_gguf = tmp_path / "model-Q4_K_M.gguf"
    fake_gguf.write_bytes(b"GGUF")
    mf = generate_ollama_modelfile(fake_gguf, num_ctx=3072, temperature=0.0)
    assert "FROM " in mf
    assert "<|im_start|>" in mf
    assert "eos-copilot" not in mf.lower()
