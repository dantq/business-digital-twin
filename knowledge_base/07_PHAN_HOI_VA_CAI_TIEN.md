# Phản hồi và cải tiến có kiểm soát

## Gửi phản hồi

Sau câu trả lời, người dùng có thể chọn “Hữu ích” hoặc “Cần cải thiện” và gửi ghi chú tùy chọn tối đa 500 ký tự. Chỉ khi người dùng chủ động gửi, hệ thống mới lưu đánh giá và ghi chú cục bộ trong `.venv/chat_feedback.sqlite3`. Không lưu câu hỏi, câu trả lời, mã phiên, địa chỉ IP hoặc thông tin trình duyệt. Không gửi phản hồi ra dịch vụ AI bên ngoài.

Các mục quá 90 ngày được dọn khi có phản hồi mới, khi mở danh sách rà soát hoặc khi đánh dấu đã rà soát. Không nhập tên khách hàng, thông tin cá nhân, mật khẩu, khóa API, toàn bộ câu hỏi/câu trả lời hoặc nội dung nhạy cảm vào ghi chú.

## Rà soát và cải tiến

Phản hồi chỉ là tín hiệu để con người xem xét, không phải nhãn đúng/sai đã được xác minh. Xem các mục đang chờ rà soát bằng lệnh:

```powershell
.\.venv\Scripts\python.exe scripts\review_chat_feedback.py
```

Sau khi xem xét một mục, người quản trị có thể đánh dấu đã rà soát bằng mã phản hồi:

```powershell
.\.venv\Scripts\python.exe scripts\review_chat_feedback.py --mark-reviewed <ID>
```

Đánh dấu đã rà soát không tự thay đổi câu trả lời. Nếu phản hồi cho thấy lỗi có thể tái hiện, hãy xác minh bằng nguồn dữ liệu, bổ sung một kiểm thử hồi quy, rồi mới sửa logic hoặc cập nhật tài liệu đã được xác thực. Chạy các kiểm thử liên quan trước khi phát hành.

## Giới hạn hiện tại

Đây là vòng cải tiến có người duyệt, không phải tự huấn luyện mô hình. Chatbot không tự học trọng số, không tự sửa mã, không tự thêm tài liệu và không thay đổi chính sách theo lượt đánh giá. Muốn thay đổi hành vi cần người quản trị xác minh, cập nhật có kiểm soát và kiểm thử.
