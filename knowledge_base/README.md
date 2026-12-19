  # Tài liệu kiến thức cho Trợ lý Retail Observatory

**Phiên bản:** 5.0  
**Ngày cập nhật:** 2026-12-07  
**Trạng thái:** Tài liệu hướng dẫn nội bộ dựa trên chức năng hiện có; không thay thế quy chế được doanh nghiệp phê duyệt.

## Mục đích và phạm vi

Bộ tài liệu này giúp chatbot giải thích chỉ tiêu, mốc dữ liệu, cách dùng báo cáo, dự báo và giới hạn phân tích của Retail Observatory. Nội dung được đối chiếu với mã nguồn và tài liệu dự án hiện hành. Dữ liệu trong hệ thống là mô phỏng; không mô tả kết quả của một doanh nghiệp thật.

## Danh mục

- [Hướng dẫn sử dụng trợ lý](01_HUONG_DAN_TRO_LY.md): hỏi dữ liệu, xác nhận SQL, hỏi tiếp và xử lý câu trả lời.
- [Từ điển chỉ tiêu](02_TU_DIEN_CHI_TIEU.md): doanh thu, trả hàng, giá vốn, lợi nhuận, đơn hàng, tồn kho, tiền và khách hàng.
- [Dữ liệu và mốc báo cáo](03_DU_LIEU_VA_MOC_BAO_CAO.md): nguồn, checkpoint, độ mới và giới hạn dữ liệu.
- [Dự báo và bất thường](04_DU_BAO_VA_BAT_THUONG.md): chân trời dự báo, giả định, kịch bản và baseline bất thường.
- [Quy trình tham khảo](05_QUY_TRINH_THAM_KHAO.md): các bước phân tích doanh thu, tồn kho, tiền và khách hàng; không tự động ra quyết định.
- [Câu hỏi thường gặp](06_CAU_HOI_THUONG_DUNG.md): mẫu câu hỏi, trường hợp cần làm rõ và cách xử lý lỗi thường gặp.
- [Phản hồi và cải tiến có kiểm soát](07_PHAN_HOI_VA_CAI_TIEN.md): cách góp ý, rà soát thủ công và giới hạn tự học.

## Nguồn đối chiếu

Nguồn vận hành và định nghĩa dashboard: [docs/ANALYTICS.md](../docs/ANALYTICS.md).  
Luồng chatbot, quyền truy cập và kiểm thử SQL: [EXPERIMENT-WEB-CHATBOT-1500-STRESS.json](../docs/EXPERIMENT-WEB-CHATBOT-1500-STRESS.json).  
Giả định mô phỏng và phạm vi doanh nghiệp V4: [docs/V4.md](../docs/V4.md).  
Tình huống ra quyết định và giới hạn nhân quả: [docs/DECISION-USE-CASES.md](../docs/DECISION-USE-CASES.md).

Nếu nội dung bộ tài liệu này khác với checkpoint, kết quả SQL đã xác nhận hoặc trạng thái hệ thống hiện hành, ưu tiên mốc dữ liệu và kết quả truy vấn hiện tại. Các bản snapshot cũ và ví dụ demo không được dùng thay cho dữ liệu hiện thời trên cơ sở dữ liệu `twin`.

## Quy tắc cập nhật

Khi cập nhật, chỉ ghi điều có thể kiểm tra trong mã hoặc nguồn dự án; phân biệt số liệu thực tế đã ghi nhận với dự báo, giả định và khuyến nghị. Không tự điền giá trị đang thay đổi như doanh thu mới nhất, checkpoint hoặc số dư. Ghi rõ ngày sửa và cập nhật liên kết trong mục lục.

Chatbot chỉ lập chỉ mục tệp `.md` và `.txt` trong `knowledge_base/`, trả các đoạn khớp nguyên văn và tên mục/tệp. Tên tiêu đề không tự được xem là bằng chứng; mỗi đoạn cần tự nêu chủ đề và kết luận để có thể truy xuất độc lập.
