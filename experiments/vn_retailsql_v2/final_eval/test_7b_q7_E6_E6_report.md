# VN-Text2SQL v2 — vn-text2sql-7b-v2:latest E6 (test)

- **Splits:** `test`
- **Models:** `vn-text2sql-7b-v2:latest`
- **Configs:** `E6`
- **Overall:** `51/78` (`65.38%`, `27` lỗi)
- **Strict EX (SQL):** `39/66` (`59.09%`) · **Valid SQL:** `93.94%` · **Exec Safety Violations:** `0`
- **Deterministic Digest (SHA-256):** `504445610695E42DAF44AB64735978345510E6236E7319973D6D057591B3BCF5`

## 1. Phân bố Lỗi theo 12 Nhóm Taxonomy

| Nhóm lỗi | Số lỗi | Tỷ trọng lỗi (%) | Tỷ lệ trên toàn tập (%) | Số họ câu hỏi | Tiểu nhóm nổi bật |
|---|---:|---:|---:|---:|---|
| `schema_linking` | 2 | 7.41% | 2.56% | 2 | `schema_qualification_error` (2) |
| `value_linking` | 4 | 14.81% | 5.13% | 2 | `missing_or_wrong_literal_value` (4) |
| `join_path` | 2 | 7.41% | 2.56% | 2 | `extra_or_fanout_join` (1), `missing_intermediate_join_table` (1) |
| `aggregation` | 2 | 7.41% | 2.56% | 2 | `wrong_agg_function` (2) |
| `group_by` | 5 | 18.52% | 6.41% | 3 | `extra_group_by` (3), `missing_group_by` (2) |
| `temporal_logic` | 2 | 7.41% | 2.56% | 2 | `wrong_time_range` (2) |
| `business_logic` | 0 | 0.00% | 0.00% | 0 | — |
| `empty_result` | 0 | 0.00% | 0.00% | 0 | — |
| `sql_syntax` | 0 | 0.00% | 0.00% | 0 | — |
| `semantic_mismatch` | 8 | 29.63% | 10.26% | 5 | `projection_mismatch` (5), `ordering_limit_or_logic_mismatch` (3) |
| `ambiguity` | 0 | 0.00% | 0.00% | 0 | — |
| `execution_error` | 2 | 7.41% | 2.56% | 2 | `db_error` (1), `disallowed_construct` (1) |

## 2. Tỷ lệ Lỗi theo Model & Cấu hình

| Model :: Config | Tổng | Lỗi | Tỷ lệ lỗi (%) | Strict EX (%) | Valid SQL (%) | Top nhóm lỗi |
|---|---:|---:|---:|---:|---:|---|
| `vn-text2sql-7b-v2:latest :: E6` | 78 | 27 | 34.62% | 59.09% | 93.94% | `semantic_mismatch`:8, `group_by`:5, `value_linking`:4, `aggregation`:2 |

## 3. Tỷ lệ Lỗi theo Loại Câu hỏi

| Loại câu hỏi | Tổng | Lỗi | Tỷ lệ lỗi (%) | Phân rã nhóm lỗi |
|---|---:|---:|---:|---|
| `aggregation_having` | 12 | 2 | 16.67% | `aggregation`:1, `schema_linking`:1 |
| `multi_table_join` | 10 | 5 | 50.00% | `semantic_mismatch`:3, `aggregation`:1, `value_linking`:1 |
| `multiturn_dialogue` | 6 | 1 | 16.67% | `semantic_mismatch`:1 |
| `safety_and_clarification` | 12 | 0 | 0.00% | — |
| `single_table` | 9 | 1 | 11.11% | `semantic_mismatch`:1 |
| `subquery_cte_window` | 10 | 9 | 90.00% | `group_by`:3, `execution_error`:2, `join_path`:2, `semantic_mismatch`:2 |
| `temporal_queries` | 8 | 4 | 50.00% | `value_linking`:3, `temporal_logic`:1 |
| `vietnamese_business_rules` | 11 | 5 | 45.45% | `group_by`:2, `schema_linking`:1, `semantic_mismatch`:1, `temporal_logic`:1 |

## 4. Top Nguyên nhân Cần Ưu tiên Khắc phục

| Hạng | Nhóm lỗi | Số lỗi | Họ câu hỏi | Độ khó | Rủi ro regression | Điểm ưu tiên | Tiểu nhóm chính |
|---:|---|---:|---:|---|---|---:|---|
| 1 | `semantic_mismatch` | 8 | 5 | high | medium | 12.00 | `projection_mismatch`, `ordering_limit_or_logic_mismatch` |
| 2 | `group_by` | 5 | 3 | low | low | 7.80 | `extra_group_by`, `missing_group_by` |
| 3 | `value_linking` | 4 | 2 | low | low | 6.24 | `missing_or_wrong_literal_value` |
| 4 | `schema_linking` | 2 | 2 | medium | low | 3.00 | `schema_qualification_error` |
| 5 | `temporal_logic` | 2 | 2 | low | low | 3.00 | `wrong_time_range` |
| 6 | `join_path` | 2 | 2 | medium | medium | 2.88 | `extra_or_fanout_join`, `missing_intermediate_join_table` |
| 7 | `aggregation` | 2 | 2 | medium | low | 2.76 | `wrong_agg_function` |
| 8 | `execution_error` | 2 | 2 | medium | low | 2.76 | `db_error`, `disallowed_construct` |

## 5. Các Cụm Lỗi Lặp lại (Recurring Patterns)

| Nhóm lỗi | Tiểu nhóm | Số lần | Họ câu hỏi | Mã mẫu (tối đa 6) | Giả thuyết khắc phục |
|---|---|---:|---:|---|---|
| `semantic_mismatch` | `projection_mismatch` | 5 | 3 | `VNR_BR_299`, `VNR_MJ_069`, `VNR_MJ_070`, `VNR_MJ_071`, `VNR_ST_016` | Enforce required identifier/dimension columns in Query Plan output specification. |
| `value_linking` | `missing_or_wrong_literal_value` | 4 | 2 | `VNR_MJ_116`, `VNR_TP_207`, `VNR_TP_208`, `VNR_TP_209` | Ground literal values and thresholds in EntityValueLinker and validate filters against Query Plan. |
| `group_by` | `extra_group_by` | 3 | 1 | `VNR_CW_270`, `VNR_CW_274`, `VNR_CW_276` | Enforce Plan-SQL GROUP BY consistency check via SQLGlot AST. |
| `semantic_mismatch` | `ordering_limit_or_logic_mismatch` | 3 | 2 | `VNR_CW_260`, `VNR_CW_262`, `VNR_MT_351` | Inspect ORDER BY, LIMIT, HAVING, and join predicates via Plan-SQL consistency checks. |
| `aggregation` | `wrong_agg_function` | 2 | 2 | `VNR_AG_178`, `VNR_MJ_109` | Validate aggregation operator against Query Plan metric specification. |
| `group_by` | `missing_group_by` | 2 | 2 | `VNR_BR_300`, `VNR_BR_314` | Enforce Plan-SQL GROUP BY consistency check via SQLGlot AST. |
| `schema_linking` | `schema_qualification_error` | 2 | 2 | `VNR_AG_180`, `VNR_BR_336` | Strengthen column-level schema grounding and schema-aware repair. |
| `temporal_logic` | `wrong_time_range` | 2 | 2 | `VNR_BR_298`, `VNR_TP_220` | Add deterministic Vietnamese temporal resolver into Query Plan. |
| `execution_error` | `db_error` | 1 | 1 | `VNR_CW_264` | Add typed repair strategy (type cast check, slow-view avoidance, permission-safe rewrite). |
| `execution_error` | `disallowed_construct` | 1 | 1 | `VNR_CW_272` | Add typed repair strategy (type cast check, slow-view avoidance, permission-safe rewrite). |
| `join_path` | `extra_or_fanout_join` | 1 | 1 | `VNR_CW_280` | Score FK join paths with fan-out awareness and validate required_tables against Query Plan. |
| `join_path` | `missing_intermediate_join_table` | 1 | 1 | `VNR_CW_279` | Inject explicit multi-hop FK join path hints and validate join coverage against Query Plan. |
