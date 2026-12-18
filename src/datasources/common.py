"""Shared plumbing for the fetchers: HTTP with retry/backoff, rate limiting, key scrubbing, raw cache."""
from __future__ import annotations

import hashlib
import json
import re
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Optional

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

_SECRET_PARAMS = r"(api_key|UserID|registrationkey|apikey|token)"


def scrub(url: str) -> str:
    """Remove credentials from a URL before it is stored anywhere."""
    url = re.sub(_SECRET_PARAMS + r"=[^&]*&?", "", url, flags=re.I)
    return url.rstrip("?&")


def sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def sha256_file(p: Path) -> str:
    return sha256_bytes(Path(p).read_bytes())


def now_utc() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class RateLimiter:
    """At most `per_second` calls per second (SEC fair access: 10/s)."""

    def __init__(self, per_second: float):
        self.min_gap = 1.0 / per_second
        self._last = 0.0
        self._lock = threading.Lock()

    def wait(self):
        with self._lock:
            gap = time.monotonic() - self._last
            if gap < self.min_gap:
                time.sleep(self.min_gap - gap)
            self._last = time.monotonic()


def make_session(user_agent: Optional[str] = None, retries: int = 5) -> requests.Session:
    s = requests.Session()
    retry = Retry(total=retries, backoff_factor=1.0, status_forcelist=(429, 500, 502, 503, 504),
                  allowed_methods=("GET", "POST"), respect_retry_after_header=True)
    s.mount("https://", HTTPAdapter(max_retries=retry))
    s.mount("http://", HTTPAdapter(max_retries=retry))
    s.headers["User-Agent"] = user_agent or "momo-refresh/1.0 (research; no contact configured)"
    return s


@dataclass
class Ctx:
    """What a fetcher needs. `env` holds keys and is never written to disk."""
    raw: Path
    env: Dict[str, str] = field(default_factory=dict)
    offline: bool = False
    log: Any = print
    _session: Optional[requests.Session] = None

    @property
    def session(self) -> requests.Session:
        if self._session is None:
            self._session = make_session(self.env.get("SEC_USER_AGENT"))
        return self._session

    def dir(self, source: str) -> Path:
        d = self.raw / source
        d.mkdir(parents=True, exist_ok=True)
        return d


def write_raw(path: Path, payload: Any, url: str) -> None:
    """Store a raw response plus a sidecar with the scrubbed URL and retrieval time."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(payload, (bytes, bytearray)):
        path.write_bytes(payload)
    else:
        path.write_text(json.dumps(payload, indent=0))
    meta = {"source_url": scrub(url), "retrieved_at": now_utc(), "sha256": sha256_file(path)}
    path.with_name(path.name + ".meta.json").write_text(json.dumps(meta, indent=1))


def read_meta(path: Path) -> Dict[str, Any]:
    m = path.with_name(path.name + ".meta.json")
    return json.loads(m.read_text()) if m.exists() else {}
