# Kịch bản Chạy thử và Demo Bảo vệ Đồ án (Phiên bản V5)

Ngày cập nhật: 06/12/2026. Đây là kịch bản trình diễn thực tế 8–10 phút trên máy bảo vệ dành cho hệ thống **Bản sao Số Doanh nghiệp Bán lẻ đa chi nhánh (V5)**.

## Trước buổi bảo vệ

- Khởi động PostgreSQL (`twin`) và chạy `start-analytics.bat` (script `scripts/start_analytics.py` tự động bật `ollama serve` cục bộ với mô hình `eos-copilot:latest` — Qwen2.5-7B — khi sẵn có, đồng thời có Circuit Breaker dự phòng).
- Chạy `start-analytics.bat` (hoặc `.\.venv\Scripts\python.exe scripts\start_analytics.py`), mở sẵn hai tab trình duyệt:
  1. `http://127.0.0.1:8765` (Cockpit điều hành 8 tab)
  2. `http://127.0.0.1:8765/chat` (Không gian Trợ lý phân tích chuyên sâu)
- Kiểm tra nhanh đèn trạng thái góc trái dưới báo `● Dữ liệu sẵn sàng` và mốc checkpoint hiển thị chuẩn `dd/mm/yyyy HH:MM ICT`.
- Không mở khóa hoặc chấm sớm tập `future-test-current.json` trước ngày kết thúc holdout (`12/12/2026`).

## Kịch bản trình diễn trực tiếp 8–10 phút

1. **Đặt vấn đề & Phân quyền Điều hành (1,5 phút — Tab *Tổng quan*):**
   - Giới thiệu quy mô Bản sao Số: `10` cửa hàng, `60` SKU khả hoại & tiêu dùng nhanh, `3` kênh (POS, Online, B2B), `20.000` khách định danh, sổ cái kép cân bằng tuyệt đối (`0 VND` chênh lệch).
   - Thao tác chuyển vai trò trên thanh trên cùng: **Chủ doanh nghiệp** → **CFO** (thẻ KPI tự chuyển sang `CCC = -6,5 ngày`, vốn lưu động tự tài trợ `~5,72 tỷ VND`) → **Cửa hàng trưởng** (tự khóa phạm vi 1 chi nhánh, ẩn số dư ngân hàng trung tâm và bật **🔒 Đang che PII** theo Nghị định 13/2023/NĐ-CP).

2. **Chốt quyết định khép kín 2 bước & Bản tin Vận hành (1,5 phút — Tab *Tổng quan*):**
   - Mở 1 thẻ cảnh báo trên dải **Thông báo vận hành** để xem chi tiết chứng từ và lịch sử đồng bộ đa trang.
   - Bấm **`⚡ Duyệt PO Khẩn cấp`**, sau đó bấm **`🏭 Duyệt PO 10 NCC`**: chỉ cho Hội đồng thấy hộp thoại **Xác nhận 2 bước**, cơ chế **Idempotent** chống ghi trùng ngân sách, tự động gộp lệnh PO khẩn cấp lẻ vào gói PO 10 NCC, và tách bạch **Chi mua PO** với **Giá trị vốn & doanh thu bảo vệ** trong Sổ Nhật Ký Kiểm Toán.

3. **Kinh tế lượng Khách hàng, Vận trù học Tồn kho & CFO (2 phút — Tab *Bán hàng*, *Khách hàng*, *Tồn kho*, *Dòng tiền*):**
   - *Phân tích bán hàng:* chỉ ra bảng Lãi/Lỗ cửa hàng tách bạch **Store EBITDA** (chấm KPI Cửa hàng trưởng) với **EBT**, và bảng gợi ý combo **Market Basket** có kiểm định Siêu bội 2×2 + hiệu chỉnh BH-FDR (`q < 1%`).
   - *Khách hàng:* chỉ ra nghiệm hội tụ MLE của **BG/NBD + Gamma–Gamma** và danh sách **40 VIP Nóng (ngưng 25–90 ngày)** cần gọi giữ chân ngay.
   - *Quản trị tồn kho:* trình bày công thức **Newsvendor + phương sai giao trễ NCC + trần FEFO ≤ 65% vòng đời** và phương án điều chuyển xe bảo ôn nội thành (`180.000 VND/chuyến`).

4. **Dự báo hiệu chuẩn Conformal, Giám sát MLOps & Mô phỏng Nếu–Thì (2 phút — Tab *Dự báo & kế hoạch*):**
   - Bật/tắt **Dải 90% đối xứng** và **Dải bất đối xứng đơn điệu** trên biểu đồ dự báo 28 ngày; chỉ ra bảng **MLOps SLA** (`4/4` luồng đạt chuẩn, khóa SHA-256).
   - Kéo thanh trượt **What-If Simulator** (`Sức mua -30%`, `NCC trễ +8 ngày`, `Giá vốn +15%`, `Thu tiền 65%`) để minh họa phản ứng tức thời của biên lãi gộp, số dòng chạm trần FEFO và đáy tiền mặt 13 tuần.

5. **Trợ lý AI Lai 5 lớp phòng thủ & Đối kháng SQLi (2 phút — Trang `/chat`):**
   - Bấm câu hỏi mẫu công cụ tất định (*"Dự báo dòng tiền 8 tuần tới"* hoặc *"Chu kỳ chuyển đổi tiền mặt CCC"*) → trả lời tức thời dưới `5 ms` kèm biểu đồ SVG.
   - Gõ câu hỏi mở (*"Lãi lỗ tháng 10 năm 2026 theo cửa hàng"*), trình diễn bước **Xem trước kế hoạch & SQL chỉ đọc** trước khi bấm `✅ Xác nhận đúng — Thực thi`, tiếp tục hỏi nối tiếp *"Còn tháng 9 thì sao?"*.
   - Gõ thử một câu tấn công (`DROP TABLE sales.orders;` hoặc `SELECT pg_read_file(...)`) để minh họa chặn tức thời ở tầng tiền lọc & AST `sqlglot` dưới `22 ms`.

## Lệnh kiểm tra nghiệm thu nhanh trước giờ bảo vệ

```powershell
# 1. Chay toan bo 213 bai kiem thu don vi & tich hop
$env:PYTHONPATH = "src"; .\.venv\Scripts\python.exe -m unittest discover -s tests -p "test_*.py"

# 2. Kiem toan DOM, hinh hoc SVG, CSV & phan quyen tren toan bo 8 tab
node scripts/audit_full_ui_clickthrough.mjs

# 3. Kiem thu 122 kich ban Web, Chatbot & Bao mat
$env:NO_PROXY = "127.0.0.1,localhost"; .\.venv\Scripts\python.exe scripts\comprehensive_web_qa_suite.py
```

## Phương án dự phòng khi trình diễn

- **Ollama tạm dừng:** hệ thống tự động dùng bộ 24 công cụ tất định và bộ sinh SQL theo mẫu đã kiểm chứng (`Circuit Breaker`), không làm gián đoạn buổi bảo vệ.
- **Xuất báo cáo cứng:** dùng nút **`🖨 In A4 / PDF`** hoặc **`🏭 PO theo NCC`** trên thanh tiêu đề để xuất ngay chứng từ chuẩn cho Hội đồng xem.
