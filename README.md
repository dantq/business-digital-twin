# Xây dựng Nguyên mẫu Bản sao Số trong Bán lẻ: Dự báo Nhu cầu, Quản lý Tồn kho và Trợ lý AI (`thesis-v11-final-2026-12-10`)

Hệ thống nguyên mẫu **Bản sao Số trong Bán lẻ đa chi nhánh & Trợ lý Phân tích AI** vận hành trên cơ sở dữ liệu PostgreSQL `twin` (`10` cửa hàng tại TP. HCM, `60` SKU, `3` kênh bán POS/Online/B2B, `10` nhà cung cấp, `20.000` khách hàng định danh; bản nâng cấp khoa học & hệ thống hoàn chỉnh V11 đóng băng tại thẻ Git `thesis-v11-final-2026-12-10`, bảo toàn nguyên trạng các mốc `thesis-v10-final-2026-12-10`, `thesis-v9-final-2026-12-10`, `thesis-v8.1-final-2026-12-10`, `thesis-v8-final-2026-12-10`, `thesis-v7-multiturn-2026-12-09` và `thesis-final-2026-12-09`).

> **Lưu ý dữ liệu mô phỏng:** Toàn bộ giao dịch kinh doanh nội bộ trên `twin` là **100% MÔ PHỎNG** chuẩn kế toán kép phục vụ nghiên cứu đồ án; không đại diện cho doanh nghiệp thực. Các đánh giá khoa học bổ sung được kiểm chứng độc lập trên ba bộ dữ liệu công khai ngoài (`FreshRetailNet-50K`, `UCI Online Retail II`, chuỗi tháng `us_retail_sales`).

---

## 0. Hiểu nhanh đồ án trong 1 phút (Dành cho mọi người đọc)

Nếu bạn là người lần đầu mở dự án, có thể hình dung toàn bộ hệ thống giải quyết **một vòng điều hành khép kín của chuỗi 10 siêu thị bán cả hàng khô lẫn thực phẩm tươi sống** qua 4 bước dễ hiểu:

1. **Sổ sách sống chuẩn kế toán (`Bản sao Số dữ liệu`):** Mọi hóa đơn bán lẻ, lô sữa/thực phẩm có hạn sử dụng, đơn nhập hàng, công nợ và bút toán Nợ–Có đều liên kết chặt trên PostgreSQL (`66` bảng, kiểm tra tự động `63/63` quy tắc không lệch một đồng).
2. **Dự báo kèm khoảng an toàn (`9 mô hình + Conformal`):** Không chỉ đoán một con số dễ sai, hệ thống bù lại lượng cầu bị hụt những lúc kệ cháy hàng và đưa ra **khoảng dự báo trên–dưới bao phủ ~90% thực tế** cho cả lượng hàng bán 28 ngày lẫn dòng tiền 13 tuần.
3. **Đặt hàng không để thối hỏng & Giữ chân khách VIP (`Newsvendor FEFO + CLV`):** Hàng tươi sống bán theo quy tắc *lô sắp hết hạn xuất trước (`FEFO`)* và **khóa trần lượng đặt dưới 65% hạn sử dụng**, nhờ đó giảm **88,6%–99,3%** lượng hàng phải vứt bỏ vì hết hạn. Song song đó, mô hình xác suất `BG/NBD` phát hiện sớm khách quen có nguy cơ bỏ đi để chăm sóc đúng người.
4. **Hỏi đáp tiếng Việt không bịa số & Duyệt quyết định 2 bước (`Chatbot 5 lớp + Cockpit 8 thẻ`):** Dashboard và Chatbot đọc chung một ảnh chụp dữ liệu đóng băng (`Snapshot MVCC`) giúp đồng nhất số liệu quy chiếu giữa hai kênh theo mốc dữ liệu chốt; câu hỏi mở được dịch sang SQL chỉ đọc và kiểm duyệt cây ngữ pháp (`AST sqlglot`) trước khi chạy.

### Bảng giải nghĩa nhanh các con số kết quả chính trong khóa luận

| Con số trong báo cáo | Ý nghĩa thực tế dễ hiểu | Quy tắc đọc |
| :--- | :--- | :--- |
| **`Panel–ETS 11,85%` (`5` cửa sổ, `N=1.750`)** | Qua 5 tuần gốc trượt trên `FreshRetailNet-50K`, mô hình lai dẫn đầu toàn diện (thắng `Panel L2` `12,88%`, `p_Holm = 4,94×10⁻⁶`; tuần cuối `10,51%` / còn hàng `7,60%`). | Càng thấp càng chính xác |
| **Khôi phục cầu ẩn `3,04%–8,25%` (`1.504` ngày)** | Thí nghiệm che khuất giờ thực trên 1.504 ngày đủ hàng chứng minh thuật toán khử kiểm duyệt khôi phục sát nhu cầu thực khi kệ đứt hàng 2–6 giờ (`p_Holm ≤ 0,0026`). | Càng thấp càng sát cầu thực |
| **Bao phủ `Split-CQR 88,74%` & `NexCP 89,89%` (`W1–W5`, chọn $\rho$ không rò rỉ)** | CQR tách mẫu (`88,74% ± 4,29%`) giữ ổn định tuần tốt nhất; `NexCP` chọn siêu tham số $\rho^*_{\text{pre}}=0,95$ thuần trên ngày `42–62` đạt `89,89% ± 7,12%` (còn hàng `91,93%`, chọn trực tuyến `89,15%`), tránh sụp đổ cửa sổ `W3` của bản huấn luyện lại (`52,86%`). | Càng sát 90% càng chuẩn |
| **Tồn kho FEFO trên cầu thật `FreshRetailNet-50K`, biên ngày nguyên & kiện `auto`** | Lợi nhuận mô phỏng trên 50 chuỗi cầu thật vượt Base-Stock qua cả 8 kịch bản (`1×`: `+1,44` tr / `+39,2%`; `g=0`: `+7,11` tr / `+14,5%`; giá vốn `+20%`: `+13,35` tr trên mẫu số `6,50` tr; `d_z=1,58–1,87`). Phân tầng FEFO (`H_max − L_eff ≥ 1`, chặn biên `(0; 1)` ngày) sửa hàng lạnh 14N (`50,1% -> 93,2%`); làm tròn kiện `auto` loại bỏ vượt trần ở `m_pack=24, 48` (`0,0%` vượt). | Bền trước giả định & chặt biên toán |
| **Đa chế độ `30` hạt giống & `1.000` kịch bản `CVaR`** | Newsvendor vượt cả Base-Stock phân vị thực nghiệm qua 3 chế độ (`d_z = 0,68–0,97`; `NV-R7` giảm `88,2%` hủy, `NV-R14` giảm `61,6%` hủy và đạt lãi cao nhất `438,06` triệu); trên `1.000` kịch bản giữ `CVaR 10% = +19,19..+21,16` triệu VND. | Cỡ hiệu ứng lớn, đuôi dương |
| **CLV khách thật `UCI Online Retail II` (`4.966` KH) kèm KTC 95%** | Trên `4.966` khách thật UCI (`183` ngày): `E[Y(183)]` đạt `ROC-AUC = 0,8073` (vượt Recency & Logistic); CLV giảm có ý nghĩa trên **khách mua lặp `x ≥ 1`** (`−39,64 GBP`, KTC `[-83,76; -0,97]`) và nhóm **chi tiêu cao `Spend_Q4`** (`−119,82 GBP`, KTC `[-244,78; -16,74]`, GG vượt BG×CN `−39,37 GBP`), trong khi nhóm `x=0` chưa cải thiện (`+44,85 GBP`). | Phân rã rõ vùng hiệu lực |
| **Trợ lý AI `250` câu & Bộ khóa SHA-256 V10 (sau sửa `MT_05`)** | Sau sửa lỗi rò rỉ mã cửa hàng vào `LIMIT` và bổ sung kiểm định ngữ nghĩa sau AST (`validate_sql_semantics`): bộ khóa SHA-256 tăng **`39/40 -> 40/40`** (`8/8` chuỗi, `12/12` rủi ro, `6/6` hỏi lại an toàn), không hồi quy trên toàn bộ `250` câu (`180/180`, `35/35`, `35/35`, `AST 0,45 ms`). | Trung thực trước/sau sửa lỗi |
| **Ma trận tải A/B `5.000` req (`PgConnectionPool` + nén sẵn `/api/data`)** | Đối chứng cùng ngày (`1–64` luồng, `0,0%` lỗi): `PgConnectionPool` (tái dùng `98,5%–100,0%`) + bộ đệm nén sẵn `/api/data` tăng thông lượng **`50,5 -> 95,3 req/s` (`1,89×`)** ở 64 luồng, hạ `p95` **`−48,3%`** (`2.414,9 -> 1.248,6 ms`) và giảm một nửa CPU (`13,4% -> 7,3%`), RAM ổn định `183–188 MB`. | Chứng minh A/B đầy đủ 3 giai đoạn |

---

## 1. Live Demo Trực tuyến & Khởi chạy nhanh Hệ thống V5

- **Live Interactive Demo (GitHub Pages — bấm xem ngay không cần cài đặt):**
  - **Cockpit Điều hành 8 Tab:** https://dantq.github.io/business-digital-twin/
  - **Trợ lý Phân tích AI (`/chat`):** https://dantq.github.io/business-digital-twin/chat.html
  - *(Chạy 100% trên trình duyệt với đầy đủ 8 tab, 4 vai trò + che PII, What-If Simulator 4 chiều, chốt quyết định 2 bước, 58 truy vấn kiểm chứng & RAG BM25 từ `site/` qua [.github/workflows/pages.yml](.github/workflows/pages.yml); để tái tạo snapshot mới từ máy cục bộ chạy `.\.venv\Scripts\python.exe scripts\build_github_pages.py`.)*
- **Cockpit Điều hành (8 tab — bản Full-Stack cục bộ):** chạy [start-analytics.bat](start-analytics.bat) hoặc `.\.venv\Scripts\python.exe scripts\start_analytics.py`, mở http://127.0.0.1:8765.
- **Trợ lý Phân tích AI (`/chat`):** mở http://127.0.0.1:8765/chat hoặc chạy [start-sql-chat.bat](start-sql-chat.bat) (vận hành mặc định mô hình Ollama cục bộ `eos-copilot:latest` nền `Qwen2.5-7B-Instruct Q4_K_M` trên `127.0.0.1:11434`, đồng thời hỗ trợ `qwen2.5:1.5b` cho phép đo đối chứng loại trừ trên CPU, có Circuit Breaker dự phòng).
- **Bộ sinh dữ liệu doanh nghiệp V4 (`twin`):** chạy [run-generator.bat](run-generator.bat) / `./start-v4.ps1` (hoặc `./start-local.ps1`, cấu hình tại [config.v4.json](config.v4.json)). Kiểm tra nhanh trạng thái dữ liệu qua [check-status.bat](check-status.bat).

---

## 2. Năng lực cốt lõi phiên bản V5

- **Cockpit Điều hành 8 Tab & Phân quyền 4 Vai trò:** Tổng quan, Phân tích bán hàng (tách bạch `Store EBITDA` trước khấu hao với `EBT` khớp sổ cái; giỏ hàng Market Basket kiểm định Siêu bội 2×2 + BH-FDR), Khách hàng (`P(alive)`, `CLV 90 ngày` và radar giữ chân `VIP Nóng` 25–90 ngày theo BG/NBD + Gamma–Gamma), Quản trị tồn kho (tối ưu Newsvendor hàng khả hoại có trần hạn dùng FEFO ≤ 65% + phương sai giao trễ NCC, luân chuyển xe bảo ôn liên chi nhánh & xả cận hạn), Nhà cung cấp (gom PO theo 10 NCC, kiểm tra MOV 15 triệu VND & cảnh báo giữ đơn Credit Hold), Dòng tiền (`CCC = DIO + DSO − DPO` & vốn lưu động tự tài trợ), Dự báo & Kế hoạch (9 mô hình thống kê/panel, dải Conformal đơn điệu + Gibbs–Candès ACI, giám sát SLA MLOps, mô phỏng độ nhạy 4 chiều *What-If Simulator*) và Trợ lý dữ liệu.
- **Chốt Quyết định Vận hành Khép kín (`Closed-Loop Decision Audit Ledger`):** hộp thoại xác nhận 2 bước kèm chứng từ đại diện và ghi chú chỉ đạo, khóa chống ghi trùng (Idempotent), tự động gộp PO khẩn cấp (`superseded`) khi duyệt PO trọn gói theo NCC, tách bạch *Chi ngân sách mua PO* với *Giá trị vốn & doanh thu bảo vệ*, và hỗ trợ thu hồi phê duyệt có lưu vết kiểm toán.
- **Trợ lý AI Lai Phòng thủ 5 Lớp & Bảo mật PII:** kết hợp `24` công cụ snapshot tất định (0 ảo giác số liệu, lọc chi nhánh thông minh, What-If trễ hạn NCC, Store EBITDA & EBT, tuổi nợ AR, hàng chậm/đứt kệ) với luồng Text-to-SQL xác nhận 2 bước (hỗ trợ YoY, so sánh 2 chi nhánh/kênh, AOV, biên lãi ròng, trí nhớ hội thoại nhiều lượt SQL+Tool), tiền lọc chống SQLi, phân tích AST chỉ đọc bằng `sqlglot`, kiểm soát CSRF Origin, 4 HTTP Security Headers và chế độ ẩn danh thông tin cá nhân ở tầng hiển thị (PII Masking định hướng theo Luật Bảo vệ dữ liệu cá nhân số 91/2025/QH15 & Nghị định 356/2025/NĐ-CP trên văn bản, KPI, bảng, SVG và CSV).

---

## 3. Cấu trúc Mã nguồn & Tài liệu chính

| Thành phần | Vị trí | Vai trò |
|---|---|---|
| Trợ lý AI lai, Text-to-SQL & Bể kết nối V11 | `src/retail_app/` (`db_pool.py`, `forecast.py`, `conversation_state.py`, `sql_chat.py`, `assistant.py`, `server.py`) | Bể kết nối `PgConnectionPool` + đệm nén `/api/data`, phân tầng FEFO biên ngày nguyên (`resolve_fefo_cycle_policy`) + làm tròn kiện `auto` (`select_pack_rounded_order`), kiểm định ngữ nghĩa sau AST (`validate_sql_semantics`) & 24 công cụ đơn định |
| Mô hình dữ liệu doanh nghiệp V4 | `src/twin/` | Động cơ mô phỏng kế toán kép, lô FEFO, công nợ nhiều đợt & rollup lũy tiến |
| Kho tri thức nội bộ RAG | [knowledge_base/](knowledge_base/README.md) | Tài liệu nghiệp vụ & từ điển chỉ tiêu phục vụ truy xuất BM25 |
| Khóa luận Tốt nghiệp & Slide | [thesis/main.tex](thesis/main.tex) · [Khoa-Luan-Tot-Nghiep.pdf](Khoa-Luan-Tot-Nghiep.pdf) · [Slide-Bao-Ve-Khoa-Luan-HUET.pptx](Slide-Bao-Ve-Khoa-Luan-HUET.pptx) | Bản PDF hoàn chỉnh `111` trang ([Khoa-Luan-Tot-Nghiep.pdf](Khoa-Luan-Tot-Nghiep.pdf)), gói Overleaf [thesis-overleaf.zip](thesis-overleaf.zip) và bộ `22` slide bảo vệ chuẩn HUET |
| Bản Live Demo GitHub Pages | `site/` · [build_github_pages.py](scripts/build_github_pages.py) · [pages.yml](.github/workflows/pages.yml) | Bản web tĩnh tương tác đủ 8 tab + What-If + Trợ lý Snapshot/RAG tự động deploy lên GitHub Pages |
| Kiểm thử & Tái lập SHA-256 | `tests/` · [REPRODUCIBILITY-MANIFEST-V11.json](docs/REPRODUCIBILITY-MANIFEST-V11.json) · [V10](docs/REPRODUCIBILITY-MANIFEST-V10.json) · [V9](docs/REPRODUCIBILITY-MANIFEST-V9.json) · [V8](docs/REPRODUCIBILITY-MANIFEST-V8.json) · [V7](docs/REPRODUCIBILITY-MANIFEST-V7.json) · [V6](docs/REPRODUCIBILITY-MANIFEST-V6.json) | `29` bộ kiểm thử tự động (`236` bài kiểm thử; `10` ca tạo CSDL tạm opt-in) và `30` tệp báo cáo (`24` tệp JSON thực nghiệm + `6` bản kê SHA-256) |

### Hồ sơ Kiểm toán Khoa học & Bảo vệ Đồ án (V10–V11)
- [Báo cáo Kiểm toán & Bảng điểm V11 (`AUDIT_REPORT_V11.md`)](docs/AUDIT_REPORT_V11.md) · [Biểu mẫu đánh giá mù AI ngoài (`EXTERNAL-BLIND-AI-EVAL-TEMPLATE.csv`)](docs/EXTERNAL-BLIND-AI-EVAL-TEMPLATE.csv)
- [Báo cáo Kiểm toán V10 (`AUDIT_REPORT.md`)](docs/AUDIT_REPORT.md) · [Nhật ký Chỉnh sửa (`REVISION_LOG.md`)](docs/REVISION_LOG.md) · [Thẩm định Phương pháp (`METHOD_VALIDATION.md`)](docs/METHOD_VALIDATION.md) · [Thẩm định Thực nghiệm (`EXPERIMENT_VALIDATION.md`)](docs/EXPERIMENT_VALIDATION.md) · [Bảng Chấm điểm V10 (`FINAL_SCORECARD.md`)](docs/FINAL_SCORECARD.md)
- [Ngân hàng 85 câu phản biện Hội đồng (`DEFENSE_QA_V10.md`)](docs/DEFENSE_QA_V10.md) · [Kịch bản demo (`DEMO-RUNBOOK.md`)](docs/DEMO-RUNBOOK.md) · [Tài liệu thuyết trình (`DEFENSE-PACK.md`)](docs/DEFENSE-PACK.md)
- [Dữ liệu hiện hành (`DATA-CARD-CURRENT.md`)](docs/DATA-CARD-CURRENT.md) · [Nghiệp vụ V4 (`V4.md`)](docs/V4.md) · [Lược đồ quan hệ (`ERD-v4.md`)](docs/ERD-v4.md) · [SQL mẫu (`queries-v4.sql`)](docs/queries-v4.sql) · [Giao thức khóa Holdout (`FUTURE-TEST-PROTOCOL.md`)](docs/FUTURE-TEST-PROTOCOL.md)

---

## 4. Tái lập Thí nghiệm & Kiểm thử (Thẻ `thesis-v11-final-2026-12-10` & các mốc bảo toàn V10/V9/V8.1/V8/V7/V6)

```powershell
# 0. Chọn thẻ phát hành V11 mới nhất (hoặc các mốc lịch sử bảo toàn V10 / V9 / V8.1 / V8 / V7 / V6)
git checkout thesis-v11-final-2026-12-10

# 1. Bộ kiểm thử đơn vị & tích hợp (236 test cases trên 29 bộ) và kiểm chứng băm SHA-256 V11
$env:PYTHONPATH = "$PWD\src"
.\.venv\Scripts\python.exe -m unittest discover -s tests -p "test_*.py" -v
.\.venv\Scripts\python.exe scripts/verify_thesis_reproducibility_v11.py

# 2. Thực nghiệm kiểm định không rò rỉ V11 & bộ 4 thực nghiệm khoa học V10
.\.venv\Scripts\python.exe scripts/experiment_v11_rigor_validation.py
.\.venv\Scripts\python.exe scripts/experiment_inventory_sensitivity_v10.py
.\.venv\Scripts\python.exe scripts/experiment_clv_conformal_deep_v10.py
.\.venv\Scripts\python.exe scripts/experiment_multiturn_v10.py
.\.venv\Scripts\python.exe scripts/experiment_load_matrix_pooled_v10.py

# 3. Thực nghiệm kế thừa V9, V7 & V6 (UCI CLV, FreshRetailNet-50K tồn kho, Conformal, Hội thoại V7, 30 hạt giống)
.\.venv\Scripts\python.exe scripts/experiment_clv_uci_and_unified_v9.py
.\.venv\Scripts\python.exe scripts/experiment_inventory_real_demand_v9.py
.\.venv\Scripts\python.exe scripts/experiment_conformal_diagnostics_and_profiling_v9.py
.\.venv\Scripts\python.exe scripts/build_v7_locked_benchmark.py
.\.venv\Scripts\python.exe scripts/experiment_multiturn_rigor_v7.py
.\.venv\Scripts\python.exe scripts/experiment_freshretailnet_rigor_v6.py
.\.venv\Scripts\python.exe scripts/experiment_inventory_rigor_v6.py
.\.venv\Scripts\python.exe scripts/experiment_ai_system_rigor_v6.py

# 3. Thực nghiệm cơ sở V5 & ghép cặp 100 kịch bản sơ bộ
.\.venv\Scripts\python.exe scripts/benchmark_scientific_upgrades.py
.\.venv\Scripts\python.exe scripts/experiment_forecast_inventory_scenarios.py

# 4. Kiểm thử Web QA (122 ca), Stress-test 1.500 kịch bản và DOM/SVG click-through
.\.venv\Scripts\python.exe scripts/comprehensive_web_qa_suite.py
.\.venv\Scripts\python.exe scripts/stress_test_1500_suite.py
node scripts/audit_full_ui_clickthrough.mjs

# 5. Đối soát chỉ đọc dữ liệu V4 & cài đặt bảng rollup tăng dần
.\.venv\Scripts\python.exe scripts/validate_current_readonly.py
.\.venv\Scripts\python.exe scripts/install_dashboard_rollups.py
```

---

## 5. Khởi chạy bằng Docker Compose (tùy chọn)

```powershell
Copy-Item .env.example .env
# Đổi POSTGRES_PASSWORD trong .env thành mật khẩu phát triển riêng.
docker compose up --build -d
docker compose logs -f generator
```

> Khóa holdout tương lai (`artifacts/ml/future-test-current.json`) được giữ nguyên vẹn cho tới sau mốc ngày **12/12/2026** nhằm chống rò rỉ dữ liệu đánh giá.
