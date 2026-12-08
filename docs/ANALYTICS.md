# Kiến trúc Vận hành Ứng dụng Phân tích Bán lẻ & Trợ lý AI (V5)

Tài liệu này mô tả kiến trúc thời gian chạy, quy ước chỉ tiêu tài chính–vận hành, động cơ dự báo–tối ưu V5, cơ chế bảo mật Trợ lý AI và quy trình kiểm thử đối với ứng dụng web điều hành tại `src/retail_app/`.

## 1. Khởi chạy và Quản lý Dịch vụ

- **Khởi chạy giao diện Cockpit & Trợ lý AI:** chạy [start-analytics.bat](../start-analytics.bat) (hoặc `.\.venv\Scripts\python.exe scripts\start_analytics.py`), truy cập Dashboard tại `http://127.0.0.1:8765` và Trợ lý `/chat` tại `http://127.0.0.1:8765/chat`. Có thể mở nhanh giao diện `/chat` kèm kiểm tra Ollama bằng [start-sql-chat.bat](../start-sql-chat.bat).
- **Chạy nền và tự khởi động (tùy chọn):** dùng [start_analytics_background.ps1](../scripts/start_analytics_background.ps1) / [stop_analytics_background.ps1](../scripts/stop_analytics_background.ps1) để quản lý tiến trình nền qua `.venv/analytics.pid`; dùng [install_analytics_startup.ps1](../scripts/install_analytics_startup.ps1) / [uninstall_analytics_startup.ps1](../scripts/uninstall_analytics_startup.ps1) để đăng ký tác vụ Windows khi cần.
- **Tách biệt tiến trình đọc–ghi:** Ứng dụng chỉ đọc cơ sở dữ liệu PostgreSQL **`twin`** qua vai trò đặc quyền tối thiểu (`read-only`) và không ghi giao dịch kinh doanh vào sổ kế toán gốc; tiến trình sinh dữ liệu (`src/twin`) vận hành độc lập.

## 2. Kiến trúc Cockpit 8 Tab, Snapshot MVCC & Hiệu năng

Cockpit web điều hành được tổ chức thành **8 phân hệ chuyên biệt** kèm bộ chuyển đổi góc nhìn theo **4 vai trò điều hành** (*Chủ doanh nghiệp*, *CFO*, *Quản lý kho & mua hàng*, *Cửa hàng trưởng*), hỗ trợ lọc thời gian `dd/mm/yyyy`, ẩn danh PII toàn diện, in báo cáo A4 và xuất CSV tiêu đề tiếng Việt trên 41 bảng dữ liệu:

1. **Tổng quan:** Theo dõi doanh thu thuần, giá vốn, lợi nhuận gộp, tiền sẵn dùng, tồn kho, Bản tin Vận hành V2 (7 thẻ ưu tiên tích hợp nút hỏi thẳng Chatbot) và thanh tác vụ Phê duyệt Quyết định Khép kín 2 bước.
2. **Phân tích bán hàng:** Lọc linh hoạt theo ngày/tuần/tháng/quý/năm; báo cáo lãi/lỗ chi nhánh tách bạch **`Store EBITDA`** (trước khấu hao tài sản cố định của Hội sở) với **`EBT`** (lợi nhuận trước thuế khớp sổ cái tổng); phân tích giỏ hàng *Market Basket* kèm kiểm định Siêu bội `2×2` hiệu chỉnh đa giả thuyết `BH-FDR` (`q = 0,05`).
3. **Khách hàng:** Thống kê RFM, phân tích giá trị vòng đời theo cặp mô hình xác suất **`BG/NBD + Gamma–Gamma`** (`P(alive)`, `CLV 90 ngày`) và radar giữ chân nhóm **VIP Nóng** (vắng mặt `25–90` ngày, loại trừ mã khách vãng lai `0`).
4. **Quản trị tồn kho:** Tồn khả dụng/giữ hàng/đang đặt theo lô FEFO, phân loại cảnh báo hết hạn/cận hạn `7–30` ngày, gợi ý đặt hàng **`Perishable Newsvendor`** có trần hạn dùng `≤ 65%` vòng đời + phương sai giao trễ nhà cung cấp, và kế hoạch cứu hàng cận hạn (luân chuyển xe bảo ôn liên chi nhánh vs giảm giá xả tồn tại chỗ).
5. **Nhà cung cấp:** Tổng hợp dòng mua hàng, nhận nhiều đợt, tỷ lệ giao trễ, công nợ phải trả và gom đơn đặt hàng PO theo 10 nhà cung cấp có kiểm tra ngưỡng tối thiểu **MOV (`15 triệu VND`)** và cờ cảnh báo giữ đơn **`Credit Hold`**.
6. **Dòng tiền:** Quản trị thanh khoản và vốn lưu động CFO qua **Chu kỳ chuyển đổi tiền mặt (`CCC = DIO + DSO − DPO`)**, dòng tiền thực hoạt động/đầu tư/tài trợ, tuổi nợ phải thu AR và nghĩa vụ đã ghi nhận.
7. **Dự báo & Kế hoạch:** Dự báo chuỗi doanh thu/sản lượng `28 ngày`, kế hoạch tiền `13 tuần` (3 kịch bản thanh khoản độc lập), dải bất định **CQR/ACI**, bảng giám sát SLA mô hình MLOps và bộ mô phỏng độ nhạy **`What-If Simulator` 4 chiều** (thay đổi đồng thời cầu, giá vốn, độ trễ giao hàng `+ΔL` ngày có khóa trần FEFO).
8. **Trợ lý dữ liệu:** Tích hợp đồng bộ ngữ cảnh sang `/chat`, hỗ trợ `24` công cụ snapshot tất định, tra cứu tài liệu BM25 và Text-to-SQL hai bước xác nhận.

### Đồng bộ MVCC, Rollup lũy tiến và Cơ chế chống quá tải
- **MVCC Snapshot:** Mỗi lượt làm mới dữ liệu mở một exported MVCC snapshot trong transaction `REPEATABLE READ READ ONLY`; tối đa 3 worker đọc đồng thời trên cùng ảnh chụp đó, bảo đảm tất cả tab KPI, bảng và chuỗi dự báo khớp cùng một mốc `as_of`.
- **Incremental Rollups (`dashboard_cache`):** Các bảng `daily_retail`, `daily_products` và `daily_account_activity` được cập nhật lũy tiến đồng bộ đến micro-giây với `simulation.dataset.processed_until` (cài đặt/backfill qua [install_dashboard_rollups.py](../scripts/install_dashboard_rollups.py)); khi watermark chưa khớp, hệ thống tự động lùi về truy vấn sổ nguồn.
- **Đệm & Chống bão truy vấn:** Kết hợp bộ nhớ đệm LRU 16 shard (`1.024` mục, TTL `300 s`), cơ chế **Singleflight coalescing** và **Circuit Breaker** cho Ollama (`3` lỗi liên tiếp mở mạch `30 s`, tự chuyển mạch sang bộ sinh SQL tất định). Độ trễ truy vấn chuẩn hóa với giới hạn timeout `90 s`; trình duyệt tự đồng bộ trạng thái mỗi `5 s` và giữ nguyên bộ lọc đang thao tác.

## 3. Quy ước Chỉ tiêu Tài chính – Vận hành

- **Doanh thu & Trả hàng:** Doanh thu thuần tính sau chiết khấu, không gồm VAT; trả hàng ghi âm đúng ngày phát sinh sự kiện trả và đảo giá vốn theo sổ kho.
- **Tách bạch Store EBITDA & EBT:** `Store EBITDA` loại trừ chi phí khấu hao chung do Hội sở phân bổ để đánh giá hiệu quả vận hành của Cửa hàng trưởng; `EBT = EBITDA − Khấu hao` khớp tuyệt đối sổ cái tổng hợp (`∑Balance = 0`).
- **Khách hàng & Rời bỏ:** Khách mã `0` là khách vãng lai, được loại khỏi tính toán `BG/NBD` và `CLV`. Nhóm *VIP Nóng* (`25–90 ngày`) là tập mục tiêu phân tích xác suất theo `P(alive)`, không khẳng định rời bỏ vĩnh viễn.
- **Nhà cung cấp & Tồn kho:** Xác suất giao trễ `p_late` đánh giá theo từng dòng/đợt nhận so với ngày cam kết `expected_at` (không tính đơn chưa đến hạn). Tồn hữu ích khấu trừ lượng hàng cận hạn không kịp tiêu thụ trước hạn dùng theo FEFO.
- **Thanh khoản:** Tiền sẵn dùng = `CASH + BANK`; tài khoản `CLEARING` (chờ đối soát thẻ/COD) được tách riêng khỏi tiền chi tiêu ngay và bị loại khỏi chuỗi dự báo dòng tiền thực.

## 4. Động cơ Dự báo, Hiệu chuẩn Bất định & Tối ưu Tồn kho (V5)

- **Danh mục 9 mô hình V5 (`forecast_models.py`):** Mở rộng từ 4 mô hình cơ sở sang 9 ứng viên chuyên biệt (`seasonal_naive`, `weekday_mean`, `weighted_weekday`, `weekday_trend`, `croston_sba`, `auto_ets_damped`, `holt_winters_damped`, `seasonal_yoy_weekday`, `monthday_hybrid`), tổ hợp thích nghi **`adaptive_ensemble`** cùng **`Global Panel Regression`** (`L1`, `Tweedie`, `uncensored` khử kiểm duyệt hết hàng) và mô hình lai theo chân trời (`hybrid_panel_auto_ets`, `horizon_aware_gbdt_ets`).
- **Hiệu chuẩn bất định CQR & ACI:** Xây dựng dải dự báo mục tiêu `90%` không tham số bằng *Conformalized Quantile Regression* (có phép chiếu đơn điệu không giảm `monotonic_lead_spreads` theo tuần chân trời) và *Adaptive Conformal Inference* (`γ = 0,05`) thích nghi khi phân phối dịch chuyển.
- **Khai thác & Tái lập khoa học:** Chạy [benchmark_scientific_upgrades.py](../scripts/benchmark_scientific_upgrades.py) để tái lập thực nghiệm trên 3 chuẩn công khai (`FreshRetailNet-50K`, `UCI Online Retail II`, chuỗi tháng ngoài) và `twin`; chạy [experiment_forecast_inventory_scenarios.py](../scripts/experiment_forecast_inventory_scenarios.py) để tái lập thực nghiệm ghép cặp 100 kịch bản Newsvendor FEFO (`p = 0,0075`). Xem thêm [EXPERIMENT-SCIENTIFIC-UPGRADES-V5.json](EXPERIMENT-SCIENTIFIC-UPGRADES-V5.json) và [ml-evaluation.json](ml-evaluation.json).
- **Quyết định khép kín (`decisions.py`):** Mọi phê duyệt PO khẩn cấp, PO trọn gói 10 NCC, điều chuyển cứu cận hạn và kích hoạt giữ chân VIP đều qua xác nhận 2 bước kèm khóa **Idempotent**, tự động chuyển trạng thái PO lẻ sang `superseded` khi duyệt gói NCC, tách bạch *Chi ngân sách mua hàng* với *Giá trị bảo vệ*, và lưu vết thu hồi bất biến trong SQLite cục bộ.

## 5. Trợ lý AI Lai Phòng thủ 5 Lớp & Kiểm thử

Trợ lý vận hành theo kiến trúc lai **3 luồng** có trí nhớ hội thoại nhiều lượt thống nhất (SQL + Tool):
1. **Nhánh 1 — 24 Công cụ Snapshot tất định (`< 5 ms`):** Phục vụ các câu hỏi nghiệp vụ cốt lõi (dự báo, Newsvendor FEFO, What-If trễ hạn, gom PO MOV/Credit Hold, cứu cận hạn, Store EBITDA/EBT, CCC, tuổi nợ AR/AP, VIP Nóng BG/NBD, giỏ hàng Siêu bội, dò dị biệt BH-FDR, giám sát MLOps) — bảo đảm **0 ảo giác số liệu** và khớp `100%` với Cockpit.
2. **Nhánh RAG BM25 cục bộ:** Tra cứu có trích dẫn từ `knowledge_base/` (tăng trọng số tiêu đề `1,75×`, xem [01_HUONG_DAN_TRO_LY.md](../knowledge_base/01_HUONG_DAN_TRO_LY.md)).
3. **Nhánh 2 — Text-to-SQL 2 bước phòng thủ 5 lớp:** (1) Bảo vệ CSRF Origin + 4 HTTP Security Headers + ẩn danh PII (NĐ 13/2023/NĐ-CP); (2) Tiền lọc biểu thức chính quy chặn SQLi (`< 22 ms`); (3) Kiểm định cây cú pháp trừu tượng AST bằng `sqlglot` (chỉ duy nhất nút `Select`, whitelist bảng/cột, gắn `LIMIT`); (4) Xác nhận kế hoạch theo `plan_id`; (5) Thực thi PostgreSQL bằng role chỉ đọc kèm `statement_timeout`.

### Lệnh cài đặt quyền & Kiểm thử nghiệm thu
```powershell
# Cài đặt role chỉ đọc cho Dashboard & Chatbot trên PostgreSQL twin
.\.venv\Scripts\python.exe scripts/setup_analytics.py

# Bộ kiểm thử đơn vị & tích hợp (213 test cases)
$env:PYTHONPATH = "$PWD\src"
.\.venv\Scripts\python.exe -m unittest discover -s tests -p "test_*.py" -v

# Bộ Web QA 122 kịch bản, Stress-test 1.500 kịch bản & Audit UI 8 tab
$env:NO_PROXY = "127.0.0.1,localhost"
.\.venv\Scripts\python.exe scripts/comprehensive_web_qa_suite.py
.\.venv\Scripts\python.exe scripts/stress_test_1500_suite.py
node scripts/audit_full_ui_clickthrough.mjs
```

Xem báo cáo kiểm chứng mới nhất tại [EXPERIMENT-WEB-CHATBOT-1500-STRESS.json](EXPERIMENT-WEB-CHATBOT-1500-STRESS.json). Không xuất `.env` ra log và không truyền thông tin xác thực qua URL.
