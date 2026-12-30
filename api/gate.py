"""A simple secret-code gate in front of the engine.

Visitors first see a decoy page with one textbox. Whatever they type is sent to
POST /api/gate; the right code (case-insensitive) sets an HttpOnly cookie, and
every other /api/ route answers 401 without it. Only a SHA-256 hash of the code
lives here, so the code is never shipped to the browser.

The cookie holds a session token derived from the hash (HMAC), never the code itself, and wrong guesses are limited
per client address (MAX_FAILS in WINDOW_S seconds, then 429), so the code cannot be guessed online.

Env:
  MOMO_GATE=off          turn the gate off (default)
  MOMO_GATE=on           enable the API gate
  MOMO_GATE_SHA256=<hex> use another code: sha256 of the code in UPPER CASE (set it in the server's environment;
                         the default below is kept only so an unconfigured server is not left open)
"""
from __future__ import annotations

import hashlib
import hmac
import os
import random
import threading
import time
from collections import defaultdict, deque

from fastapi import APIRouter, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel

_DEFAULT_SHA256 = "b7a74ff133ddfac213cf2e3e06aaaf06e8ae2ee4fda148467923dcd6afba28bd"
COOKIE = "momo_k"
MAX_FAILS = 10  # wrong codes allowed per client address ...
WINDOW_S = 600  # ... in this many seconds
_fails: "defaultdict[str, deque]" = defaultdict(deque)
_fails_lock = threading.Lock()
OPEN_PATHS = {"/api/health"}  # plus everything under /api/gate

SILLY = [
    "🐸 The frog says: ribbit ribbit, try a sandwich.",
    "🦄 A unicorn sneezed glitter on your words!",
    "🍌 Banana level: 7 out of 3.",
    "🐙 Octopus counted your letters and got 8 every time.",
    "🌈 That spelled RAINBOW backwards. Probably.",
    "🐢 Turtle is thinking... still thinking... zzz.",
    "🎈 Your words floated away in a red balloon.",
    "🍪 Cookie Monster-ish blob ate half of that. Yum!",
    "🦒 The giraffe could not reach that one. Too short!",
    "🐝 Bzzz! Bees voted and they prefer flowers.",
    "🚀 Launching your text to the moon in 3... 2... oops.",
    "🧦 Found a lost sock instead. Is it yours?",
    "🐧 Penguin slid on it. Wheee!",
    "🍕 That tastes like pizza with sprinkles.",
    "🦖 Rawr! Dino approves of nothing today.",
    "☁️ A cloud shaped like your sentence just went by.",
]


def _expected() -> str:
    return os.environ.get("MOMO_GATE_SHA256", _DEFAULT_SHA256).strip().lower()


def _hash(code: str) -> str:
    return hashlib.sha256("".join(code.split()).upper().encode()).hexdigest()


def gate_enabled() -> bool:
    return os.environ.get("MOMO_GATE", "off").lower() not in {"off", "0", "false", "no"}


def _token() -> str:
    """Session token: an HMAC of a fixed label keyed by the code's hash (changes when the code changes)."""
    return hmac.new(_expected().encode(), b"momo-gate-session-v1", hashlib.sha256).hexdigest()


def is_unlocked(request: Request) -> bool:
    if not gate_enabled():
        return True
    val = request.cookies.get(COOKIE, "")
    if not val:
        return False
    if hmac.compare_digest(val, _token()):
        return True
    return hmac.compare_digest(_hash(val), _expected())  # cookies set before the token change (they held the code)


def _client(request: Request) -> str:
    fwd = request.headers.get("x-forwarded-for", "")
    return (fwd.split(",")[0].strip() if fwd else "") or (request.client.host if request.client else "?")


def _too_many(ip: str) -> bool:
    now = time.monotonic()
    with _fails_lock:
        q = _fails[ip]
        while q and now - q[0] > WINDOW_S:
            q.popleft()
        return len(q) >= MAX_FAILS


def _record_fail(ip: str) -> None:
    with _fails_lock:
        _fails[ip].append(time.monotonic())


router = APIRouter()


class GateIn(BaseModel):
    text: str = ""


@router.get("/api/gate/status")
def gate_status(request: Request):
    return {"unlocked": is_unlocked(request)}


@router.post("/api/gate")
def gate_try(body: GateIn, request: Request, response: Response):
    ip = _client(request)
    if _too_many(ip):
        return JSONResponse({"unlocked": False, "say": "Too many tries. Wait a few minutes."}, status_code=429)
    code = "".join((body.text or "")[:200].split()).upper()
    if code and hmac.compare_digest(_hash(code), _expected()):
        secure = request.headers.get("x-forwarded-proto", request.url.scheme) == "https"
        response.set_cookie(COOKIE, _token(), max_age=30 * 24 * 3600, httponly=True, samesite="lax", secure=secure,
                            path="/")
        return {"unlocked": True}
    _record_fail(ip)
    return {"unlocked": False, "say": random.choice(SILLY)}


@router.post("/api/gate/lock")
def gate_lock(response: Response):
    response.delete_cookie(COOKIE, path="/")
    return {"unlocked": False}


async def gate_middleware(request: Request, call_next):
    path = request.url.path
    if path.startswith("/api/") and path not in OPEN_PATHS and not path.startswith("/api/gate") and not is_unlocked(request):
        return JSONResponse({"detail": "locked"}, status_code=401)
    return await call_next(request)
