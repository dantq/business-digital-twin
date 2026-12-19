"""Clean multi-pass pdfLaTeX + BibTeX compiler and verifier for thesis-final-text2sql-2026-12-18.pdf."""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
THESIS_DIR = ROOT / "thesis"
PDFLATEX = Path(r"C:\Users\ADMIN\AppData\Local\Programs\MiKTeX\miktex\bin\x64\pdflatex.exe")
BIBTEX = Path(r"C:\Users\ADMIN\AppData\Local\Programs\MiKTeX\miktex\bin\x64\bibtex.exe")
OUT_PDF = ROOT / "thesis-final-text2sql-2026-12-18.pdf"


def _run(cmd: list[str]) -> int:
    print("[compile]", " ".join(cmd), flush=True)
    proc = subprocess.run(cmd, cwd=str(THESIS_DIR), capture_output=True, text=True, encoding="utf-8", errors="replace")
    if proc.returncode != 0:
        print(proc.stdout[-2500:])
        print(proc.stderr[-1500:])
    return proc.returncode


def main() -> int:
    for exe in (PDFLATEX, BIBTEX):
        if not exe.exists():
            print(f"Missing binary: {exe}", file=sys.stderr)
            return 2

    rc1 = _run([str(PDFLATEX), "-interaction=nonstopmode", "-halt-on-error", "main.tex"])
    if rc1 != 0:
        return rc1
    rc2 = _run([str(BIBTEX), "main"])
    if rc2 != 0:
        return rc2
    for _ in range(2):
        rc = _run([str(PDFLATEX), "-interaction=nonstopmode", "-halt-on-error", "main.tex"])
        if rc != 0:
            return rc

    log_txt = (THESIS_DIR / "main.log").read_text(encoding="utf-8", errors="replace")
    blg_txt = (THESIS_DIR / "main.blg").read_text(encoding="utf-8", errors="replace")
    undef_refs = [ln for ln in log_txt.splitlines() if "Reference `" in ln and "undefined" in ln]
    undef_cites = [ln for ln in log_txt.splitlines() if "Citation `" in ln and "undefined" in ln]
    fatal_err = [ln for ln in log_txt.splitlines() if ln.startswith("! ")]
    bib_err = [ln for ln in blg_txt.splitlines() if "error message" in ln.lower()]

    print(f"Log audit: fatal={len(fatal_err)} | undef_refs={len(undef_refs)} | undef_cites={len(undef_cites)} | bib_err={len(bib_err)}")
    for grp in (fatal_err, undef_refs, undef_cites, bib_err):
        for ln in grp[:10]:
            print("  WARN/ERR:", ln)

    main_pdf = THESIS_DIR / "main.pdf"
    if not main_pdf.exists():
        print("Missing thesis/main.pdf after compilation!", file=sys.stderr)
        return 1
    shutil.copy2(main_pdf, OUT_PDF)
    print(f"Copied {main_pdf} -> {OUT_PDF} ({OUT_PDF.stat().st_size:,} bytes)")
    return 0 if (not fatal_err and not undef_refs and not undef_cites) else 1


if __name__ == "__main__":
    raise SystemExit(main())
