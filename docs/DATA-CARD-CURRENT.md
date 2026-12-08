# Data Card — Cơ sở Dữ liệu Mô phỏng `twin`

**Mốc kiểm tra metadata tổng hợp:** `2026-12-01 23:14:16 +07:00`  
**Mốc kiểm toán toàn bộ bất biến (`63/63`):** `2026-12-02 22:39:08 +07:00`  
**Mốc đối soát tình huống chuyên sâu:** `2026-12-03 21:02:28 +07:00`  
**Phiên bản tập dữ liệu:** `4.0.0` (`twin`)  
**Trạng thái:** Tập dữ liệu mô phỏng nội bộ chuẩn kế toán kép; không phải dữ liệu doanh nghiệp thực.

## 1. Nguồn gốc và Cấu hình Định danh

Tập dữ liệu `twin` được sinh nội bộ bằng động cơ mô phỏng tại `src/twin` theo các quy tắc nghiệp vụ và tham số giả định ghi trong [V4.md](V4.md). Số liệu chưa hiệu chỉnh theo bất kỳ doanh nghiệp bán lẻ cụ thể nào ngoài thực tế.

| Thuộc tính | Giá trị ghi nhận tại mốc kiểm toán |
|---|---|
| Cơ sở dữ liệu PostgreSQL | `twin` |
| Phiên bản generator | `4.0.0` |
| Ngày bắt đầu chuỗi mô phỏng | `2022-01-01` |
| Hạt giống / Kịch bản gốc | `seed = 42` / `scenario = baseline` |
| Quy mô cấu hình danh mục | `10` cửa hàng, `60` SKU, `20.000` khách hàng định danh, `10` nhà cung cấp |
| Số bản ghi danh mục thực tế | `10` cửa hàng, `60` SKU, `20.001` khách hàng (gồm mã `0` khách vãng lai), `10` nhà cung cấp |
| Bảng tổng hợp lũy tiến (`dashboard_cache`) | Read model phiên bản `2`; watermark khớp micro-giây với `simulation.dataset.processed_until` |
| Bảng `dashboard_cache.daily_retail` | `53.354` dòng tại mốc `01/12/2026` (`2022-01-01` → `2026-12-01`) |

> **Lưu ý về ngày đang chạy dở (`partial checkpoint day`):** Mốc `processed_until` phản ánh ngày mô phỏng đang xử lý và không mặc định là ngày đủ 100% giao dịch cuối ngày. Dashboard giữ lựa chọn hiển thị kèm cảnh báo ngày chưa chốt, trong khi pipeline xuất chuỗi ML tự động **loại bỏ ngày chứa `processed_until`** và chỉ trích xuất đến hết ngày hoàn chỉnh liền trước (ví dụ mốc `01/12` chỉ xuất chuỗi ML đến hết `2026-11-30`).

## 2. Chuẩn hóa Định nghĩa ba Chuỗi Mục tiêu (Targets)

Ba chuỗi mục tiêu phục vụ huấn luyện và đối sánh mang ý nghĩa kế toán–vận hành khác nhau; mọi báo cáo giữa Dashboard, Chatbot và pipeline ML phải giữ đồng nhất định nghĩa và điểm cắt thời gian (*cutoff*):

| Chuỗi mục tiêu | Nguồn bảng & Quy tắc tính | Giới hạn diễn giải |
|---|---|---|
| **Doanh thu thuần** (`Revenue`) | `analytics.retail_daily` / `dashboard_cache.daily_retail`: tổng hóa đơn bán trừ hàng trả đúng ngày phát sinh sự kiện trả. | Doanh thu thuần mô phỏng (không VAT), không thay thế báo cáo tài chính doanh nghiệp thật. |
| **Sản lượng bán** (`Units`) | `sales.invoice_items.quantity` cộng gộp theo ngày hóa đơn khi xuất ML (điền `0` cho ngày không phát sinh). | Không trừ hàng trả và chịu **kiểm duyệt phải** khi đứt kệ (có thể thấp hơn cầu tiềm ẩn thực tế). |
| **Số đơn hàng** (`Orders`) | Đếm mã đơn từ `sales.orders` theo ngày phát sinh sự kiện đặt hàng. | Bao gồm các trạng thái đơn; tách biệt với số lượng hóa đơn giao thành công. |

Tham chiếu triển khai tại [export_ml_data.py](../scripts/export_ml_data.py), [queries.py](../src/retail_app/queries.py) và [dashboard_rollups.py](../src/twin/dashboard_rollups.py).

## 3. Kết quả Kiểm toán Toàn vẹn Dữ liệu

| Hạng mục kiểm chứng | Kết quả đo được | Phạm vi & Mức độ bảo đảm |
|---|---|---|
| **Danh tính Snapshot & Watermark** | Đọc trực tiếp ở chế độ chỉ đọc | Xác nhận `seed = 42`, `baseline` và độ khớp chính xác giữa `dashboard_cache.rollup_state` với `simulation.dataset.processed_until`. |
| **Kiểm toán 63 bất biến (`02/12/2026`)** | **`63 / 63` invariant đạt** | Bao quát cân bằng sổ cái kép (`∑Balance = 0`), kiểm tra kho `stock_history`, lô FEFO, thuế, công nợ và thanh khoản. |
| **Đối soát tình huống GĐ2 (`03/12/2026`)** | **`3 / 3` nhóm kiểm tra đạt** | Xác nhận trực tiếp qua [audit_phase2_scenarios.py](../scripts/audit_phase2_scenarios.py) (chi tiết bên dưới). |
| **Truy vấn đối chiếu nặng toàn bộ population** | Bị `statement_timeout` (`20 s` / `120 s` trên chế độ read-only) | Ghi nhận trung thực là *chưa hoàn tất ở truy vấn đơn lẻ* và không tính làm bằng chứng đạt; đối chiếu công nợ tổng hợp đã nằm trong bộ 63 bất biến ở mốc `02/12`. |

Chi tiết kết quả đối soát chuyên sâu tại mốc `03/12/2026 21:02:28 +07:00`:
- **89.080 bản ghi trả hàng:** Tuân thủ tuyệt đối giới hạn số lượng trả, phân bổ hoàn tiền và quy tắc nhập lại kho bán được.
- **Mẫu 30 khoản phải thu đang thanh toán một phần:** Khớp `100%` công thức số dư sổ phụ (*subledger balance*).
- **18.569 đơn mua hàng nhận nhiều đợt:** Không ghi nhận bất kỳ trường hợp nhận vượt số lượng đặt, nhận sớm sai quy tắc hoặc sai lệch hóa đơn–kho.
- **94.182 lượt nhận hàng thực tế:** Có `27.644` lượt giao sau thời điểm cam kết `expected_at` với độ trễ tối đa `13 ngày`, phản ánh đúng cơ chế bất định nguồn cung ứng đầu vào cho mô hình `Perishable Newsvendor`.

## 4. Giới hạn Sử dụng

- Dữ liệu được sinh từ một cấu hình (`seed = 42`, `baseline`), không tự động đại diện cho hành vi kinh doanh qua mọi cấu hình hoặc bối cảnh doanh nghiệp thực ngoài thị trường.
- Các quy luật mùa vụ, trả hàng, thuế minh họa và tham số trễ hạn là giả định thí nghiệm được kiểm tra tính nhất quán nội tại.
- Không sử dụng số liệu mô phỏng trên `twin` để tuyên bố hiệu quả tài chính hay quan hệ nhân quả thực tế bên ngoài phạm vi đồ án.
