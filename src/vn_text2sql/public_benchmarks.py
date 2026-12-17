"""Loaders for VN-RetailSQL, MultiSpider-VI / ViText2SQL / Spider, and BIRD-dev."""

from __future__ import annotations

import json
from pathlib import Path

from .evaluator import BenchmarkExample


def load_vn_retailsql(path: Path, *, split: str | None = None) -> list[BenchmarkExample]:
    """Load VN-RetailSQL dataset JSON and optionally filter by split."""
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    items = raw.get("examples", raw) if isinstance(raw, dict) else raw
    examples = [BenchmarkExample.from_dict(item) for item in items]
    if split is not None:
        examples = [ex for ex in examples if ex.split == split]
    return examples


def resolve_sqlite_db_path(db_root_dir: Path, db_id: str) -> Path:
    """Resolve `<db_root>/<db_id>/<db_id>.sqlite` or fallback `<db_root>/<db_id>.sqlite`."""
    nested = db_root_dir / db_id / f"{db_id}.sqlite"
    if nested.exists():
        return nested
    flat = db_root_dir / f"{db_id}.sqlite"
    if flat.exists():
        return flat
    return nested


def load_spider_format(
    json_path: Path,
    db_root_dir: Path,
    *,
    benchmark_name: str = "multispider_vi",
    split: str = "dev",
    limit: int | None = None,
) -> list[BenchmarkExample]:
    """Load MultiSpider-VI / ViText2SQL / Spider JSON records into BenchmarkExample."""
    raw = json.loads(Path(json_path).read_text(encoding="utf-8"))
    items = raw if isinstance(raw, list) else raw.get("data", [])
    out: list[BenchmarkExample] = []
    for idx, item in enumerate(items):
        if limit is not None and len(out) >= limit:
            break
        db_id = str(item["db_id"])
        q = str(item.get("question") or item.get("question_vi") or "").strip()
        sql = str(item.get("query") or item.get("SQL") or item.get("sql") or "").strip()
        qid = str(item.get("question_id") or f"{benchmark_name}_{split}_{idx:04d}")
        out.append(
            BenchmarkExample(
                question_id=qid,
                question_vi=q,
                db_id=db_id,
                category=f"{benchmark_name}_{split}",
                difficulty=str(item.get("difficulty") or "unknown"),
                expected_action="execute_sql",
                query_family=f"{benchmark_name}:{db_id}:{idx}",
                intent=benchmark_name,
                gold_sql=sql,
                split=split,
            )
        )
    return out


def load_bird_format(
    json_path: Path,
    db_root_dir: Path,
    *,
    split: str = "dev",
    limit: int | None = None,
) -> list[BenchmarkExample]:
    """Load BIRD-dev JSON records (including external knowledge `evidence`)."""
    raw = json.loads(Path(json_path).read_text(encoding="utf-8"))
    items = raw if isinstance(raw, list) else raw.get("data", [])
    out: list[BenchmarkExample] = []
    for idx, item in enumerate(items):
        if limit is not None and len(out) >= limit:
            break
        db_id = str(item["db_id"])
        qid = str(item.get("question_id") or f"bird_{split}_{idx:04d}")
        out.append(
            BenchmarkExample(
                question_id=f"BIRD_{qid}",
                question_vi=str(item.get("question") or "").strip(),
                db_id=db_id,
                category=f"bird_{split}",
                difficulty=str(item.get("difficulty") or "moderate"),
                expected_action="execute_sql",
                query_family=f"bird:{db_id}:{qid}",
                intent="bird_benchmark",
                gold_sql=str(item.get("SQL") or item.get("query") or "").strip(),
                evidence=str(item.get("evidence") or "").strip(),
                split=split,
            )
        )
    return out
