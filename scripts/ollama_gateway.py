"""Authenticated gateway in front of the local Ollama, so the deployed app (Render) can use this machine's GPU.

Ollama itself has no authentication and stays bound to 127.0.0.1:11434. This gateway:
- requires "Authorization: Bearer <OLLAMA_GATEWAY_KEY>" on every request (constant-time comparison);
- forwards only the inference and read-only endpoints (no pull, push, create, copy or delete of models);
- also forwards the analysis engine's and the AI layer's start-then-poll calls under /engine/
  (POST /engine/api/run/start, GET /engine/api/run/<id>, POST /engine/api/ai/start, GET /engine/api/ai/<id>) to the
  local app (ENGINE_UPSTREAM, default 127.0.0.1:8765), so the deployed site can
  run analyses on this machine;
- streams responses (chat and generate stream tokens);
- runs at most OLLAMA_GATEWAY_CONCURRENCY requests at a time (one GPU);
- listens on 127.0.0.1 only: a tunnel (cloudflared) publishes it over HTTPS.

Run:  OLLAMA_GATEWAY_KEY=... python scripts/ollama_gateway.py      (port OLLAMA_GATEWAY_PORT, default 11500)
"""
from __future__ import annotations

import asyncio
import hmac
import os

import httpx
import uvicorn
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, Response, StreamingResponse
from starlette.routing import Route

UPSTREAM = os.environ.get("OLLAMA_UPSTREAM", "http://127.0.0.1:11434").rstrip("/")
ENGINE_UPSTREAM = os.environ.get("ENGINE_UPSTREAM", "http://127.0.0.1:8765").rstrip("/")
MAX_ENGINE_BODY = 24 * 1024 * 1024  # a run request carries the product catalogue; intake can carry a PDF
KEY = os.environ.get("OLLAMA_GATEWAY_KEY", "")
PORT = int(os.environ.get("OLLAMA_GATEWAY_PORT", "11500"))
CONCURRENCY = int(os.environ.get("OLLAMA_GATEWAY_CONCURRENCY", "2"))
MAX_BODY = 4 * 1024 * 1024  # 4 MB request bodies
ALLOWED = {("GET", "/api/tags"), ("GET", "/api/version"), ("GET", "/api/ps"), ("POST", "/api/show"),
           ("POST", "/api/chat"), ("POST", "/api/generate"), ("POST", "/api/embed"), ("POST", "/api/embeddings")}

if len(KEY) < 32:
    raise SystemExit("Set OLLAMA_GATEWAY_KEY to a random secret of at least 32 characters.")

_slots = asyncio.Semaphore(CONCURRENCY)
_client = httpx.AsyncClient(base_url=UPSTREAM, timeout=httpx.Timeout(600.0, connect=10.0))
_engine = httpx.AsyncClient(base_url=ENGINE_UPSTREAM, timeout=httpx.Timeout(90.0, connect=10.0))


def _engine_allowed(method: str, path: str) -> bool:
    if method == "POST" and path in ("/engine/api/run/start", "/engine/api/ai/start"):
        return True
    for prefix in ("/engine/api/run/", "/engine/api/ai/"):
        if method == "GET" and path.startswith(prefix):
            job = path[len(prefix):]
            return job.isalnum() and len(job) <= 64  # a job id, or "health"
    return False


def _authorised(request: Request) -> bool:
    h = request.headers.get("authorization", "")
    token = h[7:] if h.lower().startswith("bearer ") else ""
    return bool(token) and hmac.compare_digest(token.encode(), KEY.encode())


async def health(request: Request):
    return JSONResponse({"ok": True})


async def proxy(request: Request):
    path = request.url.path
    if not _authorised(request):
        return JSONResponse({"error": "unauthorised"}, status_code=401)
    if path.startswith("/engine/"):
        if not _engine_allowed(request.method, path):
            return JSONResponse({"error": "not allowed through the gateway"}, status_code=403)
        body = await request.body()
        if len(body) > MAX_ENGINE_BODY:
            return JSONResponse({"error": "request too large"}, status_code=413)
        try:
            r = await _engine.request(request.method, path[len("/engine"):], content=body or None,
                                      headers={"content-type": request.headers.get("content-type", "application/json"),
                                               "accept-encoding": "gzip"})
        except Exception as e:  # noqa: BLE001
            return JSONResponse({"error": f"engine unreachable: {type(e).__name__}"}, status_code=502)
        return Response(content=r.content, status_code=r.status_code,
                        media_type=r.headers.get("content-type", "application/json"))
    if (request.method, path) not in ALLOWED:
        return JSONResponse({"error": "not allowed through the gateway"}, status_code=403)
    body = await request.body()
    if len(body) > MAX_BODY:
        return JSONResponse({"error": "request too large"}, status_code=413)
    await _slots.acquire()
    try:
        req = _client.build_request(request.method, path, content=body or None,
                                    headers={"content-type": request.headers.get("content-type", "application/json")})
        upstream = await _client.send(req, stream=True)
    except Exception as e:  # noqa: BLE001
        _slots.release()
        return JSONResponse({"error": f"Ollama unreachable: {type(e).__name__}"}, status_code=502)

    async def stream():
        try:
            async for chunk in upstream.aiter_raw():
                yield chunk
        finally:
            await upstream.aclose()
            _slots.release()

    return StreamingResponse(stream(), status_code=upstream.status_code,
                             media_type=upstream.headers.get("content-type", "application/json"))


from starlette.middleware import Middleware  # noqa: E402
from starlette.middleware.gzip import GZipMiddleware  # noqa: E402

app = Starlette(routes=[Route("/health", health),
                        Route("/{path:path}", proxy, methods=["GET", "POST", "PUT", "DELETE", "PATCH", "HEAD"])],
                middleware=[Middleware(GZipMiddleware, minimum_size=4096)])  # traces are tens of MB of JSON

if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=PORT, log_level="warning", access_log=False)
