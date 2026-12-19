# FINAL CHANGELOG — MASTER MISSION V3 (`2026-12-18`)

Mọi thay đổi mã nguồn, benchmark, kịch bản đánh giá và khóa luận LaTeX được thực hiện theo quy trình đóng băng kiểm soát, không chỉnh sửa `benchmarks/vn_retailsql/test.json`, không xóa lịch sử Git hoặc bản gốc PDF, và kiểm chứng 0 dương tính giả trên `410/410` SQL chuẩn.

---

## 1. Mã nguồn lõi (`src/vn_text2sql/`)

1. **`src/vn_text2sql/evaluator.py`**
   - Sửa `exact_mcnemar_test`: thay `round(p_val, 8)` bằng `float(f"{p_val:.8g}")` để không làm tròn các giá trị nhỏ (như `2.3283064e-10`) thành `0.0`.
2. **`src/vn_text2sql/fk_graph.py`**
   - Nâng cấp `expand_tables`: ưu tiên tìm và chèn cầu nối Steiner ngắn nhất (độ dài `2..3` bước) giữa các cặp bảng lõi truy xuất được trước khi loang 1-hop BFS đến trần `max_tables`.
   - Hiệu quả đo tách riêng (`retrieval-only`): tăng Exact Table Coverage của `R2` trên `val` (`91.30% -> 95.65%`) và `test` (`84.85% -> 86.36%`).
3. **`src/vn_text2sql/retriever.py`**
   - Mở rộng `EntityValueLinker.link`: tự động chuẩn hóa đơn vị tiền tệ Việt Nam (`tỷ`, `triệu`) sang giá trị số nguyên VND chính xác trong nhắc lệnh cho dialect `postgres`.
4. **`src/vn_text2sql/ast_guard.py`**
   - Vá tương thích đa phiên bản `sqlglot` trong `Rule 13` (`getattr(exp, "RowNumber"|"Rank"|"DenseRank")` + `Anonymous`/tiền tố SQL) và `Rule 14` (`getattr(exp, "TimestampTrunc"|"DateTrunc")`).
   - Bổ sung tham số `history_questions` và các biến thể phụ nằm trong hệ thống \(14\) nhóm chính thức: `Rule 1d` (`semantic_wrong_quarter_range` — kiểm tra mốc cận dưới thay vì nhầm cận trên), `Rule 3b` (`semantic_vn_currency_magnitude`, `semantic_missing_having_threshold`, `semantic_hallucinated_filter`), mở rộng `Rule 9` (`so luong ban`/`san luong ban` -> `sold_units`), và `Rule 14b` (`semantic_extract_instead_of_datetrunc`).
   - Đã kiểm định `0/410` dương tính giả trên `train` + `val` + `test` + `holdout_unseen`.
5. **`src/vn_text2sql/pipeline.py`**
   - Truyền `history_questions=history_questions` vào toàn bộ 5 điểm gọi `validate_sql_semantics(...)`.
6. **`src/vn_text2sql/service.py`** & **`intent_analyzer.py`** & **Web UI (`src/retail_app/`, `web_text2sql/`)**:
   - Cập nhật `eval_summary()` `curated_files` để đưa `eval_holdout_unseen_3b.json`, `eval_regression_test78_3b_upgraded.json`, `val_error_analysis_3b_improved.json`, `eval_holdout_unseen_1_5b.json` và `eval_vn_retailsql_tier123_3b_test.json` lên `/api/vn-text2sql/eval/summary` (`12` báo cáo LLM).
   - Tối ưu `QUERIES['customers']` (`src/retail_app/queries.py` bỏ `MATERIALIZED` + lọc `customer_id > 0`) và `work_mem = '64MB'` (`server.py`), giảm thời gian chạy xuống `20,96s` (`0/20.000` sai khác) và xóa lỗi quá hạn `90s`.
   - Khắc phục 5 lỗi trình bày & UX qua 10 vòng kiểm tra trình duyệt (`1440x900` & `390x844`): kết thúc tiến trình cũ chiếm cổng `8765`, bỏ nhãn `"0."` ở `<details>`, thêm `clarify` câu đơn `"Doanh thu"`, ẩn nút `Data Explorer` ở chế độ Chủ cửa hàng, và sửa co giãn responsive biểu đồ Ablation SVG + điều hướng di động.

---

## 2. Bộ dữ liệu & Kịch bản thực nghiệm (`benchmarks/`, `scripts/`, `tests_vn_text2sql/`)

1. **`backups/pre_master_v3_20261218/`**: Tạo bản sao lưu có kiểm soát kèm `sha256_manifest.json` cho `thesis/` và `benchmarks/vn_retailsql/`.
2. **`benchmarks/vn_retailsql/holdout_unseen.json`** & **`scripts/vn_text2sql/build_unseen_holdout.py`**: Xây dựng bộ giữ kín độc lập `48` mẫu (`40` SQL + `5` refuse + `3` clarify, `44` `query_family` mới, `0%` trùng với `train`/`val`/`test`, `SHA-256 = ECA70283D0494C163599CCC53F5CB631C8812FDC0DF32C11B9153F447569491A`).
3. **`scripts/vn_text2sql/run_ablation.py`** & **`scripts/vn_text2sql/score_colab_predictions.py`**: Lưu bổ sung `per_case` vào JSON kết quả và hỗ trợ `--benchmark-file` / `--out-file` / `--split holdout_unseen`.
4. **`scripts/vn_text2sql/run_detailed_eval.py`** & **`scripts/vn_text2sql/compare_val_runs.py`**: Chạy đánh giá chi tiết từng câu hỏi kèm `gold_sql`, `predicted_sql`, `repair_trace` và đối chứng ghép cặp McNemar / Cluster Bootstrap.
5. **`scripts/vn_text2sql/recompute_statistical_audit.py`**: Tính lại toàn bộ kiểm định thống kê trên `15` tệp thực nghiệm (`experiments/vn_retailsql/statistical_audit_recomputed.json`, `0` giá trị `p=0.0`).
6. **`tests_vn_text2sql/test_tier123_upgrades.py`**: Bổ sung `test_exact_mcnemar_precision_never_underflows_to_zero` và `test_val_driven_steiner_monetary_and_semantic_subrules`.
7. **`scripts/compile_thesis_pdf.py`** & **`scripts/vn_text2sql/generate_thesis_figures.py`**: Sinh `7` biểu đồ PDF vector + tự động hóa 3 lượt `pdflatex` + `bibtex` và xuất `thesis-final-text2sql-2026-12-18.pdf`.

---

## 3. Khóa luận LaTeX (`thesis/`, `thesis-final-text2sql-2026-12-18.pdf`)

- Chuyển đổi toàn bộ từ đề tài cũ (*Digital Twin*) sang đề tài chính thức **Text-to-SQL tiếng Việt cho dữ liệu bán lẻ** trên tất cả các tệp: `preamble.tex`, `references.bib` (24 tài liệu IEEE xác thực + BSTctl), `frontmatter.tex` (`Mẫu 1..4`, giữ nguyên `Mẫu 13` từng byte, `Mẫu 5` 1 trang, `Mẫu 5E` 1 trang), `abbreviations.tex`, `part1_intro.tex`, `part2_overview.tex`, `part3_methods.tex`, `ch1_models.tex`, `ch3_system_design.tex`, `ch4_experiments.tex`, `ch5_testing_security.tex`, `part5_conclusion.tex`, `appendix.tex`, `mau10_ip_declaration.tex`.
- Viết lại bằng văn phong phổ thông dễ hiểu, ví dụ trực quan, `7` biểu đồ vector PDF, sơ đồ TikZ và `3` ảnh chụp màn hình web thực tế; xuất PDF mới `thesis-final-text2sql-2026-12-18.pdf` (`76` trang, `0` lỗi `Overfull >= 12pt`), giữ nguyên `Khoa-Luan-Tot-Nghiep.pdf` gốc.

---

## 3b. Vòng sửa phản biện cuối P0–P2 (`2026-12-19`, sao lưu tại `backups/pre_final_review_20261219/`)

| Mã | Hạng mục phản biện | Tệp đã sửa / đối chiếu | Kết quả xác minh |
|---|---|---|---|
| **P0-1** | Mâu thuẫn đóng gói GGUF `3B QLoRA v3` | `ch1_models.tex`, `frontmatter.tex`, `part5_conclusion.tex`, `ollama list` | Thống nhất: Kaggle V5 hoàn tất đánh giá NF4; bước gộp GGUF lỗi `torchao==0.10.0 < 0.16.0`; Ollama cục bộ chỉ chạy `qwen2.5-coder:3b` gốc (`1.9 GB`) |
| **P0-2** | Đối chiếu `MultiSpider-VI n=1.000` (`65,30%` vs `65,50%`) | `ch4_experiments.tex`, `eval_multispider_vi_1000_*.json` | `0` khác biệt từng câu giữa bản Colab và bản chấm lại cục bộ: chính thức **`653/1.000 = 65,30%` EX**, **`96,40%` Valid SQL**, `P50 = 1.492,54 ms` |
| **P0-3** | Chuẩn hóa tên `B6_mixed_v2_plus_zs` | `ch4_experiments.tex` (`tab:rq4_msvi_sqlite`, `tab:msvi_20_dbs`), `docs/` | Loại bỏ hoàn toàn tên sai `B6_mixed_v2_zs` / `MixV2_zs` |
| **P0-4** | Công thức Hybrid Schema RAG khớp `retriever.py` | `ch1_models.tex` (`sec:math_hybrid_rag`), `docs/ABLATION_RESULTS.md` | Ghi rõ `k1=1.5, b=0.75`, `0.45/0.35/0.20`, **`dense_embedder = None`**, thang cộng tuyến tính `B_glossary`/`B_value`/`SLOW_VIEW_PENALTIES`, `seed_cap = max(3, k-3)` |
| **P0-5** | Tách Bảng 3.8 thành PostgreSQL & SQLite | `ch4_experiments.tex` | Tách thành Bảng 3.8 (`tab:rq4_holdout_pg`, `n=48`) và Bảng 3.9 (`tab:rq4_msvi_sqlite`, `n=100` & `n=1.000`), đủ mẫu số & Wilson 95% CI |
| **P1-6** | Kiểm định nhiều giả thuyết Holm–Bonferroni | `ch4_experiments.tex` (`tab:holm_stats_summary`), `docs/` | `7B B5 vs B6` và `B5+ vs B6_mixed_v2`: `p_holm = 0,1172` (thăm dò); `B0→B5`, `3B val`, `3B/1.5B holdout`, `MSVI B0→B1` đều đạt `p_holm <= 0,01172` |
| **P1-7** | Chính xác thuật ngữ cầu nối Steiner | `ch1_models.tex`, `ch3_system_design.tex`, `ch4_experiments.tex`, `part1/2/5` | Đổi thành *heuristic ưu tiên cầu nối lấy cảm hứng từ Steiner (BFS)*; ghi rõ `18` cạnh an toàn (`19` hằng `EVENT_BACKED_TABLES`) |
| **P1-8** | Phạm vi Rule 11, 12, 13, 14b & `0/410` | `appendix.tex`, `ch1_models.tex`, `ch5_testing_security.tex` | Nêu điều kiện kích hoạt & giới hạn edge case (Rule 13/14b) và phân biệt `0/410` dương tính giả với âm tính giả |
| **P1-9** | Lệnh PowerShell sao chép chạy ngay | `appendix.tex` (`lst:repro_cmds`) | Dùng biến `$PY/$EV/$BM/$EX`, `Set-Location`, không ngắt dòng `--out`, vừa gọn 1 dòng/lệnh (đã kiểm trực quan tr. `59`) |
| **P1-10** | Chuẩn hóa văn phong học thuật & 3 trụ cột | `frontmatter.tex`, `part1/2/3/5`, `ch1/3/4/5` | Loại từ khẩu ngữ (*rối trí, nói bừa, bộ não gốc, học vẹt, học tủ, bài tủ, gặp hên, thiếu kiên nhẫn, mộc mạc, thẳng tay*); thống nhất 3 trụ cột chính |
| **P1-11** | Kiểm tra biểu mẫu hành chính | `frontmatter.tex` (`Mẫu 13`), `mau10_ip_declaration.tex` | Giữ nguyên byte-for-byte `Mẫu 13` (để trống có chủ đích) và `Mẫu 10` (cảnh báo sinh viên kiểm tra điều khoản chuyển giao IP trước khi ký) |
| **P2-12** | Biên dịch lại & kiểm tra trực quan | `thesis-final-text2sql-2026-12-18.pdf` | **`79` trang**, `1,416,159` bytes, `SHA-256: 0A1F476FC7434C9C8BCA4568B339F9ADC0898F25C5462456B8C823497D632641`, `fatal=0 | undef_refs=0 | undef_cites=0 | bib_err=0`, **`0` lỗi `Overfull >= 12pt`** |

---

## 3c. Mở rộng khóa luận lên `90` trang bằng dữ liệu thực nghiệm & đặc tả mã nguồn xác thực (`2026-12-19`, sao lưu tại `backups/pre_expand_90p_20261219/`)

| Tệp LaTeX | Nội dung kỹ thuật & thực nghiệm đã bổ sung / chuẩn hóa | Bằng chứng kiểm tra |
|---|---|---|
| `thesis/chapters/ch1_models.tex` | Bổ sung mục `1.7` (Đoạn mã giả `1.1`: `HybridSchemaRetriever + FKGraph.expand_tables`), mục `1.8` (Bảng `1.2` thích nghi phương ngữ PostgreSQL `18.6` vs SQLite, Bảng `1.3` chọn Few-Shot đối xứng), mục `1.9` Tiểu kết; **sửa chuẩn xác** ghi chú `finance.settlements` (dùng khóa chính `receipt_id` & cột `available_at` thay vì `id` nên sinh `18` cạnh `event_time_fk` từ `19` bảng `EVENT_BACKED_TABLES`) | Khớp trực tiếp `retriever.py`, `fk_graph.py:164`, `schema_catalog.json` |
| `thesis/chapters/ch3_system_design.tex` | Bổ sung mục `2.4` (Bảng `2.4` đặc tả kiến trúc `18` mô-đun Python lõi `src/vn_text2sql/` với đúng `8.532` dòng mã nguồn, **thay thế bảng trùng lặp** `Table III.1`; Bảng `2.5` hợp đồng kỹ thuật `9` điểm cuối API cổng `8765`), mục `2.5` (Hình `2.6` sơ đồ TikZ phân tách máy trạm GTX 1650 cục bộ và môi trường nghiên cứu Tesla T4 đám mây); tinh chỉnh `anchor=north/south` và khoảng cách nhãn trong Hình `2.6` | Đã kiểm trực quan `pdftoppm` (`fig26_fixed3-54.png`), `0` chồng lấp nhãn, `0` lỗi `Overfull >= 11pt` |
| `thesis/chapters/ch4_experiments.tex` | Bổ sung Bảng `3.5` (dịch chuyển `8` nhóm nghiệp vụ & phân loại lỗi trên `val.json`), mục `3.4.1` (Bảng `3.9` ma trận `8` nhóm nghiệp vụ trên `test.json` giữa `5` cấu hình; Bảng `3.10` nhật ký `3` lượt chạy Kaggle QLoRA V2/V4/V5), mục `3.5.1` (Bảng `3.14` phân tầng độ khó/độ dài và Bảng `3.15` ma trận `Độ khó × Độ dài` + `347` lỗi + `4` ví dụ lỗi nguyên văn trên `MultiSpider-VI n=1.000`) | Đối chiếu trực tiếp JSON thực nghiệm và `REPORT_MULTISPIDER_VI_1000_QWEN25_CODER_7B.md` |
| `thesis/chapters/ch5_testing_security.tex` | Đồng bộ số lượng báo cáo đánh giá (`12` báo cáo JSON); bổ sung mục `4.4` (Bảng `4.5` ma trận phòng vệ theo lớp OWASP Defense-in-Depth kèm giới hạn còn lại; Bảng `4.6` `3` hồ sơ cấu hình triển khai phần cứng) | Khớp `service.py` và `test_stage5_redteam_and_audit.py` |
| `thesis/chapters/appendix.tex` | Bổ sung **Phụ lục D** (`Bảng D.1`: toàn bộ `17` đối tượng bị loại trừ từ `config.py`, đổi nhãn `tab:excluded_objects_17_full` để không trùng `part3_methods.tex`; `Bảng D.2`: `4` tên cột cấm trên `5` vị trí; `Bảng D.3`: `10` cặp thuật ngữ bán lẻ tiếng Việt dễ nhầm lẫn); **sửa chuẩn xác** mô tả `Rule 12` khớp `ast_guard.py:1566` (`19` bảng `EVENT_BACKED_TABLES` + `3` bảng dòng chi tiết) | `0` nhãn trùng lặp / undefined |
| `thesis-final-text2sql-2026-12-18.pdf` | Biên dịch lại sạch `3` lượt `pdflatex` + `bibtex`, chạy toàn bộ kiểm định vệ sinh TeX, `Mẫu 13`, `SHA-256` khóa dữ liệu và kiểm tra trực quan các trang mới (`pp. 42–44, 51–54, 63–65, 67–69, 76–77, 87–90`) | **`90` trang**, `1,495,248` bytes, `SHA-256: FADA1BB2FC5E5BF953CFC28F42ADBD6AC0CAEB9E903E9AF5F2178648D56F7A07`, `fatal=0 | undef_refs=0 | undef_cites=0 | bib_err=0`, **`0` lỗi `Overfull >= 12pt`**, `Mẫu 13` giữ nguyên từng byte |

---

## 3d. Lọc sạch tên biến mã nguồn, chuẩn hóa văn phong tự nhiên dễ hiểu & bổ sung 5 hình mới (`90 → 94` trang, `2026-12-19`, sao lưu tại `backups/pre_expand_95p_20261219/`)

| Hạng mục | Nội dung cập nhật & hình ảnh mới | Kết quả kiểm chứng |
|---|---|---|
| `scripts/vn_text2sql/generate_thesis_figures.py` | Gỡ tên tệp `.json` khỏi tiêu đề biểu đồ cũ; sinh **4 biểu đồ vector PDF mới** (`fig_fk_graph_topology.pdf`, `fig_test_category_heatmap.pdf`, `fig_msvi_difficulty_length_heatmap.pdf`, `fig_security_and_test_coverage.pdf`), căn khoảng cách subplot & thanh thang màu ngang cho Hình `3.7` | Tổng `11` biểu đồ vector PDF sạch trong `thesis/figures/`, `0` chồng lấn nhãn |
| `frontmatter.tex`, `part1/2/3/5*.tex` | Lọc tên tệp `.json`/`.py`/`.zip` và biến code ra khỏi `TÓM TẮT`, `ABSTRACT` và Phần I–V; chuẩn hóa từ ngữ hiện đại, dễ hiểu, không khẩu ngữ (*loại bỏ: hai người thợ giỏi, sai oan, lúc thi/học, nằm chung một giỏ, gài bẫy, lúng túng, dài ngoằng, đoán mò*) | `TÓM TẮT` (`iv`) & `ABSTRACT` (`v`) đúng `1` trang mỗi mục; `Mẫu 13` giữ nguyên `100%` từng byte |
| `thesis/chapters/ch1_models.tex` | Lọc tên biến/hàm Python khỏi văn xuôi; thay mã giả ASCII bằng hộp **`Quy trình thuật toán 1.1`** tiếng Việt có dấu + ký hiệu toán; nhúng **`Hình 1.1`** (`fig_fk_graph_topology.pdf`); bổ sung mục **`1.5.1`** (`3` tình huống số tiền VND thực tế: nhân đôi hóa đơn, mất hàng không trả lại, nhầm tồn vật lý vs khả dụng) | Khớp `100%` `fk_graph.json`, `retriever.py`; đã kiểm trực quan `pdftoppm` (`pp. 39, 43–44`) |
| `thesis/chapters/ch3_system_design.tex` | Lọc tên tệp `.py`/regex/biến UI khỏi văn xuôi (giữ tập trung trong Bảng `2.4` và `2.5`); nhúng **`Hình 2.5`** (`ui_chat_hybrid.png` thật — Bước 1 duyệt hai bước) ghép cặp với `Hình 2.6`; bổ sung mục **`2.3.2`** (hành trình xử lý tại cửa hàng + Bảng `2.4` đối sánh UX Chủ cửa hàng vs Kỹ sư) | Đã kiểm trực quan `pdftoppm` (`pp. 51–52`) |
| `thesis/chapters/ch4_experiments.tex` | Lọc tên tệp `.json`/`.md`/`.py` và ký hiệu viết tắt (`wr/sc/db`) trong văn xuôi & Bảng `3.9`; nhúng **`Hình 3.5`** (`fig_test_category_heatmap.pdf`) & **`Hình 3.7`** (`fig_msvi_difficulty_length_heatmap.pdf`); bổ sung mục **`3.6`** (ý nghĩa thực tiễn triển khai tại chuỗi bán lẻ) | Đã kiểm trực quan `pdftoppm` (`pp. 67, 71`) |
| `thesis/chapters/ch5_testing_security.tex` | Lọc tên CSS/JS/tệp nội bộ khỏi văn xuôi & Bảng `4.4`; nhúng **`Hình 4.1`** (`fig_security_and_test_coverage.pdf`); bổ sung `3` tình huống bảo mật thực tế tại cửa hàng ở mục `4.4` | Đã kiểm trực quan `pdftoppm` (`p. 75`) |
| `thesis-final-text2sql-2026-12-18.pdf` | Biên dịch lại sạch `3` lượt `pdflatex` + `bibtex`, xác thực `audit_tex_hygiene.py`, `verify_mau13.py`, `verify_sha_locks.py` | **`94` trang**, `1.905.683` bytes, `SHA-256: 61A99AAD755B5A2C813EEB9A57FCD115DF358AB795499BC0014AE977EE48FF49`, `fatal=0 | undef_refs=0 | undef_cites=0 | bib_err=0`, **`0` lỗi `Overfull >= 12pt`**, `Mẫu 13` giữ nguyên từng byte |

---

## 3e. Tinh gọn Tóm tắt/Abstract theo kết quả tốt nhất, khử văn AI & cập nhật 6 ảnh chụp trực tiếp trên 1 giao diện web hợp nhất (`94 → 93` trang, `2026-12-19`, sao lưu tại `backups/pre_final_polish_web_20261219/`)

| Hạng mục | Nội dung cập nhật & cải tiến | Kết quả kiểm chứng |
|---|---|---|
| **Web UI (`src/retail_app/static/`, `web_text2sql/`)** | Đổi footer `RETAIL DIGITAL TWIN` → `HỆ ĐIỀU HÀNH BÁN LẺ` (`index.html`); ẩn `Bảng dữ liệu & Lịch sử` khỏi Owner Mode (`app.js`); thêm nhãn `sold_units: 'Số lượng bán ròng'` (`query-chart.js`); kéo dài nền sidebar (`web_text2sql/style.css`); bỏ `max-height: 460px` cho `.u-chat-log` (`unified-text2sql.css`) và tăng chiều cao khung bảng kết quả lên `340px` (`unified-text2sql.js`) | `pytest tests_vn_text2sql/test_legacy_web_integration.py -q`: **`12 passed`** (`11,36s`); `node --check`: **`0` lỗi** |
| **6 ảnh chụp trực tiếp (`1440×940`) trong 1 tab duy nhất** | Chụp lại toàn bộ **6 ảnh sắc nét ngay trong 1 web hợp nhất `http://127.0.0.1:8765/`** (`thesis/figures/`): `web_dashboard_overview.png` (Owner Mode, kỳ `01/01/2022 → 16/12/2026`), `web_chat_step1_confirm.png` & `web_chatbot_2step.png` (khớp đúng 1 câu hỏi `Top 5 cửa hàng có doanh thu thuần cao nhất tháng 11/2026`, không cắt dòng 5), `web_schema_fk_explorer.png` (`sales.returns → sales.invoice_items → master.products`), `web_sql_viewer_guard.png` (chặn `monthly_salary`, `0` dòng), `web_studio_eval.png` (`6` KPI + biểu đồ Ablation `3` tầng nguyên vẹn + bộ lọc `Local 3B & Holdout (n=48)`) | Đã kiểm trực quan toàn bộ `6/6` PNG và đóng các tab phụ `/chat`, `/text2sql` |
| **Tóm tắt & Abstract (`frontmatter.tex`)** | Rút gọn `TÓM TẮT` (`iv`, `1` trang) và `ABSTRACT` (`v`, `1` trang) còn `3` đoạn cô đọng + từ khóa, giữ trọng tâm `3` trụ cột và **các kết quả tốt nhất đã xác minh** (`RQ1`: `98,19–98,23%` recall, `96,97–97,10%` coverage; `RQ2`: `0,00%` exec viol, `0/410` FP, `3B B5` val `59,49%`/`53,62%`, test `47,44%` / `9,08s`; `RQ3`: `7B QLoRA v2` `66,67%`/`60,61%`, `3B QLoRA v3 B6_direct` `52,56%`/`60,61%` SubtableEX; `RQ4`: holdout `48` `52,08%`/`47,50%`, MSVI `n=100` `77,0%`, `n=1.000` `65,30%` / `96,40%` valid; `143/143` kiểm thử) | Sửa ngắt dòng toán inline ở `ABSTRACT` (`23,2pt → 0pt Overfull`); `Mẫu 13` giữ nguyên `100%` từng byte |
| **Khử văn AI & kiểm toán học thuật** | Giảm dấu gạch dài `em-dash` trong lời văn từ **`47 → 1`** (chỉ còn `1` câu ở `LỜI CẢM ƠN`), loại từ phóng đại/sáo ngữ; bổ sung `2` trích dẫn IEEE (`kou1981steiner`, `holm1979simple`; tổng `26` mục trong `references.bib`); đồng bộ ký hiệu `B_glossary`/`B_value`/`P_cost` (`abbreviations.tex`, `mau10_ip_declaration.tex`); sửa `(Stage 6)` → `(Giai đoạn 6)`, gói `Quy trình thuật toán` thành **`Bảng 1.2`** (`tab:rag_algorithm_steps`) xóa khoảng trống tr. `27–28`; sửa `Bảng 2.3` (`9` điểm cuối REST, mở rộng cột 1 `2.2 → 3.1cm`), `Bảng 2.4` (`5 tab → 7 tab`) và đồng bộ chú thích về **1 giao diện web hợp nhất** (`ch3_system_design.tex`, `ch5_testing_security.tex`) | `audit_tex_hygiene.py`: `0` lỗi Unicode/T5, `0` vết `Digital Twin`, `Missing refs/cites: []`, `multiply_defined=0` |
| **`thesis-final-text2sql-2026-12-18.pdf`** | Biên dịch lại sạch `3` lượt `pdflatex` + `bibtex`, xác thực `verify_mau13.py`, `verify_sha_locks.py` và kiểm trực quan `pdftoppm` các trang `iv`, `v`, `28`, `34–38`, `62–63`, `93` | **`93` trang**, **`2.097.201` bytes**, **`SHA-256: 6FF6D9E355D4DA13EF183AA6606A73BA829716EEC8F9107D70F118492CD970A1`**, `fatal=0 | undef_refs=0 | undef_cites=0 | bib_err=0`, **`0` lỗi `Overfull >= 12pt`** |

---

## 3f. Mở rộng +12 trang nội dung về Cơ chế tạo dữ liệu (`twin`, `63` bất biến, `3` bộ dữ liệu) & Quy trình huấn luyện tinh chỉnh QLoRA (`v1–v3`), tinh gọn tên cấu hình (`93 → 105` trang, `2026-12-19`, sao lưu tại `backups/pre_expand_103p_20261219/`)

| Hạng mục | Nội dung bổ sung & cải tiến xác thực | Kết quả kiểm chứng |
|---|---|---|
| **Biểu đồ vector mới (`scripts/vn_text2sql/generate_thesis_figures.py`)** | Bổ sung `2` biểu đồ vector PDF từ manifest/log JSON thật: `fig_qlora_dataset_and_masking.pdf` (cơ cấu `5` nguồn `1.703` mẫu SFT + mặt nạ mất mát `89,5%–91,2%` dưới trần `2.048` token, đặt chú giải bên dưới tránh che nhãn) và `fig_qlora_training_progression.pdf` (đường cong học `v1` + mức hội tụ `v2/v3` + đối sánh `Strict EX / SubtableEX / EM`) | Tổng `13` biểu đồ vector PDF sạch; đã kiểm trực quan qua `pdftoppm` (`fix_ch3-076.png`, `fix_ch3-077.png`), `0` chồng lấn |
| **Làm sạch mã cấu hình (`frontmatter.tex`, `part5_conclusion.tex`, `ch4_experiments.tex`, `appendix.tex`)** | Thay mã thô (`B6_direct`, `B6_mixed_v2_plus_zs`) bằng diễn đạt tự nhiên trong `TÓM TẮT` (`iv`), `ABSTRACT` (`v`) và `PHẦN V. KẾT LUẬN`; giữ khóa JSON chính xác trong cột bảng kèm chú giải hậu tố tiếng Việt dưới `Bảng 3.4` (`tab:rq3_model_comparison`) và `Bảng 3.13` (`tab:rq4_msvi_sqlite`); sửa `B6_mixed_v2+_zs → B6_mixed_v2_plus_zs` ở bảng Holm; đồng bộ cực đại token BPE thật (`1.822` / `1.950`) ở Phụ lục C | `Mẫu 13` giữ nguyên `100%` từng byte; `TÓM TẮT = iv`, `ABSTRACT = v` đúng `1` trang mỗi mục |
| **Dữ liệu & nguyên tắc tạo lập (`thesis/chapters/part3_methods.tex`)** | Bổ sung Mục `2.1` (cơ chế mô phỏng sự kiện rời rạc `1.811` ngày, `14,29` triệu sự kiện, `10` cửa hàng TP.HCM, `60` SKU, `10` NCC, `20.000` khách), Mục `2.2` (`5` nguyên tắc kế toán kép/FEFO/mùa vụ Tết `2022–2026`/kênh `POS-ONLINE-B2B` + sơ đồ TikZ `Hình III.2` + `Bảng III.3` phân nhóm `63` bất biến SQL = `6+16+18+12+11`) và mở rộng Mục `3` (quy trình `5` bước xây dựng `VN-RetailSQL`, `holdout_unseen`, `MultiSpider-VI` + `Bảng III.4` & `Bảng III.5`); sửa tham chiếu `Mục 2.2 của Phần này` & lời văn tự nhiên | Khớp trực tiếp `src/twin/`, `dataset_manifest.json`; đã kiểm trực quan tr. `15–21` |
| **Tinh chỉnh & đào tạo mô hình QLoRA (`ch1_models.tex`, `ch4_experiments.tex`)** | Mở rộng Mục `1.6` thành `1.6.1–1.6.3` (`NF4` kép, `7` phép chiếu LoRA, `5` thành phần SFT đa miền, `Completion-Only Loss Masking`, sơ đồ TikZ `Hình 1.4`, `Bảng 1.2` cấu trúc mẫu kép & tự sửa AST, giữ trung thực trạng thái `torchao==0.10.0`); bổ sung Mục `3.4.2` (`Hình 3.6`, `Hình 3.7`, `Bảng 3.11` đối chiếu `v1/v2/v3` + `4` bài học thực nghiệm) | Khớp `mixed_qlora_manifest.json`, `adapter_config.json` (`154,05 MB`) và `training_metadata` JSON |
| **`thesis-final-text2sql-2026-12-18.pdf`** | Biên dịch sạch `3` lượt `pdflatex` + `bibtex`, xác thực `audit_tex_hygiene.py`, `verify_mau13.py`, `verify_sha_locks.py` và kiểm trực quan `pdftoppm` (`iv`, `v`, `15–21`, `32–35`, `60–62`, `105`) | **`105` trang**, **`2.329.976` bytes**, **`SHA-256: 40DB300B6391919DFEE91135469ACCC4CCCB830A3A5E4095E8C98F52DA697935`**, `fatal=0 | undef_refs=0 | undef_cites=0 | bib_err=0`, **`0` lỗi `Overfull >= 12pt`**, `multiply_defined=0` |

---

## 4. Hệ thống báo cáo khoa học (`docs/`)

- `docs/AUTONOMOUS_PROGRESS.md`
- `docs/PERFORMANCE_IMPROVEMENT_PLAN.md`
- `docs/TEXT2SQL_ERROR_ANALYSIS.md`
- `docs/ABLATION_RESULTS.md`
- `docs/MODEL_COMPARISON.md`
- `docs/GENERALIZATION_RESULTS.md`
- `docs/FINAL_EXPERIMENT_AUDIT.md`
- `docs/FINAL_CHANGELOG.md`
- `docs/FINAL_ACCEPTANCE_REPORT.md`
