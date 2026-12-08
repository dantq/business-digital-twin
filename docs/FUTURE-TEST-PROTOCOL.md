# Giao thức Khóa Holdout Tương lai (`15/11–12/12/2026`)

Tài liệu này quy định giao thức đăng ký trước (*pre-registration*), kiểm soát rò rỉ dữ liệu và điều kiện mở chấm duy nhất đối với cửa sổ holdout tương lai `28 ngày` (`15/11/2026–12/12/2026`) trên chuỗi mô phỏng `twin`.

## 1. Phân định Vai trò Kiểm chứng

- **Báo cáo đánh giá chính thức (Giai đoạn 4–5):** Đồ án sử dụng đánh giá cuốn chiếu hồi cứu (*rolling-origin*) đến hết `30/11/2026` kết hợp ba chuẩn dữ liệu công khai ngoài (`FreshRetailNet-50K`, `UCI Online Retail II`, chuỗi tháng ngoài) làm kết quả khoa học chính trong [EXPERIMENT-SCIENTIFIC-UPGRADES-V5.json](EXPERIMENT-SCIENTIFIC-UPGRADES-V5.json). Vì các ngày `15–30/11/2026` đã tham gia backtest mở rộng (origin `23/11`), bộ khóa dưới đây được bảo toàn nguyên vẹn để truy vết lịch sử và hoàn tất kiểm định bổ sung sau ngày `12/12/2026`, **không** trình bày là kết quả đã nghiệm thu trước ngày mở khóa.
- **Tách biệt với replay trọng số đóng băng (`05/12/2026`):** Giao thức tái phân tích hồi cứu `01/09–31/10/2026` (huấn luyện ML một lần trên dữ liệu đến `31/08/2026`, giữ nguyên trọng số/scaler qua ba origin `31/08`, `28/09`, `26/10` và chấm `61 ngày`) được thực hiện độc lập qua [evaluate_frozen_forecast_replay.py](../scripts/evaluate_frozen_forecast_replay.py) và không thay thế khóa holdout `15/11–12/12`.

## 2. Thiết lập Tiền đăng ký và Kiểm soát Rò rỉ

- **Mục tiêu kiểm định:** Đánh giá khả năng giữ nguyên chất lượng dự báo (MAE, RMSE, WAPE tổng và theo từng tuần `w ∈ {1..4}`) cho ba chuỗi *Doanh thu*, *Sản lượng* và *Số đơn hàng* trên 28 ngày phát sinh sau thời điểm khóa mô hình.
- **Checksum tập dữ liệu huấn luyện nguồn (SHA-256):** `afb2796b947e2c69e066575bdf0591fd98e5854ab85611830e8db871f89e1d7f`.
- **Mốc huấn luyện & Khóa:**
  - *Checkpoint nguồn khi khóa:* `2026-11-15 00:00 ICT` (ngày hoàn chỉnh cuối cùng trong tập huấn luyện: `2026-11-14`).
  - *Cửa sổ huấn luyện:* `2022-01-01` đến hết `2026-11-14`.
  - *Cửa sổ holdout:* `2026-11-15` đến `2026-12-12` (đúng `28 ngày`).
- **Lưu ý minh bạch quan sát (19/11/2026 trở đi):** Vì đồng hồ mô phỏng live tiếp tục sinh dữ liệu hằng ngày qua mốc `15/11/2026`, chuỗi thực tế đầu kỳ dần xuất hiện trên Dashboard nên cửa sổ này không còn mù tuyệt đối đối với người vận hành. Tuy nhiên, toàn bộ dự báo, siêu tham số và trọng số đã được đóng băng bằng checksum SHA-256 trước `15/11/2026` và **tuyệt đối không** được tinh chỉnh hay chọn lại mô hình theo các quan sát phát sinh.

## 3. Quy tắc Mô hình và Ràng buộc Kỹ thuật

- Các mô hình `Random Forest`, `XGBoost`, `LSTM` giữ nguyên siêu tham số validation đã khóa theo ba hạt giống độc lập (`17`, `42`, `73`); sai số từng hạt giống được đánh giá độc lập rồi tổng hợp, không trộn thành ensemble mới.
- Bốn đường cơ sở đối chứng: `seasonal_naive`, `weekday_mean`, `weighted_weekday`, `weekday_trend`.
- Ràng buộc miền giá trị: *Sản lượng* và *Số đơn hàng* bị chặn dưới ở `0`; *Doanh thu thuần* cho phép âm khi phát sinh trả hàng lớn.
- Ràng buộc chống khóa trùng và chấm sớm: Script khóa từ chối ghi đè khi tệp khóa đã tồn tại; script đánh giá [evaluate_future_forecasts.py](../scripts/evaluate_future_forecasts.py) từ chối thực thi nếu thiếu bất kỳ ngày hoàn chỉnh nào trong đoạn `15/11–12/12/2026` hoặc nếu kết quả chấm (`evaluation.json`) đã được ghi nhận trước đó.

## 4. Định danh Tệp Khóa & Lệnh Mở chấm sau `12/12/2026`

- **Tệp khóa bất biến:** `artifacts/ml/future-test-20261115T134820865914Z/forecast-lock.json`
- **SHA-256 tệp khóa:** `e9427517f93d609963e1af516cfdbc471c37e222ff68ac9aa6c71c2168b339ed`
- **Con trỏ kiểm toán:** [future-test-current.json](../artifacts/ml/future-test-current.json)

Chỉ thực thi mở chấm duy nhất **một lần** sau khi checkpoint hệ thống vượt qua hết ngày `12/12/2026`:

```powershell
.\.venv\Scripts\python.exe scripts\export_ml_data.py
.\.venv\Scripts\python.exe scripts\evaluate_future_forecasts.py
```
