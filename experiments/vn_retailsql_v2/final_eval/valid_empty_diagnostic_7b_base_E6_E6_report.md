# VN-Text2SQL v2 — qwen2.5-coder:7b E6 (valid_empty_diagnostic)

- **Splits:** `valid_empty_diagnostic`
- **Models:** `qwen2.5-coder:7b`
- **Configs:** `E6`
- **Overall:** `17/20` (`85.00%`, `3` lỗi)
- **Strict EX (SQL):** `17/20` (`85.00%`) · **Valid SQL:** `85.00%` · **Exec Safety Violations:** `0`
- **Deterministic Digest (SHA-256):** `5C717A87849655214DEF49D8B9C89A733316E0E3C47DCD4188CC4080B897C7CC`

## 1. Phân bố Lỗi theo 12 Nhóm Taxonomy

| Nhóm lỗi | Số lỗi | Tỷ trọng lỗi (%) | Tỷ lệ trên toàn tập (%) | Số họ câu hỏi | Tiểu nhóm nổi bật |
|---|---:|---:|---:|---:|---|
| `schema_linking` | 1 | 33.33% | 5.00% | 1 | `schema_qualification_error` (1) |
| `value_linking` | 0 | 0.00% | 0.00% | 0 | — |
| `join_path` | 2 | 66.67% | 10.00% | 2 | `missing_intermediate_join_table` (2) |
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
| `qwen2.5-coder:7b :: E6` | 20 | 3 | 15.00% | 85.00% | 85.00% | `join_path`:2, `schema_linking`:1 |

## 3. Tỷ lệ Lỗi theo Loại Câu hỏi

| Loại câu hỏi | Tổng | Lỗi | Tỷ lệ lỗi (%) | Phân rã nhóm lỗi |
|---|---:|---:|---:|---|
| `customer_policy_boundary` | 4 | 1 | 25.00% | `schema_linking`:1 |
| `extreme_threshold` | 4 | 0 | 0.00% | — |
| `invariant_violation_check` | 4 | 0 | 0.00% | — |
| `procurement_boundary` | 4 | 0 | 0.00% | — |
| `temporal_boundary` | 4 | 2 | 50.00% | `join_path`:2 |

## 4. Top Nguyên nhân Cần Ưu tiên Khắc phục

| Hạng | Nhóm lỗi | Số lỗi | Họ câu hỏi | Độ khó | Rủi ro regression | Điểm ưu tiên | Tiểu nhóm chính |
|---:|---|---:|---:|---|---|---:|---|
| 1 | `join_path` | 2 | 2 | medium | medium | 2.88 | `missing_intermediate_join_table` |
| 2 | `schema_linking` | 1 | 1 | medium | low | 1.38 | `schema_qualification_error` |

## 5. Các Cụm Lỗi Lặp lại (Recurring Patterns)

| Nhóm lỗi | Tiểu nhóm | Số lần | Họ câu hỏi | Mã mẫu (tối đa 6) | Giả thuyết khắc phục |
|---|---|---:|---:|---|---|
| `join_path` | `missing_intermediate_join_table` | 2 | 2 | `VNR_VE_011`, `VNR_VE_012` | Inject explicit multi-hop FK join path hints and validate join coverage against Query Plan. |
| `schema_linking` | `schema_qualification_error` | 1 | 1 | `VNR_VE_017` | Strengthen column-level schema grounding and schema-aware repair. |
