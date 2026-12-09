# Retail Business Digital Twin & Executive Decision Cockpit (V5)

Hệ thống **Bản sao Số Doanh nghiệp Bán lẻ đa chi nhánh & Trợ lý Phân tích AI (phiên bản V5)** vận hành trên cơ sở dữ liệu PostgreSQL `twin` (`10` cửa hàng tại TP. HCM, `60` SKU, `3` kênh bán POS/Online/B2B, `10` nhà cung cấp, `20.000` khách hàng định danh).

> **Lưu ý dữ liệu mô phỏng:** Toàn bộ giao dịch kinh doanh nội bộ trên `twin` là **100% MÔ PHỎNG** chuẩn kế toán kép phục vụ nghiên cứu đồ án; không đại diện cho doanh nghiệp thực. Các đánh giá khoa học bổ sung được kiểm chứng độc lập trên ba bộ dữ liệu công khai ngoài (`FreshRetailNet-50K`, `UCI Online Retail II`, chuỗi tháng `us_retail_sales`).

---

## 0. Hiểu nhanh đồ án trong 1 phút (Dành cho mọi người đọc)

Nếu bạn là người lần đầu mở dự án, có thể hình dung toàn bộ hệ thống giải quyết **một vòng điều hành khép kín của chuỗi 10 siêu thị bán cả hàng khô lẫn thực phẩm tươi sống** qua 4 bước dễ hiểu:

1. **Sổ sách sống chuẩn kế toán (`Bản sao Số dữ liệu`):** Mọi hóa đơn bán lẻ, lô sữa/thực phẩm có hạn sử dụng, đơn nhập hàng, công nợ và bút toán Nợ–Có đều liên kết chặt trên PostgreSQL (`66` bảng, kiểm tra tự động `63/63` quy tắc không lệch một đồng).
2. **Dự báo kèm khoảng an toàn (`9 mô hình + Conformal`):** Không chỉ đoán một con số dễ sai, hệ thống bù lại lượng cầu bị hụt những lúc kệ cháy hàng và đưa ra **khoảng dự báo trên–dưới bao phủ ~90% thực tế** cho cả lượng hàng bán 28 ngày lẫn dòng tiền 13 tuần.
3. **Đặt hàng không để thối hỏng & Giữ chân khách VIP (`Newsvendor FEFO + CLV`):** Hàng tươi sống bán theo quy tắc *lô sắp hết hạn xuất trước (`FEFO`)* và **khóa trần lượng đặt dưới 65% hạn sử dụng**, nhờ đó giảm **88,6%–99,3%** lượng hàng phải vứt bỏ vì hết hạn. Song song đó, mô hình xác suất `BG/NBD` phát hiện sớm khách quen có nguy cơ bỏ đi để chăm sóc đúng người.
4. **Hỏi đáp tiếng Việt không bịa số & Duyệt quyết định 2 bước (`Chatbot 5 lớp + Cockpit 8 thẻ`):** Dashboard và Chatbot đọc chung một ảnh chụp dữ liệu đóng băng (`Snapshot MVCC`) nên số liệu luôn khớp nhau 100%; câu hỏi mở được dịch sang SQL chỉ đọc và kiểm duyệt cây ngữ pháp (`AST sqlglot`) trước khi chạy.

### Bảng giải nghĩa nhanh các con số kết quả chính trong khóa luận

| Con số trong báo cáo | Ý nghĩa thực tế dễ hiểu | Quy tắc đọc |
| :--- | :--- | :--- |
| **`WAPE 10,51%` (còn hàng `7,60%`)** | Tỷ lệ sai số dự báo trên tập siêu thị thực tế `FreshRetailNet-50K` (bán 100 đơn vị chỉ lệch ~7,6–10,5 đơn vị). | Càng thấp càng chính xác |
| **`p_Holm = 0,00033` (`< 0,05`)** | Bằng chứng thống kê khẳng định mô hình dự báo thắng cách lặp tuần cũ **không phải do ăn may**. | `< 0,05` là có ý nghĩa thống kê |
| **Bao phủ `CQR 91,71%` (mục tiêu `90%`)** | Hơn 91% số ngày thực tế nằm gọn bên trong khoảng dự báo an toàn dưới–trên của hệ thống. | Càng sát/vượt nhẹ 90% càng tốt |
| **Giảm `88,6%–99,3%` hàng hủy** | Tỷ lệ thực phẩm tươi sống hết hạn phải vứt bỏ được cắt giảm so với cách nhập cố định 21 ngày (thắng `10/10` đợt thử). | Giảm càng nhiều càng tiết kiệm |
| **`CVaR 10% = +19,87` triệu VND** | Mức lãi trung bình giữ được trong **10% kịch bản khủng hoảng xấu nhất** (trong khi quy tắc cũ bị lỗ `-9,79` triệu VND). | Càng dương càng chống rủi ro tốt |
| **`BG/NBD r = 0,9035`, `-60%` MAE** | Giảm 60% sai số đoán số lần mua lại của khách trong 6 tháng tới nhờ nhận diện đúng khách đã ngầm rời bỏ. | `r` gần `1` là xếp hạng rất chuẩn |
| **`50/50` câu & chặn `24/24` SQLi `< 14 ms`** | Trợ lý AI trả lời khớp sổ cái 50/50 câu kiểm chứng và chặn đứng 24 đòn tấn công chèn mã độc SQL trong chưa tới 0,014 giây. | Đạt 100% an toàn & chính xác |
| **Tải `32` luồng `p95 = 179,4 ms`** | Khi 32 người dùng truy cập cùng lúc, 95% lượt bấm trả kết quả trong chưa tới **0,18 giây** (`1.500/1.500` ca áp lực không lỗi). | Càng nhỏ hệ thống càng mượt |

---

## 1. Live Demo Trực tuyến & Khởi chạy nhanh Hệ thống V5

- **Live Interactive Demo (GitHub Pages — bấm xem ngay không cần cài đặt):**
  - **Cockpit Điều hành 8 Tab:** https://dantq.github.io/business-digital-twin/
  - **Trợ lý Phân tích AI (`/chat`):** https://dantq.github.io/business-digital-twin/chat.html
  - *(Chạy 100% trên trình duyệt với đầy đủ 8 tab, 4 vai trò + che PII, What-If Simulator 4 chiều, chốt quyết định 2 bước, 44 truy vấn kiểm chứng & RAG BM25 từ `site/` qua [.github/workflows/pages.yml](.github/workflows/pages.yml); để tái tạo snapshot mới từ máy cục bộ chạy `.\.venv\Scripts\python.exe scripts\build_github_pages.py`.)*
- **Cockpit Điều hành (8 tab — bản Full-Stack cục bộ):** chạy [start-analytics.bat](start-analytics.bat) hoặc `.\.venv\Scripts\python.exe scripts\start_analytics.py`, mở http://127.0.0.1:8765.
- **Trợ lý Phân tích AI (`/chat`):** mở http://127.0.0.1:8765/chat hoặc chạy [start-sql-chat.bat](start-sql-chat.bat) (sử dụng mô hình Ollama cục bộ `eos-copilot:latest` trên `127.0.0.1:11434` cho nhánh câu hỏi mở, tự động khởi chạy qua `scripts/start_analytics.py` và có Circuit Breaker dự phòng).
- **Bộ sinh dữ liệu doanh nghiệp V4 (`twin`):** chạy [run-generator.bat](run-generator.bat) / `./start-v4.ps1` (hoặc `./start-local.ps1`, cấu hình tại [config.v4.json](config.v4.json)). Kiểm tra nhanh trạng thái dữ liệu qua [check-status.bat](check-status.bat).

---

## 2. Năng lực cốt lõi phiên bản V5

- **Cockpit Điều hành 8 Tab & Phân quyền 4 Vai trò:** Tổng quan, Phân tích bán hàng (tách bạch `Store EBITDA` trước khấu hao với `EBT` khớp sổ cái; giỏ hàng Market Basket kiểm định Siêu bội 2×2 + BH-FDR), Khách hàng (`P(alive)`, `CLV 90 ngày` và radar giữ chân `VIP Nóng` 25–90 ngày theo BG/NBD + Gamma–Gamma), Quản trị tồn kho (tối ưu Newsvendor hàng khả hoại có trần hạn dùng FEFO ≤ 65% + phương sai giao trễ NCC, luân chuyển xe bảo ôn liên chi nhánh & xả cận hạn), Nhà cung cấp (gom PO theo 10 NCC, kiểm tra MOV 15 triệu VND & cảnh báo giữ đơn Credit Hold), Dòng tiền (`CCC = DIO + DSO − DPO` & vốn lưu động tự tài trợ), Dự báo & Kế hoạch (9 mô hình thống kê/panel, dải Conformal đơn điệu + Gibbs–Candès ACI, giám sát SLA MLOps, mô phỏng độ nhạy 4 chiều *What-If Simulator*) và Trợ lý dữ liệu.
- **Chốt Quyết định Vận hành Khép kín (`Closed-Loop Decision Audit Ledger`):** hộp thoại xác nhận 2 bước kèm chứng từ đại diện và ghi chú chỉ đạo, khóa chống ghi trùng (Idempotent), tự động gộp PO khẩn cấp (`superseded`) khi duyệt PO trọn gói theo NCC, tách bạch *Chi ngân sách mua PO* với *Giá trị vốn & doanh thu bảo vệ*, và hỗ trợ thu hồi phê duyệt có lưu vết kiểm toán.
- **Trợ lý AI Lai Phòng thủ 5 Lớp & Bảo mật PII:** kết hợp `24` công cụ snapshot tất định (0 ảo giác số liệu, lọc chi nhánh thông minh, What-If trễ hạn NCC, Store EBITDA & EBT, tuổi nợ AR, hàng chậm/đứt kệ) với luồng Text-to-SQL xác nhận 2 bước (hỗ trợ YoY, so sánh 2 chi nhánh/kênh, AOV, biên lãi ròng, trí nhớ hội thoại nhiều lượt SQL+Tool), tiền lọc chống SQLi, phân tích AST chỉ đọc bằng `sqlglot`, kiểm soát CSRF Origin, 4 HTTP Security Headers và chế độ ẩn danh thông tin cá nhân toàn diện (PII Masking định hướng theo Luật Bảo vệ dữ liệu cá nhân số 91/2025/QH15 & Nghị định 356/2025/NĐ-CP trên văn bản, KPI, bảng, SVG và CSV).

---

## 3. Cấu trúc Mã nguồn & Tài liệu chính

| Thành phần | Vị trí | Vai trò |
|---|---|---|
| Ứng dụng phân tích & Trợ lý AI V5 | `src/retail_app/` | Động cơ dự báo V5, Newsvendor FEFO, BG/NBD, Text-to-SQL AST, HTTP API & Cockpit |
| Mô hình dữ liệu doanh nghiệp V4 | `src/twin/` | Động cơ mô phỏng kế toán kép, lô FEFO, công nợ nhiều đợt & rollup lũy tiến |
| Kho tri thức nội bộ RAG | [knowledge_base/](knowledge_base/README.md) | Tài liệu nghiệp vụ & từ điển chỉ tiêu phục vụ truy xuất BM25 |
| Khóa luận Tốt nghiệp & Slide | [thesis/main.tex](thesis/main.tex) · [Khoa-Luan-Tot-Nghiep.pdf](Khoa-Luan-Tot-Nghiep.pdf) · [Slide-Bao-Ve-Khoa-Luan-HUET.pptx](Slide-Bao-Ve-Khoa-Luan-HUET.pptx) | Bản PDF hoàn chỉnh ([Khoa-Luan-Tot-Nghiep.pdf](Khoa-Luan-Tot-Nghiep.pdf)), gói Overleaf [thesis-overleaf.zip](thesis-overleaf.zip) và bộ `22` slide bảo vệ chuẩn HUET |
| Bản Live Demo GitHub Pages | `site/` · [build_github_pages.py](scripts/build_github_pages.py) · [pages.yml](.github/workflows/pages.yml) | Bản web tĩnh tương tác đủ 8 tab + What-If + Trợ lý Snapshot/RAG tự động deploy lên GitHub Pages |
| Kiểm thử tự động | `tests/` | 24 tệp kiểm thử đơn vị và tích hợp (`213` bài kiểm thử; `10` ca ghi CSDL opt-in qua `RUN_V4_DB_TESTS=1`) |

### Tài liệu tham khảo & Bảo vệ Đồ án
- [Dữ liệu hiện hành (`DATA-CARD-CURRENT.md`)](docs/DATA-CARD-CURRENT.md) · [Nghiệp vụ V4 (`V4.md`)](docs/V4.md) · [Lược đồ quan hệ (`ERD-v4.md`)](docs/ERD-v4.md) · [SQL mẫu (`queries-v4.sql`)](docs/queries-v4.sql)
- [Hướng dẫn phân tích (`ANALYTICS.md`)](docs/ANALYTICS.md) · [Tình huống quyết định (`DECISION-USE-CASES.md`)](docs/DECISION-USE-CASES.md) · [Giao thức khóa Holdout tương lai (`FUTURE-TEST-PROTOCOL.md`)](docs/FUTURE-TEST-PROTOCOL.md)
- [Kịch bản demo (`DEMO-RUNBOOK.md`)](docs/DEMO-RUNBOOK.md) · [Tài liệu thuyết trình (`DEFENSE-PACK.md`)](docs/DEFENSE-PACK.md) · [Câu hỏi phản biện (`DEFENSE-QA.md`)](docs/DEFENSE-QA.md)

---

## 4. Tái lập Thí nghiệm & Kiểm thử

```powershell
# 1. Bộ kiểm thử đơn vị & tích hợp (213 test cases)
$env:PYTHONPATH = "$PWD\src"
.\.venv\Scripts\python.exe -m unittest discover -s tests -p "test_*.py" -v

# 2. Thực nghiệm khoa học V5 (FreshRetailNet-50K, UCI Online Retail II, Prophet, V4)
.\.venv\Scripts\python.exe scripts/benchmark_scientific_upgrades.py

# 3. Thực nghiệm ghép cặp 100 kịch bản tồn kho (Wilcoxon hiệu chỉnh Holm)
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
