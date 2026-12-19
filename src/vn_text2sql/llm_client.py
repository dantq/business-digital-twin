"""LLM backend adapters (Ollama, OpenAI-compatible/vLLM, Mock) and SQL extraction."""

from __future__ import annotations

import json
import os
import re
import time
from dataclasses import dataclass
from typing import Callable, Protocol
from urllib.error import HTTPError, URLError
from urllib.request import ProxyHandler, Request, build_opener

_DIRECT_OPENER = build_opener(ProxyHandler({}))


@dataclass(frozen=True)
class LLMResponse:
    """Standardized response returned by any LLM adapter."""

    text: str
    prompt_tokens: int = 0
    completion_tokens: int = 0
    latency_ms: float = 0.0
    model_name: str = ""
    error: str | None = None


class BaseLLMClient(Protocol):
    """Protocol for chat completion clients used in Text2SQLPipeline."""

    model_name: str

    def generate(
        self,
        messages: list[dict[str, str]],
        *,
        json_mode: bool = False,
        temperature: float | None = None,
    ) -> LLMResponse: ...


class OllamaLLMClient:
    """Local Ollama /api/chat client optimized for low-VRAM (4 GB) execution."""

    def __init__(
        self,
        model_name: str | None = None,
        *,
        base_url: str = "http://127.0.0.1:11434",
        num_ctx: int | None = None,
        num_predict: int = 512,
        num_gpu: int | None = None,
        temperature: float = 0.0,
        timeout_s: float = 90.0,
    ) -> None:
        self.model_name = model_name or os.getenv("RETAIL_AI_MODEL") or "qwen2.5:1.5b"
        self.base_url = base_url.rstrip("/")
        low_m = self.model_name.lower()
        is_small = any(sz in low_m for sz in ("0.5b", "1.5b", "1.7b", "2b", "3b"))
        self.num_ctx = int(num_ctx) if num_ctx is not None else (3072 if is_small else 4096)
        self.num_predict = int(num_predict)
        if num_gpu is not None:
            self.num_gpu = int(num_gpu)
        else:
            self.num_gpu = 99 if is_small else 18
        self.temperature = float(temperature)
        self.timeout_s = float(timeout_s)

    def generate(
        self,
        messages: list[dict[str, str]],
        *,
        json_mode: bool = False,
        temperature: float | None = None,
    ) -> LLMResponse:
        temp = self.temperature if temperature is None else float(temperature)
        payload: dict[str, object] = {
            "model": self.model_name,
            "messages": messages,
            "stream": False,
            "keep_alive": "15m",
            "options": {
                "temperature": temp,
                "num_ctx": self.num_ctx,
                "num_predict": self.num_predict,
                "num_gpu": self.num_gpu,
                "repeat_penalty": 1.05,
            },
        }
        if json_mode:
            payload["format"] = "json"
        req = Request(
            f"{self.base_url}/api/chat",
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        t0 = time.monotonic()
        try:
            with _DIRECT_OPENER.open(req, timeout=self.timeout_s) as resp:
                body = json.loads(resp.read().decode("utf-8"))
            content = str((body.get("message") or {}).get("content") or "")
            return LLMResponse(
                text=content,
                prompt_tokens=int(body.get("prompt_eval_count") or 0),
                completion_tokens=int(body.get("eval_count") or 0),
                latency_ms=round((time.monotonic() - t0) * 1000.0, 2),
                model_name=self.model_name,
            )
        except (HTTPError, URLError, TimeoutError, OSError, json.JSONDecodeError) as exc:
            return LLMResponse(
                text="",
                latency_ms=round((time.monotonic() - t0) * 1000.0, 2),
                model_name=self.model_name,
                error=f"{type(exc).__name__}: {str(exc)[:220]}",
            )


class OpenAICompatibleLLMClient:
    """OpenAI-compatible /v1/chat/completions client (vLLM, Colab/Kaggle, LM Studio)."""

    def __init__(
        self,
        model_name: str,
        *,
        base_url: str = "http://127.0.0.1:8000/v1",
        api_key: str = "EMPTY",
        max_tokens: int = 512,
        temperature: float = 0.0,
        timeout_s: float = 90.0,
    ) -> None:
        self.model_name = model_name
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.max_tokens = int(max_tokens)
        self.temperature = float(temperature)
        self.timeout_s = float(timeout_s)

    def generate(
        self,
        messages: list[dict[str, str]],
        *,
        json_mode: bool = False,
        temperature: float | None = None,
    ) -> LLMResponse:
        temp = self.temperature if temperature is None else float(temperature)
        payload: dict[str, object] = {
            "model": self.model_name,
            "messages": messages,
            "temperature": temp,
            "max_tokens": self.max_tokens,
        }
        if json_mode:
            payload["response_format"] = {"type": "json_object"}
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self.api_key}",
        }
        req = Request(
            f"{self.base_url}/chat/completions",
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers=headers,
        )
        t0 = time.monotonic()
        try:
            with _DIRECT_OPENER.open(req, timeout=self.timeout_s) as resp:
                body = json.loads(resp.read().decode("utf-8"))
            choices = body.get("choices") or []
            content = str(((choices[0] or {}).get("message") or {}).get("content") or "") if choices else ""
            usage = body.get("usage") or {}
            return LLMResponse(
                text=content,
                prompt_tokens=int(usage.get("prompt_tokens") or 0),
                completion_tokens=int(usage.get("completion_tokens") or 0),
                latency_ms=round((time.monotonic() - t0) * 1000.0, 2),
                model_name=self.model_name,
            )
        except (HTTPError, URLError, TimeoutError, OSError, json.JSONDecodeError) as exc:
            return LLMResponse(
                text="",
                latency_ms=round((time.monotonic() - t0) * 1000.0, 2),
                model_name=self.model_name,
                error=f"{type(exc).__name__}: {str(exc)[:220]}",
            )


class MockLLMClient:
    """Deterministic mock LLM client for testing ablation prompts and self-correction."""

    def __init__(
        self,
        responder: Callable[[list[dict[str, str]], int], str] | list[str] | str,
        model_name: str = "mock-llm",
    ) -> None:
        self.responder = responder
        self.model_name = model_name
        self.calls: list[list[dict[str, str]]] = []

    def generate(
        self,
        messages: list[dict[str, str]],
        *,
        json_mode: bool = False,
        temperature: float | None = None,
    ) -> LLMResponse:
        call_idx = len(self.calls)
        self.calls.append(messages)
        if callable(self.responder):
            text = self.responder(messages, call_idx)
        elif isinstance(self.responder, list):
            text = self.responder[min(call_idx, len(self.responder) - 1)]
        else:
            text = str(self.responder)
        prompt_toks = sum(len(m.get("content", "")) // 4 for m in messages)
        comp_toks = max(1, len(text) // 4)
        return LLMResponse(
            text=text,
            prompt_tokens=prompt_toks,
            completion_tokens=comp_toks,
            latency_ms=5.0,
            model_name=self.model_name,
        )


def _clean_extracted_sql(candidate: str) -> str:
    """Strip stray JSON wrapper tails (e.g. `\"}}`), unescape literals, and normalize whitespace."""
    s = (candidate or "").strip()
    if not s:
        return ""
    s = s.replace("\\n", " ").replace("\\t", " ").replace('\\"', '"').strip()
    prev = None
    while prev != s:
        prev = s
        s = re.sub(r'(?:["\']\s*\}+|\}+)\s*$', "", s).strip()
        s = s.rstrip(";").strip()
    if len(s) >= 2 and s[0] == '"' and s[-1] == '"' and s.count('"') == 2:
        s = s[1:-1].strip().rstrip(";").strip()
    return s


def extract_sql_from_llm_output(raw_text: str) -> str:
    """Parse generated SQL cleanly from JSON, Markdown fenced SQL, or bare query text."""
    text = (raw_text or "").strip()
    if not text:
        return ""

    # 1. Try direct JSON or JSON block containing {"sql": "..."}
    json_match = re.search(r"\{[\s\S]*\}", text)
    if json_match:
        try:
            obj = json.loads(json_match.group(0))
            if isinstance(obj, dict) and isinstance(obj.get("sql"), str):
                return _clean_extracted_sql(obj["sql"])
        except json.JSONDecodeError:
            pass
        # 1b. Tolerant regex for malformed JSON (e.g. unescaped quotes or trailing `"}}`)
        kv_match = re.search(
            r'"sql"\s*:\s*"([\s\S]*?)"\s*(?:,\s*"[A-Za-z0-9_]+"\s*:|\}+|\s*$)',
            json_match.group(0),
        )
        if kv_match:
            cleaned = _clean_extracted_sql(kv_match.group(1))
            if cleaned:
                return cleaned

    # 2. Try ```sql ... ``` fenced block
    fence_match = re.search(r"```(?:sql|postgresql|postgres|sqlite)?\s*([\s\S]*?)```", text, flags=re.IGNORECASE)
    if fence_match:
        return _clean_extracted_sql(fence_match.group(1))

    # 3. Extract first WITH ... or SELECT ... statement
    stmt_match = re.search(r"((?:WITH|SELECT)\b[\s\S]+)", text, flags=re.IGNORECASE)
    if stmt_match:
        candidate = stmt_match.group(1).strip()
        if ";" in candidate:
            candidate = candidate.split(";", 1)[0].strip()
        return _clean_extracted_sql(candidate)

    return _clean_extracted_sql(text)
