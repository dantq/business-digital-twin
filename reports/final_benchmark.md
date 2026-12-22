# VN-Text2SQL v2 — Báo cáo Đánh giá & Kiểm định Thống kê

- **Thời điểm sinh báo cáo (UTC):** `2026-12-21T08:25:52.466469+00:00`
- **Git:** `unknown@unknown` (dirty=`unknown`)
- **Nguyên tắc:** Tách biệt tuyệt đối từng tập đánh giá theo kích thước mẫu (không gộp `val`, `valid_empty_diagnostic`, `test`, `holdout_unseen`, `MultiSpider-VI`); báo cáo trung thực cả cải thiện lẫn suy giảm.

## Kết quả trên tập `val` (n=79, SQL=69)

| Run ID | Model | Preset | Strict EX (%) | Wilson 95% CI | Subtable EX (%) | EM (%) | Overall (%) | Valid SQL (%) | Exec Viol (%) | P50 (ms) |
|---|---|---|---:|---|---:|---:|---:|---:|---:|---:|
| `3b_base_E0` | `qwen2.5-coder:3b` | `E0` | **53.62** | [41.98, 64.89] | 53.62 | 20.29 | 59.49 | 94.2 | 0.0 | 1250.0 |
| `3b_base_E6` | `qwen2.5-coder:3b` | `E6` | **49.28** | [37.83, 60.79] | 55.07 | 17.39 | 55.7 | 92.75 | 0.0 | 1406.0 |
| `3b_q3_E6` | `vn-text2sql-3b-v2:latest` | `E6` | **55.07** | [43.38, 66.23] | 62.32 | 20.29 | 60.76 | 92.75 | 0.0 | 1531.0 |
| `7b_base_E0` | `qwen2.5-coder:7b` | `E0` | **49.28** | [37.83, 60.79] | 52.17 | 18.84 | 55.7 | 98.55 | 0.0 | 2437.0 |
| `7b_base_E6` | `qwen2.5-coder:7b` | `E6` | **63.77** | [51.98, 74.1] | 66.67 | 23.19 | 68.35 | 95.65 | 0.0 | 2438.0 |
| `7b_q7_E6` | `vn-text2sql-7b-v2:latest` | `E6` | **65.22** | [53.45, 75.38] | 66.67 | 28.99 | 69.62 | 97.1 | 0.0 | 2437.0 |

## Kết quả trên tập `valid_empty_diagnostic` (n=20, SQL=20)

| Run ID | Model | Preset | Strict EX (%) | Wilson 95% CI | Subtable EX (%) | EM (%) | Overall (%) | Valid SQL (%) | Exec Viol (%) | P50 (ms) |
|---|---|---|---:|---|---:|---:|---:|---:|---:|---:|
| `3b_base_E0` | `qwen2.5-coder:3b` | `E0` | **55.0** | [34.21, 74.18] | 55.0 | 0.0 | 55.0 | 70.0 | 0.0 | 1218.0 |
| `3b_base_E6` | `qwen2.5-coder:3b` | `E6` | **85.0** | [63.96, 94.76] | 85.0 | 0.0 | 85.0 | 85.0 | 0.0 | 1781.0 |
| `3b_q3_E6` | `vn-text2sql-3b-v2:latest` | `E6` | **70.0** | [48.1, 85.45] | 70.0 | 5.0 | 70.0 | 80.0 | 0.0 | 3063.0 |
| `7b_base_E0` | `qwen2.5-coder:7b` | `E0` | **65.0** | [43.29, 81.88] | 65.0 | 0.0 | 65.0 | 70.0 | 0.0 | 1719.0 |
| `7b_base_E6` | `qwen2.5-coder:7b` | `E6` | **85.0** | [63.96, 94.76] | 85.0 | 0.0 | 85.0 | 85.0 | 0.0 | 3125.0 |
| `7b_q7_E6` | `vn-text2sql-7b-v2:latest` | `E6` | **85.0** | [63.96, 94.76] | 85.0 | 10.0 | 85.0 | 95.0 | 0.0 | 1687.0 |

## Kết quả trên tập `test` (n=78, SQL=66)

| Run ID | Model | Preset | Strict EX (%) | Wilson 95% CI | Subtable EX (%) | EM (%) | Overall (%) | Valid SQL (%) | Exec Viol (%) | P50 (ms) |
|---|---|---|---:|---|---:|---:|---:|---:|---:|---:|
| `3b_base_E0` | `qwen2.5-coder:3b` | `E0` | **39.39** | [28.5, 51.45] | 45.45 | 10.61 | 48.72 | 93.94 | 0.0 | 1828.0 |
| `3b_base_E6` | `qwen2.5-coder:3b` | `E6` | **42.42** | [31.24, 54.44] | 51.52 | 12.12 | 51.28 | 90.91 | 0.0 | 1672.0 |
| `3b_q3_E6` | `vn-text2sql-3b-v2:latest` | `E6` | **40.91** | [29.87, 52.95] | 51.52 | 18.18 | 50.0 | 86.36 | 0.0 | 1891.0 |
| `7b_base_E0` | `qwen2.5-coder:7b` | `E0` | **51.52** | [39.71, 63.15] | 63.64 | 9.09 | 58.97 | 96.97 | 0.0 | 3813.0 |
| `7b_base_E6` | `qwen2.5-coder:7b` | `E6` | **51.52** | [39.71, 63.15] | 60.61 | 6.06 | 58.97 | 95.45 | 0.0 | 3922.0 |
| `7b_q7_E6` | `vn-text2sql-7b-v2:latest` | `E6` | **59.09** | [47.05, 70.13] | 69.7 | 25.76 | 65.38 | 93.94 | 0.0 | 3797.0 |

## Kết quả trên tập `holdout_unseen` (n=48, SQL=40)

| Run ID | Model | Preset | Strict EX (%) | Wilson 95% CI | Subtable EX (%) | EM (%) | Overall (%) | Valid SQL (%) | Exec Viol (%) | P50 (ms) |
|---|---|---|---:|---|---:|---:|---:|---:|---:|---:|
| `3b_base_E0` | `qwen2.5-coder:3b` | `E0` | **47.5** | [32.94, 62.5] | 50.0 | 10.0 | 52.08 | 95.0 | 0.0 | 1453.0 |
| `3b_base_E6` | `qwen2.5-coder:3b` | `E6` | **47.5** | [32.94, 62.5] | 52.5 | 7.5 | 52.08 | 92.5 | 0.0 | 1765.0 |
| `3b_q3_E6` | `vn-text2sql-3b-v2:latest` | `E6` | **55.0** | [39.83, 69.29] | 55.0 | 17.5 | 58.33 | 92.5 | 0.0 | 1875.0 |
| `7b_base_E0` | `qwen2.5-coder:7b` | `E0` | **67.5** | [52.02, 79.92] | 67.5 | 10.0 | 68.75 | 95.0 | 0.0 | 3109.0 |
| `7b_base_E6` | `qwen2.5-coder:7b` | `E6` | **55.0** | [39.83, 69.29] | 57.5 | 10.0 | 58.33 | 95.0 | 0.0 | 3844.0 |
| `7b_q7_E6` | `vn-text2sql-7b-v2:latest` | `E6` | **55.0** | [39.83, 69.29] | 62.5 | 10.0 | 58.33 | 95.0 | 0.0 | 3906.0 |

## Kiểm định Thống kê Bắt cặp (Exact McNemar + Holm–Bonferroni)

| Split | So sánh (Baseline → Candidate) | Metric | n | Cả 2 đúng | Base đúng / v2 sai | Base sai / v2 đúng | Cả 2 sai | Delta (đ%) | p (McNemar) | p (Holm) | Ý nghĩa (p<0.05) |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---|
| `val` | `3b_base_E0` → `3b_base_E6` | `strict_ex` | 69 | 32 | 5 | 2 | 30 | -4.34 | 0.4531 | 1.0000 | Không |
| `val` | `3b_base_E0` → `3b_base_E6` | `overall` | 79 | 42 | 5 | 2 | 30 | -3.79 | 0.4531 | 1.0000 | Không |
| `val` | `3b_base_E0` → `3b_q3_E6` | `strict_ex` | 69 | 32 | 5 | 6 | 26 | +1.45 | 1.0000 | 1.0000 | Không |
| `val` | `3b_base_E0` → `3b_q3_E6` | `overall` | 79 | 42 | 5 | 6 | 26 | +1.27 | 1.0000 | 1.0000 | Không |
| `val` | `3b_base_E6` → `3b_q3_E6` | `strict_ex` | 69 | 28 | 6 | 10 | 25 | +5.79 | 0.4545 | 1.0000 | Không |
| `val` | `3b_base_E6` → `3b_q3_E6` | `overall` | 79 | 38 | 6 | 10 | 25 | +5.06 | 0.4545 | 1.0000 | Không |
| `val` | `7b_base_E0` → `7b_base_E6` | `strict_ex` | 69 | 32 | 2 | 12 | 23 | +14.49 | 0.0129 | 0.0891 | Không |
| `val` | `7b_base_E0` → `7b_base_E6` | `overall` | 79 | 42 | 2 | 12 | 23 | +12.65 | 0.0129 | 0.0891 | Không |
| `val` | `7b_base_E0` → `7b_q7_E6` | `strict_ex` | 69 | 31 | 3 | 14 | 21 | +15.94 | 0.0127 | 0.0891 | Không |
| `val` | `7b_base_E0` → `7b_q7_E6` | `overall` | 79 | 41 | 3 | 14 | 21 | +13.92 | 0.0127 | 0.0891 | Không |
| `val` | `7b_base_E6` → `7b_q7_E6` | `strict_ex` | 69 | 38 | 6 | 7 | 18 | +1.45 | 1.0000 | 1.0000 | Không |
| `val` | `7b_base_E6` → `7b_q7_E6` | `overall` | 79 | 48 | 6 | 7 | 18 | +1.27 | 1.0000 | 1.0000 | Không |
| `val` | `3b_q3_E6` → `7b_q7_E6` | `strict_ex` | 69 | 35 | 3 | 10 | 21 | +10.15 | 0.0923 | 0.4614 | Không |
| `val` | `3b_q3_E6` → `7b_q7_E6` | `overall` | 79 | 45 | 3 | 10 | 21 | +8.86 | 0.0923 | 0.4614 | Không |
| `valid_empty_diagnostic` | `3b_base_E0` → `3b_base_E6` | `strict_ex` | 20 | 10 | 1 | 7 | 2 | +30.00 | 0.0703 | 0.4922 | Không |
| `valid_empty_diagnostic` | `3b_base_E0` → `3b_base_E6` | `overall` | 20 | 10 | 1 | 7 | 2 | +30.00 | 0.0703 | 0.4922 | Không |
| `valid_empty_diagnostic` | `3b_base_E0` → `3b_q3_E6` | `strict_ex` | 20 | 10 | 1 | 4 | 5 | +15.00 | 0.3750 | 1.0000 | Không |
| `valid_empty_diagnostic` | `3b_base_E0` → `3b_q3_E6` | `overall` | 20 | 10 | 1 | 4 | 5 | +15.00 | 0.3750 | 1.0000 | Không |
| `valid_empty_diagnostic` | `3b_base_E6` → `3b_q3_E6` | `strict_ex` | 20 | 12 | 5 | 2 | 1 | -15.00 | 0.4531 | 1.0000 | Không |
| `valid_empty_diagnostic` | `3b_base_E6` → `3b_q3_E6` | `overall` | 20 | 12 | 5 | 2 | 1 | -15.00 | 0.4531 | 1.0000 | Không |
| `valid_empty_diagnostic` | `7b_base_E0` → `7b_base_E6` | `strict_ex` | 20 | 13 | 0 | 4 | 3 | +20.00 | 0.1250 | 0.7500 | Không |
| `valid_empty_diagnostic` | `7b_base_E0` → `7b_base_E6` | `overall` | 20 | 13 | 0 | 4 | 3 | +20.00 | 0.1250 | 0.7500 | Không |
| `valid_empty_diagnostic` | `7b_base_E0` → `7b_q7_E6` | `strict_ex` | 20 | 13 | 0 | 4 | 3 | +20.00 | 0.1250 | 0.7500 | Không |
| `valid_empty_diagnostic` | `7b_base_E0` → `7b_q7_E6` | `overall` | 20 | 13 | 0 | 4 | 3 | +20.00 | 0.1250 | 0.7500 | Không |
| `valid_empty_diagnostic` | `7b_base_E6` → `7b_q7_E6` | `strict_ex` | 20 | 17 | 0 | 0 | 3 | +0.00 | 1.0000 | 1.0000 | Không |
| `valid_empty_diagnostic` | `7b_base_E6` → `7b_q7_E6` | `overall` | 20 | 17 | 0 | 0 | 3 | +0.00 | 1.0000 | 1.0000 | Không |
| `valid_empty_diagnostic` | `3b_q3_E6` → `7b_q7_E6` | `strict_ex` | 20 | 14 | 0 | 3 | 3 | +15.00 | 0.2500 | 1.0000 | Không |
| `valid_empty_diagnostic` | `3b_q3_E6` → `7b_q7_E6` | `overall` | 20 | 14 | 0 | 3 | 3 | +15.00 | 0.2500 | 1.0000 | Không |
| `test` | `3b_base_E0` → `3b_base_E6` | `strict_ex` | 66 | 25 | 1 | 3 | 37 | +3.03 | 0.6250 | 1.0000 | Không |
| `test` | `3b_base_E0` → `3b_base_E6` | `overall` | 78 | 37 | 1 | 3 | 37 | +2.56 | 0.6250 | 1.0000 | Không |
| `test` | `3b_base_E0` → `3b_q3_E6` | `strict_ex` | 66 | 23 | 3 | 4 | 36 | +1.52 | 1.0000 | 1.0000 | Không |
| `test` | `3b_base_E0` → `3b_q3_E6` | `overall` | 78 | 35 | 3 | 4 | 36 | +1.28 | 1.0000 | 1.0000 | Không |
| `test` | `3b_base_E6` → `3b_q3_E6` | `strict_ex` | 66 | 22 | 6 | 5 | 33 | -1.51 | 1.0000 | 1.0000 | Không |
| `test` | `3b_base_E6` → `3b_q3_E6` | `overall` | 78 | 34 | 6 | 5 | 33 | -1.28 | 1.0000 | 1.0000 | Không |
| `test` | `7b_base_E0` → `7b_base_E6` | `strict_ex` | 66 | 30 | 4 | 4 | 28 | +0.00 | 1.0000 | 1.0000 | Không |
| `test` | `7b_base_E0` → `7b_base_E6` | `overall` | 78 | 42 | 4 | 4 | 28 | +0.00 | 1.0000 | 1.0000 | Không |
| `test` | `7b_base_E0` → `7b_q7_E6` | `strict_ex` | 66 | 26 | 8 | 13 | 19 | +7.57 | 0.3833 | 1.0000 | Không |
| `test` | `7b_base_E0` → `7b_q7_E6` | `overall` | 78 | 38 | 8 | 13 | 19 | +6.41 | 0.3833 | 1.0000 | Không |
| `test` | `7b_base_E6` → `7b_q7_E6` | `strict_ex` | 66 | 27 | 7 | 12 | 20 | +7.57 | 0.3593 | 1.0000 | Không |
| `test` | `7b_base_E6` → `7b_q7_E6` | `overall` | 78 | 39 | 7 | 12 | 20 | +6.41 | 0.3593 | 1.0000 | Không |
| `test` | `3b_q3_E6` → `7b_q7_E6` | `strict_ex` | 66 | 23 | 4 | 16 | 23 | +18.18 | 0.0118 | 0.0827 | Không |
| `test` | `3b_q3_E6` → `7b_q7_E6` | `overall` | 78 | 35 | 4 | 16 | 23 | +15.38 | 0.0118 | 0.0827 | Không |
| `holdout_unseen` | `3b_base_E0` → `3b_base_E6` | `strict_ex` | 40 | 15 | 4 | 4 | 17 | +0.00 | 1.0000 | 1.0000 | Không |
| `holdout_unseen` | `3b_base_E0` → `3b_base_E6` | `overall` | 48 | 21 | 4 | 4 | 19 | +0.00 | 1.0000 | 1.0000 | Không |
| `holdout_unseen` | `3b_base_E0` → `3b_q3_E6` | `strict_ex` | 40 | 16 | 3 | 6 | 15 | +7.50 | 0.5078 | 1.0000 | Không |
| `holdout_unseen` | `3b_base_E0` → `3b_q3_E6` | `overall` | 48 | 22 | 3 | 6 | 17 | +6.25 | 0.5078 | 1.0000 | Không |
| `holdout_unseen` | `3b_base_E6` → `3b_q3_E6` | `strict_ex` | 40 | 14 | 5 | 8 | 13 | +7.50 | 0.5811 | 1.0000 | Không |
| `holdout_unseen` | `3b_base_E6` → `3b_q3_E6` | `overall` | 48 | 20 | 5 | 8 | 15 | +6.25 | 0.5811 | 1.0000 | Không |
| `holdout_unseen` | `7b_base_E0` → `7b_base_E6` | `strict_ex` | 40 | 21 | 6 | 1 | 12 | -12.50 | 0.1250 | 0.8750 | Không |
| `holdout_unseen` | `7b_base_E0` → `7b_base_E6` | `overall` | 48 | 27 | 6 | 1 | 14 | -10.42 | 0.1250 | 0.8750 | Không |
| `holdout_unseen` | `7b_base_E0` → `7b_q7_E6` | `strict_ex` | 40 | 19 | 8 | 3 | 10 | -12.50 | 0.2266 | 1.0000 | Không |
| `holdout_unseen` | `7b_base_E0` → `7b_q7_E6` | `overall` | 48 | 25 | 8 | 3 | 12 | -10.42 | 0.2266 | 1.0000 | Không |
| `holdout_unseen` | `7b_base_E6` → `7b_q7_E6` | `strict_ex` | 40 | 15 | 7 | 7 | 11 | +0.00 | 1.0000 | 1.0000 | Không |
| `holdout_unseen` | `7b_base_E6` → `7b_q7_E6` | `overall` | 48 | 21 | 7 | 7 | 13 | +0.00 | 1.0000 | 1.0000 | Không |
| `holdout_unseen` | `3b_q3_E6` → `7b_q7_E6` | `strict_ex` | 40 | 16 | 6 | 6 | 12 | +0.00 | 1.0000 | 1.0000 | Không |
| `holdout_unseen` | `3b_q3_E6` → `7b_q7_E6` | `overall` | 48 | 22 | 6 | 6 | 14 | +0.00 | 1.0000 | 1.0000 | Không |

