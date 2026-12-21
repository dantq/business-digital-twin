# VN-Text2SQL v2 — qwen2.5-coder:7b E0 (test)

- **Splits:** `test`
- **Models:** `qwen2.5-coder:7b`
- **Configs:** `E0`
- **Overall:** `46/78` (`58.97%`, `32` lỗi)
- **Strict EX (SQL):** `34/66` (`51.52%`) · **Valid SQL:** `96.97%` · **Exec Safety Violations:** `0`
- **Deterministic Digest (SHA-256):** `24B29C5EC2DB9DFED2AF0204CAE04B458FC530456095410400698417266E8DE7`

## 1. Phân bố Lỗi theo 12 Nhóm Taxonomy

| Nhóm lỗi | Số lỗi | Tỷ trọng lỗi (%) | Tỷ lệ trên toàn tập (%) | Số họ câu hỏi | Tiểu nhóm nổi bật |
|---|---:|---:|---:|---:|---|
| `schema_linking` | 3 | 9.38% | 3.85% | 3 | `schema_qualification_error` (2), `wrong_table_selected` (1) |
| `value_linking` | 3 | 9.38% | 3.85% | 2 | `missing_or_wrong_literal_value` (3) |
| `join_path` | 4 | 12.50% | 5.13% | 2 | `extra_or_fanout_join` (3), `missing_join` (1) |
| `aggregation` | 3 | 9.38% | 3.85% | 3 | `wrong_agg_function` (3) |
| `group_by` | 2 | 6.25% | 2.56% | 2 | `extra_group_by` (1), `missing_group_by` (1) |
| `temporal_logic` | 2 | 6.25% | 2.56% | 2 | `wrong_time_range` (2) |
| `business_logic` | 2 | 6.25% | 2.56% | 1 | `margin_vs_profit_formula` (2) |
| `empty_result` | 4 | 12.50% | 5.13% | 1 | `false_empty_result` (4) |
| `sql_syntax` | 0 | 0.00% | 0.00% | 0 | — |
| `semantic_mismatch` | 9 | 28.12% | 11.54% | 5 | `projection_mismatch` (9) |
| `ambiguity` | 0 | 0.00% | 0.00% | 0 | — |
| `execution_error` | 0 | 0.00% | 0.00% | 0 | — |

## 2. Tỷ lệ Lỗi theo Model & Cấu hình

| Model :: Config | Tổng | Lỗi | Tỷ lệ lỗi (%) | Strict EX (%) | Valid SQL (%) | Top nhóm lỗi |
|---|---:|---:|---:|---:|---:|---|
| `qwen2.5-coder:7b :: E0` | 78 | 32 | 41.03% | 51.52% | 96.97% | `semantic_mismatch`:9, `empty_result`:4, `join_path`:4, `aggregation`:3 |

## 3. Tỷ lệ Lỗi theo Loại Câu hỏi

| Loại câu hỏi | Tổng | Lỗi | Tỷ lệ lỗi (%) | Phân rã nhóm lỗi |
|---|---:|---:|---:|---|
| `aggregation_having` | 12 | 7 | 58.33% | `empty_result`:4, `aggregation`:1, `schema_linking`:1, `semantic_mismatch`:1 |
| `multi_table_join` | 10 | 4 | 40.00% | `semantic_mismatch`:3, `value_linking`:1 |
| `multiturn_dialogue` | 6 | 3 | 50.00% | `join_path`:3 |
| `safety_and_clarification` | 12 | 0 | 0.00% | — |
| `single_table` | 9 | 4 | 44.44% | `semantic_mismatch`:4 |
| `subquery_cte_window` | 10 | 6 | 60.00% | `business_logic`:2, `group_by`:1, `join_path`:1, `schema_linking`:1, `temporal_logic`:1 |
| `temporal_queries` | 8 | 4 | 50.00% | `value_linking`:2, `aggregation`:1, `temporal_logic`:1 |
| `vietnamese_business_rules` | 11 | 4 | 36.36% | `aggregation`:1, `group_by`:1, `schema_linking`:1, `semantic_mismatch`:1 |

## 4. Top Nguyên nhân Cần Ưu tiên Khắc phục

| Hạng | Nhóm lỗi | Số lỗi | Họ câu hỏi | Độ khó | Rủi ro regression | Điểm ưu tiên | Tiểu nhóm chính |
|---:|---|---:|---:|---|---|---:|---|
| 1 | `semantic_mismatch` | 9 | 5 | high | medium | 13.50 | `projection_mismatch` |
| 2 | `join_path` | 4 | 2 | medium | medium | 5.76 | `extra_or_fanout_join`, `missing_join` |
| 3 | `empty_result` | 4 | 1 | medium | medium | 5.50 | `false_empty_result` |
| 4 | `schema_linking` | 3 | 3 | medium | low | 4.88 | `schema_qualification_error`, `wrong_table_selected` |
| 5 | `value_linking` | 3 | 2 | low | low | 4.68 | `missing_or_wrong_literal_value` |
| 6 | `aggregation` | 3 | 3 | medium | low | 4.49 | `wrong_agg_function` |
| 7 | `temporal_logic` | 2 | 2 | low | low | 3.00 | `wrong_time_range` |
| 8 | `group_by` | 2 | 2 | low | low | 2.88 | `extra_group_by`, `missing_group_by` |

## 5. Các Cụm Lỗi Lặp lại (Recurring Patterns)

| Nhóm lỗi | Tiểu nhóm | Số lần | Họ câu hỏi | Mã mẫu (tối đa 6) | Giả thuyết khắc phục |
|---|---|---:|---:|---|---|
| `semantic_mismatch` | `projection_mismatch` | 9 | 5 | `VNR_AG_167`, `VNR_BR_298`, `VNR_MJ_069`, `VNR_MJ_070`, `VNR_MJ_071`, `VNR_ST_006` (+3) | Enforce required identifier/dimension columns in Query Plan output specification. |
| `empty_result` | `false_empty_result` | 4 | 1 | `VNR_AG_157`, `VNR_AG_158`, `VNR_AG_159`, `VNR_AG_160` | Verify entity value links, date bounds, and join conditions via Result Verifier. |
| `aggregation` | `wrong_agg_function` | 3 | 3 | `VNR_AG_178`, `VNR_BR_314`, `VNR_TP_228` | Validate aggregation operator against Query Plan metric specification. |
| `join_path` | `extra_or_fanout_join` | 3 | 1 | `VNR_MT_350`, `VNR_MT_351`, `VNR_MT_352` | Score FK join paths with fan-out awareness and validate required_tables against Query Plan. |
| `value_linking` | `missing_or_wrong_literal_value` | 3 | 2 | `VNR_MJ_116`, `VNR_TP_217`, `VNR_TP_218` | Ground literal values and thresholds in EntityValueLinker and validate filters against Query Plan. |
| `business_logic` | `margin_vs_profit_formula` | 2 | 1 | `VNR_CW_272`, `VNR_CW_274` | Inject column-level anti-pitfall hints and verified Business Glossary formulas. |
| `schema_linking` | `schema_qualification_error` | 2 | 2 | `VNR_AG_180`, `VNR_CW_270` | Strengthen column-level schema grounding and schema-aware repair. |
| `temporal_logic` | `wrong_time_range` | 2 | 2 | `VNR_CW_264`, `VNR_TP_220` | Add deterministic Vietnamese temporal resolver into Query Plan. |
| `group_by` | `extra_group_by` | 1 | 1 | `VNR_CW_280` | Enforce Plan-SQL GROUP BY consistency check via SQLGlot AST. |
| `group_by` | `missing_group_by` | 1 | 1 | `VNR_BR_300` | Enforce Plan-SQL GROUP BY consistency check via SQLGlot AST. |
| `join_path` | `missing_join` | 1 | 1 | `VNR_CW_279` | Score FK join paths with fan-out awareness and validate required_tables against Query Plan. |
| `schema_linking` | `wrong_table_selected` | 1 | 1 | `VNR_BR_336` | Add disambiguation hints between similar tables (e.g., daily_retail vs daily_products, warehouses vs stores). |
