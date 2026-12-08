# Dữ liệu và mốc báo cáo

## Dữ liệu mô phỏng

Retail Observatory đọc cơ sở dữ liệu `twin` (dataset V4) mô phỏng doanh nghiệp bán lẻ thực phẩm và đồ uống đóng gói. Giao dịch, khách hàng, sản phẩm, cửa hàng, nhà cung cấp, giá và hành vi đều là dữ liệu tổng hợp. Không trình bày số liệu như kết quả của doanh nghiệp thật hoặc hồ sơ của người thật.

Dataset V4 mô phỏng nhiều cửa hàng, SKU, kênh POS/ONLINE/B2B, hoàn trả, tồn kho theo lô, nhà cung cấp, thu/chi và quyết định vận hành. Các tham số mô phỏng là giả định thí nghiệm; chúng chưa được hiệu chỉnh để đại diện cho thị trường thật.

## Checkpoint và múi giờ

Checkpoint là thời điểm dữ liệu đã được bộ sinh ghi nhận và commit. Báo cáo SQL, dashboard và dự báo có thể có mốc riêng; hãy đọc `Mốc dữ liệu` của chính câu trả lời, không lấy đồng hồ máy tính thay cho checkpoint.

Ngày và kỳ báo cáo dùng thời gian Việt Nam (Asia/Ho_Chi_Minh). Từ “hôm qua”, “tháng trước” hoặc “năm nay” được giải theo checkpoint mà truy vấn dùng. Nếu yêu cầu kỳ sau checkpoint, chatbot không được giả làm số liệu thực tế; hãy dùng công cụ dự báo khi phù hợp.

## Snapshot và độ mới

Dashboard tổng hợp một snapshot nhất quán theo checkpoint. Khi đang làm mới, trang có thể tiếp tục hiển thị snapshot thành công gần nhất; snapshot cũ không có nghĩa là dữ liệu mới nhất. Kiểm tra trạng thái làm mới và mốc `as_of` trước khi sử dụng.

Nếu lượt làm mới lỗi, dashboard giữ snapshot thành công gần nhất và hiển thị trạng thái lỗi. Không ghép các báo cáo từ hai checkpoint khác nhau. Sau khi checkpoint đổi, cần chờ snapshot mới hoàn tất trước khi so sánh các bảng trên dashboard.

## Nguồn báo cáo

Doanh thu, giá vốn, lợi nhuận gộp, theo cửa hàng/kênh/sản phẩm dựa trên read model bán lẻ hoặc nguồn sổ tương ứng. Báo cáo lãi/lỗ theo tháng dùng hoạt động tài khoản tổng hợp trong `dashboard_cache.daily_account_activity` khi phiên bản và watermark khớp checkpoint. Nếu read model chưa đồng bộ, chatbot báo thử lại thay vì dùng dữ liệu cũ.

Thanh khoản hiện tại được đối chiếu từ số dư kế toán đã ghi nhận. Thanh khoản là số dư tại checkpoint, không phải số dư lịch sử theo ngày. Dòng tiền, khoản chờ đối soát và nghĩa vụ đã biết là các khái niệm riêng; xem [từ điển chỉ tiêu](02_TU_DIEN_CHI_TIEU.md).

## Nguyên tắc so sánh

Khi so sánh doanh thu, dùng cùng định nghĩa doanh thu thuần, cùng độ dài kỳ, cùng bộ lọc và cùng checkpoint nếu có thể. Trả hàng được ghi nhận theo ngày trả; thay đổi doanh thu không tự xác định nguyên nhân như giá, khuyến mãi, mùa vụ hoặc đối thủ.

Khi kết quả bất thường hoặc thiếu dữ liệu, xác minh kỳ, cửa hàng/kênh, số dòng, trả hàng và checkpoint trước khi kết luận. Dữ liệu mô phỏng không thay thế sổ kế toán chính thức, đối soát độc lập hoặc xác nhận của người phụ trách.

## Giới hạn sử dụng

Các kết quả phục vụ phân tích và trình diễn hệ thống mô phỏng. Không dùng làm báo cáo thuế, báo cáo tài chính pháp định, quyết định cho vay, thanh toán, điều chỉnh giá hoặc đánh giá nhân sự thật. Tài liệu dự án không khẳng định tuân thủ đầy đủ VAS, IFRS hoặc quy định thuế Việt Nam.
