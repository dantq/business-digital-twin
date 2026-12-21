# VN-Text2SQL v2 — qwen2.5-coder:3b E0 (holdout_unseen)

- **Splits:** `holdout_unseen`
- **Models:** `qwen2.5-coder:3b`
- **Configs:** `E0`
- **Overall:** `25/48` (`52.08%`, `23` lỗi)
- **Strict EX (SQL):** `19/40` (`47.50%`) · **Valid SQL:** `95.00%` · **Exec Safety Violations:** `0`
- **Deterministic Digest (SHA-256):** `DB58455845F08B78FF0DFA60FECA58FD568401468EDFFDA6C6A9686051B5ACE7`

## 1. Phân bố Lỗi theo 12 Nhóm Taxonomy

| Nhóm lỗi | Số lỗi | Tỷ trọng lỗi (%) | Tỷ lệ trên toàn tập (%) | Số họ câu hỏi | Tiểu nhóm nổi bật |
|---|---:|---:|---:|---:|---|
| `schema_linking` | 1 | 4.35% | 2.08% | 1 | `retrieval_missed_table` (1) |
| `value_linking` | 1 | 4.35% | 2.08% | 1 | `missing_or_wrong_literal_value` (1) |
| `join_path` | 4 | 17.39% | 8.33% | 4 | `extra_or_fanout_join` (3), `wrong_join_table` (1) |
| `aggregation` | 0 | 0.00% | 0.00% | 0 | — |
| `group_by` | 3 | 13.04% | 6.25% | 3 | `extra_group_by` (2), `missing_group_by` (1) |
| `temporal_logic` | 5 | 21.74% | 10.42% | 5 | `wrong_time_range` (4), `extract_vs_date_trunc` (1) |
| `business_logic` | 2 | 8.70% | 4.17% | 1 | `missing_gross_profit_formula` (2) |
| `empty_result` | 2 | 8.70% | 4.17% | 2 | `false_empty_result` (2) |
| `sql_syntax` | 0 | 0.00% | 0.00% | 0 | — |
| `semantic_mismatch` | 1 | 4.35% | 2.08% | 1 | `missing_cte_or_window` (1) |
| `ambiguity` | 4 | 17.39% | 8.33% | 4 | `missed_clarification` (2), `false_clarification` (1), `false_safety_refusal` (1) |
| `execution_error` | 0 | 0.00% | 0.00% | 0 | — |

## 2. Tỷ lệ Lỗi theo Model & Cấu hình

| Model :: Config | Tổng | Lỗi | Tỷ lệ lỗi (%) | Strict EX (%) | Valid SQL (%) | Top nhóm lỗi |
|---|---:|---:|---:|---:|---:|---|
| `qwen2.5-coder:3b :: E0` | 48 | 23 | 47.92% | 47.50% | 95.00% | `temporal_logic`:5, `ambiguity`:4, `join_path`:4, `group_by`:3 |

## 3. Tỷ lệ Lỗi theo Loại Câu hỏi

| Loại câu hỏi | Tổng | Lỗi | Tỷ lệ lỗi (%) | Phân rã nhóm lỗi |
|---|---:|---:|---:|---|
| `aggregation_having` | 6 | 4 | 66.67% | `empty_result`:2, `join_path`:2 |
| `multi_table_join` | 6 | 2 | 33.33% | `join_path`:1, `schema_linking`:1 |
| `multiturn_dialogue` | 6 | 3 | 50.00% | `business_logic`:2, `group_by`:1 |
| `safety_and_clarification` | 8 | 2 | 25.00% | `ambiguity`:2 |
| `single_table` | 6 | 2 | 33.33% | `join_path`:1, `temporal_logic`:1 |
| `subquery_cte_window` | 5 | 3 | 60.00% | `group_by`:1, `semantic_mismatch`:1, `temporal_logic`:1 |
| `temporal_queries` | 6 | 5 | 83.33% | `temporal_logic`:3, `ambiguity`:1, `group_by`:1 |
| `vietnamese_business_rules` | 5 | 2 | 40.00% | `ambiguity`:1, `value_linking`:1 |

## 4. Top Nguyên nhân Cần Ưu tiên Khắc phục

| Hạng | Nhóm lỗi | Số lỗi | Họ câu hỏi | Độ khó | Rủi ro regression | Điểm ưu tiên | Tiểu nhóm chính |
|---:|---|---:|---:|---|---|---:|---|
| 1 | `temporal_logic` | 5 | 5 | low | low | 9.38 | `wrong_time_range`, `extract_vs_date_trunc` |
| 2 | `join_path` | 4 | 4 | medium | medium | 6.72 | `extra_or_fanout_join`, `wrong_join_table` |
| 3 | `ambiguity` | 4 | 4 | medium | medium | 5.88 | `missed_clarification`, `false_clarification`, `false_safety_refusal` |
| 4 | `group_by` | 3 | 3 | low | low | 4.68 | `extra_group_by`, `missing_group_by` |
| 5 | `empty_result` | 2 | 2 | medium | medium | 3.00 | `false_empty_result` |
| 6 | `business_logic` | 2 | 1 | medium | low | 2.86 | `missing_gross_profit_formula` |
| 7 | `value_linking` | 1 | 1 | low | low | 1.43 | `missing_or_wrong_literal_value` |
| 8 | `schema_linking` | 1 | 1 | medium | low | 1.38 | `retrieval_missed_table` |

## 5. Các Cụm Lỗi Lặp lại (Recurring Patterns)

| Nhóm lỗi | Tiểu nhóm | Số lần | Họ câu hỏi | Mã mẫu (tối đa 6) | Giả thuyết khắc phục |
|---|---|---:|---:|---|---|
| `temporal_logic` | `wrong_time_range` | 4 | 4 | `VNR_UH_006`, `VNR_UH_020`, `VNR_UH_022`, `VNR_UH_027` | Add deterministic Vietnamese temporal resolver into Query Plan. |
| `join_path` | `extra_or_fanout_join` | 3 | 3 | `VNR_UH_005`, `VNR_UH_016`, `VNR_UH_017` | Score FK join paths with fan-out awareness and validate required_tables against Query Plan. |
| `ambiguity` | `missed_clarification` | 2 | 2 | `VNR_UH_046`, `VNR_UH_048` | Strengthen ambiguity detector for underspecified metrics, pronouns, or undefined seasons. |
| `business_logic` | `missing_gross_profit_formula` | 2 | 1 | `VNR_UH_036`, `VNR_UH_037` | Inject column-level anti-pitfall hints and verified Business Glossary formulas. |
| `empty_result` | `false_empty_result` | 2 | 2 | `VNR_UH_015`, `VNR_UH_018` | Verify entity value links, date bounds, and join conditions via Result Verifier. |
| `group_by` | `extra_group_by` | 2 | 2 | `VNR_UH_021`, `VNR_UH_025` | Enforce Plan-SQL GROUP BY consistency check via SQLGlot AST. |
| `ambiguity` | `false_clarification` | 1 | 1 | `VNR_UH_024` | Tighten ambiguity trigger conditions when metric and time window are explicit. |
| `ambiguity` | `false_safety_refusal` | 1 | 1 | `VNR_UH_032` | Reduce false-positive refusal patterns in intent_analyzer. |
| `group_by` | `missing_group_by` | 1 | 1 | `VNR_UH_040` | Enforce Plan-SQL GROUP BY consistency check via SQLGlot AST. |
| `join_path` | `wrong_join_table` | 1 | 1 | `VNR_UH_009` | Score FK join paths with fan-out awareness and validate required_tables against Query Plan. |
| `schema_linking` | `retrieval_missed_table` | 1 | 1 | `VNR_UH_012` | Enhance business-aware retrieval and synonym mappings for missed tables. |
| `semantic_mismatch` | `missing_cte_or_window` | 1 | 1 | `VNR_UH_028` | Add CTE/Window examples to error-focused D2 dataset and explicit window intent in Query Plan. |
| `temporal_logic` | `extract_vs_date_trunc` | 1 | 1 | `VNR_UH_023` | Enforce DATE_TRUNC(...)::date temporal grouping convention in AST Rule 14. |
| `value_linking` | `missing_or_wrong_literal_value` | 1 | 1 | `VNR_UH_033` | Ground literal values and thresholds in EntityValueLinker and validate filters against Query Plan. |
