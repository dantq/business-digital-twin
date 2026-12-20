# Model Card — VN-Text2SQL v2 `Q3` (Seed `42`)

- **Experiment ID:** `Q3` (Measure full business-aware + cross-domain generalization on 3B (export GGUF Q4_K_M to Ollama))
- **Base Model:** `Qwen/Qwen2.5-Coder-3B-Instruct` (`3B`)
- **Dataset Branch:** `D1+D2+D3` (`benchmarks/vn_retailsql/qlora_v2/train_d3_business_aware.jsonl`)
- **Dataset SHA-256:** `96EFE6A3F2C6D152AB04256B7561E8D30481F11397643F55292BFB4D6499E20E` (`1258` train, `69` val)
- **Prompt Version:** `vn_text2sql_v2_chatml`
- **Seed:** `42`
- **Status:** `dry_run_validated`
- **LoRA / QLoRA:** `r=32, alpha=64, dropout=0.05, lr=0.00015, epochs=2, max_seq_len=2048, quant=4bit_nf4`
- **Training Runtime (s):** `0.0`
- **Best Val Loss:** `None`
- **Checkpoint Dir:** `C:\Users\Administrator\Desktop\khoaluan\business-digital-twin\artifacts\qlora_v2\q3_3b_seed42\adapter_checkpoint`

## Compliance & Non-Leakage
- `test.json`, `holdout_unseen.json`, and 20 MultiSpider-VI dev DBs were strictly excluded from training and checkpoint selection.
- Every retail training SQL was AST-validated and execution-verified on PostgreSQL `twin` (`0` unverified LLM labels).
- Note: `Qwen2.5-Coder-3B-Instruct` carries the `qwen-research` license (non-commercial research only); `Qwen2.5-Coder-7B-Instruct` carries `Apache-2.0`.
