# FINAL ACCEPTANCE REPORT — MASTER MISSION V3

**Đề tài chính thức:** *XÂY DỰNG HỆ THỐNG TEXT-TO-SQL TIẾNG VIỆT CHO DỮ LIỆU BÁN LẺ ỨNG DỤNG MÔ HÌNH NGÔN NGỮ LỚN, RAG LƯỢC ĐỒ VÀ XÁC THỰC AST*  
**Sinh viên:** Trịnh Quốc Dân (`22E1020014`) — Khoa học Dữ liệu và Trí tuệ Nhân tạo, Trường Kỹ thuật và Công nghệ – Đại học Huế  
**Giảng viên hướng dẫn:** TS. Nguyễn Thị Hà Phương  
**Thời điểm nghiệm thu:** `18–19/12/2026` (phiên gia hạn đến `23:00`+ ICT để hoàn tất polish Web 10 vòng, tích hợp kết quả Kaggle V5, rà soát phản biện P0–P2 và mở rộng khóa luận lên `90` trang có kiểm chứng mã nguồn & dữ liệu thật)

---

## 1. Bảng tổng kiểm 12 nhóm sản phẩm bàn giao

| Hạng mục | Tệp / Bằng chứng xác minh | Trạng thái | Tóm tắt kết quả xác thực |
|---|---|---|---|
| **1. Mã nguồn lõi & nâng cấp** | `src/vn_text2sql/{evaluator.py,fk_graph.py,retriever.py,ast_guard.py,pipeline.py,service.py}` | **`VERIFIED`** | Sửa `exact_mcnemar_test` không `p=0.0`; heuristic cầu nối lấy cảm hứng từ Steiner (`fk_graph.py`, BFS ngắn nhất `2..3` bước); `retriever.py` thuần từ vựng (`dense_embedder=None`, `SLOW_VIEW_PENALTIES` âm); chuẩn hóa VND `tỷ`/`triệu`; `Rule 1d, 3b, 9, 14b` (`0/410` dương tính giả trên SQL chuẩn hữu hạn); `service.py` hiển thị `12` báo cáo trên `/api/vn-text2sql/eval/summary` |
| **2. Bộ kiểm thử tự động `tests_vn_text2sql/`** | `C:\...\python.exe -m pytest tests_vn_text2sql/ -q` (sau chỉnh cuối) | **`VERIFIED`** | **`143 passed, 0 failed, 0 skipped`** trong `199,49s` (`0:03:19`) |
| **3. Bộ kiểm thử `tests/` mở rộng** | `C:\...\python.exe -m pytest tests/ -q` (sau chỉnh cuối) | **`VERIFIED`** | **`255 passed, 10 skipped, 171 subtests passed`** trong `271,58s` (`0:04:31`); `10` ca skip thuộc `tests/test_v4.py::EnterpriseV4Tests` yêu cầu biến môi trường `TEST_DATABASE_URL` quyền tạo/xóa CSDL (`CREATE/DROP DATABASE`) |
| **4. Tập dữ liệu & khóa toàn vẹn SHA-256** | `backups/pre_master_v3_20261218/`, `benchmarks/vn_retailsql/holdout_unseen.json`, `scripts/vn_text2sql/build_unseen_holdout.py` | **`VERIFIED`** | `test.json` (`312688...8CA6B`) bất biến; tạo mới `holdout_unseen.json` (`48` mẫu, `44` family mới, `0%` trùng lặp, `40/40` SQL chạy khớp PG & `100%` qua AST+Sanity, `SHA-256 = ECA7028...69491A`); `Khoa-Luan-Tot-Nghiep.pdf` gốc giữ nguyên (`74B740...7EFF9F`) |
| **5. Cải tiến nghiên cứu `val.json` (`n=79`, 3B)** | `docs/TEXT2SQL_ERROR_ANALYSIS.md`, `experiments/vn_retailsql/val_comparison_summary.json` | **`VERIFIED`** | `Baseline B5`: `48,10%` (`38/79`, EX `40,58%`, `p50=8473,75ms`) → **`Improved B5`: `59,49%` (`47/79`, EX `53,62%`, `p50=5358,21ms`)**, **`9` sửa / `0` hồi quy**, Exact McNemar `p_raw = 0,00390625`, **`p_holm = 0,01172`**; loại `B5_plus` cho `3B` chưa fine-tune (`51,90%`, `p_raw=0,6291` vs baseline; `9–3`, `p_raw=0,1460`, `p_holm=0,2920` vs improved) |
| **6. Tổng quát hóa `holdout_unseen` & `MultiSpider-VI`** | `docs/GENERALIZATION_RESULTS.md`, `eval_holdout_unseen_{1_5b,3b}.json`, `eval_multispider_vi_*` | **`VERIFIED`** | `holdout_unseen` (`n=48`): `1.5B B5 = 25,00%`, **`3B B5 = 52,08%` Overall / `47,50%` Strict EX / `55,00%` SubEX / `95,00%` Valid / `0%` ExecViol** (`p=2,9802e-06` vs `B0`); `MultiSpider-VI`: `7B B6_mixed_v2_plus_zs = 77,0%` (`n=100`), `7B B5_zs = 65,30%` (`n=1.000`) |
| **7. Đối sánh mô hình, Ablation & Kiểm toán 15 tệp** | `docs/ABLATION_RESULTS.md`, `docs/MODEL_COMPARISON.md`, `docs/FINAL_EXPERIMENT_AUDIT.md`, `statistical_audit_recomputed.json` | **`VERIFIED`** | `15` tệp kiểm toán lại, **`0` giá trị `p=0.0`**; tách rõ 60-câu `eos-copilot` (`68,33%`) vs 78-câu `test` (`3B B5 = 47,44%` với `-25,2%` `p50` lên `9,08s`, `3B QLoRA v3 B6_direct = 52,56%` / `60,61%` SubtableEX, `7B B6_mixed_v2 = 66,67%` / `60,61%` EX) vs 48-câu `holdout_unseen` |
| **8. Mô hình đám mây QLoRA 7B & 3B (Kaggle V5)** | `eval_vn_retailsql_tier123_7b_v3_test.json`, `eval_vn_retailsql_tier123_3b_test.json` | **`VERIFIED`** | **`7B Mixed-Domain QLoRA v2` (`B6_mixed_v2`)** đạt `66,67%` Overall / `60,61%` Strict EX. **`3B Dual-Mode QLoRA v3` (`Kaggle V5`)** hoàn tất `100%` train (`train_loss = 0,0896`, `eval_loss = 0,1153`) & chấm sống PG đạt **`52,56%` Overall / `43,94%` Strict EX / `60,61%` SubtableEX / `27,27%` EM** ở chế độ `B6_direct` (`CTE 0%->40%`); bước gộp GGUF gặp lỗi `torchao==0.10.0 < 0.16.0` trên Kaggle nên máy cục bộ tiếp tục dùng `qwen2.5-coder:3b` |
| **9. Ứng dụng Web hợp nhất & API (`port 8765`)** | `probe_live_api.py`, `node --check`, trình duyệt QA 10 vòng (`97801020`) | **`VERIFIED`** | JS syntax `0` lỗi; `/api/refresh` xanh sạch (`customers` `20,96s`, `0/20.000` sai khác); QA trình duyệt `/`, `/chat`, `/text2sql` ở `1440x900` & `390x844` **`0` lỗi console JS**, đủ `12` báo cáo LLM kèm `Holdout Unseen n=48`, không còn `"0."` ở `<details>` và `0` tràn ngang mobile |
| **10. Khóa luận LaTeX & PDF cuối cùng (`105` trang, bổ sung Cơ chế tạo dữ liệu `twin` / `63` bất biến & Quy trình huấn luyện QLoRA `v1–v3`, tinh gọn tên cấu hình)** | `thesis/chapters/*.tex`, `thesis/figures/fig_qlora_*.pdf`, `thesis-final-text2sql-2026-12-18.pdf` | **`VERIFIED`** | **`105` trang** (`2.329.976` bytes, `SHA-256: 40DB300B6391919DFEE91135469ACCC4CCCB830A3A5E4095E8C98F52DA697935`, sao lưu bản `93` trang tại `backups/pre_expand_103p_20261219/`); mở rộng **+12 trang nội dung thực chất** giải đáp sâu: (A) cơ chế mô phỏng sự kiện rời rạc `twin` (`14,29` triệu sự kiện, `117,52` triệu dòng), `5` nguyên tắc kế toán kép/FEFO/Tết Việt Nam `2022–2026`, `63` chốt kiểm toán SQL (`Hình III.2`, `Bảng III.3`) và quy trình `5` bước xây dựng `3` bộ dữ liệu (`Bảng III.4`, `Bảng III.5`); (B) toàn bộ quy trình tinh chỉnh QLoRA (`NF4` kép, `7` phép chiếu LoRA, `5` nguồn dữ liệu SFT đa miền, `Completion-Only Loss Masking`, `Hình 1.4`, `Bảng 1.2`) và động học `3` thế hệ `v1/v2/v3` (`Hình 3.6`, `Hình 3.7`, `Bảng 3.11`); khử mã cấu hình thô (`B6_direct`, `B6_mixed_v2_plus_zs`) khỏi `TÓM TẮT`, `ABSTRACT` và `Kết luận` kèm chú giải hậu tố dưới `Bảng 3.4`/`3.13`; `fatal=0 | undef_refs=0 | undef_cites=0 | bib_err=0`, **`0` lỗi `Overfull >= 12pt`**, `multiply_defined=0`, `Mẫu 13` giữ nguyên `100%` |
| **11. Bộ 9 tài liệu `docs/`** | `docs/{AUTONOMOUS_PROGRESS,PERFORMANCE_IMPROVEMENT_PLAN,TEXT2SQL_ERROR_ANALYSIS,ABLATION_RESULTS,MODEL_COMPARISON,GENERALIZATION_RESULTS,FINAL_EXPERIMENT_AUDIT,FINAL_CHANGELOG,FINAL_ACCEPTANCE_REPORT}.md` | **`VERIFIED`** | Đầy đủ `9/9` tệp có liên kết dữ liệu gốc JSON tương ứng |
| **12. Sao lưu & Chống thất thoát** | `backups/pre_master_v3_20261218/`, Git history nguyên vẹn | **`VERIFIED`** | Không `git push`, không xóa DB/checkpoint/log/PDF gốc |

---

## 2. Ghi nhận minh bạch các hạn chế & trạng thái quan sát được

1. **Khắc phục triệt để lỗi đồng bộ `customers` >90s & nhãn `Eval Dashboard`:** Đã bỏ `MATERIALIZED`, lọc `customer_id > 0`, đặt `work_mem = '64MB'` giúp `/api/refresh` xanh sạch (`20,96s`), kết thúc tiến trình cũ chiếm cổng `8765` để mở đủ `12` báo cáo LLM kèm `Holdout Unseen n=48`, đổi đúng tiêu đề `Regression (test.json · n=78)` và qua trọn 10 vòng QA trình duyệt (`1440x900` & `390x844`, `0` lỗi console).
2. **Đóng gói GGUF từ adapter `b6_3b_adapter.zip`:** Trong Kaggle Version 5, khâu gộp CPU sang `.gguf` gặp lỗi xung đột `peft` / `torchao==0.10.0` (chỉ hỗ trợ `>= 0.16.0`), nên kết quả `3B QLoRA v3` được xác thực bằng suy luận 4-bit NF4 trên T4 + chấm sống PostgreSQL (`52,56%` Overall), còn Ollama cục bộ tiếp tục chạy `qwen2.5-coder:3b`.
3. **Danh sách `10 skipped` trong `tests/`:** Toàn bộ `10` ca được bỏ qua có chủ đích trong `tests/test_v4.py::EnterpriseV4Tests` do yêu cầu `TEST_DATABASE_URL` có đặc quyền `CREATE/DROP DATABASE` (tránh tạo/xóa CSDL thật trong phiên kiểm định đóng băng). Không có ca `pytest` nào thất bại (`0 failed`).
4. **Giới hạn tổng quát hóa, thống kê nhiều giả thuyết & an toàn:** `Executed Safety Violation = 0,00%` trên `test.json`, `val.json`, `holdout_unseen.json`, `MultiSpider-VI` và `0/410` dương tính giả trên SQL chuẩn hữu hạn chưa chứng minh an toàn tuyệt đối hay `0` âm tính giả ngoài tập kiểm thử; cặp `7B B5_plus vs B6_mixed_v2` (`p_raw = 0,04904`) và `B5 vs B6` đơn miền (`p_raw = 0,03906`) đều chuyển thành **`p_holm = 0,1172`** sau hiệu chỉnh Holm–Bonferroni nên chỉ mang tính thăm dò; cổng làm rõ quy tắc chỉ đạt `33,33%` (`1/3`) trên `holdout_unseen.json`; và CSDL `twin` (`20,18 GB`) là dữ liệu mô phỏng sổ cái kế toán kép.
5. **Biểu mẫu hành chính cần sinh viên xác nhận trước khi in nộp:** `Mẫu 13` (Phiếu giao nhiệm vụ, tr. `iii` / PDF tr. `5`) đang để trống có chủ đích theo bản gốc — không tự điền nhiệm vụ/ngày ký khi chưa có xác nhận chính thức; `Mẫu 10` (Giấy xác nhận quyền sở hữu sản phẩm, PDF tr. `105`) có điều khoản chuyển quyền sở hữu cho nhà trường sau bảo vệ — sinh viên cần đối chiếu mẫu chính thức của Trường Kỹ thuật và Công nghệ – ĐH Huế trước khi ký.
6. **Xác minh thực tế Ollama cục bộ (`ollama list`):** Chỉ có `qwen2.5-coder:3b` (gốc), `qwen2.5:1.5b` và `eos-copilot:latest`; chưa tồn tại tệp GGUF tinh chỉnh `vn-retailsql-coder:3b` trên máy cục bộ.

---

## 3. Hướng dẫn vận hành & Tích hợp tiếp mô hình Kaggle V5 (tùy chọn sau khi hoàn tất)

1. **Khởi chạy ứng dụng web hợp nhất trên Windows PowerShell:**
   ```powershell
   & "C:\Users\ADMIN\AppData\Local\Python\pythoncore-3.14-64\python.exe" scripts/start_analytics.py
   ```
   Truy cập **1 giao diện web hợp nhất duy nhất (12 tab)** tại: `http://127.0.0.1:8765/` (`7` tab điều hành bán lẻ + `Trợ lý Hỏi đáp AI`, `SQL Viewer & Kiểm định`, `Bảng dữ liệu & Lịch sử`, `Schema 68 Bảng & Từ điển`, `Dashboard Thực nghiệm`).
2. **Khi Kaggle Version 5 (`https://www.kaggle.com/code/trnhqucdn/notebookf8a94e80c7?scriptVersionId=384534008`) hoàn tất:**
   - Tải tệp `.gguf` và `colab_preds_vn_retailsql_tier123_3b_test.json` từ `/kaggle/working`.
   - Chạy lệnh nạp vào Ollama cục bộ và đánh giá lại trên `val.json` / `holdout_unseen.json`:
   ```powershell
   & "C:\Users\ADMIN\AppData\Local\Python\pythoncore-3.14-64\python.exe" scripts/vn_text2sql/import_gguf_to_ollama.py --gguf <duong_dan_gguf> --preds <duong_dan_preds_json>
   ```
