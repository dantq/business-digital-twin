# VN-Text2SQL v2 — qwen2.5-coder:7b E6 (holdout_unseen)

- **Splits:** `holdout_unseen`
- **Models:** `qwen2.5-coder:7b`
- **Configs:** `E6`
- **Overall:** `28/48` (`58.33%`, `20` lỗi)
- **Strict EX (SQL):** `22/40` (`55.00%`) · **Valid SQL:** `95.00%` · **Exec Safety Violations:** `0`
- **Deterministic Digest (SHA-256):** `30550F3D76E9A1F4CF0613503F5EA32ABE3213A09B6F41018B1C53682122BA62`

## 1. Phân bố Lỗi theo 12 Nhóm Taxonomy

| Nhóm lỗi | Số lỗi | Tỷ trọng lỗi (%) | Tỷ lệ trên toàn tập (%) | Số họ câu hỏi | Tiểu nhóm nổi bật |
|---|---:|---:|---:|---:|---|
| `schema_linking` | 1 | 5.00% | 2.08% | 1 | `schema_qualification_error` (1) |
| `value_linking` | 0 | 0.00% | 0.00% | 0 | — |
| `join_path` | 5 | 25.00% | 10.42% | 5 | `wrong_join_table` (3), `extra_or_fanout_join` (1), `missing_join` (1) |
| `aggregation` | 2 | 10.00% | 4.17% | 2 | `wrong_agg_function` (2) |
| `group_by` | 0 | 0.00% | 0.00% | 0 | — |
| `temporal_logic` | 2 | 10.00% | 4.17% | 2 | `extract_vs_date_trunc` (1), `wrong_time_range` (1) |
| `business_logic` | 0 | 0.00% | 0.00% | 0 | — |
| `empty_result` | 3 | 15.00% | 6.25% | 3 | `false_empty_result` (3) |
| `sql_syntax` | 0 | 0.00% | 0.00% | 0 | — |
| `semantic_mismatch` | 4 | 20.00% | 8.33% | 4 | `ordering_limit_or_logic_mismatch` (3), `missing_cte_or_window` (1) |
| `ambiguity` | 3 | 15.00% | 6.25% | 3 | `missed_clarification` (2), `false_clarification` (1) |
| `execution_error` | 0 | 0.00% | 0.00% | 0 | — |

## 2. Tỷ lệ Lỗi theo Model & Cấu hình

| Model :: Config | Tổng | Lỗi | Tỷ lệ lỗi (%) | Strict EX (%) | Valid SQL (%) | Top nhóm lỗi |
|---|---:|---:|---:|---:|---:|---|
| `qwen2.5-coder:7b :: E6` | 48 | 20 | 41.67% | 55.00% | 95.00% | `join_path`:5, `semantic_mismatch`:4, `ambiguity`:3, `empty_result`:3 |

## 3. Tỷ lệ Lỗi theo Loại Câu hỏi

| Loại câu hỏi | Tổng | Lỗi | Tỷ lệ lỗi (%) | Phân rã nhóm lỗi |
|---|---:|---:|---:|---|
| `aggregation_having` | 6 | 3 | 50.00% | `empty_result`:2, `join_path`:1 |
| `multi_table_join` | 6 | 3 | 50.00% | `aggregation`:1, `empty_result`:1, `join_path`:1 |
| `multiturn_dialogue` | 6 | 2 | 33.33% | `join_path`:1, `semantic_mismatch`:1 |
| `safety_and_clarification` | 8 | 2 | 25.00% | `ambiguity`:2 |
| `single_table` | 6 | 1 | 16.67% | `join_path`:1 |
| `subquery_cte_window` | 5 | 3 | 60.00% | `semantic_mismatch`:2, `schema_linking`:1 |
| `temporal_queries` | 6 | 3 | 50.00% | `ambiguity`:1, `semantic_mismatch`:1, `temporal_logic`:1 |
| `vietnamese_business_rules` | 5 | 3 | 60.00% | `aggregation`:1, `join_path`:1, `temporal_logic`:1 |

## 4. Top Nguyên nhân Cần Ưu tiên Khắc phục

| Hạng | Nhóm lỗi | Số lỗi | Họ câu hỏi | Độ khó | Rủi ro regression | Điểm ưu tiên | Tiểu nhóm chính |
|---:|---|---:|---:|---|---|---:|---|
| 1 | `join_path` | 5 | 5 | medium | medium | 9.00 | `wrong_join_table`, `extra_or_fanout_join`, `missing_join` |
| 2 | `semantic_mismatch` | 4 | 4 | high | medium | 5.60 | `ordering_limit_or_logic_mismatch`, `missing_cte_or_window` |
| 3 | `empty_result` | 3 | 3 | medium | medium | 4.88 | `false_empty_result` |
| 4 | `ambiguity` | 3 | 3 | medium | medium | 4.10 | `missed_clarification`, `false_clarification` |
| 5 | `temporal_logic` | 2 | 2 | low | low | 3.00 | `extract_vs_date_trunc`, `wrong_time_range` |
| 6 | `aggregation` | 2 | 2 | medium | low | 2.76 | `wrong_agg_function` |
| 7 | `schema_linking` | 1 | 1 | medium | low | 1.38 | `schema_qualification_error` |

## 5. Các Cụm Lỗi Lặp lại (Recurring Patterns)

| Nhóm lỗi | Tiểu nhóm | Số lần | Họ câu hỏi | Mã mẫu (tối đa 6) | Giả thuyết khắc phục |
|---|---|---:|---:|---|---|
| `empty_result` | `false_empty_result` | 3 | 3 | `VNR_UH_012`, `VNR_UH_015`, `VNR_UH_018` | Verify entity value links, date bounds, and join conditions via Result Verifier. |
| `join_path` | `wrong_join_table` | 3 | 3 | `VNR_UH_009`, `VNR_UH_017`, `VNR_UH_032` | Score FK join paths with fan-out awareness and validate required_tables against Query Plan. |
| `semantic_mismatch` | `ordering_limit_or_logic_mismatch` | 3 | 3 | `VNR_UH_021`, `VNR_UH_025`, `VNR_UH_039` | Inspect ORDER BY, LIMIT, HAVING, and join predicates via Plan-SQL consistency checks. |
| `aggregation` | `wrong_agg_function` | 2 | 2 | `VNR_UH_007`, `VNR_UH_030` | Validate aggregation operator against Query Plan metric specification. |
| `ambiguity` | `missed_clarification` | 2 | 2 | `VNR_UH_046`, `VNR_UH_048` | Strengthen ambiguity detector for underspecified metrics, pronouns, or undefined seasons. |
| `ambiguity` | `false_clarification` | 1 | 1 | `VNR_UH_024` | Tighten ambiguity trigger conditions when metric and time window are explicit. |
| `join_path` | `extra_or_fanout_join` | 1 | 1 | `VNR_UH_005` | Score FK join paths with fan-out awareness and validate required_tables against Query Plan. |
| `join_path` | `missing_join` | 1 | 1 | `VNR_UH_040` | Score FK join paths with fan-out awareness and validate required_tables against Query Plan. |
| `schema_linking` | `schema_qualification_error` | 1 | 1 | `VNR_UH_028` | Strengthen column-level schema grounding and schema-aware repair. |
| `semantic_mismatch` | `missing_cte_or_window` | 1 | 1 | `VNR_UH_029` | Add CTE/Window examples to error-focused D2 dataset and explicit window intent in Query Plan. |
| `temporal_logic` | `extract_vs_date_trunc` | 1 | 1 | `VNR_UH_023` | Enforce DATE_TRUNC(...)::date temporal grouping convention in AST Rule 14. |
| `temporal_logic` | `wrong_time_range` | 1 | 1 | `VNR_UH_031` | Add deterministic Vietnamese temporal resolver into Query Plan. |
