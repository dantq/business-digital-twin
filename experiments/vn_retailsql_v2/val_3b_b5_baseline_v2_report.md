# VN-Text2SQL v2 Error Analysis — val_3b_b5_baseline_v2

- **Splits:** `val`
- **Models:** `qwen2.5-coder:3b`
- **Configs:** `B5`
- **Overall:** `47/79` (`59.49%`, `32` lỗi)
- **Strict EX (SQL):** `37/69` (`53.62%`) · **Valid SQL:** `97.10%` · **Exec Safety Violations:** `0`
- **Deterministic Digest (SHA-256):** `871A94B24BF07EC703E10102A39A3BDAF7D93D696F694814EF9FD3E911930F56`

## 1. Phân bố Lỗi theo 12 Nhóm Taxonomy

| Nhóm lỗi | Số lỗi | Tỷ trọng lỗi (%) | Tỷ lệ trên toàn tập (%) | Số họ câu hỏi | Tiểu nhóm nổi bật |
|---|---:|---:|---:|---:|---|
| `schema_linking` | 2 | 6.25% | 2.53% | 1 | `retrieval_missed_table` (2) |
| `value_linking` | 4 | 12.50% | 5.06% | 1 | `hallucinated_or_wrong_filter_value` (4) |
| `join_path` | 6 | 18.75% | 7.59% | 5 | `extra_or_fanout_join` (3), `missing_intermediate_join_table` (2), `wrong_join_table` (1) |
| `aggregation` | 4 | 12.50% | 5.06% | 4 | `wrong_agg_function` (4) |
| `group_by` | 2 | 6.25% | 2.53% | 2 | `missing_group_by` (2) |
| `temporal_logic` | 0 | 0.00% | 0.00% | 0 | — |
| `business_logic` | 2 | 6.25% | 2.53% | 2 | `double_multiplied_amount` (1), `vn_currency_magnitude` (1) |
| `empty_result` | 2 | 6.25% | 2.53% | 2 | `false_empty_result` (2) |
| `sql_syntax` | 0 | 0.00% | 0.00% | 0 | — |
| `semantic_mismatch` | 8 | 25.00% | 10.13% | 4 | `projection_mismatch` (4), `missing_cte_or_window` (3), `ordering_limit_or_logic_mismatch` (1) |
| `ambiguity` | 0 | 0.00% | 0.00% | 0 | — |
| `execution_error` | 2 | 6.25% | 2.53% | 1 | `type_mismatch` (2) |

## 2. Tỷ lệ Lỗi theo Model & Cấu hình

| Model :: Config | Tổng | Lỗi | Tỷ lệ lỗi (%) | Strict EX (%) | Valid SQL (%) | Top nhóm lỗi |
|---|---:|---:|---:|---:|---:|---|
| `qwen2.5-coder:3b :: B5` | 79 | 32 | 40.51% | 53.62% | 97.10% | `semantic_mismatch`:8, `join_path`:6, `aggregation`:4, `value_linking`:4 |

## 3. Tỷ lệ Lỗi theo Loại Câu hỏi

| Loại câu hỏi | Tổng | Lỗi | Tỷ lệ lỗi (%) | Phân rã nhóm lỗi |
|---|---:|---:|---:|---|
| `aggregation_having` | 12 | 4 | 33.33% | `empty_result`:2, `business_logic`:1, `join_path`:1 |
| `multi_table_join` | 11 | 6 | 54.55% | `value_linking`:4, `join_path`:2 |
| `multiturn_dialogue` | 6 | 3 | 50.00% | `schema_linking`:2, `business_logic`:1 |
| `safety_and_clarification` | 10 | 0 | 0.00% | — |
| `single_table` | 12 | 6 | 50.00% | `semantic_mismatch`:4, `aggregation`:1, `join_path`:1 |
| `subquery_cte_window` | 9 | 7 | 77.78% | `semantic_mismatch`:4, `execution_error`:2, `aggregation`:1 |
| `temporal_queries` | 11 | 1 | 9.09% | `group_by`:1 |
| `vietnamese_business_rules` | 8 | 5 | 62.50% | `aggregation`:2, `join_path`:2, `group_by`:1 |

## 4. Top Nguyên nhân Cần Ưu tiên Khắc phục

| Hạng | Nhóm lỗi | Số lỗi | Họ câu hỏi | Độ khó | Rủi ro regression | Điểm ưu tiên | Tiểu nhóm chính |
|---:|---|---:|---:|---|---|---:|---|
| 1 | `semantic_mismatch` | 8 | 4 | high | medium | 11.20 | `projection_mismatch`, `missing_cte_or_window`, `ordering_limit_or_logic_mismatch` |
| 2 | `join_path` | 6 | 5 | medium | medium | 10.80 | `extra_or_fanout_join`, `missing_intermediate_join_table`, `wrong_join_table` |
| 3 | `aggregation` | 4 | 4 | medium | low | 6.44 | `wrong_agg_function` |
| 4 | `value_linking` | 4 | 1 | low | low | 5.72 | `hallucinated_or_wrong_filter_value` |
| 5 | `business_logic` | 2 | 2 | medium | low | 3.12 | `double_multiplied_amount`, `vn_currency_magnitude` |
| 6 | `empty_result` | 2 | 2 | medium | medium | 3.00 | `false_empty_result` |
| 7 | `group_by` | 2 | 2 | low | low | 2.88 | `missing_group_by` |
| 8 | `schema_linking` | 2 | 1 | medium | low | 2.75 | `retrieval_missed_table` |

## 5. Các Cụm Lỗi Lặp lại (Recurring Patterns)

| Nhóm lỗi | Tiểu nhóm | Số lần | Họ câu hỏi | Mã mẫu (tối đa 6) | Giả thuyết khắc phục |
|---|---|---:|---:|---|---|
| `aggregation` | `wrong_agg_function` | 4 | 4 | `VNR_BR_324`, `VNR_BR_334`, `VNR_CW_285`, `VNR_ST_045` | Validate aggregation operator against Query Plan metric specification. |
| `semantic_mismatch` | `projection_mismatch` | 4 | 1 | `VNR_ST_033`, `VNR_ST_034`, `VNR_ST_035`, `VNR_ST_036` | Enforce required identifier/dimension columns in Query Plan output specification. |
| `value_linking` | `hallucinated_or_wrong_filter_value` | 4 | 1 | `VNR_MJ_079`, `VNR_MJ_080`, `VNR_MJ_081`, `VNR_MJ_082` | Ground literal values and thresholds in EntityValueLinker and validate filters against Query Plan. |
| `join_path` | `extra_or_fanout_join` | 3 | 2 | `VNR_BR_308`, `VNR_BR_310`, `VNR_ST_038` | Score FK join paths with fan-out awareness and validate required_tables against Query Plan. |
| `semantic_mismatch` | `missing_cte_or_window` | 3 | 2 | `VNR_CW_254`, `VNR_CW_255`, `VNR_CW_277` | Add CTE/Window examples to error-focused D2 dataset and explicit window intent in Query Plan. |
| `empty_result` | `false_empty_result` | 2 | 2 | `VNR_AG_132`, `VNR_AG_170` | Verify entity value links, date bounds, and join conditions via Result Verifier. |
| `execution_error` | `type_mismatch` | 2 | 1 | `VNR_CW_284`, `VNR_CW_286` | Add typed repair strategy (type cast check, slow-view avoidance, permission-safe rewrite). |
| `group_by` | `missing_group_by` | 2 | 2 | `VNR_BR_307`, `VNR_TP_240` | Enforce Plan-SQL GROUP BY consistency check via SQLGlot AST. |
| `join_path` | `missing_intermediate_join_table` | 2 | 2 | `VNR_AG_141`, `VNR_MJ_100` | Inject explicit multi-hop FK join path hints and validate join coverage against Query Plan. |
| `schema_linking` | `retrieval_missed_table` | 2 | 1 | `VNR_MT_360`, `VNR_MT_361` | Enhance business-aware retrieval and synonym mappings for missed tables. |
| `business_logic` | `double_multiplied_amount` | 1 | 1 | `VNR_MT_359` | Inject column-level anti-pitfall hints and verified Business Glossary formulas. |
| `business_logic` | `vn_currency_magnitude` | 1 | 1 | `VNR_AG_142` | Inject column-level anti-pitfall hints and verified Business Glossary formulas. |
| `join_path` | `wrong_join_table` | 1 | 1 | `VNR_MJ_089` | Score FK join paths with fan-out awareness and validate required_tables against Query Plan. |
| `semantic_mismatch` | `ordering_limit_or_logic_mismatch` | 1 | 1 | `VNR_CW_267` | Inspect ORDER BY, LIMIT, HAVING, and join predicates via Plan-SQL consistency checks. |
