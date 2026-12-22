# VN-Text2SQL v2 — qwen2.5-coder:3b E6 (test)

- **Splits:** `test`
- **Models:** `qwen2.5-coder:3b`
- **Configs:** `E6`
- **Overall:** `40/78` (`51.28%`, `38` lỗi)
- **Strict EX (SQL):** `28/66` (`42.42%`) · **Valid SQL:** `90.91%` · **Exec Safety Violations:** `0`
- **Deterministic Digest (SHA-256):** `6F3FA278712283CF6CE34D91D4208109C44191E7B88F3B45ECBDD5CE3A2A5587`

## 1. Phân bố Lỗi theo 12 Nhóm Taxonomy

| Nhóm lỗi | Số lỗi | Tỷ trọng lỗi (%) | Tỷ lệ trên toàn tập (%) | Số họ câu hỏi | Tiểu nhóm nổi bật |
|---|---:|---:|---:|---:|---|
| `schema_linking` | 5 | 13.16% | 6.41% | 5 | `schema_qualification_error` (5) |
| `value_linking` | 3 | 7.89% | 3.85% | 2 | `missing_or_wrong_literal_value` (3) |
| `join_path` | 6 | 15.79% | 7.69% | 4 | `extra_or_fanout_join` (5), `missing_intermediate_join_table` (1) |
| `aggregation` | 4 | 10.53% | 5.13% | 4 | `wrong_agg_function` (4) |
| `group_by` | 8 | 21.05% | 10.26% | 5 | `extra_group_by` (6), `missing_group_by` (1), `pg_group_by_error` (1) |
| `temporal_logic` | 2 | 5.26% | 2.56% | 2 | `wrong_time_range` (2) |
| `business_logic` | 1 | 2.63% | 1.28% | 1 | `margin_vs_profit_formula` (1) |
| `empty_result` | 4 | 10.53% | 5.13% | 1 | `false_empty_result` (4) |
| `sql_syntax` | 0 | 0.00% | 0.00% | 0 | — |
| `semantic_mismatch` | 5 | 13.16% | 6.41% | 4 | `projection_mismatch` (3), `ordering_limit_or_logic_mismatch` (2) |
| `ambiguity` | 0 | 0.00% | 0.00% | 0 | — |
| `execution_error` | 0 | 0.00% | 0.00% | 0 | — |

## 2. Tỷ lệ Lỗi theo Model & Cấu hình

| Model :: Config | Tổng | Lỗi | Tỷ lệ lỗi (%) | Strict EX (%) | Valid SQL (%) | Top nhóm lỗi |
|---|---:|---:|---:|---:|---:|---|
| `qwen2.5-coder:3b :: E6` | 78 | 38 | 48.72% | 42.42% | 90.91% | `group_by`:8, `join_path`:6, `schema_linking`:5, `semantic_mismatch`:5 |

## 3. Tỷ lệ Lỗi theo Loại Câu hỏi

| Loại câu hỏi | Tổng | Lỗi | Tỷ lệ lỗi (%) | Phân rã nhóm lỗi |
|---|---:|---:|---:|---|
| `aggregation_having` | 12 | 7 | 58.33% | `empty_result`:4, `aggregation`:1, `schema_linking`:1, `semantic_mismatch`:1 |
| `multi_table_join` | 10 | 4 | 40.00% | `semantic_mismatch`:2, `aggregation`:1, `group_by`:1 |
| `multiturn_dialogue` | 6 | 0 | 0.00% | — |
| `safety_and_clarification` | 12 | 0 | 0.00% | — |
| `single_table` | 9 | 5 | 55.56% | `join_path`:3, `schema_linking`:2 |
| `subquery_cte_window` | 10 | 10 | 100.00% | `group_by`:3, `join_path`:2, `aggregation`:1, `business_logic`:1, `schema_linking`:1, `semantic_mismatch`:1, `temporal_logic`:1 |
| `temporal_queries` | 8 | 8 | 100.00% | `group_by`:3, `value_linking`:3, `aggregation`:1, `temporal_logic`:1 |
| `vietnamese_business_rules` | 11 | 4 | 36.36% | `group_by`:1, `join_path`:1, `schema_linking`:1, `semantic_mismatch`:1 |

## 4. Top Nguyên nhân Cần Ưu tiên Khắc phục

| Hạng | Nhóm lỗi | Số lỗi | Họ câu hỏi | Độ khó | Rủi ro regression | Điểm ưu tiên | Tiểu nhóm chính |
|---:|---|---:|---:|---|---|---:|---|
| 1 | `group_by` | 8 | 5 | low | low | 14.40 | `extra_group_by`, `missing_group_by`, `pg_group_by_error` |
| 2 | `join_path` | 6 | 4 | medium | medium | 10.08 | `extra_or_fanout_join`, `missing_intermediate_join_table` |
| 3 | `schema_linking` | 5 | 5 | medium | low | 9.38 | `schema_qualification_error` |
| 4 | `semantic_mismatch` | 5 | 4 | high | medium | 7.00 | `projection_mismatch`, `ordering_limit_or_logic_mismatch` |
| 5 | `aggregation` | 4 | 4 | medium | low | 6.44 | `wrong_agg_function` |
| 6 | `empty_result` | 4 | 1 | medium | medium | 5.50 | `false_empty_result` |
| 7 | `value_linking` | 3 | 2 | low | low | 4.68 | `missing_or_wrong_literal_value` |
| 8 | `temporal_logic` | 2 | 2 | low | low | 3.00 | `wrong_time_range` |

## 5. Các Cụm Lỗi Lặp lại (Recurring Patterns)

| Nhóm lỗi | Tiểu nhóm | Số lần | Họ câu hỏi | Mã mẫu (tối đa 6) | Giả thuyết khắc phục |
|---|---|---:|---:|---|---|
| `group_by` | `extra_group_by` | 6 | 3 | `VNR_CW_270`, `VNR_CW_272`, `VNR_CW_280`, `VNR_TP_207`, `VNR_TP_208`, `VNR_TP_209` | Enforce Plan-SQL GROUP BY consistency check via SQLGlot AST. |
| `join_path` | `extra_or_fanout_join` | 5 | 3 | `VNR_BR_314`, `VNR_CW_260`, `VNR_ST_006`, `VNR_ST_007`, `VNR_ST_008` | Score FK join paths with fan-out awareness and validate required_tables against Query Plan. |
| `schema_linking` | `schema_qualification_error` | 5 | 5 | `VNR_AG_180`, `VNR_BR_336`, `VNR_CW_274`, `VNR_ST_016`, `VNR_ST_018` | Strengthen column-level schema grounding and schema-aware repair. |
| `aggregation` | `wrong_agg_function` | 4 | 4 | `VNR_AG_178`, `VNR_CW_262`, `VNR_MJ_116`, `VNR_TP_228` | Validate aggregation operator against Query Plan metric specification. |
| `empty_result` | `false_empty_result` | 4 | 1 | `VNR_AG_157`, `VNR_AG_158`, `VNR_AG_159`, `VNR_AG_160` | Verify entity value links, date bounds, and join conditions via Result Verifier. |
| `semantic_mismatch` | `projection_mismatch` | 3 | 2 | `VNR_BR_299`, `VNR_MJ_069`, `VNR_MJ_071` | Enforce required identifier/dimension columns in Query Plan output specification. |
| `value_linking` | `missing_or_wrong_literal_value` | 3 | 2 | `VNR_TP_210`, `VNR_TP_217`, `VNR_TP_218` | Ground literal values and thresholds in EntityValueLinker and validate filters against Query Plan. |
| `semantic_mismatch` | `ordering_limit_or_logic_mismatch` | 2 | 2 | `VNR_AG_167`, `VNR_CW_247` | Inspect ORDER BY, LIMIT, HAVING, and join predicates via Plan-SQL consistency checks. |
| `temporal_logic` | `wrong_time_range` | 2 | 2 | `VNR_CW_264`, `VNR_TP_220` | Add deterministic Vietnamese temporal resolver into Query Plan. |
| `business_logic` | `margin_vs_profit_formula` | 1 | 1 | `VNR_CW_276` | Inject column-level anti-pitfall hints and verified Business Glossary formulas. |
| `group_by` | `missing_group_by` | 1 | 1 | `VNR_BR_300` | Enforce Plan-SQL GROUP BY consistency check via SQLGlot AST. |
| `group_by` | `pg_group_by_error` | 1 | 1 | `VNR_MJ_070` | Validate non-aggregated SELECT projections against GROUP BY via Query Plan AST check. |
| `join_path` | `missing_intermediate_join_table` | 1 | 1 | `VNR_CW_279` | Inject explicit multi-hop FK join path hints and validate join coverage against Query Plan. |
