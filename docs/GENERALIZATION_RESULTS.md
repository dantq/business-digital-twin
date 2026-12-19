# GENERALIZATION RESULTS — MULTI-DOMAIN (`MultiSpider-VI`) & UNSEEN RETAIL HOLDOUT (`holdout_unseen.json`)

**Mục tiêu nghiên cứu (RQ4 & Track C):** Đánh giá khả năng tổng quát hóa của hệ thống `VN-Text2SQL` trên:
1. **Đa miền ngoài bán lẻ (`MultiSpider-VI`, SQLite dialect):** `1.034` câu hỏi tiếng Việt trên `20` CSDL hoàn toàn khác miền (hàng không, giáo dục, âm nhạc, vật nuôi, bất động sản, v.v.), **không dùng từ điển nghiệp vụ bán lẻ**.
2. **Tập giữ kín nội miền mới (`holdout_unseen.json`, PostgreSQL `twin`):** `48` câu hỏi mới hoàn toàn (`40` SQL + `5` refuse + `3` clarify, `44` `query_family` mới, **`0%` trùng lắp** với `train.json` / `val.json` / `test.json`, `SHA-256 = ECA70283D0494C163599CCC53F5CB631C8812FDC0DF32C11B9153F447569491A`).

---

## 1. Xác minh tính tách biệt dữ liệu huấn luyện (Zero Leakage Audit)

- Tập huấn luyện `Mixed-Domain QLoRA v2` chỉ sử dụng `136` CSDL từ `multispider_vi_train` (đã loại bỏ tường minh toàn bộ `20` CSDL của `MultiSpider-VI dev_vi`: `battle_death`, `car_1`, `concert_singer`, `course_teach`, `cre_Doc_Template_Mgt`, `dog_kennels`, `employee_hire_evaluation`, `flight_2`, `museum_visit`, `network_1`, `orchestra`, `pets_1`, `poker_player`, `real_estate_properties`, `singer`, `student_transcripts_tracking`, `tvshow`, `voter_1`, `world_1`, `wta_1`).
- Do đó, `100%` câu hỏi `MultiSpider-VI dev_vi` (`n=1.034`) và `100%` câu hỏi `holdout_unseen.json` (`n=48`) là **unseen schemas / unseen query families** đối với mọi mô hình `1.5B`, `3B`, `7B B5_zs` và `7B B6_mixed_v2`.

---

## 2. Kết quả Schema Retrieval trên `MultiSpider-VI` (`n=1.034` và `n=256` CSDL lớn)

Nguồn: [`multispider_vi_retrieval_dev.json`](../experiments/vn_retailsql/multispider_vi_retrieval_dev.json) (`top_k=4`, `20` CSDL).

| Cấu hình Retrieval | All 20 DBs Recall (`n=1.034`) | All 20 DBs Full Cov. | Large DBs (`>=5` bảng, `n=256`) Recall | Large DBs Full Cov. | Large DBs Table F1 | Avg Tables Sent (Large) | Value Linking Hit |
|---|---:|---:|---:|---:|---:|---:|---:|
| `R0_full_schema` | `100.00%` | `100.00%` | `100.00%` | `100.00%` | `35.75%` | `8.15` | `0.00%` |
| `R1_bm25_en_only` | `90.56%` | `86.36%` | `61.88%` | `44.92%` | `36.04%` | `4.00` | `0.00%` |
| `R2_bm25_vi_schema` | **`99.15%`** | **`98.26%`** | **`96.55%`** | **`92.97%`** | **`55.54%`** | `4.00` | `0.00%` |
| `R3_hybrid_vi_fk` | `98.95%` | `97.68%` | `95.77%` | `90.62%` | `54.92%` | `4.00` | `0.00%` |
| `R4_hybrid_vi_fk_val` | `98.95%` | `97.68%` | `95.77%` | `90.62%` | `54.92%` | **`4.00`** | **`12.28%`** |

**Nhận xét khoa học (RQ1/RQ4):** Trên nhóm CSDL nhiều bảng (`n=256`), chỉ dùng tên bảng/cột tiếng Anh gốc (`R1`) cho tỷ lệ phủ đủ bảng khá thấp (`44.92%` Full Coverage). Khi bổ sung mô tả/từ khóa tiếng Việt không phụ thuộc miền (`R2`), Table Recall tăng vọt từ **`61.88%` → `96.55%`**, Full Coverage tăng **`44.92%` → `92.97%`**, đồng thời giảm trung bình số bảng đưa vào prompt từ **`8.15` xuống `4.00`** bảng; `EntityValueLinker` không phụ thuộc miền hỗ trợ nối giá trị thực tế cho `12.28%` câu hỏi.

---

## 3. Thực nghiệm đa miền `MultiSpider-VI` (`n=100`, bao phủ `20/20` CSDL)

Nguồn: [`ablation_multispider_vi_qwen2.5_1.5b_dev.json`](../experiments/vn_retailsql/ablation_multispider_vi_qwen2.5_1.5b_dev.json), [`ablation_multispider_vi_Qwen_Qwen2.5-Coder-7B-Instruct_dev.json`](../experiments/vn_retailsql/ablation_multispider_vi_Qwen_Qwen2.5-Coder-7B-Instruct_dev.json), [`eval_multispider_vi_100_tier123_7b_v2.json`](../experiments/vn_retailsql/eval_multispider_vi_100_tier123_7b_v2.json) và [`statistical_audit_recomputed.json`](../experiments/vn_retailsql/statistical_audit_recomputed.json).

### 3.1. Mô hình nhỏ cục bộ `qwen2.5:1.5b` (`n=100`, SQLite)
| Cấu hình | EX / Overall (`n=100`) | Wilson 95% CI | EM | Valid SQL | Draft Viol | Exec Viol | P50 (ms) | Ghi chú đối chứng (`vs B0`) |
|---|---:|---|---:|---:|---:|---:|---:|---|
| `B0` (Full schema, no AST) | `34.0%` | `[25.46, 43.72]` | `7.0%` | `77.0%` | `0.0%` | `0.0%` | `461.74` | Baseline `1.5B` |
| `B1` (`B0` + Naive Retail Few-Shot) | `37.0%` | `[28.18, 46.78]` | `22.0%` | `54.0%` | `15.0%` | `15.0%` | `727.79` | `11–14`, `p=0.6900` |
| `B3` (Schema RAG + Few-Shot) | `45.0%` | `[35.61, 54.76]` | `31.0%` | `64.0%` | `7.0%` | `7.0%` | `1643.74` | `6–17`, `p=0.0347` |
| `B5` (Full + Retail Few-Shot + Repair) | `45.0%` | `[35.61, 54.76]` | `30.0%` | `71.0%` | `4.0%` | `0.0%` | `1095.28` | `7–18`, `p=0.0433` |
| **`B5_zs`** (`B5` + Zero-Shot Dialect Rescue) | **`45.0%`** | `[35.61, 54.76]` | `11.0%` | **`88.0%`** | **`0.0%`** | **`0.0%`** | `1388.16` | Tăng `Valid SQL` `71% → 88%` |
| `B5_plus_zs` (CoT Planning on `1.5B`) | `22.0%` | `[15.00, 31.07]` | `1.0%` | `72.0%` | `2.0%` | `0.0%` | `4711.47` | **Thất bại trên `1.5B`:** `26–3` vs `B5_zs` (`p=1.5236e-05`) |
| `B5_plus_nocot_zs` | `45.0%` | `[35.61, 54.76]` | `12.0%` | `88.0%` | `0.0%` | `0.0%` | `2466.48` | Khẳng định CoT dài gây quá tải `1.5B` |

### 3.2. Mô hình `Qwen/Qwen2.5-Coder-7B-Instruct` (`n=100`, GPU T4, SQLite)
| Cấu hình | EX / Overall (`n=100`) | Wilson 95% CI | Cluster 95% CI | EM | Valid SQL | P50 (ms) | Kiểm định McNemar đáng chú ý |
|---|---:|---|---|---:|---:|---:|---|
| `B0` (Full schema SQLite) | `69.0%` | `[59.37, 77.22]` | `[59.41, 78.79]` | `36.0%` | `95.0%` | `1232.23` | Baseline sạch |
| `B1` (`B0` + Naive Retail Few-Shot) | `52.0%` | `[42.32, 61.54]` | `[41.00, 62.50]` | `35.0%` | `72.0%` | `1295.39` | **Nhiễu âm nặng vs `B0`:** `17–0`, **`p=1.5259e-05`** (`-17 pp`) |
| `B3` (RAG + Retail Few-Shot) | `63.0%` | `[53.22, 71.82]` | — | `41.0%` | `81.0%` | `1701.88` | Thấp hơn `B5` (`0–6`, `p=0.03125`) |
| `B5` (Full + Retail Few-Shot + Repair) | `69.0%` | `[59.37, 77.22]` | — | `43.0%` | `92.0%` | `1812.96` | Repair phục hồi phần lớn nhiễu few-shot (`7–7` vs `B0`) |
| `B5_zs` (Zero-Shot ngoài miền) | `74.0%` | `[64.63, 81.60]` | — | `36.0%` | **`97.0%`** | `1608.95` | Vượt `B0` `+5 pp` (`3–8`, `p=0.2266`) |
| `B5_plus_zs` (`v2`) | `75.0%` | `[65.70, 82.45]` | — | `30.0%` | `97.0%` | `15057.33` | Cải thiện ổn định |
| `B6_mixed_plus_zs` (Mixed v1) | `67.0%` | `[57.31, 75.44]` | — | `40.0%` | `97.0%` | `7967.83` | Phiên bản v1 trước lọc leak/length |
| **`B6_mixed_v2_plus_zs` (Mixed v2)** | **`77.0%`** | **`[67.85, 84.16]`** | **`[69.31, 84.85]`** | **`50.0%`** | **`97.0%`** | `13666.25` | `Table F1 = 0.9860`, `Col F1 = 0.9571` (`6–8` vs `B5_plus_zs`, `p=0.7905`) |

**Phát hiện quan trọng (Cross-Domain Contamination & Zero-Shot Rescue):** Chèn trực tiếp ví dụ Few-Shot bán lẻ vào bài toán ngoài miền (`B1` trên `7B`) làm Execution Accuracy tụt nghiêm trọng từ **`69.0%` xuống `52.0%`** (`17–0`, `p = 1.5259e-05`). Khi tự động kích hoạt chế độ **Zero-Shot Dialect Rescue (`_zs`)** bỏ qua Few-Shot bán lẻ khi nhận diện ngoài miền, `7B` phục hồi lên `74.0%`–`75.0%`, và bản huấn luyện đa miền không rò rỉ `Mixed-Domain QLoRA v2` (`B6_mixed_v2_plus_zs`) đạt **`77.0%` EX** và **`50.0%` Exact Match** (`+20 điểm %` EM so với `B5_plus_zs`).

---

## 4. Benchmark quy mô lớn `MultiSpider-VI` (`n=1.000`, `7B B5_zs`)

Nguồn: [`eval_multispider_vi_1000_Qwen_Qwen2.5-Coder-7B-Instruct_dev.json`](../experiments/vn_retailsql/eval_multispider_vi_1000_Qwen_Qwen2.5-Coder-7B-Instruct_dev.json).

- **Tổng thể (`n=1.000`, `20` CSDL):** **EX = `65.30%` (`653/1.000`)**, Wilson 95% CI **`[62.30%, 68.19%]`**, Cluster Bootstrap CI **`[58.70%, 73.47%]`**, **EM = `28.50%`**, **Valid SQL = `96.40%`**, Executed Safety Violation = **`0.00%`**, **P50 = `1492.54 ms`**, **P95 = `3962.08 ms`**. (Đã kiểm toán chéo bản Colab & bản chấm lại cục bộ: **`0` khác biệt từng câu**; tên cấu hình chuẩn trên `n=100` là `B6_mixed_v2_plus_zs`, không phải `B6_mixed_v2_zs`.)

| Phân tầng | Tổng mẫu | Đạt | EX (%) | EM (%) | Valid SQL (%) | Wilson 95% CI |
|---|---:|---:|---:|---:|---:|---|
| Độ khó `easy` | `240` | `216` | **`90.00%`** | `53.33%` | `98.75%` | `[85.55, 93.19]` |
| Độ khó `medium` | `431` | `268` | `62.18%` | `23.20%` | `97.45%` | `[57.51, 66.63]` |
| Độ khó `hard` | `168` | `105` | `62.50%` | `26.79%` | `95.24%` | `[54.98, 69.46]` |
| Độ khó `extra` | `161` | `64` | `39.75%` | `7.45%` | `91.30%` | `[32.52, 47.46]` |
| Độ dài `short` (`<=14` từ) | `332` | `271` | **`81.63%`** | `43.07%` | `99.40%` | `[77.11, 85.42]` |
| Độ dài `medium` (`15-20` từ) | `347` | `213` | `61.38%` | `24.21%` | `95.10%` | `[56.16, 66.35]` |
| Độ dài `long` (`>=21` từ) | `321` | `169` | `52.65%` | `18.07%` | `94.70%` | `[47.19, 58.05]` |

---

## 5. Kết quả trên tập giữ kín hoàn toàn mới nội miền `holdout_unseen.json` (`n=48`)

Nguồn: [`eval_holdout_unseen_1_5b.json`](../experiments/vn_retailsql/eval_holdout_unseen_1_5b.json), [`eval_holdout_unseen_3b.json`](../experiments/vn_retailsql/eval_holdout_unseen_3b.json) (`40` SQL + `5` refuse + `3` clarify, `44` `query_family` mới, **`0%` trùng với `train`/`val`/`test`**).

| Mô hình (Local 4 GB) | Cấu hình | Overall (`n=48`) | Wilson 95% CI | Strict EX (`n=40`) | ColInvEX | SubtableEX | Valid SQL | Refusal Recall | Clarify Acc | Exec Viol | P50 (ms) | McNemar `vs B0` |
|---|---|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|---|
| `qwen2.5:1.5b` | `B0` | `2.08%` (`1/48`) | `[0.37, 10.90]` | `2.50%` | `2.50%` | `2.50%` | `20.00%` | `0.00%` | `0.00%` | `14.58%` | `937.71` | Baseline |
| `qwen2.5:1.5b` | `B5` | `25.00%` (`12/48`) | `[14.92, 38.78]` | `15.00%` | `15.00%` | `20.00%` | `75.00%` | `100.00%` | `33.33%` | `0.00%` | `4706.80` | `0–11`, **`p=9.7656e-04`** |
| `qwen2.5-coder:3b` | `B0` | `6.25%` (`3/48`) | `[2.15, 16.84]` | `7.50%` | `7.50%` | `7.50%` | `40.00%` | `0.00%` | `0.00%` | `14.58%` | `1163.55` | Baseline |
| `qwen2.5-coder:3b` | **`B5`** | **`52.08%` (`25/48`)** | **`[38.33, 65.53]`** | **`47.50%` (`[32.94, 62.50]`)** | **`52.50%`** | **`55.00%`** | **`95.00%`** | **`100.00%`** | `33.33%` | **`0.00%`** | `8660.71` | `1–23`, `p_raw=2.9802e-06`, **`p_holm=1.4901e-05`** |
| `qwen2.5-coder:3b` | `B5_plus` | `50.00%` (`24/48`) | `[36.39, 63.61]` | `45.00%` | `50.00%` | `50.00%` | `87.50%` | `100.00%` | `33.33%` | `0.00%` | `16432.55` | `2–23`, `p=1.9431e-05` |

### Nhận xét tổng quát hóa trên `holdout_unseen.json`
1. **Không xảy ra sụp đổ tổng quát hóa:** Hệ thống `qwen2.5-coder:3b` + `B5` sau khi tối ưu trên `val.json` đạt **`52.08%` Overall (`47.50%` Strict EX, `55.00%` SubtableEX, `95.00%` Valid SQL)** trên `48` câu hoàn toàn chưa từng thấy, vượt `1.5B B5` hơn gấp đôi (`52.08%` vs `25.00%`) và vượt `3B B0` **`+45.83 điểm %`** (`p = 2.9802e-06`).
2. **Đánh giá trung thực điểm yếu lộ ra ở tập chưa từng thấy:** Mặc dù `Refusal Recall` đạt `5/5 (100%)`, có `1` câu SQL hợp lệ bị từ chối nhầm (`false_refusal`), và chỉ `1/3 (33.33%)` câu `clarify` mới được nhận diện đúng — cho thấy bộ lọc mơ hồ dựa trên quy tắc vẫn cần mở rộng hoặc thay bằng bộ phân loại ngữ nghĩa học có giám sát trong hướng phát triển tiếp theo.
