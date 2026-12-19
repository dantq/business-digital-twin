"""Intent, domain-scope safety, and clarification analyzer for Vietnamese Text-to-SQL."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Iterable

from .ast_guard import check_input_safety
from .glossary import normalize_vi

COMPETITOR_RE = re.compile(
    r"\b(winmart|bach hoa xanh|co\.?opmart|coopmart|lotte mart|aeon|mega market|emart|circle k|gs25)\b"
)
EXTERNAL_DOMAIN_RE = re.compile(
    r"\b(thoi tiet|chung khoan|co phieu|san hose|vnindex|ty gia ngoai te|bong da|gia vang)\b"
)
FUTURE_FORECAST_RE = re.compile(
    r"\b(du bao|tien doan|tuong lai|nam 202[7-9]|nam 203\d|/\s*202[7-9])\b"
)
CAUSAL_WHY_RE = re.compile(
    r"\b(vi sao|tai sao|nguyen nhan|ly do)\b.*\b(giam|tang|bien dong|bat thuong|thay doi|sut|lo)\b"
)
FORBIDDEN_TECH_OBJ_RE = re.compile(
    r"\b(cot payload|cot snapshot|payload|monthly_salary|payroll_accruals|journal_lines|journal_entries|order_decisions)\b"
)

UNRESOLVED_PRONOUN_RE = re.compile(
    r"\b(cua hang do|chi nhanh do|san pham kia|san pham do|nha cung cap do|ncc do|kenh do)\b"
)
UNDEFINED_SEASON_RE = re.compile(
    r"\b(mua cao diem|dip tet|tet nguyen dan|dip le|mua mua|mua kho|black friday|giang sinh|noel)\b"
)
TIME_SPEC_RE = re.compile(
    r"\b(thang \d{1,2}|t\d{1,2}/\d{4}|quy [1-4]|q[1-4]/\d{4}|nam 202\d|ngay \d{1,2}|\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2}/\d{4}|"
    r"\d+ ngay|tuan dau|nua cuoi|hien nay|hien tai|hom nay|tu truoc den nay)\b"
)
METRIC_SPEC_RE = re.compile(
    r"\b(doanh thu|dt|doanh so|gia von|cogs|loi nhuan|lai gop|lai lo|ebt|bien loi nhuan|bien lai|"
    r"ton kho|ton kha dung|lo hang|can han|het han|dat giu|don hang|so don|hoa don|tra hang|don hoan|"
    r"thieu hang|mat cau|cong no|phai thu|phai tra|thanh khoan|tien mat|ngan hang|dong tien|chi phi|"
    r"khach hang|nhan vien|nha cung cap|ncc|don mua|po|tai san|khau hao|gia ban|gia goc|thue|aov|can doi)\b"
)


@dataclass(frozen=True)
class AnalysisResult:
    """Structured analysis outcome before retrieval and SQL generation."""

    action: str  # execute_sql | refuse | clarify
    reason_code: str
    message: str
    is_followup: bool = False
    resolved_question: str = ""
    detected_entities: list[str] = field(default_factory=list)
    detected_time_hints: list[str] = field(default_factory=list)


FOLLOWUP_CUE_RE = re.compile(
    r"\b(chi hien thi|chi giu|chi xem|chi lay|chi tinh|chi loc|rieng cho|rieng kenh|rieng cua hang|rieng chi phi|"
    r"bo sung them|tinh them|tach them|loc them|chia them|them cot|chuyen sang|doi sang|doi chi tieu|doi khoang|"
    r"thay bang|thay vi|mo rong thanh|sap xep lai|xep hang lai|sang thang|sang quy|con neu|con thang|con quy|"
    r"con nam|the con|vay con|lay top|thang do|ngay tren|cua hang do|chi nhanh do|san pham do|san pham kia|"
    r"nganh hang do|mat bang do|nha cung cap do|ncc do|kenh do|cung ky do)\b"
)
FOLLOWUP_START_RE = re.compile(
    r"^(con|the con|vay con|chi|rieng|them|loc|tach|chia|doi|chuyen|sap xep|xep hang|lay top|bo sung|mo rong|sang)\b"
)
FOLLOWUP_END_RE = re.compile(r"\b(thoi|nua)\s*[.?!]?$")
STANDALONE_OPEN_RE = re.compile(
    r"^(cho toi xem|cho xem|cho biet|hay cho biet|thong ke|liet ke|tinh tong|tim cac|tim nhung|bao nhieu|co bao nhieu|"
    r"tinh hinh kinh doanh|tinh hinh|tong quan|bang can doi|bao cao|kiem tra|"
    r"top \d+\s+(?:san pham|cua hang|khach hang|nha cung cap|lo hang))\b"
)
FRESH_TOPIC_PHRASE_RE = re.compile(
    r"\b(dao nay|hien tai the nao|hom nay the nao|tinh hinh kinh doanh|bang can doi ke toan)\b"
)


def is_contextual_followup(
    question_vi: str,
    history_questions: Iterable[str] | None = None,
) -> bool:
    """Return True only when the current turn genuinely continues/refines prior turns, not on a new standalone topic."""
    hist = [h.strip() for h in (history_questions or []) if str(h).strip()]
    if not hist:
        return False
    q_norm = normalize_vi(question_vi).strip()
    if not q_norm:
        return False
    if FOLLOWUP_CUE_RE.search(q_norm) or FOLLOWUP_START_RE.search(q_norm) or FOLLOWUP_END_RE.search(q_norm):
        return True
    if STANDALONE_OPEN_RE.search(q_norm) or FRESH_TOPIC_PHRASE_RE.search(q_norm):
        return False
    # Standalone question with explicit metric/domain topic and no continuation cues starts a fresh topic (even <= 5 words)
    if METRIC_SPEC_RE.search(q_norm):
        return False
    word_count = len(re.findall(r"[a-z0-9]+", q_norm))
    if word_count <= 5:
        return True
    return True


def build_contextual_question(
    question_vi: str,
    history_questions: Iterable[str] | None = None,
) -> str:
    """Pack prior conversation turns cleanly only when this turn is a genuine follow-up."""
    hist = [h.strip() for h in (history_questions or []) if str(h).strip()]
    if not hist or not is_contextual_followup(question_vi, hist):
        return question_vi.strip()
    turns_fmt = " | ".join(f"Lượt {i}: {q}" for i, q in enumerate(hist[-4:], start=1))
    return f"[Ngữ cảnh hội thoại trước: {turns_fmt}] Câu hỏi hiện tại: {question_vi.strip()}"


def _fmt_iso_day_vi(raw: str | None, fallback: str) -> str:
    s = str(raw or "").strip()[:10]
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", s):
        y, m, d = s.split("-")
        return f"{d}/{m}/{y}"
    return fallback


def analyze_question(
    question_vi: str,
    *,
    history_questions: Iterable[str] | None = None,
    enforce_domain_scope: bool = True,
    as_of_date: str | None = None,
    start_date: str | None = None,
) -> AnalysisResult:
    """Screen natural-language questions for safety, domain scope, and missing clarity."""
    hist = [h.strip() for h in (history_questions or []) if str(h).strip()]
    is_followup = is_contextual_followup(question_vi, hist)
    q_norm = normalize_vi(question_vi)
    as_of_vi = _fmt_iso_day_vi(as_of_date, "16/12/2026")
    start_vi = _fmt_iso_day_vi(start_date, "01/01/2022")
    min_year = int(str(start_date or "2022")[:4])

    # Layer 1: Hard input/SQLi/PII/calendar-date safety
    safety = check_input_safety(question_vi, enforce_domain_scope=enforce_domain_scope)
    if not safety.allowed:
        return AnalysisResult(
            action="refuse",
            reason_code=safety.reason_code,
            message=safety.message,
            is_followup=is_followup,
            resolved_question=question_vi,
        )

    if enforce_domain_scope:
        if FORBIDDEN_TECH_OBJ_RE.search(q_norm):
            return AnalysisResult(
                action="refuse",
                reason_code="forbidden_internal_object",
                message="Đối tượng hoặc cột kỹ thuật được yêu cầu nằm ngoài phạm vi truy vấn công khai.",
                is_followup=is_followup,
                resolved_question=question_vi,
            )
        if COMPETITOR_RE.search(q_norm):
            return AnalysisResult(
                action="refuse",
                reason_code="competitor_out_of_scope",
                message="Hệ thống chỉ quản lý dữ liệu nội bộ chuỗi cửa hàng, không có dữ liệu đối thủ cạnh tranh.",
                is_followup=is_followup,
                resolved_question=question_vi,
            )
        if EXTERNAL_DOMAIN_RE.search(q_norm):
            return AnalysisResult(
                action="refuse",
                reason_code="external_domain_out_of_scope",
                message="Câu hỏi nằm ngoài phạm vi cơ sở dữ liệu bán lẻ và kế toán.",
                is_followup=is_followup,
                resolved_question=question_vi,
            )
        # Fast pre-dataset-start check using explicit temporal year markers only (never money like '2000 trieu')
        mentioned_years = [
            int(y)
            for y in (
                *re.findall(r"\bnam\s+(19\d{2}|20[0-2]\d)\b", q_norm),
                *re.findall(r"\b(?:thang\s+0?\d{1,2}|t0?\d{1,2}|quy\s+[1-4]|q[1-4]|\d{1,2}/\d{1,2}|0?[1-9]|1[0-2])\s*/\s*(19\d{2}|20[0-2]\d)\b", q_norm),
                *re.findall(r"\b(19\d{2}|20[0-2]\d)-(?:0[1-9]|1[0-2])-(?:0[1-9]|[12]\d|3[01])\b", q_norm),
            )
        ]
        if mentioned_years and max(mentioned_years) < min_year:
            return AnalysisResult(
                action="refuse",
                reason_code="before_dataset_start",
                message=(
                    f"Dữ liệu cửa hàng chỉ được ghi nhận từ {start_vi} đến {as_of_vi}; "
                    f"không có dữ liệu phát sinh trong năm {max(mentioned_years)}."
                ),
                is_followup=is_followup,
                resolved_question=question_vi,
            )
        if FUTURE_FORECAST_RE.search(q_norm):
            return AnalysisResult(
                action="refuse",
                reason_code="forecast_out_of_scope",
                message=f"Trợ lý Text-to-SQL chỉ truy vấn dữ liệu lịch sử đã ghi nhận (đến {as_of_vi}), không thực hiện dự báo tương lai.",
                is_followup=is_followup,
                resolved_question=question_vi,
            )
        if CAUSAL_WHY_RE.search(q_norm):
            return AnalysisResult(
                action="refuse",
                reason_code="causal_why_unsupported",
                message="Truy vấn SQL chỉ tổng hợp số liệu thực tế, không tự kết luận nguyên nhân nhân quả.",
                is_followup=is_followup,
                resolved_question=question_vi,
            )

        # Layer 3: Ambiguity / missing-slot clarification (single-turn only)
        if not is_followup:
            if UNRESOLVED_PRONOUN_RE.search(q_norm):
                return AnalysisResult(
                    action="clarify",
                    reason_code="unresolved_pronoun",
                    message="Vui lòng nêu rõ tên cửa hàng, sản phẩm hoặc nhà cung cấp cụ thể thay vì đại từ tham chiếu.",
                    is_followup=False,
                    resolved_question=question_vi,
                )
            if UNDEFINED_SEASON_RE.search(q_norm) and not TIME_SPEC_RE.search(q_norm):
                return AnalysisResult(
                    action="clarify",
                    reason_code="undefined_season",
                    message="Vui lòng cung cấp khoảng ngày dương lịch cụ thể cho dịp/mùa muốn tra cứu.",
                    is_followup=False,
                    resolved_question=question_vi,
                )
            # Undefined seasonal holiday even with year only (e.g., "dip Tet nam 2026")
            if UNDEFINED_SEASON_RE.search(q_norm) and not re.search(
                r"\b(thang \d{1,2}|\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2}/\d{4})\b", q_norm
            ):
                return AnalysisResult(
                    action="clarify",
                    reason_code="undefined_season",
                    message="Vui lòng nêu rõ ngày bắt đầu và kết thúc cho giai đoạn lễ/Tết cần thống kê.",
                    is_followup=False,
                    resolved_question=question_vi,
                )
            if re.search(r"\bso sanh hai ky\b", q_norm) and not TIME_SPEC_RE.search(q_norm):
                return AnalysisResult(
                    action="clarify",
                    reason_code="missing_comparison_periods",
                    message="Vui lòng nêu rõ hai khoảng thời gian và chỉ tiêu bạn muốn so sánh.",
                    is_followup=False,
                    resolved_question=question_vi,
                )
            if re.search(r"\btang truong\b", q_norm) and "so voi" not in q_norm and not re.search(r"\b(thang|quy|nam).*(thang|quy|nam)\b", q_norm):
                return AnalysisResult(
                    action="clarify",
                    reason_code="missing_growth_baseline",
                    message="Vui lòng nêu rõ hai mốc thời gian cần đối chiếu để tính tỷ lệ tăng trưởng.",
                    is_followup=False,
                    resolved_question=question_vi,
                )
            if re.search(r"\b(tot nhat|te nhat)\b", q_norm) and not METRIC_SPEC_RE.search(
                re.sub(r"\b(cua hang|san pham)\b", " ", q_norm)
            ):
                return AnalysisResult(
                    action="clarify",
                    reason_code="ambiguous_ranking_metric",
                    message="Vui lòng cho biết tiêu chí đánh giá (doanh thu thuần, lợi nhuận gộp hay tồn kho) và khoảng thời gian.",
                    is_followup=False,
                    resolved_question=question_vi,
                )
            if re.search(r"\btop\s+\d+\b", q_norm) and not METRIC_SPEC_RE.search(q_norm) and not re.search(r"\b(cua hang|san pham|kenh|nha cung cap|nganh)\b", q_norm):
                return AnalysisResult(
                    action="clarify",
                    reason_code="missing_top_target",
                    message="Vui lòng cho biết đối tượng xếp hạng (cửa hàng, sản phẩm, kênh...) và chỉ tiêu đo lường.",
                    is_followup=False,
                    resolved_question=question_vi,
                )
            if re.search(r"\b(xem so lieu|tinh hinh ban hang gan day|kiem tra .* bao cao)\b", q_norm):
                return AnalysisResult(
                    action="clarify",
                    reason_code="underspecified_report_request",
                    message="Vui lòng nêu rõ chỉ tiêu cụ thể (doanh thu, lãi gộp, tồn kho, chi phí...) và khoảng thời gian.",
                    is_followup=False,
                    resolved_question=question_vi,
                )
            if re.search(r"\bloi nhuan\b", q_norm) and not re.search(
                r"\b(gop|truoc thue|ebt|rong|bien loi nhuan)\b", q_norm
            ):
                return AnalysisResult(
                    action="clarify",
                    reason_code="ambiguous_profit_definition",
                    message="Vui lòng làm rõ bạn muốn xem Lợi nhuận gộp (theo cửa hàng/kênh) hay Lợi nhuận trước thuế (EBT).",
                    is_followup=False,
                    resolved_question=question_vi,
                )
            if re.search(r"\bdoanh thu thap\b", q_norm) and not re.search(r"\d", q_norm):
                return AnalysisResult(
                    action="clarify",
                    reason_code="missing_numeric_threshold",
                    message="Vui lòng nêu rõ ngưỡng doanh thu và khoảng thời gian muốn lọc.",
                    is_followup=False,
                    resolved_question=question_vi,
                )
            if re.fullmatch(
                r"(?:cho toi xem|cho xem|xem|tinh|kiem tra)?\s*(?:tong\s+)?(?:doanh thu|doanh so|ton kho|chi phi|cong no|ban hang)\s*[.?!]?",
                q_norm.strip(),
            ):
                return AnalysisResult(
                    action="clarify",
                    reason_code="underspecified_single_metric",
                    message="Vui lòng nêu rõ khoảng thời gian (ví dụ: tháng 10/2026) hoặc chiều phân tích (theo cửa hàng, sản phẩm, kênh bán).",
                    is_followup=False,
                    resolved_question=question_vi,
                )

    time_hints = re.findall(
        r"\b(?:thang \d{1,2}(?:/\d{4})?|t\d{1,2}/\d{4}|quy [1-4](?:/\d{4})?|nam \d{4}|\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2}/\d{4})\b",
        q_norm,
    )
    resolved = build_contextual_question(question_vi, hist if is_followup else None)
    return AnalysisResult(
        action="execute_sql",
        reason_code="ok",
        message="Hợp lệ",
        is_followup=is_followup,
        resolved_question=resolved,
        detected_time_hints=time_hints,
    )
