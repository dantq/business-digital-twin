# Xây dựng Nguyên mẫu Bản sao Số trong Bán lẻ: Dự báo Nhu cầu, Quản lý Tồn kho và Trợ lý AI (`thesis-v8.1-final-2026-12-10`)

Hệ thống nguyên mẫu **Bản sao Số trong Bán lẻ đa chi nhánh & Trợ lý Phân tích AI** vận hành trên cơ sở dữ liệu PostgreSQL `twin` (`10` cửa hàng tại TP. HCM, `60` SKU, `3` kênh bán POS/Online/B2B, `10` nhà cung cấp, `20.000` khách hàng định danh; bản hoàn thiện in ấn & đồng bộ tên đề tài chính thức đóng băng tại thẻ Git `thesis-v8.1-final-2026-12-10`, bảo toàn nguyên trạng các mốc `thesis-v8-final-2026-12-10` tại `29bcefa`, V7 `thesis-v7-multiturn-2026-12-09` tại `f8cc51b` và V6 `thesis-final-2026-12-09` tại `f6044c6`).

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
| **Bao phủ `Split-CQR 88,74% / 91,03%`** | CQR tách mẫu nghiêm ngặt giữ ổn định ~90% thực tế nằm trong biên an toàn trên–dưới qua cả 5 cửa sổ (`SD = 4,29%`, khắc phục hẳn biến động khi huấn luyện lại). | Càng sát 90% càng chuẩn |
| **Đạt lợi nhuận cao hơn trên `30/30` hạt giống, giảm `99,1%` hàng hủy** | Newsvendor gắn trần FEFO (mặc định `65%`, độ nhạy cho thấy `60%` tối ưu ở chu kỳ rà soát tuần) vượt quy tắc tĩnh 21 ngày trên cả `30/30` hạt giống ở 3 chế độ (`2.160` tập, `p = 1,86×10⁻⁹`). | Giảm càng nhiều càng tiết kiệm |
| **`CVaR 10% = +19,19..+21,16` triệu (`1.000` kịch bản)** | Mức lãi trung bình giữ được trong **100 kịch bản xấu nhất** (và `+14,96..+17,79` triệu ở `CVaR 3%`, trong khi quy tắc cũ lỗ `-9,16` triệu VND). | Càng dương càng chống rủi ro tốt |
| **`BG/NBD AUC = 0,9896`, `-31,0%` MAE nhóm `Q2–Q4`** | Giảm `60,0%` MAE lượt mua lại toàn tập và vẫn giảm `31,0%` khi bỏ hẳn nhóm đã rời bỏ `Q1`; `Gamma–Gamma` giảm `16,0%` MAE so với trung bình toàn cục (`r = 0,6828`). | `AUC` và `r` gần `1` là rất chuẩn |
| **Bộ chuẩn `250` câu AI & Hội thoại V7 (`4`/`8` chỉ số)** | Sau nâng cấp động cơ trạng thái `ConversationState` (`V7`): bộ `250` câu tăng `S4` từ `28/40 (70,0%) → 40/40 (100,0%)`, tổng trong miền `180/180 (100,0%)`, từ chối sạch `S5` đạt `35/35 (100,0%)` và chặn `35/35` đối kháng (`AST 0,42 ms`). Bộ chuẩn khóa độc lập `BENCHMARK-MULTITURN-V7-LOCKED.json` (`52` ca) đạt `39/40 (97,5%)` cấp lượt, `7/8` chuỗi trọn vẹn và `12/12` rủi ro/đồng thời (ca lỗi `V7_MT_05` gom sai cấp sản phẩm khi đối sánh kỳ). | Tách bạch V6–V7 và 4 phép đo |
| **Ma trận tải `5.000` yêu cầu HTTP (`1–64` luồng, `0%` lỗi HTTP)** | Mở rộng thông lượng lên `59,6 req/s` qua 5 mức đồng thời với RAM phẳng `192–194 MB` (tải đệm `32` luồng `p95 = 179,4 ms`; bộ áp lực `1.500/1.500` ca đạt `p95 = 1.244,3 ms`). | Càng nhỏ và 0% lỗi càng mượt |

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
| Trợ lý AI lai, Text-to-SQL & Trạng thái V7 | `src/retail_app/` (`conversation_state.py`, `sql_chat.py`, `assistant.py`) | Bộ nhớ phiên có cấu trúc định phiên bản (`RLock`, cam kết hai pha `candidate_state`), 24 công cụ đơn định, BM25 & AST `sqlglot` |
| Mô hình dữ liệu doanh nghiệp V4 | `src/twin/` | Động cơ mô phỏng kế toán kép, lô FEFO, công nợ nhiều đợt & rollup lũy tiến |
| Kho tri thức nội bộ RAG | [knowledge_base/](knowledge_base/README.md) | Tài liệu nghiệp vụ & từ điển chỉ tiêu phục vụ truy xuất BM25 |
| Khóa luận Tốt nghiệp & Slide | [thesis/main.tex](thesis/main.tex) · [Khoa-Luan-Tot-Nghiep.pdf](Khoa-Luan-Tot-Nghiep.pdf) · [Slide-Bao-Ve-Khoa-Luan-HUET.pptx](Slide-Bao-Ve-Khoa-Luan-HUET.pptx) | Bản PDF hoàn chỉnh `95` trang ([Khoa-Luan-Tot-Nghiep.pdf](Khoa-Luan-Tot-Nghiep.pdf)), gói Overleaf [thesis-overleaf.zip](thesis-overleaf.zip) và bộ `22` slide bảo vệ chuẩn HUET |
| Bản Live Demo GitHub Pages | `site/` · [build_github_pages.py](scripts/build_github_pages.py) · [pages.yml](.github/workflows/pages.yml) | Bản web tĩnh tương tác đủ 8 tab + What-If + Trợ lý Snapshot/RAG tự động deploy lên GitHub Pages |
| Kiểm thử & Tái lập SHA-256 | `tests/` · [REPRODUCIBILITY-MANIFEST-V8.json](docs/REPRODUCIBILITY-MANIFEST-V8.json) · [REPRODUCIBILITY-MANIFEST-V7.json](docs/REPRODUCIBILITY-MANIFEST-V7.json) · [REPRODUCIBILITY-MANIFEST-V6.json](docs/REPRODUCIBILITY-MANIFEST-V6.json) | `25` bộ kiểm thử tự động (`220` bài kiểm thử; `10` ca tạo CSDL tạm opt-in) và `19` tệp JSON thực nghiệm/bản kê kèm băm SHA-256 |

### Tài liệu tham khảo & Bảo vệ Đồ án
- [Dữ liệu hiện hành (`DATA-CARD-CURRENT.md`)](docs/DATA-CARD-CURRENT.md) · [Nghiệp vụ V4 (`V4.md`)](docs/V4.md) · [Lược đồ quan hệ (`ERD-v4.md`)](docs/ERD-v4.md) · [SQL mẫu (`queries-v4.sql`)](docs/queries-v4.sql)
- [Hướng dẫn phân tích (`ANALYTICS.md`)](docs/ANALYTICS.md) · [Tình huống quyết định (`DECISION-USE-CASES.md`)](docs/DECISION-USE-CASES.md) · [Giao thức khóa Holdout tương lai (`FUTURE-TEST-PROTOCOL.md`)](docs/FUTURE-TEST-PROTOCOL.md)
- [Ngân hàng 45 câu phản biện V8 (`DEFENSE-COMMITTEE-45QA-V8.md`)](docs/DEFENSE-COMMITTEE-45QA-V8.md) · [Kịch bản demo (`DEMO-RUNBOOK.md`)](docs/DEMO-RUNBOOK.md) · [Tài liệu thuyết trình (`DEFENSE-PACK.md`)](docs/DEFENSE-PACK.md) · [Câu hỏi phản biện (`DEFENSE-QA.md`)](docs/DEFENSE-QA.md)

---

## 4. Tái lập Thí nghiệm & Kiểm thử (Thẻ `thesis-v8.1-final-2026-12-10`, V8 `thesis-v8-final-2026-12-10`, V7 & mốc V6)

```powershell
# 0. Chọn thẻ phát hành V8.1 mới nhất (hoặc V8 / V7 / V6 baseline tags)
git checkout thesis-v8.1-final-2026-12-10

# 1. Bộ kiểm thử đơn vị & tích hợp (220 test cases trên 25 bộ) và kiểm chứng băm SHA-256
$env:PYTHONPATH = "$PWD\src"
.\.venv\Scripts\python.exe -m unittest discover -s tests -p "test_*.py" -v
.\.venv\Scripts\python.exe scripts/verify_thesis_reproducibility_v8.py

# 2. Thực nghiệm hội thoại đa lượt V7 (S4 40/40 + Bộ chuẩn khóa V7 39/40 + Tái chạy 250 câu) & bộ V6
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
