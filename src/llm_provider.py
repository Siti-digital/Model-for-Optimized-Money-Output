"""Where the AI layer and the agents get their model: Ollama (the default) or any OpenAI-compatible API.

AI_PROVIDER=ollama   OLLAMA_URL, OLLAMA_API_KEY (unchanged: a local Ollama, the GPU gateway or Ollama Cloud)
AI_PROVIDER=openai   LLM_BASE_URL, LLM_API_KEY: an OpenAI-compatible Chat Completions API, for example
                     Amazon Bedrock: LLM_BASE_URL=https://bedrock-mantle.us-east-1.api.aws/v1,
                     LLM_API_KEY=<a Bedrock API key>, AGENT_MODEL=qwen.qwen3-coder-30b-a3b-instruct

The model name stays in AI_MODEL / AGENT_MODEL as before. num_ctx is an Ollama setting; OpenAI-compatible
servers size the context themselves, so it is ignored there.
"""
from __future__ import annotations

import os
from typing import Any, Dict, List, Optional

PROVIDER = os.environ.get("AI_PROVIDER", "ollama").strip().lower()
if PROVIDER not in ("ollama", "openai"):
    raise RuntimeError(f"AI_PROVIDER must be 'ollama' or 'openai', not {PROVIDER!r}.")

OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://localhost:11434").rstrip("/")
OLLAMA_API_KEY = os.environ.get("OLLAMA_API_KEY", "")
LLM_BASE_URL = os.environ.get("LLM_BASE_URL", "").rstrip("/")
LLM_API_KEY = os.environ.get("LLM_API_KEY", "")


class ProviderError(RuntimeError):
    pass


def is_openai() -> bool:
    return PROVIDER == "openai"


def url() -> str:
    return LLM_BASE_URL if is_openai() else OLLAMA_URL


def headers() -> Dict[str, str]:
    key = LLM_API_KEY if is_openai() else OLLAMA_API_KEY
    return {"Authorization": f"Bearer {key}"} if key else {}


def _need_base_url() -> None:
    if is_openai() and not LLM_BASE_URL:
        raise ProviderError("AI_PROVIDER=openai needs LLM_BASE_URL (for Bedrock: https://bedrock-mantle.<region>.api.aws/v1).")


def chat(messages: List[Dict[str, str]], model: str, json_mode: bool = False, max_tokens: int = 1800,
         timeout: float = 300.0, temperature: float = 0.0, num_ctx: int = 16384) -> str:
    """One chat call; returns the reply text. Raises ProviderError (unreachable or a non-200 answer)."""
    import httpx
    _need_base_url()
    if is_openai():
        body: Dict[str, Any] = {"model": model, "messages": messages, "temperature": temperature,
                                "max_tokens": max_tokens, "stream": False}
        if json_mode:
            body["response_format"] = {"type": "json_object"}
        r = _post(httpx, LLM_BASE_URL + "/chat/completions", body, timeout)
        if r.status_code == 400 and json_mode and "response_format" in r.text:
            # a model without JSON mode: ask without it (the prompts already demand JSON, and callers strip fences)
            body.pop("response_format")
            r = _post(httpx, LLM_BASE_URL + "/chat/completions", body, timeout)
        if r.status_code != 200:
            raise ProviderError(f"The AI model returned HTTP {r.status_code}: {r.text[:200]}")
        choices = r.json().get("choices") or [{}]
        return (choices[0].get("message") or {}).get("content") or ""
    body = {"model": model, "messages": messages, "stream": False,
            "options": {"temperature": temperature, "num_ctx": num_ctx, "num_predict": max_tokens}}
    if json_mode:
        body["format"] = "json"
    r = _post(httpx, OLLAMA_URL + "/api/chat", body, timeout)
    if r.status_code != 200:
        raise ProviderError(f"The AI model returned HTTP {r.status_code}: {r.text[:200]}")
    return r.json().get("message", {}).get("content", "")


def _post(httpx, target: str, body: Dict[str, Any], timeout: float):
    try:
        return httpx.post(target, json=body, headers=headers(), timeout=timeout)
    except Exception as e:  # noqa: BLE001
        raise ProviderError(f"The AI model is not reachable ({type(e).__name__}).")


def list_models(timeout: float = 8.0) -> List[str]:
    """Model names the server offers (Ollama /api/tags, or GET /models on an OpenAI-compatible API)."""
    import httpx
    _need_base_url()
    if is_openai():
        r = httpx.get(LLM_BASE_URL + "/models", headers=headers(), timeout=timeout)
        r.raise_for_status()
        return [m.get("id") for m in r.json().get("data", [])]
    r = httpx.get(OLLAMA_URL + "/api/tags", headers=headers(), timeout=timeout)
    r.raise_for_status()
    return [m["name"] for m in r.json().get("models", [])]


def chat_model(model: str, max_tokens: int, num_ctx: int, timeout: float = 240.0):
    """The LangChain chat model for the agents (ChatOllama or ChatOpenAI), temperature 0."""
    _need_base_url()
    if is_openai():
        from langchain_openai import ChatOpenAI
        return ChatOpenAI(model=model, base_url=LLM_BASE_URL, api_key=LLM_API_KEY or "none", temperature=0,
                          max_tokens=max_tokens, timeout=timeout, max_retries=2)
    from langchain_ollama import ChatOllama
    return ChatOllama(model=model, base_url=OLLAMA_URL, temperature=0, num_ctx=num_ctx, num_predict=max_tokens,
                      client_kwargs={"timeout": timeout, "headers": headers()})


def package_name() -> str:
    """The LangChain integration package the agents need for this provider."""
    return "langchain_openai" if is_openai() else "langchain_ollama"
