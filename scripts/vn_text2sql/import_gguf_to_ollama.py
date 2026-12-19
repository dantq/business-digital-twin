"""Import a merged & quantized VN-RetailSQL GGUF model into local Ollama and optionally score Kaggle predictions."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from scripts.vn_text2sql.score_colab_predictions import score_predictions_file  # noqa: E402
from vn_text2sql.llm_client import OllamaLLMClient, extract_sql_from_llm_output  # noqa: E402

EXP_DIR = ROOT / "experiments" / "vn_retailsql"


def _resolve_gguf_path(path_arg: Path) -> Path:
    if path_arg.is_dir():
        cands = sorted(path_arg.glob("*.gguf"))
        if not cands:
            raise FileNotFoundError(f"No .gguf file found inside directory: {path_arg}")
        q4 = [p for p in cands if "q4_k_m" in p.name.lower()]
        return q4[0] if q4 else cands[0]
    if not path_arg.exists():
        raise FileNotFoundError(f"GGUF file does not exist: {path_arg}")
    return path_arg


def _verify_gguf_magic(gguf_path: Path) -> None:
    with gguf_path.open("rb") as fh:
        magic = fh.read(4)
    if magic != b"GGUF":
        raise ValueError(f"{gguf_path} is not a valid GGUF binary (header={magic!r})")
    if gguf_path.stat().st_size < 100_000_000:
        raise ValueError(f"{gguf_path} looks truncated ({gguf_path.stat().st_size} bytes)")


def import_gguf_to_ollama(
    gguf_path: Path,
    *,
    model_name: str = "vn-retailsql-coder:3b",
    num_ctx: int = 3072,
    num_gpu: int = 99,
    preds_path: Path | None = None,
    split: str = "test",
) -> dict[str, object]:
    """Validate GGUF binary, create local Ollama tag, smoke-test SQL output, and optionally score Kaggle preds."""
    gguf_resolved = _resolve_gguf_path(gguf_path.resolve())
    _verify_gguf_magic(gguf_resolved)

    modelfile_body = (
        f"FROM {gguf_resolved.as_posix()}\n"
        'TEMPLATE """{{ if .System }}<|im_start|>system\n{{ .System }}<|im_end|>\n'
        '{{ end }}{{ if .Prompt }}<|im_start|>user\n{{ .Prompt }}<|im_end|>\n'
        '{{ end }}<|im_start|>assistant\n"""\n'
        "PARAMETER temperature 0\n"
        f"PARAMETER num_ctx {int(num_ctx)}\n"
        f"PARAMETER num_gpu {int(num_gpu)}\n"
        'PARAMETER stop "<|im_end|>"\n'
        'PARAMETER stop "<|endoftext|>"\n'
    )

    with tempfile.NamedTemporaryFile("w", suffix=".Modelfile", delete=False, encoding="utf-8") as tmp:
        tmp.write(modelfile_body)
        tmp_modelfile = Path(tmp.name)

    try:
        print(f"[import] Creating Ollama model '{model_name}' from {gguf_resolved} ...", flush=True)
        subprocess.run(["ollama", "create", model_name, "-f", str(tmp_modelfile)], check=True)
    finally:
        tmp_modelfile.unlink(missing_ok=True)

    client = OllamaLLMClient(model_name=model_name, num_ctx=num_ctx, num_gpu=num_gpu, temperature=0.0)
    smoke_msgs = [
        {
            "role": "system",
            "content": (
                "Bạn là chuyên gia PostgreSQL Text-to-SQL. Trả về JSON {\"sql\": \"SELECT ...\"}. "
                "Bảng: dashboard_cache.daily_retail(day, store_id, channel, net_sales, cogs)."
            ),
        },
        {"role": "user", "content": "Tổng doanh thu thuần tháng 10 năm 2026?"},
    ]
    smoke_resp = client.generate(smoke_msgs, json_mode=True, temperature=0.0)
    smoke_sql = extract_sql_from_llm_output(smoke_resp.text)
    print(f"[smoke] latency={smoke_resp.latency_ms}ms | sql={smoke_sql}", flush=True)
    if not smoke_sql or "select" not in smoke_sql.lower():
        raise RuntimeError(f"Smoke generation failed for {model_name}: {smoke_resp.text!r}")

    eval_out_path: Path | None = None
    auto_preds = preds_path
    if auto_preds is None:
        cand = gguf_resolved.parent / "colab_preds_vn_retailsql_tier123_3b_test.json"
        if cand.exists():
            auto_preds = cand
    if auto_preds is not None and auto_preds.exists():
        eval_out_path = EXP_DIR / "eval_vn_retailsql_tier123_3b_test.json"
        print(f"[score] Scoring {auto_preds} -> {eval_out_path} ...", flush=True)
        score_predictions_file(auto_preds, split=split, out_path=eval_out_path)

    return {
        "model_name": model_name,
        "gguf_path": str(gguf_resolved),
        "size_bytes": gguf_resolved.stat().st_size,
        "smoke_sql": smoke_sql,
        "smoke_latency_ms": smoke_resp.latency_ms,
        "eval_summary_path": str(eval_out_path) if eval_out_path else None,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Import fine-tuned Qwen2.5-Coder 3B GGUF into local Ollama.")
    ap.add_argument("--gguf", type=Path, required=True, help="Path to .gguf file or folder containing it.")
    ap.add_argument("--model-name", default="vn-retailsql-coder:3b", help="Target Ollama model tag.")
    ap.add_argument("--num-ctx", type=int, default=3072)
    ap.add_argument("--num-gpu", type=int, default=99)
    ap.add_argument("--preds", type=Path, default=None, help="Optional colab_preds_vn_retailsql_tier123_3b_test.json")
    ap.add_argument("--split", choices=["val", "test"], default="test")
    args = ap.parse_args()

    res = import_gguf_to_ollama(
        args.gguf,
        model_name=args.model_name,
        num_ctx=args.num_ctx,
        num_gpu=args.num_gpu,
        preds_path=args.preds,
        split=args.split,
    )
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
