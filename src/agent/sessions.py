"""Persistent agent sessions and long-term memory (files under data/universe/, ignored by the catalogue loader).

Session  data/universe/_agent_sessions/<id>.json
  {id, title, created, updated, turns: [{message, run_id, status, answer}], messages: [LangChain message dicts]}
  `messages` is the full model context (user messages, the model's tool calls, tool results, answers); it is fed
  back to the model on the next message, trimmed by context_for().
Memory   data/universe/_agent_memory.json   [{id, text, created}]  - facts the agent (or the user) saved; injected
  into every run's system prompt, like a CLAUDE.md file.
"""
from __future__ import annotations

import json
import re
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional

ROOT = Path(__file__).resolve().parent.parent.parent
SESS_DIR = ROOT / "data" / "universe" / "_agent_sessions"
MEMORY_PATH = ROOT / "data" / "universe" / "_agent_memory.json"
ID_RE = re.compile(r"^[0-9a-f]{10}$")
CONTEXT_MESSAGES = 60          # most recent messages sent to the model
OLD_TOOL_CHARS = 600           # tool results older than the last turn are shortened to this
MEMORY_MAX = 60
_LOCK = threading.RLock()


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S")


def _path(sid: str) -> Path:
    if not ID_RE.match(sid or ""):
        raise KeyError(sid)
    return SESS_DIR / f"{sid}.json"


def new_id() -> str:
    return uuid.uuid4().hex[:10]


def _db():
    """The firm database (src/firm/store.py) when it can be reached: sessions then survive a redeploy of the web
    server. Files under data/universe/ are the fallback and hold sessions from before the database."""
    try:
        from firm import store
        store.engine()
        return store
    except Exception:  # noqa: BLE001
        return None


def load(sid: str) -> Optional[Dict[str, Any]]:
    db = _db()
    if db is not None and ID_RE.match(sid or ""):
        try:
            s = db.session_load(sid)
            if s is not None:
                return s
        except Exception:  # noqa: BLE001
            pass
    try:
        return json.loads(_path(sid).read_text(encoding="utf-8"))
    except (FileNotFoundError, KeyError):
        return None


def save(sess: Dict[str, Any]) -> None:
    with _LOCK:
        sess["updated"] = _now()
        db = _db()
        if db is not None:
            try:
                db.session_save(sess)
                return
            except Exception:  # noqa: BLE001
                pass
        SESS_DIR.mkdir(parents=True, exist_ok=True)
        p = _path(sess["id"])
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(sess, ensure_ascii=False, default=str), encoding="utf-8")
        tmp.replace(p)


def get_or_create(sid: Optional[str], first_message: str, kind: str = "catalogue") -> Dict[str, Any]:
    if sid:
        s = load(sid)
        if s is not None:
            return s
    sid = sid if sid and ID_RE.match(sid) else new_id()
    title = re.sub(r"\s+", " ", first_message).strip()[:70]
    return {"id": sid, "kind": kind, "title": title, "created": _now(), "updated": _now(), "turns": [], "messages": []}


def listing(limit: int = 50, kind: str = "catalogue") -> List[Dict[str, Any]]:
    found: Dict[str, Dict[str, Any]] = {}
    db = _db()
    if db is not None:
        try:
            for s in db.session_list(kind, limit):
                found[s["id"]] = s
        except Exception:  # noqa: BLE001
            pass
    if kind == "catalogue" and SESS_DIR.is_dir():
        for f in SESS_DIR.glob("*.json"):
            if f.stem in found:
                continue
            try:
                found[f.stem] = json.loads(f.read_text(encoding="utf-8"))
            except Exception:  # noqa: BLE001
                continue
    out = []
    for s in found.values():
        if s.get("kind", "catalogue") != kind:
            continue
        out.append({"id": s["id"], "title": s.get("title", ""), "created": s.get("created"),
                    "updated": s.get("updated"), "turns": len(s.get("turns", [])),
                    "last_status": (s.get("turns") or [{}])[-1].get("status")})
    out.sort(key=lambda x: x.get("updated") or "", reverse=True)
    return out[:limit]


def delete(sid: str) -> bool:
    db = _db()
    if db is not None and ID_RE.match(sid or ""):
        try:
            if db.session_delete(sid):
                return True
        except Exception:  # noqa: BLE001
            pass
    try:
        _path(sid).unlink()
        return True
    except (FileNotFoundError, KeyError):
        return False


# ------------------------------------------------------------------ model context

def to_messages(dicts: List[Dict[str, Any]]):
    from langchain_core.messages import messages_from_dict
    return messages_from_dict(dicts) if dicts else []


def to_dicts(messages) -> List[Dict[str, Any]]:
    from langchain_core.messages import messages_to_dict
    return messages_to_dict(messages)


def context_for(dicts: List[Dict[str, Any]]):
    """The messages to send to the model: the last CONTEXT_MESSAGES, starting at a user message (so no tool result
    is orphaned from its call), with tool results of earlier turns shortened."""
    from langchain_core.messages import HumanMessage, ToolMessage
    msgs = to_messages(dicts)
    if len(msgs) > CONTEXT_MESSAGES:
        msgs = msgs[-CONTEXT_MESSAGES:]
        while msgs and not isinstance(msgs[0], HumanMessage):
            msgs = msgs[1:]
    last_user = max((i for i, m in enumerate(msgs) if isinstance(m, HumanMessage)), default=-1)
    out = []
    for i, m in enumerate(msgs):
        if isinstance(m, ToolMessage) and i < last_user and isinstance(m.content, str) and len(m.content) > OLD_TOOL_CHARS:
            m = ToolMessage(content=m.content[:OLD_TOOL_CHARS] + f"... [shortened; {len(m.content)} chars]",
                            tool_call_id=m.tool_call_id, name=getattr(m, "name", None))
        out.append(m)
    return out


# ------------------------------------------------------------------ memory

def memory() -> List[Dict[str, Any]]:
    try:
        return json.loads(MEMORY_PATH.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return []


def _save_memory(items: List[Dict[str, Any]]) -> None:
    MEMORY_PATH.parent.mkdir(parents=True, exist_ok=True)
    MEMORY_PATH.write_text(json.dumps(items, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")


def remember(text: str, by: str = "agent") -> Dict[str, Any]:
    text = re.sub(r"\s+", " ", text).strip()
    if not text:
        raise ValueError("empty memory")
    if len(text) > 400:
        raise ValueError("keep a memory under 400 characters: one fact per memory")
    with _LOCK:
        items = memory()
        if any(m["text"].lower() == text.lower() for m in items):
            raise ValueError("already remembered")
        if len(items) >= MEMORY_MAX:
            raise ValueError(f"memory is full ({MEMORY_MAX} items); forget something first")
        item = {"id": uuid.uuid4().hex[:6], "text": text, "created": _now(), "by": by}
        items.append(item)
        _save_memory(items)
    return item


def forget(mid: str) -> bool:
    with _LOCK:
        items = memory()
        keep = [m for m in items if m["id"] != mid]
        if len(keep) == len(items):
            return False
        _save_memory(keep)
    return True


def memory_prompt() -> str:
    items = memory()
    if not items:
        return "(no saved memories yet)"
    return "\n".join(f"- [{m['id']}] {m['text']}" for m in items)
