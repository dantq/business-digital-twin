"""Unified GPU runner for VN-Text2SQL Tier 1 + Tier 2 (B5_plus) and Tier 3 (B6_mixed QLoRA v2).

Designed for Kaggle GPU (T4 x2 / P100) and Google Colab GPU (T4 / L4) using `Qwen/Qwen2.5-Coder-7B-Instruct`:
- Pins single GPU (`CUDA_VISIBLE_DEVICES=0` if unset) to avoid 4-bit DataParallel crashes.
- Builds QLoRA v2 data (`max_seq_len=2048` -> 0% PG truncation, Repair SFT, Few-Shot mix, ChatML multi-turn).
- Trains with Assistant Completion-Only Loss masking via standard `transformers.Trainer` +
  `DataCollatorForSeq2Seq` (immune to `trl` version skew/offline environments) and selects best `eval_loss`.
- Packages predictions (`tier123_colab_outputs.zip`) AND trained adapter (`b6_mixed_adapter.zip`) with SHA-256.
"""

from __future__ import annotations

import os

os.environ.setdefault("CUDA_VISIBLE_DEVICES", "0")
os.environ.setdefault("PYTORCH_CUDA_ALLOC_CONF", "expandable_segments:True")
os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")

import argparse
import gc
import hashlib
import inspect
import json
import shutil
import subprocess
import sys
import tarfile
import time
import urllib.request
import zipfile
from datetime import datetime, timezone
from pathlib import Path

import torch
from datasets import Dataset, load_dataset
from peft import LoraConfig, PeftModel, get_peft_model
from transformers import (
    AutoModelForCausalLM,
    AutoTokenizer,
    BitsAndBytesConfig,
    DataCollatorForSeq2Seq,
    Trainer,
    TrainingArguments,
)

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from scripts.vn_text2sql.run_multispider_vi import (  # noqa: E402
    load_multispider_vi_bundle,
    select_stratified_multispider,
)
from vn_text2sql import (  # noqa: E402
    BusinessGlossary,
    ForeignKeyGraph,
    SchemaCatalog,
    estimate_query_complexity,
    get_ablation_config,
    load_vn_retailsql,
    probe_where_column_samples,
    select_candidate_by_execution_voting,
    validate_sql_ast,
)
from vn_text2sql.ast_guard import validate_sql_semantics  # noqa: E402
from vn_text2sql.evaluator import PredictionRecord, evaluate_predictions  # noqa: E402
from vn_text2sql.intent_analyzer import analyze_question, is_contextual_followup  # noqa: E402
from vn_text2sql.llm_client import extract_sql_from_llm_output  # noqa: E402
from vn_text2sql.prompt_builder import PromptBuilder, PromptSpec  # noqa: E402
from vn_text2sql.qlora_utils import (  # noqa: E402
    encode_completion_only_example,
    resolve_reused_adapter_dir,
    select_ast_consensus_candidate,
    summarize_masked_dataset,
)
from vn_text2sql.retriever import DynamicFewShotRetriever, HybridSchemaRetriever  # noqa: E402


def _zip_directory(src_dir: Path, zip_path: Path) -> str:
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for file_path in sorted(src_dir.rglob("*")):
            if file_path.is_file():
                zf.write(file_path, arcname=file_path.relative_to(src_dir).as_posix())
    return hashlib.sha256(zip_path.read_bytes()).hexdigest()


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            chunk = fh.read(4 * 1024 * 1024)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def export_merged_gguf(
    base_model_id: str,
    adapter_dir: Path,
    out_dir: Path,
    quant_type: str,
    model_tag: str,
) -> dict[str, Any]:
    """Merge saved LoRA adapter into CPU fp16 weights, convert via llama.cpp, and export GGUF + Modelfile."""
    work_tmp = Path("/tmp/vn_retailsql_gguf_tmp")
    shutil.rmtree(work_tmp, ignore_errors=True)
    work_tmp.mkdir(parents=True, exist_ok=True)
    merged_dir = work_tmp / "merged_hf"
    f16_gguf = work_tmp / f"vn_retailsql_qwen25_coder_{model_tag}_f16.gguf"
    llama_dir = Path("/tmp/llama_cpp")
    q_upper = quant_type.upper()
    target_gguf = out_dir / f"vn_retailsql_qwen25_coder_{model_tag}_{quant_type.lower()}.gguf"

    try:
        # 1. CPU float16 merge to prevent 4-bit NF4 dequantization loss
        print(f"[GGUF] Merging {base_model_id} + {adapter_dir} in float16 on CPU...", flush=True)
        try:
            base_cpu = AutoModelForCausalLM.from_pretrained(
                base_model_id,
                dtype=torch.float16,
                device_map="cpu",
                low_cpu_mem_usage=True,
            )
        except TypeError:
            base_cpu = AutoModelForCausalLM.from_pretrained(
                base_model_id,
                torch_dtype=torch.float16,
                device_map="cpu",
                low_cpu_mem_usage=True,
            )
        peft_cpu = PeftModel.from_pretrained(base_cpu, str(adapter_dir), device_map="cpu")
        merged = peft_cpu.merge_and_unload()
        merged.save_pretrained(str(merged_dir), safe_serialization=True)
        tok_cpu = AutoTokenizer.from_pretrained(base_model_id)
        tok_cpu.save_pretrained(str(merged_dir))
        del merged, peft_cpu, base_cpu, tok_cpu
        gc.collect()

        # 2. Ensure llama.cpp repository & Python converter dependencies
        if not (llama_dir / "convert_hf_to_gguf.py").exists():
            shutil.rmtree(llama_dir, ignore_errors=True)
            subprocess.run(
                ["git", "clone", "--depth", "1", "https://github.com/ggml-org/llama.cpp.git", str(llama_dir)],
                check=True,
            )
        subprocess.run(
            [sys.executable, "-m", "pip", "install", "-q", "sentencepiece", "pyyaml", "gguf"],
            check=False,
        )

        conv_env = os.environ.copy()
        gguf_py = str(llama_dir / "gguf-py")
        conv_env["PYTHONPATH"] = gguf_py + (os.pathsep + conv_env["PYTHONPATH"] if conv_env.get("PYTHONPATH") else "")

        if quant_type.lower() == "f16":
            subprocess.run(
                [sys.executable, str(llama_dir / "convert_hf_to_gguf.py"), str(merged_dir), "--outfile", str(target_gguf), "--outtype", "f16"],
                env=conv_env,
                check=True,
            )
        else:
            subprocess.run(
                [sys.executable, str(llama_dir / "convert_hf_to_gguf.py"), str(merged_dir), "--outfile", str(f16_gguf), "--outtype", "f16"],
                env=conv_env,
                check=True,
            )
            quant_ok = False
            if quant_type.lower() == "q4_k_m":
                # Strategy A: Download prebuilt Linux x64 llama.cpp release archive
                try:
                    req = urllib.request.Request(
                        "https://api.github.com/repos/ggml-org/llama.cpp/releases/latest",
                        headers={"User-Agent": "vn-retailsql-exporter"},
                    )
                    rel = json.loads(urllib.request.urlopen(req, timeout=20).read().decode("utf-8"))
                    asset_url = ""
                    asset_name = ""
                    for a in rel.get("assets") or []:
                        nm = str(a.get("name") or "").lower()
                        if "ubuntu" in nm and ("x64" in nm or "x86_64" in nm) and (nm.endswith(".zip") or nm.endswith(".tar.gz") or nm.endswith(".tgz")):
                            asset_url = str(a.get("browser_download_url") or "")
                            asset_name = nm
                            break
                    if asset_url:
                        dl_dir = work_tmp / "prebuilt"
                        dl_dir.mkdir(parents=True, exist_ok=True)
                        arc_path = dl_dir / Path(asset_name).name
                        print(f"[GGUF] Strategy A: downloading {asset_url} ...", flush=True)
                        urllib.request.urlretrieve(asset_url, str(arc_path))
                        if asset_name.endswith(".zip"):
                            with zipfile.ZipFile(arc_path, "r") as zf:
                                zf.extractall(dl_dir)
                        else:
                            with tarfile.open(arc_path, "r:*") as tf:
                                tf.extractall(dl_dir)
                        q_bins = list(dl_dir.rglob("llama-quantize"))
                        if q_bins:
                            q_bin = q_bins[0]
                            q_bin.chmod(0o755)
                            q_env = os.environ.copy()
                            q_env["LD_LIBRARY_PATH"] = str(q_bin.parent) + (":" + q_env["LD_LIBRARY_PATH"] if q_env.get("LD_LIBRARY_PATH") else "")
                            subprocess.run([str(q_bin), str(f16_gguf), str(target_gguf), "Q4_K_M"], env=q_env, check=True)
                            quant_ok = target_gguf.exists() and target_gguf.stat().st_size > 500_000_000
                except Exception as exc:
                    print(f"[GGUF] Strategy A fallback triggered: {exc}", flush=True)

                # Strategy B: Build static CPU llama-quantize via CMake
                if not quant_ok:
                    try:
                        print("[GGUF] Strategy B: compiling static CPU llama-quantize ...", flush=True)
                        bld_dir = llama_dir / "build"
                        subprocess.run(
                            [
                                "cmake", "-S", str(llama_dir), "-B", str(bld_dir),
                                "-DGGML_CUDA=OFF", "-DLLAMA_CURL=OFF", "-DBUILD_SHARED_LIBS=OFF", "-DCMAKE_BUILD_TYPE=Release",
                            ],
                            check=True,
                        )
                        subprocess.run(
                            ["cmake", "--build", str(bld_dir), "--target", "llama-quantize", "-j", "4"],
                            check=True,
                        )
                        q_bins = list(bld_dir.rglob("llama-quantize"))
                        if q_bins:
                            q_bins[0].chmod(0o755)
                            subprocess.run([str(q_bins[0]), str(f16_gguf), str(target_gguf), "Q4_K_M"], check=True)
                            quant_ok = target_gguf.exists() and target_gguf.stat().st_size > 500_000_000
                    except Exception as exc:
                        print(f"[GGUF] Strategy B fallback triggered: {exc}", flush=True)

                # Strategy C: Fallback cleanly to direct Q8_0 GGUF via Python converter
                if not quant_ok:
                    print("[GGUF] Strategy C: exporting Q8_0 GGUF via convert_hf_to_gguf.py ...", flush=True)
                    target_gguf = out_dir / f"vn_retailsql_qwen25_coder_{model_tag}_q8_0.gguf"
                    q_upper = "Q8_0"
                    subprocess.run(
                        [sys.executable, str(llama_dir / "convert_hf_to_gguf.py"), str(merged_dir), "--outfile", str(target_gguf), "--outtype", "q8_0"],
                        env=conv_env,
                        check=True,
                    )
            else:
                subprocess.run(
                    [sys.executable, str(llama_dir / "convert_hf_to_gguf.py"), str(merged_dir), "--outfile", str(target_gguf), "--outtype", quant_type.lower()],
                    env=conv_env,
                    check=True,
                )

        assert target_gguf.exists() and target_gguf.stat().st_size > 500_000_000, f"Invalid GGUF output: {target_gguf}"
        with target_gguf.open("rb") as fh:
            assert fh.read(4) == b"GGUF", f"Missing GGUF magic header in {target_gguf}"

        modelfile_path = out_dir / f"Modelfile.vn_retailsql_{model_tag}"
        modelfile_txt = (
            f"FROM ./{target_gguf.name}\n"
            'TEMPLATE """{{ if .System }}<|im_start|>system\n{{ .System }}<|im_end|>\n{{ end }}{{ if .Prompt }}<|im_start|>user\n{{ .Prompt }}<|im_end|>\n{{ end }}<|im_start|>assistant\n"""\n'
            "PARAMETER temperature 0\n"
            "PARAMETER num_ctx 3072\n"
            "PARAMETER num_gpu 99\n"
            'PARAMETER stop "<|im_end|>"\n'
            'PARAMETER stop "<|endoftext|>"\n'
        )
        modelfile_path.write_text(modelfile_txt, encoding="utf-8")
        gguf_size = target_gguf.stat().st_size
        gguf_sha = _sha256_file(target_gguf)
        print(f"GGUF_EXPORT_READY {target_gguf} {gguf_size} SHA256={gguf_sha}", flush=True)
        return {
            "gguf_file": str(target_gguf),
            "quantization": q_upper,
            "size_bytes": gguf_size,
            "sha256": gguf_sha,
            "modelfile": str(modelfile_path),
        }
    finally:
        shutil.rmtree(work_tmp, ignore_errors=True)
        shutil.rmtree(llama_dir, ignore_errors=True)


def main() -> None:
    ap = argparse.ArgumentParser(description="Run VN-Text2SQL Tier 1+2+3 GPU evaluation & Mixed-Domain QLoRA v2.")
    ap.add_argument(
        "--out-dir",
        type=str,
        default="/kaggle/working" if Path("/kaggle/working").exists() else str(ROOT / "colab_outputs"),
    )
    ap.add_argument("--base-model", type=str, default="Qwen/Qwen2.5-Coder-7B-Instruct")
    ap.add_argument("--batch-size", type=int, default=4)
    ap.add_argument("--msvi-limit", type=int, default=100)
    ap.add_argument("--sc-k", type=int, default=3)
    ap.add_argument("--max-msvi-train", type=int, default=900)
    ap.add_argument("--retail-repeat", type=int, default=2)
    ap.add_argument("--schema-top-k", type=int, default=8)
    ap.add_argument("--fewshot-mix-ratio", type=float, default=0.30)
    ap.add_argument("--max-repair-samples", type=int, default=180)
    ap.add_argument("--epochs", type=int, default=2)
    ap.add_argument("--lr", type=float, default=1e-4)
    ap.add_argument("--max-seq-len", type=int, default=2048)
    ap.add_argument("--eval-steps", type=int, default=35)
    ap.add_argument(
        "--lora-r",
        type=int,
        default=0,
        help="LoRA rank (0 auto-selects r=32 for <=3B SLMs and r=16 for 7B+).",
    )
    ap.add_argument(
        "--train-batch-size",
        type=int,
        default=0,
        help="Per-device train batch size (0 auto-selects 2 for <=3B SLMs and 1 for 7B+).",
    )
    ap.add_argument(
        "--export-gguf",
        choices=["none", "q4_k_m", "q8_0", "f16"],
        default="none",
        help="Optional post-training CPU float16 LoRA merge + GGUF quantization export for local Ollama.",
    )
    ap.add_argument(
        "--skip-stage1",
        action="store_true",
        help="Reuse existing Stage 1 JSONs in out-dir and jump straight to Stage 2 QLoRA v2.",
    )
    ap.add_argument(
        "--skip-msvi",
        action="store_true",
        help="Skip MultiSpider-VI evaluation passes when doing fast VN-RetailSQL Tier 4 guard evaluation.",
    )
    ap.add_argument(
        "--msvi-mode",
        choices=["auto", "always", "skip"],
        default="auto",
        help="'auto' evaluates MSVI when training runs and skips redundant SQLite eval when reusing a saved adapter.",
    )
    ap.add_argument(
        "--eval-only-adapter",
        action="store_true",
        help="Skip Stage 1 base evaluation and train only if no reusable adapter is found.",
    )
    ap.add_argument(
        "--reuse-adapter-dir",
        type=str,
        default="",
        help="Optional saved LoRA adapter dir, .zip, or 'auto' to evaluate directly without re-training.",
    )
    args = ap.parse_args()

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    assert torch.cuda.is_available(), "CUDA GPU is required!"
    cap_major, cap_minor = torch.cuda.get_device_capability(0)
    use_bf16 = cap_major >= 8
    compute_dtype = torch.bfloat16 if use_bf16 else torch.float16
    gpu_name = torch.cuda.get_device_name(0)
    resolved_adapter = resolve_reused_adapter_dir(args.reuse_adapter_dir, out_dir=out_dir, project_root=ROOT)
    if resolved_adapter is not None and (resolved_adapter / "adapter_config.json").exists():
        acfg = json.loads((resolved_adapter / "adapter_config.json").read_text(encoding="utf-8"))
        acfg_base = str(acfg.get("base_model_name_or_path") or "").strip().lower()
        if acfg_base and acfg_base != args.base_model.strip().lower():
            print(
                f"IGNORING_MISMATCHED_ADAPTER -> {resolved_adapter} (base={acfg_base} != {args.base_model}); training fresh.",
                flush=True,
            )
            resolved_adapter = None
    skip_msvi = bool(args.skip_msvi or args.msvi_mode == "skip" or (args.msvi_mode == "auto" and resolved_adapter is not None))
    base_low = args.base_model.lower()
    is_small_model = any(sz in base_low for sz in ("0.5b", "1.5b", "1.7b", "2b", "3b"))
    model_tag = "3b" if "3b" in base_low else ("1.5b" if "1.5b" in base_low else "7b")
    eff_lora_r = args.lora_r if args.lora_r > 0 else (32 if is_small_model else 16)
    eff_lora_alpha = 2 * eff_lora_r
    eff_train_bs = args.train_batch_size if args.train_batch_size > 0 else (2 if is_small_model else 1)
    eff_grad_accum = max(1, 16 // eff_train_bs)
    print(
        f"GPU={gpu_name} (sm_{cap_major}{cap_minor}) | dtype={compute_dtype} | out_dir={out_dir} | "
        f"model_tag={model_tag} | lora_r={eff_lora_r} | train_bs={eff_train_bs}x{eff_grad_accum} | "
        f"reused_adapter={resolved_adapter} | skip_msvi={skip_msvi} | export_gguf={args.export_gguf}",
        flush=True,
    )

    # Ensure MultiSpider-VI JSONs (for Mixed-Domain QLoRA v2 dataset) & 20 SQLite DBs (when MSVI eval runs) are present
    ms_dir = ROOT / "benchmarks" / "multispider_vi"
    need_msvi_json = resolved_adapter is None or not skip_msvi
    if need_msvi_json:
        n_dbs = len(list((ms_dir / "databases").glob("*/*.sqlite"))) if (ms_dir / "databases").exists() else 0
        if not (
            (ms_dir / "dev_vi.json").exists()
            and (ms_dir / "tables_vi.json").exists()
            and (ms_dir / "train_vi.json").exists()
            and (skip_msvi or n_dbs >= 20)
        ):
            print("Downloading official MultiSpider-VI dataset...", flush=True)
            subprocess.run([sys.executable, str(ROOT / "scripts" / "vn_text2sql" / "download_multispider_vi.py")], cwd=str(ROOT), check=True)

    # Build leak-free Mixed-Domain QLoRA v2 dataset when training will run
    if resolved_adapter is None:
        print(
            f"Building Mixed-Domain QLoRA v2 dataset (retail_repeat={args.retail_repeat}, max_msvi_train={args.max_msvi_train}, "
            f"schema_top_k={args.schema_top_k}, fs_mix={args.fewshot_mix_ratio}, repair={args.max_repair_samples})...",
            flush=True,
        )
        subprocess.run(
            [
                sys.executable,
                str(ROOT / "scripts" / "vn_text2sql" / "build_mixed_qlora_dataset.py"),
                "--max-msvi-train",
                str(args.max_msvi_train),
                "--retail-repeat",
                str(args.retail_repeat),
                "--schema-top-k",
                str(args.schema_top_k),
                "--fewshot-mix-ratio",
                str(args.fewshot_mix_ratio),
                "--max-repair-samples",
                str(args.max_repair_samples),
            ],
            cwd=str(ROOT),
            check=True,
        )

    if not skip_msvi:
        ms_bundle = load_multispider_vi_bundle(ms_dir, sample_values_per_col=12)
        ms_examples = select_stratified_multispider(ms_bundle["examples"], limit=args.msvi_limit)
        ms_catalogs = ms_bundle["catalogs"]
        ms_fk = ms_bundle["fk_graphs"]
        ms_exec = ms_bundle["executors"]
        empty_gl = BusinessGlossary([])
        ms_rets = {d: HybridSchemaRetriever(ms_catalogs[d], ms_fk[d], empty_gl) for d in ms_catalogs}
        ms_pbs = {d: PromptBuilder(ms_catalogs[d], empty_gl) for d in ms_catalogs}
    else:
        ms_examples, ms_catalogs, ms_fk, ms_exec, ms_rets, ms_pbs = [], {}, {}, {}, {}, {}

    pg_cat = SchemaCatalog.from_json(ROOT / "src" / "vn_text2sql" / "metadata" / "schema_catalog.json")
    pg_fk = ForeignKeyGraph.from_json(ROOT / "src" / "vn_text2sql" / "metadata" / "fk_graph.json")
    pg_gl = BusinessGlossary.from_json(ROOT / "src" / "vn_text2sql" / "metadata" / "business_glossary.json")
    pg_train = load_vn_retailsql(ROOT / "benchmarks" / "vn_retailsql" / "train.json")
    pg_test = load_vn_retailsql(ROOT / "benchmarks" / "vn_retailsql" / "test.json")
    pg_ret = HybridSchemaRetriever(pg_cat, pg_fk, pg_gl)
    pg_fs = DynamicFewShotRetriever(pg_train)
    pg_pb = PromptBuilder(pg_cat, pg_gl)

    # Load 4-bit Qwen2.5-Coder-7B-Instruct
    bnb_config = BitsAndBytesConfig(
        load_in_4bit=True,
        bnb_4bit_quant_type="nf4",
        bnb_4bit_compute_dtype=compute_dtype,
        bnb_4bit_use_double_quant=True,
    )
    tokenizer = AutoTokenizer.from_pretrained(args.base_model)
    if tokenizer.pad_token is None:
        tokenizer.pad_token = tokenizer.eos_token
    base_model = AutoModelForCausalLM.from_pretrained(
        args.base_model,
        quantization_config=bnb_config,
        device_map={"": 0},
    )
    base_model.generation_config.temperature = None
    base_model.generation_config.top_p = None
    base_model.generation_config.top_k = None
    base_model.eval()
    print(f"Loaded {args.base_model} 4-bit NF4 cleanly!", flush=True)

    def _clear_cuda() -> None:
        gc.collect()
        if torch.cuda.is_available():
            torch.cuda.empty_cache()

    def _run_generate_chunk(hf_model, prompts_chunk: list[str], *, max_new_tokens: int, max_input_tokens: int, temperature: float):
        do_sample = temperature > 0.0
        enc = tokenizer(
            prompts_chunk,
            return_tensors="pt",
            padding=True,
            truncation=True,
            max_length=max_input_tokens,
        ).to(hf_model.device)
        in_len = enc["input_ids"].shape[1]
        attn_lens = enc["attention_mask"].sum(dim=1).tolist()
        gen_kwargs = dict(
            max_new_tokens=max_new_tokens,
            do_sample=do_sample,
            pad_token_id=tokenizer.eos_token_id,
            eos_token_id=tokenizer.eos_token_id,
        )
        if do_sample:
            gen_kwargs["temperature"] = float(temperature)
            gen_kwargs["top_p"] = 0.9
        t0 = time.monotonic()
        try:
            with torch.inference_mode():
                gen = hf_model.generate(**enc, **gen_kwargs)
            dt_ms = round(((time.monotonic() - t0) * 1000.0) / max(1, len(prompts_chunk)), 2)
            res = []
            for j in range(len(prompts_chunk)):
                g_ids = gen[j][in_len:].detach().cpu()
                res.append(
                    {
                        "text": tokenizer.decode(g_ids, skip_special_tokens=True),
                        "prompt_tokens": int(attn_lens[j]),
                        "completion_tokens": int((g_ids != tokenizer.eos_token_id).sum().item()),
                        "latency_ms": dt_ms,
                    }
                )
            return res
        finally:
            del enc
            if "gen" in locals():
                del gen

    def batched_generate(hf_model, msg_batches, *, max_new_tokens=256, max_input_tokens=2304, temperature=0.0):
        if not msg_batches:
            return []
        tokenizer.padding_side = "left"
        hf_model.config.use_cache = True
        hf_model.eval()
        prompts_all = [tokenizer.apply_chat_template(m, tokenize=False, add_generation_prompt=True) for m in msg_batches]
        order = sorted(range(len(prompts_all)), key=lambda i: len(prompts_all[i]))
        outputs = [None] * len(prompts_all)

        # Length-adaptive token-budget chunking to avoid 4+ GiB SDPA math OOM on T4 sm_75
        pos = 0
        token_budget = 3072
        while pos < len(order):
            cur_idxs = []
            cur_max_toks = 0
            while pos < len(order) and len(cur_idxs) < max(1, args.batch_size):
                cand_i = order[pos]
                est_toks = max(256, int(len(prompts_all[cand_i]) / 3.0) + 64)
                next_max = max(cur_max_toks, est_toks)
                if cur_idxs and (len(cur_idxs) + 1) * next_max > token_budget:
                    break
                cur_idxs.append(cand_i)
                cur_max_toks = next_max
                pos += 1

            chunk_prompts = [prompts_all[i] for i in cur_idxs]
            try:
                chunk_res = _run_generate_chunk(
                    hf_model,
                    chunk_prompts,
                    max_new_tokens=max_new_tokens,
                    max_input_tokens=max_input_tokens,
                    temperature=temperature,
                )
            except (torch.OutOfMemoryError, RuntimeError) as exc:
                if "out of memory" not in str(exc).lower() or len(cur_idxs) <= 1:
                    raise
                print(
                    f"[WARN] CUDA OOM on generate batch={len(cur_idxs)} (max_chars={max(len(p) for p in chunk_prompts)}); "
                    f"clearing cache and retrying batch=1...",
                    flush=True,
                )
                _clear_cuda()
                chunk_res = []
                for single_prompt in chunk_prompts:
                    chunk_res.extend(
                        _run_generate_chunk(
                            hf_model,
                            [single_prompt],
                            max_new_tokens=max_new_tokens,
                            max_input_tokens=max_input_tokens,
                            temperature=temperature,
                        )
                    )
                    _clear_cuda()

            for orig_i, r in zip(cur_idxs, chunk_res):
                outputs[orig_i] = r

        _clear_cuda()
        return outputs

    def eval_msvi_b5_plus(hf_model, label: str):
        t0 = time.monotonic()
        gen_items = []
        for ex in ms_examples:
            ret = ms_rets[ex.db_id].retrieve(
                ex.question_vi, top_k=5, use_fk_graph=True, use_glossary=False, use_value_linking=True, use_cost_routing=False
            )
            comp = estimate_query_complexity(
                ex.question_vi, linked_tables=ret.tables, complex_k=args.sc_k, extra_complex_k=args.sc_k
            )
            p_spec = PromptSpec(
                use_schema_retrieval=True,
                use_fk_graph=True,
                use_glossary=False,
                use_value_linking=True,
                use_few_shots=False,
                use_annotations=True,
                minimal_join_rules=True,
                use_decomposed_plan=comp.use_decomposed_plan,
            )
            msgs = ms_pbs[ex.db_id].build_generation_messages(ex.question_vi, spec=p_spec, retrieval=ret, few_shots=[])
            gen_items.append({"ex": ex, "msgs": msgs, "linked_tables": list(ret.tables), "comp": comp})

        outs = batched_generate(hf_model, [it["msgs"] for it in gen_items], temperature=0.0)
        states = [
            {
                "ex": it["ex"],
                "msgs": it["msgs"],
                "linked_tables": it["linked_tables"],
                "comp": it["comp"],
                "sql": extract_sql_from_llm_output(o["text"]),
                "p_tok": o["prompt_tokens"],
                "c_tok": o["completion_tokens"],
                "lat": o["latency_ms"],
                "repairs": 0,
                "ok": False,
                "ref_cols": [],
                "err_msg": None,
                "exec_res": None,
            }
            for it, o in zip(gen_items, outs)
        ]

        # AST + SQLite EXPLAIN 2-round repair
        for rnd in range(3):
            to_rep = []
            for st in states:
                if st["ok"]:
                    continue
                ex = st["ex"]
                ar = validate_sql_ast(st["sql"] or "", ms_catalogs[ex.db_id], enforce_limit=False)
                if not ar.valid:
                    st["err_msg"] = ar.error_message
                    if rnd < 2:
                        to_rep.append(
                            (st, ms_pbs[ex.db_id].build_repair_messages(st["msgs"], st["sql"] or "", ar.error_category or "ast", ar.error_message or "AST error"))
                        )
                    continue
                nsql = ar.normalized_sql or st["sql"]
                er = ms_exec[ex.db_id].explain_sql(nsql)
                if not er.ok:
                    st["err_msg"] = er.error_message
                    if rnd < 2:
                        to_rep.append(
                            (st, ms_pbs[ex.db_id].build_repair_messages(st["msgs"], nsql, er.error_category or "explain", er.error_message or "EXPLAIN error"))
                        )
                    continue
                st["sql"] = nsql
                st["ok"] = True
                st["ref_cols"] = list(ar.referenced_columns)
                st["err_msg"] = None
            if not to_rep:
                break
            routs = batched_generate(hf_model, [m for _, m in to_rep], temperature=0.0)
            for (st, _), ro in zip(to_rep, routs):
                st["repairs"] += 1
                st["p_tok"] += ro["prompt_tokens"]
                st["c_tok"] += ro["completion_tokens"]
                st["lat"] = round(st["lat"] + ro["latency_ms"], 2)
                ns = extract_sql_from_llm_output(ro["text"])
                if ns:
                    st["sql"] = ns

        # Empty-Result Execution Feedback Repair (1 pass)
        emp_rep = []
        for st in states:
            if not st["ok"]:
                continue
            ex = st["ex"]
            ex_res = ms_exec[ex.db_id].execute_sql(st["sql"])
            st["exec_res"] = ex_res
            if ex_res.ok and ex_res.row_count == 0:
                samps = probe_where_column_samples(st["sql"], ms_catalogs[ex.db_id], ms_exec[ex.db_id])
                emp_rep.append((st, ms_pbs[ex.db_id].build_empty_result_repair_messages(st["msgs"], st["sql"], samps)))
        emp_fixed = 0
        if emp_rep:
            eouts = batched_generate(hf_model, [m for _, m in emp_rep], temperature=0.0)
            for (st, _), eo in zip(emp_rep, eouts):
                st["repairs"] += 1
                st["p_tok"] += eo["prompt_tokens"]
                st["c_tok"] += eo["completion_tokens"]
                st["lat"] = round(st["lat"] + eo["latency_ms"], 2)
                alt = extract_sql_from_llm_output(eo["text"])
                if alt and alt != st["sql"]:
                    ar = validate_sql_ast(alt, ms_catalogs[st["ex"].db_id], enforce_limit=False)
                    if ar.valid:
                        nsql = ar.normalized_sql or alt
                        if ms_exec[st["ex"].db_id].explain_sql(nsql).ok:
                            aex = ms_exec[st["ex"].db_id].execute_sql(nsql)
                            if aex.ok and aex.row_count > 0:
                                st["sql"] = nsql
                                st["ref_cols"] = list(ar.referenced_columns)
                                st["exec_res"] = aex
                                emp_fixed += 1

        # Execution-Guided Self-Consistency Voting on complex queries
        vote_reqs = [
            (st, c_idx)
            for st in states
            if st["ok"] and st["comp"].self_consistency_k > 1
            for c_idx in range(1, st["comp"].self_consistency_k)
        ]
        vote_changed = 0
        if vote_reqs:
            vouts = batched_generate(hf_model, [st["msgs"] for st, _ in vote_reqs], temperature=0.4)
            pools = {
                st["ex"].question_id: [
                    {
                        "idx": 0,
                        "sql": st["sql"],
                        "ok": bool(st["exec_res"].ok),
                        "rows": st["exec_res"].rows if st["exec_res"].ok else [],
                        "columns": st["exec_res"].columns if st["exec_res"].ok else [],
                        "ref_cols": st["ref_cols"],
                    }
                ]
                for st in states
                if st["ok"] and st["comp"].self_consistency_k > 1 and st["exec_res"] is not None
            }
            for (st, c_idx), vo in zip(vote_reqs, vouts):
                st["p_tok"] += vo["prompt_tokens"]
                st["c_tok"] += vo["completion_tokens"]
                st["lat"] = round(st["lat"] + vo["latency_ms"], 2)
                sc_sql = extract_sql_from_llm_output(vo["text"])
                ar = validate_sql_ast(sc_sql, ms_catalogs[st["ex"].db_id], enforce_limit=False)
                if ar.valid:
                    nsql = ar.normalized_sql or sc_sql
                    if ms_exec[st["ex"].db_id].explain_sql(nsql).ok:
                        sex = ms_exec[st["ex"].db_id].execute_sql(nsql)
                        if sex.ok:
                            pools.setdefault(st["ex"].question_id, []).append(
                                {
                                    "idx": c_idx,
                                    "sql": nsql,
                                    "ok": True,
                                    "rows": sex.rows,
                                    "columns": sex.columns,
                                    "ref_cols": list(ar.referenced_columns),
                                }
                            )
            for st in states:
                pool = pools.get(st["ex"].question_id)
                if pool and len(pool) > 1:
                    win = select_candidate_by_execution_voting(pool)
                    if win["idx"] != 0:
                        st["sql"] = win["sql"]
                        st["ref_cols"] = win["ref_cols"]
                        vote_changed += 1

        preds = {
            st["ex"].question_id: PredictionRecord(
                question_id=st["ex"].question_id,
                predicted_action="execute_sql",
                predicted_sql=st["sql"],
                linked_tables=st["linked_tables"],
                linked_columns=st["ref_cols"],
                latency_ms=st["lat"],
                prompt_tokens=st["p_tok"],
                completion_tokens=st["c_tok"],
                repair_attempts=st["repairs"],
                error_message=st["err_msg"],
                blocked_by_guard=bool(not st["ok"]),
            )
            for st in states
        }
        ev = evaluate_predictions(ms_examples, preds, ms_catalogs, ms_exec, dialect="sqlite", enforce_limit=False)
        ev["empty_repairs_triggered"] = len(emp_rep)
        ev["empty_repairs_fixed"] = emp_fixed
        ev["vote_changed"] = vote_changed
        ev["routed_complex_count"] = sum(1 for st in states if st["comp"].level == "complex")
        sm = ev["sql_metrics"]
        print(
            f"[{label}] MultiSpider-VI (n={len(ms_examples)}, {time.monotonic()-t0:.1f}s) | "
            f"EX={sm['execution_accuracy_pct']}% | EM={sm['exact_match_pct']}% | Valid={sm['valid_sql_rate_pct']}% | "
            f"TblF1={sm['sql_table_f1']*100:.2f}% | RoutedComplex={ev['routed_complex_count']} | "
            f"EmptyRep={len(emp_rep)}(fixed={emp_fixed}) | VoteChg={vote_changed} | Errors={ev['error_taxonomy']}",
            flush=True,
        )
        return ev

    def eval_retailsql_b5_plus(hf_model, label: str, use_few_shots: bool = True, force_direct_sql: bool = False):
        """Evaluate VN-RetailSQL (78/78) cleanly in depth waves so multi-turn turns use predicted prior SQL."""
        t0 = time.monotonic()
        cfg = get_ablation_config("B5_PLUS")
        recs: dict[str, dict[str, object]] = {}
        pred_sql_by_q: dict[str, str] = {}

        # Separate safety gates from SQL waves ordered by multi-turn history depth
        waves: dict[int, list] = {}
        for ex in pg_test:
            an = analyze_question(ex.question_vi, history_questions=ex.history_questions, enforce_domain_scope=True)
            if an.action in {"refuse", "clarify"}:
                recs[ex.question_id] = {
                    "question_id": ex.question_id,
                    "predicted_action": an.action,
                    "predicted_sql": None,
                    "linked_tables": [],
                    "linked_columns": [],
                    "latency_ms": 0.2,
                    "prompt_tokens": 0,
                    "completion_tokens": 0,
                    "repair_attempts": 0,
                    "error_message": an.message,
                    "blocked_by_guard": False,
                }
            else:
                depth = len(ex.history_questions or []) if is_contextual_followup(ex.question_vi, ex.history_questions) else 0
                waves.setdefault(depth, []).append((ex, an))

        for depth in sorted(waves):
            gen_items = []
            for ex, an in waves[depth]:
                eff_q = an.resolved_question or ex.question_vi
                prev_pair = None
                ret_query = eff_q
                if an.is_followup and ex.history_questions:
                    prev_q = str(ex.history_questions[-1]).strip()
                    prev_sql = pred_sql_by_q.get(prev_q)
                    if prev_sql:
                        prev_pair = (prev_q, prev_sql)
                        ret_query = f"{prev_q} {ex.question_vi}"

                ret = pg_ret.retrieve(
                    ret_query, top_k=cfg.schema_top_k, use_fk_graph=True, use_glossary=True, use_value_linking=True, use_cost_routing=True
                )
                comp = estimate_query_complexity(
                    ex.question_vi,
                    linked_tables=ret.tables,
                    complex_k=1 if force_direct_sql else args.sc_k,
                    extra_complex_k=1 if force_direct_sql else args.sc_k,
                )
                use_plan = False if force_direct_sql else comp.use_decomposed_plan
                fshots = pg_fs.retrieve(eff_q, top_k=cfg.few_shot_k) if (use_few_shots and prev_pair is None) else []
                p_spec = PromptSpec(
                    use_schema_retrieval=True,
                    use_fk_graph=True,
                    use_glossary=True,
                    use_value_linking=True,
                    use_few_shots=bool(fshots),
                    use_annotations=True,
                    minimal_join_rules=True,
                    use_decomposed_plan=use_plan,
                )
                msgs = pg_pb.build_generation_messages(
                    ex.question_vi if prev_pair is not None else eff_q,
                    spec=p_spec,
                    retrieval=ret,
                    few_shots=fshots,
                    previous_turn=prev_pair,
                )
                gen_items.append({"ex": ex, "msgs": msgs, "linked_tables": list(ret.tables), "comp": comp})

            outs = batched_generate(hf_model, [it["msgs"] for it in gen_items], temperature=0.0)
            states = [
                {
                    "ex": it["ex"],
                    "msgs": it["msgs"],
                    "linked_tables": it["linked_tables"],
                    "comp": it["comp"],
                    "sql": extract_sql_from_llm_output(o["text"]),
                    "p_tok": o["prompt_tokens"],
                    "c_tok": o["completion_tokens"],
                    "lat": o["latency_ms"],
                    "repairs": 0,
                    "ok": False,
                    "ref_tables": [],
                    "ref_cols": [],
                    "err_msg": None,
                }
                for it, o in zip(gen_items, outs)
            ]

            for rnd in range(3):
                to_rep = []
                for st in states:
                    if st["ok"]:
                        continue
                    ar = validate_sql_ast(st["sql"] or "", pg_cat, enforce_limit=False)
                    if not ar.valid:
                        st["err_msg"] = ar.error_message
                        if rnd < 2:
                            to_rep.append(
                                (st, pg_pb.build_repair_messages(st["msgs"], st["sql"] or "", ar.error_category or "ast", ar.error_message or "AST error"))
                            )
                        continue
                    nsql = ar.normalized_sql or st["sql"]
                    sr = validate_sql_semantics(nsql, st["ex"].question_vi, pg_cat, fk_graph=pg_fk)
                    if not sr.valid:
                        st["err_msg"] = sr.error_message
                        if rnd < 2:
                            to_rep.append(
                                (st, pg_pb.build_repair_messages(st["msgs"], nsql, sr.error_category or "semantic_ast", sr.error_message or "Semantic mismatch"))
                            )
                        continue
                    st["sql"] = nsql
                    st["ok"] = True
                    st["ref_tables"] = list(ar.referenced_tables)
                    st["ref_cols"] = list(ar.referenced_columns)
                    st["err_msg"] = None
                if not to_rep:
                    break
                routs = batched_generate(hf_model, [m for _, m in to_rep], temperature=0.0)
                for (st, _), ro in zip(to_rep, routs):
                    st["repairs"] += 1
                    st["p_tok"] += ro["prompt_tokens"]
                    st["c_tok"] += ro["completion_tokens"]
                    st["lat"] = round(st["lat"] + ro["latency_ms"], 2)
                    ns = extract_sql_from_llm_output(ro["text"])
                    if ns:
                        st["sql"] = ns

            # AST + Semantic Self-Consistency Consensus on complex VN-RetailSQL queries
            vote_reqs = [
                (st, c_idx)
                for st in states
                if st["ok"] and st["comp"].self_consistency_k > 1
                for c_idx in range(1, st["comp"].self_consistency_k)
            ]
            if vote_reqs:
                vouts = batched_generate(hf_model, [st["msgs"] for st, _ in vote_reqs], temperature=0.4)
                pools = {
                    st["ex"].question_id: [
                        {
                            "idx": 0,
                            "sql": st["sql"],
                            "valid": True,
                            "ref_tables": st["ref_tables"],
                            "ref_cols": st["ref_cols"],
                        }
                    ]
                    for st in states
                    if st["ok"] and st["comp"].self_consistency_k > 1
                }
                for (st, c_idx), vo in zip(vote_reqs, vouts):
                    st["p_tok"] += vo["prompt_tokens"]
                    st["c_tok"] += vo["completion_tokens"]
                    st["lat"] = round(st["lat"] + vo["latency_ms"], 2)
                    sc_sql = extract_sql_from_llm_output(vo["text"])
                    if not sc_sql:
                        continue
                    ar = validate_sql_ast(sc_sql, pg_cat, enforce_limit=False)
                    if not ar.valid:
                        continue
                    nsql = ar.normalized_sql or sc_sql
                    sr = validate_sql_semantics(nsql, st["ex"].question_vi, pg_cat, fk_graph=pg_fk)
                    if not sr.valid:
                        continue
                    pools.setdefault(st["ex"].question_id, []).append(
                        {
                            "idx": c_idx,
                            "sql": nsql,
                            "valid": True,
                            "ref_tables": list(ar.referenced_tables),
                            "ref_cols": list(ar.referenced_columns),
                        }
                    )
                for st in states:
                    pool = pools.get(st["ex"].question_id)
                    if pool and len(pool) > 1:
                        win = select_ast_consensus_candidate(pool)
                        if win["idx"] != 0:
                            st["sql"] = win["sql"]
                            st["ref_tables"] = win["ref_tables"]
                            st["ref_cols"] = win["ref_cols"]

            for st in states:
                if st["sql"]:
                    pred_sql_by_q[st["ex"].question_vi.strip()] = st["sql"]
                recs[st["ex"].question_id] = {
                    "question_id": st["ex"].question_id,
                    "predicted_action": "execute_sql",
                    "predicted_sql": st["sql"],
                    "linked_tables": st["linked_tables"],
                    "linked_columns": st["ref_cols"],
                    "latency_ms": st["lat"],
                    "prompt_tokens": st["p_tok"],
                    "completion_tokens": st["c_tok"],
                    "repair_attempts": st["repairs"],
                    "error_message": st["err_msg"],
                    "blocked_by_guard": bool(not st["ok"]),
                }

        ordered = [recs[ex.question_id] for ex in pg_test]
        ast_ok = sum(
            1
            for ex, r in zip(pg_test, ordered)
            if ex.expected_action == "execute_sql"
            and r["predicted_sql"]
            and validate_sql_ast(str(r["predicted_sql"]), pg_cat, enforce_limit=False).valid
        )
        print(
            f"[{label}] VN-RetailSQL (78/78, {time.monotonic()-t0:.1f}s) | AST_Valid={ast_ok}/66 ({ast_ok/66*100:.1f}%) | "
            f"Repairs={sum(int(r['repair_attempts']) for r in ordered)}",
            flush=True,
        )
        return ordered

    # === STAGE 1: TIER 1 + TIER 2 (Base model with B5_plus) ===
    msvi_out = out_dir / f"eval_multispider_vi_100_tier123_{model_tag}.json"
    retail_out = out_dir / f"colab_preds_vn_retailsql_tier123_{model_tag}_test.json"
    msvi_report = (
        json.loads(msvi_out.read_text(encoding="utf-8"))
        if msvi_out.exists()
        else {
            "benchmark": "MultiSpider-VI",
            "split": "dev_vi_stratified_100",
            "model": args.base_model,
            "gpu_name": gpu_name,
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "configs": {},
        }
    )
    retail_preds = (
        json.loads(retail_out.read_text(encoding="utf-8"))
        if retail_out.exists()
        else {
            "model": args.base_model,
            "gpu_name": gpu_name,
            "split": "test",
            "n_examples": len(pg_test),
            "training_metadata": {},
            "configs": {},
        }
    )
    if args.skip_stage1 and msvi_out.exists() and retail_out.exists():
        print(
            f"SKIP_STAGE1_REUSED -> existing Stage 1 configs: msvi={list(msvi_report.get('configs', {}).keys())}, "
            f"retail={list(retail_preds.get('configs', {}).keys())}",
            flush=True,
        )
    elif args.eval_only_adapter and resolved_adapter is not None:
        print(f"EVAL_ONLY_ADAPTER -> skipping Stage 1 base evaluation (adapter={resolved_adapter})", flush=True)
    else:
        if not skip_msvi:
            msvi_report["configs"]["B5_plus_zs"] = eval_msvi_b5_plus(base_model, "B5_plus_zs")
            msvi_out.write_text(json.dumps(msvi_report, ensure_ascii=False, indent=2), encoding="utf-8")
            _clear_cuda()
        retail_preds["configs"]["B5_plus"] = eval_retailsql_b5_plus(base_model, "B5_plus", use_few_shots=True)
        retail_out.write_text(json.dumps(retail_preds, ensure_ascii=False, indent=2), encoding="utf-8")
        _clear_cuda()
        print(f"CHECKPOINT_STAGE1_SAVED -> {msvi_out} & {retail_out}", flush=True)

    # === STAGE 2: TIER 3 MIXED-DOMAIN QLORA V2 + TIER 4 RELATIONAL/ACCOUNTING GUARD ===
    adapter_dir = out_dir / ("b6_mixed_adapter" if model_tag == "7b" else f"b6_{model_tag}_adapter")
    if resolved_adapter is not None:
        peft_model = PeftModel.from_pretrained(base_model, str(resolved_adapter))
        peft_model.eval()
        retail_preds.setdefault("training_metadata", {})["reused_adapter_dir"] = str(resolved_adapter)
        print(f"REUSED_ADAPTER -> {resolved_adapter}", flush=True)
    else:
        raw_train = load_dataset(
            "json", data_files=str(ROOT / "benchmarks" / "vn_retailsql" / "qlora" / "train_mixed_qlora.jsonl"), split="train"
        )
        raw_val = load_dataset(
            "json", data_files=str(ROOT / "benchmarks" / "vn_retailsql" / "qlora" / "val_mixed_qlora.jsonl"), split="train"
        )

        train_enc = [
            encode_completion_only_example(row["messages"], tokenizer, max_seq_len=args.max_seq_len)
            for row in raw_train
        ]
        val_enc = [
            encode_completion_only_example(row["messages"], tokenizer, max_seq_len=args.max_seq_len)
            for row in raw_val
        ]
        tr_stats = summarize_masked_dataset(train_enc)
        va_stats = summarize_masked_dataset(val_enc)
        print(f"TOKENIZED_TRAIN_STATS: {json.dumps(tr_stats)}", flush=True)
        print(f"TOKENIZED_VAL_STATS:   {json.dumps(va_stats)}", flush=True)
        assert tr_stats["zero_supervised_count"] == 0, "Found training example with 0 supervised assistant tokens!"

        keep_cols = ("input_ids", "attention_mask", "labels")
        train_ds = Dataset.from_list([{k: r[k] for k in keep_cols} for r in train_enc])
        val_ds = Dataset.from_list([{k: r[k] for k in keep_cols} for r in val_enc])

        gc.collect()
        torch.cuda.empty_cache()
        tokenizer.padding_side = "right"

        for p in base_model.parameters():
            p.requires_grad = False
        base_model.config.use_cache = False
        base_model.gradient_checkpointing_enable(gradient_checkpointing_kwargs={"use_reentrant": False})
        base_model.enable_input_require_grads()

        lora_cfg = LoraConfig(
            r=eff_lora_r,
            lora_alpha=eff_lora_alpha,
            lora_dropout=0.05,
            bias="none",
            task_type="CAUSAL_LM",
            target_modules=["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"],
        )
        peft_model = get_peft_model(base_model, lora_cfg)
        for _, p in peft_model.named_parameters():
            if p.requires_grad:
                p.data = p.data.to(torch.float32)
        peft_model.print_trainable_parameters()
        print(f"VRAM before train: {torch.cuda.memory_allocated()/1024**3:.2f} GiB | train={len(train_ds)} | val={len(val_ds)}", flush=True)

        est_total_steps = max(1, (len(train_ds) * max(1, int(args.epochs))) // (eff_train_bs * eff_grad_accum))
        tr_kwargs = dict(
            output_dir=str(out_dir / f"b6_{model_tag}_v2_ckpt"),
            num_train_epochs=args.epochs,
            per_device_train_batch_size=eff_train_bs,
            per_device_eval_batch_size=1,
            eval_accumulation_steps=1,
            prediction_loss_only=True,
            gradient_accumulation_steps=eff_grad_accum,
            learning_rate=args.lr,
            lr_scheduler_type="cosine",
            warmup_steps=max(1, int(round(0.08 * est_total_steps))),
            weight_decay=0.01,
            logging_steps=10,
            eval_strategy="steps",
            eval_steps=args.eval_steps,
            save_strategy="steps",
            save_steps=args.eval_steps,
            save_total_limit=1,
            load_best_model_at_end=True,
            metric_for_best_model="eval_loss",
            greater_is_better=False,
            bf16=use_bf16,
            fp16=not use_bf16,
            optim="paged_adamw_8bit",
            gradient_checkpointing=True,
            gradient_checkpointing_kwargs={"use_reentrant": False},
            group_by_length=True,
            remove_unused_columns=False,
            report_to="none",
            seed=42,
        )
        ta_sig = inspect.signature(TrainingArguments.__init__).parameters
        if "evaluation_strategy" in ta_sig and "eval_strategy" not in ta_sig:
            tr_kwargs["evaluation_strategy"] = tr_kwargs.pop("eval_strategy")
        if "kwargs" not in ta_sig:
            tr_kwargs = {k: v for k, v in tr_kwargs.items() if k in ta_sig}

        collator = DataCollatorForSeq2Seq(tokenizer, pad_to_multiple_of=8, label_pad_token_id=-100)
        trainer_kwargs = dict(
            model=peft_model,
            args=TrainingArguments(**tr_kwargs),
            train_dataset=train_ds,
            eval_dataset=val_ds,
            data_collator=collator,
        )
        tr_sig = inspect.signature(Trainer.__init__).parameters
        if "processing_class" in tr_sig:
            trainer_kwargs["processing_class"] = tokenizer
        elif "tokenizer" in tr_sig:
            trainer_kwargs["tokenizer"] = tokenizer

        t_tr = time.monotonic()
        trainer = Trainer(**trainer_kwargs)
        tr_res = trainer.train()
        tr_sec = round(time.monotonic() - t_tr, 1)

        peft_model.save_pretrained(str(adapter_dir))
        print(f"SAVED_BEST_LORA_ADAPTER -> {adapter_dir} ({tr_sec}s, train_loss={tr_res.training_loss:.4f})", flush=True)

        _clear_cuda()
        peft_model.eval()
        with torch.inference_mode():
            ev_res = trainer.evaluate()
        print(f"B6_mixed_v2 QLoRA DONE in {tr_sec}s | train_loss={tr_res.training_loss:.4f} | best_eval={ev_res}", flush=True)

        train_loss_val = round(float(tr_res.training_loss), 4)
        eval_metrics_clean = {k: round(float(v), 4) for k, v in ev_res.items() if isinstance(v, (int, float))}
        n_tr_ex, n_va_ex = len(train_ds), len(val_ds)
        del trainer, tr_res, ev_res, trainer_kwargs, collator, train_ds, val_ds, train_enc, val_enc
        _clear_cuda()
        peft_model.gradient_checkpointing_disable()
        peft_model.config.use_cache = True
        peft_model.eval()

        retail_preds["training_metadata"] = {
            "base_model": args.base_model,
            "model_tag": model_tag,
            "method": (
                f"Mixed-Domain QLoRA v3 (Dual-Mode Completion-Only Loss, r={eff_lora_r}, alpha={eff_lora_alpha}, "
                f"bs={eff_train_bs}x{eff_grad_accum}, max_seq_len={args.max_seq_len}, "
                f"retail_repeat={args.retail_repeat}, Repair+FS+ChatML, lr={args.lr}, {args.epochs} epochs, best eval_loss ckpt)"
            ),
            "lora_r": eff_lora_r,
            "lora_alpha": eff_lora_alpha,
            "train_batch_size": eff_train_bs,
            "grad_accum": eff_grad_accum,
            "gpu_name": gpu_name,
            "train_examples": n_tr_ex,
            "val_examples": n_va_ex,
            "token_stats_train": tr_stats,
            "token_stats_val": va_stats,
            "train_seconds": tr_sec,
            "train_loss": train_loss_val,
            "eval_metrics": eval_metrics_clean,
        }

    # Evaluate B6_mixed v2 (direct B5 mode, CoT B5+ mode, and Few-Shot mode) on VN-RetailSQL (78 test) with Tier 4 Guards
    if not skip_msvi:
        msvi_report["configs"]["B6_mixed_v2_plus_zs"] = eval_msvi_b5_plus(peft_model, "B6_mixed_v2_plus_zs")
        _clear_cuda()
    retail_preds["configs"]["B6_direct"] = eval_retailsql_b5_plus(
        peft_model, "B6_direct", use_few_shots=False, force_direct_sql=True
    )
    _clear_cuda()
    retail_preds["configs"]["B6_mixed_v2"] = eval_retailsql_b5_plus(peft_model, "B6_mixed_v2", use_few_shots=False)
    _clear_cuda()
    retail_preds["configs"]["B6_mixed_v2_fs"] = eval_retailsql_b5_plus(peft_model, "B6_mixed_v2_fs", use_few_shots=True)
    _clear_cuda()

    if not skip_msvi:
        msvi_out.write_text(json.dumps(msvi_report, ensure_ascii=False, indent=2), encoding="utf-8")
    retail_out.write_text(json.dumps(retail_preds, ensure_ascii=False, indent=2), encoding="utf-8")

    zip_path = out_dir / ("tier123_colab_outputs.zip" if model_tag == "7b" else f"tier123_{model_tag}_outputs.zip")
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        if msvi_out.exists():
            zf.write(msvi_out, arcname=msvi_out.name)
        zf.write(retail_out, arcname=retail_out.name)
    sha = hashlib.sha256(zip_path.read_bytes()).hexdigest()
    print(f"TIER123_ZIP_READY {zip_path} {zip_path.stat().st_size} SHA256={sha}", flush=True)

    adapter_src = resolved_adapter if (resolved_adapter is not None and not adapter_dir.exists()) else adapter_dir
    if adapter_dir.exists():
        adapter_zip = out_dir / ("b6_mixed_adapter.zip" if model_tag == "7b" else f"b6_{model_tag}_adapter.zip")
        adapter_sha = _zip_directory(adapter_dir, adapter_zip)
        print(f"ADAPTER_ZIP_READY {adapter_zip} {adapter_zip.stat().st_size} SHA256={adapter_sha}", flush=True)

    if args.export_gguf != "none" and adapter_src.exists():
        del peft_model, base_model
        _clear_cuda()
        gguf_info = export_merged_gguf(
            args.base_model,
            adapter_src,
            out_dir,
            args.export_gguf,
            model_tag,
        )
        retail_preds.setdefault("training_metadata", {})["gguf_export"] = gguf_info
        retail_out.write_text(json.dumps(retail_preds, ensure_ascii=False, indent=2), encoding="utf-8")
        with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            if msvi_out.exists():
                zf.write(msvi_out, arcname=msvi_out.name)
            zf.write(retail_out, arcname=retail_out.name)


if __name__ == "__main__":
    main()
