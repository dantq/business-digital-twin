# Nội dung Thuyết trình Bảo vệ Đồ án Tốt nghiệp (Bản tóm tắt 10 mục — Bộ Slide chính thức 22 Slide tại `Slide-Bao-Ve-Khoa-Luan-HUET.pptx`)

Thời lượng trình bày chuẩn: **15–18 phút** (kết hợp demo trực tiếp từ [DEMO-RUNBOOK.md](DEMO-RUNBOOK.md)). Bộ slide trình chiếu chính thức theo khung 1967/HD-ĐHH (`22` slide gồm `18` slide nội dung và `4` slide phụ lục hỏi đáp) nằm tại [Slide-Bao-Ve-Khoa-Luan-HUET.pptx](../Slide-Bao-Ve-Khoa-Luan-HUET.pptx). Mọi con số đều truy xuất trực tiếp từ artifacts JSON trong `docs/` và khớp 100% với Khóa luận LaTeX (`thesis/main.tex`).

---

## Slide 1 — Trang tiêu đề & Đề tài
- **Trên slide:** *Dự báo nhu cầu định lượng bất định và tối ưu tồn kho trong hệ thống Bản sao Số bán lẻ tích hợp trợ lý phân tích AI*; Sinh viên thực hiện; Giảng viên hướng dẫn; Chuyên ngành Khoa học Dữ liệu và Trí tuệ Nhân tạo.
- **Lời dẫn:** “Kính thưa Hội đồng, đồ án của em giải quyết bài toán khép kín từ dữ liệu giao dịch bán lẻ đa chi nhánh đến dự báo định lượng bất định, tối ưu tồn kho hàng khả hoại và truy vấn ngôn ngữ tự nhiên an toàn cho chủ doanh nghiệp.”

## Slide 2 — Bối cảnh bài toán & 4 Khoảng trống kỹ thuật
- **Trên slide:** (1) Dữ liệu bán lẻ bị kiểm duyệt phải khi đứt kệ (*stockout censoring*); (2) Dự báo điểm thiếu biên an toàn & đặt hàng cố định gây hủy hàng cận hạn; (3) Text-to-SQL thuần LLM dễ ảo giác số liệu & dính SQL Injection; (4) Báo cáo phân mảnh, thiếu cơ chế chốt lệnh khép kín.
- **Lời dẫn:** “Báo cáo BI truyền thống chỉ mô tả quá khứ, trong khi nối trực tiếp LLM vào cơ sở dữ liệu lại tiềm ẩn rủi ro sai lệch kế toán và mất an toàn thông tin.”

## Slide 3 — Kiến trúc tổng thể Bản sao Số Doanh nghiệp Bán lẻ V5
- **Trên slide:** Sơ đồ 4 tầng (PostgreSQL `twin` 66 bảng gốc + 19 view = 85 đối tượng chuẩn kế toán kép $\to$ Snapshot MVCC & Incremental Rollups $\to$ Động cơ Khoa học V5 & Trợ lý Lai 24 công cụ + AST `sqlglot` $\to$ Cockpit 8 tab, What-If Simulator & Chốt quyết định khép kín).
- **Lời dẫn:** “Cả Dashboard và Chatbot cùng neo vào một phiên bản Snapshot MVCC duy nhất, giúp loại bỏ hoàn toàn hiện tượng lệch số giữa biểu đồ và câu trả lời hội thoại.”

## Slide 4 — Đóng góp 1: Dự báo khử kiểm duyệt & Hiệu chuẩn Conformal (CQR / ACI)
- **Trên slide:** 9 mô hình ứng viên + hồi quy Panel toàn cục khử kiểm duyệt hết hàng + Split-Conformal đơn điệu theo tuần chân trời + Gibbs–Candès ACI ($\gamma = 0,05$).
  - **FreshRetailNet-50K ($N = 350$):** `hybrid_panel_auto_ets` giảm WAPE xuống **10,51%** toàn kỳ (**7,60%** ngày còn hàng) so với RF (**20,85%**), XGBoost (**21,53%**), GRU (**31,74%**); bao phủ CQR 90% đạt **91,71%–98,47%**.
  - **Enterprise V4 ($3 \times 28$ ngày):** giảm WAPE doanh thu từ `28,99%` xuống **20,43%**, sản lượng xuống **20,09%**.
- **Lời dẫn:** “Kiểm chứng độc lập trên tập công khai FreshRetailNet-50K chứng minh mô hình lai giảm hơn một nửa sai số so với các mô hình học máy/học sâu rời rạc.”

## Slide 5 — Đóng góp 2: Tối ưu Tồn kho Newsvendor FEFO & Kinh tế lượng Khách hàng
- **Trên slide:**
  - **Perishable Newsvendor ($\le 65\%$ vòng đời + phương sai giao trễ NCC):** Lợi nhuận kịch bản nền đạt **1.329,06 triệu VND** (phục vụ **99,53%**, chỉ **288** ĐV hết hạn — giảm **93,9%** hủy hàng so với Heuristic 21 ngày `4.753` ĐV và vượt Offline DQN `1.078,34` triệu).
  - **100 kịch bản ghép cặp độc lập:** Giá trị ròng vượt **+4,59 triệu VND/kịch bản** (CI 95%: `[+1,90; +7,27]`, Wilcoxon–Holm **$p = 0,0075$**; $\mathrm{CVaR}_{10\%}$ tăng từ `+0,22` lên **+19,87 triệu**, còn đuôi cực đoan $\mathrm{CVaR}_{3\%}$ đảo từ `-9,79` lên **+14,66 triệu**).
  - **BG/NBD Holdout 183 ngày ($19.999$ khách):** tương quan Pearson **$r = 0,9035$**, tách nhóm **VIP Nóng (25–90 ngày)**.
- **Lời dẫn:** “Ràng buộc trần hạn dùng FEFO giúp chính sách giải tích vừa tối đa hóa lợi nhuận vừa triệt tiêu hàng hủy và ổn định trước cú sốc đứt gãy nguồn cung.”

## Slide 6 — Đóng góp 3: Quản trị Tài chính CFO, Giỏ hàng & Chốt Quyết định Khép kín
- **Trên slide:**
  - **Vốn lưu động CFO:** `CCC = DIO (12,5) + DSO (1,2) − DPO (20,2) = -6,5 ngày` $\Rightarrow$ tự tài trợ vốn lưu động `~5,72 tỷ VND`; tách bạch `Store EBITDA` và `EBT` khớp `0 VND` sổ cái.
  - **Market Basket:** kiểm định Siêu bội $2 \times 2$ + BH-FDR trên `6.000` hóa đơn ($z = 4,98, q < 0,0001$).
  - **Closed-Loop Decision Ledger:** xác nhận 2 bước, khóa **Idempotent** chống ghi trùng, tự động gộp PO khẩn cấp vào PO trọn gói 10 NCC, tách *Chi mua PO* và *Giá trị bảo vệ*.
- **Lời dẫn:** “Hệ thống không chỉ dừng ở cảnh báo mà hỗ trợ chủ doanh nghiệp ký duyệt lệnh có lưu vết kiểm toán bất biến và chống đếm trùng ngân sách.”

## Slide 7 — Đóng góp 4: Trợ lý Lai Text-to-SQL Phòng thủ 5 lớp & Bảo mật PII
- **Trên slide:** Sơ đồ 5 lớp (CSRF Origin & 4 Security Headers $\to$ Tiền lọc từ vựng $< 22\,\text{ms}$ $\to$ Kiểm định AST `sqlglot` chỉ đọc $\to$ Xác nhận 2 bước `plan_id` $\to$ Role PostgreSQL chỉ đọc + Che PII theo Nghị định 13/2023/NĐ-CP).
- **Lời dẫn:** “24 câu hỏi vận hành cốt lõi chạy qua công cụ tất định dưới 5 ms không thể ảo giác; câu hỏi mở buộc qua kiểm định cây cú pháp AST và xác nhận của người dùng.”

## Slide 8 — Kết quả Kiểm thử Toàn diện & Hiệu năng Đồng thời
- **Trên slide:**
  - Unit & Integration Tests: **213 / 213 (`0` lỗi; `10` ca ghi CSDL opt-in)**
  - Comprehensive Web & Security QA: **122 / 122 (100%, $p_{50} = 96,0\,\text{ms}$)**
  - Stress-test chính thức 8 nhóm: **1.500 / 1.500 (100%, $p_{50} = 113,4\,\text{ms}$)**
  - Bùng nổ tải 32 luồng song song: **160 / 160 ($p_{95} = 179,4\,\text{ms}$)**
  - Đối kháng SQLi Evasion: **24 / 24 chặn 100%** · Tương phản WCAG 2.1 AA+: **16 / 16 đạt** · Click-through UI: **0 lỗi**.
- **Lời dẫn:** “Toàn bộ chỉ số chất lượng phần mềm và bảo mật đều có kịch bản tự động tái lập được ngay trên máy chấm.”

## Slide 9 — Phản biện trung thực các Giới hạn hiện tại
- **Trên slide:** (1) Dữ liệu nội bộ là mô phỏng chuẩn kế toán, chưa nối trực tiếp POS thương mại thật; (2) Trên đơn sỉ B2B cực thưa (UCI Online Retail II), hàm mất mát $L_1$ giảm WAPE xuống `75,55%` nhưng tạo Bias dương `+50,21%` (cần mô hình lai `hybrid_l1_stat` giảm nửa Bias về `+26,48%`); (3) Kỳ khóa holdout tương lai `15/11–12/12/2026` được giữ nguyên vẹn SHA-256 đến đúng hạn mới mở chấm; (4) Cần bổ sung OAuth2/OIDC khi đưa lên môi trường đa người dùng đám mây.
- **Lời dẫn:** “Đồ án tuân thủ nghiêm ngặt đạo đức khoa học: báo cáo cả mặt đánh đổi trên dữ liệu B2B nhiễu cao và tuyệt đối không mở khóa chấm sớm tập holdout tương lai.”

## Slide 10 — Kết luận & Demo trực tiếp
- **Trên slide:** Tổng kết 4 câu hỏi nghiên cứu RQ1–RQ4 đã giải quyết trọn vẹn; lộ trình triển khai thực tế (CDC/Kafka POS, Hurdle B2B models, OAuth2 RBAC, Docker/Prometheus); chuyển sang màn hình Demo sống tại `http://127.0.0.1:8765`.
- **Lời dẫn:** “Em xin phép chuyển sang phần trình diễn trực tiếp trên hệ thống đang chạy để minh họa luồng điều hành của Chủ doanh nghiệp, CFO và Trợ lý AI.”
