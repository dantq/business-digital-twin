"""Difficulty-aware query complexity router for adaptive Text-to-SQL inference."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from .glossary import normalize_vi

_SET_OP_OR_NEGATION_PATTERNS: tuple[tuple[str, str], ...] = (
    ("negation_clause", r"\b(?:nhung khong|ma khong|ngoai tru|khong bao gom|chua tung|khong co|chua co|khong thuoc|khong phai)\b"),
    ("set_intersection_or_union", r"\b(?:ca hai|dong thoi|vua .+ vua|hoac la|hoac)\b"),
    ("universal_exclusion", r"\b(?:tat ca .+ tru|moi .+ tru|khong duoc)\b"),
)

_NESTED_COMPARISON_PATTERNS: tuple[tuple[str, str], ...] = (
    ("compare_vs_avg", r"\b(?:lon hon|nho hon|cao hon|thap hon|nhieu hon|it hon|vuot qua|tren|duoi)\s+(?:muc\s+|do\s+)?(?:trung binh|tb)\b"),
    ("compare_vs_all", r"\b(?:lon hon|nho hon|cao hon|thap hon)\s+(?:tat ca|moi|bat ky)\b"),
    ("ordinal_or_ranking", r"\b(?:thu hai|lon thu|cao thu|thap thu|nho thu|dung thu|nhieu thu|it thu)\b"),
    ("nested_extremum", r"\b(?:nhieu nhat|it nhat|cao nhat|thap nhat|lon nhat|nho nhat|som nhat|muon nhat)\b.*\b(?:va|nhung|cung nhu|trong so|cua nhung)\b"),
    ("having_threshold", r"\b(?:it nhat|toi thieu|nhieu hon|hon|tu)\s+\d+\b"),
)


@dataclass(frozen=True)
class QueryComplexity:
    """Adaptive routing decision derived from Vietnamese question structure and schema span."""

    level: str  # simple | complex
    word_count: int
    cues: list[str] = field(default_factory=list)
    use_decomposed_plan: bool = False
    self_consistency_k: int = 1
    escalate_model: bool = False


def estimate_query_complexity(
    question_vi: str,
    linked_tables: list[str] | None = None,
    *,
    complex_k: int = 3,
    extra_complex_k: int = 5,
    long_word_threshold: int = 15,
) -> QueryComplexity:
    """Classify a Vietnamese question into fast-path (`simple`) vs deep-reasoning (`complex`).

    Thresholds are empirically calibrated from the 1,000-question MultiSpider-VI audit,
    where short queries (<= 14 words) achieved 81.6% EX while >= 15 words and set-op/nested
    queries accounted for the majority of semantic failures.
    """
    words = [w for w in re.split(r"\s+", (question_vi or "").strip()) if w]
    word_count = len(words)
    q_norm = normalize_vi(question_vi)
    cues: list[str] = []

    has_set_or_neg = False
    for name, pat in _SET_OP_OR_NEGATION_PATTERNS:
        if re.search(pat, q_norm):
            cues.append(name)
            has_set_or_neg = True

    has_nested = False
    for name, pat in _NESTED_COMPARISON_PATTERNS:
        if re.search(pat, q_norm):
            cues.append(name)
            has_nested = True

    if word_count >= long_word_threshold:
        cues.append(f"long_question_{word_count}w")

    n_tables = len(linked_tables or [])
    if n_tables >= 7:
        cues.append(f"wide_schema_{n_tables}t")

    if not cues:
        return QueryComplexity(
            level="simple",
            word_count=word_count,
            cues=[],
            use_decomposed_plan=False,
            self_consistency_k=1,
            escalate_model=False,
        )

    is_extra = (has_set_or_neg and has_nested) or (
        (has_set_or_neg or has_nested) and word_count >= 21
    )
    k_val = max(1, extra_complex_k if is_extra else complex_k)
    return QueryComplexity(
        level="complex",
        word_count=word_count,
        cues=cues,
        use_decomposed_plan=True,
        self_consistency_k=k_val,
        escalate_model=True,
    )
