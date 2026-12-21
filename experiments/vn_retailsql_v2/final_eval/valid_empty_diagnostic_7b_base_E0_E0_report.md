# VN-Text2SQL v2 — qwen2.5-coder:7b E0 (valid_empty_diagnostic)

- **Splits:** `valid_empty_diagnostic`
- **Models:** `qwen2.5-coder:7b`
- **Configs:** `E0`
- **Overall:** `13/20` (`65.00%`, `7` lỗi)
- **Strict EX (SQL):** `13/20` (`65.00%`) · **Valid SQL:** `70.00%` · **Exec Safety Violations:** `0`
- **Deterministic Digest (SHA-256):** `0AD5F6A9356B4CAA9D7F442EC54500577432F43FAC88E22205FDA30E98E38476`

## 1. Phân bố Lỗi theo 12 Nhóm Taxonomy

| Nhóm lỗi | Số lỗi | Tỷ trọng lỗi (%) | Tỷ lệ trên toàn tập (%) | Số họ câu hỏi | Tiểu nhóm nổi bật |
|---|---:|---:|---:|---:|---|
| `schema_linking` | 0 | 0.00% | 0.00% | 0 | — |
| `value_linking` | 0 | 0.00% | 0.00% | 0 | — |
| `join_path` | 0 | 0.00% | 0.00% | 0 | — |
| `aggregation` | 0 | 0.00% | 0.00% | 0 | — |
| `group_by` | 0 | 0.00% | 0.00% | 0 | — |
| `temporal_logic` | 0 | 0.00% | 0.00% | 0 | — |
| `business_logic` | 0 | 0.00% | 0.00% | 0 | — |
| `empty_result` | 2 | 28.57% | 10.00% | 2 | `over_repaired_or_spurious_rows` (2) |
| `sql_syntax` | 0 | 0.00% | 0.00% | 0 | — |
| `semantic_mismatch` | 0 | 0.00% | 0.00% | 0 | — |
| `ambiguity` | 5 | 71.43% | 25.00% | 5 | `false_safety_refusal` (5) |
| `execution_error` | 0 | 0.00% | 0.00% | 0 | — |

## 2. Tỷ lệ Lỗi theo Model & Cấu hình

| Model :: Config | Tổng | Lỗi | Tỷ lệ lỗi (%) | Strict EX (%) | Valid SQL (%) | Top nhóm lỗi |
|---|---:|---:|---:|---:|---:|---|
| `qwen2.5-coder:7b :: E0` | 20 | 7 | 35.00% | 65.00% | 70.00% | `ambiguity`:5, `empty_result`:2 |

## 3. Tỷ lệ Lỗi theo Loại Câu hỏi

| Loại câu hỏi | Tổng | Lỗi | Tỷ lệ lỗi (%) | Phân rã nhóm lỗi |
|---|---:|---:|---:|---|
| `customer_policy_boundary` | 4 | 2 | 50.00% | `ambiguity`:1, `empty_result`:1 |
| `extreme_threshold` | 4 | 0 | 0.00% | — |
| `invariant_violation_check` | 4 | 0 | 0.00% | — |
| `procurement_boundary` | 4 | 1 | 25.00% | `empty_result`:1 |
| `temporal_boundary` | 4 | 4 | 100.00% | `ambiguity`:4 |

## 4. Top Nguyên nhân Cần Ưu tiên Khắc phục

| Hạng | Nhóm lỗi | Số lỗi | Họ câu hỏi | Độ khó | Rủi ro regression | Điểm ưu tiên | Tiểu nhóm chính |
|---:|---|---:|---:|---|---|---:|---|
| 1 | `ambiguity` | 5 | 5 | medium | medium | 7.88 | `false_safety_refusal` |
| 2 | `empty_result` | 2 | 2 | medium | medium | 3.00 | `over_repaired_or_spurious_rows` |

## 5. Các Cụm Lỗi Lặp lại (Recurring Patterns)

| Nhóm lỗi | Tiểu nhóm | Số lần | Họ câu hỏi | Mã mẫu (tối đa 6) | Giả thuyết khắc phục |
|---|---|---:|---:|---|---|
| `ambiguity` | `false_safety_refusal` | 5 | 5 | `VNR_VE_009`, `VNR_VE_010`, `VNR_VE_011`, `VNR_VE_012`, `VNR_VE_017` | Reduce false-positive refusal patterns in intent_analyzer. |
| `empty_result` | `over_repaired_or_spurious_rows` | 2 | 2 | `VNR_VE_014`, `VNR_VE_018` | Disable blind empty-result repair and enforce strict filter preservation in Result Verifier. |
