"""Download official MultiSpider-VI (AAAI 2023) dev/train JSON + 20 dev SQLite DBs."""

from __future__ import annotations

import json
import sqlite3
import sys
import urllib.parse
import urllib.request
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT_DIR = ROOT / "benchmarks" / "multispider_vi"
DB_DIR = OUT_DIR / "databases"

HF_BASE = "https://huggingface.co/datasets/dreamerdeo/multispider/resolve/main"
CORE_FILES = {
    "dev_vi.json": "dataset/multispider/with_english_value/dev_vi.json",
    "tables_vi.json": "dataset/multispider/with_english_value/tables_vi.json",
    "tables_en.json": "dataset/multispider/with_english_value/tables_en.json",
    "train_vi.json": "dataset/multispider/with_english_value/train_vi.json",
}


def download_file(url: str, dest: Path) -> None:
    if dest.exists() and dest.stat().st_size > 0:
        return
    dest.parent.mkdir(parents=True, exist_ok=True)
    req = urllib.request.Request(url, headers={"User-Agent": "vn-text2sql-benchmark/1.0"})
    with urllib.request.urlopen(req, timeout=120) as resp:
        data = resp.read()
    dest.write_bytes(data)


def main() -> int:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    DB_DIR.mkdir(parents=True, exist_ok=True)

    for local_name, remote_rel in CORE_FILES.items():
        url = f"{HF_BASE}/{urllib.parse.quote(remote_rel)}"
        dest = OUT_DIR / local_name
        print(f"[download] {local_name} ...", file=sys.stderr, flush=True)
        download_file(url, dest)

    dev_items = json.loads((OUT_DIR / "dev_vi.json").read_text(encoding="utf-8"))
    db_counts = Counter(item["db_id"] for item in dev_items)
    dev_dbs = sorted(db_counts.keys())
    print(f"[info] dev_vi.json: {len(dev_items)} examples across {len(dev_dbs)} databases", file=sys.stderr)

    downloaded_dbs = []
    missing_dbs = []
    for db_id in dev_dbs:
        remote_rel = f"dataset/spider/database/{db_id}/{db_id}.sqlite"
        dest = DB_DIR / db_id / f"{db_id}.sqlite"
        url = f"{HF_BASE}/{urllib.parse.quote(remote_rel)}"
        try:
            download_file(url, dest)
            downloaded_dbs.append(db_id)
        except Exception as exc:
            missing_dbs.append({"db_id": db_id, "error": str(exc)})

    # Verify gold SQL execution across all downloaded dev SQLite DBs
    exec_ok = 0
    exec_fail = 0
    fail_samples = []
    for idx, item in enumerate(dev_items):
        db_id = item["db_id"]
        db_path = DB_DIR / db_id / f"{db_id}.sqlite"
        if not db_path.exists():
            exec_fail += 1
            continue
        try:
            uri = f"file:{db_path.resolve()}?mode=ro"
            with sqlite3.connect(uri, uri=True, timeout=5.0) as conn:
                conn.execute(item["query"]).fetchall()
            exec_ok += 1
        except Exception as exc:
            exec_fail += 1
            if len(fail_samples) < 5:
                fail_samples.append({"idx": idx, "db_id": db_id, "error": str(exc)[:140], "query": item["query"]})

    manifest = {
        "benchmark": "MultiSpider-VI (with_english_value, AAAI 2023)",
        "source_repo": "dreamerdeo/multispider",
        "dev_examples": len(dev_items),
        "dev_databases_total": len(dev_dbs),
        "dev_databases_downloaded": len(downloaded_dbs),
        "missing_databases": missing_dbs,
        "gold_sql_exec_ok": exec_ok,
        "gold_sql_exec_fail": exec_fail,
        "gold_fail_samples": fail_samples,
        "by_db_id": dict(sorted(db_counts.items())),
        "sample_example": {
            "db_id": dev_items[0]["db_id"],
            "question": dev_items[0]["question"],
            "query": dev_items[0]["query"],
        },
    }
    (OUT_DIR / "multispider_vi_manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(json.dumps(manifest, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
