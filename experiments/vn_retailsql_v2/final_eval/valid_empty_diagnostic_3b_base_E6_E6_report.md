# VN-Text2SQL v2 — qwen2.5-coder:3b E6 (valid_empty_diagnostic)

- **Splits:** `valid_empty_diagnostic`
- **Models:** `qwen2.5-coder:3b`
- **Configs:** `E6`
- **Overall:** `17/20` (`85.00%`, `3` lỗi)
- **Strict EX (SQL):** `17/20` (`85.00%`) · **Valid SQL:** `85.00%` · **Exec Safety Violations:** `0`
- **Deterministic Digest (SHA-256):** `7F5AB5917BD22D960BF7C5B246C18F966FFED68E11503E5DAE28A35EC03AE14B`

## 1. Phân bố Lỗi theo 12 Nhóm Taxonomy

| Nhóm lỗi | Số lỗi | Tỷ trọng lỗi (%) | Tỷ lệ trên toàn tập (%) | Số họ câu hỏi | Tiểu nhóm nổi bật |
|---|---:|---:|---:|---:|---|
| `schema_linking` | 3 | 100.00% | 15.00% | 3 | `schema_qualification_error` (3) |
| `value_linking` | 0 | 0.00% | 0.00% | 0 | — |
| `join_path` | 0 | 0.00% | 0.00% | 0 | — |
| `aggregation` | 0 | 0.00% | 0.00% | 0 | — |
| `group_by` | 0 | 0.00% | 0.00% | 0 | — |
| `temporal_logic` | 0 | 0.00% | 0.00% | 0 | — |
| `business_logic` | 0 | 0.00% | 0.00% | 0 | — |
| `empty_result` | 0 | 0.00% | 0.00% | 0 | — |
| `sql_syntax` | 0 | 0.00% | 0.00% | 0 | — |
| `semantic_mismatch` | 0 | 0.00% | 0.00% | 0 | — |
| `ambiguity` | 0 | 0.00% | 0.00% | 0 | — |
| `execution_error` | 0 | 0.00% | 0.00% | 0 | — |

## 2. Tỷ lệ Lỗi theo Model & Cấu hình

| Model :: Config | Tổng | Lỗi | Tỷ lệ lỗi (%) | Strict EX (%) | Valid SQL (%) | Top nhóm lỗi |
|---|---:|---:|---:|---:|---:|---|
| `qwen2.5-coder:3b :: E6` | 20 | 3 | 15.00% | 85.00% | 85.00% | `schema_linking`:3 |

## 3. Tỷ lệ Lỗi theo Loại Câu hỏi

| Loại câu hỏi | Tổng | Lỗi | Tỷ lệ lỗi (%) | Phân rã nhóm lỗi |
|---|---:|---:|---:|---|
| `customer_policy_boundary` | 4 | 1 | 25.00% | `schema_linking`:1 |
| `extreme_threshold` | 4 | 0 | 0.00% | — |
| `invariant_violation_check` | 4 | 2 | 50.00% | `schema_linking`:2 |
| `procurement_boundary` | 4 | 0 | 0.00% | — |
| `temporal_boundary` | 4 | 0 | 0.00% | — |

## 4. Top Nguyên nhân Cần Ưu tiên Khắc phục

| Hạng | Nhóm lỗi | Số lỗi | Họ câu hỏi | Độ khó | Rủi ro regression | Điểm ưu tiên | Tiểu nhóm chính |
|---:|---|---:|---:|---|---|---:|---|
| 1 | `schema_linking` | 3 | 3 | medium | low | 4.88 | `schema_qualification_error` |

## 5. Các Cụm Lỗi Lặp lại (Recurring Patterns)

| Nhóm lỗi | Tiểu nhóm | Số lần | Họ câu hỏi | Mã mẫu (tối đa 6) | Giả thuyết khắc phục |
|---|---|---:|---:|---|---|
| `schema_linking` | `schema_qualification_error` | 3 | 3 | `VNR_VE_002`, `VNR_VE_003`, `VNR_VE_019` | Strengthen column-level schema grounding and schema-aware repair. |
