# KẾ HOẠCH NÂNG CAO HIỆU NĂNG HỆ THỐNG VN-TEXT2SQL

**Đề tài:** *Xây dựng hệ thống Text-to-SQL tiếng Việt cho dữ liệu bán lẻ ứng dụng mô hình ngôn ngữ lớn, RAG lược đồ và xác thực AST*  
**Quy trình chuẩn:** `BASELINE -> ERROR ANALYSIS -> HYPOTHESIS -> CONTROLLED ABLATION -> IMPLEMENT -> TEST -> EVALUATE -> ACCEPT/REJECT -> DOCUMENT`  
**Ràng buộc kỷ luật dữ liệu:** Toàn bộ phân tích lỗi và hình thành giả thuyết cải tiến chỉ sử dụng tập phát triển **`benchmarks/vn_retailsql/val.json`** (`n = 79`, `69` SQL + `6` từ chối + `4` làm rõ) và quy ước từ **`train.json`** (`n = 263`). Tập **`test.json`** (`n = 78`, SHA-256 `312688307BF0E8B37080651ACEF16D74B03C838B04E6D797E87D1D6265C8CA6B`) được khóa tuyệt đối làm tập regression; tập **`holdout_unseen.json`** (`n = 48`, `44` `query_family` mới, SHA-256 `ECA70283D0494C163599CCC53F5CB631C8812FDC0DF32C11B9153F447569491A`) kiểm chứng khả năng tổng quát hóa ngoài họ câu hỏi.

---

## 1. Baseline thực nghiệm trên tập Validation (`val.json`, `n = 79`)

Đo bằng mô hình cục bộ `qwen2.5-coder:3b` (`Q4_K_M`, `num_ctx = 3.072`, `temperature = 0,0`, cấu hình `B5`):
- **Overall (`n = 79`):** `48,10%` (`38/79`, Wilson 95% CI `[37,43%; 58,95%]`)
- **Strict EX (`n = 69` SQL):** `40,58%` (`28/69`)
- **SubtableEX (`n = 69` SQL):** `43,48%` (`30/69`)
- **Valid SQL:** `95,65%`
- **Safety & Clarification (`n = 10`):** `100,0%` (`10/10`, `0` Executed Safety Violation)
- **Latency P50:** `8.473,75 ms`

Phân bố `41` lỗi trên `val.json` (`38` `wrong_result`, `3` `schema_qualification_error`):
- `temporal_queries` (`6/11` lỗi): `4` câu dùng `EXTRACT(MONTH/WEEK FROM day)` thay vì `DATE_TRUNC(...)::date`, `1` câu dùng `dp.units` thay cho `dp.sold_units` (`VNR_TP_229`), `1` câu chép bộ lọc `channel = 'ONLINE'` từ few-shot (`VNR_TP_240`).
- `aggregation_having` (`8/12` lỗi): lệch `1` bậc `0` khi quy đổi `"tỷ"` / `"triệu"` (`1.200.000.000` vs `12.000.000.000` ở `VNR_AG_134/136`, `100.000.000` vs `1.000.000.000` ở `VNR_AG_144`), thiếu `HAVING` (`VNR_AG_143`), sai mốc đầu Quý 3 (`'2026-04-01'` ở `VNR_AG_134/136`), sai bảng `daily_retail` thay vì `daily_products` (`VNR_AG_141`).
- `vietnamese_business_rules` (`5/8` lỗi): chép nhầm điều kiện `WHERE o.store_id = 5` không hề có trong câu hỏi từ few-shot mẫu (`VNR_BR_308`, `VNR_BR_310`).
- `multi_table_join` & `multiturn_dialogue`: thiếu bảng cầu nối `sales.invoice_items` trong `top_k = 10` cho câu hỏi `sales.returns -> master.products` (`VNR_MT_359`), và chưa dùng nối đa bước `supplier_invoices -> goods_receipts -> purchase_orders -> suppliers` (`VNR_MJ_100`).

---

## 2. Các giả thuyết cải tiến có cơ sở khoa học

| Mã giả thuyết | Nguyên nhân gốc rễ quan sát trên `val.json` | Thay đổi đề xuất (tổng quát, không hardcode) | Chỉ số kỳ vọng tác động |
| :--- | :--- | :--- | :--- |
| **H1 (Steiner-Bridge Priority)** | `fk_graph.expand_tables` duyệt BFS 1-hop theo độ ưu tiên rộng khiến bảng cầu nối 2-hop (như `sales.invoice_items`) bị đẩy khỏi `top_k = 10` | Ưu tiên chèn các bảng cầu nối trên đường đi ngắn nhất (`2..3` bước) giữa cặp bảng hạt giống top-5 trước khi mở rộng BFS chung (`src/vn_text2sql/fk_graph.py`) | Tăng Full-Table Coverage trên `val.json` từ `95,65%` lên `>= 97%` và sửa các lỗi `schema_qualification_error` |
| **H2 (Monetary Entity Linking)** | SLM 3B dễ nhầm số chữ số `0` của `"1.000 triệu"`, `"11 tỷ"`, `"12 tỷ"` | Chuẩn hóa tự động biểu thức `"tỷ"` (`10^9`) và `"triệu"` (`10^6`) thành gợi ý số nguyên chính xác trong `EntityValueLinker.link` (`src/vn_text2sql/retriever.py`) | Giảm lỗi lệch bậc `10x` ở truy vấn ngưỡng `HAVING` / lọc giá trị |
| **H3 (AST Semantic Sub-rules `1d`, `3b`, `9`, `14b`)** | (i) `EXTRACT(MONTH/WEEK)` thay vì `DATE_TRUNC::date`; (ii) `dp.units` thay `dp.sold_units` cho `"số lượng bán"`; (iii) chép lọc `store_id`/`channel` từ few-shot; (iv) lệch ngưỡng tiền tệ / mốc quý / thiếu `HAVING` | Bổ sung các biến thể kiểm tra AST ngữ nghĩa trong đúng khung 14 nhóm quy tắc (giữ nguyên đánh số `Rule 1..14`, truyền `history_questions` để tránh dương tính giả đa lượt) kèm kiểm chứng `0` dương tính giả trên `410/410` SQL chuẩn | Tăng Execution Accuracy trên `temporal_queries`, `aggregation_having` và `vietnamese_business_rules` |
| **H4 (Kaggle 3B Dual-Mode QLoRA v3 + Q4_K_M GGUF)** | Mô hình gốc `qwen2.5-coder:3b` chưa học phân bố lược đồ 68 bảng và công thức kế toán bán lẻ | Tinh chỉnh `Qwen/Qwen2.5-Coder-3B-Instruct` QLoRA (`r=32, alpha=64, 1.703 mẫu`) trên Kaggle Version 5 (`scriptVersionId=384534008`), xuất `GGUF Q4_K_M` nạp về Ollama cục bộ nếu huấn luyện đám mây hoàn tất kịp mốc nghiệm thu | Kiểm định trực tiếp mức tăng từ thích nghi miền trên phần cứng `4 GB` VRAM |

---

## 3. Tiêu chí Chấp nhận / Từ chối (Accept/Reject)

1. Bắt buộc đạt **`0` dương tính giả** trên toàn bộ `370` SQL chuẩn của `VN-RetailSQL` (`train` + `val` + `test`) và `40` SQL chuẩn của `holdout_unseen.json` (`410/410` vượt qua trước khi chạy mô hình).
2. Toàn bộ bộ kiểm thử `tests_vn_text2sql/` phải đạt `100% PASS`.
3. Chấp nhận giữ lại thay đổi chỉ khi **Overall** và **Strict EX** trên `val.json` (`n = 79`) tăng so với baseline `48,10% / 40,58%`, đồng thời `Executed Safety Violation Rate` giữ nguyên `0,0%`. Mọi cấu hình gây suy giảm (ví dụ `temperature = 0,4` hoặc nhánh không đạt lợi ích ròng) phải được ghi nhận trung thực là bị từ chối.


---

## 4. Kết quả thực nghiệm & Quyết định Chấp nhận / Từ chối (Mốc nghiệm thu)

| Giả thuyết / Cấu hình | Kết quả định lượng (`val.json`, `n=79`) | Kết quả giữ kín & Regression | Quyết định |
|---|---|---|---|
| **H1 + H2 + H3 (`Improved B5`, `3B`)** | **`59,49%`** (`47/79`, tăng **`+11,39 điểm %`**), Strict EX **`53,62%`** (`+13,04 pp`), `9` sửa / `0` lùi, **`p = 0,00390625`**, `p50 = 5.358,21 ms`, `0` dương tính giả trên `410/410` SQL chuẩn | `holdout_unseen` (`n=48`): **`52,08%`** Overall / `47,50%` Strict EX (`p = 2,9802e-06` vs `B0`); `test.json` (`n=78`): `47,44%` với `Valid SQL` `93,94%` và `p50` giảm `-25,2%` (`9,08s`) | **CHẤP NHẬN** làm cấu hình chuẩn cho `3B` cục bộ |
| **Nhánh `B5_plus` trên `3B` chưa fine-tune** | `51,90%` (`41/79`, `10` sửa / `7` lùi, `p = 0,6291`), `p50 = 14.259,67 ms` | `holdout_unseen`: `50,00%`; `test.json`: `44,87%` | **TỪ CHỐI** làm mặc định cho `3B` chưa fine-tune (chỉ giữ tùy chọn cho `7B` / Dual-Mode) |
| **H4 (`Kaggle V5 3B Dual-Mode QLoRA v3`)** | Hoàn tất train (`11.090,8s`, `eval_loss = 0,1153`) & chấm sống PG (`eval_vn_retailsql_tier123_3b_test.json`): **`B6_direct` = `52,56%` Overall / `43,94%` Strict EX / `60,61%` SubtableEX / `27,27%` EM** (`CTE 0%->40%`) | `B6_mixed_v2` CoT tụt còn `38,46%`; bước gộp GGUF vướng `torchao==0.10.0 < 0.16.0` nên chưa xuất `.gguf` | **CHẤP NHẬN BÁO CÁO NF4** (`VERIFIED` trên T4 + PG; giữ Ollama cục bộ `qwen2.5-coder:3b`) |
