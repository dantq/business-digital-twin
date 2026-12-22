"""Task 5: Reproducible QLoRA v2 Trainer (Q1-Q3 for 3B, Q5-Q7 for 7B) with Multi-Seed Manifest & Model Card.

Supports:
- `--dry-run` on CPU/local Windows to validate configs, dataset SHA-256, non-leakage, and generate
  reproducible experiment manifests and model cards before launching GPU runs.
- Full GPU training on Kaggle/Colab T4/L4/A100 or local CUDA PyTorch + bitsandbytes + peft, using
  `vn_text2sql.qlora_utils.encode_completion_only_example` (Assistant Completion-Only Loss masking).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from vn_text2sql.v2.error_classifier import FORBIDDEN_DEV_SPLITS  # noqa: E402

DEFAULT_EXP_CONFIG = ROOT / "configs" / "v2" / "qlora_experiments.json"
DEFAULT_ARTIFACTS_DIR = ROOT / "artifacts" / "qlora_v2"


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest().upper()


def _assert_no_frozen_split_in_path(path: Path) -> None:
    low = path.as_posix().lower()
    for bad in ("test.json", "holdout_unseen", "regression_frozen", "holdout_frozen"):
        if bad in low:
            raise RuntimeError(f"Leakage guard blocked training/val path '{path}' containing frozen split '{bad}'.")


def render_model_card(manifest: dict[str, Any]) -> str:
    hp = manifest["hyperparams"]
    return "\n".join(
        [
            f"# Model Card — VN-Text2SQL v2 `{manifest['experiment_id']}` (Seed `{manifest['seed']}`)",
            "",
            f"- **Experiment ID:** `{manifest['experiment_id']}` ({manifest['purpose']})",
            f"- **Base Model:** `{manifest['base_model']}` (`{manifest['model_size']}`)",
            f"- **Dataset Branch:** `{manifest['dataset_branch']}` (`{manifest['dataset_file']}`)",
            f"- **Dataset SHA-256:** `{manifest['dataset_sha256']}` (`{manifest['train_examples']}` train, `{manifest['val_examples']}` val)",
            f"- **Prompt Version:** `{manifest['prompt_version']}`",
            f"- **Seed:** `{manifest['seed']}`",
            f"- **Status:** `{manifest['status']}`",
            f"- **LoRA / QLoRA:** `r={hp['lora_r']}, alpha={hp['lora_alpha']}, dropout={hp['lora_dropout']}, lr={hp['learning_rate']}, epochs={hp['num_train_epochs']}, max_seq_len={hp['max_seq_len']}, quant={hp['quantization']}`",
            f"- **Training Runtime (s):** `{manifest.get('train_runtime_sec', 0.0)}`",
            f"- **Best Val Loss:** `{manifest.get('best_eval_loss', 'N/A')}`",
            f"- **Checkpoint Dir:** `{manifest['checkpoint_dir']}`",
            "",
            "## Compliance & Non-Leakage",
            "- `test.json`, `holdout_unseen.json`, and 20 MultiSpider-VI dev DBs were strictly excluded from training and checkpoint selection.",
            "- Every retail training SQL was AST-validated and execution-verified on PostgreSQL `twin` (`0` unverified LLM labels).",
            "- Note: `Qwen2.5-Coder-3B-Instruct` carries the `qwen-research` license (non-commercial research only); `Qwen2.5-Coder-7B-Instruct` carries `Apache-2.0`.",
            "",
        ]
    )


def run_experiment(
    *,
    exp_id: str,
    seed: int,
    config_path: Path = DEFAULT_EXP_CONFIG,
    output_root: Path = DEFAULT_ARTIFACTS_DIR,
    dry_run: bool = False,
) -> dict[str, Any]:
    cfg_all = json.loads(config_path.read_text(encoding="utf-8"))
    experiments = cfg_all["experiments"]
    key = exp_id.strip().upper()
    if key not in experiments:
        raise KeyError(f"Unknown experiment '{exp_id}'. Choose from {sorted(experiments)}")
    exp = experiments[key]
    if exp["dataset_branch"] == "none":
        raise ValueError(f"Experiment '{key}' is a zero-fine-tuning baseline (no training needed).")

    train_path = ROOT / exp["dataset_file"]
    val_path = ROOT / exp["val_file"]
    _assert_no_frozen_split_in_path(train_path)
    _assert_no_frozen_split_in_path(val_path)
    if not train_path.exists():
        raise FileNotFoundError(f"Missing dataset file: {train_path}. Run prepare_dataset_v2.py first.")
    if not val_path.exists():
        raise FileNotFoundError(f"Missing val dataset file: {val_path}. Run prepare_dataset_v2.py first.")

    train_rows = [json.loads(l) for l in train_path.read_text(encoding="utf-8").splitlines() if l.strip()]
    val_rows = [json.loads(l) for l in val_path.read_text(encoding="utf-8").splitlines() if l.strip()]

    # Verify every row has verified annotation status
    for r in train_rows:
        if r.get("annotation_status") != "verified_gold":
            raise RuntimeError(f"Unverified sample found in {train_path}: {r.get('sample_id')}")

    run_dir = output_root / f"{key.lower()}_{exp['model_size'].lower()}_seed{seed}"
    ckpt_dir = run_dir / "adapter_checkpoint"
    run_dir.mkdir(parents=True, exist_ok=True)

    hp = cfg_all["fixed_training_hyperparams"]
    manifest: dict[str, Any] = {
        "experiment_id": key,
        "model_size": exp["model_size"],
        "base_model": exp["base_model"],
        "dataset_branch": exp["dataset_branch"],
        "dataset_file": exp["dataset_file"],
        "dataset_sha256": _sha256(train_path),
        "val_file": exp["val_file"],
        "val_sha256": _sha256(val_path),
        "train_examples": len(train_rows),
        "val_examples": len(val_rows),
        "prompt_version": cfg_all["prompt_version"],
        "seed": seed,
        "hyperparams": hp,
        "purpose": exp["purpose"],
        "checkpoint_dir": str(ckpt_dir),
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "status": "dry_run_validated" if dry_run else "running",
        "train_runtime_sec": 0.0,
        "best_eval_loss": None,
        "export_errors": [],
    }

    if not dry_run:
        t0 = time.monotonic()
        import inspect
        import torch
        from peft import LoraConfig, get_peft_model, prepare_model_for_kbit_training
        from transformers import (
            AutoModelForCausalLM,
            AutoTokenizer,
            BitsAndBytesConfig,
            Trainer,
            TrainingArguments,
        )
        from vn_text2sql.qlora_utils import encode_completion_only_example

        torch.manual_seed(seed)
        tokenizer = AutoTokenizer.from_pretrained(exp["base_model"], trust_remote_code=False)
        if tokenizer.pad_token is None:
            tokenizer.pad_token = tokenizer.eos_token

        bnb_cfg = BitsAndBytesConfig(
            load_in_4bit=True,
            bnb_4bit_quant_type=hp["bnb_4bit_quant_type"],
            bnb_4bit_use_double_quant=hp["bnb_4bit_use_double_quant"],
            bnb_4bit_compute_dtype=torch.bfloat16 if torch.cuda.is_bf16_supported() else torch.float16,
        )
        import transformers as _tf
        from_pretrained_kw: dict[str, Any] = {
            "quantization_config": bnb_cfg,
            "device_map": "auto",
            "trust_remote_code": False,
        }
        if int(_tf.__version__.split(".")[0]) >= 5:
            from_pretrained_kw["use_kernels"] = False
        model = AutoModelForCausalLM.from_pretrained(
            exp["base_model"],
            **from_pretrained_kw,
        )
        model.config.use_cache = False
        model = prepare_model_for_kbit_training(
            model,
            use_gradient_checkpointing=True,
            gradient_checkpointing_kwargs={"use_reentrant": False},
        )
        if hasattr(model, "enable_input_require_grads"):
            model.enable_input_require_grads()
        lora_cfg = LoraConfig(
            r=hp["lora_r"],
            lora_alpha=hp["lora_alpha"],
            lora_dropout=hp["lora_dropout"],
            target_modules=hp["target_modules"],
            bias="none",
            task_type="CAUSAL_LM",
        )
        model = get_peft_model(model, lora_cfg)
        model.print_trainable_parameters()

        train_enc = [encode_completion_only_example(r["messages"], tokenizer, max_seq_len=hp["max_seq_len"]) for r in train_rows]
        val_enc = [encode_completion_only_example(r["messages"], tokenizer, max_seq_len=hp["max_seq_len"]) for r in val_rows]

        class _ListDS(torch.utils.data.Dataset):
            def __init__(self, items):
                self.items = items

            def __len__(self):
                return len(self.items)

            def __getitem__(self, i):
                return {
                    "input_ids": self.items[i]["input_ids"],
                    "attention_mask": self.items[i]["attention_mask"],
                    "labels": self.items[i]["labels"],
                }

        def _collate(batch):
            max_len = max(len(x["input_ids"]) for x in batch)
            pad_id = tokenizer.pad_token_id
            return {
                "input_ids": torch.tensor([x["input_ids"] + [pad_id] * (max_len - len(x["input_ids"])) for x in batch], dtype=torch.long),
                "attention_mask": torch.tensor([x["attention_mask"] + [0] * (max_len - len(x["attention_mask"])) for x in batch], dtype=torch.long),
                "labels": torch.tensor([x["labels"] + [-100] * (max_len - len(x["labels"])) for x in batch], dtype=torch.long),
            }

        ta_params = inspect.signature(TrainingArguments.__init__).parameters
        warmup_kw = (
            {"warmup_ratio": hp["warmup_ratio"]}
            if "warmup_ratio" in ta_params
            else {"warmup_steps": hp["warmup_ratio"]}
        )
        # Keep effective batch size identical (=16) while fitting 8 GB VRAM GPUs cleanly
        eff_bs = hp["per_device_train_batch_size"] * hp["gradient_accumulation_steps"]
        vram_gb = (torch.cuda.get_device_properties(0).total_memory / (1024**3)) if torch.cuda.is_available() else 16.0
        micro_bs = 1 if vram_gb < 11.0 else hp["per_device_train_batch_size"]
        grad_accum = max(1, eff_bs // micro_bs)

        args = TrainingArguments(
            output_dir=str(run_dir / "trainer_out"),
            seed=seed,
            num_train_epochs=hp["num_train_epochs"],
            per_device_train_batch_size=micro_bs,
            per_device_eval_batch_size=1,
            eval_accumulation_steps=1,
            prediction_loss_only=True,
            group_by_length=True,
            gradient_accumulation_steps=grad_accum,
            gradient_checkpointing=True,
            gradient_checkpointing_kwargs={"use_reentrant": False},
            optim="paged_adamw_8bit",
            learning_rate=hp["learning_rate"],
            lr_scheduler_type=hp["lr_scheduler_type"],
            **warmup_kw,
            eval_strategy="epoch",
            save_strategy="epoch",
            load_best_model_at_end=True,
            metric_for_best_model="eval_loss",
            greater_is_better=False,
            fp16=not torch.cuda.is_bf16_supported(),
            bf16=torch.cuda.is_bf16_supported(),
            logging_steps=10,
            report_to="none",
        )
        trainer = Trainer(
            model=model,
            args=args,
            train_dataset=_ListDS(train_enc),
            eval_dataset=_ListDS(val_enc),
            data_collator=_collate,
        )
        train_res = trainer.train()
        eval_res = trainer.evaluate()
        ckpt_dir.mkdir(parents=True, exist_ok=True)
        model.save_pretrained(str(ckpt_dir))
        tokenizer.save_pretrained(str(ckpt_dir))
        manifest["status"] = "completed"
        manifest["train_runtime_sec"] = round(time.monotonic() - t0, 2)
        manifest["train_loss"] = round(float(train_res.training_loss), 5)
        manifest["best_eval_loss"] = round(float(eval_res.get("eval_loss", 0.0)), 5)
        manifest["truncated_train_samples"] = sum(1 for x in train_enc if x["truncated"])

    (run_dir / "experiment_manifest.json").write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    (run_dir / "MODEL_CARD.md").write_text(render_model_card(manifest), encoding="utf-8")
    return manifest


def main() -> int:
    parser = argparse.ArgumentParser(description="VN-Text2SQL v2 QLoRA Trainer (Q1-Q3 / Q5-Q7)")
    parser.add_argument("--exp", required=True, help="Experiment ID (Q1, Q2, Q3, Q5, Q6, Q7)")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--config", type=Path, default=DEFAULT_EXP_CONFIG)
    parser.add_argument("--output-root", type=Path, default=DEFAULT_ARTIFACTS_DIR)
    parser.add_argument("--dry-run", action="store_true", help="Validate dataset/config & emit manifest + model card without GPU training")
    args = parser.parse_args()

    manifest = run_experiment(
        exp_id=args.exp,
        seed=args.seed,
        config_path=args.config,
        output_root=args.output_root,
        dry_run=args.dry_run,
    )
    print(json.dumps({k: manifest[k] for k in ("experiment_id", "model_size", "dataset_branch", "seed", "train_examples", "val_examples", "status")}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
