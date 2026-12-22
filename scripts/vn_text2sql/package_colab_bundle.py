"""Package the isolated VN-Text2SQL code & benchmark bundle for Google Colab / Kaggle."""

from __future__ import annotations

import json
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT_ZIP = ROOT / "notebooks_vn_text2sql" / "vn_text2sql_colab_bundle.zip"

INCLUDE_DIRS = [
    ROOT / "src" / "vn_text2sql",
    ROOT / "benchmarks" / "vn_retailsql",
    ROOT / "scripts" / "vn_text2sql",
    ROOT / "configs",
]


def build_bundle(out_zip: Path = OUT_ZIP) -> dict[str, object]:
    out_zip.parent.mkdir(parents=True, exist_ok=True)
    files_added: list[str] = []
    with zipfile.ZipFile(out_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for base in INCLUDE_DIRS:
            for p in sorted(base.rglob("*")):
                if p.is_dir():
                    continue
                if "__pycache__" in p.parts or p.suffix in {".pyc", ".pyo"}:
                    continue
                rel = p.relative_to(ROOT).as_posix()
                zf.write(p, arcname=rel)
                files_added.append(rel)
    return {
        "bundle_path": str(out_zip),
        "file_count": len(files_added),
        "size_kb": round(out_zip.stat().st_size / 1024.0, 2),
        "sample_files": files_added[:12],
    }


if __name__ == "__main__":
    print(json.dumps(build_bundle(), ensure_ascii=False, indent=2))
