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
    minimal_join_rules: bool = False
    use_decomposed_plan: bool = False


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
        previous_turn: tuple[str, str] | None = None,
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

        if spec.use_decomposed_plan:
            format_instruction = (
                'Luôn trả về JSON hợp lệ dạng {"plan": "1) bảng tối thiểu cần dùng; 2) phép lọc/tập hợp (INTERSECT/EXCEPT/UNION) hoặc truy vấn lồng nếu có; 3) cột chiếu chính xác", "sql": "SELECT ..."}. '
                "Không viết nhiều câu lệnh, không dùng SELECT *."
            )
        else:
            format_instruction = (
                'Luôn trả về JSON hợp lệ dạng {"sql": "SELECT ..."}. Không giải thích dài, không viết nhiều câu lệnh, không dùng SELECT *.'
            )

        system_parts = [
            f"Bạn là chuyên gia Text-to-SQL viết đúng một câu lệnh {dialect_label} SELECT chỉ đọc dữ liệu.",
            format_instruction,
        ]
        if spec.minimal_join_rules:
            system_parts.extend(
                [
                    "Quy tắc chính xác truy vấn:",
                    "- Chỉ JOIN bảng khác khi cột cần lọc hoặc hiển thị KHÔNG tồn tại trong bảng hiện tại (tránh nối thừa làm rơi dòng).",
                    "- Chỉ SELECT đúng các cột mà câu hỏi yêu cầu; không tự thêm cột đếm hoặc cột phụ không được hỏi.",
                    "- Chỉ dùng DISTINCT khi câu hỏi yêu cầu giá trị khác nhau/duy nhất hoặc khi phép JOIN làm trùng bản ghi.",
                ]
            )
            if self.catalog.dialect == "postgres":
                system_parts.extend(
                    [
                        "- Khi nhóm hoặc chiếu cột ngày/tuần/tháng/quý/năm bằng DATE_TRUNC trên PostgreSQL, luôn ép kiểu ::date (ví dụ: DATE_TRUNC('month', day)::date AS month); nếu lấy từ simulation.events.occurred_at thì đổi múi giờ trước: (e.occurred_at AT TIME ZONE 'Asia/Ho_Chi_Minh')::date hoặc DATE_TRUNC('month', e.occurred_at AT TIME ZONE 'Asia/Ho_Chi_Minh')::date.",
                        "- Các bảng sự kiện (sales.orders, sales.invoices, sales.returns, sales.deliveries, finance.expenses, procurement.purchase_orders, procurement.goods_receipts, inventory.adjustments) nối với simulation.events e qua khóa <bảng>.id = e.id (không có cột event_id).",
                    ]
                )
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

        if spec.use_few_shots and few_shots and previous_turn is None:
            messages[0]["content"] += (
                "\n- Các ví dụ hội thoại dưới đây CHỈ minh họa cấu trúc SQL; KHÔNG sao chép nguyên xi giá trị lọc "
                "(như store_id, channel, ngày tháng) nếu câu hỏi hiện tại không yêu cầu."
            )
            for ex in few_shots:
                if ex.gold_sql:
                    messages.append({"role": "user", "content": ex.question_vi})
                    messages.append(
                        {
                            "role": "assistant",
                            "content": json.dumps({"sql": ex.gold_sql}, ensure_ascii=False),
                        }
                    )

        if previous_turn is not None:
            prev_q, prev_sql = previous_turn
            if prev_q and prev_sql:
                messages.append({"role": "user", "content": prev_q})
                messages.append(
                    {
                        "role": "assistant",
                        "content": json.dumps({"sql": prev_sql}, ensure_ascii=False),
                    }
                )
                messages.append(
                    {
                        "role": "user",
                        "content": (
                            f"{question_vi}\n"
                            "(Dựa trực tiếp trên câu SQL lượt trước ở ngay trên, chỉ chỉnh sửa đúng phần thay đổi mà người dùng yêu cầu và giữ nguyên các bảng/cột/bộ lọc hợp lệ còn lại.)"
                        ),
                    }
                )
                return messages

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

    def build_empty_result_repair_messages(
        self,
        original_messages: list[dict[str, str]],
        empty_sql: str,
        column_samples: dict[str, list[str]],
    ) -> list[dict[str, str]]:
        """Append execution-guided empty-result feedback with real DB column values."""
        repair_msgs = list(original_messages)
        repair_msgs.append(
            {
                "role": "assistant",
                "content": json.dumps({"sql": empty_sql}, ensure_ascii=False),
            }
        )
        if column_samples:
            sample_lines = "\n".join(
                f"- {col}: {', '.join(repr(v) for v in vals[:10])}"
                for col, vals in column_samples.items()
            )
            sample_block = f"\nCác giá trị thực tế đang có trong CSDL cho cột lọc:\n{sample_lines}"
        else:
            sample_block = ""
        repair_msgs.append(
            {
                "role": "user",
                "content": (
                    "Truy vấn SQL vừa sinh hợp lệ nhưng thực thi trả về 0 dòng dữ liệu."
                    f"{sample_block}\n"
                    "Hãy kiểm tra lại: (1) giá trị chuỗi/mã viết tắt/chữ hoa-thường trong WHERE có khớp giá trị thực trong CSDL không; "
                    "(2) có nối thừa bảng (INNER JOIN không cần thiết) làm mất bản ghi không; "
                    "(3) điều kiện AND/OR hoặc dấu so sánh có quá chặt không. "
                    'Trả về duy nhất JSON {"sql": "..."}.'
                ),
            }
        )
        return repair_msgs

    def build_execution_sanity_repair_messages(
        self,
        original_messages: list[dict[str, str]],
        suspect_sql: str,
        error_category: str,
        error_message: str,
        *,
        row_count: int,
        columns: list[str],
    ) -> list[dict[str, str]]:
        """Append post-execution statistical/cardinality anomaly feedback for 1-pass repair."""
        repair_msgs = list(original_messages)
        repair_msgs.append(
            {
                "role": "assistant",
                "content": json.dumps({"sql": suspect_sql}, ensure_ascii=False),
            }
        )
        cols_fmt = ", ".join(columns) if columns else "(không rõ)"
        repair_msgs.append(
            {
                "role": "user",
                "content": (
                    f"Truy vấn SQL vừa thực thi ra {row_count} dòng (cột: {cols_fmt}) nhưng bị bộ hậu kiểm kết quả gắn cờ [{error_category}]: "
                    f"{error_message}\n"
                    "Hãy sửa lại cấu trúc GROUP BY / tổng hợp / điều kiện lọc để bảng kết quả khớp đúng bản chất câu hỏi. "
                    'Trả về duy nhất JSON {"sql": "..."}.'
                ),
            }
        )
        return repair_msgs
