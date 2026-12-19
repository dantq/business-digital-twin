# Bộ 25 Câu Hỏi Phản Biện Khó Nhất & Gợi Ý Trả Lời Mẫu (V12)

> **Phạm vi dữ liệu:** Mọi con số, tên bảng và giới hạn dưới đây trích nguyên xác từ khóa luận bản V12 (`Khoa-Luan-Tot-Nghiep.pdf`, 29 tài liệu tham khảo, hồ sơ mã băm `REPRODUCIBILITY-MANIFEST-V12.json`). Nguyên tắc trả lời trước Hội đồng: **ngắn gọn 3–5 câu, đi thẳng vào số liệu thật, thừa nhận rõ giới hạn thay vì chống chế**.

---

## Nhóm 1 — Bộ kiểm thử AI tự soạn và nguy cơ thiên lệch tác giả (4 câu)

### Câu 1. Bộ 250 câu và bộ khóa SHA-256 đều do chính em soạn; sao Hội đồng tin được con số 100% không phải là "tự ra đề, tự chấm"?
**Trả lời mẫu:** Em hoàn toàn đồng ý rằng hai bộ kiểm tra này không thay thế được đánh giá mù từ người dùng ngoài, và khóa luận đã ghi rõ điều đó ở Mục 3.5 và Phần V. Thực tế, mục tiêu của bộ 250 câu là đo mức độ tuân thủ quy tắc kế toán và an toàn truy vấn trên một lược đồ bán lẻ đóng đã xác định, không so sánh tổng quát với bộ mở đa miền như BIRD hay ViText2SQL. Khi đưa hệ thống ra ngoài khung đã hỗ trợ (15 câu liên bảng phức hợp), tỷ lệ giải đúng đa chiều là 0/15 — em đã báo cáo thẳng kết quả âm tính này ở Bảng 3.21. Trong kho mã nguồn, em cũng chuẩn bị sẵn biểu mẫu chấm mù (`EXTERNAL-BLIND-AI-EVAL-TEMPLATE.csv`) để nhóm độc lập chạy đánh giá ở bước tiếp theo.

### Câu 2. Bộ khóa SHA-256 ban đầu đạt 39/40, em sửa lỗi rồi chạy lại ra 40/40 — vậy mã băm SHA-256 còn ý nghĩa gì?
**Trả lời mẫu:** Mã băm SHA-256 chỉ chứng minh tệp câu hỏi không bị sửa đổi giữa hai lần chạy, tuyệt đối không loại trừ thiên lệch thiết kế từ tác giả. Lần chạy lại đạt 40/40 chỉ xác nhận hai lỗi cụ thể đã được khắc phục đúng cơ chế — gồm lỗi gom nhầm bảng cửa hàng thay vì sản phẩm khi đối sánh hai kỳ và lỗi nhận nhầm số hiệu cửa hàng thành giới hạn dòng — mà không làm hỏng 250 câu đã có. Chính vì vậy, Bảng 3.18 công bố song song cả hai mốc 39/40 ban đầu và 40/40 sau khi gắn hậu kiểm ngữ nghĩa để Hội đồng thấy đúng bản chất.

### Câu 3. Nếu bộ biên dịch luật/mẫu đảm nhận gần hết SQL thì vai trò thực sự của mô hình ngôn ngữ 7,6B là gì?
**Trả lời mẫu:** Trên một lược đồ kế toán đóng đòi hỏi sai số bằng 0 ở công thức doanh thu thuần và lãi gộp, để mô hình ngôn ngữ 7,6B tự sinh SQL trần sẽ rủi ro cao về cú pháp và sai cột (như đối chứng loại trừ ở Bảng 3.20 chỉ đạt 0/30 SQL đúng khi chạy SLM 1,5B thuần). Do đó, hệ thống chủ động giao phần sinh truy vấn chuẩn cho bộ biên dịch khung ngữ nghĩa kết hợp 24 công cụ đơn định, kiểm tra cây cú pháp AST và hậu kiểm ngữ nghĩa. Mô hình 7,6B đảm nhận hai việc phù hợp với nó nhất: định tuyến dự phòng khi câu hỏi vượt từ vựng và tóm tắt diễn giải kết quả bằng tiếng Việt tự nhiên từ dữ liệu đã xác minh.

### Câu 4. Tại sao 15 câu liên bảng ngoài khung lại giải đúng 0/15, và hệ thống xử lý chúng ra sao để không gây hại?
**Trả lời mẫu:** Các câu này kết hợp nhiều điều kiện liên bảng không nằm trong khung ngữ nghĩa 5 thành phần của lược đồ đóng, nên bộ dịch không giải trọn được cả ý định đa chiều (0/15). Tuy nhiên, tiêu chí an toàn thực thi vẫn giữ ở mức 15/15 không sập máy chủ và 0 bịa số: 8/15 câu bị từ chối hoặc hỏi lại ngay dưới 15 ms, 6/15 câu hạ cấp về công cụ gần nhất, và 1/15 câu tạo SQL hợp lệ AST nhưng thiếu chiều lọc. Chính ca 1/15 đó là cơ sở trực tiếp để em thiết kế thêm lớp hậu kiểm ngữ nghĩa sau AST.

---

## Nhóm 2 — Mẫu FreshRetailNet-50K thực chất chỉ có 2 mã hàng (3 câu)

### Câu 5. Em chọn 50 chuỗi bán chạy trên FreshRetailNet-50K nhưng thực tế chỉ thuộc 2 mã hàng ở 50 cửa hàng — kết luận xếp hạng mô hình có bị quá hẹp không?
**Trả lời mẫu:** Đúng ạ, đó là lý do khóa luận ghi rõ giới hạn này ở Mục 3.1, Mục 3.7 và Phần V. Vì 50 chuỗi thuộc 50 cửa hàng của 2 mã thực phẩm tươi chủ lực nên chịu cú sốc lịch chung với tương quan chéo phần dư trung bình \(\bar{r} = 0{,}378\). Để không suy luận quá tay, em làm hai việc: (1) dùng bootstrap theo khối ngày đồng bộ cả 50 cửa hàng, qua đó cho thấy Panel–ETS (11,85%) thực tế ngang nhóm đầu với Holt–Winters giảm dần (12,12%) và Tổ hợp thích nghi (12,27%); và (2) mở rộng kiểm chứng sang 150 chuỗi chia 3 tầng tốc độ bán (Bảng 3.6), nơi hàm \(L_1\) suy biến về 0 ở nhóm bán chậm còn Croston–SBA dẫn đầu (69,47%).

### Câu 6. Vì sao trên 50 chuỗi này lại bỏ qua các mô hình học sâu đa chuỗi mạnh như TFT hay PatchTST?
**Trả lời mẫu:** Khóa luận giới hạn đối chứng học sâu ở nhóm huấn luyện đơn chuỗi (Random Forest, XGBoost, GRU) để làm rõ hạn chế của học phi tuyến đơn chuỗi khi lịch sử mỗi mã hàng chỉ dài 60–90 ngày. Em chưa cài đặt các kiến trúc học sâu đa chuỗi cỡ lớn như TFT hay PatchTST do hạn chế phần cứng GPU cục bộ và quy mô mẫu ngắn; vì vậy, nhận định ưu thế của Panel–ETS được giới hạn trong phạm vi các mô hình đã chạy, không suy rộng sang mọi mạng học sâu đa chuỗi hiện đại.

### Câu 7. Trong thí nghiệm khôi phục cầu ẩn (1.504 ngày), vì sao đứt kệ 1 giờ cuối tối (S1) ước lượng co rút lại thua doanh số thô?
**Trả lời mẫu:** Vì từ 21:00 đến 22:00 là khung giờ vắng khách, chỉ chiếm 2,11% lượng bán cả ngày, trong khi phép nhân tỷ lệ theo giờ giả định sức mua phân bố khá đều trong 16 giờ mở cửa. Khi nhân bù đều theo 1/16 giờ, ước lượng bị kéo cao lên tạo WAPE 3,74% (lệch \(-3{,}73\%\)), kém hơn dùng thẳng doanh số quan sát (2,11%). Phát hiện này giúp đặt ra một quy tắc thực tế: chỉ nên kích hoạt bù cầu khi thời gian trống kệ từ 2 giờ trở lên (S2–S5, nơi sai số hạ về 3,04%–8,25%).

---

## Nhóm 3 — Đối chiếu công bằng Base-Stock \(q^*\) trong quản lý tồn kho (4 câu)

### Câu 8. Khi so công bằng với Base-Stock dùng đúng phân vị \(q^*\) trên 30 hạt giống, ưu thế của Newsvendor chỉ còn \(d_z = 0{,}07\text{--}0{,}21\) — vậy mô hình Newsvendor còn đóng góp gì?
**Trả lời mẫu:** Kết quả so sánh công bằng ở Mục 3.3 cho thấy phần lớn cải thiện so với quy tắc đặt hàng tĩnh (vốn nâng lãi từ 292,04 lên 421,24 triệu VND) thực chất đến từ **cơ chế cập nhật động theo phân vị tới hạn \(q^*\)** và **ràng buộc khả thi chu kỳ FEFO theo ngày nguyên**, chứ không phải vì phân phối chuẩn vượt trội phân vị thực nghiệm. Giá trị thực tiễn của khung đề xuất nằm ở chỗ nó kết nối tường minh giá bán, giá vốn, hạn dùng, phương sai trễ giao hàng và quy cách thùng vào một quy tắc vận hành giải thích được cho quản lý kho, đồng thời cảnh báo bất khả thi khi thời gian giao vượt trần hạn dùng.

### Câu 9. Ở chế độ đứt gãy nguồn cung 30 hạt giống, Newsvendor có trần FEFO (144,17 triệu) lại thua Base-Stock \(q^*\) không trần (149,04 triệu) — điều này nói lên điều gì?
**Trả lời mẫu:** Trong kịch bản nguồn cung đứt gãy kéo dài, kệ hàng thường xuyên rơi vào trạng thái cạn tồn và nhu cầu dồn sang kỳ sau. Lúc đó, trần FEFO cố định chặn mức tồn mục tiêu tại \(\lceil \mu_d H_{\max}\rceil\) (cắt phần tồn an toàn về 0), làm chậm tốc độ bù hàng so với chính sách không trần. Kết quả này cho thấy trần FEFO bảo vệ tốt chống hủy hàng ở chế độ bình thường và tăng cầu, nhưng khi đối mặt đứt gãy cung kéo dài cần có cơ chế nới trần tạm thời hoặc điều chỉnh chu kỳ rà soát.

### Câu 10. Công thức chi phí dư hàng \(c_o\) dùng đại diện tuyến tính \(c_{\text{unit}} H_{\text{eff}}/L_{\text{shelf}}\) chỉ là heuristic; tại sao không giải tối ưu đa kỳ chính xác?
**Trả lời mẫu:** Đúng ạ, em đã ghi rõ đây là đại diện tuyến tính (heuristic) thay cho hàm hao hụt đa kỳ chính xác ở Chương 1 và Phần V. Trong vận hành đa chi nhánh với hàng chục mã sản phẩm, giải quy hoạch động đa kỳ theo từng độ tuổi lô bị bùng nổ không gian trạng thái (curse of dimensionality), còn học tăng cường sâu (như DQN) đòi hỏi dữ liệu huấn luyện rất lớn và khó giải thích cho người vận hành. Thay vì giả định công thức tuyến tính luôn đúng, em kiểm định trực tiếp chính sách này trên mô phỏng kho lô FEFO đa kỳ đầy đủ trên 50 chuỗi cầu thực và kiểm tra độ nhạy qua 8 kịch bản thông số kinh tế.

### Câu 11. Tự tương quan nhu cầu ảnh hưởng thế nào tới phương sai chân trời đặt hàng?
**Trả lời mẫu:** Trên 50 chuỗi cầu thực FreshRetailNet-50K, nhu cầu ngày có tự tương quan dương rõ rệt, khiến độ lệch chuẩn tổng cầu đa ngày thực tế lớn gấp \(1{,}34\text{--}1{,}35\times\) (hàng tươi 7 ngày) và \(1{,}98\text{--}2{,}00\times\) (hàng lạnh 14 ngày) so với công thức độc lập \(\sqrt{H}\sigma_d\). Khi thay bằng bộ ước lượng phương sai Newey–West hoặc phương sai khối trượt \(H\) ngày (Bảng 3.13), lợi nhuận mô phỏng cải thiện nhất quán thêm từ \(+0{,}56\) đến \(+3{,}97\) triệu VND/chuỗi trên cả bốn chế độ cầu quan sát lẫn cầu khử kiểm duyệt.

---

## Nhóm 4 — Giả định lợi nhuận mô phỏng trên cầu thực (3 câu)

### Câu 12. FreshRetailNet-50K không có giá bán, giá vốn hay chi phí hủy thực; vậy các con số triệu VND ở Bảng 3.11 có đáng tin không?
**Trả lời mẫu:** Em luôn gọi rõ các giá trị VND này là *lợi nhuận mô phỏng theo kịch bản đặt trên nhu cầu thực*, không phải lợi nhuận kế toán của doanh nghiệp thật. Để bảo đảm kết luận không phụ thuộc vào hệ số quy đổi \(10\times\) hay giả định phạt mất thiện cảm \(g = 0{,}5\,c_{\text{unit}}\), khóa luận tách hai lớp bằng chứng ở Bảng 3.12: trước hết là các chỉ số vận hành bất biến thang đo (tỷ lệ phục vụ tăng từ 81,6% lên 91,8% với 0 hàng hủy), tiếp theo là ma trận độ nhạy 8 kịch bản gồm thang gốc \(1\times\) không nhân và kịch bản thuần kế toán không phạt thiện cảm (\(g = 0\)), nơi cỡ hiệu ứng vẫn duy trì \(d_z = 1{,}58\text{--}1{,}87\) trên 49–50/50 chuỗi.

### Câu 13. Vì sao kịch bản tăng giá vốn +20% lại cho mức tăng tương đối tới +205,2%? Có phải con số bị thổi phồng không?
**Trả lời mẫu:** Không phải hiệu quả tăng đột biến, mà là hiệu ứng mẫu số nhỏ — và em đã giải thích trực tiếp ngay trong Mục 3.3.4 và chú thích Bảng 3.12. Khi tăng giá vốn 20%, biên gộp co còn 14,3% nên lợi nhuận mô phỏng của Base-Stock tụt sát ngưỡng hòa vốn (6,50 triệu VND); chia chênh lệch tuyệt đối \(+13{,}35\) triệu cho mẫu số nhỏ tạo ra tỷ lệ +205,2%. Nếu nhìn chênh tuyệt đối (\(+13{,}35\) triệu so với mức nền \(+14{,}36\) triệu) và cỡ hiệu ứng (\(d_z = 1{,}586\)), mức cải thiện thực chất hoàn toàn nhất quán với các kịch bản còn lại.

### Câu 14. Phần đóng góp riêng của khoảng CQR vào đặt hàng chỉ là +0,10 triệu VND/chuỗi; vậy nối CQR vào tồn kho có thực sự cần thiết không?
**Trả lời mẫu:** Đúng là trên tập 50 chuỗi tươi 7 ngày, đóng góp riêng của độ lệch chuẩn trích từ CQR so với độ lệch chuẩn thực nghiệm quanh Panel–ETS là khiêm tốn (\(+0{,}10\) triệu VND/chuỗi, \(51{,}09\) so với \(50{,}99\), \(d_z = 0{,}42\)). Điều này chỉ ra một phát hiện thực tế: yếu tố chi phối kết quả tồn kho là độ chính xác dự báo điểm, tính khả thi chu kỳ FEFO và tự tương quan phương sai chân trời; còn giá trị lớn nhất của CQR nằm ở khả năng cung cấp biên rủi ro không tham số trực quan cho quản lý kho và kiểm tra thanh khoản dòng tiền.

---

## Nhóm 5 — Định vị "Bản sao Số" so với thực tế triển khai (3 câu)

### Câu 15. Hệ thống chưa kết nối máy POS hay kho vật lý, lại dùng dữ liệu mô phỏng — gọi là "Bản sao Số" có quá tay không?
**Trả lời mẫu:** Theo đúng thang ba cấp của Kritzinger và cộng sự mà khóa luận dẫn ở Phần I và Phần II, hệ thống hiện chưa đạt mức Bản sao Số đầy đủ (vốn đòi hỏi đồng bộ hai chiều thời gian thực với thực thể vật lý). Vì vậy, tên đề tài đã giới hạn rõ là **"nguyên mẫu Bản sao Số"**, và toàn bộ báo cáo định vị đây là *nguyên mẫu hỗ trợ ra quyết định theo hướng Bản sao Số trên sổ cái kế toán kép mô phỏng*. Cách làm này cho phép kiểm chứng chặt cơ chế liên kết dữ liệu — mô hình — sổ phê duyệt trước khi viết đầu nối sang POS thực địa.

### Câu 16. Dữ liệu mô phỏng nội bộ do em tự sinh, sao tránh được vòng lặp tự khớp (circularity)?
**Trả lời mẫu:** Để tránh vòng lặp tự khớp, khóa luận áp dụng hai biện pháp: (1) công bố đầy đủ cơ chế sinh dữ liệu (DGP) ở Phần III để người đọc thấy rõ chỗ nào dữ liệu mô phỏng khớp giả định mô hình — ví dụ quy luật "mua đều rồi rời bỏ hẳn" làm BG/NBD đạt AUC 0,9896 trên tập nội bộ; và (2) kiểm chứng độc lập toàn bộ mô hình dự báo, tồn kho và khách hàng trên ba bộ dữ liệu bán lẻ công khai (FreshRetailNet-50K, UCI Online Retail II, MRTS). Nhờ kiểm định chéo này mới phát hiện được các giới hạn thật như BG/NBD–Gamma–Gamma kém mốc đơn giản ở khách mua một lần trên UCI.

### Câu 17. Cơ chế Snapshot MVCC chỉ dùng khi dựng ảnh chụp bộ nhớ, còn SQL mở chạy giao dịch chỉ đọc riêng — vậy có đảm bảo không lệch số không?
**Trả lời mẫu:** Khi dựng ảnh chụp bảng điều hành, tối đa 3 kết nối chạy song song trên cùng mã ảnh chụp MVCC để toàn bộ 8 thẻ cùng một mốc giao dịch. Khi người dùng hỏi SQL tự do sau đó, thay vì treo giao dịch ảnh chụp dài hạn (dễ gây phình bộ nhớ PostgreSQL), máy chủ mở giao dịch chỉ đọc riêng có gắn cận trên thời gian đúng bằng mốc đồng bộ của ảnh chụp hiện hành và đọc từ các bảng tổng hợp lũy tiến. Kịch bản kiểm chứng trực tiếp ở Mục 4.1 cho thấy 20/20 phép đối chiếu qua 10 nhóm chỉ tiêu cốt lõi giữa bảng điều hành và trợ lý AI đều trùng khớp 0,0% sai lệch.

---

## Nhóm 6 — Bảo mật, phân quyền RBAC phía trình duyệt và PII (3 câu)

### Câu 18. Phân quyền 4 vai trò chỉ lọc ở trình duyệt và PII chỉ che ở tầng hiển thị/CSV — tại sao em vẫn đánh giá hệ thống an toàn?
**Trả lời mẫu:** Khóa luận phân định rất rõ hai phạm vi ở Chương 2, Chương 4 và Phần V: kết quả chặn 35/35 mẫu tấn công thuộc 5 họ đe dọa chỉ khẳng định hiệu quả phòng thủ cho nhánh **Text-to-SQL và HTTP API cục bộ** (chống chèn mã SQL, chống bom cây cú pháp AST > 700 nút, chống CSRF, cô lập phiên và chặn leo đường dẫn tệp). Ngược lại, bộ chọn 4 vai trò hiện chỉ là bộ lọc góc nhìn ở trình duyệt và che PII áp dụng ở tầng hiển thị/CSV; nếu triển khai đa người dùng trên mạng công cộng, hệ thống bắt buộc bổ sung xác thực OAuth 2.0/OIDC, phân quyền RBAC cưỡng chế tại máy chủ và mã hóa cột CSDL.

### Câu 19. Luật Bảo vệ dữ liệu cá nhân số 91/2025/QH15 và Nghị định 356/2025/NĐ-CP có đúng số hiệu và phạm vi áp dụng không?
**Trả lời mẫu:** Dạ đúng ạ: Luật Bảo vệ dữ liệu cá nhân số 91/2025/QH15 được Quốc hội ban hành ngày 26/06/2025 và Nghị định số 356/2025/NĐ-CP được Chính phủ ban hành ngày 31/12/2025 (thay thế Nghị định 13/2023/NĐ-CP), cả hai cùng có hiệu lực từ ngày 01/01/2026. Khóa luận tham chiếu định hướng của khung pháp lý này để tích hợp nút che ẩn danh PII đồng bộ trên bảng, biểu đồ, câu trả lời trợ lý và tệp CSV, đồng thời nêu rõ nguyên mẫu chưa bao phủ phần hồ sơ pháp lý doanh nghiệp như đánh giá tác động xử lý dữ liệu hay quản lý sự đồng ý của chủ thể.

### Câu 20. Kiểm tra cây cú pháp AST có thể bị qua mặt bởi câu truy vấn hợp lệ cú pháp nhưng sai ngữ nghĩa nghiệp vụ không?
**Trả lời mẫu:** Có thể xảy ra, và chính thử nghiệm trên 15 câu liên bảng ngoài khung (Bảng 3.21) cùng ca lỗi ban đầu trên bộ khóa SHA-256 (39/40) đã chỉ ra đúng hiện tượng này: truy vấn hoàn toàn hợp lệ AST và chỉ đọc nhưng gom sai bảng hoặc áp nhầm giới hạn dòng. Vì vậy, bên cạnh lớp kiểm định AST (danh sách trắng 19 hàm, 25 bảng và trần 700 nút), hệ thống bổ sung lớp **hậu kiểm ngữ nghĩa sau AST** đối chiếu chiều gom nhóm, bộ lọc, giới hạn dòng và hai kỳ so sánh giữa cây cú pháp SQL với trạng thái hội thoại, kết hợp bước cho người dùng xem trước và xác nhận kế hoạch trước khi thực thi.

---

## Nhóm 7 — Chi tiết kỹ thuật: ACI, cấu hình SLM 7,6B vs 1,5B và độ trễ web (3 câu)

### Câu 21. Chương 1 giới thiệu ACI nhưng Bảng 3.4 và 3.5 không có cột ACI — có phải em quên chạy không?
**Trả lời mẫu:** Không phải quên chạy mà do đặc tính thuật toán cập nhật trực tuyến của ACI (đã giải thích ở Mục 3.2.2). ACI cập nhật mức rủi ro \(\alpha_{t+1}\) sau từng bước với tốc độ học \(\gamma_{\text{ACI}} = 0{,}05\), nên cần chuỗi tuần tự liên tiếp đủ dài mới kịp hội tụ. Do đó, trên 5 cửa sổ ngắn 7 ngày của FreshRetailNet-50K (Bảng 3.4–3.5), khóa luận đối chiếu Split-CQR, Conformal theo khối gần nhất và NexCP; còn ACI được đánh giá ở Bảng 3.7 trên chuỗi 28 ngày liên tiếp (bao phủ 89,29%) và chuỗi 12 tháng doanh số bán lẻ Hoa Kỳ (bao phủ 91,67%).

### Câu 22. Tại sao phần đánh giá độ chính xác AI dùng mô hình 7,6B nhưng phần kiểm thử áp lực 1.500 ca lại dùng mô hình 1,5B?
**Trả lời mẫu:** Hai thí nghiệm phục vụ hai mục tiêu đo khác nhau trên cùng máy trạm CPU thuần không GPU. Bộ đánh giá 250 câu ở Chương 3 đo chất lượng định tuyến và diễn đạt tiếng Việt nên dùng cấu hình mặc định 7,6 tỷ tham số. Ngược lại, chiến dịch áp lực 1.500 tình huống hỗn hợp ở Chương 4 tập trung đo độ bền của máy chủ HTTP, bộ đệm LRU, Singleflight, Circuit Breaker và bể kết nối PostgreSQL dưới tải liên tục (508,74 giây), nên dùng cấu hình gọn 1,5 tỷ tham số để giữ tốc độ sinh tải cao trên CPU.

### Câu 23. Tại sao độ trễ đuôi \(p_{95}\) của bộ kiểm thử web (122 ca) lên tới 7.931,2 ms trong khi \(p_{50}\) chỉ 184 ms?
**Trả lời mẫu:** Độ trễ \(p_{50} = 184{,}0\,\text{ms}\) phản ánh các tác vụ chuẩn đọc bảng điều hành, công cụ đơn định (\(< 5\,\text{ms}\)) và SQL trên bảng tổng hợp ngày. Đuôi \(p_{95} = 7.931{,}2\,\text{ms}\) chỉ rơi vào khoảng 5% ca nặng nhất gồm các lượt hội thoại tổng hợp dữ liệu nhiều năm chưa có trong bộ đệm LRU và các câu vượt ngoài công cụ phải gọi mô hình 7,6 tỷ tham số chạy suy luận trên CPU thuần để viết tóm tắt tiếng Việt. Khi chạy trên tải hỗn hợp chuẩn 5.000 yêu cầu ở Chương 4 với bể kết nối và đệm ảnh chụp nén sẵn, \(p_{95}\) ở 32–64 luồng giữ ở mức 667–1.248 ms với 0% lỗi.

---

## Nhóm 8 — Mốc thời gian holdout 12/12/2026 vs ảnh chụp 10/12/2026 & BG/NBD (2 câu)

### Câu 24. Tập holdout mô phỏng kéo tới 12/12/2026 trong khi ảnh chụp giao diện lấy ngày 10/12/2026 — có bị rò rỉ "dữ liệu tương lai" không?
**Trả lời mẫu:** Không bị rò rỉ vì hai nhánh hoàn toàn tách biệt về mục đích (đã làm rõ ở Phần III và Mục 3.6). Bộ mô phỏng doanh nghiệp sinh sẵn khung lịch đến hết 12/12/2026 theo hạt giống cố định 42; khi đánh giá dự báo, mọi mô hình chỉ được phép huấn luyện trên dữ liệu đến hết ngày 14/11/2026 (1.779 ngày) rồi kiểm tra trên 28 ngày kế tiếp (15/11–12/12/2026) đã đóng dấu SHA-256. Còn các ảnh chụp giao diện lấy vào ngày 10/12/2026 chỉ nhằm minh họa trạng thái vận hành của ứng dụng, không dùng trong nhánh huấn luyện hay chấm điểm dự báo.

### Câu 25. Trên khách hàng thực UCI Online Retail II, BG/NBD–Gamma–Gamma kém mốc đơn giản ở nhóm mua một lần và không vượt hiệu chỉnh Holm ở \(Q_4\) — vậy có nên dùng trong thực tế không?
**Trả lời mẫu:** Kết quả kiểm định trên 4.966 khách hàng thực cho thấy nên tách rõ hai bài toán thay vì dùng chung một công thức. Với bài toán **phân loại xác suất mua lại**, số đơn kỳ vọng \(\mathbb{E}[Y(183)]\) của BG/NBD đạt \(\mathrm{AUC} = 0{,}8073\), vượt hồi quy Logistic có ý nghĩa thống kê (\(0{,}7968,\; p = 0{,}002\)) — rất phù hợp để xếp hạng nhóm khách cần chăm sóc. Ngược lại, với bài toán **ước lượng chi tiêu bằng tiền**, chỉ nên áp dụng cho nhóm khách đã có lịch sử mua lặp (\(x \ge 1\)) thay vì khách mua một lần (\(x = 0\)), và cần chuẩn hóa thang đo tiền tệ để tránh hiện tượng phồng tham số \(p_{\text{GG}}\) khi có phạt \(L_2\).
