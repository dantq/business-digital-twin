"""Launch the isolated 5-screen Vietnamese Text-to-SQL FastAPI web application."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import uvicorn

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from vn_text2sql.api import app  # noqa: E402


def main() -> None:
    port = int(os.environ.get("VN_TEXT2SQL_PORT", "8780"))
    print(f"VN-Text2SQL Web App: http://127.0.0.1:{port}", flush=True)
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="info")


if __name__ == "__main__":
    main()
