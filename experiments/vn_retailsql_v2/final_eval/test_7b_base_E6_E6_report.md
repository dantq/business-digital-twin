# VN-Text2SQL v2 — qwen2.5-coder:7b E6 (test)

- **Splits:** `test`
- **Models:** `qwen2.5-coder:7b`
- **Configs:** `E6`
- **Overall:** `46/78` (`58.97%`, `32` lỗi)
- **Strict EX (SQL):** `34/66` (`51.52%`) · **Valid SQL:** `95.45%` · **Exec Safety Violations:** `0`
- **Deterministic Digest (SHA-256):** `313E953972090B311A6685C090C0DD186F50A9C2C00D6A43C5026C09DA1E2001`

## 1. Phân bố Lỗi theo 12 Nhóm Taxonomy

| Nhóm lỗi | Số lỗi | Tỷ trọng lỗi (%) | Tỷ lệ trên toàn tập (%) | Số họ câu hỏi | Tiểu nhóm nổi bật |
|---|---:|---:|---:|---:|---|
| `schema_linking` | 2 | 6.25% | 2.56% | 2 | `schema_qualification_error` (2) |
| `value_linking` | 1 | 3.12% | 1.28% | 1 | `missing_or_wrong_literal_value` (1) |
| `join_path` | 7 | 21.88% | 8.97% | 3 | `extra_or_fanout_join` (6), `missing_intermediate_join_table` (1) |
| `aggregation` | 3 | 9.38% | 3.85% | 3 | `wrong_agg_function` (3) |
| `group_by` | 3 | 9.38% | 3.85% | 3 | `missing_group_by` (3) |
| `temporal_logic` | 1 | 3.12% | 1.28% | 1 | `wrong_time_range` (1) |
| `business_logic` | 3 | 9.38% | 3.85% | 2 | `margin_vs_profit_formula` (2), `missing_gross_profit_formula` (1) |
| `empty_result` | 4 | 12.50% | 5.13% | 1 | `false_empty_result` (4) |
| `sql_syntax` | 0 | 0.00% | 0.00% | 0 | — |
| `semantic_mismatch` | 7 | 21.88% | 8.97% | 3 | `projection_mismatch` (4), `ordering_limit_or_logic_mismatch` (3) |
| `ambiguity` | 0 | 0.00% | 0.00% | 0 | — |
| `execution_error` | 1 | 3.12% | 1.28% | 1 | `type_mismatch` (1) |

## 2. Tỷ lệ Lỗi theo Model & Cấu hình

| Model :: Config | Tổng | Lỗi | Tỷ lệ lỗi (%) | Strict EX (%) | Valid SQL (%) | Top nhóm lỗi |
|---|---:|---:|---:|---:|---:|---|
| `qwen2.5-coder:7b :: E6` | 78 | 32 | 41.03% | 51.52% | 95.45% | `join_path`:7, `semantic_mismatch`:7, `empty_result`:4, `aggregation`:3 |

## 3. Tỷ lệ Lỗi theo Loại Câu hỏi

| Loại câu hỏi | Tổng | Lỗi | Tỷ lệ lỗi (%) | Phân rã nhóm lỗi |
|---|---:|---:|---:|---|
| `aggregation_having` | 12 | 7 | 58.33% | `empty_result`:4, `aggregation`:1, `schema_linking`:1, `semantic_mismatch`:1 |
| `multi_table_join` | 10 | 4 | 40.00% | `semantic_mismatch`:3, `group_by`:1 |
| `multiturn_dialogue` | 6 | 3 | 50.00% | `join_path`:3 |
| `safety_and_clarification` | 12 | 0 | 0.00% | — |
| `single_table` | 9 | 4 | 44.44% | `join_path`:3, `execution_error`:1 |
| `subquery_cte_window` | 10 | 4 | 40.00% | `business_logic`:2, `group_by`:1, `join_path`:1 |
| `temporal_queries` | 8 | 6 | 75.00% | `semantic_mismatch`:3, `aggregation`:1, `temporal_logic`:1, `value_linking`:1 |
| `vietnamese_business_rules` | 11 | 4 | 36.36% | `aggregation`:1, `business_logic`:1, `group_by`:1, `schema_linking`:1 |

## 4. Top Nguyên nhân Cần Ưu tiên Khắc phục

| Hạng | Nhóm lỗi | Số lỗi | Họ câu hỏi | Độ khó | Rủi ro regression | Điểm ưu tiên | Tiểu nhóm chính |
|---:|---|---:|---:|---|---|---:|---|
| 1 | `join_path` | 7 | 3 | medium | medium | 10.92 | `extra_or_fanout_join`, `missing_intermediate_join_table` |
| 2 | `semantic_mismatch` | 7 | 3 | high | medium | 9.10 | `projection_mismatch`, `ordering_limit_or_logic_mismatch` |
| 3 | `empty_result` | 4 | 1 | medium | medium | 5.50 | `false_empty_result` |
| 4 | `business_logic` | 3 | 2 | medium | low | 4.68 | `margin_vs_profit_formula`, `missing_gross_profit_formula` |
| 5 | `group_by` | 3 | 3 | low | low | 4.68 | `missing_group_by` |
| 6 | `aggregation` | 3 | 3 | medium | low | 4.49 | `wrong_agg_function` |
| 7 | `schema_linking` | 2 | 2 | medium | low | 3.00 | `schema_qualification_error` |
| 8 | `value_linking` | 1 | 1 | low | low | 1.43 | `missing_or_wrong_literal_value` |

## 5. Các Cụm Lỗi Lặp lại (Recurring Patterns)

| Nhóm lỗi | Tiểu nhóm | Số lần | Họ câu hỏi | Mã mẫu (tối đa 6) | Giả thuyết khắc phục |
|---|---|---:|---:|---|---|
| `join_path` | `extra_or_fanout_join` | 6 | 2 | `VNR_MT_350`, `VNR_MT_351`, `VNR_MT_352`, `VNR_ST_006`, `VNR_ST_007`, `VNR_ST_008` | Score FK join paths with fan-out awareness and validate required_tables against Query Plan. |
| `empty_result` | `false_empty_result` | 4 | 1 | `VNR_AG_157`, `VNR_AG_158`, `VNR_AG_159`, `VNR_AG_160` | Verify entity value links, date bounds, and join conditions via Result Verifier. |
| `semantic_mismatch` | `projection_mismatch` | 4 | 2 | `VNR_AG_167`, `VNR_MJ_069`, `VNR_MJ_070`, `VNR_MJ_071` | Enforce required identifier/dimension columns in Query Plan output specification. |
| `aggregation` | `wrong_agg_function` | 3 | 3 | `VNR_AG_178`, `VNR_BR_314`, `VNR_TP_228` | Validate aggregation operator against Query Plan metric specification. |
| `group_by` | `missing_group_by` | 3 | 3 | `VNR_BR_300`, `VNR_CW_264`, `VNR_MJ_116` | Enforce Plan-SQL GROUP BY consistency check via SQLGlot AST. |
| `semantic_mismatch` | `ordering_limit_or_logic_mismatch` | 3 | 1 | `VNR_TP_207`, `VNR_TP_208`, `VNR_TP_209` | Inspect ORDER BY, LIMIT, HAVING, and join predicates via Plan-SQL consistency checks. |
| `business_logic` | `margin_vs_profit_formula` | 2 | 1 | `VNR_CW_272`, `VNR_CW_274` | Inject column-level anti-pitfall hints and verified Business Glossary formulas. |
| `schema_linking` | `schema_qualification_error` | 2 | 2 | `VNR_AG_180`, `VNR_BR_336` | Strengthen column-level schema grounding and schema-aware repair. |
| `business_logic` | `missing_gross_profit_formula` | 1 | 1 | `VNR_BR_298` | Inject column-level anti-pitfall hints and verified Business Glossary formulas. |
| `execution_error` | `type_mismatch` | 1 | 1 | `VNR_ST_016` | Add typed repair strategy (type cast check, slow-view avoidance, permission-safe rewrite). |
| `join_path` | `missing_intermediate_join_table` | 1 | 1 | `VNR_CW_279` | Inject explicit multi-hop FK join path hints and validate join coverage against Query Plan. |
| `temporal_logic` | `wrong_time_range` | 1 | 1 | `VNR_TP_220` | Add deterministic Vietnamese temporal resolver into Query Plan. |
| `value_linking` | `missing_or_wrong_literal_value` | 1 | 1 | `VNR_TP_210` | Ground literal values and thresholds in EntityValueLinker and validate filters against Query Plan. |
