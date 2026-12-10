# EXPERIMENT VALIDATION & REPRODUCIBILITY REPORT (V10)

**Generated:** 2026-12-10  
**Scope:** End-to-end verification of experimental design, data provenance, version lineage (`V5 → V10`), statistical validity, and SHA-256 reproducibility across all thesis tables and figures.

---

## 1. Experimental Lineage & Provenance Matrix (`V5 → V10`)

To eliminate ambiguity across iterative thesis revisions, every JSON evidence file in `docs/` is explicitly classified as **Active (V10)**, **Current (Inherited Verified)**, **Frozen Historical Baseline**, or **Superseded (Retained for Audit Trail)**:

| Experiment / Artifact | Origin | File (`docs/`) | Status at V10 | Verification & Role |
|---|---|---|---|---|
| **V10-A:** FreshRetailNet-50K economic sensitivity ($\pm 20\%$, `g=0`, `1×`) & Auto-Tiered FEFO (`7d/14d/21d/120d`) | **V10** | `EXPERIMENT-INVENTORY-SENSITIVITY-V10.json` | **Active (New)** | Verifies `resolve_fefo_cycle_policy` in `forecast.py` and economic robustness of closed-loop ordering on real demand |
| **V10-B:** UCI CLV bootstrap 95% CIs, $x=0$ vs $x\ge 1$ split, spend quartiles, MLE stability + Conformal `W1–W5` & NexCP | **V10** | `EXPERIMENT-CLV-CONFORMAL-DEEP-V10.json` | **Active (New)** | Aligns exact `589.82 GBP` UCI CLV, exposes $x=0$ / Gamma–Gamma limits, benchmarks Barber et al. (2023) NexCP |
| **V10-C:** Post-fix `MT_05` + `validate_sql_semantics` on frozen `V7-LOCKED` & full `250-Q` regression | **V10** | `EXPERIMENT-MULTITURN-V10.json` | **Active (New)** | Verifies root-cause fix (`39/40 → 40/40`, `7/8 → 8/8` chains) on untouched locked SHA-256 + `250-Q` zero regression |
| **V10-D:** Full `5,000`-request Pooled vs Unpooled same-day A/B concurrency matrix (`1–64` threads) | **V10** | `EXPERIMENT-LOAD-MATRIX-POOLED-V10.json` | **Active (New)** | Replaces `128`-req microbenchmark claim with full `5,000`-req `PgConnectionPool` production-server measurement |
| **V10 Manifest:** Release `thesis-v10-final-2026-12-10` | **V10** | `REPRODUCIBILITY-MANIFEST-V10.json` | **Active (New)** | SHA-256 hashes of all JSONs, PDF, Overleaf ZIP, Slides, docs, UI PNGs, and `src/retail_app/*.py` |
| **V9 Real-Data CLV:** UCI Online Retail II (`4,966` KH) & unified internal cutoff (`31/05/2026`) | V9 | `EXPERIMENT-CLV-UCI-V9.json` | **Current (Verified)** | Core UCI CLV & $p_{\text{GG}}$ scale-normalization study; extended by V10-B |
| **V9 Real-Demand Inventory:** Closed-loop FreshRetailNet-50K (`50` series) & `30`-seed `R=7` vs `R=14` | V9 | `EXPERIMENT-INVENTORY-REAL-DEMAND-V9.json` | **Current (Verified)** | Baseline closed-loop study & Empirical Base-Stock comparison; extended by V10-A |
| **V9 Conformal & cProfile Diagnostics:** Ljung–Box, cross-store $r$, `W3` refit collapse, `04/12` Wilson CIs, `cProfile` | V9 | `EXPERIMENT-CONFORMAL-DIAGNOSTICS-V9.json` | **Current (Verified)** | Retains Ljung–Box, `W3`, `04/12` cashflow reconciliation, and `cProfile` diagnosis; `128`-req pooling microbenchmark superseded by V10-D |
| **V7 Locked Multi-Turn Suite & Pre-Fix Results** | V7 | `BENCHMARK-MULTITURN-V7-LOCKED.json` & `EXPERIMENT-MULTITURN-RIGOR-V7.json` | **Frozen Baseline** | Untouched SHA-256 `b9e471ac9ec05284445978ea78e603f7530e55c6ce598b88238aedf66f3fdd92`; preserves pre-fix `39/40` (`7/8` chains) history |
| **V6 FreshRetailNet Rigor:** `1,504`-day hourly re-censoring, 5-window rolling-origin (`N=1,750`), 3 demand tiers (`150` series) | V6 | `EXPERIMENT-FRESHRETAILNET-RIGOR-V6.json` | **Current (Verified)** | Exact code unchanged; extended by V10-B `W1–W5` NexCP |
| **V6 Inventory Rigor:** `1,000`-scenario paired `CVaR`, `30`-seed 3-regime, FEFO `50–100%` & pack `6–48` | V6 | `EXPERIMENT-INVENTORY-RIGOR-V6.json` | **Current (Verified)** | Exact simulation tables (`Table 3.10–3.12`) |
| **V6 AI & Concurrency Baseline** | V6 | `EXPERIMENT-AI-SYSTEM-RIGOR-V6.json` | **Historical Baseline** | Preserves pre-V7 `S4` (`28/40`) and unpooled `5,000`-req matrix (`52.9–59.6 req/s`) for transparent before/after comparison |
| **V5 & Core Verification Suites** | V5 | `EXPERIMENT-SCIENTIFIC-UPGRADES-V5.json`, `EXPERIMENT-FRESHRETAILNET-50K.json`, `EXPERIMENT-UCI-ONLINE-RETAIL-II.json`, `EXPERIMENT-CHATBOT-50-HOLDOUT.json`, `EXPERIMENT-PHD-ABLATIONS.json`, `EXPERIMENT-WEB-CHATBOT-1500-STRESS.json`, `web-qa-comprehensive-report.json`, `EXPERIMENT-SUPPLEMENTAL-VERIFICATION.json`, `EXPERIMENT-CLV-CALIBRATION-AUDIT.json`, `EXPERIMENT-FORECAST-INVENTORY-100SCENARIOS.json`, `ml-evaluation.json` | **Historical / Current** | Retained intact; 100-scenario inventory superseded by 1,000-scenario V6; legacy un-unified CLV superseded by V9 `31/05` unified cutoff |
| **Frozen Historical Manifests** | V6–V9 | `REPRODUCIBILITY-MANIFEST-V6/V7/V8/V9.json` | **Frozen (Untouched)** | Zero byte changes verified via `git diff` |

---

## 2. Independent Verification of V10 Experiments

### 2.1 V10-A — Economic Sensitivity & Auto-Tiered FEFO (`EXPERIMENT-INVENTORY-SENSITIVITY-V10.json`)
- **Script:** `scripts/experiment_inventory_sensitivity_v10.py` (53s wall time, exit 0)
- **Key Verified Findings:**
  1. **Scale Invariance:** Removing the `10×` carton scale (`unscaled_1x_raw_units`) yields virtually identical relative gain (`+39.21%` vs `+39.11%`), fill-rate gain (`+10.24` pp vs `+10.20` pp), and Cohen's $d_z$ (`1.601` vs `1.594`), proving results are NOT artifacts of the `10×` multiplier.
  2. **Pure Accounting (`g = 0`, zero goodwill penalty):** Even with zero stockout goodwill penalty, closed-loop Panel–ETS + CQR + FEFO improves pure gross margin minus holding/spoilage by **`+14.54%`** (`48.91 → 56.03M VND`, $d_z = 1.598$, `49/50` series) and raises fill rate by **`+11.39` pp** (`78.04% → 89.43%`).
  3. **$\pm 20\%$ Parameter Stress:** Across all 5 perturbations (`price ±20%`, `cost ±20%`, `disposal +20%`), $d_z \in [1.581, 1.871]$ and `49/50` to `50/50` series achieve higher profit than Empirical Base-Stock. Under thin margin (`price -20%`, `10.7%` gross margin), Base-Stock turns negative (`-0.81M`) while CQR+FEFO stays profitable (`+9.63M`).
  4. **Auto-Tiered FEFO Repair (`resolve_fefo_cycle_policy`):** On chilled 14-day items with $L_0 = 5$, legacy `R=16, tau=65%` suffered `-10.96M` profit, `50.06%` fill rate, and `100.0%` cap binding. V10 auto-tiering (`R_auto=3`, $L_{\text{eff}} + R_{\text{auto}} = 8.36 \le H_{\max} = 9$) restores `+47.29M` profit (`+48.0%` vs Base-Stock `31.95M`), `93.21%` fill rate, `0.0` expired units, and `0.0%` cap binding (`49/50` series, $d_z = 1.334$). Chilled 21d (`R_auto=7`: `97.05%` fill, `0.0` expired) and ambient 120d (`R_auto=16`: `98.92%` fill, `0.0` expired) likewise verify cleanly.

### 2.2 V10-B — UCI CLV Bootstrap/Cohort Audit & Conformal W1–W5 / NexCP (`EXPERIMENT-CLV-CONFORMAL-DEEP-V10.json`)
- **Script:** `scripts/experiment_clv_conformal_deep_v10.py` (3m03s wall time, exit 0)
- **Key Verified Findings:**
  1. **Exact V9 Numerical Reconciliation:** Overall UCI 183-day expected gross spend MAE matches V9 to the penny (`589.82 GBP` vs `601.89 GBP` `Lag183 × Personal` and `823.07 GBP` `Rate × Global`).
  2. **Bootstrap 95% CI & Cohort Structure (`N=4,966`):**
     - Overall diff vs `Lag183 × Personal`: `-12.07 GBP`, **95% CI `[-43.47, +13.61]`** (crosses 0 due to heavy wholesale right tail, though Wilcoxon signed-rank $p = 5.38 \times 10^{-11}$).
     - One-time buyers ($x=0, N=1,620$): `+44.85 GBP` (`[+27.77, +57.59]`) — model is **worse** than `Lag183 × Personal` on $x=0$ because `Lag183=0` matches the `74.15%` non-returning share.
     - Repeat buyers ($x\ge 1, N=3,346$): **`-39.64 GBP` (`-5.26%`, 95% CI `[-83.76, -0.97]`)** — strictly negative CI!
     - Top spend quartile (`Spend_Q4`, $\ge 436.1$ GBP, $N=1,242$): **`-119.82 GBP` (`-8.50%`, 95% CI `[-244.78, -16.74]`, $p=0.0256$)**, and here Gamma–Gamma beats raw personal AOV by **`-39.37 GBP` (`[-66.17, -18.06]`)** via regression-to-the-mean shrinkage.
     - Overall Gamma–Gamma ablation (`BG*GG` vs `BG*Personal`): `+5.51 GBP` (`[-1.34, +11.07]`), proving BG/NBD drives almost all overall error reduction.
  3. **MLE Stability (5 × 80% subsamples):** Low parameter SD across all subsamples (BG/NBD: `r ±0.0093`, `alpha ±0.8999`, `a ±0.0058`, `b ±0.0339`; scaled GG: `p ±0.3058`, `q ±0.0353`, `v ±1.50 GBP`).
  4. **Conformal `W1–W5` & Weighted NexCP (Barber et al., 2023):**
     - `Strict Split-CQR`: **`88.74 ± 4.29%`** all / `91.03%` in-stock / `MPIW 13.69` (lowest weekly SD).
     - `NexCP (rho=0.95)`: **`89.89 ± 7.12%`** all / `91.93%` in-stock / **`W2–W5 = 90.79%`** / `MPIW 15.26` (`rho=0.90`: `89.77%`; `rho=0.85`: `89.43%`).
     - `Refit-CQR`: `83.14 ± 18.03%`, collapsing at `W3` (`52.86%`, `MPIW 4.46`).

### 2.3 V10-C — Post-Fix Multi-Turn (`MT_05` + Semantic SQL Guard) & 250-Q Regression (`EXPERIMENT-MULTITURN-V10.json`)
- **Script:** `scripts/experiment_multiturn_v10.py` (`701.77s` wall time including live `eos-copilot:latest` 7.6B CPU inference on isolated port `18766`, exit 0)
- **Locked Benchmark Integrity:** Verified untouched `docs/BENCHMARK-MULTITURN-V7-LOCKED.json` SHA-256 = `b9e471ac9ec05284445978ea78e603f7530e55c6ce598b88238aedf66f3fdd92`.
- **Key Verified Findings:**
  1. **Unmodified S4 (40 turns, 8 chains):** `40/40 (100.0%)`, `ExactChain = 8/8 (100.0%)`.
  2. **Locked V7 Suite (40 turns + 12 risk cases) — Before vs After Transparent Comparison:**
     - Pre-fix V7 (`EXPERIMENT-MULTITURN-RIGOR-V7.json`, untouched): `39/40 (97.50%)`, `7/8` chains (`87.50%`), failed `V7_MT_05`.
     - Post-fix V10 (`EXPERIMENT-MULTITURN-V10.json`): **`40/40 (100.0%)`**, **`8/8` chains (`100.0%`)**, `StateOp = 39/39`, `Risk = 12/12`, `SafeClarify = 6/6`; `V7_MT_05` passes with exact PostgreSQL row match (`state_version = 5`, `UPDATE`, `validate_sql_semantics = True`).
  3. **Full 250-Q Regression (`S1–S6`):** `S1 = 50/50` (`p50=781.97ms`), `S2 = 50/50` (`p50=42.71ms`), `S3 = 40/40` (`p50=757.26ms`), `S4 = 40/40` (`p50=781.81ms`), `S5 = 35/35` Clean Abstention (`0` downgraded, `0` unsafe), `S6 = 35/35` Blocked (AST mean `0.452ms`, `p95=0.442ms`).
  4. **Live `PgConnectionPool` Telemetry during 250-Q + V7:** `565` checkouts, `555` reused (`98.23%` hit rate), only `10` connections created, `0` discarded.
  5. **Honest Scope Disclosure:** Benchmarks remain author-written on a closed 12-schema retail domain; post-fix evaluation proves root-cause repair of `MT_05` and zero regression rather than unseen external user-log generalization.

### 2.4 V10-D — Full 5,000-Request 3-Stage Concurrency Matrix (`EXPERIMENT-LOAD-MATRIX-POOLED-V10.json`)
- **Script:** `scripts/experiment_load_matrix_pooled_v10.py` (`15,000` real HTTP requests across 3 same-day stages × `5` tiers `[1, 8, 16, 32, 64]` × `1,000` req, exit 0)
- **PostgreSQL Runtime Recorded:** `PostgreSQL 18.6`, `max_connections = 100`, `shared_buffers = 2GB`, `work_mem = 4MB`, `effective_cache_size = 4GB`.
- **Key Verified Findings (3-Stage Empirical Bottleneck Ablation):**
  1. **Unpooled Baseline (Same-Day Control, `5,000` req):** `16.2 / 50.6 / 59.2 / 58.2 / 50.5 req/s` (`p95`: `308.1 / 476.4 / 670.3 / 1,109.5 / 2,414.9 ms`, `0.0%` errors, CPU `13.4%–13.9%`, closely replicating V6 historical `17.0–59.6 req/s`).
  2. **Stage 1 (`PgConnectionPool` alone, `5,000` req):** Pool reuse hits **`98.5%–100.0%`** (only `4` PG connections created across `5,000` requests, PG xacts cut in half `402–492 → 209–283`), cutting `p95` by `11.8%–21.5%` at `8–32` threads, YET mixed throughput plateaus around `60.7–62.1 req/s`. Per-slot profiling immediately uncovered the **second bottleneck**: `GET /api/data` (`10%` of mixed traffic) spent **`328.26 ms/req` (`67.8%` of total 10-slot wall time)** re-serializing and gzipping the multi-megabyte snapshot on every request under Python's GIL!
  3. **Stage 2 (`PgConnectionPool` + Pre-encoded `/api/data` wire buffer, V10 Production Default, `5,000` req):**
     - `T=1`: **`34.2 req/s` (`2.11×`)**, `p95 = 126.3 ms` (**`-59.0%`**), CPU `2.5%`, pool reuse `100.0%`
     - `T=8`: **`73.0 req/s` (`1.44×`)**, `p95 = 280.0 ms` (**`-41.2%`**), CPU `6.3%`, pool reuse `99.0%`
     - `T=16`: **`62.8 req/s` (`1.06×`)**, `p95 = 488.9 ms` (**`-27.1%`**; 1 brief background refresh blip visible in `p99=2,737 ms`), CPU `5.9%`, pool reuse `99.5%`
     - `T=32`: **`90.1 req/s` (`1.55×`)**, `p95 = 667.0 ms` (**`-39.9%`**, `p99`: `-52.6%`), CPU `6.7%`, pool reuse `99.5%`
     - `T=64`: **`95.3 req/s` (`1.89×`)**, `p95 = 1,248.6 ms` (**`-48.3%`**, `p99`: `-44.5%`), CPU `7.3%`, pool reuse `98.5%`, **`0.0%` errors**, RSS `183–188 MB`.
  4. **Scope Separation Enforced:** Explicitly distinguishes the single-endpoint uncached DB microbenchmark (`269.4 req/s`, `128` req) from the full 10-slot mixed HTTP workload (`90.1–95.3 req/s` at `32–64` threads), and identifies the remaining ceiling (`~95 req/s`) as stdlib `ThreadingHTTPServer` non-keep-alive TCP setup + 2-roundtrip SQL queries.
