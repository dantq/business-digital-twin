# Business-Aware Hybrid RAG v2 Benchmark (`val.json`, `k=10`, `n=69` SQL)

| Cấu hình | Table Recall (%) | Full Coverage (%) | Join Path Acc (%) | Table F1 (%) | Avg Context (chars) | Pitfall Trigger (%) |
|---|---:|---:|---:|---:|---:|---:|
| **Baseline v1 `R4`** | 98.19 | 97.10 (67/69) | 95.56 | 31.85 | 903.4 | — |
| `v2_full` | 98.19 | 97.10 (67/69) | 95.56 | 31.85 | 2112.8 | 100.00 |
| `v2_no_semantic` | 98.19 | 97.10 (67/69) | 95.56 | 31.85 | 2102.0 | 98.55 |
| `v2_no_business` | 97.46 | 95.65 (66/69) | 93.33 | 31.61 | 1825.4 | 100.00 |
| `v2_no_value` | 98.19 | 97.10 (67/69) | 95.56 | 31.85 | 2089.3 | 100.00 |
| `v2_no_join_scoring` | 98.19 | 95.65 (66/69) | 93.33 | 31.85 | 1098.7 | 100.00 |
| `v2_no_column_pitfalls` | 98.19 | 97.10 (67/69) | 95.56 | 31.85 | 1616.2 | 0.00 |
