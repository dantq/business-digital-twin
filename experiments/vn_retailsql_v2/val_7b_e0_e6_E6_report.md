# VN-Text2SQL v2 — qwen2.5-coder:7b E6 (val)

- **Splits:** `val`
- **Models:** `qwen2.5-coder:7b`
- **Configs:** `E6`
- **Overall:** `48/79` (`60.76%`, `31` lỗi)
- **Strict EX (SQL):** `38/69` (`55.07%`) · **Valid SQL:** `91.30%` · **Exec Safety Violations:** `0`
- **Deterministic Digest (SHA-256):** `920B84D05B39374201CF94EDF4CF65E8B3FFAE8D9643BFAC46EB006744CAE8DF`

## 1. Phân bố Lỗi theo 12 Nhóm Taxonomy

| Nhóm lỗi | Số lỗi | Tỷ trọng lỗi (%) | Tỷ lệ trên toàn tập (%) | Số họ câu hỏi | Tiểu nhóm nổi bật |
|---|---:|---:|---:|---:|---|
| `schema_linking` | 1 | 3.23% | 1.27% | 1 | `schema_qualification_error` (1) |
| `value_linking` | 5 | 16.13% | 6.33% | 2 | `hallucinated_or_wrong_filter_value` (5) |
| `join_path` | 10 | 32.26% | 12.66% | 5 | `missing_intermediate_join_table` (5), `extra_or_fanout_join` (4), `missing_join` (1) |
| `aggregation` | 3 | 9.68% | 3.80% | 3 | `wrong_agg_function` (3) |
| `group_by` | 2 | 6.45% | 2.53% | 2 | `missing_group_by` (2) |
| `temporal_logic` | 1 | 3.23% | 1.27% | 1 | `wrong_time_range` (1) |
| `business_logic` | 0 | 0.00% | 0.00% | 0 | — |
| `empty_result` | 0 | 0.00% | 0.00% | 0 | — |
| `sql_syntax` | 0 | 0.00% | 0.00% | 0 | — |
| `semantic_mismatch` | 8 | 25.81% | 10.13% | 4 | `projection_mismatch` (8) |
| `ambiguity` | 0 | 0.00% | 0.00% | 0 | — |
| `execution_error` | 1 | 3.23% | 1.27% | 1 | `timeout` (1) |

## 2. Tỷ lệ Lỗi theo Model & Cấu hình

| Model :: Config | Tổng | Lỗi | Tỷ lệ lỗi (%) | Strict EX (%) | Valid SQL (%) | Top nhóm lỗi |
|---|---:|---:|---:|---:|---:|---|
| `qwen2.5-coder:7b :: E6` | 79 | 31 | 39.24% | 55.07% | 91.30% | `join_path`:10, `semantic_mismatch`:8, `value_linking`:5, `aggregation`:3 |

## 3. Tỷ lệ Lỗi theo Loại Câu hỏi

| Loại câu hỏi | Tổng | Lỗi | Tỷ lệ lỗi (%) | Phân rã nhóm lỗi |
|---|---:|---:|---:|---|
| `aggregation_having` | 12 | 3 | 25.00% | `join_path`:2, `semantic_mismatch`:1 |
| `multi_table_join` | 11 | 9 | 81.82% | `value_linking`:5, `semantic_mismatch`:3, `aggregation`:1 |
| `multiturn_dialogue` | 6 | 0 | 0.00% | — |
| `safety_and_clarification` | 10 | 0 | 0.00% | — |
| `single_table` | 12 | 6 | 50.00% | `semantic_mismatch`:4, `aggregation`:1, `join_path`:1 |
| `subquery_cte_window` | 9 | 5 | 55.56% | `join_path`:3, `group_by`:2 |
| `temporal_queries` | 11 | 2 | 18.18% | `execution_error`:1, `schema_linking`:1 |
| `vietnamese_business_rules` | 8 | 6 | 75.00% | `join_path`:4, `aggregation`:1, `temporal_logic`:1 |

## 4. Top Nguyên nhân Cần Ưu tiên Khắc phục

| Hạng | Nhóm lỗi | Số lỗi | Họ câu hỏi | Độ khó | Rủi ro regression | Điểm ưu tiên | Tiểu nhóm chính |
|---:|---|---:|---:|---|---|---:|---|
| 1 | `join_path` | 10 | 5 | medium | medium | 18.00 | `missing_intermediate_join_table`, `extra_or_fanout_join`, `missing_join` |
| 2 | `semantic_mismatch` | 8 | 4 | high | medium | 11.20 | `projection_mismatch` |
| 3 | `value_linking` | 5 | 2 | low | low | 7.80 | `hallucinated_or_wrong_filter_value` |
| 4 | `aggregation` | 3 | 3 | medium | low | 4.49 | `wrong_agg_function` |
| 5 | `group_by` | 2 | 2 | low | low | 2.88 | `missing_group_by` |
| 6 | `schema_linking` | 1 | 1 | medium | low | 1.38 | `schema_qualification_error` |
| 7 | `temporal_logic` | 1 | 1 | low | low | 1.38 | `wrong_time_range` |
| 8 | `execution_error` | 1 | 1 | medium | low | 1.26 | `timeout` |

## 5. Các Cụm Lỗi Lặp lại (Recurring Patterns)

| Nhóm lỗi | Tiểu nhóm | Số lần | Họ câu hỏi | Mã mẫu (tối đa 6) | Giả thuyết khắc phục |
|---|---|---:|---:|---|---|
| `semantic_mismatch` | `projection_mismatch` | 8 | 4 | `VNR_AG_132`, `VNR_MJ_091`, `VNR_MJ_123`, `VNR_MJ_125`, `VNR_ST_033`, `VNR_ST_034` (+2) | Enforce required identifier/dimension columns in Query Plan output specification. |
| `join_path` | `missing_intermediate_join_table` | 5 | 2 | `VNR_AG_141`, `VNR_AG_142`, `VNR_CW_284`, `VNR_CW_285`, `VNR_CW_286` | Inject explicit multi-hop FK join path hints and validate join coverage against Query Plan. |
| `value_linking` | `hallucinated_or_wrong_filter_value` | 5 | 2 | `VNR_MJ_079`, `VNR_MJ_080`, `VNR_MJ_081`, `VNR_MJ_082`, `VNR_MJ_089` | Ground literal values and thresholds in EntityValueLinker and validate filters against Query Plan. |
| `join_path` | `extra_or_fanout_join` | 4 | 2 | `VNR_BR_308`, `VNR_BR_309`, `VNR_BR_310`, `VNR_ST_038` | Score FK join paths with fan-out awareness and validate required_tables against Query Plan. |
| `aggregation` | `wrong_agg_function` | 3 | 3 | `VNR_BR_324`, `VNR_MJ_100`, `VNR_ST_045` | Validate aggregation operator against Query Plan metric specification. |
| `group_by` | `missing_group_by` | 2 | 2 | `VNR_CW_267`, `VNR_CW_277` | Enforce Plan-SQL GROUP BY consistency check via SQLGlot AST. |
| `execution_error` | `timeout` | 1 | 1 | `VNR_TP_192` | Add typed repair strategy (type cast check, slow-view avoidance, permission-safe rewrite). |
| `join_path` | `missing_join` | 1 | 1 | `VNR_BR_307` | Score FK join paths with fan-out awareness and validate required_tables against Query Plan. |
| `schema_linking` | `schema_qualification_error` | 1 | 1 | `VNR_TP_191` | Strengthen column-level schema grounding and schema-aware repair. |
| `temporal_logic` | `wrong_time_range` | 1 | 1 | `VNR_BR_334` | Add deterministic Vietnamese temporal resolver into Query Plan. |
