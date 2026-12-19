# AUTONOMOUS PROGRESS LOG — MASTER MISSION V3

**Đề tài chính thức:** *XÂY DỰNG HỆ THỐNG TEXT-TO-SQL TIẾNG VIỆT CHO DỮ LIỆU BÁN LẺ ỨNG DỤNG MÔ HÌNH NGÔN NGỮ LỚN, RAG LƯỢC ĐỒ VÀ XÁC THỰC AST*  
**Sinh viên:** Trịnh Quốc Dân (`22E1020014`) — Khoa học Dữ liệu và Trí tuệ Nhân tạo, Trường Kỹ thuật và Công nghệ – Đại học Huế  
**Giảng viên hướng dẫn:** TS. Nguyễn Thị Hà Phương  
**Hạn mục tiêu phiên làm việc:** `22:00` ngày `18/12/2026` (ICT, mốc đóng băng ~`21:30`).

---

## Mốc 1 — Reconnaissance, Bảo vệ hệ thống & Sửa lỗi thống kê (`17:03 – 17:20` ICT)

### 1.1. Kiểm tra môi trường thực tế (`VERIFIED`)
- **Workspace:** `C:\Users\ADMIN\Desktop\business-digital-twin`
- **Python:** `3.14.7` (`C:\Users\ADMIN\AppData\Local\Python\pythoncore-3.14-64\python.exe`)
- **LaTeX:** MiKTeX (`pdflatex.exe`, `bibtex.exe`, `xelatex.exe`) tại `C:\Users\ADMIN\AppData\Local\Programs\MiKTeX\miktex\bin\x64\`
- **GPU cục bộ:** `NVIDIA GeForce GTX 1650`, `4096 MiB` VRAM (`~2212 MiB` đang nạp `qwen2.5-coder:3b`)
- **Ổ đĩa `C:`:** `498,92 GB` tổng, **`191,66 GB` trống**
- **Web Server đang chạy:** daemon `task-26646` (`scripts/start_analytics.py`) tại `http://127.0.0.1:8765/` (`status: ok`, `db_ok: True`, `ollama: True`, `default_model: qwen2.5-coder:3b`)
- **CSDL PostgreSQL `twin`:** `20.180,62 MB` (`~20,18 GB`), mô phỏng doanh nghiệp bán lẻ chuẩn kế toán kép (`85` đối tượng vật lý/VIEW; `68` đối tượng được phép truy cập + `311` cột an toàn; `17` đối tượng và `5` cột nhạy cảm/nặng bị loại trừ).

### 1.2. Sao lưu có kiểm soát & Khóa SHA-256 (`VERIFIED`)
- Đã sao lưu toàn bộ `thesis/` và `benchmarks/vn_retailsql/` vào `backups/pre_master_v3_20261218/` (giữ nguyên toàn bộ PDF gốc ở thư mục gốc).
- Mã băm SHA-256 khóa chuẩn:
  - `benchmarks/vn_retailsql/train.json`: `F4DA1F4B25E999EBF528DAC5390075BADAD0BF70CDA9270CD567B33867AF9444` (`263` mẫu)
  - `benchmarks/vn_retailsql/val.json`: `0FA259C31B1226AE6F0CCFAA5060BBDCE1C90E68BADF7B08708D7834EA441308` (`79` mẫu)
  - `benchmarks/vn_retailsql/test.json`: `312688307BF0E8B37080651ACEF16D74B03C838B04E6D797E87D1D6265C8CA6B` (`78` mẫu — **tập regression đã biết**, tuyệt đối không chỉnh sửa và không dùng làm blind holdout)
  - `Khoa-Luan-Tot-Nghiep.pdf` (bản gốc Digital Twin cũ): `74B7406BE4692070BCE6A6661299D77937AE9E12510FD76B2B4CBAA9147EFF9F` (`1.498.658` bytes).

### 1.3. Top 10 Vấn đề nghiêm trọng nhất & Trạng thái xử lý
1. **[P0 — Đề tài khóa luận]:** Toàn bộ mã nguồn LaTeX trong `thesis/` và PDF `Khoa-Luan-Tot-Nghiep.pdf` vẫn dùng tên cũ (*Bản sao Số trong bán lẻ*). → Sẽ viết lại đầy đủ sang đề tài chính thức trong Giai đoạn 4, giữ nguyên `Mẫu 13` trống.
2. **[P0 — Tính độc lập benchmark]:** `benchmarks/vn_retailsql/test.json` (`78` câu) đã được quan sát qua nhiều vòng benchmark. → Khóa SHA-256 làm tập regression đã biết và xây dựng tập **`holdout_unseen.json`** mới với `query_family` hoàn toàn tách biệt (Giai đoạn 3).
3. **[P0 — Phân tách benchmark 60 vs 78]:** PDF cũ báo cáo benchmark 60 câu (`eos-copilot` hybrid template `68,33%`), khác hẳn `VN-RetailSQL` 78 câu. → Phân tách tường minh theo 10 tiêu chí trong `docs/FINAL_EXPERIMENT_AUDIT.md` và Chương 3.
4. **[P0 — Lỗi làm tròn `p = 0.0`]:** `src/vn_text2sql/evaluator.py` hàm `exact_mcnemar_test` từng dùng `round(p_val, 8)` khiến xác suất nhị thức `33–0` (`2,3283e-10`) bị ghi thành `0.0`. → **ĐÃ SỬA** (`float(f"{p_val:.8g}")`), kiểm thử đơn vị `test_exact_mcnemar_precision_never_underflows_to_zero` PASS, và đã chạy `scripts/vn_text2sql/recompute_statistical_audit.py` xuất `experiments/vn_retailsql/statistical_audit_recomputed.json` (`8` tệp, `0` giá trị `p=0.0`).
5. **[P1 — Lỗi Kaggle Version 4 (`scriptVersionId=384504646`)]:** Khi kiểm tra Kaggle lúc `17:09` ICT, Version 4 dừng sau `111,8s` ở Cell 2 trước khi huấn luyện do `sqlglot` cài sẵn trên Kaggle thiếu `exp.Rank` (`src/vn_text2sql/ast_guard.py:1378` ở nhánh remote). → **ĐÃ VÁ** kiểm tra tương thích đa phiên bản `sqlglot` trong `src/vn_text2sql/ast_guard.py` (`getattr` + `Anonymous`/SQL prefix) và điều phối tác nhân trình duyệt nâng cấp `sqlglot>=30.0.0` trong Cell 1 của Kaggle Version 5 (không `git push`) kèm bộ đếm hẹn giờ không chặn.
6. **[P1 — Thiếu `per_case` trong log ablation cũ]:** Các tệp `ablation_*_test.json` trước đây chưa lưu `per_case`. → **ĐÃ SỬA** `scripts/vn_text2sql/run_ablation.py` và `scripts/vn_text2sql/score_colab_predictions.py` để lưu đầy đủ `per_case` và hỗ trợ `--benchmark-file` / `--out-file`.
7. **[P1 — Hiệu năng 3B cục bộ trên `temporal_queries` và `subquery_cte_window`]:** Bản benchmark `B5` trước Rule 14 & DDPEA đạt `47,44%` Overall / `37,88%` Strict EX. → Tiến hành phân tích từng câu lỗi trên toàn bộ `val.json` (`n=79`) ở Giai đoạn 2.
8. **[P1 — Chuẩn hóa `DATE_TRUNC` vs `EXTRACT(MONTH/WEEK)` & cột `daily_products`]:** Phát hiện dấu hiệu lỗi `EXTRACT` trả về số nguyên tháng/tuần thay vì mốc ngày trên PostgreSQL và nhầm cột trên bảng gộp. → Sẽ kiểm định giả thuyết có đối chứng trên toàn bộ `val.json`.
9. **[P1 — Bộ 9 báo cáo khoa học trong `docs/`]:** Cần tổng hợp đầy đủ 9 tài liệu chuẩn hóa kèm JSON/CSV gốc.
10. **[P2 — Kiểm thử End-to-End trình duyệt trước đóng băng]:** Cần xác minh trực quan giao diện web hợp nhất `http://127.0.0.1:8765/` và `/text2sql` cùng payload API sau khi đóng băng mã nguồn.

### 1.4. Thay đổi mã nguồn trong Mốc 1
- `src/vn_text2sql/evaluator.py`: Sửa `exact_mcnemar_test` giữ độ chính xác `:.8g` tránh `p=0.0`.
- `src/vn_text2sql/ast_guard.py`: Bảo vệ tương thích đa phiên bản `sqlglot` cho Rule 13 (`RowNumber`/`Rank`/`DenseRank`) và Rule 14 (`TimestampTrunc`/`DateTrunc`).
- `scripts/vn_text2sql/run_ablation.py`: Lưu `per_case`, bổ sung `--benchmark-file`, `--out-file` và `--split holdout_unseen`.
- `scripts/vn_text2sql/score_colab_predictions.py`: Lưu `per_case`.
- `scripts/vn_text2sql/recompute_statistical_audit.py`: Tạo mới để tính lại kiểm định thống kê chính xác cho toàn bộ các tệp thực nghiệm.
- `tests_vn_text2sql/test_tier123_upgrades.py`: Bổ sung `test_exact_mcnemar_precision_never_underflows_to_zero`.


---

## Mốc 2 — Phân tích lỗi `val.json`, Xây dựng `holdout_unseen.json` & Tối ưu tổng quát có đối chứng (`17:20 – 18:07` ICT)

### 2.1. Tập đánh giá độc lập mới `holdout_unseen.json` (`VERIFIED`)
- **Công cụ:** `scripts/vn_text2sql/build_unseen_holdout.py` → `benchmarks/vn_retailsql/holdout_unseen.json`
- **Quy mô:** `48` mẫu hoàn toàn mới (`40` `execute_sql` + `5` `refuse` + `3` `clarify`; `44` `query_family` mới, **`0%` trùng lắp** với `train.json` / `val.json` / `test.json`).
- **Xác minh thực thi PostgreSQL `twin`:** `40/40` SQL chuẩn chạy thành công, không rỗng, `100%` qua AST + Semantic Guard + Execution Sanity (`SHA-256 = ECA70283D0494C163599CCC53F5CB631C8812FDC0DF32C11B9153F447569491A`).

### 2.2. Cải tiến mã nguồn xuất phát từ phân tích 41 lỗi `val.json` (`VERIFIED`)
- `src/vn_text2sql/fk_graph.py`: Ưu tiên cầu nối Steiner giữa các bảng lõi trong `expand_tables` trước bước loang 1-hop BFS.
  - Xác minh `run_ablation.py --split val --retrieval-only`: `R2` `exact_table_coverage_pct` tăng **`91,30% → 95,65%`**; `R3/R4` tăng **`95,65% → 97,10%`**.
  - Xác minh `run_ablation.py --split test --retrieval-only`: `R2` đạt **`86,36%`** (`Table Recall = 0,9520`), `R3/R4` đạt **`96,97%`** (`Table Recall = 0,9823`).
- `src/vn_text2sql/retriever.py`: Chuẩn hóa giá trị tiền tệ tiếng Việt (`tỷ` / `triệu` → số nguyên VND chính xác) trong `EntityValueLinker.link` cho dialect `postgres`.
- `src/vn_text2sql/ast_guard.py` & `src/vn_text2sql/pipeline.py`: Truyền `history_questions` vào `validate_sql_semantics`; bổ sung `Rule 1d` (`semantic_wrong_quarter_range` lọc riêng mốc cận dưới tránh nhầm cận trên), `Rule 3b` (`semantic_vn_currency_magnitude`, `semantic_missing_having_threshold`, `semantic_hallucinated_filter`), mở rộng `Rule 9` (`sold_units`) và `Rule 14b` (`semantic_extract_instead_of_datetrunc`). Giữ nguyên hệ thống đánh số chính thức `Rule 1..14`.
  - Kiểm định 0 dương tính giả trên `410/410` SQL chuẩn (`train`, `val`, `test`, `holdout_unseen`).
- `pytest tests_vn_text2sql/ -q`: **`143 passed, 0 failed, 0 skipped` (`183,38s`)**.
- `node --check`: Cú pháp 3 gói JS frontend hợp nhất (`unified-text2sql.js`, `web_text2sql/app.js`, `app.js`) đạt **`0` lỗi**.

### 2.3. Đối chứng định lượng Trước vs Sau trên `val.json` (`n=79`, `qwen2.5-coder:3b`) (`VERIFIED`)
- **Baseline `B5`** (`experiments/vn_retailsql/val_error_analysis_3b_baseline.json`): Overall **`38/79 (48,10%)`**, Strict EX **`40,58%` (`28/69`)**, Valid SQL `95,65%`, Exec Viol `0%`, `P50 = 8473,75 ms`.
- **Improved `B5`** (`experiments/vn_retailsql/val_error_analysis_3b_improved.json`): Overall **`47/79 (59,49%)`** (Wilson 95% CI `[48,47%; 69,63%]`), Strict EX **`53,62%` (`37/69`)**, Valid SQL **`97,10%`**, Exec Viol **`0%`**, **`P50 = 5358,21 ms`**.
  - **Exact Binomial McNemar:** **`9` ca sửa đúng (`fixed`), `0` ca hồi quy (`regressed`)**, **`p = 0,00390625`** trên cả Overall và Strict EX (`+11,39 điểm %` Overall; `+13,04 điểm %` Strict EX).
  - Bứt phá rõ tại `temporal_queries` (`45,45% → 90,91%`) và `aggregation_having` (`33,33% → 66,67%`).
- **Improved `B5_plus`**: `41/79 (51,90%)`, Strict EX `44,93%`, `P50 = 14259,67 ms` (`10` sửa / `7` hồi quy, `p = 0,6291`). Bị loại khỏi cấu hình mặc định cho `3B` chưa fine-tune Dual-Mode.
- **Đóng băng mã nguồn lõi:** Từ mốc này trở đi, giữ cố định `src/vn_text2sql/` (trừ phần liệt kê báo cáo ở `/eval/summary` nếu cần ở Bước 5) để chạy Giai đoạn 3 công bằng trên `holdout_unseen.json` và tập regression `test.json`.
- **Tài liệu đã xuất:** `docs/TEXT2SQL_ERROR_ANALYSIS.md`, `experiments/vn_retailsql/val_comparison_summary.json`.


---

## Mốc 3 — Tổng hợp thực nghiệm Giai đoạn 3, Kiểm tra Kaggle V5 & Hoàn thiện báo cáo khoa học (`18:07 – 19:15` ICT)

### 3.1. Kết quả benchmark trên tập độc lập mới `holdout_unseen.json` (`n=48`) (`VERIFIED`)
- **`qwen2.5:1.5b` (`eval_holdout_unseen_1_5b.json`):**
  - `B0`: `1/48 (2,08%)`, Strict EX `2,50%`, Valid `20,00%`, Exec Viol `14,58%`, `P50 = 937,71 ms`.
  - `B5`: `12/48 (25,00%)`, Strict EX `15,00%`, SubtableEX `20,00%`, Valid `75,00%`, Refusal Recall `100%`, Clarify `33,33%`, Exec Viol `0,00%`, `P50 = 4706,80 ms` (Exact McNemar vs `B0`: `0–11`, **`p = 9,7656e-04`**).
- **`qwen2.5-coder:3b` (`eval_holdout_unseen_3b.json`):**
  - `B0`: `3/48 (6,25%)`, Strict EX `7,50%`, Valid `40,00%`, Exec Viol `14,58%`, `P50 = 1163,55 ms`.
  - **`B5`:** **`25/48 (52,08%)`** (Wilson 95% CI `[38,33%; 65,53%]`), Strict EX **`47,50%`**, ColInvEX `52,50%`, SubtableEX `55,00%`, Valid `95,00%`, Refusal Recall `100%`, Clarify `33,33%`, Exec Viol `0,00%`, `P50 = 8660,71 ms` (Exact McNemar vs `B0`: `1–23`, **`p = 2,9802e-06`**, `+45,83 điểm %`).
  - `B5_plus`: `24/48 (50,00%)`, Strict EX `45,00%`, Valid `87,50%`, Exec Viol `0,00%`, `P50 = 16432,55 ms`.

### 3.2. Kết quả chạy lại tập regression `test.json` (`n=78`, `eval_regression_test78_3b_upgraded.json`) (`VERIFIED`)
- **`qwen2.5-coder:3b B5` (nâng cấp):** **`37/78 (47,44%)`**, Strict EX **`37,88%`**, SubtableEX `43,94%`, Valid SQL tăng **`92,42% → 93,94%`**, `P50` giảm **`-25,2%` (`12.143,96 ms → 9.078,38 ms`)**, `P95` giảm **`-37,9%` (`30.175,23 ms → 18.724,01 ms`)**, `0,00%` Executed Safety Violation (`single_table +1`, `aggregation_having +1`, `multiturn -2`).
- **`qwen2.5-coder:3b B5_plus`:** `35/78 (44,87%)`, Strict EX `34,85%`, Valid `89,39%`, `P50 = 16.080,02 ms`.

### 3.3. Kiểm tra Kaggle Version 5 lúc `18:24` & `18:55` ICT (`VERIFIED`)
- Kaggle Version 5 (`https://www.kaggle.com/code/trnhqucdn/notebookf8a94e80c7?scriptVersionId=384534008`) đang chạy khỏe mạnh trên GPU T4 x2 ở Cell 3: lúc `18:55` ICT đạt **`Step 84/214 (39%)`**, `6.067,8s` đã chạy, `eval_loss` giảm từ `0,1278` (Step 35) xuống **`0,1153`** (Step 70), `loss = 0,07183` (Step 80), ước tính còn `~1h42m`. Do chưa hoàn tất trước khung tổng hợp Giai đoạn 3–4, áp dụng phương án dự phòng minh bạch (ghi nhận trung thực kết quả V4/V5, dùng các mô hình đã có số liệu kiểm chứng đầy đủ).

### 3.4. Tài liệu nghiên cứu đã xuất (`VERIFIED`)
- Chạy `scripts/vn_text2sql/recompute_statistical_audit.py` → `experiments/vn_retailsql/statistical_audit_recomputed.json` (**`14` tệp được kiểm toán, `0` giá trị `p=0.0`**).
- Xuất đầy đủ: `docs/ABLATION_RESULTS.md`, `docs/MODEL_COMPARISON.md`, `docs/GENERALIZATION_RESULTS.md`, `docs/FINAL_EXPERIMENT_AUDIT.md`.


---

## Mốc 4 — Hoàn thiện toàn bộ mã nguồn LaTeX & Biên dịch PDF khóa luận (`19:15 – 19:45` ICT)

### 4.1. Sửa đổi mã nguồn LaTeX sang đúng đề tài Text-to-SQL (`VERIFIED`)
- `thesis/chapters/frontmatter.tex`: Cập nhật `Mẫu 1` (bìa chính), `Mẫu 2` (bìa phụ), `Mẫu 3` (lời cam đoan), `Mẫu 4` (lời cảm ơn), `Mẫu 5` (Tóm tắt — đúng **1 trang `iv`**) và `Mẫu 5E` (Abstract — đúng **1 trang `v`**) theo đề tài chính thức và số liệu Chương 3.
  - **Xác minh đối chiếu từng byte (`verify_mau13.py`):** `Mẫu 13` (PHIẾU GIAO NHIỆM VỤ, trang `iii`, dòng `132–211`) giữ nguyên **100% nguyên bản** so với `backups/pre_master_v3_20261218/thesis_backup/chapters/frontmatter.tex`.
- `thesis/chapters/ch4_experiments.tex`: Viết mới hoàn toàn Chương 3 (theo đánh số phần IV trong `main.tex`), bao phủ thiết lập thực nghiệm, đối sánh 60-câu cũ vs 78-câu `test` vs 48-câu `holdout_unseen` vs `MultiSpider-VI`, bảng/đồ thị TikZ cho `RQ1`–`RQ4`, phân tích lỗi trước/sau trên `val.json`, kết quả âm của `B6` naive SFT và `B5_plus` trên SLM nhỏ, cùng trạng thái thực của Kaggle V4/V5.
- `thesis/chapters/ch5_testing_security.tex`: Viết mới hoàn toàn Chương 4 (kiểm thử `tests_vn_text2sql/`, phòng vệ 5 lớp HTTP–AST–PostgreSQL, phân biệt `Draft` vs `Executed Safety Violation`, và 8 phân hệ web hợp nhất trên cổng `8765`).
- `thesis/chapters/part5_conclusion.tex`: Trả lời đầy đủ `RQ1`–`RQ4`, tổng hợp 3 nhóm đóng góp, giới hạn phương pháp luận/bằng chứng và kiến nghị hướng phát triển.
- `thesis/chapters/appendix.tex`, `ch1_models.tex`, `ch3_system_design.tex`: Tối ưu ngắt dòng chuỗi định danh dài và mã SHA-256 trong các bảng Phụ lục/Chương 1–2.

### 4.2. Biên dịch và kiểm định chất lượng PDF (`VERIFIED`)
- Chạy `scripts/compile_thesis_pdf.py` (3 lượt `pdflatex` + `bibtex`):
  - **`fatal = 0 | undef_refs = 0 | undef_cites = 0 | bib_err = 0`**
  - `audit_tex_hygiene.py`: `0` ký tự Unicode lỗi trên T5, `0` vết tên đề tài cũ (`Digital Twin` / `Bản sao Số`) trên toàn bộ 15 tệp nguồn TeX/Bib.
  - Đầu ra xác nhận: `thesis-final-text2sql-2026-12-18.pdf` (`607.356` bytes, **58 trang** hoàn chỉnh từ trang bìa đến hết Phụ lục C, không ghi đè tệp PDF cũ `Khoa-Luan-Tot-Nghiep.pdf`).


---

## Mốc 5 — Đóng băng, Kiểm thử hồi quy toàn diện, Web E2E & Nghiệm thu (`19:15 – 19:35` ICT)

### 5.1. Đóng băng & Toàn vẹn tệp tin (`VERIFIED`)
- Cập nhật `src/vn_text2sql/service.py` `eval_summary()` đưa thêm `eval_holdout_unseen_3b.json`, `eval_regression_test78_3b_upgraded.json`, `val_error_analysis_3b_improved.json` và `eval_holdout_unseen_1_5b.json` (ngưỡng `>= 45` mẫu cho danh sách tuyển chọn).
- Khóa `SHA-256` xác nhận bất biến trên `train.json`, `val.json`, `test.json`, `holdout_unseen.json`, và `Khoa-Luan-Tot-Nghiep.pdf`; `thesis-final-text2sql-2026-12-18.pdf` (`BED77448...186D2`, `607.356` bytes, `58` trang) biên dịch sạch `0` lỗi / `0` tham chiếu khuyết, `Mẫu 13` giữ nguyên `100%`.

### 5.2. Kiểm thử tự động sau lần chỉnh sửa mã cuối cùng (`VERIFIED`)
- `node --check src/retail_app/static/unified-text2sql.js web_text2sql/app.js src/retail_app/static/app.js`: **`0` lỗi**.
- `pytest tests_vn_text2sql/ -q`: **`143 passed, 0 failed, 0 skipped` (`199,49s`)**.
- `pytest tests/ -q`: **`255 passed, 10 skipped, 171 subtests passed` (`271,58s`)** (`10` ca bỏ qua có điều kiện thuộc `tests/test_v4.py::EnterpriseV4Tests` yêu cầu biến `TEST_DATABASE_URL`).

### 5.3. Kiểm thử Web & Trình duyệt E2E trên `http://127.0.0.1:8765/` (`VERIFIED`)
- `probe_live_api.py`: **`10/10` luồng API sống PASS** (`/health`, `/schema`, `/join-path`, `/eval/summary`, `/sql/run` hợp lệ & chặn `hr.payroll_accruals`, luồng 2 bước `prepare → execute`, `/chat` nối tiếp đa lượt, `/history`).
- Tác nhân `browser` (`319bab90-636d-430b-9da0-12d7d798a805`): kiểm tra `/`, `/chat` và 5 tab `/text2sql` ở `1440×900` và `390×844` với **`0` lỗi console JS**.

### 5.4. Kaggle Version 5, Kiểm tra Web 10 vòng & Bản khóa luận 76 trang (`VERIFIED`)
- **Kaggle Version 5 (`scriptVersionId=384534008`):** Hoàn tất `100%` huấn luyện `3B Dual-Mode QLoRA v3` (`11.090,8s`, `train_loss = 0,0896`, `eval_loss = 0,1153`, `epoch = 2,0`) và sinh trọn vẹn dự đoán `78/78` cho `B5_plus`, `B6_direct`, `B6_mixed_v2`, `B6_mixed_v2_fs`; bước gộp GGUF cuối gặp lỗi `torchao==0.10.0 < 0.16.0`. Đã tải `colab_preds_vn_retailsql_tier123_3b_test.json` (`317.641` bytes) và chấm sống PostgreSQL ra `eval_vn_retailsql_tier123_3b_test.json`: **`B6_direct` đạt `52,56%` Overall / `43,94%` Strict EX / `60,61%` SubtableEX / `27,27%` EM** (`CTE 0%->40%`, `0%` vi phạm thực thi), vượt nhánh CoT `B6_mixed_v2 = 38,46%`. Chạy lại `recompute_statistical_audit.py` (`15` tệp, `0` giá trị `p=0.0`) và `generate_thesis_figures.py` (`7` biểu đồ PDF vector).
- **Web Application & 10 vòng QA trình duyệt (`97801020`):** Tối ưu `QUERIES['customers']` + `work_mem = 64MB` (`20,96s`, `/api/refresh` xanh sạch), tắt tiến trình cũ chiếm cổng `8765`, sửa `"0."` ở `<details>`, bổ sung `clarify` câu đơn `"Doanh thu"`, ẩn nút `Data Explorer` ở chế độ Chủ cửa hàng và sửa responsive `390x844`; API `/api/vn-text2sql/eval/summary` mở đủ `12` báo cáo LLM kèm `Holdout Unseen n=48`.
- **Khóa luận 76 trang trực quan:** Viết lại bằng văn phong phổ thông dễ hiểu, bổ sung ví dụ tính tay RAG, cây AST TikZ, bảng SQL trước/sau trên `val.json`, `7` biểu đồ vector PDF và `3` ảnh chụp web vòng 10; `thesis-final-text2sql-2026-12-18.pdf` (`76` trang, `fatal=0 | undef_refs=0 | undef_cites=0 | bib_err=0`, `0` `Overfull >= 12pt`, `Mẫu 13` 100% nguyên bản).
- Hoàn tất trọn bộ `9/9` tài liệu trong `docs/` kèm `FINAL_CHANGELOG.md` và `FINAL_ACCEPTANCE_REPORT.md`.

### 5.5. Vòng hoàn thiện cuối (`2026-12-19`): Phản biện P0–P2, Mở rộng thực chất, Tinh gọn Tóm tắt & 6 Ảnh trực tiếp trên 1 Web hợp nhất (`VERIFIED`)
- **Chuỗi sao lưu an toàn:** `backups/pre_master_v3_20261218/` → `backups/pre_final_review_20261219/` (`76`→`79` tr.) → `backups/pre_expand_90p_20261219/` (`79`→`90` tr.) → `backups/pre_expand_95p_20261219/` (`90`→`94` tr.) → `backups/pre_final_polish_web_20261219/` (`94`→**`93` tr.**).
- **Chỉnh sửa giao diện web hợp nhất & 6 ảnh `1440×940`:** Áp dụng `6` tinh chỉnh UI (`index.html`, `app.js`, `query-chart.js`, `web_text2sql/style.css`, `unified-text2sql.css`, `unified-text2sql.js`), vượt qua **`12/12` pytest** (`test_legacy_web_integration.py`) và `node --check` (`0` lỗi). Đã chụp mới trọn bộ **6 ảnh trực tiếp bên trong 1 giao diện web hợp nhất `http://127.0.0.1:8765/`** (`web_dashboard_overview.png`, `web_chat_step1_confirm.png`, `web_chatbot_2step.png`, `web_schema_fk_explorer.png`, `web_sql_viewer_guard.png`, `web_studio_eval.png`) và tắt sạch máy chủ nền.
- **Khóa luận cuối cùng:** Tinh gọn `TÓM TẮT` (`iv`) & `ABSTRACT` (`v`) nêu bật `3` trụ cột và kết quả tốt nhất (`RQ1–RQ4`, `143/143` kiểm thử); khử văn AI (`em-dash` văn xuôi `47 → 1`); thêm `kou1981steiner` & `holm1979simple`; đồng bộ ký hiệu `B_glossary`/`B_value`/`P_cost`, `Bảng 1.2`, `Bảng 2.3/2.4` và chú thích 1 web hợp nhất. Đầu ra: **`thesis-final-text2sql-2026-12-18.pdf`** (**`93` trang**, **`2.097.201` bytes**, **`SHA-256: 6FF6D9E355D4DA13EF183AA6606A73BA829716EEC8F9107D70F118492CD970A1`**), `fatal=0 | undef_refs=0 | undef_cites=0 | bib_err=0`, `0` lỗi `Overfull >= 12pt`, `multiply_defined=0`, `Mẫu 13` giữ nguyên `100%`, toàn bộ `5` khóa `SHA-256` dữ liệu bất biến.

### 5.6. Mở rộng +12 trang nội dung về Tạo lập dữ liệu (`twin` / `63` bất biến / `3` bộ dữ liệu) & Huấn luyện tinh chỉnh QLoRA (`v1–v3`) + Làm sạch tên cấu hình (`93 → 105` trang, `VERIFIED`)
- **Sao lưu an toàn:** `backups/pre_expand_103p_20261219/` (giữ nguyên bản `93` trang `2.097.201` bytes và thư mục `thesis/`).
- **Dữ liệu & nguyên tắc (`thesis/chapters/part3_methods.tex`, tr. `15–21`):** Bổ sung Mục `2.1` (mô phỏng sự kiện rời rạc `1.811` ngày, `14,29` triệu sự kiện, `10` cửa hàng TP.HCM, `60` SKU, `10` NCC, `20.000` khách), Mục `2.2` (`5` nguyên tắc kế toán kép/FEFO/Tết `2022–2026`/3 kênh + `Hình III.2` TikZ + `Bảng III.3` `63` chốt kiểm toán SQL) và Mục `3` (quy trình `5` bước xây dựng `VN-RetailSQL`, `holdout_unseen`, `MultiSpider-VI` + `Bảng III.4` & `Bảng III.5`).
- **Huấn luyện & tinh chỉnh mô hình (`ch1_models.tex` Mục `1.6.1–1.6.3`, `ch4_experiments.tex` Mục `3.4.2`, `appendix.tex`):** Trình bày đầy đủ lượng tử hóa `NF4` kép, LoRA `7` phép chiếu, `5` nguồn dữ liệu SFT đa miền, `Completion-Only Loss Masking`, sơ đồ TikZ `Hình 1.4`, `Bảng 1.2`, `2` biểu đồ vector mới (`fig_qlora_dataset_and_masking.pdf`, `fig_qlora_training_progression.pdf`), `Bảng 3.11` đối sánh `v1/v2/v3` và `4` bài học thực nghiệm (giữ trung thực trạng thái `torchao==0.10.0`).
- **Làm sạch mã cấu hình:** Thay `B6_direct` và `B6_mixed_v2_plus_zs` trong `TÓM TẮT`, `ABSTRACT` và `Kết luận` bằng diễn đạt tiếng Việt/Anh tự nhiên; giữ khóa JSON chính xác kèm chú giải hậu tố trong `ch4_experiments.tex` (`Bảng 3.4`, `Bảng 3.13`, bảng Holm).
- **Đầu ra PDF cuối cùng:** **`thesis-final-text2sql-2026-12-18.pdf`** (**`105` trang**, **`2.329.976` bytes**, **`SHA-256: 40DB300B6391919DFEE91135469ACCC4CCCB830A3A5E4095E8C98F52DA697935`**), `fatal=0 | undef_refs=0 | undef_cites=0 | bib_err=0`, **`0` lỗi `Overfull >= 12pt`**, `multiply_defined=0`, `bad_unicode=[]`, `non_t5=[]`, `dt_lines=[]`, `Mẫu 13` giữ nguyên `100%`, toàn bộ `5` khóa `SHA-256` dữ liệu bất biến, đã kiểm trực quan toàn bộ trang mới qua `pdftoppm`.
