# MODEL COMPARISON — `1.5B` vs `3B` vs `7B` (RQ3)

Tài liệu này so sánh toàn diện các mô hình theo ba tiêu chí: **độ chính xác**, **độ trễ / chi phí VRAM triển khai thực tế** (`GTX 1650 4 GB` cục bộ vs `Tesla T4 16 GB` cloud), và **tính phân tách mẫu số** (`Overall` trên toàn tập vs `Strict EX` chỉ tính câu SQL).

---

## 1. Bảng tổng hợp đối sánh các mô hình trên `VN-RetailSQL` (`test.json`, `n=78`, `66` SQL)

| Nhóm phần cứng | Mô hình | Cấu hình | Overall (`n=78`) | Wilson 95% CI | Strict EX (`n=66`) | ColInvEX | SubtableEX | EM | Valid SQL | Exec Viol | P50 (ms) |
|---|---|---|---:|---|---:|---:|---:|---:|---:|---:|---:|
| Local `4 GB` | `qwen2.5:1.5b` | `B0` | `1.28%` (`1/78`) | `[0.23, 6.91]` | `1.52%` | — | — | `0.00%` | `9.09%` | `24.36%` | `924.17` |
| Local `4 GB` | `qwen2.5:1.5b` | `B5` | `33.33%` (`26/78`) | `[23.87, 44.36]` | `21.21%` | — | — | `6.06%` | `90.91%` | `0.00%` | `1913.97` |
| Local `4 GB` | `qwen2.5-coder:3b` | `B0` | `5.13%` (`4/78`) | `[2.01, 12.46]` | `6.06%` | `6.06%` | `6.06%` | `3.03%` | `28.79%` | `20.51%` | `1490.60` |
| Local `4 GB` | `qwen2.5-coder:3b` | `B5` (pre-upgrade) | `47.44%` (`37/78`) | `[36.74, 58.38]` | `37.88%` | `39.39%` | `45.45%` | `10.61%` | `92.42%` | `0.00%` | `12143.96` |
| Local `4 GB` | **`qwen2.5-coder:3b`** | **`B5` (upgraded)** | `47.44%` (`37/78`) | `[36.74, 58.38]` | `37.88%` | `37.88%` | `43.94%` | `10.61%` | **`93.94%`** | **`0.00%`** | **`9078.38`** |
| Local `4 GB` | `qwen2.5-coder:3b` | `B5_plus` (upgraded) | `44.87%` (`35/78`) | `[34.33, 55.89]` | `34.85%` | `34.85%` | `39.39%` | `6.06%` | `89.39%` | `0.00%` | `16080.02` |
| T4 `16 GB` | **`3B Dual-Mode QLoRA v3`** | **`B6_direct` (`{"sql":...}`)** | **`52.56%` (`41/78`)** | `[41.62, 63.26]` | **`43.94%`** | `43.94%` | **`60.61%`** | **`27.27%`** | `83.33%` | **`0.00%`** | `13385.62` |
| T4 `16 GB` | `3B Dual-Mode QLoRA v3` | `B6_mixed_v2` (CoT plan+sql) | `38.46%` (`30/78`) | `[28.45, 49.56]` | `27.27%` | `27.27%` | `48.48%` | `15.15%` | `83.33%` | `0.00%` | `57269.04` |
| T4 `16 GB` | `3B Dual-Mode QLoRA v3` | `B6_mixed_v2_fs` (+FS) | `44.87%` (`35/78`) | `[34.33, 55.89]` | `34.85%` | `34.85%` | `45.45%` | `21.21%` | `83.33%` | `0.00%` | `53584.85` |
| T4 `16 GB` | `Qwen2.5-Coder-7B` | `B0` | `11.54%` (`9/78`) | `[6.19, 20.50]` | `13.64%` | `13.64%` | `13.64%` | `3.03%` | `42.42%` | `15.38%` | `3548.29` |
| T4 `16 GB` | `Qwen2.5-Coder-7B` | `B5` | `53.85%` (`42/78`) | `[42.86, 64.47]` | `45.45%` | — | `51.52%` | `9.09%` | `89.39%` | `0.00%` | `4135.72` |
| T4 `16 GB` | `Qwen2.5-Coder-7B` | `B5_plus` (`v3` 2-phase) | `55.13%` (`43/78`) | `[44.11, 65.67]` | `46.97%` | `51.52%` | `57.58%` | `6.06%` | `96.97%` | `0.00%` | `24848.21` |
| T4 `16 GB` | `Qwen2.5-Coder-7B` | `B6` (Naive SFT) | `44.87%` (`35/78`) | `[34.33, 55.89]` | `34.85%` | — | `46.97%` | `15.15%` | `93.94%` | `0.00%` | `5755.39` |
| **T4 `16 GB`** | **`Qwen2.5-Coder-7B`** | **`B6_mixed_v2` (QLoRA v2)** | **`66.67%` (`52/78`)** | **`[55.64, 76.13]`** | **`60.61%`** | **`62.12%`** | **`69.70%`** | **`37.88%`** | **`92.42%`** | **`0.00%`** | `35616.15` |
| T4 `16 GB` | `Qwen2.5-Coder-7B` | `B6_mixed_v2_fs` | `57.69%` (`45/78`) | `[46.62, 68.04]` | `50.00%` | `50.00%` | `65.15%` | `30.30%` | `92.42%` | `0.00%` | `45380.68` |

---

## 2. Đối sánh trên `val.json` (`n=79`) và `holdout_unseen.json` (`n=48`)

| Tập dữ liệu | Mô hình + Cấu hình | Overall | Strict EX | ColInvEX | SubtableEX | Valid SQL | P50 (ms) |
|---|---|---:|---:|---:|---:|---:|---:|
| `val.json` (`n=79`) | `qwen2.5-coder:3b B5` (Baseline) | `48.10%` (`38/79`) | `40.58%` | `40.58%` | `43.48%` | `95.65%` | `8473.75` |
| `val.json` (`n=79`) | **`qwen2.5-coder:3b B5` (Upgraded)** | **`59.49%` (`47/79`)** | **`53.62%`** | `53.62%` | `53.62%` | **`97.10%`** | **`5358.21`** |
| `holdout_unseen.json` (`n=48`) | `qwen2.5:1.5b B0` | `2.08%` (`1/48`) | `2.50%` | `2.50%` | `2.50%` | `20.00%` | `937.71` |
| `holdout_unseen.json` (`n=48`) | `qwen2.5:1.5b B5` | `25.00%` (`12/48`) | `15.00%` | `15.00%` | `20.00%` | `75.00%` | `4706.80` |
| `holdout_unseen.json` (`n=48`) | `qwen2.5-coder:3b B0` | `6.25%` (`3/48`) | `7.50%` | `7.50%` | `7.50%` | `40.00%` | `1163.55` |
| **`holdout_unseen.json` (`n=48`)** | **`qwen2.5-coder:3b B5` (Upgraded)** | **`52.08%` (`25/48`)** | **`47.50%`** | **`52.50%`** | **`55.00%`** | **`95.00%`** | **`8660.71`** |

---

## 3. Phân tích cân bằng Độ chính xác -- Độ trễ -- VRAM (RQ3)

1. **`1.5B` vs `3B` trên phần cứng cục bộ `GTX 1650 (4 GB)`:**
   - Cùng chạy vừa hoàn toàn trong `4 GB` VRAM (`~2,2 GB` cho `3B Q4_K_M`), nhưng `qwen2.5-coder:3b` (`B5`) đạt gấp đôi hiệu năng so với `qwen2.5:1.5b` (`B5`): trên `holdout_unseen` **`52.08%` vs `25.00%`** (`Strict EX 47.50% vs 15.00%`), và trên `test.json` **`47.44%` vs `33.33%`** (`Strict EX 37.88% vs 21.21%`).
2. **Khi nào dùng `B5` vs `B5_plus` vs `B6_mixed_v2`:**
   - Với **SLM `3B` chưa fine-tune** triển khai cục bộ cho chủ doanh nghiệp, **`B5` tối ưu hơn cả về độ chính xác lẫn tốc độ** (`59.49%` vs `51.90%` trên `val`; `52.08%` vs `50.00%` trên `holdout_unseen`; `47.44%` vs `44.87%` trên `test`), với độ trễ trung vị **`5.36s`–`9.08s`**.
   - Với **`7B` trên GPU `16 GB`**, `Mixed-Domain QLoRA v2` (`B6_mixed_v2`) kết hợp AST 2 pha đạt **`66.67%` Overall (`60.61%` Strict EX, `69.70%` SubtableEX, `37.88%` EM)**, chênh `+11.54 điểm %` so với `B5_plus` (`4–13`, `p_raw = 0.04904`, nhưng **`p_holm = 0.1172`** sau hiệu chỉnh Holm–Bonferroni `m=6` nên chỉ là tín hiệu thăm dò), độ trễ `P50 = 35.62s`. Khi bật lại Few-Shot trực tiếp (`B6_mixed_v2_fs`), hiệu năng mô hình đã fine-tune lại giảm về `57.69%` (`9–11`, `p_raw = 0.8238`, `p_holm = 0.8238`) do nhiễu ngữ cảnh dài.
3. **Kết quả đầy đủ `Dual-Mode 3B QLoRA v3` (`Kaggle Version 5`) — Báo cáo trung thực:**
   - Bộ dữ liệu `QLoRA v3` (`1.703` mẫu train, `r=32`, `alpha=64`, Dual-Mode `{"sql": ...}` / `{"plan": ..., "sql": ...}`, Completion-Only Loss Masking) đã chạy kiểm chứng qua Kaggle Version 4 & 5:
     - **Kaggle Version 4 (`scriptVersionId=384504646`):** Dừng sau `111.8s` tại Cell 2 trước khi huấn luyện do gói `sqlglot` cũ trên Kaggle thiếu thuộc tính `exp.Rank`. Đã vá tương thích `getattr` trong mã nguồn cục bộ và bổ sung nâng cấp `sqlglot>=30.0.0` trong Cell 1.
     - **Kaggle Version 5 (`scriptVersionId=384534008`):** Hoàn tất `100%` huấn luyện (`11.090,8s`, `train_loss = 0,0896`, `eval_loss = 0,1153`, `epoch = 2,0`) và đánh giá đầy đủ `78/78` mẫu cả 4 cấu hình (`experiments/vn_retailsql/eval_vn_retailsql_tier123_3b_test.json`): nhánh trực tiếp **`B6_direct` đạt `52,56%` Overall / `43,94%` Strict EX / `60,61%` SubtableEX / `27,27%` EM** (vượt nhánh CoT `B6_mixed_v2 = 38,46%`, nhảy nhóm `subquery_cte_window` từ `0% -> 40%`, `multi_table_join` `80%`, `0%` vi phạm thực thi; `11–15`, `p = 0,5572` so với `3B B5`). Tại bước gộp CPU sang `GGUF`, thư viện Kaggle gặp xung đột `torchao==0.10.0 < 0.16.0` từ `peft` nên chưa xuất được tệp `.gguf` trực tiếp trên Kaggle (đã lưu adapter `b6_3b_adapter.zip`); máy Ollama cục bộ tiếp tục phục vụ `qwen2.5-coder:3b (Q4_K_M)`.
