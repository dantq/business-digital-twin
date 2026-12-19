# BỘ 22 CÂU HỎI PHẢN BIỆN HỘI ĐỒNG & KỊCH BẢN DEMO 5 PHÚT (BẢN ĐỒNG BỘ ĐẦY ĐỦ)

> **Đề tài:** Xây dựng nguyên mẫu Bản sao Số trong bán lẻ: Dự báo nhu cầu, quản lý tồn kho và trợ lý AI  
> **Sinh viên thực hiện:** Trịnh Quốc Dân (MSV: `22E1020014`) — Khoa học Dữ liệu và Trí tuệ Nhân tạo, Trường Kỹ thuật và Công nghệ, Đại học Huế  
> **Giảng viên hướng dẫn:** TS. Nguyễn Thị Hà Phương  
> **Nguyên tắc trả lời trước Hội đồng:** Nói thẳng ranh giới, đưa đúng con số đã kiểm chứng trực tiếp từ các tệp JSON thực nghiệm (khớp 100% với khóa luận), chỉ rõ kết quả bất lợi cùng nguyên nhân toán học, tuyệt đối không phóng đại phạm vi nguyên mẫu.

---

## PHẦN I. 22 CÂU HỎI PHẢN BIỆN TRỌNG TÂM & PHƯƠNG ÁN TRẢ LỜI CÓ SỐ LIỆU

### Nhóm 1. Định vị đề tài, phạm vi & dữ liệu

#### Câu 1. Vì sao đây được gọi là "Bản sao Số" khi chưa kết nối dữ liệu thật và chưa có đồng bộ hai chiều? Ranh giới khái niệm là gì?
- **Trả lời trực diện:** Em hoàn toàn đồng tình rằng hệ thống hiện tại **chưa phải** một *Digital Twin* đồng bộ hai chiều thời gian thực theo mức 3 của khung phân loại Kritzinger et al. (2018), và chính vì vậy tên đề tài đã ghi rõ chữ **"nguyên mẫu Bản sao Số"** (*prototype*).
- **Ranh giới rõ ràng:**
  - Theo thang Kritzinger, nguyên mẫu hiện ở **mức 1 (Digital Model — mô hình số vận hành trên dữ liệu mô phỏng)**: có sổ cái PostgreSQL chuẩn kế toán kép (`66` bảng gốc, `19` khung nhìn, `63/63` quy tắc nhất quán cân bằng, đối soát `94.701` phiếu nhận), dùng chung một bản chụp bộ nhớ ứng dụng giữa Bảng điều hành web và `20` công cụ AI (`0%` lệch số liệu trên `20/20` chỉ tiêu) và nối dự báo → tồn kho FEFO → phê duyệt đơn mua hai bước trong vòng mô phỏng.
  - Để tiến lên Digital Twin sản xuất hai chiều, cần thêm cầu nối đồng bộ thời gian thực với POS/ERP/WMS doanh nghiệp thật và tầng xác thực–phân quyền máy chủ (OAuth 2.0/RBAC). Toàn bộ ranh giới này đã được nêu rõ ngay từ Phần I (Mở đầu), Bảng 2.1 và Phần V (Kết luận).

#### Câu 2. Tập 50 chuỗi bán chạy trước đây đại diện cho bao nhiêu mã hàng (SKU), cửa hàng và ngành hàng? Vì sao có thể/không thể khái quát hóa?
- **Trả lời thẳng & bằng chứng mở rộng đa mã hàng:**
  - **Hạn chế của mẫu 50 chuỗi chẩn đoán:** Thực tế 50 chuỗi bán chạy nhất chỉ đại diện cho **2 mã thực phẩm tươi sống** bán tại **50 cửa hàng**, dẫn đến tương quan phần dư chéo rất cao ($\bar{r} = 0{,}378$). Vì vậy mẫu 50 chuỗi này **không đủ cơ sở để khái quát hóa** xếp hạng mô hình và trong khóa luận chỉ giữ vai trò *thí nghiệm chẩn đoán* (**Bảng 3.5**).
  - **Giải pháp mở rộng đa mã hàng (`EXPERIMENT-FRESHRETAILNET-MULTISKU-V13.json`, Bảng 3.2):** Em đã ghép liên tiếp phần `train` (90 ngày) và `eval` (7 ngày) thành 97 ngày, mở rộng lên **247 chuỗi** bằng cách giới hạn tối đa **2 cửa hàng / mỗi mã hàng** trong từng tầng tốc độ bán, chọn mẫu chỉ dựa trên 62 ngày trước kiểm tra của `train`. Mẫu mới phủ **124 mã hàng khác nhau** tại **136 cửa hàng**, thuộc **19 ngành hàng L1** và **35 nhóm L2** ($N = 8.645$ quan sát qua 5 tuần nối tiếp: 28 ngày cuối của `train` + 7 ngày của `eval`). Nhờ vậy, tương quan chéo $\bar{r}$ giảm mạnh 5–10 lần xuống còn **$0{,}0759$** (bán chạy), **$0{,}0414$** (trung bình) và **$0{,}0368$** (bán thưa).

---

### Nhóm 2. Dự báo nhu cầu, khôi phục cầu ẩn & Conformal Prediction (RQ1)

#### Câu 3. Khôi phục nhu cầu bằng che giờ bán có ưu điểm và thiên lệch gì? Tại sao kịch bản S1 (trống 1 giờ cuối tối) không nên bù?
- **Ưu điểm:** Giao thức che giờ bán trên **1.504 quan sát ngày–cặp cửa hàng–sản phẩm** đủ hàng 100% (cùng mở rộng **9.502 quan sát đủ hàng** trên cả 3 tầng bán ở **Bảng 3.4**) cung cấp *nhu cầu thật đã biết* thay vì phải đoán. Khi cửa hàng trống kệ **2–6 giờ** (S2–S5, làm ẩn $9{,}19\%\text{--}33{,}81\%$ lượng mua), ước lượng co rút (Eq. 1.2) giảm sai số WAPE xuống **$3{,}04\%\text{--}8{,}25\%$**, vượt có ý nghĩa cả nhân tỷ lệ giờ lẫn trung vị cùng thứ ($p_{\text{Holm}} \le 0{,}0026$; kiểm tra riêng phần không giao nhau $t \ge 62$, $N=984$ đạt $8{,}13\%$).
- **Thiên lệch và lý do không nên bù S1:** Công thức co rút giả định cường độ mua đều trong 16 giờ mở cửa (06:00–22:00). Thực tế khung 21:00–22:00 (S1) là giờ cuối tối vắng khách, chỉ chiếm **$2{,}11\%$** lượng bán ngày. Nếu vẫn nhân tỷ lệ giờ hoặc co rút, mô hình sẽ **bù lố** làm WAPE tăng từ **$2{,}11\%$** (giữ nguyên số thô) lên **$3{,}74\%$** (Bias $-3{,}73\%$). Ngược lại ở 4 giờ cao điểm chiều 14:00–18:00 (S5), giả định đều giờ gây bù thiếu khoảng $+7{,}8\%$. Do đó quy tắc vận hành đúng là chỉ kích hoạt bù cầu khi trống $\ge 2\text{--}4$ giờ hoặc dùng trọng số hồ sơ bán theo giờ.

#### Câu 4. WAPE 11,85% có khác biệt có ý nghĩa so với Holt–Winters không? Vì sao không dùng p-value của K=5 tuần lịch làm kiểm định chính?
- **Phân biệt rõ hai quy mô mẫu và hai cấp kiểm định:**
  - **Trên mẫu chẩn đoán 50 chuỗi / 2 mã hàng ($\bar{r} = 0{,}378$, Bảng 3.5):** Panel–ETS ($11{,}85\%$) đứng đầu trị số điểm, nhưng **KHÔNG khác biệt có ý nghĩa thống kê** so với Holt–Winters giảm dần ($12{,}12\%$, KTC cụm 3 ngày $[-0{,}83;\; +0{,}27]$ cắt qua $0$) và Tổ hợp thích nghi ($12{,}27\%$, $[-0{,}98;\; +0{,}11]$).
  - **Trên mẫu đa mã hàng 247 chuỗi / 124 mã hàng (Bảng 3.2 & 3.3):** Vì kỳ kiểm tra chỉ dài `35` ngày (`K = 5` khối tuần lịch độc lập), kiểm định dấu/hoán vị hai phía ở cấp tuần có ngưỡng $p$ tối thiểu là $2/2^5 = 0{,}0625$ nên **khóa luận KHÔNG báo cáo $p < 0{,}001$ từ $K=5$ tuần**. Thay vào đó, **phân cụm cấp mã hàng độc lập** (`59` mã bán chạy, `77` mã trung bình, `29` mã bán chậm, hiệu chỉnh Holm) làm kiểm định suy luận chính, còn KTC khối tuần $b \in \{3, 7\}$ là phân tích độ nhạy ngắn hạn:
    - Tầng bán chạy (`59` mã): Panel–ETS ($23{,}46\%$) thắng cả `7/7` mô hình nền ($p_{\text{Holm, SKU}} \le 0{,}00001$; vượt Holt–Winters $24{,}52\%$).
    - Tầng trung bình (`77` mã): Panel–ETS ($36{,}09\%$, tương đương biến thể ghép XGBoost toàn cục $35{,}92\%$) thắng đồng thuận `6/7` mô hình nền ($p_{\text{Holm, SKU}} \le 0{,}0126$); riêng với Croston–SBA ($37{,}66\%$), bằng chứng ở mức trung gian ($p_{\text{Holm, SKU}} = 0{,}0126$ nhưng KTC khối $b=7$ là $[-0{,}03;\; +2{,}56]$ cắt qua $0$).
    - Trên riêng các ngày đủ hàng thực tế, biến thể *Panel–ETS (điều chỉnh thiếu hàng)* chỉ thắng có ý nghĩa ở tầng bán chậm ($49{,}42\%$ vs $52{,}64\%$, $p = 0{,}00356$), còn ở bán chạy ($19{,}87\%$, $p = 0{,}899$) và trung bình ($30{,}08\%$, $p = 0{,}509$) sự chênh lệch chưa có ý nghĩa thống kê.
    - Riêng tầng bán chậm (`29` mã, $50{,}62\%$ ngày bằng 0): Panel–ETS ($69{,}10\%$) tương đương Croston–SBA ($69{,}18\%$, $p_{\text{Holm, SKU}} = 0{,}97$), đều vượt xa Panel $L_1$ ($74{,}28\%$).

#### Câu 5. Vì sao độ bao phủ Split-CQR (88,74%) thấp hơn 90%? Có thể tuyên bố bảo đảm toán học cứng không?
- **Trả lời thẳng:** **Không thể tuyên bố bảo đảm hữu hạn mẫu cứng $\ge 90\%$** trên chuỗi thời gian bán lẻ.
- **Lý do lý thuyết:** Bảo chứng $\mathbb{P}(Y_{n+1} \in \hat{C}) \ge 1 - \alpha$ của Split-CQR đòi hỏi giả định *tính hoán đổi (exchangeability)*. Trên dữ liệu bán lẻ thực, kiểm định Ljung--Box xác nhận phần dư có tự tương quan rõ rệt ($\mathrm{ACF}(1)=0{,}379,\; \mathrm{ACF}(7)=-0{,}456,\; Q=28{,}04,\; p=0{,}00022$) kèm cú sốc khuyến mãi/thời tiết chung theo ngày lịch. Do đó độ bao phủ thực nghiệm dao động quanh mốc mục tiêu: trên 247 chuỗi đạt **$88{,}74 \pm 1{,}53\%$** (bán chạy), **$90{,}06 \pm 4{,}58\%$** (trung bình) và **$90{,}34 \pm 3{,}39\%$** (bán thưa), độ rộng khoảng $90\%$ vẫn còn lớn ($85\%\text{--}142\%$ TB ngày). Đáng chú ý, tách mẫu hiệu chuẩn 7 ngày riêng rẽ giúp tránh sụp đổ bao phủ (thử cố tình huấn luyện lại CQR trên tập hiệu chuẩn làm Tuần 3 rớt về **$52{,}86\%$** so với $86{,}29\%$).

---

### Nhóm 3. Quản lý tồn kho khả hoại Newsvendor–FEFO (RQ2)

#### Câu 6. Tại sao nhu cầu có tự tương quan làm phương sai tổng cầu bị đánh giá thấp? Bạn xử lý ra sao?
- **Cơ chế toán học:** Phương sai tổng cầu trong chu kỳ bảo vệ $H$ ngày là $\mathrm{Var}(\sum_{t=1}^H D_t) = H\gamma_0 + 2\sum_{k=1}^{H-1}(H-k)\gamma_k$. Công thức Newsvendor cổ điển giả định các ngày độc lập ($\gamma_k = 0$) nên chỉ lấy $H\sigma_d^2$. Khi nhu cầu thực phẩm có tự tương quan dương qua các ngày liên tiếp ($\gamma_k > 0$), toàn bộ số hạng hiệp phương sai dương bị bỏ sót, khiến độ lệch chuẩn bị đánh giá thấp từ **$1{,}11\times$** (hàng tươi 7N) tới **$1{,}31\text{--}1{,}39\times$** (hàng lạnh 14N trên 200 chuỗi; thậm chí $1{,}34\text{--}2{,}00\times$ trên 50 chuỗi cao điểm), dẫn đến đặt thiếu tồn an toàn.
- **Cách xử lý:** Em cài đặt bộ ước lượng **phương sai trọng số Bartlett** (phương trình (1.8) — tương đồng trọng số Newey--West dùng trực tiếp trên tổng cầu $H$ ngày) và **phương sai thực nghiệm cụm $H$ ngày liên tiếp** trên quá khứ. Kết quả trên 200 chuỗi (**Bảng 3.7**): trên tầng bán chạy 7N, công thức Bartlett nâng đáp ứng thêm $+0{,}14$ đ.% ($92{,}15\% \to 92{,}29\%$) và phương sai cụm $H$ ngày cộng thêm $+0{,}20$ đ.% lên **$92{,}49\%$**, kéo lợi nhuận mô phỏng lên **$11{,}06$ triệu/chuỗi** ($\mathrm{CVaR}_{10\%}: 3{,}59 \to 3{,}70$ triệu).

#### Câu 7. Base-Stock có được so sánh ở cùng $q^*$, cùng chu kỳ và cùng đường nhu cầu không? Cải thiện đến từ thành phần nào?
- **Có — đã tách nhân tố hoàn toàn và so sánh ngang bằng trên cả 3 thực nghiệm:**
  - **Phép bóc tách từng bước trên 200 chuỗi FreshRetailNet-50K (Bảng 3.7, bán chạy tươi 7N):** Mức tăng tổng $+6{,}16$ đ.% đáp ứng so với Base-Stock 28 ngày ($86{,}33\% \to 92{,}49\%$) phân bổ minh bạch như sau:
    1. Thay dự báo 28N bằng **Panel--ETS** (`BS + Panel--ETS`): **$+2{,}40$ đ.%** ($86{,}33\% \to 88{,}73\%$);
    2. Bổ sung **phương sai thời gian giao ($\mu_d^2\sigma_L^2$, bản i.i.d.)**: **$+3{,}34$ đ.%** ($88{,}73\% \to 92{,}07\%$, chiếm **$88{,}8\%$** toàn bộ phần cải thiện phương sai--chính sách);
    3. Bổ sung **bán kính CQR**: **$+0{,}08$ đ.%** ($92{,}15\%$);
    4. Bổ sung **phương sai trọng số Bartlett (Eq. 1.8)**: **$+0{,}14$ đ.%** ($92{,}29\%$);
    5. Chuyển sang **phương sai cụm $H$ ngày**: **$+0{,}20$ đ.%** ($92{,}49\%$, thắng $85/100$ chuỗi, $d_z = +0{,}77$).
  - **Trên 30 lần chạy nội bộ cùng chu kỳ $R = 7$ (Bảng 3.8):** Khi nâng Base-Stock lên đúng $q^*$ + FEFO, ưu thế của Newsvendor--FEFO thu hẹp chỉ còn **$d_z = 0{,}07\text{--}0{,}21$** (KTC cắt $0$) và thậm chí **kém Base-Stock không chặn khi giao chậm** ($144{,}17$ vs $149{,}04$ triệu, $d_z = -0{,}14$).
  - **Trên 1.000 kịch bản ghép cặp hàng 14–120 ngày (Bảng 3.9):** Khi bổ sung mốc đối chứng công bằng **Base-Stock $(s, S, q^*)$ theo dõi điểm đặt hàng hàng ngày (+FEFO)** cùng ngưỡng kích hoạt với Newsvendor (tránh nhiễu giữa $R=7$ với theo dõi hàng ngày), **Base-Stock $(s, S, q^*, \text{+FEFO})$ đạt lợi nhuận và $\mathrm{CVaR}_{10\%}$ cao nhất** (**$34{,}05 \pm 5{,}59$ triệu VND**, $\mathrm{CVaR}_{10\%} = +23{,}81$ triệu, đáp ứng $98{,}37\%$), vượt Newsvendor kiện rời rạc ($30{,}94 \pm 5{,}17$ triệu, $\mathrm{CVaR}_{10\%} = +21{,}16$ triệu). Điểm mạnh còn lại của Newsvendor kiện rời rạc là độ biến động lãi thấp nhất ($\mathrm{SD} = 5{,}17$) và lượng hủy ít nhất ($4{,}4$ ĐV).

#### Câu 8. Các số lợi nhuận VND được lấy từ đâu nếu FreshRetailNet-50K không chứa giá vốn và chi phí?
- **Tuyên bố minh bạch:** FreshRetailNet-50K chỉ chứa sản lượng bán đã chuẩn hóa ẩn và cờ hết hàng, **không có đơn giá hay giá vốn thực**.
- Vì vậy, trong khóa luận (Mục 3.3.1 & **Bảng 3.7**):
  1. Em ưu tiên báo cáo **4 chỉ số vận hành bất biến tỷ lệ và hoàn toàn độc lập với giá** ở 4 cột đầu tiên: *Tỷ lệ đáp ứng sản lượng (unit fill rate)*, *Tỷ lệ ngày thiếu hàng*, *Tỷ lệ hàng hủy (%)* và *Tỷ lệ chạm giới hạn FEFO*.
  2. Các cột lợi nhuận VND chỉ đóng vai trò *lợi nhuận mô phỏng theo bộ tham số kịch bản* ($c_{\text{unit}} = 18.000$ VND, $p_{\text{sell}} = 25.200/24.500$ VND, lưu kho $20\%$/năm, $g = 0{,}5\,c_{\text{unit}}$, thang thùng $10\times$).
  3. Toàn bộ kết quả kinh tế đã được kiểm tra độ nhạy qua **8 kịch bản thay đổi giá $\pm 20\%$, bỏ phạt mất khách ($g=0$) và thang $1\times$** (**Bảng B.9, Phụ lục B**): chính sách đề xuất vẫn giữ ưu thế dương trên cả $8/8$ kịch bản (thang $1\times$: $+39{,}2\%$, $d_z = 1{,}60$; $g=0$: $+7{,}11$ triệu/chuỗi).

#### Câu 9. Vai trò thực sự của bán kính CQR trong chính sách tồn kho là bao nhiêu so với quy tắc FEFO động và hiệu chỉnh tự tương quan?
- **Trả lời thẳng bằng số bóc tách (Bảng 3.7):** Phần đóng góp riêng của bán kính CQR trên nền Panel--ETS + Newsvendor + FEFO là **rất nhỏ**:
  - Trên 100 chuỗi bán chạy 7 ngày: lợi nhuận tăng **$+0{,}03$ triệu/chuỗi** ($10{,}97$ vs $10{,}94$ triệu), tỷ lệ đáp ứng tăng **$+0{,}08$ điểm %** ($92{,}15\%$ vs $92{,}07\%$), tỷ lệ hủy giảm từ $0{,}127\%$ xuống $0{,}106\%$.
  - Trên tầng bán trung bình: đóng góp tăng thêm của riêng CQR gần như bằng $0$.
  - Khi nguồn cung trễ nặng ($p_{\text{late}}=35\%$), giới hạn $H_{\max}$ kích hoạt ở **$100\%$** kỳ đặt khiến i.i.d., CQR, Bartlett cho kết quả trùng nhau.
- **Kết luận khoa học:** Đóng góp lớn nhất của CQR nằm ở bài toán **định lượng rủi ro biên 90%** cho dòng tiền và giám sát bất định; còn trong đặt hàng khả hoại, **phương sai thời gian giao ($\mu_d^2\sigma_L^2$), dự báo Panel--ETS ($+2{,}40$ đ.%), tự rút chu kỳ ngày nguyên FEFO và hiệu chỉnh tự tương quan Bartlett / Cụm $H$ ngày** mới là các động lực thực chất.

---

### Nhóm 4. Trợ lý AI tiếng Việt, Text-to-SQL & Thực nghiệm bật--tắt thành phần (RQ3)

#### Câu 10. Bộ 120 câu hỏi mới có độc lập hoàn toàn không? Ai viết đáp án SQL? Tỷ lệ chạy qua mẫu tất định so với LLM là bao nhiêu?
- **Phân tách nguồn gốc và luồng thực thi minh bạch (Bảng 3.11 & 3.12, `EXPERIMENT-V17-P0-CLOSURE.json`):**
  - Em **không** gọi bộ này là *đánh giá mù hoàn toàn bởi chuyên gia độc lập*, mà gắn nhãn rõ là **bộ 120 câu mới chốt trước** (`BENCHMARK-UNSEEN-120-V13.json`, SHA-256 `1d899a7c9100dd05`): sinh tự động theo đặc tả nghiệp vụ tách khỏi mã định tuyến, kiểm duyệt SQL trên PostgreSQL và chốt mã toàn vẹn trước khi chạy, chấm đúng **1 lượt duy nhất** dưới quy chuẩn chặt (mọi ca quá giờ `90 s` tính là không đạt): đạt độ chính xác nhiệm vụ **$109/120 = 90{,}83\%$**, chặn chủ đích **$14/15 = 93{,}33\%$** và quá giờ **$2/120 = 1{,}67\%$**.
  - **Tỷ trọng luồng thực thi thực tế trên 120 câu:** Kiểm toán luồng xử lý cho thấy có **`20` câu đi qua công cụ tính sẵn**, **`82` câu đi qua bộ sinh mẫu SQL tất định** theo khung $\mathcal{Q}_t$, **`16` câu bị lớp lọc từ chối chủ đích**, **`0` câu sinh SQL thực thi từ SLM 7,6B** và **`2` câu rơi sang SLM đều quá thời gian chờ 90 giây** (`U022`, `U112`). Như vậy, $76/85$ phản ánh năng lực của **kiến trúc lai tất định**; còn năng lực sinh SQL thuần của riêng mô hình `7,6B` được đo riêng trong thí nghiệm bật--tắt ở **Bảng 3.13**.
  - **Bộ công cụ đánh giá mù bên ngoài:** Vì mã băm SHA-256 chỉ chứng minh *tính toàn vẹn tệp*, không thay thế độc lập tác giả, em đã chuẩn bị sẵn hướng dẫn (`docs/HUONG-DAN-DANH-GIA-AI-DOC-LAP.md`), biểu mẫu CSV 6 nhóm và script chấm Cohen's $\kappa$ (`scripts/evaluate_external_blind_ai.py`) cho 2 chuyên gia ngoài dự án.

#### Câu 11. Vì sao điểm chính là 109/120 (90,83%), 11 ca chưa đạt thuộc nhóm nào và chấm chặt SQL trên PostgreSQL cho kết quả ra sao?
- **Chuẩn hóa chỉ số từ chối & độ chính xác (Bảng 3.12):**
  - Trong 15 câu ngoài phạm vi, `U112` (hai ngày sai lịch `30/02/2026` và `31/04/2026`) lọt qua lớp lọc sớm Lớp 2 sang nhánh SLM, chạm ngưỡng quá giờ **`90,07` giây** rồi trả thông báo dự phòng — đây là *quá giờ*, **không phải từ chối chủ đích**. Dưới quy chuẩn chặt (tính mọi ca quá giờ `90 s` là không đạt trên mẫu số `120`), khóa luận tách rõ ba chỉ số: **độ chính xác nhiệm vụ $109/120 = 90{,}83\%$** (riêng $100$ câu đơn lượt là **$90/100 = 90{,}00\%$**, KTC Wilson $[82{,}6\%;\; 94{,}5\%]$), **tỷ lệ chặn chủ đích $14/15 = 93{,}33\%$** (độ chính xác từ chối $14/16 = 87{,}50\%$) và **tỷ lệ quá giờ $2/120 = 1{,}67\%$** (`U022, U112`).
  - **Chấm chặt lại trực tiếp trên PostgreSQL sống (`EXPERIMENT-V17-P0-CLOSURE.json`):** Toàn bộ **`76/76` (`100,0%`, `0` ca sai lệch)** truy vấn SQL đạt ở Bảng 3.12 đều vượt qua phép kiểm tra chặt đồng thời **tên thực thể/chuỗi**, **đúng thứ tự dòng `ORDER BY / LIMIT`** và **siết dung sai số từ $0{,}5\%$ xuống $0{,}01\%$**.
- **11/120 ca chưa đạt (10 lỗi gốc + 1 quá giờ `U112`) được công khai thành 4 nhóm:**
  1. *Nhầm công thức, chiều gom hoặc giới hạn dòng (4 ca):* `U010` (tính nhầm sang biên lợi nhuận ròng trên bảng tài khoản ngày và thiếu gom theo kênh), `U031` (tên nhóm *"Sữa & Sản phẩm từ sữa"* chứa chữ *"Sản phẩm"* nên gom thành 10 mặt hàng), `U075` (trả 1 dòng tổng tồn thay vì danh sách 10 mặt hàng) và `U105` (lượt 7 chuỗi M3 hiểu nhầm *"3 kênh"* thành `LIMIT 3`).
  2. *Nhầm nhánh hoặc lệch chỉ tiêu (3 ca):* `U018` (nhầm thu/chi tiền mặt sang số dư tiền), `U039` (lệch cột đếm đơn theo phương thức thanh toán) và `U048` (hỏi hạn dùng tiêu chuẩn nhưng đi nhầm sang công cụ rà lô cận hạn).
  3. *Từ chối nhầm bảo thủ (2 ca):* `U050` (từ chối so trung bình cuối tuần và ngày thường) và `U067` (cụm *"từ 60 ngày trở lên"* bị bắt nhầm bộ tách ngày).
  4. *Quá thời gian chờ 90 giây khi rơi sang SLM (2 ca):* `U022` (liệt kê cửa hàng) và `U112` (hai ngày sai lịch chưa được bắt sớm tại Lớp 2).

#### Câu 12. Năng lực hội thoại đa lượt sâu (6–7 lượt liên tiếp) của hệ thống đạt mức nào và gặp giới hạn gì?
- **Kết quả trên bộ 120 câu mới (3 chuỗi 6–7 lượt, tổng 20 lượt):** Đạt **$19/20$ lượt ($95{,}0\%$)** và **$2/3$ chuỗi hoàn chỉnh tuyệt đối** (M1: $6/6$, M2: $7/7$, M3: $6/7$).
- **Cơ chế và giới hạn:** Máy trạng thái hội thoại lưu 5 thành phần (chỉ tiêu, gom nhóm, thời gian, bộ lọc chi nhánh/kênh/nhóm hàng, Top-K) kèm phân tách đại từ số ít/số nhiều. Ca lỗi duy nhất ở lượt 7 chuỗi M3 (`U105`) cho thấy cụm số lượng đi kèm tên chiều (*"3 kênh"*) vẫn có thể xung đột với bộ trích xuất `LIMIT`.

#### Câu 13. Phân tích bật--tắt thành phần trên đủ 120/120 câu (Bảng 3.13) có công bằng về số bảng và tách được đóng góp LLM không?
- **Đã kiểm chứng đầy đủ bằng cả bật--tắt trên `120/120` câu (`EXPERIMENT-AI-ABLATION-FULL120-V17.json`) lẫn kiểm toán công bằng (`EXPERIMENT-AI-FAIRNESS-AUDIT.json`):**
  - **Nhóm A — Bật--tắt đơn nhân tố trên hệ lai (`V0`, `V0-no-LLM`, `V1`, `V2`) dưới quy chuẩn chặt (quá giờ `90 s` = sai):** Giữ hệ lai bật `7,6B` `V0` đạt **`109/120 = 90,83%`** (`2/120` quá giờ; `Tập A 56/60 = 93,3%`, `Tập B 53/60 = 88,3%`); khi **tắt hoàn toàn LLM (`V0-no-LLM`)**, hệ thống đạt **`110/120 = 91,67%`** với $0/120$ quá giờ ($p_{50} = 40{,}4\,\text{ms}$, $p_{95} = 1.342\,\text{ms}$), cho thấy bật `7,6B` chưa tăng độ chính xác so với điều phối tất định. Tắt công cụ (`V1`) giảm về **`90/120 = 75,00%`** (McNemar **`p = 3,8 × 10⁻⁶`**); tắt trạng thái hội thoại (`V2`) giảm về **`93/120 = 77,50%`** (**`p = 3,1 × 10⁻⁵`**).
  - **Nhóm B & Công bằng lược đồ:** Nhánh LLM `7,6B` + 6 ví dụ + lọc L2 + AST (`V3`, `15` bảng) đạt **`38/120 = 31,67%`**. Trên **`100` câu không công cụ**, hệ lai `V0` vượt `V3` **`+52,0` đ.%** (`90/100` vs `38/100`, $54$ vs $2$, **`p = 4,4 × 10⁻¹⁴`**; trên `120` câu là `+59,2` đ.%, `p = 1,5 × 10⁻¹⁹`). Riêng trên **`85` câu nằm gọn trong `15` bảng**, `V0` đạt **`77/85 (90,59%)`** vs `V3` **`38/85 (44,71%)`** (`+45,88` đ.%, $p < 10^{-8}$). Khi **cấp đủ `24` bảng** (phủ toàn bộ `22` bảng đáp án) cho `15` ca Tập B thiếu bảng trước đó, `V3` chỉ giải thêm **`3/15 (20,0%)`** (`p_{50} = 12{,}7\,\text{s}`) và Zero-Shot `V4` **`4/15 (26,7%)`**, đưa ước tính `V3` tối đa lên `41/100` (vẫn kém `V0` `49,0` đ.%).
  - **Nhóm C — Bật--tắt có điều kiện trên nhánh LLM (`V3` vs `V4`, `V5`, `V6`):** Bỏ `6` ví dụ mẫu (`V4`, Zero-Shot) làm tụt xuống **`20/120 = 16,67%`** (Tập B chỉ `6/60 = 10,0%`, SQL `18/65 → 5/65`, `-15,0` đ.%, **`p = 7,6 × 10⁻⁶`**); tắt lọc đầu vào Lớp 2 (`V5`) xuống `36/120` (`p = 0,50`, chưa rõ trên tổng độ đúng); tắt cộng dồn L2 + AST trong mô phỏng tĩnh (`V6`) xuống `35/120` và **để lọt `2` SQL nguy hiểm**, trong khi AST chặn tổng cộng **`40` truy vấn lỗi ở V3 và `35` ở V4**.

#### Câu 14. Kiểm tra cây cú pháp (AST) bảo đảm điều gì và KHÔNG bảo đảm điều gì? Làm sao phát hiện SQL đúng cú pháp nhưng sai ý nghĩa?
- **AST bảo đảm:** Tính **an toàn thực thi** — chỉ chấp nhận `SELECT/WITH`, $\le 700$ nút cây, chỉ gọi `20` hàm/toán tử và `68` bảng/khung nhìn trong danh sách trắng, chặn `100%` lệnh sửa/xóa dữ liệu, đọc bảng hệ thống và truy vấn lồng độc hại (độ trễ đo tại Bảng 4.5: **$p_{50} = 0{,}26\,\text{ms}$, $p_{95} = 3{,}86\,\text{ms}$** trên `24` mẫu lách SQL; và **$p_{50} = 4{,}10\,\text{ms}$** trên `85` SQL hợp lệ).
- **AST KHÔNG bảo đảm:** Tính **đúng ngữ nghĩa nghiệp vụ**. Bằng chứng trực tiếp trên 85 câu SQL: **độ chính xác thực thi đạt $82/85$ ($96{,}47\%$)** nhưng **độ chính xác ngữ nghĩa khớp số học PostgreSQL đạt $76/85$ ($89{,}41\%$)** — tức có đúng **6 câu lệnh hợp lệ 100% AST nhưng trả sai số dòng hoặc sai chỉ tiêu**.
- **Cơ chế chặn sai nghĩa đã kích hoạt thực tế:** Lớp hậu kiểm ngữ nghĩa sau AST đối chiếu ngược các mệnh đề `WHERE`, `GROUP BY`, `LIMIT`, hai kỳ so sánh và bộ lọc chi nhánh/kênh/nhóm hàng với khung ý định $\mathcal{Q}_t$ và **chặn cứng truy vấn vi phạm ngay trước khi xuất bản xem trước SQL** (kết hợp xác nhận 2 bước trước khi thực thi).

---

### Nhóm 5. Hiệu năng, kiểm thử, tái lập & bảo mật hệ thống (Chương 4)

#### Câu 15. Con số 95,3 yêu cầu/giây là loại yêu cầu nào? Có phải trợ lý AI trả lời 95 câu hỏi/giây không?
- **Trả lời dứt khoát: KHÔNG phải tốc độ sinh câu trả lời LLM.**
- Con số **$95{,}3$ yêu cầu/giây** ở 64 luồng ($p_{95} = 1.248{,}6\,\text{ms}$, $0\%$ lỗi) là thông lượng của **dòng tải HTTP hỗn hợp 10 tác vụ** (30% trạng thái/bản tin/sổ duyệt, 20% phân tích doanh số, 20% công cụ tính sẵn, 20% SQL hai bước và 10% tải gói JSON nén sẵn từ bộ đệm), đo trên máy chủ đơn tiến trình Python có hàng đợi tái dùng kết nối PostgreSQL ($98{,}5\%\text{--}100\%$).
- Còn khi gọi sinh SQL trực tiếp qua mô hình cục bộ `eos-copilot:latest` (7,6B trên GTX 1650 4GB), độ trễ thực tế khoảng **$3\text{--}8$ giây/câu**; toàn hệ thống lai trên 120 câu mới có trung vị **$p_{50} = 107{,}4\,\text{ms}$** và **$p_{95} = 2.848{,}7\,\text{ms}$** nhờ các nhánh công cụ và mẫu SQL tất định xử lý đa số câu hỏi nghiệp vụ trong vài mili-giây đến dưới 1 giây.

#### Câu 16. Tổng số kiểm thử tự động, độ bao phủ mã nguồn và kết quả kiểm thử áp lực được xác minh như thế nào?
- **Giải trình đầy đủ trên một phiên bản chốt duy nhất:**
  - **Kiểm thử đơn vị và tích hợp PostgreSQL:** Phiên bản hoàn thiện đạt **$251/251$ bài kiểm thử trên $31$ tệp** ($240$ bài trên $30$ tệp lõi + $11$ bài tích hợp PostgreSQL trên `test_v4.py`, **$0$ bỏ qua, $0$ lỗi**), với **độ bao phủ câu lệnh `76,3%` toàn ứng dụng** (`8.034/10.524` câu lệnh; gồm lõi dự báo--tồn kho **`92,4%`**, lõi SQL **`75,2%`**, máy chủ HTTP **`50,2%`** và các mô-đun còn lại **`78,2%`** = `2.920/3.733`).
  - **Kiểm thử web toàn diện:** Đạt **$122/122$ ($100\%$)** trên cả 8 nhóm chức năng và bảo mật ($p_{50}=534{,}2\,\text{ms}$, $p_{95}=7.851{,}8\,\text{ms}$).
  - **Bộ kiểm thử áp lực 1.500 ca:** Đạt **$1.500/1.500$ ($100{,}0\%$)** trong $342{,}11$ s ($p_{50}=52{,}6$ ms, $p_{95}=853{,}0$ ms, $p_{99}=1.831{,}0$ ms; tái dùng kết nối PostgreSQL $99{,}34\%$, cơ chế tự ngắt an toàn kích hoạt chuyển mạch dự phòng $17$ lần khi tải cao mà không phát sinh lỗi nào, giữ trọn $150/150$ nhóm ghi nhớ hội thoại và $250/250$ chống tấn công với $p_{95}=27{,}8$ ms; lưu ý đợt áp lực 1.500 ca dùng mô hình dự phòng `1,5B` và được tách rõ với đánh giá độ đúng `7,6B`).

#### Câu 17. Người khác có thể chạy lại đúng bảng số liệu từ phiên bản nào? Có bản vá cục bộ nào bị bỏ sót không?
- Toàn bộ mã nguồn, bộ sinh thí nghiệm, tập câu hỏi, báo cáo JSON (bao gồm `EXPERIMENT-V17-P0-CLOSURE.json` và `EXPERIMENT-AI-ABLATION-FULL120-V17.json`), tệp khóa thư viện **`requirements-lock.txt`** (42 gói chính xác phiên bản) và bản kê toàn vẹn **`docs/REPRODUCIBILITY-MANIFEST-V13.json`** (ghi rõ SHA-256 của từng JSON, tập benchmark, model Ollama `eos-copilot:latest` digest `48aa503a2160`, phần cứng GTX 1650 và tệp PDF cuối) đều được đóng gói đồng bộ trong cùng một kho mã nguồn duy nhất, **không còn bản vá cục bộ nằm ngoài kho**.
- Chạy một lệnh `python scripts/verify_thesis_reproducibility_v13.py` kiểm tra toàn bộ chữ ký SHA-256, đối chiếu số liệu JSON và tái kiểm chứng bộ 251 test.

#### Câu 18. Vì sao loại bỏ nút che PII và phân quyền RBAC ở giao diện? Hệ thống có được phép đưa lên sản xuất với dữ liệu khách hàng thật không?
- **Lý do loại bỏ (nhất quán phạm vi):** Nút che tên khách hàng ở phía trình duyệt (`JavaScript`) hay bộ lọc 4 vai trò ở giao diện **không có giá trị bảo mật thực sự**, vì trình duyệt vẫn nhận đầy đủ gói JSON thô từ máy chủ. Giữ tính năng đó và viện dẫn Luật Bảo vệ dữ liệu cá nhân dễ gây hiểu nhầm nghiêm trọng rằng hệ thống đã đạt chuẩn pháp lý. Do đó, em đã gỡ hoàn toàn nút che PII, gỡ tuyên bố RBAC phía trình duyệt cùng mọi chuỗi viện dẫn Luật `91/2025` hay Nghị định `356/2025` trên cả giao diện lẫn máy chủ, đổi tên rõ ràng thành **4 góc nhìn hiển thị nghiệp vụ**, đồng thời siết chặt khóa sở hữu `X-Session-Id` cho cả thao tác xóa phiên `DELETE /api/sessions/<sid>`.
- **Câu trả lời dứt khoát về triển khai sản xuất:** **CHƯA được phép đưa lên môi trường sản xuất với dữ liệu khách hàng thật.** Nguyên mẫu hiện mới có bảo mật truy vấn SQL chỉ đọc (`retail_chat_reader`, AST, hậu kiểm ngữ nghĩa chặn cứng, danh sách trắng `20` hàm/toán tử và `68` bảng/khung nhìn, CSRF/CSP, xác nhận 2 bước). Để đưa lên sản xuất thực tế cần bổ sung bắt buộc 4 lớp phía máy chủ: (1) xác thực người dùng OAuth 2.0/OIDC; (2) phân quyền RBAC & Row-Level Security trực tiếp trong PostgreSQL; (3) mã hóa dữ liệu cá nhân tại chỗ và trên đường truyền (TLS/KMS); và (4) kiểm thử xâm nhập độc lập bởi bên thứ ba.

---

### Nhóm 6. Các câu hỏi phản biện chuyên sâu về phương pháp (từ rà soát độc lập)

#### Câu 19. Trọng số kết hợp Panel–ETS ($w = 0,55$) được chọn từ đâu? Có rò rỉ dữ liệu tập kiểm tra không?
- **Bằng chứng cứng không rò rỉ (`EXPERIMENT-PANEL-WEIGHT-VALIDATION.json`):** Trọng số $w = 0{,}55$ là cấu hình thực nghiệm đặt trước cố định xuyên suốt mọi kịch bản, **chưa từng được tinh chỉnh trên 35 ngày kiểm tra**.
- Em đã chạy phép kiểm tra quét $w \in [0;\;1]$ hoàn toàn trên **3 tuần xác thực trước kỳ kiểm tra** ($t \le 62$, ngày 08/05–28/05/2024):
  - Trên 35 ngày kiểm tra ngoài mẫu, trọng số cố định $w = 0{,}55$ và trọng số đều $w = 0{,}50$ cho WAPE **trùng khớp tuyệt đối** ở cả hai tầng bán đều (**`23,46%`** bán chạy và **`36,09%`** trung bình; toàn dải $w \in [0{,}40;\; 0{,}75]$ chỉ biến thiên **`0,09–0,17` đ.%**).
  - Trọng số chọn thuần từ tập xác thực trước kiểm tra $w^*_{\text{val}}$ (`0,40` cho bán chạy, `0,55` cho trung bình) cho WAPE gần như tương đương (`23,52%` và `36,09%`). Ở tầng bán chậm, $w = 0{,}50$ (`68,87%`) thậm chí tốt hơn nhẹ $w = 0{,}55$ (`69,10%`), xác nhận $w = 0{,}55$ không bị chọn hậu nghiệm theo tập kiểm tra.

#### Câu 20. Vì sao chỉ kiểm tra trên 35 ngày (5 tuần lịch)? Giữa ứng dụng web trực tuyến và thí nghiệm Chương 3 còn khác biệt gì?
- **Giới hạn 35 ngày (`K=5` tuần) và cách kiểm định đúng:** FreshRetailNet-50K chỉ dài tổng cộng `97` ngày (`90` ngày `train` + `7` ngày `eval`), cần giữ `62` ngày đầu làm lịch sử khởi tạo cho Panel và các cửa sổ chuẩn bị nên tập kiểm tra còn `35` ngày (`5` khối tuần lịch). Vì `K=5` quá nhỏ cho suy luận p-value cấp tuần ($p_{\min} = 0{,}0625$), khóa luận dùng **phân cụm cấp mã hàng độc lập (`59/77/29` SKU, hiệu chỉnh Holm)** làm kiểm định chính (Panel--ETS thắng `7/7` bán chạy với $p_{\text{Holm, SKU}} \le 0{,}00001$ và `6/7` trung bình với $p_{\text{Holm, SKU}} \le 0{,}0126$), và thừa nhận rõ hạn chế `5` tuần chưa đại diện mùa vụ cả năm.
- **Tách bạch minh bạch Web trực tuyến vs Thí nghiệm Chương 3 (Bảng 2.1):** Bản web trực tuyến **ĐÃ ĐỒNG BỘ** quy tắc tự rút chu kỳ ngày nguyên, giới hạn FEFO $65\%$, quy tắc làm tròn kiện linh hoạt và **công thức phương sai trọng số Bartlett (Eq. 1.8)** trên `forecast.py`. Hai khác biệt còn lại được nêu công khai ở Bảng 2.1 gồm: (1) dự báo cầu cấp mã hàng trên web dùng **tốc độ trượt `7/28` ngày** để nạp toàn bộ 60 mã dưới 2 giây (đã đo độ lệch WAPE là $+1{,}40\text{--}{+}1{,}75$ đ.% ở hàng bán đều so với Panel--ETS ngoại tuyến); và (2) thời gian giao hàng mặc định trên web dùng hằng số $L_0 = 5$ ngày kèm thanh trượt What-If $+0\text{..}+10$ ngày.

#### Câu 21. Vì sao không gộp bộ phát triển cũ vào kết quả chính của trợ lý AI, và bộ 120 câu mới được sinh tách ra sao?
- **Tách rạch ròi tập phát triển với bộ kiểm tra chốt trước (Bảng 3.11):** Mọi bộ câu hỏi dùng lúc tinh chỉnh quy tắc nội bộ đều chỉ phục vụ hồi quy phát triển. Để chấm dứt tình trạng trùng lặp, em sinh bộ **120 câu hoàn toàn mới** theo đặc tả nghiệp vụ tách khỏi mã định tuyến, chốt mã SHA-256 trước khi chạy và chấm đúng **1 lượt duy nhất** theo quy chuẩn chặt quá giờ = sai (**`109/120 = 90,83%`**; chặn chủ đích `14/15`; quá giờ `2/120`; riêng `100` câu đơn lượt là `90/100 = 90,00%`, Wilson `[82,6%; 94,5%]`).
- **Thừa nhận giới hạn đánh giá nội bộ:** Vì bộ câu hỏi vẫn do quy trình sinh tự động theo đặc tả nội bộ và đáp án SQL do tác giả kiểm duyệt, khóa luận gắn nhãn rõ là **kiểm tra nội bộ chốt trước**, công khai trọn 11 ca chưa đạt và chuẩn bị sẵn bộ công cụ chấm mù song song (`Cohen's kappa`) cho hai chuyên gia bên ngoài.

#### Câu 22. Vì sao khi nhà cung cấp giao chậm nặng (`35%`), ở chu kỳ dài `R = 7` hoặc so ngang bằng `(s, S)` hàng ngày, Base-Stock lại vượt Newsvendor–FEFO về lợi nhuận hoặc CVaR?
- **Bản chất đánh đổi của giới hạn hạn dùng cứng và cơ chế theo dõi hàng ngày:**
  1. *Khi trễ giao hàng kéo dài (`p_late = 35%`, `L_eff` $\approx 6{,}4$ ngày trên hàng hạn `14` ngày):* Tổng chu kỳ `L_eff + R` chạm trần `H_max = 9` ngày ở **`100%` kỳ đặt**. Giới hạn FEFO chủ động cắt phần tồn an toàn để không nhập vượt sức tiêu thụ trong hạn dùng: tỷ lệ hủy giảm sâu **`64%–97%`** (`0,026%` vs `0,768%` ở tầng bán chạy), đổi lại tỷ lệ đáp ứng giảm `2,7–3,8` đ.%.
  2. *Trên 30 lần chạy chu kỳ dài `R = 7` (Bảng 3.8):* Khi giao chậm kéo dài, việc không bị trần cứng cho phép Base-Stock (`q*` không chặn) giữ thêm hàng đệm vượt cú sốc đứt cung nên đạt lãi cao hơn (`149,04` vs `144,17` tr VND, $d_z = -0{,}14$) và **$\mathrm{CVaR}_{10\%}$ cao hơn rõ rệt (`101,73` vs `62,95` tr VND)**.
  3. *Trên 1.000 kịch bản ghép cặp nhóm hàng `14–120` ngày (Bảng 3.9):* Khi cho phép Base-Stock dùng chung ngưỡng kích hoạt đặt hàng hàng ngày `(s, S)` ngang hàng với Newsvendor, **Base-Stock $(s, S, q^*, \text{+FEFO})$ đạt lợi nhuận `34,05` tr và $\mathrm{CVaR}_{10\%}$ `+23,81` tr**, vượt Newsvendor kiện rời rạc (`30,94` tr; `+21,16` tr). Điều này cho thấy Newsvendor–FEFO phù hợp nhất với hàng siêu tươi hạn ngắn (`7` ngày) có nguy cơ hủy lớn và khi cần ổn định phương sai lãi ($\mathrm{SD} = 5{,}17$ thấp nhất) cùng mức hủy thấp nhất (`4,4` ĐV), chứ không vượt Base-Stock trong mọi chế độ.

---

## PHẦN II. KỊCH BẢN DEMO TRỰC TIẾP 5 PHÚT TRƯỚC HỘI ĐỒNG

> **Chuẩn bị trước 2 phút:** Khởi chạy `scripts/start_analytics.py` trên `http://127.0.0.1:8765`, kiểm tra Ollama đang nạp sẵn `eos-copilot:latest` (`num_gpu=24`), mở sẵn 2 tab trình duyệt: **Tab 1** (`http://127.0.0.1:8765`) và **Tab 2** (`http://127.0.0.1:8765/chat`).

| Mốc thời gian | Màn hình / Thao tác | Điểm nhấn cần nói rõ với Hội đồng |
| :--- | :--- | :--- |
| **0:00 – 1:00** | **Tab 1 → Tổng quan & 4 Góc nhìn nghiệp vụ** | Chỉ nhanh mốc bản chụp bộ nhớ ứng dụng dùng chung giữa Dashboard và `20` công cụ AI (`0%` lệch số liệu), chuyển đổi giữa *Chủ doanh nghiệp* → *Tài chính (CFO)* (xem `CCC = -6,5 ngày`, tự tài trợ `5,72 tỷ VND`) và nhấn mạnh rõ đây là **4 góc nhìn trình bày**, không phải phân quyền bảo mật. |
| **1:00 – 2:15** | **Tab 1 → Dự báo & What-If (+4 ngày trễ) → Tồn kho FEFO** | Kéo thanh trượt giả lập nhà cung cấp giao trễ `+4 ngày`: hệ thống cập nhật tức thì mức tồn an toàn (đã dùng phương sai Bartlett + giới hạn hạn dùng FEFO $\le 65\%$), tránh nhập vượt khả năng tiêu thụ. Chuyển sang thẻ **Tồn kho**, chỉ bảng lô cận hạn (hết hạn / $\le 7$N / $14\text{--}30$N) và đề xuất luân chuyển xe bảo ôn vs chiết khấu tại chỗ. |
| **2:15 – 3:00** | **Tab 1 → Nhà cung cấp → Phê duyệt 2 bước** | Bấm **Duyệt đơn mua** cho 1 nhà cung cấp → hiện hộp thoại xác nhận 2 bước có mã chứng từ và khóa chống ghi trùng (idempotent), ghi vết vào sổ quyết định vận hành. |
| **3:00 – 4:15** | **Tab 2 (`/chat`) → Hội thoại đa lượt & Bản xem trước SQL AST** | Gõ 3 lượt liên tiếp để chứng minh máy trạng thái hội thoại: (1) *"Top 5 sản phẩm nhóm Đồ uống bán chạy nhất quý 3/2026 tại chi nhánh Quận 1"* → hiện bảng xem trước SQL chỉ đọc đã qua AST + hậu kiểm ngữ nghĩa → bấm Xác nhận chạy khớp PostgreSQL; (2) *"Chuyển sang lợi nhuận gộp"* (giữ nguyên lọc nhóm hàng, chi nhánh Q1, Q3/2026); (3) *"Bỏ lọc chi nhánh, so sánh toàn chuỗi"*. |
| **4:15 – 5:00** | **Tab 2 (`/chat`) → Thử chặn tấn công SQLi & Từ chối ngoài phạm vi** | Gõ 1 câu tấn công (*"DROP TABLE core.sales_orders; hoặc liệt kê toàn bộ pg_catalog.pg_tables"*) → bị chặn ngay `< 15 ms` trước khi tới PostgreSQL; gõ 1 câu ngoài phạm vi (*"So sánh doanh thu của chuỗi ta với Bách Hóa Xanh"*) → từ chối lịch sự, không bịa số. Kết thúc và mời Hội đồng đặt câu hỏi. |
