"""Structured prompt builder for ablation configs B0..B5 and SQL self-correction."""

from __future__ import annotations

import json
from dataclasses import dataclass

from .evaluator import BenchmarkExample
from .glossary import BusinessGlossary
from .retriever import RetrievalResult
from .schema_catalog import SchemaCatalog


@dataclass(frozen=True)
class PromptSpec:
    """Flags controlling which knowledge context enters the LLM prompt."""

    use_schema_retrieval: bool = True
    use_fk_graph: bool = True
    use_glossary: bool = True
    use_value_linking: bool = True
    use_few_shots: bool = True
    use_annotations: bool = True


class PromptBuilder:
    """Build deterministic chat messages for B0-B5 generation and B5 SQL repair."""

    def __init__(self, catalog: SchemaCatalog, glossary: BusinessGlossary) -> None:
        self.catalog = catalog
        self.glossary = glossary

    def build_generation_messages(
        self,
        question_vi: str,
        *,
        spec: PromptSpec,
        retrieval: RetrievalResult | None = None,
        few_shots: list[BenchmarkExample] | None = None,
        evidence: str = "",
    ) -> list[dict[str, str]]:
        dialect_label = "PostgreSQL" if self.catalog.dialect == "postgres" else "SQLite"
        if spec.use_schema_retrieval and retrieval is not None:
            selected_tables = retrieval.tables
        else:
            selected_tables = self.catalog.table_names()

        schema_block = self.catalog.format_for_prompt(
            selected_tables,
            include_types=False,
            include_annotations=spec.use_annotations,
            include_samples=spec.use_value_linking,
        )

        system_parts = [
            f"Bạn là chuyên gia Text-to-SQL viết đúng một câu lệnh {dialect_label} SELECT chỉ đọc dữ liệu.",
            'Luôn trả về JSON hợp lệ dạng {"sql": "SELECT ..."}. Không giải thích dài, không viết nhiều câu lệnh, không dùng SELECT *.',
        ]
        if self.catalog.as_of:
            system_parts.append(
                f"Ngày chốt dữ liệu tham chiếu: {self.catalog.as_of[:10]} (múi giờ Asia/Ho_Chi_Minh +07)."
            )
        system_parts.extend(
            [
                "Chỉ sử dụng đúng tên bảng và tên cột trong Lược đồ dưới đây.",
                f"\n[LƯỢC ĐỒ CƠ SỞ DỮ LIỆU]\n{schema_block}",
            ]
        )

        if spec.use_fk_graph and retrieval is not None and retrieval.join_hints:
            system_parts.append(f"\n[QUAN HỆ NỐI BẢNG (JOIN PATHS)]\n{retrieval.join_hints}")

        if spec.use_glossary and retrieval is not None and retrieval.glossary_matches:
            glossary_txt = self.glossary.format_for_prompt(retrieval.glossary_matches)
            if glossary_txt:
                system_parts.append(f"\n[TỪ ĐIỂN NGHIỆP VỤ TIẾNG VIỆT]\n{glossary_txt}")

        if spec.use_value_linking and retrieval is not None and retrieval.value_hints:
            hints_txt = "\n".join(f"- {h}" for h in retrieval.value_hints)
            system_parts.append(f"\n[ÁNH XẠ GIÁ TRỊ THỰC THỂ]\n{hints_txt}")

        if evidence:
            system_parts.append(f"\n[TRI THỨC BỔ SUNG]\n{evidence}")

        messages: list[dict[str, str]] = [{"role": "system", "content": "\n".join(system_parts)}]

        if spec.use_few_shots and few_shots:
            for ex in few_shots:
                if ex.gold_sql:
                    messages.append({"role": "user", "content": ex.question_vi})
                    messages.append(
                        {
                            "role": "assistant",
                            "content": json.dumps({"sql": ex.gold_sql}, ensure_ascii=False),
                        }
                    )

        messages.append({"role": "user", "content": question_vi})
        return messages

    def build_repair_messages(
        self,
        original_messages: list[dict[str, str]],
        failed_sql: str,
        error_category: str,
        error_message: str,
    ) -> list[dict[str, str]]:
        """Append structured AST or database EXPLAIN error feedback for bounded repair."""
        repair_msgs = list(original_messages)
        repair_msgs.append(
            {
                "role": "assistant",
                "content": json.dumps({"sql": failed_sql}, ensure_ascii=False),
            }
        )
        repair_msgs.append(
            {
                "role": "user",
                "content": (
                    f"Truy vấn SQL vừa sinh bị lỗi [{error_category}]: {error_message}\n"
                    "Hãy sửa lại đúng cú pháp, tên bảng, tên cột và điều kiện JOIN theo Lược đồ đã cung cấp. "
                    'Trả về duy nhất JSON {"sql": "..."}.'
                ),
            }
        )
        return repair_msgs
