"""Lightweight QLoRA tokenization & Assistant Completion-Only Loss masking helpers.

Kept free of heavy top-level ML dependencies so all masking and boundary logic
can be unit-tested deterministically on CPU as well as run directly on Kaggle/Colab GPUs.
"""

from __future__ import annotations

import shutil
import zipfile
from collections import Counter
from pathlib import Path
from typing import Any, Callable, Protocol


class ChatTokenizerLike(Protocol):
    """Minimal protocol satisfied by HuggingFace PreTrainedTokenizer and test fakes."""

    def apply_chat_template(
        self,
        conversation: list[dict[str, str]],
        *,
        tokenize: bool = False,
        add_generation_prompt: bool = False,
    ) -> Any: ...

    def __call__(
        self,
        text: str,
        *,
        add_special_tokens: bool = False,
    ) -> dict[str, list[int]]: ...


def _find_prompt_prefix_length(prompt_ids: list[int], full_ids: list[int]) -> int:
    """Return how many leading tokens of full_ids belong strictly to the prompt (masked with -100)."""
    if len(full_ids) >= len(prompt_ids) and full_ids[: len(prompt_ids)] == prompt_ids:
        return len(prompt_ids)
    # BPE tokenizers can occasionally re-tokenize the trailing newline/token; match LCP safely.
    limit = min(len(prompt_ids), len(full_ids) - 1) if len(full_ids) > 1 else 0
    lcp = 0
    while lcp < limit and prompt_ids[lcp] == full_ids[lcp]:
        lcp += 1
    return lcp


def encode_completion_only_example(
    messages: list[dict[str, str]],
    tokenizer: ChatTokenizerLike,
    *,
    max_seq_len: int = 2048,
) -> dict[str, Any]:
    """Encode a ChatML conversation so cross-entropy loss is computed ONLY on the final assistant message.

    Prompt/history tokens receive label `-100`. Sequences exceeding `max_seq_len` preserve all
    prompt tokens up to the budget only if at least some assistant tokens remain, and are flagged
    as `truncated=True` so training telemetry can verify zero truncation (`truncated == 0`).
    """
    if len(messages) < 2 or messages[-1].get("role") != "assistant":
        raise ValueError("Conversation must contain at least 2 messages and end with role='assistant'.")

    prefix_msgs = messages[:-1]
    prompt_text = str(tokenizer.apply_chat_template(prefix_msgs, tokenize=False, add_generation_prompt=True))
    full_text = str(tokenizer.apply_chat_template(messages, tokenize=False, add_generation_prompt=False))

    prompt_ids = [int(x) for x in tokenizer(prompt_text, add_special_tokens=False)["input_ids"]]
    full_ids = [int(x) for x in tokenizer(full_text, add_special_tokens=False)["input_ids"]]

    n_prompt = _find_prompt_prefix_length(prompt_ids, full_ids)
    n_prompt = min(n_prompt, max(0, len(full_ids) - 1))

    truncated = False
    if len(full_ids) > max_seq_len:
        truncated = True
        full_ids = full_ids[:max_seq_len]
        n_prompt = min(n_prompt, max(0, len(full_ids) - 1))

    labels = ([-100] * n_prompt) + list(full_ids[n_prompt:])
    attention_mask = [1] * len(full_ids)
    supervised_tokens = len(full_ids) - n_prompt

    return {
        "input_ids": full_ids,
        "attention_mask": attention_mask,
        "labels": labels,
        "prompt_tokens": n_prompt,
        "supervised_tokens": supervised_tokens,
        "total_tokens": len(full_ids),
        "truncated": truncated,
    }


def summarize_masked_dataset(records: list[dict[str, Any]]) -> dict[str, Any]:
    """Compute token-length & assistant-only loss coverage statistics before starting GPU training."""
    if not records:
        return {"count": 0, "truncated_count": 0, "supervised_ratio_pct": 0.0}
    sup_toks = [int(r.get("supervised_tokens") or 0) for r in records]
    tot_toks = [int(r.get("total_tokens") or len(r.get("input_ids") or [])) for r in records]
    trunc_cnt = sum(1 for r in records if r.get("truncated"))
    zero_sup = sum(1 for s in sup_toks if s <= 0)
    total_all = max(1, sum(tot_toks))
    return {
        "count": len(records),
        "truncated_count": trunc_cnt,
        "zero_supervised_count": zero_sup,
        "total_tokens_max": max(tot_toks),
        "total_tokens_p50": sorted(tot_toks)[len(tot_toks) // 2],
        "supervised_tokens_min": min(sup_toks),
        "supervised_tokens_p50": sorted(sup_toks)[len(sup_toks) // 2],
        "supervised_tokens_max": max(sup_toks),
        "supervised_ratio_pct": round(sum(sup_toks) * 100.0 / total_all, 2),
    }


def _extract_adapter_zip(zip_path: Path, dest_dir: Path) -> Path | None:
    if not zip_path.exists():
        return None
    if dest_dir.exists():
        shutil.rmtree(dest_dir)
    dest_dir.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(zip_path, "r") as zf:
        zf.extractall(dest_dir)
    if (dest_dir / "adapter_config.json").exists():
        return dest_dir
    for cfg in dest_dir.rglob("adapter_config.json"):
        return cfg.parent
    return None


def resolve_reused_adapter_dir(
    requested: str,
    *,
    out_dir: Path,
    project_root: Path,
    kaggle_input_dir: Path = Path("/kaggle/input"),
) -> Path | None:
    """Locate or extract a pre-trained LoRA adapter dir (`auto` checks out_dir, repo, and Kaggle inputs)."""
    req = str(requested or "").strip()
    if not req:
        return None

    extract_dest = out_dir / "_reused_adapter"
    if req.lower() != "auto":
        cand = Path(req)
        if cand.is_dir() and (cand / "adapter_config.json").exists():
            return cand
        if cand.is_file() and cand.suffix.lower() == ".zip":
            return _extract_adapter_zip(cand, extract_dest)
        return None

    direct_candidates = [
        out_dir / "b6_mixed_adapter",
        project_root / "experiments" / "vn_retailsql" / "b6_mixed_v2_adapter",
        project_root / "experiments" / "vn_retailsql" / "b6_mixed_adapter",
    ]
    for cand in direct_candidates:
        if (cand / "adapter_config.json").exists():
            return cand

    for zip_cand in (
        out_dir / "b6_mixed_adapter.zip",
        project_root / "b6_mixed_adapter.zip",
    ):
        extracted = _extract_adapter_zip(zip_cand, extract_dest)
        if extracted is not None:
            return extracted

    if kaggle_input_dir.exists():
        for cfg in sorted(kaggle_input_dir.rglob("adapter_config.json")):
            if "checkpoint-" not in str(cfg):
                return cfg.parent
        for zpath in sorted(kaggle_input_dir.rglob("b6_mixed_adapter.zip")):
            extracted = _extract_adapter_zip(zpath, extract_dest)
            if extracted is not None:
                return extracted
    return None


def select_ast_consensus_candidate(candidates: list[dict[str, Any]]) -> dict[str, Any]:
    """Select consensus candidate among AST+Semantic-valid SQL generations (prefers greedy on ties unless consensus >= 2)."""
    if not candidates:
        raise ValueError("Candidate list must not be empty.")
    valid_cands = [c for c in candidates if c.get("valid")]
    if not valid_cands:
        return candidates[0]

    def _sig(c: dict[str, Any]) -> tuple[tuple[str, ...], tuple[str, ...]]:
        tbls = tuple(sorted(str(x).lower() for x in (c.get("ref_tables") or [])))
        cols = tuple(sorted(str(x).lower() for x in (c.get("ref_cols") or [])))
        return (tbls, cols)

    counts = Counter(_sig(c) for c in valid_cands)
    best_sig, best_freq = max(
        counts.items(),
        key=lambda kv: (kv[1], min(int(c.get("idx", 999)) for c in valid_cands if _sig(c) == kv[0]) * -1),
    )
    if best_freq >= 2:
        matching = [c for c in valid_cands if _sig(c) == best_sig]
        return min(matching, key=lambda c: int(c.get("idx", 999)))
    return min(valid_cands, key=lambda c: int(c.get("idx", 999)))
