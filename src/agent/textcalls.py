"""Recover tool calls that the model wrote as text.

qwen3-coder sometimes writes a sentence and then its tool call in its own XML form
(<function=name><parameter=key>value</parameter></function>) instead of a structured call; Ollama then passes it
through as plain text and nothing runs. This turns such text back into tool calls, before the agent acts on the
message, so the action runs (or, for a change, is proposed for approval) exactly as if it had been called properly.
"""
from __future__ import annotations

import json
import re
import uuid
from typing import Any, Dict, Iterable, List, Tuple

_FN = re.compile(r"<function=([\w.-]+)>(.*?)(?:</function>|$)", re.S)
_PARAM = re.compile(r"<parameter=([\w.-]+)>\s*(.*?)\s*(?:</parameter>|(?=<parameter=)|$)", re.S)
_TAGS = re.compile(r"</?tool_call>|<function=.*?(?:</function>|$)", re.S)


def _value(raw: str) -> Any:
    raw = raw.strip()
    try:
        return json.loads(raw)
    except (ValueError, TypeError):
        return raw


def parse(text: str, tool_params: Dict[str, Iterable[str]]) -> Tuple[str, List[Dict[str, Any]]]:
    """(text without the calls, [tool calls]) for the known tools found in text."""
    if not text or "<function=" not in text:
        return text, []
    calls = []
    for name, body in _FN.findall(text):
        if name not in tool_params:
            continue
        names = set(tool_params[name])
        args: Dict[str, Any] = {}
        for k, v in _PARAM.findall(body):
            key = k[3:] if k.startswith("v__") and k[3:] in names else k
            args[key] = _value(v)
        calls.append({"name": name, "args": args, "id": "call_" + uuid.uuid4().hex[:12], "type": "tool_call"})
    if not calls:
        return text, []
    return _TAGS.sub("", text).strip(), calls


def middleware(tools: List[Any]):
    """Agent middleware that repairs the model's reply before the agent acts on it."""
    from langchain.agents.middleware import ModelResponse, wrap_model_call
    from langchain_core.messages import AIMessage

    params = {t.name: list((t.args or {}).keys()) for t in tools}

    def fix(resp: ModelResponse) -> ModelResponse:
        out = []
        for m in resp.result:
            if isinstance(m, AIMessage) and not m.tool_calls and isinstance(m.content, str):
                text, calls = parse(m.content, params)
                if calls:
                    m = AIMessage(content=text, tool_calls=calls, id=m.id,
                                  usage_metadata=getattr(m, "usage_metadata", None),
                                  response_metadata=getattr(m, "response_metadata", {}) or {})
            out.append(m)
        return ModelResponse(result=out, structured_response=resp.structured_response)

    @wrap_model_call
    def recover_text_tool_calls(request, handler):
        return fix(handler(request))

    return recover_text_tool_calls
