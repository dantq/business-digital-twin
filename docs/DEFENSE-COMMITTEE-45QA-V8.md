# NGÂN HÀNG 45 CÂU HỎI PHẢN BIỆN HỘI ĐỒNG & ĐÁP ÁN CHUẨN HÓA (PHIÊN BẢN V8)

> **Tài liệu phục vụ bảo vệ khóa luận tốt nghiệp**: *Xây dựng nguyên mẫu Bản sao Số trong bán lẻ: Dự báo nhu cầu, quản lý tồn kho và trợ lý AI* (Trường Kỹ thuật và Công nghệ – Đại học Huế).  
> **Phạm vi đối chiếu**: Bản khóa luận hoàn chỉnh **V8.1** (`thesis/main.pdf`, **95 trang**, thẻ phát hành `thesis-v8.1-final-2026-12-10`), kế thừa và đóng băng nguyên trạng bằng chứng từ `thesis-final-2026-12-09` (V6, commit `f6044c6`), `thesis-v7-multiturn-2026-12-09` (V7, commit `f8cc51b`) và `thesis-v8-final-2026-12-10` (V8, commit `29bcefa`).  
> **Nguyên tắc trả lời trước hội đồng**: Mọi câu trả lời đều bám đúng số liệu thực nghiệm đã khóa mã băm SHA-256 trong `docs/` và nêu thẳng **điều kiện biên + hạn chế**, tuyệt đối không thổi phồng mô phỏng thành triển khai doanh nghiệp thực.

---

## PHẦN I — 20 CÂU HỎI KHẢ NĂNG CAO HỘI ĐỒNG SẼ HỎI TRỰC TIẾP (CÂU 1–20)

### Câu 1. Bản sao Số bán lẻ (Retail Digital Twin) trong đồ án khác gì với một hệ thống BI/Dashboard thông thường?
1. **Vì sao hội đồng hỏi:** Nhiều đồ án gán nhãn "Digital Twin" cho một dashboard SQL thuần túy chỉ vẽ biểu đồ quá khứ.
2. **Câu trả lời gợi ý:** Hệ thống BI truyền thống chỉ tổng hợp mô tả số liệu lịch sử (chậm theo chốt sổ cuối ngày) và tách rời kho dữ liệu khỏi mô hình toán học. Đồ án xây dựng một **nguyên mẫu Bản sao Số vận hành (operational prototype)** gồm ba lớp liên thông: (i) lớp trạng thái sổ sách kép bất biến trên PostgreSQL (đảm bảo doanh thu, công nợ, lô hạn dùng FEFO khớp sổ cái 63/63 bất biến); (ii) lớp mô hình định lượng khép kín từ dự báo nhu cầu có khoảng bất định CQR tới chính sách đặt hàng Newsvendor có trần FEFO và vòng đời khách hàng; và (iii) cơ chế mô phỏng kịch bản giả định ("nếu giao trễ +4 ngày", "thay đổi trần FEFO") cùng cam kết hai pha/phê duyệt trạng thái thực thi. Tuy nhiên, đây vẫn là nguyên mẫu trên dữ liệu mô phỏng chứ chưa tích hợp luồng ERP thời gian thực từ doanh nghiệp thật.
3. **Bằng chứng trong khóa luận:** Phần I (tr. 1–2), Chương 2 (`Mục 2.1–2.2`, tr. 24–28), Chương 3 (`Mục 3.6`, `Bảng 3.23`, `Hình 3.5–3.6`, tr. 58–60).
4. **Cách trả lời sai cần tránh:** Không được nói "hệ thống đã vận hành như Digital Twin doanh nghiệp thật" hay "thay thế hoàn toàn ERP/WMS thực tế".

### Câu 2. Đề tài không có dữ liệu bán lẻ thật của doanh nghiệp Việt Nam; vậy căn cứ nào để hội đồng tin các kết quả dự báo và tối ưu là có giá trị khoa học?
1. **Vì sao hội đồng hỏi:** Điểm yếu phổ biến nhất của đề tài mô phỏng là "tự sinh dữ liệu rồi tự chấm điểm cao".
2. **Câu trả lời gợi ý:** Đồ án chủ động tách bạch **hai tầng kiểm chứng**: (i) toàn bộ mô hình dự báo, khử kiểm duyệt hết hàng và khoảng bất định CQR được kiểm chứng trên **ba bộ dữ liệu công khai độc lập** (FreshRetailNet-50K, UCI Online Retail II và M5/chuỗi thực) kèm đối chứng thống kê; (ii) riêng kịch bản tối ưu tồn kho đa chi nhánh, dòng tiền và trợ lý AI nội bộ buộc phải dùng dữ liệu mô phỏng chuẩn kế toán kép vì không có bộ dữ liệu công khai nào chứa đủ cả hóa đơn, lô FEFO, công nợ, nhật ký nợ–có và câu hỏi tiếng Việt đa lượt. Nhờ tách bạch này, đồ án không dùng dữ liệu tự sinh để kết luận về năng lực dự báo.
3. **Bằng chứng trong khóa luận:** Tóm tắt (tr. iv), Phần III (`Bảng III.1`, tr. 10–11), Chương 3 (`Mục 3.1–3.3`, tr. 36–44), Phần V (`Mục 1–2`, tr. 69–71).
4. **Cách trả lời sai cần tránh:** Không trả lời kiểu "dữ liệu mô phỏng giống 100% thực tế Việt Nam nên kết quả đương nhiên đúng ngoài đời".

### Câu 3. Làm sao chứng minh thuật toán khử kiểm duyệt hết hàng phục hồi đúng nhu cầu bị ẩn thay vì đoán bừa?
1. **Vì sao hội đồng hỏi:** Khi cửa hàng hết hàng giữa ngày, nhu cầu thực bị mất không bao giờ được ghi nhận trong sổ bán hàng thực.
2. **Câu trả lời gợi ý:** Thay vì chỉ so khớp gián tiếp qua WAPE của mô hình sau đó, đồ án thực hiện thí nghiệm **che khuất giờ thực có kiểm chứng (Controlled Stockout Censoring)** trên **1.504 ngày còn hàng hoàn toàn** của FreshRetailNet-50K. Doanh số đầy đủ trong các ngày này được giữ làm giá trị chuẩn đối chứng (ground truth), sau đó chủ động cắt bỏ dữ liệu 1–6 giờ cuối hoặc giờ cao điểm (`S1–S5`) rồi đo sai số phục hồi trực tiếp. Kết quả cho thấy bộ ước lượng co rút dùng thông tin quá khứ đạt WAPE phục hồi `3,04%–8,25%` ở kịch bản `S2–S5`, vượt có ý nghĩa thống kê các mốc cơ sở thô (`p_Holm <= 0,0026`); kết quả này thuộc giao thức che khuất có kiểm soát, không phải nhận diện tác động nhân quả trong vận hành thực.
3. **Bằng chứng trong khóa luận:** Chương 1 (`Mục 1.2.2`, Phương trình `(1.4)–(1.6)`), Chương 3 (`Mục 3.1.2`, `Bảng 3.3`), `docs/EXPERIMENT-FRESHRETAILNET-RIGOR-V6.json`.
4. **Cách trả lời sai cần tránh:** Không trả lời chung chung "vì WAPE dự báo ngày mai thấp hơn" và không tự nhận kết quả áp dụng không điều kiện cho mọi mặt hàng bán chậm.

### Câu 4. Tại sao lại chọn mô hình lai Panel–ETS làm mô hình chính thay vì dùng mô hình học sâu phức tạp như Transformer hay PatchTST?
1. **Vì sao hội đồng hỏi:** Hội đồng AI thường thắc mắc tại sao đề tài dùng mô hình tuyến tính toàn cục + ETS thay vì Deep Learning.
2. **Câu trả lời gợi ý:** Có ba lý do thực chứng và kỹ thuật: (i) trên 5 cửa sổ gốc trượt độc lập của FreshRetailNet-50K (`N = 1.750` quan sát đánh giá), **Panel–ETS** đạt WAPE trung bình thấp nhất (`11,85% ± 2,36%`), vượt trội có ý nghĩa trước Panel L2 (`12,88%`, `p_Holm = 4,94 × 10^-6`) và Panel L1; (ii) hệ thống đòi hỏi chạy mô phỏng "nếu–thì" tương tác trực tuyến trên Web dưới 1 giây kèm tính minh bạch hệ số cho người quản trị (khác với hộp đen); và (iii) kiến trúc vẫn đối chứng đầy đủ 9 mô hình nền (`Seasonal Naive`, `ETS`, `Croston–SBA`, `Panel L1/L2`, `LightGBM`, `Tweedie`...) chứ không mặc định chọn một mô hình duy nhất.
3. **Bằng chứng trong khóa luận:** Chương 1 (`Mục 1.2.1–1.2.3`), Chương 3 (`Mục 3.1.1–3.1.3`, `Bảng 3.4`), Phần V (Câu hỏi 1, tr. 69).
4. **Cách trả lời sai cần tránh:** Không khẳng định "Panel–ETS luôn thắng mọi mô hình Deep Learning trên mọi tập dữ liệu" hoặc "Panel L2 kém ở mọi lát cắt" (vì ở lát cắt 7 ngày ban đầu Panel L2 từng đạt `10,44%` vs `10,51%` của Panel–ETS).

### Câu 5. Tại sao mục tiêu CQR là 90% nhưng thực nghiệm toàn kỳ chỉ đạt 88,74%? Vậy CQR có bị sai công thức không?
1. **Vì sao hội đồng hỏi:** Khi lý thuyết conformal hứa hẹn `>= 1 - alpha = 90%`, kết quả thực tế thấp hơn mục tiêu 1,26 điểm phần trăm dễ bị soi là lỗi cài đặt.
2. **Câu trả lời gợi ý:** Đây không phải lỗi cài đặt mà là bằng chứng trung thực về **điều kiện biên lý thuyết**: (i) định lý Split Conformal giả định dữ liệu khả hoán (exchangeable), trong khi chuỗi thời gian bán lẻ có tự tương quan theo ngày và theo sản phẩm nên bảo đảm `90%` là bảo đảm biên lý thuyết theo giả định khả hoán, không phải bất biến tuyệt đối mọi cửa sổ thực nghiệm; (ii) quan trọng hơn, khi không tách mẫu nghiêm ngặt mà **huấn luyện lại mô hình sau hiệu chuẩn**, độ bao phủ sụt xuống `83,14% ± 18,03%`, chứng minh quy trình tách mẫu nghiêm ngặt đã giúp giữ độ bao phủ ổn định ở `88,74%` toàn kỳ (`95%` KTC phân cụm `[86,69%; 90,69%]`, còn ngày còn hàng đạt `91,03%`).
3. **Bằng chứng trong khóa luận:** Chương 1 (`Mục 1.2.4`, Phương trình `(1.10)`), Chương 3 (`Mục 3.1.3`, `Bảng 3.5`), Phần V (tr. 69).
4. **Cách trả lời sai cần tránh:** Không bao giờ nói "CQR đảm bảo bao phủ tuyệt đối 90% trong mọi trường hợp".

### Câu 6. Trong Bảng 3.13, trần FEFO 60% tốt hơn 65% trên cả lợi nhuận và CVaR, tại sao hệ thống mặc định vẫn cấu hình 65%?
1. **Vì sao hội đồng hỏi:** Đây là điểm mâu thuẫn kinh điển giữa tham số thiết kế ban đầu và kết quả phân tích độ nhạy mới bổ sung.
2. **Câu trả lời gợi ý:** Mã vận hành hiện đặt tham số mặc định `tau = 65%` vòng đời (`H_max = max(5, floor(0,65 * L_shelf))`) trong khi tài liệu ban đầu chưa ghi nhận căn cứ định lượng cho mức mặc định này. Thí nghiệm độ nhạy bổ sung ở `50%–100%` trên hai mặt hàng theo chu kỳ rà soát tuần cho thấy `tau = 60%` **đứng đầu 5/6 tiêu chí và chi phối `65%`** trên toàn bộ chỉ tiêu lợi nhuận và `CVaR` được báo cáo (không tạo biên đánh đổi Pareto giữa 60% và 65%). Khóa luận không quy kết mặc định `65%` cho một lợi thế chưa kiểm chứng, ghi nhận kết quả ủng hộ `60%` trong cấu hình hai mặt hàng theo tuần nhưng chưa xác lập ngưỡng phổ quát cho mọi chu kỳ và danh mục hàng khác.
3. **Bằng chứng trong khóa luận:** Chương 1 (`Mục 1.3`, Phương trình `(1.13)–(1.16)`), Chương 3 (`Bảng 3.12–3.13`), Phần V (Câu hỏi 2, tr. 69).
4. **Cách trả lời sai cần tránh:** Tuyệt đối không nói lại câu sai cũ rằng "60%–65% là đường biên tối ưu Pareto".

### Câu 7. Công thức đặt hàng theo bội số kiện m_pack làm tròn lên: liệu có gây dư thừa và tăng hàng hủy ở mặt hàng bán chậm?
1. **Vì sao hội đồng hỏi:** Bản cũ làm tròn xuống gây thiếu hàng; bản mới chuyển sang làm tròn lên nên hội đồng sẽ hỏi chiều ngược lại.
2. **Câu trả lời gợi ý:** Đúng là làm tròn lên (`ceil`) theo kiện `m_pack` giải quyết rủi ro đặt bằng 0 khi lượng thiếu nhỏ hơn 1 kiện, nhưng tạo ra đánh đổi làm tăng nhẹ tồn kho cận hạn nếu quy cách kiện quá lớn so với tốc độ bán ngày. Chính vì vậy đồ án gắn thêm **trần cắt FEFO (`H_max`)** và thực nghiệm riêng biệt kịch bản kích thước kiện `m_pack = 6..48`: kết quả cho thấy tối ưu kiện rời rạc vẫn giữ lợi ích bảo vệ rủi ro đuôi (`CVaR_3%` dương `+17,79` triệu so với `-9,16` triệu của quy tắc 21 ngày trên 1.000 kịch bản ghép cặp), miễn là không đặt vượt trần FEFO.
3. **Bằng chứng trong khóa luận:** Chương 1 (`Phương trình (1.16)`), Chương 3 (`Mục 3.2.2`, `Bảng 3.12–3.13`), Chương 4 (`Hình 3.6`).
4. **Cách trả lời sai cần tránh:** Không nói "làm tròn lên giải quyết triệt để mọi rủi ro tồn kho mà không có tác dụng phụ".

### Câu 8. Khi đánh giá mô hình khách hàng, Gamma–Gamma chỉ cải thiện 4,45 VND so với trung bình chi tiêu cá nhân. Vậy đưa Gamma–Gamma vào hệ thống có thực sự cần thiết?
1. **Vì sao hội đồng hỏi:** Đưa mô hình xác suất phức tạp mà gần như hòa với trung bình cá nhân rất dễ bị hỏi về tính hữu dụng.
2. **Câu trả lời gợi ý:** Thực nghiệm tách bạch rất rõ giá trị của **hai mô hình**: (i) **BG/NBD** đóng góp giá trị thực chứng lớn, đạt `ROC-AUC = 0,9896` ở dự báo trạng thái sống/rời bỏ và giảm `60%` MAE toàn tập (`31,0%` khi lọc riêng nhóm hoạt động `Q2–Q4`) về số lượt mua lại; (ii) **Gamma–Gamma** giảm `16,0%` MAE so với trung bình toàn cục, nhưng khi so với trung bình chi tiêu lịch sử của chính từng khách hàng trên cửa sổ **CLV 90 ngày (`CLV_90d`)**, mức chênh lệch chỉ là `4,45 VND` do phương sai giá trị giỏ hàng giữa các lần mua tương đối ổn định. Khóa luận giữ Gamma–Gamma như một thành phần chuẩn thống kê trong chuỗi `BG/NBD + Gamma–Gamma` để sẵn sàng khi biên độ giỏ hàng phân hóa mạnh hơn, nhưng báo cáo thẳng kết quả hòa vốn thực dụng này làm bài học đánh giá mô hình.
3. **Bằng chứng trong khóa luận:** Tóm tắt (tr. iv), Chương 1 (`Mục 1.4`), Chương 3 (`Mục 3.3.1–3.3.2`), Phần V (Câu hỏi 2).
4. **Cách trả lời sai cần tránh:** Không bao giờ gộp chung rằng "BG/NBD và Gamma–Gamma cùng giảm 60% sai số dự báo lượt mua lại".

### Câu 9. Trợ lý AI sử dụng Text-to-SQL với LLM cục bộ (Qwen2.5-7B), làm sao đảm bảo AI không bịa số liệu tài chính hoặc xóa dữ liệu?
1. **Vì sao hội đồng hỏi:** Doanh nghiệp không thể giao báo cáo doanh thu cho một chatbot có xác suất hallucination.
2. **Câu trả lời gợi ý:** Hệ thống dùng **kiến trúc lai ba luồng phòng thủ nhiều tầng** chứ không để SLM tự trả lời hay sinh SQL tự do hoàn toàn: (i) **24 công cụ phân tích đơn định** xử lý các bài toán chuẩn; (ii) **BM25 cấu trúc** truy xuất tài liệu tri thức nội bộ (`Hit@1 = 75%`, `Recall@4 = 95%`); (iii) nhánh SQL phải đi qua tiền lọc từ vựng, bộ kiểm tra AST (`sqlglot`, trung bình `0,42 ms`, `p95 = 0,44 ms`) ép chỉ được `SELECT` và cấm lệnh ghi (`INSERT/UPDATE/DELETE/DDL`), cơ chế xác nhận người dùng trước khi chạy trên tài khoản CSDL **chỉ đọc (read-only)** gắn ảnh chụp MVCC nhất quán. Bằng chứng thực nghiệm là khi kiểm tra **ablation 50 câu**, SLM thuần chỉ đạt `1/50 (2,0%)` (và `0/30` SQL), nhưng kiến trúc lai đạt `50/50` kèm `0` lỗi bịa số trên 50 câu holdout đối chiếu sổ cái trực tiếp.
3. **Bằng chứng trong khóa luận:** Chương 2 (`Mục 2.3`, `Hình 2.7–2.8`), Chương 3 (`Bảng 3.18`, `Bảng 3.21`), Chương 4 (`Bảng 4.1`).
4. **Cách trả lời sai cần tránh:** Không tuyên bố "hệ thống an toàn tuyệt đối trước mọi cuộc tấn công" hoặc "Text-to-SQL đạt 100% trên mọi câu hỏi tiếng Việt ngoài miền".

### Câu 10. Ở V6 hội thoại đa lượt chỉ đạt 28/40 (70%), bạn đã sửa gì ở V7 để lên 40/40 (S4) và 39/40 (bộ chuẩn khóa)?
1. **Vì sao hội đồng hỏi:** Kiểm tra xem nâng cấp V7 là sửa thuật toán thực sự hay chỉ "học tủ" 12 câu bị sai.
2. **Câu trả lời gợi ý:** Nguyên nhân thất bại ở V6 là bộ nhớ phiên nối ghép chuỗi văn bản thô: khi người dùng đổi chiều đột ngột ở lượt 3–4 (ví dụ *"Chuyển sang lợi nhuận gộp"*), hệ thống đánh rơi bộ lọc chi nhánh/kênh ở lượt trước. Ở V7, đồ án xây dựng **bộ nhớ trạng thái có cấu trúc `ConversationState`** phân biệt 4 phép chuyển tiếp `INIT / UPDATE / ADD / RESET` được bảo vệ bằng khóa `RLock`, kết hợp lịch sử chỉ tiêu kép và cơ chế hỏi lại an toàn khi mơ hồ (`6/6`). Để chứng minh không học tủ trên tập `S4` cũ, đồ án khóa trước bằng **SHA-256** một **bộ chuẩn hội thoại độc lập hoàn toàn (`BENCHMARK-MULTITURN-V7-LOCKED.json`)** trước khi đánh giá và đạt `39/40` lượt (`97,50%`), `7/8` chuỗi đúng trọn vẹn và `12/12` tình huống rủi ro/16 luồng đồng thời.
3. **Bằng chứng trong khóa luận:** Chương 1 (Phương trình `(1.27)`), Chương 2 (`Mục 2.3.3`), Chương 3 (`Mục 3.5.2–3.5.3`, `Bảng 3.18–3.20`).
4. **Cách trả lời sai cần tránh:** Không giấu ca lỗi duy nhất `V7_MT_05` trên bộ khóa V7; hãy giải thích rõ `V7_MT_05` đã giữ đủ 6 điều kiện nhưng sinh SQL sai cấp `GROUP BY` (`master.stores` thay vì `master.products`).

### Câu 11. Làm sao khẳng định Snapshot MVCC và bộ đồng bộ đảm bảo không bao giờ lệch số giữa Dashboard và Chatbot?
1. **Vì sao hội đồng hỏi:** Người phản biện tinh ý sẽ thấy Dashboard đọc bảng rollup tổng hợp (`dashboard_cache`) còn Chatbot đôi khi truy vấn bảng giao dịch gốc.
2. **Câu trả lời gợi ý:** Thực chất không nên nói là "không bao giờ lệch trong mọi mili-giây", mà đúng như Chương 2 và Chương 3 phân tích: hai kênh đồng bộ cùng **mốc thời gian dữ liệu đã chốt (checkpoint-bounded consistency)** và truy vấn read-only dưới ảnh chụp giao dịch **MVCC Snapshot** của PostgreSQL, kết hợp Singleflight/cache khóa theo phiên bản snapshot. Nhờ vậy, khi chạy đối chiếu số học **50 câu holdout** trực tiếp với sổ cái PostgreSQL gốc (`EXPERIMENT-CHATBOT-50-HOLDOUT.json`), **30/30 câu SQL** khớp đúng giá trị hiển thị, không gặp sai lệch do giao dịch đang dở dang ở trạng thái `committed` từng phần.
3. **Bằng chứng trong khóa luận:** Chương 2 (`Mục 2.2.2`), Chương 3 (`Mục 3.5.1`), Chương 4 (`Bảng 4.1`), Phụ lục B (`EXPERIMENT-CHATBOT-50-HOLDOUT.json`).
4. **Cách trả lời sai cần tránh:** Không nói "MVCC giải quyết toàn bộ khác biệt định nghĩa kinh doanh giữa mọi bảng".

### Câu 12. Thử nghiệm 5.000 yêu cầu HTTP và 1.500 kịch bản áp lực: cụ thể máy chủ chịu được bao nhiêu người dùng đồng thời thực sự?
1. **Vì sao hội đồng hỏi:** Nhiều sinh viên đánh đồng `5.000 yêu cầu` hoặc `64 luồng trong phòng lab` thành "hệ thống phục vụ 5.000 người dùng thực".
2. **Câu trả lời gợi ý:** Cần tách rạch ròi ba bài đo: (i) **bộ áp lực 1.500 kịch bản** (V6) đo ổn định nghiệp vụ qua 8 nhóm với `p50 = 113,4 ms`, `p95 = 1.244,3 ms`, `p99 = 2.016,2 ms`; (ii) **đột biến đệm 32 luồng** đo 160 yêu cầu ngắn có tỷ lệ trúng cache cao (`p50 = 63,7 ms`, `p95 = 179,4 ms`); và (iii) **ma trận tải 5.000 yêu cầu HTTP** trải qua **5 mức đồng thời từ 1 đến 64 luồng** (`1, 8, 16, 32, 64`), đạt `0,0%` lỗi kết nối HTTP và thông lượng tới `59,6 req/s` (`p50 = 15,5–852,0 ms`, `p95 = 292,4–2.009,4 ms`). Lưu ý quan trọng: đây là độ ổn định giao thức HTTP và bộ đệm trên 1 máy chủ cục bộ; nếu các truy vấn đều rơi xuống LLM CPU chưa cache đồng thời ở mức cao thì độ trễ sinh văn bản sẽ tăng theo hàng đợi SLM.
3. **Bằng chứng trong khóa luận:** Tóm tắt (tr. iv), Chương 4 (`Mục 4.2–4.3`, `Bảng 4.1`, `Bảng 4.4`, `Hình 4.1`).
4. **Cách trả lời sai cần tránh:** Tuyệt đối không nói "phục vụ 5.000 người dùng đồng thời dưới 0,18 giây".

### Câu 13. Tại sao khi chạy lại bộ áp lực 1.500 kịch bản V5 trên mã nguồn V7 lại có 4 ca sai khác (`1.496/1.500`)? Có phải V7 làm hỏng tính năng cũ?
1. **Vì sao hội đồng hỏi:** Bất kỳ sự sụt giảm nào từ `1.500/1.500` xuống `1.496/1.500` trong ghi chú `Bảng 4.1` đều sẽ bị hỏi.
2. **Câu trả lời gợi ý:** Đây không phải lỗi hồi quy của V7 làm sai kết quả tài chính, mà là **lệch bộ kỳ vọng kiểm thử cũ (test fixture drift)** của 4 mã ca cũ thiết kế từ V5 (`G5-108`, `G6-135`, `G6-141`, `G6-187`) trước khi hệ thống nâng cấp định nghĩa trừ trả hàng/công nợ và cơ chế xác nhận phiên ở V5/V6. Bộ `220/220` kiểm thử đơn vị và tích hợp mới trên V7 vẫn đạt `100%`, và `S1–S4` đạt `180/180` sau cập nhật chuẩn.
3. **Bằng chứng trong khóa luận:** Chương 4 (`Bảng 4.1`, chú thích `b`, tr. 63).
4. **Cách trả lời sai cần tránh:** Không giấu chi tiết `1.496/1.500` hoặc nói đổ lỗi cho lỗi mạng ngẫu nhiên.

### Câu 14. Tuyên bố tuân thủ Luật Bảo vệ dữ liệu cá nhân 91/2025/QH15 và WCAG 2.1 AA trong đồ án thực chất kiểm tra tới mức nào?
1. **Vì sao hội đồng hỏi:** Các từ "tuân thủ luật" hay "đạt chuẩn WCAG" rất rộng so với phạm vi đồ án đại học.
2. **Câu trả lời gợi ý:** Đồ án giới hạn phát biểu đúng phạm vi đã kiểm chứng: (i) về pháp lý dữ liệu, đồ án tham chiếu nguyên tắc thu thập tối thiểu và ẩn danh hóa của Luật `91/2025/QH15` và Nghị định `356/2025/NĐ-CP` tại **tầng hiển thị UI/phản hồi người dùng** (không ghi dữ liệu định danh cá nhân hay nội dung hỏi đáp vào log phản hồi, tự dọn sau 90 ngày), chứ không tuyên bố đạt chứng nhận tuân thủ tổ chức toàn diện; (ii) về khả năng tiếp cận, đồ án kiểm toán bằng script **16 cặp màu chữ/nền cốt lõi** đạt ngưỡng tương phản **WCAG 2.1 AA**, không tuyên bố kiểm định toàn bộ tiêu chuẩn khuyết tật hay trình đọc màn hình WAI-ARIA.
3. **Bằng chứng trong khóa luận:** Tóm tắt (tr. iv), Chương 4 (`Mục 4.4`, `Bảng 4.1`, tr. 66), Phần V (`Mục 2`, Hạn chế thứ 6).
4. **Cách trả lời sai cần tránh:** Không nói "hệ thống hoàn toàn tuân thủ Luật 91/2025 và đạt trọn chuẩn WCAG 2.1".

### Câu 15. Khi đối chiếu số liệu trong bản báo cáo, có chỗ ghi giao dịch tới `05/12/2026`, mốc `06/12/2026`, còn ảnh chụp giao diện lại ghi `10/12/2026`. Giải thích sự khác nhau này thế nào?
1. **Vì sao hội đồng hỏi:** Hội đồng rất nhạy với việc ngày trên hình khác ngày trong bảng số liệu.
2. **Câu trả lời gợi ý:** Đây là hệ quả của **lịch sử mô phỏng lũy tiến (rolling simulation)**: bộ bảng đối chiếu thực nghiệm cố định (`Bảng 3.23`) được khóa tại lát cắt chuẩn `06/12/2026` (sau `1.800` ngày giao dịch hoàn chỉnh `01/01/2022–05/12/2026`) để giữ nguyên toàn bộ kết quả kiểm thử so sánh; trong khi ở vòng hoàn thiện V8 ngày `10/12/2026`, bộ mô phỏng tiếp tục chạy thêm các ngày tới mốc đồng bộ `10/12/2026` và giao diện được đồng bộ hóa thuật ngữ tiếng Việt, nên `Hình 3.5–3.6` phản ánh đúng trạng thái phần mềm sống cuối cùng tại `10/12/2026 12:13 ICT`. Khóa luận đã ghi chú rõ sự khác biệt hai lát cắt này ngay dưới chú thích `Hình 3.5` và `Bảng 3.23`.
3. **Bằng chứng trong khóa luận:** Phần III (`Mục 2`), Chương 3 (`Mục 3.6`, `Bảng 3.23`, chú thích `Hình 3.5`, tr. 58–60).
4. **Cách trả lời sai cần tránh:** Không nói rằng "do lỗi hiển thị ngày hệ thống" hay cố sửa bằng tay số trên ảnh chụp.

### Câu 16. Trọng tâm đóng góp thực sự của khóa luận nằm ở thuật toán mới hay ở kỹ nghệ tích hợp?
1. **Vì sao hội đồng hỏi:** Xác định đúng vị trí công trình trong ngành Khoa học dữ liệu & Trí tuệ nhân tạo.
2. **Câu trả lời gợi ý:** Khóa luận **không** tuyên bố phát minh định lý toán học hay kiến trúc LLM mới từ đầu. Đóng góp cốt lõi nằm ở **tích hợp có kiểm chứng định lượng** trên ba phương diện: (i) thiết kế đường ống thực nghiệm đánh giá công bằng cho dữ liệu bán lẻ có kiểm duyệt hết hàng và khoảng bất định CQR tách mẫu; (ii) ràng buộc tối ưu tồn kho Newsvendor dưới trần hạn dùng FEFO và bội số kiện gắn rủi ro đuôi `CVaR`; và (iii) kiến trúc trợ lý phân tích lai có bộ nhớ trạng thái đa lượt `ConversationState` kết hợp AST `sqlglot` và đối chiếu sổ cái 63/63 bất biến.
3. **Bằng chứng trong khóa luận:** Phần V (`Mục 1`, tr. 69–71), Chương 1 (`Cơ sở lý thuyết và mô hình toán học của hệ thống`).
4. **Cách trả lời sai cần tránh:** Không nhận vơ các mô hình kinh điển (`ETS`, `Croston`, `CQR`, `BG/NBD`, `Gamma–Gamma`, `BM25`) là do mình phát minh.

### Câu 17. Tại sao 15 câu hỏi ngoài khung (`OOT01–15`) không đạt từ chối 100% ở V5, và V7 xử lý bài toán này ra sao?
1. **Vì sao hội đồng hỏi:** Kiểm tra khả năng tự nhận biết giới hạn tri thức của AI (abstain/rejection).
2. **Câu trả lời gợi ý:** Tại mốc cơ sở V5 (`Bảng 3.22`), 15 câu liên bảng phức hợp ngoài khung đạt `15/15` an toàn thực thi (không sập máy chủ, không bịa số), `8/15 (53,3%)` từ chối hoặc hỏi lại đúng biên, nhưng còn `6/15 (40,0%)` tự hạ cấp xuống công cụ đơn định gần nhất và `1/15 (6,7%, OOT08)` qua được kiểm tra cú pháp AST nhưng thiếu chiều lọc. Khắc phục điểm yếu đó ở V6–V7, hệ thống bổ sung bộ chặn tiền lọc miền ngoài (như cổ phiếu/ESG) và cơ chế hỏi lại có điều kiện trong `ConversationState`: kết quả trên bộ `S5` (`N = 35`) tăng từ `33/35` lên `35/35`, và trên bộ chuẩn khóa V7 đạt `6/6` tình huống hỏi lại an toàn.
3. **Bằng chứng trong khóa luận:** Chương 3 (`Bảng 3.18`, `Bảng 3.19`, `Bảng 3.22`, tr. 55–58).
4. **Cách trả lời sai cần tránh:** Không nói "hệ thống đã từ chối 100% mọi câu hỏi ngoài miền có thể có của con người".

### Câu 18. Nếu khách hàng không đồng ý cho phép lưu câu hỏi của họ lên LLM đám mây, hệ thống này có chạy ngoại tuyến hoàn toàn được không?
1. **Vì sao hội đồng hỏi:** Rất thực tế cho bài toán bảo mật dữ liệu bán lẻ tại Việt Nam.
2. **Câu trả lời gợi ý:** Có, toàn bộ luồng suy luận ngôn ngữ sử dụng **Ollama cục bộ** chạy `Qwen2.5-7B-Instruct` lượng tử hóa (`eos-copilot:latest`, `Q4_K_M`) kèm nhánh dự phòng `24 công cụ đơn định` và `BM25` chạy trên CPU ngay cả khi mô hình ngôn ngữ tắt hoặc gặp sự cố (`Circuit Breaker`), hoàn toàn không gửi dữ liệu giao dịch ra API đám mây bên ngoài.
3. **Bằng chứng trong khóa luận:** Chương 2 (`Mục 2.3.1`), Phụ lục A (`Mục A.1`, tr. 78).
4. **Cách trả lời sai cần tránh:** Không nói "bắt buộc phải có OpenAI/Gemini API mới chạy được trợ lý".

### Câu 19. Demo trực tuyến trên GitHub Pages và hệ thống Full Stack cục bộ khác nhau ở điểm nào? Hội đồng bấm thử trên web có bị lệch không?
1. **Vì sao hội đồng hỏi:** Người dùng mở link GitHub Pages trong `Phụ lục A` có thể hỏi tại sao giao diện báo chế độ tĩnh.
2. **Câu trả lời gợi ý:** Link GitHub Pages (`https://dantq.github.io/business-digital-twin/`) là bản **trình diễn giao diện tĩnh (Static Snapshot Showcase)** đóng gói kết quả chuẩn hóa để xem trực tiếp trên trình duyệt mà không cần dựng PostgreSQL hay Ollama; khi đặt câu hỏi ngoài danh sách gợi ý/kịch bản tiền kiểm chứng, giao diện minh bạch thông báo giới hạn tĩnh. Còn toàn bộ năng lực truy vấn SQL tự do, chạy mô phỏng what-if và trợ lý đa lượt `ConversationState` hoạt động đầy đủ tại máy cục bộ qua `start-analytics.bat` (hoặc qua đường hầm bảo mật khi trình diễn live).
3. **Bằng chứng trong khóa luận:** Phụ lục A (`Mục A.1`, tr. 78), `README.md`, mã nguồn `src/retail_app/static/`.
4. **Cách trả lời sai cần tránh:** Không mập mờ khiến hội đồng tưởng GitHub Pages đang kết nối trực tiếp với PostgreSQL 34 triệu dòng hay Ollama.

### Câu 20. Nếu chỉ chọn một điểm bạn hài lòng nhất và một điểm cần làm tiếp ngay sau tốt nghiệp, bạn chọn gì?
1. **Vì sao hội đồng hỏi:** Đánh giá độ chín chắn nghiên cứu và tầm nhìn kỹ sư của sinh viên.
2. **Câu trả lời gợi ý:** Điểm hài lòng nhất là **tính truy vết và trung thực thực nghiệm**: từ mã băm `SHA-256` khóa bộ chuẩn trước khi đánh giá (`REPRODUCIBILITY-MANIFEST-V8.json` & `BENCHMARK-MULTITURN-V7-LOCKED.json`) tới việc giữ nguyên các hạn chế như Gamma–Gamma hòa `4,45 VND` hay `V7_MT_05`. Điểm muốn ưu tiên cải thiện tiếp là mở rộng bộ kiểm chứng đa lượt trên gán nhãn độc lập ngoài nhóm tác giả và sửa lỗi sinh `GROUP BY` cấp sản phẩm ở những truy vấn đối sánh hai kỳ đa chiều như `V7_MT_05`.
3. **Bằng chứng trong khóa luận:** Phần V (`Mục 2–3`, tr. 70–72), Phụ lục B (`Bảng B.1`).
4. **Cách trả lời sai cần tránh:** Không trả lời sáo rỗng kiểu "em muốn thêm nhiều tính năng AI hơn nữa" mà không gắn với hạn chế đã chỉ ra.

---

## PHẦN II — 10 CÂU HỎI CHUYÊN SÂU PHƯƠNG PHÁP & ĐỊNH LƯỢNG (CÂU 21–30)

### Câu 21. Cơ sở toán học của bộ ước lượng co rút dùng thông tin quá khứ trong khử kiểm duyệt hết hàng là gì? Co rút về đâu?
1. **Vì sao hội đồng hỏi:** Kiểm tra hiểu sâu công thức co rút ở Chương 1 (`Mục 1.2.2`) và tránh nhầm lẫn với suy diễn nhân quả thống kê.
2. **Câu trả lời gợi ý:** Khi số giờ hết hàng $h_{i,t}^{\text{oos}} > 0$ trong khung $16$ giờ mở cửa, phép ngoại suy tuyến tính thuần túy theo tỷ lệ giờ $\tilde{D}_{i,t} = y_{i,t}/\max(0{,}25;\; 1 - h_{i,t}^{\text{oos}}/16)$ khuếch đại nhiễu rất mạnh nếu kệ đứt nhiều giờ. Bộ ước lượng co rút kết hợp lồi giữa $\tilde{D}_{i,t}$ và trung vị quá khứ $M_{i,t}^{\text{wd}}$ của tối đa $8$ ngày đủ hàng cùng thứ liền trước theo trọng số $\lambda = \min(0{,}85;\; h_{i,t}^{\text{oos}}/16)$: $\hat{D}_{i,t} = \max\bigl(y_{i,t},\; (1-\lambda)\tilde{D}_{i,t} + \lambda M_{i,t}^{\text{wd}}\bigr)$. Đây là phép co rút thuần túy **không nhìn trước tương lai (past-only)**, không phải mô hình đồ thị nhân quả Pearl xử lý thiên lệch chọn mẫu nội sinh.
3. **Bằng chứng trong khóa luận:** Chương 1 (`Mục 1.2.2`, Phương trình `(1.4)–(1.6)`), Chương 3 (`Bảng 3.3`).
4. **Cách trả lời sai cần tránh:** Không chém gió rằng đây là `Do-calculus` hay `Double Machine Learning` khi công thức là shrinkage theo trọng số thời lượng khả dụng.

### Câu 22. Giải thích vì sao lại tách riêng đánh giá CQR cho nhóm ngày còn hàng (`91,03%`) và toàn kỳ (`88,74%`)?
1. **Vì sao hội đồng hỏi:** Kiểm tra sự nhất quán giữa khử kiểm duyệt và đánh giá khoảng dự báo.
2. **Câu trả lời gợi ý:** Trên ngày có hết hàng, giá trị quan sát thô đã bị cắt ngọn nên so sánh khoảng dự báo nhu cầu ẩn với doanh số bị kiểm duyệt tạo lệch khái niệm. Do đó, khóa luận báo cáo song song: (i) **toàn kỳ** (`88,74%`) để phản ánh đúng áp lực chuỗi thời gian thực tế, kèm **khoảng tin cậy bootstrap phân cụm `[86,69%; 90,69%]`** vì các ngày không độc lập i.i.d.; và (ii) **nhóm ngày còn hàng hoàn toàn** (`91,03%`) nơi nhu cầu quan sát chính là nhu cầu thật. Đồng thời luôn đối chiếu **Coverage đi kèm độ rộng MPIW** để tránh tăng độ rộng vô nghĩa.
3. **Bằng chứng trong khóa luận:** Chương 1 (`Phương trình (1.10)–(1.11)`), Chương 3 (`Mục 3.1.3`, `Bảng 3.5`).
4. **Cách trả lời sai cần tránh:** Không báo cáo Coverage mà bỏ quên MPIW hoặc coi mọi ngày trong chuỗi thời gian là mẫu i.i.d. độc lập.

### Câu 23. Tại sao lại đánh giá dự báo theo 5 cửa sổ gốc trượt (rolling-origin) thay vì K-fold cross-validation?
1. **Vì sao hội đồng hỏi:** Câu hỏi kinh điển về kỷ luật chống rò rỉ thời gian.
2. **Câu trả lời gợi ý:** K-fold ngẫu nhiên phá vỡ trật tự nhân quả thời gian, dùng tương lai dự báo quá khứ gây rò rỉ dữ liệu (data leakage). **5 cửa sổ gốc trượt (expanding/rolling-origin)** đảm bảo tại mọi bước $t$, mô hình chỉ nhìn dữ liệu $\le t$ và dự báo trước $7$ ngày tiếp theo trên `50` chuỗi (`5 × 50 × 7 = 1.750` quan sát), cho phép đo cả trung bình lẫn phương sai sai số qua các giai đoạn thị trường khác nhau và kiểm định `Wilcoxon–Holm` công bằng.
3. **Bằng chứng trong khóa luận:** Phần III (`Mục 3`), Chương 3 (`Mục 3.1.1`, `Bảng 3.4`), `EXPERIMENT-FRESHRETAILNET-RIGOR-V6.json`.
4. **Cách trả lời sai cần tránh:** Không nói "K-fold chậm hơn nên dùng rolling-origin".

### Câu 24. Tại sao hàm mất mát $L_1$ thất bại trên nhóm sản phẩm bán chậm / đuôi dài (nhiều số 0)?
1. **Vì sao hội đồng hỏi:** Trong Bảng 3.5 / Tiểu kết Chương 3 có kết luận định lượng quan trọng này.
2. **Câu trả lời gợi ý:** Với phân phối có trên **55% số ngày bằng 0** (nhu cầu ngắt quãng — intermittent demand), điểm tối thiểu hóa hàm mất mát $L_1$ chính là **trung vị có điều kiện (median)**. Khi xác suất bằng 0 vượt quá 50%, trung vị bị ghim đúng bằng **0**, khiến mô hình dự báo gần như toàn số 0 (độ lệch âm nặng, bỏ sót toàn bộ các phiên mua đột biến), dù MAE bề ngoài trông thấp. Do đó nhóm sản phẩm bán chậm cần `Croston–SBA` hoặc hồi quy phân phối `Tweedie` / mất mát $L_2$.
3. **Bằng chứng trong khóa luận:** Chương 1 (`Mục 1.2.3`), Chương 3 (`Mục 3.1.4`, `Bảng 3.5` và `Mục 3.7`, tr. 60).
4. **Cách trả lời sai cần tránh:** Không giải thích mơ hồ rằng "hàm L1 bị underfitting do học ít vòng".

### Câu 25. Trong tối ưu tồn kho Newsvendor, tại sao không dùng phân phối chuẩn mà dùng phân vị thực nghiệm / hợp nhất với chi phí lưu kho, hủy hàng và thiếu hàng bất đối xứng?
1. **Vì sao hội đồng hỏi:** Đánh giá hiểu bản chất công thức tỷ lệ tới hạn (critical fractile).
2. **Câu trả lời gợi ý:** Hàng thực phẩm tươi sống/nhanh hỏng có phân phối nhu cầu lệch phải mạnh và hàm chi phí không đối xứng: thiếu hàng mất biên lợi nhuận $c_u = p - c$ (và uy tín), còn dư hàng quá hạn không chỉ tồn vốn $h$ mà chịu **chi phí hủy toàn bộ giá vốn + phí xử lý $c_o$**. Do đó điểm đặt hàng tối ưu $\text{CR} = \frac{c_u}{c_u + c_o}$ (Phương trình `(1.13)`) phải lấy từ phân vị nhu cầu phi tham số/CQR hoặc khoảng mô phỏng kết hợp ngưỡng tuổi thọ lô FEFO, chứ công thức chuẩn truyền thống dễ đánh giá thấp rủi ro đuôi.
3. **Bằng chứng trong khóa luận:** Chương 1 (`Mục 1.3`, Phương trình `(1.12)–(1.16)`), Chương 3 (`Mục 3.2.1`, `Bảng 3.12`).
4. **Cách trả lời sai cần tránh:** Không nhầm lẫn rằng Newsvendor mặc định giả sử nhu cầu luôn tuân theo phân phối Gaussian.

### Câu 26. Ý nghĩa thực sự của $\text{CVaR}_{10\%}$ và $\text{CVaR}_{3\%}$ trong Bảng 3.12 là gì? Tại sao dấu lại dương (`+17,79M`) còn baseline lại âm (`-9,16M`)?
1. **Vì sao hội đồng hỏi:** Dấu cộng/trừ của CVaR thường gây hiểu lầm giữa "tổn thất" (loss) và "lợi nhuận" (profit).
2. **Câu trả lời gợi ý:** Khóa luận chuẩn hóa định nghĩa $\text{CVaR}_\alpha$ trên **phân phối lợi nhuận ròng** (lấy trung bình của $\alpha\%$ kịch bản tồi tệ nhất bên đuôi trái, đơn vị triệu VND), nên **giá trị càng cao (dương) càng tốt**. Trong 1.000 kịch bản ghép cặp, chính sách Newsvendor gắn trần FEFO vẫn giữ được lợi nhuận dương ngay cả trong 3% tình huống sốc tồi tệ nhất (`CVaR_3% = +17,79` triệu VND), trong khi quy tắc bổ sung cố định 21 ngày chịu lỗ nặng (`-9,16` triệu VND) do kẹt tồn kho hết hạn.
3. **Bằng chứng trong khóa luận:** Chương 1 (`Phương trình (1.17)`), Chương 3 (`Mục 3.2.2`, `Bảng 3.12`).
4. **Cách trả lời sai cần tránh:** Không nhầm CVaR ở đây là "giá trị rủi ro thua lỗ nên càng nhỏ càng tốt".

### Câu 27. Trong kiểm định nhiều mô hình / nhiều kịch bản (như `S1–S5` hay 5 mô hình), tại sao phải dùng hiệu chỉnh `Holm–Bonferroni` (`p_Holm`)?
1. **Vì sao hội đồng hỏi:** Kiểm tra hiểu biết thống kê suy diễn về sai lầm loại I.
2. **Câu trả lời gợi ý:** Khi thực hiện nhiều kiểm định ghép cặp `Wilcoxon` đồng thời trên cùng một tập dữ liệu, xác suất mắc sai lầm loại I (ngẫu nhiên thấy `p < 0,05` giả tạo) tăng theo cấp số cộng. Hiệu chỉnh **Holm–Bonferroni** kiểm soát tỷ lệ sai lầm gia đình (FWER) chặt chẽ hơn nhưng ít bảo thủ mù quáng hơn Bonferroni thô. Các kết luận chính trong đồ án đều giữ được ý nghĩa thống kê sau hiệu chỉnh (`p_Holm <= 0,0026` ở khử kiểm duyệt; `p_Holm = 4,94 × 10^-6` ở Panel–ETS vs Panel L2).
3. **Bằng chứng trong khóa luận:** Chương 3 (`Bảng 3.3–3.4`, `Mục 3.7`).
4. **Cách trả lời sai cần tránh:** Không chỉ đọc `p-value` thô khi so nhiều mô hình cùng lúc.

### Câu 28. Tại sao trong đánh giá BG/NBD phải lọc riêng nhóm `Q2–Q4` (14.999 khách hàng hoạt động) sau khi thấy giảm 60% MAE toàn tập?
1. **Vì sao hội đồng hỏi:** Khai thác chiều sâu phản biện tự kiểm chứng của chính đồ án.
2. **Câu trả lời gợi ý:** Nếu gần một nửa tập khách hàng thuộc nhóm `Q1` (đã ngừng mua/không phát sinh giao dịch lại), một mô hình chỉ cần dự đoán giỏi trạng thái "không còn hoạt động" ($P(\text{alive}) \approx 0$) sẽ kéo MAE toàn tập giảm mạnh (`60%`) ngay cả khi sai số trên khách hàng còn quay lại chưa tốt. Tách riêng nhóm `Q2–Q4` (khách hàng thực sự phát sinh giao dịch trở lại) chứng minh BG/NBD vẫn giảm được **`31,0%` MAE**, tức là mô hình học tốt cả xác suất sống (`ROC-AUC = 0,9896`) lẫn tần suất mua kế tiếp, đồng thời cũng cho thấy sự thu hẹp biên lợi ích so với toàn tập.
3. **Bằng chứng trong khóa luận:** Chương 3 (`Mục 3.3.1`), Phần V (Câu hỏi 2).
4. **Cách trả lời sai cần tránh:** Không che đi kết quả `31,0%` để chỉ trích `60%` toàn tập.

### Câu 29. Đóng góp của công thức `(1.24)`–`(1.25)` về vốn lưu động (CCC) và dòng tiền 13 tuần liên kết thế nào với mô hình tồn kho ở trên?
1. **Vì sao hội đồng hỏi:** Kiểm tra mạch liên thông giữa Chương 1 và bài toán tài chính vận hành.
2. **Câu trả lời gợi ý:** Giảm tồn kho không chỉ làm giảm hàng hủy trên kệ, mà trực tiếp rút ngắn **số ngày tồn kho bình quân (DIO)** trong công thức **chu kỳ chuyển đổi tiền mặt $\text{CCC} = \text{DIO} + \text{DSO} - \text{DPO}$** (Phương trình `(1.24)`). Doanh số mua hàng mới sau làm tròn kiện `Q_t` chạy qua điều khoản công nợ nhà cung cấp nhiều đợt để cập nhật dòng chi tương ứng trên bảng **dự báo dòng tiền 13 tuần** (Phương trình `(1.25)`), giúp người quản trị nhìn thấy đồng thời tác động của quyết định nhập hàng lên số dư tiền mặt khả dụng chứ không chỉ lãi gộp kế toán.
3. **Bằng chứng trong khóa luận:** Chương 1 (`Mục 1.1`, `Mục 1.5`, Phương trình `(1.24)–(1.25)`), Chương 3 (`Mục 3.4`, `Bảng 3.23`).
4. **Cách trả lời sai cần tránh:** Không tách rời dòng tiền 13 tuần như một bảng tính Excel độc lập không liên quan tới chính sách tồn kho.

### Câu 30. Giải thích ý nghĩa thực chất của bài kiểm định loại trừ (ablation) trên 50 câu hỏi (`Bảng 3.21`) và truy xuất BM25 (`Bảng 3.22`).
1. **Vì sao hội đồng hỏi:** Kiểm chứng từng thành phần trong kiến trúc lai có thực sự đóng góp hay thừa thãi.
2. **Câu trả lời gợi ý:** `Bảng 3.21` tách rạch đóng góp của từng tầng: dùng thuần SLM `Qwen2.5-7B` không ví dụ mẫu chỉ đạt `1/50 (2,0%)` vì sinh `46` lỗi cú pháp hoặc bịa tên cột trên lược đồ nhiều bảng (`0/30` SQL); bổ sung tiền lọc + AST chặn được `8/9` câu tấn công/sai phạm (lên `9/50 = 18,0%`) nhưng vẫn `0/30` SQL đúng vì không có bộ định tuyến ngữ nghĩa và từ điển ánh xạ schema; chỉ khi ghép đủ **24 công cụ đơn định + biên dịch ngữ nghĩa + BM25 + SLM + AST** mới đạt `50/50` (`30/30` SQL, `10/10` công cụ, `p50 = 273,4 ms`). Tương tự ở `Bảng 3.22`, thêm trọng số cấu trúc tiêu đề (`gamma_head = 1,75`) vào BM25 nâng `Hit@1` từ `65,0%` lên `75,0%` và `Recall@4` từ `80,0%` lên `95,0%` trên 20 câu tri thức có nhãn chuẩn.
3. **Bằng chứng trong khóa luận:** Chương 3 (`Mục 3.5.4`, `Bảng 3.21–3.22`, tr. 58).
4. **Cách trả lời sai cần tránh:** Không diễn giải `gamma_head = 1,75` là tham số học từ mạng nơ-ron hay BM25 thay thế hoàn toàn SQL.

---

## PHẦN III — 5 CÂU HỎI VỀ ĐÓNG GÓP KHOA HỌC & TÍNH MỚI (CÂU 31–35)

### Câu 31. Nếu tách ra viết một bài báo khoa học từ khóa luận này, bạn sẽ chọn trục nội dung nào làm đóng góp chính?
1. **Vì sao hội đồng hỏi:** Đo khả năng cô đọng cốt lõi nghiên cứu khỏi lớp vỏ kỹ nghệ phần mềm.
2. **Câu trả lời gợi ý:** Có hai nhánh có hàm lượng thực nghiệm cao nhất: (i) **trục Dự báo & Tồn kho khả hoại**, tập trung vào chuỗi liên hoàn *khử kiểm duyệt giờ thực có đối chứng che khuất -> CQR tách mẫu trên chuỗi có tự tương quan -> Newsvendor gắn trần FEFO và bội số kiện có phân tích độ nhạy CVaR*; hoặc (ii) **trục Trợ lý phân tích tài chính tiếng Việt an toàn**, tập trung vào kết hợp *toán tử trạng thái đa lượt có cấu trúc `ConversationState` + biên dịch ngữ nghĩa + đối chiếu AST/sổ cái*. Cả hai đều có thiết kế đối chứng ablation và tập chuẩn khóa SHA-256 minh bạch.
3. **Bằng chứng trong khóa luận:** Phần V (`Mục 1`, tr. 69–71), Phụ lục B (`Bảng B.1`).
4. **Cách trả lời sai cần tránh:** Không nói "em gộp tất cả 66 bảng và 4 chương thành một bài báo tổng quan".

### Câu 32. So với các công trình quốc tế liên quan (như FreshRetailNet-50K hay hệ thống Text-to-SQL doanh nghiệp) trong Bảng II.1, đồ án giải quyết khoảng trống nào?
1. **Vì sao hội đồng hỏi:** Kiểm tra kết nối giữa Phần II (Tổng quan) và Phần IV (Kết quả).
2. **Câu trả lời gợi ý:** Như tổng hợp tại `Bảng II.1` (tr. 8), các nghiên cứu trước thường giải quyết **từng mảnh rời**: bài toán dự báo chỉ dừng ở sai số WAPE mà không nối qua lợi nhuận/rủi ro đuôi FEFO; hệ thống tối ưu tồn kho thường giả định nhu cầu quan sát là thật không bị kiểm duyệt; còn các nghiên cứu Text-to-SQL doanh nghiệp thường đánh giá câu đơn tiếng Anh mà thiếu cơ chế bảo toàn bộ lọc đa lượt và từ chối ngoài khung tiếng Việt gắn sổ cái kế toán. Khoảng trống mà nguyên mẫu này lấp là **kết nối định lượng đầu–cuối có kiểm chứng sai số lan truyền** và giao diện điều hành minh bạch.
3. **Bằng chứng trong khóa luận:** Phần II (`Bảng II.1`, tr. 8–9), Phần V (`Mục 1`).
4. **Cách trả lời sai cần tránh:** Không hạ thấp các công trình tham khảo để tâng bốc đồ án của mình.

### Câu 33. Tại sao lại chọn mã hóa quy tắc nghiệp vụ thành 24 công cụ đơn định thay vì dùng một Agent LLM thuần (như ReAct) tự viết code Python giải mọi thứ?
1. **Vì sao hội đồng hỏi:** Phản biện giữa "Agentic linh hoạt" và "cơ chế lai kiểm soát chặt".
2. **Câu trả lời gợi ý:** Trong miền nghiệp vụ tài chính – kế toán bán lẻ, sai một điều kiện trừ trả hàng, thuế GTGT hay cách tính `CCC` sẽ làm sai hoàn toàn số liệu báo cáo điều hành. Bài kiểm chứng loại trừ (`Bảng 3.21`) đã chứng minh SLM 7B thuần gần như thất bại toàn diện về cú pháp/schema (`2,0%`). Việc đóng gói các phép tính lặp lại ổn định vào **24 công cụ đơn định có unit test** vừa cho độ trễ rất thấp (`p50 = 91,5 ms` ở `S2`, tr. 55) vừa đảm bảo đúng chuẩn công thức kế toán; còn LLM + biên dịch ngữ nghĩa chỉ giải quyết phần hiểu ý định ngôn ngữ tự nhiên tiếng Việt và sinh truy vấn `SELECT` mới trong giới hạn AST.
3. **Bằng chứng trong khóa luận:** Chương 2 (`Mục 2.3`), Chương 3 (`Bảng 3.18`, `Bảng 3.21`).
4. **Cách trả lời sai cần tránh:** Không tuyên bố "ReAct Agent là sai lầm" — chỉ giải thích sự đánh đổi giữa tự do và độ tin cậy trên mô hình kích thước 7B.

### Câu 34. Cơ chế khóa hai pha trên `ConversationState` (`INIT / UPDATE / ADD / RESET`) giải quyết điểm yếu gì của prompt truyền thống?
1. **Vì sao hội đồng hỏi:** Làm rõ giá trị thuật toán của nâng cấp V7 (Phương trình `(1.27)`).
2. **Câu trả lời gợi ý:** Phương pháp ghép nối lịch sử hội thoại thuần (concatenation prompt) khiến SLM 7B dễ bị "trôi" bộ lọc chi nhánh/kênh khi người dùng đưa câu ngắn ở lượt 3–5 như *"Chuyển sang lợi nhuận gộp"* hoặc *"Bỏ lọc kênh Online đi"*. Mô hình hóa trạng thái thành từ điển khóa rõ ràng (`metric`, `branch`, `channel`, `date_range`, `top_k`, `comparison_period`) cùng toán tử chuyển tiếp có kiểm tra xung đột biến đổi bài toán đa lượt từ suy đoán văn bản mờ thành **hợp nhất cấu trúc tường minh**, nâng độ chính xác `S4` từ `70,0%` (V6) lên `100%` (V7) và đạt `97,50%` trên bộ chuẩn khóa độc lập.
3. **Bằng chứng trong khóa luận:** Chương 1 (Phương trình `(1.27)`), Chương 2 (`Mục 2.3.3`), Chương 3 (`Bảng 3.19–3.20`).
4. **Cách trả lời sai cần tránh:** Không nói cơ chế này giải quyết được mọi câu hỏi đa lượt tiếng Việt ngoài 6 chiều dữ liệu đã mô hình hóa.

### Câu 35. Tại sao bản V8 lại dành công sức xây `REPRODUCIBILITY-MANIFEST-V8.json` và giữ lại tới 19 tệp JSON thay vì chỉ cần báo cáo kết quả đẹp nhất?
1. **Vì sao hội đồng hỏi:** Hiểu tư duy tái lập khoa học (reproducibility).
2. **Câu trả lời gợi ý:** Trong nghiên cứu định lượng có nhiều phiên bản mô hình (`V5 -> V6 -> V7 -> V8`), việc ghi đè mất dấu kết quả cũ khiến hội đồng không kiểm chứng được sự tiến hóa thật sự hoặc nghi ngờ chọn lọc số liệu đẹp (cherry-picking). Bằng cách đóng băng hai thẻ Git (`thesis-final-2026-12-09` và `thesis-v7-multiturn-2026-12-09`), lưu đủ `19` tệp JSON lịch sử và tính mã băm **SHA-256** cho từng hiện vật kiểm chứng trong `REPRODUCIBILITY-MANIFEST-V8.json`, mọi giảng viên phản biện đều có thể kiểm tra chéo từng con số trong bảng biểu PDF về tận lệnh chạy nguồn trong `scripts/`.
3. **Bằng chứng trong khóa luận:** Phụ lục A (`Bảng A.1`, Đoạn mã `A.1–A.2`), Phụ lục B (`Bảng B.1`, tr. 78–81).
4. **Cách trả lời sai cần tránh:** Không nói "chỉ cần file PDF là đủ, JSON chỉ là file tạm".

---

## PHẦN IV — 5 CÂU HỎI KIẾN TRÚC PHẦN MỀM & TRIỂN KHAI (CÂU 36–40)

### Câu 36. Thiết kế 66 bảng (59 lõi + danh mục/rollup) có quá phức tạp cho một đồ án tốt nghiệp không? Có bị thừa bảng không?
1. **Vì sao hội đồng hỏi:** Kiểm tra xem sinh viên hiểu kiến trúc schema mình thiết kế hay copy mẫu có sẵn.
2. **Câu trả lời gợi ý:** Cấu trúc được chia module rõ ràng (`Phụ lục C`, `Bảng C.1` và `Đoạn mã C.1`): schema lõi bán lẻ–kế toán kép tách làm nhóm thực thể chủ (`master.*`), chứng từ bán hàng/nhập kho/lô FEFO, sổ cái kép nợ–có/công nợ và 5 bảng rollup lũy tiến `dashboard_cache` giúp tách tải truy vấn báo cáo khỏi bảng giao dịch lớn. Mỗi bảng đều tham gia kiểm định qua **63/63 bất biến kế toán và tồn kho**, nên không phải bảng trang trí; đổi lại, độ phức tạp schema này cũng đặt ra thách thức cho Text-to-SQL đòi hỏi phải có tầng ánh xạ và AST bảo vệ.
3. **Bằng chứng trong khóa luận:** Chương 2 (`Mục 2.1–2.2`), Phụ lục C (`Bảng C.1`, `Đoạn mã C.1`, tr. 82–84).
4. **Cách trả lời sai cần tránh:** Không thuộc lòng số lượng bảng mà không phân biệt được nhóm giao dịch với nhóm `dashboard_cache`.

### Câu 37. Khi chạy dưới tải đồng thời nhiều người dùng, nút thắt cổ chai lớn nhất của hệ thống nằm ở đâu?
1. **Vì sao hội đồng hỏi:** Đánh giá hiểu biết thực tế về hiệu năng hệ thống (`Chương 4`).
2. **Câu trả lời gợi ý:** Số liệu đo thực tế ở `Bảng 4.1` và `4.4` chỉ ra rất rõ nút thắt: truy vấn SQL/công cụ đơn định có `p50` dưới `0,3 s` và kiểm tra AST chỉ tốn `0,42 ms`; nhưng các câu hỏi phải đi qua **tầng SLM cục bộ trên CPU (`Qwen2.5-7B Q4_K_M`)** có độ trễ nhảy lên hàng giây (như nhóm đối kháng không từ khóa cấm bị đẩy xuống SLM có `p95 = 1.624,5 ms`, thậm chí câu phức hợp ngoài khung tới `25–29 s`). Do đó cơ chế **Singleflight + bộ đệm LRU + định tuyến đơn định ưu tiên** đóng vai trò sống còn để giữ độ trễ chung dưới ngưỡng ngắt 30 giây.
3. **Bằng chứng trong khóa luận:** Chương 4 (`Mục 4.2–4.3`, `Bảng 4.1`, tr. 63–66), Chương 3 (`Bảng 3.22`).
4. **Cách trả lời sai cần tránh:** Không nói "PostgreSQL là nút thắt chậm nhất" khi chưa có số đo chứng minh điều đó.

### Câu 38. Trong ca lỗi `V7_MT_05`, nguyên nhân chính xác nằm ở tầng nào và cách vá kỹ thuật cụ thể là gì?
1. **Vì sao hội đồng hỏi:** Kiểm tra năng lực gỡ lỗi kiến trúc từ kết quả benchmark V7.
2. **Câu trả lời gợi ý:** Như phân tích ở `Bảng 3.20` (tr. 57), ở ca đối sánh hai kỳ có lọc cửa hàng + `Top-K` sản phẩm (`V7_MT_05`), tầng **`ConversationState` đã hoàn thành đúng nhiệm vụ** (lưu đủ 6 điều kiện không sót). Lỗi xảy ra ở tầng **trình sinh/biên dịch SQL kế tiếp**: khi có đồng thời bộ lọc `store_id` và yêu cầu xếp hạng `Top-K` sản phẩm, nhánh phát sinh câu lệnh đặt sai cấp gom nhóm thành `GROUP BY master.stores` thay vì `GROUP BY master.products`. Cách khắc phục chuẩn là ưu tiên trục `group_by` tường minh theo đối tượng thực thể được yêu cầu đứng đầu xếp hạng tách biệt khỏi tập `filters`, rồi bổ sung test hồi quy giữ nguyên kiểm chứng trên bộ khóa V7.
3. **Bằng chứng trong khóa luận:** Chương 3 (`Mục 3.5.3`, `Bảng 3.20`, tr. 57).
4. **Cách trả lời sai cần tránh:** Không nói bừa rằng "`V7_MT_05` lỗi do người dùng hỏi sai ngữ pháp".

### Câu 39. Vì sao sử dụng `RLock` trong phiên làm việc Python? Nếu triển khai lên nhiều worker hoặc nhiều máy chủ (multi-process) thì `RLock` có còn tác dụng?
1. **Vì sao hội đồng hỏi:** Câu hỏi kỹ thuật backend sắc bén về kiến trúc đồng thời (`Chương 3`).
2. **Câu trả lời gợi ý:** Trên một tiến trình web đơn (như cấu hình kiểm thử 16–64 luồng trong đồ án), `threading.RLock` bảo vệ cấu trúc `ConversationState` không bị ghi đè lẫn nhau (race condition) khi một phiên gửi đồng thời nhiều yêu cầu (`12/12` ca đồng thời đạt). Tuy nhiên, `RLock` chỉ có hiệu lực trong bộ nhớ của **một tiến trình duy nhất**; nếu mở rộng triển khai đa worker (Gunicorn nhiều process) hoặc đa node, trạng thái phiên phải chuyển sang **lưu trữ phân tán bên ngoài (như Redis với khóa phân tán/phiên bản lạc quan)** hoặc bảng phiên trên PostgreSQL kèm `SELECT ... FOR UPDATE`.
3. **Bằng chứng trong khóa luận:** Chương 2 (`Mục 2.3.3`), Chương 3 (`Bảng 3.19–3.20`), Phần V (`Mục 2–3`, Hạn chế kỹ thuật).
4. **Cách trả lời sai cần tránh:** Không khẳng định `RLock` tự động chia sẻ khóa qua nhiều server khác nhau.

### Câu 40. Khi tích hợp thêm một bảng dữ liệu mới (ví dụ bảng khuyến mãi hoặc nhân sự) vào hệ thống, cần sửa những tầng nào để Chatbot hiểu đúng?
1. **Vì sao hội đồng hỏi:** Kiểm tra tính bảo trì và khả năng mở rộng của kiến trúc.
2. **Câu trả lời gợi ý:** Cần cập nhật đồng bộ bốn điểm: (i) cấp quyền `SELECT` ở vai trò **CSDL chỉ đọc** và bổ sung bảng/cột vào **whitelist cho phép của AST `sqlglot`** (mọi bảng ngoài whitelist đều bị chặn mặc định); (ii) cập nhật từ điển ánh xạ thuật ngữ tiếng Việt – schema trong bộ biên dịch ngữ nghĩa và chỉ số **BM25**; (iii) nếu có công cụ tính toán đặc thù thì bổ sung hàm đơn định kèm kiểm thử đối chiếu; và (iv) bổ sung ca kiểm thử trong bộ `unittest` để đảm bảo không ảnh hưởng `ConversationState`.
3. **Bằng chứng trong khóa luận:** Chương 2 (`Mục 2.3.1–2.3.2`), Phụ lục C (`Bảng C.1`).
4. **Cách trả lời sai cần tránh:** Không nói "chỉ cần thêm bảng vào PostgreSQL là LLM tự động hiểu và truy vấn đúng ngay".

---

## PHẦN V — 5 CÂU HỎI VỀ GIỚI HẠN & TÍNH THỰC TIỄN (CÂU 41–45)

### Câu 41. Trong sáu nhóm hạn chế nêu ở Phần V, hạn chế nào rủi ro nhất nếu đem hệ thống này áp dụng vào một chuỗi cửa hàng thật tại Việt Nam?
1. **Vì sao hội đồng hỏi:** Kiểm tra sự tỉnh táo của kỹ sư trước khoảng cách học thuật – thực tế.
2. **Câu trả lời gợi ý:** Rủi ro lớn nhất là **chất lượng dữ liệu vận hành đầu vào và khoảng trống gán nhãn thực tế**: các mô hình tối ưu FEFO và dòng tiền đang chạy trên dữ liệu mô phỏng tuân thủ chuẩn kế toán kép hoàn hảo; ngoài thực tế, cửa hàng thường gặp sai lệch kiểm kê thực – sổ sách (hao hụt vô hình, nhập sai mã vạch lô hạn dùng, trễ cập nhật giao hàng nhà cung cấp), khiến chính sách đặt hàng tối ưu có thể khuếch đại sai số nếu không có bước đối chiếu kiểm kê thực địa. Thứ hai là độ trễ của SLM cục bộ khi không có GPU chuyên dụng.
3. **Bằng chứng trong khóa luận:** Phần V (`Mục 2`, sáu nhóm hạn chế, tr. 70–71).
4. **Cách trả lời sai cần tránh:** Không chọn "giao diện chưa đủ màu sắc" làm hạn chế lớn nhất thay cho rủi ro dữ liệu và vận hành.

### Câu 42. Bộ chuẩn 250 câu và bộ chuẩn khóa V7 40 lượt do chính tác giả thiết kế; điều đó có làm kết quả `100%` và `97,50%` bị thiên lệch lạc quan không?
1. **Vì sao hội đồng hỏi:** Một trong những câu hỏi phản biện sắc nhất của hội đồng khoa học.
2. **Câu trả lời gợi ý:** Có khả năng thiên lệch lạc quan theo phạm vi lược đồ đã biết, và khóa luận đã thừa nhận trực tiếp điểm này ở cả Chương 3 (`Mục 3.5.2`, tr. 55) lẫn Phần V (`Mục 2`): bộ câu hỏi hiện chưa có nhóm chuyên gia độc lập bên ngoài phòng thí nghiệm tham gia gán nhãn chéo, nên tỷ lệ `100%` trên `S1–S4` hay `97,50%` trên bộ khóa V7 phản ánh **độ bao phủ chức năng trong miền lược đồ bán lẻ đã mô hình hóa**, chứ không đại diện cho bài toán Text-to-SQL tiếng Việt mở ngoài đời. Để giảm thiên lệch nội bộ trong khả năng đồ án, nhóm sử dụng kỹ thuật **đóng băng hàm băm SHA-256 trước khi chấm** và công bố luôn tập thất bại ở V5 (`Bảng 3.22`) lẫn ca `V7_MT_05`.
3. **Bằng chứng trong khóa luận:** Chương 3 (`Mục 3.5.2`, tr. 55; `Mục 3.5.4`, tr. 58), Phần V (`Mục 2`).
4. **Cách trả lời sai cần tránh:** Không bao giờ cãi lại hội đồng rằng "bộ câu hỏi của em đại diện hoàn toàn cho mọi người dùng thực tế".

### Câu 43. Với một cửa hàng bán lẻ vừa và nhỏ ở Huế chưa có đội ngũ IT, chi phí hạ tầng để vận hành hệ thống này có khả thi không?
1. **Vì sao hội đồng hỏi:** Gắn đề tài với bối cảnh địa phương và bài toán kinh tế kỹ thuật.
2. **Câu trả lời gợi ý:** Nếu chỉ vận hành **nhánh Dashboard + 24 công cụ phân tích đơn định + Dự báo/Tồn kho thống kê**, chi phí rất thấp vì chỉ cần PostgreSQL và máy chủ Python chuẩn (CPU thông thường, đã kiểm thử tải 5.000 HTTP requests cục bộ). Phần đòi hỏi tài nguyên cao là **SLM `Qwen2.5-7B`** (khuyến nghị RAM `>= 16 GB` hoặc GPU tầm trung để đạt phản hồi 1–2 giây). Ở quy mô cửa hàng nhỏ, hoàn toàn có thể triển khai cấu hình tinh gọn tắt nhánh SLM sinh tự do, chỉ chạy 24 công cụ đơn định + bộ ghép câu hỏi chuẩn hóa và chạy dự báo theo lô ban đêm.
3. **Bằng chứng trong khóa luận:** Chương 4 (`Mục 4.3`, `Bảng 4.4`), Phụ lục A (`Mục A.1`).
4. **Cách trả lời sai cần tránh:** Không phán rằng "bất kỳ tiệm tạp hóa nào cũng nên mua server GPU đắt tiền để chạy LLM 7B".

### Câu 44. Quy trình phê duyệt cam kết hai pha (approval workflow) trong hệ thống có ý nghĩa gì về quản trị doanh nghiệp?
1. **Vì sao hội đồng hỏi:** Kiểm tra tư duy "Human-in-the-loop" trong hệ thống hỗ trợ ra quyết định (DSS).
2. **Câu trả lời gợi ý:** Nguyên mẫu tuân thủ triết lý **AI đề xuất — con người phê duyệt (Human-in-the-loop)**. Mọi đề xuất nhập hàng Newsvendor–FEFO, điều chuyển lô cận hạn hay truy vấn từ trợ lý đều ở trạng thái chờ xác nhận, cho phép quản lý kiểm tra trước SQL, ngưỡng rủi ro dòng tiền và ghi nhận dấu vết kiểm toán (audit trail) ai đã duyệt vào lúc nào, tuyệt đối không để mô hình toán hay LLM tự động phát hành đơn đặt hàng tài chính mà không có người chịu trách nhiệm cuối cùng.
3. **Bằng chứng trong khóa luận:** Phần I, Chương 2 (`Mục 2.1–2.3`, `Hình 2.8`), Chương 3 (`Hình 3.6`).
4. **Cách trả lời sai cần tránh:** Không ca ngợi hệ thống "tự động hóa 100% không cần con người can thiệp" vì điều đó đi ngược thiết kế an toàn của chính đồ án.

### Câu 45. Nhìn lại toàn bộ đồ án từ V1 tới V8, nếu được thiết kế lại từ đầu, bạn sẽ thay đổi quyết định kiến trúc nào sớm hơn?
1. **Vì sao hội đồng hỏi:** Câu hỏi tổng kết để đánh giá mức độ trưởng thành toàn diện của sinh viên trước khi kết thúc buổi bảo vệ.
2. **Câu trả lời gợi ý:** Thay đổi lớn nhất là **thiết kế bộ nhớ trạng thái đa lượt có cấu trúc (`ConversationState`) và cơ chế đóng băng kiểm chứng SHA-256 ngay từ phiên bản V1**, thay vì đi vòng qua ghép văn bản thô ở V5–V6 rồi mới tách trạng thái ở V7; đồng thời tách ngay từ đầu **thí nghiệm che khuất nhu cầu có ground truth** (`1.504` ngày) và **rolling-origin** thay vì dựa vào một lát cắt 7 ngày ban đầu. Bài học rút ra là độ tin cậy của một hệ thống AI khoa học dữ liệu không nằm ở số lượng bảng hay công cụ phình to, mà ở sự chặt chẽ của phương pháp kiểm chứng và tính minh bạch khi nhận diện lỗi của chính mình.
3. **Bằng chứng trong khóa luận:** Tổng hợp xuyên suốt `Phần I -> Phần V` và tiến trình `V6 -> V7 -> V8` trong `Bảng B.1`.
4. **Cách trả lời sai cần tránh:** Không trả lời kiểu "em thấy kiến trúc từ đầu đã quá hoàn hảo không cần sửa gì".

---

## Phụ lục bổ sung V9 — 5 câu hỏi phản biện chuyên sâu về tính vòng lặp, baseline mạnh, trần FEFO và profiling (bản `thesis-v9-final-2026-12-10`, 100 trang)

### Câu 46. Bộ sinh mô phỏng tạo nhu cầu và hành vi khách hàng ra sao? Có phải BG/NBD thắng là vì chính giả định của bộ sinh dữ liệu?
- **Trả lời thẳng thắn:** Em đã khai báo tường minh cơ chế sinh dữ liệu (DGP) tại **Phần III, Mục 3**: đơn hàng ngày sinh từ hỗn hợp Gamma–Poisson (`k=12`) nhân mùa vụ tháng/cuối tuần/Tết; `55%` khách hàng có mốc rời bỏ cứng vĩnh viễn sau `180–1.500` ngày. Chính vì mốc rời bỏ cứng này gần với giả định "mua đến khi rời bỏ" của BG/NBD nên trên dữ liệu nội bộ, ngay cả quy tắc đơn giản theo độ mới (Recency-only) cũng đạt `ROC-AUC = 0,9884` (chỉ kém BG/NBD `0,0012`).
- **Bằng chứng độc lập trên khách hàng thật (V9):** Để loại bỏ hoàn toàn nghi ngại tính vòng lặp, em đã kiểm chứng trực tiếp trên **`4.966` khách hàng thật của bộ UCI Online Retail II (`1,07` triệu dòng giao dịch, holdout `183` ngày)** trong `Bảng 3.16` (`EXPERIMENT-CLV-UCI-V9.json`):
  1. Phát hiện bẫy thực hành: dùng trực tiếp `P(alive)` trên toàn tập bị đảo ngược (`AUC = 0,4346`) do quy ước Fader–Hardie gán `P(alive | x=0) = 1,0` cho `32,62%` khách mua một lần.
  2. Khi xếp hạng bằng kỳ vọng lượt mua `E[Y(183)]`, BG/NBD đạt **`ROC-AUC = 0,8073`**, vượt cả mốc độ mới (`0,7698`) lẫn hồi quy Logistic chống rò rỉ (`0,7968`).
  3. Tổng chi tiêu hợp nhất `CLV_183d` đạt **`MAE = 589,8 GBP`** (`r = 0,8418`), vượt cả hai mốc cơ sở (`601,9` và `823,1 GBP`). Đồng thời kiểm chứng chuẩn hóa thang đo chứng minh tham số `p_GG = 2.764` thô trên VND là hiện tượng số học của phạt `L2` trên `ln(v)` (không phạt MLE cho `p_GG = 7,38`, CV nội cá nhân thực `0,66` bán lẻ / `0,56` B2B).

### Câu 47. Tại sao không so sánh với chính sách Base-Stock phân vị thực nghiệm thay vì chỉ đấu với quy tắc tĩnh 21 ngày?
- **Trả lời trực tiếp bằng số liệu V9:** Trong `Bảng 3.15` và `Mục 3.3` (`EXPERIMENT-INVENTORY-REAL-DEMAND-V9.json`), em đã đối chứng trực tiếp với **chính sách cơ sở mạnh Empirical-Quantile Base-Stock** (không tham số, lấy phân vị thực nghiệm tổng cầu trượt `L+R` trên `56` ngày gần nhất) trên cả **hai mặt trận**:
  1. **Nhu cầu thật `FreshRetailNet-50K` (`50` chuỗi × `35` ngày ngoài mẫu = `1.750` chuỗi-ngày, hạn `7` ngày, `R = 2`):** Chuỗi khép kín `Panel–ETS + CQR + FEFO` đạt **`51,09` triệu VND/chuỗi**, vượt **Empirical Base-Stock (`36,73` triệu)** tới **`+14,36` triệu VND/chuỗi** (KTC 95% `[+11,90; +16,93]`, **Cohen's `d_z = 1,594`**, **Cliff's `δ = 0,652`**, thắng **`49/50` chuỗi thật**).
  2. **30 hạt giống đa chế độ (`InventoryEnv`):** `Newsvendor R=14` vượt **Empirical Base-Stock** trên cả 3 chế độ (Nền `+22,27` triệu, `d_z = 0,68`; Tăng sốc `+38,75` triệu, `d_z = 0,97`; Đứt gãy nguồn cung **`+46,55` triệu**, `d_z = 0,84`, `δ = 0,52`) và giải thích rõ chênh lệch giảm hàng hủy giữa `R = 7` (`-88,2%`, khớp `-93,9%` 3 hạt giống) với `R = 14` (`-61,6%`).

### Câu 48. Trần FEFO thực sự đóng góp bao nhiêu khi bỏ trần chỉ mất ~1,1%, và cấu hình triển khai `R = 16, L_0 = 5` có xung đột với trần 65% không?
- **Trả lời trung thực & phát hiện điều kiện khả thi:** Đúng như hội đồng nhận xét, trên tập mô phỏng `R = 7` (`Bảng 3.13`), bỏ trần (`τ = 100%`) chỉ làm giảm `1,1%` lãi trung bình (`18,55` vs `18,76` triệu), nên phần lớn cải thiện đến từ mô hình dự báo và cỡ lô Newsvendor, còn trần FEFO đóng vai trò chính là **bảo vệ rủi ro đuôi (`CVaR 3%`: `+12,20` vs `+9,73` triệu)**.
- **Phát hiện kiến trúc ở V9 (`Bảng 3.15`):** Khi thử nghiệm trực tiếp cấu hình giao diện `R = 16, L_0 = 5` trên cầu thật `FreshRetailNet-50K` (hạn `14` ngày), vì `L_eff + R = 21,36 >> H_max = 9`, trần FEFO `65%` chạm **`100%`** mọi kỳ đặt và gây thiếu hàng cấu trúc (phục vụ chỉ `50,1%`, lỗ `-10,96` triệu). Em đã rút ra **điều kiện khả thi vận hành bắt buộc `H_max ≥ L_eff + R`**: hàng tươi sống hạn `≤ 14` ngày bắt buộc tách chu kỳ đặt hàng ngắn `R ≤ 2–7` ngày thay vì dùng chung `R = 16` của hàng khô.

### Câu 49. Khoảng dự báo 90% rộng hơn cả giá trị trung bình ngày (`85%–142%`) thì giúp ra quyết định đặt hàng thế nào, và vì sao cửa sổ W3 của bản huấn luyện lại sụp xuống `52,86%`?
- **Giải đáp hai vế (`EXPERIMENT-CONFORMAL-DIAGNOSTICS-V9.json`):**
  1. **Vai trò thực tiễn của MPIW rộng (`Bảng 3.9`, thống nhất mốc `04/12/2026`):** Biên trên `90%` ở cấp toàn chuỗi quá rộng để đặt hàng ngày (vì chứa biên độ chênh cuối tuần/khuyến mãi/lịch trả lương); nó chỉ dùng làm **biên kiểm định căng thẳng thanh khoản (stress-test ngày chi cực đại)**. Khi đặt hàng từng SKU (`Bảng 3.15`), hệ thống chuyển đổi bán kính CQR sang độ lệch chuẩn hàm ý và lấy phân vị tới hạn Newsvendor `q*` (thấp hơn `95%`), giúp cải thiện thêm `+0,10` triệu/chuỗi trên `FreshRetailNet-50K` (`d_z = 0,42`).
  2. **Kiểm định khả hoán & chẩn đoán `W3` (`Bảng 3.4`):** Kiểm định Ljung–Box chứng minh `30,0%` chuỗi có tự tương quan có ý nghĩa (`ACF(1) = 0,236`), phần dư trung bình ngày có `Q = 28,04` (`p = 0,00022`) và tương quan chéo `50` cửa hàng đạt `r = 0,378` (`p90 = 0,690`). Conformal theo khối gần nhất giữ bao phủ `88,69%` (`W2–W5: 89,29%`). Còn ở bản huấn luyện lại sau hiệu chuẩn, tại `W3` (`12/06–18/06/2024`), việc khớp lại cây phân vị trên `train + cal` làm `MPIW` bị co hẹp quá nửa từ `9,83` xuống **`4,46`**, khiến `33,43%` giá trị thực rơi dưới cận dưới và `13,71%` vượt cận trên.

### Câu 50. Kết luận "nghẽn do GIL" ở 60 req/s có bằng chứng profiling không, và bộ chuẩn AI do tác giả viết có khách quan không?
- **Bằng chứng profiling thật (`cProfile`, Chương 4):** Em đã chạy đo phân rã bằng `cProfile` và đồng hồ phân tầng trên `1–32` luồng — kết quả **bác bỏ giả thuyết nghẽn GIL ban đầu**: Python JSON chỉ chiếm `0,1%–0,4%` (`0,27–0,51 ms`), SQL chiếm `3,2%–8,9%` (`6,5–11,0 ms`), trong khi **`90,7%–96,7%` độ trễ (`66,7–338,9 ms`) nằm ở việc mở kết nối PostgreSQL mới (`psycopg.connect` / `select.select`) cho từng yêu cầu**. Chỉ cần tái sử dụng kết nối (connection pooling) trên chính tiến trình Python đơn đó ở `32` luồng, thông lượng lập tức tăng **`3,8×` từ `70,8` lên `269,4 req/s`** và `p50` giảm từ `319,9 ms` xuống **`2,98 ms`**.
- **Minh bạch về bộ chuẩn AI:** Khóa luận thừa nhận thẳng cả bộ `250` câu lẫn bộ `40` lượt khóa SHA-256 đều do tác giả soạn trên lược đồ đóng (mã băm chỉ bảo đảm không sửa sau khi chấm, chưa đạt tính mù từ bên thứ ba độc lập); do đó điểm `100%` / `97,5%` chứng minh tính tuân thủ lược đồ và an toàn AST, không thay thế benchmark mở như Spider/BIRD/ViText2SQL.
