"""The model for the AI layer: one chat call, optionally returning JSON.

Same provider, key and model as the catalogue agent (see src/llm_provider.py: Ollama by default, or an
OpenAI-compatible API such as Amazon Bedrock with AI_PROVIDER=openai). Temperature 0: the same run gives the same text.
"""
from __future__ import annotations

import json
import os
import re
from typing import Any, Dict, List, Optional

import llm_provider as provider

MODEL = os.environ.get("AI_MODEL", os.environ.get("AGENT_MODEL", "qwen3-coder:30b"))
NUM_CTX = int(os.environ.get("AI_NUM_CTX", "16384"))


class AIUnavailable(RuntimeError):
    pass


def chat(messages: List[Dict[str, str]], json_mode: bool = False, max_tokens: int = 1800, timeout: float = 300.0,
         temperature: float = 0.0) -> str:
    try:
        return provider.chat(messages, MODEL, json_mode=json_mode, max_tokens=max_tokens, timeout=timeout,
                             temperature=temperature, num_ctx=NUM_CTX)
    except provider.ProviderError as e:
        raise AIUnavailable(str(e))


def chat_json(messages: List[Dict[str, str]], max_tokens: int = 1800, retries: int = 1) -> Any:
    """A JSON answer; one retry with the parse error if the first answer does not parse."""
    text = chat(messages, json_mode=True, max_tokens=max_tokens)
    for attempt in range(retries + 1):
        try:
            return json.loads(_strip(text))
        except json.JSONDecodeError as e:
            if attempt == retries:
                raise AIUnavailable(f"The AI answer was not valid JSON: {e}")
            text = chat(messages + [{"role": "assistant", "content": text},
                                    {"role": "user", "content": f"That was not valid JSON ({e}). Reply with the JSON only."}],
                        json_mode=True, max_tokens=max_tokens)
    return None


def _strip(text: str) -> str:
    t = text.strip()
    m = re.search(r"```(?:json)?\s*(.*?)```", t, re.S)
    return m.group(1) if m else t


def status() -> Dict[str, Any]:
    try:
        names = provider.list_models()
        return {"ready": MODEL in names, "model": MODEL, "provider": provider.PROVIDER}
    except Exception as e:  # noqa: BLE001
        return {"ready": False, "model": MODEL, "provider": provider.PROVIDER, "error": type(e).__name__}
