"""Export leak-free SFT / QLoRA JSONL datasets from train.json and val.json only."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from vn_text2sql.config import METADATA_DIR  # noqa: E402
from vn_text2sql.fk_graph import ForeignKeyGraph  # noqa: E402
from vn_text2sql.glossary import BusinessGlossary  # noqa: E402
from vn_text2sql.intent_analyzer import build_contextual_question  # noqa: E402
from vn_text2sql.prompt_builder import PromptBuilder, PromptSpec  # noqa: E402
from vn_text2sql.public_benchmarks import load_vn_retailsql  # noqa: E402
from vn_text2sql.retriever import HybridSchemaRetriever  # noqa: E402
from vn_text2sql.schema_catalog import SchemaCatalog  # noqa: E402

BENCH_DIR = ROOT / "benchmarks" / "vn_retailsql"
QLORA_DIR = BENCH_DIR / "qlora"


def export_split_jsonl(
    split_name: str,
    retriever: HybridSchemaRetriever,
    prompt_builder: PromptBuilder,
    out_path: Path,
) -> dict[str, Any]:
    examples = [
        ex
        for ex in load_vn_retailsql(BENCH_DIR / f"{split_name}.json")
        if ex.expected_action == "execute_sql" and ex.gold_sql
    ]
    spec = PromptSpec(
        use_schema_retrieval=True,
        use_fk_graph=True,
        use_glossary=True,
        use_value_linking=True,
        use_few_shots=False,
        use_annotations=True,
    )

    records: list[dict[str, Any]] = []
    char_lengths: list[int] = []
    for ex in examples:
        q_ctx = build_contextual_question(ex.question_vi, ex.history_questions)
        ret = retriever.retrieve(
            q_ctx,
            top_k=10,
            use_fk_graph=True,
            use_glossary=True,
            use_value_linking=True,
        )
        msgs = prompt_builder.build_generation_messages(
            q_ctx,
            spec=spec,
            retrieval=ret,
            few_shots=None,
        )
        msgs.append(
            {
                "role": "assistant",
                "content": json.dumps({"sql": ex.gold_sql}, ensure_ascii=False),
            }
        )
        total_chars = sum(len(m["content"]) for m in msgs)
        char_lengths.append(total_chars)
        records.append(
            {
                "question_id": ex.question_id,
                "query_family": ex.query_family,
                "category": ex.category,
                "split": split_name,
                "messages": msgs,
            }
        )

    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", encoding="utf-8") as fh:
        for row in records:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")

    est_tokens = sorted(round(c / 3.2) for c in char_lengths)
    return {
        "split": split_name,
        "count": len(records),
        "question_ids": [r["question_id"] for r in records],
        "query_families": sorted({r["query_family"] for r in records}),
        "avg_chars": round(sum(char_lengths) / max(1, len(char_lengths)), 1),
        "max_chars": max(char_lengths) if char_lengths else 0,
        "est_tokens_p50": est_tokens[len(est_tokens) // 2] if est_tokens else 0,
        "est_tokens_max": max(est_tokens) if est_tokens else 0,
        "output_file": str(out_path),
    }


def main() -> int:
    catalog = SchemaCatalog.from_json(METADATA_DIR / "schema_catalog.json")
    fk_graph = ForeignKeyGraph.from_json(METADATA_DIR / "fk_graph.json")
    glossary = BusinessGlossary.from_json(METADATA_DIR / "business_glossary.json")
    retriever = HybridSchemaRetriever(catalog, fk_graph, glossary)
    pb = PromptBuilder(catalog, glossary)

    train_stats = export_split_jsonl("train", retriever, pb, QLORA_DIR / "train_qlora.jsonl")
    val_stats = export_split_jsonl("val", retriever, pb, QLORA_DIR / "val_qlora.jsonl")

    # Enforce zero overlap with held-out test.json
    test_examples = load_vn_retailsql(BENCH_DIR / "test.json")
    test_qids = {ex.question_id for ex in test_examples}
    test_fams = {ex.query_family for ex in test_examples}

    assert set(train_stats["question_ids"]).isdisjoint(test_qids)
    assert set(val_stats["question_ids"]).isdisjoint(test_qids)
    assert set(train_stats["query_families"]).isdisjoint(test_fams)
    assert set(val_stats["query_families"]).isdisjoint(test_fams)

    manifest = {
        "dataset": "VN-RetailSQL-QLoRA",
        "zero_test_leakage_verified": True,
        "train": {k: v for k, v in train_stats.items() if k not in {"question_ids", "query_families"}},
        "val": {k: v for k, v in val_stats.items() if k not in {"question_ids", "query_families"}},
    }
    (QLORA_DIR / "qlora_manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(json.dumps(manifest, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
