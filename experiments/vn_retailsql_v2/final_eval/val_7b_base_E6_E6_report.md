# VN-Text2SQL v2 — qwen2.5-coder:7b E6 (val)

- **Splits:** `val`
- **Models:** `qwen2.5-coder:7b`
- **Configs:** `E6`
- **Overall:** `54/79` (`68.35%`, `25` lỗi)
- **Strict EX (SQL):** `44/69` (`63.77%`) · **Valid SQL:** `95.65%` · **Exec Safety Violations:** `0`
- **Deterministic Digest (SHA-256):** `94BAC1143EF24D44C9F3C50A803A40D1C980772E98016E812EC20767158D3846`

## 1. Phân bố Lỗi theo 12 Nhóm Taxonomy

| Nhóm lỗi | Số lỗi | Tỷ trọng lỗi (%) | Tỷ lệ trên toàn tập (%) | Số họ câu hỏi | Tiểu nhóm nổi bật |
|---|---:|---:|---:|---:|---|
| `schema_linking` | 0 | 0.00% | 0.00% | 0 | — |
| `value_linking` | 5 | 20.00% | 6.33% | 2 | `hallucinated_or_wrong_filter_value` (5) |
| `join_path` | 8 | 32.00% | 10.13% | 4 | `extra_or_fanout_join` (4), `missing_intermediate_join_table` (3), `missing_join` (1) |
| `aggregation` | 3 | 12.00% | 3.80% | 3 | `wrong_agg_function` (3) |
| `group_by` | 2 | 8.00% | 2.53% | 2 | `missing_group_by` (2) |
| `temporal_logic` | 1 | 4.00% | 1.27% | 1 | `wrong_time_range` (1) |
| `business_logic` | 0 | 0.00% | 0.00% | 0 | — |
| `empty_result` | 0 | 0.00% | 0.00% | 0 | — |
| `sql_syntax` | 0 | 0.00% | 0.00% | 0 | — |
| `semantic_mismatch` | 4 | 16.00% | 5.06% | 3 | `projection_mismatch` (4) |
| `ambiguity` | 0 | 0.00% | 0.00% | 0 | — |
| `execution_error` | 2 | 8.00% | 2.53% | 1 | `timeout` (1), `type_mismatch` (1) |

## 2. Tỷ lệ Lỗi theo Model & Cấu hình

| Model :: Config | Tổng | Lỗi | Tỷ lệ lỗi (%) | Strict EX (%) | Valid SQL (%) | Top nhóm lỗi |
|---|---:|---:|---:|---:|---:|---|
| `qwen2.5-coder:7b :: E6` | 79 | 25 | 31.65% | 63.77% | 95.65% | `join_path`:8, `value_linking`:5, `semantic_mismatch`:4, `aggregation`:3 |

## 3. Tỷ lệ Lỗi theo Loại Câu hỏi

| Loại câu hỏi | Tổng | Lỗi | Tỷ lệ lỗi (%) | Phân rã nhóm lỗi |
|---|---:|---:|---:|---|
| `aggregation_having` | 12 | 1 | 8.33% | `semantic_mismatch`:1 |
| `multi_table_join` | 11 | 9 | 81.82% | `value_linking`:5, `semantic_mismatch`:3, `aggregation`:1 |
| `multiturn_dialogue` | 6 | 0 | 0.00% | — |
| `safety_and_clarification` | 10 | 0 | 0.00% | — |
| `single_table` | 12 | 2 | 16.67% | `aggregation`:1, `join_path`:1 |
| `subquery_cte_window` | 9 | 5 | 55.56% | `join_path`:3, `group_by`:2 |
| `temporal_queries` | 11 | 2 | 18.18% | `execution_error`:2 |
| `vietnamese_business_rules` | 8 | 6 | 75.00% | `join_path`:4, `aggregation`:1, `temporal_logic`:1 |

## 4. Top Nguyên nhân Cần Ưu tiên Khắc phục

| Hạng | Nhóm lỗi | Số lỗi | Họ câu hỏi | Độ khó | Rủi ro regression | Điểm ưu tiên | Tiểu nhóm chính |
|---:|---|---:|---:|---|---|---:|---|
| 1 | `join_path` | 8 | 4 | medium | medium | 13.44 | `extra_or_fanout_join`, `missing_intermediate_join_table`, `missing_join` |
| 2 | `value_linking` | 5 | 2 | low | low | 7.80 | `hallucinated_or_wrong_filter_value` |
| 3 | `semantic_mismatch` | 4 | 3 | high | medium | 5.20 | `projection_mismatch` |
| 4 | `aggregation` | 3 | 3 | medium | low | 4.49 | `wrong_agg_function` |
| 5 | `group_by` | 2 | 2 | low | low | 2.88 | `missing_group_by` |
| 6 | `execution_error` | 2 | 1 | medium | low | 2.53 | `timeout`, `type_mismatch` |
| 7 | `temporal_logic` | 1 | 1 | low | low | 1.38 | `wrong_time_range` |

## 5. Các Cụm Lỗi Lặp lại (Recurring Patterns)

| Nhóm lỗi | Tiểu nhóm | Số lần | Họ câu hỏi | Mã mẫu (tối đa 6) | Giả thuyết khắc phục |
|---|---|---:|---:|---|---|
| `value_linking` | `hallucinated_or_wrong_filter_value` | 5 | 2 | `VNR_MJ_079`, `VNR_MJ_080`, `VNR_MJ_081`, `VNR_MJ_082`, `VNR_MJ_089` | Ground literal values and thresholds in EntityValueLinker and validate filters against Query Plan. |
| `join_path` | `extra_or_fanout_join` | 4 | 2 | `VNR_BR_308`, `VNR_BR_309`, `VNR_BR_310`, `VNR_ST_038` | Score FK join paths with fan-out awareness and validate required_tables against Query Plan. |
| `semantic_mismatch` | `projection_mismatch` | 4 | 3 | `VNR_AG_132`, `VNR_MJ_091`, `VNR_MJ_123`, `VNR_MJ_125` | Enforce required identifier/dimension columns in Query Plan output specification. |
| `aggregation` | `wrong_agg_function` | 3 | 3 | `VNR_BR_324`, `VNR_MJ_100`, `VNR_ST_045` | Validate aggregation operator against Query Plan metric specification. |
| `join_path` | `missing_intermediate_join_table` | 3 | 1 | `VNR_CW_284`, `VNR_CW_285`, `VNR_CW_286` | Inject explicit multi-hop FK join path hints and validate join coverage against Query Plan. |
| `group_by` | `missing_group_by` | 2 | 2 | `VNR_CW_267`, `VNR_CW_277` | Enforce Plan-SQL GROUP BY consistency check via SQLGlot AST. |
| `execution_error` | `timeout` | 1 | 1 | `VNR_TP_192` | Add typed repair strategy (type cast check, slow-view avoidance, permission-safe rewrite). |
| `execution_error` | `type_mismatch` | 1 | 1 | `VNR_TP_191` | Add typed repair strategy (type cast check, slow-view avoidance, permission-safe rewrite). |
| `join_path` | `missing_join` | 1 | 1 | `VNR_BR_307` | Score FK join paths with fan-out awareness and validate required_tables against Query Plan. |
| `temporal_logic` | `wrong_time_range` | 1 | 1 | `VNR_BR_334` | Add deterministic Vietnamese temporal resolver into Query Plan. |
