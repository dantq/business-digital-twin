# VN-Text2SQL v2 — vn-text2sql-3b-v2:latest E6 (holdout_unseen)

- **Splits:** `holdout_unseen`
- **Models:** `vn-text2sql-3b-v2:latest`
- **Configs:** `E6`
- **Overall:** `28/48` (`58.33%`, `20` lỗi)
- **Strict EX (SQL):** `22/40` (`55.00%`) · **Valid SQL:** `92.50%` · **Exec Safety Violations:** `0`
- **Deterministic Digest (SHA-256):** `BD258B0D96789ABF2EE2F6E88EFA5BB248801DBA61088B2AB5D61277DC7B7CC6`

## 1. Phân bố Lỗi theo 12 Nhóm Taxonomy

| Nhóm lỗi | Số lỗi | Tỷ trọng lỗi (%) | Tỷ lệ trên toàn tập (%) | Số họ câu hỏi | Tiểu nhóm nổi bật |
|---|---:|---:|---:|---:|---|
| `schema_linking` | 2 | 10.00% | 4.17% | 2 | `retrieval_missed_table` (1), `schema_qualification_error` (1) |
| `value_linking` | 1 | 5.00% | 2.08% | 1 | `missing_or_wrong_literal_value` (1) |
| `join_path` | 4 | 20.00% | 8.33% | 4 | `wrong_join_table` (2), `missing_intermediate_join_table` (1), `missing_join` (1) |
| `aggregation` | 1 | 5.00% | 2.08% | 1 | `wrong_agg_function` (1) |
| `group_by` | 2 | 10.00% | 4.17% | 2 | `extra_group_by` (1), `missing_group_by` (1) |
| `temporal_logic` | 3 | 15.00% | 6.25% | 3 | `wrong_time_range` (2), `extract_vs_date_trunc` (1) |
| `business_logic` | 0 | 0.00% | 0.00% | 0 | — |
| `empty_result` | 2 | 10.00% | 4.17% | 2 | `false_empty_result` (2) |
| `sql_syntax` | 0 | 0.00% | 0.00% | 0 | — |
| `semantic_mismatch` | 2 | 10.00% | 4.17% | 2 | `missing_cte_or_window` (1), `ordering_limit_or_logic_mismatch` (1) |
| `ambiguity` | 3 | 15.00% | 6.25% | 3 | `missed_clarification` (2), `false_clarification` (1) |
| `execution_error` | 0 | 0.00% | 0.00% | 0 | — |

## 2. Tỷ lệ Lỗi theo Model & Cấu hình

| Model :: Config | Tổng | Lỗi | Tỷ lệ lỗi (%) | Strict EX (%) | Valid SQL (%) | Top nhóm lỗi |
|---|---:|---:|---:|---:|---:|---|
| `vn-text2sql-3b-v2:latest :: E6` | 48 | 20 | 41.67% | 55.00% | 92.50% | `join_path`:4, `ambiguity`:3, `temporal_logic`:3, `empty_result`:2 |

## 3. Tỷ lệ Lỗi theo Loại Câu hỏi

| Loại câu hỏi | Tổng | Lỗi | Tỷ lệ lỗi (%) | Phân rã nhóm lỗi |
|---|---:|---:|---:|---|
| `aggregation_having` | 6 | 4 | 66.67% | `empty_result`:2, `join_path`:1, `value_linking`:1 |
| `multi_table_join` | 6 | 3 | 50.00% | `join_path`:2, `schema_linking`:1 |
| `multiturn_dialogue` | 6 | 1 | 16.67% | `group_by`:1 |
| `safety_and_clarification` | 8 | 2 | 25.00% | `ambiguity`:2 |
| `single_table` | 6 | 2 | 33.33% | `schema_linking`:1, `temporal_logic`:1 |
| `subquery_cte_window` | 5 | 2 | 40.00% | `semantic_mismatch`:2 |
| `temporal_queries` | 6 | 3 | 50.00% | `temporal_logic`:2, `ambiguity`:1 |
| `vietnamese_business_rules` | 5 | 3 | 60.00% | `aggregation`:1, `group_by`:1, `join_path`:1 |

## 4. Top Nguyên nhân Cần Ưu tiên Khắc phục

| Hạng | Nhóm lỗi | Số lỗi | Họ câu hỏi | Độ khó | Rủi ro regression | Điểm ưu tiên | Tiểu nhóm chính |
|---:|---|---:|---:|---|---|---:|---|
| 1 | `join_path` | 4 | 4 | medium | medium | 6.72 | `wrong_join_table`, `missing_intermediate_join_table`, `missing_join` |
| 2 | `temporal_logic` | 3 | 3 | low | low | 4.88 | `wrong_time_range`, `extract_vs_date_trunc` |
| 3 | `ambiguity` | 3 | 3 | medium | medium | 4.10 | `missed_clarification`, `false_clarification` |
| 4 | `empty_result` | 2 | 2 | medium | medium | 3.00 | `false_empty_result` |
| 5 | `schema_linking` | 2 | 2 | medium | low | 3.00 | `retrieval_missed_table`, `schema_qualification_error` |
| 6 | `group_by` | 2 | 2 | low | low | 2.88 | `extra_group_by`, `missing_group_by` |
| 7 | `semantic_mismatch` | 2 | 2 | high | medium | 2.40 | `missing_cte_or_window`, `ordering_limit_or_logic_mismatch` |
| 8 | `value_linking` | 1 | 1 | low | low | 1.43 | `missing_or_wrong_literal_value` |

## 5. Các Cụm Lỗi Lặp lại (Recurring Patterns)

| Nhóm lỗi | Tiểu nhóm | Số lần | Họ câu hỏi | Mã mẫu (tối đa 6) | Giả thuyết khắc phục |
|---|---|---:|---:|---|---|
| `ambiguity` | `missed_clarification` | 2 | 2 | `VNR_UH_046`, `VNR_UH_048` | Strengthen ambiguity detector for underspecified metrics, pronouns, or undefined seasons. |
| `empty_result` | `false_empty_result` | 2 | 2 | `VNR_UH_015`, `VNR_UH_018` | Verify entity value links, date bounds, and join conditions via Result Verifier. |
| `join_path` | `wrong_join_table` | 2 | 2 | `VNR_UH_009`, `VNR_UH_032` | Score FK join paths with fan-out awareness and validate required_tables against Query Plan. |
| `temporal_logic` | `wrong_time_range` | 2 | 2 | `VNR_UH_006`, `VNR_UH_020` | Add deterministic Vietnamese temporal resolver into Query Plan. |
| `aggregation` | `wrong_agg_function` | 1 | 1 | `VNR_UH_030` | Validate aggregation operator against Query Plan metric specification. |
| `ambiguity` | `false_clarification` | 1 | 1 | `VNR_UH_024` | Tighten ambiguity trigger conditions when metric and time window are explicit. |
| `group_by` | `extra_group_by` | 1 | 1 | `VNR_UH_031` | Enforce Plan-SQL GROUP BY consistency check via SQLGlot AST. |
| `group_by` | `missing_group_by` | 1 | 1 | `VNR_UH_040` | Enforce Plan-SQL GROUP BY consistency check via SQLGlot AST. |
| `join_path` | `missing_intermediate_join_table` | 1 | 1 | `VNR_UH_017` | Inject explicit multi-hop FK join path hints and validate join coverage against Query Plan. |
| `join_path` | `missing_join` | 1 | 1 | `VNR_UH_008` | Score FK join paths with fan-out awareness and validate required_tables against Query Plan. |
| `schema_linking` | `retrieval_missed_table` | 1 | 1 | `VNR_UH_012` | Enhance business-aware retrieval and synonym mappings for missed tables. |
| `schema_linking` | `schema_qualification_error` | 1 | 1 | `VNR_UH_005` | Strengthen column-level schema grounding and schema-aware repair. |
| `semantic_mismatch` | `missing_cte_or_window` | 1 | 1 | `VNR_UH_028` | Add CTE/Window examples to error-focused D2 dataset and explicit window intent in Query Plan. |
| `semantic_mismatch` | `ordering_limit_or_logic_mismatch` | 1 | 1 | `VNR_UH_025` | Inspect ORDER BY, LIMIT, HAVING, and join predicates via Plan-SQL consistency checks. |
| `temporal_logic` | `extract_vs_date_trunc` | 1 | 1 | `VNR_UH_023` | Enforce DATE_TRUNC(...)::date temporal grouping convention in AST Rule 14. |
