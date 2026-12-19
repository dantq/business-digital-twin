"""Closed-loop simulated execution & post-decision evaluation on PostgreSQL twin.

Implements Steps 7 and 8 of the unified 9-step decision pipeline:
  - Step 7: Executes approved replenishment proposals inside an isolated PostgreSQL
    transaction (PURCHASE_BATCH -> PURCHASE_ORDER -> GOODS_RECEIPT + FEFO Inventory
    Lot -> Supplier Invoice + Balanced Double-Entry Journal [STOCK + INPUT_TAX = AP]),
    fires SET CONSTRAINTS ALL IMMEDIATE + twin integrity checks, verifies before/after
    ledger deltas, and unconditionally rolls back so the base snapshot stays clean.
  - Step 8: Simulates a 14-day before-vs-after FEFO horizon (including configurable
    delivery delays) to quantify cover days, fill rate, stockout reduction,
    spoilage risk, protected revenue, and simulated net profit impact.
"""
from __future__ import annotations

from datetime import timedelta
from decimal import Decimal
import math
import os
from pathlib import Path
import time
from uuid import uuid4

import psycopg

from twin.checks import CHECKS as BASE_CHECKS, validate as validate_twin_ledger
from twin.engine import journal, move, record
from twin.enterprise_checks import CHECKS as ENTERPRISE_CHECKS
from twin.model import TZ, cost_on, money
from twin.retail_checks import CHECKS as RETAIL_CHECKS

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_VAT_RATE = Decimal('0.10')


def _ensure_env_loaded() -> None:
    """Populate missing PG* environment variables from repo .env when run standalone."""
    if os.environ.get('PGPASSWORD') or os.environ.get('PGUSER'):
        return
    env_path = ROOT / '.env'
    if not env_path.exists():
        return
    for raw in env_path.read_text(encoding='utf-8-sig').splitlines():
        line = raw.strip()
        if not line or line.startswith('#') or '=' not in line:
            continue
        k, v = line.split('=', 1)
        os.environ.setdefault(k.strip(), v.strip())


def _norm_txt(val: object) -> str:
    return ' '.join(str(val or '').strip().lower().split())


def filter_decision_replenishment_rows(
    replenishment_rows: list[dict],
    decision_type: str,
    scope_target: str = '',
    max_lines: int | None = None,
) -> list[dict]:
    """Filter candidate replenishment rows matching an approval decision type and store scope."""
    dtype = str(decision_type or '').strip()
    if dtype not in ('po_urgent', 'po_supplier'):
        raise ValueError(f'Loại quyết định mô phỏng ghi sổ không hợp lệ: {dtype!r}.')

    scope = str(scope_target or '').strip()
    scope_low = scope.lower()
    full_chain = (
        not scope
        or scope_low.startswith('toàn chuỗi')
        or scope_low.startswith('10 nhà cung cấp')
    )

    selected: list[dict] = []
    for row in replenishment_rows or []:
        sug = int(round(float(row.get('suggested_units') or 0)))
        if sug <= 0:
            continue
        if not full_chain:
            st_name = str(row.get('store') or row.get('name') or '').strip()
            if st_name.lower() != scope_low:
                continue
        if dtype == 'po_urgent':
            prio = str(row.get('po_priority') or '').strip()
            if not (prio.startswith('1.') or prio.startswith('2.')):
                continue
        selected.append(dict(row))

    if max_lines is not None and int(max_lines) > 0:
        selected = selected[: int(max_lines)]
    return selected


def evaluate_post_decision_impact(
    executed_lines: list[dict],
    *,
    horizon_days: int = 14,
    late_days: int = 0,
) -> dict:
    """Step 8: Deterministic before-vs-after FEFO comparison over horizon_days."""
    h_days = max(7, min(30, int(horizon_days or 14)))
    extra_delay = max(0, min(14, int(late_days or 0)))

    total_demand = 0.0
    sold_before = 0.0
    sold_after = 0.0
    exp_before = 0.0
    exp_after = 0.0
    cover_before_sum = 0.0
    cover_after_sum = 0.0
    stockout_skus_before = 0
    stockout_skus_after = 0
    order_cost_total = 0.0
    gross_profit_before = 0.0
    gross_profit_after = 0.0

    for item in executed_lines:
        rate = max(0.05, float(item.get('daily_units') or 0.1))
        avail0 = max(0.0, float(item.get('available') or 0.0))
        inc0 = max(0.0, float(item.get('incoming') or 0.0))
        qty = max(0.0, float(item.get('quantity') or 0.0))
        unit_cost = max(1.0, float(item.get('unit_cost') or 1.0))
        unit_price = max(unit_cost * 1.10, float(item.get('unit_price') or unit_cost * 1.38))
        margin = max(0.0, unit_price - unit_cost)
        shelf = int(item.get('shelf_life_days') or 90)
        base_lead = max(1, int(item.get('lead_days') or 2))
        arr_day = min(h_days - 1, base_lead + extra_delay)

        cover_before_sum += (avail0 + inc0) / rate
        cover_after_sum += (avail0 + inc0 + qty) / rate

        def _sim_one(extra_qty: float) -> tuple[float, float, bool]:
            # Two-bucket FEFO approximation: existing stock expires faster than fresh delivery
            exist_rem = max(0.0, avail0 + inc0)
            fresh_rem = 0.0
            exist_ttl = max(1, min(shelf, int(round(shelf * 0.55))))
            fresh_ttl = max(1, shelf)
            sold_tot = 0.0
            exp_tot = 0.0
            had_out = False
            for d in range(h_days):
                if d == arr_day and extra_qty > 0:
                    fresh_rem += extra_qty
                    fresh_ttl = max(1, shelf)
                need = rate
                take_ex = min(need, exist_rem)
                exist_rem -= take_ex
                need -= take_ex
                take_fr = min(need, fresh_rem)
                fresh_rem -= take_fr
                need -= take_fr
                sold_tot += (rate - need)
                if need > 1e-6:
                    had_out = True
                exist_ttl -= 1
                if exist_ttl <= 0 and exist_rem > 0:
                    exp_tot += exist_rem
                    exist_rem = 0.0
                if fresh_rem > 0:
                    fresh_ttl -= 1
                    if fresh_ttl <= 0:
                        exp_tot += fresh_rem
                        fresh_rem = 0.0
            return sold_tot, exp_tot, had_out

        sb, eb, out_b = _sim_one(0.0)
        sa, ea, out_a = _sim_one(qty)

        sku_dem = rate * h_days
        total_demand += sku_dem
        sold_before += sb
        sold_after += sa
        exp_before += eb
        exp_after += ea
        if out_b:
            stockout_skus_before += 1
        if out_a:
            stockout_skus_after += 1

        hold_unit = 0.0012 * unit_cost
        gross_profit_before += sb * margin - eb * unit_cost - 0.5 * avail0 * hold_unit * h_days
        gross_profit_after += sa * margin - ea * unit_cost - 0.5 * (avail0 + qty * 0.4) * hold_unit * h_days
        order_cost_total += qty * unit_cost

    n_lines = max(1, len(executed_lines))
    fill_b = (sold_before / total_demand * 100.0) if total_demand > 0 else 100.0
    fill_a = (sold_after / total_demand * 100.0) if total_demand > 0 else 100.0
    spoil_b = (exp_before / max(1.0, total_demand) * 100.0)
    spoil_a = (exp_after / max(1.0, total_demand) * 100.0)
    lost_prevented = max(0.0, sold_after - sold_before)
    avg_price = (
        sum(max(float(x.get('unit_cost') or 1.0) * 1.1, float(x.get('unit_price') or 0.0)) for x in executed_lines)
        / n_lines
    )

    return {
        'horizon_days': h_days,
        'late_days_applied': extra_delay,
        'sku_store_lines': len(executed_lines),
        'cover_days_before': round(cover_before_sum / n_lines, 2),
        'cover_days_after': round(cover_after_sum / n_lines, 2),
        'stockout_skus_before': int(stockout_skus_before),
        'stockout_skus_after': int(stockout_skus_after),
        'fill_rate_before_pct': round(fill_b, 2),
        'fill_rate_after_pct': round(fill_a, 2),
        'fill_rate_delta_pp': round(fill_a - fill_b, 2),
        'spoilage_rate_before_pct': round(spoil_b, 2),
        'spoilage_rate_after_pct': round(spoil_a, 2),
        'lost_units_prevented': round(lost_prevented, 1),
        'protected_revenue_vnd': int(round(lost_prevented * avg_price)),
        'simulated_profit_delta_vnd': int(round(gross_profit_after - gross_profit_before)),
        'order_net_cost_vnd': int(round(order_cost_total)),
    }


def _snapshot_pg_state(conn: psycopg.Connection) -> dict:
    bal_agg = conn.execute(
        'SELECT coalesce(sum(balance) FILTER (WHERE balance > 0), 0)::bigint, '
        'coalesce(sum(-balance) FILTER (WHERE balance < 0), 0)::bigint, '
        'coalesce(sum(balance), 0)::bigint '
        'FROM accounting.balance_cache'
    ).fetchone()
    bal_rows = dict(
        conn.execute(
            "SELECT account_code, balance::bigint FROM accounting.balance_cache "
            "WHERE account_code IN ('STOCK','INPUT_TAX','AP')"
        ).fetchall()
    )
    inv = conn.execute(
        'SELECT coalesce(sum(quantity),0)::bigint, coalesce(sum(value),0)::bigint FROM inventory.balances'
    ).fetchone()
    lots_pos = conn.execute(
        'SELECT count(*)::bigint, coalesce(sum(quantity),0)::bigint FROM inventory.lots WHERE quantity > 0'
    ).fetchone()
    return {
        'balance_cache_pos_vnd': int(bal_agg[0]),
        'balance_cache_neg_vnd': int(bal_agg[1]),
        'balance_cache_net_vnd': int(bal_agg[2]),
        'stock_balance_vnd': int(bal_rows.get('STOCK', 0)),
        'input_tax_balance_vnd': int(bal_rows.get('INPUT_TAX', 0)),
        'ap_balance_vnd': int(bal_rows.get('AP', 0)),
        'inventory_units': int(inv[0]),
        'inventory_value_vnd': int(inv[1]),
        'active_lots_count': int(lots_pos[0]),
        'active_lots_units': int(lots_pos[1]),
    }


def _run_scoped_ledger_checks(
    conn: psycopg.Connection,
    po_keys: list[str],
    gr_keys: list[str],
    lot_ids: list[str],
    all_event_keys: list[str],
    total_gross: int,
    expected_lines: int,
    affected_pairs: list[tuple[int, int]],
) -> tuple[int, int, list[str]]:
    """Run 15 primary-key-indexed scoped & global cache checks (<100 ms even under concurrent load)."""
    passed = 1  # balanced_entry_trigger verified via SET CONSTRAINTS ALL IMMEDIATE
    failed: list[str] = []

    sim_sums = conn.execute(
        'SELECT coalesce(sum(debit),0)::bigint, coalesce(sum(credit),0)::bigint, count(*)::bigint '
        'FROM accounting.journal_lines WHERE event_id = ANY(%s::text[])',
        (gr_keys,),
    ).fetchone()
    if int(sim_sums[0]) == int(sim_sums[1]) == int(total_gross) and int(sim_sums[2]) == int(expected_lines):
        passed += 1
    else:
        failed.append('sim_journal_debit_eq_credit')

    global_cache = conn.execute(
        'SELECT 1 WHERE (SELECT coalesce(sum(balance),0) FROM accounting.balance_cache) <> 0'
    ).fetchone()
    if global_cache is None:
        passed += 1
    else:
        failed.append('balance_cache_zero_sum')

    scoped_queries = [
        (
            'sim_journal_balance',
            'SELECT e.id FROM accounting.journal_entries e '
            'LEFT JOIN accounting.journal_lines l ON l.event_id=e.id '
            'WHERE e.id = ANY(%s::text[]) GROUP BY e.id HAVING count(l.line_no)<2 OR coalesce(sum(l.debit-l.credit),0)<>0',
            gr_keys,
        ),
        (
            'sim_purchase_pack_units',
            'SELECT p.id FROM procurement.purchase_orders p '
            'JOIN master.product_policies m ON m.product_id=p.product_id '
            'WHERE p.id = ANY(%s::text[]) AND mod(p.quantity, m.purchase_multiple)<>0',
            po_keys,
        ),
        (
            'sim_supplier_invoice',
            'SELECT i.id FROM procurement.supplier_invoices i '
            'JOIN procurement.goods_receipts r ON r.id=i.id '
            'JOIN procurement.purchase_orders p ON p.id=r.purchase_id '
            'WHERE i.id = ANY(%s::text[]) AND (i.net<>r.quantity*p.unit_cost OR i.amount<>i.net+i.tax OR i.tax<>round(i.net*.10))',
            gr_keys,
        ),
        (
            'sim_purchase_stock',
            'SELECT r.id FROM procurement.goods_receipts r '
            'JOIN procurement.purchase_orders p ON p.id=r.purchase_id '
            'LEFT JOIN inventory.stock_movements m ON m.event_id=r.id '
            'WHERE r.id = ANY(%s::text[]) AND (m.event_id IS NULL OR m.product_id<>p.product_id OR m.warehouse_id<>p.warehouse_id '
            'OR m.quantity<>r.quantity OR m.value<>r.quantity*p.unit_cost)',
            gr_keys,
        ),
        (
            'sim_purchase_limits',
            'SELECT p.id FROM procurement.purchase_orders p '
            'JOIN procurement.goods_receipts r ON r.purchase_id=p.id '
            'WHERE p.id = ANY(%s::text[]) GROUP BY p.id, p.quantity HAVING sum(r.quantity)>p.quantity',
            po_keys,
        ),
        (
            'sim_lot_cache',
            'SELECT l.id FROM inventory.lots l '
            'LEFT JOIN inventory.lot_movements m ON m.lot_id=l.id '
            'WHERE l.id = ANY(%s::text[]) GROUP BY l.id, l.quantity HAVING l.quantity<>coalesce(sum(m.quantity),0)',
            lot_ids,
        ),
        (
            'sim_lot_movement',
            'SELECT s.event_id FROM inventory.stock_movements s '
            'LEFT JOIN inventory.lot_movements m USING(event_id,line_no) '
            'WHERE s.event_id = ANY(%s::text[]) GROUP BY s.event_id, s.line_no, s.quantity HAVING s.quantity<>coalesce(sum(m.quantity),0)',
            gr_keys,
        ),
        (
            'sim_lot_identity',
            'SELECT m.event_id FROM inventory.lot_movements m '
            'JOIN inventory.lots l ON l.id=m.lot_id '
            'JOIN inventory.stock_movements s USING(event_id,line_no) '
            'WHERE m.event_id = ANY(%s::text[]) AND (l.warehouse_id<>s.warehouse_id OR l.product_id<>s.product_id '
            'OR sign(m.quantity)<>sign(s.quantity))',
            gr_keys,
        ),
        (
            'sim_causality',
            'SELECT e.id FROM simulation.events e '
            'JOIN simulation.events p ON p.id=e.cause_id '
            'WHERE e.id = ANY(%s::text[]) AND e.occurred_at<p.occurred_at',
            all_event_keys,
        ),
        (
            'sim_no_future_postings',
            'SELECT e.id FROM simulation.events e CROSS JOIN simulation.dataset d '
            'WHERE e.id = ANY(%s::text[]) AND e.occurred_at>d.processed_until',
            all_event_keys,
        ),
        (
            'sim_financial_event_journal',
            "SELECT e.id FROM simulation.events e LEFT JOIN accounting.journal_entries j ON j.id=e.id "
            "WHERE e.id = ANY(%s::text[]) AND e.kind='GOODS_RECEIPT' AND j.id IS NULL",
            gr_keys,
        ),
    ]
    for name, q, key_list in scoped_queries:
        bad = conn.execute(q + ' LIMIT 1', (key_list,)).fetchone()
        if bad is None:
            passed += 1
        else:
            failed.append(name)

    wids = [w for w, _ in affected_pairs]
    pids = [p for _, p in affected_pairs]
    bad_lot_pair = conn.execute(
        'WITH targets AS (SELECT DISTINCT unnest(%s::int[]) AS warehouse_id, unnest(%s::int[]) AS product_id) '
        'SELECT b.warehouse_id, b.product_id FROM targets t '
        'JOIN inventory.balances b USING(warehouse_id, product_id) '
        'LEFT JOIN inventory.lots l ON l.warehouse_id=b.warehouse_id AND l.product_id=b.product_id AND l.quantity>0 '
        'GROUP BY b.warehouse_id, b.product_id, b.quantity '
        'HAVING b.quantity<>coalesce(sum(l.quantity),0) LIMIT 1',
        (wids, pids),
    ).fetchone()
    if bad_lot_pair is None:
        passed += 1
    else:
        failed.append('global_affected_lot_stock')

    return passed, 15, failed


def simulate_decision_execution(
    decision_type: str,
    replenishment_rows: list[dict],
    *,
    scope_target: str = '',
    late_days: int = 0,
    horizon_days: int = 14,
    run_full_checks: bool = False,
    dsn: str = '',
    dbname: str = 'twin',
    decision_id: str | None = None,
    max_lines: int | None = None,
) -> dict:
    """Execute PO -> Goods Receipt -> FEFO Lot -> Double-Entry Journal in a rolled-back PG sandbox."""
    eligible = filter_decision_replenishment_rows(
        replenishment_rows, decision_type, scope_target=scope_target, max_lines=max_lines
    )
    if not eligible:
        raise ValueError('Không có dòng đề xuất nhập hàng (> 0) phù hợp với quyết định đã chọn.')

    _ensure_env_loaded()
    t0 = time.perf_counter()
    exec_uid = (decision_id or uuid4().hex[:10]).lower()
    exec_short = f'SIM{uuid4().hex[:8].upper()}'

    executed_lines: list[dict] = []
    batch_ids: set[str] = set()
    total_units = 0
    total_net = 0
    total_tax = 0
    total_gross = 0

    with psycopg.connect(dsn, dbname=dbname, autocommit=False, connect_timeout=5) as conn:
        try:
            ds_row = conn.execute('SELECT processed_until FROM simulation.dataset WHERE id=1').fetchone()
            if ds_row is None or ds_row[0] is None:
                raise ValueError('Không tìm thấy mốc processed_until trong bảng simulation.dataset.')
            processed_until = ds_row[0]
            day = processed_until.astimezone(TZ).date()
            t_gr = processed_until
            t_po = t_gr - timedelta(seconds=2)
            t_batch = t_gr - timedelta(seconds=3)

            stores = {_norm_txt(n): int(sid) for sid, n in conn.execute('SELECT id, name FROM master.stores').fetchall()}
            products = {
                _norm_txt(n): (int(pid), int(bc))
                for pid, n, bc in conn.execute('SELECT id, name, base_cost FROM master.products').fetchall()
            }
            policies = {
                int(pid): (int(pm), sh)
                for pid, pm, sh in conn.execute(
                    'SELECT product_id, purchase_multiple, shelf_life_days FROM master.product_policies'
                ).fetchall()
            }
            suppliers_by_name = {
                _norm_txt(n): (int(sid), int(td))
                for sid, n, td in conn.execute('SELECT id, name, terms_days FROM master.suppliers').fetchall()
            }
            supplier_terms = {int(sid): int(td) for sid, _, td in conn.execute('SELECT id, name, terms_days FROM master.suppliers').fetchall()}
            price_map = {
                int(pid): int(up)
                for pid, up in conn.execute(
                    'SELECT DISTINCT ON (product_id) product_id, unit_price '
                    'FROM reference.price_history ORDER BY product_id, valid_from DESC'
                ).fetchall()
            }

            before = _snapshot_pg_state(conn)

            for idx, row in enumerate(eligible, start=1):
                st_name = str(row.get('store') or '').strip()
                pr_name = str(row.get('product') or '').strip()
                st_id = stores.get(_norm_txt(st_name))
                pr_info = products.get(_norm_txt(pr_name))
                if st_id is None or pr_info is None:
                    continue
                pr_id, base_cost = pr_info
                mult, shelf_db = policies.get(pr_id, (1, row.get('shelf_life_days')))
                sup_name = str(row.get('supplier_name') or '').strip()
                if _norm_txt(sup_name) in suppliers_by_name:
                    sup_id, terms_days = suppliers_by_name[_norm_txt(sup_name)]
                else:
                    sup_id = 1 + (pr_id - 1) % max(1, len(supplier_terms))
                    terms_days = supplier_terms.get(sup_id, 14)

                sug = max(1, int(round(float(row.get('suggested_units') or 0))))
                qty = max(mult, int(math.ceil(sug / mult)) * mult)
                raw_cost = float(row.get('unit_cost') or 0)
                unit_cost = int(round(raw_cost)) if raw_cost > 0 else int(cost_on(pr_id, day) or base_cost)
                unit_cost = max(1, unit_cost)
                net = qty * unit_cost
                tax = money(Decimal(net) * DEFAULT_VAT_RATE)
                gross = net + tax

                lead_days = 2 + (sup_id % 4)
                expected_at = t_po + timedelta(days=lead_days)
                due_at = t_gr + timedelta(days=terms_days)

                batch_key = f'simexec:{exec_uid}:batch:{sup_id}:{st_id}'
                if batch_key not in batch_ids:
                    record(
                        conn, batch_key, t_batch, 'PURCHASE_BATCH', None,
                        {'store': st_id, 'supplier': sup_id, 'sandbox': True},
                    )
                    conn.execute(
                        'INSERT INTO procurement.purchase_batches VALUES(%s,%s,%s)',
                        (batch_key, sup_id, st_id),
                    )
                    batch_ids.add(batch_key)

                po_key = f'simexec:{exec_uid}:po:{idx}:{st_id}:{pr_id}'
                gr_key = f'simexec:{exec_uid}:gr:{idx}:{st_id}:{pr_id}'
                record(conn, po_key, t_po, 'PURCHASE_ORDER', batch_key, {'quantity': qty, 'sandbox': True})
                conn.execute(
                    'INSERT INTO procurement.purchase_orders VALUES(%s,%s,%s,%s,%s,%s,%s)',
                    (po_key, sup_id, st_id, pr_id, qty, unit_cost, expected_at),
                )
                conn.execute('INSERT INTO procurement.purchase_batch_lines VALUES(%s,%s)', (po_key, batch_key))

                record(conn, gr_key, t_gr, 'GOODS_RECEIPT', po_key, {'purchase': po_key, 'qty': qty, 'sandbox': True})
                conn.execute('INSERT INTO procurement.goods_receipts VALUES(%s,%s,%s)', (gr_key, po_key, qty))
                conn.execute(
                    'INSERT INTO procurement.supplier_invoices VALUES(%s,%s,%s,%s,%s)',
                    (gr_key, gross, due_at, net, tax),
                )
                move(conn, gr_key, 1, st_id, pr_id, qty, net)
                journal(conn, gr_key, [('STOCK', net, 0), ('INPUT_TAX', tax, 0), ('AP', 0, gross)])

                total_units += qty
                total_net += net
                total_tax += tax
                total_gross += gross

                unit_price = price_map.get(pr_id, int(round(unit_cost * 1.38)))
                executed_lines.append({
                    'store_id': st_id,
                    'store': st_name,
                    'product_id': pr_id,
                    'product': pr_name,
                    'supplier_id': sup_id,
                    'po_key': po_key,
                    'gr_key': gr_key,
                    'lot_id': f'{gr_key}:1',
                    'daily_units': float(row.get('daily_units') or 1.0),
                    'available': float(row.get('available') or 0.0),
                    'incoming': float(row.get('incoming') or 0.0),
                    'quantity': qty,
                    'purchase_multiple': mult,
                    'unit_cost': unit_cost,
                    'unit_price': unit_price,
                    'net_vnd': net,
                    'tax_vnd': tax,
                    'gross_vnd': gross,
                    'shelf_life_days': int(shelf_db or row.get('shelf_life_days') or 90),
                    'lead_days': lead_days,
                    'expires_on': (day + timedelta(days=int(shelf_db))).isoformat() if shelf_db else None,
                })

            if not executed_lines:
                raise ValueError('Không khớp được dòng cửa hàng/sản phẩm hợp lệ trong sổ cái PostgreSQL.')

            # Force deferred balanced_entry constraint trigger inside transaction prior to rollback
            conn.execute('SET CONSTRAINTS ALL IMMEDIATE')

            after = _snapshot_pg_state(conn)
            deltas = {k: after[k] - before[k] for k in before}
            po_keys = [ln['po_key'] for ln in executed_lines]
            gr_keys = [ln['gr_key'] for ln in executed_lines]
            lot_ids = [ln['lot_id'] for ln in executed_lines]
            all_event_keys = sorted(batch_ids) + po_keys + gr_keys

            sim_jl = conn.execute(
                'SELECT coalesce(sum(debit),0)::bigint, coalesce(sum(credit),0)::bigint '
                'FROM accounting.journal_lines WHERE event_id = ANY(%s::text[])',
                (gr_keys,),
            ).fetchone()
            sim_debit = int(sim_jl[0])
            sim_credit = int(sim_jl[1])

            if run_full_checks:
                res_map = validate_twin_ledger(conn, save=False)
                checks_passed = sum(1 for v in res_map.values() if v)
                checks_total = len(res_map)
                failed_checks = [k for k, v in res_map.items() if not v]
            else:
                affected_pairs = [(int(ln['store_id']), int(ln['product_id'])) for ln in executed_lines]
                checks_passed, checks_total, failed_checks = _run_scoped_ledger_checks(
                    conn, po_keys, gr_keys, lot_ids, all_event_keys,
                    total_gross, len(executed_lines) * 3, affected_pairs,
                )

            if failed_checks:
                raise ValueError(f'Kiểm tra toàn vẹn sổ cái thất bại: {", ".join(failed_checks)}')

            post_eval = evaluate_post_decision_impact(
                executed_lines, horizon_days=horizon_days, late_days=late_days
            )
            as_of_str = processed_until.astimezone(TZ).isoformat()
        finally:
            conn.rollback()

    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    n_lines = len(executed_lines)
    debit_eq_credit = (
        sim_debit == sim_credit == total_gross
        and deltas['balance_cache_net_vnd'] == 0
        and deltas['stock_balance_vnd'] == total_net
        and deltas['input_tax_balance_vnd'] == total_tax
        and deltas['ap_balance_vnd'] == -total_gross
        and deltas['inventory_units'] == total_units
        and deltas['inventory_value_vnd'] == total_net
    )
    deltas['journal_debit_posted_vnd'] = sim_debit
    deltas['journal_credit_posted_vnd'] = sim_credit

    return {
        'ok': True,
        'execution_id': exec_short,
        'execution_uid': exec_uid,
        'executed_po_keys': [ln['po_key'] for ln in executed_lines],
        'sandbox_rolled_back': True,
        'decision_type': decision_type,
        'scope_target': scope_target or 'Toàn chuỗi (10 CH)',
        'as_of': as_of_str,
        'timing_ms': elapsed_ms,
        'executed_summary': {
            'batch_count': len(batch_ids),
            'po_count': n_lines,
            'gr_count': n_lines,
            'lot_count': n_lines,
            'supplier_invoice_count': n_lines,
            'journal_entries_count': n_lines,
            'journal_lines_count': n_lines * 3,
            'total_units': total_units,
            'net_amount_vnd': total_net,
            'tax_amount_vnd': total_tax,
            'gross_amount_vnd': total_gross,
        },
        'ledger_reconciliation': {
            'before': before,
            'after_in_tx': after,
            'deltas': deltas,
            'debit_equals_credit': bool(debit_eq_credit),
            'balanced_trigger_verified': True,
            'checks_passed': int(checks_passed),
            'checks_total': int(checks_total),
            'failed_checks': failed_checks,
        },
        'post_decision_evaluation': post_eval,
        'sample_lines': [
            {
                'store': ln['store'],
                'product': ln['product'],
                'quantity': ln['quantity'],
                'lot_id': ln['lot_id'],
                'expires_on': ln['expires_on'],
                'gross_vnd': ln['gross_vnd'],
            }
            for ln in executed_lines[:10]
        ],
    }
