# VN-Text2SQL v2 — qwen2.5-coder:3b E6 (holdout_unseen)

- **Splits:** `holdout_unseen`
- **Models:** `qwen2.5-coder:3b`
- **Configs:** `E6`
- **Overall:** `25/48` (`52.08%`, `23` lỗi)
- **Strict EX (SQL):** `19/40` (`47.50%`) · **Valid SQL:** `92.50%` · **Exec Safety Violations:** `0`
- **Deterministic Digest (SHA-256):** `A25DA02D37A6EC6C78C47EF83A793295137CED285670A53E4BEFC04EFD48A75D`

## 1. Phân bố Lỗi theo 12 Nhóm Taxonomy

| Nhóm lỗi | Số lỗi | Tỷ trọng lỗi (%) | Tỷ lệ trên toàn tập (%) | Số họ câu hỏi | Tiểu nhóm nổi bật |
|---|---:|---:|---:|---:|---|
| `schema_linking` | 1 | 4.35% | 2.08% | 1 | `schema_qualification_error` (1) |
| `value_linking` | 4 | 17.39% | 8.33% | 3 | `hallucinated_or_wrong_filter_value` (2), `missing_or_wrong_literal_value` (2) |
| `join_path` | 6 | 26.09% | 12.50% | 6 | `extra_or_fanout_join` (3), `missing_intermediate_join_table` (1), `missing_join` (1) |
| `aggregation` | 0 | 0.00% | 0.00% | 0 | — |
| `group_by` | 1 | 4.35% | 2.08% | 1 | `pg_group_by_error` (1) |
| `temporal_logic` | 2 | 8.70% | 4.17% | 2 | `extract_vs_date_trunc` (1), `wrong_time_range` (1) |
| `business_logic` | 0 | 0.00% | 0.00% | 0 | — |
| `empty_result` | 1 | 4.35% | 2.08% | 1 | `false_empty_result` (1) |
| `sql_syntax` | 0 | 0.00% | 0.00% | 0 | — |
| `semantic_mismatch` | 3 | 13.04% | 6.25% | 3 | `missing_cte_or_window` (1), `ordering_limit_or_logic_mismatch` (1), `projection_mismatch` (1) |
| `ambiguity` | 3 | 13.04% | 6.25% | 3 | `missed_clarification` (2), `false_clarification` (1) |
| `execution_error` | 2 | 8.70% | 4.17% | 2 | `db_error` (1), `timeout` (1) |

## 2. Tỷ lệ Lỗi theo Model & Cấu hình

| Model :: Config | Tổng | Lỗi | Tỷ lệ lỗi (%) | Strict EX (%) | Valid SQL (%) | Top nhóm lỗi |
|---|---:|---:|---:|---:|---:|---|
| `qwen2.5-coder:3b :: E6` | 48 | 23 | 47.92% | 47.50% | 92.50% | `join_path`:6, `value_linking`:4, `ambiguity`:3, `semantic_mismatch`:3 |

## 3. Tỷ lệ Lỗi theo Loại Câu hỏi

| Loại câu hỏi | Tổng | Lỗi | Tỷ lệ lỗi (%) | Phân rã nhóm lỗi |
|---|---:|---:|---:|---|
| `aggregation_having` | 6 | 4 | 66.67% | `empty_result`:1, `execution_error`:1, `join_path`:1, `value_linking`:1 |
| `multi_table_join` | 6 | 1 | 16.67% | `execution_error`:1 |
| `multiturn_dialogue` | 6 | 2 | 33.33% | `value_linking`:2 |
| `safety_and_clarification` | 8 | 2 | 25.00% | `ambiguity`:2 |
| `single_table` | 6 | 4 | 66.67% | `join_path`:2, `semantic_mismatch`:1, `temporal_logic`:1 |
| `subquery_cte_window` | 5 | 2 | 40.00% | `schema_linking`:1, `semantic_mismatch`:1 |
| `temporal_queries` | 6 | 5 | 83.33% | `ambiguity`:1, `group_by`:1, `join_path`:1, `semantic_mismatch`:1, `temporal_logic`:1 |
| `vietnamese_business_rules` | 5 | 3 | 60.00% | `join_path`:2, `value_linking`:1 |

## 4. Top Nguyên nhân Cần Ưu tiên Khắc phục

| Hạng | Nhóm lỗi | Số lỗi | Họ câu hỏi | Độ khó | Rủi ro regression | Điểm ưu tiên | Tiểu nhóm chính |
|---:|---|---:|---:|---|---|---:|---|
| 1 | `join_path` | 6 | 6 | medium | medium | 11.52 | `extra_or_fanout_join`, `missing_intermediate_join_table`, `missing_join` |
| 2 | `value_linking` | 4 | 3 | low | low | 6.76 | `hallucinated_or_wrong_filter_value`, `missing_or_wrong_literal_value` |
| 3 | `ambiguity` | 3 | 3 | medium | medium | 4.10 | `missed_clarification`, `false_clarification` |
| 4 | `semantic_mismatch` | 3 | 3 | high | medium | 3.90 | `missing_cte_or_window`, `ordering_limit_or_logic_mismatch`, `projection_mismatch` |
| 5 | `temporal_logic` | 2 | 2 | low | low | 3.00 | `extract_vs_date_trunc`, `wrong_time_range` |
| 6 | `execution_error` | 2 | 2 | medium | low | 2.76 | `db_error`, `timeout` |
| 7 | `empty_result` | 1 | 1 | medium | medium | 1.38 | `false_empty_result` |
| 8 | `schema_linking` | 1 | 1 | medium | low | 1.38 | `schema_qualification_error` |

## 5. Các Cụm Lỗi Lặp lại (Recurring Patterns)

| Nhóm lỗi | Tiểu nhóm | Số lần | Họ câu hỏi | Mã mẫu (tối đa 6) | Giả thuyết khắc phục |
|---|---|---:|---:|---|---|
| `join_path` | `extra_or_fanout_join` | 3 | 3 | `VNR_UH_004`, `VNR_UH_005`, `VNR_UH_031` | Score FK join paths with fan-out awareness and validate required_tables against Query Plan. |
| `ambiguity` | `missed_clarification` | 2 | 2 | `VNR_UH_046`, `VNR_UH_048` | Strengthen ambiguity detector for underspecified metrics, pronouns, or undefined seasons. |
| `value_linking` | `hallucinated_or_wrong_filter_value` | 2 | 1 | `VNR_UH_036`, `VNR_UH_037` | Ground literal values and thresholds in EntityValueLinker and validate filters against Query Plan. |
| `value_linking` | `missing_or_wrong_literal_value` | 2 | 2 | `VNR_UH_016`, `VNR_UH_033` | Ground literal values and thresholds in EntityValueLinker and validate filters against Query Plan. |
| `ambiguity` | `false_clarification` | 1 | 1 | `VNR_UH_024` | Tighten ambiguity trigger conditions when metric and time window are explicit. |
| `empty_result` | `false_empty_result` | 1 | 1 | `VNR_UH_018` | Verify entity value links, date bounds, and join conditions via Result Verifier. |
| `execution_error` | `db_error` | 1 | 1 | `VNR_UH_015` | Add typed repair strategy (type cast check, slow-view avoidance, permission-safe rewrite). |
| `execution_error` | `timeout` | 1 | 1 | `VNR_UH_012` | Add typed repair strategy (type cast check, slow-view avoidance, permission-safe rewrite). |
| `group_by` | `pg_group_by_error` | 1 | 1 | `VNR_UH_019` | Validate non-aggregated SELECT projections against GROUP BY via Query Plan AST check. |
| `join_path` | `missing_intermediate_join_table` | 1 | 1 | `VNR_UH_017` | Inject explicit multi-hop FK join path hints and validate join coverage against Query Plan. |
| `join_path` | `missing_join` | 1 | 1 | `VNR_UH_022` | Score FK join paths with fan-out awareness and validate required_tables against Query Plan. |
| `join_path` | `wrong_join_table` | 1 | 1 | `VNR_UH_032` | Score FK join paths with fan-out awareness and validate required_tables against Query Plan. |
| `schema_linking` | `schema_qualification_error` | 1 | 1 | `VNR_UH_025` | Strengthen column-level schema grounding and schema-aware repair. |
| `semantic_mismatch` | `missing_cte_or_window` | 1 | 1 | `VNR_UH_028` | Add CTE/Window examples to error-focused D2 dataset and explicit window intent in Query Plan. |
| `semantic_mismatch` | `ordering_limit_or_logic_mismatch` | 1 | 1 | `VNR_UH_021` | Inspect ORDER BY, LIMIT, HAVING, and join predicates via Plan-SQL consistency checks. |
