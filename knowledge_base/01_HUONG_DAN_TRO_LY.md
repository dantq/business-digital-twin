# Hướng dẫn sử dụng Trợ lý dữ liệu

## Mở trợ lý

Mở chatbot tại `http://127.0.0.1:8765/chat` hoặc dùng mục Trợ lý hỏi dữ liệu trên dashboard. Dữ liệu trong ứng dụng là dữ liệu bán lẻ mô phỏng. Luôn đọc mốc dữ liệu hiển thị cùng câu trả lời; mốc đó quan trọng hơn thời điểm bạn gửi câu hỏi.

## Bản tin hỗ trợ vận hành

Khi mở trang chat hoặc tab Tổng quan, hệ thống tải Bản tin Vận hành từ snapshot gần nhất gồm 7 đầu mục: gợi ý bổ sung tồn kho theo mô hình Newsvendor có trần hạn dùng FEFO (khấu trừ lượng tồn sắp hết hạn không kịp bán và tính độ phủ hiệu dụng gồm hàng đang về), diễn biến doanh thu & lãi gộp 7 ngày hoàn chỉnh gần nhất, khách lâu chưa quay lại kèm cảnh báo VIP Nóng theo BG/NBD, đáy tiền mặt kịch bản căng thẳng & chu kỳ tiền mặt CCC, hàng cận hạn sử dụng, công nợ & giao trễ nhà cung cấp, và bất thường doanh thu BH-FDR 14 ngày. Các nút bên dưới bản tin điền câu hỏi để xem phân tích chi tiết trong chat.

Đây là tín hiệu rà soát trên dữ liệu mô phỏng, không xác định nguyên nhân doanh thu giảm, không dự báo khách rời bỏ và không tự tạo đơn mua hay thực hiện giao dịch. Kiểm tra mốc checkpoint, giả định và kết quả chi tiết trước khi ra quyết định. Nếu chưa có snapshot, dùng nút tải lại hoặc làm mới dữ liệu từ dashboard.

## Viết câu hỏi rõ ràng

Nêu đủ chỉ tiêu, khoảng thời gian và chiều phân tích. Một câu hỏi tốt có dạng: “Doanh thu thuần tháng 10 năm 2026 theo cửa hàng.” Nếu cần lọc cửa hàng, kênh, sản phẩm hoặc trạng thái, ghi bộ lọc cụ thể. Không trộn nhiều chỉ tiêu hoặc nhiều kỳ nếu chưa rõ cách so sánh.

Thời gian tương đối như “tháng trước” được tính theo checkpoint của dữ liệu, không theo đồng hồ của máy người dùng. Nếu câu hỏi nhắc tới một kỳ tùy chỉnh chưa hỗ trợ sẵn, ghi rõ khoảng ngày bắt đầu và kết thúc (ví dụ từ 2026-07-01 đến 2026-09-30) để được làm rõ.

## Xem và xác nhận kế hoạch SQL

Với câu hỏi cần truy vấn SQL, chatbot chuẩn bị kế hoạch trước. Kiểm tra chỉ tiêu, thời gian, nhóm, bộ lọc, SQL và phạm vi trước khi xác nhận. Chỉ sau xác nhận, SQL chỉ đọc mới chạy; câu trả lời kèm bảng kết quả, mốc dữ liệu và SQL đã thực thi. Không xác nhận nếu kế hoạch bỏ sót bộ lọc hoặc trả lời khác ý định.

SQL chatbot không cho phép ghi hoặc sửa dữ liệu. Yêu cầu xóa, cập nhật, chèn dữ liệu, thực hiện thanh toán hay tạo đơn mua sẽ bị từ chối; chatbot không phải công cụ thực hiện giao dịch.

## Hỏi tiếp trong phiên

Trong phiên SQL, có thể hỏi nối tiếp như “Còn tháng trước thì sao?” hoặc “Chia theo kênh thì sao?”. Trợ lý giữ một số lượt gần nhất trong bộ nhớ tạm để giải nghĩa kỳ và chiều phân tích. Hãy xem lại kế hoạch sau khi hỏi tiếp; nếu ý nghĩa chưa rõ, nêu lại đầy đủ chỉ tiêu và thời gian.

Phiên mới xóa ngữ cảnh hỏi tiếp. Trợ lý cũng lưu ngữ cảnh cho các công cụ dự báo, đặt hàng bổ sung và cứu cận hạn trong cùng phiên (ví dụ hỏi “Dự báo doanh thu 7 ngày tới” rồi hỏi tiếp “Thế còn sản lượng bán?”, hoặc “Đề xuất nhập hàng” rồi “Chỉ lấy riêng cửa hàng 1 thôi”). Khi đổi hẳn sang chủ đề mới độc lập (như “Top 5 khách hàng mua nhiều nhất năm 2026”), trợ lý tự động nhận diện câu hỏi độc lập mà không bị kẹt bộ lọc cũ. Lịch sử hội thoại không phải hồ sơ lưu trữ bền vững.

## Dùng dự báo, bất thường và tài liệu

“Dự báo doanh thu 7 ngày tới” dùng snapshot dự báo sẵn có, không huấn luyện mô hình mới khi nhận câu hỏi. Dự báo dòng tiền hỗ trợ tối đa 13 tuần. Gợi ý nhập hàng chỉ là ước tính để con người rà soát, không phải đơn mua đã phê duyệt.

“Có bất thường doanh thu 14 ngày gần đây không?” yêu cầu công cụ so sánh với baseline cùng thứ trong lịch sử. Kết quả là tín hiệu thống kê, không phải chẩn đoán nguyên nhân. “Tìm quy trình hoàn tiền trong tài liệu” tìm trong các tệp `.md` và `.txt` ở `knowledge_base/`; câu trả lời trích nguyên văn đoạn phù hợp. Nếu không có bằng chứng, chatbot phải báo không tìm thấy thay vì tự bịa quy trình.

## Kiểm tra câu trả lời

Đối chiếu mốc dữ liệu, chỉ tiêu, kỳ, nhóm và số dòng trong bảng. Với báo cáo SQL, mở phần SQL để kiểm tra bộ lọc và phép nhóm. Với dự báo, đọc giả định và đơn vị. Với tài liệu, mở trích dẫn để xác nhận nội dung và mục nguồn.

Chatbot hoạt động cục bộ theo cấu hình dự án và không cần gửi câu hỏi đến API AI bên ngoài. Không nhập mật khẩu, khóa API, thông tin đăng nhập hoặc dữ liệu cá nhân thật vào câu hỏi.
