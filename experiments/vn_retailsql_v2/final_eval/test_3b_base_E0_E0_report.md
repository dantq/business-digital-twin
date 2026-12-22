# VN-Text2SQL v2 — qwen2.5-coder:3b E0 (test)

- **Splits:** `test`
- **Models:** `qwen2.5-coder:3b`
- **Configs:** `E0`
- **Overall:** `38/78` (`48.72%`, `40` lỗi)
- **Strict EX (SQL):** `26/66` (`39.39%`) · **Valid SQL:** `93.94%` · **Exec Safety Violations:** `0`
- **Deterministic Digest (SHA-256):** `A173165E8231C10522E5FB17B60286CBC347B2E267E772F0AC6527B40C10BB45`

## 1. Phân bố Lỗi theo 12 Nhóm Taxonomy

| Nhóm lỗi | Số lỗi | Tỷ trọng lỗi (%) | Tỷ lệ trên toàn tập (%) | Số họ câu hỏi | Tiểu nhóm nổi bật |
|---|---:|---:|---:|---:|---|
| `schema_linking` | 2 | 5.00% | 2.56% | 2 | `schema_qualification_error` (2) |
| `value_linking` | 2 | 5.00% | 2.56% | 1 | `missing_or_wrong_literal_value` (2) |
| `join_path` | 5 | 12.50% | 6.41% | 5 | `extra_or_fanout_join` (2), `missing_intermediate_join_table` (2), `wrong_join_table` (1) |
| `aggregation` | 4 | 10.00% | 5.13% | 4 | `wrong_agg_function` (4) |
| `group_by` | 8 | 20.00% | 10.26% | 4 | `extra_group_by` (6), `missing_group_by` (2) |
| `temporal_logic` | 6 | 15.00% | 7.69% | 6 | `wrong_time_range` (5), `missing_event_time_join` (1) |
| `business_logic` | 0 | 0.00% | 0.00% | 0 | — |
| `empty_result` | 6 | 15.00% | 7.69% | 2 | `false_empty_result` (6) |
| `sql_syntax` | 0 | 0.00% | 0.00% | 0 | — |
| `semantic_mismatch` | 7 | 17.50% | 8.97% | 5 | `projection_mismatch` (4), `ordering_limit_or_logic_mismatch` (2), `missing_cte_or_window` (1) |
| `ambiguity` | 0 | 0.00% | 0.00% | 0 | — |
| `execution_error` | 0 | 0.00% | 0.00% | 0 | — |

## 2. Tỷ lệ Lỗi theo Model & Cấu hình

| Model :: Config | Tổng | Lỗi | Tỷ lệ lỗi (%) | Strict EX (%) | Valid SQL (%) | Top nhóm lỗi |
|---|---:|---:|---:|---:|---:|---|
| `qwen2.5-coder:3b :: E0` | 78 | 40 | 51.28% | 39.39% | 93.94% | `group_by`:8, `semantic_mismatch`:7, `empty_result`:6, `temporal_logic`:6 |

## 3. Tỷ lệ Lỗi theo Loại Câu hỏi

| Loại câu hỏi | Tổng | Lỗi | Tỷ lệ lỗi (%) | Phân rã nhóm lỗi |
|---|---:|---:|---:|---|
| `aggregation_having` | 12 | 7 | 58.33% | `empty_result`:4, `aggregation`:1, `schema_linking`:1, `semantic_mismatch`:1 |
| `multi_table_join` | 10 | 4 | 40.00% | `group_by`:2, `join_path`:1, `semantic_mismatch`:1 |
| `multiturn_dialogue` | 6 | 3 | 50.00% | `empty_result`:2, `join_path`:1 |
| `safety_and_clarification` | 12 | 0 | 0.00% | — |
| `single_table` | 9 | 4 | 44.44% | `semantic_mismatch`:3, `schema_linking`:1 |
| `subquery_cte_window` | 10 | 10 | 100.00% | `temporal_logic`:4, `group_by`:2, `join_path`:2, `aggregation`:1, `semantic_mismatch`:1 |
| `temporal_queries` | 8 | 8 | 100.00% | `group_by`:3, `temporal_logic`:2, `value_linking`:2, `aggregation`:1 |
| `vietnamese_business_rules` | 11 | 4 | 36.36% | `aggregation`:1, `group_by`:1, `join_path`:1, `semantic_mismatch`:1 |

## 4. Top Nguyên nhân Cần Ưu tiên Khắc phục

| Hạng | Nhóm lỗi | Số lỗi | Họ câu hỏi | Độ khó | Rủi ro regression | Điểm ưu tiên | Tiểu nhóm chính |
|---:|---|---:|---:|---|---|---:|---|
| 1 | `group_by` | 8 | 4 | low | low | 13.44 | `extra_group_by`, `missing_group_by` |
| 2 | `temporal_logic` | 6 | 6 | low | low | 12.00 | `wrong_time_range`, `missing_event_time_join` |
| 3 | `semantic_mismatch` | 7 | 5 | high | medium | 10.50 | `projection_mismatch`, `ordering_limit_or_logic_mismatch`, `missing_cte_or_window` |
| 4 | `empty_result` | 6 | 2 | medium | medium | 9.00 | `false_empty_result` |
| 5 | `join_path` | 5 | 5 | medium | medium | 9.00 | `extra_or_fanout_join`, `missing_intermediate_join_table`, `wrong_join_table` |
| 6 | `aggregation` | 4 | 4 | medium | low | 6.44 | `wrong_agg_function` |
| 7 | `schema_linking` | 2 | 2 | medium | low | 3.00 | `schema_qualification_error` |
| 8 | `value_linking` | 2 | 1 | low | low | 2.86 | `missing_or_wrong_literal_value` |

## 5. Các Cụm Lỗi Lặp lại (Recurring Patterns)

| Nhóm lỗi | Tiểu nhóm | Số lần | Họ câu hỏi | Mã mẫu (tối đa 6) | Giả thuyết khắc phục |
|---|---|---:|---:|---|---|
| `empty_result` | `false_empty_result` | 6 | 2 | `VNR_AG_157`, `VNR_AG_158`, `VNR_AG_159`, `VNR_AG_160`, `VNR_MT_350`, `VNR_MT_351` | Verify entity value links, date bounds, and join conditions via Result Verifier. |
| `group_by` | `extra_group_by` | 6 | 3 | `VNR_CW_270`, `VNR_CW_272`, `VNR_MJ_069`, `VNR_TP_207`, `VNR_TP_208`, `VNR_TP_209` | Enforce Plan-SQL GROUP BY consistency check via SQLGlot AST. |
| `temporal_logic` | `wrong_time_range` | 5 | 5 | `VNR_CW_247`, `VNR_CW_274`, `VNR_CW_280`, `VNR_TP_210`, `VNR_TP_220` | Add deterministic Vietnamese temporal resolver into Query Plan. |
| `aggregation` | `wrong_agg_function` | 4 | 4 | `VNR_AG_178`, `VNR_BR_314`, `VNR_CW_262`, `VNR_TP_228` | Validate aggregation operator against Query Plan metric specification. |
| `semantic_mismatch` | `projection_mismatch` | 4 | 2 | `VNR_BR_299`, `VNR_ST_006`, `VNR_ST_007`, `VNR_ST_008` | Enforce required identifier/dimension columns in Query Plan output specification. |
| `group_by` | `missing_group_by` | 2 | 2 | `VNR_BR_300`, `VNR_MJ_070` | Enforce Plan-SQL GROUP BY consistency check via SQLGlot AST. |
| `join_path` | `extra_or_fanout_join` | 2 | 2 | `VNR_CW_260`, `VNR_CW_276` | Score FK join paths with fan-out awareness and validate required_tables against Query Plan. |
| `join_path` | `missing_intermediate_join_table` | 2 | 2 | `VNR_MJ_116`, `VNR_MT_352` | Inject explicit multi-hop FK join path hints and validate join coverage against Query Plan. |
| `schema_linking` | `schema_qualification_error` | 2 | 2 | `VNR_AG_180`, `VNR_ST_016` | Strengthen column-level schema grounding and schema-aware repair. |
| `semantic_mismatch` | `ordering_limit_or_logic_mismatch` | 2 | 2 | `VNR_AG_167`, `VNR_MJ_071` | Inspect ORDER BY, LIMIT, HAVING, and join predicates via Plan-SQL consistency checks. |
| `value_linking` | `missing_or_wrong_literal_value` | 2 | 1 | `VNR_TP_217`, `VNR_TP_218` | Ground literal values and thresholds in EntityValueLinker and validate filters against Query Plan. |
| `join_path` | `wrong_join_table` | 1 | 1 | `VNR_BR_336` | Score FK join paths with fan-out awareness and validate required_tables against Query Plan. |
| `semantic_mismatch` | `missing_cte_or_window` | 1 | 1 | `VNR_CW_264` | Add CTE/Window examples to error-focused D2 dataset and explicit window intent in Query Plan. |
| `temporal_logic` | `missing_event_time_join` | 1 | 1 | `VNR_CW_279` | Enforce event-time join requirement in Query Plan and AST Rule 12. |
