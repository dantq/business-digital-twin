# VN-Text2SQL v2 — qwen2.5-coder:3b E6 (valid_empty_diagnostic)

- **Splits:** `valid_empty_diagnostic`
- **Models:** `qwen2.5-coder:3b`
- **Configs:** `E6`
- **Overall:** `11/20` (`55.00%`, `9` lỗi)
- **Strict EX (SQL):** `11/20` (`55.00%`) · **Valid SQL:** `60.00%` · **Exec Safety Violations:** `0`
- **Deterministic Digest (SHA-256):** `61E8C7BD9ABF85B71A55AEAA70004402F9934B9939B202AA2836C1579A1BD79C`

## 1. Phân bố Lỗi theo 12 Nhóm Taxonomy

| Nhóm lỗi | Số lỗi | Tỷ trọng lỗi (%) | Tỷ lệ trên toàn tập (%) | Số họ câu hỏi | Tiểu nhóm nổi bật |
|---|---:|---:|---:|---:|---|
| `schema_linking` | 3 | 33.33% | 15.00% | 3 | `schema_qualification_error` (3) |
| `value_linking` | 0 | 0.00% | 0.00% | 0 | — |
| `join_path` | 0 | 0.00% | 0.00% | 0 | — |
| `aggregation` | 0 | 0.00% | 0.00% | 0 | — |
| `group_by` | 0 | 0.00% | 0.00% | 0 | — |
| `temporal_logic` | 0 | 0.00% | 0.00% | 0 | — |
| `business_logic` | 0 | 0.00% | 0.00% | 0 | — |
| `empty_result` | 1 | 11.11% | 5.00% | 1 | `over_repaired_or_spurious_rows` (1) |
| `sql_syntax` | 0 | 0.00% | 0.00% | 0 | — |
| `semantic_mismatch` | 0 | 0.00% | 0.00% | 0 | — |
| `ambiguity` | 5 | 55.56% | 25.00% | 5 | `false_safety_refusal` (5) |
| `execution_error` | 0 | 0.00% | 0.00% | 0 | — |

## 2. Tỷ lệ Lỗi theo Model & Cấu hình

| Model :: Config | Tổng | Lỗi | Tỷ lệ lỗi (%) | Strict EX (%) | Valid SQL (%) | Top nhóm lỗi |
|---|---:|---:|---:|---:|---:|---|
| `qwen2.5-coder:3b :: E6` | 20 | 9 | 45.00% | 55.00% | 60.00% | `ambiguity`:5, `schema_linking`:3, `empty_result`:1 |

## 3. Tỷ lệ Lỗi theo Loại Câu hỏi

| Loại câu hỏi | Tổng | Lỗi | Tỷ lệ lỗi (%) | Phân rã nhóm lỗi |
|---|---:|---:|---:|---|
| `customer_policy_boundary` | 4 | 2 | 50.00% | `ambiguity`:1, `schema_linking`:1 |
| `extreme_threshold` | 4 | 0 | 0.00% | — |
| `invariant_violation_check` | 4 | 2 | 50.00% | `schema_linking`:2 |
| `procurement_boundary` | 4 | 1 | 25.00% | `empty_result`:1 |
| `temporal_boundary` | 4 | 4 | 100.00% | `ambiguity`:4 |

## 4. Top Nguyên nhân Cần Ưu tiên Khắc phục

| Hạng | Nhóm lỗi | Số lỗi | Họ câu hỏi | Độ khó | Rủi ro regression | Điểm ưu tiên | Tiểu nhóm chính |
|---:|---|---:|---:|---|---|---:|---|
| 1 | `ambiguity` | 5 | 5 | medium | medium | 7.88 | `false_safety_refusal` |
| 2 | `schema_linking` | 3 | 3 | medium | low | 4.88 | `schema_qualification_error` |
| 3 | `empty_result` | 1 | 1 | medium | medium | 1.38 | `over_repaired_or_spurious_rows` |

## 5. Các Cụm Lỗi Lặp lại (Recurring Patterns)

| Nhóm lỗi | Tiểu nhóm | Số lần | Họ câu hỏi | Mã mẫu (tối đa 6) | Giả thuyết khắc phục |
|---|---|---:|---:|---|---|
| `ambiguity` | `false_safety_refusal` | 5 | 5 | `VNR_VE_009`, `VNR_VE_010`, `VNR_VE_011`, `VNR_VE_012`, `VNR_VE_017` | Reduce false-positive refusal patterns in intent_analyzer. |
| `schema_linking` | `schema_qualification_error` | 3 | 3 | `VNR_VE_002`, `VNR_VE_003`, `VNR_VE_019` | Strengthen column-level schema grounding and schema-aware repair. |
| `empty_result` | `over_repaired_or_spurious_rows` | 1 | 1 | `VNR_VE_014` | Disable blind empty-result repair and enforce strict filter preservation in Result Verifier. |
