# VN-Text2SQL — Hệ thống Text-to-SQL Tiếng Việt cho Dữ liệu Bán lẻ

**Tên đề tài khóa luận tốt nghiệp (Trường Kỹ thuật và Công nghệ – Đại học Huế):**
- **Tiếng Việt:** *XÂY DỰNG HỆ THỐNG TEXT-TO-SQL TIẾNG VIỆT CHO DỮ LIỆU BÁN LẺ ỨNG DỤNG MÔ HÌNH NGÔN NGỮ LỚN, RAG LƯỢC ĐỒ VÀ XÁC THỰC AST*
- **English:** *BUILDING A VIETNAMESE TEXT-TO-SQL SYSTEM FOR RETAIL DATA USING LARGE LANGUAGE MODELS, SCHEMA RAG, AND AST VALIDATION*
- **Sinh viên thực hiện:** Trịnh Quốc Dân (`22E1020014`) · **Giảng viên hướng dẫn:** TS. Nguyễn Thị Hà Phương
- **Tệp khóa luận hoàn chỉnh:** [`thesis-final-text2sql-2026-12-18.pdf`](thesis-final-text2sql-2026-12-18.pdf) (mã nguồn LaTeX tại [`thesis/`](thesis/))

> **Tuyên bố phạm vi trung thực:** `VN-Text2SQL` là **nguyên mẫu nghiên cứu** hoạt động trên cơ sở dữ liệu bán lẻ mô phỏng kế toán kép PostgreSQL 18.6 (`twin`, `20,18 GB`, `68/85` đối tượng được mở, `311` cột an toàn, `0` dữ liệu cá nhân PII thật). Thực nghiệm tập trung vào các mô hình ngôn ngữ mã nguồn mở cỡ nhỏ (`1.5B`, `3B` cục bộ trên GTX 1650 `4 GB` VRAM và `7B` QLoRA trên Tesla T4 `16 GB`). Mọi bảng chính tách bạch **`Strict EX`** (trên tập câu SQL) khỏi nhóm câu từ chối/hỏi lại.

---

## 1. Bộ dữ liệu chuẩn & Khóa toàn vẹn SHA-256

| Bộ dữ liệu | Vị trí | Quy mô | Vai trò đánh giá | Mã SHA-256 |
|---|---|---:|---|---|
| `VN-RetailSQL train` | `benchmarks/vn_retailsql/train.json` | `263` | Kho ví dụ Few-Shot & dữ liệu huấn luyện nội miền | `F4DA1F4B25E999EBF528DAC5390075BADAD0BF70CDA9270CD567B33867AF9444` |
| `VN-RetailSQL val` | `benchmarks/vn_retailsql/val.json` | `79` (`69` SQL) | Tập phát triển phân tích lỗi (không dùng chứng minh tổng quát) | `0FA259C31B1226AE6F0CCFAA5060BBDCE1C90E68BADF7B08708D7834EA441308` |
| `VN-RetailSQL test` | `benchmarks/vn_retailsql/test.json` | `78` (`66` SQL) | Tập kiểm chứng hồi quy (`41` họ câu hỏi) | `312688307BF0E8B37080651ACEF16D74B03C838B04E6D797E87D1D6265C8CA6B` |
| `holdout_unseen` | `benchmarks/vn_retailsql/holdout_unseen.json` | `48` (`40` SQL) | Tập giữ kín `44` họ câu hỏi mới (`0%` trùng họ, cùng lược đồ `twin`) | `ECA70283D0494C163599CCC53F5CB631C8812FDC0DF32C11B9153F447569491A` |
| `valid_empty_diagnostic` | `benchmarks/vn_retailsql/valid_empty_diagnostic.json` | `20` SQL | Chẩn đoán truy vấn hợp lệ trả `0` dòng (chống over-repair) | `3809CABD25016A73FC604225B35A471834FC80F6EFA694F33523252ED3D30BB9` |
| `MultiSpider-VI dev_vi` | Tải qua `download_multispider_vi.py` | `1.034` (`20` CSDL) | Tổng quát hóa đa miền SQLite ngoài bán lẻ (`100` & `1.000` câu) | Cách ly `20` CSDL kiểm thử khỏi `136` CSDL huấn luyện |

---

## 2. Tóm tắt Kết quả Thực nghiệm Chính (RQ1–RQ4)

| Hạng mục | Kết quả kiểm chứng từ tệp JSON trong `experiments/vn_retailsql/` | Ghi nhận trung thực / Giới hạn |
|---|---|---|
| **RQ1 · Hybrid Schema RAG** | Cấu hình thuần từ vựng `R3/R4` (BM25 + TF-IDF + Từ điển 22 + cầu nối BFS 86 cạnh) đạt Table Recall ở `k=8`: **`96,59%`** (`val`), **`97,73%`** (`test`), **`98,75%`** (`holdout_unseen`, phủ đủ bảng **`97,50%`**), vượt BM25, TF-IDF, SVD/LSA 48d và RRF (`k=60`); ở `k=10` cắt giảm `39,24%–41,06%` độ dài prompt. Bất biến `100%` với tiếng Việt không dấu (`98,75%`). | `dense_embedder=None` (thuần từ vựng); độ nhạy trọng số `+-20%` tạo vùng phẳng ổn định; view `finance.receivables` chạy nhanh (`46,7 ms`) nhưng đang nằm trong nhóm bị loại trừ chung cùng 6 view chậm `12–15 s`. |
| **RQ2 · Safety, AST & Mutation** | Kết hợp Lọc ý định + `SQLGlot AST` đưa `Exec Viol` về **`0,00%`**. Phân quyền cột PostgreSQL (`retail_chat_reader`) chặn trực tiếp **`5/5`** cột nhạy cảm và **`15/17`** đối tượng cấm kể cả khi bỏ qua AST. Kiểm thử đột biến `89` SQL lỗi đạt **`75,28%`** exact-rule recall (`78,65%` any rule, **`21,35%`** FN). | `0/410` FP là ràng buộc hồi quy phát triển (bổ sung `0/60` sau đóng băng); `QH2` fan-out trực tiếp cha–con đạt `0/5`; còn `2` bảng nội bộ không PII (`rollup_state`, `simulation.dataset`) cần bổ sung `REVOKE`; Lọc lớp 1 mới bắt `71,67%` paraphrase trực tiếp (`0%` diễn đạt gián tiếp). |
| **RQ2 · Phân tích lỗi & LOO (`3B`)** | Bốn bản vá phân tích lỗi nâng `val` (`40,58% -> 53,62%`, `9–0`), giữ nguyên hồi quy `test` (`37,88%` Strict EX) và đạt `45,0% -> 47,5%` trên `holdout` (`2–1`, `p=1,0`, không có ý nghĩa thống kê ở `n=40`). Trong Leave-One-Out trên `3B B5` (`test`), chỉ loại bỏ `Few-Shot` gây suy giảm có ý nghĩa (`37,88% -> 24,24%`, `p=0,0352`). | Cải thiện `val` là khám phá, không dùng chứng minh tổng quát hóa; đo lặp 5 lần không cache (`B10`) ghi nhận `3B` cold `8,71 s`, warm `P50=0,81 s` (`IQR=0,42 s`, `P95=6,66 s`), nên mức giảm độ trễ đơn lượt cần diễn giải thận trọng. |
| **RQ3 · Mô hình `1.5B–7B` & QLoRA** | Cục bộ `4 GB`: `3B B5` (`37,88%` test, `47,50%` holdout) vượt xa `1.5B B5` (`21,21%` / `15,00%`), đánh bại `B5_plus` trên `3B` cả ở độ chính xác lẫn `valid_empty` (`11/20` vs `6/20`). Trên T4: `7B QLoRA v2` đa miền đạt **`60,61%`** Strict EX (`66,67%` Overall), trong khi `7B QLoRA v1` đơn miền giảm xuống `34,85%`. | `7B QLoRA v2` mang tính **thăm dò** (`p_Holm=0,1172`, `1` seed `42`, đồng biến `v1 -> v2`); `3B QLoRA v3` (`43,94%` Strict EX trên T4 NF4, `p=0,5572`) chưa xuất được GGUF do xung đột `torchao==0.10.0`. |
| **RQ4 · Tổng quát hóa & Chọn lọc** | Trên `holdout_unseen` (`n=48`): `3B B5` đạt **`47,50%`** Strict EX (`52,08%` Overall); trả lời có chọn lọc không rò rỉ (`B11`) giảm `AURC` `0,5250 -> 0,3611` (nâng Strict EX lên `62,96%` ở `67,5%` coverage). Trên `MultiSpider-VI`: `7B` đạt **`77,0%`** EX (`n=100`, `B6_mixed_v2_plus_zs`) và **`65,30%`** EX (`n=1.000`, `B5_zs`). | Biến thể không dấu / viết tắt / chính tả (`B9`) làm `3B B5` E2E giảm `-15,0 đ%` (`50% -> 35%`, `n=20`) dù `R4` giữ `95,4%–98,8%`; nhóm hỏi lại mơ hồ mới đạt `1/3` trên `holdout`. |
| **Kiểm thử & Web nội bộ (`8765`)** | `pytest tests_vn_text2sql/ -q` đạt **`143/143`** (`0` skip); ứng dụng web hợp nhất chạy cục bộ tại `http://127.0.0.1:8765/` với chế độ Chủ doanh nghiệp (duyệt 2 bước HITL) và Kỹ sư SQL. | Chưa thực hiện khảo sát người dùng thực (`5–8` quản lý bán lẻ, điểm SUS) và chưa kiểm thử xâm nhập bởi bên thứ ba. |

---

## 3. Hướng dẫn Tái lập Thực nghiệm & Khởi chạy

```powershell
# 1. Cài đặt phụ thuộc khóa phiên bản
pip install -r requirements-lock.txt

# 2. Chạy toàn bộ 143 ca kiểm thử tự động (đọc PostgreSQL twin & kiểm tra 0 FP AST)
python -m pytest tests_vn_text2sql/ -q

# 3. Chạy kiểm toán đột biến AST (89 SQL), PG RBAC (E1), Parser Diff (E3), Paraphrase (E5)
python scripts/vn_text2sql/run_ast_mutation_and_security_audit.py

# 4. Chạy đối chứng đường cơ sở RAG (BM25/TF-IDF/SVD/RRF), độ nhạy +-20%, trả lời chọn lọc AURC
python scripts/vn_text2sql/run_retrieval_baselines_and_selective.py

# 5. Chạy ablation đầy đủ 3B B0..B5 + tách nhân tử Safety vs AST (cần Ollama qwen2.5-coder:3b)
python scripts/vn_text2sql/run_3b_full_and_factorial.py

# 6. Chạy bộ kiểm định B1 (pre/post), B2 (adjacent + LOO), B9 (độ bền TV), B10 (độ trễ lặp 5 lần)
python scripts/vn_text2sql/run_b1_b2_b9_b10_ollama.py
python scripts/vn_text2sql/complete_b1_b2_exact.py

# 7. (Tùy chọn) Tải 20 CSDL SQLite của MultiSpider-VI để tái lập thực nghiệm đa miền
python scripts/vn_text2sql/download_multispider_vi.py

# 8. Vẽ lại toàn bộ 15 biểu đồ vector và biên dịch khóa luận PDF
python scripts/vn_text2sql/generate_thesis_figures.py
python scripts/compile_thesis_pdf.py

# 9. Khởi chạy nguyên mẫu web hợp nhất cục bộ (http://127.0.0.1:8765/)
python scripts/start_analytics.py
```

---

## 4. Giấy phép & Đạo đức Dữ liệu

| Tài nguyên | Giấy phép | Lưu ý tuân thủ |
|---|---|---|
| `Qwen/Qwen2.5-1.5B-Instruct` | `Apache-2.0` | Mã nguồn mở, cho phép nghiên cứu và triển khai kèm ghi nguồn. |
| `Qwen/Qwen2.5-Coder-3B-Instruct` | **`qwen-research`** | **Chỉ dành cho mục đích nghiên cứu phi thương mại** (không phải Apache-2.0). |
| `Qwen/Qwen2.5-Coder-7B-Instruct` | `Apache-2.0` | Mã nguồn mở, cho phép nghiên cứu và triển khai kèm ghi nguồn. |
| `MultiSpider-VI` (Dou et al., AAAI 2023) | `CC BY-SA 4.0` | Chia sẻ tương tự, trích dẫn đầy đủ bài báo gốc. |
| CSDL `twin` & bộ `VN-RetailSQL` | Nghiên cứu học thuật | 100% dữ liệu mô phỏng (synthetic), **không chứa PII thật**. Không đẩy tệp `.env` hoặc dữ liệu mật lên kho lưu trữ. |
