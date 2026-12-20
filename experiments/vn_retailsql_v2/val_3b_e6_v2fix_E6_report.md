# VN-Text2SQL v2 — qwen2.5-coder:3b E6 (val)

- **Splits:** `val`
- **Models:** `qwen2.5-coder:3b`
- **Configs:** `E6`
- **Overall:** `44/79` (`55.70%`, `35` lỗi)
- **Strict EX (SQL):** `34/69` (`49.28%`) · **Valid SQL:** `86.96%` · **Exec Safety Violations:** `0`
- **Deterministic Digest (SHA-256):** `4DA6D5F61C7E76F0696074782B420719372F15CBA3DC329FA5221FD265CE83D8`

## 1. Phân bố Lỗi theo 12 Nhóm Taxonomy

| Nhóm lỗi | Số lỗi | Tỷ trọng lỗi (%) | Tỷ lệ trên toàn tập (%) | Số họ câu hỏi | Tiểu nhóm nổi bật |
|---|---:|---:|---:|---:|---|
| `schema_linking` | 3 | 8.57% | 3.80% | 2 | `schema_qualification_error` (3) |
| `value_linking` | 4 | 11.43% | 5.06% | 1 | `hallucinated_or_wrong_filter_value` (4) |
| `join_path` | 9 | 25.71% | 11.39% | 5 | `missing_intermediate_join_table` (6), `extra_or_fanout_join` (2), `wrong_join_table` (1) |
| `aggregation` | 4 | 11.43% | 5.06% | 4 | `wrong_agg_function` (4) |
| `group_by` | 4 | 11.43% | 5.06% | 4 | `missing_group_by` (2), `pg_group_by_error` (2) |
| `temporal_logic` | 2 | 5.71% | 2.53% | 2 | `wrong_time_range` (2) |
| `business_logic` | 0 | 0.00% | 0.00% | 0 | — |
| `empty_result` | 0 | 0.00% | 0.00% | 0 | — |
| `sql_syntax` | 0 | 0.00% | 0.00% | 0 | — |
| `semantic_mismatch` | 8 | 22.86% | 10.13% | 5 | `projection_mismatch` (7), `ordering_limit_or_logic_mismatch` (1) |
| `ambiguity` | 0 | 0.00% | 0.00% | 0 | — |
| `execution_error` | 1 | 2.86% | 1.27% | 1 | `type_mismatch` (1) |

## 2. Tỷ lệ Lỗi theo Model & Cấu hình

| Model :: Config | Tổng | Lỗi | Tỷ lệ lỗi (%) | Strict EX (%) | Valid SQL (%) | Top nhóm lỗi |
|---|---:|---:|---:|---:|---:|---|
| `qwen2.5-coder:3b :: E6` | 79 | 35 | 44.30% | 49.28% | 86.96% | `join_path`:9, `semantic_mismatch`:8, `aggregation`:4, `group_by`:4 |

## 3. Tỷ lệ Lỗi theo Loại Câu hỏi

| Loại câu hỏi | Tổng | Lỗi | Tỷ lệ lỗi (%) | Phân rã nhóm lỗi |
|---|---:|---:|---:|---|
| `aggregation_having` | 12 | 3 | 25.00% | `join_path`:1, `semantic_mismatch`:1, `temporal_logic`:1 |
| `multi_table_join` | 11 | 7 | 63.64% | `value_linking`:4, `execution_error`:1, `join_path`:1, `semantic_mismatch`:1 |
| `multiturn_dialogue` | 6 | 3 | 50.00% | `schema_linking`:2, `join_path`:1 |
| `safety_and_clarification` | 10 | 0 | 0.00% | — |
| `single_table` | 12 | 6 | 50.00% | `semantic_mismatch`:4, `aggregation`:1, `schema_linking`:1 |
| `subquery_cte_window` | 9 | 9 | 100.00% | `group_by`:3, `join_path`:3, `semantic_mismatch`:2, `aggregation`:1 |
| `temporal_queries` | 11 | 1 | 9.09% | `temporal_logic`:1 |
| `vietnamese_business_rules` | 8 | 6 | 75.00% | `join_path`:3, `aggregation`:2, `group_by`:1 |

## 4. Top Nguyên nhân Cần Ưu tiên Khắc phục

| Hạng | Nhóm lỗi | Số lỗi | Họ câu hỏi | Độ khó | Rủi ro regression | Điểm ưu tiên | Tiểu nhóm chính |
|---:|---|---:|---:|---|---|---:|---|
| 1 | `join_path` | 9 | 5 | medium | medium | 16.20 | `missing_intermediate_join_table`, `extra_or_fanout_join`, `wrong_join_table` |
| 2 | `semantic_mismatch` | 8 | 5 | high | medium | 12.00 | `projection_mismatch`, `ordering_limit_or_logic_mismatch` |
| 3 | `group_by` | 4 | 4 | low | low | 6.72 | `missing_group_by`, `pg_group_by_error` |
| 4 | `aggregation` | 4 | 4 | medium | low | 6.44 | `wrong_agg_function` |
| 5 | `value_linking` | 4 | 1 | low | low | 5.72 | `hallucinated_or_wrong_filter_value` |
| 6 | `schema_linking` | 3 | 2 | medium | low | 4.50 | `schema_qualification_error` |
| 7 | `temporal_logic` | 2 | 2 | low | low | 3.00 | `wrong_time_range` |
| 8 | `execution_error` | 1 | 1 | medium | low | 1.26 | `type_mismatch` |

## 5. Các Cụm Lỗi Lặp lại (Recurring Patterns)

| Nhóm lỗi | Tiểu nhóm | Số lần | Họ câu hỏi | Mã mẫu (tối đa 6) | Giả thuyết khắc phục |
|---|---|---:|---:|---|---|
| `semantic_mismatch` | `projection_mismatch` | 7 | 4 | `VNR_AG_132`, `VNR_CW_268`, `VNR_MJ_091`, `VNR_ST_033`, `VNR_ST_034`, `VNR_ST_035` (+1) | Enforce required identifier/dimension columns in Query Plan output specification. |
| `join_path` | `missing_intermediate_join_table` | 6 | 4 | `VNR_AG_141`, `VNR_BR_309`, `VNR_CW_284`, `VNR_CW_285`, `VNR_CW_286`, `VNR_MT_359` | Inject explicit multi-hop FK join path hints and validate join coverage against Query Plan. |
| `aggregation` | `wrong_agg_function` | 4 | 4 | `VNR_BR_324`, `VNR_BR_334`, `VNR_CW_255`, `VNR_ST_045` | Validate aggregation operator against Query Plan metric specification. |
| `value_linking` | `hallucinated_or_wrong_filter_value` | 4 | 1 | `VNR_MJ_079`, `VNR_MJ_080`, `VNR_MJ_081`, `VNR_MJ_082` | Ground literal values and thresholds in EntityValueLinker and validate filters against Query Plan. |
| `schema_linking` | `schema_qualification_error` | 3 | 2 | `VNR_MT_360`, `VNR_MT_361`, `VNR_ST_038` | Strengthen column-level schema grounding and schema-aware repair. |
| `group_by` | `missing_group_by` | 2 | 2 | `VNR_BR_307`, `VNR_CW_277` | Enforce Plan-SQL GROUP BY consistency check via SQLGlot AST. |
| `group_by` | `pg_group_by_error` | 2 | 2 | `VNR_CW_256`, `VNR_CW_267` | Validate non-aggregated SELECT projections against GROUP BY via Query Plan AST check. |
| `join_path` | `extra_or_fanout_join` | 2 | 1 | `VNR_BR_308`, `VNR_BR_310` | Score FK join paths with fan-out awareness and validate required_tables against Query Plan. |
| `temporal_logic` | `wrong_time_range` | 2 | 2 | `VNR_AG_136`, `VNR_TP_213` | Add deterministic Vietnamese temporal resolver into Query Plan. |
| `execution_error` | `type_mismatch` | 1 | 1 | `VNR_MJ_100` | Add typed repair strategy (type cast check, slow-view avoidance, permission-safe rewrite). |
| `join_path` | `wrong_join_table` | 1 | 1 | `VNR_MJ_089` | Score FK join paths with fan-out awareness and validate required_tables against Query Plan. |
| `semantic_mismatch` | `ordering_limit_or_logic_mismatch` | 1 | 1 | `VNR_CW_254` | Inspect ORDER BY, LIMIT, HAVING, and join predicates via Plan-SQL consistency checks. |
