# Các Tình huống Ra Quyết định Vận hành Khép kín (V5)

Tài liệu này mô tả năm tình huống điều hành thực tế kết nối giữa **Cockpit 8 tab**, **Trợ lý AI lai 24 công cụ**, và **Sổ Nhật ký Phê duyệt Quyết định Khép kín** trên cơ sở dữ liệu mô phỏng `twin`.

> **Lưu ý diễn giải:** Mọi ví dụ dưới đây vận hành trên dữ liệu mô phỏng (`seed = 42`). Các bước phân tích và phê duyệt mang tính hỗ trợ quyết định có kiểm soát của con người (*human-in-the-loop*), không thay thế thử nghiệm thị trường thực nghiệm hay suy diễn quan hệ nhân quả trên doanh nghiệp thật.

## 1. Ứng phó Nguy cơ Thiếu hàng & Trễ hạn Giao hàng (Supply Chain / Kho)

- **Tín hiệu kích hoạt:** Cảnh báo trên **Bản tin Vận hành V2**, SKU có `tồn khả dụng + hàng đang đặt < mức tồn mục tiêu`, hoặc phát hiện lịch sử mất đơn (`sales.lost_demand`) và độ trễ giao hàng từ nhà cung cấp (`p_late`).
- **Phân tích trên V5:** Tab *Quản trị tồn kho* & *Nhà cung cấp* (hoặc hỏi Chatbot công cụ *Perishable Newsvendor* & *What-If trễ hạn*) tính tốc độ bán `7N/28N`, khấu trừ lượng tồn cận hạn FEFO không kịp tiêu thụ, áp trần vòng đời **`≤ 65%` `shelf_life_days`** và mô phỏng độ nhạy phương sai khi nhà cung cấp giao trễ thêm `+ΔL` ngày (`0 → 10` ngày).
- **Quyết định khép kín:** Rà soát gói **gom PO theo 10 nhà cung cấp** (kiểm tra ngưỡng **MOV `15 triệu VND`** và danh sách **`Credit Hold`**), sau đó ký duyệt qua hộp thoại 2 bước; hệ thống tự động chuyển các lệnh PO khẩn cấp lẻ sang trạng thái `superseded` để chống chi trùng ngân sách.
- **Đánh giá khoa học:** Tham chiếu kết quả thực nghiệm ghép cặp 100 kịch bản ngẫu nhiên tại [EXPERIMENT-FORECAST-INVENTORY-100SCENARIOS.json](EXPERIMENT-FORECAST-INVENTORY-100SCENARIOS.json) (lợi nhuận ròng tăng `+4,59 triệu VND/kịch bản`, Wilcoxon hiệu chỉnh Holm `p = 0,0075`, giảm mạnh hủy hàng).

## 2. Phân tích Biến động Doanh thu, Điểm Dị biệt & Hiệu quả Chi nhánh (CEO / Cửa hàng trưởng)

- **Tín hiệu kích hoạt:** Doanh thu thuần tuần/tháng sụt giảm, hoặc công cụ dò dị biệt phát hiện ngoại lệ qua bộ lọc kháng nhiễu **`3 × 1,4826 × MAD` hiệu chỉnh `BH-FDR` (`q = 0,05`)**.
- **Phân tích trên V5:** Trên tab *Phân tích bán hàng* hoặc `/chat`, đối chiếu cùng kỳ năm trước (**YoY**), so sánh trực tiếp 2 cửa hàng/kênh và tách bạch **`Store EBITDA`** (trước khấu hao tài sản cố định của Hội sở, phản ánh năng lực Cửa hàng trưởng) với **`EBT`** (sau khấu hao, khớp sổ cái). Kiểm tra đồng thời giỏ hàng mua kèm (*Market Basket* Siêu bội `2×2` + `BH-FDR`) để gợi ý ghép combo kích cầu.
- **Đề xuất & Giới hạn:** Tập trung kiểm tra chi nhánh/nhóm hàng đóng góp mức giảm lớn nhất; tuyệt đối không suy diễn nguyên nhân từ khuyến mãi hoặc thay đổi giá đối thủ nếu biến đó chưa có trong dữ liệu.

## 3. Giữ chân Khách hàng Giá trị cao (CRM / Chủ doanh nghiệp)

- **Tín hiệu kích hoạt:** Phân tích tập khách hàng định danh (`customer_id > 0`, loại trừ khách vãng lai `0`) phát hiện các khách hàng chi tiêu cao có dấu hiệu giãn nhịp mua.
- **Phân tích trên V5:** Tab *Khách hàng* hoặc công cụ Chatbot *Radar VIP Nóng* sử dụng cặp mô hình xác suất **`BG/NBD + Gamma–Gamma`** (tối ưu L-BFGS-B phạt `L2`) để tách rạch ròi nhóm khách còn khả năng quay lại (`P(alive)`) với nhóm đã rời bỏ, ước lượng **`CLV 90 ngày`** và khoanh vùng nhóm **VIP Nóng** (vắng mặt `25–90 ngày`). Ngưỡng `60 ngày` là quy tắc phân tầng phân tích, không đồng nghĩa churn chắc chắn.
- **Quyết định khép kín:** Phê duyệt danh sách chiến dịch giữ chân nhóm VIP Nóng trên Cockpit (ghi nhận *Giá trị doanh thu 90 ngày được bảo vệ* vào Sổ kiểm toán, không tự động gửi tin nhắn ngoài hệ thống). Trong thực tế cần chia nhóm thử nghiệm/đối chứng A/B để đo hiệu quả biên ròng sau chi phí ưu đãi.

## 4. Giải cứu Hàng Cận hạn FEFO & Quản trị Vốn lưu động (Kho / CFO)

- **Tín hiệu kích hoạt:** Cảnh báo lô tồn kho sắp hết hạn (`≤ 14 ngày`) vượt quá sức tiêu thụ tự nhiên tại chi nhánh sở hữu, hoặc áp lực thanh khoản trên kế hoạch tiền `13 tuần`.
- **Phân tích trên V5:**
  - *Cứu hàng cận hạn:* So sánh giá trị thu hồi ròng giữa phương án **điều chuyển xe bảo ôn** sang chi nhánh đang thiếu kệ (đã trừ chi phí vận chuyển `180.000 VND/chuyến`) với phương án **giảm giá xả tồn tại chỗ**; chỉ khuyến nghị điều chuyển khi chênh lệch thu hồi ròng dương.
  - *Thanh khoản & Vốn lưu động:* Theo dõi **`CCC = DIO + DSO − DPO`** trên cửa sổ 90 ngày hoàn chỉnh, tách tiền sẵn dùng (`CASH + BANK`) khỏi tiền chờ đối soát (`CLEARING`), kiểm tra tuổi nợ phải thu AR và đáy thanh khoản trên 3 kịch bản tiền `13 tuần`.
- **Đề xuất & Giới hạn:** Đề xuất tuần rủi ro thanh khoản và thứ tự ưu tiên thanh toán/thu hồi công nợ cho CFO; không tự động thực thi lệnh vay hoặc hoãn thanh toán.

## 5. Quy trình Chuẩn Trình diễn & Nghiệm thu Quyết định

1. **Mở Bản tin Vận hành V2** trên [Cockpit](http://127.0.0.1:8765) để xác định điểm nóng ưu tiên theo đúng vai trò đang chọn và kiểm tra mốc `as_of`.
2. **Hỏi sâu trên Trợ lý `/chat`** (dùng nút *Hỏi tiếp từ thẻ cảnh báo* hoặc lọc chi nhánh thông minh trên 24 công cụ tất định; với câu hỏi mở tự do, xác nhận kế hoạch SQL theo `plan_id`).
3. **Thử nghiệm *What-If Simulator*** (`0 → +10` ngày trễ hạn, biến động cầu/giá vốn) để kiểm tra độ nhạy dưới trần hạn dùng FEFO `≤ 65%`.
4. **Ký duyệt 2 bước trên Cockpit:** Rà soát danh sách chứng từ đại diện, nhập ghi chú chỉ đạo và bấm phê duyệt; đối chiếu trạng thái `Idempotent`, `superseded` và dấu vết lưu giữ trong **Sổ Nhật ký Quyết định**.
5. **Báo cáo kèm giới hạn:** Luôn đính kèm nhãn dữ liệu mô phỏng, phạm vi ẩn danh PII và giới hạn ngoại suy phi nhân quả.
