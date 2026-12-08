# Từ điển chỉ tiêu bán lẻ

## Doanh thu thuần và VAT

Doanh thu thuần trong dashboard và chatbot là doanh thu không gồm VAT, sau khi ghi nhận trả hàng theo ngày trả. Doanh thu bán hàng và trả hàng không được hiểu là doanh số niêm yết trước trả hàng. Yêu cầu doanh thu gồm VAT hiện chưa được hỗ trợ; chatbot phải từ chối thay vì tự suy ra thuế.

## Trả hàng

Giá trị trả hàng được ghi giảm doanh thu vào ngày phát sinh trả hàng, không chuyển ngược về ngày bán ban đầu. Vì vậy doanh thu theo ngày/tháng là doanh thu thuần tại kỳ ghi nhận, bao gồm các khoản trả hàng ghi nhận trong kỳ. Khi so sánh kỳ, cần nêu rõ kỳ và chiều phân tích.

## Giá vốn và lợi nhuận gộp

Giá vốn hàng bán (COGS) là chi phí hàng hóa tương ứng với lượng đã bán, lấy từ báo cáo/sổ hiện hành. Khi trả hàng, phần giá vốn liên quan được đảo theo ghi nhận kế toán. Lợi nhuận gộp = doanh thu thuần − giá vốn. Lợi nhuận gộp chưa trừ chi phí vận hành, chi phí chung, phí, lãi hoặc các khoản khác.

## Chi phí và lợi nhuận trước thuế

Chi phí hoạt động được tổng hợp từ các khoản chi phí trong sổ, tách khỏi giá vốn khi báo cáo kết quả kinh doanh. Lợi nhuận trước thuế trong báo cáo tháng được tính từ các tài khoản doanh thu và chi phí đã ghi nhận. Chỉ tiêu này không đồng nghĩa với lợi nhuận gộp hoặc số dư tiền mặt.

Chatbot và dashboard hỗ trợ báo cáo lãi/lỗ theo tháng toàn công ty cũng như báo cáo Lãi/Lỗ ròng theo từng cửa hàng (tách bạch Store EBITDA trước khấu hao tài sản cố định dùng chấm KPI Cửa hàng trưởng và Lợi nhuận trước thuế EBT sau khấu hao khớp sổ cái). Hiện chưa hỗ trợ phân bổ lợi nhuận trước thuế theo từng kênh bán hoặc từng ngày đơn lẻ.

## Vốn lưu động và Chu kỳ chuyển đổi tiền mặt (CCC)

Chu kỳ chuyển đổi tiền mặt được tính theo công thức chuẩn CFO trên tốc độ doanh thu/giá vốn 90 ngày hoàn chỉnh gần nhất: `CCC = DIO + DSO − DPO`, trong đó `DIO` là số ngày tồn kho bình quân, `DSO` là số ngày thu tiền phải thu và `DPO` là số ngày trả chậm nhà cung cấp. Khi `CCC < 0`, chuỗi bán lẻ thu tiền bán hàng nhanh hơn kỳ hạn thanh toán cho nhà cung cấp (tự tài trợ vốn lưu động thương mại). Vốn lưu động ròng `NWC = Tồn kho + Phải thu − Phải trả NCC`.

## Giá trị vòng đời khách hàng (BG/NBD & Gamma–Gamma) và Giỏ hàng (Market Basket)

Xác suất còn mua `P(alive)`, số đơn lặp lại dự kiến 90 ngày và `CLV 90 ngày` được ước lượng bằng mô hình xác suất BG/NBD kết hợp Gamma–Gamma trên tệp khách định danh (loại mã vãng lai `0`). Phân tích cặp sản phẩm mua kèm (Market Basket) tính `Support`, `Confidence`, `Lift` trên 6.000 hóa đơn gần nhất kèm kiểm định độc lập Siêu bội 2×2 và hiệu chỉnh đa giả thuyết BH-FDR (`q < 5%`).

## Đơn hàng và số lượng bán

Số đơn là số đơn phát sinh, không phải số dòng sản phẩm. Mặc định báo cáo số đơn đếm các đơn đã ghi nhận theo thời điểm phát sinh; không tự lọc trạng thái hoàn tất nếu câu hỏi không yêu cầu. Số đơn ở các nhóm sản phẩm có thể trùng lặp và không được cộng thành số đơn duy nhất toàn chuỗi.

Lượng bán là số lượng hàng đã giao/ghi nhận theo mô hình. Lượng bán không phải nhu cầu tiềm ẩn; đơn mất do thiếu hàng được ghi riêng và có thể không xuất hiện trong lượng bán. Dự báo lượng bán cũng không khẳng định lượng nhu cầu mà cửa hàng đã không đáp ứng.

## Tồn kho khả dụng và hàng đang đặt

Tồn kho khả dụng (tồn khả dụng) = số lượng tồn − số lượng đã giữ. Hàng đang đặt là lượng chưa nhận, không phải hàng khả dụng hiện tại. Khi đánh giá thiếu hàng hoặc đề xuất nhập, cần xem tồn khả dụng, lượng giữ, hàng đang đặt, tốc độ bán và lô/hạn sử dụng; không cộng hàng đang đặt vào tồn thực có.

Số lượng trên chứng từ kho dùng đơn vị bán đóng gói. Hệ số `purchase_multiple` là số đơn vị bán trong một kiện mua; không suy ra số gói/chai trong mô tả sản phẩm thành một SKU khác.

## Tiền, thanh khoản và dòng tiền

Tiền sẵn dùng theo quy ước dashboard = tiền quỹ (CASH) + tiền ngân hàng (BANK). Tiền chờ đối soát (CLEARING) chưa phải tiền sử dụng ngay nên không cộng vào tiền sẵn dùng. Dư nợ vay được hiển thị riêng; số dư tiền không đồng nghĩa lợi nhuận.

Dòng tiền phân loại khoản thu/chi theo hoạt động và loại trừ luân chuyển tiền nội bộ khỏi chuỗi thu/chi dùng cho dự báo. Nghĩa vụ đã biết là các khoản đã ghi nhận nhưng chưa thanh toán; khoản dương là phải chi, khoản âm là dự kiến thu. Nghĩa vụ đã biết không phải ngân sách đầy đủ hoặc dự báo doanh số tương lai.

## Khách hàng và khách vãng lai

Giá trị mua ròng của khách hàng phản ánh giao dịch đã ghi nhận sau trả hàng. Mã khách hàng `0` là khách vãng lai không định danh, không đại diện cho một cá nhân. Không đưa mã 0 vào kết luận về hành vi của khách hàng định danh.

Số ngày từ giao dịch gần nhất và ngưỡng 60 ngày là quy tắc sàng lọc phân tích. Ngưỡng này không chứng minh khách hàng đã churn hoặc rời bỏ. Trạng thái rời bỏ của dữ liệu mô phỏng là trạng thái của mô hình, không phải kết luận kinh doanh ngoài hệ thống.

## Doanh thu theo nhân viên

Doanh thu nhân viên là số liệu phân bổ mô phỏng cho các đơn có gắn nhân viên. Đơn lịch sử không được tự gắn ngược nhân viên. Chỉ so sánh các đơn đã được phân công và đã trừ trả hàng theo ngày ghi nhận; không diễn giải doanh thu phân bổ là năng suất nhân viên thật.
