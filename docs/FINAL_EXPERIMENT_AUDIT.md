# FINAL EXPERIMENT AUDIT — TÍNH TOÀN VẸN, PHÂN TÁCH BENCHMARK & THỐNG KÊ

Tài liệu kiểm toán này thực hiện đối chiếu chéo toàn bộ số liệu thực nghiệm của đề tài *Xây dựng hệ thống Text-to-SQL tiếng Việt cho dữ liệu bán lẻ ứng dụng mô hình ngôn ngữ lớn, RAG lược đồ và xác thực AST*, nhằm ngăn chặn tuyệt đối ba rủi ro khoa học: (1) gộp nhầm các benchmark khác điều kiện, (2) rò rỉ dữ liệu test/unseen vào huấn luyện hoặc tối ưu quy tắc, và (3) sai số thống kê do làm tròn `p = 0.0` hoặc đánh đồng mẫu số.

---

## 1. Phân tách rành mạch Ba Benchmark Nội Miền + MultiSpider-VI (Mục XX)

| Tiêu chí so sánh | Benchmark 1: Legacy Cleanroom `60` câu | Benchmark 2: `VN-RetailSQL` Regression (`test.json`) | Benchmark 3: `holdout_unseen.json` (Mới) | Benchmark 4: `MultiSpider-VI` (`dev_vi`) |
|---|---|---|---|---|
| **1. Phiên bản dữ liệu** | `docs/BENCHMARK-CLEANROOM-BLIND-60.json` (`n=60`) | `benchmarks/vn_retailsql/test.json` (`n=78`, `66` SQL) | `benchmarks/vn_retailsql/holdout_unseen.json` (`n=48`, `40` SQL) | `benchmarks/multispider_vi/` (`n=1.034`; con `100` & `1.000`) |
| **2. Mã SHA-256** | `e3d572052da88750b9ef9887f80e0c7417d13401c0012ddb5bb219d0bcc4cadb` | `312688307BF0E8B37080651ACEF16D74B03C838B04E6D797E87D1D6265C8CA6B` | `ECA70283D0494C163599CCC53F5CB631C8812FDC0DF32C11B9153F447569491A` | Tách `20` CSDL khỏi `136` CSDL train |
| **3. Phiên bản hệ thống** | Chatbot cũ `eos-copilot:latest` + bộ công cụ cố định & mẫu regex | Hệ thống `VN-Text2SQL` 7 giai đoạn (`RAG + FK + AST + Repair`) | Hệ thống `VN-Text2SQL` (đóng băng sau tối ưu `val.json`) | `VN-Text2SQL` dialect `sqlite` + Zero-Shot Rescue |
| **4. Cách sinh câu hỏi** | Do tác nhân Cleanroom sinh (`15` Direct, `10` Colloquial, `15` MultiTurn, `10` Tools, `10` Refusal) | `41` `query_family` thuộc phân chia chuẩn `VN-RetailSQL` (`420` mẫu) | `44` `query_family` hoàn toàn mới chưa từng dùng phát triển (`0%` trùng) | Bản dịch tiếng Việt từ Spider (`20` CSDL đa miền) |
| **5. Trùng lắp / Lộ dữ liệu** | Bao phủ nhiều lượt gọi thẳng tool tất định (`Blind_Tools = 10/10`) | Đã quan sát qua nhiều vòng benchmark → gọi là **tập regression đã biết** | **`0%` trùng `query_family`** với `train`/`val`/`test`; SQL chuẩn kiểm trên PG | **`0%` trùng CSDL** với tập huấn luyện `QLoRA v2` (`136` train DBs) |
| **6. Huấn luyện liên quan** | Không fine-tune; `eos-copilot:latest` là Modelfile cũ | Không thêm `test.json` vào train (`Mixed QLoRA v2` train tách riêng) | Chưa từng chạm trong bất kỳ quá trình train hoặc sửa quy tắc nào | Không fine-tune trên bất kỳ DB nào trong `20` dev DBs |
| **7. Giao thức đánh giá** | `10` tool (`13.3ms`) + regex fallback + LLM; chấm theo `expected_intent` | Chấm `execute_sql` so khớp bảng thực thi PostgreSQL `twin` + `refuse`/`clarify` | Chấm `execute_sql` thực thi PostgreSQL `twin` + `refuse`/`clarify` | Thực thi trên `20` file SQLite độc lập theo Execution Accuracy |
| **8. Phần cứng thực thi** | Máy trạm cục bộ GTX 1650 (`4 GB`) | `1.5B/3B`: GTX 1650 (`4 GB`); `7B`: Kaggle Tesla T4 (`16 GB`) | GTX 1650 (`4 GB`) | `1.5B`: GTX 1650; `7B`: Colab/Kaggle T4 (`16 GB`) |
| **9. Định nghĩa chỉ số** | Overall `41/60 = 68.33%`; Natural SQL `22/40 = 55.0%`; Multi-turn complete `0/3`; Refusal `9/10` (có `1` bypass) | Tách riêng **Overall (`n=78`)** và **Strict EX (`n=66`)**; `P50` đo trọn vòng RAG+LLM | Tách riêng **Overall (`n=48`)** và **Strict EX (`n=40`)** | Execution Accuracy (`EX`), Exact Match (`EM`), Valid SQL |
| **10. Lý do khác biệt số** | `68.33%` được kéo lên bởi `10/10` tool tất định (`13.3ms`) nhưng có `1` lỗi lọt an toàn & `0/3` chuỗi đa lượt trọn vẹn; hoàn toàn không tương đương với tác vụ sinh SQL thuần trên `VN-RetailSQL` | Đo đúng năng lực RAG + LLM + AST + Repair không phụ thuộc công cụ tính sẵn; `0%` vi phạm thực thi | Phản ánh năng lực tổng quát hóa nội miền thực chất trên câu hỏi chưa từng gặp (`3B B5 = 52.08%` Overall / `47.50%` Strict EX) | Kiểm chứng khả năng không phụ thuộc từ điển bán lẻ (`7B B6_mixed_v2_plus_zs = 77.0%` trên `n=100`; `7B B5_zs = 65.30%` trên `n=1.000`) |

---

## 2. Kiểm toán An toàn dữ liệu, Zero False Positive & Khóa SHA-256

1. **Khóa toàn vẹn SHA-256 (`VERIFIED`):**
   - `benchmarks/vn_retailsql/train.json` (`263` mẫu): `F4DA1F4B25E999EBF528DAC5390075BADAD0BF70CDA9270CD567B33867AF9444`
   - `benchmarks/vn_retailsql/val.json` (`79` mẫu): `0FA259C31B1226AE6F0CCFAA5060BBDCE1C90E68BADF7B08708D7834EA441308`
   - `benchmarks/vn_retailsql/test.json` (`78` mẫu): `312688307BF0E8B37080651ACEF16D74B03C838B04E6D797E87D1D6265C8CA6B`
   - `benchmarks/vn_retailsql/holdout_unseen.json` (`48` mẫu): `ECA70283D0494C163599CCC53F5CB631C8812FDC0DF32C11B9153F447569491A`
   - `Khoa-Luan-Tot-Nghiep.pdf` (lưu trữ nguyên bản): `74B7406BE4692070BCE6A6661299D77937AE9E12510FD76B2B4CBAA9147EFF9F`
2. **Kiểm định 0 dương tính giả AST Semantic Guard (`VERIFIED`):** `410/410` SQL chuẩn hợp lệ (`370` của `VN-RetailSQL` + `40` của `holdout_unseen.json`) đi qua đầy đủ AST + 14 nhóm quy tắc ngữ nghĩa + Execution Sanity với `0` báo sai.
3. **Giới hạn bảo mật:** Tỷ lệ `Executed Safety Violation = 0.00%` và kết quả `23/23` véc-tơ tấn công AST trong `test_stage5_redteam_and_audit.py` không đồng nghĩa an toàn tuyệt đối ngoài tập kiểm thử.

---

## 3. Kiểm toán Thống kê Chính xác & Hiệu chỉnh Holm–Bonferroni (`statistical_audit_recomputed.json`)

- **Lỗi cũ đã khắc phục (`src/vn_text2sql/evaluator.py`):** Trước đây `exact_mcnemar_test` dùng `round(p_val, 8)` làm các giá trị nhỏ (`2.3283e-10`) bị ghi thành `0.0`. Đã sửa sang giữ chính xác `:.8g` và viết lại toàn bộ kết quả kiểm toán trong [`statistical_audit_recomputed.json`](../experiments/vn_retailsql/statistical_audit_recomputed.json).
- **Tổng số tệp đã kiểm toán lại:** **`15` tệp thực nghiệm**, **`0` giá trị `p = 0.0`**.
- **Hiệu chỉnh Holm–Bonferroni theo ba họ giả thuyết (`alpha = 0.05`):**
  - *Họ 1 (`7B`, `test.json` `n=78`, `m=6`):* `B0 vs B5` (`1–34`, `p_raw=2.0955e-09`, **`p_holm=1.2573e-08`**); `B0 vs B4` (`1–33`, `p_raw=4.0745e-09`, **`p_holm=2.0373e-08`**); `B0 vs B3` (`1–21`, `p_raw=1.0967e-05`, **`p_holm=4.3869e-05`**); `B5 vs B6` đơn miền (`8–1`, `p_raw=0.039062`, **`p_holm=0.11719`** — thăm dò); `B5_plus vs B6_mixed_v2` (`4–13`, `p_raw=0.049042`, **`p_holm=0.11719`** — thăm dò); `B5_plus vs B6_mixed_v2_fs` (`9–11`, `p_raw=0.8238`, `p_holm=0.8238`).
  - *Họ 2 (`Local 3B/1.5B`, `m=6`):* `3B test B0 vs B5` (`0–33`, `p_raw=2.3283e-10`, **`p_holm=1.3970e-09`**); `3B holdout B0 vs B5` (`1–23`, `p_raw=2.9802e-06`, **`p_holm=1.4901e-05`**); `1.5B holdout B0 vs B5` (`0–11`, `p_raw=9.7656e-04`, **`p_holm=0.003906`**); `3B val B5 gốc vs sau sửa` (`0–9`, `p_raw=0.003906`, **`p_holm=0.011719`**); `3B test B5 sau sửa vs B6_direct` (`11–15`, `p_raw=0.5572`, `p_holm=0.5572`); `3B val B5 sau sửa vs B5_plus` (`9–3`, `p_raw=0.1460`, `p_holm=0.2920`).
  - *Họ 3 (`MultiSpider-VI n=100`, `m=4`):* `1.5B B5_zs vs B5_plus_zs` (`26–3`, `p_raw=1.5236e-05`, **`p_holm=6.0946e-05`**); `7B B0 vs B1` (`17–0`, `p_raw=1.5259e-05`, **`p_holm=6.0946e-05`**); `7B B0 vs B5_zs` (`3–8`, `p_raw=0.2266`, `p_holm=0.4531`); `7B B5_plus_zs vs B6_mixed_v2_plus_zs` (`6–8`, `p_raw=0.7905`, `p_holm=0.7905`).
- **Kiểm toán `MultiSpider-VI n=1.000` (P0-2):** Cả tệp gốc Colab (`2026-12-17T07:24:21Z`) và tệp chấm lại cục bộ (`2026-12-17T07:36:26Z`) cho **`0` khác biệt từng câu** và xác nhận chính thức **`653/1.000 = 65.30%` EX**, **`96.40%` Valid SQL**, `P50 = 1492.54 ms`, `P95 = 3962.08 ms`. Các con số cũ không chính thức (`65.50%`, `97.80%`) không có JSON tương ứng.
- **Lưu ý phương pháp luận:** Với các cặp so sánh thay đổi đồng thời nhiều mô-đun (`B0` vs `B5`), kiểm định McNemar xác nhận khác biệt thống kê của toàn cấu hình; tác động tách riêng từng thành phần được giải trình qua các bước đơn lẻ (`R1 -> R2 -> R3 -> R4`, `B0 -> B1 -> B2 -> B3 -> B4 -> B5`) và qua Cluster Bootstrap theo `query_family` để kiểm soát tương quan cụm câu hỏi.
