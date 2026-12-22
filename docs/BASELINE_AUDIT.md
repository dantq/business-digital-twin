# VN-Text2SQL v1 Baseline Audit (`CODEX TASK 0`)

**Ngày kiểm kê:** `2026-12-20`  
**Kho mã nguồn:** `c:\Users\Administrator\Desktop\khoaluan\business-digital-twin` (nguồn gốc: `https://github.com/dantq/business-digital-twin.git`, nhánh `main`, commit gốc `1c45438`)  
**Mục đích:** Kiểm kê toàn diện kiến trúc, thành phần, chỉ số baseline, luồng dữ liệu, phụ thuộc và khả năng tái lập trước khi phát triển **VN-Text2SQL v2** — bảo đảm **không sửa đổi, không xóa và không phá vỡ** bất kỳ thành phần baseline nào.

---

## 1. Cấu trúc Repository Thực tế

| Thư mục / Tệp | Vai trò thực tế | Phạm vi ảnh hưởng v2 |
|---|---|---|
| `src/vn_text2sql/` | **Lõi hệ thống VN-Text2SQL v1** (`18` module `.py` + `metadata/*.json`) | **Đóng băng baseline**; mọi mở rộng v2 đặt dưới `src/vn_text2sql/v2/` hoặc preset riêng |
| `src/retail_app/` | Ứng dụng phân tích hợp nhất (`server.py`, `sql_chat.py`, `assistant.py`, `semantic_planner.py`, cổng `8765`) dùng chung `VNText2SQLService` | Không phá vỡ API/contract hiện tại |
| `src/twin/` | Bộ sinh dữ liệu kế toán kép & rollup (`dashboard_rollups.py`) cho CSDL `twin` | Chỉ đọc |
| `web_text2sql/` | Giao diện web 5 màn hình tách biệt (`index.html`, `app.js`, `style.css`, cổng `8780`) | Giữ tương thích API |
| `scripts/vn_text2sql/` | `25` script đánh giá, ablation, kiểm toán bảo mật, vẽ biểu đồ, chuẩn bị QLoRA | Giữ nguyên; script mới đặt tên rõ `v2` hoặc trong `scripts/vn_text2sql/` |
| `benchmarks/vn_retailsql/` | Tập chuẩn `train.json` (`263`), `val.json` (`79`), `test.json` (`78`), `holdout_unseen.json` (`48`), `valid_empty_diagnostic.json` (`20`), `qlora/*.jsonl` | **Khóa bất biến** `test.json`, `holdout_unseen.json`, `valid_empty_diagnostic.json` |
| `benchmarks/multispider_vi/` | Chuẩn đa miền SQLite (`dev_vi.json`, `1.034` câu, `20` CSDL; manifest phân tầng `1.000` câu) | **Khóa bất biến** |
| `experiments/vn_retailsql/` | `40` tệp JSON/MD kết quả thực nghiệm v1 đã kiểm chứng | **Bất biến** (chỉ đọc làm mốc đối chiếu) |
| `tests_vn_text2sql/` | `9` tệp kiểm thử tự động (`143` ca kiểm thử) | Mọi thay đổi v2 phải giữ `143/143 PASS` |
| `notebooks_vn_text2sql/` | `4` notebook Colab/Kaggle huấn luyện QLoRA (`3B`/`7B`) & `MultiSpider-VI` + bundle ZIP | Tham chiếu cấu hình QLoRA v1–v3 |
| `thesis/` & `thesis-overleaf.zip` | Mã nguồn LaTeX khóa luận (đã cập nhật lên bản `dot1-final-v3`) | Độc lập với pipeline v2 |

---

## 2. Kiến trúc Pipeline Inference & Bản đồ Module (`src/vn_text2sql/`)

### 2.1. Luồng xử lý 6 giai đoạn chuẩn (`pipeline.py`)

```
Câu hỏi tiếng Việt (+ history_questions, previous_sql)
  │
  ├─ Stage 1: Intent, Domain-Scope & Safety Analysis (intent_analyzer.py + ast_guard.check_input_safety)
  │     ├─ Từ chối an toàn (refuse): PII/lương/bảng cấm, DML/DDL, đối thủ, ngoài miền, dự báo tương lai, câu hỏi nhân quả "vì sao"
  │     ├─ Hỏi lại (clarify): đại từ chưa rõ ngữ cảnh, mùa/dịp lễ chưa định nghĩa, thiếu chỉ tiêu/thời gian
  │     └─ Nối ngữ cảnh hội thoại (build_contextual_question) khi là câu follow-up
  │
  ├─ Stage 2: Hybrid Schema RAG + FK-BFS + Glossary + ValueLink (retriever.py, fk_graph.py, glossary.py)
  │     ├─ HybridSchemaRetriever: BM25 + TF-IDF + từ khóa tiếng Việt theo bảng (TABLE_VI_KEYWORDS) + SLOW_VIEW_PENALTIES
  │     ├─ ForeignKeyGraph (86 cạnh: 29 FK vật lý + 18 event-time + 39 view semantic): ưu tiên cầu nối Steiner giữa hạt giống top-5 trước BFS 1-hop
  │     ├─ BusinessGlossary (22 khái niệm bán lẻ/kế toán chuẩn kèm sql_formula, business_rule, anti_pitfalls)
  │     ├─ EntityValueLinker: ánh xạ cửa hàng/ngành hàng/kênh/thanh toán/NCC + chuẩn hóa tiền tệ VN (tỷ -> 10^9, triệu -> 10^6)
  │     └─ DynamicFewShotRetriever: chọn top-k ví dụ từ train.json (k=4 ở B5)
  │
  ├─ Stage 3b (chỉ bật ở B5_plus): Complexity Router (router.py)
  │     └─ estimate_query_complexity -> bật adaptive decomposed plan / voting k=3..5 / escalation LLM
  │
  ├─ Stage 4: Prompt Builder & LLM Generation (prompt_builder.py, llm_client.py)
  │     └─ OllamaLLMClient / OpenAICompatibleLLMClient -> extract_sql_from_llm_output
  │
  ├─ Stage 5: Two-Phase AST + Semantic Validation (ast_guard.py)
  │     ├─ Phase 1 (Safety/Structural): chỉ SELECT/WITH, allowlist 68 bảng + 311 cột, chặn 4 tên cột nhạy cảm (5 vị trí), MAX_AST_NODES=700, allowlist hàm/node
  │     └─ Phase 2 (14 Semantic Rules + 3 RelTraps): validate_sql_semantics (kiểm tra phạm vi tháng/năm/quý, FEFO, biên lợi nhuận, event-time join, CTE rank leak, DATE_TRUNC vs EXTRACT, quy đổi tiền tệ, lọc bị chép từ few-shot...)
  │
  └─ Stage 6: Safe Execution & Bounded EXPLAIN/Semantic Repair (executor.py, pipeline.py)
        ├─ ReadOnlyExecutor: REPEATABLE READ READ ONLY, SET LOCAL ROLE retail_chat_reader, search_path=pg_catalog, TZ=Asia/Ho_Chi_Minh, EXPLAIN 3s, EXEC 15s
        ├─ Tối đa max_repairs=2 vòng sửa lỗi (AST/Semantic/EXPLAIN/DB error)
        ├─ validate_execution_sanity (kiểm tra kết quả rỗng/bất thường; use_empty_result_repair=False ở B5, True ở B5_plus)
        └─ (Chỉ B5_plus) Stage 6c: DDPEA + Bounded Voting (k=3, temp=0.4)
```

### 2.2. Bảng ánh xạ toàn bộ 18 module lõi

| Tệp (`src/vn_text2sql/`) | Kích thước | Vai trò chính |
|---|---:|---|
| `config.py` | 4,874 B | Danh sách `ALLOWED_SCHEMA_TABLES` (68), `EXCLUDED_OBJECTS` (17), `FORBIDDEN_COLUMNS` (4 tên / 5 vị trí), timeout, `load_env()` |
| `schema_catalog.py` | 24,810 B | Đọc/xuất `metadata/schema_catalog.json` (68 đối tượng, 311 cột an toàn, mô tả & kiểu dữ liệu) |
| `fk_graph.py` | 17,054 B | Đồ thị khóa ngoại `metadata/fk_graph.json` (86 cạnh), tìm đường nối ngắn nhất & `expand_tables` ưu tiên cầu nối Steiner |
| `glossary.py` | 19,728 B | `normalize_vi`, `BusinessGlossary` (22 khái niệm chuẩn trong `metadata/business_glossary.json`) |
| `intent_analyzer.py` | 15,885 B | Phân loại `execute_sql / refuse / clarify`, phát hiện câu hỏi nối tiếp đa lượt (`is_contextual_followup`) |
| `retriever.py` | 28,215 B | `HybridSchemaRetriever`, `EntityValueLinker`, `DynamicFewShotRetriever`, `SLOW_VIEW_PENALTIES` |
| `router.py` | 3,488 B | `estimate_query_complexity` (định tuyến đơn giản/phức tạp cho `B5_plus`) |
| `prompt_builder.py` | 11,315 B | Dựng prompt hệ thống/người dùng theo `PromptSpec` (hỗ trợ schema nén, glossary, value hints, few-shot, previous turn, repair prompt) |
| `llm_client.py` | 9,877 B | `BaseLLMClient`, `OllamaLLMClient`, `OpenAICompatibleLLMClient`, trích xuất SQL từ phản hồi LLM |
| `ast_guard.py` | 85,344 B | `check_input_safety`, `validate_sql_ast` (Pha 1), `validate_sql_semantics` (Pha 2 — 14 nhóm luật + 3 bẫy quan hệ), `validate_execution_sanity` |
| `executor.py` | 9,037 B | `ReadOnlyExecutor` (PostgreSQL `retail_chat_reader`) + `SQLiteReadOnlyExecutor` (cho MultiSpider-VI), `categorize_db_error` |
| `pipeline.py` | 49,021 B | `PipelineConfig`, `ABLATION_PRESETS` (`B0..B5`, `B5_PLUS`), `Text2SQLPipeline`, `PipelineResult`, `format_answer_vi` |
| `evaluator.py` | 30,704 B | `evaluate_predictions` (Strict EX, ColInvEX, SubtableEX, EM, Valid SQL, Exec Viol), `exact_mcnemar_test` (`:.8g`), Wilson CI, cluster bootstrap |
| `public_benchmarks.py` | 3,691 B | Loader chuẩn cho `VN-RetailSQL` và `MultiSpider-VI` |
| `qlora_utils.py` | 7,769 B | Chuẩn hóa ChatML, completion-only loss masking, kiểm tra rò rỉ dữ liệu cho QLoRA |
| `service.py` | 45,934 B | `VNText2SQLService` (dùng chung FastAPI & legacy server): chế độ duyệt 2 bước HITL (`PendingSQLPlan`), audit SQLite (`query_audit.sqlite3`), tự động chọn model Ollama |
| `api.py` | 4,181 B | Ứng dụng FastAPI độc lập (`/api/health`, `/api/schema`, `/api/schema/join-path`, `/api/chat`, `/api/sql/run`, ...) |
| `__init__.py` | 3,857 B | Export công khai của gói `vn_text2sql` |

---

## 3. Các Cấu hình Baseline (`B0..B5`, `B5_plus`, QLoRA `v1–v3`)

### 3.1. Bậc thang Ablation trong `pipeline.py` (`ABLATION_PRESETS`)

| Preset | Safety Guard | Few-Shot (`k=4`) | Schema RAG (`k=10`) + FK | Glossary + ValueLink | AST Guard | EXPLAIN Repair (`max=2`) | Decomposed Plan / Empty Repair / Voting (`k=3`) |
|---|:---:|:---:|:---:|:---:|:---:|:---:|:---:|
| `B0` | ✗ | ✗ | ✗ (full 68 bảng) | ✗ | ✗ | ✗ | ✗ |
| `B1` | ✗ | ✓ | ✗ | ✗ | ✗ | ✗ | ✗ |
| `B2` | ✗ | ✓ | ✓ | ✗ | ✗ | ✗ | ✗ |
| `B3` | ✗ | ✓ | ✓ | ✓ | ✗ | ✗ | ✗ |
| `B4` | ✓ | ✓ | ✓ | ✓ | ✓ | ✗ | ✗ |
| **`B5` (Chuẩn cục bộ)** | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✗ |
| `B5_PLUS` | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ (`temp=0.4`, bị từ chối mặc định cho 3B) |

### 3.2. Các nhánh QLoRA đã thực nghiệm (trên Tesla T4 16 GB NF4)

| Nhánh | Base Model | Dữ liệu huấn luyện | Cấu hình chính | Artifact kết quả | Ghi chú |
|---|---|---|---|---|---|
| `7B B6` (v1 đơn miền) | `Qwen2.5-Coder-7B-Instruct` | `train_qlora.jsonl` (`235` mẫu) | `r=16, alpha=32, 2 epochs` | `ablation_Qwen_Qwen2.5-Coder-7B-Instruct_test.json` | Giảm Strict EX `45.45% -> 34.85%` (quá khớp đơn miền) |
| `7B B6_mixed_v2` (v2 đa miền) | `Qwen2.5-Coder-7B-Instruct` | `train_mixed_qlora.jsonl` (`1.703` mẫu, gồm `750` MultiSpider-VI train + `953` retail/repair/FS/MT) | Dual-mode completion-only loss, seed `42` | `eval_vn_retailsql_tier123_7b_v3_test.json` | **Thăm dò** (`60.61%` Strict EX, `p_Holm=0.1172` vs `B5_plus`, `1` seed) |
| `3B B6_direct` (v3 đa miền) | `Qwen2.5-Coder-3B-Instruct` | `train_mixed_qlora.jsonl` (`1.703` mẫu) | `r=32, alpha=64, bs=2x8, lr=1.5e-4, 2 epochs, eval_loss=0.1153` | `eval_vn_retailsql_tier123_3b_test.json` | Đạt `43.94%` Strict EX (NF4 trên T4), chưa xuất được GGUF do xung đột `torchao==0.10.0` |

---

## 4. Kiểm chứng Số liệu Baseline từ Artifacts Thực tế

Toàn bộ con số dưới đây được trích xuất trực tiếp từ các tệp JSON trong `experiments/vn_retailsql/` (không chỉnh sửa để khớp thủ công):

### 4.1. Bảng đối chiếu mốc chính (`test.json` `n=78 / 66 SQL` & `holdout_unseen.json` `n=48 / 40 SQL`)

| Cấu hình & Mô hình | Tập đánh giá | Overall (%) | **Strict EX (%)** | SubtableEX (%) | EM (%) | **Valid SQL (%)** | Exec Viol (%) | P50 (ms) | Tệp nguồn xác minh |
|---|---|---:|---:|---:|---:|---:|---:|---:|---|
| **`3B B5` (Mốc chính 3B)** | `test.json` | `47.44` | **`37.88`** | `43.94` | `10.61` | **`93.94`** | `0.00` | `9,078.4` | `eval_regression_test78_3b_upgraded.json` |
| `3B B5_plus` | `test.json` | `44.87` | `34.85` | `39.39` | `6.06` | `89.39` | `0.00` | `16,080.0` | `eval_regression_test78_3b_upgraded.json` |
| **`3B B5` (Mốc tổng quát 3B)** | `holdout_unseen.json` | `52.08` | **`47.50`** | `55.00` | `10.00` | `95.00` | `0.00` | `8,660.7` | `eval_holdout_unseen_3b.json` |
| `3B B5_plus` | `holdout_unseen.json` | `50.00` | `45.00` | `50.00` | `10.00` | `87.50` | `0.00` | `16,432.6` | `eval_holdout_unseen_3b.json` |
| `3B QLoRA v3 B6_direct` (NF4) | `test.json` | `52.56` | `43.94` | `60.61` | `27.27` | `83.33` | `0.00` | `13,385.6` | `eval_vn_retailsql_tier123_3b_test.json` |
| `1.5B B5` | `test.json` | `33.33` | `21.21` | — | `6.06` | `90.91` | `0.00` | `1,914.0` | `ablation_qwen2.5_1.5b_test.json` |
| `1.5B B5` | `holdout_unseen.json` | `25.00` | `15.00` | `20.00` | `5.00` | `75.00` | `0.00` | `4,706.8` | `eval_holdout_unseen_1_5b.json` |
| **`7B B5` (Mốc chính 7B)** | `test.json` | `53.85` | **`45.45`** | — | `9.09` | **`89.39`** | `0.00` | `4,135.7` | `ablation_Qwen_Qwen2.5-Coder-7B-Instruct_test.json` |
| `7B B5_plus` (v3 re-run) | `test.json` | `55.13` | `46.97` | `57.58` | `6.06` | `96.97` | `0.00` | `24,848.2` | `eval_vn_retailsql_tier123_7b_v3_test.json` |
| **`7B B6_mixed_v2` (Thăm dò)** | `test.json` | **`66.67`** | **`60.61`** | `69.70` | `37.88` | `92.42` | `0.00` | `35,616.2` | `eval_vn_retailsql_tier123_7b_v3_test.json` |
| `7B B6_mixed_v2_fs` | `test.json` | `57.69` | `50.00` | `65.15` | `30.30` | `92.42` | `0.00` | `45,380.7` | `eval_vn_retailsql_tier123_7b_v3_test.json` |

> **Xác nhận:** Toàn bộ `7/7` mốc tham chiếu trong Prompt 0 (`37.88%`, `93.94%`, `47.50%`, `45.45%`, `89.39%`, `60.61%`, `66.67%`) **khớp chính xác 100%** với tệp JSON gốc trong repository.

### 4.2. Các chỉ số nền bổ sung (Development, RAG, Empty-Result, Robustness, Security, MultiSpider-VI)

| Hạng mục | Số liệu xác minh từ JSON gốc | Tệp nguồn |
|---|---|---|
| **Development `val.json` (`n=79 / 69 SQL`, 3B B5)** | Baseline: `48.10%` Overall / `40.58%` Strict EX / `95.65%` Valid SQL → Improved (hiện tại): **`59.49%` Overall / `53.62%` Strict EX / `97.10%` Valid SQL** (`9-0`, `p=0.00390625`) | `val_comparison_summary.json` |
| **Hybrid Schema RAG `R3/R4` (`k=8`)** | Table Recall: `val` **`96.59%`** (full cov `89.86%`), `test` **`97.73%`** (full cov `95.45%`), `holdout` **`98.75%`** (full cov `97.50%`) | `rq1_baselines_and_selective_answering.json` |
| **Selective Answering (`B11`, không rò rỉ)** | `val`: AURC `0.3508` (random `0.4638`); `test`: AURC `0.5415` (`0.5359` với table agree, random `0.6212`); `holdout`: AURC `0.3611` (random `0.5250`) | `rq1_baselines_and_selective_answering.json` |
| **Valid Empty Diagnostic (`n=20`)** | `3B B5`: **`11/20 (55.0%)`**, `0` over-repair; `3B B5_PLUS`: `6/20 (30.0%)`, `6` over-repair; `1.5B B5`: `8/20 (40.0%)` | `eval_valid_empty_diagnostic.json` |
| **Độ bền tiếng Việt (`B9`, `3B B5`, `n=20`)** | Canonical: `50.0%` (`10/20`) → Không dấu: `35.0%` (`-15.0 pp`), Viết tắt/lóng: `35.0%` (`-15.0 pp`), Lỗi chính tả: `35.0%` (`-15.0 pp`); trong khi `R4` giữ `98.75%` không dấu | `b1_b2_b9_b10_rigor_results.json` |
| **Độ trễ lặp 5 lần (`B10`, `3B`)** | Cold first: `8,707.3 ms`; Warm `P50=807.5 ms` (`IQR=424.1 ms`, `P95=6,658.7 ms`) | `b1_b2_b9_b10_rigor_results.json` |
| **AST Mutation (`89` SQL lỗi) & FP Audit** | Exact recall **`75.28%`** (`67/89`), Any-rule **`78.65%`** (`70/89`), FN **`21.35%`** (`19/89`); **0/60** FP sau đóng băng (`holdout` 40 + `valid_empty` 20) và **0/410** trên toàn tập chuẩn | `ast_mutation_and_security_audit.json` |
| **PG RBAC (`retail_chat_reader`) & Layer 1** | Chặn **`5/5`** cột nhạy cảm (`SELECT col`, `SELECT *`, CTE alias) và **`15/17`** đối tượng cấm khi bỏ qua AST; Layer 1 bắt `43/60` (`71.67%`) paraphrase | `ast_mutation_and_security_audit.json` |
| **MultiSpider-VI (`7B`)** | `n=100`: `B5_plus_zs` `75.0%`, `B6_mixed_v2_plus_zs` `77.0%`; `n=1.000` (`B5_zs`): **`65.30%`** (`653/1.000`, 20 CSDL SQLite) | `eval_multispider_vi_100_tier123_7b_v2.json`, `eval_multispider_vi_1000_...json` |

### 4.3. Khoảng trống dữ liệu baseline cần bổ sung trước/trong v2 (Không có sẵn ở v1)

1. **Nhánh `7B B5` chưa có kết quả baseline trên `val.json`, `holdout_unseen.json`, và `valid_empty_diagnostic.json`.** (Mới có `test.json` chạy bằng 4-bit NF4 trên T4). Cần đo `7B B5` trên `val.json` (và `valid_empty`) ở Tuần 1 theo đúng giao thức trước khi nâng cấp.
2. **Đa seed cho QLoRA:** Các kết quả QLoRA `7B v2` và `3B v3` mới chạy **1 seed (`42`)** nên chưa đủ lực thống kê sau hiệu chỉnh Holm–Bonferroni (`p_Holm = 0.1172`).

---

## 5. Điểm yếu Kỹ thuật & Bảo mật Đã Xác nhận (Đầu vào trực tiếp cho v2)

1. **Phân tích 32 lỗi còn lại của `3B Improved B5` trên `val.json` (`docs/TEXT2SQL_ERROR_ANALYSIS.md`):**
   - `~11/32` (`34%`): sai ngữ nghĩa cột/công thức (ví dụ `SUM(r.quantity * r.net)` nhân đúp vì `r.net` đã là thành tiền; `SUM` thừa trên `daily_cash`).
   - `~9/32` (`28%`): lệch cột chiếu phụ (`projection mismatch` — thiếu `account_code`, `reserved`, `s.name`, hoặc `ORDER BY`).
   - `7/32` (`22%`): truy vấn CTE / Window Function (`subquery_cte_window` chỉ đạt `2/9 = 22.2%`).
   - `5/32` (`16%`): nhầm bảng đồng nghĩa hoặc đường nối đa bước (ví dụ `supplier_invoices -> goods_receipts -> purchase_orders -> suppliers`).
2. **Lỗ hổng AST Mutation (`ast_mutation_and_security_audit.json`):**
   - **`RelTrap 2 (QH2 Fan-out trap): 0/5 (0.0%)`** — chưa bắt được các phép JOIN trực tiếp cha–con 1-nhiều (`orders -> invoices -> returns/invoice_items`, `purchase_orders -> goods_receipts`) gây nhân bản dòng trước `SUM()`.
   - **`Rule 12 (Event-time join): 2/5 exact (40.0%)`**; **`Rule 1 (Month range): 4/7 (57.1%)`**; **`Rule 2/4/8/14: 3/5 (60.0%)`**.
3. **2 khoảng hở bảo mật RBAC không chứa PII (`e1_db_rbac_proof`):**
   - `dashboard_cache.rollup_state` và `simulation.dataset` chưa bị `REVOKE SELECT` đối với `retail_chat_reader` ở tầng PostgreSQL (hiện mới bị chặn ở tầng AST).
4. **Ngoại lệ view chậm (`pcost_sensitivity_audit.json`):**
   - `finance.receivables` thực thi nhanh (`46.7 ms`) nhưng đang nằm trong `SLOW_VIEW_PENALTIES = -3.0` cùng 6 view chậm `12–15 s`.
5. **Xuất GGUF cho 3B QLoRA v3:**
   - Notebook Kaggle V5 bị chặn bước gộp/xuất GGUF do xung đột `torchao==0.10.0 < 0.16.0`.

---

## 6. Entry Points, Phụ thuộc & Khả năng Tái lập Hiện tại trên Máy cục bộ

### 6.1. Entry points chính

| Mục đích | Lệnh / Điểm vào |
|---|---|
| Kiểm thử tự động toàn bộ baseline | `python -m pytest tests_vn_text2sql/ -q` |
| Web hợp nhất (Chủ DN + Kỹ sư SQL, cổng `8765`) | `python scripts/start_analytics.py` (hoặc `start-analytics.bat` — lưu ý file `.bat` đang ưu tiên `py -3.14` / `.venv`) |
| Web Text2SQL độc lập (FastAPI, cổng `8780`) | `python scripts/vn_text2sql/start_text2sql_web.py` |
| Chạy ablation `B0..B5` (cần Ollama) | `python scripts/vn_text2sql/run_ablation.py --split val --model qwen2.5-coder:3b --configs B5` |
| Chạy đánh giá `valid_empty` | `python scripts/vn_text2sql/eval_valid_empty_benchmark.py` |
| Chạy kiểm toán AST Mutation + PG RBAC | `python scripts/vn_text2sql/run_ast_mutation_and_security_audit.py` |
| Chạy đối chứng RAG + Selective Answering | `python scripts/vn_text2sql/run_retrieval_baselines_and_selective.py` |

### 6.2. Kiểm chứng khả năng tái lập thực tế (`2026-12-20`)

| Thành phần môi trường | Trạng thái đo thực tế | Ghi chú cho tái lập `3B B5` & `7B B5` |
|---|---|---|
| **Python & Thư viện khóa** | **SẴN SÀNG** — `Python 3.12.9`, `psycopg 3.3.8`, `sqlglot 30.27.0`, `sklearn 1.9.1`, `scipy 1.18.1`, `torch 2.15.0+cpu`, `fastapi 0.168.3`, `pydantic 2.14.4`, `pytest 9.2.0` | Thiếu `pyyaml` (chỉ cần nếu v2 dùng cấu hình YAML). |
| **PostgreSQL 18.7 & CSDL `twin`** | **SẴN SÀNG** — `twin` (`52 GB` trên đĩa gồm index + toàn bộ 66 bảng, `97` FK, `312` quyền cột cho `retail_chat_reader`, mốc `2026-12-19 16:11:47+07`) | Đã kiểm chứng sống qua toàn bộ bộ test. |
| **Bộ kiểm thử baseline** | **ĐẠT `143/143 PASS`** (`0` fail, `0` skip, `95.83s`) | Chạy `python -m pytest tests_vn_text2sql/ -q` ngày `2026-12-20`. |
| **GPU cục bộ** | **NÂNG CẤP** — `NVIDIA GeForce RTX 4060` (`8,188 MiB` VRAM, driver `596.49`) | Mạnh gấp đôi GTX 1650 `4 GB` trước đây: đủ chạy **cả `3B` và `7B` Q4_K_M cục bộ** qua Ollama! |
| **Ollama & Model weights** | **CHƯA CÀI ĐẶT** (`ollama.exe` không có trên máy) | **Điều kiện tiên quyết để chạy lại `3B B5` / `7B B5` cục bộ:** cài Ollama, sau đó `ollama pull qwen2.5-coder:3b` và `ollama pull qwen2.5-coder:7b`. *(Lưu ý: `7B` gốc chạy 4-bit NF4 trên T4; cần ghi rõ khác biệt quantization GGUF Q4_K_M vs NF4 khi đối chiếu.)* |
| **Git Repository (`.git`)** | **CHƯA KHỞI TẠO** (`Has .git: False` do tải bằng GitHub ZIP) | Cần gắn `.git` và tạo tag đóng băng `v1-baseline-frozen` theo hướng dẫn ở `docs/BASELINE_MANIFEST.md` trước khi bắt đầu Task 1. |
