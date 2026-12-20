"""Layer 2 Knowledge Retriever: Verified Business Concepts, Column Anti-Pitfalls, and Temporal Rules.

Every concept, column pitfall, and temporal rule carries an explicit `source` and `verified` flag.
Unverified concepts are never injected into retrieval outputs.
"""

from __future__ import annotations

import re
from typing import Iterable

import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

from ..glossary import BusinessGlossary, normalize_vi
from ..schema_catalog import SchemaCatalog
from .contracts import BusinessConceptV2, ColumnPitfallHint, TemporalRuleV2

# Verified column-level anti-pitfall hints grounded strictly in schema_catalog.json and val.json error taxonomy.
VERIFIED_COLUMN_PITFALLS: tuple[ColumnPitfallHint, ...] = (
    ColumnPitfallHint(
        hint_id="returns_net_no_double_mul",
        tables=["sales.returns"],
        columns=["net", "quantity"],
        trigger_keywords=["tra hang", "hoan hang", "gia tri tra", "tien tra hang", "tra lai"],
        rule_vi="Trong `sales.returns`, cột `net` ĐÃ LÀ thành tiền trả hàng sau giảm giá — dùng `SUM(r.net)`, KHÔNG nhân `r.quantity * r.net`.",
        wrong_pattern="SUM(r.quantity * r.net)",
        correct_pattern="SUM(r.net)",
    ),
    ColumnPitfallHint(
        hint_id="daily_products_sold_units_vs_units",
        tables=["dashboard_cache.daily_products"],
        columns=["sold_units", "units"],
        trigger_keywords=["so luong ban", "san pham ban", "ban chay", "luong ban", "don vi ban"],
        rule_vi="Trong `dashboard_cache.daily_products`, dùng `sold_units` cho số lượng bán ròng (đã trừ hàng trả), không nhầm với `units`.",
        wrong_pattern="SUM(dp.units)",
        correct_pattern="SUM(dp.sold_units)",
    ),
    ColumnPitfallHint(
        hint_id="daily_retail_vs_daily_products",
        tables=["dashboard_cache.daily_products", "dashboard_cache.daily_retail"],
        columns=["product_id", "store_id", "channel"],
        trigger_keywords=["san pham", "mat hang", "nganh hang", "danh muc", "nhom hang"],
        rule_vi="Phân tích doanh thu/giá vốn theo sản phẩm hoặc ngành hàng PHẢI dùng `dashboard_cache.daily_products` (có `product_id`), KHÔNG tìm `product_id` trên `dashboard_cache.daily_retail`.",
        wrong_pattern="daily_retail.product_id",
        correct_pattern="dashboard_cache.daily_products.product_id",
    ),
    ColumnPitfallHint(
        hint_id="daily_cash_already_daily_grain",
        tables=["dashboard_cache.daily_cash"],
        columns=["day", "inflow", "outflow"],
        trigger_keywords=["dong tien", "thu chi", "inflow", "outflow", "tien vao", "tien ra"],
        rule_vi="`dashboard_cache.daily_cash` có đúng 1 dòng cho mỗi `day`; khi truy vấn chi tiết theo từng ngày chọn trực tiếp `day, inflow, outflow`, chỉ `SUM` khi tổng hợp theo tháng/quý/năm.",
        wrong_pattern="SELECT day, SUM(inflow) FROM dashboard_cache.daily_cash GROUP BY day",
        correct_pattern="SELECT day, inflow, outflow FROM dashboard_cache.daily_cash",
    ),
    ColumnPitfallHint(
        hint_id="stores_vs_warehouses_name",
        tables=["master.stores", "inventory.warehouses"],
        columns=["store_id", "warehouse_id", "name"],
        trigger_keywords=["cua hang", "chi nhanh", "ten cua hang"],
        rule_vi="Khi câu hỏi yêu cầu tên cửa hàng/chi nhánh, nối tới `master.stores` (`s.name`), không thay thế bằng `inventory.warehouses` trừ khi hỏi rõ về kho.",
        wrong_pattern="JOIN inventory.warehouses w ON w.id = ...",
        correct_pattern="JOIN master.stores s ON s.id = ...",
    ),
    ColumnPitfallHint(
        hint_id="supplier_invoices_multihop_to_suppliers",
        tables=["procurement.supplier_invoices", "procurement.goods_receipts", "procurement.purchase_orders", "master.suppliers"],
        columns=["id", "purchase_id", "supplier_id"],
        trigger_keywords=["hoa don nha cung cap", "hoa don ncc", "cong no ncc", "nha cung cap"],
        rule_vi="`procurement.supplier_invoices` KHÔNG có cột `supplier_id`; phải nối qua `supplier_invoices.id = goods_receipts.id`, `goods_receipts.purchase_id = purchase_orders.id`, `purchase_orders.supplier_id = master.suppliers.id`.",
        wrong_pattern="si.supplier_id",
        correct_pattern="supplier_invoices si JOIN goods_receipts gr ON gr.id=si.id JOIN purchase_orders po ON po.id=gr.purchase_id JOIN master.suppliers s ON s.id=po.supplier_id",
    ),
    ColumnPitfallHint(
        hint_id="assets_vs_asset_components_no_extra_join",
        tables=["accounting.assets", "accounting.asset_components"],
        columns=["id", "cost", "store_id"],
        trigger_keywords=["tai san co dinh", "nguyen gia", "danh sach tai san"],
        rule_vi="Khi tổng hợp nguyên giá/số lượng tài sản cố định, truy vấn trực tiếp `accounting.assets`; KHÔNG tự JOIN `accounting.asset_components` (quan hệ 1-nhiều gây nhân bản dòng) trừ khi hỏi chi tiết cấu phần.",
        wrong_pattern="FROM accounting.assets a JOIN accounting.asset_components ac",
        correct_pattern="FROM accounting.assets a",
    ),
    ColumnPitfallHint(
        hint_id="inventory_balances_available_reserved",
        tables=["inventory.balances"],
        columns=["quantity", "reserved", "value"],
        trigger_keywords=["ton kho", "ton kha dung", "dat giu", "gia tri ton"],
        rule_vi="Trong `inventory.balances`, tồn khả dụng là `quantity - reserved`; khi hỏi chi tiết tồn kho theo kho/sản phẩm, giữ đầy đủ `quantity, reserved, value` theo yêu cầu.",
        wrong_pattern="SUM(quantity) AS available_qty",
        correct_pattern="SUM(quantity - reserved) AS available_qty",
    ),
    ColumnPitfallHint(
        hint_id="balance_cache_include_account_code",
        tables=["accounting.balance_cache"],
        columns=["account_code", "balance"],
        trigger_keywords=["so du tai khoan", "tai khoan cash", "tai khoan bank", "balance_cache"],
        rule_vi="Khi tra cứu số dư từ `accounting.balance_cache`, chiếu cả `account_code, balance` (đặc biệt khi lọc theo mã tài khoản cụ thể như `'CASH'`, `'BANK'`).",
        wrong_pattern="SELECT balance FROM accounting.balance_cache WHERE account_code = 'CASH'",
        correct_pattern="SELECT account_code, balance FROM accounting.balance_cache WHERE account_code = 'CASH'",
    ),
)

VERIFIED_TEMPORAL_RULES: tuple[TemporalRuleV2, ...] = (
    TemporalRuleV2(
        rule_id="pg_date_trunc_for_period_grouping",
        trigger_keywords=["theo thang", "tung thang", "theo quy", "tung quy", "theo tuan", "tung tuan", "hang thang"],
        rule_vi="Gộp theo tuần/tháng/quý trên PostgreSQL dùng `DATE_TRUNC('month'|'week'|'quarter', col)::date`, KHÔNG dùng `EXTRACT(MONTH/WEEK ...)`.",
        sql_convention="DATE_TRUNC('month', day)::date",
    ),
    TemporalRuleV2(
        rule_id="pg_half_open_date_bounds",
        trigger_keywords=["thang ", "quy ", "nam 202", "q1/", "q2/", "q3/", "q4/", "t1/", "t10/", "t11/", "t12/"],
        rule_vi="Lọc khoảng tháng/quý/năm ưu tiên khoảng nửa mở `>= 'YYYY-MM-01' AND < 'YYYY-MM-01'` (Quý 1: 01-01..04-01, Quý 2: 04-01..07-01, Quý 3: 07-01..10-01, Quý 4: 10-01..năm sau-01-01).",
        sql_convention="day >= '2026-07-01' AND day < '2026-10-01'",
    ),
    TemporalRuleV2(
        rule_id="event_time_join_simulation_events",
        trigger_keywords=["don hang", "hoa don", "tra hang", "thieu hang", "nhap kho", "dieu chinh", "chi phi", "don mua"],
        rule_vi="Các bảng chứng từ (`sales.orders`, `sales.invoices`, `sales.returns`, `sales.lost_demand`, `finance.expenses`, `procurement.goods_receipts`, `inventory.adjustments`) không có cột ngày — phải JOIN `simulation.events e ON e.id = t.id` và lọc theo `e.occurred_at`.",
        sql_convention="JOIN simulation.events e ON e.id = o.id WHERE e.occurred_at >= ...",
    ),
)


class BusinessRetrieverV2:
    """Retrieves verified business concepts, column pitfalls, and temporal rules via lexical + TF-IDF cosine."""

    def __init__(
        self,
        glossary: BusinessGlossary,
        catalog: SchemaCatalog | None = None,
        *,
        extra_concepts: Iterable[BusinessConceptV2] = (),
        column_pitfalls: Iterable[ColumnPitfallHint] = VERIFIED_COLUMN_PITFALLS,
        temporal_rules: Iterable[TemporalRuleV2] = VERIFIED_TEMPORAL_RULES,
    ) -> None:
        self.glossary = glossary
        self.catalog = catalog
        allowed_tables = set(catalog.tables.keys()) if catalog is not None else None

        # Convert all v1 verified glossary entries into BusinessConceptV2
        concepts: list[BusinessConceptV2] = []
        for entry in glossary.entries:
            tables = [t for t in entry.tables if allowed_tables is None or t in allowed_tables]
            concepts.append(
                BusinessConceptV2(
                    concept_id=entry.term_id,
                    name=entry.canonical_vi,
                    synonyms=list(entry.synonyms),
                    definition=entry.business_rule,
                    formula=entry.sql_formula,
                    anti_pitfalls=entry.anti_pitfalls,
                    required_tables=tables,
                    required_columns=list(entry.columns),
                    source="vn_text2sql_v1_business_glossary",
                    verified=True,
                )
            )
        for c in extra_concepts:
            if c.verified:
                concepts.append(c)

        self.concepts: list[BusinessConceptV2] = [c for c in concepts if c.verified]
        self.column_pitfalls: list[ColumnPitfallHint] = [
            p
            for p in column_pitfalls
            if p.verified and (allowed_tables is None or any(t in allowed_tables for t in p.tables))
        ]
        self.temporal_rules: list[TemporalRuleV2] = [r for r in temporal_rules if r.verified]

        # Build TF-IDF index over verified business concepts for semantic/lexical scoring
        self._concept_docs = [
            normalize_vi(
                f"{c.name} {' '.join(c.synonyms)} {c.definition} {' '.join(c.required_tables)} {' '.join(c.required_columns)}"
            )
            for c in self.concepts
        ]
        self._vec = TfidfVectorizer(ngram_range=(1, 2), min_df=1)
        self._mat = self._vec.fit_transform(self._concept_docs) if self._concept_docs else None

    def retrieve_concepts(self, question_vi: str, *, top_k: int = 5) -> list[BusinessConceptV2]:
        """Return top-k verified business concepts matching the question."""
        if not self.concepts or top_k <= 0:
            return []
        q_norm = normalize_vi(question_vi)
        if not q_norm:
            return []

        # Combine exact/synonym match score from v1 BusinessGlossary + TF-IDF cosine over definitions
        v1_hits = {h["entry"].term_id: float(h["score"]) for h in self.glossary.match_terms(question_vi, top_k=len(self.concepts))}  # type: ignore[attr-defined]
        cos_scores = (
            cosine_similarity(self._vec.transform([q_norm]), self._mat).ravel()
            if self._mat is not None
            else np.zeros(len(self.concepts))
        )

        scored: list[tuple[float, BusinessConceptV2]] = []
        for idx, concept in enumerate(self.concepts):
            if not concept.verified:
                continue
            syn_score = v1_hits.get(concept.concept_id, 0.0)
            if syn_score == 0.0:
                # Check synonym hits for any extra verified concepts not in v1 glossary
                for syn in concept.synonyms:
                    sn = normalize_vi(syn)
                    if sn and re.search(rf"(?<![a-z0-9]){re.escape(sn)}(?![a-z0-9])", q_norm):
                        syn_score = max(syn_score, 1.0 + 0.05 * len(sn))
            sem_score = float(cos_scores[idx])
            total = syn_score + (0.85 * sem_score if sem_score >= 0.14 else 0.0)
            if total >= 0.25:
                scored.append((total, concept.model_copy(update={"relevance_score": round(total, 4)})))

        scored.sort(key=lambda pair: (-pair[0], pair[1].concept_id))
        return [c for _, c in scored[:top_k]]

    def retrieve_column_pitfalls(
        self,
        question_vi: str,
        candidate_tables: Iterable[str],
        *,
        top_k: int = 6,
    ) -> list[ColumnPitfallHint]:
        """Return verified column-level anti-pitfall hints relevant to the question and candidate tables."""
        if top_k <= 0:
            return []
        q_norm = normalize_vi(question_vi)
        tbl_set = set(candidate_tables)
        hits: list[tuple[int, ColumnPitfallHint]] = []
        for hint in self.column_pitfalls:
            if not hint.verified:
                continue
            tbl_overlap = sum(1 for t in hint.tables if t in tbl_set)
            kw_hits = sum(1 for kw in hint.trigger_keywords if normalize_vi(kw) in q_norm)
            if kw_hits > 0 or (tbl_overlap > 0 and tbl_overlap == len(hint.tables)):
                priority = kw_hits * 3 + tbl_overlap
                hits.append((priority, hint))
        hits.sort(key=lambda pair: (-pair[0], pair[1].hint_id))
        return [h for _, h in hits[:top_k]]

    def retrieve_temporal_rules(
        self,
        question_vi: str,
        candidate_tables: Iterable[str],
    ) -> list[TemporalRuleV2]:
        """Return verified PostgreSQL temporal conventions triggered by the question."""
        q_norm = normalize_vi(question_vi)
        tbl_set = set(candidate_tables)
        out: list[TemporalRuleV2] = []
        for rule in self.temporal_rules:
            if not rule.verified:
                continue
            kw_hit = any(normalize_vi(kw) in q_norm for kw in rule.trigger_keywords)
            if rule.rule_id == "event_time_join_simulation_events":
                if kw_hit or "simulation.events" in tbl_set:
                    out.append(rule)
            elif kw_hit:
                out.append(rule)
        return out
