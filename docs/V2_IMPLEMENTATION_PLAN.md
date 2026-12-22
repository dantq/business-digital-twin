# Kế hoạch Triển khai VN-Text2SQL v2 (Hiệu chuẩn theo Repository Thực tế)

**Tên phiên bản:** `VN-Text2SQL v2 — Error-Driven Business-Aware Retrieval & Execution-Guided Generation`  
**Nguyên tắc tối thượng:** Bảo toàn tuyệt đối baseline v1 (`src/vn_text2sql/`, `ABLATION_PRESETS["B0".."B5"]`, `tests_vn_text2sql/` `143/143 PASS`, và các tập đánh giá đã đóng băng trong `docs/BASELINE_MANIFEST.md`). Mọi cải tiến phát triển trong không gian tên mới `src/vn_text2sql/v2/` và cấu hình preset tách biệt (`V2_*`), đánh giá song song hai nhánh **`3B`** và **`7B`** trên cùng giao thức.

---

## 1. Điều chỉnh Cốt lõi so với Khung Kế hoạch Tổng quát (Dựa trên Bằng chứng Repo)

Đối chiếu kế hoạch 8 tuần với mã nguồn thực tế (`docs/BASELINE_AUDIT.md`) và phân tích lỗi `val.json` (`docs/TEXT2SQL_ERROR_ANALYSIS.md`) chỉ ra **5 hiệu chỉnh bắt buộc** để tránh làm lại hạ tầng đã có và tránh dẫm lên các cấu hình đã bị bác bỏ ở v1:

1. **Không tạo cây thư mục `src/analyzer/`, `src/retrieval/`, `src/planning/` song song:**
   - Gói `src/vn_text2sql/` đã chứa sẵn `intent_analyzer.py`, `retriever.py`, `fk_graph.py`, `glossary.py`, `ast_guard.py`, `executor.py`, `pipeline.py`, `evaluator.py`.
   - **Kiến trúc đích thực tế:** Giữ nguyên toàn bộ module v1 ở `src/vn_text2sql/*.py` làm baseline bất biến; đặt các thành phần mở rộng v2 trong **`src/vn_text2sql/v2/`** và file cấu hình thí nghiệm trong **`configs/v2/`** để tái sử dụng `SchemaCatalog`, `ForeignKeyGraph`, `ReadOnlyExecutor`, và không phá vỡ `src/retail_app/` hay `143` bài test hiện có.
2. **Không dùng LLM JSON Query Plan 2 pha mặc định cho `3B` chưa fine-tune:**
   - `B5_plus` (`use_decomposed_plan=True`, `self_consistency_k=3`) đã được thử nghiệm trong `pipeline.py` và làm **tụt `3B` trên `val` (`59.49% -> 51.90%`, `7` hồi quy)** và **tụt `valid_empty` (`11/20 -> 6/20`)**.
   - **Giải pháp v2:** Tách 2 chế độ Query Plan:
     - **`3B` (mặc định):** `Deterministic Pre-Plan` bằng Python (rút trích từ `intent_analyzer` + `glossary` + `EntityValueLinker` + `fk_graph`) làm ràng buộc đầu vào 1 lượt + kiểm tra hậu kiểm `Plan-SQL Consistency` bằng SQLGlot AST.
     - **`7B` (và `3B` sau fine-tune):** Thử nghiệm `LLM Structured JSON Query Plan` (Pydantic validation) có đối chứng trực tiếp trên `val.json`.
3. **Đổi trọng tâm Tuần 2 từ Vector Schema RAG sang Column-Level Grounding & Fan-Out Prevention:**
   - `HybridSchemaRetriever` (`R3/R4`) đã đạt **`96.59%` (`val`) / `97.73%` (`test`) / `98.75%` (`holdout`)** Table Recall — dư địa cải thiện ở cấp bảng chỉ còn `~1–2%`.
   - Ngược lại, `32` lỗi còn lại trên `val` và kiểm toán đột biến AST cho thấy biên lợi ích thực nằm ở:
     - **Column-level anti-pitfall hints** (`r.net` đã là thành tiền, không nhân đúp `r.quantity * r.net`; tránh `SUM` thừa trên bảng đã tổng hợp `daily_cash`; phân biệt `units` vs `sold_units`).
     - **Explicit Multi-Hop Join Hints** trong prompt (chuỗi `supplier_invoices -> goods_receipts -> purchase_orders -> suppliers`).
     - **Vá lỗ hổng `QH2` Fan-Out JOIN (`0/5` trên mutation audit)** trong bộ kiểm tra ngữ nghĩa AST v2 (phát hiện JOIN cha–con 1-nhiều trước `SUM`/`COUNT` trên bảng cha).
     - **Khép kín RBAC PG:** bổ sung `REVOKE SELECT` cho `retail_chat_reader` trên `dashboard_cache.rollup_state` và `simulation.dataset` (`15/17 -> 17/17`).
4. **Cải thiện `valid_empty` (`55% -> >= 80%`) bằng Plan-SQL Filter Consistency, không sửa mù khi 0 dòng:**
   - Ở `3B B5`, `use_empty_result_repair` vốn đã tắt (`False`). `9/20` lỗi trên `valid_empty_diagnostic.json` đến từ việc mô hình viết sai điều kiện lọc/bảng ngay từ lượt đầu. `Result Verifier` v2 phải giữ nguyên quy tắc **không sửa SQL chỉ vì trả 0 dòng**, đồng thời kiểm tra điều kiện lọc thời gian/thực thể có bị rơi so với Pre-Plan hay không.
5. **Tận dụng phần cứng RTX 4060 `8 GB` VRAM & gỡ lỗi xuất GGUF sớm:**
   - Máy hiện tại có `RTX 4060 (8,188 MiB)` — đủ chạy **cả `qwen2.5-coder:3b` và `qwen2.5-coder:7b` (`Q4_K_M`)** cục bộ qua Ollama sau khi cài Ollama.
   - Với `3B` để đạt mục tiêu `Strict EX >= 50%` trên `test.json`, cần xử lý cụm lỗi `subquery_cte_window` (`22.2%`), độ bền tiếng Việt không dấu (`-15 pp` ở `B9`), và gỡ nút thắt xuất GGUF (`llama.cpp` convert LoRA thay vì phụ thuộc `torchao==0.10.0`).
   - Với `7B QLoRA`, bắt buộc chạy **tối thiểu 2–3 seeds** để kiểm chứng ý nghĩa thống kê (`p_Holm < 0.05`).

---

## 2. Cấu trúc Module Mở rộng Đề xuất (Gắn trực tiếp vào Repo hiện tại)

```text
business-digital-twin/
├── configs/
│   ├── baseline/                       # Tham chiếu bất biến tương ứng ABLATION_PRESETS
│   │   ├── 3b_b5.json
│   │   └── 7b_b5.json
│   └── v2/                             # Tham số cấu hình tách rời (không hardcode)
│       ├── retrieval_v2.json
│       ├── planner_v2.json
│       ├── repair_v2.json
│       └── evaluation_v2.json
├── src/vn_text2sql/
│   ├── *.py                            # [ĐÓNG BĂNG] 18 module baseline v1
│   ├── metadata/                       # [ĐÓNG BĂNG] schema_catalog, fk_graph, business_glossary v1
│   └── v2/                             # [MỚI] Các thành phần VN-Text2SQL v2
│       ├── __init__.py
│       ├── contracts.py                # Pydantic models: QueryPlan, RetrievalContextV2, GenerationResult, VerificationResult
│       ├── error_classifier.py         # Taxonomy 12 nhóm lỗi + JSONL trace logger (không lưu PII)
│       ├── knowledge_v2.py             # Business rules verified + column anti-pitfalls + temporal rules
│       ├── retrieval_v2.py             # Bao bọc HybridSchemaRetriever + multi-hop join path scoring + context ranker
│       ├── query_planner.py            # Deterministic Pre-Plan (3B) + LLM JSON Plan (7B) + Plan Validator
│       ├── plan_sql_consistency.py     # Kiểm tra SQLGlot AST đối chiếu QueryPlan (GROUP BY, LIMIT, filters, projection)
│       ├── fanout_guard.py             # Phát hiện fan-out JOIN 1-nhiều (vá lỗ hổng QH2 0/5)
│       ├── repair_v2.py                # Sửa lỗi phân loại theo nguyên nhân (schema/join/aggregation/temporal), max 2 vòng
│       ├── result_verifier.py          # Kiểm chứng kết quả & phân biệt valid empty / NULL / 0 / sai điều kiện lọc
│       └── pipeline_v2.py              # Pipeline v2 lắp ghép mô-đun (tắt/bật từng khối cho E0..E7)
├── scripts/vn_text2sql/
│   ├── verify_baseline_freeze.py       # Kiểm tra SHA-256 trước mọi lần chạy thực nghiệm
│   ├── run_error_analysis_v2.py        # Chạy phân loại lỗi trên val.json cho cả 3B và 7B
│   ├── run_v2_ablation.py              # Chạy đối chứng E0..E7 trên val.json, sau đó khóa chạy 1 lần test/holdout
│   └── export_qlora_gguf.py            # Quy trình merge + convert GGUF sạch không vướng torchao
├── experiments/vn_retailsql_v2/        # Nơi lưu riêng kết quả v2 (tuyệt đối không ghi đè experiments/vn_retailsql/)
└── tests_vn_text2sql/
    ├── test_stage*.py ...              # [ĐÓNG BĂNG] 143 test baseline phải luôn PASS
    └── test_v2_*.py                    # Unit/integration/security tests cho từng module v2
```

---

## 3. Lộ trình 8 Tuần Hiệu chuẩn & Điều kiện Qua cổng (Stage Gates)

### Điều kiện tiên quyết (Ngày 0 — trước khi chạy Tuần 1)
1. Thực hiện gắn `.git` + tạo tag `v1-baseline-frozen` và nhánh `v2/error-driven-upgrade` theo `docs/BASELINE_MANIFEST.md`.
2. Cài đặt **Ollama** trên Windows và tải `qwen2.5-coder:3b` + `qwen2.5-coder:7b` (trên `RTX 4060 8 GB`); cài thêm `pyyaml` nếu cần YAML.

### Chi tiết từng tuần

| Tuần | Mục tiêu trọng tâm | Công việc cụ thể | Cổng kiểm soát (Gate) |
|---|---|---|---|
| **Tuần 1** | **Khóa Baseline & Error Analysis (3B + 7B trên `val.json`)** | Viết `verify_baseline_freeze.py`, `src/vn_text2sql/v2/error_classifier.py`, `run_error_analysis_v2.py`. Chạy baseline `3B B5` và `7B B5` trên `val.json` (`n=79`) và `valid_empty_diagnostic.json` (`n=20`) để khóa điểm gốc `7B` còn thiếu. Phân loại 12 nhóm lỗi độc lập cho 3B và 7B. | `143/143` test PASS; có báo cáo lỗi `val` đầy đủ cho cả `3B` và `7B`; chốt Top-3 nhóm lỗi ưu tiên. |
| **Tuần 2** | **Column Grounding, Multi-Hop Join & Fan-Out Guard (`E1–E2`)** | Bổ sung `knowledge_v2.py` (column anti-pitfalls verified + temporal rules), `retrieval_v2.py` (join path scoring + hướng dẫn nối đa bước tường minh), `fanout_guard.py` (vá `QH2` fan-out từ `0/5 -> >= 4/5` với `0` FP trên `410` gold SQL). Bổ sung script `REVOKE` 2 bảng RBAC (`rollup_state`, `simulation.dataset`). | Table Recall `>=` baseline (`val 96.59%`), `0/410` FP AST, `QH2 >= 4/5`, `17/17` PG RBAC. |
| **Tuần 3** | **Structured Query Plan & Plan-SQL Consistency (`E3–E4`)** | Xây `contracts.py` (Pydantic), `query_planner.py` (Pre-Plan tất định cho 3B; tùy chọn LLM JSON Plan cho 7B), `plan_sql_consistency.py` (kiểm tra `GROUP BY`, `LIMIT`, cột định danh chiếu ra, phạm vi thời gian, bộ lọc bắt buộc bằng SQLGlot AST — không dùng regex). Thêm bước chuẩn hóa câu hỏi tiếng Việt không dấu/viết tắt trước LLM (khắc phục suy giảm `-15 pp` ở `B9`). | Plan Validity `>= 95%` trên `val`; `Strict EX` `val` tăng và không tụt `multiturn_dialogue`. |
| **Tuần 4** | **Execution-Guided Repair v2 & Result Verifier (`E5–E7`)** | Xây `repair_v2.py` (chiến lược sửa theo loại lỗi: `schema / join / fanout / aggregation / temporal`, tối đa `2` vòng, bắt buộc chạy lại AST + Permission sau mọi vòng sửa) và `result_verifier.py` (phân biệt 0 dòng hợp lệ / NULL / tổng = 0 / thiếu filter; cấm sửa mù vì 0 dòng). Tích hợp `Selective Answering` v2. | `Exec Viol = 0%`; `valid_empty` tăng so với `55%` (mục tiêu `>= 80%`); toàn bộ security & unit tests PASS. |
| **Tuần 5** | **Dataset v2 (`D1/D2/D3`) & Huấn luyện QLoRA `3B` + Xuất GGUF** | Xây `D1` (clean cân bằng), `D2` (tập trung lỗi `val`: CTE/Window, multi-hop JOIN, projection chuẩn, tiếng Việt không dấu/viết tắt), `D3` (business-aware). **100% nhãn vàng phải xác minh thực thi trên `twin`**, tuyệt đối không lấy từ `test`/`holdout`. Huấn luyện `Q1..Q3` cho `3B`, xuất GGUF sạch sang Ollama và chọn checkpoint tốt nhất trên `val`. | Có checkpoint `3B` QLoRA chạy thật trên Ollama cục bộ với `val Strict EX` vượt `Q0`. |
| **Tuần 6** | **Huấn luyện QLoRA `7B` (Đa Seed) & So sánh Cùng Giao thức** | Huấn luyện `Q5..Q7` cho `7B` theo đúng quy trình `3B`, chạy **≥ 2–3 seeds** cho cấu hình triển vọng nhất để kiểm chứng ổn định. Đo riêng zero-shot vs few-shot. | Có bảng so sánh công bằng `3B` vs `7B` trên cùng `val.json` (tách riêng ảnh hưởng pipeline vs model). |
| **Tuần 7** | **Ablation `E0..E7`, `M0..M7`, Kiểm định Thống kê & Khóa Cấu hình** | Chạy ablation đầy đủ trên `val.json`, tính McNemar + Holm–Bonferroni + Wilson 95% CI, kiểm tra độ bền `B9` và độ trễ lặp `B10`. Khóa tuyệt đối model, prompt, trọng số và ngưỡng. | Có `Model Selection Report`; đóng băng toàn bộ cấu hình v2 (không chỉnh thêm sau bước này). |
| **Tuần 8** | **Đánh giá Cuối 1 Lần trên Tập Khóa & Đóng gói Báo cáo** | Chạy **đúng 1 lần** trên `test.json` (`n=78`), `holdout_unseen.json` (`n=48`), `valid_empty_diagnostic.json` (`n=20`), và `MultiSpider-VI` (`n=100` / `1.000`). Chạy lại AST mutation (`89` SQL) + PG RBAC (`17/17`). Xuất bộ báo cáo cuối (`final_benchmark.md`, `model_comparison.csv`, `error_analysis.csv`, `statistical_tests.csv`, `reproducibility_manifest.json`). | Mọi kết quả tái lập được, có đầy đủ hash code/model/prompt/dataset, báo cáo trung thực cả ca không tăng hoặc suy giảm. |

---

## 4. Ma trận Thí nghiệm & Quy tắc Chấp nhận

- **Thí nghiệm kiến trúc (cố định checkpoint model):** `E0 (B5)` → `E1 (+Knowledge/Column Grounding)` → `E2 (+Join Path & Fan-Out Guard)` → `E3 (+Query Plan)` → `E4 (+Plan-SQL Consistency)` → `E5 (+Typed Repair)` → `E6 (+Result Verifier)` → `E7 (+Selective Answering)`.
- **Thí nghiệm mô hình (cố định pipeline):** `M0/M4 (Base B5)` vs `M1/M5 (QLoRA D1 + B5)` vs `M2/M6 (QLoRA D1+D2 + v2)` vs `M3/M7 (QLoRA D1+D2+D3 + v2)`.
- **Quy tắc loại bỏ cứng:**
  1. Loại mọi cấu hình có `Executed Safety Violation > 0%`.
  2. Loại cấu hình làm `Valid SQL` giảm mạnh hoặc làm tăng dương tính giả AST trên `410` SQL chuẩn.
  3. Loại cấu hình làm tụt `valid_empty` do sửa mù khi 0 dòng.
  4. Nếu hai cấu hình không khác biệt có ý nghĩa thống kê (`p_Holm >= 0.05`), ưu tiên cấu hình đơn giản hơn, độ trễ thấp hơn và dễ tái lập hơn.

---

## 5. Bước Tiếp theo Ngay sau Task 0

1. **Xác nhận & chạy lệnh Git freeze** (tạo tag `v1-baseline-frozen` + nhánh `v2/error-driven-upgrade`).
2. **Cài Ollama + tải `qwen2.5-coder:3b` & `qwen2.5-coder:7b`** (để mở khóa chạy thực nghiệm trực tiếp trên `RTX 4060 8 GB`).
3. **Bắt đầu Task 1 (`Error Analysis Framework`):** tạo `src/vn_text2sql/v2/error_classifier.py`, `scripts/vn_text2sql/run_error_analysis_v2.py` và bộ unit test, sau đó chạy phân tích lỗi trên `val.json` cho cả `3B B5` và `7B B5`.
