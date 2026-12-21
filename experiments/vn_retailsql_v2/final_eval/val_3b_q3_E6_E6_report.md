# VN-Text2SQL v2 — vn-text2sql-3b-v2:latest E6 (val)

- **Splits:** `val`
- **Models:** `vn-text2sql-3b-v2:latest`
- **Configs:** `E6`
- **Overall:** `48/79` (`60.76%`, `31` lỗi)
- **Strict EX (SQL):** `38/69` (`55.07%`) · **Valid SQL:** `92.75%` · **Exec Safety Violations:** `0`
- **Deterministic Digest (SHA-256):** `9ECFB477C64F61A05FE21F13440BD10E3944D4801BBC9CA73274CA60D41B9C85`

## 1. Phân bố Lỗi theo 12 Nhóm Taxonomy

| Nhóm lỗi | Số lỗi | Tỷ trọng lỗi (%) | Tỷ lệ trên toàn tập (%) | Số họ câu hỏi | Tiểu nhóm nổi bật |
|---|---:|---:|---:|---:|---|
| `schema_linking` | 4 | 12.90% | 5.06% | 3 | `retrieval_missed_table` (2), `schema_qualification_error` (2) |
| `value_linking` | 0 | 0.00% | 0.00% | 0 | — |
| `join_path` | 9 | 29.03% | 11.39% | 5 | `extra_or_fanout_join` (4), `missing_intermediate_join_table` (3), `missing_join` (2) |
| `aggregation` | 6 | 19.35% | 7.59% | 5 | `wrong_agg_function` (6) |
| `group_by` | 1 | 3.23% | 1.27% | 1 | `missing_group_by` (1) |
| `temporal_logic` | 0 | 0.00% | 0.00% | 0 | — |
| `business_logic` | 0 | 0.00% | 0.00% | 0 | — |
| `empty_result` | 1 | 3.23% | 1.27% | 1 | `false_empty_result` (1) |
| `sql_syntax` | 0 | 0.00% | 0.00% | 0 | — |
| `semantic_mismatch` | 8 | 25.81% | 10.13% | 5 | `projection_mismatch` (6), `missing_cte_or_window` (2) |
| `ambiguity` | 0 | 0.00% | 0.00% | 0 | — |
| `execution_error` | 2 | 6.45% | 2.53% | 1 | `type_mismatch` (2) |

## 2. Tỷ lệ Lỗi theo Model & Cấu hình

| Model :: Config | Tổng | Lỗi | Tỷ lệ lỗi (%) | Strict EX (%) | Valid SQL (%) | Top nhóm lỗi |
|---|---:|---:|---:|---:|---:|---|
| `vn-text2sql-3b-v2:latest :: E6` | 79 | 31 | 39.24% | 55.07% | 92.75% | `join_path`:9, `semantic_mismatch`:8, `aggregation`:6, `schema_linking`:4 |

## 3. Tỷ lệ Lỗi theo Loại Câu hỏi

| Loại câu hỏi | Tổng | Lỗi | Tỷ lệ lỗi (%) | Phân rã nhóm lỗi |
|---|---:|---:|---:|---|
| `aggregation_having` | 12 | 0 | 0.00% | — |
| `multi_table_join` | 11 | 8 | 72.73% | `semantic_mismatch`:5, `join_path`:2, `schema_linking`:1 |
| `multiturn_dialogue` | 6 | 3 | 50.00% | `schema_linking`:2, `semantic_mismatch`:1 |
| `safety_and_clarification` | 10 | 0 | 0.00% | — |
| `single_table` | 12 | 4 | 33.33% | `aggregation`:3, `join_path`:1 |
| `subquery_cte_window` | 9 | 7 | 77.78% | `join_path`:3, `semantic_mismatch`:2, `aggregation`:1, `empty_result`:1 |
| `temporal_queries` | 11 | 3 | 27.27% | `execution_error`:2, `schema_linking`:1 |
| `vietnamese_business_rules` | 8 | 6 | 75.00% | `join_path`:3, `aggregation`:2, `group_by`:1 |

## 4. Top Nguyên nhân Cần Ưu tiên Khắc phục

| Hạng | Nhóm lỗi | Số lỗi | Họ câu hỏi | Độ khó | Rủi ro regression | Điểm ưu tiên | Tiểu nhóm chính |
|---:|---|---:|---:|---|---|---:|---|
| 1 | `join_path` | 9 | 5 | medium | medium | 16.20 | `extra_or_fanout_join`, `missing_intermediate_join_table`, `missing_join` |
| 2 | `semantic_mismatch` | 8 | 5 | high | medium | 12.00 | `projection_mismatch`, `missing_cte_or_window` |
| 3 | `aggregation` | 6 | 5 | medium | low | 10.35 | `wrong_agg_function` |
| 4 | `schema_linking` | 4 | 3 | medium | low | 6.50 | `retrieval_missed_table`, `schema_qualification_error` |
| 5 | `execution_error` | 2 | 1 | medium | low | 2.53 | `type_mismatch` |
| 6 | `empty_result` | 1 | 1 | medium | medium | 1.38 | `false_empty_result` |
| 7 | `group_by` | 1 | 1 | low | low | 1.32 | `missing_group_by` |

## 5. Các Cụm Lỗi Lặp lại (Recurring Patterns)

| Nhóm lỗi | Tiểu nhóm | Số lần | Họ câu hỏi | Mã mẫu (tối đa 6) | Giả thuyết khắc phục |
|---|---|---:|---:|---|---|
| `aggregation` | `wrong_agg_function` | 6 | 5 | `VNR_BR_324`, `VNR_BR_334`, `VNR_CW_255`, `VNR_ST_033`, `VNR_ST_034`, `VNR_ST_045` | Validate aggregation operator against Query Plan metric specification. |
| `semantic_mismatch` | `projection_mismatch` | 6 | 3 | `VNR_MJ_079`, `VNR_MJ_080`, `VNR_MJ_082`, `VNR_MJ_123`, `VNR_MJ_125`, `VNR_MT_359` | Enforce required identifier/dimension columns in Query Plan output specification. |
| `join_path` | `extra_or_fanout_join` | 4 | 2 | `VNR_BR_308`, `VNR_BR_309`, `VNR_BR_310`, `VNR_ST_038` | Score FK join paths with fan-out awareness and validate required_tables against Query Plan. |
| `join_path` | `missing_intermediate_join_table` | 3 | 1 | `VNR_CW_284`, `VNR_CW_285`, `VNR_CW_286` | Inject explicit multi-hop FK join path hints and validate join coverage against Query Plan. |
| `execution_error` | `type_mismatch` | 2 | 1 | `VNR_TP_191`, `VNR_TP_192` | Add typed repair strategy (type cast check, slow-view avoidance, permission-safe rewrite). |
| `join_path` | `missing_join` | 2 | 2 | `VNR_MJ_081`, `VNR_MJ_100` | Score FK join paths with fan-out awareness and validate required_tables against Query Plan. |
| `schema_linking` | `retrieval_missed_table` | 2 | 1 | `VNR_MT_360`, `VNR_MT_361` | Enhance business-aware retrieval and synonym mappings for missed tables. |
| `schema_linking` | `schema_qualification_error` | 2 | 2 | `VNR_MJ_089`, `VNR_TP_240` | Strengthen column-level schema grounding and schema-aware repair. |
| `semantic_mismatch` | `missing_cte_or_window` | 2 | 2 | `VNR_CW_254`, `VNR_CW_277` | Add CTE/Window examples to error-focused D2 dataset and explicit window intent in Query Plan. |
| `empty_result` | `false_empty_result` | 1 | 1 | `VNR_CW_267` | Verify entity value links, date bounds, and join conditions via Result Verifier. |
| `group_by` | `missing_group_by` | 1 | 1 | `VNR_BR_307` | Enforce Plan-SQL GROUP BY consistency check via SQLGlot AST. |
