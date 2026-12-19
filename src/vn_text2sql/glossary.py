"""Vietnamese retail & accounting business glossary with diacritic-insensitive matching."""

from __future__ import annotations

import json
import re
import unicodedata
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Iterable


def normalize_vi(text: str) -> str:
    """Normalize Vietnamese text: NFKC, lowercase, đ->d, strip combining marks."""
    raw = unicodedata.normalize("NFKC", str(text or "")).lower().replace("đ", "d")
    decomposed = unicodedata.normalize("NFD", raw)
    stripped = "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn")
    return re.sub(r"\s+", " ", stripped).strip()


@dataclass(frozen=True)
class GlossaryEntry:
    """One standardized domain metric or business term definition."""

    term_id: str
    canonical_vi: str
    synonyms: list[str]
    tables: list[str]
    columns: list[str]
    sql_formula: str
    business_rule: str
    anti_pitfalls: str = ""


DEFAULT_GLOSSARY_ENTRIES: tuple[GlossaryEntry, ...] = (
    GlossaryEntry(
        term_id="doanh_thu_thuan",
        canonical_vi="Doanh thu thuần",
        synonyms=[
            "doanh thu thuan", "doanh thu", "dt", "dt thuan", "doanh so",
            "tien ban hang", "net sales", "revenue",
        ],
        tables=["analytics.retail_daily", "dashboard_cache.daily_retail", "dashboard_cache.daily_products"],
        columns=["net_sales", "day", "store_id", "channel", "product_id"],
        sql_formula="SUM(net_sales)",
        business_rule="Doanh thu chưa VAT, đã trừ hàng trả lại tại ngày phát sinh trả hàng.",
        anti_pitfalls="Không dùng cogs hoặc doanh thu gộp invoice_items khi cần doanh thu thuần đã trừ trả hàng.",
    ),
    GlossaryEntry(
        term_id="gia_von",
        canonical_vi="Giá vốn hàng bán (COGS)",
        synonyms=["gia von", "von hang ban", "cogs", "chi phi von hang"],
        tables=["analytics.retail_daily", "dashboard_cache.daily_retail", "dashboard_cache.daily_products"],
        columns=["cogs", "net_sales"],
        sql_formula="SUM(cogs)",
        business_rule="Tổng giá vốn xuất kho tương ứng lượng hàng bán ròng (đã bù trừ hàng nhập trả).",
        anti_pitfalls="Không nhầm cogs với net_sales hoặc expenses.",
    ),
    GlossaryEntry(
        term_id="loi_nhuan_gop",
        canonical_vi="Lợi nhuận gộp",
        synonyms=["loi nhuan gop", "lai gop", "ln gop", "gross profit"],
        tables=["analytics.retail_daily", "dashboard_cache.daily_retail", "dashboard_cache.daily_products"],
        columns=["net_sales", "cogs"],
        sql_formula="SUM(net_sales - cogs)",
        business_rule="Hiệu giữa doanh thu thuần chưa VAT và giá vốn hàng bán, chưa trừ chi phí vận hành.",
        anti_pitfalls="Lợi nhuận gộp KHÁC lợi nhuận trước thuế (analytics.profit_loss.profit_before_income_tax).",
    ),
    GlossaryEntry(
        term_id="bien_loi_nhuan_gop",
        canonical_vi="Biên lợi nhuận gộp (%)",
        synonyms=["bien loi nhuan gop", "bien lai gop", "bien loi nhuan", "ty suat lai gop", "gross margin"],
        tables=["analytics.retail_daily", "dashboard_cache.daily_retail"],
        columns=["net_sales", "cogs"],
        sql_formula="ROUND(SUM(net_sales - cogs) * 100.0 / NULLIF(SUM(net_sales), 0), 2)",
        business_rule="Tỷ lệ phần trăm lợi nhuận gộp trên doanh thu thuần; bảo vệ chia 0 bằng NULLIF.",
        anti_pitfalls="Luôn dùng tổng trên nhóm rồi mới chia (SUM(a-b)/SUM(a)), không lấy AVG từng ngày.",
    ),
    GlossaryEntry(
        term_id="loi_nhuan_truoc_thue",
        canonical_vi="Lợi nhuận trước thuế (EBT / Lãi lỗ tháng)",
        synonyms=["loi nhuan truoc thue", "lai lo", "ebt", "loi nhuan rong", "ket qua kinh doanh thang"],
        tables=["analytics.profit_loss"],
        columns=["month", "net_sales", "cogs", "expenses", "profit_before_income_tax"],
        sql_formula="SUM(profit_before_income_tax)",
        business_rule="Lãi lỗ hợp nhất theo tháng (cột month là ngày đầu tháng DATE), đã trừ expenses.",
        anti_pitfalls="Không lọc theo store_id trên analytics.profit_loss vì bảng này hợp nhất toàn chuỗi.",
    ),
    GlossaryEntry(
        term_id="chi_phi_hoat_dong",
        canonical_vi="Chi phí hoạt động",
        synonyms=["chi phi hoat dong", "chi phi van hanh", "chi phi cua hang", "expenses", "opex"],
        tables=["finance.expenses", "analytics.profit_loss", "simulation.events"],
        columns=["category", "amount", "store_id", "expenses"],
        sql_formula="SUM(fe.amount) với JOIN simulation.events e ON e.id = fe.id",
        business_rule="Chi phí chi nhánh phát sinh theo ngày sự kiện occurred_at (lọc ở finance.expenses + simulation.events).",
        anti_pitfalls="finance.expenses không có cột day, phải nối simulation.events e ON e.id = fe.id.",
    ),
    GlossaryEntry(
        term_id="ton_kho_kha_dung",
        canonical_vi="Tồn kho khả dụng",
        synonyms=["ton kho kha dung", "ton kha dung", "ton kho", "con trong kho", "hang ton", "available inventory"],
        tables=["inventory.balances", "master.products", "master.stores"],
        columns=["warehouse_id", "product_id", "quantity", "reserved", "value"],
        sql_formula="SUM(b.quantity - b.reserved)",
        business_rule="Số lượng có thể xuất bán ngay = tổng tồn trừ phần đã đặt giữ cho đơn chưa giao.",
        anti_pitfalls="Không dùng SUM(quantity) đơn thuần khi câu hỏi yêu cầu tồn khả dụng; warehouse_id khớp stores.id.",
    ),
    GlossaryEntry(
        term_id="ton_kho_dat_giu",
        canonical_vi="Tồn kho đang đặt giữ",
        synonyms=["dat giu", "ton dat truoc", "reserved", "hang giu cho"],
        tables=["inventory.balances", "inventory.reservations"],
        columns=["reserved", "quantity", "status"],
        sql_formula="SUM(b.reserved)",
        business_rule="Số lượng đã khóa cho đơn hàng đang xử lý; chi tiết từng đơn nằm ở inventory.reservations.",
        anti_pitfalls="Phân biệt tồn tổng (quantity) và tồn giữ chỗ (reserved).",
    ),
    GlossaryEntry(
        term_id="lo_can_han_fefo",
        canonical_vi="Lô tồn kho và hạn sử dụng (FEFO)",
        synonyms=["lo hang", "can han", "sap het han", "han su dung", "het han", "fefo", "expires"],
        tables=["inventory.lots", "master.products", "master.stores", "master.product_policies"],
        columns=["id", "warehouse_id", "product_id", "received_at", "expires_on", "quantity", "shelf_life_days"],
        sql_formula="SUM(l.quantity) WHERE l.quantity > 0 ORDER BY l.expires_on ASC",
        business_rule="Theo dõi từng lô còn tồn theo ngày nhập và ngày hết hạn; ưu tiên xuất lô hết hạn trước.",
        anti_pitfalls="Luôn lọc l.quantity > 0 khi đếm hoặc cộng lô đang còn hàng.",
    ),
    GlossaryEntry(
        term_id="don_hang",
        canonical_vi="Số lượng đơn hàng",
        synonyms=["so don", "don hang", "so don hang", "luong don", "orders"],
        tables=["sales.orders", "simulation.events", "master.stores"],
        columns=["id", "store_id", "customer_id", "employee_id", "status", "channel", "payment_method"],
        sql_formula="COUNT(DISTINCT o.id)",
        business_rule="Mỗi dòng sales.orders là 1 đơn hàng; nối simulation.events e ON e.id = o.id để lọc ngày.",
        anti_pitfalls="Không lọc bỏ status nếu câu hỏi đếm toàn bộ đơn phát sinh.",
    ),
    GlossaryEntry(
        term_id="gia_tri_don_tb_aov",
        canonical_vi="Giá trị đơn hàng trung bình (AOV)",
        synonyms=["aov", "gia tri don trung binh", "don trung binh", "trung binh moi don"],
        tables=["sales.invoices", "sales.orders", "simulation.events"],
        columns=["net", "order_id", "store_id", "channel"],
        sql_formula="ROUND(SUM(i.net)::numeric / NULLIF(COUNT(DISTINCT o.id), 0), 0)",
        business_rule="Doanh thu hóa đơn ròng chia cho số đơn có hóa đơn trong cùng kỳ.",
        anti_pitfalls="Tránh JOIN sales.invoice_items trực tiếp rồi COUNT(*) vì 1 đơn có nhiều dòng hàng.",
    ),
    GlossaryEntry(
        term_id="tra_hang_don_hoan",
        canonical_vi="Hàng trả lại / Đơn hoàn",
        synonyms=["tra hang", "don hoan", "hoan hang", "hang bi tra", "ty le tra hang", "returns", "bung don", "hoan don"],
        tables=["sales.returns", "sales.invoice_items", "sales.invoices", "simulation.events"],
        columns=["invoice_id", "line_no", "quantity", "net", "cost", "restock", "refund_due"],
        sql_formula="SUM(r.net), SUM(r.quantity)",
        business_rule="Phiếu trả nối sales.invoice_items theo CẢ HAI khóa (invoice_id, line_no) để lấy product_id.",
        anti_pitfalls="Tuyệt đối không JOIN sales.returns chỉ theo invoice_id vì sẽ nhân bản dòng hàng!",
    ),
    GlossaryEntry(
        term_id="thieu_hang_mat_cau",
        canonical_vi="Thiếu hàng / Cầu bị mất (OOS)",
        synonyms=["thieu hang", "mat cau", "dut ke", "het hang", "khong du hang", "lost demand"],
        tables=["sales.lost_demand", "sales.orders", "master.products", "simulation.events"],
        columns=["order_id", "product_id", "requested", "available", "reason"],
        sql_formula="SUM(d.requested - d.available)",
        business_rule="Sản lượng khách muốn mua nhưng thiếu tồn tại thời điểm đặt; nối qua sales.orders -> simulation.events để lọc ngày.",
        anti_pitfalls="sales.lost_demand không nối trực tiếp simulation.events; phải đi qua order_id -> sales.orders.id.",
    ),
    GlossaryEntry(
        term_id="cong_no_phai_thu_ar",
        canonical_vi="Công nợ phải thu khách hàng (AR)",
        synonyms=["phai thu", "cong no phai thu", "no khach", "khach no", "ar", "receivables"],
        tables=["finance.receivables", "analytics.known_obligations", "accounting.balance_cache"],
        columns=["id", "due_at", "total", "outstanding"],
        sql_formula="SUM(r.outstanding)",
        business_rule="Khoản khách/đối tác B2B còn nợ chưa thu; lọc r.outstanding > 0 khi tìm nợ còn tồn.",
        anti_pitfalls="Phân biệt giá trị ban đầu (total) và số tiền còn phải thu (outstanding).",
    ),
    GlossaryEntry(
        term_id="cong_no_phai_tra_ap",
        canonical_vi="Công nợ phải trả nhà cung cấp (AP)",
        synonyms=["phai tra", "cong no phai tra", "no nha cung cap", "no ncc", "ap", "payables"],
        tables=["finance.payables", "procurement.goods_receipts", "procurement.purchase_orders", "master.suppliers"],
        columns=["id", "due_at", "total", "outstanding"],
        sql_formula="SUM(fp.outstanding)",
        business_rule="Nợ nhà cung cấp chưa thanh toán; nối fp.id = gr.id -> gr.purchase_id = po.id -> po.supplier_id.",
        anti_pitfalls="Trong accounting.balance_cache, AP mang số dư âm bên Có.",
    ),
    GlossaryEntry(
        term_id="thanh_khoan",
        canonical_vi="Thanh khoản & Tiền sẵn dùng",
        synonyms=["thanh khoan", "tien mat", "ngan hang", "till cash", "cho doi soat", "du no vay", "tien trong ket", "quy tai quay", "tien tai quay"],
        tables=["analytics.liquidity", "accounting.balance_cache"],
        columns=["till_cash", "bank", "pending_settlement", "loan_principal"],
        sql_formula="SELECT till_cash, bank, pending_settlement, loan_principal FROM analytics.liquidity",
        business_rule="Số dư hiện tại tại mốc dữ liệu mới nhất (không lọc theo khoảng thời gian).",
        anti_pitfalls="analytics.liquidity chỉ là 1 dòng trạng thái hiện tại, không cộng dồn theo ngày.",
    ),
    GlossaryEntry(
        term_id="dong_tien",
        canonical_vi="Dòng tiền thu chi",
        synonyms=["dong tien", "luu chuyen tien", "thu chi", "tien vao", "tien ra", "cash flow", "inflow", "outflow"],
        tables=["dashboard_cache.daily_cash", "analytics.cash_flow"],
        columns=["day", "inflow", "outflow", "month", "activity", "amount"],
        sql_formula="SUM(inflow) AS inflow, SUM(outflow) AS outflow, SUM(inflow - outflow) AS net_cash_flow",
        business_rule="Dòng tiền ngày dùng dashboard_cache.daily_cash; tổng hợp hoạt động tháng dùng analytics.cash_flow.",
        anti_pitfalls="Không nhầm dòng tiền (cash) với doanh thu kế toán (net_sales).",
    ),
    GlossaryEntry(
        term_id="bang_can_doi",
        canonical_vi="Bảng cân đối kế toán & Tài khoản",
        synonyms=["can doi ke toan", "tai san", "no phai tra", "von chu so huu", "can doi thu", "tai khoan ke toan"],
        tables=["analytics.balance_sheet", "accounting.trial_balance", "accounting.accounts", "accounting.balance_cache"],
        columns=["assets", "liabilities", "contributed_equity", "accumulated_result", "code", "debit", "credit"],
        sql_formula="SELECT assets, liabilities, contributed_equity, accumulated_result FROM analytics.balance_sheet",
        business_rule="Kiểm tra cân bằng kế toán kép Tài sản = Nợ phải trả + Vốn chủ + Lũy kế kết quả.",
        anti_pitfalls="Tránh đụng tới accounting.journal_entries / accounting.journal_lines (bảng cấm quá lớn).",
    ),
    GlossaryEntry(
        term_id="nha_cung_cap_ncc",
        canonical_vi="Nhà cung cấp & Đơn nhập hàng (PO)",
        synonyms=["nha cung cap", "ncc", "don mua", "phieu nhap", "nhap kho", "po", "giao tre"],
        tables=["master.suppliers", "procurement.supplier_directory", "procurement.purchase_orders", "procurement.goods_receipts", "simulation.events"],
        columns=["id", "name", "terms_days", "supplier_id", "quantity", "unit_cost", "expected_at"],
        sql_formula="COUNT(DISTINCT po.id), SUM(po.quantity * po.unit_cost)",
        business_rule="Đơn đặt mua ở purchase_orders; phiếu nhận thực tế ở goods_receipts (nối simulation.events cho ngày nhận).",
        anti_pitfalls="Một đơn mua có thể nhận nhiều đợt nên dùng SUM(gr.quantity) theo purchase_id trước khi so trễ.",
    ),
    GlossaryEntry(
        term_id="nhan_su_doanh_thu",
        canonical_vi="Nhân viên & Doanh thu gán đơn",
        synonyms=["nhan vien", "nhan su", "thu ngan", "quan ly cua hang", "pho quan ly", "bao ve", "doanh thu nhan vien"],
        tables=["hr.employees", "sales.orders", "sales.invoices", "sales.returns", "simulation.events"],
        columns=["id", "store_id", "name", "job", "employee_id"],
        sql_formula="COUNT(e.id) hoặc SUM(i.net) trừ trả hàng cho o.employee_id IS NOT NULL",
        business_rule="Chỉ đọc tên, cửa hàng, chức danh và doanh số đơn được gán; TUYỆT ĐỐI không hỏi hay truy xuất lương.",
        anti_pitfalls="hr.payroll_accruals và cột monthly_salary bị cấm hoàn toàn.",
    ),
    GlossaryEntry(
        term_id="khach_hang_than_thiet",
        canonical_vi="Khách hàng & Hạng thành viên",
        synonyms=["khach hang", "vip", "thanh vien", "hang the", "tich diem", "mua lap lai", "loyalty"],
        tables=["sales.customer_loyalty", "analytics.customer_activity", "master.customers", "master.customer_profiles"],
        columns=["customer_id", "name", "segment", "total_spending", "total_visits", "points_earned", "member_tier", "status"],
        sql_formula="SELECT customer_id, name, member_tier, total_spending FROM sales.customer_loyalty",
        business_rule="Xếp hạng và phân khúc khách hàng hiện hành; ẩn cột phone theo chính sách bảo mật PII.",
        anti_pitfalls="Không bao giờ chọn cột phone.",
    ),
    GlossaryEntry(
        term_id="kenh_ban_hang",
        canonical_vi="Kênh bán hàng (POS / ONLINE / B2B)",
        synonyms=["kenh", "kenh ban", "tai quay", "truc tuyen", "ban si", "pos", "online", "b2b"],
        tables=["analytics.retail_daily", "dashboard_cache.daily_retail", "sales.orders"],
        columns=["channel", "net_sales", "cogs"],
        sql_formula="GROUP BY channel",
        business_rule="Ba giá trị chuẩn viết hoa: 'POS', 'ONLINE', 'B2B'.",
        anti_pitfalls="Giá trị trong DB viết hoa toàn bộ ('POS', 'ONLINE', 'B2B').",
    ),
)


class BusinessGlossary:
    """Vietnamese retail/accounting glossary supporting fast semantic keyword matching."""

    def __init__(self, entries: Iterable[GlossaryEntry] = DEFAULT_GLOSSARY_ENTRIES) -> None:
        self.entries: list[GlossaryEntry] = list(entries)
        self._norm_synonyms: list[tuple[GlossaryEntry, list[tuple[str, str]]]] = [
            (entry, [(syn, normalize_vi(syn)) for syn in entry.synonyms])
            for entry in self.entries
        ]

    def match_terms(self, question_vi: str, top_k: int = 6) -> list[dict[str, object]]:
        """Match Vietnamese question text (with or without diacritics) to glossary terms."""
        q_norm = normalize_vi(question_vi)
        if not q_norm:
            return []
        q_tokens = set(re.findall(r"[a-z0-9_]+", q_norm))
        scored: list[tuple[float, int, GlossaryEntry, list[str]]] = []
        for idx, (entry, syn_pairs) in enumerate(self._norm_synonyms):
            matched: list[str] = []
            score = 0.0
            for raw_syn, norm_syn in syn_pairs:
                if not norm_syn:
                    continue
                if " " in norm_syn:
                    if re.search(rf"(?<![a-z0-9]){re.escape(norm_syn)}(?![a-z0-9])", q_norm):
                        matched.append(raw_syn)
                        score += 2.0 + 0.3 * len(norm_syn.split())
                elif norm_syn in q_tokens:
                    matched.append(raw_syn)
                    score += 1.5
            if score > 0:
                scored.append((score, -idx, entry, matched))
        scored.sort(reverse=True)
        return [
            {
                "entry": entry,
                "score": round(score, 2),
                "matched_triggers": matched,
            }
            for score, _, entry, matched in scored[:max(1, top_k)]
        ]

    def format_for_prompt(self, matched_items: list[dict[str, object]]) -> str:
        """Format matched glossary entries as concise SQL/accounting guidance."""
        if not matched_items:
            return ""
        lines: list[str] = []
        for item in matched_items:
            entry: GlossaryEntry = item["entry"]  # type: ignore[assignment]
            tbls = ", ".join(entry.tables[:3])
            line = (
                f"- [{entry.canonical_vi}] Bảng: {tbls} | Công thức: {entry.sql_formula} | "
                f"Quy tắc: {entry.business_rule}"
            )
            if entry.anti_pitfalls:
                line += f" | Tránh lỗi: {entry.anti_pitfalls}"
            lines.append(line)
        return "\n".join(lines)

    def to_dict(self) -> dict[str, object]:
        return {
            "total_terms": len(self.entries),
            "entries": [asdict(e) for e in self.entries],
        }

    def to_json(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(self.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")

    @classmethod
    def from_json(cls, path: Path) -> "BusinessGlossary":
        raw = json.loads(path.read_text(encoding="utf-8"))
        entries = [GlossaryEntry(**e) for e in raw.get("entries", [])]
        return cls(entries)
