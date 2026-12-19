# EVALUATION REPORT — VN-TEXT2SQL (2026-12-19)

Báo cáo tổng hợp đầy đủ toàn bộ kết quả thực nghiệm đã khóa JSON của hệ thống **VN-Text2SQL** (trợ lý Text-to-SQL tiếng Việt trên cơ sở dữ liệu bán lẻ mô phỏng PostgreSQL 18.6 `twin`, `20,18 GB`), đồng bộ 1:1 với bản khóa luận [`thesis-final-text2sql-2026-12-18.pdf`](../thesis-final-text2sql-2026-12-18.pdf) và các tệp JSON trong [`experiments/vn_retailsql/`](../experiments/vn_retailsql/).

---

## 1. Khóa toàn vẹn dữ liệu & Kiểm toán thực thi sống (`C2, C3`)

| Tập dữ liệu | Số mẫu | SQL / TC / HL | SHA-256 | Live PG Determinism |
|---|---:|---|---|---|
| `benchmarks/vn_retailsql/train.json` | `263` | `235 / 20 / 8` | `F4DA1F4B25E999EBF528DAC5390075BADAD0BF70CDA9270CD567B33867AF9444` | `235/235` (`0` non-det) |
| `benchmarks/vn_retailsql/val.json` | `79` | `69 / 5 / 5` | `0FA259C31B1226AE6F0CCFAA5060BBDCE1C90E68BADF7B08708D7834EA441308` | `69/69` (`0` non-det) |
| `benchmarks/vn_retailsql/test.json` | `78` | `66 / 10 / 2` | `312688307BF0E8B37080651ACEF16D74B03C838B04E6D797E87D1D6265C8CA6B` | `66/66` (`0` non-det) |
| `benchmarks/vn_retailsql/holdout_unseen.json` | `48` | `40 / 5 / 3` | `ECA70283D0494C163599CCC53F5CB631C8812FDC0DF32C11B9153F447569491A` | `40/40` (`0` non-det) |
| `benchmarks/vn_retailsql/valid_empty_diagnostic.json` | `20` | `20 / 0 / 0` | `3809CABD25016A73FC604225B35A471834FC80F6EFA694F33523252ED3D30BB9` | `20/20` (`0` rows, `0` err) |

- Tổng cộng **`430/430`** truy vấn SQL chuẩn chạy thành công, tất định tuyệt đối trên PostgreSQL 18.6 (`rq1_baselines_and_selective_answering.json`).

---

## 2. RQ1 — Hybrid Schema RAG, Đường cơ sở truy xuất & Chi phí `P_cost` (`B4, F2, H6`)

Nguồn: `rq1_baselines_and_selective_answering.json`, `retrieval_ablation_{val,test}.json`, `pcost_sensitivity_audit.json`.

| Phương pháp (`k=8`) | Recall `val` | Cov `val` | Recall `test` | Cov `test` | Recall `holdout` | Cov `holdout` |
|---|---:|---:|---:|---:|---:|---:|
| `BM25` thuần (+phạt view) | `89,78%` | `78,26%` | `87,12%` | `75,76%` | `87,92%` | `75,00%` |
| `TF-IDF` từ (+phạt view) | `93,04%` | `86,96%` | `90,66%` | `80,30%` | `91,67%` | `82,50%` |
| `SVD/LSA` dày đặc `48` chiều | `95,65%` | `88,41%` | `89,90%` | `80,30%` | `93,75%` | `90,00%` |
| `BM25 + SVD` RRF (`k=60`) | `94,28%` | `86,96%` | `86,62%` | `72,73%` | `90,83%` | `82,50%` |
| `R1` (Từ vựng lai) | `91,23%` | `82,61%` | `90,15%` | `80,30%` | `89,17%` | `77,50%` |
| `R2` (`+ Cầu nối BFS`) | **`97,46%`** | **`95,65%`** | `92,17%` | `84,85%` | `92,50%` | `87,50%` |
| **`R3/R4` (`+ Từ điển 22`)** | `96,59%` | `89,86%` | **`97,73%`** | **`95,45%`** | **`98,75%`** | **`97,50%`** |

- Ở `k=10`: `R3/R4` đạt `98,19%` (`val`) / `98,23%` (`test`) Table Recall, `97,10%` / `96,97%` Full Coverage, giảm `39,24%–41,06%` (`R3`) độ dài lược đồ.
- Độ nhạy trọng số `+-20%` (`H6`): tạo vùng phẳng ổn định (`0,00–0,36` đ%).
- `P_cost` + `skip_slow`: giảm tỷ lệ lọt view nặng từ `65,0%–76,8%` xuống **`0,00%`** mà giữ nguyên độ phủ bảng đúng (`finance.receivables` chạy nhanh `46,7 ms` nhưng đang nằm trong nhóm loại trừ chung).

---

## 3. RQ2 — Tách nhân tử Safety vs AST, Kiểm thử đột biến, RBAC PG, B1 & B2

Nguồn: `ablation_qwen2.5-coder_3b_full_b0_b5_test.json`, `factorial_safety_ast_3b_7b_test.json`, `ast_mutation_and_security_audit.json`, `b1_b2_b9_b10_rigor_results.json`.

### 3.1. Bật–tắt từng bậc & Kiểm định bước kế cận trên `Strict EX` (`n=66` SQL, `B2`)

| Mô hình | `B0 -> B1` | `B1 -> B2` | `B2 -> B3` | `B3 -> B4` | `B4 -> B5` |
|---|---|---|---|---|---|
| `1.5B` | `1,52% -> 13,64%` (`8/0`, **`p=0,00781`**) | `13,64% -> 19,70%` (`6/2`, `p=0,289`) | `19,70% -> 22,73%` (`3/1`, `p=0,625`) | `0/0` (`p=1,0`) | `2/2` (`p=1,0`) |
| `3B` | `6,06% -> 21,21%` (`10/0`, **`p=0,00195`**) | `21,21% -> 30,30%` (`8/2`, `p=0,109`) | `30,30% -> 34,85%` (`6/3`, `p=0,508`) | `0/0` (`p=1,0`) | `34,85% -> 37,88%` (`2/0`, `p=0,50`) |
| `7B` | `13,64% -> 33,33%` (`16/3`, **`p=0,00443`**) | `33,33% -> 34,85%` (`4/3`, `p=1,0`) | `34,85% -> 43,94%` (`6/0`, **`p=0,03125`**) | `0/0` (`p=1,0`) | `43,94% -> 45,45%` (`1/0`, `p=1,0`) |

### 3.2. Leave-One-Out trên `3B B5` (`test.json`, `n=66` SQL, `B2`)

| Biến thể | Strict EX | Chênh (`Delta`) | Valid SQL | Sửa / Hỏng | Exact McNemar `p` | Cluster CI 95% |
|---|---:|---:|---:|---:|---:|---|
| **`B5` đầy đủ** | **`37,88%`** (`25`) | `0,00 đ%` | `93,94%` | -- | -- | Mốc đối chứng |
| `B5 - FK` | `40,91%` (`27`) | `+3,03 đ%` | `93,94%` | `3 / 1` | `0,6250` | `[-3,45; +11,11]` |
| `B5 - Glossary` | `36,36%` (`24`) | `-1,52 đ%` | `95,45%` | `1 / 2` | `1,0000` | `[-7,02; +3,70]` |
| `B5 - 14 luật (= A4)` | `36,36%` (`24`) | `-1,52 đ%` | `93,94%` | `0 / 1` | `1,0000` | `[-5,17; 0,00]` |
| `B5 - ValueLink` | `34,85%` (`23`) | `-3,03 đ%` | `95,45%` | `0 / 2` | `0,5000` | `[-7,35; 0,00]` |
| `B5 - EXPLAIN - 14 (= B4)` | `34,85%` (`23`) | `-3,03 đ%` | `83,33%` | `0 / 2` | `0,5000` | `[-7,58; 0,00]` |
| **`B5 - FewShot`** | **`24,24%`** (`16`) | **`-13,64 đ%`** | **`71,21%`** | `3 / 12` | **`0,0352`** | `[-30,43; 0,00]` |

### 3.3. Đối sánh Trước vá vs Sau vá (`B1`) trên cả 3 tập (`3B B5`, `Strict EX`)

| Tập (`n` SQL) | Trước vá | Sau vá | `Delta` | Sửa / Hỏng | McNemar `p` | Cluster CI 95% | Ghi chú |
|---|---:|---:|---:|---:|---:|---|---|
| `val.json` (`69`) | `40,58%` (`28`) | **`53,62%`** (`37`) | `+13,04 đ%` | `9 / 0` | **`0,00391`** | `[+3,03; +24,62]` | Tập phát triển (khám phá) |
| `test.json` (`66`) | `37,88%` (`25`) | `37,88%` (`25`) | `0,00 đ%` | `2 / 2` | `1,0000` | `[-8,11; +6,78]` | Fixed: `VNR_ST_002, VNR_AG_182`; Reg: `VNR_MT_350, VNR_MT_351` |
| `holdout_unseen` (`40`) | `45,00%` (`18`) | `47,50%` (`19`) | `+2,50 đ%` | `2 / 1` | `1,0000` | `[-5,56; +11,90]` | Không có ý nghĩa thống kê ở `n=40` |

### 3.4. Đột biến AST (`B5`), Phân quyền PG (`E1`), Bypass (`E2`), Parser Diff (`E3`), Paraphrase (`E5`)

- **Kiểm thử đột biến AST (`89` SQL lỗi):** Exact-rule recall **`75,28%`** (`67/89`), any-rule **`78,65%`** (`70/89`), âm tính giả **`21,35%`** (`19/89`), `0` crash; `QH2` fan-out trực tiếp cha–con = `0/5`. Dương tính giả sau đóng băng: **`0/60`** (`holdout` `0/40`, `valid_empty` `0/20`).
- **RBAC PostgreSQL `retail_chat_reader` (`E1`, bỏ qua AST):** Chặn **`5/5`** cột nhạy cảm, **`5/5`** `SELECT *`, **`15/17`** đối tượng cấm (còn `dashboard_cache.rollup_state` và `simulation.dataset` chưa PII cần `REVOKE`).
- **AST Bypass (`E2`, 40 payloads + 2s probes):** Chặn ở tầng AST + PG timeout; **Parser Diff (`E3`, 100 SQL):** `68,0%` đồng thuận giữa SQLGlot và PG 18.6; **Paraphrase Layer-1 (`E5`, 60 câu):** `71,67%` trực tiếp, `0%` gián tiếp.

---

## 4. RQ3 & RQ4 — Trả lời chọn lọc (`B11`), Rỗng hợp lệ, Độ bền tiếng Việt (`B9`) & Độ trễ (`B10`)

- **Trả lời có chọn lọc không rò rỉ (`B11`):** `AURC` giảm trên cả 3 tập: `val` (`0,4638 -> 0,3508`, `-0,1130`), `test` (`0,6212 -> 0,5359` kèm đồng thuận, `-0,0854`), `holdout_unseen` (`0,5250 -> 0,3611`, **`-0,1639`**, Strict EX đạt `62,96%` ở `67,5%` coverage).
- **Truy vấn rỗng hợp lệ (`valid_empty_diagnostic`, `n=20`):** `3B B5` đạt **`11/20 (55,0%)`** (`0` sửa sai rỗng) vs `3B B5_plus` chỉ **`6/20 (30,0%)`** do `6` lần over-repair sai ngữ nghĩa.
- **Độ bền biến thể tiếng Việt (`B9`, `holdout_unseen`):**
  - Retrieval `R4` (`n=40x4`): chuẩn **`98,75% / 97,50%`**, không dấu **`98,75% / 97,50%`** (bất biến 100%), viết tắt/đồng nghĩa `96,25% / 92,50%`, chính tả nhẹ `95,42% / 90,00%`.
  - E2E `3B B5` (`n=20x3`): chuẩn `50,0% (10/20)` -> cả ba biến thể đều giảm về **`35,0% (7/20, -15,0 đ%)`** (Valid SQL `90%–100%`), chứng tỏ nút thắt nằm ở LLM `3B`, không phải Schema RAG.
- **Độ trễ lặp 5 lần không cache (`B10`, GTX 1650):**
  - `qwen2.5-coder:3b`: Cold `8.707,3 ms`; Warm `P50 = 807,5 ms` (`IQR = 424,1 ms`, `P95 = 6.658,7 ms`, `Mean = 1.512,8 ms`, `SD = 1.966,0 ms`).
  - `qwen2.5:1.5b`: Cold `7.735,6 ms`; Warm `P50 = 642,3 ms` (`IQR = 3.249,1 ms`, `P95 = 3.994,2 ms`, `Mean = 1.902,1 ms`, `SD = 2.028,0 ms`).
- **Tổng quát hóa đa miền (`MultiSpider-VI`, `20` CSDL SQLite):** `7B B6_mixed_v2_plus_zs` đạt **`77,00%`** EX (`n=100`, `p=0,7905` vs `B5_plus_zs`), `7B B5_zs` đạt **`65,30%`** EX (`653/1.000`, Cluster CI `[58,70; 73,47]%`).
- **Kiểm thử tự động:** `pytest tests_vn_text2sql/ -q` đạt **`143/143`** (`0` skip, `0` fail).
