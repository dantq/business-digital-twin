"""Clean GGUF Merge + Quantization + Ollama Modelfile Exporter (avoids torchao==0.10.0 conflict).

Solves the Kaggle V5 `3B QLoRA v3` GGUF export blocker without Unsloth/torchao:
1. Merges PEFT LoRA adapter into fp16/bf16 base model via standard `transformers` + `peft` (`merge_and_unload`).
2. Converts merged HuggingFace safetensors to `f16.gguf` using official `llama.cpp/convert_hf_to_gguf.py`.
3. Quantizes `f16.gguf` -> `Q4_K_M.gguf` via `llama-quantize` (or imports directly via Ollama `Modelfile`).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
from pathlib import Path


def generate_ollama_modelfile(gguf_path: Path, *, num_ctx: int = 3072, temperature: float = 0.0) -> str:
    """Render a clean Ollama Modelfile using Qwen2.5 ChatML template with zero legacy eos-copilot pollution."""
    return "\n".join(
        [
            f"FROM {gguf_path.resolve()}",
            f"PARAMETER temperature {temperature}",
            f"PARAMETER num_ctx {num_ctx}",
            "PARAMETER repeat_penalty 1.05",
            'PARAMETER stop "<|im_end|>"',
            'PARAMETER stop "<|endoftext|>"',
            'TEMPLATE """{{- range .Messages }}<|im_start|>{{ .Role }}\n{{ .Content }}<|im_end|>\n{{- end }}<|im_start|>assistant\n"""',
            "",
        ]
    )


def merge_lora_to_hf(base_model: str, adapter_dir: Path, merged_dir: Path) -> Path:
    """Merge PEFT adapter into base model in fp16 without torchao."""
    import torch
    from peft import PeftModel
    from transformers import AutoModelForCausalLM, AutoTokenizer

    merged_dir.mkdir(parents=True, exist_ok=True)
    tokenizer = AutoTokenizer.from_pretrained(base_model, trust_remote_code=False)
    import transformers as _tf
    from_kw = {
        "torch_dtype": torch.float16,
        "device_map": "cpu",
        "low_cpu_mem_usage": True,
        "trust_remote_code": False,
    }
    if int(_tf.__version__.split(".")[0]) >= 5:
        from_kw["use_kernels"] = False
    base = AutoModelForCausalLM.from_pretrained(base_model, **from_kw)
    peft_model = PeftModel.from_pretrained(base, str(adapter_dir))
    merged = peft_model.merge_and_unload()
    merged.save_pretrained(str(merged_dir), safe_serialization=True)
    tokenizer.save_pretrained(str(merged_dir))
    return merged_dir


def convert_and_quantize(
    *,
    merged_dir: Path,
    out_dir: Path,
    llama_cpp_dir: Path,
    quant: str = "Q4_K_M",
) -> Path:
    """Run llama.cpp convert_hf_to_gguf.py + llama-quantize."""
    out_dir.mkdir(parents=True, exist_ok=True)
    f16_gguf = out_dir / "model-f16.gguf"
    q_gguf = out_dir / f"model-{quant}.gguf"

    conv_script = llama_cpp_dir / "convert_hf_to_gguf.py"
    if not conv_script.exists():
        raise FileNotFoundError(f"llama.cpp converter not found: {conv_script}")

    subprocess.run(
        [sys.executable, str(conv_script), str(merged_dir), "--outfile", str(f16_gguf), "--outtype", "f16"],
        check=True,
    )
    quant_candidates = [
        llama_cpp_dir / "build" / "bin" / "llama-quantize.exe",
        llama_cpp_dir / "build" / "bin" / "llama-quantize",
        llama_cpp_dir / "build" / "bin" / "Release" / "llama-quantize.exe",
    ]
    quant_bin = next((p for p in quant_candidates if p.exists()), None)
    if quant_bin is not None:
        subprocess.run([str(quant_bin), str(f16_gguf), str(q_gguf), quant], check=True)
        return q_gguf
    return f16_gguf


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest().upper()


def main() -> int:
    parser = argparse.ArgumentParser(description="Clean PEFT -> HF Merge -> GGUF -> Ollama Modelfile exporter")
    parser.add_argument("--base-model", default="Qwen/Qwen2.5-Coder-3B-Instruct")
    parser.add_argument("--adapter-dir", type=Path, required=True)
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument("--llama-cpp-dir", type=Path, default=None)
    parser.add_argument("--quant", default="Q4_K_M")
    parser.add_argument("--ollama-tag", default="vn-text2sql-3b-v2:latest")
    parser.add_argument("--modelfile-only", action="store_true", help="Emit Ollama Modelfile for an existing GGUF")
    parser.add_argument("--existing-gguf", type=Path, default=None)
    args = parser.parse_args()

    args.out_dir.mkdir(parents=True, exist_ok=True)
    if args.modelfile_only:
        gguf = args.existing_gguf or (args.out_dir / f"model-{args.quant}.gguf")
        mf_path = args.out_dir / "Modelfile"
        mf_path.write_text(generate_ollama_modelfile(gguf), encoding="utf-8")
        print(f"Wrote Modelfile -> {mf_path} (import via: ollama create {args.ollama_tag} -f {mf_path})")
        return 0

    merged_dir = args.out_dir / "merged_hf_fp16"
    merge_lora_to_hf(args.base_model, args.adapter_dir, merged_dir)
    gguf_path = merged_dir
    if args.llama_cpp_dir is not None:
        gguf_path = convert_and_quantize(
            merged_dir=merged_dir, out_dir=args.out_dir, llama_cpp_dir=args.llama_cpp_dir, quant=args.quant
        )
        mf_path = args.out_dir / "Modelfile"
        mf_path.write_text(generate_ollama_modelfile(gguf_path), encoding="utf-8")
        manifest = {
            "base_model": args.base_model,
            "adapter_dir": str(args.adapter_dir),
            "gguf_file": str(gguf_path),
            "gguf_sha256": sha256_file(gguf_path),
            "ollama_tag": args.ollama_tag,
            "modelfile": str(mf_path),
        }
        (args.out_dir / "export_manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(f"Export complete -> {gguf_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
