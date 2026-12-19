"""Hybrid BM25 + TF-IDF + FK-Graph Schema Retriever, Entity Value Linker, and Few-Shot Bank."""

from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from typing import Callable

import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

from .evaluator import BenchmarkExample
from .fk_graph import ForeignKeyGraph
from .glossary import BusinessGlossary, normalize_vi
from .schema_catalog import SchemaCatalog

# Slow un-materialized views backed by raw 31.9M-row journal_lines; penalize strongly in favor of dashboard_cache.
SLOW_VIEW_PENALTIES: dict[str, float] = {
    "analytics.retail_daily": -5.0,
    "analytics.profit_loss": -4.0,
    "analytics.liquidity": -4.0,
    "analytics.balance_sheet": -4.0,
    "analytics.cash_flow": -4.0,
    "sales.customer_loyalty": -4.0,
    "finance.receivables": -3.0,
}

# Rich Vietnamese semantic aliases per database table to bridge English table/column names.
TABLE_VI_KEYWORDS: dict[str, str] = {
    "dashboard_cache.daily_retail": "doanh thu thuan gia von loi nhuan gop bien loi nhuan cua hang kenh ban ngay thang quy nam pos online b2b",
    "dashboard_cache.daily_products": "doanh thu thuan gia von so luong ban rong san pham nganh hang danh muc mat hang ban chay",
    "dashboard_cache.daily_cash": "dong tien thu chi tien vao tien ra inflow outflow luu chuyen tien te",
    "dashboard_cache.daily_account_activity": "phat sinh no co tai khoan ke toan bien dong rong phi thanh toan fees loss baddebt tax sales",
    "accounting.balance_cache": "so du tai khoan hien tai thanh khoan tien mat bank cash clearing ar ap cong no can doi ke toan tai san nguon von",
    "accounting.accounts": "he thong tai khoan ke toan ma tai khoan asset liability equity revenue expense",
    "accounting.assets": "tai san co dinh nguyen gia thang khau hao",
    "accounting.asset_details": "chi tiet cau phan tai san co dinh gia tri phan bo allocated cost",
    "accounting.depreciation": "chi phi khau hao tai san co dinh",
    "accounting.fiscal_periods": "ky ke toan khoa so ngay chot ky",
    "master.stores": "danh sach cua hang chi nhanh dia diem ten cua hang store_id",
    "master.categories": "nganh hang danh muc san pham nhom hang loai hang",
    "master.products": "san pham mat hang gia goc tham chieu base_cost ten san pham",
    "master.product_policies": "han su dung shelf_life_days boi so dat hang thung don vi ban",
    "master.customers": "khach hang phan khuc segment business loyal retail",
    "master.customer_profiles": "ho so khach hang trang thai active inactive lan mua cuoi",
    "master.suppliers": "nha cung cap ncc ky han thanh toan terms_days",
    "procurement.supplier_directory": "danh muc nha cung cap nganh hang cung ung",
    "procurement.purchase_orders": "don mua hang po dat mua nha cung cap du kien giao",
    "procurement.goods_receipts": "phieu nhap kho nhan hang tu nha cung cap",
    "procurement.supplier_invoices": "hoa don nha cung cap cong no ncc",
    "inventory.warehouses": "kho hang ten kho ma kho",
    "inventory.balances": "ton kho ton kha dung dat giu reserved gia tri ton kho",
    "inventory.lots": "lo hang fefo han su dung can han sap het han expires_on",
    "inventory.adjustments": "dieu chinh kiem ke huy hang het han hao hut",
    "finance.expenses": "chi phi hoat dong cua hang mat bang dien nuoc luong bao ve van hanh rent utilities",
    "finance.payables": "cong no phai tra nha cung cap ap qua han due_at outstanding",
    "finance.refund_payables": "tien hoan tra cho khach cho thanh toan",
    "finance.expense_payables": "chi phi cho thanh toan con no",
    "finance.tax_settlements": "quyet toan thue thue dau vao khau tru nop ngan sach",
    "hr.employees": "nhan vien nhan su chuc danh vi tri thu ngan quan ly bao ve",
    "reference.price_history": "lich su gia ban gia von thay doi gia niem yet",
    "reference.tax_rules": "quy tac thue suat gtgt vat",
    "sales.orders": "don hang so don trang thai kenh phuong thuc thanh toan nhan vien ban hang",
    "sales.invoices": "hoa don ban hang doanh thu hoa don aov",
    "sales.invoice_items": "chi tiet dong hoa don san pham",
    "sales.returns": "tra hang don hoan hang tra lai restock",
    "sales.lost_demand": "thieu hang dut ke mat cau lost demand requested available",
    "simulation.events": "thoi gian ngay phat sinh giao dich occurred_at",
    "simulation.store_policy": "chinh sach dat hang lai muc ton muc tieu giam gia markdown",
}

ENTITY_VALUE_RULES: tuple[tuple[str, tuple[str, ...], str, tuple[str, ...]], ...] = (
    # Stores (master.stores)
    ("store_id = 1 ('Cửa hàng Q.1 — Bến Nghé')", ("q1", "q.1", "quan 1", "ben nghe"), "master.stores", ("dashboard_cache.daily_retail", "inventory.balances", "sales.orders")),
    ("store_id = 2 ('Cửa hàng Q.3 — Võ Thị Sáu')", ("q3", "q.3", "quan 3", "vo thi sau"), "master.stores", ("dashboard_cache.daily_retail",)),
    ("store_id = 3 ('Cửa hàng Q.5 — Chợ Lớn')", ("q5", "q.5", "quan 5", "cho lon"), "master.stores", ("dashboard_cache.daily_retail",)),
    ("store_id = 4 ('Cửa hàng Q.7 — Phú Mỹ Hưng')", ("q7", "q.7", "quan 7", "phu my hung"), "master.stores", ("dashboard_cache.daily_retail", "inventory.lots")),
    ("store_id = 5 ('Cửa hàng Bình Thạnh — Hàng Xanh')", ("binh thanh", "hang xanh"), "master.stores", ("dashboard_cache.daily_retail",)),
    ("store_id = 6 ('Cửa hàng Phú Nhuận — Phan Xích Long')", ("phu nhuan", "phan xich long"), "master.stores", ("dashboard_cache.daily_retail", "inventory.lots")),
    ("store_id = 7 ('Cửa hàng Tân Bình — Cộng Hòa')", ("tan binh", "cong hoa"), "master.stores", ("dashboard_cache.daily_retail", "sales.orders")),
    ("store_id = 8 ('Cửa hàng Gò Vấp — Quang Trung')", ("go vap", "quang trung"), "master.stores", ("dashboard_cache.daily_retail",)),
    ("store_id = 9 ('Cửa hàng TP. Thủ Đức — Thảo Điền')", ("thu duc", "thao dien"), "master.stores", ("dashboard_cache.daily_retail", "inventory.balances")),
    ("store_id = 10 ('Cửa hàng Q.10 — Ba Tháng Hai')", ("q10", "q.10", "quan 10", "ba thang hai"), "master.stores", ("dashboard_cache.daily_retail",)),
    # Categories (master.categories)
    ("category_id = 1 ('Lương thực & Ngũ cốc')", ("luong thuc", "ngu coc"), "master.categories", ("master.products", "dashboard_cache.daily_products")),
    ("category_id = 2 ('Thực phẩm khô & Đóng hộp')", ("thuc pham kho", "dong hop"), "master.categories", ("master.products", "dashboard_cache.daily_products")),
    ("category_id = 3 ('Đồ uống & Trà cà phê')", ("do uong", "tra ca phe"), "master.categories", ("master.products", "dashboard_cache.daily_products", "inventory.balances")),
    ("category_id = 4 ('Sữa & Sản phẩm từ sữa')", ("sua &", "san pham tu sua", "nhom sua", "nganh sua"), "master.categories", ("master.products", "dashboard_cache.daily_products")),
    ("category_id = 5 ('Gia vị & Nấu nướng')", ("gia vi", "nau nuong"), "master.categories", ("master.products", "dashboard_cache.daily_products")),
    ("category_id = 6 ('Bánh kẹo & Đồ ăn vặt')", ("banh keo", "an vat"), "master.categories", ("master.products", "dashboard_cache.daily_products")),
    # Channels (avoid false-matching liquidity phrases like "tiền tại quầy")
    ("channel = 'POS'", ("pos", "kenh tai quay", "ban tai quay"), "dashboard_cache.daily_retail", ("sales.orders",)),
    ("channel = 'ONLINE'", ("online", "truc tuyen", "kenh ol", "ban ol"), "dashboard_cache.daily_retail", ("sales.orders",)),
    ("channel = 'B2B'", ("b2b", "ban si"), "dashboard_cache.daily_retail", ("sales.orders",)),
    ("payment_method = 'EWALLET'", ("vi dien tu", "momo", "zalopay", "ewallet"), "sales.orders", ("sales.invoices",)),
    # Suppliers
    ("supplier_id = 1 ('Công ty Phân phối An Hòa')", ("an hoa",), "master.suppliers", ("procurement.purchase_orders",)),
    ("supplier_id = 2 ('Công ty Thực phẩm Minh Phúc')", ("minh phuc",), "master.suppliers", ("procurement.purchase_orders",)),
    ("supplier_id = 3 ('Công ty Thương mại Nam Khánh')", ("nam khanh",), "master.suppliers", ("procurement.purchase_orders",)),
    ("supplier_id = 4 ('Công ty Phân phối Bình An')", ("binh an",), "master.suppliers", ("procurement.purchase_orders",)),
    ("supplier_id = 5 ('Công ty Thực phẩm Gia Hưng')", ("gia hung",), "master.suppliers", ("procurement.purchase_orders",)),
    # Key products & statuses & codes
    ("product_id = 1 ('Gạo thơm ST25 túi 5 kg')", ("st25", "gao thom"), "master.products", ("reference.price_history", "dashboard_cache.daily_products")),
    ("product_id = 4 ('Sữa tươi tiệt trùng thùng 12 hộp 1 lít')", ("sua tuoi tiet trung",), "master.products", ("dashboard_cache.daily_products",)),
    ("finance.expenses.category IN ('RENT','UTILITIES','FULFILLMENT','SECURITY','SALARY')", ("mat bang", "rent", "utilities", "fulfillment", "security", "salary"), "finance.expenses", ("simulation.events", "master.stores")),
    ("sales.orders.status IN ('DELIVERED','CANCELLED','LOST')", ("cancelled", "delivered", "trang thai don", "da huy"), "sales.orders", ("simulation.events",)),
    ("inventory.adjustments.reason = 'Expired lot: unsellable'", ("dieu chinh huy", "hang het han khong ban duoc", "expired lot"), "inventory.adjustments", ("simulation.events", "master.products")),
    ("accounting.balance_cache.account_code IN ('CASH','BANK','CLEARING','AR','AP')", ("account_code", "thanh khoan", "phai thu", "phai tra"), "accounting.balance_cache", ("accounting.accounts",)),
)


def _tokenize_vi(text: str) -> list[str]:
    return [tok for tok in re.findall(r"[a-z0-9_]+", normalize_vi(text)) if len(tok) >= 1]


class _BM25Index:
    """Lightweight Okapi BM25 index without external package dependency."""

    def __init__(self, docs_tokens: list[list[str]], k1: float = 1.5, b: float = 0.75) -> None:
        self.docs_tokens = docs_tokens
        self.k1 = k1
        self.b = b
        self.n_docs = len(docs_tokens)
        self.doc_lens = [len(t) for t in docs_tokens]
        self.avg_dl = sum(self.doc_lens) / max(1, self.n_docs)
        self.tfs = [Counter(t) for t in docs_tokens]
        df: Counter[str] = Counter()
        for toks in docs_tokens:
            df.update(set(toks))
        self.idf: dict[str, float] = {
            tok: math.log(1.0 + (self.n_docs - freq + 0.5) / (freq + 0.5))
            for tok, freq in df.items()
        }

    def score_all(self, query_tokens: list[str]) -> np.ndarray:
        scores = np.zeros(self.n_docs, dtype=float)
        if not query_tokens or self.n_docs == 0:
            return scores
        for tok in query_tokens:
            idf = self.idf.get(tok)
            if idf is None:
                continue
            for idx, tf_map in enumerate(self.tfs):
                tf = tf_map.get(tok, 0)
                if tf == 0:
                    continue
                dl = self.doc_lens[idx]
                denom = tf + self.k1 * (1.0 - self.b + self.b * (dl / max(1.0, self.avg_dl)))
                scores[idx] += idf * (tf * (self.k1 + 1.0)) / max(1e-9, denom)
        return scores


class EntityValueLinker:
    """Link entity mentions & enums in questions to exact DB values and tables."""

    def link(
        self,
        question_vi: str,
        *,
        catalog: SchemaCatalog | None = None,
    ) -> tuple[list[str], list[str]]:
        q_norm = normalize_vi(question_vi)
        hints: list[str] = []
        boost_tables: list[str] = []
        seen_h: set[str] = set()
        seen_t: set[str] = set()

        # 1. Domain rules (only activated when the target retail tables exist in the active catalog)
        for literal_hint, triggers, primary_tbl, extra_tbls in ENTITY_VALUE_RULES:
            if catalog is not None and primary_tbl not in catalog.tables:
                continue
            matched = False
            for trig in triggers:
                if " " in trig:
                    if trig in q_norm:
                        matched = True
                        break
                else:
                    if re.search(rf"(?<![a-z0-9]){re.escape(trig)}(?![a-z0-9])", q_norm):
                        matched = True
                        break
            if matched:
                if literal_hint not in seen_h:
                    seen_h.add(literal_hint)
                    hints.append(literal_hint)
                for tbl in (primary_tbl, *extra_tbls):
                    if tbl not in seen_t and (catalog is None or tbl in catalog.tables):
                        seen_t.add(tbl)
                        boost_tables.append(tbl)

        # Short branch shorthand (e.g., "ch 1", "ch1", "cua hang 3")
        for m_ch in re.finditer(r"\b(?:ch|cua hang|chi nhanh)\s*(10|[1-9])\b", q_norm):
            sid = int(m_ch.group(1))
            hint = f"master.stores.id = {sid}"
            if hint not in seen_h:
                seen_h.add(hint)
                hints.append(hint)
            if "master.stores" not in seen_t and (catalog is None or "master.stores" in catalog.tables):
                seen_t.add("master.stores")
                boost_tables.append("master.stores")

        # Monetary unit normalization (tỷ / triệu -> exact integer VND) for Postgres retail queries
        if catalog is None or catalog.dialect == "postgres":
            for m_amt in re.finditer(r"\b(\d+(?:[.,]\d+)?)\s*(ty|trieu)\b", q_norm):
                raw_num = m_amt.group(1)
                unit = m_amt.group(2)
                if re.fullmatch(r"\d{1,3}(?:\.\d{3})+", raw_num):
                    val_f = float(raw_num.replace(".", ""))
                elif "," in raw_num and "." not in raw_num:
                    val_f = float(raw_num.replace(",", "."))
                else:
                    val_f = float(raw_num.replace(",", ""))
                mult = 1_000_000_000 if unit == "ty" else 1_000_000
                exact_int = int(round(val_f * mult))
                if exact_int > 0:
                    unit_lbl = "tỷ" if unit == "ty" else "triệu"
                    m_hint = f"Quy đổi tiền tệ: {raw_num} {unit_lbl} = {exact_int}"
                    if m_hint not in seen_h:
                        seen_h.add(m_hint)
                        hints.append(m_hint)

        # 2. Domain-agnostic exact + fuzzy cell-value linking over sampled text values (SQLite/MultiSpider/BIRD)
        if catalog is not None and catalog.dialect != "postgres":
            q_raw_lower = question_vi.lower()
            q_tokens = [t for t in re.findall(r"[a-z0-9]+", q_norm) if len(t) >= 3]
            q_stems = {t[:-1] if len(t) >= 4 and t.endswith("s") else t for t in q_tokens}
            for tbl_name, spec in catalog.tables.items():
                for col in spec.columns:
                    for sv in col.sample_values:
                        s_norm = normalize_vi(sv)
                        if len(s_norm) < 2 or s_norm.isdigit():
                            continue
                        exact_hit = bool(
                            re.search(rf"(?<![a-z0-9]){re.escape(s_norm)}(?![a-z0-9])", q_norm)
                            or (len(sv) >= 3 and sv.lower() in q_raw_lower)
                        )
                        fuzzy_hit = False
                        if not exact_hit and len(s_norm) >= 4 and " " not in s_norm:
                            s_stem = s_norm[:-1] if s_norm.endswith("s") else s_norm
                            if s_stem in q_stems:
                                fuzzy_hit = True
                            elif len(s_norm) >= 5:
                                for qt in q_tokens:
                                    if abs(len(qt) - len(s_norm)) <= 2 and SequenceMatcher(None, qt, s_norm).ratio() >= 0.86:
                                        fuzzy_hit = True
                                        break
                        if exact_hit or fuzzy_hit:
                            hint = f"{tbl_name}.{col.name} = '{sv}'"
                            if hint not in seen_h and len(hints) < 10:
                                seen_h.add(hint)
                                hints.append(hint)
                            if tbl_name not in seen_t:
                                seen_t.add(tbl_name)
                                boost_tables.append(tbl_name)
        return hints, boost_tables


@dataclass
class RetrievalResult:
    """Output of HybridSchemaRetriever for downstream prompt assembly and evaluation."""

    tables: list[str]
    table_scores: dict[str, float] = field(default_factory=dict)
    join_hints: str = ""
    glossary_matches: list[dict[str, object]] = field(default_factory=list)
    value_hints: list[str] = field(default_factory=list)


class HybridSchemaRetriever:
    """BM25 + TF-IDF cosine + FK graph + Business Glossary + Entity Value Linking retriever."""

    def __init__(
        self,
        catalog: SchemaCatalog,
        fk_graph: ForeignKeyGraph,
        glossary: BusinessGlossary,
        *,
        dense_embedder: Callable[[list[str]], np.ndarray] | None = None,
    ) -> None:
        self.catalog = catalog
        self.fk_graph = fk_graph
        self.glossary = glossary
        self.value_linker = EntityValueLinker()
        self.dense_embedder = dense_embedder

        self.table_names: list[str] = catalog.table_names()
        self.table_docs: list[str] = []
        for tbl in self.table_names:
            spec = catalog.tables[tbl]
            col_names = " ".join(spec.column_names())
            samples = " ".join(v for c in spec.columns for v in c.sample_values)
            vi_kw = TABLE_VI_KEYWORDS.get(tbl, "")
            raw_doc = f"{tbl} {tbl.replace('.', ' ')} {spec.short_name} {spec.description} {vi_kw} {col_names} {samples}"
            self.table_docs.append(normalize_vi(raw_doc))

        self._bm25 = _BM25Index([_tokenize_vi(d) for d in self.table_docs])
        self._word_vec = TfidfVectorizer(ngram_range=(1, 2), min_df=1)
        self._word_mat = self._word_vec.fit_transform(self.table_docs)
        self._char_vec = TfidfVectorizer(analyzer="char_wb", ngram_range=(3, 5), min_df=1)
        self._char_mat = self._char_vec.fit_transform(self.table_docs)
        self._dense_mat = (
            dense_embedder(self.table_docs) if dense_embedder is not None and self.table_docs else None
        )

    def retrieve(
        self,
        question_vi: str,
        *,
        top_k: int = 10,
        use_fk_graph: bool = True,
        use_glossary: bool = True,
        use_value_linking: bool = True,
        use_cost_routing: bool = True,
    ) -> RetrievalResult:
        """Select top-k tables and contextual join/glossary/value hints for a question."""
        if not self.table_names:
            return RetrievalResult(tables=[])

        q_norm = normalize_vi(question_vi)
        q_tokens = _tokenize_vi(q_norm)

        bm25_raw = self._bm25.score_all(q_tokens)
        bm25_norm = bm25_raw / max(1e-9, float(np.max(bm25_raw))) if np.max(bm25_raw) > 0 else bm25_raw

        w_sim = cosine_similarity(self._word_vec.transform([q_norm]), self._word_mat).ravel()
        c_sim = cosine_similarity(self._char_vec.transform([q_norm]), self._char_mat).ravel()
        scores = 0.45 * bm25_norm + 0.35 * w_sim + 0.20 * c_sim

        if self._dense_mat is not None and self.dense_embedder is not None:
            q_dense = self.dense_embedder([q_norm])
            d_sim = cosine_similarity(q_dense, self._dense_mat).ravel()
            scores = 0.70 * scores + 0.30 * d_sim

        score_map = {tbl: float(scores[i]) for i, tbl in enumerate(self.table_names)}

        glossary_hits: list[dict[str, object]] = []
        if use_glossary:
            glossary_hits = self.glossary.match_terms(question_vi, top_k=5)
            for rank_idx, hit in enumerate(glossary_hits):
                entry = hit["entry"]
                weight = max(0.25, 0.85 - 0.12 * rank_idx)
                for pos, tbl in enumerate(entry.tables):  # type: ignore[attr-defined]
                    if tbl in score_map:
                        score_map[tbl] += weight * (0.9 ** pos)

        value_hints: list[str] = []
        if use_value_linking:
            value_hints, boosted_tbls = self.value_linker.link(question_vi, catalog=self.catalog)
            for pos, tbl in enumerate(boosted_tbls):
                if tbl in score_map:
                    score_map[tbl] += max(0.18, 0.55 - 0.08 * pos)

        if use_cost_routing and self.catalog.dialect == "postgres":
            for slow_tbl, penalty in SLOW_VIEW_PENALTIES.items():
                if slow_tbl in score_map:
                    score_map[slow_tbl] += penalty

        ranked = sorted(score_map.items(), key=lambda kv: (-kv[1], kv[0]))
        seed_cap = max(3, top_k - 3) if use_fk_graph else top_k
        seeds = [tbl for tbl, _ in ranked[:seed_cap]]

        if use_fk_graph:
            skip_slow = (
                set(SLOW_VIEW_PENALTIES.keys())
                if (use_cost_routing and self.catalog.dialect == "postgres")
                else None
            )
            selected = self.fk_graph.expand_tables(
                seeds,
                max_hops=1,
                max_tables=top_k,
                force_event_time=True,
                skip_tables=skip_slow,
            )
            join_hints = self.fk_graph.format_join_hints(selected)
        else:
            selected = seeds[:top_k]
            join_hints = ""

        # Keep scores ordered by selected tables
        final_scores = {t: round(score_map.get(t, 0.0), 4) for t in selected}
        return RetrievalResult(
            tables=selected,
            table_scores=final_scores,
            join_hints=join_hints,
            glossary_matches=glossary_hits,
            value_hints=value_hints,
        )


def _canonicalize_retrieval_text(text: str) -> str:
    """Normalize Vietnamese date phrasings so 'tháng 10 năm 2026' matches 'tháng 10/2026'."""
    norm = normalize_vi(text)
    norm = re.sub(
        r"\bthang\s+0?(\d{1,2})\s+nam\s+(20\d{2})\b",
        lambda m: f"thang {int(m.group(1)):02d}/{m.group(2)}",
        norm,
    )
    norm = re.sub(
        r"\bthang\s+0?(\d{1,2})/(20\d{2})\b",
        lambda m: f"thang {int(m.group(1)):02d}/{m.group(2)}",
        norm,
    )
    norm = re.sub(
        r"\bt0?(\d{1,2})/(20\d{2})\b",
        lambda m: f"thang {int(m.group(1)):02d}/{m.group(2)}",
        norm,
    )
    norm = re.sub(
        r"\bquy\s+([1-4])\s+nam\s+(20\d{2})\b",
        lambda m: f"quy {m.group(1)}/{m.group(2)}",
        norm,
    )
    return norm


_FEW_SHOT_DIM_SIGNALS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("store", ("cua hang", "chi nhanh")),
    ("channel", ("kenh ban", "theo kenh", "tung kenh", "online", "pos", "b2b")),
    ("product", ("san pham", "mat hang", "sku")),
    ("category", ("nganh hang", "danh muc", "nhom hang")),
    ("supplier", ("nha cung cap", "ncc")),
    ("customer", ("khach hang", "khach vip")),
    ("expiry", ("het han", "can han", "sap het han", "lo hang")),
    ("inventory", ("ton kho", "kha dung", "dat giu")),
    ("returns", ("tra hang", "hoan tra", "don hoan")),
    ("expense", ("chi phi", "lai lo", "loi nhuan", "bien loi nhuan", "gia von")),
    ("monthly_trend", ("theo thang", "hang thang", "tung thang", "xu huong")),
)


_FEW_SHOT_STRUCT_SIGNALS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("top_n", ("top ", "cao nhat", "thap nhat", "lon nhat", "nho nhat", "it nhat", "nhieu nhat", "ban chay")),
    ("ranking", ("xep hang", "rank", "thu hang")),
    ("ratio_share", ("ty le", "ti le", "ty trong", "phan tram", "%")),
    ("comparison", ("so sanh", "chenh lech", "tang truong", "thang truoc")),
    ("avg_basket", ("trung binh", "binh quan", "gia tri don")),
)


def _extract_dim_signals(norm_text: str) -> set[str]:
    hits: set[str] = set()
    for tag, phrases in _FEW_SHOT_DIM_SIGNALS:
        if any(p in norm_text for p in phrases):
            hits.add(tag)
    return hits


def _extract_struct_signals(norm_text: str) -> set[str]:
    hits: set[str] = set()
    for tag, phrases in _FEW_SHOT_STRUCT_SIGNALS:
        if any(p in norm_text for p in phrases):
            hits.add(tag)
    return hits


class DynamicFewShotRetriever:
    """Retrieve diverse, semantically closest verified (question, gold_sql) examples from train split."""

    def __init__(self, train_examples: list[BenchmarkExample]) -> None:
        self.examples = [ex for ex in train_examples if ex.expected_action == "execute_sql" and ex.gold_sql]
        self.docs = [
            _canonicalize_retrieval_text(f"{ex.question_vi} {ex.intent} {ex.category}")
            for ex in self.examples
        ]
        self._doc_dims = [_extract_dim_signals(_canonicalize_retrieval_text(ex.question_vi)) for ex in self.examples]
        self._doc_structs = [_extract_struct_signals(_canonicalize_retrieval_text(ex.question_vi)) for ex in self.examples]
        self._doc_is_cte = [bool(re.search(r"^\s*with\b", ex.gold_sql or "", re.IGNORECASE)) for ex in self.examples]
        self._bm25 = _BM25Index([_tokenize_vi(d) for d in self.docs]) if self.docs else None
        self._vec = TfidfVectorizer(ngram_range=(1, 2), min_df=1) if self.docs else None
        self._mat = self._vec.fit_transform(self.docs) if (self._vec and self.docs) else None

    def retrieve(self, question_vi: str, *, top_k: int = 4) -> list[BenchmarkExample]:
        if not self.examples or self._bm25 is None or self._vec is None or self._mat is None:
            return []
        q_norm = _canonicalize_retrieval_text(question_vi)
        q_dims = _extract_dim_signals(q_norm)
        q_structs = _extract_struct_signals(q_norm)
        is_simple_q = not q_structs and len(q_dims) <= 1
        bm25_raw = self._bm25.score_all(_tokenize_vi(q_norm))
        bm25_norm = bm25_raw / max(1e-9, float(np.max(bm25_raw))) if np.max(bm25_raw) > 0 else bm25_raw
        tfidf_sim = cosine_similarity(self._vec.transform([q_norm]), self._mat).ravel()
        combined = 0.50 * bm25_norm + 0.50 * tfidf_sim

        for i, d_dims in enumerate(self._doc_dims):
            extra_dims = d_dims - q_dims
            if q_dims:
                shared = len(q_dims & d_dims)
                if shared:
                    combined[i] += 0.30 * (shared / len(q_dims))
                if extra_dims:
                    combined[i] -= 0.14 * len(extra_dims)
            elif extra_dims & {"store", "channel", "monthly_trend"}:
                combined[i] -= 0.14 * len(extra_dims & {"store", "channel", "monthly_trend"})
            if "monthly_trend" in d_dims and "monthly_trend" not in q_dims:
                combined[i] -= 0.15

            d_structs = self._doc_structs[i]
            if q_structs:
                shared_s = len(q_structs & d_structs)
                if shared_s:
                    combined[i] += 0.22 * (shared_s / len(q_structs))
            elif self._doc_is_cte[i] and is_simple_q:
                combined[i] -= 0.10

        ranked_idxs = np.argsort(-combined)
        limit = max(1, int(top_k))
        selected: list[BenchmarkExample] = []
        seen_families: set[str] = set()
        seen_idx: set[int] = set()
        # Pass 1: enforce query_family diversity so cloned templates never crowd out relevant families
        for idx in ranked_idxs:
            ii = int(idx)
            ex = self.examples[ii]
            fam = (ex.query_family or ex.question_id).strip().lower()
            if fam in seen_families:
                continue
            seen_families.add(fam)
            seen_idx.add(ii)
            selected.append(ex)
            if len(selected) >= limit:
                return selected
        # Pass 2: fill remaining slots only if train split has fewer distinct families than top_k
        for idx in ranked_idxs:
            ii = int(idx)
            if ii in seen_idx:
                continue
            selected.append(self.examples[ii])
            if len(selected) >= limit:
                break
        return selected
