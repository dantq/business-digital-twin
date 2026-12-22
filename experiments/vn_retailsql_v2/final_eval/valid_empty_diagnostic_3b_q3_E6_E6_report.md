# VN-Text2SQL v2 — vn-text2sql-3b-v2:latest E6 (valid_empty_diagnostic)

- **Splits:** `valid_empty_diagnostic`
- **Models:** `vn-text2sql-3b-v2:latest`
- **Configs:** `E6`
- **Overall:** `14/20` (`70.00%`, `6` lỗi)
- **Strict EX (SQL):** `14/20` (`70.00%`) · **Valid SQL:** `80.00%` · **Exec Safety Violations:** `0`
- **Deterministic Digest (SHA-256):** `5F86C614BB145020ED5663935CE1782898956C968B181BF484F0A049D5FA243A`

## 1. Phân bố Lỗi theo 12 Nhóm Taxonomy

| Nhóm lỗi | Số lỗi | Tỷ trọng lỗi (%) | Tỷ lệ trên toàn tập (%) | Số họ câu hỏi | Tiểu nhóm nổi bật |
|---|---:|---:|---:|---:|---|
| `schema_linking` | 3 | 50.00% | 15.00% | 3 | `schema_qualification_error` (3) |
| `value_linking` | 0 | 0.00% | 0.00% | 0 | — |
| `join_path` | 1 | 16.67% | 5.00% | 1 | `missing_intermediate_join_table` (1) |
| `aggregation` | 0 | 0.00% | 0.00% | 0 | — |
| `group_by` | 0 | 0.00% | 0.00% | 0 | — |
| `temporal_logic` | 0 | 0.00% | 0.00% | 0 | — |
| `business_logic` | 0 | 0.00% | 0.00% | 0 | — |
| `empty_result` | 1 | 16.67% | 5.00% | 1 | `over_repaired_or_spurious_rows` (1) |
| `sql_syntax` | 0 | 0.00% | 0.00% | 0 | — |
| `semantic_mismatch` | 0 | 0.00% | 0.00% | 0 | — |
| `ambiguity` | 0 | 0.00% | 0.00% | 0 | — |
| `execution_error` | 1 | 16.67% | 5.00% | 1 | `type_mismatch` (1) |

## 2. Tỷ lệ Lỗi theo Model & Cấu hình

| Model :: Config | Tổng | Lỗi | Tỷ lệ lỗi (%) | Strict EX (%) | Valid SQL (%) | Top nhóm lỗi |
|---|---:|---:|---:|---:|---:|---|
| `vn-text2sql-3b-v2:latest :: E6` | 20 | 6 | 30.00% | 70.00% | 80.00% | `schema_linking`:3, `empty_result`:1, `execution_error`:1, `join_path`:1 |

## 3. Tỷ lệ Lỗi theo Loại Câu hỏi

| Loại câu hỏi | Tổng | Lỗi | Tỷ lệ lỗi (%) | Phân rã nhóm lỗi |
|---|---:|---:|---:|---|
| `customer_policy_boundary` | 4 | 1 | 25.00% | `schema_linking`:1 |
| `extreme_threshold` | 4 | 0 | 0.00% | — |
| `invariant_violation_check` | 4 | 1 | 25.00% | `schema_linking`:1 |
| `procurement_boundary` | 4 | 1 | 25.00% | `schema_linking`:1 |
| `temporal_boundary` | 4 | 3 | 75.00% | `empty_result`:1, `execution_error`:1, `join_path`:1 |

## 4. Top Nguyên nhân Cần Ưu tiên Khắc phục

| Hạng | Nhóm lỗi | Số lỗi | Họ câu hỏi | Độ khó | Rủi ro regression | Điểm ưu tiên | Tiểu nhóm chính |
|---:|---|---:|---:|---|---|---:|---|
| 1 | `schema_linking` | 3 | 3 | medium | low | 4.88 | `schema_qualification_error` |
| 2 | `empty_result` | 1 | 1 | medium | medium | 1.38 | `over_repaired_or_spurious_rows` |
| 3 | `join_path` | 1 | 1 | medium | medium | 1.32 | `missing_intermediate_join_table` |
| 4 | `execution_error` | 1 | 1 | medium | low | 1.26 | `type_mismatch` |

## 5. Các Cụm Lỗi Lặp lại (Recurring Patterns)

| Nhóm lỗi | Tiểu nhóm | Số lần | Họ câu hỏi | Mã mẫu (tối đa 6) | Giả thuyết khắc phục |
|---|---|---:|---:|---|---|
| `schema_linking` | `schema_qualification_error` | 3 | 3 | `VNR_VE_002`, `VNR_VE_015`, `VNR_VE_017` | Strengthen column-level schema grounding and schema-aware repair. |
| `empty_result` | `over_repaired_or_spurious_rows` | 1 | 1 | `VNR_VE_010` | Disable blind empty-result repair and enforce strict filter preservation in Result Verifier. |
| `execution_error` | `type_mismatch` | 1 | 1 | `VNR_VE_012` | Add typed repair strategy (type cast check, slow-view avoidance, permission-safe rewrite). |
| `join_path` | `missing_intermediate_join_table` | 1 | 1 | `VNR_VE_011` | Inject explicit multi-hop FK join path hints and validate join coverage against Query Plan. |
