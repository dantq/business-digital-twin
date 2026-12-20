# VN-Text2SQL v2 Error Analysis — val_7b_b5_baseline_v2

- **Splits:** `val`
- **Models:** `qwen2.5-coder:7b`
- **Configs:** `B5`
- **Overall:** `44/79` (`55.70%`, `35` lỗi)
- **Strict EX (SQL):** `34/69` (`49.28%`) · **Valid SQL:** `98.55%` · **Exec Safety Violations:** `0`
- **Deterministic Digest (SHA-256):** `41FABA07AFB8324024765DD2DDF8E209944864C55ACD591E1829B4857603723F`

## 1. Phân bố Lỗi theo 12 Nhóm Taxonomy

| Nhóm lỗi | Số lỗi | Tỷ trọng lỗi (%) | Tỷ lệ trên toàn tập (%) | Số họ câu hỏi | Tiểu nhóm nổi bật |
|---|---:|---:|---:|---:|---|
| `schema_linking` | 1 | 2.86% | 1.27% | 1 | `schema_qualification_error` (1) |
| `value_linking` | 5 | 14.29% | 6.33% | 2 | `hallucinated_or_wrong_filter_value` (5) |
| `join_path` | 8 | 22.86% | 10.13% | 4 | `extra_or_fanout_join` (4), `missing_join` (2), `wrong_join_table` (2) |
| `aggregation` | 4 | 11.43% | 5.06% | 3 | `wrong_agg_function` (4) |
| `group_by` | 1 | 2.86% | 1.27% | 1 | `missing_group_by` (1) |
| `temporal_logic` | 4 | 11.43% | 5.06% | 3 | `wrong_time_range` (4) |
| `business_logic` | 0 | 0.00% | 0.00% | 0 | — |
| `empty_result` | 0 | 0.00% | 0.00% | 0 | — |
| `sql_syntax` | 0 | 0.00% | 0.00% | 0 | — |
| `semantic_mismatch` | 12 | 34.29% | 15.19% | 7 | `projection_mismatch` (8), `ordering_limit_or_logic_mismatch` (3), `missing_cte_or_window` (1) |
| `ambiguity` | 0 | 0.00% | 0.00% | 0 | — |
| `execution_error` | 0 | 0.00% | 0.00% | 0 | — |

## 2. Tỷ lệ Lỗi theo Model & Cấu hình

| Model :: Config | Tổng | Lỗi | Tỷ lệ lỗi (%) | Strict EX (%) | Valid SQL (%) | Top nhóm lỗi |
|---|---:|---:|---:|---:|---:|---|
| `qwen2.5-coder:7b :: B5` | 79 | 35 | 44.30% | 49.28% | 98.55% | `semantic_mismatch`:12, `join_path`:8, `value_linking`:5, `aggregation`:4 |

## 3. Tỷ lệ Lỗi theo Loại Câu hỏi

| Loại câu hỏi | Tổng | Lỗi | Tỷ lệ lỗi (%) | Phân rã nhóm lỗi |
|---|---:|---:|---:|---|
| `aggregation_having` | 12 | 3 | 25.00% | `temporal_logic`:2, `semantic_mismatch`:1 |
| `multi_table_join` | 11 | 9 | 81.82% | `value_linking`:5, `semantic_mismatch`:3, `temporal_logic`:1 |
| `multiturn_dialogue` | 6 | 2 | 33.33% | `semantic_mismatch`:2 |
| `safety_and_clarification` | 10 | 0 | 0.00% | — |
| `single_table` | 12 | 6 | 50.00% | `semantic_mismatch`:4, `aggregation`:1, `join_path`:1 |
| `subquery_cte_window` | 9 | 8 | 88.89% | `join_path`:3, `aggregation`:2, `semantic_mismatch`:2, `group_by`:1 |
| `temporal_queries` | 11 | 1 | 9.09% | `schema_linking`:1 |
| `vietnamese_business_rules` | 8 | 6 | 75.00% | `join_path`:4, `aggregation`:1, `temporal_logic`:1 |

## 4. Top Nguyên nhân Cần Ưu tiên Khắc phục

| Hạng | Nhóm lỗi | Số lỗi | Họ câu hỏi | Độ khó | Rủi ro regression | Điểm ưu tiên | Tiểu nhóm chính |
|---:|---|---:|---:|---|---|---:|---|
| 1 | `semantic_mismatch` | 12 | 7 | high | medium | 20.40 | `projection_mismatch`, `ordering_limit_or_logic_mismatch`, `missing_cte_or_window` |
| 2 | `join_path` | 8 | 4 | medium | medium | 13.44 | `extra_or_fanout_join`, `missing_join`, `wrong_join_table` |
| 3 | `value_linking` | 5 | 2 | low | low | 7.80 | `hallucinated_or_wrong_filter_value` |
| 4 | `temporal_logic` | 4 | 3 | low | low | 6.50 | `wrong_time_range` |
| 5 | `aggregation` | 4 | 3 | medium | low | 5.98 | `wrong_agg_function` |
| 6 | `schema_linking` | 1 | 1 | medium | low | 1.38 | `schema_qualification_error` |
| 7 | `group_by` | 1 | 1 | low | low | 1.32 | `missing_group_by` |

## 5. Các Cụm Lỗi Lặp lại (Recurring Patterns)

| Nhóm lỗi | Tiểu nhóm | Số lần | Họ câu hỏi | Mã mẫu (tối đa 6) | Giả thuyết khắc phục |
|---|---|---:|---:|---|---|
| `semantic_mismatch` | `projection_mismatch` | 8 | 4 | `VNR_AG_132`, `VNR_MJ_091`, `VNR_MJ_123`, `VNR_MJ_125`, `VNR_ST_033`, `VNR_ST_034` (+2) | Enforce required identifier/dimension columns in Query Plan output specification. |
| `value_linking` | `hallucinated_or_wrong_filter_value` | 5 | 2 | `VNR_MJ_079`, `VNR_MJ_080`, `VNR_MJ_081`, `VNR_MJ_082`, `VNR_MJ_089` | Ground literal values and thresholds in EntityValueLinker and validate filters against Query Plan. |
| `aggregation` | `wrong_agg_function` | 4 | 3 | `VNR_BR_324`, `VNR_CW_255`, `VNR_CW_256`, `VNR_ST_045` | Validate aggregation operator against Query Plan metric specification. |
| `join_path` | `extra_or_fanout_join` | 4 | 2 | `VNR_BR_308`, `VNR_BR_309`, `VNR_BR_310`, `VNR_ST_038` | Score FK join paths with fan-out awareness and validate required_tables against Query Plan. |
| `temporal_logic` | `wrong_time_range` | 4 | 3 | `VNR_AG_141`, `VNR_AG_142`, `VNR_BR_334`, `VNR_MJ_100` | Add deterministic Vietnamese temporal resolver into Query Plan. |
| `semantic_mismatch` | `ordering_limit_or_logic_mismatch` | 3 | 2 | `VNR_CW_267`, `VNR_MT_345`, `VNR_MT_346` | Inspect ORDER BY, LIMIT, HAVING, and join predicates via Plan-SQL consistency checks. |
| `join_path` | `missing_join` | 2 | 2 | `VNR_BR_307`, `VNR_CW_286` | Score FK join paths with fan-out awareness and validate required_tables against Query Plan. |
| `join_path` | `wrong_join_table` | 2 | 1 | `VNR_CW_284`, `VNR_CW_285` | Score FK join paths with fan-out awareness and validate required_tables against Query Plan. |
| `group_by` | `missing_group_by` | 1 | 1 | `VNR_CW_277` | Enforce Plan-SQL GROUP BY consistency check via SQLGlot AST. |
| `schema_linking` | `schema_qualification_error` | 1 | 1 | `VNR_TP_240` | Strengthen column-level schema grounding and schema-aware repair. |
| `semantic_mismatch` | `missing_cte_or_window` | 1 | 1 | `VNR_CW_254` | Add CTE/Window examples to error-focused D2 dataset and explicit window intent in Query Plan. |
