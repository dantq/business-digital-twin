# Câu hỏi Phản biện Dự kiến và Đáp án Chuẩn Khoa học (Phiên bản V5)

## 1. Dữ liệu, Phạm vi và Chống Đánh giá Khép kín

- **Dữ liệu doanh nghiệp V4 có phải của doanh nghiệp thật không? Làm sao tránh "tự sinh dữ liệu rồi tự khen mô hình"?**
  Dữ liệu vận hành chuỗi 10 cửa hàng (`twin`) là dữ liệu mô phỏng nội bộ tuân thủ nghiêm ngặt chuẩn kế toán kép (`sum(balance) = 0`, 66 bảng gốc + 19 view = 85 đối tượng trên 12 schema, gồm cả bảng tổng hợp lũy tiến). Để loại bỏ hoàn toàn hiện tượng đánh giá khép kín (*circular validation*), toàn bộ động cơ dự báo và định lượng bất định V5 được kiểm chứng độc lập trên **3 bộ dữ liệu thực tế công khai bên ngoài**: **FreshRetailNet-50K** (bán lẻ tươi sống có nhãn hết hàng, giảm WAPE từ `20,85%–31,74%` xuống `10,51%` toàn kỳ và `7,60%` ngày còn hàng), **UCI Online Retail II** (bán sỉ B2B nhiễu cao) và chuỗi tháng chuẩn **Prophet** (`WAPE = 4,72%`, bao phủ ACI `91,67%`).

- **Mốc 60 ngày chưa mua lại có đồng nghĩa khách hàng đã rời bỏ (churn) không?**
  Không. Mốc 60 ngày chỉ là quy tắc phân nhóm mô tả. Để định lượng xác suất rời bỏ thực sự trên nền tảng kinh tế lượng không hợp đồng (*non-contractual*), hệ thống ước lượng hợp lý cực đại (MLE có phạt $L_2$) mô hình **BG/NBD + Gamma–Gamma**, đạt tương quan Pearson `r = 0,9035` trên `19.999` khách hàng (183 ngày holdout) và tách riêng nhóm **VIP Nóng (ngưng mua 25–90 ngày)** để CSKH can thiệp kịp thời trước khi khách nguội hẳn.

## 2. Mô hình Dự báo, Bất định Conformal và Tối ưu Tồn kho

- **Tại sao mô hình thống kê có giảm dần xu hướng / lai Panel lại thắng Random Forest, XGBoost và LSTM/GRU?**
  Trên chuỗi bán lẻ có mùa vụ tuần mạnh và kiểm duyệt phải do hết hàng (*stockout censoring*), cây quyết định hoặc mạng hồi quy sâu huấn luyện rời rạc từng chuỗi dễ quá khớp nhiễu ngắn hạn và học nhầm các ngày hết hàng (`y = 0`) thành cầu thấp. Mô hình `hybrid_panel_auto_ets` kết hợp chia sẻ thông tin chéo đa SKU, khử kiểm duyệt hết hàng và làm trơn xu hướng giảm dần $\sum_{k=1}^h \phi^k$.

- **Khoảng dự báo 90% được đảm bảo bằng cách nào khi phân phối sai số lệch và biến động theo thời gian?**
  Hệ thống không giả định phân phối chuẩn mà kết hợp **Split-Conformal hữu hạn mẫu** bậc $\lceil(n+1)(1-\alpha)\rceil / n$ (ép đơn điệu không giảm theo tuần chân trời cho cả dải đối xứng và bất đối xứng) với **Adaptive Conformal Inference (ACI)** của Gibbs & Candès (2021) tự động điều chỉnh $\alpha_{t+1} = \alpha_t + \gamma(\alpha - \text{err}_t)$ khi có dịch chuyển phân phối, kèm bảng giám sát **MLOps SLA** trực tiếp trên giao diện.

- **Tại sao Newsvendor có trần hạn dùng FEFO vượt cả Heuristic 21 ngày lẫn Offline DQN?**
  Với hàng tươi sống xuất theo FEFO, đặt hàng vượt quá sức bán trong vòng đời sẽ biến thành chi phí hủy 100%. Hệ thống tích hợp phân vị tới hạn $q^* = c_u / (c_u + c_o)$, cộng phương sai thời gian giao trễ của nhà cung cấp $\sigma_{L+R} = \sqrt{(L_{\text{eff}}+R)\sigma_d^2 + \mu_d^2\sigma_L^2}$ và chặn trần bảo toàn hạn dùng $\le 65\%$ vòng đời; qua **100 kịch bản ghép cặp độc lập**, chính sách tăng giá trị ròng `+4,59 triệu VND/kịch bản` (kiểm định Wilcoxon hiệu chỉnh Holm `p = 0,0075`) và giảm `88,6%–99,3%` lượng hàng hết hạn.

## 3. Kế toán Quản trị, Vốn lưu động và Chốt quyết định Khép kín

- **Vì sao Chu kỳ chuyển đổi tiền mặt `CCC = -6,5 ngày` lại được đánh giá tích cực (màu xanh) dù mang dấu âm?**
  Theo quản trị tài chính bán lẻ chuẩn (`CCC = DIO + DSO − DPO = 12,5 + 1,2 − 20,2 = -6,5 ngày`), `CCC < 0` có nghĩa doanh nghiệp thu tiền bán hàng trước thời điểm đến hạn thanh toán cho nhà cung cấp `6,5 ngày`, tạo ra nguồn vốn lưu động tự tài trợ không lãi vay khoảng `5,72 tỷ VND`.

- **Làm sao tránh việc bấm duyệt nhiều lần trên Dashboard làm nhân đôi ngân sách hoặc cộng lẫn lộn chi phí với doanh thu?**
  Sổ kiểm toán quyết định khép kín (`decisions.py`) áp dụng khóa **Idempotent** theo `(mốc dữ liệu, loại quyết định, phạm vi)`, hộp thoại **Xác nhận 2 bước**, tự động gộp lệnh `PO Khẩn cấp` vào gói `PO 10 NCC` (`superseded`) để không đếm trùng ngân sách, và tách bạch rõ hai nhóm: **Chi ngân sách mua hàng (PO)** với **Giá trị vốn & doanh thu bảo vệ**.

## 4. Trợ lý AI Lai, An toàn Bảo mật và Giới hạn Thực tế

- **Làm sao đảm bảo Chatbot không bị ảo giác số liệu (hallucination) và không bị tấn công SQL Injection?**
  Hệ thống định tuyến `24` nhóm câu hỏi điều hành cốt lõi vào **24 công cụ tất định trên snapshot** (miễn nhiễm 100% ảo giác, phản hồi `< 5 ms`), còn câu hỏi mở bắt buộc đi qua **5 lớp phòng thủ**: Origin CSRF + Security Headers, tiền lọc từ vựng (`< 22 ms`), phân tích cây cú pháp trừu tượng **AST `sqlglot`** chỉ cho phép 1 câu `SELECT` trên allowlist bảng/cột, xác nhận 2 bước bằng `plan_id`, và thực thi trên role PostgreSQL chỉ đọc có `statement_timeout`. Kết quả đạt `1.500/1.500` ca stress-test và chặn `24/24` mẫu né tránh SQLi.

- **Giới hạn hiện tại khi đưa lên môi trường sản xuất thực tế là gì?**
  (1) Dữ liệu nội bộ là mô phỏng chuẩn kế toán, cần kết nối luồng POS/ERP thật để hiệu chuẩn lại tham số; (2) Trên dữ liệu sỉ B2B cực thưa như UCI Online Retail II, tối ưu $L_1$ giảm mạnh WAPE nhưng tạo độ lệch dương nếu thiếu biến đặc trưng hợp đồng B2B; (3) Cần bổ sung tầng xác thực định danh tập trung (OAuth2/OIDC + RBAC phía máy chủ) và hạ tầng replica/container trước khi mở ra môi trường Internet nhiều người dùng.
