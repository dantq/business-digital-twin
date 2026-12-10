# FINAL SCORECARD — Đánh giá Phản biện Độc lập Bản V10 (`thesis-v10-final-2026-12-10`)

**Khóa luận:** *Xây dựng nguyên mẫu Bản sao số trong bán lẻ: Dự báo nhu cầu, quản lý tồn kho và trợ lý AI*  
**Quy mô bản V10:** 108 trang (`Khoa-Luan-Tot-Nghiep.pdf` đồng bộ SHA-256 với `thesis/main.pdf`, 48/48 tài liệu tham khảo IEEE, 0 lỗi biên dịch, 0 cảnh báo tràn lề $\ge 5\,\text{pt}$)  
**Mốc so sánh:** Bản V9 trước nâng cấp (`Khoa-Luan-Tot-Nghiep(4).pdf`, 100 trang, điểm phản biện độc lập ban đầu **8,10 / 10**)

> **Tuyên bố nguyên tắc chấm điểm:** Bảng điểm dưới đây áp dụng cùng 8 tiêu chí có trọng số như kỳ phản biện độc lập 8,10/10, không tự động làm tròn lên $\ge 9{,}0$ sau khi chỉnh sửa và không tính điểm cho những phần chưa hoàn thiện (đặc biệt là 4 trang hành chính giữ nguyên theo yêu cầu tác giả, dữ liệu nội bộ mô phỏng và bộ chuẩn AI do tác giả biên soạn). Đây là đánh giá kỹ thuật – học thuật nội bộ dựa trên mã nguồn, tệp JSON và PDF đã xác minh, không thay thế điểm chính thức của Hội đồng bảo vệ.

---

## 1. Bảng điểm Tổng hợp Trước và Sau V10

| STT | Tiêu chí đánh giá | Trọng số | Trước V10 (V9) | Sau V10 (Chưa điền hành chính) | Đóng góp có trọng số | Dự kiến sau khi tác giả ký 4 trang hành chính |
| :---: | :--- | :---: | :---: | :---: | :---: | :---: |
| 1 | Đề tài, mục tiêu, câu hỏi nghiên cứu | 10% | 8,70 | **9,10** | 0,910 | 9,10 |
| 2 | Tổng quan nghiên cứu, tài liệu tham khảo | 10% | 7,80 | **8,70** | 0,870 | 8,70 |
| 3 | Cơ sở lý thuyết, toán học và phương pháp | 15% | 8,10 | **9,00** | 1,350 | 9,00 |
| 4 | Dữ liệu, thực nghiệm và kiểm định thống kê | 20% | 8,10 | **9,10** | 1,820 | 9,10 |
| 5 | Kết quả, phân tích và thảo luận giới hạn | 15% | 8,50 | **9,10** | 1,365 | 9,10 |
| 6 | Thiết kế và triển khai hệ thống phần mềm | 15% | 8,20 | **9,20** | 1,380 | 9,20 |
| 7 | Văn phong học thuật và chất lượng diễn đạt | 10% | 8,00 | **8,90** | 0,890 | 8,90 |
| 8 | Trình bày, hình thức, hồ sơ và tái lập | 5% | 6,60 | **8,00** | 0,400 | 9,40 |
| | **TỔNG ĐIỂM CÓ TRỌNG SỐ** | **100%** | **8,10 / 10** | **8,99 / 10** | **8,985** | **9,06 / 10** |

**Nhận định tổng quát:**
- Mức tăng thực chất **+0,89 điểm** (từ **8,10** lên **8,99 / 10** trước khi ký trang hành chính; dự kiến **9,06 / 10** sau khi tác giả hoàn thiện chữ ký/ngày tháng ở 4 trang bảo vệ) đến từ **sửa lỗi gốc trong mã nguồn và 4 thí nghiệm kiểm chứng mới** chứ không phải do mở rộng số trang.
- Khóa luận **chưa đạt ngưỡng 9,5–10,0/10** và bảng điểm này ghi rõ lý do: dữ liệu vận hành nội bộ vẫn là mô phỏng (chưa đo trên POS thực tế), bộ chuẩn đánh giá AI do tác giả thiết kế (chưa có người dùng doanh nghiệp đánh giá mù), và máy chủ web vẫn ở kiến trúc đơn tiến trình `ThreadingHTTPServer` không có HTTP keep-alive hay OAuth2/SSO doanh nghiệp.

---

## 2. Phân tích Bằng chứng cho Từng Tiêu chí

### Tiêu chí 1 — Đề tài, mục tiêu, câu hỏi nghiên cứu: `8,70 -> 9,10` (+0,40)
- **Bằng chứng nâng cấp:** Giữ tên đề tài chính xác theo phạm vi nghiên cứu (*"nguyên mẫu Bản sao số trong bán lẻ"*); ánh xạ đầy đủ 4 câu hỏi nghiên cứu (`RQ1–RQ4`) xuyên suốt từ Phần I, Bảng 3.1 (Phần III), Chương 3–4 cho tới Phần V Kết luận mà không bỏ sót mục tiêu nào.
- **Lý do chưa đạt 9,5+:** Phạm vi đề tài trải rộng 4 trụ cột (dự báo, tồn kho, CLV, AI), khiến mỗi câu hỏi nghiên cứu ở mức tích hợp hệ thống hơn là đào sâu một định lý mới độc lập.

### Tiêu chí 2 — Tổng quan nghiên cứu và tài liệu tham khảo: `7,80 -> 8,70` (+0,90)
- **Bằng chứng nâng cấp:** Bổ sung nền tảng lý thuyết Conformal phi khả hoán (*Nonexchangeable Conformal Prediction*, Barber et al., 2023) làm cơ sở trực tiếp cho thực nghiệm `NexCP` và giải thích biến động theo cửa sổ trượt; xác minh **48/48 mục BibTeX** được trích dẫn đầy đủ (`0` mục thừa, `0` trích dẫn thiếu), nhất quán pháp lý (Luật 91/2025/QH15 & Nghị định 356/2025/NĐ-CP) và khung so sánh khoảng trống nghiên cứu rõ ràng hơn.
- **Lý do chưa đạt 9,5+:** Tổng quan mang tính chuyên đề định hướng thiết kế hơn là một bài tổng quan hệ thống (PRISMA/systematic review) định lượng trên quy mô lớn.

### Tiêu chí 3 — Cơ sở lý thuyết, toán học và phương pháp: `8,10 -> 9,00` (+0,90)
- **Bằng chứng nâng cấp:**
  - Hình thức hóa và hiện thực hóa trực tiếp trong mã nguồn cơ chế **phân tầng chu kỳ FEFO tự động** (`resolve_fefo_cycle_policy` trong `src/retail_app/forecast.py`) cùng điều kiện khả thi $H_{\max} \ge L_{\text{eff}} + R_{\text{eff}}$ (đã đổi tên trung thực từ "định luật khả thi" sang "điều kiện khả thi của chính sách trần FEFO").
  - Sửa lỗi làm tròn sàn $H_{\max}$ cho hàng cực tươi (`shelf_life < 8` ngày).
  - Triển khai thực nghiệm `NexCP` với trọng số suy giảm $\rho \in \{0{,}85; 0{,}90; 0{,}95\}$ trực tiếp trên phân vị chưa cắt để bảo toàn tính phân phối tự do.
  - Bổ sung lớp **hậu kiểm ngữ nghĩa sau AST** (`validate_sql_semantics` trong `src/retail_app/sql_chat.py`) kiểm tra ràng buộc `LIMIT`, chiều nhóm và phạm vi ngày trước khi thực thi SQL.
- **Lý do chưa đạt 9,5+:** Mô hình đặt hàng vẫn giả định chi phí cố định đơn sản phẩm (chưa tối ưu đa mặt hàng ràng buộc ngân sách/kho lạnh chung hoặc độ co giãn giá chéo khi giảm giá cận hạn).

### Tiêu chí 4 — Dữ liệu, thực nghiệm và kiểm định thống kê: `8,10 -> 9,10` (+1,00)
- **Bằng chứng nâng cấp (`4` tệp JSON mới V10 có thể tái lập 100%):**
  1. `EXPERIMENT-INVENTORY-SENSITIVITY-V10.json`: Kiểm chứng 8 kịch bản độ nhạy kinh tế trên 50 chuỗi cầu thật FreshRetailNet-50K — bỏ hệ số quy đổi `10x` giữ nguyên mức cải thiện **+39,2%** (`d_z = 1,601`), bỏ hoàn toàn phạt thiện cảm `g = 0` vẫn giữ **+14,5%** (`d_z = 1,598`, phục vụ `+11,4` điểm phần trăm), và toàn bộ biến thiên $\pm 20\%$ giá bán/giá vốn/phí hủy giữ `d_z = 1,58–1,87` (`49/50–50/50` chuỗi). Đối chiếu trước/sau phân tầng FEFO tự động trên hàng lạnh 14 ngày (`L0 = 5`): từ lỗ `-10,96` triệu VND, phục vụ `50,06%`, chạm trần `100%` -> lãi **+47,29 triệu VND**, phục vụ **93,21%**, `0,0` hàng hủy, chạm trần `0,0%` (`d_z = 1,334`, `49/50` chuỗi).
  2. `EXPERIMENT-CLV-CONFORMAL-DEEP-V10.json`: Báo cáo đầy đủ KTC 95% bootstrap cho CLV UCI (`4.966` khách thật): tách minh bạch vùng cải thiện có ý nghĩa thống kê (**khách mua lặp `x >= 1`**: `-39,64 GBP`, KTC `[-83,76; -0,97]`; **`Spend_Q4`**: `-119,82 GBP`, KTC `[-244,78; -16,74]`, GG vượt BG×CN `-39,37 GBP`) với vùng chưa cải thiện (**khách mua 1 lần `x = 0`**: `+44,85 GBP`, KTC `[+27,77; +57,59]`); bổ sung ổn định MLE qua 5 mẫu con 80%; phân rã Conformal theo từng cửa sổ `W1–W5` và kiểm chứng `NexCP` ($\rho = 0{,}95$: bao phủ **89,89% ± 7,12%**, còn hàng **91,93%**, `W2–W5: 90,79%`, so với `Split-CQR` **88,74% ± 4,29%** và `Refit-CQR` **83,14% ± 18,03%**).
  3. `EXPERIMENT-MULTITURN-V10.json`: Giữ nguyên bộ chuẩn khóa SHA-256 V7 (`b9e471ac...`), ghi nhận song song trước sửa (`39/40`, `7/8` chuỗi) và sau sửa nguyên nhân gốc `MT_05` (`40/40`, `8/8` chuỗi, `39/39` thao tác trạng thái, `12/12` rủi ro, `6/6` hỏi lại an toàn), đồng thời tái chạy không hồi quy trên toàn bộ 250 câu (`180/180`, `35/35`, `35/35`, `AST 0,452 ms`).
  4. `EXPERIMENT-LOAD-MATRIX-POOLED-V10.json`: Đối chứng A/B 3 giai đoạn cùng ngày trên tổng cộng **15.000 yêu cầu** (`5.000` chưa pool vs `5.000` chỉ pool vs `5.000` pool + đệm nén sẵn `/api/data`, PostgreSQL 18.6 cấu hình rõ ràng): nâng thông lượng ở 64 luồng từ `50,5 -> 95,3 req/s` (**1,89×**), hạ `p95` `-48,3%` (`2.414,9 -> 1.248,6 ms`), giảm một nửa CPU (`13,4% -> 7,3%`), `0,0%` lỗi ở mọi mức và tái dùng pool `98,5%–100,0%`.
- **Lý do chưa đạt 9,5+:** Dữ liệu kế toán nội bộ là mô phỏng (DGP cố định), các bộ kiểm thử AI (50/250/40 câu) do tác giả biên soạn nên có rủi ro thiên lệch ngữ vực, và bộ kiểm thử tải chạy trên máy cục bộ đơn nút.

### Tiêu chí 5 — Kết quả, phân tích và thảo luận giới hạn: `8,50 -> 9,10` (+0,60)
- **Bằng chứng nâng cấp:** Mọi tuyên bố mạnh đều được gắn mẫu số, KTC 95% và ranh giới hiệu lực; giải thích tường minh vì sao Gamma–Gamma chỉ tạo khác biệt ở `Spend_Q4`, vì sao `NexCP` cải thiện bao phủ trung bình còn `Split-CQR` có độ ổn định liên tuần tốt hơn, vì sao mức `16` luồng trong tải A/B phát sinh chu kỳ làm mới nền ngắn làm `p99` nhích tạm mà vẫn giảm `p95`, và liệt kê trung thực 5 giới hạn cốt lõi ở Phần V.
- **Lý do chưa đạt 9,5+:** Thiếu đánh giá định tính/định lượng từ người dùng quản lý bán lẻ thực tế khi thao tác trên Cockpit và Trợ lý `/chat`.

### Tiêu chí 6 — Thiết kế và triển khai hệ thống phần mềm: `8,20 -> 9,20` (+1,00)
- **Bằng chứng nâng cấp:** Khắc phục triệt để cả 3 khiếm khuyết P0/P1 ngay trong mã nguồn thực thi (`forecast.py`, `assistant.py`, `sql_chat.py`, `db_pool.py`, `server.py`), không chỉ sửa trên giấy:
  - Bể kết nối PostgreSQL an toàn đa luồng `PgConnectionPool` có dọn dẹp tài nguyên (`atexit`) và kiểm tra sống kết nối.
  - Bộ đệm wire-level nén sẵn `JSON/gzip` theo mã phiên bản ảnh chụp cho `GET /api/data` (`_API_DATA_WIRE_CACHE`) giải quyết nút cổ chai thứ hai (`328,3 ms/req` chiếm `67,8%` tải hỗn hợp).
  - Bộ kiểm thử tự động mở rộng lên **232 bài kiểm thử trên 28 tệp** (`0` thất bại), kiểm tra đầy đủ tính khả thi FEFO, hậu kiểm ngữ nghĩa SQL, vòng đời pool và dọn cache.
- **Lý do chưa đạt 9,5+:** Máy chủ vẫn dùng `ThreadingHTTPServer` đơn tiến trình (không có HTTP keep-alive), chưa chuyển sang ASGI/WSGI đa tiến trình công nhân và chưa tích hợp xác thực OAuth2/OIDC doanh nghiệp.

### Tiêu chí 7 — Văn phong học thuật và chất lượng diễn đạt: `8,00 -> 8,90` (+0,90)
- **Bằng chứng nâng cấp:** Loại bỏ toàn bộ cụm từ cường điệu/mang tính quảng bá (*"đánh bại"*, *"thắng tuyệt đối"*, *"chặn sạch 100%"*, *"giải mã dứt điểm"*, *"định luật khả thi"*) và các khuôn mở đầu lặp máy móc kiểu văn tạo tự động (`0` lỗi quét mẫu trên toàn bộ chương `.tex`); cân đối Tóm tắt tiếng Việt và Abstract tiếng Anh gọn đúng 1 trang mỗi bản, tách câu dài nhiều mệnh đề ở Mở đầu và Kết luận.
- **Lý do chưa đạt 9,5+:** Mật độ thông số định lượng trong Chương 3 vẫn khá cao do phạm vi thí nghiệm rộng; một vòng đọc biên tập ngôn ngữ cuối cùng từ giảng viên hướng dẫn vẫn có ích trước khi in đóng bìa.

### Tiêu chí 8 — Trình bày, hình thức, hồ sơ và khả năng tái lập: `6,60 -> 8,00` (+1,40; dự kiến `9,40` sau khi ký)
- **Bằng chứng nâng cấp:**
  - PDF 108 trang biên dịch sạch 4 lượt (`0` lỗi, `0` cảnh báo tràn lề $\ge 5\,\text{pt}$, `0` trích dẫn/tham chiếu thiếu), đã kiểm tra trực quan 10 trang kết xuất độ phân giải cao (Tóm tắt, Abstract, bảng W1–W5, độ nhạy kinh tế, phân rã KTC CLV, hội thoại V10, tải A/B, Phụ lục A).
  - Đồng bộ 100% giữa `thesis/main.pdf`, `Khoa-Luan-Tot-Nghiep.pdf`, `thesis-overleaf.zip` (21 tệp sạch chuẩn POSIX), `Slide-Bao-Ve-Khoa-Luan-HUET.pptx` (đã sửa nhận định WCAG & điều kiện khả thi), `README.md`, `thesis/README.md` và `REPRODUCIBILITY-MANIFEST-V10.json`.
  - Bảo toàn nguyên trạng 100% các bản kê lịch sử (`V6–V9`), bộ khóa SHA-256 V7 và 4 trang hành chính (`frontmatter.tex` dòng 84–210 và `mau10_ip_declaration.tex`).
- **Lý do giữ mức 8,00 trước nộp:** Bốn trang hành chính (Trang 3 Cam đoan, Trang 4 Lời cảm ơn, Trang 5 Phiếu giao nhiệm vụ Mẫu 13, Trang 108 Mẫu 10 Quyền sở hữu trí tuệ) đang để trống chữ ký và ngày tháng theo đúng yêu cầu của tác giả để tự hoàn thiện trước khi in nộp.

---

## 3. Năm Hạn chế Mở Còn Lại (Không che giấu trước Hội đồng)

1. **Dữ liệu doanh nghiệp nội bộ vẫn là mô phỏng (`twin`):** Mặc dù đã bổ sung kiểm chứng chéo trên 3 bộ dữ liệu công khai (`FreshRetailNet-50K`, `UCI Online Retail II`, chuỗi bán lẻ Mỹ `us_retail_sales`) và phân tích độ nhạy kinh tế 8 kịch bản, hệ thống chưa kết nối luồng POS/ERP thực của một chuỗi bán lẻ đang vận hành.
2. **Đánh giá Trợ lý AI dựa trên bộ chuẩn do tác giả thiết kế:** Dù đã tách bộ khóa SHA-256 trước khi chấm, sửa gốc lỗi `MT_05` kèm hậu kiểm ngữ nghĩa và giữ toàn bộ dấu vết trước/sau (`39/40 -> 40/40`), bộ chuẩn vẫn chưa có phiên thử nghiệm mù với người dùng vận hành độc lập.
3. **Độ rộng khoảng Conformal trên 4 luồng tổng hợp còn lớn (`84,4%–126,6%`):** Phù hợp cho quản trị rủi ro bảo thủ và cảnh báo dòng tiền lớn, nhưng cần thêm đặc trưng lịch thanh toán công nợ/khuyến mãi để thu hẹp độ rộng khoảng hơn nữa.
4. **Hiệu lực CLV trên khách mua một lần (`x = 0`) chưa vượt mốc đơn giản:** Cần mô hình lai hai giai đoạn (ví dụ kết hợp đặc trưng giỏ hàng đầu tiên/kênh tiếp cận hoặc Hurdle/GBDT) thay vì chỉ dùng lịch sử $(x, t_x, T)$ cho khách chưa từng quay lại.
5. **Kiến trúc triển khai web đơn tiến trình chưa có SSO doanh nghiệp:** Đã khắc phục hai nút cổ chai lớn nhất (`PgConnectionPool` + đệm wire-level `/api/data` đạt `95,3 req/s`), nhưng để vận hành tải hàng trăm yêu cầu/giây trong sản xuất cần chuyển sang ASGI/WSGI đa tiến trình công nhân có HTTP keep-alive và xác thực OAuth2/OIDC.

---

## 4. Danh sách 3 Việc Tác giả Cần Làm Trước Khi In Nộp & Bảo vệ

1. **Hoàn thiện 4 trang hành chính:** Điền ngày tháng và chữ ký thực tế vào Trang 3 (Lời cam đoan), Trang 4 (Lời cảm ơn), Trang 5 (Phiếu giao nhiệm vụ Mẫu 13 có xác nhận của GVHD/Bộ môn) và Trang 108 (Mẫu 10 Cam kết sở hữu trí tuệ).
2. **Ôn luyện 85 câu hỏi phản biện trong `docs/DEFENSE_QA_V10.md`:** Trọng tâm là 5 câu chất vấn khó nhất của Hội đồng (giả định kinh tế FreshRetailNet, phân tầng FEFO 14 ngày, phân rã KTC CLV `x=0` vs `x>=1`, đối chứng trước/sau `MT_05` và 3 giai đoạn tải 5.000 yêu cầu).
3. **Kiểm tra bản in thử & trình chiếu `Slide-Bao-Ve-Khoa-Luan-HUET.pptx`:** Rà soát canh lề đóng gáy và chạy thử demo cục bộ (`start-analytics.bat`) hoặc bản dự phòng trực tuyến (`https://dantq.github.io/business-digital-twin/`) trong 18 phút bảo vệ.
