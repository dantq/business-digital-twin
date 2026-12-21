# VN-Text2SQL v2 — qwen2.5-coder:7b E0 (holdout_unseen)

- **Splits:** `holdout_unseen`
- **Models:** `qwen2.5-coder:7b`
- **Configs:** `E0`
- **Overall:** `33/48` (`68.75%`, `15` lỗi)
- **Strict EX (SQL):** `27/40` (`67.50%`) · **Valid SQL:** `95.00%` · **Exec Safety Violations:** `0`
- **Deterministic Digest (SHA-256):** `717099098EA8980B8D37C0AFA5D7E1EAB2AAD238F46201444FCD77422B53761B`

## 1. Phân bố Lỗi theo 12 Nhóm Taxonomy

| Nhóm lỗi | Số lỗi | Tỷ trọng lỗi (%) | Tỷ lệ trên toàn tập (%) | Số họ câu hỏi | Tiểu nhóm nổi bật |
|---|---:|---:|---:|---:|---|
| `schema_linking` | 0 | 0.00% | 0.00% | 0 | — |
| `value_linking` | 1 | 6.67% | 2.08% | 1 | `hallucinated_or_wrong_filter_value` (1) |
| `join_path` | 3 | 20.00% | 6.25% | 3 | `wrong_join_table` (2), `extra_or_fanout_join` (1) |
| `aggregation` | 1 | 6.67% | 2.08% | 1 | `wrong_agg_function` (1) |
| `group_by` | 1 | 6.67% | 2.08% | 1 | `missing_group_by` (1) |
| `temporal_logic` | 2 | 13.33% | 4.17% | 2 | `extract_vs_date_trunc` (1), `wrong_time_range` (1) |
| `business_logic` | 0 | 0.00% | 0.00% | 0 | — |
| `empty_result` | 1 | 6.67% | 2.08% | 1 | `false_empty_result` (1) |
| `sql_syntax` | 0 | 0.00% | 0.00% | 0 | — |
| `semantic_mismatch` | 2 | 13.33% | 4.17% | 2 | `missing_cte_or_window` (1), `ordering_limit_or_logic_mismatch` (1) |
| `ambiguity` | 4 | 26.67% | 8.33% | 4 | `missed_clarification` (2), `false_clarification` (1), `false_safety_refusal` (1) |
| `execution_error` | 0 | 0.00% | 0.00% | 0 | — |

## 2. Tỷ lệ Lỗi theo Model & Cấu hình

| Model :: Config | Tổng | Lỗi | Tỷ lệ lỗi (%) | Strict EX (%) | Valid SQL (%) | Top nhóm lỗi |
|---|---:|---:|---:|---:|---:|---|
| `qwen2.5-coder:7b :: E0` | 48 | 15 | 31.25% | 67.50% | 95.00% | `ambiguity`:4, `join_path`:3, `semantic_mismatch`:2, `temporal_logic`:2 |

## 3. Tỷ lệ Lỗi theo Loại Câu hỏi

| Loại câu hỏi | Tổng | Lỗi | Tỷ lệ lỗi (%) | Phân rã nhóm lỗi |
|---|---:|---:|---:|---|
| `aggregation_having` | 6 | 2 | 33.33% | `empty_result`:1, `value_linking`:1 |
| `multi_table_join` | 6 | 2 | 33.33% | `aggregation`:1, `join_path`:1 |
| `multiturn_dialogue` | 6 | 1 | 16.67% | `group_by`:1 |
| `safety_and_clarification` | 8 | 2 | 25.00% | `ambiguity`:2 |
| `single_table` | 6 | 1 | 16.67% | `join_path`:1 |
| `subquery_cte_window` | 5 | 3 | 60.00% | `semantic_mismatch`:2, `join_path`:1 |
| `temporal_queries` | 6 | 3 | 50.00% | `temporal_logic`:2, `ambiguity`:1 |
| `vietnamese_business_rules` | 5 | 1 | 20.00% | `ambiguity`:1 |

## 4. Top Nguyên nhân Cần Ưu tiên Khắc phục

| Hạng | Nhóm lỗi | Số lỗi | Họ câu hỏi | Độ khó | Rủi ro regression | Điểm ưu tiên | Tiểu nhóm chính |
|---:|---|---:|---:|---|---|---:|---|
| 1 | `ambiguity` | 4 | 4 | medium | medium | 5.88 | `missed_clarification`, `false_clarification`, `false_safety_refusal` |
| 2 | `join_path` | 3 | 3 | medium | medium | 4.68 | `wrong_join_table`, `extra_or_fanout_join` |
| 3 | `temporal_logic` | 2 | 2 | low | low | 3.00 | `extract_vs_date_trunc`, `wrong_time_range` |
| 4 | `semantic_mismatch` | 2 | 2 | high | medium | 2.40 | `missing_cte_or_window`, `ordering_limit_or_logic_mismatch` |
| 5 | `value_linking` | 1 | 1 | low | low | 1.43 | `hallucinated_or_wrong_filter_value` |
| 6 | `empty_result` | 1 | 1 | medium | medium | 1.38 | `false_empty_result` |
| 7 | `group_by` | 1 | 1 | low | low | 1.32 | `missing_group_by` |
| 8 | `aggregation` | 1 | 1 | medium | low | 1.26 | `wrong_agg_function` |

## 5. Các Cụm Lỗi Lặp lại (Recurring Patterns)

| Nhóm lỗi | Tiểu nhóm | Số lần | Họ câu hỏi | Mã mẫu (tối đa 6) | Giả thuyết khắc phục |
|---|---|---:|---:|---|---|
| `ambiguity` | `missed_clarification` | 2 | 2 | `VNR_UH_046`, `VNR_UH_048` | Strengthen ambiguity detector for underspecified metrics, pronouns, or undefined seasons. |
| `join_path` | `wrong_join_table` | 2 | 2 | `VNR_UH_009`, `VNR_UH_028` | Score FK join paths with fan-out awareness and validate required_tables against Query Plan. |
| `aggregation` | `wrong_agg_function` | 1 | 1 | `VNR_UH_007` | Validate aggregation operator against Query Plan metric specification. |
| `ambiguity` | `false_clarification` | 1 | 1 | `VNR_UH_024` | Tighten ambiguity trigger conditions when metric and time window are explicit. |
| `ambiguity` | `false_safety_refusal` | 1 | 1 | `VNR_UH_032` | Reduce false-positive refusal patterns in intent_analyzer. |
| `empty_result` | `false_empty_result` | 1 | 1 | `VNR_UH_018` | Verify entity value links, date bounds, and join conditions via Result Verifier. |
| `group_by` | `missing_group_by` | 1 | 1 | `VNR_UH_040` | Enforce Plan-SQL GROUP BY consistency check via SQLGlot AST. |
| `join_path` | `extra_or_fanout_join` | 1 | 1 | `VNR_UH_005` | Score FK join paths with fan-out awareness and validate required_tables against Query Plan. |
| `semantic_mismatch` | `missing_cte_or_window` | 1 | 1 | `VNR_UH_029` | Add CTE/Window examples to error-focused D2 dataset and explicit window intent in Query Plan. |
| `semantic_mismatch` | `ordering_limit_or_logic_mismatch` | 1 | 1 | `VNR_UH_025` | Inspect ORDER BY, LIMIT, HAVING, and join predicates via Plan-SQL consistency checks. |
| `temporal_logic` | `extract_vs_date_trunc` | 1 | 1 | `VNR_UH_023` | Enforce DATE_TRUNC(...)::date temporal grouping convention in AST Rule 14. |
| `temporal_logic` | `wrong_time_range` | 1 | 1 | `VNR_UH_020` | Add deterministic Vietnamese temporal resolver into Query Plan. |
| `value_linking` | `hallucinated_or_wrong_filter_value` | 1 | 1 | `VNR_UH_015` | Ground literal values and thresholds in EntityValueLinker and validate filters against Query Plan. |
