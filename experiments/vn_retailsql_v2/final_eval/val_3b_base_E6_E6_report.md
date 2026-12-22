# VN-Text2SQL v2 — qwen2.5-coder:3b E6 (val)

- **Splits:** `val`
- **Models:** `qwen2.5-coder:3b`
- **Configs:** `E6`
- **Overall:** `44/79` (`55.70%`, `35` lỗi)
- **Strict EX (SQL):** `34/69` (`49.28%`) · **Valid SQL:** `92.75%` · **Exec Safety Violations:** `0`
- **Deterministic Digest (SHA-256):** `63F9BC82D0CC4364517600D62C7B0F2C01422057CAD7F6C14F9B2E1675CDCE65`

## 1. Phân bố Lỗi theo 12 Nhóm Taxonomy

| Nhóm lỗi | Số lỗi | Tỷ trọng lỗi (%) | Tỷ lệ trên toàn tập (%) | Số họ câu hỏi | Tiểu nhóm nổi bật |
|---|---:|---:|---:|---:|---|
| `schema_linking` | 2 | 5.71% | 2.53% | 1 | `retrieval_missed_table` (2) |
| `value_linking` | 5 | 14.29% | 6.33% | 2 | `hallucinated_or_wrong_filter_value` (4), `missing_or_wrong_literal_value` (1) |
| `join_path` | 8 | 22.86% | 10.13% | 6 | `missing_intermediate_join_table` (5), `extra_or_fanout_join` (2), `wrong_join_table` (1) |
| `aggregation` | 4 | 11.43% | 5.06% | 4 | `wrong_agg_function` (4) |
| `group_by` | 3 | 8.57% | 3.80% | 3 | `missing_group_by` (2), `pg_group_by_error` (1) |
| `temporal_logic` | 3 | 8.57% | 3.80% | 2 | `wrong_time_range` (3) |
| `business_logic` | 0 | 0.00% | 0.00% | 0 | — |
| `empty_result` | 0 | 0.00% | 0.00% | 0 | — |
| `sql_syntax` | 0 | 0.00% | 0.00% | 0 | — |
| `semantic_mismatch` | 9 | 25.71% | 11.39% | 6 | `projection_mismatch` (8), `ordering_limit_or_logic_mismatch` (1) |
| `ambiguity` | 0 | 0.00% | 0.00% | 0 | — |
| `execution_error` | 1 | 2.86% | 1.27% | 1 | `db_error` (1) |

## 2. Tỷ lệ Lỗi theo Model & Cấu hình

| Model :: Config | Tổng | Lỗi | Tỷ lệ lỗi (%) | Strict EX (%) | Valid SQL (%) | Top nhóm lỗi |
|---|---:|---:|---:|---:|---:|---|
| `qwen2.5-coder:3b :: E6` | 79 | 35 | 44.30% | 49.28% | 92.75% | `semantic_mismatch`:9, `join_path`:8, `value_linking`:5, `aggregation`:4 |

## 3. Tỷ lệ Lỗi theo Loại Câu hỏi

| Loại câu hỏi | Tổng | Lỗi | Tỷ lệ lỗi (%) | Phân rã nhóm lỗi |
|---|---:|---:|---:|---|
| `aggregation_having` | 12 | 5 | 41.67% | `semantic_mismatch`:2, `temporal_logic`:2, `join_path`:1 |
| `multi_table_join` | 11 | 7 | 63.64% | `value_linking`:4, `join_path`:2, `semantic_mismatch`:1 |
| `multiturn_dialogue` | 6 | 3 | 50.00% | `schema_linking`:2, `semantic_mismatch`:1 |
| `safety_and_clarification` | 10 | 0 | 0.00% | — |
| `single_table` | 12 | 6 | 50.00% | `semantic_mismatch`:4, `aggregation`:1, `join_path`:1 |
| `subquery_cte_window` | 9 | 8 | 88.89% | `join_path`:3, `group_by`:2, `aggregation`:1, `execution_error`:1, `semantic_mismatch`:1 |
| `temporal_queries` | 11 | 2 | 18.18% | `temporal_logic`:1, `value_linking`:1 |
| `vietnamese_business_rules` | 8 | 4 | 50.00% | `aggregation`:2, `group_by`:1, `join_path`:1 |

## 4. Top Nguyên nhân Cần Ưu tiên Khắc phục

| Hạng | Nhóm lỗi | Số lỗi | Họ câu hỏi | Độ khó | Rủi ro regression | Điểm ưu tiên | Tiểu nhóm chính |
|---:|---|---:|---:|---|---|---:|---|
| 1 | `join_path` | 8 | 6 | medium | medium | 15.36 | `missing_intermediate_join_table`, `extra_or_fanout_join`, `wrong_join_table` |
| 2 | `semantic_mismatch` | 9 | 6 | high | medium | 14.40 | `projection_mismatch`, `ordering_limit_or_logic_mismatch` |
| 3 | `value_linking` | 5 | 2 | low | low | 7.80 | `hallucinated_or_wrong_filter_value`, `missing_or_wrong_literal_value` |
| 4 | `aggregation` | 4 | 4 | medium | low | 6.44 | `wrong_agg_function` |
| 5 | `group_by` | 3 | 3 | low | low | 4.68 | `missing_group_by`, `pg_group_by_error` |
| 6 | `temporal_logic` | 3 | 2 | low | low | 4.50 | `wrong_time_range` |
| 7 | `schema_linking` | 2 | 1 | medium | low | 2.75 | `retrieval_missed_table` |
| 8 | `execution_error` | 1 | 1 | medium | low | 1.26 | `db_error` |

## 5. Các Cụm Lỗi Lặp lại (Recurring Patterns)

| Nhóm lỗi | Tiểu nhóm | Số lần | Họ câu hỏi | Mã mẫu (tối đa 6) | Giả thuyết khắc phục |
|---|---|---:|---:|---|---|
| `semantic_mismatch` | `projection_mismatch` | 8 | 5 | `VNR_AG_132`, `VNR_AG_170`, `VNR_MJ_091`, `VNR_MT_359`, `VNR_ST_033`, `VNR_ST_034` (+2) | Enforce required identifier/dimension columns in Query Plan output specification. |
| `join_path` | `missing_intermediate_join_table` | 5 | 3 | `VNR_AG_141`, `VNR_CW_284`, `VNR_CW_285`, `VNR_CW_286`, `VNR_MJ_100` | Inject explicit multi-hop FK join path hints and validate join coverage against Query Plan. |
| `aggregation` | `wrong_agg_function` | 4 | 4 | `VNR_BR_324`, `VNR_BR_334`, `VNR_CW_255`, `VNR_ST_045` | Validate aggregation operator against Query Plan metric specification. |
| `value_linking` | `hallucinated_or_wrong_filter_value` | 4 | 1 | `VNR_MJ_079`, `VNR_MJ_080`, `VNR_MJ_081`, `VNR_MJ_082` | Ground literal values and thresholds in EntityValueLinker and validate filters against Query Plan. |
| `temporal_logic` | `wrong_time_range` | 3 | 2 | `VNR_AG_134`, `VNR_AG_136`, `VNR_TP_213` | Add deterministic Vietnamese temporal resolver into Query Plan. |
| `group_by` | `missing_group_by` | 2 | 2 | `VNR_BR_307`, `VNR_CW_277` | Enforce Plan-SQL GROUP BY consistency check via SQLGlot AST. |
| `join_path` | `extra_or_fanout_join` | 2 | 2 | `VNR_BR_310`, `VNR_ST_038` | Score FK join paths with fan-out awareness and validate required_tables against Query Plan. |
| `schema_linking` | `retrieval_missed_table` | 2 | 1 | `VNR_MT_360`, `VNR_MT_361` | Enhance business-aware retrieval and synonym mappings for missed tables. |
| `execution_error` | `db_error` | 1 | 1 | `VNR_CW_267` | Add typed repair strategy (type cast check, slow-view avoidance, permission-safe rewrite). |
| `group_by` | `pg_group_by_error` | 1 | 1 | `VNR_CW_256` | Validate non-aggregated SELECT projections against GROUP BY via Query Plan AST check. |
| `join_path` | `wrong_join_table` | 1 | 1 | `VNR_MJ_089` | Score FK join paths with fan-out awareness and validate required_tables against Query Plan. |
| `semantic_mismatch` | `ordering_limit_or_logic_mismatch` | 1 | 1 | `VNR_CW_254` | Inspect ORDER BY, LIMIT, HAVING, and join predicates via Plan-SQL consistency checks. |
| `value_linking` | `missing_or_wrong_literal_value` | 1 | 1 | `VNR_TP_240` | Ground literal values and thresholds in EntityValueLinker and validate filters against Query Plan. |
