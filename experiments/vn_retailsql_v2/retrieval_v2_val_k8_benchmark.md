# Business-Aware Hybrid RAG v2 Benchmark (`val.json`, `k=8`, `n=69` SQL)

| Cấu hình | Table Recall (%) | Full Coverage (%) | Join Path Acc (%) | Table F1 (%) | Avg Context (chars) | Pitfall Trigger (%) |
|---|---:|---:|---:|---:|---:|---:|
| **Baseline v1 `R4`** | 96.59 | 89.86 (62/69) | 84.44 | 37.18 | 706.6 | — |
| `v2_full` | 97.83 | 95.65 (66/69) | 93.33 | 37.77 | 2012.2 | 98.55 |
| `v2_no_semantic` | 96.74 | 94.20 (65/69) | 91.11 | 37.24 | 2029.3 | 97.10 |
| `v2_no_business` | 95.87 | 88.41 (61/69) | 82.22 | 36.57 | 1687.3 | 100.00 |
| `v2_no_value` | 97.83 | 95.65 (66/69) | 93.33 | 37.77 | 1986.3 | 98.55 |
| `v2_no_join_scoring` | 96.23 | 89.86 (62/69) | 84.44 | 36.81 | 1020.1 | 100.00 |
| `v2_no_column_pitfalls` | 97.83 | 95.65 (66/69) | 93.33 | 37.77 | 1581.7 | 0.00 |
