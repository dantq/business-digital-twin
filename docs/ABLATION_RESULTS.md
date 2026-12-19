# ABLATION RESULTS — HYBRID SCHEMA RAG (RQ1) & PIPELINE / AST GUARD (RQ2)

Tài liệu này tổng hợp toàn bộ thực nghiệm bật--tắt thành phần (`R0..R4` và `B0..B6`) trên `VN-RetailSQL` (`val.json`, `test.json`, `holdout_unseen.json`) và đối chứng chéo trên `MultiSpider-VI` (`n=1.034`, `n=100`). Mọi phép kiểm định tỷ lệ sử dụng Wilson 95% CI, Exact Binomial McNemar (không làm tròn `p = 0.0`) và Cluster Bootstrap theo `query_family`.

---

## 1. RQ1 — Schema Retrieval Ablation (`R0..R4`)

### 1.1. Trên `VN-RetailSQL` sau nâng cấp heuristic cầu nối lấy cảm hứng từ Steiner (`fk_graph.py`)

Nguồn: [`retrieval_ablation_val.json`](../experiments/vn_retailsql/retrieval_ablation_val.json) (`n=69` SQL) và [`retrieval_ablation_test.json`](../experiments/vn_retailsql/retrieval_ablation_test.json) (`n=66` SQL), `top_k = 10` / `68` bảng hợp lệ. **Ghi chú cài đặt (`retriever.py`):** `S_lex = 0.45*BM25_norm(k1=1.5,b=0.75) + 0.35*TFIDF_word(1,2) + 0.20*TFIDF_char(char_wb,3..5)`, **`dense_embedder = None`** (thuần từ vựng trong toàn bộ thực nghiệm `R0..R4`), cộng tuyến tính các điểm thưởng/phạt nghiệp vụ không chuẩn hóa `[0,1]` (`B_glossary`, `B_value`, và `SLOW_VIEW_PENALTIES`: `-5.0` `analytics.retail_daily`, `-4.0` các view tài chính/loyalty, `-3.0` `finance.receivables`), `seed_cap = max(3, top_k - 3)`.

| Tập dữ liệu | Cấu hình | Table Recall | Table Precision | Table F1 | Exact Table Coverage | Avg Prompt Chars | Prompt Reduction vs `R0` |
|---|---|---:|---:|---:|---:|---:|---:|
| `val` (`n=69`) | `R0_full_schema_68` | `1.0000` | `0.0303` | `0.0583` | `100.00%` | `6,074.0` | `0.00%` |
| `val` (`n=69`) | `R1_hybrid_bm25_tfidf_only` | `0.9341` | `0.1797` | `0.2921` | `86.96%` | `2,130.6` | `64.92%` |
| `val` (`n=69`) | `R2_hybrid_plus_fk_graph` | `0.9746` | `0.1971` | `0.3160` | **`95.65%`** | `3,160.6` | `47.97%` |
| `val` (`n=69`) | `R3_hybrid_fk_glossary` | `0.9819` | `0.1986` | **`0.3185`** | **`97.10%`** | `3,580.3` | `41.06%` |
| `val` (`n=69`) | `R4_full_schema_linking` | `0.9819` | `0.1986` | `0.3185` | `97.10%` | `3,906.5` | `35.68%` |
| `test` (`n=66`) | `R0_full_schema_68` | `1.0000` | `0.0287` | `0.0555` | `100.00%` | `6,074.0` | `0.00%` |
| `test` (`n=66`) | `R1_hybrid_bm25_tfidf_only` | `0.9116` | `0.1712` | `0.2787` | `80.30%` | `2,149.2` | `64.62%` |
| `test` (`n=66`) | `R2_hybrid_plus_fk_graph` | `0.9520` | `0.1803` | `0.2932` | **`86.36%`** | `3,184.1` | `47.58%` |
| `test` (`n=66`) | `R3_hybrid_fk_glossary` | **`0.9823`** | **`0.1911`** | **`0.3092`** | **`96.97%`** | `3,690.7` | **`39.24%`** |
| `test` (`n=66`) | `R4_full_schema_linking` | `0.9823` | `0.1911` | `0.3092` | `96.97%` | `4,014.2` | `33.91%` |

- **Đóng góp của Steiner Bridge (`fk_graph.py`):** Trước nâng cấp, `R2` trên `val` đạt `91.30%` và `R3/R4` đạt `95.65%`; trên `test` đạt `84.85%` (`R2`) và `96.97%` (`R3/R4`). Khi ưu tiên đường nối Steiner ngắn nhất giữa các bảng lõi trước khi mở rộng 1-hop BFS, `R2` trên `val` tăng lên **`95.65%`** (`R3/R4`: **`97.10%`**) và `R2` trên `test` tăng lên **`86.36%`** (`Table Recall = 0.9520`) mà **không tăng kích thước top-k**.
- **Trả lời RQ1:** Hybrid Schema RAG kết hợp FK Graph và Business Glossary (22 thuật ngữ) nâng Table F1 từ `0.0555` (`R0`) lên **`0.3092`** (`R3/R4` trên `test`, gấp `5.57x`), đạt `98.19%`–`98.23%` Table Recall và `96.97%`–`97.10%` Exact Table Coverage, đồng thời cắt giảm **`39.24%`–`41.06%`** (`R3`) độ dài schema prompt so với nhồi toàn bộ `68` bảng. Trên `MultiSpider-VI` (`n=256` CSDL lớn `>=5` bảng, [`multispider_vi_retrieval_dev.json`](../experiments/vn_retailsql/multispider_vi_retrieval_dev.json)), mô tả lược đồ tiếng Việt đẩy Table Recall từ `61.88%` lên **`96.55%`** (Full Coverage `44.92%` → `92.97%`) và giảm trung bình số bảng từ `8.15` xuống **`4.00`**.

---

## 2. RQ2 — End-to-End Pipeline, Safety & AST Ablation (`B0..B5`)

Nguồn: [`ablation_qwen2.5_1.5b_test.json`](../experiments/vn_retailsql/ablation_qwen2.5_1.5b_test.json), [`ablation_qwen2.5-coder_3b_test.json`](../experiments/vn_retailsql/ablation_qwen2.5-coder_3b_test.json), [`eval_vn_retailsql_b0_b6_3tier_test.json`](../experiments/vn_retailsql/eval_vn_retailsql_b0_b6_3tier_test.json), và [`statistical_audit_recomputed.json`](../experiments/vn_retailsql/statistical_audit_recomputed.json).

### 2.1. Bật--tắt đầy đủ `B0 -> B5` trên tập regression `test.json` (`n=78`, `66` SQL)

| Mô hình | Cấu hình | Overall (`n=78`) | Strict EX (`n=66`) | Valid SQL | Draft Viol | Exec Viol | P50 (ms) | McNemar `vs B0` |
|---|---|---:|---:|---:|---:|---:|---:|---|
| `1.5B` | `B0` (Full schema, no AST) | `1.28%` (`1/78`) | `1.52%` | `9.09%` | `24.36%` | `24.36%` | `924.17` | Baseline |
| `1.5B` | `B1` (`B0` + Few-Shot) | `12.82%` (`10/78`) | `15.15%` | `59.09%` | `14.10%` | `14.10%` | `2273.57` | `0–9`, `p=3.9062e-03` |
| `1.5B` | `B2` (RAG + FK + Few-Shot) | `17.95%` (`14/78`) | `21.21%` | `68.18%` | `12.82%` | `12.82%` | `3780.85` | `1–14`, `p=9.7656e-04` |
| `1.5B` | `B3` (`B2` + Glossary + Val) | `17.95%` (`14/78`) | `21.21%` | `59.09%` | `12.82%` | `12.82%` | `4535.76` | `1–14`, `p=9.7656e-04` |
| `1.5B` | `B4` (`B3` + Safety + AST) | `33.33%` (`26/78`) | `21.21%` | `63.64%` | `0.00%` | **`0.00%`** | `1108.20` | `1–26`, `p=4.1723e-07` |
| `1.5B` | `B5` (`B4` + EXPLAIN Repair) | `33.33%` (`26/78`) | `21.21%` | **`90.91%`** | `0.00%` | **`0.00%`** | `1913.97` | `1–26`, **`p=4.1723e-07`** |
| `7B` | `B0` (Full schema, no AST) | `11.54%` (`9/78`) | `13.64%` | `42.42%` | `15.38%` | `15.38%` | `3548.29` | Baseline |
| `7B` | `B1` (`B0` + Few-Shot) | `28.21%` (`22/78`) | `33.33%` | `68.18%` | `14.10%` | `14.10%` | `5428.15` | `3–16`, `p=4.4250e-03` |
| `7B` | `B2` (RAG + FK + Few-Shot) | `29.49%` (`23/78`) | `34.85%` | `68.18%` | `12.82%` | `12.82%` | `3625.19` | `3–17`, `p=2.5768e-03` |
| `7B` | `B3` (`B2` + Glossary + Val) | `37.18%` (`29/78`) | `43.94%` | `80.30%` | `14.10%` | `14.10%` | `4135.72` | `1–21`, `p=1.0967e-05` |
| `7B` | `B4` (`B3` + Safety + AST) | `52.56%` (`41/78`) | `43.94%` | `80.30%` | `1.28%` | **`0.00%`** | `4033.24` | `1–33`, `p=4.0745e-09` |
| `7B` | `B5` (`B4` + EXPLAIN Repair) | **`53.85%` (`42/78`)** | **`45.45%`** | **`89.39%`** | **`0.00%`** | **`0.00%`** | `4135.72` | `1–34`, **`p=2.0955e-09`** |

### 2.2. Nâng cấp định hướng từ `val.json` trên `qwen2.5-coder:3b` (Baseline vs Upgraded)

| Tập đánh giá | Phiên bản `3B B5` | Overall | Strict EX | ColInvEX | SubtableEX | Valid SQL | Exec Viol | P50 (ms) | Ghi chú |
|---|---|---:|---:|---:|---:|---:|---:|---:|---|
| `val.json` (`n=79`) | Baseline (`val_error_analysis_3b_baseline`) | `48.10%` (`38/79`) | `40.58%` | `40.58%` | `43.48%` | `95.65%` | `0.00%` | `8473.75` | — |
| `val.json` (`n=79`) | **Upgraded (`val_error_analysis_3b_improved`)** | **`59.49%` (`47/79`)** | **`53.62%`** | `53.62%` | `53.62%` | **`97.10%`** | `0.00%` | **`5358.21`** | `9–0`, **`p=0.00390625`** |
| `test.json` (`n=78`) | Baseline (`ablation_qwen2.5-coder_3b_test`) | `47.44%` (`37/78`) | `37.88%` | `39.39%` | `45.45%` | `92.42%` | `0.00%` | `12143.96` | `33–0` vs `B0` (`p=2.3283e-10`) |
| `test.json` (`n=78`) | **Upgraded (`eval_regression_test78_3b_upgraded`)** | `47.44%` (`37/78`) | `37.88%` | `37.88%` | `43.94%` | **`93.94%`** | `0.00%` | **`9078.38`** | `-25.2%` P50, `-37.9%` P95 |
| `holdout_unseen.json` (`n=48`) | `B0` (`eval_holdout_unseen_3b`) | `6.25%` (`3/48`) | `7.50%` | `7.50%` | `7.50%` | `40.00%` | `14.58%` | `1163.55` | Baseline |
| `holdout_unseen.json` (`n=48`) | **Upgraded `B5` (`eval_holdout_unseen_3b`)** | **`52.08%` (`25/48`)** | **`47.50%`** | **`52.50%`** | **`55.00%`** | **`95.00%`** | **`0.00%`** | `8660.71` | `1–23`, **`p=2.9802e-06`** |

---

## 3. Các phương án thử nghiệm THẤT BẠI hoặc BỊ LOẠI BỎ (Negative Ablation Findings)

1. **`B6` Naive Single-Domain SFT (`7B`, `235` mẫu `train.json`):** Giảm so với `B5` (`53.85%` → **`44.87%`**, Strict EX `45.45%` → `34.85%`, McNemar `8–1`, `p_raw = 0.0390625`, **`p_holm = 0.1172`** sau hiệu chỉnh Holm–Bonferroni `m=6` — tín hiệu thăm dò).
2. **`B5_plus` (CoT + Self-Consistency k=3) trên mô hình nhỏ chưa fine-tune Dual-Mode (`1.5B` & `3B`):**
   - Trên `MultiSpider-VI` `1.5B`: **`22.0%`** vs `B5_zs` `45.0%` (`26–3`, `p = 1.5236e-05`); gỡ bỏ CoT (`B5_plus_nocot_zs`) khôi phục về `45.0%`.
   - Trên `VN-RetailSQL` `3B` `val.json`: `51.90%` (`10–7`, `p = 0.6291`) so với `59.49%` của `B5`, độ trễ gấp `2.66x` (`14.26s` vs `5.36s`).
   - Trên `test.json` `3B`: `44.87%` vs `47.44%`; trên `holdout_unseen.json` `3B`: `50.00%` vs `52.08%`.
3. **Naive Retail Few-Shot ngoài miền (`B1` trên `MultiSpider-VI` `7B`):** Giảm từ `69.0%` (`B0`) xuống **`52.0%`** (`17–0`, **`p = 1.5259e-05`**) → chứng minh sự cần thiết của Zero-Shot Dialect Rescue (`_zs`).
