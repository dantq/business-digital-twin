# METHOD VALIDATION REPORT — RETAIL DIGITAL TWIN PROTOTYPE (V10)

**Generated:** 2026-12-10  
**Scope:** Formal verification of mathematical formulations, statistical assumptions, implementation fidelity (`src/retail_app/`), edge-case fixes, and claim boundaries across all 6 core modeling blocks in Chapter 1 (`thesis/chapters/ch1_models.tex`).  
**Rule:** Every formula, assumption, implementation detail, and failure boundary below is verified directly against live Python source code and real experimental outputs.

---

## Block 1: Demand Forecasting, Censored Demand Recovery & Hybrid Panel–ETS

### 1.1 Mathematical Specification & Code Mapping
- **Equations:** `(1.1)–(1.7)` (`MAE`, `RMSE`, `WAPE`, `Bias`, `sMAPE`, Damped Holt–Winters, Croston–SBA, Global Panel GBDT with causal scale $L_{i,t}$, Shrinkage stockout de-censoring, Hybrid Panel–ETS, Horizon-aware GBDT–ETS, Adaptive Ensemble).
- **Source Code:**
  - `src/retail_app/forecast_models.py` (9 univariate candidates + `adaptive_ensemble` + `horizon_aware_gbdt_ets`)
  - `src/retail_app/panel_forecast.py` (`GlobalPanelForecaster`, `_causal_scale`, `_build_window_features`, `de_censor_stockout`)
- **Causal Integrity Verified:**
  - Scaling factor $L_{i,t} = \max(\bar{y}_{i,t-28:t-1}, 0.5)$ uses strictly past days $[t-28, t-1]$ (`panel_forecast.py:130–145`). Zero target/future leakage.
  - Top-50 series ranking in the 5-window rolling-origin study (`experiment_freshretailnet_rigor_v6.py`) uses strictly days $1..62$ prior to the first evaluation origin ($t=63$).

### 1.2 Assumptions, Limitations & Claim Boundaries
1. **Uniform Intra-Day Rate Approximation in De-Censoring:**
   - The shrinkage estimator $\hat{D}_{i,t} = \max(y_{i,t}, (1-\lambda)\tilde{D}_{i,t} + \lambda M_{i,t}^{\text{wd}})$ with $\lambda = \min(0.85, h_{i,t}^{\text{oos}}/16)$ assumes roughly uniform hourly arrival within the 16-hour operating window (06:00–22:00).
   - **Verified failure modes (`EXPERIMENT-FRESHRETAILNET-RIGOR-V6.json`, $N=1{,}504$ in-stock days):**
     - `S1` (1 late quiet hour, 21:00–22:00, only `2.11%` true demand): raw observed sales (`2.11%` WAPE) outperforms shrinkage (`3.74%`, `-3.73%` over-estimation bias).
     - `S5` (4 peak afternoon hours, 14:00–18:00, `31.19%` true demand): shrinkage remains lowest WAPE (`8.25%` vs `8.76%`–`31.19%`), yet exhibits `+7.84%` under-estimation bias because uniform-hour scaling underweights afternoon traffic.
   - **Guardrail:** Never claim shrinkage de-censoring universally beats observed sales across all stockout durations/hours; explicitly report the `S1` over-correction and `S5` under-estimation boundaries.
2. **$L_1$ Loss Failure on Intermittent & Skewed Demand:**
   - Conditional median collapses to $0$ whenever $P(Y=0 \mid X) > 0.5$. Confirmed empirically on FreshRetailNet-50K long-tail tier (`55.71%` zeros -> Panel $L_1$ WAPE = `100.0%`, whereas Croston–SBA = `69.47%` and uncensored Panel on in-stock days = `42.95%`).
   - On B2B wholesale UCI Online Retail II (`20` SKUs, `1,680` obs), $L_1$ lowers WAPE (`75.55%`) at the expense of `+50.21%` positive bias (systematic under-forecast of bulk spikes).
3. **Single-Series ML/DL Comparison Scope:**
   - On FreshRetailNet-50K (90-day history), single-series Random Forest (`20.85%`), XGBoost (`21.53%`), and GRU (`31.74%`) received only `7` sliding training windows per series with `min_samples_leaf=10` (RF).
   - **Guardrail:** Restrict this finding strictly to *short-history univariate per-SKU training (90 days / 7 windows)*; explicitly note that global deep architectures (TFT, PatchTST) were not benchmarked.

---

## Block 2: Distribution-Free Uncertainty Quantification (CQR, Block-Conformal, NexCP & ACI)

### 2.1 Mathematical Specification & Code Mapping
- **Equations:** `(1.8)–(1.11)` (nonconformity score $E_{i,t}$, strict split-CQR interval $\hat{C}_{\text{CQR}}$, monotone residual radii, ACI update $\alpha_{t+1}$).
- **Source Code:**
  - `src/retail_app/panel_forecast.py` (`strict_split_cqr=True` preserves split quantile estimators `low_model_`, `high_model_` without refitting on calibration data).
  - `src/retail_app/forecast_models.py` (monotone residual radii + ACI with $\gamma_{\text{ACI}} = 0.05$, clipped to $[0.01, 0.50]$).
  - `scripts/experiment_clv_conformal_deep_v10.py` (exact unclipped raw quantiles for W1–W5 breakdown + Barber et al. 2023 exponentially-weighted NexCP).

### 2.2 Assumptions, Diagnostics & Claim Boundaries
1. **Exchangeability Violation vs. Residual Dependence Diagnostics:**
   - Finite-sample split-CQR guarantee $\mathbb{P}(Y_{n+1} \in \hat{C}) \ge 1-\alpha$ requires exchangeability between calibration and test points.
   - **Distinction enforced in V10:** Ljung–Box ($Q=28.04, p=0.00022$, `30%` series $p<0.05$) and pairwise cross-store residual correlation ($r=0.378$, $p_{90}=0.690$) are **time-series dependence and common-shock diagnostics** — they empirically demonstrate violation of the independence/exchangeability conditions underlying split-CQR, without being mislabeled as a formal mathematical test of exchangeability itself.
2. **Empirical Coverage vs. Nominal Target:**
   - Strict split-CQR achieves **~88.74% ± 4.29%** overall across 5 windows (`91.03% ± 5.48%` on in-stock days), NOT guaranteed $\ge 90\%$ every week.
   - Refit-CQR (refitting quantile trees on `train + cal` while reusing old $Q_{1-\alpha}$) collapses at window `W3` (`52.86%`, MPIW `4.46` vs strict `9.83`), confirming why `strict_split_cqr=True` is mandatory.
   - ACI on short holdouts (`n=28` or `n=91`) averages `86.81%–89.29%` due to adaptation lag (all Wilson 95% CIs span `90%`, yet point estimates sit slightly below `90%`).
3. **Interval Sharpness Limit:**
   - Chain-level 90% MPIW spans `84.9%–141.9%` of mean daily volume — suitable for liquidity stress-testing, NOT for raw upper-bound ordering (inventory ordering instead translates dispersion into the Newsvendor critical fractile $q^*$).

---

## Block 3: Perishable Inventory Optimization (Newsvendor + Auto-Tiered FEFO + Discrete Pack)

### 3.1 Mathematical Specification & V10 Code Fix
- **Equations:** `(1.12)–(1.17)` ($H_{\max}, H_{\text{eff}}, q^*, \sigma_{H_{\text{eff}}}, S_{\text{NV}}, S_{\text{cap}}, Q_t^{\text{ceil}}, Q_t^*$, transfer vs. markdown condition).
- **V10 Source Code Repair (`src/retail_app/forecast.py` & `src/retail_app/assistant.py`):**
  - Added `resolve_fefo_cycle_policy(shelf_life_days, lead_time_eff, requested_review_days=None, fefo_cap_ratio=0.65, strict_feasibility=False)`:
    - Eliminates the `< 8d` 5-day floor distortion: `H_max = max(1, int(floor(tau * L_shelf)))` for $L_{\text{shelf}} < 8$, `max(5, int(floor(tau * L_shelf)))` for $L_{\text{shelf}} \ge 8$.
    - Auto-tiers review cycle $R_{\text{eff}}$ by shelf-life class (`ultra_fresh <= 10d`: base 2d; `chilled_perishable <= 21d`: base 7d; `ambient_dry > 21d`: base 16d), further tightening $R_{\text{eff}} = \min(R_{\text{base}}, \max(1, \lfloor H_{\max} - L_{\text{eff}} \rfloor))$ whenever feasible.
    - Explicitly flags `fefo_feasible = (L_eff + R_eff <= H_max)` and attaches `feasibility_warning` (or raises `ValueError` under `strict_feasibility=True`) when supplier lead time alone exceeds $H_{\max}$.
  - Verified in `tests/test_fefo_feasibility_v10.py` (4 unit tests) and `docs/EXPERIMENT-INVENTORY-SENSITIVITY-V10.json` (on real FreshRetailNet-50K demand: `chilled_14d_L5` flips from `-10.96M VND / 50.06% fill / 100% cap binding` before V10 to `+47.29M VND / 93.21% fill / 0% binding` after V10 auto-tiering!).

### 3.2 Assumptions & Claim Boundaries
1. **Policy Feasibility Condition (NOT Universal Law):**
   - $H_{\max} \ge L_{\text{eff}} + R$ is strictly the **feasibility boundary of the FEFO-capped periodic-review policy** (`Eq. 1.12–1.15`). Violating it causes the FEFO horizon cap to bind in 100% of cycles and induces structural stockouts.
2. **Economic Simulation Parameterization on Real Demand:**
   - FreshRetailNet-50K supplies *real hourly/daily demand*, NOT real store retail prices, wholesale COGS, disposal fees, or goodwill costs.
   - Therefore, V10 explicitly reports: (a) **scale-invariant operational metrics** (`+10.2` pp fill rate `81.61% -> 91.81%`, `0.0` expired units, `+39.1%` relative profit gain), (b) **unscaled `1x` raw units** (`+39.2%`, `dz=1.60`), (c) **zero-goodwill pure accounting margin** (`g=0`: `+14.5%`, `dz=1.60`, `49/50` series), and (d) **$\pm 20\%$ sensitivity sweeps** on price, cost, and disposal fee (`EXPERIMENT-INVENTORY-SENSITIVITY-V10.json`).
3. **Pack Rounding Scope:**
   - Ceiling rounding `Q_t^ceil` (`Eq. 1.15`) is appropriate for retail convenience pack sizes ($m_{\text{pack}} \le 12$), where overshoot averages `2.99–5.98` units; for wholesale bulk packs ($m_{\text{pack}} \in \{24, 48\}$), floor rounding or multi-period optimization preserves higher $\mathrm{CVaR}_{10\%}$ (`Table 3.13`).
4. **Offline DQN Comparison Scope:**
   - Only `3` baseline seeds and `1` seed per shock regime — strictly an exploratory reference, NOT a general claim against Deep RL (`De Moor et al., 2022`).

---

## Block 4: Non-Contractual Customer Value (BG/NBD & Gamma–Gamma)

### 4.1 Mathematical Specification & Code Mapping
- **Equations:** `(1.18)–(1.22)` (BG/NBD log-likelihood, $P(\text{alive})$, $\mathbb{E}[Y(t^*)]$, Gamma–Gamma marginal density, $\mathbb{E}[M]$, short-horizon expected gross spend).
- **Source Code:** `src/retail_app/customer_clv.py` (`fit_bgnbd`, `predict_p_alive`, `predict_expected_purchases`, `fit_gamma_gamma`, `predict_expected_value`).

### 4.2 Assumptions, Terminology & Claim Boundaries
1. **Exact Metric Terminology (Fixed in V10):**
   - $\mathbb{E}[Y(t^*)] \times \mathbb{E}[M]$ is **expected undiscounted gross spend over $t^*$ days** (`90` days on dashboard; `183` days in holdout validation) — NOT discounted infinite-horizon net-margin Customer Lifetime Value.
2. **One-Time Buyer Convention ($x=0$):**
   - Standard Fader–Hardie BG/NBD sets $P(\text{alive} \mid x=0) = 1.0$ by definition. On real UCI Online Retail II (`32.62%` one-time buyers with only `25.85%` repeat rate), ranking all customers by $P(\text{alive})$ inverts ROC-AUC to `0.4346`. Using $\mathbb{E}[Y(183)]$ resolves this structurally (`ROC-AUC = 0.8073`, ahead of recency `0.7698` and leak-free logistic regression `0.7968`).
3. **Gamma–Gamma Scale-Sensitivity & Modest Empirical Gain:**
   - Penalizing $\ln(\gamma_{\text{GG}})$ with $L_2$ ($\lambda=0.01$) on raw VND scales ($\sim 10^5\text{--}10^6$) compresses $\gamma_{\text{GG}}$ and inflates $p_{\text{GG}}$ to `2,764.5`. Median scaling or unregularized MLE restores $p_{\text{GG}}$ to `42.54` / `7.38` (comparable to UCI `4.09`).
   - **Honest limitation:** On both UCI (`-0.39%`, $p=0.099$) and internal data (`-2.21%` unpenalized), Gamma–Gamma adds only modest shrinkage over raw personal mean spend when customers have substantial purchase history, and UCI exhibits mild frequency–monetary correlation (Spearman $r_s = 0.2125$), mildly violating Gamma–Gamma's independence assumption.
4. **Simulator DGP Circularity Guardrail:**
   - Because the internal simulator (`src/twin/`) uses an explicit permanent churn date (matching BG/NBD's buy-till-you-die geometry), internal AUC (`0.9896`) closely mirrors plain recency (`0.9884`) and MUST NOT be used alone as evidence of real-world generalization — real UCI Online Retail II (`4,966` customers) serves as the primary external evidence.

---

## Block 5: Anomaly Detection (MAD + BH-FDR), Working Capital (CCC) & Hypergeometric Basket

### 5.1 Mathematical Specification & Code Mapping
- **Equations:** `(1.23)–(1.25)` (weekday-stratified MAD with `8%` scale floor + BH-FDR $q=0.05$; $\mathrm{CCC} = \mathrm{DIO} + \mathrm{DSO} - \mathrm{DPO}$; exact hypergeometric $2\times 2$ z-score + BH-FDR).
- **Source Code:** `src/retail_app/business_ops.py` & `src/retail_app/server.py`.

### 5.2 Assumptions & Claim Boundaries
- BH-FDR guarantees FDR control under independence or PRDS (positive regression dependence on a subset) after weekday de-seasonalization; strong multi-day shock clusters can still introduce mild local dependence.
- $\mathrm{DPO}$ approximates daily credit purchases by 90-day average daily COGS ($\bar{C}_{90}$), which can drift temporarily during bulk inventory pre-buys.

---

## Block 6: Structured BM25 RAG, Versioned `ConversationState`, AST + Semantic SQL Guard

### 6.1 Mathematical Specification & V10 Code Upgrade
- **Equations:** `(1.26)–(1.28)` (structured IDF with title boost $\gamma_{\text{head}}=1.75$ and TOC penalty $\rho_{\text{src}}=0.35$; 5-tuple semantic frame $\mathcal{Q}_t$ with versioned transition operator $\Psi$; AST predicate $\mathcal{V}(T_{\text{AST}})$ over $\le 700$ nodes, `19` whitelisted functions, `25` tables/views).
- **V10 Code Upgrades (`src/retail_app/sql_chat.py`):**
  1. **Fixed `_top_n_limit` Store-ID Leak:** `"cửa hàng 3 kênh ONLINE"` no longer triggers spurious `LIMIT 3` (`_ID_PREFIX_RE` lookbehind check).
  2. **Fixed Multi-Period Comparison + Single-Store + Top-K Product Grouping (`MT_05`):** `_store_group_intent` and `_comparison_sql` now prioritize `master.products` grouping whenever a single-store filter is active alongside product ranking, eliminating the `master.stores` collapse seen in V7 `MT_05`.
  3. **Added Post-AST Semantic Validator (`validate_sql_semantics`):** Parses the final SQL via `sqlglot` AST and verifies alignment between `ConversationState` and the generated query (projected/grouped dimension, `LIMIT`, `store_id`, `channel`, and comparison period windows) — explicitly mitigating the gap highlighted by `OOT08` ("syntactically valid AST does not guarantee semantic fidelity").

### 6.2 Assumptions & Claim Boundaries
- BM25 retrieval remains lexical (with synonym normalization); it cannot resolve purely paraphrased policy questions with zero shared vocabulary.
- All AI benchmarks (`50-Q`, `250-Q`, `40-turn V7-LOCKED`, `1,500-case stress`) are **author-written on a closed 12-schema retail domain**. Post-fix V10 results verify root-cause repair of `MT_05` and zero regressions, NOT unbiased open-domain Text-to-SQL generalization (unlike Spider / BIRD / ViText2SQL).
- Security controls (`35/35` across 5 threat families) validate defense within the defined read-only prototype threat model; production deployment still requires server-side authentication (OAuth 2.0 / RBAC), multi-layer PII governance beyond UI/CSV masking, and independent penetration testing.
