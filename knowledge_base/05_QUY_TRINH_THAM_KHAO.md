# Quy trình phân tích tham khảo

**Lưu ý:** Đây là hướng dẫn phân tích trên ứng dụng mô phỏng, không phải quy chế vận hành đã được doanh nghiệp phê duyệt. Mọi hành động mua, bán, thanh toán, tuyển dụng hoặc liên hệ khách hàng cần người có thẩm quyền quyết định ngoài chatbot.

## Rà soát doanh thu giảm

Quy trình phân tích doanh thu giảm giúp xác định kỳ và nhóm có biến động, nhưng không tự kết luận nguyên nhân.

1. Ghi lại checkpoint và chọn hai kỳ có cùng độ dài.
2. So sánh doanh thu thuần; sau đó tách theo cửa hàng, kênh hoặc sản phẩm.
3. Kiểm tra trả hàng theo ngày ghi nhận và đối chiếu lượng bán/số đơn để phân biệt biến động giá trị với biến động lượng.
4. Mở SQL và xác nhận bộ lọc, nhóm, ngày bắt đầu/kết thúc.
5. Mô tả nguyên nhân chỉ khi có dữ liệu hỗ trợ. Không tự quy kết cho khuyến mãi, giá, đối thủ hoặc mùa vụ.

## Rà soát nguy cơ thiếu hàng

1. Kiểm tra số lượng tồn, lượng giữ, tồn khả dụng và hàng đang đặt.
2. Xem tốc độ bán 28 ngày, dự báo lượng bán, số đơn mất và thời gian cung ứng nếu báo cáo có.
3. Kiểm tra lô/hạn sử dụng; hàng đang đặt chưa phải tồn khả dụng.
4. Xem gợi ý bổ sung như một danh sách cần rà soát, không phải quyết định mua.
5. Đánh giá đồng thời mức phục vụ, đơn mất, lợi nhuận và vốn tồn; không tối ưu một chỉ tiêu đơn lẻ.

## Rà soát thanh khoản và nghĩa vụ

1. Đọc mốc thanh khoản hiện tại; tiền sẵn dùng là CASH + BANK.
2. Tách CLEARING (tiền chờ đối soát), dư nợ và khoản phải thu/phải trả.
3. Xem nghĩa vụ đã biết và ba kịch bản dòng tiền riêng biệt.
4. Xác minh khoản phải thu, hạn đến hạn và dữ liệu thực tế trước khi đề xuất thu/chi.
5. Không xem dự báo là chỉ dẫn vay, hoãn trả hoặc chuyển tiền tự động.

## Rà soát khách hàng ít quay lại

1. Lọc khách có định danh; loại mã khách vãng lai `0`.
2. Đọc lần mua gần nhất, số hóa đơn và giá trị sau trả hàng cùng checkpoint.
3. Xem ngưỡng 60 ngày như quy tắc sàng lọc, không phải kết luận khách đã rời bỏ.
4. Nếu đề xuất chiến dịch, đánh giá quyền sử dụng dữ liệu và đo lường thử nghiệm/đối chứng trước khi liên hệ.
5. Không dùng dữ liệu mô phỏng để nhắm mục tiêu khách hàng thật.

## Rà soát lãi/lỗ tháng

1. Hỏi báo cáo lãi/lỗ theo tháng và kiểm tra checkpoint.
2. Phân biệt doanh thu thuần, giá vốn, chi phí hoạt động và lợi nhuận trước thuế.
3. Đối chiếu sổ hoặc báo cáo kế toán chính thức trước khi dùng cho chốt sổ.
4. Chatbot hỗ trợ lãi/lỗ theo tháng toàn chuỗi và lãi/lỗ theo cửa hàng (tách bạch Store EBITDA và EBT); không tự suy diễn phân bổ lợi nhuận trước thuế theo từng kênh hoặc từng ngày đơn lẻ.
5. Không gọi kết quả mô phỏng là báo cáo tài chính pháp định.
