# VN-Text2SQL v2 — vn-text2sql-3b-v2:latest E6 (test)

- **Splits:** `test`
- **Models:** `vn-text2sql-3b-v2:latest`
- **Configs:** `E6`
- **Overall:** `39/78` (`50.00%`, `39` lỗi)
- **Strict EX (SQL):** `27/66` (`40.91%`) · **Valid SQL:** `86.36%` · **Exec Safety Violations:** `0`
- **Deterministic Digest (SHA-256):** `BFC9BBD6678739165D1630B79D190BC25B3436F26B57F311A50A39108BABD721`

## 1. Phân bố Lỗi theo 12 Nhóm Taxonomy

| Nhóm lỗi | Số lỗi | Tỷ trọng lỗi (%) | Tỷ lệ trên toàn tập (%) | Số họ câu hỏi | Tiểu nhóm nổi bật |
|---|---:|---:|---:|---:|---|
| `schema_linking` | 6 | 15.38% | 7.69% | 5 | `schema_qualification_error` (6) |
| `value_linking` | 0 | 0.00% | 0.00% | 0 | — |
| `join_path` | 7 | 17.95% | 8.97% | 5 | `extra_or_fanout_join` (5), `missing_intermediate_join_table` (2) |
| `aggregation` | 4 | 10.26% | 5.13% | 3 | `wrong_agg_function` (4) |
| `group_by` | 3 | 7.69% | 3.85% | 2 | `extra_group_by` (2), `missing_group_by` (1) |
| `temporal_logic` | 2 | 5.13% | 2.56% | 2 | `wrong_time_range` (2) |
| `business_logic` | 1 | 2.56% | 1.28% | 1 | `margin_vs_profit_formula` (1) |
| `empty_result` | 6 | 15.38% | 7.69% | 3 | `false_empty_result` (6) |
| `sql_syntax` | 0 | 0.00% | 0.00% | 0 | — |
| `semantic_mismatch` | 8 | 20.51% | 10.26% | 6 | `projection_mismatch` (6), `missing_cte_or_window` (1), `ordering_limit_or_logic_mismatch` (1) |
| `ambiguity` | 0 | 0.00% | 0.00% | 0 | — |
| `execution_error` | 2 | 5.13% | 2.56% | 2 | `disallowed_construct` (1), `type_mismatch` (1) |

## 2. Tỷ lệ Lỗi theo Model & Cấu hình

| Model :: Config | Tổng | Lỗi | Tỷ lệ lỗi (%) | Strict EX (%) | Valid SQL (%) | Top nhóm lỗi |
|---|---:|---:|---:|---:|---:|---|
| `vn-text2sql-3b-v2:latest :: E6` | 78 | 39 | 50.00% | 40.91% | 86.36% | `semantic_mismatch`:8, `join_path`:7, `empty_result`:6, `schema_linking`:6 |

## 3. Tỷ lệ Lỗi theo Loại Câu hỏi

| Loại câu hỏi | Tổng | Lỗi | Tỷ lệ lỗi (%) | Phân rã nhóm lỗi |
|---|---:|---:|---:|---|
| `aggregation_having` | 12 | 7 | 58.33% | `empty_result`:4, `aggregation`:1, `schema_linking`:1, `semantic_mismatch`:1 |
| `multi_table_join` | 10 | 5 | 50.00% | `semantic_mismatch`:3, `aggregation`:1, `join_path`:1 |
| `multiturn_dialogue` | 6 | 3 | 50.00% | `join_path`:2, `empty_result`:1 |
| `safety_and_clarification` | 12 | 0 | 0.00% | — |
| `single_table` | 9 | 5 | 55.56% | `join_path`:2, `execution_error`:1, `schema_linking`:1, `semantic_mismatch`:1 |
| `subquery_cte_window` | 10 | 10 | 100.00% | `schema_linking`:3, `aggregation`:2, `semantic_mismatch`:2, `business_logic`:1, `execution_error`:1, `join_path`:1 |
| `temporal_queries` | 8 | 4 | 50.00% | `group_by`:2, `empty_result`:1, `temporal_logic`:1 |
| `vietnamese_business_rules` | 11 | 5 | 45.45% | `group_by`:1, `join_path`:1, `schema_linking`:1, `semantic_mismatch`:1, `temporal_logic`:1 |

## 4. Top Nguyên nhân Cần Ưu tiên Khắc phục

| Hạng | Nhóm lỗi | Số lỗi | Họ câu hỏi | Độ khó | Rủi ro regression | Điểm ưu tiên | Tiểu nhóm chính |
|---:|---|---:|---:|---|---|---:|---|
| 1 | `semantic_mismatch` | 8 | 6 | high | medium | 12.80 | `projection_mismatch`, `missing_cte_or_window`, `ordering_limit_or_logic_mismatch` |
| 2 | `join_path` | 7 | 5 | medium | medium | 12.60 | `extra_or_fanout_join`, `missing_intermediate_join_table` |
| 3 | `schema_linking` | 6 | 5 | medium | low | 11.25 | `schema_qualification_error` |
| 4 | `empty_result` | 6 | 3 | medium | medium | 9.75 | `false_empty_result` |
| 5 | `aggregation` | 4 | 3 | medium | low | 5.98 | `wrong_agg_function` |
| 6 | `group_by` | 3 | 2 | low | low | 4.32 | `extra_group_by`, `missing_group_by` |
| 7 | `temporal_logic` | 2 | 2 | low | low | 3.00 | `wrong_time_range` |
| 8 | `execution_error` | 2 | 2 | medium | low | 2.76 | `disallowed_construct`, `type_mismatch` |

## 5. Các Cụm Lỗi Lặp lại (Recurring Patterns)

| Nhóm lỗi | Tiểu nhóm | Số lần | Họ câu hỏi | Mã mẫu (tối đa 6) | Giả thuyết khắc phục |
|---|---|---:|---:|---|---|
| `empty_result` | `false_empty_result` | 6 | 3 | `VNR_AG_157`, `VNR_AG_158`, `VNR_AG_159`, `VNR_AG_160`, `VNR_MT_352`, `VNR_TP_220` | Verify entity value links, date bounds, and join conditions via Result Verifier. |
| `schema_linking` | `schema_qualification_error` | 6 | 5 | `VNR_AG_180`, `VNR_BR_336`, `VNR_CW_247`, `VNR_CW_272`, `VNR_CW_274`, `VNR_ST_002` | Strengthen column-level schema grounding and schema-aware repair. |
| `semantic_mismatch` | `projection_mismatch` | 6 | 4 | `VNR_AG_167`, `VNR_BR_299`, `VNR_MJ_069`, `VNR_MJ_070`, `VNR_MJ_071`, `VNR_ST_006` | Enforce required identifier/dimension columns in Query Plan output specification. |
| `join_path` | `extra_or_fanout_join` | 5 | 3 | `VNR_BR_314`, `VNR_MT_350`, `VNR_MT_351`, `VNR_ST_007`, `VNR_ST_008` | Score FK join paths with fan-out awareness and validate required_tables against Query Plan. |
| `aggregation` | `wrong_agg_function` | 4 | 3 | `VNR_AG_178`, `VNR_CW_260`, `VNR_CW_262`, `VNR_MJ_109` | Validate aggregation operator against Query Plan metric specification. |
| `group_by` | `extra_group_by` | 2 | 1 | `VNR_TP_217`, `VNR_TP_218` | Enforce Plan-SQL GROUP BY consistency check via SQLGlot AST. |
| `join_path` | `missing_intermediate_join_table` | 2 | 2 | `VNR_CW_279`, `VNR_MJ_116` | Inject explicit multi-hop FK join path hints and validate join coverage against Query Plan. |
| `temporal_logic` | `wrong_time_range` | 2 | 2 | `VNR_BR_305`, `VNR_TP_210` | Add deterministic Vietnamese temporal resolver into Query Plan. |
| `business_logic` | `margin_vs_profit_formula` | 1 | 1 | `VNR_CW_276` | Inject column-level anti-pitfall hints and verified Business Glossary formulas. |
| `execution_error` | `disallowed_construct` | 1 | 1 | `VNR_CW_270` | Add typed repair strategy (type cast check, slow-view avoidance, permission-safe rewrite). |
| `execution_error` | `type_mismatch` | 1 | 1 | `VNR_ST_016` | Add typed repair strategy (type cast check, slow-view avoidance, permission-safe rewrite). |
| `group_by` | `missing_group_by` | 1 | 1 | `VNR_BR_300` | Enforce Plan-SQL GROUP BY consistency check via SQLGlot AST. |
| `semantic_mismatch` | `missing_cte_or_window` | 1 | 1 | `VNR_CW_280` | Add CTE/Window examples to error-focused D2 dataset and explicit window intent in Query Plan. |
| `semantic_mismatch` | `ordering_limit_or_logic_mismatch` | 1 | 1 | `VNR_CW_264` | Inspect ORDER BY, LIMIT, HAVING, and join predicates via Plan-SQL consistency checks. |
