# Dự báo và phát hiện bất thường

## Dự báo doanh thu và lượng bán

Dashboard có snapshot dự báo doanh thu thuần và lượng bán tối đa 28 ngày. Chatbot lấy số dự báo đã có trong snapshot; chatbot không huấn luyện lại mô hình khi nhận câu hỏi. Dự báo là ngoại suy/ước lượng theo lịch sử mô phỏng, không phải cam kết doanh số hoặc mục tiêu đã được phê duyệt.

Doanh thu dự báo không gồm VAT và phản ánh trả hàng trong chuỗi lịch sử. Lượng bán dự báo mô tả lượng giao/ghi nhận; không phải nhu cầu tiềm ẩn khi hết hàng. Dải dự báo 90% được hiệu chuẩn hữu hạn mẫu theo Split-Conformal (gồm cả dải đối xứng và bất đối xứng ép đơn điệu không giảm theo tuần chân trời) kèm theo dõi độ bao phủ thích nghi trực tuyến Gibbs–Candès ACI trên tập holdout; tuy nhiên đây vẫn là kết quả thực nghiệm trên dữ liệu lịch sử, không phải bảo đảm chắc chắn cho tương lai.

## Chân trời và dữ liệu hoàn chỉnh

Dự báo doanh thu và lượng bán hỗ trợ tối đa 28 ngày. Dữ liệu lịch sử chỉ dùng ngày hoàn chỉnh trước checkpoint. Nếu yêu cầu vượt chân trời có sẵn hoặc snapshot chưa sẵn sàng, chatbot phải báo giới hạn thay vì kéo dài hoặc tự tạo số.

Dashboard chọn baseline thống kê theo MAE validation trên các cửa sổ thời gian; baseline đơn giản có thể được giữ nếu tốt hơn mô hình phức tạp. Báo cáo học máy Random Forest, XGBoost và LSTM là phần đánh giá riêng; không đồng nghĩa chatbot chạy các mô hình đó cho từng câu hỏi.

## Kế hoạch dòng tiền

Hướng dẫn dự báo dòng tiền: kế hoạch dòng tiền hỗ trợ tối đa 13 tuần và hiển thị ba kịch bản riêng. “Theo nghĩa vụ” chỉ tính các khoản phải thu/phải trả đã ghi nhận trên sổ; “theo xu hướng” ngoại suy thu và chi lịch sử; “căng thẳng” giả định kinh doanh tiếp diễn nhưng thu giảm 30%, chi tăng 15% và chi mỗi tuần tối thiểu bằng nghĩa vụ phải trả đến hạn. Không cộng ba số dư kịch bản với nhau và không gọi chúng là dự báo số dư đã được kiểm định.

Kế hoạch bắt đầu từ sau checkpoint để không tính lặp giao dịch của ngày đang chạy. Thu/chi dự báo không đồng nghĩa số dư tiền đã được dự báo chính xác. So sánh riêng sai số thu/chi và sai số số dư.

## Gợi ý bổ sung hàng

Gợi ý nhập hàng áp dụng công thức vận trù học Newsvendor cho hàng khả hoại có kiểm soát trần hạn dùng FEFO (không vượt quá 65% vòng đời sản phẩm), kết hợp phương sai thời gian giao trễ lịch sử của nhà cung cấp, khấu trừ lượng tồn sắp hết hạn không kịp bán và làm tròn theo quy cách kiện (`purchase_multiple`); khi thiếu tham số giá/độ lệch chuẩn hệ thống dùng ngưỡng an toàn 21 ngày. Đây vẫn là danh sách đề xuất để rà soát và ký duyệt 2 bước trên Cockpit, không tự động phát hành đơn mua ra bên ngoài.

Trước khi hành động, người phụ trách cần kiểm tra tồn thực, hàng đang giữ/đặt, lô và hạn sử dụng, lượng bán gần đây, ngân sách và điều kiện nhà cung cấp. Chatbot không tự phát hành đơn mua hoặc thay đổi tồn kho.

## Phát hiện bất thường

Công cụ mặc định kiểm tra 14 ngày hoàn chỉnh gần nhất; một câu hỏi có thể yêu cầu tối đa 28 ngày. Mỗi ngày được so với trung vị của tối đa 8 tuần trước cùng thứ. Cần ít nhất 4 ngày so sánh; ngưỡng robust kết hợp độ lệch chuẩn kháng nhiễu `3 × 1,4826 × MAD` (tối thiểu 20% mức nền) và kiểm soát tỷ lệ khám phá sai đa giả thuyết Benjamini–Hochberg (`BH-FDR`, `q = 0,05`).

Một điểm vượt ngưỡng là tín hiệu để xác minh dữ liệu và hoạt động, không phải bằng chứng nguyên nhân hay gian lận. “Không phát hiện bất thường” không chứng minh hoạt động bình thường; phương pháp có thể bỏ sót vấn đề và phụ thuộc lịch sử so sánh.

## Chỉ tiêu chưa hỗ trợ

Không suy ra dự báo lợi nhuận, giá vốn, thuế, nhân sự hoặc công nợ nếu snapshot không có mô hình cho chỉ tiêu đó. Không dùng kết quả dự báo doanh thu thay cho dự báo lợi nhuận. Nếu yêu cầu vượt giới hạn, giải thích rõ chỉ tiêu/chân trời được hỗ trợ.
