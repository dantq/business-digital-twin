"""Verify SHA-256 integrity of frozen VN-Text2SQL v1 datasets and core baseline files.

Checks both canonical CRLF hashes (matching README.md) and LF-normalized hashes
so verification works reliably across Windows Git checkouts and GitHub/Linux archives.
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

FROZEN_DATASETS_CRLF_SHA256: dict[str, str] = {
    "benchmarks/vn_retailsql/train.json": "F4DA1F4B25E999EBF528DAC5390075BADAD0BF70CDA9270CD567B33867AF9444",
    "benchmarks/vn_retailsql/val.json": "0FA259C31B1226AE6F0CCFAA5060BBDCE1C90E68BADF7B08708D7834EA441308",
    "benchmarks/vn_retailsql/test.json": "312688307BF0E8B37080651ACEF16D74B03C838B04E6D797E87D1D6265C8CA6B",
    "benchmarks/vn_retailsql/holdout_unseen.json": "ECA70283D0494C163599CCC53F5CB631C8812FDC0DF32C11B9153F447569491A",
    "benchmarks/vn_retailsql/valid_empty_diagnostic.json": "3809CABD25016A73FC604225B35A471834FC80F6EFA694F33523252ED3D30BB9",
}

FROZEN_CORE_LF_SHA256: dict[str, str] = {
    "src/vn_text2sql/ast_guard.py": "DCC11ECD1907A7461B63802BD8073075D95BC4A64F17B43B7A1C1823A547ABFA",
    "src/vn_text2sql/config.py": "B8DEF414DE455D4E4409A284D36C0CD958B8B4F2A130DE69E03C542BA2F7CB8F",
    "src/vn_text2sql/evaluator.py": "A8FFD6A290847FB19574412F67B3D1FCB6BA519144FD9C16690380A0C209AA84",
    "src/vn_text2sql/executor.py": "2F1CB9532B5DF79EF4613E28BE9D29E446BDB427644C01A06B378507F6AFB12A",
    "src/vn_text2sql/fk_graph.py": "341FBC387448FA52246F9651FDD8714E1569B305B9E7601FCA387B1E8BE882E6",
    "src/vn_text2sql/glossary.py": "0F847C9007A7F54C562AB5F3F341B5E876FC86987565C85A7FA1EB4A48D23601",
    "src/vn_text2sql/intent_analyzer.py": "EB49696ED59F3E96C2369E10316EF97D9ED647E3A7A558489FEADE65BA526D6F",
    "src/vn_text2sql/pipeline.py": "6EAE11801A8241388F25BF2F7A0FD918C59E384D6A6F43CDC3843A5DE17E91A4",
    "src/vn_text2sql/prompt_builder.py": "A76F004BB984C446FE8CE0F9AC4A93C4B41D50DAB48BA9D8B9FE8EB8187C6739",
    "src/vn_text2sql/retriever.py": "A21F0C79BC3539F206998F9F6A6A3876281DD2BE3BB3495296F8ED927D0078BB",
}


def sha256_normalized(path: Path, line_ending: bytes) -> str:
    raw = path.read_bytes()
    lf = raw.replace(b"\r\n", b"\n")
    data = lf if line_ending == b"\n" else lf.replace(b"\n", b"\r\n")
    return hashlib.sha256(data).hexdigest().upper()


def verify_all(root: Path = ROOT) -> tuple[bool, list[dict[str, str]]]:
    results: list[dict[str, str]] = []
    all_ok = True

    for rel, expected in FROZEN_DATASETS_CRLF_SHA256.items():
        p = root / rel
        if not p.exists():
            all_ok = False
            results.append({"file": rel, "status": "MISSING", "expected": expected, "actual": ""})
            continue
        actual = sha256_normalized(p, b"\r\n")
        ok = actual == expected
        all_ok = all_ok and ok
        results.append({"file": rel, "status": "OK" if ok else "MISMATCH", "expected": expected, "actual": actual})

    for rel, expected in FROZEN_CORE_LF_SHA256.items():
        p = root / rel
        if not p.exists():
            all_ok = False
            results.append({"file": rel, "status": "MISSING", "expected": expected, "actual": ""})
            continue
        actual = sha256_normalized(p, b"\n")
        ok = actual == expected
        all_ok = all_ok and ok
        results.append({"file": rel, "status": "OK" if ok else "MISMATCH", "expected": expected, "actual": actual})

    return all_ok, results


def main() -> int:
    ok, rows = verify_all()
    for r in rows:
        print(f"[{r['status']:8s}] {r['file']}")
        if r["status"] != "OK":
            print(f"           expected={r['expected']} actual={r['actual']}")
    print(json.dumps({"all_frozen_files_intact": ok, "checked": len(rows)}, ensure_ascii=False))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
