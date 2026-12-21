# VN-Text2SQL v2 — vn-text2sql-7b-v2:latest E6 (holdout_unseen)

- **Splits:** `holdout_unseen`
- **Models:** `vn-text2sql-7b-v2:latest`
- **Configs:** `E6`
- **Overall:** `28/48` (`58.33%`, `20` lỗi)
- **Strict EX (SQL):** `22/40` (`55.00%`) · **Valid SQL:** `95.00%` · **Exec Safety Violations:** `0`
- **Deterministic Digest (SHA-256):** `C18CF7D9AE692E352F6BE93A04082F3E1C18198C884CC226B1E91D45B247C66A`

## 1. Phân bố Lỗi theo 12 Nhóm Taxonomy

| Nhóm lỗi | Số lỗi | Tỷ trọng lỗi (%) | Tỷ lệ trên toàn tập (%) | Số họ câu hỏi | Tiểu nhóm nổi bật |
|---|---:|---:|---:|---:|---|
| `schema_linking` | 1 | 5.00% | 2.08% | 1 | `retrieval_missed_table` (1) |
| `value_linking` | 0 | 0.00% | 0.00% | 0 | — |
| `join_path` | 7 | 35.00% | 14.58% | 7 | `wrong_join_table` (4), `extra_or_fanout_join` (1), `missing_intermediate_join_table` (1) |
| `aggregation` | 4 | 20.00% | 8.33% | 4 | `wrong_agg_function` (4) |
| `group_by` | 0 | 0.00% | 0.00% | 0 | — |
| `temporal_logic` | 2 | 10.00% | 4.17% | 2 | `extract_vs_date_trunc` (1), `wrong_time_range` (1) |
| `business_logic` | 1 | 5.00% | 2.08% | 1 | `missing_available_stock_formula` (1) |
| `empty_result` | 0 | 0.00% | 0.00% | 0 | — |
| `sql_syntax` | 0 | 0.00% | 0.00% | 0 | — |
| `semantic_mismatch` | 2 | 10.00% | 4.17% | 2 | `ordering_limit_or_logic_mismatch` (2) |
| `ambiguity` | 3 | 15.00% | 6.25% | 3 | `missed_clarification` (2), `false_clarification` (1) |
| `execution_error` | 0 | 0.00% | 0.00% | 0 | — |

## 2. Tỷ lệ Lỗi theo Model & Cấu hình

| Model :: Config | Tổng | Lỗi | Tỷ lệ lỗi (%) | Strict EX (%) | Valid SQL (%) | Top nhóm lỗi |
|---|---:|---:|---:|---:|---:|---|
| `vn-text2sql-7b-v2:latest :: E6` | 48 | 20 | 41.67% | 55.00% | 95.00% | `join_path`:7, `aggregation`:4, `ambiguity`:3, `semantic_mismatch`:2 |

## 3. Tỷ lệ Lỗi theo Loại Câu hỏi

| Loại câu hỏi | Tổng | Lỗi | Tỷ lệ lỗi (%) | Phân rã nhóm lỗi |
|---|---:|---:|---:|---|
| `aggregation_having` | 6 | 2 | 33.33% | `join_path`:2 |
| `multi_table_join` | 6 | 6 | 100.00% | `aggregation`:3, `join_path`:2, `schema_linking`:1 |
| `multiturn_dialogue` | 6 | 1 | 16.67% | `business_logic`:1 |
| `safety_and_clarification` | 8 | 2 | 25.00% | `ambiguity`:2 |
| `single_table` | 6 | 2 | 33.33% | `join_path`:1, `semantic_mismatch`:1 |
| `subquery_cte_window` | 5 | 2 | 40.00% | `join_path`:1, `semantic_mismatch`:1 |
| `temporal_queries` | 6 | 3 | 50.00% | `temporal_logic`:2, `ambiguity`:1 |
| `vietnamese_business_rules` | 5 | 2 | 40.00% | `aggregation`:1, `join_path`:1 |

## 4. Top Nguyên nhân Cần Ưu tiên Khắc phục

| Hạng | Nhóm lỗi | Số lỗi | Họ câu hỏi | Độ khó | Rủi ro regression | Điểm ưu tiên | Tiểu nhóm chính |
|---:|---|---:|---:|---|---|---:|---|
| 1 | `join_path` | 7 | 7 | medium | medium | 14.28 | `wrong_join_table`, `extra_or_fanout_join`, `missing_intermediate_join_table` |
| 2 | `aggregation` | 4 | 4 | medium | low | 6.44 | `wrong_agg_function` |
| 3 | `ambiguity` | 3 | 3 | medium | medium | 4.10 | `missed_clarification`, `false_clarification` |
| 4 | `temporal_logic` | 2 | 2 | low | low | 3.00 | `extract_vs_date_trunc`, `wrong_time_range` |
| 5 | `semantic_mismatch` | 2 | 2 | high | medium | 2.40 | `ordering_limit_or_logic_mismatch` |
| 6 | `business_logic` | 1 | 1 | medium | low | 1.43 | `missing_available_stock_formula` |
| 7 | `schema_linking` | 1 | 1 | medium | low | 1.38 | `retrieval_missed_table` |

## 5. Các Cụm Lỗi Lặp lại (Recurring Patterns)

| Nhóm lỗi | Tiểu nhóm | Số lần | Họ câu hỏi | Mã mẫu (tối đa 6) | Giả thuyết khắc phục |
|---|---|---:|---:|---|---|
| `aggregation` | `wrong_agg_function` | 4 | 4 | `VNR_UH_007`, `VNR_UH_010`, `VNR_UH_011`, `VNR_UH_033` | Validate aggregation operator against Query Plan metric specification. |
| `join_path` | `wrong_join_table` | 4 | 4 | `VNR_UH_009`, `VNR_UH_017`, `VNR_UH_028`, `VNR_UH_032` | Score FK join paths with fan-out awareness and validate required_tables against Query Plan. |
| `ambiguity` | `missed_clarification` | 2 | 2 | `VNR_UH_046`, `VNR_UH_048` | Strengthen ambiguity detector for underspecified metrics, pronouns, or undefined seasons. |
| `semantic_mismatch` | `ordering_limit_or_logic_mismatch` | 2 | 2 | `VNR_UH_005`, `VNR_UH_025` | Inspect ORDER BY, LIMIT, HAVING, and join predicates via Plan-SQL consistency checks. |
| `ambiguity` | `false_clarification` | 1 | 1 | `VNR_UH_024` | Tighten ambiguity trigger conditions when metric and time window are explicit. |
| `business_logic` | `missing_available_stock_formula` | 1 | 1 | `VNR_UH_040` | Inject column-level anti-pitfall hints and verified Business Glossary formulas. |
| `join_path` | `extra_or_fanout_join` | 1 | 1 | `VNR_UH_002` | Score FK join paths with fan-out awareness and validate required_tables against Query Plan. |
| `join_path` | `missing_intermediate_join_table` | 1 | 1 | `VNR_UH_014` | Inject explicit multi-hop FK join path hints and validate join coverage against Query Plan. |
| `join_path` | `missing_join` | 1 | 1 | `VNR_UH_008` | Score FK join paths with fan-out awareness and validate required_tables against Query Plan. |
| `schema_linking` | `retrieval_missed_table` | 1 | 1 | `VNR_UH_012` | Enhance business-aware retrieval and synonym mappings for missed tables. |
| `temporal_logic` | `extract_vs_date_trunc` | 1 | 1 | `VNR_UH_023` | Enforce DATE_TRUNC(...)::date temporal grouping convention in AST Rule 14. |
| `temporal_logic` | `wrong_time_range` | 1 | 1 | `VNR_UH_020` | Add deterministic Vietnamese temporal resolver into Query Plan. |
