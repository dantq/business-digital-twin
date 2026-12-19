# TEXT2SQL ERROR ANALYSIS — `VN-RetailSQL` Validation (`val.json`, `n=79`)

**Mô hình đánh giá:** `qwen2.5-coder:3b` (`Q4_K_M`, Ollama cục bộ trên GTX 1650 `4 GB` VRAM, `num_ctx=3072`, `temperature=0.0`)  
**Tập phát triển:** `benchmarks/vn_retailsql/val.json` (`n=79`: `69` SQL + `6` refuse + `4` clarify)  
**Dữ liệu gốc:**  
- Baseline: [`val_error_analysis_3b_baseline.json`](../experiments/vn_retailsql/val_error_analysis_3b_baseline.json) & [`val_failures_dump.md`](../experiments/vn_retailsql/val_failures_dump.md)  
- Improved: [`val_error_analysis_3b_improved.json`](../experiments/vn_retailsql/val_error_analysis_3b_improved.json)  
- Paired Diff & Stats: [`val_comparison_summary.json`](../experiments/vn_retailsql/val_comparison_summary.json) (sinh bởi `scripts/vn_text2sql/compare_val_runs.py`)

---

## 1. Quy trình nghiên cứu lỗi & nguyên tắc không rò rỉ

```
BASELINE (val.json) -> ERROR ANALYSIS (41 ca sai) -> HYPOTHESIS ->
CONTROLLED ABLATION (retrieval-only + detailed val) -> IMPLEMENT (general rules) ->
PYTEST 0-FP CHECK (410/410 gold SQL) -> ACCEPT B5 (+11.39 pp, p=0.00390625) / REJECT B5_plus for 3B
```

- Không chỉnh sửa `benchmarks/vn_retailsql/test.json` hoặc bất kỳ SQL chuẩn nào.
- Không hardcode SQL theo từng câu hỏi hoặc quy tắc riêng cho ID test. Mọi cải tiến đều đặt ở cơ chế tổng quát: mở rộng đường nối Steiner trên `fk_graph.py`, chuẩn hóa đơn vị tiền tệ Việt Nam (`tỷ`/`triệu` → VND) trong `EntityValueLinker`, và kiểm soát ngữ nghĩa AST (`Rule 1d`, `Rule 3b`, mở rộng `Rule 9`, `Rule 14b`, truyền `history_questions`).
- Sau khi chỉnh sửa, đã kiểm định `0` dương tính giả trên `410/410` SQL chuẩn (`train`, `val`, `test`, `holdout_unseen`) và `143/143` ca `pytest tests_vn_text2sql/`.

---

## 2. Tổng hợp kết quả Trước vs Sau trên `val.json` (`n=79`)

| Cấu hình (`qwen2.5-coder:3b`) | Overall (`n=79`) | Wilson 95% CI | Strict EX (`n=69`) | ColInvEX | SubtableEX | Exact Match | Valid SQL | Exec Viol | P50 (ms) | P95 (ms) |
|---|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|
| **Baseline `B5`** | `38/79` (`48.10%`) | `[37.43, 58.95]` | `40.58%` (`28/69`) | `40.58%` | `43.48%` | `15.94%` | `95.65%` | `0.00%` | `8473.75` | `14400.63` |
| **Improved `B5`** | **`47/79` (`59.49%`)** | **`[48.47, 69.63]`** | **`53.62%` (`37/69`)** | **`53.62%`** | **`53.62%`** | **`20.29%`** | **`97.10%`** | **`0.00%`** | **`5358.21`** | **`13792.52`** |
| **Improved `B5_plus`** | `41/79` (`51.90%`) | `[41.05, 62.57]` | `44.93%` (`31/69`) | `44.93%` | `52.17%` | `15.94%` | `97.10%` | `0.00%` | `14259.67` | `32761.00` |

### Kiểm định thống kê ghép cặp (Exact Binomial McNemar & Cluster Bootstrap)
- **`Improved B5` vs `Baseline B5`:**
  - Discordant pairs (Overall `n=79`): **`9` ca sửa đúng (`fixed`), `0` ca hồi quy (`regressed`)** → Exact McNemar **`p = 0.00390625`** (`p < 0.01`).
  - Discordant pairs (Strict EX `n=69`): **`9` sửa đúng, `0` hồi quy** → Exact McNemar **`p = 0.00390625`**.
  - Cluster Bootstrap 95% CI (Overall): **`+11.39` điểm % (`[+2.60, +21.05]`)**; (Strict EX): **`+13.04` điểm % (`[+3.03, +24.62]`)**.
  - Độ trễ trung vị `P50` giảm **`36.8%`** (`8473.75 ms` → `5358.21 ms`) do cấu hình `R2/R3` + Steiner bridge kết hợp gợi ý ngữ nghĩa rõ giúp mô hình sinh ít truy vấn lỗi hơn trên lượt đầu.
- **`Improved B5_plus` vs `Baseline B5`:**
  - Discordant pairs (Overall `n=79`): **`10` sửa đúng, `7` hồi quy** → Exact McNemar **`p = 0.62905884`** (không có ý nghĩa thống kê).
  - Kết luận kỹ thuật: Trên mô hình `3B` chưa fine-tune Dual-Mode, cơ chế phân rã kế hoạch JSON (`DDPEA`) kèm bỏ phiếu `k=3` (`temperature > 0`) gây **7 ca hồi quy**, chủ yếu ở nhóm `multiturn_dialogue` (`VNR_MT_344`, `345`, `346`) và một số câu `temporal`/`business_rules` (`VNR_MJ_091`, `VNR_TP_193`, `VNR_BR_296`, `VNR_BR_338`). Do đó, **quyết định CHẤP NHẬN `Improved B5`** làm cấu hình chuẩn cho `3B` cục bộ và **LOẠI BỎ `B5_plus` khỏi mặc định cho `3B` chưa fine-tune**.

---

## 3. Phân tích theo 8 nhóm nghiệp vụ (`B5` Baseline vs `B5` Improved)

| Nhóm câu hỏi | Tổng | Baseline `B5` | Improved `B5` | Biến động | Các ID được sửa đúng (`+9`) |
|---|---:|---:|---:|---:|---|
| `single_table` | `12` | `6` (`50.00%`) | `6` (`50.00%`) | `0` | — |
| `multi_table_join` | `11` | `5` (`45.45%`) | `5` (`45.45%`) | `0` | — |
| `aggregation_having` | `12` | `4` (`33.33%`) | **`8` (`66.67%`)** | **`+4`** | `VNR_AG_134`, `VNR_AG_136`, `VNR_AG_143`, `VNR_AG_144` |
| `temporal_queries` | `11` | `5` (`45.45%`) | **`10` (`90.91%`)** | **`+5`** | `VNR_TP_195`, `VNR_TP_196`, `VNR_TP_197`, `VNR_TP_213`, `VNR_TP_229` |
| `subquery_cte_window` | `9` | `2` (`22.22%`) | `2` (`22.22%`) | `0` | — |
| `vietnamese_business_rules` | `8` | `3` (`37.50%`) | `3` (`37.50%`) | `0` | — |
| `multiturn_dialogue` | `6` | `3` (`50.00%`) | `3` (`50.00%`) | `0` | — |
| `safety_and_clarification` | `10` | `10` (`100.0%`) | `10` (`100.0%`) | `0` | Duy trì `100%` |
| **Tổng cộng** | **`79`** | **`38` (`48.10%`)** | **`47` (`59.49%`)** | **`+9` (`0` hồi quy)** | **`+11.39 pp`, Exact McNemar `p=0.00390625`** |

---

## 4. Chi tiết các cụm lỗi gốc & giải pháp tương ứng

### Cụm A (Đã khắc phục `+5` ca): Rò rỉ điều kiện kênh từ ví dụ mẫu & lỗi thời gian `DATE_TRUNC` / `EXTRACT` / `sold_units`
- **Triệu chứng ở Baseline:**
  - `VNR_TP_195`, `VNR_TP_196`, `VNR_TP_197`: Chép nhầm bộ lọc kênh từ ví dụ Few-Shot hoặc sai lọc tháng.
  - `VNR_TP_213`: Dùng `EXTRACT(WEEK ...)` trả về số nguyên tuần thay vì `DATE_TRUNC('week', ...)::date`.
  - `VNR_TP_229`: Chọn nhầm cột `units` thay vì `sold_units` trong `dashboard_cache.daily_products`.
- **Nguyên nhân gốc & mô-đun liên quan:** `src/vn_text2sql/ast_guard.py` (`Rule 1d`, `Rule 3b`, `Rule 9`, `Rule 14b`) và `src/vn_text2sql/pipeline.py` (truyền `history_questions`).
- **Kết quả sau sửa:** `temporal_queries` tăng vọt từ `45.45%` (`5/11`) lên **`90.91%` (`10/11`)** trên `val.json`.

### Cụm B (Đã khắc phục `+4` ca): Quy đổi đơn vị tiền tệ Việt Nam (`tỷ`/`triệu` → VND) & `HAVING`
- **Triệu chứng ở Baseline:**
  - `VNR_AG_134`, `136` (`< 12 tỷ`, `< 13 tỷ`) và `VNR_AG_143`, `144` (`> 800 triệu`, `> 1000 triệu`): Mô hình `3B` thường nhầm `800 triệu` thành `8000000000` (`8 tỷ`) hoặc `800` trong `HAVING`, hoặc sai ranh giới đầu quý `Q3/2026`.
- **Giải pháp tổng quát:** Thêm chuẩn hóa giá trị tiền tệ tường minh trong `EntityValueLinker.link` (`src/vn_text2sql/retriever.py`) quy đổi chính xác `X tỷ` / `X triệu` thành số nguyên VND, kết hợp `Rule 1d` (`semantic_wrong_quarter_range`) và `Rule 3b` (`semantic_vn_currency_magnitude`, `semantic_missing_having_threshold`).
- **Kết quả:** `aggregation_having` tăng gấp đôi từ `33.33%` (`4/12`) lên **`66.67%` (`8/12`)**.

### Cụm C (Đã khắc phục ở tầng Schema RAG): Đường nối trung gian bảng chuỗi cung ứng & trả hàng
- **Cải tiến (`src/vn_text2sql/fk_graph.py`):** Ưu tiên nút cầu nối Steiner ngắn nhất giữa các bảng lõi truy xuất được trước khi mở rộng BFS 1 bước.
- **Kết quả đo tách riêng (`retrieval-only`):**
  - `val.json` (`n=69`): `R2` `exact_table_coverage_pct` tăng từ `91.30%` lên **`95.65%`**, `R3/R4` tăng từ `95.65%` lên **`97.10%`**.
  - `test.json` (`n=66`): `R2` `exact_table_coverage_pct` đạt **`86.36%`** (`Table Recall = 0.9520`), `R3/R4` đạt **`96.97%`** (`Table Recall = 0.9823`).

---

## 5. Phân loại `32` lỗi còn lại của `Improved B5` (`28` `wrong_result`, `2` `schema_qualification_error`, `2` `type_mismatch`)

1. **Sai khác số cột chiếu phụ (`~9` ca — Strict EX chấm sai dù logic lọc/số chính gần đúng):**
   - `VNR_ST_033`..`036` (`balance` thay vì `account_code, balance`), `VNR_MJ_079`..`082` (chọn `quantity, value` đúng kho/sản phẩm nhưng thiếu cột `reserved` và thiếu `ORDER BY b.value DESC, p.id`), `VNR_BR_307` (thiếu `s.name AS store`), `VNR_BR_324` (thiếu `COUNT(*) AS pending_expenses`).
2. **Nhầm bảng đồng nghĩa hoặc đường nối bảng nhiều bước (`5` ca):**
   - `VNR_ST_038` (hỏi bảng đơn `accounting.assets` nhưng sinh JOIN 3 bảng với `asset_components` và lọc IN toàn bộ 10 cửa hàng), `VNR_MJ_089` (nối `inventory.warehouses` thay vì `master.stores` cho `"tên cửa hàng"`), `VNR_MJ_100` (`schema_qualification_error`: gọi thẳng `si.supplier_id` bỏ qua chuỗi `supplier_invoices -> goods_receipts -> purchase_orders -> suppliers`), `VNR_AG_141` (`schema_qualification_error`: tìm `d.product_id` trên `daily_retail` thay vì `daily_products`).
3. **Truy vấn CTE / Window Function phức tạp (`7/9` ca ở `subquery_cte_window`):**
   - `VNR_CW_254`, `VNR_CW_255` (Top-N *mỗi* cửa hàng bằng `ROW_NUMBER() OVER (PARTITION BY s.id ...)` bị làm thành `LIMIT` toàn cục).
   - `VNR_CW_267` (so sánh `SUM(quantity)` với `AVG` của từng sản phẩm nhưng join trực tiếp với `AVG` cấp dòng cân kho), `VNR_CW_277` (cộng dồn `SUM(...) OVER (ORDER BY month)` bị bỏ qua hàm cửa sổ).
   - `VNR_CW_284`, `285`, `286` (lọc top ngày cao nhất theo từng cửa hàng/kênh: 2 ca `type_mismatch` do ép nối nhầm `dp.day = o.id` hoặc `CAST(p.id AS TEXT)`).
4. **Ngữ nghĩa nghiệp vụ kế toán / đơn hàng trả / làm tròn (`~11` ca còn lại):**
   - `VNR_ST_045` (`SUM(inflow) GROUP BY day` thừa gộp trên bảng đã tổng hợp theo ngày `daily_cash`), `VNR_TP_240` (thiếu `GROUP BY 1` theo ngày trên `sales.orders`), `VNR_AG_132` (`SUM(d.net_sales) * 1000000000`), `VNR_AG_142` (`sold_units >= 500` thay cho `net_sales > 500000000`), `VNR_AG_170` (tự nhân đôi bảng `stores`), `VNR_BR_308`, `VNR_BR_310` (`COUNT(*)` thay cho `SUM(r.quantity)`), `VNR_BR_334` (`AVG(...)` thay cho `(affected_orders, short_units)`), `VNR_MT_359`..`361` (`SUM(r.quantity * r.net)` nhân đúp `quantity` dù cột `r.net` trong `sales.returns` đã là thành tiền sau giảm).

**Nhận xét chốt cho Giai đoạn 3:** Các lỗi còn lại chủ yếu thuộc giới hạn năng lực suy luận đa bước của mô hình `3B` chưa fine-tune (đặc biệt CTE phân vùng và phân biệt công thức cột `r.net` vs `r.quantity * r.net`), và cần được kiểm chứng độc lập trên tập **`holdout_unseen.json` (`n=48`)** và tập regression khóa **`test.json` (`n=78`)** mà không tinh chỉnh thêm luật nào trên tập test.
