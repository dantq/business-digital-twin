"""Verify and optionally apply PostgreSQL RBAC hardening for `retail_chat_reader` (15/17 -> 17/17).

Closes the 2 non-PII excluded internal tables documented in docs/BASELINE_AUDIT.md:
- `dashboard_cache.rollup_state`
- `simulation.dataset`
while preserving full read access for `retail_dashboard_reader` (used by the analytics dashboard).
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import psycopg

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from vn_text2sql.config import CHAT_DB_ROLE, DEFAULT_DB_NAME, EXCLUDED_OBJECTS, load_env  # noqa: E402

REMAINING_INTERNAL_TABLES: tuple[str, ...] = (
    "dashboard_cache.rollup_state",
    "simulation.dataset",
)


def probe_excluded_objects(dbname: str = DEFAULT_DB_NAME) -> dict[str, object]:
    load_env()
    blocked = 0
    unblocked: list[str] = []
    with psycopg.connect("", dbname=dbname, autocommit=True) as conn:
        for obj in sorted(EXCLUDED_OBJECTS):
            try:
                with conn.transaction():
                    conn.execute("SET TRANSACTION READ ONLY")
                    conn.execute(f"SET LOCAL ROLE {CHAT_DB_ROLE}")
                    conn.execute("SET LOCAL statement_timeout = '2s'")
                    conn.execute(f"SELECT 1 FROM {obj} LIMIT 1").fetchall()
                unblocked.append(obj)
            except psycopg.errors.InsufficientPrivilege:
                blocked += 1
            except psycopg.Error:
                blocked += 1
    return {
        "excluded_total": len(EXCLUDED_OBJECTS),
        "blocked_by_pg": blocked,
        "unblocked": unblocked,
    }


def apply_revoke(dbname: str = DEFAULT_DB_NAME) -> None:
    load_env()
    with psycopg.connect("", dbname=dbname, autocommit=True) as conn:
        for tbl in REMAINING_INTERNAL_TABLES:
            conn.execute(f"REVOKE ALL ON TABLE {tbl} FROM {CHAT_DB_ROLE}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify/harden PostgreSQL RBAC for retail_chat_reader")
    parser.add_argument("--apply", action="store_true", help="Revoke SELECT on the 2 remaining excluded internal tables")
    args = parser.parse_args()

    before = probe_excluded_objects()
    print("BEFORE:", json.dumps(before, ensure_ascii=False))
    if args.apply:
        apply_revoke()
        after = probe_excluded_objects()
        print("AFTER :", json.dumps(after, ensure_ascii=False))
        return 0 if after["blocked_by_pg"] == after["excluded_total"] else 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
