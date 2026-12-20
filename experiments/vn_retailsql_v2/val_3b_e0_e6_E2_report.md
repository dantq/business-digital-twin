# VN-Text2SQL v2 — qwen2.5-coder:3b E2 (val)

- **Splits:** `val`
- **Models:** `qwen2.5-coder:3b`
- **Configs:** `E2`
- **Overall:** `48/79` (`60.76%`, `31` lỗi)
- **Strict EX (SQL):** `38/69` (`55.07%`) · **Valid SQL:** `91.30%` · **Exec Safety Violations:** `0`
- **Deterministic Digest (SHA-256):** `B618A764B5944D5BF92E376FFA3EC7C08E2A58E5B890793AA1FFA16B45168926`

## 1. Phân bố Lỗi theo 12 Nhóm Taxonomy

| Nhóm lỗi | Số lỗi | Tỷ trọng lỗi (%) | Tỷ lệ trên toàn tập (%) | Số họ câu hỏi | Tiểu nhóm nổi bật |
|---|---:|---:|---:|---:|---|
| `schema_linking` | 3 | 9.68% | 3.80% | 3 | `schema_qualification_error` (2), `undefined_column` (1) |
| `value_linking` | 4 | 12.90% | 5.06% | 1 | `hallucinated_or_wrong_filter_value` (4) |
| `join_path` | 9 | 29.03% | 11.39% | 6 | `missing_intermediate_join_table` (4), `extra_or_fanout_join` (3), `missing_join` (1) |
| `aggregation` | 3 | 9.68% | 3.80% | 3 | `wrong_agg_function` (3) |
| `group_by` | 2 | 6.45% | 2.53% | 2 | `missing_group_by` (1), `pg_group_by_error` (1) |
| `temporal_logic` | 0 | 0.00% | 0.00% | 0 | — |
| `business_logic` | 0 | 0.00% | 0.00% | 0 | — |
| `empty_result` | 1 | 3.23% | 1.27% | 1 | `false_empty_result` (1) |
| `sql_syntax` | 0 | 0.00% | 0.00% | 0 | — |
| `semantic_mismatch` | 6 | 19.35% | 7.59% | 3 | `projection_mismatch` (4), `missing_cte_or_window` (2) |
| `ambiguity` | 0 | 0.00% | 0.00% | 0 | — |
| `execution_error` | 3 | 9.68% | 3.80% | 3 | `db_error` (2), `timeout` (1) |

## 2. Tỷ lệ Lỗi theo Model & Cấu hình

| Model :: Config | Tổng | Lỗi | Tỷ lệ lỗi (%) | Strict EX (%) | Valid SQL (%) | Top nhóm lỗi |
|---|---:|---:|---:|---:|---:|---|
| `qwen2.5-coder:3b :: E2` | 79 | 31 | 39.24% | 55.07% | 91.30% | `join_path`:9, `semantic_mismatch`:6, `value_linking`:4, `aggregation`:3 |

## 3. Tỷ lệ Lỗi theo Loại Câu hỏi

| Loại câu hỏi | Tổng | Lỗi | Tỷ lệ lỗi (%) | Phân rã nhóm lỗi |
|---|---:|---:|---:|---|
| `aggregation_having` | 12 | 2 | 16.67% | `empty_result`:1, `execution_error`:1 |
| `multi_table_join` | 11 | 6 | 54.55% | `value_linking`:4, `join_path`:2 |
| `multiturn_dialogue` | 6 | 3 | 50.00% | `execution_error`:1, `join_path`:1, `schema_linking`:1 |
| `safety_and_clarification` | 10 | 0 | 0.00% | — |
| `single_table` | 12 | 6 | 50.00% | `semantic_mismatch`:4, `aggregation`:1, `join_path`:1 |
| `subquery_cte_window` | 9 | 8 | 88.89% | `join_path`:3, `semantic_mismatch`:2, `execution_error`:1, `group_by`:1, `schema_linking`:1 |
| `temporal_queries` | 11 | 1 | 9.09% | `schema_linking`:1 |
| `vietnamese_business_rules` | 8 | 5 | 62.50% | `aggregation`:2, `join_path`:2, `group_by`:1 |

## 4. Top Nguyên nhân Cần Ưu tiên Khắc phục

| Hạng | Nhóm lỗi | Số lỗi | Họ câu hỏi | Độ khó | Rủi ro regression | Điểm ưu tiên | Tiểu nhóm chính |
|---:|---|---:|---:|---|---|---:|---|
| 1 | `join_path` | 9 | 6 | medium | medium | 17.28 | `missing_intermediate_join_table`, `extra_or_fanout_join`, `missing_join` |
| 2 | `semantic_mismatch` | 6 | 3 | high | medium | 7.80 | `projection_mismatch`, `missing_cte_or_window` |
| 3 | `value_linking` | 4 | 1 | low | low | 5.72 | `hallucinated_or_wrong_filter_value` |
| 4 | `schema_linking` | 3 | 3 | medium | low | 4.88 | `schema_qualification_error`, `undefined_column` |
| 5 | `aggregation` | 3 | 3 | medium | low | 4.49 | `wrong_agg_function` |
| 6 | `execution_error` | 3 | 3 | medium | low | 4.49 | `db_error`, `timeout` |
| 7 | `group_by` | 2 | 2 | low | low | 2.88 | `missing_group_by`, `pg_group_by_error` |
| 8 | `empty_result` | 1 | 1 | medium | medium | 1.38 | `false_empty_result` |

## 5. Các Cụm Lỗi Lặp lại (Recurring Patterns)

| Nhóm lỗi | Tiểu nhóm | Số lần | Họ câu hỏi | Mã mẫu (tối đa 6) | Giả thuyết khắc phục |
|---|---|---:|---:|---|---|
| `join_path` | `missing_intermediate_join_table` | 4 | 2 | `VNR_CW_284`, `VNR_CW_285`, `VNR_CW_286`, `VNR_MT_359` | Inject explicit multi-hop FK join path hints and validate join coverage against Query Plan. |
| `semantic_mismatch` | `projection_mismatch` | 4 | 1 | `VNR_ST_033`, `VNR_ST_034`, `VNR_ST_035`, `VNR_ST_036` | Enforce required identifier/dimension columns in Query Plan output specification. |
| `value_linking` | `hallucinated_or_wrong_filter_value` | 4 | 1 | `VNR_MJ_079`, `VNR_MJ_080`, `VNR_MJ_081`, `VNR_MJ_082` | Ground literal values and thresholds in EntityValueLinker and validate filters against Query Plan. |
| `aggregation` | `wrong_agg_function` | 3 | 3 | `VNR_BR_324`, `VNR_BR_334`, `VNR_ST_045` | Validate aggregation operator against Query Plan metric specification. |
| `join_path` | `extra_or_fanout_join` | 3 | 2 | `VNR_BR_308`, `VNR_BR_310`, `VNR_ST_038` | Score FK join paths with fan-out awareness and validate required_tables against Query Plan. |
| `execution_error` | `db_error` | 2 | 2 | `VNR_AG_136`, `VNR_CW_267` | Add typed repair strategy (type cast check, slow-view avoidance, permission-safe rewrite). |
| `schema_linking` | `schema_qualification_error` | 2 | 2 | `VNR_MT_361`, `VNR_TP_240` | Strengthen column-level schema grounding and schema-aware repair. |
| `semantic_mismatch` | `missing_cte_or_window` | 2 | 2 | `VNR_CW_254`, `VNR_CW_277` | Add CTE/Window examples to error-focused D2 dataset and explicit window intent in Query Plan. |
| `empty_result` | `false_empty_result` | 1 | 1 | `VNR_AG_132` | Verify entity value links, date bounds, and join conditions via Result Verifier. |
| `execution_error` | `timeout` | 1 | 1 | `VNR_MT_360` | Add typed repair strategy (type cast check, slow-view avoidance, permission-safe rewrite). |
| `group_by` | `missing_group_by` | 1 | 1 | `VNR_BR_307` | Enforce Plan-SQL GROUP BY consistency check via SQLGlot AST. |
| `group_by` | `pg_group_by_error` | 1 | 1 | `VNR_CW_256` | Validate non-aggregated SELECT projections against GROUP BY via Query Plan AST check. |
| `join_path` | `missing_join` | 1 | 1 | `VNR_MJ_100` | Score FK join paths with fan-out awareness and validate required_tables against Query Plan. |
| `join_path` | `wrong_join_table` | 1 | 1 | `VNR_MJ_089` | Score FK join paths with fan-out awareness and validate required_tables against Query Plan. |
| `schema_linking` | `undefined_column` | 1 | 1 | `VNR_CW_255` | Strengthen column-level schema grounding and schema-aware repair. |
