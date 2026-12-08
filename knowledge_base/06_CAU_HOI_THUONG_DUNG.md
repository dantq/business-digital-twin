# Câu hỏi thường dùng và xử lý giới hạn

## Mẫu câu hỏi dữ liệu

- “Doanh thu thuần tháng 10 năm 2026 theo cửa hàng.”
- “Top 5 sản phẩm doanh thu thuần cao nhất tháng 10 năm 2026.”
- “Lợi nhuận gộp tháng 10 năm 2026 theo kênh.”
- “Số đơn phát sinh theo kênh tháng 10 năm 2026.”
- “Lãi lỗ năm 2026 theo tháng.”
- “So sánh doanh thu tháng này với cùng kỳ năm ngoái.”
- “So sánh doanh thu cửa hàng 1 và cửa hàng 2 tháng 10/2026.”
- “Giá trị đơn hàng trung bình (AOV) theo kênh năm 2026.”
- “Cửa hàng nào đang lỗ hoặc có Store EBITDA thấp nhất?”
- “Tồn kho khả dụng thấp nhất hiện tại.”
- “Tiền mặt và ngân hàng hiện tại là bao nhiêu?”

Với câu hỏi dữ liệu, nêu một chỉ tiêu, kỳ và cách phân nhóm. Xem lại kế hoạch SQL trước khi xác nhận. Nếu muốn lọc một cửa hàng cụ thể, nêu mã hoặc tên rõ ràng; nếu chatbot chưa nhận diện được, dùng câu hỏi “theo cửa hàng” hoặc cung cấp mã.

## Mẫu hỏi tiếp

Sau một truy vấn theo cửa hàng, có thể hỏi “Còn tháng trước thì sao?” hoặc “Chia theo kênh thì sao?”. Hỏi tiếp kế thừa phạm vi trước đó khi được nhận diện; kiểm tra lại kỳ và chiều trong kế hoạch mới. Nếu chuyển từ doanh thu sang lợi nhuận gộp, hãy nêu rõ chỉ tiêu mới.

## Mẫu dự báo và bất thường

- “Dự báo doanh thu 7 ngày tới.”
- “Dự báo lượng bán 14 ngày tới.”
- “Dự báo dòng tiền 13 tuần.”
- “Đề xuất nhập hàng tồn kho.”
- “Nếu nhà cung cấp giao trễ thêm 4 ngày thì cần tăng vốn nhập PO bao nhiêu?”
- “Có bất thường doanh thu 14 ngày gần đây không?”

Dự báo doanh thu/lượng bán hỗ trợ tối đa 28 ngày; kế hoạch tiền tối đa 13 tuần; kiểm tra bất thường tối đa 28 ngày. Khi vượt giới hạn, yêu cầu chatbot giải thích giới hạn; không yêu cầu tự kéo dài dự báo.

## Các câu hỏi phải làm rõ hoặc từ chối

Hệ thống đã nhận diện các kỳ tương đối như “hôm qua”, “tháng trước”, “quý này”, “quý trước”, “năm nay” tính theo checkpoint dữ liệu; tuy nhiên khi cần đối chiếu chính xác ngày tùy chỉnh, bạn luôn có thể ghi rõ “Doanh thu từ 2026-07-01 đến 2026-09-30” (bao gồm cả hai đầu mút).

Doanh thu gồm VAT chưa được hỗ trợ; chatbot không được dùng doanh thu thuần để thay thế chỉ tiêu gồm VAT. Lãi/lỗ ròng hỗ trợ theo tháng và theo cửa hàng (không phân bổ EBT theo kênh hoặc từng ngày). Dự báo lợi nhuận chưa có mô hình riêng. Yêu cầu xóa, sửa, chèn dữ liệu giao dịch trên PostgreSQL bị từ chối.

## Khi không tìm thấy tài liệu

Tra cứu tài liệu chỉ tìm trong các tệp `.md` và `.txt` thuộc `knowledge_base/`. Nếu câu trả lời nói không tìm thấy đoạn phù hợp, không có bằng chứng nội bộ cho câu hỏi đó. Bổ sung tài liệu có nguồn, ngày hiệu lực, người/đơn vị chịu trách nhiệm và nội dung được phê duyệt; sau đó thử lại bằng từ khóa cụ thể.

## Khi dữ liệu cũ hoặc chưa sẵn sàng

Đọc `Mốc dữ liệu` và trạng thái dashboard. Nếu snapshot đang làm mới, đợi lượt làm mới hoàn tất. Nếu có lỗi, hệ thống có thể giữ snapshot tốt gần nhất; dùng đúng mốc đó và không gọi là dữ liệu thời gian thực.

Nếu số liệu không khớp kỳ vọng, kiểm tra kỳ, múi giờ, trả hàng, trạng thái đơn và bộ lọc. So sánh SQL với bảng kết quả và checkpoint. Không tự sửa số liệu bằng cách thay đổi câu trả lời; báo lại mốc và truy vấn cần đối soát.
