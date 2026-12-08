"""Read-only scenario reconciliations for phase-two data quality."""

from __future__ import annotations

import hashlib
import json
import os
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATABASE = "twin"


def load_local_env() -> None:
    env_file = ROOT / ".env"
    if not env_file.exists():
        return
    for line in env_file.read_text(encoding="utf-8-sig").splitlines():
        stripped = line.strip()
        if stripped and not stripped.startswith("#") and "=" in stripped:
            key, value = stripped.split("=", 1)
            os.environ[key.strip()] = value.strip()


def main() -> None:
    load_local_env()
    import psycopg

    report: dict = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "database": DATABASE,
        "read_only": True,
        "snapshot_isolation": "REPEATABLE READ",
        "watermark": None,
        "dataset_version": None,
        "checks": {},
    }

    with psycopg.connect(dbname=DATABASE, application_name="phase2-scenario-audit") as conn:
        with conn.transaction():
            conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            conn.execute("SET LOCAL statement_timeout='90s'")
            watermark, version = conn.execute(
                "SELECT processed_until, version FROM simulation.dataset WHERE id=1"
            ).fetchone()
            report["watermark"] = watermark.isoformat() if watermark else None
            report["dataset_version"] = version

            returns = conn.execute(
                """
                SELECT count(*),
                       count(*) FILTER (WHERE r.quantity < i.quantity),
                       count(*) FILTER (WHERE NOT r.restock),
                       count(*) FILTER (WHERE r.refund_due > 0)
                FROM sales.returns r
                JOIN sales.invoice_items i
                  ON i.invoice_id=r.invoice_id AND i.line_no=r.line_no
                """
            ).fetchone()
            return_violations = conn.execute(
                """
                SELECT count(*)
                FROM sales.returns r
                JOIN sales.invoice_items i
                  ON i.invoice_id=r.invoice_id AND i.line_no=r.line_no
                WHERE r.quantity > i.quantity
                   OR r.net <> round(i.net::numeric*r.quantity/i.quantity)
                   OR r.tax <> round(i.tax::numeric*r.quantity/i.quantity)
                   OR r.cost <> round(i.cost::numeric*r.quantity/i.quantity)
                   OR r.ar_credit+r.refund_due <> r.net+r.tax
                   OR (SELECT count(*) FROM inventory.stock_movements m
                       WHERE m.event_id=r.id) <> CASE WHEN r.restock THEN 1 ELSE 0 END
                   OR (r.restock AND NOT EXISTS (
                       SELECT 1 FROM inventory.stock_movements m
                       JOIN sales.invoices inv ON inv.id=r.invoice_id
                       JOIN sales.orders o ON o.id=inv.order_id
                       WHERE m.event_id=r.id AND m.product_id=i.product_id
                         AND m.warehouse_id=o.store_id AND m.quantity=r.quantity
                         AND m.value=r.cost
                   ))
                """
            ).fetchone()[0]
            return_overages = conn.execute(
                """
                SELECT count(*)
                FROM (
                    SELECT r.invoice_id, r.line_no
                    FROM sales.returns r
                    JOIN sales.invoice_items i
                      ON i.invoice_id=r.invoice_id AND i.line_no=r.line_no
                    GROUP BY r.invoice_id, r.line_no, i.quantity, i.net, i.tax, i.cost
                    HAVING sum(r.quantity) > i.quantity
                        OR sum(r.net) > i.net OR sum(r.tax) > i.tax
                        OR sum(r.cost) > i.cost
                ) over_returned_lines
                """
            ).fetchone()[0]
            report["checks"]["returns"] = {
                "return_count": returns[0],
                "partial_quantity_returns": returns[1],
                "non_restocked_returns": returns[2],
                "returns_with_refund_due": returns[3],
                "row_level_violations": return_violations,
                "cumulative_line_overages": return_overages,
                "passed": returns[0] > 0 and return_violations == 0 and return_overages == 0,
            }

            partial_invoices = conn.execute(
                """
                SELECT r.id, r.total, r.outstanding
                FROM finance.receivables r
                WHERE r.outstanding > 0 AND r.outstanding < r.total
                  AND EXISTS (
                      SELECT 1 FROM finance.receipts p WHERE p.invoice_id=r.id
                  )
                LIMIT 30
                """
            ).fetchall()
            partial_violations = 0
            for invoice_id, total, outstanding in partial_invoices:
                paid, written_off, return_credits = conn.execute(
                    """
                    SELECT
                      (SELECT coalesce(sum(amount),0) FROM finance.receipts
                       WHERE invoice_id=%s),
                      (SELECT coalesce(sum(amount),0) FROM finance.writeoffs
                       WHERE invoice_id=%s),
                      (SELECT coalesce(sum(ar_credit),0) FROM sales.returns
                       WHERE invoice_id=%s)
                    """,
                    (invoice_id, invoice_id, invoice_id),
                ).fetchone()
                if total != paid + outstanding + written_off + return_credits:
                    partial_violations += 1
            report["checks"]["partial_customer_payments"] = {
                "sample_size": len(partial_invoices),
                "sampled_balance_equation_violations": partial_violations,
                "comparison": "receivables subledger view versus its receipt, write-off and return-credit components",
                "equation": "invoice total = receipts + outstanding + write-offs + return AR credits",
                "passed": len(partial_invoices) > 0 and partial_violations == 0,
            }

            purchase_coverage = conn.execute(
                """
                WITH receipt_totals AS (
                    SELECT p.id, p.quantity, count(r.id) AS receipt_count,
                           coalesce(sum(r.quantity),0) AS received
                    FROM procurement.purchase_orders p
                    LEFT JOIN procurement.goods_receipts r ON r.purchase_id=p.id
                    GROUP BY p.id, p.quantity
                )
                SELECT count(*),
                       count(*) FILTER (WHERE receipt_count > 1),
                       count(*) FILTER (WHERE received > quantity),
                       count(*) FILTER (WHERE receipt_count > 0 AND received < quantity)
                FROM receipt_totals
                """
            ).fetchone()
            receipt_violations = conn.execute(
                """
                SELECT count(*)
                FROM procurement.goods_receipts r
                JOIN procurement.purchase_orders p ON p.id=r.purchase_id
                LEFT JOIN procurement.supplier_invoices i ON i.id=r.id
                WHERE i.id IS NULL
                   OR i.net <> r.quantity*p.unit_cost
                   OR i.amount <> i.net+i.tax
                   OR i.tax <> round(i.net*.10)
                   OR (SELECT count(*) FROM inventory.stock_movements m
                       WHERE m.event_id=r.id) <> 1
                   OR NOT EXISTS (
                       SELECT 1 FROM inventory.stock_movements m
                       WHERE m.event_id=r.id AND m.product_id=p.product_id
                         AND m.warehouse_id=p.warehouse_id AND m.quantity=r.quantity
                         AND m.value=r.quantity*p.unit_cost
                   )
                """
            ).fetchone()[0]
            arrival = conn.execute(
                """
                SELECT count(*),
                       count(*) FILTER (WHERE e.occurred_at > p.expected_at),
                       count(*) FILTER (WHERE e.occurred_at < p.expected_at),
                       max(extract(epoch FROM (e.occurred_at-p.expected_at))/86400.0)
                FROM procurement.goods_receipts r
                JOIN procurement.purchase_orders p ON p.id=r.purchase_id
                JOIN simulation.events e ON e.id=r.id
                """
            ).fetchone()
            report["checks"]["supplier_receipts"] = {
                "purchase_orders": purchase_coverage[0],
                "orders_with_multiple_receipts": purchase_coverage[1],
                "orders_over_received": purchase_coverage[2],
                "orders_partially_received_at_watermark": purchase_coverage[3],
                "receipt_count": arrival[0],
                "receipts_after_expected_at": arrival[1],
                "receipts_before_expected_at": arrival[2],
                "maximum_days_after_expected_at": float(arrival[3] or 0),
                "receipt_invoice_stock_violations": receipt_violations,
                "passed": (
                    purchase_coverage[1] > 0
                    and purchase_coverage[2] == 0
                    and arrival[1] > 0
                    and arrival[2] == 0
                    and receipt_violations == 0
                ),
            }

    checks = report["checks"]
    report["complete"] = all(item["passed"] for item in checks.values())
    report["audit_script_sha256"] = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    out_dir = ROOT / "artifacts" / "operations"
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / f"phase2-scenario-audit-{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}.json"
    if out.exists():
        raise FileExistsError(f"Refusing to overwrite existing report: {out}")
    out.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps({
        "database": report["database"],
        "watermark": report["watermark"],
        "complete": report["complete"],
        "checks": {name: result["passed"] for name, result in checks.items()},
    }, ensure_ascii=False))
    print(f"Report: {out.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
