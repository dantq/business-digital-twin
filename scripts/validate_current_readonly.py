"""Run V4 cross-ledger invariants against the current database without writes."""

from __future__ import annotations

import json
import os
import argparse
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
os.environ["PATH"] = r"C:\Program Files\PostgreSQL\18\bin" + os.pathsep + os.environ.get("PATH", "")

for line in (ROOT / ".env").read_text(encoding="utf-8-sig").splitlines():
    stripped = line.strip()
    if stripped and not stripped.startswith("#") and "=" in stripped:
        key, value = stripped.split("=", 1)
        os.environ[key.strip()] = value.strip()

import psycopg

from twin.checks import CHECKS as BASE_CHECKS
from twin.retail_checks import CHECKS as RETAIL_CHECKS
from twin.enterprise_checks import CHECKS as ENTERPRISE_CHECKS


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--include-slow", action="store_true", help="also run stock_history, a full movement-history sort")
    args = parser.parse_args()
    database = os.environ.get("TWIN_VALIDATION_DATABASE") or os.environ.get("PGDATABASE", "")
    if database != "twin":
        raise SystemExit(f"Refusing unexpected database name: {database!r}")

    out_dir = ROOT / "artifacts" / "operations"
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / f"checkpoint-validation-{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}.json"

    checks = {**BASE_CHECKS, **RETAIL_CHECKS, **ENTERPRISE_CHECKS}
    slow = {"stock_history"}
    selected = checks if args.include_slow else {k: v for k, v in checks.items() if k not in slow}
    report = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "database": database,
        "watermark": None,
        "dataset_version": None,
        "read_only": True,
        "complete": False,
        "checks_passed": 0,
        "checks_failed": [],
        "not_run": list(checks),
        "checks": {},
    }

    def save_report() -> None:
        report["checks_passed"] = sum(item["passed"] for item in report["checks"].values())
        report["checks_failed"] = [name for name, item in report["checks"].items() if not item["passed"]]
        report["complete"] = not report["checks_failed"] and not report["not_run"]
        out.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    with psycopg.connect(dbname=database, application_name="twin-readonly-validation") as conn:
        with conn.transaction():
            conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            statement_timeout = os.environ.get("TWIN_VALIDATION_STATEMENT_TIMEOUT", "60min")
            conn.execute("SELECT set_config('statement_timeout', %s, true)", (statement_timeout,))
            watermark, version = conn.execute(
                "SELECT processed_until, version FROM simulation.dataset WHERE id=1"
            ).fetchone()
            report["watermark"] = watermark.isoformat() if watermark else None
            report["dataset_version"] = version
            save_report()
            for name, query in selected.items():
                started = time.perf_counter()
                bad = conn.execute(f"SELECT * FROM ({query}) check_rows LIMIT 1").fetchone()
                report["checks"][name] = {"passed": bad is None, "seconds": round(time.perf_counter() - started, 3)}
                report["not_run"].remove(name)
                save_report()
                print(f"{name}: {'PASS' if bad is None else 'FAIL'} ({report['checks'][name]['seconds']}s)", flush=True)
                if bad is not None:
                    break

    if not args.include_slow:
        report["not_run"].sort()
        save_report()

    print(json.dumps({key: report[key] for key in ("database", "watermark", "checks_passed", "checks_failed", "not_run", "complete")}, ensure_ascii=False))
    print(f"Report: {out.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
