"""Configuration, access policies, and metadata paths for vn_text2sql."""

from __future__ import annotations

import os
from pathlib import Path

PROJECT_ROOT: Path = Path(__file__).resolve().parents[2]
PACKAGE_DIR: Path = Path(__file__).resolve().parent
METADATA_DIR: Path = PACKAGE_DIR / "metadata"

DEFAULT_DB_NAME: str = "twin"
DB_TIMEZONE: str = "Asia/Ho_Chi_Minh"
CHAT_DB_ROLE: str = "retail_chat_reader"

MAX_ROWS: int = 100
MAX_AST_NODES: int = 700
DEFAULT_STATEMENT_TIMEOUT_S: int = 15
EXPLAIN_TIMEOUT_S: int = 3

FORBIDDEN_COLUMNS: frozenset[str] = frozenset(
    {"phone", "monthly_salary", "payload", "snapshot"}
)

ALLOWED_SCHEMA_TABLES: tuple[str, ...] = (
    # Analytics & Fast Rollup Read Models (11)
    "analytics.retail_daily",
    "analytics.profit_loss",
    "analytics.balance_sheet",
    "analytics.liquidity",
    "analytics.cash_flow",
    "analytics.customer_activity",
    "analytics.known_obligations",
    "dashboard_cache.daily_account_activity",
    "dashboard_cache.daily_retail",
    "dashboard_cache.daily_products",
    "dashboard_cache.daily_cash",
    # Accounting & Fixed Assets (8)
    "accounting.accounts",
    "accounting.balance_cache",
    "accounting.trial_balance",
    "accounting.assets",
    "accounting.asset_components",
    "accounting.asset_details",
    "accounting.depreciation",
    "accounting.fiscal_periods",
    # Finance & Cash Obligations (16)
    "finance.expenses",
    "finance.expense_payments",
    "finance.expense_payables",
    "finance.receipts",
    "finance.settlements",
    "finance.writeoffs",
    "finance.receivables",
    "finance.payables",
    "finance.supplier_payments",
    "finance.refunds",
    "finance.refund_payables",
    "finance.tax_settlements",
    "finance.loan_movements",
    "finance.interest_accruals",
    "finance.interest_payments",
    "finance.payment_deferrals",
    # Inventory & Lots FEFO (7)
    "inventory.warehouses",
    "inventory.balances",
    "inventory.lots",
    "inventory.lot_movements",
    "inventory.reservations",
    "inventory.adjustments",
    "inventory.stock_movements",
    # Master Data & Reference (10)
    "master.stores",
    "master.categories",
    "master.products",
    "master.product_policies",
    "master.customers",
    "master.customer_profiles",
    "master.suppliers",
    "master.supplier_profiles",
    "reference.price_history",
    "reference.tax_rules",
    # HR (1)
    "hr.employees",
    # Procurement (5)
    "procurement.supplier_directory",
    "procurement.purchase_orders",
    "procurement.purchase_units",
    "procurement.goods_receipts",
    "procurement.supplier_invoices",
    # Sales & Customer Loyalty (8)
    "sales.orders",
    "sales.order_items",
    "sales.deliveries",
    "sales.invoices",
    "sales.invoice_items",
    "sales.returns",
    "sales.lost_demand",
    "sales.customer_loyalty",
    # Simulation metadata & policies (2)
    "simulation.events",
    "simulation.store_policy",
)

ALLOWED_SCHEMA_SET: frozenset[str] = frozenset(ALLOWED_SCHEMA_TABLES)

EXCLUDED_OBJECTS: dict[str, str] = {
    # Sensitive PII / payroll
    "hr.payroll_accruals": "sensitive_pii_salary",
    # High-volume raw journal & queue logs excluded for latency/safety
    "accounting.journal_entries": "high_volume_ledger_queue",
    "accounting.journal_lines": "high_volume_ledger_queue",
    "simulation.queue": "high_volume_ledger_queue",
    "sales.order_decisions": "high_volume_ledger_queue",
    # Internal audit, watermark state, or legacy/unscoped views
    "analytics.daily_sales": "internal_audit_or_legacy",
    "analytics.monthly_performance": "internal_audit_or_legacy",
    "audit.benchmark_cases": "internal_audit_or_legacy",
    "audit.validation_results": "internal_audit_or_legacy",
    "dashboard_cache.rollup_state": "internal_audit_or_legacy",
    "inventory.stock_balance": "internal_audit_or_legacy",
    "procurement.purchase_batch_lines": "internal_audit_or_legacy",
    "procurement.purchase_batches": "internal_audit_or_legacy",
    "reference.sources": "internal_audit_or_legacy",
    "simulation.dataset": "internal_audit_or_legacy",
    "simulation.parameter_versions": "internal_audit_or_legacy",
    "simulation.policy_decisions": "internal_audit_or_legacy",
}


def load_env(env_path: Path | None = None) -> dict[str, str]:
    """Load key=value pairs from .env into os.environ using setdefault."""
    path = env_path or (PROJECT_ROOT / ".env")
    loaded: dict[str, str] = {}
    if not path.exists():
        return loaded
    for raw_line in path.read_text(encoding="utf-8-sig").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        k = key.strip()
        v = value.strip()
        os.environ.setdefault(k, v)
        loaded[k] = v
    return loaded
