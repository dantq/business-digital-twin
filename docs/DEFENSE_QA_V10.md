# NGÂN HÀNG 85 CÂU HỎI PHẢN BIỆN HỘI ĐỒNG CHUYÊN SÂU — PHIÊN BẢN V10

**Đề tài:** *Xây dựng nguyên mẫu Bản sao Số trong bán lẻ: Dự báo nhu cầu, quản lý tồn kho và trợ lý AI*  
**Cấu trúc (Master Prompt Mục X):** Đầy đủ **85 câu hỏi** chia đúng **6 nhóm**:
1. Chuyên ngành Bản sao Số, Dự báo nhu cầu, Tồn kho FEFO và CLV (`Q1–Q30`: 30 câu)
2. Thống kê, Học máy và Dự báo Conformal (`Q31–Q45`: 15 câu)
3. Kiến trúc phần mềm, PostgreSQL và Hiệu năng (`Q46–Q55`: 10 câu)
4. Trợ lý AI, Hội thoại đa lượt, Text-to-SQL và Bảo mật (`Q56–Q65`: 10 câu)
5. Phản biện lỗi, kết quả yếu và giới hạn âm tính (`Q66–Q75`: 10 câu)
6. Đóng góp khoa học, phương pháp luận và giới hạn mở (`Q76–Q85`: 10 câu)

Mỗi câu gồm đủ 5 phần: **Trả lời ngắn (30 giây)** · **Trả lời chuyên sâu** · **Dẫn chứng khóa luận** · **Công thức / Số liệu** · **Ranh giới không được phóng đại**.

---

## NHÓM 1 — CHUYÊN NGÀNH BẢN SAO SỐ, DỰ BÁO, TỒN KHO FEFO & CLV (30 CÂU: Q1–Q30)

### Q1. Tại sao đề tài gọi là "nguyên mẫu Bản sao Số" thay vì "Bản sao Số hoàn chỉnh"? Khác gì mô phỏng hay DSS?
- **Trả lời ngắn:** Một Bản sao Số bán lẻ đầy đủ đòi hỏi kết nối hai chiều theo thời gian thực với máy POS và kho vật lý; đề tài chạy trên cơ sở dữ liệu kế toán kép mô phỏng có đồng bộ trạng thái lô FEFO, dòng tiền và sổ quyết định nên gọi chính xác là *nguyên mẫu Bản sao Số*.
- **Trả lời chuyên sâu:** Khác với mô phỏng rời rạc (chạy kịch bản tách khỏi hệ thống lưu trữ) và DSS truyền thống (chỉ tổng hợp báo cáo lịch sử, không theo dõi tuổi từng lô FEFO và bút toán kép), nguyên mẫu duy trì trạng thái giao dịch thống nhất trên `66` bảng PostgreSQL (`63/63` bất biến kế toán) kết nối trực tiếp mô hình dự báo, tối ưu tồn kho, mô phỏng độ trễ giao hàng và trợ lý AI qua cùng một `Snapshot MVCC`.
- **Dẫn chứng:** Phần I (Mục 1), Phần III (Bảng 0.2), Chương 2 (Hình 2.1–2.2).
- **Công thức / Số liệu:** `10` cửa hàng, `60` SKU, `20.000` KH, `12` lược đồ, `66` bảng gốc, `19` khung nhìn, `63/63` bất biến.
- **Ranh giới không phóng đại:** Không khẳng định hệ thống đang đồng bộ trực tiếp máy POS thực địa hay đã triển khai doanh nghiệp thật.

### Q2. Dữ liệu nội bộ là mô phỏng thì làm sao tránh đánh giá tự khớp (circularity)?
- **Trả lời ngắn:** Khóa luận công khai đầy đủ quy trình sinh dữ liệu (DGP) trong Phần III và kiểm chứng độc lập từng khối mô hình cốt lõi trên **3 bộ dữ liệu bán lẻ thực công khai** (FreshRetailNet-50K, UCI Online Retail II, US MRTS).
- **Trả lời chuyên sâu:** Dữ liệu nội bộ chỉ dùng để kiểm thử tích hợp sổ cái kép, dòng tiền, hiệu năng máy chủ và trợ lý AI; riêng độ chính xác thuật toán khử kiểm duyệt, dự báo Panel–ETS, khoảng Conformal, tồn kho FEFO trên cầu thật và CLV khách hàng thật đều lấy bằng chứng chủ lực từ dữ liệu công khai độc lập.
- **Dẫn chứng:** Phần III (Mục 2–3, Bảng 0.2), Chương 3 (Mục 3.1–3.4).
- **Công thức / Số liệu:** FreshRetailNet-50K (`1.504` ngày đủ hàng, `5` cửa sổ `N=1.750`, `150` chuỗi `3` tầng, `50` chuỗi tồn kho cầu thật); UCI (`4.966` KH thật, `1,07` triệu dòng); US MRTS (`293` tháng).
- **Ranh giới không phóng đại:** Kết quả nội bộ (như BG/NBD AUC `0,9896`) không được dùng độc lập để chứng minh khả năng tổng quát hóa ngoài đời thực.

### Q3. Tại sao chọn hệ số khử kiểm duyệt co rút $\lambda = \min(0{,}85;\; h^{\text{oos}}/16)$ thay vì nhân trực tiếp theo tỷ lệ giờ?
- **Trả lời ngắn:** Nhân trực tiếp theo tỷ lệ giờ dễ phóng đại sai số khi hết hàng nhiều giờ liền; công thức co rút pha trộn tín hiệu thực trong ngày với trung vị cùng thứ của tối đa `8` ngày đủ hàng trước đó.
- **Trả lời chuyên sâu:** Khi hết hàng $h^{\text{oos}} \in [2, 6]$ giờ, tỷ lệ giờ thuần có phương sai cao do dao động bán lẻ theo giờ, còn trung vị cùng thứ bỏ qua biến động riêng của ngày hôm đó. Trọng số $\lambda = \min(0{,}85;\; h^{\text{oos}}/16)$ kèm chặn sàn $\underline{f}_{\text{open}} = 0{,}25$ cân bằng độ chệch và phương sai mà không cần học tham số trên tập kiểm tra.
- **Dẫn chứng:** Chương 1 (Mục 1.2.2), Chương 3 (Mục 3.2.2, Bảng 3.3).
- **Công thức / Số liệu:** $\hat{D}_{i,t} = \max(y_{i,t}, (1-\lambda)\tilde{D}_{i,t} + \lambda M_{i,t}^{\text{wd}})$; WAPE toàn ngày `3,04%–8,25%` ở `S2–S5` ($p_{\text{Holm}} \le 0{,}0026$).
- **Ranh giới không phóng đại:** Không tốt hơn doanh số quan sát khi chỉ đứt `1` giờ cuối tối vắng khách (`S1`: `3,74%` vs `2,11%`) và vẫn lệch thiếu `+7,84%` khi đứt đúng `4` giờ cao điểm chiều (`S5`).

### Q4. Vì sao mô hình Panel khử kiểm duyệt có WAPE toàn kỳ xấu hơn Panel $L_1$ (`15,34%` vs `12,36%`) nhưng lại tốt nhất trên ngày còn hàng (`9,07%`)?
- **Trả lời ngắn:** Vì mục tiêu của nó là dự báo **nhu cầu thật** (cao hơn doanh số bán ghi nhận vào ngày hết hàng), nên khi chấm trên ngày hết hàng bị cắt ngưỡng tồn kho sẽ xuất hiện Bias âm `-10,10%`.
- **Trả lời chuyên sâu:** Trên ngày còn hàng (`N=995` trong 5 cửa sổ), doanh số bán bằng đúng nhu cầu thực nên Panel khử kiểm duyệt đạt WAPE thấp nhất (`9,07 ± 1,33%`, gộp `8,85%`). Ngược lại, trên ngày hết hàng, nhãn kiểm tra $y_{i,t}$ bị kiểm duyệt thấp hơn nhu cầu thật, phạt bất công mô hình dự báo đúng cầu ẩn.
- **Dẫn chứng:** Chương 3 (Mục 3.2.1–3.2.2, Bảng 3.2 và Bảng 3.4).
- **Công thức / Số liệu:** 5 cửa sổ: Panel khử kiểm duyệt `9,07%` (còn hàng) vs `15,34%` (toàn kỳ, Bias `-10,10%`).
- **Ranh giới không phóng đại:** Doanh số ngày hết hàng không thể dùng làm ground truth nhu cầu thực; muốn chứng minh phục hồi cầu ẩn phải dùng thí nghiệm che khuất có kiểm soát (`Bảng 3.3`).

### Q5. Tại sao trên lát cắt 7 ngày Panel $L_2$ (`10,44%`) nhỉnh hơn Panel–ETS (`10,51%`) mà khóa luận vẫn chọn Panel–ETS?
- **Trả lời ngắn:** Chênh lệch `0,07` điểm % trên 1 tuần duy nhất không có ý nghĩa thống kê ($p = 0{,}767$); khi mở rộng ra `5` cửa sổ gốc trượt liên tiếp (`N=1.750`), Panel–ETS dẫn đầu rõ rệt (`11,85%` vs `12,88%`, $p_{\text{Holm}} = 4{,}94 \times 10^{-6}$).
- **Trả lời chuyên sâu:** Lát cắt 1 tuần nhạy với nhiễu từng tuần. Trên 5 tuần liên tiếp, thành phần Auto-ETS giúp làm mượt xu hướng cục bộ từng chuỗi khi Panel $L_2$ chịu ảnh hưởng từ ngày ngoại lệ. Ngoài ra, ngay trên lát cắt 7 ngày, Panel–ETS đã thấp hơn trên ngày còn hàng (`7,60%` vs `7,73%`).
- **Dẫn chứng:** Chương 3 (Mục 3.2.1–3.2.2, Bảng 3.2 và Bảng 3.4).
- **Công thức / Số liệu:** 5 cửa sổ: Panel–ETS `11,85 ± 2,36%` vs Panel $L_2$ `12,88 ± 2,31%` ($p_{\text{Holm}} = 4{,}94 \times 10^{-6}$).
- **Ranh giới không phóng đại:** Không khẳng định Panel–ETS vượt trội trên hàng đuôi dài thưa thớt (`Bảng 3.5`: Croston–SBA tốt hơn trên toàn kỳ `69,47%`).

### Q6. Trọng số trộn $w = 0{,}55$ của Panel–ETS có bị tinh chỉnh quá khớp (data snooping) trên tập kiểm tra không?
- **Trả lời ngắn:** Không; khóa luận kiểm tra độ nhạy $w$ trên lát cắt xác thực độc lập (huấn luyện ngày 1–83, chọn trên ngày 84–90), cho $w_{\text{val}} = 0{,}59$ và WAPE ngoài mẫu gần như phẳng (`10,51%–10,53%`) suốt đoạn $[0{,}50;\; 0{,}75]$.
- **Trả lời chuyên sâu:** Bề mặt sai số theo $w$ rất phẳng vì cả Panel $L_1$ và Auto-ETS đều đạt sai số gần nhau và phần dư bổ trợ nhau. Việc cố định $w = 0{,}55$ trước khi chấm 5 cửa sổ gốc trượt loại trừ nguy cơ chọn hậu kiểm.
- **Dẫn chứng:** Chương 1 (Mục 1.2.3), Chương 3 (Mục 3.2.1).
- **Công thức / Số liệu:** $\hat{y}^{\text{P-ETS}} = w \hat{y}^{\text{Panel-}L_1} + (1-w)\hat{y}^{\text{ETS}}$, $w \in [0{,}50;\; 0{,}75] \Rightarrow \text{WAPE} \in [10{,}51\%;\; 10{,}53\%]$.
- **Ranh giới không phóng đại:** Mức $w=0{,}55$ chỉ kiểm chứng độ bền trên FreshRetailNet-50K; sang miền khác như chuỗi doanh nghiệp nội bộ, hệ thống dùng trọng số thích nghi nghịch đảo bình phương MAE xác thực `Eq. (1.6)`.

### Q7. Vì sao thang đo chuẩn hóa $L_{i,t}$ trong Panel lại chặn sàn ở $0{,}5$ và chỉ dùng 28 ngày quá khứ?
- **Trả lời ngắn:** Dùng strictly 28 ngày $[t-28, t-1]$ ngăn rò rỉ dữ liệu tương lai, còn sàn $0{,}5$ tránh chia cho `0` hoặc thổi phồng tỷ lệ $y_{i,t}/L_{i,t}$ ở mã hàng bán chậm.
- **Trả lời chuyên sâu:** Chuỗi bán lẻ có quy mô chênh hàng chục lần giữa các SKU. Chia mục tiêu và đặc trưng trễ cho $L_{i,t} = \max(\bar{y}_{i,t-28:t-1}, 0{,}5)$ đưa mọi mã hàng về quanh tỷ lệ $1{,}0$ để một bộ cây tăng cường chung học được cấu trúc thứ-trong-tuần và động lượng chéo giữa các chuỗi.
- **Dẫn chứng:** Chương 1 (Mục 1.2.2), `src/retail_app/panel_forecast.py`.
- **Công thức / Số liệu:** $L_{i,t} = \max(\bar{y}_{i,t-28:t-1}, 0{,}5)$.
- **Ranh giới không phóng đại:** Với hàng đuôi dài có trung bình ngày $< 0{,}5$, sàn $0{,}5$ làm tỷ lệ nhỏ hơn $1$, kết hợp hàm $L_1$ dễ kéo dự báo về `0` (`Bảng 3.5`).

### Q8. Tại sao lợi nhuận tồn kho trên FreshRetailNet-50K (`+14,36 triệu VND/chuỗi`) đáng tin khi FreshRetailNet không có giá bán thật?
- **Trả lời ngắn:** Giá trị VND là lợi nhuận kịch bản trên cầu thực; bằng chứng cốt lõi nằm ở chỉ số vận hành bất biến thang đo (`+10,2` điểm % phục vụ, `0` hủy) và phân tích độ nhạy `8` kịch bản V10 (gồm thang `1x`, phạt thiện cảm `g=0` và $\pm 20\%$ giá/vốn/phí hủy).
- **Trả lời chuyên sâu:** Dù bỏ hoàn toàn hệ số quy đổi `10x` (`1x` nguyên bản: `+39,2%`, $d_z=1{,}601$), loại bỏ hoàn toàn phạt thiện cảm (`g=0` thuần kế toán: `+14,5%`, $d_z=1{,}598$, phục vụ `+11,4` điểm %) hay thay đổi $\pm 20\%$ giá bán/giá vốn/phí hủy, Panel–ETS + CQR + FEFO vẫn vượt Base-Stock trên `49/50` đến `50/50` chuỗi ($d_z = 1{,}58\text{--}1{,}87$).
- **Dẫn chứng:** Chương 3 (Mục 3.3.3, Bảng 3.13 và Bảng 3.14), `docs/EXPERIMENT-INVENTORY-SENSITIVITY-V10.json`.
- **Công thức / Số liệu:** Nền `10x`: `36,73 -> 51,09` tr (`+39,1%`); `1x`: `3,67 -> 5,12` tr (`+39,2%`); `g=0`: `48,91 -> 56,03` tr (`+14,5%`).
- **Ranh giới không phóng đại:** Không được diễn giải `51,09 triệu VND` là lợi nhuận kế toán thực của cửa hàng trong FreshRetailNet-50K.

### Q9. Điều kiện $H_{\max} \ge L_{\text{eff}} + R$ là định luật phổ quát hay điều kiện khả thi của chính sách? V10 đã sửa lỗi $R=16$ ra sao?
- **Trả lời ngắn:** Đó là **điều kiện khả thi của chính sách trần FEFO theo chu kỳ** (không phải định luật vật lý phổ quát); V10 đã cài hàm `resolve_fefo_cycle_policy` tự động phân tầng chu kỳ theo hạn dùng để thỏa điều kiện này.
- **Trả lời chuyên sâu:** Khi áp cứng $R = 16$ ngày cho hàng lạnh hạn `14` ngày ($L_0=5, H_{\max}=9$), trần FEFO bị chạm `100%` mọi kỳ gây lỗ kịch bản `-10,96` triệu VND và tỷ lệ phục vụ tụt còn `50,06%`. Trong V10, `forecast.py` tự phân tầng: siêu tươi ($\le 10$ ngày: cơ sở `2` ngày), lạnh dễ hỏng ($11\text{--}21$ ngày: cơ sở `7` ngày), khô ($>21$ ngày: `16` ngày) và rút gọn $R_{\text{eff}} \le \lfloor H_{\max} - L_{\text{eff}}\rfloor$. Trên hàng lạnh `14` ngày ($L_0=5$), $R_{\text{auto}}=3$ khôi phục lãi lên `+47,29` triệu VND, phục vụ `93,21%`, chạm trần `0,0%` (`49/50` chuỗi vượt Base-Stock).
- **Dẫn chứng:** Chương 1 (Mục 1.4, Eq. 1.12), Chương 3 (Bảng 3.13), `src/retail_app/forecast.py`, `tests/test_fefo_feasibility_v10.py`.
- **Công thức / Số liệu:** Hàng `14`N ($L_0=5$): Trước sửa `-10,96` tr / `50,06%` -> Sau V10 `+47,29` tr / `93,21%` / `0%` chạm trần ($d_z = 1{,}334$).
- **Ranh giới không phóng đại:** Nếu bản thân thời gian giao hàng $L_{\text{eff}} > H_{\max}$ (nhà cung cấp giao quá chậm so với hạn dùng), không có chu kỳ $R \ge 1$ nào cứu được; hệ thống gắn cờ `fefo_feasible=False` để quản trị đổi nguồn cung.

### Q10. Tại sao trước V10 mức sàn `5` ngày trong $H_{\max} = \max(5, \lfloor 0{,}65 L_{\text{shelf}}\rfloor)$ bị coi là bất nhất với hàng hạn $< 8$ ngày?
- **Trả lời ngắn:** Khi $L_{\text{shelf}} = 5$ ngày, $\lfloor 0{,}65 \times 5 \rfloor = 3$ nhưng $\max(5, 3) = 5 = 100\%$ hạn dùng, vô hiệu hóa trần `65%`; V10 đổi sang nhánh $\max(1, \lfloor \tau L_{\text{shelf}}\rfloor)$ khi $L_{\text{shelf}} < 8$.
- **Trả lời chuyên sâu:** Nhánh phân đôi trong `Eq. (1.12)` đảm bảo hàng rau củ/tươi sống `3–7` ngày vẫn giữ đúng trần `65%` (`H_max = 1..4` ngày) thay vì bị nâng giả tạo lên `5` ngày gây hủy hàng loạt.
- **Dẫn chứng:** Chương 1 (Eq. 1.12), `src/retail_app/forecast.py`, `tests/test_fefo_feasibility_v10.py`.
- **Công thức / Số liệu:** $L_{\text{shelf}} = 7, \tau = 0{,}65 \Rightarrow H_{\max} = 4$ ngày, $R_{\text{auto}} = 2$ ngày ($L_{\text{eff}} + R = 3{,}36 \le 4$).
- **Ranh giới không phóng đại:** Chu kỳ đặt `1–2` ngày đòi hỏi nhà cung cấp giao nội đô tần suất cao (chi phí vận chuyển chưa tính vào hàm lợi nhuận cơ sở).

### Q11. Tại sao ở Bảng độ nhạy FEFO (`R=7`, 1.000 kịch bản) $\tau=60\%$ trội hơn $\tau=65\%$ nhưng ở cầu thật V10 (`14`N, `R_auto=3`) $\tau=65\%$ lại tốt hơn $\tau=60\%$?
- **Trả lời ngắn:** Vì ở thí nghiệm mô phỏng `R=7` (`L_0=2` hoặc `3`), $\tau=60\%$ vẫn đủ thỏa điều kiện khả thi và cắt tốt rủi ro đuôi; còn trên cầu thật `14`N với $L_{\text{eff}}=5{,}36$ và $R_{\text{auto}}=3$, hạ tay $\tau$ xuống `60%` làm $H_{\max}=8 < 8{,}36$ nên chạm trần `100%` gây thiếu hàng.
- **Trả lời chuyên sâu:** Hai kết quả bổ trợ nhau chứ không mâu thuẫn: trần $\tau_{\text{FEFO}}$ không thể chọn tách rời khỏi $L_{\text{eff}} + R$. Trong miền khả thi ($H_{\max} \ge L_{\text{eff}} + R$), $\tau \in [60\%, 65\%]$ cân bằng tốt giữa tránh hàng hủy và giữ tỷ lệ phục vụ; ngay khi $H_{\max} < L_{\text{eff}} + R$, hiệu ứng thắt cổ chai lấn át lợi ích giảm hủy.
- **Dẫn chứng:** Chương 3 (Bảng 3.11 và Bảng 3.13), `EXPERIMENT-INVENTORY-SENSITIVITY-V10.json`.
- **Công thức / Số liệu:** Mô phỏng `R=7`: $\tau=60\%$ (`18,81` tr, $\mathrm{CVaR}_{3\%}=+12{,}20$); Cầu thật `14`N (`L_eff=5,36, R=3`): $\tau=65\%$ (`47,29` tr, `0%` chạm trần) vs $\tau=60\%$ (`42,94` tr, `100%` chạm trần).
- **Ranh giới không phóng đại:** Không gọi $\tau=60\%\text{--}65\%$ là "vùng Pareto tối ưu toàn cục"; mỗi bộ $(L_{\text{shelf}}, L_{\text{eff}}, R)$ có ngưỡng khả thi riêng.

### Q12. Tại sao đóng góp riêng của khoảng CQR trong tồn kho cầu thật chỉ là `+0,10 triệu VND` (`51,09` vs `50,99`)?
- **Trả lời ngắn:** Vì phần thắng lớn nhất (`+14,26` triệu VND so với Base-Stock) đến từ độ chính xác điểm của Panel–ETS và cấu trúc Newsvendor + FEFO; độ lệch chuẩn suy từ CQR chỉ tinh chỉnh thêm độ lớn tồn an toàn so với độ lệch chuẩn phần dư thực nghiệm.
- **Trả lời chuyên sâu:** Trên chuỗi tươi `7` ngày có kỳ bảo vệ ngắn ($H_{\text{eff}} = 3{,}36$ ngày) và biên gộp `28,6%`, phương sai tổng cầu $\sigma_{H_{\text{eff}}}$ từ CQR gần tương đương phương sai phần dư trượt, nên hai chính sách chỉ chênh `0,07` điểm % phục vụ (`91,81%` vs `91,74%`, $d_z = 0{,}42$).
- **Dẫn chứng:** Chương 3 (Mục 3.3.3, Bảng 3.13).
- **Công thức / Số liệu:** Base-Stock `36,73` -> Panel–ETS + NV `50,99` (`+14,26`) -> Panel–ETS + CQR `51,09` (`+0,10`, $d_z=0{,}42$).
- **Ranh giới không phóng đại:** Không khẳng định CQR là nguồn tạo lãi chính trong bài toán tồn kho; vai trò lớn hơn của CQR là định lượng rủi ro đuôi dòng tiền và cảnh báo bất định không tham số.

### Q13. Tại sao quy tắc làm tròn lên $Q_t^{\text{ceil}}$ lại thua làm tròn xuống khi quy cách thùng lớn ($m_{\text{pack}} \in \{24, 48\}$)?
- **Trả lời ngắn:** Khi thùng lớn (`24–48` đơn vị), làm tròn lên vượt mục tiêu $S_{\text{cap}}$ trung bình tới `11,88–24,13` đơn vị mỗi lần đặt, làm tăng hàng hủy và hạ $\mathrm{CVaR}_{10\%}$ xuống `+12,88` triệu VND.
- **Trả lời chuyên sâu:** Ngược lại, với thùng bán lẻ nhỏ (`6–12` đơn vị), phần dư làm tròn lên chỉ `2,99–5,98` đơn vị nên giúp bảo vệ tỷ lệ phục vụ tốt. Đáng chú ý, ngay cả hàm tối ưu rời rạc 1 kỳ `Eq. (1.16)` cũng kém làm tròn xuống nhẹ ở $m_{\text{pack}} \ge 24$ vì là xấp xỉ tĩnh 1 kỳ chưa phản ánh đủ phần tồn gối sang kỳ sau.
- **Dẫn chứng:** Chương 1 (Mục 1.4, Eq. 1.15–1.16), Chương 3 (Bảng 3.12).
- **Công thức / Số liệu:** $m_{\text{pack}} = 48$: Làm tròn xuống `18,94` tr ($\mathrm{CVaR}_{10\%} = +14{,}20$) vs Làm tròn lên `18,86` tr ($+12{,}88$, vượt TB `24,13` ĐV).
- **Ranh giới không phóng đại:** Khuyến nghị rõ dùng làm tròn lên cho kiện bán lẻ $\le 12$, chuyển sang làm tròn xuống có trần hoặc tối ưu đa kỳ cho kiện sỉ lớn.

### Q14. Tại sao chi phí lưu kho và rủi ro hủy trong $c_o$ ở Eq. (1.13) lại xấp xỉ tuyến tính theo $H_{\text{eff}}/L_{\text{shelf}}$?
- **Trả lời ngắn:** Đó là xấp xỉ giải tích gọn nhẹ để đưa vòng đời ngắn trực tiếp vào phân vị tới hạn $q^*$ của Newsvendor một kỳ, sau đó kiểm chứng hiệu quả thực trên mô phỏng lô FEFO đa kỳ đầy đủ.
- **Trả lời chuyên sâu:** Trong bài toán tồn kho khả hoại chính xác (Nahmias, 1982), chi phí hủy là hàm phi tuyến theo tuổi từng lô hàng. Thay vì giải quy hoạch động nhiều chiều quá chậm cho 600 cặp (cửa hàng $\times$ SKU), `Eq. (1.13)` cộng tỷ lệ hao hụt kỳ vọng $H_{\text{eff}}/L_{\text{shelf}}$ vào $c_o$ để tự động hạ phân vị đặt với hàng hạn ngắn, rồi khóa thêm trần $H_{\max}$.
- **Dẫn chứng:** Chương 1 (Mục 1.4, Eq. 1.13), Chương 3 (Mục 3.3).
- **Công thức / Số liệu:** $c_o = c_{\text{unit}}(r_{\text{hold}} H_{\text{eff}}/365 + H_{\text{eff}}/L_{\text{shelf}})$, $q^* = \text{clip}(c_u/(c_u+c_o), 0{,}50, 0{,}975)$.
- **Ranh giới không phóng đại:** Đây là xấp xỉ heuristic một kỳ có kiểm chứng mô phỏng đa kỳ, không phải nghiệm tối ưu Bellman chính xác cho tồn kho khả hoại đa kỳ.

### Q15. Tại sao mô phỏng tồn kho `30` hạt giống lại có hai mức giảm hàng hủy khác nhau (`-88,2%` và `-61,6%`)?
- **Trả lời ngắn:** Do khác chu kỳ rà soát: ở $R=7$ ngày (tương ứng Bảng 3.8 có `-93,9%` trên 3 hạt giống), Newsvendor giảm `-88,2%` hủy (`174,8` vs `1.483,6` ĐV); khi nới $R=14$ ngày để tăng phục vụ lên `99,95%`, lãi đạt cao nhất (`438,06` tr) nhưng lượng hủy giảm `-61,6%` (`569,6` ĐV).
- **Trả lời chuyên sâu:** Tách rõ hai cấu hình $R=7$ và $R=14$ trên cùng `30` hạt giống độc lập giải thích trọn vẹn sự chênh lệch số liệu giữa Bảng 3.8 và thử nghiệm mở rộng, đồng thời làm lộ rõ đánh đổi giữa mức phục vụ gần `100%` với lượng hủy cận hạn.
- **Dẫn chứng:** Chương 3 (Mục 3.3.1).
- **Công thức / Số liệu:** $R=7$: lãi `421,24` tr (`-88,2%` hủy); $R=14$: lãi `438,06` tr (`-61,6%` hủy, $d_z=0{,}68$ vs Base-Stock `415,79` tr).
- **Ranh giới không phóng đại:** Cả hai đều chạy trên cầu mô phỏng; độ tin cậy thực địa phải đối chiếu thêm Bảng 3.13 trên cầu thật FreshRetailNet-50K.

### Q16. Có thể kết luận Newsvendor + FEFO tốt hơn học tăng cường sâu (DQN) không?
- **Trả lời ngắn:** **Không**; phần đối chứng Offline DQN chỉ chạy `3` hạt giống nền và `1` hạt giống cho mỗi kịch bản sốc với tập đệm nhỏ (`20.000` bước), chỉ mang tính tham chiếu ban đầu.
- **Trả lời chuyên sâu:** Các công trình RL chuyên sâu cho hàng khả hoại như De Moor, Gijsbrechts & Boute (2022) dùng định hình phần thưởng (reward shaping) và huấn luyện dài hơn nhiều. Trong khóa luận, kết quả DQN (`359,45` vs `443,02` tr/hạt giống) chỉ cho thấy công thức Newsvendor gắn ràng buộc miền dễ diễn giải và ổn định hơn một tác nhân DQN ngoại tuyến cỡ nhỏ khi gặp cú sốc chưa thấy.
- **Dẫn chứng:** Phần II (Mục 1), Chương 3 (Mục 3.3.1, Bảng 3.8), Phần V (Hạn chế).
- **Công thức / Số liệu:** Nền (3 hạt giống): NV `443,02` vs DQN `359,45` vs Static `331,32` tr/hạt giống.
- **Ranh giới không phóng đại:** Tuyệt đối không kết luận Newsvendor vượt trội tổng quát so với Deep RL.

### Q17. Điều kiện điều chuyển xe bảo ôn `Eq. (1.17)` có tính đến rủi ro hư hỏng khi vận chuyển và chi phí cố định chuyến không?
- **Trả lời ngắn:** Có; mô hình tính trực tiếp chi phí cố định `180.000 VND/chuyến` ($F_{\text{van}}$), tỷ lệ hàng nguyên vẹn `0,98` (hao hụt vận chuyển `2%`) và ngưỡng thu hồi ròng tối thiểu `250.000 VND`, chỉ điều chuyển khi thu hồi cao hơn giảm giá tại chỗ.
- **Trả lời chuyên sâu:** Phương án giảm giá tại chỗ áp dụng chiết khấu $\delta_{\text{md}} \in \{40\%, 25\%, 15\%\}$ gắn với tỷ lệ tiêu thụ giả định $\eta_{\text{sell}} \in \{0{,}82;\; 0{,}88;\; 0{,}92\}$. So sánh trực tiếp hai vế giúp tránh điều xe tốn phí cho lô nhỏ ít giá trị.
- **Dẫn chứng:** Chương 1 (Mục 1.4, Eq. 1.17), Chương 3 (Bảng 3.22).
- **Công thức / Số liệu:** $0{,}98 c_{\text{unit}} Q_{\text{trans}} - 180.000 > \min(c_{\text{unit}}, p_{\text{sell}}(1-\delta_{\text{md}}))\eta_{\text{sell}} Q_{\text{trans}}$.
- **Ranh giới không phóng đại:** Các hệ số $\eta_{\text{sell}}$ là tham số nghiệp vụ giả định, chưa ước lượng từ thử nghiệm độ co giãn giá (price elasticity) thực địa.

### Q18. Chu kỳ chuyển đổi tiền mặt $\mathrm{CCC} = -6{,}5$ ngày có ý nghĩa gì và công thức DPO có điểm xấp xỉ nào?
- **Trả lời ngắn:** $\mathrm{CCC} = -6{,}5$ ngày ($\mathrm{DIO}=12{,}5;\; \mathrm{DSO}=1{,}2;\; \mathrm{DPO}=20{,}2$) nghĩa là chuỗi thu tiền bán lẻ sớm hơn hạn trả nhà cung cấp `6,5` ngày, tự tài trợ khoảng `5,72` tỷ VND vốn lưu động.
- **Trả lời chuyên sâu:** Điểm xấp xỉ kế toán đã nêu rõ trong Chương 1: $\mathrm{DPO}$ chia số dư phải trả nhà cung cấp cho giá vốn bình quân 90 ngày ($\bar{C}_{90}$) thay vì tổng giá trị mua hàng chịu bình quân ngày; khi cửa hàng nhập gom tồn kho đột biến trước lễ Tết, $\mathrm{DPO}$ tạm tăng cao hơn mức thực.
- **Dẫn chứng:** Chương 1 (Mục 1.6, Eq. 1.24), Chương 3 (Bảng 3.22).
- **Công thức / Số liệu:** $\mathrm{CCC} = \mathrm{DIO} + \mathrm{DSO} - \mathrm{DPO} = 12{,}5 + 1{,}2 - 20{,}2 = -6{,}5$ ngày.
- **Ranh giới không phóng đại:** Đây là đặc điểm mô phỏng bán lẻ thanh toán nhanh kết hợp công nợ nhà cung cấp `20` ngày; không áp dụng mặc định cho mọi mô hình bán sỉ có DSO dài.

### Q19. Tại sao trên UCI Online Retail II ($N=4.966$), AUC của $P(\text{alive})$ toàn tập chỉ đạt `0,4346` (tệ hơn ngẫu nhiên)?
- **Trả lời ngắn:** Do quy ước chuẩn của Fader–Hardie (2005) gán $P(\text{alive} \mid x=0) = 1{,}0$ cho mọi khách mới mua `1` lần (`32,62%` tập UCI), dù thực tế chỉ `25,85%` nhóm này quay lại mua trong `183` ngày tiếp theo.
- **Trả lời chuyên sâu:** Trong BG/NBD, khách hàng chỉ có cơ hội rời bỏ *ngay sau một giao dịch lặp*, nên với $x=0$ phương trình `(1.19)` cho $P(\text{alive})=1{,}0$, đẩy toàn bộ nhóm ít quay lại lên đầu bảng xếp hạng và đảo ngược đường cong ROC. Khi dùng đúng **số lượt mua kỳ vọng $\mathbb{E}[Y(183)]$** (có tính tới thời gian theo dõi $T_i$ dài nhưng chưa mua lại), AUC tăng lên **`0,8073`**, cao hơn cả mốc Recency (`0,7698`) và hồi quy Logistic chống rò rỉ (`0,7968`). Riêng trên nhóm mua lặp ($x \ge 1$), $P(\text{alive})$ đạt `0,7484`.
- **Dẫn chứng:** Chương 1 (Mục 1.5, Eq. 1.19–1.20), Chương 3 (Mục 3.4, Bảng 3.15).
- **Công thức / Số liệu:** UCI: $P(\text{alive})$ toàn tập `0,4346` -> $P(\text{alive})|_{x\ge 1} = 0{,}7484$ -> $\mathbb{E}[Y(183)] = 0{,}8073$.
- **Ranh giới không phóng đại:** $P(\text{alive})$ chỉ dùng để xếp hạng rủi ro rời bỏ trên nhóm khách đã mua lặp ($x \ge 1$); để xếp hạng toàn bộ tệp khách hàng phải dùng $\mathbb{E}[Y(t^*)]$.

### Q20. Đại lượng $\mathrm{CLV}_{183\text{d}}$ trong khóa luận có thực sự là "Customer Lifetime Value" chuẩn tài chính không?
- **Trả lời ngắn:** Chính xác hơn, nó là **giá trị chi tiêu gộp kỳ vọng trong kỳ ngắn hạn (`90` hoặc `183` ngày)**, không chiết khấu dòng tiền và chưa trừ giá vốn hàng bán.
- **Trả lời chuyên sâu:** Khóa luận đã chuẩn hóa thuật ngữ rõ ở Chương 1 và Chương 3 để tránh nhầm với CLV chiết khấu biên lợi nhuận ròng trọn đời (discounted net-margin infinite-horizon CLV). Trên UCI Online Retail II không có cột giá vốn (COGS), nên chỉ đánh giá được doanh thu/chi tiêu gộp hóa đơn.
- **Dẫn chứng:** Chương 1 (Mục 1.5, Eq. 1.22), Chương 3 (Mục 3.4, Bảng 3.15–3.16).
- **Công thức / Số liệu:** $\mathrm{CLV}_{t^*} = \mathbb{E}[Y(t^*)] \times \mathbb{E}[M]$.
- **Ranh giới không phóng đại:** Không dùng đại lượng này làm ngân sách chi tiêu marketing (CAC) trực tiếp khi chưa nhân thêm biên lợi nhuận gộp từng nhóm hàng.

### Q21. Trên UCI Online Retail II, kết quả CLV (`589,82` vs `601,89` GBP) có thực sự vượt trội mốc Lặp 183 ngày $\times$ trung bình cá nhân không?
- **Trả lời ngắn:** Trên toàn tập, khoảng tin cậy bootstrap `95%` của hiệu MAE cắt qua `0` (`[-43,47; +13,61]` GBP) dù Wilcoxon $p = 5{,}38 \times 10^{-11}$; nhưng khi tách nhóm, mô hình cải thiện có ý nghĩa trên **khách mua lặp** ($x \ge 1$: `-39,64` GBP, KTC `[-83,76; -0,97]`) và nhóm chi tiêu lớn `Spend_Q4` (`-119,82` GBP), trong khi kém hơn trên nhóm mua `1` lần ($x=0$: `+44,85` GBP).
- **Trả lời chuyên sâu:** Phân tích V10 (`Bảng 3.16`) giải mã trọn vẹn cấu trúc lỗi: nhóm $x=0$ mua trước `183` ngày có `Lag183 = 0` nên đoán đúng `0` cho `74,2%` khách không quay lại, còn BG/NBD vẫn dự báo chi tiêu dương nhỏ. Ngược lại, với khách mua lặp và đặc biệt nhóm chi tiêu cao `Spend_Q4`, BG/NBD + Gamma–Gamma chống ngoại suy quá đà tốt hơn hẳn. So với mốc tốc độ lịch sử $\times$ trung bình toàn cục (`823,07` GBP), mô hình giảm mạnh `-28,34%`.
- **Dẫn chứng:** Chương 3 (Mục 3.4, Bảng 3.16), `docs/EXPERIMENT-CLV-CONFORMAL-DEEP-V10.json`.
- **Công thức / Số liệu:** Toàn tập `-12,07` (`[-43,47; +13,61]`); $x=0$: `+44,85`; $x\ge 1$: `-39,64` (`[-83,76; -0,97]`); `Spend_Q4`: `-119,82` (`[-244,78; -16,74]`).
- **Ranh giới không phóng đại:** Không tuyên bố CLV "đánh bại tuyệt đối mọi mốc trên mọi nhóm khách"; thừa nhận rõ hạn chế trên nhóm $x=0$ và đóng góp khiêm tốn của Gamma–Gamma.

### Q22. Mô hình Gamma–Gamma thực sự đóng góp bao nhiêu so với dùng thẳng trung bình chi tiêu cá nhân $m_x$?
- **Trả lời ngắn:** Rất khiêm tốn trên toàn tập; thực nghiệm loại trừ V10 cho thấy trên UCI, Gamma–Gamma chỉ tạo cải thiện rõ ở nhóm chi tiêu đỉnh `Spend_Q4` (`-39,37` GBP nhờ hồi quy về trung bình) và làm tăng nhẹ sai số ở nhóm chi tiêu thấp `Spend_Q1` (`+44,90` GBP).
- **Trả lời chuyên sâu:** Công thức hậu nghiệm $\mathbb{E}[M \mid x, m_x]$ là trung bình có trọng số giữa giá trị chung và $m_x$. Khi $x$ lớn (trung vị $84{,}5$ đơn ở nội bộ), co rút tiến về `0`; trên UCI còn có tương quan Spearman $r_s = 0{,}2125$ giữa tần suất và giá trị đơn (vi phạm nhẹ giả định độc lập của Fader–Hardie). Trên nội bộ (mốc 31/05), MLE không phạt giảm `-2,21%` MAE so với trung bình cá nhân (`99.524` vs `101.775` VND).
- **Dẫn chứng:** Chương 1 (Mục 1.5), Chương 3 (Mục 3.4, Bảng 3.15–3.16).
- **Công thức / Số liệu:** UCI `GG vs BG*Pers`: toàn tập `+5,51` GBP (`[-1,34; +11,07]`), `Spend_Q4`: `-39,37` GBP (`[-66,17; -18,06]`).
- **Ranh giới không phóng đại:** Ghi nhận trung thực phần lớn cải thiện CLV đến từ BG/NBD chứ không phải Gamma–Gamma.

### Q23. Tại sao tham số $p_{\text{GG}}$ ban đầu trên đơn vị VND bị phồng tới `2.764,5`? Có phải lỗi công thức MLE không?
- **Trả lời ngắn:** Không phải lỗi công thức (hàm mật độ biên `Eq. 1.21` đã kiểm chứng giải tích); nguyên nhân là phạt $L_2$ ($\lambda=0{,}01$) đặt lên $\ln(\gamma_{\text{GG}})$ khi đơn vị VND cỡ $10^5\text{--}10^6$ đã nén $\gamma_{\text{GG}}$ và buộc $p_{\text{GG}}$ phồng lên để giữ nguyên trung bình $p_{\text{GG}}\gamma_{\text{GG}}/(q_{\text{GG}}-1)$.
- **Trả lời chuyên sâu:** Khi chuẩn hóa dữ liệu về trung vị $= 100$ hoặc bỏ phạt ($\lambda = 0$), $p_{\text{GG}}$ lập tức trở về mức hợp lý (`42,54` và `7,38`, tương đồng `4,09` trên UCI) và MAE giảm từ `101.769` xuống `99.524` VND. Độ biến thiên nội cá nhân (CV `0,56–0,69`) bác bỏ giả thuyết dữ liệu hằng số.
- **Dẫn chứng:** Chương 3 (Mục 3.4, Bảng 3.15 và Bảng 3.17).
- **Công thức / Số liệu:** $p_{\text{GG}}$ nội bộ: phạt thô VND `2.764,5` -> chuẩn hóa trung vị 100: `42,54` -> không phạt: `7,38`.
- **Ranh giới không phóng đại:** Nên đặt chuẩn hóa thang đo trước khi tối ưu MLE làm mặc định trong phiên bản sản xuất.

### Q24. Tại sao trên dữ liệu UCI bán sỉ B2B (20 mã hàng, dự báo nhu cầu), Panel $L_1$ có WAPE thấp nhất (`75,55%`) nhưng Bias tới `+50,21%`?
- **Trả lời ngắn:** Vì phân phối bán sỉ B2B lệch phải cực mạnh (nhiều ngày bán ít xen kẽ vài đơn sỉ khổng lồ), nên hàm $L_1$ ước lượng trung vị có điều kiện luôn thấp hơn rất nhiều so với trung bình toán học.
- **Trả lời chuyên sâu:** Điều này tạo nên đánh đổi điển hình giữa WAPE và độ lệch tổng lượng bán. Ghép lai Panel–Thống kê giảm Bias gần một nửa (`+26,48%`, WAPE `81,90%`), còn Panel Tweedie kéo Bias về `-10,44%` (WAPE `94,28%`). Do thiếu dữ liệu hợp đồng đặt trước B2B, dự báo điểm có giới hạn rõ rệt.
- **Dẫn chứng:** Chương 1 (Mục 1.2.3), Chương 3 (Mục 3.2.3, Bảng 3.6).
- **Công thức / Số liệu:** Panel $L_1$: WAPE `75,55%`, Bias `+50,21%`; Panel Tweedie: WAPE `94,28%`, Bias `-10,44%`.
- **Ranh giới không phóng đại:** Không dùng thuần $L_1$ để lập kế hoạch nhập hàng cho kênh bán sỉ B2B vì sẽ thiếu hụt hệ thống.

### Q25. Vì sao trên nhóm hàng đuôi dài bán chậm (55,7% ngày bằng 0), Panel $L_1$ rơi về WAPE `100,0%`?
- **Trả lời ngắn:** Theo tính chất toán học, khi $P(Y=0 \mid X) > 0{,}5$, trung vị có điều kiện bằng đúng `0`, nên mô hình tối ưu $L_1$ dự báo $\hat{y} = 0$ mọi ngày dẫn đến WAPE `100%`.
- **Trả lời chuyên sâu:** Phép kiểm tra trên `3` tầng sản lượng (`150` chuỗi, `Bảng 3.5`) cố ý bộc lộ giới hạn này: ở tầng đuôi dài (`0,44` ĐV/ngày), Croston–SBA đạt WAPE toàn kỳ tốt nhất (`69,47%`), còn Panel khử kiểm duyệt dẫn đầu trên ngày còn hàng (`42,95%`). Hệ thống thực tế cần phân tầng chọn mô hình theo độ thưa thay vì dùng một hàm mất mát duy nhất.
- **Dẫn chứng:** Chương 1 (Mục 1.2.3), Chương 3 (Mục 3.2.2, Bảng 3.5).
- **Công thức / Số liệu:** Đuôi dài (`55,7%` ngày = `0`): Panel $L_1$ `100,0%` vs Panel–ETS `74,56%` vs Croston–SBA `69,47%`.
- **Ranh giới không phóng đại:** Không khẳng định Panel–ETS tối ưu cho mọi mặt hàng; cần mô hình hai pha (Hurdle/ZINB) hoặc Croston–SBA cho hàng bán chậm.

### Q26. Vì sao dự báo dòng tiền ra 91 ngày lại chọn mô hình "Lai thứ--ngày tháng" (`monthday_hybrid`) thay vì Tổ hợp thích nghi?
- **Trả lời ngắn:** Vì dòng tiền chi doanh nghiệp bị chi phối bởi lịch cố định theo **ngày trong tháng** (trả lương, thuê mặt bằng, thanh toán công nợ định kỳ) bên cạnh nhịp thứ trong tuần; mô hình này đạt WAPE ngoài mẫu `20,88%` (tốt hơn Tổ hợp `25,41%` trên xác thực).
- **Trả lời chuyên sâu:** Các mô hình thuần chu kỳ tuần $m=7$ bỏ sót các đỉnh chi rơi vào ngày mùng 1, 15 hoặc cuối tháng. Kết hợp hai thành phần chu kỳ giúp giảm cả MAE xác thực (`246,0` vs `258,1` tr) lẫn ngoài mẫu (`213,6` tr).
- **Dẫn chứng:** Chương 1 (Bảng 1.1), Chương 3 (Bảng 3.7–3.9).
- **Công thức / Số liệu:** Dòng tiền ra 91N (mốc thống nhất 04/12/2026): WAPE `20,88%`, Bias `+9,33%`, CQR bao phủ `97,80%`.
- **Ranh giới không phóng đại:** Độ rộng MPIW dòng tiền ra vẫn lớn (`141,89%` TB ngày) vì các đợt chi lương/công nợ tạo đuôi cao đột biến.

### Q27. Tại sao trên chuỗi doanh số tháng Hoa Kỳ (MRTS), độ bao phủ ACI `91,67%` lại có khoảng tin cậy Wilson rất rộng `[64,6%; 98,5%]`?
- **Trả lời ngắn:** Vì cỡ mẫu kiểm tra ngoài mẫu chỉ có $n = 12$ tháng (`11/12 = 91,67%`), nên sai số chuẩn nhị thức lên tới $\pm 7{,}98$ điểm %; khóa luận báo cáo KTC Wilson `95%` để không phóng đại độ chắc chắn trên mẫu nhỏ.
- **Trả lời chuyên sâu:** Tập MRTS có `293` tháng (1992–2016), tách `12` tháng cuối kiểm tra theo chuẩn dự báo năm. Auto-ETS giảm dần đạt WAPE `4,72%` (Bias `+0,66%`), chứng tỏ bộ chọn mô hình tự động thích ứng được từ tần suất ngày sang tháng.
- **Dẫn chứng:** Chương 3 (Mục 3.2.4, Bảng 3.7–3.8).
- **Công thức / Số liệu:** MRTS ($n=12$): WAPE `4,72%`, bao phủ `11/12 = 91,67%`, Wilson 95% `[64,6%; 98,5%]`.
- **Ranh giới không phóng đại:** Không lấy `11/12` làm bằng chứng bao phủ vững cho ACI; bằng chứng chính của Conformal nằm ở 5 cửa sổ FreshRetailNet-50K (`N=1.750`).

### Q28. Tại sao phát hiện bất thường dùng sàn MAD `8%` kết hợp BH-FDR thay vì z-score truyền thống?
- **Trả lời ngắn:** Trung bình và độ lệch chuẩn rất nhạy với chính ngày ngoại lệ (hiệu ứng masking), còn quét nhiều ngày với ngưỡng $p<0{,}05$ gây ngập cảnh báo giả; MAD theo cùng thứ kèm sàn `8%` và hiệu chỉnh BH-FDR ($q=0{,}05$) tránh cả hai lỗi.
- **Trả lời chuyên sâu:** Chia theo cùng thứ loại bỏ biến động cuối tuần (`1,25x`). Sàn `8%` trung vị ngăn $\mathrm{MAD}_d \approx 0$ ở chuỗi ổn định tạo ra z-score vô hạn cho dao động nghiệp vụ không đáng kể, đồng thời kết hợp ngưỡng biên độ thực tế $\ge 20\%$ trung vị.
- **Dẫn chứng:** Chương 1 (Mục 1.6, Eq. 1.23).
- **Công thức / Số liệu:** $\hat{\sigma}_d = \max(1{,}4826\,\mathrm{MAD}_d,\; 0{,}08|\tilde{y}_d|)$; $q_{\text{FDR}} = 0{,}05$.
- **Ranh giới không phóng đại:** BH-FDR đảm bảo kiểm soát FDR dưới độc lập hoặc PRDS; các chuỗi sốc nhiều ngày liên tiếp có thể vẫn gây phụ thuộc cục bộ nhẹ.

### Q29. Vì sao phân tích giỏ hàng kết hợp phân phối Siêu bội $2 \times 2$ + BH-FDR thay vì chỉ xếp hạng theo Lift?
- **Trả lời ngắn:** Hệ số Lift thuần dễ ưu tiên các cặp sản phẩm rất hiếm vô tình đi chung `1–2` hóa đơn; kiểm định Siêu bội đánh giá trực tiếp xác suất đồng xuất hiện ngẫu nhiên, còn BH-FDR lọc dương tính giả khi kiểm định hàng trăm cặp SKU.
- **Trả lời chuyên sâu:** Với `60` SKU có $\binom{60}{2} = 1.770$ cặp tiềm năng; ở ngưỡng $p < 0{,}05$ ngẫu nhiên sẽ có gần `90` cặp giả mạo. Kiểm định Siêu bội + BH-FDR ($q < 0{,}05$) giữ lại đúng các cặp có liên kết bền vững (ví dụ `Lift = 1,77`, $z = 4{,}98$, $q_{\text{FDR}} < 0{,}0001$).
- **Dẫn chứng:** Chương 1 (Mục 1.6, Eq. 1.25), Chương 3 (Bảng 3.22).
- **Công thức / Số liệu:** $\mathbb{E}_{H_0}[n_{AB}] = n_A n_B / N$, $z_{AB} = (n_{AB} - \mathbb{E}[n_{AB}]) / \sqrt{\mathrm{Var}_{H_0}(n_{AB})}$.
- **Ranh giới không phóng đại:** Tương quan mua kèm không đồng nghĩa quan hệ nhân quả (cần thử nghiệm A/B trưng bày thực tế để đo hiệu quả bán chéo).

### Q30. Cách sinh DGP của bộ mô phỏng nội bộ có thiên vị BG/NBD như thế nào?
- **Trả lời ngắn:** Bộ sinh nội bộ gán mốc rời bỏ vĩnh viễn cho `55%` khách hàng sau `180–1.500` ngày với tần suất mua ổn định trước khi rời bỏ — gần khớp giả định "mua Poisson rồi chết hẳn" của BG/NBD, làm AUC nội bộ lên tới `0,9896` (ngang Recency `0,9884`).
- **Trả lời chuyên sâu:** Thay vì giấu cấu trúc sinh dữ liệu, Phần III công bố minh bạch bốn quy luật DGP (cường độ Gamma–Poisson, vòng đời khách, cấu trúc giỏ hàng 2 đỉnh bán lẻ/B2B, trễ giao hàng 12%) và dựa vào dữ liệu thật UCI Online Retail II để đo giá trị thực tế của mô hình CLV.
- **Dẫn chứng:** Phần III (Mục 3), Chương 3 (Mục 3.4, Bảng 3.15).
- **Công thức / Số liệu:** Nội bộ: BG/NBD AUC `0,9896` vs Recency `0,9884`; UCI thật: $\mathbb{E}[Y]$ AUC `0,8073` vs Recency `0,7698`.
- **Ranh giới không phóng đại:** Mọi tuyên bố tổng quát hóa của BG/NBD đều bám kết quả UCI thật, không suy từ `0,9896` của tập mô phỏng.

---

## NHÓM 2 — THỐNG KÊ, HỌC MÁY & DỰ BÁO CONFORMAL (15 CÂU: Q31–Q45)

### Q31. Tại sao phải gom MAE theo từng chuỗi ($n=50$) trước khi chạy kiểm định Wilcoxon thay vì kiểm định trực tiếp trên `1.750` quan sát ngày?
- **Trả lời ngắn:** Để tránh sai lầm lặp giả mẫu (pseudo-replication): các ngày liên tiếp trong cùng một chuỗi và các cửa hàng trong cùng một ngày lịch không độc lập, nên gộp `1.750` điểm sẽ làm phồng giả mức ý nghĩa thống kê ($p$-value quá nhỏ).
- **Trả lời chuyên sâu:** Khóa luận gom sai số theo từng chuỗi độc lập ($n=50$ chuỗi ở 50 cửa hàng vật lý riêng biệt), áp dụng kiểm định Wilcoxon có dấu ghép cặp hai phía kèm hiệu chỉnh kiểm định bội bậc xuống Holm--Bonferroni ($p_{\text{Holm}}$).
- **Dẫn chứng:** Chương 3 (Mục 3.1), Slide QA 1 (`Q2`).
- **Công thức / Số liệu:** `5` cửa sổ: $n=50$ cặp chuỗi, $m=6$ đối chứng, Panel–ETS vs Panel $L_2$: $p_{\text{Holm}} = 4{,}94 \times 10^{-6}$.
- **Ranh giới không phóng đại:** Ngay cả khi gom theo `50` cửa hàng, tương quan chéo giữa cửa hàng cùng ngày ($r = 0{,}378$) vẫn tồn tại nên khóa luận báo cáo thêm KTC bootstrap phân cụm và cỡ hiệu ứng.

### Q32. Trong mô phỏng `30` hạt giống, tại sao không chỉ dựa vào $p = 1{,}86 \times 10^{-9}$ mà phải báo cáo Cohen's $d_z$ và Cliff's $\delta$?
- **Trả lời ngắn:** Trong mô phỏng, người nghiên cứu có thể tự tăng số hạt giống tùy ý để kéo $p$-value nhỏ tùy thích (với $n=30$, thắng `30/30` luôn cho cận dưới $2/2^{30} = 1{,}86 \times 10^{-9}$); cỡ hiệu ứng $d_z, \delta$ và KTC `95%` mới phản ánh độ lớn lợi ích thực chất.
- **Trả lời chuyên sâu:** So với quy tắc tĩnh, $d_z = 5{,}34,\; \delta = 1{,}00$ là khoảng cách rất lớn; so với chuẩn mạnh Empirical Base-Stock, $d_z = 0{,}68\text{--}0{,}97$ ($\delta = 0{,}37\text{--}0{,}52$) chứng minh lợi ích cỡ trung bình đến lớn và thực chất.
- **Dẫn chứng:** Phần III (Mục 4), Chương 3 (Mục 3.3.1).
- **Công thức / Số liệu:** $d_z = \bar{\Delta} / s_\Delta$; $\delta = P(A>B) - P(A<B)$.
- **Ranh giới không phóng đại:** Cỡ hiệu ứng trên mô phỏng chỉ phản ánh độ tách biệt trong môi trường giả định; phải đối chiếu song song cỡ hiệu ứng trên cầu thật FreshRetailNet-50K ($d_z = 1{,}594$).

### Q33. Tại sao không coi kiểm định Ljung--Box là "kiểm định giả thuyết khả hoán" (exchangeability test)?
- **Trả lời ngắn:** Về toán học, Ljung--Box kiểm định tự tương quan tuyến tính (nhiễu trắng) của chuỗi phần dư, còn tương quan cặp cửa hàng đo cú sốc chung theo mặt cắt ngang — cả hai là **phép chẩn đoán phụ thuộc** cho thấy điều kiện khả hoán không nghiệm đúng, chứ không phải kiểm định hình thức riêng cho tính khả hoán.
- **Trả lời chuyên sâu:** Hai tín hiệu thực đo ($\mathrm{ACF}(1) = 0{,}236$, `30%` chuỗi $p<0{,}05$; phần dư ngày $Q=28{,}04, p=0{,}00022$; tương quan chéo cửa hàng $r = 0{,}378, p_{90}=0{,}690$) đủ chỉ ra nguyên nhân vật lý khiến độ bao phủ Split-CQR dao động `84,86%–95,14%` qua `W1–W5`.
- **Dẫn chứng:** Chương 1 (Mục 1.3), Chương 3 (Mục 3.2.2), `docs/METHOD_VALIDATION.md`.
- **Công thức / Số liệu:** $Q = n(n+2)\sum_{k=1}^7 \hat{\rho}_k^2 / (n-k) = 28{,}04$ ($p = 0{,}00022$).
- **Ranh giới không phóng đại:** Không khẳng định Split-CQR đảm bảo toán học $\ge 90\%$ trên chuỗi thời gian phụ thuộc; luôn báo cáo độ bao phủ thực nghiệm (~`88,7%–89,9%`).

### Q34. So sánh Split-CQR, Block-Conformal và NexCP (Barber et al., 2023) qua từng cửa sổ `W1–W5`: nên chọn phương pháp nào?
- **Trả lời ngắn:** Có sự đánh đổi rõ giữa độ ổn định và độ bám mục tiêu: **Split-CQR** có khoảng hẹp nhất (`MPIW 13,69`) và độ biến động theo tuần thấp nhất (`88,74 ± 4,29%`); **NexCP ($\rho=0{,}95$)** kéo trung bình sát `90%` nhất (`89,89 ± 7,12%`, `W2–W5: 90,79%`, còn hàng `91,93%`) với khoảng rộng hơn `+11,5%` (`15,26`).
- **Trả lời chuyên sâu:** Phân rã từng tuần V10 (`Bảng 3.5`) cho thấy `Block-recent2` trên phân vị thô dao động mạnh ở `W4` (`72,29%`, SD `10,77%`) do quên lịch sử cũ quá nhanh; NexCP làm mượt bằng trọng số mũ giảm dần $\rho \in \{0{,}85; 0{,}90; 0{,}95\}$ giúp ổn định hơn Block cứng (`SD 7,12%` vs `10,77%`) và đưa trung bình sát `90%`. Cả ba đều tránh hoàn toàn sự cố `W3` của bản Refit (`52,86%`).
- **Dẫn chứng:** Chương 3 (Mục 3.2.2, Bảng 3.4 và Bảng 3.5), `docs/EXPERIMENT-CLV-CONFORMAL-DEEP-V10.json`.
- **Công thức / Số liệu:** Split-CQR `88,74 ± 4,29%` (`13,69`) vs NexCP(0,95) `89,89 ± 7,12%` (`15,26`) vs Refit `83,14 ± 18,03%` (`W3: 52,86%`).
- **Ranh giới không phóng đại:** Không phương pháp nào giữ đúng `90%` ở từng tuần riêng lẻ trong bối cảnh 50 cửa hàng chịu cú sốc lịch chung (`W4` giảm còn `82,6%–84,9%`).

### Q35. Tại sao bản CQR huấn luyện lại sau hiệu chuẩn (`strict_split_cqr=False`) lại sụp đổ ở cửa sổ `W3` xuống còn `52,86%`?
- **Trả lời ngắn:** Vì nó ghép thêm tập hiệu chuẩn vào để huấn luyện lại hai cây phân vị (làm biên phân vị thô co sát dữ liệu hơn) nhưng lại giữ nguyên ngưỡng bù $Q_{1-\alpha}$ tính trước đó, khiến $\mathrm{MPIW}$ ở `W3` tụt hơn một nửa từ `9,83` xuống `4,46`.
- **Trả lời chuyên sâu:** Theo Romano et al. (2019), ngưỡng $Q_{1-\alpha}$ chỉ hợp lệ cho *đúng cặp mô hình phân vị* đã dùng để sinh điểm không phù hợp $E_{i,t}$. Khi khớp lại cây trên `train + cal`, phân phối sai số thay đổi, phá vỡ hiệu chuẩn và đẩy `33,43%` quan sát rơi dưới cận dưới cùng `13,71%` vượt cận trên.
- **Dẫn chứng:** Chương 1 (Mục 1.3), Chương 3 (Mục 3.2.2, Bảng 3.4–3.5).
- **Công thức / Số liệu:** Cửa sổ `W3`: Refit `52,86%` (`MPIW 4,46`; under-miss `33,43%`, over-miss `13,71%`) vs Strict Split-CQR `86,29%` (`MPIW 9,83`).
- **Ranh giới không phóng đại:** Thí nghiệm này chứng minh bắt buộc phải giữ `strict_split_cqr = True` trong mã nguồn vận hành.

### Q36. Vì sao ACI của Gibbs & Candès (2021) chỉ đạt `86,81%–89,29%` trên 4 luồng doanh nghiệp thay vì đúng `90%`?
- **Trả lời ngắn:** Do độ trễ thích nghi trên mẫu kiểm tra ngắn ($n=28$ hoặc $n=91$ ngày) với bước cập nhật $\gamma_{\text{ACI}} = 0{,}05$; định lý hội tụ của ACI là tiệm cận khi $T \to \infty$, không phải trên vài chục bước ngắn.
- **Trả lời chuyên sâu:** Cả 4 khoảng tin cậy Wilson `95%` đều chứa mốc `90%` (ví dụ `89,29%` có KTC `[72,8%; 96,3%]`), nhưng giá trị điểm hơi thấp hơn `90%`. Đổi lại, ACI giúp thu hẹp khoảng dự báo so với CQR đơn điệu vốn có độ bao phủ tới `95,6%–97,8%` và `MPIW` rất rộng.
- **Dẫn chứng:** Chương 1 (Mục 1.3, Eq. 1.11), Chương 3 (Bảng 3.9).
- **Công thức / Số liệu:** $\alpha_{t+1} = \mathrm{clip}(\alpha_t + 0{,}05(\alpha_{\text{cov}} - \mathrm{err}_t), 0{,}01, 0{,}50)$; ACI `86,81%–89,29%`.
- **Ranh giới không phóng đại:** Không tuyên bố ACI đạt chuẩn `90%` trên chuỗi ngắn; trình bày rõ như một cơ chế thích nghi có độ trễ.

### Q37. Độ rộng khoảng dự báo MPIW lên tới `84,9%–141,9%` trung bình ngày thì dùng để làm gì trong vận hành?
- **Trả lời ngắn:** Khoảng `90%` cấp toàn chuỗi quá rộng để dùng biên trên đi đặt hàng trực tiếp; hệ thống chỉ dùng nó cho kiểm tra sức chịu đựng thanh khoản (stress-test dòng tiền ngày chi đỉnh), còn khi đặt hàng SKU thì quy đổi độ phân tán về phân vị tới hạn $q^*$ Newsvendor gắn trần FEFO.
- **Trả lời chuyên sâu:** Việc trung thực thừa nhận nhược điểm sắc nét (`MPIW`) thể hiện hiểu biết thực tiễn: khoảng tin cậy `90%` của chuỗi tổng hợp luôn rộng khi có cú sốc chi lương/công nợ và khuyến mãi. Tách vai trò quản trị rủi ro dòng tiền khỏi công thức đặt hàng giúp tránh nhập dư hàng tươi sống.
- **Dẫn chứng:** Chương 3 (Mục 3.2.4, Bảng 3.9), Phần V (Hạn chế 2).
- **Công thức / Số liệu:** MPIW `90%` (04/12/2026): Doanh thu `87,9%`, Sản lượng `84,9%`, Tiền vào `99,7%`, Tiền ra `141,9%`.
- **Ranh giới không phóng đại:** Thừa nhận độ sắc nét còn hạn chế và cần đặc trưng lịch chi/khuyến mãi tường minh hơn nếu muốn thu hẹp khoảng.

### Q38. Có thể kết luận học máy (RF, XGBoost) và học sâu (GRU) kém hơn thống kê/Panel từ Bảng 3.2 không?
- **Trả lời ngắn:** **Tuyệt đối không**; Bảng 3.2 chỉ chứng minh rằng **huấn luyện đơn chuỗi trên lịch sử rất ngắn (`90` ngày, `7` cửa sổ trượt mỗi chuỗi)** khiến RF (`min_samples_leaf=10`), XGBoost và GRU bị thiếu mẫu hoặc quá khớp.
- **Trả lời chuyên sâu:** Khi gộp nhiều chuỗi vào cùng một mô hình cây tăng cường (Global Panel GBDT — cùng bản chất với XGBoost/LightGBM nhưng học chéo đa chuỗi), sai số lập tức giảm một nửa từ `21,53%` xuống `10,44%–10,72%`. Khóa luận nêu rõ chưa đối chứng với học sâu đa chuỗi như TFT hay PatchTST.
- **Dẫn chứng:** Chương 3 (Mục 3.2.1, Bảng 3.2), Phần V (Hạn chế 2).
- **Công thức / Số liệu:** Đơn chuỗi (`7` cửa sổ): RF `20,85%`, XGB `21,53%`, GRU `31,74%` vs Học gộp Panel `10,44%–10,72%`.
- **Ranh giới không phóng đại:** Không bao giờ suy rộng chống lại mạng học sâu đa chuỗi hoặc GBDT huấn luyện toàn cục.

### Q39. Tại sao không chạy thêm TFT hoặc PatchTST để đối sánh?
- **Trả lời ngắn:** Do hai lý do: lịch sử FreshRetailNet-50K ngắn (`62–90` ngày, chưa phát huy hết lợi thế cửa sổ ngữ cảnh dài của Transformer) và giới hạn tài nguyên tính toán thuần CPU trên máy cá nhân (không có GPU rời).
- **Trả lời chuyên sâu:** Thay vì chạy một bản TFT/PatchTST cấu hình quá nhỏ hoặc chưa hội tụ trên CPU gây so sánh thiếu công bằng, khóa luận chọn đưa rõ vào phần hạn chế và hướng phát triển, tập trung tối ưu sâu và kiểm chứng nghiêm ngặt họ mô hình thống kê + Global Panel + Conformal.
- **Dẫn chứng:** Phần II (Bảng 0.1), Phần V (Hạn chế 2 & Kiến nghị).
- **Công thức / Số liệu:** Máy thử nghiệm: CPU Intel Core i5-12400F, `16 GB` RAM, không GPU rời.
- **Ranh giới không phóng đại:** Thừa nhận rõ thiếu đối chứng học sâu đa chuỗi là một giới hạn mở của khóa luận.

### Q40. Bộ chọn Top-50 chuỗi FreshRetailNet-50K trong đánh giá gốc trượt 5 cửa sổ có bị rò rỉ tương lai không?
- **Trả lời ngắn:** Không; ở thí nghiệm gốc trượt 5 cửa sổ (`Bảng 3.4`), Top-50 chuỗi được xếp hạng hoàn toàn trên `62` ngày đầu (ngày `1..62`) trước gốc đánh giá đầu tiên (ngày `63`), trùng `40/50` chuỗi với cách chọn ngày `1..90` ở lát cắt đầu.
- **Trả lời chuyên sâu:** Tương tự, khung `4` giờ cao điểm chiều (14:00–18:00) trong thí nghiệm re-censoring cũng được xác định thuần trên ngày `1..62`, và mọi thang đo $L_{i,t}$ cùng dự báo ở cửa sổ $W_k$ chỉ dùng dữ liệu đến trước ngày mở đầu cửa sổ đó.
- **Dẫn chứng:** Chương 3 (Mục 3.2.2), `scripts/experiment_freshretailnet_rigor_v6.py`, `scripts/experiment_inventory_sensitivity_v10.py`.
- **Công thức / Số liệu:** Origins: `[62, 69, 76, 83, 90]`, kiểm tra ngày `63..97` (`35` ngày $\times 50$ chuỗi $= 1.750$).
- **Ranh giới không phóng đại:** Tập Top-50 tập trung nhóm hàng bán chạy (`17,77` ĐV/ngày); khả năng tổng quát sang hàng bán chậm được kiểm tra riêng ở `Bảng 3.5` (`150` chuỗi `3` tầng).

### Q41. Tổ hợp thích nghi dùng số mũ phạt $\eta_{\text{ens}} = 2$ (nghịch đảo bình phương MAE) có ưu điểm gì so với trung bình đơn giản?
- **Trả lời ngắn:** Phạt bình phương MAE đẩy mạnh trọng số về ứng viên chính xác nhất trên lát cắt xác thực gần nhất, giảm ảnh hưởng của mô hình yếu nhưng vẫn giữ độ đa dạng từ $K=3$ mô hình để giảm phương sai.
- **Trả lời chuyên sâu:** Khi $K=3$ ứng viên có MAE gần nhau, trọng số tự động phân bổ đều giúp mượt hóa sai số; khi một ứng viên vượt trội (ví dụ gặp mùa vụ rõ), trọng số tập trung cao hơn mà không quá nhạy như chọn cứng `Top-1`.
- **Dẫn chứng:** Chương 1 (Mục 1.2.3, Eq. 1.7).
- **Công thức / Số liệu:** $w_k \propto (\mathrm{MAE}_{k,W} + \varepsilon)^{-2}$, $K=3$.
- **Ranh giới không phóng đại:** Trọng số chỉ phản ánh sai số trên `3–5` lát cắt gần nhất, nên nếu chuỗi vừa đổi chế độ đột ngột có thể cần 1 chu kỳ để thích nghi.

### Q42. Vì sao trên 4 luồng doanh nghiệp, khóa luận lại chọn mốc cắt thống nhất `04/12/2026` trong khi ảnh chụp giao diện là `10/12/2026`?
- **Trả lời ngắn:** Mốc `04/12/2026` khớp hoàn toàn chuỗi dòng tiền `91` ngày giữa Bảng 3.7, 3.8 và 3.9 (`19,48%` và `20,88%`), loại bỏ lệch số liệu giữa các bảng; còn ảnh chụp giao diện `10/12/2026` phản ánh ảnh chụp vận hành sống có thêm `6` ngày dữ liệu mới.
- **Trả lời chuyên sâu:** Khóa luận ghi chú minh bạch sự khác biệt mốc thời gian ngay dưới Bảng 3.9, Bảng 3.22 và Hình 3.4 để hội đồng dễ đối chiếu từng nguồn JSON mà không nhầm thành mâu thuẫn số liệu.
- **Dẫn chứng:** Chương 3 (Bảng 3.9, Bảng 3.22, Hình 3.4).
- **Công thức / Số liệu:** Mốc 04/12/2026: Tiền vào `19,48%`, Tiền ra `20,88%`; cửa sổ huấn luyện khóa `14/11/2026` (`1.779` ngày).
- **Ranh giới không phóng đại:** Các số liệu chụp UI sống thay đổi nhẹ theo ngày chạy mô phỏng; các bảng khoa học cố định theo mốc cắt JSON đã băm SHA-256.

### Q43. Nghiệm MLE của BG/NBD và Gamma–Gamma trên UCI có nhạy với mẫu dữ liệu (bất ổn định hội tụ) không?
- **Trả lời ngắn:** Rất ổn định; kiểm định `5` mẫu con ngẫu nhiên `80%` trong V10 cho độ lệch chuẩn tham số rất nhỏ: BG/NBD ($r \pm 0{,}0093,\; \alpha \pm 0{,}90,\; a \pm 0{,}0058,\; b \pm 0{,}0339$) và Gamma–Gamma chuẩn hóa ($p \pm 0{,}31,\; q \pm 0{,}035,\; \gamma \pm 1{,}50\,\text{GBP}$).
- **Trả lời chuyên sâu:** Toàn bộ `5/5` lần chạy L-BFGS-B đều hội tụ mượt, xác nhận nghiệm MLE không rơi vào cực tiểu cục bộ bất thường khi chuẩn hóa đơn vị về trung vị `= 100`.
- **Dẫn chứng:** Chương 3 (Mục 3.4), `docs/EXPERIMENT-CLV-CONFORMAL-DEEP-V10.json`.
- **Công thức / Số liệu:** Toàn tập UCI: $r=0{,}5205,\; \alpha=39{,}50,\; a=0{,}2554,\; b=2{,}4755$; GG chuẩn hóa: $p=11{,}07,\; q=2{,}41,\; \gamma=56{,}79\,\text{GBP}$.
- **Ranh giới không phóng đại:** Độ ổn định MLE xác nhận tính tin cậy của thuật toán tối ưu, không tự chứng minh mọi giả định phân phối của mô hình đều đúng tuyệt đối trên dữ liệu thật.

### Q44. Tại sao đánh giá phân loại mua lại của BG/NBD cần so thêm với hồi quy Logistic chống rò rỉ và Recency?
- **Trả lời ngắn:** Nếu chỉ báo cáo một con số AUC đơn lẻ (`0,8073` trên UCI hay `0,9896` trên nội bộ), không thể biết mô hình xác suất phức tạp có thực sự hơn quy tắc đơn giản hay không.
- **Trả lời chuyên sâu:** Trên nội bộ, Recency đạt `0,9884` gần sát BG/NBD (`0,9896`), phơi bày ngay tính đơn giản của DGP nội bộ; ngược lại, trên khách thật UCI, $\mathbb{E}[Y(183)]$ (`0,8073`) vượt rõ cả Recency (`0,7698`) lẫn Logistic huấn luyện không rò rỉ trên lát cắt trong (`0,7968`), chứng minh giá trị thực tế của BG/NBD.
- **Dẫn chứng:** Chương 3 (Mục 3.4, Bảng 3.15), `scripts/experiment_clv_uci_and_unified_v9.py`.
- **Công thức / Số liệu:** UCI AUC: $\mathbb{E}[Y(183)] = 0{,}8073 > \text{Logistic } 0{,}7968 > \text{Recency } 0{,}7698$.
- **Ranh giới không phóng đại:** Logistic chỉ dùng bộ đặc trưng RFM cơ bản; các mô hình học máy có thêm đặc trưng danh mục/giỏ hàng thực tế có thể đạt AUC cao hơn.

### Q45. Khóa luận dùng hàm siêu bội Gauss ${}_2F_1$ trong `Eq. (1.20)` có nguy cơ suy biến số học khi $a \approx 1$ không?
- **Trả lời ngắn:** Có; mẫu số $(a - 1)$ trong công thức Fader–Hardie (2005) suy biến khi $a \to 1$, nên mã nguồn chặn $|a - 1| \ge 10^{-5}$ và ổn định hóa log-odds bằng phép kẹp $[-60, 60]$ trước khi lấy mũ.
- **Trả lời chuyên sâu:** Đồng thời hàm log-hợp lý sử dụng `np.logaddexp` thay vì cộng trực tiếp `exp(ln1) + exp(ln2)` để chống tràn số (overflow/underflow) khi số lượt mua lặp $x_i$ lên tới hàng trăm đơn. Toàn bộ hàm được kiểm chứng bằng unit test giải tích trong `tests/`.
- **Dẫn chứng:** Chương 1 (Mục 1.5, Eq. 1.20), `src/retail_app/customer_clv.py:82–113`.
- **Công thức / Số liệu:** $|a - 1| \ge 10^{-5}$; `np.clip(log_odds, -60.0, 60.0)`.
- **Ranh giới không phóng đại:** Chặn cứng $|a-1| \ge 10^{-5}$ là biện pháp ổn định số học thực dụng thay vì khai triển giới hạn giải tích tại $a = 1$.

---

## NHÓM 3 — KIẾN TRÚC PHẦN MỀM, POSTGRESQL & HIỆU NĂNG (10 CÂU: Q46–Q55)

### Q46. Snapshot MVCC (`pg_export_snapshot`) trong hệ thống thực sự dùng ở đâu? Có giữ giao dịch mở suốt phiên chat không?
- **Trả lời ngắn:** Không giữ giao dịch mở qua từng phiên chat (điều đó sẽ gây phình MVCC/bloat); `pg_export_snapshot` chỉ dùng trong pha dựng ảnh chụp quy chiếu song song (`3` luồng công nhân `REPEATABLE READ`), còn truy vấn SQL tự do của `/api/execute` mở giao dịch chỉ đọc ngắn và gắn cận trên thời gian đúng bằng mốc `checkpoint` của ảnh chụp.
- **Trả lời chuyên sâu:** Cách tách này giải quyết đồng thời hai yêu cầu đối lập: 20 truy vấn tổng hợp lúc dựng ảnh chụp nhìn cùng đúng một khoảnh khắc nhất quán không lệch đồng nào giữa bảng tồn kho, công nợ và doanh thu; trong khi các truy vấn đọc tự do sau đó vẫn chốt đúng mốc ngày `checkpoint` để số liệu chatbot khớp bảng điều hành mà không khóa tài nguyên PostgreSQL.
- **Dẫn chứng:** Chương 2 (Mục 2.3, Hình 2.3), `src/retail_app/server.py`.
- **Công thức / Số liệu:** `3` worker threads (`REPEATABLE READ`), `20` report sections, `dashboard_cache` (`53.502` dòng bán lẻ ngày, `58.244` dòng tài khoản ngày).
- **Ranh giới không phóng đại:** Nếu dữ liệu nền vừa có giao dịch mới phát sinh giữa hai chu kỳ làm mới `60s`, ảnh chụp sẽ phản ánh mốc `checkpoint` cũ nhất quán chứ chưa theo từng giây (sub-second streaming).

### Q47. Tại sao số lượng bảng PostgreSQL là `66` bảng gốc và `19` khung nhìn thay vì `59` bảng như trong 3 tệp SQL lõi?
- **Trả lời ngắn:** Ba tệp khởi tạo lõi định nghĩa `59` bảng gốc và `16` khung nhìn; khi khởi chạy ứng dụng đầy đủ, bộ tổng hợp lũy tiến tạo thêm `5` bảng trong `dashboard_cache`, `2` bảng danh mục/tài sản mở rộng (`master.supplier_profiles`, `accounting.asset_components`) và `3` khung nhìn phân tích -> tổng `66` bảng gốc và `19` khung nhìn trên `12` lược đồ.
- **Trả lời chuyên sâu:** Con số `66 / 19` được kiểm đếm trực tiếp từ `information_schema.tables` trên cơ sở dữ liệu `twin` đang chạy trong kịch bản `verify_thesis_reproducibility_v10.py` và lưu dấu SHA-256.
- **Dẫn chứng:** Chương 2 (Mục 2.2, Bảng 2.1), `docs/REPRODUCIBILITY-MANIFEST-V10.json`.
- **Công thức / Số liệu:** `59 + 5 + 2 = 66` bảng gốc; `16 + 3 = 19` khung nhìn; `63/63` bất biến toàn vẹn.
- **Ranh giới không phóng đại:** Mọi con số kiểm toán lược đồ chỉ xác nhận tính nhất quán của CSDL mô phỏng `twin`.

### Q48. Khi phân rã độ trễ bằng `cProfile`, vì sao `269,4 req/s` của microbenchmark không tự động biến thành `269,4 req/s` trên ma trận tải hỗn hợp `5.000` yêu cầu?
- **Trả lời ngắn:** Vì `269,4 req/s` đo trên nhánh truy vấn CSDL đơn lẻ (`128` req), còn trên tải hỗn hợp `5.000` yêu cầu, khi `PgConnectionPool` triệt tiêu nút cổ chai DB (`99,6%` tái dùng), phép đo từng nhóm lập tức lộ ra **nút cổ chai thứ hai**: cổng `GET /api/data` (`10%` tải) tốn `328,3 ms/lượt` (`67,8%` tổng thời gian) để tuần tự hóa JSON và nén `gzip` lại toàn bộ ảnh chụp mỗi lần gọi!
- **Trả lời chuyên sâu:** Sau khi bổ sung thêm bộ đệm byte JSON/`gzip` mã hóa sẵn theo mã phiên bản ảnh chụp (`_API_DATA_WIRE_CACHE`) kết hợp `PgConnectionPool`, thông lượng toàn tải hỗn hợp `5.000` yêu cầu tăng từ `50,5–59,2` lên **`90,1–95,3 req/s`** ở `32–64` luồng (`1,55×–1,89×`), hạ `p95` từ `39,9%` đến `59,0%` và giảm một nửa CPU máy chủ (`13,4% -> 7,3%`) với `0,0%` lỗi.
- **Dẫn chứng:** Chương 4 (Mục 4.2, Bảng 4.3), `src/retail_app/db_pool.py`, `src/retail_app/server.py`, `docs/EXPERIMENT-LOAD-MATRIX-POOLED-V10.json`.
- **Công thức / Số liệu:** Unpooled `58,2 / 50,5 req/s` -> Pool-only `60,7 / 51,2` -> Pool + pre-encode `90,1 / 95,3 req/s` (`p95`: `1.109 -> 667 ms`, `2.415 -> 1.249 ms`).
- **Ranh giới không phóng đại:** Luôn tách bạch `269,4 req/s` (microbenchmark DB đơn lẻ) với `90,1–95,3 req/s` (toàn tải hỗn hợp `5.000` yêu cầu trên `ThreadingHTTPServer` đơn tiến trình).

### Q49. Bể kết nối tự viết `PgConnectionPool` (`db_pool.py`) xử lý rò rỉ trạng thái phiên PostgreSQL (`SET LOCAL ROLE`, `statement_timeout`) như thế nào?
- **Trả lời ngắn:** Mỗi kết nối trả về hàng đợi LIFO đều bắt buộc chạy `conn.rollback()` khi đóng giao dịch (hoặc `RESET ALL` nếu bật `autocommit`), kiểm tra `closed`/`broken` và tự loại bỏ kết nối quá hạn nhàn rỗi (`300s`) hay gặp `OperationalError`.
- **Trả lời chuyên sâu:** Trong PostgreSQL, mọi thiết lập `SET LOCAL ROLE`, `SET LOCAL statement_timeout`, `SET LOCAL TIME ZONE` chỉ có hiệu lực trong phạm vi một transaction và tự hủy sạch khi `ROLLBACK`/`COMMIT`. Ngoài ra, `db_pool.py` dùng `atexit.register(PG_POOL.close_all)` để đóng sạch kết nối khi tiến trình thoát và tự động nhường lại cho `psycopg.connect` khi unit test monkey-patch hàm kết nối.
- **Dẫn chứng:** Chương 2 (Mục 2.3), `src/retail_app/db_pool.py`, `tests/test_db_pool_v10.py`.
- **Công thức / Số liệu:** Tỷ lệ tái dùng `98,5%–100,0%` qua `5.000` yêu cầu (`4` kết nối tạo mới tối đa, `0` lỗi rò rỉ phiên).
- **Ranh giới không phóng đại:** Ở quy mô nhiều máy chủ sản xuất song song, vẫn nên dùng thêm PgBouncer ở tầng proxy cơ sở dữ liệu.

### Q50. Vì sao vẫn còn trần thông lượng quanh `~95 req/s` ở 64 luồng sau khi đã có `PgConnectionPool` và nén sẵn `/api/data`?
- **Trả lời ngắn:** Do hai nguyên nhân đo được: `20%` lưu lượng là truy vấn SQL 2 bước (`POST /api/prepare` + `POST /api/execute` = 2 vòng HTTP + phân tích AST `sqlglot`), và máy chủ `ThreadingHTTPServer` của thư viện chuẩn Python mở/đóng kết nối TCP mới không dùng HTTP/1.1 `keep-alive` trong một tiến trình duy nhất.
- **Trả lời chuyên sâu:** Tại `64` luồng, CPU máy chủ chỉ chiếm `7,3%` tổng máy (`1,0` lõi tương đương) và RAM ổn định `186,6 MB` (`0,0%` lỗi), chứng tỏ nút cổ chai còn lại nằm ở tầng HTTP socket đơn tiến trình của stdlib Python. Chuyển sang ASGI/WSGI (`uvicorn`/`gunicorn` nhiều worker + `keep-alive`) là bước nâng cấp tiếp theo.
- **Dẫn chứng:** Chương 4 (Mục 4.2, Bảng 4.3), Phần V (Hạn chế 5 & Kiến nghị).
- **Công thức / Số liệu:** `64` luồng V10: `95,3 req/s`, `CPU 7,3%`, `RSS 186,6 MB`, `0,0%` lỗi.
- **Ranh giới không phóng đại:** Nguyên mẫu phù hợp quy mô điều hành nội bộ chuỗi vừa (hàng chục người dùng đồng thời), không phải kiến trúc web công cộng chịu hàng nghìn kết nối/giây.

### Q51. Tại sao ở mức `16` luồng của V10 Full, `p99` tăng vọt lên `2.737 ms` trong khi `32` luồng chỉ là `787 ms`?
- **Trả lời ngắn:** Đó là hiện tượng thực tế khi luồng nền `auto_refresh` (`60s/lần`) trùng đúng nhịp chạy mức `16` luồng và làm mới ảnh chụp ngắn, khiến `~1%` yêu cầu chờ khóa cập nhật trong giây lát mà không gây lỗi (`0,0%`) và `p95` vẫn giảm `-27,1%`.
- **Trả lời chuyên sâu:** Khóa luận báo cáo nguyên vẹn con số `2.737 ms` kèm chú thích ở Bảng 4.3 thay vì xóa đi hay chạy lại để làm đẹp bảng, giúp hội đồng thấy đúng hành vi của cơ chế làm mới nền trên máy chủ đơn tiến trình.
- **Dẫn chứng:** Chương 4 (Bảng 4.3, chú thích `b`), `docs/EXPERIMENT-LOAD-MATRIX-POOLED-V10.json`.
- **Công thức / Số liệu:** `T=16`: `p50=179,8 ms`, `p95=488,9 ms` (`-27,1%`), `p99=2.737,2 ms`, `errors=0`.
- **Ranh giới không phóng đại:** Cho thấy cần tách hẳn tác vụ tính lại snapshot sang worker nền riêng biệt khi triển khai sản xuất.

### Q52. Bộ đệm LRU `16` phân đoạn và `Singleflight` khác gì một `dict` bọc `threading.Lock` đơn giản?
- **Trả lời ngắn:** Chia `16` phân đoạn (sharded lock) giảm tranh chấp khóa khi 32–64 luồng đọc đồng thời, còn `Singleflight` gộp nhiều yêu cầu trùng khóa đang chờ tính toán vào một lần chạy PostgreSQL duy nhất (chống hiệu ứng cache stampede).
- **Trả lời chuyên sâu:** Trong đợt áp lực `1.500` ca, `Singleflight` gộp `34` truy vấn trùng lặp và LRU đạt `284` lượt trúng đệm; còn ở bộ đệm `BREAKDOWN_CACHE` (`8` phân đoạn), truy vấn lặp phân rã doanh số giảm từ vài trăm ms xuống `< 10 ms`.
- **Dẫn chứng:** Chương 2 (Mục 2.3), Chương 4 (Mục 4.2), `src/retail_app/cache.py`.
- **Công thức / Số liệu:** `16` shards, `1.024` entries, TTL `300s`; `Singleflight` gộp `34` truy vấn trùng trong stress test.
- **Ranh giới không phóng đại:** Bộ đệm nằm trong bộ nhớ cục bộ của 1 tiến trình; nếu mở rộng đa tiến trình cần thay bằng Redis hoặc phân vùng khóa chung.

### Q53. Cầu dao ngắt mạch (Circuit Breaker) cho Ollama hoạt động ra sao khi tắt Ollama hoặc quá tải CPU?
- **Trả lời ngắn:** Sau `3` lỗi kết nối hoặc quá hạn liên tiếp tới Ollama (`127.0.0.1:11434`), cầu dao mở trong `30s` và chuyển thẳng câu hỏi sang nhánh công cụ đơn định + bộ biên dịch ngữ nghĩa mà không làm treo trang web.
- **Trả lời chuyên sâu:** Khi cầu dao mở, toàn bộ `24` công cụ tính toán và các mẫu SQL chuẩn vẫn hoạt động bình thường với độ chính xác số học giữ nguyên; hệ thống chỉ tạm bỏ qua phần viết đoạn diễn giải tự do bằng SLM 7,6B.
- **Dẫn chứng:** Chương 2 (Mục 2.3, Hình 2.3), `src/retail_app/sql_chat.py`.
- **Công thức / Số liệu:** Ngưỡng `3` lỗi liên tiếp -> mở `30s` -> tự động thử đóng lại (`half-open`).
- **Ranh giới không phóng đại:** Các câu hỏi ngoài từ vựng cần SLM hỗ trợ sẽ trả về gợi ý hỏi lại an toàn khi cầu dao đang mở.

### Q54. Sổ phê duyệt quyết định (Decision Audit Ledger) ngăn lỗi ghi trùng ngân sách bằng cơ chế nào?
- **Trả lời ngắn:** Mỗi quyết định được định danh bằng khóa duy nhất (`Idempotent key`) theo bộ ba `(ngày mốc, loại quyết định, phạm vi đối tượng)`, kết hợp hộp thoại xác nhận `2` bước và tự động đổi các đơn mua khẩn cấp lẻ sang trạng thái `đã gộp` (`superseded`) khi duyệt gói đơn tổng hợp theo nhà cung cấp.
- **Trả lời chuyên sâu:** Ngoài ra, sổ kiểm toán tách riêng khoản tiền chi ngân sách mua hàng (PO spend) khỏi phần giá trị vốn tồn kho/doanh thu được bảo vệ (protected value) để không cộng nhầm hai chỉ tiêu khác bản chất, và lưu vết đầy đủ thao tác thu hồi (revoke).
- **Dẫn chứng:** Chương 2 (Mục 2.5, Hình 2.5), `src/retail_app/decisions.py`.
- **Công thức / Số liệu:** Khóa duy nhất 3 thành phần; lưu bền vững trên SQLite cục bộ có unit test riêng.
- **Ranh giới không phóng đại:** Sổ phê duyệt hiện lưu SQLite đơn nút cục bộ, chưa đồng bộ đa người dùng qua kho ERP trung tâm hay chữ ký số doanh nghiệp.

### Q55. Tại sao giao diện web dùng HTML/CSS/JavaScript thuần thay vì React/Next.js? Có ảnh hưởng tới bảo mật XSS hay khả năng bảo trì không?
- **Trả lời ngắn:** Dùng Vanilla JS giúp chạy tức thì không cần bước biên dịch Node/Webpack, không phụ thuộc gói bên ngoài và nhúng gọn vào bản trình diễn tĩnh GitHub Pages; rủi ro XSS được chặn bằng `textContent`/escape có kiểm thử tự động và tiêu đề `Content-Security-Policy`.
- **Trả lời chuyên sâu:** Toàn bộ `41` bảng dữ liệu, `5` nhóm biểu đồ SVG và trang `/chat` đều được kiểm định tự động bằng `node:vm` (`audit_full_ui_clickthrough.mjs`, `0` lỗi `NaN`/`undefined`), cùng `24/24` ca bảo mật HTTP/XSS trong bộ Web QA (`122/122`).
- **Dẫn chứng:** Chương 2 (Mục 2.5), Chương 4 (Mục 4.3–4.4).
- **Công thức / Số liệu:** `8` thẻ, `4` vai trò, `41` bảng, `16/16` cặp tương phản màu WCAG 2.1 AA, `122/122` Web QA.
- **Ranh giới không phóng đại:** Nếu mở rộng thành sản phẩm thương mại lớn có nhiều lập trình viên giao diện, khung component có kiểu tĩnh (TypeScript/React) sẽ dễ bảo trì hơn.

---

## NHÓM 4 — TRỢ LÝ AI, HỘI THOẠI ĐA LƯỢT, TEXT-TO-SQL & BẢO MẬT (10 CÂU: Q56–Q65)

### Q56. Tại sao không để LLM (`Qwen2.5-7B`) tự sinh toàn bộ SQL như các hệ thống Text-to-SQL hiện đại?
- **Trả lời ngắn:** Thực nghiệm loại trừ trên `66` bảng cho thấy SLM cục bộ không có bộ biên dịch ngữ nghĩa rất dễ viết sai tên cột, sai công thức kế toán (quên trừ trả hàng hay nhầm VAT) và có nguy cơ sinh truy vấn nặng/nguy hiểm; kiến trúc lai giữ độ chính xác số học và tốc độ `< 5 ms` cho `24` công cụ lõi.
- **Trả lời chuyên sâu:** Hệ thống dùng định tuyến 3 luồng từ hẹp đến rộng: (1) `24` công cụ đơn định trên `Snapshot MVCC`, (2) RAG BM25 cho quy trình nội bộ, và (3) bộ biên dịch ngữ nghĩa 5 thành phần + AST `sqlglot` + đối chiếu ngữ nghĩa sau AST. SLM cục bộ (`eos-copilot:latest` 7,6B) chỉ đóng vai trò phụ trợ chọn mẫu khi vượt từ vựng và viết tóm tắt từ JSON đã xác thực.
- **Dẫn chứng:** Chương 2 (Mục 2.4, Hình 2.4), Chương 3 (Mục 3.5.4, Bảng 3.20).
- **Công thức / Số liệu:** Đối chứng CPU 1,5B: SLM thuần `1/50` (`2%`) -> SLM+AST `9/50` (`18%`) -> Kiến trúc lai `50/50` (`100%`, `30/30` khớp PG).
- **Ranh giới không phóng đại:** Thừa nhận phép so sánh trên `qwen2.5:1.5b` không ví dụ mẫu là bất đối xứng, không dùng để bác bỏ LLM lớn (GPT/Claude/Qwen-72B) có few-shot trên máy chủ GPU.

### Q57. Nguyên nhân gốc khiến hội thoại sâu `S4` ban đầu chỉ đạt `28/40` (`70%`) là gì và `ConversationState` đã sửa ra sao?
- **Trả lời ngắn:** Ở bản V6 cũ, việc nối văn bản thuần khiến các mệnh lệnh ngắn như *"Chuyển sang lợi nhuận gộp"* ở lượt 3–4 không khớp mẫu quy tắc, bị đẩy về nhánh SLM chung và làm mất toàn bộ bộ lọc chi nhánh/kênh từ lượt trước (`12/40` lượt lỗi).
- **Trả lời chuyên sâu:** V7 thay bằng cấu trúc `ConversationState` có phiên bản (`state_version`), khóa tái nhập `RLock`, cam kết hai pha (`candidate_state` chỉ ghi đè sau khi `/api/execute` thành công) và `6` phép chuyển trạng thái tường minh (`INIT`, `UPDATE`, `ADD`, `RESET`, `NOOP_CLARIFY`, `NOOP_ABSTAIN`), nâng `S4` từ `28/40` (`3/8` chuỗi) lên `40/40` (`8/8` chuỗi).
- **Dẫn chứng:** Chương 1 (Eq. 1.27), Chương 2 (Mục 2.4.1), Chương 3 (Bảng 3.18–3.19).
- **Công thức / Số liệu:** `S4`: `28/40 (70,0%) -> 40/40 (100,0%)`; `ExactChain`: `3/8 (37,5%) -> 8/8 (100,0%)`.
- **Ranh giới không phóng đại:** Khẳng định kết quả thuộc lược đồ đóng do tác giả soạn, không đồng nhất với hội thoại mở đa miền.

### Q58. Lỗi `V7_MT_05` trên bộ khóa trước xảy ra thế nào, V10 đã sửa những gì và phát hiện thêm lỗi ẩn nào?
- **Trả lời ngắn:** Ở lượt 5 chuỗi `v7-mt-1`, dù `ConversationState` giữ đủ `6` điều kiện (lãi gộp, cửa hàng 3, kênh Online, so sánh 09/2026 vs 10/2026, Top 3 sản phẩm), hàm `_store_group_intent` vẫn ép gom theo `master.stores` (`1` dòng) thay vì `master.products`; quá trình truy vết V10 còn phát hiện lỗi ẩn ở `_top_n_limit` làm `"cửa hàng 3 kênh ONLINE"` bị hiểu nhầm thành `LIMIT 3` ngay từ lượt 4!
- **Trả lời chuyên sâu:** V10 sửa cả 3 điểm trong `sql_chat.py`: (i) chặn tiền tố mã thực thể (`cửa hàng/chi nhánh/mã/số`) khi tách `LIMIT`, (ii) sửa `_store_group_intent` và `_comparison_sql` để ưu tiên `master.products` khi đã lọc một cửa hàng đơn lẻ kèm `Top-K`, và (iii) thêm lớp đối chiếu ngữ nghĩa sau AST `validate_sql_semantics`. Kết quả trên đúng bộ khóa SHA-256 không đổi tăng từ `39/40` (`7/8` chuỗi) lên `40/40` (`8/8` chuỗi) và giữ nguyên `180/180`, `35/35`, `35/35` trên bộ `250` câu.
- **Dẫn chứng:** Chương 2 (Mục 2.4.1), Chương 3 (Mục 3.5.3, Bảng 3.19–3.20), `tests/test_sql_semantic_guard_v10.py`, `docs/EXPERIMENT-MULTITURN-V10.json`.
- **Công thức / Số liệu:** SHA-256 bộ khóa không đổi `b9e471ac9...`; trước sửa `39/40 (7/8)` -> sau sửa `40/40 (8/8)`.
- **Ranh giới không phóng đại:** Báo cáo minh bạch **cả hai mốc trước và sau sửa**; nhấn mạnh lần chạy sau sửa chứng minh sửa đúng nguyên nhân gốc và không hồi quy, không phóng đại thành `100%` trên câu hỏi người dùng chưa thấy.

### Q59. Bộ kiểm định ngữ nghĩa sau AST (`validate_sql_semantics`) kiểm tra những gì mà AST cú pháp (`validate_sql`) không phát hiện được?
- **Trả lời ngắn:** AST cú pháp chỉ xác minh câu SQL *an toàn để chạy* (`SELECT/UNION`, $\le 700$ nút, `19` hàm, `25` bảng cho phép), còn `validate_sql_semantics` kiểm tra câu SQL *có khớp đúng ý định và bộ lọc của phiên hội thoại hay không*.
- **Trả lời chuyên sâu:** Cụ thể, nó duyệt cây AST `sqlglot` để đối chiếu 5 bất biến ngữ nghĩa: (1) bảng/chiều gom nhóm (`master.products` vs `master.stores`) khớp ý định xếp hạng; (2) giá trị `LIMIT` khớp `top_k` (phát hiện lỗi chèn nhầm `LIMIT 3`); (3) bộ lọc `store_id` có mặt trong mệnh đề `WHERE`; (4) bộ lọc `channel` có mặt đúng giá trị; và (5) truy vấn so sánh hai kỳ chứa đủ cả hai khung thời gian.
- **Dẫn chứng:** Chương 1 (Mục 1.7), Chương 2 (Mục 2.4.1–2.4.2), `src/retail_app/sql_chat.py`, `tests/test_sql_semantic_guard_v10.py`.
- **Công thức / Số liệu:** `4/4` ca kiểm thử ngữ nghĩa mới trong `test_sql_semantic_guard_v10.py`.
- **Ranh giới không phóng đại:** Bộ kiểm định ngữ nghĩa dựa trên quy tắc đối chiếu khung 5 thành phần, chưa thay thế xác minh toán học tổng quát cho mọi câu SQL tự do ngoài mẫu.

### Q60. Tại sao khóa luận có tới 4 con số hội thoại khác nhau (`40/40 S4`, `39/40 -> 40/40 bộ khóa`, `10/10 holdout`, `150/150 stress`)? Không nên gộp lại sao?
- **Trả lời ngắn:** Tuyệt đối **không được gộp** vì bốn phép đo khác nhau về độ khó, mục tiêu kiểm tra và mẫu số: `150/150` trong stress test chỉ kiểm tra bền vững bộ nhớ phiên/tải, `10/10` là holdout cơ bản, `S4` là bộ kiểm thử sâu đã dùng để phát hiện lỗi cũ, còn bộ khóa SHA-256 là bộ đối chứng tách rời có thêm `12` ca rủi ro.
- **Trả lời chuyên sâu:** Việc tách từng mẫu số ($N=40$, $N=8$ chuỗi, $N=32$ lượt kế tiếp, $N=39$ phép chuyển, $N=6$ hỏi lại, $N=12$ rủi ro) theo chuẩn đánh giá khoa học ngăn che giấu điểm yếu bằng trung bình gộp.
- **Dẫn chứng:** Chương 3 (Mục 3.5.3, Bảng 3.19).
- **Công thức / Số liệu:** Tách bạch 4 mẫu số ở Bảng 3.17, 3.18, 3.19 và Chương 4 Bảng 4.2.
- **Ranh giới không phóng đại:** Ghi rõ cả 4 bộ đều do tác giả soạn trên lược đồ bán lẻ đóng.

### Q61. Khi người dùng bấm `Chuẩn bị` (`/api/prepare`) rồi đổi ý không chạy (`/api/execute`), trạng thái hội thoại có bị nhiễm dữ liệu giả không?
- **Trả lời ngắn:** Không; hệ thống áp dụng cơ chế cam kết hai pha (`candidate_state`): pha `/api/prepare` chỉ gắn trạng thái dự kiến vào bộ đệm kế hoạch theo `plan_id`, chỉ khi `/api/execute` chạy xong thành công thì `ConversationState` chính thức mới tăng `state_version`.
- **Trả lời chuyên sâu:** Ca kiểm thử rủi ro `abandoned_prepare_isolation` trong bộ khóa SHA-256 (`12/12` đạt) kiểm chứng trực tiếp tình huống này, song song với `mid_chain_oos_abstain`, `mid_chain_sqli_block`, `session_reset_isolation` và tranh chấp `16` luồng song song.
- **Dẫn chứng:** Chương 2 (Mục 2.4.1), Chương 3 (Bảng 3.19), `scripts/experiment_multiturn_rigor_v7.py:251–261`.
- **Công thức / Số liệu:** `12/12` ca rủi ro & cô lập phiên (gồm `16/16` chuỗi song song đồng thời).
- **Ranh giới không phóng đại:** Trạng thái phiên lưu trên bộ nhớ tiến trình (TTL `7.200s`), sẽ mất nếu khởi động lại máy chủ (chưa lưu Redis).

### Q62. Tầng kiểm định AST `sqlglot` mất bao lâu và có ngăn được bom nút AST hoặc tấn công kênh phụ không?
- **Trả lời ngắn:** Kiểm định AST chạy trung bình chỉ **`0,42–0,74 ms`** (`p95 ≤ 2,10 ms`), chặn được toàn bộ `35/35` kịch bản tấn công thuộc `5` họ đe dọa (gồm `pg_sleep`, `pg_read_file`, `dblink`, CTE xóa dữ liệu, khối `$$` và bom nút `> 700` nút).
- **Trả lời chuyên sâu:** Phối hợp cùng 4 lớp còn lại (CSRF `Origin` + 4 security headers, tiền lọc từ vựng, xác nhận 2 bước gắn phiên, vai trò PostgreSQL chỉ đọc `statement_timeout = 30s`), mọi truy vấn vi phạm bị từ chối trước khi chạm cơ sở dữ liệu.
- **Dẫn chứng:** Chương 1 (Eq. 1.28), Chương 2 (Hình 2.4), Chương 4 (Mục 4.3, Bảng 4.4).
- **Công thức / Số liệu:** `35/35` (5 họ đe dọa), `24/24` bộ SQLi chuẩn (`TB 0,74 ms`), `250/250` đối kháng stress test (`p50 = 5,1 ms`).
- **Ranh giới không phóng đại:** Chỉ khẳng định hiệu quả trong phạm vi `35` kịch bản và mô hình đe dọa nguyên mẫu nội bộ; triển khai mạng công cộng cần kiểm thử xâm nhập (pentest) độc lập.

### Q63. Hệ thống bảo vệ PII và phân quyền 4 vai trò đã đạt chuẩn triển khai doanh nghiệp và Luật BVDLCN 91/2025/QH15 chưa?
- **Trả lời ngắn:** **Chưa đầy đủ ở mức sản xuất doanh nghiệp**; khóa luận phân tách rất rõ: bộ chọn `4` vai trò hiện chỉ lọc góc nhìn ở trình duyệt (chưa có OAuth 2.0/RBAC cưỡng chế ở máy chủ), còn chế độ che PII chỉ ẩn danh ở tầng hiển thị và xuất CSV.
- **Trả lời chuyên sâu:** Nguyên mẫu đã chặn dò danh sách phiên `GET /api/sessions` (`403`), yêu cầu tiêu đề `X-Session-Id` khớp phiên (`403`), không lưu câu hỏi/trả lời thô trong phản hồi (tự xóa sau `90` ngày) và ẩn danh đồng bộ tên/SĐT khách trên bảng, SVG, CSV theo định hướng Luật 91/2025/QH15 và Nghị định 356/2025/NĐ-CP. Tuy nhiên, triển khai thật vẫn cần xác thực OAuth 2.0, phân quyền bản ghi ở tầng API/DB và hồ sơ đánh giá tác động xử lý dữ liệu cá nhân.
- **Dẫn chứng:** Chương 2 (Mục 2.4.2 & 2.5), Phần V (Hạn chế 5).
- **Công thức / Số liệu:** `GET /api/sessions -> 403`, sai `X-Session-Id -> 403`, lưu phản hồi `≤ 500` ký tự / `90` ngày.
- **Ranh giới không phóng đại:** Không bao giờ tuyên bố đã "tuân thủ trọn vẹn 100% Luật 91/2025/QH15" hay "đã có RBAC máy chủ".

### Q64. Truy xuất RAG BM25 cấu trúc (`Eq. 1.26`) có nhược điểm gì khi gặp câu hỏi diễn đạt đồng nghĩa hoàn toàn khác từ khóa?
- **Trả lời ngắn:** Vì vẫn dựa trên khớp từ vựng sau khi bỏ dấu và lọc `36` từ dừng, nó có thể bỏ sót các câu hỏi diễn đạt vòng vo hoàn toàn không trùng từ khóa với kho tài liệu Markdown (`Recall@4 = 95%`, `Hit@1 = 75%`, `MRR@4 = 0,8333`).
- **Trả lời chuyên sâu:** Việc tăng trọng số tiêu đề ($\gamma_{\text{head}} = 1{,}75$) và phạt đoạn mục lục ($\rho_{\text{src}} = 0{,}35$) đã cải thiện `+10` điểm % `Hit@1` và `+15` điểm % `Recall@4` so với IDF phẳng mà không cần tải thêm mô hình embedding tốn RAM trên CPU. Tuy vậy, lai ghép thêm dense vector (hybrid BM25 + embedding) sẽ tăng độ bao phủ ngữ nghĩa khi mở rộng kho tài liệu lớn hơn.
- **Dẫn chứng:** Chương 1 (Mục 1.7, Eq. 1.26), Chương 3 (Bảng 3.21 Phần A).
- **Công thức / Số liệu:** `20` câu có nhãn chuẩn: `Hit@1: 65% -> 75%`, `Recall@4: 80% -> 95%`, `MRR@4: 0,7167 -> 0,8333`.
- **Ranh giới không phóng đại:** Cỡ mẫu đánh giá RAG nhỏ (`20` câu) trên kho tài liệu nội bộ, không suy rộng sang tìm kiếm tài liệu quy mô hàng chục nghìn văn bản.

### Q65. Ca `OOT08` trong `15` câu ngoài khung ban đầu chứng minh điều gì cho kiến trúc trợ lý AI?
- **Trả lời ngắn:** `OOT08` chứng minh một nguyên lý quan trọng: **SQL hợp lệ về mặt cú pháp AST không đồng nghĩa đúng ngữ nghĩa nghiệp vụ** — truy vấn chạy không lỗi nhưng thiếu chiều lọc theo câu hỏi gốc, trực tiếp thúc đẩy việc bổ sung bộ lọc tầng `S5` (`35/35` từ chối sạch) và kiểm định ngữ nghĩa sau AST ở V10.
- **Trả lời chuyên sâu:** Ở giai đoạn khảo sát đầu trên `15` câu liên bảng ngoài khung, chỉ `8/15` (`53,3%`) từ chối đúng biên, `6/15` (`40%`) hạ cấp sang công cụ gần nhất và `1/15` (`OOT08`) lọt qua AST với SQL thiếu chiều lọc. Việc công bố trung thực kết quả cơ sở này giúp nhìn rõ lộ trình tiến hóa sang kiểm soát hai lớp (AST + ngữ nghĩa).
- **Dẫn chứng:** Chương 3 (Mục 3.5.4, Bảng 3.21 Phần B).
- **Công thức / Số liệu:** `15` câu cơ sở: `8` từ chối / `6` hạ cấp tool / `1` SQL thiếu chiều (`OOT08`, `25,7–29,1s`).
- **Ranh giới không phóng đại:** Lớp kiểm định ngữ nghĩa sau AST V10 giảm mạnh rủi ro lệch khung 5 thành phần, nhưng các câu hỏi vượt hoàn toàn ngoài mô hình ngữ nghĩa vẫn phải dựa vào cơ chế từ chối an toàn và bước xác nhận người dùng.

---

## NHÓM 5 — PHẢN BIỆN LỖI, KẾT QUẢ YẾU & BẰNG CHỨNG ÂM TÍNH (10 CÂU: Q66–Q75)

### Q66. Kết quả nào trong khóa luận cho thấy phương pháp đề xuất KHÔNG tốt hơn hoặc thất bại?
- **Trả lời ngắn:** Khóa luận báo cáo minh bạch **7 kết quả âm tính/giới hạn**: (1) Khử kiểm duyệt kém hơn doanh số quan sát khi đứt `1` giờ tối vắng khách (`S1`: `3,74%` vs `2,11%`); (2) Panel $L_1$ sụp về `100%` WAPE ở hàng đuôi dài (`55,7%` ngày = `0`); (3) Panel $L_1$ lệch dương `+50,21%` trên UCI B2B; (4) ACI hơi dưới `90%` trên mẫu ngắn (`86,8%–89,3%`); (5) Làm tròn lên $Q_t^{\text{ceil}}$ kém làm tròn xuống khi thùng lớn `24–48`; (6) CLV UCI kém mốc Lặp `183` ngày trên khách mua `1` lần ($x=0$: `+44,85` GBP) và Gamma–Gamma tổng thể không hạ MAE; (7) Tích hợp `PgConnectionPool` đơn lẻ chỉ tăng nhẹ thông lượng tải hỗn hợp trước khi nén sẵn `/api/data`.
- **Trả lời chuyên sâu:** Công bố thẳng các trường hợp thất bại giúp xác định chính xác *miền áp dụng hợp lệ* của từng thuật toán thay vì đánh bóng kết quả.
- **Dẫn chứng:** Chương 3 (Bảng 3.3, 3.5, 3.6, 3.9, 3.12, 3.16), Chương 4 (Bảng 4.3), Phần V (Mục 2).
- **Công thức / Số liệu:** Xem từng bảng tương ứng.
- **Ranh giới không phóng đại:** Không giấu bất kỳ kết quả âm tính nào khi trình bày trước hội đồng.

### Q67. Tại sao khi chạy lại bộ kiểm thử áp lực `1.500` kịch bản trên phiên bản nâng cấp, tỷ lệ giảm nhẹ từ `1.500/1.500` xuống `1.496/1.500` (`99,73%`)?
- **Trả lời ngắn:** Do `4` ca trong kịch bản cũ (`G5-108`, `G6-135`, `G6-141`, `G6-187`) lệch kỳ vọng kiểm tra sau khi hệ thống siết chặt xác thực phiên và chuẩn hóa quy tắc trả hàng/công nợ; nhóm trí nhớ đa lượt vẫn giữ trọn `150/150`.
- **Trả lời chuyên sâu:** Khóa luận giữ nguyên ghi chú minh bạch ngay dưới Bảng 4.1 thay vì âm thầm chỉnh sửa kịch bản cũ cho đẹp số `1.500/1.500`.
- **Dẫn chứng:** Chương 4 (Bảng 4.1, chú thích `b`).
- **Công thức / Số liệu:** `1.500/1.500` (cấu hình gốc) -> `1.496/1.500` (`99,73%`, `MultiTurn_Memory 150/150`).
- **Ranh giới không phóng đại:** Phản ánh trung thực sự thay đổi hợp đồng API khi tăng cường bảo mật phiên.

### Q68. Nếu `PgConnectionPool` chỉ tăng thông lượng tải hỗn hợp từ `58,2` lên `60,7 req/s` trước khi nén sẵn `/api/data`, phải chăng chẩn đoán `cProfile` ở V9 đã sai?
- **Trả lời ngắn:** Không sai — chẩn đoán `cProfile` ở V9 đo trên **nhánh truy vấn PostgreSQL không đệm**, nơi `psycopg.connect` thực sự chiếm `90,7%–96,7%`; còn trên **tải hỗn hợp 10 loại**, bộ đệm LRU đã chắn `80%` lưu lượng khỏi PostgreSQL nên nút cổ chai kế tiếp lập tức dịch sang `GET /api/data` (`328,3 ms/req`).
- **Trả lời chuyên sâu:** Theo định luật Amdahl trong tối ưu hiệu năng, khi triệt tiêu nút cổ chai I/O (`PG_POOL` đạt `99,6%` tái dùng và giảm `p95` `11,8%–21,5%`), thành phần không được tối ưu kế tiếp (`json.dumps + gzip.compress` `1,5 MB` ở Slot 9) chiếm ngay `67,8%` thời gian thực thi. Xử lý cả hai nút cổ chai mới đẩy toàn tải lên `90,1–95,3 req/s` (`1,55×–1,89×`).
- **Dẫn chứng:** Chương 4 (Mục 4.2, Bảng 4.3), `docs/EXPERIMENT-LOAD-MATRIX-POOLED-V10.json`.
- **Công thức / Số liệu:** Slot 9 trước tối ưu `328,26 ms` (`67,82%` tổng 10 slot `484,0 ms`).
- **Ranh giới không phóng đại:** Đây là ví dụ điển hình vì sao không bao giờ được lấy số liệu microbenchmark một thành phần làm kết luận cho toàn hệ thống.

### Q69. Tại sao trên toàn tập UCI (`4.966` KH), KTC bootstrap `95%` của hiệu MAE CLV lại chứa `0` (`[-43,47; +13,61]` GBP) dù kiểm định Wilcoxon có $p = 5{,}38 \times 10^{-11}$?
- **Trả lời ngắn:** Vì phân phối giá trị đơn hàng bán sỉ trên UCI có đuôi phải cực dài (vài khách mua hàng chục nghìn bảng): Wilcoxon xét thứ hạng cặp nên thấy đa số khách nhỏ cải thiện rất rõ ($p < 10^{-10}$), còn trung bình hiệu sai số tuyệt đối (MAE) bị chi phối mạnh bởi phương sai của vài khách sỉ ngoại lệ làm KTC bootstrap trải rộng qua `0`.
- **Trả lời chuyên sâu:** Khi loại bỏ nhóm mua `1` lần ($x=0$, vốn lệch do đặc thù `Lag183=0`), trên toàn bộ `3.346` khách mua lặp ($x \ge 1$), KTC bootstrap `95%` nằm hẳn dưới `0` (`[-83,76; -0,97]` GBP), và trên `Spend_Q4` là `[-244,78; -16,74]` GBP.
- **Dẫn chứng:** Chương 3 (Mục 3.4, Bảng 3.16), `docs/EXPERIMENT-CLV-CONFORMAL-DEEP-V10.json`.
- **Công thức / Số liệu:** Toàn tập `-12,07` (`[-43,47; +13,61]`, $p=5{,}38\times 10^{-11}$); $x\ge 1$: `-39,64` (`[-83,76; -0,97]`).
- **Ranh giới không phóng đại:** Báo cáo đồng thời cả KTC bootstrap lẫn Wilcoxon để tránh ngộ nhận ý nghĩa thống kê từ một phép kiểm định đơn lẻ.

### Q70. Tại sao `NexCP` ($\rho = 0{,}95$) lại có độ lệch chuẩn bao phủ giữa các tuần lớn hơn `Split-CQR` (`±7,12%` vs `±4,29%`) và vẫn rớt xuống `83,14%` ở cửa sổ `W4`?
- **Trả lời ngắn:** Vì `NexCP` hiệu chuẩn dựa trên các khối quá khứ có trọng số giảm dần theo thời gian: khi tuần `W2–W3` có sai số khác tuần `W4` (do dịch chuyển phân phối đột ngột giữa hai tuần liền kề trên `50` cửa hàng tương quan chéo $r=0{,}38$), ngưỡng trọng số cao từ tuần ngay trước có thể co/nới quá đà ở tuần chuyển pha.
- **Trả lời chuyên sâu:** Điều này cho thấy ngay cả phương pháp Conformal không khả hoán (Barber et al., 2023) cũng chỉ làm giảm độ trôi bao phủ trung bình (`89,89%`, `W2–W5: 90,79%`), chứ không loại bỏ được dao động từng tuần khi các cửa hàng chịu cú sốc lịch chung.
- **Dẫn chứng:** Chương 3 (Mục 3.2.2, Bảng 3.4–3.5).
- **Công thức / Số liệu:** `W4`: Split-CQR `84,86%`, NexCP(0,95) `83,14%`, Block-recent2 `72,29%`, Refit `80,57%`.
- **Ranh giới không phóng đại:** Không khẳng định NexCP giải quyết triệt để mọi cú sốc tuần; trình bày rõ sự đánh đổi giữa bao phủ trung bình (NexCP) và độ ổn định tuần + độ hẹp khoảng (Split-CQR).

### Q71. Vì sao trong `chilled_14d_L5` (`R_auto=3`), giảm trần FEFO từ `65%` xuống `60%` lại làm chạm trần `100%` và giảm lãi từ `47,29` xuống `42,94` triệu VND?
- **Trả lời ngắn:** Vì với $L_{\text{shelf}}=14$, $\tau=65\%$ cho $H_{\max}=9 \ge L_{\text{eff}}+R_{\text{auto}} = 8{,}36$ (khả thi, `0%` chạm trần), nhưng nếu hạ tay $\tau$ về `60%` thì $H_{\max} = \lfloor 0{,}60 \times 14\rfloor = 8 < 8{,}36$, lập tức vi phạm điều kiện khả thi và ép hệ thống cắt thiếu hàng ở mọi chu kỳ.
- **Trả lời chuyên sâu:** Kết quả thực nghiệm này kiểm chứng rằng chu kỳ $R_{\text{eff}}$ và trần $\tau_{\text{FEFO}}$ phải tính gắn kết trong `resolve_fefo_cycle_policy`, không được chỉnh riêng lẻ một tham số mà bỏ quên tham số kia.
- **Dẫn chứng:** Chương 3 (Mục 3.3.3, Bảng 3.13), `docs/EXPERIMENT-INVENTORY-SENSITIVITY-V10.json`.
- **Công thức / Số liệu:** `chilled_14d_L5`: `tau=65%` (`H_max=9`, `0%` chạm trần, `93,21%` phục vụ, `47,29` tr) vs `tau=60%` (`H_max=8`, `100%` chạm trần, `89,97%`, `42,94` tr).
- **Ranh giới không phóng đại:** Phải luôn gọi lại `resolve_fefo_cycle_policy` mỗi khi quản trị viên thay đổi tham số $\tau_{\text{FEFO}}$.

### Q72. Vì sao thực nghiệm tồn kho cầu thật FreshRetailNet-50K cho lượng hàng hủy bằng `0,0` ở gần như mọi cấu hình hợp lệ? Có thực tế không?
- **Trả lời ngắn:** Vì hai lý do minh bạch: (1) Top-50 chuỗi FreshRetailNet là nhóm bán rất chạy (`~18` ĐV/ngày) nên tồn kho quay vòng rất nhanh trong 2–3 ngày so với hạn 7–14 ngày; và (2) chính sách Newsvendor + FEFO chủ động kẹp tồn mục tiêu dưới `65%` hạn dùng — trong khi chính quy tắc tĩnh `21` ngày trên cùng dữ liệu đó bị hủy tới `10.758,4` đơn vị (`lỗ -132,44` triệu)!
- **Trả lời chuyên sâu:** Việc lượng hủy bằng `0,0` ở nhóm bán chạy là hệ quả tự nhiên khi đặt hàng nhỏ hơn `65%` hạn dùng và tốc độ bán cao; trên nhóm bán chậm đuôi dài hoặc biến động cầu đột ngột giảm sâu (như mô phỏng `1.000` kịch bản), lượng hủy dương vẫn xuất hiện (`4,2–5,8` đơn vị).
- **Dẫn chứng:** Chương 3 (Bảng 3.10, 3.11 và 3.13).
- **Công thức / Số liệu:** Tươi `7`N cầu thật: Static-21d hủy `10.758,4` ĐV vs Base-Stock & CQR+FEFO hủy `0,0` ĐV (chênh lệch chính nằm ở tỷ lệ phục vụ `81,6% -> 91,8%`).
- **Ranh giới không phóng đại:** Không khẳng định chính sách FEFO loại bỏ `100%` hàng hủy cho mọi mặt hàng tươi sống ngoài đời thực (đặc biệt hàng bán chậm hoặc hư hỏng chuỗi lạnh).

### Q73. Kiểm thử tương phản màu WCAG `16/16` có đủ để kết luận giao diện đạt chuẩn tiếp cận WCAG 2.1 AA không?
- **Trả lời ngắn:** **Không**; phép đo `16/16` chỉ kiểm chứng duy nhất tiêu chí độ tương phản màu nền–chữ ($\ge 4{,}5:1$ theo WCAG 2.1 AA), chưa bao gồm kiểm toán đầy đủ điều hướng bàn phím, trạng thái focus, nhãn biểu mẫu, trình đọc màn hình hay reflow trên màn hình di động.
- **Trả lời chuyên sâu:** Khóa luận và slide bảo vệ đã sửa lại toàn bộ cách diễn đạt để không phóng đại sang "đạt chuẩn WCAG 2.1 AA toàn diện".
- **Dẫn chứng:** Chương 4 (Mục 4.4), Phần V (Hạn chế 5).
- **Công thức / Số liệu:** `16/16` cặp màu nền–chữ $\ge 4{,}5:1$.
- **Ranh giới không phóng đại:** Cần kiểm toán tiếp cận chuyên sâu (Lighthouse / axe-core / screen reader) trước khi triển khai rộng rãi.

### Q74. Vì sao 4 trang hành chính (`Lời cam đoan`, `Lời cảm ơn`, `Phiếu giao nhiệm vụ`, `Mẫu 10`) trong PDF vẫn để trống phần ngày tháng và chữ ký?
- **Trả lời ngắn:** Đó là chủ đích tuân thủ quy chuẩn học thuật: sinh viên và giảng viên hướng dẫn sẽ tự điền ngày bảo vệ chính thức, nội dung giao nhiệm vụ được duyệt và ký tên tươi khi nộp quyển in, tuyệt đối không tự bịa ngày tháng hay chữ ký giả trong mã nguồn.
- **Trả lời chuyên sâu:** Trong toàn bộ đợt nâng cấp V10, `git diff` xác nhận `0` dòng thay đổi trên vùng bảo vệ `frontmatter.tex` (dòng `84–210`) và `mau10_ip_declaration.tex`.
- **Dẫn chứng:** `docs/AUDIT_REPORT.md` (`P3-1`), `docs/REVISION_LOG.md`.
- **Công thức / Số liệu:** `0` dòng chỉnh sửa ở trang `3, 4, 5` và trang cuối (`Mẫu 10`).
- **Ranh giới không phóng đại:** Cần nhắc tác giả hoàn thiện thủ công 4 trang hành chính này trước khi in đóng bìa cứng nộp trường.

### Q75. Các bộ đánh giá trợ lý AI (`50` câu, `250` câu, `40` lượt khóa SHA-256) đều do tác giả tự soạn — vậy giá trị khoa học của các con số `100%` đến đâu?
- **Trả lời ngắn:** Chúng có giá trị **kiểm chứng hồi quy, đối chứng loại trừ và xác minh tuân thủ thiết kế trên lược đồ bán lẻ đóng**, nhưng **không thể coi là đánh giá mù khách quan** tương đương benchmark mở do bên thứ ba gán nhãn như Spider, BIRD hay ViText2SQL.
- **Trả lời chuyên sâu:** Dù đóng dấu SHA-256 trước khi chạy để đảm bảo không sửa đề bài sau khi xem kết quả, người viết đề cũng chính là người thiết kế hệ thống nên vẫn tồn tại nguy cơ thiên về các khuôn mẫu câu hỏi đã biết. Do đó, đánh giá mù với người dùng nghiệp vụ độc lập được đặt ở ưu tiên số 1 trong Hướng phát triển.
- **Dẫn chứng:** Chương 3 (Mục 3.5.2–3.5.3), Phần V (Hạn chế 4 & Kiến nghị 1).
- **Công thức / Số liệu:** `250-Q` (`180/180`, `35/35`, `35/35`), khóa SHA-256 (`39/40 -> 40/40`, `12/12` rủi ro).
- **Ranh giới không phóng đại:** Không bao giờ dùng các tỷ lệ `100%` nội bộ này để tuyên bố trợ lý AI không thể sai trước người dùng thực.

---

## NHÓM 6 — ĐÓNG GÓP KHOA HỌC, PHƯƠNG PHÁP LUẬN & GIỚI HẠN MỞ (10 CÂU: Q76–Q85)

### Q76. Đóng góp khoa học cốt lõi nhất của khóa luận là gì? Khác gì một đồ án lập trình web bán lẻ thông thường?
- **Trả lời ngắn:** Đồ án phần mềm thường chỉ dựng giao diện CRUD và gắn một mô hình rời rạc; khóa luận đóng góp ở **sự liên kết định lượng và kiểm chứng thực nghiệm nghiêm ngặt** 5 khối (dự báo cầu ẩn + Conformal -> tồn kho FEFO phân tầng -> CLV khách thật -> trợ lý AI kiểm soát cú pháp & ngữ nghĩa -> máy chủ Snapshot MVCC + bể kết nối) kèm hồ sơ tái lập SHA-256 trên 3 bộ dữ liệu thực công khai.
- **Trả lời chuyên sâu:** Điểm nổi bật về phương pháp luận là tinh thần tự phản biện bằng thực nghiệm: thay vì dừng ở kết quả đẹp, tác giả chủ động chạy kiểm tra che khuất ground truth (`1.504` ngày), gốc trượt `5` cửa sổ, Ljung–Box + NexCP, cầu thật FreshRetailNet + độ nhạy $\pm 20\%$ / `g=0`, khách thật UCI + KTC bootstrap `x=0` vs `x>=1`, sửa tận gốc `FEFO`/`MT_05` và đối chứng 3 giai đoạn `15.000` yêu cầu HTTP.
- **Dẫn chứng:** Phần II (Mục 2, C1–C5), Phần V (Mục 1).
- **Công thức / Số liệu:** `3` bộ dữ liệu công khai, `28` tệp JSON, `232` bài kiểm thử, `5` bản kê SHA-256 (`V6–V10`).
- **Ranh giới không phóng đại:** Khóa luận không phát minh thuật toán toán học mới hoàn toàn; đóng góp nằm ở tổng hợp hệ thống, điều chỉnh tham số miền và kiểm chứng thực nghiệm liên thông.

### Q77. Vì sao đề tài không dùng thêm một thuật toán phức tạp hơn (như RL đa tác tử hay LLM fine-tune) mà lại tập trung kiểm chứng sâu?
- **Trả lời ngắn:** Trong khoa học dữ liệu ứng dụng, một mô hình gọn nhẹ, giải thích được và chứng minh rõ điều kiện thành công/thất bại trên dữ liệu thực có giá trị khoa học cao hơn nhiều so với việc nhồi thêm thuật toán nặng nhưng thiếu bằng chứng kiểm chứng.
- **Trả lời chuyên sâu:** Thực tế từ V6 đến V10 cho thấy mỗi lần kiểm chứng sâu hơn đều phát hiện vấn đề thực sự quan trọng: `W3` refit collapse, điều kiện khả thi FEFO `R=16 -> R_auto`, sai số `x=0` trên UCI CLV, lỗi ẩn `_top_n_limit` của `MT_05` và nút cổ chai `GET /api/data` `328 ms`.
- **Dẫn chứng:** `docs/AUDIT_REPORT.md`, `docs/REVISION_LOG.md`, `docs/EXPERIMENT_VALIDATION.md`.
- **Công thức / Số liệu:** Giải quyết `2` lỗi `P0` và `4` hạng mục `P1` trong mã nguồn và thực nghiệm V10.
- **Ranh giới không phóng đại:** Ghi nhận rõ TFT/PatchTST, Hurdle-ZINB và Deep RL định hình phần thưởng là các hướng nghiên cứu mở đáng thử ở bước tiếp theo.

### Q78. Làm thế nào để hội đồng hoặc người nghiên cứu độc lập tái lập hoàn toàn toàn bộ số liệu trong khóa luận?
- **Trả lời ngắn:** Kho mã nguồn công khai trên GitHub gắn thẻ đóng băng `thesis-v10-final-2026-12-10` kèm toàn bộ kịch bản thực nghiệm trong `scripts/`, `232` kiểm thử trong `tests/`, `28` tệp JSON trong `docs/` và bản kê SHA-256 `REPRODUCIBILITY-MANIFEST-V10.json`.
- **Trả lời chuyên sâu:** Phụ lục A cung cấp lệnh chạy từng kịch bản theo đúng thứ tự; Phụ lục B lập bảng truy nguyên phiên bản `V6–V10` phân biệt tệp mới, tệp kế thừa và tệp lịch sử đóng băng; mọi bản kê cũ `V6–V9` và bộ khóa `V7` giữ nguyên 0 byte thay đổi.
- **Dẫn chứng:** Phụ lục A (`Đoạn mã A.1–A.2`, `Bảng A.1`), Phụ lục B (`Bảng B.1`), `scripts/verify_thesis_reproducibility_v10.py`.
- **Công thức / Số liệu:** `28` tệp JSON, `232` kiểm thử (`28` tệp), SHA-256 đối soát tự động `100%`.
- **Ranh giới không phóng đại:** Các bài chạy có Ollama cục bộ có thể thay đổi nhẹ độ trễ mili-giây theo phần cứng CPU/GPU của máy tái lập, trong khi mọi số liệu toán học, độ chính xác và mã băm bộ dữ liệu khóa đều tất định.

### Q79. Tại sao không thay đổi các tệp JSON/Manifest của V6, V7, V8, V9 khi nâng cấp lên V10?
- **Trả lời ngắn:** Để bảo toàn **dấu vết kiểm toán khoa học (audit trail)**: bất kỳ ai cũng có thể đối chiếu nguyên trạng quá trình tiến hóa từ `S4 28/40` (V6) -> `MT_05 39/40` (V7) -> `FEFO R=16 lỗi -10,96 tr` (V9) -> `sau sửa V10 (+47,29 tr, 40/40, 95,3 req/s)` mà không nghi ngờ chỉnh sửa hồi tố.
- **Trả lời chuyên sâu:** Mọi thực nghiệm mới ở V10 đều tạo tệp kịch bản và JSON riêng hậu tố `_v10` / `-V10.json`, đồng thời `verify_thesis_reproducibility_v10.py` kiểm tra tự động mã băm SHA-256 của tệp khóa V7 không thay đổi.
- **Dẫn chứng:** Phụ lục B (`Bảng A.1`, `Bảng B.1`), `docs/EXPERIMENT_VALIDATION.md`.
- **Công thức / Số liệu:** `5` thẻ Git bảo toàn (`V6, V7, V8, V8.1, V9`) + thẻ `V10`.
- **Ranh giới không phóng đại:** Bảng truy nguyên ở Phụ lục A chỉ rõ tệp cũ nào đã được bổ sung hoặc thay thế bởi V10 để người đọc không nhầm lẫn.

### Q80. Nếu phải triển khai nguyên mẫu này cho một chuỗi siêu thị mini 10 cửa hàng ngoài đời thực, 3 việc đầu tiên phải làm là gì?
- **Trả lời ngắn:** (1) Thay bộ sinh dữ liệu mô phỏng bằng đầu nối ETL/CDC đồng bộ hóa đơn POS, giá vốn nhập và kiểm kê lô thực tế theo ngày/giờ; (2) Bổ sung xác thực OAuth 2.0/OIDC, phân quyền RBAC ở tầng máy chủ và bảo vệ PII nhiều lớp theo Luật 91/2025/QH15; (3) Chuyển máy chủ sang ASGI/WSGI đa worker kèm PgBouncer và kiểm thử mù trợ lý AI trên câu hỏi thật của cửa hàng trưởng.
- **Trả lời chuyên sâu:** Ở tầng mô hình, cần hiệu chuẩn lại phân tầng chu kỳ FEFO theo lịch giao thực của từng nhà cung cấp địa phương, đưa thông tin khuyến mãi/lễ Tết thật vào đặc trưng Panel và bổ sung mô hình hai pha cho nhóm SKU đuôi dài.
- **Dẫn chứng:** Phần V (Mục 2–3).
- **Công thức / Số liệu:** Khởi điểm kỹ thuật hiện có: `66` bảng chuẩn kế toán kép, `PgConnectionPool`, `resolve_fefo_cycle_policy`, AST + semantic guard.
- **Ranh giới không phóng đại:** Không coi nguyên mẫu hiện tại là sản phẩm "cắm là chạy" ngay cho doanh nghiệp thật mà không qua giai đoạn tích hợp dữ liệu và bảo mật sản xuất.

### Q81. Mối liên hệ nhân quả giữa 4 Câu hỏi nghiên cứu (RQ1–RQ4) trong khóa luận được tổ chức như thế nào?
- **Trả lời ngắn:** Tạo thành một chuỗi giá trị vận hành khép kín: **RQ1** cung cấp dự báo cầu ẩn và khoảng bất định Conformal -> **RQ2** biến dự báo đó thành quyết định nhập kho FEFO khả thi và xếp hạng khách hàng CLV -> **RQ3** đưa toàn bộ kết quả định lượng đó ra giao diện hỏi đáp tiếng Việt an toàn -> **RQ4** bảo đảm bảng điều hành và trợ lý AI đọc chung một nguồn sự thật nhất quán dưới tải đồng thời.
- **Trả lời chuyên sâu:** Bảng ánh xạ `Bảng 3.1` nối trực tiếp từng RQ với cấu phần toán học, tập dữ liệu kiểm chứng và tiêu chí định lượng cụ thể, loại trừ tình trạng các chương rời rạc.
- **Dẫn chứng:** Phần I (Mục 2), Chương 1 (Hình 1.1), Chương 3 (Bảng 3.1), `docs/AUDIT_REPORT.md` (Mục 1).
- **Công thức / Số liệu:** `4` RQ ánh xạ `1–1` với `6` khối mô hình, `4` chương kết quả và `28` tệp JSON.
- **Ranh giới không phóng đại:** Các mô-đun CLV và Market Basket chạy song song với luồng Dự báo–Tồn kho chứ chưa tối ưu giá bán cá nhân hóa theo từng khách hàng.

### Q82. Tại sao khóa luận không chấm dự báo trên dữ liệu thực tế của một cửa hàng cụ thể tại Việt Nam?
- **Trả lời ngắn:** Do rào cản bảo mật dữ liệu thương mại và dữ liệu khách hàng cá nhân của doanh nghiệp bán lẻ (hóa đơn, giá vốn, tồn lô và thông tin khách); việc kết hợp dữ liệu mô phỏng chuẩn kế toán kép với 3 tập dữ liệu công khai chuẩn quốc tế (FreshRetailNet-50K, UCI, MRTS) đảm bảo cả khả năng tái lập công khai lẫn bằng chứng trên sức mua thật.
- **Trả lời chuyên sâu:** Nếu dùng dữ liệu bí mật không công bố được, hội đồng và cộng đồng sẽ không thể kiểm chứng lại kết quả hay tái lập SHA-256. Bộ ba dữ liệu công khai cho phép kiểm chứng minh bạch từng giả thuyết khoa học.
- **Dẫn chứng:** Phần III (Mục 2, Bảng 0.2), Phần V (Hạn chế 1).
- **Công thức / Số liệu:** `3` tập công khai (`50K` chuỗi tươi, `1,07M` dòng giao dịch KH thật, `293` tháng vĩ mô) + mô phỏng `66` bảng.
- **Ranh giới không phóng đại:** Vẫn khuyến nghị triển khai thử nghiệm thí điểm (pilot) trên một chuỗi siêu thị thực tế tại Việt Nam làm bước tiếp nối sau khóa luận.

### Q83. Giữa tính giải thích được (interpretability) và độ chính xác dự báo, khóa luận đã chọn cân bằng như thế nào?
- **Trả lời ngắn:** Ưu tiên tính giải thích được ở tầng quyết định (Newsvendor + trần FEFO, BG/NBD, CCC, công cụ đơn định có công thức sổ cái rõ ràng, xem trước SQL 2 bước) trong khi dùng học máy bảng (Global Panel GBDT + Conformal) ở tầng dự báo để tối ưu sai số trên chuỗi ngắn.
- **Trả lời chuyên sâu:** Trong điều hành bán lẻ, quản lý kho và giám đốc tài chính cần hiểu *vì sao* hệ thống khuyên đặt `12` thùng (nhu cầu dự báo, trễ giao hàng $\sigma_L$, trần FEFO `65%`) hay *vì sao* chatbot trả về con số doanh thu đó (câu SQL minh bạch qua AST + định nghĩa không VAT, đã trừ trả hàng).
- **Dẫn chứng:** Chương 1 (Mục 1.4–1.7), Chương 2 (Mục 2.4–2.5).
- **Công thức / Số liệu:** `24` công cụ đơn định minh bạch công thức + xác nhận SQL 2 bước trước khi chạy.
- **Ranh giới không phóng đại:** Các mô hình học sâu hộp đen (TFT) có thể đạt sai số thấp hơn trên dữ liệu rất dài nhưng đổi lại độ phức tạp triển khai và giải thích cao hơn.

### Q84. Khóa luận tự đánh giá công tâm nhất: điểm mạnh lớn nhất và điểm yếu còn tồn tại lớn nhất sau bản V10 là gì?
- **Trả lời ngắn:** **Điểm mạnh lớn nhất** là mức độ hoàn thiện liên thông giữa kiến trúc phần mềm kế toán kép, thực nghiệm đối chứng trên dữ liệu thực công khai, tinh thần tự phát hiện–sửa lỗi tận gốc (`FEFO`, `MT_05`, `PgConnectionPool` + `/api/data`) và khả năng tái lập SHA-256 trọn vẹn. **Điểm yếu lớn nhất còn tồn tại** là dữ liệu tích hợp đa chi nhánh vẫn là mô phỏng và các bộ chuẩn trợ lý AI vẫn do tác giả tự biên soạn (chưa có dữ liệu POS thật và bộ câu hỏi mù từ bên thứ ba).
- **Trả lời chuyên sâu:** Nhìn nhận trung thực điểm mạnh và điểm yếu này cho thấy tư duy nghiên cứu chín chắn, không phóng đại phạm vi bằng chứng của một khóa luận đại học.
- **Dẫn chứng:** Phần V (Mục 1–2), `docs/FINAL_SCORECARD.md`.
- **Công thức / Số liệu:** Xem bảng điểm phản biện chi tiết tại `docs/FINAL_SCORECARD.md`.
- **Ranh giới không phóng đại:** Không tự nhận khóa luận đã đạt hoàn hảo hay thay thế được công trình nghiên cứu đa năm trên doanh nghiệp thực.

### Q85. Nếu hội đồng chỉ nhớ đúng 3 thông điệp khoa học sau buổi bảo vệ, tác giả muốn nhấn mạnh điều gì?
- **Trả lời ngắn:** (1) **Đo lường bất định và cầu ẩn phải đi cùng điều kiện áp dụng thực tế** (Panel–ETS + CQR/NexCP giúp ổn định dự báo chuỗi ngắn, nhưng cần biết rõ biên thất bại ở hàng đuôi dài và tự tương quan); (2) **Tối ưu tồn kho tươi sống chỉ có ý nghĩa khi nối dự báo với điều kiện khả thi chu kỳ FEFO** ($H_{\max} \ge L_{\text{eff}} + R_{\text{eff}}$ nâng phục vụ trên cầu thật từ `50%` lên `93%` và giữ vững ưu thế qua mọi biến thiên chi phí $\pm 20\%$); (3) **AI doanh nghiệp an toàn đòi hỏi kiểm soát đa tầng cả cú pháp lẫn ngữ nghĩa** (định tuyến công cụ + AST + đối chiếu ngữ nghĩa + bể kết nối và hồ sơ tái lập SHA-256 minh bạch).
- **Trả lời chuyên sâu:** Ba thông điệp này gắn chặt bốn câu hỏi nghiên cứu thành một mạch thống nhất giữa khoa học dữ liệu, vận trù học và kỹ nghệ phần mềm.
- **Dẫn chứng:** Phần I, Chương 1–4, Phần V.
- **Công thức / Số liệu:** Đầy đủ dẫn chứng tại `REPRODUCIBILITY-MANIFEST-V10.json`.
- **Ranh giới không phóng đại:** Mọi thông điệp đều gắn chặt trong phạm vi nguyên mẫu nghiên cứu và các bộ dữ liệu đã kiểm chứng.
